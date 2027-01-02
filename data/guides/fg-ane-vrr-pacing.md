# Frame Generation, ANE XPC Offload, Split Present & VRR Pacing (M1-M6)

> **Blueprint `v1.0` · `Playbook v3.18` · `Schema 2.1` (Updated 2027-01-02):** Losslessly split from `upscaling-nax-metalfx.md` (`MTLFXFrameInterpolator` / `MTL4FXFrameInterpolator`, Apple Dev Forums `840795`, separate ANE offload `HybridMac #73`, out-of-process `arm64` Core ML ANE XPC worker `Hayt #134`) and `darwin-scheduler-present.md` (Split Present CB `Mullion #744/#666/#705/#706`, `CAMetalLayer` 3-Drawable Cap, `HedgehogWSI`, `Hayt #101`, VRR vs ProMotion laws), and expanded with Playbook v3.18 primary audits: 3-way CrossArch `redstone/ane-worker` proof (`Hayt #236`), permanent `500 ms` deferred-FG presenter lockout recovery (`Hayt #241`), VRR/LPM `obs_least` cadence tracking (`Hayt #231`) & non-ratcheting `way` reset (`HybridMac #141/#174`), and `MTLDrawable.presentedTime == 0.0` drop guard + AppKit/Foundation display & LPM notifications. Hardware/API contracts are `apple_docs`/`guest_exact`; console traces are `mac_verified`; adjacent WSI/DX12 measurements are `mac_verified_adjacent`. For pure upscaling (`MTLFXTemporalScaler`, `MTLFXTemporalDenoisedScaler`, FSR 4 NAX, HDR10), see **`upscaling-nax-metalfx.md`**. For Darwin scheduling, Wine exit, and XNU QoS, see **`darwin-scheduler-present.md`**.

> **Strict Native FPS (`FG=0`) Separation Law:** Every Frame Generation pacing, deferred presenter recovery, and ANE interpolation win in this blueprint (`Hayt #236/#241/#231`, `HybridMac #73/#141/#174`, `FDS v1.4.2`) is **FG-active only (`0.0 ms` impact when `FG=0`)**. Never report FG GPU-tax relief or interpolated frame cadence as native `FG=0` FPS!

---

## 1. Splitting Frame Submission from `CAMetalLayer.nextDrawable()` & 3-Drawable Cap

*(Losslessly migrated from `darwin-scheduler-present.md` Sections 1, 2, 8.2 & 9.)*

### Offscreen-First Submission Rule (`dttdrv/mullion #744/#666/#705/#706`, `WinMac #617`)
- **The `SyncInterval=0` CPU Block (`Mullion #666`, M4 60 Hz macOS 27.3):** Calling `-[CAMetalLayer nextDrawable]` on the render thread blocks **`8.32 - 9.14 ms/frame`** on CPU across **both Metal 3 and Metal 4** (vs **`0.15 - 0.16 ms`** offscreen). Encode and **commit** all offscreen scene/compute/RT/upscale `frameCBs` BEFORE acquiring a drawable, then run the strict 4-step Metal 4 present sequence inside a tight `@autoreleasepool`:
  ```objc
  [queue commit:frameCBs count:frameCBCount options:frameOpts];
  @autoreleasepool {
      id<CAMetalDrawable> drawable = [layer nextDrawable];
      if (!drawable) { release_fg_tokens(); return; }
      [presentCB beginCommandBufferWithAllocator:presentAllocator];
      [presentCB useResidencySet:presentResidencySet]; // layer.residencySet stays on queue
      encode_fullscreen_triangle_present(presentCB, offscreenColor, drawable.texture);
      [presentCB endCommandBuffer];
      [queue waitForDrawable:drawable];
      [queue commit:&presentCB count:1 options:presentOpts];
      [queue signalDrawable:drawable];
      [drawable present]; // or presentAfterMinimumDuration: / presentAtTime:
      [queue signalEvent:presentDoneEvent value:++presentEpoch];
  }
  ```
- **Queue Residency & Allocator Fencing (`apple_docs`):** Attach `layer.residencySet` once via `[queue addResidencySet:layer.residencySet]` (macOS 26.0+; `MTKView.residencySet` 26.4+). Never reset `presentAllocator` until `presentDoneEvent.signaledValue >= presentEpoch`. Never call `signalDrawable:` after `present` or twice.
- **`AsyncPresentRing` & Metal 4 `status == 5` Trap (`Mullion #705/#706`, `WinMac #617`):** Off-thread `AsyncPresentRing` (`MULLION_ASYNC_PRESENT=1`) cut producer burst time **`-63.2%`** (`260.2 -> 95.8 ms` on M4). Gate Metal 4 status strictly on **`Committed <= status <= Completed`** (checking `status >= Committed` misclassifies `WMTCommandBufferStatusError == 5` as committed!). `WinMac #617` (`WINMAC_MTL4_PRESENT_WHEN_DONE=1`) commits display present strictly post-upscaler completion to clear `4 s` Metal 4 stalls.
- **`HedgehogWSI v0.6.0-v0.6.2` & GPU-Bound Counterexample (`mac_verified_adjacent`):** `maximumDrawableCount = 2` cut end-to-end latency **`-16.65 ms`** (`48.86 -> 32.21 ms`, M4) and pre-input JIT pacing cut **`-14.53 ms`** at `0 ms` GPU copy cost. **Counterexample Trap:** Under heavily **GPU-bound** loads, an async offscreen staging ring **worsens latency `+5.0 to +6.4 ms`**, burns **`1.49 - 1.56 ms` GPU copy**, and uses **`14 MB` VRAM**; reserve async rings for CPU-stalled `SyncInterval=0` cases.
- **Notched Fullscreen `MastLayer` Scale (`Hayt #101`, `mac_verified`):** Aligning `MastLayer` scaling to integer `2.0x` on notched MacBook Pros (`1.93x -> 2.0x`) cut display present **`0.77 -> 0.42 ms` (`-45.5%`)**.

### `CAMetalLayer` 3-Drawable Cap, Direct-to-Display & Drawable Exhaustion (`srt54558 8ed3a75`/`b58d4e1`)
- **Hard Limits (`apple_docs`):** `maximumDrawableCount` accepts strictly **`2` or `3`** (default `3`); `allowsNextDrawableTimeout` defaults to `YES` (`1.0 s` block before returning `nil`; **never set `allowsNextDrawableTimeout = NO`**, which turns `1 s` stalls into deadlocks, `WinMac #445`).
- **`90-560 ms` `nextDrawable` Stall (`srt54558 8ed3a75`/`b58d4e1`, `mac_verified`):** FG consumes **2 drawables per native frame**; when native GPU exceeds `~45 ms`, submitting both exhausts the 3-slot pool (`90-560 ms` stall). Gate FG on **`fg_inflight_drawables <= 1`** (`8ed3a75`), keep **`displaySyncEnabled = YES`** under paced FG (`b58d4e1`; note `apple_docs` allows `displaySyncEnabled = NO` with `afterMinimumDuration:`, so `1 s` timeouts in `WinMac #240` stem from pool exhaustion, not an API ban), wrap late drops in a tight `@autoreleasepool` (`Hayt #134`), and never count failed display-copy encoders as presented (`WinMac #928`).
- **`CAMetalDisplayLink` (`macOS 14+`) & Direct-to-Display:** Prefer `CAMetalDisplayLink` (`preferredFrameLatency = 2`) over `MTKView` callbacks; keep `presentsWithTransaction = NO` and `CAMetalLayer.framebufferOnly = YES` (`metal4-sync-compute-tbdr.md` Section 5); verify `"Direct"` in `MTL_HUD_ENABLED=1` under AppKit fullscreen (`opaque = YES`). Hold **`ProcessInfo.beginActivity(options:reason:)`** directly in the foreground process (never hide active launchers with `.accessory` / `LSUIElement=1`).

---

## 2. `MTLFXFrameInterpolator` / `MTL4FXFrameInterpolator` Contract & Metal 4 Residency (`apple_docs`)

*(Losslessly migrated from `upscaling-nax-metalfx.md` Sections 3 & 6.4.)*

Supported on **`macOS 26.0+`**, **`Apple5+`** (`M1-M6`; always probe `supportsDevice:` / `supportsMetal4FX:`). Insert **after tone mapping**, linking the upstream scaler via `descriptor.scaler`:
- **Four Fatal Parameter Traps (`apple_docs`):**
  1. **`fieldOfView`** is vertical FOV in **DEGREES** (never radians).
  2. **`deltaTime`** is in **SECONDS** (`0.01667f` at 60 FPS, never ms).
  3. **`nearPlane` & `farPlane`** must be finite positive floats (clamp infinite Reversed-Z far plane e.g. `10000.0f`).
  4. **`shouldResetHistory = YES`** on frame 0, cuts, projection changes, and menus (bypass FG completely on static menus; on macOS 27+, set `requiresPrevColorTexture` if letting MetalFX track `prevColorTexture`, and pass unjittered `worldToViewMatrix`/`viewToClipMatrix`).
- **Three Valid HUD Separation Modes (NEVER pass HUD-composited `colorTexture` with `uiTexture = nil`):** (A) uncomposited offscreen `uiTexture` + `isUITextureComposited = NO`; (B) clean `prevColorTexture`/`colorTexture` + composited `uiTexture` + `isUITextureComposited = YES`; (C) interpolate HUD-free scene (`uiTexture = nil`) and render HUD on both real and interpolated frames.
- **Silent Metal 4 Residency Hazard (`Apple Developer Forums 840795`, M5 Max macOS 26.5.1):** Omitting explicit `MTLResidencySet` attachment on `MTL4FXFrameInterpolator` silently updates only **`2.9%` (`960 / 32,768`)** of output bytes instead of `100.0%` with zero validation error! Re-attach per-CB `MTLResidencySet`s covering all input, output, history, and motion textures on every fresh `MTL4CommandBuffer` recording.
- **Base-FPS Floor, Optical Flow & Hitch Bailout:** Gate FG strictly to `>= 35-40 FPS` native base; opt-in `MACBOX_METALFX_FG_FLOW=1` (`srt54558 #220`) provides luma-pyramid optical flow when titles lack MVs; bail out of FG + `afterMinimumDuration:` on severe hitches (`> 2x` EMA and `> 80 ms`, `WinMac #145`). For 3x FG HUD compositing (`vodka-macos #60`) vs `framebufferOnly = YES`, see `metal4-sync-compute-tbdr.md` Section 5.

---

## 3. Out-of-Process `arm64` Core ML ANE XPC Worker & 3-Way Proof (`Hayt #134/#236`, `HybridMac #73`, FG-Active Only)

*(Losslessly migrated from `upscaling-nax-metalfx.md` Sections 7-8 + enriched with v3.18 `Hayt #236`.)*

### 3-Way CrossArch `redstone/ane-worker` Proof (`Hayt #236`, `mac_verified`, FG-Active Only · `0.0 ms` at `FG=0`)
- Running AMD Redstone optical-flow / interpolation inside a dedicated thin **`arm64` Core ML ANE XPC worker (`redstone/ane-worker`)** delivered in 3-way CrossArch testing:
  - **`+50.0%` median presented FPS** vs inline GPU Redstone,
  - **`-3.4 ms` GPU** vs MetalFX FG,
  - **`47m 30s` zero-error soak** (`0` GPU faults).
- **Prior Core ML `.cpuAndNeuralEngine` Offload Anchor (`HybridMac #73` + `06d74fc`/`c2d9c18`, FG-Active Only):** Slashed per-generated-frame GPU cost **`7.1 -> 1.8 ms` (`-74.6%`)** on M4 Pro 1440p and **`2.6 -> 1.4 ms` (1080p) / `3.9 -> 1.9 ms` (1440p)** on M5 Pro, adding `+410 MB` RAM and `13 - 19 ms` ANE readiness latency (requires 5-frame pacing window, GPU-busy pacing floor, and 8-frame post-load grace window). Note also `FDS v1.4.2` release-reported `-31%` Retina FG GPU (`0.84 -> 0.58 ms`, FG-active only).

### Zero-Copy FP16 XPC Tensor Contract & ANE Dead Ends (`Hayt #134`, `apple_docs`)
- **Deterministic Memory Reclamation & Rosetta Interop:** Terminating the thin `arm64` XPC helper when FG disables guarantees **100% deterministic reclamation of Core ML / ANE weights and workspace RAM** (eliminating in-process retention on 16-24 GB Macs) and lets Rosetta `x86_64` hosts invoke native `arm64` ANE cleanly.
- **Exact Zero-Copy FP16 Layout & Sync:**
  - Wrap `IOSurface`-backed `CVPixelBuffer`s via **`MLMultiArray(pixelBuffer:shape:)`** with **`kCVPixelFormatType_OneComponent16Half`**, setting **`width = d_n`** and **`height = prod(d_0..d_{n-1})`**.
  - Pass handles across XPC via **`IOSurfaceCreateXPCObject()`** and pre-bind destinations with **`MLPredictionOptions.outputBackings`** (zero per-frame allocations; forbid `malloc`/`free` inside real-time inference loops).
  - Sync Metal queues and XPC worker via **`MTLSharedEvent.makeSharedEventHandle()`** with a strict **1-deep turn queue (`MAX_INFLIGHT = 2`)**.
- **Separate ANE vs GPU Timeline (`MTL4ML` / M5 NAX) & Verified ANE Dead Ends:**
  - Separate ANE (Core ML + `IOSurface`) runs on dedicated silicon asynchronously beside AGX, whereas **`MTL4MachineLearningCommandEncoder`** and **M5 `Apple10` NAX (`i8mpp`/`tensor_ops`)** execute **on the Metal GPU timeline** inside shader cores (`upscaling-nax-metalfx.md`).
  - **Dead Ends:** `.cpuAndNeuralEngine` silently falls back unsupported ops to CPU (verify placement with **`MLComputePlan`**!); **`BNNS Graph` is CPU/AMX only, NEVER ANE**; never hardcode universal `W8A8` vs `W8A16` ANE rules across chip/OS/model combinations.
  - **Native `FG=0` Frontier (`B-316-01`, `hypothesis`):** Exploit separate ANE on M3/M4 (lacking M5 NAX) for asynchronous native `FG=0` RT GI / shadow denoising overlapped with early G-buffer/shadow passes (60-min `FG=0` ABBA required, PSNR `>= 48 dB`).

---

## 4. Deferred-FG Presenter Stall Recovery (`Hayt #241`, FG-Active Only · `0.0 ms` at `FG=0`)

- **Permanent `500 ms` Lockout Bug:** In `bridge/metal/fg-presenter.h`, `fg_present_wait()` previously used `FG_PRESENTER_STALL_MS = 500` ms (identical to `HG_LIMIT` in `handoff-gate.h`) and latched `fg_present_failed = YES` on the first timeout. A single transient cold-compile or queue spike `> 500 ms` permanently disabled the deferred presenter for the entire session, forcing inline presentation and cascading late CBs.
- **Bounded Recovery Architecture (`Hayt #241`, merged, `mac_verified`):**
  1. **Separated Timeouts + Compile-Time Guard:** Set **`FG_COMPOSITION_STALL_MS = 1500`**, **`FG_PRESENTER_STALL_MS = 2000`**, and **`FG_COMPOSITION_MAX_STALLS = 3`**, enforced by:
     ```c
     _Static_assert(FG_PRESENTER_STALL_MS > FG_COMPOSITION_STALL_MS,
                    "slot exhaustion timeout must exceed composition timeout");
     ```
     so 2-slot continuous gameplay pressure cannot preempt a slow composition at `500 ms`.
  2. **Transient Epoch Recovery (Stalls `1/3` and `2/3`):** Advance `fg_present_epoch`, drop only the stalled frame, log `FG presenter composition stall`, and keep the deferred presenter alive; escalate to fallback only on 3 consecutive stalls (routing slot exhaustion through the same `fg_present_slot_timeout()` counter).
  3. **Whole-Frame Counter Reset:** Reset the consecutive-stall counter strictly on **whole-frame completion** in `fg_present_pair()` and `fg_present_row_ordered()` (`real_ok && fg_present_live(job)`), NEVER per individual image, so a partial-queue hang (generated frame completes while real frame stalls, or vice versa) still escalates cleanly.

---

## 5. VRR, ProMotion, LPM `obs_least` Cadence & Non-Ratcheting `way` Pacing (`Hayt #231`, `HybridMac #141/#174`, FG-Active Only · `0.0 ms` at `FG=0`)

### Continuous VRR vs Discrete ProMotion & `presentedTime == 0.0` Drop Guard (`apple_docs`)
- **Hardware Refresh Regime:** Inspect `displayUpdateGranularity`:
  - **Continuous VRR (`displayUpdateGranularity == 0.0`):** Reserve ceiling headroom **`T_target - T_min`** so jitter avoids VRR floor doubling.
  - **Discrete ProMotion (`g > 0`):** Quantize asymmetric FG pacing to whole display refreshes / exact **240 Hz divisors** and drop late intermediates (`ZverDVD 8f30f99 v2`: late originals `80% -> 2-4%`, midpoint error `15.4-16.0 -> 5.8-6.5 ms`; ban hardcoded `14 ms` midpoint caps like `WinMac #197` which break 16-20 real FPS cadence).
- **3-Drawable Ring Drain Floor (`FDS fd7b063`, `52fd5ed`):** Subtract **`max(gpu_ema, 2 * step_dt)`** when computing interpolation headroom, and demote **`3x -> 2x`** cleanly when GPU time outruns sustainable ring drain.
- **CRITICAL `MTLDrawable.presentedTime == 0.0` Drop Guard & OS Notifications (`apple_docs`):**
  - Per Apple's Metal `MTLDrawable` specification, **`presentedTime` returns `0.0` on unpresented or dropped frames**. **ALWAYS filter out `presentedTime == 0.0`** before computing inter-frame presentation deltas or updating `obs_least` / `way` estimators!
  - Combine closed-loop `presentedTime` tracking with **`NSApplication.didChangeScreenParametersNotification`** (display switches / refresh changes) and **`NSProcessInfoPowerStateDidChange`** (Low Power Mode `120 Hz <-> 60 Hz` transitions) to trigger immediate cadence re-probing.

### VRR / LPM `obs_least` Cadence Tracking (`Hayt #231`, merged, 26/26 `fg-pacing.sh` pass)
- **Late-Frame Phase Recovery (`vrr_resets`):** Reset phase cleanly after late spikes so multi-frame Redstone rows do not snowball (verified live on M4 Max `30.00 med / 30.00 mean FPS`, `mult=4x avg_made=3.00 missed=0`, clean recovery from `dropped_late=5` spike, zero false `cadence adapted` triggers).
- **Observed Cadence Tracking (`obs_least`):** Inside multi-frame rows (`p->row && p->many >= 2` with `cur_was > cur_plan + 0.001`), track `obs_least` so LPM (`120 -> 60 -> 120 Hz`) and external VRR (`120 -> 100 Hz`) shifts adapt cleanly without false triggers during 2x learning or 48 fps ProMotion. Tick `obs_recheck` on every `plan_shown` call (restoring 120 Hz while at 2x) and require `obs_n >= 6` so adaptation beats `PLAN_MISSES = 10` even when `push=1` halves samples.

### Non-Ratcheting Display-Transit Estimator (`way`) (`HybridMac #141/#174`, `mac_verified`)
- **Failure Mode:** Transient late copies (`25 - 45 ms`) after drawable acquire caused `way` (display-transit delay estimate) to ratchet upward and stay inflated for **`> 90 s`**, delaying real frames by **`17.7 - 23.4 ms`** (`2026-12-30-5` under `45 ms` late-copy bursts at 25 fps / 40-60 Hz VRR).
- **Fix & Diagnostics (`#141/#174`):** Bound/reset `way` non-ratchetingly after bailouts or clean intervals, collapsing recovery from **`> 90 s -> ~1 s`** with **`<= 2 ms` mean drift** (`4.2 - 4.9 ms` worst-case under `45 ms` late-copy stress). Log `plan in parts (5 s)` and `copies in parts (5 s)` (`WINMAC_FG_LATE=1`) separating real vs generated copy waits from GPU execution time.
