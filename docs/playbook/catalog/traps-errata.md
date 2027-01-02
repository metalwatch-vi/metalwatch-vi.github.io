# Traps, compiler errata and guest quirks | MetalWatch VI v3.18

[Router](../index.md) · [Core](../../playbook.md) · [Source data](../../playbook.json)

## Traps (84)

### trap-residency-queue

- **category** metal_runtime
- **title** Kernel Wire/Unwire cliff (~13.7 GiB on 24 GB) & queue-attached ResidencySet
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** 521k+ Wire/Unwire/8.9s (MVK #2890: 3.4x drop, 83% idle, 0.5-1.2s gap MacBox #58); iogpu.wired_limit_mb can't move ~13.7 GiB cliff.
- **fix** Clamp <=80-85% recMaxWorkingSetSize on 16 GB/Series X; per-CB useResidencySet (<=32/CB) off remap locks.
- **refs**
  - MacBox #58
  - MoltenVK #2890/#2884/#2916
- **related_ids**
  - `pat-residency-cliff`
  - `bn-shared-residency-cliff`
  - `bn-native-start-slow`

### trap-autoreleasepool

- **category** metal_runtime
- **title** Missing @autoreleasepool on .contents, read_texels & background PSO threads
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** 617 MiB/86 s or 3.7 GB/30 m leaks on readback/PSO threads (~2 GB/min).
- **fix** Wrap .contents, MACBOX_TEXTURE_BACK=1, fence waiters, & PSO/reaper jobs in @autoreleasepool (nxnative
- **refs**
  - nxnative #195/#2714
  - MacNativeGames 635fb31
- **related_ids**
  - `pat-evict-offlock-reaper`
  - `pat-depth-blit-readback`
  - `bn-native-leaks-cold-pso`

### trap-madvise-darwin

- **category** darwin_vm
- **title** Darwin mprotect(PROT_NONE) + madvise(MADV_FREE) frees 0 bytes (+ MADV_DONTNEED / F_NOCACHE nuance)
- **severity** High
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** madvise(MADV_DONTNEED) leaves Mach dirty pages resident on Darwin.
- **fix** Use vm_deallocate / mach_vm_map_overwrite or free-lists; never rely on Linux MADV_DONTNEED.
- **refs**
  - nxnative
  - larpcity/larp (dstorage/store.rs)
- **related_ids**
  - `bn-shared-aliased-uma`
  - `dead-8-rec-threads-madvise`
  - `hyp-destinations-bitmask`

### trap-usb-archive

- **category** darwin_vm
- **title** External USB SSD MTLBinaryArchive copies 3.5-5 GB into RAM
- **severity** High
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** NSDataReadingMappedIfSafe treats USB APFS drives as unsafe to mmap, copying 3.5-5 GB archives into Malloc Large RAM.
- **fix** Open local archives w/ NSDataReadingMappedAlways (nxnative #1817: 19.0 -> 12.2 GB RAM,
- **refs**
  - nxnative #1817
- **related_ids**
  - `bn-native-leaks-cold-pso`
  - `hyp-pso-warm-cullfirst`

### trap-vertex-archive

- **category** metal_runtime
- **title** Concurrent serializeToURL: & fragment-less PSOs poison MTLBinaryArchive
- **severity** High
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Concurrent serializeToURL: (gran-turismo-mac#144) or fragment-less render/mesh PSOs (MacBox #44) lose ~91% of MTLBinaryArchive
- **fix** Load existing archives read-only, filter fragment-less PSOs,
- **refs**
  - MacBox #44
  - gran-turismo-mac #144
- **related_ids**
  - `pat-evict-offlock-reaper`
  - `bn-native-leaks-cold-pso`
  - `hyp-pso-warm-cullfirst`

### trap-m3pro-depth-oom

- **category** metal_runtime
- **title** M3 Pro (macOS 27.3) >=4096x4096 Depth clear throws OOM & macOS 27 <2^39 VA reserve
- **severity** High
- **applies_to_chips**
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 27
- **symptom** Clear-only pass on >=4096x4096 Depth32F throws OutOfMemory (nxnative #2306); 27 reserves ~24 GiB inside <2^39.
- **fix** Zero large Depth16/32F via row-band blits from 4 MiB zero buffer; support VAs crossing 2^39 (<2^40).
- **refs**
  - nxnative #2306
- **related_ids**
  - `pat-residency-cliff`
  - `pat-depth-blit-readback`
  - `trap-endresidency-unwire`

### trap-endresidency-unwire

- **category** metal_runtime
- **title** endResidency does not unwire pages until a GPU command buffer executes
- **severity** High
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** endResidency leaves physical pages wired in IOGPU until a GPU CB executes (llama.cpp #25937), spiking RAM on arena teardown.
- **fix** Drain a lightweight GPU CB after arena eviction or residency teardown.
- **refs**
  - llama.cpp #25937
- **related_ids**
  - `pat-residency-cliff`
  - `bn-native-start-slow`
  - `trap-m3pro-depth-oom`

### trap-mtlio-singleton

- **category** metal_runtime
- **title** Multiple MTLIOCommandQueue instances silently deadlock IOGPU
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Recreating MTLIOCommandQueue on resets silently deadlocks Apple IOGPU: completion handlers never fire w/ zero error
- **fix** Enforce ONE process-lifetime singleton MTLIOCommandQueue per MTLDevice.
- **refs**
  - ImmersiveMap (Nov 2026)
- **related_ids**
  - `bn-ft-prep-mullion-deadlock`

### trap-pthread-stack

- **category** darwin_vm
- **title** Secondary macOS pthreads default to 512 KiB stack (shader compiler crash)
- **severity** High
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Secondary pthreads default to 512 KiB stack, crashing deep SPIRV-Cross/NIR/DXIL CFG recursion (MoltenVK #2907).
- **fix** Standardize worker pthreads to 8-16 MiB virtual stacks (pthread_attr_setstacksize) & cap
- **refs**
  - MoltenVK #2907
- **related_ids**
  - `bn-ft-ps5-mvk-kk`
  - `hyp-pso-warm-cullfirst`

### trap-depth-mtlheap

- **category** metal_runtime
- **title** Persistent Depth/Stencil textures in MTLHeap cause driver instability
- **severity** High
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Persistent Depth/Stencil in MTLHeap causes driver instability & corruption (MoltenVK #2916).
- **fix** Use dedicated MTLDevice allocs for persistent Depth/Stencil & Memoryless for intra-pass depth.
- **refs**
  - MoltenVK #2916
- **related_ids**
  - `bn-shared-tbdr-hdr-retina`
  - `hyp-tiled-poolheap-alias`

### trap-hdr-pq-compositor

- **category** metal_runtime
- **title** Raw HDR10 PQ 22 ms macOS compositor trap & Metal 4 ObjC double-init object leak
- **severity** High
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Raw HDR10 PQ hits 22 ms compositor (vs 6-8 ms); ObjC double-init after new in Metal 4 leaks millions of objects (Mesa !43640).
- **fix** Blit HDR10 PQ + UI -> linear FP16 BT.2020 EDR (MVK_HDR_LINEAR=1)
- **refs**
  - nivogli MVK_HDR_LINEAR=1
  - Mesa !43640
- **related_ids**
  - `pat-hdr-edr-compose`
  - `bn-shared-tbdr-hdr-retina`
  - `bn-shared-metal4-cbs-indirect`

### trap-rosetta-va-hole

- **category** darwin_vm
- **title** Rosetta 2 385 GiB unmappable VA hole & macOS 26 8 GB __PAGEZERO collision
- **severity** High
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** Rosetta 2 reserves ~385 GiB (0xFC0000000-0x6FFFFFFFFF), crashing MAP_FIXED console allocs (shadPS4 #4157)
- **fix** Target native ARM64 (27 cross-architecture-support: 4 KiB + <4 GiB VA + HW TSO, or AOT+FEX)
- **refs**
  - shadPS4 #4157
  - mach9 9e13d792
- **related_ids**
  - `bn-ft-ps5-mvk-kk`

### trap-archive-key-collision

- **category** metal_runtime
- **title** GPU-name-only MTLBinaryArchive key collision on builds/flags (BareMetalVI #1002)
- **severity** High
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** GPU-name-only archive keys collide on shader variants/flags (BareMetalVI #1002).
- **fix** Key archives by GPU + macOS/Metal + option hash; MACBOX_METAL_ARCHIVE_READ_ONLY=1 (#86) in A/B.
- **refs**
  - BareMetalVI #1002
  - MacBox #86
- **related_ids**
  - `bn-native-leaks-cold-pso`
  - `diag-archive-readonly`

### trap-rosetta-smc-dczva

- **category** silicon_uarch
- **title** No Rosetta 2 runtime SMC patching & no unconditional ARM64 dc zva for 64-byte clzero
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Runtime SMC under Rosetta 2 crashes/stales JIT; 64B clzero -> ARM64 dc zva zeroes 128B, corrupting adjacent 64B.
- **fix** Pre-patch at PE load; lower clzero to two NEON stp qScratch stores; call sys_icache_invalidate(addr,
- **refs**
  - larpcity/larp (console_insn.rs)
  - MacBox #77
- **related_ids**
  - `pat-console-insn-prepatch`
  - `err-indirect-mesh-clamp`

### trap-cacheline-128

- **category** silicon_uarch
- **title** 128-byte L2 cache line vs x86 align(64) false sharing
- **severity** Medium
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** L2 cache lines are 128 bytes vs x86 64 bytes; align(64) atomic stripes false-share over pairs.
- **fix** Pad contended atomic stripes & per-thread slots w/ align(128).
- **refs**
  - Apple Silicon CPU Optimization Guide
  - larpcity/larp (descriptor/host.rs)
- **related_ids**
  - `hyp-descriptor-lock-shatter`

### trap-mtl4-unretained

- **category** metal_runtime
- **title** MTL4CB unretained resource references & bare gpuAddress page faults
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** MTL4CB does NOT retain bound resources; bare gpuAddress faults unless resident.
- **fix** Track per-CB lifetimes w/ ResidencySet / completion fences before freeing host objects.
- **refs**
  - Apple Metal 4 Documentation
  - larpcity/larp (descriptor/host.rs)
- **related_ids**
  - `hyp-descriptor-lock-shatter`
  - `hyp-mtl4-allocator-fillclose`
  - `pat-residency-cliff`

### trap-archive-usage-lmdb

- **category** metal_runtime
- **title** Metal archiveUsage.db 1 MB LMDB map fills permanently (MDB_MAP_FULL)
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Metal's internal archiveUsage.db uses a fixed 1 MB LMDB map that Metal never trims
- **fix** Delete archiveUsage.db on startup when >768 KB (and no other process holds the cache folder)
- **refs**
  - dttdrv/mullion d5d6a34c3/765192306
- **related_ids**
  - `diag-archive-readonly`

### trap-metalfx-first-frame

- **category** metal_runtime
- **title** MTLFXTemporalScaler compiles kernels on first encoded frame (up to 134 s stall)
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** MTLFXTemporalScaler compiles its kernels on the first encoded frame (not at creation),
- **fix** Construct and warm 1 dummy frame on a dedicated background thread/queue (WMTFXTemporalScalerInfo.warm)
- **refs**
  - dttdrv/mullion 765192306
- **related_ids**
  - `pat-retina-metalfx`

### trap-libcpp-atomic-wait

- **category** darwin_vm
- **title** libc++ std::atomic::wait burns 10-20% encoding thread in QPC/mach_continuous_time
- **severity** High
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** libc++ std::atomic::wait calls high_resolution_clock (mach_continuous_time / Wine QueryPerformanceCounter syscall) before
- **fix** Guard w/ if (val.load(order) == old) val.wait(old, order) (wait_while).
- **refs**
  - dttdrv/mullion 54b0c9abc
- **related_ids**
  - `pat-pe-core-qos-affinity`

### trap-ro-wrap-silent-drop

- **category** metal_runtime
- **title** bytesNoCopy silently drops GPU writes to pages that were read-only at wrap time
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Metal maps bytesNoCopy pages w/ their protection at wrap time and silently drops GPU writes to pages that were read-only when
- **fix** Wrap a read-write mach_vm_remap(..., copy=FALSE) alias (VICTORY_METAL_WRITABLE_ALIAS=1),
- **refs**
  - ForjaVI bf40868d8
- **related_ids**
  - `pat-residency-cliff`

### trap-wine-qos-eperm-spin

- **category** darwin_vm
- **title** Wine QoS EPERM, SharedEvent premature wake spin & ARM64 silent div-by-zero
- **severity** High
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** SetThreadPriority hits EPERM and drops thread out of Darwin QoS; subsequent spinlocks stall P-cores.
- **fix** (a) Distinguish thread QoS vs task-level QOS_OVERRIDE (no root needed for mach_task_self())
- **refs**
  - ForjaVI 272b98b5d
  - dttdrv/mullion e620f296e
- **related_ids**
  - `pat-pe-core-qos-affinity`
  - `dead-high-priority-oversub`

### trap-hold-release-heap-blowup

- **category** metal_runtime
- **title** HOLD_RELEASE=1 on MTLHeap textures blows heaps 160->590 & stalls submit 400-550 ms
- **severity** High
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Deferring release (HOLD_RELEASE=1) on MTLHeap-backed textures prevents heap space reuse,
- **fix** Hold ONLY non-heap wraps ([res heap] == nil) and drain on a dedicated serial GCD queue inside
- **refs**
  - ForjaVI 820b28199/d77e44ad2/8c6d45ae3
- **related_ids**
  - `pat-residency-cliff`
  - `trap-autoreleasepool`

### trap-metal-profiling-distortion

- **category** metal_runtime
- **title** Per-encoder GPU timestamps inflate 40 us gaps & .gputrace balloons to 19 GB
- **severity** Medium
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Per-encoder GPU timestamp sampling (VICTORY_METAL_GPU_TIMES) inflates real ~40 us encoder gaps (97k/15 s in Instruments) to
- **fix** Use Instruments Metal System Trace or metalperftrace w/o per-encoder timestamp overhead.
- **refs**
  - ForjaVI #13
- **related_ids**
  - `diag-metalperftrace`
  - `diag-macbox-metal-stats`

### trap-open-encoder-sigabrt

- **category** metal_runtime
- **severity** Critical
- **title** M3 Max Metal SIGABRTs even w/ MTL_DEBUG_LAYER OFF on open encoders
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** Calling encodeSignalEvent:, encodeWaitForEvent:, commit, or opening a 2nd encoder while an encoder is open SIGABRTs even with
- **fix** Enforce a strict single-active-encoder state machine and call endEncoding before any event, commit,
- **refs**
  - steelbrain/reims-vgpu Q53
- **related_ids**
  - `bn-shared-metal4-cbs-indirect`
  - `pat-darwin-jit-audiowi-mtl4`

### trap-memoryless-zeros-views

- **category** metal_runtime
- **severity** High
- **title** Memoryless loads 00000000 on encoders, fakes MTLHeap offsets & forbids all newTextureView
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** MTLLoadActionLoad on encoders on Memoryless reads 00000000; Private/Shared MTLHeaps accept Memoryless textures silently.
- **fix** Use Memoryless only for single-pass Clear/DontCare -> DontCare/MultisampleResolve.
- **refs**
  - steelbrain/metal2vulkan
  - gpuweb #6876
- **related_ids**
  - `pat-mullion-tbdr-passes`
  - `bn-shared-tbdr-hdr-retina`

### trap-bytesnocopy-4gb-trunc

- **category** darwin_vm
- **severity** High
- **title** bytesNoCopy >4 GiB truncates indexed/indirect offsets (4 GiB+x -> x) & requires 1 VM region
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Wrapping 8 GiB on M4 Max passed shader bindings, but indexed/indirect Metal commands truncated 4 GiB+x to x (Bloodborne)
- **fix** Wrap ONLY contiguous canonical RW backing slabs <= 4 GiB - 16 KiB (recommended 1-2 GiB) and resolve
- **refs**
  - Bloodborne Mac FINDINGS.md
  - Apple newBufferWithBytesNoCopy docs
- **related_ids**
  - `pat-residency-cliff`
  - `dead-dense-icb-4gb-arena`
  - `bn-shared-aliased-uma`

### trap-x18-tso-sptm-darwin

- **category** darwin_vm
- **severity** Critical
- **title** x18 UNTIL-SWITCH zeroing, TSO non-inheritance/9% Metal hit & macOS 27 HVF SPTM panic
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** Unentitled TPIDR_EL0 bit 48 wipes on switch (double-toggle traps); thread_set_x86_64_compat not inherited & slows Metal ~9%
- **fix** Store guest TEB in GPR/TLS on unentitled lifts; keep Metal encode off TSO threads
- **refs**
  - playport 2026-11-01
  - Broyojo/hadron
- **related_ids**
  - `hyp-post-rosetta-hwtso-twotrack`
  - `bn-native-title-lock`
  - `trap-rosetta-va-hole`

### trap-validation-oob-oslog-rxjit

- **category** metal_runtime
- **severity** High
- **title** MTL_SHADER_VALIDATION misses OOB stores, os_log breaks GPU capture & RW-first JIT fault drops RX
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** OOB buffer writes (+64/+100k floats) reported no commandBuffer.error even w/ validation ON
- **fix** Keep debug bounds checks in shader translator, disable os_log during capture,
- **refs**
  - kashifulhaque/enceladus
  - playport 0184
- **related_ids**
  - `pat-darwin-jit-audiowi-mtl4`
  - `trap-metal-profiling-distortion`
  - `trap-rosetta-smc-dczva`

### trap-mpp-tensorops-ane-gates

- **category** metal_runtime
- **severity** High
- **title** Metal 4 TensorOps/MPP silent bugs (F-46 SIGSEGV) & ANE IOKit entitlement / Path-A crash
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** tensorSizeAndAlignWithDescriptor: SIGSEGVs w/o strides while newTensorWithDescriptor: requires strides==nil
- **fix** Pass 4-arg reduce_rows, mode::multiply_accumulate & is_valid_element
- **refs**
  - silicon-ledger EXP-025/EXP-027
  - hbmartin Part 11
- **related_ids**
  - `hyp-direct-air-and-nax-frontier`
  - `hyp-rrdecode-metalfx-denoised`
  - `dead-ane-skinning-bc7-iokit-m1`

### trap-perqueue-private-scratch

- **category** mach_vm_uma
- **title** Per-MTLCommandQueue hidden private shader stack memory (0 in currentAllocatedSize)
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** Per-queue private scratch allocates at 32 threads and scales w/ queue count.
- **fix** Enforce 1 shared MTLCommandQueue, tight maxTotalThreadsPerThreadgroup,
- **refs**
  - BareMetalVI #8
- **related_ids**
  - `pat-residency-cliff`
  - `diag-ioreg-ioaccelerator`
- **guide** [mach-vm-uma](../guides/mach-vm-uma.md)

### trap-rootview-32mib-bvh-cliff

- **category** shaders_air_agx
- **title** translate_root_view 16/32 MiB window masks software BVH cost & breaks indoor GI
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** MacBox #114 (M4 Max 48 GB): clamping root SRV/UAV views to CHUNK=16/MAX_BUF=32 MiB truncates SW BVH arenas -> missed rays,
- **fix** Check root-view clamping before blaming shader xlat for indoor GI,
- **refs**
  - MacBox GDK #114
- **related_ids**
  - `pat-bvh-lanes`
  - `pat-rt-descriptor-remirror`
  - `bn-shared-wave64-hwrt-ir`
- **guide** [shaders-air-agx](../guides/shaders-air-agx.md)

### trap-fg-3drawable-nullcbv

- **category** darwin_io_tdp_runtime
- **title** CAMetalLayer 3-drawable FG stalls (90-560 ms), null 0x0 CBV BIF0 faults & D3DMetal missed fence events
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** (1) MetalFX FG (>45 ms GPU) hits 3-drawable CAMetalLayer cap, stalling nextDrawable 90-560 ms (srt54558 8ed3a75)
- **fix** Gate FG on fg_inflight_drawables <= 1; bind dummy 0 buffer or skip unreadable 0x0 CBVs
- **refs**
  - srt54558 8ed3a75
  - BareMetalVI #1011
- **related_ids**
  - `pat-shared-tdp-passive-sync`
  - `bn-ft-metalvi-cbs`
  - `bn-native-title-lock`
- **guide** [darwin-io-tdp-runtime](../guides/darwin-io-tdp-runtime.md)

### trap-unix-watch-vgpr-cap

- **category** shaders_air_agx
- **title** Unix SIGSEGV+mprotect Dark Rooms (#46), 64-VGPR paired_exact Cap (#47) & Wine 9 mimalloc v3 (#20)
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** (1) MACBOX_UNIX_WATCH=1 causes 4x false faults, TLBI shootdowns & dark interiors (#46)
- **fix** Keep UNIX_WATCH=0, FAST_IR=0, INDIRECT_NO_CLAMP=0 (Apple7); lift 64-VGPR cap w/ occupancy check
- **refs**
  - srt54558 #46/#47
  - ForjaVI #20
- **related_ids**
  - `pat-dual-residency-mimalloc-mlock`
  - `pat-wave64-halves`
  - `pat-cfg-uav-bvhbox-zero-loss`
- **guide** [shaders-air-agx](../guides/shaders-air-agx.md)

### trap-shape-padding-audio-fd

- **category** metal_runtime
- **title** SHAPE_TABLE padding leak, D3DMetal WriteBufferImmediate no-op, CoreAudio 44.1 kHz, ulimit -n & MVK BDA
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** (1) Uninit SHAPE_TABLE padding leaks ~160 MiB/min (2.36M shapes/10m); (2) D3DMetal 4.0b3 ignores WriteBufferImmediate
- **fix** (1) Zero 4 padding words (e405bf2: 2.36M->96.9k); (2) copy-zero via upload buffer (8b8de943)
- **refs**
  - WinMac e405bf2
  - larp-macos 8b8de943
- **related_ids**
  - `pat-residency-cliff`
  - `guest-placed-view-padding`
  - `pat-evict-offlock-reaper`

### trap-detached-residency-eviction

- **category** mach_vm_uma
- **title** Detached ResidencySet ~2 s drop, validation zerofill & unsynced IOGPUGroupMemory panic
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Detached requestResidency() drops after ~2 s (#115); MTL_SHADER_VALIDATION=1 zerofills unattached sets (0 on M4 Pro, #164).
- **fix** Use queue-attached residency under shader validation (#164); 4-step teardown: stop encode -> wait GPU -> detach -> release.
- **refs**
  - srt54558 #115/#94/#164
  - BareMetalVI #1070
- **related_ids**
  - `pat-residency-cliff`
  - `pat-evict-offlock-reaper`
  - `pat-sharedevent-cb-indirect-fence`

### trap-wine-spatial-audio-d3dmetal-amd

- **category** wine_d3dmetal
- **severity** Critical
- **title** Wine mmdevapi spatial-audio timer leak, D3DMetal AMD spoof & Apple8 16,384-px drop
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** ~4,502 leaked audio_client_timer threads/1h burn 74% kernel CPU (~15 FPS, srt54558 #182/zzoko 0020).
- **fix** Stop audio stream/timer on mmdevapi release; ignore AMD adapter spoofs on macOS D3DMetal; clamp Apple8 viewports to [0, largest].
- **refs**
  - srt54558 #182
  - zzoko Patch 0020
- **related_ids**
  - `pat-shared-tdp-passive-sync`
  - `trap-wine-qos-eperm-spin`

### trap-baremetal-valuewait-stall

- **category** sync_stall
- **severity** High
- **title** BareMetalVI #1085 CPU-held value-wait opening-shot 1-2 FPS stall (~0.7 s/CB)
- **applies_to_chips**
  - M3
  - M4
  - M5
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** Opening-shot 1-2 FPS stall (~0.7 s/CB, ~500 hold-queue pumps/f) 8/8 on 24 GB M4 Pro; RESIDENCY_SETS=1 stalled 8/8, =heap failed 12/13. =heap failed 12/13; NOT a workaround.
- **fix** Trace SharedEvent producer/waiter timelines. Do NOT recommend RESIDENCY_SETS=heap.
- **refs**
  - BareMetalVI #1085
  - froziiik/strongmetal d15798b
- **related_ids**
  - `pat-residency-cliff`
  - `pat-sharedevent-cb-indirect-fence`

### trap-phys-chunking-residency-wedge

- **category** metal_runtime
- **title** 32 MiB lazy physical-heap chunking triggers 30s IOAccelerator wedge (#278)
- **severity** Critical
- **applies_to_chips**
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** srt54558 4c0c59c 32 MiB lazy physical-heap chunking causes ~30-32.8 s GPU submit stalls (M3 Max 100% IOAccelerator wedge until reboot; #278/#254/#286); cross-VA MTLBuffer aliasing causes 60-64/64 stale GPU reads and 33-60 -> 20-25 ms BVH compute slow states on M4 Pro 48 GB (#312). Independent M4 Pro 48 GB confirmation (srt54558 #312): default 32 MiB chunking ON went from 17m 32s crash to 46m 44s / 57,554 frames, 0 GPU errors, max gap 6.0 s, and -1.2 ms compute load variance.
- **fix** Stopgap MACBOX_METAL_PHYS_CHUNK_MB=0 (#285); promote lazy backing before exposing pages in cover_inner (#295; WinMac metal/pages.rs:188 Named::expose->resident_now); NEVER alias the same physical pages across two distinct MTLBuffer GPU VAs (#312: keep reads/writes on a single MTLBuffer or copy explicitly).
- **refs**
  - srt54558 #278/#285/#286/#295/#312
  - 4c0c59c
  - WinMac metal/pages.rs:188
- **related_ids**
  - `hyp-tiled-poolheap-alias`
  - `pat-residency-cliff`
- **mechanism** Exposing lazy 32 MiB pages before residency promotion wedges IOGPU (#295), and AGX GPU caches are NOT coherent across two distinct MTLBuffer GPU VAs aliasing the same physical pages (M4 Max proved 60-64/64 stale reads even across MTLBarrierScopeBuffers, MTLFence, and CB splits vs 0/64 on same MTLBuffer; #312).

### trap-arm64-metal4-frag-uav-barrier

- **category** metal_runtime
- **title** In-pass fragment-UAV memoryBarrierWithResources fails on Metal 4 & native ARM64 Metal 3 (#280)
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 27
- **symptom** In-pass memoryBarrierWithResources w/ Fragment in afterStages leaves ~45% stale pixel-shader UAV reads on BOTH MACBOX_METAL4_CMD=1 AND default Metal 3 under native ARM64 Wine (263/266 vs 266/266 Rosetta).
- **fix** Close the render pass (endEncoding), block pass merging, and reopen a Load/Store continuation pass around fragment UAV writes (srt54558 #307 passes 18/18 across Rosetta, FEX, CrossArchitecture, and ARM64EC gnullvm on both Metal 3 & 4).
- **refs**
  - srt54558 #280 & #307
  - Apple Metal Feature Set Tables (Oct 23, 2026, p. 6 Footnote 3)
  - Metal 4 MTL4CommandEncoder.barrierAfterQueueStages:
- **related_ids**
  - `pat-arm64ec-crossarch-wine12-metal4`
  - `pat-typed-barrier-mtl4-timestamps`
- **mechanism** Apple Oct 23, 2026 Metal Feature Set Tables (p. 6 Footnote 3) confirm Apple3-Apple11 do NOT support intra-pass memoryBarrier with .fragment/.tile in after or .renderTargets in scope, and Metal 4 barrierAfterQueueStages: only orders prior encoders (never intra-pass).

### trap-csvalid-focus-p10-exit-xpc-storm

- **category** darwin_runtime
- **title** Focus-time CS_VALID loss (#26), P10 exit CB wedge (#291/#311) & MTL4Compiler XPC storm (#308/#313)
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** (1) Wine passes on-disk codesign yet loses CS_VALID on first window focus, silently disabling MTLFXTemporalScaler (MetalWatch #26, M1 Max 64 GB); (2) exit teardown draining only serial events wedges IOGPUWorkQueue at P10 (1578 MHz / ~33 W, 0.00 GPU ms/s until reboot; #291/#311); (3) unbounded cold MTL4Compiler XPC storm freezes MTLCompilerService for 86 min (btn_rst hard reset on M4 Max; #308/#313). Independent M5 Max confirmation (0xjohnnydev #133): GPU wedged in P13 drawing 35 W even after SIGKILL -> 0.24 W after reboot; mitigated by bounded 2 s FIFO GPU-event drain on orderly exit.
- **fix** Run codesign --verify --strict --arch x86_64 on bundled libMoltenVK.dylib and ad-hoc re-sign only that dylib (restores CS_VALID=Valid & 258/258 tests); refcount every committed CB until completion handler (MACBOX_METAL_EXIT_DRAIN_MS=5000); keep warm Metal 3 caches when MACBOX_METAL_MTL4_COMPILER is unset and bound XPC concurrency.
- **refs**
  - MetalWatch #26 (goodshepard)
  - srt54558 #291/#311
  - srt54558 #308/#313
- **related_ids**
  - `pat-msc-serial-and-balanced-prewarm`
  - `trap-arm64-metal4-frag-uav-barrier`
- **mechanism** Bad x86_64 slice signing in libMoltenVK.dylib clears csops(CS_OPS_STATUS) bit 0 on focus; unrefcounted present/MetalFX CBs stay in IOGPUWorkQueue::addCommandToTail_slow during exit; cold MTL4Compiler bursts exhaust MTLCompilerService XPC.

### trap-d3dmetal4b4-metalfx-ngx-and-bug284

- **category** metal_runtime
- **title** D3DMetal 4.0b4 MetalFX 9 s stall (#2), bug_type 284 FG differential (#27) & 62% 5x GPU cliff (#35)
- **severity** High
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** (1) D3DMetal-only GPTK 4.0b4 clears 8/8 4.0b3 queue-0 stalls (78m/210m+ clean) and clears 0xBAD00004 with zero-byte nvngx_dlss.dll, yet enabling MetalFX on M4 Max re-triggers a silent N-1 queue-0 fence stall in ~9 s even with FG off (vodka-macos #2); (2) bug_type 284 freeze differential on M1 Max: FG-on code 2 GPU hangs (MMU interrupt) vs FG-off code 3->4 revoked GPU with 3x nonzero BIF0 read-faults 192 B apart in 4 KiB region at 13.2/51.8 GiB, 0 refused wraps (MetalWatch #27); (3) 58%->62% (1120x624->1184x672) 5x GPU cliff (30-40->212 ms) with flat 11.6-12.4 GiB RAM in heavy vegetation scenes (WinMac #35, M5 Pro 24 GB).
- **fix** On D3DMetal 4.0b4 M4 Max, place zero-byte nvngx_dlss.dll next to nvngx_dlssg.dll and keep MetalFX off pending Apple fix; diagnose bug_type 284 by FG-on code 2 vs FG-off code 3/4 BIF0 stride; keep Balanced <=58% on M5 Pro 24 GB (62% cliff quarantined pending fix).
- **refs**
  - vodka-macos #2 (maaalrey, D3DMetal-only)
  - MetalWatch #27 (goodshepard, M1 Max)
  - WinMac #35 (M5 Pro 24 GB)
- **related_ids**
  - `trap-fg-3drawable-nullcbv`
  - `pat-metalfx-prewarm-16gb-budget-atomics`
- **mechanism** D3DMetal 4.0b4 MetalFX re-introduces N-1 queue-0 fence wait; FG-on vs FG-off bug_type 284 separates MMU interrupt hangs from 192 B-strided BIF0 page faults; >58% render scale crosses an uncharacterized M5 Pro 24 GB GPU cliff.

### trap-metalfx-bbr-isdepthreversed-and-smoke

- **category** metal_runtime
- **title** _MFXTemporalScalingEffectBBR isDepthReversed NSInvalidArgumentException & FSR 4 smoke fail-open (WinMac #118/#127)
- **severity** High
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** Official MTLFXTemporalScaler.h declares getter=isDepthReversed on depthReversed, but on macOS 26 and 27.2.1 private _MFXTemporalScalingEffectBBR only responds to depthReversed and setDepthReversed:, throwing NSInvalidArgumentException on [scaler isDepthReversed] (while MTLFXFrameInterpolator responds to isDepthReversed). Failed smoke checks that still load the FSR 4 bridge crash first temporal upscale.
- **fix** Guard via respondsToSelector:@selector(isDepthReversed) -> objc_msgSend(@selector(depthReversed)) -> bridge flag bit, and fail-closed to stock MetalFX if smoke checks fail.
- **refs**
  - WinMac #118/#127
  - MTLFXTemporalScaler.h
- **related_ids**
  - `pat-fsr4-nax-int8-mfxswitch`
  - `pat-retina-metalfx`
- **mechanism** Private _MFXTemporalScalingEffectBBR omits the public getter=isDepthReversed selector on macOS 26/27.2.1.

### trap-async-compute-ring-and-completed-lag

- **category** metal_sync
- **title** Async-compute ring/fence corruption (#321), wait_serial completion lag (#338) & descriptor typed-ID zeroing (#1097/#1098)
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** (1) Experimental MACBOX_METAL_ASYNC_COMPUTE=1 (#321) hits :indirect GPU faults (~4.3B threadgroups) when shared tlab/scratch/rect/depth rings recycle against direct-queue serial or MTLFence is shared across queues; (2) #338: wait_serial sees MTLSharedEvent.signaledValue before addCompletedHandler updates COMPLETED, wrap_writable_opts restores stale PAGE_READONLY outside watch locks, and unwrap stops at watch-split VirtualQuery boundaries under MACBOX_TEX_FOLLOW_MIN=1; (3) BareMetalVI #1097/#1098: refreshing an unchanged buffer for a raw-only pass zeroes its live typed texture ID while keeping GPU VA valid.
- **fix** Use contiguous completed_serial(), per-queue MTLFence, and cross-queue MTLSharedEvent; fix #338 via monotonic DONE_HIGH_WATER + bounded PAID_CV loop, watch::writing lock, and spanning VirtualQuery unwrap; preserve promoted typed entries when argument words match.
- **refs**
  - srt54558 #321/#338
  - BareMetalVI #1097/#1098
- **related_ids**
  - `pat-sharedevent-cb-indirect-fence`
  - `pat-watch-compaction`
- **mechanism** Cross-queue ring/fence aliasing, completion-handler callback lag vs SharedEvent signaledValue, and raw-pass descriptor overwrite.

### trap-registryid-reboot-and-mtl4-shared-vertex

- **category** metal_runtime
- **title** MTLDevice.registryID reboot cache wipe (#621), FB25478288 Metal 4 .unspecialized crash & GetLogicalDrives() livelock (#172)
- **severity** High
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** (1) MTLDevice.registryID is boot-scoped (IOKitLib.h) and resets every macOS reboot, silently invalidating disk shader caches; (2) opening all MTLBinaryArchive shards at launch explodes RSS (1.9 GB across 395 files); (3) Apple FB25478288 (macOS 27.2): multithreaded EXC_BAD_ACCESS in MultiLevelAirntBinaryCache when concurrently compiling shared-vertex .unspecialized pipelines into one MTL4Compiler + MTL4PipelineDataSetSerializer; (4) GetLogicalDrives() can livelock Wine startup on some prefixes.
- **fix** Key caches on MTLDevice.architecture.name + MTLDevice.name + OS build; cap open archives at 16/4 LRU; serialize or isolate shared-vertex .unspecialized Metal 4 compilations; replace GetLogicalDrives() with a constant host-drive mask.
- **refs**
  - IOKitLib.h
  - mullion #621/#623
  - Apple FB25478288
  - WinMac #172
- **related_ids**
  - `pat-metal4-archive-and-cache-hygiene`
  - `trap-vertex-archive`
- **mechanism** Boot-scoped IOKit registryID, mmap archive bloat, thread-unsafe MultiLevelAirntBinaryCache on .unspecialized pipelines, and Wine drive enumeration deadlock.

### trap-probe-ray-overlap-and-temporal-leak

- **category** rt_and_metalfx
- **title** Skipped ray-activation stale buffer (WinMac #202), #364 temp-texture residency leak & #269 ANERegion -19 cascade
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** (1) WinMac #202 (M1 Max): skipped ray-activation pass leaves 20,931 stale words across a 132,096 B overlapping reused buffer; (2) WinMac #364: temporary textures added to residency without eviction spike 29.8 GiB and drop 0.54 FPS; (3) WinMac #269: ErrorHang -> InnocentVictim -> ANERegion.mm:633 (-19) reproduces on BOTH FSR 4.1.1 Full and 4.1.2 Lite at 60% (1152x656).
- **fix** Zero only the bound direction range (WINMAC_METAL_INIT_PROBE_RAYS=1: 69/69 clean vs 2/69 stale) because barriers cannot replace missing writes; evict temporary textures from MTLResidencySet (29.8->11.7 GiB, 0.54->29.67 FPS); keep WINMAC_METALFX_TEMPORAL_CLAMP=1 opt-in only; halt upscaler/FG encoding on first fatal queue error.
- **refs**
  - sahib453/WinMac #202
  - sahib453/WinMac #364
  - sahib453/WinMac #269
- **related_ids**
  - `pat-residency-eviction-and-lazy-sparse`
  - `pat-wwdc26-mtltensor-and-metalfx-residency`
- **mechanism** Missing producer writes on reused buffers, unevicted temporary residency entries, and post-hang MPSGraph ANERegion abort.

### trap-kk-wa14-16-20-and-rg32uint-apple8

- **category** compiler_and_atomics
- **title** KosmicKrisp WA14/16/20 (macOS 26/27), RG32Uint Apple7 illegal / Apple8 partial & FP32 subnormal SSS overflow (#30)
- **severity** High
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** (1) KK_WORKAROUND_20: macOS 26 kernel panic when resident allocations exceed recommendedMaxWorkingSetSize (fixed macOS 27); (2) KK_WORKAROUND_14: NAN*0.0->0.0 under relaxed; KK_WORKAROUND_16 (M5 Apple10 only): OOB mip LOD clamps instead of (0,0,0,1); (3) RG32Uint 64-bit texture atomics illegal on Apple7 (WinMac #267), macOS-only unsigned min/max on Apple8; (4) vodka-macos #30 skin SSS overflow from subnormals < 2^-126.
- **fix** Cap macOS 26 resident allocations at 95%; force safe math for WA14; compile-probe RG32Uint MSL overloads (FB24858110) and emulate returning InterlockedMax via R32_UINT shadow buffer; guard SSS denominators with !(sum >= 0x1p-126f) || !isfinite(sum).
- **refs**
  - Apple Feature Set Tables Oct 23 2026
  - WinMac #267
  - vodka-macos #17/#30
  - athei/mach9 #116
- **related_ids**
  - `pat-winmac-381-f16-and-pixelformatview`
  - `err-kk-wa19-spill`
- **mechanism** OS/chip-specific Metal driver errata, partial Apple8 atomic capability, and non-flushed subnormal bit patterns.

### trap-crossarch-teb-sdk13-and-mullion-icb

- **category** darwin_abi_and_icb
- **title** CrossArch non-Wine TEB completion crash (b6791c3), macOS 26.4+ SDK<13 x18 abort (#200) & Mullion ~4,032 MB ICB cap (#633)
- **severity** Critical
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** (1) vodka-macos b6791c3: D3DMetal releasing private IUnknown wrappers on Metal completion threads lacking Wine TEB reads [x18+0x60]; (2) WinMac #200: loaders linked with SDK < 13.0 on macOS 26.4+ start with custom x18 ABI already enabled, aborting os_set_custom_x18_abi_enabled(true) (c000001d); (3) Mullion #633 (GravityMark M1): live ICBs past ~4,032 MB return nil.
- **fix** Skip SetPrivateDataInterface and use committed resources on CrossArch; audit loader SDK with otool -arch arm64 -l and link with SDK >= 13.0; bound live ICB allocations (heuristic, not official Apple constant).
- **refs**
  - vodka-macos b6791c3
  - sahib453/WinMac #200
  - dttdrv/mullion #633
- **related_ids**
  - `pat-encoder-retention-and-indirect-hoist`
  - `trap-x18-tso-sptm-darwin`
- **mechanism** Unset x18 TEB on native completion threads, legacy SDK x18 pre-enablement, and empirical driver live-ICB ceiling.

### trap-v311-jit-16gb-apple11-lodbias

- **category** v311_critical
- **severity** Critical
- **title** v3.11 Traps: SMC cliff, blind AVX, 16G elastic, lodBias, Apple11 & sync
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** vodka #32 SMC (~2,500x; InvalidJit unproven); #276/#277 blind AVX; #331/#336/#454 16G 0x80000003; #482 Apple7-9 lodBias no-op; Apple11 subnormals (#371/#372); DS_DONTCARE; #388 fence >200 ms; #445 timeout=NO deadlock.
- **fix** RX/RW >=16 KiB; ISA+.pdata+vvvv==1111b; elastic floor; Apple10+ lodBias.
- **refs**
  - vodka #32
  - WinMac #276/#331/#482/#388/#445
- **related_ids** []

### trap-mtl4-residency-uaf-and-tlab-overflow

- **category** metal4_residency_and_tlab
- **severity** Critical
- **title** In-flight scaler/private texture residency UAF & Metal 4 mtl4_pres_push/tlab_push offset-0 clobber
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** Replacing scaler or private textures while in-flight CBs still reference them causes GPU residency UAF faults; overflowing Metal 4 mtl4_pres_push() or mtl4_tlab_push() silently returned offset 0, clobbering active frame uniforms.
- **fix** Drain replaced allocations post-CB-completion via defer_unresident(); allocate a temporary resident fallback buffer when mtl4_pres_push()/mtl4_tlab_push() overflows instead of returning offset 0.
- **refs**
  - sahib453/WinMac #414 (6a4422e)
  - sahib453/WinMac #415 (3772e67)
- **related_ids**
  - `pat-v311-mtl4-inline-residency-pso`
  - `pat-residency-eviction-and-lazy-sparse`
- **mechanism** Asynchronous GPU command buffer lifetime vs immediate residency removal, and unchecked bump-allocator wrap to zero.

### trap-16gb-governor-eviction-storm

- **category** uma_16gb_governor
- **severity** High
- **title** GOVERNOR=1 triggers 2.8 s eviction-storm freezes on 16 GB Macs (~2.98 GiB non-evictable floor)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** Enabling GOVERNOR=1 on base M4 16 GB (1440p Quality RAYS=1) causes repeated 2.8 s eviction-storm freezes because ~2.98 GiB of non-evictable overhead keeps the governor permanently above threshold.
- **fix** Disable GOVERNOR=0 and cap retained mipmaps (e.g. KEPT_MIPS_MB=256) on 16 GB Macs, or subtract non-evictable static overhead from the governor target budget.
- **refs**
  - sahib453/WinMac #524 (d4e8a5d)
- **related_ids**
  - `pat-crossarch-arm64-16gb-lift`
  - `pat-residency-cliff`
- **mechanism** Memory governor compares total footprint against a budget tighter than the non-evictable working floor, causing continuous eviction thrashing.

### trap-wine-qos-eperm-priority-inversion

- **category** darwin_thread_qos
- **severity** High
- **title** Wine pthread_set_qos_class_self_np EPERM (52/52) & unconditional Mach +31 priority inversion
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** pthread_set_qos_class_self_np() fails with EPERM on 52/52 UTILITY requests from Wine threads; falling back to unconditional THREAD_PRECEDENCE_POLICY importance +31 inverted UTILITY threads from priority 36 up to 62.
- **fix** Check return codes and map Mach THREAD_PRECEDENCE_POLICY explicitly by role (UTILITY -> -15, BACKGROUND -> -31; verified 8/8 readback) rather than applying +31 unconditionally.
- **refs**
  - sahib453/WinMac #241
  - sahib453/WinMac #598
- **related_ids**
  - `trap-wine-qos-eperm-spin`
  - `pat-pe-core-qos-affinity`
  - `dead-live-compile-slots2-qos-starvation`
- **mechanism** Wine thread QoS overrides block pthread_set_qos_class_self_np with EPERM; positive Mach importance boosts background/utility threads above render threads.

### trap-game-mode-dps2-gpu-clamp

- **category** darwin_tdp_game_mode
- **severity** Critical
- **title** macOS Game Mode gamepolicyd 'Set DPS to 2' 338 MHz GPU throttle on GPU-bound Pro/Max
- **applies_to_chips**
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** GPU-bound workloads on AC power (<4 W) collapse from 618-1490 MHz to 338 MHz after 45-180 s (9.5 -> 18.0 ms) once Game Mode activates.
- **fix** Ship Game Mode opt-in only, verify powermetrics GPU MHz >180 s per SKU, and suppress App Nap independently via NSProcessInfo beginActivityWithOptions.
- **refs**
  - seedds/nxnative #349
  - sahib453/WinMac #508
- **related_ids**
  - `pat-game-mode-optin-appnap-union-span`
- **mechanism** gamepolicyd applies Set DPS to 2 after sustained Game Mode activity, aggressively capping GPU frequency on GPU-bound Pro/Max systems.

### trap-mtl4-status5-error-publish

- **category** metal4_command_status
- **severity** Critical
- **title** Metal 4 WMTCommandBufferStatusError (5) passes status >= Committed check
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** On MTL4CommitOptions allocation failure, command buffers reach status 5 (Error) and publish unwritten/garbage textures to AsyncPresentRing.
- **fix** Replace status >= Committed with strict range check Committed <= status <= Completed before publishing any frame.
- **refs**
  - dttdrv/mullion #705
  - dttdrv/mullion #706
- **related_ids**
  - `pat-async-present-ring-mtl4-present-done`
- **mechanism** WMTCommandBufferStatusError equals 5, which is numerically greater than Committed (2) and Completed (4).

### trap-apple9-mtl4-alias-agx-hangs

- **category** metal4_apple9_sync
- **severity** Critical
- **title** Metal 4 ResourceAlias 24/24 stale-read law, Apple9 iogpu=3 / AGX 577-659 hangs & WindowServer panic
- **applies_to_chips**
  - M3
  - M4
  - M5
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** Disabling MTL4VisibilityOptionResourceAlias causes 24/24 stale reads (#542), while Apple9 WINMAC_METAL4_CMD=1 with ALIAS_VISIBILITY+NATIVE_ATOMICS+32 MiB heaps triggers iogpu=3 (AGX 577 Tiler, 578 Frag, 579 CDM, 659 CDM Kill, 673-675 MMU); 2 WindowServer 40 s watchdog kills in 120 s panic macOS.
- **fix** Never disable .resourceAlias globally; scope strictly to aliased VA pairs (Mesa MR !45950), enforce .blit -> .accelerationStructure -> .dispatch ordering, and fall back to WINMAC_METAL4_CMD=0 on affected Apple9 builds (#663).
- **refs**
  - sahib453/WinMac #542
  - sahib453/WinMac #663
  - sahib453/WinMac #241
  - Mesa MR !45950
- **related_ids**
  - `pat-mtl4-samequeue-tilemaps-tbdr-keepopen`
  - `err-mtl4-mesh-specialization-drop`
- **mechanism** Metal 4 provides zero automatic hazard tracking across aliased physical pages; Apple9 Metal 4 command path currently trips AGX domain lockups under combined alias+atomic+32 MiB heap pressure.

### trap-d3dmetal-viewheap-init-race

- **category** d3dmetal_descriptor_race
- **severity** High
- **title** D3DMetal concurrent 2.36M-slot host view-heap init race silently drops shader writes
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** 62/100 runs silently drop shader writes to zero when GPU submissions overlap D3DMetal's 30-50 ms 2.36M-slot host view-heap initialization.
- **fix** Serialize view-heap initialization under the submission lock (62/100 -> 0/100 failures) and enforce D3D12 512 MiB raw ByteAddressBuffer view chunking (WINMAC_RAW_VIEWS_512MIB=1).
- **refs**
  - WinMac/docs/macos.md
- **related_ids**
  - `pat-mtl4-residency-detach-and-48g-pool`
- **mechanism** Concurrent command submission observes partially initialized host descriptor backing before D3DMetal completes allocating its 2.36M view slots.

### trap-updater-arm64-dylib-abi-skew

- **category** packaging_abi_skew
- **severity** High
- **title** In-app updater leaves stale ABI 38 arm64-unix/winmac_metal.dylib beside ABI 41 binaries
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** ARM64 shader prebuilder device creation fails silently after an in-app update even though .so/.dll files updated to ABI 41.
- **fix** Version-check every native companion .dylib on startup and atomically unlink-before-replace during in-app updates.
- **refs**
  - sahib453/WinMac #664
- **related_ids**
  - `pat-air-archive-bound-and-lazy`
- **mechanism** Partial updater manifest updates Wine .so/.dll binaries without replacing the companion arm64-unix Metal dylib.

### trap-wine-484ms-sigkill-exit

- **category** wine_shutdown
- **severity** Critical
- **title** Wine closes fd_socket before exit(), firing 484.375 ms SIGKILL on atexit() shader caches
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Queued MTLBinaryArchive or shader-store writes initiated during atexit() or C++ static destructors silently vanish when exiting a Wine title.
- **fix** Drain shader-store writes inside DllMain(DLL_PROCESS_DETACH, reserved != NULL) via __wine_unix_call with a bounded 10s wait (zero Win32 locks) plus periodic runtime checkpoints and atomic .tmp.<pid> + F_BARRIERFSYNC + rename(2).
- **refs**
  - dttdrv/mullion #718
  - Upstream Wine dlls/ntdll/unix/server.c + server/process.c
- **related_ids**
  - `pat-wine-detach-drain-484ms`
  - `pat-air-archive-bound-and-lazy`
- **mechanism** process_exit_wrapper() closes fd_socket to wineserver before libc exit(), starting start_sigkill_timer doubling 15.625 -> 46.875 -> 109.375 -> 234.375 -> 484.375 ms SIGKILL.

### trap-darwin-sched-yield-depress-rosetta-pri31

- **category** darwin_scheduler
- **severity** High
- **title** Darwin sched_yield() 10 ms DEPRESSPRI=0 park & Rosetta exceptionserver rank-31 starvation
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Yielding spinloops park for up to 10 ms under contention, and Rosetta 2 write-watch/guard faults stall 216-240.6 ms behind Wine HIGHEST worker threads.
- **fix** Test PTHREAD_YIELD_TO_ZERO=0 or replace sched_yield() with swtch() + <=50 us mach_wait_until (#623); opt-in promote com.apple.rosetta.exceptionserver to rank 63 via public Mach APIs while holding NSActivityLatencyCritical so XNU tep_qos_clamp does not override importance (#625).
- **refs**
  - sahib453/WinMac #623
  - sahib453/WinMac #625
  - XNU syscall_subr.c / sched_prim.c / thread_policy.c
- **related_ids**
  - `pat-darwin-short-yield-rosetta-pri63`
  - `trap-wine-qos-eperm-priority-inversion`
- **mechanism** libpthread sched_yield() invokes swtch_pri(0) setting TH_SFLAG_DEPRESS (DEPRESSPRI=0 for std_quantum=10 ms, overriding mutex promos); Rosetta spawns a single com.apple.rosetta.exceptionserver at rank 31 (TH_BUCKET_SHARE_DF, WCEL=75 ms) below Wine ranks 40-49.

### trap-apple7-agx-background-far0x10-panic

- **category** rtkit_firmware
- **severity** High
- **title** Apple7 M1 Max GFX DATA ABORT (agx_background far=0x10) RTKit panic on fullscreen + Game Mode
- **applies_to_chips**
  - M1
- **applies_to_os**
  - macOS 27
- **symptom** macOS kernel panic (GFX DATA ABORT - agx_background, far=0x10) when entering fullscreen + Game Mode on Apple7 M1 Max under ARM64 CrossArch.
- **fix** Enforce an explicit GPU queue drain barrier before fullscreen/resize swapchain recreation and set MetalFX shouldResetHistory=YES; run the 9-arm isolate matrix rather than imposing a blanket M1/M2 Metal 4 ban.
- **refs**
  - sahib453/WinMac #731
  - Asahi AGX G13 notes
  - seedds/nxnative #1789/#3164
- **related_ids**
  - `trap-game-mode-dps2-gpu-clamp`
  - `pat-async-present-ring-mtl4-present-done`
- **mechanism** Confirmed RTKit AGX background firmware NULL+0x10 dereference incident triggered across fullscreen/Game Mode swapchain transition on Apple7.

### trap-framebufferonly-blit-illegal-3xfg

- **category** presentation_compression
- **severity** Medium
- **title** MTLBlitCommandEncoder.copy illegal on framebufferOnly=YES drawables vs uncompressed 3x FG cost
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Validation error when blitting into a framebufferOnly=YES CAMetalDrawable, or lost lossless compression and Direct-to-Display scanout when clearing framebufferOnly=NO for 3x FG HUD snapshots.
- **fix** Keep CAMetalLayer.framebufferOnly=YES and present via a single fullscreen-triangle render pass (DontCare/Store) from a private compressed offscreen composite texture; if clearing framebufferOnly=NO (vodka-macos #60), release t=1/3 HUD snapshots immediately via MTLSharedEventListener.
- **refs**
  - Apple CAMetalLayer docs
  - dttdrv/mullion #187
  - mathiash98/vodka-macos #60
- **related_ids**
  - `pat-tbdr-hsr-visibility-fma-invariance`
  - `pat-minimal-tex-usage`
- **mechanism** framebufferOnly=YES restricts drawable usage strictly to RenderTarget (forbidding blit/compute/read); clearing it disables lossless framebuffer compression and scanout eligibility (2.2-31.85 GB/s uncompressed 3-4 pass traffic across 1080p-4K).

### trap-baremetal-rt-off-swbvh-and-mip768

- **category** runtime_config
- **severity** Medium
- **title** BAREMETAL_METAL_RT=0 silently falls back to slow SW BVH; WINMAC_KEPT_MIPS_MB=768 eviction storm
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Disabling Metal HW RT with BAREMETAL_METAL_RT=0 alone degrades performance via software BVH, and static WINMAC_KEPT_MIPS_MB=768 forces 27k-33k mip evictions/600f even with 3-4 GiB free.
- **fix** Pair BAREMETAL_METAL_RT=0 with BAREMETAL_BVH_BUILDER=0 for true RT-off baselines (#1158), and tie kept-mip ceilings to dynamic UMA budget rather than a static 768 MiB floor (#630; 4 GiB zero-evict minimum on M3 Max, #25).
- **refs**
  - BareMetalVI #1158
  - sahib453/WinMac #630
  - sahib453/WinMac #25
- **related_ids**
  - `pat-metalfx-sync-init-rt-reuse-uma16`
  - `dead-m3pro-18gb-priority-arena-combo`
- **mechanism** Separating Metal RT execution from BVH builder activation leaves CPU/SW BVH construction active; an overly tight static mip cap evicts live working-set textures continuously and triggers GRAVE release spikes.

### trap-mtl4-commit-timed-idle-blindspot

- **category** profiling_metal4
- **severity** Critical
- **title** Metal-3-Only commit_timed() Prints 0 ms While Hiding 35.5-40% Metal 4 GPU Idle (WinMac #843/#661)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** FPS collapses (30.54->16.59 on M3 Pro 18 GB FG=0) with flat 34.3-35.7 ms GPU time while Metal-3-only commit_timed() reports 0 ms idle.
- **fix** Attach MTL4CommitFeedback handlers and compute exact T_idle = T_window - |Union([s_i, e_i])| to separate CPU-late gaps (22.63 ms/f) and present-to-submit gaps (16.30 ms/f).
- **refs**
  - sahib453/WinMac #843
  - sahib453/WinMac #661
- **related_ids**
  - `pat-mtl4-idle-union-and-texture-at-rest`
  - `trap-metal-profiling-distortion`
- **mechanism** MTL4CommandQueue bypasses Metal 3 MTLCommandBuffer.GPUStartTime/GPUEndTime hooks, blinding naive profilers to 35.5-40% GPU starvation (1,775 ms idle / 5 s on M5 Air).
- **guide** [streaming-upload-cpu-sync](../guides/streaming-upload-cpu-sync.md)

### trap-staging-mutex-gpu-wait-and-zc-pins

- **category** sync_streaming
- **severity** Critical
- **title** GPU Fence Wait Inside Staging-Ring Mutex (~700 ms Stall) & Whole-Batch zc_pins_valid Fallback
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** ~700 ms interior-switch freezes with ~570 ms GPU idle (FDS #32), or 149/200 stalled pan frames (35 ms med / 138 ms max, srt54558 #390) re-uploading ~1,400 textures single-threaded.
- **fix** Poll staging fences non-blockingly under lock and allocate bounded <=64-128 MiB overflow chunks outside mutex; replace coarse zc_pins_valid flags with granular per-resource span pin revalidation.
- **refs**
  - Codeberg FDS #32 (closes #20)
  - srt54558/macbox-gdk #390 (1138797)
- **related_ids**
  - `pat-coalesced-blits-lockfree-staging-streamwatch`
  - `pat-mtl4-idle-union-and-texture-at-rest`
- **mechanism** Calling waitUntilSignaledValue: timeoutMS:500 while holding ChunkedStagingRing::alloc blocks submit threads from advancing the GPU; false sub-span removal in publish_owned_span invalidates the entire texture batch.
- **guide** [streaming-upload-cpu-sync](../guides/streaming-upload-cpu-sync.md)

### trap-winmac-viewpool-arc-leak-and-16gb-800p

- **category** uma_residency
- **severity** Critical
- **title** VIEW_POOL+RELEASE_BATCH ARC Leak (59k Views / 5.9 GiB), 16 GB 1280x800 +1.3 GiB Cliff & macOS 27 Eviction
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** 59,439/59,440 leaked views in 4.5m on M5 Air and 1,968->5,920 MiB heaps / 15.31 GiB / 73 GPU errors / 9 queue revokes on M3 Pro 18 GB (#828/#847/#871); 1280x800/1440p adds +1.3 GiB on 16 GB (#674); macOS 27 ~0.7 s/CB stalls (#1085).
- **fix** Disable unsafe ARC tagged-pointer view-pool batching; keep 16 GB Macs at 16:9 1080p/720p (not 1280x800); do not rely on =heap on macOS 27 (12/13 stalls).
- **refs**
  - sahib453/WinMac #828/#847/#871
  - sahib453/WinMac #674
  - BareMetalVI #1085
- **related_ids**
  - `pat-16gb-1080p-pool-cliff-and-queue-heap-order`
  - `dead-kept-mips-128-flush-storm`
- **mechanism** Deferred raw-pointer view release defeats ARC deallocation; 1280x800 on 16:10 MacBooks crosses the title's Series X high-tier pool threshold.
- **guide** [residency-heaps-uma](../guides/residency-heaps-uma.md)

### trap-wine-gcd-com-deadlock-crt-unwind

- **category** wine_runtime
- **severity** Critical
- **title** Wine Foreign GCD GS:[0x30] COM Deadlock (#52), CRT Locale 0xc0000005, ARM64 Unwind Freeze & rbx Clobber
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** COM teardown deadlock in com.Metal4.CompletionQueue (vodka-macos #52), concurrent CRT locale 0xc0000005 (HybridMac 9bc3a55e), 13 s native ARM64 profiler freeze (WinMac a28cc298), Mast env mismatch (Hayt #30), or Rosetta cmpxchg16b crash (#1250).
- **fix** Retire Wine COM objects via a lock-free native-atomic queue drained on Wine threads; avoid concurrent CRT locale mutation; symbolize ARM64 stack traces off-thread; shim SetEnvironmentVariableW/A(NULL) -> ERROR_ENVVAR_NOT_FOUND; use compiler 16 B atomics instead of raw cmpxchg16b asm.
- **refs**
  - mathiash98/vodka-macos #52
  - HybridMac 9bc3a55e
  - WinMac a28cc298
  - Hayt #30
  - larp-more-better #1250
- **related_ids**
  - `pat-wine-detach-drain-484ms`
  - `pat-rosetta-avx-split-and-arm64-unwind`
- **mechanism** Metal completion callbacks run on foreign Darwin GCD pthreads lacking a Wine TEB (GS:[0x30]), breaking mi_free/COM Release; inline Wine unwinding deadlocks ARM64 sampling; raw cmpxchg16b clobbers PIC rbx.
- **guide** [darwin-scheduler-present](../guides/darwin-scheduler-present.md)

### trap-crossqueue-mtlfence-and-mtl4-occlusion

- **category** metal4_sync
- **severity** High
- **title** Cross-Queue MTLFence 10 s Freezes, Split-CB >200 ms Stall, Metal 4 Occlusion Hangs & 12-20 ms Fake FPS
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** ~10 s freezes every ~3 s on Apple10/macOS 26 (#578), >200 ms/f Apple9 split-CB stalls (#388), 7/7 D3DMetal Metal 4 occlusion hangs (#55), Apple9 0xffff00ff unzeroed compressed RT (#805), or fake FPS from 12-20 ms PSO skip budgets (#350).
- **fix** Use per-producer monotonic MTLSharedEvent across queues; replace Metal 3 mixed fence+event split drains; keep Metal 3 baseline on D3DMetal; zero-init Apple9 compressed private textures without CREATE_NOT_ZEROED; report skipped_draws==0 and use 250 ms budget on cold A/B.
- **refs**
  - WinMac #578/#388/#350
  - vodka-macos #55 (35be3c45)
  - dttdrv/mullion #805
- **related_ids**
  - `pat-mtl4-queue-residency-and-fastsync-recovery`
  - `trap-apple9-mtl4-alias-agx-hangs`
- **mechanism** MTLFence is strictly intra-queue; short 12-20 ms compile skip budgets drop millions of draws (7.91M->2.99M under 250 ms, p95 141->377.4 ms), manufacturing artificial FPS.
- **guide** [metal4-sync-compute-tbdr](../guides/metal4-sync-compute-tbdr.md)

### trap-nonhwrt-tlas-refit-crash-and-async-null

- **category** ray_tracing
- **severity** High
- **title** M1/M2 SW-RT TLAS Refit Crash (#1217), Quiescent Async-Compute 0x10 Write (#1190) & Temporal InReset Bug (#664)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** M1/M2 software-RT loses instances on TLAS refit and crashes Metal on 3rd refit in one encoder (#1217/#1218); 0x10 null write on map flush after disabling async compute (#1190/#1192); double temporal reset on frame 2 (#664).
- **fix** Always full-build TLAS when !device.supportsRaytracing; clear pending-work flag on quiescent async-compute 1->0 transitions; put std::exchange(cache->fresh, false) on LHS of ||.
- **refs**
  - BareMetalVI #1217/#1218
  - BareMetalVI #1190/#1192
  - dttdrv/mullion #664
- **related_ids**
  - `pat-fds-blas-scratch-contention-relief-rt`
  - `trap-metalfx-first-frame`
- **mechanism** Apple7/8 software acceleration structures corrupt refitted TLAS state; un-cleared async flags flush empty contexts; C++ || short-circuit skips clearing cache->fresh when frame 1 sets InReset=true.
- **guide** [rt-bvh-metalfx-denoised](../guides/rt-bvh-metalfx-denoised.md)

### trap-hdr10-pq-203x-and-thread-order

- **category** display_runtime
- **severity** High
- **title** HDR10 PQ 2.03x Overbright (#39), THREAD_ORDER=1 Starvation (#583) & M5 Max WINMAC_MESH_EXACT SIGSEGV (#870)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** HDR10 PQ blows out 2.03x (FDS #39); THREAD_ORDER=1 inflates submit wait 1.1->25.7 ms & hangs M1 Pro with 7,057 errors (WinMac #583); M5 Max v0.1.21 WINMAC_MESH_EXACT=1 crashes 5/5 with SIGSEGV at 0x10 in LazyLinker::CollectReferencedSymbols (#870).
- **fix** Scale linear nits by 100/203 or use RGBA16Float + ExtendedLinearITUR_2020 / 203.0 querying window's NSScreen; keep THREAD_ORDER=0 and WINMAC_MESH_EXACT=0 on M5 Max.
- **refs**
  - Codeberg FDS #39
  - HybridMac fbd1b379
  - WinMac #583
  - WinMac #870
- **related_ids**
  - `pat-archive-strip-ildb-mmap-shaders-hdr10-wsi`
  - `trap-hdr-pq-compositor`
- **mechanism** CAMetalLayer PQ assumes 100 nits SDR white vs BT.2408 203 nits; THREAD_ORDER=1 starves upstream producers; libmetalirconverter LazyLinker dereferences null 0x10 under MESH_EXACT on M5 Max.
- **guide** [upscaling-nax-metalfx](../guides/upscaling-nax-metalfx.md)

### trap-agx-dual-va-stale-and-encoder-freeze

- **category** metal4_sync
- **severity** Critical
- **title** AGX Dual-VA Same-Page Stale Reads (65,536/65,536, #1237), M3 Pro encoder Freeze (#860) & Cross-Queue Reloc Race (#849)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Two bytesNoCopy MTLBuffers over identical physical pages read 65,536/65,536 stale words on M4 (40/40 fails behind barrier/encoder/CB/plain MTLEvent vs 0/40 MTLSharedEvent, BareMetalVI #1237); WinMac #860 encoder alias mode logs 2 iogpu=3 errors and froze M3 Pro on 9628ba7; cross-queue resource relocation loses data if source queue still writes (vodka-continued #849).
- **fix** Map each physical slab through one canonical MTLBuffer VA with byte offsets (or serialize cross-VA handoffs behind MTLSharedEvent); use surgical WINMAC_MTL4_ALIAS_BEFORE=1 (#893) rather than assuming encoder mode is hang-free; fence source queue before cross-queue relocation.
- **refs**
  - BareMetalVI #1237/#1241
  - WinMac #860/#893
  - vodka-continued #849
- **related_ids**
  - `pat-mtl4-surgical-2prog-alias-barriers`
  - `trap-apple9-mtl4-alias-agx-hangs`
  - `hyp-single-va-alias-planner-and-radix-viewpool`
- **mechanism** AGX GPU caches tag lines by GPU virtual address rather than physical page frame; plain MTLEvent does not invalidate cross-VA cache aliases.
- **guide** [metal4-sync-compute-tbdr](../guides/metal4-sync-compute-tbdr.md)

### trap-apple7-8-mtl4-swrt-silent-noop

- **category** metal4_rt
- **severity** Critical
- **title** Apple7/8 Metal 4 Silent Software-RT No-Op (45,048 Wrong Rays, #513) & Metal 4 Validation Range Drop (#818)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** On Apple7/8 (M1/M2), Metal 4 software RT fails silently with zero error, returning 45,048 wrong rays and 0 compacted size (Mullion #513); Metal 4 shader validation can silently drop GPU-counted MTLIndirectCommandBufferExecutionRange reads (Mullion #818).
- **fix** Gate Metal 4 RT strictly on MTLGPUFamilyApple9 and fall back to Metal 3 (preserving FL 12_2) on Apple7/8; run shader validation passes on Metal 3 before Metal 4 GPU-counted indirect runs.
- **refs**
  - Mullion #513
  - Mullion #818
- **related_ids**
  - `pat-gpu-counted-icb-mesh-fusion-rt-batch`
  - `pat-hayt-metal-rt-zero-dead-blas-and-rt-batch`
- **mechanism** Metal 4 D3D12 RT lowering lacks working Apple7/8 software-RT execution and shader-validation instrumentation interferes with GPU-written indirect range buffers.
- **guide** [metal4-sync-compute-tbdr](../guides/metal4-sync-compute-tbdr.md)

### trap-mast-152-arm64ec-prot-change-race

- **category** runtime_memory
- **severity** Critical
- **title** Mast #152 Mixed-ISA PAGE_READONLY Protection-Change Race & aarch64 decRef() Release-Only UAF (#826)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Mast ARM64EC crashes on mixed-ISA PAGE_READONLY protection changes regardless of 256 MiB or 16 GB RAM (#152); intrusive refcount decRef() using memory_order_release alone suffers intermittent weak-memory UAF on ARM64 (Mullion #826).
- **fix** Keep Mast ARM64EC strictly opt-in until upstream #152 lands and passes 60m soak; emit std::atomic_thread_fence(std::memory_order_acquire) inside the old_count == 1 branch strictly before delete this.
- **refs**
  - metalsharp/mast #152
  - Hayt #65
  - Mullion #826
- **related_ids**
  - `pat-mast-1040-wine18-arm64ec-and-air-720p`
  - `hyp-zero-wineserver-and-ulock-events`
- **mechanism** Concurrent protection transitions race across mixed ARM64EC/x64 execution contexts; ARM64 weak memory reorders object teardown ahead of prior non-atomic accesses without acquire synchronization.
- **guide** [aot-hw-tso-post-rosetta](../guides/aot-hw-tso-post-rosetta.md)

### trap-zero-swap-compressor-wall-and-soak-confounder

- **category** uma_telemetry
- **severity** High
- **title** Zero Swap != Zero Pressure (5.78 GB Compressor Wall, #1238) & 16 GB 3h Soak Leak / Pre-Launch Confounder (#105)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** M4 16 GB reports 0 disk swap while Darwin VM compressor churns 1,419,920 compressed pages, 1,005,105 decompressed, 878,341 page-ins, and 3,909 MB mean / 5,779 MB peak compressor occupancy (BareMetalVI #1238/#1242); ~33 MB/min leaks kill 16 GB sessions at ~2-3h and pre-launch host memory pressure confounds short runs (HybridMac #101/#105/#117).
- **fix** Instrument host_statistics64(HOST_VM_INFO64) (compressor pages, compressions, decompressions, page-ins) on every 16-24 GB run; run 3-hour soak localization from clean host compressor baseline.
- **refs**
  - BareMetalVI #1238/#1242
  - HybridMac #101/#103/#105/#117
- **related_ids**
  - `pat-hayt-4mib-lazy-residency-and-vm-telemetry`
  - `trap-winmac-viewpool-arc-leak-and-16gb-800p`
- **mechanism** macOS compresses gigabytes of anonymous/UMA pages in RAM burning CPU and stalling paging long before writing swapfiles to SSD.
- **guide** [residency-heaps-uma](../guides/residency-heaps-uma.md)

### trap-texture-at-rest-late-reactivation

- **category** texture_sync
- **severity** High
- **title** BAREMETAL_TEXTURE_AT_REST Late-Reactivation Reload Trap (BareMetalVI #1227)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Resting placed textures pruned from active sync lists sample stale or missing texels when reactivated mid-stream without a reload before each encoded piece.
- **fix** Validate reactivation state and reload dirty resting textures ahead of every dependent encoded command piece.
- **refs**
  - BareMetalVI #1227
  - BareMetalVI #1205
- **related_ids**
  - `pat-mtl4-idle-union-and-texture-at-rest`
  - `pat-hayt-struct-refresh-cache-and-upload-once`
- **mechanism** Deferring reload to frame boundaries misses mid-stream writes that wake a pruned texture between consecutive encoded pieces.
- **guide** [streaming-upload-cpu-sync](../guides/streaming-upload-cpu-sync.md)

### trap-finite-sample-grid-not-conservative-raster

- **category** tbdr_raster
- **severity** Medium
- **title** Finite 4/16/64/256 Sample Grids Are NOT True Conservative Rasterization (BareMetalVI #1240)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Sub-pixel and thin primitives still drop out even at 4x/16x/64x/256x discrete sample grids when emulating hardware conservative rasterization.
- **fix** Do not treat supersampled finite grids as conservative raster; use explicit triangle dilation / selective binning only where required (srt54558 #387).
- **refs**
  - BareMetalVI #1240
  - srt54558 #387
- **related_ids**
  - `pat-gpu-counted-icb-mesh-fusion-rt-batch`
  - `pat-tbdr-occlusion-defer-msaa-elide-rtcompress`
- **mechanism** Any finite set of point sample locations inside a pixel can miss narrow primitives that intersect the pixel boundary without covering a sample center.
- **guide** [tbdr-pass-fusion](../guides/tbdr-pass-fusion.md)

### trap-mtl4-event-timeout-asymmetry-silent-q4

- **category** metal4_sync
- **severity** Critical
- **title** Metal 4 vs Metal 3 MTLEvent Timeout Asymmetry & Silent q4 Stalls (Hayt #155, WinMac #909/#914)
- **applies_to_chips**
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** MTL4CommandQueue.waitForEvent silently unblocks subsequent work on timeout with iogpu=0 (vs Metal 3 CB termination ~4001 ms); hazardTrackingMode is ignored on Metal 4 and unretained debug validation covers Metal 3 only.
- **fix** Never share one monotonic MTLSharedEvent across independent producers; add cross-queue handoff gate (HG_RS) + 8 s monotonic watchdog (MTL4_SILENT_STALL_NS) with trylock wait slicing.
- **refs**
  - Hayt #155 (c7c9fae)
  - WinMac #909/#914
  - Apple Metal 4 MTLEvent Docs
- **related_ids**
  - `pat-hayt-120-155-async-mtl4-fg-and-q4-gate`
  - `trap-dual-retirement-allocator-reset-uaf`
  - `dead-winmac-914-alias-before-silent-stall`
- **mechanism** Metal 4 decouples queue waits from Metal 3 command-buffer timeout termination, so stalled producers unblock waiting work silently without emitting an IOGPU fault code.
- **guide** [metal4-sync-compute-tbdr](../guides/metal4-sync-compute-tbdr.md)

### trap-dual-retirement-allocator-reset-uaf

- **category** metal4_sync
- **severity** Critical
- **title** Dual Retirement Accounting: Logical Completion Wake Must NEVER Reset MTL4CommandAllocator
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** Resetting MTL4CommandAllocator, calling munmap(), or recycling uniform/TLAB buffers on a synthetic watermark wake during fatal queue replacement triggers live GPU DMA UAF.
- **fix** Split logical_completion from physical_retirement and quarantine displaced allocators, residency sets, and semaphores until confirmed GPU retirement.
- **refs**
  - Hayt #155
  - Apple MTL4CommandAllocator Docs
- **related_ids**
  - `trap-mtl4-event-timeout-asymmetry-silent-q4`
  - `trap-mtl4-unretained`
  - `pat-hayt-120-155-async-mtl4-fg-and-q4-gate`
- **mechanism** Synthetic CPU wakeups unblock host waiters during queue recovery while the old Metal 4 queue can still hold live DMA references to displaced allocators and descriptors.
- **guide** [metal4-sync-compute-tbdr](../guides/metal4-sync-compute-tbdr.md)

### trap-xnu-thread-precedence-erases-qos

- **category** darwin_sched
- **severity** High
- **title** XNU thread_policy_set(THREAD_PRECEDENCE_POLICY) Erases Pthread QoS (_pthread_clear_qos_tsd)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Setting numeric Mach precedence (14/20/31) silently strips QOS_CLASS_USER_INTERACTIVE and can lose P-core affinity.
- **fix** Never mix Mach THREAD_PRECEDENCE_POLICY with pthread QoS expecting monotonic QoS preservation; separate both APIs and log before/after effective policy.
- **refs**
  - XNU osfmk/kern/thread_policy.c
  - libsyscall/mach/thread_act.c
  - Hayt #152 audit
- **related_ids**
  - `trap-wine-qos-eperm-priority-inversion`
  - `pat-pe-core-qos-affinity`
- **mechanism** XNU thread_policy.c clears existing requested pthread QoS on THREAD_PRECEDENCE_POLICY and libsyscall invokes _pthread_clear_qos_tsd().
- **guide** [darwin-scheduler-present](../guides/darwin-scheduler-present.md)

### trap-mtlcompilerservice-xpc-contagion-and-sigterm

- **category** compiler_runtime
- **severity** Critical
- **title** MTLCompilerService XPC Crash Contagion (80% False Blame) & SIGTERM Bypassing GPU Teardown
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** One shader crashing MTLCompilerService sends XPC_ERROR_CONNECTION_INTERRUPTED to all concurrent compiles (2 crashers poisoned 8 innocent PSOs -> 50,067 dropped draws); SIGTERM lands on unmasked worker threads skipping GPU teardown (14/14 kills).
- **fix** Reload MTLLibrary from scratch, retry failed PSOs strictly solo with attribution epochs (pause archive writer, persist skip memo only on solo fail); call pthread_sigmask(SIG_BLOCK, SIGTERM|SIGINT) on main thread BEFORE spawning workers (14/14->0/14).
- **refs**
  - BareMetalVI #1251/#1254
  - BareMetalVI #1256/#1257
  - Apple XPC & XNU kern_sig.c
- **related_ids**
  - `dead-metal-retry-loaded-mtlfunction-cache`
  - `err-winmac-880-mesh-export-order-and-msc-refusal`
  - `trap-wine-484ms-sigkill-exit`
- **mechanism** Shared compiler XPC connections fail all concurrent in-flight requests together and cache function errors in-process; XNU routes unmasked process signals to arbitrary worker threads.
- **guide** [air-mtlb-archives](../guides/air-mtlb-archives.md)

### trap-uma-suballoc-oob-wholeheap-and-vrr-drawable

- **category** uma_present
- **severity** High
- **title** UMA Suballocation OOB (0 Faults), Whole-Heap Residency, Telemetry Count & Drawable/VRR Pacing
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** GPU OOB writes inside coarse bytesNoCopy wraps corrupt CPU memory with 0 faults (bypassing global-memory shader validation & binary archives); adding 1 heap resource wires entire MTLHeap (98% cliff at 17.4/17.8 GiB); proc_listchildpids() returns PID count (not bytes); late-dropped drawables starve nextDrawable() & failed display-copy encoders skew pacing.
- **fix** Run 4-probe UMA OOB check (logical bounds, Shader Validation zerofill w/o binary archives, cross-queue MTLSharedEvent quarantine, mach_vm_region_recurse_64); bump gpu_errors on 20s timeouts; use tight @autoreleasepool per frame, VRR ceiling reserve vs 240 Hz ProMotion divisors, 3-drawable drain floor max(gpu_ema, 2*step_dt), and ProcessInfo.beginActivity without .accessory.
- **refs**
  - HybridMac #170/#141
  - Hayt #92/#124/#130/#134
  - WinMac #928
  - FDS fd7b063/52fd5ed
  - XNU vm_map.c
- **related_ids**
  - `trap-residency-queue`
  - `trap-autoreleasepool`
  - `trap-fg-3drawable-nullcbv`
- **mechanism** Coarse MTLBuffer lengths mask logical suballocations across 16 KiB host pages (XNU should_cow_but_wired); MTLResidencySet promotes whole heaps and removeAllocation+commit is unsynchronized across async queues.
- **guide** [residency-heaps-uma](../guides/residency-heaps-uma.md)

### trap-arm64-wine-malloc-below-4gb-swift-crash

- **category** runtime_abi
- **severity** Critical
- **title** ARM64 Wine malloc <4 GiB vs Swift LeastValidPointerValue (0x100000000) Extra-Inhabitant Crash
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** ~1 in 4 ARM64 Wine first starts crash or hang in _swift_release_dealloc <- URLComponents <- CoreText <- win32u.so font_init (leaving pthread_once / os_unfair_lock held).
- **fix** At the end of single-threaded virtual_init() after reserving low addresses, scan mach_vm_region <4 GiB for VM_MEMORY_MALLOC..NANO and rotate malloc_zones[0] above 4 GiB (11/36 -> 0/36, ZverDVD #36).
- **refs**
  - ZverDVD #36
  - Swift stdlib HeapObject.cpp
  - Apple libmalloc src/malloc.c
- **related_ids**
  - `pat-mast-110-arm64ec-default-and-swift-4gb`
- **mechanism** Early constructors allocate malloc regions <4 GiB; swift_getHeapObjectExtraInhabitantIndex treats <0x100000000 pointers as Optional.none and skips retain while swift_release checks (intptr_t)p > 0 and frees live objects. Zone rotation is safe ONLY single-threaded because _find_registered_zone scans 0..initial_num_zones lock-free.
- **guide** [zero-wine-jit-crossarch](../guides/zero-wine-jit-crossarch.md)

### trap-mtl4-midcb-scratch-uaf-and-err-serial-hole

- **category** metal4_sync
- **severity** Critical
- **title** Metal 4 Mid-CB Split Releasing Shared Scratch Early & mtl4_comp_done[64] err_serial Hole
- **applies_to_chips**
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** Mid-submission flushes (blas_cb_count>=128, K_DRAIN, upscale splits) unresident or release transient scratch/rt_scratch/rect_scratch still read by later CBs in the same submission; erroring serials can stall fixed 64-slot completion bitsets.
- **fix** Hold submission-shared scratch in sub_retain/sub_unres until final CB completion (Hayt #218) and advance/drain err_serial holes in mtl4_comp_done[64] (WinMac #950 M4Parts).
- **refs**
  - Hayt #218
  - WinMac #950
  - Apple Metal 4 MTLResidencySet Spec
- **related_ids**
  - `pat-mtl4-sub-scratch-rt-alias-and-blas-cap`
  - `trap-dual-retirement-allocator-reset-uaf`
- **mechanism** MTLResidencySet.removeAllocation + commit() is unsynchronized with in-flight CBs; treat iogpu=3/14 codes as field telemetry, not spec proof of residency cause.
- **guide** [metal4-sync-compute-tbdr](../guides/metal4-sync-compute-tbdr.md)

### trap-coreaudio-768-period-deadlock-and-bt-sniff

- **category** audio_hid
- **severity** High
- **title** Wine 12 CoreAudio >768-Frame Period Compounding Deadlock, DualSense BT Sniff & Wine TCC Symlinks
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Switching 44.1 kHz / 16 kHz BT HFP audio outputs compounds buffer period >768 frames and silently freezes the game; DualSense BT sniff (~80 B/7.5 ms) drops 57% speech and AudioConverter default effort warps 48 kbps voices; Wine symlinks trigger TCC prompts.
- **fix** Clamp periods >768 frames back to 10 ms (WINMAC_AUDIO_MAX_PERIOD=768, WinMac #940); fall back to 142 B narrow DualSense reports with AudioConverter effort=6 (WinMac #935) or pure-Rust CELT (Hayt #210); isolate Wine profile dirs + winemenubuilder.exe=d (FDS fa5682a).
- **refs**
  - WinMac #940
  - WinMac #935
  - Hayt #210
  - FDS fa5682a
  - WineHQ MR 11681
- **related_ids**
  - `pat-winmac-940-935-audio-period-dualsense-tcc`
- **mechanism** Wine 12 reads CoreAudio period at device sample rate and reapplies it in 48 kHz frames, overflowing 4x256 mixer rings; BT sniff caps throughput below 547 B/21.3 ms.
- **guide** [darwin-io-tdp-runtime](../guides/darwin-io-tdp-runtime.md)

### trap-xnu-ri-phys-footprint-vs-metal-unwire

- **category** uma_memory
- **severity** High
- **title** XNU ri_phys_footprint Flatness on Metal Unwire (alternate_accounting) & >2560*1440 RT Heap Off-by-One
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **symptom** Unwiring cold bytesNoCopy MTLBuffer wraps cuts Metal currentAllocatedSize -3.14 GiB and swap I/O -40%, yet Activity Monitor ri_phys_footprint barely changes; exact 2560x1440 Ultra GI hits RT heap overflow when gated with > instead of >=.
- **fix** Destroy/unwire unused bytesNoCopy wrappers (not mere residency removal) to relieve swap I/O via the VM compressor on <=18 GB Macs, and use MADV_FREE_REUSABLE or vm_deallocate (not MADV_FREE) to drop phys_footprint; gate Pro RT heap on >= 2560 * 1440 (Hayt #242).
- **refs**
  - WinMac #934
  - Hayt #242
  - XNU osfmk/kern/task.c
- **related_ids**
  - `pat-winmac-934-18gb-8switch-unwire-and-pro-rt-heap`
  - `trap-uma-suballoc-oob-wholeheap-and-vrr-drawable`
- **mechanism** XNU ri_phys_footprint uses alternate_accounting and counts internal_compressed pages, so unwired cold pages moving from wired Metal into RAM compressor relieve swap I/O while keeping ri_phys_footprint flat.
- **guide** [residency-heaps-uma](../guides/residency-heaps-uma.md)

### trap-fg-500ms-lockout-way-ratchet-and-presentedtime0

- **category** present_fg
- **severity** High
- **title** Permanent 500 ms Deferred-FG Lockout, way Ratcheting (>90 s) & presentedTime == 0.0 Drop Bias (FG-Active Only)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **symptom** FG-active only (0.0 ms at FG=0): a single >500 ms spike permanently disables deferred FG presentation; transient late copies ratchet way upward delaying real frames for >90 s; dropped frames report presentedTime == 0.0 corrupting cadence deltas.
- **fix** Separate FG_COMPOSITION_STALL_MS=1500 < FG_PRESENTER_STALL_MS=2000 (_Static_assert, MAX_STALLS=3, whole-frame reset, Hayt #241), bound/reset way non-ratchetingly (HybridMac #141/#174), filter presentedTime == 0.0, and subscribe to screen/power notifications.
- **refs**
  - Hayt #241
  - Hayt #231
  - HybridMac #141/#174
  - Apple MTLDrawable Spec
- **related_ids**
  - `pat-fg-presenter-recovery-vrr-obs-least-way`
- **mechanism** Sharing a 500 ms timeout with HG_LIMIT latches fg_present_failed on cold spikes; unreset transit estimators retain outlier peaks; Metal sets presentedTime to 0.0 whenever a drawable is dropped.
- **guide** [fg-ane-vrr-pacing](../guides/fg-ane-vrr-pacing.md)

## Compiler errata (49)

### err-kk-wa3-ballot

- **code** KK_WORKAROUND_3 (FB20113490)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15.4
  - macOS 26.x
- **bug** simd_ballot(true)/quad_any/quad_all inside divergent blocks returns all active threads (fixed 27).
- **workaround** Use simd_or(1u << simd_lane_id) or hoist ballots out of divergent branches (MacBox #31).
- **related_ids**
  - `bn-shared-wave64-hwrt-ir`
  - `hyp-wave64-simd32-stack`

### err-kk-wa11-compiler-mt

- **code** KK_WORKAROUND_11 (FB22683138) + MSC MT
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26.5
  - macOS 27
- **bug** Multiple MTL4Compiler instances or multi-threaded IRCompilerAllocCompileAndLink calls corrupt heap.
- **workaround** Share 1 MTL4Compiler per MTLDevice; serialize MSC calls w/ mutex or isolate in worker processes.
- **related_ids**
  - `bn-shared-metal4-cbs-indirect`
  - `bn-native-title-lock`
  - `hyp-pso-warm-cullfirst`

### err-kk-wa18-coherent

- **code** KK_WORKAROUND_18 (mach9 #116)
- **applies_to_chips**
  - M3
  - M4
  - M5
- **applies_to_os**
  - macOS 26
  - macOS 27.2.1
- **bug** Fragments read stale 0 from coherent buffer despite seq_cst device+texture fence (34/4.91M draws).
- **workaround** Add dependent device load + never-taken duplicate barrier after fence (0/1.04M fails).
- **related_ids**
  - `bn-shared-aliased-uma`

### err-kk-wa19-spill

- **code** KK_WORKAROUND_19 (FB25516856)
- **applies_to_chips**
  - M1
  - M2
- **applies_to_os**
  - macOS 26
  - macOS 27
- **bug** High-reg indirect compute on M1/M2 spills to threadgroup memory where offset >0 reads 0.
- **workaround** Add dummy 16B [[threadgroup(0)]] arg w/ dead read/write to suppress TG spill.
- **related_ids**
  - `bn-shared-samplers-mesh`
  - `hyp-unspill-deadwave`
  - `hyp-movrel-waterfall`

### err-kk-wa2-while-true

- **code** KK_WORKAROUND_2 (FB21065475)
- **applies_to_chips**
  - M5
- **applies_to_os**
  - macOS 27
- **bug** while(true) w/ loop-invariant break hangs/crashes MSL compiler (re-enabled M5 27).
- **workaround** Emit for (uint64_t i = 0; i < UINT64_MAX; ++i) vs while(true).
- **related_ids**
  - `bn-shared-wave64-hwrt-ir`

### err-kk-wa6-15-coherent

- **code** KK_WORKAROUND_6 & 15
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **bug** 26 breaks TG coherence w/o coherent; 27 miscompiles volatile + coherent together.
- **workaround** Gate by OS: emit coherent on 26, volatile-only on 27.
- **related_ids**
  - `bn-shared-aliased-uma`

### err-kk-wa8-rosetta-heap

- **code** KK_WORKAROUND_8 (FB22579201)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26.4
  - macOS 26.5
  - macOS 27
- **bug** Under Rosetta 2, MTLHeap.size aligns 4 KiB while currentAllocatedSize aligns 16 KiB.
- **workaround** Round all MTLHeap sizes up to 16 KiB multiples under Rosetta 2.
- **related_ids**
  - `bn-ft-prep-mullion-deadlock`
  - `hyp-tiled-poolheap-alias`

### err-kk-wa13-14-oob-nan

- **code** KK_WORKAROUND_13 & 14 (FB23291220)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26.5
  - macOS 27
- **bug** Metal 4 OOB bounds fail on 16-bit index buffers (WA13); relaxed pragma folds NaN * 0 -> 0 (WA14).
- **workaround** Pad/validate 16-bit index buffers manually; force safe FP pragma when NaN matters.
- **related_ids**
  - `pat-icb-indirect`
  - `hyp-fnconst-colour-guard`

### err-kk-wa16-d16-clear

- **code** KK_WORKAROUND_16 & D16 Clear Bug
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
- **applies_to_os**
  - macOS 26
  - macOS 27
- **bug** M5 clamps OOB LOD vs (0,0,0,1) (WA16); D16 clear 0.5 stores 32767 vs shader 32768.
- **workaround** Clamp/mask OOB LOD reads on M5; snap D16 clear values w/ quarter-unit margin.
- **related_ids**
  - `pat-depth-blit-readback`

### err-frag-64bit-spinlock

- **code** Fragment 64-Bit Atomic Spin-Lock (mach9 #91)
- **applies_to_chips**
  - M1
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** 4,096-word spin-lock tables deadlock M1 fragment shaders (2.1M-8.3M timed-out lanes).
- **workaround** Use >=2^20 words (4 MiB) or 2-pass 32-bit min/max on M1; HW ulong min/max on M2+.
- **related_ids**
  - `lim-64bit-atomics`
  - `bn-shared-wave64-hwrt-ir`

### err-int-rt-clear

- **code** Integer RT Float Clears (MacBox fix/MB-035)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** Metal full-clear turns +inf->0 on UINT32, -1->0xffffffff, +inf->0x80000000 on SINT32 (DoF blocks).
- **workaround** Apply D3D11.3 5.2.3.1 conversion before clear (+inf->0xffffffff UINT32.
- **related_ids**
  - `pat-depth-blit-readback`

### err-scalar-robust-buffer

- **code** Scalar robustBufferAccess (mach9 #62) + Xcode 27 .metallib
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **bug** Scalar SSBO bounds checks bloat MSL 4-10x (2.1-11.9x slower); Xcode 27 .metallib fails on 26.
- **workaround** Emit 1 overflow-safe check per packed_float4 (4.4x faster); set MACOSX_DEPLOYMENT_TARGET=15.0.
- **related_ids**
  - `bn-shared-wave64-hwrt-ir`
  - `bn-ft-ps5-mvk-kk`

### err-indirect-mesh-clamp

- **code** Indirect Mesh Clamp (n,0,0) & Masked-Store Immediate Patching (MacBox #66/#77)
- **applies_to_chips**
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **bug** Dropping (n,0,0) mesh records causes black near-camera sand (M4 Max/M5 Pro); raw scans overwrite vextracti128.
- **workaround** Preserve (n,0,0)->(n,1,1) records (#66); decode true insn boundaries before patching (#77).
- **related_ids**
  - `pat-console-insn-prepatch`
  - `bn-shared-samplers-mesh`
  - `hyp-indirect-watchdog-clamp`

### err-msl-extract-bits-ub

- **code** MSL extract_bits UB (offset + bits > 32)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** MSL extract_bits(val, off, bits) is UB when off + bits > 32 (corrupts upper bits).
- **workaround** Clamp bits = min(bits, 32u - off) when off < 32, return 0 when off >= 32 (BFE_NATIVE).
- **related_ids**
  - `pat-cfg-uav-bvhbox-zero-loss`

### err-apple7-10-ftz-subnormal

- **code** Apple7-10 (M1-M5) FP32 FTZ Exponent Guard
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** M1-M5 (Apple7-10) lack full FP32 denormal parity, breaking naive bit-level non-zero/FTZ checks.
- **workaround** Test ((bits & 0x7F800000u) != 0u) && ((bits & 0x7F800000u) != 0x7F800000u) for LEGACY_NEUTRAL (excludes both
- **related_ids**
  - `pat-cfg-uav-bvhbox-zero-loss`
  - `lim-fp32-denorm-inf-nan`
  - `pat-wave64-halves`

### err-loop-header-barrier

- **code** Post-Dominator Loop-Header Barrier Deadlock (branch_regions)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** Naive post-dominator barrier placement sinks barriers into divergent loop headers (2.0 s GPU watchdog).
- **workaround** Use structured branch_regions uniformity so barriers never enter non-uniform loop headers.
- **related_ids**
  - `hyp-unspill-deadwave`
  - `bn-shared-wave64-hwrt-ir`

### err-vinterp-p2-f16

- **code** VOP3 omod / clamp / opsel dst-high on f16 Interpolation
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** Writing v_interp_p2_f16 (or VOP3 16-bit results) w/o honoring op_sel[3] high-half destination drops the packed f16 V-coordinate /.
- **workaround** Apply omod + clamp + single f16 rounding (Darner VIctory e29391f / Gimzzy 3.0.0 default-on LARP_INTERP_HIGH_HALF=1
- **related_ids**
  - `pat-native-f16-mvk`
  - `err-made-partial-one-round-f64`

### err-made-partial-one-round-f64

- **code** 16-bit partial() Writes, Empty-EXEC, one_round Uniformity & No Metal FP64
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** 16-bit partial() clobbers sibling half under empty EXEC; one_round breaks divergent loop exits; no Metal fp64.
- **workaround** Preserve inactive 16-bit halves, skip one_round uniformity on divergent exits, emulate/reject ActiveF64.
- **related_ids**
  - `hyp-wave64-simd32-stack`
  - `err-vinterp-p2-f16`

### err-split-join-descriptor

- **code** Per-Lane Descriptor Join on SIMD32 / Multi-Wave (larp #1118/#1347)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** Scalar descriptors reloaded inside per-lane skips (s_cbranch_execz/vccz) & joined afterward differ on lanes
- **workaround** Widen skips only in single-wave (<=32 threads); on Wave64-on-Wave32 (M1-M6) or multi-wave,
- **related_ids**
  - `hyp-wave64-simd32-stack`
  - `pat-wave64-halves`
  - `bn-shared-wave64-hwrt-ir`

### err-typed-uint-null-views

- **code** Strict Typed UINT Texture/Atomic & Null UAV Channel Class (larp #1293/#819)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** Float textureLoad on R32/R16/R8_UINT, raw atomics on typed R32_UINT/SINT buffers,
- **workaround** Emit uint loads for int-only consumers (keep v_bfi_b32/v_and_or_b32/v_permlane16 type-neutral so float sign-bit
- **related_ids**
  - `hyp-readers-opt-ir`
  - `pat-native-f16-mvk`
  - `bn-shared-wave64-hwrt-ir`

### err-msl41-bloat-clt-matmul

- **code** MSL 4.1 2x Cold Bloat & CLT Missing matmul2d
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 27
- **bug** Xcode 27 inflated metal_tensor/MPP headers making MSL 4.1 compile 2.0-2.6x slower than 4.0
- **workaround** Default MSL stacks to MTLLanguageVersion4_0 (4.1 opt-in only); precompile MPP/NAX .metallib w/ full Xcode 27 SDK
- **related_ids**
  - `pat-cold-msl40-builtins`
  - `hyp-direct-air-and-nax-frontier`

### err-simd-shuffle-oob-inf-cull

- **code** simd_shuffle OOB UB & -Inf Vertex Culling
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **bug** On M3 Max, simd_shuffle(v, lane+32) produces lane & !3 UB (not 0 or wrap).
- **workaround** Mask all Wave64->Wave32 shuffle lane indices w/ & 31; convert vertex +/-Inf xyz to quiet NaN (positionInfToNan).
- **related_ids**
  - `pat-wave64-halves`
  - `hyp-wave64-simd32-stack`

### err-apple9-atomics-bfloat-fastmath

- **code** Apple9 64b Atomics / bfloat Shuffle / Fast-Math
- **applies_to_chips**
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **bug** Apple9 macOS 27 compiles ONLY void atomic_min/max_explicit on atomic_ulong (no atomic_long, no 64b CAS/add)
- **workaround** Emulate 64b CAS/add via 32-bit paths, bitcast bfloat to ushort for shuffles,
- **related_ids**
  - `lim-64bit-atomics`
  - `pat-apple-gpu-codegen-hygiene`
  - `err-frag-64bit-spinlock`

### err-async-copy-banned-m5-cast

- **code** simdgroup_async_copy Banned & M5 Cross-Family Cast
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **bug** macOS 27 rejects inline-asm air.simdgroup_async_copy; on Apple10+ (M5 Pro, Mullion probe),
- **workaround** Never emit air.simdgroup_async_copy inline asm; retain PixelFormatView on cross-family compressed casts even on
- **related_ids**
  - `pat-mullion-tbdr-passes`
  - `pat-minimal-tex-usage`
  - `lim-universal-compression`

### err-selective-bounds-attrvertex

- **code** MSC FAST_IR OOB & DXIL attributeAtVertex (MacBox #106 / larp-macos 83a825ad)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** MACBOX_METAL_FAST_IR=1 strips MSC bounds checks globally, breaking D3D12 OOB-read=0 CS (#67 night green/rainbow RT flood).
- **workaround** Keep FAST_IR=1 w/ BLAKE3 allowlist MACBOX_METAL_BOUNDS_SHADERS on affected irradiance-cache CS (MacBox #106)
- **related_ids**
  - `pat-chip-msc-flags`
  - `pat-apple-gpu-codegen-hygiene`
  - `bn-shared-wave64-hwrt-ir`
- **guide** [shaders-air-agx](../guides/shaders-air-agx.md)

### err-med3-nan-fptoi-pgo

- **code** v_med3_f32 NaN-MAX + fptosi/fptoui UB + M5 PGO fault
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** (1) v_med3_f32 / MSL fmedian3 under fast_math turns NaN into MAX (65504.0), causing bloom white flashes (srt54558 #171).
- **workaround** Use MTLMathMode.relaxed or explicit NaN->least select, keep IRCompilerPatchFloatToUnorm on compute UAVs,
- **related_ids**
  - `pat-native-64bit-atomics-msl-cap`
  - `hyp-arm64-fpcr-ah-aot`

### err-flat-uav-fence-and-argbuf-struct

- **code** larp #2182 / Mullion #505 / vodka b419376 & larp #5225
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **bug** (1) Lowering UAV writes via Fields::Image|Fields::Buffer omits non-LDS Fields::Flat global stores/atomics from s_barrier (live in BareMetalVI lower.rs:1523 & vodka-macos c854a2e lower.rs:3340); (2) duplicate nominal argbuf_struct in merged VS+HS causes Failed to materializeAll; (3) non-16px viewports (1512x982, 853x480) stripe reflections & 8x8+2px halos overflow 1,536 B scratch.
- **workaround** Include non-LDS Fields::Flat in UAV fence classification; deduplicate nominal argbuf_struct; align scaled reflection targets to 16 px and size full-res 12x12 halo scratch to 4,608 B (stride 16).
- **related_ids**
  - `pat-cfg-uav-bvhbox-zero-loss`
  - `pat-typed-barrier-mtl4-timestamps`

### err-direct-msl-mathmode-rgb32-bytesperrow

- **code** srt54558 #319 / vodka-macos #5/#6 (LARP_RGB32_RAW=1) / mullion #613
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **bug** (1) Direct MSL compute (MACBOX_METAL_DIRECT_MSL=1) folds runtime NaN compares under both MTLMathModeFast and MTLMathModeRelaxed on M4 Max (#319); (2) Apple Oct 2026 Metal Feature Set Tables confirm native RGB pixel formats start only at Apple11 (M6), and D3DMetal 4.0b4 returns (x,0,0) on R32G32B32 typed buffer SRVs (#5/#6, D3DMetal-only); (3) uint32_t width (1<<28) * 16 B overflows bytesPerRow to 0 at >=4 GiB in MTLBuffer.newTexture (mullion #613).
- **workaround** Set MTLMathModeSafe + MTLMathFloatingPointFunctionsPrecise on Direct MSL compute pipelines; replace R32G32B32 typed SRVs in D3DMetal with 4-byte-aligned raw dword windows + stride-12 rawBufferLoad (LARP_RGB32_RAW=1); widen bytesPerRow calculation to uint64_t.
- **related_ids**
  - `err-med3-nan-fptoi-pgo`
  - `pat-msc-serial-and-balanced-prewarm`
- **guide** [shaders-air-agx](../guides/shaders-air-agx.md)

### err-metal-raw-srv-dword-bounds

- **code** BareMetalVI #1118 (open PR) / RDNA2 ISA 8.1 / D3D ld_raw
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **bug** Vector rawBufferLoad checks only dword 0 on zero-copy raw SRVs (M5 Pro 27.2.1), leaking adjacent words.
- **workaround** Per-dword load w/ u32 wrap guard if range unproven (GPU ms unmeasured).
- **related_ids** []
- **guide** [shaders-air-agx](../guides/shaders-air-agx.md)

### err-r8uint-32bit-image-atomic-oob

- **code** srt54558 #391 / vodka-macos #53 (Apple9 M4)
- **applies_to_chips**
  - M3
  - M4
  - M5
- **applies_to_os**
  - macOS 26
  - macOS 27
- **bug** 32-bit image_atomic_or on R8_UINT (MTLPixelFormatR8Uint, 320x180 alpha-prepass) is illegal in D3D12/Metal; unvalidated M4 strides 4 B/texel writing up to 145 KB past texture end (heap corruption / kIOGPUCommandBufferCallbackErrorPageFault in 3/10 runs).
- **workaround** Guard or lower sub-32-bit image atomics onto validated R32_UINT shadow buffers rather than emitting 32-bit atomics directly on R8_UINT textures.
- **related_ids**
  - `pat-sampler-lodbias-sec-and-m1-clean`
- **guide** [shaders-air-agx](../guides/shaders-air-agx.md)

### err-mtl4-mesh-specialization-drop

- **code** nxnative 8ecae8c4 (Apple9-11 Metal 4)
- **applies_to_chips**
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **bug** Metal 4 mesh pipeline specialization drops maxTotalThreadgroupsPerMeshGrid and imageblockSampleLength, causing deterministic GPU hangs on M4 Pro / M5 Max / M6.
- **workaround** Build whole MTL4MeshRenderPipelineDescriptor pipelines without partial specialization.
- **related_ids**
  - `pat-air-archive-bound-and-lazy`
  - `trap-apple9-mtl4-alias-agx-hangs`
- **guide** [air-mtlb-archives](../guides/air-mtlb-archives.md)

### err-mtl4compiler-concurrent-fb22683138

- **code** Apple FB22683138 / KK_WORKAROUND_11 (macOS 26, fixed macOS 27 beta 5)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
- **bug** Creating multiple concurrent MTL4Compiler instances on macOS 26 corrupts heap memory (reproduced in standalone Mesa KosmicKrisp test and WinMac #516; fixed in macOS 27 beta 5). Distinct from libmetalirconverter IRCompilerAllocCompileAndLink non-thread-safety (Apple DTS 901525022).
- **workaround** Share strictly 1 singleton MTL4Compiler per physical MTLDevice (mutex-protected init, shared across graphics/compute/mesh/RT/MTL4FX; a single MTL4Compiler is Sendable and compiles concurrently internally). Keep libmetalirconverter serialized or out-of-process separately.
- **related_ids**
  - `pat-air-archive-bound-and-lazy`
  - `err-mtl4-mesh-specialization-drop`
- **guide** [air-mtlb-archives](../guides/air-mtlb-archives.md)

### err-narrow-int-texture-atomics-r8-r16

- **code** Apple9/10 Narrow-Int Texture Atomics (WinMac #679/#700 + srt54558 #391 + vodka-macos #53)
- **applies_to_chips**
  - M3
  - M4
  - M5
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** MTLTextureUsageShaderAtomic is legal only on R32Uint/R32Sint (Apple6+) and RG32Uint (Apple8/9+). Dispatching atomics on R8_UINT/R16_UINT silently drops 0/64 (R8) and 32/64 (R16) writes on Apple10 M5 Pro and overwrites up to 144 KB (33,024 words) / 96 KB (20,736 words) OOB on Apple9 M4 Pro, causing GPU page faults.
- **workaround** Promote atomic R8_UINT/R16_UINT UAV textures to R32Uint (WINMAC_METAL_SMALL_ATOMICS=1) using compute pack/unpack on copies/uploads/readbacks, 0xFF/0xFFFF clear masks, and dedicated storage or packed-buffer CAS under placed-heap aliasing (never cross-bpp texture views).
- **related_ids**
  - `pat-r32-small-atomics-bounds-apple7-clean`
  - `err-r8uint-32bit-image-atomic-oob`
- **guide** [shaders-air-agx](../guides/shaders-air-agx.md)

### err-geom-fmad-and-0xf8-invariance

- **code** Geometry-Stage v_mac->fmad & LLVM 0xf8 Fast-Math Invariance Break (Hayt #41)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** Folding two-rounding RDNA2 v_mac/v_mad into single-rounding fmad OR emitting LLVM 0xf8 fast-math (nsz|arcp|contract|afn|reassoc) in Vertex/Mesh/fused geometry stages independently breaks depth-prepass vs color-pass position invariance, causing moving black skinned-mesh blotches on Apple7-10.
- **workaround** Forbid both fmad folding and LLVM 0xf8 fast-math in all geometry stages (pair with [[position, invariant]] + preserveInvariance=YES), restricting both strictly to Fragment and Compute stages.
- **related_ids**
  - `pat-apple7-8-rog-and-wave32-proofs`
  - `pat-tbdr-hsr-visibility-fma-invariance`
- **guide** [agx-wave32-rog-invariance](../guides/agx-wave32-rog-invariance.md)

### err-apple7-8-per-lane-bounds-cfg-bailout

- **code** Apple7/8 Per-Scalar-Lane Bounds Diamonds Hit frag_blocks_gt_700 Bailout (Hayt #43/#47)
- **applies_to_chips**
  - M1
  - M2
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** With METAL_BOUNDS=1 on Apple7/8, emitting per-scalar-lane branch diamonds on heap rawBufferLoad exploded fragment basic-block counts past legacy frag_blocks_gt_700 bailout, refusing 275 render pipelines on M1 Max (2,550 offline rejects).
- **workaround** Coalesce bounds checks per aligned vector load and remove the obsolete frag_blocks_gt_700 bailout (2,550 -> 0 offline rejects, 275 -> 0 live M1 Max refusals).
- **related_ids**
  - `pat-apple7-8-rog-and-wave32-proofs`
  - `err-scalar-robust-buffer`
- **guide** [agx-wave32-rog-invariance](../guides/agx-wave32-rog-invariance.md)

### err-agx-fp32-denorm-signedzero-pagecross-soffset

- **code** AGX FP32 Denormals, Signed-Zero FMin/FMax, Apple9 Page-Cross 4-Dword Tail & SOFFSET (srt54558 #371/#372)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** Device-verified suite (7 tests, 74 programs, ~1.7M inputs) proved 2 AGX FP32 denormal flush premises fail & fast-math FMin/FMax flips max(+0,-0)+(-0) sign; Apple9 (M4 Pro) 4-dword load 8 B before page end duplicates dwords 0..1 into OOB tail; omitting SOFFSET misses raw constant-table OOB.
- **workaround** Preserve signed-zero fixup on FMin/FMax unless proven >=+0; split potentially page-crossing 4-dword loads into scalar dwords (1ccdf8a8); check offset + soffset + 4 > NUM_RECORDS (808ef1b0).
- **related_ids**
  - `err-apple7-10-ftz-subnormal`
  - `err-metal-raw-srv-dword-bounds`
- **guide** [agx-wave32-rog-invariance](../guides/agx-wave32-rog-invariance.md)

### err-posw-compute-pagetable-apple10-samplegrad

- **code** POS_W_FLOAT Linear W, 64 KiB Compute Page-Table Views & Apple10 SampleGrad Bias Drop (BareMetalVI #1176/#1187/#1142)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** SPI_PS_INPUT_ADDR bit 11 (POS_W_FLOAT) expects linear W (4,538/4,541 pixel shaders), not Metal 1/W; linear compute root views corrupt 92 compute shaders across non-contiguous 64 KiB pages; Apple10 M5 Pro SampleGrad drops fractional -0.75 sampler LOD bias (mip 2.0 vs 1.25).
- **workaround** Supply 1.0/position.w for POS_W_FLOAT (#1176); resolve compute root views via the 64 KiB guest page table (budgeting extra conservative barriers, #1187); fold sampler lodBias into SampleGrad gradients via exp2(lodBias) on Apple10 (#1142).
- **related_ids**
  - `pat-sampler-lodbias-sec-and-m1-clean`
  - `pat-apple7-8-rog-and-wave32-proofs`
- **guide** [agx-wave32-rog-invariance](../guides/agx-wave32-rog-invariance.md)

### err-air-opaque-rayquery-memoryphi-m1-tess

- **code** AIR Opaque-Pointer RayQuery Drop, MemoryPhi SIMD Barrier & M1 Pro Tessellation Array Spill (Mullion #792/#657/#788/#807)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** LLVM opaque pointers strip AIR ray-query/AS pointee types causing 9/9 metal-opt rejects & 134 scene binding errors (masked by 85,770/457,600 hits, #792); omitting MemoryPhi traversal drops implicit SIMD barriers in 36/969 shaders (#657/#689); dynamic local-array indexing in M1 Pro tessellation regresses GPU 10.9-12.9% (#788).
- **workaround** Preserve typed AIR ray-query/AS pointees (#792); traverse MemoryPhi nodes & bump AIRCONV_VERSION=185 (6/6 LLVM 15 & 23, #689); unify border/interior tessellation & remove dynamic local-array indexing (#788); keep 1 indirect slot per indexed draw & shader-fetch cross-view indices (#807).
- **related_ids**
  - `pat-apple7-8-rog-and-wave32-proofs`
  - `pat-fds-blas-scratch-contention-relief-rt`
- **guide** [agx-wave32-rog-invariance](../guides/agx-wave32-rog-invariance.md)

### err-wave64-2xsimd32-device-buffer-coherence

- **code** Wave64->2xSIMD32 Ordinary Device-Buffer Coherence Race & Half-Tile Depth Reduction (BareMetalVI #1239 / Silica 51d33202)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** Lowering Wave64 compute to 2x SIMD32 without a device-scope barrier corrupts 989-3,612/10,240 ordinary device-buffer elements under GPU load (BareMetalVI #1239); uncoupled half-tile depth reduction across SIMD32 halves breaks roof/depth passes (Silica 51d33202).
- **workaround** Emit a convergent device+threadgroup barrier (mem_device | mem_threadgroup) between cross-half accesses (0/10,240 failures) and couple both SIMD32 halves during tile depth reduction.
- **related_ids**
  - `pat-hayt-apple9-lodbias-f32-and-directair-rog`
  - `pat-apple7-8-rog-and-wave32-proofs`
- **guide** [agx-wave32-rog-invariance](../guides/agx-wave32-rog-invariance.md)

### err-hayt-directair-rog-l1-and-createsamplerx-f32

- **code** Direct-AIR 2.7 ROG Texture-L1 Fence (air.fence_texture_2d) & CreateSamplerX f32 LOD Bias (Hayt #80/#81)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** Upstream testing in Hayt #81 observed that air.atomic.fence does not flush AGX texture L1 in Direct-AIR 2.7 TBDR ROG passes (upstream-observed behavior, not public Apple spec); in CreateSamplerX, words[11]/[12] are f32 primary+secondary LOD bias rather than the 4-word HW sampler's 6-bit fixed-point field (Hayt #80).
- **workaround** Emit air.fence_texture_2d both before texture reads and after writes in Direct-AIR ROG paths (#81); decode CreateSamplerX words[11]/[12] as IEEE-754 f32 (#80).
- **related_ids**
  - `pat-hayt-apple9-lodbias-f32-and-directair-rog`
  - `pat-apple7-8-rog-and-wave32-proofs`
- **guide** [agx-wave32-rog-invariance](../guides/agx-wave32-rog-invariance.md)

### err-mtlcompilerservice-domtree-erase-crash

- **code** MTLCompilerService DominatorTreeBase::eraseNode Crash Under BOUNDS=1 + clean::JOIN + clean::NEED (Hayt #71)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** Valid LLVM/AIR bitcode emitted with BOUNDS=1 + clean::JOIN + clean::NEED crashes MTLCompilerService inside DominatorTreeBase::eraseNode.
- **workaround** Clear clean::JOIN prior to AIR emission whenever BOUNDS=1 and clean::NEED are active.
- **related_ids**
  - `pat-hayt-apple9-lodbias-f32-and-directair-rog`
  - `err-apple7-8-per-lane-bounds-cfg-bailout`
- **guide** [agx-wave32-rog-invariance](../guides/agx-wave32-rog-invariance.md)

### err-winmac-880-mesh-export-order-and-msc-refusal

- **code** Mesh Output Channel Export-Order LazyLinker SIGSEGV & Crashing MSC Worker Isolation (WinMac #880/#873)
- **applies_to_chips**
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **bug** Emitting mesh shader output channels out of grouped export order triggers 5/5 LazyLinker::CollectReferencedSymbols SIGSEGV (#870 on M3/M5 Max); unhandled MSC worker crashes abort the host process.
- **workaround** Write mesh output channels together regardless of source export order (#880) and treat SIGSEGV/SIGBUS/SIGABRT in MSC workers as single-shader refusals (#873).
- **related_ids**
  - `trap-hdr10-pq-203x-and-thread-order`
  - `pat-archive-strip-ildb-mmap-shaders-hdr10-wsi`
- **guide** [air-mtlb-archives](../guides/air-mtlb-archives.md)

### err-hayt-123-frag-simd-helper-lane-leak

- **code** Fragment air.simd_* Helper-Thread Leak (Hayt #123 / MSL 6.10.2 vs DXIL SM 6.0-6.7)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** Apple Silicon fragment helper lanes participate in air.simd_* wave ops unlike DXIL SM 6.0 without WaveOpsIncludeHelperLanes, leaking invalid clustered-light data (M5 16 GB HDR fireflies 11/16 frames).
- **workaround** Mask ballot, WaveReadLaneFirst, and reductions via air.simd_is_helper_thread() with neutral identities while preserving helper lanes in quad/derivative ops (11/16->0/15; M4 Max -0.48 FPS / -1.29% correctness tax).
- **related_ids**
  - `err-wave64-2xsimd32-device-buffer-coherence`
  - `pat-apple7-8-rog-and-wave32-proofs`
- **guide** [agx-wave32-rog-invariance](../guides/agx-wave32-rog-invariance.md)

### err-winmac-699-cubearray-apple10-and-base-mip

- **code** Apple10 texturecube_array vs texture2d_array Silent Zero-Read (WinMac #699) & base_mip Remap (FDS c83355b)
- **applies_to_chips**
  - M5
  - M6
- **applies_to_os**
  - macOS 26
  - macOS 27
- **bug** Binding MTLTextureTypeCubeArray against a texture2d_array shader declaration silently returns 0 on Apple10 M5 Pro macOS 27.3 (0/32 guest, 0/120 bare Metal); unremapped MAX_TEX_DIM mip caps cause OOB copies.
- **workaround** Match texturecube_array / 2D-array shader & view types (0/32->32/32, 0/120->120/120, WinMac #699 57c102c) and centralize logical_mip - base_mip remapping across BC/uncompressed/depth32_pair/resolve paths (FDS c83355b).
- **related_ids**
  - `pat-baremetal-1253-lds-atomics-hayt-152-air`
  - `err-posw-compute-pagetable-apple10-samplegrad`
- **guide** [agx-wave32-rog-invariance](../guides/agx-wave32-rog-invariance.md)

### err-mullion-831-clang-release-tbaa-barriers

- **code** Clang Release Strict-Aliasing (TBAA) UB Dropping Compute Barriers (Mullion #831)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** Writing opcode as enum and reading via uint16_t wmtcmd_base lets Clang -O2/-O3 hoist read ahead of write in OrderDispatches, silently omitting compute barriers (136+3 Release failures, 0 Debug).
- **workaround** Use single canonical header type, std::memcpy / std::bit_cast, or __attribute__((may_alias)) (Mullion #831 5c7064d) and mandate -O2/-O3 NDEBUG GPU conformance runs in CI.
- **related_ids**
  - `pat-typed-barrier-mtl4-timestamps`
  - `pat-cpu-offlock-pace-remirror`
- **guide** [cpu-wall-hle-offloads](../guides/cpu-wall-hle-offloads.md)

### err-mullion-755-757-preapple9-sparse-depth-ts

- **code** Pre-Apple9 Sparse Depth Comparison & M1 Pro Clear-Only >=16x16 Timestamp Drop (Mullion #755/#757)
- **applies_to_chips**
  - M1
  - M2
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** M1/M2 sparse depth comparison fails without residency check (104/160 M1 Pro); M1 Pro clear-only render passes >=16x16 drop post-clear timestamps (80/96, bogus 223,125,448 ms span).
- **workaround** Emit software residency check for pre-Apple9 sparse depth comparisons (104/160->0, #755) and use a standalone blit behind a queue barrier for M1 Pro clear-only timestamps (80/96->0/96, 0.596 ms, #757).
- **related_ids**
  - `err-air-opaque-rayquery-memoryphi-m1-tess`
  - `pat-apple7-8-rog-and-wave32-proofs`
- **guide** [agx-wave32-rog-invariance](../guides/agx-wave32-rog-invariance.md)

### err-hybridmac-184-wave64-particle-half-sync

- **code** Wave64->2xSIMD32 Particle Allocator Split-Half Sync Failure (44x Overflow -> 6.2 s Hang, HybridMac #184)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** Splitting 64-lane lockstep particle prefix-sum/allocator shaders into 2x AGX SIMD32 halves without cross-half device-memory barriers lets one half read unclamped counts, overflowing particle dispatch 44x and hanging the GPU for 6.2 s even with WINMAC_METAL_BOUNDS=1.
- **workaround** Emit uniform threadgroup_barrier(mem_flags::mem_device) (not just mem_threadgroup) encountered by every thread in the threadgroup outside half-divergent branches.
- **related_ids**
  - `err-wave64-2xsimd32-device-buffer-coherence`
  - `pat-apple7-8-rog-and-wave32-proofs`
- **guide** [agx-wave32-rog-invariance](../guides/agx-wave32-rog-invariance.md)

### err-zverdvd-35-apple7-9-shadow-2d-vs-2darray

- **code** Apple7-9 Silent Write Drop on Flat MTLTextureType2D vs 1-Slice MTLTextureType2DArray (ZverDVD #35)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** Copying 1-slice 16-bit shadow maps via an array compute shader into a flat MTLTextureType2D writable twin silently drops writes with zero error on Apple7-9 (masked on Apple10), causing lamp-shadow flicker (5.9% road / 7.9% highway).
- **workaround** Create 1-slice writable shadow twins as MTLTextureType2DArray (VICTORY_SHADOW_SLICE_ARRAY=1, ZverDVD #35 bc7561e / HybridMac 1779c45), cutting road-light jumps 5.9% -> 0.9%.
- **related_ids**
  - `err-winmac-699-cubearray-apple10-and-base-mip`
- **guide** [agx-wave32-rog-invariance](../guides/agx-wave32-rog-invariance.md)

### err-baremetal-1261-1267-null-tex-ub-depth-mip

- **code** MSL Null/Unbound Texture get_width()/get_height() UB (1x1 on Apple10) & Depth Twin mip>0 (BareMetalVI #1261/#1267)
- **applies_to_chips**
  - M1
  - M2
  - M3
  - M4
  - M5
  - M6
- **applies_to_os**
  - macOS 15
  - macOS 26
  - macOS 27
- **bug** Calling get_width()/get_height() on null/unbound MSL textures is undefined behavior (observed returning 1x1 on Apple10, breaking dimension-guarded shaders); writable depth twins assuming mip 0 drop mip > 0 sync.
- **workaround** Check resource-ID words or MSL is_null_texture() before dimension queries (BareMetalVI #1261) and bind/sync writable depth twin views for mip > 0 explicitly (#1267).
- **related_ids**
  - `err-posw-compute-pagetable-apple10-samplegrad`
- **guide** [agx-wave32-rog-invariance](../guides/agx-wave32-rog-invariance.md)

## Guest quirks (9)

### guest-range-allocator

- **title_build** xbox_1.0.2.1
- **symbol** 16-bit range allocator (hooks.rs / xmem #466)
- **symptom** Worker threads race on 16-bit range allocator & wrap on -1 sentinel OOB.
- **clean_room_fix** Protect range allocator state w/ synchronization & guard -1 sentinel returns before indexing (larp hooks.rs / VIctory-xmem #466).
- **refs**
  - larpcity/larp (hooks.rs)
  - lobomfz/VIctory-xmem #466

### guest-unheld-instance-probe

- **title_build** xbox_1.0.2.1
- **symbol** Unbounded instance-map finish probe (heap_events.rs)
- **symptom** Unbounded instance-map finish-probe spin loop when GPU fences lag CPU polling.
- **clean_room_fix** Drive & bound instance-map probe completion deterministically from tracked GPU fence events (larp heap_events.rs).
- **refs**
  - larpcity/larp (heap_events.rs)

### guest-audio-mix-lock-leak

- **title_build** xbox_1.0.2.1
- **symbol** Audio output init failure mixer-lock leak (hooks.rs)
- **symptom** Failed audio output init returns holding mixer lock -> ~15 s crash.
- **clean_room_fix** Release the mixer mutex cleanly on failed audio output init paths or fall back to a silent null output endpoint (larp hooks.rs).
- **refs**
  - larpcity/larp (hooks.rs)

### guest-bvh-formats

- **title_build** xbox_1.0.2.1
- **symbol** BVH Format 53 / Format 16 / 0xC0 TLAS / SHIFT_STRUCTURE (0x80) / PrebuildInfo (rt.rs)
- **symptom** Format 53 bit-15 stride corrupts bounds, Format 16 has 32B header, TLAS needs 0xC0 mask, PrebuildInfo <256B under-allocates Metal AS scratch, & unvalidated SHIFT_STRUCTURE (0x80) AS-slots fault on indirect shadow-ray traces.
- **clean_room_fix** Mask bit-15 on Format 53, decode Format 16 32B header, mask TLAS 0xC0, clamp scratch .max(256), & validate SHIFT_STRUCTURE (0x80) AS-slot before indirect shadow-ray traces (larp rt.rs).
- **refs**
  - larpcity/larp (rt.rs)

### guest-affinity-masks

- **title_build** xbox_1.0.2.1
- **symbol** Hardcoded SetThreadGroupAffinity masks (placement.rs)
- **symptom** Pins 5 recording threads to cores 8..12 & video to 1 core, breaking E/P-core scheduling.
- **clean_room_fix** Intercept SetThreadGroupAffinity & replace console core-bitmask pinning w/ Darwin QOS_CLASS_USER_INITIATED (<= P-core count) & QOS_CLASS_UTILITY (larp placement.rs + cpus.rs).
- **refs**
  - larpcity/larp (placement.rs, cpus.rs)

### guest-hdr-plane-order

- **title_build** xbox_1.0.2.1
- **symbol** HDR swapchain plane presentation order (planes.rs)
- **symptom** HDR mode may submit UI overlay plane before HDR10 PQ scene plane.
- **clean_room_fix** Select base scene plane via HDR10 PQ colour_space == 12 instead of plane index 0 (larp #1146) before single-pass PQ + premultiplied UI -> linear FP16 BT.2020 EDR blit.
- **refs**
  - larpcity/larp (planes.rs)

### guest-placed-view-padding

- **title_build** xbox_1.0.2.1
- **symbol** descriptor.rs normalize_placed_desc + #939
- **symptom** Stack garbage in placed SRV/UAV padding (res words 1&13, SRV word 3, union tail preserving word 8 ResourceMinLODClamp on Texture1DArray SRV, words 12..16) mints ~4k fake shapes/s (16.7 GB leak/70m, 2x frame time).
- **clean_room_fix** Zero padding before shape keying, cap ownerless FIFO (1<<20), AND ALWAYS force-remake descriptor slot on placed SRV/UAV create (larp #939) or re-placed textures sharing shape render black squares.
- **refs**
  - larpcity/larp (descriptor.rs, #939)

### guest-recset-16bit-overflow

- **title_build** xbox_1.0.2.1
- **symbol** 16-bit record-set capacity wrap (recguard.rs)
- **symptom** Record-set container (0x30 header) stores grown capacity in a 16-bit field (u16), wrapping past 0xffe0 (~1,365 non-deduplicated type-0x1a 48B records) to 0x00e0 and corrupting 64 KiB below its buffer.
- **clean_room_fix** Compact oldest dead/stale records down to <= 0x8000 bytes before pushing once live + new bytes exceed 0xff00 (Gimzzy 3.0.0 default-on LARP_RECSET_GUARD=1 in defaults.rs, recguard.rs).
- **refs**
  - Gimzzy LARP 3.0.0 (recguard.rs)

### guest-heapl-page-churn

- **title_build** xbox_1.0.2.1
- **symbol** Small-block CPU allocator (heap L) per-frame physical page unmap/remap churn (heapkeep.rs)
- **symptom** Title unmaps and remaps ~1,765-1,781 64 KiB physical pages/sec every frame via XMemMapPhysicalPagesScatter, burning 1.0-1.7 ms/frame under xmem locks and stressing Mach VM / wineserver.
- **clean_room_fix** Retain empty heap-L physical pages mapped across frames (title never reads uninitialized recycled contents; Gimzzy 3.0.0 opt-in LARP_HEAPL_KEEP).
- **refs**
  - Gimzzy LARP 3.0.0 (heapkeep.rs)
