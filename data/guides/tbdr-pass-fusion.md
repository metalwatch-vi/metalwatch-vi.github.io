# TBDR Pass Fusion, Imageblock Math & Lossless Compression (M1-M6)

> **Epistemic Boundary:** Hardware tile limits come directly from Apple Metal Feature Set Tables (Oct 23, 2026) and Apple TBDR documentation. Lossless compression and pass-hoisting gains come from verified Apple Silicon measurements (`Bloodborne Mac PR #33`, `dttdrv/mullion #514` commit `08e08be`, `seedds/nxnative` `fb_tile_plan`/`cs_hoist_try`, `gpuweb #744/#5460/#6876`, `MoltenVK #490/#1879/#2281`, `elforeign/nfs-most-wanted-mac`). Automating full D3D12 G-Buffer-to-lighting pass fusion inside a console translation layer remains a **Tier 2/3 Hypothesis** requiring per-title A/B validation.

## 1. TBDR Reality Check: Two Myths to Kill Before Coding

Apple Silicon GPUs (Apple7-Apple11, M1-M6) bin geometry into screen tiles and rasterize each tile inside fast on-chip tile memory. Every immediate-mode (IMR) render-pass break that writes intermediate Render Targets (RTs) out to unified DRAM and reads them back on the next pass wastes both memory bandwidth and wired RAM.

Before building translator rules, clear up two widespread misconceptions:

1. **`MTLStorageModeMemoryless` load/store legality:** `Memoryless` attachments DO allow **`MTLLoadActionClear`** (zero-DRAM on-chip clear) alongside `MTLLoadActionDontCare`, and DO allow **`MTLStoreActionMultisampleResolve`** (on-chip MSAA resolve to a `Private` target) alongside `MTLStoreActionDontCare`. Only `Load`, `Store`, and `StoreAndMultisampleResolve` require DRAM backing.
2. **Where `1.5-3.0 GiB` of wired RT reduction actually comes from:** A single-frame 1x MSAA 4-MRT G-Buffer (`24 B/px`) plus `D32Float_Stencil8` (`8 B/px`) is **63.3 MiB at 1080p**, **112.5 MiB at 1440p**, and **253.1 MiB at 4K** (`696.1 MiB` at 4K with 4x MSAA HDR + Depth). Reaching `1.5-3.0 GiB` of wired savings requires pairing `Memoryless` promotion with **eliminating non-aliased triple-buffered transient RT pools** (`128 B/px` x 3 frames-in-flight = **2.97 GiB at 4K**), decoupling Retina 2x backing scale via MetalFX (`WWDC26-356`), and eliminating duplicate guest/host texture residency (`nxnative #1281`).

---

## 2. TBDR Pass-Fusion Decision Matrix

A D3D12/Vulkan-to-Metal layer must run a command-list lifetime pass **before** allocating `MTLTexture` descriptors or emitting `MTLRenderCommandEncoder` splits. Two hard Metal rules apply across all M1-M6 families:
- **Zero texture views on `Memoryless` (`gpuweb #6876`):** `newTextureViewWithPixelFormat:` (including `X32_Stencil8` stencil-only views, slice views, or mip views) returns `nil` or aborts validation on any `Memoryless` texture.
- **No direct hardware-depth fetch in `[[color(n)]]` (`MoltenVK #490`):** Programmable blending reads color attachments only. To fuse depth-reading lighting inside the same encoder, keep hardware `Depth32Float` for Z-testing and export linear/clip depth into a dedicated `R32Float` `Memoryless` color RT (matching Apple's `SinglePassDeferred` sample).

| Guest Render Pass / Target Pattern | Safe for `Memoryless`? | Safe for `[[color(n)]]` / Tile Fusion? | Mandatory Translator Preconditions & Blockers |
| :--- | :--- | :--- | :--- |
| **Intra-pass Depth/Stencil** (Z-test only, never read later) | **Yes** (`Clear`/`DontCare` -> `DontCare`) | N/A (stays on-chip) | Both aspects die at encoder end (packed D32S8 cannot drop backing if stencil survives); zero `SRV` / `X32_Stencil8` view / `CopyTextureRegion`. |
| **2x / 4x / 8x MSAA Color Target** (resolved at pass end) | **Yes** (`Clear` -> `MultisampleResolve`) | **Yes** (same encoder) | Resolve destination is `MTLStorageModePrivate`; unresolved MSAA source is discarded (`PreserveResolveSource` off); fits tile cap. |
| **Deferred G-Buffer -> 1:1 Lighting** (fullscreen or light volumes) | **Yes** (ephemeral MRTs) | **Yes** (`[[color(0..k)]]`) | Pass B only reads exact current pixel `(x, y)` (`Texture2D.Load(int3(px, 0))` verified in DXIL/descriptors); Pass A & B merge into **one `MTLRenderCommandEncoder`**; input slot `i` matches `color(i)` (`MoltenVK #2281`); depth exported via `R32Float` color RT; MRTs needed later (e.g. Normal/Roughness for SSR) stay `Private` + `.store` while Albedo/Material stay `Memoryless`. |
| **Tiled Light Culling + Deferred Lighting** | **Yes** (G-Buffer + explicit `imageblock`) | **Yes** (`dispatchThreadsPerTile:`) | Run culling as a **Tile Shader** inside the open render encoder (never open a separate `MTLComputeCommandEncoder`); `imageblockMemoryLength + threadgroupMemoryLength <= tile cap` (32 KiB max TG). |
| **Same-Attachment Blending / OIT** | Only if final result stored elsewhere | **Yes** (`[[color(i)]]` + `[[raster_order_group(0)]]`) | Input attachment `i` strictly aliases color attachment `i`; skips the split barrier of `MoltenVK #1879`. |
| **Screen-Space Neighbor Passes** (SSAO, SSR, Bloom, TAA, Hi-Z) | **No** (for sampled inputs) | **No** (cross-tile taps impossible) | Fragment `[[color(n)]]` is 1x1 pixel; Tile Shaders cannot cross tile borders. Hybrid strategy: fuse G-Buffer + direct lighting first, drop Albedo/Material as `Memoryless`, and `.store` only compressed `Lit HDR`, packed `Normal+Roughness`, and `Depth`. |
| **Mid-Pass Blit / Upload / Independent Compute** | Breaks Fusion | Breaks Fusion | Opening an `MTLBlitCommandEncoder` or `MTLComputeCommandEncoder` forces a DRAM store + reload. Fix via **Prelude Hoisting (`HoistedCopy`)** below. |

### 32-Bit Compact G-Buffer & Zero-VRAM Fragment Dispatch (`nfs-most-wanted-mac`)

- **`GB_COMPACT` (32-bit packed attachment):** Pack octahedral/encoded normal (`2x8b`) + roughness (`2b`) + signed motion vector (`2x7b`) into one `uint` (`[[color(4)]]`), halving TBDR tile footprint compared to `uint2`:
  `enc.x | (enc.y << 8) | (roughness << 16) | ((mx & 127) << 18) | ((my & 127) << 25)`
- **Zero-VRAM `Memoryless` fragment dispatch:** For full-screen passes that read G-buffer/depth and write results into a `Shared` `MTLBuffer`, bind a dummy `R8Unorm` `MTLStorageModeMemoryless` color attachment with `MTLColorWriteMaskNone` and `DontCare` / `DontCare`: zero bytes of backing RAM allocated.

---

## 3. Exact M1-M6 Imageblock Limits & Bandwidth Math

### Apple7-Apple11 Hardware Tile Budgets (Metal Feature Set Tables, Oct 23, 2026)

Two hardware ceilings apply simultaneously (`gpuweb #5460`):
1. **Per-pixel, per-sample cap:** **`128 B`** implicit color attachments / **`64 B`** explicit imageblock across all Apple7-Apple11 GPUs (note tile-format expansion quirks such as `RGBA8Snorm` taking 8 B in tile memory).
2. **Total tile cap:** **`128 KiB`** implicit on Apple7-Apple8 (M1/M2) vs **`256 KiB`** implicit on Apple9-Apple11 (M3-M6); explicit imageblock and threadgroup memory are each capped at **`32 KiB`** (and share the applicable tile budget).

| GPU Family (Chips) | Implicit Tile Cap | Tile Size | MSAA | Samples / Tile | Effective Color Cap / Sample (incl. 128 B rule) | Max Color Bytes / Pixel | Remaining Headroom (for Tile Shaders / Explicit IB) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **Apple7-8** (M1, M2) | `128 KiB` | `32 x 32` | 1x | 1,024 | `128 B` | `128 B/px` | `0 KiB` at max (shrink MRT bytes to run tile shaders) |
| **Apple7-8** (M1, M2) | `128 KiB` | `32 x 32` | 2x | 2,048 | `64 B` | `128 B/px` | `0 KiB` |
| **Apple7-8** (M1, M2) | `128 KiB` | `32 x 16` | 4x | 2,048 | `64 B` | `256 B/px` | `0 KiB` (tight for heavy 4-MRT + HDR) |
| **Apple7-8** (M1, M2) | `128 KiB` | `16 x 16` | 4x | 1,024 | `128 B` | `512 B/px` | `0 KiB` (2x tile overhead vs `32x16`) |
| **Apple9** (M3, M4) | `256 KiB` | `32 x 32` | 1x | 1,024 | `128 B` | `128 B/px` | **`128 KiB`** (full 32 KiB TG + explicit IB headroom) |
| **Apple9** (M3, M4) | `256 KiB` | `32 x 32` | 2x | 2,048 | `128 B` | `256 B/px` | `0 KiB` |
| **Apple9** (M3, M4) | `256 KiB` | `32 x 16` | 4x | 2,048 | `128 B` | `512 B/px` | `0 KiB` (2x M1/M2 4x MSAA budget at same tile size) |
| **Apple10-11** (M5, M6) | `256 KiB` | `16 x 16` | 8x | 2,048 | `128 B` | `1,024 B/px` | `0 KiB` (8x MSAA is Apple10+ only) |

**Deferred layout sanity check:** `Albedo RGBA8 (4 B)` + `Normal RGBA16F (8 B)` + `Material RGBA8 (4 B)` + `Velocity/Emissive RGBA16F (8 B)` + `EyeDepth R32F (4 B)` + `Lit HDR RGBA16F (8 B)` = **`36 B/sample`**.
- At 1x MSAA (`32x32`): `36 KiB` -> fits comfortably on **both** M1/M2 (`92 KiB` free) and M3-M6 (`220 KiB` free).
- At 4x MSAA (`32x16`): `72 KiB` -> fits on M1/M2 (`56 KiB` free) and M3-M6 (`184 KiB` free).
- Always query `imageblockSampleLength` and `imageblockMemoryLength(forDimensions:)` on compiled PSOs when using explicit imageblocks.

### Unified RAM & Uncompressed DRAM Traffic Eliminated (1080p / 1440p / 4K @ 60 FPS)

Assuming a **24 B/px 4-MRT G-Buffer** + **8 B/px `D32Float_Stencil8`** (write + read = `2x` surface bytes/frame before cache/compression; internal resolution):

| Internal Resolution | 1-Frame `Memoryless` (G-Buf 24 B + D32S8 8 B) | 1-Frame w/ 4x MSAA (G-Buf + HDR4x + D4x) | Unaliased 3x-in-Flight Transient Pool (128 B/px x 3) | Eliminated DRAM BW @ 60 FPS (G-Buf Only / G-Buf+Depth) | % of Base M1 (`68.25 GB/s`) / M4 (`120 GB/s`) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **1080p** (`1920x1080`) | `63.3 MiB` | `174.0 MiB` | `759.4 MiB` (`0.74 GiB`) | `5.97` / `7.96 GB/s` | `11.7%` / `6.6%` |
| **1440p** (`2560x1440`) | `112.5 MiB` | `309.4 MiB` | `1,350.0 MiB` (`1.32 GiB`) | `10.62` / `14.16 GB/s` | `20.7%` / `11.8%` |
| **4K** (`3840x2160`) | `253.1 MiB` | `696.1 MiB` | `3,037.5 MiB` (`2.97 GiB`) | `23.89` / `31.85 GB/s` | `46.7%` / `26.5%` |

*(If downstream SSAO/Hi-Z/MetalFX still need persistent depth, subtract the Depth column from Memoryless backing savings and count only the avoided intermediate read.)*

---

## 4. Preserving Lossless Compression & Prelude Hoisting (`HoistedCopy`)

For persistent textures that must touch DRAM (final lit HDR, shadow maps, history targets, SSR/SSAO inputs), Apple lossless delta/color compression cuts GPU memory bandwidth **23.7%-50%** (`gpuweb #744`) and lifted `Bloodborne Mac PR #33` (`4fcca1d`) by **+18% to +41% FPS** on M3 Pro 18 GB (`28.5 -> 40.2 FPS` at 1440p) and `~102 -> 120 FPS` on M4 Max.

### Family-Gated Usage Rules (Apple7-9 vs Apple10-11)

1. **Apple7-Apple9 (M1-M4):**
   - **Never set catch-all usage flags** (`ShaderRead | ShaderWrite | RenderTarget | PixelFormatView`). Setting `ShaderWrite` or `PixelFormatView` disables lossless compression on M1-M4 (`Tech Talk 111431`, `Bloodborne #33`, `Chromium #388872587`).
   - **Free views without `PixelFormatView` (`gpuweb #744`):** Linear <-> sRGB views of the same component layout (`RGBA8Unorm` <-> `RGBA8Unorm_sRGB`, `BGRA8Unorm` <-> `BGRA8Unorm_sRGB`) and channel swizzles (`MTLTextureSwizzleChannels`) work **without** `PixelFormatView` and keep compression active.
   - **Mandatory validation exception (`nxnative PR #106`):** `X32_Stencil8` stencil-only views of `Depth32Float_Stencil8` require `MTLTextureUsagePixelFormatView`; set it only on depth targets that actually bind stencil SRVs.
   - **Pre-bind upgrade rule (`Bloodborne #33` + `ForjaVI #13`):** Create private non-BC textures with `ShaderRead | RenderTarget` only; if a later pass genuinely needs `ShaderWrite` or an incompatible format cast, migrate/blit to an upgraded backing **before binding or opening the render encoder** (mid-frame RT remakes faulted at ~1 FPS in `ForjaVI #13`) and retire the old generation post-GPU.
2. **Apple10-Apple11 (M5/M6) — Critical Cross-Family Caveat:**
   - Gate universal compression via `[device supportsFamily:MTLGPUFamilyApple10]`: Apple10+ retains lossless compression even on `MTLTextureUsageShaderWrite` compute/RT writes (`Tech Talk 111431`).
   - **Verified M5 Pro trap (`dttdrv/mullion` commit `08e08be`, `d3d12_texture.cpp`):** Omitting `PixelFormatView` works for validated same-family format casts (`typeless_targets` microbench dropped `0.29 -> 0.19 ms/frame`), **but reinterpreting compressed `RGBA8` as `R32` or `RG16` without `PixelFormatView` returned corrupted data on M5 Pro**. Always keep `PixelFormatView` on cross-family bit-layout casts, integer clears, and depth/stencil plane views even on M5/M6.
   - **Exact Mullion `08e08be` symbols:** D3D11 uses `deferFormatView` (migrate on first incompatible cast) and `HoistedCopy`; D3D12 uses `MTLD3D12Texture::MakeTwins` specifically for BC-format texture reinterpretation (there is no `cast_twin` symbol in `08e08be`).

### Porting `HoistedCopy` & Compute Hoisting Safely to D3D12

`Mullion #514` (`HoistedCopy`, D3D11) cut `streaming_copies` `0.785 -> 0.116 ms` (`6.8x`) and whole-buffer rename `draws_copies` `22.09 -> 0.150 ms` (`147x`); `nxnative`'s `cs_hoist_try` cut Breath of the Wild 900p on M2 Max from **`149 -> 129` render passes**, **`28 -> 8` compute encoders**, and **`10.2 -> 8.8 ms p50`**.

To legally hoist a copy/clear/compute operation `O` ahead of an open render pass's recorded draws `P` into a pre-pass prelude encoder in D3D12, enforce strict commutativity over **canonical backing versions and physical aliases**:

```text
Hoist condition (O before P):
  1. R(O) intersect W(P) == empty   (O does not read anything written by P)
  2. W(O) intersect (R(P) union W(P)) == empty   (O does not overwrite anything read or written by P)
  3. No intervening D3D12 barrier, fence, query, predication, indirect-arg write, or CPU observer makes order visible.
  4. Preserve original FIFO order among all hoisted operations in the prelude encoder.
```

If any condition fails, keep the encoder split. For fully overwritten dynamic buffers, allocate/rename a fresh backing slice while keeping the previous slice alive until `P` completes.

---

## 5. One-Hour Validation Protocol (4-Arm A/B/B/A)

Implement in strict ROI order: (1) `Memoryless` transient Depth/MSAA -> (2) `HoistedCopy` prelude -> (3) fused single-encoder G-Buffer + direct lighting -> (4) explicit imageblocks / tile shaders only when inter-pixel tile cooperation is required.

On a deterministic capture (fixed internal resolution, identical shaders on untouched passes, warm shader cache, no Frame Gen), compare four isolated arms:
1. **`Private + DontCare` vs `Memoryless`** (isolates wired backing drop without double-counting store traffic already avoided by `DontCare`).
2. **2 encoders vs 1 fused encoder (`[[color(0..k)]]` + `R32Float` eye-depth)** keeping identical `.store` actions on any MRT with downstream consumers.
3. **Minimal usage flags vs catch-all flags** (isolates lossless compression delta, checking M5 Pro cross-family `RGBA8 -> R32/RG16` byte parity).
4. **Prelude hoisting OFF vs ON** (counts render encoder splits by cause, verifying zero RAW/WAR artifacts under Metal Validation).

**Pass criteria:** Zero Metal validation errors, `imageblockMemoryLength` within family cap (`<= 128 KiB` M1/M2, `<= 256 KiB` M3-M6), measurable drop in Xcode Metal GPU Counters (`Tile Memory Store/Load Bytes` and DRAM read/write GB/s), `PSNR >= 50 dB` (or bit-exact where required), and repeatable native p95/p99 frame-time improvement above A/A variance on M1/M2, M3/M4, and M5/M6.
