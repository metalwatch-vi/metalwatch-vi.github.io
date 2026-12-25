# Darwin DirectStorage, Presentation, Fault Recovery, Shared-TDP & Runtime Traps

> **Blueprint `v1.12` · `Playbook v3.13` · `Schema 2.1` (Updated 2026-12-25):** VFS `F_NOCACHE`, `os_sync_wait_on_address`, `TASK_OVERRIDE_QOS_POLICY`, `pthread_set_qos_class_self_np`, `CAMetalLayer`, `MTLFXFrameInterpolator`, `MTL4CommandQueue`, `MTLSharedEvent`, `MTLIOCommandQueue`, and `AudioWorkIntervalCreate` semantics are `apple_docs`/`guest_exact`. Console behavior comes from `mac_verified` traces (`0xjohnny #123/#133`, `srt54558 #87/#114/#166/#182/#262/#286/#291/#308/#311/#313`, `BareMetalVI #812/#953/#1011/#1019/#1082/#1085`, `larp-macos §4.14/§4.23/8b8de943/c97f36c`, `WinMac d217a8a/3dda229/#3/#10/#56/#111/6228e31`, `MetalX 8d83d80`, `BetterXen #904`, `ForjaVI #16/272b98b5d/715687658`, `ZverDVD 71e49fc`, `mullion 54b0c9abc`, `MacBox #29/#44/#47/#49`, `MetalWatch #26/#27`, `zzoko 0020`, `vodka ad61e45`, `vodka-macos 9f73c02/7d70665/a6d3b79/27e9e80`). Adjacent evidence (`mac_verified_adjacent`) names its workload (`dttdrv/mullion #540/#626`, `Uzen v4.7`, `AnyPS5-ARM #246`, `MoltenVK #2876`, `FH2-Port-AppleSilicon`, `deltafin`, `playport`, `nxnative`, `KosmicKrisp`). Unproven mechanisms remain `hypothesis`.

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
- **Atomic Generation State Machine (`running -> faulted -> rebuilding -> running/failed`):** (1) On first fatal error/watchdog timeout: transition to `faulted`, halt submits, drop stale callbacks (`AccessRevoked` -> process restart); (2) **Cancel CPU waiters with error** (NEVER fake-advance `MTLSharedEvent.signaledValue`); (3) **Rebuild inside `@autoreleasepool`:** fresh queues/events/allocators while **reusing existing `CAMetalLayer`**, retain in-flight resources until completion, detach old residency sets (`mach-vm-uma.md`); (4) **Circuit breaker:** cap rebuilds (`<= 3 / 10 s`).
- **Apple7 1h+ Stability (`mac_verified`, `ZverDVD #17` / `71e49fc`):** Keep `FAST_IR=0` and `INDIRECT_NO_CLAMP=0` on M1 Max `Apple 7` to eliminate `SubmissionsIgnored` code `4` faults over `1h+` open-world sessions.
- **`bug_type 284` FG Differential (`MetalWatch #27`, `goodshepard`, M1 Max 64 GB):** FG-on freezes produce `code 2` GPU hangs (`MMU interrupt`), whereas FG-off freezes produce `code 3` page faults (3x nonzero `BIF0 read-fault` 192 B apart in a 4 KiB region) escalating to `code 4` revoked GPU at `13.2/51.8 GiB` with `0` refused wraps while the CPU frame counter keeps incrementing.
- **P10 Exit CB Wedge & `MTL4Compiler` XPC Storm (`srt54558 #291/#311` & `#308/#313`):** Exit teardown draining only serial events leaves present/MetalFX CBs in flight, wedging `IOGPUWorkQueue::addCommandToTail_slow` at P10 (`1578 MHz / ~33 W`, `0.00 GPU ms/s` until reboot) -> **refcount every committed CB until its completion handler (`MACBOX_METAL_EXIT_DRAIN_MS=5000`)**. Separately, unbounded cold `MTL4Compiler` XPC bursts wedged `MTLCompilerService` for `86 min` (`btn_rst` hard reset on M4 Max) -> preserve warm Metal 3 caches when `MACBOX_METAL_MTL4_COMPILER` is unset and bound XPC concurrency.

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
- **Six Multi-Threading, Wine, D3DMetal & Lifetime Traps on macOS:**
  1. **Single `MTL4Compiler`, `cores-1` Compile Pool & Prewarming (`KK_WORKAROUND_11`, `mullion #540`, `BetterXen #904`):** Strictly **1 `MTL4Compiler` per `MTLDevice`**; cap shader compiler threads to **`cores - 1` at below-normal priority (`mullion #540`)** to prevent game-thread CPU starvation, and launch background `-O3` PSO prewarming `45-163 s` ahead (`#904`).
  2. **Mandatory `@autoreleasepool` & `ulimit -n 10240` (`BareMetalVI #1019`):** Wrap raw pthreads/Wine threads in `@autoreleasepool` (`600+ MiB/min` leaks without) and raise `ulimit -n 256 -> 10240`.
  3. **D3DMetal `WriteBufferImmediate` No-Op & CoreAudio `44.1 kHz`:** Copy-zero indirect budgets via upload buffer (`8b8de943`); query `GetCurrentPadding()` or force `48 kHz` audio output (`WinMac`).
  4. **Clean GPU Teardown, `MTLSharedEvent` Recovery & Serial Ring (`srt54558 #87/#114/#166`, `AnyPS5-ARM #246`):** Replace cross-CB `MTLFence` queue chaining with CPU-bumpable **`MTLSharedEvent` (`#114`, eliminates `31 s` AGX NOP wedges)** and a **growable serial-indexed completion ring (`#166`, prevents `>1,024`-serial gaps freeing live resources)**; defer BDA buffer free until CB/queue idle (`#246`).
  5. **Relaunch Lock (`7873ab5`), `WINEMSYNC=1` (`WinMac #10`) & `LARP_KEEP_GRAPHICS_PIPELINES=1` (`larp-macos c97f36c`):** Guard launcher scripts during Wine shutdown. **`WinMac #10` (`2bacf6f`, 16 GB M5 Air):** `WINEMSYNC=1` Mach semaphores cut `wineserver` CPU **`20-47% -> 0.5-1%`** and eliminated **`~47 ms` `SetEvent` CPU/frame** (run `wineserver -k` once when toggling; use `16 KiB` `MTLHeap` align on Rosetta `26.4-26.5`). Verified negative result (`larp-macos c97f36c`): `LARP_KEEP_GRAPHICS_PIPELINES=1` gave `0 FPS` gain.
  6. **Wine `mmdevapi` Spatial-Audio Leak (`srt54558 #182` / `zzoko 0020`, M5 Max 64 GB):** Reopening spatial audio output left child `ISpatialAudioObject` refs keeping `IAudioClient` + `audio_client_timer` alive; after `~1 h`, **`~4,502` leaked timer threads** waking every `10 ms` burned **`74%` kernel CPU** and collapsed FPS to `~15`. Fix: stop stream and timer on client release (`mmdevapi-spatial-stream-release.patch`).

### Ad-Hoc Signing the Wine Loader & Preloader (`mac_verified`, `larp-macos #20/#21` & `WinMac #3/3dda229`)

- **Empirical Mitigation (`WinMac #3`, `MetalWatch #26`):** CrossOver can launch via an unsigned named link to `wine-preloader` (`CS_VALID=0`) even when the Wine wrapper/loader are signed, silently downgrading `MTLFXTemporalScaler` to spatial fallback. **`MetalWatch #26` (`goodshepard`, M1 Max 64 GB):** A Wine process can also pass on-disk `codesign` yet **lose `CS_VALID` (`0x1` in `csops(CS_OPS_STATUS)`) upon first window focus** if bundled `libMoltenVK.dylib` fails `codesign --verify --strict --arch x86_64` (ad-hoc re-signing only `libMoltenVK.dylib` kept `CS_VALID=Valid` after focus and restored `MTLFXTemporalScaler`, `258/258` tests). Run **`codesign --force --sign -`** on `<wine_loader>`, **`wine-preloader`**, and bundled `libMoltenVK.dylib` (`CS_VALID=1`, without `-o runtime`), and log `supportsDevice` vs `nil` factory vs wrapper fallback at startup (`larp-macos #20/#21`: 93m + 26m 4K DXR 1.1 with 0 GPU errors on M4 Max 128 GB).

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

### Exact XNU Root Cause of Wine QoS `EPERM` (`libpthread/include/pthread/qos.h` + `ForjaVI 272b98b5d`)

- Per `libpthread/include/pthread/qos.h` and XNU `bsdthread_set_self`, **any `pthread_setschedparam()` call** (or `THREAD_PRECEDENCE_POLICY` / `THREAD_EXTENDED_POLICY` / `THREAD_TIME_CONSTRAINT_POLICY`) **permanently opts a thread out of Darwin QoS** (`!thread_has_qos_policy(th)`), causing all subsequent `pthread_set_qos_class_self_np()` calls to fail with **`EPERM`**. Wine's `server/thread.c` invokes these Mach policies on guest threads.
- **Clean Fix:** Distinguish **thread QoS** from **task-level `TASK_OVERRIDE_QOS_POLICY`** (Section 5: `task_policy_set(mach_task_self(), ...)` requires no root and restores P-cluster clocks). Keep `QOS_CLASS_USER_INTERACTIVE` threads `<= physical P-cores` (oversubscription spikes `<5 FPS` windows `0% -> 11%`), leave detile/BCPack/audio workers on `QOS_CLASS_UTILITY`, and ban `pthread_setschedparam()` outside isolated RT audio threads.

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

### Four-Part 1-Hour Validation Protocol

1. **Storage Tier & `MTLIO` Sweep (15 min):** Per volume (internal base/Pro/external USB4), test `256 KiB / 1 MiB / 4 MiB` x `QD 1/2/4/8` with 1 shared `fd` (`F_NOCACHE`, 16 KiB aligned) vs misaligned perturbation vs `MTLIOCommandQueue` on raw/compatible assets. Record GB/s, CPU %, p99 asset-ready latency, and `vm_stat` UBC growth. Select lowest QD that meets streaming deadlines under live render load.
2. **Presentation, FG & Generation Fault Harness (15 min):** Hold scene/GPU load constant (`35/45/55 ms`) across: FG off, FG early-acquire, FG late-acquire, and FG late-acquire + `fg_inflight_drawables <= 1` (`displaySyncEnabled = YES`). Verify `nextDrawable` p99, `"Direct"` HUD mode, and `presentedTime` intervals. Inject a feedback error and a missing-completion timeout alongside null root CBV/SRV/UAV cases across 20 rebuild cycles; verify zero stuck waiters, zero fake frames counted, and stable `phys_footprint` / `currentAllocatedSize`.
3. **Passive Sync, Pipelining & Shared-TDP Soak (15 min):** On a thermally warm chassis (A/B/B/A), compare baseline spin-waits / `WFE` / synchronous submit against `0 us` spin (`[MTLSharedEvent waitUntilSignaledValue:timeoutMS:]` + `os_sync_wait_on_address` + guarded `atomic::wait` + `PAUSE -> YIELD`) and 1-ahead pipelining. Confirm higher sustained GPU MHz, lower hot-device p95/p99, `< 1%` encode-thread time in clock syscalls, and zero audible RT audio misses under GPU load.
4. **Wine Loader Signing & Multi-Thread Heap A/B (15 min, Wine/D3DMetal stacks):** On identical directories, RT policy, and shader caches, compare unsigned vs `codesign --force --sign -` loader (`codesign -dvv` + `log stream` filtering `oahd`/`MTLCompilerService`/`AMFI`/`Metal`), plus shared vs 32 TID-indexed `HEAP_NO_SERIALIZE` heaps on multi-threaded shader translation. Also inject a 50 ms dropped Win32 fence event to verify `wait_d3d12_fence_safe` recovers cleanly without hang or spin.
