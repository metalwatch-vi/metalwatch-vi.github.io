# MetalWatch-VI Playbook Router (v3.14)

Updated 2026-12-26T20:00:00Z · Schema v2.1 · Clean-room metadata only.

[Changes](delta.md) · [Core](../playbook.md) · [JSON](../playbook.json) · [Online](https://metalwatch-vi.github.io/playbook/)

Start with https://metalwatch-vi.github.io/playbook.md for full routing and conflicts. Load individual catalogs or blueprints as needed.

## MTLGPUFamily mapping (Metal Feature Set Tables, Oct 23, 2026)

|Family|Apple Silicon|Hardware and compiler gates|
|:--|:--|:--|
|`Apple7`|M1|No HW RT, no mesh ICB, 1,024 mesh TGs, no 64-bit atomics, no compute forward progress|
|`Apple8`|M2|macOS 64-bit ulong min/max (buffers+RG32Uint), Placement Sparse, 1,024 mesh TGs|
|`Apple9`|M3 / M4|HW RT + RTU reorder, Mesh ICB, Dynamic Caching 1.0, full `atomic_ulong` + RG32Uint|
|`Apple10`|M5|Universal Texture Compression (`ShaderWrite`), 3rd-gen RT, NAX `tensor_ops`, cube atomics|
|`Apple11`|M6|Compute Forward Progress (safe spinlocks), FP32 denormals, vertex INF/NaN preserved|

## Symptom routing

|Symptom|Blueprint|Key IDs|
|:--|:--|:--|
|Mach VM slabs, watch.rs lock (5->309 ms), dirty scans, madvise/mlock|[mach-vm-uma](guides/mach-vm-uma.md)|pat-watch-compaction, pat-wine-sysmmap-inline, trap-madvise-darwin, trap-ro-wrap-silent-drop, bn-ft-watch-bcpack|
|16-24 GB OOM, Wire cliff (3.4x), adaptive residency, mip thrash|[residency-heaps-uma](guides/residency-heaps-uma.md)|pat-residency-cliff, trap-residency-queue, pat-split-present-adaptive-residency, trap-perqueue-private-scratch, bn-shared-residency-cliff|
|R8/R16 atomics, Wave32/f16, irradiance bounds, Apple7 clean, mesh|[shaders-air-agx](guides/shaders-air-agx.md)|pat-native-f16-mvk, err-kk-wa19-spill, pat-mesh-link-32k, pat-r32-small-atomics-bounds-apple7-clean, err-narrow-int-texture-atomics-r8-r16|
|SW BVH RT, TLAS -76% reuse/refit, HW RT, BAREMETAL_METAL_RT=0|[rt-bvh-metalfx-denoised](guides/rt-bvh-metalfx-denoised.md)|pat-bvh-lanes, pat-rt-tlas-top-refit, pat-hwrt-tlas-fast-intersect, pat-metalfx-sync-init-rt-reuse-uma16, trap-baremetal-rt-off-swbvh-and-mip768|
|MetalFX sync init, 3x FG HUD, residency 840795, FSR 4 NAX, HDR10|[upscaling-nax-metalfx](guides/upscaling-nax-metalfx.md)|pat-fsr4-nax-int8-mfxswitch, trap-fg-3drawable-nullcbv, pat-metalfx-temporal-clamp-f16, pat-wwdc26-mtltensor-and-metalfx-residency, trap-framebufferonly-blit-illegal-3xfg|
|TITLE lock, 12.5k draws wall, binding plans, 18 GB priority trap|[cpu-wall-hle-offloads](guides/cpu-wall-hle-offloads.md)|pat-pe-core-qos-affinity, pat-evict-offlock-reaper, bn-native-title-lock, pat-neonframes-stutter-16gb, dead-m3pro-18gb-priority-arena-combo|
|TBDR pass splits, tile limits, barriers, tile maps, ExecuteIndirect|[tbdr-pass-fusion](guides/tbdr-pass-fusion.md)|pat-mullion-tbdr-passes, pat-icb-indirect, pat-serial-compute-direct, bn-shared-tbdr-hdr-retina, trap-memoryless-zeros-views|
|Apple9 16x compute, HSR/Early-Z atomics, FMA invariance, framebufferOnly|[metal4-sync-compute-tbdr](guides/metal4-sync-compute-tbdr.md)|pat-minimal-tex-usage, pat-apple9-512-coherent-compute, trap-apple9-mtl4-alias-agx-hangs, pat-tbdr-hsr-visibility-fma-invariance, trap-framebufferonly-blit-illegal-3xfg|
|DirectStorage F_NOCACHE, Game Mode DPS=2, Apple7 panic, reverb|[darwin-io-tdp-runtime](guides/darwin-io-tdp-runtime.md)|pat-directstorage-pread, pat-bcpack-bc7-shift, pat-console-insn-prepatch, trap-game-mode-dps2-gpu-clamp, trap-apple7-agx-background-far0x10-panic|
|Wine 484 ms SIGKILL, sched_yield 10 ms, Rosetta pri 31, split present|[darwin-scheduler-present](guides/darwin-scheduler-present.md)|pat-wine-detach-drain-484ms, trap-wine-484ms-sigkill-exit, pat-darwin-short-yield-rosetta-pri63, trap-mtl4-status5-error-publish, pat-async-present-ring-mtl4-present-done|
|FB22683138 MTL4Compiler, direct AIR/MTLB, archives, ABI skew, mesh|[air-mtlb-archives](guides/air-mtlb-archives.md)|trap-autoreleasepool, trap-vertex-archive, trap-usb-archive, pat-air-archive-bound-and-lazy, err-mtl4compiler-concurrent-fb22683138|
|Post-Rosetta ARM64 AOT, CrossArch +12%, HW TSO, x18 TEB, AVX split|[aot-hw-tso-post-rosetta](guides/aot-hw-tso-post-rosetta.md)|pat-arm64-neon-helpers, trap-x18-tso-sptm-darwin, pat-crossarch-arm64-16gb-lift, dead-tso-arm-dualview-macos, pat-rosetta-avx-split-and-arm64-unwind|

## Deep blueprints (12)

|Blueprint|Priority|Markdown|
|:--|:--|:--|
|[Zero-Copy Guest Physical Memory, Residency & UMA Budgets (v1.13)](guides/mach-vm-uma.md)|Critical · #1|https://metalwatch-vi.github.io/playbook/guides/mach-vm-uma.md|
|[Wave64->Wave32, MSC/AIR Codegen, RT/BVH & AGX Errata (v1.13)](guides/shaders-air-agx.md)|Critical · #2|https://metalwatch-vi.github.io/playbook/guides/shaders-air-agx.md|
|[Persistent Console BVH Mirroring, HW RT & MetalFX Reconstruction (v1.11)](guides/rt-bvh-metalfx-denoised.md)|Critical · #3|https://metalwatch-vi.github.io/playbook/guides/rt-bvh-metalfx-denoised.md|
|[MetalFX 4, FSR 4 INT8 NAX, MTLTensor & HDR10 Reconstruction (v1.4)](guides/upscaling-nax-metalfx.md)|Critical · #4|https://metalwatch-vi.github.io/playbook/guides/upscaling-nax-metalfx.md|
|[Breaking the CPU Wall: Lock-Free Recording, GPU Descriptors & HLE (v1.11)](guides/cpu-wall-hle-offloads.md)|Critical · #5|https://metalwatch-vi.github.io/playbook/guides/cpu-wall-hle-offloads.md|
|[TBDR Pass Fusion, Indirect Splits, Tile Limits & Compression (v1.13)](guides/tbdr-pass-fusion.md)|High · #6|https://metalwatch-vi.github.io/playbook/guides/tbdr-pass-fusion.md|
|[Darwin DirectStorage, Fault Recovery, Audio & Shared-TDP (v1.13)](guides/darwin-io-tdp-runtime.md)|High · #7|https://metalwatch-vi.github.io/playbook/guides/darwin-io-tdp-runtime.md|
|[Post-Rosetta (macOS 28) Static AOT, HW TSO, Patching & ABI (v1.11)](guides/aot-hw-tso-post-rosetta.md)|Strategic · #8|https://metalwatch-vi.github.io/playbook/guides/aot-hw-tso-post-rosetta.md|
|[Direct In-Process AIR, MTLB Containers, Pipeline Archives & Validation (v1.1)](guides/air-mtlb-archives.md)|High · #9|https://metalwatch-vi.github.io/playbook/guides/air-mtlb-archives.md|
|[Darwin/XNU Scheduling, Rosetta Faults, Wine Exit & Split Present (v1.0)](guides/darwin-scheduler-present.md)|Critical · #10|https://metalwatch-vi.github.io/playbook/guides/darwin-scheduler-present.md|
|[MTLResidencySet, Adaptive UMA Fallback, Heap Partitioning & 16 GB Budgets (v1.0)](guides/residency-heaps-uma.md)|Critical · #11|https://metalwatch-vi.github.io/playbook/guides/residency-heaps-uma.md|
|[Metal 4 Sync, Apple9 Coherent Compute, HSR/Early-Z & Depth Invariance (v1.0)](guides/metal4-sync-compute-tbdr.md)|Critical · #12|https://metalwatch-vi.github.io/playbook/guides/metal4-sync-compute-tbdr.md|

## Catalogs (4)

|Catalog|Entries|Markdown|
|:--|--:|:--|
|[Patterns](catalog/patterns.md)|78|https://metalwatch-vi.github.io/playbook/catalog/patterns.md|
|[Traps, compiler errata and guest quirks](catalog/traps-errata.md)|103|https://metalwatch-vi.github.io/playbook/catalog/traps-errata.md|
|[Dead ends](catalog/dead-ends.md)|52|https://metalwatch-vi.github.io/playbook/catalog/dead-ends.md|
|[Hypotheses for validation](catalog/hypotheses.md)|21|https://metalwatch-vi.github.io/playbook/catalog/hypotheses.md|

## Agent Quick-Start

1. Apply Tier 0/1 wins first (pat-residency-cliff, pat-bvh-lanes, pat-minimal-tex-usage, pat-native-f16-mvk, pat-icb-indirect, pat-watch-compaction, pat-bcpack-bc7-shift, pat-console-insn-prepatch).
2. NEVER treat hypotheses[] (pc_verified_mac_untested / hypothesis) as Mac-verified without running validation_test_1h on Apple Silicon.
3. Benchmark warm A/B/B/A native FPS with ZERO Frame Gen (no MVFG) on settled 5 s T0 windows (pipeline_wait == 0.00, gpu_errors == 0) BEFORE the ~30-40 s idle-cinematic camera transition (ForjaVI #16; keep fixed-camera loops separate) and NEVER eyeball FPS when VICTORY_TIME_STEP_MAX=0.25 is active: freeze commit, macOS build, READ_ONLY archive, px, RT mode, foreground; log p50/p95/p99, GPU/CPU ms, MHz, wired RAM.
4. Enforce do_not_combine_with & requires edges (never mix pat-serial-compute-direct + dead-serial-compute-blanket, pat-depth-blit-readback + dead-heldwork-texback-pair, or pat-evict-offlock-reaper + dead-blind-eviction-quotas).
5. Check routing_table, traps[], compiler_errata[], guest_quirks[], and dead_ends[] before debugging hangs, slow modes, leaks, or shader errors.
