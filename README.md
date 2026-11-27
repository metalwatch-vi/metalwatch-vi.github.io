# MetalWatch VI

> **Every serious attempt to run, translate or recompile the leaked Xbox Series and PS5 builds on Apple Silicon, separating Native Metal / ARM64 from Fast-Track Wine.**

- **Live dashboard:** https://metalwatch-vi.github.io/
- **Last updated (UTC):** `2026-11-27T16:33:56Z`
- **Audit log:** `ops/runs/2026-11-27_1633.md`
- **Policy:** Independent technical tracker. Zero game files, binaries, shaders, screenshots, videos, or download links. Public open-source metadata and user-reported hardware observations only.

## Native Metal Race (Zero Wine · Direct to Metal / ARM64)

| Project | Dump | Upstream | Score | Milestone | Repo |
| :--- | :---: | :--- | :---: | :--- | :--- |
| **Native-Victory-macOS** | Xbox Series | Fork of Marvisak/VIctory | **45.0%** | In the world (real picture, dark) | [LakshanSivakumar/Native-Victory-macOS](https://github.com/LakshanSivakumar/Native-Victory-macOS) |
| **arnaldocarpi Native Port** | Xbox Series | Private / Independent (Rosetta + No Wine) | **25.0%** | Audio & textures (unverified) | [Private / Unlisted · spotted on r/macgaming (203↑)](https://www.reddit.com/r/macgaming/comments/1y62kdx/) |
| **XSXEmu** | Xbox Series | Independent (Rust) | **10.0%** | Exe runs | [daeken/XSXEmu](https://github.com/daeken/XSXEmu) |
| **Xenora** | Xbox Series | Clean-Room (No Wine / No Rosetta) | **9.8%** | Groundwork (threaded Metal fixture) | [ranveersoni98/Xenora](https://github.com/ranveersoni98/Xenora) |

## Fast Track Race (Rosetta 2 + CrossOver Wine + D3DMetal)

| Project | Dump | Upstream | Score | Milestone | Repo |
| :--- | :---: | :--- | :---: | :--- | :--- |
| **VIctory-macOS** | Xbox Series | Tracks Marvisak/VIctory | **60.1%** | Playable (~2.3–3 FPS · multi-Mac) | [pragyaangaur/VIctory-macOS](https://github.com/pragyaangaur/VIctory-macOS) |
| **halfwave50 Fork** | Xbox Series | Fork of VIctory-macOS | **58.1%** | Playable · 4.8 FPS M5 Pro | [Private / Unlisted · cited in VIctory-macOS #455, #496 & #505](https://github.com/pragyaangaur/VIctory-macOS/issues/505) |
| **ScarlettMac** | Xbox Series | Based on xcl-dev/xcl & VIctory | **56.1%** | Playable (Prologue controls · ~4 FPS) | [paveledits/ScarlettMac](https://github.com/paveledits/ScarlettMac) |
| **64bitMango VIctory-macOS** | Xbox Series | Fork of VIctory-macOS | **54.8%** | Playable (4–6 FPS M5 Pro) | [64bitmango/VIctory-macOS](https://github.com/64bitmango/VIctory-macOS) |
| **Solarthis M5 Fork** | Xbox Series | Fork of VIctory-macOS (bf99e728) | **40.0%** | In the world (Apple M5) | [Private / Unlisted · cited in VIctory-macOS #496](https://github.com/pragyaangaur/VIctory-macOS/issues/496) |
| **xcl-mac** | Xbox Series | Based on xcl-dev/xcl | **27.0%** | Menus / Loading | [utkarshxdev/xcl-mac](https://github.com/utkarshxdev/xcl-mac) |
| **MacBox** | Xbox Series | Derivative of xcl-dev/xcl | **25.0%** | First frame | [aykhanium/MacBox](https://github.com/aykhanium/MacBox) |

## PC Ceiling Reference (PortWatch Live)

| Project | Score | GPU / Performance | Status |
| :--- | :---: | :--- | :--- |
| **Belobug** | **91.3%** | AMD RX 9070 XT 16 GB · 22 FPS avg | GitHub Public |
| **VIctory-NVIDIA** | **90.0%** | NVIDIA · 20 FPS avg | GitHub Public |
| **CGBJ** | **89.6%** | NVIDIA 16 GB VRAM · 25 FPS avg | No public code / GitHub 404 |
| **NotNozy** | **87.1%** | AMD · 16 FPS avg | No public code · Rumble |

## PS5 Dump Watch & Native Tools

- **Shadowdog (PS5 Private)** (PS5 Dump · Private PC, 25.0%): Reported via @malexc_ai (26 Nov): private PS5 build rendering a cutscene at 0.21 FPS with 2,918 of 2,920 shaders compiled. Kept offline over takedown concerns until 5+ FPS; proves the Nov 26 PS5 dump renders far beyond KytyPS5's splash screen. No Apple Silicon build yet.
- **KytyPS5** (PS5 Dump Watch, 12.0%): Nov 26 PS5 dump PPSA38500 (v13): r/FitGirlRepack reports (100↑) now reach the menu before crashing on PC Win x64, and Frozzy built an Xbox-to-Kyty save converter (@malexc_ai). Early Linux AnyPS5 progress (384↑) also surfaced, while Apple Silicon MoltenVK testing remains uncorroborated.
- **6stars** (Tool · Unscored, Tool): Independent native Swift + Metal viewer that renders extracted map geometry, vegetation and weather natively on Apple Silicon. Useful for format inspection, not a console runtime.
