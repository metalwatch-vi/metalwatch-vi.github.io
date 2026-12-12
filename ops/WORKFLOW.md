# Flujo Diario de MetalWatch-VI (Guía Rápida < 15 min)

Checklist operativo diario para mantener **MetalWatch-VI** actualizado sin desperdiciar tokens ni tiempo.

---

## 1. Recolección manual en Firefox (Violentmonkey Clipper v1.2.2)
1. Abre Firefox con **Violentmonkey** y `tools/metalwatch-clipper.user.js` (`v1.2.2`) activo.
2. Da un repaso rápido a las 4 fuentes comunitarias:
   - `x.com/malexc_ai` y `x.com/4lwayz_`
   - `reddit.com/r/macgaming/new/`
   - `reddit.com/r/FitGirlRepack/top/?t=day` *(solo texto técnico/benchmarks; nunca enlaces DMCA)*
3. Cuando veas un dato útil sobre Apple Silicon, PS5 o forks privados:
   - Haz clic en **Clip to MetalWatch** en el panel flotante (`Clipper`).
   - El script deduplica y filtra automáticamente enlaces prohibidos (`.pkg`, `.exe`, `magnet:`, descargas).
4. Al terminar de revisar las pestañas, abre el panel del Clipper y pulsa **`Copy Markdown`** (o **`Save`** si quieres guardar respaldo en `Downloads/`) y pégalo al final de **`ops/inbox.md`**. Pulsa **`Clear`** en el panel para dejar la cola limpia.

---

## 2. Radar automático desde el Escritorio
1. Haz doble clic en **`~/Desktop/Radar_MetalWatch.command`**.
2. El lanzador ejecuta `python3 scripts/radar.py`, que:
   - Consulta GitHub API (con caché ETag 304 + comentarios de issues/PRs y `builds_on_this`).
   - Sincroniza automáticamente el **PC Ceiling Top 4** de PortWatch (`data/pc_refs.json` y `portwatch_synced_utc`).
   - Vigila `git.gtahub.st`, `data/private_watch.json` y lee tu `ops/inbox.md`.
   - Genera **`briefing_ia.md`** y **`radar_latest.md`** en la raíz del repo.
3. Si `radar.py` detecta un nuevo Top 4 de PC, verifica en Terminal que no haya ningún error rojo antes de pasar al paso 3.

---

## 3. Chat Editor / Arquitecto -> Antigravity (Hydrogen Medium)
1. Pega el contenido de **`briefing_ia.md`** junto con **`ops/PROMPT_EDITOR.md`** en el chat Editor externo.
2. El chat Editor te devolverá:
   - Un resumen en español con los cambios verificados.
   - Un bloque de instrucciones exactas para **Antigravity (modelo Hydrogen Medium)** con:
     - Cambios en `data/*.json` (siempre en **inglés limpio**).
     - Nuevo archivo de auditoría `ops/runs/YYYY-MM-DD_HHMM.md` + limpieza de `ops/inbox.md`.
     - Bloque listo para pegar en `data/i18n/content.json` **solo** para los textos en inglés nuevos o editados (`es`, `fr`, `de`, `pt` con su hash `sha256[:12]`).
3. Pega ese bloque en **Antigravity (Hydrogen Medium)** y deja que ejecute y valide:
   - `python3 scripts/build.py --i18n-missing` *(debe devolver 0 faltantes)*
   - `python3 scripts/build.py` *(debe mostrar `i18n coverage: 100%`)*
   - `python3 -m py_compile scripts/build.py scripts/radar.py`
4. Abre `docs/index.html` localmente (incluso vía `file://`), revisa el selector de idiomas (`EN/ES/FR/DE/PT`) y, cuando estés conforme, haz **commit + push** manual a `main`.

---

## 4. Solución rápida de problemas
- **Rate limit de GitHub (HTTP 403/429):** configura `export GITHUB_TOKEN="tu_token"` en `~/.zshrc` o espera al reinicio horario; `scripts/radar.py` respeta el caché ETag en `~/.metalwatch_cache.json`.
- **El Clipper no aparece o duplica líneas:** confirma en Violentmonkey que la versión instalada es **`1.2.2`** (reinstala desde `tools/metalwatch-clipper.user.js`) y usa **`Clear`** tras pegar en `ops/inbox.md`.
- **Faltan traducciones tras editar `data/*.json`:** ejecuta `python3 scripts/build.py --i18n-missing` para listar únicamente los hashes nuevos y genera solo esas entradas en `data/i18n/content.json` (no re-traduzcas todo el archivo).
- **PC Top 4 no se actualiza o marca fallo de seguridad:** `radar.py` bloquea la escritura si todas las puntuaciones son `100.0%` o si falla el fetch; vuelve a ejecutar `Radar_MetalWatch.command` o revisa PortWatch manualmente.

## Automated 5-Language SSG, SEO & IndexNow
- `python3 scripts/build.py` outputs pre-rendered HTML for `/`, `/es/`, `/fr/`, `/de/`, `/pt/`, plus `docs/404.html`, `docs/sitemap.xml`, `docs/feed.xml`, `docs/llms.txt`, `docs/robots.txt`, and `docs/<indexnow_key>.txt`.
- `.github/workflows/indexnow.yml` automatically submits all 5 URLs to IndexNow (Bing, Copilot, DuckDuckGo) after every successful GitHub Pages `page_build` — nothing to run manually after `git push`.
- Keep `ops/MEMORY.md` under 100 lines; Neon writes English data edits only and Antigravity (`Hydrogen Medium`) translates missing i18n keys incrementally.

---

## 5. Weekly 2-Phase Watchlist Sweep, Deep-Dive Gate & Priority Tracking
- **Weekly 2-Phase Watchlist Sweep:**
  - *Phase 1 (Metadata & Triage):* Run a lightweight `gh api` `LIVE/404/451` + last-3-commits check across unpromoted watchlist repos in `ops/MEMORY.md` to prune dead, redirected, or duplicate clutter.
  - *Phase 2 (Targeted Reads):* Inspect ONLY the 2-5 repos with real unique commits, and apply the **Leader-Gap Gate** (confirm top leaders `srt54558`, `WinMac`, `BareMetalVI`, `larp-macos` have not already solved or outgrown the fix) before queueing anything into `ops/playbook_queue.md`.
- **Deep-Dive Gate Trigger Checklist:** Before drafting any Antigravity update, run one consolidated read-only `zsh`/`gh` check (own GitHub notifications/open issues + full PR/issue/commit payloads) whenever a radar delta surfaces:
  1. Truncated Playbook leads (UMA/residency, compiler traps, runtime CPU/GPU wins).
  2. Score or milestone candidates.
  3. Newly discovered high-signal repos.
  4. `> 1h` elapsed since the radar dump.
- **Priority Tracking (`@1kristijan` / `srt54558/macbox-gdk`) & Reddit `/top/` Capture:**
  - `scripts/radar.py` v2.9.1 dynamically discovers and watches all non-default branches of `srt54558/macbox-gdk` via `DYNAMIC_BRANCH_WATCH_REPOS` (ETag 304 cached).
  - `tools/metalwatch-clipper.user.js` v3.2.0 includes `@1kristijan` in Core X search (`CORE_RADAR_URLS[3]`) and uses a direct 100-post `top.json` fast-path on Reddit `/top/` listings before falling back to DOM scroll.
