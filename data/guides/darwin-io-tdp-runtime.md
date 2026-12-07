# Darwin DirectStorage, Shared-TDP Scheduling & Runtime Traps

> **Epistemic Boundary:** SSD streaming, shared-TDP throttling, and flag-word numbers come from Apple Silicon hardware studies (`gavamedia/deltafin` `appleHw.md`, `colibriMetal.md`, `ds4Metal.md` on M1 Max / M5 Max). Scheduler, `WFE`, `ppsync`, `AudioWorkInterval`, and JIT pool measurements come from `playportdev/playport` (`0142/0154/0157/0162/0163/0172/0180/0184`) on real DX11/DX12/Vulkan games. `EPERM` QoS, `MTLSharedEvent` spin, `libc++ std::atomic::wait`, and 1.7M/s DirectStorage spin-poll walls are directly verified in `ForjaVI`, `dttdrv/mullion`, and `BareMetalVI #953`. Validate all game-loop deltas via warm A/B/B/A on your target port.

## 1. DirectStorage on macOS: `F_NOCACHE pread` Directly into `[MTLBuffer contents]`

Console games stream multi-gigabyte compressed archives (`BCPack`, BC7, Zstd/Kraken) continuously while driving or moving across cells. Porting Linux/Windows file-I/O habits (`mmap`, `madvise(WILLNEED)`, POSIX `aio`, or letting the GPU page-fault a file-backed `bytesNoCopy` buffer) collapses NVMe throughput by **3x-10x** on Darwin XNU.

### Measured Apple Silicon Storage Ladder (M1 Max 8 TB SSD, macOS 26.5.2, `appleHw.md`)

| I/O Method on Darwin XNU | Measured Throughput | Why It Fails or Wins on macOS |
| :--- | :---: | :--- |
| Cold `mmap` page faults | `0.66 GB/s` | Serial single-page faults through XNU VM + UBC lock contention. |
| `mmap` + `MADV_SEQUENTIAL` | `0.69 GB/s` | Negligible improvement on cold streaming reads. |
| `posix_madvise(POSIX_MADV_WILLNEED)` | No-op | XNU ignores `WILLNEED` for regular file read-ahead. |
| Cold GPU fault on file-backed `bytesNoCopy` | `2.0 GB/s` | Letting Apple GPU demand-fault cold file pages stalls GPU queues (`2.0 GB/s` vs `242-275 GB/s` warm). |
| POSIX `aio` / `kqueue EVFILT_READ` | Capped / Broken | `kern.aiomax = 90` with only 4 kernel threads; `kqueue` always reports regular files as immediately ready. |
| `fcntl(F_RDADVISE)` + CPU read | `4.96 GB/s` | Better, but double-buffers through macOS Unified Buffer Cache (UBC), bloating RAM and triggering VM pressure. |
| **`4-8` thread `pread` + `F_NOCACHE` directly into `[MTLBuffer contents]`** | **`6.60-6.66 GB/s`** | **Saturates SSD** (`10x` cold `mmap`; random == sequential at `QD >= 4`; QD1 `0.38 ms / 1 MiB`, `0.57 ms / 2 MiB`; `colibriMetal` M5 Max `DIRECT=1` ran `~2x` faster than cached reads). Zero UBC pollution. |

### Reference DirectStorage Worker Pattern

Allocate a ring of 16 KiB-aligned `MTLResourceStorageModeShared | MTLResourceHazardTrackingModeUntracked` staging buffers, run 4-8 `QOS_CLASS_UTILITY` pthreads (`<= E-core + spare budget`, keeping P-cores clear for render/submit), open archives with `F_NOCACHE`, and land `pread` directly into `[mtlBuf contents]` before signaling the GPU consumer:

```c
#include <fcntl.h>
#include <unistd.h>
#include <stdint.h>
#include <errno.h>

int open_direct_archive(const char *path) {
    int fd = open(path, O_RDONLY);
    if (fd >= 0) {
        // Bypass macOS UBC page cache to prevent RAM bloat and swap feedback loops
        fcntl(fd, F_NOCACHE, 1);
    }
    return fd;
}

// Execute on 4-8 QOS_CLASS_UTILITY worker pthreads with 1-8 MiB chunks
// dst_mtl_contents MUST point inside a 16 KiB-aligned MTLStorageModeShared buffer
ssize_t pread_into_metal_staging(int fd, void *dst_mtl_contents, size_t len, off_t off) {
    uint8_t *p = (uint8_t *)dst_mtl_contents;
    size_t done = 0;
    while (done < len) {
        ssize_t n = pread(fd, p + done, len - done, off + (off_t)done);
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (n == 0) break;
        done += (size_t)n;
    }
    return (ssize_t)done;
}
```

### The macOS VM Compressor & Same-SSD Swap Death Spiral

Compressed game archives and BCn textures have high entropy and are **incompressible**. Once resident footprint exceeds `~80-85%` of free RAM (`appleHw.md`, `colibriMetal.md`, `osmates 0064`), XNU's VM compressor burns CPU trying to compress incompressible pages and starts paging swap **onto the exact same NVMe SSD** serving your `pread` asset stream.

- **Cap VRAM heap size (not only budget):** Report a heap size ceiling `<= 80-85%` of `recommendedMaxWorkingSetSize` (or `<= 0.55x` total RAM on 16-24 GB Macs to stay below the ~13.7 GiB IOGPU cliff; see `playport 0142` and the `mach-vm-uma` blueprint).
- **Sample memory strictly off the present thread:** Query `task_info(TASK_VM_INFO)` (`phys_footprint`) and `DISPATCH_SOURCE_TYPE_MEMORYPRESSURE` on a 1 Hz `QOS_CLASS_UTILITY` background thread and expose a relaxed `AtomicU64` to the HUD (`larp #1000` proved 250 ms present-thread walks cause 3-4 Hz judder at 20-30 GB). Never call `os_proc_available_memory()` on macOS (`API_UNAVAILABLE(macos)` / returns `0`).

---

## 2. The Shared-TDP Law & Passive Synchronization

On discrete PCs, burning 100% of one CPU core in a spin-wait loop leaves GPU power untouched. On Apple Silicon, **CPU and GPU share one SoC thermal and power envelope**:

1. **Active CPU spin triples GPU kernel time (`colibriMetal.md`, M5 Max):** A ~97% active CPU spin-wait starved shared SoC TDP and inflated GPU kernel time from **`76 s -> 223 s` (`-39%` throughput)**. Switching to passive waiting restored GPU clocks immediately (`223 s -> 85 s`), and overlapping async I/O workers cut wake overhead (`84 s -> 44 s`).
2. **Never lower x86 `PAUSE` to ARM64 `WFE` (`playport 0162/0163`):** Compiling `PAUSE -> WFE` raised mean FPS `+8.7%` in Witcher 3, **but quintupled `>150 ms` frame hitches (`3-4 -> 18-26`, p99 `108 -> 175 ms`, spikes to `400-600 ms`)** because XNU bills `WFE` as running time and stretches spin counts ~100x. Always compile `PAUSE -> YIELD`, and evaluate scheduler changes on hot-device p99 tail latency, never average FPS alone.
3. **`libc++ std::atomic::wait` hidden syscall burn (`mullion 54b0c9abc`):** Darwin `libc++` calls `high_resolution_clock` (`mach_continuous_time` / Wine `QueryPerformanceCounter`) *before* checking the atomic value, burning **10-20% of the command-encoding thread** (`9.2-14.7% __wine_syscall_dispatcher` + `1.6-5.3% mach_continuous_time`). Always pre-check before sleeping:
   `if (val.load(order) == old) val.wait(old, order);`
4. **`MTLSharedEvent` premature-wake spin (`ForjaVI 715687658`):** `MTLSharedEvent` can wake a waiting thread before `completedHandler` stores the completion word, spinning `7M` calls / `5 s` (burning `34/35 ms` per frame on one core). Add a `30 us` backoff (`usleep(30)` / `nanosleep`) on the fallback spin.

### Replacing Windows `WaitOnAddress` / `Sleep(0)` with Darwin `os_sync_wait_on_address`

`BareMetalVI #953` logged **1.7M/s DirectStorage spin-polls** causing XNU E-core demotion. Profile hot `Sleep(0)` / `Sleep(1)` call sites (gaps `< 100 us`) and replace polling loops with macOS 14.4+'s public `<os/os_sync_wait_on_address.h>` futex API (adopted by LLVM `libc++` `#146142` in place of private `__ulock_wait`):

```c
#include <errno.h>
#include <stdatomic.h>
#include <stdint.h>
#include <mach/mach_time.h>
#include <os/os_sync_wait_on_address.h>

// Valid ONLY for 4-byte or 8-byte aligned Win32 WaitOnAddress targets (macOS 14.4+).
// NEVER widen 1-byte or 2-byte Win32 targets to an adjacent 4-byte word (neighbor writes
// break equality semantics); route 1/2-byte WaitOnAddress through an address-keyed wait
// table with an epoch counter + mutex/condvar instead.
int darwin_wait_on_address_u32(_Atomic uint32_t *addr, uint32_t undesired, uint64_t deadline_mach) {
    for (;;) {
        uint32_t cur = atomic_load_explicit(addr, memory_order_acquire);
        if (cur != undesired) return 0;

        int ret = (deadline_mach == UINT64_MAX)
            ? os_sync_wait_on_address(addr, cur, sizeof(uint32_t), OS_SYNC_WAIT_ON_ADDRESS_NONE)
            : os_sync_wait_on_address_with_deadline(
                  addr, cur, sizeof(uint32_t), OS_SYNC_WAIT_ON_ADDRESS_NONE,
                  OS_CLOCK_MACH_ABSOLUTE_TIME, deadline_mach);

        if (ret >= 0) return 0;
        if (errno == EINTR || errno == EFAULT) continue; // Retry on transient EINTR/EFAULT
        if (errno == ETIMEDOUT) return ETIMEDOUT;
        return errno;
    }
}
```

**Three mandatory synchronization rules:**
- **No priority-inversion avoidance:** Apple explicitly documents that `os_sync_wait_on_address` has **no priority-inversion inheritance**. Use it for `WaitOnAddress`, events, and semaphores, but map ownership locks (`CRITICAL_SECTION`, exclusive `SRWLOCK`) to `os_unfair_lock` or `pthread_mutex_t`.
- **Wine `ppsync` (`playport 0157`):** Keying userspace ntsync waits by **TID** with system-APC wake cuts Wine sync round-trips from **`425 -> 9 IPCs/frame` (`-40 mW`)** while keeping Windows named-pipe RPC intact.
- **1-3 us GPU -> CPU notification without multi-core spin (`ds4Metal.md`):** Where `MTLSharedEvent.signaledValue` polling costs `10-20 us`, append a 1-thread compute micro-kernel writing a monotonic sequence word into `Shared` RAM watched by **one** `QOS_USER_INTERACTIVE` thread (`1-3 us` arrival), and keep CPU -> GPU gates inside the **same command buffer** via `encodeWaitForEvent:` (avoids CB splitting and DVFS clock-downs; proven with 86 gates in 1 CB).

---

## 3. P/E-Core Budgeting, Wine QoS `EPERM`, Audio RT & Dual-Mapped JIT

### P/E-Core Auto-Budgeting & Wine `EPERM`

| Environment | How to Query / Set Thread Priority | Hard Ceiling |
| :--- | :--- | :--- |
| **Core discovery (all stacks)** | `sysctlbyname("hw.perflevel0.physicalcpu", ...)` (P-cores) and `hw.perflevel1.physicalcpu` (E-cores). | Intercept hardcoded console `SetThreadGroupAffinity` bitmasks (which pin 5 recording threads to cores 8..12). |
| **Pure ARM64 / Native Metal** | `pthread_set_qos_class_self_np(QOS_CLASS_USER_INITIATED, 0)` for render/submit/hot workers; `QOS_CLASS_UTILITY` for BCPack/detile/reaper; `QOS_CLASS_BACKGROUND` for background shader specialization. | **Strictly `<= P-core count`** at high priority. Promoting 10 threads on a 6 P-core M2 Pro spiked `<5 FPS` frames from `0% -> 11%` (`ForjaVI`). |
| **Hybrid Wine + Direct Metal** | `pthread_set_qos_class_self_np` returns **`EPERM`** on Wine threads (`ForjaVI 272b98b5d`). Use Win32 `SetThreadPriority(THREAD_PRIORITY_HIGHEST)` instead (Darwin maps Mach priority to core class). | Same `<= P-core count` hard cap; keep detiling, `pread` workers, and audio decode off P-cores. |

### Isolated Real-Time Audio Producer (`playport 0172`)

Under sustained GPU/thermal clamp, normal-priority audio producers starve (measured `44-47%` underruns in open-world workloads). Fix without destabilizing Core Audio:
1. Promote **only** a verified steady audio producer (observed `32` consecutive `GetBuffer` calls post-`Start`).
2. Assign `THREAD_TIME_CONSTRAINT_POLICY` (`10 ms` period / `5 ms` computation / `10 ms` constraint) inside **its own `AudioWorkIntervalCreate`** — **never** join `RemoteIO`'s workgroup.
3. Attach an 80% CPU utilization auto-demote guard with hysteresis so a runaway guest thread cannot lock up the audio engine.

### Zero-Footprint Dual-Mapped JIT Pools (`playport 0184`) & Elastic VA (`playport 0180`)

- **RX-First JIT Fault-In (Mandatory for `MADV_FREE_REUSABLE`):** On dual-mapped JIT pools (`RX` blessed mapping + `RW` `mach_vm_remap` alias), calling `madvise(..., MADV_FREE_REUSABLE)` via the `RW` alias removes untouched pages from `phys_footprint` (`695 MiB` saved in Hollow Knight). **Trap:** re-faulting a reclaimed page via the `RW` alias first clears XNU's `PMAP_OPTIONS_XNU_USER_DEBUG` (`vme_xnu_user_debug`), breaking execution on jump! Always execute:
  1. Cancel `MADV_FREE_REUSABLE` (`MADV_FREE_REUSE`).
  2. **Read/touch the page through the `RX` view first** (restores `PMAP_OPTIONS_XNU_USER_DEBUG`).
  3. Write generated code via the `RW` alias and call `sys_icache_invalidate(rx_ptr, len)`.
- **Elastic VA Reservations (`playport 0180`):** For 64-bit titles with huge sparse VA reserves, lend untouched tails of `>= 256 MiB` reservations *only* after a real address placement failure, keeping `max(2 * committed, committed + 64 MiB)` plus a `32 MiB` `PROT_NONE` guard.
- **CPU Vector Hygiene (AMX vs NEON, `appleHw.md`):** On M1 Max, 8-thread hand NEON (`105.7 GB/s`) beats Accelerate/AMX `cblas_sgemv` (`29.9 GB/s`) by **`3.5x`** on bandwidth-bound CPU workloads. Reserve AMX (`1.62 TFLOPS` FP32 `sgemm`) strictly for compute-bound batches (`M >= 32-64`).
- **ARM64 Silent Integer Div-by-Zero (`mullion e620f296e`):** Unlike x86 `#DE`, ARM64 integer division by zero silently returns `0`, masking uninitialized runtime/SIMD-width fields until downstream corruption occurs. Assert non-zero divisors before replay/dispatch initialization.

---

## 4. One-Hour Validation Protocol

1. **Storage Streaming A/B (15 min):** On a cold file cache (or freshly opened multi-GB archive), benchmark `mmap` vs `4/6/8`-thread `F_NOCACHE pread` into a `MTLStorageModeShared` buffer (`1-4 MiB` chunks). Log GB/s, `vm_stat` / `phys_footprint` delta, and GPU first-use latency. Pass criteria: `>= 4 GB/s` sustained on internal Apple SSD with zero UBC growth and zero GPU cold-fault stall.
2. **Shared-TDP & Tail-Latency Soak (30 min):** Run a 5-10 min warm thermal-steady-state loop comparing baseline spin-waits / `WFE` against `YIELD` + `os_sync_wait_on_address` + guarded `atomic::wait`. Capture `metalperftrace --last 5m` or Instruments (`Time Profiler` + `Metal System Trace`). Pass criteria: higher sustained GPU MHz, lower GPU ms, `< 1%` encode-thread time in `mach_continuous_time` / `__wine_syscall_dispatcher`, and strictly lower hot-device p95/p99 frame time (zero increase in `>150 ms` hitches).
3. **Audio & Memory-Pressure Check (15 min):** Under full GPU load, confirm zero audible underruns with isolated `AudioWorkIntervalCreate` and verify that memory HUD polling adds `0.0 ms` to the present thread (`1 Hz` `QOS_CLASS_UTILITY` reader).
