# MetalWatch-VI Playbook Delta (v3.5)

- **Updated:** `2026-12-11T09:00:00Z` | **Router:** https://metalwatch-vi.github.io/playbook/index.md | **Core Hub:** https://metalwatch-vi.github.io/playbook.md

## What Changed in v3.5

1. v3.5 HW RayQuery Breakthrough (srt54558 #153/#163): switching TLAS from PreferFastBuild (+25.5 ms trap) to PreferFastIntersection (macOS 26+) / UsageNone (macOS 15) plus fixing the 80-byte batched BVH stride (44% -> 99% BLAS coverage) beats SW BVH4 by 15-18% total GPU on M4 10c Apple9; keep Apple7/8 off Metal 4 RT (mullion #513).
2. 16 GB UMA & Residency contract (BareMetalVI #1023/#1070, srt54558 #115/#94/#164): 2 MiB windowed pool views drop M2 Pro 16 GB peak 11.82 -> 9.36 GiB; single-queue rule + tight maxTotalThreadsPerThreadgroup curbs opaque 920-2,259 MiB/queue IOAccelerator scratch; MTLResidencySet requestResidency() is best-effort (~2 s detached drop, spec zerofill under MTL_SHADER_VALIDATION=1); 4-step teardown + typed-buffer-view unmake_resident prevents IOGPUGroupMemory panics (72 min / 0 faults on M5 Pro).
3. Shaders, 64-bit atomics & AGX precision (srt54558 #165/#147/#170/#171, mullion #561/#544, WinMac #5): Compute forward progress starts only at Apple11 (M6), explaining 812 ms / 5.47 FPS spinlock stalls on Apple7-10 -> use native 64-bit atomics on Apple9+ (MACBOX_ATOMIC_LOCKS=0) and core-resident chunks on M1 (20.1 -> 6.3 ms); MACBOX_MSL_MAX_REDUCIBLE_BLOCKS=16 cuts Direct MSL GPU -7.56 ms (-22.2%); fix fmedian3/v_med3_f32 NaN-to-MAX via MTLMathMode.relaxed and clamp fptosi/fptoui to exact FP32 bounds (2147483520.0f / 4294967040.0f); Wave64 lane-pairing microbenchmarked 2.6-2.9x faster on Apple10.
4. Cross-CB sync, indirect compute & TBDR blending (srt54558 #114/#162/#166, 0xjohnnydev #83, mullion #559/#538/#554/#560, AnyPS5-ARM #257): replace cross-CB MTLFence with CPU-bumpable MTLSharedEvent (no 31 s AGX NOP wedges) + growable serial completion ring; MACBOX_METAL_DIRECT_INDIRECT_COMPUTE=3 barrier-only split mitigates #94 faults; SERIAL_COMPUTE=direct lifts GPU-bound FPS 18.9-21.0 -> 22.8-23.8; Metal pipeline float blending (AGX ld_tile/st_tile epilogues across RGBA16F/RG11B10F/RGBA32F) beats shader blend -7.3% GPU / -23.7% cold PSO; drop 208 B/draw stats bindings (#538).
5. CPU wall & Post-Rosetta ARM64EC (BareMetalVI #1082/#1075/#1087/#1088, srt54558 #109/#158/#89, WinMac d9749ae/#3, larp-macos #2): FRAME_PACE_TARGET=16, FENCE_OFFLOCK, parallel render/guest encoding, REMIRROR_FAST, split MAP/PROT/BUSY locks (-60% guard_waits), and active-slot shadow refresh (-13..16 ms); ARM64 Wine 12 + FEX ARM64EC beats Rosetta +5.3% FPS / -33.7% enc_cpu on M4 Max 4K; ad-hoc sign wine-preloader (CS_VALID=1) and disable MetalFX auto-exposure on pre-exposed HDR (43/57 -> 0/61 black frames; beware macOS 26.6 MTL4FX FB146436460/741 silent no-op).
6. Agent-first Hub: Core pruned ~20 KB below cap + new /playbook/index.md (~5 KB router) & /playbook/delta.md (v3.5 diff).

## Deep Blueprints Status

|Slug|Title|Updated (UTC)|Raw .md|
|:--|:--|:--|:--|
|`mach-vm-uma`|Zero-Copy Guest Physical Memory, Residency & UMA Budgets (v1.4)|`2026-12-11T09:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/mach-vm-uma.md|
|`shaders-air-agx`|Wave64->Wave32, MSC/AIR Codegen, RT/BVH & AGX Errata (v1.4)|`2026-12-11T09:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/shaders-air-agx.md|
|`rt-bvh-metalfx-denoised`|Persistent Console BVH Mirroring, HW RT & MetalFX Reconstruction (v1.3)|`2026-12-11T09:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/rt-bvh-metalfx-denoised.md|
|`cpu-wall-hle-offloads`|Breaking the CPU Wall: Lock-Free Recording, GPU Descriptors & HLE (v1.3)|`2026-12-11T09:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/cpu-wall-hle-offloads.md|
|`tbdr-pass-fusion`|TBDR Pass Fusion, Indirect Splits, Tile Limits & Compression (v1.4)|`2026-12-11T09:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/tbdr-pass-fusion.md|
|`darwin-io-tdp-runtime`|Darwin DirectStorage, Presentation, Fault Recovery & Shared-TDP (v1.4)|`2026-12-11T09:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/darwin-io-tdp-runtime.md|
|`aot-hw-tso-post-rosetta`|Post-Rosetta (macOS 28) Static AOT, HW TSO, Patching & ABI (v1.3)|`2026-12-11T09:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/aot-hw-tso-post-rosetta.md|
