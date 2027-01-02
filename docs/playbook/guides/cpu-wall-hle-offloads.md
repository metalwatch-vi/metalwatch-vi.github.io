# Breaking the CPU Wall: Lock-Free Recording, GPU Bindless Descriptors & HLE Offloads

> **Blueprint `v1.12` · `Playbook v3.18` · `Schema 2.1` (Updated 2026-12-31):** Metal 3/4 (`MTLParallelRenderCommandEncoder`, `MTL4CommandAllocator`, `MTL4ArgumentTable`, `MTLResidencySet`), MSC (`IRDescriptorTableEntry`), `VideoToolbox`/`IOSurface`, `os_sync_wait_on_address`, XNU `TASK_OVERRIDE_QOS_POLICY`, AMD PAL `addrlib` GFX10, and D3D12/IOCP/Fiber contracts are `apple_docs`/`guest_exact`. Console behavior comes from `mac_verified` traces (`BareMetalVI #8/#1001/#1008/#1017/#1019/#1023/#1075/#1082/#1087/#1088/8e1e47f`, `ForjaVI #14`, `0xjohnny #123`, `srt54558 #13/#66/#91/#109/#158/#159/#223/#315/#317/#332/#389`, `WinMac d9749ae/1f59afa/#15/#18/#20/#33/#38/#56/#78/#136/#172/#600/#627/#630`, `MacBox #55/#114`, `neonframes`, `rustory-vi 6dc5e48`, `florida-driving-sim v0.1.1`, `vodka-macos 11ad162`, `vodka 88d765f/bc10254/ad61e45`). Adjacent evidence (`mac_verified_adjacent`) names its workload (`AnyPS5-ARM #254/#3475`, `dttdrv/mullion #513/#518/#540-#543/#654`, `DXMT`, `KosmicKrisp`, `MoltenVK`). Unmeasured scaling curves, `BareMetalVI #1084`, and `WinMac #20` coalescing remain `hypothesis`.

## 1. Breaking the Global Lock (`hold_sync` / `TITLE`): Wait-Free VA Registry & Parallel Recording

### Fix Global Re-Scan Triggers, DVFS P-Core Floor & Watch/Lock Overhead Before Parallelizing (`mac_verified`)
D3D12 engines record `ID3D12GraphicsCommandList` objects concurrently across 4-8 threads, yet Mac translation layers often serialize onto one global mutex (`hold_sync` / `TITLE`: **`57 ms`** `hold_sync` + `32 ms` `hold_submit` in `BareMetalVI #1001`, M1 Max macOS 27.3; **`217.5 -> 82.8 ms`** after fixing sticky `any_evicted()` global scans in `BareMetalVI #1008`, M1 16 GB; see `tbdr-pass-fusion.md`). Before adding multi-threaded encoding, eliminate these measured CPU bottlenecks:
1. **Self-targeted XNU `TASK_OVERRIDE_QOS_POLICY` & Startup-Only `IDLE` Clamp (`0xjohnny #123`, `srt54558 #315/#317`):** GPU-bound waits pin Apple Silicon P-clusters at the ~1800 MHz DVFS floor (100% residency on M4 Max 36 GB, `enc_cpu` 19.7-21 ms). Calling self-targeting `task_policy_set(mach_task_self(), TASK_OVERRIDE_QOS_POLICY, &qosinfo, TASK_QOS_POLICY_COUNT)` with `LATENCY_QOS_TIER_0` / `THROUGHPUT_QOS_TIER_0` (NO root required, unlike external `sudo taskpolicy -p <pid>`) restores 3587-4117 MHz, slashing **`enc_cpu` `21 -> 5.85 ms` (`-72%`)**, `detile` `5.95 -> 1-2 ms`, and descriptor ranges `1.11 -> 0.32 us` (see `darwin-io-tdp-runtime.md`). **Worker Priority Calibration (`srt54558 #315/#317`):** Any `THREAD_PRIORITY_IDLE -> LOWEST` clamp MUST be startup-only (`MACBOX_CLAMP_IDLE_PRIO=startup`, restoring workers back to `THREAD_PRIORITY_IDLE` via `CompareObjectHandles` after ~30-60 advancing 3D frames); leaving the clamp active permanently collapses GPU-bound sessions to **3-7 FPS after ~11 min at 96% GPU** (M5 Pro 24 GB; `=0` ran 85+ min clean).
2. **Write-watch, split locks & BareMetalVI beta CPU-wall stack (`mac_verified`):**
   - **BareMetalVI beta suite:** `BAREMETAL_FRAME_PACE_TARGET` `8 -> 16` (`#1082`: `pace_frame` `11.49 -> 5.24 ms`, `cpu_gpu_overlap` `33.3 -> 37.5 ms`, M4 Max `14.7 -> 15.6 FPS`, M5 Max `83.3 -> 75.2 ms`); `BAREMETAL_FENCE_OFFLOCK=1` (`#1075`: `-1.92 ms` mean / `-5.90 ms` p95 / `-3.13 ms` `lock_held`); opt-in parallel render & guest command encoding (`#1087`: `-1.82 ms` mean / `-6.87 ms` `lock_held`); `BAREMETAL_REMIRROR_FAST=1` (`#1088`: `-2.50 ms` mean / `-5.23 ms` `lock_held`, monomorphized off-path for zero default overhead).
   - **Descriptor-heap write faults & split locks (`srt54558 #158/#109/#159`):** `76-79%` of streaming write faults (`258-281/f`) hit descriptor heaps, leaving GPU idle `14-16 ms` (`#158`); **disabling heap tracking (`MACBOX_NMT_PAGES=heaps`) is a dead end (`5` GPU faults)**. Instead, `#109` splits `MAP/PROT/BUSY` locks + lock-free `WATCHED_BUCKETS` (`-60%` `guard_waits_ms` `16-29 -> 7-12 ms`, `+3%` M3 Max day FPS `22.13 -> 22.91`), and `#159` moves dirty-marking out of `GUARDS.write()` under `ProtectingStripe`.
   - **Watch-scan, slot-refresh & negative deferral (`mac_verified`):** `AnyPS5-ARM #254` skips clean write-watch chunks (`~90%`); `BareMetalVI #1017` (`-13.5 ms/f` M1 CPU); `#1019` (`-88%` title-lock hold); `WinMac d9749ae` active-slot shadow refresh (retire after `256` idle frames, `-13..16 ms/f`). **Dead ends:** per-index descriptor dirty-skipping (`BareMetalVI #1023`: `94.6%` slot churn/f; **content-key caching hits `53%`**) and `MACBOX_HEAP_DEFER_GUARD=1` (`srt54558 #223`, M5 Max 64 GB: exploded dirty scan `0.62M -> 4.68M`, FPS `16.5-17.4 -> 14.8-15.6`, p95 `73-77 -> 109-113 ms`, `>100 ms` hitches `0-2 -> 22-25`).
   - **Per-thread buffer-view mirror cache & XMA2 Huffman LUT (`WinMac #15/#18`, `2bacf6f`):** Opt-in `WINMAC_METAL_BUFFER_CACHE=1` caches constant/table/placed buffer views per thread keyed on `metal::memory::move_epoch()`, hitting `76%` same-frame / `12%` 1-3f recurrence (`~29k` slots/f, **`-5..15%`** mirror CPU; shared locked cache regressed on contention). `#18` (`macbox-gdk 95c02e0` port): two-level XMA2 Huffman LUT + shared scale-factor bands speeds decode **`2.0x` native ARM64 (`57.9 -> 29.0 ms`)** and **`1.4x` Rosetta 2 (`72.8 -> 51.9 ms`)** across `32` streams / `6,491` frames on M5 Max.
   - **BareMetalVI beta `8e1e47f` `sync_named` Isolation (`#1023`):** M4 Max profiling isolates **`11.20 / 12.93 ms` (`86.6%`)** of `hold_sync` inside `sync_named`. `pin_names` (`textures/names.rs:114`) already uses hash maps and `refresh_pool_aliases` already uses range buckets, so the remaining wall is command/table re-walks in `list_local.rs:1543`: capture an immutable closed-list `Arc<[BindingSpan]>` footprint outside `TITLE`, revalidate map/heap/write epochs on publish, and preserve `dmb ishst`.
   - **16-Shard Decoded-Zlib Cache, Fence/Upload Hygiene (`vodka bc10254/88d765f/ad61e45`, `vodka-macos 11ad162`):** `vodka bc10254` `inflate_cache.rs` adds a 16-shard second-chance decoded-zlib cache keyed by file open generation/range/cap (decode outside shard locks; `62.8 -> 45.1 ms` median worst zoom frame, `14 -> 0` frames `>60 ms` on PC; **confirmed missing in `BareMetalVI`, `srt54558`, and `WinMac dstorage.rs::execute`**). Pair with `vodka 88d765f/bc10254/ad61e45` CPU-only fence wait without GPU init, close-before-recycle notifications, and masked dirty-range descriptor reads. `vodka-macos 11ad162` shared upload buffers cut submit prep `3.60 -> 2.78 ms` (`-0.82 ms`, `40.9 MB/f`), though uncontrolled FPS moved `26.72 -> 26.02` (needs draw-matched A/B).
   - **Shader compile pool (`mullion #540-#543`):** Cap compiler threads to `cores - 1` below-normal (`#540`) + `CreateComputeShader` prewarm (`#542`); never skip draws during async PSO compile (`#541/#543`).
3. **Pure ARM64 baseline & negative result (`rustory-vi 6dc5e48`):** Pure ARM64 world benches measure `93.7 ms` wall / `73.4 ms` CPU (`NATIVE_F16` yielded 0 net wall-time gain; keep opt-in).
4. **Shared `std::mutex` / `shared_mutex` VA & handle maps:** Even read-heavy `shared_mutex` (`dttdrv/mullion #518`) ping-pongs atomic reader-count cache lines across ARM64 P-cores across `4,500-5,100` draws/frame (`ForjaVI #14`).
5. **Global descriptor-heap/residency mutation, eager per-resource barrier tracking, or encoding directly into one shared Metal command buffer.**

### Wait-Free 2-Level 64 KiB Radix VA Registry + Thread-Local Recording State (`hypothesis`, Test 8.1)
- **Immutable Copy-on-Write `VaSnapshot`:** Split active 64 KiB guest GPUVA pages into a 2-level radix directory (or 3-level `12/10/10` for sparse 48-bit apertures) storing naturally aligned 16-byte slots (`LSE2` 128-bit single-copy atomic reads on `M1-M6`):
```cpp
struct alignas(16) VaSlot {
    uint64_t metal_gpu_base; // Pre-biased: MTLBuffer.gpuAddress - guest_va_base!
    uint32_t backing_id;     // Index into flat resource table
    uint32_t extent_and_gen; // [23:0] size_in_64k_pages, [31:24] generation
};
```
  Pre-biasing `metal_gpu_base` reduces hot VA resolution to **zero locks, zero atomic RMWs, and one addition** (`slot.metal_gpu_base + guest_va`, ~4-6 ns) plus overflow-safe extent checking (`guest_va - guest_begin + access_len <= extent`). Maintain an exact sub-page interval fallback when multiple placed resources share one 64 KiB page.
- **Publication & Safe Reclamation (EBR/QSBR + GPU Fence):** Publish leaves via `store(memory_order_release)`; workers enter quiescent guards (`load(memory_order_acquire)`, never across sleeps). Retire destroyed `(backing_id, MTLBuffer*, leaf*)` only after CPU readers exit, zero parked CLs remain, and `sharedEvent.signaledValue >= F_retire`.
- **Thread-Local CL Arenas:** Each `ID3D12GraphicsCommandList` records dirty indices, transitions, and initial states into private arenas; resolve linearly on `ExecuteCommandLists`.

### Metal 3 vs Metal 4 Parallel Recording Ownership (`apple_docs`)
- **Metal 3 (`macOS 15` / `M1-M2`):** `MTLParallelRenderCommandEncoder` shares one CB and cannot span compute/blit. Pre-create `N` `MTLCommandBuffer`s on the submission thread, `[cb enqueue]` in order, encode concurrently, and commit within Metal's **64 simultaneous uncommitted CBs/queue** cap.
- **Metal 4 (`macOS 26/27`, gate `Apple 9+`; `Mullion #513`):** Pre-allocate `W x F` (`F=3`) worker pools `(MTL4CommandAllocator, MTL4CommandBuffer, MTL4ArgumentTable, RootArena)`. `[cb beginCommandBufferWithAllocator:]` clears prior `useResidencySet:` bindings (re-attach per-CB sets; never attach mutable world sets to `MTL4CommandQueue`). Stitch parallel passes via `Suspending`/`Resuming` in one `[mtl4Queue commit:cbs count:n options:opts]`. Retain all referenced buffers/PSOs until GPU completion and `[allocator reset]` only after all CBs complete.

---

## 2. Incremental & GPU-Side Bindless Descriptor Heap Translation

### Verified 24-Byte MSC `IRDescriptorTableEntry` & Metal 4 `MTL4ArgumentTable` (`apple_docs`)

| Byte Offset | Field (`sizeof == 24 B`) | Verified MSC Encoding (`metal_irconverter_runtime.h` & Binding Model Docs) |
| :---: | :--- | :--- |
| `0..7` | `gpuVA` | Host `MTLBuffer.gpuAddress + offset` (or AS `gpuResourceID._impl`); use runtime helper for append/consume counters. |
| `8..15` | `textureViewID` | Metal `MTLResourceID._impl` for texture views, typed `Buffer<T>` texture-buffer views, or samplers. |
| `16..23` | `metadata` (Buffer) | Bits `[31:0]` = byte length (`uint32_t`); `[47:32]` = 16-bit texture-buffer alignment pad; `[63]` = typed-buffer bit. |
| `16..23` | `metadata` (Texture) | Bits `[31:0]` = `minLODClamp` (`float32` bits); `[63:32]` = `0`. |
| `16..23` | `metadata` (Sampler) | Bits `[31:0]` = `lodBias` (`float32` bits); requires `MTLSamplerDescriptor.supportArgumentBuffers = YES`. |

- **Three Mandatory ABI Checks:**
  1. **Verify Word 0 vs Word 1 against your installed `metal_irconverter_runtime.h`:** Apple's MSC v1.1 header comments vs prose differ on whether texture `gpuResourceID` sits in Word 0 or Word 1. Lock a startup unit test comparing your GPU kernel output bit-for-bit against `IRDescriptorTableSetBuffer`, `IRDescriptorTableSetBufferView`, `IRDescriptorTableSetTexture`, and `IRDescriptorTableSetSampler` from the exact installed MSC version!
  2. **MSC 3.0+ native non-array default:** Do **not** force `MTLTextureType2DArray` unconditionally on MSC 3.0+ unless `IRCompatibilityFlagForceTextureArray` (`0x100`) is enabled (`shaders-air-agx.md`).
  3. **Tier 2 Sampler Cap (`Metal Feature Set Tables Oct 23, 2026`):** Deduplicate samplers into a Tier 2 Argument Buffer: hard cap **`996` unique samplers** on `Apple 7/8` (M1/M2), expanding to **`500,000`** on `Apple 9-11` (M3-M6). MSC fixed bind points: `kIRArgumentBufferBindPoint = 2`, draw args `= 4`, vertex buffers `= 6`, stage-in `= 11`.
- **Metal 4 `MTL4ArgumentTable` ObjC Selectors (`MTL4ArgumentTable.h`):** `setAddress:atIndex:`, `setAddress:attributeStride:atIndex:`, `setResource:atBufferIndex:`, `setTexture:atIndex:`, `setSamplerState:atIndex:` (Swift drops `at` -> `index:`/`bufferIndex:`). Bind once per encoder via `setArgumentTable:stages:`. **Exact snapshot semantics:** Metal **snapshots argument table bindings at the moment each draw or dispatch is encoded** (so mutating only the top-level AB `gpuAddress` between draws avoids allocating new table objects), while **backing buffer lifetimes remain unretained** by `MTL4CommandBuffer` (the app must keep buffers alive and resident until GPU completion).

### 12,500-Draw Night Wall, `128 B` Cache-Line Rule & Published-Span Cache (`apple_docs` + `hypothesis`, Test 8.5)
Dense night/city scenes push **`12,500` draws/frame**, exposing four CPU bottlenecks even after global `hold_sync` fixes:
1. **`sysctl hw.cachelinesize == 128` (`M1-M6`, vs `64 B` x86):** `alignas(64)` locks/atomics suffer 2-way false sharing across P-cores. However, **never blindly pad `16,384 x 128 B = 2 MiB` of locks** when per-slot contention is low (2 MiB of lock lines thrashes L1d/L2!). Pad only proven hot striped locks (`#64` stripes) to `alignas(128)` and keep per-slot state compact.
2. **Published-Span Cache (`heap_buffers` versioned):** Cache published span translations per versioned `heap_buffers` generation so streaming bursts skip unchanged slots and **never fall back to full-heap scans**.
3. **Root-View Dirty-Bitmask Cache + Host VB/IB Dedup + Empty CL Skip:** Track a dirty bitmask per root-view slot, deduplicate host VB/IB bindings across consecutive draws, and **skip empty command lists** (zero draws/dispatches/copies/barriers/signals) before Metal CB/allocator acquisition.
4. **Non-Blocking Deferred Reaper on E-Cores (`QOS_CLASS_UTILITY`) + `4-12` Phase Commits:** Offload retired span/view frees to a `QOS_CLASS_UTILITY` E-core worker, encode with per-thread `MTL4CommandAllocator`s, and commit **`4-12` phase-aligned batches/frame** (NEVER `256 -> 1` monolithic commit, which regressed `14.5 -> 14.0 FPS` on M4 Max `larp-macos 5e39f95`).

### Dirty-Slot CPU Incremental -> GPU Compute Rewriting (`apple_docs` + `hypothesis`, Test 8.2)
Instead of scanning 10,000+ D3D12 `ResourceDescriptorHeap` slots on CPU or clamping `translate_root_view` to `16/32 MiB` (`MacBox #114`):
1. **Capture Mutations at HLE:** Hook `Create*View`, `CreateSampler`, and `CopyDescriptors[Simple]` to maintain a shadow heap + versioned dirty-slot journal per heap (collapsing duplicate writes to the same slot before consumption, respecting Root Signature 1.1 `DATA_STATIC` vs `DATA_VOLATILE` publication points).
2. **CPU Incremental vs GPU Compute Crossover:** Patch tiny dirty batches (`< ~256` slots) directly on CPU; for large dirty bursts, dispatch a compute kernel (`ceil(N_dirty / 64)` TGs) reading dirty tuples + a resident `StorageModeShared` 2-level `va_page_table_buf` (`guest_va >> 16 -> {host_base, guest_base, extent, gen}`) to write validated 24-byte `IRDescriptorTableEntry` records directly into the shader-visible descriptor `MTLBuffer` (legal on `MTLArgumentBuffersTier2`).
3. **Mandatory CPU Slow Path (Cannot Synthesize on GPU):** Format-cast texture views (`R32_TYPELESS -> R32_FLOAT`), subresource mip/slice views, and typed `Buffer<T>` texture views MUST be minted lazily on CPU once per `(resource_id, format, subresource_range)` in a lock-free view cache, added to the per-CB `MTLResidencySet`, and cached as pre-minted 24-byte entries so GPU `CopyDescriptors` can bitwise-copy their `MTLResourceID` afterward.
4. **Residency & `WA18` Barrier Contract:** Every indirectly reachable heap/slab MUST live in the CB's `MTLResidencySet` (`<= 32` sets/CB, `useResidencySet:`; never queue-attached!). Emit explicit producer/consumer queue barriers between the rewrite compute pass and consuming stages (`barrierAfterQueueStages:MTLStageDispatch beforeStages:MTLStageVertex|MTLStageFragment|MTLStageDispatch|MTLStageObject|MTLStageMesh visibilityOptions:MTL4VisibilityOptionDevice` on Metal 4, mandatory on **both macOS 26 AND 27** given `KK_WORKAROUND_18` / `mach9 #116`; `MTLFence` on Metal 3). Add `MTL4VisibilityOptionResourceAlias` only when aliased VAs share physical pages.

---

## 3. Slashing Per-Draw CPU Encoding Tax Across `4,500-5,100` Draws/Frame

*(Always separate CPU encoding tax from GPU per-draw kick overhead: `ForjaVI #14` measured `19.65 ms` GPU for `4,600` zero-group indirect mesh draws on M1 Max; see `tbdr-pass-fusion.md`.)*

| Dispatch Layer | CPU Cost Mechanism | Recommendation for 5,000 Draws/Frame |
| :--- | :--- | :--- |
| **ObjC ARC** | `objc_msgSend` + atomic `objc_retain`/`objc_release` + autorelease pool traffic | **Avoid in hot draw loops.** |
| **ObjC MRC + `IMP` Cache** | Resolves `methodForSelector:` once per concrete encoder class (`object_getClass(enc)`; validation layers swap subclasses!) | Fastest Metal 3 ObjC path (zero ARC overhead). |
| **Apple `metal-cpp`** | Thin non-ARC C++ wrapper caching `SEL`, directly supports `#define IR_RUNTIME_METALCPP` | Cleanest production C++ baseline. |
| **Metal 4 `MTL4ArgumentTable` + Unretained CB** | Replaces 8-15 per-draw `setVertexBuffer:`/`setFragmentBuffer:` retention/hazard calls with **2-3 calls** (`setAddress:atIndex:` + draw) | **Largest structural CPU encoding win** on macOS 26+. |

**Four Proven Draw-Loop CPU Multipliers (`DXMT`, `KosmicKrisp kk_cmd_draw.c`, `MoltenVK MVKCommandEncoderState.mm`):**
1. **Per-Worker `StorageModeShared` Bump-Allocator Ring (Kill `setVertexBytes:`):** Apple's MSC docs warn `setVertexBytes:`/`setFragmentBytes:` (4 KiB cap) performs immediate CPU `memcpy` and temporary driver buffer allocation. Allocate a `4-8 MiB` per-worker, per-frame-in-flight `StorageModeShared` ring (`dxmt_ring_bump_allocator` pattern), align entries to 8/16 B, write top-level AB + root constants sequentially, and bind via ONE `setAddress:atIndex:` (Metal 4) or `setVertexBufferOffset:atIndex:` (Metal 3).
2. **Skip Per-Draw `IRRuntimeDrawPrimitives` Allocations:** Pack `SV_VertexID`/`SV_InstanceID` draw-argument structs (`kIRArgumentBufferDrawArgumentsBindPoint = 4`) into the same bump ring ONLY when shader reflection reports `needs_draw_params == true`.
3. **Bitmask `StateShadow` Dirty Deduplication:** Track `uint64_t dirty_mask` per encoder (PSO, depth-stencil, stencil ref, cull/winding/bias, viewport/scissor, blend color, index/vertex buffers, root args); emit Metal setters ONLY for dirty bits at draw flush, resetting on encoder switch.
4. **64-Bit Root-State Hash Deduplication:** Hash `(root_constants, root_views, descriptor_table_ptrs)` before bumping; consecutive draws sharing material/camera root state skip both bump allocation and `setAddress:atIndex:`.

### UMA Copy Bifurcation Law (`3,800-10,000` Copies/Frame = `~7 ms`, `apple_docs` + `hypothesis`, Test 8.5)
On Apple Silicon UMA, treating all `CopyBufferRegion` calls identically wastes milliseconds of blit encoder switches and LPDDR5X bandwidth. Split copies into three strict paths:
1. **CPU -> GPU Writes (`~65-80%` of copies):** Use zero-copy `MTLStorageModeShared` / `bytesNoCopy:` rings and pass `MTLBuffer.gpuAddress + offset` directly. Kills 100% of blit commands and avoids the 3x LPDDR5X write amplification of staging copies.
2. **Large GPU -> GPU Blocks (`>= 16 KiB`):** Execute inside a unified `MTL4ComputeCommandEncoder` copy (no blit encoder boundary).
3. **Thousands of Scattered GPU -> GPU Micro-Patches (`< 4 KiB`, e.g., indirect args / transforms):** Collapse thousands of tiny blits into **1 coalesced `uint4` compute scatter dispatch** (`< 0.4 ms` GPU). **ANTI-PATTERN:** NEVER use GPU compute scatter for CPU-originated writes on UMA (burns GPU ALU and triples LPDDR5X traffic vs `StorageModeShared` direct read).

### `3.7x` Hitch Reduction Recipe (`mac_verified`, `macbox-gdk-neonframes` A/B 2026-12-09)
Single-Mac A/B on `Stefan2142/macbox-gdk-neonframes` (vs `5558f45` and `332cf60`) cut total hitch time **`3.7x`**, reduced `>= 150 ms` frames **`3.3-3.8x`**, and dropped worst-frame spikes from **`368/311 ms -> 164 ms`** at equal mean FPS via five coordinated changes:
1. **Deferred residency updates (`b4ff180`):** Batch `MTLResidencySet` commits at phase boundaries instead of per-upload.
2. **Per-frame caps on frees/evictions + lazy retires (`b357f1b`):** Bound per-frame teardown work so streaming spikes do not stall present.
3. **Skip never-uploaded textures with no live descriptor (`8736e65`):** Avoid residency/tracking churn for unreferenced placeholders.
4. **View-mip-scoped uploads & watches (`0dc8a78`):** Upload and watch only the mip range actually exposed by the live view.
5. **Opt-in decoded DirectStorage RAM cache (`50c4432`, `>= 24 GB` Macs only):** Cache decoded payloads in RAM (`+2-3 GiB` footprint; keep **OFF** on `16 GB` Macs, where `mach-vm-uma.md` chunked residency applies).

---

## 4. Console RDNA2 GPU Compute Detiling & `BCPack` / Oodle Decompression

### AMD GFX10 / RDNA2 Micro-Tile Addressing (`apple_docs` / `addrlib` + `AnyPS5 #3475`)
AMD GFX10+ 64 KiB console swizzle modes (`SW_64KB_S_X` `25`, `SW_64KB_D_X`, `SW_64KB_R_X` `27`) interleave coordinates hierarchically: a **256-byte micro-tile** (bits `[7:0]`: `16x16` for 1 B `R8`, `16x8` for 2 B `R16`/`RG8`, `8x8` for 4 B `RGBA8`, `8x4` for 8 B `BC1`/`BC4`/`RGBA16`, `4x4` for 16 B `BC2/3/5/6H/7`/`RGBA32`, with BC coordinates expressed in 4x4 blocks) inside a **64 KiB macro-tile** (bits `[15:8]`) XORed with `pipe_bank_xor` and hardware pipe-interleave bits, plus packed mip tails (`mipTailCoordX/Y/Z`). Use unmodified AMD PAL `addrlib` (`Addr2ComputeSurfaceInfo` + `Addr2ComputeSurfaceAddrFromCoord`) as the bit-exact oracle against authorized synthetic test data.

- **CRITICAL VERIFIED TRAP (`mac_verified_adjacent`, `AnyPS5 #3475`):** On `SW_64KB_R_X` for 8 B (64 bpp) and 16 B (128 bpp) elements, `addrlib` XORs **higher coordinate bits outside the 64 KiB block dimensions** (e.g., address bit 11 depends on `y` bit 6) **even when `pipeBankXor == 0`**! Evaluating XOR modulo block dimensions silently corrupts every odd 64-row block -> always feed full `(x, y)` coordinates into the equation evaluator.
- **Skip Pure Render Targets:** Never detile `SW_64KB_R_X` surfaces created purely as uninitialized GPU render targets/depth buffers; back them natively with `MTLStorageModePrivate` textures.

### Unified `MTL4ComputeCommandEncoder` Detile + Blit Pipeline (`hypothesis`, Test 8.3)
1. Land swizzled asset bytes via `F_NOCACHE pread` (`darwin-io-tdp-runtime.md`) into a reusable `8-32 MiB` `StorageModeShared` input buffer.
2. Dispatch `detile_gfx10_2d` (`16x16` threadgroups, 1 thread per element or 4x4 BC block), reading `uint2` (8 B) or `uint4` (16 B) from swizzled shared memory and writing coalesced linear rows into a reusable `StorageModePrivate` linear scratch buffer (checking `device.supportsBCTextureCompression` and preserving compressed BC blocks).
3. Inside the **same `MTL4ComputeCommandEncoder`**: emit `[enc barrierAfterEncoderStages:MTLStageDispatch beforeEncoderStages:MTLStageBlit visibilityOptions:MTL4VisibilityOptionDevice]` followed by `copyFromBuffer:sourceOffset:sourceBytesPerRow:sourceBytesPerImage:sourceSize:toTexture:...` (in Metal 3, use compute + `MTLBlitCommandEncoder` with fence). Eliminates CPU detile staging completely.

### `BCPack` vs `Oodle Kraken` Decompression Strategy (`mac_verified` + `hypothesis`)
- **`BCPack` (Xbox BC1-BC7, 16-lane interleaved rANS, optionally preceded by `zlib`):**
  - *Phase 1 (Immediate, `mac_verified` `MacBox PR #55`):* Cache-aligned CPU decode overlapping rANS and block reconstruction across 2 `QOS_CLASS_UTILITY` threads lifted M5 Max synthetic 32 MiB BC7 decode **`48.5 -> 77.8 -> 119.0 MB/s`** (keeping P-cores clear for render; skip detile if codec emits linear BC).
  - *Phase 2 (`hypothesis`):* Porting 16-lane rANS + TG bit-repack into an MSL compute kernel (using 16-lane `simd_shuffle`) fuses `BCPack -> Detile -> Blit` inside ONE `MTL4ComputeCommandEncoder`.
- **`Oodle Kraken` / `Mermaid` / `Selkie` (`apple_docs` + `mac_verified`):** Architected around serial LZ77 match-copies within independent 256 KiB chunks. **Do NOT port Kraken to GPU compute** (severe Wave32 divergence); dispatch independent 256 KiB chunks across `QOS_CLASS_UTILITY` ARM64 CPU workers directly into the `StorageModeShared` detile input ring (verify licensing and ARM64 compliance of any decoder such as `ooz`).
- **Rayon Detile Workers, `WINMAC_MIP_BANDS` & Trim Deferral (`srt54558 #66/#91`, `WinMac 1f59afa/#33/#38`):** Scaling to **12 Rayon detile workers** with `BUF_HEAP_BYTES=64 MiB` (keeping `8 MiB` on `<=18 GB` Macs) cuts `res_commit -67%`, `detile -41%`, and `upload_ms -36%`; pairing bucket-aware **16 MiB staging chunks** with a `>=24 GiB` warm pool speeds 300-676 MiB burst detile **~6x** (cutting 88-110 ms stalls and `-38.5%` `>150 ms` hitches). **`WinMac 1f59afa/#33/#38`:** `WINMAC_MIP_BANDS` (`>= 2 MiB` detile via 3-thread Rayon `try_lock` + `BatchScratch` TLS) + `WINMAC_TRIM_DEFER=1` avoids a **`21.2 ms` submit stall** (`#33`); avoid shrinking the kept-mip cap to `128 MiB` (`#38` caused **`1-1.8 GB/20s` CPU re-read thrash**).

---

## 5. `VideoToolbox` Zero-Copy Hardware Media Decode HLE (`M1-M6`)

Intercepting console Media Foundation / FFmpeg / platform video decode calls eliminates 1-3 CPU cores of software x86 decode AND eliminates Rosetta `CLZERO`/AVX video-DLL crashes (`aot-hw-tso-post-rosetta.md`). Always probe hardware support at runtime via `VTIsHardwareDecodeSupported(codecType)`, pass `kVTVideoDecoderSpecification_RequireHardwareAcceleratedVideoDecoder`, and verify `kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder` on the active session:

| Apple Silicon SKU | H.264 / HEVC (8 & 10-bit) | Dedicated ProRes | AV1 | VP9 / Bink |
| :--- | :---: | :---: | :---: | :--- |
| **M1 Base** | HW Decode | Software | Software | VP9: call `VTRegisterSupplementalVideoDecoderIfAvailable` then probe `VTIsHardwareDecodeSupported`. Bink/Bink 2: proprietary -> native ARM64 NEON HLE (or licensed decoder) avoiding Rosetta DLL traps, uploading Y/Cb/Cr to GPU shader. |
| **M1 Pro/Max & M2 Family** | HW Decode | **HW Decode** | Software | Same |
| **M3 / M4 / M5 / M6** | HW Decode | **HW Decode** | **HW Decode** | Same |

### Zero-Copy Media Engine -> Metal 4 Pipeline & Residency Traps (`apple_docs`)
1. **Configure `VTDecompressionSessionCreate`:** Request `kCVPixelBufferIOSurfacePropertiesKey: @{}` and `kCVPixelBufferMetalCompatibilityKey: @YES`, choosing `kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange` (`NV12` 8-bit SDR) or `kCVPixelFormatType_420YpCbCr10BiPlanarVideoRange` (`P010` 10-bit HDR).
2. **Zero-Copy Wrapping (Zero CPU Copy, Zero `IOSurfaceLock`):** Wrap via `CVMetalTextureCacheCreateTextureFromImage` OR directly via `[device newTextureWithDescriptor:desc iosurface:CVPixelBufferGetIOSurface(pb) plane:0/1]` (`MTLPixelFormatR8Unorm`/`RG8Unorm` for NV12; `R16Unorm`/`RG16Unorm` for P010 verifying bit placement/range). **Storage mode trap:** set **`MTLStorageModeShared`** (NOT `Private`, which fails Metal validation on `IOSurface`!) and `MTLTextureUsageShaderRead`. Convert Y/UV -> RGB in one compute/fragment pass applying stream attachments (BT.709 SDR vs BT.2020 PQ HDR + chroma siting).
3. **Three Mandatory Lifetime & Metal 4 Residency Rules:**
   - **Prevent premature pool recycling:** `MTL4CommandBuffer` does NOT retain resources. `CFRetain(pixelBuffer)` (plus any `CVMetalTextureRef` / `MTLTexture` wrappers) inside a bounded PTS-ordered retirement ring; `CFRelease` ONLY after `MTLSharedEvent` / `MTL4CommitFeedback` (or Metal 3 `addCompletedHandler:`) confirms GPU completion (handling CB errors too!).
   - **Flush CoreVideo cache:** Call `CVMetalTextureCacheFlush(cache, 0)` regularly (and on seek/format change) to prevent `IOSurface` handle leaks.
   - **Dedicated tiny per-CB Video `MTLResidencySet`:** **NEVER** mutate the main 10,000-resource residency set per video frame! Because `VTDecompressionSession` recycles ~6-12 `IOSurface`s, cache `IOSurfaceID -> (yTex, uvTex)` in a 16-entry ring, insert newly seen pairs ONCE into a dedicated **16-32 slot Video `MTLResidencySet`**, commit ONLY on cache miss, and bind **per-CB (`[cb useResidencySet:videoSet]`)** on video-converting CBs.

---

## 6. Multiplexing 3 D3D12 Queues onto 1 Metal Queue, Darwin Fibers & IOCP

### Deferred-Submission Dependency DAG Scheduler (`apple_docs` + `BareMetalVI #8`)
Keeping **strictly 1 `MTLCommandQueue` / `MTL4CommandQueue`** avoids `+950 MiB to +2.4 GB` invisible per-queue AGX scratch (`mach-vm-uma.md`). In D3D12, `DirectQueue->Wait(F, 5)` can legally arrive BEFORE `CopyQueue->ExecuteCommandLists` + `Signal(F, 5)`, AND D3D12 permits **fence rewinds (`7 -> 3`)** (while `MTLSharedEvent` is strictly monotonic!). Naively committing `Wait(F, 5)` to 1 Metal queue deadlocks forever.

- **Exact Architecture (Zero Deadlock, Rewind-Safe):**
  1. Maintain three software FIFO virtual queues (`Direct`, `Compute`, `Copy`) holding `Execute(packet)`, `Wait(fence, val)`, `Signal(fence, val)`, and `Present` nodes; keep a separate monotonic host `MTLSharedEvent` timeline decoupled from D3D12 fence values.
  2. **Phase 1 (Correctness Baseline):** Consume a head `Wait(F, v)` once `F.completed_val >= v`; otherwise **park ONLY that virtual queue** and drain ready producers from the other queues (`Copy -> Compute -> Direct` priority). GPU `Signal(F, v)` updates `F.completed_val` on completion (preserving lower rewound values!). CPU `ID3D12Fence::Signal` wakes the scheduler immediately.
  3. **Phase 2 (Overlapped Monotonic Fast Path):** When a fence is provably monotonic and its producer `Signal` has already been physically committed ahead on the single Metal queue, advance the waiting queue immediately using host `MTLEvent`/`MTLSharedEvent` ordering (`encodeSignalEvent:`/`encodeWaitForEvent:` Metal 3; `signalEvent:`/`waitForEvent:` Metal 4) + explicit stage barriers (`MTL4VisibilityOptionDevice`). Never call `enqueue` or reserve Metal queue slots ahead of an uncommitted producer; fall back to Phase 1 on rewinds or ambiguous producers.
  4. **Watchdog:** Log parked queue heads, ages, completed values, and pending producers after `500 ms` (distinguish true DAG cycles from pending CPU signals).

### Zero-Syscall Darwin ARM64 Cooperative Fibers & Lock-Free IOCP (`apple_docs` + `hypothesis`)
- **Darwin ARM64 Fibers (Avoid `getcontext`/`swapcontext`):** `swapcontext` saves POSIX signal masks via syscalls (~600-1,200 ns). Implement a ~24-instruction AAPCS64 callee-saved swap (`x19-x29`, `x30`/LR, 16 B-aligned `sp` with guard page, `d8-d15`, plus guest TEB `FiberData` & FLS in host TLS):
  - **NEVER touch `x18`** (reserved by Darwin)!
  - **Guard `msr fpcr` with `cmp new_fpcr, old_fpcr; b.eq`:** Writing `FPCR` stalls Apple Silicon pipelines ~15-20 cycles; skip when unchanged!
  - On **`arm64e`**, sign/authenticate `x30` with PAC (`pacibsp`/`autibsp`) and maintain valid `x29` frame records.
- **Win32 IOCP (`CreateIoCompletionPort` / `GetQueuedCompletionStatus`):** Preserve exact Windows semantics (FIFO packet queue, LIFO waiter wakeup, concurrency limit, `OVERLAPPED*` + error propagation):
  - **Pure user-space / async file I/O fast path (macOS 14.4+):** Bounded lock-free MPSC/MPMC packet ring + separate `atomic<uint32_t>` wait-epoch counter + `os_sync_wait_on_address` / `_with_timeout` (`OS_SYNC_WAIT_ON_ADDRESS_NONE`, checking `waiting_threads > 0` before `os_sync_wake_by_address_any` -> zero syscalls uncontended!).
  - **Mixed socket/pipe IOCP:** Use `kqueue`/`kevent64`, coalescing `EVFILT_USER` `NOTE_TRIGGER` notifications behind a user-space atomic flag while keeping completion packets in the FIFO user queue.

---

## 7. Stack-Specific Triage Decision Tree (Fast-Track vs Native HLE)

Measure BEFORE optimizing; apply each change strictly to the layer confirmed in two matching traces:

| Active Runtime Stack | Measure First | Highest-ROI First Intervention |
| :--- | :--- | :--- |
| **Rosetta Wine + Closed `D3DMetal`** | Separate `wineserver` IPC, `RtlAllocateHeap` lock, x86 video DLLs, and host I/O from opaque driver time. | Enable `msync`, offload H.264/HEVC/AV1 Media Foundation to `VideoToolbox` (kills x86 video DLL traps), per-thread Wine heaps (`darwin-io-tdp-runtime.md`). Migrate to open backend if opaque driver time dominates. |
| **MacBox GDK / ForjaVI (Bridge + Metal)** | `translate_root_view` misses/clamps (`#114`), dirty descriptor slots, indirect mesh draw count (`#14`). | Fix real-extent VA radix lookup + dirty-slot descriptor updates (Vector 2); keep `ForjaVI #14` GPU indirect merging separate from CPU setter reduction. |
| **ARM64/ARM64EC Wine + `Mullion` / `DXMT`** | Recording vs encoding thread balance, redundant setters, `shared_mutex` contention (`Mullion #518`). | Replace `setBytes` with per-thread `StorageModeShared` bump ring + `MTL4ArgumentTable` + dirty-bit `StateShadow` (Vector 3); enable `VideoToolbox`. |
| **`vkd3d-proton` + `KosmicKrisp` / `MoltenVK`** | Nested D3D12 -> Vulkan -> Metal boundary time, redundant rebinds & barriers. | Reduce descriptor churn in D3D12 layer or refine dirty-state shadowing in ICD; consider single-hop direct D3D12->Metal (`Mullion`) where feature parity holds. |
| **Pure Native ARM64 HLE (`BareMetalVI`, `StrongMetal`)** | Lock ownership (`hold_sync` / `TITLE`), global descriptor scans, CPU detile/video work. | (1) Fix sticky eviction scans (`#1008`); (2) Wait-free 2-level VA radix + Metal 4 `W x F` parallel recording; (3) Single-queue DAG scheduler; (4) GPU bindless rewrite + GPU detile + `VideoToolbox`. |

---

## 8. CPU Forensics (`xctrace` / `os_signpost`) & 1-Hour 4-Test Validation Suite

### Zero-Distortion CPU Profiling Protocol (`apple_docs`)
Always profile Release builds (`-O2`/`-O3`, `.dSYM`, **`MTL_DEBUG_LAYER=0`**, GPU capture OFF) with `os_signpost` intervals; capture **System Trace** and **Time Profiler** separately:

```sh
xcrun xctrace record --template 'System Trace' --attach "$PID" --time-limit 15s --output system.trace
xcrun xctrace record --template 'Time Profiler' --attach "$PID" --time-limit 15s --output cpu.trace
sample "$PID" 5 1 -mayDie -file /tmp/stacks.txt
```
In **System Trace**: `Blocked` (`psynch_mutexwait` / `os_unfair_lock_lock_slow`) isolates lock contention; `Runnable` isolates QoS oversubscription; `Running` routes to Time Profiler.

### v3.9 Hashing, Detiling, PSO Workers & CrossArch CPU Gains (`srt54558 #332`, `WinMac #56/#78/#136/#172`)
- **8-Lane `ContentHash` + `256 B` SSE2 `same_bytes` (`srt54558 #332`, `florida-driving-sim v0.1.1`):** Folding `64 B` texture-page blocks into an 8-lane `ContentHash` paired with `256 B` SSE2/`u128` `same_bytes` cuts `80 MiB` page hashing from `2.75-3.01 ms` to `1.71-1.81 ms` on M4 Rosetta (`-21%` upload CPU/MiB) while avoiding 16-lane `x86-64` register spills (`5.6-8.9 ms`) and Wine 8-byte `memcmp`. Pair with `256 KiB` strip-capped macro-tile detiling (`+12-15%` Rosetta).
- **Never Reserve Foreground PSO Workers (`WinMac #56/#78` Negative Result):** Reserving a PSO compiler worker for foreground requests (`WINMAC_METAL_RESERVE_WORKER=1`) on M5 Pro and base M5 raised gameplay readiness misses `4 -> 187` and waits `0.22 -> 2.45 s` by starving background prebuilds (and increased offline whole-batch time `4.01 -> 5.71 ms`).
- **Wine `GetLogicalDrives()` Livelock & CrossArch CPU Summary (`WinMac #172/#136`):** `GetLogicalDrives()` can livelock Wine startup on some prefixes; replace with a constant host-drive mask (`WinMac #172`). On M4 Max 64 GB (`WinMac #136`), native ARM64 Wine 12 + ARM64EC CrossArch cuts bridge `call_ns` `57 -> 29 ns` (`-49%`), submit CPU `11.12 -> 7.38 ms/frame` (`-33.6%`), `upload_ms` `-20%`, and CPU-to-GPU gap `8.20 -> 2.80 ms` (`-65.9%`), lifting settled median FPS `25.90 -> 28.55` (`+10.2%`; full A/B table in `aot-hw-tso-post-rosetta.md`).

### v3.10 `guest_wait` Tail, Continuous Queue Refill & Unretained Event Lifetime (`BareMetalVI #1110/#1111`, `srt54558 #359/#362`)
- **`BareMetalVI #1111` (open, M5 Pro 24G, 480 s):** `wall` median `34.4 ms`, while summed **`guest_wait`** jumps **`25.6 ms` (fast) vs `2,218 ms` (slow) = `87x`**, isolating title-side waits as the dominant tail driver.
- **`BareMetalVI #1110` (open):** Continuous refill of the bounded 64-job startup compute queue cuts warm compute preparation **`11.48 -> 8.09 s` (`-29.5%`)**.
- **`srt54558 #359/#362` (open):** Drain all committed CBs **before** setting `gpu_stopping` to prevent the P10 `4.29B` indirect threadgroup wedge; `#362` continues fixing the `cbt_inflight` exception leak.
- **`MTLSharedEvent` vs `addCompletedHandler` Unretained Lifetime:** Signaling a queue `MTLSharedEvent` inside `commandBufferWithUnretainedReferences` can let waiters observe completion before Objective-C completion handlers release references (`MoltenVK #2885/#2887`, `sokol #762/#872`, `mlx #3461`; note `srt54558 #346/#347` closed unmerged).

### v3.12 Wine QoS Priority Inversion, Native Address Waits, Recording Priority & Zero-Size Indirect Ceiling
- **Wine `pthread_set_qos_class_self_np` `EPERM` & Mach Priority Inversion (`WinMac #241/#598`):** `pthread_set_qos_class_self_np()` fails with `EPERM` on `52/52` UTILITY requests from Wine threads; unconditional `THREAD_PRECEDENCE_POLICY +31` inverted UTILITY threads from prio `36` to `62` until mapping UTILITY `-15` / BG `-31` (`8/8` readback; `trap-wine-qos-eperm-priority-inversion`). Combining `LIVE_COMPILE_SLOTS=2 + QOS=1` past `frame >= 1200` starved mesh PSOs (`25.86 -> 8.50 fps`, `dead-live-compile-slots2-qos-starvation`).
- **Native WineMetal Address Waits (`dttdrv/mullion #654 392e6ac`, merged, Apple9 Wine 12):** Native Darwin address waits inside WineMetal eliminate FEX/guest atomic spin stalls across command ring, compiler, and parser locks (`pat-winemetal-native-addr-wait`).
- **Recording-Thread Priority Lift (`ZverDVD v0.4.0 ac97c3c`, M1 Max 32 GB):** `VICTORY_THREAD_PRIORITY=record_high` lifts command-recording thread priority (`40` vs `36`), lifting Pro 720p Rush Hour `21.1 -> 23.1 fps` (frame `59.0 -> 53.2 ms`; `pat-apple7-ablation-pager-recordhigh`).
- **Translator Micro-Tweak Ceiling (`srt54558 #389`, M4 Max 128 GB, 240s):** Isolates `~34 ms` GPU (`~20 ms` compute across `~1,450` dispatches; `950/1,300` zero-size indirects; `~680` serial steps + `500-600` barriers), proving CPU translator micro-tweaks return `<=0.5 ms` until indirect compaction and serial compute chains are attacked (`bn-shared-indirect-compute-zero-size`).

### v3.13 Offline Microbench vs 4P+6E Fanless Air Anti-Pattern
- **Per-Thread Descriptor Lock Sharding Regression (`WinMac #600`, Coderunner07 M5 Air 16 GB 6-run `ABBAAB`):** Per-thread descriptor lock sharding delivered an **`83x` win in synthetic offline microbenchmarks** (`1,824 -> 22 ns`) and tested neutral on a 16-core M4 Max, yet **regressed real-title performance on a 10-core fanless M5 Air** (`17.5 -> 14.6` rendered native FPS, p95 `76 -> 101 ms`) when stacked with `#583`. **Rule:** never promote offline CPU microbench wins without real-title interleaved `ABBAAB` validation on a constrained `4P+6E` Air chassis (`dead-desc-lock-sharding-air-regression`).

### v3.14 18 GB Priority/Arena Anti-Pattern & Precomputed Pipeline Binding Plan (`WinMac #630` & `#627`)
- **M3 Pro 18 GB Priority + Arena Anti-Pattern vs Native Atomics (`WinMac #630`, `ropro64` v0.1.18 A/B):** Enabling `WINMAC_METAL_THREAD_PRIORITY=1` + `HOT_CODE=1` + `ARENA_KEEP=256` on an 18 GB M3 Pro **tripled `sub_wait_ms` (`9.76 -> 28.56 ms`)** and caused **`10x` more skipped frames** (alongside `WINMAC_KEPT_MIPS_MB=768` forcing `27k-33k` mip evictions/600f even with `3-4 GiB` free; see `residency-heaps-uma.md`). Conversely, **`WINMAC_NATIVE_ATOMICS=1` halved `>=130 ms` GPU stalls with `0` errors** on the same machine.
- **Precomputed Root-Signature Binding Plan (`WinMac #627`):** Recomputing root-signature descriptor-table / root-slot layouts on every draw across **`~7,300` draws + `1,300` dispatches per frame** wastes substantial CPU encode time. Precompute and cache the compact binding plan **once per pipeline** at PSO creation, then stream the pre-baked binding actions linearly inside the hot draw/dispatch loop.

### Four Falsifiable 15-Minute A/B Tests (1-Hour Suite, Warm Release, 500 Frames p50/p95)
1. **Wait-Free Radix, `sync_named` & Parallel Recording (15 min):** 5,000 draws/f across `1/2/4/6` workers (`mutex` vs wait-free radix x serial vs `MTL4CommandAllocator` parallel + `Arc<[BindingSpan]>` `sync_named`), forcing handle reuse. Pass: `>= 20%` p95 CPU cut, `0` `psynch_mutexwait`.
2. **10k Dirty-Slot `IRDescriptorTableEntry` Rewrite (15 min):** 65,536-slot heap (`1% / 10% / 100%` dirty) comparing CPU scan, incremental, and GPU compute + `MTLStageDispatch` barrier. Pass: bit-exact vs `IRDescriptorTableSet*` oracle.
3. **GFX10 Compute Detile & `inflate_cache` (15 min):** 8/32 MiB fixtures (`pipeBankXor`, `SW_64KB_R_X`) vs `addrlib` SHA-256 + 16-shard zlib decode cache hit rate.
4. **`VideoToolbox` & UMA Copy Bifurcation (15 min):** 600f 4K60 H.264/HEVC/AV1 (`UsingHardwareAcceleratedVideoDecoder == true`, 0 `IOSurface` leaks) + `12.5k`-draw night replay (`StorageModeShared` rings vs `11ad162` shared upload A/B, `>= 15%` p95 CPU cut, 0 faults).

*Sibling Blueprint:* For Metal 4 GPU-idle `MTL4CommitFeedback` telemetry (`WinMac #843/#661`), `BAREMETAL_TEXTURE_AT_REST` & `BAREMETAL_SYNC_BESIDE` (`BareMetalVI #1205/#1214`), coalesced D3D12/D3D11 atlas blits (`Mullion #777/#763`), zero-copy span pins (`srt54558 #390`), lock-free staging rings (`FDS #32`), `LARP_STREAM_WATCH=0` (`vodka-macos #57`), async Opus decode (`#1198`), and `128-byte` SPSC / `16 KiB` staging frontier hypotheses, read **`streaming-upload-cpu-sync.md`**.

## 9. v3.17 Release-Only C++ Strict-Aliasing (TBAA) UB Dropping Compute Barriers (`Mullion #831`)

- **Strict-Aliasing Command-Stream Reordering (`dttdrv/mullion #831`, `5c7064d`, merged, Clang TBAA docs, `mac_verified_adjacent`):**
  - **Root Cause:** Writing a command opcode as an `enum` field and reading it back via a `uint16_t` alias in `wmtcmd_base` violates C++ strict-aliasing rules (`-fstrict-aliasing`, enabled at Clang `-O2/-O3`). Clang TBAA legally assumed no alias and **hoisted the `uint16_t` read ahead of the `enum` write** inside `OrderDispatches`, silently omitting required compute barriers.
  - **Release-Only Failure Signature:** Triggered **`136` + `3` conformance failures in Release (`-O2/-O3`)** with **`0` failures in Debug (`-O0`)**, making it completely invisible to debug-only test suites.
  - **Fix & CI Law:** Standardize command-header storage on a single canonical type, `std::memcpy` / `std::bit_cast`, or `__attribute__((may_alias))` (never cross-type pointer punning in hot command streams), and **mandate `-O2/-O3 NDEBUG` Release GPU conformance runs** in CI for every Metal/DXIL translation runtime.
