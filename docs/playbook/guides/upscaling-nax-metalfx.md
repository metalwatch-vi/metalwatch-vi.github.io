# MetalFX 4, FSR 4 INT8 NAX, MTLTensor & HDR10 Reconstruction (M1-M6)

> **Blueprint `v1.7` · `Playbook v3.17` · `Schema 2.1` (Updated 2026-12-31):** Upscaling, denoising, Frame Generation, ML `MTLTensor`/MPP contracts, and HDR10 reconstruction rules for `MTLFXTemporalScaler`, `MTLFXTemporalDenoisedScaler`, `MTLFXFrameInterpolator` (and `MTL4FX*` variants), consolidated from `rt-bvh-metalfx-denoised.md` with v3.10-v3.14 primary evidence. Hardware APIs and limits are `apple_docs`/`guest_exact` (macOS 15/26/27 SDK headers, Metal Feature Set Tables Oct 23, 2026, MSL Spec Jun 4, 2026, WWDC25/26 MetalFX and Metal Tensors sessions, Apple Developer Forums 840795, DirectSR, FSR 2/3.1). Console baselines come from `mac_verified` traces (`WinMac #3/#29/#30/#35/#118/#127/#145/#172/#197/#240/#269/#364/#414/#415/#562/#638/42d13ca`, `larp-macos #2`, `vodka-macos #2/#16/#26/#60`, `srt54558 #220`). Adjacent evidence (`mac_verified_adjacent`) names its workload (`UzenUPoZiTiV4ik/fsr4-native-macos` Oct-Dec 2026, `mfxswitch/omniscale #1/v4.8.3/v5.0-beta.2`, `dttdrv/mullion #624/#724`). Unproven mechanisms (exact `~2%` Apple9 epilogue delta) remain explicitly labeled as unproven/quarantined.

*(For Hardware RT BLAS/TLAS mirroring, `intersector` rules, `WinMac #202` stale hit records, and RT ray-budget accounting, see `rt-bvh-metalfx-denoised.md`. For `CAMetalLayer` drawable exhaustion, `displaySyncEnabled`, and audio/TDP runtime behavior, see `darwin-io-tdp-runtime.md`.)*

---

## 1. `MTLFXTemporalDenoisedScaler` & `MTL4FXTemporalDenoisedScaler` (`macOS 26/27`, `Apple 9+` Only)

### Hardware Floor & Runtime Probing (`apple_docs`, Feature Set Tables Oct 23, 2026)
- **Classes (`macOS 26.0+`):** `MTLFXTemporalDenoisedScalerDescriptor` -> `newTemporalDenoisedScalerWithDevice:` (`MTLFXTemporalDenoisedScaler`, Metal 3 CB) or `newTemporalDenoisedScalerWithDevice:compiler:` (`MTL4FXTemporalDenoisedScaler`, Metal 4 CB); both conform to `MTLFXTemporalDenoisedScalerBase : MTLFXFrameInterpolatableScaler`.
- **HARD HARDWARE FLOOR:** Supported **STRICTLY on `Apple 9+` (M3 / M4 / M5 / M6)**; **NOT supported on `M1` (`Apple 7`) or `M2` (`Apple 8`)!** Always probe `+[MTLFXTemporalDenoisedScalerDescriptor supportsDevice:]` and `supportsMetal4FX:`, verify non-`nil` creation, and query `supportedInputContentMinScaleForDevice:` / `MaxScale` (some `Apple 9` configs cap below `3.0x`).
- **Initialization & M5 Note:** Set `requiresSynchronousInitialization = YES` during loading screens to avoid early-frame neural pipeline compile stalls. *(Epistemic note: WWDC26 attributed joint Neural Engine + GPU Neural Accelerators to the redesigned **temporal scaler** on M5 Pro/Max without publishing `DenoisedScaler` ms tables; measure exact `DenoisedScaler` ms and history RAM locally on M3/M4/M5.)*

### Complete Zero-Guessing Input Texture & Matrix Contract (`apple_docs`, WWDC25 211 & WWDC26 359)

| Property (`MTLFXTemporalDenoisedScalerBase`) | Recommended Format | Exact Mathematical & Coordinate Contract |
| :--- | :--- | :--- |
| `colorTexture` | `RGBA16Float` | **Linear HDR jittered noisy radiance** (pre-tonemap; exact `inputWidth x inputHeight`). |
| `outputTexture` | `RGBA16Float` | **MUST be `MTLStorageModePrivate` + `outputTextureUsage` (`ShaderWrite`!)**; missing `ShaderWrite` yields silent black output! |
| `depthTexture` | `Depth32Float` / `R32Float` | Device depth matching projection & `isDepthReversed` (`YES` default: `1.0` near, `0.0` far). |
| `motionTexture` | `RG16Float` | **Dejittered** `prev_px - curr_px` displacement (upper-left origin; scaled by `motionVectorScaleX/Y`). |
| `diffuseAlbedoTexture` | `RGBA16Float` / `RGBA8Unorm` | **Linear diffuse reflectance with metalness REMOVED:** `baseColor * (1.0 - metallic)` (metallic tint corrupts denoised metals!). |
| `specularAlbedoTexture` | `RGBA16Float` / `RGBA8Unorm` | **Noise-free linear specular reflectance WITH Fresnel / `EnvBRDFApprox(F0, roughness, NoV)`**. |
| `normalTexture` | **`RGBA16Float`** / `RGBA16Snorm` | **World-space unit normals in SIGNED `[-1, +1]`!** Passing `[0, 1]` unorm-packed normals breaks edge-stopping (`n_world = normalize(transpose(R_view) * n_view)`). |
| `roughnessTexture` | `R16Float` / `R8Unorm` | Linear scalar roughness `[0, 1]` (verify perceptual `r` vs `alpha = r^2` on mirror sphere test). |
| `specularHitDistanceTexture` *(optional)* | `R16Float` / `R32Float` | Primary specular reflection ray hit distance (`isSpecularHitDistanceTextureEnabled`; prevents glossy parallax ghosting). |
| **`denoiseStrengthMaskTexture`** *(optional)* | `R8Unorm` | **CRITICAL POLARITY (`apple_docs` verbatim!):** **`0.0` = denoise pixel normally**, **`1.0` = IGNORE pixel (NO denoising!)** (e.g., sky/emissive decals). **Do NOT invert!** |
| `transparencyOverlayTexture` *(optional)* | `RGBA16Float` / `RGBA8Unorm` | Linear non-negative RGB + `[0, 1]` alpha layer (sky, particles, fog) upscaled & composited **without denoising**. |
| `reactiveMaskTexture` *(optional)* | `R8Unorm` | `0.0` = normal history; `1.0` = discard history. Usage getter: `reactiveTextureUsage` (macOS 26, deprecated macOS 27) -> **`reactiveMaskTextureUsage`** (macOS 27!). |
| `exposureTexture` / `preExposure` | **`1x1 R16Float`** / `float` | Texel `(0,0).r` multiplies color (ignored if `isAutoExposureEnabled = YES`); `preExposure` divides color (`C_eval = C_input * E / preExposure`). |
| `worldToViewMatrix`, `viewToClipMatrix` | `simd_float4x4` | **Column-major, column-vector (`P * V * p`)** unjittered matrices (`Z in [0, 1]`). **MUST TRANSPOSE DirectXMath row-vector matrices!** |
| **`shouldResetHistory`** | `BOOL` | **CRITICAL NAMING TRAP:** Named **`shouldResetHistory`** (NOT `reset` as on `MTLFXTemporalScalerBase`!). Set `YES` on cuts/teleports/frame 0. |

- **Primary Surface Replacement (WWDC26 359):** On low-roughness mirrors (`roughness < 0.08`), replace `(diffuseAlbedo, normal, roughness)` with the reflected hit's surface properties; on refractive glass, Fresnel-blend reflected and refracted properties.
- **Pipeline Collapse Strategy (`hypothesis`, Test 7.3):** Console titles often run 3 separate spatial-temporal denoisers (RTGI + reflections + shadows) plus TAA/FSR (`6-12 ms`). Trace `0.25x-0.5x` rays with decorrelated Sobol/blue-noise + NEE/MIS, resolve into one linear HDR `colorTexture` (separating `resolve_ms` from `denoise_upscale_ms`), and run `MTL4FXTemporalDenoisedScaler` once!

---

## 2. Bit-Exact DX12/Console -> `MTLFXTemporalScaler` / `MTL4FXTemporalScaler` Contract

Supported across **`Apple 7-11`** (`M1-M6`, Metal 3 macOS 13+, Metal 4 macOS 26+). Six silent bugs destroy visual quality with zero Metal API errors:

### 2.1 Motion-Vector Sign & Y-Flip (`motionVectorScaleX`, `motionVectorScaleY`, `apple_docs`)
With scales `(1, 1)`, MetalFX expects **`(prev_px - curr_px)`** in input-pixel space with **`(0, 0)` upper-left (`+X` right, `+Y` down)**: an object moving down-right by `(+10, +10)` px MUST produce **`(-10, -10)`**. Because NDC has `+Y` UP while framebuffers have `+Y` DOWN, NDC `prev - curr` **requires a NEGATIVE Y scale** (`W = inputContentWidth`, `H = inputContentHeight`):

| Engine / API Motion-Vector Encoding | `motionVectorScaleX` | `motionVectorScaleY` |
| :--- | :---: | :---: |
| **Metal / D3D12 NDC (`ndcPrev - ndcCurr`, `+Y` up)** | **`+0.5f * W`** | **`-0.5f * H`** *(negative Y!)* |
| **Metal / D3D12 NDC (`ndcCurr - ndcPrev`, `+Y` up)** | **`-0.5f * W`** | **`+0.5f * H`** |
| **Top-Left UV (`uvPrev - uvCurr`, `+V` down)** | **`+1.0f * W`** | **`+1.0f * H`** |
| **Top-Left UV (`uvCurr - uvPrev`, UE5/Unity velocity)** | **`-1.0f * W`** | **`-1.0f * H`** |
| **FSR2 / FSR3 / DirectSR Hooked MV** (`prev - curr`) | `+fsrScale.x` | `+fsrScale.y` *(convert if output-res!)* |
| **Input Pixel Space (`pxPrev - pxCurr`, top-left)** | `+1.0f` | `+1.0f` |

- **Dejittering & macOS 27 Flags:** Remove subpixel jitter from MVs (`d_unjittered = d_jittered + j_curr - j_prev`), OR on **macOS 27+** enable `isJitteredMotionVectorsEnabled = YES` (and `isOutputResolutionMotionVectorsEnabled = YES` if MVs are at output resolution); never apply jitter correction twice!

### 2.2 Subpixel Jitter (`jitterOffsetX/Y`) & Mandatory Negative Mip Bias (`apple_docs`)
- Generate Halton `(base 2, base 3)` in `[-0.5, +0.5]` px with phase length `N = ceil(8 * (W_out / W_in)^2)` (never `(0, 0)`).
- Shifting geometry in Metal pixel space by `(+jx, +jy)` (`+jx` right, `+jy` down) adds `clip.x += (+2*jx/W)*clip.w`, `clip.y += (-2*jy/H)*clip.w` (check `DirectSR` camera jitter `J`: if `J` shifts camera opposite to scene, pass `j = -J`!). Set `jitterOffsetX = +jx`, `jitterOffsetY = +jy` (verify via Oracle A in `rt-bvh-metalfx-denoised.md`).
- **Mandatory Negative Texture Mip Bias:** Without `mipBias = log2(W_render / W_display) - 1.0` (or `log2(W_render / W_display)` with sharpening), upscaled textures look soft/blurry.

### 2.3 Depth, Reactivity, Exposure, Reset, Usage Flags & Fallback
- **`isDepthReversed`:** Defaults to `YES` (`1.0` near, `0.0` far); explicitly set `NO` for legacy standard-Z titles.
- **`reactiveMaskTexture` (`macOS 14.4+`, `R8Unorm`):** Populate for water, particles, wind foliage, and decals (`0` = history, `1` = discard history).
- **Exposure & Reset (`larp-macos #2`, `apple_docs`):** Exact temporal formula is **`(colorTexture / preExposure) * exposureTexture[0,0].r`**; `isAutoExposureEnabled = YES` ignores `exposureTexture`. On pre-exposed linear HDR titles, **auto-exposure (`0x4b`) causes `0/NaN` black-frame episodes (`43/57` black frames)**; `larp-macos #2` sets **`isAutoExposureEnabled = false` (`LARP_DLSS_AUTO_EXPOSURE=0`, exposure `1.0`) -> `0/61` black frames on M6 32 GB & clean on M4 Max**. Note: `colorProcessingMode` exists **only on `MTLFXSpatialScaler`**, NOT `TemporalScaler`. Set **`scaler.reset = YES`** on cuts/teleports (`> 45 deg` / `> 10 m`).
- **Background Prewarm, `wine-preloader` Signing, D3DMetal 4.0b4 & `58% -> 62%` Cliff (`WinMac #3/#29/#30/#35`, `vodka-macos #2`):**
  - **Utility-Queue Prewarm (`WinMac #29/#30`, M5 32 GB):** Prewarm `MTLFXTemporalScaler` on a background utility queue (`-80%` submit `460-515 -> 62-116 ms`, `-97%` page-ins `3,223 -> 89`, curing the `879-1014 ms` first upscale stall).
  - **D3DMetal 4.0b4 MetalFX Stall (`vodka-macos #2`, M4 Max, D3DMetal-only):** GPTK 4.0b4 cured 8/8 4.0b3 queue-0 stalls (`78m/210m+` clean) and clears `0xBAD00004` with a zero-byte `nvngx_dlss.dll` next to `nvngx_dlssg.dll`, yet enabling MetalFX on M4 Max re-triggers a silent `N-1` queue-0 fence stall in `~9 s` even with FG off.
  - **`58% -> 62%` GPU Cliff (`WinMac #35`, M5 Pro 24 GB):** Stepping render scale from `58% -> 62%` (`1120x624 -> 1184x672`) triggers a non-linear 5x GPU cliff (`30-40 -> 212 ms`) with flat `11.6-12.4 GiB` RAM in heavy vegetation scenes (keep Balanced `<= 58%` pending fix).
  - **Signing, Fence & `MTL4FX` (`apple_docs`, `WinMac #3`):** `outputTexture` MUST be `MTLStorageModePrivate` + `ShaderWrite`. Set `scaler.fence` on untracked/`makeAliasable` targets. CrossOver can launch via an unsigned named link to `wine-preloader` (`CS_VALID=0`), silently downgrading `MTLFXTemporalScaler` to spatial fallback -> **ad-hoc sign `wine-preloader` (`CS_VALID=1`)** (for focus-time `libMoltenVK.dylib` `CS_VALID` loss, see `darwin-io-tdp-runtime.md`). Bind client textures via per-CB `MTLResidencySet` on Metal 4 (`mach-vm-uma.md`). Beware macOS 26.6 `MTL4FX` silent no-op bugs (`FB146436460`/`FB146436741`) and quarantined `srt#74` (`MTLFXTemporalScaler` `BIF0` fault on aliased targets where bilinear runs `27.79 FPS` clean). Fall back to `MTLFXSpatialScaler` ONLY when depth/motion cannot be extracted.

### 2.4 Defensive `isDepthReversed` Probe & 2-Slot Scaler LRU (`mullion #624`, `WinMac #118/#127`)
Maintain a **2-slot LRU cache** for MetalFX scalers/interpolators across dynamic input texture resizes (`mullion #624`). On macOS 26 and 27.2.1, private `_MFXTemporalScalingEffectBBR` omits `isDepthReversed` despite the public `MTLFXTemporalScaler.h` getter, throwing `NSInvalidArgumentException`; guard defensively and fail-closed to stock MetalFX if smoke checks fail:

```objc
static bool read_depth_reversed_safe(id scaler, bool fallback_flag) {
  if (!scaler) return fallback_flag;
  if ([scaler respondsToSelector:@selector(isDepthReversed)])
    return ((BOOL (*)(id, SEL))objc_msgSend)(scaler, @selector(isDepthReversed));
  if ([scaler respondsToSelector:@selector(depthReversed)])
    return ((BOOL (*)(id, SEL))objc_msgSend)(scaler, @selector(depthReversed));
  return fallback_flag;
}
```

---

## 3. `MTLFXFrameInterpolator` / `MTL4FXFrameInterpolator` (`macOS 26+`) & Explicit Metal 4 Residency

Supported on **`macOS 26.0+`**, **`Apple 5+`** (all `M1-M6`; always probe `supportsDevice:` / `supportsMetal4FX:`). Insert **after tone mapping**, linking the upstream scaler via `descriptor.scaler` (`MTLFXFrameInterpolatableScaler`):
- **Four Fatal Unit & Parameter Traps (`apple_docs`):**
  1. **`fieldOfView` is vertical FOV in DEGREES** (NOT radians! Passing radians breaks frustum disocclusion!).
  2. **`deltaTime` is in SECONDS** (`0.01667f` at 60 FPS, NOT milliseconds!).
  3. **`nearPlane` & `farPlane` must be finite positive floats** (clamp infinite Reversed-Z far plane to e.g. `10000.0f`; never `INFINITY` or `0.0f`).
  4. **`shouldResetHistory = YES`** on first valid frame, camera cuts, projection changes, and menu transitions (and bypass FG completely on static full-screen menus!). On macOS 27+, set `requiresPrevColorTexture` if letting MetalFX track `prevColorTexture`, and pass unjittered `worldToViewMatrix`/`viewToClipMatrix`.
- **Three Valid HUD/UI Separation Modes (NEVER pass HUD-composited `colorTexture` with `uiTexture = nil`!):**
  1. **Mode A (Best for bridges):** Uncomposited offscreen `uiTexture` with `isUITextureComposited = NO` (ObjC getter `uiTextureComposited`, setter `setIsUITextureComposited:`).
  2. **Mode B (Pre-composited fallback):** Pass clean `prevColorTexture`/`colorTexture` + HUD-composited `uiTexture` with `isUITextureComposited = YES` (note inferred alpha decomposition can lose fine edge detail).
  3. **Mode C (Best for native Metal):** Interpolate HUD-free scene (`uiTexture = nil`), then render HUD on **both** interpolated and real frames for native 120 Hz UI crispness.
- **Base-FPS Floor & Opt-In Optical Flow (`srt54558 #220`):** Gate FG strictly to **`>= 35-40 FPS` native base**; never use FG to mask a `6 FPS` RT bottleneck! For natively rendered titles lacking FidelityFX depth/motion, `srt54558 #220` adds opt-in **`MACBOX_METALFX_FG_FLOW=1`** luma-pyramid optical flow (keep opt-in).
- **Hitch-Aware Bailout (`WinMac #145`):** Bail out of MetalFX FG interpolation + `afterMinimumDuration:` holds on severe hitches (`>2x` EMA and `>80 ms`).

### 3.1 Silent Metal 4 Residency Hazard (`Apple Developer Forums 840795`, `apple_docs`/`mac_verified_adjacent`)
- **M5 Max macOS 26.5.1 Finding:** With `MTL4FXFrameInterpolator`, omitting explicit Metal 4 residency attachment does **NOT** trigger an immediate crash or Metal validation error in all cases; instead, it silently updates only **`2.9%` (`960 / 32,768`)** of output bytes instead of **`100.0%`**.
- **Rule:** Always attach every required input, output, history, and motion texture to an explicit `MTLResidencySet` bound to the `MTL4CommandQueue` or `MTL4CommandBuffer`, and **reconsider/re-attach CB residency sets on every fresh Metal 4 command buffer recording**.

### 3.2 Presentation Pacing: `afterMinimumDuration:` Midpoint Cap & `displaySyncEnabled = false` (`WinMac #197`, `#240`)
- **`WinMac #197` (open, Base M5 16 GB macOS 27.2.1):** Hard-capping the `presentDrawable:afterMinimumDuration:` midpoint delay at **`14 ms`** (`fg_ema_dt * 0.35`, cap `0.014`) breaks 16-20 real FPS cadence: at 20 real FPS the ideal midpoint is **`25 ms`**, so capping at `14 ms` yields alternating uneven gaps (`16.7 ms` / `33.3-37.5 ms`). Use closed-loop `presentedTime` pacing derived from actual frame period instead of a hardcoded `14 ms` ceiling.
- **`WinMac #240` (open, corrected vs `apple_docs`):** Apple explicitly documents that **`displaySyncEnabled = false` IS valid WITH `presentDrawable:afterMinimumDuration:`**. The observed `1 s` `nextDrawable` timeout comes from **drawable-pool exhaustion** (`allowsNextDrawableTimeout` default `YES` with a 3-drawable `CAMetalLayer` pool while MetalFX FG holds references), NOT from `afterMinimumDuration:` being forbidden when display sync is disabled. Keep `fg_inflight_drawables <= 1` and verify whether `displaySyncEnabled` is disabled intentionally before diagnosing timeouts.

---

## 4. WWDC26 Metal Tensors, Quantized MPP & Neural Accelerators (`Apple10+`)

### 4.1 Silicon Architecture Separation (`apple_docs`, WWDC26 Metal Tensors & Quantized MPP)
- **GPU Neural Accelerators (`Apple10` / M5+) vs Standalone ANE:** Distinguish **Apple10 GPU Neural Accelerators** (embedded directly inside each GPU shader core, programmed via Metal Performance Primitives `mpp::tensor_ops` / `cooperative_tensor`) from the standalone **Apple Neural Engine (ANE)** (separate SoC block targeted by CoreML/MPSGraph). Do **NOT** assume ANE scheduling rules apply to shader-core NAX instructions, and do **NOT** treat WWDC26 `MTLTensor` descriptions as ANE APIs.
- **macOS 27 `MTLTensor` & Blockwise Quantized Layout (`apple_docs`):**
  - `MTLTensorDataType` supports `int8` (macOS 26.0+), `int4` (macOS 26.4+), and `int2`/`fp4`/`fp8` (`metalFloat8e4m3`, `e5m2`, `e2m1` on macOS 27.0+) with 32-element row / 128 B offset alignment.
  - **Single `MTLTensor` Auxiliary Scales Plane (macOS 27):** Quantized formats (`int2`, `int4`, `int8`, `fp4`, `fp8`) can bundle **FP8 E8M0 `32x1` blockwise auxiliary scales** as an auxiliary plane inside a **single `MTLTensor`** instead of managing separate scale buffers.
- **Stack & Register Residency Primitives (`apple_docs`, WWDC26):**
  - **`tensor_inline`:** Stack-allocated inline tensor handle avoiding unnecessary descriptor indirection for small local tiles.
  - **Register-Resident `cooperative_tensor` Chaining:** Chain consecutive matrix/elementwise ops directly in registers using **`get_left_input`** after verifying layout compatibility via **`is_compatible_as_left_or_right_input`**. Only when `is_compatible_as_left_or_right_input` returns `false` should you spill through threadgroup/shared memory.
  - **Fused Flash Attention:** Pair **`reduce_rows`** + **`map_iterator`** to keep softmax normalization and online rescaling fused inside registers/SIMD scope.
  - **Execution Scope:** Specify **`execution_simdgroup`** scope explicitly when coordinating cooperative tensor ops across the 32-lane Apple GPU simdgroup.

---

## 5. FSR 4.1.2 INT8 Lite, NAX `i8mpp` & Pre-M5 SIMD Benchmarks (`mac_verified_adjacent`)

### 5.1 `UzenUPoZiTiV4ik/fsr4-native-macos` (`docs/HARDWARE.md`, `BENCHMARK.md`, Oct-Dec 2026)
Clean-room FSR 4.1.2 INT8 Lite measurements across Apple Silicon generations (zero AMD weights stored in Git; use external download bridge `WinMac 42d13ca` or universal `x86_64+arm64` `MFXSwitch` `dlopen`):

| Pipeline / Mode | `SIMD` | `SIMD + Winograd` | `i8mpp` (Apple10/11 NAX) |
| :--- | :---: | :---: | :---: |
| **Exact Fast `q411`** | `12.02 ms` | `8.23 ms` | **`4.71 ms`** |
| **Lossy Fast** | `6.82 ms` | `4.88 ms` | **`3.10 ms`** |
| **Fanless M5 (1080p path)** | `12.7 ms` | - | **`1.75 ms`** (`23.9 MiB` scratch) |

- **Register-Resident `cooperative_tensor` Chaining:** Chaining cooperative tensors directly in registers cut **`-20.7%` (exact)** and **`-18.1%` (lossy)** with **bit-identical 64-frame replay**.
- **1440p & Integration (`WinMac #172`):** Reduced-Grid Beta 3 runs at `1.75 ms` (1080p, `23.9 MiB` scratch) and `2.75 ms` (1440p, tier-1080 downshift `-71.4 MiB`) with `RGB10A2Unorm` FastHistory (`-50%` VRAM). Verified throughput-neutral on Mac mini M6 32 GB (`WinMac #172`: `25.0` vs `24.9` rendered FPS, `40.9 ms` GPU, `0` fallbacks).
- **Six AGX Metal 4 Laws (`mac_verified_adjacent`):**
  1. Clamp Inf/NaN in PRE (`-fmetal-math-mode=relaxed`, never `fast`) and `AlignUp(8)` output dims.
  2. Keep `i8mpp` on M6 (avoid FP8 E4M3 for exact ints `>16`).
  3. Restrict `28x28` `post_tile` to Apple10 (regresses `+37%` on Apple8 M2 Max: `1.17 -> 1.60 ms`).
  4. TG union aliasing (`-63.7%`, `25,888 -> 9,408 B`).
  5. `simd_max` atomic collapse (`3.45x`, `-29.4%` at 1440p).
  6. Cached `MTLResidencySet` + single compute encoder fusion.

### 5.2 Real Pre-M5 Apple9 M4 Max (`mfxswitch/omniscale #1`, merged; `v4.8.3`, `v5.0-beta.2`)
- **Mechanism Confirmed (Exact Delta Unproven):** On real `Apple9` M4 Max (`32c`, macOS 26+), `omniscale PR #1` shifted from FP32 `rint((acc + bias) * 2^-shift)` requantization to an **integer epilogue**. The dual-issue mechanism (INT32 epilogues overlapping a saturated FP matrix pipe) is confirmed; note that the exact **`~2%`** speedup delta remains **unproven** under matched isolated controls (keep per-kernel paired ablation `simd_fp32_policy` enabled). Keep direct `3x3` on CT64 (Winograd is `11-15%` slower on M4 Max).
- `v4.8.3` adds ANR FG support for render-target-only MetalFX outputs without `ShaderWrite` access; `v5.0-beta.2` introduces MFXSwitch v2 shared weights and static XCFrameworks.

---

## 6. Production Failure Modes: Residency Leaks, `ANERegion -19` & HDR10 Curves

### 6.1 `WinMac #364` (Open PR): STRICTLY Separate Two Mechanisms
1. **Real Residency Leak Fix (MERGED via `@dartersfloss`: `722b6dd` / `7a35ca2` / `bc4d710`):**
   - Temporary textures were repeatedly added to the `MTLResidencySet` without eviction, inflating memory and collapsing throughput.
   - Author-reported Apple10 M5 Max 36 GB result: **`29.8 GiB -> 11.7 GiB`**, **`0.54 -> 29.67 FPS`**.
2. **`WINMAC_METALFX_TEMPORAL_CLAMP=1` (Strictly Opt-In, Unproven Hypothesis):**
   - Clamps `max(c.rgb, 0.0f)` for `RGBA16Float` inputs before `MTLFXTemporalScaler`.
   - **NOT lossless** on extended-range wide-gamut linear pipelines (`scRGB` / Extended Linear P3), where valid out-of-gamut colors carry negative RGB channels!
   - **Epistemic Correction:** IEEE-754 Round-to-Nearest-Even (RNE) narrowing **cannot** turn a nonnegative finite FP32 value into a negative FP16 value. Therefore, the "negative-FP16 RNE rounding gets amplified by temporal history blending" hypothesis remains **unproven**; keep `WINMAC_METALFX_TEMPORAL_CLAMP=1` strictly opt-in.

### 6.2 `WinMac #269` (Open, Corrected): `ANERegion.mm:633 (Error -19)` Post-Hang Cascade
- **Failure Chain:** `kIOGPUCommandBufferCallbackErrorHang -> kIOGPUCommandBufferCallbackErrorInnocentVictim -> MPSGraph ANERegion.mm:633 (Error -19)`.
- **Corrected Scope:** Reproduces on **BOTH FSR 4.1.1 Full AND FSR 4.1.2 Lite** at **`60%` render scale (`1152x656`, `3` hangs / `45m`)** vs **`0` hangs / `5h` at `58%` (`1120x624`)** on M5 Max 48 GB macOS 27.2.1. The crash is NOT FSR 4.1.1 Full-specific.
- **Required Guard:** Immediately **stop scheduling dependent upscaling / Frame Generation work** after the first fatal queue error (`AccessRevoked` / `ErrorHang`), and **capture the FIRST failed render CB** rather than the downstream innocent-victim `ANERegion` abort.

### 6.3 HDR10 PQ / sRGB Fast-Math `pow()` NaN & NGX `OutputReal` (`vodka-macos #16` & `#26`, D3DMetal-Only)
- **`vodka-macos #16` (merged, D3DMetal-only):** Under fast-math, MSL lowers `pow(x, y)` to `exp2(y * log2(x))`. On HDR10 PQ and sRGB-to-linear UI blending curves, `x == 0.0f` yields `log2(0.0) = -inf` / `NaN`, turning zero-valued SDR UI channels solid black over HDR10 back buffers. **Fix:** Guard every curve base explicitly:
  ```metal
  float safe_pow(float x, float gamma) {
      return (x > 0.0f) ? pow(x, gamma) : 0.0f;
  }
  ```
- **`vodka-macos #26` (open, D3DMetal-only):** Leaving **`DLSSG.OutputReal`** null in the NGX Frame Generation contract triggers **`0xbad00000`** refusal and silent fallback to MVFG. Always supply a valid real-frame output resource handle when emulating or intercepting DLSS-G.

### 6.4 v3.11 Inline Metal 4 Upscaling, UI-Split Guards, 22-bit Projection & Refresh Pacing
- **Inline Metal 4 FSR 4 (`WinMac 8fb893c/57c3680`, `#452`):** `winmac_fsr4_encode_mtl4` encodes inline with `f.fence=nil` + `MTL4VisibilityOptionDevice` barrier (`40,499` frames M5 Pro, `0` stalls). Apple `MTLEvent` doc confirms timed-out `MTL4CommandQueue` wait silently unblocks subsequent work while Metal 3 errors timeout. `use_reactive`/refused/`INLINE=0` fall back to M3; `#452` closed on `2d54c51` M3 fallback so M6 16 GB inline retest pending.
- **UI-Split Guards & 22-bit Projection (`WinMac #450`, `projected.h @ 77ead6e`):** `#450` (merged v0.1.14): `max(|ui-curr|)>0.002f`, `3x3` on linear/scaled, retain src in `disp_i_retain` (`M4 Max 6,305 f / 73,203 CBs`, `0` errors). `projected.h`: 10-bit rank + 22-bit pixel index in 32-bit `atomic_uint` (`<=4.19M px`, half VRAM vs `atomic_ulong`; synthetic M4 Max `0.23-0.95 ms` vs `1.78-3.86 ms` MetalFX; `1110x624`/`1284x722` still open in `#442`).
- **Placement-Heap Overlap (`WinMac #441 @ 3304f78`, open PR):** Detect `[heapOffset, heapOffset+allocatedSize)` overlap on `parentTexture` in `MTLHeapTypePlacement`; exempt single-sample 2D `>=640x360` `RG16Float`/`Depth32Float*` from `UNORDERED` aliasing pool (`~12.5-28.1 MiB`; `0` artifacts w/ `ALIAS_SHARE=1` M5 Ultra 4K `9,274 f` & M5 Max 1440p `7,552 f`).
- **Refresh-Aware FG Pacing & Timeout Ban (`ZverDVD 8f30f99 v2`, `WinMac #445`):** Quantize asymmetric FG to whole display refreshes and drop late intermediates (`80% -> 2-4%` late originals, midpoint error `15.4-16.0 -> 5.8-6.5 ms`, `3-7%` dropped); ban fractional `afterMinimumDuration:`. Never set `allowsNextDrawableTimeout=NO` (turns `1 s` stall into deadlock, `#445`).

### 6.5 v3.12 Negative-f16 Temporal Clamp & Scaler Texture Residency Lifetime
- **Negative-f16 Temporal Clamp Promoted (`WinMac #364 72c1ccb/0cf0799`, merged, closes `#356`, Apple10/11):** Native f16 RNE rounding yields tiny negative scene-color values in dark scenes that temporal upscaler history amplifies into green/magenta edge fringes. Clamping negative color (`WINMAC_METALFX_TEMPORAL_CLAMP=1`) prior to `MTLFXTemporalScaler` and inline Metal 4 FSR 4 eliminates the artifact (`pat-metalfx-temporal-clamp-f16`).
- **Scaler/Private Texture Replacement UAF & Metal 4 TLAB Overflow (`WinMac #414 6a4422e & #415 3772e67`, merged v0.1.15):** Replacing scaler or private textures while in-flight CBs still reference them causes GPU residency UAFs; drain replaced allocations post-completion via `defer_unresident()`. On Metal 4, guard `mtl4_pres_push()`/`mtl4_tlab_push()` overflow by allocating a temporary resident fallback buffer rather than silently returning offset `0` (`trap-mtl4-residency-uaf-and-tlab-overflow`).

### 6.6 v3.13 Apple9 Native FSR 4 v4.7 Verification & Cull-Sync Cost
- **Apple9 Native FSR 4 v4.7 `v5_int8-simd` (`WinMac #638` & `#562`, h3ckery 240 s interleaved A/B/A/B, M3 Max 128 GB macOS 27.3):** Verified FSR 4 v4.7 `v5_int8-simd` executing natively on Apple9 (`7/7` modes pass, `0` fallbacks) at **`26.6` vs `28.9` median native FPS** (`~2 ms/f` overhead vs MetalFX Temporal, `1120x624 -> 1920x1080`, `RAYS=0`, FG off). Companion `#562` measured `WINMAC_WAIT_FOR_CULL=1` eliminating distant blinking at a **`~9 FPS` cost** in cull-heavy scenes.

### 6.7 v3.14 MetalFX Synchronous Initialization (`Mullion #724`) & 3x Neural FG HUD Preservation (`vodka-macos #60`)
- **`MTLFXTemporalScalerDescriptor.requiresSynchronousInitialization = YES` (`dttdrv/mullion #724`, merged 2026-12-26 `f47fdea` + Apple MetalFX Docs):**
  - **Exact Symbol Note:** The public classes are `MTLFXTemporalScaler` / `MTL4FXTemporalScaler` (configured via `MTLFXTemporalScalerDescriptor`, NOT `MFXTemporalScaler`). On macOS 26.5+, default asynchronous initialization executes a slower interim upscaling pipeline and swaps silently to the optimized compiled pipeline mid-sequence, injecting determinism and frame-time discontinuities.
  - **Clean Pattern (`#724`):** Request `descriptor.requiresSynchronousInitialization = YES` on an **off-queue background worker thread**, serving a temporary `MTLFXSpatialScaler` fallback until initialization finishes so the temporal pipeline never swaps mid-sequence (`8.6 s` vs `39.6 s` determinism suite).
  - **Signing Reminder (`WinMac #3`, `MetalWatch #26`):** Ensure the host Wine loader (`wine-preloader` + bundled `libMoltenVK.dylib`) is ad-hoc code-signed (`CS_VALID=1`, `darwin-scheduler-present.md` Section 6) so ANE/CodeSign validation does not silently degrade temporal MetalFX to spatial fallback!
- **3x Neural Frame Generation HUD Preservation (`vodka-macos PR #60` + `framebufferOnly` Trade-Off):**
  - **PR #60 Pattern (`66.5 min` / `90,140` frames on M5 Pro):** Preserves clean HUD elements across `3x` neural Frame Generation on Metal 4/3 by clearing `CAMetalLayer.framebufferOnly = NO`, snapshotting the `t=1/3` HUD drawable, compositing it onto the `t=2/3` frame, and releasing immediately via `MTLSharedEventListener`. Pairs cleanly with **`LARP_MACOS_COMPOSITE=compact`** (`0.435 -> 0.195 ms` on M5 Pro).
  - **Compressed Alternative (`metal4-sync-compute-tbdr.md` Section 5):** Because clearing `framebufferOnly` disables hardware lossless drawable compression and Direct-to-Display scanout eligibility (`2.2 - 31.85 GB/s` uncompressed 3-4 pass traffic across 1080p-4K), engines that own offscreen scene/HUD buffers should composite into a private compressed intermediate and present via a single fullscreen-triangle **render pass** (`loadAction = DontCare`, `storeAction = Store`) to keep `CAMetalLayer.framebufferOnly = YES`.

### 6.8 v3.15 HDR10 PQ `2.03x` Overbright Calibration (`FDS #39`, `HybridMac fbd1b379`) & Temporal `InReset` Short-Circuit Trap (`Mullion #664`)
- **HDR10 PQ `2.03x` Overbright Reference-White Mismatch (`Codeberg FDS #39` + `HybridMac fbd1b379`, `mac_verified`):**
  - **Root Cause:** macOS `CAMetalLayer` with `kCGColorSpaceITUR_2100_PQ` treats **SDR reference white as `100 nits`**, whereas console/Windows HDR10 pipelines author SDR white at **`203 nits` (ITU-R BT.2408)** - causing raw PQ passthrough to blow out highlights and UI by **`2.03x`**.
  - **Clean Fix (`FDS #39`):** Either scale linear nits by **`100.0 / 203.0`** before PQ encoding, **or prefer `MTLPixelFormatRGBA16Float` with `kCGColorSpaceExtendedLinearITUR_2020`** dividing linear nits by **`203.0`** (`1.0 == SDR white`) while reporting matching display EDR headroom (`maximumExtendedDynamicRangeColorComponentValue * 203.0` nits) to the title.
  - **Multi-Monitor Guard (`HybridMac fbd1b379`):** Always query EDR/HDR capability and headroom from the **window's actual target `NSScreen`** (`window.screen`), NOT `[NSScreen mainScreen]`, so moving between an XDR built-in panel and an SDR external monitor never misconfigures swapchain metadata.
- **Temporal Upscaler `std::exchange(cache->fresh, false)` LHS Short-Circuit Bug (`Mullion #664`, `mac_verified_adjacent`):**
  - **Bug:** Writing `bool reset = desc.reset || std::exchange(cache->fresh, false);` causes C++ short-circuit evaluation to **skip clearing `cache->fresh`** whenever frame 1 passes `InReset = true` (`desc.reset == true`), leaving `cache->fresh == true` and **falsely resetting temporal history again on frame 2**!
  - **Fix:** Always place `std::exchange(cache->fresh, false)` on the **left-hand side** of `||` (or evaluate both unconditionally in separate statements before combining): `bool was_fresh = std::exchange(cache->fresh, false); bool reset = was_fresh || desc.reset;`.

---

## 7. v3.16 Separate ANE Offload (FG-Only Tax Relief) vs GPU `MTL4MachineLearningCommandEncoder` / M5 NAX

> **Native FPS (`FG=0`) Separation Law:** Both ANE Redstone offload (`HybridMac #73`) and Retina FG pass savings (`FDS v1.4.2`) relieve **Frame-Generation GPU tax ONLY (`0.0 ms` savings when `FG=0`)**. Never report FG GPU-tax reductions as native `FG=0` FPS gains.

- **Core ML `.cpuAndNeuralEngine` + Zero-Copy `IOSurface` ANE Offload (`HybridMac #73` + `06d74fc`/`c2d9c18`, `mac_verified`, FG-ONLY):** Moving Redstone optical-flow/frame-interpolation inference off the Metal GPU onto Apple's separate Neural Engine via Core ML (`.cpuAndNeuralEngine`) sharing zero-copy `IOSurface`-backed `CVPixelBuffer`s slashed per-generated-frame GPU cost:
  - **M4 Pro 1440p (FG active):** **`7.1 -> 1.8 ms` GPU** per generated frame (**`-74.6%`**).
  - **M5 Pro (FG active):** **`2.6 -> 1.4 ms`** at `1080p` and **`3.9 -> 1.9 ms`** at `1440p`.
  - **Costs & Pacing Guards (`06d74fc`/`c2d9c18`):** Adds **`+410 MB` RAM** and **`13 - 19 ms`** ANE readiness latency; requires a **5-frame pacing window**, a **pacing floor anchored at GPU-busy time**, and an **8-frame post-load grace window** to avoid premature fallback or frame-pacing oscillation. **`0 ms` at `FG=0`.**
- **Retina Frame-Generation Overhead Reduction (`FDS v1.4.2`, release-reported, FG-ONLY):** Reports **`-31%`** Retina FG GPU cost (**`0.84 -> 0.58 ms`**); strictly FG-only (`0 ms` at `FG=0`).
- **Critical Architectural Distinction & Frontier Hypothesis (`B-316-01`, `TIER-B`, `apple_docs` + `hypothesis`): Separate ANE vs Metal GPU Timeline (`MTL4ML` / M5 NAX):**
  - **Separate ANE (Core ML `.cpuAndNeuralEngine` + `IOSurface`):** Runs on physically separate Neural Engine silicon asynchronously alongside the AGX GPU (`M1-M6`), leaving AGX ALUs and memory-scheduler slots free for native raster/RT passes (subject to shared UMA bandwidth and `IOSurface` handoff latency).
  - **Metal GPU Timeline (`MTL4MachineLearningCommandEncoder` + `MTLTensor` & M5 NAX):** **`MTL4MachineLearningCommandEncoder`** schedules work **directly on the Metal GPU timeline**, and **M5 `Apple10` NAX (`tensor_ops` / `i8mpp`) lives inside the GPU shader cores**, NOT on the separate ANE! Running ML via `MTL4ML` / NAX competes for GPU shader/ALU occupancy and memory bandwidth (excellent when trading lower FP32 cycles for NAX throughput inside a GPU pass, but NOT asynchronous off-GPU offload).
  - **Native `FG=0` Hypothesis (`B-316-01`):** Exploit the separate ANE (`Core ML .cpuAndNeuralEngine` + zero-copy `IOSurface` double-buffering) on **M3/M4** (which lack M5 NAX) for **asynchronous native `FG=0` RT GI / shadow denoising** overlapped with the next frame's early G-buffer/shadow passes. Validate via 60-minute `FG=0` ABBA measuring native FPS, `IOSurface` latency, `phys_footprint` (`+RAM` budget on 16-24 GB), and temporal PSNR (`>= 48 dB`).

## 8. v3.17 Out-of-Process `arm64` Core ML ANE XPC Worker, Zero-Copy FP16 Contract & ANE Dead Ends

- **Out-of-Process `arm64` Core ML ANE XPC Worker (`Hayt #134`, merged `v0.3.0`, Apple Core ML / IOSurface / XPC docs, `mac_verified`):**
  - Isolating Core ML ANE inference inside a dedicated thin **`arm64` XPC helper process** (`hayt-redstone-ane`) solves two Apple Silicon runtime walls: (1) terminating the worker when Frame Generation is disabled guarantees **100% deterministic reclamation of all Core ML / ANE weights and workspace RAM** (eliminating in-process weight retention on 16-24 GB Macs), and (2) lets **Rosetta `x86_64` host processes** invoke native `arm64` ANE cleanly across XPC.
- **Zero-Copy FP16 Tensor & Cross-Process Sync Contract (`apple_docs` + `Hayt #134`):**
  - **2D `CVPixelBuffer` Tensor Layout:** Wrap `IOSurface`-backed `CVPixelBuffer`s directly via **`MLMultiArray(pixelBuffer:shape:)`** with **`kCVPixelFormatType_OneComponent16Half`**, setting **`width = d_n`** and **`height = prod(d_0..d_{n-1})`** to guarantee zero-copy FP16 sharing between Metal textures and Core ML inputs/outputs.
  - **Zero-Copy XPC & Output Binding:** Pass surface handles over XPC via **`IOSurfaceCreateXPCObject()`** and pre-bind destination surfaces with **`MLPredictionOptions.outputBackings`** so inference never allocates fresh buffers per frame.
  - **Cross-Process GPU/ANE Turn Queue:** Synchronize Metal queues and the XPC worker via **`MTLSharedEvent.makeSharedEventHandle()`** under a strict **1-deep turn queue (`MAX_INFLIGHT = 2`)** to bound latency and resident memory.
- **Verified ANE Traps & Dead Ends (`apple_docs` + `mac_verified`):**
  - **`.cpuAndNeuralEngine` Is NOT ANE-Only:** Core ML silently routes unsupported ops or subgraphs to CPU; always verify exact op placement using **`MLComputePlan`** before assuming off-CPU/off-GPU execution.
  - **`BNNS Graph` Is CPU/AMX, NEVER ANE:** Accelerate's `BNNS Graph` executes on CPU/AMX cores (competing directly with host translation/recording threads) and never offloads to the Neural Engine.
  - **Zero Dynamic Heap Churn in Real-Time Loops:** Forbid `malloc`/`free` and per-frame `MLMultiArray` allocations inside real-time inference loops (`outputBackings` + pre-allocated surface pools).
  - **No Blanket `W8A8` vs `W8A16` Apple9-11 ANE Contract:** Quantized ANE speed and accuracy vary across model topology, chip generation, and macOS Core ML compiler builds; validate `W8A8` vs `W8A16` per model/chip/OS rather than hardcoding universal assumptions.
