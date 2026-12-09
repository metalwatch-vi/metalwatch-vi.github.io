# Darwin DirectStorage, Presentation, Fault Recovery, Shared-TDP & Runtime Traps

> **Blueprint `v1.1` · `Playbook v3.2` · `Schema 2.1` (Audited 2026-12-09):** VFS `F_NOCACHE`, `os_sync_wait_on_address`, `pthread_set_qos_class_self_np`, `CAMetalLayer`, `MTLFXFrameInterpolator` (macOS 26.0+), `MTL4CommandQueue`, `MTLSharedEvent`, `MTLIOCommandQueue`, and `AudioWorkIntervalCreate` semantics are `apple_docs`/`guest_exact` (verified against Apple SDK headers, XNU `f6217f89` `bsd/vfs/vfs_cluster.c`, `bsd/pthread/pthread_workqueue.c`, `osfmk/kern/thread_policy.c`, `osfmk/vm/vm_map.c`, Wine `ntdll/heap.c` / `server/thread.c`, and LLVM `libc++` PR `#202519`). Console-port behavior comes from `mac_verified` Apple Silicon traces (`srt54558/macbox-gdk 8ed3a75/b58d4e1`, `BareMetalVI #953/#1011`, `larp-macos §4.14/§4.21/§4.23`, `ForjaVI #16` / `272b98b5d` / `715687658`, `mullion 54b0c9abc`, `MacBox #29/#44/#47/#49`, `larp #1000`). Adjacent Apple Silicon measurements (`mac_verified_adjacent`) always name their workload and OS (`deltafin appleHw/colibriMetal/ds4Metal` M1 Max/M5 Max, `playport 0157/0163/0172` iOS/Apple Silicon, `nxnative #1817/#2777`, `marzent/wine-msync`, `ripunzip #126`, `KosmicKrisp`, `"The Gap Is the Loop"` M4 macOS 15.7.4). Unproven internal driver mechanisms remain `hypothesis` paired with 15-min tests.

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

// dst_mtl_contents, off, and len SHOULD be multiples of getpagesize() (16 KiB) and >= 16 KiB
// for IO_DIRECT. Tail/short retries remain functionally safe via cluster_read_direct fallback.
ssize_t pread_into_metal_staging(int fd, off_t file_size, void *dst_mtl_contents,
                                 size_t len, off_t off) {
    if (off < 0 || off > file_size) { errno = EINVAL; return -1; }
    size_t max_len = (size_t)(file_size - off);
    if (len > max_len) len = max_len;
    uint8_t *p = (uint8_t *)dst_mtl_contents;
    size_t done = 0;
    while (done < len) {
        ssize_t n = pread(fd, p + done, len - done, off + (off_t)done);
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (n == 0) break; // Unexpected EOF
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

## 2. Presentation, `CAMetalLayer` 3-Drawable Cap, MetalFX FG & Metal 4 Pacing

### Drawable Exhaustion Under MetalFX Frame Generation (`apple_docs` + `mac_verified`)

- **`CAMetalLayer` Hard Limits (`apple_docs`):** `maximumDrawableCount` accepts strictly **`2` or `3`** (default `3`; any other value throws an Objective-C exception). `allowsNextDrawableTimeout` defaults to `YES`, blocking `-[CAMetalLayer nextDrawable]` for **up to `1.0 s`** before returning `nil` when all 3 drawables are occupied (by WindowServer scanout, queued GPU work, or un-released app references).
- **MetalFX Frame Interpolation Availability (`apple_docs`):** `MTLFXFrameInterpolatorDescriptor`, `MTLFXFrameInterpolator` (Metal 3 CB), and `MTL4FXFrameInterpolator` (Metal 4 CB) are **`macOS 26.0+`** SDK symbols. Always probe `[MTLFXFrameInterpolatorDescriptor supportsDevice:device]` or `supportsMetal4FX:device` at runtime and verify non-`nil` creation; fall back cleanly to scaling-only on macOS 15.
- **The `90-560 ms` `nextDrawable` Stall (`mac_verified`, `srt54558/macbox-gdk 8ed3a75` & `b58d4e1`):**
  - Frame Generation consumes **2 drawables per native rendered frame** (interpolated + real). When native GPU frame time exceeds **`~45 ms`** (plus interpolator cost), submitting both drawables while WindowServer still holds the on-glass drawable exhausts the 3-slot pool, stalling `nextDrawable` for **`90-560 ms`**.
  - **Fix 1 (`8ed3a75`):** Gate FG submission on **`fg_inflight_drawables <= 1`** before acquiring the intermediate drawable (note: decrementing in `addCompletedHandler:` tracks GPU-pending FG drawables; Core Animation may still pin the drawable briefly afterward, so pair this gate with late acquisition and offscreen RTs).
  - **Fix 2 (`b58d4e1`):** Keep **`displaySyncEnabled = YES`** when using paced FG presentation (`presentDrawable:afterMinimumDuration:` / `presentAtTime:`); disabling VSync under paced FG triggered `210-560 ms` stalls.

### Offscreen Decoupling, Metal 4 Drawable Sync & Direct-to-Display

1. **Late `nextDrawable` + Private Offscreen Back Buffers:** Render the 3D frame, MetalFX upscaling, and FG into bounded `MTLStorageModePrivate` textures (budget RAM carefully on 16-24 GB Macs: three `3840x2160` `RGBA16Float` targets cost `~190 MiB` before history/depth/motion). Acquire `CAMetalDrawable` inside a single presentation owner (`PresentThread` / `@autoreleasepool`) immediately before the final copy pass, and drop strong references right after scheduling presentation. Release all FG tokens on `nil` drawable, resize, occlusion, or commit error.
2. **Metal 4 Explicit Drawable Ordering (`apple_docs`, macOS 26+):** Encode scene/upscale CBs before acquiring the drawable, then execute strictly:
   `[queue waitForDrawable:d]` -> `[queue commit:cbs count:n options:opts]` -> `[queue signalDrawable:d]` -> `[d present]` (or `presentAfterMinimumDuration:` / `presentAtTime:`).
   Calling `signalDrawable:` after `present` or twice violates the contract; `waitForDrawable:` orders GPU access only (it does not remove CPU blocking in `nextDrawable`).
3. **`CAMetalDisplayLink` (`macOS 14+`) & `presentsWithTransaction`:** Prefer `CAMetalDisplayLink` (`update.drawable`, `targetTimestamp` vs `targetPresentationTimestamp`, `preferredFrameLatency = 2`; target 120 Hz on ProMotion fullscreen) over main-thread `MTKView` callbacks. Keep `presentsWithTransaction = NO` (avoids Core Animation main-thread transaction sync). Never pace frames with `waitUntilCompleted` (blocks longer under Direct scanout).
4. **Direct-to-Display & `framebufferOnly = YES` (`apple_docs` + `mac_verified_adjacent`):** Keep **`CAMetalLayer.framebufferOnly = YES`** (preserve lossless framebuffer compression and scanout eligibility by running compute post-FX / MetalFX offscreen and using a final render-pass fullscreen triangle into the drawable). Direct-to-Display (`MTL_HUD_ENABLED=1` `"Direct"` vs `"Composited"`) requires AppKit fullscreen (`toggleFullScreen:`), `opaque = YES`, matching RGB format/colorspace, and no extraneous overlapping/underlying AppKit painting layers (especially strict on M1/M1 Max). Always verify `"Direct"` empirically in the HUD.
5. **Game Mode `.app` Bundle Requirement (`apple_docs`, macOS 26+):** Raw binaries launched from Terminal do **NOT** trigger Game Mode; ship inside a `.app` bundle declaring `LSApplicationCategoryType = public.app-category.games`.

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
- **Atomic Generation State Machine (`running -> faulted -> rebuilding -> running/failed`):**
  1. On first fatal error (`PageFault`/`Timeout`/`Internal` with `SubmissionsIgnored`) or watchdog timeout: atomically transition generation to `faulted`, halt new submissions, and drop late callbacks carrying the old generation ID. (If `AccessRevoked`, escalate to process restart.)
  2. **Cancel CPU waiters with explicit error:** **NEVER fake-advance a success `MTLSharedEvent.signaledValue`!** Advancing a success fence tricks downstream consumers into reading unrendered/corrupt data. Wake waiting I/O and worker threads with a generation-aborted error code.
  3. **Rebuild inside `@autoreleasepool`:** Allocate fresh `MTLCommandQueue` / `MTL4CommandQueue`, timelines/events, and `MTL4CommandAllocator`s while **reusing the existing `CAMetalLayer`** (preserves Metal HUD metrics). Retain in-flight resources until Metal confirms completion (or terminate render worker if unconfirmable), detach old residency sets cleanly (`mach-vm-uma.md`), and rebuild transient RTs/FG history from valid CPU state.
  4. **Circuit breaker:** Cap rebuilds (e.g., `<= 3` per `10 s`) before failing out cleanly so persistent shader bugs do not escalate into `AccessRevoked`.

---

## 4. Wine & D3DMetal Runtime Traps: Fence Recheck, Per-Thread Heaps & Loader Signing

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
- **Four Other Multi-Threading Traps on macOS:**
  1. **Single `MTL4Compiler` & `MSC` isolation (`KK_WORKAROUND_11`, `FB22683138`):** Concurrent `MTL4Compiler` instances or concurrent `IRCompilerAllocCompileAndLink` calls corrupt heap. Share strictly **1 `MTL4Compiler` per `MTLDevice`** and serialize or multi-process-isolate `MSC`.
  2. **Mandatory `@autoreleasepool` on raw pthreads/Wine threads:** Missing pools leak `600+ MiB/min` during PSO compile or `MTLBuffer` work; prefer unretained `MTL4CommandBuffer` + explicit residency sets to avoid ARC `SideTable` contention.
  3. **Rosetta 2 `MTLHeap` 16 KiB rounding (`KK_WORKAROUND_8`):** Align `MTLHeap` sizes to 16 KiB multiples under Rosetta 2 on macOS 26.4-26.5.
  4. **Wine Sync Backend (`mac_verified_adjacent`):** On macOS Wine/CrossOver, use **`msync` (`WINEMSYNC=1`, `marzent/wine-msync`)** (shared-memory fast path + `__ulock_wait2` + Mach semaphores via `wineserver` `mach_msg` pump; watch priority inversion on `wineserver` under heavy multi-object `WaitForMultipleObjects`). Note: **`ppsync`** (`playport 0157`: `425 -> 9 IPCs/frame`, `-40 mW`) is Playport's **iOS single-process** userspace driver, NOT a macOS multi-process Wine backend. In native ARM64 runtimes, use `os_sync_wait_on_address` + `os_unfair_lock` directly.

### Ad-Hoc Signing the Wine Loader (`mac_verified`, `larp-macos §4.23` & `MacBox #29/#44/#47`)

- **Empirical Mitigation:** Running **`codesign --force --sign - <wine_loader>`** (`own-wine.sh`, **without `-o runtime`**, which would enforce Library Validation and break Wine DLL injection) eliminated 3-5 min D3DMetal host RT faults on M4 Max 128 GB macOS 27.2.1 (`18` starts + `30 min` full-RT zero faults; `0/5` signed vs `2/5` unsigned page-fault starts in alternating 120 s pairs) and fixed MetalFX Temporal timeouts in `MacBox #29/#44/#47`. (Note `larp-macos` `7ff7ed1` still observed occasional hangs on signed loaders under separate conditions; treat as a high-ROI local mitigation paired with generation recovery.)
- **Kernel Fact vs Hypothesis:** Unsigned x86_64 binaries under Rosetta 2 run with `CS_SIGNED = 0` and an absent `CDHash`; ad-hoc signing adds `LC_CODE_SIGNATURE` + `CS_ADHOC | CS_SIGNED | CS_VALID` + a valid kernel `CDHash` (`apple_docs`, XNU `bsd/sys/codesign.h`). Whether the 3-5 min RT failure stems from XPC `audit_token`/`CDHash` checks in `MTLCompilerService`/`ANECompilerService`, shader cache keying, or `oahd` page validation remains a **`hypothesis`** isolated by Test 7.4 (`codesign -dvv` + `log stream`).

---

## 5. Shared-TDP Law, Passive Sync, DVFS Pipelining & Thermal Governance

On Apple Silicon, CPU and GPU share one SoC power and thermal budget:
1. **Active CPU spin starves GPU TDP (`mac_verified_adjacent`, `colibriMetal.md`, M5 Max 128 GB):** Combining an active ~97% spin-wait with OpenMP hot-team affinity inflated GPU attention-phase time **`2.93x` (`76 s -> 223 s`)** and cut overall throughput **`-39%` (`2.06 -> 1.25 tok/s`)**; restoring passive waits recovered GPU time (`223 s -> 85 s`).
2. **Default `PAUSE -> YIELD`, not `WFE` (`mac_verified_adjacent`, `playport 0162/0163`, iOS):** Lowering `PAUSE -> WFE` raised mean FPS `+8.7%` but spiked `>150 ms` hitches (`3-4 -> 18-26` per 90 s, p99 `108-117 -> 158-175 ms`) on hot iOS Apple Silicon. Keep `PAUSE -> YIELD` as the baseline translator rule for short spins (remembering `YIELD` is a CPU hint, not `sched_yield()`) and use passive waits for longer blocks; re-verify XNU macOS tail behavior via A/B.
3. **Default `0 us` Spin on GPU Waits: Use `[MTLSharedEvent waitUntilSignaledValue:timeoutMS:]` (`apple_docs`):**
   - **Ban `ds4Metal` flag-word polling for multi-ms AAA frames:** `ds4Metal`'s `1-3 us` `Shared` RAM flag-word poll was designed for sub-millisecond inter-kernel handoffs (86 gates/token). Polling a `Shared` word on a `USER_INTERACTIVE` thread across a `16-50 ms` AAA frame burns `4-8 W`, starves GPU TDP, and triggers XNU spin-demotion to E-cores (`BareMetalVI #953` logged `1.7M/s` DirectStorage spin-polls causing E-core demotion). Keep GPU wait spin at **`0 us` by default** (only test a hard-capped `<= 20-50 us` spin if proven to lower hot-device p99 on an imminent handoff).
   - **Native Passive GPU Wait (`macOS 12+`, `apple_docs`):** Prefer **`[MTLSharedEvent waitUntilSignaledValue:val timeoutMS:slice]`** over GCD `MTLSharedEventListener` hops for direct thread waits. It sleeps in kernel at `0%` CPU; call it in a bounded loop (e.g., `10-50 ms` slices) checking generation fault state so `SubmissionsIgnored` never deadlocks. For `ForjaVI 715687658` premature-wake races where a listener fires before a completion handler publishes CPU state, gate on an explicit acquire/release state machine (never tie CPU data visibility solely to an unrelated event value).
4. **Guarded `libc++ std::atomic::wait` (`mac_verified`, `mullion 54b0c9abc` + LLVM PR `#202519`):** LLVM PR `#202519` (June 2026, closing issue `#146142`, LLVM `23.1.0`) migrated Darwin `libc++` from `__ulock_wait` to `os_sync_wait_on_address` for new deployment targets, **but `libcxx/__thread/poll_with_backoff.h` still calls `high_resolution_clock::now()` before checking the atomic predicate** (`mullion`: `9.2-14.7%` `__wine_syscall_dispatcher` + `1.6-5.3%` `mach_continuous_time` on encode thread). Always pre-check (`if (val.load(order) == old) val.wait(old, order);`) or call `os_sync_wait_on_address` directly.

### Hardened Darwin `os_sync_wait_on_address` (`macOS 14.4+`, `apple_docs`)

- **Exact Contract (`<os/os_sync_wait_on_address.h>`, `<os/clock.h>`):** Strictly `4` or `8` bytes aligned; flags (`*_NONE` intra-process vs `*_SHARED` cross-process, never `*_SHARED` for intra-process `MTLBuffer`s) must match between wait and `os_sync_wake_by_address_any`/`_all`. **`OS_CLOCK_MACH_ABSOLUTE_TIME` (`32`) is the ONLY valid clock ID** (`OS_CLOCK_MACH_CONTINUOUS_TIME` does **not** exist in `os_clockid_t`!). Passing `timeout_ns == 0` or `deadline == 0` returns **`EINVAL`**. Returns `>= 0` on wake OR value mismatch (**never `EAGAIN`**). **Zero priority-inversion inheritance:** use `os_unfair_lock` or `pthread_mutex_t` for ownership locks (`CRITICAL_SECTION`, exclusive `SRWLOCK`).

```c
#include <errno.h>
#include <stdatomic.h>
#include <stdint.h>
#include <os/clock.h>
#include <os/os_sync_wait_on_address.h>

// Strictly 4-byte or 8-byte aligned intra-process waits (macOS 14.4+).
// Route 1/2-byte Win32 WaitOnAddress through an address-keyed epoch + mutex/condvar table.
int darwin_wait_on_address_u32(_Atomic uint32_t *addr, uint32_t undesired, uint64_t deadline_abs) {
    int transient_faults = 0;
    for (;;) {
        uint32_t cur = atomic_load_explicit(addr, memory_order_acquire);
        if (cur != undesired) return 0;

        int ret;
        if (deadline_abs == UINT64_MAX) {
            ret = os_sync_wait_on_address(addr, cur, sizeof(uint32_t),
                                          OS_SYNC_WAIT_ON_ADDRESS_NONE);
        } else {
            uint64_t dl = (deadline_abs == 0) ? 1 : deadline_abs; // 0 returns EINVAL
            ret = os_sync_wait_on_address_with_deadline(
                      addr, cur, sizeof(uint32_t), OS_SYNC_WAIT_ON_ADDRESS_NONE,
                      OS_CLOCK_MACH_ABSOLUTE_TIME, dl);
        }
        if (ret >= 0) return 0; // Caller MUST re-check higher-level predicate
        if (errno == EINTR) continue;
        if (errno == EFAULT && ++transient_faults <= 8) continue; // Bounded transient copyin retry
        if (errno == ENOMEM && ++transient_faults <= 8) continue;
        if (errno == ETIMEDOUT) return ETIMEDOUT;
        return errno; // EINVAL / EDOM / persistent EFAULT are fatal contract errors
    }
}
```

### GPU DVFS Idle-Bubble Pipelining & Thermal Governance

- **1-Ahead Pipelining vs Synchronous Gaps (`mac_verified_adjacent`, `"The Gap Is the Loop"`, M4 macOS 15.7.4):** Synchronous `submit -> wait -> submit` loops suffered `~2.94 ms` GPU idle gaps (CPU DVFS falling while blocked + `3.5-7.7%` active GPU degradation on resume). Pipelining **1 frame ahead (2 native frames in flight on 24+ GB Macs; keep 1 native in flight on 16 GB until memory clears)** cut idle gaps by **`95%` (`2.94 -> 0.14 ms`)** at `0.30 W` CPU power (vs `1.65 W` spin); 2-ahead (`0.14 -> 0.12 ms`) added latency for no gain. Avoid submitting GPU work from `QOS_CLASS_BACKGROUND` (`+31-36%` wider gaps) or overloading E-cores with heavy DRAM bandwidth during active GPU passes. Use GPU-side `encodeWaitForEvent:` gates inside coarse CBs instead of splitting CBs for CPU waits.
- **`NSActivityLatencyCritical` Correction (`apple_docs` + `mac_verified_adjacent`):** `NSActivityUserInitiated | NSActivityIdleDisplaySleepDisabled` and `NSActivityLatencyCritical` disable App Nap, display sleep, and timer coalescing, **but do NOT prevent GPU DVFS downclocking**. Keep GPU fed via async pipelining.
- **Thermal Governance (`apple_docs` + `FB7528845`):**
  - **DELETE `IOPMGetThermalWarningLevel`:** Non-functional since macOS 10.14/10.15 (`FB7528845`, `/IOKit/Power/ThermalWarning` unpopulated).
  - Read `NSProcessInfo.processInfo.thermalState` before registering its notification (App Store safe). Because `.fair` merges kernel `Moderate` (warm, unthrottled) and `Heavy` (actively throttling), non-App-Store runtimes may additionally observe **`"com.apple.system.thermalpressurelevel"`** via `notify_register_dispatch` / `notify_get_state` (`0=Nominal, 1=Moderate, 2=Heavy, 3=Trapping, 4=Sleeping`, zero root) paired with GPU-ms slope hysteresis:
    - **Moderate / `.fair` + rising p95:** Cap `maximumConcurrentCompilationTaskCount = 1`, throttle speculative prefetch/decompression.
    - **Heavy / `.serious`:** Disable FG if pacing or memory degrades, step down MetalFX dynamic input resolution scale (note fanned MacBook Pros have a `~95-120 s` fan-ramp lag per `BareMetalVI #812`; fanless Airs must be tuned for sustained thermal plateau).
    - **Trapping / `.critical`:** Protect audio and essential streaming while shedding non-essential visual load; recover in steps only after sustained nominal stability.

---

## 6. `M1-M6` Core Topology, Wine QoS `EPERM` & Real-Time Audio Workgroups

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

### Exact XNU Root Cause of Wine QoS `EPERM` (`apple_docs` + `mac_verified`, `ForjaVI 272b98b5d`)

- In XNU (`bsd/pthread/pthread_workqueue.c:bsdthread_set_self` & `osfmk/kern/thread_policy.c`), calling any legacy POSIX/Mach scheduling policy (`pthread_setschedparam()`, `THREAD_PRECEDENCE_POLICY`, `THREAD_EXTENDED_POLICY`, `THREAD_TIME_CONSTRAINT_POLICY`) removes `TASK_POLICY_QOS` (`THREAD_QOS_UNSPECIFIED`), causing all subsequent `pthread_set_qos_class_self_np()` calls on that thread to fail permanently with **`EPERM`** (`!thread_has_qos_policy(th)`). Wine's `server/thread.c:apply_thread_priority` invokes these Mach policies on guest threads.
- **Clean Fix:**
  - **Hybrid Wine + Metal:** Never try to re-QoS Wine guest threads; spawn dedicated **native macOS host pthreads** configured with `pthread_attr_set_qos_class_np(&attr, qos, 0)` *prior* to `pthread_create()` for Metal submit/encode, `PresentThread`, and DirectStorage I/O (or, if patching Wine Unix ntdll, route Win32 priority mapping to QoS instead of legacy Mach policies).
  - **Pure Native ARM64:** Ban `pthread_setschedparam()` process-wide (except isolated RT audio threads).

### Real-Time Audio Workgroups (`apple_docs`, `<AudioToolbox/AudioWorkInterval.h>`)

`AudioWorkIntervalCreate` is a **real public Apple SDK symbol** (macOS 11+, link `AudioToolbox`). Follow Apple's two-case contract (correcting earlier `playport 0172` iPhone A19 Pro notes, where `44-47%` measured real-time audio delivered under thermal clamp, not underruns):
- **Case A (Helper threads synchronous/parallel with Core Audio HAL / AUHAL callback):** **DO join** the device's existing workgroup via `kAudioOutputUnitProperty_OSWorkgroup` (AUv2) or `AUAudioUnit.osWorkgroup` (AUv3) using `os_workgroup_join(wg, &token)` / `os_workgroup_leave(wg, &token)` on each helper thread.
- **Case B (Independent async console audio mixer/producer on its own cadence):** Create an isolated interval via `AudioWorkIntervalCreate("AudioProducer", OS_CLOCK_MACH_ABSOLUTE_TIME, NULL)`, join with `os_workgroup_join()`, assign `THREAD_TIME_CONSTRAINT_POLICY` (converting real device period/compute budget to Mach ticks; do NOT call `pthread_set_qos_class_self_np` afterward), and bracket every cycle with `os_workgroup_interval_start()` / `os_workgroup_interval_finish()`. Keep I/O, decompression, allocations, and renderer locks strictly off the RT audio thread, and attach an auto-demote utilization guard if wrapping unverified guest audio code.

*(Note: Dual-mapped JIT pools / `MAP_JIT` and ARM64 silent integer div-by-zero traps are documented in `aot-hw-tso-post-rosetta.md`.)*

---

## 7. Deterministic T0 Benchmark Hygiene & 1-Hour Validation Protocol

### Eliminating macOS Benchmark Saboteurs (`mac_verified` + `mac_verified_adjacent`)

1. **T0 Settled Window (`ForjaVI #16`, M1 Max):** Measure **settled 5 s windows** strictly after `pipeline_wait == 0.00` (verify both raw wait counter and rounded log == `0`, plus `gpu_errors == 0`) and **strictly before** the `~30-40 s` idle camera transition (which shifted FPS `~15.3 -> ~10-11` on identical code). Keep window unoccluded and focused (`MacBox #49` / `larp-macos §6.1`: occluded windows inject `180-1,000 ms` `nextDrawable` gaps).
2. **`mediaanalysisd` / `photoanalysisd` Silent Saboteur (`"The Gap Is the Loop"`, M4 macOS 15.7.4):** Consumed **`~10 W` GPU power**, cut UMA bandwidth `~50%`, and inflated GPU latency **`+57%`** while `NSProcessInfo.thermalState` remained **`Nominal`**. Verify `mediaanalysisd`, `photoanalysisd`, `mds_stores` (Spotlight on fresh archives), `oahd` (Rosetta AOT), and `MTLCompilerService` CPU/GPU deltas between pre-T0 and post-T1 are near zero.
3. **Ban In-Window External Polling (`"The Gap Is the Loop"`):** Running `powermetrics` (`1000 ms` vs `200 ms`) shifted GPU idle gaps by **`5x`**, and polling `ps` shifted gaps by **`30%`**. Capture boundary snapshots strictly **before T0 and after T1**; during the window, write only to an in-memory lock-free ring buffer (`kernelStartTime`/`GPUStartTime`/`GPUEndTime`, `MTL4CommitFeedback`, `nextDrawable` block ms, `CAMetalDrawable.presentedTime`, `pipeline_wait` raw count, `cb_error_count`, GPU execution canary) plus disabled-by-default `os_signpost` intervals.
4. **Always-On Retroactive Tracing (`WWDC26 #388`, macOS 27+):** Use `metalperftrace collect /tmp --last 5m` after a run (zero in-window observer overhead; on macOS 15/26 use Instruments `Metal System Trace` / `xctrace` on a separate profiling pass). Run **A/B/B/A interleaved trials** on AC power at 100% battery, separating native rendered/presented FPS from FG-interpolated output.

### Four-Part 1-Hour Validation Protocol

1. **Storage Tier & `MTLIO` Sweep (15 min):** Per volume (internal base/Pro/external USB4), test `256 KiB / 1 MiB / 4 MiB` x `QD 1/2/4/8` with 1 shared `fd` (`F_NOCACHE`, 16 KiB aligned) vs misaligned perturbation vs `MTLIOCommandQueue` on raw/compatible assets. Record GB/s, CPU %, p99 asset-ready latency, and `vm_stat` UBC growth. Select lowest QD that meets streaming deadlines under live render load.
2. **Presentation, FG & Generation Fault Harness (15 min):** Hold scene/GPU load constant (`35/45/55 ms`) across: FG off, FG early-acquire, FG late-acquire, and FG late-acquire + `fg_inflight_drawables <= 1` (`displaySyncEnabled = YES`). Verify `nextDrawable` p99, `"Direct"` HUD mode, and `presentedTime` intervals. Inject a feedback error and a missing-completion timeout alongside null root CBV/SRV/UAV cases across 20 rebuild cycles; verify zero stuck waiters, zero fake frames counted, and stable `phys_footprint` / `currentAllocatedSize`.
3. **Passive Sync, Pipelining & Shared-TDP Soak (15 min):** On a thermally warm chassis (A/B/B/A), compare baseline spin-waits / `WFE` / synchronous submit against `0 us` spin (`[MTLSharedEvent waitUntilSignaledValue:timeoutMS:]` + `os_sync_wait_on_address` + guarded `atomic::wait` + `PAUSE -> YIELD`) and 1-ahead pipelining. Confirm higher sustained GPU MHz, lower hot-device p95/p99, `< 1%` encode-thread time in clock syscalls, and zero audible RT audio misses under GPU load.
4. **Wine Loader Signing & Multi-Thread Heap A/B (15 min, Wine/D3DMetal stacks):** On identical directories, RT policy, and shader caches, compare unsigned vs `codesign --force --sign -` loader (`codesign -dvv` + `log stream` filtering `oahd`/`MTLCompilerService`/`AMFI`/`Metal`), plus shared vs 32 TID-indexed `HEAP_NO_SERIALIZE` heaps on multi-threaded shader translation. Also inject a 50 ms dropped Win32 fence event to verify `wait_d3d12_fence_safe` recovers cleanly without hang or spin.
