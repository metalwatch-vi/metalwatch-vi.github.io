# MetalWatch-VI — Apple Silicon Porting Playbook & Bottlenecks

> Cross-project Metal 3 / Metal 4, Apple7-Apple11 (M1-M6), Darwin Mach VM & UMA engineering dossier for Xbox Series X|S (1.0.2.1) and PS5 (PPSA38500) compatibility runtimes on macOS.

- **HTML:** https://metalwatch-vi.github.io/playbook/ | **Raw .md:** https://metalwatch-vi.github.io/playbook.md | **JSON:** https://metalwatch-vi.github.io/playbook.json
- **Updated:** `2026-12-14T02:15:00Z` (v3.8) | **Submit Trick:** https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/new?template=playbook_tip.yml
- **Policy:** Clean-room metadata, public benchmarks & hardware specs only. Zero game files, binaries, keys, or RVAs.
- **Legend:** `Mac-Ver`=Mac-Verified | `Mac-Adj`=Mac-Verified (Adjacent) | `AppleDocs`=Apple Docs | `Guest`=Guest-Exact | OS=`macOS`

## Symptom -> ID Routing Table

|Symptom|IDs|
|:--|:--|
|16-24 GB OOM, ~13.7 GiB kernel Wire/Unwire cliff, 16 GB stutter, or 2-4x GPU slow mode|pat-residency-cliff, pat-neonframes-stutter-16gb, pat-retina-metalfx, pat-evict-offlock-reaper, bn-shared-residency-cliff, bn-native-start-slow, trap-residency-queue, trap-hold-release-heap-blowup, dead-lazy-physical-sections, dead-dedicated-tex-vs-heap, dead-auto-taa-bypass-upscaler, diag-physical-wrap-stats, diag-ioreg-ioaccelerator, trap-bytesnocopy-4gb-trunc, pat-dual-residency-mimalloc-mlock, trap-perqueue-private-scratch, trap-unix-watch-vgpr-cap, trap-detached-residency-eviction, pat-writable-tex-and-mtl4-sparse, trap-baremetal-valuewait-stall | Guide: /playbook/guides/mach-vm-uma.md|
|1-3 FPS driving freezes, watch.rs lock growth (5 -> 309 ms), or 96% false-dirty scans|pat-watch-compaction, pat-wine-sysmmap-inline, bn-ft-watch-bcpack, bn-shared-aliased-uma, trap-madvise-darwin, trap-ro-wrap-silent-drop, trap-detached-residency-eviction | Guide: /playbook/guides/mach-vm-uma.md|
|Slow inline/software BVH RT, Tier A/B/C RT integrity, night RT green tint, or black near-camera sand|pat-bvh-lanes, pat-cfg-uav-bvhbox-zero-loss, pat-rt-descriptor-remirror, bn-shared-wave64-hwrt-ir, err-indirect-mesh-clamp, trap-rootview-32mib-bvh-cliff, err-selective-bounds-attrvertex, pat-indirect-pass-split-1dmesh, dead-silent-force-opaque-cuts, pat-hwrt-tlas-fast-intersect, hyp-callsite-rayquery-and-32x1-coalesce, pat-metalfx-prewarm-16gb-budget-atomics | Guide: /playbook/guides/rt-bvh-metalfx-denoised.md|
|Single ~110-156 ms TITLE lock, 12.5k draws CPU wall, >1,000 tiny CBs, or 1.7M/s DirectStorage spin-poll|pat-pe-core-qos-affinity, pat-evict-offlock-reaper, pat-neonframes-stutter-16gb, pat-wine-sysmmap-inline, pat-mullion-spec-bg, pat-arm64-neon-helpers, hyp-descriptor-lock-shatter, hyp-gpu-guest-descriptors, hyp-arm64-fpcr-ah-aot, bn-native-title-lock, bn-native-dstorage-spin, bn-ft-metalvi-cbs, bn-shared-metal4-cbs-indirect, trap-libcpp-atomic-wait, trap-wine-qos-eperm-spin, dead-present-thread-memwalk, dead-eyeball-timestep-rcpps, dead-inline-ntc-uma-scatter, guest-heapl-page-churn, pat-shared-tdp-passive-sync, trap-x18-tso-sptm-darwin, hyp-post-rosetta-hwtso-twotrack, dead-pause-wfe-aio-amx, pat-cpu-offlock-pace-remirror, dead-skip-pso-draws-and-heap-unwatch, pat-perthread-mirror-xma-lut, dead-heap-defer-licm-conserv-keeppso, trap-baremetal-valuewait-stall | Guide: /playbook/guides/cpu-wall-hle-offloads.md|
|High GPU ms from uncompressed RTs, global barriers / 1 vs 2 queues, or sparse ExecuteIndirect|pat-minimal-tex-usage, pat-mullion-tbdr-passes, pat-icb-indirect, pat-serial-compute-direct, pat-cfg-uav-bvhbox-zero-loss, bn-shared-tbdr-hdr-retina, dead-serial-compute-blanket, dead-linear-rt-aliasing, dead-global-fragment-fence, trap-open-encoder-sigabrt, trap-memoryless-zeros-views, pat-apple-gpu-codegen-hygiene, pat-darwin-jit-audiowi-mtl4, pat-sharedevent-cb-indirect-fence, pat-typed-barrier-mtl4-timestamps, dead-heap-defer-licm-conserv-keeppso | Guide: /playbook/guides/tbdr-pass-fusion.md|
|Emulated f16 compute bottleneck, scalar bounds-check MSL bloat, or >16 sampler shader refusals|pat-native-f16-mvk, pat-cfg-uav-bvhbox-zero-loss, bn-shared-samplers-mesh, bn-ft-ps5-mvk-kk, err-scalar-robust-buffer, err-split-join-descriptor, err-typed-uint-null-views, dead-float-emu-plain-m1, dead-pc-micro-passes-d3dmetal, dead-inline-ntc-uma-scatter, pat-cold-msl40-builtins, err-msl41-bloat-clt-matmul, err-simd-shuffle-oob-inf-cull, err-apple9-atomics-bfloat-fastmath, hyp-direct-air-and-nax-frontier, trap-unix-watch-vgpr-cap, pat-native-64bit-atomics-msl-cap, err-med3-nan-fptoi-pgo, pat-agx-neutral-passes-wave-atomics, err-direct-msl-mathmode-rgb32-bytesperrow | Guide: /playbook/guides/shaders-air-agx.md|
|M4 Pro/Max mesh XPC crashes, M1/M2 1,024-group mesh cap, or high-register compute zeros|pat-mesh-link-32k, pat-merge-indirect-mesh, bn-shared-samplers-mesh, err-kk-wa19-spill, pat-native-64bit-atomics-msl-cap, err-med3-nan-fptoi-pgo, err-direct-msl-mathmode-rgb32-bytesperrow | Guide: /playbook/guides/shaders-air-agx.md|
|1-px shifted/corrupt BC7 textures, slow BCPack decode, or 25k-28k/s clzero/monitorx traps|pat-bcpack-bc7-shift, pat-bcpack-tables, pat-console-insn-prepatch, bn-ft-watch-bcpack, pat-directstorage-pread, pat-neonframes-stutter-16gb, trap-wine-spatial-audio-d3dmetal-amd, trap-baremetal-valuewait-stall, trap-csvalid-focus-p10-exit-xpc-storm, trap-d3dmetal4b4-metalfx-ngx-and-bug284 | Guide: /playbook/guides/darwin-io-tdp-runtime.md|
|HDR10 PQ 22 ms compositor lag, DRS MetalFX stalls, black/flat 3D worlds, or dropped depth/DoF|pat-hdr-edr-compose, pat-mullion-tbdr-passes, pat-depth-blit-readback, pat-chip-msc-flags, pat-wave64-halves, bn-shared-tbdr-hdr-retina, trap-metalfx-first-frame, dead-heldwork-texback-pair, dead-display-sync-off, trap-fg-3drawable-nullcbv, pat-hwrt-tlas-fast-intersect, pat-metalfx-prewarm-16gb-budget-atomics | Guide: /playbook/guides/rt-bvh-metalfx-denoised.md|
|>40 GB session leaks, 10.6 s hold_list stalls, or poisoned/colliding MTLBinaryArchive shards|pat-evict-offlock-reaper, pat-mullion-spec-bg, bn-native-leaks-cold-pso, trap-autoreleasepool, trap-hold-release-heap-blowup, trap-vertex-archive, trap-usb-archive, trap-archive-key-collision, trap-archive-usage-lmdb, trap-metal-profiling-distortion, guest-placed-view-padding, guest-recset-16bit-overflow|
|Post-Rosetta (macOS 28) ARM64 AOT, Hardware TSO, x18 TEB wipe, or 4 KiB guard-page aliasing|hyp-post-rosetta-hwtso-twotrack, pat-arm64-neon-helpers, trap-x18-tso-sptm-darwin, dead-tso-arm-dualview-macos, dead-bolt-macho-ghccc-spill, pat-perthread-mirror-xma-lut | Guide: /playbook/guides/aot-hw-tso-post-rosetta.md|

## Deep Architectural Blueprints (Fetch On Demand)

|Blueprint|Priority|Raw .md URL|
|:--|:--|:--|
|**Zero-Copy Guest Physical Memory, Residency & UMA Budgets (v1.7)**|Critical · #1|/playbook/guides/mach-vm-uma.md|
|**Wave64->Wave32, MSC/AIR Codegen, RT/BVH & AGX Errata (v1.7)**|Critical · #2|/playbook/guides/shaders-air-agx.md|
|**Persistent Console BVH Mirroring, HW RT & MetalFX Reconstruction (v1.6)**|Critical · #3|/playbook/guides/rt-bvh-metalfx-denoised.md|
|**Breaking the CPU Wall: Lock-Free Recording, GPU Descriptors & HLE (v1.6)**|Critical · #4|/playbook/guides/cpu-wall-hle-offloads.md|
|**TBDR Pass Fusion, Indirect Splits, Tile Limits & Compression (v1.7)**|High · #5|/playbook/guides/tbdr-pass-fusion.md|
|**Darwin DirectStorage, Presentation, Fault Recovery & Shared-TDP (v1.7)**|High · #6|/playbook/guides/darwin-io-tdp-runtime.md|
|**Post-Rosetta (macOS 28) Static AOT, HW TSO, Patching & ABI (v1.5)**|Strategic · #7|/playbook/guides/aot-hw-tso-post-rosetta.md|

## Agent Quick-Start Protocol

1. Apply Tier 0/1 wins first (pat-residency-cliff, pat-bvh-lanes, pat-minimal-tex-usage, pat-native-f16-mvk, pat-icb-indirect, pat-watch-compaction, pat-bcpack-bc7-shift, pat-console-insn-prepatch).
2. NEVER treat hypotheses[] (pc_verified_mac_untested / hypothesis) as Mac-verified without running validation_test_1h on Apple Silicon.
3. Benchmark warm A/B/B/A native FPS with ZERO Frame Gen (no MVFG) on settled 5 s T0 windows (pipeline_wait == 0.00, gpu_errors == 0) BEFORE the ~30-40 s idle-cinematic camera transition (ForjaVI #16; keep fixed-camera loops separate) and NEVER eyeball FPS when VICTORY_TIME_STEP_MAX=0.25 is active: freeze commit, macOS build, READ_ONLY archive, px, RT mode, foreground; log p50/p95/p99, GPU/CPU ms, MHz, wired RAM.
4. Enforce do_not_combine_with & requires edges (never mix pat-serial-compute-direct + dead-serial-compute-blanket, pat-depth-blit-readback + dead-heldwork-texback-pair, or pat-evict-offlock-reaper + dead-blind-eviction-quotas).
5. Check routing_table, traps[], compiler_errata[], guest_quirks[], and dead_ends[] before debugging hangs, slow modes, leaks, or shader errors.
6. Enforce internal-resolution parity on all A/B runs: Series S defaults to 2/3 linear render scale (0.667x = 4/9 pixels, 2.25x fewer than 1:1) across MacBox, WinMac, larp-macos, and BareMetalVI (only MACBOX_FIDELITYFX_NATIVE=1 forces 1:1), and verify non-zero GPU pass time via MTL4CounterHeap or WINMAC_METAL_GPU_TIMES=1 before toggling pass/denoiser lists (only 2/17 community denoisers active).
7. PC-to-Mac Porting Sieve: 70-80% of Windows PC VODKA/Larp changes (DLSS/Reflex/NGX, Adrenalin/amdxc64 quirks, WDDM discrete-VRAM sizing, native RDNA Wave64) do not apply on Apple Silicon; port only verified host-CPU, UMA, Wave32, and RT invariants routed across the 7 Blueprints and cross-check the Negative-Result Shield before porting.

## 1. Verified Apple Silicon Patterns (46)

### Tier 0 — Critical Cliffs, Crashes, Parity & 2-4x Wins

#### pat-residency-cliff — Cooperative VRAM clamp (16 GB / Series X) + per-CB residency + 24 GB live texture/RT cuts [Mac-Ver|Low-Med|M1-M6|ARM64/Hybrid/D3DMetal/Mullion/MVK/KK] | wrap_slice, recommendedMaxWorkingSetSize, useResidencySet:
- Impact: 3.4x fewer Wire/Unwire, +6.3% FPS (#811); WinMac d217a8a M4 16 GB 100-140->5.3 ms ResidencySet.
- Mech: Clamp <=80-85% recMaxWorkingSetSize; per-CB useResidencySet (<=32/CB) or detached set; 32 MiB pager + 250 ms keepalive.
- Caveats: Residency fails >13.7-17 GiB on 24 GB; avoid single-mip linear textures (BareMetalVI #500).
- DNC: dead-skip-compute-async-residency (ASYNC_RESIDENCY causes title exits & breaks ordering.)
- Src: WinMac d217a8a & AmericasLauncher #2; srt54558 #66 / #91 | Rel: bn-shared-residency-cliff, bn-native-start-slow | Guide: /playbook/guides/mach-vm-uma.md
#### pat-bvh-lanes — Guarded bvh_lanes RT traversal (+40% indoor RT FPS) [Mac-Ver|Low|M1-M6|ARM64/Hybrid/D3D12] | bvh_lanes, bvh_box, bvh_triangle
- Impact: -16-18 ms GPU (+40% indoor RT: 16.2-17.4->22.9-24.1 FPS M4 Max; 371/371 tests).
- Mech: Guard node_dwords (ty < 6), branch is_box/is_tri vs dual eval; pair w/ #53 nonzero AS SRV binding (0->34,906 hits).
- Caveats: SW BVH path; pair w/ #68/#53 shadow MTLAccelerationStructure.
- Src: MacBox GDK #53 (bvh.rs L223-256) | Rel: bn-shared-wave64-hwrt-ir, pat-rt-descriptor-remirror
#### pat-minimal-tex-usage — Minimal TexUsage (PixelFormatView/ShaderWrite) + lazy pre-bind blit upgrade [Mac-Ver|Low-Med|M1-M6|ARM64/Hybrid/MVK/KK] | MTLTextureUsageShaderRead, MTLTextureUsageRenderTarget, MTLTextureUsageShaderWrite
- Impact: +18-41% FPS M3 Pro (28.5->40.2 FPS 1440p); ~102->120 FPS M4 Max.
- Mech: Strip unused ShaderWrite/RenderTarget/PixelFormatView flags for TBDR lossless compression; upgrade pre-bind.
- Caveats: Post-bind upgrade corrupts mips; M1-M4 (Apple7-9) lose RT compression w/ ShaderWrite; PixelFormatView hurts M5 (Apple10).
- DNC: dead-linear-rt-aliasing (Linear pool RT views disable TBDR tiling and lossless compression (4.0 -> 1.5 FPS).)
- Src: Bloodborne Mac PR #33 (4fcca1d); Apple Tech Talk 111431 | Rel: bn-shared-tbdr-hdr-retina, dead-linear-rt-aliasing | Guide: /playbook/guides/tbdr-pass-fusion.md
#### pat-native-f16-mvk — Native Metal half/f16 on MoltenVK + static round16 RNE/RTZ & half_shift R11G11B10 unpack [Mac-Ver|Low|M1-M6|MVK/KK/ARM64/Hybrid] | shaderDenormPreserveFloat16, fma(a, b, -0), round16
- Impact: +15-30% ALU throughput on AGX via native float16_t / half.
- Mech: Enable native 16-bit storage/arithmetic in AIR/MSL and MoltenVK SPIRV-Cross.
- Caveats: Guard accumulations needing f32 range (e.g. RT TMin/TMax, lighting sums).
- Src: AnyPS5-ARM PR #234 (M5 Pro native f16); larpcity/larp (round16 & half_shift) | Rel: bn-shared-wave64-hwrt-ir, bn-ft-ps5-mvk-kk
#### pat-icb-indirect — Pooled Metal ICB (16,384 cmds) for sparse ExecuteIndirect [Mac-Ver|Medium|M3,M4,M5,M6|MVK/KK/ARM64/Hybrid/D3DMetal/Mullion] | MTLIndirectCommandBuffer, supportIndirectCommandBuffers, ExecuteIndirect
- Impact: Adjacent BeamNG M5 Max 10.97->30-34 FPS; Enshrouded M5 Pro ~17->60.7 FPS (1% low 53).
- Mech: Pool 16,384-cmd Metal ICB w/ range-bounded executeCommandsInBuffer: & GPU compute reset.
- Caveats: Slower >25-42% active; check index OOB; Apple7/8 lack Mesh ICB.
- DNC: dead-dense-icb-4gb-arena (Metal ICB regresses FPS below direct draws once >25-42% of indirect slots actually draw.)
- Src: MoltenVK PR #2898; MoltenVK PR #2897 | Rel: bn-shared-metal4-cbs-indirect, dead-dense-icb-4gb-arena
#### pat-watch-compaction — MACBOX_NMT_PAGES=1 + watch.rs alias leak fix & pool partitioning [Mac-Ver|Low-Med|M1-M6|ARM64/Hybrid] | MACBOX_NMT_PAGES=1, watch.rs, Tracked::drop*
- Impact: Fixes 1-3 FPS freezes & 5->309 ms lock growth; AnyPS5-ARM #254 skips ~90% of ~4 ns/page scans; BareMetalVI #1017 -13.5 ms/f M1 CPU.
- Mech: MACBOX_NMT_PAGES=1 + Tracked::drop* fix; per-pool guards + write-seq coalesce (nxnative #2507).
- Caveats: Separate watch.rs CPU leaks from residency GPU start gaps (#58).
- DNC: dead-upload-budget-24 (UPLOAD_BUDGET_MB=24 + NMT_PAGES=1 dropped FPS to 7.6 & corrupted textures.)
- Src: MacBox GDK #58 / #19; AnyPS5-ARM #254 | Rel: bn-ft-watch-bcpack, bn-shared-aliased-uma | Guide: /playbook/guides/mach-vm-uma.md
#### pat-bcpack-bc7-shift — Fix 1-pixel BC7 dictionary index shift in VIctory-derived bcpack.rs decoders [Guest|Very Low|M1-M6|ARM64/Hybrid/D3D12/MVK/KK] | bcpack.rs, BCPack BC7, cache_identity_hash
- Impact: Fixes 1-px BC7 dictionary index misalignment & block corruption in VIctory-derived bcpack.rs.
- Mech: Drop stray u16 skip after bits bytes in bcpack.rs, read all 32 i16 index words, & bump BCPack cache identity hash.
- Caveats: Bump persistent BCPack cache key simultaneously.
- Src: larpcity/larp (bcpack.rs) | Rel: pat-bcpack-tables, bn-ft-watch-bcpack
#### pat-console-insn-prepatch — Static instruction-boundary pre-patching for monitorx/mwaitx/clzero/clwb (cuts 25k-28k/s traps) [Guest|Low-Med|M1-M6|Hybrid/D3D12/ARM64] | console_insn.rs, monitorx, mwaitx
- Impact: Eliminates runtime JIT/trap overhead on known console/guest instructions.
- Mech: Pre-patch unsupported guest instructions at load time before AOT/Rosetta translation.
- Caveats: Keep clean-room binary-agnostic patcher.
- Src: larpcity/larp (console_insn.rs); MacBox GDK #77 | Rel: err-indirect-mesh-clamp, bn-native-dstorage-spin
#### pat-merge-indirect-mesh — Indirect mesh draw run-merging (VICTORY_MERGE_DRAWS=1) + 3x XPC compiler retry [Mac-Ver|Medium|M1-M6|Hybrid/ARM64] | VICTORY_MERGE_DRAWS=1, merge_runs, t254
- Impact: Cuts indirect mesh draws 3.5-4x (~4,450->1,270/f) & M1 Max +11-13% FPS (10.57->11.90 day); 4,600 empty draws 19.65->0.66 ms.
- Mech: MERGE_INDIRECT_DRAWS=1 merges <=64 adjacent same-PSO indirects via arg buffers + baseInstance/index; clamp mesh threadgroups <=65,535
- Caveats: Biggest on Apple7/8 (~4.3-4.55 us/draw); ~2/250 variants crash XPC compiler (must fall back to
- Src: ForjaVI #14 | Rel: lim-indirect-mesh-icb, lim-mesh-threadgroups
#### pat-mullion-tbdr-passes — TBDR pass preservation (HoistedCopy prelude, RT/DSV pooling, Discard->DontCare) & Apple10+ typeless compression [Mac-Ver|Medium|M1-M6|D3DMetal/Mullion/ARM64/Hybrid] | HoistedCopy, MULLION_D3D11_RENAME_COPIES, MULLION_D3D11_TEXTURE_POOL
- Impact: Preserves TBDR tile memory on D3D12->Metal render passes.
- Mech: Fuse compatible subpasses, deferFormatView / MakeTwins, and hoist copies out of render encoders.
- Caveats: Watch M5 Pro cross-family RGBA8->R32/RG16 and D3D11 vs D3D12 HoistedCopy.
- Src: dttdrv/mullion | Rel: pat-minimal-tex-usage, bn-shared-tbdr-hdr-retina | Guide: /playbook/guides/tbdr-pass-fusion.md
#### pat-directstorage-pread — macOS DirectStorage: 4-8 thread F_NOCACHE pread directly into [MTLBuffer contents] [Mac-Adj|Low-Med|M1-M6|ARM64/Hybrid/D3DMetal/Mullion] | F_NOCACHE, pread, MTLResourceStorageModeShared
- Impact: Saturates Apple NVMe (~3-7 GB/s) w/o Wine I/O lock contention.
- Mech: Route DirectStorage reads to F_NOCACHE pread() worker pools bypassing buffered VFS.
- Caveats: Pair w/ 16-shard decoded-zlib cache (vodka bc10254).
- Src: gavamedia/deltafin | Rel: pat-bcpack-tables, pat-residency-cliff | Guide: /playbook/guides/darwin-io-tdp-runtime.md
#### pat-shared-tdp-passive-sync — Shared-TDP passive waits (os_sync_wait / WINEMSYNC) + PAUSE->YIELD + 0 us GPU waits [Mac-Ver|Low-Med|M1-M6|ARM64/Hybrid/D3DMetal/Mullion] | os_sync_wait_on_address, os_unfair_lock, WINEMSYNC=1
- Impact: 16 GB M5 Air (WinMac #10): WINEMSYNC=1 cuts wineserver CPU 20-47%->0.5-1% & kills ~47 ms SetEvent/f.
- Mech: Use macOS 14.4+ os_sync_wait / os_unfair_lock & WINEMSYNC=1; x86 PAUSE->YIELD.
- Caveats: Run wineserver -k when toggling WINEMSYNC=1; judge shared-TDP sync by hot p99 tail latency.
- Src: gavamedia/deltafin; playportdev/playport (0157/0162/0163) | Rel: bn-native-dstorage-spin, pat-pe-core-qos-affinity | Guide: /playbook/guides/darwin-io-tdp-runtime.md
#### pat-dual-residency-mimalloc-mlock — Dual ResidencySet + mimalloc Wine decommit + gpu_written eviction + headroom-capped mlock [Mac-Ver|Med|M1-M6|Hybrid/ARM64] | MTLResidencySet, MIMALLOC_PURGE_DECOMMITS=1, gpu_written
- Impact: Cuts Wine heap fragmentation and paging jitter on 16-24 GB Macs.
- Mech: Pair mimalloc arena tuning w/ targeted mlock on hot descriptor/command pages; keep dual residency sets bounded.
- Caveats: Never mlock large asset pools on 16 GB.
- Src: MacBox GDK #98; srt54558 f0118a9/b380877/332cf60 | Rel: pat-residency-cliff, pat-evict-offlock-reaper | Guide: /playbook/guides/mach-vm-uma.md
#### pat-hwrt-tlas-fast-intersect — HW RayQuery TLAS PreferFastIntersect, 64 MiB BLAS Compaction & Bit-Ordered TMin/TMax [Mac-Ver|Medium|M3,M4,M5,M6|Hybrid/ARM64/D3DMetal/Mullion] | PreferFastIntersection, PreferFastBuild, 80-byte batched BVH
- Impact: M4 Apple9 (#153): -25.5 ms TLAS (46.9->21.2 ms) & 64 MiB BLAS compact (-151..202 MiB, -15..18% GPU); M3 Max 13.2 HW vs 13.5 SW.
- Mech: TLAS PreferFastIntersect (macOS 26+)/UsageNone (15); 80 B BVH stride; meshlet bounds+NaN/Inf sanitize (bvh_builder.rs:1006).
- Caveats: Never set FORCE_NON_OPAQUE (0x2) on opaque meshes on Apple9+.; 24 GB M5 Pro e02ecac has 6-min indirect page fault & lit-floor noise.
- Src: srt54558 #153/#163; dttdrv/mullion #513 | Rel: pat-bvh-lanes, pat-rt-descriptor-remirror | Guide: /playbook/guides/rt-bvh-metalfx-denoised.md
#### pat-writable-tex-and-mtl4-sparse — Segregate GPU-written textures outside shared MTLHeaps, serialize Metal 4 sparse remaps & scale kept mips [Mac-Ver|Low-Med|M1-M6|Hybrid/ARM64/D3DMetal/Mullion] | MACBOX_METAL_WRITABLE_TEX_HEAPS=0, MTL4CommandQueue, TILES_SESSION_LOCK
- Impact: Kills LUT NaNs (~23.7 FPS M4 Pro, #176); Metal 4 sparse serial cuts flicker 84.2%->0% & 810x fewer 50-90 ms remaps (AEMONET 0002).
- Mech: GPU-written RTs/UAVs outside shared MTLHeaps; serialize MTL4Queue remaps (drop KICK_AGAIN, patience 10 ms, TILES_SESSION_LOCK).
- Caveats: Keep kept-mip <=512 MiB on 16 GB Macs.; AEMONET 0002 applies only to Metal 4 MTL4Queue sparse daemons.
- Src: srt54558 #176 (1666f8c); AEMONET Patch 0002 (7430fc2) | Rel: pat-residency-cliff, dead-dedicated-tex-vs-heap | Guide: /playbook/guides/mach-vm-uma.md
#### pat-typed-barrier-mtl4-timestamps — Retain typed-buffer texture-cache inval on encoders, narrow compute barriers & Metal 4 timestamps [Mac-Ver|Low-Med|M1-M6|Hybrid/ARM64/D3DMetal/Mullion] | typed_read_inval_pending, memoryBarrier(resources:), MTL4CommandBuffer.resolveCounterHeap
- Impact: Fixes 13-26 dropped typed-buffer invals/f (#211); per-resource memBarrier(res) saves ~3 ms/f vs ~257 scope barriers (#252).
- Mech: Keep typed_read_inval_pending across END_COMPUTE (MTLFence doesn't inval AGX texture_buffer cache); use memBarrier(res).
- Caveats: Metal 3 blit timestamp resolve probes 0; use Metal 4 resolveCounterHeap where supported.
- Src: srt54558 #211 (MERGED); srt54558 #252 (c93319a) | Rel: pat-sharedevent-cb-indirect-fence, pat-mullion-tbdr-passes | Guide: /playbook/guides/tbdr-pass-fusion.md

### Tier 1 — High-ROI Perf, Memory & Correctness

#### pat-serial-compute-direct — Selective indirect-compute overlap (MACBOX_METAL_SERIAL_COMPUTE=direct) [Mac-Ver|Low-Med|M1-M6|Hybrid/ARM64] | `MACBOX_METAL_SERIAL_COMPUTE=direct`
- Impact: 0xjohnnydev #83 (=direct): GPU FPS 18.9-21.0->22.8-23.8; M4 Pro #39: 49.0->42.3-42.7 ms GPU; ForjaVI #13 +12% M1 Max.
- Mech: Barrier direct dispatches, overlap indirect compute until explicit barrier (MACBOX_METAL_SERIAL_COMPUTE=direct, #83).
- Caveats: Never blanket-set =0 (all-white M5 output & M2 Pro 8.8->7.1 FPS).
- DNC: dead-serial-compute-blanket (Unguarded MACBOX_METAL_SERIAL_COMPUTE=0 turns M5 frames all-white and regresses M2 Pro (8.8 -> 7.1 FPS).)
- Src: MacBox GDK #83; MacBox GDK #39 | Rel: dead-serial-compute-blanket, bn-shared-wave64-hwrt-ir
#### pat-hdr-edr-compose — Single-pass two-plane HDR10 PQ + premultiplied UI -> linear FP16 BT.2020 EDR blit + per-size DRS MV pool [Mac-Ver|Low|M1-M6|ARM64/Hybrid/MVK/KK] | MVK_HDR_LINEAR=1, planes.rs, hdr.rs
- Impact: Fixes washed HDR / PQ clipping on XDR displays; clean 10-bit EDR compose.
- Mech: Use wantsExtendedDynamicRangeContent=YES + CAMetalLayer PQ/linear EDR; skip software tonemap double-pass.
- Caveats: Disable MetalFX auto-exposure on pre-exposed HDR.
- Src: Bloodborne Mac PR #160; nivogli/MoltenVK (MVK_HDR_LINEAR=1) | Rel: bn-shared-tbdr-hdr-retina, trap-depth-mtlheap
#### pat-retina-metalfx — Ad-hoc Wine loader signing + decoupled Retina 2x cap + 120 Hz ProMotion link [Mac-Ver|Very Low|M1-M6|Hybrid/ARM64/D3DMetal/Mullion] | codesign --force --sign -, MTLFXTemporalScaler, CAMetalLayer.contentsScale
- Impact: Wine loader+preloader ad-hoc sign fixes spatial fallback (WinMac #3, CS_VALID=1) & 93m+26m 4K DXR 1.1 M4 Max (larp-macos #20/#21).
- Mech: Ad-hoc sign Wine loader + wine-preloader (CS_VALID=1); disable MetalFX auto-exposure on pre-exposed HDR.
- Caveats: colorProcessingMode is spatial-only; macOS 26.6 MTL4FX silent no-op (FB146436460/741).
- Src: MacBox #29 / #44 & WinMac 3dda229; larp-macos #20 / #21 & srt#74/#96 | Rel: bn-shared-tbdr-hdr-retina, pat-hdr-edr-compose
#### pat-bcpack-tables — Cache-local BCPack BC7 decode tables (2.45x) + zero-staging read bypass [Mac-Ver|Low-Med|M1-M6|ARM64/Hybrid/D3D12] | bcpack_throughput, zero-staging bypass
- Impact: Avoids software BCpack decompression stalls via precomputed lookup tables.
- Mech: Decode BCpack streams w/ static LUTs or GPU compute decompress before Metal texture upload.
- Caveats: Watch staging RAM on 16 GB.
- Src: MacBox GDK #55 (2444d73 BC7 tables); MacBox GDK #57 | Rel: pat-bcpack-bc7-shift, bn-ft-watch-bcpack
#### pat-evict-offlock-reaper — 60s placed-texture eviction + off-lock PSO compile + 64 MiB UTILITY reaper [Mac-Ver|Low-Med|M1-M6|ARM64/Hybrid] | HOLD_RELEASE=1, QOS_CLASS_UTILITY, @autoreleasepool
- Impact: Caps wired ~25-27 GB (vs >40 GB OOM); cold PSO lock 2.9 s->23 ms; 2h15m leak-free.
- Mech: 60s placed eviction + off-lock PSOs + 64 MiB UTILITY @autoreleasepool reaper (>=32-view burst, 5s sweep) & Store::trim 128-512 MiB.
- Caveats: Never evict bindless (#8) or subsumed spans (#84); archive fragment PSOs serially (#44).
- DNC: dead-blind-eviction-quotas (Blind quotas evict live bindless textures (#8) or subsumed spans (#84).); dead-skip-compute-async-residency (Short compute skip budgets corrupt DoF/foliage on frames (#47).)
- Src: MetalVI PR #27 (06d7678 60s eviction); ForjaVI (HOLD_RELEASE=1) | Rel: dead-blind-eviction-quotas, bn-native-leaks-cold-pso
#### pat-pe-core-qos-affinity — Apple Silicon P/E-core auto-budgeting & SetThreadGroupAffinity -> Darwin QoS mapping [Mac-Ver|Low|M1-M6|ARM64/Hybrid/D3D12/MVK/KK] | TASK_OVERRIDE_QOS_POLICY, LATENCY_QOS_TIER_0, THROUGHPUT_QOS_TIER_0
- Impact: P-cluster 1800->3587-4117 MHz (M4 Max): enc_cpu 21->5.85 ms (-72%), detile 5.95->1-2 ms (0xjohnny#123).
- Mech: Call task_policy_set(QOS_OVERRIDE) LATENCY_TIER_0 (no root) + App Nap disable; map affinity to QoS.
- Caveats: IOPMAssertion fails CLPC; >P-cores threads spike <5 FPS 0%->11%.
- DNC: dead-high-priority-oversub (Promoting more high-priority threads than P-core count oversubscribes P-cores.)
- Src: 0xjohnny #123 & XNU osfmk/kern/task_policy.c; WinMac d217a8a & MetalX 8d83d80 | Rel: bn-native-dstorage-spin, dead-high-priority-oversub | Guide: /playbook/guides/darwin-io-tdp-runtime.md
#### pat-depth-blit-readback — Depth32Float_Stencil8 <-> Depth32Float temp-buffer blit + writer-ticket GPU readback [Mac-Ver|Low|M1-M6|ARM64/Hybrid] | Depth32Float_Stencil8, Depth32Float, MACBOX_TEXTURE_BACK=1
- Impact: 7,566->0 dropped depth copies (#42); writer-ticket skips Finish() on 93% readbacks, long frames 119->78 (#59).
- Mech: Blit depth->R32F copy or sample-only depth views vs CPU readbacks or writable depth copies.
- Caveats: @autoreleasepool readbacks; +inf UINT32 clears -> 0xffffffff (fix/MB-035, 85/85).
- DNC: dead-heldwork-texback-pair (Combining MacBox #40 1 ms held-work poll/trap rewrite w/ MACBOX_TEXTURE_BACK=1 halves FPS (9-14 -> 5-8) or causes 3-6 s GPU idle gaps.)
- Src: MacBox GDK #42; Bloodborne Mac PR #59 | Rel: dead-heldwork-texback-pair, trap-autoreleasepool
#### pat-wave64-halves — MACBOX_HALVES_ORDER=1 cross-half Wave64 UAV ordering + 4-op Apple-denormal FMin/FMax [Mac-Ver|Low-Med|M1-M6|Hybrid/ARM64] | MACBOX_HALVES_ORDER=1, FMin/FMax
- Impact: Emulates Wave64 cleanly on Apple Silicon Wave32 w/o full LDS fallback where safe.
- Mech: Split Wave64 into two Wave32 halves w/ cross-half LDS exchange only at explicit wave barriers.
- Caveats: Never elide cross-half LDS barriers w/o prover verification (vodka d29b40a).
- Src: MacBox GDK #80 / #81; AnyPS5-ARM #247 (MoltenVK 1.4.2) | Rel: bn-shared-wave64-hwrt-ir, pat-serial-compute-direct
#### pat-rt-descriptor-remirror — Event-driven missed_va descriptor re-mirroring (clears night RT green tint) [Mac-Ver|Low|M3,M4,M5,M6|Hybrid/ARM64] | missed_va, MTLAccelerationStructure
- Impact: Clears MacBox #67 night RT green tint on M5 24 GB & M4 Max w/o scans.
- Mech: Re-mirror shadowed RT descriptors lazily on missed_va events (#71).
- Caveats: Pair w/ #53/#68 nonzero SRV binding & batched BVH invalidation.
- Src: MacBox GDK #71; MacBox GDK #67 (night RT green tint) | Rel: pat-bvh-lanes, bn-shared-wave64-hwrt-ir
#### pat-mesh-link-32k — Raise mesh-pixel link threshold to Metal's real 32 KiB cap (MACBOX_LINK_MESH_OVER=32768) [Mac-Ver|Very Low|M3,M4,M5,M6|Hybrid/ARM64/D3D12] | MACBOX_LINK_MESH_OVER=32768, LARP_MESH_EXACT=1
- Impact: Fixes 32k-primitive mesh-shader link/spill walls on Apple9+.
- Mech: Cap meshlet payload/output counts within Apple9+ object/mesh limits and split >32k batches.
- Caveats: Apple7/8 lack HW mesh shaders.
- Src: MacBox GDK #41; larp-macos 195ec66e (#20) | Rel: bn-shared-samplers-mesh
#### pat-chip-msc-flags — MSC 3.0/4.0 IRCompatibilityFlags (omit 0x100), nobounds_compute (#279) & UAV_SIZE_LEVEL0 [Mac-Ver|Very Low|M1-M6|Hybrid/ARM64] | IRCompatibilityFlagBoundsCheck (0x01), IRCompatibilityFlagForceTextureArray (0x100), DisableNanInfOptimization
- Impact: Omit 0x100 fixes Apple7/9 black/dropped indirects (MacBox #75, srt#78).
- Mech: Omit 0x100 Apple7-11; --fast-ir nan (MSC 4.0); nobounds_compute drops compute bounds only (+ 0xjohnnydev #106 2-shader allowlist).
- Caveats: Keep 0x01 bounds ON for Apple7-9 graphics (dartersfloss M4 Max iogpu=11 OOB faults) and retain WINMAC_METAL_BOUNDS=1.; Apple docs do not guarantee HW OOB clamping on Apple10.
- Src: srt54558 #78 (--fast-ir nan); WinMac PR #1 (bad2a2f) | Rel: bn-shared-wave64-hwrt-ir
#### pat-wine-sysmmap-inline — Direct SYS_mmap + mach_vm_remap physical bypass, VICTORY_VIEW_INLINE=all & CONCURRENT_RUN=256 [Mac-Ver|Medium|M1-M6|Hybrid] | SYS_mmap, mach_vm_remap, VICTORY_VIEW_INLINE=all
- Impact: Cuts Wine syscall overhead on hot guest memory/sync paths.
- Mech: Inline Mach VM / sys_mmap fast-paths and bypass redundant wineserver roundtrips.
- Caveats: Preserve page-protection watch invariants.
- DNC: dead-serial-compute-blanket (Blanket SERIAL_COMPUTE=0 regresses M2 Pro and turns M5 white.)
- Src: ForjaVI / ApplePickerVI | Rel: pat-watch-compaction, pat-serial-compute-direct
#### pat-mullion-spec-bg — Root-constant pixel specialization on QOS_CLASS_BACKGROUND queue + 0.7x pressure governor & pipeline replay [Mac-Ver|Medium|M1-M6|D3DMetal/Mullion/ARM64/Hybrid] | MULLION_SPECIALIZE, MULLION_PIPELINE_REPLAY, MULLION_PRESSURE_GOVERNOR
- Impact: Cuts PSO hitching via background specialization + deferred format views.
- Mech: Compile PSO variants in background priority queues; use deferFormatView / MakeTwins.
- Caveats: Watch M5 Pro cross-family RGBA8->R32/RG16 format view cost.
- Src: dttdrv/mullion | Rel: pat-evict-offlock-reaper, bn-native-leaks-cold-pso
#### pat-arm64-neon-helpers — Bit-exact ARM64 NEON AOT vector helpers + safe early-depth + lockstep barrier cut [Mac-Ver|Medium|M1-M6|ARM64] | BAREMETAL_LIFT_NEON_HELPERS, vqtbl1q_u8, FORCE_EARLY_DEPTH_STENCIL
- Impact: 2-4x faster guest detile, CRC, and vertex-unpack loops on M-series.
- Mech: Replace scalar/x86 SIMD helpers w/ native ARM64 NEON intrinsics.
- Caveats: Verify alignment on unaligned guest pointers.
- Src: BareMetalVI | Rel: bn-native-title-lock, bn-shared-wave64-hwrt-ir | Guide: /playbook/guides/aot-hw-tso-post-rosetta.md
#### pat-cold-msl40-builtins — Cold MSL frontend pack (MSL 4.0 + __metal_* builtins + no zero-init + bipolar unroll + vec4 bounds) [Mac-Adj|Medium|M1-M6|MVK/KK/D3DMetal/Mullion] | MTLLanguageVersion4_0, __metal_texture_2d_t, unroll_count(16)
- Impact: Avoids 5-20 s cold PSO compile stalls on macOS 26+.
- Mech: Use Metal 4 MSL 4.0 builtins & MTL4Archive pre-compiled binary caches keyed on device+OS.
- Caveats: Fall back to Metal 3.2 binary archives on macOS 15.
- Src: playportdev/playport (0139/0159/0186); athei/mach9 #62 (45f552a) | Rel: err-scalar-robust-buffer, bn-ft-ps5-mvk-kk | Guide: /playbook/guides/shaders-air-agx.md
#### pat-apple-gpu-codegen-hygiene — Apple GPU codegen hygiene (16B TG pad, no DIV32/1-thread kernels, <=104 regs & <=16 float8x8) [Mac-Adj|Low-Med|M1-M6|ARM64/Hybrid/D3DMetal/Mullion/MVK/KK] | TG pad 16B, simd_shuffle, agx_pressure_schedule
- Impact: Cuts register spills & ALU bloat on Apple7-10 AGX shaders.
- Mech: Prefer f16/u16 where precision allows, avoid dynamic indexing into local arrays, hoist uniform loads.
- Caveats: Verify numerical parity on Apple7-9 FTZ vs Apple11 denormals.
- Src: kashifulhaque/enceladus; Mesa Asahi AGX | Rel: err-kk-wa19-spill, bn-shared-wave64-hwrt-ir | Guide: /playbook/guides/shaders-air-agx.md
#### pat-darwin-jit-audiowi-mtl4 — Metal 4 coarse pass-boundary CBs + layer.residencySet + MAP_JIT & isolated AudioWorkInterval [Mac-Adj|Medium|M1-M6|ARM64/Hybrid/D3DMetal/Mullion] | layer.residencySet, MTL4RenderEncoderOptionSuspending, MAP_JIT
- Impact: M2 Pro 20->22.5 FPS (+12.5%) & -36% CPU via native audio + JIT; Metal 4 placement sparse.
- Mech: Use pthread_jit_write_protect_np + sys_icache_invalidate; offload AudioWorkgroupInterval; Metal 4 MTL4Compiler + placement sparse.
- Caveats: Adjacent-stack measurements; A/B chunk cadence & frame-2 retire vs GPU MHz.
- Src: Lucas-blip-png/dkb-pc-recomp; playportdev/playport (0172/0180/0184) | Rel: hyp-mtl4-allocator-fillclose, pat-mach-audio-xma | Guide: /playbook/guides/darwin-io-tdp-runtime.md
#### pat-indirect-pass-split-1dmesh — Intra-pass indirect barrier split + 1D mesh (x,1,1) clamp + execz group skip [Mac-Ver|Low-Med|M1-M6|Hybrid/ARM64] | BARRIER_NO_INDIRECT_BIT, VICTORY_HALVES_GROUP_SKIP=1, VICTORY_METAL_CLAMP_NO_SPLIT=1
- Impact: Fixes 25->2 FPS stalls (#105); VICTORY_HALVES_GROUP_SKIP=1 cuts compute -15%; 1D mesh pass split.
- Mech: Split indirect compute passes; skip inactive half-groups (VICTORY_HALVES_GROUP_SKIP=1); 1D meshlet dispatch.
- Caveats: Keep indirect bounds guards on Apple7-9.
- Src: srt54558 1166ea8 / #31 / #59; MetalX 8d83d80 & WinMac d217a8a | Rel: err-indirect-mesh-clamp, dead-clamp-mesh-65535 | Guide: /playbook/guides/tbdr-pass-fusion.md
#### pat-neonframes-stutter-16gb — 16 GB Chunked Residency, KEPT_MIPS_MB=16384 (128 GB), 720p+RETINA=0 & Compute Dominance [Mac-Ver|Medium|M1-M6|Hybrid/ARM64] | TIGHT_HEAPS, ir_cache<=64, 32 MiB chunk promotion
- Impact: neonframes 3.7x fewer hitches (368->164 ms); #1023 2 MiB pool views M2 Pro 16 GB 11.82->9.36 GiB.
- Mech: Defer residency, cap frees, 2 MiB pool views (#1023), Metal 4 placementSparse (Apple7+); scale KEPT_MIPS_MB on >=48 GB.
- Caveats: BUF_HEAP_BYTES=8 MiB & <=4 workers on <=18 GB; placement sparse is Metal-managed only.
- DNC: dead-blind-eviction-quotas (Fixed blind eviction quotas thrash.)
- Src: neonframes 7dfef3d; srt54558 fa67d6d & #66 / #91 | Rel: pat-residency-cliff, pat-evict-offlock-reaper | Guide: /playbook/guides/mach-vm-uma.md
#### pat-cfg-uav-bvhbox-zero-loss — Zero-Loss CFG UAV Fences, 4-Phi bvh_box Split & Fragment-Only TBDR Wait [Mac-Ver|Medium|M1-M6|Hybrid/ARM64] | uav_fence_sites, bvh_box is16, VICTORY_METAL_RR_FRAG_WAIT=3
- Impact: srt54558 76fe144 passes 119/119 Metal + 386 shader tests (0 spill); ZverDVD -5.5 ms M1 Max (BG_REFRESH=1 gap 12.5->3.5 ms).
- Mech: CFG uav_fence_sites emits mem_threadgroup (1|8) w/o UAV flush; split bvh_box by is16 (4 i32 ptrs); immutable root SRVs.
- Caveats: Never mark SRVs immutable in buffer-writing shaders; Apple7 needs full UAV fence.
- DNC: dead-serial-compute-blanket (Never strip barriers globally; use CFG-scoped uav_fence_sites.)
- Src: srt54558 76fe144; ZverDVD 71e49fc / eddccd8 | Rel: pat-serial-compute-direct, pat-mesh-link-32k | Guide: /playbook/guides/shaders-air-agx.md
#### pat-native-64bit-atomics-msl-cap — Native 64-bit atomics (MACBOX_ATOMIC_LOCKS=0), Direct MSL CFG cap=16 & fmedian3/fptoi bounds [Mac-Ver|Low-Med|M1-M6|Hybrid/ARM64/D3DMetal/Mullion] | MACBOX_ATOMIC_LOCKS=0, MACBOX_MSL_MAX_REDUCIBLE_BLOCKS=16, MTLMathMode.relaxed
- Impact: ATOMIC_LOCKS=0 (#165): 5.47->19.35 FPS (812->118 ms).
- Mech: Disable emulated 64-bit locks on Apple9+ native Metal; cap Direct SSA->MSL CFG at 16 blocks w/ safe 64-bit bounds + fmedian3/fptoi guards.
- Caveats: Apple7-10 lack compute forward progress (Apple11 M6 only).; Dropping bounds (nobounds) in Direct MSL caused repeatable iogpu=11 faults on M4 Max.
- Src: srt54558 #165/#147/#170/#171; dttdrv/mullion #561/#544 | Rel: lim-64bit-atomics, lim-forward-progress | Guide: /playbook/guides/shaders-air-agx.md
#### pat-sharedevent-cb-indirect-fence — Cross-CB SharedEvent, growable serial ring & barrier-only indirect compute split [Mac-Ver|Medium|M1-M6|Hybrid/ARM64/D3DMetal/Mullion] | MTLSharedEvent, MACBOX_METAL_DIRECT_INDIRECT_COMPUTE=3, mark_serial_done
- Impact: Eliminates mid-frame CPU fence stalls on indirect command submissions.
- Mech: Use SharedEvent monotonic GPU signals + CB-granular retirement vs waitUntilCompleted.
- Caveats: Keep behind_copies + MOST_PENDING_CLOSES=64 (vodka a446760).
- Src: srt54558 #114/#162/#166; dttdrv/mullion #554/#560 | Rel: pat-serial-compute-direct, pat-mullion-tbdr-passes | Guide: /playbook/guides/tbdr-pass-fusion.md
#### pat-cpu-offlock-pace-remirror — CPU-wall suite: FRAME_PACE_TARGET=16, FENCE_OFFLOCK, REMIRROR_FAST, split locks & shadow refresh [Mac-Ver|Low-Med|M1-M6|ARM64/Hybrid/D3DMetal/Mullion] | BAREMETAL_FRAME_PACE_TARGET=16, BAREMETAL_FENCE_OFFLOCK=1, BAREMETAL_REMIRROR_FAST=1
- Impact: #1082 pace_frame 11.49->5.24 ms (M4 Max 14.7->15.6 FPS, M5 Max 83.3->75.2 ms); #1075 -1.92 ms (-5.90 p95).
- Mech: FRAME_PACE_TARGET=16; FENCE_OFFLOCK=1 + parallel render/guest encoding + REMIRROR_FAST=1.
- Caveats: Never skip draws during async PSO compile (#541/#543 rejected).
- Src: BareMetalVI #1082/#1075/#1087/#1088; srt54558 #109 & WinMac d9749ae | Rel: pat-pe-core-qos-affinity, pat-watch-compaction | Guide: /playbook/guides/cpu-wall-hle-offloads.md
#### pat-agx-neutral-passes-wave-atomics — Register-neutral AGX DXIL passes (#189), HALVES_COALESCE & wave-elected half_meet atomics [Mac-Ver|Medium|M1-M6|Hybrid/ARM64/D3DMetal/Mullion] | MACBOX_HALVES_COALESCE=1, waveIsFirstLane, waveReadLaneFirst
- Impact: #189 neutral AGX passes: M3 Pro GPU 54.1->51.7 ms, p99 88.0->60.1 ms; HALVES_COALESCE=1 -1.5..2.0 ms compute (9f9528e).
- Mech: narrow_raw_loads, dedup_barriers, fold_uniform_wave_reads, contract_non_strict_fmad, v_cmp_class_f32; coalesce halves.
- Caveats: Do NOT enable agx_fast_valu=1 blindly (#256 regressed +22.63 ms on M4 Pro).
- Src: srt54558 #189 (MERGED); srt54558 9f9528e | Rel: pat-native-64bit-atomics-msl-cap, pat-apple-gpu-codegen-hygiene | Guide: /playbook/guides/shaders-air-agx.md
#### pat-perthread-mirror-xma-lut — Lock-free per-thread buffer-view mirror cache (move_epoch) & two-level XMA2 Huffman LUT [Mac-Ver|Low-Med|M1-M6|Hybrid/ARM64] | WINMAC_METAL_BUFFER_CACHE=1, metal::memory::move_epoch()
- Impact: Per-thread cache hits 76% same-frame + 12% 1-3f (~29k slots/f), -5..15% mirror CPU.
- Mech: Cache constant/table/placed views per thread keyed on move_epoch(); two-level XMA2 Huffman LUT + shared scale-factor bands.
- Caveats: Shared locked buffer-view cache regressed on lock contention; keep per-thread.
- Src: WinMac #15 (2bacf6f); WinMac #18 (2bacf6f) | Rel: pat-cpu-offlock-pace-remirror, pat-arm64-neon-helpers | Guide: /playbook/guides/cpu-wall-hle-offloads.md
#### pat-msc-serial-and-balanced-prewarm — Serialize libmetalirconverter (#24), cache runtime_options (#262) & Balanced PSO warmup [Mac-Ver|Low|M1-M6|Hybrid/ARM64] | WINMAC_MSC_SERIAL=1, WINMAC_EARLY_CACHED=1, MACBOX_CLAMP_IDLE_PRIO=startup, THREAD_PRIORITY_IDLE
- Impact: WINMAC_MSC_SERIAL=1 + WINMAC_EARLY_CACHED=1 cut ~1,150->0 refused pipelines (warm intro 0:47); #262 fixes 50-340+ s battery startup stalls; 9f73c02 overlapped warmup 2.74->1.61 s.
- Mech: Lock MSC dylib in-process calls, key cache on converter path/size/mtime; cache runtime_options in workers with startup-only THREAD_PRIORITY_IDLE clamp (MACBOX_CLAMP_IDLE_PRIO=startup, restoring workers to THREAD_PRIORITY_IDLE via CompareObjectHandles after ~30-60 advancing 3D frames); prewarm compute+prior draws+graphics_no_depth shadow casters + persist >=50 ms stalls.
- Caveats: Avoid over-extended warmup (7d70665 slowed first control 47.14->52.47 s).; NEVER leave THREAD_PRIORITY_IDLE clamp active permanently: srt54558 #315/#317 proved permanent clamp collapses GPU-bound sessions to 3-7 FPS after ~11 min at 96% GPU (M5 Pro 24 GB; =0 ran 85+ min clean).
- Src: WinMac #24 (M5 Pro 48 GB); srt54558 #262/#315/#317; vodka-macos 9f73c02 / a6d3b79 | Rel: pat-chip-msc-flags | Guide: /playbook/guides/shaders-air-agx.md
#### pat-arm64ec-crossarch-wine12-metal4 — Zero-Rosetta ARM64 Wine 12 + ARM64EC CrossArchitecture & Metal 4 Mullion scratch [Mac-Ver|Med-High|M1-M6|ARM64/Hybrid/D3DMetal/Mullion] | --arm64, MACBOX_METAL4_CMD=1, ResetToConsistentState, NotifyMemoryProtect
- Impact: Zero-Rosetta ARM64 Wine 12 + ARM64EC (--arm64) + sharded MTL4Compiler/MTL4Archive; Mullion #596/#600/#601 cut stats heap 4 GiB-><=128 KiB and d3d12_copy_memory 4.2 MB-><=32 KiB.
- Mech: Two mandatory ntdll patches for libcrossarchitecture.dll: clear stale InSimulation after ResetConsistentState; run PAGE_READONLY/PAGE_READWRITE NtProtectVM outside NotifyMemProtect spinlock; reuse immediate Metal 4 CB + residency on GPU signal.
- Caveats: Test in-pass fragment-UAV barriers under native ARM64 (see trap-arm64-metal4-frag-uav-barrier).
- Src: srt54558 #272/#273/#274 (aeadfef); dttdrv/mullion #596/#600/#601 | Rel: hyp-post-rosetta-hwtso-twotrack, trap-arm64-metal4-frag-uav-barrier | Guide: /playbook/guides/aot-hw-tso-post-rosetta.md
#### pat-vodka-mac-hud-views-zlib — 4K->720p HUD compositor, 2,176-sample typed-view probe & 16-shard zlib decode cache [Mac-Ver|Low-Med|M1-M6|Hybrid/D3DMetal/Mullion/ARM64] | inflate_cache.rs, R32_UINT, RGB9E5
- Impact: 11095dc: -28.1 MiB presenter pool (98->70 MiB), M5 Pro composite 0.435->0.195 ms M3 / 0.429->0.185 ms M4; c1bdbde: 20->0 staged alias copies/f; bc10254: 62.8->45.1 ms worst zoom frame (14->0 >60 ms on PC; missing in BareMetalVI/srt54558/WinMac).
- Mech: Sample 4K RGBA8 HUD once into persistent 1280x720 plane (exact 3:1 center texel); probe R32_UINT+RGB9E5 on 2,176 mip/vol/cube views out-of-process; 16-shard second-chance decoded-zlib cache keyed on open gen/range/cap (decode outside locks).
- Caveats: c1bdbde typed-view probe is D3DMetal-only (portable as Direct Metal readback oracle).; MetalWatch #25 (M4 Pro 24 GB): c1bdbde packed lighting views crashed open world after ~2 min (Metal 4 GPU page faults; Metal 3 broken geometry + hang; stable off). vodka-macos 42ac17f now probes Metal 4 before opting in.
- Src: vodka-macos 11095dc, c1bdbde & 42ac17f; vodka bc10254 (inflate_cache.rs) | Rel: pat-directstorage-pread | Guide: /playbook/guides/tbdr-pass-fusion.md
#### pat-metalfx-prewarm-16gb-budget-atomics — Background MetalFX prewarm (#29/#30), 16 GB stream budget & DeviceAtomics64 sizing (#544) [Mac-Ver|Low-Med|M1-M6|Hybrid/ARM64/D3DMetal/Mullion] | MTLFXTemporalScaler, MACBOX_STREAM_BUDGET_MB=2200, MACBOX_METAL_LAZY_CPU_WRAPS=0, WINMAC_TRIM_DEFER=1
- Impact: WinMac #29/#30: -80% submit (460-515->62-116 ms) & -97% page-ins (3,223->89), curing 879-1014 ms first upscale stall; AmericasLauncher v3.0.2: srt54558 RT ON at ~10.5 GB GPU on 16 GB M1 Pro (0 OOM/faults); mullion #544: 20.1->6.3 ms per lock dispatch on M1 Max.
- Mech: Prewarm MTLFXTemporalScaler on background utility queue; cap 16 GB stream pool (MACBOX_STREAM_BUDGET_MB=2200) + eager CPU wraps (MACBOX_METAL_LAZY_CPU_WRAPS=0) + WINMAC_TRIM_DEFER=1 (avoids 21.2 ms submit stall); size DeviceAtomics64 dispatches to ~32K resident threads instead of 4,096 TotalLaneCount.
- Caveats: mullion #544 is mac_verified_adjacent (D3D12-on-Metal 4 compute workload on M1 Max).
- Src: WinMac #29/#30/#33 (M5 32 GB); AmericasLauncher v3.0.2 #8 (M1 Pro 16 GB); mullion #544 (mac_verified_adjacent, M1 Max) | Rel: pat-retina-metalfx, pat-residency-cliff | Guide: /playbook/guides/rt-bvh-metalfx-denoised.md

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
|`bn-shared-residency-cliff` (Partial·Low-Med)|521k+ Wire/Unwire events/8.9 s (3.4x FPS drop, 0.5-1.2 s GPU gap) >~13.7-17 GiB on 24 GB; -6.3% at 8.1 GiB.|Clamp VRAM <=80-85% recMaxWorkingSetSize; move remaining sets to per-CB useResidencySet (<=32/CB) off remap locks. (*2-4x FPS recovery; -2 to -5 GB wired; eliminates 16 GB panics*)|pat-residency-cliff, pat-evict-offlock-reaper, trap-residency-queue, trap-hold-release-heap-blowup, hyp-pso-warm-cullfirst, hyp-band-step, dead-dedicated-tex-vs-heap, diag-ioreg-ioaccelerator|
|`bn-shared-aliased-uma` (Partial·Low-Med)|~4% stale textures; Device fails 100% of aliased M4 reads; blanket ResourceAlias slows non-aliased passes (70|Scope ResourceAlias to mach_vm_remap/NoCopy spans (Device elsewhere) & defer unmap until GPU completion. (*Eliminates ~4% stale textures and silent aliased-memory corruption*)|pat-watch-compaction, hyp-tiled-poolheap-alias, hyp-destinations-bitmask, trap-madvise-darwin|
|`bn-shared-tbdr-hdr-retina` (Open·Low-Med)|Blanket ShaderWrite kills Apple5-9 compression (+18-41% cost); PQ lag 22 ms; Retina 3K OOMs 24 GB.|Pre-bind blit upgrade (pat-minimal-tex-usage), linear EDR blit (#160/planes.rs), RETINA=0 + MetalFX. (*-10 to -25 ms GPU (+20-41% FPS); -3 to -6 GB RAM; removes 40 FPS cap*)|pat-minimal-tex-usage, pat-mullion-tbdr-passes, pat-hdr-edr-compose, pat-retina-metalfx, trap-depth-mtlheap, trap-hdr-pq-compositor, trap-metalfx-first-frame, dead-linear-rt-aliasing, dead-display-sync-off|
|`bn-shared-samplers-mesh` (Partial·Low-Med)|179-636 refused SM 6.6 shaders (>16 samplers/image_get_lod); 24-32 KiB mesh+pixel crashes Apple 9 XPC|Dedup samplers in Tier 2 AB (<=996 M1/M2, 500K M3-M6) + calculate_lod; BareMetalVI #914 cuts M3 Pro refusals 199->47. (*Unlocks 179-636 refused shaders & eliminates M4 Pro/Max mesh XPC crashes*)|pat-mesh-link-32k, pat-merge-indirect-mesh, err-indirect-mesh-clamp, err-kk-wa19-spill|
|`bn-shared-wave64-hwrt-ir` (Partial·Medium)|Unconditional BVH wastes 16-18 ms; emu f16 bloats SPIR-V/MSL; Wave64->32 breaks ballots (#31/#80) & denorms|Inline BVH_LANES + HWRT (#68/#468); native fp16; MACBOX_HALVES_ORDER=1 (#80) & 4-op FMin/FMax (#81). (*+40% RT FPS; 2.0-3.6x f16/compute speedup; clears night RT tint & popping*)|pat-bvh-lanes, pat-native-f16-mvk, pat-serial-compute-direct, pat-wave64-halves, pat-rt-descriptor-remirror, pat-chip-msc-flags, pat-arm64-neon-helpers, err-scalar-robust-buffer, err-kk-wa3-ballot, dead-serial-compute-blanket, dead-global-fragment-fence|
|`bn-shared-metal4-cbs-indirect` (Solved in SteamARM / MoltenVK·Medium)|Per-list MTL4Alloc hits 4.5s+ stalls; sparse ExecuteIndirect wastes 2-4x GPU|Pool allocators + Metal 4 barriers (SteamARM); compact indirect (pat-icb-indirect); SERIAL_COMPUTE=direct (#83). (*-20+ GB allocator bloat; prevents 270 MHz GPU clock-down; ~3x sparse indirect FPS*)|pat-icb-indirect, dead-dense-icb-4gb-arena, dead-cb-oversplit-4gb-cap, err-kk-wa11-compiler-mt|

### B. Native Metal / Pure ARM64

|ID|Wall|Attack Pointer|IDs|
|:--|:--|:--|:--|
|`bn-native-title-lock` (Open·Med-High)|BareMetalVI #1001 (M1 Max 32 GB): single submit thread burns 156/189 ms (82%,|Move host work off TITLE thread onto QOS_CLASS_USER_INITIATED workers (pat-pe-core-qos-affinity), drop remap locks before host D3D12 calls, (*-50 to -85 ms CPU (2-3x FPS lift toward GPU floor)*)|pat-evict-offlock-reaper, pat-arm64-neon-helpers, hyp-gpu-guest-descriptors, hyp-arm64-fpcr-ah-aot, hyp-mtl4-allocator-fillclose, err-kk-wa11-compiler-mt|
|`bn-native-dstorage-spin` (Open·Low)|1.7M/s spin-polls cause XNU E-core demotion; promoting 10 threads on 6 P-cores spiked <5 FPS 0% -> 11%.|Profile Sleep(0)/Sleep(1) sites (<100 us) & replace w/ os_sync_wait. Cap USER_INITIATED <= P-cores (*-5 to -15 ms CPU; eliminates E-core demotion & improves 1% lows*)|pat-pe-core-qos-affinity, pat-mach-audio-xma, pat-console-insn-prepatch, dead-high-priority-oversub|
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

### 3A. 41 Darwin & Metal Runtime Traps

- trap-residency-queue [C·metal_runtime|M1-M6|15-27] **Kernel Wire/Unwire cliff (~13.7 GiB on 24 GB) & queue-attached ResidencySet**: 521k+ Wire/Unwire/8.9s (MVK #2890: 3.4x drop, 83% idle, 0.5-1.2s gap MacBox #58); iogpu.wired_limit_mb can't move ~13.7 GiB cliff. Fix: Clamp <=80-85% recMaxWorkingSetSize on 16 GB/Series X; per-CB useResidencySet (<=32/CB) off remap locks.
- trap-autoreleasepool [C·metal_runtime|M1-M6|15-27] **Missing @autoreleasepool on .contents, read_texels & background PSO threads**: 617 MiB/86 s or 3.7 GB/30 m leaks on readback/PSO threads (~2 GB/min). Fix: Wrap .contents, MACBOX_TEXTURE_BACK=1, fence waiters, & PSO/reaper jobs in @autoreleasepool (nxnative
- trap-madvise-darwin [H·darwin_vm|M1-M6|15-27] **Darwin mprotect(PROT_NONE) + madvise(MADV_FREE) frees 0 bytes (+ MADV_DONTNEED / F_NOCACHE nuance)**: madvise(MADV_DONTNEED) leaves Mach dirty pages resident on Darwin. Fix: Use vm_deallocate / mach_vm_map_overwrite or free-lists; never rely on Linux MADV_DONTNEED.
- trap-usb-archive [H·darwin_vm|M1-M6|15-27] **External USB SSD MTLBinaryArchive copies 3.5-5 GB into RAM**: NSDataReadingMappedIfSafe treats USB APFS drives as unsafe to mmap, copying 3.5-5 GB archives into Malloc Large RAM. Fix: Open local archives w/ NSDataReadingMappedAlways (nxnative #1817: 19.0 -> 12.2 GB RAM,
- trap-vertex-archive [H·metal_runtime|M1-M6|15-27] **Concurrent serializeToURL: & fragment-less PSOs poison MTLBinaryArchive**: Concurrent serializeToURL: (gran-turismo-mac#144) or fragment-less render/mesh PSOs (MacBox #44) lose ~91% of MTLBinaryArchive Fix: Load existing archives read-only, filter fragment-less PSOs,
- trap-m3pro-depth-oom [H·metal_runtime|M3,M4,M5,M6|27] **M3 Pro (macOS 27.3) >=4096x4096 Depth clear throws OOM & macOS 27 <2^39 VA reserve**: Clear-only pass on >=4096x4096 Depth32F throws OutOfMemory (nxnative #2306); 27 reserves ~24 GiB inside <2^39. Fix: Zero large Depth16/32F via row-band blits from 4 MiB zero buffer; support VAs crossing 2^39 (<2^40).
- trap-endresidency-unwire [H·metal_runtime|M1-M6|15-27] **endResidency does not unwire pages until a GPU command buffer executes**: endResidency leaves physical pages wired in IOGPU until a GPU CB executes (llama.cpp #25937), spiking RAM on arena teardown. Fix: Drain a lightweight GPU CB after arena eviction or residency teardown.
- trap-mtlio-singleton [C·metal_runtime|M1-M6|15-27] **Multiple MTLIOCommandQueue instances silently deadlock IOGPU**: Recreating MTLIOCommandQueue on resets silently deadlocks Apple IOGPU: completion handlers never fire w/ zero error Fix: Enforce ONE process-lifetime singleton MTLIOCommandQueue per MTLDevice.
- trap-pthread-stack [H·darwin_vm|M1-M6|15-27] **Secondary macOS pthreads default to 512 KiB stack (shader compiler crash)**: Secondary pthreads default to 512 KiB stack, crashing deep SPIRV-Cross/NIR/DXIL CFG recursion (MoltenVK #2907). Fix: Standardize worker pthreads to 8-16 MiB virtual stacks (pthread_attr_setstacksize) & cap
- trap-depth-mtlheap [H·metal_runtime|M1-M6|15-27] **Persistent Depth/Stencil textures in MTLHeap cause driver instability**: Persistent Depth/Stencil in MTLHeap causes driver instability & corruption (MoltenVK #2916). Fix: Use dedicated MTLDevice allocs for persistent Depth/Stencil & Memoryless for intra-pass depth.
- trap-hdr-pq-compositor [H·metal_runtime|M1-M6|15-27] **Raw HDR10 PQ 22 ms macOS compositor trap & Metal 4 ObjC double-init object leak**: Raw HDR10 PQ hits 22 ms compositor (vs 6-8 ms); ObjC double-init after new in Metal 4 leaks millions of objects (Mesa !43640). Fix: Blit HDR10 PQ + UI -> linear FP16 BT.2020 EDR (MVK_HDR_LINEAR=1)
- trap-rosetta-va-hole [H·darwin_vm|M1-M6|26,27] **Rosetta 2 385 GiB unmappable VA hole & macOS 26 8 GB __PAGEZERO collision**: Rosetta 2 reserves ~385 GiB (0xFC0000000-0x6FFFFFFFFF), crashing MAP_FIXED console allocs (shadPS4 #4157) Fix: Target native ARM64 (27 cross-architecture-support: 4 KiB + <4 GiB VA + HW TSO, or AOT+FEX)
- trap-archive-key-collision [H·metal_runtime|M1-M6|15-27] **GPU-name-only MTLBinaryArchive key collision on builds/flags (BareMetalVI #1002)**: GPU-name-only archive keys collide on shader variants/flags (BareMetalVI #1002). Fix: Key archives by GPU + macOS/Metal + option hash; MACBOX_METAL_ARCHIVE_READ_ONLY=1 (#86) in A/B.
- trap-rosetta-smc-dczva [C·silicon_uarch|M1-M6|15-27] **No Rosetta 2 runtime SMC patching & no unconditional ARM64 dc zva for 64-byte clzero**: Runtime SMC under Rosetta 2 crashes/stales JIT; 64B clzero -> ARM64 dc zva zeroes 128B, corrupting adjacent 64B. Fix: Pre-patch at PE load; lower clzero to two NEON stp qScratch stores; call sys_icache_invalidate(addr,
- trap-cacheline-128 [M·silicon_uarch|M1-M6|15-27] **128-byte L2 cache line vs x86 align(64) false sharing**: L2 cache lines are 128 bytes vs x86 64 bytes; align(64) atomic stripes false-share over pairs. Fix: Pad contended atomic stripes & per-thread slots w/ align(128).
- trap-mtl4-unretained [C·metal_runtime|M1-M6|26,27] **MTL4CB unretained resource references & bare gpuAddress page faults**: MTL4CB does NOT retain bound resources; bare gpuAddress faults unless resident. Fix: Track per-CB lifetimes w/ ResidencySet / completion fences before freeing host objects.
- trap-archive-usage-lmdb [C·metal_runtime|M1-M6|15-27] **Metal archiveUsage.db 1 MB LMDB map fills permanently (MDB_MAP_FULL)**: Metal's internal archiveUsage.db uses a fixed 1 MB LMDB map that Metal never trims Fix: Delete archiveUsage.db on startup when >768 KB (and no other process holds the cache folder)
- trap-metalfx-first-frame [C·metal_runtime|M1-M6|15-27] **MTLFXTemporalScaler compiles kernels on first encoded frame (up to 134 s stall)**: MTLFXTemporalScaler compiles its kernels on the first encoded frame (not at creation), Fix: Construct and warm 1 dummy frame on a dedicated background thread/queue (WMTFXTemporalScalerInfo.warm)
- trap-libcpp-atomic-wait [H·darwin_vm|M1-M6|15-27] **libc++ std::atomic::wait burns 10-20% encoding thread in QPC/mach_continuous_time**: libc++ std::atomic::wait calls high_resolution_clock (mach_continuous_time / Wine QueryPerformanceCounter syscall) before Fix: Guard w/ if (val.load(order) == old) val.wait(old, order) (wait_while).
- trap-ro-wrap-silent-drop [C·metal_runtime|M1-M6|15-27] **bytesNoCopy silently drops GPU writes to pages that were read-only at wrap time**: Metal maps bytesNoCopy pages w/ their protection at wrap time and silently drops GPU writes to pages that were read-only when Fix: Wrap a read-write mach_vm_remap(..., copy=FALSE) alias (VICTORY_METAL_WRITABLE_ALIAS=1),
- trap-wine-qos-eperm-spin [H·darwin_vm|M1-M6|15-27] **Wine QoS EPERM, SharedEvent premature wake spin & ARM64 silent div-by-zero**: SetThreadPriority hits EPERM and drops thread out of Darwin QoS; subsequent spinlocks stall P-cores. Fix: (a) Distinguish thread QoS vs task-level QOS_OVERRIDE (no root needed for mach_task_self())
- trap-hold-release-heap-blowup [H·metal_runtime|M1-M6|15-27] **HOLD_RELEASE=1 on MTLHeap textures blows heaps 160->590 & stalls submit 400-550 ms**: Deferring release (HOLD_RELEASE=1) on MTLHeap-backed textures prevents heap space reuse, Fix: Hold ONLY non-heap wraps ([res heap] == nil) and drain on a dedicated serial GCD queue inside
- trap-metal-profiling-distortion [M·metal_runtime|M1-M6|15-27] **Per-encoder GPU timestamps inflate 40 us gaps & .gputrace balloons to 19 GB**: Per-encoder GPU timestamp sampling (VICTORY_METAL_GPU_TIMES) inflates real ~40 us encoder gaps (97k/15 s in Instruments) to Fix: Use Instruments Metal System Trace or metalperftrace w/o per-encoder timestamp overhead.
- trap-open-encoder-sigabrt [C·metal_runtime|M1-M6|26,27] **M3 Max Metal SIGABRTs even w/ MTL_DEBUG_LAYER OFF on open encoders**: Calling encodeSignalEvent:, encodeWaitForEvent:, commit, or opening a 2nd encoder while an encoder is open SIGABRTs even with Fix: Enforce a strict single-active-encoder state machine and call endEncoding before any event, commit,
- trap-memoryless-zeros-views [H·metal_runtime|M1-M6|15-27] **Memoryless loads 00000000 on encoders, fakes MTLHeap offsets & forbids all newTextureView**: MTLLoadActionLoad on encoders on Memoryless reads 00000000; Private/Shared MTLHeaps accept Memoryless textures silently. Fix: Use Memoryless only for single-pass Clear/DontCare -> DontCare/MultisampleResolve.
- trap-bytesnocopy-4gb-trunc [H·darwin_vm|M1-M6|15-27] **bytesNoCopy >4 GiB truncates indexed/indirect offsets (4 GiB+x -> x) & requires 1 VM region**: Wrapping 8 GiB on M4 Max passed shader bindings, but indexed/indirect Metal commands truncated 4 GiB+x to x (Bloodborne) Fix: Wrap ONLY contiguous canonical RW backing slabs <= 4 GiB - 16 KiB (recommended 1-2 GiB) and resolve
- trap-x18-tso-sptm-darwin [C·darwin_vm|M1-M6|26,27] **x18 UNTIL-SWITCH zeroing, TSO non-inheritance/9% Metal hit & macOS 27 HVF SPTM panic**: Unentitled TPIDR_EL0 bit 48 wipes on switch (double-toggle traps); thread_set_x86_64_compat not inherited & slows Metal ~9% Fix: Store guest TEB in GPR/TLS on unentitled lifts; keep Metal encode off TSO threads
- trap-validation-oob-oslog-rxjit [H·metal_runtime|M1-M6|15-27] **MTL_SHADER_VALIDATION misses OOB stores, os_log breaks GPU capture & RW-first JIT fault drops RX**: OOB buffer writes (+64/+100k floats) reported no commandBuffer.error even w/ validation ON Fix: Keep debug bounds checks in shader translator, disable os_log during capture,
- trap-mpp-tensorops-ane-gates [H·metal_runtime|M1-M6|26,27] **Metal 4 TensorOps/MPP silent bugs (F-46 SIGSEGV) & ANE IOKit entitlement / Path-A crash**: tensorSizeAndAlignWithDescriptor: SIGSEGVs w/o strides while newTensorWithDescriptor: requires strides==nil Fix: Pass 4-arg reduce_rows, mode::multiply_accumulate & is_valid_element
- trap-perqueue-private-scratch [C·mach_vm_uma|M1-M6|26,27] **Per-MTLCommandQueue hidden private shader stack memory (0 in currentAllocatedSize)**: Per-queue private scratch allocates at 32 threads and scales w/ queue count. Fix: Enforce 1 shared MTLCommandQueue, tight maxTotalThreadsPerThreadgroup,
- trap-rootview-32mib-bvh-cliff [C·shaders_air_agx|M1-M6|15-27] **translate_root_view 16/32 MiB window masks software BVH cost & breaks indoor GI**: MacBox #114 (M4 Max 48 GB): clamping root SRV/UAV views to CHUNK=16/MAX_BUF=32 MiB truncates SW BVH arenas -> missed rays, Fix: Check root-view clamping before blaming shader xlat for indoor GI,
- trap-fg-3drawable-nullcbv [C·darwin_io_tdp_runtime|M1-M6|15-27] **CAMetalLayer 3-drawable FG stalls (90-560 ms), null 0x0 CBV BIF0 faults & D3DMetal missed fence events**: (1) MetalFX FG (>45 ms GPU) hits 3-drawable CAMetalLayer cap, stalling nextDrawable 90-560 ms (srt54558 8ed3a75) Fix: Gate FG on fg_inflight_drawables <= 1; bind dummy 0 buffer or skip unreadable 0x0 CBVs
- trap-unix-watch-vgpr-cap [C·shaders_air_agx|M1-M6|15-27] **Unix SIGSEGV+mprotect Dark Rooms (#46), 64-VGPR paired_exact Cap (#47) & Wine 9 mimalloc v3 (#20)**: (1) MACBOX_UNIX_WATCH=1 causes 4x false faults, TLBI shootdowns & dark interiors (#46) Fix: Keep UNIX_WATCH=0, FAST_IR=0, INDIRECT_NO_CLAMP=0 (Apple7); lift 64-VGPR cap w/ occupancy check
- trap-shape-padding-audio-fd [C·metal_runtime|M1-M6|15-27] **SHAPE_TABLE padding leak, D3DMetal WriteBufferImmediate no-op, CoreAudio 44.1 kHz, ulimit -n & MVK BDA**: (1) Uninit SHAPE_TABLE padding leaks ~160 MiB/min (2.36M shapes/10m); (2) D3DMetal 4.0b3 ignores WriteBufferImmediate Fix: (1) Zero 4 padding words (e405bf2: 2.36M->96.9k); (2) copy-zero via upload buffer (8b8de943)
- trap-detached-residency-eviction [C·mach_vm_uma|M1-M6|15-27] **Detached ResidencySet ~2 s drop, validation zerofill & unsynced IOGPUGroupMemory panic**: Detached requestResidency() drops after ~2 s (#115); MTL_SHADER_VALIDATION=1 zerofills unattached sets (0 on M4 Pro, #164). Fix: Use queue-attached residency under shader validation (#164); 4-step teardown: stop encode -> wait GPU -> detach -> release.
- trap-wine-spatial-audio-d3dmetal-amd [C·wine_d3dmetal|M1-M6|15-27] **Wine mmdevapi spatial-audio timer leak, D3DMetal AMD spoof & Apple8 16,384-px drop**: ~4,502 leaked audio_client_timer threads/1h burn 74% kernel CPU (~15 FPS, srt54558 #182/zzoko 0020). Fix: Stop audio stream/timer on mmdevapi release; ignore AMD adapter spoofs on macOS D3DMetal; clamp Apple8 viewports to [0, largest].
- trap-baremetal-valuewait-stall [H·sync_stall|M3,M4,M5|26,27] **BareMetalVI #1085 CPU-held value-wait opening-shot 1-2 FPS stall (~0.7 s/CB)**: Opening-shot 1-2 FPS stall (~0.7 s/CB, ~500 hold-queue pumps/f) 8/8 on 24 GB M4 Pro; RESIDENCY_SETS=1 stalled 8/8, =heap failed 12/13. Fix: Trace SharedEvent producer/waiter timelines.
- trap-phys-chunking-residency-wedge [C·metal_runtime|M3,M4,M5,M6|26,27] **32 MiB lazy physical-heap chunking triggers 30s IOAccelerator wedge (#278)**: srt54558 4c0c59c 32 MiB lazy physical-heap chunking causes ~30-32.8 s GPU submit stalls (M3 Max 100% IOAccelerator wedge until reboot; #278/#254/#286); cross-VA MTLBuffer aliasing causes 60-64/64 stale GPU reads and 33-60 -> 20-25 ms BVH compute slow states on M4 Pro 48 GB (#312). Fix: Stopgap MACBOX_METAL_PHYS_CHUNK_MB=0 (#285); promote lazy backing before exposing pages in cover_inner (#295; WinMac metal/pages.rs:188 Named::expose->resident_now); NEVER alias the same physical pages across two distinct MTLBuffer GPU VAs (#312: keep reads/writes on a single MTLBuffer or copy explicitly).
- trap-arm64-metal4-frag-uav-barrier [C·metal_runtime|M1-M6|27] **In-pass fragment-UAV memoryBarrierWithResources fails on Metal 4 & native ARM64 Metal 3 (#280)**: In-pass memoryBarrierWithResources w/ Fragment in afterStages leaves ~45% stale pixel-shader UAV reads on BOTH MACBOX_METAL4_CMD=1 AND default Metal 3 under native ARM64 Wine (263/266 vs 266/266 Rosetta). Fix: Close the render pass (endEncoding), block pass merging, and reopen a Load/Store continuation pass around fragment UAV writes (srt54558 #307 passes 18/18 across Rosetta, FEX, CrossArchitecture, and ARM64EC gnullvm on both Metal 3 & 4).
- trap-csvalid-focus-p10-exit-xpc-storm [C·darwin_runtime|M1-M6|26,27] **Focus-time CS_VALID loss (#26), P10 exit CB wedge (#291/#311) & MTL4Compiler XPC storm (#308/#313)**: (1) Wine passes on-disk codesign yet loses CS_VALID on first window focus, silently disabling MTLFXTemporalScaler (MetalWatch #26, M1 Max 64 GB); (2) exit teardown draining only serial events wedges IOGPUWorkQueue at P10 (1578 MHz / ~33 W, 0.00 GPU ms/s until reboot; #291/#311); (3) unbounded cold MTL4Compiler XPC storm freezes MTLCompilerService for 86 min (btn_rst hard reset on M4 Max; #308/#313). Fix: Run codesign --verify --strict --arch x86_64 on bundled libMoltenVK.dylib and ad-hoc re-sign only that dylib (restores CS_VALID=Valid & 258/258 tests); refcount every committed CB until completion handler (MACBOX_METAL_EXIT_DRAIN_MS=5000); keep warm Metal 3 caches when MACBOX_METAL_MTL4_COMPILER is unset and bound XPC concurrency.
- trap-d3dmetal4b4-metalfx-ngx-and-bug284 [H·metal_runtime|M1-M6|26,27] **D3DMetal 4.0b4 MetalFX 9 s stall (#2), bug_type 284 FG differential (#27) & 62% 5x GPU cliff (#35)**: (1) D3DMetal-only GPTK 4.0b4 clears 8/8 4.0b3 queue-0 stalls (78m/210m+ clean) and clears 0xBAD00004 with zero-byte nvngx_dlss.dll, yet enabling MetalFX on M4 Max re-triggers a silent N-1 queue-0 fence stall in ~9 s even with FG off (vodka-macos #2); (2) bug_type 284 freeze differential on M1 Max: FG-on code 2 GPU hangs (MMU interrupt) vs FG-off code 3->4 revoked GPU with 3x nonzero BIF0 read-faults 192 B apart in 4 KiB region at 13.2/51.8 GiB, 0 refused wraps (MetalWatch #27); (3) 58%->62% (1120x624->1184x672) 5x GPU cliff (30-40->212 ms) with flat 11.6-12.4 GiB RAM in heavy vegetation scenes (WinMac #35, M5 Pro 24 GB). Fix: On D3DMetal 4.0b4 M4 Max, place zero-byte nvngx_dlss.dll next to nvngx_dlssg.dll and keep MetalFX off pending Apple fix; diagnose bug_type 284 by FG-on code 2 vs FG-off code 3/4 BIF0 stride; keep Balanced <=58% on M5 Pro 24 GB (62% cliff quarantined pending fix).

### 3B. 28 Apple Metal / RDNA2 Compiler Errata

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
|`err-int-rt-clear`|`Integer RT Float Clears (MacBox fix/MB-035)`|M1-M6 (15-27)|Metal full-clear turns +inf->0 on UINT32, -1->0xffffffff, +inf->0x80000000 on SINT32 (DoF blocks).|Apply D3D11.3 5.2.3.1 conversion before clear (+inf->0xffffffff UINT32.|
|`err-scalar-robust-buffer`|`Scalar robustBufferAccess (mach9 #62) + Xcode 27 .metallib`|M1-M6 (26,27)|Scalar SSBO bounds checks bloat MSL 4-10x (2.1-11.9x slower); Xcode 27 .metallib fails on 26.|Emit 1 overflow-safe check per packed_float4 (4.4x faster); set MACOSX_DEPLOYMENT_TARGET=15.0.|
|`err-indirect-mesh-clamp`|`Indirect Mesh Clamp (n,0,0) & Masked-Store Immediate Patching (MacBox #66/#77)`|M3,M4,M5,M6 (26,27)|Dropping (n,0,0) mesh records causes black near-camera sand (M4 Max/M5 Pro); raw scans overwrite vextracti128.|Preserve (n,0,0)->(n,1,1) records (#66); decode true insn boundaries before patching (#77).|
|`err-msl-extract-bits-ub`|`MSL extract_bits UB (offset + bits > 32)`|M1-M6 (15-27)|MSL extract_bits(val, off, bits) is UB when off + bits > 32 (corrupts upper bits).|Clamp bits = min(bits, 32u - off) when off < 32, return 0 when off >= 32 (BFE_NATIVE).|
|`err-apple7-10-ftz-subnormal`|`Apple7-10 (M1-M5) FP32 FTZ Exponent Guard`|M1,M2,M3,M4,M5 (15-27)|M1-M5 (Apple7-10) lack full FP32 denormal parity, breaking naive bit-level non-zero/FTZ checks.|Test ((bits & 0x7F800000u) != 0u) && ((bits & 0x7F800000u) != 0x7F800000u) for LEGACY_NEUTRAL (excludes both|
|`err-loop-header-barrier`|`Post-Dominator Loop-Header Barrier Deadlock (branch_regions)`|M1-M6 (15-27)|Naive post-dominator barrier placement sinks barriers into divergent loop headers (2.0 s GPU watchdog).|Use structured branch_regions uniformity so barriers never enter non-uniform loop headers.|
|`err-vinterp-p2-f16`|`VOP3 omod / clamp / opsel dst-high on f16 Interpolation`|M1-M6 (15-27)|Writing v_interp_p2_f16 (or VOP3 16-bit results) w/o honoring op_sel[3] high-half destination drops the packed f16 V-coordinate /.|Apply omod + clamp + single f16 rounding (Darner VIctory e29391f / Gimzzy 3.0.0 default-on LARP_INTERP_HIGH_HALF=1|
|`err-made-partial-one-round-f64`|`16-bit partial() Writes, Empty-EXEC, one_round Uniformity & No Metal FP64`|M1-M6 (15-27)|16-bit partial() clobbers sibling half under empty EXEC; one_round breaks divergent loop exits; no Metal fp64.|Preserve inactive 16-bit halves, skip one_round uniformity on divergent exits, emulate/reject ActiveF64.|
|`err-split-join-descriptor`|`Per-Lane Descriptor Join on SIMD32 / Multi-Wave (larp #1118/#1347)`|M1-M6 (15-27)|Scalar descriptors reloaded inside per-lane skips (s_cbranch_execz/vccz) & joined afterward differ on lanes|Widen skips only in single-wave (<=32 threads); on Wave64-on-Wave32 (M1-M6) or multi-wave,|
|`err-typed-uint-null-views`|`Strict Typed UINT Texture/Atomic & Null UAV Channel Class (larp #1293/#819)`|M1-M6 (15-27)|Float textureLoad on R32/R16/R8_UINT, raw atomics on typed R32_UINT/SINT buffers,|Emit uint loads for int-only consumers (keep v_bfi_b32/v_and_or_b32/v_permlane16 type-neutral so float sign-bit|
|`err-msl41-bloat-clt-matmul`|`MSL 4.1 2x Cold Bloat & CLT Missing matmul2d`|M1-M6 (27)|Xcode 27 inflated metal_tensor/MPP headers making MSL 4.1 compile 2.0-2.6x slower than 4.0|Default MSL stacks to MTLLanguageVersion4_0 (4.1 opt-in only); precompile MPP/NAX .metallib w/ full Xcode 27 SDK|
|`err-simd-shuffle-oob-inf-cull`|`simd_shuffle OOB UB & -Inf Vertex Culling`|M1-M6 (26,27)|On M3 Max, simd_shuffle(v, lane+32) produces lane & !3 UB (not 0 or wrap).|Mask all Wave64->Wave32 shuffle lane indices w/ & 31; convert vertex +/-Inf xyz to quiet NaN (positionInfToNan).|
|`err-apple9-atomics-bfloat-fastmath`|`Apple9 64b Atomics / bfloat Shuffle / Fast-Math`|M3,M4,M5,M6 (26,27)|Apple9 macOS 27 compiles ONLY void atomic_min/max_explicit on atomic_ulong (no atomic_long, no 64b CAS/add)|Emulate 64b CAS/add via 32-bit paths, bitcast bfloat to ushort for shuffles,|
|`err-async-copy-banned-m5-cast`|`simdgroup_async_copy Banned & M5 Cross-Family Cast`|M1-M6 (26,27)|macOS 27 rejects inline-asm air.simdgroup_async_copy; on Apple10+ (M5 Pro, Mullion probe),|Never emit air.simdgroup_async_copy inline asm; retain PixelFormatView on cross-family compressed casts even on|
|`err-selective-bounds-attrvertex`|`MSC FAST_IR OOB & DXIL attributeAtVertex (MacBox #106 / larp-macos 83a825ad)`|M1-M6 (15-27)|MACBOX_METAL_FAST_IR=1 strips MSC bounds checks globally, breaking D3D12 OOB-read=0 CS (#67 night green/rainbow RT flood).|Keep FAST_IR=1 w/ BLAKE3 allowlist MACBOX_METAL_BOUNDS_SHADERS on affected irradiance-cache CS (MacBox #106)|
|`err-med3-nan-fptoi-pgo`|`v_med3_f32 NaN-MAX + fptosi/fptoui UB + M5 PGO fault`|M1-M6 (15-27)|(1) v_med3_f32 / MSL fmedian3 under fast_math turns NaN into MAX (65504.0), causing bloom white flashes (srt54558 #171).|Use MTLMathMode.relaxed or explicit NaN->least select, keep IRCompilerPatchFloatToUnorm on compute UAVs,|
|`err-flat-uav-fence-and-argbuf-struct`|`larp #2182 / Mullion #505 / vodka b419376 & larp #5225`|M1-M6 (26,27)|(1) Lowering UAV writes via Fields::Image|Fields::Buffer omits non-LDS Fields::Flat global stores/atomics from s_barrier (live in BareMetalVI lower.rs:1523 & vodka-macos c854a2e lower.rs:3340); (2) duplicate nominal argbuf_struct in merged VS+HS causes Failed to materializeAll; (3) non-16px viewports (1512x982, 853x480) stripe reflections & 8x8+2px halos overflow 1,536 B scratch.|Include non-LDS Fields::Flat in UAV fence classification; deduplicate nominal argbuf_struct; align scaled reflection targets to 16 px and size full-res 12x12 halo scratch to 4,608 B (stride 16).|
|`err-direct-msl-mathmode-rgb32-bytesperrow`|`srt54558 #319 / vodka-macos #5/#6 (LARP_RGB32_RAW=1) / mullion #613`|M1-M6 (26,27)|(1) Direct MSL compute (MACBOX_METAL_DIRECT_MSL=1) folds runtime NaN compares under both MTLMathModeFast and MTLMathModeRelaxed on M4 Max (#319); (2) Apple Oct 2026 Metal Feature Set Tables confirm native RGB pixel formats start only at Apple11 (M6), and D3DMetal 4.0b4 returns (x,0,0) on R32G32B32 typed buffer SRVs (#5/#6, D3DMetal-only); (3) uint32_t width (1<<28) * 16 B overflows bytesPerRow to 0 at >=4 GiB in MTLBuffer.newTexture (mullion #613).|Set MTLMathModeSafe + MTLMathFloatingPointFunctionsPrecise on Direct MSL compute pipelines; replace R32G32B32 typed SRVs in D3DMetal with 4-byte-aligned raw dword windows + stride-12 rawBufferLoad (LARP_RGB32_RAW=1); widen bytesPerRow calculation to uint64_t.|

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

## 5. Verified Dead Ends (43)

- dead-clean-block-twin-fast **Blanket clean-table block reuse & untargeted TWIN_FAST (chip-dependent)** (BareMetalVI #999 (M5 Max) vs #1000 (M1 Max)): 0 hits on clean-block reuse; TWIN_FAST=1 hurt M5 Max -18% (10.64->8.77 FPS) while lifting GPU-bound M1 Lesson: Gate CPU/GPU tradeoffs by chip/bottleneck profile & verify cache hit rates. See: pat-watch-compaction, pat-depth-blit-readback
- dead-upload-budget-24 **UPLOAD_BUDGET_MB=24 combined w/ NMT_PAGES=1** (ForjaVI (M2 Pro 32 GB)): Dropped FPS to 7.6 (3% <5 FPS), slowed loading, & corrupted textures. Lesson: Fix write-watch contention vs arbitrarily throttling uploads. See: pat-watch-compaction, pat-bcpack-tables
- dead-high-priority-oversub **VICTORY_METAL_HIGH_PRIORITY=2 (promoting texture pool threads above P-cores)** (ForjaVI (M2 Pro, 6 P-cores)): Regressed median FPS (9.9->9.45) & spiked <5 FPS 0%->11% (10 high-prio threads on 6 P-cores). Lesson: Keep high-priority threads <= P-cores; leave detile/BCPack/audio on QOS_CLASS_UTILITY. See: pat-pe-core-qos-affinity, pat-mach-audio-xma
- dead-serial-compute-blanket **Unguarded MACBOX_METAL_SERIAL_COMPUTE=0** (MacBox #39 (M5) & ForjaVI (M2 Pro)): All-white frames on M5 (dropped auto-exposure barrier) & M2 Pro 8.8->7.1 FPS (26% <5 FPS). Lesson: Only overlap proven non-dependent dispatches; keep implicit exposure ordering. See: pat-serial-compute-direct, pat-cfg-uav-bvhbox-zero-loss
- dead-naive-mip-drop **Naive top-mip dropping on mutable textures** (MacBox #20 (closed by maintainer)): Saved 2.86 GiB (17.43->14.57 GiB), but later writes mutated omitted mips w/o refreshing views. Lesson: Only mip-drop immutable textures or use startup engine band stepping. See: hyp-band-step, pat-residency-cliff
- dead-discrete-pc-uma-port **Blindly porting discrete-GPU VRAM tricks to Apple Silicon UMA** (foxhound #586 (+22% PC) & VIctory-xmem #408): foxhound #586 worsened p95 (86->105-111 ms); xmem #408 raised CPU planning time. Lesson: Benchmark on real Apple UMA reporting p95/p99 & CPU+GPU totals. See: pat-residency-cliff, hyp-tiled-poolheap-alias
- dead-skip-compute-async-residency **Skipping compute PSOs on cold cache & ASYNC_RESIDENCY** (MacBox #47 (M5 24 GB) & ForjaVI): Skipping compute PSOs corrupted DoF/foliage; ASYNC_RESIDENCY caused title exits. Lesson: Always wait on compute PSOs (MACBOX_COMPUTE_BUDGET_MS=3000) & manage residency synchronously. See: pat-evict-offlock-reaper, pat-residency-cliff
- dead-linear-rt-aliasing **Replacing tiled Metal render targets w/ linear pool views (BAREMETAL_TARGETS_IN_TITLE=1)** (BareMetalVI #993 (240s A/B)): Median FPS collapsed 4.0->1.5 (world entry 109->149 s) for only ~300 MiB saved. Lesson: Keep native tiled RTs for TBDR compression; use tiled MTLHeapTypePlacement aliasing. See: pat-minimal-tex-usage, hyp-tiled-poolheap-alias
- dead-cb-oversplit-4gb-cap **Over-splitting command buffers (PASSES_PER_BUFFER=8) & tight 4 GB texture cap on 24 GB** (BareMetalVI #1000 (M1 Max 32 GB) & #993 (M5 Pro 24 GB)): 57->92 CBs clocked M1 Max GPU down 1,050->780 MHz (4.35->2.83 FPS) Lesson: Feed GPU w/ fewer, larger CBs & log GPU MHz alongside FPS. See: bn-shared-metal4-cbs-indirect, bn-ft-metalvi-cbs
- dead-dense-icb-4gb-arena **>4 GiB zero-copy arena views, blind external GC & dense ICBs (>25-42% active)** (Bloodborne 0.5.5, shadPS4 #4877, MoltenVK #2898 / mach9 #61): >4 GiB zero-copy views froze macOS; shadPS4 GC scanned ineligible assets freeing 0 B Lesson: Use bounded copies >4 GiB, skip ineligible GC entries, gate ICB to sparse batches. See: pat-icb-indirect, hyp-root-indexed-residency
- dead-heldwork-texback-pair **Combining aggressive held-work polling/trap rewrites (#40) w/ MACBOX_TEXTURE_BACK=1 blindly** (MacBox GDK #40 (M5 Max 48 GB, Dec 4)): Each works alone (13-16 FPS), but combined halved FPS (9-14->5-8) or hit 0.2-0.4 FPS (3-6 s GPU gaps). Lesson: Regression-test fence/readback & early-wake/trap-rewrite pairs together. See: pat-depth-blit-readback
- dead-pc-vram-scaffolding **Copying discrete-PC VRAM/PCIe scaffolding (shadow.rs, 80% spillover, 256 MiB sparse, 256 GB caches, dynamic stream shrink, LARP_COPY_SCATTER, SPARES_ROOM=64)** (larpcity/larp UMA architecture audit): Shadowing/staging/80% spillover/LARP_COPY_SCATTER (host/scatter.rs) dup DRAM into ~13.7 GiB cliff Lesson: MTLStorageModeShared <4 GiB, tiled MTLHeaps (1-2 spares) + band step, <=8 GiB F_NOCACHE caches. See: pat-residency-cliff, hyp-band-step
- dead-8-rec-threads-madvise **Scaling recording threads 5 -> 8 on 4-6 P-core Macs or porting DiscardVirtualMemory to madvise(MADV_FREE)** (ForjaVI & nxnative Darwin tests vs larp subrender.rs/streamed.rs): 8 threads oversubscribe 4-6 P-core Macs; mprotect(PROT_NONE)+madvise(MADV_FREE) frees 0 B on Darwin. Lesson: Cap recording <= P-cores; reclaim CPU pages via 16 KiB mmap(PROT_NONE, MAP_FIXED). See: pat-pe-core-qos-affinity, trap-madvise-darwin
- dead-unthrottled-span-prune **Unthrottled per-refresh span pruning (SPAN_PRUNE=1)** (BareMetalVI #1005): Adds ~137 ms CPU/frame once tracked spans exceed IDLE_SPANS by rescanning every refresh. Lesson: Rate-limit or bucket-index span pruning incrementally. See: hyp-destinations-bitmask, pat-watch-compaction
- dead-blind-eviction-quotas **Blind eviction quotas counting non-evictable or subsumed live entries** (BareMetalVI #8 & MacBox #84): COLD_HEAP_EVICT killed live bindless textures; budget.live counted RTs/depth Lesson: Gate eviction on read marks; exclude RTs/depth & subsumed spans. See: pat-evict-offlock-reaper, hyp-root-indexed-residency
- dead-legacy-finite **Unchecked LEGACY_FINITE / forcing finite-only FP math globally** (larpcity/larp (levers.rs audit)): Global finite-only math breaks shaders relying on NaN/Inf propagation in lighting/tonemapping. Lesson: Use guarded LEGACY_NEUTRAL / MINMAX_NONZERO or per-MRT colour-guard clamping. See: pat-cfg-uav-bvhbox-zero-loss, hyp-fnconst-colour-guard
- dead-tile-balance-cap **Arbitrary tile/work-balance cap on compute & render scheduling** (larpcity/larp scheduling audit): Artificial tile/work-balance caps starve active passes & add jitter w/o lowering peak GPU ms. Lesson: Use P/E-core QoS budgeting & frame-leased allocators instead. See: pat-pe-core-qos-affinity, hyp-mtl4-allocator-fillclose
- dead-dstorage-same-hash **Skipping DirectStorage / BCPack requests solely on matching source hash** (larpcity/larp (dstorage/store.rs audit)): Skipping uploads on matching source hash alone leaves stale/mismatched destination mips/views. Lesson: Key caches on decoder version + full destination descriptor/mip identity. See: pat-bcpack-bc7-shift, hyp-destinations-bitmask
- dead-clamp-mesh-65535 **Blindly clamping indirect mesh dispatches to 65,535 or dropping (n,0,0) records** (MacBox #66 & Apple Feature Tables): Dropping (n,0,0) creates black sand; 65,535 exceeds M1/M2 1,024-group mesh cap Lesson: Use indirect.rs::guard() (min(g.x,65535u),1,1), split >1,024 M1/M2 grids, See: pat-indirect-pass-split-1dmesh, hyp-indirect-watchdog-clamp
- dead-quad-targetset-prewarm **Exhaustive Cartesian quad / render-target-set prewarming (6,924 redundant PSOs)** (larpcity/larp (pipeline/make.rs)): Cartesian quad/target-set prewarm bloats to 6,924 PSOs, wasting GBs RAM & startup minutes. Lesson: Deduplicate exact quad keys (~451) + prewarm-drop/skip-on-disk. See: hyp-pso-warm-cullfirst
- dead-watchdog-kill **Disabling or killing the title/GPU hang watchdog vs fixing blocking locks** (BetterXen #879 & BareMetalVI lock audits): Disabling hang watchdogs turns lock stalls into silent unkillable ?E kernel freezes. Lesson: Fix lock ordering (drop remap_lock before D3D12) & clamp corrupt indirect counts. See: bn-ft-prep-mullion-deadlock, bn-native-title-lock
- dead-console-bvh-rehydrate **Rehydrating/caching raw console-layout BVH blobs on frames w/o invalidation** (larpcity/larp (rt.rs) & MacBox #71): Reusing raw console BVH blobs breaks AS pointers -> night RT green tint or faults. Lesson: Decode Format 16/53, batched Metal AS compaction + xmem #429 invalidation, missed_va. See: pat-hwrt-tlas-fast-intersect, guest-bvh-formats
- dead-lazy-physical-sections **Lazy physical-section residency & 64 MiB chunk splitting** (MacBox #58/#94 (filiph07, M4 Pro 24 GB)): Lazy physical sections & 64 MiB chunking failed: 63/63 chunks of 3,977 MiB mapped a page in 60 s. Lesson: Do not split physical sections lazily; cut 5.6 GB live textures/RTs or step bands. See: hyp-band-step, hyp-tiled-poolheap-alias
- dead-float-emu-plain-m1 **Blanket FLOAT_EMU=plain stripping denormals, signed-zero & sin/cos on M1** (ForjaVI #13 (Animacustoms, M1 Max 32 GB)): VICTORY_FLOAT_EMU=plain (denormal, signed-zero, sin/cos) gave 0% gain (13.17 vs 13.20 FPS) as Metal Lesson: Target v_mul_legacy_f32 specifically rather than blanket-stripping float ops. See: pat-cfg-uav-bvhbox-zero-loss
- dead-present-thread-memwalk **Synchronous working-set/memory-footprint walk on present thread (250 ms)** (larp #1000 (overlay/perf.rs) + Apple task_info docs): Querying PrivateWorkingSetSize (Wine HUDs) or task_info(TASK_VM_INFO)/mach_vm_region on present every Lesson: Sample memory on 1 Hz QOS_CLASS_UTILITY background thread; read relaxed AtomicU64 on present. See: pat-pe-core-qos-affinity
- dead-dedicated-tex-vs-heap **Dedicated allocation per streamed texture vs 32 MiB heaps (+ staging/wrap-churn tuning)** (MacBox #58 (filiph07, M4 Pro 24 GB)): Saved 0.4 GiB but caused ~2,400 residency adds/5 s, GPU idle 35->129 ms/f. Lesson: Keep 32 MiB heaps for read-only textures. See: pat-residency-cliff, hyp-band-step
- dead-display-sync-off **CAMetalLayer.displaySyncEnabled = NO (VICTORY_METAL_DISPLAY_SYNC=0)** (ForjaVI (M5 Pro 24 GB, 165 Hz)): Crashed median FPS 25.1 -> 14.8 and caused title crashes. Lesson: Keep displaySyncEnabled = YES and use a 120 Hz ProMotion presentation link. See: pat-retina-metalfx, pat-hdr-edr-compose
- dead-global-fragment-fence **Global waitForFence:beforeStages:MTLRenderStageFragment, barrier-state wait & pointer-eq pass merge** (ForjaVI #13 (Animacustoms, M1 Max 32 GB)): Global fragment fence triggers OutOfMemory->PageFault->black screen in ~1m Lesson: Require per-resource dependency tracking (or parentTexture+mip+slice attachment matching). See: pat-serial-compute-direct, bn-shared-wave64-hwrt-ir
- dead-eyeball-timestep-rcpps **Eyeballing FPS w/ VICTORY_TIME_STEP_MAX=0.25 & NEON LUT rcpps/rsqrtps** (ForjaVI #12 & BareMetalVI #894): Comparing ports by eye w/ VICTORY_TIME_STEP_MAX=0.25 is invalid (real-time ground speed masks ~9 FPS) Lesson: Always report warm A/B/B/A native frame times (idle-cinematic loop ±1% variance) and keep See: pat-pe-core-qos-affinity
- dead-auto-taa-bypass-upscaler **Auto-forcing title taa=0 when an external upscaler (MetalFX/DLSS/FSR/DittoSR) is active** (larpcity/larp #1691 (e6f4f6c47)): Automatically forcing taa=0 when an external upscaler (DLSS/FSR/DittoSR/MetalFX) is active was reverted: Lesson: Leave title taa at default when routing through FidelityFX mode 7 / MetalFX See: pat-retina-metalfx
- dead-pause-wfe-aio-amx **PAUSE->WFE, POSIX aio/kqueue, cold mmap & AMX for bandwidth GEMV** (playport 0162/0163 & deltafin appleHw.md): PAUSE->WFE quintupled >150 ms hitches (3-4->18-26, p99 108->175 ms); cold mmap ran 0.66 GB/s, Lesson: Lower PAUSE->YIELD, stream via 4-8 thread F_NOCACHE pread into [MTLBuffer contents], See: pat-shared-tdp-passive-sync, pat-directstorage-pread
- dead-tso-arm-dualview-macos **Porting tso-arm dual-view page protocol to macOS** (DustinHab/tso-arm & oryon-tso): Requires 4 KB pages (Darwin 16 KiB -> 4x false sharing), caps at 11-15 threads before falling back, Lesson: Use stock macOS 26.5+ thread_set_x86_64_compat() on entitled builds, See: hyp-post-rosetta-hwtso-twotrack, hyp-arm64-fpcr-ah-aot
- dead-spirv2air-frontend-gen9 **Using spirv2air's SPIR-V translator frontend as-is for Xbox Series / PS5** (xenios-jp/spirv2air op-coverage audit): Rejects 8/16/64-bit types, matrices, RWTexture, OpMemoryBarrier, 64b/float atomics, Lesson: Extract ONLY its 141.2 KiB airbc+airkit+metallib writer under your own IR, See: pat-cold-msl40-builtins, hyp-direct-air-and-nax-frontier
- dead-ane-skinning-bc7-iokit-m1 **Offloading dynamic skinning/cloth or BC7 to ANE, direct IOKit ANE & M1 HWX** (maderix/ANE, tmc/apple v0.6.21 & Basalt): ANE bakes weights immutably; BC7 is fixed-function GPU HW; W8A16 0x gain; direct IOKit AMFI-kills Lesson: Use public MTLFXTemporalDenoisedScaler / GPU NAX on M5/M6 and standard Metal compute/samplers. See: hyp-rrdecode-metalfx-denoised, hyp-direct-air-and-nax-frontier
- dead-bolt-macho-ghccc-spill **LLVM BOLT on Mach-O, ghccc AArch64 TCO & BareMetalVI ABI/write-set spill** (LLVM #72205 & BareMetalVI #912 (4cf1caee)): Upstream llvm-bolt is Linux ELF-only; AArch64 canGuaranteeTCO rejects ghccc Lesson: Use Clang PGO + Apple ld -Wl,-order_file for 192 KiB L1i layout, See: hyp-post-rosetta-hwtso-twotrack, pat-arm64-neon-helpers
- dead-pc-micro-passes-d3dmetal **M4 Max negative-result blacklist: SM 6.2 f16, Wave32 barrier strip, wide-load fold, 256-commit merge & 1:1 DXIL->HLSL** (larp-macos 5e39f95 (M4 Max 128 GB, Wine 26.3 + D3DMetal 4.0b3)): Lowering SM 6.2 f16 (14.5->13.4 FPS), Wave32 barrier strip (0%), wide-load fold (0%), Lesson: Target tiled shadow programs, ray-resolve compute, and barrier scope vs DXIL See: pat-cfg-uav-bvhbox-zero-loss, pat-apple-gpu-codegen-hygiene
- dead-inline-ntc-uma-scatter **Per-pixel inline NTC decode in translated shaders & GPU compute scatter for CPU-produced UMA writes** (Apple Silicon UMA & M5/M6 NAX TensorOps architecture audit): Inline NTC fails even on M5/M6 NAX (uncorrelated BCn breaks 32x32 matmul2d tiles) Lesson: Use native TMU BC1-7/ASTC + Placement Sparse; zero-copy MTLStorageModeShared rings for See: pat-bcpack-tables, trap-mpp-tensorops-ane-gates
- dead-silent-force-opaque-cuts **Global FORCE_OPAQUE on alpha-test foliage/hair or silent TMax/volumetric cuts sold as zero-loss** (RT Tier A/B/C integrity audit (macOS Metal RT)): Global RAY_FLAG_FORCE_OPAQUE turns foliage/hair solid (-33% pass time) Lesson: Use assume_geometry_type(triangle) ONLY in Tier A when procedural AABBs==0 & certified opaque. See: pat-bvh-lanes, pat-hwrt-tlas-fast-intersect
- dead-dxc-o0-and-f16-overlap **DXC -O0 large compute compile & ARM64 FG_OVERLAP / MERGE_TARGETS / NATIVE_F16** (BetterXen #901/#904 (Mullion v0.5) & rustory-vi 6dc5e48 (Pure ARM64)): DXC -O0 bloats DXIL 3x (~1.5 MB), exploding Metal PSO compile 1.6->13.1 s Lesson: Use background -O3 prewarming 45-163 s ahead (#904); keep FG overlap/merge/f16 opt-in. See: pat-mullion-spec-bg, pat-native-f16-mvk
- dead-skip-pso-draws-and-heap-unwatch **Skipping async-PSO draws, NMT_PAGES=heaps, per-index descriptor skip & FORCE_NON_OPAQUE callbacks** (mullion #541/#543, srt54558 #158/#153, BareMetalVI #1023): Skipping async-PSO draws corrupts frames/queries (#541/#543 rejected) Lesson: Use CreateComputeShader prewarm + cores-1 pool (#540/#542), split locks (#109), See: pat-cpu-offlock-pace-remirror, pat-hwrt-tlas-fast-intersect
- dead-heap-defer-licm-conserv-keeppso **v3.6 negative results: HEAP_DEFER_GUARD=1, per-loop LICM cap, default conservative raster, KEEP_GRAPHICS_PIPELINES=1 & locked cache** (srt54558 #223/#250/e00a399, BareMetalVI #1085, larp-macos c97f36c, WinMac #15): HEAP_DEFER_GUARD=1 exploded dirty scan 0.62M->4.68M (p95 73->113 ms, >100 ms hitches 0-2->22-25); LICM +3 ms. Lesson: Verify GPU counters before toggling denoisers; keep conserv raster opt-in; drop heap-defer guard & locked shared view caches. See: pat-perthread-mirror-xma-lut, pat-agx-neutral-passes-wave-atomics
- dead-agx-fast-valu-and-cleanup-caps **Ungated agx_fast_valu=1 (#256 +22.63 ms compute) & count-only cleanup caps (4b9b494)** (srt54558 #256 (90f1e69 / 834036e) & Stefan2142 4b9b494 (94-min run)): agx_fast_valu=1 omitted <Apple11 denormal gating and regressed M4 Pro compute +22.63 ms (28.63->51.26 ms, 21.2->14.0 FPS); 4b9b494 REAP_MAX/EVICT_MAX capped count not time (55/366 >10.5 ms, up to 48.1 ms; 2,000 releases = 30-36 ms). Lesson: Isolate paired MemCache vs fast_fp early-out flags and gate HW DAZ/FTZ <Apple11; bound cleanup work by wall-clock time budget, not object count. See: pat-agx-neutral-passes-wave-atomics, pat-evict-offlock-reaper
- dead-wave4-lds-elision-and-sparse-rt-alias **VODKA Wave 4 reverts: blind LDS-elision, accept_any_intersection, execute_own & size64 sparse RTs** (vodka d29b40a & a446760): Blindly eliding Wave64 cross-half LDS barriers or blanket accept_any_intersection(true) breaks shadows consuming hitT/alpha (d29b40a); out-of-band execute_own / unbounded pending closes break SharedEvent epochs (a446760); SparseSize64 transient RTs disable TBDR compression. Lesson: Keep cross-half barriers unless prover-verified, guard accept_any_intersection on non-hitT/alpha shadows, preserve behind_copies + MOST_PENDING_CLOSES=64, and never back transient RTs w/ size64 sparse. See: pat-cfg-uav-bvhbox-zero-loss, pat-minimal-tex-usage

## 6. Quarantined PC->Mac Hypotheses & Moonshots (20 — A/B Required)

### Tier 2 — PC->Mac Hypotheses `[PC-Proven / Mac-Untested]`

#### hyp-readers-opt-ir — O(N) Readers::of + 6-pass IR cleanup (opt.rs; see shaders-air-agx) [Medium|M1-M6]
- Anchor: larpcity #2233/#1769: -39% Wave32 xlat (201.8->122.9 s, 8-job -46% on 19,077 shaders). | Exp: -30-55% cold xlat CPU ms & leaner MSL/AIR (details in shaders-air-agx).
- Mech: O(N) Readers::of + DEAD/FOLD/REUSE/FACTS/LOADS/FIXED, zero-alloc InstSet GVN, flat post-doms, | Caveats: Never promote title SRVs to FIXED in buffer-writing shaders. | Guide: /playbook/guides/shaders-air-agx.md
- Test1h: ~26k shader xlat+compile A/B M4/M5 + 1h parity.
#### hyp-wave64-simd32-stack — wave_local SIMD32 prover + symbolic whole-wave wave.rs + loop-aware made.rs/alike.rs [Medium-High|M1-M6]
- Anchor: Collapses Wave64 LDS emu -> Wave32 on larp. | Exp: Lower compute/RT GPU ms via native simd_* ops.
- Mech: wave_local (scalar_made/lds_left_out/half_atoms) + loop-aware made.rs/alike.rs + wave.rs -> simd_* + Rule::LanePairs. | Caveats: Keep pat-wave64-halves if incomplete; guard ballots (err-kk-wa3-ballot).
- Test1h: 371+ shaders + 1h M4 Max/M5 Pro world+RT A/B: GPU ms & popping.
#### hyp-unspill-deadwave — SGPR-spill web virtualization (ir.rs::unspill) & dead-wave-safe s_cbranch_execz stripping [Medium|M1-M6]
- Anchor: SGPR-spill virtualization & proven-safe s_cbranch_execz stripping in larp. | Exp: Prevents EXEC==0 2.0 s GPU watchdog hangs & cuts register pressure.
- Mech: ir.rs::unspill + site_pairs; strip s_cbranch_execz only when stalls/ways/unfit rule out EXEC==0 loops. | Caveats: Unsafe stripping trips 2.0 s GPU watchdog; verify M1/M2 spills (err-kk-wa19-spill).
- Test1h: 1h heavy compute/RT stress on M1/M2 & M4/M5 confirming 0 watchdog resets.
#### hyp-pso-warm-cullfirst — Prewarm-drop graphics PSOs + LARP_WARM=used + compute-first + quad dedup + cullfirst.rs [Low-Med|M1-M6]
- Anchor: -11.7 GB RAM (~95k idle PSOs), -43-47 s boot, quad dedup 6,924->451 on PC. | Exp: -3 to -11 GB PSO RAM on 16-24 GB & faster warm boot.
- Mech: Cull-first + deferred compile, 1-by-1 catalog (#1240), per-key Flight mutex (#687), skip blocking quad variants (#1640). | Caveats: Filter vertex-only PSOs; NEVER use os_proc_available_memory on macOS.
- Test1h: 1h cold/warm boot 16 GB M4/M5: resident RAM, boot s, 0 DoF/foliage loss.
#### hyp-descriptor-lock-shatter — 128 B published-span cache, versioned heap_buffers & root-view dirty bitmask [Medium-High|M1-M6]
- Anchor: Shatters descriptor lock & 12.5k-draw CPU wall in larp host.rs & stage.rs. | Exp: Cuts 32+ ms/f descriptor & CPU draw-wall cost.
- Mech: Published-span cache (versioned heap_buffers), root-view dirty bitmask, VB/IB dedup, align(128) seqlocks. | Caveats: 16k x 128 B = 2 MiB locks can hurt low-contention cache. | Guide: /playbook/guides/cpu-wall-hle-offloads.md
- Test1h: 1h A/B BareMetalVI/VIne: descriptor ms, 0 GPU faults, clean epoch reclaim.
#### hyp-mtl4-allocator-fillclose — Per-thread frame-leased MTL4Alloc Taken/Lease pooling + close-time transient fills [Medium|M1-M6]
- Anchor: allocators.rs Taken/Lease + fillclose.rs close-time fills. | Exp: -20+ GB Metal 4 allocator bloat & -50..85 ms submit CPU.
- Mech: Frame-lease MTL4Alloc/thread (drop empty CBs, reset post-GPU) + close-time fills. | Caveats: Avoid CB over-splitting (57->92 CBs clocked M1 Max down, #1000); MTL4CB does not retain.
- Test1h: 1h A/B BareMetalVI/Mullion: allocator MB, CBs/f, GPU MHz & submit ms.
#### hyp-tiled-poolheap-alias — Physical-page-overlap tiled heap aliasing + wcslots 768 B sub-alloc & CardTilesFixed [Medium|M1-M6]
- Anchor: larp poolheap.rs (-63.9% alias RAM, 1,072->387 MiB); larp #4495 wcslots (768 B in 4 MiB shared buffers) + CardTilesFixed immovable RT heaps + 256x4KiB stripe locks. | Exp: -0.5 to -1.2 GiB transient RAM on 16-24 GB keeping TBDR; safe UMA alternative to hazardous 32 MiB physical-heap chunking (4c0c59c).
- Mech: 4 MiB/2 MiB heaps + makeAliasable + 64 KiB Rosetta align; wcslots 768 B in contiguous 4 MiB shared buffers; vodka-macos 11ad162 shared upload buffers (-0.82 ms submit prep, 40.9 MB/f). | Caveats: Exclude persistent Depth/Stencil; NEVER use size64 sparse RTs (LARP_ALIAS_TILED=0); 11ad162 FPS moved 26.72->26.02 in uncontrolled draw-count run (needs controlled A/B).
- Test1h: 1h 16-24 GB driving A/B: pool wired MB, submit prep ms, draw-matched FPS & 0 alias glitches.
#### hyp-band-step — Startup engine streaming band step -1/-2 (cardmem.rs) vs backend mip-drop [Low-Med|M1-M6]
- Anchor: ~75% less nearby streamed-texture RAM per band step in cardmem.rs (0 mip corruption). | Exp: 2-4 GB texture relief on 16-24 GB below ~13.7 GiB cliff.
- Mech: Step title texture streaming band down 1-2 levels at startup so engine manages views coherently. | Caveats: NEVER shrink stream budget dynamically at runtime (10k+ retries/frame)
- Test1h: 1h 16 GB M4/M5 driving A/B tracking wired peak, retries/frame & 0 corrupt mips.
#### hyp-movrel-waterfall — Single-block M0 VGPR waterfall collapse (see shaders-air-agx) [Medium|M1-M6]
- Anchor: Collapses M0-relative VGPR waterfalls pre-MSL. | Exp: Drops per-lane serialization in dynamic-indexed shaders (details in shaders-air-agx).
- Mech: Convert M0-relative VGPR indexing to log2(N) binary select trees. | Caveats: Audit loop side effects; watch M1/M2 spills (err-kk-wa19-spill). | Guide: /playbook/guides/shaders-air-agx.md
- Test1h: 1h foliage/compute A/B M1/M2 & M4/M5: GPU ms & 0 spills.
#### hyp-indirect-watchdog-clamp — Reactive compute clamp (indirect.rs::guard()) + barrier widening [Low-Med|M1-M6]
- Anchor: Zeroes draws >=1<<23 & mesh >65535 on PC. | Exp: Stops corrupt indirect counts tripping 2s GPU watchdog w/o black sand.
- Mech: Compute pass pre-clamping indirect counts <=MAX_PER_CMD / <=65535; split oversized multi-draw ICBs. | Caveats: Keep valid (n,0,0) mesh (err-indirect-mesh-clamp); M1/M2 max 1,024 groups.
- Test1h: 1h near-camera sand + world A/B M4 Max/M5 Pro: 0 watchdog kills.
#### hyp-destinations-bitmask — 32-bucket bitmask index + mutex-free heaps + 8 GiB F_NOCACHE ring (see darwin-io-tdp-runtime) [Low-Med|M1-M6]
- Anchor: 32-bucket bitmask + mutex-free CreateHeap + F_NOCACHE ring cache. | Exp: Cuts watch/prune ms & repeat BCPack decodes (details in darwin-io-tdp-runtime).
- Mech: 32-bucket interval bitmask + mutex-free heaps in @autoreleasepool + <=8 GiB F_NOCACHE ring. | Caveats: Cap <=8 GiB F_NOCACHE; avoid dead-dstorage-same-hash.
- Test1h: 1h driving A/B 16-24 GB M4/M5: watch/prune ms, heap stalls, SSD writes & p99.
#### hyp-gpu-guest-descriptors — GPU-side guest descriptor heap + MTL4ArgTable bindless [High|M1-M6]
- Anchor: Moves guest descriptor walks off CPU onto GPU compute. | Exp: Eliminates CPU descriptor-table lock contention on 12k+ draw frames.
- Mech: Map guest descriptor tables into GPU-visible buffers + MTL4ArgTable snapshots. | Caveats: Requires strict GPU/CPU write-epoch sync; test on Metal 3 vs Metal 4.
- Test1h: 1h A/B descriptor CPU ms & 0 GPU page faults.
#### hyp-callsite-rayquery-and-32x1-coalesce — Call-site RayQuery lowering, 32x1x1 coalescing (WinMac #20) & sync_named Arc<[BindingSpan]> (BareMetalVI #1023) [High|M1-M6]
- Anchor: WinMac list/metal.rs:2233 batches only clamp while emitting 37k-43k/5s 32x1x1 dispatches individually (~11-14.6 us each); BareMetalVI 8e1e47f sync_named = 11.20/12.93 ms (86.6%) of hold_sync; larp #5227 folds 172 LDS barriers (-0.37 ms). | Exp: Coalesce compatible 32x1x1 dispatches + capture immutable Arc<[BindingSpan]> in sync_named (pin_names/refresh_pool_aliases already hashed/bucketed) to cut M3 Pro 438-564 ms & M4 Max hold_sync.
- Mech: Batch consecutive compatible PSOs w/ disjoint outputs & zero hazards; capture closed-list Arc<[BindingSpan]> outside TITLE, revalidate map/heap/write epochs on publish (keep dmb ishst); test BareMetalVI wide_loops.rs SHADER_WIDE_LOOP_EXITS. | Caveats: larp #5227 local-wave 0.53 ms changes semantics (pending parity); call-site RayQuery requires Apple9+ fallback. | Guide: /playbook/guides/rt-bvh-metalfx-denoised.md
- Test1h: 1h M3 Pro 18 GB (WinMac #20) + M4 Max (BareMetalVI #1023): dispatch count, sync_named ms, 0 image drift.

### Tier 3 — Apple Silicon Moonshots `[Moonshot Hypothesis]`

#### hyp-root-indexed-residency — Draw-time CPU bindless resolution (RootIndexedView) feeding exact LRU marks [High|M1-M6]
- Anchor: Fixes BareMetalVI #8 (live bindless eviction) & residency cliff. | Exp: Safe 16-24 GB eviction w/ 0 killed bindless textures & tighter per-CB residency.
- Mech: Resolve bindless indices CPU-side at draw/dispatch for Store::trim marks & <=32/CB useResidencySet. | Caveats: Retain indirect descriptor tables conservatively; hard cap <=32 sets/CB.
- Test1h: 1h driving 16 GB M4/M5: 0 evicted live bindless textures.
#### hyp-fnconst-colour-guard — Per-MRT MTLFunctionConstantValues Colour Guard saturating HDR +/-Inf & NaN [Low-Med|M1,M2,M3,M4,M5]
- Anchor: Stops M1-M5 HDR +/-Inf & NaN exports from poisoning MetalFX Temporal history. | Exp: Eliminates MetalFX temporal black-box / NaN blooms.
- Mech: Bind specialization constant per MRT to clamp RG11B10Float/RGBA16Float finite bounds. | Caveats: Zero-overhead when disabled via function constants.
- Test1h: 1h HDR + MetalFX Temporal run: 0 NaN blooms, neutral FPS.
#### hyp-rrdecode-metalfx-denoised — G-buffer decode compute pass (rrdecode.rs) -> Apple MTLFXTemporalDenoisedScaler [High|M3,M4,M5,M6]
- Anchor: Offline G-buffer decode -> denoiser on PC. | Exp: Offloads SW RT denoising to MetalFX / M5 Neural Accelerators.
- Mech: Decode normal/roughness/albedo (rrdecode.rs), wire camera/jitter/MV to MTLFXTemporalDenoisedScaler / MTL4FXTemporalDenoisedScaler. | Caveats: Measure public MetalFX/MTL4 ML FIRST before private ANE (5.271 ms p99,
- Test1h: 1h RT camera-pan A/B M4 Max/M5 Pro: GPU ms & ghosting.
#### hyp-posfetch-a10-vertexpull — Apple10+ position-fetch / vertex-pulling vs attribute-stage bandwidth [Medium|M3,M4,M5,M6]
- Anchor: Reduces vertex attribute traffic on TBDR. | Exp: Lower vertex-fetch bandwidth on Apple9/10.
- Mech: Gate vertex-pulling or Metal 3.1+ position fetch on Apple9/10+. | Caveats: Check err-selective-bounds-attrvertex on Apple7-9. | Guide: /playbook/guides/rt-bvh-metalfx-denoised.md
- Test1h: 1h A/B vertex-bound scene on M4/M5: GPU ms & geometry parity.
#### hyp-arm64-fpcr-ah-aot — ARM64 AOT FEAT_AFP (FPCR.AH) hardware NaN parity, LRCPC2 (-mcpu) & second compute queue (BAREMETAL_SIDE_QUEUE) [Medium-High|M2,M3,M4,M5,M6]
- Anchor: Diff-tested vs Rosetta 2 in BareMetalVI (#904/#906); live-world A/B pending. | Exp: Cuts nanfix_* overhead on M2+, LRCPC2 insns, & compute overlap on
- Mech: Set FPCR.AH (bit 1) on M2+ guest entry; -mcpu=apple-m4 for ldapur/stlur; optional side MTLCommandQueue via SharedEvents. | Caveats: M1 lacks FEAT_AFP (sysctl gate); #912 TSO=relaxed gave +0.2 FPS vs NEON +18%. | Guide: /playbook/guides/aot-hw-tso-post-rosetta.md
- Test1h: BAREMETAL_LIFT_FPCR_AH=check (0 mismatches) + 1h M2/M5 A/B.
#### hyp-post-rosetta-hwtso-twotrack — Post-Rosetta Two-Track: Native ARM64 Wine 12 + FEX-Emu (Apple9+) & CrossArchitecture ARM64EC [High|M1-M6]
- Anchor: athei/mach9 + FEX HW TSO (1.79x vs SW TSO); Wine 12 ARM64EC CrossArchitecture. | Exp: Eliminates Rosetta ~15.25 ms CPU/copy wall.
- Mech: Track 1: Wine 12 + FEX on Apple9+ (no AFP). | Caveats: Requires <Apple9 SW TSO fallback; verify barrier parity vs Rosetta (srt54558 #280). | Guide: /playbook/guides/aot-hw-tso-post-rosetta.md
- Test1h: 1h native ARM64 vs Rosetta 2 A/B on M4/M5: submit CPU ms, barrier parity & native FPS.
#### hyp-direct-air-and-nax-frontier — Direct DXIL->AIR Bitcode (Bypassing MSC) & M5/M6 Apple10/11 NAX Matrix-Tile Probe [High|M1-M6]
- Anchor: dxmt Direct AIR + Apple10/11 NAX matrix tiles (2x-4x throughput vs Metal 3). | Exp: Cuts MSC compile stalls & unlocks M5/M6 NAX tile ops; ANE stays off critical path.
- Mech: Emit versioned LLVM AIR bitcode directly or via Metal 4 MTL4Compiler; probe NAX matmul/denoiser tiles on Apple10/11. | Caveats: Private ANE limited to static audio/M2-M4 R&D; Direct AIR risks undocumented Apple bitcode drift. | Guide: /playbook/guides/shaders-air-agx.md
- Test1h: 1h M5 Pro/M6 compile-time & NAX microbenchmark vs MSC 4.0.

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
