# Zero-Copy Guest Physical Memory & Residency on Darwin Mach VM + Metal 4

> **Epistemic Boundary:** Mach VM call semantics are verified against Apple kernel documentation and public XNU source (`xnu-12377.1.9`). GPU and residency measurements come from published Apple Silicon traces (`MoltenVK #2890`, `nxnative #2715`, `BareMetalVI #811`, `MacBox GDK #58/#94`, `ForjaVI`, `Bloodborne Mac`, `dkb-pc-recomp`). Combining all four stages into a single zero-trap Xbox Series X|S (`1.0.2.1`) runtime remains a **Tier 2/3 Hypothesis** until A/B validated end-to-end on target hardware.

## 1. Scope: What Zero-Copy Eliminates (and What It Does Not)

Console GDK runtimes separate physical allocation (`XMemAllocatePhysicalPages`, 64 KiB pages or 2 MiB clusters) from virtual reservation (`MEM_RESERVE | XMEM_MAPPABLE`) and virtual-to-physical projection (`XMemMapPhysicalPages` / `XMemMapPhysicalPagesScatter`). Multiple guest virtual addresses (VAs) can alias the same physical page with different protections (`PAGE_READWRITE` vs `PAGE_READONLY`) while GPU page tables independently reference those same pages.

On Apple Silicon, a single Darwin `vm_object_t` backing pool shared across CPU aliases and partitioned `< 4 GiB` Metal `bytesNoCopy` windows eliminates host `shadow.rs` buffer duplication and `mprotect` write-watch trap storms **strictly for linear compatible buffers** (constant, vertex, index, raw/structured buffers, and GPU descriptor tables).

**Hard limits to respect up front:**
- **Tiled / swizzled console textures & RTs:** Console texture swizzles and native TBDR compressed render targets still require native Metal layouts (`MTLStorageModePrivate` / `MTLHeap`) and explicit cache invalidation.
- **Uninstrumented guest stores:** A CPU seqlock or API generation counter tracks instrumented runtime writes (`DirectStorage`, `CopyPageMappingsX`, remap calls); it does **not** observe uninstrumented Rosetta 2 / AOT CPU stores into texture-conversion caches.
- **Residency cliff realism:** Moving `MTLResidencySet` from queue-level to per-CB solved `MoltenVK #2890` and `nxnative #2715`, **but produced a null A/B in `MacBox GDK #58`** where total live resident bytes (`17.1 GiB` in `IOAccelerator`, driven by `5.6 GB` live textures + RTs) remained above the ~13.7 GiB kernel wall. Zero-copy mapping and live-byte reduction are separate levers; both are required on 16-24 GB Macs.

---

## 2. Canonical Mach VM + Metal Lifecycle

### Exact User-Space Mach Signatures

Use the macOS SDK headers (`<mach/mach.h>`, `<mach/mach_vm.h>`). Note a frequent bug source: in `mach_vm_remap`, `cur_protection` and `max_protection` are **OUT parameters**; in `mach_vm_map`, they are **IN parameters**.

```c
kern_return_t mach_vm_allocate(vm_map_t target, mach_vm_address_t *address,
    mach_vm_size_t size, int flags);
kern_return_t mach_vm_deallocate(vm_map_t target, mach_vm_address_t address,
    mach_vm_size_t size);
kern_return_t mach_make_memory_entry_64(vm_map_t target_task,
    memory_object_size_t *size, memory_object_offset_t offset,
    vm_prot_t permission, mach_port_t *object_handle,
    mem_entry_name_port_t parent_entry);
kern_return_t mach_vm_map(vm_map_t target_task, mach_vm_address_t *address,
    mach_vm_size_t size, mach_vm_offset_t mask, int flags,
    mem_entry_name_port_t object, memory_object_offset_t offset, boolean_t copy,
    vm_prot_t cur_protection, vm_prot_t max_protection, vm_inherit_t inheritance);
kern_return_t mach_vm_remap(vm_map_t target_task, mach_vm_address_t *target_address,
    mach_vm_size_t size, mach_vm_offset_t mask, int flags, vm_map_t src_task,
    mach_vm_address_t src_address, boolean_t copy, vm_prot_t *cur_protection,
    vm_prot_t *max_protection, vm_inherit_t inheritance);
kern_return_t mach_vm_purgable_control(vm_map_t target_task,
    mach_vm_address_t address, vm_purgable_t control, int *state);
```

### Stage 1: Canonical Backing Slabs (`XMemAllocatePhysicalPages`)

1. Query `vm_page_size` at startup (16,384 B on Apple Silicon ARM64, dividing 64 KiB Xbox physical pages cleanly 4:1).
2. Allocate canonical anonymous RW slabs sized strictly below the 32-bit Metal index/indirect offset ceiling:
   `slab_bytes <= floor_to_page(min(device.maxBufferLength, 2^32 - vm_page_size, budget_window))`
   Recommended: **1 GiB or 2 GiB slabs** (`0x4000_0000` / `0x8000_0000`), 2 MiB-aligned, `VM_PROT_READ | VM_PROT_WRITE` (**never `VM_PROT_EXECUTE`** and **never `VM_FLAGS_PURGABLE`** on GPU-wrapped slabs).
3. Serve `XMemAllocatePhysicalPages` (64 KiB pages / 32-page 2 MiB clusters) from an in-process bitmap or buddy allocator over these pre-allocated slabs: zero Mach syscalls on the hot path. XNU faults physical `vm_page_t` frames on demand.

### Stage 2: Aperture Reservation & CPU Aliases (`XMemMapPhysicalPages*`)

Reserve guest VA apertures with `mach_vm_map(..., MACH_PORT_NULL, 0, FALSE, VM_PROT_NONE, VM_PROT_NONE, VM_INHERIT_NONE)` (`mask = 0xffff` if 64 KiB alignment is needed). Always validate aperture ownership before passing `VM_FLAGS_FIXED | VM_FLAGS_OVERWRITE`: `VM_FLAGS_FIXED` is `0`, so `VM_FLAGS_OVERWRITE` silently replaces any pre-existing mapping at the target address.

**Pick ONE mapping path per view** (do not create a `mach_make_memory_entry_64` handle and then call `mach_vm_remap` on the original VA):

- **Path A (Same-task RW alias via `mach_vm_remap`):** Best when guest alias protection matches the canonical RW slab. Verified in `AetherPS4` that `VM_FLAGS_FIXED | VM_FLAGS_OVERWRITE` with `copy = FALSE` atomically replaces the target slot while leaving the source slab intact even after the alias is later overwritten or unmapped.
- **Path B (Strict RO CPU alias or cross-process GPU host via `mach_make_memory_entry_64` + `mach_vm_map`):** Anchor the canonical RW slab once with `mach_make_memory_entry_64(..., VM_PROT_READ | VM_PROT_WRITE, &entry, MACH_PORT_NULL)` (without `MAP_MEM_VM_COPY`). Project guest RO views with `mach_vm_map(..., entry, offset, FALSE, VM_PROT_READ, VM_PROT_READ, VM_INHERIT_NONE)` while keeping the canonical backing VA RW for Metal (`Bloodborne Mac` GPU host pattern).

```c
// Path A: Coalesced RW alias inside the same task (zero physical duplication)
kern_return_t map_phys_run_rw(
    mach_vm_address_t slab_base_va,
    uint32_t first_64k_page,
    uint32_t num_64k_pages,
    mach_vm_address_t guest_va
) {
    mach_vm_address_t dst = guest_va;
    mach_vm_address_t src = slab_base_va + ((mach_vm_address_t)first_64k_page << 16);
    mach_vm_size_t    len = (mach_vm_size_t)num_64k_pages << 16;
    vm_prot_t cur_out = VM_PROT_NONE, max_out = VM_PROT_NONE;
    return mach_vm_remap(
        mach_task_self(), &dst, len, 0,
        VM_FLAGS_FIXED | VM_FLAGS_OVERWRITE,
        mach_task_self(), src, FALSE,
        &cur_out, &max_out, VM_INHERIT_NONE
    );
}

// Path B: Atomic per-alias RO/RW projection via named memory entry
kern_return_t map_phys_run_entry(
    mach_port_t mem_entry,
    uint32_t first_64k_page,
    uint32_t num_64k_pages,
    mach_vm_address_t guest_va,
    vm_prot_t cur_prot,
    vm_prot_t max_prot
) {
    mach_vm_address_t dst = guest_va;
    memory_object_offset_t off = (memory_object_offset_t)first_64k_page << 16;
    mach_vm_size_t len = (mach_vm_size_t)num_64k_pages << 16;
    return mach_vm_map(
        mach_task_self(), &dst, len, 0,
        VM_FLAGS_FIXED | VM_FLAGS_OVERWRITE,
        mem_entry, off, FALSE,
        cur_prot, max_prot, VM_INHERIT_NONE
    );
}
```

**Scatter coalescing & rollback:** For `XMemMapPhysicalPagesScatter`, coalesce adjacent entries only when both `guest_va` and `(slab_id, phys_page)` advance contiguously with identical protections. Validate the entire scatter list before mutating mappings; if step `N` fails, restore prior views or `PROT_NONE` placeholders before resuming readers.

### Stage 3: Canonical `bytesNoCopy` Window, Zero-Trap Sync & Metal 4 Chunking

Wrap each **canonical backing slab** once (never scattered guest VAs) with `newBufferWithBytesNoCopy`:

```objc
MTLResourceOptions opts = MTLResourceStorageModeShared
                        | MTLResourceCPUCacheModeDefaultCache
                        | MTLResourceHazardTrackingModeUntracked;
id<MTLBuffer> slabBuf = [device newBufferWithBytesNoCopy:(void *)slab->base_va
                                                  length:(NSUInteger)slab->size
                                                 options:opts
                                             deallocator:nil];
```

Why canonical-slab wrapping works where scattered VA wrapping breaks:
1. **Single contiguous `vm_map_entry`:** `newBufferWithBytesNoCopy` requires the entire `[ptr, ptr+len)` span to lie inside one contiguous VM region; scattered `mach_vm_remap` guest VAs span multiple entries and fail with `nil` or faults.
2. **Zero multi-buffer aliasing (`dkb-pc-recomp` / `reims-vgpu Q51`):** Each physical pool gets exactly one `MTLBuffer`. Guest VAs resolve via a compact GPU page table (`guest_va >> 16 -> (slab_id, offset)`) using `slabBuf.gpuAddress + phys_offset` (matching `BareMetalVI #46`'s GPU descriptor translation design).
3. **Immune to RO wrap silent drops (`ForjaVI bf40868d8`):** Metal snapshots page protection at wrap time and silently drops GPU writes to pages wrapped while read-only. Keeping the canonical backing VA permanently RW (and applying guest RO strictly on Path B CPU aliases) eliminates silent GPU write loss.

**Separate three version domains (never conflate them):**
1. **Mapping generation:** Bumped on `XMemMapPhysicalPages*` / unmap; freezes immutable per-batch GPU page tables.
2. **Content version:** Bumped on instrumented runtime writes (`DirectStorage`, `CopyPageMappingsX`, state transitions) to invalidate texture-conversion caches.
3. **GPU timeline (`MTLSharedEvent`):** Governs resource/slab reclamation lifetime.

| Dependency | Metal 3 (`MTLCommandQueue`) | Metal 4 (`MTL4CommandQueue`) |
| :--- | :--- | :--- |
| CPU write -> GPU read | Publish before `commit`, or CPU signal + GPU `encodeWaitForEvent:` (`MTLSharedEvent`). | Same protocol using `MTL4CommandQueue` wait/signal methods. |
| GPU produce -> GPU consume | Explicit `MTLFence` (inter-pass), intra-pass barrier, or `MTLEvent` across queues for untracked/aliased slabs. | `hazardTrackingMode` is ignored on `MTL4CommandQueue`; explicit intra-pass barriers, inter-pass fences, or cross-queue `MTLEvent` / `MTLSharedEvent` are mandatory. |
| GPU write -> CPU read / free | Completion handler or `MTLSharedEvent` wait after last producer/consumer across all queues. | Same ownership rule; `MTL4CommandBuffer` holds **unretained** references, so host must retain backing, tables, and allocators until completion. |

**Metal 4 console-recompiler execution pack (`dkb-pc-recomp`):**
- **Mandatory drawable residency:** Call `[queue addResidencySet:layer.residencySet]` on `MTL4CommandQueue`; without it, drawables are not resident.
- **2 ms intra-frame chunking:** Rather than holding an entire frame until `Present`, flush partial command buffers every `CHUNK_NS = 2 ms` (splitting an active render pass only after `CUT_DRAWS = 32`) from the **same `MTL4CommandAllocator`** with `barrierAfterQueueStages:MTLStageAll` so the GPU starts executing while CPU translation continues (`1 ms` wastes replay overhead; `4 ms` or uncut passes worsen frame time).
- **3-allocator ring & frame-2 retire:** Cycle 3 `MTL4CommandAllocator` instances with `waitForDrawable -> commit -> signalDrawable -> present` and retire transient allocations at `frame - 2`.

**Mach dirty-query caveat:** `mach_vm_region` (`VM_REGION_EXTENDED_INFO`) and `mach_vm_page_range_query` (`VM_PAGE_QUERY_PAGE_DIRTY`) are **off-frame diagnostic tools only**. Verify `returned_address <= requested_address` on `mach_vm_region` (a lookup inside a hole returns the next region), release any returned object port, and never treat `mach_vm_page_range_query` as an atomic per-frame write-watch replacement.

### Stage 4: Physical Reclamation (`XMemFreePhysicalPages`, `VM_PURGABLE` vs Broken `madvise`)

- **Why `mprotect(PROT_NONE) + madvise(MADV_FREE / MADV_DONTNEED)` fails on Darwin:** In XNU (`bsd/kern/kern_mman.c`), `MADV_DONTNEED` maps to `VM_BEHAVIOR_DONTNEED` (deactivates toward inactive queue, never discards or zeroes anonymous RAM), `PROT_NONE` clears PTEs while leaving `vm_page_t` frames dirty in `phys_footprint`, and `MADV_FREE` is lazy and ignored on wired GPU pages (`nxnative` confirmed 0 bytes freed).
- **`mach_vm_purgable_control` is for non-wired CPU scratch ONLY:** Requires `VM_FLAGS_PURGABLE` at allocation (`KERN_INVALID_ARGUMENT` otherwise), acts at **`vm_object_t` granularity** (not per 64 KiB sub-page), skips wired/busy pages, and requires checking `(prior_state & VM_PURGABLE_STATE_MASK) == VM_PURGABLE_EMPTY` on `VM_PURGABLE_NONVOLATILE` reactivation.
- **GPU-wrapped slab teardown order:**
  1. Sub-slab 64 KiB frees: restore `PROT_NONE` on guest VA aliases and return PFN tokens to the slab free-list (zero kernel unwire churn).
  2. Whole-slab release (live page count == 0): wait on last `MTLSharedEvent` referencing the slab -> remove `slabBuf` from `MTLResidencySet` + `commit()` -> release `slabBuf` -> `mach_port_deallocate(mach_task_self(), mem_entry)` (if Path B) -> `mach_vm_deallocate(mach_task_self(), base_va, size)`.
  3. **Locking rule:** Never call Metal residency commits or GPU waits while holding the mapping/remap lock (`nxnative #2715` / `BetterXen #880`).

---

## 3. Alignment, 4 KiB Sub-Pages & 4 GiB Ceiling Matrix

| Constraint / Edge Case | Apple Silicon / Darwin | Console / Guest | Failure Mode if Violated | Required Rule |
| :--- | :--- | :--- | :--- | :--- |
| **Hardware VM page size** | `16,384 B` (16 KiB) | `64 KiB` (`XMem*`), `2 MiB` clusters, `4 KiB` Win32 `VirtualAlloc` | `KERN_INVALID_ARGUMENT` or rounding clobber on unaligned `OVERWRITE` | 64 KiB maps 4:1 cleanly. Reject unaligned addresses before calling Mach; check integer overflow on `count * size`. |
| **4 KiB sub-page aliasing** | 1 PTE per 16 KiB host page | Distinct 4 KiB PFNs or mixed RO/RW neighbors | Direct mapping `P+[0,4,8,12]` works; mixed `[P+0, Q+4, ...]` or RO/RW split inside 16 KiB corrupts/faults sibling 12 KiB | Use a 4 KiB logical translation table (or macOS 26.5+ `posix_spawnattr_set_4k_page_size_np` on entitled builds); never `mprotect(PROT_READ)` a GPU-wrapped slab. |
| **Single `bytesNoCopy` ceiling** | `device.maxBufferLength`, plus 32-bit offset truncation on indexed/indirect draws (`Bloodborne` M4 Max probe) | 10-13.5 GiB console pool | Wrapping 8 GiB succeeded for shader bindings on M4 Max, **but indexed/indirect commands truncated `4 GiB + x -> x`** | Cap every backing slab at `floor_to_page(min(maxBufferLength, 2^32 - vm_page_size, budget))` (max `4 GiB - 16 KiB`, recommended `1-2 GiB`). |
| **Single contiguous VM region** | `bytesNoCopy` requires 1 `vm_map_entry` | Scattered `XMemMapPhysicalPagesScatter` VA range | Returns `nil` or triggers GPU faults / `SIGBUS` | Always wrap the canonical backing slab (`slab->base_va`), never scattered guest VAs. |
| **`VM_PROT_EXECUTE` in remap** | Darwin forbids remapping `PROT_EXEC` | Mixed guest code/data | `mach_vm_remap` fails with `KERN_PROTECTION_FAILURE` | Keep GPU/physical data backing slabs strictly `VM_PROT_READ | VM_PROT_WRITE`. |
| **Residency set cap** | Hard cap `<= 32` `MTLResidencySet` per CB or queue | Thousands of console heaps/resources | API validation failure / assert | Coalesce into 4-12 coarse static sets per domain attached via per-CB `useResidencySet:`. |

---

## 4. Reconciling the ~13.7 GiB IOGPU Wire/Unwire Cliff

Four primary Apple Silicon measurements show why **both** residency scope **and** total live resident bytes matter:

| Evidence | Measured Behavior | Engineering Takeaway |
| :--- | :--- | :--- |
| **`MoltenVK #2890`** (M4 Pro 24 GB, macOS 27.0.1) | Queue-wide set at 11.6 GiB Metal caused wired RAM to sawtooth `13.68 -> 6.5 GiB` every 300-400 ms: `521,385` Wire / `549,067` Unwire events in 8.9 s, p90 commit-to-start `234.6 ms`, `3.4x` FPS drop (`8.8 -> 2.3`). `sysctl iogpu.wired_limit_mb` did not move the cliff. Per-encoder cut wires to `303` (p90 `21.0 ms`). | Queue-attached residency forces IOGPU to wire every allocation on every submit. |
| **`nxnative #2715`** (M4 16 GB, macOS 27.2) | Queue-attached set hit wiring slow mode on `10/20` boots (`53k-93k` wires/s, `23-36 FPS`). Attaching the exact same set per-CB (`83a74d7dd`) dropped slow starts to `0/20` (`54-56 FPS`, `~0.03 ms/frame`). | Moving declaration to per-CB `useResidencySet:` can eliminate kernel re-wiring when working set sits near the cliff. |
| **`BareMetalVI #811`** (M1 Max 32 GB) | `RESIDENCY_SETS=heap` was bimodal (`5/10` slow starts @ `760 MHz` vs `0/40` slow with `=1`). | Residency partitioning granularity directly affects IOGPU scheduler state and DVFS clocks. |
| **`MacBox GDK #58/#94`** (`filiph07`, M4 Pro 24 GB) | **Critical counter-example:** Per-CB residency gave a **null A/B**. `63/63` lazy 64 MiB chunks mapped within 60 s, and dedicated textures regressed `15.2 -> 9.0 FPS`. Pre-`kernelStartTime` stalls (`260-390 ms`) tracked total `IOAccelerator Alloc system memory` (`~17.1 GiB` vs `~13 GiB`, with `5.6 GB` live textures + RTs). | **Residency scope alone cannot save a 24 GB Mac once live textures + RTs push `IOAccelerator` to ~17 GiB.** Keep 32 MiB texture heaps and cut actual live resident bytes (band stepping, `Memoryless` RTs, pool aliasing). |

**Why LLM queue-residency advice (`colibriMetal`) does NOT apply to 16-24 GB console ports:** Static LLM weights fit inside a fixed working set with zero dynamic heap churn, so a single queue-attached `MTLResidencySet` removes `useResource:` overhead cleanly. Dynamic 16-24 GB console worlds cross the IOGPU cliff if pinned at queue scope.

**Dual Residency Policy (Safe Across 16-64 GB):**
1. **Per-CB static residency sets:** Detach data sets from `MTLCommandQueue` (keep only `layer.residencySet` on `MTL4CommandQueue`). Group slabs and heaps into 4-12 coarse static sets (`<= 32/CB`) and bind only sets used by each CB via `useResidencySet:`. Pre-warm persistent core sets once off the submit lock with `requestResidency()`.
2. **Active byte budget:** Keep per-CB union of resident bytes below `~0.55x` total RAM (`< 13 GiB` on 24 GB Macs, `< 9 GiB` on 16 GB Macs) rather than trusting `recommendedMaxWorkingSetSize` (`17.76 GiB` on 24 GB sits above the `13.68 GiB` cliff).
3. **Never confuse memory counters:** Log unique backing bytes, union of in-flight CB sets, `phys_footprint`, `IOAccelerator Alloc system memory`, and `currentAllocatedSize` separately (`Bloodborne` proved a 4 GiB aliased `bytesNoCopy` view adds 4 GiB to `currentAllocatedSize` while `phys_footprint` stays flat). Log `commit -> kernelStartTime -> GPUStart` to separate pre-driver stalls from GPU execution.

---

## 5. One-Hour Validation Protocol

1. **Synthetic Alias Coherence Fixture (15 min):** Allocate two 64 KiB pages from a 1 GiB backing slab. Map VA1 (RW via `mach_vm_remap`), VA2 (RO via `mach_make_memory_entry_64` + `mach_vm_map`), and a scattered order VA3; wrap `slab->base_va` with `newBufferWithBytesNoCopy`. Verify CPU writes to VA1 match VA2, VA3, and Metal compute reads/writes; run a `copy = TRUE` negative control confirming divergence; verify `vmmap -summary` `phys_footprint` grows by `128 KiB` (not `256+ KiB`).
2. **4 GiB Offset-Width Fixture (15 min):** On a 24+ GB Mac, compare sentinels at `4 GiB - 16 KiB`, `4 GiB`, and `4 GiB + 64 KiB` across shader bindings, indexed draws, and indirect dispatches. Confirm `<= 4 GiB - 16 KiB` has zero truncation.
3. **4-Arm Residency A/B (30 min):** Warm A/B/B/A on identical route/resolution/shaders/cache: (A) baseline with `watch.rs` fix, (B) per-CB `useResidencySet:` with identical membership, (C) partitioned `1-2 GiB` canonical slabs, (D) reduced live texture/RT bytes (keeping 32 MiB heaps). Compare native frame p50/p95/p99, `commit -> kernelStartTime` p90, Wire/Unwire count per 10 s in Metal System Trace, and `IOAccelerator Alloc system memory`. Promote each arm only if it beats A/A variance with zero visual/sync corruption.
