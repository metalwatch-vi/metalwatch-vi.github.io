# Apple GPU Codegen, Cold Compile & Direct AIR / `MTLB` Blueprint

> **Epistemic Boundary:** Cold MSL frontend wins (`MSL 4.0` vs `4.1`, `__metal_*`, `4096` unroll cap, `30 ms` skip) come from `playportdev/playport` (`0139/0159/0186`, A19 Pro / macOS 27). Vectorized robustness (`Mach9 #62`, `45f552a`) was measured on M5 Max macOS 27.2. AGX microarchitecture and errata come from `kashifulhaque/enceladus` (M4 Pro), `gavamedia/deltafin` (`appleHw.md`/`colibriMetal.md`), Mesa Asahi AGX (`src/asahi/compiler/`), Mesa KosmicKrisp workarounds, `metal2vulkan` (M3 Max), `3Shain/dxmt` (`0060b56d`), and `xenios-jp/spirv2air`. Building a custom direct-AIR emitter for console RDNA2/DXIL remains a **Tier 3 Hypothesis** until A/B validated across all 5 compile stages.

## 1. Critical Stack Split: MSL Stacks vs DXIL -> MSC (`libmetalirconverter`)

Do **not** apply textual MSL frontend optimizations blindly to every port:

| Pipeline Family | Active Ports / Runtimes | Frontend Path | What Actually Applies |
| :--- | :--- | :--- | :--- |
| **DXIL -> `libmetalirconverter` (MSC) -> AIR `.metallib`** | `MacBox GDK`, `ForjaVI`, `BareMetalVI`, `MetalVI`, `VIvid`, `VIne` | Already emits in-memory binary AIR `.metallib` (no textual MSL). | **Skip** MSL `4.0` / `__metal_*` frontend tricks. Focus on **Section 2 (Apple GPU uarch hygiene)**, **Wave64->Wave32 lowering**, **AGX backend errata (`WA2/3/18/19`)**, **M4 mesh regalloc (`#41`)**, and **`MTLBinaryArchive` / `MTL4Archive`**. |
| **SPIR-V / NIR -> Textual MSL -> `MTLCompilerService`** | `MoltenVK`, `KosmicKrisp`, `AnyPS5-ARM`, `mach9`, partial `Mullion` | Emits C++14/Metal source compiled via `newLibraryWithSource:`. | **Apply Section 1 (Cold MSL pack) immediately**, plus Section 2 (AGX hygiene) and optionally Section 3 (Direct AIR). |

*(Note: Console RDNA2 is a hardware ISA, not DXIL. Neither `3Shain/dxmt` nor Apple's `libmetalirconverter` ingests raw RDNA2 directly without lifting to DXIL or an intermediate IR first.)*

---

## 2. Cold MSL Front-End Pack (SPIR-V / NIR -> MSL Stacks Only)

Profiling in `playportdev/playport` (`2026-11-13-cold-shader-compiles.md`) revealed that **72-79% of cold `newLibraryWithSource:` latency is Clang instantiating C++ templates from `<metal_stdlib>`**, not LLVM codegen (`3.7 ms` on a 15 KB fragment): an empty shader takes `38 ms`, adding one unused `texture2d<float>` jumps to `84 ms`, and three texture types hit `146 ms` (`10.5 -> 63 ms` on A19 Pro OS 27).

1. **Default to `MTLLanguageVersion4_0`, NOT `4.1` (`playport 0159`):** Xcode 27 inflated `metal_tensor` (`2,204 -> 6,264` LOC) and `MPPTensorOpsMatMul2dImpl.h` (`8,963 -> 16,754` LOC), making MSL `4.1` compile **`2.0-2.6x` slower** than `4.0` for identical shaders (`350 -> 136 ms` Portal 2 frag; `-30%` Hollow Knight cold stall). Opt into `4.1` per-shader only when FP8/FP4/UE8M0 or 4.1 atomics are used.
2. **Replace `metal_stdlib` texture templates with raw `__metal_*` builtins (`playport`):** Emitting `__metal_texture_2d_t`, `__metal_sample_texture_2d_t`, and `__metal_get_width_texture_2d_t` cuts cold compile **`116 -> 34 ms`** (`-47 ms/lib` across 20 Portal 2 shaders) while producing nearly identical AIR (`air.sample_texture_2d`).
3. **Omit `T tN = T(0);` SSA zero-initializers (`playport`):** Cuts superlinear parser/IR overhead above `100 KB` (`822 KB` open-world shader dropped **`748 -> 474 ms`**).
4. **Apply Bipolar Unrolling (resolving `appleHw.md` vs `playport 0139`):**
   - **Strip unroll hints** on loops with branches/`break` or `NIR_cost * trip_count > 4096` (except GS): shrinks `5.3-6.7 MB` OOM MSL down to `67-308 KB`, avoiding `MTLCompilerService`'s `150 MB` cap.
   - **Inject `#pragma clang loop unroll_count(8..16)`** on **branchless inner FMA/dot/quantization loops**: lifts M1 Max ALU from **`4.0 -> 9.07 TFLOPS`** (`appleHw.md`, because Apple's Metal compiler under-unrolls branchless FMA dependency chains).
5. **Vectorized `packed_float4` OOB bounds check in MSL (`athei/mach9 #62`, `45f552a`):** Replace per-scalar SSBO bounds branches with one overflow-safe check per 16-byte vector load (`min(off, UINT32_MAX - last) + last < bound` or widened `length >= 16 && off <= length - 16`, preserving partial scalar fallback where required). On M5 Max macOS 27.2 (`dispatch-loads-wide`), robustness GPU overhead dropped from **`0.44 -> 0.10 ms`** (`0.90 -> 0.56 ms` total; AIR `br i1` `30 -> 12`) **without leaving MSL**.
6. **Lock Hygiene & D3D11 Draw-Skip (`MoltenVK #2863`, `playport 0186`, `larpcity #687`):** Never compile inside a shared `VkPipelineCache` mutex (`MoltenVK #2863`); deduplicate concurrent compiles with a per-key `Flight` mutex (`larpcity #687`). On D3D11 cold stalls, waiting `<= 30 ms` and skipping a draw only when all bound RTs drew within the last 5 frames eliminates `66-125 s` freezes (`playport 0186`).

---

## 3. Apple Silicon AGX Codegen Hygiene (All Stacks: MSL, MSC & AIR)

Cross-verified across `enceladus` (M4 Pro), `gavamedia/deltafin` (`appleHw.md`/`colibriMetal.md`), `metal2vulkan` (M3 Max), `spirv2air`, and Mesa's Asahi AGX compiler (`src/asahi/compiler/`):

| Hardware Constraint | Measured Impact | Required Codegen Rule |
| :--- | :--- | :--- |
| **256 x 16-bit Register File (Apple7 M1, Asahi)** | `<= 104` 16-bit regs (`52` 32-bit) holds max **1,024 threads**; `112 -> 896`, `192-208 -> 512`, `240-256 -> 384`. | Mirror `agx_pressure_schedule.c`: sink/rematerialize cheap constants & address math, shorten live ranges, keep `half` (`f16`) where precision allows (AGX has free 16<->32 conversions and free `abs`/`neg`/`sat` modifiers). Measure M3-M6 occupancy per family. |
| **15x Accumulator Spill Cliff (Apple9 M4 Pro, `enceladus`)** | Growing live `float8x8` fragments per simdgroup from `16` (`32x32`) to `32` (`32x64`) drops GEMM **`5.4 -> 0.36 TFLOPS` (`15x`)**, even with Dynamic Caching. | Cap live matrix accumulator fragments `<= 16` per simdgroup. |
| **Threadgroup Memory Bank Conflicts (M4 Pro, `enceladus`)** | Power-of-two strides `16 / 32 / 64` cost **`3.0x / 5.1x / 5.35x`**. | Pad threadgroup rows by **`+16 B/row`** and prefer `simd_shuffle` (**`256 B/cycle/core`**, 2x discrete GPU width). |
| **ALU Throughput Ratios (`appleHw.md`, `colibriMetal.md`)** | `FP32` ~ `FP16` FMA (`128/core/cycle`); `INT32 mul` = `1/4` (`32/core/cycle`); **`DIV32`/`MOD32` = `50x` slower than FMA** (`106 G/s` vs `5,800 GFLOP/s`); 1-thread helper kernel (`r_top8`) = **`93x` slower** (ate 55% of CB). | Strength-reduce all integer `/` and `%`, use 16-bit indices where valid, and never emit 1-thread GPU helper kernels (use at least 1 simdgroup/row). |
| **`simd_shuffle` OOB Lane UB (M3 Max, `metal2vulkan`)** | `simd_shuffle(v, lane + 32)` does NOT return `0` or wrap cleanly -> yields `lane & !3` UB. | Always mask Wave64->Wave32 lane indices with `& 31`; lane `XOR 32` requires threadgroup cross-half exchange. |
| **`-Inf` / `+Inf` Vertex Culling Bug (macOS 27, `spirv2air`)** | Apple GPU fails to cull `-Inf` vertex `x/y` and partially draws `+Inf w` (`22/64` px). | Convert vertex `+/-Inf` `xyz` to quiet `NaN` (`positionInfToNan`) before clip-space export. |
| **Apple9 64-bit Atomics, `bfloat` & Fast-Math (`enceladus`)** | Apple9 macOS 27 compiles ONLY `void atomic_min/max_explicit` on `device atomic_ulong` (no `atomic_long`, no 64b CAS/fetch/add); `bfloat` fails `simd_shuffle*`/`simd_sum`; default `fast` math breaks `-INFINITY`. | Emulate 64b CAS/add via 32-bit paths, bitcast `bfloat` to `ushort` for shuffles, and set `MTLCompileOptions.mathMode = relaxed` or `#pragma METAL fp math_mode(safe)`. |
| **`simdgroup_async_copy` Banned (macOS 27, `enceladus`)** | `__asm("air.simdgroup_async_copy_2d.p3i8.p1i8")` rejected even under `#pragma METAL internals : enable`. | Never emit inline-asm `air.simdgroup_async_copy`; use direct device loads on Apple9/10 or standard threadgroup staging on Apple7/8. |

---

## 4. Direct In-Process AIR & 88-Byte `MTLB` Blueprint

### Reality Check: What Direct AIR Does (and Does NOT) Solve

- **What it eliminates:** 100% of textual MSL generation, Clang `newLibraryWithSource:` XPC overhead (`newLibraryWithData:` loads in `0.01-0.2 ms`), MSL parser/template OOMs (`MoltenVK #448`, `150 MB` iOS cap), and MSL-frontend-only bugs (`KK_WORKAROUND_15`).
- **What it does NOT eliminate:**
  1. **Out-of-process `MTLCompilerService` AGX backend compilation on cold PSOs:** Stock macOS 15-27 has no public raw AGX ISA loader. Unoptimized AIR still causes multi-second cold PSO stalls (`3Shain/dxmt` release notes): pre-backend LLVM/SSA optimization passes are mandatory, and only hardware-matched **`MTLBinaryArchive`** (`0.07 ms` load, `13 KB/kernel` in `enceladus`, `failOnBinaryArchiveMiss`) or Metal 4 **`MTL4Archive` / `MTL4PipelineDataSetSerializer`** skips AGX lowering across runs.
  2. **AGX backend errata & M4 Pro mesh regalloc crashes (`MacBox #41`):** `MacBox #41` (`llvm::RegAllocBase::allocatePhysRegs` `XPC_ERROR_CONNECTION_INTERRUPTED` on M4 Pro 128-group mesh+fragment PSOs) **already happened on MSC `.metallib` libraries**. Likewise, `KK_WORKAROUND_2` (`while(true)`), `WA3` (divergent ballot, fixed macOS 27 beta `26A5353q`), `WA18` (M3+ macOS 26 post-barrier stale reads), and `WA19` (M1/M2 indirect compute TG spill -> 0) live in the AGX backend and MUST still be guarded when emitting AIR.

### Exact 88-Byte `MTLB` Container Layout (`3Shain/dxmt 0060b56d` / `spirv2air`)

Little-endian packed 88-byte (`0x58`) header. Start with **one entry point per library** (verified portable across `DXMT` and `spirv2air`). Raw `.air` bitcode without an `MTLB` wrapper is rejected by `newLibraryWithData:error:`.

| Offset | Type | Field / Value (`DXMT 0060b56d`) |
| :---: | :--- | :--- |
| `0x00` | `4 B` | ASCII `"MTLB"` (`4D 54 4C 42`) |
| `0x04` | `u16` | Platform (`0x8001` macOS) |
| `0x06`, `0x08` | `u16`, `u16` | Container version (`2`, `7` for macOS 14/15; `2`, `8` for AIR 2.8 / macOS 26+) |
| `0x0A`, `0x0B` | `u8`, `u8` | File type (`0x00` executable), OS (`0x81` macOS) |
| `0x0C`, `0x0E` | `u16`, `u16` | Target OS major/minor (e.g. `14`/`4` or `15`/`0` or `26`/`0`) |
| `0x10` | `u64` | Total `.metallib` byte length |
| `0x18`, `0x20` | `u64`, `u64` | Function-list offset (`88`) and byte size (`F + 4`) |
| `0x28`, `0x30` | `u64`, `u64` | Public metadata offset (`100 + F`) and byte size |
| `0x38`, `0x40` | `u64`, `u64` | Private metadata offset and byte size |
| `0x48`, `0x50` | `u64`, `u64` | LLVM bitcode section offset and byte size |

Function-list tags (4-byte tag + `u16` len + payload): `NAME` (NUL-terminated symbol matching LLVM function), `TYPE` (`u8`: `0` vertex, `1` fragment, `2` kernel, `7` mesh, `8` object), `HASH` (32-byte SHA-256 of bitcode), `MDSZ` (`u64` bitcode byte length), `OFFT` (three `u64` relative offsets into public/private/bitcode sections), `VERS` (four `u16`: AIR maj/min, lang maj/min), and 4-byte `ENDT` (no length prefix).

### Verified AIR Metadata, Address Spaces & Intrinsics

```llvm
target triple = "air64_v28-apple-macosx26.0.0" ; use air64-apple-macosx15.0.0 / AIR 2.7 for macOS 15 baseline

; Metal Address Spaces (verified in DXMT air_signature.cpp & spirv2air):
;   addrspace(1) = device        addrspace(2) = constant
;   addrspace(3) = threadgroup   addrspace(6) = object_data payload
;   addrspace(7) = mesh handle

; Verified core subgroup & sync intrinsics (emit as `tail call`):
declare i64   @air.simd_ballot.i64(i1) nounwind convergent
declare i32   @air.simd_shuffle.u.i32(i32, i16) nounwind convergent ; mask lane & 31!
declare float @air.quad_shuffle.f32(float, i16) nounwind convergent
declare float @air.quad_shuffle_xor.f32(float, i16) nounwind convergent
; Device atomics: @air.atomic.global.* | Barriers: @air.simdgroup.barrier / @air.wg.barrier
; ROV / PixelInterlock lowers to [[raster_order_group(0)]] with zero extra instructions

!air.version          = !{!0} ; !{i32 2, i32 8, i32 0}
!air.language_version = !{!1} ; !{!"Metal", i32 4, i32 0, i32 0}
; Entry-point roots: !air.vertex / !air.fragment / !air.kernel / !air.object / !air.mesh
```

- **Anti-hallucination note (`NonUniformResourceIndex`):** Public AIR checkouts (`3Shain/dxmt`, `spirv2air`, `metal2vulkan`) contain **NO `@air.resource_index` intrinsic** and **NO literal `@air.simd_shuffle_xor`** in DXMT (`simd_shuffle` takes `lane_id ^ mask` directly). Non-uniform bindless descriptors use 64-bit resource/sampler heap argument buffers + waterfall scalarization (`broadcast_first` + `ballot`) or native bindless indexing.
- **Zero-LLVM writer (`xenios-jp/spirv2air`):** Extract **ONLY** its `141.2 KiB` backend (`airbc` `96.4 KiB` + `airkit` `33.2 KiB` + `metallib` `11.5 KiB`, 6 C++17 files) under your own IR; discard its `328.9 KiB` SPIR-V frontend (lacks 8/16/64-bit, matrices, `RWTexture`, barriers, wave ops & Mesh/RT). `InSnh-Gd/Garnet` also captured exact AIR 2.8 NAX signatures (`@__tensorops_impl_matmul2d_op_run_dv_*`).
- **Signing, OS versions & compiler threading:**
  - `newLibraryWithData:` treats in-memory `.metallib` `dispatch_data_t` as non-executable IR data -> **NO code signature or entitlement required** under Hardened Runtime / Library Validation (Library Validation applies only to Mach-O `.dylib` binaries like `libmetalirconverter`).
  - Metal rejects **newer** AIR than the host OS (`metal-tt` rejected macOS 27 AIR `2.9` when targeting 26.6 / AIR `2.8`, `nxnative` repro) -> emit minimum required AIR (`2.7` on macOS 15, `2.8` on macOS 26/27).
  - **Threading split:** Share **1 `MTL4Compiler` per `MTLDevice`** on macOS 26.5 (`KK_WORKAROUND_11` / `FB22683138`, fixed 27 beta 5), whereas for `libmetalirconverter` Apple documents **1 `IRCompiler` instance per worker thread**.

---

## 5. One-Hour Validation Protocol (4-Arm Shader Benchmark)

Before investing in a custom AIR backend, run a controlled 4-arm A/B on identical shader inputs, bindings, formats, and specialization state:
- **Arm A:** Current textual MSL path (plus separate A/B of scalar vs `vec4` `Mach9 #62` robustness).
- **Arm B:** Official `libmetalirconverter` (MSC) DXIL -> `.metallib`.
- **Arm C:** Custom in-process AIR (`DXMT airconv` or `airbc` 141 KiB writer) with pre-backend SSA cleanup.
- **Arm D:** Arm B or C backed by a warm `MTLBinaryArchive` / `MTL4Archive` (`failOnBinaryArchiveMiss`).

**Measure 5 independent intervals per shader key:** (1) guest translate, (2) emit/serialize, (3) `newLibrary*` + function lookup, (4) PSO creation/archive hit, (5) first GPU execution — plus lock waits, `MTLCompilerService` peak RAM, and XPC crashes. Validate emitted containers offline via `xcrun metal -validate`, `llvm-dis`, and `xcrun metallib --app-store-validate`. Promote custom AIR only if it achieves bit/visual parity AND cuts the stage that actually dominates your frame stalls (if cold PSO AGX lowering dominates, invest in warm binary archives and IR register reduction first).
