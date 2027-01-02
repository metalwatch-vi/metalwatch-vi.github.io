# AGX Wave64->SIMD32 Proofs, Raster Order Groups, Float Invariance & Apple7-10 Errata (M1-M6)

> **Blueprint `v1.3` · `Playbook v3.18` · `Schema 2.1` (Updated 2027-01-02):** Dedicated sibling blueprint to `shaders-air-agx.md` covering `Apple7`/`Apple8` TBDR Raster Order Groups (`[[raster_order_group(0)]]`), Split-Wave64-on-SIMD32 LDS/device-buffer race proofs (`VIvid`, `BareMetalVI #1239`, `HybridMac #184`), geometry-stage float invariance (`Hayt #41`), `Apple7`/`Apple8` coalesced bounds (`Hayt #43/#47`), device-verified AGX errata (`srt54558 #371/#372`), `POS_W_FLOAT` linear `W`, Apple10 `SampleGrad` bias (`BareMetalVI #1176/#1187/#1142`), AIR opaque-pointer & `MemoryPhi` fixes (`Mullion #792/#657/#788/#807`), plus v3.18 SRV-vs-UAV `!writes_uav` & TGSM loop ping-pong (`WinMac #923/#952`), Apple7-9 1-slice `MTLTextureType2DArray` shadow write drop (`ZverDVD #35`), null-texture `get_width()`/`get_height()` UB, and writable depth twins `mip > 0` (`BareMetalVI #1261/#1267`). Hardware specs are `apple_docs`/`guest_exact`; console traces are `mac_verified` (`FG=0`); `dttdrv/mullion` compiler results are `mac_verified_adjacent`. For base Wave64->Wave32 MSC flags, see **`shaders-air-agx.md`**; for binary archives, see **`air-mtlb-archives.md`**.

---

## 1. Eradicating `Apple7`/`Apple8` 64-Bit Atomic Spinlocks with TBDR Raster Order Groups (`HybridMac` `4.3-4.8x`)

### Why Software Spinlocks Deadlock or Crawl on M1/M2 (`Apple7`/`Apple8`)
`Apple7` (M1) lacks hardware 64-bit integer atomics entirely, and `Apple8` (M2) lacks hardware Compute Forward Progress (which starts strictly at `Apple11`/M6). When console shaders pack `(depth, payload)` into a 64-bit `image_atomic_umax` for order-independent foliage, hair, or glass compositing, emulating 64-bit atomic max with a per-pixel software CAS/spinlock loop triggers catastrophic SIMD lockstep livelocks and multi-millisecond stalls on TBDR hardware.

### TBDR Raster Order Group Replacement (`HybridMac 2026-12-28-5`, `291b057f`, `d4499329`, `50c54511`, `3fb01a4b`, `80644d66`)
Because Apple Silicon is a Tile-Based Deferred Renderer, fragment threads mapping to the same `(x, y)` pixel coordinate can be serialized in **hardware** by tagging the read-modify-write target buffer/texture argument with **`[[raster_order_group(0)]]`** (`MTLGPUFamilyApple4+`, supported across **every M1-M6 GPU** on both Metal 3 and Metal 4):

```metal
// Apple7/Apple8 spinlock-free 64-bit atomic max via TBDR Raster Order Group
fragment void fs_packed_depth_max(
    Varyings in [[stage_in]],
    device ulong *pixel_buf [[buffer(0), raster_order_group(0)]],
    constant Params &p [[buffer(1)]]
) {
    uint idx = uint(in.pos.y) * p.stride + uint(in.pos.x);
    ulong candidate = (ulong(as_type<uint>(in.pos.z)) << 32) | ulong(in.payload);
    // Hardware guarantees strict draw-order mutual exclusion per pixel coordinate:
    // ZERO spinlock, ZERO forward-progress hazard, ZERO corrupt pixels.
    ulong prev = pixel_buf[idx];
    if (candidate > prev) {
        pixel_buf[idx] = candidate;
    }
}
```

### Measured Impact & Mandatory Cache Hygiene (`mac_verified`, `HybridMac #66`)
| Platform / Workload | Software Spinlock | `[[raster_order_group(0)]]` | Speedup & Correctness |
| :--- | :---: | :---: | :--- |
| **Apple7 (M1)** multi-layer stress | `100 ms` GPU | **`21 ms` GPU** | **`4.76x` faster**, `0` corrupt pixels (Metal 3 & 4) |
| **Apple8 (A15/M2-class)** stress | `138 ms` GPU | **`32 ms` GPU** | **`4.31x` faster**, `0` corrupt pixels (Metal 3 & 4) |
| **M2 Max 32 GB live soak (`#66`)** | Spinlock hangs | **`16 min / 0 hangs`** | Verified live stability on Metal 3 & 4 |

**Critical Pipeline-Cache Rule:** Always include the synchronization mode (`ROG` vs `ATOMIC64`) in your shader translation and `MTLBinaryArchive` / `MTL4Archive` cache key! Mixing an `Apple7`/`Apple8` ROG-lowered shader into an `Apple9+` native `atomic_ulong` cache (or across Metal 3/4 targets when toggles change) silently breaks ordering or triggers cross-chip validation errors.

---

## 2. Split-Wave64-on-SIMD32 LDS Data Races & Proof-Gated Lowering (`VIvid #11/#15/#16/#17` vs `vodka-macos #65`)

### The Silent Half-Wave LDS Overwrite Race (`VIvid #11/#15/#16/#17`)
Console RDNA2 compute shaders assume a single **64-lane lockstep Wave64** where lanes `0..31` and `32..63` execute every instruction synchronously without needing a barrier between a read from Local Data Share (`LDS` / `threadgroup` memory) and a subsequent write to the same LDS address. When a translator splits one guest Wave64 into **two independent 32-lane AGX SIMDgroups** (half `0` and half `1`) executing concurrently inside one threadgroup:
- **Silent Data Race:** AGX half `0` can advance ahead of half `1` and **overwrite an LDS slot before half `1` finishes reading the prior value**, corrupting lighting, skinning, or BVH data with zero GPU faults.
- **5 Additional Silent Compute Miscompilations Found by Fuzzing (`VIvid`, commits `aa0f77d2`, `a718e0d0`, `7421ea40`, `d941370b`, `feacc902`):** Differential lane-by-lane fuzzing caught five subtle Wave64->SIMD32 compute divergences (cross-half `EXEC` mask propagation, lane-permute / `ds_bpermute` boundary lanes `31 <-> 32`, ballot/reduction cross-half visibility, inactive-lane `v_writelane` clobbers, and implicit wave-lockstep LDS aliasing).

### Two Complementary Engineering Laws
1. **Proof-Gated Lockstep Fallback (`VIvid structure/proof.rs`):**
   - Never assume Wave32-split lowering is safe for arbitrary RDNA2 compute shaders.
   - Insert an explicit `threadgroup_barrier(mem_flags::mem_threadgroup)` wherever a Wave64 half can write LDS potentially read by the peer half without an intervening guest `s_barrier`.
   - Gate fast native SIMD32 lowering behind a static IR soundness prover (`structure/proof.rs`): if a shader uses cross-half lane shuffles, unguarded wave-lockstep LDS reuse, or unproven divergent `EXEC` masks, automatically fall back to the **lockstep-emulated Wave64** path (zero silent corruption).
2. **Allowlisted Native Wave32 + Commutative Barrier Elision (`vodka-macos #65`, M5):**
   - Where profiling isolates a hot subset of shaders whose IR is proven Wave32-safe (no cross-32-lane dependency), an explicit allowlist (`vodka-macos #65`: **27 verified shaders** on M5) can apply local Wave32 lowering and elide redundant barriers around strictly **commutative** LDS reductions without risking global corruption across the remaining thousands of shaders.

---

## 3. Geometry-Stage Float Invariance (`Hayt #41`, `67331dc3`)

### Two Independent Causes of Moving Black Skinned-Mesh Blotches (`Apple7-10`)
Depth-prepass vs color-pass Z-fighting (manifesting as moving black blotches on animated skinned meshes across `Apple7-10` in `Hayt #41`, merged `67331dc3`) is triggered independently by **either** of two compiler optimizations when applied to geometry stages:
1. **Folding Two-Rounding `v_mac`/`v_mad` into Single-Rounding `fmad`:** RDNA2 `v_mac_f32`/`v_mad_f32` (and split DXIL `mul` + `add`) performs two FP32 roundings. Folding into fused single-rounding `fma()` alters the final bit of `clip.z` whenever the depth-prepass shader and color-pass shader emit slightly different algebraic trees.
2. **Emitting LLVM `0xf8` Fast-Math Flags (`nsz | arcp | contract | afn | reassoc`) in Geometry Stages:** Even when explicit `fma` folding is disabled, attaching fast-math flags (`0xf8`) to `Vertex`, `Mesh`, `Object`, or fused `Hull/Domain/Geometry` IR lets the AGX backend reassociate matrix-vector multiplies differently between depth-only and full-shading pipelines.

### Mandatory Invariance Rule (`Hayt #41` + `Mullion #730`)
- **Geometry Stages (`Vertex`, `Object`, `Mesh`, fused geometry):** **FORBID** `v_mac`/`v_mad -> fmad` folding AND **FORBID** LLVM `0xf8` fast-math (`nsz|arcp|contract|afn|reassoc`); emit explicit `[[position, invariant]]` and set `MTLRenderPipelineDescriptor.preserveInvariance = YES` (matching `Mullion #730`, `metal4-sync-compute-tbdr.md`).
- **Fragment & Compute Stages Only:** Restrict `fmad` contraction and `0xf8` fast-math strictly to `Fragment` and `Compute` pipelines where depth-buffer bit-identity is not required (subject to the signed-zero `FMin`/`FMax` rule in Section 5 below).

---

## 4. `Apple7`/`Apple8` Coalesced Bounds Checks vs Fragment CFG Bailout (`Hayt #43/#47`, `141aa23`)

### Failure Mode: `275` Refused Render Pipelines on M1 Max (`METAL_BOUNDS=1`)
In `Hayt #43/#47` (commit `141aa23`), enabling software buffer bounds checking (`METAL_BOUNDS=1`) on `Apple7`/`Apple8` emitted a separate `if (in_bounds)` **branch diamond per scalar lane** of every heap `rawBufferLoad` (e.g., 4 nested/sequential branch diamonds for one `float4` load). That exploded fragment basic-block counts past a legacy compiler bailout threshold (`frag_blocks_gt_700`):
- **Live Symptom:** **`275` refused render pipelines on M1 Max** (missing surfaces / broken materials) and **`2,550` offline compilation rejects** across the shader corpus.

### Fix (`141aa23`)
1. **Coalesce Bounds Checks Per Vector Load:** Check `byte_offset + vec_byte_size <= buffer_byte_len` **once per aligned vector load** (emitting a single clamp/branch or `select`, only falling back to scalar lane checks when a load can straddle the buffer tail).
2. **Drop Dead Legacy Block-Count Bailout:** Remove obsolete `frag_blocks_gt_700` rejection gates once vector bounds coalescing restores compact CFGs.
- **Measured Result:** Offline fragment pipeline rejects fell from **`2,550 -> 0`** and live M1 Max render-pipeline refusals dropped from **`275 -> 0`**.

---

## 5. Device-Verified AGX FP32 Denormals, Signed-Zero `FMin/FMax`, Apple9 Page-Crossing Loads & `SOFFSET` (`srt54558 #371/#372` + `1ccdf8a8` + `808ef1b0`)

### 5.1 AGX FP32 Denormal & Signed-Zero Suite (`7` Tests, `74` Programs, `~1.7M` Inputs)
Running a device-verified probe suite across Apple Silicon (`srt54558 #371/#372`) disproved two widely repeated assumptions about AGX FP32 denormal flushing:
- **Two Flush Premises Fail on AGX:** Do NOT assume AGX uniformly flushes all subnormal inputs/outputs identically to RDNA2 `DENORM_FLUSH` across every ALU opcode; two flush assumptions failed directly on silicon (note: native IEEE FP32 denormal preservation without software emulation arrives strictly on `Apple11`/M6).
- **Default Fast-Math `FMin`/`FMax` Signed-Zero Flip:** Under default MSL fast-math, `fmax(+0.0f, -0.0f) + (-0.0f)` can flip the sign of zero (`-0.0f` vs `+0.0f`), breaking downstream sign-bit (`as_type<uint>(x) >> 31`) and octahedral normal-encoding math.
  - **Fix:** Preserve explicit signed-zero fixups around `FMin`/`FMax` (or compile affected ops with `[[precise]]` / non-fast-math) **unless** static range analysis proves the operands are strictly `>= +0.0f`.

### 5.2 `Apple9` (M4 Pro) Page-Crossing 4-Dword Load Tail Corruption (`1ccdf8a8`)
- **Hardware Erratum (`mac_verified`, M4 Pro):** Issuing an aligned **4-dword (`16-byte`) vector load starting `8 bytes` before the end of a mapped page** (so dwords `0..1` are in-bounds and dwords `2..3` cross an unmapped page boundary) does NOT fault or zero-fill the tail on `Apple9`: hardware **returns dwords `0..1` duplicated into the OOB tail slots `2..3`**!
- **Workaround (`1ccdf8a8`):** Whenever a raw buffer/constant vector load cannot be statically proven not to cross a `16 KiB` page boundary (or buffer allocation tail), **split the vector load into scalar 32-bit dword loads** with per-dword bounds guards so OOB lanes deterministically yield `0`.

### 5.3 Raw Constant-Table `SOFFSET` Bounds Omission (`808ef1b0`)
- **Bug:** Raw RDNA2 `s_buffer_load` / `buffer_load` descriptors encode both an immediate/VGPR `offset` AND an SGPR `SOFFSET` byte offset. Bounds checks that tested only `offset + 4 > NUM_RECORDS` missed out-of-bounds accesses when `SOFFSET != 0`.
- **Fix (`808ef1b0`):** Always evaluate raw constant/buffer table bounds against the **combined byte offset**: `offset + soffset + access_bytes > NUM_RECORDS` (using 64-bit or saturating unsigned arithmetic to prevent 32-bit wrap-around).

---

## 6. `POS_W_FLOAT` Linear `W`, 64 KiB Compute Page-Table Views & Apple10 `SampleGrad` Bias (`BareMetalVI #1176/#1187/#1142`)

### 6.1 `POS_W_FLOAT` (`SPI_PS_INPUT_ADDR` Bit 11) Expects Linear `W`, NOT `1/W` (`BareMetalVI #1176`, Merged `1d9d1ae5`)
- **Correctness Law (`mac_verified`, `v15 main`):** On console RDNA2 hardware, `SPI_PS_INPUT_ADDR` bit 11 (`POS_W_FLOAT`) supplies pixel shaders with **linear view-space `W` (`1.0 / position.w` in MSL, since Metal `[[position]].w` is `1/W`)**, NOT reciprocal `1/W`.
- **Corpus Audit (`BareMetalVI #1176`):** Out of **`12,056` pixel shaders**, **`4,541`** consume `POS_W_FLOAT`: **`4,538` expect linear `W`** and **`0` use `1/W` alone**. Passing raw Metal `[[position]].w` (`1/W`) caused terrain and sand textures to slide dramatically during camera rotation.
- **Fix & Perf Note:** Emit `1.0f / in.pos.w` when lifting `POS_W_FLOAT`. This is a pure correctness law (`FG=0` FPS overlaps baseline within noise).

### 6.2 Compute Root Views Must Resolve via 64 KiB Guest Page Table (`BareMetalVI #1187`, Merged `5e85a7bb`)
- **Bug:** Assuming compute root buffer views occupy contiguous host virtual memory fails whenever guest physical pages span non-contiguous `64 KiB` allocations, silently reading/writing wrong memory across **`92` compute shaders**.
- **Fix (`5e85a7bb`):** Route compute shader root views through the **same `64 KiB` guest page-table translation** used by graphics shaders.
- **Performance Trade-Off to Budget For:** Resolving through the dynamic page table disables static compile-time byte-range narrowing for those views, requiring **conservative extra compute barriers** until dynamic range tracking is added.

### 6.3 `Apple10` (M5 Pro) `SampleGrad` Drops Fractional Sampler `LOD` Bias (`BareMetalVI #1142`, Open Repro)
- **Erratum (`mac_verified` repro on M5 Pro, `Apple10`):** Under `Apple10` Metal, texture sampling with explicit gradients (`sample(..., gradient2d(dx, dy))`) paired with a sampler object carrying a fractional LOD bias (e.g., **`-0.75`**) **silently drops the fractional bias**, sampling **`mip 2.0` instead of `mip 1.25`**.
- **Workaround:** Fold non-zero sampler `lodBias` explicitly into the shader gradient inputs (`dx *= exp2(lodBias); dy *= exp2(lodBias);`) or pass an explicit `bias()` modifier where legal (paired with `LOD_BIAS_SEC` rules in `shaders-air-agx.md`), and gate verification on `Apple10` (M5) hardware.

---

## 7. AIR Opaque-Pointer Ray-Query Types, `MemoryPhi` Barriers, M1 Tessellation & Indirect Indexing (`Mullion #792/#657/#788/#807`)

### 7.1 Preserve AIR Ray-Query & Acceleration-Structure Pointee Types Under LLVM Opaque Pointers (`Mullion #792`, Merged `81ff5af6`)
- **Hidden Compiler Masking Bug:** Under modern LLVM opaque pointers (`ptr`), emitting generic untyped `ptr` signatures for Metal AIR ray-query (`%struct._ray_query`) and acceleration-structure (`%struct._acceleration_structure`) handles caused **`9 / 9` `metal-opt` rejects** and **`134` invalid Metal scene binding errors per run** - yet `85,770 / 457,600` exact ray hits silently masked the broken bindings in casual visual spot-checks!
- **Fix (`81ff5af6`):** Preserve explicit typed AIR pointee metadata / typed wrapper declarations for ray-query and acceleration-structure parameters across LLVM opaque-pointer passes so `metal-opt` and Metal 3/4 runtime validation accept `100%` of ray pipelines with `0` scene binding errors.

### 7.2 Traverse `MemoryPhi` Nodes So Conditional Workgroup Barriers Preserve Implicit SIMD Barriers (`Mullion #657` / `#689`, Merged, `AIRCONV_VERSION=185`)
- **Bug:** DXIL/HLSL wave-implicit synchronization relies on control-flow convergence analysis to detect whether a conditional workgroup barrier could execute across memory-dependent paths. Stopping SSA def-use traversal before LLVM `MemoryPhi` nodes dropped required implicit `simdgroup_barrier` emissions in **`36 / 969` shaders**.
- **Fix (`#689`, `AIRCONV_VERSION=185`):** Traverse `MemoryPhi` incoming edges during barrier-necessity analysis (fixing **`3/6 -> 6/6`** verification tests on both **LLVM 15 and LLVM 23**). Bump the shader cache version (`AIRCONV_VERSION=185`) so stale cached archives recompile cleanly.

### 7.3 `Apple7` (M1 Pro) Mesh Tessellation Border/Interior Parity & Dynamic Local-Array Elimination (`Mullion #788`, Open PR)
- **Regression Analysis:** Splitting border vs interior tessellation point placement and indexing dynamic local arrays (`thread` address-space arrays indexed by runtime variables -> AGX scratch-memory spill!) caused a **`10.9% - 12.9%` GPU regression** in `#747` on M1 Pro (`Apple7`).
- **Fix (`Mullion #788`):** Unify border and interior mesh-tessellation point placement into one branch-free formula and eliminate dynamic indexing into `thread`-local arrays (keeping coordinates in registers / SIMD shuffles), reclaiming **`-10.9% to -12.9%` GPU time** vs `#747` on M1 Pro.

### 7.4 One Indirect Slot Per Indexed Draw & Shader-Fetched Cross-View Indices (`Mullion #807`, Merged `b8240ebe`)
- **Rule:** When lowering indexed indirect draws into Metal indirect command encoding, maintain **strictly 1 indirect command slot per indexed draw** and **shader-fetch indices across index-buffer view boundaries** rather than splitting draws or risking out-of-view index-buffer clamping mismatches.

---

## 8. Dynamic Load Vectorization, Selective Bounds & `Hayt #44` M5 Pro Ablation (`FDS #23`, `Hayt #44`)

### 8.1 `FDS #23` (`524e73e` + `v1.0.5`, `mac_verified` `FG=0`)
- **Wide Dynamic Buffer Vectorization + RO/UAV Decoupling + Nested `typed_fuse`:** Vectorizing consecutive dynamic buffer loads, decoupling `read_only_buffers` hazard tracking from texture-only UAV writes (preventing false buffer barriers on pure texture stores), and enabling nested `typed_fuse` lifted native M4 Max performance **`+2.1% to +3.1%` FPS** (**`-0.51 to -0.84 ms` GPU p50**).
- **Selective Particle/Lighting Bounds Retention:** Retaining software bounds checks selectively on dynamic particle and lighting compute passes eliminated **M5/M6 GPU crashes and green flashes at `0` FPS cost** (confirming the same selective-bounds economics seen in `WinMac #685`).

### 8.2 `Hayt #44` M5 Pro `FG=0` Ablation: Where the Real Native FPS Lives
Controlled native (`FG=0`) ablation on **M5 Pro** (`Hayt #44`) quantified the true load-bearing optimizations:

| Ablation Arm (`Hayt #44`, M5 Pro, `FG=0`) | Mean Native FPS | Delta vs Full Stack | Engineering Takeaway |
| :--- | :---: | :---: | :--- |
| Full stack (compute-barrier/RT skip+coalesce + HW RT) | **`37.2 FPS`** | Baseline | Reference |
| Disable HW ray queries (keep barrier/RT coalesce) | `33.3 FPS` | **`-3.9 FPS` (`-10.5%`)** | HW RT queries provide clean ~10.5% uplift on Apple10 |
| Disable compute-barrier & RT skip/coalesce | `26.5 FPS` | **`-10.7 FPS` (`-28.8%`)** | Redundant compute barriers & uncoalesced RT work dominate GPU cost |

- **Measurement Caveat (`Hayt #44`):** The isolated runtime overhead delta between **Mast vs Wine** was **not** separated in this ablation and remains an open unmeasured comparison - never attribute the full `37.2 FPS` figure to the host layer alone without a matched-renderer ABBA.

---

## 9. 1-Hour Validation Protocol (`Apple7` M1 + `Apple9` M4 + `Apple10` M5)

1. **ROG vs Spinlock & Cache-Key Isolation (15 min, `Apple7`/`Apple8`):** Stress multi-layer 64-bit packed depth max on M1/M2 comparing spinlock vs `[[raster_order_group(0)]]`; assert `0` corrupt pixels, `>= 4x` GPU reduction, and distinct `ROG` vs `ATOMIC64` archive keys.
2. **Wave64->SIMD32 Differential Fuzz + Float Invariance (15 min):** Run lane-by-lane Wave64 vs SIMD32 fuzz suite over LDS-heavy compute shaders (`0` silent divergences with `proof.rs` fallback); inspect depth-prepass vs color-pass skinned meshes with geometry `fmad` & `0xf8` disabled (`0` black blotches).
3. **AGX Hardware Errata Probe (`srt54558` + `BareMetalVI #1142`, 15 min):** Verify signed-zero `fmax(+0.0, -0.0) + (-0.0)`, `Apple9` 4-dword load at `page_end - 8 B` (scalar split returns `0`, never duplicated dwords `0..1`), `offset + soffset + 4 > NUM_RECORDS`, `POS_W_FLOAT` linear `W`, and `Apple10` `SampleGrad` `-0.75` bias (`mip 1.25`, not `2.0`).
4. **AIR Compiler & `FG=0` Ablation Gate (15 min):** Run `metal-opt` + Metal Validation over opaque-pointer ray-query shaders (`0` binding errors), LLVM `MemoryPhi` conditional-barrier unit tests (`6/6`), and warm `FG=0` ABBA on vector-load coalescing + compute-barrier skipping.

---

## 10. v3.16 Wave64 Device-Buffer Races, Apple9 Native `lodBias`, Direct-AIR ROG L1 Fences, Compiler Crashes & ARM64 `decRef()`

- **Wave64 -> `2x SIMD32` Ordinary Device-Buffer Coherence Race & Half-Tile Depth Reduction (`BareMetalVI #1239` + `Silica 51d33202`, `mac_verified`):**
  - When lowering a Wave64 compute shader to two SIMD32 halves (`2x SIMD32`), ordinary `device` buffer writes from one half are **NOT** made visible to the other half by threadgroup barriers alone: under GPU load, **`989 - 3,612 / 10,240`** elements corrupted across halves. Emitting a **convergent `device + threadgroup` memory barrier** (`mem_flags::mem_device | mem_flags::mem_threadgroup`) eliminated corruption completely (**`0 / 10,240`**).
  - Separately (`Silica 51d33202`), uncoupled half-tile depth reduction across SIMD32 halves caused roof/depth artifacts until both halves reduced coherently.
- **Apple9 Native `MTLSamplerDescriptor.lodBias` (`S4.6`, macOS 26+, `Hayt #66`, merged `v0.2.0`, `mac_verified`):** Enabling native hardware `MTLSamplerDescriptor.lodBias` (`S4.6` fixed-point) on `Apple9` (macOS 26+) lifted M4 Max `FG=0` ABBA native speed **`36.99 -> 38.46` median (`+4.0%`)**, **`36.81 -> 38.53` avg (`+4.7%`)**, cut `cpu_gap` **`1.45 -> 0.15 ms`**, and reduced max frame time **`46.6 -> 42.1 ms`** (keep software shader fallback on `Apple7`/`Apple8` where `lodBias` is unsupported/ignored).
- **`CreateSamplerX` `words[11]/[12]` `f32` Primary + Secondary LOD Bias (`Hayt #80`, merged `v0.2.0`, `guest_exact` / `mac_verified`):** In the extended sampler descriptor (`CreateSamplerX`), **`words[11]` and `words[12]` are IEEE-754 `f32` primary and secondary LOD biases** - distinct from the compact 4-word hardware sampler descriptor's 6-bit fixed-point LOD bias field. Decoding `words[12]` as 6-bit fixed-point corrupts secondary mip selection.
- **Direct-AIR 2.7 TBDR ROG Texture-L1 Fence Invariant (`Hayt #81`, merged `v0.2.0`, upstream-observed AGX behavior):** Under Direct-AIR 2.7 `[[raster_order_group(0)]]` emission on `Apple7`/`Apple8`, upstream testing observed that **`air.atomic.fence` does NOT flush the AGX texture L1 cache**; shaders must emit **`air.fence_texture_2d` BOTH before reads AND after writes** to keep coherent texture read-modify-write visibility across overlapping fragments. *(Epistemic note: documented as upstream-observed AGX hardware/compiler behavior verified in `Hayt #81`, not a public Apple specification guarantee.)*
- **`MTLCompilerService` Crash in `DominatorTreeBase::eraseNode` (`Hayt #71`, `mac_verified` Compiler Erratum):** Combining **`BOUNDS=1 + clean::JOIN + clean::NEED`** crashes `MTLCompilerService` inside `DominatorTreeBase::eraseNode` even when the emitted LLVM/AIR bitcode passes LLVM IR verification. **Workaround:** Clear `clean::JOIN` prior to AIR emission when `BOUNDS=1` and `clean::NEED` are active.
- **`aarch64` Reference-Counted `decRef()` Release-Only UAF (`dttdrv/mullion #826`, merged, `mac_verified_adjacent`):** On weak-memory Apple Silicon (`aarch64`), decrementing an intrusive refcount with `memory_order_release` alone lets prior reads/writes reorder past destruction (`delete this`), causing intermittent UAF crashes. **Fix:** Inside the `old_count == 1` branch, always issue **`std::atomic_thread_fence(std::memory_order_acquire)`** (or `acq_rel` on the decrement) strictly before `delete this`.

## 11. v3.17 Fragment Helper-Lane Masking, `texturecube_array` Zero-Read, Replace-Blend Fast Math, Paired LDS Atomics & Pre-Apple9 Errata

- **Fragment `air.simd_*` Helper-Thread Leak (`Hayt #123`, `39b795cc`, merged, fixes `#44`, MSL §6.10.2 vs DXIL SM 6.0-6.7, `mac_verified`):**
  - **Specification Asymmetry (`apple_docs` + `guest_exact`):** Per **MSL §6.10.2**, Apple Silicon fragment helper lanes (spawned to complete `2x2` derivative quads) **participate in `air.simd_*` wave operations**, whereas **DXIL SM 6.0-6.7** excludes helper lanes unless `WaveOpsIncludeHelperLanes` is explicitly declared. Unmasked helper lanes leak invalid clustered-lighting parameters into active pixels, producing HDR fireflies.
  - **Exact `air.simd_is_helper_thread()` Masking Contract:**

| Wave Op Category | Helper-Safe Lowering (`is_h = air.simd_is_helper_thread()`) | Notes |
| :--- | :--- | :--- |
| `WaveActiveBallot(p)` | `air.simd_ballot(p && !is_h)` | Zeroes helper lane bits cleanly |
| `WaveReadLaneFirst(v)` | `lane = ctz(ballot(!is_h)); simd_shuffle(v, lane)` | Never use raw `simd_broadcast_first(v)` |
| Reductions (`min/max/add/mul/and/or/xor`) | Select neutral identity (`+inf/-inf/0/1/~0/0/0`) when `is_h` | Prevents NaN/garbage poisoning wave sum/min/max |
| Quad & derivative ops (`quad_*`, `dfdx/dfdy`, implicit-LOD `sample`) | **DO NOT MASK** | Must preserve active `2x2` helper lanes |

  - **Measured Impact:** M5 16 GB HDR fireflies **`11/16 -> 0/15` frames**; M4 Max warm `FG=0` ABBA **`-0.48 FPS` (`-1.29%`)** -> **mandatory correctness fix, NOT free FPS**.
- **`texturecube_array` vs `texture2d_array` Silent Zero-Read (`WinMac #699`, `57c102c`, merged, `mac_verified`):** Binding an `MTLTextureTypeCubeArray` resource to a shader declaring `texture2d_array` silently returns **`0`** on **Apple10 M5 Pro macOS 27.3** with zero Metal validation error. Matching the shader view type (`texturecube_array` or 2D-array texture view) recovered **`0/32 -> 32/32`** in guest tests and **`0/120 -> 120/120`** in bare Metal repros.
- **Optional `(ONE, ZERO)` FP Replace-Blend Fast-Math Unlock (`dttdrv/mullion #830`, `6c123a8`, merged, D3D11.3 §17.5, `mac_verified_adjacent`):** Pure-replace floating-point blends (`src=ONE, dst=ZERO`, no dual-source/alpha-to-coverage feedback) can opt out of forced IEEE-exact `MTLMathMode.safe` and retain **`MTLMathMode.fast`**, lifting M2 Pro **`47.9 -> 54.3` Avg FPS (`+13.4%`)** and cutting isolated 6-layer GPU time **`2.81 -> 0.50 ms` (`-82.2%`)**. Keep IEEE-exact as default and include the fast-math opt-out bit in the PSO/archive cache key.
- **Paired-Form LDS-Atomic Loop Escape (`BareMetalVI #1252/#1253`, `mac_verified`) + Apple11 Forward-Progress Frontier (`apple_docs`, Oct 2026):**
  - Admitting self-terminating counted / CAS-retry threadgroup (LDS) atomic loops that contain **no `global_store`** avoids full worst-case wave-serialization fallback, cutting barriers **`132 -> 5` (`-96.2%`)**, DXIL instructions **`5,826 -> 2,979` (`-48.9%`)**, synthetic microbench **`7.0x - 11.8x`**, and M4 Pro kernel time **`1.36 -> 0.19 ms` (`-86.0%`)**.
  - **Apple7-10 Safety Guard:** Still forbid intra-SIMD32 cross-lane spinlocks and guard against ABA races on Apple7-10 (no SIMD-group forward-progress guarantee).
  - **Apple11 R&D Frontier (`apple_docs`, Oct 2026 Metal 4 Feature Set Tables):** Apple11 (M6) adds **`MTL4ComputePipelineDescriptor.forwardProgressUsage = .simdGroupParallel`** alongside native **FP32 denormals**; treat strictly as an **Apple11-gated R&D frontier** (`MTLGPUFamilyApple11`), never enabled on M1-M5.
- **Pre-Apple9 Hardware Errata (`dttdrv/mullion #755`, `#757`, merged, `mac_verified_adjacent`):**
  - **M1/M2 Sparse Depth Comparison Residency (`#755`):** Hardware depth comparison sampling against sparse unmapped tiles misbehaves on Apple7/Apple8; adding a software residency guard cut M1 Pro failures **`104/160 -> 0`**.
  - **M1 Pro Clear-Only (`>= 16x16`) Post-Clear Timestamp Drop (`#757`):** Clear-only render passes `>= 16x16` drop post-clear GPU timestamps on M1 Pro (`80/96` corrupted, bogus **`223,125,448 ms`** span); replacing/flushing via a standalone blit behind a queue barrier fixed drops **`80/96 -> 0/96`** (**`0.596 ms`**).

---

## 12. v3.18 SRV-vs-UAV Barrier Soundness, Wave64 Particle Split-Half Hang, Apple7-9 Shadow Slice Drops & Unbound Texture UB

### 12.1 SRV-vs-UAV Aliasing Soundness Gate (`!writes_uav`) & 32 KiB TGSM-Tiered Loop Ping-Pong (`WinMac #923/#952`)
- **Opt-In Uniform-Branch Barrier Removal (`WINMAC_MEET_UNIFORM=1`, `opt/same.rs` & `opt/meet.rs`):** Fixed-point uniformity analysis can elide lockstep branch barriers ONLY when every handle contributing to the branch condition passes **`is_readonly_handle`**: `dx.op.annotateHandle` properties dword bit `0x1000 == 0` (non-UAV) AND **`!writes_uav`** (cannot alias any store-by-address write).
- **32 KiB TGSM-Tiered Loop Ping-Pong (`WINMAC_MEET_PINGPONG=1`):** Eliminates the post-load barrier of self-exposed loop hand-overs by double-buffering group-shared slots on a 1-bit execution parity, gated so doubled allocations never drop Apple Silicon's `32 KiB` threadgroup occupancy tier (`tgsm_occupancy_tier(bytes) = min(32768 / bytes, 8)`).
- **Measured Offline Probe (Apple9 M3 Pro, bit-exact):** Threadgroup barriers fell **`268 -> 200 (-25.4%)`** (`MEET_UNIFORM`) **`-> 167 (-37.7%)`** (`+ MEET_PINGPONG`) and wave ballots **`237 -> 153 (-35.4%)`** (strictly off by default, keyed in shader cache).

### 12.2 Wave64 -> `2x AGX SIMD32` Split-Half Sync Failure in Prefix-Sum / Particle Allocators (`HybridMac #184`, `mac_verified`)
- **Failure Mechanism:** Console particle-budget compute shaders assume 64 lockstep Wave64 threads summing per-effect particle demands and clamping against a fixed pool. Lowering to `2x` independent AGX SIMD32 halves without cross-half synchronization lets one half read unclamped counts before the other half finishes summing, dispatching **`44x` more particles than buffer capacity -> `6.2 s` GPU hang (`code 97`) and BIF0 read faults (`0x80`) EVEN WITH `WINMAC_METAL_BOUNDS=1` active** (bounds checks cannot detect semantically corrupted particle counts!).
- **Mandatory Barrier Law (`apple_docs` + `HybridMac #184`):**
  1. Emit **`threadgroup_barrier(mem_flags::mem_device)`** (or `mem_device | mem_threadgroup`), **NOT just `mem_threadgroup`**, because particle allocator counts and slots live in `device`/UAV buffers!
  2. **Uniform Encounter Rule:** Every thread in the threadgroup MUST encounter the `threadgroup_barrier` uniformly (never place the barrier inside a half-divergent branch, which causes undefined execution / AGX deadlock).

### 12.3 `Apple7-9` Silent Write Drop on Flat `MTLTextureType2D` vs 1-Slice `MTLTextureType2DArray` (`ZverDVD #35`, `bc7561e`, `HybridMac 1779c45`)
- **Silicon Split (Masked on Apple10!):** Copying 1-slice 16-bit lamp shadow maps using a texture-array compute shader through a flat `MTLTextureType2D` writable color twin **silently drops writes with zero Metal error on `Apple7-9` (M1-M4)** because Apple's compiler generates incompatible descriptor code paths before `Apple10` (M5 masks the mismatch!).
- **Measured Fix (`ZverDVD #35` merged `bc7561e`, M2 Max `Apple8`):** Typing 1-slice shadow writable twins as 1-slice `MTLTextureType2DArray` (`VICTORY_SHADOW_SLICE_ARRAY=1`) cut road-light flicker jumps **`5.9% -> 0.9%`** (highway **`7.9% -> 1.5%`**), paired with `VICTORY_METAL_BG_WAIT_REWRITTEN=1` (cut opening-video stalls **`424/544 -> 1/274`**) and `VICTORY_SHADOW_TYPED_REFRESH` (car-lamp dropouts **`29% -> 0%`**).

### 12.4 Null/Unbound Texture `get_width()`/`get_height()` UB & Writable Depth Twins `mip > 0` (`BareMetalVI #1261/#1267`, MSL Spec)
- **Unbound Texture Query UB (`BareMetalVI #1261`, `apple_docs` MSL Spec):** Calling `get_width()` or `get_height()` on a null/unbound texture handle in MSL is **undefined behavior** (observed returning **`1x1`** on `Apple10` rather than `0x0`, corrupting dimension-guarded shaders!). Always guard null/unbound slots explicitly by testing **resource-ID words** or MSL **`is_null_texture()`** before calling dimension queries.
- **Writable Depth Twins `mip > 0` (`BareMetalVI #1267`, `mac_verified`):** When mirroring depth textures via writable color twins, create and synchronize views for **`mip > 0`** levels explicitly rather than hardcoding mip level `0` only.
