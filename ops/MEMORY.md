# MetalWatch-VI editorial memory

## Core Editorial & Policy Rules

- **Name and scope.** MetalWatch-VI is an independent English-language Apple Silicon compatibility tracker for VI / Leonida Xbox Series X|S and PS5 builds. Use neutral technical terminology in branding and metadata.
- **Strict Anti-DMCA policy.** Publish text metadata, public benchmark observations, and hardware analysis only. Zero game files, binaries, shaders, keys, screenshots, videos, repacks, or download links in data, UI, issue submissions, or editorial output. Monitor configured mirrors via metadata APIs only.
- **Exact PortWatch VI scoring rubric (enforced in `scripts/build.py`).**
  - *0–50% Pre-Playable Ladder:* Groundwork (`0–10`, weighted: Loader/libs `2.0`, Shader translation `2.8`, Graphics layer `3.2`, Proven on another game `2.0`), Exe runs (`10`), First frame (`20`), Main menu (`30`), In the world (`40`), Playable (`50` = player controls a character in the world).
  - *50–100% Post-Playable (only once `playable: true`):* `50.0 + 17.5 * story + 12.5 * rendering + 10.0 * min(fps_avg / 30.0, 1.0) + 10.0 * stability` (rounded to 1 decimal place; Native FPS only — never inflate with Frame Generation).
- **Track priority & private-fork integration.**
  - *Native Metal (`Zero Wine · Direct to Metal / ARM64`):* `LakshanSivakumar/Native-Victory-macOS`, `arnaldocarpi Native Port` (`Private / Unlisted`), `daeken/XSXEmu`, `ranveersoni98/Xenora`.
  - *Fast Track (`Rosetta 2 + CrossOver Wine + D3DMetal 4.0b3`):* `pragyaangaur/VIctory-macOS`, `halfwave50 Fork` (`Private / Unlisted`), `64bitmango/VIctory-macOS`, `paveledits/ScarlettMac`, `Solarthis M5 Fork` (`Private / Unlisted`), `utkarshxdev/xcl-mac`, `aykhanium/MacBox`.
  - Integrate private/unlisted Apple Silicon forks directly into their track with a `Private / Unlisted` badge and link downstream forks inside `builds_on_this` on parent cards.
- **Auto-synced PC Ceiling Top 4 & Private-Fork Keyword Watch.**
  - `data/pc_refs.json` tracks the live PortWatch Top 4 overall PC builds (mixing public + private builds >50%). `scripts/radar.py` atomically auto-syncs `data/pc_refs.json` and `portwatch_synced_utc` in `data/meta.json` whenever `tracker.json` succeeds.
  - Upstream PC repos (`Marvisak/VIctory`, `avatarmanz/VIctory-7900XTX`, `xcl-dev/xcl`) and `codec-d/cool_fox` are monitored separately via `UPSTREAM_WATCH_REPOS` / `KNOWN_404_MIRRORS` in `scripts/radar.py`.
  - `data/private_watch.json` tracks `apple_silicon_private`, `ps5_private`, and `pc_private_notable` keywords; `scripts/radar.py` emits a `## Private Fork Signals` section in `briefing_ia.md`.
- **Hardware readiness baseline.** Observed world heap is ~17–18 GB: 16 GB unified RAM is an extreme breaking limit (Series S only), 24 GB is the practical testing floor, and 32–48+ GB is comfortable. M3/M4+ is the architecture cutoff for hardware Ray Tracing and Mesh Shaders; Wave64 console shaders require cross-half semantics on 32-lane Apple GPUs.

## Locked Design & Technical Workflow (Updated 2026-11-27)

- **Visual design LOCKED.** `#0a0a10` dark PortWatch-style UI in `scripts/build.py` (with light toggle, `docs/assets/miami-night.jpg`, Inter + JetBrains Mono, hero zoom-out, scroll-animated progress bars, non-overlapping avatar pins with SVG connectors, sparkline, ticker, collapsible card footers, hardware matrix, and `#scoring` methodology). **Do not redesign or restyle** unless explicitly requested.
- **Hosting & build.** Python 3.9+ stdlib (`scripts/build.py`) builds `docs/index.html`, `docs/style.css`, `docs/app.js`, and `README.md` for GitHub Pages (`https://metalwatch-vi.github.io/`).
- **Workflow & tooling.**
  - External architect/editor chat prepares editorial instructions; local **Antigravity (Hydrogen Low)** executes repository maintenance, incremental hash-cached translations, and verification. Full owner cheat sheet: `ops/WORKFLOW.md`.
  - `~/Desktop/Radar_MetalWatch.command` auto-detects if the macOS clipboard starts with `# MetalWatch-VI Manual Radar Capture` (from Firefox Violentmonkey Clipper) and saves it automatically into `ops/inbox.md`, prompts for GitHub window hours (default `6h`), runs `scripts/radar.py --discover` + `scripts/build.py`, and copies `briefing_ia.md` to clipboard via `pbcopy`.
  - `scripts/radar.py` prepends `ops/PROMPT_EDITOR.md` + `ops/MEMORY.md` inside `briefing_ia.md`, polls GitHub API (ETag 304 + bot-filtered issue/PR comments + core Mac `/forks` + `fork:true` discovery), PortWatch `tracker.json` (public + private Top 4 auto-sync + Mac/PS5 leads), `git.gtahub.st` (mirror fallback + catalog discovery), `data/private_watch.json`, and `ops/inbox.md`.
  - **Firefox Violentmonkey Clipper v1.3.0** (`tools/metalwatch-clipper.user.js`) provides `Capturar esta página`, `Copiar cesta`, `Vaciar`, and `Abrir las 4 fuentes en pestañas` across `@malexc_ai`, `@4lwayz_`, `r/macgaming/new/`, and `r/FitGirlRepack/top/?t=day` (with vote-sorted `/top/` scroll scan, AutoModerator/GIF filtering, strict `r/macgaming` matching, anti-meme filtering on `r/FitGirlRepack`, and anti-DMCA link scrubbing — needed because Reddit shut down public RSS/unauthenticated JSON feeds on 13 Nov 2026).
- **Zero-waste 5-language i18n (`EN`, `ES`, `FR`, `DE`, `PT`).**
  - All primary `data/*.json` files remain pure clean English.
  - Static UI chrome is stored in `data/i18n/ui.json`. Dynamic strings across `projects.json`, `pc_refs.json`, `ps5_tools.json`, `changelog.json`, and `hardware.json` are cached in `data/i18n/content.json` keyed by `sha256(en_text.strip())[:12]`.
  - `scripts/build.py` strips unused stale hashes from the embedded `window.METALWATCH_DATA.i18n` HTML payload (keeping full offline `file://` support without runtime `fetch()`), while preserving historical hashes in `data/i18n/content.json`.
  - Browser auto-detects language from `localStorage('mw-lang')` -> `navigator.languages`/`navigator.language` -> `'en'` fallback.
  - **Low-token rule:** Daily runs use `python3 scripts/build.py --i18n-missing` to detect only new/edited English strings and patch only those hashes into `data/i18n/content.json` — never re-translate unchanged strings.
