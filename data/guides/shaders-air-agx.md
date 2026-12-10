# Wave64->Wave32 Lowering, MSC/AIR Codegen, RT/BVH & AGX Errata (M1-M6)

> **Blueprint `v1.3` · `Playbook v3.4` · `Schema 2.1` (Updated 2026-12-10):** Hardware limits, MSL 4.1 signatures, MSC 3.0/4.0 flags, and AIR/Metal 4 APIs are `apple_docs`/`guest_exact` (Apple Metal Feature Set Tables Oct 23, 2026, MSL Spec v4.1, `metal_irconverter.h`, AMD RDNA2 ISA, `DXMT`, `spirv2air`, `KosmicKrisp` `workarounds.rst`, Apple DTS `901525022`). Console measurements: `mac_verified` traces (`0xjohnny #75/#106/#114`, `MacBox #41/#44/#53`, `srt54558 PR #5/#39/#47/#50/#57/#64/#69/#73/#78`, `76fe144`/`f94e236`, `WinMac PR #1/#2`, `ZverDVD 267589a`, `larp-macos 83a825ad/195ec66e/5e39f95`, `ForjaVI #16`, `BareMetalVI #8`, `BetterXen #901`). Adjacent evidence (`mac_verified_adjacent`) names its workload (`AnyPS5-ARM #247` MVK 1.4.2, `gran-turismo-mac #144`, `playport`, `Mach9 #62/#91/#116`, `ArrowMetal FB24858110`, `enceladus`, `deltafin`, `metal2vulkan`, `xcl #2363/#3525`). Unproven lowerings remain `hypothesis`.

## 1. Stack Split & Wave64 -> Wave32 Lowering (RDNA2 -> Apple SIMD32)

### Critical Pipeline Split: Never Mix Textual MSL & Binary AIR Fixes

| Pipeline Family | Active Stacks | Frontend Path | What Actually Applies |
| :--- | :--- | :--- | :--- |
| **DXIL -> `libmetalirconverter` (MSC) -> AIR `.metallib`** | `MacBox GDK`, `ForjaVI`, `BareMetalVI`, `MetalVI`, `VIvid`, `VIne` | Emits binary AIR `.metallib` in memory (no textual MSL). | **Skip** Section 6 (Cold MSL frontend). Focus on **Wave64->Wave32**, **MSC compat/bounds/MT** (Section 2), **`attributeAtVertex`** (Section 3), **SW BVH64 vs HW RT** (Section 4), **AGX hygiene/errata** (Section 5), and **Archives** (Section 7). |
| **SPIR-V / NIR -> Textual MSL -> `MTLCompilerService`** | `MoltenVK`, `KosmicKrisp`, `AnyPS5-ARM`, `mach9`, partial `Mullion` | Compiles C++14/Metal source via `newLibraryWithSource:`. | Apply **Section 6 (Cold MSL pack)**, **Section 5 (AGX hygiene/errata)**, and optionally **Section 7 (Direct AIR)**. |

*(Console RDNA2 is a hardware ISA, not DXIL; neither `3Shain/dxmt` nor `libmetalirconverter` ingests raw RDNA2 without lifting to DXIL or an intermediate IR first.)*

### Static Wave32-Safety Prover & Split-Wave (`2 x Wave32`) Lowering

Across `Apple 7` (M1) through `Apple 11` (M6), compute pipelines typically execute at **`32` lanes** (always verify via `MTLComputePipelineState.threadExecutionWidth` and `[[threads_per_simdgroup]]`; never hardcode without checking 32).

- **Static Wave32-Safety Prover (Native Wave32 Fast Path, Zero TG Overhead):** Narrow a Wave64 shader to native Wave32 ONLY when **all five** dataflow invariants hold (`hypothesis` oracle in Test 8.1):
  1. Zero wave-size dependencies (`WaveGetLaneCount()`, `lane >= 32`, `tg_size / 64`, or indirect probes like `WaveActiveSum(1)` which distinguishes 32 from 64 without mentioning the constant `64`).
  2. Zero upper-half `EXEC_HI` / 64-bit ballot checks (`s_mov_b64 EXEC`, `v_mbcnt_hi_u32_b32`, `s_bcnt1_i32_b64`, `WaveActiveBallot` bits `32..63`).
  3. Zero cross-half lane exchanges (`ds_bpermute`, `ds_permute`, `v_readlane` with dynamic/`>= 32` lane, `v_readfirstlane` across divergent halves, `ds_swizzle` crossing bit 5).
  4. Zero Wave64-uniform prefixes/reductions escaping to memory, atomics, or LDS.
  5. Zero spilled 64-bit lane-mask control-flow joins across basic blocks.
- **Split-Wave (`2 x Wave32`) Emulation (`VICTORY_HALVES_WHOLE_WAVE=1`, compute):** Pair two consecutive SIMD-groups per logical Wave64 (`half = (tid >> 5) & 1`, `lane = tid & 31`, `wave = tid >> 6`) sharing a small `threadgroup` slot, maintaining `EXEC` as two 32-bit masks and predicating side effects:
  - **`WaveActiveBallot` -> `uint2` (`uint4{lo,hi,0,0}` in HLSL):** One publisher lane per half writes `ballot(EXEC && pred)` (`0` if half empty) -> `threadgroup_barrier(mem_flags::mem_threadgroup)` -> both halves read `{lo, hi}`.
  - **`WavePrefixSum`:** Local `simd_prefix_exclusive_sum` + half-0 total stored to TG -> 1 barrier -> half 1 adds half-0 total.
  - **`WaveReadLaneAt` / cross-half shuffle:** Write 64 values (or half-uniform target) to TG -> 1 barrier -> read `(src_lane & 63)`. Use `lane & 31` ONLY after proving intra-half source!
  - **All physical lanes MUST reach every `threadgroup_barrier` in lockstep**, including lanes masked off by `EXEC`; protect slot reuse with a second barrier or alternating double slots. (Fragment shaders lack compute TG barriers and require separate lowering.)
- **Zero-Loss Compiler, Wave32 & Subgroup Wins (`mac_verified` + `mac_verified_adjacent`):**
  - **CFG `uav_fence_sites`, LICM & DAZ (`srt54558 76fe144`/`#73`/`#69`, `ZverDVD 267589a`):** Emit `mem_threadgroup` (`1|8`) on pure LDS barriers without UAV flush (`119/119` tests); block speculative LICM hoisting of handle/cbuffer/`getDimensions` (`#73`); simplify DAZ `legacy_mul` (`ZverDVD 267589a` & `srt#69`: **`-3.0 ms` GPU on M1 Max**).
  - **Lift `64`-VGPR `paired_exact()` Cap (`#47` / `f94e236`) & Direct MSL Fixes (`srt#50/#57`):** Lifting `64` VGPR cap fixes indoor comb-stripes; `srt#50` (`10676ac`) caps direct MSL size fixing M5 32 GB prestream crashes; `srt#57` fixes multi-exit inner-loop outer-break.
  - **`link_mesh_read` Full Pruning (`larp-macos 195ec66e`):** Link-time pruning of idle clip distances and unread pixel-shader columns eliminated **all remaining `>32 KiB` mesh+pixel refusals** (clearing black street/lot ground).
  - **MoltenVK `REQUIRE_FULL_SUBGROUPS` (`AnyPS5-ARM #247`, MERGED, M5 Pro MVK 1.4.2):** Enabling `REQUIRE_FULL_SUBGROUPS | ALLOW_VARYING_SUBGROUP_SIZE` without demanding `requiredSubgroupSize=32` (MoltenVK reports `requiredSubgroupSizeStages=0`) sets Metal `threadGroupSizeIsMultipleOfThreadExecutionWidth = YES` on Apple's **fixed SIMD32 hardware** (Apple GPUs have NO native Wave64!), avoiding 2-guest-lanes-per-invocation register spill (`96%` L1 stack residency, `250 GB/s` read, `17%` occupancy) and speeding the upscaler **`2.6x` (`12.0-12.7 -> 4.66-4.71 ms`, `183k -> 94k` words)**.
- **`VICTORY_HALVES_GROUP_SKIP=1` (`mac_verified`, `ForjaVI #16`, `e5fca06d`, M1 Max 32 GB `Apple 7`):** Flattening RDNA2 `s_cbranch_execz` skip regions under `VICTORY_HALVES_WHOLE_WAVE=1` (to prevent divergent barrier deadlocks) emitted ~3,100 selects and executed skipped bodies even when `EXEC == 0` everywhere. Preserving `execz` regions as threadgroup-uniform lockstep branches (`GroupCond::AnyTrueUnmasked(EXEC)`) cost 2 barriers + 16 B TG memory per skip, **cutting M1 Max T0 frame time `69.1 -> 64.6 ms` (`-4.5 ms`, `14.33 -> 15.26 FPS`; profiled compute chain `9.52 -> 4.13 ms`, `3.8-3.9x` per-group on two heavy shaders)**, bit-for-bit verified. (`VICTORY_HALVES_FAST_FIRST=1` gave `0 ms` on M1 Max.)
- **Verified AGX Subgroup Traps (`apple_docs` + `mac_verified_adjacent`):**
  - **`simd_shuffle` OOB lane UB:** MSL §6.10.2 requires valid lane `0..31` and an active source lane (`metal2vulkan` observed `lane & !3` UB on M3 Max).
  - **`KK_WORKAROUND_3` (`FB20113490`):** Divergent `simd_ballot`/`quad_any`/`quad_all` returns wrong masks on macOS `15.4-26.x` (fixed macOS `27 Beta 26A5353q`) -> replace with `simd_or(1u << simd_lane_id)` or hoist out of branches.
  - **`KK_WORKAROUND_9` (macOS `26.4.1`):** Compiler reorders a sole loop `break` around `simd_is_first()`/`simd_ballot(true)` -> guard `break` with a runtime-true predicate.
  - **No LDS/device spin-barriers on `Apple 7-10` (`xcl #2363`):** Apple GPUs lack Compute Forward Progress until **`Apple 11` (M6)**; spinning waves starve producer waves!

---

## 2. `libmetalirconverter` (MSC): Compat Flags, Selective Bounds, Thread-Safety & Mesh Regalloc

### Exact MSC 3.0 / 4.0 `IRCompatibilityFlags` & The Bit `0x100` Rule

From `metal_irconverter.h` (MSC 3.0) + Apple MSC 4.0 docs (`apple_docs`), `IRCompilerSetCompatibilityFlags(IRCompiler*, uint64_t)` defines:
- `0x01`: `BoundsCheck` (software OOB checks against descriptor word 2)
- `0x02`: `VertexPositionInfToNan`
- `0x04`: `TextureMinLODClamp`
- `0x08`: `SamplerLODBias` (HW-native starting `Apple 10` M5)
- `0x10`: `PositionInvariance`
- `0x20`: `SampleNanToZero`
- `0x40`: `TexWriteRoundingRTZ`
- `0x80`: `Suppress2DComputeDerivativeErrors`
- **`0x100` (`1 << 8`): `IRCompatibilityFlagForceTextureArray`** (`--forceTextureArray`; retains pre-3.0 array texture ABI for 1D/2D/cube views).
- **MSC 4.0 addition:** `IRCompatibilityFlagDisableNanInfOptimization` (`--disableNanInfOptimization`, since MSC 4.0 enables NaN/Inf optimizations by default). *(Note: `IRCompilerSetValidationFlags` does not exist in MSC 3.0's header; always pin header+dylib hash.)*

**Why Bit `0x100` (`ForceTextureArray`) Causes Black 3D Worlds Across `Apple 7-11` (`mac_verified`):**
- Compiling shaders with `0x100` emits AIR expecting array-texture ABI while bridges binding native non-array 2D/cube Metal views return zeroed/black samples.
- Clearing `0x100` restored 3D rendering on **`Apple 9` (M3 AND M4)** (`srt#78` switching `FAST_IR=nobounds` -> `--fast-ir nan` `0x6BF` without `0x100` fixed `760k` dropped indirects on M3 Pro; `MacBox PR #16` M4 Pro; `WinMac PR #1` `bad2a2f`) AND on **`Apple 7` (M1)** (`0xjohnny #75` M1 Ultra clearing `0x100` `0x79e -> 0x696`, `srt54558 PR #5` M1 Max). Note exact family map: `Apple 7=M1`, `Apple 8=M2`, **`Apple 9=M3/M4`**, **`Apple 10=M5`**, **`Apple 11=M6`** (FP32 denormals + vertex INF/NaN start on `Apple 11`/M6, not M5).
- **Rule:** Omit `0x100` across **ALL** families (`Apple 7-11`) for non-array views, and key the on-disk IR cache by exact compat mask. On textual MSL (`newLibraryWithSource:`, NOT `libmetalirconverter.dylib`), use `MTLMathModeSafe` on `ambient_mean` to fix `KK_WORKAROUND_14` NaN folding (`WinMac PR #1`).

### `FAST_IR=1` + Per-Shader BLAKE3 Bounds Allowlist (`mac_verified`, `0xjohnny #106`)

- Global `FAST_IR=1` strips `IRCompatibilityFlagBoundsCheck` (`0x01`) for speed, **but** console irradiance-cache compute shaders rely on D3D12's OOB zero-read guarantee when indexing a "no-probe" sentinel past the irradiance buffer. Without bounds checks, garbage/NaN/Inf reads temporally accumulate into a solid green night-scene flood (`#67`).
- **Verified Selective Pattern (`0xjohnny #106`, M4 Pro 48 GB macOS 27.2):** Hash each guest shader container with **BLAKE3** (first 16 hex chars in `MACBOX_METAL_BOUNDS_SHADERS`) and re-enable `IRCompatibilityFlagBoundsCheck` strictly for affected irradiance shaders (`0/3` green runs selective, `0/4` all-bounds, vs `8/11` green default; global bounds cost `60.2` vs `55.3 ms` CB while selective stayed within `+-0.8 ms`).
- **Two Crucial Caveats:** (1) Key caches by `(BLAKE3(dxil), compat_flags_mask, min_gpu_family, msc_version)` so toggled shaders never serve stale unchecked IR; (2) **D3D12 root SRV/UAV descriptors carry no view size**, so `BoundsCheck` protects descriptor-table views with sizes, NOT unbounded root VA pointers!

### `IRCompiler` Thread-Safety Reality & `MacBox #41` Mesh Regalloc Crash

- **CRITICAL THREAD-SAFETY CORRECTION (`mac_verified_adjacent`, Apple Dev Forums Jul-Aug 2026 + `xcl #3525`):** Although Apple's MSC manual recommends 1 `IRCompiler` per thread (non-reentrant), independent reproductions across **MSC v1, v2, and v3** (incl. DXC integration, confirmed by Apple DTS `901525022`) proved concurrent in-process `IRCompilerAllocCompileAndLink` calls trigger **deterministic heap corruption / double-free (`VERIFIER STOP 00000007`)** even with 1 `IRCompiler` per thread and unshared inputs; `xcl #3525` also saw infinite hangs on DXIL `UMul` patterns.
  - **Production Mandate:** NEVER call `IRCompilerAllocCompileAndLink` concurrently in-process. Either guard with a **process-wide mutex / single-flight compile dedup (`1` `IRCompiler`/thread)** (fast once disk IR cache is warm) OR execute DXIL -> AIR in a **multi-process worker pool** (true N-core cold scaling + crash/hang timeout recovery), paired with an **`SCEV` unroll cap `<= 8`** and `MTL4Compiler`/`MTL4Archive`.
- **`MacBox #41` (`6d6fafb`, M4 Pro/Max `Apple 9`, macOS 27.2.1):** Monolithically linking mesh + fragment stages above a `24,576 B` threshold triggered `llvm::RegAllocBase::allocatePhysRegs` `XPC_ERROR_CONNECTION_INTERRUPTED` crashes in `MTLCompilerService` on 128-thread mesh+fragment PSOs. Raising native Metal's threshold to **`MACBOX_LINK_MESH_OVER=32768`** (keeping 24 KiB on D3DMetal) let 24-32 KiB pairs compile cleanly (`2 -> 0` refusals). Respect Metal's `16,384 B` max mesh payload (`16,352 B` safe under `[[threadgroups_per_grid]]` + Xcode debugger).

### Empirical M4 Max Negative-Result Shield (`mac_verified`: `larp-macos 5e39f95`) & NTC Verdict
In a flat M4 Max compute profile (`51 ms` across `570-770` pipelines `<1 ms`, `68.3/69 ms` serialized by `~500` barriers), **five plausible PC/DXIL micro-tweaks failed empirically under D3DMetal 4.0b3**:
1. **Lowering SM 6.2 `f16` (PR `#3656`):** Regressed `14.5 -> 13.4-14.1 FPS`.
2. **Stripping Wave32 barriers:** `0%` gain (`threadgroup_barrier` costs `~2 cycles` on AGX).
3. **DXIL wide-load coalescing/folding:** `0%` gain.
4. **Global `D3DM_BOUNDS_CHECK=0`:** Caused 2 hangs + process kill.
5. **1:1 DXIL -> HLSL rewrite:** Slowed **`+73%` (`3.7 -> 6.4 ms`)**, losing `rNl/rNh` packing, `u0..u255` promotion, and intrinsics.
- **NTC on M5/M6 NAX & DXC `-O0` (`dead-inline-ntc-uma-scatter` & `BetterXen #901`):** Per-pixel inline NTC decode in translated shaders is a **dead end** even on M5/M6 NAX (`32x32` tiles break, `32 KiB` TG SRAM saturates). Similarly, **`BetterXen #901` (Mullion v0.5)** proved compiling large (`>=32 KB`) compute shaders with `DXC -O0` avoids `>22 s` Rosetta DXC stalls **but bloats DXIL 3x (`~550 KB -> ~1.5 MB`)**, exploding Metal PSO compile `1.6-2.0 s -> 13.1 s` and still tripping the `30 s` watchdog; use background `-O3` prewarming `45-163 s` ahead of first dispatch (`#904`).

---

## 3. Cracking DXIL `attributeAtVertex` Refusal (`larp-macos 83a825ad`)

- **Problem (`mac_verified`, M4 Max macOS 27.2.1, D3DMetal 4.0b3 + `apple_docs`):** Apple's official MSC Reference supports SM 6.1 `SV_Barycentrics` for linear interpolation only and **explicitly lists `GetAttributeAtVertex` (`dx.op.attributeAtVertex`, opcode 137) as unsupported**, refusing **164 pixel shaders / 330 pipelines (including cascaded shadows)** with `Failed to compile fragment function`. Likewise, `SPIRV-Cross` (`spirv_msl.cpp`), `MoltenVK` (`#1664`), `KosmicKrisp`, and `DXMT` do **not** ship a verified general lowering for `PerVertexKHR`/`attributeAtVertex`.
- **Silicon Hardware Split (`apple_docs`, Feature Set Tables Oct 23, 2026 & MSL 4.1 §2.19):**
  - `[[barycentric_coord]]` and fragment `[[primitive_id]]` are supported across **all `Apple 7-11` Macs** (macOS since Metal 2.2).
  - Pre-raster per-vertex values (**`#include <metal_vertex_value>`, `vertex_value<T>.get(vertex_index::first/second/third)`**) require **STRICTLY `Apple 10+` (M5/M6)** with Metal 4 (macOS 26/27). `Apple 7-9` (M1-M4) have no hardware per-vertex pull unit.

| Target Silicon / Pipeline | Concrete Lowering Path | Exact Caveats & Parity Requirements |
| :--- | :--- | :--- |
| **`Apple 10/11` (M5/M6, MSL 4+)** | Route affected shaders through MSL 4 / AIR side-path emitting **`vertex_value<T>`** (matching producer output type `T`). | Zero extra memory traffic; test integer/float types, dynamic `0..2` indices, and mesh linkage. |
| **`Apple 7-9` (M1-M4): Universal Pre-MSC DXIL Rewrite (`SV_PrimitiveID` Pull)** | Rewrite `dx.op.attributeAtVertex(attr, vIdx)` in a targeted DXIL pre-pass before MSC: use `SV_PrimitiveID` + injected index/vertex SRVs + base-vertex/instance draw constants to pull vertex `0/1/2` directly for raw-VB passthroughs, OR emit post-VS/mesh corner outputs into a per-frame scratch buffer indexed by `(draw, instance, primID, vIdx)`. | Preserves 16/32-bit indices, strips/restart, base vertex, and instance offsets; strip `nointerpolation` per-vertex flag so MSC compiles all 164 PS cleanly. |
| **`Apple 7-9`: Mesh-to-Fragment `[[flat]]` Triplet Packing** | When upstream is already a Mesh Shader (holding all 3 vertices in TG SRAM), emit all 3 vertex values as `[[flat]]` per-primitive attributes (or replicate triplets across vertices). | **Hard ceiling:** Tripling attributes hits Metal's **`32,768 B` mesh output cap** (`larp-macos` already has ~50 mesh PSOs > 32 KiB). **Never** subtract `P1-P0`/`P2-P0` for integers, Inf, or NaN (lossy bit reconstruction!). |

---

## 4. Ray Tracing Reality: Software BVH64 vs Apple HW RT (`0xjohnny #114`, `MacBox #53`, `PR #39`)

### Root-View Clamping & Software `image_bvh64_intersect_ray` (`mac_verified`)

- **Why Clamping Created Fake 30 FPS Interiors (`0xjohnny #114`, M4 Max 48 GB macOS 27.2.1):** `translate_root_view` clamped address-bound root SRV/UAV views to `CHUNK = 16 MiB / MAX_BUF = 32 MiB` (`MACBOX_ROOT_VIEW_MB` sets `CHUNK` and `MAX_BUF = 2 * CHUNK`). Multi-100 MiB console software BVH arenas were truncated -> child pointers past 32 MiB read zero -> rays missed immediately (sky-lit or pitch-black interiors at a deceptive 30 FPS).
- **Real Lighting Cost & True Fix:** Widening `MACBOX_ROOT_VIEW_MB=64/256` (max `128/512 MiB`) matched D3D12/console lighting 100%, exposing **`3-6 FPS` presented (`167-333 ms` present-to-present; `50-130 ms` GPU)** as full software `image_bvh64_intersect_ray` ran. **Architectural Fix:** Do not guess fixed `64/256 MiB` clamps; resolve real backing extent `(GPUVA -> backing + offset + real_extent + generation)` at bind time (cross-segment arenas require unified backing or a GPU page table, `mach-vm-uma.md`).
- **Software BVH64 Optimizations on AGX:**
  1. **Guarded `ty < 6` Branch (`mac_verified`, `MacBox #53`, `bvh.rs L223-256`, M4 Max):** Naive lowering fetched `node_dwords` and evaluated BOTH `bvh_box` and `bvh_triangle` unconditionally before `select()`. Guarding `node_dwords` behind `ty < 6` and branching `is_box` vs `is_tri` cut **`-16 to -18 ms` GPU (`+40%` indoor RT FPS: `16.2-17.4 -> 22.9-24.1 FPS`)**.
  2. **Zero-`alloca` Hybrid Short Stack (`hypothesis`, Test 8.4):** Replace dynamic `thread uint stack[N]` arrays with a 4-entry scalar register ladder (`select`-muxed) + 4-8 entry lane-interleaved `threadgroup` ring (`2-4 KiB` for 128 threads) + exact restart-trail / parent-pointer fallback -> zero private stack spill traffic.
  3. **Wide `uint4`/`float4` Node Fetches & Careful Math (`hypothesis`):** Decode 16-byte aligned BVH4 node blocks with vector loads; keep FP32 slab traversal as parity reference before testing conservative FP16 box quantization (fast-math/FMA/rounding changes ties, `+-0`, and grazing hits!).
  4. **Ray Compaction / Quality Tiering (`hypothesis`):** Ballot/prefix ray compaction helps ONLY when compaction overhead amortizes over deep multi-bounce divergence; always benchmark optimization parity at equal ray counts before comparing half-res/checkerboard quality modes.

### Why `MACBOX_METAL_HW_RT=1` Lost & Prerequisites to Beat SW BVH (`mac_verified` + `apple_docs`)

- **Empirical Regression (`srt54558 PR #39`, `MetalWatch #14`, `0xjohnny #114`):** `MACBOX_METAL_HW_RT=1` ran **`~3.4x` slower** on M3 Max compute, stayed neutral-to-slower on M4 Pro 16c macOS 27.2.1 (missing static BVH4 chunks), and collapsed **`9 -> ~1 FPS`** when combined with `ROOT_VIEW_MB=64` (`HW_RT=1 HW_RT_SHADERS=1 HW_RT_ALL=1`).
- **Root Cause:** RDNA2 `image_bvh64_intersect_ray` is a single-node intersection instruction over custom guest BVH4 memory; Metal has **no public API** to import raw RDNA2 BVH blobs into an `MTLAccelerationStructure`. Wrapping low-level node steps or rebuilding uncached BLASes destroys HW RT throughput, and Apple exposes **no public MSL Shader Execution Reordering (SER)** API for divergent multi-bounce rays.
- **Hardware Capabilities (`apple_docs`, Feature Set Tables Oct 23, 2026):** HW RT started on `Apple 9` (M3 1st-gen, M4 2nd-gen) and reached 3rd-gen on `Apple 10` (M5, up to `+45%` RT uplift) and `Apple 11` (M6). **Feature Set Tables fn. 6 excludes ray tracing in render pipelines combined with mesh shading across ALL `Apple 7-11` GPUs** -> run RT strictly in compute!
- **Policy:** Keep **`MACBOX_METAL_HW_RT=0` (opt-in everywhere)** until ALL four prerequisites pass an equivalent-lighting A/B win over `MacBox #53` guarded SW BVH4:
  1. Intercept at the **high-level BLAS/TLAS build + full ray-loop boundary** (preserving 100% static world BVH4 chunk coverage across frames).
  2. Cache + compact immutable static BLASes persistently; refit only animated BLASes + TLAS inside a unified `MTL4ComputeCommandEncoder` (zero encoder split before dispatch).
  3. Specialize `metal::raytracing::intersector<triangle_data, instancing>` with exact MSL methods **`intersector.assume_geometry_type(geometry_type::triangle)`** and **`accept_any_intersection(true)`** on opaque binary shadow/AO rays (omitting `intersection_function_table`).
  4. Verify sustained multi-minute frame stability (no `9 -> 1 FPS` drift).

---

## 5. Private Scratch Defense (`BareMetalVI #8`), AGX Hygiene & 2026 Errata

### 4-Tier Shader Defense Against Private `alloca` / Scratch Bombs (`mac_verified`)

`BareMetalVI #8` proved that a `~16 KiB/thread` dynamically-indexed `thread` array grows driver-private `IOAccelerator` memory by **`+950 MiB` (M2) to `+2.4 / +4.8 / +7.4 GB` (M2 Pro) per live `MTLCommandQueue`** while `currentAllocatedSize == 0` (distinct from a 256 B `stack[64]`, though any dynamic `alloca` risks spilling to DRAM; keep strictly 1 live queue per `mach-vm-uma.md`):
1. **Constant-Index Unroll + SROA:** Unroll small constant-bound loops indexing local arrays so LLVM SROA promotes every element to SSA registers.
2. **Select-Tree / Predicated Scalar Writes (`<= 16-32` scalars):** Lower dynamic VGPR indexing (`v_movrels`/`v_movreld`) to balanced `select` trees and predicated scalar updates (`r[i] = (idx == i) ? val : r[i]`); zero `thread` `alloca`.
3. **Occupancy-Gated `threadgroup` Promotion (`32-128 B/thread`):** Lane-interleaved TG array whenever `bytes * tg_size <= 16 KiB` (preserving `>= 2` concurrent TGs on AGX's `32 KiB` TG SRAM).
4. **Explicit App-Managed `device` Scratch Ring (`> 128 B/thread`):** Size strictly to active dispatched threads (transparent to memory budgets, zero per-queue multiplier).

### Audited AGX Uarch & Silicon Delta Table (`Apple 7-11`, `macOS 15/26/27`)

| Constraint / Feature | Verified Reality (`apple_docs` / `mac_verified_adjacent`) | Required Codegen Rule |
| :--- | :--- | :--- |
| **Register File & Spill Cliffs** | G13 (`Apple 7` M1, Asahi): `256 x 16b` regs (`<= 104` holds 1,024 threads). `enceladus` (M4 Pro `Apple 9`): GEMM fell `5.4 -> 0.36 TFLOPS` when scaling `float8x8` fragments `16 -> 32`; power-of-two TG strides `16/32/64` cost `3.0x-5.35x`. | Shorten live ranges, use `half` where precision permits; sweep live matrix fragments (`8..32`) and TG row padding (`0..32 B`) per target SKU rather than hardcoding universal caps. |
| **ALU Ratios (`deltafin`)** | `DIV32`/`MOD32` microbenches ran ~50x slower than FP32 FMA; 1-thread helper kernel ran ~93x slower on M1 Max. | Let compiler optimize constant divisors; strength-reduce hot variable integer divides; batch tiny GPU helpers when dispatch overhead dominates. |
| **64-Bit Atomics (`FB24858110` CONTRADICTION)** | **Feature Set Tables fn. 7** claims `Apple 8` (macOS) = `ulong min/max` and *"full set starting Apple 9"*. **HOWEVER, MSL 4.1 §6.16.4.6 & shipped `<metal_atomic>` headers (`ArrowMetal FB24858110`, Slang `E45115`) ONLY compile `void atomic_min/max_explicit(device atomic_ulong*, ulong, memory_order_relaxed)`**, rejecting `atomic_fetch_add`/`CAS`/`atomic_long`! | Use native 64-bit `ulong min/max` on `Apple 8+` macOS; NEVER assume 64-bit CAS/add compiles until probed on local SDK. Two independent 32-bit atomics do NOT implement CAS64; software lock tables (`kk_nir_lower_atomic64`, `mach9 #91`) need `>= 4 MiB` (`2^20` words) to avoid fragment deadlocks and must respect pre-Apple 11 forward-progress limits. |
| **`bfloat` (`Apple 6+`)** | Scalar/vector `bfloat` supported since `Apple 6`, **but MSL 4.1 §6.10.2 excludes `bfloat` from generic `simd_shuffle` `T` and omits `simd_sum(bfloat)`**. | Bitcast `bfloat` <-> `ushort` for `simd_shuffle`; upcast to `float` for reductions (summing raw `ushort` bits corrupts values!). |
| **`mathMode` & `Apple 11` FP32 (`macOS 15+`)** | `MTLCompileOptions.mathMode` (`fast`, `relaxed` default, `safe`). **`KK_WORKAROUND_14` (macOS 26.5 / 27.0b1):** `relaxed` mis-folds `NaN * 0.0 -> 0.0` and `0.0 < abs(NaN) -> true`! | Use `mathMode = safe` (`#pragma METAL fp math_mode(safe)`) whenever strict NaN/Inf/signed-zero parity is required. |
| **`Apple 10` (M5) & `Apple 11` (M6) Milestones** | **`Apple 10`:** `vertex_value<T>`, Universal Texture Compression (compute writes stay compressed!), depth bounds test, ICB raster/DS state, cube atomics, HW sampler LOD bias & min/max reduction, `8x MSAA`, `32K` 2D, 3rd-gen RT, Neural Accelerators (`tensor_ops`). **`Apple 11`:** **Compute Forward Progress**, **FP32 denormals**, **vertex attribute interpolation preserves INF/NaN**, RGB pixel formats. | Gate `positionInfToNan` (vertex `+-Inf` clip guard), FTZ workarounds, and spin-lock bans to `Apple 7-10`; unlock `vertex_value<T>` and `ShaderWrite` compression on `Apple 10+`. |
| **`simdgroup_async_copy` Removed** | Blocked in JIT (`mlx-lm #944`) AND **deleted in Xcode 27 Toolchain `27A`** (renamed to `__metal_async_wg_copy`, incompatible with macOS 26.6). | **Never emit inline-asm `simdgroup_async_copy`.** Use direct device loads or standard `threadgroup` staging. |

### Verified 2026 KosmicKrisp / AGX Backend Errata (`workarounds.rst` + `mach9 #116`)

*(Backend errata live in `MTLCompilerService` AGX lowering and STILL apply even when emitting direct AIR!)*
- **`WA2` (`FB21065475`, `while(true)` infinite compiler loop):** Fixed macOS `27 Beta 26A5353q`, **THEN RE-ENABLED FOR M5 (`Apple 10`) on macOS `27 Beta 26A5388g`** -> rewrite infinite loops as bounded `for (uint64_t i = 0; i < UINT64_MAX; ++i)`.
- **`WA3` (`FB20113490`, divergent ballot):** macOS `15.4-26.x`, fixed macOS `27 Beta 26A5353q` -> `simd_or(1u << simd_lane_id)`.
- **`WA6` vs `WA15` (`coherent`/`volatile`):** Emit `coherent` on macOS 26 (`WA6`, fixed `26A5353q`), **`volatile`-only on macOS 27** (`WA15`: `volatile coherent` miscompiles on `26A5353q`; never drop coherency globally).
- **`WA11` (`FB22683138`, multi-`MTL4Compiler` heap corruption):** macOS `26.5`, fixed macOS `27 beta 5` -> share **1 `MTL4Compiler` per `MTLDevice`**.
- **`WA13` (`FB23291220`, unfixed macOS 27):** Metal 4 16-bit index buffer OOB robustness broken.
- **`WA14` (macOS `26.5/27.0b1`):** `mathMode = relaxed` NaN-folding bug (see table above).
- **`WA16` (M5 macOS 27):** OOB texture LOD clamps instead of returning `(0,0,0,1)`.
- **`WA18` (`mach9 #116`, M3-M5 post-barrier stale reads):** Mesa marked fixed in macOS 27, **BUT `mach9 #116` proved it STILL reproduces on macOS 27.2.1 M5 Max** (`0/20` failures with `WA18` vs `4/20` without; 34 corrupt batches / 4.91M draws) -> **KEEP `WA18` ENABLED ON MACOS 27!**
- **`WA19` (`FB25516856`, M1/M2 indirect compute TG spill -> 0):** Unfixed on macOS `26` AND `27` -> bind dummy 16 B `[[threadgroup(0)]]` + never-executed access.

---

## 6. Cold MSL Frontend Pack (SPIR-V / NIR -> MSL Stacks Only)

In `playport` cold-compile traces, Clang C++ template instantiation of `<metal_stdlib>` dominated `newLibraryWithSource:` time (`72-79%`):
1. **Default to `MTLLanguageVersion4_0` on macOS 26/27 (`mac_verified_adjacent`, `playport 0159` iOS 27 A19 Pro):** Halved cleared-cache whole-pipeline build time vs `4.1` (avoiding bloated `metal_tensor` / `MPPTensorOpsMatMul2dImpl.h` headers; `ollama #15862` also hit macOS 26.3.1 MPP header breakages). Opt into `4.1` per-shader ONLY for genuine 4.1 features (e.g., `threadgroup atomic_float`); on macOS 15, target the minimum required Metal 3.x version.
2. **Prefer Minimal Official `<metal_*>` Sub-Headers Over Raw `__metal_*` Builtins:** Including only `<metal_math>`, `<metal_texture>`, `<metal_simdgroup>`, `<metal_atomic>` avoids `<metal_tensor>` parse tax safely. **Downgrade undocumented `__metal_texture_2d_t` / `__metal_sample_texture_2d_t` builtins to experimental/fallback-gated**: Apple deletes/renames internal Clang builtins across point updates (as Xcode 27 `27A` deleted `simdgroup_async_copy_*`).
3. **Dominance-Verified Zero-Init Omission & Split-Threshold Unrolling:** Omit `T tN = T(0);` ONLY when static dominance proves every use (including `phi` edges) is overwritten (`playport`: `748 -> 474 ms` on an 822 KB shader). Unroll small constant-bound loops indexing local arrays (for SROA `alloca` elimination, Section 5) and short branchless FMA chains (`appleHw.md`: `4.0 -> 9.07 TFLOPS`), while stripping unroll hints on divergent or huge loops (`NIR_cost * trip > 4096`, `playport 0139`) to avoid register spills and parser bloat.
4. **Overflow-Safe Vectorized `packed_float4` OOB Bounds Check (`mac_verified_adjacent`, `Mach9 #62` / `45f552a`, M5 Max macOS 27.2):** Cut wide-load robustness overhead `0.44 -> 0.10 ms` (`0.90 -> 0.56 ms` total). Never write `off + 16u <= length` (wraps at `0xFFFFFFF0u`!):
```metal
   float4 res = float4(0.0f);
   if (length >= 16u && off <= length - 16u) {
       // packed_float4 needs 4-byte align; casting to device float4* (16-byte) is UB on AGX!
       res = float4(*(const device packed_float4*)((const device uchar*)base + off));
   } else if (off < length) {
       // Partial-tail fallback preserves per-component in-bounds reads when guest contract requires it
       const device uint* p = (const device uint*)((const device uchar*)base + off);
       if (length >= 4u  && off <= length - 4u)  res.x = as_type<float>(p[0]);
       if (length >= 8u  && off <= length - 8u)  res.y = as_type<float>(p[1]);
       if (length >= 12u && off <= length - 12u) res.z = as_type<float>(p[2]);
   }
```
   *(Ensure `index * stride + base_offset` did not already overflow 32-bit unsigned arithmetic prior to the check.)*
5. **Lock Hygiene:** Never compile inside a shared `VkPipelineCache` mutex (`MoltenVK #2863`); deduplicate per-key compiles with a per-key `Flight` lock (`larpcity #687`). Keep `playport 0186` 30 ms D3D11 draw-skip strictly outside visual-parity benchmarks.

---

## 7. Direct In-Process AIR, `MTLB` Container & Archive Tooling

### When Direct AIR Wins (and What It Does Not Solve)
- **Right default by stack:** Keep **`libmetalirconverter` (MSC)** for DXIL stacks (SM 6.0-6.8, root signatures, 3-word descriptors) unless bypassing MSC refusals (`attributeAtVertex` on `Apple 7-9`) or EULA constraints. Use **direct in-process AIR** (`spirv2air` backend or pinned LLVM-C `playport 0190`) for SPIR-V / NIR / RDNA2-lifted IR stacks to eliminate Clang `<metal_stdlib>` parsing (`newLibraryWithData:` loads in `0.01-0.2 ms` with **no code signature/entitlement** needed under Hardened Runtime).
- **What Direct AIR does NOT skip:** Cold `MTLCompilerService` AGX lowering (only warm `MTLBinaryArchive` / `MTL4Archive` skips AGX codegen across runs) and AGX backend errata (`WA2/3/18/19`, `MacBox #41`).

### Typed vs Opaque Pointers & Verified `MTLB` Version Matrix (`apple_docs` + `DXMT` / `spirv2air` / `playport 0190`)

| Target Host OS | Verified `AIR` Version | `MTLB` Container Version | Pointer Model & Bitcode Reality |
| :--- | :---: | :---: | :--- |
| **macOS 14** | `2.6` | `2.7` | Typed pointers (`TYPE_CODE_POINTER = 8`, `DXMT`/`spirv2air`). |
| **macOS 15** | `2.7` | **`2.8`** | Typed pointers auto-upgraded by `MTLCompilerService`; verify opaque acceptance per build. |
| **macOS 26** | `2.8` | **`2.9`** | **Opaque pointers (`ptr addrspace(1)`) native (`playport 0190`: AIR 2.8, Metal 4.0, pinned LLVM-C)**; typed `2.6/2.7` still auto-upgraded. |
| **macOS 27** | `2.8` (portable) / `2.9` | `2.9` (for `2.8`) | Emit minimum required AIR (`2.7` on macOS 15, `2.8` on macOS 26/27): older OS rejects newer AIR! |

- **88-Byte (`0x58`) Little-Endian `MTLB` Contract (`DXMT` & `spirv2air`):** Magic `"MTLB"` (`0x00`), platform `0x8001` macOS (`0x04`), file version `u16, u16` (`0x06/0x08`), executable `0x00` / OS `0x81` (`0x0A/0x0B`), target OS major/minor (`0x0C/0x0E`), total file size `u64` (`0x10`), and four `u64(offset, size)` pairs for function list, public metadata, private metadata, and bitcode (`0x18..0x57`). Function tags (`4 B` tag + `u16` len + payload): `NAME`, `TYPE` (`0` VS, `1` PS, `2` CS; `DXMT` uses `7` mesh, `8` object), `HASH` (SHA-256 of 20-byte `0x0B17C0DE`-wrapped bitcode), `MDSZ`, `OFFT`, `VERS`, lengthless `ENDT`. **Never hardcode `100 + F`** for metadata offset (`DXMT` and `spirv2air` serialize function-list headers differently; compute offsets from your writer).
- **Address Spaces (`DXMT air_signature.cpp`):** `0` thread, `1` device, `2` constant, `3` threadgroup, `4` threadgroup_imageblock, `5` ray_data, `6` `object_data`, `7` `struct._mesh_t` handle (`DXMT` verified; verify mesh/object `TYPE` & `addrspace` against local `xcrun metal` + `llvm-dis` per SDK). Strip unsupported upstream LLVM attributes (`noundef`, newer `memory(...)`) that trigger `MTLLibraryErrorDomain` refusal.

### Verified CLI Validation & Warm Archive Architecture (`apple_docs`)

- **CLI Audit (DELETE nonexistent `xcrun metal -validate`!):**
  - Offline compile/link: `xcrun -sdk macosx metal -c probe.metal -o probe.air && xcrun -sdk macosx metallib probe.air -o probe.metallib` (plus `xcrun metallib --app-store-validate`).
  - Offline archive: `xcrun -sdk macosx metal-tt -L out_dir compute_pso.mtlp-json -o out_dir/compute_pso.gpubin` (`.mtl4-json` + `metal-arch` for Metal 4).
  - Inspection: `llvm-dis`, `llvm-bcanalyzer -dump` (`TYPE_BLOCK` typed vs opaque pointers), `xcrun -sdk macosx metal-lipo <arch> -archs`, `metal-objdump`, and runtime `newLibraryWithData:error:` + readback dispatch.
- **Warm Archive Rules (Metal 3 vs Metal 4 & `"expecting 'fragment' stage"` Fix):**
  - **Two Verified Causes of `"expecting 'fragment' stage"` / Mach-O Packing Failure:** (1) Calling `serializeToURL:` concurrently with in-flight pipeline compilation (`gran-turismo-mac #144`), and (2) inserting fragment-less render/mesh PSOs (`MacBox #44`). Per Apple's `MTLBinaryArchive.h`, **never mutate an archive in-place**: re-saving a monolithic archive loses `~91%` of entries (`WinMac PR #2`: `26 -> 2.4 MB`, `10/1,400` mesh PSOs).
  - **Production Pattern (`WinMac PR #2`, `srt#64`):** Load existing archives **immutable read-only** for lock-free lookups; filter fragment-less PSOs; write misses into fresh `<= 32 MiB` delta shards on a serial queue after draining in-flight builds via atomic temp-write + rename (`WinMac PR #2` warms all stages in **`40 s` vs `>270 s` cold**; `srt#64` rescues M5 Max poisoned serialization).
  - **Metal 3 vs Metal 4:** Metal 3 uses `MTLPipelineOptionFailOnBinaryArchiveMiss` (`304 -> 0.62 ms`). Metal 4 attaches `MTL4PipelineDataSetSerializer` to the single `MTL4Compiler` per `MTLDevice` (`WA11`), flushing via `serializeAsArchiveAndFlush` -> `MTL4Archive`. Open USB APFS archives with `NSDataReadingMappedAlways` (`nxnative #1817`).

---

## 8. One-Hour 4-Arm Shader Validation & Root-Cause Suite

Benchmark 5 independent intervals per shader key across **Arm A** (textual MSL + scalar vs `packed_float4` robustness), **Arm B** (MSC DXIL -> `.metallib` via mutex / multi-process pool), **Arm C** (direct in-process AIR), and **Arm D** (Arm B/C + warm `MTLBinaryArchive` / `MTL4Archive`): **(1)** guest translate, **(2)** emit/serialize, **(3)** `newLibrary*` + function lookup, **(4)** cold PSO vs warm archive hit, **(5)** first + steady-state GPU execution (plus `MTLCompilerService` RSS, XPC crashes, and `IOAccelerator` scratch delta).

1. **Wave64->Wave32 Oracle & `0x100` ABI Probe (15 min):** Run CPU/GPU oracle with empty, low-only, high-only, and mixed `EXEC` masks plus `31 <-> 32` / `0 <-> 63` reads and divergent ballot (`WA3` probe). Run a 2x2 matrix of `IRCompatibilityFlagForceTextureArray` (`0x100` ON/OFF) x native vs array texture views on 2D/cube shaders to verify zero sampling mismatch.
2. **`attributeAtVertex` & 64-Bit Atomic/Math Probe (15 min):** Test an indexed triangle with distinct `uint` and special-float vertex attributes across `vertex_value<T>` (`Apple 10+`), `SV_PrimitiveID` pre-MSC pull, and `[[flat]]` mesh packing vs D3D12 reference. Compile minimal `device atomic_ulong` (`min/max/add/CAS`), `bfloat` shuffles, `NaN * 0.0` (`WA14`), and `WA18`/`WA19` probes on active Xcode/macOS builds.
3. **SW BVH64 vs HW RT Equivalent-Lighting A/B (15 min):** Sweep root-view extent (`16/32/64/256 MiB` vs real allocation extent) on a fixed indoor scene verifying 100% lighting parity. Compare baseline SW BVH64 vs `MacBox #53` (`ty < 6`) vs TG short-stack + restart trail, and separately benchmark high-level static-BLAS HW RT (`assume_geometry_type(geometry_type::triangle)` + `accept_any_intersection(true)` on opaque shadow rays) keeping ray counts identical.
4. **AIR Pointer Model & 4-Arm Promotion Gate (15 min):** Inspect local `xcrun metal` output via `llvm-bcanalyzer -dump` and test typed vs opaque fixtures through `newLibraryWithData:` + PSO + execution. Promote custom direct AIR ONLY if Stage 3 (`newLibraryWithSource:`) dominates stalls or MSC refuses required opcodes; if Stage 4 dominates, fix warm binary archives first; if Stage 5 dominates at equal visuals, fix Wave64 `GROUP_SKIP`, BVH64 lowering, and `alloca` spills first.
