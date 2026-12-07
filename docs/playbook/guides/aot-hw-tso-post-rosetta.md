# Post-Rosetta (macOS 28) Static AOT, Hardware TSO & Darwin ABI

> **Epistemic Boundary:** XNU TSO/page/x18 interfaces are verified against public XNU source (`xnu-12377.101.15+`, `xnu-12377.121.6`), Wine 11.23 / `Broyojo/hadron`, `playport`, and Apple platform docs. Hardware microbenchmarks come from `CristianMG/oryon-tso` (M3 Pro), Wrenger et al. TOSTING (M1 Ultra), and FEX M1 benchmarks; live port A/B data comes from `BareMetalVI #912/#921/#938/#941` (M5 Max 64 GB). No public controlled A/B has yet measured the **same** lifted VI binary running software TSO vs hardware TSO in-world; combining static AOT with hardware TSO remains a **Tier 3 Hypothesis** until benchmarked per Section 5.

## 1. Premise Check & Live-Port Reality (Kill the Myths First)

Apple retires general-purpose Rosetta 2 after macOS 27 (limiting macOS 28 compatibility to select older unmaintained Intel games). Pure ARM64 static AOT recompilation (`BareMetalVI`, `StrongMetal`, `shitisix`, `VIvid`) is the only stack that survives macOS 28 without Rosetta or Wine.

Before writing a single line of TSO code, separate two facts and three common myths:

1. **Non-existent stock sysctls:** `kern.tso_enable` is **not** a stock macOS sysctl (it belongs to Saagar Jha's third-party `TSOEnabler.kext`, requiring lowered boot security). Neither `hw.optional.arm.FEAT_TSO` nor `PTHREAD_START_TSO` is a public stock Darwin user-space interface. On Apple Silicon hardware, `AIDR_EL1[9]` advertises TSO and `ACTLR_EL1[1]` (`1 << 1`) enables it in EL1.
2. **Microbenchmark vs real VI port reality:**
   - **Microbenchmark (`CristianMG/oryon-tso`, M3 Pro P-core, macOS):** Apple never optimized `LDAPR`/`STLR` throughput because Rosetta uses hardware TSO. `ldr` (`0.088 ns`) vs `ldapr` (**`0.226 ns`, `2.57x` slower**, identical to `ldar` `0.227 ns`); `str` (`0.123 ns`) vs `stlr` (**`0.247 ns`, `2.01x`**); an x86-like `4 ldr + 4 str` block jumps `0.507 -> 1.310 ns` (**`2.58x`**). Litmus on M3 Pro: ARM64 relaxed produced `4,968` TSO violations / `20.48M` iterations vs `0` under Rosetta. Hardware TSO itself averages **`-8.94%`** vs native ARM64 Weak Ordering (Wrenger et al., SPEC CPU2017 FP OpenMP, M1 Ultra) and still does NOT make 16-byte-crossing unaligned atomics atomic (FEX M1 bench).
   - **Real VI port (`BareMetalVI #912`, M5 Max 64 GB, commit `f45c0066`):** Relaxing software TSO (`default -> BAREMETAL_LIFT_TSO=relaxed`, cutting static barriers `3,021 -> 1,826` in `#938`) moved median frame time only **`104.9 -> 102.5 ms` (~`+0.2 FPS`, ~3 ms main thread)** with overlapping run ranges (and `tso_relaxed.rs` notes two vector accesses can lose ordering). By contrast, **bit-exact NEON helpers (`#941`) jumped `3.31 -> 3.91 presents/s (+18%)` (`186.4 -> 155.0 ms`)**, while adding **ABI + write-set spill (`4cf1caee`) regressed `-8.1%` (`3.58 -> 3.29`)**.
   - **Tactical order:** Break the ~110-156 ms HLE TITLE lock and scalar math FIRST before chasing Hardware TSO, and benchmark one lift pass at a time.

---

## 2. Two-Track Hardware TSO Architecture (Signed vs Open-Source Ad-Hoc)

| Track | Distribution / Signing | Memory Ordering & Page Size | Pros & Hard Blockers |
| :--- | :--- | :--- | :--- |
| **Track A: Stock Cross-Arch User-Space API (macOS 26.5+ / 27)** | Signed Apple Developer ID + provisioning profile with `com.apple.developer.cross-architecture-support` | Per-thread HW TSO via `thread_set_x86_64_compat()` + 4 KiB process spawn (`posix_spawnattr_set_4k_page_size_np`) + soft `__PAGEZERO` (`-Wl,-x86_64_layout_emulation`) | Zero hypervisor complexity; works with SIP enabled; fixes 4 KiB `PAGE_GUARD` aliasing and `0x7ffe0000` low mapping. **Blocker:** ad-hoc / unsigned OSS builds get `KERN_FAILURE`. |
| **Track B1: Unentitled Software-TSO AOT (macOS 15-28)** | Plain ad-hoc / local build (zero restricted entitlements) | Dual-backend lifter (`strict` oracle + default SW TSO) + NEON helpers + `FPCR.FIZ` + Clang PGO + `-Wl,-order_file` | Works on every Mac today with zero provisioning friction; must rebase low <4 GiB addresses and handle 16 KiB host guard granularity. |
| **Track B2 (Tier-3 Moonshot): In-Process Micro-HVF (`momo5502/sogen`)** | Local ad-hoc build with stock `com.apple.security.hypervisor` | In-process HVF vCPUs with `ACTLR_EL1.EnTSO = 1` + private 4 KiB Stage-1 tables + zero-copy Metal 4 `bytesNoCopy` over `PROT_RW` host RAM | Unlocks HW TSO + 4 KiB pages on ad-hoc OSS builds once SW TSO becomes dominant. **Blocker:** macOS 27 SPTM panic if any host `VM_PROT_EXECUTE`/`MAP_JIT` page enters `hv_vm_map`; guest `ACTLR_EL1` writes bypass VMM on 27.2. |
| **Dead End: `DustinHab/tso-arm` Dual-View on macOS** | N/A | Page-protection ownership switching | Incompatible with Darwin 16 KiB pages (4x false sharing), caps at 11-15 threads (AAA games spawn 32-128+), and hit `47,175` transitions in `0.09 s` on `zstd`. Cherry-pick ONLY `FEX_MAXINST = 150` compile-unit cap & instruction-boundary signal deferral. |

### Track A Implementation Blueprint (macOS 26.5+ / 27 Entitled Builds)

1. **Soft `__PAGEZERO` link flag (macOS 26.4+; Wine MR `#12716 v7` targets macOS 27 for 8 GiB low reserve without colliding with dyld shared cache at 6 GiB):**
   `clang -arch arm64 -Wl,-x86_64_layout_emulation -o host_arm64 host.o lifted_units.a`
2. **4 KiB Page Emulation spawn (when `sysconf(_SC_PAGESIZE) == 16384`):**
   Use `posix_spawnattr_set_4k_page_size_np(&attr, 1)` so 4 KiB Windows `PAGE_GUARD` / `PAGE_NOACCESS` allocations do not alias sibling 12 KiB `PAGE_READWRITE` regions inside one 16 KiB host page.
3. **Per-thread HW TSO activation (NEVER on Metal encode threads!):**

```c
#include <stdbool.h>
#include <mach/mach.h>

// macOS 26.5+ Cross-architecture Compatibility Framework
extern bool os_cross_arch_is_supported(int arch); // 1 = OS_CROSS_ARCH_X86_64
extern kern_return_t thread_set_x86_64_compat(thread_t thread, boolean_t enable);

bool arm_guest_thread_hw_tso(void) {
    if (!os_cross_arch_is_supported(1)) return false;
    // NOT inherited by pthread_create() children; call inside every guest thread trampoline.
    // NEVER enable on Metal/AGX command-encoding threads (~9% driver TSO penalty).
    return thread_set_x86_64_compat(mach_thread_self(), 1) == KERN_SUCCESS;
}
```

If `arm_guest_thread_hw_tso()` fails on any thread, do not mix HW-TSO and Weak-Ordering guest threads: fall back cleanly to the software-TSO backend for the session.

### Track B2 Safety Rules (`sogen` Micro-HVF + `guesthouse 0013` Guard)

- **Anti-SPTM panic guard (macOS 27):** Backing guest AOT code with any host page that has `VM_PROT_EXECUTE` or `MAP_JIT` triggers an immediate kernel panic (`SPTM VIOLATION_ILLEGAL_MAPPING_TYPE`) on `hv_vm_map`. Allocate guest code strictly in anonymous `PROT_READ | PROT_WRITE` host RAM, verify EVERY 16 KiB block recursively via `mach_vm_region_recurse` (descending submaps) before `hv_vm_map`, and grant execute ONLY in Stage-2 (`HV_MEMORY_EXEC`) / Stage-1.
- **`ACTLR_EL1` read-back check (`guesthouse 0013`, macOS 27.2):** Guest writes to `ACTLR_EL1` hit Apple silicon directly without trapping to the VMM. Always set `hv_vcpu_set_sys_reg(vcpu, 0xc081, val | (1ULL << 1))` on init/reset/PSCI/snapshot AND read `ACTLR_EL1` back to verify bit 1 stays set.

---

## 3. Darwin ABI Traps (`x18` TEB), Calling Conventions, PGO & Code Signing

### The `x18` (`gs:` TEB) `UNTIL-SWITCH` Silent Wipe Trap (`playport`, `xnu-12377.121.6`)

Apple's Darwin ARM64 ABI reserves `x18` for the OS and zeroes it on `exception_return` (`osfmk/arm64/locore.s`) unless `TPIDR_EL0` bit 48 (`MACHDEP_TPIDR_FLAG_PRESERVE_X18`) is enabled:
- **Silent failure mode:** Without `com.apple.security.custom-x18-abi-toggle` (unrestricted on macOS, rejected on free-team iOS `0xe8008015`) or `cross-architecture-support`, setting bit 48 preserves `x18` across synchronous syscalls — fooling simple unit tests — **until the first preemptive context switch silently wipes both bit 48 and `x18` (`UNTIL-SWITCH`)**.
- **Double-toggle crash:** Calling `os_set_custom_x18_abi_enabled()` with the state the thread already has executes **`__builtin_trap()`**! Always guard with `if (!os_custom_x18_abi_enabled()) os_set_custom_x18_abi_enabled(true);` and toggle off (note: toggling off zeroes `x18`) before calling Darwin/Cocoa/Metal frameworks.
- **Safest AOT rule (`BareMetalVI`, `nullmoth/daisy`):** Store guest `gs:` TEB in the CPU context struct (`c->fsbase`), pthread TLS, or a reserved callee-saved GPR (`x28`) and never touch `x18`.

### Calling Conventions (`preserve_none` vs `ghccc`) & `FPCR.FIZ`

- **Never use `ghccc` on AArch64:** LLVM `canGuaranteeTCO` historically rejects `ghccc` for guaranteed tail-call optimization on AArch64.
- **Test `[[clang::preserve_none]]` + `[[clang::musttail]]` on isolated hot subgraphs:** Keeps hot guest GPRs + context pointer live without callee-save prologues/epilogues (`4%` geomean, up to `16%` on tail-call loops). Note: `preserve_none` does NOT change FP/SIMD preservation (`v0-v7` / `d8-d15`) and has an unstable ABI — every HLE exit to Rust/C/Darwin MUST cross a standard `extern "C"` wrapper. Validate emitted LLVM IR first via `xcrun clang -target arm64-apple-macos15.0 -O2 -Werror=ignored-attributes -Werror=unknown-attributes -S -emit-llvm`.
- **`FPCR.FIZ` without `FEAT_AFP` (`playport 0154`):** Driving `FPCR.FIZ` from `LDMXCSR` with `FPCR.AH = 0` avoids `MSR FPCR` on every x64 <-> ARM64 boundary while preserving IEEE behavior and working even on M1 (which lacks ARMv8.7 `FEAT_AFP` required by `BAREMETAL_LIFT_FPCR_AH=1`).

### PGO + Apple `ld -Wl,-order_file` (Replacing Linux-Only `llvm-bolt`)

Upstream `llvm-bolt` targets Linux ELF (`llvm-project #72205`) and is not production-ready on Mach-O. To pack hot lifted functions into Apple Silicon's **192 KiB P-core L1i cache** (Firestorm/Everest in `osfmk/arm64/proc_reg.h`), use 2-pass Clang PGO + Apple `ld` symbol ordering (and hash compiler version + all lift flags into the lift cache key per `BareMetalVI #816/#952`):

```bash
D="$PWD"
A=arm64-apple-macos15.0
# Pass 1: Instrumented lift (pin paths for deterministic content-addressed lift keys)
xcrun clang -target "$A" -O3 -flto=thin -fprofile-instr-generate \
  -fmacro-prefix-map="$D"= . lifted_units.c rt_host.c -o aot-train
LLVM_PROFILE_FILE="$D/profiles/%m-%p.profraw" ./aot-train
xcrun llvm-profdata merge "$D"/profiles/*.profraw -o "$D/lifted.profdata"

# Pass 2: PGO + Mach-O L1i hot-symbol ordering (hot.order extracted from profile/nm)
xcrun clang -target "$A" -O3 -flto=thin -fprofile-instr-use="$D/lifted.profdata" \
  -Wl,-order_file,"$D/hot.order" lifted_units.c rt_host.c -o aot-pgo-ordered
```

### Dynamic Trampoline W^X & Hardened Runtime Signing

- **W^X sequence for dynamic stubs (`MAP_JIT` + `com.apple.security.cs.allow-jit`):** `pthread_jit_write_protect_np(0)` -> `memcpy` -> `sys_icache_invalidate(ptr, len)` -> `pthread_jit_write_protect_np(1)`.
- **Bundle sealing & Library Validation:** Mutating Mach-O binaries inside a signed `.app` invalidates its signature; loading locally generated external ARM64 `.dylib` units requires matching Team ID or `com.apple.security.cs.disable-library-validation`. Neither `allow-jit` nor `disable-library-validation` grants HW TSO or 4 KiB pages. Inspect signing locally with `codesign -d --entitlements :- App.app/Contents/MacOS/loader` and `security cms -D -i App.app/Contents/embedded.provisionprofile`.

---

## 4. Static AOT Donor Matrix

| Donor Repo | Verified Transferable Patterns | Scope & Limits |
| :--- | :--- | :--- |
| **`BareMetalVI`** (`#196/#816/#912/#921/#938/#941`) | Direct console x86-64 -> C/LLVM ARM64 lift; `#921` strict SW-TSO differential oracle; `#941` bit-exact NEON helpers (`+18%`); `#816` content-addressed lift cache hashing compiler + flags. | Main bottleneck is ~110-156 ms HLE TITLE lock, not TSO alone; `#938` `tso_relaxed` can drop vector-to-vector order. |
| **`nullmoth/daisy` v1.2** (`886245e9`) | `pe2mac/lift_a64.py::Disc64` (`.pdata` + exports + relocations + RIP-relative tables + leaf descent); `w64/a64glue.c` ordered-module indirect dispatch + `c->fsbase` TEB (avoids `x18`); `w64/seh.c` `RtlVirtualUnwind` & VEH. | Desktop PE64/PE32 rewriter; does not enable HW TSO; `CreateStateObject` RT/tiled D3D12 paths incomplete. |
| **`XenonRecomp`** | Adjacent guest-offset indirect lookup table next to guest VA base (single load for `call rax`/vtables vs hashing); local CR/GPR elimination (~20 MB smaller binary in Unleashed Recompiled). | PowerPC/XEX ISA; limited exception handling. |
| **`N64Recomp`** | Direct `JAL` + `LOOKUP_FUNC` for indirects + `switch` for verified jump tables + overlay metadata. | MIPS/ELF ISA; x86 memory ordering & register policy remain host lifter work. |

---

## 5. One-Hour Validation Protocol (Litmus + 4-Arm A/B)

1. **Memory-Ordering Litmus Harness (15 min):** Run 20M iterations of SB, MP, LB, IRIW, vector seqlock, unaligned 16-byte line-crossing atomics, and REP/memcpy across workers on M3/M4/M5. Include an unbarriered WO negative control confirming failures are caught, and verify `thread_set_x86_64_compat` (or `ACTLR_EL1` readback) on every worker thread.
2. **4-Arm Controlled A/B (30 min):** Freeze lift commit, ABI, no-PGO, camera/save, resolution, warm shader cache, and native FPS (zero Frame Gen):
   - **Arm 1:** Software TSO `strict` oracle.
   - **Arm 2:** Software TSO default.
   - **Arm 3:** Hardware TSO + plain `ldr`/`str` (keeping LOCK/XCHG, line-crossing atomics, guest fences, and Metal/host handoffs intact).
   - **Arm 4:** Hardware TSO + software barrier instructions (isolates raw HW TSO mode overhead from barrier removal).
3. **Separate ABI / PGO / Order-File Arms (15 min):** Benchmark `preserve_none`, PGO, and `-Wl,-order_file` independently (never bundled). Adopt each arm only on repeatable p95/p99 improvement in both guest thread and native frame times above A/A variance, with visual parity and software-TSO fallback preserved.
