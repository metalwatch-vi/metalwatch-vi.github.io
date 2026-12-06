# MetalWatch-VI — Apple Silicon Porting Playbook & Bottlenecks

> Cross-project Metal 3 / Metal 4, Apple7-Apple11 (M1-M6), Darwin Mach VM & UMA engineering dossier for Xbox Series X|S (1.0.2.1) and PS5 (PPSA38500) compatibility runtimes on macOS.

- **HTML:** https://metalwatch-vi.github.io/playbook/ | **Raw .md:** https://metalwatch-vi.github.io/playbook.md | **JSON:** https://metalwatch-vi.github.io/playbook.json
- **Updated:** `2026-12-06T22:45:00Z` (v2.0.1) | **Submit Trick:** https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/new?template=playbook_tip.yml
- **Policy:** Clean-room metadata, public benchmarks & hardware specs only. Zero game files, binaries, keys, or RVAs.

## Symptom -> ID Routing Table

| Symptom | IDs |
| :--- | :--- |
| 16-24 GB OOM, ~13.7 GiB kernel Wire/Unwire cliff, or 2-4x GPU slow mode | `pat-residency-cliff`, `pat-retina-metalfx`, `pat-evict-offlock-reaper`, `bn-shared-residency-cliff`, `bn-native-start-slow`, `trap-residency-queue`, `dead-lazy-physical-sections`, `diag-physical-wrap-stats` |
| 1-3 FPS driving freezes, watch.rs lock growth (5 -> 309 ms), or 96% false-dirty scans | `pat-watch-compaction`, `bn-ft-watch-bcpack`, `bn-shared-aliased-uma`, `trap-madvise-darwin` |
| Slow inline/software BVH RT, night RT green tint, or black near-camera sand | `pat-bvh-lanes`, `pat-rt-descriptor-remirror`, `bn-shared-wave64-hwrt-ir`, `err-indirect-mesh-clamp` |
| Single ~110-156 ms TITLE lock, >1,000 tiny CBs, or 1.7M/s DirectStorage spin-poll | `pat-pe-core-qos-affinity`, `pat-evict-offlock-reaper`, `bn-native-title-lock`, `bn-native-dstorage-spin`, `bn-ft-metalvi-cbs`, `bn-shared-metal4-cbs-indirect` |
| High GPU ms from uncompressed RTs, global compute drains, or sparse ExecuteIndirect | `pat-minimal-tex-usage`, `pat-icb-indirect`, `pat-serial-compute-direct`, `bn-shared-tbdr-hdr-retina`, `dead-serial-compute-blanket`, `dead-linear-rt-aliasing` |
| Emulated f16 compute bottleneck, scalar bounds-check MSL bloat, or >16 sampler shader refusals | `pat-native-f16-mvk`, `bn-shared-samplers-mesh`, `bn-ft-ps5-mvk-kk`, `err-scalar-robust-buffer`, `dead-float-emu-plain-m1` |
| M4 Pro/Max mesh XPC crashes, M1/M2 1,024-group mesh cap, or high-register compute zeros | `pat-mesh-link-32k`, `bn-shared-samplers-mesh`, `err-kk-wa19-spill` |
| 1-px shifted/corrupt BC7 textures, slow BCPack decode, or 25k-28k/s clzero/monitorx traps | `pat-bcpack-bc7-shift`, `pat-bcpack-tables`, `pat-console-insn-prepatch`, `bn-ft-watch-bcpack` |
| HDR10 PQ 22 ms compositor lag, DRS MetalFX stalls, black/flat 3D worlds, or dropped depth/DoF | `pat-hdr-edr-compose`, `pat-depth-blit-readback`, `pat-chip-msc-flags`, `pat-wave64-halves`, `bn-shared-tbdr-hdr-retina`, `dead-heldwork-texback-pair` |
| >40 GB session leaks, 10.6 s hold_list stalls, or poisoned/colliding MTLBinaryArchive shards | `pat-evict-offlock-reaper`, `bn-native-leaks-cold-pso`, `trap-autoreleasepool`, `trap-vertex-archive`, `trap-usb-archive`, `trap-archive-key-collision` |

## Agent Quick-Start Protocol

1. Apply Tier 0/1 wins first (pat-residency-cliff, pat-bvh-lanes, pat-minimal-tex-usage, pat-native-f16-mvk, pat-icb-indirect, pat-watch-compaction, pat-bcpack-bc7-shift, pat-console-insn-prepatch).
2. NEVER treat hypotheses[] (pc_verified_mac_untested / hypothesis) as Mac-verified without running validation_test_1h on Apple Silicon.
3. Benchmark warm A/B/B/A native FPS with ZERO Frame Gen (no MVFG): freeze commit, macOS build, READ_ONLY archive, px, RT mode, foreground; log p50/p95/p99, GPU/CPU ms, MHz, wired RAM.
4. Enforce do_not_combine_with & requires edges (never mix pat-serial-compute-direct + dead-serial-compute-blanket, pat-depth-blit-readback + dead-heldwork-texback-pair, or pat-evict-offlock-reaper + dead-blind-eviction-quotas).
5. Check routing_table, traps[], compiler_errata[], guest_quirks[], and dead_ends[] before debugging hangs, slow modes, leaks, or shader errors.

---

## 1. Verified Apple Silicon Patterns (20)

### Tier 0 — Critical Cliffs, Crashes, Parity & 2-4x Wins

#### `pat-residency-cliff` — Cooperative VRAM clamp (16 GB / Series X) + per-CB residency + 24 GB live texture/RT cuts
- Mac-Verified | Low-Med | M1-M6 (ARM64/Hybrid/D3DMetal/Mullion/MVK/KK) | `wrap_slice`, `recommendedMaxWorkingSetSize`, `useResidencySet:`, `BAREMETAL_METAL_RESIDENCY_SETS=1`, `BAREMETAL_METAL_RESIDENCY_SETS=heap`
- **Impact:** Stops 521k Wire/Unwire storms (3.4x drop); +6.3% FPS; 0/40 M1 Max slow starts (#811); MacBox #58/#94: 5.6 GB live textures/RTs cuttable on 24 GB Series S (7.6 GB seen).
- **Mechanism:** (1) Cooperative VRAM clamp <=80-85% recommendedMaxWorkingSetSize on 16 GB/Series X (8-9 GiB/16 GB; 24 GB Series S sees 7.6 GB per #58/#94, cut 5.6 GB live textures/RTs); (2) per-CB useResidencySet: (<=32/CB, nxnative #2715) off remap locks; BAREMETAL_METAL_RESIDENCY_SETS=1 on M1 Max (#811).
- **Caveats:** Above ~13.7-17 GiB resident on 24 GB, per-CB residency & iogpu.wired_limit_mb fail.; M1 Max 32 GB =heap is bimodal (5/10 slow @ 760 MHz vs 0/40 slow =1).
- **DO NOT COMBINE WITH:** `dead-skip-compute-async-residency` (ASYNC_RESIDENCY causes title exits and breaks residency ordering.)
- **Donors:** MacBox GDK #58; MoltenVK #2890 / #2916; nxnative #2715; BareMetalVI #811 | **Rel:** `bn-shared-residency-cliff`, `bn-native-start-slow`, `trap-residency-queue`, `trap-m3pro-depth-oom`, `pat-evict-offlock-reaper`, `dead-lazy-physical-sections`, `diag-physical-wrap-stats`

#### `pat-bvh-lanes` — Guarded bvh_lanes RT traversal (+40% indoor RT FPS)
- Mac-Verified | Low | M1-M6 (ARM64/Hybrid/D3D12) | `bvh_lanes`, `bvh_box`, `bvh_triangle`, `node_dwords`
- **Impact:** -16 to -18 ms GPU (+40% indoor RT: 16.2-17.4 -> 22.9-24.1 FPS M4 Max; 371/371 shader tests).
- **Mechanism:** Guard node_dwords under ty < 6 & branch is_box vs is_tri vs speculative dual eval; pair w/ #53 nonzero AS SRV root binding (0->34,906 hits).
- **Caveats:** Inline/SW BVH path; pair w/ #68/#53 shadow MTLAccelerationStructure for HWRT.
- **Donors:** MacBox GDK #53 (bvh.rs L223-256) | **Rel:** `bn-shared-wave64-hwrt-ir`, `pat-rt-descriptor-remirror`

#### `pat-minimal-tex-usage` — Minimal MTLTextureUsage + lazy pre-bind blit upgrade (TBDR)
- Mac-Verified | Low-Med | M1-M6 (ARM64/Hybrid/MVK/KK) | `MTLTextureUsageShaderRead`, `MTLTextureUsageRenderTarget`, `MTLTextureUsageShaderWrite`, `MTLTextureUsagePixelFormatView`
- **Impact:** +18-41% FPS M3 Pro 18 GB (28.5->40.2 FPS 1440p); ~102->120 FPS M4 Max (3-9 upgrades, 14-35 MB).
- **Mechanism:** Create private non-BC textures w/ ShaderRead/RenderTarget only (omit ShaderWrite/PixelFormatView that disable Apple5-9 compression); upgrade via pre-bind blit & retire old gen post-GPU.
- **Caveats:** Post-bind upgrade corrupts mips; budget transient blit RAM on 16 GB; M1-M4 lose RT compression w/ ShaderWrite; ForjaVI #13 (M1 Max): mid-frame RT remakes fault at ~1 FPS -> resolve upgrades pre-bind.
- **DO NOT COMBINE WITH:** `dead-linear-rt-aliasing` (Linear pool RT views disable TBDR tiling and lossless compression (4.0 -> 1.5 FPS).)
- **Donors:** Bloodborne Mac PR #33 (4fcca1d); Apple Tech Talk 111431 (TBDR Compression) | **Rel:** `bn-shared-tbdr-hdr-retina`, `dead-linear-rt-aliasing`

#### `pat-native-f16-mvk` — Native Metal half/f16 on MoltenVK + static round16 RNE/RTZ & half_shift R11G11B10 unpack
- Mac-Verified | Low | M1-M6 (MVK/KK/ARM64/Hybrid) | `shaderDenormPreserveFloat16`, `fma(a, b, -0)`, `round16`, `half_shift`
- **Impact:** f16 dispatch 98->27 ms (3.6x) & median frame 173->87 ms (2.0x) M5 Pro (#234, 352/376 tests); kills 1.4M-word SPIR-V bloat.
- **Mechanism:** Enable native Metal half on Apple GPUs (~16M random inputs verified denormal-safe on M5 Pro) using fma(a, b, -0) for exact multiply; pair w/ larp round16 RNE/RTZ tracking + half_shift R11G11B10 unpack.
- **Caveats:** Verify M1-M4 half-denormals before flipping global default; keep round16 RTZ/RNE synced.
- **Donors:** AnyPS5-ARM PR #234 (M5 Pro native f16); gamingwithhomie/larp (round16 & half_shift) | **Rel:** `bn-shared-wave64-hwrt-ir`, `bn-ft-ps5-mvk-kk`

#### `pat-icb-indirect` — Pooled Metal ICB (16,384 cmds) for sparse ExecuteIndirect
- Mac-Verified | Medium | M3,M4,M5,M6 (MVK/KK/ARM64/Hybrid/D3DMetal/Mullion) | `MTLIndirectCommandBuffer`, `supportIndirectCommandBuffers`, `ExecuteIndirect`, `DrawIndirectCount`
- **Impact:** BeamNG M5 Max 10.97->23.4 (#2897)->30-34 FPS (#2898); Enshrouded M5 Pro ~17->60.7 FPS (1% low 53).
- **Mechanism:** Batch counter conversions (#2897), sub-allocate from 16,384-cmd ICB pool (avoiding 2.0-2.6 ms alloc), emit compact records for realCount active draws only; gate to sparse batches <=25-42% active.
- **Caveats:** Slower than direct draws >25-42% active; check index OOB in kernel; handle PSOs rejecting indirect; M1/M2 lack Mesh ICB.
- **DO NOT COMBINE WITH:** `dead-dense-icb-4gb-arena` (Metal ICB regresses FPS below direct draws once >25-42% of indirect slots actually draw.)
- **Donors:** MoltenVK PR #2898 (Pooled 16,384-cmd ICB); MoltenVK PR #2897 (Batched counter conversion); athei/mach9 #61 (Sparse ICB active threshold) | **Rel:** `bn-shared-metal4-cbs-indirect`, `dead-dense-icb-4gb-arena`

#### `pat-watch-compaction` — MACBOX_NMT_PAGES=1 + watch.rs alias leak fix & pool partitioning
- Mac-Verified | Low-Med | M1-M6 (ARM64/Hybrid) | `MACBOX_NMT_PAGES=1`, `watch.rs`, `Tracked::drop*`, `title_memory_remapped`, `MTL4VisibilityOptionResourceAlias`
- **Impact:** Fixes 1-3 FPS driving freezes (20-30 FPS M4 Max); stops 5->309 ms lock growth & 96% false-dirty churn.
- **Mechanism:** MACBOX_NMT_PAGES=1 + fix Tracked::drop*/title_memory_remapped (~50k alias leak); per-pool guard tables + write-seq coalesce (nxnative #2507); ResourceAlias on aliased spans; larp #1587 zero-alloc watch scan + #1576 slotfree prefix cursor.
- **Caveats:** Separate watch.rs CPU leaks from residency GPU start gaps (#58 Dec 5); verify #43 races; Device barriers faster (45 vs 70 us) unaliased.
- **DO NOT COMBINE WITH:** `dead-upload-budget-24` (UPLOAD_BUDGET_MB=24 combined with NMT_PAGES=1 dropped FPS to 7.6 and corrupted textures.)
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
- **Mechanism:** Decode executable sections from true instruction boundaries at load/AOT (no runtime SMC; avoids #77 vextracti128 overwrite). Hybrid Rosetta 2 pre-patches monitorx/mwaitx/clwb + [rax] 64B zero (no AVX); Pure ARM64 AOT emits two NEON stp qScratch, qScratch stores using dedicated zeroed scratch reg + yield.
- **Caveats:** NEVER use ARM64 dc zva (zeros 128B vs 64B clzero); NEVER clobber guest v0/xmm0.
- **Donors:** gamingwithhomie/larp (console_insn.rs); MacBox GDK #77 (instruction-aligned patching) | **Rel:** `err-indirect-mesh-clamp`, `bn-native-dstorage-spin`

### Tier 1 — High-ROI Perf, Memory & Correctness

#### `pat-serial-compute-direct` — Selective indirect-compute overlap (MACBOX_METAL_SERIAL_COMPUTE=direct)
- Mac-Verified | Low-Med | M1-M6 (Hybrid/ARM64) | `MACBOX_METAL_SERIAL_COMPUTE=direct`
- **Impact:** MacBox #83: 18.9-21.0->22.8-23.8 FPS; ForjaVI #13: +12% M1 Max; M4 Pro #39: 49.0->42.3-42.7 ms GPU.
- **Mechanism:** Barrier direct dispatches while overlapping indirect compute until explicit title barrier (MACBOX_METAL_SERIAL_COMPUTE=direct, #83); drop only redundant pipeline-switch drains (#39).
- **Caveats:** Never blanket-set =0 w/o per-pass dependency audit.
- **DO NOT COMBINE WITH:** `dead-serial-compute-blanket` (Unguarded MACBOX_METAL_SERIAL_COMPUTE=0 turns M5 frames all-white and regresses M2 Pro (8.8 -> 7.1 FPS).)
- **Donors:** MacBox GDK #83; MacBox GDK #39; ForjaVI #13 (+12% M1 Max) | **Rel:** `dead-serial-compute-blanket`, `bn-shared-wave64-hwrt-ir`

#### `pat-hdr-edr-compose` — Single-pass two-plane HDR10 PQ + premultiplied UI -> linear FP16 BT.2020 EDR blit + per-size DRS MV pool
- Mac-Verified | Low | M1-M6 (ARM64/Hybrid/MVK/KK) | `MVK_HDR_LINEAR=1`, `planes.rs`, `hdr.rs`, `kCGColorSpaceSRGB`, `BAREMETAL_REPORT_HDR`, `BAREMETAL_SDR_LAYER_SRGB=1`
- **Impact:** HDR compositor p99 22->6-8 ms (MVK_HDR_LINEAR=1); per-size MV pool lifts DRS 20-47->57.9 FPS (#160).
- **Mechanism:** Composite HDR10 PQ + UI -> linear FP16 BT.2020 EDR (planes.rs/hdr.rs + MVK_HDR_LINEAR=1); pool <=8 DRS MV surfaces (#160); BareMetalVI #951/#968 (AnastasisKon on 36930a8): display-queried BAREMETAL_REPORT_HDR + BAREMETAL_SDR_LAYER_SRGB=1.
- **Caveats:** Disable HDR on SDR-reporting displays (#951/#993 black frame); tag SDR CAMetalLayer kCGColorSpaceSRGB.
- **Donors:** Bloodborne Mac PR #160 (per-size DRS MV pool); nivogli/MoltenVK (MVK_HDR_LINEAR=1); gamingwithhomie/larp (planes.rs & hdr.rs) | **Rel:** `bn-shared-tbdr-hdr-retina`, `trap-depth-mtlheap`, `trap-hdr-pq-compositor`, `pat-retina-metalfx`

#### `pat-retina-metalfx` — Ad-hoc Wine loader signing + decoupled Retina 2x cap + 120 Hz ProMotion link
- Mac-Verified | Very Low | M1-M6 (Hybrid/ARM64/D3DMetal/Mullion) | `codesign --force --sign -`, `MTLFXTemporalScaler`, `CAMetalLayer.contentsScale`, `CADisplayLink`
- **Impact:** Fixes MetalFX Temporal timeouts (#29), saves 3-6 GB RAM, prevents 24-36 GB Retina OOM & 40 FPS lock.
- **Mechanism:** Ad-hoc sign Wine loaders (codesign --force --sign -); decouple 3D render (720p-1080p) from 2x Retina backing scale (<48 GB default off; WWDC26-356 2336x1460 cap); use 120 Hz ProMotion link.
- **Caveats:** ProMotion fullscreen requires 120 Hz display link to avoid 40 FPS cadence.
- **Donors:** MacBox GDK #29; MacBox GDK #44 / #47; WWDC26-356 (MetalFX & ProMotion) | **Rel:** `bn-shared-tbdr-hdr-retina`, `pat-hdr-edr-compose`, `pat-residency-cliff`

#### `pat-bcpack-tables` — Cache-local BCPack BC7 decode tables (2.45x) + zero-staging read bypass
- Mac-Verified | Low-Med | M1-M6 (ARM64/Hybrid/D3D12) | `bcpack_throughput`, `zero-staging bypass`
- **Impact:** BC7 decode 48.5->77.8->119.0 MB/s M5 Max (2.45x); #57 unblocks zero-staging reads (22/22 tests).
- **Mechanism:** Optimize BC7 decode-table cache locality + optional 2nd worker (#55); let zero-staging DirectStorage reads bypass scratch-blocked items preserving order (#57).
- **Caveats:** Test single-thread layout first on 4-6 P-core Macs so workers do not starve submission.
- **Donors:** MacBox GDK #55 (2444d73 BC7 tables); MacBox GDK #57 (5b18c9f zero-staging bypass) | **Rel:** `pat-bcpack-bc7-shift`, `bn-ft-watch-bcpack`, `pat-pe-core-qos-affinity`

#### `pat-evict-offlock-reaper` — 60s placed-texture eviction + off-lock PSO compile + 64 MiB UTILITY reaper
- Mac-Verified | Low-Med | M1-M6 (ARM64/Hybrid) | `HOLD_RELEASE=1`, `QOS_CLASS_UTILITY`, `@autoreleasepool`, `MTLBinaryArchive`
- **Impact:** Caps wired ~25-27 GB (vs >40 GB OOM); cold PSO lock holds 2.9 s->23 ms; 2h15m leak-free.
- **Mechanism:** 60s placed-texture eviction (MetalVI #27) + off-lock PSO futures (StrongMetal) + 64 MiB QOS_CLASS_UTILITY @autoreleasepool reaper (larp host.rs + HOLD_RELEASE=1). MacBox #87 (Alexander-Gerontas, filiph07 M4 Pro 24 GB) fixes #84 by filtering live/pinned spans before max_evict.
- **Caveats:** Never evict live bindless textures (BareMetalVI #8) or count RTs/depth & subsumed spans in quota (MacBox #84); never skip compute PSOs (#47); only archive fragment PSOs (#44).
- **DO NOT COMBINE WITH:** `dead-blind-eviction-quotas` (Blind eviction quotas evict live bindless textures (#8) or burn quota on in-use subsumed spans (#84).); `dead-skip-compute-async-residency` (Short compute skip budgets corrupt DoF and foliage across temporal history (#47).)
- **Donors:** MetalVI PR #27 (06d7678 60s eviction); ForjaVI (HOLD_RELEASE=1); gamingwithhomie/larp (host.rs bounded reaper); StrongMetal | **Rel:** `dead-blind-eviction-quotas`, `bn-native-leaks-cold-pso`, `trap-autoreleasepool`, `trap-vertex-archive`, `pat-residency-cliff`

#### `pat-pe-core-qos-affinity` — Apple Silicon P/E-core auto-budgeting & SetThreadGroupAffinity -> Darwin QoS mapping
- Apple Docs | Low | M1-M6 (ARM64/Hybrid/D3D12/MVK/KK) | `hw.perflevel0.physicalcpu`, `hw.perflevel1.physicalcpu`, `QOS_CLASS_USER_INITIATED`, `QOS_CLASS_UTILITY`, `pthread_set_qos_class_self_np`
- **Impact:** Prevents 6 P-core oversubscription spikes (M2 Pro 0%->11% <5 FPS) & isolates background decode/compile.
- **Mechanism:** Read sysctlbyname hw.perflevel0/1.physicalcpu (cpus.rs); map console SetThreadGroupAffinity (placement.rs) to QOS_CLASS_USER_INITIATED (<= P-cores) vs QOS_CLASS_UTILITY (streaming/BCPack/compile).
- **Caveats:** Keep high-priority threads <= P-cores; replace spin-waits w/ os_sync_wait_on_address.
- **DO NOT COMBINE WITH:** `dead-high-priority-oversub` (Promoting more high-priority threads than P-core count oversubscribes P-cores.)
- **Donors:** gamingwithhomie/larp (cpus.rs & placement.rs); Apple Silicon CPU Optimization Guide | **Rel:** `bn-native-dstorage-spin`, `dead-high-priority-oversub`, `pat-mach-audio-xma`

#### `pat-depth-blit-readback` — Depth32Float_Stencil8 <-> Depth32Float temp-buffer blit + writer-ticket GPU readback
- Mac-Verified | Low | M1-M6 (ARM64/Hybrid) | `Depth32Float_Stencil8`, `Depth32Float`, `MACBOX_TEXTURE_BACK=1`, `WaitForWriter`, `barriers.rs`
- **Impact:** 7,566->0 dropped depth copies (#42); writer-ticket avoids Finish() on 93% readbacks, long frames 119->78 (#59).
- **Mechanism:** Blit Depth32Float_Stencil8<->Depth32Float via temp GPU buffer (#42); skip UNDEFINED transitions (barriers.rs); WaitForWriter(last_writer_tick) for MACBOX_TEXTURE_BACK=1 (#59).
- **Caveats:** Wrap readbacks in @autoreleasepool; convert +inf UINT32 clears to 0xffffffff (fix/MB-035, 85/85 tests).
- **DO NOT COMBINE WITH:** `dead-heldwork-texback-pair` (Combining MacBox #40 1 ms held-work poll/trap rewrite with MACBOX_TEXTURE_BACK=1 halves FPS (9-14 -> 5-8) or causes 3-6 s GPU idle gaps.)
- **Donors:** MacBox GDK #42; Bloodborne Mac PR #59; gamingwithhomie/larp (barriers.rs) | **Rel:** `dead-heldwork-texback-pair`, `trap-autoreleasepool`, `trap-m3pro-depth-oom`

#### `pat-wave64-halves` — MACBOX_HALVES_ORDER=1 cross-half Wave64 UAV ordering + 4-op Apple-denormal FMin/FMax
- Mac-Verified | Low-Med | M1-M6 (Hybrid/ARM64) | `MACBOX_HALVES_ORDER=1`, `FMin/FMax`
- **Impact:** Cuts horizon popping 12->1 / 16-23->4 (#80); restores Apple-denormal FMin/FMax parity (#81).
- **Mechanism:** MACBOX_HALVES_ORDER=1 (#80) for cross-half Wave64 UAV store->load ordering over split Wave32, plus 4-op Apple-denormal FMin/FMax lowering (#81).
- **Caveats:** Scope barriers to cross-half Wave64 UAV hazards only.
- **Donors:** MacBox GDK #80; MacBox GDK #81 | **Rel:** `bn-shared-wave64-hwrt-ir`, `pat-serial-compute-direct`

#### `pat-rt-descriptor-remirror` — Event-driven missed_va descriptor re-mirroring (clears night RT green tint)
- Mac-Verified | Low | M3,M4,M5,M6 (Hybrid/ARM64) | `missed_va`, `MTLAccelerationStructure`
- **Impact:** Clears MacBox #67 night RT green tint on M5 24 GB & M4 Max w/o per-frame scans.
- **Mechanism:** Re-mirror shadowed RT descriptors lazily on missed_va late-binding events (#71).
- **Caveats:** Pair w/ #53/#68 nonzero SRV root binding & batched BVH invalidation.
- **Donors:** MacBox GDK #71; MacBox GDK #67 (night RT green tint) | **Rel:** `pat-bvh-lanes`, `bn-shared-wave64-hwrt-ir`

#### `pat-mesh-link-32k` — Raise mesh-pixel link threshold to Metal's real 32 KiB cap (MACBOX_LINK_MESH_OVER=32768)
- Mac-Verified | Very Low | M3,M4,M5,M6 (Hybrid/ARM64/D3D12) | `MACBOX_LINK_MESH_OVER=32768`
- **Impact:** Drops Apple 9 (M4 Max) mesh XPC regalloc crashes 2->0 w/ zero compute rewrite.
- **Mechanism:** Set MACBOX_LINK_MESH_OVER=32768 (Metal's real 32 KiB limit) so 24-32 KiB mesh+pixel pairs compile separately. Mandy-MacOS (144fa84/cbc63fc) pairs half4-only mesh outputs w/ half pixel inputs to shrink outputs under 32 KiB.
- **Caveats:** Re-verify on M4 Pro 20c (#41); keep attribute compaction (MetalVI 24/24) & dynamic outputs (3r1 #38) >32 KiB.
- **Donors:** MacBox GDK #41 | **Rel:** `bn-shared-samplers-mesh`

#### `pat-chip-msc-flags` — Chip-gated MSC & exposure flags (Apple9 clear 0x100; Apple7/8 APPLE10_FLAGS=1 + EXPOSURE_REALTIME=0)
- Mac-Verified | Very Low | M1,M2,M3,M4 (Hybrid/ARM64) | `VICTORY_METAL_MSC_APPLE10_FLAGS=1`, `VICTORY_EXPOSURE_REALTIME=0`, `MTLGPUFamily`
- **Impact:** Fixes black/flat-colour 3D worlds over M1/M2 (Apple7/8) & M3/M4 (Apple9).
- **Mechanism:** Gate by MTLGPUFamily: clear 0x100 on Apple9; set VICTORY_METAL_MSC_APPLE10_FLAGS=1 & EXPOSURE_REALTIME=0 on Apple7/8.
- **Caveats:** Keep Apple10/11 (M5/M6) unaffected.
- **Donors:** MacBox GDK #16 (Apple9 clear 0x100); ForjaVI (docs/BENCHMARKS-M2PRO.md) | **Rel:** `bn-shared-wave64-hwrt-ir`

### Tier 3 — Auxiliary Offload

#### `pat-mach-audio-xma` — Mach-promoted Opus/DSP audio offload + 60 ms XMA decode-ahead & 50 ms dry-hold
- Mac-Verified | Low | M1-M6 (Hybrid/ARM64) | `audio.rs`, `THREAD_TIME_CONSTRAINT_POLICY`
- **Impact:** Offloads Opus/DSP off render P-cores (#85) & prevents XMA underruns (60 ms ahead / 50 ms dry-hold).
- **Mechanism:** Move Opus/DSP onto Mach-promoted audio workers (#85) + larp audio.rs 60 ms XMA decode-ahead & 50 ms dry-hold.
- **Caveats:** Keep bulk audio work within E-core/QoS limits on 4-6 P-core Macs.
- **Donors:** MacBox GDK #85; gamingwithhomie/larp (audio.rs XMA buffer) | **Rel:** `pat-pe-core-qos-affinity`, `bn-native-dstorage-spin`

---

## 2. Open Bottleneck Tracker (14 Slim 3-Track Walls)

### A. Shared GPU / Metal / UMA

| ID | Wall | Attack Pointer | IDs |
| :--- | :--- | :--- | :--- |
| `bn-shared-residency-cliff` (Partial·Low-Med) | 521k+ Wire/Unwire events/8.9 s (3.4x FPS drop, 0.5-1.2 s GPU gap) >~13.7-17 GiB on 24 GB; -6.3% at 8.1 GiB. | Wire physical sections lazily on wrap_slice (-4.57 GiB) & clamp VRAM <=80-85% recommendedMaxWorkingSetSize. Move remaining sets to per-CB useResidencySet: (<=32/CB) outside remap locks. (*2-4x FPS recovery; -2 to -5 GB wired; eliminates 16 GB panics*) | `pat-residency-cliff`, `pat-evict-offlock-reaper`, `trap-residency-queue`, `hyp-pso-warm-cullfirst`, `hyp-band-step` |
| `bn-shared-aliased-uma` (Partial·Low-Med) | ~4% stale textures; Device fails 100% of aliased M4 reads; blanket ResourceAlias slows non-aliased passes (70 vs 45 us). | Scope ResourceAlias strictly to mach_vm_remap/NoCopy spans (Device elsewhere) & defer unmap until GPU completion. Guard DirectStorage PageWindow writes before detiling. (*Eliminates ~4% stale textures and silent aliased-memory corruption*) | `pat-watch-compaction`, `hyp-tiled-poolheap-alias`, `hyp-destinations-bitmask`, `trap-madvise-darwin` |
| `bn-shared-tbdr-hdr-retina` (Open·Low-Med) | Blanket ShaderWrite kills Apple5-9 compression (+18-41% cost); PQ lag 22 ms; Retina 3K OOMs 24 GB. | Pre-bind blit upgrade (pat-minimal-tex-usage), linear EDR blit (#160/planes.rs), RETINA=0 + MetalFX. (*-10 to -25 ms GPU (+20-41% FPS); -3 to -6 GB RAM; removes 40 FPS cap*) | `pat-minimal-tex-usage`, `pat-hdr-edr-compose`, `pat-retina-metalfx`, `trap-depth-mtlheap`, `trap-hdr-pq-compositor`, `dead-linear-rt-aliasing` |
| `bn-shared-samplers-mesh` (Partial·Low-Med) | 179-636 refused SM 6.6 heap shaders (>16 samplers / image_get_lod); 24-32 KiB mesh+pixel crashes Apple 9 XPC; M1/M2 cap 1,024 mesh groups. | Deduplicate samplers in Tier 2 AB (<=996 M1/M2, 500K M3-M6) + expose calculate_lod; BareMetalVI #914 cuts M3 Pro refused shaders 199->47. Set MACBOX_LINK_MESH_OVER=32768, compact attrs, split >1,024 M1/M2 grids. (*Unlocks 179-636 refused shaders & eliminates M4 Pro/Max mesh XPC crashes*) | `pat-mesh-link-32k`, `err-indirect-mesh-clamp`, `err-kk-wa19-spill` |
| `bn-shared-wave64-hwrt-ir` (Partial·Medium) | Unconditional BVH wastes 16-18 ms; emu f16 bloats SPIR-V/MSL; Wave64->32 breaks ballots (#31/#80) & denorms (#81). | Inline BVH_LANES + HWRT (#68/#468); native fp16; MACBOX_HALVES_ORDER=1 (#80) & 4-op FMin/FMax (#81). (*+40% RT FPS; 2.0-3.6x f16/compute speedup; clears night RT tint & popping*) | `pat-bvh-lanes`, `pat-native-f16-mvk`, `pat-serial-compute-direct`, `pat-wave64-halves`, `pat-rt-descriptor-remirror`, `pat-chip-msc-flags`, `err-scalar-robust-buffer`, `err-kk-wa3-ballot`, `dead-serial-compute-blanket` |
| `bn-shared-metal4-cbs-indirect` (Solved in SteamARM / MoltenVK·Medium) | Per-list MTL4CommandAllocator hits 4.5s+ stalls; sparse ExecuteIndirect wastes 2-4x GPU; serial compute blocks. | Pool allocators + Metal 4 barriers (SteamARM); compact indirect (pat-icb-indirect); SERIAL_COMPUTE=direct (#83). (*-20+ GB allocator bloat; prevents 270 MHz GPU clock-down; ~3x sparse indirect FPS*) | `pat-icb-indirect`, `dead-dense-icb-4gb-arena`, `dead-cb-oversplit-4gb-cap`, `err-kk-wa11-compiler-mt` |

### B. Native Metal / Pure ARM64

| ID | Wall | Attack Pointer | IDs |
| :--- | :--- | :--- | :--- |
| `bn-native-title-lock` (Open·Med-High) | BareMetalVI #1001 (M1 Max 32 GB): single submit thread burns 156/189 ms (82%, depth 80/96) while GPU can hit ~10-17+ FPS. | Move host work off TITLE thread onto QOS_CLASS_USER_INITIATED workers (pat-pe-core-qos-affinity), drop remap locks before host D3D12 calls, & batch CBs. (*-50 to -85 ms CPU (2-3x FPS lift toward GPU floor)*) | `pat-evict-offlock-reaper`, `hyp-mtl4-allocator-fillclose`, `err-kk-wa11-compiler-mt` |
| `bn-native-dstorage-spin` (Open·Low) | 1.7M/s spin-polls cause XNU E-core demotion; promoting 10 threads on 6 P-cores spiked <5 FPS 0% -> 11%. | Profile Sleep(0)/Sleep(1) sites (<100 us) & replace w/ os_sync_wait_on_address. Cap USER_INITIATED <= P-cores; move BCPack/Opus/DSP to QOS_CLASS_UTILITY or Mach audio workers. (*-5 to -15 ms CPU; eliminates E-core demotion & improves 1% lows*) | `pat-pe-core-qos-affinity`, `pat-mach-audio-xma`, `pat-console-insn-prepatch`, `dead-high-priority-oversub` |
| `bn-native-leaks-cold-pso` (Solved in StrongMetal / MetalVI·Low-Med) | Missing @autoreleasepool leaks 617 MiB/86s (~2 GB/min); cold PSOs stall TITLE lock 2.9 s; GPU-name-only archive keys collide (#1002). | Add @autoreleasepool on render/reaper threads, off-lock PSO compile + cull-first warm archives (pat-evict-offlock-reaper), & key archives by full state. (*Eliminates >40 GB leaks, 10.6 s hold_list stalls & 2.9 s lock convoys*) | `pat-evict-offlock-reaper`, `trap-autoreleasepool`, `trap-usb-archive`, `trap-vertex-archive`, `trap-archive-key-collision`, `hyp-pso-warm-cullfirst`, `dead-blind-eviction-quotas` |
| `bn-native-start-slow` (Open·Low to diagnose) | BareMetalVI #811 (M1 Max 32 GB): RESIDENCY_SETS=heap bimodal (5/10 slow 1.6-2.17 FPS @ 760 MHz vs 0/40 slow =1); #812 drops 2-4x ~95s. | Stay below ~13.7 GiB cliff via lazy sections + clamped VRAM & default RESIDENCY_SETS=1 on M1 Max. Ship .app Game Mode + capture macOS 27 metalperftrace --last 5m. (*Recovers 2-4x frame rate & 1,220 MHz GPU clocks in affected runs*) | `pat-residency-cliff`, `trap-residency-queue`, `trap-endresidency-unwire` |

### C. Fast Track / Hybrid Wine & PS5

| ID | Wall | Attack Pointer | IDs |
| :--- | :--- | :--- | :--- |
| `bn-ft-watch-bcpack` (Partial·Low-Med) | watch.rs leaks grow locks 5->309 ms (1-3 FPS); 96% false-dirty scans; 1-px BC7 shift; 25-28k/s clzero traps. | NMT_PAGES=1 + Tracked::drop fix + larp #1587/#1576; bcpack 1-px fix, LUTs & pre-patch (pat-console-insn-prepatch). (*-50 to -250 ms/frame freezes; 2.45x BC7 decode; clean BC7 parity*) | `pat-watch-compaction`, `pat-bcpack-bc7-shift`, `pat-bcpack-tables`, `hyp-destinations-bitmask`, `dead-upload-budget-24` |
| `bn-ft-metalvi-cbs` (Open·Medium) | ~1,500 CBs/frame + CPU texture byte hashing pins MetalVI at ~0.8 FPS (260-430 ms GPU). | Coalesce into 4-12 pass-grouped CBs/frame (under 2.0 s watchdog, nxnative #1788) w/o triggering DVFS clock-downs. Replace byte hashing w/ write-seq counters & zero-copy linear views. (*-200 to -350 ms frame time (5-15x potential lift on MetalVI)*) | `pat-watch-compaction`, `dead-cb-oversplit-4gb-cap` |
| `bn-ft-prep-mullion-deadlock` (Partial·Medium) | VIne prep 54.4 ms (from 103.2 ms) + 36-40 ms copy-backs; BetterXen/Mullion hits 8+ min ?E residency deadlocks & 16 KiB heap mismatch. | Drop xmem remap_lock before host D3D12/Mullion calls (BetterXen #880), partition watch tables per pool, & bound upload staging. (*-30 to -49 ms prep/copy-back; eliminates 8m unkillable ?E kernel hangs*) | `pat-depth-blit-readback`, `pat-residency-cliff`, `trap-mtlio-singleton`, `err-kk-wa8-rosetta-heap` |
| `bn-ft-ps5-mvk-kk` (Open·Medium-High) | 0 macOS PPSA38500 boot; >16 sampler AB (#227), primitive-restart/mesh gaps, emu f16 (173 vs 87 ms), & Rosetta 385 GiB VA hole. | Enable native f16 in MoltenVK (AnyPS5-ARM #234: 2.0x) + #240 quad_perm bit-mask broadcast; test >16-sampler / updateAfterBind on MoltenVK vs KosmicKrisp. Use macOS 27 cross-arch + FEX to skip Rosetta VA hole. (*2.0x f16 frame speed; bypasses MoltenVK descriptor/mesh/VA blockers*) | `pat-native-f16-mvk`, `pat-icb-indirect`, `trap-rosetta-va-hole`, `trap-pthread-stack` |

---

## 3. Darwin Traps, Compiler Errata & Guest Quirks

### 3A. 16 Darwin & Metal Runtime Traps

- **`trap-residency-queue`** [Critical·metal_runtime] **Kernel Wire/Unwire cliff (~13.7 GiB on 24 GB) & queue-attached MTLResidencySet** (M1-M6; macOS 15-27): 521k+ Wire/Unwire events/8.9 s (MoltenVK #2890: 3.4x drop, 83% GPU idle, 0.5-1.2 s GPU gap in MacBox #58); sysctl iogpu.wired_limit_mb does NOT move the ~13.7 GiB cliff. Queue residency costs -6.3% FPS even at 8.1 GiB. **Fix:** Clamp VRAM <=80-85% recMaxWorkingSetSize on 16 GB/Series X, use per-CB useResidencySet: (<=32/CB) off remap locks, & cut live textures.
- **`trap-autoreleasepool`** [Critical·metal_runtime] **Missing @autoreleasepool on .contents, read_texels & background PSO threads** (M1-M6; macOS 15-27): Runaway RAM leaks (617 MiB/86 s or 3.7 GB/30 m) on long-lived readback/PSO threads (~2 GB/min leak suspect). **Fix:** Wrap every MTLBuffer.contents, MACBOX_TEXTURE_BACK=1, fence waiter, & PSO/reaper job in @autoreleasepool (nxnative #195/#2714).
- **`trap-madvise-darwin`** [High·darwin_vm] **Darwin mprotect(PROT_NONE) + madvise(MADV_FREE) frees 0 bytes (+ MADV_DONTNEED / F_NOCACHE nuance)** (M1-M6; macOS 15-27): Released anonymous pools stay 100% resident (1,024 MiB dirty), -> 16-24 GB OOMs; read-once archive streams bloat unified page cache. **Fix:** Use mach_vm_behavior_set / VM_DEALLOCATE or explicit physical-page free-lists; never rely on Linux MADV_DONTNEED semantics.
- **`trap-usb-archive`** [High·darwin_vm] **External USB SSD MTLBinaryArchive copies 3.5-5 GB into RAM** (M1-M6; macOS 15-27): NSDataReadingMappedIfSafe treats USB APFS drives as unsafe to mmap, copying 3.5-5 GB archives into Malloc Large RAM. **Fix:** Open local archives w/ NSDataReadingMappedAlways (nxnative #1817: 19.0 -> 12.2 GB RAM, 4.6 -> 3.0 s boot).
- **`trap-vertex-archive`** [High·metal_runtime] **Vertex-only pipelines poison MTLBinaryArchive shards permanently** (M1-M6; macOS 15-27): Inserting a render/mesh pipeline lacking a fragment shader succeeds, then serializeToURL: fails forever for the whole shard (MacBox #44). **Fix:** Filter fragment-less PSOs before archive insertion; keep last-good shard on failure & rotate new entries to a fresh shard.
- **`trap-m3pro-depth-oom`** [High·metal_runtime] **M3 Pro (macOS 27.3) >=4096x4096 Depth clear throws OOM & macOS 27 <2^39 VA reserve** (M3,M4,M5,M6; 27): Clear-only pass on >=4096x4096 Depth32F throws kIOGPUCommandBufferCallbackErrorOutOfMemory regardless of free RAM (nxnative #2306); 27 reserves ~24 GiB inside <2^39. **Fix:** Zero large Depth16/32F via row-band blits from a 4 MiB shared zero buffer; support relocatable guest VAs crossing 2^39 (<2^40).
- **`trap-endresidency-unwire`** [High·metal_runtime] **endResidency does not unwire pages until a GPU command buffer executes** (M1-M6; macOS 15-27): endResidency leaves physical pages wired in IOGPU until a GPU CB executes (llama.cpp #25937), spiking RAM on arena teardown. **Fix:** Drain a lightweight GPU CB immediately after arena eviction or residency teardown.
- **`trap-mtlio-singleton`** [Critical·metal_runtime] **Multiple MTLIOCommandQueue instances silently deadlock IOGPU** (M1-M6; macOS 15-27): Recreating MTLIOCommandQueue on resets silently deadlocks Apple IOGPU: completion handlers never fire w/ zero error (ImmersiveMap, Nov 2026). **Fix:** Enforce strictly ONE process-lifetime singleton MTLIOCommandQueue per MTLDevice.
- **`trap-pthread-stack`** [High·darwin_vm] **Secondary macOS pthreads default to 512 KiB stack (shader compiler crash)** (M1-M6; macOS 15-27): Secondary pthreads default to 512 KiB stack, crashing deep SPIRV-Cross/NIR/DXIL CFG recursion (MoltenVK #2907). **Fix:** Standardize worker pthreads to 8-16 MiB virtual stacks (pthread_attr_setstacksize) & cap MTLCompilerService workers to 2-3 on 16 GB.
- **`trap-depth-mtlheap`** [High·metal_runtime] **Persistent Depth/Stencil textures in MTLHeap cause driver instability** (M1-M6; macOS 15-27): Persistent Depth/Stencil textures inside MTLHeap cause driver instability & render corruption (MoltenVK #2916). **Fix:** Use dedicated MTLDevice allocs for persistent Depth/Stencil & MTLStorageModeMemoryless for intra-pass depth.
- **`trap-hdr-pq-compositor`** [High·metal_runtime] **Raw HDR10 PQ 22 ms macOS compositor trap & Metal 4 ObjC double-init object leak** (M1-M6; macOS 15-27): Raw HDR10 PQ swapchains hit a 22 ms compositor path (vs 6-8 ms); ObjC double-init after new in Metal 4 bridges leaks millions of objects (Mesa !43640). **Fix:** Blit HDR10 PQ + UI -> linear FP16 BT.2020 EDR (MVK_HDR_LINEAR=1); audit Metal 4 ObjC wrappers for single alloc/init.
- **`trap-rosetta-va-hole`** [High·darwin_vm] **Rosetta 2 385 GiB unmappable VA hole & macOS 26 8 GB __PAGEZERO collision** (M1-M6; 26,27): Rosetta 2 reserves ~385 GiB (0xFC0000000-0x6FFFFFFFFF), crashing MAP_FIXED console allocs (shadPS4 #4157); 26 dyld at 6 GiB breaks 8 GB __PAGEZERO (mach9 9e13d792). **Fix:** Target native ARM64 (27 cross-architecture-support: 4 KiB + <4 GiB VA + HW TSO, or AOT+FEX); keep __PAGEZERO 26 compatible.
- **`trap-archive-key-collision`** [High·metal_runtime] **GPU-name-only MTLBinaryArchive key collision across builds/flags (BareMetalVI #1002)** (M1-M6; macOS 15-27): GPU-name-only MTLBinaryArchive keys let incompatible shader variants/flags collide over builds (BareMetalVI #1002). **Fix:** Key archives by GPU + macOS/Metal version + shader-option hash; use MACBOX_METAL_ARCHIVE_READ_ONLY=1 (MacBox #86) in A/B runs.
- **`trap-rosetta-smc-dczva`** [Critical·silicon_uarch] **No Rosetta 2 runtime SMC patching & no unconditional ARM64 dc zva for 64-byte clzero** (M1-M6; macOS 15-27): Runtime SMC under Rosetta 2 crashes/stales JIT blocks; lowering 64B x86 clzero to ARM64 dc zva zeroes 128B, corrupting adjacent 64B. **Fix:** Pre-patch statically at PE load from instruction boundaries; lower AOT clzero to two 128-bit NEON stp qScratch, qScratch stores (never clobbering v0/xmm0).
- **`trap-cacheline-128`** [Medium·silicon_uarch] **128-byte L2 cache line vs x86 align(64) false sharing** (M1-M6; macOS 15-27): L2 cache lines are 128 bytes vs x86 64 bytes; align(64) atomic stripes false-share over pairs. **Fix:** Pad contended atomic stripes & per-thread slots w/ align(128).
- **`trap-mtl4-unretained`** [Critical·metal_runtime] **MTL4CommandBuffer unretained resource references & bare gpuAddress page faults** (M1-M6; 26,27): MTL4CommandBuffer does NOT retain referenced resources; bare MTLBuffer.gpuAddress pointers page-fault unless explicitly resident. **Fix:** Track per-CB resource lifetimes explicitly w/ MTLResidencySet / completion-handler fence rings before releasing host objects.

### 3B. 18 Apple Metal / RDNA2 Compiler Errata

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
| `err-apple7-10-ftz-subnormal` | `Apple7-10 (M1-M5) FP32 FTZ Exponent Guard` | M1,M2,M3,M4,M5 (macOS 15-27) | M1-M5 (Apple7-10) lack full FP32 denormal parity, breaking naive bit-level non-zero/FTZ checks. | Test ((as_type<uint>(x) & 0x7F800000u) != 0u) explicitly in MINMAX_NONZERO & LEGACY_NEUTRAL. |
| `err-loop-header-barrier` | `Post-Dominator Loop-Header Barrier Deadlock (branch_regions)` | M1-M6 (macOS 15-27) | Naive post-dominator barrier placement sinks barriers into divergent loop headers (2.0 s GPU watchdog). | Use structured branch_regions uniformity so barriers never enter non-uniform loop headers. |
| `err-vinterp-p2-f16` | `VOP3 omod / clamp / opsel dst-high on f16 Interpolation` | M1-M6 (macOS 15-27) | VOP3 omod/clamp/opsel dst-high around f16 interpolation corrupts packed 16-bit lane halves. | Apply omod/clamp to scalar half first, then insert into low/high 16-bit lane preserving sibling half. |
| `err-made-partial-one-round-f64` | `16-bit partial() Writes, Empty-EXEC, one_round Uniformity & No Metal FP64` | M1-M6 (macOS 15-27) | 16-bit partial() clobbers sibling half under empty EXEC; one_round breaks divergent loop exits; no Metal fp64. | Preserve inactive 16-bit halves, skip one_round uniformity on divergent exits, emulate/reject ActiveF64. |

### 3C. 6 Xbox 1.0.2.1 Clean-Room Guest Quirks

| ID | Symbol | Symptom | Clean-Room Fix |
| :--- | :--- | :--- | :--- |
| `guest-range-allocator` | `16-bit range allocator (hooks.rs / xmem #466)` | Worker threads race on 16-bit range allocator & wrap on -1 sentinel OOB. | Protect range allocator state w/ synchronization & guard -1 sentinel returns before indexing (larp hooks.rs / VIctory-xmem #466). |
| `guest-unheld-instance-probe` | `Unbounded instance-map finish probe (heap_events.rs)` | Unbounded instance-map finish-probe spin loop when GPU fences lag CPU polling. | Drive & bound instance-map probe completion deterministically from tracked GPU fence events (larp heap_events.rs). |
| `guest-audio-mix-lock-leak` | `Audio output init failure mixer-lock leak (hooks.rs)` | Failed audio output init returns holding mixer lock -> ~15 s crash. | Release the mixer mutex cleanly on failed audio output init paths or fall back to a silent null output endpoint (larp hooks.rs). |
| `guest-bvh-formats` | `BVH Format 53 / Format 16 / 0xC0 TLAS mask / PrebuildInfo scratch (rt.rs)` | Format 53 vertex stride sets bit-15 -> corner-swap bounds corruption, Format 16 uses a quantized 32-byte header, TLAS flags require 0xC0 masking, & PrebuildInfo scratch <256 B under-allocates Metal AS scratch. | Mask off bit-15 on Format 53 stride w/o corner swap, decode Format 16's 32-byte quantized header, mask TLAS instance flags w/ 0xC0, & clamp PrebuildInfo scratch size w/ .max(256) (larp rt.rs). |
| `guest-affinity-masks` | `Hardcoded SetThreadGroupAffinity masks (placement.rs)` | Pins 5 recording threads to cores 8..12 & video to 1 core, breaking E/P-core scheduling. | Intercept SetThreadGroupAffinity & replace console core-bitmask pinning w/ Darwin QOS_CLASS_USER_INITIATED (<= P-core count) & QOS_CLASS_UTILITY (larp placement.rs + cpus.rs). |
| `guest-hdr-plane-order` | `HDR swapchain plane presentation order (planes.rs)` | HDR mode may submit UI overlay plane before HDR10 PQ scene plane. | Identify scene vs UI planes by format/role rather than submission index before running the single-pass PQ + premultiplied UI -> linear FP16 BT.2020 EDR blit (larp planes.rs). |

---

## 4. Apple7 (M1) -> Apple11 (M6) Silicon Limits

| ID | Feature | M1 | M2 | M3/M4 | M5 | M6 | Impact |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `lim-64bit-atomics` | **64-Bit Atomics (buffers & RG32Uint)** | SW only | HW ulong min/max | Full HW | Full HW | Full HW | M2 runs 64-bit culling/visibility min/max natively on macOS; M1 needs >=2^20 lock table or 2-pass 32-bit. |
| `lim-forward-progress` | **Compute Forward Progress Guarantee** | No | No | No | No | YES | Never use cross-workgroup GPU busy-wait/spinlocks on M1-M5; safe natively on M6 (Apple11). |
| `lim-fp32-denorm-inf-nan` | **FP32 Denormals & Vertex INF/NaN** | No | No | No | No | YES | M6 achieves full IEEE-754 RDNA2 parity; M1-M5 require explicit ftz/NaN guards. |
| `lim-mesh-threadgroups` | **Max Mesh Shader Threadgroups / Grid** | 1,024 | 1,024 | 1,048,575 | 4,194,303 | 4,194,303 | Critical M1/M2 trap: split or batch console mesh grids exceeding 1,024 groups on M1/M2. |
| `lim-indirect-mesh-icb` | **Indirect Mesh Draws & ICB Mesh** | No | No | HW Native | HW Native | HW Native | M1/M2 need CPU readback or compute lowering for ExecuteIndirect mesh draws. |
| `lim-samplers-ab-stage` | **Max Samplers in Argument Buffer / Stage** | 996 | 996 | 500,000 | 500,000 | 500,000 | Direct slot cap is 16 (incl. constexpr MSL samplers) on all chips; deduplicate AB samplers <=996 on M1/M2. |
| `lim-query-tex-lod` | **Query Texture LOD (image_get_lod)** | Check prop | HW Native | HW Native | HW Native | HW Native | Unlocks 65/87 refused SM 6.6 heap pixel shaders in BetterXen #878. |
| `lim-sampler-minmax-bias` | **Sampler Min/Max Reduction & LOD Bias** | Shader emu | Shader emu | Shader emu | HW Native | HW Native | M5/M6 natively accelerate D3D12 Hi-Z min/max samplers and MipLODBias. |
| `lim-depth-bounds-vertex-pull` | **Depth Bounds Test & Pre-Raster Vertex Pull** | No | No | No | HW Native | HW Native | Native D3D12 OMSetDepthBounds & GetAttributeAtVertex on M5/M6. |
| `lim-universal-compression` | **Universal Texture Compression (Compute)** | RT only | RT only | RT only | RT + Compute | RT + Compute | M1-M4 lose lossless compression if shaderWrite is set on RTs; M5/M6 compress compute writes too. |
| `lim-msaa-tex2d-imageblock` | **Max MSAA / 2D Texture / Imageblock** | 4x / 16K / 128K | 4x / 16K / 128K | 4x / 16K / 256K | 8x / 32K / 256K | 8x / 32K / 256K | Reject 8x MSAA PSOs before compile on M1-M4 (Mullion #34); M3+ doubles tile imageblock. |
| `lim-max-residency-sets` | **Max Residency Sets per Queue or CB** | 32 | 32 | 32 | 32 | 32 | Hard ceiling when designing per-CB useResidencySet: partitioning. |
| `lim-render-encoder-barrier-rtmesh` | **Render Encoder Barrier & RT+Mesh Mix** | Forbidden | Forbidden | Forbidden | Forbidden | Forbidden | No fragment/tile/RT barrier inside MTLRenderCommandEncoder (use pass break or [[color(n)]]); no RT function pointers in mesh pipelines. |

---

## 5. Verified Dead Ends (24)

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
- **`dead-pc-vram-scaffolding` Copying discrete-PC VRAM/PCIe scaffolding (shadow.rs, 80% VRAM->RAM spillover, 256 MiB sparse buffers, 256 GB caches, dynamic stream-pool shrink)** (gamingwithhomie/larp UMA architecture audit): Shadowing/staging/80% spillover duplicate DRAM into the ~13.7 GiB cliff; dynamic stream-pool shrink causes 10k+ retries/frame. **Lesson:** Use MTLStorageModeShared <4 GiB, tiled MTLHeaps + startup band step, <=8 GiB F_NOCACHE caches. Instead see: `pat-residency-cliff`, `hyp-band-step`, `hyp-destinations-bitmask`
- **`dead-8-rec-threads-madvise` Scaling recording threads 5 -> 8 on 4-6 P-core Macs or porting DiscardVirtualMemory to madvise(MADV_FREE)** (ForjaVI & nxnative Darwin tests vs larp subrender.rs/streamed.rs): 8 threads oversubscribe 4-6 P-core Macs; mprotect(PROT_NONE)+madvise(MADV_FREE) frees 0 B on Darwin. **Lesson:** Cap recording threads <= P-cores; reclaim CPU-only pages via 16 KiB mmap(PROT_NONE, MAP_FIXED). Instead see: `pat-pe-core-qos-affinity`, `trap-madvise-darwin`
- **`dead-unthrottled-span-prune` Unthrottled per-refresh span pruning (SPAN_PRUNE=1)** (BareMetalVI #1005): Adds ~137 ms CPU/frame once tracked spans exceed IDLE_SPANS by rescanning every refresh. **Lesson:** Rate-limit or bucket-index span pruning incrementally. Instead see: `hyp-destinations-bitmask`, `pat-watch-compaction`
- **`dead-blind-eviction-quotas` Blind eviction quotas counting non-evictable or subsumed live entries** (BareMetalVI #8 & MacBox #84): COLD_HEAP_EVICT killed live bindless textures; budget.live counted RTs/depth; MacBox #84 burned quota on subsumed spans (~1 GB cold). Fixed in MacBox #87 (Alexander-Gerontas, filiph07 M4 Pro 24 GB) filtering live/pinned spans before max_evict. **Lesson:** Gate eviction on GPU/bindless read marks & exclude RTs/depth & subsumed spans. Instead see: `pat-evict-offlock-reaper`, `hyp-root-indexed-residency`
- **`dead-legacy-finite` Unchecked LEGACY_FINITE / forcing finite-only FP math globally** (gamingwithhomie/larp (levers.rs audit)): Global finite-only math breaks shaders relying on NaN/Inf propagation in lighting/tonemapping. **Lesson:** Use guarded LEGACY_NEUTRAL / MINMAX_NONZERO or per-MRT colour-guard clamping. Instead see: `hyp-shader-micro-levers`, `hyp-fnconst-colour-guard`
- **`dead-tile-balance-cap` Arbitrary tile/work-balance cap on compute & render scheduling** (gamingwithhomie/larp scheduling audit): Artificial tile/work-balance caps starve active passes & add jitter w/o lowering peak GPU ms. **Lesson:** Use P/E-core QoS budgeting & frame-leased allocators instead. Instead see: `pat-pe-core-qos-affinity`, `hyp-mtl4-allocator-fillclose`
- **`dead-dstorage-same-hash` Skipping DirectStorage / BCPack requests solely on matching source hash** (gamingwithhomie/larp (dstorage/store.rs audit)): Skipping uploads on matching source hash alone leaves stale/mismatched destination mips/views. **Lesson:** Key caches on decoder version + full destination descriptor/mip identity. Instead see: `pat-bcpack-bc7-shift`, `hyp-destinations-bitmask`
- **`dead-clamp-mesh-65535` Blindly clamping indirect mesh dispatches to 65,535 or dropping (n,0,0) records** (MacBox #66 & Apple Feature Tables): Dropping (n,0,0) creates black sand (M4 Max/M5 Pro); 65,535 exceeds M1/M2 1,024-group mesh cap. **Lesson:** Use indirect.rs::guard() preserving (n,0,0)->(n,1,1) & split >1,024 M1/M2 grids. Instead see: `hyp-indirect-watchdog-clamp`, `err-indirect-mesh-clamp`, `lim-mesh-threadgroups`
- **`dead-quad-targetset-prewarm` Exhaustive Cartesian quad / render-target-set prewarming (6,924 redundant PSOs)** (gamingwithhomie/larp (pipeline/make.rs)): Cartesian quad/target-set prewarm bloats to 6,924 PSOs, wasting GBs RAM & startup minutes. **Lesson:** Deduplicate exact quad keys (~451) + prewarm-drop/skip-on-disk. Instead see: `hyp-pso-warm-cullfirst`
- **`dead-watchdog-kill` Disabling or killing the title/GPU hang watchdog instead of fixing blocking locks** (BetterXen #879 & BareMetalVI lock audits): Disabling hang watchdogs turns lock stalls into silent unkillable ?E kernel freezes. **Lesson:** Fix lock ordering (drop remap_lock before D3D12) & clamp corrupt indirect counts. Instead see: `bn-ft-prep-mullion-deadlock`, `bn-native-title-lock`, `hyp-indirect-watchdog-clamp`
- **`dead-console-bvh-rehydrate` Rehydrating/caching raw console-layout BVH blobs across frames without invalidation** (gamingwithhomie/larp (rt.rs) & MacBox #71): Reusing raw console BVH blobs breaks AS pointers & triggers night RT green tint or faults. **Lesson:** Decode Format 16/53, run batched Metal AS compaction + xmem #429 invalidation, enable missed_va. Instead see: `hyp-xbox-bvh-hwrt`, `guest-bvh-formats`, `pat-rt-descriptor-remirror`
- **`dead-lazy-physical-sections` Lazy physical-section residency & 64 MiB chunk splitting** (MacBox #58/#94 (filiph07, M4 Pro 24 GB)): Lazy physical-section residency & 64 MiB chunking failed: 63/63 chunks of 3,977 MiB section mapped a page in 60 s. **Lesson:** Do not split physical sections lazily; cut the 5.6 GB live texture/RT bucket or step residency bands instead. Instead see: `hyp-band-step`, `hyp-tiled-poolheap-alias`
- **`dead-float-emu-plain-m1` Blanket FLOAT_EMU=plain stripping denormals, signed-zero & sin/cos on M1** (ForjaVI #13 (Animacustoms, M1 Max 32 GB)): VICTORY_FLOAT_EMU=plain (stripping denormal flush, signed-zero min/max, sin/cos reduction) gave 0% gain (13.17 vs 13.20 FPS) as Metal folds them cheaply; only v_mul_legacy_f32 (+5%) mattered. **Lesson:** Target v_mul_legacy_f32 specifically rather than blanket-stripping cheap Metal float ops. Instead see: `hyp-shader-micro-levers`

---

## 6. Quarantined PC->Mac Hypotheses & Moonshots (17 — A/B Required)

### Tier 2 — PC->Mac Hypotheses `[PC-Proven / Mac-Untested]`

#### `hyp-readers-opt-ir` — O(N) Readers::of (>50% shader xlat speedup) + 6-pass exact IR cleanup (opt.rs) [PC-Proven / Mac-Untested]
- Medium | M1-M6 | **PC Anchor:** >50% shader translation CPU speedup on larp PC builds.
- **Expected:** -30 to -55% cold xlat CPU ms & smaller MSL/AIR. | **Mech:** Linear O(N) Readers::of pass + DEAD, FOLD, REUSE, FACTS, LOADS, FIXED passes. VIctory-xmem #399 eliminates per-block allocs & SipHash in bitcode::opt.
- **Caveats:** Never promote title SRVs to FIXED in buffer-writing shaders.
- **1h Test:** ~26k shader translate+compile A/B M4/M5 + 1h checksum parity.

#### `hyp-wave64-simd32-stack` — wave_local SIMD32 prover + symbolic whole-wave wave.rs + loop-aware made.rs/alike.rs [PC-Proven / Mac-Untested]
- Medium-High | M1-M6 | **PC Anchor:** Collapses Wave64 LDS emulation to native Wave32 on larp.
- **Expected:** Lower compute/RT GPU ms via native Metal simd_* ops. | **Mech:** wave_local (scalar_made/lds_left_out/half_atoms) + loop-aware made.rs/alike.rs + symbolic wave.rs -> simd_*.
- **Caveats:** Keep pat-wave64-halves if incomplete; guard divergent ballots (err-kk-wa3-ballot) & 16-bit partial()/one_round (err-made-partial-one-round-f64).
- **1h Test:** 371+ shader suite + 1h M4 Max / M5 Pro world+RT A/B for GPU ms & popping.

#### `hyp-unspill-deadwave` — SGPR-spill web virtualization (ir.rs::unspill) & dead-wave-safe s_cbranch_execz stripping [PC-Proven / Mac-Untested]
- Medium | M1-M6 | **PC Anchor:** SGPR-spill virtualization & proven-safe s_cbranch_execz stripping in larp.
- **Expected:** Prevents EXEC==0 2.0 s GPU watchdog hangs & cuts register pressure. | **Mech:** ir.rs::unspill + site_pairs; strip s_cbranch_execz only when stalls/ways/unfit rule out EXEC==0 loops.
- **Caveats:** Unsafe stripping trips 2.0 s GPU watchdog; verify M1/M2 spills (err-kk-wa19-spill).
- **1h Test:** 1h heavy compute/RT stress on M1/M2 & M4/M5 confirming 0 watchdog resets.

#### `hyp-pso-warm-cullfirst` — Prewarm-drop graphics PSOs + LARP_WARM=used + compute-first + quad dedup + cullfirst.rs + STUCK_LEFT [PC-Proven / Mac-Untested]
- Low-Med | M1-M6 | **PC Anchor:** -11.7 GB RAM (~95k idle gfx PSOs), -43-47 s boot, quad dedup 6,924->~451 on PC.
- **Expected:** -3 to -11 GB PSO RAM on 16-24 GB & faster warm boot/culling. | **Mech:** Split warm archive load into cull-first pass + deferred variant compile; hash pipeline keys w/o colliding sampler/RT state.
- **Caveats:** Filter fragment-less PSOs (trap-vertex-archive); NSDataReadingMappedAlways; 1 MTL4Compiler; 8-16 MiB stacks + @autoreleasepool.
- **1h Test:** 1h cold/warm boot & world A/B on 16 GB M4/M5 tracking resident RAM, boot s & 0 DoF/foliage loss.

#### `hyp-descriptor-lock-shatter` — 64-stripe align(128) locks + AtomicU8/AtomicU64 descriptors + epoch ring + gpuAddress & Ranged filter [PC-Proven / Mac-Untested]
- Medium-High | M1-M6 | **PC Anchor:** Shatters descriptor lock contention in larp host.rs & stage.rs.
- **Expected:** Cuts 32+ ms/frame descriptor cost inside BareMetalVI's ~110-156 ms TITLE lock. | **Mech:** Replace global descriptor-table mutex w/ striped/sharded read-mostly tables + copy-on-write slot spans (xmem #304).
- **Caveats:** MANDATORY: MTL4CommandBuffer does NOT retain resources and bare gpuAddress STILL faults unless backing MTLBuffers are in CB/queue MTLResidencySet (trap-mtl4-unretained).; Use align(128) (trap-cacheline-128).
- **1h Test:** 1h A/B on BareMetalVI/VIne verifying descriptor ms, 0 GPU page faults, & clean epoch reclamation.

#### `hyp-mtl4-allocator-fillclose` — Per-thread frame-leased MTL4CommandAllocator Taken/Lease pooling + close-time transient fills [PC-Proven / Mac-Untested]
- Medium | M1-M6 | **PC Anchor:** Taken/Lease allocator pooling (allocators.rs) + close-time transient fills (fillclose.rs).
- **Expected:** -20+ GB Metal 4 allocator bloat & -50 to -85 ms parallel submit CPU. | **Mech:** Frame-lease MTL4CommandAllocator per thread (drop empty CBs, reset post-GPU) + recording-thread fills at close.
- **Caveats:** Avoid CB over-splitting (57->92 CBs clocked M1 Max down, #1000); MTL4CommandBuffer does not retain resources.
- **1h Test:** 1h A/B on BareMetalVI/Mullion tracking allocator MB, CBs/frame, GPU MHz & submit ms.

#### `hyp-tiled-poolheap-alias` — Physical-page-overlap tiled heap aliasing in MTLHeapTypePlacement (poolheap.rs) [PC-Proven / Mac-Untested]
- Medium | M1-M6 | **PC Anchor:** -63.9% alias-pool RAM (1,072->387 MiB on 530 active; -1.17 GiB on 644) keeping tiled layout.
- **Expected:** -0.5 to -1.2 GiB transient pool RAM on 16-24 GB preserving TBDR. | **Mech:** Pack tiled textures in MTLHeapTypePlacement (+ makeAliasable()) sorted largest-first using guest 64 KiB page-overlap shares[i][j].
- **Caveats:** Exclude persistent Depth/Stencil from MTLHeap (trap-depth-mtlheap); scope ResourceAlias to aliased spans; 16 KiB Rosetta align.
- **1h Test:** 1h 16-24 GB driving A/B tracking pool wired MB, TBDR FPS & 0 alias glitches.

#### `hyp-band-step` — Startup engine streaming band step -1/-2 (cardmem.rs) instead of backend mip-drop [PC-Proven / Mac-Untested]
- Low-Med | M1-M6 | **PC Anchor:** ~75% less nearby streamed-texture RAM per band step in cardmem.rs (0 mip corruption).
- **Expected:** 2-4 GB texture relief on 16-24 GB below ~13.7 GiB cliff. | **Mech:** Step title texture streaming band down 1-2 levels at startup so engine manages views coherently.
- **Caveats:** NEVER shrink stream budget dynamically at runtime (10k+ retries/frame); disclose 16 GB visual tradeoff.
- **1h Test:** 1h 16 GB M4/M5 driving A/B tracking wired peak, retries/frame & 0 corrupt mips.

#### `hyp-movrel-waterfall` — Single-block M0-relative VGPR waterfall collapsing (resource.rs::waterfall) [PC-Proven / Mac-Untested]
- Medium | M1-M6 | **PC Anchor:** Collapses single-block M0-relative VGPR waterfalls (resource.rs::waterfall) + #780.
- **Expected:** Removes per-lane waterfall serialization in dynamic-indexed shaders. | **Mech:** Collapse single-block M0-relative VGPR indexing into direct/tree-lowered selects pre-MSL.
- **Caveats:** Audit loop side effects; watch M1/M2 array spills (err-kk-wa19-spill).
- **1h Test:** 1h foliage/compute dynamic-indexing A/B on M1/M2 & M4/M5 checking GPU ms & 0 spills.

#### `hyp-shader-micro-levers` — Dataflow-scoped s_barrier UAV fences (levers.rs) + Apple-hardened MINMAX_NONZERO, BFE_NATIVE & LEGACY_NEUTRAL [PC-Proven / Mac-Untested]
- Low-Med | M1-M6 | **PC Anchor:** Dataflow s_barrier UAV fences (levers.rs) + MINMAX_NONZERO, BFE_NATIVE, LEGACY_NEUTRAL.
- **Expected:** Fewer intra-shader UAV stalls & leaner min/max/bitfield ALU. | **Mech:** Emit s_barrier only on dataflow write->read edges (keep reads dirty) + Apple-hardened micro-levers.
- **Caveats:** M1-M5 FTZ needs (bits & 0x7F80_0000)!=0 check (err-apple7-10-ftz-subnormal); MSL extract_bits UB >32 (err-msl-extract-bits-ub); keep exposure order.
- **1h Test:** Shader suite + 1h M4/M5 world A/B checking 0 white frames & bit-exact BFE/min-max.

#### `hyp-indirect-watchdog-clamp` — Reactive compute clamp (indirect.rs::guard()) + barrier widening (barriers.rs::Read::widen) [PC-Proven / Mac-Untested]
- Low-Med | M1-M6 | **PC Anchor:** Compute guard (indirect.rs::guard()) zeroing draws >=1<<23 & mesh >65535, keeping (n,0,0)->(n,1,1).
- **Expected:** Stops corrupt indirect counts from tripping 2.0 s GPU watchdog w/o black sand. | **Mech:** Run indirect.rs::guard() compute clamp pre-consumer + barriers.rs::Read::widen, preserving (n,0,0)->(n,1,1) (#66).
- **Caveats:** Never drop valid (n,0,0) mesh records (err-indirect-mesh-clamp); M1/M2 cap mesh at 1,024 groups (dead-clamp-mesh-65535).
- **1h Test:** 1h near-camera sand + dense-world A/B on M4 Max & M5 Pro checking 0 watchdog kills & 0 black sand.

#### `hyp-destinations-bitmask` — 32-bucket bitmask interval index + mutex-free heaps (heaps.rs) + 8 GiB F_NOCACHE BCPack cache [PC-Proven / Mac-Untested]
- Low-Med | M1-M6 | **PC Anchor:** 32-bucket bitmask BTreeMap (destinations.rs), mutex-free heaps.rs, & ring BCPack store.rs.
- **Expected:** Cuts watch/prune CPU ms, removes CreateHeap stalls from lock, turns repeat decodes into pread+memcpy. | **Mech:** 32-bucket bitmask interval index + mutex-free CreateHeap/drop in @autoreleasepool (fullest-heap-first) + 8 GiB F_NOCACHE ring BCPack cache on QOS_CLASS_UTILITY.
- **Caveats:** Cap disk store <=8 GiB F_NOCACHE (never 256 GB PC default); benchmark vs macOS page cache + pat-bcpack-tables; avoid dead-dstorage-same-hash.
- **1h Test:** 1h fast-driving A/B on 16-24 GB M4/M5 checking watch/prune ms, heap stalls, SSD writes & p99.

### Tier 3 — Apple Silicon Moonshots `[Moonshot Hypothesis]`

#### `hyp-root-indexed-residency` — Draw-time CPU bindless resolution (RootIndexedView) feeding exact LRU read marks & per-CB residency [Moonshot Hypothesis]
- High | M1-M6 | **PC Anchor:** Targets BareMetalVI #8 (live bindless eviction) & residency cliff via RootIndexedView.
- **Expected:** Safe 16-24 GB eviction w/ 0 killed bindless textures & tighter per-CB residency. | **Mech:** Resolve bindless indices CPU-side at draw/dispatch to feed exact Store::trim read marks & <=32/CB useResidencySet:.
- **Caveats:** Conservatively retain indirect descriptor tables; hard cap <=32 residency sets/CB.
- **1h Test:** 1h open-world driving on 16 GB M4/M5 confirming 0 evicted live bindless textures & lower wired RAM.

#### `hyp-fnconst-colour-guard` — Per-MRT MTLFunctionConstantValues Colour Guard saturating RG11B10Float/RGBA16Float exports [Moonshot Hypothesis]
- Low-Med | M1,M2,M3,M4,M5 | **PC Anchor:** Stops M1-M5 HDR +/-Inf & NaN exports from poisoning MetalFX Temporal history.
- **Expected:** Eliminates NaN/Inf black squares in MetalFX Temporal & bloom w/ 0 cost on R32Float. | **Mech:** Per-MRT MTLFunctionConstantValues clamps +/-Inf/NaN on RG11B10Float/RGBA16Float & compiles out on R32Float.
- **Caveats:** Needed on Apple7-10 (M1-M5); M6 has full IEEE-754 vertex Inf/NaN parity.
- **1h Test:** 1h MetalFX + HDR night A/B on M1-M5 checking MTL_HUD_ENABLED=1 NaN flags & GPU ms.

#### `hyp-xbox-bvh-hwrt` — Complete batched HWRT builder on M3-M6 MTLAccelerationStructure (4 MiB MTLHeap slabs) [Moonshot Hypothesis]
- High | M3,M4,M5,M6 | **PC Anchor:** MacBox #68 (M4 Max, 13 shaders) + VIctory-xmem #468 / ReVIctory #80 DXR 1.1 HWRT; eliminates software BVH traversal overhead.
- **Expected:** Major RTGI/reflection speedup over software BVH on M3-M6 HWRT. | **Mech:** Intercept title AS builder calls, build native MTLAccelerationStructure (shadow BLAS/TLAS), & swap ray-query compute shaders to Metal intersection queries.
- **Caveats:** M3-M6 only; NEVER use Metal 4 Sparse Buffers on MTLAccelerationStructure (rejected #35); pair with missed_va & #920/#429 fences.
- **1h Test:** 1h indoor/night RT A/B on M4 Max & M5 Pro vs pat-bvh-lanes FPS, BLAS MB & 0 night tint.

#### `hyp-rrdecode-metalfx-denoised` — G-buffer decode compute pass (rrdecode.rs) -> Apple MTLFXTemporalDenoisedScaler [Moonshot Hypothesis]
- High | M3,M4,M5,M6 | **PC Anchor:** G-buffer decode compute pass (rrdecode.rs) -> MTLFXTemporalDenoisedScaler.
- **Expected:** Offloads software RT denoising onto Apple MetalFX / M5 Neural Accelerators. | **Mech:** Decode normal/roughness/albedo (rrdecode.rs), intercept pre-composite noisy RT buffers, wire camera matrices + jitter/MV to MTLFXTemporalDenoisedScaler / MTL4FXTemporalDenoisedScaler.
- **Caveats:** Requires pre-composite noisy RT interception + exact camera-matrix/jitter/MV wiring; validate with MTL_HUD_ENABLED=1.
- **1h Test:** 1h RT-on camera-pan A/B on M4 Max & M5 Pro checking GPU ms & ghosting under MTL_HUD_ENABLED=1.

#### `hyp-posfetch-a10-vertexpull` — UMA zero-copy BLAS vertex reads vs perPrimitiveDataBuffer + Apple10 pre-raster vertex pull & BETWEEN_DRAWS [Moonshot Hypothesis]
- Medium | M3,M4,M5,M6 | **PC Anchor:** UMA zero-copy BLAS reads vs perPrimitiveDataBuffer (posfetch.rs) + Apple10 vertex pull & BETWEEN_DRAWS.
- **Expected:** Cuts BLAS vertex duplication on UMA & accelerates vertex fetch on M5/M6. | **Mech:** Track BLAS prebuild/compacted MiB via posfetch.rs; benchmark UMA zero-copy vs perPrimitiveDataBuffer; test GetAttributeAtVertex & BETWEEN_DRAWS pass audit on M5/M6.
- **Caveats:** Pre-raster vertex pull is Apple10+ (M5/M6) only; avoid BETWEEN_DRAWS splits causing DVFS clock-down.
- **1h Test:** 1h RT + geometry A/B on M5 Pro/Max measuring BLAS MiB, GPU ms & pass splits.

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

### Instrumentation Recipes

- **`diag-framewaits-sleep` (Guest Sleep(ms) Return-Address Profiler (larp framewaits.rs pattern)):** Log (caller_site, calls, asleep_ms, tight_loop_gap<100us) per frame — 60-line interceptor exposing every guest Sleep(0)/Sleep(1) tight-poll loop causing XNU E-core demotion (BareMetalVI #953) before converting to os_sync_wait_on_address.
- **`diag-passes-between-draws` (MTLRenderCommandEncoder Break Taxonomy & BETWEEN_DRAWS Audit (larp passes.rs)):** Count encoder closes by reason (copy, resolve, compute, alias, indirect, BETWEEN_DRAWS) + GPU MHz — Identifies avoidable TBDR tile store/load splits before merging encoders, while guarding against CB over-splitting DVFS clock-downs (BareMetalVI #1000).
- **`diag-posfetch-accounting` (BLAS Prebuild/Compacted MiB & Vertex-Read Accounting (larp posfetch.rs)):** Track BLAS prebuild_mib, compacted_mib, scratch_mib, and zero-copy vs perPrimitiveDataBuffer vertex-read bytes per frame — Measures real Apple UMA memory savings and vertex-fetch bandwidth before enabling perPrimitiveDataBuffer or Apple10 pre-raster vertex pull.
