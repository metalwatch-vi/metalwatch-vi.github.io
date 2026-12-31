# TBDR Pass Fusion, Indirect Splits, Tile Limits & Lossless Compression (M1-M6)

> **Blueprint `v1.16` · `Playbook v3.17` · `Schema 2.1` (Updated 2026-12-31):** Hardware tile, mesh, MSAA, ICB, and barrier limits are `apple_docs`/`guest_exact` (Metal Feature Set Tables Oct 23, 2026, Metal 3/4 SDK headers & Tech Talk `111431`, MSL Spec, `wgpu`, D3D12 Enhanced Barriers, D3D11.3 15.4.1). Console-port behavior comes from `mac_verified` traces (`srt54558 1166ea8/600936f/76fe144/c412bb596/#31/#59/#114/#162/#166/#211/#250/#252/#280/#307/#321/#329/#389`, `0xjohnny #83`, `MetalX 8d83d80`, `WinMac d217a8a/#158/#164/#241/#458/#652`, `rustory-vi 6dc5e48`, `ForjaVI #14/#16`, `BareMetalVI #8/#1008`, `ZverDVD 71e49fc/29d353f`, `larp-macos 5e39f95`, `zzoko 0024`, `vodka-macos #9`, `florida-driving-sim v0.1.1`). Adjacent evidence (`mac_verified_adjacent`) names its workload (`dttdrv/mullion #437/#514/#538/#554/#559/#560/#583/#584/#590/#625/#633/#634/#635/#703/#704/#709`, `AnyPS5-ARM #248/#250/#257`, `nxnative`, `MacBox #43`, `KosmicKrisp`, `MoltenVK #2841/#2893`). Unproven Metal behaviors remain `hypothesis`. Hidden TBDR killers (TVB Partial Renders, HSR/Early-Z, visibility buffers & SIMD-group atomic reduction `Mullion #743`), Apple9 coherent compute `512` cap (`Mullion #725`), depth-prepass FMA invariance (`Mullion #730`), Metal 4 `ResourceAlias` sync calibration (`WinMac #542/#663/#517`), lossless compression, `CAMetalLayer.framebufferOnly = true`, and Physical-Interval `HoistedCopy` (formerly Sections 5-6) were losslessly split into sibling blueprint **`metal4-sync-compute-tbdr.md`**.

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

## 5-6. Hidden TBDR Killers, HSR/Early-Z, Compression, `framebufferOnly` & Metal 4 Sync (Moved to `metal4-sync-compute-tbdr.md`)

All TVB Partial Render analysis, HSR/Early-Z preservation rules, hardware `visibilityResultBuffer` + SIMD-group atomic reduction (`Mullion #743`), `[[raster_order_group(n)]]`, Apple9 coherent compute `512` threads/core workaround (`Mullion #725`), depth-prepass position invariance & defused FMA (`Mullion #730`), lossless compression matrix (`Apple 7-9` vs `Apple 10+`), `CAMetalLayer.framebufferOnly = true` fullscreen-triangle render-pass law, and Physical-Interval `HoistedCopy` now live losslessly in sibling blueprint **`metal4-sync-compute-tbdr.md`**.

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

### v3.13-v3.14 Same-Queue Tile Maps, TBDR Retention & Shadow Twin Barriers
- **Same-Queue Metal 4 `UpdateTileMappings` & TBDR Pass Retention (`dttdrv/mullion #704/#703/#709/#634`):** Ordering `UpdateTileMappings` directly on the submitting `MTL4CommandQueue` via `signalEvent`/`waitForEvent` (`#704`) cuts `tiled_update` **`-45%`** (`0.772-0.842 -> 0.431-0.438 ms`, p95 `1.17-2.88 -> 0.55-0.89 ms`). `#703` (merged) keeps TBDR render passes open across VS+PS shared UAV reads and snapshots textures across disjoint `UpdateSubresource` calls; `#709` skips unused MRT color attachment descriptors; `#634` (merged) warp-packs single-point GS draws up to `32x` (`pat-mtl4-samequeue-tilemaps-tbdr-keepopen`).
- **Compute-Written `D16_UNORM` Lamp Shadow Twin Barrier Drop (`WinMac #652` + `ZhongDev/macbox-gdk 4490a22`, cross-port):** Compute-written `D16_UNORM` lamp shadow maps render into writable twin textures; `barrier_groups()` passing empty sync masks dropped `~5` twin->depth copies per frame (`4,800` vs `7,800` over `600` frames), causing indoor lamp shadows to jump or vanish. Preserving the twin->depth copy fixes the artifact at **`0 ms` GPU cost** (`pat-mtl4-samequeue-tilemaps-tbdr-keepopen`).
- *(Apple9 vs Apple10 Metal 4 `ResourceAlias` law, `WinMac #663/#517` multi-Mac Apple9/M6 fixes, Apple9 coherent compute `512` cap `Mullion #725`, HSR/Early-Z SIMD atomic reduction `Mullion #743`, and depth-prepass FMA invariance `Mullion #730` now live in sibling blueprint **`metal4-sync-compute-tbdr.md`**.)*

### v3.15 TBDR Pass-Split Killers, MSAA Resolve Elision, RO DSV, Binning, Shadow Twins & Compression (`Mullion #806/#809/#635`, `srt54558 #387`, `BareMetalVI #1180`, `FDS #23`)
- **Defer Occlusion `ResolveQueryData` to Render-Pass End (`dttdrv/mullion #806`, `mac_verified_adjacent`, M1 Pro):** Issuing `ResolveQueryData` inline between occluded draw batches forces an unnecessary TBDR render-pass split, flushing and reloading on-chip tile memory hundreds of times per frame. Deferring occlusion query resolves until the active render pass closes (while issuing an immediate flush only if a subsequent draw/dispatch introduces a `dstBuffer` read/write hazard) delivered on M1 Pro:
  - **FPS:** **`54 -> 110 FPS` (`+103.7%`)**
  - **Render passes/frame:** **`426 -> 30` (`-93.0%`)**
  - **GPU frame time:** **`3.2 -> 1.4 ms` (`-56.3%`)**
- **Version-Aware Redundant MSAA Resolve Elision (`dttdrv/mullion #809`, `mac_verified_adjacent`, M2 Pro):** Tracking per-MSAA-source modification versions allows the backend to elide repeated identical `ResolveSubresource` calls targeting unchanged MSAA attachments. On M2 Pro, resolves per frame dropped **`2 -> 1`**, **`8,821` redundant resolves** were elided over the run, and resolve GPU cost fell **`1.16 -> 0.59 ms` (`-49.1%`)**.
- **Per-Draw Read-Only DSV Mask & Depth-Writability Pass-Break Law (`dttdrv/mullion #635`, `mac_verified_adjacent`):** Toggling depth writability via a per-draw read-only DSV mask keeps the TBDR render pass open across depth-read draws (avoiding mid-pass flush). **Mandatory Correctness Gate:** Whenever a barrier **restores depth writability** (`DEPTH_READ -> DEPTH_WRITE`), you MUST still break the render pass cleanly, and emit **single-slice non-layered stencil clears** when clearing individual array slices so adjacent depth/stencil slices are not corrupted.
- **Selective Conservative Rasterization Binning (`srt54558 #387`, `mac_verified`):** Applying blanket conservative-raster overdraw globally costs `~12 ms/f` on Apple Silicon. Setting **`CONSERVATIVE=binning`** restricts geometry repetition strictly to **memory-writing pixel shaders** (voxelization / UAV-write passes), eliminating `~12 ms` of wasted geometry/fragment overdraw on regular shading draws.
- **16-Bit Depth-Array Writable `twin_plane` Shadows (`BareMetalVI #1180`, merged `0edfcaa6`, `mac_verified`):** Local-light 16-bit depth shadow arrays (`D16_UNORM` arrays written by compute/non-depth paths) require per-slice writable array twins (`twin_plane`) plus a **pre-draw heap sync** back into the sampled depth texture so lighting sees both static and dynamic shadows (`0` GPU errors; measured correctness cost is `+0.3 - 0.4 ms` CPU submit / `+0.3 - 1.2 ms` GPU).
- **Omit Upfront `PixelFormatView` on `Apple7-9` Pure Color RTs (`FDS #23`, `fd7f9bc`, `mac_verified`):** On `Apple7-9` (M1-M4), eagerly setting `MTLTextureUsagePixelFormatView` on every pure color render target disables Apple's hardware lossless RT compression. Omitting `PixelFormatView` upfront (and only creating a view-capable copy lazily if a format-aliasing view is ever requested) kept **`rt_compress=1`** with **`0` texture remakes** and delivered **`2.45x` on `RGBA16F`** and **`1.34x` on `RGBA8`** RT bandwidth tests.
- **Metal 4 Frontier Hypothesis (`TIER-B`, `hypothesis`): Zero-Split `OMSetRenderTargets` via `MTLLogicalToPhysicalColorAttachmentMap`:** On Metal 4 (`Apple9+`), configure render pipelines with `colorAttachmentMappingState = .inherited` and update logical-to-physical MRT slot routing inline via `encoder.setColorAttachmentMap(_:)` without splitting the TBDR render pass on `OMSetRenderTargets` slot permutations. **Mandatory Guard:** Never exceed the hardware tile-memory `bytes/pixel` cap (`32 B/px` on `Apple7-8`, `64 B/px` on `Apple9+` at `1x` MSAA) across the union of physical attachments bound inside the merged pass; verify via a 60-minute `FG=0` ABBA measuring render-pass count, TVB spill rate, and PSNR `>= 50 dB`.

### 1-Hour Validation Suite (4-Arm A/B/B/A + Targeted Edge Probes)
1. **SDK & Indirect Kick Probe (10 min):** Verify SDK headers (`MTLDispatchThreadgroupsIndirectArguments`, `setColorAttachmentMap:`, `Suspending/Resuming`); measure `0 / 512 / 4,096` zero- vs 1-group indirect/ICB draws (`Apple 9+`).
2. **Tile Format, `Suspending`/`Resuming` & TVB Probe (15 min):** Probe tile limits (`RGBA8Unorm` 8 B vs `RGBA8Uint`/`R32Uint` 4 B vs `RGBA16Float` 8 B), `Suspending/Resuming` tile shaders, and `Private` vs `Memoryless` TVB spill.
3. **Discard, Aliasing & Compression Integrity (15 min):** Verify partial-rect `DiscardResource` & `D32S8` isolation; `HoistedCopy` overlap reject vs disjoint hoist; M5 `RGBA8 -> R32/RG16` parity (`PixelFormatView`/`ShaderWrite`) & ARM64-vs-Rosetta `#280` barrier check.
4. **4-Arm Production A/B/B/A (20 min):** Warm T0 windows (no FG, `pipeline_wait == 0.00`, `gpu_errors == 0`): (A) `Private + DontCare` vs `Memoryless`, (B) Split-Lighting fusion (`setColorAttachmentMap:`), (C) minimal usage flags (`Apple 7-9` vs `10+`), (D) Physical-Interval `HoistedCopy` + compacted ICBs. Promote only `PSNR >= 50 dB` wins beating A/A variance.

---

## 8. v3.16 GPU-Counted Indirect Draws, Apple7/8 Mesh-Draw Fusion, Bilateral/Gather Passes & Dense ICBs

- **GPU-Counted Indirect Execution Range (`dttdrv/mullion #818`, merged, `mac_verified_adjacent`, M5 Pro macOS 27.3):** Replacing CPU-bounded indirect draw loops with a GPU-populated **`MTLIndirectCommandBufferExecutionRange`** cut indirect dispatch overhead **`10.91 -> 0.073 ms`** (**`149.5x`**), lifting GravityMark **`12.9 -> 79.8 FPS`** on M5 Pro.
  - **Metal 4 Shader Validation Trap:** Metal 4 shader validation can silently drop GPU-written indirect execution-range reads; run shader validation sweeps on **Metal 3** before benchmarking Metal 4 GPU-counted indirect execution.
- **Apple7/8 Mesh-Draw Fusion (`BareMetalVI #1233/#1234`, `mac_verified`, M1 Max):** On `Apple7`/`Apple8` (M1/M2), where an empty mesh draw costs **`~4 us`** versus **`<0.1 us`** for a vertex draw, merging up to **128 neighboring mesh draws** cut submitted mesh draws **`8,300 -> 1,400`** and reduced total M1 Max GPU frame time by **`-17% to -18%`**.
  - **Official Metal Feature Table Gate (`apple_docs`, Oct 23, 2026):** Native indirect mesh draw arguments and mesh `MTLIndirectCommandBuffer`s gate strictly at **`Apple9+`** (M3/M4/M5/M6); `Apple7`/`Apple8` rely on driver emulation and benefit directly from CPU/compute draw fusion.
- **Finite Sample Grids Are NOT Conservative Rasterization (`BareMetalVI #1240`, `mac_verified` Trap):** Sub-pixel triangles still slip between sample centers on finite `4x`/`16x`/`64x`/`256x` sample grids; never equate higher sample grids with true hardware conservative rasterization.
- **Threadgroup Bilateral, Barnes-Hut & Half-Res `gather()` Wire Resolve (`WinMac #829/#858/#859`, `mac_verified` micro-passes):**
  - **Threadgroup-Tiled Bilateral (`#829`, bit-exact):** Staging tile neighborhoods in **`2,896 B`** of threadgroup memory accelerated bilateral smoothing **`1.46x`** on M3 Pro and **`1.11x`** on M5 with bit-exact output.
  - **Barnes-Hut Spatial Approximation (`#858`, approximate):** Hierarchical spatial aggregation delivered **`2.2x - 2.7x`** speedup at **`0.10%` mean / `0.72%` max error** (opt-in approximate mode; verify visual parity before defaulting).
  - **Half-Res `2x2` `gather()` Steady Wire Resolve (`#859`):** Packing 4 neighbor reads via hardware `2x2` `gather()` cut packed HDR steady-wire resolve **`0.283 -> 0.026 ms`** (**`10.97x`**).
- **Frontier Hypothesis (`B-316-02`, `TIER-B`, `hypothesis`): GPU Stream-Compacted Dense ICB (`Apple9+`):** Combine compute prefix-sum stream compaction with GPU-counted **`MTLIndirectCommandBufferExecutionRange`** (`Mullion #818`) so zero-size / culled indirect draws are stripped into a contiguous dense ICB before `executeCommandsInBuffer:indirectBuffer:`. Validate via 60-minute `FG=0` ABBA on `Apple9+` (M3-M6) measuring GPU draw-dispatch ms, zero-size draw elimination, and Metal 3 shader validation parity (`0` faults).

## 9. v3.17 MSAA Resolve Deduplication, Deferred Occlusion Queries & Fanless Air ICB Negative Win

- **Submission-Time Redundant MSAA Resolve Deduplication (`dttdrv/mullion #809`, `e81be6b`, merged, `mac_verified_adjacent`):** Tracking clean `(msaa_src, resolved_dst)` state at submission elides duplicate resolves: M2 Pro dropped **`2 -> 1`** resolves/frame, GPU resolve cost **`1.16 -> 0.59 ms` (`-49.1%`)**, skipping **`8,821 / 9,096`** frames. **Mandatory invalidation:** dirty immediately on any explicit writer to the MSAA source, UAV or aliasing barriers targeting it, or active predication.
- **Deferred Occlusion Query Resolution (`dttdrv/mullion #806`, `mac_verified_adjacent`):** Deferring visibility-buffer resolves out of mid-frame render-pass splits lifted M1 Pro **`55 -> 110 FPS` (`2x`)**, collapsing **`426 -> 30` passes (`-93%`)** and GPU time **`3.2 -> 1.3 ms` (`-59.4%`)**. **Mandatory early flush:** resolve immediately before `SetPredication`, GPU reads consuming the query buffer, or query-range overwrites.
- **Verified Negative Win: GPU Compute ICB Compaction on Fanless 16 GB Air (`Hayt #152`, `mac_verified` Dead End):** Dropped after a **negative warm ABBA** on a fanless 16 GB Apple10 MacBook Air: extra compute-compaction power degrades sustained thermal equilibrium (`P_sustained <= P_thermal`) more than burst draw-submission savings recover. Keep GPU ICB compaction gated on active-cooled / measured ABBA wins, never default on fanless 16 GB Airs.
