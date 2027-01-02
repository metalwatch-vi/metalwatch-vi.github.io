# MetalWatch VI

Independent tracker for running, translating, or recompiling Xbox Series and PS5 console builds on Apple Silicon (M1-M6), ranking every active verified port in one unified Apple Silicon leaderboard with visible execution genetics (Pure ARM64 AOT, Zero-Wine Native, Hybrid Metal, D3DMetal / Mullion). Every benchmark logs real rendered Native FPS with zero Frame Generation inflation and publishes clean-room text metadata only.

**Live Dashboard:** [https://metalwatch-vi.github.io/](https://metalwatch-vi.github.io/) ([EN](https://metalwatch-vi.github.io/) · [ES](https://metalwatch-vi.github.io/es/) · [FR](https://metalwatch-vi.github.io/fr/) · [DE](https://metalwatch-vi.github.io/de/) · [PT](https://metalwatch-vi.github.io/pt/)) · [Compare Ports](https://metalwatch-vi.github.io/compare/) · [16 GB Guide](https://metalwatch-vi.github.io/16gb/) · [Fixes & Archive](https://metalwatch-vi.github.io/fixes/) · [Log Analyzer (`/bench/`)](https://metalwatch-vi.github.io/bench/) · [Porting Playbook](https://metalwatch-vi.github.io/playbook/)

## Live Top Active Ports (MW-Score v2.1 · Active Verified <=21d)

| Port | MW-Score | Best Verified Native FPS | Genetics / Stack | Repo |
| :--- | :---: | :--- | :--- | :--- |
| **Florida Driving Sim** | [**89.6** (A+)](https://metalwatch-vi.github.io/#proj-florida-driving-sim) | 47.4 med (M5 Max 48 GB) | Hybrid Metal · ARM64 Wine | [RobinWithoutBatman/florida-driving-sim](https://codeberg.org/RobinWithoutBatman/florida-driving-sim) |
| **HybridMac (TheHandsomeShr3k)** | [**87.7** (A+)](https://metalwatch-vi.github.io/#proj-hybridmac) | 36.7 med (M5 Max 48 GB) | Hybrid Metal · ARM64 Wine | [TheHandsomeShr3k/HybridMac](https://github.com/TheHandsomeShr3k/HybridMac) |
| **Hayt (dartersfloss)** | [**84.9** (A)](https://metalwatch-vi.github.io/#proj-hayt) | 41.2 med (M4 Max 64 GB) | Zero-Wine Native · ARM64 JIT | [dartersfloss/hayt](https://github.com/dartersfloss/hayt) |
| **WinMac (sahib453)** | [**84.8** (A)](https://metalwatch-vi.github.io/#proj-winmac-sahib453) | 43.9 avg (M4 Max 64 GB) | Hybrid Metal · ARM64 Wine | [sahib453/WinMac](https://github.com/sahib453/WinMac) |
| **vodka-macos (mathiash98)** | [**73.9** (B+)](https://metalwatch-vi.github.io/#proj-vodka-macos) | 30.0 med (M5 Max 64 GB) | D3DMetal / Mullion · ARM64 Wine | [mathiash98/vodka-macos](https://github.com/mathiash98/vodka-macos) |
| **BareMetalVI** | [**69.4** (B)](https://metalwatch-vi.github.io/#proj-baremetalvi) | 20.0 med (M4 Pro 48 GB) | Pure ARM64 AOT · Direct Metal | [BareMetalVI/BareMetalVI](https://github.com/BareMetalVI/BareMetalVI) |
| **MacBox GDK · srt54558 Fork (@1kristijan)** | [**65.9** (B)](https://metalwatch-vi.github.io/#proj-srt54558-macbox-gdk) | 27.0 avg (M4 Max 128 GB) | Hybrid Metal · ARM64 Wine | [srt54558/macbox-gdk](https://github.com/srt54558/macbox-gdk) |
| **osx-box (QilinFalcon)** | [**64.9** (B-)](https://metalwatch-vi.github.io/#proj-osx-box) | 23.1 med (M5 16 GB) | Hybrid Metal · ARM64 Wine | [QilinFalcon/osx-box](https://github.com/QilinFalcon/osx-box) |
| **MacBox GDK (0xjohnny Direct Metal)** | [**62.9** (B-)](https://metalwatch-vi.github.io/#proj-0xjohnny-halfwave-metal) | 26.0 med (M5 Pro 48 GB) | Hybrid Metal · Rosetta | [0xjohnnydev/macbox-gdk](https://github.com/0xjohnnydev/macbox-gdk) |
| **ZverDVD M1 Max (Animacustoms)** | [**61.1** (B-)](https://metalwatch-vi.github.io/#proj-zverdvd-m1-max) | 26.5 avg (M2 Max 32 GB) | Hybrid Metal · Rosetta | [Animacustoms/ZverDVD_M1_Max](https://github.com/Animacustoms/ZverDVD_M1_Max) |
| **VIctory-SebMac** | [**52.5** (C)](https://metalwatch-vi.github.io/#proj-victory-sebmac) | 17.0 med (M1 Max 32 GB) | Hybrid Metal · Rosetta | [ZebeastSantaCruz83142069/VIctory-SebMac](https://github.com/ZebeastSantaCruz83142069/VIctory-SebMac) |
| **VIvid (Deya012 Native Metal · 16 GB)** | [**49.2** (C)](https://metalwatch-vi.github.io/#proj-deya012-macos-metal) | 4.5 FPS (M4 16 GB) | Zero-Wine Native · Direct Metal | [Deya012/VIvid](https://github.com/Deya012/VIvid) |
| **3r1 MetalBridge (ex 3r1 Graphics)** | [**48.4** (C)](https://metalwatch-vi.github.io/#proj-3r1-graphics-macos) | 3.5 FPS (M5 Pro 64 GB) | D3DMetal / Mullion | [fabriziodee/3r1-MetalBridge](https://github.com/fabriziodee/3r1-MetalBridge) |

Tracking **52** projects (**42** active, 10 archived) and **457** audited M1-M6 Mac runs · Updated `2027-01-02T17:15:00Z` · Full table & chip hubs: [M1](https://metalwatch-vi.github.io/m1/) · [M2](https://metalwatch-vi.github.io/m2/) · [M3](https://metalwatch-vi.github.io/m3/) · [M4](https://metalwatch-vi.github.io/m4/) · [M5](https://metalwatch-vi.github.io/m5/) · [M6](https://metalwatch-vi.github.io/m6/).

## Apple Silicon Reality Check (RAM & GPU Floors)

| Tier | Role | Reality |
| :--- | :--- | :--- |
| **16 GB RAM** | Tight Series S floor | Lean CrossArch / Native builds sit ~10-12.6 GB vs ~17-18 GB untuned Wine (stay under macOS's ~11.84 GiB Metal cliff) |
| **24 GB RAM** | Practical floor | Usable Series S 720p-1080p headroom without severe swap stalls |
| **32-48+ GB RAM** | Series X headroom | Comfortable margin for Series X profiles, higher resolutions, and long sessions |
| **M3-M6 (Apple9-11)** | HW RT + Mesh cutoff | Native Hardware RT and Mesh Shaders; M1/M2 (Apple7-8) emulate them via compute at higher GPU cost |

## How MW-Score v2.1 Works (Live)

- **30 + 70 budget (Grades S to D):** Pre-playable ports score 0-30 on boot/render milestones; playable ports start at 30 and earn up to 70 across Native Perf (24), Visuals/RT (14), Stability (12), Breadth/16 GB (10), Native Arch (6), and Accessibility (4), minus active regression penalties. Zero Frame Generation inflation; Self-reported builds cap at **52.0 (C-)**; legacy PortWatch parity stays preserved in the JSON API.
- **Stock-only v2.1 scoring:** Scores best verified stock native FPS (0-12 at 60 FPS) and measured `1% low` (0-3 at 30 FPS) independently (`p10` never substitutes for `1% low`). Base/Air GPUs (`<=12` cores) earn up to 3 pts on M1-M5 and 2 on any generation. Standard benchmarks qualify below 3 minutes. PR builds, local tweaks and RT cuts are excluded. Light scenes, reduced settings, sub-720p input and short non-standard runs (<5 min) cap at 30 FPS without 4K credit. Virtual 4K UI is excluded. Endurance uses `frames >100 ms`. Full HW RT needs >=20 stock FPS. Exact 16 GB survival excludes larger Macs.
- **Grade S Excellence Gate** applies at 90.0 including rounding. One uncapped stock run must reach >=40 native FPS and >=25 FPS `1% low` with FG off. A verified M1-M5 Base/Air (`<=12` GPU cores) must reach >=18 FPS and active penalties must be zero. Otherwise the maximum is **89.9 A+**.
- **Benchmark categories:** **Standard Benchmark** (`Rush Hour` / `VIrage` / built-in 4m-5m, exempt from `<5m` cap), **Open World Gameplay** (`>=5m` stock 100% draw/peds/traffic), and **Endurance** (`30m`/`60m`/`120m+` with hitch rate, peak RAM, and swap).
- **MW-Score v2.2 Calibration (Target: Jan 15):** Shadow preview running alongside live v2.1 using `5x3` per-chip normalization (`M1-M5` x Base/Pro/Max), strict `FG=0` gameplay runs, real `1% low` (never `p10`/`p99`), pixel-area `720p = 1.00` scaling, world-density and M3+ RT fairness, separate Coverage, and the frozen 9-field `MW_BENCH_V22` 1-line JSON spec on [`/bench/`](https://metalwatch-vi.github.io/bench/).

## Contribute a Benchmark or Track Your Port

- **Players:** Drop logs into the 100% local [Log Analyzer (`/bench/`)](https://metalwatch-vi.github.io/bench/) (zero uploads, strips `/Users/` paths, 1-click prefill) or open the [Benchmark form](https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/new?template=benchmark_report.yml).
- **Maintainers:** List an unlisted build via [Register Private Fork](https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/new?template=private_fork.yml) or flag factual fixes via [Developer Correction](https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/new?template=dev_correction.yml).

## For Port Developers & Coding Agents (Playbook v3.17)

**101** verified patterns · **79** Darwin/Metal traps · **46** compiler errata · **63** dead ends · **14** deep blueprints.
- **Read:** [HTML](https://metalwatch-vi.github.io/playbook/) · [Router](https://metalwatch-vi.github.io/playbook/index.md) · [Delta](https://metalwatch-vi.github.io/playbook/delta.md) · [Raw `.md`](https://metalwatch-vi.github.io/playbook.md) · [JSON](https://metalwatch-vi.github.io/playbook.json)
- **Agent pull:** `curl -sL https://metalwatch-vi.github.io/playbook/index.md`

## PC Ceiling & PS5 Watch

| PC Reference | PortWatch Lab | Windows D3D12 | Status |
| :--- | :---: | :--- | :--- |
| **Suspect** | **96.9%** | 30.0 FPS Lab · 0.04 crashes/h | GitHub Live (★ 880 · v3.3.1) · #1 >=100 PortWatch Lab (96.9%) |
| **larp-more-better** | **96.5%** | 30.0 FPS Lab · 0.19 crashes/h | GitHub Live (★ 2,968 · v0.9.1) · #2 >=100 PortWatch Lab (96.5%) |

- **PS5 Watch (PPSA38500):** 0 macOS / MoltenVK boots yet (PS5 Private PC Builds, KytyPS5, AnyPS5-ARM, Metaspero) - see [PS5 Watch](https://metalwatch-vi.github.io/#ps5).

## Badges, API & Clean-Room Policy

Auto-updating SVG badges: live MW-Score v2.1 (`badges/mw-<project-id>.svg`, `badges/mw-fast-leader.svg`, `badges/mw-native-leader.svg`) and legacy PortWatch parity (`badges/<project-id>.svg`, `badges/native-leader.svg`, `badges/fast-leader.svg`, `badges/benchmarks.svg`):

```markdown
[![MetalWatch VI](https://metalwatch-vi.github.io/badges/mw-<project-id>.svg)](https://metalwatch-vi.github.io/#proj-<project-id>)
[![MetalWatch VI](https://metalwatch-vi.github.io/badges/<project-id>.svg)](https://metalwatch-vi.github.io/#proj-<project-id>)
```

- **API & feeds:** [`api/v1/latest.json`](https://metalwatch-vi.github.io/api/v1/latest.json) · [`latest.txt`](https://metalwatch-vi.github.io/latest.txt) · [`llms.txt`](https://metalwatch-vi.github.io/llms.txt) · [`feed.xml`](https://metalwatch-vi.github.io/feed.xml) · [`data/changelog.json`](https://github.com/metalwatch-vi/metalwatch-vi.github.io/blob/main/data/changelog.json)
- **Anti-DMCA:** Independent technical tracker. Zero game files, binaries, title shaders, screenshots, videos, or game download links. Public open-source metadata and user-reported hardware observations only.
