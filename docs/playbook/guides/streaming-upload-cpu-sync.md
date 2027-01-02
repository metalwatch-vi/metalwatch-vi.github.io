# Zero-Stall Texture Sync, Coalesced Blits, Staging Rings & Lock-Free Producer Handoffs (M1-M6)

> **Blueprint `v1.2` · `Playbook v3.18` · `Schema 2.1` (Updated 2027-01-02):** Dedicated sibling blueprint covering Metal 4 GPU-idle telemetry (`MTL4CommitFeedback`), idle-texture dirty-list pruning (`BAREMETAL_TEXTURE_AT_REST`), parallel GPU-only sync workers (`BAREMETAL_SYNC_BESIDE`), coalesced D3D12/D3D11 texture upload blits (`Mullion #777/#763`), zero-copy span pin invalidation (`srt54558 #390`), lock-free staging rings (`FDS #32`), streaming pager write-watch bypass (`vodka-macos #57`), async Opus/XMA audio sharding (`BareMetalVI #1198/#1202`), v3.18 flat 2-way L2-friendly LRU `BufferShard` (`Hayt #215`) & `xnative` `16 KiB` `SharedLinear`/`PrivateTwin` coherence state machine (`v86` `678031e`), and `TIER-B` Apple Silicon `128-byte` coherence-line SPSC / persistent `16 KiB` staging hypotheses. Hardware APIs (`MTL4CommitFeedback`, `hw.cachelinesize`, `vm_page_size`, `makeBuffer(bytesNoCopy:)`) are `apple_docs`/`guest_exact`; console traces are `mac_verified` (`FG=0`); `dttdrv/mullion` results are `mac_verified_adjacent`. For command-recording rings and HLE offloads, see **`cpu-wall-hle-offloads.md`**; for Darwin scheduling, see **`darwin-scheduler-present.md`**.

---

## 1. Metal 4 GPU-Idle Telemetry Blind Spot (`WinMac #843/#661`)

### The Silent Blind Spot: `commit_timed()` Prints `0 ms` While the GPU Starves `35-40%`
In `WinMac #843` and `#661`, the Metal 3 instrumentation helper (`commit_timed()` reading `MTLCommandBuffer.GPUStartTime` / `GPUEndTime`) was **Metal-3-only** and printed `0 ms` GPU-idle / CPU-wait under the Metal 4 (`MTL4CommandQueue`) backend. That telemetry gap masked severe CPU-late GPU starvation during traversal:

- **M3 Pro 18 GB (`FG=0`, `WinMac #843`):** Native FPS plunged from **`30.54 -> 16.59 FPS`** while per-frame GPU execution time stayed completely flat at **`34.3 - 35.7 ms`**. True wall-clock attribution via Metal 4 commit feedback revealed **`40%` GPU idle**:
  - **`24.08 ms/frame`** total GPU idle time,
  - **`22.63 ms/frame`** CPU-late gap (queue drained dry waiting on the CPU to assemble and commit the next command buffer),
  - **`16.30 ms/frame`** present-to-submit gap.
- **M5 Air 16 GB (`FG=0`, `WinMac #661`):** Measured **`35.5%` GPU idle** across a `5 s` window = **`1,775 ms` GPU idle** and **`1,441 ms` pre-commit CPU wait** per `5,000 ms` wall window, invisible to Metal-3-only counters.

### Exact Interval-Union GPU-Idle Formula (`MTL4CommitFeedback`, `apple_docs`)
Never compute GPU idle by naively subtracting `sum(e_i - s_i)` from `T_window`: overlapping command buffers or concurrent compute/render queues double-count busy time and can even yield negative idle numbers. Attach an `MTL4CommitFeedbackHandler` on every `MTL4CommandQueue.commit(_:options:)` call, collect each completed submission's `[s_i, e_i]` (`feedback.gpuStartTime`, `feedback.gpuEndTime`) clamped to the measurement window `[W_start, W_end]`, sort intervals by `s_i`, merge overlapping intervals, and compute the exact union length:

```text
Given window T_window = W_end - W_start and clamped GPU execution intervals [s_i, e_i]:
  1. Sort intervals ascending by s_i.
  2. Merge overlapping or touching intervals: if s_next <= cur_end, cur_end = max(cur_end, e_next).
  3. T_busy = sum(cur_end - cur_start) for each merged disjoint interval = |Union([s_i, e_i])|.
  4. T_idle = T_window - |Union([s_i, e_i])|.
  5. Attribute each inter-interval gap (s_k - e_{k-1}) to:
     - CPU-late gap: commit_host_ts(k) > e_{k-1}  (GPU went dry before CPU committed CB k)
     - Present-to-submit gap: time from previous drawable presentation/acquire completion to next CB commit.
```

**Engineering Law:** Before attempting shader or GPU-pass micro-optimizations on any Metal 4 backend, verify `T_idle / T_window < 5%` using interval-union `MTL4CommitFeedback`. Whenever `T_idle` reaches `20-40%` with flat GPU execution time, the bottleneck is strictly CPU-side texture sync, upload serialization, staging-ring locking, or presentation/scheduler stalls.

---

## 2. Idle-Texture Dirty-List Pruning (`BAREMETAL_TEXTURE_AT_REST`, `BareMetalVI #1204/#1205`)

### Root Cause: Scanning `50,000` Unreferenced Placed Textures Every Frame
In console ports translating placed linear guest textures onto Metal, a naive dirty-texture scanner walks the full active CPU-dirty list every submission to hash/compare backing pages for guest CPU writes. On `BareMetalVI` (`#1204/#1205`, commit `341438ed`, merged to v15 `main`), telemetry showed **`99 out of 100` textures in the `~50,000`-entry placed texture table were unreferenced in a given frame**, forcing **`~131,000` page/span comparisons per frame** on the submit path.

### Sweep-and-Rest Architecture (`341438ed`, `mac_verified` `FG=0`)
`BAREMETAL_TEXTURE_AT_REST` introduces a lightweight generational rest state for untouched placed textures:
1. **Amortized `1/8` Sweep Per Sync:** On each submit sync, inspect only **`1/8`** of the CPU-dirty linear texture list (bounded per-frame sweep cost, full rotation every `8` syncs).
2. **Park Unreferenced Textures at Rest:** Any placed texture with zero recent GPU binding references and zero pending CPU modifications transitions from the active dirty scan list to a **resting set** (excluded from per-frame scan comparisons while retaining its Metal backing and metadata).
3. **Instant Wake on Binding or Fault:** The moment a command list binds a resting texture (or a host/guest write touches its tracked range), wake it back into the active list before the draw/dispatch consumes it. Track a `texture_woken_late` counter to verify zero missed-sync wakes.

### Measured Impact (M4 Max, `FG=0`, `BareMetalVI #1204/#1205`)
| Metric | Before (`#1205` off) | After (`BAREMETAL_TEXTURE_AT_REST`) | Delta |
| :--- | :---: | :---: | :--- |
| Per-frame dirty comparisons | `~131,000` | `~7,000` | **`-94.7%`** |
| Wall frame time (raw) | `58.9 ms` | `50.8 ms` | **`-8.1 ms/f`** |
| Wall frame time (ex-clock-outlier) | `57.0 ms` | `50.9 ms` | **`~-6.1 ms/f`** |
| `submit_busy` time | `54.7 ms` | `49.1 ms` | **`-5.6 ms/f`** |
| Stale copies per frame | `0.27 - 0.42` | `0.08 - 0.10` | **`-70% to -76%`** |
| 30-min `FG=0` soak `texture_woken_late` | n/a | **`0`** | Zero late wakes |

---

## 3. Parallel GPU-Only Texture Sync Beside Submit (`BAREMETAL_SYNC_BESIDE`, `BareMetalVI #1213/#1214`)

### Offloading Read/Detile/Upload of GPU-Only Dirty Textures
Even after `BAREMETAL_TEXTURE_AT_REST` eliminates `94.7%` of idle-texture scans, active textures whose backing pages were dirtied exclusively for GPU consumption still consume `~4.7 ms/f` in `sync_prepare` when read, detiled, and uploaded inline on the submit-assembly thread. `BareMetalVI #1213/#1214` (open PR stacked cleanly on top of `#1205`) introduces **`BAREMETAL_SYNC_BESIDE`**:

- **Disjoint Parallel Worker:** Dispatch the read + tile-layout detile + staging upload of **GPU-only dirty textures** onto a parallel worker thread executing **concurrently beside submit command assembly**.
- **Strict Immutability & Verification Gate:** Only textures whose guest source pages are quiescent/read-only for the in-flight frame enter the beside worker; `BareMetalVI #1214` instrumented content-hash verification across **`1,178,662` verified texture sync ops** and recorded **`0` concurrent mutations** across a **`33-minute` clean run**.
- **Join Point:** Synchronize the worker completion handle immediately before committing the Metal command buffer that references the uploaded textures, keeping encoder assembly off the critical path.

### Measured Impact (M4 Max, `FG=0`, Stacked on `#1205`)
| Metric | Baseline (`#1205` only) | With `BAREMETAL_SYNC_BESIDE` | Delta |
| :--- | :---: | :---: | :--- |
| Wall frame time (unlocked clocks) | `52.3 ms` | `49.0 ms` | **`-3.3 ms/f`** |
| Wall frame time (locked `3.6 - 3.7 GHz`) | `44.0 ms` | `42.0 ms` | **`-2.0 ms/f`** |
| `submit_busy` (locked clocks) | `42.2 ms` | `39.7 ms` | **`-2.5 ms/f`** |
| `sync_prepare` duration | `4.7 ms` | `1.0 ms` | **`-78.7%`** |
| Verified ops / concurrent mutations | n/a | `1,178,662` / **`0`** | `33 min` clean soak |

**Combined `#1205 + #1214` Trajectory:** Pruning dead texture scans (`~-6.1 ms/f`) plus parallelizing GPU-only detile/upload (`-2.0 to -3.3 ms/f`) removes **`~8 - 11 ms/f`** of pure CPU submit latency without altering a single pixel or shader.

---

## 4. Coalesced Row-Wise D3D12 & D3D11 Atlas Texture Uploads (`Mullion #777` & `#763`)

### Why Tiny Tile-by-Tile `MTLBlitCommandEncoder` Calls Collapse Apple Silicon GPUs
Virtual-texturing, shadow-atlas, and glyph/decal streaming pipelines frequently issue thousands to hundreds of thousands of small adjacent `CopyTextureRegion` (D3D12) or `UpdateSubresource` (D3D11) boxes per frame. Encoding each box as an individual Metal `copyFromBuffer:toTexture:` call incurs massive per-blit command-encoder CPU overhead, staging-buffer churn, and per-command GPU synchronization overhead.

### D3D12 Adjacent Row-Wise Coalescing & Disjoint Self-Copy (`Mullion #777`, Merged `0ff61e9a`, `mac_verified_adjacent`)
Measured on **M5 Pro 24 GB (`macOS 27.3`)**:
1. **Adjacent Row-Wise Strip Coalescing:** Buffer pending `CopyTextureRegion` upload boxes targeting the same destination texture/mip/slice. Merge horizontally adjacent (or contiguous scanline-row) boxes that share compatible source pitch and staging layout into a **single wide strip blit** before emitting to `MTLBlitCommandEncoder`.
2. **Repeated-Tile Self-Copy Optimization:** When a stream uploads identical tile payloads (e.g., repeated uniform or cleared tiles) to multiple non-overlapping destination rectangles, upload the tile **once** from host staging and fan it out via **disjoint texture-to-texture GPU blits** (`copyFromTexture:toTexture:`), slashing host-to-GPU staging bandwidth and RSS.
3. **Mandatory Hardware Gate:** **Bypass coalescing for sparse / tiled resources** (`MTLHeapTypeSparse` / `D3D12_RESOURCE_FLAG_NONE` tiled mappings where non-contiguous physical tiles can alias or unmap across a merged bounding strip).

| Workload (`Mullion #777`, M5 Pro 24 GB, macOS 27.3) | Before | After (`0ff61e9a`) | Speedup / Savings |
| :--- | :---: | :---: | :--- |
| `262,144` copies into `8192x8192` - Fence time | `679.35 ms` | `34.53 ms` | **`19.7x` faster** |
| `262,144` copies into `8192x8192` - GPU time | `508.17 ms` | `19.83 ms` | **`25.6x` faster** |
| `262,144` copies into `8192x8192` - Process CPU | `1.57 s` | `0.85 s` | **`-45.9%` CPU** |
| `262,144` copies into `8192x8192` - Peak RSS | `398 MiB` | `165 MiB` | **`-58.5%` RSS** |
| `4,096` adjacent boxes - Fence/wall time | `171.95 ms` | `6.26 ms` | **`27.5x` faster** |

### D3D11 Atlas Update Coalescing (`Mullion #763`, Merged `29d8c5dc`, `mac_verified_adjacent`)
Measured on **M5 Pro 24 GB (`macOS 27.3`)** across **`4,096` `16x16` atlas tile updates**:
- **Frame time:** `9.102 ms -> 0.408 ms` (**`22.3x` faster**).
- **GPU time:** `8.514 ms -> 0.194 ms` (**`43.9x` faster**).
- **Process CPU:** `1.465 s -> 0.210 s` (**`-85.7%` CPU**).
- **Two Mandatory Safety Caps:**
  1. **Cap Strip Reserve Growth Under Memory Pressure:** Bound the temporary coalescing strip staging buffer's high-water reserve so a single bursty frame does not permanently pin hundreds of MiB on `16 GB` UMA machines.
  2. **Bypass Shared & Deferred Contexts:** Flush or bypass the coalescer on shared cross-device resources and deferred command lists where inter-context ordering or external visibility barriers cannot be proven locally.

---

## 5. Granular Zero-Copy Span Pin Validation (`srt54558 #390`)

### Trap: False Sub-Span Removal Triggering Whole-Batch Re-Upload Storms (`1138797`)
In `srt54558/macbox-gdk` (`#390`, regression introduced in `1138797`), zero-copy guest texture memory relied on a batch-level `zc_pins_valid` boolean guarding pinned virtual address spans. When `publish_owned_span()` updated overlapping regions, it **falsely marked still-mapped sub-spans as removed**. One false invalidation flipped the whole-batch `zc_pins_valid` flag to `false`, forcing a **single-threaded fallback re-upload of `~1,400` textures** on the frame thread:
- **Regression signature:** **`149 / 200` frames stalled**, **`35 ms` median** / **`138 ms` max** pan hitches (raising `>100 ms` pan hitches from `14-20` to `40-56`).

### Fix: Per-Resource Pin Generation & Granular Re-Validation
- Never store a single coarse batch validity flag for heterogeneous zero-copy texture pins.
- Track exact refcounted/interval-tree ownership per mapped sub-span so `publish_owned_span()` invalidates **only** spans whose physical backing or protection truly changed.
- Re-validate pins **per resource** on miss rather than falling back to a full-batch re-upload.
- **Measured Impact (`srt54558 #390`):** Cut `>100 ms` camera-pan hitches from **`40-56 -> 16-26`** and improved **`p99` frame time from `84-92 ms -> 69-79 ms`**.

---

## 6. Lock-Free Staging Rings & Streaming Pager Write-Watch Bypass (`FDS #32` & `vodka-macos #57`)

### Never Wait on a GPU Fence Inside a Staging-Ring Mutex (`Codeberg FDS #32`, Closing `#20`)
**Failure Mode:** `ChunkedStagingRing::alloc()` acquired the global staging-ring mutex and, upon finding all ring chunks still in flight on the GPU, called `waitUntilSignaledValue: timeoutMS:500` **while still holding the mutex**. Any background streaming thread or render producer attempting a small upload blocked behind the mutex, starving the GPU command queue during interior/exterior transitions:
- **Measured stall:** **`~700 ms` interior-switch hitches** containing **`~570 ms` of pure GPU idle**.

**Clean Pattern (`FDS #32`):**
1. **Non-Blocking Fence Poll Under Lock:** Inside the short ring lock, read the atomic GPU `signaledValue` (never block!) to reclaim retired chunks.
2. **Bounded Overflow Chunk Outside Lock:** If all primary ring chunks remain busy, release the mutex immediately and allocate a temporary **bounded overflow staging chunk** (returning it to a small free list or releasing once its fence retires).
3. **16 GB UMA Overflow Cap:** Strictly cap aggregate overflow staging chunks at **`<= 64 - 128 MiB` on `16 GB` Macs** (`<= 256 MiB` on `32+ GB`); only if both the primary ring AND overflow cap are exhausted should the caller release the mutex, wait outside the lock (so other threads can still commit pending GPU work that advances the fence!), and retry.

```cpp
// FDS #32 anti-stall staging allocator skeleton (never block GPU waits under ring_mtx!)
StagingSlice alloc_staging(size_t bytes, size_t align) {
    {
        std::lock_guard<std::mutex> lk(ring_mtx_);
        reclaim_completed_nonblocking(shared_event_.signaledValue); // non-blocking!
        if (auto slice = try_suballoc_active(bytes, align)) return *slice;
        if (overflow_bytes_ + chunk_size <= overflow_cap_bytes_) {
            overflow_bytes_ += chunk_size; // reserve budget under lock, allocate outside
            // unlock before MTLDevice.newBufferWithLength:
        } else {
            goto wait_outside_lock;
        }
    }
    return alloc_and_suballoc_overflow_chunk(bytes, align);

wait_outside_lock:
    uint64_t oldest_fence = peek_oldest_inflight_fence();
    // Wait WITHOUT holding ring_mtx_ so submitter can still flush GPU work!
    wait_shared_event_bounded(shared_event_, oldest_fence, /*timeout_ms=*/16);
    return alloc_staging(bytes, align);
}
```

### Bypassing `MEM_WRITE_WATCH` / `PAGE_READONLY` Storms Inside Owned Streaming Arenas (`vodka-macos #57`)
- **Failure Mode:** Emulating Windows `MEM_WRITE_WATCH` via Darwin `mprotect(PROT_READ)` + `4 KiB` `SIGSEGV` fault handlers triggers tens of thousands of kernel traps per second during continuous world streaming, stalling both Rosetta's single exception server and Wine's memory subsystem.
- **Fix (`vodka-macos #57`, `LARP_STREAM_WATCH=0`):** Inside explicitly owned streaming pager arenas where the compatibility layer already controls allocation, upload, and eviction boundaries, disable per-page `MEM_WRITE_WATCH` and `PAGE_READONLY` guards (optionally retaining `64 KiB` coarse hot-window dirty tracking where required).
- **Measured Result (`vodka-macos #57`, M5 Pro):** **`147 minutes` continuous play with `0` streaming freezes**.

---

## 7. Stream-Sharded Async Audio Decode (`BareMetalVI #1198/#1202`)

Audio decompression (Opus / XMA) running inline on the primary mixer thread steals P-core budget and triggers underruns whenever submit/sync spikes overlap audio frame deadlines:
- **`BareMetalVI #1198` (open PR, M3 Pro 18 GB, `mac_verified`):** Sharding active audio streams consistently by stream ID across **2 dedicated async Opus decode workers** (preventing intra-stream reordering locks while keeping decode off the mixer thread) cut `mixer1_us` from **`~738 -> ~530 ms/s`** (**`-28.2%` mixer CPU load**) with **`0` audio drops over `4.7 min`**.
- **Companion XMA Decode Partition (`BareMetalVI #1202`):** Pair with XMA quantization-table caching and a 2-worker stream partition to eliminate repeated quant-table recomputation and keep total audio workers bounded (`<= 2` on `QOS_CLASS_UTILITY`, strictly below submit/encode priority per `BareMetalVI #1173`, `darwin-scheduler-present.md`).

---

## 8. Frontier Hypotheses (`TIER-B` - `hypothesis` / `pc_verified_mac_untested`)

> **Epistemic Quarantine:** None of the three patterns below has a completed 60-minute native (`FG=0`) ABBA run on Apple Silicon yet. Treat every number from PC donors (`larp-more-better v0.9.0`) strictly as `pc_verified_mac_untested` until validated on M1-M6.

### 8.1 Apple Silicon `128-Byte` Coherence-Line Lock-Free SPSC Rings (`hypothesis`)
- **Apple Silicon Hardware Fact (`apple_docs`, `sysctl hw.cachelinesize == 128`):** Every Apple Silicon P-core and E-core uses a **`128-byte` L1/L2 cache line**, NOT x86's `64-byte` line (`std::hardware_destructive_interference_size` hardcoded to `64` causes silent false sharing across producer/consumer ring indices!).
- **Proposed Architecture:** Give each parallel command recorder / staging producer its own **lock-free SPSC ring** with `alignas(128)` separation between producer `head` (+ cached `tail`), consumer `tail` (+ cached `head`), and slot payload metadata:
  - **Batched Publication:** Accumulate `N` descriptors/commands (`N = 16-64`) locally and issue a single `store(release)` on `head` to amortize ARM64 `STLR` / inter-cluster coherence traffic.
  - **Dekker-Safe Doorbell Coalescing:** Avoid waking the submitter thread on every enqueued item. Use a Dekker-ordered `consumer_sleeping` flag (`seq_cst` store of `head` before `seq_cst` load of `consumer_sleeping`, mirrored by consumer setting `consumer_sleeping=1` with `seq_cst` before re-checking `head`) so `os_sync_wake_by_address_any()` fires **only** on the empty->non-empty sleep transition with zero lost wakeups.
- **60-Minute ABBA Validation Test:** Compare mutex-guarded MPSC submission queue vs `alignas(128)` per-recorder SPSC rings + Dekker doorbell on M3 Pro 18 GB + M4 Max (`FG=0`, `10 min` x 4 interleaved ABBA); verify `0` lost wakeups, `0` false-sharing L2 miss storms (Instruments Counters), and lower `submit_busy` p95/p99.

### 8.2 Persistent `16 KiB` Page-Aligned `makeBuffer(bytesNoCopy:)` Staging Arenas (`hypothesis`)
- **Apple Silicon Hardware Fact (`apple_docs`, `vm_page_size == 16384`):** On arm64 macOS, `MTLDevice.makeBuffer(bytesNoCopy:length:options:deallocator:)` requires both base pointer and length to be exact multiples of **`16 KiB` (`16,384 B`)**, backed by `mmap(MAP_ANON)` or `vm_allocate` (never `malloc` unless page-aligned, and never exceeding `4 GiB` per single buffer per `trap-bytesnocopy-4gb-trunc`).
- **Proposed Architecture:** Allocate persistent `16 KiB`-aligned host staging arenas (`4-16 MiB` slabs, `.storageModeShared` + `.cpuCacheModeWriteCombined`) wrapped once via `makeBuffer(bytesNoCopy:)` and suballocated via a monotonic fence-retired bump ring (`MTLSharedEvent.signaledValue`), eliminating recurring `IOAccelerator` buffer creation/teardown kernel traps during streaming bursts.
- **60-Minute ABBA Validation Test:** Run 60-minute traversal ABBA on M3 Pro 18 GB & M5 Pro 24 GB (`FG=0`), measuring `IOAccelerator` allocation rate (`fs_usage` / Instruments Metal System Trace), peak footprint (`phys_footprint`), and streaming hitch count (`>50 ms` frames).

### 8.3 PC-Ceiling Streaming, Bindless Generations, Indirect Mesh Multi-Draw & Compute Fusion (`pc_verified_mac_untested`, `larp-more-better v0.9.0`)
Four breakthroughs measured on PC RDNA/DX12 (`larp-more-better v0.9.0`) map cleanly onto Apple Silicon Metal 3/4 but require Mac ABBA verification:
1. **`3 ms` Budgeted Mip-Residency Completion:** Cap per-frame mip-tail residency uploads and promotion work to a strict **`3.0 ms` CPU/blit time budget** per frame, deferring lower-priority distant mip promotions to subsequent frames to keep frame pacing smooth during fast driving.
2. **Bindless Slot Generations (`265 -> 0` PC View Evictions):** Attach monotonic generation counters to recycled bindless texture/buffer descriptor slots so stale draws cannot alias newly streamed resources without forcing synchronous descriptor-table flushes (`265 -> 0` view evictions on PC).
3. **Ordered Indirect Mesh Multi-Draw (`Apple9+` ICB):** Batch sequential indirect mesh-shader draws into ordered `MTLIndirectCommandBuffer` ranges on `Apple9+` (M3/M4/M5/M6; **bypass on `Apple7`/`Apple8`** which lack Mesh ICB support!).
4. **Proof-Driven Compute Dispatch Fusion (`184 -> 2` Dispatches, `534 -> 139 us` PC Record):** Fuse consecutive homogeneous compute passes whose read/write dependency graph proves zero inter-dispatch RAW/WAR/WAW hazards (same technique that cut `184 -> 2` dispatches and recording time `534 -> 139 us` on PC; on `Apple9`, respect the `512` threads/core `GroupsStateAcrossBarrier` cap in `metal4-sync-compute-tbdr.md`).
- **60-Minute ABBA Validation Test:** Port each lever behind an independent toggle and run 60-minute native `FG=0` ABBA on M4 Max (32+ GB) and M3 Pro (18 GB), verifying bit/PSNR (`>= 50 dB`) parity, `0` GPU faults, `0` stale bindless views, and net reduction in `T_idle` + compute dispatch count.

---

## 9. v3.16 `StructureRefreshCache`, Single-Read Uploads, `TEXTURE_AT_REST` Reload Trap, Descriptor Dead End & VA Radix Directory

- **Zero-Cost Heap Structure Refresh (`Hayt #64`, merged `v0.2.0`, `mac_verified`, M4 Max `FG=0`):** Replacing per-frame heap structure walks with a shared **`StructureRefreshCache`**, VA-indexed **`StructureSlots`**, and **`128 B` `TextureShard`** cache-line partitioning slashed **`refresh_heap_structures` `5.44 -> 0.00 ms/f`** and cut total CPU time by **`-6.69 ms/f`**, lifting `fast-drive` minimum FPS **`24.0 -> 27.65 FPS`**, `p99` **`40.4 -> 38.85 ms`**, and average **`31.74 -> 32.22 FPS`**.
- **Single-Read / Single-Hash Texture Uploads (`WinMac #874`, `mac_verified` upload ms):** Enabling **`WINMAC_UPLOAD_ONCE`** eliminated redundant source reads and hashing during texture staging, cutting upload cost **`-31% to -46%` ms/MB** (`2.43 -> 1.67`, `2.17 -> 1.17`, `0.43 -> 0.29 ms/MB`) and lowering `up_full_ms` **`10.0 -> 7.0 ms`** standing / **`8.8 -> 7.0 ms`** running. *(Caveat: single-run telemetry; end-to-end native `FG=0` gameplay FPS uplift remains unproven pending warm ABBA.)*
- **Lock-Free `AtomicU64` `slot_mip` Hygiene (`WinMac #501`, `mac_verified` hygiene):** Packing slot mip-level metadata into lock-free `AtomicU64` removes mutex contention on mip-residency updates *(note: `#501` run had unverified FG state; adopt for concurrency hygiene rather than claimed FPS delta)*.
- **`TEXTURE_AT_REST` Late-Reactivation Reload Trap (`BareMetalVI #1227`, `mac_verified` Trap):** When a placed texture previously pruned as resting (`BAREMETAL_TEXTURE_AT_REST`) is touched late in a command stream, failing to reload/re-synchronize its backing **before each encoded piece** reads stale or uninitialized texels. Always validate and reload reactivated resting textures ahead of every dependent encoded segment.
- **DEAD END: Close-Time Descriptor Bitmaps (`BareMetalVI #1229`, `mac_verified` Negative Result):** Building descriptor dirty bitmaps at command-list close saved **`1.91M` submit cycles** but added **`+4.65M` recording cycles** - a net **`+2.74M` CPU cycle regression**. Avoid close-time bitmap construction; use persistent VA-indexed slots (`Hayt #64`) or resting-texture pruning (`#1205`) instead.
- **PC-to-Mac Transfer (`TIER-B`, `pc_verified_mac_untested`): Monotonic Lower-Bound Dirty-Range Watch Dedup (`larp-more-better #1348`):** Tracking a monotonic lower-bound watermark across write-watch dirty ranges collapsed redundant range notifications **`524k -> 1k`** (**`4,479 -> 4.55 us`**). Validate on Darwin Mach/write-watch streaming paths via 60-minute `FG=0` ABBA (`0` missed texture updates).
- **Frontier Hypothesis (`B-03`, `TIER-B`, `hypothesis`): 2-Level Lock-Free GPU-VA Radix Directory + `MTLTextureViewPool`:** Supersedes `WinMac #628` (`FAST_SLOTS`) with a cache-friendly 2-level lock-free radix tree mapping guest GPU VAs directly to generation-tagged **`MTLTextureViewPool`** indices (avoiding ARC retain storms like `WinMac #828/#847` and linear slot probing). Validate via 60-minute `FG=0` ABBA on M3 Pro 18 GB + M5 Pro measuring lookup CPU us, `phys_footprint` stability (`0` leaked views), and `T_idle`.

---

## 10. v3.18 Flat 2-Way L2-Friendly LRU `BufferShard` & `16 KiB` `SharedLinear`/`PrivateTwin` Coherence

- **Flat 2-Way L2-Friendly LRU `BufferShard` (`Hayt #215`, merged, `crates/hayt-gpu/src/descriptor/metal.rs`, `mac_verified`):**
  - Replacing `BufferShard`'s dual 16,384-entry SwissTable `HashMap`s (`active` + `prev`) and `from_prev` re-insert clone churn with a flat power-of-2 **2-way set-associative LRU (`16,384` sets = `32,768` slots)** backed by a compact **`256 KiB` L2-friendly `keys` array** and epoch clearing via `Option<Weak<TypedView>>` (always-on Apple7-10+, zero shader-cache change, `629` lib tests pass):
  - **Measured Uncapped Warm `FG=0` ABBA (M4 Max `Apple9`):** **`+0.57` median / `+0.45` mean FPS** (`33.28/33.54 -> 33.85/33.99`), **`p95 -1.15 ms`**, **`p99 -2.35 ms`**, and **`cpu_gap 0.75 -> 0.35 ms` (`-53.3%`)** (`0` GPU errors).
- **Rust `16 KiB` `SharedLinear` / `PrivateTwin` Coherence State Machine (`everycardcollected/xnative` v86 `678031e` / `src/core_rs`, `hypothesis` pending multi-Mac ABBA):**
  - Models every `16 KiB`-aligned surface/buffer region explicitly across `SharedLinear` (host-readable linear staging enabling zero-wait CPU readbacks) and `PrivateTwin` (GPU-optimal tiled `MTLStorageModePrivate` backing) states, driving uploads/readbacks through deterministic state transitions validated against a planted-fault order-test harness (`v86`: non-blocking surface readbacks on by default). Validate multi-Mac `FG=0` overhead and `16 GB` UMA footprint via 60-minute ABBA before adopting globally.
