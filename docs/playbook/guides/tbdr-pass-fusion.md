# TBDR Pass Fusion, Indirect Splits, Tile Limits & Lossless Compression (M1-M6)

> **Blueprint `v1.2` · `Playbook v3.3` · `Schema 2.1` (Updated 2026-12-09):** Hardware tile, mesh, MSAA, ICB, and barrier limits are `apple_docs`/`guest_exact` (verified against Apple Metal Feature Set Tables Oct 23, 2026, Apple Metal 3/4 SDK headers & Tech Talk `111431`, MSL Spec, W3C `gpuweb #5351` Jan 2026 minutes, `wgpu` format-size tables, and Microsoft D3D12 `DiscardResource` / Enhanced Barriers specs). Console-port behavior comes from `mac_verified` Apple Silicon traces (`srt54558/macbox-gdk 1166ea8/600936f/76fe144`, `ForjaVI #13/#14/#16`, `BareMetalVI #8/#1008` / `dbbd7637`, `ZverDVD 71e49fc`, `larp-macos 5e39f95`). Adjacent Apple Silicon measurements (`mac_verified_adjacent`) name their workload and chip (`Bloodborne Mac PR #33`, `dttdrv/mullion #514` / `08e08be`, `nxnative #106/#213/#1281/#2306`, `MacNativeGames` / `MacBox #43`, `peanuts-native`, `KosmicKrisp`, `MoltenVK #490/#1879/#2281`, `gpuweb #744/#5460/#6876`, Asahi/Honeykrisp `hk_cmd_draw.c`). Unproven Metal driver behaviors remain `hypothesis` paired with 15-min tests.

## 1. TBDR Realities, Hardware Limits & Tile Format Expansion (`Apple 7-11`)

Apple Silicon GPUs (`Apple 7` M1, `Apple 8` M2, `Apple 9` M3/M4, `Apple 10` M5, `Apple 11` M6) execute each render pass in two phases: a **Tiling Phase** (vertex/object/mesh shaders bin primitives into screen tiles inside the Tiled Vertex Buffer) followed by a **Fragment Phase** (rasterizing and shading each tile inside fast on-chip tile memory). Every unnecessary render-pass split flushes Render Targets (RTs) to unified DRAM and reloads them on the next pass.

### Two Myths to Kill Before Coding
1. **`MTLStorageModeMemoryless` load/store legality (`apple_docs`):** `Memoryless` attachments DO support **`MTLLoadActionClear`** (zero-DRAM on-chip clear) alongside `MTLLoadActionDontCare`, and DO support **`MTLStoreActionMultisampleResolve`** (on-chip MSAA resolve to a `Private` target) alongside `MTLStoreActionDontCare`. Only `Load`, `Store`, and `StoreAndMultisampleResolve` require DRAM backing.
2. **Where multi-GiB RT memory savings actually come from:** A single-frame 1x MSAA 4-MRT G-Buffer (`24 B/px`) plus `D32Float_Stencil8` (`8 B/px`) is **`63.3 MiB` at 1080p**, **`112.5 MiB` at 1440p**, and **`253.1 MiB` at 4K** (mixing 1x G-Buffer with 4x HDR + 4x Depth = `88 B/px` = `696.1 MiB` at 4K across separate passes, since Metal requires uniform `sampleCount` per pass). Reaching `1.5-3.0 GiB` wired reduction requires pairing `Memoryless` with **`MTLHeapTypePlacement` transient aliasing** (eliminating unaliased 3x-in-flight `128 B/px` pools = `2.97 GiB` at 4K; see `mach-vm-uma.md`), decoupling Retina 2x backing via MetalFX, and eliminating duplicate guest/host texture residency (`nxnative #1281`).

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

- **Footnote 6 Shared-Pool Trap:** `imageblock_bytes + threadgroup_bytes <= chosen_layout_cap`. Under **implicit** `[[color(n)]]` layout, combined budget is `128 KiB` (`Apple 7-8`) or `256 KiB` (`Apple 9-11`) with TG capped individually at `32 KiB`. Under **explicit** `[[imageblock_data]]` layout, **`explicit_imageblock + threadgroup <= 32 KiB` across ALL M1-M6** (never add `32 KiB + 32 KiB` as independent pools!).
- **4x MSAA M1/M2 Cliff:** At `32x16` (`2,048` samples/tile), `Apple 7-8` (`128 KiB`) fits only **`64 B/sample`** before dropping tile size to `16x16`; `Apple 9-11` (`256 KiB`) fits the full `128 B/sample` at `32x16` (and `128 B/sample` at `16x16` 8x MSAA on `Apple 10+`).
- **Tile Size Rule:** Leave `tileWidth = tileHeight = 0` by default so Metal chooses the largest legal tile (`32x32` / `32x16`). Forcing `16x16` quadruples tile count (more primitive-list pressure and 50% SIMD waste on 4x4-block tile shaders); only override when a tile shader requires fixed geometry or explicit imageblocks need `> 32 B/px`.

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

1. **`setColorAttachmentMap:` (`macOS 26.0+`, `Apple 7-11`):** Enable `supportColorAttachmentMapping = YES` on the render pass descriptor and bind `MTLLogicalToPhysicalColorAttachmentMap` via `[encoder setColorAttachmentMap:]` to remap shader `[[color(0..k)]]` outputs dynamically across physical attachment subsets without splitting the TBDR pass (available on both `MTLRenderCommandEncoder` and `MTL4RenderCommandEncoder` on macOS 26+).
2. **Parallel Multi-Threaded Pass Stitching (`MTL4RenderEncoderOptions`):** Replaces `MTLParallelRenderCommandEncoder` using per-thread `MTL4CommandAllocator` + `MTL4CommandBuffer`. Follow all 6 SDK invariants strictly:
   - Submit ALL stitched CBs together in **one ordered `[queue commit:cbs count:n]`** (separate commits break stitching and force DRAM store+reload).
   - First CB uses `MTL4RenderEncoderOptionSuspending`; intermediate CBs use `Resuming | Suspending`; final CB uses `MTL4RenderEncoderOptionResuming`.
   - Zero intermixed compute/blit/AS/ML encoders anywhere between stitched CBs.
   - A single CB cannot contain both a `Resuming` pass and a subsequent `Suspending` pass.
   - All stitched CBs must share identical canonical attachment descriptors (apply `loadAction` on the logical start and `storeAction` on the logical end; re-bind per-encoder draw state).
   - *Tile shaders across stitched CBs (`hypothesis`, Test 7.2):* Verify `dispatchThreadsPerTile:` across `Suspending`/`Resuming` boundaries on target macOS 26/27 before relying on it in production.
3. **Unified `MTL4ComputeCommandEncoder` + Explicit Metal 4 Barriers:**
   - `MTL4ComputeCommandEncoder` merges Compute, Blit, and Acceleration-Structure encoders (removing Blit<->Compute transitions). **Concurrency trap:** ops inside `MTL4ComputeCommandEncoder` run **concurrently by default**; emit `[enc barrierAfterEncoderStages:MTLStageBlit beforeEncoderStages:MTLStageDispatch visibilityOptions:MTL4VisibilityOptionDevice]` before dependent kernels.
   - **Breaking the `~500` Global Barrier Wall (`68.3/69 ms`, `~14.4%` overlap on M4 Max `larp-macos 5e39f95`):** On 1 queue, use `MTLDispatchTypeConcurrent` + unified `MTL4ComputeCommandEncoder` + narrow stage barriers (`Fragment -> Dispatch` without blocking `Vertex/Mesh` of the next pass), plus `memoryBarrierWithResources` on UAV clears (`srt54558 76fe144`) and fragment-only TBDR overlap (`ZverDVD 71e49fc` `VICTORY_METAL_RR_FRAG_WAIT=3`, **`-5.5 ms` on M1 Max Apple7**). **Metal 4 barrier non-transitivity:** barriers order *work*, not other barriers (always chain explicit `A->B` and `B->C` if `A` must precede `C`).
   - **1 vs 2 Async Compute Queues Law:** Reconciles `BareMetalVI #8` (`+950 MiB .. +2.4 GB/queue` hidden scratch from dynamic `alloca`s) vs `saltignefer/MetalX` (`up to 46%` async overlap on M3 Max, self-reported): **1 concurrent queue ALWAYS first**; open a 2nd async queue ONLY after eliminating dynamic `alloca`s (`SROA` / select-trees) and verifying `ioreg IOAccelerator "In use system memory"` delta `< 256 MiB/queue` (never blindly on 16 GB).
   - **Mandatory inter-pass `Load` barriers:** Sequential passes sharing an attachment via `MTLLoadActionLoad` MUST emit `Fragment -> Fragment` queue barriers, adding **`MTL4VisibilityOptionResourceAlias`** across `mach_vm_remap` dual-VA aliases (`MacBox #43`).

---

## 3. Indirect Draws, Mesh Caps, Intra-Pass Barrier Splits & ICB Compaction

### Mandatory Render-Pass Close Before Graphics `ExecuteIndirect` (`apple_docs` + `mac_verified`)

- **TBDR Hardware Barrier Law (Feature Set Tables p. 6, fn. 3):** Across **ALL `Apple 3-11` GPUs**, neither Metal 3 `memoryBarrierWithScope:afterStages:beforeStages:` nor Metal 4 `barrierAfterEncoderStages:beforeEncoderStages:` allows **`MTLStageFragment` or `MTLStageTile` in `after`**, nor `MTLBarrierScopeRenderTargets` in `scope`. Because the Tiling Phase fetches indirect arguments (`Vertex`/`Object`/`Mesh`) before the Fragment Phase completes, an open render encoder **cannot** satisfy `Fragment/UAV -> IndirectArgument` in place!
- **`srt54558/macbox-gdk 1166ea8` (`mac_verified`, missing water across all angles):** When an intra-pass barrier lacks `Stream::BARRIER_NO_INDIRECT_BIT` (signaling a potential transition into `D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT`), lookahead stops and an open render pass leaves graphics `ExecuteIndirect` arguments stale or unclamped.
  - **Required Rule:** Distinguish `in_pass_barrier` from `indirect_args_dirty`. If indirect arguments/counters come from a prior fragment/tile write or an un-scoped barrier lacking `BARRIER_NO_INDIRECT_BIT`, **close the open render pass (`endEncoding`)**, run indirect clamp/validation + inter-pass producer/consumer sync (`Fragment -> Vertex | Object | Mesh | Dispatch`), and open a new render pass preserving live attachments.

### 1D Indirect Mesh Clamping & `Apple 7-8` vs `Apple 9-11` Hardware Mesh Split

- **SDK Struct Name (`apple_docs`):** Both Metal 3 and Metal 4 `drawMeshThreadgroupsWithIndirectBuffer:...` expect **`MTLDispatchThreadgroupsIndirectArguments`** (`struct { uint32_t threadgroupsPerGrid[3]; }`, 4-byte aligned; there is NO `MTLDrawMeshThreadgroupsIndirectArguments` struct in Metal SDK headers).
- **1D Zero-Dimension Trap (`mac_verified`, `srt54558 1166ea8`, black beach sand `#66`):** Metal dispatches `grid.x * grid.y * grid.z` threadgroups, so console 1D indirect mesh records `(x, 0, 0)` dispatch **zero** work (`x * 0 * 0 == 0`). When the input ABI is identified as 1D with zero-padded Y/Z, normalize records in the indirect clamp pre-pass to **`(min(g.x, cap), 1u, 1u)`** (preserving `g.x == 0` as a safe 0-group draw; never alter legitimate 3D zero-dimension orders). Note `65535` is the fork clamp, NOT an AGX per-axis limit: enforce actual family grid-product limits (`MTLRenderPipelineState.maxTotalThreadgroupsPerMeshGrid` + MSL `[[max_total_threadgroups_per_mesh_grid(N)]]`):
  - **`Apple 7-8` (M1/M2):** Strictly **`1,024`** total threadgroups/mesh grid (4 GB payload+geometry/draw cap, fn. 10), and **NO native hardware indirect mesh draws or mesh ICBs**. Partition large grids with a base group offset + ID reconstruction (or lower via compute -> indexed draw) rather than silently truncating geometry.
  - **`Apple 9` (M3/M4):** **`1,048,575`** (2^20 - 1, NOT `1,048,576`!) with native HW indirect mesh and mesh ICBs.
  - **`Apple 10-11` (M5/M6):** **`4,194,303`** (2^22 - 1) with native HW indirect mesh, mesh ICBs, and ICB raster/depth-stencil state.
  - *(Mesh payload cap across Apple 7-11 is `16,384 B`, minus `16 B` if declaring `[[threadgroups_per_grid]]`/`[[threads_per_grid]]` and minus `16 B` under Xcode debugger, fn. 11.)*

### `ForjaVI #14/#16` M1 Max (`Apple 7`) Indirect Findings & ICB Compaction

- **Strictly M1 Max `Apple 7` Measurements (`mac_verified`, NOT guaranteed on M2-M5):**
  - `ForjaVI #14` (M1 Max 32 GB, macOS 27.3): `4,600` zero-group indirect mesh draws took `19.65 ms` (**`~4.27 us/draw`**), 1-group indirect took **`~4.55 us`**, and 1-group **direct** mesh draw took **`~4.39 us`**.
  - **`VICTORY_MERGE_DRAWS=1` (`+11% to +13%` FPS):** Merges up to 128 state-compatible indirect mesh draws into one call via GPU parallel prefix sums + binary search (`~3.5-4x` fewer draws, amortizing the `~4.3-4.5 us` kick cost).
  - **`VICTORY_METAL_CLAMP_NO_SPLIT=1` (`~-3 to -6 ms` est. / `-8.2 ms` obs. with scene shift):** Coalesces indirect-argument clamp compute dispatches instead of splitting compute encoders between draw batches.
  - **Dead end (`MESH_OBJECT=1`):** Replacing the compute clamp pre-pass with an Object-shader wrapper cut compute ~75% **but inflated render->render idle `~95 -> ~430 ms / 5 s`**, regressing FPS (`12.5 -> 11.9-12.1`).
  - **Attribution correction (`VICTORY_HALVES_GROUP_SKIP=1`, `-4.5 ms` T0 M1 Max):** Despite the workload containing `103/128` empty indirect bins, `VICTORY_HALVES_GROUP_SKIP=1` is a **Wave64->Wave32 shader-compiler optimization** preserving threadgroup-uniform `execz` skip branches inside active kernels (see `shaders-air-agx.md`), NOT empty indirect-bin compaction!
- **`MTLIndirectCommandBuffer` (ICB) Compaction Split (`apple_docs` + `hypothesis`):**
  - `MTLIndirectCommandTypeDrawMeshThreadgroups` (`1 << 7`) and `DrawMeshThreads` (`1 << 8`) ship from macOS 14+ on **`Apple 9-11` only**; indexed/vertex/compute ICBs work across **`Apple 7-11`**.
  - **Compaction pattern:** Use a GPU prefix-sum compute kernel to filter out `0`-group/culled commands into dense `[0 .. N_active)` slots, write `MTLIndirectCommandBufferExecutionRange { 0, N_active }`, and run one `executeCommandsInBuffer:indirectBuffer:` (4-byte aligned `MTLGPUAddress` on Metal 4). *Caveat (`hypothesis`, Test 7.3):* Apple documents CPU host encoding of mesh ICBs (`MTLIndirectRenderCommand.drawMeshThreadgroups:...`) and GPU encoding of indexed ICBs; verify MSL GPU encoding of mesh ICB commands against the local SDK before assuming GPU-encoded mesh ICBs (fallback: CPU-recorded ICB + GPU range, or `VICTORY_MERGE_DRAWS` / native indirect mesh).
  - **5 ICB Traps:** (1) All ICB-referenced resources + ICB + range buffer must live in per-CB `MTLResidencySet`s (`useResidencySet:` <= 32/CB; never queue-attached `mach-vm-uma.md`); (2) set `supportIndirectCommandBuffers = YES` on PSOs; (3) only **`Apple 10+`** supports ICB raster/depth-stencil state changes (split ICBs on state changes on `Apple 7-9`); (4) keep buffer bind counts to `1-2` root argument-table pointers to avoid per-command ICB bloat; (5) Metal 4 `executeCommands` has no `.indirect` stage: emit explicit `Dispatch -> Vertex | Object | Mesh` queue barriers before executing the ICB.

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

- **Guard 4 (Covered-Quad `Load -> DontCare` Heuristic):** Valid ONLY when the first draw covers the full slice viewport + scissor with no blending, full channel writeMask, no `discard_fragment()`, and unconditional depth pass.
- **Guard 5 (Verified Apple Silicon Clear Errata, `mac_verified_adjacent`):**
  - **M3 Pro (macOS 27.3) `>= 4096x4096` `Depth32Float` clear-only pass** throws `kIOGPUCommandBufferCallbackErrorOutOfMemory` (`nxnative #2306`): zero huge depth targets via row-band blits from a 4 MiB zero buffer.
  - **M1-M5 `Depth16Unorm` load-clear rounding (`KosmicKrisp`):** `clearDepth = 0.5` stores `32767` vs shader `32768`, breaking `EQUAL` depth tests; snap D16 clear values with quarter-unit tolerance.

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

- **`optimizeContentsForGPUAccess:` ROI (`apple_docs`):** `Private` textures filled via render passes or `copyFromBuffer:toTexture:` (preferred upload path, especially on M5 per `Tech Talk 111431`) are compressed automatically. Call `optimizeContentsForGPUAccess:` (Metal 3 Blit / Metal 4 Compute) ONLY once after CPU `replaceRegion:` uploads on static/multi-frame uncompressed `Shared` textures read repeatedly; never on `Private` RTs post-pass, BC/ASTC textures, per-frame dynamic uploads, or CPU-readback targets (`allowGPUOptimizedContents = NO`).
- **Safe Pre-Bind Migration Protocol (`Bloodborne Mac PR #33` + `ForjaVI #13`):** Mid-frame RT recreation while bindless heaps/CBs hold old `gpuResourceID`s caused faults and `~1 FPS` (`ForjaVI #13`). Strip `ShaderWrite` only on `![device supportsFamily:MTLGPUFamilyApple10]` and `PixelFormatView` when no cross-class cast is predicted. On unexpected bind: allocate upgraded texture (or `MakeTwins` for BC) outside any open render pass, GPU-copy live subresources, update descriptor slots + per-CB `MTLResidencySet`, defer old release until GPU completion, and persist the flag at creation.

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

Execute profiling captures separately from clean timing runs (Xcode Performance Counters serialize passes for deterministic hardware readings; never sum serial counter times as live overlapped frame time; use Xcode **Visual Timeline** or Instruments **Metal System Trace** for real concurrency). Enumerate `device.counterSets` and check `supportsCounterSampling:` / `MTL4CounterHeap` availability on the target build (warning `mac_verified_adjacent`, `KosmicKrisp` / `Mach9 #115`: verify `> 4` compute timestamps inside one encoder do not drop on macOS 26/27).

| TBDR Failure Mode | Verified Xcode / `MTLCounterResultStatistic` Signal | Pass / Isolation Criterion |
| :--- | :--- | :--- |
| **(a) Redundant `MTLLoadActionLoad`** | Capture shows `Load` on discarded/overwritten target; `GPU Read Bandwidth` drops immediately when switched to `DontCare`/`Clear`. | Equal checksum on live pixels; measurable drop in pass `GPU Read Bandwidth`. |
| **(b) Partial Render / TVB Spill** | Non-linear time + simultaneous `GPU Read` and `GPU Write Bandwidth` jump when scaling triangles/varyings at fixed fragment cost & MRT layout (correlate with tiler/renderer split in Metal System Trace). | Zero unexplained mid-pass tiler-to-renderer stalls across target geometry budgets. |
| **(c) Broken HSR vs Useful Z-Prepass** | `MTLCounterResultStatistic.fragmentInvocations` / pixels shaded (`Overdraw >> 1.5x` on opaque pass) vs Z-prepass `vertexInvocations` + tiler time. | Unsorted opaque pass achieves `Overdraw ~ 1.0x`; keep Z-prepass ONLY if removing it raises total frame time or breaks Hi-Z/SSAO. |
| **(d) Lost Lossless Compression** | High `Texture Write` Performance Limiter + `GPU Write/Read Bandwidth` near `1.0x` uncompressed `W*H*Bpp`; on M5 (`Tech Talk 111431`), texture-read compression ratio track `> 1.0` confirms savings. | Removing unused `ShaderWrite` (`Apple 7-9`) or `PixelFormatView` drops traffic `25-50%` with bit-exact output. |
| **(e) Empty Indirect Kick Tax** | Linear GPU time slope vs count of `0`-group indirect records (low `Occupancy` paired with low ALU/Memory Limiters = front-end starvation). | Compare `0`-group vs `1`-group direct/indirect/ICB compacted runs using stage timestamps; verify `xcrun --find metalperftrace` / `gpucapture` on macOS 27 builds. |

### 1-Hour Validation Suite (4-Arm A/B/B/A + Targeted Edge Probes)
1. **SDK & Indirect Kick Probe (10 min):** Verify active SDK headers (`MTLDispatchThreadgroupsIndirectArguments`, `MTLIndirectCommandTypeDrawMeshThreadgroups`, `setColorAttachmentMap:`, `MTL4RenderEncoderOptionSuspending/Resuming`). Measure GPU time slope for `0 / 512 / 4,096` zero-group and 1-group draws across direct mesh, indirect mesh, indirect compute, and compacted ICBs (testing both CPU-recorded and MSL GPU-encoded mesh ICB support on `Apple 9+`).
2. **Tile Format, `Suspending`/`Resuming` & `Memoryless` TVB Probe (15 min):** Probe implicit tile validation limits for `RGBA8Unorm` (8 B) vs `RGBA8Uint`/`R32Uint` (4 B) vs `RGBA16Float` (8 B). Test `MTL4RenderEncoderOptionSuspending/Resuming` in one `commit:count:` with a tile shader across the CB boundary. Sweep triangle count + varying width on `Private` vs `Memoryless` passes to isolate TVB Partial-Render spill behavior.
3. **Discard, Aliasing & Compression Integrity (15 min):** Seed sentinel patterns across slices/stencil to verify partial-rect `DiscardResource` and `D32S8` plane isolation; test `HoistedCopy` with 64 B overlapping `bytesNoCopy` aliases (must reject) vs disjoint intervals (must hoist); verify M5 `RGBA8 -> R32/RG16` bit parity with/without `PixelFormatView` and `ShaderWrite`.
4. **4-Arm Production A/B/B/A (20 min):** On warm steady-state T0 windows (no FG, fixed internal resolution, `pipeline_wait == 0.00`, `gpu_errors == 0`), compare: (A) `Private + DontCare` vs `Memoryless`, (B) Split-Lighting fusion (`[[color(0..k)]]` + `setColorAttachmentMap:` + `R32Float` eye-depth) vs split encoders, (C) minimal vs catch-all usage flags (`Apple 7-9` vs `Apple 10+`), (D) Physical-Interval `HoistedCopy` + compacted ICB / merged mesh draws. Promote only arms beating A/A variance on native p95/p99 with zero Metal validation errors and `PSNR >= 50 dB` (bit-exact where required).
