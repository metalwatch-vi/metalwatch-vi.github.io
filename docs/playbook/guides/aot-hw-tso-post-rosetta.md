# Post-Rosetta (macOS 28) Static AOT, Hardware TSO, Patching & Darwin ABI

> **Blueprint `v1.14` · `Playbook v3.17` · `Schema 2.1` (Updated 2026-12-31):** Darwin Cross-Arch, `x18`, `MAP_JIT`, and Hypervisor signatures are `apple_docs`/`guest_exact` (Apple CLT SDKs `26.5`/`27.2`, XNU `xnu-12377.121.6`, Apple Rosetta lifecycle notices, ARMv8/v9 ARM, LLVM `AArch64RegisterInfo.cpp`, Intel SDM / AMD APM, WineHQ `signal_arm64.c`). Console-port behavior comes from `mac_verified` traces (`BareMetalVI #509/#528/#541/#559/#912/#920/#921/#938/#941/#952/#1072/8e1e47f`, `BetterXen #899`, `larp-macos §4.3`, `srt54558 #34/#89/#272/#273/#274/#280` & `aeadfef`, `WinMac #18/#136/#200/#517/#524/#625`). Adjacent measurements (`mac_verified_adjacent`) name their workload, chip, and OS (`Wine 11.23 MR #12716`, `Broyojo/hadron #11`, `athei/mach9`, `0xLeathery/protium`, `metalsharp/MetalSharp-Wine #293`, `dttdrv/mullion e620f296e`, `momo5502/sogen`, `ruxnlabs/guesthouse 0013`, `nullmoth/daisy v1.2`, `CristianMG/oryon-tso`, `Sidler ETH 2025`, Wrenger TOSTING, `AnyPS5 #11271/#12284`, `playport 0154/0184`, `DustinHab/tso-arm`). Unverified parity/macOS 28 targets remain `hypothesis`.

## 1. Post-Rosetta Landscape (`macOS 26-28`) & Real TSO Economics

### Official Rosetta 2 Retirement Schedule (`apple_docs`)
- **macOS 26 (Tahoe):** Final Intel-Mac OS; **macOS 26.4+** displays launch deprecation alerts on Intel-only apps.
- **macOS 27 (Golden Gate):** Apple Silicon-only; Apple's **"Final release to support Rosetta"** for general-purpose apps (`RosettaLinux` inside Linux VMs is unaffected).
- **macOS 28:** General-purpose Rosetta 2 ends; Rosetta survives *"only for certain older, unmaintained games that rely on Intel-based frameworks."* Actively developed ports MUST target either **Pure/Hybrid Static AOT ARM64** or **Native ARM64 DBT (`FEX` + `Wine ARM64EC`)**, verifying exact macOS 28 behavior once macOS 28 releases.

### Kill the Sysctl Myths & Check Real Port Economics First
1. **Nonexistent stock sysctls (`apple_docs`):** `kern.tso_enable` (third-party `TSOEnabler.kext`), `hw.optional.arm.FEAT_TSO`, and `PTHREAD_START_TSO` are **NOT** public stock Darwin user-space interfaces. Hardware `AIDR_EL1[9]` (detection) and `ACTLR_EL1[1]` (`EnTSO`) are EL1-only.
2. **Microbenchmark vs live console port (`mac_verified` + `mac_verified_adjacent`):**
   - **Microbenchmarks:** On M1 Pro / M3 Max P-cores (`Sidler ETH 2025`, `CristianMG/oryon-tso`), `LDAPR`/`STLR` issue at `1 op/cycle` vs `3 loads/cycle` / `2 stores/cycle` for plain `LDR`/`STR` (`0.088 -> 0.226 ns` `2.57x` `ldapr`, `0.123 -> 0.247 ns` `2.01x` `stlr`; `4 ldr + 4 str` block `0.507 -> 1.310 ns`). Hardware TSO averaged **`-8.94%`** vs weak ARM64 on SPEC CPU2017 FP OpenMP (Wrenger et al., M1 Ultra Asahi Linux 6.3).
   - **Live AAA port (`BareMetalVI #912/#938/#941`, M5 Max 64 GB, `f45c0066`) & Rosetta 2 XMA2 penalty (`WinMac #18`):** With the main thread **96.8% busy (`89.1-89.8%` inside lifted code)**, relaxing software TSO (`default -> BAREMETAL_LIFT_TSO=relaxed`, relaxing ~348k `rld128` loads / `3,021 -> 1,826` static barriers) moved median frame time only **`104.9 -> 102.5 ms` (`-2.4 ms`, `~+0.2 FPS`, overlapping ranges; `tso_relaxed.rs` can lose vector-to-vector order)**. By contrast, **bit-exact NEON helpers (`#941`) jumped `3.31 -> 3.91 presents/s (+18%)` (`186.4 -> 155.0 ms`)**! `WinMac #18` (`2bacf6f`, M5 Max, 32 streams / 6,491 frames) also quantified Rosetta 2's penalty on a branch-reduced two-level XMA2 Huffman LUT: **`51.9 ms` Rosetta vs `29.0 ms` native ARM64 (`1.79x`; `1.4x` vs `2.0x` speedup over binary search)**. Treat upstream PC `~15.25 ms` CPU submission/copy gaps as quarantined (`hypothesis`) requiring isolated Mac A/B rather than blind addition. Meanwhile, enabling a concurrent BVH builder (`#920`) hit 4/8 load crashes queued against the `strict` SW-TSO oracle (`#921`).
   - **Tactical order:** Fix loader patching, arithmetic/FP parity, and NEON helpers FIRST; keep a `strict` SW-TSO oracle; treat HW TSO as a controlled A/B optimization.

### Post-Rosetta Execution Architectures & 2026 Ecosystem Matrix

| Architecture / Project (Dec 2026 Status) | Core Pattern & Strengths | Limits, macOS Floor & Entitlements |
| :--- | :--- | :--- |
| **Pure Static AOT** (`BareMetalVI`, `StrongMetal`, `VIvid`, `nullmoth/daisy v1.2`) | Direct x86-64 -> C/LLVM ARM64 lift; zero JIT/W^X churn; full Clang PGO + `-Wl,-order_file` L1i packing; `BareMetalVI` `#921` strict oracle & `#941` NEON (`+18%`); `daisy` (`886245e9`) `.pdata` discovery (`Disc64`) + `w64/seh.c` + `c->fsbase` TEB. | Breaks on packed/SMC code or undiscovered indirect targets; relift turnaround (~40 min `#952`). **macOS 15-28**, zero restricted entitlements (`disable-library-validation` if loading locally lifted `.dylib`s under Hardened Runtime). |
| **Hybrid Static AOT + Dynamic Fallback** | AOT speed for 99% of code + `MAP_JIT` / interpreter fallback for late/un-discovered indirect targets & dynamic code. | Adds `MAP_JIT` (`allow-jit`) and AOT<->JIT state boundaries. **macOS 15-28**, unrestricted `com.apple.security.cs.allow-jit`. |
| **Native ARM64 DBT + `Wine ARM64EC`** (`FEX` Darwin forks, `Wine 11.23 / 12`, `srt54558 PR #89` @ `4e52bff`, `Broyojo/hadron #11`, `athei/mach9 v0.7.0`, `0xLeathery/protium`, `metalsharp/MetalSharp`) | 100% dynamic-code / DLL compatibility; **ARM64EC exits FEX JIT at bridge boundary** (`srt54558 #89` M4 Max 4K warm A/B vs Rosetta: **`+5.3%` avg FPS (`15.33 -> 16.15`)**, median `15.30 -> 16.20`, HUD min `+8.7%`, **`-33.7%` bridge `enc_cpu` (`15.45 -> 10.25 ms`)**, **`-73.6%` `gpu_gap`**, `0` GPU errors after empirical non-SVE `AVXHigh` `PAGE_READONLY` fault-resume fix `4e52bff`; pair with `#109` split locks for `GUARDS` contention `9.29 -> 13.67 ms`). | Upstream `FEX` is Linux-only; **`D3DMetal` is x86-64 only**; **CRITICAL (`hadron #11`)**: NEVER leave `thread_set_x86_64_compat(1)` enabled on Metal encoding threads. **macOS 27.0+** (8 GiB `__PAGEZERO`) + **restricted** `com.apple.developer.cross-architecture-support` requiring a **paid Apple Developer account + UDID provisioning profile** (free Personal Teams fail; ad-hoc gets AMFI `SIGKILL` with SIP on). |
| **Console Recomp Donors** (`XenonRecomp`, `N64Recomp`) | Adjacent guest-offset indirect lookup tables (single load for `call rax`/vtables vs hashing), `switch` jump tables, local register dead-code elimination. | Non-x86 ISAs (PowerPC/MIPS); x86 ordering, EFLAGS, and SEH remain host lifter work. |

---

## 2. Rosetta 2 -> Zen 2 Map-Time & VEH Instruction Patching (Main EXE + Guest DLLs)

### Rosetta 2 ISA Ceiling vs AMD Zen 2 Console Instructions (`apple_docs` + `mac_verified`)
- Rosetta 2 (macOS 15-27) translates SSE4.2 through AVX/AVX2 (and FMA/F16C/BMI1/2 on tested macOS 26/27 builds, `AnyPS5 #11271`; note macOS 15.3.1 M1 saw `SIGILL` on `ANDN`/`RDRAND`, and `CPUID`/`XCR0` advertised to PEs can diverge from executed opcodes -> probe both separately per OS build!).
- Rosetta 2 does **NOT** execute AVX-512 or AMD Zen 2 cache/wait extensions: **`CLWB`**, **`MONITORX`**, **`MWAITX`**, **`CLZERO`**, and **`INSERTQ`** -> all raise `#UD` (`SIGILL` / VEH `0xC000001D`).
  - **`BetterXen #899` (`e16f45c1b`, `mac_verified`):** First-trap VEH patching of `CLWB`/`MONITORX`/`MWAITX` in `MEM_IMAGE` code (converting `CLWB` to `NOP` on Apple UMA where Metal command boundaries enforce coherency, and `MONITORX`/`MWAITX` to `NOP`/`PAUSE` wait) cut traps **`2M+ -> 4`** and CPU **`205% -> 150%`** (preserve persistence/revalidation semantics when guest contract requires it).
  - **`larp-macos §4.3` (`mac_verified`):** `CLZERO` (64-byte line zeroing in custom `memset`/pool clears) took `~20 us/trap` under exception emulation vs `~0.9 us` per 1,000-line rewritten loop; helper must honor 64 B alignment, write permissions, and write-watch dirtying (check line size/eligibility before using ARM64 `DC ZVA`).

### Rosetta 2 `EmulateForward` `SIGABRT` Matrix on Watched Memory (`mac_verified`, `BareMetalVI #559`)

Under Rosetta 2 with `mprotect` write-watch, **masked-off lanes do NOT spuriously fault**; instead, Rosetta crashes fatally with **`rosetta error: unexpectedly need to EmulateForward on a synchronous exception` -> `SIGABRT` BEFORE any signal handler or VEH executes** whenever a store/gather faults **after element 0 (or bytes `0..15`) already passed a writable page**, or unconditionally on `VCVTPS2PH` to memory (`BareMetalVI #559`, 284-case probe on M4 Max macOS 26.7.3 & M5 Pro macOS 26.4):

| x86_64 Instruction Class | Restarts Cleanly After Fault | Aborts Rosetta (`EmulateForward` -> `SIGABRT`, Zero VEH!) |
| :--- | :--- | :--- |
| `VMASKMOVPS/PD`, `VPMASKMOVD/Q` stores (128/256b) | Fault on element 0 | Element 0 on writable page (even masked off!) & later active element faults |
| Masked loads & gathers (`VPGATHER*`, `VGATHER*`) | Fault on element 0 | Element 0 succeeds & later active element faults (`PROT_NONE`) |
| **32-byte unaligned `VMOVDQU`/`VMOVUPS`/`VMOVUPD` stores** | Fault in bytes `0..15` | Bytes `0..15` writable & page boundary falls inside bytes `16..31` |
| **`VCVTPS2PH` to memory (`m64`/`m128`)** | **Never** | **Always** (even wholly on a read-only page!) |
| 128-bit `VMOVDQU`/`MOVUPS`, 8B `MOV`, `VEXTRACTF128/I128`, `REP STOS/MOVS`, `MASKMOVDQU`, 32B `VMOVDQU` loads | **Always** | Never |

- **Secondary Rosetta fault trap (`mac_verified_adjacent`, `AnyPS5 #12284`):** Intermittent `RFLAGS.PF` (`0x004`) corruption across `SIGSEGV -> sigreturn` even on pre-probed stubs.
- **Native Thread-Level Mach Escape Hatch (`BareMetalVI #559`):** Because Rosetta registers a *task-level* Mach exception port, a native ARM64 companion thread attaching a **thread-level `EXC_BAD_ACCESS` Mach port** intercepts faults *before* Rosetta, flips page protection, and resumes, restarting **all 111 aborting cases** at `~9 us/fault` vs `~20 us` Unix signals (avoid `thread_get_state` mid-split-store unless registered).

### Map-Time Loader Barrier (EXE + ALL Guest DLLs) vs Lazy VEH (`mac_verified`, `srt54558 PR #34`)
- **Mandatory Multi-DLL Scope:** Patching only the main PE fails because guest-owned DLLs (video decoders, audio/physics middleware, and shipped CRT DLLs like `vcruntime140` 32-byte AVX `memcpy`/`memset`) execute directly on watched/GPU-shared memory (`srt54558 PR #34`, `larp-macos §4.3`).
- **Loader-Owned Barrier:** Run preparation strictly inside the PE loader lifecycle: `discover -> map/relocate -> decode via PE .pdata (RUNTIME_FUNCTION) & patch -> publish RX` **BEFORE TLS callbacks, `DllMain`, imports, or cross-thread calls**, covering main EXE, early DLLs, late/delay-load DLLs, and reloaded generations (never blind byte-pattern scanning, which corrupts jump tables/literals; hook `VirtualProtect(RW->RX)` / `FlushInstructionCache` for packed code).
- **Map-Time vs Lazy VEH Split:** Use **map-time patching** (mandatory for `VMASKMOV*`/`VPMASKMOV*`, `VCVTPS2PH`, 32 B split stores, and hot `CLZERO` loops; zero `EmulateForward` aborts and zero SMC/W^X churn). Reserve **lazy VEH patching** strictly for clean `#UD` traps (`CLWB`, `MONITORX`, `MWAITX`), enforcing quiescence/atomic naturally-aligned <= 8 B writes and W^X safety (note: ARM `sys_icache_invalidate` alone does not prove Rosetta translation-cache invalidation).

---

## 3. Track A (Cross-Arch HW TSO), Track B1 & Track B2 (Micro-HVF) + Entitlements

| Track | Signing & OS Floor | Memory Ordering & Page Size | Pros & Hard Blockers |
| :--- | :--- | :--- | :--- |
| **Track A: Cross-Arch Framework** | Paid Developer ID + provisioning profile (`com.apple.developer.cross-architecture-support`; `...-unmanaged` for free accounts); **macOS 26.5 APIs, macOS 27.0+ production floor** | Per-thread HW TSO via `thread_set_x86_64_compat(1)` + 4 KiB spawn (`posix_spawnattr_set_4k_page_size_np`) + soft `__PAGEZERO` (`-Wl,-x86_64_layout_emulation`) | Zero hypervisor exits; SIP intact; full **8 GiB low `__PAGEZERO`** on macOS 27.0+. **Live in `srt54558 #272` (`aeadfef`)** for native ARM64 Wine 12 + ARM64EC (`--arm64`) via two mandatory `ntdll` patches (`wine-ntdll-arm64ec-reset-insimulation` clearing stale `InSimulation` after `ResetToConsistentState`; `wine-ntdll-arm64ec-crossarch-protect-lock` running `PAGE_READONLY`/`PAGE_READWRITE` `NtProtectVirtualMemory` outside `NotifyMemoryProtect` spinlock to eliminate watch-page deadlocks). Also test Metal 3/4 barrier parity vs Rosetta (`srt54558 #280`: in-pass fragment-UAV `memoryBarrierWithResources` failed `263/266` native ARM64 vs `266/266` Rosetta). |
| **Track B1: Unentitled SW-TSO AOT** | Plain ad-hoc / Developer ID (no restricted entitlements); **macOS 15-28** | Dual lifter (`strict` oracle + default SW TSO) + NEON helpers + PGO + `-Wl,-order_file` | Runs on every Mac today with zero provisioning friction; rebases low `< 4 GiB` addresses and handles 16 KiB host guard granularity. |
| **Track B2 (Experiment): Micro-HVF** (`momo5502/sogen`, `guesthouse 0013`) | Unrestricted `com.apple.security.hypervisor`; **macOS 15.0+** | In-process HVF vCPUs with **`HV_SYS_REG_ACTLR_EL1` (`0xc081`)** `EnTSO[1]` + guest 4 KiB Stage-1 | Ad-hoc HW TSO experiment (`sogen` `7a7069c` runs ARM64 & FEX+HVF prototypes). **Blockers:** `~1-3 us` `HVC` VM-exit on every HLE/Metal call; guest EL1 writes clear `ACTLR_EL1[1]` without exiting (`guesthouse 0013` macOS 27.2); SPTM panic on `MAP_JIT` backing (`sogen`); `hv_vm_map` ignores `PROT_NONE` (hangs instead of faulting); simultaneous Metal `bytesNoCopy` unverified. |
| **Dead End: `DustinHab/tso-arm`** | Linux 4 KiB design (11/15 views for 39/48-bit VA) | Page-protection ownership switching | Incompatible with large AAA thread counts; cherry-pick ONLY experimental ideas (`FEX_MAXINST` compile-unit cap & instruction-boundary signal deferral). |

### Corrected Track A Implementation (SDK `26.5` / `27.2` Verified Signatures!)

```c
#include <stdbool.h>
#include <stdint.h>
#include <dlfcn.h>
#include <spawn.h>
#include <mach/mach_traps.h> // SDK 26.5+: kern_return_t thread_set_x86_64_compat(uint32_t enable);

// CRITICAL FIX vs older notes:
// 1. thread_set_x86_64_compat takes ONE arg (uint32_t enable) for the calling thread (NOT a mach port!).
// 2. posix_spawnattr_set_4k_page_size_np(&attr) takes ONE arg (const posix_spawnattr_t *, NOT ', 1'!).
// 3. os_cross_arch_is_supported(OS_CROSS_ARCH_X86_64) (<os/arch/arm64.h>, val 1) landed in macOS 26.6+
//    (absent in SDK 26.5 -> weak-link / dlsym before calling on 26.5!).

typedef bool (*os_cross_arch_fn)(uint32_t);
typedef kern_return_t (*set_x86_compat_fn)(uint32_t);

bool arm_guest_thread_hw_tso(void) {
    os_cross_arch_fn probe = (os_cross_arch_fn)dlsym(RTLD_DEFAULT, "os_cross_arch_is_supported");
    if (probe && !probe(1 /* OS_CROSS_ARCH_X86_64 */)) return false;

    set_x86_compat_fn setter = (set_x86_compat_fn)dlsym(RTLD_DEFAULT, "thread_set_x86_64_compat");
    if (!setter) return false;
    // NOT inherited across pthread_create(); call inside every lifted guest worker trampoline.
    // NEVER leave active on Metal/driver threads (hadron #11: made 3D workloads unplayably slow;
    // single toggle costs ~0.27 us). Isolate Metal encoding onto dedicated non-TSO threads!
    return setter(1) == KERN_SUCCESS;
}
```

If `arm_guest_thread_hw_tso()` fails on any guest worker, **do not mix HW-TSO and weak-ordered guest threads**: fall back to the software-TSO backend for the entire session. Track A still enforces W^X (no RWX pages).

### Track B2 Micro-HVF Safety Rules (`apple_docs` + `sogen` + `guesthouse 0013`)
- **Plain Host RW `mmap` ONLY:** Allocate vCPU backing strictly via anonymous `PROT_READ | PROT_WRITE` host RAM (**never** `MAP_JIT` or host `PROT_EXEC`; `sogen` documented macOS 27 SPTM `XNU_USER_JIT` panics when `MAP_JIT` entered `hv_vm_map`) and grant `HV_MEMORY_EXEC` solely in guest Stage-2. Always remap explicitly via `hv_vm_map` when changing host `PROT_NONE` ranges.
- **`HV_SYS_REG_ACTLR_EL1` (`0xc081`, macOS 15.0+):** Call `hv_vcpu_set_sys_reg(vcpu, HV_SYS_REG_ACTLR_EL1, val | (1ULL << 1))` from the vCPU owner thread on create/load/reset/PSCI AND read back via `hv_vcpu_get_sys_reg` (`guesthouse 0013` macOS 27.2).

### Verified `macOS 15-28` Signing & Entitlements Matrix (`apple_docs` + `xnu-12377.121.6`)

| Capability | Exact Entitlement Key | Restricted? | Ad-Hoc OK? | Hardened Runtime / Notes |
| :--- | :--- | :---: | :---: | :--- |
| **External Locally-Lifted `.dylib`** | `com.apple.security.cs.disable-library-validation` | No | Yes | **macOS 15-28.** Needed under Hardened Runtime to `dlopen` `.dylib`s not signed by Apple or same Team ID. |
| **Dynamic Codegen (`MAP_JIT`)** | `com.apple.security.cs.allow-jit` | No | Yes | **macOS 15-28.** Enables `MAP_JIT` + `pthread_jit_write_protect_np` (avoid `allow-unsigned-executable-memory` on ARM64). |
| **Custom `x18` TEB ABI** | `com.apple.security.custom-x18-abi-toggle` | **No (macOS)** | **Yes (macOS)** | **macOS 26.4+.** Only for native Windows ARM64/ARM64EC PE code; unnecessary for static AOT. (Rejected on free iOS.) |
| **Track A HW TSO & 4 KiB Pages** | `com.apple.developer.cross-architecture-support` (`...-unmanaged` free) | **YES** (Self-serve paid Dev Portal) | **NO (AMFI `SIGKILL`)** | **macOS 26.5 APIs / 27.0+ production floor** (8 GiB `__PAGEZERO`). Preserve signature with `ditto`; re-signing strips profile. |
| **Track B2 Micro-HVF** | `com.apple.security.hypervisor` | No | Yes | **macOS 15-28.** Verify exact stock acceptance per build (`codesign --verify --strict`). |

---

## 4. Apple Silicon `M1-M6` ISA Matrix & Mandatory HW-TSO Sync

Query `sysctlbyname("hw.optional.arm.FEAT_*")` at startup (distinguish "key absent" from `0`; note Darwin uses **`FEAT_LRCPC`**, NOT `FEAT_RCPC`, and never infer CPU features from GPU family!):

| Sysctl / ARM64 Extension | `M1` | `M2` | `M3` | `M4` | `M5` / `M6` | Blueprint Usage |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `FEAT_LSE` / `FEAT_LSE2` | `1 / 1` | `1 / 1` | `1 / 1` | `1 / 1` | Enabled in LLVM | `CASAL`/`LDADDAL`; single-copy atomicity within 16 B aligned blocks |
| `FEAT_LRCPC` / `FEAT_LRCPC2` | `1 / 1` | `1 / 1` | `1 / 1` | `1 / 1` | Enabled in LLVM | `LDAPR`, `LDAPUR`/`STLUR` for SW-TSO acquire/release |
| **`FEAT_LRCPC3`** (`LDIAPP`/`STILP`) | `0` | Unverified | `0` | `0` | **Not enabled / unverified** | Vector TSO loads/stores (`LDAP1`/`STL1`); **never assume present** |
| `FEAT_FlagM` / `FEAT_FlagM2` | `1 / 1` | `1 / 1` | `1 / 1` | `1 / 1` | Enabled in LLVM | `AXFLAG`/`XAFLAG`, `CFINV`, `RMIF`, `SETF8/16` (x86 EFLAGS!) |
| `FEAT_FRINTTS` / `FEAT_JSCVT` | `1 / 1` | `1 / 1` | `1 / 1` | `1 / 1` | Enabled in LLVM | 2-insn `CVTTSS2SI`/`CVTTSD2SI` `0x80000000` (`FRINT32Z`/`FRINT64Z`) |
| **`FEAT_AFP`** (`FPCR.{FIZ,AH,NEP}`) | **`0`** | **`0` (Linux dump; probe macOS!)** | **`1`** | **`1`** | Probe directly (`sysctl`) | **Gate `FPCR.FIZ`/`AH` strictly on `FEAT_AFP == 1`!** |
| `FEAT_BF16` / `FEAT_I8MM` / `FEAT_BTI` | `0` | `1` | `1` | `1` | `1` | Keep `-mcpu=apple-m1` baseline unless runtime-dispatched |
| `FEAT_SME` / `FEAT_SME2` | `0` | `0` | `0` | `1` | `1` (M6 adds `CPA`/`CSSC`/`MTE`) | Bulk HLE kernels only (NOT for scattered lifted AVX2) |

### 5 Synchronization Rules STILL Mandatory Under Hardware TSO (`apple_docs`)
Hardware TSO enforces `Store->Store`, `Load->Load`, and `Load->Store` on eligible ordinary inner-shareable CPU accesses while allowing `Store->Load` store-buffer reordering (matching x86-TSO). **Even with `thread_set_x86_64_compat(1)` active, you MUST still emit:**
1. **`LOCK` RMW & implicit-lock `XCHG m, r`:** `CASAL`/`LDADDAL`/`SWPAL`/`LDCLRAL`/`LDSETAL` (full `seq_cst` Store->Load ordering).
2. **Explicit x86 Fences:** `MFENCE -> DMB ISH`; `SFENCE -> DMB ISHST` (or `OSHST` for external observers); `LFENCE -> DMB ISHLD; ISB` (or `CSDB` for speculation/RDTSC).
3. **16-Byte (`CMPXCHG16B`) & Boundary-Crossing Atomics:** `CMPXCHG16B` requires 16 B alignment (preserve `#GP` fault if misaligned). `FEAT_LSE2` only guarantees atomicity inside one 16 B aligned block; unaligned accesses straddling a 16 B or cache-line boundary split even under HW-TSO and require split-lock coordination across ALL competing accesses (not just a private emulator mutex).
4. **CPU <-> Metal GPU Handoffs:** CPU TSO governs CPU `ISH` coherency only; `MTLStorageModeShared` visibility to Apple GPU still requires Metal command commit/completion or `MTLSharedEvent`. For lock-free host span publication (e.g., `BareMetalVI beta 8e1e47f` `sync_named`), publish immutable `Arc<[BindingSpan]>` snapshots with Release/Acquire epoch ordering while preserving `dmb ishst` for guest-store ordering.
5. **Non-Temporal Stores (`MOVNT*`):** Plain `STR`/`STP` is safe under HW-TSO; emitting `STNP` weakens store ordering and requires preserving guest `SFENCE -> DMB ISHST`.

---

## 5. AVX2/BMI2 -> NEON Lowering & The 4 Silent x86_64 -> ARM64 Semantic Traps

### Critical Correction: `FPCR.FIZ` & `FPCR.AH` Require `FEAT_AFP == 1` (`apple_docs`)
- In the ARM ARM, **`FPCR.FIZ` (bit 0), `FPCR.AH` (bit 1), and `FPCR.NEP` (bit 2)** all belong to **`FEAT_AFP` (ARMv8.7-A)** and are **silent `RES0` no-ops** when `FEAT_AFP == 0` (**confirmed `0` on M1** and absent in M2 Linux dumps; first confirmed `1` on **M3+**!). Furthermore, ARM ARM specifies `FPCR.FIZ` is `RES0` unless `FPCR.AH == 1` (verify `(AH=0, FIZ=1)` empirically on M3+ before relying on `playport 0154`'s iOS `A17+` `disableafp`+`fiz` behavior!).
- **Safe Rule:** Gate `FPCR.{AH,FIZ}` strictly behind runtime `sysctlbyname("hw.optional.arm.FEAT_AFP") == 1`, rematerializing host/guest `FPCR` at ABI boundaries. On `FEAT_AFP == 0` (M1 / unverified M2), lower `MXCSR.DAZ` via `FPCR.FZ = 1` (when `DAZ && FTZ`) or explicit input-denormal clamping preserving signed zero.

### High-ROI Zen 2 AVX2 / BMI2 -> NEON Lowering (`M1-M6` Baseline)
- **Paired 128-bit `YMM` (`lo`/`hi`):** Maps cleanly onto Apple 4-wide NEON pipelines; model VEX zeroing of upper 128 bits and use `EXT`/`TBL` for cross-lane permutes (`BareMetalVI #941`: `+18%`).
- **`VPMOVMSKB` (exact generic lowering):** Do not assume a 3-instruction generic 256-bit sequence. Exact 8-byte lane-sign extraction: `USHR #7` -> `USHL` by `{0..7}` (or mask `{1,2,4,8,16,32,64,128}`) -> `ADDV` -> extract byte and OR-combine 2 (XMM) or 4 (YMM) bytes (shortcut mask forms are valid ONLY when input is proven all-1/all-0 compare output).
- **`F16C` (`VCVTPH2PS` / `VCVTPS2PH`):** `FCVTL`/`FCVTL2` and `FCVTN`/`FCVTN2` (`AdvSIMD_HPFPCvt = 1` on all M1-M6; honor rounding immediate/`MXCSR`, NaNs, subnormals, and `FZ16`).
- **`BMI2` `PEXT`/`PDEP`:** Apple M1-M6 lack `FEAT_SVE_BITPERM`. Specialize constant masks into shift/AND/multiply-gather chains at lift time (huge win on Morton swizzles); use sparse `mask &= mask - 1` or branchless 6-stage butterfly swap for variable masks.
- **EFLAGS + `FEAT_FlagM`/`FlagM2` (`1` on all M1-M6):** Backward dead-flag liveness elides 70-85% of flag computations; lower `UCOMISS`/`COMISS` with **`FCMP` + `AXFLAG`** (1-cycle x86 `CF/ZF` unordered semantics) and borrow inversion with `CFINV`.
- **Why `SME`/`SME2` (M4-M6) is an anti-pattern for scattered AVX2:** `SMSTART`/`SMSTOP` invalidates `Z0-Z31`/`V0-V31`, incurs shared-cluster mode-switch latency, and forbids ordinary NEON ops in streaming mode. Reserve `SME2` strictly for coarse native HLE kernels (video IDCT, dense matrices, audio FIR).

### The 4 Silent Zero-Exception x86_64 -> ARM64 Semantic Traps (`apple_docs`)
1. **`IDIV` / `DIV` (`#DE` Divide-by-Zero, `INT_MIN / -1`, & Double-Width Quotient Overflow):** ARM64 `SDIV`/`UDIV` silently returns `0` (or `INT_MIN`), NEVER trapping! (Even in native ARM64EC HLE, `dttdrv/mullion e620f296e` hit a silent zero-SIMD-width bug caught on x86 `#DE` that ARM64 `SDIV` masked.) Emit `CBZ divisor, .Ltrap_de`, signed `(divisor == -1 && dividend == INT_MIN)`, and 64/32 or 128/64 quotient-overflow checks invoking guest `#DE` at the faulting `RIP`.
2. **`CVTTSS2SI` / `CVTTSD2SI` NaN & Overflow Sentinel (`0x80000000`):** ARM64 `FCVTZS` turns `NaN -> 0` and saturates positive overflow to `INT_MAX`, whereas x86 returns `INT32_MIN` (`0x80000000`) / `INT64_MIN`. Use **`FEAT_FRINTTS` (`1` on ALL M1-M6)**: **`FRINT32Z Sd, Sn; FCVTZS Wd, Sd`** (32-bit; `FRINT32X` for `CVTSS2SI`) and **`FRINT64Z Dd, Dn; FCVTZS Xd, Dd`** (64-bit), plus representable-range check if masked invalid-exception flags are observed.
3. **Variable Shift-by-Zero `EFLAGS` Invariance:** ARM64 shifts mask counts (`& 31` / `& 63`) and do not write `NZCV`, **but** if lifted code reconstructs `CF/OF/ZF/SF/PF` unconditionally, guard flag writes with `CBZ (count & mask), .Lskip_flags` (x86 leaves all flags unchanged on 0 shift).
4. **`MINSS`/`MAXSS`/`MINSD`/`MAXSD` NaN & Signed-Zero Operand Order:** x86 returns the **second operand (`src`)** on any NaN or `(+0.0, -0.0)` tie, whereas default ARM64 `FMIN`/`FMAX` (`FPCR.AH = 0`) propagates NaN and orders `-0.0 < +0.0`. Use `FPCR.AH = 1` ONLY when `FEAT_AFP == 1` (M3+, verifying NaN/SNaN parity), or portable `FCMP Sn, Sm; FCSEL Sd, Sn, Sm, MI` / `FCMGT`+`BSL` on `FEAT_AFP == 0`.

---

## 6. Darwin ABI (`x18`), `preserve_none`, Dual-Stack SEH/VEH, PGO & `MAP_JIT`

### `x18` (`UNTIL-SWITCH` Wipe, `xnu-12377.121.6`)
- `osfmk/arm64/locore.s` zeroes `x18` on `exception_return`, reloading saved `x18` whenever `TPIDR_EL0[48]` (`MACHDEP_TPIDR_FLAG_PRESERVE_X18`) is set without checking entitlements; `pcb.c:machine_switch_cpu_data` clears bit 48 on the first preemptive context switch unless `task->preserve_x18_entitled` (`com.apple.security.custom-x18-abi-toggle`, **unrestricted on macOS 26.4+**, or `cross-architecture-support`).
- **Traps (`libsyscall/os/x18.c`):** Toggle costs `~19 ns` (commpage `update_tpidr`); calling `os_set_custom_x18_abi_enabled(state)` redundantly executes **`__builtin_trap()`**; toggling off **destroys the custom value** and returns ownership to macOS.
- **Safest Static AOT Rule (`BareMetalVI`, `daisy`):** Store guest `gs:` TEB in `ctx->teb` / pthread TLS / a callee-saved GPR and **never touch `x18`** (keeps macOS 15 compatibility!). Reserve `x18` toggling strictly for unmodified Windows ARM64/ARM64EC binaries.

### `[[clang::preserve_none]]` + `[[clang::musttail]]` Compiler Hazards (`apple_docs` + LLVM)
- **Never rely on `ghccc` for guaranteed TCO** on AArch64 (`canGuaranteeTCO` omits it).
- **LLVM vs Clang-Doc `d8-d15` Discrepancy:** While generic Clang docs claim `preserve_none` leaves FP preservation unchanged, **LLVM `AArch64RegisterInfo.cpp` selects `CSR_AArch64_NoneRegs` (`LR`/`FP` only; `d8-d15` are NOT preserved!)**. Verify emitted IR/asm per Xcode version (`xcrun clang -target arm64-apple-macos15.0 -O2 -Werror=ignored-attributes -S -emit-llvm`) and never assume `d8-d15` survive calls!
- **Two Verified Compiler Bugs:**
  1. **ASan Miscompilation (`llvm-project #70577` / `#177519`, Jan 2026):** `-fsanitize=address` clobbers ASan's `x19` frame base across `preserve_none` calls -> **MUST gate with `#if !__has_feature(address_sanitizer)`!**
  2. **Xcode 16.4 `musttail` Backend Crash (`php/php-src #20767`):** `musttail` chains MUST share an identical register-only signature (zero stack arguments) and keep `extern "C"` wrappers at every HLE/ObjC/Metal boundary (never throw C++ exceptions across `preserve_none` chains).

### Dual-Stack Windows x64 SEH / VEH & `__chkstk` on Darwin ARM64 (`mac_verified`, `BareMetalVI`, `daisy`)
- **Mandatory `sigaltstack` (`SA_ONSTACK`, `BareMetalVI #541`):** Every guest thread MUST install a 64-128 KiB `sigaltstack`; without it, a guest stack overflow double-faults inside the signal handler and dies silently with exit `139`.
- **Guest Ownership & Dual-Stack Separation (`BareMetalVI #509/#528`):** Filter `SA_SIGINFO` (`SIGSEGV`/`SIGBUS`/`SIGILL`/`SIGTRAP`/`SIGFPE`) strictly by lifted PC or guest watch/guard address, forwarding host/Darwin/Metal faults untouched. Compare guest `rsp` ONLY against guest `rsp` (never host `sp`); never `longjmp` across host mutexes; map host PCs -> PE `.pdata`/`UNWIND_INFO` (`daisy w64/seh.c`) and synthesize x64 `CONTEXT` (keeping `int3` `RIP` at the `int3` byte, `#23`). Lower `__chkstk` to a lightweight guard/bounds check against pre-committed guest stacks bounded by a 16-64 KiB `PROT_NONE` guard.
- **ARM64EC `RtlVirtualUnwind2` SEH Recursion Caveat (`guest_exact`):** When mixing ARM64EC HLE DLLs with FEX/x86_64 guest frames, ensure custom SEH unwinders do not recurse infinitely in `RtlVirtualUnwind2` across ARM64EC exit/entry thunks when translating `UNWIND_INFO` records.

### Dynamic L1i PGO + `-Wl,-order_file` & `MAP_JIT` vs iOS `playport 0184`
- **Query L1i Dynamically (Never Hardcode `192 KiB`!):** M1-M5 P/Super cores are `192 KiB`, **but M5 Pro Performance cores and E-cores are `128 KiB`** (SPEC CPU2026); query `sysctl hw.nperflevels` and `hw.perflevel{N}.l1icachesize`.
- **2-Pass Mach-O PGO + Symbol Ordering (Replacing Linux-Only `llvm-bolt`):** Train natively with `-O3 -flto=thin -fprofile-instr-generate` -> `xcrun llvm-profdata merge` -> rebuild with `-fprofile-instr-use=lifted.profdata -Wl,-order_file,hot.order -Wl,-order_file_statistics` (hash compiler version, lift flags, profile, and order file into the lift cache key, `BareMetalVI #816/#952`). **M5 PGO Fault Trap (`BareMetalVI #1072`):** `-fprofile-instr-use` currently faults the guest at `-O2`/`-O3` on M5 while non-PGO `-O3` runs `3,520` frames cleanly - gate PGO behind an A/B flag until resolved.
- **macOS `MAP_JIT` vs iOS `playport 0184` (`apple_docs` + `xnu-12377.1.9`):** For macOS dynamic trampolines/DBTs, allocate `mmap(..., PROT_READ|PROT_WRITE|PROT_EXEC, MAP_PRIVATE|MAP_ANON|MAP_JIT, -1, 0)` (`com.apple.security.cs.allow-jit`) and bracket emission with **`pthread_jit_write_protect_np(0)` -> write -> `pthread_jit_write_protect_np(1)` -> `sys_icache_invalidate(ptr, len)`** (`XNU_USER_JIT` frames; under `jit-write-allowlist`, use `pthread_jit_write_with_callback_np`). **Do NOT port `playport 0184`'s dual-mapped `RX`/`RW` `mach_vm_remap` + `PMAP_OPTIONS_XNU_USER_DEBUG` onto macOS**: that is an iOS debugger-JIT workaround for iPhone jetsam limits and risks SPTM assertion hazards if mixed with `MAP_JIT` on macOS.

---

## 7. Factorial Validation Protocol (Litmus + 7 Mandatory Gates + 1-Hour A/B)

### Exact x86-TSO Litmus Truth & Factorial Matrix
In normal WB memory, **x86-TSO ALLOWS Store-Buffering `SB (0, 0)`** (requires `MFENCE` to forbid `(0, 0)`) and **FORBIDS Load-Buffering `LB (1, 1)`, Message-Passing (`MP`) stale data, and `IRIW` inconsistent order** (`apple_docs` / Intel SDM). Run 20M iterations across workers including unbarriered weak negative control (`Arm B`), 16 B / 128 B boundary-straddling atomics, vector seqlocks, and `REP`/fence pairs:

| Thread Memory Mode | Default SW-TSO Barriers Preserved | Translator SW Barriers Stripped (Guest `LOCK`/Fences Kept) |
| :--- | :--- | :--- |
| **Weak ARM64** | **Arm A:** Production SW-TSO comparator | **Arm B:** Synthetic weak negative control (litmus only!) |
| **Hardware TSO (`thread_set_x86_64_compat(1)`)** | **Arm C:** Identical binary to A (`C - A` = raw HW-TSO mode overhead) | **Arm D:** HW-TSO candidate (`D - C` = barrier removal gain; **`D - A` = true net win**) |

*(Keep `strict` SW-TSO as a separate correctness oracle; evaluate Track B2 Micro-HVF separately to isolate `HVC` exit overhead.)*

### v3.9 Native ARM64 Wine 12 + ARM64EC CrossArch Gameplay A/B (`WinMac #136`, M4 Max 64 GB)
First full Rosetta vs Native ARM64 Wine 12 + ARM64EC CrossArch (`WINMAC_WINE_ARM64=1`) gameplay A/B on M4 Max 64 GB (`dartersfloss`, `0` GPU errors):

| Metric | Rosetta 2 (`x86_64`) | ARM64 Wine 12 + CrossArch | Delta |
| :--- | :--- | :--- | :--- |
| Bridge round-trip (`call_ns`) | `57 ns` | `29 ns` | `-49%` |
| Submit CPU / frame | `11.12 ms` | `7.38 ms` | `-33.6%` (`-51.6%`/submit) |
| Texture/buffer `upload_ms` | Baseline | `-20%` | `-20%` |
| Compute PSO compile | Baseline | `-32%` | `-32%` |
| Graphics PSO compile | Baseline | `-56%` | `-56%` |
| CPU-to-GPU gap | `8.20 ms` | `2.80 ms` | `-65.9%` |
| `before_commit` idle / 5s | `776 ms` | `281 ms` | `-63.8%` |
| GPU utilization | `80.1%` | `91.6%` | `+11.5 pp` |
| Recording threads | `8` | `5` | `-3` (`x86-64 global_asm!` thunks) |
| Cold PSOs compiled | `1x` | `~2x` | `+100%` |
| GPU errors | `0` | `0` | Parity |
| Settled median FPS | `25.90 FPS` | `28.55 FPS` | `+10.2%` |

- **Two Remaining Handicaps & Loader Signing:** ARM64EC still ran with `5` vs `8` recording threads (due to `x86-64 global_asm!` thunks) and `~2x` cold PSOs, leaving further upside once recording workers are ported to native ARM64. Pre-signed `WINE_SIGNED_LOADER` binaries enable distribution without requiring a `$99/yr` Apple Developer account.
- **Primary WineHQ & Darwin Contracts:** WineHQ `signal_arm64.c` `__wine_unix_call_arm64ec` handles `x18` ABI switching across the Wine-Unix boundary. Darwin macOS 26.5+ provides per-thread non-inherited `thread_set_x86_64_compat()` HW TSO (distinct from Linux VM `PR_SET_MEM_MODEL_TSO`; `CrossArchitecture.framework` internals remain undocumented GPTK 4.0b4 binary behavior).

### v3.10 CrossArch TEB Completion Crash, SDK `< 13.0` `x18` Abort & `MetalSharp-Wine` (`vodka-macos b6791c3`, `WinMac #200`, `MetalSharp-Wine #293`)
- **CrossArch Non-Wine Completion Thread TEB Crash (`vodka-macos b6791c3`, fixed `#24` closed `2026-12-19`, M5 Pro 48G macOS 27.3):** D3DMetal releasing private `IUnknown` wrappers on native Metal completion threads lacking a Wine TEB reads **`[x18 + 0x60]` with `x18` unset** -> skip `SetPrivateDataInterface` and use committed resources before callback-dependent heap reservation.
- **macOS `26.4+` Legacy SDK `< 13.0` `x18` Abort & Updated `#200` Benchmark (`WinMac #200`, `7b0f9b0` & `914ad41`):** Loaders linked with legacy **macOS SDK `< 13.0`** start threads with custom `x18` ABI already enabled (`TPIDR_EL0` bit 48 = `1`), aborting `os_set_custom_x18_abi_enabled(true)` with `c000001d`; inspect via `otool -arch arm64 -l`. Updated M4 Max 64 GB macOS 27.2 benchmark: CPU submit **`9.74 -> 6.29 ms` (`-35.4%`)**, avg **`27.68 -> 28.91 FPS`**, hitches **`189 -> 111`**, skipped draws **`4,623 -> 127`**. Paid-team entitlement note: `-unmanaged` is blocked in free Xcode Personal Team UI as of Nov 2026.
- **`MetalSharp-Wine PR #293`:** Fixes lost thread-suspension signals, `ResetToConsistentState` ARM64 state, dual-mapping I-cache stale reads, and passes the **`591-DLL`** test suite.

### v3.11 JIT Same-Page SMC Cliff, Blind AVX Patching & ARM64EC `arch.h`
- **Same-Page JIT SMC Write Cliff (`vodka-macos #32`, open):** Mutable `lock cmpxchg` on the same `4 KiB` page as translated code collapsed throughput to **`56,849` vs `136-143 M` writes/4 s (`~2,500x`)**. Separate RX and RW allocations by `>=16 KiB` (`InvalidJit` assert causality remains unproven).
- **Blind AVX Byte-Scan Trap (`WinMac #276`, open `#277`):** Blind byte-pattern scanning matched fake `vextracti128` (`VEX.vvvv=1101b` `#UD`) inside `mov` immediates, causing `3/4` zombie `EmulateForward` hangs in `30-100m`. Require an ISA decoder + `.pdata` bounds + `VEX.vvvv==1111b` (`vpmaskmov*` uses `vvvv` as mask).
- **ARM64EC `arch.h` Pattern (`vodka-macos 191501a`):** `#undef __x86_64__` / `#define __aarch64__ 1` after `<windows.h>`, coarse leaf batches, and same-module allocator ownership (DLL FPS A/B pending).

### v3.12 Native ARM64 CrossArch 16 GB Lift vs Rosetta 2 & FEX-darwin
- **Base M4 16 GB Runtime A/B (`WinMac #524 d4e8a5d`, Ejlerr, macOS 27.2.1, 1440p Quality `RAYS=1`, `GOVERNOR=0`):** Native ARM64 CrossArch outperformed Rosetta 2 by **`+18-20%`** (`11.5-12.6` vs `9.6-11.1` native FPS, `0.4 ms` CPU gap, `109-190` vs `205-246 ms` worst frame), while FEX-darwin ran **`2-4x` slower** (`pat-crossarch-arm64-16gb-lift`). Keep `GOVERNOR=0` on 16 GB Macs to avoid `2.8 s` eviction-storm freezes from `~2.98 GiB` non-evictable overhead (`trap-16gb-governor-eviction-storm`).

### v3.13 Rosetta 2 `EmulateForward` Fault Matrix, macOS 26 Wine Hygiene & ARM64 CrossArch Context Fixes
- **Rosetta 2 `EmulateForward` Exact Fault Matrix (`vodka-macos #49/#54` + `WinMac/docs/macos.md`, clean-room):** On **both macOS 26 and macOS 27**, Rosetta 2 aborts deterministically with `EmulateForward` on: (1) unaligned 32-byte AVX stores (`vmovups`/`vmovdqu`/`vmovaps`) or 128/256-bit AVX masked stores (`vpmaskmovd`/`q`, `vmaskmovps`/`pd`) straddling a writable -> Wine `VPROT_WRITEWATCH` protected page boundary, and (2) `vcvtps2ph` to memory even when wholly inside a protected page. **Portable fix:** split wide 256-bit AVX stores into two 128-bit stores (low 128b + `vextractf128 [m+16]`) and lower masked stores / `vcvtps2ph` to scalar lane stores (WinMac cut loading copies `158.7 -> 0.7 MB/f` and frame time `125.7 -> 38.3 ms`; `pat-rosetta-avx-split-and-arm64-unwind`).
- **macOS 26 Wine Runtime Hygiene (`WinMac/docs/macos.md`):** Gate `ROSETTA_ADVERTISE_AVX=1` strictly to **macOS 27+**, build Wine with `ac_cv_func_pipe2=no` when targeting SDK 27, serialize `FlushProcessWriteBuffers`, and prevent non-`NX_COMPAT` 32-bit DLLs from disabling DEP process-wide (which slows Rosetta first-touch write-watch faults by `~200x`).
- **macOS 27 Native ARM64 Wine 12 + `CrossArchitecture.framework` / FEX-darwin (`MetalSharp-Wine #293 5dbad4c` + `WinMac/docs/macos-arm64.md` + `Broyojo/hadron` + `jhenrique09/cs2metal`):** Apply `MetalSharp-Wine #293` (`5dbad4c`, fixing `ResetToConsistentState` leaving the ARM64 context stale and triggering `STATUS_INVALID_UNWIND_TARGET`) alongside `InSimulation` reset and `NotifyMemoryProtect` spinlock patches. Always weak-link or `dlsym` `thread_set_x86_64_compat` (per-thread HW TSO, **not** inherited by child threads, preventing macOS `27.3.1` SDK link failures like `WinMac #649`; `pat-rosetta-avx-split-and-arm64-unwind`).

### v3.14 1h57m M6 CrossArch Sustained Endurance & Rosetta vs CrossArch/FEX Fault-Routing Contrast
- **1h57m M6 32 GB Native ARM64 CrossArch Sustained Endurance (`WinMac #517`, `mac_verified`):** Across a continuous `1h 57m` endurance session (`192,746` frames) on M6 32 GB, Native ARM64 CrossArch sustained **`+12%` higher median native FPS** than a matched 2-hour Rosetta 2 run (**`27.01` vs `24.13` med**), with **`0` GPU errors** and completely flat **`11.1 GiB` VRAM** usage.
- **Fault-Routing Architecture Contrast (Rosetta 2 vs CrossArch / FEX):**
  - **Rosetta 2:** Routes every guest write-watch/guard fault through a **single process-wide `com.apple.rosetta.exceptionserver` Mach thread** running at default rank 31 (`TH_BUCKET_SHARE_DF`, `WCEL=75 ms`), starving behind Wine `HIGHEST` workers (`WinMac #625`; opt-in rank-63 promotion + `tep_qos_clamp` App Nap caveat in **`darwin-scheduler-present.md`** Section 5).
  - **Native ARM64 CrossArch / FEX:** Delivers write-watch and guard faults **in-thread** (no single exception-server thread bottleneck!), shifting fault-path reliability onto two runtime invariants: **(1)** CrossArch `ntdll` `NotifyMemoryProtect` spinlock separation + `ResetToConsistentState` ARM64 context unwind fix (`MetalSharp-Wine #293 5dbad4c` + `srt54558 #272`), and **(2)** `FEX-darwin` non-SVE `AVXHigh` `PAGE_READONLY` fault-resume flush (`srt54558 #89 4e52bff`).

### Seven Mandatory Validation Gates (1-Hour Pilot: 15m Gates + 30m Interleaved A/B + 15m ABI/PGO)
1. **Multi-DLL Watched-Memory Torture (5 min):** Execute `CLWB`/`MONITORX`/`MWAITX`/`CLZERO`, `VMASKMOV*`/`VPMASKMOV*`, `VCVTPS2PH` to memory, and 32 B split `VMOVDQU` stores across **both main EXE and late-loaded/reloaded DLLs** spanning RW->RO/guard boundaries; confirm zero `EmulateForward` `SIGABRT` and bit-exact x86 oracle match.
2. **Cross-Chip FP & Arithmetic Parity (`M1` vs `M3+`, 5 min):** Probe `sysctl hw.optional.arm.FEAT_AFP`, `FPCR` readback, subnormal DAZ/FTZ, `MINSS`/`MAXSS` `(NaN, x)` / `(x, NaN)` / `(+-0.0)`, `CVTTSS2SI`/`CVTTSD2SI` `NaN`/`+-Inf`/overflow -> `0x80000000`, variable shift-by-0 EFLAGS invariance, and `IDIV` by `0` / `INT_MIN / -1` -> guest `#DE` trap (`0` tolerance).
3. **Straddling-Atomic & Dual-Stack SEH Smoke (5 min):** Verify 16 B / 128 B straddling atomics, `SA_ONSTACK` recursive stack overflow -> Windows `STATUS_STACK_OVERFLOW` (never silent exit `139`), and Track A Metal-thread TSO isolation (`0` on Metal encode threads, `1` on every lifted guest thread).
4. **Main-Thread Attribution Split (`BareMetalVI #912`):** Alongside native p50/p95/p99 frame time (zero Frame Gen), collect a 20 s main-thread stack sample splitting `lifted_code_ms`, `host_hle_lock_ms`, `mprotect_fault_ms`, `metal_encode_ms`, and `gpu_ms` (never sum overlapping intervals).
5. **Anti-Bimodal Scheduling & Thermal Symmetry:** Pin guest threads via `QOS_CLASS_USER_INTERACTIVE` (avoiding P/E L1i migration), settle `10 s` warm, and run symmetric interleaved **`A D D A A D`** / **`A C D`** trials on frozen save/camera/resolution/shaders.
6. **Binary Lift-Switch Assertion (`BareMetalVI #952`):** Inspect loaded lifted `.dylib` (`objdump`/counter) before timing to confirm expected `LDAPR`/`STLR`/`rld128`/`FRINT32Z` counts actually changed.
7. **Independent ABI / PGO / Order-File Arms (15 min):** Benchmark `preserve_none`, PGO, and `-Wl,-order_file` independently on a held-out validation scene; promote each arm ONLY when beating A/A variance on p95/p99 with bit/visual parity and SW-TSO fallback intact.

### v3.15 ARM64 NEON, CrossArch Profiler Unwind, Mast IAT Shim & Rosetta `cmpxchg16b` Notes
- **ARM64 NEON Packed-Float NaN-on-Result (`BareMetalVI #1173`, merged v11 `main`):** Checking NaN on the packed NEON result instead of per-input lane preserves bit-identical output while cutting audio filter loops **`14 -> 6.1 ns`** and **`15 -> 3.7 ns`** (paired with `SOUND_THREADS=2` hierarchy in **`darwin-scheduler-present.md`** Section 8).
- **Native ARM64 Wine Profiler Inline Stack-Unwind Freeze (`WinMac a28cc298`, `mac_verified`):** On native ARM64 Wine / CrossArch builds, invoking Wine's stack unwinder inline from a sampling profiler handler **freezes the process at `~13 s`**; collect raw FP/LR frame pointers async-signal-safely and symbolize off-thread.
- **Mast 1.0.3 `SetEnvironmentVariableW/A(name, NULL)` IAT Shim (`Hayt #30`, `mac_verified`):** Deleting a non-existent environment variable via `SetEnvironmentVariableW/A(name, NULL)` must return `FALSE` with `ERROR_ENVVAR_NOT_FOUND` (matching Windows/Mast 1.0.3 contracts) via an explicit IAT shim so host startup guards do not mis-branch.
- **x86_64 / Rosetta `cmpxchg16b` Inline-Asm `rbx` Clobber Trap (`larp-more-better #1250`, `guest_exact`):** Hand-written `cmpxchg16b` inline assembly on x86_64 (and Rosetta 2 translating x86_64 guest binaries) uses `rbx` as the low 64-bit desired operand; under PIC/frame-pointer codegen or missing explicit `rbx` save/restore, `cmpxchg16b` silently clobbers a live base pointer in `rbx`. Prefer compiler `__atomic_compare_exchange_n` / `__sync_val_compare_and_swap_16` over raw `cmpxchg16b` asm.

---

## 8. v3.16 Zero-Wine `Mast 1.0.40` (31x + `#152` Blocker), `MetalSharp-Wine v18` FEXCore SMC (20x) & Zero-`wineserver` Checklist

- **`Mast 1.0.40` Native ARM64EC Leaf Calls & CRT Fixes (`metalsharp/mast #129/#130/#70/#91/#96`, merged, `mac_verified_adjacent`):**
  - **61 Native ARM64EC Leaf Calls (`#129`, `490c4e3`):** Bypassing emulator thunk transitions on hot Win32 leaf calls accelerated SRW locks **`113.5 -> 3.7 ns` (`30.7x`)**, `256 B` alloc/free **`123.9 -> 4.2 ns` (`29.5x`)**, event waits **`120.1 -> 5.6 ns`**, `GetEnvironmentVariableA` **`1.1 -> 111 M/s`**, and `VirtualQuery` **`6.9 -> 186 M/s`** (paired with `Hayt #65` `mimalloc` init cutting ARM64EC shader replay `21.45 -> 10.55 s` on M5 Pro).
  - **Mandatory JIT Invalidation & CRT Context (`#130` `0870295`, `#70/#91/#96`):** Enforces mandatory JIT code-cache invalidation + breakpoint handling (`#130`), fixes ARM64EC CRT `ARM64_NT_CONTEXT.Pc` unwinding (`#70/#91`), and standardizes `SetEnvironmentVariableW/A(name, NULL)` semantics (`#96`).
  - **CRITICAL BLOCKER (`Mast #152`, OPEN):** Mixed-ISA **`PAGE_READONLY` protection-change race** crashes ARM64EC processes **regardless of `256 MiB` or `16 GB` memory footprint**. **Policy:** Keep Mast ARM64EC strictly **opt-in** (do NOT make ARM64EC default over MBI/x86_64) until upstream `#152` lands and passes 60-minute soak verification.
- **`MetalSharp-Wine v18.0` Lockless FEXCore SMC & Atomic Code Invalidation (`#412/#414`, merged on M6, `mac_verified_adjacent`):**
  - **`invalidate_code_then` Atomic Invalidation (`#412`):** Eliminated **`9% -> 0%`** stale JIT reads during self-modifying code and collapsed cross-thread suspend stalls from **`5 - 30 s -> 0.2 ms`**.
  - **Selective Volatile-Block SMC Rewrite (`#414`):** Tracking only volatile self-modifying blocks cut FEXCore SMC handling **`34 -> 1.7 us` (`20x`)** while preserving **`12 ns`** steady-state calls into finished JIT blocks (zero runtime dispatch tax).
- **Frontier Checklist (`B-01`, `TIER-B`, `hypothesis`): Capability-Gated Zero-`wineserver` Migration:** Replacing `wineserver` with a direct Darwin host (Mast / CrossArchitecture) requires passing a 6-point capability gate before defaulting: (1) controller/HID parity (`Silica #1` Xbox BLE controller gap proves HID/GameInput must be verified end-to-end), (2) audio capture/spatial mixer parity, (3) `PAGE_READONLY` mixed-ISA race clearance (`Mast #152`), (4) save/registry APFS persistence + migration, (5) `HOST_VM_INFO64` 16 GB soak without `SIGBUS >+256 MiB` reservation crashes (`Hayt #65`), and (6) 60-minute multi-Mac `FG=0` ABBA beating Wine baseline.

## 9. v3.17 Lock-Free `mach_vm_remap` Write-Watch (`Mast #161`) & FEX `disableafp` (`WinMac #881`)

- **Lock-Free `mach_vm_remap` Shared-Alias Write-Back (`metalsharp/mast#161`, `f5cef5d`, merged, fixes `#152`, XNU `mach_vm_remap`, `mac_verified`):**
  - Resolves `#152`'s deterministic `3/3` ARM64EC `VirtualProtect(PAGE_READONLY)` write-watch `SIGBUS` (`ESR 0x9200004f`) -> **`0` faults**, **`EXIT=0`**, **`p50 = 33.3 ms` / `p99 = 34.1 - 34.2 ms`**, **`181,574` VEH faults** (`+19%` vs `#160`; author-reported `~2 us` overhead remains unverified by isolated ABBA).
  - **Mechanism:** Establishes a non-executable RW shared alias via XNU **`mach_vm_remap`** (strict **W^X**, PIPT cache-coherent) so VEH performs lock-free write-back without toggling guest page permissions; preserves **ARM64 atomics**, checks mapping **generation counters**, and discards alias views cleanly on `VirtualFree`.
- **FEX `disableafp` + Dirty-Gated `FPCR` + `<= 32-bit` Immediates (`WinMac #881`, ARM DDI 0487 `FEAT_AFP`, `mac_verified`):**
  - Skipping unnecessary `FEAT_AFP` (`FPCR.AH`) toggles, dirty-gating `FPCR` updates, and encoding shorter `<= 32-bit` immediates cut CPU cycles/frame **`-7%`** on fanless **M4 Air 32 GB** (warm `FG=off` ABBA).
  - Detect features dynamically via **`sysctlbyname("hw.optional.*")`** and retain an `enableafp` override for strict x86 FP corner-case debugging.
