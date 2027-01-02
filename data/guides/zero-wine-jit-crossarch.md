# Zero-Wine Mast, ARM64EC CrossArch, FEX SMC & `< 4 GiB` Swift Fix (M1-M6)

> **Blueprint `v1.0` · `Playbook v3.18` · `Schema 2.1` (Updated 2027-01-02):** Losslessly split from `aot-hw-tso-post-rosetta.md` (CrossArch ARM64 Wine 12 benchmarks, Zero-Wine Mast 1.0.40, `MetalSharp-Wine v18` FEXCore SMC, and `Mast #161` / `WinMac #881`) and expanded with Playbook v3.18 primary audits: signed `Mast 1.1.0+` ARM64EC guest default (`Hayt #65` `6b675f2`), ARM64 Wine low-address `malloc < 4 GiB` vs Swift `LeastValidPointerValue = 0x100000000` extra-inhabitant crash (`ZverDVD #36`, Apple Swift stdlib / `HeapObject.cpp` / `libmalloc` `src/malloc.c`), and single-process ARM64 runtime JIT with 4-file signed HW-TSO loader borrow (`everycardcollected/xnative` v89 `9d66cf5`, multi-Mac portability `hypothesis`). Hardware/ABI/stdlib rules are `apple_docs`/`guest_exact`; console port measurements are `mac_verified` (`FG=0`); adjacent emulator metrics are `mac_verified_adjacent`. For Post-Rosetta static AOT lifting, Track A/B1/B2 entitlements, `M1-M6` ISA matrix, AVX2->NEON lowering, `x18` ABI, `preserve_none`, and `MAP_JIT`, see sibling blueprint **`aot-hw-tso-post-rosetta.md`**.

---

## 1. Zero-Wine `Mast 1.1.0+` ARM64EC Guest Default (`Hayt #65` `6b675f2`, `mac_verified`)

### Defaulting Zero-Wine Mast to ARM64EC on Signed `Mast 1.1.0+`
Replacing the dedicated shader-translation bridge with an explicit Mast guest choice defaults automatic selection to the **ARM64EC guest** on signed **`Mast 1.1.0+`** (keeping `--runtime mast` for explicit `x86-64`). Both guests share the same Windows executable, Metal bridge, native helpers, and shader cache format, keyed per Mast container (`mast inspect` resolves the active executable container).

| Host & Workload (`Hayt #65`, warm `FG=0` ABBA) | Delta (`ARM64EC` vs `x86-64` Mast) | Key Telemetry |
| :--- | :---: | :--- |
| **Fanless M5 Air 16 GB** (`Apple10`, `16 GB`) | **`+18.6%` mean / `+23.2%` med / `+31.4%` min FPS** | `sync_ms -37.0%`, `comp_ms -31.9%`, `worst_ms -21.6%`; `cpu_gap` stays flat at **`12.8 ms`** vs **`69.5 ms`** thermal spike on x86-64 |
| **M4 Max** (`Apple9`, `64 GB`) | Reduced CPU submit/compile overhead | `sync_ms -27.1%`, `comp_ms -23.4%` |
| **Signed Release Smoke (M5 Pro 48 GB, macOS 27.3.1)** | Clean playable world boot | `0` GPU errors across sampled frame summaries, clean exit |

### Conditional `mimalloc` `.CRT$XLY` Init & Team ID Bridge Signing
- **Conditional `mimalloc` Preload Hook (`apps/hayt/src/mimalloc_start.rs`):** Keep the standard Rust/MSVC entry point. Under Mast, initialize `mimalloc` inside `.CRT$XLY` **only if the runtime is still preloading**, and register the thread-exit cleanup hook **only when this code performed that initialization**. Wine keeps its existing allocator lifecycle untouched so dual-runtime binaries never double-initialize or leak thread-exit hooks.
- **Team ID Bridge Signing & Container Cache Isolation:** Sign companion native Metal bridge `.dylib`s under the same Team ID as the signed Mast launcher (matching Hardened Runtime library-validation rules), and isolate default shader caches by inspected Mast container path (`mast inspect`) because both ARM64EC and x86-64 builds share the same executable basename.

---

## 2. ARM64 Wine `malloc < 4 GiB` vs Swift `LeastValidPointerValue = 0x100000000` (`ZverDVD #36`)

### Exact Swift Runtime Root Cause (`apple_docs` / Swift stdlib + `HeapObject.cpp` + `ZverDVD #36`)
On native macOS arm64 binaries, the 4 GiB `__PAGEZERO` segment guarantees no heap allocation ever lands below `0x100000000`. Under **ARM64 Wine**, early dyld/CRT constructors (including `init_x18_legacy`) run **before** `ntdll` `virtual_init()` reserves the low 4 GiB guest address range, so `libmalloc` can randomly place its initial tiny/nano malloc regions below `4 GiB`.
- **Swift Extra-Inhabitant Misclassification (`swift_getHeapObjectExtraInhabitantIndex`):** Apple's Swift runtime defines **`LeastValidPointerValue = 0x100000000`** (`4 GiB`). When Swift copies enum/Optional payloads holding an Objective-C/Swift heap pointer `< 4 GiB`, `swift_getHeapObjectExtraInhabitantIndex` misclassifies that valid pointer as an **extra inhabitant (`Optional.none`)** and **skips the payload retain**.
- **Asymmetric Release (`HeapObject.cpp` `swift_release`):** On destruction, `swift_release` checks **`(intptr_t)p > 0`** (true for a positive `< 4 GiB` pointer!) and decrements the refcount anyway, prematurely freeing live macOS framework objects!
- **Observed Fault Chain (`ZverDVD #36`, M1 Pro 32 GB, macOS 27.3, ARM64 Wine 11.23):** `_swift_release_dealloc` <- `URLComponents` <- `XTFontStaticRegistry` <- CoreText <- `win32u.so` `freetype_load_fonts` <- `font_init` <- `init_user` (inside a `pthread_once`, leaving `os_once_t` or `szone_malloc_should_clear` `os_unfair_lock` permanently locked and cascading into `tiny_malloc_from_free_list` crashes/hangs). All `12/12` inspected faults involved a `< 4 GiB` object; identical CoreText calls in a native Mac binary hit **`0/480`** faults.

### Single-Threaded `malloc_zones[0]` Rotation Fix (`21-malloc-above-4gb.patch`, `libmalloc` `src/malloc.c`)
At the end of `ntdll`'s `virtual_init()`, immediately after reserving the remaining low `< 4 GiB` address space and **strictly while the process is still single-threaded**:
1. Walk `mach_vm_region(..., VM_REGION_EXTENDED_INFO)` for `addr < (1ULL << 32)` checking `info.user_tag >= VM_MEMORY_MALLOC && info.user_tag <= VM_MEMORY_MALLOC_NANO`.
2. If any malloc region already exists below `4 GiB`, fetch `malloc_get_all_zones`, capture `before = (malloc_zone_t *)zones[0]`, call `malloc_create_zone(0, 0)` (guaranteed `>= 4 GiB` because low range is now reserved), and rotate default zone slot `0` via:
   ```c
   malloc_zone_unregister(before);
   malloc_zone_register(before);
   ```
- **MANDATORY SINGLE-THREADED SAFETY LAW (`apple_docs`, Apple `libmalloc` `src/malloc.c`):** Apple's `_find_registered_zone` scans `malloc_zones[0..initial_num_zones]` **lock-free**! Rotating `malloc_zones[0]` via unregister+register is safe **ONLY during single-threaded early `virtual_init()`** before any Wine, dispatch, or CoreText worker thread is spawned. Never rotate default malloc zones in a multi-threaded process.
- **Measured Impact (`ZverDVD #36`, side-by-side first starts `wineboot --init` on M1 Pro macOS 27.3):**
  - Stock ARM64 Wine 11.23: **`11 / 36`** faults (`6` failed/hung starts).
  - With `keep_malloc_above_4gb`: **`0 / 36`** faults (`0` failures; earlier variant also **`0 / 97`**).

---

## 3. Native ARM64 Wine 12 + CrossArch Gameplay A/B, TEB Traps & 16 GB Lift (`WinMac #136/#200/#517/#524`, `vodka-macos b6791c3`)

*(Losslessly migrated from `aot-hw-tso-post-rosetta.md` Section 7.)*

### Native ARM64 Wine 12 + ARM64EC CrossArch Gameplay A/B (`WinMac #136`, M4 Max 64 GB)
First full Rosetta 2 vs Native ARM64 Wine 12 + ARM64EC CrossArch (`WINMAC_WINE_ARM64=1`) gameplay A/B on M4 Max 64 GB (`0` GPU errors):

| Metric | Rosetta 2 (`x86_64`) | ARM64 Wine 12 + CrossArch | Delta |
| :--- | :--- | :--- | :--- |
| Bridge round-trip (`call_ns`) | `57 ns` | `29 ns` | `-49%` |
| Submit CPU / frame | `11.12 ms` | `7.38 ms` | `-33.6%` (`-51.6%`/submit) |
| Texture/buffer `upload_ms` | Baseline | `-20%` | `-20%` |
| Compute / Graphics PSO compile | Baseline | `-32%` / `-56%` | `-32%` / `-56%` |
| CPU-to-GPU gap | `8.20 ms` | `2.80 ms` | `-65.9%` |
| `before_commit` idle / 5s | `776 ms` | `281 ms` | `-63.8%` |
| GPU utilization | `80.1%` | `91.6%` | `+11.5 pp` |
| Recording threads / Cold PSOs | `8` / `1x` | `5` (`x86_64 global_asm!`) / `~2x` | Remaining upside |
| Settled median FPS (`0` GPU errors) | `25.90 FPS` | `28.55 FPS` | **`+10.2%`** |

- **Primary WineHQ & Darwin Contracts:** WineHQ `signal_arm64.c` `__wine_unix_call_arm64ec` handles `x18` ABI switching across the Wine-Unix boundary. Darwin macOS 26.5+ provides per-thread non-inherited `thread_set_x86_64_compat()` HW TSO (distinct from Linux VM `PR_SET_MEM_MODEL_TSO`; `CrossArchitecture.framework` internals remain undocumented GPTK 4.0b4 binary behavior). Pre-signed `WINE_SIGNED_LOADER` binaries enable distribution without a `$99/yr` Apple Developer account.
- **CrossArch Non-Wine Completion Thread TEB Crash (`vodka-macos b6791c3`, fixed `#24`, M5 Pro 48 GB macOS 27.3):** D3DMetal releasing private `IUnknown` wrappers on native Metal completion threads lacking a Wine TEB reads `[x18 + 0x60]` with `x18` unset -> skip `SetPrivateDataInterface` and use committed resources before callback-dependent heap reservation.
- **macOS `26.4+` Legacy SDK `< 13.0` `x18` Abort & `#200` Benchmark (`WinMac #200`, `7b0f9b0`/`914ad41`):** Loaders linked with legacy macOS SDK `< 13.0` start threads with custom `x18` ABI already enabled (`TPIDR_EL0` bit 48 = `1`), aborting `os_set_custom_x18_abi_enabled(true)` with `c000001d`; inspect via `otool -arch arm64 -l`. M4 Max 64 GB macOS 27.2 benchmark: CPU submit **`9.74 -> 6.29 ms` (`-35.4%`)**, avg **`27.68 -> 28.91 FPS`**, hitches **`189 -> 111`**, skipped draws **`4,623 -> 127`**. Paid-team entitlement note: `-unmanaged` is blocked in free Xcode Personal Team UI.
- **Base M4 16 GB CrossArch Lift (`WinMac #524 d4e8a5d`, macOS 27.2.1, `RAYS=1`, `GOVERNOR=0`):** Native ARM64 CrossArch outperformed Rosetta 2 by **`+18-20%`** (`11.5-12.6` vs `9.6-11.1` native FPS, `0.4 ms` CPU gap, `109-190` vs `205-246 ms` worst frame), while FEX-darwin ran `2-4x` slower (`pat-crossarch-arm64-16gb-lift`). Keep `GOVERNOR=0` on 16 GB Macs where non-evictable overhead triggers `2.8 s` eviction-storm freezes.
- **1h 57m M6 32 GB Sustained Endurance (`WinMac #517`, `192,746` frames):** Native ARM64 CrossArch sustained **`+12%` higher median native FPS** than a matched 2-hour Rosetta 2 run (**`27.01` vs `24.13` med**), `0` GPU errors, flat `11.1 GiB` VRAM.
- **Fault-Routing Contrast & Runtime Context Fixes (`MetalSharp-Wine #293 5dbad4c` + `WinMac a28cc298` + `Hayt #30`):**
  - Unlike Rosetta 2's single process-wide `com.apple.rosetta.exceptionserver` rank-31 thread (`darwin-scheduler-present.md`), CrossArch/FEX delivers write-watch/guard faults **in-thread**. Apply `MetalSharp-Wine #293` (`5dbad4c`: fixes lost suspension signals, `ResetToConsistentState` stale ARM64 context causing `STATUS_INVALID_UNWIND_TARGET`, dual-mapping I-cache stale reads; passes `591-DLL` suite) plus `InSimulation` reset and `NotifyMemoryProtect` spinlock separation (`srt54558 #272`), and weak-link / `dlsym` `thread_set_x86_64_compat` (prevents macOS `27.3.1` SDK link failures like `WinMac #649`).
  - **Profiler Inline Unwind Freeze (`WinMac a28cc298`):** Invoking Wine's stack unwinder inline from a sampling profiler handler on ARM64 Wine/CrossArch freezes at `~13 s`; capture raw FP/LR pointers async-signal-safely and symbolize off-thread.
  - **ARM64EC `arch.h` Pattern (`vodka-macos 191501a`):** `#undef __x86_64__` / `#define __aarch64__ 1` after `<windows.h>`, coarse leaf batches, same-module allocator ownership.
  - **Mast 1.0.3 `SetEnvironmentVariableW/A(name, NULL)` IAT Shim (`Hayt #30`):** Deleting a non-existent env var must return `FALSE` with `ERROR_ENVVAR_NOT_FOUND`.

---

## 4. `Mast 1.0.40` Leaf Calls (31x), Lock-Free `mach_vm_remap` Write-Watch (`#161`), FEXCore SMC (20x) & `disableafp` (`-7%`)

*(Losslessly migrated from `aot-hw-tso-post-rosetta.md` Sections 7-9.)*

- **Same-Page JIT SMC Write Cliff (`vodka-macos #32`, open):** Mutable `lock cmpxchg` on the same `4 KiB` page as translated code collapsed throughput to **`56,849` vs `136-143 M` writes/4 s (`~2,500x`)**. Separate RX and RW allocations by `>= 16 KiB` (`InvalidJit` assert causality remains unproven).
- **`Mast 1.0.40` 61 Native ARM64EC Leaf Calls & CRT Fixes (`metalsharp/mast #129/#130/#70/#91/#96`, `mac_verified_adjacent`):**
  - Bypassing emulator thunk transitions accelerated SRW locks **`113.5 -> 3.7 ns` (`30.7x`)**, `256 B` alloc/free **`123.9 -> 4.2 ns` (`29.5x`)**, event waits **`120.1 -> 5.6 ns`**, `GetEnvironmentVariableA` **`1.1 -> 111 M/s`**, and `VirtualQuery` **`6.9 -> 186 M/s`** (paired with `Hayt #65` `mimalloc` init cutting ARM64EC shader replay `21.45 -> 10.55 s` on M5 Pro).
  - Enforces mandatory JIT code-cache invalidation + breakpoint handling (`#130` `0870295`), fixes ARM64EC CRT `ARM64_NT_CONTEXT.Pc` unwinding (`#70/#91`), and standardizes `SetEnvironmentVariableW/A(name, NULL)` (`#96`).
- **Lock-Free `mach_vm_remap` Shared-Alias Write-Back (`metalsharp/mast #161`, `f5cef5d`, merged, fixes `#152`, XNU `mach_vm_remap`, `mac_verified`):**
  - Resolves `#152`'s deterministic `3/3` ARM64EC `VirtualProtect(PAGE_READONLY)` write-watch `SIGBUS` (`ESR 0x9200004f`, which previously blocked ARM64EC default on Mast 1.0.40) -> **`0` faults**, **`EXIT=0`**, **`p50 = 33.3 ms` / `p99 = 34.1 - 34.2 ms`**, **`181,574` VEH faults** (`+19%` vs `#160`; author-reported `~2 us` micro-estimate remains unverified by isolated ABBA).
  - **Mechanism:** Establishes a non-executable RW shared alias via XNU **`mach_vm_remap`** (strict **W^X**, PIPT cache-coherent) so VEH performs lock-free write-back without toggling guest page permissions; preserves **ARM64 atomics**, checks mapping **generation counters**, and discards alias views cleanly on `VirtualFree`.
- **`MetalSharp-Wine v18.0` Lockless FEXCore SMC & Atomic Invalidation (`#412/#414`, merged on M6, `mac_verified_adjacent`):**
  - **`invalidate_code_then` (`#412`):** Eliminated **`9% -> 0%`** stale JIT reads during SMC and collapsed cross-thread suspend stalls **`5 - 30 s -> 0.2 ms`**.
  - **Selective Volatile-Block SMC Rewrite (`#414`):** Tracking only volatile self-modifying blocks cut FEXCore SMC handling **`34 -> 1.7 us` (`20x`)** while preserving **`12 ns`** steady-state calls into finished JIT blocks.
- **FEX `disableafp` + Dirty-Gated `FPCR` + `<= 32-bit` Immediates (`WinMac #881`, ARM DDI 0487 `FEAT_AFP`, `mac_verified`):**
  - Skipping unnecessary `FEAT_AFP` (`FPCR.AH`) toggles, dirty-gating `FPCR` updates, and encoding shorter `<= 32-bit` immediates cut CPU cycles/frame **`-7%`** on fanless **M4 Air 32 GB** (warm `FG=0` ABBA). Detect features dynamically via `sysctlbyname("hw.optional.*")` and retain an `enableafp` override for strict x86 FP debugging.

---

## 5. Single-Process ARM64 Runtime JIT & Zero-`wineserver` Readiness (`xnative` v89, `B-01`, `hypothesis`)

### Single-Process ARM64 Runtime JIT + 4-File Signed HW-TSO Loader Borrow (`everycardcollected/xnative` v89 `9d66cf5`, `hypothesis`)
- **Architecture:** Combines an in-process ARM64 dynamic JIT (`src/exec`), GPU shader compiler (`src/gpuc`), direct Metal backend (`src/gfx`), and Rust coherence core (`src/core_rs`, see `streaming-upload-cpu-sync.md` Section 10) into a single macOS process without `wineserver` IPC.
- **4-File Signed HW-TSO Loader Borrow (`v89` `9d66cf5`):** Optionally loads a minimal 4-file signed CrossArchitecture wrapper strictly to engage Apple's per-thread HW-TSO mode (`thread_set_x86_64_compat(1)`) when present, paired with direct BVH-loop rewrites and larger compute threadgroups (`v87` `bda13a1`).
- **Epistemic Tag (`hypothesis`):** Currently self-reported on limited hardware; **multi-Mac (`M1-M6`) and `16 GB` UMA portability remain `hypothesis`** until verified via independent multi-Mac `FG=0` ABBA soaks (`0` GPU errors, `HOST_VM_INFO64` compressor headroom).

### 6-Point Capability Gate for Zero-`wineserver` Migration (`B-01`, `TIER-B`)
Before defaulting any Zero-Wine / direct Darwin host runtime over Wine:
1. **Controller / HID parity** (verify Xbox BLE / DualSense end-to-end; `Silica #1` showed HID gaps).
2. **Audio capture / spatial mixer parity** (no `> 768`-frame period deadlock, `darwin-io-tdp-runtime.md`).
3. **`PAGE_READONLY` mixed-ISA write-watch clearance** (`Mast #161` `mach_vm_remap`, `0` `SIGBUS`).
4. **Save / registry APFS persistence & migration** (plus TCC-isolated user profile directories).
5. **16 GB `HOST_VM_INFO64` soak** without `SIGBUS >+256 MiB` reservation faults (`Hayt #65`) or `< 4 GiB` Swift crashes (`ZverDVD #36`).
6. **60-minute multi-Mac `FG=0` warm ABBA** beating the Wine baseline on p50/p95/p99 frame time.
