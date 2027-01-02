# MetalWatch-VI Playbook Router (v3.18)

Updated 2027-01-02T19:00:00Z · Schema v2.1 · Clean-room metadata only.

[Changes](delta.md) · [Core](../playbook.md) · [JSON](../playbook.json) · [Online](https://metalwatch-vi.github.io/playbook/)

Start with https://metalwatch-vi.github.io/playbook.md for full routing and conflicts. Load individual catalogs or blueprints as needed.

## MTLGPUFamily mapping (Metal Feature Set Tables, Oct 23, 2026)

|Family|Apple Silicon|Hardware and compiler gates|
|:--|:--|:--|
|`Apple7`|M1|No HW RT, no mesh ICB, Placement Sparse (macOS Fn9), 1,024 mesh TGs, no 64-bit atomics|
|`Apple8`|M2|macOS 64-bit ulong min/max (buffers+RG32Uint), Placement Sparse, 1,024 mesh TGs|
|`Apple9`|M3 / M4|HW RT + RTU reorder, Mesh ICB, Dynamic Caching 1.0, full `atomic_ulong` + RG32Uint|
|`Apple10`|M5|Universal Texture Compression (`ShaderWrite`), 3rd-gen RT, NAX `tensor_ops`, cube atomics|
|`Apple11`|M6|Compute Forward Progress (safe spinlocks), FP32 denormals, vertex INF/NaN preserved|

## Symptom routing

|Symptom|Blueprint|Key IDs|
|:--|:--|:--|
|Mach VM slabs, watch.rs lock (5->309 ms), dirty scans, madvise/mlock|[mach-vm-uma](guides/mach-vm-uma.md)|pat-watch-compaction, pat-wine-sysmmap-inline, trap-madvise-darwin|
|16-24 GB OOM, Wire cliff (3.4x), adaptive residency, mip thrash|[residency-heaps-uma](guides/residency-heaps-uma.md)|pat-residency-cliff, trap-residency-queue, pat-split-present-adaptive-residency|
|R8/R16 atomics, Wave32/f16, irradiance bounds, Apple7 clean, mesh|[shaders-air-agx](guides/shaders-air-agx.md)|pat-native-f16-mvk, err-kk-wa19-spill, pat-mesh-link-32k|
|SW BVH RT, TLAS -76% reuse/refit, HW RT, BAREMETAL_METAL_RT=0|[rt-bvh-metalfx-denoised](guides/rt-bvh-metalfx-denoised.md)|pat-bvh-lanes, pat-rt-tlas-top-refit, pat-hwrt-tlas-fast-intersect|
|MetalFX sync init, 3x FG HUD, residency 840795, FSR 4 NAX, HDR10|[upscaling-nax-metalfx](guides/upscaling-nax-metalfx.md)|pat-fsr4-nax-int8-mfxswitch, trap-fg-3drawable-nullcbv, pat-metalfx-temporal-clamp-f16|
|TITLE lock, 12.5k draws wall, binding plans, 18 GB priority trap|[cpu-wall-hle-offloads](guides/cpu-wall-hle-offloads.md)|pat-pe-core-qos-affinity, pat-evict-offlock-reaper, bn-native-title-lock|
|TBDR pass splits, tile limits, barriers, tile maps, ExecuteIndirect|[tbdr-pass-fusion](guides/tbdr-pass-fusion.md)|pat-mullion-tbdr-passes, pat-icb-indirect, pat-serial-compute-direct|
|Apple9 16x compute, HSR/Early-Z atomics, FMA invariance, framebufferOnly|[metal4-sync-compute-tbdr](guides/metal4-sync-compute-tbdr.md)|pat-minimal-tex-usage, pat-apple9-512-coherent-compute, trap-apple9-mtl4-alias-agx-hangs|
|DirectStorage F_NOCACHE, Game Mode DPS=2, Apple7 panic, reverb|[darwin-io-tdp-runtime](guides/darwin-io-tdp-runtime.md)|pat-directstorage-pread, pat-bcpack-bc7-shift, pat-console-insn-prepatch|
|Wine 484 ms SIGKILL, sched_yield 10 ms, Rosetta pri 31, split present|[darwin-scheduler-present](guides/darwin-scheduler-present.md)|pat-wine-detach-drain-484ms, trap-wine-484ms-sigkill-exit, pat-darwin-short-yield-rosetta-pri63|
|FB22683138 MTL4Compiler, direct AIR/MTLB, archives, ABI skew, mesh|[air-mtlb-archives](guides/air-mtlb-archives.md)|trap-autoreleasepool, trap-vertex-archive, trap-usb-archive|
|Post-Rosetta ARM64 AOT, CrossArch +12%, HW TSO, x18 TEB, AVX split|[aot-hw-tso-post-rosetta](guides/aot-hw-tso-post-rosetta.md)|pat-arm64-neon-helpers, trap-x18-tso-sptm-darwin, pat-crossarch-arm64-16gb-lift|
|Metal 4 GPU idle 35-40%, dead texture sync, blit storms, staging mutex|[streaming-upload-cpu-sync](guides/streaming-upload-cpu-sync.md)|pat-mtl4-idle-union-and-texture-at-rest, pat-coalesced-blits-lockfree-staging-streamwatch, trap-mtl4-commit-timed-idle-blindspot|
|Apple7/8 ROG 64-bit max, Wave64 LDS race, float invariance, AGX errata|[agx-wave32-rog-invariance](guides/agx-wave32-rog-invariance.md)|pat-apple7-8-rog-and-wave32-proofs, err-geom-fmad-and-0xf8-invariance, err-agx-fp32-denorm-signedzero-pagecross-soffset|
|Zero-Wine Mast ARM64EC, ARM64 Wine <4 GiB Swift crash, FEX SMC|[zero-wine-jit-crossarch](guides/zero-wine-jit-crossarch.md)|pat-mast-110-arm64ec-default-and-swift-4gb, trap-arm64-wine-malloc-below-4gb-swift-crash, pat-mast-161-remap-writewatch-winmac-881-afp|
|TBDR tile_kinds sizing, 8x8 SIMD32 compute, GPU ICBs, M1/M2 mesh|[tbdr-tile-sizing-indirect-icb](guides/tbdr-tile-sizing-indirect-icb.md)|pat-tbdr-tile-kinds-survey-and-8x8-simd32, pat-gpu-counted-icb-mesh-fusion-rt-batch, dead-hayt-152-gpu-icb-compaction-air16|
|FG-only ANE XPC worker, 500 ms FG lockout, VRR/LPM way pacing|[fg-ane-vrr-pacing](guides/fg-ane-vrr-pacing.md)|pat-hayt-134-xpc-ane-worker-fp16-contract, pat-fg-presenter-recovery-vrr-obs-least-way, trap-fg-500ms-lockout-way-ratchet-and-presentedtime0|

## Deep blueprints (17)

|Blueprint|Priority|
|:--|:--|
|[Zero-Copy Guest Physical Memory, Residency & UMA Budgets (v1.13)](guides/mach-vm-uma.md)|Critical · #1|
|[Wave64->Wave32, MSC/AIR Codegen, RT/BVH & AGX Errata (v1.13)](guides/shaders-air-agx.md)|Critical · #2|
|[Persistent Console BVH Mirroring, HW RT & MetalFX Reconstruction (v1.15)](guides/rt-bvh-metalfx-denoised.md)|Critical · #3|
|[MetalFX 4, FSR 4 INT8 NAX, MTLTensor & HDR10 Reconstruction (v1.8)](guides/upscaling-nax-metalfx.md)|Critical · #4|
|[Breaking the CPU Wall: Lock-Free Recording, GPU Descriptors & HLE (v1.12)](guides/cpu-wall-hle-offloads.md)|Critical · #5|
|[TBDR Pass Fusion, Indirect Splits, Tile Limits & Compression (v1.17)](guides/tbdr-pass-fusion.md)|High · #6|
|[Darwin DirectStorage, Fault Recovery, Audio & Shared-TDP (v1.15)](guides/darwin-io-tdp-runtime.md)|High · #7|
|[Post-Rosetta (macOS 28) Static AOT, HW TSO, Patching & ABI (v1.15)](guides/aot-hw-tso-post-rosetta.md)|Strategic · #8|
|[Direct In-Process AIR, MTLB Containers, Pipeline Archives & Validation (v1.5)](guides/air-mtlb-archives.md)|High · #9|
|[Darwin/XNU Scheduling, Rosetta Faults, Wine Exit & Split Present (v1.4)](guides/darwin-scheduler-present.md)|Critical · #10|
|[MTLResidencySet, Adaptive UMA Fallback, Heap Partitioning & 16 GB Budgets (v1.4)](guides/residency-heaps-uma.md)|Critical · #11|
|[Metal 4 Sync, Apple9 Coherent Compute, HSR/Early-Z & Depth Invariance (v1.4)](guides/metal4-sync-compute-tbdr.md)|Critical · #12|
|[Zero-Stall Texture Sync, Coalesced Blits, Staging Rings & Lock-Free Producer Handoffs (v1.2)](guides/streaming-upload-cpu-sync.md)|Critical · #13|
|[AGX Wave64->SIMD32 Proofs, Raster Order Groups, Float Invariance & Apple7-10 Errata (v1.3)](guides/agx-wave32-rog-invariance.md)|Critical · #14|
|[Zero-Wine Mast, ARM64EC CrossArch, FEX SMC & <4 GiB Swift Fix (v1.0)](guides/zero-wine-jit-crossarch.md)|Critical · #15|
|[TBDR Tile Sizing, Indirect Barrier Ladders & GPU-Counted ICBs (v1.0)](guides/tbdr-tile-sizing-indirect-icb.md)|High · #16|
|[Frame Generation, ANE XPC Offload, Split Present & VRR Pacing (v1.0)](guides/fg-ane-vrr-pacing.md)|High · #17|

## Catalogs (4)

|Catalog|Entries|
|:--|--:|
|[Patterns](catalog/patterns.md)|111|
|[Traps, compiler errata and guest quirks](catalog/traps-errata.md)|142|
|[Dead ends](catalog/dead-ends.md)|63|
|[Hypotheses for validation](catalog/hypotheses.md)|33|

## Agent Quick-Start

1. Apply Tier 0/1 wins first (pat-residency-cliff, pat-bvh-lanes, pat-minimal-tex-usage, pat-native-f16-mvk, pat-icb-indirect, pat-watch-compaction, pat-bcpack-bc7-shift, pat-console-insn-prepatch).
2. NEVER treat hypotheses[] (pc_verified_mac_untested / hypothesis) as Mac-verified without running validation_test_1h on Apple Silicon.
3. Benchmark warm A/B/B/A native FPS with ZERO Frame Gen (no MVFG) on settled 5 s T0 windows (pipeline_wait == 0.00, gpu_errors == 0) BEFORE the ~30-40 s idle-cinematic camera transition (ForjaVI #16; keep fixed-camera loops separate) and NEVER eyeball FPS when VICTORY_TIME_STEP_MAX=0.25 is active: freeze commit, macOS build, READ_ONLY archive, px, RT mode, foreground; log p50/p95/p99, GPU/CPU ms, MHz, wired RAM.
4. Enforce do_not_combine_with & requires edges (never mix pat-serial-compute-direct + dead-serial-compute-blanket, pat-depth-blit-readback + dead-heldwork-texback-pair, or pat-evict-offlock-reaper + dead-blind-eviction-quotas).
5. Check routing_table, traps[], compiler_errata[], guest_quirks[], and dead_ends[] before debugging hangs, slow modes, leaks, or shader errors.
