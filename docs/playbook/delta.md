# MetalWatch-VI Playbook Delta (v3.13)

- **Updated:** `2026-12-25T09:00:00Z` | **Router:** https://metalwatch-vi.github.io/playbook/index.md | **Core Hub:** https://metalwatch-vi.github.io/playbook.md

## What Changed in v3.13

1. v3.13 (9th Blueprint air-mtlb-archives + 13 verified leads calibrated against Apple/XNU/nxnative audits): Losslessly split shaders-air-agx.md Sections 7-8 into air-mtlb-archives.md; added Frontpage Adamantium Spotlight (Game Mode .app +15% Air vs Set DPS to 2 338 MHz clamp, CAMetalLayer.nextDrawable AsyncPresentRing + Metal 4 status=5 trap, Apple9/10 Metal 4 ResourceAlias 24/24 law + AGX 577-659 + same-queue tile maps -45%); +7 patterns, +5 traps, +2 compiler errata, and +2 dead ends covering #546 residency detach (-26.8% GPU), BareMetalVI #650/#1082, Mullion #623/#634/#703/#704/#705/#706, WinMac #617/#618/#652/#663/#664/#667, srt54558 #391/#392 (R8_UINT OOB & LOD_BIAS_SEC), Rosetta 32B AVX splitting, MetalSharp-Wine #293, D3DMetal view-heap race, nxnative 8ecae8c4 whole mesh pipelines, FDS #12 speed-neutral fptrunc, and #600 Air lock-sharding regression.
2. v3.12 (13 GOLD leads drained across all 8 blueprints): +6 patterns (WINMAC_METALFX_TEMPORAL_CLAMP=1 negative f16 clamp, Apple9 SERIAL_COMPUTE=0 / NATIVE_F16=1 / RT_FAST_TRACE+VIEW_USAGE, WINMAC_METAL_RT_TOP_REFIT=12 TLAS refit, base M4 16 GB Native ARM64 CrossArch +18-20%, Apple7 ablation + ZverDVD v0.4.0 PAGER_ARENA/record_high, WineMetal native address waits), +3 traps (defer_unresident & mtl4_pres_push/tlab_push overflow, 16 GB GOVERNOR=1 2.8s eviction storm, Wine pthread_set_qos_class_self_np EPERM -> +31 Mach priority inversion), +2 bottlenecks (srt54558 #389 ~34 ms GPU / 950/1300 zero-size indirects, Mullion #666 8.3-9.1 ms nextDrawable sync stall), and +3 dead ends (BAREMETAL_GUEST_MIXED=0, BARRIER_REACH=1 +6-12 ms thermal CPU, LIVE_COMPILE_SLOTS=2+QOS=1 PSO starvation).
3. v3.11: +2 compact pattern packs, +1 hyp, +1 trap, +1 erratum, +1 dead end (details in 6 updated guides) + #381 merged, XNU 64-448 GiB, #1085 =heap retracted, Apple10 lodBias gate.
4. v3.10 (8th Blueprint: upscaling-nax-metalfx): Added 5 patterns, 3 traps, and 1 dead end. Consolidates MetalFX 4 / FSR 4 INT8 NAX / WWDC26 FP8 E8M0 MTLTensor / HDR10 pacing into upscaling-nax-metalfx.md; MoltenVK #2893 (+33% M5 Pro) & #2841 hoist; MoltenVK #2890 Wire/Unwire fix (3.4x), nxnative lazy 4 MiB sparse, WinMac #229/#364 leak; WinMac #381 (+20.2% M5 Pro) & #202 overlapping ray-activation buffer; dappermint WINEMSYNC=1 (4.36-4.80x) & DualSense USB ch3-4; vodka-macos b6791c3 CrossArch TEB & WinMac #200 SDK<13 x18 abort.
5. v3.9 Core + 5 Verified Patterns, 3 Traps, 1 Dead End & 4 Calibrations: FSR 4.1.2 INT8 Lite + MFXSwitch on Apple10/11 NAX (1.75 ms 1080p, 2.75 ms 1440p; Mac mini M6 25.0 vs 24.9 FPS neutral), compute-only MSC nobounds (-1.52..1.71 ms GPU M4 Pro) + native FP32->FP16 RNE (+15.3% FPS M5 Pro), Metal 4 shared-vertex archive prebuild + registryID reboot cache fix, 3x3 conservative raster + bit-extracted RGB9E5 (-33.4% finish pass) + zero-clear scratch skip (32x), and 8-lane ContentHash + adaptive WASAPI + exact refresh VRR pacing.

## Deep Blueprints Status

|Slug|Title|Updated (UTC)|Raw .md|
|:--|:--|:--|:--|
|`mach-vm-uma`|Zero-Copy Guest Physical Memory, Residency & UMA Budgets (v1.12)|`2026-12-25T09:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/mach-vm-uma.md|
|`shaders-air-agx`|Wave64->Wave32, MSC/AIR Codegen, RT/BVH & AGX Errata (v1.12)|`2026-12-25T09:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/shaders-air-agx.md|
|`rt-bvh-metalfx-denoised`|Persistent Console BVH Mirroring, HW RT & MetalFX Reconstruction (v1.10)|`2026-12-25T09:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/rt-bvh-metalfx-denoised.md|
|`upscaling-nax-metalfx`|MetalFX 4, FSR 4 INT8 NAX, MTLTensor & HDR10 Reconstruction (v1.3)|`2026-12-25T09:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/upscaling-nax-metalfx.md|
|`cpu-wall-hle-offloads`|Breaking the CPU Wall: Lock-Free Recording, GPU Descriptors & HLE (v1.10)|`2026-12-25T09:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/cpu-wall-hle-offloads.md|
|`tbdr-pass-fusion`|TBDR Pass Fusion, Indirect Splits, Tile Limits & Compression (v1.12)|`2026-12-25T09:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/tbdr-pass-fusion.md|
|`darwin-io-tdp-runtime`|Darwin DirectStorage, Presentation, Fault Recovery & Shared-TDP (v1.12)|`2026-12-25T09:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/darwin-io-tdp-runtime.md|
|`aot-hw-tso-post-rosetta`|Post-Rosetta (macOS 28) Static AOT, HW TSO, Patching & ABI (v1.10)|`2026-12-25T09:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/aot-hw-tso-post-rosetta.md|
|`air-mtlb-archives`|Direct In-Process AIR, MTLB Containers, Pipeline Archives & Validation (v1.0)|`2026-12-25T09:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/air-mtlb-archives.md|
