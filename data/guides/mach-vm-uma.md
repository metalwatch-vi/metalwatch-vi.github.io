# Zero-Copy Guest Physical Memory, Residency & UMA Budgets on Darwin Mach VM + Metal 3/4

> **Blueprint `v1.3` · `Playbook v3.4` · `Schema 2.1` (Updated 2026-12-10):** XNU Mach VM, `madvise`, `mlock`, Metal 3/4 semantics are `apple_docs`/`guest_exact` (Apple SDK headers, Metal Feature Set Tables Oct 2026, XNU `osfmk/vm/vm_map.c`, `bsd/kern/kern_mman.c`, `bsd/kern/mach_loader.c`, `mimalloc v3`). Console measurements: `mac_verified` Apple Silicon traces (`BareMetalVI #8/#46/#500/#811/#1018`, `MacBox GDK #44/#58/#94/#98`, `srt54558 fa67d6d/#46/#66/#91`, `WinMac d217a8a/e405bf2`, `AmericasLauncher #2`, `ForjaVI #20`) and `mac_verified_adjacent` (`MoltenVK #2890`, `nxnative #1817/#2507/#2715`, `KosmicKrisp`, `llama.cpp #25937`, `oMLX #4040`, `Bloodborne Mac`, `incoai/splash 1.2.0`). Full runtime integration remains `hypothesis` until Section 7 A/B validation.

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
- **Host/Wine Allocator (`mac_verified`, `srt54558` `84d59a6`/`f0118a9` & `ForjaVI #20`):** On 24+ GB / non-Wine9 setups, pin `mimalloc v3` (`MADV_FREE_REUSABLE` in `_mi_prim_decommit`) + `MIMALLOC_PURGE_DELAY=0`, `MIMALLOC_PURGE_DECOMMITS=1`, `MIMALLOC_ARENA_EAGER_COMMIT=0` to decommit `128 MiB` Wine arenas. **Wine 9 M2 Max trap (`ForjaVI #20`):** `mimalloc v3` aborts at startup on a 24-byte alloc under Wine 9 -> fall back to **`mimalloc v2`** or Windows heap.
- **GPU Slab Teardown & Unwire Drain (`mac_verified_adjacent`, `llama.cpp #25937`):** Sub-slab frees restore `PROT_NONE` on aliases; whole-slab (`live_pages == 0`) waits `MTLSharedEvent` -> `[rset removeAllocation:slabBuf]; [rset commit];` -> **drain `>= 1` GPU CB** (IOGPU won't unwire until `>= 1` CB runs) -> release `slabBuf` -> `mach_port_deallocate` -> `mach_vm_deallocate`. Never call residency commits, `mlock`, or GPU waits under remap locks (`nxnative #2715`).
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
  2. **Rosetta 2 / x86_64 (`srt54558 #46`):** **"Single-fault/frame + deferred batch re-arm at GPU submit"** (`MacBox #19/#26/#58`), **with `MACBOX_UNIX_WATCH=0` default**: Unix `SIGSEGV`+`mprotect` on `16 KiB` Darwin pages triggers **`4x` false faults + `TLBI` shootdowns** AND left windowless local-light interiors dark (`srt54558 #46`).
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
| **`MoltenVK #2890`** (`mac_verified_adjacent`, M4 Pro 24 GB, 27.0.1) | Queue set at 11.6 GiB sawtoothed `13.68 -> 6.5 GiB` / 300-400 ms (`521,385` Wire / `549,067` Unwire in 8.9 s, p90 `234.6 ms`, `8.8 -> 2.3 FPS`); `wired_limit_mb` didn't move cliff. Per-encoder cut wires to `303` (p90 `21.0 ms`). | Queue residency forces IOGPU to wire everything per submit, hitting wired-collector LWM (`~13.68 GiB` on that build; calibrate locally). |
| **`nxnative #2715`** (`mac_verified_adjacent`, M4 16 GB, 27.2) | Queue set hit `prepare_memory_slow` on `10/20` boots (`53k-93k` wires/s, `23-36 FPS`); per-CB `useResidencySet:` dropped slow starts to `0/20` (`54-56 FPS`, `~0.03 ms/frame`). | Per-CB `useResidencySet:` fixes queue slow-mode bug across M2/M4/M5. |
| **`BareMetalVI #811`** (`mac_verified`, M1 Max 32 GB) | `RESIDENCY_SETS=heap` bimodal (`5/10` slow @ `760 MHz` vs `0/40` slow with `=1`). | Partitioning alters IOGPU scheduler & DVFS clocks; avoid tiny sets. |
| **`MacBox GDK #58/#94`** (`mac_verified`, M4 Pro 24 GB) | Per-CB residency gave **null A/B** at `~17.1 GiB` `IOAccelerator Alloc system memory` (`5.6 GB` live textures+RTs; `260-390 ms` pre-`kernelStartTime` stalls). Standalone `MTLTexture`s regressed **`15.2 -> 9.0 FPS`** vs 32 MiB `MTLHeap`s. | Residency scope can't cure oversubscription > `wired_lwm`; standalone textures multiply `IOGPUResource`s, UAT walks, residency entries (`O(N_textures)` vs `O(N_heaps)`). |
| **`0xjohnnydev/macbox-gdk #98`** (`mac_verified`, M4 Pro 24 GB) | Moving transient wraps + standalone textures into a **2nd small `MTLResidencySet`** stopped per-frame main heap re-commits, curing M4 Pro stutters. | Calling `[mainSet commit]` every frame enters IOKit to validate/rebuild heap table. |
| **`WinMac d217a8a` & `AmericasLauncher #2`** (`mac_verified`, M4 16 GB, M3 Pro 18 GB, M4 Pro 48 GB) | M4 16 GB `NoCopy` microbench: unwired re-wire costs `100-140 ms` vs `5.3 ms` `MTLResidencySet` (`~5.7 GB` below `12.71 GB` `recommendedMaxWorkingSetSize`); detached residency set cuts `>100 ms` frames `140 -> 18` (`21.3 -> 25.2 FPS`); `32 MiB` pager arena + GPU-only mips + `250 ms` keepalive cuts wired `13.2 -> 11.1 GiB` (`+1.5 FPS`); `4 MiB` striped watch locks drop guard waits `43.4 -> 10.7 ms`; `>=48 GB` `vm.global_user_wire_limit=64 GiB` eliminates `FAILED To Free` evictions (`0/7` slow vs `~40%`). `AmericasLauncher #2` (`MACBOX_TARGETS_IN_TITLE=0`, scattered/twins/join/cold off): `24,377` clean frames on 18 GB M3 Pro (`+1-1.5 GiB` cost). | Detached residency sets + decommittable pager + `250 ms` keepalive stop unwired re-wire storms; `MACBOX_TARGETS_IN_TITLE=0` trades `+1-1.5 GiB` to clear 18 GB `BIF0` faults. |

### Two-Tier Per-CB Residency Policy (16-64+ GB)
1. **Detach world/heap sets from `MTLCommandQueue`:** Keep queue residency only for `CAMetalLayer.residencySet` on `MTL4CommandQueue` (detached sets cut `>100 ms` frames `140 -> 18`).
2. **Split Static Heaps vs Transient Wraps (`0xjohnnydev #98`):**
   - **Tier A (4-12 static sets, `<= 32` total/CB):** Persistent `32-64 MiB` texture heaps + active `64-256 MiB` slabs (`32 MiB` pager arena + `250 ms` keepalive on 16 GB); mutate/`commit()` only on streaming/eviction, pre-warm off submit lock.
   - **Tier B (1 small transient set):** Short-lived wraps, staging rings, unavoidable standalone textures (RTs/depth/swapchain). Keep world textures in `32-64 MiB` heaps so Tier B stays tiny (avoiding `#94` `15.2 -> 9.0 FPS` cliff).
3. **Separate counters & `SHAPE_TABLE` padding (`WinMac e405bf2`):** Log unique backing bytes, union of in-flight CB sets, `phys_footprint`, `currentAllocatedSize`, and `IOAccelerator` separately. **Zero the 4 uninitialized stack padding words in placed-view `SHAPE_TABLE` keys** to eliminate a `~160 MiB/min` heap leak (`2.36M -> 96.9k` shapes in 10 min, heap `1,365-1,511 MiB` vs `1,405-2,298 MiB` in 5 min).

## 5. Cutting Live Resident Bytes: Heaps, Aliasing, Sparse, Scratch & PSOs

### 5.1 Breaking the `5.6 GB` Texture & RT Wall (`MTLHeapTypePlacement`, Aliasing & Texture Caps)
- **Single-pass -> `MTLStorageModeMemoryless`:** Depth/stencil, MSAA resolve, tile-consumed G-buffers use **0 bytes DRAM** (`tbdr-pass-fusion.md`).
- **Cross-pass transient RTs, shadows & scratch -> `MTLHeapTypePlacement` aliasing (`WinMac d217a8a` `-1.0 GiB` peak):** Query `heapTextureSizeAndAlignWithDescriptor:` / `heapBufferSizeAndAlignWithLength:options:`, pack non-overlapping lifetimes `[first_pass, last_pass]` in `32-64 MiB` placement heaps, sync via `MTLFence` (Metal 3) or `MTL4VisibilityOptionResourceAlias | MTL4VisibilityOptionDevice` (Metal 4), and disable 2x Retina backing on `< 48 GB` (`720p-1080p` + MetalFX).
- **Texture dimension & single-mip traps (`BareMetalVI #1018/#500`):** Opt-in `MAX_TEX_DIM` cap cuts **`-1.65 GiB`** host texture copies on 16 GB without bindless LRU churn (`#1018`). Watch single-mip linear textures: `19,722` watched single-mip linear textures grew `9.0 -> 14.7 GB` in 5 min, causing CB OOM past `~15 GB` (`#500`).
- **Lossless vs Lossy (`apple_docs`):** `MTLTextureCompressionTypeLossless` cuts DRAM bandwidth/SLC pressure only (off on `Apple 7-9` for `shaderWrite`/`pixelFormatView`/`shaderAtomic`/linear; `Apple 10/11` M5/M6 keeps lossless with `shaderWrite`). Only `MTLTextureCompressionTypeLossy` (`Apple 8+`, `Private`, non-BC) reduces wired RAM.
- **5-Step Idle `MTLHeap` Reclamation (`srt54558 b380877` + `llama.cpp #25937`):** Evict `gpu_written` non-targets when `live_slots == 0` after aging (`300/600` frames): (1) wait on `MTLSharedEvent` for all in-flight CBs; (2) `[rset removeAllocation:heap]; [rset commit];`; (3) drain `>= 1` GPU CB so IOGPU unwires heap; (4) `[heap setPurgeableState:MTLPurgeableStateEmpty]`; (5) before reuse, `NonVolatile` + check `Empty` + re-add to `rset`.

### 5.2 Metal 4 Placement Sparse (`MTLSparsePageSize.size64`) for Console Tiled Resources
- **Support (`apple_docs`, Metal Feature Set Tables Oct 2026):** Metal 3 (`macOS 15`): `MTLHeapTypeSparse` + `MTLResourceStateCommandEncoder` (textures only). Metal 4 (`macOS 26.0+`, `supportsPlacementSparse` `26.4+`): **Placement Sparse Textures & Buffers** (`MTLTextureDescriptor.placementSparsePageSize`, `newBufferWithLength:options:placementSparsePageSize:`) backed by `MTLHeapTypePlacement` (`maxCompatiblePlacementSparsePageSize`), mapped async via **`MTL4CommandQueue.updateTextureMappings:heap:operations:count:`** / **`updateBufferMappings:heap:operations:count:`**, synced to **`MTLStageResourceState`**. Supported on `Apple 8+` and **all `Apple 7` Macs** if `supportsPlacementSparse == true` (Note 9).
- **64 KiB `CreateReservedResource` Tiles:** Use **`MTLSparsePageSize.size64` (64 KiB)** (`.size16`/`.size64`/`.size256`; query `sparseTileSizeWithTextureType:pixelFormat:sampleCount:sparsePageSize:`, translate swizzle + tail mips). **Strictly `MTLStorageModePrivate`**. Pool **`32-64 MiB` backing heaps** (`MTLResidencySet` wires **entire** heap; track tile refcounts for 5-step retirement).
- **Bounded-churn (`mac_verified_adjacent`, `incoai/splash 1.2.0`):** Per-frame sparse buffer remap storms caused kernel stalls (`splash 1.2.0` moved dynamic buffers to shared extents + GPU page tables); use placement sparse for bounded-churn tiled textures.

### 5.3 Invisible Per-`MTLCommandQueue` AGX Scratch Explosion (`BareMetalVI #8`)
- **Evidence (`mac_verified`, 2 Macs, standalone compute):** Per-queue private stack scaling confirmed across sizes: **`1 KB -> 0.13 GB`**, **`16 KB -> 2.4 GB`**, **`24 KB -> 3.0-3.6 GB`** per live `MTLCommandQueue` (`+950 MiB/queue` base M2; `+2.4/+4.8/+7.4 GB` for 1/2/3 queues on M2 Pro 27) while **`currentAllocatedSize` stayed `0`**. Consolidating onto **1 `MTLCommandQueue`** removed the `~5 GB` jump (16 GB M2 Pro stability `18.9 min`).
- **Mechanism & Invariants:** Mesa/Asahi (`agx_scratch.c`) lowers dynamic `thread` arrays to per-stage DRAM scratch sized to worst-case occupancy (Dynamic Caching on `Apple 9+` keeps modest spills on-chip, not `16 KiB/thread`). Keep **ONE primary `MTLCommandQueue`/`MTL4CommandQueue`**, flag dynamic `thread` arrays `> 256 B/thread`, and on `Apple 7/8` bind a dummy 16 B `[[threadgroup(0)]]` param (`KK_WORKAROUND_19`).

### 5.4 Verified 16 GB vs `>=24 GB` Staging Kit (`srt54558 fa67d6d/#66/#91`), Streaming & PSO Hygiene
- **RAM-Tiered Chunked Staging (`mac_verified`):** On `<=18 GB`, keep `BUF_HEAP_BYTES=8 MiB`, `SPLIT_WRAPS_MB=32`, `TIGHT_HEAPS=1` (`<=512 KiB` in `2 MiB` heaps), `DEPTH_TWIN_POOL` drain, `ir_cache <= 64`, `<= 4` workers (`~23 min @ ~10 FPS` M1 Pro 16 GB). On `>=24 GB`, `srt54558 #66/#91` (`BUF_HEAP_BYTES=64 MiB` + `12` detile workers + bucket-aware `16 MiB` staging chunks + `>=24 GiB` warm pool) cuts `res_commit -67%`, `detile -41%`, `upload_ms -36%`, and speeds burst detile **~6x** (`-38.5%` `>150 ms` hitches).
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

## 7. Falsifiable Microbenchmark & A/B Validation Suite

Execute on target macOS (`15`/`26`/`27`) and record `iogpu.wired_limit_mb`, `iogpu.wired_lwm_mb`, `iogpu.dynamic_lwm`, `iogpu.disable_wired_collector` (read-only) in every receipt:

1. **Alias Coherence & `MTL4VisibilityOptionResourceAlias` Fixture (15 min):** Allocate two 64 KiB pages from a 64 MiB backing slab. Map VA1 (RW via `mach_vm_remap`), VA2 (RO via `mach_make_memory_entry_64` + `mach_vm_map`), and scattered VA3; wrap `slab->base_va` with `newBufferWithBytesNoCopy`. Verify CPU writes to VA1 match VA2, VA3, and Metal reads/writes (`copy = TRUE` negative control diverges); confirm `phys_footprint` grows by `128 KiB`. On Metal 4, test aliased write -> read with `MTL4VisibilityOptionDevice` alone vs `Device | ResourceAlias` (confirm `0` mismatches).
2. **Sparsely-Faulted `bytesNoCopy` Materialization & `MADV_FREE_REUSABLE` Test (15 min):** `mach_vm_allocate` a 512 MiB and a 2 GiB slab, touch only the first 64 MiB, wrap with `newBufferWithBytesNoCopy`. Sample `mincore()`, `vm.page_wire_count`, `phys_footprint`, `currentAllocatedSize`, and `ioreg` `"Alloc"`/`"In use system memory"` at 4 stages: post-wrap -> post-`commit`+`requestResidency` -> post-1-thread compute submit -> post-remove + 1 drained CB (`llama.cpp #25937`). Separately test `MADV_FREE_REUSABLE` on 64 KiB sub-ranges across: anonymous control, aliased, unwired Metal wrap, and `mlock`ed.
3. **Wired-Collector LWM & `mlock` Isolation A/B (15 min, 24 GB Mac):** On a steady-cadence scene crossing the sawtooth threshold (controlling against `>= 5 s` idle wakes per `oMLX #4040`), compare: (A) defaults, (B) `iogpu.wired_limit_mb` raised alone, (C) `wired_limit_mb` + `wired_lwm_mb` + `dynamic_lwm=0`, (D) `disable_wired_collector=1`, and (E) anonymous `mlock()` ON vs OFF. Record Metal System Trace Wire/Unwire counts, `commit -> kernelStartTime -> GPUStart`, and `vm_stat` compressor pages.
4. **Per-Queue AGX Scratch & PSO Eviction Probe (15 min):** In clean processes on Metal 3 and Metal 4, dispatch a compute and a fragment shader with runtime-indexed `thread` arrays (`0/1/4/16 KiB`) across 1 vs 2 live queues. Sample `ioreg` `"In use system memory"` & `"(driver)"` after drain, after a tiny kernel + `30 s` wait, and after destroying the large queue. Separately load/evict a PSO corpus with `MTLBinaryArchive` (`NSDataReadingMappedAlways`), measuring wired drop per step (`release PSO -> release library -> drain CB`) and p99 warm re-hydration time.
5. **4-Arm Production Residency, Placement & Sparse A/B (30 min):** Warm A/B/B/A on identical route/resolution/shaders/cache: (A) baseline, (B) two-tier per-CB `useResidencySet:` (`#98`) with `64-256 MiB` domain-split slabs, (C) `MTLHeapTypePlacement` transient RT aliasing + `Memoryless` + 5-step idle-heap `Empty`, (D) `MTLSparsePageSize.size64` tiled textures backed by pooled `32-64 MiB` placement heaps (comparing 0/25/100% mapped tiles on fixed vs pooled heaps). Compare native frame p50/p95/p99, `commit -> kernelStartTime` p90, Wire/Unwire per 10 s, and `IOAccelerator "In use system memory"`. Promote each arm only if it beats A/A variance with zero visual/sync corruption.
