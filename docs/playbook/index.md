# MetalWatch-VI Playbook Router (v3.10)

- **Updated:** `2026-12-19T12:00:00Z` | **Schema:** `v2.1` | **Clean-Room Only:** Zero game files, binaries, keys, or RVAs.
- **Delta:** https://metalwatch-vi.github.io/playbook/delta.md | **Core Hub:** https://metalwatch-vi.github.io/playbook.md | **JSON:** https://metalwatch-vi.github.io/playbook.json | **HTML:** https://metalwatch-vi.github.io/playbook/

## Official MTLGPUFamily Mapping (Metal Feature Set Tables Oct 23, 2026)

|Family|Apple Silicon|Key Hardware / Compiler Gates|
|:--|:--|:--|
|`Apple7`|M1|No HW RT, no mesh ICB, 1,024 mesh TGs, no 64-bit atomics, no compute forward progress|
|`Apple8`|M2|macOS 64-bit ulong min/max (buffers+RG32Uint), Placement Sparse, 1,024 mesh TGs|
|`Apple9`|M3 / M4|HW RT + RTU reorder, Mesh ICB, Dynamic Caching 1.0, full `atomic_ulong` + RG32Uint|
|`Apple10`|M5|Universal Texture Compression (`ShaderWrite`), 3rd-gen RT, NAX `tensor_ops`, cube atomics|
|`Apple11`|M6|Compute Forward Progress (safe spinlocks), FP32 denormals, vertex INF/NaN preserved|

## Symptom -> Blueprint & ID Routing

|Symptom|Guide (.md)|Key IDs|
|:--|:--|:--|
|16-24 GB OOM, ~13.7 GiB kernel Wire/Unwire cliff, 16 GB stutter, or 2-4x GPU slow mode|/playbook/guides/mach-vm-uma.md|pat-residency-cliff, pat-neonframes-stutter-16gb, pat-retina-metalfx, pat-evict-offlock-reaper, bn-shared-residency-cliff|
|1-3 FPS driving freezes, watch.rs lock growth (5 -> 309 ms), or 96% false-dirty scans|/playbook/guides/mach-vm-uma.md|pat-watch-compaction, pat-wine-sysmmap-inline, bn-ft-watch-bcpack, bn-shared-aliased-uma, trap-madvise-darwin|
|Slow inline/software BVH RT, Tier A/B/C RT integrity, night RT green tint, or black near-camera sand|/playbook/guides/rt-bvh-metalfx-denoised.md|pat-bvh-lanes, pat-cfg-uav-bvhbox-zero-loss, pat-rt-descriptor-remirror, bn-shared-wave64-hwrt-ir, err-indirect-mesh-clamp|
|MetalFX 4 / DenoisedScaler / FG residency (840795), FSR 4 INT8 NAX, WWDC26 MTLTensor, ANERegion -19, or HDR10 PQ pow() NaN|/playbook/guides/upscaling-nax-metalfx.md|pat-wwdc26-mtltensor-and-metalfx-residency, pat-fsr4-nax-int8-mfxswitch, pat-metalfx-prewarm-16gb-budget-atomics, trap-probe-ray-overlap-and-temporal-leak, trap-metalfx-bbr-isdepthreversed-and-smoke|
|Single ~110-156 ms TITLE lock, 12.5k draws CPU wall, >1,000 tiny CBs, or 1.7M/s DirectStorage spin-poll|/playbook/guides/cpu-wall-hle-offloads.md|pat-pe-core-qos-affinity, pat-evict-offlock-reaper, pat-neonframes-stutter-16gb, pat-wine-sysmmap-inline, pat-mullion-spec-bg|
|High GPU ms from uncompressed RTs, global barriers / 1 vs 2 queues, or sparse ExecuteIndirect|/playbook/guides/tbdr-pass-fusion.md|pat-minimal-tex-usage, pat-mullion-tbdr-passes, pat-icb-indirect, pat-serial-compute-direct, pat-cfg-uav-bvhbox-zero-loss|
|Emulated f16 compute bottleneck, scalar bounds-check MSL bloat, or >16 sampler shader refusals|/playbook/guides/shaders-air-agx.md|pat-native-f16-mvk, pat-cfg-uav-bvhbox-zero-loss, bn-shared-samplers-mesh, bn-ft-ps5-mvk-kk, err-scalar-robust-buffer|
|M4 Pro/Max mesh XPC crashes, M1/M2 1,024-group mesh cap, or high-register compute zeros|/playbook/guides/shaders-air-agx.md|pat-mesh-link-32k, pat-merge-indirect-mesh, bn-shared-samplers-mesh, err-kk-wa19-spill, pat-native-64bit-atomics-msl-cap|
|1-px shifted/corrupt BC7 textures, slow BCPack decode, or 25k-28k/s clzero/monitorx traps|/playbook/guides/darwin-io-tdp-runtime.md|pat-bcpack-bc7-shift, pat-bcpack-tables, pat-console-insn-prepatch, bn-ft-watch-bcpack, pat-directstorage-pread|
|HDR10 PQ 22 ms compositor lag, DRS MetalFX stalls, black/flat 3D worlds, or dropped depth/DoF|/playbook/guides/rt-bvh-metalfx-denoised.md|pat-hdr-edr-compose, pat-mullion-tbdr-passes, pat-depth-blit-readback, pat-chip-msc-flags, pat-wave64-halves|
|>40 GB session leaks, 10.6 s hold_list stalls, or poisoned/colliding MTLBinaryArchive shards|/playbook.md|pat-evict-offlock-reaper, pat-mullion-spec-bg, bn-native-leaks-cold-pso, trap-autoreleasepool, trap-hold-release-heap-blowup|
|Post-Rosetta (macOS 28) ARM64 AOT, Hardware TSO, x18 TEB wipe, or 4 KiB guard-page aliasing|/playbook/guides/aot-hw-tso-post-rosetta.md|hyp-post-rosetta-hwtso-twotrack, pat-arm64-neon-helpers, trap-x18-tso-sptm-darwin, dead-tso-arm-dualview-macos, dead-bolt-macho-ghccc-spill|

## 8 Ranked Deep Blueprints (Fetch On Demand)

|Blueprint|Priority|Raw .md URL|
|:--|:--|:--|
|**Zero-Copy Guest Physical Memory, Residency & UMA Budgets (v1.8)**|Critical · #1|https://metalwatch-vi.github.io/playbook/guides/mach-vm-uma.md|
|**Wave64->Wave32, MSC/AIR Codegen, RT/BVH & AGX Errata (v1.8)**|Critical · #2|https://metalwatch-vi.github.io/playbook/guides/shaders-air-agx.md|
|**Persistent Console BVH Mirroring, HW RT & MetalFX Reconstruction (v1.7)**|Critical · #3|https://metalwatch-vi.github.io/playbook/guides/rt-bvh-metalfx-denoised.md|
|**MetalFX 4, FSR 4 INT8 NAX, MTLTensor & HDR10 Reconstruction (v1.0)**|Critical · #4|https://metalwatch-vi.github.io/playbook/guides/upscaling-nax-metalfx.md|
|**Breaking the CPU Wall: Lock-Free Recording, GPU Descriptors & HLE (v1.7)**|Critical · #5|https://metalwatch-vi.github.io/playbook/guides/cpu-wall-hle-offloads.md|
|**TBDR Pass Fusion, Indirect Splits, Tile Limits & Compression (v1.8)**|High · #6|https://metalwatch-vi.github.io/playbook/guides/tbdr-pass-fusion.md|
|**Darwin DirectStorage, Presentation, Fault Recovery & Shared-TDP (v1.8)**|High · #7|https://metalwatch-vi.github.io/playbook/guides/darwin-io-tdp-runtime.md|
|**Post-Rosetta (macOS 28) Static AOT, HW TSO, Patching & ABI (v1.6)**|Strategic · #8|https://metalwatch-vi.github.io/playbook/guides/aot-hw-tso-post-rosetta.md|

## Agent Quick-Start (5 Rules)

1. Apply Tier 0/1 wins first (pat-residency-cliff, pat-bvh-lanes, pat-minimal-tex-usage, pat-native-f16-mvk, pat-icb-indirect, pat-watch-compaction, pat-bcpack-bc7-shift, pat-console-insn-prepatch).
2. NEVER treat hypotheses[] (pc_verified_mac_untested / hypothesis) as Mac-verified without running validation_test_1h on Apple Silicon.
3. Benchmark warm A/B/B/A native FPS with ZERO Frame Gen (no MVFG) on settled 5 s T0 windows (pipeline_wait == 0.00, gpu_errors == 0) BEFORE the ~30-40 s idle-cinematic camera transition (ForjaVI #16; keep fixed-camera loops separate) and NEVER eyeball FPS when VICTORY_TIME_STEP_MAX=0.25 is active: freeze commit, macOS build, READ_ONLY archive, px, RT mode, foreground; log p50/p95/p99, GPU/CPU ms, MHz, wired RAM.
4. Enforce do_not_combine_with & requires edges (never mix pat-serial-compute-direct + dead-serial-compute-blanket, pat-depth-blit-readback + dead-heldwork-texback-pair, or pat-evict-offlock-reaper + dead-blind-eviction-quotas).
5. Check routing_table, traps[], compiler_errata[], guest_quirks[], and dead_ends[] before debugging hangs, slow modes, leaks, or shader errors.
