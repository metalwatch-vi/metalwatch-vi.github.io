# MetalWatch VI

Independent tracker for running, translating, or recompiling Xbox Series and PS5 console builds on Apple Silicon (M1-M6), separating Native Metal / ARM64 ports from Wine / Hybrid builds. Every benchmark logs real rendered Native FPS with zero Frame Generation inflation and publishes clean-room text metadata only.

**Live Dashboard:** [https://metalwatch-vi.github.io/](https://metalwatch-vi.github.io/) ([EN](https://metalwatch-vi.github.io/) · [ES](https://metalwatch-vi.github.io/es/) · [FR](https://metalwatch-vi.github.io/fr/) · [DE](https://metalwatch-vi.github.io/de/) · [PT](https://metalwatch-vi.github.io/pt/)) · [Compare Ports](https://metalwatch-vi.github.io/compare/) · [16 GB Guide](https://metalwatch-vi.github.io/16gb/) · [Fixes & Archive](https://metalwatch-vi.github.io/fixes/) · [Log Analyzer (`/bench/`)](https://metalwatch-vi.github.io/bench/) · [Porting Playbook](https://metalwatch-vi.github.io/playbook/)

## Live Top Active Ports (MW-Score v2.0)

### Fast Track & Hybrid (Wine + Direct Metal / D3DMetal)

| Port | MW-Score | Best Verified Native FPS | Stack | Repo |
| :--- | :---: | :--- | :--- | :--- |
| **WinMac (sahib453)** | [**91.1** (S)](https://metalwatch-vi.github.io/#proj-winmac-sahib453) | 43.9 avg (M4 Max 64 GB) | Hybrid · ARM64 Wine | [sahib453/WinMac](https://github.com/sahib453/WinMac) |
| **Florida Driving Sim** | [**84.6** (A)](https://metalwatch-vi.github.io/#proj-florida-driving-sim) | 35.2 med (M5 Pro 64 GB) | Hybrid · ARM64 Wine | [RobinWithoutBatman/florida-driving-sim](https://codeberg.org/RobinWithoutBatman/florida-driving-sim) |
| **vodka-macos (mathiash98)** | [**77.9** (A-)](https://metalwatch-vi.github.io/#proj-vodka-macos) | 30.0 med (M5 Max 64 GB) | ARM64 Wine + D3DMetal | [mathiash98/vodka-macos](https://github.com/mathiash98/vodka-macos) |
| **HybridMac (TheHandsomeShr3k)** | [**76.7** (A-)](https://metalwatch-vi.github.io/#proj-hybridmac) | 34.5 med (M5 Pro 48 GB) | Hybrid · ARM64 Wine | [TheHandsomeShr3k/HybridMac](https://github.com/TheHandsomeShr3k/HybridMac) |
| **MacBox GDK · srt54558 Fork (@1kristijan)** | [**71.0** (B+)](https://metalwatch-vi.github.io/#proj-srt54558-macbox-gdk) | 27.0 avg (M4 Max 128 GB) | Hybrid · ARM64 Wine | [srt54558/macbox-gdk](https://github.com/srt54558/macbox-gdk) |
| **MacBox GDK (0xjohnny Direct Metal)** | [**68.8** (B)](https://metalwatch-vi.github.io/#proj-0xjohnny-halfwave-metal) | 26.0 med (M5 Pro 48 GB) | Hybrid · Rosetta | [0xjohnnydev/macbox-gdk](https://github.com/0xjohnnydev/macbox-gdk) |
| **ZverDVD M1 Max (Animacustoms)** | [**62.2** (B-)](https://metalwatch-vi.github.io/#proj-zverdvd-m1-max) | 22.2 avg (M2 Max 32 GB) | Hybrid · Rosetta | [Animacustoms/ZverDVD_M1_Max](https://github.com/Animacustoms/ZverDVD_M1_Max) |
| **larp-macos (baghdady92usa)** | [**52.0** (C-)](https://metalwatch-vi.github.io/#proj-larp-macos) | Self-reported | Wine + D3DMetal | [baghdady92usa/larp-macos](https://git.gtahub.st/baghdady92usa/larp-macos) |

### Native Metal (Zero Wine · Direct to Metal / ARM64)

| Port | MW-Score | Best Verified Native FPS | Stack | Repo |
| :--- | :---: | :--- | :--- | :--- |
| **BareMetalVI** | [**71.9** (B+)](https://metalwatch-vi.github.io/#proj-baremetalvi) | 17.7 med (M4 Pro 24 GB) | Pure ARM64 · Direct Metal | [BareMetalVI/BareMetalVI](https://github.com/BareMetalVI/BareMetalVI) |
| **VIvid (Deya012 Native Metal · 16 GB)** | [**51.4** (C)](https://metalwatch-vi.github.io/#proj-deya012-macos-metal) | 4.5 FPS (M4 16 GB) | Native Metal · Rosetta | [Deya012/VIvid](https://github.com/Deya012/VIvid) |
| **shitisix Native-Victory (ARM64)** | [**47.0** (C-)](https://metalwatch-vi.github.io/#proj-shitisix-native-victory) | Self-reported | Pure ARM64 · Direct Metal | [shitisix/native-victory-macos](https://github.com/shitisix/native-victory-macos) |
| **Leonida Native (LakshanSivakumar)** | [**43.0** (C-)](https://metalwatch-vi.github.io/#proj-leonida-native) | Self-reported | Native Metal · Rosetta | [Private (Issue #3)](https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/3) |
| **Maré (arnaldocarpi)** | [**41.0** (C-)](https://metalwatch-vi.github.io/#proj-arnaldocarpi-native-port) | Self-reported | Native Metal · Rosetta | [Private (Issue #1)](https://www.reddit.com/r/macgaming/comments/1y7xwap/) |

Tracking **45** projects (**35** active, 10 archived) and **224** audited M1-M6 Mac runs · Updated `2026-12-27T09:00:00Z` · Full table & chip hubs: [M1](https://metalwatch-vi.github.io/m1/) · [M2](https://metalwatch-vi.github.io/m2/) · [M3](https://metalwatch-vi.github.io/m3/) · [M4](https://metalwatch-vi.github.io/m4/) · [M5](https://metalwatch-vi.github.io/m5/) · [M6](https://metalwatch-vi.github.io/m6/).

## Apple Silicon Reality Check (RAM & GPU Floors)

| Tier | Role | Reality |
| :--- | :--- | :--- |
| **16 GB RAM** | Tight Series S floor | Lean CrossArch / Native builds sit ~10-12.6 GB vs ~17-18 GB untuned Wine (stay under macOS's ~11.84 GiB Metal cliff) |
| **24 GB RAM** | Practical floor | Usable Series S 720p-1080p headroom without severe swap stalls |
| **32-48+ GB RAM** | Series X headroom | Comfortable margin for Series X profiles, higher resolutions, and long sessions |
| **M3-M6 (Apple9-11)** | HW RT + Mesh cutoff | Native Hardware RT and Mesh Shaders; M1/M2 (Apple7-8) emulate them via compute at higher GPU cost |

## How MW-Score v2.0 Works

- **30 + 70 rubric (Grades S to D):** Pre-playable ports score 0-30 on boot/render milestones; playable ports start at 30 and earn up to 70 across Native Perf (24), Visuals/RT (14), Stability (12), Breadth/16 GB (10), Native Arch (6), and Accessibility (4), minus active regression penalties.
- **Zero Frame Gen inflation:** Only real rendered Native FPS counts; Frame Generation and MetalFX Frame Interpolation are excluded.
- **Self-reported cap + PortWatch parity:** Unverified builds cap at **52.0 (C-)** until an independent second-Mac FG-off test is logged. Legacy PortWatch % parity stays visible on cards and in the JSON API.

## Contribute a Benchmark or Track Your Port

- **Players:** Drop logs into the 100% local [Log Analyzer (`/bench/`)](https://metalwatch-vi.github.io/bench/) (zero uploads, strips `/Users/` paths, 1-click prefill) or open the [Benchmark form](https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/new?template=benchmark_report.yml).
- **Maintainers:** List an unlisted build via [Register Private Fork](https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/new?template=private_fork.yml) or flag factual fixes via [Developer Correction](https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/new?template=dev_correction.yml).

## For Port Developers & Coding Agents (Playbook v3.14)

**78** verified patterns · **61** Darwin/Metal traps · **33** compiler errata · **52** dead ends · **12** deep blueprints.
- **Read:** [HTML](https://metalwatch-vi.github.io/playbook/) · [Router](https://metalwatch-vi.github.io/playbook/index.md) · [Delta](https://metalwatch-vi.github.io/playbook/delta.md) · [Raw `.md`](https://metalwatch-vi.github.io/playbook.md) · [JSON](https://metalwatch-vi.github.io/playbook.json)
- **Agent pull:** `curl -sL https://metalwatch-vi.github.io/playbook/index.md`

## PC Ceiling & PS5 Watch

| PC Reference | PortWatch Lab | Windows D3D12 | Status |
| :--- | :---: | :--- | :--- |
| **larp-more-better** | **94.4%** | 28.1 FPS Lab · 0.26 crashes/h | GitHub Live (★ 2.63k · v0.9.1) · #1 >=100 PortWatch Lab (94.4%) |
| **vodka** | **93.7%** | 29.2 FPS Lab · 0.15 crashes/h | Discontinued (v0.9.2 · GitHub 451 · No Mirror) · #2 >=100 PortWatch Lab (93.7%) |

- **PS5 Watch (PPSA38500):** 0 macOS / MoltenVK boots yet (PS5 Private PC Builds, KytyPS5, AnyPS5-ARM, Metaspero) - see [PS5 Watch](https://metalwatch-vi.github.io/#ps5).

## Badges, API & Clean-Room Policy

Auto-updating SVG badges: live MW-Score v2.0 (`badges/mw-<project-id>.svg`, `badges/mw-fast-leader.svg`, `badges/mw-native-leader.svg`) and legacy PortWatch parity (`badges/<project-id>.svg`, `badges/native-leader.svg`, `badges/fast-leader.svg`, `badges/benchmarks.svg`):

```markdown
[![MetalWatch VI](https://metalwatch-vi.github.io/badges/mw-<project-id>.svg)](https://metalwatch-vi.github.io/#proj-<project-id>)
[![MetalWatch VI](https://metalwatch-vi.github.io/badges/<project-id>.svg)](https://metalwatch-vi.github.io/#proj-<project-id>)
```

- **API & feeds:** [`api/v1/latest.json`](https://metalwatch-vi.github.io/api/v1/latest.json) · [`latest.txt`](https://metalwatch-vi.github.io/latest.txt) · [`llms.txt`](https://metalwatch-vi.github.io/llms.txt) · [`feed.xml`](https://metalwatch-vi.github.io/feed.xml) · [`data/changelog.json`](https://github.com/metalwatch-vi/metalwatch-vi.github.io/blob/main/data/changelog.json)
- **Anti-DMCA:** Independent technical tracker. Zero game files, binaries, title shaders, screenshots, videos, or game download links. Public open-source metadata and user-reported hardware observations only.
