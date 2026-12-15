# Persistent Console BVH Mirroring, Hardware RT & MetalFX Reconstruction (M1-M6)

> **Blueprint `v1.7` · `Playbook v3.9` · `Schema 2.1` (Updated 2026-12-15):** Metal 3/4 RT descriptors, usage flags, MSL `intersector` rules, and `MetalFX.framework` (`MTLFXTemporalScaler`, `MTLFXTemporalDenoisedScaler`, `MTLFXFrameInterpolator` and `MTL4FX*` variants) are `apple_docs`/`guest_exact` (macOS 15/26/27 SDK headers, Metal-cpp `27.0.1`, Metal Feature Set Tables Oct 23, 2026, MSL Spec Jun 4, 2026, WWDC25/26 MetalFX sessions, DXR/DirectSR, FSR2/3.1, RDNA2 ISA / GPURT). Console baselines come from `mac_verified` traces (`MacBox #53/#114`, `srt54558 #39/#41/#74/#96/#153/#163/#220/#318/#322/#330` & `76fe144/e02ecac`, `MetalWatch #14`, `larp-macos #2/#20/#21`, `WinMac #3/3dda229/#29/#30/#35/#118/#127/#145/#172/42d13ca`, `MetalX 8d83d80/#19`, `dpkn` M3 Max, `denisaraujo` M5 Pro 24 GB, `zzoko 0027`, `vodka ad61e45/d29b40a`, `vodka-macos c854a2e/11095dc/#2`). Adjacent evidence (`mac_verified_adjacent`) names its workload (`dttdrv/mullion #513/#624/v0.5`, `UzenUPoZiTiV4ik v4.6/v4.7`, `pikandchute v4.8.2/v4.8.3/#1`, `Kapoulkine Apr 2025`, `OptiScaler`, `vkd3d-proton`, `DXMT`). `srt#74` (`MTLFXTemporalScaler` BIF0 fault), `WinMac #35` (`62%` 5x GPU cliff), and surgical IR call-site RayQuery lowering remain quarantined.

## 1. Persistent Console BVH -> Metal BLAS/TLAS Mirroring (`Apple 9-11`)

**v3.5/v3.6 HW RayQuery Calibration (`mac_verified`, `srt54558 #153/#163`, `dpkn` M3 Max, `denisaraujo` M5 Pro 24 GB):** On M4 10c 24 GB (`Apple 9`), HW RayQuery **beats SW BVH4 by `15-18%` total GPU (`-23%` to `-28%` compute)** once two traps are fixed: (1) switching TLAS from `PreferFastBuild` (`+25.5 ms/f` trap on `~2,550` instances -> `66.2-67.9 ms` GPU) to **`PreferFastIntersection` (macOS 26+) / `UsageNone` (macOS 15)** drops GPU to **`39.5-41.5 ms`** (vs `45.7-48.8 ms` SW BVH4, `-240` dispatches, `64 MiB` static BLAS compaction to `151-202 MiB`); (2) reading the real **`80-byte` batched BVH stride** lifts BLAS coverage `44% -> 99%` (`#163`). **Multi-Mac Reality Check (v3.6):** `dpkn` M3 Max reaches SW parity (**`13.2` HW vs `13.5-13.9` SW FPS at `~30%` match** after fixing `7.9 FPS` + page fault), while `denisaraujo` 24 GB M5 Pro `e02ecac` still runs **`~16` vs `~21` real FPS** with lit-floor denoiser noise and a **6-min `submit#N:indirect` page fault (`15.8/17.8 GiB`)** -> **keep HW RT opt-in on 24 GB** pending transitive residency/denoiser audit. Keep `Apple 7/8` (M1/M2) D3D12 off Metal 4 RT (`mullion #513`).
- **Quarantined (`hypothesis`):** Surgical IR call-site RayQuery lowering (replacing only RT traversal call-sites with `<Apple 9` fallback vs full-shader rewrites) paired with root-causing `e02ecac` indirect-RT faults.
*(Background: `MacBox #114` showed `MACBOX_ROOT_VIEW_MB=16/32` truncated BVH arenas into fake 30 FPS black interiors while `64/256 MiB` restored 100% lighting at `3-6 FPS` SW BVH4; naive `HW_RT=1` lost `~3.4x` when BLASes missed static chunks or rebuilt per frame.)*

### Real Mac RT Forensics (`mac_verified`: `srt54558 #41`, `larp-macos #20/#21` & `MetalX 8d83d80/#19`)
- **`srt54558 #41` (2nd-Mac confirmed on M4 Pro 48 GB, `#115`):** Fixing SW BVH4 RTAS SRV/page-table coverage and HW RT indoor GI descriptors resolved blue/dark Series S indoor GI and eliminated multi-minute `barriers::in_step` compile hangs.
- **Miss-Only Variant Isolation & Empirical Wine Loader Signing (`larp-macos #20/#21`, 100% clean-room):** Replacing suspect shaders with miss-only variants proved that `BIF0` RT faults originated from **non-ray buffer loads inside screen-space shadow ray shaders** (even with ray mask `0` and zero trace queries!), and that D3DMetal safely returns a miss on invalid rays/TLAS/NaNs. Empirically, ad-hoc signing the Wine loader (`codesign --force --sign -`) unlocked **93 min + 26 min of 4K MetalFX + D3DMetal DXR 1.1 at 15.5 / 15.2 median native FPS with 0 GPU errors on M4 Max 128 GB** (label strictly as verified empirical community observation; root cause undocumented by Apple).
- **Full Xbox BVH Decode Cost Delta (`MetalX 8d83d80/#19`, M3 Max 36 GB):** Enabling full Xbox BVH decode (`VICTORY_RT_XBOX_DECODE=1`) costs **`94.69 ms/f` GPU vs `59.59 ms/f`** without decode (`VICTORY_RT_XBOX_DECODE=0`), with 0 GPU faults and 0 swapouts.
- **Zero-Spill SW `bvh_box` `is16` Split (`srt54558 76fe144`) & HW RT Staging (`#318`):** Splitting `bvh_box` by `is16` to return only the 4 sorted `i32` child pointers (`4` phis, **`0` VGPR spill**) avoids `24` `f16_to_f32` conversions + shifts + selects on `box32`, paired with canonical `fneg`/`fmad` in `bvh_triangle` (`119/119` Metal tests). On HW RT (`srt54558 #318`), fix packed index remap base `512`, size TLAS instance staging above `15,420` instances, and preserve candidate rejection order.

### Path A: Standard DXR (`BuildRaytracingAccelerationStructure`)
- **Persistent Static BLAS Cache (`hypothesis`, Test 7.2):** Key immutable world BLASes by `(va_space, vb_alloc, ib_alloc, offsets, generations, vertex_format, stride, index_format, range, topology, transform, flags)` plus upload mutation epochs (`CopyBufferRegion`/`Map`). Build and compact static world meshes **once** per generation, never per frame.
- **2-Stage Async Static Compaction (`apple_docs`):**
  1. Build uncompacted BLAS into a transient `MTLHeapTypePlacement` slot (`MTLAccelerationStructureUsagePreferFastIntersection` on macOS 26+ `Apple 9+`, or `None` on macOS 15).
  2. Emit `writeCompactedAccelerationStructureSize:toBuffer:` (Metal 4 `MTL4BufferRange`; Metal 3 `MTLAccelerationStructureCommandEncoder`).
  3. On async completion (1-2 frames later; never `waitUntilCompleted` on render thread), allocate the exact compacted BLAS inside the persistent static BLAS heap, call `copyAndCompactAccelerationStructure:toAccelerationStructure:`, and recycle the transient slot.
- **Metal 4 Zero-Handle Address-Driven Builds (`apple_docs`, `Apple 9+`, `macOS 26+`):** `MTL4AccelerationStructureTriangleGeometryDescriptor` accepts `MTL4BufferRange` (`{bufferAddress, length}`) directly from `MTLBuffer.gpuAddress + offset` (1:1 with DXR GPU VAs without wrapping sub-ranges). `MTL4InstanceAccelerationStructureDescriptor` supports `MTLMatrixLayoutRowMajor` natively on `Apple 9+` (zero 3x4 transpose!) and `MTL4IndirectInstanceAccelerationStructureDescriptor` (`instanceCountBuffer`, `maxInstanceCount`) for GPU-culled instances (`MTLIndirectAccelerationStructureInstanceDescriptor.accelerationStructureID`).
- **Synchronization Rule (`apple_docs` + `hypothesis`):** Apple's `MTL4ComputeCommandEncoder` build docs require the build command buffer to complete before any ray-tracing pass references the acceleration structure (and BLAS builds before TLAS builds). Use sequential command buffers with explicit GPU dependencies (zero CPU waits) and per-CB `MTLResidencySet`s covering all inputs, scratch, and direct/indirect BLASes (`mach-vm-uma.md`). Treat fusing build/refit + RT trace inside ONE `MTL4ComputeCommandEncoder` via `MTLStageAccelerationStructure -> MTLStageDispatch` intrapass barriers strictly as an experimental A/B verified across geometry swaps!

### Path B: Custom Console Compute-Built / Pre-Baked RDNA2 BVH4 Arenas (Zero DXR Calls)
When a title streams pre-baked RDNA2 BVH4 chunks directly from disk without calling DXR build APIs (`MetalWatch #14`):
1. **Prefer Producer Interception First:** Intercept vertex/index buffers and instance metadata at the streaming producer / native asset importer whenever observable.
2. **Async RDNA2 Triangle-Leaf Harvester (When Format Is Verified, `apple_docs` AMD GPURT / RADV `bvh.h` + `hypothesis`):** RDNA2 64-byte triangle leaves store inline FP32 vertices (`+0x00 V0`, `+0x0C V1`, `+0x18 V2`, `+0x24 V3` optional pair vertex, `+0x30 geom_idx_flags`, `+0x34 prim0`, `+0x38 prim1`, `+0x3C triangle_id`), `box16` is 64 B, `box32` is 128 B, and node pointers encode `(byte_offset >> 3) | (type & 7)` (`0..3` tri, `4` box16, `5` box32, `6` inst, `7` proc). Note: boxes alone cannot recover alpha-test or procedural semantics; keep SW BVH4 fallback for unverified/procedural regions. For verified static chunks, run a bounded async GPU walk decoding inline leaves into flat triangle buffers -> compacted persistent Metal BLASes -> atomic TLAS publication (serving SW BVH4 during the 1-3 frame harvest window).
3. **Hybrid Traversal & Crossover Inequality (`hypothesis`):** Trace mirrored static cells on HW (`t_HW`), then trace un-mirrored dynamic/procedural candidates in SW clamped to `min(tMax, t_HW)`. Compare full critical-path time at identical ray fraction `q`:
```text
A(q) = t_SW(q) + t_resolve_A(q) + t_MetalFX_A(q)
B(q) = t_HW(q) + t_SW_remaining(q) + t_merge(q) + t_AS_critical(q) + t_resolve_B(q) + t_recon_B(q)
```
   When ray-weighted HW coverage `alpha < ~0.75`, **reduced-ray SW BVH4 (`MacBox #53`) + `MTL4FXTemporalDenoisedScaler` beats partial full-res HW RT**. Maximum speedup comes from **Arm D** (`alpha >= 0.85` persistent static HW BLASes + half-res tracing + `MTL4FXTemporalDenoisedScaler`).

---

## 2. Metal 3/4 Hardware RT Flags, Intersector UB Rules & Wired-RAM Budgets

### Verified Metal RT Usage Flags & Encoders (`apple_docs`, Xcode 26/27 SDK)
**CRITICAL SYMBOL CORRECTION:** Metal has **NO** `MTLAccelerationStructureUsagePreferFastTrace` flag (DXR bleed-through!). Exact Metal flags:

| Exact `MTLAccelerationStructureUsage` Flag | Bit | OS / GPU Floor | Production Usage |
| :--- | :---: | :---: | :--- |
| `None` / `Refit` / `PreferFastBuild` | `0 / 1<<0 / 1<<1` | macOS 11 / Apple 6+ | `None` on macOS 15 TLAS; `Refit` for skinned BLASes; **NEVER `PreferFastBuild` on TLAS (`+25.5 ms` trap, `#153`)** or refittable BLASes |
| `ExtendedLimits` | `1 << 2` | macOS 12 / Apple 6+ | Avoid unless primitive count exceeds default (hurts trace speed) |
| **`PreferFastIntersection`** | **`1 << 4`** | **macOS 26 / Apple 9+** | **Static world BLASes AND TLAS (`#153`: `66.2 -> 39.5 ms` GPU)** |
| **`MinimizeMemory`** | **`1 << 5`** | **macOS 26 / Apple 9+** | **16/24 GB Macs: mid/far-cell static BLASes** |

- **Code-Verified HW RT Invariants Pack (`srt54558`, `vodka ad61e45/d29b40a`, `vodka-macos c854a2e`, `zzoko 0027`):**
  - **BLAS Sanitize vs RayQuery Endpoint Ordering:** `srt54558` already enforces meshlet bounds + NaN/Inf BLAS sanitize (`metal/bvh_builder.rs:1006`), whereas **both `srt54558` (`rayquery.rs:391`) and `vodka-macos` (`c854a2e rayquery.rs:200`) still use FP `TMin`/`TMax` checks** instead of `vodka ad61e45` bit-ordered endpoint normalization (`order_key` / canonicalized signed zero, mandatory on `<Apple11` FP32 FTZ; `ad61e45` TMin edits overlap 2 of `vodka-macos`'s 3 `LARP_RT_MISS=faulting` shadow variants).
  - **RTAS Build-Generation Readiness & AS Copy Barriers:** `srt54558 update_rtas_slots` (`descriptor/metal.rs:2907`) checks VA match without build-generation readiness; add explicit `#5915` AS copy-stage barriers around `rt::copied`.
  - **D3DMetal-Only RT AS Oversize (`zzoko v1.4 patch 0027`):** Slightly oversizing growing RT acceleration structures stops D3DMetal from dropping thousands of RT structures over 15-20 min, curing whiteout buildup.
  - **Shadow `accept_any_intersection` Ban (`vodka d29b40a`) & 720p HUD Parity (`vodka-macos 11095dc`):** Never apply blanket `accept_any_intersection(true)` on shadow rays consuming `hitT` or alpha; for 720p MetalFX/present paths, `vodka-macos 11095dc` samples 4K RGBA8 HUD once into a persistent `1280x720` plane (exact `3:1` center-texel parity, `-28.1 MiB`, `0.435 -> 0.195 ms` M3 / `0.185 ms` M4).
- **Apple9+ RTU Reorder Stage vs `intersection_query::next()` (`srt54558 #153`):** `Apple 9+` hardware RTU reorders opaque rays automatically; calling `intersection_query::next()` (or setting `FORCE_NON_OPAQUE` `0x2` / `CANDIDATES=1` callbacks) **disables HW reorder and inflates RT scratch**, regressing **`+30..89 ms/frame`** (`77.9-137.6 ms`!). Also avoid `DualBackface` (double-traces full-`tmax` sky misses) and keep async compaction (`writeCompactedSize` / `copyAndCompact`) off the frame `rt_event` critical path.

- **Metal 3 (`MTLAccelerationStructureCommandEncoder`) vs Metal 4 (`MTL4ComputeCommandEncoder`):** `buildAccelerationStructure:descriptor:scratchBuffer:` (`MTL4BufferRange`), `refitAccelerationStructure:descriptor:destination:scratchBuffer:options:` (`MTLAccelerationStructureRefitOptionVertexData = 1<<0`; pass `{0, 0}` if `refitScratchBufferSize == 0`), `writeCompactedAccelerationStructureSize:toBuffer:`, `copyAndCompactAccelerationStructure:toAccelerationStructure:`.
- **Silicon RT Evolution (`apple_docs`):** `Apple 9` (M3/M4): dedicated HW RT + row-major transforms + address-driven Metal 4 builds + `intersection_function_buffer` (64 B align). `Apple 10` (M5): upgraded RT unit + hardware instance-transform acceleration (`Tech Talk 111431`). `Apple 11` (M6): Compute Forward Progress (enables persistent work-stealing ray-sorting megakernels without deadlock).

### Fastest Opaque `metal::raytracing::intersector` & Mandatory MSL UB Guard (`apple_docs`, MSL Spec Jun 2026)
```metal
intersector<triangle_data, instancing> inter;
inter.assume_geometry_type(geometry_type::triangle);
inter.force_opacity(forced_opacity::opaque);
inter.set_opacity_cull_mode(opacity_cull_mode::none); // MANDATORY: MSL spec UB if omitted with force_opacity!
inter.accept_any_intersection(true);                  // Shadow / binary AO rays only
auto hit = inter.intersect(r, tlas, mask);            // Omit intersection_function_table for opaque fast path
```
Verify winding parity explicitly (`MTLAccelerationStructureInstanceOptionTriangleFrontFacingWindingCounterClockwise` vs DXR CW default, `OptionOpaque`, `OptionNonOpaque`, `OptionDisableTriangleCulling`). For alpha-tested foliage/DXR SBTs on `Apple 9+` Metal 4, use `intersector<triangle_data, instancing, intersection_function_buffer>` (`set_base_id`, `set_geometry_multiplier`).

### Wired-RAM Budgeting for BLAS + Scratch + MetalFX (`mac_verified_adjacent` + `hypothesis`)
- **Empirical M4 Anchor (`Kapoulkine Apr 2025`, `1.754M` tris `Lumberyard Bistro`, FP16 positions):** Compacted Apple M4 Metal BLAS = **`53.0 bytes/triangle`** (`93 MB`), roughly 2x NVIDIA Ada (`25.7 B/tri`)! Uncompacted FP32 BLASes run `~90-130 B/tri`, with `buildScratchBufferSize` ~40-70% of uncompacted size; `TLAS` is tiny (`~1-2 MiB` for 10k instances).
- **Mandatory RAM Controls (Staying Strictly Below the `~13.7 GiB` 24 GB Wired Cliff, `mach-vm-uma.md`):**
  1. **Proxy Geometry for Far Cells:** Feed LOD1/LOD2 meshes + quantized `MTLAttributeFormatHalf3` / `Short4Normalized` positions into BLASes beyond `40 m` (`2.5-4x` fewer triangles with negligible GI delta).
  2. **Aliased `MTLHeapTypePlacement` Scratch Pool:** Alias transient uncompacted BLAS targets + build scratch + post-RT scratch inside ONE `32-128 MiB` private placement heap (throttling static builds to `<= 2-4 MiB`/frame during level loads).
  3. **Weighted LRU Eviction:** Evict far cells by `(bytes, recent_rays, rebuild_cost)`, **publishing SW fallback and waiting for last GPU reader BEFORE removing a cell from its per-CB `MTLResidencySet`**.
  - **Initial Working Caps (calibrate locally via ramp):** `16 GB` Mac: **`<= 450 MiB`** total RT+FX (`256 MiB` BLAS / `32 MiB` scratch on `Apple 9+`; `0 MiB` BLAS on M1/M2 SW); `24 GB` Mac: **`<= 950 MiB`** (`640 MiB` BLAS / `64 MiB` scratch); `48+ GB` Mac: **`<= 2,400 MiB`** (`1,800 MiB` BLAS / `128 MiB` scratch).

---

## 3. `MTLFXTemporalDenoisedScaler` & `MTL4FXTemporalDenoisedScaler` (`macOS 26/27`, `Apple 9+` Only)

### Hardware Floor & Runtime Probing (`apple_docs`, Feature Set Tables Oct 23, 2026)
- **Classes (`macOS 26.0+`):** `MTLFXTemporalDenoisedScalerDescriptor` -> `newTemporalDenoisedScalerWithDevice:` (`MTLFXTemporalDenoisedScaler`, Metal 3 CB) or `newTemporalDenoisedScalerWithDevice:compiler:` (`MTL4FXTemporalDenoisedScaler`, Metal 4 CB); both conform to `MTLFXTemporalDenoisedScalerBase : MTLFXFrameInterpolatableScaler`.
- **HARD HARDWARE FLOOR:** Supported **STRICTLY on `Apple 9+` (M3 / M4 / M5 / M6)**; **NOT supported on `M1` (`Apple 7`) or `M2` (`Apple 8`)!** Always probe `+[MTLFXTemporalDenoisedScalerDescriptor supportsDevice:]` and `supportsMetal4FX:`, verify non-`nil` creation, and query `supportedInputContentMinScaleForDevice:` / `MaxScale` (some `Apple 9` configs cap below `3.0x`!).
- **Initialization & M5 Note:** Set `requiresSynchronousInitialization = YES` during loading screens to avoid early-frame neural pipeline compile stalls. *(Epistemic note: WWDC26 attributed joint Neural Engine + GPU Neural Accelerators to the redesigned **temporal scaler** on M5 Pro/Max without publishing `DenoisedScaler` ms tables or exposing `MTLTensor`; measure exact `DenoisedScaler` ms and history RAM locally on M3/M4/M5.)*

### Complete Zero-Guessing Input Texture & Matrix Contract (`apple_docs`, WWDC25 211 & WWDC26 359)

| Property (`MTLFXTemporalDenoisedScalerBase`) | Recommended Format | Exact Mathematical & Coordinate Contract |
| :--- | :--- | :--- |
| `colorTexture` | `RGBA16Float` | **Linear HDR jittered noisy radiance** (pre-tonemap; exact `inputWidth x inputHeight`). |
| `outputTexture` | `RGBA16Float` | **MUST be `MTLStorageModePrivate` + `outputTextureUsage` (`ShaderWrite`!)**; missing `ShaderWrite` yields silent black output! |
| `depthTexture` | `Depth32Float` / `R32Float` | Device depth matching projection & `isDepthReversed` (`YES` default: `1.0` near, `0.0` far). |
| `motionTexture` | `RG16Float` | **Dejittered** `prev_px - curr_px` displacement (upper-left origin; scaled by `motionVectorScaleX/Y`). |
| `diffuseAlbedoTexture` | `RGBA16Float` / `RGBA8Unorm` | **Linear diffuse reflectance with metalness REMOVED:** `baseColor * (1.0 - metallic)` (metallic tint corrupts denoised metals!). |
| `specularAlbedoTexture` | `RGBA16Float` / `RGBA8Unorm` | **Noise-free linear specular reflectance WITH Fresnel / `EnvBRDFApprox(F0, roughness, NoV)`**. |
| `normalTexture` | **`RGBA16Float`** / `RGBA16Snorm` | **World-space unit normals in SIGNED `[-1, +1]`!** Passing `[0, 1]` unorm-packed normals breaks edge-stopping (`n_world = normalize(transpose(R_view) * n_view)`). |
| `roughnessTexture` | `R16Float` / `R8Unorm` | Linear scalar roughness `[0, 1]` (verify perceptual `r` vs `alpha = r^2` on mirror sphere test). |
| `specularHitDistanceTexture` *(optional)* | `R16Float` / `R32Float` | Primary specular reflection ray hit distance (`isSpecularHitDistanceTextureEnabled`; prevents glossy parallax ghosting). |
| **`denoiseStrengthMaskTexture`** *(optional)* | `R8Unorm` | **CRITICAL POLARITY (`apple_docs` verbatim!):** **`0.0` = denoise pixel normally**, **`1.0` = IGNORE pixel (NO denoising!)** (e.g., sky/emissive decals). **Do NOT invert!** |
| `transparencyOverlayTexture` *(optional)* | `RGBA16Float` / `RGBA8Unorm` | Linear non-negative RGB + `[0, 1]` alpha layer (sky, particles, fog) upscaled & composited **without denoising**. |
| `reactiveMaskTexture` *(optional)* | `R8Unorm` | `0.0` = normal history; `1.0` = discard history. Usage getter: `reactiveTextureUsage` (macOS 26, deprecated macOS 27) -> **`reactiveMaskTextureUsage`** (macOS 27!). |
| `exposureTexture` / `preExposure` | **`1x1 R16Float`** / `float` | Texel `(0,0).r` multiplies color (ignored if `isAutoExposureEnabled = YES`); `preExposure` divides color (`C_eval = C_input * E / preExposure`). |
| `worldToViewMatrix`, `viewToClipMatrix` | `simd_float4x4` | **Column-major, column-vector (`P * V * p`)** unjittered matrices (`Z in [0, 1]`). **MUST TRANSPOSE DirectXMath row-vector matrices!** |
| **`shouldResetHistory`** | `BOOL` | **CRITICAL NAMING TRAP:** Named **`shouldResetHistory`** (NOT `reset` as on `MTLFXTemporalScalerBase`!). Set `YES` on cuts/teleports/frame 0. |

- **Primary Surface Replacement (WWDC26 359):** On low-roughness mirrors (`roughness < 0.08`), replace `(diffuseAlbedo, normal, roughness)` with the reflected hit's surface properties; on refractive glass, Fresnel-blend reflected and refracted properties.
- **Pipeline Collapse Strategy (`hypothesis`, Test 7.3):** Console titles often run 3 separate spatial-temporal denoisers (RTGI + reflections + shadows) plus TAA/FSR (`6-12 ms`). Trace `0.25x-0.5x` rays with decorrelated Sobol/blue-noise + NEE/MIS, resolve into one linear HDR `colorTexture` (separating `resolve_ms` from `denoise_upscale_ms`), and run `MTL4FXTemporalDenoisedScaler` once!

---

## 4. Bit-Exact DX12/Console -> `MTLFXTemporalScaler` / `MTL4FXTemporalScaler` Contract

Supported across **`Apple 7-11`** (`M1-M6`, Metal 3 macOS 13+, Metal 4 macOS 26+). Six silent bugs destroy visual quality with zero Metal API errors:

### 1. Motion-Vector Sign & Y-Flip (`motionVectorScaleX`, `motionVectorScaleY`, `apple_docs`)
With scales `(1, 1)`, MetalFX expects **`(prev_px - curr_px)`** in input-pixel space with **`(0, 0)` upper-left (`+X` right, `+Y` down)**: an object moving down-right by `(+10, +10)` px MUST produce **`(-10, -10)`**. Because NDC has `+Y` UP while framebuffers have `+Y` DOWN, NDC `prev - curr` **requires a NEGATIVE Y scale** (`W = inputContentWidth`, `H = inputContentHeight`):

| Engine / API Motion-Vector Encoding | `motionVectorScaleX` | `motionVectorScaleY` |
| :--- | :---: | :---: |
| **Metal / D3D12 NDC (`ndcPrev - ndcCurr`, `+Y` up)** | **`+0.5f * W`** | **`-0.5f * H`** *(negative Y!)* |
| **Metal / D3D12 NDC (`ndcCurr - ndcPrev`, `+Y` up)** | **`-0.5f * W`** | **`+0.5f * H`** |
| **Top-Left UV (`uvPrev - uvCurr`, `+V` down)** | **`+1.0f * W`** | **`+1.0f * H`** |
| **Top-Left UV (`uvCurr - uvPrev`, UE5/Unity velocity)** | **`-1.0f * W`** | **`-1.0f * H`** |
| **FSR2 / FSR3 / DirectSR Hooked MV** (`prev - curr`) | `+fsrScale.x` | `+fsrScale.y` *(convert if output-res!)* |
| **Input Pixel Space (`pxPrev - pxCurr`, top-left)** | `+1.0f` | `+1.0f` |

- **Dejittering & macOS 27 Flags:** Remove subpixel jitter from MVs (`d_unjittered = d_jittered + j_curr - j_prev`), OR on **macOS 27+** enable `isJitteredMotionVectorsEnabled = YES` (and `isOutputResolutionMotionVectorsEnabled = YES` if MVs are at output resolution); never apply jitter correction twice!

### 2. Subpixel Jitter (`jitterOffsetX/Y`) & Mandatory Negative Mip Bias (`apple_docs`)
- Generate Halton `(base 2, base 3)` in `[-0.5, +0.5]` px with phase length `N = ceil(8 * (W_out / W_in)^2)` (never `(0, 0)`).
- Shifting geometry in Metal pixel space by `(+jx, +jy)` (`+jx` right, `+jy` down) adds `clip.x += (+2*jx/W)*clip.w`, `clip.y += (-2*jy/H)*clip.w` (check `DirectSR` camera jitter `J`: if `J` shifts camera opposite to scene, pass `j = -J`!). Set `jitterOffsetX = +jx`, `jitterOffsetY = +jy` (verify via Oracle 7.1!).
- **Mandatory Negative Texture Mip Bias:** Without `mipBias = log2(W_render / W_display) - 1.0` (or `log2(W_render / W_display)` with sharpening), upscaled textures look soft/blurry.

### 3-6. Depth, Reactivity, Exposure, Reset, Usage Flags & Fallback
- **`isDepthReversed`:** Defaults to `YES` (`1.0` near, `0.0` far); explicitly set `NO` for legacy standard-Z titles.
- **`reactiveMaskTexture` (`macOS 14.4+`, `R8Unorm`):** Populate for water, particles, wind foliage, and decals (`0` = history, `1` = discard history).
- **Exposure & Reset (`larp-macos #2`, `apple_docs`):** Exact temporal formula is **`(colorTexture / preExposure) * exposureTexture[0,0].r`**; `isAutoExposureEnabled = YES` ignores `exposureTexture`. On pre-exposed linear HDR titles, **auto-exposure (`0x4b`) causes `0/NaN` black-frame episodes (`43/57` black frames)**; `larp-macos #2` sets **`isAutoExposureEnabled = false` (`LARP_DLSS_AUTO_EXPOSURE=0`, exposure `1.0`) -> `0/61` black frames on M6 32 GB & clean on M4 Max**. Note: `colorProcessingMode` exists **only on `MTLFXSpatialScaler`**, NOT `TemporalScaler`. Set **`scaler.reset = YES`** on cuts/teleports (`> 45 deg` / `> 10 m`).
- **Background Prewarm, Residency, `wine-preloader` Signing, D3DMetal 4.0b4 & `62%` Cliff (`WinMac #3/#29/#30/#35`, `vodka-macos #2`):**
  - **Utility-Queue Prewarm (`WinMac #29/#30`, M5 32 GB):** Prewarm `MTLFXTemporalScaler` on a background utility queue (`-80%` submit `460-515 -> 62-116 ms`, `-97%` page-ins `3,223 -> 89`, curing the `879-1014 ms` first upscale stall).
  - **D3DMetal 4.0b4 MetalFX Stall (`vodka-macos #2`, M4 Max, D3DMetal-only):** GPTK 4.0b4 cured 8/8 4.0b3 queue-0 stalls (`78m/210m+` clean) and clears `0xBAD00004` with a zero-byte `nvngx_dlss.dll` next to `nvngx_dlssg.dll`, yet enabling MetalFX on M4 Max re-triggers a silent `N-1` queue-0 fence stall in `~9 s` even with FG off.
  - **`58% -> 62%` GPU Cliff (`WinMac #35`, M5 Pro 24 GB):** Stepping render scale from `58% -> 62%` (`1120x624 -> 1184x672`) triggers a non-linear 5x GPU cliff (`30-40 -> 212 ms`) with flat `11.6-12.4 GiB` RAM in heavy vegetation scenes (keep Balanced `<= 58%` pending fix).
  - **Signing, Fence & `MTL4FX` (`apple_docs`, `WinMac #3`):** `outputTexture` MUST be `MTLStorageModePrivate` + `ShaderWrite`. Set `scaler.fence` on untracked/`makeAliasable` targets. CrossOver can launch via an unsigned named link to `wine-preloader` (`CS_VALID=0`), silently downgrading `MTLFXTemporalScaler` to spatial fallback -> **ad-hoc sign `wine-preloader` (`CS_VALID=1`)** (for focus-time `libMoltenVK.dylib` `CS_VALID` loss, see `darwin-io-tdp-runtime.md`). Bind client textures via per-CB `MTLResidencySet` on Metal 4 (`mach-vm-uma.md`). Beware macOS 26.6 `MTL4FX` silent no-op bugs (`FB146436460`/`FB146436741`) and quarantined `srt#74` (`MTLFXTemporalScaler` `BIF0` fault on aliased targets where bilinear runs `27.79 FPS` clean). Fall back to `MTLFXSpatialScaler` ONLY when depth/motion cannot be extracted.

---

## 5. `MTLFXFrameInterpolator` / `MTL4FXFrameInterpolator` (`macOS 26+`) Quality & UI Contract

*(For 3-drawable `CAMetalLayer` stalls, `fg_inflight_drawables <= 1`, and `displaySyncEnabled = YES`, see `darwin-io-tdp-runtime.md`.)*

Supported on **`macOS 26.0+`**, **`Apple 5+`** (all `M1-M6`; always probe `supportsDevice:` / `supportsMetal4FX:`). Insert **after tone mapping**, linking the upstream scaler via `descriptor.scaler` (`MTLFXFrameInterpolatableScaler`):
- **Four Fatal Unit & Parameter Traps (`apple_docs`):**
  1. **`fieldOfView` is vertical FOV in DEGREES** (NOT radians! Passing radians breaks frustum disocclusion!).
  2. **`deltaTime` is in SECONDS** (`0.01667f` at 60 FPS, NOT milliseconds!).
  3. **`nearPlane` & `farPlane` must be finite positive floats** (clamp infinite Reversed-Z far plane to e.g. `10000.0f`; never `INFINITY` or `0.0f`).
  4. **`shouldResetHistory = YES`** on first valid frame, camera cuts, projection changes, and menu transitions (and bypass FG completely on static full-screen menus!). On macOS 27+, set `requiresPrevColorTexture` if letting MetalFX track `prevColorTexture`, and pass unjittered `worldToViewMatrix`/`viewToClipMatrix`.
- **Three Valid HUD/UI Separation Modes (NEVER pass HUD-composited `colorTexture` with `uiTexture = nil`!):**
  1. **Mode A (Best for bridges):** Uncomposited offscreen `uiTexture` with `isUITextureComposited = NO` (ObjC getter `uiTextureComposited`, setter `setIsUITextureComposited:`).
  2. **Mode B (Pre-composited fallback):** Pass clean `prevColorTexture`/`colorTexture` + HUD-composited `uiTexture` with `isUITextureComposited = YES` (note inferred alpha decomposition can lose fine edge detail).
  3. **Mode C (Best for native Metal):** Interpolate HUD-free scene (`uiTexture = nil`), then render HUD on **both** interpolated and real frames for native 120 Hz UI crispness.
- **Base-FPS Floor & Opt-In Optical Flow (`srt54558 #220`):** Gate FG strictly to **`>= 35-40 FPS` native base**; never use FG to mask a `6 FPS` RT bottleneck! For natively rendered titles lacking FidelityFX depth/motion, `srt54558 #220` adds opt-in **`MACBOX_METALFX_FG_FLOW=1`** luma-pyramid optical flow (keep opt-in).

---

## 6. Ray-Budget Engineering, SKU Ladder & Fast-Track Interception

### Strict RT Integrity Accounting: Tier A / Tier B / Tier C (`mac_verified` + `apple_docs`)
Never bundle silent visual-quality cuts into "zero-loss" RT optimizations. Classify every RT intervention strictly:
- **Tier A (Zero-Quality-Loss):**
  1. `assume_geometry_type(geometry_type::triangle)` / `RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES` ONLY when the TLAS is verified to contain `0` procedural AABBs.
  2. Separate certified-opaque submeshes into `MTLAccelerationStructureGeometryFlagOpaque` geometry descriptors; group materials sharing the same alpha-test function outside the candidate loop.
  3. **CoW BLAS vertex-position pool sharing** (`-150 to -400 MiB` RAM, zero redundant copies of static vertex buffers).
  4. **`srt54558 76fe144` `bvh_box` `is16` 4-phi split** (`0` VGPR spill) + canonical `fneg`/`fmad` `bvh_triangle`.
- **Tier B (Visually Lossless, Validated with FLIP + FovVideoVDP):** `MTL4FXTemporalDenoisedScaler` at **`1.0x` native** replacing multi-pass denoiser chains (`-4 to -7 ms` estimated, `Apple 9+` only), or `1.3x` quality scaling. Always measure full critical-path budget: `traversal + guides + denoise + upscale + barriers + history`.
- **Tier C (Opt-In Quality Cut, NEVER Silent Default):** Global `RAY_FLAG_FORCE_OPAQUE` / `force_opacity(opaque)` over alpha-test foliage/hair (`-25% to -40%` RT pass time, but turns leaves into solid boxes), `TMax` trimming, ray/volumetric step cuts, and `>= 1.5x` scaling.

### Four Physically Faithful RT Ray Cuts (Zero Blackout Regression, `hypothesis`)
1. **Half-Res / Checkerboard RT (`0.5x` or `0.25x` samples) + `MTL4FXTemporalDenoisedScaler`:** Alternating checkerboard parity preserves fresh disocclusions and contact edges while cutting trace count `2x-4x`.
2. **Amortized World GI Probes (`1/2-1/4` round-robin):** Update `probe_idx % K == frame_idx % K` with a priority queue for doors, dynamic lights, and newly streamed indoor cells (`-60% to -75%` secondary probe rays).
3. **Sky & Far-Depth Early-Out + `simd_ballot` Wavefront Compaction:** Cull sky via an explicit coverage/material mask (do NOT rely blindly on `depth == 0.0` in Reversed-Z if far geometry clamps to `0`!), clamp `tMax` indoors (`30-60 m`) vs outdoors (`80-120 m`), and compact active lanes via `simd_ballot` + `simd_prefix_exclusive_sum(uint(active))` + scatter before tracing.
4. **Specular Roughness Cutoff + 1-Bounce Cap:** Transition noisy wide-cone glossy reflections (`roughness > 0.45-0.75` by SKU) smoothly into the world irradiance/SH cache, keeping 1 diffuse bounce + probe infinite bounce.

### SKU x RAM Operational Ladder (Calibrate Admission with `GPU_RT_budget = target_ms - p95_rest - margin`)

| SKU Tier (Family / RAM / OS) | RT Backend & Ray Budget | Reconstruction Stack | Wired RT+FX Cap |
| :--- | :--- | :--- | :---: |
| **`16 GB` M1 / M2** (`Apple 7-8`, NO HW RT, NO DenoisedScaler) | SW BVH4 (`MacBox #53`), `0.25x-0.5x` rays, `1/4` probes, `r > 0.45` cutoff | Engine denoiser + `MTLFXTemporalScaler` (or `Spatial` fallback) | **`<= 450 MiB`** |
| **`16 GB` M3 / M4** (`Apple 9`, `macOS 26/27`) | Compacted LOD1 HW BLAS (`MinimizeMemory`) + half-res checkerboard, `1/3` probes, `r > 0.55` | `MTL4FXTemporalDenoisedScaler` (`720p->1080p/1440p`) | **`<= 450 MiB`** |
| **`24 GB` M3/M4 Pro & M5** (`Apple 9-10`, `macOS 26/27`) | Start Arm B (reduced SW + Denoised), promote validated static cells to HW BLAS (`PreferFastIntersection` near / `MinimizeMemory` far), `0.5x`, `r > 0.65` | `MTL4FXTemporalDenoisedScaler` (`960p->1440p`) + optional FG (`>= 40 FPS` base) | **`<= 950 MiB`** |
| **`48+ GB` M4/M5/M6 Max/Ultra** (`Apple 9-11`) | Full persistent HW BLAS (`PreferFastIntersection`), `0.67x` RTGI+Refl+Shadows, `r > 0.80` (M6 persistent ray-sort) | `MTL4FXTemporalDenoisedScaler` (`1440p->4K`) + `MTL4FXFrameInterpolator` | **`<= 2,400 MiB`** |

### 4-Tier Clean-Room Upscaler & Denoiser Interception Stack (`apple_docs` + `mac_verified_adjacent`)
Redirect the title's existing temporal/RT boundaries into MetalFX without hardcoded offsets or binary signatures:
1. **Tier 1: DirectSR Proxy (`ID3D12DSRDeviceFactory` / `IDSRSuperResUpscaler::Execute`):** Harvest `Color`, `Depth`, `MotionVectors`, `pExposureScaleTexture`, `ReactiveMask`, `Output`, `JitterOffset`, `MotionVectorScale`, `Reset` -> encode `MTL4FXTemporalScaler` directly.
2. **Tier 2: AMD FSR 2 / FSR 3.1 Proxy (`OptiScaler` `FSR3_Dx12.cpp` pattern, `ffxDispatch` / `FfxFsr2DispatchDescription`):** Map 1:1 into MetalFX, remembering **`fieldOfView = cameraFovAngleVertical * (180.0f / M_PI)` (rad -> deg)** and **`deltaTime = frameTimeDelta * 0.001f` (ms -> s)**, converting 8-bit MVs or output-res MVs cleanly!
3. **Tier 3: `NVSDK_NGX` SR/RR/FG Shim (`dttdrv/mullion v0.5` `src/nvngx/nvngx_d3d12.cpp` open-source precedent):** Intercepts DLSS SR, **DLSS-RR (`DenoisedUpscale`: color, depth, motion, albedos, normals, roughness, matrices)**, and FG into MetalFX (transpose DX matrices; validate normal signedness; note closed `D3DMetal`/GPTK 4 is a black-box comparator only).
4. **Tier 4: Structural Render-Graph Interception (`hypothesis`):** For statically linked TAA/denoisers, match pass topology structurally (render-res HDR + Depth + `RG16F` MV + display-res history UAV -> display-res output; or noisy RT + G-buffer guides), validate against motion/depth/exposure changes, and isolate MetalFX in retained CBs so untracked MetalFX textures never race with D3D12 hazards.

### v3.9 FSR 4.1.2 INT8 Lite, MetalFX Neural & HW RT Updates (`WinMac #118/#127/#145/#172`, `srt54558 #318/#322/#330`, `mullion #624`)
- **HW RT Light Leaks, Multi-Staging TLAS & Per-Job BLAS Scratch (`srt54558 #318/#322/#330`):** `#318` fixes packed index-remap decoding, inactive subgeometry indices, multi-staging TLAS (`>15,420` instances), and all-sites candidate rejection, curing HW RT light leaks and lifting warm M4 Max 128 GB A/B from `28.71` to `29.82` native FPS (`p99` `51.5 -> 38.5 ms`, title compute `-2.2 ms`, `100%` instance match `973/973`, `0` GPU errors). `#322` replaces shared offset-0 BLAS scratch with per-job `256 B`-aligned ranges (`64 MiB` batch cap) to unlock M5 overlap. Diagnostic `#330` notes M5 Pro 48 GB HW RT drops `28.0 -> 19.7` FPS with flat `34.1-34.2 ms` counted GPU time even on single-mask HW ray use, isolating `~15 ms` of uncounted BVH builder overhead pending direct measurement.
- **FSR 4.1.2 INT8 Lite + MetalFX Neural Contract (`UzenUPoZiTiV4ik v4.6/v4.7`, `pikandchute v4.8.2/v4.8.3/#1`, `WinMac 42d13ca/#172`):** Apple WWDC26 officially documents redesigned neural MetalFX temporal upscaling using Neural Engine + GPU Neural Accelerators on M5 Pro and M5 Max, while empirically M5 `<20c` GPUs and `>2560x1600` fall back to MetalFX V4. `MTLTensorDataType` adds `int8` (macOS 26.0+), `int4` (26.4+), and `metalFloat8e4m3`/`e5m2`/`e2m1` (27.0+) with 32-element row / 128 B offset alignment. Clean-room FSR 4.1.2 INT8 Lite on Apple10/11 NAX `i8mpp` + Reduced-Grid Beta 3 runs at `1.75 ms` (1080p, `23.9 MiB` scratch) and `2.75 ms` (1440p, tier-1080 downshift `-71.4 MiB`) with `RGB10A2Unorm` FastHistory (`-50%` VRAM), verified throughput-neutral on Mac mini M6 32 GB (`WinMac #172`: `25.0` vs `24.9` rendered FPS, `40.9 ms` GPU, `0` fallbacks). Keep zero AMD weights in Git via external download bridge (`WinMac 42d13ca`) or universal `x86_64+arm64` `MFXSwitch` `dlopen`, and enforce ANR render-target-only outputs (`pikandchute v4.8.3`).
- **Six AGX Metal 4 Laws & Pre-M5 M4 Max SIMD Laws (`pikandchute #1`):** (1) Clamp Inf/NaN in PRE (`-fmetal-math-mode=relaxed`, never `fast`) and `AlignUp(8)` output dims; (2) keep `i8mpp` on M6 (avoid FP8 E4M3 for exact ints `>16`); (3) restrict `28x28` `post_tile` to Apple10 (regresses `+37%` on Apple8 M2 Max: `1.17 -> 1.60 ms`); (4) TG union aliasing (`-63.7%`, `25,888 -> 9,408 B`); (5) `simd_max` atomic collapse (`3.45x`, `-29.4%` at 1440p); (6) cached `MTLResidencySet` + single compute encoder fusion. On real pre-M5 Apple9 M4 Max (`pikandchute #1`), apply selective `simd_fp32_policy` (INT32 epilogues dual-issue with saturated FP pipe; all-FP32 regresses `~2%` on direct CNB) while keeping direct `3x3` on CT64 (Winograd is `11-15%` slower).
- **2-Slot Scaler LRU, Hitch-Aware FG Bailout & Defensive `depthReversed` (`mullion #624`, `WinMac #145/#118/#127`):** Maintain a 2-slot LRU cache for MetalFX scalers/interpolators across dynamic input texture resizes (`mullion #624`), and bail out of MetalFX FG interpolation + `afterMinimumDuration:` holds on severe hitches (`>2x` EMA and `>80 ms`, `WinMac #145`). On macOS 26 and 27.2.1, private `_MFXTemporalScalingEffectBBR` omits `isDepthReversed` despite the public `MTLFXTemporalScaler.h` getter, throwing `NSInvalidArgumentException`; guard defensively and fail-closed to stock MetalFX if smoke checks fail:

```objc
static bool read_depth_reversed_safe(id scaler, bool fallback_flag) {
  if (!scaler) return fallback_flag;
  if ([scaler respondsToSelector:@selector(isDepthReversed)])
    return ((BOOL (*)(id, SEL))objc_msgSend)(scaler, @selector(isDepthReversed));
  if ([scaler respondsToSelector:@selector(depthReversed)])
    return ((BOOL (*)(id, SEL))objc_msgSend)(scaler, @selector(depthReversed));
  return fallback_flag;
}
```

---

## 7. Ground-Truth Verification Oracles (Zero-Guesswork Suite)

1. **Oracle A (Automated 60-Second MV & Jitter Sign Self-Test, 15 min):** Render an asymmetric high-frequency checkerboard with disoccluding foreground translating `(+7, +11)` px/frame (expect MV readback `(-7, -11)`), static alternating-jitter check (expect dejittered MV `== 0`), pan+rotate Halton pass, and a frame-60 teleport (`reset` / `shouldResetHistory`). Sweep all **16 sign pairs** `(+-scaleX, +-scaleY) x (+-jitterX, +-jitterY)` with fresh history against unjittered SSAA reference on Temporal, Denoised, and FI independently. Pass: unique winner beats wrong MV signs by `>= +6 dB` PSNR and wrong jitter signs by `>= +2.5 dB`, with `< 0.02` post-teleport residual.
2. **Oracle B (100k-Ray SW BVH4 vs Metal BLAS Differential Oracle, 15 min):** Trace `100,000` identical deterministic rays (primary + indoor hemisphere GI, including portal, negative-determinant instance, alpha-test foliage, late-loaded cell, skinned mesh) through SW BVH4, mirrored Metal BLAS/TLAS, and a CPU triangle reference. Inject a deliberately omitted cell and flipped winding to verify test sensitivity. Pass: **`< 0.5%` per-ray hit/miss discrepancy** globally and per critical tile, **`max |t_HW - t_SW| < 1e-3`** on unambiguous hits, and `> 99.5%` front-face/material ID parity.
3. **Oracle C (4-Arm Controlled RT + Reconstruction A/B, 30 min):** Freeze scene, simulation frames, RNG seeds, tonemap, streaming, and thermal baseline (**FG OFF** across all arms; 3 warm interleaved runs of 300 frames each):
   - **Arm A:** Full-res SW BVH4 (`q = 1`) + engine denoiser + `MTLFXTemporalScaler` (parity baseline).
   - **Arm B:** Half-res SW BVH4 (`q = 0.5`) + resolve + `MTL4FXTemporalDenoisedScaler`.
   - **Arm C:** Persistent compacted static HW BLAS (`q = 1`) + engine denoiser + `MTLFXTemporalScaler`.
   - **Arm D:** Persistent compacted static HW BLAS (`q = 0.5`) + resolve + `MTL4FXTemporalDenoisedScaler`.
   - *(Include factorial attribution controls `q = 1 + DenoisedScaler` and `q = 0.5 + engine denoiser` to separate ray reduction from neural denoiser savings!)*
   - **Telemetry & Pass Criteria:** Log `trace_ms` (HW/SW), ray-weighted coverage, `blas_build_ms`/`blas_refit_ms`/`tlas_ms`, `resolve_ms`, `denoise_upscale_ms`, native p50/p95/p99, and `IOAccelerator "In use system memory"` + `currentAllocatedSize` delta (within tier RAM cap). Require mean **NVIDIA FLIP `< 0.08`** (HDR-FLIP or matched tonemap) and **Indoor Luminance Ratio in `[0.92, 1.08]`** vs Arm A (proving zero interior blackout!). On `Apple 9+`, ship Arm B first and promote cells to Arm D as each passes Oracle B and lowers critical-path p95 within RAM caps.
4. **Oracle D (Tier A Selective Opaque + `1.0x` vs `1.33x` `DenoisedScaler` + `bvh_box` Spill Audit, 15 min):** Compare selective opaque submesh classification (Tier A, keeping alpha-test foliage non-opaque) vs global `FORCE_OPAQUE` (Tier C), `MTL4FXTemporalDenoisedScaler` at `1.0x` vs `1.33x` (logging full `traversal+guides+denoise+upscale+barriers+history` ms, FLIP `< 0.08`, and `FovVideoVDP`), and verify `0` VGPR spills in `bvh_box` `is16`.
