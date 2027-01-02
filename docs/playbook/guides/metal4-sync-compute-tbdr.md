# Metal 4 Sync, Apple9 Coherent Compute, HSR/Early-Z & Depth Invariance

> **Blueprint `v1.4` · `Playbook v3.18` · `Schema 2.1` (Updated 2027-01-02):** Losslessly split from `tbdr-pass-fusion.md` (Sections 5 and 6 + Metal 4 sync/alias-visibility entries) and expanded with primary-source v3.14-v3.18 audits of Apple Metal Feature Set Tables (Oct 23, 2026), MSL Specification v4.1 (§§1.6.3-1.6.4, §5.1.2, §5.2.3.3), WWDC16 606 / WWDC20 10602 / Tech Talk `111431`, macOS 27 forward-progress APIs, KosmicKrisp `KK_WORKAROUND_3/4/5/7/18`, and `dttdrv/mullion #725/#730/#743/#839/#857`. Console measurements come from `mac_verified` traces (`WinMac #241/#517/#542/#663/#37/#944/#950`, `Hayt #120/#155/#218`, `srt54558 #269`, `ForjaVI #13`, `vodka-macos 11095dc/c1bdbde/42ac17f/#60`, `vodka b419376`, `larp #5225`). Adjacent evidence (`mac_verified_adjacent`) names its workload (`dttdrv/mullion #187/#514/#725/#730/#743/#839/#857`, `Bloodborne Mac PR #33`, `nxnative #106/#213`, `KosmicKrisp MR !45950`, `gpuweb #744/#5351/#6876`, Asahi/Honeykrisp). For TBDR hardware tile limits, pass-fusion matrix, indirect splits, and `DiscardResource` legality, see **`tbdr-pass-fusion.md`** and **`tbdr-tile-sizing-indirect-icb.md`**.

---

## 1. Apple9 Coherent Compute `512` Threads/Core Workaround (`Mullion #725`) & macOS 27 Forward Progress

### Verified Empirical Workaround (`mac_verified_adjacent`, `dttdrv/mullion #725`, `be9d613`, M4 Pro)
**Epistemic Precision:** Apple's Metal Feature Set Tables do **NOT** document a `512` resident threads/core hardware limit on `Apple9` (M3/M4). Present the `512` thread budget strictly as a **verified empirical workaround** (`Mullion #725`) while separating the underlying microarchitectural stall mechanism (threadgroup scheduling / barrier-spanning live-state contention under coherent device loops on `Apple9` prior to `Apple10`) as a **falsifiable hypothesis**:
- **Measured Impact (M4 Pro `Apple9`, `LIVE=96 GROUPS=512`, `be9d613`):** Capping coherent barrier-state dispatches to `512` threads/core cut dispatch execution time from **`89-92 ms` -> `5.7 ms`** (**`15.6-16.1x` speedup / `-93.7%`**) and eliminated **`1,009-1,263 ms` GPU watchdog timeouts**.
- **Exact Narrow Trigger (`MTL_SHADER_REFLECTION::GroupsStateAcrossBarrier`):** Do **NOT** cap every compute shader on M3/M4! Apply the `512` budget **ONLY** when:
  1. Runtime family is **`isApple9 && !isApple10`** (`[device supportsFamily:MTLGPUFamilyApple9] && ![device supportsFamily:MTLGPUFamilyApple10]`).
  2. Shader reflection flags **`GroupsStateAcrossBarrier`**: a **globally coherent loop** containing a **threadgroup execution barrier** AND **per-thread SSA state live across that barrier**.
  - Barrier-free coherent loops and lock-only pipelines remain uncapped at **`1,024`**.
  - Preserve full `1,024`-thread groups cleanly via `groups_per_core = max(dispatchThreadBudget / threadsPerThreadgroup, 1)` (so a 1,024-thread group still dispatches `>= 1` group rather than dividing to `0`).

### Hardware Forward Progress Floor (`Apple11`/M6) & macOS 27 Persistent Kernel APIs (`apple_docs`)
- **Hardware Floor (Metal Feature Set Tables Oct 23, 2026):** **`Apple11` (M6)** is the **FIRST** Apple GPU family with hardware **Compute Forward Progress** guarantees. On `Apple7-10` (M1-M5), spinning producer/consumer threadgroups can still livelock without bounded work-group counts or host-side split passes.
- **macOS 27 Forward-Progress & Contention APIs (`apple_docs`):** Target macOS 27's explicit pipeline hints when available instead of ad-hoc magic numbers:
  - `MTLForwardProgressUsage` / `MTLContentionRelief`
  - `optimizeForPersistentKernel` on compute pipeline descriptors
  - Query `recommendedPersistentThreadgroupsPerGrid` from the compiled `MTLComputePipelineState` rather than hardcoding threadgroup counts.
- **Keep `KK_WORKAROUND_18` Active on macOS 27:** Independent verification (`mach9 #116`, M5 Max macOS 27.2.1) confirmed post-barrier stale reads still reproduce without `WA18` (`0/20` failures with vs `4/20` without; see `shaders-air-agx.md`).

---

## 2. Metal 4 Sync, `ResourceAlias` Law & Multi-Mac Apple9/M6 Calibration

*(Losslessly consolidated from `tbdr-pass-fusion.md` v3.13 + expanded with `WinMac #663/#517` multi-Mac validation.)*

- **Apple9 vs Apple10 Metal 4 Sync & `ResourceAlias` Law (`WinMac #542` + `#663` + `#241` + KosmicKrisp MR `!45950`):** Apple's Metal Feature Set Tables specify identical Metal 4 barrier, stage, and residency invariants across `Apple9` and `Apple10` (zero automatic hazard tracking, concurrent `MTL4ComputeCommandEncoder` across `.blit`/`.dispatch`/`.accelerationStructure`, non-transitive barriers, and zero intrapass `.fragment`/`.tile` barriers). `WinMac #542` proved disabling `MTL4VisibilityOptionResourceAlias` over aliased physical pages causes **`24/24` stale reads** across `Compute->Compute`, `Fragment->Compute`, and `Fragment->Fragment` (`0/24` with `.device | .resourceAlias`). Consequently, even though `Apple9` `#663`/`#241` bisected `iogpu=3` (`AGX 578/579/659`) freezes to `ALIAS_VISIBILITY=1 + NATIVE_ATOMICS=1 + 32 MiB` heaps (dropping errors `29 -> 0` across `92,622` CBs when toggled off), **never disable `.resourceAlias` globally** (silent rendering corruption risk). Scope `.resourceAlias` strictly to aliased VA pairs (per Mesa MR `!45950`), keep canonical buffers where possible, and note the `#241` counterexample (M4 Max 64 GB ran `48,442` TLAS refits with `0` errors), avoiding blanket Apple9 refit bans while enforcing `.blit -> .accelerationStructure -> .dispatch` ordering and scratch lifetime.
- **v3.14 Multi-Mac Confirmation (`WinMac #663` & `#517`, v0.1.17-v0.1.18 across M3 Pro, M3 Max, M4 Pro, M6 32 GB):**
  - Reverting the combined `ALIAS_VISIBILITY` + `NATIVE_ATOMICS` + `BUF_HEAP_MB=32` experimental pack on Apple9 cleared `iogpu=3` freezes cleanly across independent machines (**`0` GPU errors over `22 min` on M4 Pro and `11 min` on M3 Max**).
  - On **M6 32 GB (`Apple11`)**, switching the Metal 4 present filter to linear cleared `4 s` Metal 4 FSR 4 stalls completely (**`5 -> 0` stalls**).

---

## 3. TBDR HSR, Early-Z, Hardware Visibility Buffers & SIMD-Group Atomic Reduction (`Mullion #743`)

*(Losslessly migrated from `tbdr-pass-fusion.md` Section 5 + expanded with `Mullion #743` merged 2026-12-26 `a11bde2`, WWDC16 606, MSL v4.1 §5.1.2, and KosmicKrisp `KK_WORKAROUND_3/4/5/7`.)*

### Tiled Vertex Buffer (TVB) Overflow & Implicit Partial Renders
- **Mechanism (`apple_docs` WWDC20 10602 + `mac_verified_adjacent` Asahi/Honeykrisp `hk_cmd_draw.c`):** AGX bins post-transform vertex/mesh outputs + per-tile primitive lists into the **Tiled Vertex Buffer (TVB)**. Overflowing TVB mid-pass forces firmware to trigger a **Partial Render**: halting tiling, executing partial fragment shading + **`partial_eot` store** of active tile state to DRAM, reclaiming TVB, resuming tiling, and running **`partial_bg` load** from DRAM!
- **`Memoryless` Under Partial Render (`hypothesis`):** Because AGX must preserve active tile state across a partial render, a TVB overflow on a pass with `MTLStorageModeMemoryless` attachments risks forcing hidden transient DRAM spill backing (defeating zero-RAM and zero-BW benefits) or instability.
- **Mitigations:** Pack vertex/mesh varyings (`half`, `[[flat]]`), GPU frustum/cluster-cull before binning, avoid unnecessary layered shadow cascades in one massive pass, and if a pathological geometry pass still triggers Partial Renders, **an intentional pass split on compact intermediates beats a firmware Partial Render spilling all MRTs + Depth!**

### Hardware HSR Preservation, Early-Z Rules & Console Z-Prepass Decision Rule
- **Exact HSR / Early-Z Disruptors (`apple_docs` WWDC16 606 / WWDC20 + MSL v4.1 §5.1.2 + W3C `gpuweb #5351` Jan 2026):**
  1. **`[[depth(any)]]`, `[[depth(less)]]`, AND `[[depth(greater)]]`:** Verified directly by Apple's Metal engineer in `gpuweb #5351` (Jan 2026): **"Metal always disables early Z if you write depth"**; `less`/`greater` offer zero early-Z/HSR benefit over `any` on Apple Silicon Metal today!
  2. **`discard_fragment()` (alpha-test):** Forces fragment execution before visibility commit.
  3. **Fragment `device` UAV writes / atomics:** Any fragment memory write **disables forward-looking HSR** (AGX cannot discard a hidden opaque pixel ahead of a side-effecting fragment without proving ordering), and **without `[[early_fragment_tests]]`, disables Early-Z too**! **MSL v4.1 §5.1.2 Compile Law:** Declaring `[[early_fragment_tests]]` on a fragment shader that outputs `[[depth(...)]]` or `[[stencil]]` is a **compile error** (and `[[early_fragment_tests]]` is only legal when guest semantics guarantee zero `discard_fragment()` or depth write; verify on M5 `AGXG17C` with 3D texture writes).
  4. **`[[sample_mask]]` output & `alphaToCoverageEnabled`** (and watch KosmicKrisp `KK_WORKAROUND_5`/`7` zero-color-attachment MSAA `sample_mask` errata).
  5. **Alpha blending / changing color write masks mid-pass:** Flushes HSR for all queued opaque surfaces behind translucent primitives in that tile.
- **Mandatory Intra-Pass Draw Order:** (1) **All Opaque** (no CPU front-to-back sort needed; keep color write masks uniform) -> (2) **Alpha-Test / Depth-Feedback** -> (3) **UAV-Writing / Side-Effecting Fragment Draws** (scheduled strictly AFTER opaque geometry so they never break forward-looking HSR on the opaque base!) -> (4) **Translucent / Blended** (back-to-front).
- **Console Z-Prepass Keep-vs-Kill Rule:**
  - **KILL / SKIP:** Standard opaque G-Buffer or forward passes where depth is not read by pre-shading compute. Redundant Z-prepasses double vertex/tiler cost, double TVB Partial-Render risk, and force a Depth store+reload while HSR already eliminates opaque overdraw for free.
  - **KEEP / ADAPT:** (a) Dense alpha-tested foliage/fences (run cheap discard-only depth pre-pass, then shade heavy PBR with `MTLCompareFunctionEqual` and NO `discard_fragment()`), OR (b) when downstream compute (Hi-Z, SSAO/GTAO, compute light clustering) consumes depth prior to shading.

### Hardware Visibility Buffers & SIMD-Group Atomic Reduction (`Mullion #743` merged `a11bde2`)
Emulating D3D12 `D3D12_QUERY_TYPE_PIPELINE_STATISTICS` (`PSInvocations`) or occlusion counters via per-pixel `atomic_fetch_add` in every fragment shader destroys TBDR HSR/Early-Z across the entire frame!
1. **Use Hardware Visibility Result Buffers for Non-Discarding Single-Sample Draws (`apple_docs` + `Mullion #743`):**
   - Attach `MTLRenderPassDescriptor.visibilityResultBuffer` / `MTL4RenderPassDescriptor.visibilityResultBuffer` (8-byte aligned offset per query, **`256 KB` buffer size cap** -> `32,768` 64-bit slots).
   - Enable `[encoder setVisibilityResultMode:MTLVisibilityResultModeCounting offset:slot * 8]` (with `fragmentFunction = nil` for pure occlusion passes, or reusing hardware passing-sample counts directly as `PSInvocations` whenever the pixel shader is non-discarding and `sampleCount == 1`). Zero fragment memory writes -> **100% HSR & Early-Z preserved!**
2. **SIMD-Group Atomic Reduction (`32 -> 1`, `-96.875%` Atomic Traffic) When Counters Are Unavoidable (`Mullion #743`):**
   - For multi-sample or discarding pixel shaders where software counting is required, aggregate across the 32-lane SIMD-group **before** issuing a single global atomic update.
   - **CRITICAL Helper-Lane & Divergent-Ballot Guards (`fb611ea`, `KK_WORKAROUND_3` / `FB20113490`, `KK_WORKAROUND_4`):**
     - **Mask out helper lanes strictly** via `!simd_is_helper_thread()` (watch `fb611ea` MSAA helper-invocation loss and `KK_WORKAROUND_4` helper-lane predicate quirks!).
     - **Avoid divergent `simd_ballot(true)` on macOS 26 (`KK_WORKAROUND_3` / `FB20113490`):** use `simd_sum(active)` + `simd_or(1u << lane)` + `ctz(mask)` to pick the elected leader safely:
     ```metal
     // Safe SIMD-group additive counter (-96.875% atomic traffic; KK_WORKAROUND_3 safe on macOS 26)
     uint is_real = simd_is_helper_thread() ? 0u : 1u;
     uint group_count = simd_sum(is_real);
     uint active_mask = simd_or(is_real << simd_lane_id);
     if (group_count > 0u && simd_lane_id == ctz(active_mask)) {
         atomic_fetch_add_explicit(&stats->ps_invocations, group_count, memory_order_relaxed);
     }
     ```

### `[[raster_order_group(n)]]` Contention (`apple_docs`, `Apple 4-11`)
Up to **8** raster order groups (`0..7`) enforce primitive-order pixel interlock (`wait_pix`/`signal_pix`) at the exact same `(x, y)` location. Overlapping fragments stall at `wait_pix`, cutting SIMD occupancy under high overdraw. Use plain **`[[color(n)]]` programmable blending** (or fixed-function blend) for same-pixel color RMW whenever possible; reserve `[[raster_order_group(n)]]` for ordered same-pixel `device` buffer/OIT RMW, deferring the first ROG access as late as possible and assigning disjoint resources to distinct group indices.

---

## 4. Depth-Prepass Position Invariance & Defused FMA (`Mullion #730`)

### Exact FP32 FMA vs Separate `mul`+`add` Counterexample (`apple_docs`, MSL v4.1 §§1.6.3-1.6.4, §5.2.3.3, LLVM `fmuladd`)
Depth pre-pass Z-fighting happens when the depth-only vertex/mesh shader and the color-pass vertex/mesh shader optimize slightly differently (e.g., dead-code elimination or scheduling changes whether LLVM contracts `a * b + c` into a single fused `fma(a, b, c)` or separate `mul` + `add`):
- **Exact IEEE-754 FP32 Counterexample:** Let `a = 1.0f + 2^-23`, `b = 1.0f - 2^-23`, `c = -1.0f`.
  - **Fused `fma(a, b, c)`:** Exact product `1 - 2^-46`, plus `-1` -> **`-2^-46`** (nonzero).
  - **Separate `(a * b) + c`:** `a * b` rounds to `1.0f` first, plus `-1.0f` -> **`0.0f`**!
- **Measured Fix (`dttdrv/mullion #730`, merged 2026-12-26):** Across a 4,000-triangle depth-prepass equality test (`MTLCompareFunctionEqual`), defusing `mad` into separate `mul` + `add` across vertex/hull/domain/geometry position calculations lifted exact pixel parity from **`787,263 -> 999,615 / 999,615` (`100.0%`)** on **both Metal 3 and Metal 4**!

### Mandatory Dual Opt-In & Cross-Stage Compute/Object -> Mesh Rule (`apple_docs`)
1. **Dual Opt-In Trap (Silent No-Op Without Compile Flag!):** Marking `float4 pos [[position, invariant]];` in MSL is a **SILENT NO-OP** unless the host ALSO sets **`MTLCompileOptions.preserveInvariance = YES`** (Metal 3 `newLibraryWithSource:options:` AND Metal 4 `MTL4LibraryDescriptor.options`, or **`IRCompatibilityFlagPositionInvariance` `0x10`** in `libmetalirconverter` / MSC)!
2. **Cross-Stage Blind Spot (`[[invariant]]` Stops at Stage Boundaries!):** Metal's `[[invariant]]` attribute only constrains transformations inside one compiled vertex/mesh function; it does **NOT** guarantee bit-identical positions when a translator lowers Vertex/Hull/Domain/Geometry stages into **Compute -> Buffer -> Mesh** or **Object -> Mesh** chains!
3. **Defused FMA Rule Across All Position-Producing Stages:** Explicitly defuse FMA contraction across VS, HS, DS, GS, and Mesh position-output chains:
   - **Textual MSL:** `#pragma METAL fp contract(off)` (or `-ffp-contract=off`, or `MTLCompileOptions.mathMode = MTLMathModeSafe`; remember `MTLMathModeRelaxed` **permits** FMA contraction, whereas `MTLMathModeSafe` forbids unsafe contraction and honors IEEE rounding!).
   - **DXIL / AIR Lowering (`Mullion #730`):** Lower DXIL `mad` / `fmuladd` on position-chain operands to separate `fmul` + `fadd` instructions rather than `llvm.fmuladd` / `llvm.fma`.

---

## 5. Lossless Compression, `CAMetalLayer.framebufferOnly = true` & Fullscreen Render-Pass Law

*(Losslessly migrated from `tbdr-pass-fusion.md` Section 6 + expanded with primary-source v3.14 `CAMetalLayer.framebufferOnly` audit & analytical traffic math.)*

### Family-Gated Compression Matrix (`apple_docs`, Tech Talk `111431` + `mac_verified_adjacent`)
**Epistemic Precision:** Do **NOT** claim a fixed universal `%` FPS slowdown for setting `CAMetalLayer.framebufferOnly = false` (actual impact depends on resolution, refresh rate, SKU memory bandwidth, SLC hit rate, and whether the frame is bandwidth-bound vs ALU-bound). Instead, enforce Apple's exact lossless compression legality rules and evaluate the analytical uncompressed DRAM traffic delta!

| Texture Property / Usage Flag | `Apple 7-9` (M1-M4) | `Apple 10-11` (M5/M6, Universal Texture Compression) |
| :--- | :---: | :--- |
| `Private` `ShaderRead \| RenderTarget` (uncompressed) | **Compressed** | **Compressed** |
| **`MTLTextureUsageShaderWrite`** | **Decompressed** | **Compressed (`Tech Talk 111431`); DO NOT strip on Apple 10+!** |
| **`MTLTextureUsageShaderAtomic`** | **Decompressed** | **Decompressed (`apple_docs`: explicitly disables lossless)** |
| **`MTLTextureUsagePixelFormatView`** (cross-class cast) | **Decompressed** | **MUST declare for cross-class casts (`RGBA8 <-> R32/RG16`, `apple_docs` & `mullion 08e08be` M5 Pro corruption caveat!)** |
| Linear <-> sRGB view / `MTLTextureSwizzleChannels` | **Compressed (free!)** | **Compressed (free!)**; no `PixelFormatView` needed (`gpuweb #744`) |
| `X32_Stencil8` view of `Depth32Float_Stencil8` | Requires `PixelFormatView` | Requires `PixelFormatView` (`nxnative #106`, `gpuweb #6876`) |
| `MTLTextureUsageUnknown` / Buffer-backed linear texture | **Decompressed** | **Decompressed** |

### `CAMetalLayer.framebufferOnly = YES` & The Fullscreen-Triangle Render-Pass Law (`apple_docs` + `Mullion #187` + `vodka-macos #60`)
- **CRITICAL API CORRECTION (`MTLBlitCommandEncoder.copy` Is ILLEGAL on `framebufferOnly = YES`!):** Setting `CAMetalLayer.framebufferOnly = YES` restricts `drawable.texture.usage` strictly to **`MTLTextureUsageRenderTarget`**. Attempting `MTLBlitCommandEncoder.copyFromTexture:toTexture:`, compute `ShaderWrite`, or `ShaderRead` on a `framebufferOnly = YES` drawable **violates Metal validation and is illegal**!
- **Correct Pattern:** Keep **`CAMetalLayer.framebufferOnly = YES`** (preserving hardware lossless framebuffer compression AND Direct-to-Display scanout eligibility) and execute final presentation via a **single fullscreen-triangle render pass** (`MTLLoadActionDontCare`, `MTLStoreActionStore`) sampling your private offscreen scene/HUD texture (omitting `unknown`/`shaderWrite`/`pixelFormatView`/`shaderAtomic` on `MTLStorageModePrivate` `[.renderTarget, .shaderRead]` intermediates keeps them hardware-compressed too!).
- **Analytical Uncompressed DRAM Traffic Scale (e.g., 3x Neural FG Read/Write When `framebufferOnly = NO`, `RGBA8` 4 B/px vs `RGBA16F` 8 B/px @ 90-120 Hz):**

| Resolution | 1-Pass Uncompressed Write (`RGBA8` @ 90 Hz / `RGBA16F` @ 120 Hz) | 3-4 Pass Uncompressed Read+Write (`vodka-macos #60` HUD Snapshot + Composite) |
| :--- | :---: | :---: |
| **1080p** (`1920x1080`) | `0.75 - 1.99 GB/s` (`1.49 GB/s` 1x R+W `RGBA8` @ 90 Hz) | `2.2 - 7.96 GB/s` |
| **1440p** (`2560x1440`) | `1.33 - 3.54 GB/s` (`2.65 GB/s` 1x R+W `RGBA8` @ 90 Hz) | `4.0 - 14.16 GB/s` |
| **4K** (`3840x2160`) | `2.99 - 7.96 GB/s` (`5.97 GB/s` 1x R+W `RGBA8` @ 90 Hz) | `9.0 - 31.85 GB/s` |

- **3x FG Trade-Off (`vodka-macos PR #60`):** Clearing `framebufferOnly = NO` to snapshot the `t=1/3` HUD directly from the drawable works (`66.5m` / `90,140` frames on M5 Pro, `upscaling-nax-metalfx.md`), **but** gives up lossless drawable compression and Direct-to-Display scanout eligibility. Whenever you control the offscreen HUD/scene render targets, composite offscreen in a private compressed texture and present via the fullscreen-triangle render pass to keep `framebufferOnly = YES`!

### Compression Calibrations & Safe Physical-Interval Hoisting (`srt54558 #269`, `vodka-macos`, `Mullion #514`, `Bloodborne Mac PR #33`)
- **Base M5 Compression Sensitivity (`srt54558 #269`):** Warm-up-controlled base M5 synthetic probes link lossless RT compression sensitivity to `PixelFormatView` rather than `ShaderWrite` (un-warmed probes produced a false `55%` GPU clock-ramp gain; always warm clocks before synthetic compression A/Bs).
- **Single-Sample 4K->720p HUD Compositor (`vodka-macos 11095dc`) & P3 `sRGB` (`WinMac #37`):** Samples 4K RGBA8 HUD once into a persistent `1280x720` plane for `2x` two-picture compositing (exact `3:1` center-texel parity at 720p; presenter pool `98 -> 70 MiB`, `-28.1 MiB`; M5 Pro composite `0.435 -> 0.195 ms` Metal 3 / `0.429 -> 0.185 ms` Metal 4). On P3 wide-gamut displays (`WinMac #37`), map `B4G4R4A4 -> RGBA8Unorm` and set `CAMetalLayer.colorspace = sRGB` to avoid washed-out/oversaturated HUD output.
- **Typed-View Probe (`vodka-macos c1bdbde` & `42ac17f`, calibrated by `MetalWatch #25`):** Probes `R32_UINT` writer + `RGB9E5` sampled views across `2,176` mip/volume/cube samples in a separate process (`20 -> 0` staged alias copies/frame; D3DMetal-only). **CRITICAL CAVEAT (`MetalWatch #25`, M4 Pro 24 GB):** `c1bdbde` packed lighting views crashed open world after `~2 min` on M4 Pro 24 GB (Metal 4 GPU page faults; Metal 3 broken geometry + hang; stable off); `vodka-macos 42ac17f` now probes Metal 4 before opting in.
- **16-px Reflection Alignment & `12x12` Halo Scratch (`vodka b419376` + `larp #5225`):** Unaligned scaled targets (non-multiples of 16 px, common on 16:10 MacBook viewports like `1512x982` or `853x480`) cause repeating reflection stripes; full-res `8x8` reflection groups with 2-texel halos require `12x12` scratch (stride `16`, `4,608 B` vs `1,536 B`).
- **`optimizeContentsForGPUAccess:` ROI (`apple_docs`) & Safe Pre-Bind Migration (`Bloodborne Mac PR #33`, `ForjaVI #13`):** `Private` textures filled via render passes or `copyFromBuffer:toTexture:` compress automatically. Call `optimizeContentsForGPUAccess:` only once after CPU `replaceRegion:` on static `Shared` textures; never on `Private` RTs, BC/ASTC, or CPU-readback targets. Strip `ShaderWrite` only on `![device supportsFamily:MTLGPUFamilyApple10]` (`Bloodborne Mac PR #33` lifted M3 Pro 18 GB 1440p `28.5 -> 40.2 FPS`) and `PixelFormatView` when no cross-class cast is predicted; upgrade out-of-pass via GPU copy + residency update.

### Safe D3D12 Prelude Hoisting (`HoistedCopy` / `cs_hoist_try`) Under Physical Aliasing
`Mullion #514` (`HoistedCopy`) cut copy benches `6.8x-147x` and `nxnative` `cs_hoist_try` cut render/compute encoders (`149 -> 129` / `28 -> 8`). **Handle-equality checks fail silently under DX12 `CreatePlacedResource` heap aliasing and Mach `mach_vm_remap` slabs.** Resolve every access of candidate prelude operation `O` and open-pass prefix `P` to canonical semi-open physical intervals:
`PhysInterval = (storage_domain, backing_id, byte_start, byte_end)` + `alias_epoch` (using full allocation range for opaque tiled textures across distinct aliases; refining by `(mip, slice, plane)` only within one non-aliased allocation outside the sparse mip tail).

```text
Hoist O ahead of open-pass prefix P ONLY IF ALL 6 hold:
  1. No RAW: W_phys(P) intersect R_phys(O) == empty   (a.start < b.end && b.start < a.end on same backing_id)
  2. No WAR: R_phys(P) intersect W_phys(O) == empty   (prevents O overwriting inputs still read by P!)
  3. No WAW: W_phys(P) intersect W_phys(O) == empty
  4. Bindless / indirect escape hatch: if O or P has unconstrained bindless UAV/raw-pointer writes or unknown
     indirect ranges, over-approximate to writable pool and FORBID hoisting (nxnative #213).
  5. Barrier fence: any D3D12_RESOURCE_BARRIER_TYPE_ALIASING, global Enhanced Barrier (SYNC_ALL / LAYOUT_UNDEFINED),
     fence, query, predication, or indirect-arg dependency acts as an impassable hoist stop.
  6. Immutability & cross-VA visibility: dynamic upload-ring slices must stay immutable until P completes;
     add MTL4VisibilityOptionResourceAlias on Metal 4 across mach_vm_remap dual-VA aliases.
```

Keep FIFO order among hoisted ops in the prelude (`MTL4ComputeCommandEncoder` runs blit + compute in one encoder).

---

## 7. v3.15 Metal 3 vs Metal 4 Queue Teardown, Residency Attachment, Sync Traps & Frontier Hypotheses

### 7.1 Fatal Queue Teardown, Cross-Queue Fence Freezes & Split-CB Drains (`WinMac #648/#578/#388`)
- **`iogpu == 14` Fatal Queue Replacement & `MTLResidencySet` Exit Teardown (`WinMac #648`, `mac_verified`):** Leaving resident sets attached across GPU halts (`iogpu == 14`) or process shutdown caused `20 s` exit hangs and stranded `~12.5 GiB` of wired GPU memory. Replacing faulted queues cleanly and explicitly tearing down / detaching all `MTLResidencySet` instances on halt/exit dropped stuck exit memory from **`~12.5 GiB -> ~1,129 MiB`** and eliminated the `20 s` hangs.
- **Cross-Queue `MTLFence` `~10 s` Freezes on `Apple10`/macOS 26 (`WinMac #578`, `mac_verified`):** Signaling/waiting an `MTLFence` across two distinct `MTLCommandQueue`s is invalid/broken under `Apple10`/macOS 26, inducing **`~10 s` GPU freezes every `~3 s`**. Replace every cross-queue `MTLFence` with a **per-producer monotonic `MTLSharedEvent`** (`encodeSignalEvent:` / `encodeWaitForEvent:`).
- **Metal 3 Split-CB `MTLFence + MTLSharedEvent` `>200 ms/f` Stall on `Apple9` (`WinMac #388`, `mac_verified`):** Mixing `MTLFence` and `MTLSharedEvent` across split Metal 3 command buffers stalled `Apple9` **`>200 ms/frame`**. Replacing the mixed pattern with a clean GPU-event drain cut drain latency **`0.29 -> 0.05 ms/drain` (`-82.8%`)**; on Metal 4, commit **`7f3814e`** resolves cross-alias visibility natively via `MTL4VisibilityOptionResourceAlias`.

### 7.2 Metal 4 Queue-Level `MTLResidencySet`, Slot Retirement & Apple9 Zero-Init Erratum (`Mullion #794/#798/#783/#805`)
- **Attach Device `MTLResidencySet` Once to the Metal 4 Queue (`Mullion #794/#798`, merged, `mac_verified_adjacent`, M5 Pro):** Attaching temporary per-CB heaps on Metal 4 caused the Metal 4 runtime to discard command buffers referencing recycled heaps (`8,198` exhausted-counter retries!). Attaching the long-lived device `MTLResidencySet` **once to the `MTL4CommandQueue`** (with unified split completion groups and explicit sync-rejection handling) cut CB allocations **`9,604 -> 1,292` (`-86.5%`, `8,312` reused)** on M5 Pro and stopped the `8,198` retries.
  - **Measured Caveat (`#794/#798`):** On Direct3D 9-11 workloads, the Metal 4 path still measured **`+3.11%` wall / `+9.93%` CPU** vs Metal 3 - benchmark Metal 3 vs Metal 4 per title before flipping defaults.
- **Shared Submission Slot Retirement & Pre-Encode Fence Reservation (`Mullion #783`, `mac_verified_adjacent`):** Reserve monotonic fence values **before** command encoding starts and retire shared submission slots uniformly on completion so out-of-order async encodes cannot reuse an in-flight slot.
- **`Apple9` Compressed Private Committed Texture `0xffff00ff` Read Without `CREATE_NOT_ZEROED` (`Mullion #805`, `mac_verified_adjacent`):** On `Apple9` (M3/M4), a private committed compressed texture created without `D3D12_HEAP_FLAG_CREATE_NOT_ZEROED` can read deterministic garbage **`0xffff00ff`** before its first clear/write unless explicitly zero-cleared by the translator on creation.

### 7.3 Transient Fault Recovery, DVFS Settle Guards & Metal 3 vs Metal 4 / Inline-Bind Reality (`FDS v1.1.0/#35`, `vodka-macos #55/#59`)
- **Transient Loading-Fault Fast-Sync Recovery State Machine (`FDS v1.1.0`, `efeffc35`, `mac_verified`):** Instead of permanently degrading to a heavy conservative sync mode after a single transient loading-screen GPU fault, implement a bounded recovery state machine that temporarily elevates sync safety during the fault window and automatically restores fast-sync once consecutive frames complete cleanly, reclaiming **`4.5 - 6.5 ms/f` GPU** on `32+ GB` Macs.
- **Post-Menu 30 FPS DVFS Clock-Ramp Settle Guard (`FDS #35`, `mac_verified`):** Immediately after exiting a capped 30 FPS menu, Apple Silicon GPU clocks are still downclocked; probing heuristics during that ramp misclassify hardware speed. Wait **`AUTO_PROBE_WAIT = 60` settled frames** after menu transitions before locking runtime heuristics, and skip redundant static BLAS rehydration on scene resume.
- **D3DMetal Metal 3 Beats Metal 4 on Live Traversal & Occlusion (`vodka-macos #55` & `35be3c45`, `mac_verified` `FG=0`):** Under D3DMetal, **Metal 3 outperformed Metal 4**: **`30.2 vs 29.4 FPS`**, `p95` **`41 vs 47 ms`**, and `>50 ms` hitches **`36 vs 143` (`-74.8%`)**, while Metal 4 occlusion queries **hung `7 / 7` times**. Keep Metal 3 as the stability baseline on D3DMetal stacks until Apple fixes Metal 4 occlusion hangs.
- **Debunking `LARP_INLINE_COMPUTE_V2` / `INLINE_GRAPHICS_BIND` Under Uncapped `FG=0` (`vodka-macos #59`, `mac_verified` `FG=0`):** On uncapped M5 Max (`FG=0`), stock ran **`35.22 / 35.88 FPS`** vs inline **`35.83 FPS`**, while **`1%` lows regressed `25.0 -> 20.5 FPS`** at **`99.9%` GPU activity** - debunking claimed inline-binding FPS gains and confirming the scene is strictly GPU-saturated.

### 7.4 Metal 4 Frontier Hypotheses (`TIER-B` - `hypothesis`, 60-Min `FG=0` ABBA Required)
1. **Stage-Narrow `Dispatch -> Fragment` Barriers & Intrapass Compute/Blit Fusion (`apple_docs` laws + `hypothesis`):** Narrow over-broad `All -> All` Metal 4 barriers strictly to `MTLStageDispatch -> MTLStageFragment` (or exact producer/consumer stages) and fuse consecutive compute+blit steps inside one `MTL4ComputeCommandEncoder`. **Two Non-Negotiable Apple Laws:** (a) Metal 4 barriers are **non-transitive** (A->B and B->C do NOT order A->C unless A->C is also expressed or stage-covered); (b) **intrapass barriers cannot target `Fragment` or `Tile` stages** inside a compute encoder (only encoder-to-encoder or render-pass barriers sync fragment/tile work).
2. **Lock-Free `.suspending` / `.resuming` Parallel Render Encoding + Pre-Encoded `MTL4ArgumentTable`s (`hypothesis`):** Record wide draw ranges in parallel across P-cores using `.suspending` / `.resuming` `MTL4RenderCommandEncoder` segments backed by pre-encoded `MTL4ArgumentTable` descriptors and per-thread `MTL4CommandAllocator`s (`cpu-wall-hle-offloads.md`), measuring `submit_busy` vs `T_idle` (`streaming-upload-cpu-sync.md`).
3. **Dependency-Proven Two-Frame Overlap (`WinMac #810`-Derived `hypothesis` + FG Caveat):** Overlapping non-conflicting early work from frame `N+1` with tail work of frame `N` showed `40 -> 36.2 ms` on `>=32 GB` M3/M4 in `WinMac #810`, **CAVEAT: the upstream `#810` harness had Frame Generation enabled**, so native (`FG=0`) benefit is **unproven**. Require strict dependency-graph proof (zero cross-frame RT/UAV aliasing), **never pack fence-waiting work into the same encoder/CB as early-runnable work**, and run a 60-minute `FG=0` ABBA on `>=32 GB` Macs before promoting.

---

## 8. v3.16 AGX Dual-VA Incoherence Law, 2-Program Alias Barriers, Apple7/8 Metal 4 RT Trap & Allocation-Identity Planner

### 8.1 AGX Dual-VA Same-Page Stale-Read Silicon Law (`BareMetalVI #1237/#1241`, `mac_verified` Critical Trap)
- **Measured Silicon Invariant (`M4`):** When two separate `newBufferWithBytesNoCopy:` Metal buffers map **different GPU virtual addresses (dual VAs) over the exact same underlying physical pages**, AGX GPU caches treat them as distinct address spaces and read **`65,536 / 65,536` stale words** across the alias boundary.
- **Sync Matrix (`40/40` vs `0/40`):** Memory barriers, encoder splits, command-buffer splits, and even plain **`MTLEvent`** signal/wait failed **`40 / 40`** trials with stale reads across the dual-VA alias. Only a cross-queue/host-visible **`MTLSharedEvent`** or explicit **CPU completion wait** achieved **`0 / 40`** stale reads.
- **Engineering Law:** Never create duplicate `bytesNoCopy` Metal buffer handles over overlapping physical guest memory pages; map each physical slab through **one canonical GPU VA / single `MTLBuffer`** with byte offsets (or pay full `MTLSharedEvent` cache-flush cost at every cross-VA handoff).

### 8.2 Surgical 2-Program Metal 4 Alias Barriers & `encoder` Mode Caveat (`WinMac #893/#860`, `mac_verified`)
- **2-Program Alias Barrier Reduction (`WinMac #893`, `06fe588`, merged `v0.1.22`):** Enabling **`WINMAC_MTL4_ALIAS_BEFORE=1`** replaces blanket alias synchronization (**`~84` alias barriers/submit**) with surgical alias barriers strictly before **2 compute programs** (meshlet cull + `CS_PackInstances`), cutting alias barriers **`-99.4%`** and reclaiming **`0.5 - 1.2 ms` GPU** on M5 Max without triggering `Apple9` alias hangs.
- **Warning on `encoder` Alias Mode (`WinMac #860`):** `encoder`-level alias synchronization is **NOT independently hang-free on M3 Pro** - it logged **`2` `iogpu=3` errors** even with `DIRECT_INDIRECT_COMPUTE=0` and froze one M3 Pro on `9628ba7`. Keep `WINMAC_MTL4_ALIAS_BEFORE=1` scoped to verified consumer boundaries rather than assuming `encoder` mode eliminates `Apple9` hangs.

### 8.3 Apple7/8 Metal 4 Silent Software-RT No-Op & Cross-Queue Relocation Race (`Mullion #513`, `vodka-continued #849`)
- **`Apple7`/`Apple8` Metal 4 Silent Software-RT No-Op (`dttdrv/mullion #513`, merged, `mac_verified_adjacent`):** On M1/M2 (`Apple7`/`Apple8`), running D3D12 software ray tracing on the Metal 4 backend fails **silently with zero Metal error**, returning **`45,048` wrong rays** and **`0` compacted acceleration-structure size**.
  - **Fix:** Gate Metal 4 RT strictly on **`[device supportsFamily:MTLGPUFamilyApple9]`** and fall back cleanly to **Metal 3** on `Apple7`/`Apple8` while preserving Feature Level `12_2`.
- **Cross-Queue Relocation Data-Loss Race (`vodka-continued #849`, `TIER-C` / `pc_verified_mac_untested`):** Relocating or compacting a resource on a transfer/copy queue while a graphics/compute source queue still has in-flight writes causes silent data loss; always serialize relocation behind the source queue's completion fence (`MTLSharedEvent`) before issuing copy/rebind.

### 8.4 Frontier Hypothesis (`B-316-03`, `TIER-B`, `hypothesis`): Single-Canonical-VA / Allocation-Identity Alias Dependency Planner
- **Mechanism:** Eliminate dual-VA AGX incoherence (`#1237`) structurally by keying every resource/view binding off `(allocation_id, physical_byte_range)` under one canonical `MTLBuffer` VA, and drive Metal 4 `MTL4UpdateFence` / alias barriers from an exact interval-overlap dependency graph so only genuine physical-range consumers emit `#893`-style barriers.
- **60-Minute Validation Test:** Run a dual-view stress probe (`0/40` stale reads without `MTLSharedEvent` flush overhead) plus 60-minute `FG=0` driving ABBA on M3 Pro (18 GB) and M5 Max measuring barrier count, GPU ms, and `0` `iogpu=3` hangs.

## 9. v3.17 Metal 4 vs Metal 3 `MTLEvent` Timeout Asymmetry, Dual Retirement Accounting & Async FG Sync

### 9.1 Metal 4 vs Metal 3 `MTLEvent` Timeout Asymmetry & Silent `q4` Stalls (`Hayt #155`, `WinMac #909/#914`, `apple_docs` + `mac_verified`)
- **Primary Timeout Asymmetry (`apple_docs`, `MTLEvent` / `MTL4CommandQueue`):**
  - On **Metal 4**, `MTL4CommandQueue.waitForEvent(_:value:)` **silently unblocks subsequent queued work** after an event wait timeout (`iogpu=0`, zero Metal command-buffer error), letting unsynchronized passes race or leaving present stalled with no GPU fault code.
  - On **Metal 3**, `MTLCommandBuffer.encodeWaitForEvent(_:value:)` **terminates the waiting command buffer** on timeout (observed as a `~4001 ms` present stall with explicit timeout completion).
- **Metal 4 Hazard & Validation Blindspots (`apple_docs`):**
  - **`MTLResource.hazardTrackingMode` is ignored on Metal 4:** Automatic Metal 3 hazard tracking does not fire on Metal 4 queues; every cross-pass or cross-encoder dependency requires explicit Metal 4 barriers, fences, or events.
  - **`MTL_DEBUG_LAYER_VALIDATE_UNRETAINED_RESOURCES` covers Metal 3 only:** Do not assume the unretained-resource debug layer catches Metal 4 allocator, residency-set, or buffer lifetime bugs.
- **Single-Producer Monotonic `MTLSharedEvent` Law:** Independent event producers (e.g., main compute/graphics queue vs async FG or present queue) must **never** share one monotonic `MTLSharedEvent` counter; out-of-order signals unblock waits prematurely or deadlock downstream consumers.
- **Cross-Queue Handoff Gate & `8 s` Watchdog (`Hayt #155`, `c7c9fae`, merged, `mac_verified`):**
  - Serialize handoff between the Metal 4 main queue (`q4`) and the Metal 3 Redstone command buffer (`rcb`) through an explicit cross-queue handoff gate (`HG_RS`).
  - Pair it with an **`8 s` monotonic stall watchdog (`MTL4_SILENT_STALL_NS`)** using `trylock` wait slicing so silent zero-`iogpu` `q4` stalls are detected and recovered cleanly well before the `30 s` fatal crash watchdog triggers.

### 9.2 Dual Retirement Accounting (`logical_completion` vs `physical_retirement`)
- Split every submission's retirement state into two distinct monotonic watermarks:
  1. **`logical_completion`:** CPU-visible progress advance (including synthetic watermark/event wakeups injected during fatal queue replacement or timeout recovery to unblock waiting host threads).
  2. **`physical_retirement`:** Confirmed hardware GPU retirement from the original queue (`MTLSharedEvent` GPU signal or completed handler on non-faulted execution).
- **Hard Reclamation Law:** A synthetic `logical_completion` wake during queue replacement or stall recovery must **NEVER** authorize `MTL4CommandAllocator.reset()`, `munmap()`, or uniform/TLAB buffer reuse. Quarantine displaced allocators, `MTLResidencySet`s, and semaphores until confirmed `physical_retirement` (or hold them quarantined across fatal recovery) to prevent live AGX DMA UAF.

### 9.3 Async Metal 4 FG Synchronization (`Hayt #120`, merged `v0.3.0`, `mac_verified`, FG-Only)
- Moving Redstone display handoff off the main graphics queue onto `rcb` + a dedicated **`mtl4_fg_ev`** eliminated main-queue synchronization stalls in 60-second warm A/B testing on **M4 Max**:
  - Main-queue Redstone waits: **`2,004 -> 0`**
  - Display wait: **`5.1 -> 2.6 ms`**
  - Present CPU (`present_ms`): **`2.17 -> 0.72 ms`** (**`-66.8%`**)
  - Worst frame: **`45 -> 41 ms`**
- *Scope note:* Strictly a Frame Generation display-handoff optimization (`0 ms` impact when `FG=0`).

### 9.4 Verified Dead End: `WINMAC_MTL4_ALIAS_BEFORE=1` Alone Does Not Prevent Silent Present Stalls (`WinMac #914`, `mac_verified`)
- In a controlled **9-minute M4 Max gameplay test (`WinMac #914`)**, enabling **`WINMAC_MTL4_ALIAS_BEFORE=1`** alone did **NOT** prevent zero-`iogpu` silent present stalls.
- **Lesson:** `#893`'s surgical 2-program alias barriers eliminate blanket alias overhead and `Apple9` alias hangs, but silent zero-`iogpu` Metal 4 present stalls require cross-queue event isolation (`HG_RS`), the `8 s` monotonic stall watchdog (`Hayt #155`), and dual retirement accounting.

---

## 10. v3.18 Metal 4 Mid-CB Scratch Lifetime, Surgical RT Alias Barriers, Per-Encoder Hazard Tracker & HSR Pipeline Stats

### 10.1 Submission-Wide Mid-CB Scratch Lifetime (`Hayt #218`, `WinMac #950`, `apple_docs` + `mac_verified`)
- **Mid-CB Split UAF Hazard (`Hayt #218`, merged, `bridge/metal/mtl4-cmd-submit.h`):** When a Metal 4 submission flushes mid-way (`M4_FLUSH_MID_CB` triggered by `blas_cb_count >= 128`, `K_DRAIN`, or upscale splits), releasing or unresidenting shared transient `scratch`, transient `rt_scratch`, or replaced `rect_scratch` on the first CB's completion list pulls live backing out from under later CBs in the same submission.
  - **Fix (`Hayt #218`):** Move shared submission scratch into submission-wide **`sub_retain`** and **`sub_unres`** arrays untouched by `M4_FLUSH_MID_CB` until the final CB of the submission completes (routing `sub_unres` through `defer_unresident` on `!ok && mid_committed`).
  - **Sibling Pattern & `err_serial` Hole Warning (`WinMac #950` `M4Parts`):** Refcounting submission parts (`M4Parts`) addresses the same split lifetime; **watch for `err_serial` holes in fixed-size completion bitsets (`mtl4_comp_done[64]`)** where an erroring/skipped serial stalls watermark advancement and strands live parts!
  - **Epistemic Precision (`apple_docs`):** `MTLResidencySet.removeAllocation` + `commit()` is **unsynchronized with in-flight command buffers** (always defer behind confirmed GPU retirement); treat `iogpu=3` / `iogpu=14` driver codes strictly as **field telemetry**, NOT as specification proof that residency removal was the sole root cause.

### 10.2 Apple9 Surgical Intra-Encoder `ResourceAlias` Before RT Decode/Build (`WinMac #944`, merged, `mac_verified`)
- On **Apple family 9 (M3/M4)** with launcher default `WINMAC_MTL4_ALIAS_VISIBILITY=0`, title compute dispatches (`K_DISPATCH` / compute `K_INDIRECT`) writing dynamic geometry through aliased GPU addresses can leave stale cache lines when `K_RT_DECODE`, `K_RT_POSITIONS`, or `K_BUILD_BOTTOM` reads that memory through its wrap `MTLBuffer` inside the same `MTL4ComputeCommandEncoder` (causing flashing water/foliage blocks and GPU faults under `WINMAC_METAL_RT=only`).
- **Fix (`alias-before.h` `rt_alias_barrier_needed()` + `M4_RT_ALIAS_BEFORE`):** Track `ce4_rt_alias_due` on title compute dispatches inside the open encoder (reset on open/close) and emit ONE surgical intra-encoder `barrierAfterEncoderStages:MTLStageDispatch beforeEncoderStages:(MTLStageDispatch | MTLStageAccelerationStructure) visibilityOptions:MTL4VisibilityOptionResourceAlias` only before RT decode/positions/BLAS builds (`~0.76/frame`), dropping Apple9 faults **`33 -> 0`** without re-enabling global alias visibility.

### 10.3 Inline 64-Slot Per-Encoder `metal4_hazard_tracker` (`dttdrv/mullion #839`, merged, `mac_verified_adjacent`)
- Replaces unconditional Metal 4 `barrierAfterEncoderStages:beforeEncoderStages:` calls after every blit/AS command in `read_blit_commands` / `read_acceleration_commands` with an inline **64-slot `metal4_hazard_tracker`** (`reads[64]`, `writes[64]`):
  - Emits barriers strictly on RAW/WAW/WAR byte-range overlap, stage transitions (blit <-> AS <-> compute), 64-slot overflow, or `force_barrier`.
  - Placement non-aliasable `MTLHeap`s key exact placement ranges; aliasable/non-placement heaps cover the full heap with `MTL4VisibilityOptionResourceAlias`.
  - TLAS builds serialize after earlier AS writes and latch `has_tlas_reads` for BLAS WAR safety against subsequent AS/heap writes.
  - **Measured Impact:** Cuts Metal 4 blit barrier overhead **`-28.9%`** with zero Metal 3 behavior change.

### 10.4 Preserving TBDR HSR & Default Early Depth Under D3D12 Pipeline Statistics Queries (`dttdrv/mullion #857`, `mac_verified_adjacent`)
- **Exact Hardware/Spec Law (`apple_docs` + MSL v4.1 §5.1.2):** Emulating D3D12 `D3D12_QUERY_TYPE_PIPELINE_STATISTICS` (`PSInvocations`) via software fragment buffer writes disables TBDR Hidden Surface Removal AND **disables default early depth tests UNLESS `[[early_fragment_tests]]` is explicitly declared** (engines keeping a query open all frame, such as `bgfx`, pay that penalty on every opaque pixel!).
- **Strict 16-Clause `MTLVisibilityResultModeCounting` Gate (`d3d12_pipeline_graphics.cpp` `pixels_from_visibility`):** Because hardware **`MTLVisibilityResultModeCounting` counts passing samples, NOT shader invocations**, substituting Metal's zero-cost hardware visibility count is sound **ONLY** when passing samples equal pixel-shader runs (`D3D11.3 §20.4.7`): bound `PS.pShaderBytecode`, no mesh/tessellation/GS/stream-out/conservative/quad-lines/diamond-lines/culls/emulated-depth-bounds/alpha-to-coverage, `SampleDesc.Count <= 1`, `!ForcedSampleCount`, `(sample_mask & 1)`, no `Discards` / `DepthOutput` / `HasCoverageOutput` / `FineShading` / `UAVSlotMask`, no bindless resource heap (`ResourceHeapQword == ~0u`), and no coarse shading (`SamplesAreRuns()`).
- **Measured Impact (M1 Pro `Apple7`):** Lifted affected workloads **`+16% to +28%`** by restoring hardware TBDR HSR and default early depth tests.
