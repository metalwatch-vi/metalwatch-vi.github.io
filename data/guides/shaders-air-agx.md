# Wave64->Wave32 Lowering, MSC/AIR Codegen, RT/BVH & AGX Errata (M1-M6)

> **Blueprint `v1.8` · `Playbook v3.9` · `Schema 2.1` (Updated 2026-12-15):** Hardware limits, MSL 4.1 signatures, MSC 3.0/4.0 flags, and AIR/Metal 4 APIs are `apple_docs`/`guest_exact` (Metal Feature Set Tables Oct 23, 2026, MSL 4.1, `metal_irconverter.h`, RDNA2 ISA, `DXMT`, `spirv2air`, `KosmicKrisp` `workarounds.rst`, Apple DTS `901525022`, `FB25478288`). Console measurements: `mac_verified` traces (`0xjohnny #75/#106/#114`, `MacBox #41/#44/#53`, `srt54558 #5/#39/#47/#50/#57/#64/#69/#73/#78/#147/#165/#170/#171/#189/#256/#279/#319/#334/9f9528e/e00a399`, `76fe144`, `WinMac #1/#2/#5/#14/#20/#24/#41/#45/#46/ba9a910`, `ZverDVD 267589a`, `larp-macos 83a825ad/5e39f95/c79fcf3`, `BareMetalVI #8/#1065/#1073/wide_loops.rs`, `AEMONET 0003`, `mixVI`, `vodka ad61e45/d29b40a`, `vodka-macos c854a2e/#5/#6`, `larp #2182/#5227`). Adjacent evidence (`mac_verified_adjacent`) names its workload (`dttdrv/mullion #505/#544/#561/#621/#623`, `AnyPS5-ARM #247`, `gran-turismo-mac #144`, `playport`, `Mach9 #62/#91/#116`, `enceladus`, `deltafin`, `xcl #3525`). Unproven lowerings remain `hypothesis`.

## 1. Stack Split & Wave64 -> Wave32 Lowering (RDNA2 -> Apple SIMD32)

### Critical Pipeline Split: Never Mix Textual MSL & Binary AIR Fixes

| Pipeline Family | Active Stacks | Frontend Path | What Actually Applies |
| :--- | :--- | :--- | :--- |
| **DXIL -> `libmetalirconverter` (MSC) -> AIR `.metallib`** | `MacBox GDK`, `ForjaVI`, `BareMetalVI`, `MetalVI`, `VIvid`, `VIne` | Emits binary AIR `.metallib` in memory (no textual MSL). | **Skip** Section 6 (Cold MSL frontend). Focus on **Wave64->Wave32**, **MSC compat/bounds/MT** (Section 2), **`attributeAtVertex`** (Section 3), **SW BVH64 vs HW RT** (Section 4), **AGX hygiene/errata** (Section 5), and **Archives** (Section 7). |
| **SPIR-V / NIR -> Textual MSL -> `MTLCompilerService`** | `MoltenVK`, `KosmicKrisp`, `AnyPS5-ARM`, `mach9`, partial `Mullion` | Compiles C++14/Metal source via `newLibraryWithSource:`. | Apply **Section 6 (Cold MSL pack)**, **Section 5 (AGX hygiene/errata)**, and optionally **Section 7 (Direct AIR)**. |

*(Console RDNA2 is a hardware ISA, not DXIL; neither `3Shain/dxmt` nor `libmetalirconverter` ingests raw RDNA2 without lifting to DXIL or an intermediate IR first.)*

### Static Wave32-Safety Prover & Split-Wave (`2 x Wave32`) Lowering

Across `Apple 7` (M1) through `Apple 11` (M6), compute pipelines typically execute at **`32` lanes** (always verify via `MTLComputePipelineState.threadExecutionWidth` and `[[threads_per_simdgroup]]`; never hardcode without checking 32).

- **Static Wave32-Safety Prover:** Narrow Wave64 -> native Wave32 ONLY when all 5 invariants hold: (1) zero wave-size probes (`WaveGetLaneCount()`, `WaveActiveSum(1)`); (2) zero `EXEC_HI`/64-bit ballots; (3) zero cross-half lane exchanges (`ds_bpermute`, dynamic/`>=32` `v_readlane`, `ds_swizzle` bit 5); (4) zero Wave64-uniform reductions escaping to memory/LDS; (5) zero spilled 64-bit mask joins.
- **Split-Wave (`2 x Wave32`, `VICTORY_HALVES_WHOLE_WAVE=1`, compute):** Pair two SIMD-groups (`half = (tid >> 5) & 1`) sharing TG SRAM: `WaveActiveBallot -> uint2`, `WavePrefixSum` via `simd_prefix_exclusive_sum` + 1 barrier, cross-half `WaveReadLaneAt` via TG + barrier. All physical lanes must hit every `threadgroup_barrier` in lockstep.
- **Wave64 Lane-Pairing Microbenchmark (`WinMac #5`, M5 Pro 20c `Apple 10`):** Packing 2 console lanes/Apple thread (`apple_gpu_simd_bench.swift`) via uniform `simd_shuffle_xor` (**`98 ps/step`**, `20 ns`) or TG+`simdgroup_barrier` (**`107 ps/step`**, `38 ns`) runs **`2.6-2.9x` faster** than 2-SIMD-group TG+2 barriers (`277-284 ps/step`, `~81 ns`; 4x `simd_shuffle` gather regresses to `490 ps`). **Gates:** doubles GPR pressure (use `Apple 9+` Dynamic Caching; `Apple 7/8` hits static 128-reg cliff), half SIMD occupancy, non-immediate AGX shuffle exec-mask hazard, and **pixel shaders cannot pair**.
- **Zero-Loss Compiler, Wave32 & Subgroup Wins (`mac_verified` + `mac_verified_adjacent`):**
  - **CFG `uav_fence_sites`, LICM & DAZ (`srt54558 76fe144`/`#73`/`#69`, `ZverDVD 267589a`):** Emit `mem_threadgroup` (`1|8`) on pure LDS barriers without UAV flush (`119/119` tests); block speculative LICM hoisting of handle/cbuffer/`getDimensions` (`#73`); simplify DAZ `legacy_mul` (`ZverDVD 267589a` & `srt#69`: **`-3.0 ms` GPU on M1 Max**).
  - **Lift `64`-VGPR `paired_exact()` Cap (`#47`/`f94e236`), Direct MSL CFG Cap=16 (`srt54558 #147/#170`) & `BareMetalVI #1065/#1073`:** Lifting `64` VGPR cap fixes indoor comb-stripes; `srt#50/#57` fix M5 prestream crashes and multi-exit breaks. Under `MACBOX_METAL_DIRECT_MSL=1`, uncapped `emit_reducible_region` emits `129-428` chained `if (_n == k)` blocks (`445-1,130` hoisted vars), inflating VGPR pressure (`+8.07 ms` GPU vs DXIL). Capping **`MACBOX_MSL_MAX_REDUCIBLE_BLOCKS=16`** (DXIL fallback for huge CFGs) cuts total GPU **`34.02 -> 26.46 ms` (`-22.2%`)**, lifts Native FPS **`26.99 -> 28.98` (`+7.4%`)**, FG 1% low **`+37.9%`**, and `>100 ms` hitches **`31 -> 10` (`-67.7%`)** (Dynamic Caching cannot prevent `>128-GPR` stack spills). BareMetalVI `#1073` fixes `GD_DIRECT` FNV flicker via `View::DirectBuffer` + `16 B` `MirrorStamp`; `#1065` adds `32 KiB` `t3 space-2` sampler-words table.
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
- **Verified Selective Pattern (`0xjohnny #106`, M4 Pro 48 GB) & `Apple 10` / Compute Omission (`WinMac #14`, `srt54558 #279`):** Hash guest shaders with **BLAKE3** (16 hex chars in `MACBOX_METAL_BOUNDS_SHADERS`) and re-enable `0x01` strictly for 2 irradiance-cache compute shaders (`0/3` green runs selective vs `8/11` default; `+-0.8 ms`). `srt54558 #279` (`MACBOX_METAL_FAST_IR=nobounds_compute`) drops MSC per-load bounds checks in compute shaders only (`>=1.2 ms/f` on M4 Pro `<Apple10`) while keeping graphics bounds + the 2-shader compute allowlist. On `Apple 10` (16 GB M5 HW RT 960x544), `WinMac #14` (`19056f1`) omitting MSC `0x01` cut GPU `64.7 -> ~62 ms` and lifted p10 `13.0-13.6 -> 14.1-14.7 FPS` (`0` errors / `7` runs). Note `UAV_SIZE_LEVEL0`: `WinMac` (`mac_switches.rs:366`) leaves `WINMAC_UAV_SIZE_LEVEL0` opt-in whereas `srt54558` (`mac_switches.rs:348`) and `vodka-macos` (`lower.rs:9538`) default it ON. Keep `0x01` ON for `Apple 7-9` graphics (`dartersfloss` hit `iogpu=11` faults on M4 Max without bounds) and retain `WINMAC_METAL_BOUNDS=1`.
- **Two Crucial Caveats:** (1) Key caches by `(BLAKE3(dxil), compat_flags_mask, min_gpu_family, msc_version)`; (2) **D3D12 root SRV/UAV descriptors carry no view size**, so `BoundsCheck` protects descriptor-table views with sizes, NOT unbounded root VA pointers!
- **Direct SSA-to-MSL Cap Sweep (`srt54558 #147`, `dartersfloss` M4 Max `MTL4CounterHeap`):** `16`-block CFG cap (`MACBOX_MSL_MAX_REDUCIBLE_BLOCKS=16`) cut uncapped Direct MSL `34.02 -> 26.46 ms` (still `0.51 ms` behind `25.95 ms` DXIL); `20000/32` regressed `+1.82 ms` + faults; `4000/4` regressed heavy shaders `+8.2%` (`+40-73%/call`); `1500/4` (`416` small pipes, safe 64-bit byte-offset bounds) stayed **flat-to-`+1.7%/+4.4%` slower than `libmetalirconverter`** while `>90%` compute time stays on MSC; dropping bounds (`nobounds`) triggered repeatable `iogpu=11` page faults.

### `IRCompiler` Thread-Safety Reality & `MacBox #41` Mesh Regalloc Crash

- **CRITICAL THREAD-SAFETY CORRECTION (`mac_verified_adjacent`, Apple Dev Forums Jul-Aug 2026 + `xcl #3525`):** Although Apple's MSC manual recommends 1 `IRCompiler` per thread (non-reentrant), independent reproductions across **MSC v1, v2, and v3** (incl. DXC integration, confirmed by Apple DTS `901525022`) proved concurrent in-process `IRCompilerAllocCompileAndLink` calls trigger **deterministic heap corruption / double-free (`VERIFIER STOP 00000007`)** even with 1 `IRCompiler` per thread and unshared inputs; `xcl #3525` also saw infinite hangs on DXIL `UMul` patterns.
  - **Production Mandate (`WinMac #24`, M5 Pro 48 GB macOS 27.2 GPTK 4.0b4):** NEVER call `IRCompilerAllocCompileAndLink` concurrently in-process: `WinMac #24` proved `libmetalirconverter.dylib` corrupts outputs under parallel calls, and adding `WINMAC_MSC_SERIAL=1` + cached-only early list (`WINMAC_EARLY_CACHED=1`, keyed on converter path/size/mtime) cut refused pipelines **`~1,150 -> 0`** with **`0:47` warm intro**. Otherwise run DXIL -> AIR in a multi-process pool with **`SCEV <= 8`** and `MTL4Compiler`/`MTL4Archive`.
- **`MacBox #41` (`6d6fafb`, M4 Pro/Max `Apple 9`) & `Mullion #505`:** Raising native mesh+fragment threshold to **`MACBOX_LINK_MESH_OVER=32768`** fixed `allocatePhysRegs` `XPC_ERROR_CONNECTION_INTERRUPTED` (`2 -> 0` refusals; max payload `16,352 B`). In merged VS+HS object shaders, **`dttdrv/mullion #505`** proved creating duplicate nominal `argument_buffer_struct` types causes Metal `Failed to materializeAll`: deduplicate nominal argbuf structs.

### Empirical M4 Max Negative-Result Shield (`mac_verified`: `larp-macos 5e39f95`) & NTC Verdict
In a flat M4 Max compute profile (`51 ms` across `570-770` pipelines `<1 ms`, `68.3/69 ms` serialized by `~500` barriers), **five plausible PC/DXIL micro-tweaks failed empirically under D3DMetal 4.0b3**:
1. **Lowering SM 6.2 `f16` (PR `#3656`):** Regressed `14.5 -> 13.4-14.1 FPS`.
2. **Stripping Wave32 barriers:** `0%` gain (`threadgroup_barrier` costs `~2 cycles` on AGX).
3. **DXIL wide-load coalescing/folding:** `0%` gain.
4. **Global `D3DM_BOUNDS_CHECK=0`:** Caused 2 hangs + process kill.
5. **1:1 DXIL -> HLSL rewrite:** Slowed **`+73%` (`3.7 -> 6.4 ms`)**, losing `rNl/rNh` packing, `u0..u255` promotion, and intrinsics.
6. **Per-loop bounded LICM (`srt54558 e00a399`):** Regressed **`+3 ms`** (reverted).
- **D3DMetal Adapter Spoof (`larp-macos c79fcf3`):** D3DMetal 4.0b3 reports `"AMD Compatibility Mode"` (sometimes with AMD vendor ID), triggering false AMD shader-translator workarounds unless explicitly gated off on macOS.
- **Merged AGX DXIL Passes & Wave Atomics (`srt54558 #189`, `9f9528e`, `AEMONET 0003`, open `#256`):**
  - **`srt54558 #189` (MERGED):** Register-neutral AGX passes (`narrow_raw_loads`, `dedup_barriers`, `fold_uniform_wave_reads` avoiding `simd_ballot` waterfalls, `contract_non_strict_fmad`, exact dynamic mesh counts, bit-exact `v_cmp_class_f32`) cut **M3 Pro GPU `54.1 -> 51.7 ms`, p99 `88.0 -> 60.1 ms`**.
  - **`9f9528e`:** `MACBOX_HALVES_COALESCE=1` default saves **`-1.5..-2.0 ms`** compute.
  - **`AEMONET Patch 0003` (`7430fc2`):** Atomic shared-memory `half_meet` with single wave leader (`waveIsFirstLane` + `waveReadLaneFirst`) eliminates `32x` LDS bank contention and non-atomic AIR reordering.
  - **Negative Result `srt54558 #256` (`agx_fast_valu=1` on `90f1e69` M4 Pro, reverted to opt-in `0` in `834036e`):** Omitted `<Apple 11` denormal gating and regressed title compute **`+22.63 ms` (`28.63 -> 51.26 ms`, `21.2 -> 14.0` native FPS)**. Note mode-2 `legacy_mul` was not active in mode-1: isolate paired `MemCache` vs `fast_fp` early-out flags and strictly gate HW DAZ/FTZ `<Apple 11` before re-enabling.
  - **`larp #2182` `Fields::Flat` UAV Fence Gap (Live in `BareMetalVI` & `vodka-macos`):** Classifying UAV writes via `Fields::Image | Fields::Buffer` only omits non-LDS `Fields::Flat` global stores/atomics from `s_barrier` device visibility (live in `BareMetalVI lower.rs:1523` and `vodka-macos c854a2e lower.rs:3340`). Include non-LDS `Fields::Flat` in UAV fence emission.
  - **Structured Shadow IR, Wave32 Control & Micro-Dispatch Coalescing (`vodka ad61e45/d29b40a`, `larp #5227`, `WinMac #20`):** `vodka ad61e45` rewrote shadow IR with structured control flow and pre-divergence ballot reuse (avoiding `-Od` 3x bloat), while `vodka d29b40a` reverted blind Wave 4 LDS-elision across Wave64 halves. `larp #5227` Wave32 control folded 172 LDS barriers (`-0.37 ms`, `63.54 -> 63.17 ms`; local-wave `0.53 ms` changes semantics pending parity; `BareMetalVI wide_loops.rs` `SHADER_WIDE_LOOP_EXITS` tests bounded host-width exits). For `WinMac #20` (`list/metal.rs:2233` + `indirect/dispatch_batch.rs:151` batch only the clamp while emitting `37k-43k/5s` `32x1x1` micro-dispatches individually at `~11-14.6 us` each on M3 Pro 18 GB), coalesce consecutive compatible PSOs with proven disjoint outputs and zero intervening hazards.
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
| **`Apple 7-9` (M1-M4): Pre-MSC DXIL `SV_PrimitiveID` Pull** | Rewrite `dx.op.attributeAtVertex` pre-MSC via `SV_PrimitiveID` + index/vertex SRVs + base-vertex/instance constants (raw-VB passthrough) or emit corner outputs to `(draw, instance, primID, vIdx)` scratch. | Preserves 16/32-bit indices, strips, base vertex, instance offsets; strip `nointerpolation` so all 164 PS compile. |
| **`Apple 7-9`: Mesh `[[flat]]` Triplet Packing** | Emit all 3 vertex values from Mesh Shader TG SRAM as `[[flat]]` per-primitive attributes (or replicate triplets). | **`32,768 B` mesh output cap** (~50 mesh PSOs > 32 KiB). **Never** subtract `P1-P0`/`P2-P0` for int/Inf/NaN. |

---

## 4. Ray Tracing Reality: SW BVH64 vs HW RayQuery (Cross-Link to `rt-bvh-metalfx-denoised.md`)

- **Root-View Clamping (`0xjohnny #114`):** `MACBOX_ROOT_VIEW_MB=16/32` truncated multi-100 MiB console BVH arenas (fake 30 FPS black interiors); widening to `64/256 MiB` restored 100% lighting (`3-6 FPS` SW BVH4). Resolve real `(GPUVA -> backing + offset + real_extent + generation)` at bind time (`mach-vm-uma.md`).
- **SW BVH4 vs HW RayQuery (`MacBox #53`, `srt54558 #153/#163`):** Guarded `ty < 6` SW BVH4 (`MacBox #53`) cut `-16..-18 ms` GPU (`16.2 -> 24.1 FPS` M4 Max). In v3.5 (`srt54558 #153/#163`), switching TLAS from `PreferFastBuild` (`+25.5 ms` trap) to **`PreferFastIntersection` (macOS 26+) / `UsageNone` (macOS 15)** + fixing the **`80 B` batched BVH stride** (`44% -> 99%` BLAS coverage) beats SW BVH4 by **`15-18%` total GPU (`39.5-41.5 vs 45.7-48.8 ms` on M4 10c `Apple 9`)**! Keep `Apple 7/8` off Metal 4 RT (`mullion #513`), avoid `FORCE_NON_OPAQUE` (`0x2`), and see **`rt-bvh-metalfx-denoised.md`** for full RTU reorder, MetalFX exposure, and `MTL4FX` rules.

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
| **64-Bit Atomics & Forward Progress (`srt54558 #165`, `mullion #544`)** | **Oct 23, 2026 Metal Feature Set Tables:** `Apple 7` none; `Apple 8` (macOS) `ulong min/max` on buffers + `RG32Uint`; `Apple 9-11` full `atomic_ulong` + `RG32Uint` (**NOT `typeTextureBuffer`**; cube-map `Apple 10+`). **Compute Forward Progress starts ONLY at `Apple 11` (M6)!** `srt54558 #165` proved `MACBOX_ATOMIC_LOCKS=0` on `Apple 9+` native Metal eliminates `5.47 FPS / 812 ms` stalls & `13.5 s` wrong-result lock hangs (`-> 19.35 FPS / 118 ms`, `6.9 ms` native). | Set **`MACBOX_ATOMIC_LOCKS=0`** on `Apple 9+` native Metal (probe `<metal_atomic>` for `FB24858110` CAS limits). On `Apple 7/8` lock tables (`>= 4 MiB`), size `DeviceAtomics64` dispatches to **~32K resident threads instead of `4,096` `TotalLaneCount` (`mullion #544`, M1 Max: `20.1 -> 6.3 ms`)**. |
| **`v_med3_f32` NaN-MAX & `fptoi` Clamps (`srt54558 #171`, `mullion #561`)** | `v_med3_f32` / MSL `fmedian3` under `fast_math` (and MSL spec treating NaN as missing data) turns NaN into `MAX` (`65504.0`), causing bloom white flashes (`#171`). LLVM `fptosi`/`fptoui` emits poison on `float(INT32_MAX) = 2^31` (`#561`). | Use **`MTLMathMode.relaxed`** or explicit `NaN -> least` select; keep `IRCompilerPatchFloatToUnorm` on compute UAVs; guard `-0.0` into `rcp/rsq/sqrt/log`. Clamp float-to-int to exact FP32 bounds **`2147483520.0f` / `4294967040.0f`** (`11 -> 5/7` ops across `4,488` sites, `#561`). |
| **`bfloat` (`Apple 6+`)** | Scalar/vector `bfloat` supported since `Apple 6`, **but MSL 4.1 §6.10.2 excludes `bfloat` from generic `simd_shuffle` `T` and omits `simd_sum(bfloat)`**. | Bitcast `bfloat` <-> `ushort` for `simd_shuffle`; upcast to `float` for reductions (summing raw `ushort` bits corrupts values!). |
| **`mathMode` & Direct MSL (`srt54558 #319`, `KK_WORKAROUND_14`)** | `MTLCompileOptions.mathMode` (`fast`, `relaxed` default, `safe`). `KK_WORKAROUND_14` (macOS 26.5/27.0b1): `relaxed` mis-folds `NaN * 0.0 -> 0.0` and `0.0 < abs(NaN) -> true`. **`srt54558 #319` (M4 Max):** Direct MSL compute (`MACBOX_METAL_DIRECT_MSL=1`) folded runtime NaN compares under **both** `MTLMathModeFast` and `MTLMathModeRelaxed`. | Use **`MTLMathModeSafe` + `MTLMathFloatingPointFunctionsPrecise`** (`#pragma METAL fp math_mode(safe)`) on Direct MSL compute pipelines and whenever strict NaN/Inf/signed-zero parity is required. |
| **`Apple 10` (M5) & `Apple 11` (M6) Milestones & `RGB32` (`vodka-macos #5/#6`)** | **`Apple 10`:** `vertex_value<T>`, Universal Texture Compression (compute writes stay compressed!), depth bounds test, ICB raster/DS state, cube atomics, HW sampler LOD bias & min/max reduction, `8x MSAA`, `32K` 2D, 3rd-gen RT, Neural Accelerators (`tensor_ops`). **`Apple 11`:** **Compute Forward Progress**, **FP32 denormals**, **vertex attribute interpolation preserves INF/NaN**, **native RGB pixel formats** (Oct 2026 Feature Set Tables; D3DMetal 4.0b4 returns `(x,0,0)` on `R32G32B32` typed buffer SRVs). | Gate `positionInfToNan`, FTZ workarounds, and spin-lock bans to `Apple 7-10`; unlock `vertex_value<T>` & `ShaderWrite` compression on `Apple 10+`. On D3DMetal-only `R32G32B32` typed SRVs (`vodka-macos #5/#6`, `LARP_RGB32_RAW=1`), replace with 4-byte-aligned raw dword windows + stride-12 `rawBufferLoad`. |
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

In `playport` cold-compile traces, Clang `<metal_stdlib>` instantiation dominated `newLibraryWithSource:` (`72-79%`):
1. **Default to `MTLLanguageVersion4_0` on macOS 26/27 (`playport 0159`):** Halved cold build time vs `4.1` (avoids `metal_tensor` / `MPPTensorOpsMatMul2dImpl.h`; `ollama #15862` hit 26.3.1 MPP breaks). Opt into `4.1` only for `threadgroup atomic_float`; macOS 15 uses minimum 3.x.
2. **Minimal `<metal_*>` Sub-Headers:** Include `<metal_math>`, `<metal_texture>`, `<metal_simdgroup>`, `<metal_atomic>`. Gate undocumented `__metal_*` builtins as experimental (Xcode `27A` deleted `simdgroup_async_copy_*`).
3. **Dominance-Verified Zero-Init & Unrolling:** Omit `T tN = T(0);` only when dominance proves full overwrite (`748 -> 474 ms` on 822 KB shader). Unroll small constant local-array loops (`4.0 -> 9.07 TFLOPS`), strip unroll on `NIR_cost * trip > 4096` (`playport 0139`).
4. **Overflow-Safe `packed_float4` OOB Check (`Mach9 #62` / `45f552a`, M5 Max 27.2):** Cut wide-load robustness `0.44 -> 0.10 ms`. Never write `off + 16u <= length` (wraps at `0xFFFFFFF0u`): check `length >= 16u && off <= length - 16u`, cast `const device packed_float4*` (4-byte align), and fall back to 4/8/12-byte tail reads.
5. **Lock Hygiene:** Never compile inside a shared `VkPipelineCache` mutex (`MoltenVK #2863`); use per-key `Flight` lock (`larpcity #687`). Keep `playport 0186` 30 ms draw-skip outside parity benchmarks.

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

- **88-Byte (`0x58`) `MTLB` Contract (`DXMT`, `spirv2air`):** Magic `"MTLB"` (`0x00`), platform `0x8001` (`0x04`), version `u16,u16` (`0x06/0x08`), flags `0x00/0x81` (`0x0A/0x0B`), OS major/minor (`0x0C/0x0E`), total size `u64` (`0x10`), and four `(offset, size)` `u64` pairs for fn list, pub/priv metadata, and bitcode (`0x18..0x57`). Fn tags (`4 B` + `u16` len): `NAME`, `TYPE` (`0` VS, `1` PS, `2` CS; `DXMT` `7` mesh, `8` object), `HASH` (SHA-256 of 20 B `0x0B17C0DE`-wrapped bitcode), `MDSZ`, `OFFT`, `VERS`, `ENDT`. Compute offsets dynamically (never hardcode `100 + F`).
- **Address Spaces (`DXMT air_signature.cpp`):** `0` thread, `1` device, `2` constant, `3` threadgroup, `4` threadgroup_imageblock, `5` ray_data, `6` `object_data`, `7` `struct._mesh_t` handle (verify per SDK with `xcrun metal` + `llvm-dis`). Strip unsupported LLVM attrs (`noundef`, `memory(...)`) that trigger `MTLLibraryErrorDomain` refusal.

### Verified CLI Validation & Warm Archive Architecture (`apple_docs`)

- **CLI Audit (no `xcrun metal -validate`):** Compile/link via `xcrun -sdk macosx metal -c probe.metal -o probe.air && xcrun -sdk macosx metallib probe.air -o probe.metallib` (`--app-store-validate`); offline archives via `metal-tt -L out_dir compute_pso.mtlp-json -o out_dir/compute_pso.gpubin` (`.mtl4-json` + `metal-arch` for Metal 4); inspect with `llvm-dis`, `llvm-bcanalyzer -dump`, `metal-lipo`, `metal-objdump`, and runtime `newLibraryWithData:error:`.
- **Warm Archives (`"expecting 'fragment' stage"` Fix):** Never call `serializeToURL:` concurrently with in-flight builds (`gran-turismo-mac #144`), never insert fragment-less PSOs (`MacBox #44`), and **never mutate archives in-place** (`WinMac PR #2` lost `~91%`: `26 -> 2.4 MB`). Load existing archives **immutable read-only**, write misses into fresh `<= 32 MiB` delta shards on a serial queue after draining builds (`40 s` vs `>270 s` cold; `srt#64` fixes M5 Max poisoned serialization). Use `MTLPipelineOptionFailOnBinaryArchiveMiss` (Metal 3: `304 -> 0.62 ms`), `MTL4PipelineDataSetSerializer` on 1 `MTL4Compiler` per device (`WA11`), and `NSDataReadingMappedAlways` on USB APFS (`nxnative #1817`).

### v3.9 MSC Flags, F16 Narrowing, Wave64 SSA & Cache Hygiene (`srt54558 #279/#319/#334`, `WinMac #41/#45/#46/ba9a910`, `mullion #621`, `mixVI`)
- **Stage-Selective MSC Bounds Removal (`srt54558 #279`, `MACBOX_METAL_FAST_IR=nobounds_compute`):** Omit `IRCompatibilityFlagBoundsCheck` (`1 << 0`) in `IRCompilerSetCompatibilityFlags` for **compute conversions only**, retaining it on vertex/mesh/fragment plus `IRCompatibilityFlagSampleNanToZero`, `TextureMinLODClamp`, `PositionInvariance`, and an OOB compute allowlist. Saves `1.52-1.71 ms` GPU (`1.77-2.10 ms` compute, `~4%` total GPU, `0` errors across `954` swapped pairs) on M4 Pro Apple9 where global `nobounds` fell back to `NaN` and `nobounds_force` glitched geometry.
- **Direct MSL MathMode & Native `fptrunc` RNE (`srt54558 #319`, `WinMac #45`, `srt54558 #334`):** Direct MSL compute requires `MTLMathModeSafe` + `MTLMathFloatingPointFunctionsPrecise` (`29.34-29.93` native FPS on M4 Max, `874/874` pipelines ok, `0` errors). Opt-in native DXIL `fptrunc` FP32->FP16 when guest rounding is RNE (`WINMAC_METAL_F16_RNE=1`, bit-exact across all `2^32` FP32 inputs on M5 Pro 48 GB) lifts stationary ABBA `26.60 -> 30.69` native FPS (`+15.3%`, GPU `35.99 -> 30.98 ms`, `-13.9%`). Gating unused `emit_compute_msl` (`srt54558 #334`) shrinks cache entries `58 -> 9 KB` and cuts translation `5.3 -> 3.7 ms`.
- **Wave64 SSA Equivalence & Scoped `HALVES_ORDER` (`WinMac #46/#41`):** Extending `ir::walk::skip` SSA value-equivalence across scalar copies and SGPR-in-VGPR lane parking (`v_writelane_b32`/`v_readlane_b32`) restores exact walked form on `18/18` tiled screen-space shadow compute variants (half-local reads `3,926 -> 0`, eliminating dark horizontal stripes). Scoping `HALVES_ORDER` to per-program hash lists avoids the `15-20%` GPU tax of global `HALVES_ORDER=1` (`16-18 -> 22-29 FPS` on M5 24 GB).
- **Persistent Cache Keys, Metal 4 Shared-Vertex Prebuild & Oct 2026 Feature Set Tables:** Never key persistent disk caches on `MTLDevice.registryID` (`IOKitLib.h` confirms boot-scoped only; `mullion #621`); key on `MTLDevice.architecture.name + MTLDevice.name + macOS build + shader/options hash` and strip workspace crate versions from `Cargo.lock` cache keys (`WinMac ba9a910`). For shared-vertex depth-only vs color-write pipelines (`mixVI`), prebuild vertex+fragment shards via `MTL4Compiler` + `MTL4PipelineDataSetSerializer` (`MIX_METAL4_PREBUILD_ARCHIVE=1`: write failures `2,439 -> 0`, warm prep `140.7 -> 40.9 s`), keeping mesh on the standard compiler (`241.1 s` deadline) and serializing `.unspecialized` shared-vertex builds to avoid Apple `FB25478288` (`MultiLevelAirntBinaryCache` `EXC_BAD_ACCESS` on macOS 27.2). Per Oct 23, 2026 Apple Metal Feature Set Tables (pp. 5-6, 17): `Apple10` (M5)+ adds native Sampler LOD bias, min/max reduction, Depth bounds testing, pre-raster per-vertex values, ICB raster/depth-stencil state, cube/array atomics, and NAX tensors (`MTLTensorDataType` `int8` macOS 26.0+, `int4` 26.4+, `metalFloat8e4m3`/`e5m2`/`e2m1` 27.0+ with 32-element row / 128 B offset alignment); `Apple11` (M6)+ adds vertex attribute interpolation preserving `INF/NAN` alongside Compute Forward Progress and FP32 denormals; MSC 4.0 enables NaN/Inf optimization by default.

---

## 8. One-Hour 4-Arm Shader Validation & Root-Cause Suite

Benchmark 5 independent intervals per shader key across **Arm A** (textual MSL + scalar vs `packed_float4` robustness), **Arm B** (MSC DXIL -> `.metallib` via mutex / multi-process pool), **Arm C** (direct in-process AIR), and **Arm D** (Arm B/C + warm `MTLBinaryArchive` / `MTL4Archive`): **(1)** guest translate, **(2)** emit/serialize, **(3)** `newLibrary*` + function lookup, **(4)** cold PSO vs warm archive hit, **(5)** first + steady-state GPU execution (plus `MTLCompilerService` RSS, XPC crashes, and `IOAccelerator` scratch delta).

1. **Wave64->Wave32 Oracle & `0x100` ABI Probe (15 min):** Run CPU/GPU oracle with empty, low-only, high-only, and mixed `EXEC` masks plus `31 <-> 32` / `0 <-> 63` reads and divergent ballot (`WA3` probe). Run a 2x2 matrix of `IRCompatibilityFlagForceTextureArray` (`0x100` ON/OFF) x native vs array texture views on 2D/cube shaders to verify zero sampling mismatch.
2. **`attributeAtVertex` & 64-Bit Atomic/Math Probe (15 min):** Test an indexed triangle with distinct `uint` and special-float vertex attributes across `vertex_value<T>` (`Apple 10+`), `SV_PrimitiveID` pre-MSC pull, and `[[flat]]` mesh packing vs D3D12 reference. Compile minimal `device atomic_ulong` (`min/max/add/CAS`), `bfloat` shuffles, `NaN * 0.0` (`WA14`), and `WA18`/`WA19` probes on active Xcode/macOS builds.
3. **SW BVH64 vs HW RT Equivalent-Lighting A/B (15 min):** Sweep root-view extent (`16/32/64/256 MiB` vs real allocation extent) on a fixed indoor scene verifying 100% lighting parity. Compare baseline SW BVH64 vs `MacBox #53` (`ty < 6`) vs TG short-stack + restart trail, and separately benchmark high-level static-BLAS HW RT (`assume_geometry_type(geometry_type::triangle)` + `accept_any_intersection(true)` on opaque shadow rays) keeping ray counts identical.
4. **AIR Pointer Model & 4-Arm Promotion Gate (15 min):** Inspect local `xcrun metal` output via `llvm-bcanalyzer -dump` and test typed vs opaque fixtures through `newLibraryWithData:` + PSO + execution. Promote custom direct AIR ONLY if Stage 3 (`newLibraryWithSource:`) dominates stalls or MSC refuses required opcodes; if Stage 4 dominates, fix warm binary archives first; if Stage 5 dominates at equal visuals, fix Wave64 `GROUP_SKIP`, BVH64 lowering, and `alloca` spills first.
