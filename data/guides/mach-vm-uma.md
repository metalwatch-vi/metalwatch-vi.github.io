# Zero-Copy Guest Physical Memory, Residency & UMA Budgets on Darwin Mach VM + Metal 3/4

> **Blueprint `v1.1` · `Playbook v3.2` · `Schema 2.1` (Audited 2026-12-09):** XNU Mach VM, `madvise`, `mlock`, Metal 3/4 semantics are `apple_docs`/`guest_exact` (Apple SDK docs, Metal Feature Set Tables Oct 2026, XNU `osfmk/vm/vm_map.c`, `bsd/kern/kern_mman.c`, `bsd/kern/mach_loader.c`, `mimalloc v3` `src/prim/unix/prim.c`). Console measurements: `mac_verified` Apple Silicon traces (`BareMetalVI #8/#46/#811`, `MacBox GDK #44/#58/#94/#98`, `srt54558/macbox-gdk`, `AmericasLauncher v2.0.16`, `ForjaVI bf40868d8`) and `mac_verified_adjacent` (`MoltenVK #2890`, `nxnative #1817/#2507/#2715`, `MacNativeGames`, `KosmicKrisp`, `llama.cpp #25937`, `oMLX #4040`, `Bloodborne Mac`, `AetherPS4`, `BetterXen #879/#880`, `incoai/splash 1.2.0`). Combining all stages into one zero-trap Xbox Series X|S (`1.0.2.1`) runtime and closed-source AGX retention rules remain `hypothesis` until Section 7 A/B validation.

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
2. **Never wrap monolithic `1-8 GiB` sparse slabs in `newBufferWithBytesNoCopy`:** Metal residency is whole-`MTLAllocation` (no sub-range `MTLBuffer` residency). Per XNU `IOGeneralMemoryDescriptor::wireVirtual()` / `vm_map_wire_nested()`, making huge sparse `bytesNoCopy` buffers resident risks zero-filling/wiring their full virtual length (`hypothesis`, Test 7.2).
3. Allocate **`64-256 MiB` canonical anonymous RW slabs** (`2 MiB`-aligned, `VM_PROT_READ | VM_PROT_WRITE`, **never `VM_PROT_EXECUTE`**, **never `VM_FLAGS_PURGABLE`** on GPU slabs) via `mach_vm_allocate`, served by an in-process 64 KiB / 2 MiB buddy allocator (zero Mach syscalls on hot path).
4. **Domain-partition slabs (`mac_verified`):** Keep CPU-only, texture-upload (copied to private `MTLHeap`s), audio, and guest code pools in separate slabs **never wrapped or added to GPU raw-pointer `MTLResidencySet`s** (saves `2-5 GB` wired RAM). Lazily wrap/attach only when bound by a live GPU buffer.

### Stage 2: Aperture Reservation, Scatter Coalescing & `vm_map_entry`

Reserve guest VA apertures via `mach_vm_map(..., MACH_PORT_NULL, 0, FALSE, VM_PROT_NONE, VM_PROT_NONE, VM_INHERIT_NONE)` (`mask = 0xffff`, 64 KiB aligned). Verify ownership before `VM_FLAGS_FIXED | VM_FLAGS_OVERWRITE` (`VM_FLAGS_FIXED` is `0`, so `OVERWRITE` silently replaces existing maps).

**Parameter trap (`<mach/mach_vm.h>`):** `mach_vm_remap` `cur_protection`/`max_protection` are **OUT pointers** (`vm_prot_t *`); `mach_vm_map` are **IN values** (`vm_prot_t`). Pick ONE path/view (never `mach_make_memory_entry_64` then `mach_vm_remap` on the same source VA):
- **Path A (`mach_vm_remap` RW alias):** When alias protection matches RW slab. Verified (`mac_verified_adjacent`, `AetherPS4`): `VM_FLAGS_FIXED | VM_FLAGS_OVERWRITE` (`copy = FALSE`) atomically replaces slot while leaving canonical slab intact after alias overwrite/unmap.
- **Path B (`mach_make_memory_entry_64` + `mach_vm_map` RO alias / cross-process host):** Anchor RW slab once via `mach_make_memory_entry_64(..., VM_PROT_READ | VM_PROT_WRITE, &entry, MACH_PORT_NULL)` (no `MAP_MEM_VM_COPY`). Project guest RO views via `mach_vm_map(..., entry, offset, FALSE, VM_PROT_READ, VM_PROT_READ, VM_INHERIT_NONE)` while keeping canonical VA RW for Metal (`mac_verified_adjacent`, `Bloodborne Mac`).

```c
// Path A: Coalesced RW alias inside the same task (zero physical duplication)
kern_return_t map_phys_run_rw(mach_vm_address_t slab_base_va, uint32_t first_64k,
                              uint32_t num_64k, mach_vm_address_t guest_va) {
    mach_vm_address_t dst = guest_va;
    mach_vm_address_t src = slab_base_va + ((mach_vm_address_t)first_64k << 16);
    mach_vm_size_t    len = (mach_vm_size_t)num_64k << 16;
    vm_prot_t cur_out = VM_PROT_NONE, max_out = VM_PROT_NONE;
    return mach_vm_remap(mach_task_self(), &dst, len, 0,
                         VM_FLAGS_FIXED | VM_FLAGS_OVERWRITE, mach_task_self(),
                         src, FALSE, &cur_out, &max_out, VM_INHERIT_NONE);
}

// Path B: Atomic per-alias RO/RW projection via named memory entry
kern_return_t map_phys_run_entry(mach_port_t mem_entry, uint32_t first_64k,
                                 uint32_t num_64k, mach_vm_address_t guest_va,
                                 vm_prot_t cur_prot, vm_prot_t max_prot) {
    mach_vm_address_t dst = guest_va;
    memory_object_offset_t off = (memory_object_offset_t)first_64k << 16;
    mach_vm_size_t len = (mach_vm_size_t)num_64k << 16;
    return mach_vm_map(mach_task_self(), &dst, len, 0,
                       VM_FLAGS_FIXED | VM_FLAGS_OVERWRITE, mem_entry, off,
                       FALSE, cur_prot, max_prot, VM_INHERIT_NONE);
}
```

**Avoiding XNU `vm_map_entry` Explosion (`apple_docs` + `mac_verified`):**
- In XNU (`osfmk/vm/vm_map.c`), `vm_map_simplify_entry()` coalesces adjacent entries ONLY for same `vm_object`, contiguous offsets, identical protections. Scattered 64 KiB `mach_vm_remap` aliases never coalesce and contend on `vm_map_lock` (`mach_vm_inherit` doesn't create a compacting submap).
- At `~50,000` entries, lock-hold/page-walk regressed `5 ms -> 309 ms` and loads `60-86 ms -> 584 ms` (`MacBox GDK #58`, `nxnative #2507`).
- **Mitigations:** (1) **Coalesce contiguous runs** (2 MiB `MEM_LARGE_PAGES` -> `32x` fewer entries); validate full scatter list up front, restoring prior views/`PROT_NONE` on failure. (2) **Compact dead aliases immediately** (`MacBox #58` held loads at `60-86 ms`); alarm at **`8,000`** `task_vm_info.region_count` (`mach_vm_region_recurse` off-frame). (3) **Keep GPU-only scatter off `vm_map`:** route tiled textures to Placement Sparse (5.2), GPU-only scattered buffers to GPU 64 KiB page tables.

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
2. **Zero multi-buffer aliasing (`mac_verified_adjacent`, `reims-vgpu Q51`):** One `MTLBuffer`/slab; resolve VAs via GPU page table (`guest_va >> 16 -> (slab_id, offset)`) using `slabBuf.gpuAddress + phys_offset` (`BareMetalVI #46`).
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
- **Host/Wine Allocator (`mac_verified`, `srt54558/macbox-gdk` `84d59a6`/`f0118a9` + `mimalloc` `prim.c`):** Pin **`mimalloc v3`** (`MADV_FREE_REUSABLE` in `_mi_prim_decommit`) + `MIMALLOC_PURGE_DELAY=0`, `MIMALLOC_PURGE_DECOMMITS=1`, `MIMALLOC_ARENA_EAGER_COMMIT=0` as a unit, stopping `128 MiB` Wine arenas from sitting dirty until XNU swaps them into multi-GB `Untagged` RAM.
- **GPU Slab Teardown & Unwire Drain (`mac_verified_adjacent`, `llama.cpp #25937`):**
  1. Sub-slab 64 KiB frees: restore `PROT_NONE` on aliases, return PFNs to free-list.
  2. Whole-slab (`live_pages == 0`): wait `MTLSharedEvent` -> `[rset removeAllocation:slabBuf]; [rset commit];` -> **drain `>= 1` GPU CB** (`endResidency`/removal drops `currentAllocatedSize` immediately, **but IOGPU won't unwire pages until `>= 1` GPU CB runs**) -> release `slabBuf` -> `mach_port_deallocate(mem_entry)` (Path B) -> `mach_vm_deallocate(base_va, size)`.
  3. **Locking (`nxnative #2715`, `BetterXen #880`):** Never call residency commits, `mlock`, or GPU waits under mapping/remap locks.
- **`mlock()` Policy (`apple_docs` + `mac_verified` + `mac_verified_adjacent`):**
  - Per XNU (`osfmk/vm/vm_map.c:add_wire_counts()`, `vm_resident.c:vm_page_wire()`), `mlock()` + `IOGPU` doesn't double-count `vm_page_wire_count` (`0->1` increments global wire; `1->2` doesn't), **but** `mlock()` charges `vm.global_user_wire_limit`/`vm.user_wire_limit` (`RLIMIT_MEMLOCK`), pins idle pages out of reclaimable pools (raising compressor pressure, lowering `iogpu.dynamic_lwm`), and keeps pages wired after IOGPU releases (without stopping UAT remap churn).
  - **Rule 1 (Mandatory):** Pre-`mlock()` **file-backed** guest maps *outside* `xmem`/remap locks to prevent unkillable (`?E`) APFS-vs-IOGPU deadlocks (`nxnative #2715`, `BetterXen #879/#880`).
  - **Rule 2 (Anonymous):** Do **NOT** wholesale-`mlock()` anonymous slabs on 16-24 GB Macs. If 24+ GB runtimes selectively pin hot RAM (`srt54558/macbox-gdk` `332cf60`), cap at `min(hw.memsize - 4 GiB, vm.global_user_wire_limit - 2 GiB)` (~16.2 GiB on 24 GB; `vm.global_user_wire_limit` `~18.24 GiB`). **Never** exceed wire headroom on 16 GB (`~12.16 GiB`).

## 3. Alignment, 4 KiB Sub-Pages, 4 GiB Offsets & Uninstrumented Writes

| Constraint | Apple Silicon / Darwin Reality | Failure Mode | Required Rule |
|:---|:---|:---|:---|
| **VM page size** | `16,384 B` ARM64; `XMem*` `64 KiB` (4:1) | `KERN_INVALID_ARGUMENT` / sibling clobber | Validate 16 KiB alignment and `count * size` overflow before Mach calls. |
| **4 KiB sub-pages** | 1 PTE/16 KiB page; **macOS 26.5+** adds `posix_spawnattr_set_4k_page_size_np` (`_POSIX_SPAWN_FORCE_4K_PAGES`, `bsd/kern/mach_loader.c`) | Mixed RO/RW in 16 KiB faults/corrupts sibling 12 KiB; **AMFI `SIGKILL`s ad-hoc builds** with restricted entitlements | Gate `posix_spawnattr_set_4k_page_size_np` (`POSIX_SPAWN_SETEXEC`) on 26.5+ + provisioned **`com.apple.developer.cross-architecture-support`** (or `-unmanaged`). On 15/ad-hoc: native map if 4 sub-pages agree + 4 KiB shadow perm table & fault emulation on splits. Rosetta 2 (26.4-26.5): align `MTLHeap` to 16 KiB (`KK_WORKAROUND_8`). |
| **`4 GiB` offsets** | `device.maxBufferLength`, `NSUInteger` offsets, `gpuAddress` are 64-bit (`apple_docs`). 32-bit caps: `MTLDrawIndexedPrimitivesIndirectArguments.indexStart` (`uint32_t`)/`baseVertex` (`int32_t`), DXIL 32-bit offsets, `Apple 7/8` `4 GB`/draw mesh payload, driver clamp (`Bloodborne` M4 Max truncated `4 GiB+x` on indexed/indirect draws) | Silent `4 GiB` wraparound or OOB garbage on Metal 4 16-bit index buffers (`KK_WORKAROUND_13`) | `64-256 MiB` canonical slabs eliminate `>= 4 GiB` intra-buffer offset risk while keeping 64-bit `gpuAddress` across slabs. Pad/validate 16-bit index buffers on Metal 4 (`KK_WORKAROUND_13`). |
| **`vm_map_entry`** | Single `vm_map_lock`; scattered aliases never coalesce | `5 -> 309 ms` walks at `~50k` entries (`MacBox #58`, `nxnative #2507`) | Alarm at `8,000` entries; coalesce runs; compact dead aliases; keep GPU scatter off `vm_map`. |
| **Residency cap** | Hard cap **`<= 32`** `MTLResidencySet` per CB/queue (`Apple 7-11`) | API validation failure / assert | 4-12 coarse static sets + 1 tiny transient set per CB. |

### Zero-Trap Dirty Tracking for Uninstrumented CPU Writes

Seqlocks/gen counters track instrumented writes (DirectStorage, `CopyPageMappingsX`), **not** uninstrumented Rosetta 2 / AOT stores into texture-conversion caches.
- **Dead end (`apple_docs`, XNU `osfmk/vm/vm_user.c`):** `mach_vm_page_range_query` (`VM_PAGE_QUERY_PAGE_DIRTY`) reads cumulative `vmp_dirty`/`pmap_is_modified()`. **User space CANNOT clear pmap dirty bits**, so pages stay dirty forever. Use `mach_vm_page_range_query`/`mach_vm_region` only off-frame (check `returned_address <= requested_address`, dealloc returned object port).
- **Tiered Strategy (`mac_verified_adjacent` + `hypothesis`):**
  1. **Native ARM64 AOT:** 2-instruction inline mark (`lsr x_tmp, x_guest_addr, #16; strb wzr, [x_dirty_base, x_tmp]` into `1=clean/0=dirty` byte table) on GPU-watched writes -> zero `SIGSEGV`, `mprotect`, TLB shootdowns, or `vm_map_entry` splits.
  2. **Rosetta 2 / x86_64:** **"Single-fault/frame + deferred batch re-arm at GPU submit"** (`MacBox #19/#26/#58`): first write faults `RO -> RW`, sets atomic dirty bit (`< 5 us`); at GPU submit, batch `mprotect(PROT_READ)` across writable alias VAs only for dirtied pages still bound to GPU texture caches.
  3. **Hot-page promotion (`hypothesis`, Test 7.1):** If a 64 KiB page faults `>= 3` consecutive frames, promote to content hashing ONLY below bandwidth breakeven (`scan + sync < touched_pages * fault_cost + rearm`): `<= 16 MiB` CPU NEON/CRC32 (`~15-25 GB/s` P-core; hundreds of MiB stalls `200-350 ms`) or `<= 32-128 MiB` GPU-compute hashing (`120-546 GB/s` SKU-dependent), with explicit collision/race policy for regenerable caches.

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
| **`MoltenVK #2890`** (`mac_verified_adjacent`, M4 Pro 24 GB, 27.0.1) | Queue set at 11.6 GiB sawtoothed `13.68 -> 6.5 GiB` / 300-400 ms (`521,385` Wire / `549,067` Unwire in 8.9 s, p90 `234.6 ms`, `8.8 -> 2.3 FPS`); `wired_limit_mb` didn't move cliff. Per-encoder cut wires to `303` (p90 `21.0 ms`). | Queue residency forces IOGPU to wire everything per submit, hitting wired-collector LWM (`~13.68 GiB` on that build; calibrate locally). |
| **`nxnative #2715`** (`mac_verified_adjacent`, M4 16 GB, 27.2) | Queue set hit `prepare_memory_slow` on `10/20` boots (`53k-93k` wires/s, `23-36 FPS`); per-CB `useResidencySet:` dropped slow starts to `0/20` (`54-56 FPS`, `~0.03 ms/frame`). | Per-CB `useResidencySet:` fixes queue slow-mode bug across M2/M4/M5. |
| **`BareMetalVI #811`** (`mac_verified`, M1 Max 32 GB) | `RESIDENCY_SETS=heap` bimodal (`5/10` slow @ `760 MHz` vs `0/40` slow with `=1`). | Partitioning alters IOGPU scheduler & DVFS clocks; avoid tiny sets. |
| **`MacBox GDK #58/#94`** (`mac_verified`, M4 Pro 24 GB) | Per-CB residency gave **null A/B** at `~17.1 GiB` `IOAccelerator Alloc system memory` (`5.6 GB` live textures+RTs; `260-390 ms` pre-`kernelStartTime` stalls). Standalone `MTLTexture`s regressed **`15.2 -> 9.0 FPS`** vs 32 MiB `MTLHeap`s. | Residency scope can't cure oversubscription > `wired_lwm`; standalone textures multiply `IOGPUResource`s, UAT walks, residency entries (`O(N_textures)` vs `O(N_heaps)`). |
| **`0xjohnnydev/macbox-gdk #98`** (`mac_verified`, M4 Pro 24 GB) | Moving transient wraps + standalone textures into a **2nd small `MTLResidencySet`** stopped per-frame main heap re-commits, curing M4 Pro stutters. | Calling `[mainSet commit]` every frame enters IOKit to validate/rebuild heap table. |

### Two-Tier Per-CB Residency Policy (16-64+ GB)
1. **Detach world/heap sets from `MTLCommandQueue`:** Keep queue residency only for `CAMetalLayer.residencySet` on `MTL4CommandQueue`.
2. **Split Static Heaps vs Transient Wraps (`0xjohnnydev #98`):**
   - **Tier A (4-12 static sets, `<= 32` total/CB):** Persistent `32-64 MiB` texture heaps + active `64-256 MiB` slabs; mutate/`commit()` only on streaming/eviction, pre-warm off submit lock.
   - **Tier B (1 small transient set):** Short-lived wraps, staging rings, unavoidable standalone textures (RTs/depth/swapchain). Keep world textures in `32-64 MiB` heaps so Tier B stays tiny (avoiding `#94` `dead-dedicated-tex-vs-heap` `15.2 -> 9.0 FPS` cliff).
3. **Separate counters:** Log unique backing bytes, union of in-flight CB sets, `phys_footprint`, `currentAllocatedSize`, and `IOAccelerator` (`"Alloc system memory"`, `"In use system memory"`, `"In use system memory (driver)"`) separately (`Bloodborne Mac`: 4 GiB aliased `bytesNoCopy` adds 4 GiB to `currentAllocatedSize`, `phys_footprint` stays flat).

## 5. Cutting Live Resident Bytes: Heaps, Aliasing, Sparse, Scratch & PSOs

### 5.1 Breaking the `5.6 GB` Texture & RT Wall (`MTLHeapTypePlacement` & Eviction)
- **Single-pass -> `MTLStorageModeMemoryless`:** Depth/stencil, MSAA resolve, tile-consumed G-buffers use **0 bytes DRAM** (`tbdr-pass-fusion.md`).
- **Cross-pass transient RTs, shadows & scratch -> `MTLHeapTypePlacement` aliasing (`apple_docs`):**
  - Query `heapTextureSizeAndAlignWithDescriptor:` / `heapBufferSizeAndAlignWithLength:options:`.
  - Pack non-overlapping lifetimes `[first_pass, last_pass]` (including frames-in-flight) at explicit offsets in `32-64 MiB` `MTLHeapTypePlacement` heaps (`newTextureWithDescriptor:offset:`/`newBufferWithLength:options:offset:`).
  - Sync aliased handoffs via `MTLFence` (`Fragment -> Vertex/Fragment`, TBDR overlaps Pass N+1 vertex with Pass N fragment) on Metal 3, or **`MTL4VisibilityOptionResourceAlias | MTL4VisibilityOptionDevice`** on Metal 4; clear/overwrite aliased content (automatic heaps: `[res makeAliasable]`).
  - Measure frame-graph peak delta. On `< 48 GB`, disable 2x Retina backing and render 3D at `720p-1080p` + MetalFX (4x fewer RT pixels).
- **Lossless vs Lossy (`apple_docs`):** **`MTLTextureCompressionTypeLossless` doesn't reduce wired RAM** (metadata can slightly increase footprint); cuts DRAM bandwidth/SLC pressure only (off on `Apple 7-9` for `shaderWrite`, `pixelFormatView`, `shaderAtomic`, or linear buffer-backed textures; `Apple 10/11` M5/M6 keeps lossless with `shaderWrite` via Universal Texture Compression). Only **`MTLTextureCompressionTypeLossy`** (`Apple 8+` M2+, `Private`, non-BC) reduces wired RAM.
- **Idle Heap & `gpu_written` Eviction (`mac_verified`, `srt54558/macbox-gdk` `b380877` + `llama.cpp #25937`):** Evict `gpu_written` non-targets when `live_slots == 0` after aging (`300/600` frames). **5-Step Idle `MTLHeap` Reclamation** (`setPurgeableState:Volatile` on resident heap reclaims **0 bytes**):
  1. Wait on `MTLSharedEvent` for all in-flight CBs referencing heap.
  2. `[rset removeAllocation:heap]; [rset commit];` (`endResidency` if requested).
  3. **Drain `>= 1` GPU CB** so IOGPU unwires heap (`llama.cpp #25937`).
  4. `[heap setPurgeableState:MTLPurgeableStateEmpty]` when `live_slots == 0` (`Volatile` only for reusable caches; affects **entire** heap).
  5. Before reuse: `[heap setPurgeableState:MTLPurgeableStateNonVolatile]`, check prior state == `MTLPurgeableStateEmpty` (rebuild if purged), re-add to `rset`.

### 5.2 Metal 4 Placement Sparse (`MTLSparsePageSize.size64`) for Console Tiled Resources
- **Support (`apple_docs`, Metal Feature Set Tables Oct 2026):** Metal 3 (`macOS 15`): `MTLHeapTypeSparse` + `MTLResourceStateCommandEncoder` (textures only). Metal 4 (`macOS 26.0+`, `supportsPlacementSparse` `26.4+`): **Placement Sparse Textures & Buffers** (`MTLTextureDescriptor.placementSparsePageSize`, `newBufferWithLength:options:placementSparsePageSize:`) backed by `MTLHeapTypePlacement` (`maxCompatiblePlacementSparsePageSize`), mapped async via **`MTL4CommandQueue.updateTextureMappings:heap:operations:count:`** / **`updateBufferMappings:heap:operations:count:`**, synced to **`MTLStageResourceState`**. Supported on `Apple 8+` and **all `Apple 7` Macs** if `supportsPlacementSparse == true` (Note 9).
- **64 KiB `CreateReservedResource` Tiles:** Use **`MTLSparsePageSize.size64` (64 KiB)** (`.size16`/`.size64`/`.size256`; query `sparseTileSizeWithTextureType:pixelFormat:sampleCount:sparsePageSize:`, translate swizzle + tail mips). **Strictly `MTLStorageModePrivate`**. Pool **`32-64 MiB` backing heaps** (`MTLResidencySet` wires **entire** heap; track tile refcounts for 5-step retirement).
- **Bounded-churn (`mac_verified_adjacent`, `incoai/splash 1.2.0`):** Per-frame sparse buffer remap storms caused kernel stalls (`splash 1.2.0` moved dynamic buffers to shared extents + GPU page tables); use placement sparse for bounded-churn tiled textures.

### 5.3 Invisible Per-`MTLCommandQueue` AGX Scratch Explosion (`BareMetalVI #8`)
- **Evidence (`mac_verified`, 2 Macs, standalone compute):** A `~16 KiB/thread` dynamically-indexed `thread` array grew `ioreg` `IOAccelerator "In use system memory"` linearly per live `MTLCommandQueue` (**`+950 MiB/queue`** base M2 10-core 26.7.3; **`+2.4/+4.8/+7.4 GB`** for 1/2/3 queues on M2 Pro 27) while **`currentAllocatedSize` stayed `0`**. Consolidating onto **1 `MTLCommandQueue`** removed the `~5 GB` jump and extended 16 GB M2 Pro stability to `18.9 min`.
- **Mechanism (`mac_verified_adjacent` + `hypothesis`):** Mesa/Asahi (`src/asahi/lib/agx_scratch.c`, `hk_device_scratch_locked()`) lowers dynamic `thread` arrays to per-stage DRAM scratch sized to worst-case occupancy. Whether Apple's `AGXCommandQueue` retains high-water scratch until destruction, separates CDM/VDM pools, and matches `MTL4CommandQueue` are `hypothesis` items (Test 7.4). Dynamic Caching (`Apple 9+`) keeps modest spills on-chip, not `16 KiB/thread` (`512 KiB/SIMD32`).
- **Invariants:** (1) **ONE primary `MTLCommandQueue`/`MTL4CommandQueue`** (Metal 4 uses per-thread `MTL4CommandAllocator`s). (2) Flag dynamic `thread` arrays `> 256 B/thread` (offload to `device` buffer in `shaders-air-agx.md`, or isolate on ephemeral queue destroyed after drain). (3) On `Apple 7/8`, `KK_WORKAROUND_19` (`FB25516856`): indirect compute spilling into `threadgroup` zeroes bytes past offset 0 unless a dummy 16-byte `[[threadgroup(0)]]` param is bound.

### 5.4 Streaming Scratch, On-Disk Shader Containers & PSO Wired Hygiene
- **Bounded Streaming (`mac_verified`, `srt54558/macbox-gdk` + `AmericasLauncher v2.0.16` `45075bb`):** Cap DirectStorage staging (`SCRATCH_KEPT`: **`128 -> 32 MiB`**) and open assets with **`fcntl(fd, F_NOCACHE, 1)`** so reads don't flood XNU's `external` cache and lower `iogpu.dynamic_lwm` (`darwin-io-tdp-runtime.md`). With on-disk shader containers, this cut **`~1.5 GB` wired RAM** on 16 GB M1 Pro (`3.5 min` OOM -> `23 min` at `~10 FPS`, 0 GPU errors; don't attribute all `1.5 GB` to PSOs). Avoid `newTextureWithDescriptor:offset:bytesPerRow:` for world assets (loses compression/2D locality); use `<= 32 MiB` shared ring + DMA blit (`MTLBlitCommandEncoder`/`MTLIOCommandQueue`) into `MTLHeapTypePlacement` private tiled textures.
- **Five PSO / Binary Archive Traps (`apple_docs` + `mac_verified_adjacent`):**
  1. **USB APFS mmap (`nxnative #1817`):** `NSDataReadingMappedIfSafe` copies `3.5-5 GB` `MTLBinaryArchive` from USB APFS into `Malloc Large`; use **`NSDataReadingMappedAlways`** (`19.0 -> 12.2 GB`, `4.6 -> 3.0 s`).
  2. **Fragment-less poisoning (`MacBox GDK #44`):** Vertex/mesh-only PSOs insert into `MTLBinaryArchive` then fail `serializeToURL:` for the shard; filter them first.
  3. **Metal 4 compiler bugs (`KK_WORKAROUND_11` / `FB22683138`, `FB25478288`):** **ONE `MTL4Compiler` per `MTLDevice`** (multiple corrupt heap); serialize capture when `MTL4PipelineDataSetSerializer` (`CaptureBinaries`) is attached (concurrent capture crashes `MultiLevelAirntBinaryCache` on 27.2).
  4. **Autorelease leaks:** Wrap background PSO creation/teardown in `@autoreleasepool` (unwrapped leaked `617 MiB/86 s` to `3.7 GB/30 min`).
  5. **AGX variant cap & LRU:** Normalize unused PSO keys (`MacNativeGames`: `-35%` variants), drop raw DXIL/AIR/MSL after disk save, LRU-evict cold out-of-flight PSOs below `AGX: exceeded compiled variants footprint limit` (sub-ms warm re-hydrate vs hundreds of ms cold).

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
- **16 GB** (`vm.global_user_wire_limit ~12.16 GiB`, `recommendedMaxWorkingSetSize ~10.7-11.5 GiB`): Retina OFF (`720p-900p`+MetalFX), `MTLHeapTypePlacement` aliasing + `Memoryless` RTs, no wholesale `mlock`, 1 queue, `<= 32 MiB` ring, `F_NOCACHE`, `NSDataReadingMappedAlways`, tight PSO LRU, exclude non-GPU slabs.
- **24 GB** (`vm.global_user_wire_limit ~18.24 GiB`, `recommendedMaxWorkingSetSize ~17.76 GiB` 26/27): Retina OFF (`1080p`+MetalFX), placement aliasing + `size64` sparse textures keeping textures+RTs well below wired-collector LWM (`~13.68 GiB`, `MoltenVK #2890`), two-tier per-CB residency (`#98`), 1 queue, `F_NOCACHE`.
- **48+ GB** (`recommendedMaxWorkingSetSize ~75% RAM`): Clears 24 GB cliff and unlocks higher res; **still enforce** per-CB `useResidencySet:`, 1-queue scratch hygiene, `@autoreleasepool`, PSO LRU under AGX variant cap.

## 7. Falsifiable Microbenchmark & A/B Validation Suite

Execute on target macOS (`15`/`26`/`27`) and record `iogpu.wired_limit_mb`, `iogpu.wired_lwm_mb`, `iogpu.dynamic_lwm`, `iogpu.disable_wired_collector` (read-only) in every receipt:

1. **Alias Coherence & `MTL4VisibilityOptionResourceAlias` Fixture (15 min):** Allocate two 64 KiB pages from a 64 MiB backing slab. Map VA1 (RW via `mach_vm_remap`), VA2 (RO via `mach_make_memory_entry_64` + `mach_vm_map`), and scattered VA3; wrap `slab->base_va` with `newBufferWithBytesNoCopy`. Verify CPU writes to VA1 match VA2, VA3, and Metal reads/writes (`copy = TRUE` negative control diverges); confirm `phys_footprint` grows by `128 KiB`. On Metal 4, test aliased write -> read with `MTL4VisibilityOptionDevice` alone vs `Device | ResourceAlias` (confirm `0` mismatches).
2. **Sparsely-Faulted `bytesNoCopy` Materialization & `MADV_FREE_REUSABLE` Test (15 min):** `mach_vm_allocate` a 512 MiB and a 2 GiB slab, touch only the first 64 MiB, wrap with `newBufferWithBytesNoCopy`. Sample `mincore()`, `vm.page_wire_count`, `phys_footprint`, `currentAllocatedSize`, and `ioreg` `"Alloc"`/`"In use system memory"` at 4 stages: post-wrap -> post-`commit`+`requestResidency` -> post-1-thread compute submit -> post-remove + 1 drained CB (`llama.cpp #25937`). Separately test `MADV_FREE_REUSABLE` on 64 KiB sub-ranges across: anonymous control, aliased, unwired Metal wrap, and `mlock`ed.
3. **Wired-Collector LWM & `mlock` Isolation A/B (15 min, 24 GB Mac):** On a steady-cadence scene crossing the sawtooth threshold (controlling against `>= 5 s` idle wakes per `oMLX #4040`), compare: (A) defaults, (B) `iogpu.wired_limit_mb` raised alone, (C) `wired_limit_mb` + `wired_lwm_mb` + `dynamic_lwm=0`, (D) `disable_wired_collector=1`, and (E) anonymous `mlock()` ON vs OFF. Record Metal System Trace Wire/Unwire counts, `commit -> kernelStartTime -> GPUStart`, and `vm_stat` compressor pages.
4. **Per-Queue AGX Scratch & PSO Eviction Probe (15 min):** In clean processes on Metal 3 and Metal 4, dispatch a compute and a fragment shader with runtime-indexed `thread` arrays (`0/1/4/16 KiB`) across 1 vs 2 live queues. Sample `ioreg` `"In use system memory"` & `"(driver)"` after drain, after a tiny kernel + `30 s` wait, and after destroying the large queue. Separately load/evict a PSO corpus with `MTLBinaryArchive` (`NSDataReadingMappedAlways`), measuring wired drop per step (`release PSO -> release library -> drain CB`) and p99 warm re-hydration time.
5. **4-Arm Production Residency, Placement & Sparse A/B (30 min):** Warm A/B/B/A on identical route/resolution/shaders/cache: (A) baseline, (B) two-tier per-CB `useResidencySet:` (`#98`) with `64-256 MiB` domain-split slabs, (C) `MTLHeapTypePlacement` transient RT aliasing + `Memoryless` + 5-step idle-heap `Empty`, (D) `MTLSparsePageSize.size64` tiled textures backed by pooled `32-64 MiB` placement heaps (comparing 0/25/100% mapped tiles on fixed vs pooled heaps). Compare native frame p50/p95/p99, `commit -> kernelStartTime` p90, Wire/Unwire per 10 s, and `IOAccelerator "In use system memory"`. Promote each arm only if it beats A/A variance with zero visual/sync corruption.
