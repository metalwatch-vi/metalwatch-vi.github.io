# Zero-Copy Guest Physical Memory, Residency & UMA Budgets on Darwin Mach VM + Metal 3/4

> **Blueprint `v1.12` · `Playbook v3.13` · `Schema 2.1` (Updated 2026-12-25):** XNU Mach VM, `madvise`, `mlock`, Metal 3/4 semantics are `apple_docs`/`guest_exact` (Apple SDK headers, Metal Feature Set Tables Oct 23, 2026, XNU `osfmk/vm/vm_map.c`, `bsd/kern/kern_mman.c`, `bsd/kern/mach_loader.c`, `mimalloc v3`). Console measurements: `mac_verified` traces (`BareMetalVI #8/#46/#500/#811/#1018/#1023/#1070/#1085/#1097/#1098`, `MacBox #44/#58/#94/#98`, `srt54558 fa67d6d/#46/#66/#91/#94/#115/#158/#164/#176/#254/#278/#285/#286/#295/#312/#338`, `WinMac d217a8a/e405bf2/#25/#28/#156`, `AmericasLauncher #2/v3.0.2 #8`, `ForjaVI #20`, `Mandy-MacOS c94cf03`, `AEMONET 0002`, `larp-macos cca07f5`, `Stefan2142 4b9b494`, `vodka a446760`, `larp #4495`) and `mac_verified_adjacent` (`MoltenVK #2890`, `nxnative #1817/#2507/#2715`, `AnyPS5-ARM #259`, `KosmicKrisp`, `llama.cpp #25937`, `oMLX #4040`, `mullion #596/#600/#601/#613/#623`, `Bloodborne Mac`, `incoai/splash 1.2.0`). Full runtime integration remains `hypothesis` until Section 7 A/B validation.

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

## 4. Cracking the IOGPU Wire Cliff & Two-Tier Residency

### Why `sysctl iogpu.wired_limit_mb` Alone Fails to Move the Sawtooth Cliff

| Sysctl / Mechanism | Scope & Verified Semantics (`apple_docs` / XNU / macOS 15-27) |
|:---|:---|
| `vm.global_user_wire_limit` / `vm.user_wire_limit` | Global user wire cap (`~12.16 GiB` 16 GB, `~18.24 GiB` 24 GB); `user_wire_limit` caps per-map with `RLIMIT_MEMLOCK`. Diagnostics: `vm.page_wire_count` (pages), `vm.add_wire_count_over_global_limit` (`vm_page_wire_limit` NOT XNU sysctl). |
| `iogpu.wired_limit_mb` | System-global **hard OOM ceiling** (`0` = OS heuristic, ~`MTLDevice.recommendedMaxWorkingSetSize`: `~17.76 GiB` 24 GB 26/27, `~16 GiB` 14/15; ~75% 64-128 GB). |
| `iogpu.wired_lwm_mb`, `iogpu.dynamic_lwm`, `iogpu.disable_wired_collector` | System-global **IOGPU wired-collector LWM** (`mac_verified_adjacent`: UE5 Mac, MLX `#669`, `vllm-metal`, `mistral.rs #1348`). Raising `wired_limit_mb` alone leaves `dynamic_lwm=1` active, evicting GPU memory when wired bytes + compressor pressure cross LWM (re-wire storms). Never require `sudo sysctl`; A/B only (Test 7.3). |
| **macOS 26 Panic (`KK_WORKAROUND_20`)** | Resident bytes **`> recommendedMaxWorkingSetSize`** on **macOS 26** panic (`IOGPUGroupMemory`, fixed 27). Cap to **`<= 95% recommendedMaxWorkingSetSize`** on 26 (`mac_verified_adjacent`, `KosmicKrisp`). |
| **Idle Wake (`oMLX #4040`)** | M1 Max 64 GB / 27.2: `>= 5 s` GPU idle caused `218-256 ms` first-submit stalls (`11-19 ms` default), cured by keep-alives. Control submit cadence; pair `commit -> kernelStartTime` with Wire/Unwire counts. |

### Reconciling Primary Residency Evidence

| Evidence (Chip / RAM / OS) | Measured Behavior | Root Cause & Takeaway |
|:---|:---|:---|
| **`MoltenVK #2890`** (`mac_verified_adjacent`, M4 Pro 24 GB, 27.0.1) | Queue set at 11.6 GiB sawtoothed `13.68 -> 6.5 GiB` / 300-400 ms (`521,385` Wire / `549,067` Unwire in 8.9 s, p90 `234.6 ms`, `8.8 -> 2.3 FPS`); per-encoder cut wires to `303` (p90 `21.0 ms`). | Queue residency forces IOGPU to wire everything per submit, hitting wired-collector LWM (`~13.68 GiB`). |
| **`nxnative #2715`** (`mac_verified_adjacent`, M4 16 GB, 27.2) | Queue set hit `prepare_memory_slow` `10/20` boots (`53k-93k` wires/s, `23-36 FPS`); per-CB `useResidencySet:` dropped slow starts to `0/20` (`54-56 FPS`, `~0.03 ms/f`). | Per-CB `useResidencySet:` fixes queue slow-mode bug across M2/M4/M5. |
| **`BareMetalVI #811/#1085`** (`mac_verified`, M1 Max 32 GB, M4 Pro 24 GB) | `#811`: `RESIDENCY_SETS=heap` bimodal (`5/10` slow @ `760 MHz` vs `0/40` `=1`). `#1085` (2nd M4 Pro): `RESIDENCY_SETS=heap` failed `12/13` on CPU-held value-wait stalls (`~0.7 s/CB`). | Avoid tiny sets; `#1085` is a CPU-held value-wait stall, not a residency-set bug. |
| **`MacBox GDK #58/#94`** (`mac_verified`, M4 Pro 24 GB) | Per-CB residency gave **null A/B** at `~17.1 GiB` `IOAccelerator Alloc` (`5.6 GB` live tex+RTs; `260-390 ms` pre-`kernelStartTime` stalls). Standalone `MTLTexture`s regressed `15.2 -> 9.0 FPS` vs 32 MiB `MTLHeap`s. | Residency scope can't cure oversubscription > `wired_lwm`; standalone textures multiply `IOGPUResource`s (`O(N_textures)` vs `O(N_heaps)`). |
| **`0xjohnnydev #98`** (`mac_verified`, M4 Pro 24 GB) | Moving transient wraps + standalone textures into a **2nd small `MTLResidencySet`** stopped per-frame main heap re-commits. | `[mainSet commit]` every frame enters IOKit to rebuild the heap table. |
| **`WinMac d217a8a` & `AmericasLauncher #2`** (`mac_verified`, M4 16 GB, M3 Pro 18 GB, M4 Pro 48 GB) | M4 16 GB `NoCopy`: unwired re-wire `100-140 ms` vs `5.3 ms` `MTLResidencySet`; detached set cuts `>100 ms` frames `140 -> 18` (`21.3 -> 25.2 FPS`); `32 MiB` pager + GPU-only mips + `250 ms` keepalive cuts wired `13.2 -> 11.1 GiB` (`+1.5 FPS`); `4 MiB` striped watch locks cut guard waits `43.4 -> 10.7 ms`; `>=48 GB` `vm.global_user_wire_limit=64 GiB` stops `FAILED To Free` (`0/7` slow). `AmericasLauncher #2` (`MACBOX_TARGETS_IN_TITLE=0`): `24,377` clean frames on 18 GB M3 Pro (`+1-1.5 GiB`). | Detached residency sets + decommittable pager + `250 ms` keepalive stop re-wire storms; `MACBOX_TARGETS_IN_TITLE=0` clears 18 GB `BIF0` faults. |

### Two-Tier Per-CB Residency & Teardown Contract (16-64+ GB)
- **`MTLResidencySet` exact contract & 32 MiB Lazy-Chunking Wedge (`srt54558 #115/#94/#164/#278/#285`, `BareMetalVI #1070`, `Mandy-MacOS c94cf03`):** Detached `requestResidency()` is a best-effort hint (drops after `~2 s`, `#115`), and `MTL_SHADER_VALIDATION=1` zerofills unattached sets (`#164`). Unsynchronized eviction causes `IOGPUGroupMemory` panics (`#1070`, `c94cf03`); enforce the **4-step safe teardown** (`72 min / 0 faults` M5 Pro 24 GB): **(1) stop encoding -> (2) wait GPU -> (3) `removeAllocation` on BOTH `parentTexture` AND typed views + `commit` -> (4) release**.
  - **CRITICAL TRAP (`srt54558 4c0c59c`, `#278/#254/#286/#295`):** 32 MiB lazy physical-heap chunking triggered `~30-32.8 s` GPU submit stalls (`gpu_errors=0`; M3 Max 100% IOAccelerator wedge until reboot) across M3/M4/M5 Max (stopgap `MACBOX_METAL_PHYS_CHUNK_MB=0` in `#285`). Root gap: `MacBox pages.rs` `cover_inner` exposed lazy 32 MiB sections before residency promotion (`#295` fixed `cover_inner`; compare `WinMac metal/pages.rs:188` `Named::expose -> resident_now`). **Stage residency before publishing reachable table pages**; use `larp #4495` `wcslots` (`768 B` sub-allocation in contiguous `4 MiB` shared buffers) + `CardTilesFixed` immovable RT/positions heaps instead of chunking large physical heaps.
1. **Detach world/heap sets from `MTLCommandQueue`:** Keep queue residency only for `CAMetalLayer.residencySet` on `MTL4CommandQueue` (`>100 ms` frames `140 -> 18`).
2. **Split Static Heaps vs Transient Wraps (`0xjohnnydev #98`):** **Tier A (4-12 static sets, `<= 32` total/CB)** for `32-64 MiB` texture heaps + `64-256 MiB` slabs (`32 MiB` pager + `250 ms` keepalive on 16 GB); **Tier B (1 small transient set)** for short-lived wraps/RTs.
3. **Separate counters, `SHAPE_TABLE` padding & `behind_copies` (`WinMac e405bf2`, `vodka a446760`):** Zero the 4 stack padding words in `SHAPE_TABLE` keys (`2.36M -> 96.9k` shapes / 10 min); preserve `behind_copies` retirement + `MOST_PENDING_CLOSES=64` (`vodka a446760`, never bypass `MTLSharedEvent` epochs with out-of-band `execute_own`).
4. **Negative Result (`Stefan2142 4b9b494`, 94-min run):** Per-frame cleanup caps (`REAP_MAX`/`EVICT_MAX`) bound **object count, not time** (`55/366` long frames `>10.5 ms`, up to `48.1 ms`; `2,000` releases took `30-36 ms`). Bound cleanup by wall-clock time budget.

## 5. Cutting Live Resident Bytes: Heaps, Aliasing, Sparse, Scratch & PSOs

### 5.1 Breaking the `5.6 GB` Texture & RT Wall (`MTLHeapTypePlacement`, Aliasing & Texture Caps)
- **Single-pass -> `MTLStorageModeMemoryless`:** Depth/stencil, MSAA resolve, tile-consumed G-buffers use **0 bytes DRAM** (`tbdr-pass-fusion.md`).
- **Segregate GPU-written RTs/UAVs outside shared `MTLHeap`s (`srt54558 #176`, `1666f8c`):** `MTLHeap` sub-allocations default to untracked hazards; keeping GPU-written RTs/UAVs outside shared heaps (`MACBOX_METAL_WRITABLE_TEX_HEAPS=0`) eliminates stale-write LUT NaNs at neutral FPS (`~23.7 FPS` M4 Pro) while keeping read-only streamed textures in `32 MiB` heaps.
- **Cross-pass transient aliasing (`WinMac d217a8a` `-1.0 GiB`):** Pack non-overlapping `[first_pass, last_pass]` lifetimes in `32-64 MiB` `MTLHeapTypePlacement` heaps (`MTLFence` on Metal 3 / `MTL4VisibilityOptionResourceAlias | MTL4VisibilityOptionDevice` on Metal 4), and disable 2x Retina backing `< 48 GB`.
- **2 MiB Windowed Pool Views (`BareMetalVI #1023`):** On M2 Pro 16 GB, **2 MiB windowed pool views** dropped peak `11.76-11.82 -> 9.36 GiB` (pool `7.75 -> 2.3 GB` vs `3.6 GB @ 16 MB` / `5.0 GB @ 64 MB`). Reading `1 MB` of a `2 GB` `bytesNoCopy` buffer still wires the **full `2.15 GB`**.
- **Texture caps, Mullion Metal 4 scratch & UMA kept-mip scaling (`Mullion #596/#600/#601`, `WinMac #25/#28`):** `MAX_TEX_DIM` cuts `-1.65 GiB` on 16 GB (`#1018`); watch `19,722` single-mip linear textures (`#500`). **`dttdrv/mullion #596/#600/#601`**: allocate stats heaps on demand (`4 GiB -> <=128 KiB`) and reuse immediate Metal 4 CB + residency on GPU completion signal (`d3d12_copy_memory` `4.2 MB -> <=32 KiB`). Scale kept-mip cap `< min(recommendedMaxWorkingSetSize, vm.global_user_wire_limit)`: `larp-macos cca07f5` (`512 -> 4,096 MiB` 128 GB: `-18%` re-reads, p99 `55-58 -> 52-54 ms`) and **`WinMac #25`** (`WINMAC_KEPT_MIPS_MB=16384` avoids `1,454 MiB` re-reads / 600f on 128 GB M4 Max). On 16 GB (`WinMac #28` M2 Pro: `5.26 GiB` wraps leave governor `1-42 MiB`), keep `512 MiB` + `1280x720` + `RETINA=0` (`12.1 -> 11.4 GiB`, `114 -> 78 ms` GPU).
- **Lossless vs Lossy (`apple_docs`):** `Lossless` cuts bandwidth (`Apple 10+` keeps lossless with `shaderWrite`). Only `MTLTextureCompressionTypeLossy` (`Apple 8+`, `Private`, non-BC) reduces wired RAM.
- **5-Step Idle `MTLHeap` Reclamation (`srt54558 b380877`, `llama.cpp #25937`):** Wait `MTLSharedEvent` -> `removeAllocation` + `commit` -> drain `>= 1` GPU CB -> `setPurgeableState:Empty` -> `NonVolatile` + re-add before reuse.

### 5.2 Metal 4 Placement Sparse (`MTLSparsePageSize.size64`) & Serialized Tile Remaps
- **Support (`apple_docs`, Metal Feature Set Tables Oct 2026):** Metal 3 (`macOS 15`): `MTLHeapTypeSparse` + `MTLResourceStateCommandEncoder` (textures only). Metal 4 (`macOS 26.0+`, `supportsPlacementSparse` `26.4+`): Placement Sparse Textures & Buffers (`placementSparsePageSize`) backed by `MTLHeapTypePlacement`, mapped via `MTL4CommandQueue.updateTextureMappings:` / `updateBufferMappings:`, synced to `MTLStageResourceState` (`Apple 8+` and **all `Apple 7` Macs** if `supportsPlacementSparse == true`, Note 9).
- **64 KiB Tiles, `AEMONET 0002` & `LARP_ALIAS_TILED=0` Ban (`vodka a446760`):** Use **`MTLSparsePageSize.size64`** (`Private`, `32-64 MiB` heaps) for bounded-churn streamed textures (`incoai/splash 1.2.0`), **NEVER for transient RT/depth alias pools** (`LARP_ALIAS_TILED=0` disables TBDR compression and breaks depth constraints). For Metal 4 sparse daemons, serialize overlapping `MTL4CommandQueue` tile mappings (drop `KICK_AGAIN`, `KICK_PATIENCE_MS 50->10 ms`, `TILES_SESSION_LOCK`, `Run::Zeros` first): `84.2% -> 0.0%` flicker, `810x` fewer `50-90 ms` remaps.

### 5.3 Invisible Per-`MTLCommandQueue` AGX Scratch Explosion (`BareMetalVI #8/#1023`)
- **Bit-exact TG-size scaling (`mac_verified`, M2 16 GB, `BareMetalVI #1023`):** Hidden `IOAccelerator` private scratch (`currentAllocatedSize=0`) allocates in full even for 32-thread dispatches and scales strictly with **`maxTotalThreadsPerThreadgroup`**: **`32 -> 920 MiB`**, **`64 -> 960 MiB`**, **`256 -> 1,224 MiB`**, **`1,024 -> 2,259 MiB`** (`2` queues @ `1,024` = **`4,468 MiB`**; `+2.4/+4.8/+7.4 GB` for 1/2/3 queues on M2 Pro 27). **Zero public Metal 3.2/4 API cap exists.** Consolidating onto **1 `MTLCommandQueue`** removed the `~5 GB` jump (18.9 min on 16 GB M2 Pro).
- **Mitigations:** Keep **ONE shared `MTLCommandQueue`/`MTL4CommandQueue`**, tighten **`maxTotalThreadsPerThreadgroup`** on spilling PSOs, set **`maxCallStackDepth=1`** where applicable, flag dynamic `thread` arrays `> 256 B/thread`, and on `Apple 7/8` bind a dummy 16 B `[[threadgroup(0)]]` param (`KK_WORKAROUND_19`).

### 5.4 Verified 16 GB vs `>=24 GB` Staging Kit (`srt54558 fa67d6d/#66/#91`), Streaming & PSO Hygiene
- **RAM-Tiered Chunked Staging (`mac_verified`):** On `<=18 GB`, keep `BUF_HEAP_BYTES=8 MiB`, `SPLIT_WRAPS_MB=32`, `TIGHT_HEAPS=1` (`<=512 KiB` in `2 MiB` heaps), `DEPTH_TWIN_POOL` drain, `ir_cache <= 64`, `<= 4` workers (`~23 min @ ~10 FPS` M1 Pro 16 GB). **16 GB M1 Pro RT-ON Recipe (`AmericasLauncher v3.0.2 #8`):** `MACBOX_STREAM_BUDGET_MB=2200` + `MACBOX_METAL_LAZY_CPU_WRAPS=0` runs `srt54558` with RT ON at `~10.5 GB` GPU (`0` OOM/faults). On `>=24 GB`, `srt54558 #66/#91` (`BUF_HEAP_BYTES=64 MiB` + `12` detile workers + bucket-aware `16 MiB` staging chunks + `>=24 GiB` warm pool) cuts `res_commit -67%`, `detile -41%`, `upload_ms -36%`, and speeds burst detile **~6x** (`-38.5%` `>150 ms` hitches).
- **Bounded Streaming & PSO Traps:** Cap DirectStorage staging (`SCRATCH_KEPT`: `128 -> 32 MiB`) with `F_NOCACHE`; use `NSDataReadingMappedAlways` on USB APFS (`19.0 -> 12.2 GB`, `nxnative #1817`), filter fragment-less PSOs (`MacBox #44`), use 1 `MTL4Compiler` per device (`KK_WORKAROUND_11`), and wrap PSO compile/teardown in `@autoreleasepool` (`617 MiB/86 s` leak without).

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
