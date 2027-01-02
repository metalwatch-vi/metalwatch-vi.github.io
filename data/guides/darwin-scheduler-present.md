# Darwin/XNU Scheduling, Rosetta Faults, Wine Exit & Split Present

> **Blueprint `v1.4` · `Playbook v3.18` · `Schema 2.1` (Updated 2027-01-02):** Losslessly split from `darwin-io-tdp-runtime.md` and expanded with primary-source v3.14-v3.18 audits of upstream Wine (`dlls/ntdll/unix/server.c`, `server/process.c`, `server/thread.c`, MR `!12598`), XNU (`syscall_subr.c`, `sched_prim.c`, `priority.c`, `thread_policy.c`, `sched_clutch_edge.md`), `darwin-libpthread/src/pthread.c`, `libsyscall/mach/thread_act.c`, and Apple Metal 3/4 documentation (`apple_docs`/`guest_exact`). Console measurements come from `mac_verified` traces (`srt54558 #87/#114/#166/#182/#286`, `BareMetalVI #1019/#1173/#1256/#1257`, `larp-macos §4.14/#20/#21/8b8de943/c97f36c`, `WinMac #3/#10/#623/#625/#949/3dda229`, `Hayt #69/#152/#169`, `FDS c090c0e`, `BetterXen #904`, `ForjaVI 272b98b5d`, `zzoko 0020`). Adjacent evidence (`mac_verified_adjacent`) names its workload (`dttdrv/mullion #540/#718`, `MetalSharp-Wine #402/#403/#407`, `AnyPS5-ARM #246`, `KosmicKrisp`). Split Present (`Mullion #744/#666`), `CAMetalLayer` 3-drawable cap, `HedgehogWSI`, `MastLayer`, ANE XPC offload, and VRR/ProMotion pacing now live losslessly in sibling blueprint **`fg-ane-vrr-pacing.md`**. For DirectStorage NVMe I/O, AGX `BIF0`, CoreAudio, DualSense, and shared-TDP governance, see **`darwin-io-tdp-runtime.md`**.

---

## 1-2. Split Present, `CAMetalLayer` 3-Drawable Cap & VRR Pacing (Moved to `fg-ane-vrr-pacing.md`)

All offscreen-first split present (`Mullion #744/#666/#705/#706`, `WinMac #617`), `CAMetalLayer` 3-drawable cap & `fg_inflight_drawables <= 1` (`srt54558 8ed3a75`/`b58d4e1`), `HedgehogWSI v0.6.0-v0.6.2` double-buffered latency / GPU-bound offscreen-ring counterexample, `Hayt #101` notched `MastLayer` scaling, `CAMetalDisplayLink`, Direct-to-Display, and VRR/ProMotion/LPM pacing (`Hayt #231/#241`, `HybridMac #141/#174`, `FDS fd7b063`/`52fd5ed`) now live losslessly in sibling blueprint **`fg-ane-vrr-pacing.md`**.

---

## 3. Wine `484.375 ms` SIGKILL Shutdown Guillotine & Bounded `DLL_PROCESS_DETACH` Drain (`Mullion #718`)

### Exact 4-Stage Upstream Wine Teardown Trace (`guest_exact`, Wine `dlls/ntdll/unix/server.c` & `server/process.c`)
**Epistemic Precision:** Async Wine shutdown does **NOT** by itself prove on-disk `MTLBinaryArchive` format corruption; rather, upstream Wine arms a sub-half-second `SIGKILL` timer **before** libc `atexit()` / C++ static destructors execute, silently dropping queued shader-store / archive flush writes that have not yet finished on background queues!

1. **Stage 1 (`RtlExitUserProcess` -> `NtTerminateProcess(0)`):** Suspends sibling guest threads cleanly while the exiting thread remains alive.
2. **Stage 2 (`LdrShutdownProcess` -> `DllMain(DLL_PROCESS_DETACH, reserved != NULL)`):** Runs synchronously inside the guest process **BEFORE** `wineserver` is told the process is dying.
3. **Stage 3 (`NtTerminateProcess(GetCurrentProcess())` -> `process_exit_wrapper()` in `dlls/ntdll/unix/server.c`):** Sends `terminate_process` and **closes `fd_socket` to `wineserver` BEFORE invoking libc `exit()`** (which is where Unix `atexit()`, Objective-C `+unload`, and C++ static destructors live!).
4. **Stage 4 (`wineserver` `server/process.c` `start_sigkill_timer`):** Seeing `fd_socket` closed, `wineserver` arms an exponential `SIGKILL` timer starting at `TICKS_PER_SEC / 64` (`15.625 ms`) and doubling across 5 steps:
   `15.625 -> 46.875 -> 109.375 -> 234.375 -> 484.375 ms` -> **`SIGKILL`!**
   Any `MTLBinaryArchive` / SQLite / LMDB / shader-store writer running from `atexit()` or an async GCD queue is unconditionally killed at `484.375 ms`, silently losing cached pipelines compiled during the session.

### Safe Bounded Drain Pattern (`mac_verified_adjacent`, `dttdrv/mullion #718` merged 2026-12-26)
Drain shader-store queues during **`DLL_PROCESS_DETACH` (Stage 2)**, while `wineserver` has not yet started the `484.375 ms` kill timer, strictly obeying Win32 loader-lock hygiene (ZERO Win32 heap/COM/Wait calls inside `DllMain`):

```c
// Guest DLL side (d3d12 / dxgi / graphics bridge): run BEFORE Stage 3 closes fd_socket
BOOL WINAPI DllMain(HINSTANCE hinst, DWORD reason, LPVOID reserved) {
    if (reason == DLL_PROCESS_DETACH && reserved != NULL) {
        // Process termination path: invoke Unix-side bounded drain directly.
        // ZERO Win32 locks, ZERO LoadLibrary, ZERO COM calls inside DllMain!
        struct drain_params params = { .timeout_ms = 10000 };
        __wine_unix_call(unix_handle, unix_shader_cache_drain, &params);
    }
    return TRUE;
}
```

```objc
// Unix-side implementation (no Win32 loader lock dependency):
NTSTATUS unix_shader_cache_drain(void *args) {
    const uint32_t timeout_ms = ((struct drain_params *)args)->timeout_ms;
    // 1. Atomic latch prevents late enqueues after teardown begins
    if (atomic_exchange(&g_cache_detached, true)) return STATUS_SUCCESS;

    // 2. Enqueue a barrier marker on the dedicated serial QOS_CLASS_UTILITY writer queue
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    dispatch_async(g_cache_io_queue, ^{
        flush_pending_shader_deltas_atomic(); // .tmp.<pid> + F_BARRIERFSYNC + rename(2)
        dispatch_semaphore_signal(done);
    });

    // 3. Bounded wait (10 s default): never hang shutdown infinitely
    dispatch_time_t deadline = dispatch_time(DISPATCH_TIME_NOW, (int64_t)timeout_ms * NSEC_PER_MSEC);
    long timed_out = dispatch_semaphore_wait(done, deadline);
    return timed_out ? STATUS_TIMEOUT : STATUS_SUCCESS;
}
```

- **Crash-Proof Persistence Companions:** Combine the `DLL_PROCESS_DETACH` drain with **(a)** periodic runtime checkpoints (e.g., every 30-60 s or after N new PSOs) so hard crashes/power loss never lose hours of compiles, and **(b)** atomic write-then-replace (`open("<path>.tmp.<pid>")` -> `write` -> `fcntl(fd, F_BARRIERFSYNC)` -> `close` -> `rename(2)`), guaranteeing readers never observe a half-written cache file even if `SIGKILL` lands mid-flush.

---

## 4. Darwin `sched_yield()` -> `swtch_pri(0)` 10 ms `DEPRESSPRI` Trap & `PTHREAD_YIELD_TO_ZERO=0` (`WinMac #623`)

### Exact XNU Kernel Path (`apple_docs`, XNU `syscall_subr.c`, `sched_prim.c`, `priority.c` & `darwin-libpthread/src/pthread.c`)
On Linux, `sched_yield()` moves the thread to the back of its current priority runqueue. On **Darwin XNU**, `sched_yield()` / `pthread_yield_np()` calls Mach trap **`swtch_pri(0)`**, which enters `thread_switch` with `SWITCH_OPTION_DEPRESS` (`TH_SFLAG_DEPRESS`):
- **Priority Floor Collapse:** `TH_SFLAG_DEPRESS` forces the thread's scheduled priority down to **`DEPRESSPRI = 0`** for one full scheduler quantum (`DEFAULT_PREEMPTION_RATE = 100` -> **`std_quantum = 10 ms`**).
- **Overrides Kernel Mutex Promotions:** While depressed to `DEPRESSPRI = 0`, even priority-inheritance boosts from contending mutexes are suppressed until the 10 ms depression timer expires (or another thread explicitly wakes/boosts via `SWITCH_OPTION_WAIT`). Under moderate core contention, every Win32 `SwitchToThread()` / `Sleep(0)` / spin-yield parks the caller for up to **10 ms**.
- **Two Related XNU Scheduling Traps to Avoid:**
  1. **`SWITCH_OPTION_DEPRESS` with `0` ms duration:** Passing `0` to `thread_switch(..., SWITCH_OPTION_DEPRESS, 0)` depresses **indefinitely** until another thread wakes it (unbounded starvation trap!).
  2. **`DARWIN_BG` (`PRIO_DARWIN_BG` / `QOS_CLASS_BACKGROUND`):** Applies `bg_shift = -5` (`32x` timer coalescing) and hard E-core/I/O throttling; never place render, audio, or frame-pacing threads in `DARWIN_BG`.

### Zero-Rebuild A/B Switch & Verified Fixes (`apple_docs` + `mac_verified`, `WinMac #623` & Wine MR `!12598`)
1. **Apple's Hidden `PTHREAD_YIELD_TO_ZERO=0` A/B Test (`darwin-libpthread/src/pthread.c`):** Apple's `libpthread` checks environment variable **`PTHREAD_YIELD_TO_ZERO`** at process initialization. Setting `PTHREAD_YIELD_TO_ZERO=0` switches `sched_yield()` / `pthread_yield_np()` off the `swtch_pri(0)` depress path, giving an instant **zero-rebuild A/B test** to verify whether a stuttering port is suffering `DEPRESSPRI` 10 ms parks!
2. **Wine MR `!12598`:** Removes redundant `sched_yield()` calls issued right before `Sleep()` / short waits in upstream Wine.
3. **`WinMac #623` (`WINMAC_SHORT_YIELD=1`, `mattvicemusic` + `Sharka` M1 Pro / M5):** Replacing `sched_yield()` (`swtch_pri(0)`) with non-depressing Mach **`swtch()`** plus a bounded **`<= 50 us` `mach_wait_until()` micro-nap** on repeated polling loops cut wake lateness on M5/M1 Pro from **`6.8 ms -> 65 us`** and dropped tight-polling CPU from **`100% -> 3-4%`**, avoiding both 10 ms `DEPRESSPRI` stalls and shared-TDP spin-burn!

### Recommended 4-Stage Apple Silicon Spin-Backoff Ladder
1. **Stage 1 (`0 - 2 us`, 1-16 iterations):** `yield` / `isb` (ARM64) or `pause` (x86-64 under Rosetta). **Do NOT use `WFE`** in busy loops (`playport 0162/0163` spiked `>150 ms` hitches `3-4 -> 18-26/90 s`).
2. **Stage 2 (`2 - 10 us`, 1-4 iterations):** Non-depressing Mach **`swtch()`** (yields to equal/higher runnable threads WITHOUT setting `TH_SFLAG_DEPRESS`).
3. **Stage 3 (`10 - 200 us`, bounded polling):** Short **`mach_wait_until(mach_absolute_time() + ticks_for_25_to_50us)`** micro-nap (preserves shared-TDP budget at `~3-4%` CPU with `~65 us` wake precision).
4. **Stage 4 (`> 200 us` / blocking waits):** Kernel futex **`os_sync_wait_on_address`** (macOS 14.4+, `darwin-io-tdp-runtime.md`) or **`[MTLSharedEvent waitUntilSignaledValue:timeoutMS:]`**.

---

## 5. Rosetta 2 `com.apple.rosetta.exceptionserver` Rank-31 Starvation (`WinMac #625`)

### Exact XNU Clutch / Edge Scheduler Priority Table (`apple_docs`, XNU `sched.h`, `thread_policy.c`, `sched_clutch_edge.md`, Wine `server/thread.c`)
Under Rosetta 2, **every** guest `SIGSEGV` / write-watch / `PAGE_GUARD` page fault routes through a **single process-wide Mach exception-server thread** named `com.apple.rosetta.exceptionserver`. By default, Rosetta spawns it at `BASEPRI_DEFAULT` (rank `31`), placing it far below Wine `HIGHEST` worker threads:

| Thread Role | XNU Priority Rank | XNU Clutch Bucket | Worst-Case Execution Latency (`WCEL`) | Consequence Under Heavy CPU Load |
| :--- | :---: | :--- | :---: | :--- |
| **`com.apple.rosetta.exceptionserver` (default)** | **`31`** (`BASEPRI_DEFAULT`) | `TH_BUCKET_SHARE_DF` | **`75 ms`** | Starves behind Wine workers; faults stall **up to `216-240.6 ms`**! |
| Wine `THREAD_PRIORITY_HIGHEST` workers | **`40 - 49`** | `TH_BUCKET_SHARE_FG` | **`0 ms`** | Continuously preempt the single Rosetta fault server. |
| **Promoted `exceptionserver` (`WINMAC_FAULT_PRIORITY=1`)** | **`63`** (`MAXPRI_USER`) | **`TH_BUCKET_FIXPRI`** | **`0 ms` (Fixed)** | Preempts normal/FG timeshare workers; drains faults in **sub-ms**. |

### Public Entitlement-Free Mach API Pattern (`WinMac #625` + Full Port/VM Cleanup)
Check `sysctl.proc_translated == 1` first (skip on native ARM64!), enumerate `task_threads()`, match `THREAD_EXTENDED_INFO.pth_name == "com.apple.rosetta.exceptionserver"`, and apply `THREAD_EXTENDED_POLICY` (`timeshare = 0`) + `THREAD_PRECEDENCE_POLICY` (`importance = 32` -> `31 + 32 = 63`):

```c
#include <mach/mach.h>
#include <sys/sysctl.h>
#include <string.h>

static bool is_rosetta_translated(void) {
    int ret = 0;
    size_t sz = sizeof(ret);
    return (sysctlbyname("sysctl.proc_translated", &ret, &sz, NULL, 0) == 0) && (ret == 1);
}

bool promote_rosetta_exception_server(void) {
    if (!is_rosetta_translated()) return false;

    thread_act_array_t threads = NULL;
    mach_msg_type_number_t count = 0;
    if (task_threads(mach_task_self(), &threads, &count) != KERN_SUCCESS) return false;

    bool promoted = false;
    for (mach_msg_type_number_t i = 0; i < count; ++i) {
        thread_extended_info_data_t ext;
        mach_msg_type_number_t ext_cnt = THREAD_EXTENDED_INFO_COUNT;
        if (thread_info(threads[i], THREAD_EXTENDED_INFO, (thread_info_t)&ext, &ext_cnt) == KERN_SUCCESS) {
            if (strcmp(ext.pth_name, "com.apple.rosetta.exceptionserver") == 0) {
                thread_extended_policy_data_t ep = { .timeshare = 0 };
                thread_precedence_policy_data_t pp = { .importance = 32 }; // 31 + 32 = 63 (MAXPRI_USER)
                kern_return_t kr1 = thread_policy_set(threads[i], THREAD_EXTENDED_POLICY,
                                                      (thread_policy_t)&ep, THREAD_EXTENDED_POLICY_COUNT);
                kern_return_t kr2 = thread_policy_set(threads[i], THREAD_PRECEDENCE_POLICY,
                                                      (thread_policy_t)&pp, THREAD_PRECEDENCE_POLICY_COUNT);
                promoted = (kr1 == KERN_SUCCESS && kr2 == KERN_SUCCESS);
            }
        }
        mach_port_deallocate(mach_task_self(), threads[i]);
    }
    vm_deallocate(mach_task_self(), (vm_address_t)threads, (vm_size_t)count * sizeof(thread_t));
    return promoted;
}
```

### Epistemic Calibration, `tep_qos_clamp` Caveat & Native ARM64 Contrast
- **Measured Tail-Latency Win vs Neutral Game FPS Control (`WinMac #625`):** Under saturated worker contention, promoting `com.apple.rosetta.exceptionserver` to rank 63 collapsed synthetic fault worst-case tail latency from **`216 ms -> 0.3 ms`** (`26 us` avg) and **`240.6 ms -> 0.13 ms`** (`p99 2,003 -> 40.6 us`). However, controlled live-game testing on M5 Pro showed **neutral mean FPS** when CPU contention was not starving the fault server. **Do NOT claim priority 63 guarantees universal game FPS gains:** ship strictly as an opt-in tail-latency / stutter mitigation (`WINMAC_FAULT_PRIORITY=1`) and measure p99 hitch impact on constrained P-core Macs!
- **CRITICAL XNU `tep_qos_clamp` / App Nap Override Caveat (`apple_docs`, XNU `thread_policy.c`):** If `runningboardd` / App Nap applies a task QoS clamp (`tep_qos_clamp != THREAD_QOS_UNSPECIFIED`), XNU **ignores `THREAD_PRECEDENCE_POLICY.importance`** and clamps the thread back down! Always pair with process-wide **`NSProcessInfo beginActivityWithOptions:(NSActivityUserInitiated | NSActivityLatencyCritical)`** (`darwin-io-tdp-runtime.md`) so App Nap never neuters the promotion.
- **Native ARM64 CrossArch / FEX Contrast:** Native ARM64 Wine 12 + CrossArch / FEX delivers write-watch and guard faults **in-thread** (eliminating the single-thread `exceptionserver` bottleneck altogether; instead, enforce `NotifyMemoryProtect` spinlock separation and `ResetToConsistentState` ARM64 unwind fixes per `aot-hw-tso-post-rosetta.md`).

---

## 6. Wine & D3DMetal Runtime Traps: Fence Recheck, Per-Thread Heaps & Loader Signing

*(Losslessly migrated from `darwin-io-tdp-runtime.md` Section 4.)*

### D3DMetal Lost-Wakeup Fence Recheck (`mac_verified`, `larp-macos §4.14` + `apple_docs`)
D3D12 fences under D3DMetal can reach their target `GetCompletedValue()` while the Win32 `HANDLE` registered via `SetEventOnCompletion` fails to wake the waiting thread (race between `MTLSharedEvent.notifyListener:` GCD dispatch and Win32 event signaling, or non-monotonic `Signal(0)` resets). Waiting on `WaitForSingleObject(INFINITE)` hangs permanently.

```cpp
// Run on a dedicated wait worker (never present thread). Bounds wait without busy-spinning.
HRESULT wait_d3d12_fence_safe(ID3D12Fence *fence, uint64_t target, HANDLE hEvent,
                              HANDLE hCancelEvent, uint64_t max_wait_ms,
                              std::atomic<uint64_t> &lost_wakeups) {
    uint64_t cur = fence->GetCompletedValue();
    if (cur == UINT64_MAX) return DXGI_ERROR_DEVICE_REMOVED;
    if (cur >= target) return S_OK;

    HRESULT hr = fence->SetEventOnCompletion(target, hEvent); // Register ONCE per target
    if (FAILED(hr)) return hr;
    cur = fence->GetCompletedValue();
    if (cur == UINT64_MAX) return DXGI_ERROR_DEVICE_REMOVED;
    if (cur >= target) return S_OK;

    HANDLE handles[2] = { hEvent, hCancelEvent };
    DWORD nHandles = hCancelEvent ? 2 : 1;
    uint32_t step_ms = 2; // Stepped passive backoff: 2 -> 4 -> 8 ms (initial tuning baseline)
    uint64_t t0 = monotonic_ms();
    for (;;) {
        uint64_t elapsed = monotonic_ms() - t0;
        if (elapsed >= max_wait_ms) return DXGI_ERROR_DEVICE_HUNG;
        DWORD slice = (DWORD)std::min<uint64_t>(step_ms, max_wait_ms - elapsed);
        DWORD r = WaitForMultipleObjects(nHandles, handles, FALSE, slice);
        if (r == WAIT_OBJECT_0 + 1) return E_ABORT; // Generation canceled
        if (r == WAIT_FAILED) return HRESULT_FROM_WIN32(GetLastError());

        cur = fence->GetCompletedValue();
        if (cur == UINT64_MAX) return DXGI_ERROR_DEVICE_REMOVED;
        if (cur >= target) {
            if (r == WAIT_TIMEOUT) lost_wakeups.fetch_add(1, std::memory_order_relaxed);
            return S_OK; // Retain hEvent ownership until pending listener callback drains
        }
        step_ms = std::min<uint32_t>(step_ms * 2, 8);
    }
}
```

For titles that reset fences via `Signal(0)`, wrap `ID3D12Fence` with a monotonic epoch translator so underlying `MTLSharedEvent` values never go backward.

### Per-Thread Wine Heaps (`123 s -> 57 s`) & Hidden macOS Multi-Threading Lock Convoys
- **Wine `RtlAllocateHeap` Serialization (`apple_docs` / Wine `ntdll/heap.c` + `mac_verified`, `larp-macos`):** Wine's fallback path acquires a per-heap `RTL_CRITICAL_SECTION` (`heap_lock`), serializing multi-threaded shader translation on `GetProcessHeap()`. Giving workers 32 TID-indexed private heaps (`HeapCreate(HEAP_NO_SERIALIZE, ...)`, tracking owning heap for frees) cut 12-thread translation of 244 compute shaders from **`123.0 s -> 57.3 s` (`-53.4%`)** and 16-thread translation from **`135.8 s -> 51.5 s`** on M4 Max (`1` thread unchanged at `19.3` vs `19.4 s`). (Measure separately from AIR/PSO compilation and frame time.)
- **Six Multi-Threading, Wine, D3DMetal & Lifetime Traps on macOS:**
  1. **Single `MTL4Compiler`, `cores-1` Compile Pool & Prewarming (`KK_WORKAROUND_11`, `mullion #540`, `BetterXen #904`):** Strictly **1 `MTL4Compiler` per `MTLDevice`** (`air-mtlb-archives.md`, `FB22683138`); cap shader compiler threads to **`cores - 1` at below-normal priority (`mullion #540`)** to prevent game-thread CPU starvation, and launch background `-O3` PSO prewarming `45-163 s` ahead (`#904`).
  2. **Mandatory `@autoreleasepool` & `ulimit -n 10240` (`BareMetalVI #1019`):** Wrap raw pthreads/Wine threads in `@autoreleasepool` (`600+ MiB/min` leaks without) and raise `ulimit -n 256 -> 10240`.
  3. **D3DMetal `WriteBufferImmediate` No-Op & CoreAudio `44.1 kHz`:** Copy-zero indirect budgets via upload buffer (`8b8de943`); query `GetCurrentPadding()` or force `48 kHz` audio output (`WinMac`).
  4. **Clean GPU Teardown, `MTLSharedEvent` Recovery & Serial Ring (`srt54558 #87/#114/#166`, `AnyPS5-ARM #246`):** Replace cross-CB `MTLFence` queue chaining with CPU-bumpable **`MTLSharedEvent` (`#114`, eliminates `31 s` AGX NOP wedges)** and a **growable serial-indexed completion ring (`#166`, prevents `>1,024`-serial gaps freeing live resources)**; defer BDA buffer free until CB/queue idle (`#246`).
  5. **Relaunch Lock (`7873ab5`), `WINEMSYNC=1` (`WinMac #10`) & `LARP_KEEP_GRAPHICS_PIPELINES=1` (`larp-macos c97f36c`):** Guard launcher scripts during Wine shutdown. **`WinMac #10` (`2bacf6f`, 16 GB M5 Air):** `WINEMSYNC=1` Mach semaphores cut `wineserver` CPU **`20-47% -> 0.5-1%`** and eliminated **`~47 ms` `SetEvent` CPU/frame** (run `wineserver -k` once when toggling; use `16 KiB` `MTLHeap` align on Rosetta `26.4-26.5`). Verified negative result (`larp-macos c97f36c`): `LARP_KEEP_GRAPHICS_PIPELINES=1` gave `0 FPS` gain.
  6. **Wine `mmdevapi` Spatial-Audio Leak (`srt54558 #182` / `zzoko 0020`, M5 Max 64 GB):** Reopening spatial audio output left child `ISpatialAudioObject` refs keeping `IAudioClient` + `audio_client_timer` alive; after `~1 h`, **`~4,502` leaked timer threads** waking every `10 ms` burned **`74%` kernel CPU** and collapsed FPS to `~15`. Fix: stop stream and timer on client release (`mmdevapi-spatial-stream-release.patch`).

### Ad-Hoc Signing the Wine Loader & Preloader (`mac_verified`, `larp-macos #20/#21` & `WinMac #3/3dda229`)
- **Empirical Mitigation (`WinMac #3`, `MetalWatch #26`):** CrossOver can launch via an unsigned named link to `wine-preloader` (`CS_VALID=0`) even when the Wine wrapper/loader are signed, silently downgrading `MTLFXTemporalScaler` to spatial fallback. **`MetalWatch #26` (`goodshepard`, M1 Max 64 GB):** A Wine process can also pass on-disk `codesign` yet **lose `CS_VALID` (`0x1` in `csops(CS_OPS_STATUS)`) upon first window focus** if bundled `libMoltenVK.dylib` fails `codesign --verify --strict --arch x86_64` (ad-hoc re-signing only `libMoltenVK.dylib` kept `CS_VALID=Valid` after focus and restored `MTLFXTemporalScaler`, `258/258` tests). Run **`codesign --force --sign -`** on `<wine_loader>`, **`wine-preloader`**, and bundled `libMoltenVK.dylib` (`CS_VALID=1`, without `-o runtime`), and log `supportsDevice` vs `nil` factory vs wrapper fallback at startup (`larp-macos #20/#21`: 93m + 26m 4K DXR 1.1 with 0 GPU errors on M4 Max 128 GB).

---

## 7. `M1-M6` Core Topology, Wine QoS `EPERM` & Real-Time Audio Workgroups

*(Losslessly migrated from `darwin-io-tdp-runtime.md` Section 6.)*

### Name-Aware `hw.perflevel*` Discovery (`apple_docs`, Fixing `M5 Pro/Max` & `M6`)
Hardcoding `hw.perflevel0` = P-cores and `hw.perflevel1` = E-cores **breaks on M5 Pro/Max and M6**:

| Silicon Tier | `hw.nperflevels` | `perflevel0` | `perflevel1` | `perflevel2` | Legacy Assumption Bug |
| :--- | :---: | :--- | :--- | :--- | :--- |
| **M1-M4** (Base/Pro/Max) | `2` | `"Performance"` (4-12) | `"Efficiency"` (4-6) | none | Works |
| **M5 Base** | `2` | `"Super"` | `"Efficiency"` | none | Tier 0 renamed |
| **M5 Pro / M5 Max** | `2` | `"Super"` (5-6) | **`"Performance"` (10-12)** | **0 E-cores** | Reads 6 perf cores; misclassifies 12 P-cores as E-cores |
| **M6** (macOS 27+) | **`3`** | `"Super"` (2) | `"Performance"` (4) | `"Efficiency"` (6) | Reads only 2 cores; drops Tier 2 entirely |

**Required Startup Enumeration:** Loop `i = 0 .. hw.nperflevels - 1`, reading `hw.perflevel{i}.name` and `hw.perflevel{i}.physicalcpu`. Sum `"Super"` + `"Performance"` into `high_perf_cores` (fallback `perflevel0` if name unavailable) and `"Efficiency"` into `eff_cores` (may be `0`).
- **Auto-Partitioning Ceiling:** Keep `USER_INTERACTIVE` / `USER_INITIATED` render, submit, and parallel Metal 4 encoding threads **strictly `<= high_perf_cores`** (`ForjaVI`: promoting 10 threads on a 6 P-core M2 Pro jumped `<5 FPS` windows from `0% -> 11%`). Intercept hardcoded console `SetThreadGroupAffinity` bitmasks. Size `QOS_CLASS_UTILITY` I/O & decode workers to `min(eff_cores, 4)` when `eff_cores > 0`, or `min(perf_cores / 2, 4)` on 0-E-core M5 Pro/Max (keeping Super cores clear).

### Exact XNU Root Cause of Wine QoS `EPERM` (`libpthread/include/pthread/qos.h` + `ForjaVI 272b98b5d`)
- Per `libpthread/include/pthread/qos.h` and XNU `bsdthread_set_self`, **any `pthread_setschedparam()` call** (or `THREAD_PRECEDENCE_POLICY` / `THREAD_EXTENDED_POLICY` / `THREAD_TIME_CONSTRAINT_POLICY`) **permanently opts a thread out of Darwin QoS** (`!thread_has_qos_policy(th)`), causing all subsequent `pthread_set_qos_class_self_np()` calls to fail with **`EPERM`**. Wine's `server/thread.c` invokes these Mach policies on guest threads.
- **Clean Fix:** Distinguish **thread QoS** from **task-level `TASK_OVERRIDE_QOS_POLICY`** (`darwin-io-tdp-runtime.md`: `task_policy_set(mach_task_self(), ...)` requires no root and restores P-cluster clocks). Keep `QOS_CLASS_USER_INTERACTIVE` threads `<= physical P-cores`, leave detile/BCPack/audio workers on `QOS_CLASS_UTILITY`, and ban `pthread_setschedparam()` outside isolated RT audio threads (or map Wine `EPERM` fallbacks carefully: UTILITY `-15` / BG `-31`, never unconditional `+31`).

### Real-Time Audio Workgroups (`apple_docs`, `<AudioToolbox/AudioWorkInterval.h>`)
`AudioWorkIntervalCreate` is a **real public Apple SDK symbol** (macOS 11+, link `AudioToolbox`). Follow Apple's two-case contract (correcting earlier `playport 0172` iPhone A19 Pro notes, where `44-47%` measured real-time audio delivered under thermal clamp, not underruns):
- **Case A (Helper threads synchronous/parallel with Core Audio HAL / AUHAL callback):** **DO join** the device's existing workgroup via `kAudioOutputUnitProperty_OSWorkgroup` (AUv2) or `AUAudioUnit.osWorkgroup` (AUv3) using `os_workgroup_join(wg, &token)` / `os_workgroup_leave(wg, &token)` on each helper thread.
- **Case B (Independent async console audio mixer/producer on its own cadence):** Create an isolated interval via `AudioWorkIntervalCreate("AudioProducer", OS_CLOCK_MACH_ABSOLUTE_TIME, NULL)`, join with `os_workgroup_join()`, assign `THREAD_TIME_CONSTRAINT_POLICY` (converting real device period/compute budget to Mach ticks; do NOT call `pthread_set_qos_class_self_np` afterward), and bracket every cycle with `os_workgroup_interval_start()` / `os_workgroup_interval_finish()`. Keep I/O, decompression, allocations, and renderer locks strictly off the RT audio thread, and attach an auto-demote utilization guard if wrapping unverified guest audio code.

---

## 8. v3.15 Live-Drive Scheduler Traps, WSI Present Counterexamples, Wine COM Deadlocks & XNU Frontier

### 8.1 `PTHREAD_YIELD_TO_ZERO=0` Synthetic Win vs `WINMAC_SHORT_YIELD=1` Live-Drive Regression (`WinMac #623` vs `#871` & `#583`)
- **Empirical Separation (`WinMac #623`, Sharka M1 Pro macOS 27.3.1, 8-run ABBA, `mac_verified`):** Confirmed synthetically that `PTHREAD_YIELD_TO_ZERO=0` slashes `sched_yield()` wake lateness **`629.5 -> 1.5 us`** (`420x` on Rosetta 2) and **`1,632.5 -> 1.0 us`** (`1,633x` on native ARM64), cleanly separating the XNU `DEPRESSPRI` `10 ms` penalty from `yield_core` (`97% -> 4-5%` polling CPU).
- **MANDATORY LIVE-DRIVE WARNING (`WinMac #871`, M3 Pro 18 GB, `mac_verified`):** Turning **`WINMAC_SHORT_YIELD=1`** on during real live driving on M3 Pro 18 GB **regressed performance `-22.0%`** (**`16.05 -> 12.52 FPS`**, **`p99 91.7 -> 128.2 ms`**, **`2.9x` more hitches**)! Removing the yield back-off lets busy guest spin-pollers starve sibling render/submit workers on constrained P-core counts. **Engineering Law:** **NEVER default-enable `WINMAC_SHORT_YIELD=1` / `PTHREAD_YIELD_TO_ZERO=0` globally without a live-driving ABBA on your target core count.**
- **Upstream Thread-Order Starvation Trap (`WinMac #583`, `mac_verified`):** Setting **`THREAD_ORDER=1`** inverted upstream thread scheduling, blowing submit wait from **`1.1 -> 25.7 ms`** with **`0` FPS gain** and triggering an **M1 Pro hang (`7,057` GPU errors)**. Leave thread-ordering experiments disabled by default.

### 8.2 `HedgehogWSI v0.6.0-v0.6.2` Presentation Wins & Counterexample (Moved to `fg-ane-vrr-pacing.md`)
See **`fg-ane-vrr-pacing.md`** Section 1 for `maximumDrawableCount = 2` (`-16.65 ms`), pre-input JIT pacing (`-14.53 ms`), and the GPU-bound async offscreen-ring counterexample (`+5.0 to +6.4 ms` latency regression).

### 8.3 Wine Foreign GCD Thread `GS:[0x30]` COM Deadlock, CRT Locale Crash & Audio Hierarchy (`vodka-macos #52`, `HybridMac 9bc3a55e`, `BareMetalVI #1173`)
- **Wine Foreign `com.Metal4.CompletionQueue` `mi_free` COM Teardown Deadlock (`vodka-macos #52`, `mac_verified`):** Invoking a Wine COM `Release()` / `mi_free` destructor directly inside Metal's `com.Metal4.CompletionQueue` GCD callback executes on a **foreign Darwin pthread with no valid Wine TEB (`GS:[0x30]`)**, deadlocking or crashing during teardown.
  - **Fix (`#52`):** Never run Wine COM destructors or Wine-allocator frees on Metal completion callbacks; push completed handles onto a **lock-free native-atomic deferred retire queue** drained exclusively on Wine-owned threads.
- **Wine CRT Concurrent Locale Mutation Crash (`HybridMac 9bc3a55e`, `mac_verified`):** Concurrent calls mutating Wine CRT locale state trigger **`0xc0000005`** access violations across multi-threaded shader/asset workers; serialize locale setup or use locale-independent C/POSIX formatting (`snprintf_l` / ASCII fast paths).
- **Audio Priority Hierarchy & NEON NaN-on-Result (`BareMetalVI #1173`, merged in v11 `main`, `mac_verified`):** Pin **`SOUND_THREADS=2`** strictly below render/submit/encode priority (`QOS_CLASS_UTILITY`) so mixer spikes never preempt frame submission, and check NaN **on the packed NEON result** rather than per-input lane (bit-identical output, cutting mixer filters **`14 -> 6.1 ns`** and **`15 -> 3.7 ns`**; see also `BareMetalVI #1198/#1202` async Opus/XMA sharding in **`streaming-upload-cpu-sync.md`**).

### 8.4 XNU Synchronization & Scheduling Frontier Hypotheses (`TIER-B` - `hypothesis`, 60-Min `FG=0` ABBA Required)
1. **Turnstile-Protected `os_unfair_lock` + `os_sync_wait_on_address` Replacing `pthread_rwlock` & Mach Semaphores (`apple_docs` + `hypothesis`):** On XNU, **`pthread_rwlock` has ZERO turnstile priority inheritance (PI)** - an E-core/Utility reader holding an rwlock can starve a `USER_INTERACTIVE` P-core writer indefinitely! Similarly, Mach `semaphore_t` lacks owner-tracked PI. Replace hot cross-thread read/write and event waits with **`os_unfair_lock`** (full kernel turnstile PI) and **`os_sync_wait_on_address` / `os_sync_wake_by_address_*`** (`<os/os_sync_wait_on_address.h>`, macOS 14.4+).
2. **XNU Clutch 4-Tier QoS Partitioning & CoreAudio Workgroup Ordering (`apple_docs` + `hypothesis`):**
   - Remember two hard XNU truths: **`THREAD_AFFINITY_POLICY` returns `KERN_NOT_SUPPORTED`** on Apple Silicon (cannot pin threads to specific core IDs via affinity tags), and **`PRIO_DARWIN_BG` (`setpriority(PRIO_DARWIN_THREAD, 0, PRIO_DARWIN_BG)`) hard-clamps threads to E-cores** (useful only for truly non-critical background cache writes, never render/sync workers).
   - Partition threads cleanly across XNU Clutch QoS tiers (`USER_INTERACTIVE` submit/present, `USER_INITIATED` parallel Metal encoding, `UTILITY` streaming/audio decode, `BACKGROUND` archive flushing).
   - **CoreAudio Workgroup Trap (`EINVAL`):** When joining an independent `AudioWorkIntervalCreate` workgroup via `os_workgroup_join()`, the thread **MUST already hold `THREAD_TIME_CONSTRAINT_POLICY` BEFORE calling `os_workgroup_join()`** - otherwise XNU rejects the join with **`EINVAL`**.
   - **60-Minute ABBA Validation Test:** Swap `pthread_rwlock` + `semaphore_t` on submit/resource tables for `os_unfair_lock` + `os_sync_wait_on_address` across 60-minute `FG=0` driving ABBA on M3 Pro 18 GB + M5 Pro, measuring `p99` frame time, `submit_busy`, and Instruments System Trace lock-contention wait durations.

---

## 9. v3.16 `MetalSharp-Wine v18.0` Mach/Syscall Wins, Notched `MastLayer` Present, Fanless Air `720p` & `__ulock_wait2`

- **`MetalSharp-Wine v18.0` Deferred-Signal `msync`, `winebus` & `getattrlistbulk` (`#402/#403/#407`, merged on M6, `mac_verified_adjacent`):**
  - **Deferred-Signal `msync` (`#402/#403`):** Batching/deferring signal checks across Mach `msync` fast paths slashed synchronization latency **`738 -> 44 ns` (`16.8x`)** on x86_64 and **`858 -> 114 ns`** on 32-bit, reduced `winebus` polling overhead **`13 -> 0.5 ms/s`**, sped `F_GETPATH` **`40 -> 26 us`**, and trimmed reserved memory **`74 -> 54 MB`**.
  - **Directory Enumeration via `getattrlistbulk` (`#407`):** Replacing per-entry `stat` loops with Darwin `getattrlistbulk` cut `wineserver` CPU **`4.9% -> 1.7%`** and accelerated cold launch **`240 -> 180 ms`**.
- **Fanless 16 GB MacBook Air `720p` Thermal/Resolution Policy (`Hayt #69`, `mac_verified`):** Defaulting fanless 16 GB MacBook Air targets to `720p` Series S output lifted M5 Air native `FG=0` FPS **`13.58 -> 16.28 FPS`** (**`+19.9%`**) while holding sustained package power inside the fanless thermal envelope. *(For `Hayt #101` notched fullscreen `MastLayer` scaling `-45.5%`, see **`fg-ane-vrr-pacing.md`**.)*
- **Frontier Hypothesis (`B-02`, `TIER-B`, `hypothesis`): Linearizable `FEAT_LSE` + `__ulock_wait2` Watchdog-Free Events:** Supersedes `WinMac #789` polling/watchdog hacks with ARMv8.1 `FEAT_LSE` atomic state transitions paired with Darwin's `__ulock_wait2` / `os_sync_wait_on_address` nanosecond futex waits for guest event objects, guaranteeing linearizable wakeups without periodic spin watchdogs or `sched_yield` `DEPRESSPRI` storms. Validate via 60-minute `FG=0` ABBA + multi-threaded stress test (`0` lost wakeups, lower `p99` wake latency).

## 10. v3.17-v3.18 Tiered `USER_INTERACTIVE` QoS Ladder, XNU `THREAD_PRECEDENCE_POLICY` Separation & macOS 27.3.1 `SIGTERM` Handoff Guards

### 10.1 Tiered `QOS_CLASS_USER_INTERACTIVE` Relative-Priority Ladder vs Mach `THREAD_PRECEDENCE_POLICY` (`Hayt #169`, `WinMac #949`, XNU `thread_policy.c`)
- **Exact XNU Inversion & QoS-Erasure Root Cause (`apple_docs` / `guest_exact`, XNU `osfmk/kern/thread_policy.c` + `libsyscall/mach/thread_act.c`):**
  - Calling `thread_policy_set(thread, THREAD_PRECEDENCE_POLICY, ...)` clears the thread's requested pthread QoS policy in XNU and invokes **`_pthread_clear_qos_tsd()`** (`QOS_CLASS_UNSPECIFIED`).
  - Under default task priority `31`, setting Mach `importance = 20` produces effective priority **`51` (`31 + 20`)**, which **outranks** `QOS_CLASS_USER_INTERACTIVE` (`46 / 47` under Mast, where `pthread_set_qos_class_self_np` succeeds without hitting fallback)! Mixing `USER_INTERACTIVE` on `metal submit`/`completion` (`pri 46/47`) with Mach `imp=20` (`pri 51`) on `ExecuteCommandLists` and `imp=14` (`pri 45`) on recording both stripped QoS TSD and **inverted `ExecuteCommandLists` above `metal submit`**, while `thread_policy_get` reported `imp=0` for `USER_INTERACTIVE` threads and bypassed naive `cur.importance >= target` guards.
  - **Epistemic Precision on Cluster Steering:** XNU perfcontrol / Clutch buckets derive from `base_pri`, while exact closed-source **CLPC P/E cluster steering for non-QoS fixed-priority threads is undocumented**; keep pure pthread QoS active whenever possible.
- **Clean Separated Ladder & Dual No-Demotion Guard (`Hayt #169`, merged, zero ABI change, `bridge/metal/bridge-resources.h`):**
  1. **Pure `QOS_CLASS_USER_INTERACTIVE` Ladder:** Promote critical threads exclusively via `pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, rel)` with relative priority **`0`** (`metal submit` / `completion`), **`-3`** (`ExecuteCommandLists`), and **`-6`** (command-list recording), keeping QoS TSD intact (`imp` stays `0`).
  2. **Fallback Only on Fixed-Priority Runtimes:** Invoke Mach `THREAD_PRECEDENCE_POLICY` (`14 / 20 / 31`) **only** when `pthread_set_qos_class_self_np` fails (`EPERM` on Wine threads opted out of QoS).
  3. **Dual Monotonic No-Demotion Guard:** Before changing policy, query **BOTH** `pthread_get_qos_class_np` AND `thread_policy_get(THREAD_PRECEDENCE_POLICY)`: never lower an existing higher QoS class, and **refuse to strip `QOS_CLASS_USER_INTERACTIVE` for explicit Mach precedence `< 17`** (verified by live Darwin host test `tools/tests/thread-qos.sh`).
- **16 GB Constrained-Core Priority Relief (`WinMac #949`, `mac_verified`):** On a **base M5 MacBook Air 16 GB** (`Apple10`, `WINMAC_SET=16gb`, Rosetta, `RAYS=1`), setting `WINMAC_METAL_THREAD_PRIORITY=submit,completion` let frame submission preempt storage/shader workers, slashing **frames `> 100 ms` from `86 -> 2`** and p95 frame time **`80 -> 59 ms`** (standing city 4-min runs, median `45.2 -> 44.5 ms`; neutral on high-core-count M5 Pro -> gate to constrained 16 GB SKUs).

### 10.2 `SIGTERM` Pre-Spawn Masking (`BareMetalVI #1256/#1257`) & macOS 27.3.1 `loginwindow` Handoff Guard (`FDS c090c0e`)
- **Pre-Spawn `pthread_sigmask` (`BareMetalVI #1256/#1257`, XNU `bsd/kern/kern_sig.c`, `mac_verified`):** Under XNU signal delivery, `SIGTERM`/`SIGINT` can land on any unmasked background malloc, Metal, or libdispatch thread, aborting before GPU drain / archive flush. Call **`pthread_sigmask(SIG_BLOCK, SIGTERM|SIGINT)` on the main thread BEFORE spawning any workers** so a dedicated waiter coordinates graceful teardown (`14/14 -> 0/14` ungraceful kills).
- **macOS 27.3.1 `loginwindow` Handoff `SIGTERM` 3-Layer Filter & Reopened-Launcher Env Scrub (`FDS c090c0e`, `mac_verified`):**
  1. **3-Layer Handoff Filter:** On macOS 27.3.1, `loginwindow` / AppKit lifecycle handoffs can emit spurious `SIGTERM` to an active child game session when a launcher quits or relaunches; separate explicit user-initiated stop tokens from OS handoff signals, guard active sessions across launcher handoff, and scrub inherited session-specific environment variables when a launcher reopens so stale overrides do not contaminate the next launch.
  2. **Root GPU Error Code Preservation:** Latch and promote the **first/root GPU error code** into telemetry and bug reports rather than allowing downstream cascade errors (e.g. `SubmissionsIgnored` / `InnocentVictim`) to overwrite the primary cause.
- *(Foreground `ProcessInfo.beginActivity` without `.accessory` (`LSUIElement=1`), `CAMetalDrawable` `@autoreleasepool`, and VRR/ProMotion/LPM pacing laws live in **`fg-ane-vrr-pacing.md`**.)*
