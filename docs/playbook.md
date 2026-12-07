# MetalWatch-VI — Apple Silicon Porting Playbook & Bottlenecks

> Cross-project Metal 3 / Metal 4, Apple7-Apple11 (M1-M6), Darwin Mach VM & UMA engineering dossier for Xbox Series X|S (1.0.2.1) and PS5 (PPSA38500) compatibility runtimes on macOS.

- **HTML:** https://metalwatch-vi.github.io/playbook/ | **Raw .md:** https://metalwatch-vi.github.io/playbook.md | **JSON:** https://metalwatch-vi.github.io/playbook.json
- **Updated:** `2026-12-07T13:00:00Z` (v2.3) | **Submit Trick:** https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/new?template=playbook_tip.yml
- **Policy:** Clean-room metadata, public benchmarks & hardware specs only. Zero game files, binaries, keys, or RVAs.

## Symptom -> ID Routing Table

| Symptom | IDs |
| :--- | :--- |
| 16-24 GB OOM, ~13.7 GiB kernel Wire/Unwire cliff, or 2-4x GPU slow mode | `pat-residency-cliff`, `pat-retina-metalfx`, `pat-evict-offlock-reaper`, `bn-shared-residency-cliff`, `bn-native-start-slow`, `trap-residency-queue`, `trap-hold-release-heap-blowup`, `dead-lazy-physical-sections`, `dead-dedicated-tex-vs-heap`, `dead-auto-taa-bypass-upscaler`, `diag-physical-wrap-stats`, `diag-ioreg-ioaccelerator` |
| 1-3 FPS driving freezes, watch.rs lock growth (5 -> 309 ms), or 96% false-dirty scans | `pat-watch-compaction`, `pat-wine-sysmmap-inline`, `bn-ft-watch-bcpack`, `bn-shared-aliased-uma`, `trap-madvise-darwin`, `trap-ro-wrap-silent-drop` |
| Slow inline/software BVH RT, night RT green tint, or black near-camera sand | `pat-bvh-lanes`, `pat-rt-descriptor-remirror`, `bn-shared-wave64-hwrt-ir`, `err-indirect-mesh-clamp` |
| Single ~110-156 ms TITLE lock, >1,000 tiny CBs, or 1.7M/s DirectStorage spin-poll | `pat-pe-core-qos-affinity`, `pat-evict-offlock-reaper`, `pat-wine-sysmmap-inline`, `pat-mullion-spec-bg`, `pat-arm64-neon-helpers`, `hyp-gpu-guest-descriptors`, `hyp-arm64-fpcr-ah-aot`, `bn-native-title-lock`, `bn-native-dstorage-spin`, `bn-ft-metalvi-cbs`, `bn-shared-metal4-cbs-indirect`, `trap-libcpp-atomic-wait`, `trap-wine-qos-eperm-spin`, `dead-present-thread-memwalk`, `dead-eyeball-timestep-rcpps`, `guest-heapl-page-churn` |
| High GPU ms from uncompressed RTs, global compute drains, or sparse ExecuteIndirect | `pat-minimal-tex-usage`, `pat-mullion-tbdr-passes`, `pat-icb-indirect`, `pat-serial-compute-direct`, `bn-shared-tbdr-hdr-retina`, `dead-serial-compute-blanket`, `dead-linear-rt-aliasing`, `dead-global-fragment-fence` |
| Emulated f16 compute bottleneck, scalar bounds-check MSL bloat, or >16 sampler shader refusals | `pat-native-f16-mvk`, `bn-shared-samplers-mesh`, `bn-ft-ps5-mvk-kk`, `err-scalar-robust-buffer`, `err-split-join-descriptor`, `err-typed-uint-null-views`, `dead-float-emu-plain-m1` |
| M4 Pro/Max mesh XPC crashes, M1/M2 1,024-group mesh cap, or high-register compute zeros | `pat-mesh-link-32k`, `pat-merge-indirect-mesh`, `bn-shared-samplers-mesh`, `err-kk-wa19-spill` |
| 1-px shifted/corrupt BC7 textures, slow BCPack decode, or 25k-28k/s clzero/monitorx traps | `pat-bcpack-bc7-shift`, `pat-bcpack-tables`, `pat-console-insn-prepatch`, `bn-ft-watch-bcpack` |
| HDR10 PQ 22 ms compositor lag, DRS MetalFX stalls, black/flat 3D worlds, or dropped depth/DoF | `pat-hdr-edr-compose`, `pat-mullion-tbdr-passes`, `pat-depth-blit-readback`, `pat-chip-msc-flags`, `pat-wave64-halves`, `bn-shared-tbdr-hdr-retina`, `trap-metalfx-first-frame`, `dead-heldwork-texback-pair`, `dead-display-sync-off` |
| >40 GB session leaks, 10.6 s hold_list stalls, or poisoned/colliding MTLBinaryArchive shards | `pat-evict-offlock-reaper`, `pat-mullion-spec-bg`, `bn-native-leaks-cold-pso`, `trap-autoreleasepool`, `trap-hold-release-heap-blowup`, `trap-vertex-archive`, `trap-usb-archive`, `trap-archive-key-collision`, `trap-archive-usage-lmdb`, `trap-metal-profiling-distortion`, `guest-placed-view-padding`, `guest-recset-16bit-overflow` |

## Agent Quick-Start Protocol

1. Apply Tier 0/1 wins first (pat-residency-cliff, pat-bvh-lanes, pat-minimal-tex-usage, pat-native-f16-mvk, pat-icb-indirect, pat-watch-compaction, pat-bcpack-bc7-shift, pat-console-insn-prepatch).
2. NEVER treat hypotheses[] (pc_verified_mac_untested / hypothesis) as Mac-verified without running validation_test_1h on Apple Silicon.
3. Benchmark warm A/B/B/A native FPS with ZERO Frame Gen (no MVFG) using the idle-cinematic camera loop (±1% variance over 26 windows vs ±5% driving, ForjaVI #13) and NEVER eyeball FPS when VICTORY_TIME_STEP_MAX=0.25 is active (real-time ground speed masks ~9 FPS): freeze commit, macOS build, READ_ONLY archive, px, RT mode, foreground; log p50/p95/p99, GPU/CPU ms, MHz, wired RAM.
4. Enforce do_not_combine_with & requires edges (never mix pat-serial-compute-direct + dead-serial-compute-blanket, pat-depth-blit-readback + dead-heldwork-texback-pair, or pat-evict-offlock-reaper + dead-blind-eviction-quotas).
5. Check routing_table, traps[], compiler_errata[], guest_quirks[], and dead_ends[] before debugging hangs, slow modes, leaks, or shader errors.

---

## 1. Verified Apple Silicon Patterns (25)

### Tier 0 — Critical Cliffs, Crashes, Parity & 2-4x Wins

#### `pat-residency-cliff` — Cooperative VRAM clamp (16 GB / Series X) + per-CB residency + 24 GB live texture/RT cuts
- Mac-Verified | Low-Med | M1-M6 (ARM64/Hybrid/D3DMetal/Mullion/MVK/KK) | `wrap_slice`, `recommendedMaxWorkingSetSize`, `useResidencySet:`, `BAREMETAL_METAL_RESIDENCY_SETS=1`, `BAREMETAL_METAL_RESIDENCY_SETS=heap`
- **Impact:** Stops 521k Wire/Unwire (3.4x drop); +6.3% FPS; 0/40 M1 Max slow starts (#811); MacBox #58/#94: 5.6 GB live textures cuttable on 24 GB Series S (7.6 GB seen); filiph07 M4 Pro 24 GB: stalled CBs wait 260-390 ms before driver pickup (kernelStartTime), scaling with ioreg IOAccelerator Alloc system memory (~13 GiB -> 35-47 ms idle vs ~17.1 GiB -> 100+ ms idle).
- **Mechanism:** (1) VRAM clamp <=80-85% recommendedMaxWorkingSetSize on 16 GB/Series X (8-9 GiB/16 GB; 24 GB Series S sees 7.6 GB per #58/#94); (2) per-CB useResidencySet: (<=32/CB, nxnative #2715) off remap locks; BAREMETAL_METAL_RESIDENCY_SETS=1 on M1 Max (#811).
- **Caveats:** Above ~13.7-17 GiB resident on 24 GB, per-CB residency & iogpu.wired_limit_mb fail.; M1 Max 32 GB =heap is bimodal (5/10 slow @ 760 MHz vs 0/40 slow =1).; MacBox #58 (M4 Pro 24 GB): texture heaps sit at 71% (max ~0.7 GiB compaction) & RT heaps 98% — keep 32 MiB heaps and cut total resident bytes (dead-dedicated-tex-vs-heap).
- **DO NOT COMBINE WITH:** `dead-skip-compute-async-residency` (ASYNC_RESIDENCY causes title exits & breaks ordering.)
- **Donors:** MacBox GDK #58; MoltenVK #2890 / #2916; nxnative #2715; BareMetalVI #811 | **Rel:** `bn-shared-residency-cliff`, `bn-native-start-slow`, `trap-residency-queue`, `trap-m3pro-depth-oom`, `pat-evict-offlock-reaper`, `dead-lazy-physical-sections`, `dead-dedicated-tex-vs-heap`, `diag-physical-wrap-stats`, `diag-ioreg-ioaccelerator`

#### `pat-bvh-lanes` — Guarded bvh_lanes RT traversal (+40% indoor RT FPS)
- Mac-Verified | Low | M1-M6 (ARM64/Hybrid/D3D12) | `bvh_lanes`, `bvh_box`, `bvh_triangle`, `node_dwords`
- **Impact:** -16-18 ms GPU (+40% indoor RT: 16.2-17.4->22.9-24.1 FPS M4 Max; 371/371 tests).
- **Mechanism:** Guard node_dwords (ty < 6), branch is_box/is_tri vs dual eval; pair w/ #53 nonzero AS SRV binding (0->34,906 hits).
- **Caveats:** SW BVH path; pair w/ #68/#53 shadow MTLAccelerationStructure.
- **Donors:** MacBox GDK #53 (bvh.rs L223-256) | **Rel:** `bn-shared-wave64-hwrt-ir`, `pat-rt-descriptor-remirror`

#### `pat-minimal-tex-usage` — Minimal MTLTextureUsage + lazy pre-bind blit upgrade (TBDR)
- Mac-Verified | Low-Med | M1-M6 (ARM64/Hybrid/MVK/KK) | `MTLTextureUsageShaderRead`, `MTLTextureUsageRenderTarget`, `MTLTextureUsageShaderWrite`, `MTLTextureUsagePixelFormatView`
- **Impact:** +18-41% FPS M3 Pro 18 GB (28.5->40.2 FPS 1440p); ~102->120 FPS M4 Max (3-9 upgrades, 14-35 MB).
- **Mechanism:** Create private non-BC textures w/ ShaderRead/RenderTarget only (omit ShaderWrite/PixelFormatView); upgrade via pre-bind blit & retire old gen post-GPU.
- **Caveats:** Post-bind upgrade corrupts mips; budget transient blit RAM on 16 GB; M1-M4 lose RT compression w/ ShaderWrite; ForjaVI #13: mid-frame RT remakes fault at ~1 FPS -> resolve pre-bind.
- **DO NOT COMBINE WITH:** `dead-linear-rt-aliasing` (Linear pool RT views disable TBDR tiling and lossless compression (4.0 -> 1.5 FPS).)
- **Donors:** Bloodborne Mac PR #33 (4fcca1d); Apple Tech Talk 111431 (TBDR Compression) | **Rel:** `bn-shared-tbdr-hdr-retina`, `dead-linear-rt-aliasing`

#### `pat-native-f16-mvk` — Native Metal half/f16 on MoltenVK + static round16 RNE/RTZ & half_shift R11G11B10 unpack
- Mac-Verified | Low | M1-M6 (MVK/KK/ARM64/Hybrid) | `shaderDenormPreserveFloat16`, `fma(a, b, -0)`, `round16`, `half_shift`
- **Impact:** f16 98->27 ms (3.6x), median frame 173->87 ms (2.0x) M5 Pro (#234, 352/376); kills 1.4M-word SPIR-V bloat.
- **Mechanism:** Native Metal half (~16M inputs denormal-safe on M5 Pro) via fma(a,b,-0); pair w/ larp round16 RNE/RTZ + half_shift R11G11B10.
- **Caveats:** Verify M1-M4 half-denormals first; sync round16 RTZ/RNE.
- **Donors:** AnyPS5-ARM PR #234 (M5 Pro native f16); gamingwithhomie/larp (round16 & half_shift) | **Rel:** `bn-shared-wave64-hwrt-ir`, `bn-ft-ps5-mvk-kk`

#### `pat-icb-indirect` — Pooled Metal ICB (16,384 cmds) for sparse ExecuteIndirect
- Mac-Verified | Medium | M3,M4,M5,M6 (MVK/KK/ARM64/Hybrid/D3DMetal/Mullion) | `MTLIndirectCommandBuffer`, `supportIndirectCommandBuffers`, `ExecuteIndirect`, `DrawIndirectCount`
- **Impact:** BeamNG M5 Max 10.97->23.4 (#2897)->30-34 FPS (#2898); Enshrouded M5 Pro ~17->60.7 FPS (1% low 53).
- **Mechanism:** Batch counter converts (#2897), sub-alloc 16,384-cmd ICB pool (avoids 2.0-2.6 ms alloc), emit compact realCount draws; gate <=25-42% active.
- **Caveats:** Slower >25-42% active; check index OOB; handle non-indirect PSOs; M1/M2 lack Mesh ICB.
- **DO NOT COMBINE WITH:** `dead-dense-icb-4gb-arena` (Metal ICB regresses FPS below direct draws once >25-42% of indirect slots actually draw.)
- **Donors:** MoltenVK PR #2898 (Pooled 16,384-cmd ICB); MoltenVK PR #2897 (Batched counter conversion); athei/mach9 #61 (Sparse ICB active threshold) | **Rel:** `bn-shared-metal4-cbs-indirect`, `dead-dense-icb-4gb-arena`

#### `pat-watch-compaction` — MACBOX_NMT_PAGES=1 + watch.rs alias leak fix & pool partitioning
- Mac-Verified | Low-Med | M1-M6 (ARM64/Hybrid) | `MACBOX_NMT_PAGES=1`, `watch.rs`, `Tracked::drop*`, `title_memory_remapped`, `MTL4VisibilityOptionResourceAlias`
- **Impact:** Fixes 1-3 FPS driving freezes (20-30 FPS M4 Max); stops 5->309 ms lock growth & 96% false-dirty churn.
- **Mechanism:** MACBOX_NMT_PAGES=1 + Tracked::drop*/title_memory_remapped (~50k alias fix); per-pool guard tables + write-seq coalesce (nxnative #2507); ResourceAlias on aliased spans; larp #1587 zero-alloc missing_runs() scan, O(log K) ahead_covers, 1-block zero-alloc fault & #1576 O(1) slotfree cursor.
- **Caveats:** Separate watch.rs CPU leaks from residency GPU start gaps (#58 Dec 5); verify #43 races; Device barriers faster (45 vs 70 us) unaliased.
- **DO NOT COMBINE WITH:** `dead-upload-budget-24` (UPLOAD_BUDGET_MB=24 + NMT_PAGES=1 dropped FPS to 7.6 & corrupted textures.)
- **Donors:** MacBox GDK #58; MacBox GDK #19 / #26; nxnative #2507 | **Rel:** `bn-ft-watch-bcpack`, `bn-shared-aliased-uma`, `dead-upload-budget-24`

#### `pat-bcpack-bc7-shift` — Fix 1-pixel BC7 dictionary index shift in VIctory-derived bcpack.rs decoders
- Guest-Exact | Very Low | M1-M6 (ARM64/Hybrid/D3D12/MVK/KK) | `bcpack.rs`, `BCPack BC7`, `cache_identity_hash`
- **Impact:** Fixes 1-px BC7 dictionary index misalignment & block corruption in VIctory-derived bcpack.rs.
- **Mechanism:** Drop stray u16 skip after bits bytes in bcpack.rs, read all 32 i16 index words, & bump BCPack cache identity hash.
- **Caveats:** Bump persistent BCPack cache key simultaneously.
- **Donors:** gamingwithhomie/larp (bcpack.rs) | **Rel:** `pat-bcpack-tables`, `bn-ft-watch-bcpack`

#### `pat-console-insn-prepatch` — Static instruction-boundary pre-patching for monitorx/mwaitx/clzero/clwb (eliminates 25k-28k/s traps)
- Guest-Exact | Low-Med | M1-M6 (Hybrid/D3D12/ARM64) | `console_insn.rs`, `monitorx`, `mwaitx`, `clzero`, `clwb`, `stp qScratch, qScratch`
- **Impact:** Stops 25k-28k/s monitorx/mwaitx/clzero/clwb traps w/o corrupting immediates, guest SIMD, or 128B lines.
- **Mechanism:** Decode executable sections from instruction boundaries at load/AOT (no runtime SMC; avoids #77 vextracti128 overwrite): Rosetta 2 pre-patches monitorx/mwaitx/clwb + [rax] 64B zero; ARM64 AOT emits two NEON stp qScratch stores + yield.
- **Caveats:** NEVER use ARM64 dc zva (zeros 128B vs 64B clzero); NEVER clobber guest v0/xmm0.
- **Donors:** gamingwithhomie/larp (console_insn.rs); MacBox GDK #77 (instruction-aligned patching) | **Rel:** `err-indirect-mesh-clamp`, `bn-native-dstorage-spin`

#### `pat-merge-indirect-mesh` — Indirect mesh draw run-merging (VICTORY_MERGE_DRAWS=1) + 3x XPC compiler retry
- Mac-Verified | Medium | M1-M6 (Hybrid/ARM64) | `VICTORY_MERGE_DRAWS=1`, `merge_runs`, `t254`, `VICTORYDRAW`, `XPC_ERROR_CONNECTION_INTERRUPTED`
- **Impact:** Cuts indirect mesh draws 3.5-4x (~4,450->1,270/frame) & lifts M1 Max +11-13% FPS (10.57->11.90 day; ~14.6->16.2 light); standalone bench: 4,600 empty draws 19.65 ms vs 1 merged draw 0.66 ms.
- **Mechanism:** Merge runs of <=128 same-pipeline indirect mesh draws (varying only user data) via a 128-lane prefix-sum compute kernel (merge_runs), 7-step binary search in mesh shader over root SRV t254, and per-primitive VICTORYDRAW index to fragment. Retry render_pipeline up to 3x (250*tries ms backoff) on transient XPC_ERROR_CONNECTION_INTERRUPTED; fall back per-draw if variant fails.
- **Caveats:** Biggest win on Apple7/8 (M1/M2 ~4.3-4.55 us emulated indirect mesh cost); re-verify ROI on Apple9+ (M3-M6) with native HW indirect mesh.; 2 of ~250 merged variants reliably crash Apple's XPC compiler — must fall back cleanly to single draws; keeping mesh/pixel containers in RAM raises memory slightly.
- **Donors:** ForjaVI #14 (Animacustoms, M1 Max 32 GB) | **Rel:** `lim-indirect-mesh-icb`, `lim-mesh-threadgroups`, `pat-mesh-link-32k`, `bn-shared-samplers-mesh`

#### `pat-mullion-tbdr-passes` — TBDR pass preservation (HoistedCopy prelude, RT/DSV pooling, Discard->DontCare) & Apple10+ typeless compression
- Mac-Verified | Medium | M1-M6 (D3DMetal/Mullion/ARM64/Hybrid) | `HoistedCopy`, `MULLION_D3D11_RENAME_COPIES`, `MULLION_D3D11_TEXTURE_POOL`, `MTLLoadActionDontCare`, `MTLStoreActionDontCare`, `cast_twin`
- **Impact:** M6 probes: streaming_copies 0.785->0.116 ms (6.8x), whole-buffer rename draws_copies 22.09->0.150 ms (147x), 4x 4K RT/DSV pool 5.3->0.6 ms (8.8x), polled_queries 1.402->0.119 ms (11.8x), MSAA discard 0.147->0.127 ms, Apple10+ typeless 0.29->0.19 ms, pass cache 0.702->0.534 ms.
- **Mechanism:** (1) Hoist readbacks/uploads/copies touching no open-pass target to pass prelude (HoistedCopy) & rename overwritten whole buffers; (2) pool released >=256 KiB private RTs/DSVs for 2 s (<=1/16 working set / 512 MiB, lazy GPU zero-on-read); (3) flush GetData only if query ended in current open chunk; keep pass open across wildcard aliasing barriers when no target is aliasable; map DiscardResource to DontCare; (4) 16-entry direct-mapped pass-resource cache; (5) on Apple10+ (M5/M6) omit PixelFormatView on typeless textures & use lazy cast_twin on D3D12 to preserve lossless compression.
- **Caveats:** Apple10+ (M5/M6) typeless compression requires supportsFamily(Apple10); M1-M4 still need lazy cast_twin or pre-bind blit upgrades (pat-minimal-tex-usage).; Evict RT/DSV pool immediately under memory pressure and exclude pooled bytes from QueryVideoMemoryInfo.
- **Donors:** dttdrv/mullion (#512/#514/#515, M6 / Metal 4) | **Rel:** `pat-minimal-tex-usage`, `bn-shared-tbdr-hdr-retina`, `dead-linear-rt-aliasing`

### Tier 1 — High-ROI Perf, Memory & Correctness

#### `pat-serial-compute-direct` — Selective indirect-compute overlap (MACBOX_METAL_SERIAL_COMPUTE=direct)
- Mac-Verified | Low-Med | M1-M6 (Hybrid/ARM64) | `MACBOX_METAL_SERIAL_COMPUTE=direct`
- **Impact:** MacBox #83 (=direct): 18.9-21.0->22.8-23.8 FPS; M4 Pro #39: 49.0->42.3-42.7 ms GPU; ForjaVI #13 measured +12% (+23% combined, compute 60->37 ms) on M1 Max with VICTORY_METAL_SERIAL_COMPUTE=0 (=direct untested on M1).
- **Mechanism:** Barrier direct dispatches, overlap indirect compute until explicit barrier (MACBOX_METAL_SERIAL_COMPUTE=direct, #83); drop redundant switch drains (#39).
- **Caveats:** Never blanket-set =0 w/o pass audit.
- **DO NOT COMBINE WITH:** `dead-serial-compute-blanket` (Unguarded MACBOX_METAL_SERIAL_COMPUTE=0 turns M5 frames all-white and regresses M2 Pro (8.8 -> 7.1 FPS).)
- **Donors:** MacBox GDK #83; MacBox GDK #39; ForjaVI #13 (+12% M1 Max w/ =0) | **Rel:** `dead-serial-compute-blanket`, `bn-shared-wave64-hwrt-ir`

#### `pat-hdr-edr-compose` — Single-pass two-plane HDR10 PQ + premultiplied UI -> linear FP16 BT.2020 EDR blit + per-size DRS MV pool
- Mac-Verified | Low | M1-M6 (ARM64/Hybrid/MVK/KK) | `MVK_HDR_LINEAR=1`, `planes.rs`, `hdr.rs`, `kCGColorSpaceSRGB`, `BAREMETAL_REPORT_HDR`, `BAREMETAL_SDR_LAYER_SRGB=1`
- **Impact:** HDR compositor p99 22->6-8 ms (MVK_HDR_LINEAR=1); per-size MV pool lifts DRS 20-47->57.9 FPS (#160).
- **Mechanism:** Select base plane via HDR10 PQ colour_space == 12 (not index 0; larp #1146), composite PQ + UI -> linear FP16 BT.2020 EDR (planes.rs/hdr.rs + MVK_HDR_LINEAR=1); pool <=8 DRS MVs (#160); BareMetalVI #951/#968: BAREMETAL_REPORT_HDR + BAREMETAL_SDR_LAYER_SRGB=1.
- **Caveats:** Disable HDR on SDR displays (#951/#993); tag SDR layer kCGColorSpaceSRGB.
- **Donors:** Bloodborne Mac PR #160 (per-size DRS MV pool); nivogli/MoltenVK (MVK_HDR_LINEAR=1); gamingwithhomie/larp (planes.rs & hdr.rs) | **Rel:** `bn-shared-tbdr-hdr-retina`, `trap-depth-mtlheap`, `trap-hdr-pq-compositor`, `pat-retina-metalfx`

#### `pat-retina-metalfx` — Ad-hoc Wine loader signing + decoupled Retina 2x cap + 120 Hz ProMotion link
- Mac-Verified | Very Low | M1-M6 (Hybrid/ARM64/D3DMetal/Mullion) | `codesign --force --sign -`, `MTLFXTemporalScaler`, `CAMetalLayer.contentsScale`, `CADisplayLink`
- **Impact:** Fixes MetalFX Temporal timeouts (#29), saves 3-6 GB RAM, stops 24-36 GB Retina OOM & 40 FPS lock.
- **Mechanism:** Ad-hoc sign Wine loaders (codesign --force --sign -); decouple 3D from 2x Retina (<48 GB off; WWDC26-356 2336x1460 cap); leave title taa at default (larpcity #1691 e6f4f6c47 reverted b76c36ce: single upscaler instantiated, FidelityFX mode 7 never instantiates TAA2); cap Series S swapchain 1920x1080 (b274006b); 120 Hz ProMotion link; Mullion (#506/#508): warm MTLFXTemporalScaler 1 dummy frame on background thread while serving MetalFX Spatial (avoids up to 134 s stall, trap-metalfx-first-frame) + depth resize & 4x viewport enlargement cap.
- **Caveats:** ProMotion fullscreen requires 120 Hz display link to avoid 40 FPS cadence.
- **Donors:** MacBox GDK #29; MacBox GDK #44 / #47; WWDC26-356 (MetalFX & ProMotion) | **Rel:** `bn-shared-tbdr-hdr-retina`, `pat-hdr-edr-compose`, `pat-residency-cliff`, `trap-metalfx-first-frame`, `dead-auto-taa-bypass-upscaler`

#### `pat-bcpack-tables` — Cache-local BCPack BC7 decode tables (2.45x) + zero-staging read bypass
- Mac-Verified | Low-Med | M1-M6 (ARM64/Hybrid/D3D12) | `bcpack_throughput`, `zero-staging bypass`
- **Impact:** BC7 decode 48.5->77.8->119.0 MB/s M5 Max (2.45x); #57 unblocks zero-staging reads (22/22 tests).
- **Mechanism:** Optimize BC7 decode-table cache locality + optional 2nd worker (#55); let zero-staging DirectStorage reads bypass scratch-blocked items preserving order (#57).
- **Caveats:** Test single-thread first on 4-6 P-core Macs.; ARM64 NEON blueprint (untested): larp bcpack/avx2.rs ModelTable + PSHUFB scatter maps 1:1 to vqtbl1q_u8 + vbslq_u8.
- **Donors:** MacBox GDK #55 (2444d73 BC7 tables); MacBox GDK #57 (5b18c9f zero-staging bypass) | **Rel:** `pat-bcpack-bc7-shift`, `bn-ft-watch-bcpack`, `pat-pe-core-qos-affinity`

#### `pat-evict-offlock-reaper` — 60s placed-texture eviction + off-lock PSO compile + 64 MiB UTILITY reaper
- Mac-Verified | Low-Med | M1-M6 (ARM64/Hybrid) | `HOLD_RELEASE=1`, `QOS_CLASS_UTILITY`, `@autoreleasepool`, `MTLBinaryArchive`
- **Impact:** Caps wired ~25-27 GB (vs >40 GB OOM); cold PSO lock holds 2.9 s->23 ms; 2h15m leak-free.
- **Mechanism:** 60s placed eviction (MetalVI #27) + off-lock PSOs (StrongMetal) + 64 MiB UTILITY @autoreleasepool reaper (>=32-view burst, 5s idle sweep w/o GPU drain, larp 5b29228e) & Store::trim ceiling clamp(target/24, 128..512 MiB) (#889/#1256); MacBox #87 filters live/pinned spans.
- **Caveats:** Never evict live bindless textures (BareMetalVI #8) or count RTs/depth & subsumed spans in quota (#84); never skip compute PSOs (#47); only archive fragment PSOs (#44).; HOLD_RELEASE=1 must hold ONLY non-heap wraps ([res heap] == nil) and drain on a serial GCD queue (trap-hold-release-heap-blowup); use VICTORY_PIPELINE_WAITED_FAST=1 to raise compile worker priority while draw waits.
- **DO NOT COMBINE WITH:** `dead-blind-eviction-quotas` (Blind quotas evict live bindless textures (#8) or subsumed spans (#84).); `dead-skip-compute-async-residency` (Short compute skip budgets corrupt DoF/foliage across frames (#47).)
- **Donors:** MetalVI PR #27 (06d7678 60s eviction); ForjaVI (HOLD_RELEASE=1); gamingwithhomie/larp (host.rs bounded reaper); StrongMetal | **Rel:** `dead-blind-eviction-quotas`, `bn-native-leaks-cold-pso`, `trap-autoreleasepool`, `trap-hold-release-heap-blowup`, `trap-vertex-archive`, `pat-residency-cliff`, `guest-placed-view-padding`

#### `pat-pe-core-qos-affinity` — Apple Silicon P/E-core auto-budgeting & SetThreadGroupAffinity -> Darwin QoS mapping
- Apple Docs | Low | M1-M6 (ARM64/Hybrid/D3D12/MVK/KK) | `hw.perflevel0.physicalcpu`, `hw.perflevel1.physicalcpu`, `QOS_CLASS_USER_INITIATED`, `QOS_CLASS_UTILITY`, `pthread_set_qos_class_self_np`
- **Impact:** Stops 6 P-core spikes (M2 Pro 0%->11% <5 FPS) & isolates decode/compile.
- **Mechanism:** Read hw.perflevel0/1.physicalcpu (cpus.rs); map SetThreadGroupAffinity (placement.rs) to QOS_CLASS_USER_INITIATED (<= P-cores) vs QOS_CLASS_UTILITY.
- **Caveats:** Keep high-prio <= P-cores; use os_sync_wait_on_address.; Wine EPERM (trap-wine-qos-eperm-spin): pthread_set_qos_class_self_np fails in Wine — use SetThreadPriority(THREAD_PRIORITY_HIGHEST) strictly <= P-cores in Wine, native QoS on ARM64.
- **DO NOT COMBINE WITH:** `dead-high-priority-oversub` (Promoting more high-priority threads than P-core count oversubscribes P-cores.)
- **Donors:** gamingwithhomie/larp (cpus.rs & placement.rs); Apple Silicon CPU Optimization Guide | **Rel:** `bn-native-dstorage-spin`, `dead-high-priority-oversub`, `pat-mach-audio-xma`, `trap-wine-qos-eperm-spin`

#### `pat-depth-blit-readback` — Depth32Float_Stencil8 <-> Depth32Float temp-buffer blit + writer-ticket GPU readback
- Mac-Verified | Low | M1-M6 (ARM64/Hybrid) | `Depth32Float_Stencil8`, `Depth32Float`, `MACBOX_TEXTURE_BACK=1`, `WaitForWriter`, `barriers.rs`
- **Impact:** 7,566->0 dropped depth copies (#42); writer-ticket skips Finish() on 93% readbacks, long frames 119->78 (#59).
- **Mechanism:** Blit Depth32Float_Stencil8<->Depth32Float via temp buffer (#42); skip UNDEFINED (barriers.rs); WaitForWriter for MACBOX_TEXTURE_BACK=1 (#59).
- **Caveats:** @autoreleasepool readbacks; +inf UINT32 clears -> 0xffffffff (fix/MB-035, 85/85).
- **DO NOT COMBINE WITH:** `dead-heldwork-texback-pair` (Combining MacBox #40 1 ms held-work poll/trap rewrite with MACBOX_TEXTURE_BACK=1 halves FPS (9-14 -> 5-8) or causes 3-6 s GPU idle gaps.)
- **Donors:** MacBox GDK #42; Bloodborne Mac PR #59; gamingwithhomie/larp (barriers.rs) | **Rel:** `dead-heldwork-texback-pair`, `trap-autoreleasepool`, `trap-m3pro-depth-oom`

#### `pat-wave64-halves` — MACBOX_HALVES_ORDER=1 cross-half Wave64 UAV ordering + 4-op Apple-denormal FMin/FMax
- Mac-Verified | Low-Med | M1-M6 (Hybrid/ARM64) | `MACBOX_HALVES_ORDER=1`, `FMin/FMax`
- **Impact:** Cuts horizon popping 12->1 / 16-23->4 (#80); restores Apple-denormal FMin/FMax parity (#81); fixes 8x4 half-wave squares & water tile collisions.
- **Mechanism:** MACBOX_HALVES_ORDER=1 (#80) + 4-op Apple-denormal FMin/FMax (#81); larpcity #1691 (3782be1c2) exact Wave64->Wave32 rules for 9 reflection/probe/shadow passes (CS_DeferredFallback_*, CS_ClusterLightsWorldSpaceIntensityBased, CS_Gather/_Reference, CS_ResolveVBuffer_Voxels, CS_GenerateShadowMasks/_Raytraced, CS_IrradianceCache_Shade, + CS_TV_Tiled in IDLE_LDS_READS) fixing 8x4 half-wave squares; Gimzzy by_hash/code.rs TV_GenerateTiles per-lane atomic_add(1) preventing cross-half water tile slot collisions.
- **Caveats:** Scope barriers to cross-half Wave64 UAV hazards only.
- **Donors:** MacBox GDK #80; MacBox GDK #81 | **Rel:** `bn-shared-wave64-hwrt-ir`, `pat-serial-compute-direct`

#### `pat-rt-descriptor-remirror` — Event-driven missed_va descriptor re-mirroring (clears night RT green tint)
- Mac-Verified | Low | M3,M4,M5,M6 (Hybrid/ARM64) | `missed_va`, `MTLAccelerationStructure`
- **Impact:** Clears MacBox #67 night RT green tint on M5 24 GB & M4 Max w/o scans.
- **Mechanism:** Re-mirror shadowed RT descriptors lazily on missed_va events (#71).
- **Caveats:** Pair w/ #53/#68 nonzero SRV binding & batched BVH invalidation.
- **Donors:** MacBox GDK #71; MacBox GDK #67 (night RT green tint) | **Rel:** `pat-bvh-lanes`, `bn-shared-wave64-hwrt-ir`

#### `pat-mesh-link-32k` — Raise mesh-pixel link threshold to Metal's real 32 KiB cap (MACBOX_LINK_MESH_OVER=32768)
- Mac-Verified | Very Low | M3,M4,M5,M6 (Hybrid/ARM64/D3D12) | `MACBOX_LINK_MESH_OVER=32768`, `LARP_MESH_EXACT=1`
- **Impact:** Drops Apple 9 (M4 Max) mesh XPC regalloc crashes 2->0 w/ zero compute rewrite.
- **Mechanism:** MACBOX_LINK_MESH_OVER=32768 (Metal 32 KiB limit) splits 24-32 KiB mesh+pixel pairs; Mandy-MacOS (144fa84/cbc63fc) uses half4 mesh->half pixel <32 KiB; Gimzzy 3.0.0 default-on LARP_MESH_EXACT=1 (defaults.rs, meshexact.rs/meshcounts.rs) emits actual dynamic vertex/primitive counts from s_sendmsg 9 at dominating block exit instead of worst-case maxima.
- **Caveats:** Re-verify M4 Pro 20c (#41); keep attr compaction (MetalVI 24/24) & dynamic outputs (3r1 #38) >32 KiB.
- **Donors:** MacBox GDK #41 | **Rel:** `bn-shared-samplers-mesh`

#### `pat-chip-msc-flags` — Chip-gated MSC & exposure flags (Apple9 clear 0x100; Apple7/8 APPLE10_FLAGS=1 + EXPOSURE_REALTIME=0)
- Mac-Verified | Very Low | M1,M2,M3,M4 (Hybrid/ARM64) | `VICTORY_METAL_MSC_APPLE10_FLAGS=1`, `VICTORY_EXPOSURE_REALTIME=0`, `MTLGPUFamily`
- **Impact:** Fixes black/flat-colour 3D worlds over M1/M2 (Apple7/8) & M3/M4 (Apple9).
- **Mechanism:** Gate by MTLGPUFamily: clear 0x100 on Apple9; set VICTORY_METAL_MSC_APPLE10_FLAGS=1 & EXPOSURE_REALTIME=0 on Apple7/8.
- **Caveats:** Keep Apple10/11 (M5/M6) unaffected.
- **Donors:** MacBox GDK #16 (Apple9 clear 0x100); ForjaVI (docs/BENCHMARKS-M2PRO.md) | **Rel:** `bn-shared-wave64-hwrt-ir`

#### `pat-wine-sysmmap-inline` — Direct SYS_mmap + mach_vm_remap physical bypass, VICTORY_VIEW_INLINE=all & CONCURRENT_RUN=256
- Mac-Verified | Medium | M1-M6 (Hybrid) | `SYS_mmap`, `mach_vm_remap`, `VICTORY_VIEW_INLINE=all`, `VICTORY_METAL_CONCURRENT_RUN=256`, `VICTORY_METAL_RESIDENCY_BATCH=1`
- **Impact:** Wineserver CPU ~88%->~1% (29.8-30.0 FPS boat/cutscenes M5 Pro 64 GB); VIEW_INLINE=all doubles boat scene 10.9->21.8 FPS (91.6->45.9 ms M5 Pro 24 GB); CONCURRENT_RUN=256 lifts 10th-pct dips 15.5->22.2 FPS; RESIDENCY_BATCH=1 cuts M2 Pro GPU idle ~1 s->0.25 s/5 s.
- **Mechanism:** Reserve 64 KiB physical pools as single committed Wine regions and remap/detach slices directly via mach_vm_remap + XNU SYS_mmap(MAP_PRIVATE|MAP_FIXED|MAP_ANON) bypassing 60k-75k wineserver NtMapViewOfSection calls; inline view descriptors (VIEW_INLINE=all) to eliminate 6-thread table lock (77/83 ms); pool 64 KiB-aligned MetalBack readback buffers; route >=256-dispatch compute runs to concurrent encoders (keeping short runs serial) & batch residency removals <=2x/s.
- **Caveats:** SYS_mmap bypass applies specifically to Hybrid Wine + Direct Metal stacks (Pure ARM64 has no wineserver).; Never replace CONCURRENT_RUN=256 with blanket SERIAL_COMPUTE=0 on M2/M5 (dead-serial-compute-blanket).
- **DO NOT COMBINE WITH:** `dead-serial-compute-blanket` (Blanket SERIAL_COMPUTE=0 regresses M2 Pro and turns M5 white; use CONCURRENT_RUN=256 or selective =direct instead.)
- **Donors:** ForjaVI / ApplePickerVI (ac5a1c7cd, 886cf39c3, 8151e9ca7, e8b44f46e) | **Rel:** `pat-watch-compaction`, `pat-serial-compute-direct`, `bn-ft-watch-bcpack`

#### `pat-mullion-spec-bg` — Root-constant pixel specialization on QOS_CLASS_BACKGROUND queue + 0.7x pressure governor & pipeline replay
- Mac-Verified | Medium | M1-M6 (D3DMetal/Mullion/ARM64/Hybrid) | `MULLION_SPECIALIZE`, `MULLION_PIPELINE_REPLAY`, `MULLION_PRESSURE_GOVERNOR`, `QOS_CLASS_BACKGROUND`, `MULLION_SHADER_BLEND=0`
- **Impact:** Cuts p99 frame time 82->36 ms (>33 ms frames 1/0.6 s -> 1/1.4 s) and worst specialization hitch 1,937->933 ms (removing 6.9 s queue starvation); 9,793 recorded pipelines replay in 1.9 s warm.
- **Mechanism:** Specialize pixel shaders drawn 256x with constant root args (<=64 values, cap 512 PSOs) on a separate low-priority background queue (1 thread, QOS_CLASS_BACKGROUND, drained ONLY when main compile queue is empty); replay recorded PSOs at startup; default hardware float blending (MULLION_SHADER_BLEND=0) and drop conformance-only SAMPLE_NAN_TO_ZERO; govern normal budget at 0.7x working set.
- **Caveats:** Never queue background specializations into the same queue as foreground draw PSOs (caused 6.9 s post-load stalls).; On quit during background Wine compiles, libdispatch may trap harmlessly; hardware float blending omits strict D3D NaN/signed-zero blend edge cases.
- **Donors:** dttdrv/mullion (f05611337, dc47f0ed6, c5997d83c, d13cdf43c, 9e20690c0) | **Rel:** `pat-evict-offlock-reaper`, `bn-native-leaks-cold-pso`, `hyp-pso-warm-cullfirst`

#### `pat-arm64-neon-helpers` — Bit-exact ARM64 NEON AOT vector helpers + safe early-depth + lockstep barrier cut
- Mac-Verified | Medium | M1-M6 (ARM64) | `BAREMETAL_LIFT_NEON_HELPERS`, `vqtbl1q_u8`, `FORCE_EARLY_DEPTH_STENCIL`, `BAREMETAL_SHADER_OPT=8192`, `BAREMETAL_VIEWS_RECLAIM`
- **Impact:** Bit-exact NEON fast paths default-on for AOT lifting; shader_opt bit 8192 cuts group barriers -35% (2,769->1,794) & UAV fences -63% (1,571->586) on 47/21,571 corpus shaders; #889 deduplicates unchanged page-table MTLBuffers; #53 reclaims dead Constant/Placed views via vm_read_overwrite.
- **Mechanism:** (1) Inline ARM64 NEON for FMA/add/sub/mul/div/hadd/pshufb (vqtbl1q_u8 mask 0x8F)/cmpps/blendvps/packssdw/cvtps2ph using vceqq+vminvq_u32 NaN gate -> scalar fallback & vbslq x86 default NaN (0xFFC00000); (2) emit FORCE_EARLY_DEPTH_STENCIL only when DEPTH_BEFORE_SHADER is set with no depth/stencil/mask export, coverage input, or ROVs; (3) pick lockstep over split-wave when strictly fewer barriers (8192), share barrier across adjacent ds_read_b32 (#901), fix signed-zero once on min3/max3 (#907), keep bcpack step_header #[cold] (#874); (4) keep current page-table MTLBuffer when rebuilt words match (#889) and sweep unnamed views via Mach vm_read_overwrite (#53).
- **Caveats:** Keep rcpps/rsqrtps scalar (NEON table lookup showed 0 gain, dead-eyeball-timestep-rcpps).; Early depth changes coverage inputs — must exclude shaders reading SV_Coverage or using ROVs.
- **Donors:** BareMetalVI (36930a809, #894/#912, #889, #53, #901, #907, #874) | **Rel:** `bn-native-title-lock`, `bn-shared-wave64-hwrt-ir`, `dead-eyeball-timestep-rcpps`, `pat-bcpack-tables`

### Tier 3 — Auxiliary Offload

#### `pat-mach-audio-xma` — Mach-promoted Opus/DSP audio offload + 60 ms XMA decode-ahead & 50 ms dry-hold
- Mac-Verified | Low | M1-M6 (Hybrid/ARM64) | `audio.rs`, `THREAD_TIME_CONSTRAINT_POLICY`
- **Impact:** Offloads Opus/DSP off P-cores (#85); TSan ARM64 XMA fix cuts BareMetalVI #949 dropouts + 60 ms ahead / 50 ms dry-hold; stops ~1 KiB stereo carry heap overflows.
- **Mechanism:** Mach-promoted Opus/DSP workers (#85); larp audio.rs 60 ms XMA ahead / 50 ms dry-hold + TSan (aarch64 macOS) voice-vs-ring lock split, ContextWords snapshot + masked bitfield merge & round-robin 1-block; larpcity #722 (29ba7abf8) host-side CARRIES map (16B VXO2 marker in overlap buffer, max 1,024 carries) stopping ~1 KiB stereo carry overflow; #1824 (63b25ff0e) safe #![forbid(unsafe_code)] 1024-pt R2C/C2R FFT convolution (native ARM64 without x86 AVX2).
- **Caveats:** Keep bulk audio work within E-core/QoS limits on 4-6 P-core Macs.
- **Donors:** MacBox GDK #85; gamingwithhomie/larp (audio.rs XMA buffer) | **Rel:** `pat-pe-core-qos-affinity`, `bn-native-dstorage-spin`

---

## 2. Open Bottleneck Tracker (14 Slim 3-Track Walls)

### A. Shared GPU / Metal / UMA

| ID | Wall | Attack Pointer | IDs |
| :--- | :--- | :--- | :--- |
| `bn-shared-residency-cliff` (Partial·Low-Med) | 521k+ Wire/Unwire events/8.9 s (3.4x FPS drop, 0.5-1.2 s GPU gap) >~13.7-17 GiB on 24 GB; -6.3% at 8.1 GiB. | Clamp VRAM <=80-85% recommendedMaxWorkingSetSize; move remaining sets to per-CB useResidencySet: (<=32/CB) off remap locks. (*2-4x FPS recovery; -2 to -5 GB wired; eliminates 16 GB panics*) | `pat-residency-cliff`, `pat-evict-offlock-reaper`, `trap-residency-queue`, `trap-hold-release-heap-blowup`, `hyp-pso-warm-cullfirst`, `hyp-band-step`, `dead-dedicated-tex-vs-heap`, `diag-ioreg-ioaccelerator` |
| `bn-shared-aliased-uma` (Partial·Low-Med) | ~4% stale textures; Device fails 100% of aliased M4 reads; blanket ResourceAlias slows non-aliased passes (70 vs 45 us). | Scope ResourceAlias strictly to mach_vm_remap/NoCopy spans (Device elsewhere) & defer unmap until GPU completion. Guard DirectStorage PageWindow writes before detiling. (*Eliminates ~4% stale textures and silent aliased-memory corruption*) | `pat-watch-compaction`, `hyp-tiled-poolheap-alias`, `hyp-destinations-bitmask`, `trap-madvise-darwin` |
| `bn-shared-tbdr-hdr-retina` (Open·Low-Med) | Blanket ShaderWrite kills Apple5-9 compression (+18-41% cost); PQ lag 22 ms; Retina 3K OOMs 24 GB. | Pre-bind blit upgrade (pat-minimal-tex-usage), linear EDR blit (#160/planes.rs), RETINA=0 + MetalFX. (*-10 to -25 ms GPU (+20-41% FPS); -3 to -6 GB RAM; removes 40 FPS cap*) | `pat-minimal-tex-usage`, `pat-mullion-tbdr-passes`, `pat-hdr-edr-compose`, `pat-retina-metalfx`, `trap-depth-mtlheap`, `trap-hdr-pq-compositor`, `trap-metalfx-first-frame`, `dead-linear-rt-aliasing`, `dead-display-sync-off` |
| `bn-shared-samplers-mesh` (Partial·Low-Med) | 179-636 refused SM 6.6 shaders (>16 samplers/image_get_lod); 24-32 KiB mesh+pixel crashes Apple 9 XPC; M1/M2 1,024-group cap. | Dedup samplers in Tier 2 AB (<=996 M1/M2, 500K M3-M6) + calculate_lod; BareMetalVI #914 cuts M3 Pro refusals 199->47. MACBOX_LINK_MESH_OVER=32768, compact attrs, split >1,024 M1/M2. (*Unlocks 179-636 refused shaders & eliminates M4 Pro/Max mesh XPC crashes*) | `pat-mesh-link-32k`, `pat-merge-indirect-mesh`, `err-indirect-mesh-clamp`, `err-kk-wa19-spill` |
| `bn-shared-wave64-hwrt-ir` (Partial·Medium) | Unconditional BVH wastes 16-18 ms; emu f16 bloats SPIR-V/MSL; Wave64->32 breaks ballots (#31/#80) & denorms (#81). | Inline BVH_LANES + HWRT (#68/#468); native fp16; MACBOX_HALVES_ORDER=1 (#80) & 4-op FMin/FMax (#81). (*+40% RT FPS; 2.0-3.6x f16/compute speedup; clears night RT tint & popping*) | `pat-bvh-lanes`, `pat-native-f16-mvk`, `pat-serial-compute-direct`, `pat-wave64-halves`, `pat-rt-descriptor-remirror`, `pat-chip-msc-flags`, `pat-arm64-neon-helpers`, `err-scalar-robust-buffer`, `err-kk-wa3-ballot`, `dead-serial-compute-blanket`, `dead-global-fragment-fence` |
| `bn-shared-metal4-cbs-indirect` (Solved in SteamARM / MoltenVK·Medium) | Per-list MTL4CommandAllocator hits 4.5s+ stalls; sparse ExecuteIndirect wastes 2-4x GPU; serial compute blocks. | Pool allocators + Metal 4 barriers (SteamARM); compact indirect (pat-icb-indirect); SERIAL_COMPUTE=direct (#83). (*-20+ GB allocator bloat; prevents 270 MHz GPU clock-down; ~3x sparse indirect FPS*) | `pat-icb-indirect`, `dead-dense-icb-4gb-arena`, `dead-cb-oversplit-4gb-cap`, `err-kk-wa11-compiler-mt` |

### B. Native Metal / Pure ARM64

| ID | Wall | Attack Pointer | IDs |
| :--- | :--- | :--- | :--- |
| `bn-native-title-lock` (Open·Med-High) | BareMetalVI #1001 (M1 Max 32 GB): single submit thread burns 156/189 ms (82%, depth 80/96) while GPU can hit ~10-17+ FPS. | Move host work off TITLE thread onto QOS_CLASS_USER_INITIATED workers (pat-pe-core-qos-affinity), drop remap locks before host D3D12 calls, & batch CBs. (*-50 to -85 ms CPU (2-3x FPS lift toward GPU floor)*) | `pat-evict-offlock-reaper`, `pat-arm64-neon-helpers`, `hyp-gpu-guest-descriptors`, `hyp-arm64-fpcr-ah-aot`, `hyp-mtl4-allocator-fillclose`, `err-kk-wa11-compiler-mt` |
| `bn-native-dstorage-spin` (Open·Low) | 1.7M/s spin-polls cause XNU E-core demotion; promoting 10 threads on 6 P-cores spiked <5 FPS 0% -> 11%. | Profile Sleep(0)/Sleep(1) sites (<100 us) & replace w/ os_sync_wait_on_address. Cap USER_INITIATED <= P-cores; move BCPack/Opus/DSP to QOS_CLASS_UTILITY or Mach audio workers. (*-5 to -15 ms CPU; eliminates E-core demotion & improves 1% lows*) | `pat-pe-core-qos-affinity`, `pat-mach-audio-xma`, `pat-console-insn-prepatch`, `dead-high-priority-oversub` |
| `bn-native-leaks-cold-pso` (Solved in StrongMetal / MetalVI·Low-Med) | Missing @autoreleasepool leaks 617 MiB/86s (~2 GB/min); cold PSOs stall TITLE lock 2.9 s; GPU-name-only archive keys collide (#1002). | Add @autoreleasepool on render/reaper, off-lock PSO + cull-first warm archives (pat-evict-offlock-reaper), full-state archive keys. (*Eliminates >40 GB leaks, 10.6 s hold_list stalls & 2.9 s lock convoys*) | `pat-evict-offlock-reaper`, `pat-mullion-spec-bg`, `trap-autoreleasepool`, `trap-hold-release-heap-blowup`, `trap-usb-archive`, `trap-vertex-archive`, `trap-archive-key-collision`, `trap-archive-usage-lmdb`, `hyp-pso-warm-cullfirst`, `dead-blind-eviction-quotas` |
| `bn-native-start-slow` (Open·Low to diagnose) | BareMetalVI #811 (M1 Max 32 GB): RESIDENCY_SETS=heap bimodal (5/10 slow 1.6-2.17 FPS @ 760 MHz vs 0/40 slow =1); #812 drops 2-4x ~95s. | Stay below ~13.7 GiB cliff via lazy sections + clamped VRAM & default RESIDENCY_SETS=1 on M1 Max. Ship .app Game Mode + capture macOS 27 metalperftrace --last 5m. (*Recovers 2-4x frame rate & 1,220 MHz GPU clocks in affected runs*) | `pat-residency-cliff`, `trap-residency-queue`, `trap-endresidency-unwire` |

### C. Fast Track / Hybrid Wine & PS5

| ID | Wall | Attack Pointer | IDs |
| :--- | :--- | :--- | :--- |
| `bn-ft-watch-bcpack` (Partial·Low-Med) | watch.rs leaks grow locks 5->309 ms (1-3 FPS); 96% false-dirty scans; 1-px BC7 shift; 25-28k/s clzero traps. | NMT_PAGES=1 + Tracked::drop fix + larp #1587/#1576; bcpack 1-px fix, LUTs & pre-patch (pat-console-insn-prepatch). (*-50 to -250 ms/frame freezes; 2.45x BC7 decode; clean BC7 parity*) | `pat-watch-compaction`, `pat-wine-sysmmap-inline`, `pat-bcpack-bc7-shift`, `pat-bcpack-tables`, `trap-ro-wrap-silent-drop`, `hyp-destinations-bitmask`, `dead-upload-budget-24` |
| `bn-ft-metalvi-cbs` (Open·Medium) | ~1,500 CBs/frame + CPU texture byte hashing pins MetalVI at ~0.8 FPS (260-430 ms GPU). | Coalesce into 4-12 pass-grouped CBs/frame (under 2.0 s watchdog, nxnative #1788) w/o triggering DVFS clock-downs. Replace byte hashing w/ write-seq counters & zero-copy linear views. (*-200 to -350 ms frame time (5-15x potential lift on MetalVI)*) | `pat-watch-compaction`, `dead-cb-oversplit-4gb-cap` |
| `bn-ft-prep-mullion-deadlock` (Partial·Medium) | VIne prep 54.4 ms (from 103.2 ms) + 36-40 ms copy-backs; BetterXen #880 (3-step Wrapping record outside remap_lock, closing #879) merged; Rosetta 2 16 KiB MTLHeap (KK_WORKAROUND_8) & prep remain. | BetterXen #880 merged (Wrapping outside remap_lock); remaining: partition watch tables per pool, bound upload staging, & Rosetta 2 16 KiB MTLHeap (KK_WORKAROUND_8). (*-30 to -49 ms prep/copy-back; eliminates 8m unkillable ?E kernel hangs*) | `pat-depth-blit-readback`, `pat-residency-cliff`, `trap-mtlio-singleton`, `err-kk-wa8-rosetta-heap` |
| `bn-ft-ps5-mvk-kk` (Open·Medium-High) | 0 macOS PPSA38500 boot; >16 sampler AB (#227), prim-restart/mesh gaps, emu f16 (173 vs 87 ms), Rosetta 385 GiB VA hole. | Native f16 in MVK (AnyPS5-ARM #234: 2.0x) + #240 quad_perm broadcast; test >16-sampler / updateAfterBind on MVK vs KK. macOS 27 cross-arch + FEX skips Rosetta VA hole. (*2.0x f16 frame speed; bypasses MoltenVK descriptor/mesh/VA blockers*) | `pat-native-f16-mvk`, `pat-icb-indirect`, `trap-rosetta-va-hole`, `trap-pthread-stack` |

---

## 3. Darwin Traps, Compiler Errata & Guest Quirks

### 3A. 23 Darwin & Metal Runtime Traps

- **`trap-residency-queue`** [Critical·metal_runtime] **Kernel Wire/Unwire cliff (~13.7 GiB on 24 GB) & queue-attached MTLResidencySet** (M1-M6; macOS 15-27): 521k+ Wire/Unwire/8.9s (MVK #2890: 3.4x drop, 83% idle, 0.5-1.2s gap MacBox #58); iogpu.wired_limit_mb can't move ~13.7 GiB cliff; queue residency -6.3% FPS at 8.1 GiB. **Fix:** Clamp <=80-85% recMaxWorkingSetSize on 16 GB/Series X, per-CB useResidencySet: (<=32/CB) off remap locks, cut live textures.
- **`trap-autoreleasepool`** [Critical·metal_runtime] **Missing @autoreleasepool on .contents, read_texels & background PSO threads** (M1-M6; macOS 15-27): 617 MiB/86 s or 3.7 GB/30 m leaks on readback/PSO threads (~2 GB/min). **Fix:** Wrap .contents, MACBOX_TEXTURE_BACK=1, fence waiters, & PSO/reaper jobs in @autoreleasepool (nxnative #195/#2714).
- **`trap-madvise-darwin`** [High·darwin_vm] **Darwin mprotect(PROT_NONE) + madvise(MADV_FREE) frees 0 bytes (+ MADV_DONTNEED / F_NOCACHE nuance)** (M1-M6; macOS 15-27): Released anon pools stay 100% resident (1,024 MiB dirty) -> 16-24 GB OOMs; read-once streams bloat page cache. **Fix:** Use mach_vm_behavior_set / VM_DEALLOCATE or free-lists; never rely on Linux MADV_DONTNEED.
- **`trap-usb-archive`** [High·darwin_vm] **External USB SSD MTLBinaryArchive copies 3.5-5 GB into RAM** (M1-M6; macOS 15-27): NSDataReadingMappedIfSafe treats USB APFS drives as unsafe to mmap, copying 3.5-5 GB archives into Malloc Large RAM. **Fix:** Open local archives w/ NSDataReadingMappedAlways (nxnative #1817: 19.0 -> 12.2 GB RAM, 4.6 -> 3.0 s boot).
- **`trap-vertex-archive`** [High·metal_runtime] **Vertex-only pipelines poison MTLBinaryArchive shards permanently** (M1-M6; macOS 15-27): Adding a fragment-less render/mesh PSO succeeds, then serializeToURL: fails forever for that shard (MacBox #44). **Fix:** Filter fragment-less PSOs before archive insert; keep last-good shard & rotate new entries.
- **`trap-m3pro-depth-oom`** [High·metal_runtime] **M3 Pro (macOS 27.3) >=4096x4096 Depth clear throws OOM & macOS 27 <2^39 VA reserve** (M3,M4,M5,M6; 27): Clear-only pass on >=4096x4096 Depth32F throws OutOfMemory (nxnative #2306); 27 reserves ~24 GiB inside <2^39. **Fix:** Zero large Depth16/32F via row-band blits from 4 MiB zero buffer; support VAs crossing 2^39 (<2^40).
- **`trap-endresidency-unwire`** [High·metal_runtime] **endResidency does not unwire pages until a GPU command buffer executes** (M1-M6; macOS 15-27): endResidency leaves physical pages wired in IOGPU until a GPU CB executes (llama.cpp #25937), spiking RAM on arena teardown. **Fix:** Drain a lightweight GPU CB immediately after arena eviction or residency teardown.
- **`trap-mtlio-singleton`** [Critical·metal_runtime] **Multiple MTLIOCommandQueue instances silently deadlock IOGPU** (M1-M6; macOS 15-27): Recreating MTLIOCommandQueue on resets silently deadlocks Apple IOGPU: completion handlers never fire w/ zero error (ImmersiveMap, Nov 2026). **Fix:** Enforce strictly ONE process-lifetime singleton MTLIOCommandQueue per MTLDevice.
- **`trap-pthread-stack`** [High·darwin_vm] **Secondary macOS pthreads default to 512 KiB stack (shader compiler crash)** (M1-M6; macOS 15-27): Secondary pthreads default to 512 KiB stack, crashing deep SPIRV-Cross/NIR/DXIL CFG recursion (MoltenVK #2907). **Fix:** Standardize worker pthreads to 8-16 MiB virtual stacks (pthread_attr_setstacksize) & cap MTLCompilerService workers to 2-3 on 16 GB.
- **`trap-depth-mtlheap`** [High·metal_runtime] **Persistent Depth/Stencil textures in MTLHeap cause driver instability** (M1-M6; macOS 15-27): Persistent Depth/Stencil in MTLHeap causes driver instability & corruption (MoltenVK #2916). **Fix:** Use dedicated MTLDevice allocs for persistent Depth/Stencil & Memoryless for intra-pass depth.
- **`trap-hdr-pq-compositor`** [High·metal_runtime] **Raw HDR10 PQ 22 ms macOS compositor trap & Metal 4 ObjC double-init object leak** (M1-M6; macOS 15-27): Raw HDR10 PQ hits 22 ms compositor (vs 6-8 ms); ObjC double-init after new in Metal 4 leaks millions of objects (Mesa !43640). **Fix:** Blit HDR10 PQ + UI -> linear FP16 BT.2020 EDR (MVK_HDR_LINEAR=1); audit Metal 4 ObjC wrappers for single alloc/init.
- **`trap-rosetta-va-hole`** [High·darwin_vm] **Rosetta 2 385 GiB unmappable VA hole & macOS 26 8 GB __PAGEZERO collision** (M1-M6; 26,27): Rosetta 2 reserves ~385 GiB (0xFC0000000-0x6FFFFFFFFF), crashing MAP_FIXED console allocs (shadPS4 #4157); 26 dyld at 6 GiB breaks 8 GB __PAGEZERO (mach9 9e13d792). **Fix:** Target native ARM64 (27 cross-architecture-support: 4 KiB + <4 GiB VA + HW TSO, or AOT+FEX); keep __PAGEZERO 26 compatible.
- **`trap-archive-key-collision`** [High·metal_runtime] **GPU-name-only MTLBinaryArchive key collision across builds/flags (BareMetalVI #1002)** (M1-M6; macOS 15-27): GPU-name-only archive keys collide across shader variants/flags (BareMetalVI #1002). **Fix:** Key archives by GPU + macOS/Metal + option hash; MACBOX_METAL_ARCHIVE_READ_ONLY=1 (#86) in A/B.
- **`trap-rosetta-smc-dczva`** [Critical·silicon_uarch] **No Rosetta 2 runtime SMC patching & no unconditional ARM64 dc zva for 64-byte clzero** (M1-M6; macOS 15-27): Runtime SMC under Rosetta 2 crashes/stales JIT; 64B clzero -> ARM64 dc zva zeroes 128B, corrupting adjacent 64B. **Fix:** Pre-patch at PE load; lower clzero to two NEON stp qScratch stores; call sys_icache_invalidate(addr, len) after mprotect(RW->RX) or pthread_jit_write_protect_np(1) on every ARM64 thunk/detour/TLS stub (larp 3112ac5a/d4b14178).
- **`trap-cacheline-128`** [Medium·silicon_uarch] **128-byte L2 cache line vs x86 align(64) false sharing** (M1-M6; macOS 15-27): L2 cache lines are 128 bytes vs x86 64 bytes; align(64) atomic stripes false-share over pairs. **Fix:** Pad contended atomic stripes & per-thread slots w/ align(128).
- **`trap-mtl4-unretained`** [Critical·metal_runtime] **MTL4CommandBuffer unretained resource references & bare gpuAddress page faults** (M1-M6; 26,27): MTL4CommandBuffer does NOT retain bound resources; bare gpuAddress faults unless explicitly resident. **Fix:** Track per-CB lifetimes w/ MTLResidencySet / completion fences before freeing host objects.
- **`trap-archive-usage-lmdb`** [Critical·metal_runtime] **Metal archiveUsage.db 1 MB LMDB map fills permanently (MDB_MAP_FULL)** (M1-M6; macOS 15-27): Metal's internal archiveUsage.db uses a fixed 1 MB LMDB map that Metal never trims; once full, Metal logs MDB_MAP_FULL on every write across all future runs. **Fix:** Delete archiveUsage.db on startup when >768 KB and no other process holds the cache folder.
- **`trap-metalfx-first-frame`** [Critical·metal_runtime] **MTLFXTemporalScaler compiles kernels on first encoded frame (up to 134 s stall)** (M1-M6; macOS 15-27): MTLFXTemporalScaler compiles its kernels on the first encoded frame (not at creation), stalling the queue thread from fractions of a second up to 134 s under memory pressure. **Fix:** Construct and warm 1 dummy frame on a dedicated background thread/queue (WMTFXTemporalScalerInfo.warm) while upscaling with MetalFX Spatial (ms creation) until ready.
- **`trap-libcpp-atomic-wait`** [High·darwin_vm] **libc++ std::atomic::wait burns 10-20% encoding thread in QPC/mach_continuous_time** (M1-M6; macOS 15-27): libc++ std::atomic::wait calls high_resolution_clock (mach_continuous_time / Wine QueryPerformanceCounter syscall) before checking the atomic value, burning 10-20% of the encoding thread (9.2-14.7% __wine_syscall_dispatcher + 1.6-5.3% mach_continuous_time). **Fix:** Guard with if (val.load(order) == old) val.wait(old, order) (wait_while).
- **`trap-ro-wrap-silent-drop`** [Critical·metal_runtime] **bytesNoCopy silently drops GPU writes to pages that were read-only at wrap time** (M1-M6; macOS 15-27): Metal maps bytesNoCopy pages with their protection at wrap time and silently drops GPU writes to pages that were read-only when wrapped, returning zero error (M2 Pro native; lifting permissions before wrap raced guards 4/4,096 times). **Fix:** Wrap a read-write mach_vm_remap(..., copy=FALSE) alias (VICTORY_METAL_WRITABLE_ALIAS=1), leaving guest guard protections intact.
- **`trap-wine-qos-eperm-spin`** [High·darwin_vm] **Wine QoS EPERM, MTLSharedEvent premature wake spin & ARM64 silent div-by-zero** (M1-M6; macOS 15-27): (a) pthread_set_qos_class_self_np returns EPERM inside Wine threads; (b) MTLSharedEvent wakes before completedHandler sets completion word, spinning 7M calls/5 s (34/35 ms/frame on 1 core); (c) ARM64 integer div-by-zero silently returns 0 instead of x86 #DE, masking uninitialized SIMD width. **Fix:** (a) Core class follows Mach priority (SetThreadPriority(THREAD_PRIORITY_HIGHEST), strictly <= P-cores); (b) add 30 us backoff on completion spin; (c) assert non-zero divisors.
- **`trap-hold-release-heap-blowup`** [High·metal_runtime] **HOLD_RELEASE=1 on MTLHeap textures blows heaps 160->590 & stalls submit 400-550 ms** (M1-M6; macOS 15-27): Deferring release (HOLD_RELEASE=1) on MTLHeap-backed textures prevents heap space reuse, blowing texture heaps from 160 -> 590 in 6 min, and draining inside submit causes 400-550 ms hitches. **Fix:** Hold ONLY non-heap wraps ([res heap] == nil) and drain on a dedicated serial GCD queue inside @autoreleasepool.
- **`trap-metal-profiling-distortion`** [Medium·metal_runtime] **Per-encoder GPU timestamps inflate 40 us gaps & .gputrace balloons to 19 GB** (M1-M6; macOS 15-27): Per-encoder GPU timestamp sampling (VICTORY_METAL_GPU_TIMES) inflates real ~40 us encoder gaps (97k/15 s in Instruments) to 0.07-0.2 ms; GP_MAX=128 silently drops top hotspots (raise to 4096); full-frame .gputrace balloons to ~19 GB and crashes 32 GB Macs. **Fix:** Use Instruments Metal System Trace or metalperftrace without per-encoder timestamp overhead.

### 3B. 20 Apple Metal / RDNA2 Compiler Errata

| ID | Code | Scope | Bug | Workaround |
| :--- | :--- | :--- | :--- | :--- |
| `err-kk-wa3-ballot` | `KK_WORKAROUND_3 (FB20113490)` | M1-M6 (15.4,26.x) | simd_ballot(true)/quad_any/quad_all inside divergent blocks returns all active threads (fixed 27). | Use simd_or(1u << simd_lane_id) or hoist ballots out of divergent branches (MacBox #31). |
| `err-kk-wa11-compiler-mt` | `KK_WORKAROUND_11 (FB22683138) + MSC MT` | M1-M6 (26.5,27) | Multiple MTL4Compiler instances or multi-threaded IRCompilerAllocCompileAndLink calls corrupt heap. | Share 1 MTL4Compiler per MTLDevice; serialize MSC calls w/ mutex or isolate in worker processes. |
| `err-kk-wa18-coherent` | `KK_WORKAROUND_18 (mach9 #116)` | M3,M4,M5 (26,27.2.1) | Fragments read stale 0 from coherent buffer despite seq_cst device+texture fence (34/4.91M draws). | Add dependent device load + never-taken duplicate barrier after fence (0/1.04M fails). |
| `err-kk-wa19-spill` | `KK_WORKAROUND_19 (FB25516856)` | M1,M2 (26,27) | High-reg indirect compute on M1/M2 spills to threadgroup memory where offset >0 reads 0. | Add dummy 16B [[threadgroup(0)]] arg w/ dead read/write to suppress TG spill. |
| `err-kk-wa2-while-true` | `KK_WORKAROUND_2 (FB21065475)` | M5 (27) | while(true) w/ loop-invariant break hangs/crashes MSL compiler (re-enabled M5 27). | Emit for (uint64_t i = 0; i < UINT64_MAX; ++i) vs while(true). |
| `err-kk-wa6-15-coherent` | `KK_WORKAROUND_6 & 15` | M1-M6 (26,27) | 26 breaks TG coherence w/o coherent; 27 miscompiles volatile + coherent together. | Gate by OS: emit coherent on 26, volatile-only on 27. |
| `err-kk-wa8-rosetta-heap` | `KK_WORKAROUND_8 (FB22579201)` | M1-M6 (26.4,26.5,27) | Under Rosetta 2, MTLHeap.size aligns 4 KiB while currentAllocatedSize aligns 16 KiB. | Round all MTLHeap sizes up to 16 KiB multiples under Rosetta 2. |
| `err-kk-wa13-14-oob-nan` | `KK_WORKAROUND_13 & 14 (FB23291220)` | M1-M6 (26.5,27) | Metal 4 OOB bounds fail on 16-bit index buffers (WA13); relaxed pragma folds NaN * 0 -> 0 (WA14). | Pad/validate 16-bit index buffers manually; force safe FP pragma when NaN matters. |
| `err-kk-wa16-d16-clear` | `KK_WORKAROUND_16 & D16 Clear Bug` | M1,M2,M3,M4,M5 (26,27) | M5 clamps OOB LOD vs (0,0,0,1) (WA16); D16 clear 0.5 stores 32767 vs shader 32768. | Clamp/mask OOB LOD reads on M5; snap D16 clear values w/ quarter-unit margin. |
| `err-frag-64bit-spinlock` | `Fragment 64-Bit Atomic Spin-Lock (mach9 #91)` | M1 (macOS 15-27) | 4,096-word spin-lock tables deadlock M1 fragment shaders (2.1M-8.3M timed-out lanes). | Use >=2^20 words (4 MiB) or 2-pass 32-bit min/max on M1; HW ulong min/max on M2+. |
| `err-int-rt-clear` | `Integer RT Float Clears (MacBox fix/MB-035)` | M1-M6 (macOS 15-27) | Metal full-clear turns +inf->0 on UINT32, -1->0xffffffff, +inf->0x80000000 on SINT32 (DoF blocks). | Apply D3D11.3 5.2.3.1 conversion before clear (+inf->0xffffffff UINT32, NaN->0) on all paths (85/85 tests). |
| `err-scalar-robust-buffer` | `Scalar robustBufferAccess (mach9 #62) + Xcode 27 .metallib` | M1-M6 (26,27) | Scalar SSBO bounds checks bloat MSL 4-10x (2.1-11.9x slower); Xcode 27 .metallib fails on 26. | Emit 1 overflow-safe check per packed_float4 (4.4x faster); set MACOSX_DEPLOYMENT_TARGET=15.0. |
| `err-indirect-mesh-clamp` | `Indirect Mesh Clamp (n,0,0) & Masked-Store Immediate Patching (MacBox #66/#77)` | M3,M4,M5,M6 (26,27) | Dropping (n,0,0) mesh records causes black near-camera sand (M4 Max/M5 Pro); raw scans overwrite vextracti128. | Preserve (n,0,0)->(n,1,1) records (#66); decode true insn boundaries before patching (#77). |
| `err-msl-extract-bits-ub` | `MSL extract_bits UB (offset + bits > 32)` | M1-M6 (macOS 15-27) | MSL extract_bits(val, off, bits) is UB when off + bits > 32 (corrupts upper bits). | Clamp bits = min(bits, 32u - off) when off < 32, return 0 when off >= 32 (BFE_NATIVE). |
| `err-apple7-10-ftz-subnormal` | `Apple7-10 (M1-M5) FP32 FTZ Exponent Guard` | M1,M2,M3,M4,M5 (macOS 15-27) | M1-M5 (Apple7-10) lack full FP32 denormal parity, breaking naive bit-level non-zero/FTZ checks. | Test ((bits & 0x7F800000u) != 0u) && ((bits & 0x7F800000u) != 0x7F800000u) for LEGACY_NEUTRAL (excludes both exp==0 & Inf/NaN 0xFF so 0*Inf!=NaN) and ((as_type<uint>(x) & 0x7F800000u) != 0u) for MINMAX_NONZERO. |
| `err-loop-header-barrier` | `Post-Dominator Loop-Header Barrier Deadlock (branch_regions)` | M1-M6 (macOS 15-27) | Naive post-dominator barrier placement sinks barriers into divergent loop headers (2.0 s GPU watchdog). | Use structured branch_regions uniformity so barriers never enter non-uniform loop headers. |
| `err-vinterp-p2-f16` | `VOP3 omod / clamp / opsel dst-high on f16 Interpolation` | M1-M6 (macOS 15-27) | Writing v_interp_p2_f16 (or VOP3 16-bit results) without honoring op_sel[3] high-half destination drops the packed f16 V-coordinate / edge-fade alpha, rendering smoke, fire, blood, and vortices as full-opacity rectangles. | Apply omod + clamp + single f16 rounding (Darner VIctory e29391f / Gimzzy 3.0.0 default-on LARP_INTERP_HIGH_HALF=1 in defaults.rs, half_into) and insert into low/high 16-bit lane via (old & 0xFFFF) | ((x & 0xFFFF) << 16). |
| `err-made-partial-one-round-f64` | `16-bit partial() Writes, Empty-EXEC, one_round Uniformity & No Metal FP64` | M1-M6 (macOS 15-27) | 16-bit partial() clobbers sibling half under empty EXEC; one_round breaks divergent loop exits; no Metal fp64. | Preserve inactive 16-bit halves, skip one_round uniformity on divergent exits, emulate/reject ActiveF64. |
| `err-split-join-descriptor` | `Per-Lane Descriptor Join on SIMD32 / Multi-Wave (larp #1118/#1347)` | M1-M6 (macOS 15-27) | Scalar descriptors reloaded inside per-lane skips (s_cbranch_execz/vccz) & joined afterward differ across lanes; widening skips deadlocks s_barrier in multi-wave (>32 threads on SIMD32). | Widen skips only in single-wave (<=32 threads); on Wave64-on-Wave32 (M1-M6) or multi-wave, mark joined handles NonUniformResourceIndex so DXIL->MSC/SPIR-V never hoists wave-uniform. |
| `err-typed-uint-null-views` | `Strict Typed UINT Texture/Atomic & Null UAV Channel Class (larp #1293/#819)` | M1-M6 (macOS 15-27) | Float textureLoad on R32/R16/R8_UINT, raw atomics on typed R32_UINT/SINT buffers, or R32_UINT nulls for float/raw UAVs corrupt light/shadow bitmasks or fault on Metal/KK/MVK. | Emit uint loads for int-only consumers (keep v_bfi_b32/v_and_or_b32/v_permlane16 type-neutral so float sign-bit hacks stay float), branch typed vs raw atomics by stride/type tag, match null UAVs to raw/R32_FLOAT/R32_UINT. |

### 3C. 9 Xbox 1.0.2.1 Clean-Room Guest Quirks

| ID | Symbol | Symptom | Clean-Room Fix |
| :--- | :--- | :--- | :--- |
| `guest-range-allocator` | `16-bit range allocator (hooks.rs / xmem #466)` | Worker threads race on 16-bit range allocator & wrap on -1 sentinel OOB. | Protect range allocator state w/ synchronization & guard -1 sentinel returns before indexing (larp hooks.rs / VIctory-xmem #466). |
| `guest-unheld-instance-probe` | `Unbounded instance-map finish probe (heap_events.rs)` | Unbounded instance-map finish-probe spin loop when GPU fences lag CPU polling. | Drive & bound instance-map probe completion deterministically from tracked GPU fence events (larp heap_events.rs). |
| `guest-audio-mix-lock-leak` | `Audio output init failure mixer-lock leak (hooks.rs)` | Failed audio output init returns holding mixer lock -> ~15 s crash. | Release the mixer mutex cleanly on failed audio output init paths or fall back to a silent null output endpoint (larp hooks.rs). |
| `guest-bvh-formats` | `BVH Format 53 / Format 16 / 0xC0 TLAS / SHIFT_STRUCTURE (0x80) / PrebuildInfo (rt.rs)` | Format 53 bit-15 stride corrupts bounds, Format 16 has 32B header, TLAS needs 0xC0 mask, PrebuildInfo <256B under-allocates Metal AS scratch, & unvalidated SHIFT_STRUCTURE (0x80) AS-slots fault on indirect shadow-ray traces. | Mask bit-15 on Format 53, decode Format 16 32B header, mask TLAS 0xC0, clamp scratch .max(256), & validate SHIFT_STRUCTURE (0x80) AS-slot before indirect shadow-ray traces (larp rt.rs). |
| `guest-affinity-masks` | `Hardcoded SetThreadGroupAffinity masks (placement.rs)` | Pins 5 recording threads to cores 8..12 & video to 1 core, breaking E/P-core scheduling. | Intercept SetThreadGroupAffinity & replace console core-bitmask pinning w/ Darwin QOS_CLASS_USER_INITIATED (<= P-core count) & QOS_CLASS_UTILITY (larp placement.rs + cpus.rs). |
| `guest-hdr-plane-order` | `HDR swapchain plane presentation order (planes.rs)` | HDR mode may submit UI overlay plane before HDR10 PQ scene plane. | Select base scene plane via HDR10 PQ colour_space == 12 instead of plane index 0 (larp #1146) before single-pass PQ + premultiplied UI -> linear FP16 BT.2020 EDR blit. |
| `guest-placed-view-padding` | `descriptor.rs normalize_placed_desc + #939` | Stack garbage in placed SRV/UAV padding (res words 1&13, SRV word 3, union tail preserving word 8 ResourceMinLODClamp on Texture1DArray SRV, words 12..16) mints ~4k fake shapes/s (16.7 GB leak/70m, 2x frame time). | Zero padding before shape keying, cap ownerless FIFO (1<<20), AND ALWAYS force-remake descriptor slot on placed SRV/UAV create (larp #939) or re-placed textures sharing shape render black squares. |
| `guest-recset-16bit-overflow` | `16-bit record-set capacity wrap (recguard.rs)` | Record-set container (0x30 header) stores grown capacity in a 16-bit field (u16), wrapping past 0xffe0 (~1,365 non-deduplicated type-0x1a 48B records) to 0x00e0 and corrupting 64 KiB below its buffer. | Compact oldest dead/stale records down to <= 0x8000 bytes before pushing once live + new bytes exceed 0xff00 (Gimzzy 3.0.0 default-on LARP_RECSET_GUARD=1 in defaults.rs, recguard.rs). |
| `guest-heapl-page-churn` | `Small-block CPU allocator (heap L) per-frame physical page unmap/remap churn (heapkeep.rs)` | Title unmaps and remaps ~1,765-1,781 64 KiB physical pages/sec every frame via XMemMapPhysicalPagesScatter, burning 1.0-1.7 ms/frame under xmem locks and stressing Mach VM / wineserver. | Retain empty heap-L physical pages mapped across frames (title never reads uninitialized recycled contents; Gimzzy 3.0.0 opt-in LARP_HEAPL_KEEP). |

---

## 4. Apple7 (M1) -> Apple11 (M6) Silicon Limits

| ID | Feature | M1 | M2 | M3/M4 | M5 | M6 | Impact |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `lim-64bit-atomics` | **64-Bit Atomics (buffers & RG32Uint)** | SW only | HW ulong min/max | Full HW | Full HW | Full HW | M2 runs 64-bit culling/visibility min/max natively on macOS; M1 needs >=2^20 lock table or 2-pass 32-bit. |
| `lim-forward-progress` | **Compute Forward Progress Guarantee** | No | No | No | No | YES | Never use cross-workgroup GPU busy-wait/spinlocks on M1-M5; safe natively on M6 (Apple11). |
| `lim-fp32-denorm-inf-nan` | **FP32 Denormals & Vertex INF/NaN** | No | No | No | No | YES | M6 achieves full IEEE-754 RDNA2 parity; M1-M5 require explicit ftz/NaN guards. |
| `lim-mesh-threadgroups` | **Max Mesh Shader Threadgroups / Grid** | 1,024 | 1,024 | 1,048,575 | 4,194,303 | 4,194,303 | Official Apple7/8 limit is 1,024 groups; however on M1 Max / macOS 27.3 the emulated indirect mesh path executed a single merged 4,600-group draw in 0.66 ms (ForjaVI #14) — verify target macOS/chip behavior. |
| `lim-indirect-mesh-icb` | **Indirect Mesh Draws & ICB Mesh** | Driver emu | Driver emu | HW Native | HW Native | HW Native | Apple7/8 lack HW indirect mesh args; Metal driver emulates each indirect mesh draw at ~4.3-4.55 us fixed GPU cost (4,600 empty draws = 19.65 ms on M1 Max, ForjaVI #14). |
| `lim-samplers-ab-stage` | **Max Samplers in Argument Buffer / Stage** | 996 | 996 | 500,000 | 500,000 | 500,000 | Direct slot cap is 16 (incl. constexpr MSL samplers) on all chips; deduplicate AB samplers <=996 on M1/M2. |
| `lim-query-tex-lod` | **Query Texture LOD (image_get_lod)** | Check prop | HW Native | HW Native | HW Native | HW Native | Unlocks 65/87 refused SM 6.6 heap pixel shaders in BetterXen #878. |
| `lim-sampler-minmax-bias` | **Sampler Min/Max Reduction & LOD Bias** | Shader emu | Shader emu | Shader emu | HW Native | HW Native | M5/M6 natively accelerate D3D12 Hi-Z min/max samplers and MipLODBias. |
| `lim-depth-bounds-vertex-pull` | **Depth Bounds Test & Pre-Raster Vertex Pull** | No | No | No | HW Native | HW Native | Native D3D12 OMSetDepthBounds & GetAttributeAtVertex on M5/M6. |
| `lim-universal-compression` | **Universal Texture Compression (Compute)** | RT only | RT only | RT only | RT + Compute | RT + Compute | M1-M4 lose lossless compression if shaderWrite is set on RTs; M5/M6 compress compute writes too. |
| `lim-msaa-tex2d-imageblock` | **Max MSAA / 2D Texture / Imageblock** | 4x / 16K / 128K | 4x / 16K / 128K | 4x / 16K / 256K | 8x / 32K / 256K | 8x / 32K / 256K | Reject 8x MSAA PSOs before compile on M1-M4 (Mullion #34); M3+ doubles tile imageblock. |
| `lim-max-residency-sets` | **Max Residency Sets per Queue or CB** | 32 | 32 | 32 | 32 | 32 | Hard ceiling when designing per-CB useResidencySet: partitioning. |
| `lim-render-encoder-barrier-rtmesh` | **Render Encoder Barrier & RT+Mesh Mix** | Forbidden | Forbidden | Forbidden | Forbidden | Forbidden | No fragment/tile/RT barrier inside MTLRenderCommandEncoder (use pass break or [[color(n)]]); no RT function pointers in mesh pipelines. |

---

## 5. Verified Dead Ends (30)

- **`dead-clean-block-twin-fast` Blanket clean-table block reuse & untargeted TWIN_FAST (chip-dependent)** (BareMetalVI #999 (M5 Max) vs #1000 (M1 Max)): 0 hits on clean-block reuse; TWIN_FAST=1 hurt M5 Max -18% (10.64->8.77 FPS) while lifting GPU-bound M1 Max +13% (4.35->4.91). **Lesson:** Gate CPU/GPU tradeoffs by chip/bottleneck profile & verify cache hit rates. Instead see: `pat-watch-compaction`, `pat-depth-blit-readback`
- **`dead-upload-budget-24` UPLOAD_BUDGET_MB=24 combined with NMT_PAGES=1** (ForjaVI (M2 Pro 32 GB)): Dropped FPS to 7.6 (3% <5 FPS), slowed loading, & corrupted textures. **Lesson:** Fix write-watch contention vs arbitrarily throttling uploads. Instead see: `pat-watch-compaction`, `pat-bcpack-tables`
- **`dead-high-priority-oversub` VICTORY_METAL_HIGH_PRIORITY=2 (promoting texture pool threads above P-cores)** (ForjaVI (M2 Pro, 6 P-cores)): Regressed median FPS (9.9->9.45) & spiked <5 FPS 0%->11% (10 high-prio threads on 6 P-cores). **Lesson:** Keep high-priority threads <= P-cores; leave detile/BCPack/audio on QOS_CLASS_UTILITY. Instead see: `pat-pe-core-qos-affinity`, `pat-mach-audio-xma`
- **`dead-serial-compute-blanket` Unguarded MACBOX_METAL_SERIAL_COMPUTE=0** (MacBox #39 (M5) & ForjaVI (M2 Pro)): All-white frames on M5 (dropped auto-exposure barrier) & M2 Pro 8.8->7.1 FPS (26% <5 FPS). **Lesson:** Only overlap proven non-dependent dispatches; keep implicit exposure ordering. Instead see: `pat-serial-compute-direct`, `hyp-shader-micro-levers`
- **`dead-naive-mip-drop` Naive top-mip dropping on mutable textures** (MacBox #20 (closed by maintainer)): Saved 2.86 GiB (17.43->14.57 GiB), but later writes mutated omitted mips w/o refreshing views. **Lesson:** Only mip-drop immutable textures or use startup engine band stepping. Instead see: `hyp-band-step`, `pat-residency-cliff`
- **`dead-discrete-pc-uma-port` Blindly porting discrete-GPU VRAM tricks to Apple Silicon UMA** (foxhound #586 (+22% PC) & VIctory-xmem #408): foxhound #586 worsened p95 (86->105-111 ms); xmem #408 raised CPU planning time. **Lesson:** Benchmark on real Apple UMA reporting p95/p99 & CPU+GPU totals. Instead see: `pat-residency-cliff`, `hyp-tiled-poolheap-alias`
- **`dead-skip-compute-async-residency` Skipping compute PSOs on cold cache & ASYNC_RESIDENCY** (MacBox #47 (M5 24 GB) & ForjaVI): Skipping compute PSOs corrupted DoF/foliage; ASYNC_RESIDENCY caused title exits. **Lesson:** Always wait on compute PSOs (MACBOX_COMPUTE_BUDGET_MS=3000) & manage residency synchronously. Instead see: `pat-evict-offlock-reaper`, `pat-residency-cliff`, `hyp-pso-warm-cullfirst`
- **`dead-linear-rt-aliasing` Replacing tiled Metal render targets with linear pool views (BAREMETAL_TARGETS_IN_TITLE=1)** (BareMetalVI #993 (240s A/B)): Median FPS collapsed 4.0->1.5 (world entry 109->149 s) for only ~300 MiB saved. **Lesson:** Keep native tiled RTs for TBDR compression; use tiled MTLHeapTypePlacement aliasing. Instead see: `pat-minimal-tex-usage`, `hyp-tiled-poolheap-alias`
- **`dead-cb-oversplit-4gb-cap` Over-splitting command buffers (PASSES_PER_BUFFER=8) & tight 4 GB texture cap on 24 GB** (BareMetalVI #1000 (M1 Max 32 GB) & #993 (M5 Pro 24 GB)): 57->92 CBs clocked M1 Max GPU down 1,050->780 MHz (4.35->2.83 FPS); 4 GB cap thrashed M5 Pro (11.1->16.7 FPS removed). **Lesson:** Feed GPU w/ fewer, larger CBs & log GPU MHz alongside FPS. Instead see: `bn-shared-metal4-cbs-indirect`, `bn-ft-metalvi-cbs`, `hyp-mtl4-allocator-fillclose`
- **`dead-dense-icb-4gb-arena` >4 GiB zero-copy arena views, blind external GC & dense ICBs (>25-42% active)** (Bloodborne 0.5.5, shadPS4 #4877, MoltenVK #2898 / mach9 #61): >4 GiB zero-copy views froze macOS; shadPS4 GC scanned ineligible assets freeing 0 B; ICB loses vs direct draws >25-42% active. **Lesson:** Use bounded copies >4 GiB, skip ineligible GC entries, gate ICB to sparse batches. Instead see: `pat-icb-indirect`, `hyp-root-indexed-residency`
- **`dead-heldwork-texback-pair` Combining aggressive held-work polling/trap rewrites (#40) with MACBOX_TEXTURE_BACK=1 blindly** (MacBox GDK #40 (M5 Max 48 GB, Dec 4)): Each works alone (13-16 FPS), but combined halved FPS (9-14->5-8) or hit 0.2-0.4 FPS (3-6 s GPU gaps). **Lesson:** Regression-test fence/readback & early-wake/trap-rewrite pairs together. Instead see: `pat-depth-blit-readback`
- **`dead-pc-vram-scaffolding` Copying discrete-PC VRAM/PCIe scaffolding (shadow.rs, 80% spillover, 256 MiB sparse, 256 GB caches, dynamic stream shrink, LARP_COPY_SCATTER, SPARES_ROOM=64)** (gamingwithhomie/larp UMA architecture audit): Shadowing/staging/80% spillover/LARP_COPY_SCATTER (host/scatter.rs) dup DRAM into ~13.7 GiB cliff; SPARES_ROOM=64 wastes 4 GiB heaps; stream shrink -> 10k+ retries/frame. **Lesson:** MTLStorageModeShared <4 GiB, tiled MTLHeaps (1-2 spares) + band step, <=8 GiB F_NOCACHE caches. Instead see: `pat-residency-cliff`, `hyp-band-step`, `hyp-destinations-bitmask`
- **`dead-8-rec-threads-madvise` Scaling recording threads 5 -> 8 on 4-6 P-core Macs or porting DiscardVirtualMemory to madvise(MADV_FREE)** (ForjaVI & nxnative Darwin tests vs larp subrender.rs/streamed.rs): 8 threads oversubscribe 4-6 P-core Macs; mprotect(PROT_NONE)+madvise(MADV_FREE) frees 0 B on Darwin. **Lesson:** Cap recording <= P-cores; reclaim CPU pages via 16 KiB mmap(PROT_NONE, MAP_FIXED). Instead see: `pat-pe-core-qos-affinity`, `trap-madvise-darwin`
- **`dead-unthrottled-span-prune` Unthrottled per-refresh span pruning (SPAN_PRUNE=1)** (BareMetalVI #1005): Adds ~137 ms CPU/frame once tracked spans exceed IDLE_SPANS by rescanning every refresh. **Lesson:** Rate-limit or bucket-index span pruning incrementally. Instead see: `hyp-destinations-bitmask`, `pat-watch-compaction`
- **`dead-blind-eviction-quotas` Blind eviction quotas counting non-evictable or subsumed live entries** (BareMetalVI #8 & MacBox #84): COLD_HEAP_EVICT killed live bindless textures; budget.live counted RTs/depth; MacBox #84 burned quota on subsumed spans (~1 GB cold). Fixed in #87 filtering live/pinned spans before max_evict. **Lesson:** Gate eviction on read marks; exclude RTs/depth & subsumed spans. Instead see: `pat-evict-offlock-reaper`, `hyp-root-indexed-residency`
- **`dead-legacy-finite` Unchecked LEGACY_FINITE / forcing finite-only FP math globally** (gamingwithhomie/larp (levers.rs audit)): Global finite-only math breaks shaders relying on NaN/Inf propagation in lighting/tonemapping. **Lesson:** Use guarded LEGACY_NEUTRAL / MINMAX_NONZERO or per-MRT colour-guard clamping. Instead see: `hyp-shader-micro-levers`, `hyp-fnconst-colour-guard`
- **`dead-tile-balance-cap` Arbitrary tile/work-balance cap on compute & render scheduling** (gamingwithhomie/larp scheduling audit): Artificial tile/work-balance caps starve active passes & add jitter w/o lowering peak GPU ms. **Lesson:** Use P/E-core QoS budgeting & frame-leased allocators instead. Instead see: `pat-pe-core-qos-affinity`, `hyp-mtl4-allocator-fillclose`
- **`dead-dstorage-same-hash` Skipping DirectStorage / BCPack requests solely on matching source hash** (gamingwithhomie/larp (dstorage/store.rs audit)): Skipping uploads on matching source hash alone leaves stale/mismatched destination mips/views. **Lesson:** Key caches on decoder version + full destination descriptor/mip identity. Instead see: `pat-bcpack-bc7-shift`, `hyp-destinations-bitmask`
- **`dead-clamp-mesh-65535` Blindly clamping indirect mesh dispatches to 65,535 or dropping (n,0,0) records** (MacBox #66 & Apple Feature Tables): Dropping (n,0,0) creates black sand (M4 Max/M5 Pro); 65,535 exceeds M1/M2 1,024-group mesh cap. **Lesson:** Use indirect.rs::guard() preserving (n,0,0)->(n,1,1) & split >1,024 M1/M2 grids. Instead see: `hyp-indirect-watchdog-clamp`, `err-indirect-mesh-clamp`, `lim-mesh-threadgroups`
- **`dead-quad-targetset-prewarm` Exhaustive Cartesian quad / render-target-set prewarming (6,924 redundant PSOs)** (gamingwithhomie/larp (pipeline/make.rs)): Cartesian quad/target-set prewarm bloats to 6,924 PSOs, wasting GBs RAM & startup minutes. **Lesson:** Deduplicate exact quad keys (~451) + prewarm-drop/skip-on-disk. Instead see: `hyp-pso-warm-cullfirst`
- **`dead-watchdog-kill` Disabling or killing the title/GPU hang watchdog instead of fixing blocking locks** (BetterXen #879 & BareMetalVI lock audits): Disabling hang watchdogs turns lock stalls into silent unkillable ?E kernel freezes. **Lesson:** Fix lock ordering (drop remap_lock before D3D12) & clamp corrupt indirect counts. Instead see: `bn-ft-prep-mullion-deadlock`, `bn-native-title-lock`, `hyp-indirect-watchdog-clamp`
- **`dead-console-bvh-rehydrate` Rehydrating/caching raw console-layout BVH blobs across frames without invalidation** (gamingwithhomie/larp (rt.rs) & MacBox #71): Reusing raw console BVH blobs breaks AS pointers -> night RT green tint or faults. **Lesson:** Decode Format 16/53, batched Metal AS compaction + xmem #429 invalidation, missed_va. Instead see: `hyp-xbox-bvh-hwrt`, `guest-bvh-formats`, `pat-rt-descriptor-remirror`
- **`dead-lazy-physical-sections` Lazy physical-section residency & 64 MiB chunk splitting** (MacBox #58/#94 (filiph07, M4 Pro 24 GB)): Lazy physical sections & 64 MiB chunking failed: 63/63 chunks of 3,977 MiB mapped a page in 60 s. **Lesson:** Do not split physical sections lazily; cut 5.6 GB live textures/RTs or step bands. Instead see: `hyp-band-step`, `hyp-tiled-poolheap-alias`
- **`dead-float-emu-plain-m1` Blanket FLOAT_EMU=plain stripping denormals, signed-zero & sin/cos on M1** (ForjaVI #13 (Animacustoms, M1 Max 32 GB)): VICTORY_FLOAT_EMU=plain (denormal, signed-zero, sin/cos) gave 0% gain (13.17 vs 13.20 FPS) as Metal folds them; only v_mul_legacy_f32 (+5%) mattered. **Lesson:** Target v_mul_legacy_f32 specifically rather than blanket-stripping float ops. Instead see: `hyp-shader-micro-levers`
- **`dead-present-thread-memwalk` Synchronous working-set/memory-footprint walk on present thread (250 ms)** (larp #1000 (overlay/perf.rs) + Apple task_info docs): Querying PrivateWorkingSetSize (Wine HUDs) or task_info(TASK_VM_INFO)/mach_vm_region on present every 250 ms stalls present for ms at 20-30 GB -> 3-4 Hz judder. **Lesson:** Sample memory on 1 Hz QOS_CLASS_UTILITY background thread; read relaxed AtomicU64 on present. Instead see: `pat-pe-core-qos-affinity`
- **`dead-dedicated-tex-vs-heap` Dedicated allocation per streamed texture instead of 32 MiB heaps (+ staging/wrap-churn tuning)** (MacBox #58 (filiph07, M4 Pro 24 GB)): Saved 0.4 GiB but caused ~2,400 residency adds/5 s, spiked GPU idle 35 -> 129 ms/frame, and dropped FPS 15.2 -> 9.0; enlarging staging budget (16/64/128 MiB) was noise and wrap residency churn (~110 MiB/5 s) correlated weakly (r = 0.22). **Lesson:** Keep texture heaps and cut total resident bytes (texture/RT heaps); do not chase wrap churn or staging size. Instead see: `pat-residency-cliff`, `hyp-band-step`, `hyp-tiled-poolheap-alias`
- **`dead-display-sync-off` CAMetalLayer.displaySyncEnabled = NO (VICTORY_METAL_DISPLAY_SYNC=0)** (ForjaVI (M5 Pro 24 GB, 165 Hz)): Crashed median FPS 25.1 -> 14.8 and caused title crashes. **Lesson:** Keep displaySyncEnabled = YES and use a 120 Hz ProMotion presentation link. Instead see: `pat-retina-metalfx`, `pat-hdr-edr-compose`
- **`dead-global-fragment-fence` Global waitForFence:beforeStages:MTLRenderStageFragment, barrier-state wait & pointer-eq pass merge** (ForjaVI #13 (Animacustoms, M1 Max 32 GB)): Global fragment fence triggers OutOfMemory -> PageFault -> black screen in ~1 min (vertex/mesh stages read compute outputs); barrier-state-aware wait (0% post-compute qualified; 57% preceded by clamp_batch), clamping ahead (shifted idle only), and pointer-equality adjacent pass merging (0/14k-18k passes/5 s) gave 0 gain. **Lesson:** Require true per-resource dependency tracking (or parentTexture+mip+slice attachment matching). Instead see: `pat-serial-compute-direct`, `bn-shared-wave64-hwrt-ir`
- **`dead-eyeball-timestep-rcpps` Eyeballing FPS with VICTORY_TIME_STEP_MAX=0.25 & NEON LUT rcpps/rsqrtps** (ForjaVI #12 & BareMetalVI #894): Comparing ports by eye with VICTORY_TIME_STEP_MAX=0.25 is invalid (real-time ground speed masks ~9 FPS); vectorizing rcpps/rsqrtps via NEON lookup tables measured no faster than scalar helpers. **Lesson:** Always report warm A/B/B/A native frame times (idle-cinematic loop ±1% variance) and keep rcpps/rsqrtps scalar. Instead see: `pat-pe-core-qos-affinity`
- **`dead-auto-taa-bypass-upscaler` Auto-forcing title taa=0 when an external upscaler (MetalFX/DLSS/FSR/DittoSR) is active** (larpcity/larp #1691 (e6f4f6c47)): Automatically forcing taa=0 when an external upscaler (DLSS/FSR/DittoSR/MetalFX) is active was reverted: the title instantiates only one upscaler at a time and routes external upscalers through FidelityFX mode 7 where TAA2 is never instantiated (its TAA slot is a no-op). **Lesson:** Leave title taa at default when routing through FidelityFX mode 7 / MetalFX; only apply explicit user overrides. Instead see: `pat-retina-metalfx`

---

## 6. Quarantined PC->Mac Hypotheses & Moonshots (19 — A/B Required)

### Tier 2 — PC->Mac Hypotheses `[PC-Proven / Mac-Untested]`

#### `hyp-readers-opt-ir` — O(N) Readers::of (>50% shader xlat speedup) + 6-pass exact IR cleanup (opt.rs) [PC-Proven / Mac-Untested]
- Medium | M1-M6 | **PC Anchor:** >50% O(N) Readers::of + larpcity #2233/#1769 -39% Wave32 xlat wall time (201.8->122.9 s, slowest 41.3->16.5 s, 8-job -46% 273.2->147.3 s, 19,077 shaders, bit-exact DXIL).
- **Expected:** -30-55% cold xlat CPU ms & smaller MSL/AIR. | **Mech:** O(N) Readers::of + DEAD/FOLD/REUSE/FACTS/LOADS/FIXED; zero-alloc InstSet GVN + flat undo + O(1) const fn GFX10 LUTs + unspill fast-exit (xmem #399); larpcity #2233 (dc8fb7bd8) + #1769 (2d63cd79f): subset-pruned Walked live_edges, indexed Readers::loaded_uses, hoisted Fixed tables, flat zero-alloc post-dominators, open-addressed Bools unique table + growable lossy ite memo (256->2^20); Gimzzy opt-in LARP_F16_NATIVE (f16native.rs: short bit-exact f32->f16 via fptoui(round(|x|*2^24)) for subnormals w/o non-deterministic fptrunc).
- **Caveats:** Never promote title SRVs to FIXED in buffer-writing shaders.
- **1h Test:** ~26k shader xlat+compile A/B M4/M5 + 1h parity.

#### `hyp-wave64-simd32-stack` — wave_local SIMD32 prover + symbolic whole-wave wave.rs + loop-aware made.rs/alike.rs [PC-Proven / Mac-Untested]
- Medium-High | M1-M6 | **PC Anchor:** Collapses Wave64 LDS emu -> Wave32 on larp.
- **Expected:** Lower compute/RT GPU ms via native simd_* ops. | **Mech:** wave_local (scalar_made/lds_left_out/half_atoms) + loop-aware made.rs/alike.rs + wave.rs -> simd_* + Rule::LanePairs on SIMD32 fixing 16x16 tiled shadow blocks (a813d790).
- **Caveats:** Keep pat-wave64-halves if incomplete; guard ballots (err-kk-wa3-ballot), 16-bit partial()/one_round (err-made-partial-one-round-f64), & non-uniform joins (err-split-join-descriptor).
- **1h Test:** 371+ shaders + 1h M4 Max/M5 Pro world+RT A/B: GPU ms & popping.

#### `hyp-unspill-deadwave` — SGPR-spill web virtualization (ir.rs::unspill) & dead-wave-safe s_cbranch_execz stripping [PC-Proven / Mac-Untested]
- Medium | M1-M6 | **PC Anchor:** SGPR-spill virtualization & proven-safe s_cbranch_execz stripping in larp.
- **Expected:** Prevents EXEC==0 2.0 s GPU watchdog hangs & cuts register pressure. | **Mech:** ir.rs::unspill + site_pairs; strip s_cbranch_execz only when stalls/ways/unfit rule out EXEC==0 loops.
- **Caveats:** Unsafe stripping trips 2.0 s GPU watchdog; verify M1/M2 spills (err-kk-wa19-spill).
- **1h Test:** 1h heavy compute/RT stress on M1/M2 & M4/M5 confirming 0 watchdog resets.

#### `hyp-pso-warm-cullfirst` — Prewarm-drop graphics PSOs + LARP_WARM=used + compute-first + quad dedup + cullfirst.rs + STUCK_LEFT [PC-Proven / Mac-Untested]
- Low-Med | M1-M6 | **PC Anchor:** -11.7 GB RAM (~95k idle PSOs), -43-47 s boot, quad dedup 6,924->~451 on PC.
- **Expected:** -3 to -11 GB PSO RAM on 16-24 GB & faster warm boot/culling. | **Mech:** Cull-first + deferred compile, 1-by-1 catalog (visit_list #1240), per-key Flight mutex coalescing concurrent shader cache misses w/o serializing distinct keys (larpcity #687 631c53958 — stops duplicate XPC/MSC compiles), skip frame-blocking waits on non-lasting quad-mask variants up to 2.7 s while keeping wait on lasting bake-targets (#1640 d241fd198), & drawn-pipelines.txt gated on DISPATCH_SOURCE_TYPE_MEMORYPRESSURE + task_vm_info.phys_footprint.
- **Caveats:** Filter vertex-only PSOs; NSDataReadingMappedAlways; NEVER use os_proc_available_memory on macOS (API_UNAVAILABLE/0); currentAllocatedSize over-counts bytesNoCopy (nxnative).
- **1h Test:** 1h cold/warm boot & world A/B 16 GB M4/M5: resident RAM, boot s, 0 DoF/foliage loss.

#### `hyp-descriptor-lock-shatter` — 64-stripe align(128) locks + AtomicU8/AtomicU64 descriptors + epoch ring + gpuAddress & Ranged filter [PC-Proven / Mac-Untested]
- Medium-High | M1-M6 | **PC Anchor:** Shatters descriptor lock contention in larp host.rs & stage.rs.
- **Expected:** Cuts 32+ ms/frame descriptor cost inside BareMetalVI's ~110-156 ms TITLE lock. | **Mech:** Striped read-mostly tables, 2048-spin backoff (READ_SPINS = 2048, ~tens of us) before 1 ms sleep (larpcity #1419 a9d77b861: 32 spins/~1 us slept on normal same-stripe writes causing 50-100 ms spikes), take kept resources under next lock before freeing slots (#1735 b3d429e12, stops slot-reuse UAF), purge HostHeap-keyed HEAP_PICKS/memory in Heap::drop (#1836 3b064aeb3), single-pass aliases_of_range (#1926 b217c7ea4), per-class seqlocks (fence(Acquire)+seq.load(Acquire), #1566/#1526/#1537 — pad #[repr(align(128))] on Apple Silicon), lock-free RangeSet<8>, bounded TLS texture_at (16,384 cap), & CoW spans (xmem #304).
- **Caveats:** MTL4CommandBuffer does NOT retain resources; bare gpuAddress faults unless MTLBuffers are in MTLResidencySet (trap-mtl4-unretained); align(128) (trap-cacheline-128).
- **1h Test:** 1h A/B BareMetalVI/VIne: descriptor ms, 0 GPU faults, clean epoch reclaim.

#### `hyp-mtl4-allocator-fillclose` — Per-thread frame-leased MTL4CommandAllocator Taken/Lease pooling + close-time transient fills [PC-Proven / Mac-Untested]
- Medium | M1-M6 | **PC Anchor:** allocators.rs Taken/Lease + fillclose.rs close-time fills.
- **Expected:** -20+ GB Metal 4 allocator bloat & -50 to -85 ms submit CPU. | **Mech:** Frame-lease MTL4CommandAllocator/thread (drop empty CBs, reset post-GPU) + close-time fills.
- **Caveats:** Avoid CB over-splitting (57->92 CBs clocked M1 Max down, #1000); MTL4CB does not retain.
- **1h Test:** 1h A/B BareMetalVI/Mullion: allocator MB, CBs/frame, GPU MHz & submit ms.

#### `hyp-tiled-poolheap-alias` — Physical-page-overlap tiled heap aliasing in MTLHeapTypePlacement (poolheap.rs) [PC-Proven / Mac-Untested]
- Medium | M1-M6 | **PC Anchor:** -63.9% alias-pool RAM (1,072->387 MiB on 530; -1.17 GiB on 644) keeping tiled layout.
- **Expected:** -0.5 to -1.2 GiB transient pool RAM on 16-24 GB keeping TBDR. | **Mech:** Pack tiled textures in MTLHeapTypePlacement (+ makeAliasable()) largest-first via 64 KiB overlap shares[i][j]; keep 1-2 spare empty texture MTLHeaps vs late-read GPU faults; Gimzzy 3.0.0 opt-in LARP_KEPT_ORDER (mips/keptorder.rs: evict kept textures by title g_tex_mip_slots tiers REQUESTED/NEAR/UNKNOWN/FAR vs blind LRU, 1 GB cap LARP_KEPT_MIPS_MB=1024 in mips.rs) + LARP_CAP_GUARD (descriptor/bound.rs: bound placed-view entries past shape cap) + LARP_TEX_BEFORE_LOCK (viewhold.rs: pre-create registry textures outside view lock).
- **Caveats:** Exclude persistent Depth/Stencil (trap-depth-mtlheap); scope ResourceAlias; 16 KiB Rosetta align; NEVER copy PC 64 spare heaps (4 GiB) to 16-24 GB UMA.
- **1h Test:** 1h 16-24 GB driving A/B: pool wired MB, TBDR FPS & 0 alias glitches.

#### `hyp-band-step` — Startup engine streaming band step -1/-2 (cardmem.rs) instead of backend mip-drop [PC-Proven / Mac-Untested]
- Low-Med | M1-M6 | **PC Anchor:** ~75% less nearby streamed-texture RAM per band step in cardmem.rs (0 mip corruption).
- **Expected:** 2-4 GB texture relief on 16-24 GB below ~13.7 GiB cliff. | **Mech:** Step title texture streaming band down 1-2 levels at startup so engine manages views coherently.
- **Caveats:** NEVER shrink stream budget dynamically at runtime (10k+ retries/frame); disclose 16 GB visual tradeoff.
- **1h Test:** 1h 16 GB M4/M5 driving A/B tracking wired peak, retries/frame & 0 corrupt mips.

#### `hyp-movrel-waterfall` — Single-block M0-relative VGPR waterfall collapsing (resource.rs::waterfall) [PC-Proven / Mac-Untested]
- Medium | M1-M6 | **PC Anchor:** Collapses single-block M0-relative VGPR waterfalls + #780.
- **Expected:** Drops per-lane waterfall serialization in dynamic-indexed shaders. | **Mech:** Collapse M0-relative VGPR indexing into log2(N) binary select trees for v_movrels_b32 (perm.rs) pre-MSL.
- **Caveats:** Audit loop side effects; watch M1/M2 spills (err-kk-wa19-spill).
- **1h Test:** 1h foliage/compute A/B M1/M2 & M4/M5: GPU ms & 0 spills.

#### `hyp-shader-micro-levers` — Dataflow-scoped s_barrier UAV fences (levers.rs) + Apple-hardened MINMAX_NONZERO, BFE_NATIVE & LEGACY_NEUTRAL [PC-Proven / Mac-Untested]
- Low-Med | M1-M6 | **PC Anchor:** levers.rs UAV fences + micro-levers.
- **Expected:** Fewer UAV stalls & leaner min/max/bitfield ALU. | **Mech:** Emit s_barrier only on write->read edges (keep reads dirty) + Apple-hardened micro-levers.
- **Caveats:** M1-M5 FTZ/Inf/NaN: LEGACY_NEUTRAL requires ((bits & 0x7F800000u) != 0u) && ((bits & 0x7F800000u) != 0x7F800000u) (exp!=0 alone turns 0*Inf->NaN) (err-apple7-10-ftz-subnormal); MSL extract_bits UB >32 (err-msl-extract-bits-ub).
- **1h Test:** Shader suite + 1h M4/M5 A/B: 0 white frames & bit-exact BFE/min-max.

#### `hyp-indirect-watchdog-clamp` — Reactive compute clamp (indirect.rs::guard()) + barrier widening (barriers.rs::Read::widen) [PC-Proven / Mac-Untested]
- Low-Med | M1-M6 | **PC Anchor:** Zeroes draws >=1<<23 & mesh >65535 on PC.
- **Expected:** Stops corrupt indirect counts tripping 2s GPU watchdog w/o black sand & cuts 3rd-hottest Instruments compute pass. | **Mech:** Pre-consumer indirect.rs::guard() clamp + barriers.rs::Read::widen, keeping (n,0,0)->(n,1,1) (#66); larpcity #1477 (81f6c0ec4) group-shared pre-sum + changed_count aggregation eliminates per-thread global atomics & CAS retry loops (targets 3rd hottest shader in ForjaVI #13 Instruments).
- **Caveats:** Keep valid (n,0,0) mesh (err-indirect-mesh-clamp); M1/M2 max 1,024 groups (dead-clamp-mesh-65535).
- **1h Test:** 1h near-camera sand + world A/B M4 Max/M5 Pro: 0 watchdog kills & 0 black sand.

#### `hyp-destinations-bitmask` — 32-bucket bitmask interval index + mutex-free heaps (heaps.rs) + 8 GiB F_NOCACHE BCPack cache [PC-Proven / Mac-Untested]
- Low-Med | M1-M6 | **PC Anchor:** destinations.rs bitmask + mutex-free heaps.rs + ring store.rs.
- **Expected:** Cuts watch/prune ms, unblocks CreateHeap, turns repeat decodes into pread+memcpy. | **Mech:** 32-bucket bitmask index + mutex-free CreateHeap/drop in @autoreleasepool + 8 GiB F_NOCACHE ring BCPack cache (QOS_CLASS_UTILITY).
- **Caveats:** Cap <=8 GiB F_NOCACHE (not 256 GB); A/B vs page cache + pat-bcpack-tables; avoid dead-dstorage-same-hash.
- **1h Test:** 1h driving A/B 16-24 GB M4/M5: watch/prune ms, heap stalls, SSD writes & p99.

#### `hyp-gpu-guest-descriptors` — GPU-side Metal guest descriptor translation (#46) + exact compute hazard/dependency elision (#681) + subresource sync (#14) [PC-Proven / Mac-Untested]
- High | M1-M6 | **PC Anchor:** Implemented & unit-tested in BareMetalVI stable tree 36930a809; targets 32 ms/frame CPU remirror & ~17 ms compute-barrier idle.
- **Expected:** -20 to -32 ms CPU submit time (aiming at 11-12+ FPS on M5 Pro) + safe compute-barrier elision without white screens. | **Mech:** Run Metal compute kernels (translate_guest_compact/compare_guest) resolving 16B V# via 2-level 64 KiB page table directly into Argument Buffer with atomic Feedback ring & power-of-2 BufferPool; track canonical linear PoolRanges for RAW/WAW/WAR + 12B/4B indirect args (Verify/Elide modes) leaving aliases & raw bindless conservative; hash/detile/write-back only changed mips/slices (subresource.rs #14) and merge adjacent draws sharing parentTexture+mip+slice (#909).
- **Caveats:** A/B native FPS gain in live world still pending confirmation; keep aliases & raw bindless conservative in PoolRanges or silent corruption occurs.; Drain GPU work marks before reusing BufferPool leases.
- **1h Test:** 1h warm idle-cinematic + driving A/B on M1 Max / M5 Pro comparing remirror ms, GPU MHz, compute barrier drops, and 0 compare_guest mismatches.

### Tier 3 — Apple Silicon Moonshots `[Moonshot Hypothesis]`

#### `hyp-root-indexed-residency` — Draw-time CPU bindless resolution (RootIndexedView) feeding exact LRU read marks & per-CB residency [Moonshot Hypothesis]
- High | M1-M6 | **PC Anchor:** Fixes BareMetalVI #8 (live bindless eviction) & residency cliff.
- **Expected:** Safe 16-24 GB eviction w/ 0 killed bindless textures & tighter per-CB residency. | **Mech:** Resolve bindless indices CPU-side at draw/dispatch for exact Store::trim marks & <=32/CB useResidencySet:.
- **Caveats:** Retain indirect descriptor tables conservatively; hard cap <=32 sets/CB.
- **1h Test:** 1h driving 16 GB M4/M5: 0 evicted live bindless textures & lower wired RAM.

#### `hyp-fnconst-colour-guard` — Per-MRT MTLFunctionConstantValues Colour Guard saturating RG11B10Float/RGBA16Float exports [Moonshot Hypothesis]
- Low-Med | M1,M2,M3,M4,M5 | **PC Anchor:** Stops M1-M5 HDR +/-Inf & NaN exports from poisoning MetalFX Temporal history.
- **Expected:** Eliminates NaN/Inf black squares in MetalFX Temporal & bloom w/ 0 cost on R32Float. | **Mech:** Per-MRT MTLFunctionConstantValues clamps +/-Inf/NaN on RG11B10Float/RGBA16Float & compiles out on R32Float.
- **Caveats:** Needed on Apple7-10 (M1-M5); M6 has full IEEE-754 vertex Inf/NaN parity.
- **1h Test:** 1h MetalFX + HDR night A/B on M1-M5 checking MTL_HUD_ENABLED=1 NaN flags & GPU ms.

#### `hyp-xbox-bvh-hwrt` — Complete batched HWRT builder on M3-M6 MTLAccelerationStructure (4 MiB MTLHeap slabs) [Moonshot Hypothesis]
- High | M3,M4,M5,M6 | **PC Anchor:** MacBox #68 (M4 Max, 13 shaders) + xmem #468 / ReVIctory #80 DXR 1.1 HWRT; drops SW BVH.
- **Expected:** Major RTGI/reflection speedup over SW BVH on M3-M6. | **Mech:** MTLAccelerationStructure (shadow BLAS/TLAS), SHIFT_STRUCTURE (0x80) AS-slot guard on indirect shadow rays, intersection_params::assume_geometry_type(geometry_type::triangle) (MSL Spec 2026-06-04 p.338), hoisted 3x4 transforms (#1278), RwLock RT map + cached VAs (#1202), per-resource UAV barriers, & Gimzzy 3.0.0 opt-in LARP_RT_STRUCT_CACHE (rt/cache.rs: cache built BLAS by sampled 16 KiB geometry+flags hash excluding ALLOW_UPDATE/TLAS) + LARP_RT_BUILD_QUEUE=compute (rt/buildq.rs).
- **Caveats:** M3-M6 only; NO Metal 4 Sparse Buffers on MTLAccelerationStructure (#35); pair w/ missed_va & #920/#429.
- **1h Test:** 1h RT A/B M4 Max/M5 Pro vs pat-bvh-lanes FPS, BLAS MB, 0 night tint.

#### `hyp-rrdecode-metalfx-denoised` — G-buffer decode compute pass (rrdecode.rs) -> Apple MTLFXTemporalDenoisedScaler [Moonshot Hypothesis]
- High | M3,M4,M5,M6 | **PC Anchor:** Offline G-buffer decode -> denoiser on PC.
- **Expected:** Offloads SW RT denoising to MetalFX / M5 Neural Accelerators. | **Mech:** Decode normal/roughness/albedo (rrdecode.rs), intercept noisy RT, wire camera/jitter/MV to MTLFXTemporalDenoisedScaler / MTL4FXTemporalDenoisedScaler.
- **Caveats:** Needs pre-composite noisy RT + exact camera/jitter/MV; check MTL_HUD_ENABLED=1.
- **1h Test:** 1h RT camera-pan A/B M4 Max/M5 Pro: GPU ms & ghosting (MTL_HUD_ENABLED=1).

#### `hyp-posfetch-a10-vertexpull` — UMA zero-copy BLAS vertex reads vs perPrimitiveDataBuffer + Apple10 pre-raster vertex pull & BETWEEN_DRAWS [Moonshot Hypothesis]
- Medium | M3,M4,M5,M6 | **PC Anchor:** posfetch.rs BLAS reads + Apple10 vertex pull / BETWEEN_DRAWS.
- **Expected:** Cuts BLAS vertex dup on UMA & speeds M5/M6 vertex fetch. | **Mech:** Track BLAS prebuild/compacted MiB (posfetch.rs); A/B UMA zero-copy vs perPrimitiveDataBuffer; test GetAttributeAtVertex & BETWEEN_DRAWS on M5/M6.
- **Caveats:** Apple10+ (M5/M6) only; avoid BETWEEN_DRAWS splits causing DVFS clock-down.
- **1h Test:** 1h RT+geo A/B M5 Pro/Max: BLAS MiB, GPU ms & pass splits.

#### `hyp-arm64-fpcr-ah-aot` — ARM64 AOT FEAT_AFP (FPCR.AH) hardware NaN parity, LRCPC2 (-mcpu) & second compute queue (BAREMETAL_SIDE_QUEUE) [Moonshot Hypothesis]
- Medium-High | M2,M3,M4,M5,M6 | **PC Anchor:** Diff-tested against Rosetta 2 & Metal tests in BareMetalVI (#904/#906); live world FPS A/B pending.
- **Expected:** Shrinks per-lane nanfix_* overhead in lifted AOT code on M2+, cuts ordered-offset insns via LRCPC2, and overlaps independent compute passes on a second MTLCommandQueue. | **Mech:** Set FPCR.AH (bit 1) on guest entry and clear on host imports/faults so M2+ hardware yields x86 negative default NaN (keeping only first-operand NaN check against clang commutation); target host CPU (-mcpu=apple-m4) for LRCPC2 ldapur/stlur; optionally offload listed barrier-free compute passes to a per-queue side MTLCommandQueue synced via go/done MTLSharedEvents (with CPU raise_at_least recovery on CB failure).
- **Caveats:** M1 (Apple7) lacks FEAT_AFP and traps if FPCR.AH lift is run — gate via sysctl hw.optional.arm.FEAT_AFP.; Experimental lift passes tso_relaxed (breaks vector-polling ordering), write_spill (requires noinline for fault attribution), and saved_regs were held back from stable 36930a809 — keep quarantined until litmus+long-run verified.
- **1h Test:** Run BAREMETAL_LIFT_FPCR_AH=check (0 mismatches) + 1h M2/M5 A/B vs baseline lift measuring CPU prep ms and 0 rt_trap regressions.

---

## 7. Architecture Ceilings & Diagnostics

| ID | Stack | 30 FPS Today | 16 GB | Long-Term | Joint ROI |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `arch-pure-arm64-metal` | **Pure ARM64 AOT + Direct Metal** (BareMetalVI, StrongMetal, shitisix, VIvid) | 3rd (1st Native) — BareMetalVI 10-18 (M5 Pro), 11.4-11.9 (M4 Pro), 10m M5 Max. | Best — 9.4 GB wired on M1 16 GB (25m freeze-free, RESIDENCY_SETS=1). | Highest — 0 Rosetta/Wine, full UMA, survives macOS 28; needs off-TITLE + HWRT. | Split the ~110-156 ms CPU lock onto Metal 4 per-thread allocators + 64-stripe align(128) descriptors; test per-CB useResidencySet: on #811/#812. |
| `arch-hybrid-wine-direct-metal` | **Hybrid Wine + Direct Metal (Unix-Call Bridge)** (MacBox GDK, ForjaVI, MetalVI) | 1st — MacBox 20-30 FPS (M4 Max), 23 (M6), 11.4 RT (M4 Pro 24G), ~22 (M5 24G). | Hard — Wine world heap ~17-18 GB; 24 GB practical floor unless 5.6 GB textures cut. | High near-term; Rosetta 2 deprecation (macOS 28) is main multi-year risk. | Land watch.rs alias compaction (#58), guarded bvh_lanes (+40% RT), MACBOX_HALVES_ORDER=1, decoupled Retina/MetalFX scaling, + shared shader lowering. |
| `arch-hybrid-wine-d3d12-dll` | **Hybrid Wine + D3D12-on-Metal DLLs** (VIne (victory-d3d12 + winemetal); open-source reference: 3Shain/dxmt (airconv DXIL->AIR + src/d3d12 WIP)) | 4th — VIne 4.10 FPS (M5 16G); Mandy ~2 FPS; VIa 1-3m wired stop. | Moderate — VIa 12-13.5 GiB; VIne ~974 MB < D3DMetal on M5 16G. | High on M3+ (HWRT/Mesh) if Win32->Metal stays thin & avoids D3D12->Metal copy. | Drop D3D12->Metal serialization, add 32 KiB mesh splits & residency budgets (pat-residency-cliff). |
| `arch-wine-d3dmetal-mullion` | **Wine + D3DMetal 4 / Wine + Mullion** (3r1-MetalBridge (D3DMetal 4), BetterXen + dttdrv/mullion v0.5, Mach9/Protium (ARM64 + FEX + KosmicKrisp)) | 2nd (Conditional) — 3r1 30.25-41.3 FPS (n=1, 540p); Mullion/BetterXen 3D WIP. | Split — D3DMetal (~17-18 GB) heaviest; Mullion unified mem (5.6 GB intro) promising. | Split — Closed D3DMetal misses mach_vm_remap aliases; Mullion + Metal 4 scales better. | Contribute to dttdrv/mullion v0.5 (D3D12 FL 12_2, SM 6.8, Metal 4, DLSS->MetalFX, mesh-shader conservative rasterizer), KosmicKrisp (Vulkan 1.4), & macOS 27 cross-arch+FEX. |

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
