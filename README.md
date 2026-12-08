# MetalWatch VI

> **Every serious attempt to run, translate or recompile the leaked Xbox Series and PS5 builds on Apple Silicon, separating Native Metal / ARM64 from Fast-Track Wine.**

> [!IMPORTANT]
> **Apple Silicon Porting Playbook (v3.1) — For Mac Graphics Devs & AI Coding Agents**
> 30 Mac-verified & clean-room patterns (Tier 0–3) · 21 quarantined PC->Mac hypotheses (with 1h validation tests) · 29 Darwin/Metal traps · 24 compiler errata · 9 clean-room guest quirks · 35 verified dead ends · 5 deep blueprints.
> **Read HTML:** [metalwatch-vi.github.io/playbook/](https://metalwatch-vi.github.io/playbook/) · **Raw AI Agent `.md`:** [playbook.md](https://metalwatch-vi.github.io/playbook.md) · **Structured JSON:** [playbook.json](https://metalwatch-vi.github.io/playbook.json)
> Quick agent pull: `curl -sL https://metalwatch-vi.github.io/playbook.md`

- **Live dashboard:** [https://metalwatch-vi.github.io/](https://metalwatch-vi.github.io/) ([EN](https://metalwatch-vi.github.io/) · [ES](https://metalwatch-vi.github.io/es/) · [FR](https://metalwatch-vi.github.io/fr/) · [DE](https://metalwatch-vi.github.io/de/) · [PT](https://metalwatch-vi.github.io/pt/))
- **Chip guides:** [Apple M1](https://metalwatch-vi.github.io/m1/) · [Apple M2](https://metalwatch-vi.github.io/m2/) · [Apple M3](https://metalwatch-vi.github.io/m3/) · [Apple M4](https://metalwatch-vi.github.io/m4/) · [Apple M5](https://metalwatch-vi.github.io/m5/) · [Apple M6](https://metalwatch-vi.github.io/m6/) · **[Porting Playbook](https://metalwatch-vi.github.io/playbook/)** ([Raw AI Agent `.md`](https://metalwatch-vi.github.io/playbook.md))
- **Direct sections:** [Native Metal](https://metalwatch-vi.github.io/#native-race) · [Fast Track](https://metalwatch-vi.github.io/#fast-race) · [85 Mac Benchmarks](https://metalwatch-vi.github.io/#mac-tests) · [Hardware Matrix](https://metalwatch-vi.github.io/#hardware) · [Scoring](https://metalwatch-vi.github.io/#scoring) · [FAQ](https://metalwatch-vi.github.io/#faq) · [Atom Feed](https://metalwatch-vi.github.io/feed.xml) · [llms.txt](https://metalwatch-vi.github.io/llms.txt)
- **Last updated (UTC):** `2026-12-08T23:15:00Z`
- **Audit log:** `ops/runs/2026-12-08_2315.md`
- **Policy:** Independent technical tracker. Zero game files, binaries, shaders, screenshots, videos, or download links. Public open-source metadata and user-reported hardware observations only.

## Apple Silicon Unified RAM & GPU Floors

| Hardware Tier | Role | Technical Reality |
| :--- | :--- | :--- |
| **16 GB Unified RAM** | Extreme limit | Wine + D3DMetal world heap hits ~17–18 GB (Series S 720p only); select Native Metal builds run ~12.3 GB |
| **24 GB Unified RAM** | Practical floor | Usable Series S testing without severe swap stalls |
| **32–48+ GB Unified RAM** | Comfortable | Headroom for Series S and Series X profiles |
| **Apple M3 / M4 / M5+** | Architecture cutoff | Hardware Ray Tracing + Mesh Shaders (absent on M1/M2); Wave32 vs RDNA2 Wave64 |

## Native Metal Race (Zero Wine · Direct to Metal / ARM64)

| Project | Dump | Upstream | Score | Milestone | Repo |
| :--- | :---: | :--- | :---: | :--- | :--- |
| **BareMetalVI** | Xbox Series | Public successor to LakshanSivakumar/Native-Victory-macOS (consolidating froziiik, bulbulogludemir, and AnastasisKon ports); Zero Wine / Direct Metal | [**59.7%**](https://metalwatch-vi.github.io/#proj-baremetalvi) | Playable (10–18 FPS M5 Pro · 11.4–11.9 M4 Pro · 10m rooftop M5 Max · Pure ARM64) | [BareMetalVI/BareMetalVI](https://github.com/BareMetalVI/BareMetalVI) |
| **shitisix Native-Victory (ARM64)** | Xbox Series | AOT ARM64 + Native Metal fork of Native-Victory-macOS | [**58.4%**](https://metalwatch-vi.github.io/#proj-shitisix-native-victory) | Playable (13.4 FPS cell / 10.5 corridor · M5 Max 128 GB · Pure ARM64 AOT + Direct Metal) | [shitisix/native-victory-macos](https://github.com/shitisix/native-victory-macos) |
| **Maré (arnaldocarpi)** | Xbox Series | Independent · Rosetta 2 host + GFX10-to-Metal (No Wine) | [**55.8%**](https://metalwatch-vi.github.io/#proj-arnaldocarpi-native-port) | Playable (~6.5 FPS · 1 Mac self-reported · Native Metal) | [Private / Unlisted · author arnaldocarpi (Issue #1)](https://www.reddit.com/r/macgaming/comments/1y7xwap/) |
| **Leonida Native (LakshanSivakumar)** | Xbox Series | Private successor to Native-Victory-macOS (Rosetta 2 + Metal) | [**55.5%**](https://metalwatch-vi.github.io/#proj-leonida-native) | Playable (~4 FPS prologue + saves · 1 Mac self-reported · Native Metal) | [Private / Unlisted · LakshanSivakumar/leonida-native-macos (Issue #3)](https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/3) |
| **VIvid (Deya012 Native Metal · 16 GB)** | Xbox Series | Public 16 GB continuation fork of Native-Victory-macOS (renamed to VIvid) | [**54.8%**](https://metalwatch-vi.github.io/#proj-deya012-macos-metal) | Playable (2–3 FPS on 16 GB M4 · 30m no-OOM · Native Metal) | [Deya012/VIvid](https://github.com/Deya012/VIvid) |
| **VIa (Mandy-MacOS)** | Xbox Series | Official macOS host of ProjectLeonida/mandy | [**54.3%**](https://metalwatch-vi.github.io/#proj-via-mandy-macos) | Playable (~2 FPS · 1 Mac self-reported · Native Metal) | [ProjectLeonida/Mandy-MacOS](https://github.com/ProjectLeonida/Mandy-MacOS) |
| **Native-Victory-macOS** | Xbox Series | Fork of Marvisak/VIctory | [**45.0%**](https://metalwatch-vi.github.io/#proj-native-victory-macos) | In the world (consolidated into BareMetalVI/BareMetalVI) | [LakshanSivakumar/Native-Victory-macOS](https://github.com/LakshanSivakumar/Native-Victory-macOS) |
| **3r1 Native Metal (ARM64 + UMA)** | Xbox Series | ARM64 AOT + direct Metal via BareMetalVI/BareMetalVI (V42; formerly V41 Wine/IOSurface hybrid) | [**45.0%**](https://metalwatch-vi.github.io/#proj-3r1-native-metal) | In the world (2.0–5.9 HUD FPS · V42 ARM64 AOT + Direct Metal · M1 Max 32 GB) | [fabriziodee/3r1-Native-Metal](https://github.com/fabriziodee/3r1-Native-Metal) |
| **ScarlettMac Native** | Xbox Series | Native Metal fork of ScarlettMac (Rust + Rosetta · No Wine) | [**42.5%**](https://metalwatch-vi.github.io/#proj-scarlettmac-native) | In the world (21m native Metal opening · 4–5 FPS on 36 GB) | [AeroUp/scarlettmac-native](https://github.com/AeroUp/scarlettmac-native) |
| **BareMetal (prex-xo)** | Xbox Series | Private Native Metal (Rosetta 2 + exp. ARM64 · No Wine) | [**35.0%**](https://metalwatch-vi.github.io/#proj-baremetal-native) | World load (black screen · 4–6 FPS · 1 Mac private) | [Private / Unlisted · commit 4970b597 (Issue #2)](https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/2) |
| **Rustory VI** | Xbox Series | Native Metal (Rebased/synced onto BareMetalVI/BareMetalVI) | [**35.0%**](https://metalwatch-vi.github.io/#proj-rustory-vi) | Menus & Prologue Load (20–30 FPS menus · incomplete 3D world · Native Metal) | [starsix55/rustory-vi](https://github.com/starsix55/rustory-vi) |
| **Mangrove (PerceptionSilent5111)** | Xbox Series | From-scratch ARM64 static recompilation (No Rosetta / No Wine) | [**22.0%**](https://metalwatch-vi.github.io/#proj-mangrove-static-recomp) | First frame & audio (Pure ARM64 static recomp · Private) | [Private / Unlisted · Mangrove (r/macgaming Update 2, 453↑)](https://www.reddit.com/r/macgaming/comments/1y8bhyd/) |
| **florida_boot (JasonBotterill)** | Xbox Series | Independent ARM64 + Native Metal decompilation/runtime (No Wine / No Rosetta) | [**20.0%**](https://metalwatch-vi.github.io/#proj-florida-boot) | First frame (loading art & logo · Base M5 24 GB · Native ARM64 + Metal) | [Private / Unlisted · @JasonBotterill (florida_boot)](https://x.com/JasonBotterill/status/2126990284533964826) |
| **MetVL (cloverfield11)** | Xbox Series | Wine-free Mach-O x86-64 host (Rosetta 2 + CAMetalLayer + standalone D3DMetal dlopen WIP) | [**12.0%**](https://metalwatch-vi.github.io/#proj-metvl) | Exe runs (20+ title threads + CAMetalLayer loop on M5 16 GB · picture black) | [cloverfield11/MetVL](https://github.com/cloverfield11/MetVL) |
| **XSXEmu** | Xbox Series | Independent (Rust) | [**10.0%**](https://metalwatch-vi.github.io/#proj-xsxemu) | Exe runs | [daeken/XSXEmu](https://github.com/daeken/XSXEmu) |
| **Xenora** | Xbox Series | Clean-Room (No Wine / No Rosetta) | [**9.8%**](https://metalwatch-vi.github.io/#proj-xenora) | Groundwork (threaded Metal fixture) | [ranveersoni98/Xenora](https://github.com/ranveersoni98/Xenora) |

## Fast Track Race (Rosetta 2 + CrossOver Wine + D3DMetal / Hybrid Direct Metal)

| Project | Dump | Upstream | Score | Milestone | Repo |
| :--- | :---: | :--- | :---: | :--- | :--- |
| **MacBox GDK · srt54558 Fork (@1kristijan)** | Xbox Series | Active community fork of 0xjohnnydev/macbox-gdk (31+ commits ahead · Direct Metal, No D3DMetal) | [**69.7%**](https://metalwatch-vi.github.io/#proj-srt54558-macbox-gdk) | Playable (19-22 drive / 21-24 foot M4 Pro 24G downtown night · 19.9 intro Verified · Hybrid Direct Metal) | [srt54558/macbox-gdk](https://github.com/srt54558/macbox-gdk) |
| **MacBox GDK (0xjohnny Direct Metal)** | Xbox Series | Clean-room GPL-3.0 successor to HTTP 451 0xjohnnydev/VIctory-macOS-halfwave50 (Wine unix-call bridge + direct Metal MACBOX_GPU=metal, No D3DMetal) | [**69.4%**](https://metalwatch-vi.github.io/#proj-0xjohnny-halfwave-metal) | Playable (20–30 FPS M4 Max · ~22 FPS M5 24G · 50m Retina M5 Max Verified · Hybrid Direct Metal) | [0xjohnnydev/macbox-gdk](https://github.com/0xjohnnydev/macbox-gdk) |
| **Halfwave (VIctory-macOS)** | Xbox Series | Fork of VIctory-macOS | [**64.2%**](https://metalwatch-vi.github.io/#proj-halfwave50-fork) | Playable · 2.0–4.3 FPS + 15m boat drive (17 Macs) | [halfwave50/VIctory-macOS-halfwave50](https://github.com/halfwave50/VIctory-macOS-halfwave50) |
| **3r1 MetalBridge (ex 3r1 Graphics)** | Xbox Series | VIctory + Graphics V5 patches (CrossOver + D3DMetal) | [**64.1%**](https://metalwatch-vi.github.io/#proj-3r1-graphics-macos) | Playable (35.9–41.3 FPS M5 Pro 64G opt-in · M6 32G 36m · M1 Max ~8 FPS) | [fabriziodee/3r1-MetalBridge](https://github.com/fabriziodee/3r1-MetalBridge) |
| **Ahmet VIctory (mac-newbase)** | Xbox Series | Fork of avatarmanz/VIctory-7900XTX + mach_vm_remap Mac layer | [**64.0%**](https://metalwatch-vi.github.io/#proj-ahmet-mac-newbase) | Playable · 5.7–7.7 FPS median open world (M5 Max · Zero-Copy) | [Ahmet-Dedeler/VIctory](https://github.com/Ahmet-Dedeler/VIctory/tree/mac-newbase) |
| **ApplePickerVI (ottco-dev)** | Xbox Series | Fork of Halfwave merging 0xjohnny's VICTORY_GPU=metal backend + 24 GB memory control (No D3DMetal) | [**63.5%**](https://metalwatch-vi.github.io/#proj-applepickervi) | Playable (10–15 FPS on M5 Pro 24 GB · 8m · Hybrid Direct Metal) | [ottco-dev/ApplePickerVI](https://github.com/ottco-dev/ApplePickerVI) |
| **VIctory-macOS** | Xbox Series | Tracks Marvisak/VIctory · Dual backend: D3DMetal + VICTORY_HOST=metal (#919) | [**62.6%**](https://metalwatch-vi.github.io/#proj-victory-macos) | Playable (3.4–12 FPS open world · Metal route 4.1 FPS M1 Max · multi-Mac) | [pragyaangaur/VIctory-macOS](https://github.com/pragyaangaur/VIctory-macOS) |
| **larp-macos (baghdady92usa)** | Xbox Series | Apple Silicon macOS branch of larpcity/larp (CrossOver Wine 26.3 + Rosetta 2 + D3DMetal 4.0b3) | [**62.5%**](https://metalwatch-vi.github.io/#proj-larp-macos) | Playable (22–25 FPS 1080p Series X · RT off · M4 Max 128G self-reported · larp lineage) | [baghdady92usa/larp-macos](https://github.com/baghdady92usa/larp-macos) |
| **gdkrt-macos (64bitMango)** | Xbox Series | Renamed from 64bitmango/VIctory-macOS · CrossOver Wine + Rosetta 2 + native Metal bridge (play-metal.sh, No D3DMetal) | [**61.4%**](https://metalwatch-vi.github.io/#proj-64bitmango-victory-macos) | Playable (24–30 FPS M5 Pro self-rep · Hybrid Direct Metal) | [64bitMango/gdkrt-macos](https://github.com/64bitMango/gdkrt-macos) |
| **ForjaVI (devkingsos)** | Xbox Series | Fork of ApplePickerVI / Halfwave · CrossOver Wine + Rosetta 2 + direct Metal bridge (VICTORY_GPU=metal, No D3DMetal) | [**61.3%**](https://metalwatch-vi.github.io/#proj-forjavi) | Playable (9.9 FPS M2 Pro · 8.7 FPS M1 Max Verified · Hybrid Direct Metal) | [devkingsos/ForjaVI](https://github.com/devkingsos/ForjaVI) |
| **VIne (EleshVaishnav)** | Xbox Series | Clean-room GPL-3.0 continuation of VIctory-macOS VICTORY_HOST=metal route (CrossOver Wine + Rosetta 2 + victory-d3d12/winemetal, No D3DMetal by default) | [**59.1%**](https://metalwatch-vi.github.io/#proj-vine-macos) | Playable (4.10 FPS median on base M5 16 GB · -47% host CPU prep · Hybrid Direct Metal) | [EleshVaishnav/VIne](https://github.com/EleshVaishnav/VIne) |
| **ScarlettMac** | Xbox Series | Based on xcl-dev/xcl & VIctory | [**56.7%**](https://metalwatch-vi.github.io/#proj-scarlettmac) | Playable (Prologue controls + BVH · ~3–4 FPS) | [paveledits/ScarlettMac](https://github.com/paveledits/ScarlettMac) |
| **MetalVI** | Xbox Series | VIctory fork + custom victorymetal unixlib (No D3DMetal) | [**45.0%**](https://metalwatch-vi.github.io/#proj-metalvi) | In the world (lit 3D · ~0.8 FPS · 2 Macs · Hybrid Direct Metal) | [Aoody743/MetalVI](https://github.com/Aoody743/MetalVI) |
| **Solarthis M5 Fork** | Xbox Series | Fork of VIctory-macOS (bf99e72 · M5 study) | [**45.0%**](https://metalwatch-vi.github.io/#proj-solarthis-fork) | In the world (4–5 FPS heavy scenes · M5 24 GB study) | [Solarthis/victory-macos-m5](https://github.com/Solarthis/victory-macos-m5) |
| **MacBox** | Xbox Series | Pinned Halfwave engine (was XCL) | [**40.0%**](https://metalwatch-vi.github.io/#proj-macbox) | In the world (corridor · M5 Max 64 GB) | [aykhanium/MacBox](https://github.com/aykhanium/MacBox) |
| **PigBun Victory macOS** | Xbox Series | Hybrid · Wine + Direct Metal (No D3DMetal) | [**40.0%**](https://metalwatch-vi.github.io/#proj-pigbun-victory-macos) | In the world (foundation release · room/doorway · Hybrid Direct Metal) | [PigBun-AI/PigBun-Victory-Macos](https://github.com/PigBun-AI/PigBun-Victory-Macos) |
| **BetterXen** | Xbox Series | Independent modular layer (Rust ARM64 + C++20 PE32+ · CrossOver + Rosetta 2 + Mullion D3D12-on-Metal) | [**40.0%**](https://metalwatch-vi.github.io/#proj-betterxen) | In the world (6m 3D gameplay ~27 FPS on Mullion v0.5 · 0 PSO refusals · #887/#901) | [MacosPorters/betterxen](https://github.com/MacosPorters/betterxen) |
| **AeroUp victory-mac (MoltenVK)** | Xbox Series | Vulkan / MoltenVK 1.4.2 macOS port (Rosetta 2 + WineHQ 11.0 · No D3DMetal) | [**30.0%**](https://metalwatch-vi.github.io/#proj-aeroup-victory-mac) | First-run UI & 4K intro (MoltenVK 1.4.2 · 26,503/26,503 SPIR-V · M3 Pro) | [AeroUp/victory-mac](https://github.com/AeroUp/victory-mac) |
| **xcl-mac** | Xbox Series | Based on xcl-dev/xcl | [**27.0%**](https://metalwatch-vi.github.io/#proj-xcl-mac) | Menus / Loading | [utkarshxdev/xcl-mac](https://github.com/utkarshxdev/xcl-mac) |

## PC Ceiling Reference (PortWatch Live)

| Project | Score | GPU / Performance | Status |
| :--- | :---: | :--- | :--- |
| **CNF (Larp)** | **90.5%** | NVIDIA / AMD (Windows) · 25.5 FPS Lab · 30–50 (4K RT 5090) | GitHub Live (★ 11.9k · v1.2.4 / v1.2.6-rc) · #1 PortWatch Lab (87.1%) |
| **VIctory-xmem** | **86.8%** | AMD RDNA 2/3/4 (Linux RADV) · 18.4+ FPS (4K RT) · 28–45 (1080p) | GitHub Live (★ 2.26k) · PortWatch Lab 78.4% |
| **Darner** | **85.4%** | NVIDIA / AMD / Intel (Windows) · 19.2–38.3 FPS (1440p/4K) | Live on git.gtahub.st · PortWatch Lab 75.5% |
| **ReVIctory** | **84.0%** | AMD / NVIDIA (Windows) · 16–47 FPS (RX 9070 XT 4K) | GitHub Live (★ 1.17k) · PortWatch Lab 74.9% |

## PS5 Dump Watch & Native Tools

- **PS5 Private PC Builds** (PS5 Dump · Private PC, 40.0%): Tracked via @malexc_ai (28-30 Nov) & boykopovar/AnyPS5#27523: death4two showed 15 FPS open-water boat gameplay (RTX 5090) and 14-23 FPS cutscenes; qualk hit 2.7-4.6 FPS on RX 9060 XT Linux RADV (11.1 GB VRAM); on 30 Nov, Axellito showcased ~1 min of PS5 cutscene footage with character models, facial animations, textures, lighting, and ~6,758 compiled shaders (Rust renderer pending), while Windows testers in AnyPS5#27523 reached 3D street/car frames in <2 min load (34-38 GB RAM on RTX 3080 Ti/3090). Still zero Apple Silicon gameplay build. Upstream boykopovar/AnyPS5 Windows PC progress continues (#27523 8 GB VRAM / 32 GB RAM 1080p clean 3D world, PR #28637 offline Vulkan pipeline journal replay); still zero Mac build. On 2–3 Dec (AnyPS5 #27523), a Windows tester reached PPSA38500 player control on a 16 GB RTX 4080 (32 GB RAM); still zero Apple Silicon build. New 33s RTX 5090 private PS5 emulator run (~9.9 avg / 9.7 median / 12.8 peak FPS, 102.8 ms avg frame, 12.8 GB VRAM, 0 crashes, 0 Mac build).
- **KytyPS5** (PS5 Dump Watch, 12.0%): Windows/Vulkan test reports (#2600, #2604 on build 61db2f8 / local 028dbb97) log PPSA38500 (v01.002.001, FW 12.00) reaching core init/logo and building Vulkan shader cache before crashing; a community fork resolved a VideoOut stub without passing the crash. No macOS/MoltenVK VI milestone yet (official repo previously closed VI status tickets). Recent Windows/NVIDIA PPSA38500 tickets (#2651, #2647) reach main menu before shader-cache/Guest Fault; still zero macOS/MoltenVK VI milestone.
- **AnyPS5-ARM** (PS5 Mac Relinker Watch, 10.0%): Apple Silicon macOS fork of boykopovar/AnyPS5 (★ 102, v0.2.42) that relinks PS5 ELFs into native Mach-O .app bundles with compute-emulated mesh shaders on MoltenVK and develops a Rosetta-free native-arm64 AOT branch. Merged #238 (2,481 upstream commits), #242 (GPU HTILE fast-clear check), #244 (CompactListRestart), #241 (timestamp pool cap), #240 (quad_perm), and #237 (libmimalloc.dylib), with active perf(agc) PRs #246-#252 (incl. #246 MoltenVK deferred buffer release when queues are idle and #247 Wave64 full-subgroup compute). On upstream #27523, M4 Pro completed a PPSA38500 relinker dry-run, and other PS5 titles run on M3/M4/M5, but open #229 (PPSA38500 fixed-mapping VA overlap crash on macOS) blocks boot; still 0 macOS PPSA38500 boot.
- **Metaspero** (PS5 Mac ARM64 Watch, Tool): Native ARM64 macOS fork of KytyPS5 replacing Rosetta 2 with integrated FEXCore and MoltenVK (v0.2.0, Nov 26). Does not boot PPSA38500 yet and remains gated by MoltenVK mesh-shader support, but watched as the primary Rosetta-free Apple Silicon PS5 path.
- **6stars** (Tool · Unscored, Tool): Independent native Swift + Metal viewer that renders extracted map geometry, vegetation and weather natively on Apple Silicon. Useful for format inspection, not a console runtime.

## Live README Badges, JSON API & Press Wire

Maintainers can embed an auto-updating MetalWatch-VI SVG badge in their repository README (rebuilt automatically on every verified update):

```markdown
[![MetalWatch VI](https://metalwatch-vi.github.io/badges/<project-id>.svg)](https://metalwatch-vi.github.io/#proj-<project-id>)
```

- **Summary badges:** `badges/native-leader.svg` · `badges/fast-leader.svg` · `badges/benchmarks.svg`
- **Static JSON API (bots, launchers & trackers):** [`api/v1/latest.json`](https://metalwatch-vi.github.io/api/v1/latest.json)
- **Plain-text briefing wire (10-line summary):** [`latest.txt`](https://metalwatch-vi.github.io/latest.txt)
- **Private / Unlisted Mac fork?** [Register or update via GitHub Issue](https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/new?template=private_fork.yml) — no public code required.
