# MetalWatch VI

> **Every serious attempt to run, translate or recompile the leaked Xbox Series and PS5 builds on Apple Silicon, separating Native Metal / ARM64 from Fast-Track Wine.**

- **Live dashboard:** [https://metalwatch-vi.github.io/](https://metalwatch-vi.github.io/) ([EN](https://metalwatch-vi.github.io/) · [ES](https://metalwatch-vi.github.io/es/) · [FR](https://metalwatch-vi.github.io/fr/) · [DE](https://metalwatch-vi.github.io/de/) · [PT](https://metalwatch-vi.github.io/pt/))
- **Chip guides:** [Apple M1](https://metalwatch-vi.github.io/m1/) · [Apple M2](https://metalwatch-vi.github.io/m2/) · [Apple M3](https://metalwatch-vi.github.io/m3/) · [Apple M4](https://metalwatch-vi.github.io/m4/) · [Apple M5](https://metalwatch-vi.github.io/m5/)
- **Direct sections:** [Native Metal](https://metalwatch-vi.github.io/#native-race) · [Fast Track](https://metalwatch-vi.github.io/#fast-race) · [36 Mac Benchmarks](https://metalwatch-vi.github.io/#mac-tests) · [Hardware Matrix](https://metalwatch-vi.github.io/#hardware) · [Scoring](https://metalwatch-vi.github.io/#scoring) · [FAQ](https://metalwatch-vi.github.io/#faq) · [Atom Feed](https://metalwatch-vi.github.io/feed.xml) · [llms.txt](https://metalwatch-vi.github.io/llms.txt)
- **Last updated (UTC):** `2026-11-30T17:56:00Z`
- **Audit log:** `ops/runs/2026-11-30_1756.md`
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
| **BareMetalVI** | Xbox Series | Public successor to LakshanSivakumar/Native-Victory-macOS (consolidating froziiik, bulbulogludemir, and AnastasisKon ports); Zero Wine / Direct Metal | [**56.9%**](https://metalwatch-vi.github.io/#proj-baremetalvi) | Playable (~4.3 FPS · ARM64 parity · 99% shaders · Native Metal) | [BareMetalVI/BareMetalVI](https://github.com/BareMetalVI/BareMetalVI) |
| **Maré (arnaldocarpi)** | Xbox Series | Independent · Rosetta 2 host + GFX10-to-Metal (No Wine) | [**55.8%**](https://metalwatch-vi.github.io/#proj-arnaldocarpi-native-port) | Playable (~6.5 FPS · 1 Mac self-reported · Native Metal) | [Private / Unlisted · author arnaldocarpi (Issue #1)](https://www.reddit.com/r/macgaming/comments/1y7xwap/) |
| **Leonida Native (LakshanSivakumar)** | Xbox Series | Private successor to Native-Victory-macOS (Rosetta 2 + Metal) | [**55.5%**](https://metalwatch-vi.github.io/#proj-leonida-native) | Playable (~4 FPS prologue + saves · 1 Mac self-reported · Native Metal) | [Private / Unlisted · LakshanSivakumar/leonida-native-macos (Issue #3)](https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/3) |
| **Deya012 Native Metal (16 GB)** | Xbox Series | Public 16 GB continuation fork of Native-Victory-macOS | [**54.8%**](https://metalwatch-vi.github.io/#proj-deya012-macos-metal) | Playable (2–3 FPS on 16 GB M4 · 30m no-OOM · Native Metal) | [Deya012/gta6-macos-metal](https://github.com/Deya012/gta6-macos-metal) |
| **VIa (Mandy-MacOS)** | Xbox Series | Official macOS host of ProjectLeonida/mandy | [**54.3%**](https://metalwatch-vi.github.io/#proj-via-mandy-macos) | Playable (~2 FPS · 1 Mac self-reported · Native Metal) | [ProjectLeonida/Mandy-MacOS](https://github.com/ProjectLeonida/Mandy-MacOS) |
| **Native-Victory-macOS** | Xbox Series | Fork of Marvisak/VIctory | [**45.0%**](https://metalwatch-vi.github.io/#proj-native-victory-macos) | In the world (consolidated into BareMetalVI/BareMetalVI) | [LakshanSivakumar/Native-Victory-macOS](https://github.com/LakshanSivakumar/Native-Victory-macOS) |
| **shitisix Native-Victory (ARM64)** | Xbox Series | AOT ARM64 + Native Metal fork of Native-Victory-macOS | [**45.0%**](https://metalwatch-vi.github.io/#proj-shitisix-native-victory) | In the world (~3.5 FPS · 283 ms Series X · AOT ARM64 + Native Metal) | [shitisix/native-victory-macos](https://github.com/shitisix/native-victory-macos) |
| **ScarlettMac Native** | Xbox Series | Native Metal fork of ScarlettMac (Rust + Rosetta · No Wine) | [**42.5%**](https://metalwatch-vi.github.io/#proj-scarlettmac-native) | In the world (21m native Metal opening · 4–5 FPS on 36 GB) | [AeroUp/scarlettmac-native](https://github.com/AeroUp/scarlettmac-native) |
| **BareMetal (prex-xo)** | Xbox Series | Private Native Metal (Rosetta 2 + exp. ARM64 · No Wine) | [**35.0%**](https://metalwatch-vi.github.io/#proj-baremetal-native) | World load (black screen · 4–6 FPS · 1 Mac private) | [Private / Unlisted · commit 4970b597 (Issue #2)](https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/2) |
| **Rustory VI** | Xbox Series | Standalone Native Metal (Rust + Metal · Zero Wine) | [**35.0%**](https://metalwatch-vi.github.io/#proj-rustory-vi) | Menus & Prologue Load (20–30 FPS menus · incomplete 3D world · Native Metal) | [starsix55/rustory-vi](https://github.com/starsix55/rustory-vi) |
| **Mangrove (PerceptionSilent5111)** | Xbox Series | From-scratch ARM64 static recompilation (No Rosetta / No Wine) | [**22.0%**](https://metalwatch-vi.github.io/#proj-mangrove-static-recomp) | First frame & audio (Pure ARM64 static recomp · Private) | [Private / Unlisted · Mangrove (r/macgaming Update 2, 453↑)](https://www.reddit.com/r/macgaming/comments/1y8bhyd/) |
| **XSXEmu** | Xbox Series | Independent (Rust) | [**10.0%**](https://metalwatch-vi.github.io/#proj-xsxemu) | Exe runs | [daeken/XSXEmu](https://github.com/daeken/XSXEmu) |
| **Xenora** | Xbox Series | Clean-Room (No Wine / No Rosetta) | [**9.8%**](https://metalwatch-vi.github.io/#proj-xenora) | Groundwork (threaded Metal fixture) | [ranveersoni98/Xenora](https://github.com/ranveersoni98/Xenora) |

## Fast Track Race (Rosetta 2 + CrossOver Wine + D3DMetal / Hybrid Direct Metal)

| Project | Dump | Upstream | Score | Milestone | Repo |
| :--- | :---: | :--- | :---: | :--- | :--- |
| **Halfwave (VIctory-macOS)** | Xbox Series | Fork of VIctory-macOS | [**64.2%**](https://metalwatch-vi.github.io/#proj-halfwave50-fork) | Playable · 2.0–4.3 FPS + 15m boat drive (17 Macs) | [halfwave50/VIctory-macOS-halfwave50](https://github.com/halfwave50/VIctory-macOS-halfwave50) |
| **Ahmet VIctory (mac-newbase)** | Xbox Series | Fork of avatarmanz/VIctory-7900XTX + mach_vm_remap Mac layer | [**64.0%**](https://metalwatch-vi.github.io/#proj-ahmet-mac-newbase) | Playable · 5.7–7.7 FPS median open world (M5 Max · Zero-Copy) | [Ahmet-Dedeler/VIctory](https://github.com/Ahmet-Dedeler/VIctory/tree/mac-newbase) |
| **VIctory-macOS** | Xbox Series | Tracks Marvisak/VIctory | [**62.4%**](https://metalwatch-vi.github.io/#proj-victory-macos) | Playable (1–12 FPS open world · multi-Mac) | [pragyaangaur/VIctory-macOS](https://github.com/pragyaangaur/VIctory-macOS) |
| **ScarlettMac** | Xbox Series | Based on xcl-dev/xcl & VIctory | [**56.7%**](https://metalwatch-vi.github.io/#proj-scarlettmac) | Playable (Prologue controls + BVH · ~3–4 FPS) | [paveledits/ScarlettMac](https://github.com/paveledits/ScarlettMac) |
| **64bitMango VIctory-macOS** | Xbox Series | Fork of VIctory-macOS | [**54.8%**](https://metalwatch-vi.github.io/#proj-64bitmango-victory-macos) | Playable (4–6 FPS M5 Pro) | [64bitmango/VIctory-macOS](https://github.com/64bitmango/VIctory-macOS) |
| **MetalVI** | Xbox Series | VIctory fork + custom victorymetal unixlib (No D3DMetal) | [**45.0%**](https://metalwatch-vi.github.io/#proj-metalvi) | In the world (lit 3D · ~0.8 FPS · 2 Macs · Hybrid Direct Metal) | [Aoody743/MetalVI](https://github.com/Aoody743/MetalVI) |
| **Solarthis M5 Fork** | Xbox Series | Fork of VIctory-macOS (bf99e72 · M5 study) | [**45.0%**](https://metalwatch-vi.github.io/#proj-solarthis-fork) | In the world (4–5 FPS heavy scenes · M5 24 GB study) | [Solarthis/victory-macos-m5](https://github.com/Solarthis/victory-macos-m5) |
| **3r1 Graphics macOS (V5)** | Xbox Series | VIctory + Graphics V5 patches (CrossOver + D3DMetal) | [**45.0%**](https://metalwatch-vi.github.io/#proj-3r1-graphics-macos) | In the world (boat scene 7.2 FPS median · M1 Max 32 GB) | [fabriziodee/3r1-Graphics-macOS](https://github.com/fabriziodee/3r1-Graphics-macOS) |
| **MacBox** | Xbox Series | Pinned Halfwave engine (was XCL) | [**40.0%**](https://metalwatch-vi.github.io/#proj-macbox) | In the world (corridor · M5 Max 64 GB) | [aykhanium/MacBox](https://github.com/aykhanium/MacBox) |
| **PigBun Victory macOS** | Xbox Series | Hybrid · Wine + Direct Metal (No D3DMetal) | [**40.0%**](https://metalwatch-vi.github.io/#proj-pigbun-victory-macos) | In the world (foundation release · room/doorway · Hybrid Direct Metal) | [PigBun-AI/PigBun-Victory-Macos](https://github.com/PigBun-AI/PigBun-Victory-Macos) |
| **xcl-mac** | Xbox Series | Based on xcl-dev/xcl | [**27.0%**](https://metalwatch-vi.github.io/#proj-xcl-mac) | Menus / Loading | [utkarshxdev/xcl-mac](https://github.com/utkarshxdev/xcl-mac) |
| **BetterXen** | Xbox Series | Independent modular layer (Rust ARM64 + C++20 PE32+ · Non-VIctory) | [**25.0%**](https://metalwatch-vi.github.io/#proj-betterxen) | Picture / First-run menus (BX_CONSOLE_SHADERS=1 · M5 32 GB) | [MacosPorters/betterxen](https://github.com/MacosPorters/betterxen) |

## PC Ceiling Reference (PortWatch Live)

| Project | Score | GPU / Performance | Status |
| :--- | :---: | :--- | :--- |
| **Belobug** | **91.3%** | AMD RX 9070 XT 16 GB · 22 FPS avg | GitHub 404 (cause unknown) · Mirror live |
| **VIctory-NVIDIA** | **90.0%** | NVIDIA · 20 FPS avg | GitHub Public |
| **CGBJ** | **89.6%** | NVIDIA 16 GB VRAM · 25 FPS avg | No public code / GitHub 404 |
| **NotNozy** | **87.1%** | AMD · 16 FPS avg | No public code · Rumble |

## PS5 Dump Watch & Native Tools

- **PS5 Private PC Builds** (PS5 Dump · Private PC, 40.0%): Tracked via @malexc_ai (28 Nov): private PS5 PC builds surged past Shadowdog's Nov 26 0.21 FPS cutscene. death4two demonstrated 15 FPS open-water boat gameplay (water, reflections, minimap; RTX 5090, FG status unconfirmed) and 14–23 FPS cutscenes; qualk hit 2.7–4.6 FPS on RX 9060 XT Linux RADV (11.1 GB VRAM, >11,000 shaders); TakeThree published a BC-250-only KytyPS5 fork. Still zero Apple Silicon build.
- **KytyPS5** (PS5 Dump Watch, 12.0%): Windows/Vulkan test reports (#2600, #2604 on build 61db2f8 / local 028dbb97) log PPSA38500 (v01.002.001, FW 12.00) reaching core init/logo and building Vulkan shader cache before crashing; a community fork resolved a VideoOut stub without passing the crash. No macOS/MoltenVK VI milestone yet (official repo previously closed VI status tickets).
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
