# MetalWatch-VI Playbook Delta (v3.8)

- **Updated:** `2026-12-14T02:15:00Z` | **Router:** https://metalwatch-vi.github.io/playbook/index.md | **Core Hub:** https://metalwatch-vi.github.io/playbook.md

## What Changed in v3.8

1. v3.8 Core (~116 KB) + 4 Verified Entries & 4 Calibrations (srt54558 #291/#295/#307/#308/#311/#312/#313/#315/#317/#318/#319, MetalWatch #25/#26/#27, WinMac 1f59afa/#29/#30/#33/#35/#37/#38, AmericasLauncher v3.0.2, vodka-macos #2/#5/#6/42ac17f, mullion #544/#613): background MTLFXTemporalScaler prewarm (-80% submit, -97% page-ins), 16 GB M1 Pro RT-ON budget (MACBOX_STREAM_BUDGET_MB=2200 + LAZY_CPU_WRAPS=0 -> ~10.5 GB GPU), DeviceAtomics64 resident-threadgroup sizing (20.1->6.3 ms), and 6 upgraded Deep Blueprints.
2. Critical Hardware & Driver Laws: AGX GPU caches are NOT coherent across distinct MTLBuffer GPU VAs aliasing the same physical pages (60-64/64 stale reads across barriers/fences/CB splits; #312 removed 33-60->20-25 ms BVH slow states); Apple Oct 23, 2026 Metal Feature Set Tables Footnote 3 + Metal 4 barrierAfterQueueStages: confirm intra-pass fragment-UAV barriers are unsupported on Apple3-Apple11 (#307 pass-split passes 18/18 across Rosetta/FEX/CrossArch/ARM64EC Metal 3 & 4).
3. Calibrations & Traps: THREAD_PRIORITY_IDLE clamp MUST be startup-only (#315/#317: permanent clamp collapses GPU-bound sessions to 3-7 FPS after ~11 min); vodka-macos c1bdbde packed lighting views crashed open world on M4 Pro 24 GB (MetalWatch #25; 42ac17f now probes Metal 4); focus-time CS_VALID loss on bad libMoltenVK.dylib disables MetalFX (#26); bug_type 284 FG-on code 2 vs FG-off code 3->4 differential (#27); P10 1578 MHz exit wedge (#291/#311) & 86-min MTL4Compiler XPC storm (#308/#313).
4. Compiler Errata & D3DMetal 4.0b4: Direct MSL compute requires MTLMathModeSafe + MTLMathFloatingPointFunctionsPrecise (#319); Apple11 (M6) starts native RGB pixel formats & D3DMetal 4.0b4 R32G32B32 typed SRVs return (x,0,0) -> LARP_RGB32_RAW=1 stride-12 rawBufferLoad (#5/#6); uint64_t bytesPerRow fix for >=4 GiB 16-byte texel buffers (mullion #613); 4.0b4 zero-byte nvngx_dlss.dll marker + M4 Max MetalFX 9 s queue-0 fence stall (#2) & WinMac #35 58%->62% 5x GPU cliff.

## Deep Blueprints Status

|Slug|Title|Updated (UTC)|Raw .md|
|:--|:--|:--|:--|
|`mach-vm-uma`|Zero-Copy Guest Physical Memory, Residency & UMA Budgets (v1.7)|`2026-12-14T02:15:00Z`|https://metalwatch-vi.github.io/playbook/guides/mach-vm-uma.md|
|`shaders-air-agx`|Wave64->Wave32, MSC/AIR Codegen, RT/BVH & AGX Errata (v1.7)|`2026-12-14T02:15:00Z`|https://metalwatch-vi.github.io/playbook/guides/shaders-air-agx.md|
|`rt-bvh-metalfx-denoised`|Persistent Console BVH Mirroring, HW RT & MetalFX Reconstruction (v1.6)|`2026-12-14T02:15:00Z`|https://metalwatch-vi.github.io/playbook/guides/rt-bvh-metalfx-denoised.md|
|`cpu-wall-hle-offloads`|Breaking the CPU Wall: Lock-Free Recording, GPU Descriptors & HLE (v1.6)|`2026-12-14T02:15:00Z`|https://metalwatch-vi.github.io/playbook/guides/cpu-wall-hle-offloads.md|
|`tbdr-pass-fusion`|TBDR Pass Fusion, Indirect Splits, Tile Limits & Compression (v1.7)|`2026-12-14T02:15:00Z`|https://metalwatch-vi.github.io/playbook/guides/tbdr-pass-fusion.md|
|`darwin-io-tdp-runtime`|Darwin DirectStorage, Presentation, Fault Recovery & Shared-TDP (v1.7)|`2026-12-14T02:15:00Z`|https://metalwatch-vi.github.io/playbook/guides/darwin-io-tdp-runtime.md|
|`aot-hw-tso-post-rosetta`|Post-Rosetta (macOS 28) Static AOT, HW TSO, Patching & ABI (v1.5)|`2026-12-13T10:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/aot-hw-tso-post-rosetta.md|
