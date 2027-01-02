# MTLResidencySet, Adaptive UMA Fallback, Heap Partitioning & 16 GB Budgets

> **Blueprint `v1.4` · `Playbook v3.18` · `Schema 2.1` (Updated 2027-01-02):** Losslessly split from `mach-vm-uma.md` (Sections 4 and 5) and expanded with primary-source v3.14-v3.18 audits of Apple Metal 3/4 `MTLResidencySet` invariants, XNU `osfmk/kern/task.c` `alternate_accounting` (`ri_phys_footprint`), `MoltenVK #2890`, `dttdrv/mullion #744/#833/#838`, `BareMetalVI #1152/#1153/#1156`, `Hayt #73/#92/#242`, and `WinMac #25/#630/#903/#910/#912/#934`. Console measurements come from `mac_verified` traces (`BareMetalVI #8/#500/#811/#1018/#1023/#1070/#1085/#1152/#1153/#1156`, `MacBox #44/#58/#94`, `0xjohnnydev #98`, `srt54558 fa67d6d/#66/#91/#94/#115/#164/#176/#254/#278/#285/#286/#295/b380877/1666f8c`, `WinMac d217a8a/e405bf2/#25/#28/#630/#903/#910/#912/#934`, `Hayt #73/#92/#242`, `AmericasLauncher #2/v3.0.2 #8`, `Mandy-MacOS c94cf03`, `AEMONET 0002`, `larp-macos cca07f5`, `Stefan2142 4b9b494`, `vodka a446760`, `larp #4495`). Adjacent evidence (`mac_verified_adjacent`) names its workload (`MoltenVK #2890`, `dttdrv/mullion #596/#600/#601/#744/#833/#838`, `nxnative #1817/#2715`, `KosmicKrisp`, `llama.cpp #25937`, `oMLX #4040`, `incoai/splash 1.2.0`). For Mach VM slab lifecycles, `mach_vm_remap`, `madvise`/`mlock`, dirty tracking, and the predictive UMA governor, see sibling blueprint **`mach-vm-uma.md`**.

---

## 1. Two-Mode Adaptive `MTLResidencySet` Architecture (`MoltenVK #2890` + `Mullion #744`)

### Exact Apple Metal 3/4 `MTLResidencySet` Invariants (`apple_docs`)
**Epistemic Precision:** Do **NOT** claim a universal `50-80%` hardware residency cliff across all Macs and macOS versions. Instead, enforce Apple's documented API invariants and react dynamically to measured wired-memory pressure and `MTLDevice.currentAllocatedSize`:
1. **`32`-Set Cap per Queue/CB:** Both Metal 3 and Metal 4 enforce a hard cap of **`<= 32` `MTLResidencySet` instances** attached to any `MTLCommandQueue` / `MTL4CommandQueue` or `MTLCommandBuffer` / `MTL4CommandBuffer`.
2. **Not Thread-Safe:** `addAllocation:`, `removeAllocation:`, and `commit` on a given `MTLResidencySet` MUST be externally synchronized; never mutate a set concurrently while encoding or committing.
3. **Full-`MTLHeap` Expansion Invariant:** Adding an `MTLHeap` to a residency set makes **every allocation sub-allocated from that heap resident** as a unit. **Never mix cold streaming textures and hot render targets in the same `MTLHeap`:** partition by lifetime into `16-64 MiB` `MTLHeap`s so cold heaps can be removed and purged cleanly without disturbing active frame targets.
4. **No Legacy Sparse Support & Zero Hazard Tracking:** `MTLResidencySet` does **not** track legacy `MTLHeapTypeSparse` textures and performs **zero** read/write hazard tracking (barriers/fences remain the app's responsibility).
5. **Metal 4 `beginCommandBuffer(allocator:)` Wipe Rule (`apple_docs`, macOS 26+):** Calling `[cb4 beginCommandBufferWithAllocator:alloc]` **WIPES every prior `[cb4 useResidencySet:]` attachment** from that reusable `MTL4CommandBuffer`. Always re-attach per-CB residency sets on every fresh recording!

### Primary Measured Evidence (`MoltenVK #2890` + `Mullion #744 c61491c`)
- **`MoltenVK #2890` (M4 Pro 24 GB, macOS 27.0.1, `13.7 GiB` wired):** Attaching a single process-wide residency set to the queue pushed wired RAM into the IOGPU wired-collector LWM sawtooth (`13.68 -> 6.5 GiB` every `300-400 ms`). Disabling the global queue residency set and scoping per-encoder dropped IOGPU wire events from **`521,385 -> 303`** (unwires `549,067 -> 0`), cut P90 submit latency **`234.6 -> 21.0 ms`** and P50 **`36.8 -> 1.6 ms`**, lifted GPU utilization **`21% -> 55%`**, and boosted throughput **`2.27 -> 8.80 FPS` (`3.4x`)**.
- **Adaptive Budget Fallback (`dttdrv/mullion #744`, `c61491c`, D3D9-D3D12):** Under healthy headroom, a process-wide `MTLResidencySet` eliminates per-draw `useResource:` and buffer reference-count thrash; once `device.currentAllocatedSize` crosses the device budget, switch cleanly to scoped residency with hysteresis:

```cpp
// Two-Mode Adaptive Residency Policy (Mullion #744 pattern + hysteresis)
enum class ResidencyMode { GlobalSet, ScopedFallback };

struct AdaptiveResidencyController {
    ResidencyMode mode = ResidencyMode::GlobalSet;
    uint64_t high_water_bytes; // e.g. memory::Budget(device) (calibrated <= 80-85% recommendedMaxWorkingSetSize; <= 95% cap on macOS 26)
    uint64_t low_water_bytes;  // hysteresis band: high_water_bytes - max(512 MiB, 10% budget)

    void update_at_frame_boundary(id<MTLDevice> device, id<MTLCommandQueue> queue,
                                  id<MTLResidencySet> globalSet) {
        uint64_t allocated = [device currentAllocatedSize];
        if (mode == ResidencyMode::GlobalSet && allocated > high_water_bytes) {
            // Detach global set from queue to stop IOGPU wire/unwire storms (MoltenVK #2890)
            [queue removeResidencySet:globalSet];
            mode = ResidencyMode::ScopedFallback;
        } else if (mode == ResidencyMode::ScopedFallback && allocated < low_water_bytes) {
            [queue addResidencySet:globalSet];
            mode = ResidencyMode::GlobalSet;
        }
    }
};
// In ScopedFallback:
// - Metal 3: emit encoder useResource:/useHeap: (or small per-CB lifetime-partitioned residency sets)
// - Metal 4: bind ONLY active 16-64 MiB lifetime-partitioned MTLHeaps + frame transient set per CB
//            AFTER [cb4 beginCommandBufferWithAllocator:] (keeping CAMetalLayer.residencySet on queue).
```

---

## 2. Cracking the IOGPU Wire Cliff & Two-Tier Residency

*(Losslessly migrated from `mach-vm-uma.md` Section 4.)*

### Why `sysctl iogpu.wired_limit_mb` Alone Fails to Move the Sawtooth Cliff

| Sysctl / Mechanism | Scope & Verified Semantics (`apple_docs` / XNU / macOS 15-27) |
| :--- | :--- |
| `vm.global_user_wire_limit` / `vm.user_wire_limit` | Global user wire cap (`~12.16 GiB` 16 GB, `~18.24 GiB` 24 GB); `user_wire_limit` caps per-map with `RLIMIT_MEMLOCK`. Diagnostics: `vm.page_wire_count` (pages), `vm.add_wire_count_over_global_limit` (`vm_page_wire_limit` NOT XNU sysctl). |
| `iogpu.wired_limit_mb` | System-global **hard OOM ceiling** (`0` = OS heuristic, ~`MTLDevice.recommendedMaxWorkingSetSize`: `~17.76 GiB` 24 GB 26/27, `~16 GiB` 14/15; ~75% 64-128 GB). |
| `iogpu.wired_lwm_mb`, `iogpu.dynamic_lwm`, `iogpu.disable_wired_collector` | System-global **IOGPU wired-collector LWM** (`mac_verified_adjacent`: UE5 Mac, MLX `#669`, `vllm-metal`, `mistral.rs #1348`). Raising `wired_limit_mb` alone leaves `dynamic_lwm=1` active, evicting GPU memory when wired bytes + compressor pressure cross LWM (re-wire storms). Never require `sudo sysctl`; A/B only (`mach-vm-uma.md` Test 7.3). |
| **macOS 26 Panic (`KK_WORKAROUND_20`)** | Resident bytes **`> recommendedMaxWorkingSetSize`** on **macOS 26** panic (`IOGPUGroupMemory`, fixed 27). Cap to **`<= 95% recommendedMaxWorkingSetSize`** on 26 (`mac_verified_adjacent`, `KosmicKrisp`). |
| **Idle Wake (`oMLX #4040`)** | M1 Max 64 GB / 27.2: `>= 5 s` GPU idle caused `218-256 ms` first-submit stalls (`11-19 ms` default), cured by keep-alives. Control submit cadence; pair `commit -> kernelStartTime` with Wire/Unwire counts. |

### Reconciling Primary Residency Evidence

| Evidence (Chip / RAM / OS) | Measured Behavior | Root Cause & Takeaway |
| :--- | :--- | :--- |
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

---

## 3. Cutting Live Resident Bytes: Heaps, Aliasing, Sparse, Scratch & PSOs

*(Losslessly migrated from `mach-vm-uma.md` Section 5.)*

### 3.1 Breaking the `5.6 GB` Texture & RT Wall (`MTLHeapTypePlacement`, Aliasing & Texture Caps)
- **Single-pass -> `MTLStorageModeMemoryless`:** Depth/stencil, MSAA resolve, tile-consumed G-buffers use **0 bytes DRAM** (`tbdr-pass-fusion.md`).
- **Segregate GPU-written RTs/UAVs outside shared `MTLHeap`s (`srt54558 #176`, `1666f8c`):** `MTLHeap` sub-allocations default to untracked hazards; keeping GPU-written RTs/UAVs outside shared heaps (`MACBOX_METAL_WRITABLE_TEX_HEAPS=0`) eliminates stale-write LUT NaNs at neutral FPS (`~23.7 FPS` M4 Pro) while keeping read-only streamed textures in `32 MiB` heaps.
- **Cross-pass transient aliasing (`WinMac d217a8a` `-1.0 GiB`):** Pack non-overlapping `[first_pass, last_pass]` lifetimes in `32-64 MiB` `MTLHeapTypePlacement` heaps (`MTLFence` on Metal 3 / `MTL4VisibilityOptionResourceAlias | MTL4VisibilityOptionDevice` on Metal 4), and disable 2x Retina backing `< 48 GB`.
- **2 MiB Windowed Pool Views (`BareMetalVI #1023`):** On M2 Pro 16 GB, **2 MiB windowed pool views** dropped peak `11.76-11.82 -> 9.36 GiB` (pool `7.75 -> 2.3 GB` vs `3.6 GB @ 16 MB` / `5.0 GB @ 64 MB`). Reading `1 MB` of a `2 GB` `bytesNoCopy` buffer still wires the **full `2.15 GB`**.
- **Texture caps, Mullion Metal 4 scratch & UMA kept-mip scaling (`Mullion #596/#600/#601`, `WinMac #25/#28`):** `MAX_TEX_DIM` cuts `-1.65 GiB` on 16 GB (`#1018`); watch `19,722` single-mip linear textures (`#500`). **`dttdrv/mullion #596/#600/#601`**: allocate stats heaps on demand (`4 GiB -> <=128 KiB`) and reuse immediate Metal 4 CB + residency on GPU completion signal (`d3d12_copy_memory` `4.2 MB -> <=32 KiB`). Scale kept-mip cap `< min(recommendedMaxWorkingSetSize, vm.global_user_wire_limit)`: `larp-macos cca07f5` (`512 -> 4,096 MiB` 128 GB: `-18%` re-reads, p99 `55-58 -> 52-54 ms`) and **`WinMac #25`** (`WINMAC_KEPT_MIPS_MB=16384` avoids `1,454 MiB` re-reads / 600f on 128 GB M4 Max). On 16 GB (`WinMac #28` M2 Pro: `5.26 GiB` wraps leave governor `1-42 MiB`), keep `512 MiB` + `1280x720` + `RETINA=0` (`12.1 -> 11.4 GiB`, `114 -> 78 ms` GPU).
- **Lossless vs Lossy (`apple_docs`):** `Lossless` cuts bandwidth (`Apple 10+` keeps lossless with `shaderWrite`). Only `MTLTextureCompressionTypeLossy` (`Apple 8+`, `Private`, non-BC) reduces wired RAM.
- **5-Step Idle `MTLHeap` Reclamation (`srt54558 b380877`, `llama.cpp #25937`):** Wait `MTLSharedEvent` -> `removeAllocation` + `commit` -> drain `>= 1` GPU CB -> `setPurgeableState:Empty` -> `NonVolatile` + re-add before reuse.

### 3.2 Metal 4 Placement Sparse (`MTLSparsePageSize.size64`) & Serialized Tile Remaps
- **Support (`apple_docs`, Metal Feature Set Tables Oct 2026):** Metal 3 (`macOS 15`): `MTLHeapTypeSparse` + `MTLResourceStateCommandEncoder` (textures only). Metal 4 (`macOS 26.0+`, `supportsPlacementSparse` `26.4+`): Placement Sparse Textures & Buffers (`placementSparsePageSize`) backed by `MTLHeapTypePlacement`, mapped via `MTL4CommandQueue.updateTextureMappings:` / `updateBufferMappings:`, synced to `MTLStageResourceState` (`Apple 8+` and **all `Apple 7` Macs** if `supportsPlacementSparse == true`, Note 9).
- **64 KiB Tiles, `AEMONET 0002` & `LARP_ALIAS_TILED=0` Ban (`vodka a446760`):** Use **`MTLSparsePageSize.size64`** (`Private`, `32-64 MiB` heaps) for bounded-churn streamed textures (`incoai/splash 1.2.0`), **NEVER for transient RT/depth alias pools** (`LARP_ALIAS_TILED=0` disables TBDR compression and breaks depth constraints). For Metal 4 sparse daemons, serialize overlapping `MTL4CommandQueue` tile mappings (drop `KICK_AGAIN`, `KICK_PATIENCE_MS 50->10 ms`, `TILES_SESSION_LOCK`, `Run::Zeros` first): `84.2% -> 0.0%` flicker, `810x` fewer `50-90 ms` remaps.

### 3.3 Invisible Per-`MTLCommandQueue` AGX Scratch Explosion (`BareMetalVI #8/#1023`)
- **Bit-exact TG-size scaling (`mac_verified`, M2 16 GB, `BareMetalVI #1023`):** Hidden `IOAccelerator` private scratch (`currentAllocatedSize=0`) allocates in full even for 32-thread dispatches and scales strictly with **`maxTotalThreadsPerThreadgroup`**: **`32 -> 920 MiB`**, **`64 -> 960 MiB`**, **`256 -> 1,224 MiB`**, **`1,024 -> 2,259 MiB`** (`2` queues @ `1,024` = **`4,468 MiB`**; `+2.4/+4.8/+7.4 GB` for 1/2/3 queues on M2 Pro 27). **Zero public Metal 3.2/4 API cap exists.** Consolidating onto **1 `MTLCommandQueue`** removed the `~5 GB` jump (18.9 min on 16 GB M2 Pro).
- **Mitigations:** Keep **ONE shared `MTLCommandQueue`/`MTL4CommandQueue`**, tighten **`maxTotalThreadsPerThreadgroup`** on spilling PSOs, set **`maxCallStackDepth=1`** where applicable, flag dynamic `thread` arrays `> 256 B/thread`, and on `Apple 7/8` bind a dummy 16 B `[[threadgroup(0)]]` param (`KK_WORKAROUND_19`).

### 3.4 Verified 16 GB vs `>=24 GB` Staging Kit (`srt54558 fa67d6d/#66/#91`), Streaming & PSO Hygiene
- **RAM-Tiered Chunked Staging (`mac_verified`):** On `<=18 GB`, keep `BUF_HEAP_BYTES=8 MiB`, `SPLIT_WRAPS_MB=32`, `TIGHT_HEAPS=1` (`<=512 KiB` in `2 MiB` heaps), `DEPTH_TWIN_POOL` drain, `ir_cache <= 64`, `<= 4` workers (`~23 min @ ~10 FPS` M1 Pro 16 GB). **16 GB M1 Pro RT-ON Recipe (`AmericasLauncher v3.0.2 #8`):** `MACBOX_STREAM_BUDGET_MB=2200` + `MACBOX_METAL_LAZY_CPU_WRAPS=0` runs `srt54558` with RT ON at `~10.5 GB` GPU (`0` OOM/faults). On `>=24 GB`, `srt54558 #66/#91` (`BUF_HEAP_BYTES=64 MiB` + `12` detile workers + bucket-aware `16 MiB` staging chunks + `>=24 GiB` warm pool) cuts `res_commit -67%`, `detile -41%`, `upload_ms -36%`, and speeds burst detile **~6x** (`-38.5%` `>150 ms` hitches).
- **Bounded Streaming & PSO Traps:** Cap DirectStorage staging (`SCRATCH_KEPT`: `128 -> 32 MiB`) with `F_NOCACHE`; use `NSDataReadingMappedAlways` on USB APFS (`19.0 -> 12.2 GB`, `nxnative #1817`), filter fragment-less PSOs (`MacBox #44`), use 1 `MTL4Compiler` per device (`KK_WORKAROUND_11`), and wrap PSO compile/teardown in `@autoreleasepool` (`617 MiB/86 s` leak without).

---

## 4. v3.14 `16-24 GB` UMA Envelopes & Mip-Cache Thresholds (`BareMetalVI #1152/#1153/#1156`, `WinMac #25/#630`)

- **BareMetalVI `16-18 GB` & `24 GB` HW RT Memory Capping (`#1152/#1153/#1156`, beta `05cf932e` / `3bdaa61`, merged):**
  - On `16-18 GB` Macs running `--hardware-rays`, combining a **`2,000 MB` world cap**, **`BAREMETAL_LOST_WRAPS=1`**, and **60-frame idle RT reclaim** dropped 20-minute city peak memory from **`14.0 -> 12.6 GB`** (`#1153/#1156`).
  - On `24 GB` M4 Pro (`#1152`), beta `05cf932e` held RT `held_mb` flat at **`757 MB`** (versus **`2,869 MB`** OOM prior), completely eliminating highway-driving black screens and GPU OOM crashes.
- **`4 GiB` Minimum Zero-Evict Mip Cap on 36+ GB Macs (`WinMac #25`, M3 Max):** Measuring mip-cache working sets on M3 Max confirmed **`4 GiB`** is the smallest cap achieving **`0` ceiling evictions** (`3,138 MiB` peak live mips), whereas `2 GiB` continued evicting actively during traversal.
- **`WINMAC_KEPT_MIPS_MB=768` Thrash Trap on 18 GB (`WinMac #630`, `ropro64` M3 Pro 18 GB v0.1.18 A/B):** Hard-capping `WINMAC_KEPT_MIPS_MB=768` forced **`27,000-33,000` mip evictions per `600` frames** and `GRAVE` release spikes even while **`3-4 GiB` of UMA headroom remained free**. Always tie mip-cache eviction ceilings to actual `memory::Budget(device)` / pressure signals rather than an overly tight static `768 MiB` floor.

---

## 5. v3.15 UMA Traps, 16 GB Pool Cliffs, Heap Ordering & PC-to-16 GB Anti-Fragmentation Frontier

### 5.1 Fatal ARC View-Pool Leak (`WinMac #828/#847/#871`, `mac_verified` Trap)
- **Bug:** Combining `WINMAC_METAL_VIEW_POOL=1` with `RELEASE_BATCH=1` tripped an ARC tagged-pointer / deferred-release retention leak on `MTLTexture` views:
  - **M5 Air 16 GB (`#828`):** **`59,439 / 59,440`** pooled texture views leaked within `4.5 min`.
  - **M3 Pro 18 GB (`#847/#871`):** Texture heaps ballooned **`1,968 -> 5,920 MiB`**, pushing device memory to **`15.31 GiB`**, causing **`73` GPU errors** and **`9` queue replacements**.
- **Rule:** Never pool Objective-C / Metal view handles behind batched raw-pointer retention queues without explicit `CFRelease` / `@autoreleasepool` ownership audits and live live-view high-water assertions.

### 5.2 The `16 GB` `1280x800` / `1440p` `+1.3 GiB` High-Tier Pool Cliff (`WinMac #674`, `mac_verified`)
- **Discovery:** On Xbox Series S profiles, selecting `1280x800` (common on **16:10 MacBook Air/Pro displays**!) or `1440p` crosses the title's resolution threshold into **Series X high-tier memory pools**, adding **`+1.3 GiB`** of instant resident pressure:
  - **M5 16 GB:** Staying strictly at **`1920x1080` or `1280x720`** (16:9) dropped footprint from **`11.2 - 11.3 -> 9.8 - 9.9 GiB`** and cut dropped textures from **`~7,500 -> 0`**.
  - **M4 16 GB:** Cut null texture views **`110.2 -> 76.6`** with **`7.66 GiB`** max wrapped memory.
- **Rule for 16 GB MacBook Port Launchers:** Default 16 GB Macs to exact 16:9 **`1920x1080`** or **`1280x720`** virtual outputs (letterboxed on 16:10 panels if needed) rather than `1280x800`.

### 5.3 Dead-End Mip Cap (`WinMac #871`), Queue Heap Ordering (`BareMetalVI #1138/#1139`), macOS 27 Eviction (`#1085`) & `ZverDVD`
- **`WINMAC_KEPT_MIPS_MB=128` Dead End (`WinMac #871`, `mac_verified`):** Tightening the mip ceiling down to `128 MiB` triggered **`~9.7 GiB`** of continuous mip flushes, regressed FPS **`-16.9%`**, and spiked **`p99 +32 ms`** **without reducing swap** (note: treat any `#871` positive throughput claims carefully where FG was active; the `-16.9%` / `+32 ms` / `9.7 GiB` flush pathology is a clear negative result). In contrast, sizing **`WINMAC_RT_POSITIONS_MB=512`** cleared all **`47` RT position-buffer copy refusals**.
- **Enable Heap Ordering at Queue Creation (`BareMetalVI #1138/#1139`, `mac_verified`):** Turn on heap hazard/ordering tracking **when creating the command queue before attaching memory pools**; retrofitting ordering afterward missed early pool aliases. Fixing queue-init ordering dropped stale depth hazards from **`162 / 3,072 -> 0`**.
- **macOS 27 Residency Eviction Stalls (`BareMetalVI #1085`, open):** On macOS 27, OS residency eviction still induces **`~0.7 s/CB`** (`1-2 FPS`) stalls under tight memory; **`=heap` mode is NOT a reliable fix** (still hit **`12 / 13` stalls**).
- **RT Reclamation Stability vs Residual Non-RT Growth (`BareMetalVI #1152`, `mac_verified`):** RT reclamation holds RT memory completely flat (**`757 MB`** on `24 GB`, **`1,520 MB`** on `48 GB`), while a small non-RT heap growth leak remains open in active tracking.
- **ZverDVD Shared-Shape & Shadow Eviction Wins (`ZverDVD`, `mac_verified`):** `SHAPES_SHARED` collapsed redundant collision/shape buffer footprint **`460 -> 16 MiB`** (`-96.5%`) alongside `SHADOW_TYPED_EVICT` for bounded shadow-map pool turnover.

### 5.4 PC-to-16 GB Anti-Fragmentation Frontier Pack (`TIER-B` - `pc_verified_mac_untested`)
> **Epistemic Quarantine:** Proven on constrained PC VRAM (`vodka-continued` / `larp-more-better`); validate via 60-minute `FG=0` ABBA on `16 GB` M3/M4/M5 Macs before making default.
1. **Fullest-First Compaction & Draining-Victim Protection (`vodka-continued #788`, `pc_verified_mac_untested`):** When evicting or relocating suballocations out of fragmented placement heaps, select the **most fragmented / draining victim heap** and forbid new allocations into a draining heap while packing live survivors fullest-first (eliminated **`70 - 177 MiB` stranded fragmentation** and **`35,000 no_room` allocation failures** on PC).
2. **Single-Chunk `2 MiB` Geometry Heaps Under `<12 GiB` Working Sets (`vodka-continued #787`, `pc_verified_mac_untested`):** Under `<12 GiB` working-set budgets (matching 16 GB Macs' `~11.84 GiB` Metal ceiling), carve dynamic geometry out of **`2 MiB` single-chunk heaps** rather than oversized `32-64 MiB` slabs (reclaimed **`88 - 102 MiB` pinned dead geometry space** on PC).
3. **Fence-Retired Alias-Pool Heap Reuse Across Settings Changes (`vodka-continued #802` / `larp-more-better #146`, `pc_verified_mac_untested`):** When changing resolution/quality settings, fence-retire and **reuse the existing alias-pool `MTLHeap` backing** instead of allocating a brand-new pool before releasing the old one, preventing a **`1.5 - 1.9 GiB` double-spike OOM** on 16 GB Macs.
4. **Dead End Warning (`8528ef87`):** **Do NOT lazily defer allocation of cleared render targets** until first draw - titles that read back or composite freshly cleared RTs before any draw into them render **blank menus**.

---

## 6. v3.16 `4 MiB` Lazy Residency, Zero-Swap Compressor Wall, `Apple7` Placement Sparse Law & PC-to-16 GB Transfers

### 6.1 Universal `4 MiB` Lazy Residency Granularity (`Hayt #73`, merged `v0.2.0`, `mac_verified`)
- Switching **`HAYT_METAL_LAZY_STEP_MB`** from `32 MiB` down to **`4 MiB`** eliminated coarse residency over-commitment and CPU gap stalls across both large and 16 GB Macs (`FG=0`):
  - **M4 Max (`FG=0` warm ABBA):** Median native FPS **`37.45 -> 39.67`** (**`+5.9%`**), `cpu_gap` **`1.2 - 1.4 -> 0.0 ms`**, lazy resident footprint **`1,408 -> 756 - 760 MiB`** (**`-46.2%`**); Fast-Drive **`29.10 -> 30.70 FPS`** (**`+5.5%`**).
  - **M5 Air 16 GB (`FG=0`):** Lazy resident footprint cut by **`-684 MiB`** (`1,344 -> 660 MiB`, **`-50.9%`**), preserving crucial headroom inside the 16 GB UMA envelope.

### 6.2 `Zero Swap != Zero Pressure`: Darwin VM Compressor Telemetry & 3-Hour Leak Soak Protocol (`BareMetalVI #1238/#1242`, `HybridMac #101/#103/#105/#117`)
- **The Zero-Swap Illusion (`BareMetalVI #1238/#1242`, `mac_verified`, M4 16 GB):** Reporting `swap = 0 MB` hides catastrophic Darwin VM memory-compressor churn. Instrumenting **`host_statistics64(HOST_VM_INFO64)`** on a 16 GB M4 session with **`0` disk swap** exposed **`1,419,920` compressed pages**, **`1,005,105` decompressed pages**, **`878,341` page-ins**, and **`3,909 MB` mean / `5,779 MB` peak compressor occupancy** - burning CPU cycles and stalling frame pacing long before disk swap triggers!
  - **Telemetry Law:** Always log `compressor_page_count`, `compressions`, `decompressions`, and `pageins` via `host_statistics64(HOST_VM_INFO64)` alongside `phys_footprint` and `swap_mb` on 16-24 GB benchmarks.
- **3-Hour Soak Leak Localization & Confounder Trap (`HybridMac #101/#103/#105/#117`, `mac_verified`):** On 16 GB Macs, a monotonic **`~33 MB/min`** leak can stay invisible in short 5-15 minute runs yet crash at ~2-3 hours (`#105`). Use a 3-hour soak protocol sampling per-subsystem Metal heap / ObjC ARC / allocator counters every 10 minutes, and **reject pre-launch system memory saturation confounders** (stale background browser/Xcode pressure already pushing compressor occupancy high before process launch).

### 6.3 Apple Metal Feature Table Law (Oct 23, 2026): `supportsPlacementSparse` Includes `Apple7` macOS
- **Official Apple Gate (`apple_docs`, Metal Feature Set Tables Oct 23, 2026, Footnote 9):** **`supportsPlacementSparse`** is universal across **`Apple8+`** (M2-M6) **AND explicitly supported on all `Apple7` (M1) macOS devices** (Footnote 9).
- **Engineering Rule:** Always gate placement-sparse heaps via runtime **`[device supportsPlacementSparse]`** (`device.supportsPlacementSparse`) - **never hard-exclude `Apple7` / M1** with a family check!

### 6.4 PC-to-16 GB UMA Transfers (`TIER-B` - `pc_verified_mac_untested`, `larp-more-better #1345/#1346/#1390/#1391`)
> **UMA Adaptation Law:** Discrete-VRAM PC strategies that "migrate" evicted textures into CPU-side shared buffers are **counterproductive on Apple Silicon UMA** because CPU RAM and GPU memory share the same physical pool. On macOS UMA, eviction must **destroy/reclaim physical backing** (`MTLHeap` deallocation / placement-sparse unmap / `MTLResourcePurgeableStateEmpty`), never move bytes into another host buffer.
1. **Empty-Heap Retention Ceiling (`larp-more-better #1345`, `pc_verified_mac_untested`):** Cap retained empty heaps so pooled standby memory drops **`544 -> 160 MiB`**. **CRITICAL EXCLUSION:** Port ONLY the empty-heap retention cap; **STRICTLY EXCLUDE `#1345`'s `128 MiB` mip-cap knob** (already proven a `100%`-hit flush-storm dead end on Mac: `dead-kept-mips-128-flush-storm`!).
2. **Paired UAV Counter `swap_remove` (`larp-more-better #1346`, `pc_verified_mac_untested`):** Replacing linear scan deletion on paired UAV counter tracking tables with `O(1)` `swap_remove` dropped work **`1,000,000 -> 0` scans** (**`17.28 -> 0.0006 ms`**).
3. **Demand-Committed Placement-Sparse Buffers (`larp-more-better #1390`, `pc_verified_mac_untested`):** Back oversized sparse guest buffers with demand-committed placement-sparse pages gated via runtime **`device.supportsPlacementSparse`** (covering M1 `Apple7` through M6 `Apple11`).
4. **Pressure-Gated Background `MTLHeap` Refill (`larp-more-better #1391`, `pc_verified_mac_untested`):** Refill standby `MTLHeap` slabs asynchronously only when `HOST_VM_INFO64` compressor occupancy and `recommendedMaxWorkingSetSize` headroom are clear; pause refills immediately under 16 GB pressure and reclaim backing instead of migrating to shared CPU memory.
- **60-Minute Validation Test:** Run 60-minute `FG=0` traversal ABBA on M4/M5 16 GB logging `HOST_VM_INFO64` compressor peak, `phys_footprint`, `no_room` faults, and `0` OOMs/hitches.

## 7. v3.17 Unified-Memory Suballocation OOB, Whole-Heap Amplification, Flat PSO Arena, `base_mip` Remapping & Telemetry Traps

### 7.1 Silent GPU->CPU Unified-Memory Overwrites & Suballocation OOB (`HybridMac #170`, `apple_docs` + XNU `vm_map.c`)
- **Zero-Fault Corruption Mechanism:** Inside coarse `makeBuffer(bytesNoCopy:)` wraps where `MTLBuffer.length >>` the logical guest suballocation, GPU out-of-bounds writes land in valid RW `16 KiB` host pages with **zero GPU page faults** and silently overwrite adjacent CPU/guest data structures.
- **Shader Validation & Binary-Archive Blindspot (`apple_docs`):** `MTL_SHADER_VALIDATION_GLOBAL_MEMORY=1` validates accesses against the enclosing `MTLBuffer.length` (missing intra-buffer logical suballocation OOB) and is **incompatible with Metal Binary Archives** (binary archives must be disabled during Shader Validation runs).
- **Residency & XNU VM Synchronization Traps (`apple_docs` + XNU `osfmk/vm/vm_map.c`):**
  - `MTLResidencySet.removeAllocation(_:)` + `commit()` is **NOT CPU-GPU synchronized** across concurrent async FG or upscaler queues; unmapping or recycling backing pages before every reader queue signals completion causes live UAF/corruption.
  - XNU skips copy-on-write on wired VM entries (`should_cow_but_wired` in `vm_map.c`) and rounds `mach_vm_protect` granularity to **`16 KiB` host pages**, so sub-`16 KiB` page protections cannot isolate packed guest suballocations.
- **4-Probe Diagnostic Protocol:**
  1. **Logical Bounds Check:** Instrument shader/upload ranges against the **logical suballocation byte size**, never the coarse `MTLBuffer.length`.
  2. **Shader Validation `zerofill` Sweep:** Run with Metal Shader Validation (`zerofill` enabled) and **Metal Binary Archives explicitly disabled**.
  3. **Cross-Queue `MTLSharedEvent` Quarantine:** Defer `removeAllocation + commit()`, slab reuse, and `munmap()` behind `MTLSharedEvent` completion across all active queues (graphics, compute, async FG/upscaler).
  4. **XNU VM Boundary Audit:** Inspect live mappings with **`mach_vm_region_recurse_64`** to verify protection flags, wired state, and `16 KiB` alignment boundaries around suspected corruption addresses.

### 7.2 Whole-Heap Residency Amplification & Hard Limits (`apple_docs`, `MTLResidencySet` Spec + `Hayt #92`)
- **Whole-Heap Amplification Law (`apple_docs`):** Adding even **one** resource allocated from an `MTLHeap` to an `MTLResidencySet` makes the **entire `MTLHeap` resident**. Never mix cold or streaming allocations into a permanently hot `MTLHeap` expecting per-resource eviction.
- **Hard Set Ceiling (`apple_docs`):** Both `MTL4CommandQueue` and `MTL4CommandBuffer` enforce a hard cap of **32 residency sets**.
- **Soft Performance Threshold vs Hard Cliff (`apple_docs` + `Hayt #92`):** `device.recommendedMaxWorkingSetSize` is a **performance guidance threshold, NOT a hard allocation cap**; approaching `~98%` of the threshold triggers steep UMA/IOGPU cliff latency (observed at **`17.4 / 17.8 GiB`** in `Hayt #92`).

### 7.3 `4 KiB` libc++ `std::deque<std::string>` PSO Bloat (`dttdrv/mullion #833`, `fd851b3`, merged, `mac_verified_adjacent`)
- Storing per-PSO input-layout attribute names in `std::deque<std::string>` allocates a **`4 KiB` libc++ deque block per PSO**. Replacing `std::deque<std::string>` with a contiguous flat string arena reclaimed **`-133 MB`** across **`35,000` PSOs**.

### 7.4 Centralized Logical->Physical `base_mip` Remapping (`FDS c83355b`, `mac_verified`)
- When clamping high-resolution textures on 16/18 GB Macs (`MAX_TEX_DIM=512/1024`), centralize logical-to-physical mip translation: skip operations where **`logical_mip < base_mip`** and compute **`physical_mip = logical_mip - base_mip`** consistently across BC and uncompressed texture copies, `depth32_pair`, and `resolve_subresource` paths to avoid out-of-range mip writes and mismatched sampling.

### 7.5 Host Telemetry & Timeout Accounting Traps (`Hayt #124/#130`, merged `v0.3.0`, `mac_verified`)
- **`proc_listchildpids()` Return Unit (`#124`):** Darwin's `proc_listchildpids()` returns the **number of child PIDs (count), NOT bytes**; treating the return value as a byte length caused `0.00 GB` child RAM reporting under Mast. Iterate the returned PID count and sum per-PID `proc_pid_rusage` footprint.
- **Semaphore Timeout Error Accounting (`#130`):** `20 s` semaphore wait timeouts (`mtl4_wait_sem_for`) must **increment `gpu_errors`** and flag the run as faulted instead of halting silently with `gpu_errors=0`.

---

## 8. v3.18 C Pointer-Set Metal 4 Residency, 16-18 GB 8-Switch Paging/Unwiring, XNU `ri_phys_footprint` Law & 1440p Pro RT Heap

### 8.1 Flat C Pointer-Set Metal 4 Residency & Batched `addAllocations:count:` (`dttdrv/mullion #838`, merged `ad79c501`)
- Replacing per-CB `NSMutableSet` tracking (`allocations`, `carried`, `transient`, `spare`), one-by-one `[MTLResidencySet addAllocation:]` calls, and per-resource `respondsToSelector:@selector(iosurface)` checks with an open-addressed C pointer hash set (`metal4_ptr_set` with tombstone slots), zero-churn ownership transfer on `carried` hits, typed `metal4_resident_flags`, OOM insertion checks, and batched **`[MTLResidencySet addAllocations:count:]`** at `metal4_commit` delivered **`3.17x`** combined fork microbench throughput (`mac_verified_adjacent`).

### 8.2 16-18 GB 8-Switch Granular `8 MiB` Paging, Lazy-Wrap Unwiring & XNU `ri_phys_footprint` Divergence (`WinMac #934/#903/#910/#912`, XNU `osfmk/kern/task.c`)
- **8-Switch Memory Pack (`#903`, `#910`, `#912`):** `WINMAC_PAGER_STEP_MB=8`, `WINMAC_PAGER_SPLIT_SMALL=1` (`Buddy::take_high` segregating 4 KiB small-page slots from large streaming steps so steps can empty and decommit), `WINMAC_PAGER_DEFER_CPU_WRAP=1` (keeps untouched CPU-half steps out of Metal), `WINMAC_METAL_LAZY_STEP_MB=8`, `WINMAC_METAL_TIGHT_SPANS=1` (256 KiB-aligned trimmed spans + multi-edge `within_step` clipping), `WINMAC_METAL_EVICT_LAZY_WRAPS=1` (proactively unwires cold `>= 300`-frame untouched lazy wraps once >=70% working-set budget), `WINMAC_METAL_EVICT_IDLE_WRAPS=1`, and `WINMAC_METAL_EVICT_SPANS=1`.
- **Isolated `off / on / off / on` Paired A/B (`WinMac #934`, stock `v0.1.23`, Apple9 M3 Pro `18 GB`, `0` shader misses, `0` GPU errors):**

| Metric (`WinMac #934`, M3 Pro 18 GB) | `off` mean | `on` mean | Delta (`on` vs `off`) |
| :--- | :---: | :---: | :---: |
| Metal `device.currentAllocatedSize` (mean / max) | `11.85 / 12.15 GiB` | **`8.71 / 8.90 GiB`** | **`-3.14 GiB` (`-26.5%`)** |
| Governor over target (`11.72 GiB`) | `45.3%` | **`0.0%`** | **`-100%`** |
| Peak swap used (`vm.swapusage`) | `2,343 MiB` | **`1,872 MiB`** | **`-471 MiB` (`-20.1%`)** |
| Swapouts / Swapins during 60 s (`vm_stat`) | `49,954` / `15,804` | **`30,056` / `9,504`** | **`-39.8%` / `-39.9%` (`~-40%`)** |
| Compressor (med / max) | `3,232 / 3,580 MiB` | `3,532 / 3,792 MiB` | `+300 MiB` (absorbs unwired cold RAM!) |
| Activity Monitor `ri_phys_footprint` (med / max) | `13.15 / 13.45 GiB` | `13.02 / 13.37 GiB` | `-0.13 / -0.08 GiB` (flat!) |
| Frame time p95 / Measured FPS | `65.8 ms` / `17.77` | **`60.8 ms` / `17.87`** | **`-5.0 ms` p95 (`+0.10 FPS`)** |

- **Strict `<= 18 GB` Gate:** On a `24 GB` Mac with headroom to spare, the finer wrap/re-wrap overhead netted **`-0.4 FPS`** -> **gate this 8-switch pack strictly to `ram_gb <= 18` Macs!**
- **XNU `ri_phys_footprint` vs `currentAllocatedSize` Law (`apple_docs`, XNU `osfmk/kern/task.c`):**
  - Activity Monitor's "Memory" column (`proc_pid_rusage` `ri_phys_footprint`) uses XNU **`alternate_accounting`** and **includes `internal_compressed`** pages.
  - Mere `MTLResidencySet` removal leaves `bytesNoCopy` `MTLBuffer` wrappers counted in `device.currentAllocatedSize` and pinned against compression. **Destroying / unwiring `bytesNoCopy` `MTLBuffer` wrappers** lowers `device.currentAllocatedSize` (`-3.14 GiB`) and lets the Darwin VM compressor compress cold anonymous host pages in RAM (`+300 MiB` compressor -> **`-40%` disk swap I/O** and **`-5.0 ms` p95**), while `ri_phys_footprint` naturally stays flat because those pages moved from wired/IOKit into `internal_compressed`.
  - To actually drop **`ri_phys_footprint`**, release/reclaim the host pages via **`madvise(..., MADV_FREE_REUSABLE)`** or **`vm_deallocate`** (NOT plain `MADV_FREE`, which does not immediately reduce XNU `phys_footprint`).

### 8.3 `>= 2560 * 1440` Pro RT Heap Off-by-One Fix (`Hayt #242`, merged, `mac_verified`)
- Raising `needs_pro_rt_heap` in `crates/hayt-game/src/gi_ultra.rs` from `> 2560 * 1440` to **`>= 2560 * 1440`** fixed a render-target heap overflow crash at exact `2560x1440` with Ultra GI (`global_illumination_quality = 3`) and high RT shadows (raising Series X RT heap `2,199 -> 3,584 MiB` and 64 KiB page pool `710 -> 1,536 MiB`, M4 Max `25.05 med FPS`, `0` GPU errors). Always use inclusive **`>=`** pixel-area thresholds for 1440p/4K heap tiering!
