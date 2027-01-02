# Darwin DirectStorage, Fault Recovery, Audio & Shared-TDP

> **Blueprint `v1.15` · `Playbook v3.18` · `Schema 2.1` (Updated 2027-01-02):** VFS `F_NOCACHE`, `os_sync_wait_on_address`, `TASK_OVERRIDE_QOS_POLICY`, `MTL4CommandQueue`, `MTLSharedEvent`, `MTLIOCommandQueue`, CoreAudio, and RFC 6716 Opus framing semantics are `apple_docs`/`guest_exact`. Console behavior comes from `mac_verified` traces (`0xjohnny #123/#133`, `srt54558 #262/#286/#291/#308/#311/#313`, `BareMetalVI #812/#953/#1011/#1082/#1085/#1168/#1169`, `larp-macos §4.23`, `WinMac d217a8a/#56/#111/#508/#731/#935/#940/6228e31`, `Hayt #152/#210`, `FDS fa5682a`, `HybridMac 80-sound`, `MetalX 8d83d80`, `ForjaVI #16/715687658`, `ZverDVD 71e49fc`, `mullion 54b0c9abc`, `MacBox #49`, `vodka ad61e45`, `vodka-macos 9f73c02/7d70665/a6d3b79/27e9e80`). Adjacent evidence (`mac_verified_adjacent`) names its workload (`dttdrv/mullion #626`, `WineHQ MR 11681`, `Uzen v4.7`, `nxnative #349/#1789/#3164`, `playport`, Asahi AGX G13 notes). Unproven mechanisms remain `hypothesis`. Presentation & VRR pacing live in **`fg-ane-vrr-pacing.md`**; Wine exit & Darwin scheduling live in **`darwin-scheduler-present.md`**.

## 1. DirectStorage & Darwin NVMe I/O: `F_NOCACHE pread`, VFS Alignment & `MTLIOCommandQueue`

Console titles stream multi-gigabyte compressed archives (`BCPack`, BC7, Oodle Kraken) continuously across open-world cells. Porting Linux/Windows file-I/O habits (`mmap`, POSIX `aio`, or letting the GPU demand-fault file-backed `bytesNoCopy` pages) collapses NVMe throughput on Darwin XNU.

### Measured Apple Silicon Storage Ladder (`mac_verified_adjacent`, `appleHw.md`, M1 Max 8 TB SSD, macOS 26.5.2)

| I/O Method on Darwin XNU | Measured Throughput | Verified XNU / Hardware Behavior |
| :--- | :---: | :--- |
| Cold 1-thread `mmap` faults (`8`-thread) | `0.66 GB/s` (`2.02 GB/s`) | Serial page faults through XNU VM + UBC lock contention. |
| `mmap` + `MADV_SEQUENTIAL` / `WILLNEED` | `0.69 GB/s` | `madvise(MADV_WILLNEED)` reaches `vm_map_willneed` in XNU (`apple_docs`), but provides negligible gain on cold streaming reads. |
| Cold GPU fault on file-backed `bytesNoCopy` | `2.0 GB/s` | Demand-faulting cold file pages from Apple GPU stalls queues (`2.0` vs `242-275 GB/s` warm). |
| POSIX `aio` / `kqueue EVFILT_READ` | Capped / Broken | `kern.aiomax = 90` with 4 kernel threads; `kqueue` reports regular files as always ready. |
| `fcntl(F_RDADVISE)` + CPU read | `4.96 GB/s` | Populates Unified Buffer Cache (UBC), increasing RAM and VM compressor pressure. |
| **Aligned `pread` + `F_NOCACHE` into `[MTLBuffer contents]`** | **`5.36-6.66 GB/s`** | **Saturates SSD** (`5.36 GB/s` at `1 MiB` QD4; `6.60 GB/s` at `1 MiB` QD8; `6.66 GB/s` at `8 MiB` QD8; `colibriMetal` M5 Max `DIRECT=1` ran `~2x` faster than cached). |

### XNU `F_NOCACHE` Alignment Contract & Hardened Worker Pattern (`apple_docs`, `bsd/vfs/vfs_cluster.c`)

- **3-Way Alignment Contract:** `fcntl(fd, F_NOCACHE, 1)` sets `FNOCACHE -> IO_NOCACHE`. Inside `cluster_read_ext` / `cluster_read_direct`, XNU selects `IO_DIRECT` (UPL-wired direct transfer bypassing UBC read-ahead) ONLY when `iov_len >= 16 KiB` and file offset, length, and destination pointer align to device block size (`4 KiB`) and Apple Silicon page size (`getpagesize() == 16 KiB`). Misaligned head/tail fragments silently fall back to `IO_COPY` bounce pages, and pages **already present in UBC** are still reused (so never assume "zero UBC" unconditionally).
- **Single Shared `fd` Rule (`bsd/vfs/vfs_cluster.c` + `ripunzip #126`):** `pread()` passes `FOF_OFFSET` and skips the per-`fileglob` offset lock. The cluster read lock (`cluster_lock_direct_read`) is per-`vnode`, so opening multiple `fd`s to the same archive provides zero vnode-lock relief; scaling across 4-8 threads works because aligned `F_NOCACHE` hits `IO_DIRECT`.
- **Never remap an in-flight `F_NOCACHE` destination buffer** concurrently, and always check `fcntl` return, `fstat` bounds, and short-read alignment loss on tail retries:

```c
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include <stdint.h>
#include <errno.h>

int open_direct_archive(const char *path, off_t *out_size, int *out_nocache_ok) {
    int fd = open(path, O_RDONLY);
    if (fd < 0) return -1;
    struct stat st;
    if (fstat(fd, &st) != 0) { close(fd); return -1; }
    *out_size = st.st_size;
    *out_nocache_ok = (fcntl(fd, F_NOCACHE, 1) == 0);
    return fd;
}

// dst_mtl_contents, off, and len SHOULD be 16 KiB-aligned and >= 16 KiB for IO_DIRECT.
ssize_t pread_into_metal_staging(int fd, off_t file_size, void *dst_mtl_contents,
                                 size_t len, off_t off) {
    if (off < 0 || off > file_size) { errno = EINVAL; return -1; }
    size_t max_len = (size_t)(file_size - off);
    if (len > max_len) len = max_len;
    uint8_t *p = (uint8_t *)dst_mtl_contents;
    size_t done = 0;
    while (done < len) {
        ssize_t n = pread(fd, p + done, len - done, off + (off_t)done);
        if (n < 0) { if (errno == EINTR) continue; return -1; }
        if (n == 0) break;
        done += (size_t)n;
    }
    return (ssize_t)done;
}
```

### Storage-Tier QD Matrix, `MTLIOCommandQueue` Scope & Same-SSD Swap Avoidance

- **Calibrate QD & Chunk Size by Actual Storage Tier (do not assume `>= 4 GB/s` on every Mac):**
  - **Base 256/512 GB Internal SSD (`1.5-3.0 GB/s`):** Start at **`QD 2-4`**, `256 KiB-1 MiB` chunks.
  - **Pro / Max / Ultra Multi-NAND Internal SSD (`5-7+ GB/s`):** **`QD 4-8`**, `1-4 MiB` chunks.
  - **External USB4 / Thunderbolt NVMe SSD (`~3.0-3.8 GB/s` on 40 Gbps; `~900 MB/s` if negotiated USB 3.2):** **`QD 2-4`**, `1-2 MiB` chunks; verify negotiated link speed and open any `MTLBinaryArchive` / index on external USB APFS strictly with **`NSDataReadingMappedAlways`** (see `mach-vm-uma.md`, `nxnative #1817`).
- **`MTLIOCommandQueue` (`Metal 3/4`, `apple_docs`):** `loadBuffer` / `loadTexture` + `MTLSharedEvent` streams directly into `MTLStorageModePrivate` resources, **but `MTLIOCompressionMethod` supports only Apple codecs (`zlib`, `LZFSE`, `LZ4`, `LZMA`, `LZBitmap`)**, not Oodle Kraken or BCPack, and cannot detile console micro-tiled textures. Use `MTLIOCommandQueue` strictly for large uncompressed or Apple-codec blobs; keep `pread(F_NOCACHE)` -> `<= 32 MiB` `StorageModeShared` staging ring -> decode/detile for console archives.
- **Same-SSD Swap Contention & Zero-Judder Memory Sampling:** Incompressible archives/BCn textures push XNU swap onto the **same NVMe SSD** serving asset reads; enforce UMA heap caps from `mach-vm-uma.md`. Sample `task_info(TASK_VM_INFO)` (`phys_footprint`) and `DISPATCH_SOURCE_TYPE_MEMORYPRESSURE` strictly on a `1-4 Hz` `QOS_CLASS_UTILITY` thread exposed via relaxed `AtomicU64` (`mac_verified`, `larp #1000`: 250 ms present-thread walks caused 3-4 Hz judder at 20-30 GB). Never call `os_proc_available_memory()` on macOS (returns `0`).

---

## 2. Presentation, `CAMetalLayer` Split Present & MetalFX FG (Moved to `darwin-scheduler-present.md`)

All `CAMetalLayer` 3-drawable cap rules, MetalFX FG drawable gating (`8ed3a75` / `b58d4e1`), split frame-vs-present command buffer architecture (`Mullion #744`), Metal 4 drawable ordering (`waitForDrawable:` -> `commit:` -> `signalDrawable:` -> `present`), `AsyncPresentRing`, `CAMetalDisplayLink`, and Direct-to-Display rules now live losslessly in sibling blueprint **`darwin-scheduler-present.md`** (Sections 1-2). For the `CAMetalLayer.framebufferOnly = true` fullscreen-triangle render-pass law, see **`metal4-sync-compute-tbdr.md`** Section 5.

---

## 3. AGX `BIF0 Page Fault` (`bug_type 284`), Silent Resets & Generation Recovery

### Root Cause of the Fake 30 FPS Black Screen (`mac_verified`, `BareMetalVI #1011`, `nxnative #2777`)

- On D3D12, typed NULL descriptors in descriptor heaps differ from root CBVs/SRVs/UAVs carrying a raw `0x0` GPU VA (reading `0x0` on an ordinary root descriptor is UB in D3D12, with DXR null acceleration structure SRVs as a narrow spec exception). When Metal Shader Converter (`MSC`) lowers root descriptors to 64-bit GPU pointers, reading an unbound `0x0` root CBV causes Apple's AGX UAT to fault at VA `0x0`, writing a `gpuEvent-*.ips` DiagnosticReport (`bug_type 284`, `restart_reason_desc: "BIF0 page fault"`).
- In `BareMetalVI #1011`, `553 / 5,039` draws bound `0x0` root CBVs; AGX reset the queue and silently rejected subsequent submissions (`kIOGPUCommandBufferCallbackErrorSubmissionsIgnored`). Because the frame loop kept ticking on a 33 ms cadence without checking completion errors, audio continued and HUD counters reported a **fake 30 FPS black screen**. Mapping a zero page cut failed commits from `3,901/14,492` to `52/15,736` (`65% -> 0.7%` world faults).

### Typed Null Descriptor Sanitization (No Shared Writable UAV Sink!)

Validate every root descriptor at bind time (expected class, VA alignment, range overflow, live generation, residency):
- **Null root CBV (bounded read-only):** Map strictly to a persistent, resident, read-only zero-filled guard page (`MTLStorageModePrivate`, included in base residency sets) matching the expected constant range.
- **Null SRV:** Emit the format- and dimension-appropriate typed null descriptor (or DXR null acceleration structure).
- **Null UAV:** Lower to null-read + explicit dropped-write semantics where the contract permits. **NEVER bind one shared writable sink buffer across concurrent null UAV slots** (concurrent writes and atomics cross-contaminate invocations, and OOB offsets still fault).

### Exact-Frame Detection (Metal 3 vs Metal 4 Enum Trap) & Atomic Generation Recovery

- **Metal 3 (`apple_docs`):** Enable `MTLCommandBufferDescriptor.errorOptions = MTLCommandBufferErrorOptionEncoderExecutionStatus` during diagnosis; inspect `cb.status == MTLCommandBufferStatusError`, `cb.error` (`MTLCommandBufferErrorDomain`: `Timeout=2`, `PageFault=3`, `AccessRevoked=4`, `OutOfMemory=8`), and `cb.error.userInfo[MTLCommandBufferEncoderInfoErrorKey]` (`MTLCommandEncoderErrorStateFaulted`).
- **Metal 4 Enum Collision Trap (`apple_docs`, macOS 26+):** Attach `MTL4CommitFeedbackHandler` via `MTL4CommitOptions.addFeedbackHandler:` and inspect `feedback.error`, `gpuStartTime`, and `gpuEndTime`. **`MTL4CommandQueueError.Code` (`MTL4CommandQueueErrorDomain`) has NO `.pageFault` case!** Its enum is `None=0`, `Timeout=1`, `NotPermitted=2`, **`OutOfMemory=3`**, `DeviceRemoved=4`, `AccessRevoked=5`, `Internal=6`. A `BIF0` page fault surfaces under `.internal` (`6`); checking `code == 3` without checking `error.domain` misclassifies `OutOfMemory` as `PageFault`!
- **`IOAccelerator` `recoveryCount` & Execution Canary (`larp-macos §4.21`):** Treat `recoveryCount` as a diagnostic corroborator only (latched hangs can keep `recoveryCount == 0`). In D3DMetal, a heartbeat fence can advance even when a poisoned queue skips GPU copies (`larp-macos §4.21`); verify true GPU progress via a lightweight GPU-written monotonic sequence marker / execution canary before counting frames as valid.
- **Atomic Generation State Machine (`running -> faulted -> rebuilding -> running/failed`):** (1) On first fatal error/watchdog timeout: transition to `faulted`, halt submits, drop stale callbacks (`AccessRevoked` -> process restart); (2) **Cancel CPU waiters with error** (NEVER fake-advance `MTLSharedEvent.signaledValue`); (3) **Rebuild inside `@autoreleasepool`:** fresh queues/events/allocators while **reusing existing `CAMetalLayer`**, retain in-flight resources until completion, detach old residency sets (`mach-vm-uma.md`); (4) **Circuit breaker:** cap rebuilds (`<= 3 / 10 s`).
- **Apple7 1h+ Stability (`mac_verified`, `ZverDVD #17` / `71e49fc`):** Keep `FAST_IR=0` and `INDIRECT_NO_CLAMP=0` on M1 Max `Apple 7` to eliminate `SubmissionsIgnored` code `4` faults over `1h+` open-world sessions.
- **`bug_type 284` FG Differential (`MetalWatch #27`, `goodshepard`, M1 Max 64 GB):** FG-on freezes produce `code 2` GPU hangs (`MMU interrupt`), whereas FG-off freezes produce `code 3` page faults (3x nonzero `BIF0 read-fault` 192 B apart in a 4 KiB region) escalating to `code 4` revoked GPU at `13.2/51.8 GiB` with `0` refused wraps while the CPU frame counter keeps incrementing.
- **P10 Exit CB Wedge & `MTL4Compiler` XPC Storm (`srt54558 #291/#311` & `#308/#313`):** Exit teardown draining only serial events leaves present/MetalFX CBs in flight, wedging `IOGPUWorkQueue::addCommandToTail_slow` at P10 (`1578 MHz / ~33 W`, `0.00 GPU ms/s` until reboot) -> **refcount every committed CB until its completion handler (`MACBOX_METAL_EXIT_DRAIN_MS=5000`)**. Separately, unbounded cold `MTL4Compiler` XPC bursts wedged `MTLCompilerService` for `86 min` (`btn_rst` hard reset on M4 Max) -> preserve warm Metal 3 caches when `MACBOX_METAL_MTL4_COMPILER` is unset and bound XPC concurrency.

---

## 4. Wine/D3DMetal Traps, `484 ms` Exit Guillotine & Scheduling (Moved to `darwin-scheduler-present.md`)

All Wine & D3DMetal runtime traps (`wait_d3d12_fence_safe`, 32 TID-indexed Wine heaps `123 s -> 57 s`, `WINEMSYNC=1`, `mmdevapi` spatial-audio leak, loader/preloader/`libMoltenVK.dylib` `CS_VALID` ad-hoc signing), plus the v3.14 **Wine `484.375 ms` SIGKILL shutdown guillotine & bounded `DLL_PROCESS_DETACH` drain (`Mullion #718`)**, **Darwin `sched_yield()` -> `swtch_pri(0)` 10 ms `DEPRESSPRI` trap + `PTHREAD_YIELD_TO_ZERO=0` (`WinMac #623`)**, and **Rosetta 2 `com.apple.rosetta.exceptionserver` rank-31 starvation (`WinMac #625`)** now live losslessly in sibling blueprint **`darwin-scheduler-present.md`** (Sections 3-6).

---

## 5. Shared-TDP Law, Passive Sync, DVFS Pipelining & Thermal Governance

On Apple Silicon, CPU and GPU share one SoC power and thermal budget:
1. **Active CPU spin starves GPU TDP (`colibriMetal.md`, M5 Max):** ~97% spin-wait inflated GPU time **`2.93x` (`76 -> 223 s`)** and cut throughput **`-39%`**. Pair with **`BAREMETAL_FRAME_PACE_TARGET=16`** (`BareMetalVI #1082`: cuts `pace_frame` `11.49 -> 5.24 ms`, raises `cpu_gpu_overlap` `33.3 -> 37.5 ms`, M4 Max `14.7 -> 15.6 FPS`, M5 Max `83.3 -> 75.2 ms`).
2. **Default `PAUSE -> YIELD`, not `WFE` (`playport 0162/0163`):** `WFE` spiked `>150 ms` hitches (`3-4 -> 18-26/90 s`); keep `PAUSE -> YIELD` for short spins and passive waits for longer blocks.
3. **Default `0 us` Spin on GPU Waits -> `[MTLSharedEvent waitUntilSignaledValue:timeoutMS:]` & `BareMetalVI #1085`:** `1.7M/s` `Shared` flag-word polls trigger XNU E-core demotion (`BareMetalVI #953`). Sleep in kernel via `waitUntilSignaledValue:timeoutMS:` (`10-50 ms` slices); gate `ForjaVI 715687658` premature wakes with an explicit acquire/release state machine. **`BareMetalVI #1085` CPU-Held Value-Wait Stall:** Opening-shot `1-2 FPS` stall (`~0.7 s/CB`, `~500` hold-queue pumps/f) reproduced `8/8` on a 2nd 24 GB M4 Pro (`RESIDENCY_SETS=heap` failed `12/13`); trace `MTLSharedEvent` producer/waiter timelines before tuning residency and evaluate `strongmetal d15798b` plain-read value waits, rate-limited `fence_poll`, and coalesced timer wakeups.
4. **Guarded `libc++ std::atomic::wait` (`mullion 54b0c9abc` + LLVM `#202519`):** `libcxx/__thread/poll_with_backoff.h` calls `high_resolution_clock::now()` before checking the predicate (`9.2-14.7%` `__wine_syscall_dispatcher`); pre-check `if (val.load(order) == old) val.wait(old, order);` or call `os_sync_wait_on_address` directly.

### Hardened Darwin `os_sync_wait_on_address` (`macOS 14.4+`, `apple_docs`)

- **Exact Contract:** Strictly `4` or `8` B aligned (route `1/2 B` Win32 `WaitOnAddress` through an `addr & ~3` epoch table); matching `*_NONE`/`*_SHARED` flags; **`OS_CLOCK_MACH_ABSOLUTE_TIME` (`32`)**; `deadline == 0` returns `EINVAL`; returns `>= 0` on wake/mismatch (never `EAGAIN`). Retry `EINTR` and bounded (`<= 8`) `EFAULT`/`ENOMEM`; re-check predicate in a loop.

### GPU DVFS, Self-Targeted `TASK_OVERRIDE_QOS_POLICY` & App Nap (`0xjohnny #123` + XNU `task_policy.c`)

- **1-Ahead Pipelining, `BG_REFRESH=1` & Commit Cadence:** Pipelining **1 frame ahead** cut GPU idle gaps `95%` (`2.94 -> 0.14 ms`). `VICTORY_METAL_BG_REFRESH=1` (`ZverDVD 71e49fc`) shrank CPU-GPU gap `12.5 -> 3.5 ms`. Use **`4-12` phase-aligned commits/frame** (`LARP_LISTS_TOGETHER=1` regressed `14.5 -> 14.0 FPS`).
- **Breaking the `1800 MHz` P-Cluster DVFS Floor (`0xjohnny #123` + XNU `osfmk/kern/task_policy.c`):** GPU-bound waits pin Apple Silicon P-clusters at `~1800 MHz` (`100%` residency on M4 Max 36 GB, `enc_cpu` `19.7-21 ms`). Self-targeting **`task_policy_set(mach_task_self(), TASK_OVERRIDE_QOS_POLICY, &qosinfo, TASK_QOS_POLICY_COUNT)`** with **`LATENCY_QOS_TIER_0` / `THROUGHPUT_QOS_TIER_0`** does **NOT** require root (unlike external `sudo taskpolicy -l 0 -t 0 -p <pid>`, which needs `task_for_pid()`), restoring `3587-4117 MHz` and cutting `enc_cpu 21 -> 5.85 ms` (`-72%`), `detile 5.95 -> 1-2 ms`, and descriptor ranges `1.11 -> 0.32 us`.
- **App Nap Suppression (`WinMac d217a8a` & `MetalX 8d83d80`):** Pair with process-scoped **`NSProcessInfo beginActivityWithOptions:(NSActivityUserInitiated | NSActivityLatencyCritical)`** (`WinMac`: `25.7` vs `18.2-23.5 FPS`; `MetalX`: `-11%` cutscene frame time `83.6 -> 74.1 ms`, `0` swapouts). Note `IOPMAssertion` does **NOT** boost CLPC clocks.
- **Thermal Governance (`apple_docs` + `FB7528845` + `BareMetalVI #812`):** Delete `IOPMGetThermalWarningLevel`; read `NSProcessInfo.thermalState` + `"com.apple.system.thermalpressurelevel"` (`0..4`, zero root): Moderate -> cap `maximumConcurrentCompilationTaskCount = 1`; Heavy -> disable FG & step down MetalFX (`BareMetalVI #812` `~95-120 s` fan-ramp lag; `macmon` confirmed M2 Pro GPU clock drop **`1,320-1,388 -> 444-488 MHz`**, doubling GPU frame time `110-145 -> 255-335 ms`); Critical -> shed non-essential load.
- **Startup Loader-Lock Stalls, Balanced PSO Warmup & Metal 4 / Instruments Traces (`srt54558 #262/#286`, `vodka ad61e45`, `vodka-macos 9f73c02/7d70665/a6d3b79/27e9e80`):**
  - **Battery Startup Stall Fix (`srt54558 #262`):** Cache `runtime_options` in pipeline workers and clamp `THREAD_PRIORITY_IDLE`, eliminating `50-340+ s` Wine battery startup stalls.
  - **Balanced PSO Warmup (`vodka ad61e45`, `vodka-macos 9f73c02/7d70665/a6d3b79`):** Prewarm compute + prior draws + `graphics_no_depth` shadow casters (`ad61e45`), overlap warmup (`9f73c02`: `2.74 -> 1.61 s` barrier), and persist `>=50 ms` stalls in background (`a6d3b79`); avoid over-extended warmup (`7d70665` slowed first control `47.14 -> 52.47 s`).
  - **Cold `MTL4Compiler` Instrumentation (`srt54558 #286`):** Instrument cold `MTL4Compiler` migration separately from heap chunking (`#278`) and the `120 s` wait cap.
  - **Instruments MetalFX-Anchored Trace (`vodka-macos 27e9e80`):** Unioned encoder traces prove compute dominates `64-68%` of M5 Pro GPU time (`22.51 / 34.98 ms` at 720p; `34.59 / 50.92 ms` at 1080p).

---

## 6. `M1-M6` Core Topology, Wine QoS `EPERM` & Audio Workgroups (Moved to `darwin-scheduler-present.md`)

Name-aware `hw.perflevel*` discovery (`M1-M6` Super/Performance/Efficiency core mapping), the exact XNU root cause of Wine QoS `EPERM`, and `AudioWorkIntervalCreate` real-time audio workgroup contracts now live losslessly in sibling blueprint **`darwin-scheduler-present.md`** (Section 7). *(Dual-mapped JIT pools / `MAP_JIT` and ARM64 silent integer div-by-zero traps remain in `aot-hw-tso-post-rosetta.md`.)*

---

## 7. Deterministic T0 Benchmark Hygiene & 1-Hour Validation Protocol

### Eliminating macOS Benchmark Saboteurs (`mac_verified` + `mac_verified_adjacent`)

1. **T0 Settled Window (`ForjaVI #16`, M1 Max):** Measure **settled 5 s windows** strictly after `pipeline_wait == 0.00` (verify both raw wait counter and rounded log == `0`, plus `gpu_errors == 0`) and **strictly before** the `~30-40 s` idle camera transition (which shifted FPS `~15.3 -> ~10-11` on identical code). Keep window unoccluded and focused (`MacBox #49` / `larp-macos §6.1`: occluded windows inject `180-1,000 ms` `nextDrawable` gaps).
2. **`mediaanalysisd` / `photoanalysisd` Silent Saboteur (`"The Gap Is the Loop"`, M4 macOS 15.7.4):** Consumed **`~10 W` GPU power**, cut UMA bandwidth `~50%`, and inflated GPU latency **`+57%`** while `NSProcessInfo.thermalState` remained **`Nominal`**. Verify `mediaanalysisd`, `photoanalysisd`, `mds_stores` (Spotlight on fresh archives), `oahd` (Rosetta AOT), and `MTLCompilerService` CPU/GPU deltas between pre-T0 and post-T1 are near zero.
3. **Ban In-Window External Polling (`"The Gap Is the Loop"`):** Running `powermetrics` (`1000 ms` vs `200 ms`) shifted GPU idle gaps by **`5x`**, and polling `ps` shifted gaps by **`30%`**. Capture boundary snapshots strictly **before T0 and after T1**; during the window, write only to an in-memory lock-free ring buffer (`kernelStartTime`/`GPUStartTime`/`GPUEndTime`, `MTL4CommitFeedback`, `nextDrawable` block ms, `CAMetalDrawable.presentedTime`, `pipeline_wait` raw count, `cb_error_count`, GPU execution canary) plus disabled-by-default `os_signpost` intervals.
4. **Always-On Retroactive Tracing (`WWDC26 #388`, macOS 27+):** Use `metalperftrace collect /tmp --last 5m` after a run (zero in-window observer overhead; on macOS 15/26 use Instruments `Metal System Trace` / `xctrace` on a separate profiling pass). Run **A/B/B/A interleaved trials** on AC power at 100% battery, separating native rendered/presented FPS from FG-interpolated output.
5. **Internal-Resolution Parity & Counter-Verified Pass Toggles (v3.6 Hygiene Rule):** Series S defaults to **`2/3` linear render scale (`0.667x = 4/9` pixels, `2.25x` fewer than `1:1`)** across `MacBox`, `WinMac`, `larp-macos`, and `BareMetalVI` (**only `MACBOX_FIDELITYFX_NATIVE=1` forces `1:1`**); always disclose internal px on every A/B. Always verify non-zero GPU pass time via `MTL4CounterHeap` or `WINMAC_METAL_GPU_TIMES=1` before toggling pass/denoiser lists (**only `2/17` community denoisers active**).
6. **Single-CB Warmup & Clock-Band Matching (`WinMac #56`, `BareMetalVI #812`):** Never measure single-CB first-use pipeline timings without warming both pipelines inside each CB before ABBA (`28.1` vs `16.8 us` first-use bias on M5 Pro, `WinMac #56`). Log GPU frequency via `macmon` and compare only matching clock bands (`BareMetalVI #812`: `1,320-1,388 MHz` vs `444-488 MHz` slow mode doubles GPU frame time).

### v3.9 Exact Refresh VRR Pacing, Adaptive WASAPI & Exit Wedge (`mullion #626`, `Uzen v4.7`, `WinMac 6228e31/#111`, `0xjohnnydev #133`)
- **Exact Refresh Pacing & `WaitForVBlank` (`mullion #626`, `Uzen v4.7`):** Pace frames and `WaitForVBlank` to the window display's exact floating-point refresh rate, avoiding Wine truncated integer modes (`119.88 -> 119 Hz` halving `120` to `60 FPS`), ProMotion fallback, and post-fullscreen `DBL_MAX` target durations; pair with pre-`nextDrawable` Auto VRR pacing (`Uzen v4.7`).
- **Paired Audio Priority & Adaptive WASAPI (`WinMac 6228e31`, `goodshepard / WinMac #111`):** Elevate audio mixer threads and process priority together (`WinMac 6228e31`: holds `186-188 / 187.5` blocks/s under CPU contention). Add opt-in adaptive WASAPI buffering (`WINMAC_SPATIAL_QUEUE=1`: `59-64 ms` target scaling to `85-96 ms` without client stop/reprime), cutting empty-buffer episodes `34 -> 6` over `370 s` on M1 Max.
- **M5 Max P13 Exit Wedge Confirmation (`0xjohnnydev #133`):** Independent M5 Max confirmation of exit-race GPU P13 wedge (`35 W` sustained even post-`SIGKILL` -> `0.24 W` after reboot), mitigated via a bounded `2 s` FIFO GPU-event drain on orderly exit.

### v3.10 `WINEMSYNC`, Power Assertions, DualSense USB & Thread Stacks (`dappermint`, `vodka-macos #12/#19`, `WinMac #236`, `srt54558 #365`, `ZverDVD #10`, `Triumviratus #9`)
- **`frankea/dappermint` Patched `WINEMSYNC=1`:** `4-way` **`366 -> 84 ms` (`4.36x`)**, `alertable` **`293 -> 61 ms` (`4.80x`)**; `0xjohnny #7` wineserver RPC drops **`~44% -> 0%`**. A `WINEMSYNC` mismatch across client and wineserver exits status `1`. Keep `WINEMSYNC=0` as an A/B diagnostic option for isolated lost-wakeup hangs (e.g. `fugegate/troy`).
- **Native Power Assertions (`vodka-macos #12`, merged):** Wine `NtSetThreadExecutionState` is a stub creating zero IOKit power assertion; create a native **`IOPMAssertionCreateWithName`** and verify via `pmset -g assertions`.
- **Spatial Audio Thread Leak & Startup Retry (`WinMac #236`, `ZverDVD #10`):** Open `WinMac #236` reports `1,506` leaked `audio_client_timer` threads over 2h tied to spatial-audio release ordering. Open `ZverDVD #10` retries full spatial audio buffers every `1 ms` up to `40 ms` to prevent startup audio corruption.
- **DualSense BT Backoff & Wired USB Channels 3-4 (`vodka-macos #19`, `srt54558 #365` merged):** `vodka-macos #19` adds a 30 s endpoint backoff for BT DualSense polling stutter. `srt54558 #365` uses wired USB channels 3-4 directly for voice-coil actuators (`validFlag0` bit `0x02` clear + `AudioHardwareCreateProcessTap` on macOS 15+).
- **Default Secondary `pthread` Stack (`Triumviratus #9`):** Secondary macOS pthreads default to **`512 KiB`**; allocate explicit larger stacks for deep shader/MoltenVK translation workers.
- **Quarantined Port-Specific Observations:** Wine loader `codesign` RT-fault elimination (`larp-macos`) and `CAShapeLayer zPosition=0` external-display fullscreen ordering (`srt54558 #310`) remain strictly **port-specific observations**, NOT general Darwin laws.

### v3.11 Compute PSO `100 ms` Budget, Monotonic Fence Recovery & CoreAudio Rebind
- **Cold Compute PSO Wait (`WinMac #456 + 5a3113f`, merged v0.1.14):** `WINMAC_COMPUTE_WAIT_MS=1000` dropped cold cache to `~1 FPS` for `45 s`. Fixed to `100 ms` dedicated `push_front` budget ignoring `<1 ms` Wine ticks (pass 32 `TABLES`: `0` gain).
- **Monotonic Queue Recovery (`larp-macos e337809 + 8383aee`):** Use monotonic `Instant` across `1 s` device checks and a single `AtomicBool` cleared under lock before publishing queues. Keep watchdog mechanics separate from degraded CPU fence signaling.
- **InnocentVictim & Fault-Log Filter (`WinMac #241/#463`):** Never permanently disable upscalers on `kIOGPUCommandBufferCallbackErrorInnocentVictim` (`0x5`); filter `iogpu=4` from fault-log caps.
- **CoreAudio Output Rebind (`srt54558 #355`, merged):** Register listener before taking snapshot and perform exclusive swap (live Bluetooth handoff unverified by maintainer).

### v3.12 Wine QoS Precedence Mapping, PSO Starvation, Thermal CPU Regressions & `nextDrawable()` Sync Stall
- **Wine `EPERM` Priority Inversion & `LIVE_COMPILE_SLOTS=2` Starvation (`WinMac #241/#598`):** `pthread_set_qos_class_self_np()` fails with `EPERM` on `52/52` UTILITY requests from Wine threads; unconditional `THREAD_PRECEDENCE_POLICY +31` inverted UTILITY from prio `36` to `62` until mapping UTILITY `-15` / BG `-31` (`8/8` readback, `trap-wine-qos-eperm-priority-inversion`). Combining `LIVE_COMPILE_SLOTS=2 + QOS=1` at `frame >= 1200` starved mesh PSOs (`25.86 -> 8.50 fps`, `dead-live-compile-slots2-qos-starvation`).
- **Shared-TDP Thermal Level 2 CPU Cliff (`WinMac #241 77ead6e`, M4 Max 36 GB):** `BARRIER_REACH=1` (`~3.3M` checks) added `+6-12 ms` CPU (`Frame-GPU 0.00 -> 6.10 ms`) under thermal level 2, dropping real FPS `28.88 -> 24.92` (`dead-barrier-reach-thermal-cpu`).
- **Native Address Waits & `SyncInterval=0` `nextDrawable()` Stall (`dttdrv/mullion #654/#666`, Apple9 M4 60 Hz):** Native WineMetal address waits (`392e6ac`) eliminate FEX/guest atomic spin stalls (`pat-winemetal-native-addr-wait`), while `SyncInterval=0` stock `CAMetalLayer.nextDrawable()` stalls `8.32-9.14 ms` vs `0.15-0.16 ms` offscreen (`bn-ft-mullion-nextdrawable-sync-stall`).

### v3.13 Game Mode .app Paradox, `AsyncPresentRing` + Metal 4 `status=5`, Present-When-Done & AGX `bug_type: 284` Map
- **The Game Mode `.app` Paradox (`WinMac #508` + `seedds/nxnative #349` + XNU `kern_resource.c`/`task.c`/`coalition.c` + FineWine):** Bare CLI `wine` never triggers macOS Game Mode; activation requires a game-flagged `.app` bundle declaring `LSApplicationCategoryType=public.app-category.games` and `LSSupportsGameMode=true`, which routes through `PRIO_DARWIN_GAME_MODE -> TF_GAME_MODE -> THREAD_GROUP_FLAGS_GAME_MODE`. On CPU-bound fanless M5 Air (`WinMac #508`), forcing Game Mode lifted rendered FPS **`+14.9%`** (`16.53 -> 19.00`, `0` overlap, p95 `78.3 -> 71.0 ms`) while reported GPU ms rose `+12.3 ms` (`32.67 -> 45.00 ms`). Conversely, on a GPU-bound M4 Pro (`nxnative #349`, AC power, `<4 W`), `gamepolicyd` issued **`Set DPS to 2`**, clamping GPU clocks from `618-1490 MHz` down to **`338 MHz`** after `45-180 s` (`9.5 -> 18.0 ms`). **Rule:** ship Game Mode strictly **opt-in**, always suppress `runningboardd` App Nap unconditionally via `NSProcessInfo beginActivityWithOptions:` (`NSActivityUserInitiatedAllowingIdleSystemSleep | NSActivityLatencyCritical`), validate `powermetrics` GPU MHz for **`>180 s`**, and measure true unioned GPU span `max(GPUEndTime) - min(GPUStartTime)` (per `WinMac #661` retraction: include capture, FG, and seed CBs before computing GPU busy %; `pat-game-mode-optin-appnap-union-span`, `trap-game-mode-dps2-gpu-clamp`).
- **`AsyncPresentRing` & Metal 4 `WMTCommandBufferStatusError == 5` Trap (`dttdrv/mullion #666/#705/#706`, masterhej + dttdrv M4 macOS 27.3):** `SyncInterval=0` blocks `8.3-9.1 ms/f` on CPU inside `CAMetalLayer.nextDrawable()` across both Metal 3 and Metal 4 (vs `0.15 ms` offscreen). Decoupling presentation into an off-thread `AsyncPresentRing` (`MULLION_ASYNC_PRESENT=1`) that retains the newest completed frame across drawable timeouts eliminates the CPU stall cleanly. **Critical Metal 4 bug (`#705`):** checking `status >= Committed` misclassifies `WMTCommandBufferStatusError == 5` as committed and publishes unwritten textures on `MTL4CommitOptions` allocation failure; gate strictly on **`Committed <= status <= Completed`** (`pat-async-present-ring-mtl4-present-done`, `trap-mtl4-status5-error-publish`).
- **Metal 4 Post-Completion Display Present (`WinMac #617 2b186a6`, merged v0.1.16):** Metal 4 `4 s` stalls stemmed from the display queue present blocking on an in-flight temporal upscaler; `WINMAC_MTL4_PRESENT_WHEN_DONE=1` commits presentation strictly post-completion (`pat-async-present-ring-mtl4-present-done`).
- **Exact AGX `bug_type: 284` Hang Decode Map & WindowServer Watchdog Escalation:** When triaging macOS `.ips` GPU reset logs (`bug_type: 284`), decode exact hardware domain codes: **`577`** = Tiler/TA lockup (`dm 1`), **`578`** = Fragment/3D lockup (`dm 2`), **`579`** = CDM/Compute lockup (`dm 3`), **`659`** = CDM Kill timeout (`restart_reason 9`, `dm 3`), **`673`/`674`/`675`** = MMU interrupt (`restart_reason 10`), and **`restart_reason 3`** = BIF0 page fault. **Escalation hazard:** 2 induced WindowServer `40 s` watchdog kills within `120 s` trigger a full macOS kernel panic (`trap-apple9-mtl4-alias-agx-hangs`).

### v3.14 Apple7 M1 Max `agx_background` `far=0x10` RTKit Panic Incident & Mono Convolution Reverb
- **Apple7 M1 Max `agx_background` `far=0x10` RTKit Panic Incident & 9-Arm Falsifiable Isolate Matrix (`WinMac #731` + Asahi AGX G13 notes + `nxnative #1789/#3164`):**
  - **Epistemic Calibration:** `WinMac #731` observed a confirmed macOS kernel panic (`GFX DATA ABORT - agx_background`, `far=0x10` NULL+0x10 dereference inside AGX RTKit background firmware) on an Apple7 M1 Max entering fullscreen + Game Mode under v0.1.18 ARM64 CrossArch. Do **NOT** treat this single RTKit firmware incident as justification for a universal Metal 4 ban on M1/M2!
  - **Mandatory Swapchain/Fullscreen Guardrail:** Before toggling fullscreen, resizing `CAMetalLayer.drawableSize`, or recreating MetalFX/FG buffers on Apple7/8, execute an explicit **GPU queue drain barrier** (`MTLSharedEvent` wait for all in-flight CBs to finish) AND set **`shouldResetHistory = YES`** (or `reset = YES` on `MTLFXTemporalScaler`) so no firmware workgroup touches torn-down swapchain or history surfaces mid-transition.
  - **Falsifiable 9-Arm Isolate Matrix (`hypothesis`, before blacklisting any API):** Cross-test **(1-3) Backend** (`Metal 3` vs `Metal 4` vs `Metal 4 + fullscreen drain`) x **(4-6) Presentation/Mode** (`Windowed` vs `AppKit Fullscreen / Direct-to-Display` vs `Fullscreen + Game Mode`) x **(7-9) Upscaler/Runtime** (`FG OFF / MetalFX OFF` vs `MetalFX Temporal + shouldResetHistory` vs `Rosetta vs CrossArch`), capturing panic `.ips` `far=`/`elr=` registers and `agx_background` firmware build strings to isolate whether the trigger is Game Mode `Set DPS`, Direct-to-Display swapchain transition, or Metal 4 command allocation.
- **Mono Convolution Reverb & Silent In-World Radios (`BareMetalVI #1168/#1169`, merged):** Pure ARM64 ports lacking Windows XAudio2/FMOD DSP modules drop room acoustics and in-world radio channels. Implementing clean-room **mono convolution reverb via overlap-add FFT spectra** (`#1168/#1169`) restores room reverb and previously silent in-world radios on macOS without external proprietary DSP dependencies.

### Four-Part 1-Hour Validation Protocol

1. **Storage Tier & `MTLIO` Sweep (15 min):** Per volume (internal base/Pro/external USB4), test `256 KiB / 1 MiB / 4 MiB` x `QD 1/2/4/8` with 1 shared `fd` (`F_NOCACHE`, 16 KiB aligned) vs misaligned perturbation vs `MTLIOCommandQueue` on raw/compatible assets. Record GB/s, CPU %, p99 asset-ready latency, and `vm_stat` UBC growth. Select lowest QD that meets streaming deadlines under live render load.
2. **Presentation, FG & Generation Fault Harness (15 min):** Hold scene/GPU load constant (`35/45/55 ms`) across: FG off, FG early-acquire, FG late-acquire, and FG late-acquire + `fg_inflight_drawables <= 1` (`displaySyncEnabled = YES`). Verify `nextDrawable` p99, `"Direct"` HUD mode, and `presentedTime` intervals. Inject a feedback error and a missing-completion timeout alongside null root CBV/SRV/UAV cases across 20 rebuild cycles; verify zero stuck waiters, zero fake frames counted, and stable `phys_footprint` / `currentAllocatedSize`.
3. **Passive Sync, Pipelining & Shared-TDP Soak (15 min):** On a thermally warm chassis (A/B/B/A), compare baseline spin-waits / `WFE` / synchronous submit against `0 us` spin (`[MTLSharedEvent waitUntilSignaledValue:timeoutMS:]` + `os_sync_wait_on_address` + guarded `atomic::wait` + `PAUSE -> YIELD`) and 1-ahead pipelining. Confirm higher sustained GPU MHz, lower hot-device p95/p99, `< 1%` encode-thread time in clock syscalls, and zero audible RT audio misses under GPU load.
4. **Wine Loader Signing & Multi-Thread Heap A/B (15 min, Wine/D3DMetal stacks):** On identical directories, RT policy, and shader caches, compare unsigned vs `codesign --force --sign -` loader (`codesign -dvv` + `log stream` filtering `oahd`/`MTLCompilerService`/`AMFI`/`Metal`), plus shared vs 32 TID-indexed `HEAP_NO_SERIALIZE` heaps on multi-threaded shader translation. Also inject a 50 ms dropped Win32 fence event to verify `wait_d3d12_fence_safe` recovers cleanly without hang or spin.

## 8. v3.17 Fanless 16 GB MacBook Air Thermal-Steady Tuning (`Hayt #152`)

- **Memory-Gated DirectStorage Memcache Trim (`Hayt #152`, `277fb96`, merged, `mac_verified`):** On **`ram_gb <= 18`** Macs (16 GB fanless MacBook Air and base 16-18 GB Apple Silicon SKUs, leaving `>= 24 GB` machines unchanged), disable DirectStorage **BCPack and zlib memcache pools (`MB = 0`)** to return hundreds of megabytes of anonymous/wired headroom to UMA and cut macOS compressor churn.
- **Thermal-Steady Equilibrium Objective (`P_sustained <= P_thermal`):** On fanless chassis, optimize for sustained thermal equilibrium (**`P_sustained <= P_thermal`**) rather than cold 30-second burst peaks. Validate every fanless Air optimization with **both cold-start AND 30-minute thermally saturated sustained ABBA** (see `tbdr-tile-sizing-indirect-icb.md` Section 4 for the verified negative GPU compute ICB compaction ABBA on fanless 16 GB Air, and `darwin-scheduler-present.md` Section 10 for the XNU `THREAD_PRECEDENCE_POLICY` QoS-erasure audit).

---

## 9. v3.18 Wine TCC Profile Isolation, CoreAudio `>768`-Frame Compounding Deadlock & DualSense BT Sniff-Mode Audio

### 9.1 Wine User-Profile TCC Symlink Isolation & `winemenubuilder.exe=d` (`FDS fa5682a`, `mac_verified`)
- Default Wine prefix initialization symlinks `Desktop`, `Documents`, `Downloads`, `Pictures`, `Music`, and `Videos` directly into macOS `~/...`, triggering intrusive TCC privacy prompts and exposing host user folders, while `winemenubuilder.exe` spawns background menu/association churn.
- **Fix (`FDS fa5682a`):** Replace Wine user-profile symlinks with isolated real directories inside the prefix and export **`WINEDLLOVERRIDES="winemenubuilder.exe=d"`** before first prefix boot.

### 9.2 CoreAudio / Wine 12 `>768`-Frame Period Compounding Deadlock (`WinMac #940`, `FDS coreaudio-zzz`, `HybridMac 80-sound`, WineHQ MR `11681`)
- **Root Cause (`mac_verified` + `guest_exact`):** On native ARM64 Wine 12, `winecoreaudio` reads the audio device's buffer period in the **device's native sample rate** (`44.1 kHz` or `16 kHz` Bluetooth HFP call mode) and applies it back in **stream `48 kHz` frames**. Every output reopen (e.g., switching AirPods <-> Mac speakers) compounds the period upward:
  - `44.1 kHz`: `557 -> 606 -> 660 -> 718 -> 781 -> ... -> 1,414` frames.
  - `16 kHz` (BT HFP): `1,536 -> 4,608` frames.
  Because the title's mixer-to-output ring holds `4 x 256`-frame blocks (`1,024` frames), any period **`> 768` frames** permanently deadlocks the mixer (waiting for room), output (waiting for audio), and main thread (waiting for mixer), freezing the frame with zero error until the title self-terminates ~30 s later.
- **Fix (`WinMac #940`, merged, `WINMAC_AUDIO_MAX_PERIOD=768`, all Apple families):** Whenever the queried device period exceeds `768` frames, reset the period to **`10 ms` (`480` frames @ `48 kHz`)** prior to opening the output; if the device refuses, route through the host's software audio queue. Across 12 virtual reopens on M5 Max macOS 27.3, `44.1 kHz` stayed `<= 733` frames and `16 kHz` stayed locked at `480` frames.

### 9.3 DualSense Bluetooth Sniff-Mode `~80 B` Ceiling & Pure-Rust CELT / `45 kHz` DAC Resampler (`WinMac #935`, `Hayt #210`, RFC 6716)
- **Bluetooth Sniff-Mode Bottleneck (`WinMac #935`, merged, Apple10 M5 Pro macOS 27.3.1):** macOS `bluetoothd` holds DualSense controllers in Bluetooth sniff mode (`7.5 ms` interval in Game Mode, `15 ms` outside), carrying **`~80 B` per interval**. A full **`547 B`** DualSense audio+haptics report (`200 B` Opus @ `160 kbps`, required every `21.3 ms`) takes `~50 ms` over sniff mode, dropping **`57%`** of controller speech.
- **Adaptive Narrow-Report Fallback & `AudioConverter` Effort-6 Lock (`WINMAC_DUALSENSE_BT_SHORT=auto` on Apple10):**
  - After 2 consecutive speaker reports taking `> 21.3 ms`, switch to **`60 B` Opus frames (`48 kbps`)** inside a **`142 B` speaker-only report** (detailed grip haptics pause while speaker plays), cutting speech loss **`57% -> 0%`** in fullscreen Game Mode (outside Game Mode, `15 ms` sniff still loses ~25% -> play fullscreen).
  - **CRITICAL `AudioConverter` Effort-6 Lock:** At default effort at `48 kbps`, macOS `AudioConverter` oscillates between CELT and hybrid modes, producing deep broken voices in the first second of playback. **Lock encoder complexity/effort to `6`** to force steady hybrid mode on narrow frames.
- **Pure-Rust Mono CELT + RFC 6716 Code-3 `200 B` Padding + `45 kHz` `16:15` Resampler (`Hayt #210`, `mac_verified`):** Removes external `libopus` / `AudioConverter` coupling by encoding mono CELT frames in pure Rust, padding to exact `200 B` DualSense packets via **RFC 6716 Code-3** framing, and performing polyphase **`48 kHz -> 45 kHz` (`16:15`)** resampling matched to the DualSense speaker DAC.
