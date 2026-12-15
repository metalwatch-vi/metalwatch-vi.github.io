# MetalWatch-VI Playbook Delta (v3.9)

- **Updated:** `2026-12-15T11:00:00Z` | **Router:** https://metalwatch-vi.github.io/playbook/index.md | **Core Hub:** https://metalwatch-vi.github.io/playbook.md

## What Changed in v3.9

1. v3.9 Core + 5 Verified Patterns, 3 Traps, 1 Dead End & 4 Calibrations: FSR 4.1.2 INT8 Lite + MFXSwitch on Apple10/11 NAX (1.75 ms 1080p, 2.75 ms 1440p; Mac mini M6 25.0 vs 24.9 FPS neutral), compute-only MSC nobounds (-1.52..1.71 ms GPU M4 Pro) + native FP32->FP16 RNE (+15.3% FPS M5 Pro), Metal 4 shared-vertex archive prebuild + registryID reboot cache fix, 3x3 conservative raster + bit-extracted RGB9E5 (-33.4% finish pass) + zero-clear scratch skip (32x), and 8-lane ContentHash + adaptive WASAPI + exact refresh VRR pacing.
2. Apple10/Apple11 Feature Set Tables (Oct 23, 2026) & Compiler Laws: Apple10 (M5)+ adds native Sampler LOD bias, min/max reduction, Depth bounds testing, pre-raster per-vertex values, ICB raster/depth-stencil state, cube-map/array atomics, and GPU Neural Accelerators (MTLTensorDataType int8 macOS 26.0+, int4 26.4+, metalFloat8e4m3/e5m2/e2m1 macOS 27.0+ with 32-element row / 128 B offset alignment); Apple11 (M6)+ adds vertex attribute interpolation preserving INF/NAN alongside Compute Forward Progress and FP32 denormals; MSC 4.0 enables NaN/Inf optimization by default.
3. ARM64EC CrossArch A/B & Multi-Queue/Shader Calibrations: WinMac #136 M4 Max 64 GB Rosetta vs native ARM64 Wine 12 + CrossArch (+10.2% median FPS 25.90->28.55, -33.6% submit CPU, -65.9% CPU-to-GPU gap); srt54558 #318/#322/#330 HW RT (28.71->29.82 FPS M4 Max, per-job 256 B BLAS scratch, M5 Pro ~15 ms uncounted builder overhead diagnostic); srt54558 #329 sync-point law (~21 us/sync on M3 Max) & goodshepard/WinMac #158 Apple7/8 indirect barrier ladder; srt54558 #312 M4 Pro 48 GB 32 MiB chunking confirmation; 0xjohnnydev #133 M5 Max P13 35 W exit wedge confirmation.
4. New Traps & Dead Ends: _MFXTemporalScalingEffectBBR isDepthReversed selector crash (WinMac #118/#127); async-compute ring/fence races (#321), wait_serial completion lag & watch-split unwrap (#338), and shared descriptor-heap typed-ID zeroing (BareMetalVI #1097/#1098); MTLDevice.registryID reboot reset & FB25478288 Metal 4 .unspecialized crash; WINMAC_METAL_RESERVE_WORKER=1 starvation (4->187 misses) & single-CB first-use timing bias (#56/#78).

## Deep Blueprints Status

|Slug|Title|Updated (UTC)|Raw .md|
|:--|:--|:--|:--|
|`mach-vm-uma`|Zero-Copy Guest Physical Memory, Residency & UMA Budgets (v1.8)|`2026-12-15T11:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/mach-vm-uma.md|
|`shaders-air-agx`|Wave64->Wave32, MSC/AIR Codegen, RT/BVH & AGX Errata (v1.8)|`2026-12-15T11:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/shaders-air-agx.md|
|`rt-bvh-metalfx-denoised`|Persistent Console BVH Mirroring, HW RT & MetalFX Reconstruction (v1.7)|`2026-12-15T11:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/rt-bvh-metalfx-denoised.md|
|`cpu-wall-hle-offloads`|Breaking the CPU Wall: Lock-Free Recording, GPU Descriptors & HLE (v1.7)|`2026-12-15T11:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/cpu-wall-hle-offloads.md|
|`tbdr-pass-fusion`|TBDR Pass Fusion, Indirect Splits, Tile Limits & Compression (v1.8)|`2026-12-15T11:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/tbdr-pass-fusion.md|
|`darwin-io-tdp-runtime`|Darwin DirectStorage, Presentation, Fault Recovery & Shared-TDP (v1.8)|`2026-12-15T11:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/darwin-io-tdp-runtime.md|
|`aot-hw-tso-post-rosetta`|Post-Rosetta (macOS 28) Static AOT, HW TSO, Patching & ABI (v1.6)|`2026-12-15T11:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/aot-hw-tso-post-rosetta.md|
