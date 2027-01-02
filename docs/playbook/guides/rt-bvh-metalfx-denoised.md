# Persistent Console BVH Mirroring, Hardware RT & MetalFX Reconstruction (M1-M6)

> **Blueprint `v1.15` · `Playbook v3.18` · `Schema 2.1` (Updated 2027-01-02):** Metal 3/4 RT descriptors, usage flags, and MSL `intersector` rules are `apple_docs`/`guest_exact` (macOS 15/26/27 SDK headers, Metal-cpp `27.0.1`, Metal Feature Set Tables Oct 23, 2026, MSL Spec Jun 4, 2026, WWDC25/26 Tech Talk 111431, DXR, RDNA2 ISA / GPURT). Console baselines come from `mac_verified` traces (`MacBox #53/#114`, `srt54558 #39/#41/#74/#96/#153/#163/#318/#322/#330` & `76fe144/e02ecac`, `larp-macos #20/#21`, `WinMac #187/#202/#230/#274/#543`, `Hayt #5/#68/#150/#218`, `HybridMac 54dbd607`, `FDS v0.9.1/83f4a88`, `MetalX 8d83d80/#19`, `BareMetalVI #1149/#1152/#1158`, `zzoko 0027`, `vodka ad61e45/d29b40a`, `vodka-macos c854a2e/11095dc/#2`). Adjacent evidence (`mac_verified_adjacent`) names its workload (`dttdrv/mullion #513/v0.5`, `Kapoulkine Apr 2025`, `OptiScaler`, `vkd3d-proton`, `DXMT`). For MetalFX 4 upscaling, `MTLFXTemporalDenoisedScaler`, WWDC26 `MTLTensor`/NAX, FSR 4.1.2 INT8 Lite, and HDR10 reconstruction, see **`upscaling-nax-metalfx.md`**; for Frame Generation & ANE XPC offload, see **`fg-ane-vrr-pacing.md`**.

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
- **Silicon RT Evolution (`apple_docs`, Tech Talk 111431):** `Apple 9` (M3/M4): dedicated HW RT + row-major transforms + address-driven Metal 4 builds + `intersection_function_buffer` (64 B align). `Apple 10` (M5): upgraded RT unit + hardware instance-transform acceleration, **hardware intersection-function indexing (up to `-70%`)**, **AS alignment reduced `16 KiB -> 1 KiB`**, and **`MTLPackedFloat3` (`12 B` vs `16 B` vertex stream, `-25%` raw position bytes)**. `Apple 11` (M6): Compute Forward Progress (enables persistent work-stealing ray-sorting megakernels without deadlock).

### Skipped Ray-Activation & Overlapping Reused Buffer Hazard (WinMac #202)
- **Root Cause (`mac_verified`, `sahib453/WinMac PR #202`, merged 2026-12-15, M1 Max Apple7 macOS 27.2.1 Wine+Direct Metal):** A skipped ray-activation pass leaves stale hit records across a **`132,096 B`** overlapping reused buffer (`20,931` unexpected words = `6,977` 3-word records in `736x416` internal / `1280x720` output; `0` in 10 control samples at `1120x624`).
- **Critical Sync Rule:** A **barrier or fence orders memory visibility only** and **cannot substitute for missing producer writes**.
- **Targeted Fix:** Opt-in **`WINMAC_METAL_INIT_PROBE_RAYS=1`** zeros **only the bound direction range** prior to evaluation (`69/69` paired GPU readbacks clean vs `2/69` stale before; focused unit test confirmed neighboring bytes outside the range are preserved).
- **Caveat:** Single-M1-Max correctness finding (no FPS gain claim; two broader Wine aliasing test failures remain unresolved).

### v3.10 BLAS Refit Decay, `vodka-macos #2` D3DMetal 4b4 Nuance & Positions Pool Peak
- **Repeated `refit()` Traversal Decay (`WinMac #187` / open `PR #274`, Apple Doc Correction):** Repeated BLAS `refit()` degrades traversal quality (workload-dependent; **`~1.8x`** slowdown reported in `#187`). When rebuilding static/periodic BLASes where **traversal dominates**, use **`MTLAccelerationStructureUsagePreferFastIntersection`** (NOT `PreferFastBuild`!), reserving `PreferFastBuild` strictly for dynamic per-frame rebuild cost. Open `PR #274` also stops MetalFX/FSR 4 encoding immediately after `AccessRevoked` or a failed temporal CB to avoid `~9.4 s` stall-aborts.
- **Do NOT Blacklist HW RT on All Apple9 Macs (`vodka-macos #2`, D3DMetal 4.0b4):** The reported 62-96 s D3DMetal 4b4 HW RT crash is **refuted as a universal Apple9 law**: M4 Max ran **`78m / 210m+`** clean on CrossOver 26.3 + GPTK4b4 Metal 4, and M5 Pro CrossArch ran **`3h`** clean on `vodka-macos-expanded`. Always bisect driver/loader combinations instead of applying blanket Apple9 HW RT blacklists.
- **4K RT Positions Pool Peak (`WinMac #230`, open):** Series X 4K `DRAW_SCALE=1.5` + `CROWD/TRAFFIC=1.25` peaks the Metal RT positions pool at **`492.2 MiB` / `512 MiB`** (`13.4M` triangles, `27.1 GiB` device alloc), leaving minimal headroom without `MTLPackedFloat3` (`12 B` vs `16 B`) or a larger pool on `>=64 GB` Macs.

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

## 3. Upscaling, MetalFX 4, TensorOps & Frame Generation

All pure upscaling, denoising, Frame Generation, ML `MTLTensor`/MPP, and HDR10 reconstruction material (formerly Sections 3, 4, 5 and the v3.9 FSR 4.1.2 INT8 Lite subsection) now lives in the dedicated 8th Blueprint: **`upscaling-nax-metalfx.md`** (`/playbook/guides/upscaling-nax-metalfx/`).
- Covers `MTLFXTemporalDenoisedScaler` / `MTL4FXTemporalDenoisedScaler` input contracts (`Apple 9+`), `MTLFXTemporalScaler` MV sign/Y-flip/jitter/exposure, `MTLFXFrameInterpolator` UI & pacing (`WinMac #197/#240`), Apple Developer Forums `840795` explicit Metal 4 residency (`2.9% -> 100.0%`), WWDC26 FP8 E8M0 `MTLTensor` & `cooperative_tensor` chains, FSR 4.1.2 INT8 Lite (`UzenUPoZiTiV4ik` & `mfxswitch/omniscale #1`), `WinMac #364` residency leak vs `TEMPORAL_CLAMP`, `WinMac #269` `ANERegion -19`, and `vodka-macos #16/#26`.

---

## 4. Ray-Budget Engineering, SKU Ladder & Fast-Track Interception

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

### v3.9 HW RT Light Leaks, Multi-Staging TLAS & Per-Job BLAS Scratch (`srt54558 #318/#322/#330`)
- **`srt54558 #318/#322/#330`:** `#318` fixes packed index-remap decoding, inactive subgeometry indices, multi-staging TLAS (`>15,420` instances), and all-sites candidate rejection, curing HW RT light leaks and lifting warm M4 Max 128 GB A/B from `28.71` to `29.82` native FPS (`p99` `51.5 -> 38.5 ms`, title compute `-2.2 ms`, `100%` instance match `973/973`, `0` GPU errors). `#322` replaces shared offset-0 BLAS scratch with per-job `256 B`-aligned ranges (`64 MiB` batch cap) to unlock M5 overlap. Diagnostic `#330` notes M5 Pro 48 GB HW RT drops `28.0 -> 19.7` FPS with flat `34.1-34.2 ms` counted GPU time even on single-mask HW ray use, isolating `~15 ms` of uncounted BVH builder overhead pending direct measurement.
- *(FSR 4.1.2 INT8 Lite, AGX Metal 4 laws, 2-slot scaler LRU, hitch-aware FG bailout, and defensive `read_depth_reversed_safe` moved cleanly to **`upscaling-nax-metalfx.md`**.)*

### v3.12 TLAS Top-Level Refit Cadence & Apple9 Fast Trace
- **Top-Level TLAS Refit Cadence (`WinMac #543 df352c8`, merged, Apple9 M4 Max 64 GB CrossArch):** `WINMAC_METAL_RT_TOP_REFIT=12` refits 5 top-level acceleration structures across 11/12 frames and runs a full rebuild every 12th frame (`1.25 -> 0.2 ms` TLAS cost), lifting ABBA `+3.4%` med / `-1.0 ms` GPU (`32.40 -> 33.49 FPS`, `p99 36.6 -> 36.0 ms`) and 9m22s soak `35.01 -> 36.33 med` (`91.5%` refits, `0` errors; `pat-rt-tlas-top-refit`).
- **Apple9 Fast Trace + Tight Usage (`WinMac #241 77ead6e`, M4 Max 36 GB, 117,615 CBs):** Pairing `RT_FAST_TRACE=1 + VIEW_USAGE=1` cut mean GPU `-1.3 ms` (`35.2 -> 33.9 ms`, max `67.6 -> 39.1 ms`, `0` errors; `pat-apple9-serial-compute-f16-rtfast`).

### v3.13 Unlifted Pixel Shader RT Hangs & Metal 4 Apple9 TLAS Refit Calibration
- **Unlifted Pixel Shader Uninitialized RT Reads (`FDS v0.8.2`/`v0.8.3`, merged):** Unlifted pixel shaders reading uninitialized ray-tracing descriptor/payload data caused late-session GPU hangs under hardware RT; lift or zero-guard every RT-consuming pixel shader path and keep RT buffers resident across area switches (v0.8.2).
- **Metal 4 RT Stage Ordering & Mixed Apple9 TLAS Refit Evidence (`WinMac #241` + `#663`):** Always enforce explicit Metal 4 `.blit -> .accelerationStructure -> .dispatch` barrier ordering and preserve scratch buffer lifetime across TLAS builds/refits (`tbdr-pass-fusion.md`). Avoid blanket Apple9 TLAS refit bans: `#241` logged `24` errors on a `36 GB` Apple9 Mac alongside **`48,442` clean refits (`0` errors)** on a `64 GB` M4 Max, pointing to residency/aliasing interaction (`trap-apple9-mtl4-alias-agx-hangs`) rather than broken Apple9 refit hardware.

### v3.14 Scene RT Reuse (`-76%` TLAS), Pure ARM64 HW Metal RT & `BVH_BUILDER=0` Pitfall (`FDS v0.9.1`, `BareMetalVI #1149/#1152/#1158`)
- **`FDS v0.9.1` Scene RT Structure Reuse (`-76%` M5/M6 TLAS Cost):** Reusing persistent scene RT acceleration structures across frames instead of rebuilding scratch/descriptors every frame cut M5/M6 TLAS GPU build time by **`-76%` (`1.09 -> 0.26 ms/frame`)**.
- **`BareMetalVI #1149/#1152` Verified Pure ARM64 HW Metal RT & 24 GB Leak Fix (`beta 05cf932e`):** Merging hardware Metal Ray Tracing (`--hardware-rays`) with mip-level retention halved texture footprint (`8-9 -> 4 GiB`) and made HW RT **faster than no-RT** on a 24 GB M4 Pro (**`15.8-18.0` med vs `13.8` med with RT off**; M3 Max 48 GB Series X `15.8` med 1080p; M5 Pro 48 GB `24.0` med / `41.6 ms`). Beta `05cf932e` capped RT `held_mb` flat at **`757 MB`** (versus **`2,869 MB`** OOM previously), clearing 24 GB highway-driving black screens and GPU OOM (`residency-heaps-uma.md` Section 4).
- **Critical Disable Pitfall (`BareMetalVI #1158`):** Setting **`BAREMETAL_METAL_RT=0` alone** does NOT turn off ray tracing cleanly; it **silently falls back to slow software BVH** unless **`BAREMETAL_BVH_BUILDER=0`** is also set. Always pair both switches when benchmarking RT-off baselines!

---

## 5. Ground-Truth Verification Oracles (Zero-Guesswork Suite)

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

---

## 7. v3.15 BLAS Scratch Pooling, Apple9 Contention Relief, Non-HW-RT TLAS Crashes & Ray Barriers (`FDS #23/#31`, `BareMetalVI #1190/#1217`, `Hayt #5`, `Mullion #793/#795`, `WinMac #871`)

- **Persistent BLAS Scratch Pool (`FDS #23`, `bdded00`, `mac_verified`):** Pooling BLAS build/refit scratch buffers instead of allocating transient per-build scratch cut BLAS build microbench time **`16.7x`** (**`7.88 -> 0.47 ms`**) and lowered live BLAS GPU frame cost **`37% - 62%`**.
- **Apple9 `RayQuery contentionRelief=Auto` & `PreferFastBuild` (`FDS #23`, `a80a41f` + `a9617a1`, `mac_verified`):**
  - Enabling **`RayQuery contentionRelief=Auto`** (`a80a41f`) on `Apple9` (M3/M4) cut GPU **`p99` by `-8.00 ms` (`41.60 -> 33.60 ms`)**, completely eliminating **`signature: 579` GPU hangs**, **`4.1 s` stalls**, and **`120x` BVH contention cliffs**.
  - Setting **`PreferFastBuild`** (`a9617a1`) on dynamic `Apple9` BLAS builds saved an additional **`~0.30 ms/frame`** with negligible trace regression.
- **Scoped `MTLSharedEvent` Before Inline RT Builds on Untracked Skinned Heaps (`FDS #31`, `c4c94f1`, `mac_verified`):** Dynamic skinned-mesh vertex heaps that bypass full resource-state tracking can race against inline BLAS refit/builds. Inserting a scoped `MTLSharedEvent` barrier right before inline RT builds on untracked dynamic skinned heaps eliminated **`~142,000 - 157,000` false vertex wipes** per run.
- **Quiescent Async-Compute `1 -> 0` Transition Null-Write Fix (`BareMetalVI #1190/#1192`, `mac_verified`):** Disabling async compute after title startup without clearing the pending-work flag left linked empty contexts flushed by the map pass, causing a **`0x10` null pointer write**. Always clear pending async-compute context state cleanly on any `1 -> 0` transition (or keep `TITLE_ASYNC=1`).
- **`Apple7`/`Apple8` (M1/M2) Software-RT TLAS Refit Crash (`BareMetalVI #1217/#1218`, `mac_verified`):** On non-HW-RT GPUs (M1/M2 running software-emulated Metal acceleration structures), **TLAS refit silently drops instances** and issuing a **3rd TLAS refit inside one encoder crashes Metal**. **Mandatory Gate:** Always perform a **full TLAS rebuild** (never refit) whenever `!device.supportsRaytracing` (`Apple7`/`Apple8`).
- **BLAS Refit Does Not Update Compacted-Size Slot (`Hayt #5`, `2ccd6830`, `mac_verified`):** Metal BLAS refit leaves the previous compacted-size query buffer untouched; issuing compaction after refit reads stale sizes and corrupts geometry. Skip compaction after refit (compact strictly after full builds with a fresh size query).
- **Consecutive Indirect Ray-Dispatch UAV Barrier (`Mullion #795`, `mac_verified_adjacent`):** Missing a UAV barrier between consecutive indirect ray-tracing dispatches caused **`222 / 222` `0xdeadbeef` first-submit data losses**. Always emit an explicit memory/UAV barrier between back-to-back indirect ray dispatches sharing output buffers.
- **Pass CPU `NumDescs`, Not Reused Buffer Capacity (`Mullion #793`, `mac_verified_adjacent`):** When populating a reused Metal 4 TLAS instance-descriptor buffer, pass the actual CPU **`NumDescs`** count (not the buffer's oversized byte capacity), clearing all **`3` Metal 4 scene residency errors**.
- **Static TLAS Skip + Coalesce (`WinMac #871`, `mac_verified` GPU ms / FG caveat):** Enabling `RT_SKIP_STATIC_TLAS` + RT coalescing reduced stationary GPU frame time by **`-2.01 ms/f`** (**`+3.9%`**). **Caveat:** `#871` telemetry included a stationary scene and an FG-enabled harness - re-verify native (`FG=0`) traversal ABBA before generalizing the percentage gain.

---

## 8. v3.16 Dead-BLAS Elimination (`METAL_RT=0`), Metal 4 RT Index-Decode Batching & Release-Reported RT Outcomes

- **Disable Dead BLAS Builds When `RAYS=0` (`Hayt #68`, merged `v0.2.0`, `mac_verified`):** When ray tracing is off (`RAYS=0`), continuing to mirror guest BVHs builds **`3,497` unused BLASes (`6.95M` triangles)** every session. Explicitly gating **`METAL_RT=0`** whenever `RAYS=0` delivered immediate native `FG=0` wins across both high-end and 16 GB Macs:
  - **M4 Max (`FG=0`):** GPU frame time **`23.6 -> 22.6 ms`**, max spike **`71.5 -> 39.6 ms`**, and Metal device allocation **`15.7 -> 13.9-14.0 GiB`** (**`-1.8 GiB`** reclaimed).
  - **M5 Air 16 GB (`FG=0`):** Native FPS lifted **`15.32/15.48 -> 16.28/16.43 FPS`** (**`+6.3%`**), with GPU frame time **`56.4 -> 53.0 ms`**.
- **Metal 4 RT Index-Decode Compute Batching (`Silica #3` + `WinMac #878`, `mac_verified` micro-dispatch):** Batching **`2 - 64`** RT geometry index-decode arrays into a single Metal 4 compute dispatch cut decode dispatches **`6,357 -> 530`** (**`-91.7%`**):
  - **M5 Pro:** Per-array GPU time **`1.042 -> 0.309 us`** (**`-70.4%`**) and CPU encode time **`1.417 -> 0.482 us`** (**`-66.0%`**).
  - **M5 Base:** Batch GPU time **`64.64 -> 40.87 us`**.
  - **Epistemic Caveat:** Both `#3` and `#878` verified micro-dispatch GPU/CPU reductions; full open-world native **`FG=0` gameplay FPS delta remains unmeasured** and requires warm ABBA verification.
- **Release-Reported RT Outcomes (`FDS v1.3.3` / `v1.4.2`, release-reported / commit diffs unverified):** Tagged releases report **`-42%` (`-5.4 ms`)** combat RT spike reductions (`v1.3.3`) and **`-6 to -7 ms` CPU** savings when `RT=Off` (`v1.4.2`, mirroring `Hayt #68`'s dead-BVH mechanism). Keep tagged strictly as **release-reported** until isolated commit diffs and controlled post-release `FG=0` ABBA traces verify each mechanism independently.

## 9. v3.17 64-Job Metal 4 RT Decode Batching, 64-Bit Span Offsets & LPT Cost-Sorted Inline BLAS Waves

- **64-Job Disjoint `K_RT_DECODE` Metal 4 Batching + 64-Bit Span Offsets (`Hayt #150`, `5c74cad`, merged, adapting `Silica #3`, `mac_verified`):**
  - Collapses up to **64 compatible disjoint RT index-decode jobs** (16-bit indices, 32-bit indices, and packed format 53 with `<= 2,048` triangles encoded into a **24-byte `RTIndexTile`** stride, plus **64-bit span offsets** for `> 4 GiB` allocations) into **1 `MTL4ComputeCommandEncoder` dispatch** (1 threadgroup per geometry).
  - **Measured M4 Max Offscreen Micro-Benchmark:** **`-81.6%` to `-85.2%` GPU time** and **`-85.3%` to `-91.6%` CPU encode time**.
  - **Measured Live Warm `FG=0` ABBA (M4 Max):** Closes the `v3.16` micro-only gap (`#3`/`#878`) with end-to-end gameplay gains: **`37.45 -> 38.05` med FPS (`+1.6%`)**, `P5` **`34.86 -> 36.17 FPS` (`+3.8%`)**, **`-0.45 ms`/frame**.
- **LPT Cost-Sorted Inline BLAS Waves & Refit Streak Cap (`FDS 287cc18`, `a21d02c`, Apple `refitAccelerationStructure` spec):**
  - **Total RT Cost Law:** `T_RT = T_decode + T_build/refit + T_sync + T_traversal`.
  - **SAH Traversal Debt (`apple_docs`):** Per Apple's `refitAccelerationStructure` specification, refitting preserves existing BVH topology and updates only bounding boxes; long uninterrupted refit chains on deforming geometry accumulate **SAH traversal debt**, inflating `T_traversal`.
  - **Mitigation Pattern (`FDS 287cc18`/`a21d02c`):** Cap consecutive refit streaks (**`16 -> 8`**) paired with staggered per-frame fresh-build budgets and **LPT (Longest Processing Time first) cost-sorted inline BLAS waves** so high-triangle builds launch first and hide behind parallel wave work rather than creating tail spikes.
  - **Epistemic Tag:** FDS release notes report **`-45%` combat RT / `-3.5 ms`** on M5 Pro; keep tagged strictly as **author-reported pending independent `FG=0` ABBA** rather than a guaranteed cross-chip constant.

---

## 10. v3.18 Apple9/10 Fresh BLAS Wave Concurrency Cap, Per-CB Isolation, OOB Clamp & Post-Error Refit Promotion

- **Cap Concurrent Fresh BLAS Builds Per Barrier Batch (`HAYT_M4_RT_SIDE=8`, `Hayt #218` + `HybridMac 54dbd607`, `mac_verified`):**
  - Large bursts of concurrent fresh (non-refit) acceleration-structure builds inside a single `MTL4ComputeCommandEncoder` can wedge Apple's BVH builder on `Apple9`/`Apple10` during heavy streaming/combat bursts.
  - **Fix (`bridge/metal/rt-side.h`):** Track `acc_fresh` in lockstep with every encoder reset (`acc_n = 0`) site and check `rt_side_should_barrier(!is_refit, acc_fresh, limit)` (default **`8`**, clamped `[1, 256]`, `0` disables). Insert an intra-encoder **`MTLStageAccelerationStructure`** barrier before starting a 9th fresh build in one batch, keeping burst submissions bounded while leaving steady-state frames (typically 2-3 new builds) and all refits completely unaffected.
- **Per-CB BLAS Wave Isolation, Cross-Queue Compaction Gate & OOB Center-Clamp `(0,0,0)` (`FDS 83f4a88`, `mac_verified`):**
  - Isolate heavy BLAS build waves per command buffer so burst builds never stack unboundedly inside one CB, gate inline BLAS compaction strictly behind build completion across queues, and **center-clamp OOB / degenerate triangle vertices to `(0, 0, 0)`** before feeding BVH builders (preventing malformed/NaN/giant AABBs from poisoning traversal or triggering BVH builder wedges).
- **Unsubmitted & Post-GPU-Error Refit-to-Full-Build Promotion (`Hayt #218`, `crates/hayt-gpu/src/metal/rt.rs`, `mac_verified`):**
  - Issuing `refitAccelerationStructure` against an acceleration structure whose initial build was never submitted to the GPU queue, or whose build predated a GPU reset/error, corrupts or crashes BVH traversal.
  - **Fix (`refit_ready_state`):** Store `submitted: AtomicBool` and `built_errors: AtomicU64` (initialized `u64::MAX`, stamped with `m.errors()` on full build/copy) on every acceleration-structure `Object`. Allow refit **only when `submitted && built_errors != u64::MAX && built_errors == cur_errors`**; otherwise transparently promote the refit to a full build (**`796` safe promotions, `0` GPU errors** in live testing). *(For `Hayt #218`'s companion submission-wide mid-CB scratch lifetime `sub_retain`/`sub_unres`, see `metal4-sync-compute-tbdr.md` Section 10.1.)*
