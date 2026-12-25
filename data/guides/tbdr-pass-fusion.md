# TBDR Pass Fusion, Indirect Splits, Tile Limits & Lossless Compression (M1-M6)

> **Blueprint `v1.12` · `Playbook v3.13` · `Schema 2.1` (Updated 2026-12-25):** Hardware tile, mesh, MSAA, ICB, and barrier limits are `apple_docs`/`guest_exact` (Metal Feature Set Tables Oct 23, 2026, Metal 3/4 SDK headers & Tech Talk `111431`, MSL Spec, W3C `gpuweb #5351`, `wgpu`, D3D12 Enhanced Barriers, D3D11.3 15.4.1). Console-port behavior comes from `mac_verified` traces (`srt54558 1166ea8/600936f/76fe144/c412bb596/#31/#59/#114/#162/#166/#211/#250/#252/#269/#280/#307/#321/#329`, `0xjohnny #83`, `MetalX 8d83d80`, `WinMac d217a8a/#37/#158/#164`, `rustory-vi 6dc5e48`, `ForjaVI #13/#14/#16`, `BareMetalVI #8/#1008`, `ZverDVD 71e49fc`, `larp-macos 5e39f95`, `zzoko 0024`, `vodka-macos 11095dc/c1bdbde/42ac17f/#9`, `MetalWatch #25`, `florida-driving-sim v0.1.1`, `vodka b419376`, `larp #5225`). Adjacent evidence (`mac_verified_adjacent`) names its workload (`dttdrv/mullion #514/#538/#554/#559/#560/#583/#584/#590/#625`, `AnyPS5-ARM #248/#250/#257`, `Bloodborne Mac PR #33`, `nxnative`, `MacBox #43`, `KosmicKrisp`, `MoltenVK`, Asahi/Honeykrisp). Unproven Metal behaviors remain `hypothesis`.

## 1. TBDR Realities, Hardware Limits & Tile Format Expansion (`Apple 7-11`)

Apple Silicon GPUs (`Apple 7` M1, `Apple 8` M2, `Apple 9` M3/M4, `Apple 10` M5, `Apple 11` M6) run each render pass in two phases: **Tiling** (vertex/object/mesh shaders bin primitives into the Tiled Vertex Buffer) and **Fragment** (shading each tile in on-chip SRAM). Unnecessary pass splits flush RTs to DRAM and reload them.

### Three Myths to Kill Before Coding
1. **`MTLStorageModeMemoryless` legality (`apple_docs` + `mullion #583`):** `Memoryless` supports **`MTLLoadActionClear`** + `DontCare` and **`MTLStoreActionMultisampleResolve`** + `DontCare`; `Load`/`Store` require DRAM. `mullion #583` (`mac_verified_adjacent`) creates qualifying non-sampled 2D RTs/DSVs as `.memoryless` and materializes `Private` backing lazily before any first load, store, copy, or depth-bounds read.
2. **Multi-GiB RT savings:** 1x 4-MRT G-Buffer (`24 B/px`) + `D32S8` (`8 B/px`) is `63.3 MiB` (1080p) / `253.1 MiB` (4K). `1.5-3.0 GiB` savings require pairing `Memoryless` with `MTLHeapTypePlacement` aliasing (`mach-vm-uma.md`) + Retina 2x decoupling.
3. **AGX fixed-function ROP blend myth (`mullion #559`):** AGX blends via compiler-appended `ld_tile`/`st_tile` epilogues across `RGBA16F`/`RG11B10F`/`RGBA32F` (`Apple 7-11`). **Always use Metal pipeline descriptor float blending** (`mullion #559`: beats manual `[[color(n)]]` fetch by **`-7.3%` GPU, `-11.3%` CPU, `-23.7%` cold PSO**).

### Exact `Apple 7-11` Hardware Limits (`apple_docs`, Metal Feature Set Tables Oct 23, 2026)

| Official Table Row (Oct 23, 2026) | `Apple 7` (M1) | `Apple 8` (M2) | `Apple 9` (M3/M4) | `Apple 10` (M5) | `Apple 11` (M6) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Max color render targets / pass | `8` | `8` | `8` | `8` | `8` |
| **Max implicit imageblock allocation (fn. 6)** | **`128 KiB`** | **`128 KiB`** | **`256 KiB`** | **`256 KiB`** | **`256 KiB`** |
| **Max explicit imageblock allocation (fn. 6)** | **`32 KiB`** | **`32 KiB`** | **`32 KiB`** | **`32 KiB`** | **`32 KiB`** |
| Max total threadgroup memory allocation | `32 KiB` | `32 KiB` | `32 KiB` | `32 KiB` | `32 KiB` |
| Max implicit / explicit bytes per px per sample | `128 B / 64 B` | `128 B / 64 B` | `128 B / 64 B` | `128 B / 64 B` | `128 B / 64 B` |
| Max MSAA sample count / 2D texture dim | `4x / 16,384` | `4x / 16,384` | `4x / 16,384` | **`8x / 32,768`** | **`8x / 32,768`** |
| Max tile size: `1x, 2x` / `4x` / `8x` MSAA | `32x32 / 32x16 / -` | `32x32 / 32x16 / -` | `32x32 / 32x16 / -` | `32x32 / 32x16 / 16x16` | `32x32 / 32x16 / 16x16` |
| **Indirect mesh args & ICB mesh draws (p. 4)** | **No** | **No** | **Yes (HW)** | **Yes (HW)** | **Yes (HW)** |
| **Max threadgroups per mesh grid (p. 9, fn. 10)** | **`1,024`** | **`1,024`** | **`1,048,575`** (2^20 - 1) | **`4,194,303`** (2^22 - 1) | **`4,194,303`** (2^22 - 1) |
| ICB raster + depth/stencil state (p. 5) | No | No | No | **Yes** | **Yes** |

- **Footnote 6 Shared-Pool Trap:** `imageblock_bytes + threadgroup_bytes <= cap` (`128 KiB` `Apple 7-8` / `256 KiB` `Apple 9-11` implicit, TG `<= 32 KiB`; **`explicit_imageblock + threadgroup <= 32 KiB` across M1-M6**, never `32 + 32`).
- **4x MSAA M1/M2 Cliff:** At `32x16` (`2,048` samples/tile), `Apple 7-8` (`128 KiB`) fits `64 B/sample` before dropping to `16x16`; `Apple 9-11` (`256 KiB`) fits `128 B/sample` at `32x16` (and at `16x16` 8x MSAA on `Apple 10+`).
- **Tile Size & Apple8 Viewport Guard-Band (`mullion #590`):** Leave `tileWidth = tileHeight = 0` (`32x32` / `32x16`; `16x16` 4x's tile count). On `Apple 8` (M2), `16,384`-px viewport guard-band math silently drops draws when `origin + 1.25 * size > ~28,672`; remap oversized viewports onto `[0, largest]`.

### Implicit Tile-Memory Format Expansion & Padding (`apple_docs` + `wgpu` / `gpuweb #5460`)

Implicit color attachments **do NOT match DRAM byte widths** (`total = roundUp(total, align) + tileBytes <= 128`, enforced without debug layer on macOS 26+ SDK):

| Pixel Format | DRAM Size | **Implicit Tile Cost / Sample** | **Tile Align** | Engineering Consequence |
| :--- | :---: | :---: | :---: | :--- |
| **`RGBA8Unorm`/`sRGB`, `BGRA8Unorm`/`sRGB`, `RGBA8Snorm`** | `4 B` | **`8 B` (2x expanded!)** | `1 B` | **Major trap:** 4x `RGBA8Unorm` = `32 B/sample` (same tile cost as 4x `RGBA16Float`). |
| **`RG11B10Float`, `RGB10A2Unorm`** | `4 B` | **`8 B` (2x expanded!)** | `4 B` | Note: MSL *explicit* imageblock packed wrappers (`rgba8snorm<T>`, `rgb10a2<T>`, `rg11b10f<T>`) pack to `4 B`. |
| **`RGBA8Uint`, `RGBA8Sint`, `RG16Float`, `R32Float/Uint`** | `4 B` | **`4 B` (no expansion)** | `1 / 2 / 4 B` | Packing `Memoryless` G-Buffers into `RGBA8Uint` or `R32Uint` halves implicit tile SRAM vs `RGBA8Unorm`! |
| **`RGBA16Float/Unorm/Uint`** | `8 B` | **`8 B`** | `2 B` | **Free FP16 precision on `Memoryless` RTs:** identical tile cost and zero DRAM vs `RGBA8Unorm`. |
| `R8*` / `RG8*` / `R16*` / `RG32*` / `RGBA32*` | `1/2/2/8/16 B` | `1/2/2/8/16 B` | `1/1/2/4/4 B` | Order custom MRTs **`4 B -> 2 B -> 1 B`** alignment to avoid silent sequential padding (e.g., `R8` before `R32F` wastes `3 B/sample`). |
| `Depth32Float`, `Depth32Float_Stencil8`, `Depth16Unorm` | `4-8 B` / `2 B` | **Separate from color 128 B cap** | Dedicated Z/S | Does not count against the 128 B color-attachment limit, but still consumes backing/spill resources if stored or partial-rendered. |

### Nominal Backing & Uncompressed Traffic Scale (1x Write + 1x Read @ 60 FPS)

| Internal Resolution | 1x `Memoryless` (`24 B` G-Buf + `8 B` Z/S) | Unaliased 3x Transient Pool (`128 B/px x 3`) | Uncompressed 2x DRAM Scale (`24 B` G-Buf / `32 B` + Z/S) |
| :--- | :---: | :---: | :---: |
| **1080p** (`1920x1080`) | `63.3 MiB` | `759.4 MiB` (`0.74 GiB`) | `5.97 / 7.96 GB/s` |
| **1440p** (`2560x1440`) | `112.5 MiB` | `1,350.0 MiB` (`1.32 GiB`) | `10.62 / 14.16 GB/s` |
| **4K** (`3840x2160`) | `253.1 MiB` | `3,037.5 MiB` (`2.97 GiB`) | `23.89 / 31.85 GB/s` |

*(Scale reference only: subtract persistent Depth if consumed by downstream Hi-Z/SSAO/RT, and expect lower real DRAM bytes due to lossless compression and SLC hits.)*

---

## 2. AAA Pass-Fusion Matrix, `setColorAttachmentMap:` & Metal 4 Parallel Passes

### Two Hard Metal Constraints (`Apple 7-11`)
- **Zero texture views on `Memoryless` (`gpuweb #6876`):** `newTextureViewWithPixelFormat:` (including `X32_Stencil8`, slice, or mip views) fails or aborts validation on `Memoryless` textures.
- **No hardware-depth fetch in `[[color(n)]]` (`MoltenVK #490`):** Programmable blending reads color attachments only. Keep hardware `Depth32Float` for Z-test and export linear/eye depth to an `R32Float` `Memoryless` color RT (4 B/sample) when fusing depth-reading passes.
- **Compact G-Buffer & Dummy Dispatch Patterns:** Pack octahedral normal (`2x8b`) + roughness (`2b`) + signed motion (`2x7b`) into one `R32Uint` (`GB_COMPACT`, 4 B/sample in tile SRAM). For fragment-only passes writing to `Shared`/`Private` buffers with no color output, bind a dummy `R8Unorm` `Memoryless` attachment with `MTLColorWriteMaskNone` + `DontCare`/`DontCare` (0 B attachment backing; compare against attachmentless render pass or compute).

### Modern AAA Deferred + Ray-Traced Fusion Reality Matrix

Tile memory is strictly local to one tile and invisible to compute passes or neighboring tiles. **Stop trying to fuse across Compute RTGI / RT-Reflections / Hi-Z / SSR**; use **Split-Lighting Fusion** instead:

| AAA Frame-Graph Segment | Fuse on TBDR? | Optimal TBDR Strategy & Mandatory Preconditions |
| :--- | :---: | :--- |
| **Opaque G-Buffer -> Deferred Decals** | **Yes (High ROI)** | Strictly 1:1 `(x, y)` RMW via `[[color(n)]]` + **`setColorAttachmentMap:`** (`macOS 26.0+`, `Apple 7-11`) so switching `OMSetRenderTargets` subsets (e.g., Decals writing only `RT0+RT2`) stays inside ONE render pass with zero DRAM flush! |
| **G-Buffer + Decals -> Direct Analytical Lighting + Skybox (Split-Lighting)** | **Yes (High ROI even w/ RT!)** | Fuse Direct Sun + Local Lights (**Tile Shader** `dispatchThreadsPerTile:` light binning in `<= 32 KiB` TG) + Emissive + Skybox right after Decals (`Texture2D.Load(px, 0)` exact-pixel verified; slot `i` matches `color(i)` `MoltenVK #2281`). Keep Albedo/Specular/Material **`Memoryless`**; `.store` ONLY `DirectLit HDR + Depth + compact Normal/Roughness` for downstream Compute RT (`-50% to -70%` G-Buffer DRAM writes!). |
| **G-Buffer -> Compute RTGI / RT-Refl / Hi-Z / SSAO / SSR / TAA** | **No (Impossible)** | Cross-tile neighbor taps and compute ray traversal require materialized DRAM inputs. Materialize the minimal compact package above. |
| **Transparent / Water + MSAA Resolve + Bloom Downsample** | **Yes** | Keep MSAA color + depth **`Memoryless`** (`MTLStoreActionMultisampleResolve`). Optionally run a Tile Shader pre-EOT to emit Bloom Mip 1 directly from hot tile SRAM. (Refraction reading neighbors requires a pass split + snapshot.) |
| **1:1 Post-FX Chain (Tonemap + LUT + Vignette + UI)** | **Yes** | Fuse consecutive per-pixel post-FX after MetalFX/TAA into one pass via `[[color(n)]]` or an uber-shader (wide separable blurs still split). |
| **Mid-Pass Blit / Independent Compute** | **Breaks Fusion** | Hoist ahead of the render pass via Physical-Interval `HoistedCopy` (Section 6.3). |

### Metal 4 TBDR Pack (`macOS 26/27`, `apple_docs` + `mac_verified_adjacent`)

1. **`setColorAttachmentMap:` (`macOS 26.0+`, `Apple 7-11`):** Set `supportColorAttachmentMapping = YES` and bind `MTLLogicalToPhysicalColorAttachmentMap` via `[encoder setColorAttachmentMap:]` to remap `[[color(0..k)]]` outputs across physical subsets without splitting passes (`MTLRenderCommandEncoder` and `MTL4RenderCommandEncoder`).
2. **Parallel Stitched Passes (`MTL4RenderEncoderOptions`):** Replaces `MTLParallelRenderCommandEncoder` via per-thread `MTL4CommandAllocator` + `MTL4CommandBuffer`: submit ALL stitched CBs in **one `[queue commit:cbs count:n]`**; `Suspending` -> `Resuming | Suspending` -> `Resuming`; zero intermixed compute/blit/AS/ML encoders; never `Resuming` then `Suspending` in one CB; identical canonical attachment descriptors (`loadAction` start, `storeAction` end, re-bind state). Verify `dispatchThreadsPerTile:` across stitched CBs (Test 7.2).
3. **Unified `MTL4ComputeCommandEncoder` + Narrow Barriers (`srt54558 #211/#252`):**
   - `MTL4ComputeCommandEncoder` merges Compute, Blit, and AS encoders, running ops **concurrently by default**; emit explicit `[enc barrierAfterEncoderStages:beforeEncoderStages:visibilityOptions:]` between dependent stages.
   - **Breaking the `~500` Global Barrier Wall (`larp-macos 5e39f95`, `srt54558 #211/#252`):** Use `MTLDispatchTypeConcurrent`, narrow stage barriers (`Fragment -> Dispatch`), `memoryBarrierWithResources` (`76fe144`), and `RR_FRAG_WAIT=3` (`ZverDVD 71e49fc`, **`-5.5 ms` Apple7**). **Metal 4 barrier non-transitivity:** chain `A->B` and `B->C` explicitly. **`srt54558 #252/c93319a`:** narrowing `~257` full `memoryBarrier(scope:)` calls (`~6 ms/f` M4 Pro) to per-resource `memoryBarrier(resources:)` (`~244` calls near `0 ms`) saves **up to `~3 ms/f`**. **`srt54558 #211`:** keep `typed_read_inval_pending` across `END_COMPUTE` because cross-encoder `MTLFence` orders stages without invalidating AGX's separate read-only texture cache for `texture_buffer` views (fixes `13-26` dropped invalidations/frame).
   - **1 vs 2 Async Compute Queues:** Reconciles `BareMetalVI #8` (`+950 MiB..+2.4 GB/queue` dynamic `alloca` scratch) vs `MetalX` (`up to 46%` overlap): **1 concurrent queue first**; open a 2nd only after eliminating `alloca`s and verifying `ioreg IOAccelerator` delta `< 256 MiB/queue`.
   - **Inter-pass `Load` barriers:** `MTLLoadActionLoad` requires `Fragment -> Fragment` barriers, plus **`MTL4VisibilityOptionResourceAlias`** across `mach_vm_remap` aliases (`MacBox #43`).
4. **No HW Conservative Rasterization (`srt54558 #250/e00a399`):** Apple GPUs lack HW conservative rasterization; pass-wide SW emulation fixes 32 px local-light tile flicker at **`+12 ms/f`** cost (`e00a399` opt-in only; prefer analytic compute tile binning).

---

## 3. Indirect Draws, Mesh Caps, Intra-Pass Barrier Splits & ICB Compaction

### Mandatory Render-Pass Close Before Graphics `ExecuteIndirect` (`apple_docs` + `mac_verified`)

- **CRITICAL TRAP & FIX (`srt54558 #280 & #307`, `ArnaudJNV91` base M5 macOS 27.2.1): In-Pass Fragment-UAV `memoryBarrierWithResources` Defect:** Calling `memoryBarrierWithResources:afterStages:beforeStages:` with `Fragment` in `afterStages` fails to order pixel-shader UAV writes before subsequent draw reads (`~45%` stale pixels) on **BOTH `MACBOX_METAL4_CMD=1` AND default Metal 3 under native ARM64 Wine** (`263/266` with 3 deterministic failures vs `266/266` under x86_64 Rosetta). **`srt54558 #307` fix:** close the pass (`endEncoding`), block pass merging, and reopen a Load/Store continuation pass around fragment UAV writes (passes **18/18** across Rosetta, FEX, CrossArchitecture, and ARM64EC `gnullvm` on both Metal 3 & 4).
- **TBDR Hardware Barrier Law (Feature Set Tables Oct 23, 2026 p. 6 fn. 3 & Metal 4 `barrierAfterQueueStages:`):** Across **ALL `Apple 3-11` GPUs**, intra-pass `memoryBarrier` does NOT support `.fragment`/`.tile` in `after` or `.renderTargets` in `scope`, and Metal 4 `MTL4CommandEncoder.barrierAfterQueueStages:` only orders prior encoders (never intra-pass). Close the open render pass (`endEncoding`) before graphics `ExecuteIndirect` (`1166ea8`) and order indirects with GPU `MTLSharedEvent` (`srt#31`).
- **Cross-CB `MTLSharedEvent`, Indirect Compute & Query/Arena Hygiene (`mac_verified` + `mac_verified_adjacent`):**
  - **`0xjohnnydev #83` (`MACBOX_METAL_SERIAL_COMPUTE=direct`):** Keeps automatic barriers on direct-dispatch pipeline switches while overlapping back-to-back indirect compute dispatches until explicit barriers (**`18.9-21.0 -> 22.8-23.8 FPS`** GPU-bound; `=0` causes white screen).
  - **`srt54558 #162` (`MACBOX_METAL_DIRECT_INDIRECT_COMPUTE=3`):** Splits compute encoder via `MTLFence` **only** when `compute_wrote_since_enc && ind_c_saw_barrier`, fixing indirect-arg fetch visibility & `#94` page faults without `=2` (`~20-25 ms`) overhead.
  - **`srt54558 #114/#166`:** Replace cross-CB `MTLFence` queue chaining with CPU-bumpable **`MTLSharedEvent`** (eliminates `31 s` AGX NOP wedges; `50.4m` M5 Max & `72m` M5 Pro `0`-fault runs) + growable serial completion ring (`#166`, prevents `>1,024`-serial gaps from freeing live resources).
  - **`mullion #538/#554/#560/#584` & `AnyPS5-ARM #257`:** Drop redundant `208 B/draw` stats bindings (`#538`, fixes `1 GiB` arena OOM at `64k` draws); poll commit-feedback counts (`#554/#560`, `-0.3..0.43 ms/f`); on Metal 4 resolve timestamps on GPU timeline via `MTL4CommandBuffer.resolveCounterHeap` (`8 B/entry`, `#584`, avoiding Metal 3 zero-blit CPU settles); pause MVK `MTLVisibilityResultModeCounting` (`#257`, `-21..28%` p50).
- **Async Compute Overlap, Concurrent Encoders & Finisher Offloads:** `MetalX 8d83d80` (`49%` async compute, `43.31 -> 41.37 ms/f`); `WinMac d217a8a` (`>=128` concurrent compute dispatches `~10 -> ~16 FPS`); `AnyPS5-ARM #248/#250` (finisher relocs + GPU DCC detile); `rustory-vi 6dc5e48` (`FRAME_GENERATION_OVERLAP`/`MERGE_SAME_TARGETS` = `0` net gain).

### 1D Indirect Mesh Clamping & `Apple 7-8` vs `Apple 9-11` Hardware Mesh Split

- **SDK Struct Name (`apple_docs`):** Both Metal 3 and Metal 4 `drawMeshThreadgroupsWithIndirectBuffer:...` expect **`MTLDispatchThreadgroupsIndirectArguments`** (`struct { uint32_t threadgroupsPerGrid[3]; }`, 4-byte aligned; there is NO `MTLDrawMeshThreadgroupsIndirectArguments` struct in Metal SDK headers).
- **1D Zero-Dimension Trap (`mac_verified`, `srt54558 1166ea8`, black beach sand `#66`):** Metal dispatches `grid.x * grid.y * grid.z` threadgroups, so console 1D indirect mesh records `(x, 0, 0)` dispatch **zero** work (`x * 0 * 0 == 0`). When the input ABI is identified as 1D with zero-padded Y/Z, normalize records in the indirect clamp pre-pass to **`(min(g.x, cap), 1u, 1u)`** (preserving `g.x == 0` as a safe 0-group draw; never alter legitimate 3D zero-dimension orders). Note `65535` is the fork clamp, NOT an AGX per-axis limit: enforce actual family grid-product limits (`MTLRenderPipelineState.maxTotalThreadgroupsPerMeshGrid` + MSL `[[max_total_threadgroups_per_mesh_grid(N)]]`):
  - **`Apple 7-8` (M1/M2):** Strictly **`1,024`** total threadgroups/mesh grid (4 GB payload+geometry/draw cap, fn. 10), and **NO native hardware indirect mesh draws or mesh ICBs**. Partition large grids with a base group offset + ID reconstruction (or lower via compute -> indexed draw) rather than silently truncating geometry.
  - **`Apple 9` (M3/M4):** **`1,048,575`** (2^20 - 1, NOT `1,048,576`!) with native HW indirect mesh and mesh ICBs.
  - **`Apple 10-11` (M5/M6):** **`4,194,303`** (2^22 - 1) with native HW indirect mesh, mesh ICBs, and ICB raster/depth-stencil state.
  - *(Mesh payload cap across Apple 7-11 is `16,384 B`, minus `16 B` if declaring `[[threadgroups_per_grid]]`/`[[threads_per_grid]]` and minus `16 B` under Xcode debugger, fn. 11.)*

### `ForjaVI #14/#16` M1 Max (`Apple 7`) Indirect Findings & ICB Compaction

- **`ForjaVI #14/#16` M1 Max (`Apple 7`) Indirect Findings (`mac_verified`, NOT guaranteed M2-M5):** `4,600` zero-group indirect mesh draws took `19.65 ms` (`~4.27 us/draw`); `VICTORY_MERGE_DRAWS=1` (`+11-13%` FPS, up to 128 draws/call); `VICTORY_METAL_CLAMP_NO_SPLIT=1` (`~-3 to -6 ms`); `MESH_OBJECT=1` dead end (`~95 -> ~430 ms` render idle); `VICTORY_HALVES_GROUP_SKIP=1` (`-4.5 ms` T0) is a Wave64->Wave32 `execz` compiler pass (`shaders-air-agx.md`), NOT empty-bin compaction.
- **`MTLIndirectCommandBuffer` (ICB) Compaction (`apple_docs` + `hypothesis`):** `DrawMeshThreadgroups` (`1<<7`) / `DrawMeshThreads` (`1<<8`) ship macOS 14+ on **`Apple 9-11` only**; indexed/compute ICBs work on `Apple 7-11`. Prefix-sum compact `0`-group commands into `[0..N_active)` + `MTLIndirectCommandBufferExecutionRange`. **5 ICB Traps:** (1) per-CB `MTLResidencySet` (`<=32/CB`, never queue-attached); (2) `supportIndirectCommandBuffers = YES` on PSOs; (3) only `Apple 10+` supports ICB raster/DS state changes; (4) `1-2` root argument pointers; (5) Metal 4 `executeCommands` requires `Dispatch -> Vertex | Object | Mesh` queue barriers.

---

## 4. `DiscardResource`, Load/Store Legality & `BareMetalVI #1008` Isolation

### Exact DX12 -> Metal Discard & Render-Pass Access Translation (`apple_docs` + `mac_verified`)

Omitting `DiscardResource` defaults discarded private RTs/depth to `MTLLoadActionLoad`, wasting massive DRAM read traffic (`mac_verified_adjacent`, `peanuts-native` M4 Pro burned `~900 MB/frame` across redundant `Load`/`Store` passes). Track `undefined_mask` **per `(mip, array_slice, plane_slice)`**:

| D3D12 API / Access | Legal Metal Action | Mandatory Legality Guards |
| :--- | :--- | :--- |
| `DiscardResource` (prior to pass) or `BEGINNING_ACCESS_TYPE_DISCARD` | `MTLLoadActionDontCare` | **Guard 1 (`pRects`):** Illegal if `NumRects > 0` unless rect union covers full `[0, mipW) x [0, mipH)` (Metal has no per-rect load action). **Guard 2 (`D32S8`):** Discarding Depth plane 0 NEVER authorizes `stencilAttachment.loadAction = DontCare`! |
| `BEGINNING_ACCESS_TYPE_CLEAR` or full-slice clear | `MTLLoadActionClear` | **Guard 3 (Partial clear):** `ClearRenderTargetView`/`ClearDepthStencilView` with `NumRects > 0` or mismatched slice area MUST use `Load` + scissored clear quad. |
| `ENDING_ACCESS_TYPE_DISCARD` (or immediate post-pass discard before flush) | `MTLStoreActionDontCare` | Only if entire subresource domain is dead (mid-pass translator splits must still store & reload live state). |
| `PRESERVE` / `RESOLVE` | `Load`/`Store` / `MultisampleResolve` | Use `StoreAndMultisampleResolve` if `PreserveResolveSource == TRUE`; verify resolve format/rect/sample compatibility. |

- **Guard 4 (Covered-Quad `Load -> DontCare`) & Guard 5 (Depth/Uint Clear Errata + `srt54558 #59`):** Covered-quad `DontCare` is valid ONLY with full-slice viewport+scissor, no blend, full writeMask, no `discard_fragment()`, and unconditional depth pass. **Avoid writable depth copies on ordinary depth barriers (`srt#59`)** to save `16 GB` UMA. On M3 Pro `>=4096x4096` `Depth32Float`, clear via row-band blits (`nxnative #2306`); on `Depth16Unorm`, snap clear values with quarter-unit tolerance (`KosmicKrisp`); on D3DMetal 4.0b3 (`zzoko 0024`, `1b4f671`), route `+inf` `*_UINT` `ClearRenderTargetView` clears via `ClearUnorderedAccessViewUint` so `0xffffffff` lands intact.

### `BareMetalVI #1008` (`COVERED_CLEAR=0` -> `+134.7 ms` CPU `hold_sync`) & State Orthogonality

- **Verified Root Cause (`mac_verified`, M1 16 GB, `BareMetalVI #1008` / `dbbd7637`):** With `BAREMETAL_COVERED_CLEAR=0` and `budget.limit == 0`, `give_up_covered()` evicted an unused covered copy via `host.evict_texture(key)`, flipping sticky `host.any_evicted() = true`. That forced `names_wanted()` global reconciliation on every submit and bypassed `list_local::keep_heap_draw_sources_for_lists`, spiking CPU `hold_sync` from **`82.8 ms -> 217.5 ms`** (`+7,358` extra reads/frame). Fix (`dbbd7637`): track `evicted_placed_again` on re-placement, gate `any_evicted()` strictly on `budget.limit > 0 || evicted_placed_again`, and reset in `realize_names()`.
- **Mandatory 3-State Orthogonality Invariant:** Never conflate three separate translator state machines:
  1. **`ContentState`** (`Undefined`, `PendingClear(val)`, `ValidGPU`, `ValidHost`): mutated ONLY by `DiscardResource`, `Clear*`, `BeginRenderPass`, and writes.
  2. **`PlacementLifecycle`** (active `(key, generation)` identity in heaps/slabs): mutated ONLY by placement creation/destruction/aliasing.
  3. **`ResidencyState`** (`Resident`, `EvictedByBudget`): mutated ONLY by VRAM budget eviction (`budget.limit > 0`) or explicit `Evict()`.
  Bailing out of a clear optimization (`give_up_covered`) MUST touch `ContentState` ONLY, never `ResidencyState` or `any_evicted()`.

---

## 5. Hidden TBDR Killers: Partial Renders (TVB), HSR vs Z-Prepass & Raster Order Groups

### Tiled Vertex Buffer (TVB) Overflow & Implicit Partial Renders

- **Mechanism (`apple_docs` WWDC20 10602 + `mac_verified_adjacent` Asahi/Honeykrisp `hk_cmd_draw.c`):** AGX bins post-transform vertex/mesh outputs + per-tile primitive lists into the **Tiled Vertex Buffer (TVB)**. Overflowing TVB mid-pass forces firmware to trigger a **Partial Render**: halting tiling, executing partial fragment shading + **`partial_eot` store** of active tile state to DRAM, reclaiming TVB, resuming tiling, and running **`partial_bg` load** from DRAM!
- **`Memoryless` Under Partial Render (`hypothesis`, Test 7.4):** Because AGX must preserve active tile state across a partial render, a TVB overflow on a pass with `MTLStorageModeMemoryless` attachments risks forcing hidden transient DRAM spill backing (defeating zero-RAM and zero-BW benefits) or instability; verify empirically via Test 7.4. Note that a TVB Partial Render is distinct from a tile-layout attachment spill.
- **Mitigations:** Pack vertex/mesh varyings (`half`, `[[flat]]`), GPU frustum/cluster-cull before binning, avoid unnecessary layered shadow cascades in one massive pass, and if a pathological geometry pass still triggers Partial Renders, **an intentional pass split on compact intermediates beats a firmware Partial Render spilling all MRTs + Depth!**

### Hardware HSR Preservation & Console Z-Prepass Decision Rule

- **Exact HSR / Early-Z Disruptors (`apple_docs` WWDC20 + W3C `gpuweb #5351` Jan 2026):**
  1. **`[[depth(any)]]`, `[[depth(less)]]`, AND `[[depth(greater)]]`:** Verified directly by Apple's Metal engineer in `gpuweb #5351` (Jan 2026): **"Metal always disables early Z if you write depth"**; `less`/`greater` offer zero early-Z/HSR benefit over `any` on Apple Silicon Metal today!
  2. **`discard_fragment()` (alpha-test):** Forces fragment execution before visibility commit.
  3. **Fragment `device` UAV writes / atomics without `[[early_fragment_tests]]`:** Conservatively forces late depth testing to avoid side effects on occluded pixels. Add `[[early_fragment_tests]]` ONLY when guest semantics guarantee no `discard` or depth write (note: verify on M5 `AGXG17C` when combining `[[early_fragment_tests]]` with 3D texture writes).
  4. **`[[sample_mask]]` output & `alphaToCoverageEnabled`** (and watch KosmicKrisp's zero-color-attachment MSAA `sample_mask` erratum).
  5. **Alpha blending / changing color write masks mid-pass:** Flushes HSR for all queued opaque surfaces behind translucent primitives in that tile.
- **Mandatory Intra-Pass Draw Order:** (1) **All Opaque** (no CPU front-to-back sort needed; keep color write masks uniform) -> (2) **Alpha-Test / Depth-Feedback** -> (3) **Translucent / Blended** (back-to-front).
- **Console Z-Prepass Keep-vs-Kill Rule:**
  - **KILL / SKIP:** Standard opaque G-Buffer or forward passes where depth is not read by pre-shading compute. Redundant Z-prepasses double vertex/tiler cost, double TVB Partial-Render risk, and force a Depth store+reload while HSR already eliminates opaque overdraw for free.
  - **KEEP / ADAPT:** (a) Dense alpha-tested foliage/fences (run cheap discard-only depth pre-pass, then shade heavy PBR with `MTLCompareFunctionEqual` and NO `discard_fragment()`), OR (b) when downstream compute (Hi-Z, SSAO/GTAO, compute light clustering) consumes depth prior to shading.

### `[[raster_order_group(n)]]` Contention (`apple_docs`, `Apple 4-11`)

Up to **8** raster order groups (`0..7`) enforce primitive-order pixel interlock (`wait_pix`/`signal_pix`) at the exact same `(x, y)` location. Overlapping fragments stall at `wait_pix`, cutting SIMD occupancy under high overdraw.
- Use plain **`[[color(n)]]` programmable blending** (or fixed-function blend) for same-pixel color RMW whenever possible.
- Reserve `[[raster_order_group(n)]]` for ordered same-pixel `device` buffer/OIT RMW, deferring the first ROG access as late as possible in the shader and putting disjoint resources in distinct group indices. ROGs cannot synchronize neighboring pixels (must split pass).

---

## 6. Lossless Compression (`Apple 7-9` vs `Apple 10+`), Upload Optimization & Physical-Interval Hoisting

### Family-Gated Compression Matrix (`apple_docs`, Tech Talk `111431` + `mac_verified_adjacent`)

Lossless compression cuts DRAM read/write bandwidth `23-50%` (`gpuweb #744`; `Bloodborne Mac PR #33` lifted M3 Pro 18 GB 1440p **`28.5 -> 40.2 FPS`**) while slightly increasing metadata allocation size (`mach-vm-uma.md`):

| Texture Property / Usage Flag | `Apple 7-9` (M1-M4) | `Apple 10-11` (M5/M6, Universal Texture Compression) |
| :--- | :---: | :---: |
| `Private` `ShaderRead \| RenderTarget` (uncompressed) | **Compressed** | **Compressed** |
| **`MTLTextureUsageShaderWrite`** | **Decompressed** | **Compressed (`Tech Talk 111431`); DO NOT strip on Apple 10+!** |
| **`MTLTextureUsageShaderAtomic`** | **Decompressed** | **Decompressed (`apple_docs`: explicitly disables lossless)** |
| **`MTLTextureUsagePixelFormatView`** (cross-class cast) | **Decompressed** | **MUST declare for cross-class casts (`RGBA8 <-> R32/RG16`, `apple_docs` & `mullion 08e08be` M5 Pro corruption caveat!)** |
| Linear <-> sRGB view / `MTLTextureSwizzleChannels` | **Compressed (free!)** | **Compressed (free!)**; no `PixelFormatView` needed (`gpuweb #744`) |
| `X32_Stencil8` view of `Depth32Float_Stencil8` | Requires `PixelFormatView` | Requires `PixelFormatView` (`nxnative #106`, `gpuweb #6876`) |
| `MTLTextureUsageUnknown` / Buffer-backed linear texture | **Decompressed** | **Decompressed** |

- **`srt54558 #269` (`ArnaudJNV91` Base M5 24 GB) & `vodka-macos 11095dc / c1bdbde` & `b419376 / larp #5225`:**
  - **Base M5 Compression Sensitivity (`srt54558 #269`):** Warm-up-controlled base M5 synthetic probes link lossless RT compression sensitivity to `PixelFormatView` rather than `ShaderWrite` (un-warmed probes produced a false `55%` GPU clock-ramp gain; always warm clocks before synthetic compression A/Bs).
  - **Single-Sample 4K->720p HUD Compositor (`vodka-macos 11095dc`) & P3 `sRGB` (`WinMac #37`):** Samples 4K RGBA8 HUD once into a persistent `1280x720` plane for `2x` two-picture compositing (exact `3:1` center-texel parity at 720p; presenter pool `98 -> 70 MiB`, `-28.1 MiB`; M5 Pro composite `0.435 -> 0.195 ms` Metal 3 / `0.429 -> 0.185 ms` Metal 4). On P3 wide-gamut displays (`WinMac #37`), map `B4G4R4A4 -> RGBA8Unorm` and set `CAMetalLayer.colorspace = sRGB` to avoid washed-out/oversaturated HUD output.
  - **Typed-View Probe (`vodka-macos c1bdbde` & `42ac17f`, calibrated by `MetalWatch #25`):** Probes `R32_UINT` writer + `RGB9E5` sampled views across `2,176` mip/volume/cube samples in a separate process (`20 -> 0` staged alias copies/frame; D3DMetal-only). **CRITICAL CAVEAT (`MetalWatch #25`, M4 Pro 24 GB):** `c1bdbde` packed lighting views crashed open world after `~2 min` on M4 Pro 24 GB (Metal 4 GPU page faults; Metal 3 broken geometry + hang; stable off); `vodka-macos 42ac17f` now probes Metal 4 before opting in.
  - **16-px Reflection Alignment & `12x12` Halo Scratch (`vodka b419376` + `larp #5225`):** Unaligned scaled targets (non-multiples of 16 px, common on 16:10 MacBook viewports like `1512x982` or `853x480`) cause repeating reflection stripes; full-res `8x8` reflection groups with 2-texel halos require `12x12` scratch (stride `16`, `4,608 B` vs `1,536 B`).
- **`optimizeContentsForGPUAccess:` ROI (`apple_docs`):** `Private` textures filled via render passes or `copyFromBuffer:toTexture:` compress automatically. Call `optimizeContentsForGPUAccess:` only once after CPU `replaceRegion:` on static `Shared` textures; never on `Private` RTs, BC/ASTC, or CPU-readback targets.
- **Safe Pre-Bind Migration (`Bloodborne Mac PR #33` + `ForjaVI #13`):** Strip `ShaderWrite` only on `![device supportsFamily:MTLGPUFamilyApple10]` and `PixelFormatView` when no cross-class cast is predicted; upgrade out-of-pass via GPU copy + residency update.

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

## 7. Quantitative TBDR Diagnostics & 1-Hour Validation Protocol

Run profiling captures separately from timing runs (use **Visual Timeline** or **Metal System Trace** for concurrency; verify `> 4` compute timestamps in one encoder on macOS 26/27, `Mach9 #115`).

| TBDR Failure Mode | Verified Xcode / `MTLCounterResultStatistic` Signal | Pass / Isolation Criterion |
| :--- | :--- | :--- |
| **(a) Redundant `MTLLoadActionLoad`** | Capture shows `Load` on discarded target; `GPU Read Bandwidth` drops when switched to `DontCare`/`Clear`. | Equal checksum; lower `GPU Read Bandwidth`. |
| **(b) Partial Render / TVB Spill** | Non-linear time + `GPU Read` & `Write Bandwidth` jump scaling triangles/varyings at fixed fragment cost. | Zero mid-pass tiler-to-renderer stalls. |
| **(c) Broken HSR vs Useful Z-Prepass** | `fragmentInvocations` / pixels shaded (`Overdraw >> 1.5x`) vs Z-prepass `vertexInvocations` + tiler time. | Unsorted opaque `Overdraw ~ 1.0x`. |
| **(d) Lost Lossless Compression** | High `Texture Write` Limiter + `Bandwidth ~ 1.0x` uncompressed; M5 read ratio `> 1.0`. | Removing unused `ShaderWrite` (`Apple 7-9`) or `PixelFormatView` drops traffic `25-50%`. |
| **(e) Empty Indirect Kick Tax** | Linear GPU slope vs `0`-group indirect records (low Occupancy + low ALU/Mem Limiters). | Compare `0`- vs `1`-group compacted ICBs. |

### v3.9 Sync-Point Law, Indirect Barriers, Conservative Raster & Fast `RGB9E5`
- **Sync-Point Cost Law & `MTLEvent` vs `MTLSharedEvent` (`srt54558 #329`, `c412bb596`, `#321`):** On M3 Max Series X (`#329`), every compute sync point (barrier or compute encoder boundary) costs `~21 us` of GPU time (`compute_ms ~= 26 + 0.021 * sync_points`, `~16 ms/frame` across `~620` sync points; `600-729` count check on M5 Pro), yet `92%` of unprovable barriers are forced by dynamically indexed descriptor tables. Use `MTLEvent` for GPU-only intra-device ordering (`0` CPU overhead; `srt54558 c412bb596` / `florida-driving-sim`, whose self-reported `-77.9 us/CB` M5 Pro claim remains pending isolated A/B) and reserve `MTLSharedEvent` for CPU/cross-process sync. Under experimental `MACBOX_METAL_ASYNC_COMPUTE=1` (`#321`), never recycle shared `tlab`/`scratch`/`rect`/`depth` rings against direct-queue serial or share `MTLFence` across queues: enforce contiguous `completed_serial()`, per-queue `MTLFence`, and cross-queue `MTLSharedEvent` waits.
- **Apple7/Apple8 Indirect-Dispatch Barrier Ladder (`goodshepard / WinMac #158`, `32` producers / `288` indirect dispatches):**

| Mode | Policy | M1 Max (`Apple7`) | M2 Pro (`Apple8`) |
| :--- | :--- | :--- | :--- |
| Mode 1 | Direct dispatch | `325.6 us` | `136 us` |
| Mode 2 | Fence on pipeline switch | `7,480.4 us` | `6,057-7,046 us` |
| Mode 3 | Fence only after explicit barriers | `839.9 us` (`-88.8%`) | `441 us` (`-93%`) |

- **3x3 Conservative Raster (`vodka-macos #9`) & `sampleCount == 1` HW Clip (`mullion #625`):** Emulate missing Metal conservative rasterization for idempotent `32x32` tile light-proxy binning by repeating flagged draws over a `3x3` sub-pixel viewport offset grid in `[-0.5, 0.5]` (`LARP_CONSERVATIVE=3`, fixing camera-dependent local light tile dropouts). Per D3D11.3 spec 15.4.1 (`mullion #625`), run software clip-distance discard in UAV-writing or coverage-reading pixel shaders only when `sampleCount > 1`; keep hardware Metal primitive clipping at `1` sample/pixel to eliminate shadow/VSM overdraw.
- **Bit-Extracted `RGB9E5` Packing (`goodshepard / WinMac #164`, `WINMAC_METAL_FAST_RGB9E5=1`):** Replaces `log2`/`exp2` with IEEE-754 bit extraction, cutting `1080p` MetalFX finish pass `161.85 -> 107.79 us` (`-33.4%`, `-54 us`, `0/2,073,600` mismatched pixels across full FP16 sweep on M1 Max Apple7):

```metal
static inline uint pack_rgb9e5_fast(float3 rgb) {
  float3 c = clamp(rgb, 0.0f, 65408.0f);
  float m = max(max(c.r, c.g), max(c.b, 1.5258789e-5f));
  uint exp_bits = ((as_type<uint>(m) + 0x00004000u) >> 23) - 112u;
  float scale = as_type<float>((142u - exp_bits) << 23);
  uint3 q = uint3(round(c * scale));
  return (exp_bits << 27) | (q.b << 18) | (q.g << 9) | q.r;
}
```

### v3.10 Encoder Retention, Indirect Hoisting, Mullion ICB & Compression (`MoltenVK #2893/#2841`, `mullion v0.5-alpha.2/#437/#514/#633/#635`, `srt54558 #269/#307`)
- **`KhronosGroup/MoltenVK #2893` (open proposal, `nivogli/MoltenVK@enshrouded-v19` base `5189f8d` tip `96793f1d`):** Compute encoder retention + concurrent dispatch delivers **`+33%`** on M5 Pro 20c macOS 27.2 (**`27.5 -> 36.6 FPS`**; retention alone `+2.8%`). On M1 Max 24c macOS 27.0: **`21.56 -> 20.71 ms`**, GPU idle **`2.08 -> 1.26 ms` (`-39.4%`)**, compute encoders **`48 -> 9`**. On M4 Pro: **`1,073 -> 701`**.
- **`KhronosGroup/MoltenVK #2841` (open issue; split PRs `#2897` `f2594b14` & `#2898` `d8572b73`):** `#2897` lifted **`10.97 -> 23.40 FPS`** and `#2898` reached **`30.2-33.7 FPS`** (**`+~1.2 GB` VRAM caveat**). M2 Max saved `~10 ms` via hoist; M5 Pro adaptive cap lifted **`+38-47%`** (hoist alone `+1.9%`).
- **`dttdrv/mullion` Pass & ICB Updates (`mac_verified_adjacent`):**
  - `v0.5-alpha.2` (`a83f669`): occupancy-aware dispatch batching (`45 -> 6` splits, **`0.90 -> 0.18 ms/pass`**, `32 -> 36 FPS`, `-3.47 ms`).
  - `#437`: 4,096-thread lock-pipeline caps M1 Max at `~50%` GPU.
  - `#514` (`ea3e0cf`): split render passes around fragment-written resources.
  - `#633` (open, GravityMark M1): observed **`~4,032 MB`** live ICB cap (`672 B` `inheritBuffers=true` / `800 B` `false` -> `nil` poisoning); **NOT an official Apple spec constant**.
  - `#635`: use per-draw `MTLDepthStencilState` read-only DSV **only when NOT simultaneously sampled as an SRV in the same pass**.
- **`PixelFormatView`, Mesh Payload Limit & Negative Result:** Reinforce official `PixelFormatView` compression rule (`Apple5+`, `MoltenVK` `VK_KHR_image_format_list`, `Mullion #187`, and **`srt54558 #269`**: do **NOT** drop `ShaderWrite` on Apple9 compute writes!). Pair with **`srt54558 #307` (merged)** splitting fragment UAV render passes. **Official mesh payload limit is `16,384 B` vs `32,768 B` threadgroup memory** (correcting `WinMac #344` misread!). `Mesa 26.3.0`: `kk: use fb fetch and avoid breaking render passes` (pixel-local `(x,y)` only). Negative result (`vodka-macos c610c19` / `#22`): `LARP_BARRIER_PRUNE=1` hung world load on CrossArch D3DMetal 4b4.
- **Refute Universal `~8 us` Barrier Constant:** Intra-threadgroup barriers are sub-microsecond; device-scope cross-core/L2 drains carry far higher cost depending on occupancy and residency. Do not hardcode `~8 us` as a universal Apple Silicon constant.

### v3.11 Apple7/8 Compute Geometry Pull, Encoder Tax & Dual-Queue Trap
- **Compute Mesh Pull & Observer Tax (`kettoke/macvan`, M1 Pro 16c ABBA):** `797` vs `639` frames (`+24.7%`, `-18.61 ms/f`, `>100 ms` gaps `89 -> 37`; **Apple7/8 ONLY**, do NOT force on Apple9+). Separate clip extension (`15 -> 39` gaps) from linked (`15 -> 17`). Observer tax: `+2.984/+3.388 ms` per-dispatch timing, `-79.3%` waits = `0` gain, `372/338 px` shared rewrite error; never compare `occupied_union` directly to cycle totals.
- **ZverDVD Pass Notes & Discards:** `17-27 us` compute encoder boundary; `RECT_VERTEX` `-1.7 ms` single A/B (`23.6` vs `19.3` was unmatched `817` vs `1,438` draws/f). Discards: `NOBOUNDS_ALL`, `NOFENCE`, `HEAP_SYNC_PAR_MIN=512`, `PULL_CULL`, `PASS_HOIST`, `PULL_MERGE`, hardcoded `SKIP_DISPATCH` hashes.
- **Warp-Packed Point GS (`mullion #634`, open PR):** Packs single-point instanced `POINTLIST` GS across object warp (`M1`: `409,928 -> 13,124` TGs, `71.73 -> 2.44 ms`, `~7.4 -> ~33.6 FPS`). MUST separate packed instances from dynamic popcount mesh-grid reduction (reverted in sibling fork for stream-output regressions).
- **Active Sync Traps:** `srt54558 #321` dual-queue async compute (shared `MTLFence`, TLAB/scratch/rect/depth overwrite, `LaneClocks` UAF, ABI 41 collision, `13-19` vs `20` FPS single-queue). `WinMac #388` (open PR): stacking intra-CB `MTLFence` + cross-CB `MTLSharedEvent` stalls Apple9 `>200 ms/f`. `WINMAC_MTL4_DS_DONTCARE` violates Metal `StoreActionDontCare` contract (`#381` removed).

### v3.12 Apple9 Compute Concurrency, Thermal `BARRIER_REACH` Trap & Zero-Size Indirect Wall
- **Apple9 `SERIAL_COMPUTE=0` + `RT_FAST_TRACE` (`WinMac #458 d4e8a5d/17a3118` & `#241 77ead6e`):** With `#381` targeted compute barriers active, `WINMAC_METAL_SERIAL_COMPUTE=0` lifts M4 Max 64 GB `RAYS=1` 1080p Balanced FG-off `+5.3%` (`-1.35 ms` GPU, `42.08-42.39 FPS`) on Metal 3 and `+7.0%` (`-1.6 ms` GPU, `43.89-43.96 FPS`, `0` errors / `0` 4s freezes over 172s) on Metal 4. Across `117,615` CBs on M4 Max 36 GB, `RT_FAST_TRACE=1 + VIEW_USAGE=1` shaved `-1.3 ms` mean GPU (`35.2 -> 33.9 ms`, max `67.6 -> 39.1 ms`, `pat-apple9-serial-compute-f16-rtfast`).
- **Thermal `BARRIER_REACH=1` Dead End (`WinMac #241 77ead6e`, M4 Max 36 GB):** Running `BARRIER_REACH=1` (`~3.3M` reachability checks across `117,615` CBs) added `+6-12 ms` CPU (`Frame-GPU 0.00 -> 6.10 ms`) under thermal level 2, dropping real FPS `28.88 -> 24.92` (`dead-barrier-reach-thermal-cpu`).
- **Apple7 Compute Barrier & Dispatch Ablation (`ZverDVD v0.3.3 29d353f`, M1 Max 32 GB):** Quantified GPU cuts on Apple7: `SERIAL_COMPUTE=0` (`-19.5 ms`), `SKIP_DISPATCH` (`-1.7..-2.2 ms`), and `NOFENCE` (`-0.75 ms`, `pat-apple7-ablation-pager-recordhigh`).
- **Zero-Size Indirect Compute Storm (`srt54558 #389`, M4 Max 128 GB, 240s, 0.3 ms spread):** Profiles `~34 ms` GPU (`~20 ms` compute across `~1,450` dispatches; `950/1,300` indirect dispatches zero-size at encode and completion; `~680` serial steps + `500-600` barriers), proving translator tweaks yield `<=0.5 ms` while beta `1138797` raised `>100 ms` pan hitches `14-20 -> 48-56` (`bn-shared-indirect-compute-zero-size`).

### v3.13 Apple9 vs Apple10 Metal 4 `ResourceAlias` Law, Same-Queue Tile Maps & Shadow Twin Barriers
- **Apple9 vs Apple10 Metal 4 Sync & `ResourceAlias` Law (`WinMac #542` + `#663` + `#241` + KosmicKrisp MR `!45950`):** Apple's Metal Feature Set Tables specify identical Metal 4 barrier, stage, and residency invariants across `Apple9` and `Apple10` (zero automatic hazard tracking, concurrent `MTL4ComputeCommandEncoder` across `.blit`/`.dispatch`/`.accelerationStructure`, non-transitive barriers, and zero intrapass `.fragment`/`.tile` barriers). `WinMac #542` proved disabling `MTL4VisibilityOptionResourceAlias` over aliased physical pages causes **`24/24` stale reads** across `Compute->Compute`, `Fragment->Compute`, and `Fragment->Fragment` (`0/24` with `.device | .resourceAlias`). Consequently, even though `Apple9` `#663`/`#241` bisected `iogpu=3` (`AGX 578/579/659`) freezes to `ALIAS_VISIBILITY=1 + NATIVE_ATOMICS=1 + 32 MiB` heaps (dropping errors `29 -> 0` across `92,622` CBs when toggled off), **never disable `.resourceAlias` globally** (silent rendering corruption risk). Scope `.resourceAlias` strictly to aliased VA pairs (per Mesa MR `!45950`), keep canonical buffers where possible, and note the `#241` counterexample (M4 Max 64 GB ran `48,442` TLAS refits with `0` errors), avoiding blanket Apple9 refit bans while enforcing `.blit -> .accelerationStructure -> .dispatch` ordering and scratch lifetime (`trap-apple9-mtl4-alias-agx-hangs`).
- **Same-Queue Metal 4 `UpdateTileMappings` & TBDR Pass Retention (`dttdrv/mullion #704/#703/#709/#634`):** Ordering `UpdateTileMappings` directly on the submitting `MTL4CommandQueue` via `signalEvent`/`waitForEvent` (`#704`) cuts `tiled_update` **`-45%`** (`0.772-0.842 -> 0.431-0.438 ms`, p95 `1.17-2.88 -> 0.55-0.89 ms`). `#703` (merged) keeps TBDR render passes open across VS+PS shared UAV reads and snapshots textures across disjoint `UpdateSubresource` calls; `#709` skips unused MRT color attachment descriptors; `#634` (merged) warp-packs single-point GS draws up to `32x` (`pat-mtl4-samequeue-tilemaps-tbdr-keepopen`).
- **Compute-Written `D16_UNORM` Lamp Shadow Twin Barrier Drop (`WinMac #652` + `ZhongDev/macbox-gdk 4490a22`, cross-port):** Compute-written `D16_UNORM` lamp shadow maps render into writable twin textures; `barrier_groups()` passing empty sync masks dropped `~5` twin->depth copies per frame (`4,800` vs `7,800` over `600` frames), causing indoor lamp shadows to jump or vanish. Preserving the twin->depth copy fixes the artifact at **`0 ms` GPU cost** (`pat-mtl4-samequeue-tilemaps-tbdr-keepopen`).

### 1-Hour Validation Suite (4-Arm A/B/B/A + Targeted Edge Probes)
1. **SDK & Indirect Kick Probe (10 min):** Verify SDK headers (`MTLDispatchThreadgroupsIndirectArguments`, `setColorAttachmentMap:`, `Suspending/Resuming`); measure `0 / 512 / 4,096` zero- vs 1-group indirect/ICB draws (`Apple 9+`).
2. **Tile Format, `Suspending`/`Resuming` & TVB Probe (15 min):** Probe tile limits (`RGBA8Unorm` 8 B vs `RGBA8Uint`/`R32Uint` 4 B vs `RGBA16Float` 8 B), `Suspending/Resuming` tile shaders, and `Private` vs `Memoryless` TVB spill.
3. **Discard, Aliasing & Compression Integrity (15 min):** Verify partial-rect `DiscardResource` & `D32S8` isolation; `HoistedCopy` overlap reject vs disjoint hoist; M5 `RGBA8 -> R32/RG16` parity (`PixelFormatView`/`ShaderWrite`) & ARM64-vs-Rosetta `#280` barrier check.
4. **4-Arm Production A/B/B/A (20 min):** Warm T0 windows (no FG, `pipeline_wait == 0.00`, `gpu_errors == 0`): (A) `Private + DontCare` vs `Memoryless`, (B) Split-Lighting fusion (`setColorAttachmentMap:`), (C) minimal usage flags (`Apple 7-9` vs `10+`), (D) Physical-Interval `HoistedCopy` + compacted ICBs. Promote only `PSNR >= 50 dB` wins beating A/A variance.
