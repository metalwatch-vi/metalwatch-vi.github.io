# MetalWatch-VI Playbook Delta (v3.18)

- **Updated:** `2027-01-02T19:00:00Z` | **Router:** https://metalwatch-vi.github.io/playbook/index.md | **Core Hub:** https://metalwatch-vi.github.io/playbook.md

## What Changed in v3.18

1. v3.18 (17 Lossless Blueprints; 10 GOLD + 3 Deep Research Rounds + Playbook HTML Diet): Split 3 new blueprints (+zero-wine-jit-crossarch, +tbdr-tile-sizing-indirect-icb, +fg-ane-vrr-pacing) keeping every guide <=44 KB, and moved Tier 1-3 catalog hydration into file://-safe playbook-data.js + playbook.js (-150+ KB HTML). Integrated Mast 1.1.0 ARM64EC default (+23.2% med M5 Air, Hayt #65), ARM64 Wine <4 GiB Swift LeastValidPointerValue crash fix (11/36->0/36, ZverDVD #36), bit-exact ir::sites Dense CSR compile (9.73x wall-clock 42.6->4.38s, Hayt #243), Metal 4 mid-CB scratch lifetime & BLAS cap (Hayt #218, WinMac #950, FDS 83f4a88), Apple9 RT alias barrier (33->0 faults, WinMac #944), Mullion #838/#839/#857 (3.17x residency, -28.9% blit, +16-28% HSR stats), 16-18 GB 8-switch unwire (-3.14 GiB Metal / -40% swap I/O + XNU ri_phys_footprint law, WinMac #934), Welch TBDR tile_kinds (-0.923 ms/f WinMac #948, +1.55% Hayt #200) & 8x8 SIMD32 (-29.3% Hayt #212), Wave64 particle sync (HybridMac #184), Apple7-9 1-slice shadow array (ZverDVD #35), XNU QoS ladder (Hayt #169, WinMac #949), CoreAudio >768 & DualSense BT sniff (WinMac #940/#935, Hayt #210), 2-way LRU BufferShard (Hayt #215), and FG-active ANE/VRR recovery (Hayt #236/#241/#231, HybridMac #141/#174); +10 patterns, +5 traps, +3 errata, +1 hypothesis.
2. Prior lossless baseline (v3.11-v3.17): 14 deep blueprints covering Metal 4 MTLEvent timeout asymmetry, silent q4 8 s watchdog, late D3D12 samplers (3.7x M1), -133 MB PSO arena, helper-lane fireflies, 64-job RT decode, -86% LDS atomics, Mast #161 mach_vm_remap write-watch, and GPU-counted ICBs (149.5x) (preserved 100% losslessly across 17 blueprints and 4 catalogs).

## Deep Blueprints Status

|Slug|Title|Updated (UTC)|Raw .md|
|:--|:--|:--|:--|
|`mach-vm-uma`|Zero-Copy Guest Physical Memory, Residency & UMA Budgets (v1.13)|`2026-12-26T20:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/mach-vm-uma.md|
|`shaders-air-agx`|Wave64->Wave32, MSC/AIR Codegen, RT/BVH & AGX Errata (v1.13)|`2026-12-26T20:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/shaders-air-agx.md|
|`rt-bvh-metalfx-denoised`|Persistent Console BVH Mirroring, HW RT & MetalFX Reconstruction (v1.15)|`2027-01-02T19:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/rt-bvh-metalfx-denoised.md|
|`upscaling-nax-metalfx`|MetalFX 4, FSR 4 INT8 NAX, MTLTensor & HDR10 Reconstruction (v1.8)|`2027-01-02T19:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/upscaling-nax-metalfx.md|
|`cpu-wall-hle-offloads`|Breaking the CPU Wall: Lock-Free Recording, GPU Descriptors & HLE (v1.12)|`2026-12-31T19:30:00Z`|https://metalwatch-vi.github.io/playbook/guides/cpu-wall-hle-offloads.md|
|`tbdr-pass-fusion`|TBDR Pass Fusion, Indirect Splits, Tile Limits & Compression (v1.17)|`2027-01-02T19:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/tbdr-pass-fusion.md|
|`darwin-io-tdp-runtime`|Darwin DirectStorage, Fault Recovery, Audio & Shared-TDP (v1.15)|`2027-01-02T19:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/darwin-io-tdp-runtime.md|
|`aot-hw-tso-post-rosetta`|Post-Rosetta (macOS 28) Static AOT, HW TSO, Patching & ABI (v1.15)|`2027-01-02T19:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/aot-hw-tso-post-rosetta.md|
|`air-mtlb-archives`|Direct In-Process AIR, MTLB Containers, Pipeline Archives & Validation (v1.5)|`2027-01-02T19:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/air-mtlb-archives.md|
|`darwin-scheduler-present`|Darwin/XNU Scheduling, Rosetta Faults, Wine Exit & Split Present (v1.4)|`2027-01-02T19:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/darwin-scheduler-present.md|
|`residency-heaps-uma`|MTLResidencySet, Adaptive UMA Fallback, Heap Partitioning & 16 GB Budgets (v1.4)|`2027-01-02T19:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/residency-heaps-uma.md|
|`metal4-sync-compute-tbdr`|Metal 4 Sync, Apple9 Coherent Compute, HSR/Early-Z & Depth Invariance (v1.4)|`2027-01-02T19:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/metal4-sync-compute-tbdr.md|
|`streaming-upload-cpu-sync`|Zero-Stall Texture Sync, Coalesced Blits, Staging Rings & Lock-Free Producer Handoffs (v1.2)|`2027-01-02T19:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/streaming-upload-cpu-sync.md|
|`agx-wave32-rog-invariance`|AGX Wave64->SIMD32 Proofs, Raster Order Groups, Float Invariance & Apple7-10 Errata (v1.3)|`2027-01-02T19:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/agx-wave32-rog-invariance.md|
|`zero-wine-jit-crossarch`|Zero-Wine Mast, ARM64EC CrossArch, FEX SMC & <4 GiB Swift Fix (v1.0)|`2027-01-02T19:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/zero-wine-jit-crossarch.md|
|`tbdr-tile-sizing-indirect-icb`|TBDR Tile Sizing, Indirect Barrier Ladders & GPU-Counted ICBs (v1.0)|`2027-01-02T19:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/tbdr-tile-sizing-indirect-icb.md|
|`fg-ane-vrr-pacing`|Frame Generation, ANE XPC Offload, Split Present & VRR Pacing (v1.0)|`2027-01-02T19:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/fg-ane-vrr-pacing.md|
