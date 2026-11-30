# MetalWatch-VI editorial memory

> **Anti-Snowball Policy (<100 lines):** Keep ONLY durable editorial rules, mirror/404 provenance, unpromoted watchlist leads, and locked workflow specs. **Never duplicate** project scores, commit SHAs, or summaries that already live in `data/projects.json` or `Published Snapshot`. Remove a watchlist item the moment it is promoted into `data/projects.json`.

## Core Editorial & Policy Rules

- **Scope & Strict Anti-DMCA:** Independent Apple Silicon (M1–M6) & PS5 compatibility tracker for VI / Leonida builds (`Xbox Series 1.0.2.1`, `PS5 PPSA38500`). Text metadata, public benchmarks, and hardware specs only. Zero game files, binaries, shaders, keys, screenshots, videos, repacks, or download links anywhere in `data/`, `docs/`, `README.md`, or `ops/`.
- **PortWatch VI Scoring Rubric (enforced in `scripts/build.py`):**
  - *0–50% Pre-Playable:* Groundwork `0–10` (Loader `2.0`, Shader `2.8`, Graphics `3.2`, Proven on another game `2.0`), Exe runs `10`, First frame `20`, Main menu `30`, In the world `40`, Playable `50`.
  - *50–100% Post-Playable (`playable: true`):* `50.0 + 17.5*story + 12.5*rendering + 10.0*min(fps_avg/30.0, 1.0) + 10.0*stability` (1 decimal; Native FPS only — never inflate with Frame Generation).
- **Tracks, Badges & Lineage:** Priority track is `Native Metal` (Zero Wine · Direct Metal / ARM64); `Fast Track` covers Rosetta 2 + Wine + D3DMetal plus `Hybrid · Wine + Direct Metal (No D3DMetal)` (`pill_hybrid`). Integrate private/unlisted Mac forks directly into their track with `Private / Unlisted` + `Self-reported` badges and link downstream forks under `builds_on_this`.
- **Hardware Baseline:** Observed Wine world heap ~17–18 GB (`16 GB` = extreme Series S limit; select Native Metal ports fit ~12.3 GB), `24 GB` = practical Series S testing floor, `32–48+ GB` = Series S/X headroom. `M3/M4/M5+` = cutoff for hardware RT + Mesh Shaders; Apple GPUs are 32-lane SIMD (`Wave32`) vs. console RDNA2 `Wave64`.

## Provenance, 404 Mirrors & Active Unpromoted Watchlist

- **Known GitHub 404 -> Live Read-Only Mirrors (`git.gtahub.st`, 0 DMCA notices in `github/dmca`):** `Belobug/VIctory-Belobug-AMD`, `avatarmanz/VIctory-7900XTX`, `codec-d/cool_fox`. (`FulGerNet/macca-cl`, `Scarlet-Noble/victory-mac`, `OP-lite` returned HTTP 404, cause unknown.)
- **Repo Status Notes:** `LakshanSivakumar/Native-Victory-macOS` moved active dev to private `leonida-native-macos` due to PR saturation (not DMCA; public repo remains open for PRs). `froziiik/Native-Victory-macOS` (16 GB fork of `AnastasisKon`) also moved private (`4abefa0`). `KytyPS5` officially rejects VI status tickets; Windows/Vulkan reports (`#2600/#2604`) reach init/logo only, zero macOS/MoltenVK VI milestone yet. `r/macgaming` moderators remove VI Mac progress posts — treat Clipper captures as secondary signals behind GitHub Issues/PRs.
- **Unpromoted Mac Watchlist Leads:**
  - `BareMetalVI/BareMetalVI` (added to `EXTRA_MAC_WATCH` — verify whether public release of Issue `#2` `BareMetal` or separate project).
  - `utkarshxdev/xcl-mac` open PR `#4` (*eLGatoRDV*, unmerged: watchdog/kernel-panic/GPU-hang/DirectStorage fixes on M5 Pro 24 GB Series S).
  - Active feature branches (`EXTRA_MAC_BRANCH_WATCH`): `ottco-dev/VIctory-macOS-halfwave50@cherrypicker-ottco-native` (native Metal compute lists), `2vv22mchg6-star/VIctory-macOS@metal/m4-d3d12` + `LeonMarzollDev/VIctory-macOS@fix/d3d12-from-gta-runs` (custom D3D12-on-Metal `d3d12.dll` `#221/#835` clearing menus into world load headless on M5 Pro).
  - R&D & unverified private claims: `jussisma/VIctory-Metal` (Cycle 39, consent crossing not yet reproducible), `AnastasisKon/Native-Victory-macOS`, `maxime-dlabai` (M3 Ultra 8.1 FPS claim `#15`), `u/WeekendOk3063`/`@sudomota` (M5 64 GB), `u/sssynk`, `u/ironxvison666`, `Project Leonardo`.
- **Ecosystem Tools & PC Context (Non-Scored):** `dazacode/vilauncher` (`v2.0.x`, macOS/Win/Linux launcher + community benchmarks + DualSense), `spk-c/ViceHex` (PS5-to-Xbox save converter), `FijshH/Veyra-macOS` & `omerdikyol/MacFrameGen` (capture-card FG), `reditec/SparkIV` (RPF9/PS5 shader explorer), `Swordpdf/ps5-mvfg` (jailbroken PS5 payload). PC ceiling auto-syncs Top 4 from PortWatch `tracker.json` to `data/pc_refs.json`; PC hardware DXR 1.1 RT PRs open in `VIctory-NVIDIA #3706` and `foxhound #40` (`foxhound v0.8.2` author pausing; `Whiplash` first public Windows build).
- **Community Citations:** `@malexc_ai` X threads (`2026-11-28`, `2026-11-30`) and `Ahmet-Dedeler/awesome-gta6-reverse-engineering` PR `#36`.

## Locked Design, Automation & Low-Token Workflow

- **Visual Design LOCKED:** `#0a0a10` dark PortWatch UI (light toggle, `miami-night` hero, Inter + JetBrains Mono, 2-bar avatar pins, sparkline, ticker, visibility filter, `#mac-tests` M1–M6 table, hardware matrix, `#scoring`, compact `<details>` `#faq`). Do not redesign unless explicitly requested.
- **Zero-Waste Role Split (Token Hygiene):**
  - **External Editor (Neon):** Writes **clean English ONLY** (`data/*.json` edits + concise Spanish owner summary + single indivisible instruction block without nested triple backticks). Never outputs 4-language translation walls.
  - **Local Executor — Antigravity (`Hydrogen Medium`):** Applies edits, runs `python3 scripts/build.py --i18n-missing`, translates **ONLY newly missing** hashes/UI keys (`es`, `fr`, `de`, `pt`) into `data/i18n/content.json` / `ui.json`, runs `build.py` + `py_compile`, and leaves Git commit/push to the owner.
- **Automated 5-Language SSG, SEO & IndexNow (`scripts/build.py` + `.github/workflows/indexnow.yml`):**
  - `build.py` (Python 3.9+ stdlib, offline `file://` safe) generates full pre-rendered HTML across 5 localized routes (`docs/index.html`, `docs/{es,fr,de,pt}/index.html`) with reciprocal `hreflang`/`canonical`, slim per-language `window.METALWATCH_DATA`, quad JSON-LD `@graph` (`WebSite`/`WebPage`, `ItemList`, `Dataset`, `FAQPage`), dynamic `{n}` benchmark hero chip, WebP hero (when present; `.jpg` kept for OG/Twitter), `docs/404.html`, `docs/robots.txt`, `docs/sitemap.xml`, `docs/feed.xml` (Atom 1.0), `docs/llms.txt`, `docs/latest.txt`, `docs/api/v1/latest.json`, `docs/badges/*.svg`, `docs/.nojekyll`, `docs/<indexnow_key>.txt`, deep-linked `README.md`, and `.github/ISSUE_TEMPLATE/private_fork.yml`.
  - `.github/workflows/indexnow.yml` automatically verifies `<indexnow_key>.txt` and pings IndexNow (Bing, Copilot, DuckDuckGo) after every successful GitHub Pages `page_build` — zero manual steps needed after `git push`.
- **Radar Tooling:** `~/Desktop/Radar_MetalWatch.command` ingests Firefox Violentmonkey Clipper v1.6.0 captures into `ops/inbox.md`, runs `scripts/radar.py v2.3 --discover` (compact PC/tool/groundwork/KytyPS5 & inbox noise filtering) (<=4 `OR`s per GitHub search query to avoid HTTP 422, ETag 304, PortWatch Top 4 auto-sync, `git.gtahub.st` fallback, `github/dmca` watch) + `scripts/build.py`, and copies `briefing_ia.md` to clipboard.
