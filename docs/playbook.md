# MetalWatch-VI — Apple Silicon Porting Playbook & Bottlenecks

> Cross-project Metal 3 / Metal 4, Apple7–Apple11 (M1–M6), Darwin Mach VM & UMA engineering dossier for Xbox Series X|S (1.0.2.1) and PS5 (PPSA38500) compatibility runtimes on macOS.

- **Live HTML Page:** https://metalwatch-vi.github.io/playbook/
- **Raw Agent Endpoint:** https://metalwatch-vi.github.io/playbook.md
- **Updated (UTC):** `2026-12-06T10:55:00Z` (v1.3)
- **Cadence:** Versioned micro-updates on verified breakthroughs/corrections + weekly Deep Research delta across Apple Metal docs, KosmicKrisp, nxnative, Mullion, MoltenVK, DXMT, and tracked Mac repos.
- **Submit Verified Trick / Feedback:** https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/new?template=playbook_tip.yml
- **Policy:** Independent technical tracker. Zero game files, binaries, shaders, screenshots, videos, or download links. Public open-source metadata and user-reported hardware observations only.

## What's New in v1.3 (2026-12-06)

- Selective indirect-compute overlap verified: MacBox #83 (MACBOX_METAL_SERIAL_COMPUTE=direct) improves 18.9-21.0 -> 22.8-23.8 FPS with matching frames, and ForjaVI #13 gains +12% on M1 Max.
- Wave64-to-Wave32 accuracy & RT fixes: MACBOX_HALVES_ORDER=1 (MacBox #80) cuts horizon popping 12->1 / 16-23->4, 4-op Apple-denormal FMin/FMax (#81) restores shader parity, and missed_va descriptor re-mirroring (#71) clears #67 night RT green tint.
- First working Metal HWRT shadow-structure prototype: MacBox #68/#53 (maaalrey) mirrored batched BVH calls into MTLAccelerationStructure on M4 Max, driving 13 ray-query shaders across 5m sessions.
- Mach-promoted Opus/DSP audio offload (MacBox #85), read-only warm archive lock (#86 MACBOX_METAL_ARCHIVE_READ_ONLY=1), and instruction-aligned masked-store patching (#77 vextracti128).
- Four newly cataloged traps/bugs: BareMetalVI #1005 (SPAN_PRUNE=1 +137 ms CPU/frame), BareMetalVI #1002 (GPU-name-only archive key collision), BareMetalVI #8 + MacBox #84 (blind eviction quotas on live bindless/subsumed resources), and MacBox #66 ((n,0,0) indirect mesh clamp black sand on M4 Max & M5 Pro).

## Agent Quick-Start Protocol (Claude Code / Antigravity / Codex)

1. Check Block 1 (Quick-Win Transfers) against your repo before inventing a custom optimization — verified 10–40% wins (guarded bvh_lanes, MACBOX_NMT_PAGES=1, MACBOX_LINK_MESH_OVER=32768, depth-plane blit, Apple7/8/9 flags, off-lock PSO compile) already have working code and tests in sibling ports.
2. Audit Block 3 (Darwin Memory Traps & Apple Compiler Errata) before debugging mystery hangs, slow modes, or leaks — queue-attached MTLResidencySet kernel re-wiring, missing @autoreleasepool on .contents/readback, Darwin madvise(MADV_FREE) on PROT_NONE, vertex-only MTLBinaryArchive poisoning, and KosmicKrisp KK_WORKAROUND_* explain most macOS-only failures.
3. Respect Block 5 (Dead Ends / Verified Negative Results) so you do not burn sessions repeating proven regressions (clean-table block reuse = 0 hits, UPLOAD_BUDGET_MB=24 corruption, HIGH_PRIORITY=2 exceeding P-cores, unguarded SERIAL_COMPUTE=0 on M5/M2, naive mip-drop on mutable textures).
4. Benchmark strictly with warm A/B/B/A discipline: freeze commit, macOS build, shader-cache state, internal and output pixel dimensions, RT mode, and foreground visibility; report p50/p95/p99 native frame times (never Frame Gen), GPU ms, CPU prep ms, and memory peaks.
5. Respect epistemic tags: [Verified] = measured in PR, driver, or Apple documentation; [Conditional] = verified gain with chip/pass caveats; [Hypothesis] = grounded in primary Metal 4/driver proof, ready for A/B validation on target ports.

---

## 1. Top Cross-Repo Quick-Win Transfers (Low–Med Effort -> High Verified Gain)

### 1. Guarded bvh_lanes RT traversal (+40% RT FPS) [Verified · Effort: Low]
- **Donor:** MacBox GDK #53 (bvh.rs L223–256) (https://github.com/0xjohnnydev/macbox-gdk/pull/53)
- **Target Repos:** MacBox GDK, ForjaVI, BareMetalVI, VIvid, VIa, MetalVI
- **Measured / Expected Impact:** -16 to -18 ms GPU (+40% indoor RT FPS: 16.2–17.4 -> 22.9–24.1 FPS on M4 Max)
- **Mechanism:** Stop loading node_dwords and evaluating both bvh_box and bvh_triangle unconditionally before select. Guard node_dwords behind ty < 6 and branch is_box vs is_tri (371/371 shader tests pass).
- **Caveat:** Applies to software/inline BVH traversal paths; pair with #53 nonzero acceleration-structure SRV root binding (0 -> 34,906 ray hits).

### 2. Two-part Residency Fix: Lazy Physical Sections + Cooperative VRAM Clamp + Per-CB Residency [Verified · Effort: Low–Med]
- **Donor:** MacBox #58 (ritr1t Dec 5) + MoltenVK #2890/#2916 + nxnative #2715/#2751 (https://github.com/BareMetalVI/BareMetalVI/issues/812)
- **Target Repos:** BareMetalVI (#811/#812), StrongMetal, BetterXen (#879), VIvid
- **Measured / Expected Impact:** Avoids 521k+ kernel Wire/Unwire storms (3.4x FPS drop, 0.5-1.2 s GPU start delay) and +6.3% FPS even below the cliff
- **Mechanism:** Do NOT wire unmapped physical-memory sections at allocation (4.57 GiB in MacBox #58) - make them resident lazily on first wrap_slice; report a cooperative clamped VRAM budget (8-9 GiB on 16 GB, 12-13 GiB on 24 GB) so the title evicts assets below ~80-85% of recommendedMaxWorkingSetSize; move remaining sets off MTLCommandQueue to per-CB useResidencySet: (<=32 sets/CB).
- **Caveat:** Dec 5 MacBox #58 microtest & MoltenVK #2890 proved per-CB residency and raising sysctl iogpu.wired_limit_mb DO NOT save you once total resident bytes hit ~13.7-17 GiB on 24 GB Macs. Also BareMetalVI #811 showed heap-residency is bimodal on 32 GB M1 Max (5/10 slow at 760 MHz vs 0/40 slow with =1).

### 3. Raise mesh-pixel link threshold to Metal's real 32 KiB cap [Verified · Effort: Very Low]
- **Donor:** MacBox GDK #41 (MACBOX_LINK_MESH_OVER=32768) (https://github.com/0xjohnnydev/macbox-gdk/issues/41)
- **Target Repos:** MacBox GDK (M4 Pro/Max), ForjaVI, VIne, MetalVI
- **Measured / Expected Impact:** Drops Apple 9 mesh XPC register-allocator refusals from 2 -> 0 on M4 Max with zero compute rewrite
- **Mechanism:** Raise mesh-pixel linking threshold from 24576 to 32768 so 24–32 KiB mesh+pixel pairs compile separately instead of tripping Apple's XPC regalloc crash.
- **Caveat:** Re-verify directly on M4 Pro 20-core (#41); keep attribute compaction (MetalVI 24/24) for pipelines truly exceeding 32,768 bytes.

### 4. Cache-local BCPack BC7 tables + optional 2nd worker (2.45x) [Verified · Effort: Low–Med]
- **Donor:** MacBox GDK #55 (2444d73) + #57 zero-staging bypass (https://github.com/0xjohnnydev/macbox-gdk/pull/55)
- **Target Repos:** ForjaVI, BareMetalVI (#953), VIne, MetalVI, VIvid
- **Measured / Expected Impact:** BC7 decode 48.5 -> 77.8 -> 119.0 MB/s on M5 Max (2.45x); #57 unblocks zero-staging reads (22/22 storage tests)
- **Mechanism:** Improve decode-table cache locality first, then test parallel reconstruction; allow zero-staging reads to bypass scratch-blocked DirectStorage requests while preserving completion order.
- **Caveat:** Flat-layout variant gained 1.09x; test single-thread table layout first on 4–6 P-core Macs so nested workers never starve submission.

### 5. MACBOX_NMT_PAGES=1 + watch.rs alias leak fix & pool partitioning [Verified · Effort: Low–Med]
- **Donor:** MacBox GDK #19/#26/#58 + seedds/nxnative #2507 (https://github.com/0xjohnnydev/macbox-gdk/issues/58)
- **Target Repos:** MacBox GDK, ForjaVI, VIne, MetalVI
- **Measured / Expected Impact:** Eliminates 1–3 FPS driving freezes (20–30 FPS M4 Max) and targets 5 -> 309 ms lock growth & 96% false-dirty texture churn
- **Mechanism:** Fix Tracked::drop* and title_memory_remapped leaking ~50k orphan alias pages in g.protected; partition guard tables per memory pool, attach per-range write-sequence counters, and coalesce dirty snapshots per submit.
- **Caveat:** Audit watch.rs CPU leaks separately from residency-wiring GPU start delays (MacBox #58 Dec 5); verify MacBox #43's 3 races and apply MTL4VisibilityOptionResourceAlias ONLY to aliased spans (SteamARM Patch 04 measured Device barriers at 45 vs 70 us/pass on non-aliased work).

### 6. Ad-hoc Wine loader signing + decoupled Retina / MetalFX cap [Verified · Effort: Very Low]
- **Donor:** MacBox GDK #29/#44/#47 + WWDC26-356 (Cyberpunk 2077) (https://github.com/0xjohnnydev/macbox-gdk/pull/29)
- **Target Repos:** ForjaVI, VIne, MetalVI, BetterXen, 3r1-MetalBridge, MacBox GDK
- **Measured / Expected Impact:** Fixes MetalFX temporal GPU timeouts; saves 3–6 GB RAM & eliminates 24–36 GB Retina OOM/black screens
- **Mechanism:** Ad-hoc sign Wine loaders (codesign --force --sign -) for MetalFX Temporal; decouple internal 3D render size (720p–1080p) from CAMetalLayer 2x Retina backing scale and default Retina off below 48 GB RAM.
- **Caveat:** Use 120 Hz presentation link in fullscreen on ProMotion displays to avoid the 40 FPS cadence lock.

### 7. Chip-gated MSC & exposure flags (Apple9 0x100 + Apple7/8 M1/M2) [Verified · Effort: Very Low]
- **Donor:** MacBox GDK #16 + ForjaVI (docs/BENCHMARKS-M2PRO.md) (https://github.com/0xjohnnydev/macbox-gdk/pull/16)
- **Target Repos:** ForjaVI, VIne, MetalVI, MacBox GDK, VIvid, BetterXen
- **Measured / Expected Impact:** Fixes black/flat-colour 3D worlds across both M1/M2 (Apple7/8) and M3/M4 (Apple9) GPUs
- **Mechanism:** Clear MSC compat flag 0x100 on Apple9 (M3/M4); set VICTORY_METAL_MSC_APPLE10_FLAGS=1 and VICTORY_EXPOSURE_REALTIME=0 on Apple7/8 (M1/M2).
- **Caveat:** Keep flags strictly gated by detected MTLGPUFamily so Apple10/11 (M5/M6) paths stay unaffected.

### 8. Depth-Plane Blit + D3D11.3 Integer Clear (MB-035) + Writer-Ticket Readback [Verified · Effort: Low]
- **Donor:** MacBox #42/#46 + fix/MB-035-int-clear + Bloodborne #59 (https://github.com/0xjohnnydev/macbox-gdk/pull/42)
- **Target Repos:** ForjaVI, VIne, MetalVI, native MetalFX backends
- **Measured / Expected Impact:** 7,566 -> 0 dropped depth copies; fixes R32_UINT DoF blocks (85/85 Metal tests); writer-ticket readback cuts long frames 119 -> 78
- **Mechanism:** Blit Depth32Float_Stencil8 <-> Depth32Float via temp GPU buffer (#42); convert +inf clears on UINT32 targets to 0xffffffff per D3D11.3 5.2.3.1 (fix/MB-035); for CPU readbacks (MACBOX_TEXTURE_BACK=1), track last_writer_tick and WaitForWriter instead of global Finish() (93% of readbacks are already complete on GPU, Bloodborne #59).
- **Caveat:** Wrap readback threads in @autoreleasepool (prevents 600+ MiB/min leaks). Note Dec 4 MacBox #40 regression (tomasf M5 Max 48 GB): combining #40's 1 ms held-work poll/trap rewrite with MACBOX_TEXTURE_BACK=1 halved FPS (9-14 -> 5-8) until texback fence ordering is audited.

### 9. 60s unused texture eviction + off-lock PSO compile + HOLD_RELEASE=1 [Verified · Effort: Low–Med]
- **Donor:** MetalVI #27 (06d7678) + BareMetalVI / StrongMetal + ForjaVI (https://github.com/Aoody743/MetalVI/pull/27)
- **Target Repos:** shitisix (~2 GB/min leak), BareMetalVI (#991), MacBox GDK (#47), VIvid
- **Measured / Expected Impact:** Caps wired growth (~25–27 GB steady vs 44 GB OOM); cold compute lock holds drop 2.9 s -> 23 ms; 2h15m leak-free
- **Mechanism:** Evict unreferenced placed textures after 60s once GPU observers finish; compile cold PSOs outside the TITLE lock via a per-key future; defer object release on a serial queue with @autoreleasepool.
- **Caveat:** Never skip compute PSOs with short frame budgets (#47 breaks DoF/foliage); only insert pipelines containing a fragment stage into MTLBinaryArchive (#44).

### 10. Selective indirect-compute overlap (MACBOX_METAL_SERIAL_COMPUTE=direct) [Verified · Effort: Low–Med]
- **Donor:** MacBox GDK #83 (MACBOX_METAL_SERIAL_COMPUTE=direct) + #39 + ForjaVI #13 (https://github.com/0xjohnnydev/macbox-gdk/pull/83)
- **Target Repos:** MacBox GDK, ForjaVI, Direct Metal backends (only after per-pass barrier classification)
- **Measured / Expected Impact:** MacBox #83: 18.9-21.0 -> 22.8-23.8 FPS (matching frames); ForjaVI #13: +12% on M1 Max; M4 Pro 48 GB #39: 49.0 -> 42.3–42.7 ms GPU
- **Mechanism:** Insert compute barriers on direct dispatches while overlapping indirect dispatches until an explicit title barrier (MACBOX_METAL_SERIAL_COMPUTE=direct, #83); count compute barriers by reason (#39) and remove only redundant pipeline-switch drains while preserving UAV, alias, internal-translator, and implicit auto-exposure/luminance dependencies.
- **Caveat:** DO NOT blanket-disable with =0: unguarded MACBOX_METAL_SERIAL_COMPUTE=0 produced an all-white picture on M5 (ritr1t) and regressed M2 Pro in ForjaVI (8.8 -> 7.1 FPS, 26% <5 FPS).

### 11. Minimal MTLTextureUsage + lazy blit upgrade (TBDR lossless compression) [Verified · Effort: Low-Med]
- **Donor:** Bloodborne Mac PR #33 (4fcca1d) + Apple Tech Talk 111431 (https://github.com/Wooloomooloo2/bloodborne_mac_port/pull/33)
- **Target Repos:** MacBox GDK, BareMetalVI, ForjaVI, VIne, VIvid, MetalVI
- **Measured / Expected Impact:** +18-41% FPS on M3 Pro 18 GB (28.5 -> 40.2 FPS at 1440p); ~102 -> ~120 FPS cap on M4 Max 48 GB (only 3-9 upgrades / 14-35 MB during loads)
- **Mechanism:** Create private non-BC textures with minimal usage (ShaderRead / RenderTarget only, omitting blanket ShaderWrite and PixelFormatView which disable Apple5-9 lossless compression). If a UAV or typed view arrives later, resolve usage upgrades BEFORE capturing bindings, blit once to the upgraded texture, and retire the old generation after GPU completion.
- **Caveat:** Resolving usage AFTER binding causes corrupt mips; budget old + new + blit temporarily on 16 GB loads. M5 (Apple10) adds compute compression, but M1-M4 lose compression whenever ShaderWrite is set.

### 12. Enable native f16 arithmetic on MoltenVK Apple GPUs (2.0x frame speedup) [Verified · Effort: Low]
- **Donor:** AnyTogether/AnyPS5-ARM PR #234 (M5 Pro, MoltenVK 1.4.2) (https://github.com/AnyTogether/AnyPS5-ARM/pull/234)
- **Target Repos:** AnyPS5-ARM, KytyPS5, Metaspero, all MoltenVK / SPIR-V Apple Silicon runtimes
- **Measured / Expected Impact:** Heavy f16 compute dispatch 98 -> 27 ms (3.6x faster); median frame 173 -> 87 ms (2.0x) on M5 Pro
- **Mechanism:** MoltenVK omits shaderDenormPreserveFloat16, causing translators to emulate every f16 op in 32-bit (blowing a single shader to 1.4M SPIR-V words). Testing ~16M random inputs on M5 Pro confirmed Apple Metal half preserves denormals natively; enable native f16 on Apple GPUs and lower exact f16 multiply via fma(a, b, -0) to preserve -0 sign.
- **Caveat:** Validated on M5 Pro across 352/376 shader tests + live scene; verify half-denormal conformance on M1-M4 before flipping default globally.

### 13. Pooled Metal ICB (16,384 cmds) with per-draw state records for ExecuteIndirect [Verified · Effort: Medium]
- **Donor:** MoltenVK #2897/#2898 + nivogli/enshrouded-v19 + mach9 #61 (https://github.com/KhronosGroup/MoltenVK/pull/2898)
- **Target Repos:** GPU-driven D3D12 ExecuteIndirect / DrawIndirectCount runtimes (M3-M6)
- **Measured / Expected Impact:** BeamNG M5 Max 10.97 -> 23.4 (#2897) -> 30-34 FPS (#2898, near D3DMetal 37.16); Enshrouded M5 Pro ~17 -> 60.7 FPS (1% low 53)
- **Mechanism:** Batch indirect counter conversions into one compute pass (#2897); sub-allocate from a 16,384-cmd ICB pool (avoiding 2.0-2.6 ms per-batch creation cost) and record compact per-draw state structs so GPU compute populates only realCount commands instead of expanding ~100k empty slots.
- **Caveat:** ICB is SLOWER than direct draws when >25-42% of slots actually draw (gate to large sparse batches >=129-1,024 cmds); validate index bounds in kernel (ICB skips HW index OOB); handle PSOs rejected with supportIndirectCommandBuffers=YES; M1/M2 lack Mesh ICB.

### 14. HDR10 PQ -> Linear FP16 EDR present blit + per-size motion-vector pool [Verified · Effort: Low]
- **Donor:** nivogli MVK_HDR_LINEAR=1 (Enshrouded) + Bloodborne PR #160 (5ae8e1f) (https://github.com/Wooloomooloo2/bloodborne_mac_port/pull/160)
- **Target Repos:** All windowed/fullscreen HDR & DRS MetalFX Temporal ports on macOS
- **Measured / Expected Impact:** Compositor game-to-present p99 drops ~22 -> 6-8 ms in HDR; per-size MV pool lifts DRS scenes 20-47 -> 57.9 FPS
- **Mechanism:** Render HDR10 PQ to a private texture and run one full-screen blit converting PQ -> linear FP16 BT.2020 EDR before presenting to macOS; pool up to 8 motion-vector/history surfaces keyed by dimension so alternating render sizes never trigger Scheduler::Finish / Device::Wait.
- **Caveat:** On SDR-reporting displays, never enable HDR mode unless the display prefers HDR (BareMetalVI #951/#993 black-frame bug); tag SDR CAMetalLayer explicitly with kCGColorSpaceSRGB.

### 15. Prewarm-then-drop Graphics PSOs + skip-on-disk + title-thread work-stealing [Conditional · Effort: Low-Med]
- **Donor:** gamingwithhomie/larp (pipeline/make.rs & blobs.rs) (https://github.com/gamingwithhomie/larp)
- **Target Repos:** BareMetalVI, StrongMetal, VIvid, MacBox GDK, ForjaVI, VIne
- **Measured / Expected Impact:** PC anchor: -11.7 GB RAM (~95k idle graphics PSOs) & -43-47 s warm boot (17 GB I/O); Mac A/B pending (targets 16-24 GB residency cliff)
- **Mechanism:** Separate Graphics PSOs from Compute + one-shot bake pixel PSOs. If a graphics PSO already hits the binary archive (validate via MTLPipelineOptionFailOnBinaryArchiveMiss), skip building it at startup and materialize lazily on first draw; during cold prewarm, serialize to archive and drop idle live graphics PSOs. Let the title thread work-steal (claim + make_here) queued graphics PSOs (<0.45 s) so they never stall behind multi-second compute compiles, while giving compute & one-shot bake shaders a banked wait (4 s/frame, 8 s bank).
- **Caveat:** Filter out fragment-less pipelines before MTLBinaryArchive insertion (trap-vertex-archive), open archives with NSDataReadingMappedAlways (trap-usb-archive), share 1 MTL4Compiler (KK_WORKAROUND_11), use 8 MiB worker stacks, and wrap batches in @autoreleasepool.

### 16. Physical-page-overlap tiled heap aliasing (solves linear-RT dead end) [Conditional · Effort: Medium]
- **Donor:** gamingwithhomie/larp (poolheap.rs::lay_out) (https://github.com/gamingwithhomie/larp)
- **Target Repos:** BareMetalVI (#993), StrongMetal, MacBox GDK, ForjaVI, MetalVI
- **Measured / Expected Impact:** PC anchor: -63.9% alias-pool memory (1,072 -> 387 MiB on 530 active resources; -1.17 GiB across 644 total) while keeping native tiled TBDR layout
- **Mechanism:** Build a shares[i][j] matrix from real guest 64 KiB physical pages mapped under each transient pool resource; sort largest-first and pack native tiled textures at the lowest aligned offset in MTLHeapTypePlacement (+ makeAliasable()) where every overlapping pair shares a guest page. Solves BareMetalVI #993's linear-view FPS collapse (4.0 -> 1.5 FPS) by preserving Apple TBDR tiling and lossless compression.
- **Caveat:** Strictly EXCLUDE persistent Depth/Stencil textures from MTLHeap (MoltenVK #2916; use dedicated or Memoryless), keep minimal MTLTextureUsage per resource, emit MTL4VisibilityOptionResourceAlias ONLY on aliased pool transitions (Device elsewhere), and round MTLHeap sizes to >=16 KiB under Rosetta 2 (KK_WORKAROUND_8).

### 17. Engine-level streaming band step (-1/-2 bands) instead of backend mip-drop [Conditional · Effort: Low-Med]
- **Donor:** gamingwithhomie/larp (cardmem.rs::ask_texture_drop) (https://github.com/gamingwithhomie/larp)
- **Target Repos:** 16-24 GB Macs across MacBox GDK (#20/#58), ForjaVI, VIne, BareMetalVI, VIvid
- **Measured / Expected Impact:** ~75% less nearby streamed-texture memory per band step with zero mutable-mip corruption (honest visual-detail tradeoff on 16-24 GB)
- **Mechanism:** Step the title's own texture streaming band selector down by 1-2 levels at startup (always preserving the coarsest band and non-banded loaded textures) so the engine itself allocates, requests, and updates views coherently. Solves MacBox #20's closure where backend mip-dropping corrupted mutable textures.
- **Caveat:** NEVER shrink the stream-pool memory budget dynamically at runtime — CNF documented tens of thousands of retries/frame when doing so. Validate actual mip widths and disclose fidelity tradeoff in 16 GB presets.

### 18. Mutex-free driver alloc/drop + fullest-heap-first + decoded BCPack disk cache [Hypothesis · Effort: Low-Med]
- **Donor:** gamingwithhomie/larp (heaps.rs, texevents.rs::upload_then, dstorage/store.rs) (https://github.com/gamingwithhomie/larp)
- **Target Repos:** BareMetalVI (#1001/#991), MacBox GDK (#55/#57), ForjaVI, VIne, MetalVI
- **Measured / Expected Impact:** Removes Metal allocation/deallocation stalls from the TITLE/submit lock; drains empty heaps back to macOS; turns repeat BCPack decodes into pread + memcpy
- **Mechanism:** (1) Request under pool mutex -> release mutex -> run Metal CreateHeap/drop outside the lock inside @autoreleasepool -> revalidate on return; pack allocations into the fullest heap that fits so emptier heaps drain cleanly (keeping 1 spare). (2) Optional append-only decoded BCPack disk cache (data.bin + CRC-32 index.bin, auto-invalidated by BLAKE3 of decoder code/tables) on a QOS_CLASS_UTILITY writer.
- **Caveat:** On Macs cap the BCPack disk store to 8-16 GB (NEVER CNF's 256 GB PC default) and benchmark against warm macOS file cache + MacBox #55 fast decode to verify net I/O win.

### 19. Wave64->Wave32 half-order barriers, 4-op FMin/FMax & missed_va RT descriptor re-mirroring [Verified · Effort: Low–Med]
- **Donor:** MacBox GDK #80/#81/#71 (https://github.com/0xjohnnydev/macbox-gdk/pull/80)
- **Target Repos:** MacBox GDK, ForjaVI, VIne, MetalVI, BareMetalVI, Wave64->Wave32 translators
- **Measured / Expected Impact:** Cuts horizon popping 12->1 / 16-23->4 (#80); restores Apple-denormal FMin/FMax parity (#81); clears #67 night RT green flood on M5 24 GB & M4 Max (#71)
- **Mechanism:** Enable MACBOX_HALVES_ORDER=1 (#80) for cross-half Wave64 UAV store->load ordering across split Wave32 execution; emit 4-instruction Apple-denormal FMin/FMax lowering (#81); run event-driven missed_va descriptor re-mirroring (#71) when late descriptor views bind so night RT passes read valid shadowed descriptors.
- **Caveat:** Scope half-order barriers to cross-half Wave64 UAV store->load hazards so non-aliased Wave32 passes avoid redundant sync.

### 20. Mach-promoted XApu/XDsp audio offload + read-only warm archive lock [Verified · Effort: Low]
- **Donor:** MacBox GDK #85/#86 (https://github.com/0xjohnnydev/macbox-gdk/pull/85)
- **Target Repos:** MacBox GDK, ForjaVI, VIne, BareMetalVI, all macOS A/B benchmark harnesses
- **Measured / Expected Impact:** Offloads XApu Opus & XDsp convolution onto Mach-promoted audio workers (#85); eliminates background MTLBinaryArchive shard write noise during A/B/B/A benchmarks (#86)
- **Mechanism:** Offload XApu Opus decode and XDsp convolution onto worker threads with Darwin Mach audio thread promotion (#85); lock prewarmed caches with MACBOX_METAL_ARCHIVE_READ_ONLY=1 (#86) to serve warm MTLBinaryArchive pipelines cleanly during A/B tests.
- **Caveat:** Use MACBOX_METAL_ARCHIVE_READ_ONLY=1 only on prewarmed caches during A/B benchmarks or locked builds; keep writable during initial shader discovery.

---

## 2. Three-Track Engineering Bottleneck Matrix

### A. Shared Apple Silicon GPU / Metal / UMA

| Bottleneck | Affected Chips / Repos | Status | Grade | Proven Fix or Attack Path | Impact | Effort | Refs |
| :--- | :--- | :---: | :---: | :--- | :--- | :---: | :--- |
| **Queue-attached MTLResidencySet slow mode & 16 GB IOGPUGroupMemory panics** | All M1–M6 (esp. 16–32 GB); BareMetalVI #811/#812, StrongMetal, BetterXen #879, VIvid #5 | Partial | Verified | Make physical-memory sections resident lazily on first wrap_slice (not at allocation: saves 4.57 GiB in MacBox #58); clamp reported VRAM below ~80-85% recommendedMaxWorkingSetSize (MoltenVK #2916; sysctl iogpu.wired_limit_mb does NOT move the ~13.7 GiB kernel cliff in #2890); move remaining sets off MTLCommandQueue to per-CB useResidencySet: (<=32/CB, nxnative #2715/#2751) and commit outside xmem/remap locks. | 2–4x FPS recovery; eliminates 16 GB panics & 8m deadlocks; -2–5 GB wired | Low–Med | MacBox #58 (Dec 5), MoltenVK #2890/#2884/#2916, nxnative #2715/#2751, KosmicKrisp WA20, BareMetalVI #811 |
| **Cross-VA aliased UMA buffer coherency & watch-clean stale textures** | M1–M6 (macOS 26–27); MacBox GDK #43 (~4% stale), BetterXen, BareMetalVI, MetalVI | Partial | Verified | Apply MTL4VisibilityOptionResourceAlias ONLY to barriers over actual mach_vm_remap / NoCopy aliased spans (MacNativeGames proved Device alone fails 100% of aliased M4 reads, while SteamARM Patch 04 proved Device is faster at 45 vs 70 us/pass when memory is NOT aliased); defer unmap/forget_uses until GPU completion; guard DirectStorage PageWindow writes before detiling. | Eliminates ~4% stale textures and silent aliased-memory corruption | Low–Med | Metal 4 VisibilityOptions, MacNativeGames, SteamARM Patch 04, MacBox #43 |
| **TBDR bandwidth waste: disabled lossless compression, global barriers & IMR passes** | Apple5–9 (M1–M4) & Apple10 (M5); all Direct Metal ports | Open | Verified | Create private textures with minimal usage and lazily upgrade via blit only before binding if UAV/typed view arrives (Bloodborne #33: +18-41% M3 Pro, ~102->120 FPS M4 Max); enable RGB9E5Float blend where supported (MageVK); use MTLStorageModeMemoryless for intra-pass depth/MSAA; add [[early_fragment_tests]], [[color(n)]] programmable blending, select() over ternary (-10-31% M2), and occlusion gating (-11.7 ms M2). | -10 to -25 ms GPU (~20–35% GPU speedup); -0.5–1.5 GB RAM | Medium | Bloodborne #33 (4fcca1d), MageVK, Apple Tech Talk 111431, MacNativeGames, nxnative #1860/#2574 |
| **Retina 2x backing-scale OOM & ProMotion 120 Hz 40 FPS cadence trap** | 16–36 GB Retina & ProMotion Macs; MacBox GDK #44/#47, all windowed/fullscreen ports | Partial | Verified | Track 4 sizes separately (window points, drawable pixels, internal scene, upscaler output); keep internal 3D at 720p–1080p with MTLFXTemporalScaler (M5 Pro/Max Neural Accelerators) and cap output <48 GB (Cyberpunk caps even M5 Max to 2336x1460); drive ProMotion fullscreen with a 120 Hz display link. | -3 to -6 GB RAM (4x fewer pixels on scaled RTs); removes 24/36 GB OOM & 40 FPS cap | Low | MacBox #44/#47, WWDC26-356 (Cyberpunk 2077), nxnative |
| **>16 sampler-heap refusals & missing Query Texture LOD (image_get_lod)** | M1–M6; BareMetalVI #914 (179 shaders), BetterXen #877/#878 (65/87 shaders) | Partial | Verified | Move all dynamic & static/inline samplers into a deduplicated Tier 2 Sampler Argument Buffer (inline constexpr MSL samplers consume the 16 direct slots; keep <=996 on M1/M2, up to 500K on M3–M6); expose native calculate_clamped_lod / calculate_unclamped_lod (Apple8+ native, Apple7 prop check) to unlock 65/87 refused SM 6.6 heap pixel shaders. | Unlocks 179–636 refused shaders & removes sampler fallback bugs | Medium | Apple Feature Tables (Oct 2026), KosmicKrisp, BetterXen #877/#878, BareMetalVI #914 |
| **>32 KiB mesh outputs, M4 Pro XPC regalloc crashes & M1/M2 1,024-group mesh cap** | M1–M6 (esp. M4 Pro & M1/M2); MacBox #41, MetalVI, 3r1, BareMetalVI | Partial | Verified | Set MACBOX_LINK_MESH_OVER=32768 (drops 24–32 KiB M4 Max crashes 2 -> 0); use dynamic output counts (3r1 #38: 664/677 shaders) and attribute compaction (MetalVI: 24/24 fit); split mesh grids >1,024 threadgroups on M1/M2 (Apple7/8 hard limit); reserve Mesa libpoly compute lowering only for truly >32 KiB survivors. | Eliminates M4 Pro compiler crashes & missing interior geometry | Low–Med | MacBox #41, 3r1 #38, MetalVI, Apple Feature Tables p. 9, Mesa libpoly |
| **HWRT BVH traversal cost, builder faults & Apple7/8 64-bit atomics** | M1–M6; MacBox #53/#68/#71, BareMetalVI #54/#920, shitisix (BVH off), ForjaVI | Partial | Verified | Guard bvh_lanes (ty < 6 + is_box/is_tri -> +40% RT FPS on M4 Max); pair BareMetalVI #920 fences with VIctory-xmem #429 batched BVH invalidation inside Metal 4's unified MTL4ComputeCommandEncoder; mirror batched BVH calls into a layered shadow MTLAccelerationStructure (MacBox #68/#53 prototype by maaalrey on M4 Max, driving 13 ray-query shaders across 5m sessions) and enable event-driven missed_va descriptor re-mirroring (#71 clearing #67 night RT green flood); use native HW 64-bit ulong min/max on M2 (Apple8) and >=2^20-word lock tables or 2-pass 32-bit atomics on M1 (Apple7). | -16 to -18 ms GPU in RT scenes; crash-free RTGI, working HWRT shadow-structure prototype & M1/M2 culling | Low–Med | MacBox #53/#68/#71, BareMetalVI #920/#405, xmem #429, mach9 #91, Apple Tables p. 6 |
| **Metal 4 MTL4CommandAllocator / ArgumentTable memory bloat & CB-split GPU clock-down** | 16-32 GB Macs & Metal 4 backends; SteamARM CS2, KosmicKrisp (#15998), BareMetalVI #1000 | Solved in SteamARM / Mesa 26.3 | Verified | Decouple MTL4CommandAllocator lifetime from guest command lists (lend per Metal CB, reset/return on GPU completion: dropped CS2 on 16 GB M4 from 34 -> 6.7-8.4 GB; 1 CB vs 30 CBs = 2.4 vs 69.6 MB); lend MTL4ArgumentTable per active recording (3,530 -> 14 tables); fix ObjC double-init after new (Mesa !43640: +19 MB -> +128 KB); defer CB splits until work crosses a dependency (1% low 43.1 -> 68.9 FPS; BareMetalVI #1000 proved 57->92 CBs drops M1 Max GPU clock 1,050 -> 780 MHz!). | -20+ GB virtual/allocator bloat; 1% low 43.1 -> 68.9 FPS; prevents GPU clock-down | Medium | SteamARM Patches 01/23/24/25, Mesa #15998 & !43640, BareMetalVI #1000 |
| **Scalar robustBufferAccess MSL explosion (2.1-11.9x slower compute) & emulated f16** | All M1-M6 compute-heavy shaders; KosmicKrisp / NIR->MSL (mach9 #62), MoltenVK (AnyPS5-ARM #234) | Solved in mach9 #62 & AnyPS5-ARM #234 | Verified | Never lower robustBufferAccess into per-scalar 4-byte if-branches (4-10x longer MSL, 40.7 vs 19.2 ms compute); emit one overflow-safe bounds check per packed_float4 vector (min(off, UINT32_MAX - last) + last < bound -> 4.4x lower cost, 0.44 -> 0.10 ms); enable native Metal half/f16 on Apple GPUs (AnyPS5-ARM #234: 173 -> 87 ms median frame). | 2.0-3.6x shader/frame speedup; 4.4x lower bounds-check overhead | Low-Med | athei/mach9 #62 (14 Nov 2026), AnyPS5-ARM #234 (Dec 2026) |
| **Event-driven tiled-texture dirtying, in-flight LRU (Store::trim) & <=128 KiB heap fragmentation** | 16-24 GB Macs; MacBox #58 (96% false-dirty) & #84, BareMetalVI #8, ForjaVI, MetalVI, VIvid | Open on Mac (proven pattern on PC) | Hypothesis | Replace blind write-watch/CPU hashing on tiled textures with 4 engine lifecycle hooks (placed view creation, streaming chunk place/release, CPU write-unlock, video plane writeback) validated first against a checksum oracle; deduplicate streamed mips by (path_hash, entry_index, first_mip) + descriptor key; run a once-per-frame LRU (Store::trim) accounting for in-flight retiring bytes, gating eviction on GPU read marks and excluding non-evictable RTs/depth and subsumed in-use spans (avoids BareMetalVI #8 COLD_HEAP_EVICT evicting live bindless textures / budget.live >90% rescans and MacBox #84 exhausting per-call quota on subsumed spans while leaving ~1 GB cold spans_root); isolate <=128 KiB textures in their own MTLHeap size class (prevented 600-870 MB unusable free fragments in PC runs); reclaim CPU pages holding exclusively detiled loaded textures via 16 KiB-aligned mmap(MAP_FIXED) (NEVER madvise on PROT_NONE, NEVER over live bytesNoCopy GPU buffers). | Eliminates ~96% false-dirty texture scans, avoids live bindless/subsumed eviction traps, cuts heap fragmentation & drops RAM peaks on 16-24 GB | Medium-High | gamingwithhomie/larp (texevents.rs, mips.rs, streamed.rs, d3d12ma/shim.cpp), MacBox #58/#84, BareMetalVI #8 |
| **Wave32 shader optimization audits (waterfall loops, group barriers & Metal errata checks)** | M1-M6; all Direct Metal & DXIL->AIR/MSL shader translators | Open | Conditional | Profile GPU passes first (passes.rs break taxonomy + gpucapture/gpudebug) to target the highest-cost non-RT compute/post-process passes (decals, volumetrics, shadow cascades, fullscreen post) for Wave32-native lowering without waterfall loops or redundant group barriers. Before compiling large translated compute shaders (10K-40K lines), audit every wave ballot/first-lane (KK_WORKAROUND_3), while(true) loop (KK_WORKAROUND_2 on M5), high-register indirect compute (KK_WORKAROUND_19 on M1/M2), 8 MiB worker stack (MoltenVK #2907), and <=996 AB sampler cap on M1/M2. | Cuts GPU ms across M1-M6 without requiring HWRT; prevents silent Metal compiler hangs & miscompiles | Medium-High | gamingwithhomie/larp (passes.rs, barriers.rs), KosmicKrisp WA2/3/19, MoltenVK #2907 |

### B. Native Metal / Pure ARM64 (Zero Wine)

| Bottleneck | Affected Chips / Repos | Status | Grade | Proven Fix or Attack Path | Impact | Effort | Refs |
| :--- | :--- | :---: | :---: | :--- | :--- | :---: | :--- |
| **Single TITLE lock serializing ~110 ms/frame (32 ms descriptors + 27 ms tex + 12 ms encode)** | All ARM64 Macs; BareMetalVI (~17 FPS GPU floor), StrongMetal, VIvid | Open | Hypothesis | Build versioned submission packets under the title lock and encode in parallel using pooled per-CB MTL4CommandAllocator (dttdrv/mullion 17f8ffd, SteamARM Patch 01) + lent MTL4ArgumentTable (-22.7% submit CPU in nxnative #3554); note BareMetalVI #1001 on M1 Max 32 GB (36930a8) confirmed the single submit thread consumes 156 of 189 ms (82%, queue depth 80/96) while GPU could already hit ~10 FPS; validate synchronous replay before enabling worker (#997). | -50 to -85 ms CPU (2–3x FPS lift toward ~17+ FPS GPU floor) | Med–High | BareMetalVI #1001/#46/#997, Mullion 17f8ffd, SteamARM Patches 01/24, nxnative #3554 |
| **1.7M/s DirectStorage spin-polling & XNU E-core thread demotion** | M1–M6; BareMetalVI #953 | Open | Verified | Replace busy-wait / sched_yield spin loops with event-driven os_sync_wait_on_address / POSIX WaitOnAddress (Apple CPU Tech Talk confirms spin-waiters get demoted to slow E-cores); move Opus/XMA audio (ReVIctory #37) & BCPack decode to QOS_CLASS_UTILITY E-core workers. Instrument all guest Sleep(0)/Sleep(1) sites by return address (framewaits.rs::title_sleep) to find tight-poll loops (<100 us gap) before converting them. | -5 to -15 ms CPU; eliminates E-core demotion & improves 1% lows | Low | BareMetalVI #953, Native-Victory #556, ReVIctory #37, Apple CPU Tech Talk, larp framewaits.rs |
| **Long-run ~2 GB/min memory leak (>40 GB) & 10.6 s hold_list stalls** | M1–M6; shitisix, BareMetalVI #991 | Solved elsewhere | Verified | Audit all guest readback / MTLBuffer.contents / background PSO threads for missing @autoreleasepool (leaks 617 MiB/86s or 3.7 GB/30m); port MetalVI #27 60s placed-texture eviction, ForjaVI HOLD_RELEASE=1 (serial queue + autoreleasepool), and ensure a GPU CB drains after endResidency (llama.cpp #25937). | Eliminates >40 GB session leaks & 10s hold_list stalls | Low | nxnative #195/#2714, MetalVI #27, ForjaVI, llama.cpp #25937 |
| **Cold PSO compile freezes under TITLE lock & archive bloat** | 16–48 GB Macs; BareMetalVI, VIvid, shitisix | Solved in StrongMetal | Verified | Move PSO compilation off TITLE lock via per-key futures (BareMetalVI: 2.9 s -> 23 ms worst lock hold; StrongMetal defer_render_compile); drop already-persisted raw shader bytes from RAM; normalize unused PSO state keys (-35% archive count in MacNativeGames f3e2f66); harvest offline with WWDC25-254 metal-tt. For 16-24 GB RAM relief, combine with prewarm-then-drop graphics PSOs + skip-on-disk (pipeline/make.rs) and title-thread work-stealing for graphics PSOs while keeping compute/bake PSOs resident. | Eliminates multi-second lock convoys; -1 to -3 GB RAM | Low–Med | StrongMetal, BareMetalVI, MacNativeGames f3e2f66, WWDC25-254, larp pipeline/make.rs |
| **32 GB start-slow state (#811) & ~95s GPU 2–4x slow mode (#812)** | M2 Max 32 GB, M5 Max 64 GB; BareMetalVI #811/#812 | Open | Hypothesis | Keep resident bytes below the ~13.7 GiB wired cliff (lazy physical residency + VRAM clamp); note BareMetalVI #811 (M1 Max 32 GB, Dec 4) proved RESIDENCY_SETS=heap is bimodal (5/10 healthy 5.0-6.2 FPS @ 1220 MHz vs 5/10 slow 1.6-2.17 FPS @ 760 MHz) while =1 was 0/40 slow; ship .app Game Mode + run macOS 27 metalperftrace collect --last 5m. | Recovers 2–4x frame rate in affected runs | Low to diagnose | BareMetalVI #811/#812/#1000, MoltenVK #2890, MacBox #58, WWDC26-388 |

### C. Fast Track / Hybrid Wine & PS5

| Bottleneck | Affected Chips / Repos | Status | Grade | Proven Fix or Attack Path | Impact | Effort | Refs |
| :--- | :--- | :---: | :---: | :--- | :--- | :---: | :--- |
| **watch.rs alias leak growth (5 -> 309 ms), 96% false-dirty textures & streaming hitches** | M1–M6; MacBox GDK #58, ForjaVI (250–500 ms hitches), VIne, MetalVI | Partial | Verified | Separate residency-wiring GPU start delays (MacBox #58 Dec 5) from watch.rs CPU alias leaks (Tracked::drop* & title_memory_remapped); partition guard tables per pool + compact dead aliases (nxnative #2507); expire idle dynamic FIFO buffers by GPU sequence (DXMT #260: 7.2 -> 1.3-1.9 GB) using LIFO pools + Lowest-Index-First + MTLPurgeableStateVolatile (MoltenVK #2914/#2915). | -50 to -250 ms/frame in long sessions; -7.3 ms/frame steady false-dirty work | Low–Med | MacBox #58/#19/#26, DXMT #260, MoltenVK #2914/#2915, nxnative #2507 |
| **BCPack decode throughput & DirectStorage zero-staging queue starvation** | M1–M6; MacBox GDK #55/#57, ForjaVI, VIne | Tested in donor | Verified | Port MacBox #55 cache-local BC7 tables (48.5 -> 77.8 -> 119.0 MB/s on M5 Max) + #57 allowing zero-staging reads to progress ahead of scratch-blocked requests while preserving completion order; run on QOS_CLASS_UTILITY workers. | Up to 2.45x BC7 decode throughput; smoother driving/streaming p99 | Low–Med | MacBox #55 (2444d73), MacBox #57 (5b18c9f) |
| **~1,500 tiny command buffers/frame & CPU texture byte hashing** | M1–M6; MetalVI (~0.8 FPS, 260–430 ms GPU) | Open | Verified | Coalesce submissions into 4–12 pass-grouped command buffers per frame (keeping each CB safely under macOS's 2.0 s GPU watchdog per nxnative #1788); replace per-frame CPU texture byte hashing with monotonic write-sequence counters + zero-copy linear views. | -200 to -350 ms frame time (5–15x potential lift on MetalVI) | Medium | MetalVI roadmap, nxnative #1788, MacBox #49 |
| **Host descriptor prep & 36–40 ms warm copy-back overhead** | 16–32 GB Macs; VIne (M5 16 GB), 3r1-MetalBridge | Partial | Verified | Use indexed address lookup (VIne WrapTable contributed to 103.2 -> 54.4 ms prep drop) + default persistent MTLBinaryArchive shards (0.62 ms warm hit vs 304 ms miss); port 3r1 #39 pooled readbacks moving map/layout outside shared locks. | -30 to -49 ms host prep / copy-back stalls | Medium | VIne docs/m5-air-metal.md, 3r1-MetalBridge #39 |
| **Mullion IOGPUMetalResidencySet 8+ min kernel deadlock & Rosetta 2 16 KiB MTLHeap mismatch** | 16 GB M5; BetterXen #879/#880 + dttdrv/mullion | Partial | Verified | Drop xmem remap_lock before host D3D12/residency calls (#880 3-step Wrapping record); pre-wire file-backed guest buffers with mlock() outside locks (avoids APFS/IOGPU kernel deadlock in nxnative #2715); round Rosetta 2 MTLHeap sizes to >=16 KiB (KosmicKrisp WA8); fix SGPR provenance join (#877) & expose image_get_lod (#878). | Eliminates unkillable ?E kernel freezes; unlocks 65/87 SM 6.6 pixel shaders on 5.6 GB footprint | Medium | BetterXen #877/#878/#879/#880, nxnative #2715, KosmicKrisp WA8 |
| **PS5 (PPSA38500) AGC -> MoltenVK portability & >16 sampler walls** | All Macs; AnyPS5-ARM, KytyPS5, Metaspero | Open | Hypothesis | Enable native f16 on MoltenVK Apple GPUs (AnyPS5-ARM #234 cut dispatch 98->27 ms and median frame 173->87 ms on M5 Pro); run >16-sampler & non-uniform updateAfterBind fixtures head-to-head on MoltenVK vs Mesa KosmicKrisp (Vulkan 1.4 on Metal 4); evaluate macOS 27 cross-architecture-support (Mach9/Protium: native ARM64 + 4 KiB + HW TSO + FEX without AFP) to eliminate Rosetta 2's 385 GiB VA hole (shadPS4 #4157). | Bypasses MoltenVK primitive-restart, mesh & descriptor limits | Medium–High | AnyPS5-ARM #234, KosmicKrisp Vulkan 1.4, Mach9/Protium, shadPS4 #4157 |

---

## 3. Darwin / macOS Memory Traps & Apple Metal Compiler Errata

### 3A. Six Darwin / macOS Kernel & Memory Traps

1. **[Critical] Kernel Wire/Unwire cliff (~13.7 GiB on 24 GB) & queue-attached MTLResidencySet**
   - *Symptom:* 521k+ kernel Wire/Unwire events in 8.9 s (MoltenVK #2890: 3.4x drop, 83% GPU idle, commit->GPU start 0.5-1.2 s in MacBox #58 Dec 5); raising sysctl iogpu.wired_limit_mb does NOT move the cliff. Even at 8.1 GiB, queue residency still costs -6.3% FPS.
   - *Fix:* Two-part fix: (1) make physical-memory sections resident lazily on first wrap_slice (not at allocation) and clamp reported VRAM <=80-85% recommendedMaxWorkingSetSize; (2) move remaining sets off MTLCommandQueue to per-CB useResidencySet: (<=32/CB) or grouped useResources: with periodic trimming (avoiding MoltenVK #2884 undeclared-growth decay).
2. **[Critical] Missing @autoreleasepool on .contents, read_texels & background PSO threads**
   - *Symptom:* Runaway RAM growth (617 MiB in 86s or 3.7 GB in 30m) on long-lived guest/readback threads — #1 suspect for ~2 GB/min leaks like shitisix.
   - *Fix:* Wrap every readback (MTLBuffer.contents, MACBOX_TEXTURE_BACK=1, fence waiters) and every background Dispatch PSO compile job in an explicit @autoreleasepool (nxnative #195/#2714, MacNativeGames 635fb31).
3. **[High] Darwin mprotect(PROT_NONE) + madvise(MADV_FREE) frees 0 bytes**
   - *Symptom:* Released title memory pools stay 100% resident and dirty (1,024 MiB of 1 GiB untouched), causing premature 16–24 GB OOMs.
   - *Fix:* Overlay released anonymous ranges with a fresh mmap(..., PROT_NONE, MAP_FIXED) (saved 765 MiB in nxnative). NEVER unmap over live GPU device-shared pages or zero-copy MTLBuffers will diverge and hang the GPU.
4. **[High] External USB SSD MTLBinaryArchive copies 3.5–5 GB into RAM**
   - *Symptom:* NSDataReadingMappedIfSafe treats USB APFS drives as unsafe to mmap, loading entire binary archives into Malloc Large RAM.
   - *Fix:* Pass NSDataReadingMappedAlways when opening local shader archives (nxnative PR #1817 cut footprint 19.0 -> 12.2 GB and startup 4.6 -> 3.0 s).
5. **[High] Vertex-only pipelines poison MTLBinaryArchive shards permanently**
   - *Symptom:* Inserting a render/mesh pipeline without a fragment shader succeeds, then serializeToURL: fails forever for the entire shard (MacBox #44).
   - *Fix:* Filter out fragment-less pipelines before archive insertion; on serialization failure keep the last-known-good shard intact on disk and rotate new entries to a fresh shard index.
6. **[High] M3 Pro (macOS 27.3) >=4096x4096 Depth clear poisons queue + endResidency unwire lag**
   - *Symptom:* Clear-only render pass on >=4096x4096 Depth32F throws kIOGPUCommandBufferCallbackErrorOutOfMemory regardless of free RAM (nxnative #2306); endResidency does not unwire pages until a GPU CB executes (llama.cpp #25937); macOS 27 reserves ~24 GiB randomly inside <2^39.
   - *Fix:* Zero large Depth16/32F textures via row-band blits from a 4 MiB shared zero buffer; drain a GPU CB after arena eviction; support relocatable guest VAs crossing 2^39 (<2^40).
7. **[Critical] Multiple MTLIOCommandQueue instances silently deadlock IOGPU**
   - *Symptom:* Recreating MTLIOCommandQueue on renderer resets causes Apple's IOGPU driver to silently stop dispatching jobs - completion handlers never fire and zero error is returned (ImmersiveMap, Nov 2026).
   - *Fix:* Enforce strictly ONE singleton MTLIOCommandQueue per MTLDevice for the entire lifetime of the process.
8. **[High] Secondary macOS pthreads default to 512 KiB stack (shader compiler crash)**
   - *Symptom:* Complex shader CFG recursion (SPIRV-Cross / NIR / DXIL lowering) overflows the stack and segfaults on worker threads while succeeding on the 8 MiB main thread (MoltenVK #2907).
   - *Fix:* Explicitly call pthread_attr_setstacksize(&attr, 8 * 1024 * 1024) on all shader translation/compilation workers, and limit concurrent MTLCompilerService workers to 2-3 on 16 GB Macs.
9. **[High] Depth/Stencil in MTLHeap instability + HDR10 PQ 22 ms compositor trap + ObjC double-init**
   - *Symptom:* Placing persistent Depth/Stencil textures in MTLHeap causes driver instability (MoltenVK #2916); presenting raw HDR10 PQ swapchains trips a slow macOS compositor path (p99 ~22 vs 6-8 ms); double-init after new in C/ObjC Metal 4 bridges leaks millions of objects (Mesa !43640).
   - *Fix:* Use dedicated allocations for persistent Depth/Stencil (Memoryless for intra-pass); blit HDR10 PQ -> linear FP16 EDR on present (MVK_HDR_LINEAR=1); audit C/ObjC Metal 4 wrapper constructors for single init.
10. **[High] Rosetta 2 385 GiB unmappable VA hole & macOS 26 8 GB __PAGEZERO collision**
   - *Symptom:* Rosetta 2 reserves ~385 GiB (0xFC0000000-0x6FFFFFFFFF, Commpage + GPU carveout), crashing console engines requesting MAP_FIXED inside that window (shadPS4 #4157); on macOS 26, dyld shared cache maps at 0x180000000 (6 GiB), breaking native ARM64 loaders with an 8 GB __PAGEZERO (mach9 9e13d792).
   - *Fix:* Target native ARM64 hosts (macOS 27 com.apple.developer.cross-architecture-support gives 4 KiB pages + <4 GiB VA + HW TSO without Rosetta, or AOT + micro-JIT like GR2port); keep __PAGEZERO compatible with macOS 26 dyld if supporting macOS 26.
11. **[High] GPU-name-only MTLBinaryArchive key collision across builds/flags (BareMetalVI #1002)**
   - *Symptom:* Keying MTLBinaryArchive solely by GPU name lets incompatible shader variants and compiler flags pollute each other across builds, causing silent PSO mismatches or corrupt rendering.
   - *Fix:* Key MTLBinaryArchive entries/files by GPU + macOS/Metal version + shader-option hash, and support read-only mode (MacBox #86 MACBOX_METAL_ARCHIVE_READ_ONLY=1) during A/B runs.

### 3B. Apple Metal / MSC Compiler Errata Cheat-Sheet (KosmicKrisp + mach9)

| Code / Ref | Affected Chips & macOS | Compiler Bug | Exact Workaround |
| :--- | :--- | :--- | :--- |
| `KK_WORKAROUND_3 (FB20113490)` | macOS 15.4–26.x (fixed macOS 27) | simd_ballot(true) / quad_any / quad_all inside divergent conditional blocks returns all active threads. | Replace with simd_or(1u << simd_lane_id) or hoist half-wave ballots out of divergent branches (MacBox #31). |
| `KK_WORKAROUND_11 (FB22683138) + MSC MT` | macOS 26.5 + libmetalirconverter.dylib | Concurrent multiple MTL4Compiler instances or multi-threaded IRCompilerAllocCompileAndLink calls corrupt heap memory. | Share strictly ONE MTL4Compiler per MTLDevice; serialize in-process MSC calls with a mutex or isolate DXIL->AIR in multi-process workers. |
| `KK_WORKAROUND_18 (mach9 #116)` | M3–M5, macOS 26 AND still reproduces on macOS 27.2.1 M5 Max | Fragment shaders read stale 0 payload from coherent buffer despite atomic_thread_fence(mem_device|mem_texture, seq_cst) (34 corrupt batches / 4.91M draws). | Insert dependent device load + never-taken duplicate barrier after memory fences (dropped failures to 0 / 1.04M draws). |
| `KK_WORKAROUND_19 (FB25516856)` | M1 & M2 (Apple7/8), macOS 26–27 | High-register indirect compute shaders spill to threadgroup memory where bytes past offset 0 silently read back as 0. | Add a dummy 16-byte [[threadgroup(0)]] parameter with a never-executed read/write to suppress threadgroup register spilling. |
| `KK_WORKAROUND_2 (FB21065475)` | M5 on macOS 27 Beta (re-enabled) | while(true) loops with loop-invariant break conditions crash or infinite-loop Apple's MSL compiler. | Emit for (uint64_t i = 0; i < UINT64_MAX; ++i) instead of while(true). |
| `KK_WORKAROUND_6 & 15` | macOS 26 (WA6) vs macOS 27 (WA15) | macOS 26 breaks threadgroup coherence without coherent on single-thread device loops; macOS 27 miscompiles volatile coherent together. | Gate by OS version: emit coherent on macOS 26, volatile-only on macOS 27. |
| `KK_WORKAROUND_8 (FB22579201)` | Rosetta 2, macOS 26.4–26.5 | MTLHeap.size aligns to 4 KiB while currentAllocatedSize aligns to 16 KiB, breaking validation and GPU capture. | Round all MTLHeap allocation sizes up to multiples of 16 KiB under Rosetta 2. |
| `KK_WORKAROUND_13 & 14 (FB23291220)` | macOS 26.5–27 (WA13 unfixed) | Metal 4 OOB bounds guarantees fail on 16-bit index buffers; relaxed pragma folds NaN * 0.0 -> 0.0. | Pad/validate 16-bit index buffers manually; force safe FP pragma when NaN semantics matter. |
| `KK_WORKAROUND_16 & D16 Clear Bug` | M5 macOS 27 (WA16); M1–M5 D16 Depth | M5 clamps OOB texture LOD instead of returning (0,0,0,1); D16 load-clear 0.5 stores 32767 vs shader 32768 (breaks EQUAL depth test). | Clamp/mask OOB LOD reads on M5; snap D16 load-clear values to nearest 16-bit integer with quarter-unit margin. |
| `Fragment 64-Bit Atomic Spin-Lock (mach9 #91)` | Apple7 (M1) software 64-bit atomics | 4,096-word spin-lock tables deadlock Apple Silicon fragment shaders (2.1M–8.3M timed-out lanes, DEVICE_LOST). | Use >=2^20 words (4 MiB) for fragment lock tables or 2-pass 32-bit min/max; use native HW 64-bit ulong min/max on M2+. |
| `Integer RT Float Clears (MacBox fix/MB-035)` | All Apple GPUs, Metal full-clear load action | Metal full-clear load action turns +inf -> 0 on UINT32, -1.0 -> 0xffffffff, and +inf -> 0x80000000 on SINT32 (breaking D3D12/D3D11.3 DoF & atomic-min targets into visible blocks). | Apply D3D11.3 5.2.3.1 closest-value conversion before clear (+inf -> 0xffffffff on R32_UINT, NaN -> 0, round-to-nearest-even) on both full and partial paths (85/85 Metal tests, verified M4 Max). |
| `Scalar robustBufferAccess (mach9 #62) + Xcode 27 .metallib` | NIR->MSL compute shaders; Xcode 27 -> macOS 26 deployments | Per-scalar SSBO bounds checks multiply MSL 4-10x and slow compute 2.1-11.9x; building .metallib on Xcode 27 without deployment target emits air64_v29-macosx27 that fails to load on macOS 26. | Emit one overflow-safe bounds check per packed_float4 vector (4.4x cheaper); pass MACOSX_DEPLOYMENT_TARGET=15.0 when compiling prebuilt .metallib files on Xcode 27. |
| `Indirect Mesh Clamp (n,0,0) & Masked-Store Immediate Patching (MacBox #66/#77)` | M4 Max & M5 Pro indirect mesh draws (#66); x86_64/MSL masked-store patching (#77) | Indirect mesh clamp dropping (n,0,0) records causes black near-camera sand (verified M4 Max & M5 Pro); raw byte scans for masked-store hotpatches overwrite instruction immediates like vextracti128. | Do not drop (n,0,0) indirect mesh clamp records (#66); decode from the true instruction boundary before patching masked-store sequences (#77). |

---

## 4. Official Apple7 (M1) -> Apple11 (M6) Porting Limits (Apple Oct 2026 Feature Set Tables)

| Feature / Limit | M1 (Apple7) | M2 (Apple8) | M3/M4 (Apple9) | M5 (Apple10) | M6 (Apple11) | Porting Impact |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **64-Bit Atomics (buffers & RG32Uint)** | SW only | HW ulong min/max | Full HW | Full HW | Full HW | M2 runs 64-bit culling/visibility min/max natively on macOS; M1 needs >=2^20 lock table or 2-pass 32-bit. |
| **Compute Forward Progress Guarantee** | No | No | No | No | YES | Never use cross-workgroup GPU busy-wait/spinlocks on M1–M5; safe natively on M6 (Apple11). |
| **FP32 Denormals & Vertex INF/NaN** | No | No | No | No | YES | M6 achieves full IEEE-754 RDNA2 parity; M1–M5 require explicit ftz/NaN guards. |
| **Max Mesh Shader Threadgroups / Grid** | 1,024 | 1,024 | 1,048,575 | 4,194,303 | 4,194,303 | Critical M1/M2 trap: split or batch console mesh grids exceeding 1,024 groups on M1/M2. |
| **Indirect Mesh Draws & ICB Mesh** | No | No | HW Native | HW Native | HW Native | M1/M2 need CPU readback or compute lowering for ExecuteIndirect mesh draws. |
| **Max Samplers in Argument Buffer / Stage** | 996 | 996 | 500,000 | 500,000 | 500,000 | Direct slot cap is 16 (incl. constexpr MSL samplers) on all chips; deduplicate AB samplers <=996 on M1/M2. |
| **Query Texture LOD (image_get_lod)** | Check prop | HW Native | HW Native | HW Native | HW Native | Unlocks 65/87 refused SM 6.6 heap pixel shaders in BetterXen #878. |
| **Sampler Min/Max Reduction & LOD Bias** | Shader emu | Shader emu | Shader emu | HW Native | HW Native | M5/M6 natively accelerate D3D12 Hi-Z min/max samplers and MipLODBias. |
| **Depth Bounds Test & Pre-Raster Vertex Pull** | No | No | No | HW Native | HW Native | Native D3D12 OMSetDepthBounds & GetAttributeAtVertex on M5/M6. |
| **Universal Texture Compression (Compute)** | RT only | RT only | RT only | RT + Compute | RT + Compute | M1–M4 lose lossless compression if shaderWrite is set on RTs; M5/M6 compress compute writes too. |
| **Max MSAA / 2D Texture / Imageblock** | 4x / 16K / 128K | 4x / 16K / 128K | 4x / 16K / 256K | 8x / 32K / 256K | 8x / 32K / 256K | Reject 8x MSAA PSOs before compile on M1–M4 (Mullion #34); M3+ doubles tile imageblock. |
| **Max Residency Sets per Queue or CB** | 32 | 32 | 32 | 32 | 32 | Hard ceiling when designing per-CB useResidencySet: partitioning. |
| **Render Encoder Barrier & RT+Mesh Mix** | Forbidden | Forbidden | Forbidden | Forbidden | Forbidden | No fragment/tile/RT barrier inside MTLRenderCommandEncoder (use pass break or [[color(n)]]); no RT function pointers in mesh pipelines. |

---

## 5. Verified Dead Ends (Negative Results — Do Not Repeat)

- **Blanket clean-table block reuse & untargeted TWIN_FAST (chip-dependent!)** (*BareMetalVI #999 (M5 Max) vs #1000 (M1 Max)*): Clean-block reuse recorded 0 hits; TWIN_FAST=1 regressed CPU-bound M5 Max by -18% (10.64 -> 8.77 FPS) YET boosted GPU-bound M1 Max by +13% (4.35 -> 4.91 FPS, GPU 164 -> 105 ms). **Lesson:** Never ship blanket CPU-vs-GPU tradeoffs globally: gate TWIN_FAST by chip/GPU-bound profile and verify slot reuse rates before caching.
- **UPLOAD_BUDGET_MB=24 combined with NMT_PAGES=1** (*ForjaVI (M2 Pro 32 GB)*): Dropped FPS to 7.6 (3% <5 FPS), slowed loading, and produced corrupted textures. **Lesson:** Throttling texture uploads arbitrarily breaks title assumptions; fix write-watch contention instead.
- **VICTORY_METAL_HIGH_PRIORITY=2 (promoting texture pool threads)** (*ForjaVI (M2 Pro, 6 P-cores)*): Regressed median FPS (9.9 -> 9.45) and spiked <5 FPS windows from 0% to 11% because 10 high-priority threads oversubscribed 6 P-cores. **Lesson:** Keep high-priority threads strictly <= P-core count; leave detile/BCPack/audio on QOS_CLASS_UTILITY.
- **Unguarded MACBOX_METAL_SERIAL_COMPUTE=0** (*MacBox #39 (M5) & ForjaVI (M2 Pro)*): Turned the entire picture white on M5 (implicit auto-exposure ordering) and dropped M2 Pro from 8.8 -> 7.1 FPS (26% <5 FPS). **Lesson:** Only elide compute barriers proven non-dependent; never drop implicit exposure/luminance ordering.
- **Naive top-mip dropping on mutable textures** (*MacBox #20 (closed by maintainer)*): Prevented 24 GB OOM (17.43 -> 14.57 GiB), but later copies mutated the omitted mip without refreshing sampled views. **Lesson:** Restrict mip-drop strictly to provably immutable read-only textures with safe re-materialization on alias write.
- **Blindly porting discrete-GPU VRAM tricks to Apple Silicon UMA** (*foxhound #586 (+22% PC) & VIctory-xmem #408*): foxhound #586 avoided PCIe round-trips (absent on Apple UMA) while worsening p95 (86 -> 105–111 ms); xmem #408 narrowed barriers but increased CPU planning time. **Lesson:** Always benchmark on real Apple Silicon UMA reporting p95/p99 and CPU+GPU totals, not just dispatch time.
- **Skipping compute PSOs on cold cache & ASYNC_RESIDENCY** (*MacBox #47 (M5 24 GB) & ForjaVI*): Short compute skip budgets (138k skipped) corrupted DoF and foliage across temporal history; ASYNC_RESIDENCY caused title exits. **Lesson:** Always wait for compute PSOs (MACBOX_COMPUTE_BUDGET_MS=3000); only skip non-critical geometry draws if needed.
- **Replacing tiled Metal render targets with linear pool views (BAREMETAL_TARGETS_IN_TITLE=1)** (*BareMetalVI #993 (User-8753102, 240s A/B)*): Dropped median FPS from 4.0 -> 1.5 FPS (p10 2.0 -> 1.2) and slowed world entry 109 -> 149 s for only ~300 MiB saved (15,456 -> 15,155 MiB). **Lesson:** Keep native tiled Metal render targets to preserve TBDR bandwidth and lossless compression; do not blindly alias tiled console RTs as linear buffers.
- **Over-splitting command buffers (PASSES_PER_BUFFER=8) & tight 4 GB texture cap on 24 GB** (*BareMetalVI #1000 (M1 Max 32 GB) & #993 (M5 Pro 24 GB)*): Raising CBs/frame from 57 -> 92 caused Apple DVFS to clock M1 Max GPU DOWN from ~1,050 -> 780 MHz (4.35 -> 2.83 FPS); capping textures at 4096 MB thrashed M5 Pro (11.1 -> 16.7 FPS when removed) and RENDER_SCALE=0.5 ran slower than 1.0 (61.85 vs 59.7 ms GPU). **Lesson:** Keep GPU feeding continuous (fewer, well-sized CBs); always measure GPU clock frequency alongside frame time.
- **>4 GiB zero-copy arena views, blind external GC & dense ICBs (>25-42% active)** (*Bloodborne 0.5.5, shadPS4 #4877, MoltenVK #2898 / mach9 #61*): Views over >4 GiB zero-copy arenas triggered macOS driver paging/freezes (reverted to bounded small copies); shadPS4 budget GC repeatedly scanned 20 ineligible tiled assets freeing 0 B (8.1 vs 2.8 GB); Metal ICB is slower than direct draws once >25-42% of indirect slots actually draw. **Lesson:** Use bounded copies for >4 GiB offsets, skip ineligible GC entries, and gate Metal ICB strictly to large sparse indirect batches.
- **Combining aggressive held-work polling/trap rewrites (#40) with MACBOX_TEXTURE_BACK=1 blindly** (*MacBox GDK #40 (tomasf, M5 Max 48 GB, Dec 4)*): Each feature works alone (13-16 FPS), but together on 374bc36 halved FPS (9-14 -> 5-8) and on a06ef56 collapsed to 0.2-0.4 FPS (3-6 s GPU idle gaps). **Lesson:** Always regression-test interaction pairs between fence/readback paths and early-wake/trap-rewrite optimizations.
- **Copying discrete-PC VRAM/PCIe scaffolding from PC ports (shadow.rs, 80% VRAM->RAM spillover, 256 MiB sparse buffers, 256 GB caches)** (*CNF (gamingwithhomie/larp) UMA architecture audit*): Buffer shadowing, staging arenas, CopyQueue copy-back, and 80% VRAM->RAM spillover assume separate VRAM + PCIe; on Apple Silicon UMA they duplicate DRAM, burn memory bandwidth, and push wired memory straight into the ~13.7 GiB kernel cliff. Shrinking the stream-pool budget dynamically at runtime also causes tens of thousands of retries/frame (cardmem.rs). **Lesson:** Keep zero-copy MTLStorageModeShared for linear buffers (<4 GiB), use Metal-native tiled heaps + engine band stepping for textures, cap disk caches to 8-16 GB, and never compare raw FPS against PC performance-upscaling (0.5x) presets without matching internal pixel counts.
- **Scaling recording threads 5 -> 8 on 4-6 P-core Macs (base/Pro) or porting DiscardVirtualMemory to madvise(MADV_FREE)** (*CNF (subrender.rs, streamed.rs) vs ForjaVI & nxnative Darwin tests*): Expanding recording workers to 8 on 4-6 P-core Apple Silicon Macs oversubscribes P-cores (same 1% low regression as VICTORY_METAL_HIGH_PRIORITY=2) and forces disabling async compute; translating Windows DiscardVirtualMemory to mprotect(PROT_NONE)+madvise(MADV_FREE) frees 0 bytes on Darwin. **Lesson:** Only benchmark >5 recording threads on 10-14 P-core Max/Ultra Macs when GPU is proven CPU-starved; on Darwin reclaim exclusive CPU-only pages via 16 KiB-aligned mmap(MAP_FIXED), never over live bytesNoCopy GPU mappings.
- **Unthrottled per-refresh span pruning (SPAN_PRUNE=1)** (*BareMetalVI #1005*): Adds ~137 ms CPU/frame once tracked spans exceed IDLE_SPANS because every refresh rescans the span list. **Lesson:** Rate-limit or amortize span pruning incrementally instead of rescanning every refresh.
- **Blind eviction quotas counting non-evictable or subsumed live entries** (*BareMetalVI #8 & MacBox #84*): COLD_HEAP_EVICT evicted live bindless textures (keep_named missed bindless reads) while budget.live counted non-evictable RTs/depth keeping budget >90% and forcing per-submit rescans; MacBox #84 burned its per-call eviction quota on still-in-use subsumed spans, leaving ~1 GB cold spans_root. **Lesson:** Gate eviction on GPU read marks (including bindless descriptor reads) and exclude non-evictable RTs/depth and subsumed entries from eviction quotas.

---

## 6. Neutral Architecture Ceiling Comparison & macOS 27 Profiling Toolkit

| Stack | Active Examples | Fastest Path to 30 Native FPS Today | 16 GB Ceiling | Long-Term M3–M6 Ceiling | Highest-ROI Joint Work |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Pure ARM64 AOT + Direct Metal** | BareMetalVI, StrongMetal, shitisix, VIvid | 3rd — Blocked by ~110 ms single CPU title lock (GPU floor ~56–59 ms / ~17 FPS on M5 Pro Series X). | 1st (Best) — Zero Wine/Rosetta heap; verified ~12.3 GB total RAM (VIvid) + zero-RAM shaders (StrongMetal). | 1st (Highest) — Zero Rosetta/Wine CPU tax; native ARM64 NEON + Metal 4 parallel encoding -> 30–60+ FPS long-term. | Split the ~110 ms CPU lock onto Metal 4 per-thread allocators + GPU descriptors/detiling; test per-CB useResidencySet: on #811/#812. |
| **Hybrid Wine + Direct Metal (Unix-Call Bridge)** | MacBox GDK, ForjaVI, MetalVI | 1st (Fastest open path) — Already 20–30 FPS M4 Max, ~22–23 FPS M5/M6, 50m 0-crash Retina 3K M5 Max. | 2nd–3rd — Saves ~1 GB vs D3DMetal, but Wine+Rosetta+alias guards still pressure 16–24 GB unless Retina is capped. | 2nd — Direct Metal 4 removes GPU overhead, but Rosetta 2 + Wine sync keep a ~15–25% CPU tax ceiling. | Land watch.rs alias compaction (#58), guarded bvh_lanes (+40% RT), decoupled Retina/MetalFX scaling, and share shader lowering with ARM64. |
| **Hybrid Wine + D3D12-on-Metal DLLs** | VIne (victory-d3d12 + winemetal); open-source reference: 3Shain/dxmt (airconv DXIL->AIR + src/d3d12 WIP) | 4th — Pays full Wine + Rosetta + D3D12 DLL marshaling (~66–70 ms prep). | 2nd — Clean 6.0 GB VRAM (~974 MB below D3DMetal) + 0.62 ms MTLBinaryArchive hits on base M5 16 GB. | 3rd — Clean multi-title DLL boundary, but extra COM/DLL translation layer sits below Wine+Rosetta permanently. | Study/share 3Shain/dxmt's 100% open-source MIT airconv (DXIL->LLVM->Metal AIR, SM 6.0 nearly complete + CodeWeavers D3D12 Part 11 WIP, zero closed libmetalirconverter) alongside WrapTable indexing & MTLBinaryArchive sharding. |
| **Wine + D3DMetal 4 / Wine + Mullion** | 3r1-MetalBridge (D3DMetal 4), BetterXen + dttdrv/mullion, Mach9/Protium (ARM64 + FEX + KosmicKrisp) | 2nd (Conditional) — 3r1 posts 30.25–41.3 FPS (n=1, opt-in 540p internal); Mullion/BetterXen still bringing up 3D. | Split — Closed D3DMetal (~17–18 GB) is heaviest; Mullion unified memory (5.6 GB intro) has strong 16 GB promise. | Split — Closed D3DMetal cannot know console mach_vm_remap aliases; open Mullion + Metal 4 parallel encoding scales better. | Contribute directly to dttdrv/mullion (DX12->Metal 4), Mesa KosmicKrisp (Vulkan 1.4 + mach9 #62 vector robustness), and evaluate macOS 27 cross-architecture-support (native ARM64 + 4 KiB + HW TSO + FEX without AFP) for post-Rosetta 2 survival. |

### Autonomous Profiling & Diagnostic Commands

- **metalperftrace (macOS 27, WWDC26-388):** `metalperftrace collect /tmp --last 5m && metalperftrace overview --aggregate --json` — Retroactive 5-min/multi-hour OS trace isolating GPU clock throttling (~95s fan ramp) vs residency re-wiring vs CPU waits without pre-instrumentation.
- **gpucapture + gpudebug CLI (macOS 27, WWDC26-357):** `gpucapture --help && gpudebug --help` — Headless GPU frame capture and binding/buffer/dispatch inspection for autonomous debugging by devs and AI coding agents without Xcode GUI.
- **MetalFX HUD Live Overrides (macOS 27, WWDC26-357):** `MTL_HUD_ENABLED=1` — Visualizes MetalFX exposure, flags out-of-range jitter red, and flips jitter/motion-vector sign live at runtime (30-second diagnostic for DoF/temporal ghosting).
- **Synthetic BCPack BC7 Benchmark (MacBox #55):** `cargo test --release -p gdk-formats bcpack_throughput -- --ignored --nocapture` — Zero-game-asset microbenchmark to validate single-thread cache-local tables vs 2-worker decode on M1–M6 before touching streaming queues.
- **Commit-to-GPU-Start Gap Telemetry (MacBox #49):** `MACBOX_METAL_STATS=1` — Separates late CPU commits from timely commits stalled behind queued GPU work or background presentation throttling (180–800 ms gaps).
- **Guest Sleep(ms) Return-Address Profiler (larp framewaits.rs pattern):** `Log (caller_rva, calls, asleep_ms, tight_loop_gap<100us) per frame` — 60-line interceptor exposing every guest Sleep(0)/Sleep(1) tight-poll loop causing XNU E-core demotion (BareMetalVI #953) before converting to os_sync_wait_on_address.
- **MTLRenderCommandEncoder Break Taxonomy (larp passes.rs pattern):** `Count encoder closes by reason (copy, resolve, compute, alias, indirect) + GPU MHz` — Identifies avoidable TBDR tile store/load splits before merging encoders, while guarding against CB over-splitting DVFS clock-downs (BareMetalVI #1000).
- **Read-Only Pipeline Archive A/B Lock (MacBox #86):** `MACBOX_METAL_ARCHIVE_READ_ONLY=1` — Loads warm MTLBinaryArchive without background shard serialization noise during A/B/B/A testing.
