# MetalWatch-VI Playbook Delta (v3.11)

- **Updated:** `2026-12-21T00:45:00Z` | **Router:** https://metalwatch-vi.github.io/playbook/index.md | **Core Hub:** https://metalwatch-vi.github.io/playbook.md

## What Changed in v3.11

1. v3.11: +2 compact pattern packs, +1 hyp, +1 trap, +1 erratum, +1 dead end (details in 6 updated guides) + #381 merged, XNU 64-448 GiB, #1085 =heap retracted, Apple10 lodBias gate.
2. v3.10 (8th Blueprint: upscaling-nax-metalfx): Added 5 patterns, 3 traps, and 1 dead end. Consolidates MetalFX 4 / FSR 4 INT8 NAX / WWDC26 FP8 E8M0 MTLTensor / HDR10 pacing into upscaling-nax-metalfx.md; MoltenVK #2893 (+33% M5 Pro) & #2841 hoist; MoltenVK #2890 Wire/Unwire fix (3.4x), nxnative lazy 4 MiB sparse, WinMac #229/#364 leak; WinMac #381 (+20.2% M5 Pro) & #202 overlapping ray-activation buffer; dappermint WINEMSYNC=1 (4.36-4.80x) & DualSense USB ch3-4; vodka-macos b6791c3 CrossArch TEB & WinMac #200 SDK<13 x18 abort.
3. v3.9 Core + 5 Verified Patterns, 3 Traps, 1 Dead End & 4 Calibrations: FSR 4.1.2 INT8 Lite + MFXSwitch on Apple10/11 NAX (1.75 ms 1080p, 2.75 ms 1440p; Mac mini M6 25.0 vs 24.9 FPS neutral), compute-only MSC nobounds (-1.52..1.71 ms GPU M4 Pro) + native FP32->FP16 RNE (+15.3% FPS M5 Pro), Metal 4 shared-vertex archive prebuild + registryID reboot cache fix, 3x3 conservative raster + bit-extracted RGB9E5 (-33.4% finish pass) + zero-clear scratch skip (32x), and 8-lane ContentHash + adaptive WASAPI + exact refresh VRR pacing.
4. Apple10/Apple11 Feature Set Tables (Oct 23, 2026) & Compiler Laws: Apple10 (M5)+ adds native Sampler LOD bias, min/max reduction, Depth bounds testing, pre-raster per-vertex values, ICB raster/depth-stencil state, cube-map/array atomics, and GPU Neural Accelerators (MTLTensorDataType int8 macOS 26.0+, int4 26.4+, metalFloat8e4m3/e5m2/e2m1 macOS 27.0+ with 32-element row / 128 B offset alignment); Apple11 (M6)+ adds vertex attribute interpolation preserving INF/NAN alongside Compute Forward Progress and FP32 denormals; MSC 4.0 enables NaN/Inf optimization by default.

## Deep Blueprints Status

|Slug|Title|Updated (UTC)|Raw .md|
|:--|:--|:--|:--|
|`mach-vm-uma`|Zero-Copy Guest Physical Memory, Residency & UMA Budgets (v1.10)|`2026-12-21T00:45:00Z`|https://metalwatch-vi.github.io/playbook/guides/mach-vm-uma.md|
|`shaders-air-agx`|Wave64->Wave32, MSC/AIR Codegen, RT/BVH & AGX Errata (v1.10)|`2026-12-21T00:45:00Z`|https://metalwatch-vi.github.io/playbook/guides/shaders-air-agx.md|
|`rt-bvh-metalfx-denoised`|Persistent Console BVH Mirroring, HW RT & MetalFX Reconstruction (v1.8)|`2026-12-19T12:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/rt-bvh-metalfx-denoised.md|
|`upscaling-nax-metalfx`|MetalFX 4, FSR 4 INT8 NAX, MTLTensor & HDR10 Reconstruction (v1.1)|`2026-12-21T00:45:00Z`|https://metalwatch-vi.github.io/playbook/guides/upscaling-nax-metalfx.md|
|`cpu-wall-hle-offloads`|Breaking the CPU Wall: Lock-Free Recording, GPU Descriptors & HLE (v1.8)|`2026-12-19T12:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/cpu-wall-hle-offloads.md|
|`tbdr-pass-fusion`|TBDR Pass Fusion, Indirect Splits, Tile Limits & Compression (v1.10)|`2026-12-21T00:45:00Z`|https://metalwatch-vi.github.io/playbook/guides/tbdr-pass-fusion.md|
|`darwin-io-tdp-runtime`|Darwin DirectStorage, Presentation, Fault Recovery & Shared-TDP (v1.10)|`2026-12-21T00:45:00Z`|https://metalwatch-vi.github.io/playbook/guides/darwin-io-tdp-runtime.md|
|`aot-hw-tso-post-rosetta`|Post-Rosetta (macOS 28) Static AOT, HW TSO, Patching & ABI (v1.8)|`2026-12-21T00:45:00Z`|https://metalwatch-vi.github.io/playbook/guides/aot-hw-tso-post-rosetta.md|
