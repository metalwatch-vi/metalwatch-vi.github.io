# MetalWatch-VI Playbook Delta (v3.17)

- **Updated:** `2026-12-31T19:30:00Z` | **Router:** https://metalwatch-vi.github.io/playbook/index.md | **Core Hub:** https://metalwatch-vi.github.io/playbook.md

## What Changed in v3.17

1. v3.17 (14 Lossless Blueprints; 10 GOLD + DR-1/2/3 primary audits + promoted WATCH): Updated 11 blueprints losslessly and refreshed Frontpage Spotlight (Metal 4 vs Metal 3 MTLEvent timeout asymmetry, silent q4 8 s watchdog Hayt #155, dual retirement accounting & async mtl4_fg_ev #120 2,004->0 waits / -66.8% present; Mullion #832 31->116 FPS late samplers, #833 -133 MB PSO arena, #831 Release TBAA UB, #830 +13.4% replace-blend, #809 -49.1% MSAA resolve, Hayt #123 helper-lane fireflies, Hayt #150 64-job RT decode +1.6% live, BareMetalVI #1253 -86% LDS atomics & #1251/#1254 XPC contagion; Mast #161 lock-free mach_vm_remap write-watch, WinMac #881 -7% FEX disableafp, Hayt #134 arm64 ANE XPC worker, Hayt #152 16 GB Air memcache trim & XNU THREAD_PRECEDENCE_POLICY QoS-erasure audit); +7 patterns, +5 traps, +4 errata, +4 dead ends, +2 hypotheses.
2. Prior lossless baseline (v3.11-v3.16): 14 deep blueprints covering GPU-counted indirects (149.5x), AGX dual-VA incoherence, 4 MiB lazy residency, Mast 1.0.40, MetalSharp-Wine v18, Apple7/8 ROG, and Metal 4 idle telemetry (preserved in full catalogs and blueprints).

## Deep Blueprints Status

|Slug|Title|Updated (UTC)|Raw .md|
|:--|:--|:--|:--|
|`mach-vm-uma`|Zero-Copy Guest Physical Memory, Residency & UMA Budgets (v1.13)|`2026-12-26T20:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/mach-vm-uma.md|
|`shaders-air-agx`|Wave64->Wave32, MSC/AIR Codegen, RT/BVH & AGX Errata (v1.13)|`2026-12-26T20:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/shaders-air-agx.md|
|`rt-bvh-metalfx-denoised`|Persistent Console BVH Mirroring, HW RT & MetalFX Reconstruction (v1.14)|`2026-12-31T19:30:00Z`|https://metalwatch-vi.github.io/playbook/guides/rt-bvh-metalfx-denoised.md|
|`upscaling-nax-metalfx`|MetalFX 4, FSR 4 INT8 NAX, MTLTensor & HDR10 Reconstruction (v1.7)|`2026-12-31T19:30:00Z`|https://metalwatch-vi.github.io/playbook/guides/upscaling-nax-metalfx.md|
|`cpu-wall-hle-offloads`|Breaking the CPU Wall: Lock-Free Recording, GPU Descriptors & HLE (v1.12)|`2026-12-31T19:30:00Z`|https://metalwatch-vi.github.io/playbook/guides/cpu-wall-hle-offloads.md|
|`tbdr-pass-fusion`|TBDR Pass Fusion, Indirect Splits, Tile Limits & Compression (v1.16)|`2026-12-31T19:30:00Z`|https://metalwatch-vi.github.io/playbook/guides/tbdr-pass-fusion.md|
|`darwin-io-tdp-runtime`|Darwin DirectStorage, Fault Recovery, Audio & Shared-TDP (v1.14)|`2026-12-31T19:30:00Z`|https://metalwatch-vi.github.io/playbook/guides/darwin-io-tdp-runtime.md|
|`aot-hw-tso-post-rosetta`|Post-Rosetta (macOS 28) Static AOT, HW TSO, Patching & ABI (v1.14)|`2026-12-31T19:30:00Z`|https://metalwatch-vi.github.io/playbook/guides/aot-hw-tso-post-rosetta.md|
|`air-mtlb-archives`|Direct In-Process AIR, MTLB Containers, Pipeline Archives & Validation (v1.4)|`2026-12-31T19:30:00Z`|https://metalwatch-vi.github.io/playbook/guides/air-mtlb-archives.md|
|`darwin-scheduler-present`|Darwin/XNU Scheduling, Rosetta Faults, Wine Exit & Split Present (v1.3)|`2026-12-31T19:30:00Z`|https://metalwatch-vi.github.io/playbook/guides/darwin-scheduler-present.md|
|`residency-heaps-uma`|MTLResidencySet, Adaptive UMA Fallback, Heap Partitioning & 16 GB Budgets (v1.3)|`2026-12-31T19:30:00Z`|https://metalwatch-vi.github.io/playbook/guides/residency-heaps-uma.md|
|`metal4-sync-compute-tbdr`|Metal 4 Sync, Apple9 Coherent Compute, HSR/Early-Z & Depth Invariance (v1.3)|`2026-12-31T19:30:00Z`|https://metalwatch-vi.github.io/playbook/guides/metal4-sync-compute-tbdr.md|
|`streaming-upload-cpu-sync`|Zero-Stall Texture Sync, Coalesced Blits, Staging Rings & Lock-Free Producer Handoffs (v1.1)|`2026-12-30T11:30:00Z`|https://metalwatch-vi.github.io/playbook/guides/streaming-upload-cpu-sync.md|
|`agx-wave32-rog-invariance`|AGX Wave64->SIMD32 Proofs, Raster Order Groups, Float Invariance & Apple7-10 Errata (v1.2)|`2026-12-31T19:30:00Z`|https://metalwatch-vi.github.io/playbook/guides/agx-wave32-rog-invariance.md|
