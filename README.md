# MetalWatch VI

> **Every serious attempt to run, translate or recompile the leaked Xbox Series and PS5 builds on Apple Silicon, separating Native Metal / ARM64 from Fast-Track Wine.**

- **Live dashboard:** https://metalwatch-vi.github.io/
- **Last updated (UTC):** `2026-11-30T01:50:00Z`
- **Audit log:** `ops/runs/2026-11-30_0150.md`
- **Policy:** Independent technical tracker. Zero game files, binaries, shaders, screenshots, videos, or download links. Public open-source metadata and user-reported hardware observations only.

## Native Metal Race (Zero Wine · Direct to Metal / ARM64)

| Project | Dump | Upstream | Score | Milestone | Repo |
| :--- | :---: | :--- | :---: | :--- | :--- |
| **Maré (arnaldocarpi)** | Xbox Series | Independent · Rosetta 2 host + GFX10-to-Metal (No Wine) | **55.8%** | Playable (~6.5 FPS · 1 Mac self-reported · Native Metal) | [Private / Unlisted · author arnaldocarpi (Issue #1)](https://www.reddit.com/r/macgaming/comments/1y7xwap/) |
| **Leonida Native (LakshanSivakumar)** | Xbox Series | Private successor to Native-Victory-macOS (Rosetta 2 + Metal) | **55.5%** | Playable (~4 FPS prologue + saves · 1 Mac self-reported · Native Metal) | [Private / Unlisted · LakshanSivakumar/leonida-native-macos (Issue #3)](https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/3) |
| **Deya012 Native Metal (16 GB)** | Xbox Series | Public 16 GB continuation fork of Native-Victory-macOS | **54.8%** | Playable (2–3 FPS on 16 GB M4 · 30m no-OOM · Native Metal) | [Deya012/gta6-macos-metal](https://github.com/Deya012/gta6-macos-metal) |
| **VIa (Mandy-MacOS)** | Xbox Series | Official macOS host of ProjectLeonida/mandy | **54.3%** | Playable (~2 FPS · 1 Mac self-reported · Native Metal) | [ProjectLeonida/Mandy-MacOS](https://github.com/ProjectLeonida/Mandy-MacOS) |
| **Native-Victory-macOS** | Xbox Series | Fork of Marvisak/VIctory | **45.0%** | In the world (lit world · dev moving private) | [LakshanSivakumar/Native-Victory-macOS](https://github.com/LakshanSivakumar/Native-Victory-macOS) |
| **shitisix Native-Victory (ARM64)** | Xbox Series | AOT ARM64 + Native Metal fork of Native-Victory-macOS | **45.0%** | In the world (2.6–3.8 FPS · AOT ARM64 + Native Metal) | [shitisix/native-victory-macos](https://github.com/shitisix/native-victory-macos) |
| **ScarlettMac Native** | Xbox Series | Native Metal fork of ScarlettMac (Rust + Rosetta · No Wine) | **42.5%** | In the world (21m native Metal opening · 4–5 FPS on 36 GB) | [AeroUp/scarlettmac-native](https://github.com/AeroUp/scarlettmac-native) |
| **BareMetal (prex-xo)** | Xbox Series | Private Native Metal (Rosetta 2 + exp. ARM64 · No Wine) | **35.0%** | World load (black screen · 4–6 FPS · 1 Mac private) | [Private / Unlisted · commit 4970b597 (Issue #2)](https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/2) |
| **Mangrove (PerceptionSilent5111)** | Xbox Series | From-scratch ARM64 static recompilation (No Rosetta / No Wine) | **22.0%** | First frame & audio (Pure ARM64 static recomp · Private) | [Private / Unlisted · r/macgaming Update 2 (414↑)](https://www.reddit.com/r/macgaming/comments/1y8bhyd/) |
| **XSXEmu** | Xbox Series | Independent (Rust) | **10.0%** | Exe runs | [daeken/XSXEmu](https://github.com/daeken/XSXEmu) |
| **Xenora** | Xbox Series | Clean-Room (No Wine / No Rosetta) | **9.8%** | Groundwork (threaded Metal fixture) | [ranveersoni98/Xenora](https://github.com/ranveersoni98/Xenora) |

## Fast Track Race (Rosetta 2 + CrossOver Wine + D3DMetal)

| Project | Dump | Upstream | Score | Milestone | Repo |
| :--- | :---: | :--- | :---: | :--- | :--- |
| **Halfwave (VIctory-macOS)** | Xbox Series | Fork of VIctory-macOS | **64.2%** | Playable · 2.0–4.3 FPS + 15m boat drive (15 Macs) | [halfwave50/VIctory-macOS-halfwave50](https://github.com/halfwave50/VIctory-macOS-halfwave50) |
| **Ahmet VIctory (mac-newbase)** | Xbox Series | Fork of avatarmanz/VIctory-7900XTX + mach_vm_remap Mac layer | **64.0%** | Playable · 5.7–7.7 FPS median open world (M5 Max · Zero-Copy) | [Ahmet-Dedeler/VIctory](https://github.com/Ahmet-Dedeler/VIctory/tree/mac-newbase) |
| **VIctory-macOS** | Xbox Series | Tracks Marvisak/VIctory | **62.4%** | Playable (past prison · 2–6 FPS · multi-Mac) | [pragyaangaur/VIctory-macOS](https://github.com/pragyaangaur/VIctory-macOS) |
| **ScarlettMac** | Xbox Series | Based on xcl-dev/xcl & VIctory | **56.7%** | Playable (Prologue controls + BVH · ~3–4 FPS) | [paveledits/ScarlettMac](https://github.com/paveledits/ScarlettMac) |
| **64bitMango VIctory-macOS** | Xbox Series | Fork of VIctory-macOS | **54.8%** | Playable (4–6 FPS M5 Pro) | [64bitmango/VIctory-macOS](https://github.com/64bitmango/VIctory-macOS) |
| **MetalVI** | Xbox Series | VIctory fork + custom victorymetal unixlib (No D3DMetal) | **45.0%** | In the world (lit 3D · ~0.8 FPS · Hybrid Direct Metal, No D3DMetal) | [Aoody743/MetalVI](https://github.com/Aoody743/MetalVI) |
| **Solarthis M5 Fork** | Xbox Series | Fork of VIctory-macOS (bf99e72 · M5 study) | **45.0%** | In the world (4–5 FPS heavy scenes · M5 24 GB study) | [Solarthis/victory-macos-m5](https://github.com/Solarthis/victory-macos-m5) |
| **3r1 Graphics macOS (V5)** | Xbox Series | VIctory + Graphics V5 patches (CrossOver + D3DMetal) | **45.0%** | In the world (boat scene 7.2 FPS median · M1 Max 32 GB) | [fabriziodee/3r1-Graphics-macOS](https://github.com/fabriziodee/3r1-Graphics-macOS) |
| **MacBox** | Xbox Series | Pinned Halfwave engine (was XCL) | **40.0%** | In the world (corridor · M5 Max 64 GB) | [aykhanium/MacBox](https://github.com/aykhanium/MacBox) |
| **xcl-mac** | Xbox Series | Based on xcl-dev/xcl | **27.0%** | Menus / Loading | [utkarshxdev/xcl-mac](https://github.com/utkarshxdev/xcl-mac) |
| **BetterXen** | Xbox Series | Independent modular layer (Rust ARM64 + C++20 PE32+ · Non-VIctory) | **22.0%** | First frame & input (Apple M5 32 GB · Independent layer) | [MacosPorters/betterxen](https://github.com/MacosPorters/betterxen) |

## PC Ceiling Reference (PortWatch Live)

| Project | Score | GPU / Performance | Status |
| :--- | :---: | :--- | :--- |
| **Belobug** | **91.3%** | AMD RX 9070 XT 16 GB · 22 FPS avg | GitHub 404 (cause unknown) · Mirror live |
| **VIctory-NVIDIA** | **90.0%** | NVIDIA · 20 FPS avg | GitHub Public |
| **CGBJ** | **89.6%** | NVIDIA 16 GB VRAM · 25 FPS avg | No public code / GitHub 404 |
| **NotNozy** | **87.1%** | AMD · 16 FPS avg | No public code · Rumble |

## PS5 Dump Watch & Native Tools

- **PS5 Private PC Builds** (PS5 Dump · Private PC, 40.0%): Tracked via @malexc_ai (28 Nov): private PS5 PC builds surged past Shadowdog's Nov 26 0.21 FPS cutscene. death4two demonstrated 15 FPS open-water boat gameplay (water, reflections, minimap; RTX 5090, FG status unconfirmed) and 14–23 FPS cutscenes; qualk hit 2.7–4.6 FPS on RX 9060 XT Linux RADV (11.1 GB VRAM, >11,000 shaders); TakeThree published a BC-250-only KytyPS5 fork. Still zero Apple Silicon build.
- **KytyPS5** (PS5 Dump Watch, 12.0%): KytyPS5 official build 61db2f8 tested against PS5 Title ID PPSA38500 (v01.002.001, FW 12.00) on Windows hits a shader resource tracking error (#2604); maintainers still reject VI compatibility issues. Private PC/Linux PS5 forks report 12.4–15 FPS on RTX 5090 (death4two) and 4.6 FPS on RX 9060 XT (qualk), with zero Apple Silicon Metal milestones.
- **Metaspero** (PS5 Mac ARM64 Watch, Tool): Native ARM64 macOS fork of KytyPS5 replacing Rosetta 2 with integrated FEXCore and MoltenVK (v0.2.0, Nov 26). Does not boot PPSA38500 yet and remains gated by MoltenVK mesh-shader support, but watched as the primary Rosetta-free Apple Silicon PS5 path.
- **6stars** (Tool · Unscored, Tool): Independent native Swift + Metal viewer that renders extracted map geometry, vegetation and weather natively on Apple Silicon. Useful for format inspection, not a console runtime.
