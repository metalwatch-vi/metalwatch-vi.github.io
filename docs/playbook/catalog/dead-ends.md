# Dead ends | MetalWatch VI v3.18

[Router](../index.md) · [Core](../../playbook.md) · [Source data](../../playbook.json)

## Dead ends (63)

### dead-clean-block-twin-fast

- **title** Blanket clean-table block reuse & untargeted TWIN_FAST (chip-dependent)
- **domain** Memory & Residency
- **evidence** mac_verified
- **source** BareMetalVI #999 (M5 Max) vs #1000 (M1 Max)
- **outcome** 0 hits on clean-block reuse; TWIN_FAST=1 hurt M5 Max -18% (10.64->8.77 FPS) while lifting GPU-bound M1
- **lesson** Gate CPU/GPU tradeoffs by chip/bottleneck profile & verify cache hit rates.
- **instead_see**
  - `pat-watch-compaction`
  - `pat-depth-blit-readback`

### dead-upload-budget-24

- **title** UPLOAD_BUDGET_MB=24 combined w/ NMT_PAGES=1
- **domain** Formats & Storage
- **evidence** mac_verified
- **source** ForjaVI (M2 Pro 32 GB)
- **outcome** Dropped FPS to 7.6 (3% <5 FPS), slowed loading, & corrupted textures.
- **lesson** Fix write-watch contention vs arbitrarily throttling uploads.
- **instead_see**
  - `pat-watch-compaction`
  - `pat-bcpack-tables`

### dead-high-priority-oversub

- **title** VICTORY_METAL_HIGH_PRIORITY=2 (promoting texture pool threads above P-cores)
- **domain** Scheduling & Locking
- **evidence** mac_verified
- **source** ForjaVI (M2 Pro, 6 P-cores)
- **outcome** Regressed median FPS (9.9->9.45) & spiked <5 FPS 0%->11% (10 high-prio threads on 6 P-cores).
- **lesson** Keep high-priority threads <= P-cores; leave detile/BCPack/audio on QOS_CLASS_UTILITY.
- **instead_see**
  - `pat-pe-core-qos-affinity`
  - `pat-mach-audio-xma`

### dead-serial-compute-blanket

- **title** Unguarded MACBOX_METAL_SERIAL_COMPUTE=0
- **domain** Command Encoding & Indirect
- **evidence** mac_verified
- **source** MacBox #39 (M5) & ForjaVI (M2 Pro)
- **outcome** All-white frames on M5 (dropped auto-exposure barrier) & M2 Pro 8.8->7.1 FPS (26% <5 FPS).
- **lesson** Only overlap proven non-dependent dispatches; keep implicit exposure ordering.
- **instead_see**
  - `pat-serial-compute-direct`
  - `pat-cfg-uav-bvhbox-zero-loss`

### dead-naive-mip-drop

- **title** Naive top-mip dropping on mutable textures
- **domain** Memory & Residency
- **evidence** mac_verified
- **source** MacBox #20 (closed by maintainer)
- **outcome** Saved 2.86 GiB (17.43->14.57 GiB), but later writes mutated omitted mips w/o refreshing views.
- **lesson** Only mip-drop immutable textures or use startup engine band stepping.
- **instead_see**
  - `hyp-band-step`
  - `pat-residency-cliff`

### dead-discrete-pc-uma-port

- **title** Blindly porting discrete-GPU VRAM tricks to Apple Silicon UMA
- **domain** Memory & Residency
- **evidence** mac_verified
- **source** foxhound #586 (+22% PC) & VIctory-xmem #408
- **outcome** foxhound #586 worsened p95 (86->105-111 ms); xmem #408 raised CPU planning time.
- **lesson** Benchmark on real Apple UMA reporting p95/p99 & CPU+GPU totals.
- **instead_see**
  - `pat-residency-cliff`
  - `hyp-tiled-poolheap-alias`

### dead-skip-compute-async-residency

- **title** Skipping compute PSOs on cold cache & ASYNC_RESIDENCY
- **domain** Scheduling & Locking
- **evidence** mac_verified
- **source** MacBox #47 (M5 24 GB) & ForjaVI
- **outcome** Skipping compute PSOs corrupted DoF/foliage; ASYNC_RESIDENCY caused title exits.
- **lesson** Always wait on compute PSOs (MACBOX_COMPUTE_BUDGET_MS=3000) & manage residency synchronously.
- **instead_see**
  - `pat-evict-offlock-reaper`
  - `pat-residency-cliff`

### dead-linear-rt-aliasing

- **title** Replacing tiled Metal render targets w/ linear pool views (BAREMETAL_TARGETS_IN_TITLE=1)
- **domain** TBDR & Compression
- **evidence** mac_verified
- **source** BareMetalVI #993 (240s A/B)
- **outcome** Median FPS collapsed 4.0->1.5 (world entry 109->149 s) for only ~300 MiB saved.
- **lesson** Keep native tiled RTs for TBDR compression; use tiled MTLHeapTypePlacement aliasing.
- **instead_see**
  - `pat-minimal-tex-usage`
  - `hyp-tiled-poolheap-alias`

### dead-cb-oversplit-4gb-cap

- **title** Over-splitting command buffers (PASSES_PER_BUFFER=8) & tight 4 GB texture cap on 24 GB
- **domain** Command Encoding & Indirect
- **evidence** mac_verified
- **source** BareMetalVI #1000 (M1 Max 32 GB) & #993 (M5 Pro 24 GB)
- **outcome** 57->92 CBs clocked M1 Max GPU down 1,050->780 MHz (4.35->2.83 FPS)
- **lesson** Feed GPU w/ fewer, larger CBs & log GPU MHz alongside FPS.
- **instead_see**
  - `bn-shared-metal4-cbs-indirect`
  - `bn-ft-metalvi-cbs`

### dead-dense-icb-4gb-arena

- **title** >4 GiB zero-copy arena views, blind external GC & dense ICBs (>25-42% active)
- **domain** Command Encoding & Indirect
- **evidence** mac_verified
- **source** Bloodborne 0.5.5, shadPS4 #4877, MoltenVK #2898 / mach9 #61
- **outcome** >4 GiB zero-copy views froze macOS; shadPS4 GC scanned ineligible assets freeing 0 B
- **lesson** Use bounded copies >4 GiB, skip ineligible GC entries, gate ICB to sparse batches.
- **instead_see**
  - `pat-icb-indirect`
  - `hyp-root-indexed-residency`

### dead-heldwork-texback-pair

- **title** Combining aggressive held-work polling/trap rewrites (#40) w/ MACBOX_TEXTURE_BACK=1 blindly
- **domain** Readbacks & Depth
- **evidence** mac_verified
- **source** MacBox GDK #40 (M5 Max 48 GB, Dec 4)
- **outcome** Each works alone (13-16 FPS), but combined halved FPS (9-14->5-8) or hit 0.2-0.4 FPS (3-6 s GPU gaps).
- **lesson** Regression-test fence/readback & early-wake/trap-rewrite pairs together.
- **instead_see**
  - `pat-depth-blit-readback`

### dead-pc-vram-scaffolding

- **title** Copying discrete-PC VRAM/PCIe scaffolding (shadow.rs, 80% spillover, 256 MiB sparse, 256 GB caches, dynamic stream shrink, LARP_COPY_SCATTER, SPARES_ROOM=64)
- **domain** Memory & Residency
- **evidence** mac_verified
- **source** larpcity/larp UMA architecture audit
- **outcome** Shadowing/staging/80% spillover/LARP_COPY_SCATTER (host/scatter.rs) dup DRAM into ~13.7 GiB cliff
- **lesson** MTLStorageModeShared <4 GiB, tiled MTLHeaps (1-2 spares) + band step, <=8 GiB F_NOCACHE caches.
- **instead_see**
  - `pat-residency-cliff`
  - `hyp-band-step`

### dead-8-rec-threads-madvise

- **title** Scaling recording threads 5 -> 8 on 4-6 P-core Macs or porting DiscardVirtualMemory to madvise(MADV_FREE)
- **domain** Scheduling & Locking
- **evidence** mac_verified
- **source** ForjaVI & nxnative Darwin tests vs larp subrender.rs/streamed.rs
- **outcome** 8 threads oversubscribe 4-6 P-core Macs; mprotect(PROT_NONE)+madvise(MADV_FREE) frees 0 B on Darwin.
- **lesson** Cap recording <= P-cores; reclaim CPU pages via 16 KiB mmap(PROT_NONE, MAP_FIXED).
- **instead_see**
  - `pat-pe-core-qos-affinity`
  - `trap-madvise-darwin`

### dead-unthrottled-span-prune

- **title** Unthrottled per-refresh span pruning (SPAN_PRUNE=1)
- **domain** Memory & Residency
- **evidence** mac_verified
- **source** BareMetalVI #1005
- **outcome** Adds ~137 ms CPU/frame once tracked spans exceed IDLE_SPANS by rescanning every refresh.
- **lesson** Rate-limit or bucket-index span pruning incrementally.
- **instead_see**
  - `hyp-destinations-bitmask`
  - `pat-watch-compaction`

### dead-blind-eviction-quotas

- **title** Blind eviction quotas counting non-evictable or subsumed live entries
- **domain** Memory & Residency
- **evidence** mac_verified
- **source** BareMetalVI #8 & MacBox #84
- **outcome** COLD_HEAP_EVICT killed live bindless textures; budget.live counted RTs/depth
- **lesson** Gate eviction on read marks; exclude RTs/depth & subsumed spans.
- **instead_see**
  - `pat-evict-offlock-reaper`
  - `hyp-root-indexed-residency`

### dead-legacy-finite

- **title** Unchecked LEGACY_FINITE / forcing finite-only FP math globally
- **domain** Shaders & MSL
- **evidence** pc_verified
- **source** larpcity/larp (levers.rs audit)
- **outcome** Global finite-only math breaks shaders relying on NaN/Inf propagation in lighting/tonemapping.
- **lesson** Use guarded LEGACY_NEUTRAL / MINMAX_NONZERO or per-MRT colour-guard clamping.
- **instead_see**
  - `pat-cfg-uav-bvhbox-zero-loss`
  - `hyp-fnconst-colour-guard`

### dead-tile-balance-cap

- **title** Arbitrary tile/work-balance cap on compute & render scheduling
- **domain** Scheduling & Locking
- **evidence** pc_verified
- **source** larpcity/larp scheduling audit
- **outcome** Artificial tile/work-balance caps starve active passes & add jitter w/o lowering peak GPU ms.
- **lesson** Use P/E-core QoS budgeting & frame-leased allocators instead.
- **instead_see**
  - `pat-pe-core-qos-affinity`
  - `hyp-mtl4-allocator-fillclose`

### dead-dstorage-same-hash

- **title** Skipping DirectStorage / BCPack requests solely on matching source hash
- **domain** Formats & Storage
- **evidence** pc_verified
- **source** larpcity/larp (dstorage/store.rs audit)
- **outcome** Skipping uploads on matching source hash alone leaves stale/mismatched destination mips/views.
- **lesson** Key caches on decoder version + full destination descriptor/mip identity.
- **instead_see**
  - `pat-bcpack-bc7-shift`
  - `hyp-destinations-bitmask`

### dead-clamp-mesh-65535

- **title** Blindly clamping indirect mesh dispatches to 65,535 or dropping (n,0,0) records
- **domain** Command Encoding & Indirect
- **evidence** mac_verified
- **source** MacBox #66 & Apple Feature Tables
- **outcome** Dropping (n,0,0) creates black sand; 65,535 exceeds M1/M2 1,024-group mesh cap
- **lesson** Use indirect.rs::guard() (min(g.x,65535u),1,1), split >1,024 M1/M2 grids,
- **instead_see**
  - `pat-indirect-pass-split-1dmesh`
  - `hyp-indirect-watchdog-clamp`

### dead-quad-targetset-prewarm

- **title** Exhaustive Cartesian quad / render-target-set prewarming (6,924 redundant PSOs)
- **domain** Scheduling & Locking
- **evidence** pc_verified
- **source** larpcity/larp (pipeline/make.rs)
- **outcome** Cartesian quad/target-set prewarm bloats to 6,924 PSOs, wasting GBs RAM & startup minutes.
- **lesson** Deduplicate exact quad keys (~451) + prewarm-drop/skip-on-disk.
- **instead_see**
  - `hyp-pso-warm-cullfirst`

### dead-watchdog-kill

- **title** Disabling or killing the title/GPU hang watchdog vs fixing blocking locks
- **domain** Scheduling & Locking
- **evidence** mac_verified
- **source** BetterXen #879 & BareMetalVI lock audits
- **outcome** Disabling hang watchdogs turns lock stalls into silent unkillable ?E kernel freezes.
- **lesson** Fix lock ordering (drop remap_lock before D3D12) & clamp corrupt indirect counts.
- **instead_see**
  - `bn-ft-prep-mullion-deadlock`
  - `bn-native-title-lock`

### dead-console-bvh-rehydrate

- **title** Rehydrating/caching raw console-layout BVH blobs on frames w/o invalidation
- **domain** Ray Tracing
- **evidence** pc_verified
- **source** larpcity/larp (rt.rs) & MacBox #71
- **outcome** Reusing raw console BVH blobs breaks AS pointers -> night RT green tint or faults.
- **lesson** Decode Format 16/53, batched Metal AS compaction + xmem #429 invalidation, missed_va.
- **instead_see**
  - `pat-hwrt-tlas-fast-intersect`
  - `guest-bvh-formats`

### dead-lazy-physical-sections

- **title** Lazy physical-section residency & 64 MiB chunk splitting
- **domain** residency
- **evidence** mac_verified
- **source** MacBox #58/#94 (filiph07, M4 Pro 24 GB)
- **outcome** Lazy physical sections & 64 MiB chunking failed: 63/63 chunks of 3,977 MiB mapped a page in 60 s.
- **lesson** Do not split physical sections lazily; cut 5.6 GB live textures/RTs or step bands.
- **instead_see**
  - `hyp-band-step`
  - `hyp-tiled-poolheap-alias`

### dead-float-emu-plain-m1

- **title** Blanket FLOAT_EMU=plain stripping denormals, signed-zero & sin/cos on M1
- **domain** shaders
- **evidence** mac_verified
- **source** ForjaVI #13 (Animacustoms, M1 Max 32 GB)
- **outcome** VICTORY_FLOAT_EMU=plain (denormal, signed-zero, sin/cos) gave 0% gain (13.17 vs 13.20 FPS) as Metal
- **lesson** Target v_mul_legacy_f32 specifically rather than blanket-stripping float ops.
- **instead_see**
  - `pat-cfg-uav-bvhbox-zero-loss`

### dead-present-thread-memwalk

- **title** Synchronous working-set/memory-footprint walk on present thread (250 ms)
- **domain** Scheduling & Locking
- **evidence** pc_verified
- **source** larp #1000 (overlay/perf.rs) + Apple task_info docs
- **outcome** Querying PrivateWorkingSetSize (Wine HUDs) or task_info(TASK_VM_INFO)/mach_vm_region on present every
- **lesson** Sample memory on 1 Hz QOS_CLASS_UTILITY background thread; read relaxed AtomicU64 on present.
- **instead_see**
  - `pat-pe-core-qos-affinity`

### dead-dedicated-tex-vs-heap

- **title** Dedicated allocation per streamed texture vs 32 MiB heaps (+ staging/wrap-churn tuning)
- **domain** Memory & Residency
- **evidence** mac_verified
- **source** MacBox #58 (filiph07, M4 Pro 24 GB)
- **outcome** Saved 0.4 GiB but caused ~2,400 residency adds/5 s, GPU idle 35->129 ms/f.
- **lesson** Keep 32 MiB heaps for read-only textures.
- **instead_see**
  - `pat-residency-cliff`
  - `hyp-band-step`

### dead-display-sync-off

- **title** CAMetalLayer.displaySyncEnabled = NO (VICTORY_METAL_DISPLAY_SYNC=0)
- **domain** Display & HDR
- **evidence** mac_verified
- **source** ForjaVI (M5 Pro 24 GB, 165 Hz)
- **outcome** Crashed median FPS 25.1 -> 14.8 and caused title crashes.
- **lesson** Keep displaySyncEnabled = YES and use a 120 Hz ProMotion presentation link.
- **instead_see**
  - `pat-retina-metalfx`
  - `pat-hdr-edr-compose`

### dead-global-fragment-fence

- **title** Global waitForFence:beforeStages:MTLRenderStageFragment, barrier-state wait & pointer-eq pass merge
- **domain** Command Encoding & Indirect
- **evidence** mac_verified
- **source** ForjaVI #13 (Animacustoms, M1 Max 32 GB)
- **outcome** Global fragment fence triggers OutOfMemory->PageFault->black screen in ~1m
- **lesson** Require per-resource dependency tracking (or parentTexture+mip+slice attachment matching).
- **instead_see**
  - `pat-serial-compute-direct`
  - `bn-shared-wave64-hwrt-ir`

### dead-eyeball-timestep-rcpps

- **title** Eyeballing FPS w/ VICTORY_TIME_STEP_MAX=0.25 & NEON LUT rcpps/rsqrtps
- **domain** Scheduling & Locking
- **evidence** mac_verified
- **source** ForjaVI #12 & BareMetalVI #894
- **outcome** Comparing ports by eye w/ VICTORY_TIME_STEP_MAX=0.25 is invalid (real-time ground speed masks ~9 FPS)
- **lesson** Always report warm A/B/B/A native frame times (idle-cinematic loop ±1% variance) and keep
- **instead_see**
  - `pat-pe-core-qos-affinity`

### dead-auto-taa-bypass-upscaler

- **title** Auto-forcing title taa=0 when an external upscaler (MetalFX/DLSS/FSR/DittoSR) is active
- **domain** Display & HDR
- **evidence** pc_verified
- **source** larpcity/larp #1691 (e6f4f6c47)
- **outcome** Automatically forcing taa=0 when an external upscaler (DLSS/FSR/DittoSR/MetalFX) is active was reverted:
- **lesson** Leave title taa at default when routing through FidelityFX mode 7 / MetalFX
- **instead_see**
  - `pat-retina-metalfx`

### dead-pause-wfe-aio-amx

- **title** PAUSE->WFE, POSIX aio/kqueue, cold mmap & AMX for bandwidth GEMV
- **domain** Scheduling & Locking
- **evidence** mac_verified_adjacent
- **source** playport 0162/0163 & deltafin appleHw.md
- **outcome** PAUSE->WFE quintupled >150 ms hitches (3-4->18-26, p99 108->175 ms); cold mmap ran 0.66 GB/s,
- **lesson** Lower PAUSE->YIELD, stream via 4-8 thread F_NOCACHE pread into [MTLBuffer contents],
- **instead_see**
  - `pat-shared-tdp-passive-sync`
  - `pat-directstorage-pread`

### dead-tso-arm-dualview-macos

- **title** Porting tso-arm dual-view page protocol to macOS
- **domain** Guest ISA & CPU
- **evidence** mac_verified_adjacent
- **source** DustinHab/tso-arm & oryon-tso
- **outcome** Requires 4 KB pages (Darwin 16 KiB -> 4x false sharing), caps at 11-15 threads before falling back,
- **lesson** Use stock macOS 26.5+ thread_set_x86_64_compat() on entitled builds,
- **instead_see**
  - `hyp-post-rosetta-hwtso-twotrack`
  - `hyp-arm64-fpcr-ah-aot`

### dead-spirv2air-frontend-gen9

- **title** Using spirv2air's SPIR-V translator frontend as-is for Xbox Series / PS5
- **domain** Shaders & MSL
- **evidence** mac_verified_adjacent
- **source** xenios-jp/spirv2air op-coverage audit
- **outcome** Rejects 8/16/64-bit types, matrices, RWTexture, OpMemoryBarrier, 64b/float atomics,
- **lesson** Extract ONLY its 141.2 KiB airbc+airkit+metallib writer under your own IR,
- **instead_see**
  - `pat-cold-msl40-builtins`
  - `hyp-direct-air-and-nax-frontier`

### dead-ane-skinning-bc7-iokit-m1

- **title** Offloading dynamic skinning/cloth or BC7 to ANE, direct IOKit ANE & M1 HWX
- **domain** Shaders & MSL
- **evidence** mac_verified_adjacent
- **source** maderix/ANE, tmc/apple v0.6.21 & Basalt
- **outcome** ANE bakes weights immutably; BC7 is fixed-function GPU HW; W8A16 0x gain; direct IOKit AMFI-kills
- **lesson** Use public MTLFXTemporalDenoisedScaler / GPU NAX on M5/M6 and standard Metal compute/samplers.
- **instead_see**
  - `hyp-rrdecode-metalfx-denoised`
  - `hyp-direct-air-and-nax-frontier`

### dead-bolt-macho-ghccc-spill

- **title** LLVM BOLT on Mach-O, ghccc AArch64 TCO & BareMetalVI ABI/write-set spill
- **domain** Guest ISA & CPU
- **evidence** mac_verified
- **source** LLVM #72205 & BareMetalVI #912 (4cf1caee)
- **outcome** Upstream llvm-bolt is Linux ELF-only; AArch64 canGuaranteeTCO rejects ghccc
- **lesson** Use Clang PGO + Apple ld -Wl,-order_file for 192 KiB L1i layout,
- **instead_see**
  - `hyp-post-rosetta-hwtso-twotrack`
  - `pat-arm64-neon-helpers`

### dead-pc-micro-passes-d3dmetal

- **title** M4 Max negative-result blacklist: SM 6.2 f16, Wave32 barrier strip, wide-load fold, 256-commit merge & 1:1 DXIL->HLSL
- **domain** Shaders & MSL
- **evidence** mac_verified
- **source** larp-macos 5e39f95 (M4 Max 128 GB, Wine 26.3 + D3DMetal 4.0b3)
- **outcome** Lowering SM 6.2 f16 (14.5->13.4 FPS), Wave32 barrier strip (0%), wide-load fold (0%),
- **lesson** Target tiled shadow programs, ray-resolve compute, and barrier scope vs DXIL
- **instead_see**
  - `pat-cfg-uav-bvhbox-zero-loss`
  - `pat-apple-gpu-codegen-hygiene`

### dead-inline-ntc-uma-scatter

- **title** Per-pixel inline NTC decode in translated shaders & GPU compute scatter for CPU-produced UMA writes
- **domain** Memory & UMA
- **evidence** apple_docs
- **source** Apple Silicon UMA & M5/M6 NAX TensorOps architecture audit
- **outcome** Inline NTC fails even on M5/M6 NAX (uncorrelated BCn breaks 32x32 matmul2d tiles)
- **lesson** Use native TMU BC1-7/ASTC + Placement Sparse; zero-copy MTLStorageModeShared rings for
- **instead_see**
  - `pat-bcpack-tables`
  - `trap-mpp-tensorops-ane-gates`

### dead-silent-force-opaque-cuts

- **title** Global FORCE_OPAQUE on alpha-test foliage/hair or silent TMax/volumetric cuts sold as zero-loss
- **domain** Ray Tracing
- **evidence** mac_verified
- **source** RT Tier A/B/C integrity audit (macOS Metal RT)
- **outcome** Global RAY_FLAG_FORCE_OPAQUE turns foliage/hair solid (-33% pass time)
- **lesson** Use assume_geometry_type(triangle) ONLY in Tier A when procedural AABBs==0 & certified opaque.
- **instead_see**
  - `pat-bvh-lanes`
  - `pat-hwrt-tlas-fast-intersect`

### dead-dxc-o0-and-f16-overlap

- **title** DXC -O0 large compute compile & ARM64 FG_OVERLAP / MERGE_TARGETS / NATIVE_F16
- **domain** Shaders & MSL
- **evidence** mac_verified
- **source** BetterXen #901/#904 (Mullion v0.5) & rustory-vi 6dc5e48 (Pure ARM64)
- **outcome** DXC -O0 bloats DXIL 3x (~1.5 MB), exploding Metal PSO compile 1.6->13.1 s
- **lesson** Use background -O3 prewarming 45-163 s ahead (#904); keep FG overlap/merge/f16 opt-in.
- **instead_see**
  - `pat-mullion-spec-bg`
  - `pat-native-f16-mvk`

### dead-skip-pso-draws-and-heap-unwatch

- **title** Skipping async-PSO draws, NMT_PAGES=heaps, per-index descriptor skip & FORCE_NON_OPAQUE callbacks
- **domain** Shaders, Residency & Encoding
- **evidence** mac_verified
- **source** mullion #541/#543, srt54558 #158/#153, BareMetalVI #1023
- **outcome** Skipping async-PSO draws corrupts frames/queries (#541/#543 rejected)
- **lesson** Use CreateComputeShader prewarm + cores-1 pool (#540/#542), split locks (#109),
- **instead_see**
  - `pat-cpu-offlock-pace-remirror`
  - `pat-hwrt-tlas-fast-intersect`

### dead-heap-defer-licm-conserv-keeppso

- **title** v3.6 negative results: HEAP_DEFER_GUARD=1, per-loop LICM cap, default conservative raster, KEEP_GRAPHICS_PIPELINES=1 & locked cache
- **domain** CPU & GPU Tuning
- **evidence** mac_verified
- **source** srt54558 #223/#250/e00a399, BareMetalVI #1085, larp-macos c97f36c, WinMac #15
- **outcome** HEAP_DEFER_GUARD=1 exploded dirty scan 0.62M->4.68M (p95 73->113 ms, >100 ms hitches 0-2->22-25); LICM +3 ms.
- **lesson** Verify GPU counters before toggling denoisers; keep conserv raster opt-in; drop heap-defer guard & locked shared view caches.
- **instead_see**
  - `pat-perthread-mirror-xma-lut`
  - `pat-agx-neutral-passes-wave-atomics`

### dead-agx-fast-valu-and-cleanup-caps

- **title** Ungated agx_fast_valu=1 (#256 +22.63 ms compute) & count-only cleanup caps (4b9b494)
- **domain** Shaders & Memory
- **evidence** mac_verified
- **source** srt54558 #256 (90f1e69 / 834036e) & Stefan2142 4b9b494 (94-min run)
- **outcome** agx_fast_valu=1 omitted <Apple11 denormal gating and regressed M4 Pro compute +22.63 ms (28.63->51.26 ms, 21.2->14.0 FPS); 4b9b494 REAP_MAX/EVICT_MAX capped count not time (55/366 >10.5 ms, up to 48.1 ms; 2,000 releases = 30-36 ms).
- **lesson** Isolate paired MemCache vs fast_fp early-out flags and gate HW DAZ/FTZ <Apple11; bound cleanup work by wall-clock time budget, not object count.
- **instead_see**
  - `pat-agx-neutral-passes-wave-atomics`
  - `pat-evict-offlock-reaper`

### dead-wave4-lds-elision-and-sparse-rt-alias

- **title** VODKA Wave 4 reverts: blind LDS-elision, accept_any_intersection, execute_own & size64 sparse RTs
- **domain** Shaders, RT & Memory
- **evidence** pc_verified_mac_untested
- **source** vodka d29b40a & a446760
- **outcome** Blindly eliding Wave64 cross-half LDS barriers or blanket accept_any_intersection(true) breaks shadows consuming hitT/alpha (d29b40a); out-of-band execute_own / unbounded pending closes break SharedEvent epochs (a446760); SparseSize64 transient RTs disable TBDR compression.
- **lesson** Keep cross-half barriers unless prover-verified, guard accept_any_intersection on non-hitT/alpha shadows, preserve behind_copies + MOST_PENDING_CLOSES=64, and never back transient RTs w/ size64 sparse.
- **instead_see**
  - `pat-cfg-uav-bvhbox-zero-loss`
  - `pat-minimal-tex-usage`

### dead-reserve-pso-worker-and-singlecb-bias

- **title** WINMAC_METAL_RESERVE_WORKER=1 foreground PSO reservation, single-CB first-use bias & Apple9 all-FP32/Winograd epilogues
- **domain** Shaders & Scheduling
- **evidence** mac_verified
- **source** WinMac #56/#78 & pikandchute #1
- **outcome** Reserving a PSO compiler worker for foreground requests (WINMAC_METAL_RESERVE_WORKER=1) raised gameplay readiness misses 4->187 and waits 0.22->2.45 s on M5 Pro/base M5 by starving background prebuilds (offline whole-batch 4.01->5.71 ms). Single-CB first-use pipeline timing shows 28.1 vs 16.8 us bias. On pre-M5 Apple9 M4 Max (pikandchute #1), all-FP32 regresses ~2% on direct CNB and CT64 Winograd is 11-15% slower than direct 3x3.
- **lesson** Do not reserve dedicated foreground PSO workers; warm both pipelines inside each CB before ABBA timing; on Apple9 M4 Max use selective simd_fp32_policy (INT32 epilogues dual-issue with saturated FP pipe) and keep direct 3x3 on CT64.
- **instead_see**
  - `pat-msc-serial-and-balanced-prewarm`
  - `pat-fsr4-nax-int8-mfxswitch`

### dead-nobounds-global-and-madvise-linux-myth

- **title** Blanket nobounds_compute, Linux MADV_DONTNEED myth, ~8 us barrier constant & Apple9 HW RT blacklist
- **domain** Shaders, Memory & RT
- **evidence** mac_verified
- **source** srt54558 #279/#367, vodka-macos #20/#2, WinMac #344
- **outcome** Blanket nobounds_compute breaks culling/indirect/OOB_SELECT=3/NUM_RECORDS=0; XNU MADV_DONTNEED maps to VM_SYNC_DEACTIVATE (does NOT zap PTEs or zero-fill like Linux); ~8 us barrier is NOT universal (intra-TG is sub-us); D3DMetal 4b4 HW RT crash is NOT a universal Apple9 law (M4 Max ran 78m/210m+ clean); official mesh payload limit is 16,384 B (not 32,768 B threadgroup memory).
- **lesson** Scope bounds removal strictly to verified compute allowlists; treat XNU deactivation separately from Linux MADV_DONTNEED; bisect driver/loader pairs before blacklisting Apple9 HW RT; use 16,384 B mesh payload cap.
- **instead_see**
  - `pat-winmac-381-f16-and-pixelformatview`
  - `pat-residency-eviction-and-lazy-sparse`
  - `pat-encoder-retention-and-indirect-hoist`

### dead-v311-dualqueue-coldwait-discards

- **title** v3.11 Dead Ends: #321 dual-queue, 1s wait, 32 MiB heap & FG discards
- **domain** TBDR, Runtime & Heaps
- **evidence** mac_verified
- **source** srt54558 #321, WinMac 5a3113f/#465, ZverDVD, macvan
- **outcome** #321 dual-queue (13-19 vs 20 FPS, UAF, ABI 41); WAIT_MS=1000; BUF_HEAP_MB=32 (10->86 heaps); pass 32 TABLES; ZverDVD NOBOUNDS_ALL/NOFENCE/PAR_MIN=512/PULL_CULL/PASS_HOIST/PULL_MERGE/SKIP_DISPATCH; macvan join/reuse; frac afterMinimumDuration: (80% late).
- **lesson** Single-queue; 100 ms wait; bigger buf heaps; whole-refresh FG.
- **instead_see**
  - `pat-v311-mtl4-inline-residency-pso`

### dead-baremetal-guest-mixed-demote

- **title** Demoting mixed guest-descriptor refusals (BAREMETAL_GUEST_MIXED=0)
- **domain** Guest Validation & UMA
- **evidence** mac_verified
- **source** BareMetalVI #1132 (closed, warm 300s A/B)
- **outcome** Despite mixed guest-descriptor refusals representing 580,360 / 96.5% of 601,684 refusals in a 1200s census, BAREMETAL_GUEST_MIXED=0 delivered zero gain (strict 24.3/24.2 fps, 6,976/6,912f vs demote 24.3 fps, 6,976f).
- **lesson** Keep strict guest-descriptor validation enabled by default; high refusal counts do not guarantee frame-time savings without verifying critical-path cost.
- **instead_see**
  - `pat-watch-compaction`
  - `pat-apple7-ablation-pager-recordhigh`

### dead-barrier-reach-thermal-cpu

- **title** BARRIER_REACH=1 (~3.3M reachability checks) under thermal level 2
- **domain** TBDR & Thermal
- **evidence** mac_verified
- **source** sahib453/WinMac #241 (77ead6e, M4 Max 36G macOS 27.2.1)
- **outcome** Over 117,615 CBs, BARRIER_REACH=1 ran ~3.3M checks adding +6-12 ms CPU (Frame-GPU gap 0.00->6.10 ms) under thermal level 2 and dropping real FPS 28.88 -> 24.92.
- **lesson** Avoid expensive per-CB CPU barrier-reachability graph walks on shared-TDP MacBooks; use targeted static/CFG barrier pruning instead.
- **instead_see**
  - `pat-apple9-serial-compute-f16-rtfast`
  - `pat-cfg-uav-bvhbox-zero-loss`

### dead-live-compile-slots2-qos-starvation

- **title** LIVE_COMPILE_SLOTS=2 + QOS=1 mesh PSO starvation past frame 1200
- **domain** Runtime & PSO Scheduling
- **evidence** mac_verified
- **source** sahib453/WinMac #241 / #598 (Rosetta & ARM64)
- **outcome** Restricting LIVE_COMPILE_SLOTS=2 together with QOS=1 starved mesh PSO compilation once past frame 1200, collapsing real FPS from 25.86 down to 8.50.
- **lesson** Do not combine tight live-compile slot caps with deprioritized QoS on mesh-heavy streaming phases; fix Mach precedence mapping and keep adequate compile concurrency.
- **instead_see**
  - `pat-pe-core-qos-affinity`
  - `pat-v311-mtl4-inline-residency-pso`

### dead-desc-lock-sharding-air-regression

- **title** Per-thread descriptor lock sharding regressing 10c fanless M5 Air (83x microbench trap)
- **domain** CPU Wall & Synchronization
- **evidence** mac_verified
- **source** sahib453/WinMac #600 (Coderunner07 M5 Air 16 GB 6-run ABBAAB)
- **outcome** Won 83x in synthetic offline microbench (1,824 -> 22 ns) and ran neutral on 16c M4 Max, yet regressed 10c fanless M5 Air 17.5 -> 14.6 rendered FPS (p95 76 -> 101 ms) when stacked with #583.
- **lesson** Never ship offline CPU microbenchmark wins without real-title interleaved ABBAAB verification on a constrained 4P+6E fanless Air.
- **instead_see**
  - `pat-pe-core-qos-affinity`
  - `pat-winemetal-native-addr-wait`

### dead-f16-fptrunc-cache-bust-fds12

- **title** Busting shader caches solely for speed-neutral native fptrunc narrowing (FDS #12)
- **domain** Shaders & Codegen
- **evidence** mac_verified
- **source** Florida Driving Sim #12 (singhalrishi27 M2 Max interleaved A/B)
- **outcome** Native fptrunc (3 ops vs 18-op f16_bits_rne) matched IEEE RNE bit-for-bit across 253,984 inputs, but real frame-time delta was +0.1 ms (95% CI -0.9 to +2.2 ms, speed-neutral).
- **lesson** Verify real-title frame-time wins before invalidating user shader caches for instruction-count micro-optimizations.
- **instead_see**
  - `pat-sampler-lodbias-sec-and-m1-clean`
  - `pat-compute-only-nobounds-and-f16-rne`

### dead-m3pro-18gb-priority-arena-combo

- **title** Stacking METAL_THREAD_PRIORITY=1 + HOT_CODE=1 + ARENA_KEEP=256 on 18 GB M3 Pro (WinMac #630)
- **domain** CPU Scheduling & 18 GB UMA
- **evidence** mac_verified
- **source** sahib453/WinMac #630 (ropro64 M3 Pro 18 GB v0.1.18 A/B)
- **outcome** Tripled sub_wait_ms (9.76 -> 28.56 ms) and caused 10x more skipped frames on M3 Pro 18 GB (while WINMAC_NATIVE_ATOMICS=1 halved >=130 ms GPU stalls with 0 errors).
- **lesson** Do not stack aggressive thread priority elevation and oversized arena retention on 18 GB Macs; benchmark each lever individually on constrained RAM/core counts.
- **instead_see**
  - `pat-darwin-short-yield-rosetta-pri63`
  - `pat-split-present-adaptive-residency`

### dead-short-yield-m3pro-live-regression

- **title** Default-Enabling WINMAC_SHORT_YIELD=1 on Constrained P-Cores (WinMac #871 Live Drive)
- **domain** Darwin Scheduling
- **evidence** mac_verified
- **source** sahib453/WinMac #871 (M3 Pro 18 GB live driving vs #623 synthetic Sharka ABBA)
- **outcome** Regressed live M3 Pro 18 GB driving -22.0% (16.05 -> 12.52 FPS), inflated p99 91.7 -> 128.2 ms, and increased hitches 2.9x despite 420x-1,633x synthetic sched_yield wake wins in #623.
- **lesson** Never default-enable WINMAC_SHORT_YIELD=1 / PTHREAD_YIELD_TO_ZERO=0 globally without live-driving ABBA on constrained P-core counts; removing yield back-off lets spin-pollers starve sibling submit/render threads.
- **instead_see**
  - `pat-darwin-short-yield-rosetta-pri63`
  - `hyp-xnu-unfairlock-clutch-qos-workgroup`

### dead-kept-mips-128-flush-storm

- **title** Aggressive WINMAC_KEPT_MIPS_MB=128 Static Mip Ceiling (WinMac #871)
- **domain** 16-18 GB UMA
- **evidence** mac_verified
- **source** sahib453/WinMac #871 (M3 Pro 18 GB)
- **outcome** Triggered ~9.7 GiB of continuous mip flushes, regressed FPS -16.9%, and spiked p99 +32 ms without reducing swap pressure.
- **lesson** Ultra-tight static mip ceilings thrash the live working set without lowering swap; stay inside 16:9 1080p/720p pools (#674) and tie mip eviction to live UMA budget.
- **instead_see**
  - `pat-16gb-1080p-pool-cliff-and-queue-heap-order`
  - `trap-baremetal-rt-off-swbvh-and-mip768`

### dead-async-offscreen-ring-gpu-bound

- **title** Async Offscreen Present Ring Under Heavy GPU-Bound Loads (HedgehogWSI v0.6.x)
- **domain** Presentation & WSI
- **evidence** mac_verified_adjacent
- **source** masterhej/HedgehogWSI v0.6.0-v0.6.2 (M4 GPU-bound latency audit)
- **outcome** Worsened end-to-end latency by +5.0 to +6.4 ms while burning 1.49-1.56 ms extra GPU copy time and 14 MB VRAM under heavy GPU-bound workloads.
- **lesson** Use direct maximumDrawableCount=2 (-16.65 ms) + pre-input JIT pacing (-14.53 ms, 0 ms copy) when GPU-bound; reserve async offscreen rings strictly for CPU-stalled SyncInterval=0 nextDrawable() blocks.
- **instead_see**
  - `pat-archive-strip-ildb-mmap-shaders-hdr10-wsi`
  - `pat-split-present-adaptive-residency`

### dead-baremetal-pool-direct-cache-1120

- **title** 64-Slot last_pool Direct Cache Alone for Placed Texture Sync (BareMetalVI #1120)
- **domain** Streaming & CPU Sync
- **evidence** mac_verified
- **source** BareMetalVI #1120 superseded by #1205 (341438ed) in v15 main
- **outcome** Cut M1 lookup search -64% in isolated microbench but left the underlying 99% idle placed-texture scan storm unsolved across 50,000 textures.
- **lesson** Attack the O(N) idle-texture scan directly via BAREMETAL_TEXTURE_AT_REST (-94.7% comparisons, ~-6.1 ms/f M4 Max) and BAREMETAL_SYNC_BESIDE rather than micro-caching lookups.
- **instead_see**
  - `pat-mtl4-idle-union-and-texture-at-rest`
  - `pat-coalesced-blits-lockfree-staging-streamwatch`

### dead-vodka-inline-bind-uncapped-59

- **title** LARP_INLINE_COMPUTE_V2 + INLINE_GRAPHICS_BIND Under Uncapped GPU-Bound FG=0 (vodka-macos #59)
- **domain** Metal 4 & Bindless
- **evidence** mac_verified
- **source** mathiash98/vodka-macos #59 (M5 Max uncapped FG=0 A/B)
- **outcome** Uncapped M5 Max ran 35.83 FPS inline vs 35.22/35.88 stock while regressing 1% low 25.0 -> 20.5 FPS at 99.9% GPU saturation.
- **lesson** CPU-side inline binding tweaks cannot lift a 99.9%-saturated GPU wall and can hurt 1% lows; measure GPU idle union first (#843) and target GPU pass/RT bottlenecks when saturated.
- **instead_see**
  - `pat-mtl4-queue-residency-and-fastsync-recovery`
  - `pat-mtl4-idle-union-and-texture-at-rest`

### dead-lazy-cleared-rt-blank-menus

- **title** Lazy Allocation of Cleared Render Targets Until First Draw (8528ef87)
- **domain** UMA & Render Targets
- **evidence** pc_verified
- **source** 8528ef87 (PC/porting RT lazy-alloc experiment)
- **outcome** Produced blank menus whenever UI or compositing passes sampled or resolved a freshly cleared RT before any geometry drew into it.
- **lesson** Never defer physical backing allocation of cleared render targets past clear/composite boundaries; use Memoryless + lazy Private materialization only on non-sampled attachments (Mullion #583).
- **instead_see**
  - `pat-tbdr-occlusion-defer-msaa-elide-rtcompress`
  - `hyp-16gb-antifrag-and-worksteal-pretrans`

### dead-baremetal-close-time-desc-bitmaps-1229

- **title** Close-Time Descriptor Dirty Bitmaps (BareMetalVI #1229: Net +2.74M CPU Cycles Regression)
- **domain** CPU Submit & Descriptors
- **evidence** mac_verified
- **source** BareMetalVI #1229 (CPU cycle profiling A/B)
- **outcome** Saved 1.91M submit cycles but added +4.65M command-list recording cycles for a net +2.74M CPU cycle regression.
- **lesson** Do not move descriptor-scanning cost into per-draw recording bitmaps at command-list close; use persistent VA-indexed slots (Hayt #64) or resting-texture pruning (#1205).
- **instead_see**
  - `pat-hayt-struct-refresh-cache-and-upload-once`
  - `pat-mtl4-idle-union-and-texture-at-rest`

### dead-winmac-914-alias-before-silent-stall

- **title** WINMAC_MTL4_ALIAS_BEFORE=1 Alone Does Not Prevent Zero-iogpu Silent Present Stalls (WinMac #914)
- **domain** Metal 4 Sync
- **evidence** mac_verified
- **source** WinMac #914 (M4 Max 9-minute negative gameplay test)
- **outcome** Zero-iogpu silent present stalls still occurred with WINMAC_MTL4_ALIAS_BEFORE=1 enabled alone.
- **lesson** Surgical alias barriers (#893) fix alias hangs/overhead, not Metal 4 MTLEvent timeout silent stalls; pair with cross-queue gate HG_RS, 8 s watchdog (Hayt #155), and dual retirement accounting.
- **instead_see**
  - `pat-hayt-120-155-async-mtl4-fg-and-q4-gate`
  - `trap-mtl4-event-timeout-asymmetry-silent-q4`

### dead-hayt-152-gpu-icb-compaction-air16

- **title** GPU Compute ICB Compaction on Fanless 16 GB MacBook Air (Hayt #152 Negative ABBA)
- **domain** TBDR & Thermal Equilibrium
- **evidence** mac_verified
- **source** Hayt #152 (fanless 16 GB Apple10 MacBook Air warm ABBA)
- **outcome** GPU compute ICB compaction regressed sustained frame rate on fanless 16 GB Air and was dropped.
- **lesson** On fanless Airs, extra compute-compaction power degrades thermal equilibrium (P_sustained <= P_thermal) more than burst draw savings help; gate compaction on active-cooled ABBA wins.
- **instead_see**
  - `pat-baremetal-1253-lds-atomics-hayt-152-air`
  - `pat-shared-tdp-passive-sync`

### dead-ane-cpuandne-and-bnns-guaranteed-offload

- **title** Core ML .cpuAndNeuralEngine / BNNS Graph Assumed as Guaranteed ANE Offload
- **domain** ANE & ML Offload
- **evidence** apple_docs
- **source** Apple Core ML / MLComputePlan / Accelerate BNNS Docs + Hayt #134
- **outcome** .cpuAndNeuralEngine silently falls back ops to CPU; BNNS Graph runs strictly on CPU/AMX (never ANE); per-frame heap allocs stall real-time loops; W8A8 vs W8A16 has no blanket Apple9-11 ANE contract.
- **lesson** Verify op placement with MLComputePlan, isolate ANE in a thin arm64 XPC worker with zero-copy outputBackings (Hayt #134), and validate W8A8 vs W8A16 per model/chip/OS.
- **instead_see**
  - `pat-hayt-134-xpc-ane-worker-fp16-contract`
  - `pat-ane-coreml-iosurface-fg-offload`

### dead-metal-retry-loaded-mtlfunction-cache

- **title** Retrying Failed Metal Pipelines on Already-Loaded MTLFunctions After XPC Crash (BareMetalVI #1251/#1254)
- **domain** Shader Compilation
- **evidence** mac_verified
- **source** BareMetalVI #1251/#1254 (MTLCompilerService XPC crash audit)
- **outcome** Retrying PSO creation on an already-loaded MTLFunction immediately replays the cached failure in 0-4 ms without recompiling, falsely blacklisting innocent shaders.
- **lesson** Reload MTLLibrary from scratch, pause archive writes, retry strictly solo with compiler-attribution epochs, and write crash memos only on unambiguous solo failure.
- **instead_see**
  - `trap-mtlcompilerservice-xpc-contagion-and-sigterm`
  - `err-winmac-880-mesh-export-order-and-msc-refusal`
