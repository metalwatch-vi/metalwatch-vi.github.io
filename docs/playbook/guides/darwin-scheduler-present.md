# Darwin/XNU Scheduling, Rosetta Faults, Wine Exit & Split Present

> **Blueprint `v1.3` · `Playbook v3.17` · `Schema 2.1` (Updated 2026-12-31):** Losslessly split from `darwin-io-tdp-runtime.md` (Sections 2, 4, and 6) and expanded with primary-source v3.14 audits of upstream Wine (`dlls/ntdll/unix/server.c`, `server/process.c`, `server/thread.c`, MR `!12598`), XNU (`syscall_subr.c`, `sched_prim.c`, `priority.c`, `thread_policy.c`, `sched_clutch_edge.md`), `darwin-libpthread/src/pthread.c`, and Apple Metal 3/4 / `CAMetalLayer` documentation (`apple_docs`/`guest_exact`). Console measurements come from `mac_verified` traces (`srt54558 #87/#114/#166/#182/#286`, `BareMetalVI #1019`, `larp-macos §4.14/#20/#21/8b8de943/c97f36c`, `WinMac #3/#10/#617/#623/#625/3dda229`, `BetterXen #904`, `ForjaVI 272b98b5d`, `MetalWatch #26`, `zzoko 0020`). Adjacent evidence (`mac_verified_adjacent`) names its workload (`dttdrv/mullion #540/#666/#705/#706/#718/#744`, `AnyPS5-ARM #246`, `KosmicKrisp`). For DirectStorage NVMe I/O, AGX `BIF0` / `agx_background` fault recovery, shared-TDP governance, and T0 benchmark hygiene, see sibling blueprint **`darwin-io-tdp-runtime.md`**.

---

## 1. Splitting Frame Submission from `CAMetalLayer.nextDrawable()` (`Mullion #744/#666/#705/#706`)

### The `SyncInterval=0` CPU Block & Offscreen-First Submission Rule (`apple_docs` + `mac_verified_adjacent`)
- **Measured Wall (`dttdrv/mullion #666`, M4 60 Hz macOS 27.3):** With `SyncInterval=0`, calling `-[CAMetalLayer nextDrawable]` on the render thread blocks **`8.32-9.14 ms/frame`** on CPU across **both Metal 3 and Metal 4** (compared to **`0.15-0.16 ms`** offscreen). If the render command buffer is held open waiting for the drawable, the entire GPU frame sits idle until WindowServer returns a swapchain slot.
- **Core Rule (`Mullion #744` + Apple Metal 4 Docs):** Split GPU frame rendering from presentation into **two separate command buffers**:
  1. Encode and **commit** all offscreen scene, compute, RT, and upscaling `frameCBs` into private offscreen targets **BEFORE** calling `[layer nextDrawable]`.
  2. Enter a dedicated `@autoreleasepool`, call `[layer nextDrawable]`, encode a tiny fullscreen-triangle present render pass (`framebufferOnly = YES`; see `metal4-sync-compute-tbdr.md`), and execute the **strict 4-step Metal 4 queue order**:
     ```objc
     // 1. Commit offscreen rendering BEFORE touching nextDrawable (keeps GPU busy!)
     [queue commit:frameCBs count:frameCBCount options:frameOpts];

     // 2. Acquire drawable late inside tight @autoreleasepool (dedicated present thread or post-commit)
     @autoreleasepool {
         id<CAMetalDrawable> drawable = [layer nextDrawable];
         if (!drawable) {
             release_fg_tokens();
             return;
         }
         [presentCB beginCommandBufferWithAllocator:presentAllocator];
         [presentCB useResidencySet:presentResidencySet]; // layer.residencySet stays on queue
         encode_fullscreen_triangle_present(presentCB, offscreenColor, drawable.texture);
         [presentCB endCommandBuffer];

         // Strict Apple Metal 4 drawable ordering (do NOT reorder or double-signal!)
         [queue waitForDrawable:drawable];
         [queue commit:&presentCB count:1 options:presentOpts];
         [queue signalDrawable:drawable];
         [drawable present]; // or presentAfterMinimumDuration: / presentAtTime:
         [queue signalEvent:presentDoneEvent value:++presentEpoch];
     }
     ```
- **`CAMetalLayer.residencySet` & Allocator Reset Fencing (`apple_docs`):** Attach `layer.residencySet` once via `[queue addResidencySet:layer.residencySet]` (macOS 26.0+; `MTKView.residencySet` on 26.4+). Never reset `presentAllocator` until `presentDoneEvent.signaledValue >= presentEpoch` confirms GPU completion of every CB allocated from it.
- **`AsyncPresentRing` & Metal 4 `WMTCommandBufferStatusError == 5` Trap (`Mullion #705/#706` + `WinMac #617`):**
  - Moving presentation onto a bounded off-thread **`AsyncPresentRing`** (`MULLION_ASYNC_PRESENT=1`) that retains the newest completed frame across drawable timeouts cut producer burst time by **`-63.2%`** (`260.2 -> 95.8 ms` on M4) and removed the `8.3-9.1 ms/f` render-thread stall cleanly.
  - **Critical Metal 4 Bug (`#705`):** Checking `status >= Committed` misclassifies **`WMTCommandBufferStatusError == 5`** as committed and publishes unwritten/garbage textures on `MTL4CommitOptions` allocation failure. Gate strictly on **`Committed <= status <= Completed`**.
  - **Metal 4 Post-Completion Display Present (`WinMac #617 2b186a6`, merged v0.1.16):** `4 s` Metal 4 stalls originated from the display queue present blocking on an in-flight temporal upscaler; `WINMAC_MTL4_PRESENT_WHEN_DONE=1` commits presentation strictly post-completion.

---

## 2. Presentation, `CAMetalLayer` 3-Drawable Cap, MetalFX FG & Metal 4 Pacing

*(Losslessly migrated from `darwin-io-tdp-runtime.md` Section 2.)*

### Drawable Exhaustion Under MetalFX Frame Generation (`apple_docs` + `mac_verified`)
- **`CAMetalLayer` Hard Limits (`apple_docs`):** `maximumDrawableCount` accepts strictly **`2` or `3`** (default `3`; any other value throws an Objective-C exception). `allowsNextDrawableTimeout` defaults to `YES`, blocking `-[CAMetalLayer nextDrawable]` for **up to `1.0 s`** before returning `nil` when all 3 drawables are occupied (by WindowServer scanout, queued GPU work, or un-released app references).
- **MetalFX Frame Interpolation Availability (`apple_docs`):** `MTLFXFrameInterpolatorDescriptor`, `MTLFXFrameInterpolator` (Metal 3 CB), and `MTL4FXFrameInterpolator` (Metal 4 CB) are **`macOS 26.0+`** SDK symbols. Always probe `[MTLFXFrameInterpolatorDescriptor supportsDevice:device]` or `supportsMetal4FX:device` at runtime and verify non-`nil` creation; fall back cleanly to scaling-only on macOS 15.
- **The `90-560 ms` `nextDrawable` Stall (`mac_verified`, `srt54558/macbox-gdk 8ed3a75` & `b58d4e1`):**
  - Frame Generation consumes **2 drawables per native rendered frame** (interpolated + real). When native GPU frame time exceeds **`~45 ms`** (plus interpolator cost), submitting both drawables while WindowServer still holds the on-glass drawable exhausts the 3-slot pool, stalling `nextDrawable` for **`90-560 ms`**.
  - **Fix 1 (`8ed3a75`):** Gate FG submission on **`fg_inflight_drawables <= 1`** before acquiring the intermediate drawable (note: decrementing in `addCompletedHandler:` tracks GPU-pending FG drawables; Core Animation may still pin the drawable briefly afterward, so pair this gate with late acquisition and offscreen RTs).
  - **Fix 2 (`b58d4e1`):** Keep **`displaySyncEnabled = YES`** when using paced FG presentation (`presentDrawable:afterMinimumDuration:` / `presentAtTime:`); disabling VSync under paced FG triggered `210-560 ms` stalls.

### Offscreen Decoupling, `CAMetalDisplayLink` & Direct-to-Display
1. **Late `nextDrawable` + Private Offscreen Back Buffers:** Render the 3D frame, MetalFX upscaling, and FG into bounded `MTLStorageModePrivate` textures (budget RAM carefully on 16-24 GB Macs: three `3840x2160` `RGBA16Float` targets cost `~190 MiB` before history/depth/motion). Acquire `CAMetalDrawable` inside a single presentation owner (`PresentThread` / `@autoreleasepool`) immediately before the final fullscreen-triangle present pass, and drop strong references right after scheduling presentation. Release all FG tokens on `nil` drawable, resize, occlusion, or commit error.
2. **Metal 4 Explicit Drawable Ordering (`apple_docs`, macOS 26+):** Encode scene/upscale CBs before acquiring the drawable, then execute strictly: `[queue waitForDrawable:d]` -> `[queue commit:cbs count:n options:opts]` -> `[queue signalDrawable:d]` -> `[d present]` (or `presentAfterMinimumDuration:` / `presentAtTime:`). Calling `signalDrawable:` after `present` or twice violates the contract; `waitForDrawable:` orders GPU access only (it does not remove CPU blocking in `nextDrawable`).
3. **`CAMetalDisplayLink` (`macOS 14+`) & `presentsWithTransaction`:** Prefer `CAMetalDisplayLink` (`update.drawable`, `targetTimestamp` vs `targetPresentationTimestamp`, `preferredFrameLatency = 2`; target 120 Hz on ProMotion fullscreen) over main-thread `MTKView` callbacks. Keep `presentsWithTransaction = NO` (avoids Core Animation main-thread transaction sync). Never pace frames with `waitUntilCompleted` (blocks longer under Direct scanout).
4. **Direct-to-Display & `framebufferOnly = YES` (`apple_docs` + `mac_verified_adjacent`):** Keep **`CAMetalLayer.framebufferOnly = YES`** (preserve lossless framebuffer compression and scanout eligibility by running compute post-FX / MetalFX offscreen and using a final render-pass fullscreen triangle into the drawable; see `metal4-sync-compute-tbdr.md` for why `MTLBlitCommandEncoder.copy` is illegal on `framebufferOnly = YES`). Direct-to-Display (`MTL_HUD_ENABLED=1` `"Direct"` vs `"Composited"`) requires AppKit fullscreen (`toggleFullScreen:`), `opaque = YES`, matching RGB format/colorspace, and no extraneous overlapping/underlying AppKit painting layers (especially strict on M1/M1 Max). Always verify `"Direct"` empirically in the HUD.
5. **Game Mode `.app` Bundle Requirement (`apple_docs`, macOS 26+):** Raw binaries launched from Terminal do **NOT** trigger Game Mode; ship inside a `.app` bundle declaring `LSApplicationCategoryType = public.app-category.games` and `LSSupportsGameMode = true` (opt-in only; verify `powermetrics >180 s` per `darwin-io-tdp-runtime.md`).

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

### 8.2 `HedgehogWSI v0.6.0-v0.6.2` Presentation Wins & GPU-Bound Offscreen-Ring Counterexample (`mac_verified_adjacent`)
- **Verified Latency Cuts (`HedgehogWSI v0.6.0-v0.6.2`):**
  1. **`maximumDrawableCount = 2` (Double-Buffered Present):** Cut end-to-end display latency **`-16.65 ms`** (**`48.86 -> 32.21 ms`**) on M4 by eliminating one queued swapchain frame.
  2. **Pre-Input Just-In-Time (JIT) Present Pacer:** Cut latency **`-14.53 ms`** at **`0 ms` GPU copy overhead** by aligning frame start directly to the display-refresh cadence before input sampling.
- **GPU-Bound Counterexample Trap (Do NOT Enable Blindly!):** Routing presentation through an **async offscreen staging ring** when the workload is **heavily GPU-bound** **worsens end-to-end latency by `+5.0 to +6.4 ms`** while burning **`1.49 - 1.56 ms` of extra GPU copy time** and **`14 MB` of VRAM**. Use direct `maximumDrawableCount=2` + JIT pacing when GPU-bound; reserve async offscreen decoupling strictly for CPU-stalled `SyncInterval=0` scenarios where `nextDrawable()` blocks submission (`Mullion #666`).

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
- **Notched Fullscreen `MastLayer` Present Optimization (`Hayt #101`, `mac_verified`):** Aligning `MastLayer` scaling cleanly for notched MacBook Pro fullscreen panels (`1.93x -> 2.0x` integer scale) cut display present cost **`0.77 -> 0.42 ms`** (**`-45.5%`**), avoiding non-integer compositor resampling overhead.
- **Fanless 16 GB MacBook Air `720p` Thermal/Resolution Policy (`Hayt #69`, `mac_verified`):** Defaulting fanless 16 GB MacBook Air targets to `720p` Series S output lifted M5 Air native `FG=0` FPS **`13.58 -> 16.28 FPS`** (**`+19.9%`**) while holding sustained package power inside the fanless thermal envelope.
- **Frontier Hypothesis (`B-02`, `TIER-B`, `hypothesis`): Linearizable `FEAT_LSE` + `__ulock_wait2` Watchdog-Free Events:** Supersedes `WinMac #789` polling/watchdog hacks with ARMv8.1 `FEAT_LSE` atomic state transitions paired with Darwin's `__ulock_wait2` / `os_sync_wait_on_address` nanosecond futex waits for guest event objects, guaranteeing linearizable wakeups without periodic spin watchdogs or `sched_yield` `DEPRESSPRI` storms. Validate via 60-minute `FG=0` ABBA + multi-threaded stress test (`0` lost wakeups, lower `p99` wake latency).

## 10. v3.17 XNU `THREAD_PRECEDENCE_POLICY` QoS Erasure, `SIGTERM` Teardown Bypass & `CAMetalDrawable`/VRR Pacing Laws

- **XNU Kernel Trap: `THREAD_PRECEDENCE_POLICY` Erases Pthread QoS (`Hayt #152` audit via XNU `osfmk/kern/thread_policy.c` + `libsyscall/mach/thread_act.c`, `apple_docs` / `guest_exact`):**
  - Calling `thread_policy_set(thread, THREAD_PRECEDENCE_POLICY, ...)` clears the thread's requested pthread QoS policy in XNU `thread_policy.c` and invokes **`_pthread_clear_qos_tsd()`** in `libsyscall/mach/thread_act.c`.
  - **Operational Law:** Never assume setting monotonic numeric Mach precedence (`14/20/31`) preserves **`QOS_CLASS_USER_INTERACTIVE`** or P-core cluster affinity. Keep pthread QoS and Mach precedence strictly separated, and log **before/after effective policy** (`thread_policy_get` / `pthread_get_qos_class_np`) whenever tuning scheduler policies.
- **`SIGTERM` Bypassing GPU Teardown (`BareMetalVI #1256/#1257`, XNU `bsd/kern/kern_sig.c`, `mac_verified`):**
  - Under XNU process signal delivery, `SIGTERM`/`SIGINT` can land on any unmasked background malloc, Metal, or libdispatch thread, aborting the process before the main thread's graceful GPU drain / archive flush runs.
  - **Fix:** Call **`pthread_sigmask(SIG_BLOCK, SIGTERM|SIGINT)` on the main thread BEFORE spawning any malloc, Metal, or dispatch worker threads** so all workers inherit the blocked mask and a dedicated signal handler/waiter coordinates teardown (`14/14 -> 0/14` direct ungraceful kills).
- **`CAMetalDrawable` Tight `@autoreleasepool` & Failed Display-Copy Hygiene (`Hayt #134`, `WinMac #928`, `mac_verified`):**
  - Wrap frame presentation and late-dropped frame teardown in a tight per-frame **`@autoreleasepool`** so dropped `CAMetalDrawable` objects return immediately to the 3-drawable pool instead of starving `nextDrawable()`.
  - Never count, pace, or register failed display-copy encoders as presented frames (`WinMac #928`), which corrupts frame-pacing telemetry and drop counters.
- **VRR vs ProMotion Pacing Laws & Foreground Activity Hygiene (`HybridMac #141`, `FDS fd7b063`, `FDS 52fd5ed`, `apple_docs` + `mac_verified`):**
  - **Continuous VRR vs Discrete ProMotion:** Inspect `displayUpdateGranularity`: on **continuous VRR** (`displayUpdateGranularity == 0.0`), reserve ceiling headroom **`T_target - T_min`** so jitter avoids VRR floor doubling; on **discrete ProMotion** (`g > 0`), pace to exact **240 Hz divisors**.
  - **Uncontaminated Display Transit Estimator (`way`):** Maintain a clean display-transit estimator (`way`) and **reset it unconditionally after bailouts/stalls** so a single hitch cannot poison subsequent present deadlines.
  - **3-Drawable Ring Drain Floor & Demotion (`FDS fd7b063`, `52fd5ed`):** Subtract the 3-drawable ring drain floor **`max(gpu_ema, 2 * step_dt)`** when computing interpolation/present headroom, and demote **`3x -> 2x`** cleanly when GPU time outruns sustainable ring drain.
  - **Foreground Activity & Activation Policy Law:** Never hide active runtime launchers via `.accessory` (`LSUIElement=1`), which degrades WindowServer scheduling and Game Mode eligibility; hold **`ProcessInfo.beginActivity(options:reason:)`** directly inside the active foreground process.
