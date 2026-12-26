# Zero-Copy Guest Physical Memory, Residency & UMA Budgets on Darwin Mach VM + Metal 3/4

> **Blueprint `v1.13` · `Playbook v3.14` · `Schema 2.1` (Updated 2026-12-26):** XNU Mach VM, `madvise`, `mlock`, Metal 3/4 semantics are `apple_docs`/`guest_exact` (Apple SDK headers, Metal Feature Set Tables Oct 23, 2026, XNU `osfmk/vm/vm_map.c`, `bsd/kern/kern_mman.c`, `bsd/kern/mach_loader.c`, `mimalloc v3`). Console measurements: `mac_verified` traces (`BareMetalVI #46/#1085/#1097/#1098`, `MacBox #58`, `srt54558 #46/#158/#312/#338`, `WinMac d217a8a/#156/#229/#331/#371/#414/#415/#465/#524/#546`, `ForjaVI #20`, `ZverDVD v0.4.0`) and `mac_verified_adjacent` (`MoltenVK #2890`, `nxnative #2507/#2715`, `AnyPS5-ARM #256/#259`, `KosmicKrisp`, `llama.cpp #25937`, `mullion #613/#623/#637`, `Bloodborne Mac`). Full runtime integration remains `hypothesis` until Section 7 A/B validation. IOGPU wire-cliff residency sets, two-mode adaptive `MTLResidencySet` fallback (`MoltenVK #2890` + `Mullion #744`), lifetime-partitioned `MTLHeap`s, placement sparse, invisible per-queue AGX scratch, and `16-24 GB` mip-cache budgets (formerly Sections 4-5) were losslessly split into sibling blueprint **`residency-heaps-uma.md`**.

## 1. Scope: Decoupling Guest Virtual Memory from Metal Residency

Console GDK runtimes separate physical allocation (`XMemAllocatePhysicalPages`, 64 KiB/2 MiB), virtual reservation (`MEM_RESERVE | XMEM_MAPPABLE`), and projection (`XMemMapPhysicalPages`/`XMemMapPhysicalPagesScatter`). Multiple guest VAs alias one physical page (`PAGE_READWRITE` vs `PAGE_READONLY`) while GPU page tables reference it directly.

**Core Rule:** Decouple guest CPU VA semantics from Metal residency. Keep Mach projections (`vm_object_t` slabs) for zero-copy CPU aliasing and linear GPU buffers (`newBufferWithBytesNoCopy`), sized to `64-256 MiB` so idle segments and non-GPU pools retire from residency sets.

**Hard Boundaries:**
- **Linear vs tiled:** `bytesNoCopy` eliminates `shadow.rs` duplication and `mprotect` storms only for linear buffers (constant, vertex, index, raw/structured, GPU descriptor tables). Swizzled textures/TBDR RTs need `MTLStorageModePrivate`/`MTLHeapTypePlacement` (Section 5).
- **Residency vs live bytes (`mac_verified`):** Per-CB `MTLResidencySet` fixes the queue slow-mode bug (`MoltenVK #2890`, `nxnative #2715`), **but yielded a null A/B in `MacBox GDK #58`** at `~17.1 GiB` `IOAccelerator Alloc system memory` (`5.6 GB` live textures+RTs, 24 GB Mac). Both residency hygiene and live-byte reduction are mandatory on 16-24 GB Macs.
- **Driver-private wired RAM (`mac_verified`):** `MTLDevice.currentAllocatedSize` excludes AGX per-queue scratch (`BareMetalVI #8`, up to `+2.4 GB`/live `MTLCommandQueue`) and kernel-wired overhead. Track `IOAccelerator "In use system memory"`, `currentAllocatedSize`, and `task_vm_info.phys_footprint`.

## 2. Canonical Mach VM + Metal 3/4 Zero-Copy Lifecycle

### Stage 1: Granular `64-256 MiB` Backing Slabs & Domain Separation

1. Query `vm_page_size` (`16,384 B` ARM64, dividing 64 KiB pages 4:1).
2. **Never wrap monolithic `1-8 GiB` sparse slabs in `newBufferWithBytesNoCopy`:** Metal residency is whole-`MTLAllocation` (no sub-range residency). Per XNU `IOGeneralMemoryDescriptor::wireVirtual()`, making huge sparse `bytesNoCopy` buffers resident risks wiring their full virtual length (`hypothesis`, Test 7.2). Distinguish **VA reservation (`PROT_NONE`, `2 -> 4 GiB`, `0` physical RAM)** from **physical backing (`MTL4UpdateSparseBufferMappingOperation`, Apple 8+)**.
3. Allocate **reclaimable `32-64 MiB` geometry slabs with hysteresis** (or `64-256 MiB` canonical RW slabs, vs fixed `256 MiB` slabs that pin dead regions), `2 MiB`-aligned, `VM_PROT_READ | VM_PROT_WRITE` (**never `VM_PROT_EXECUTE`**, **never `VM_FLAGS_PURGABLE`**), served by an in-process 64 KiB / 2 MiB buddy allocator.
4. **Domain-partition slabs (`mac_verified`):** Keep CPU-only, texture-upload (copied to private `MTLHeap`s), audio, and guest code pools in separate slabs **never added to GPU `MTLResidencySet`s** (saves `2-5 GB` wired RAM). Lazily wrap/attach only when bound by a live GPU buffer.

### Stage 2: Aperture Reservation, Scatter Coalescing & `vm_map_entry`

Reserve guest VA apertures via `mach_vm_map(..., VM_PROT_NONE, VM_PROT_NONE, VM_INHERIT_NONE)` (`mask = 0xffff`, 64 KiB aligned); verify ownership before `VM_FLAGS_FIXED | VM_FLAGS_OVERWRITE` (`FIXED == 0`). **Parameter trap:** `mach_vm_remap` `cur_protection`/`max_protection` are OUT pointers (`vm_prot_t *`), whereas `mach_vm_map` takes IN values. Pick ONE path:
- **Path A (`mach_vm_remap` RW alias):** Atomic slot replacement (`copy = FALSE`) preserving canonical slab (`AetherPS4`).
- **Path B (`mach_make_memory_entry_64` + `mach_vm_map` RO alias):** Anchor RW slab once, project guest RO views while keeping canonical VA RW for Metal (`Bloodborne Mac`).

```c
kern_return_t map_phys_run_rw(mach_vm_address_t slab_base_va, uint32_t first_64k,
                              uint32_t num_64k, mach_vm_address_t guest_va) {
    mach_vm_address_t dst = guest_va, src = slab_base_va + ((mach_vm_address_t)first_64k << 16);
    vm_prot_t cur_out = VM_PROT_NONE, max_out = VM_PROT_NONE;
    return mach_vm_remap(mach_task_self(), &dst, (mach_vm_size_t)num_64k << 16, 0,
                         VM_FLAGS_FIXED | VM_FLAGS_OVERWRITE, mach_task_self(),
                         src, FALSE, &cur_out, &max_out, VM_INHERIT_NONE);
}
```

**Avoiding XNU `vm_map_entry` Explosion:** `vm_map_simplify_entry()` coalesces only contiguous same-`vm_object`/protection entries; scattered 64 KiB aliases contend on `vm_map_lock` (`~50k` entries regressed `5 -> 309 ms` and loads `60-86 -> 584 ms`, `MacBox #58` / `nxnative #2507`). Coalesce contiguous runs (`2 MiB` large pages = `32x` fewer entries), compact dead aliases immediately (alarm at `8,000` `region_count`), and route GPU-only scatter to Placement Sparse (5.2) or GPU page tables.

### Stage 3: Canonical `bytesNoCopy`, `MTL4VisibilityOptionResourceAlias` & Metal 4

Wrap each **canonical backing slab** once (never scattered VAs) with `newBufferWithBytesNoCopy`:

```objc
MTLResourceOptions opts = MTLResourceStorageModeShared
                        | MTLResourceCPUCacheModeDefaultCache
                        | MTLResourceHazardTrackingModeUntracked;
id<MTLBuffer> slabBuf = [device newBufferWithBytesNoCopy:(void *)slab->base_va
                                                  length:(NSUInteger)slab->size
                                                 options:opts
                                             deallocator:nil];
```

Why canonical wrapping works:
1. **Single `vm_map_entry`:** `newBufferWithBytesNoCopy` requires one contiguous VM region; scattered VAs return `nil` or fault.
2. **Zero cross-VA multi-buffer aliasing (`mac_verified`, `srt54558 #312` + `reims-vgpu Q51`):** One `MTLBuffer`/slab; resolve VAs via GPU page table (`guest_va >> 16 -> (slab_id, offset)`) using `slabBuf.gpuAddress + phys_offset` (`BareMetalVI #46`). **AGX Hardware Law (`#312`):** M4 Max hardware testing proved AGX GPU caches are **NOT coherent across two distinct `MTLBuffer` GPU VAs aliasing the same physical pages** (`60-64/64` stale reads even across `MTLBarrierScopeBuffers`, `MTLFence`, and CB splits vs `0/64` on the same `MTLBuffer`; eliminating cross-VA aliasing removed `33-60 -> 20-25 ms` BVH compute slow states on M4 Pro 48 GB).
3. **No RO wrap drops (`mac_verified`, `ForjaVI bf40868d8`):** Metal snapshots protection at wrap time and silently drops GPU writes to RO-wrapped pages. Keeping canonical slabs RW (RO only on Path B aliases) prevents write loss.

**Three version domains:** (1) **Mapping gen** (remap/unmap; freezes immutable batch GPU page tables), (2) **Content version** (DirectStorage/`CopyPageMappingsX`; invalidates texture caches), (3) **GPU timeline (`MTLSharedEvent`)** (slab/allocator reclamation).

| Dependency | Metal 3 (`MTLCommandQueue`) | Metal 4 (`MTL4CommandQueue`, macOS 26+) |
|:---|:---|:---|
| CPU write -> GPU read | Publish before `commit`, or CPU signal + `encodeWaitForEvent:` (`MTLSharedEvent`). | Same via `MTL4CommandQueue` `waitForEvent:value:`. |
| GPU produce -> consume (non-aliased) | `MTLFence`, `memoryBarrierWithScope:`, or `MTLEvent` (`Untracked`). | `hazardTrackingMode` ignored; explicit `MTL4VisibilityOptionDevice` or fences required. |
| **GPU produce -> consume (aliased VA / Placement Heap)** | `MTLFence` across non-overlapping passes (`MTLRenderStageFragment -> Vertex/Fragment`) + clear/overwrite. | **MUST pass `MTL4VisibilityOptionResourceAlias` + `MTL4VisibilityOptionDevice`!** `apple_docs` + `mac_verified_adjacent` (`MacNativeGames`: `292/292` M4 mismatches with `Device` alone -> `0` with `ResourceAlias`). |
| GPU write -> CPU read / free | Completion handler or `MTLSharedEvent` wait across producers/consumers. | Same; **`MTL4CommandBuffer` holds unretained refs** to resources, arg tables, PSOs, residency sets. |

**Metal 4 Rules (`apple_docs` + `mac_verified_adjacent`):**
- **Drawable residency:** Attach `((CAMetalLayer *)layer).residencySet` once via `[queue addResidencySet:layer.residencySet]` (26.0+; `MTKView.residencySet` 26.4+). Keep world sets per-CB (Section 4).
- **3-allocator ring:** `MTL4CommandBuffer` is reusable after commit; **never `[allocator reset]` until EVERY CB in it completes on GPU** (`maxFramesInFlight` allocators/thread; retire transients after `MTLSharedEvent`).
- **DO NOT split passes every `2 ms` (`CUT_DRAWS = 32`) with `barrierAfterQueueStages:MTLStageAll`:** Mid-pass splits shatter TBDR fusion (tile SRAM store/load); `MTLStageAll` kills Pass N+1 vertex / Pass N fragment overlap (`MacNativeGames`: no reliable gain, GPU bubbles on M4 with `500 us` commit budgets). Batch into **4-12 coarse pass-boundary CBs/frame** (under `~2.0 s` watchdog), or use **`MTL4RenderEncoderOptions` `suspending`/`resuming`** across threads in **one ordered `commit:count:`** (`apple_docs`).

### Stage 4: Physical Reclamation (`MADV_FREE_REUSABLE`, `mimalloc v3`, Unwire Drain & `mlock`)

- **Darwin `madvise` (`apple_docs`, XNU `bsd/kern/kern_mman.c`, `osfmk/vm/vm_map.c`):**
  - `MADV_DONTNEED` (`VM_BEHAVIOR_DONTNEED`): Moves to inactive queue; doesn't drop `phys_footprint` or zero RAM.
  - `MADV_FREE` (`VM_BEHAVIOR_FREE`): Lazy discard; with `mprotect(PROT_NONE)` freed **0 / 1,024 MiB** on wired/dirty pages (`nxnative`).
  - **`MADV_FREE_REUSABLE` / `MADV_FREE_REUSE` (`VM_BEHAVIOR_REUSABLE` -> `vm_map_reusable_pages()`):** **16 KiB granularity, no `vm_map_entry` split**, immediately debits `phys_footprint` (`reusable`) for **unwired CPU-only anonymous RAM**. Skips wired (`vmp_wire_count > 0`) and may skip shared/IOKit entries; `0` return doesn't prove reclamation on GPU slabs.
  - `mach_vm_purgable_control(VM_PURGABLE_VOLATILE)`: Whole `vm_object_t` (`VM_FLAGS_PURGABLE`), excludes wired (`resident - wired`); check `(prior_state & VM_PURGABLE_STATE_MASK) == VM_PURGABLE_EMPTY` on `NONVOLATILE`.
  - **NEVER `mmap(..., PROT_NONE, MAP_FIXED)` over live `bytesNoCopy` slabs:** Detaches `vm_map_entry` while `IOGPU` `IOMemoryDescriptor` pins orphaned frames -> CPU/GPU divergence/hangs.
- **Host/Wine Allocator (`mac_verified`, `srt54558` `84d59a6`/`f0118a9` & `ForjaVI #20`):** On 24+ GB / non-Wine9 setups, pin `mimalloc v3` (`MADV_FREE_REUSABLE` in `_mi_prim_decommit`) + `MIMALLOC_PURGE_DELAY=0`, `MIMALLOC_PURGE_DECOMMITS=1`, `MIMALLOC_ARENA_EAGER_COMMIT=0` to decommit `128 MiB` Wine arenas. **Wine 9 M2 Max trap (`ForjaVI #20`):** `mimalloc v3` aborts at startup on a 24-byte alloc under Wine 9 -> fall back to **`mimalloc v2`** or Windows heap.
- **GPU Slab Teardown & Unwire Drain (`mac_verified_adjacent`, `llama.cpp #25937`):** Sub-slab frees restore `PROT_NONE` on aliases; whole-slab (`live_pages == 0`) waits `MTLSharedEvent` -> `[rset removeAllocation:slabBuf]; [rset commit];` -> **drain `>= 1` GPU CB** (IOGPU won't unwire until `>= 1` CB runs) -> release `slabBuf` -> `mach_port_deallocate` -> `mach_vm_deallocate`. Never call residency commits, `mlock`, or GPU waits under remap locks (`nxnative #2715`).
- **`mlock()` Policy (`apple_docs` + `mac_verified` + `mac_verified_adjacent`):**
  - Per XNU (`osfmk/vm/vm_map.c:add_wire_counts()`, `vm_resident.c:vm_page_wire()`), `mlock()` + `IOGPU` doesn't double-count `vm_page_wire_count` (`0->1` increments global wire; `1->2` doesn't), **but** `mlock()` charges `vm.global_user_wire_limit`/`vm.user_wire_limit` (`RLIMIT_MEMLOCK`), pins idle pages out of reclaimable pools (raising compressor pressure, lowering `iogpu.dynamic_lwm`), and keeps pages wired after IOGPU releases (without stopping UAT remap churn).
  - **Rule 1 (Mandatory):** Pre-`mlock()` **file-backed** guest maps *outside* `xmem`/remap locks to prevent unkillable (`?E`) APFS-vs-IOGPU deadlocks (`nxnative #2715`, `BetterXen #879/#880`).
  - **Rule 2 (Anonymous):** Do **NOT** wholesale-`mlock()` anonymous slabs on 16-24 GB Macs. If 24+ GB runtimes selectively pin hot RAM (`srt54558/macbox-gdk` `332cf60`), cap at `min(hw.memsize - 4 GiB, vm.global_user_wire_limit - 2 GiB)` (~16.2 GiB on 24 GB; `vm.global_user_wire_limit` `~18.24 GiB`). **Never** exceed wire headroom on 16 GB (`~12.16 GiB`).

## 3. Alignment, 4 KiB Sub-Pages, 4 GiB Offsets & Uninstrumented Writes

| Constraint | Apple Silicon / Darwin Reality | Failure Mode | Required Rule |
|:---|:---|:---|:---|
| **VM page size & VA base** | `16,384 B` ARM64; `XMem*` `64 KiB` (4:1); ARM64 `__PAGEZERO` `0-4 GiB` (`0x0-0x100000000`) & XNU GPU carveout `64-448 GiB` (`0x1000000000-0x7000000000`); Rosetta commpage `63-64 GiB` | `KERN_INVALID_ARGUMENT` / Rosetta vs ARM64 VA mismatch | Validate 16 KiB alignment; start unhinted guest allocations at **`512 GiB` (`0x8000000000`)** with mandatory fallback to `0x200000000` (`AnyPS5-ARM #259`, merged post-v0.2.44-arm; bit-39 pointer-tagging caveat). |
| **4 KiB sub-pages** | 1 PTE/16 KiB page; **macOS 26.5+** adds `posix_spawnattr_set_4k_page_size_np` (`_POSIX_SPAWN_FORCE_4K_PAGES`, `bsd/kern/mach_loader.c`) | Mixed RO/RW in 16 KiB faults/corrupts sibling 12 KiB; **AMFI `SIGKILL`s ad-hoc builds** with restricted entitlements | Gate `posix_spawnattr_set_4k_page_size_np` (`POSIX_SPAWN_SETEXEC`) on 26.5+ + provisioned **`com.apple.developer.cross-architecture-support`** (or `-unmanaged`). On 15/ad-hoc: native map if 4 sub-pages agree + 4 KiB shadow perm table & fault emulation on splits. Rosetta 2 (26.4-26.5): align `MTLHeap` to 16 KiB (`KK_WORKAROUND_8`). |
| **`4 GiB` offsets** | `device.maxBufferLength`, `NSUInteger` offsets, `gpuAddress` are 64-bit (`apple_docs`). 32-bit caps: `MTLDrawIndexedPrimitivesIndirectArguments.indexStart` (`uint32_t`)/`baseVertex` (`int32_t`), DXIL 32-bit offsets, `Apple 7/8` `4 GB`/draw mesh payload, driver clamp (`Bloodborne` M4 Max truncated `4 GiB+x` on indexed/indirect draws), `mullion #613` `uint32_t` `width (1<<28) * 16 B` `bytesPerRow` overflow to `0` | Silent `4 GiB` wraparound, `0`-stride `MTLBuffer.newTexture`, or OOB garbage on Metal 4 16-bit index buffers (`KK_WORKAROUND_13`) | `64-256 MiB` canonical slabs eliminate `>= 4 GiB` intra-buffer offset risk while keeping 64-bit `gpuAddress` across slabs. Widen `bytesPerRow` to `uint64_t` (`mullion #613`); pad/validate 16-bit index buffers on Metal 4 (`KK_WORKAROUND_13`). |
| **`vm_map_entry`** | Single `vm_map_lock`; scattered aliases never coalesce | `5 -> 309 ms` walks at `~50k` entries (`MacBox #58`, `nxnative #2507`) | Alarm at `8,000` entries; coalesce runs; compact dead aliases; keep GPU scatter off `vm_map`. |
| **Residency cap** | Hard cap **`<= 32`** `MTLResidencySet` per CB/queue (`Apple 7-11`) | API validation failure / assert | 4-12 coarse static sets + 1 tiny transient set per CB. |

### Zero-Trap Dirty Tracking for Uninstrumented CPU Writes

Seqlocks/gen counters track instrumented writes (DirectStorage, `CopyPageMappingsX`), **not** uninstrumented Rosetta 2 / AOT stores into texture-conversion caches.
- **Dead end (`apple_docs`, XNU `osfmk/vm/vm_user.c`):** `mach_vm_page_range_query` (`VM_PAGE_QUERY_PAGE_DIRTY`) reads cumulative `vmp_dirty`/`pmap_is_modified()`. **User space CANNOT clear pmap dirty bits**, so pages stay dirty forever. Use `mach_vm_page_range_query`/`mach_vm_region` only off-frame (check `returned_address <= requested_address`, dealloc returned object port).
- **Tiered Strategy (`mac_verified_adjacent` + `hypothesis`):**
  1. **Native ARM64 AOT:** 2-instruction inline mark (`lsr x_tmp, x_guest_addr, #16; strb wzr, [x_dirty_base, x_tmp]` into `1=clean/0=dirty` byte table) on GPU-watched writes -> zero `SIGSEGV`, `mprotect`, TLB shootdowns, or `vm_map_entry` splits.
  2. **Rosetta 2 / x86_64 (`srt54558 #46/#158`):** **"Single-fault/frame + deferred batch re-arm at GPU submit"** (`MacBox #19/#26/#58`), **with `MACBOX_UNIX_WATCH=0` default**: Unix `SIGSEGV`+`mprotect` triggers **`4x` false faults + `TLBI` shootdowns** and dark interiors (`#46`). Note (`#158`): `76-79%` of write faults (`258-281/f`) hit descriptor heaps, **but disabling heap tracking (`MACBOX_NMT_PAGES=heaps`) is a verified dead end (`5` GPU page faults)** -> split `MAP/PROT/BUSY` locks instead (`#109`).
  3. **Hot-page promotion (`hypothesis`, Test 7.1):** If a 64 KiB page faults `>= 3` consecutive frames, promote to content hashing ONLY below bandwidth breakeven: `<= 16 MiB` CPU NEON/CRC32 (`~15-25 GB/s`) or `<= 32-128 MiB` GPU hashing (`120-546 GB/s`).

## 4-5. IOGPU Wire Cliff, Adaptive `MTLResidencySet`, Heaps, Sparse & 16 GB Budgets (Moved to `residency-heaps-uma.md`)

All IOGPU wired-collector LWM diagnostics, two-tier per-CB residency sets, v3.14 **Two-Mode Adaptive `MTLResidencySet` Architecture (`MoltenVK #2890` + `Mullion #744` `c61491c`)**, lifetime-partitioned `16-64 MiB` `MTLHeap`s, Metal 4 `MTLSparsePageSize.size64` placement sparse, invisible per-`MTLCommandQueue` AGX scratch scaling (`BareMetalVI #8/#1023`), 16 GB vs `>=24 GB` staging kits, and v3.14 `16-24 GB` mip-cache/UMA envelopes (`BareMetalVI #1152/#1153/#1156`, `WinMac #25/#630`) now live losslessly in sibling blueprint **`residency-heaps-uma.md`**.

## 6. Predictive UMA Governor, Non-Levers & Hardware Envelope Matrix

### Closed-Loop UMA Governor (`apple_docs` + `hypothesis`)

Poll two telemetry tiers on `QOS_CLASS_UTILITY` + async pressure events. **NEVER sum `phys_footprint`, `currentAllocatedSize`, and `IOAccelerator` bytes** (they overlap).
- **Fast Mach (`4 Hz`, `~2-5 us`):** `task_info(TASK_VM_INFO)` (`phys_footprint`, `resident_size`, `compressed`, `reusable`, `region_count`, guard by `count`); `host_statistics64(HOST_VM_INFO64)` (`wire_count`, `compressor_page_count`, `free_count`, `swapouts`).
- **IORegistry (`1 Hz`, `~50-150 us`, cached `io_service_t`):** `IOAccelerator`/`AGXAccelerator` `PerformanceStatistics` (optional): `"In use system memory"`, `"In use system memory (driver)"`, `"Alloc system memory"`, `"TiledSceneBytes"`, `"recoveryCount"`.
- **Async push (`0 us`):** `DISPATCH_SOURCE_TYPE_MEMORYPRESSURE` (`NORMAL`, `WARN`, `CRITICAL`).

**Formula:** `P = live_gpu_bytes + pending_gpu_bytes + max(0, EMA(d_live_gpu / dt)) * T_retire_p95`. Init `B_high` via local ramp (`~0.75-0.80 * recommendedMaxWorkingSetSize`, **`<= 0.95 * recommendedMaxWorkingSetSize`** on 26 for `KK_WORKAROUND_20`), `B_low = B_high - max(512 MiB, 2 * max_stream_batch)`:
- **Soft (`P >= 0.85 * B_high`):** `mi_collect(true)` (`mimalloc` `MADV_FREE_REUSABLE`), tighten idle TTL, step mip bias `+1` on **immutable RO** textures only.
- **Hard (`P >= B_high`, `WARN`, or rising pre-`kernelStartTime` p99 + wire spikes):** Pause streaming; 5-step `Remove->Commit->Drain CB->Empty` on `live_slots == 0` `MTLHeap`s; evict `gpu_written` caches/cold PSOs (`@autoreleasepool`); reclaim unwired CPU slabs.
- **Critical (`CRITICAL` or 26 `>= 0.93 * recommendedMaxWorkingSetSize`):** Act in callback; drop immutable streams to base mips; recycle auxiliary queues with `"In use system memory (driver)"` spikes; drop MetalFX 1 tier.
- **Resume:** After **`>= 5 s` sustained `NORMAL`** with `P < B_low`.

### macOS Non-Levers
- **iOS entitlements (`increased-memory-limit`, `extended-virtual-addressing`):** iOS/iPadOS/visionOS only (`apple_docs`); zero effect on macOS IOGPU caps.
- **2-process GPU host (`mach_make_memory_entry_64`):** Doesn't raise `iogpu.*`, `vm.global_user_wire_limit`, or `KK_WORKAROUND_20` (system-global); use only for Rosetta isolation/daemon recycling.
- **Game Mode (`LSApplicationCategoryType = public.app-category.games` + `NSActivityLatencyCritical`):** Doesn't move `iogpu.wired_limit_mb`/`wired_lwm_mb`, but preserves headroom by throttling OS daemons/compressor churn (`BareMetalVI #811/#812`).

### Hardware & RAM-Tier Matrix (`apple_docs` + `mac_verified`)

| Dimension | `Apple 7/8` (M1 / M2) | `Apple 9` (M3 / M4) | `Apple 10/11` (M5 / M6) |
|:---|:---|:---|:---|
| **SRAM & Scratch** | Static SRAM (`128 KiB` imageblock); indirect-compute threadgroup spill (`KK_WORKAROUND_19`) | Dynamic Caching 1.0 (`256 KiB` imageblock); lower modest-spill rate, still spills `16 KiB/thread` | Dynamic Caching 2.0 (`256 KiB` imageblock); verify savings/SKU |
| **Compression & Sparse** | Lossless off for `shaderWrite`/`pixelFormatView`/`shaderAtomic`; `Lossy` M2+; sparse on Apple 7 if `supportsPlacementSparse` | Same lossless exclusions; native placement sparse (`26.4+`) | **Universal Texture Compression:** lossless survives `shaderWrite` (`Apple 10+`); native placement sparse |
| **Caps & Bandwidth** | `1,024` mesh TGs/grid, `4 GB` payload; base M1/M2 (`68-102 GB/s`) TBDR spill risk | `1,048,576` mesh TGs; M3 Pro (`153.6 GB/s`) tighter than M4 Pro (`273 GB/s`) | `4,194,303` mesh TGs; `8x MSAA / 32K 2D`; measure SLC/SKU |

**RAM-Tier Policies (Calibrate `B_high` Locally):**
- **16 GB** (`wire_limit ~12.16 GiB`, `recommended ~10.7-11.5 GiB`): Retina OFF (`720p-900p`+MetalFX), `SPLIT_WRAPS_MB=32` + `TIGHT_HEAPS=1` + `ir_cache<=64` + `<=4` workers (`fa67d6d`), `Memoryless` RTs, no wholesale `mlock`, 1 queue, `F_NOCACHE`.
- **24 GB** (`wire_limit ~18.24 GiB`, `recommended ~17.76 GiB`): Retina OFF (`1080p`+MetalFX), placement aliasing + `size64` sparse textures below wired-collector LWM (`~13.68 GiB`, `MoltenVK #2890`), two-tier per-CB residency (`#98`), 1 queue, `F_NOCACHE`.
- **48+ GB** (`recommended ~75% RAM`): Clears 24 GB cliff; **still enforce** per-CB `useResidencySet:`, 1-queue scratch hygiene, `@autoreleasepool`, PSO LRU.

### v3.9 UMA, Watch & Scratch Calibrations (`srt54558 #312/#338`, `mullion #623`, `WinMac #156`, `BareMetalVI #1097/#1098`)
- **Cross-VA Chunking Confirmation (`srt54558 #312`):** Independent M4 Pro 48 GB validation confirms that fixing cross-VA AGX cache aliasing on chunk-spanning `S_owned` buffers eliminates the 30 s watchdog stall with default 32 MiB chunking ON (`17m 32s` crash -> `46m 44s` / `57,554` frames, `0` GPU errors, max gap `6.0 s`, `-1.2 ms` compute load variance, `0.4 ms` spread).
- **Completion Lag & Watch-Split Unwrap (`srt54558 #338`):** Under `MACBOX_TEX_FOLLOW_MIN=1`, `wait_serial` can observe `MTLSharedEvent.signaledValue` before `addCompletedHandler:` updates `COMPLETED`, causing premature page-table/watch assumptions. Fix via monotonic `DONE_HIGH_WATER` + bounded `PAID_CV` loop, guard `wrap_writable_opts` with `watch::writing` to prevent stale `PAGE_READONLY` restores outside watch locks, and span `unwrap` across watch-split `VirtualQuery` boundaries.
- **Archive `mmap` RSS Cap (`mullion #623`, `mac_verified_adjacent`):** Metal maps an entire `MTLBinaryArchive` into process RAM on open (and doubles RAM for mutable archives: `395` files burned `1.9 GB` RAM and `2.7 s` at launch). Index pipeline-to-file mappings and cap open archives (`16` LRU, `4` under memory pressure).
- **Zero-Clear Scratch Skip (`goodshepard / WinMac #156`, `WINMAC_METAL_BLIT_SCRATCH=1`):** Skip redundant CPU zero-clears on fully overwritten texture-copy scratch buffers (BC-to-uncompressed and `D32F_S8X24` depth-plane copies), cutting `4 MiB` alloc+release from `102.465 us` to `3.184 us` (`32x`) on M1 Max.
- **Shared Descriptor Heap Typed-ID Preservation (`BareMetalVI #1097/#1098`):** Refreshing an unchanged buffer for a raw-only pass must not zero its live typed texture ID while keeping GPU VA valid; preserve promoted typed entries whenever argument words match.

### v3.10 Residency Eviction, Sparse Gates & Darwin `MADV_DONTNEED` (`KK_WORKAROUND_20`, `MoltenVK #2890`, `nxnative`, `Mullion #311/#637`, `WinMac #229/#331`, `vodka-macos #20`)
- **`KK_WORKAROUND_20` (macOS 26 Kernel Panic):** On macOS 26, resident Metal allocations exceeding `recommendedMaxWorkingSetSize` can trigger a kernel panic (fixed in macOS 27). Cap single-process resident allocations at **`95%`** of `recommendedMaxWorkingSetSize` on macOS 26.
- **Queue-Wide Residency Removal (`KhronosGroup/MoltenVK #2890`, `mac_verified_adjacent`):** On M4 Pro 24 GB at `11.6 GiB`, removing queue-wide `MTLResidencySet` killed **`521,385` Wire / `549,067` Unwire events**, dropping idle **`83% -> 0%`**, raising GPU busy **`21% -> 55%`**, and lifting throughput **`2.27-2.89 -> 8.65-8.80 FPS` (`3.4x`)** (still `+3.4%..+6.3%` even at `8.1 GiB`). Cross-check `ggml-org/llama.cpp #25937/#26082`: calling `endResidency()` drops `currentAllocatedSize` immediately **before wired RAM actually frees**, which waits until a GPU CB executes.
- **`seedds/nxnative` Gold Quartet (`mac_verified_adjacent`):**
  - Lazy **`4 MiB` sparse pools**: **`13,218 -> 7,343 MB` (`-44.4%`)**, churn `126.8 -> 12.1 GB`, worst spike `2,059 -> 799 ms`.
  - `#164` (`7dc250e`): staging `128 MiB` split / 3 slots / retire at upload fence: **`7.22 GiB -> <= 216 MiB`**.
  - `#1587`: dead-by-overwrite RTs `1.6 -> 6.6 GB` in 30 s -> **`444 MB` flat** across 3,000 frames.
  - Experimental `#1386` `DM_NVN_TEX_DEDUPE=1` (`13.2 -> 11.3 GB`, `-1.9 GB`) & experimental `#2715` `DM_RES_CB=1` (`10/20 -> 0/20` thrash runs, `23-36 -> 54-56 FPS` M4 16G).
- **Residency Heartbeat & 16 GB Contraction (`dttdrv/mullion #311` & open `#637`, `mac_verified_adjacent`):** `#311` residency heartbeat cuts post-10s-idle stall **`135 -> 3 ms`** (`83.8 -> 3.7 ms` D3D12). Open `#637` heuristic (`45%` / `~4.8 GiB` DXGI cap on `<=16 GB` + `warning`/`critical` contraction + `AgeTexturePool(0)` retry + `OverLimitPanics()` macOS 27+ gate) is explicitly a heuristic, **NOT an official Apple constant**.
- **16 GB LIFO `buf_heaps` Trim & Elastic Floor (`WinMac #229` merged, `#331/#336/#454`):** `#229` on 16 GB M6 (`BUF_HEAP_MB=64` + LIFO trim) cuts `buf_heaps` **`3.00 -> 2.12-2.56 GiB`** and lifts `p10` **`17.7 -> 20.1-21.2 FPS`** (neutral on 24 GB M5 Pro!). Shrinking the elastic stream budget below `live_used` without upward rescue triggers fatal **`0x80000003`** even with `RAYS=0` across 16 GB M1 Pro/M4/M5/M6; ban binary kept-mip wipe to `0 MiB`. `#454` missing anims/audio came from `>50k -> ~120` refusals/min, not ARM64.
- **Darwin `Wine MEM_RESET` / `DiscardVirtualMemory` Correction (`vodka-macos #20`, merged):** Wine 10.0 calls `madvise(..., MADV_DONTNEED)` while holding process-wide `virtual_mutex` (real lock contention). However, on **XNU**, `MADV_DONTNEED` maps to **`VM_SYNC_DEACTIVATE`** (moves pages to the inactive queue); it does **NOT** zap PTEs or unconditionally zero-fill on immediate reuse like Linux.
- **OS Sparse Gate Clarification (`apple_docs`):** `MTLHeapType.placement` placement-sparse textures/buffers + `updateMappings` strictly require **macOS 26.0+** (`macOS 15` only supports legacy `MTLHeapType.sparse` textures, which are excluded from `MTLResidencySet`). Also note `BareMetalVI #1108` (open: shared L2 map blocks `176.2 -> 33.1 MB`) and `ZverDVD cfa2683` (`SHADOW_TYPED_EVICT=120` curing `~50 MiB/min` leak, `MIPS_ON_CARD=1` cutting `>=90 ms` frames `11.4% -> 6.0%`).

### v3.11 Residency Lifetime, Write-Watch Locks & 16 GB Invariants
- **Lifetime-Aware `MTLResidencySet` Retirement (Apple docs, `WinMac #414`):** Retire allocations strictly across **all queues** sharing the set; batch updates via `addAllocations:count:` / `removeAllocations:count:` and **nil strong MetalFX scaler texture properties** after `encodeToCommandBuffer:` (retain explicitly on unretained / Metal 4). Warn against `WinMac #414` `residency-defer.h` single-next-CB latent multi-queue UAF; omitting removal leaked **`+5.64 GiB` / `31+` OOM code 8 in 4h**.
- **Write-Watch Locks & `_untrapped` (`WinMac #371/#188/#345`, `AnyPS5-ARM #256`):** Keep `PAGE_READONLY` restores lock-scoped (`0/2 -> 2/2`, repros even `STRIPES=0`; `#345` likely collateral). `AnyPS5-ARM #256` (merged post-v0.2.44-arm) separates `_untrapped` from `_hostWrites` (`36/36` tests).
- **Retractions & Heap Regression (`BareMetalVI #1085`, `WinMac #465`, `6ba7583`):** Retract `RESIDENCY_SETS=heap` as a workaround (`12/13` stalled). `BUF_HEAP_MB=32` (`#465`) exploded buf heaps `10 -> 86` and residency `2,033 -> 3,642`. `WinMac 6ba7583` "50% working set cliff" is **not documented by Apple** and excluded pending controlled A/B.

### v3.12 Residency UAFs, Metal 4 TLAB Overflow, 16 GB Governor Storm & Apple7 Pager Arena
- **In-Flight Residency UAF & Metal 4 TLAB Fallback (`WinMac #414 6a4422e & #415 3772e67`, merged v0.1.15):** Replacing scaler or private textures while in-flight CBs still reference them triggers GPU residency UAFs; drain removed allocations post-completion via `defer_unresident()`. In Metal 4, `mtl4_pres_push()`/`mtl4_tlab_push()` overflow silently returned offset `0` and clobbered active frame uniforms until allocating a temporary resident fallback buffer (`trap-mtl4-residency-uaf-and-tlab-overflow`).
- **16 GB `GOVERNOR=1` Eviction Storm (`WinMac #524`, base M4 16 GB):** Enabling `GOVERNOR=1` on 16 GB Macs triggers `2.8 s` eviction-storm freezes because `~2.98 GiB` of non-evictable static overhead holds the governor permanently above ceiling; disable (`GOVERNOR=0`) and cap kept mips (`KEPT_MIPS_MB=256`, `trap-16gb-governor-eviction-storm`).
- **Apple7 Pager Arena Motorway Fix (`ZverDVD v0.4.0 e94bf8f/ac97c3c`, M1 Max 32 GB):** `VICTORY_PAGER_ARENA=1 + VICTORY_METAL_RESIDENCY_KEEP=250` slashes page mappings `743 -> 25 ms/5s` and eliminates motorway world-pauses across `5/5` Rush Hour runs (adds `7-9 ms` recording wait; strictly **`>24 GB` Macs only**, `pat-apple7-ablation-pager-recordhigh`).
- **Verified Non-Win (`BareMetalVI #1132`, warm 300s A/B):** Demoting mixed guest-descriptor refusals (`BAREMETAL_GUEST_MIXED=0`, despite `580,360 / 96.5%` of `601,684` refusals in 1200s census) gave zero gain (`24.3/24.2 fps` strict vs `24.3 fps` demote, `6,976` frames); keep strict validation default (`dead-baremetal-guest-mixed-demote`).

### v3.13 Metal 4 Residency Detach, 48 GiB Pool Residency, 18 GB RT Residency & Real D3D12/D3DMetal Heap Limits
- **Metal 4 `useResidencySet:` Detach Fix (`WinMac #546 2b186a6`, merged v0.1.16, refs `#538`):** Dropping 8 redundant Metal 4 `[cb4 useResidencySet:residency]` calls restores `WINMAC_METAL_RESIDENCY_DETACH=1` on 16-24 GB Macs, cutting GPU frame time **`-26.8%`** (`45.1 -> 33.0 ms` on 16 GB M5 Air). Respect Apple's documented contract: detached `requestResidency()` may postpone residency under memory contention, so maintain periodic residency refresh or explicit per-CB binding where contention occurs (`pat-mtl4-residency-detach-and-48g-pool`).
- **48 GiB Pool Residency & Frame Pacing (`BareMetalVI #650/#1082`, merged `0c885ee`):** Enabling the default pool residency set on `>=48 GiB` systems cures sticky `300-540 ms` slow-mode drops (`#650`), while `BAREMETAL_FRAME_PACE_TARGET=16` lifts CPU/GPU overlap by `-4..5 ms` (`33.3 -> 37.5 ms`, `#1082`; `pat-mtl4-residency-detach-and-48g-pool`).
- **18 GB RT Buffer Residency Lifetime (`FDS v0.8.2`, merged):** Keeping hardware ray-tracing GPU buffers resident until active in-flight frames complete prevents 18 GB page-fault crashes during area switches.
- **Real D3D12 / D3DMetal / Apple Silicon Heap & Descriptor Limits (Separate from NVIDIA Windows `0x001ABC0F`):** The Windows NVIDIA `512 MiB` `0x001ABC0F` heap quirk (`larp-more-better #820` / PR `#717`/`#735`) does **NOT** apply on macOS. Enforce the three real Apple/D3D12/D3DMetal ceilings instead:
  1. **Descriptor Heap Caps:** D3D12 Tier 1/2 caps shader-visible CBV/SRV/UAV heaps at **`1,000,000`** descriptors (`vkd3d-proton` `0x80070057`, Mullion `kDescriptorBits`); Apple GPUs allow `1M` textures/stage and `500K` samplers on `Apple9+` vs **`996`** samplers on `Apple7/8`.
  2. **512 MiB Raw `ByteAddressBuffer` View Cap:** D3D12 caps raw `ByteAddressBuffer` views at **`512 MiB`** (`2^27` elements) vs `2 GiB` in D3DMetal; enforce chunking via `WINMAC_RAW_VIEWS_512MIB=1` for strict cross-backend parity.
  3. **D3DMetal Concurrent View-Heap Initialization Race (`WinMac/docs/macos.md`):** D3DMetal's `2.36M`-slot host view-heap initialization takes `30-50 ms` on M5 Pro and races with concurrent submissions, silently dropping shader writes to zero (`62/100` failures). Serializing initialization under the submission lock drops failures to **`0/100`** (`trap-d3dmetal-viewheap-init-race`).

## 7. Falsifiable Microbenchmark & A/B Validation Suite

Execute on target macOS (`15`/`26`/`27`) and record `iogpu.*` sysctls (read-only) in every receipt:
1. **Alias Coherence & `MTL4VisibilityOptionResourceAlias` (15 min):** Map two 64 KiB pages from a 64 MiB slab via `mach_vm_remap` (RW), `mach_make_memory_entry_64` (RO), and scattered VA3; wrap `newBufferWithBytesNoCopy`, verify CPU/Metal coherence (`phys_footprint +128 KiB`), and test `MTL4VisibilityOptionDevice | ResourceAlias` (`0` mismatches).
2. **Sparsely-Faulted `bytesNoCopy` & `MADV_FREE_REUSABLE` (15 min):** Touch 64 MiB of 512 MiB / 2 GiB slabs, sample `mincore()`, `phys_footprint`, `currentAllocatedSize`, and `ioreg` across wrap -> residency -> compute -> drain (`llama.cpp #25937`); verify `MADV_FREE_REUSABLE` on aliased/unwired/`mlock` sub-ranges.
3. **Wired-Collector LWM & `mlock` A/B (15 min, 24 GB):** Sweep `iogpu.wired_limit_mb`, `wired_lwm_mb`, `dynamic_lwm=0`, `disable_wired_collector=1`, and `mlock()` (controlling `>= 5 s` idle wakes per `oMLX #4040`), logging Wire/Unwire counts and `commit -> GPUStart`.
4. **Per-Queue Scratch & PSO Eviction Probe (15 min):** Dispatch `0/1/4/16 KiB` `thread` arrays on 1 vs 2 queues; sample `ioreg` post-drain and after `30 s` wait; measure PSO eviction drops (`release PSO -> library -> drain CB`).
5. **4-Arm Production Residency, Placement & Sparse A/B (30 min):** Warm A/B/B/A comparing (A) baseline, (B) Tier A/B per-CB `useResidencySet:` (`#98`), (C) `MTLHeapTypePlacement` transient aliasing + `Memoryless` + idle `Empty`, (D) `size64` sparse pooled heaps (0/25/100% mapped). Promote only arms beating A/A variance with 0 faults.
