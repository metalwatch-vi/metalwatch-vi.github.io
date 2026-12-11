# MetalWatch-VI — Apple Silicon Porting Playbook & Bottlenecks

> Cross-project Metal 3 / Metal 4, Apple7-Apple11 (M1-M6), Darwin Mach VM & UMA engineering dossier for Xbox Series X|S (1.0.2.1) and PS5 (PPSA38500) compatibility runtimes on macOS.

- **HTML:** https://metalwatch-vi.github.io/playbook/ | **Raw .md:** https://metalwatch-vi.github.io/playbook.md | **JSON:** https://metalwatch-vi.github.io/playbook.json
- **Updated:** `2026-12-11T09:00:00Z` (v3.5) | **Submit Trick:** https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/new?template=playbook_tip.yml
- **Policy:** Clean-room metadata, public benchmarks & hardware specs only. Zero game files, binaries, keys, or RVAs.
- **Legend:** `Mac-Ver`=Mac-Verified | `Mac-Adj`=Mac-Verified (Adjacent) | `AppleDocs`=Apple Docs | `Guest`=Guest-Exact | OS=`macOS`

## Symptom -> ID Routing Table

|Symptom|IDs|
|:--|:--|
|16-24 GB OOM, ~13.7 GiB kernel Wire/Unwire cliff, 16 GB stutter, or 2-4x GPU slow mode|pat-residency-cliff, pat-neonframes-stutter-16gb, pat-retina-metalfx, pat-evict-offlock-reaper, bn-shared-residency-cliff, bn-native-start-slow, trap-residency-queue, trap-hold-release-heap-blowup, dead-lazy-physical-sections, dead-dedicated-tex-vs-heap, dead-auto-taa-bypass-upscaler, diag-physical-wrap-stats, diag-ioreg-ioaccelerator, trap-bytesnocopy-4gb-trunc, pat-dual-residency-mimalloc-mlock, trap-perqueue-private-scratch, trap-unix-watch-vgpr-cap, trap-detached-residency-eviction | Guide: /playbook/guides/mach-vm-uma.md|
|1-3 FPS driving freezes, watch.rs lock growth (5 -> 309 ms), or 96% false-dirty scans|pat-watch-compaction, pat-wine-sysmmap-inline, bn-ft-watch-bcpack, bn-shared-aliased-uma, trap-madvise-darwin, trap-ro-wrap-silent-drop, trap-detached-residency-eviction | Guide: /playbook/guides/mach-vm-uma.md|
|Slow inline/software BVH RT, Tier A/B/C RT integrity, night RT green tint, or black near-camera sand|pat-bvh-lanes, pat-cfg-uav-bvhbox-zero-loss, pat-rt-descriptor-remirror, bn-shared-wave64-hwrt-ir, err-indirect-mesh-clamp, trap-rootview-32mib-bvh-cliff, err-selective-bounds-attrvertex, pat-indirect-pass-split-1dmesh, dead-silent-force-opaque-cuts, pat-hwrt-tlas-fast-intersect | Guide: /playbook/guides/rt-bvh-metalfx-denoised.md|
|Single ~110-156 ms TITLE lock, 12.5k draws CPU wall, >1,000 tiny CBs, or 1.7M/s DirectStorage spin-poll|pat-pe-core-qos-affinity, pat-evict-offlock-reaper, pat-neonframes-stutter-16gb, pat-wine-sysmmap-inline, pat-mullion-spec-bg, pat-arm64-neon-helpers, hyp-descriptor-lock-shatter, hyp-gpu-guest-descriptors, hyp-arm64-fpcr-ah-aot, bn-native-title-lock, bn-native-dstorage-spin, bn-ft-metalvi-cbs, bn-shared-metal4-cbs-indirect, trap-libcpp-atomic-wait, trap-wine-qos-eperm-spin, dead-present-thread-memwalk, dead-eyeball-timestep-rcpps, dead-inline-ntc-uma-scatter, guest-heapl-page-churn, pat-shared-tdp-passive-sync, trap-x18-tso-sptm-darwin, hyp-post-rosetta-hwtso-twotrack, dead-pause-wfe-aio-amx, pat-cpu-offlock-pace-remirror, dead-skip-pso-draws-and-heap-unwatch | Guide: /playbook/guides/cpu-wall-hle-offloads.md|
|High GPU ms from uncompressed RTs, global barriers / 1 vs 2 queues, or sparse ExecuteIndirect|pat-minimal-tex-usage, pat-mullion-tbdr-passes, pat-icb-indirect, pat-serial-compute-direct, pat-cfg-uav-bvhbox-zero-loss, bn-shared-tbdr-hdr-retina, dead-serial-compute-blanket, dead-linear-rt-aliasing, dead-global-fragment-fence, trap-open-encoder-sigabrt, trap-memoryless-zeros-views, pat-apple-gpu-codegen-hygiene, pat-darwin-jit-audiowi-mtl4, pat-sharedevent-cb-indirect-fence | Guide: /playbook/guides/tbdr-pass-fusion.md|
|Emulated f16 compute bottleneck, scalar bounds-check MSL bloat, or >16 sampler shader refusals|pat-native-f16-mvk, pat-cfg-uav-bvhbox-zero-loss, bn-shared-samplers-mesh, bn-ft-ps5-mvk-kk, err-scalar-robust-buffer, err-split-join-descriptor, err-typed-uint-null-views, dead-float-emu-plain-m1, dead-pc-micro-passes-d3dmetal, dead-inline-ntc-uma-scatter, pat-cold-msl40-builtins, err-msl41-bloat-clt-matmul, err-simd-shuffle-oob-inf-cull, err-apple9-atomics-bfloat-fastmath, hyp-direct-air-and-nax-frontier, trap-unix-watch-vgpr-cap, pat-native-64bit-atomics-msl-cap, err-med3-nan-fptoi-pgo | Guide: /playbook/guides/shaders-air-agx.md|
|M4 Pro/Max mesh XPC crashes, M1/M2 1,024-group mesh cap, or high-register compute zeros|pat-mesh-link-32k, pat-merge-indirect-mesh, bn-shared-samplers-mesh, err-kk-wa19-spill, pat-native-64bit-atomics-msl-cap, err-med3-nan-fptoi-pgo | Guide: /playbook/guides/shaders-air-agx.md|
|1-px shifted/corrupt BC7 textures, slow BCPack decode, or 25k-28k/s clzero/monitorx traps|pat-bcpack-bc7-shift, pat-bcpack-tables, pat-console-insn-prepatch, bn-ft-watch-bcpack, pat-directstorage-pread, pat-neonframes-stutter-16gb | Guide: /playbook/guides/darwin-io-tdp-runtime.md|
|HDR10 PQ 22 ms compositor lag, DRS MetalFX stalls, black/flat 3D worlds, or dropped depth/DoF|pat-hdr-edr-compose, pat-mullion-tbdr-passes, pat-depth-blit-readback, pat-chip-msc-flags, pat-wave64-halves, bn-shared-tbdr-hdr-retina, trap-metalfx-first-frame, dead-heldwork-texback-pair, dead-display-sync-off, trap-fg-3drawable-nullcbv, pat-hwrt-tlas-fast-intersect | Guide: /playbook/guides/rt-bvh-metalfx-denoised.md|
|>40 GB session leaks, 10.6 s hold_list stalls, or poisoned/colliding MTLBinaryArchive shards|pat-evict-offlock-reaper, pat-mullion-spec-bg, bn-native-leaks-cold-pso, trap-autoreleasepool, trap-hold-release-heap-blowup, trap-vertex-archive, trap-usb-archive, trap-archive-key-collision, trap-archive-usage-lmdb, trap-metal-profiling-distortion, guest-placed-view-padding, guest-recset-16bit-overflow|
|Post-Rosetta (macOS 28) ARM64 AOT, Hardware TSO, x18 TEB wipe, or 4 KiB guard-page aliasing|hyp-post-rosetta-hwtso-twotrack, pat-arm64-neon-helpers, trap-x18-tso-sptm-darwin, dead-tso-arm-dualview-macos, dead-bolt-macho-ghccc-spill | Guide: /playbook/guides/aot-hw-tso-post-rosetta.md|

## Deep Architectural Blueprints (Fetch On Demand)

|Blueprint|Priority|Raw .md URL|
|:--|:--|:--|
|**Zero-Copy Guest Physical Memory, Residency & UMA Budgets (v1.4)**|Critical · #1|/playbook/guides/mach-vm-uma.md|
|**Wave64->Wave32, MSC/AIR Codegen, RT/BVH & AGX Errata (v1.4)**|Critical · #2|/playbook/guides/shaders-air-agx.md|
|**Persistent Console BVH Mirroring, HW RT & MetalFX Reconstruction (v1.3)**|Critical · #3|/playbook/guides/rt-bvh-metalfx-denoised.md|
|**Breaking the CPU Wall: Lock-Free Recording, GPU Descriptors & HLE (v1.3)**|Critical · #4|/playbook/guides/cpu-wall-hle-offloads.md|
|**TBDR Pass Fusion, Indirect Splits, Tile Limits & Compression (v1.4)**|High · #5|/playbook/guides/tbdr-pass-fusion.md|
|**Darwin DirectStorage, Presentation, Fault Recovery & Shared-TDP (v1.4)**|High · #6|/playbook/guides/darwin-io-tdp-runtime.md|
|**Post-Rosetta (macOS 28) Static AOT, HW TSO, Patching & ABI (v1.3)**|Strategic · #7|/playbook/guides/aot-hw-tso-post-rosetta.md|

## Agent Quick-Start Protocol

1. Apply Tier 0/1 wins first (pat-residency-cliff, pat-bvh-lanes, pat-minimal-tex-usage, pat-native-f16-mvk, pat-icb-indirect, pat-watch-compaction, pat-bcpack-bc7-shift, pat-console-insn-prepatch).
2. NEVER treat hypotheses[] (pc_verified_mac_untested / hypothesis) as Mac-verified without running validation_test_1h on Apple Silicon.
3. Benchmark warm A/B/B/A native FPS with ZERO Frame Gen (no MVFG) on settled 5 s T0 windows (pipeline_wait == 0.00, gpu_errors == 0) BEFORE the ~30-40 s idle-cinematic camera transition (ForjaVI #16; keep fixed-camera loops separate) and NEVER eyeball FPS when VICTORY_TIME_STEP_MAX=0.25 is active: freeze commit, macOS build, READ_ONLY archive, px, RT mode, foreground; log p50/p95/p99, GPU/CPU ms, MHz, wired RAM.
4. Enforce do_not_combine_with & requires edges (never mix pat-serial-compute-direct + dead-serial-compute-blanket, pat-depth-blit-readback + dead-heldwork-texback-pair, or pat-evict-offlock-reaper + dead-blind-eviction-quotas).
5. Check routing_table, traps[], compiler_errata[], guest_quirks[], and dead_ends[] before debugging hangs, slow modes, leaks, or shader errors.

## 1. Verified Apple Silicon Patterns (38)

### Tier 0 — Critical Cliffs, Crashes, Parity & 2-4x Wins

#### pat-residency-cliff — Cooperative VRAM clamp (16 GB / Series X) + per-CB residency + 24 GB live texture/RT cuts [Mac-Ver|Low-Med|M1-M6|ARM64/Hybrid/D3DMetal/Mullion/MVK/KK] | wrap_slice, recommendedMaxWorkingSetSize, useResidencySet:
- Impact: 3.4x fewer Wire/Unwire, +6.3% FPS (#811); WinMac d217a8a: M4 16 GB 100-140->5.3 ms MTLResidencySet,
- Mech: Clamp <=80-85% recommendedMaxWorkingSetSize; per-CB useResidencySet: (<=32/CB) or detached set; 32 MiB pager + 250 ms keepalive
- Caveats: Residency fails >13.7-17 GiB on 24 GB; avoid single-mip linear textures (BareMetalVI #500)
- DNC: dead-skip-compute-async-residency (ASYNC_RESIDENCY causes title exits & breaks ordering.)
- Src: WinMac d217a8a & AmericasLauncher #2; srt54558 #66 / #91; BareMetalVI #811 / #1018 / #500; MoltenVK #2890 / nxnative #2715 | Rel: bn-shared-residency-cliff, bn-native-start-slow, trap-residency-queue | Guide: /playbook/guides/mach-vm-uma.md
#### pat-bvh-lanes — Guarded bvh_lanes RT traversal (+40% indoor RT FPS) [Mac-Ver|Low|M1-M6|ARM64/Hybrid/D3D12] | bvh_lanes, bvh_box, bvh_triangle
- Impact: -16-18 ms GPU (+40% indoor RT: 16.2-17.4->22.9-24.1 FPS M4 Max; 371/371 tests).
- Mech: Guard node_dwords (ty < 6), branch is_box/is_tri vs dual eval; pair w/ #53 nonzero AS SRV binding (0->34,906 hits).
- Caveats: SW BVH path; pair w/ #68/#53 shadow MTLAccelerationStructure.
- Src: MacBox GDK #53 (bvh.rs L223-256) | Rel: bn-shared-wave64-hwrt-ir, pat-rt-descriptor-remirror
#### pat-minimal-tex-usage — Minimal MTLTextureUsage + lazy pre-bind blit upgrade (TBDR) [Mac-Ver|Low-Med|M1-M6|ARM64/Hybrid/MVK/KK] | MTLTextureUsageShaderRead, MTLTextureUsageRenderTarget, MTLTextureUsageShaderWrite
- Impact: +18-41% FPS M3 Pro 18 GB (28.5->40.2 FPS 1440p); ~102->120 FPS M4 Max (3-9 upgrades, 14-35 MB).
- Mech: Strip unused ShaderWrite/RenderTarget MTLTextureUsage flags to unlock TBDR lossless compression; upgrade pre-bind. See tbdr-pass-fusion.
- Caveats: Post-bind upgrade corrupts mips; M1-M4 lose RT compression w/ ShaderWrite
- DNC: dead-linear-rt-aliasing (Linear pool RT views disable TBDR tiling and lossless compression (4.0 -> 1.5 FPS).)
- Src: Bloodborne Mac PR #33 (4fcca1d); Apple Tech Talk 111431 (TBDR Compression) | Rel: bn-shared-tbdr-hdr-retina, dead-linear-rt-aliasing | Guide: /playbook/guides/tbdr-pass-fusion.md
#### pat-native-f16-mvk — Native Metal half/f16 on MoltenVK + static round16 RNE/RTZ & half_shift R11G11B10 unpack [Mac-Ver|Low|M1-M6|MVK/KK/ARM64/Hybrid] | shaderDenormPreserveFloat16, fma(a, b, -0), round16
- Impact: f16 98->27 ms (3.6x), median frame 173->87 ms (2.0x) M5 Pro (#234, 352/376); kills 1.4M-word SPIR-V bloat.
- Mech: Native Metal half (~16M inputs denormal-safe on M5 Pro) via fma(a,b,-0); pair w/ larp round16 RNE/RTZ + half_shift R11G11B10.
- Caveats: Verify M1-M4 half-denormals first; sync round16 RTZ/RNE.
- Src: AnyPS5-ARM PR #234 (M5 Pro native f16); larpcity/larp (round16 & half_shift) | Rel: bn-shared-wave64-hwrt-ir, bn-ft-ps5-mvk-kk
#### pat-icb-indirect — Pooled Metal ICB (16,384 cmds) for sparse ExecuteIndirect [Mac-Ver|Medium|M3,M4,M5,M6|MVK/KK/ARM64/Hybrid/D3DMetal/Mullion] | MTLIndirectCommandBuffer, supportIndirectCommandBuffers, ExecuteIndirect
- Impact: BeamNG M5 Max 10.97->23.4->30-34 FPS; Enshrouded M5 Pro ~17->60.7 FPS (1% low 53).
- Mech: Pool 16,384-cmd MTLIndirectCommandBuffer with range-bounded executeCommandsInBuffer: & GPU compute reset. See tbdr-pass-fusion.
- Caveats: Slower >25-42% active; check index OOB; Apple7/8 lack Mesh ICB.
- DNC: dead-dense-icb-4gb-arena (Metal ICB regresses FPS below direct draws once >25-42% of indirect slots actually draw.)
- Src: MoltenVK PR #2898 (Pooled 16,384-cmd ICB); MoltenVK PR #2897 (Batched counter conversion); athei/mach9 #61 (Sparse ICB active threshold) | Rel: bn-shared-metal4-cbs-indirect, dead-dense-icb-4gb-arena
#### pat-watch-compaction — MACBOX_NMT_PAGES=1 + watch.rs alias leak fix & pool partitioning [Mac-Ver|Low-Med|M1-M6|ARM64/Hybrid] | MACBOX_NMT_PAGES=1, watch.rs, Tracked::drop*
- Impact: Fixes 1-3 FPS freezes & 5->309 ms lock growth; AnyPS5-ARM #254 skips ~90% of ~4 ns/page scans; BareMetalVI #1017 -13.5 ms/f M1 CPU
- Mech: MACBOX_NMT_PAGES=1 + Tracked::drop* fix; per-pool guards + write-seq coalesce (nxnative #2507)
- Caveats: Separate watch.rs CPU leaks from residency GPU start gaps (#58)
- DNC: dead-upload-budget-24 (UPLOAD_BUDGET_MB=24 + NMT_PAGES=1 dropped FPS to 7.6 & corrupted textures.)
- Src: MacBox GDK #58 / #19; AnyPS5-ARM #254; BareMetalVI #1017 / #1019 | Rel: bn-ft-watch-bcpack, bn-shared-aliased-uma, dead-upload-budget-24 | Guide: /playbook/guides/mach-vm-uma.md
#### pat-bcpack-bc7-shift — Fix 1-pixel BC7 dictionary index shift in VIctory-derived bcpack.rs decoders [Guest|Very Low|M1-M6|ARM64/Hybrid/D3D12/MVK/KK] | bcpack.rs, BCPack BC7, cache_identity_hash
- Impact: Fixes 1-px BC7 dictionary index misalignment & block corruption in VIctory-derived bcpack.rs.
- Mech: Drop stray u16 skip after bits bytes in bcpack.rs, read all 32 i16 index words, & bump BCPack cache identity hash.
- Caveats: Bump persistent BCPack cache key simultaneously.
- Src: larpcity/larp (bcpack.rs) | Rel: pat-bcpack-tables, bn-ft-watch-bcpack
#### pat-console-insn-prepatch — Static instruction-boundary pre-patching for monitorx/mwaitx/clzero/clwb (eliminates 25k-28k/s traps) [Guest|Low-Med|M1-M6|Hybrid/D3D12/ARM64] | console_insn.rs, monitorx, mwaitx
- Impact: Stops 25k-28k/s monitorx/mwaitx/clzero/clwb traps w/o corrupting immediates, guest SIMD, or 128B lines.
- Mech: Decode executable sections from instruction boundaries at load/AOT (no runtime SMC; avoids #77 vextracti128 overwrite): Rosetta 2 pre-patches
- Caveats: NEVER use ARM64 dc zva (zeros 128B vs 64B clzero); NEVER clobber guest v0/xmm0.
- Src: larpcity/larp (console_insn.rs); MacBox GDK #77 (instruction-aligned patching) | Rel: err-indirect-mesh-clamp, bn-native-dstorage-spin
#### pat-merge-indirect-mesh — Indirect mesh draw run-merging (VICTORY_MERGE_DRAWS=1) + 3x XPC compiler retry [Mac-Ver|Medium|M1-M6|Hybrid/ARM64] | VICTORY_MERGE_DRAWS=1, merge_runs, t254
- Impact: Cuts indirect mesh draws 3.5-4x (~4,450->1,270/f) & M1 Max +11-13% FPS (10.57->11.90 day); 4,600 empty draws 19.65->0.66 ms.
- Mech: MERGE_INDIRECT_DRAWS=1 merges <=64 adjacent same-PSO indirects via arg buffers + baseInstance/index; clamp mesh threadgroups <=65,535
- Caveats: Biggest on Apple7/8 (~4.3-4.55 us/draw); ~2/250 variants crash XPC compiler (must fall back to
- Src: ForjaVI #14 (Animacustoms, M1 Max 32 GB) | Rel: lim-indirect-mesh-icb, lim-mesh-threadgroups, pat-mesh-link-32k
#### pat-mullion-tbdr-passes — TBDR pass preservation (HoistedCopy prelude, RT/DSV pooling, Discard->DontCare) & Apple10+ typeless compression [Mac-Ver|Medium|M1-M6|D3DMetal/Mullion/ARM64/Hybrid] | HoistedCopy, MULLION_D3D11_RENAME_COPIES, MULLION_D3D11_TEXTURE_POOL
- Impact: M6: HoistedCopy 6.8x, rename 147x, RT/DSV pool 8.8x, Apple10+ typeless 0.29->0.19 ms
- Mech: Hoist prelude copies & rename buffers; pool >=256 KiB RTs/DSVs; DontCare actions; Apple10+ deferFormatView/MakeTwins
- Caveats: #538 208 B/draw binding OOMs 1 GiB arena at 64k draws on M1 Pro
- Src: dttdrv/mullion (#512/#514/#515, M6 / Metal 4) | Rel: pat-minimal-tex-usage, bn-shared-tbdr-hdr-retina, dead-linear-rt-aliasing | Guide: /playbook/guides/tbdr-pass-fusion.md
#### pat-directstorage-pread — macOS DirectStorage: 4-8 thread F_NOCACHE pread directly into [MTLBuffer contents] [Mac-Adj|Low-Med|M1-M6|ARM64/Hybrid/D3DMetal/Mullion] | F_NOCACHE, pread, MTLResourceStorageModeShared
- Impact: M1 Max 8 TB SSD (adjacent LLM/SSD study): 6.60-6.66 GB/s (random==seq QD>=4) vs 0.66 GB/s cold mmap & 2.0 GB/s cold GPU bytesNoCopy
- Mech: Use F_NOCACHE pread() (up to 6.6 GB/s) on NVMe + bounded Rayon/GCD BCPack workers on QOS_CLASS_UTILITY; avoid mmap page-fault storms.
- Caveats: Measured on adjacent SSD/LLM workloads (A/B worker count on 4-6 P-core Macs).
- Src: gavamedia/deltafin (appleHw.md / colibriMetal.md) | Rel: pat-bcpack-tables, pat-residency-cliff, trap-madvise-darwin | Guide: /playbook/guides/darwin-io-tdp-runtime.md
#### pat-shared-tdp-passive-sync — Shared-TDP passive waits (os_sync_wait_on_address / WINEMSYNC) + PAUSE->YIELD + 0 us GPU waits [Mac-Adj|Low-Med|M1-M6|ARM64/Hybrid/D3DMetal/Mullion] | os_sync_wait_on_address, os_unfair_lock, WINEMSYNC=1
- Impact: M5 Max: killing 97% CPU spin cut GPU time 223->85 s (+52%); YIELD cuts >150 ms hitches 5x vs WFE
- Mech: Use macOS 14.4+ os_sync_wait_on_address / os_unfair_lock & WINEMSYNC=1; x86 PAUSE->YIELD
- Caveats: Adjacent-stack measurements; evaluate on hot-device p99 tail latency, never mean FPS alone.
- Src: gavamedia/deltafin (colibriMetal.md / ds4Metal.md); playportdev/playport (0157/0162/0163) | Rel: bn-native-dstorage-spin, pat-pe-core-qos-affinity, trap-libcpp-atomic-wait | Guide: /playbook/guides/darwin-io-tdp-runtime.md
#### pat-dual-residency-mimalloc-mlock — Dual MTLResidencySet + mimalloc Wine decommit + gpu_written eviction + headroom-capped mlock [Mac-Ver|Med|M1-M6|Hybrid/ARM64] | MTLResidencySet, MIMALLOC_PURGE_DECOMMITS=1, gpu_written
- Impact: Stops 24 GB M4 Pro stutter & cold Untagged GBs; 19-22 FPS driving / 21-24 on foot (27 peak, ~14.5 GB, 0 crashes, FG off).
- Mech: 2nd MTLResidencySet for transient wraps/standalone textures (#98); mimalloc v3 PURGE_DELAY=0, PURGE_DECOMMITS=1,
- Caveats: Tradeoff vs dead-dedicated-tex-vs-heap; never exceed wire headroom on 16 GB.
- Src: MacBox GDK #98; srt54558 f0118a9/b380877/332cf60 | Rel: pat-residency-cliff, pat-evict-offlock-reaper, trap-residency-queue | Guide: /playbook/guides/mach-vm-uma.md
#### pat-hwrt-tlas-fast-intersect — HW RayQuery TLAS PreferFastIntersection + 80 B batched BVH stride (beats SW BVH4) [Mac-Ver|Medium|M3,M4,M5,M6|Hybrid/ARM64/D3DMetal/Mullion] | PreferFastIntersection, PreferFastBuild, 80-byte batched BVH
- Impact: M4 10c Apple9 (#153): switching TLAS from PreferFastBuild (+25.5 ms trap) to PreferFastIntersection (macOS 26+) / UsageNone (macOS 15)
- Mech: Set TLAS usage to MTLAccelerationStructureUsagePreferFastIntersection (macOS 26+) or UsageNone (macOS 15); read 80-byte batched BVH stride
- Caveats: Never set FORCE_NON_OPAQUE (0x2) on opaque meshes: intersection_query::next() disables Apple9+
- Src: srt54558 #153/#163; dttdrv/mullion #513 | Rel: pat-bvh-lanes, pat-rt-descriptor-remirror, bn-shared-wave64-hwrt-ir | Guide: /playbook/guides/rt-bvh-metalfx-denoised.md

### Tier 1 — High-ROI Perf, Memory & Correctness

#### pat-serial-compute-direct — Selective indirect-compute overlap (MACBOX_METAL_SERIAL_COMPUTE=direct) [Mac-Ver|Low-Med|M1-M6|Hybrid/ARM64] | `MACBOX_METAL_SERIAL_COMPUTE=direct`
- Impact: 0xjohnnydev #83 (=direct): GPU-bound FPS 18.9-21.0->22.8-23.8; M4 Pro #39: 49.0->42.3-42.7 ms GPU; ForjaVI #13 +12% M1 Max w/ =0.
- Mech: Barrier direct dispatches, overlap indirect compute until explicit barrier (MACBOX_METAL_SERIAL_COMPUTE=direct, #83)
- Caveats: Never blanket-set =0 (ChrisKader confirmed all-white M5 output & M2 Pro 8.8->7.1 FPS
- DNC: dead-serial-compute-blanket (Unguarded MACBOX_METAL_SERIAL_COMPUTE=0 turns M5 frames all-white and regresses M2 Pro (8.8 -> 7.1 FPS).)
- Src: MacBox GDK #83; MacBox GDK #39; ForjaVI #13 (+12% M1 Max w/ =0) | Rel: dead-serial-compute-blanket, bn-shared-wave64-hwrt-ir, pat-sharedevent-cb-indirect-fence
#### pat-hdr-edr-compose — Single-pass two-plane HDR10 PQ + premultiplied UI -> linear FP16 BT.2020 EDR blit + per-size DRS MV pool [Mac-Ver|Low|M1-M6|ARM64/Hybrid/MVK/KK] | MVK_HDR_LINEAR=1, planes.rs, hdr.rs
- Impact: HDR compositor p99 22->6-8 ms (MVK_HDR_LINEAR=1); per-size MV pool lifts DRS 20-47->57.9 FPS (#160).
- Mech: Set CAMetalLayer EDR + linear 16f/PQ swapchain matching display headroom; avoid 22 ms software PQ tone-map blits in compositor.
- Caveats: Disable HDR on SDR displays (#951/#993); tag SDR layer kCGColorSpaceSRGB.
- Src: Bloodborne Mac PR #160 (per-size DRS MV pool); nivogli/MoltenVK (MVK_HDR_LINEAR=1); larpcity/larp (planes.rs & hdr.rs) | Rel: bn-shared-tbdr-hdr-retina, trap-depth-mtlheap, trap-hdr-pq-compositor
#### pat-retina-metalfx — Ad-hoc Wine loader signing + decoupled Retina 2x cap + 120 Hz ProMotion link [Mac-Ver|Very Low|M1-M6|Hybrid/ARM64/D3DMetal/Mullion] | codesign --force --sign -, MTLFXTemporalScaler, CAMetalLayer.contentsScale
- Impact: Wine loader+preloader ad-hoc sign fixes spatial fallback (WinMac #3, CS_VALID=1) & 93m+26m 4K DXR 1.1 on M4 Max (larp-macos #20/#21)
- Mech: Ad-hoc sign Wine loader + wine-preloader (CS_VALID=1); disable MetalFX auto-exposure on pre-exposed HDR
- Caveats: colorProcessingMode is spatial-only; macOS 26.6 MTL4FX silent no-op (FB146436460/741)
- Src: MacBox #29 / #44 & WinMac 3dda229; larp-macos #20 / #21 & srt#74/#96; Apple MetalFX Docs & WWDC26-356 | Rel: bn-shared-tbdr-hdr-retina, pat-hdr-edr-compose, pat-residency-cliff
#### pat-bcpack-tables — Cache-local BCPack BC7 decode tables (2.45x) + zero-staging read bypass [Mac-Ver|Low-Med|M1-M6|ARM64/Hybrid/D3D12] | bcpack_throughput, zero-staging bypass
- Impact: BC7 decode 48.5->77.8->119.0 MB/s M5 Max (2.45x); #57 unblocks zero-staging reads (22/22 tests).
- Mech: Optimize BC7 decode-table cache locality + optional 2nd worker (#55); let zero-staging DirectStorage reads bypass scratch-blocked items
- Caveats: Test single-thread first on 4-6 P-core Macs.
- Src: MacBox GDK #55 (2444d73 BC7 tables); MacBox GDK #57 (5b18c9f zero-staging bypass) | Rel: pat-bcpack-bc7-shift, bn-ft-watch-bcpack, pat-pe-core-qos-affinity
#### pat-evict-offlock-reaper — 60s placed-texture eviction + off-lock PSO compile + 64 MiB UTILITY reaper [Mac-Ver|Low-Med|M1-M6|ARM64/Hybrid] | HOLD_RELEASE=1, QOS_CLASS_UTILITY, @autoreleasepool
- Impact: Caps wired ~25-27 GB (vs >40 GB OOM); cold PSO lock 2.9 s->23 ms; 2h15m leak-free.
- Mech: 60s placed eviction + off-lock PSOs + 64 MiB UTILITY @autoreleasepool reaper (>=32-view burst, 5s sweep) & Store::trim 128..512 MiB
- Caveats: Never evict bindless (#8) or subsumed spans (#84); archive fragment PSOs serially (#44)
- DNC: dead-blind-eviction-quotas (Blind quotas evict live bindless textures (#8) or subsumed spans (#84).); dead-skip-compute-async-residency (Short compute skip budgets corrupt DoF/foliage across frames (#47).)
- Src: MetalVI PR #27 (06d7678 60s eviction); ForjaVI (HOLD_RELEASE=1); larpcity/larp (host.rs bounded reaper); StrongMetal | Rel: dead-blind-eviction-quotas, bn-native-leaks-cold-pso, trap-autoreleasepool
#### pat-pe-core-qos-affinity — Apple Silicon P/E-core auto-budgeting & SetThreadGroupAffinity -> Darwin QoS mapping [Mac-Ver|Low|M1-M6|ARM64/Hybrid/D3D12/MVK/KK] | TASK_OVERRIDE_QOS_POLICY, LATENCY_QOS_TIER_0, THROUGHPUT_QOS_TIER_0
- Impact: P-cluster 1800->3587-4117 MHz (M4 Max 36 GB): enc_cpu 21->5.85 ms (-72%), detile 5.95->1-2 ms (0xjohnny#123)
- Mech: GPU waits pin P-clusters at ~1800 MHz. Call task_policy_set(mach_task_self(), TASK_OVERRIDE_QOS_POLICY) w/ LATENCY_QOS_TIER_0 (no root) + App
- Caveats: IOPMAssertion fails CLPC; >P-cores spikes <5 FPS 0%->11%
- DNC: dead-high-priority-oversub (Promoting more high-priority threads than P-core count oversubscribes P-cores.)
- Src: 0xjohnny #123 & XNU osfmk/kern/task_policy.c; WinMac d217a8a & MetalX 8d83d80; larpcity/larp (cpus.rs & placement.rs) | Rel: bn-native-dstorage-spin, dead-high-priority-oversub, pat-mach-audio-xma | Guide: /playbook/guides/darwin-io-tdp-runtime.md
#### pat-depth-blit-readback — Depth32Float_Stencil8 <-> Depth32Float temp-buffer blit + writer-ticket GPU readback [Mac-Ver|Low|M1-M6|ARM64/Hybrid] | Depth32Float_Stencil8, Depth32Float, MACBOX_TEXTURE_BACK=1
- Impact: 7,566->0 dropped depth copies (#42); writer-ticket skips Finish() on 93% readbacks, long frames 119->78 (#59).
- Mech: Use blit depth->R32F copy or sample-only depth views instead of CPU readbacks or forcing writable depth copies.
- Caveats: @autoreleasepool readbacks; +inf UINT32 clears -> 0xffffffff (fix/MB-035, 85/85).
- DNC: dead-heldwork-texback-pair (Combining MacBox #40 1 ms held-work poll/trap rewrite with MACBOX_TEXTURE_BACK=1 halves FPS (9-14 -> 5-8) or causes 3-6 s GPU idle gaps.)
- Src: MacBox GDK #42; Bloodborne Mac PR #59; larpcity/larp (barriers.rs) | Rel: dead-heldwork-texback-pair, trap-autoreleasepool, trap-m3pro-depth-oom
#### pat-wave64-halves — MACBOX_HALVES_ORDER=1 cross-half Wave64 UAV ordering + 4-op Apple-denormal FMin/FMax [Mac-Ver|Low-Med|M1-M6|Hybrid/ARM64] | MACBOX_HALVES_ORDER=1, FMin/FMax
- Impact: Fixes Wave64 half-wave races; 4-op FMin/FMax eliminates NaN/0 flips; WinMac #5 Wave64 lane-pairing 2.6-2.9x faster on Apple10 M5 Pro
- Mech: MACBOX_HALVES_ORDER=1 + 4-op Apple-denormal FMin/FMax; Wave64 lane-pairing (2 console lanes/thread) on Apple9+ Dynamic Caching via
- Caveats: Lane-pairing doubles GPR pressure (Apple7/8 static cliff, pixel shaders excluded)
- Src: MacBox GDK #80 / #81; AnyPS5-ARM #247 (MoltenVK 1.4.2); ZverDVD 267589a & srt#69 | Rel: bn-shared-wave64-hwrt-ir, pat-serial-compute-direct
#### pat-rt-descriptor-remirror — Event-driven missed_va descriptor re-mirroring (clears night RT green tint) [Mac-Ver|Low|M3,M4,M5,M6|Hybrid/ARM64] | missed_va, MTLAccelerationStructure
- Impact: Clears MacBox #67 night RT green tint on M5 24 GB & M4 Max w/o scans.
- Mech: Re-mirror shadowed RT descriptors lazily on missed_va events (#71).
- Caveats: Pair w/ #53/#68 nonzero SRV binding & batched BVH invalidation.
- Src: MacBox GDK #71; MacBox GDK #67 (night RT green tint) | Rel: pat-bvh-lanes, bn-shared-wave64-hwrt-ir
#### pat-mesh-link-32k — Raise mesh-pixel link threshold to Metal's real 32 KiB cap (MACBOX_LINK_MESH_OVER=32768) [Mac-Ver|Very Low|M3,M4,M5,M6|Hybrid/ARM64/D3D12] | MACBOX_LINK_MESH_OVER=32768, LARP_MESH_EXACT=1
- Impact: Drops Apple 9 mesh XPC crashes 2->0; larp-macos 195ec66e (#20) eliminates all remaining >32 KiB mesh+pixel refusals (clearing black
- Mech: MACBOX_LINK_MESH_OVER=32768 (Metal 32 KiB limit) splits 24-32 KiB pairs; larp-macos 195ec66e prunes idle clip distances and unread pixel-shader
- Caveats: Re-verify M4 Pro 20c (#41); keep attr compaction (MetalVI 24/24) & dynamic outputs (3r1 #38)
- Src: MacBox GDK #41; larp-macos 195ec66e (#20) | Rel: bn-shared-samplers-mesh
#### pat-chip-msc-flags — Exact MSC 3.0/4.0 IRCompatibilityFlags (omit 0x100 across Apple 7-11) & Apple 9-11 matrix [Mac-Ver|Very Low|M1-M6|Hybrid/ARM64] | IRCompatibilityFlagBoundsCheck (0x01), IRCompatibilityFlagForceTextureArray (0x100), DisableNanInfOptimization
- Impact: Fixes black/flat 3D on Apple7 (MacBox #75) & Apple9 (srt#78 fixes 760k dropped indirects); WinMac PR #1 fixes KK_WORKAROUND_14 NaN.
- Mech: MSC 3.0/4.0: omit 0x100 (ForceTextureArray) across Apple7-11 for non-array views; 0x01 skips root SRV/UAV GPUVAs; MSC 4.0 --fast-ir nan
- Caveats: Do not confuse MSC IRCompatibilityFlags with textual MSL MTLMathModeSafe.
- Src: srt54558 #78 (--fast-ir nan); WinMac PR #1 (bad2a2f); MacBox #16/#75 & Apple DTS 901525022 | Rel: bn-shared-wave64-hwrt-ir
#### pat-wine-sysmmap-inline — Direct SYS_mmap + mach_vm_remap physical bypass, VICTORY_VIEW_INLINE=all & CONCURRENT_RUN=256 [Mac-Ver|Medium|M1-M6|Hybrid] | SYS_mmap, mach_vm_remap, VICTORY_VIEW_INLINE=all
- Impact: Wineserver CPU ~88%->~1% (30 FPS M5 Pro 64 GB); VIEW_INLINE=all 10.9->21.8 FPS; CONCURRENT_RUN=256 10th-pct 15.5->22.2 FPS
- Mech: Inline Mach/Darwin mmap & write-watch checks in unixlib instead of Wine ntdll RPC roundtrips; batch guard-page updates.
- Caveats: SYS_mmap bypass is Hybrid Wine only; never replace CONCURRENT_RUN=256 with blanket
- DNC: dead-serial-compute-blanket (Blanket SERIAL_COMPUTE=0 regresses M2 Pro and turns M5 white; use CONCURRENT_RUN=256 or selective =direct instead.)
- Src: ForjaVI / ApplePickerVI (ac5a1c7cd, 886cf39c3, 8151e9ca7, e8b44f46e) | Rel: pat-watch-compaction, pat-serial-compute-direct, bn-ft-watch-bcpack
#### pat-mullion-spec-bg — Root-constant pixel specialization on QOS_CLASS_BACKGROUND queue + 0.7x pressure governor & pipeline replay [Mac-Ver|Medium|M1-M6|D3DMetal/Mullion/ARM64/Hybrid] | MULLION_SPECIALIZE, MULLION_PIPELINE_REPLAY, MULLION_PRESSURE_GOVERNOR
- Impact: p99 82->36 ms (>33 ms frames 1/0.6 s->1/1.4 s); worst hitch 1,937->933 ms; 9,793 PSOs replay in 1.9 s warm.
- Mech: Specialize 256x-drawn PS (<=64 root vals, cap 512) on 1 QOS_CLASS_BACKGROUND thread drained only when main compile queue is empty
- Caveats: Never share background specializations with foreground PSO queue (6.9 s stalls)
- Src: dttdrv/mullion (f05611337, dc47f0ed6, c5997d83c, d13cdf43c, 9e20690c0) | Rel: pat-evict-offlock-reaper, bn-native-leaks-cold-pso, hyp-pso-warm-cullfirst
#### pat-arm64-neon-helpers — Bit-exact ARM64 NEON AOT vector helpers + safe early-depth + lockstep barrier cut [Mac-Ver|Medium|M1-M6|ARM64] | BAREMETAL_LIFT_NEON_HELPERS, vqtbl1q_u8, FORCE_EARLY_DEPTH_STENCIL
- Impact: Bit-exact NEON default-on; shader_opt bit 8192 cuts barriers -35% & UAV fences -63%; #889 dedups page-table MTLBuffers
- Mech: Inline NEON w/ vceqq+vminvq_u32 NaN gate -> scalar fallback; FORCE_EARLY_DEPTH_STENCIL only w/ DEPTH_BEFORE_SHADER & no depth/coverage/ROV export
- Caveats: Keep rcpps/rsqrtps scalar (0 gain); exclude SV_Coverage/ROV shaders from early depth.
- Src: BareMetalVI (36930a809, #894/#912, #889, #53, #901, #907, #874) | Rel: bn-native-title-lock, bn-shared-wave64-hwrt-ir, dead-eyeball-timestep-rcpps | Guide: /playbook/guides/aot-hw-tso-post-rosetta.md
#### pat-cold-msl40-builtins — Cold MSL frontend pack (MSL 4.0 + __metal_* builtins + no zero-init + bipolar unroll + vec4 bounds) [Mac-Adj|Medium|M1-M6|MVK/KK/D3DMetal/Mullion] | MTLLanguageVersion4_0, __metal_texture_2d_t, unroll_count(16)
- Impact: playport (OS 27): MSL 4.0 2.0-2.6x faster than 4.1; __metal_* 116->34 ms; no zero-init 748->474 ms; M1 Max unroll(16) 4.0->9.07 TF
- Mech: Emit MSL 4.0 builtins (__metal_*, metal_matrix/simdg_reduce), skip zero-init, cap huge constants, compile off render thread w/ archive prewarm.
- Caveats: Applies ONLY to SPIR-V/NIR->MSL (MVK/KK/PS5), NOT DXIL->AIR ports.
- Src: playportdev/playport (0139/0159/0186); athei/mach9 #62 (45f552a) | Rel: err-scalar-robust-buffer, bn-ft-ps5-mvk-kk, bn-native-leaks-cold-pso | Guide: /playbook/guides/shaders-air-agx.md
#### pat-apple-gpu-codegen-hygiene — Apple GPU codegen hygiene (16B TG pad, no DIV32/1-thread kernels, <=104 regs & <=16 float8x8) [Mac-Adj|Low-Med|M1-M6|ARM64/Hybrid/D3DMetal/Mullion/MVK/KK] | TG pad 16B, simd_shuffle, agx_pressure_schedule
- Impact: M4 Pro: TG stride 16/32/64 3.0-5.35x slower; DIV32/MOD32 50x slower than FMA; >16 float8x8 hits 15x spill cliff (5.4->0.36 TF)
- Mech: Pad TG arrays +16 B/row & use simd_shuffle (256 B/cycle); strength-reduce INT32 / and %; ban 1-thread GPU helpers
- Caveats: M1 104-reg step is Apple7-specific; verify spill counters on M3-M6.
- Src: kashifulhaque/enceladus (02-apple-gpu-and-metal.md); Mesa Asahi AGX (agx_pressure_schedule.c) | Rel: err-kk-wa19-spill, bn-shared-wave64-hwrt-ir, pat-native-f16-mvk | Guide: /playbook/guides/shaders-air-agx.md
#### pat-darwin-jit-audiowi-mtl4 — Metal 4 coarse pass-boundary CBs + layer.residencySet + MAP_JIT & isolated AudioWorkInterval [Mac-Adj|Medium|M1-M6|ARM64/Hybrid/D3DMetal/Mullion] | layer.residencySet, MTL4RenderEncoderOptionSuspending, MAP_JIT
- Impact: Avoids TBDR breaks from 2 ms mid-pass cuts; MAP_JIT avoids SPTM hazards; AudioWorkInterval protects RT audio
- Mech: Use MAP_JIT + pthread_jit_write_protect_np(0/1) on ARM64 JIT; pair Metal 4 ArgumentTable/Allocation with AUDIO_WI offload.
- Caveats: Adjacent-stack measurements; A/B chunk cadence & frame-2 retire vs GPU MHz.
- Src: Lucas-blip-png/dkb-pc-recomp (mtl_exec.m / mtl_present.m); playportdev/playport (0172/0180/0184) | Rel: hyp-mtl4-allocator-fillclose, pat-mach-audio-xma, bn-shared-metal4-cbs-indirect | Guide: /playbook/guides/darwin-io-tdp-runtime.md
#### pat-indirect-pass-split-1dmesh — Intra-pass indirect barrier split + 1D mesh (x,1,1) clamp + execz group skip [Mac-Ver|Low-Med|M1-M6|Hybrid/ARM64] | BARRIER_NO_INDIRECT_BIT, VICTORY_HALVES_GROUP_SKIP=1, VICTORY_METAL_CLAMP_NO_SPLIT=1
- Impact: Fixes water draws (1166ea8); ForjaVI #16 M1 Max -4.5 ms; MetalX 49% async compute (43.31->41.37 ms/f)
- Mech: Split render pass before indirect lacking BARRIER_NO_INDIRECT_BIT; GPU MTLSharedEvent ordering (srt#31); >=128 dispatches on concurrent encoder
- Caveats: M1 Max profiling only (re-verify M2-M5).
- Src: srt54558 1166ea8 / #31 / #59; MetalX 8d83d80 & WinMac d217a8a; ForjaVI #16 & AnyPS5-ARM #248/#250 | Rel: err-indirect-mesh-clamp, dead-clamp-mesh-65535, lim-mesh-threadgroups | Guide: /playbook/guides/tbdr-pass-fusion.md
#### pat-neonframes-stutter-16gb — 3.7x Hitch Reduction & 16 GB Chunked Residency (neonframes + fa67d6d) [Mac-Ver|Medium|M1-M6|Hybrid/ARM64] | TIGHT_HEAPS, ir_cache<=64, 32 MiB chunk promotion
- Impact: neonframes 3.7x fewer hitches (368->164 ms); BareMetalVI #1023 2 MiB windowed pool views drop M2 Pro 16 GB peak 11.82->9.36 GiB (pools
- Mech: Defer residency, cap frees, 2 MiB windowed pool views (#1023), Metal 4 supportsPlacementSparse (Apple7 Mac+Apple8+),
- Caveats: Keep BUF_HEAP_BYTES=8 MiB & <=4 workers on <=18 GB; placement sparse is Metal-managed only
- DNC: dead-blind-eviction-quotas (Fixed blind eviction quotas thrash; cap per-frame frees/evictions with aging instead.)
- Src: neonframes 7dfef3d; srt54558 fa67d6d & #66 / #91 | Rel: pat-residency-cliff, pat-evict-offlock-reaper, pat-dual-residency-mimalloc-mlock | Guide: /playbook/guides/mach-vm-uma.md
#### pat-cfg-uav-bvhbox-zero-loss — Zero-Loss CFG UAV Fences, 4-Phi bvh_box Split & Fragment-Only TBDR Wait [Mac-Ver|Medium|M1-M6|Hybrid/ARM64] | uav_fence_sites, bvh_box is16, VICTORY_METAL_RR_FRAG_WAIT=3
- Impact: srt54558 76fe144 passes 119/119 Metal + 386 shader tests (0 spill); ZverDVD -5.5 ms M1 Max (BG_REFRESH=1 gap 12.5->3.5 ms)
- Mech: CFG uav_fence_sites emits mem_threadgroup (1|8) without UAV flush; split bvh_box by is16 (4 i32 ptrs); immutable root SRVs
- Caveats: Never mark SRVs immutable in buffer-writing shaders; Apple7 needs
- DNC: dead-serial-compute-blanket (Never strip barriers globally; use CFG-scoped uav_fence_sites.)
- Src: srt54558 76fe144; ZverDVD 71e49fc / eddccd8; larp-macos | Rel: pat-serial-compute-direct, pat-mesh-link-32k, pat-bvh-lanes | Guide: /playbook/guides/shaders-air-agx.md
#### pat-native-64bit-atomics-msl-cap — Native 64-bit atomics (MACBOX_ATOMIC_LOCKS=0), Direct MSL CFG cap=16 & fmedian3/fptoi bounds [Mac-Ver|Low-Med|M1-M6|Hybrid/ARM64/D3DMetal/Mullion] | MACBOX_ATOMIC_LOCKS=0, MACBOX_MSL_MAX_REDUCIBLE_BLOCKS=16, MTLMathMode.relaxed
- Impact: MACBOX_ATOMIC_LOCKS=0 (#165): fixes 5.47 FPS / 812 ms stalls -> 19.35 FPS / 118 ms (13.5 s synthetic hang -> 6.9 ms)
- Mech: Disable emulated 64-bit lock words on Apple9+ native Metal (MACBOX_ATOMIC_LOCKS=0)
- Caveats: Apple7-10 lack compute forward progress (Apple11 M6 only)
- Src: srt54558 #165/#147/#170/#171; dttdrv/mullion #561/#544 | Rel: lim-64bit-atomics, lim-forward-progress, err-med3-nan-fptoi-pgo | Guide: /playbook/guides/shaders-air-agx.md
#### pat-sharedevent-cb-indirect-fence — Cross-CB MTLSharedEvent, growable serial ring & barrier-only indirect compute split [Mac-Ver|Medium|M1-M6|Hybrid/ARM64/D3DMetal/Mullion] | MTLSharedEvent, MACBOX_METAL_DIRECT_INDIRECT_COMPUTE=3, mark_serial_done
- Impact: MTLSharedEvent (#114) eliminates 31 s AGX NOP wedges (50.4 min M5 Max & 72 min M5 Pro 0-fault runs)
- Mech: Replace cross-CB MTLFence with CPU-bumpable MTLSharedEvent; use growable serial-indexed completion ring (#166,
- Caveats: Never use cross-CB MTLFence chaining across async queues
- Src: srt54558 #114/#162/#166; dttdrv/mullion #554/#560 | Rel: pat-serial-compute-direct, pat-mullion-tbdr-passes, trap-detached-residency-eviction | Guide: /playbook/guides/tbdr-pass-fusion.md
#### pat-cpu-offlock-pace-remirror — CPU-wall suite: FRAME_PACE_TARGET=16, FENCE_OFFLOCK, REMIRROR_FAST, split locks & shadow refresh [Mac-Ver|Low-Med|M1-M6|ARM64/Hybrid/D3DMetal/Mullion] | BAREMETAL_FRAME_PACE_TARGET=16, BAREMETAL_FENCE_OFFLOCK=1, BAREMETAL_REMIRROR_FAST=1
- Impact: #1082 pace_frame 11.49->5.24 ms (M4 Max 14.7->15.6 FPS, M5 Max 83.3->75.2 ms); #1075 -1.92 ms (-5.90 p95)
- Mech: Raise FRAME_PACE_TARGET=16; FENCE_OFFLOCK=1 + parallel render/guest encoding + REMIRROR_FAST=1 (monomorphized off-path)
- Caveats: Never skip draws during async PSO compile (#541/#543 rejected)
- Src: BareMetalVI #1082/#1075/#1087/#1088; srt54558 #109 & WinMac d9749ae; dttdrv/mullion #540/#542 | Rel: pat-pe-core-qos-affinity, pat-watch-compaction, dead-skip-pso-draws-and-heap-unwatch | Guide: /playbook/guides/cpu-wall-hle-offloads.md

### Tier 3 — Auxiliary Offload

#### pat-mach-audio-xma — Mach-promoted Opus/DSP audio offload + 60 ms XMA decode-ahead & 50 ms dry-hold [Mac-Ver|Low|M1-M6|Hybrid/ARM64] | audio.rs, THREAD_TIME_CONSTRAINT_POLICY
- Impact: Offloads Opus/DSP off P-cores (#85); TSan ARM64 XMA fix cuts BareMetalVI #949 dropouts + 60 ms ahead / 50 ms dry-hold
- Mech: Mach-promoted Opus/DSP workers (#85); larp audio.rs 60 ms XMA ahead / 50 ms dry-hold + TSan (aarch64 macOS) voice-vs-ring lock split,
- Caveats: Keep bulk audio work within E-core/QoS limits on 4-6 P-core Macs.
- Src: MacBox GDK #85; larpcity/larp (audio.rs XMA buffer) | Rel: pat-pe-core-qos-affinity, bn-native-dstorage-spin

## 2. Open Bottleneck Tracker (14 Slim 3-Track Walls)

### A. Shared GPU / Metal / UMA

|ID|Wall|Attack Pointer|IDs|
|:--|:--|:--|:--|
|`bn-shared-residency-cliff` (Partial·Low-Med)|521k+ Wire/Unwire events/8.9 s (3.4x FPS drop, 0.5-1.2 s GPU gap) >~13.7-17 GiB on 24 GB; -6.3% at 8.1 GiB.|Clamp VRAM <=80-85% recommendedMaxWorkingSetSize; move remaining sets to per-CB useResidencySet: (<=32/CB) off remap locks. (*2-4x FPS recovery; -2 to -5 GB wired; eliminates 16 GB panics*)|pat-residency-cliff, pat-evict-offlock-reaper, trap-residency-queue, trap-hold-release-heap-blowup, hyp-pso-warm-cullfirst, hyp-band-step, dead-dedicated-tex-vs-heap, diag-ioreg-ioaccelerator|
|`bn-shared-aliased-uma` (Partial·Low-Med)|~4% stale textures; Device fails 100% of aliased M4 reads; blanket ResourceAlias slows non-aliased passes (70|Scope ResourceAlias strictly to mach_vm_remap/NoCopy spans (Device elsewhere) & defer unmap until GPU completion. (*Eliminates ~4% stale textures and silent aliased-memory corruption*)|pat-watch-compaction, hyp-tiled-poolheap-alias, hyp-destinations-bitmask, trap-madvise-darwin|
|`bn-shared-tbdr-hdr-retina` (Open·Low-Med)|Blanket ShaderWrite kills Apple5-9 compression (+18-41% cost); PQ lag 22 ms; Retina 3K OOMs 24 GB.|Pre-bind blit upgrade (pat-minimal-tex-usage), linear EDR blit (#160/planes.rs), RETINA=0 + MetalFX. (*-10 to -25 ms GPU (+20-41% FPS); -3 to -6 GB RAM; removes 40 FPS cap*)|pat-minimal-tex-usage, pat-mullion-tbdr-passes, pat-hdr-edr-compose, pat-retina-metalfx, trap-depth-mtlheap, trap-hdr-pq-compositor, trap-metalfx-first-frame, dead-linear-rt-aliasing, dead-display-sync-off|
|`bn-shared-samplers-mesh` (Partial·Low-Med)|179-636 refused SM 6.6 shaders (>16 samplers/image_get_lod); 24-32 KiB mesh+pixel crashes Apple 9 XPC|Dedup samplers in Tier 2 AB (<=996 M1/M2, 500K M3-M6) + calculate_lod; BareMetalVI #914 cuts M3 Pro refusals 199->47. (*Unlocks 179-636 refused shaders & eliminates M4 Pro/Max mesh XPC crashes*)|pat-mesh-link-32k, pat-merge-indirect-mesh, err-indirect-mesh-clamp, err-kk-wa19-spill|
|`bn-shared-wave64-hwrt-ir` (Partial·Medium)|Unconditional BVH wastes 16-18 ms; emu f16 bloats SPIR-V/MSL; Wave64->32 breaks ballots (#31/#80) & denorms|Inline BVH_LANES + HWRT (#68/#468); native fp16; MACBOX_HALVES_ORDER=1 (#80) & 4-op FMin/FMax (#81). (*+40% RT FPS; 2.0-3.6x f16/compute speedup; clears night RT tint & popping*)|pat-bvh-lanes, pat-native-f16-mvk, pat-serial-compute-direct, pat-wave64-halves, pat-rt-descriptor-remirror, pat-chip-msc-flags, pat-arm64-neon-helpers, err-scalar-robust-buffer, err-kk-wa3-ballot, dead-serial-compute-blanket, dead-global-fragment-fence|
|`bn-shared-metal4-cbs-indirect` (Solved in SteamARM / MoltenVK·Medium)|Per-list MTL4CommandAllocator hits 4.5s+ stalls; sparse ExecuteIndirect wastes 2-4x GPU|Pool allocators + Metal 4 barriers (SteamARM); compact indirect (pat-icb-indirect); SERIAL_COMPUTE=direct (#83). (*-20+ GB allocator bloat; prevents 270 MHz GPU clock-down; ~3x sparse indirect FPS*)|pat-icb-indirect, dead-dense-icb-4gb-arena, dead-cb-oversplit-4gb-cap, err-kk-wa11-compiler-mt|

### B. Native Metal / Pure ARM64

|ID|Wall|Attack Pointer|IDs|
|:--|:--|:--|:--|
|`bn-native-title-lock` (Open·Med-High)|BareMetalVI #1001 (M1 Max 32 GB): single submit thread burns 156/189 ms (82%,|Move host work off TITLE thread onto QOS_CLASS_USER_INITIATED workers (pat-pe-core-qos-affinity), drop remap locks before host D3D12 calls, (*-50 to -85 ms CPU (2-3x FPS lift toward GPU floor)*)|pat-evict-offlock-reaper, pat-arm64-neon-helpers, hyp-gpu-guest-descriptors, hyp-arm64-fpcr-ah-aot, hyp-mtl4-allocator-fillclose, err-kk-wa11-compiler-mt|
|`bn-native-dstorage-spin` (Open·Low)|1.7M/s spin-polls cause XNU E-core demotion; promoting 10 threads on 6 P-cores spiked <5 FPS 0% -> 11%.|Profile Sleep(0)/Sleep(1) sites (<100 us) & replace w/ os_sync_wait_on_address. Cap USER_INITIATED <= P-cores (*-5 to -15 ms CPU; eliminates E-core demotion & improves 1% lows*)|pat-pe-core-qos-affinity, pat-mach-audio-xma, pat-console-insn-prepatch, dead-high-priority-oversub|
|`bn-native-leaks-cold-pso` (Solved in StrongMetal / MetalVI·Low-Med)|Missing @autoreleasepool leaks 617 MiB/86s (~2 GB/min); cold PSOs stall TITLE lock 2.9 s|Add @autoreleasepool on render/reaper, off-lock PSO + cull-first warm archives (pat-evict-offlock-reaper), full-state archive keys. (*Eliminates >40 GB leaks, 10.6 s hold_list stalls & 2.9 s lock convoys*)|pat-evict-offlock-reaper, pat-mullion-spec-bg, trap-autoreleasepool, trap-hold-release-heap-blowup, trap-usb-archive, trap-vertex-archive, trap-archive-key-collision, trap-archive-usage-lmdb, hyp-pso-warm-cullfirst, dead-blind-eviction-quotas|
|`bn-native-start-slow` (Open·Low to diagnose)|BareMetalVI #811 (M1 Max 32 GB): RESIDENCY_SETS=heap bimodal (5/10 slow 1.6-2.17 FPS @ 760 MHz vs 0/40 slow|Stay below ~13.7 GiB cliff via lazy sections + clamped VRAM & default RESIDENCY_SETS=1 on M1 Max. (*Recovers 2-4x frame rate & 1,220 MHz GPU clocks in affected runs*)|pat-residency-cliff, trap-residency-queue, trap-endresidency-unwire|

### C. Fast Track / Hybrid Wine & PS5

|ID|Wall|Attack Pointer|IDs|
|:--|:--|:--|:--|
|`bn-ft-watch-bcpack` (Partial·Low-Med)|watch.rs leaks grow locks 5->309 ms (1-3 FPS); 96% false-dirty scans; 1-px BC7 shift; 25-28k/s clzero traps.|NMT_PAGES=1 + Tracked::drop fix + larp #1587/#1576; bcpack 1-px fix, LUTs & pre-patch (pat-console-insn-prepatch). (*-50 to -250 ms/frame freezes; 2.45x BC7 decode; clean BC7 parity*)|pat-watch-compaction, pat-wine-sysmmap-inline, pat-bcpack-bc7-shift, pat-bcpack-tables, trap-ro-wrap-silent-drop, hyp-destinations-bitmask, dead-upload-budget-24|
|`bn-ft-metalvi-cbs` (Open·Medium)|~1,500 CBs/frame + CPU texture byte hashing pins MetalVI at ~0.8 FPS (260-430 ms GPU).|Coalesce into 4-12 pass-grouped CBs/frame (under 2.0 s watchdog, nxnative #1788) w/o triggering DVFS clock-downs. (*-200 to -350 ms frame time (5-15x potential lift on MetalVI)*)|pat-watch-compaction, dead-cb-oversplit-4gb-cap|
|`bn-ft-prep-mullion-deadlock` (Partial·Medium)|VIne prep 54.4 ms (from 103.2 ms) + 36-40 ms copy-backs; BetterXen #880 (3-step Wrapping record outside|BetterXen #880 merged (Wrapping outside remap_lock); remaining: partition watch tables per pool, bound upload staging, (*-30 to -49 ms prep/copy-back; eliminates 8m unkillable ?E kernel hangs*)|pat-depth-blit-readback, pat-residency-cliff, trap-mtlio-singleton, err-kk-wa8-rosetta-heap|
|`bn-ft-ps5-mvk-kk` (Open·Medium-High)|0 macOS PPSA38500 boot; >16 sampler AB (#227), prim-restart/mesh gaps, emu f16 (173 vs 87 ms),|Native f16 in MVK (AnyPS5-ARM #234: 2.0x) + #240 quad_perm broadcast; test >16-sampler / updateAfterBind on MVK vs KK. (*2.0x f16 frame speed; bypasses MoltenVK descriptor/mesh/VA blockers*)|pat-native-f16-mvk, pat-icb-indirect, trap-rosetta-va-hole, trap-pthread-stack|


## 3. Darwin Traps, Compiler Errata & Guest Quirks

### 3A. 35 Darwin & Metal Runtime Traps

- trap-residency-queue [C·metal_runtime|M1-M6|15-27] **Kernel Wire/Unwire cliff (~13.7 GiB on 24 GB) & queue-attached MTLResidencySet**: 521k+ Wire/Unwire/8.9s (MVK #2890: 3.4x drop, 83% idle, 0.5-1.2s gap MacBox #58); iogpu.wired_limit_mb can't move ~13.7 GiB cliff Fix: Clamp <=80-85% recMaxWorkingSetSize on 16 GB/Series X, per-CB useResidencySet: (<=32/CB) off remap locks,
- trap-autoreleasepool [C·metal_runtime|M1-M6|15-27] **Missing @autoreleasepool on .contents, read_texels & background PSO threads**: 617 MiB/86 s or 3.7 GB/30 m leaks on readback/PSO threads (~2 GB/min). Fix: Wrap .contents, MACBOX_TEXTURE_BACK=1, fence waiters, & PSO/reaper jobs in @autoreleasepool (nxnative
- trap-madvise-darwin [H·darwin_vm|M1-M6|15-27] **Darwin mprotect(PROT_NONE) + madvise(MADV_FREE) frees 0 bytes (+ MADV_DONTNEED / F_NOCACHE nuance)**: Released anon pools stay 100% resident (1,024 MiB dirty) -> 16-24 GB OOMs; read-once streams bloat page cache. Fix: Use mach_vm_behavior_set / VM_DEALLOCATE or free-lists; never rely on Linux MADV_DONTNEED.
- trap-usb-archive [H·darwin_vm|M1-M6|15-27] **External USB SSD MTLBinaryArchive copies 3.5-5 GB into RAM**: NSDataReadingMappedIfSafe treats USB APFS drives as unsafe to mmap, copying 3.5-5 GB archives into Malloc Large RAM. Fix: Open local archives w/ NSDataReadingMappedAlways (nxnative #1817: 19.0 -> 12.2 GB RAM,
- trap-vertex-archive [H·metal_runtime|M1-M6|15-27] **Concurrent serializeToURL: & fragment-less PSOs poison MTLBinaryArchive**: Concurrent serializeToURL: (gran-turismo-mac#144) or fragment-less render/mesh PSOs (MacBox #44) lose ~91% of MTLBinaryArchive Fix: Load existing archives read-only, filter fragment-less PSOs,
- trap-m3pro-depth-oom [H·metal_runtime|M3,M4,M5,M6|27] **M3 Pro (macOS 27.3) >=4096x4096 Depth clear throws OOM & macOS 27 <2^39 VA reserve**: Clear-only pass on >=4096x4096 Depth32F throws OutOfMemory (nxnative #2306); 27 reserves ~24 GiB inside <2^39. Fix: Zero large Depth16/32F via row-band blits from 4 MiB zero buffer; support VAs crossing 2^39 (<2^40).
- trap-endresidency-unwire [H·metal_runtime|M1-M6|15-27] **endResidency does not unwire pages until a GPU command buffer executes**: endResidency leaves physical pages wired in IOGPU until a GPU CB executes (llama.cpp #25937), spiking RAM on arena teardown. Fix: Drain a lightweight GPU CB immediately after arena eviction or residency teardown.
- trap-mtlio-singleton [C·metal_runtime|M1-M6|15-27] **Multiple MTLIOCommandQueue instances silently deadlock IOGPU**: Recreating MTLIOCommandQueue on resets silently deadlocks Apple IOGPU: completion handlers never fire w/ zero error Fix: Enforce strictly ONE process-lifetime singleton MTLIOCommandQueue per MTLDevice.
- trap-pthread-stack [H·darwin_vm|M1-M6|15-27] **Secondary macOS pthreads default to 512 KiB stack (shader compiler crash)**: Secondary pthreads default to 512 KiB stack, crashing deep SPIRV-Cross/NIR/DXIL CFG recursion (MoltenVK #2907). Fix: Standardize worker pthreads to 8-16 MiB virtual stacks (pthread_attr_setstacksize) & cap
- trap-depth-mtlheap [H·metal_runtime|M1-M6|15-27] **Persistent Depth/Stencil textures in MTLHeap cause driver instability**: Persistent Depth/Stencil in MTLHeap causes driver instability & corruption (MoltenVK #2916). Fix: Use dedicated MTLDevice allocs for persistent Depth/Stencil & Memoryless for intra-pass depth.
- trap-hdr-pq-compositor [H·metal_runtime|M1-M6|15-27] **Raw HDR10 PQ 22 ms macOS compositor trap & Metal 4 ObjC double-init object leak**: Raw HDR10 PQ hits 22 ms compositor (vs 6-8 ms); ObjC double-init after new in Metal 4 leaks millions of objects (Mesa !43640). Fix: Blit HDR10 PQ + UI -> linear FP16 BT.2020 EDR (MVK_HDR_LINEAR=1)
- trap-rosetta-va-hole [H·darwin_vm|M1-M6|26,27] **Rosetta 2 385 GiB unmappable VA hole & macOS 26 8 GB __PAGEZERO collision**: Rosetta 2 reserves ~385 GiB (0xFC0000000-0x6FFFFFFFFF), crashing MAP_FIXED console allocs (shadPS4 #4157) Fix: Target native ARM64 (27 cross-architecture-support: 4 KiB + <4 GiB VA + HW TSO, or AOT+FEX)
- trap-archive-key-collision [H·metal_runtime|M1-M6|15-27] **GPU-name-only MTLBinaryArchive key collision across builds/flags (BareMetalVI #1002)**: GPU-name-only archive keys collide across shader variants/flags (BareMetalVI #1002). Fix: Key archives by GPU + macOS/Metal + option hash; MACBOX_METAL_ARCHIVE_READ_ONLY=1 (#86) in A/B.
- trap-rosetta-smc-dczva [C·silicon_uarch|M1-M6|15-27] **No Rosetta 2 runtime SMC patching & no unconditional ARM64 dc zva for 64-byte clzero**: Runtime SMC under Rosetta 2 crashes/stales JIT; 64B clzero -> ARM64 dc zva zeroes 128B, corrupting adjacent 64B. Fix: Pre-patch at PE load; lower clzero to two NEON stp qScratch stores; call sys_icache_invalidate(addr,
- trap-cacheline-128 [M·silicon_uarch|M1-M6|15-27] **128-byte L2 cache line vs x86 align(64) false sharing**: L2 cache lines are 128 bytes vs x86 64 bytes; align(64) atomic stripes false-share over pairs. Fix: Pad contended atomic stripes & per-thread slots w/ align(128).
- trap-mtl4-unretained [C·metal_runtime|M1-M6|26,27] **MTL4CommandBuffer unretained resource references & bare gpuAddress page faults**: MTL4CommandBuffer does NOT retain bound resources; bare gpuAddress faults unless explicitly resident. Fix: Track per-CB lifetimes w/ MTLResidencySet / completion fences before freeing host objects.
- trap-archive-usage-lmdb [C·metal_runtime|M1-M6|15-27] **Metal archiveUsage.db 1 MB LMDB map fills permanently (MDB_MAP_FULL)**: Metal's internal archiveUsage.db uses a fixed 1 MB LMDB map that Metal never trims Fix: Delete archiveUsage.db on startup when >768 KB (and no other process holds the cache folder)
- trap-metalfx-first-frame [C·metal_runtime|M1-M6|15-27] **MTLFXTemporalScaler compiles kernels on first encoded frame (up to 134 s stall)**: MTLFXTemporalScaler compiles its kernels on the first encoded frame (not at creation), Fix: Construct and warm 1 dummy frame on a dedicated background thread/queue (WMTFXTemporalScalerInfo.warm)
- trap-libcpp-atomic-wait [H·darwin_vm|M1-M6|15-27] **libc++ std::atomic::wait burns 10-20% encoding thread in QPC/mach_continuous_time**: libc++ std::atomic::wait calls high_resolution_clock (mach_continuous_time / Wine QueryPerformanceCounter syscall) before Fix: Guard with if (val.load(order) == old) val.wait(old, order) (wait_while).
- trap-ro-wrap-silent-drop [C·metal_runtime|M1-M6|15-27] **bytesNoCopy silently drops GPU writes to pages that were read-only at wrap time**: Metal maps bytesNoCopy pages with their protection at wrap time and silently drops GPU writes to pages that were read-only when Fix: Wrap a read-write mach_vm_remap(..., copy=FALSE) alias (VICTORY_METAL_WRITABLE_ALIAS=1),
- trap-wine-qos-eperm-spin [H·darwin_vm|M1-M6|15-27] **Wine QoS EPERM, MTLSharedEvent premature wake spin & ARM64 silent div-by-zero**: (a) Per libpthread/include/pthread/qos.h, any pthread_setschedparam() call permanently opts a thread out of Darwin QoS (subsequent Fix: (a) Distinguish thread QoS vs task-level TASK_OVERRIDE_QOS_POLICY (no root needed for mach_task_self())
- trap-hold-release-heap-blowup [H·metal_runtime|M1-M6|15-27] **HOLD_RELEASE=1 on MTLHeap textures blows heaps 160->590 & stalls submit 400-550 ms**: Deferring release (HOLD_RELEASE=1) on MTLHeap-backed textures prevents heap space reuse, Fix: Hold ONLY non-heap wraps ([res heap] == nil) and drain on a dedicated serial GCD queue inside
- trap-metal-profiling-distortion [M·metal_runtime|M1-M6|15-27] **Per-encoder GPU timestamps inflate 40 us gaps & .gputrace balloons to 19 GB**: Per-encoder GPU timestamp sampling (VICTORY_METAL_GPU_TIMES) inflates real ~40 us encoder gaps (97k/15 s in Instruments) to Fix: Use Instruments Metal System Trace or metalperftrace without per-encoder timestamp overhead.
- trap-open-encoder-sigabrt [C·metal_runtime|M1-M6|26,27] **M3 Max Metal SIGABRTs even with MTL_DEBUG_LAYER OFF on open encoders**: Calling encodeSignalEvent:, encodeWaitForEvent:, commit, or opening a 2nd encoder while an encoder is open SIGABRTs even with Fix: Enforce a strict single-active-encoder state machine and call endEncoding before any event, commit,
- trap-memoryless-zeros-views [H·metal_runtime|M1-M6|15-27] **Memoryless loads 00000000 across encoders, fakes MTLHeap offsets & forbids all newTextureView**: MTLLoadActionLoad across encoders on Memoryless silently reads 00000000; Private/Shared MTLHeaps accept Memoryless textures even Fix: Use Memoryless strictly for single-pass Clear/DontCare -> DontCare/MultisampleResolve attachments with
- trap-bytesnocopy-4gb-trunc [H·darwin_vm|M1-M6|15-27] **bytesNoCopy >4 GiB truncates indexed/indirect offsets (4 GiB+x -> x) & requires 1 VM region**: Wrapping 8 GiB on M4 Max passed shader bindings, but indexed/indirect Metal commands truncated 4 GiB+x to x (Bloodborne) Fix: Wrap ONLY contiguous canonical RW backing slabs <= 4 GiB - 16 KiB (recommended 1-2 GiB) and resolve
- trap-x18-tso-sptm-darwin [C·darwin_vm|M1-M6|26,27] **x18 UNTIL-SWITCH zeroing, TSO non-inheritance/9% Metal hit & macOS 27 HVF SPTM panic**: Unentitled TPIDR_EL0 bit 48 wipes on switch (double-toggle traps); thread_set_x86_64_compat not inherited & slows Metal ~9% Fix: Store guest TEB in GPR/TLS on unentitled lifts; keep Metal encode off TSO threads
- trap-validation-oob-oslog-rxjit [H·metal_runtime|M1-M6|15-27] **MTL_SHADER_VALIDATION misses OOB stores, os_log breaks GPU capture & RW-first JIT fault drops RX**: OOB buffer writes (+64/+100k floats) reported no commandBuffer.error even with validation ON Fix: Keep debug bounds checks in shader translator, disable os_log during capture,
- trap-mpp-tensorops-ane-gates [H·metal_runtime|M1-M6|26,27] **Metal 4 TensorOps/MPP silent bugs (F-46 SIGSEGV) & ANE IOKit entitlement / Path-A crash**: tensorSizeAndAlignWithDescriptor: SIGSEGVs w/o strides while newTensorWithDescriptor: requires strides==nil Fix: Pass 4-arg reduce_rows, mode::multiply_accumulate & is_valid_element
- trap-perqueue-private-scratch [C·mach_vm_uma|M1-M6|26,27] **Per-MTLCommandQueue hidden private shader stack memory (0 in currentAllocatedSize)**: BareMetalVI #8/#1023 M2 16 GB scaling: hidden IOAccelerator private scratch allocates even at 32 threads and scales strictly with Fix: Enforce 1 shared MTLCommandQueue, tight maxTotalThreadsPerThreadgroup,
- trap-rootview-32mib-bvh-cliff [C·shaders_air_agx|M1-M6|15-27] **translate_root_view 16/32 MiB window masks software BVH cost & breaks indoor GI**: MacBox #114 (M4 Max 48 GB): clamping root SRV/UAV views to CHUNK=16/MAX_BUF=32 MiB truncates SW BVH arenas -> missed rays, Fix: Check root-view clamping before blaming shader xlat for indoor GI,
- trap-fg-3drawable-nullcbv [C·darwin_io_tdp_runtime|M1-M6|15-27] **CAMetalLayer 3-drawable FG stalls (90-560 ms), null 0x0 CBV BIF0 faults & D3DMetal missed fence events**: (1) MetalFX FG (>45 ms GPU) hits 3-drawable CAMetalLayer cap, stalling nextDrawable 90-560 ms (srt54558 8ed3a75) Fix: Gate FG on fg_inflight_drawables <= 1; bind dummy 0 buffer or skip unreadable 0x0 CBVs
- trap-unix-watch-vgpr-cap [C·shaders_air_agx|M1-M6|15-27] **Unix SIGSEGV+mprotect Dark Rooms (#46), 64-VGPR paired_exact Cap (#47) & Wine 9 mimalloc v3 (#20)**: (1) MACBOX_UNIX_WATCH=1 causes 4x false faults, TLBI shootdowns & dark interiors (#46) Fix: Keep UNIX_WATCH=0, FAST_IR=0, INDIRECT_NO_CLAMP=0 (Apple7); lift 64-VGPR cap w/ occupancy check
- trap-shape-padding-audio-fd [C·metal_runtime|M1-M6|15-27] **SHAPE_TABLE padding leak, D3DMetal WriteBufferImmediate no-op, CoreAudio 44.1 kHz, ulimit -n & MVK BDA**: (1) Uninit SHAPE_TABLE padding leaks ~160 MiB/min (2.36M shapes/10m); (2) D3DMetal 4.0b3 ignores WriteBufferImmediate Fix: (1) Zero 4 padding words (e405bf2: 2.36M->96.9k); (2) copy-zero via upload buffer (8b8de943)
- trap-detached-residency-eviction [C·mach_vm_uma|M1-M6|15-27] **Detached MTLResidencySet ~2 s drop, validation zerofill & unsynced IOGPUGroupMemory panic**: Detached requestResidency() drops after ~2 s (#115); MTL_SHADER_VALIDATION=1 zerofills unattached sets (0 on M4 Pro, #164) Fix: Use queue-attached residency under shader validation (#164); 4-step teardown: stop encode -> wait GPU ->

### 3B. 26 Apple Metal / RDNA2 Compiler Errata

|ID|Code|Scope|Bug|Workaround|
|:--|:--|:--|:--|:--|
|`err-kk-wa3-ballot`|`KK_WORKAROUND_3 (FB20113490)`|M1-M6 (15.4,26.x)|simd_ballot(true)/quad_any/quad_all inside divergent blocks returns all active threads (fixed 27).|Use simd_or(1u << simd_lane_id) or hoist ballots out of divergent branches (MacBox #31).|
|`err-kk-wa11-compiler-mt`|`KK_WORKAROUND_11 (FB22683138) + MSC MT`|M1-M6 (26.5,27)|Multiple MTL4Compiler instances or multi-threaded IRCompilerAllocCompileAndLink calls corrupt heap.|Share 1 MTL4Compiler per MTLDevice; serialize MSC calls w/ mutex or isolate in worker processes.|
|`err-kk-wa18-coherent`|`KK_WORKAROUND_18 (mach9 #116)`|M3,M4,M5 (26,27.2.1)|Fragments read stale 0 from coherent buffer despite seq_cst device+texture fence (34/4.91M draws).|Add dependent device load + never-taken duplicate barrier after fence (0/1.04M fails).|
|`err-kk-wa19-spill`|`KK_WORKAROUND_19 (FB25516856)`|M1,M2 (26,27)|High-reg indirect compute on M1/M2 spills to threadgroup memory where offset >0 reads 0.|Add dummy 16B [[threadgroup(0)]] arg w/ dead read/write to suppress TG spill.|
|`err-kk-wa2-while-true`|`KK_WORKAROUND_2 (FB21065475)`|M5 (27)|while(true) w/ loop-invariant break hangs/crashes MSL compiler (re-enabled M5 27).|Emit for (uint64_t i = 0; i < UINT64_MAX; ++i) vs while(true).|
|`err-kk-wa6-15-coherent`|`KK_WORKAROUND_6 & 15`|M1-M6 (26,27)|26 breaks TG coherence w/o coherent; 27 miscompiles volatile + coherent together.|Gate by OS: emit coherent on 26, volatile-only on 27.|
|`err-kk-wa8-rosetta-heap`|`KK_WORKAROUND_8 (FB22579201)`|M1-M6 (26.4,26.5,27)|Under Rosetta 2, MTLHeap.size aligns 4 KiB while currentAllocatedSize aligns 16 KiB.|Round all MTLHeap sizes up to 16 KiB multiples under Rosetta 2.|
|`err-kk-wa13-14-oob-nan`|`KK_WORKAROUND_13 & 14 (FB23291220)`|M1-M6 (26.5,27)|Metal 4 OOB bounds fail on 16-bit index buffers (WA13); relaxed pragma folds NaN * 0 -> 0 (WA14).|Pad/validate 16-bit index buffers manually; force safe FP pragma when NaN matters.|
|`err-kk-wa16-d16-clear`|`KK_WORKAROUND_16 & D16 Clear Bug`|M1,M2,M3,M4,M5 (26,27)|M5 clamps OOB LOD vs (0,0,0,1) (WA16); D16 clear 0.5 stores 32767 vs shader 32768.|Clamp/mask OOB LOD reads on M5; snap D16 clear values w/ quarter-unit margin.|
|`err-frag-64bit-spinlock`|`Fragment 64-Bit Atomic Spin-Lock (mach9 #91)`|M1 (15-27)|4,096-word spin-lock tables deadlock M1 fragment shaders (2.1M-8.3M timed-out lanes).|Use >=2^20 words (4 MiB) or 2-pass 32-bit min/max on M1; HW ulong min/max on M2+.|
|`err-int-rt-clear`|`Integer RT Float Clears (MacBox fix/MB-035)`|M1-M6 (15-27)|Metal full-clear turns +inf->0 on UINT32, -1->0xffffffff, +inf->0x80000000 on SINT32 (DoF blocks).|Apply D3D11.3 5.2.3.1 conversion before clear (+inf->0xffffffff UINT32, NaN->0) on all paths (85/85 tests).|
|`err-scalar-robust-buffer`|`Scalar robustBufferAccess (mach9 #62) + Xcode 27 .metallib`|M1-M6 (26,27)|Scalar SSBO bounds checks bloat MSL 4-10x (2.1-11.9x slower); Xcode 27 .metallib fails on 26.|Emit 1 overflow-safe check per packed_float4 (4.4x faster); set MACOSX_DEPLOYMENT_TARGET=15.0.|
|`err-indirect-mesh-clamp`|`Indirect Mesh Clamp (n,0,0) & Masked-Store Immediate Patching (MacBox #66/#77)`|M3,M4,M5,M6 (26,27)|Dropping (n,0,0) mesh records causes black near-camera sand (M4 Max/M5 Pro); raw scans overwrite vextracti128.|Preserve (n,0,0)->(n,1,1) records (#66); decode true insn boundaries before patching (#77).|
|`err-msl-extract-bits-ub`|`MSL extract_bits UB (offset + bits > 32)`|M1-M6 (15-27)|MSL extract_bits(val, off, bits) is UB when off + bits > 32 (corrupts upper bits).|Clamp bits = min(bits, 32u - off) when off < 32, return 0 when off >= 32 (BFE_NATIVE).|
|`err-apple7-10-ftz-subnormal`|`Apple7-10 (M1-M5) FP32 FTZ Exponent Guard`|M1,M2,M3,M4,M5 (15-27)|M1-M5 (Apple7-10) lack full FP32 denormal parity, breaking naive bit-level non-zero/FTZ checks.|Test ((bits & 0x7F800000u) != 0u) && ((bits & 0x7F800000u) != 0x7F800000u) for LEGACY_NEUTRAL (excludes both|
|`err-loop-header-barrier`|`Post-Dominator Loop-Header Barrier Deadlock (branch_regions)`|M1-M6 (15-27)|Naive post-dominator barrier placement sinks barriers into divergent loop headers (2.0 s GPU watchdog).|Use structured branch_regions uniformity so barriers never enter non-uniform loop headers.|
|`err-vinterp-p2-f16`|`VOP3 omod / clamp / opsel dst-high on f16 Interpolation`|M1-M6 (15-27)|Writing v_interp_p2_f16 (or VOP3 16-bit results) without honoring op_sel[3] high-half destination drops the packed f16 V-coordinate /|Apply omod + clamp + single f16 rounding (Darner VIctory e29391f / Gimzzy 3.0.0 default-on LARP_INTERP_HIGH_HALF=1|
|`err-made-partial-one-round-f64`|`16-bit partial() Writes, Empty-EXEC, one_round Uniformity & No Metal FP64`|M1-M6 (15-27)|16-bit partial() clobbers sibling half under empty EXEC; one_round breaks divergent loop exits; no Metal fp64.|Preserve inactive 16-bit halves, skip one_round uniformity on divergent exits, emulate/reject ActiveF64.|
|`err-split-join-descriptor`|`Per-Lane Descriptor Join on SIMD32 / Multi-Wave (larp #1118/#1347)`|M1-M6 (15-27)|Scalar descriptors reloaded inside per-lane skips (s_cbranch_execz/vccz) & joined afterward differ across lanes|Widen skips only in single-wave (<=32 threads); on Wave64-on-Wave32 (M1-M6) or multi-wave,|
|`err-typed-uint-null-views`|`Strict Typed UINT Texture/Atomic & Null UAV Channel Class (larp #1293/#819)`|M1-M6 (15-27)|Float textureLoad on R32/R16/R8_UINT, raw atomics on typed R32_UINT/SINT buffers,|Emit uint loads for int-only consumers (keep v_bfi_b32/v_and_or_b32/v_permlane16 type-neutral so float sign-bit|
|`err-msl41-bloat-clt-matmul`|`MSL 4.1 2x Cold Bloat & CLT Missing matmul2d`|M1-M6 (27)|Xcode 27 inflated metal_tensor/MPP headers making MSL 4.1 compile 2.0-2.6x slower than 4.0|Default MSL stacks to MTLLanguageVersion4_0 (4.1 opt-in only); precompile MPP/NAX .metallib with full Xcode 27 SDK|
|`err-simd-shuffle-oob-inf-cull`|`simd_shuffle OOB UB & -Inf Vertex Culling`|M1-M6 (26,27)|On M3 Max, simd_shuffle(v, lane+32) produces lane & !3 UB (not 0 or wrap); Apple GPU macOS 27 fails to cull -Inf vertex x/y and draws|Mask all Wave64->Wave32 shuffle lane indices with & 31; convert vertex +/-Inf xyz to quiet NaN (positionInfToNan).|
|`err-apple9-atomics-bfloat-fastmath`|`Apple9 64b Atomics / bfloat Shuffle / Fast-Math`|M3,M4,M5,M6 (26,27)|Apple9 macOS 27 compiles ONLY void atomic_min/max_explicit on atomic_ulong (no atomic_long, no 64b CAS/add)|Emulate 64b CAS/add via 32-bit paths, bitcast bfloat to ushort for shuffles,|
|`err-async-copy-banned-m5-cast`|`simdgroup_async_copy Banned & M5 Cross-Family Cast`|M1-M6 (26,27)|macOS 27 rejects inline-asm air.simdgroup_async_copy; on Apple10+ (M5 Pro, Mullion probe),|Never emit air.simdgroup_async_copy inline asm; retain PixelFormatView on cross-family compressed casts even on|
|`err-selective-bounds-attrvertex`|`MSC FAST_IR OOB & DXIL attributeAtVertex (MacBox #106 / larp-macos 83a825ad)`|M1-M6 (15-27)|MACBOX_METAL_FAST_IR=1 strips MSC bounds checks globally, breaking D3D12 OOB-read=0 CS (#67 night green/rainbow RT flood)|Keep FAST_IR=1 w/ BLAKE3 allowlist MACBOX_METAL_BOUNDS_SHADERS on affected irradiance-cache CS (MacBox #106)|
|`err-med3-nan-fptoi-pgo`|`v_med3_f32 NaN-MAX + fptosi/fptoui UB + M5 PGO fault`|M1-M6 (15-27)|(1) v_med3_f32 / MSL fmedian3 under fast_math turns NaN into MAX (65504.0), causing bloom white flashes (srt54558 #171)|Use MTLMathMode.relaxed or explicit NaN->least select, keep IRCompilerPatchFloatToUnorm on compute UAVs,|

### 3C. 9 Xbox 1.0.2.1 Clean-Room Guest Quirks

|ID|Symbol|Symptom|Clean-Room Fix|
|:--|:--|:--|:--|
|`guest-range-allocator`|`16-bit range allocator (hooks.rs / xmem #466)`|Worker threads race on 16-bit range allocator & wrap on -1 sentinel OOB.|Protect range allocator state w/ synchronization & guard -1 sentinel returns before indexing (larp hooks.rs / VIctory-xmem #466).|
|`guest-unheld-instance-probe`|`Unbounded instance-map finish probe (heap_events.rs)`|Unbounded instance-map finish-probe spin loop when GPU fences lag CPU polling.|Drive & bound instance-map probe completion deterministically from tracked GPU fence events (larp heap_events.rs).|
|`guest-audio-mix-lock-leak`|`Audio output init failure mixer-lock leak (hooks.rs)`|Failed audio output init returns holding mixer lock -> ~15 s crash.|Release the mixer mutex cleanly on failed audio output init paths or fall back to a silent null output endpoint (larp hooks.rs).|
|`guest-bvh-formats`|`BVH Format 53 / Format 16 / 0xC0 TLAS / SHIFT_STRUCTURE (0x80) / PrebuildInfo (rt.rs)`|Format 53 bit-15 stride corrupts bounds, Format 16 has 32B header, TLAS needs 0xC0 mask, PrebuildInfo <256B under-allocates Metal AS scratch, & unvalidated SHIFT_STRUCTURE (0x80) AS-slots fault on indirect shadow-ray traces.|Mask bit-15 on Format 53, decode Format 16 32B header, mask TLAS 0xC0, clamp scratch .max(256), & validate SHIFT_STRUCTURE (0x80) AS-slot before indirect shadow-ray traces (larp rt.rs).|
|`guest-affinity-masks`|`Hardcoded SetThreadGroupAffinity masks (placement.rs)`|Pins 5 recording threads to cores 8..12 & video to 1 core, breaking E/P-core scheduling.|Intercept SetThreadGroupAffinity & replace console core-bitmask pinning w/ Darwin QOS_CLASS_USER_INITIATED (<= P-core count) & QOS_CLASS_UTILITY (larp placement.rs + cpus.rs).|
|`guest-hdr-plane-order`|`HDR swapchain plane presentation order (planes.rs)`|HDR mode may submit UI overlay plane before HDR10 PQ scene plane.|Select base scene plane via HDR10 PQ colour_space == 12 instead of plane index 0 (larp #1146) before single-pass PQ + premultiplied UI -> linear FP16 BT.2020 EDR blit.|
|`guest-placed-view-padding`|`descriptor.rs normalize_placed_desc + #939`|Stack garbage in placed SRV/UAV padding (res words 1&13, SRV word 3, union tail preserving word 8 ResourceMinLODClamp on Texture1DArray SRV, words 12..16) mints ~4k fake shapes/s (16.7 GB leak/70m, 2x frame time).|Zero padding before shape keying, cap ownerless FIFO (1<<20), AND ALWAYS force-remake descriptor slot on placed SRV/UAV create (larp #939) or re-placed textures sharing shape render black squares.|
|`guest-recset-16bit-overflow`|`16-bit record-set capacity wrap (recguard.rs)`|Record-set container (0x30 header) stores grown capacity in a 16-bit field (u16), wrapping past 0xffe0 (~1,365 non-deduplicated type-0x1a 48B records) to 0x00e0 and corrupting 64 KiB below its buffer.|Compact oldest dead/stale records down to <= 0x8000 bytes before pushing once live + new bytes exceed 0xff00 (Gimzzy 3.0.0 default-on LARP_RECSET_GUARD=1 in defaults.rs, recguard.rs).|
|`guest-heapl-page-churn`|`Small-block CPU allocator (heap L) per-frame physical page unmap/remap churn (heapkeep.rs)`|Title unmaps and remaps ~1,765-1,781 64 KiB physical pages/sec every frame via XMemMapPhysicalPagesScatter, burning 1.0-1.7 ms/frame under xmem locks and stressing Mach VM / wineserver.|Retain empty heap-L physical pages mapped across frames (title never reads uninitialized recycled contents; Gimzzy 3.0.0 opt-in LARP_HEAPL_KEEP).|

## 4. Apple7 (M1) -> Apple11 (M6) Silicon Limits

|ID|Feature|M1|M2|M3/M4|M5|M6|Impact|
|:--|:--|:--:|:--:|:--:|:--:|:--:|:--|
|`lim-64bit-atomics`|**64-Bit Atomics (buffers & RG32Uint; NOT typeTextureBuffer)**|SW only|macOS ulong min/max|Full atomic_ulong|Full + cube-map|Full + cube-map|Oct 23, 2026 Metal Feature Set Tables: Apple8 macOS supports ulong min/max on buffers+RG32Uint; Apple9+ full atomic_ulong (cube-map Apple10+). Set MACBOX_ATOMIC_LOCKS=0 on Apple9+.|
|`lim-forward-progress`|**Compute Forward Progress Guarantee**|No|No|No|No|YES|Starts ONLY at Apple11 (M6). Never use cross-workgroup GPU spinlocks/emulated lock words on Apple7-10 (causes 812 ms / 5.47 FPS stalls).|
|`lim-fp32-denorm-inf-nan`|**FP32 Denormals & Vertex INF/NaN**|No|No|No|No|YES|M6 achieves full IEEE-754 RDNA2 parity; M1-M5 require explicit ftz/NaN guards.|
|`lim-mesh-threadgroups`|**Max Mesh Shader Threadgroups / Grid**|1,024|1,024|1,048,575|4,194,303|4,194,303|Official Apple7/8 limit is 1,024 groups; however on M1 Max / macOS 27.3 the emulated indirect mesh path executed a single merged 4,600-group draw in 0.66 ms (ForjaVI #14) - verify target macOS/chip behavior.|
|`lim-indirect-mesh-icb`|**Indirect Mesh Draws & ICB Mesh**|Driver emu|Driver emu|HW Native|HW Native|HW Native|Apple7/8 lack HW indirect mesh args; Metal driver emulates each indirect mesh draw at ~4.3-4.55 us fixed GPU cost (4,600 empty draws = 19.65 ms on M1 Max, ForjaVI #14).|
|`lim-samplers-ab-stage`|**Max Samplers in Argument Buffer / Stage**|996|996|500,000|500,000|500,000|Direct slot cap is 16 (incl. constexpr MSL samplers) on all chips; deduplicate AB samplers <=996 on M1/M2.|
|`lim-query-tex-lod`|**Query Texture LOD (image_get_lod)**|Check prop|HW Native|HW Native|HW Native|HW Native|Unlocks 65/87 refused SM 6.6 heap pixel shaders in BetterXen #878.|
|`lim-sampler-minmax-bias`|**Sampler Min/Max Reduction & LOD Bias**|Shader emu|Shader emu|Shader emu|HW Native|HW Native|M5/M6 natively accelerate D3D12 Hi-Z min/max samplers and MipLODBias.|
|`lim-depth-bounds-vertex-pull`|**Depth Bounds Test & Pre-Raster Vertex Pull**|No|No|No|HW Native|HW Native|Native D3D12 OMSetDepthBounds & GetAttributeAtVertex on M5/M6.|
|`lim-universal-compression`|**Universal Texture Compression (Compute)**|RT only|RT only|RT only|RT + Compute|RT + Compute|M1-M4 lose lossless compression if shaderWrite is set on RTs; M5/M6 compress compute writes too.|
|`lim-msaa-tex2d-imageblock`|**Max MSAA / 2D Texture / Imageblock**|4x / 16K / 128K|4x / 16K / 128K|4x / 16K / 256K|8x / 32K / 256K|8x / 32K / 256K|128 B/px/sample implicit cap & 32 KiB explicit/TG cap across M1-M6; reject 8x MSAA PSOs before compile on M1-M4 (Mullion #34); M3+ doubles implicit tile imageblock 128->256 KiB.|
|`lim-max-residency-sets`|**Max Residency Sets per Queue or CB**|32|32|32|32|32|Hard ceiling when designing per-CB useResidencySet: partitioning.|
|`lim-render-encoder-barrier-rtmesh`|**Render Encoder Barrier & RT+Mesh Mix**|Forbidden|Forbidden|Forbidden|Forbidden|Forbidden|No fragment/tile/RT barrier inside MTLRenderCommandEncoder (use pass break or [[color(n)]]); no RT function pointers in mesh pipelines.|

## 5. Verified Dead Ends (40)

- dead-clean-block-twin-fast **Blanket clean-table block reuse & untargeted TWIN_FAST (chip-dependent)** (BareMetalVI #999 (M5 Max) vs #1000 (M1 Max)): 0 hits on clean-block reuse; TWIN_FAST=1 hurt M5 Max -18% (10.64->8.77 FPS) while lifting GPU-bound M1 Lesson: Gate CPU/GPU tradeoffs by chip/bottleneck profile & verify cache hit rates. See: pat-watch-compaction, pat-depth-blit-readback
- dead-upload-budget-24 **UPLOAD_BUDGET_MB=24 combined with NMT_PAGES=1** (ForjaVI (M2 Pro 32 GB)): Dropped FPS to 7.6 (3% <5 FPS), slowed loading, & corrupted textures. Lesson: Fix write-watch contention vs arbitrarily throttling uploads. See: pat-watch-compaction, pat-bcpack-tables
- dead-high-priority-oversub **VICTORY_METAL_HIGH_PRIORITY=2 (promoting texture pool threads above P-cores)** (ForjaVI (M2 Pro, 6 P-cores)): Regressed median FPS (9.9->9.45) & spiked <5 FPS 0%->11% (10 high-prio threads on 6 P-cores). Lesson: Keep high-priority threads <= P-cores; leave detile/BCPack/audio on QOS_CLASS_UTILITY. See: pat-pe-core-qos-affinity, pat-mach-audio-xma
- dead-serial-compute-blanket **Unguarded MACBOX_METAL_SERIAL_COMPUTE=0** (MacBox #39 (M5) & ForjaVI (M2 Pro)): All-white frames on M5 (dropped auto-exposure barrier) & M2 Pro 8.8->7.1 FPS (26% <5 FPS). Lesson: Only overlap proven non-dependent dispatches; keep implicit exposure ordering. See: pat-serial-compute-direct, pat-cfg-uav-bvhbox-zero-loss
- dead-naive-mip-drop **Naive top-mip dropping on mutable textures** (MacBox #20 (closed by maintainer)): Saved 2.86 GiB (17.43->14.57 GiB), but later writes mutated omitted mips w/o refreshing views. Lesson: Only mip-drop immutable textures or use startup engine band stepping. See: hyp-band-step, pat-residency-cliff
- dead-discrete-pc-uma-port **Blindly porting discrete-GPU VRAM tricks to Apple Silicon UMA** (foxhound #586 (+22% PC) & VIctory-xmem #408): foxhound #586 worsened p95 (86->105-111 ms); xmem #408 raised CPU planning time. Lesson: Benchmark on real Apple UMA reporting p95/p99 & CPU+GPU totals. See: pat-residency-cliff, hyp-tiled-poolheap-alias
- dead-skip-compute-async-residency **Skipping compute PSOs on cold cache & ASYNC_RESIDENCY** (MacBox #47 (M5 24 GB) & ForjaVI): Skipping compute PSOs corrupted DoF/foliage; ASYNC_RESIDENCY caused title exits. Lesson: Always wait on compute PSOs (MACBOX_COMPUTE_BUDGET_MS=3000) & manage residency synchronously. See: pat-evict-offlock-reaper, pat-residency-cliff, hyp-pso-warm-cullfirst
- dead-linear-rt-aliasing **Replacing tiled Metal render targets with linear pool views (BAREMETAL_TARGETS_IN_TITLE=1)** (BareMetalVI #993 (240s A/B)): Median FPS collapsed 4.0->1.5 (world entry 109->149 s) for only ~300 MiB saved. Lesson: Keep native tiled RTs for TBDR compression; use tiled MTLHeapTypePlacement aliasing. See: pat-minimal-tex-usage, hyp-tiled-poolheap-alias
- dead-cb-oversplit-4gb-cap **Over-splitting command buffers (PASSES_PER_BUFFER=8) & tight 4 GB texture cap on 24 GB** (BareMetalVI #1000 (M1 Max 32 GB) & #993 (M5 Pro 24 GB)): 57->92 CBs clocked M1 Max GPU down 1,050->780 MHz (4.35->2.83 FPS) Lesson: Feed GPU w/ fewer, larger CBs & log GPU MHz alongside FPS. See: bn-shared-metal4-cbs-indirect, bn-ft-metalvi-cbs, hyp-mtl4-allocator-fillclose
- dead-dense-icb-4gb-arena **>4 GiB zero-copy arena views, blind external GC & dense ICBs (>25-42% active)** (Bloodborne 0.5.5, shadPS4 #4877, MoltenVK #2898 / mach9 #61): >4 GiB zero-copy views froze macOS; shadPS4 GC scanned ineligible assets freeing 0 B Lesson: Use bounded copies >4 GiB, skip ineligible GC entries, gate ICB to sparse batches. See: pat-icb-indirect, hyp-root-indexed-residency
- dead-heldwork-texback-pair **Combining aggressive held-work polling/trap rewrites (#40) with MACBOX_TEXTURE_BACK=1 blindly** (MacBox GDK #40 (M5 Max 48 GB, Dec 4)): Each works alone (13-16 FPS), but combined halved FPS (9-14->5-8) or hit 0.2-0.4 FPS (3-6 s GPU gaps). Lesson: Regression-test fence/readback & early-wake/trap-rewrite pairs together. See: pat-depth-blit-readback
- dead-pc-vram-scaffolding **Copying discrete-PC VRAM/PCIe scaffolding (shadow.rs, 80% spillover, 256 MiB sparse, 256 GB caches, dynamic stream shrink, LARP_COPY_SCATTER, SPARES_ROOM=64)** (larpcity/larp UMA architecture audit): Shadowing/staging/80% spillover/LARP_COPY_SCATTER (host/scatter.rs) dup DRAM into ~13.7 GiB cliff Lesson: MTLStorageModeShared <4 GiB, tiled MTLHeaps (1-2 spares) + band step, <=8 GiB F_NOCACHE caches. See: pat-residency-cliff, hyp-band-step, hyp-destinations-bitmask
- dead-8-rec-threads-madvise **Scaling recording threads 5 -> 8 on 4-6 P-core Macs or porting DiscardVirtualMemory to madvise(MADV_FREE)** (ForjaVI & nxnative Darwin tests vs larp subrender.rs/streamed.rs): 8 threads oversubscribe 4-6 P-core Macs; mprotect(PROT_NONE)+madvise(MADV_FREE) frees 0 B on Darwin. Lesson: Cap recording <= P-cores; reclaim CPU pages via 16 KiB mmap(PROT_NONE, MAP_FIXED). See: pat-pe-core-qos-affinity, trap-madvise-darwin
- dead-unthrottled-span-prune **Unthrottled per-refresh span pruning (SPAN_PRUNE=1)** (BareMetalVI #1005): Adds ~137 ms CPU/frame once tracked spans exceed IDLE_SPANS by rescanning every refresh. Lesson: Rate-limit or bucket-index span pruning incrementally. See: hyp-destinations-bitmask, pat-watch-compaction
- dead-blind-eviction-quotas **Blind eviction quotas counting non-evictable or subsumed live entries** (BareMetalVI #8 & MacBox #84): COLD_HEAP_EVICT killed live bindless textures; budget.live counted RTs/depth Lesson: Gate eviction on read marks; exclude RTs/depth & subsumed spans. See: pat-evict-offlock-reaper, hyp-root-indexed-residency
- dead-legacy-finite **Unchecked LEGACY_FINITE / forcing finite-only FP math globally** (larpcity/larp (levers.rs audit)): Global finite-only math breaks shaders relying on NaN/Inf propagation in lighting/tonemapping. Lesson: Use guarded LEGACY_NEUTRAL / MINMAX_NONZERO or per-MRT colour-guard clamping. See: pat-cfg-uav-bvhbox-zero-loss, hyp-fnconst-colour-guard
- dead-tile-balance-cap **Arbitrary tile/work-balance cap on compute & render scheduling** (larpcity/larp scheduling audit): Artificial tile/work-balance caps starve active passes & add jitter w/o lowering peak GPU ms. Lesson: Use P/E-core QoS budgeting & frame-leased allocators instead. See: pat-pe-core-qos-affinity, hyp-mtl4-allocator-fillclose
- dead-dstorage-same-hash **Skipping DirectStorage / BCPack requests solely on matching source hash** (larpcity/larp (dstorage/store.rs audit)): Skipping uploads on matching source hash alone leaves stale/mismatched destination mips/views. Lesson: Key caches on decoder version + full destination descriptor/mip identity. See: pat-bcpack-bc7-shift, hyp-destinations-bitmask
- dead-clamp-mesh-65535 **Blindly clamping indirect mesh dispatches to 65,535 or dropping (n,0,0) records** (MacBox #66 & Apple Feature Tables): Dropping (n,0,0) creates black sand; 65,535 exceeds M1/M2 1,024-group mesh cap Lesson: Use indirect.rs::guard() (min(g.x,65535u),1,1), split >1,024 M1/M2 grids, See: pat-indirect-pass-split-1dmesh, hyp-indirect-watchdog-clamp, err-indirect-mesh-clamp, lim-mesh-threadgroups
- dead-quad-targetset-prewarm **Exhaustive Cartesian quad / render-target-set prewarming (6,924 redundant PSOs)** (larpcity/larp (pipeline/make.rs)): Cartesian quad/target-set prewarm bloats to 6,924 PSOs, wasting GBs RAM & startup minutes. Lesson: Deduplicate exact quad keys (~451) + prewarm-drop/skip-on-disk. See: hyp-pso-warm-cullfirst
- dead-watchdog-kill **Disabling or killing the title/GPU hang watchdog instead of fixing blocking locks** (BetterXen #879 & BareMetalVI lock audits): Disabling hang watchdogs turns lock stalls into silent unkillable ?E kernel freezes. Lesson: Fix lock ordering (drop remap_lock before D3D12) & clamp corrupt indirect counts. See: bn-ft-prep-mullion-deadlock, bn-native-title-lock, hyp-indirect-watchdog-clamp
- dead-console-bvh-rehydrate **Rehydrating/caching raw console-layout BVH blobs across frames without invalidation** (larpcity/larp (rt.rs) & MacBox #71): Reusing raw console BVH blobs breaks AS pointers -> night RT green tint or faults. Lesson: Decode Format 16/53, batched Metal AS compaction + xmem #429 invalidation, missed_va. See: pat-hwrt-tlas-fast-intersect, guest-bvh-formats, pat-rt-descriptor-remirror
- dead-lazy-physical-sections **Lazy physical-section residency & 64 MiB chunk splitting** (MacBox #58/#94 (filiph07, M4 Pro 24 GB)): Lazy physical sections & 64 MiB chunking failed: 63/63 chunks of 3,977 MiB mapped a page in 60 s. Lesson: Do not split physical sections lazily; cut 5.6 GB live textures/RTs or step bands. See: hyp-band-step, hyp-tiled-poolheap-alias
- dead-float-emu-plain-m1 **Blanket FLOAT_EMU=plain stripping denormals, signed-zero & sin/cos on M1** (ForjaVI #13 (Animacustoms, M1 Max 32 GB)): VICTORY_FLOAT_EMU=plain (denormal, signed-zero, sin/cos) gave 0% gain (13.17 vs 13.20 FPS) as Metal Lesson: Target v_mul_legacy_f32 specifically rather than blanket-stripping float ops. See: pat-cfg-uav-bvhbox-zero-loss
- dead-present-thread-memwalk **Synchronous working-set/memory-footprint walk on present thread (250 ms)** (larp #1000 (overlay/perf.rs) + Apple task_info docs): Querying PrivateWorkingSetSize (Wine HUDs) or task_info(TASK_VM_INFO)/mach_vm_region on present every Lesson: Sample memory on 1 Hz QOS_CLASS_UTILITY background thread; read relaxed AtomicU64 on present. See: pat-pe-core-qos-affinity
- dead-dedicated-tex-vs-heap **Dedicated allocation per streamed texture instead of 32 MiB heaps (+ staging/wrap-churn tuning)** (MacBox #58 (filiph07, M4 Pro 24 GB)): Saved 0.4 GiB but caused ~2,400 residency adds/5 s, spiked GPU idle 35 -> 129 ms/frame, Lesson: Keep texture heaps and cut total resident bytes (texture/RT heaps) See: pat-residency-cliff, hyp-band-step, hyp-tiled-poolheap-alias
- dead-display-sync-off **CAMetalLayer.displaySyncEnabled = NO (VICTORY_METAL_DISPLAY_SYNC=0)** (ForjaVI (M5 Pro 24 GB, 165 Hz)): Crashed median FPS 25.1 -> 14.8 and caused title crashes. Lesson: Keep displaySyncEnabled = YES and use a 120 Hz ProMotion presentation link. See: pat-retina-metalfx, pat-hdr-edr-compose
- dead-global-fragment-fence **Global waitForFence:beforeStages:MTLRenderStageFragment, barrier-state wait & pointer-eq pass merge** (ForjaVI #13 (Animacustoms, M1 Max 32 GB)): Global fragment fence triggers OutOfMemory->PageFault->black screen in ~1m Lesson: Require per-resource dependency tracking (or parentTexture+mip+slice attachment matching). See: pat-serial-compute-direct, bn-shared-wave64-hwrt-ir
- dead-eyeball-timestep-rcpps **Eyeballing FPS with VICTORY_TIME_STEP_MAX=0.25 & NEON LUT rcpps/rsqrtps** (ForjaVI #12 & BareMetalVI #894): Comparing ports by eye with VICTORY_TIME_STEP_MAX=0.25 is invalid (real-time ground speed masks ~9 FPS) Lesson: Always report warm A/B/B/A native frame times (idle-cinematic loop ±1% variance) and keep See: pat-pe-core-qos-affinity
- dead-auto-taa-bypass-upscaler **Auto-forcing title taa=0 when an external upscaler (MetalFX/DLSS/FSR/DittoSR) is active** (larpcity/larp #1691 (e6f4f6c47)): Automatically forcing taa=0 when an external upscaler (DLSS/FSR/DittoSR/MetalFX) is active was reverted: Lesson: Leave title taa at default when routing through FidelityFX mode 7 / MetalFX See: pat-retina-metalfx
- dead-pause-wfe-aio-amx **PAUSE->WFE, POSIX aio/kqueue, cold mmap & AMX for bandwidth GEMV** (playport 0162/0163 & deltafin appleHw.md): PAUSE->WFE quintupled >150 ms hitches (3-4->18-26, p99 108->175 ms); cold mmap ran 0.66 GB/s, Lesson: Lower PAUSE->YIELD, stream via 4-8 thread F_NOCACHE pread into [MTLBuffer contents], See: pat-shared-tdp-passive-sync, pat-directstorage-pread, pat-arm64-neon-helpers
- dead-tso-arm-dualview-macos **Porting tso-arm dual-view page protocol to macOS** (DustinHab/tso-arm & oryon-tso): Requires 4 KB pages (Darwin 16 KiB -> 4x false sharing), caps at 11-15 threads before falling back, Lesson: Use stock macOS 26.5+ thread_set_x86_64_compat() on entitled builds, See: hyp-post-rosetta-hwtso-twotrack, hyp-arm64-fpcr-ah-aot
- dead-spirv2air-frontend-gen9 **Using spirv2air's SPIR-V translator frontend as-is for Xbox Series / PS5** (xenios-jp/spirv2air op-coverage audit): Rejects 8/16/64-bit types, matrices, RWTexture, OpMemoryBarrier, 64b/float atomics, Lesson: Extract ONLY its 141.2 KiB airbc+airkit+metallib writer under your own IR, See: pat-cold-msl40-builtins, hyp-direct-air-and-nax-frontier
- dead-ane-skinning-bc7-iokit-m1 **Offloading dynamic skinning/cloth or BC7 to ANE, direct IOKit ANE & M1 HWX** (maderix/ANE, tmc/apple v0.6.21 & Basalt): ANE bakes weights immutably; BC7 is fixed-function GPU HW; W8A16 0x gain; direct IOKit AMFI-kills Lesson: Use public MTLFXTemporalDenoisedScaler / GPU NAX on M5/M6 and standard Metal compute/samplers. See: hyp-rrdecode-metalfx-denoised, hyp-direct-air-and-nax-frontier
- dead-bolt-macho-ghccc-spill **LLVM BOLT on Mach-O, ghccc AArch64 TCO & BareMetalVI ABI/write-set spill** (LLVM #72205 & BareMetalVI #912 (4cf1caee)): Upstream llvm-bolt is Linux ELF-only; AArch64 canGuaranteeTCO rejects ghccc Lesson: Use Clang PGO + Apple ld -Wl,-order_file for 192 KiB L1i layout, See: hyp-post-rosetta-hwtso-twotrack, pat-arm64-neon-helpers
- dead-pc-micro-passes-d3dmetal **M4 Max negative-result blacklist: SM 6.2 f16, Wave32 barrier strip, wide-load fold, 256-commit merge & 1:1 DXIL->HLSL** (larp-macos 5e39f95 (M4 Max 128 GB, Wine 26.3 + D3DMetal 4.0b3)): Lowering SM 6.2 f16 (14.5->13.4 FPS), Wave32 barrier strip (0%), wide-load fold (0%), Lesson: Target tiled shadow programs, ray-resolve compute, and barrier scope instead of DXIL See: pat-cfg-uav-bvhbox-zero-loss, pat-apple-gpu-codegen-hygiene
- dead-inline-ntc-uma-scatter **Per-pixel inline NTC decode in translated shaders & GPU compute scatter for CPU-produced UMA writes** (Apple Silicon UMA & M5/M6 NAX TensorOps architecture audit): Inline NTC fails even on M5/M6 NAX (uncorrelated BCn breaks 32x32 matmul2d tiles) Lesson: Use native TMU BC1-7/ASTC + Placement Sparse; zero-copy MTLStorageModeShared rings for See: pat-bcpack-tables, trap-mpp-tensorops-ane-gates, hyp-descriptor-lock-shatter
- dead-silent-force-opaque-cuts **Global FORCE_OPAQUE on alpha-test foliage/hair or silent TMax/volumetric cuts sold as zero-loss** (RT Tier A/B/C integrity audit (macOS Metal RT)): Global RAY_FLAG_FORCE_OPAQUE turns foliage/hair solid (-33% pass time) Lesson: Use assume_geometry_type(triangle) ONLY in Tier A when procedural AABBs==0 & certified opaque. See: pat-bvh-lanes, pat-hwrt-tlas-fast-intersect
- dead-dxc-o0-and-f16-overlap **DXC -O0 large compute compile & ARM64 FG_OVERLAP / MERGE_TARGETS / NATIVE_F16** (BetterXen #901/#904 (Mullion v0.5) & rustory-vi 6dc5e48 (Pure ARM64)): DXC -O0 bloats DXIL 3x (~1.5 MB), exploding Metal PSO compile 1.6->13.1 s Lesson: Use background -O3 prewarming 45-163 s ahead (#904); keep FG overlap/merge/f16 opt-in. See: pat-mullion-spec-bg, pat-native-f16-mvk
- dead-skip-pso-draws-and-heap-unwatch **Skipping async-PSO draws, NMT_PAGES=heaps, per-index descriptor skip & FORCE_NON_OPAQUE callbacks** (mullion #541/#543, srt54558 #158/#153, BareMetalVI #1023): Skipping async-PSO draws corrupts frames/queries (#541/#543 rejected) Lesson: Use CreateComputeShader prewarm + cores-1 pool (#540/#542), split locks (#109), See: pat-cpu-offlock-pace-remirror, pat-hwrt-tlas-fast-intersect, pat-watch-compaction

## 6. Quarantined PC->Mac Hypotheses & Moonshots (19 — A/B Required)

### Tier 2 — PC->Mac Hypotheses `[PC-Proven / Mac-Untested]`

#### hyp-readers-opt-ir — O(N) Readers::of + 6-pass IR cleanup (opt.rs; see shaders-air-agx) [Medium|M1-M6]
- Anchor: larpcity #2233/#1769: -39% Wave32 xlat (201.8->122.9 s, 8-job -46% on 19,077 shaders). | Exp: -30-55% cold xlat CPU ms & leaner MSL/AIR (details in shaders-air-agx).
- Mech: O(N) Readers::of + DEAD/FOLD/REUSE/FACTS/LOADS/FIXED, zero-alloc InstSet GVN, flat post-doms, | Caveats: Never promote title SRVs to FIXED in buffer-writing shaders. | Guide: /playbook/guides/shaders-air-agx.md
- Test1h: ~26k shader xlat+compile A/B M4/M5 + 1h parity.
#### hyp-wave64-simd32-stack — wave_local SIMD32 prover + symbolic whole-wave wave.rs + loop-aware made.rs/alike.rs [Medium-High|M1-M6]
- Anchor: Collapses Wave64 LDS emu -> Wave32 on larp. | Exp: Lower compute/RT GPU ms via native simd_* ops.
- Mech: wave_local (scalar_made/lds_left_out/half_atoms) + loop-aware made.rs/alike.rs + wave.rs -> simd_* + Rule::LanePairs on SIMD32 fixing 16x16 | Caveats: Keep pat-wave64-halves if incomplete; guard ballots (err-kk-wa3-ballot),
- Test1h: 371+ shaders + 1h M4 Max/M5 Pro world+RT A/B: GPU ms & popping.
#### hyp-unspill-deadwave — SGPR-spill web virtualization (ir.rs::unspill) & dead-wave-safe s_cbranch_execz stripping [Medium|M1-M6]
- Anchor: SGPR-spill virtualization & proven-safe s_cbranch_execz stripping in larp. | Exp: Prevents EXEC==0 2.0 s GPU watchdog hangs & cuts register pressure.
- Mech: ir.rs::unspill + site_pairs; strip s_cbranch_execz only when stalls/ways/unfit rule out EXEC==0 loops. | Caveats: Unsafe stripping trips 2.0 s GPU watchdog; verify M1/M2 spills (err-kk-wa19-spill).
- Test1h: 1h heavy compute/RT stress on M1/M2 & M4/M5 confirming 0 watchdog resets.
#### hyp-pso-warm-cullfirst — Prewarm-drop graphics PSOs + LARP_WARM=used + compute-first + quad dedup + cullfirst.rs + STUCK_LEFT [Low-Med|M1-M6]
- Anchor: -11.7 GB RAM (~95k idle PSOs), -43-47 s boot, quad dedup 6,924->~451 on PC. | Exp: -3 to -11 GB PSO RAM on 16-24 GB & faster warm boot/culling.
- Mech: Cull-first + deferred compile, 1-by-1 catalog (#1240), per-key Flight mutex (#687), skip blocking quad variants (#1640), | Caveats: Filter vertex-only PSOs; NEVER use os_proc_available_memory on macOS
- Test1h: 1h cold/warm boot & world A/B 16 GB M4/M5: resident RAM, boot s, 0 DoF/foliage loss.
#### hyp-descriptor-lock-shatter — 128 B published-span cache, versioned heap_buffers, root-view dirty bitmask & MTL4ArgumentTable snapshots [Medium-High|M1-M6]
- Anchor: Shatters descriptor lock & 12.5k-draw CPU wall in larp host.rs & stage.rs. | Exp: Cuts 32+ ms/frame descriptor & CPU draw-wall cost inside BareMetalVI's ~110-156 ms
- Mech: Published-span cache (versioned heap_buffers), root-view dirty bitmask, VB/IB dedup, MTL4ArgumentTable snapshots, align(128) seqlocks. | Caveats: 16k x 128 B = 2 MiB locks can hurt low-contention cache | Guide: /playbook/guides/cpu-wall-hle-offloads.md
- Test1h: 1h A/B BareMetalVI/VIne: descriptor ms, 0 GPU faults, clean epoch reclaim.
#### hyp-mtl4-allocator-fillclose — Per-thread frame-leased MTL4CommandAllocator Taken/Lease pooling + close-time transient fills [Medium|M1-M6]
- Anchor: allocators.rs Taken/Lease + fillclose.rs close-time fills. | Exp: -20+ GB Metal 4 allocator bloat & -50 to -85 ms submit CPU.
- Mech: Frame-lease MTL4CommandAllocator/thread (drop empty CBs, reset post-GPU) + close-time fills. | Caveats: Avoid CB over-splitting (57->92 CBs clocked M1 Max down, #1000); MTL4CB does not retain.
- Test1h: 1h A/B BareMetalVI/Mullion: allocator MB, CBs/frame, GPU MHz & submit ms.
#### hyp-tiled-poolheap-alias — Physical-page-overlap tiled heap aliasing in MTLHeapTypePlacement (poolheap.rs) [Medium|M1-M6]
- Anchor: -63.9% alias-pool RAM (1,072->387 MiB on 530; -1.17 GiB on 644) keeping tiled layout. | Exp: -0.5 to -1.2 GiB transient pool RAM on 16-24 GB keeping TBDR.
- Mech: Match tile pool bytes to 4 MiB/2 MiB heaps; poolheap.rs::lay_out + makeAliasable/ResourceAlias; 64 KiB Rosetta align; LARP_TEX_BEFORE_LOCK. | Caveats: Exclude persistent Depth/Stencil; NEVER copy PC 64 spare heaps (4 GiB) to 16-24 GB UMA.
- Test1h: 1h 16-24 GB driving A/B: pool wired MB, TBDR FPS & 0 alias glitches.
#### hyp-band-step — Startup engine streaming band step -1/-2 (cardmem.rs) instead of backend mip-drop [Low-Med|M1-M6]
- Anchor: ~75% less nearby streamed-texture RAM per band step in cardmem.rs (0 mip corruption). | Exp: 2-4 GB texture relief on 16-24 GB below ~13.7 GiB cliff.
- Mech: Step title texture streaming band down 1-2 levels at startup so engine manages views coherently. | Caveats: NEVER shrink stream budget dynamically at runtime (10k+ retries/frame)
- Test1h: 1h 16 GB M4/M5 driving A/B tracking wired peak, retries/frame & 0 corrupt mips.
#### hyp-movrel-waterfall — Single-block M0 VGPR waterfall collapse (see shaders-air-agx) [Medium|M1-M6]
- Anchor: Collapses M0-relative VGPR waterfalls pre-MSL. | Exp: Drops per-lane serialization in dynamic-indexed shaders (details in shaders-air-agx).
- Mech: Convert M0-relative VGPR indexing to log2(N) binary select trees. | Caveats: Audit loop side effects; watch M1/M2 spills (err-kk-wa19-spill). | Guide: /playbook/guides/shaders-air-agx.md
- Test1h: 1h foliage/compute A/B M1/M2 & M4/M5: GPU ms & 0 spills.
#### hyp-indirect-watchdog-clamp — Reactive compute clamp (indirect.rs::guard()) + barrier widening (barriers.rs::Read::widen) [Low-Med|M1-M6]
- Anchor: Zeroes draws >=1<<23 & mesh >65535 on PC. | Exp: Stops corrupt indirect counts tripping 2s GPU watchdog w/o black sand & cuts
- Mech: Compute pass pre-clamping indirect counts <=MAX_PER_CMD / <=65535; split oversized multi-draw ICBs; keep CPU fallback. | Caveats: Keep valid (n,0,0) mesh (err-indirect-mesh-clamp); M1/M2 max 1,024 groups
- Test1h: 1h near-camera sand + world A/B M4 Max/M5 Pro: 0 watchdog kills & 0 black sand.
#### hyp-destinations-bitmask — 32-bucket bitmask index + mutex-free heaps + 8 GiB F_NOCACHE ring (see darwin-io-tdp-runtime) [Low-Med|M1-M6]
- Anchor: 32-bucket bitmask + mutex-free CreateHeap + F_NOCACHE ring cache. | Exp: Cuts watch/prune ms & repeat BCPack decodes (details in darwin-io-tdp-runtime).
- Mech: 32-bucket interval bitmask + mutex-free heaps in @autoreleasepool + <=8 GiB F_NOCACHE ring. | Caveats: Cap <=8 GiB F_NOCACHE; avoid dead-dstorage-same-hash.
- Test1h: 1h driving A/B 16-24 GB M4/M5: watch/prune ms, heap stalls, SSD writes & p99.
#### hyp-gpu-guest-descriptors — GPU-side Metal guest descriptor translation (#46) + exact compute hazard/dependency elision (#681) + subresource sync (#14) [High|M1-M6]
- Anchor: BareMetalVI 36930a809: targets 32 ms CPU remirror & ~17 ms compute-barrier idle. | Exp: -20 to -32 ms CPU submit time + safe barrier elision (see cpu-wall-hle-offloads).
- Mech: Batch GPU upload into 128 B align(16) ring + MTLBuffer GPU writes; track 2D/3D dirty ranges + clear unused slots. | Caveats: Live-world A/B pending; keep aliases & raw bindless conservative in PoolRanges
- Test1h: 1h warm A/B on M1 Max / M5 Pro: remirror ms, GPU MHz, 0 compare_guest mismatches.

### Tier 3 — Apple Silicon Moonshots `[Moonshot Hypothesis]`

#### hyp-root-indexed-residency — Draw-time CPU bindless resolution (RootIndexedView) feeding exact LRU read marks & per-CB residency [High|M1-M6]
- Anchor: Fixes BareMetalVI #8 (live bindless eviction) & residency cliff. | Exp: Safe 16-24 GB eviction w/ 0 killed bindless textures & tighter per-CB residency.
- Mech: Resolve bindless indices CPU-side at draw/dispatch for exact Store::trim marks & <=32/CB useResidencySet:. | Caveats: Retain indirect descriptor tables conservatively; hard cap <=32 sets/CB.
- Test1h: 1h driving 16 GB M4/M5: 0 evicted live bindless textures & lower wired RAM.
#### hyp-fnconst-colour-guard — Per-MRT MTLFunctionConstantValues Colour Guard saturating RG11B10Float/RGBA16Float exports [Low-Med|M1,M2,M3,M4,M5]
- Anchor: Stops M1-M5 HDR +/-Inf & NaN exports from poisoning MetalFX Temporal history. | Exp: Eliminates NaN/Inf black squares in MetalFX Temporal & bloom w/ 0 cost on R32Float.
- Mech: Per-MRT MTLFunctionConstantValues clamps +/-Inf/NaN on RG11B10Float/RGBA16Float & compiles out on R32Float. | Caveats: Needed on Apple7-10 (M1-M5); M6 has full IEEE-754 vertex Inf/NaN parity.
- Test1h: 1h MetalFX + HDR night A/B on M1-M5 checking MTL_HUD_ENABLED=1 NaN flags & GPU ms.
#### hyp-rrdecode-metalfx-denoised — G-buffer decode compute pass (rrdecode.rs) -> Apple MTLFXTemporalDenoisedScaler [High|M3,M4,M5,M6]
- Anchor: Offline G-buffer decode -> denoiser on PC. | Exp: Offloads SW RT denoising to MetalFX / M5 Neural Accelerators.
- Mech: Decode normal/roughness/albedo (rrdecode.rs), wire camera/jitter/MV to MTLFXTemporalDenoisedScaler / MTL4FXTemporalDenoisedScaler. | Caveats: Measure public MetalFX/MTL4 ML FIRST before private ANE (5.271 ms p99,
- Test1h: 1h RT camera-pan A/B M4 Max/M5 Pro: GPU ms & ghosting.
#### hyp-posfetch-a10-vertexpull — UMA zero-copy BLAS reads vs perPrimitiveDataBuffer + Apple10 vertex pull (see rt-bvh-metalfx-denoised) [Medium|M3,M4,M5,M6]
- Anchor: posfetch.rs BLAS reads + Apple10 vertex pull / BETWEEN_DRAWS. | Exp: Cuts BLAS vertex dup on UMA & speeds M5/M6 fetch (details in
- Mech: Track BLAS MiB; A/B UMA zero-copy vs perPrimitiveDataBuffer & Apple10 vertex pull. | Caveats: Apple10+ (M5/M6) only; avoid BETWEEN_DRAWS DVFS clock-down. | Guide: /playbook/guides/rt-bvh-metalfx-denoised.md
- Test1h: 1h RT+geo A/B M5 Pro/Max: BLAS MiB, GPU ms & pass splits.
#### hyp-arm64-fpcr-ah-aot — ARM64 AOT FEAT_AFP (FPCR.AH) hardware NaN parity, LRCPC2 (-mcpu) & second compute queue (BAREMETAL_SIDE_QUEUE) [Medium-High|M2,M3,M4,M5,M6]
- Anchor: Diff-tested vs Rosetta 2 in BareMetalVI (#904/#906); live-world A/B pending. | Exp: Cuts nanfix_* overhead on M2+, LRCPC2 insns, & compute overlap on
- Mech: Set FPCR.AH (bit 1) on M2+ guest entry; -mcpu=apple-m4 for ldapur/stlur; optional side MTLCommandQueue via MTLSharedEvents. | Caveats: M1 lacks FEAT_AFP (sysctl gate); #912 TSO=relaxed gave +0.2 FPS vs NEON +18%. | Guide: /playbook/guides/aot-hw-tso-post-rosetta.md
- Test1h: BAREMETAL_LIFT_FPCR_AH=check (0 mismatches) + 1h M2/M5 A/B.
#### hyp-post-rosetta-hwtso-twotrack — Post-Rosetta (macOS 28) two-track HW TSO: stock thread_set_x86_64_compat vs ad-hoc sogen Micro-HVF [High|M1-M6]
- Anchor: oryon-tso M3 Pro ldapr/stlr 2.58x; srt54558 #89 M4 Max 4K A/B (ARM64 Wine 12 + FEX ARM64EC vs Rosetta: +5.3% avg | Exp: Drops ~2x SW TSO tax + enables 4 KiB pages post-Rosetta (see
- Mech: Signed: thread_set_x86_64_compat(1) on guest threads ONLY (never Metal encode) + 4k spawn + -Wl,-x86_64_layout_emulation | Caveats: com.apple.developer.cross-architecture-support requires PAID Apple Dev + UDID profile | Guide: /playbook/guides/aot-hw-tso-post-rosetta.md
- Test1h: 20M-iter SB/MP/LB/IRIW litmus (0 fails) + warm A/B/B/A comparing SW strict vs HW TSO vs
#### hyp-direct-air-and-nax-frontier — Direct in-process AIR/MTLB emission (DXMT / 141 KiB airbc) + M5/M6 NAX tensor_inline & ANE reality check [High|M1-M6]
- Anchor: DXMT & spirv2air (141.2 KiB) emit unsigned MTLB; M5 Max NAX matmul2d 22.5 us; M4 Max ANE 0.943 ms | Exp: Drops MSL frontend XPC on NIR/SPIR-V; public MTLFXTemporalDenoisedScaler + inline
- Mech: Emit 88-byte unsigned MTLB + pre-backend passes; benchmark MTLFXTemporalDenoisedScaler / MTL4MachineLearningCommandEncoder & M5/M6 | Caveats: Direct AIR still hits MTLCompilerService cold; private ANE broke a signal type on macOS 27.2.1 | Guide: /playbook/guides/shaders-air-agx.md
- Test1h: 4-arm shader bench (MSL vs MSC vs direct AIR vs archive); ML bench <2 ms p99 under live render.

## 7. Architecture Ceilings & Diagnostics

|ID|Stack|30 FPS Today|16 GB|Long-Term|Joint ROI|
|:--|:--|:--|:--|:--|:--|
|`arch-pure-arm64-metal`|**Pure ARM64 AOT + Direct Metal** (BareMetalVI, StrongMetal, shitisix, VIvid)|3rd (1st Native) - BareMetalVI 10-18 (M5 Pro), 11.4-11.9 (M4 Pro), 10m M5 Max.|Best - 9.4 GB wired on M1 16 GB (25m freeze-free, RESIDENCY_SETS=1).|Highest - 0 Rosetta/Wine, full UMA, survives macOS 28; needs off-TITLE + HWRT.|Split the ~110-156 ms CPU lock onto Metal 4 per-thread allocators + 64-stripe align(128) descriptors; test per-CB useResidencySet: on #811/#812.|
|`arch-hybrid-wine-direct-metal`|**Hybrid Wine + Direct Metal (Unix-Call Bridge)** (MacBox GDK, ForjaVI, MetalVI)|1st - MacBox 20-30 FPS (M4 Max), 23 (M6), 11.4 RT (M4 Pro 24G), ~22 (M5 24G).|Hard - Wine world heap ~17-18 GB; 24 GB practical floor unless 5.6 GB textures cut.|High near-term; Rosetta 2 deprecation (macOS 28) is main multi-year risk.|Land watch.rs alias compaction (#58), guarded bvh_lanes (+40% RT), MACBOX_HALVES_ORDER=1, decoupled Retina/MetalFX scaling, + shared shader lowering.|
|`arch-hybrid-wine-d3d12-dll`|**Hybrid Wine + D3D12-on-Metal DLLs** (VIne (victory-d3d12 + winemetal); open-source reference: 3Shain/dxmt (airconv DXIL->AIR + src/d3d12 WIP))|4th - VIne 4.10 FPS (M5 16G); Mandy ~2 FPS; VIa 1-3m wired stop.|Moderate - VIa 12-13.5 GiB; VIne ~974 MB < D3DMetal on M5 16G.|High on M3+ (HWRT/Mesh) if Win32->Metal stays thin & avoids D3D12->Metal copy.|Drop D3D12->Metal serialization, add 32 KiB mesh splits & residency budgets (pat-residency-cliff).|
|`arch-wine-d3dmetal-mullion`|**Wine + D3DMetal 4 / Wine + Mullion** (3r1-MetalBridge (D3DMetal 4), BetterXen + dttdrv/mullion v0.5, Mach9/Protium (ARM64 + FEX + KosmicKrisp))|2nd (Conditional) - 3r1 30.25-41.3 FPS (n=1, 540p); Mullion/BetterXen 3D WIP.|Split - D3DMetal (~17-18 GB) heaviest; Mullion unified mem (5.6 GB intro) promising.|Split - Closed D3DMetal misses mach_vm_remap aliases; Mullion + Metal 4 scales better.|Contribute to dttdrv/mullion v0.5 (D3D12 FL 12_2, SM 6.8, Metal 4, DLSS->MetalFX, mesh-shader conservative rasterizer), KosmicKrisp (Vulkan 1.4), & macOS 27 cross-arch+FEX.|

### Runnable CLI & Env Vars

- **`diag-metalperftrace` (metalperftrace (macOS 27, WWDC26-388)):** `metalperftrace collect /tmp --last 5m && metalperftrace overview --aggregate --json` — Retroactive 5-min/multi-hour OS trace isolating GPU clock throttling (~95s fan ramp) vs residency re-wiring vs CPU waits with 0 pre-setup.
- **`diag-gpucapture-gpudebug` (gpucapture + gpudebug CLI (macOS 27, WWDC26-357)):** `gpucapture --help && gpudebug --help` — Headless GPU frame capture and binding/buffer/dispatch inspection for headless/AI debugging without Xcode GUI.
- **`diag-metalfx-hud` (MetalFX HUD Live Overrides (macOS 27, WWDC26-357)):** `MTL_HUD_ENABLED=1` — Visualizes MetalFX exposure, flags out-of-range jitter red, and flips jitter/motion-vector sign live at runtime (30-second diagnostic for DoF/temporal ghosting).
- **`diag-bcpack-bench` (Synthetic BCPack BC7 Benchmark (MacBox #55)):** `cargo test --release -p gdk-formats bcpack_throughput -- --ignored --nocapture` — Zero-game-asset microbenchmark to validate single-thread cache-local tables vs 2-worker decode on M1-M6 before touching streaming queues.
- **`diag-macbox-metal-stats` (Commit-to-GPU-Start Gap Telemetry (MacBox #49)):** `MACBOX_METAL_STATS=1` — Separates late CPU commits from timely commits stalled behind queued GPU work or background presentation throttling (180-800 ms gaps).
- **`diag-archive-readonly` (Read-Only Pipeline Archive A/B Lock (MacBox #86)):** `MACBOX_METAL_ARCHIVE_READ_ONLY=1` — Loads warm MTLBinaryArchive without background shard serialization noise during A/B tests.
- **`diag-physical-wrap-stats` (Physical Section & Wrap-Age Resident Breakdown (MacBox #94)):** `MACBOX_PHYSICAL_MAP_STATS=1 MACBOX_METAL_STATS=1` — Logs per-section mapped 64/256 MiB chunks and wrap_age reclaimable idle bytes before designing residency/eviction cuts.
- **`diag-ioreg-ioaccelerator` (IOAccelerator Alloc System Memory & Kernel Start Gap (MacBox #58)):** `ioreg -c IOAccelerator -r | grep -E 'Alloc system memory|In use system memory'` — Tracks real GPU driver allocation vs recommendedMaxWorkingSetSize (~13 GiB -> 35-47 ms idle vs ~17.1 GiB -> 100+ ms idle on 24 GB M4 Pro); pair with MTLCommandBuffer kernelStartTime vs commit to spot 260-390 ms pre-driver waits.

### Instrumentation Recipes

- **`diag-framewaits-sleep` (Guest Sleep(ms) Return-Address Profiler (larp framewaits.rs pattern)):** Log (caller_site, calls, asleep_ms, tight_loop_gap<100us) per frame — 60-line interceptor exposing every guest Sleep(0)/Sleep(1) tight-poll loop causing XNU E-core demotion (BareMetalVI #953) before converting to os_sync_wait_on_address.
- **`diag-passes-between-draws` (MTLRenderCommandEncoder Break Taxonomy & BETWEEN_DRAWS Audit (larp passes.rs)):** Count encoder closes by reason (copy, resolve, compute, alias, indirect, BETWEEN_DRAWS) + GPU MHz — Identifies avoidable TBDR tile store/load splits before merging encoders, while guarding against CB over-splitting DVFS clock-downs (BareMetalVI #1000).
- **`diag-posfetch-accounting` (BLAS Prebuild/Compacted MiB & Vertex-Read Accounting (larp posfetch.rs)):** Track BLAS prebuild_mib, compacted_mib, scratch_mib, and zero-copy vs perPrimitiveDataBuffer vertex-read bytes per frame — Measures real Apple UMA memory savings and vertex-fetch bandwidth before enabling perPrimitiveDataBuffer or Apple10 pre-raster vertex pull.
