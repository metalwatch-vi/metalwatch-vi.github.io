(function () {

  function localHref(href) {
    if (location.protocol !== 'file:' || /^(?:[a-z][a-z0-9+.-]*:|\/|#|\?)/i.test(href)) return href;
    return href.replace(/^([^?#]*\/)(?=[?#]|$)/, '$1index.html');
  }
  if (location.protocol === 'file:') {
    document.querySelectorAll('a[href]').forEach(a => {
      const href = a.getAttribute('href');
      const path = localHref(href);
      if (path !== href) a.setAttribute('href', path);
    });
  }

  function toggleNote(e) {
    const btn = e.target.closest('.mt-note-btn');
    const note = btn ? (btn.previousElementSibling && btn.previousElementSibling.classList.contains('mt-note-txt') ? btn.previousElementSibling : null) : e.target.closest('.mt-note-txt');
    if (!note) return;
    if (e.type === 'keydown') {
      if (btn) return;
      if (e.key !== 'Enter' && e.key !== ' ') return;
      e.preventDefault();
      if (e.repeat) return;
    }
    const expanded = note.classList.toggle('is-expanded');
    note.setAttribute('aria-expanded', String(expanded));
    const sibBtn = btn || (note.nextElementSibling && note.nextElementSibling.classList.contains('mt-note-btn') ? note.nextElementSibling : null);
    if (sibBtn) {
      sibBtn.setAttribute('aria-expanded', String(expanded));
      sibBtn.textContent = expanded ? (sibBtn.dataset.less || 'Hide note -') : (sibBtn.dataset.more || 'Show note +');
    }
  }
  document.addEventListener('click', toggleNote);
  document.addEventListener('keydown', toggleNote);

  const DATA = window.METALWATCH_DATA;

  // 2-layer i18n: static UI keys live in DATA.i18n.ui; dynamic data strings are hash-cached
  // in data/i18n/content.json on disk and indexed here by English source text for instant
  // synchronous file:// switching with zero extra token cost on unchanged strings.
  const SUPPORTED_LANGS = ['en', 'es', 'fr', 'de', 'pt'];
  const LANG_LABELS = {
    en: 'English',
    es: 'Español',
    fr: 'Français',
    de: 'Deutsch',
    pt: 'Português',
  };
  const I18N_UI = (DATA.i18n && DATA.i18n.ui) || {};
  const I18N_CONTENT_BY_EN = {};
  if (DATA.i18n && DATA.i18n.content) {
    Object.keys(DATA.i18n.content).forEach((h) => {
      const entry = DATA.i18n.content[h];
      if (entry && entry.en) I18N_CONTENT_BY_EN[String(entry.en).trim()] = entry;
    });
  }

  const PAGE_LANG = (DATA && DATA.page_lang && SUPPORTED_LANGS.includes(DATA.page_lang))
    ? DATA.page_lang
    : 'en';
  let activeLang = PAGE_LANG;
  let barsRevealedOnce = true;
  const cardExpandedState = {};

  function t(key) {
    const pack = I18N_UI[activeLang] || I18N_UI.en || {};
    if (Object.prototype.hasOwnProperty.call(pack, key)) return pack[key];
    const enPack = I18N_UI.en || {};
    return Object.prototype.hasOwnProperty.call(enPack, key) ? enPack[key] : key;
  }

  function tr(enText) {
    if (enText == null) return '';
    const trimmed = String(enText).trim();
    if (!trimmed || activeLang === 'en') return String(enText);
    const entry = I18N_CONTENT_BY_EN[trimmed];
    return (entry && entry[activeLang]) ? entry[activeLang] : String(enText);
  }

  function verKey(ver) {
    const v = String(ver || '').toLowerCase();
    if (v.includes('verified')) return 'ver_verified';
    if (v.includes('provisional')) return 'ver_provisional';
    if (v.includes('self')) return 'ver_self';
    if (v.includes('documented')) return 'ver_documented';
    if (v.includes('groundwork')) return 'ver_groundwork';
    return '';
  }

  function trHwCell(val) {
    const s = String(val || '').trim();
    if (s === 'Yes') return t('yes');
    if (s === 'No') return t('no');
    if (s === 'Yes (Gen 3)') return t('yes_gen3');
    if (s === 'Yes + PSSR') return t('yes_pssr');
    if (s === 'Enhanced') return t('enhanced');
    if (s === 'Geometry Eng.') return t('geom_eng');
    return s;
  }

  function mwTrack(name, props) {
    try {
      if (window.umami && typeof window.umami.track === 'function') {
        if (props) window.umami.track(name, props);
        else window.umami.track(name);
      }
    } catch (_) {}
  }

  // Theme toggle (Dark default like PortWatch live)
  const root = document.documentElement;
  let savedTheme = 'dark';
  try { savedTheme = localStorage.getItem('mw-theme') || 'dark'; } catch (_) {}
  if (savedTheme === 'light') root.setAttribute('data-theme', 'light');
  const themeBtn = document.getElementById('theme-toggle');
  function syncThemeBtn() {
    const isLight = root.getAttribute('data-theme') === 'light';
    themeBtn.title = isLight ? t('theme_to_dark') : t('theme_to_light');
    themeBtn.textContent = isLight ? '☀' : '☾';
  }
  syncThemeBtn();
  themeBtn.addEventListener('click', () => {
    const next = root.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
    if (next === 'light') root.setAttribute('data-theme', 'light');
    else root.removeAttribute('data-theme');
    try { localStorage.setItem('mw-theme', next); } catch (_) {}
    syncThemeBtn();
  });

  // Relative updated time
  function updateAge() {
    const dt = new Date(DATA.meta.last_updated_utc);
    const diffSec = Math.max(0, Math.floor((Date.now() - dt.getTime()) / 1000));
    let txt;
    if (diffSec < 60) txt = t('time_s_ago').replace('{n}', diffSec);
    else if (diffSec < 3600) txt = t('time_m_ago').replace('{n}', Math.floor(diffSec / 60));
    else if (diffSec < 172800) txt = t('time_h_ago').replace('{n}', Math.floor(diffSec / 3600));
    else txt = t('time_d_ago').replace('{n}', Math.floor(diffSec / 86400));
    const el = document.getElementById('updated-rel');
    if (el) {
      el.textContent = `${t('updated_prefix')} ${txt}`;
      el.title = `UTC: ${DATA.meta.last_updated_utc} | Local: ${dt.toLocaleString()}`;
    }
  }
  updateAge();
  setInterval(updateAge, 30000);

  // Live elapsed timer since executable release (guarded when Hero timer is removed)
  const releaseTs = new Date(DATA.meta.dump_released_utc).getTime();
  function pad(n) { return String(n).padStart(2, '0'); }
  function tickCountdown() {
    const dEl = document.getElementById('cd-d');
    if (!dEl) return;
    const s = Math.max(0, Math.floor((Date.now() - releaseTs) / 1000));
    dEl.textContent = pad(Math.floor(s / 86400));
    const hEl = document.getElementById('cd-h');
    const mEl = document.getElementById('cd-m');
    const sEl = document.getElementById('cd-s');
    if (hEl) hEl.textContent = pad(Math.floor((s % 86400) / 3600));
    if (mEl) mEl.textContent = pad(Math.floor((s % 3600) / 60));
    if (sEl) sEl.textContent = pad(s % 60);
  }
  if (document.getElementById('cd-d')) {
    tickCountdown();
    setInterval(tickCountdown, 1000);
  }

  // Scroll-triggered progress bar animation (starts at 0% on initial reveal, preserves visible
  // widths when DOM re-renders on language switch/filter so bars never snap back to 0%).
  let barObserver = null;
  if ('IntersectionObserver' in window) {
    barObserver = new IntersectionObserver((entries) => {
      entries.forEach(entry => {
        if (!entry.isIntersecting) return;
        const el = entry.target;
        if (el.dataset.width) el.style.width = el.dataset.width;
        barsRevealedOnce = true;
        barObserver.unobserve(el);
      });
    }, { threshold: 0.08, rootMargin: '0px 0px -16px 0px' });
  }
  function observeBars(scope, immediate) {
    const els = (scope || document).querySelectorAll('[data-width]');
    els.forEach(el => {
      if (immediate || !barObserver) {
        el.style.width = el.dataset.width;
      } else {
        barObserver.observe(el);
      }
    });
  }
  window.addEventListener('beforeprint', () => {
    document.querySelectorAll('[data-width]').forEach(el => { el.style.width = el.dataset.width; });
  });
  observeBars(document, false);

  function esc(val) {
    return String(val == null ? '' : val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }
  function escBold(val) {
    return esc(val)
      .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
      .replace(/`([^`]+)`/g, '<code class="inline-code">$1</code>');
  }

  function nvMetalEmblemHtml() {
    // Custom inline Metal-prism + NV SVG replaces blank white GitHub profile avatars cleanly
    return `<span class="av-emblem" aria-hidden="true"><svg viewBox="0 0 46 46" fill="none"><polygon points="23,4 40,14 23,24 6,14" fill="rgba(255,255,255,0.14)" stroke="rgba(255,255,255,0.34)" stroke-width="1"/><polygon points="6,14 23,24 23,42 6,32" fill="rgba(10,10,16,0.28)" stroke="rgba(255,255,255,0.20)" stroke-width="1"/><polygon points="40,14 40,32 23,42 23,24" fill="rgba(255,255,255,0.06)" stroke="rgba(255,255,255,0.22)" stroke-width="1"/><text x="23" y="28.5" text-anchor="middle" fill="#ffffff" font-family="JetBrains Mono, monospace" font-size="14.5" font-weight="800" letter-spacing="-0.5">NV</text></svg></span>`;
  }

  function avatarHtml(initials, repo, isPrivate, useGithubAvatar) {
    if (useGithubAvatar === false && initials === 'NV') {
      return nvMetalEmblemHtml();
    }
    const allowGh = useGithubAvatar !== false;
    const ghOwner = (allowGh && !isPrivate && repo && repo.includes('/') && !repo.includes(' '))
      ? repo.split('/')[0]
      : '';
    const avImg = ghOwner
      ? `<img class="av-img" src="https://github.com/${esc(ghOwner)}.png?size=96" alt="" role="presentation" loading="lazy" onerror="this.remove()">`
      : '';
    return `<span class="av-txt">${esc(initials)}</span>${avImg}`;
  }

  // Visibility filter (Active default / Open-Source / Private / Archived / All) & sorting
  let activeVis = 'active';
  let activeSort = 'mw';
  let showAllPorts = false;
  const TRACK_PREVIEW_CAP = { fast_track: 5, native: 3 };

  function gradeTone(grade) {
    const g = String(grade || 'D');
    if (g.startsWith('S') || g.startsWith('A')) return 'grade-a';
    if (g.startsWith('B')) return 'grade-b';
    if (g.startsWith('C')) return 'grade-c';
    return 'grade-d';
  }

  function actCls(actKey) {
    if (actKey === 'act_very_active') return 'act-very-active';
    if (actKey === 'act_active') return 'act-active';
    if (actKey === 'act_quiet') return 'act-quiet';
    return '';
  }

  function shortStackPill(p) {
    if (p.pill_override === 'pill_arm64') return `<span class="pill arm64">${esc(t('stack_pure_arm64'))}</span>`;
    if (p.pill_override === 'pill_hybrid') return `<span class="pill hybrid">${esc(t('stack_hybrid_metal'))}</span>`;
    if (p.track === 'native') return `<span class="pill native">${esc(t('stack_native_metal'))}</span>`;
    return `<span class="pill fast">${esc(t('stack_d3dmetal'))}</span>`;
  }

  function renderCards(track, mountId, immediateBars) {
    const mount = document.getElementById(mountId);
    if (!mount) return;
    let items = DATA.projects.filter(p => p.track === track);
    if (activeVis === 'active') items = items.filter(p => !p.archived);
    else if (activeVis === 'public') items = items.filter(p => !p.is_private && !p.archived);
    else if (activeVis === 'private') items = items.filter(p => Boolean(p.is_private) && !p.archived);
    else if (activeVis === 'archived') items = items.filter(p => Boolean(p.archived));
    items.sort((a, b) => {
      if (activeSort === 'name') return a.name.localeCompare(b.name);
      if (activeSort === 'score') return (Number(a.archived) - Number(b.archived)) || (b.score - a.score);
      return (Number(a.archived) - Number(b.archived))
        || (Number(b.mw_score || 0) - Number(a.mw_score || 0))
        || (b.score - a.score);
    });

    if (!items.length) {
      mount.innerHTML = `<div class="race-card"><p class="rc-summary" style="margin:0">${esc(t('no_projects'))}</p></div>`;
      return;
    }

    const projectsById = {};
    DATA.projects.forEach(pr => { if (pr && pr.id) projectsById[pr.id] = pr; });
    const cap = (!showAllPorts && activeVis === 'active') ? (TRACK_PREVIEW_CAP[track] || 5) : 9999;

    mount.innerHTML = items.map((p, idx) => {
      const hiddenCls = idx >= cap ? ' is-extra-hidden' : '';
      const verClass = p.verification === 'Verified' ? 'verified' : 'warn';
      const vk = verKey(p.verification);
      const verLabel = vk ? t(vk) : p.verification;
      const stackPill = p.archived
        ? `<span class="pill archived">${esc(t('pill_archived'))}</span>`
        : shortStackPill(p);
      const hub = DATA.port_hubs[p.id];
      const pref = PAGE_LANG === 'en' ? '' : '../';
      const hubBtn = hub
        ? `<a class="rc-btn" href="${localHref(pref + 'ports/' + hub + '/')}">${esc(t('btn_deep_hub'))}</a>`
        : '';
      const mirrorBtn = p.mirror_url
        ? `<a class="rc-btn" href="${esc(p.mirror_url)}" target="_blank" rel="noopener noreferrer">${esc(t('pill_mirror'))}</a>`
        : '';
      const extLabel = p.is_private ? t('btn_thread') : t('btn_github');
      const mwScore = Number(p.mw_score != null ? p.mw_score : p.score);
      const mwGrade = p.mw_grade || 'C';
      const actKey = p.activity_key || 'act_dormant';
      const actLabel = t(actKey);
      const peakFps = Number(p.peak_fps || 0);
      const fpsPct = Math.max(0, Math.min(100, (peakFps / 60.0) * 100.0));
      const isUnver = p.verification !== 'Verified';
      const bd = p.mw_breakdown || {};
      const penVal = Number(bd.penalty || 0);

      let parityTxt = `PortWatch Parity: ${Number(p.score).toFixed(1)}% (${tr(p.milestone)})`;
      const sc = p.scoring || {};
      if (sc.playable) {
        const story = Math.max(0, Math.min(1, Number(sc.story || 0)));
        const rendering = Math.max(0, Math.min(1, Number(sc.rendering || 0)));
        const fpsAvg = Math.max(0, Number(sc.fps_avg || 0));
        const stability = Math.max(0, Math.min(1, Number(sc.stability || 0)));
        const verRaw = String(p.verification || '');
        const isSrCap = !p.archived && verRaw === 'Self-reported';
        const sPts = 17.5 * story;
        const rPts = 12.5 * rendering;
        const pPts = isSrCap ? 0.0 : 10.0 * Math.min(fpsAvg / 30.0, 1.0);
        const stPts = 10.0 * stability;
        const total = Math.round((50.0 + sPts + rPts + pPts + stPts) * 10) / 10;
        const perfPart = isSrCap ? '0.0 FPS (unverified)' : `${pPts.toFixed(2)} Perf (${Number(fpsAvg.toPrecision(12))}/30 FPS)`;
        parityTxt = `PortWatch Parity: ${total.toFixed(1)}% (50.0 Base + ${sPts.toFixed(2)} Story + ${rPts.toFixed(2)} Render + ${perfPart} + ${stPts.toFixed(2)} Stability)`;
      }

      const pillarRows = [
        [t('mw_p1_short'), Number(bd.perf || 0), 24],
        [t('mw_p2_short'), Number(bd.visuals || 0), 14],
        [t('mw_p3_short'), Number(bd.stability || 0), 12],
        [t('mw_p4_short'), Number(bd.breadth || 0), 10],
        [t('mw_p5_short'), Number(bd.arch || 0), 6],
        [t('mw_p6_short'), Number(bd.accessibility || 0), 4],
      ];
      const mwBarsHtml = pillarRows.map(([lbl, val, maxv]) => {
        const pct = Math.max(0, Math.min(100, (val / maxv) * 100));
        return `<div class="rc-mw-pill"><div class="rc-mw-pill-top"><span>${esc(lbl)}</span><strong>${val.toFixed(1)}/${maxv}</strong></div><div class="rc-mw-bar-track"><div class="rc-mw-bar-fill" style="width:${pct.toFixed(0)}%"></div></div></div>`;
      }).join('');
      const penBarHtml = penVal < 0
        ? `<div class="rc-mw-pill is-pen"><div class="rc-mw-pill-top"><span>${esc(t('mw_penalty_lbl'))}</span><strong>${penVal.toFixed(1)}</strong></div><div class="rc-mw-bar-track"><div class="rc-mw-bar-fill is-pen" style="width:${Math.min(100, (Math.abs(penVal) / 4) * 100).toFixed(0)}%"></div></div></div>`
        : '';
      const mwGridHtml = `<div class="rc-drawer-sec"><div class="rc-drawer-head">${esc(t('drawer_breakdown_head'))}</div><div class="rc-mw-grid">${mwBarsHtml}${penBarHtml}</div><div class="rc-parity-foot">${esc(parityTxt)}</div></div>`;

      const headroom = Math.max(0, Math.round((100 - mwScore) * 10) / 10);
      const climbList = Array.isArray(p.climb_tips) ? p.climb_tips : [];
      const climbHtml = climbList.length
        ? `<div class="rc-climb-box"><div class="rc-climb-head">${esc(t('drawer_climb_head').replace('{pts}', headroom.toFixed(1)))}</div><ul class="rc-climb-list">${climbList.map(tip => `<li><span>${esc(tip)}</span></li>`).join('')}</ul></div>`
        : '';

      const worksCompact = (Array.isArray(p.works_compact) && p.works_compact.length)
        ? p.works_compact
        : (p.works || []).slice(0, 3).map(w => tr(w));
      const worksUlHtml = worksCompact.length
        ? `<ul class="wb-list works">${worksCompact.map(w => `<li>${esc(w)}</li>`).join('')}</ul>`
        : `<p class="rc-summary" style="margin:0;font-size:0.8rem">${esc(tr(p.milestone))}</p>`;

      const actBlockers = Array.isArray(p.active_blockers) ? p.active_blockers : [];
      let blockersUlHtml = '';
      if (actBlockers.length) {
        blockersUlHtml = `<ul class="rc-blocker-list">${actBlockers.map(b => {
          const isMaj = b.severity === 'major_regression' || b.severity === 'disqualifying';
          const sevBadge = isMaj ? `<span class="rc-blocker-sev">${esc(b.severity.replace('_', ' '))}</span>` : '';
          const linkHtml = b.source_url && b.source_label
            ? `<a class="rc-blocker-link" href="${esc(b.source_url)}" target="_blank" rel="noopener noreferrer">${esc(b.source_label)} ↗</a>`
            : '';
          return `<li class="rc-blocker-item${isMaj ? ' sev-major' : ''}">${sevBadge}${esc(b.summary)}${linkHtml}</li>`;
        }).join('')}</ul>`;
      } else if (Array.isArray(p.blocking) && p.blocking.length) {
        blockersUlHtml = `<ul class="wb-list blocking">${p.blocking.slice(0, 3).map(b => `<li>${esc(tr(b))}</li>`).join('')}</ul>`;
      } else {
        blockersUlHtml = `<p class="rc-summary" style="margin:0;font-size:0.8rem">${esc(t('drawer_no_blockers'))}</p>`;
      }

      const histHref = hub ? localHref(pref + 'ports/' + hub + '/') : esc(p.url);
      const histAttrs = hub ? '' : ' target="_blank" rel="noopener noreferrer"';
      const detailsLbl = t('card_tech_details').replace('{score}', Number(p.score).toFixed(1));

      return `
      <article class="race-card${p.archived ? ' is-archived' : ''}${hiddenCls}" id="proj-${esc(p.id)}">
        <div class="rc-v2-top">
          <div class="rc-v2-left">
            <div class="rc-rank">${idx + 1}</div>
            <div class="rc-avatar" style="--accent:${esc(p.accent)}">${avatarHtml(p.initials, p.repo, p.is_private, p.use_github_avatar)}</div>
            <div style="min-width:0">
              <h3 class="rc-name">${esc(p.name)}</h3>
              <a class="rc-repo" href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">${esc(p.repo)}</a>
            </div>
          </div>
          <div class="rc-v2-right">
            <div class="mw-score-badge" title="MW-Score v2.0 (0-100)">
              <span class="mw-score-num rc-mw-score">${mwScore.toFixed(1)}</span>
              <span class="mw-grade-pill ${gradeTone(mwGrade)}">${esc(t('mw_grade_prefix'))} ${esc(mwGrade)}</span>
            </div>
            <span class="act-badge ${actCls(actKey)}"><i></i>${esc(actLabel)}</span>
          </div>
        </div>
        <div class="rc-v2-meta">
          <div class="pill-row">
            <span class="pill ${verClass}">${esc(verLabel)}</span>
            ${stackPill}
          </div>
          <div class="rc-spec-strip">
            <span class="rc-spec-item">${esc(t('spec_base_16g'))}: <strong>${esc(p.base_fps_label || t('spec_untested'))}</strong></span>
            <span class="rc-spec-item">${esc(t('spec_pro_max'))}: <strong>${esc(p.high_fps_label || t('spec_unverified'))}</strong></span>
            <span class="rc-spec-item">${esc(t('spec_min_ram'))}: <strong>${esc(p.ram_floor || '24 GB+')}</strong></span>
          </div>
          <div class="fps60-wrap" title="Verified native FPS on 0 to 60 scale (30 FPS tick at midpoint)">
            <div class="fps60-track">
              <div class="fps60-fill${isUnver ? ' is-unver' : ''}" style="width:${fpsPct.toFixed(1)}%"></div>
              <span class="fps60-tick30" aria-hidden="true"></span>
            </div>
            <span class="fps60-lbl">${isUnver ? esc(t('spec_unverified')) : (peakFps > 0 ? peakFps.toFixed(0) + '/60' : '0/60')}</span>
          </div>
        </div>
        <p class="rc-short">${esc(tr(p.summary_short || p.summary))}</p>
        <div class="rc-v2-actions">
          ${hubBtn}
          ${mirrorBtn}
          <a class="rc-btn" href="${esc(p.url)}" target="_blank" rel="noopener noreferrer" data-umami-event="project-outbound" data-umami-event-project="${esc(p.id)}">${esc(extLabel)}</a>
          <button class="rc-btn rc-badge-btn" type="button" data-badge-id="${esc(p.id)}" data-umami-event="badge-copy" data-umami-event-project="${esc(p.id)}">${esc(t('btn_badge'))}</button>
        </div>
        <details class="rc-tech-details" name="port-card">
          <summary class="rc-tech-summary"><span>${esc(detailsLbl)}</span><span class="rc-tech-chev" aria-hidden="true">+</span></summary>
          <div class="rc-tech-body">
            ${mwGridHtml}
            ${climbHtml}
            <div class="rc-status-grid">
              <div class="rc-drawer-sec"><div class="rc-drawer-head">${esc(t('drawer_highlights_head'))}</div>${worksUlHtml}</div>
              <div class="rc-drawer-sec"><div class="rc-drawer-head">${esc(t('drawer_blockers_head'))}</div>${blockersUlHtml}</div>
            </div>
            <div class="rc-drawer-foot">
              <span>${esc(p.stats_line || p.repo)} · ${esc(t('reviewed'))} ${esc(p.reviewed_date || '2026-12-21')}</span>
              <a class="rc-btn" href="${histHref}"${histAttrs}>${esc(t('drawer_full_history'))}</a>
            </div>
          </div>
        </details>
      </article>`;
    }).join('');
    observeBars(mount, true);
  }

  function copyTextClip(text, btn, idleLabel) {
    const done = () => {
      btn.textContent = t('btn_copied');
      btn.classList.add('is-copied');
      setTimeout(() => { btn.textContent = idleLabel; btn.classList.remove('is-copied'); }, 1800);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(() => {
        const ta = document.createElement('textarea');
        ta.value = text; document.body.appendChild(ta); ta.select();
        try { document.execCommand('copy'); } catch (_) {}
        ta.remove(); done();
      });
    } else {
      const ta = document.createElement('textarea');
      ta.value = text; document.body.appendChild(ta); ta.select();
      try { document.execCommand('copy'); } catch (_) {}
      ta.remove(); done();
    }
  }

  // Event delegation for collapsible details toggles & 1-click README SVG badge copy
  ['native-list', 'fast-list'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    el.addEventListener('click', (e) => {
      const bBtn = e.target.closest('.rc-badge-btn');
      if (bBtn) {
        const pid = bBtn.dataset.badgeId;
        if (!pid) return;
        const rootUrl = String((DATA.meta && DATA.meta.site_url) || 'https://metalwatch-vi.github.io/').replace(/\/+$/, '');
        const md = `[![MetalWatch VI](${rootUrl}/badges/${pid}.svg)](${rootUrl}/#proj-${pid})`;
        copyTextClip(md, bBtn, t('btn_badge'));
        return;
      }
      const btn = e.target.closest('.rc-toggle-btn');
      if (!btn) return;
      const card = btn.closest('.race-card');
      const details = card && card.querySelector('.rc-details');
      if (!details) return;
      const collapsed = details.classList.toggle('is-collapsed');
      const pid = card.id && card.id.startsWith('proj-') ? card.id.slice(5) : '';
      if (pid) cardExpandedState[pid] = !collapsed;
      btn.setAttribute('aria-expanded', String(!collapsed));
      btn.textContent = collapsed ? t('btn_details') : t('btn_hide_details');
    });
  });

  function renderAllTracks(immediateBars) {
    renderCards('native', 'native-list', immediateBars);
    renderCards('fast_track', 'fast-list', immediateBars);
  }

  const showAllPortsBtn = document.getElementById('show-all-ports-btn');
  function syncShowAllBtn() {
    if (!showAllPortsBtn) return;
    const totalN = (DATA.projects || []).length;
    showAllPortsBtn.textContent = showAllPorts
      ? t('ports_show_leaders')
      : t('ports_show_all').replace('{n}', String(totalN));
    showAllPortsBtn.setAttribute('aria-expanded', String(showAllPorts));
  }
  if (showAllPortsBtn) {
    showAllPortsBtn.addEventListener('click', () => {
      showAllPorts = !showAllPorts;
      activeVis = showAllPorts ? 'all' : 'active';
      document.querySelectorAll('[data-vis-filter]').forEach(b => {
        b.classList.toggle('active', b.dataset.visFilter === activeVis);
      });
      renderAllTracks(true);
      syncShowAllBtn();
    });
  }

  function setVisFilter(nextVis) {
    activeVis = nextVis;
    showAllPorts = true;
    document.querySelectorAll('[data-vis-filter]').forEach(b => {
      b.classList.toggle('active', b.dataset.visFilter === activeVis);
    });
    renderAllTracks(true);
    syncShowAllBtn();
  }
  document.querySelectorAll('[data-vis-filter]').forEach(btn => {
    btn.addEventListener('click', () => setVisFilter(btn.dataset.visFilter));
  });

  function openTargetInDetails(targetId) {
    if (!targetId) return;
    if (targetId.startsWith('proj-')) {
      const pid = targetId.slice(5);
      const proj = (DATA.projects || []).find(item => item.id === pid);
      if (proj) {
        let el = document.getElementById(targetId);
        if (!el || el.classList.contains('is-extra-hidden') || el.classList.contains('is-filtered-out') || proj.archived) {
          showAllPorts = true;
          if (proj.archived && activeVis !== 'all' && activeVis !== 'archived') {
            activeVis = 'all';
            document.querySelectorAll('[data-vis-filter]').forEach(b => b.classList.toggle('active', b.dataset.visFilter === activeVis));
          }
          renderAllTracks(true);
          syncShowAllBtn();
          el = document.getElementById(targetId);
        }
        if (el) {
          const det = el.querySelector('details.rc-tech-details');
          if (det) det.open = true;
          el.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      }
      return;
    }
    const el = document.getElementById(targetId);
    if (!el) return;
    let cur = el;
    while (cur && cur !== document.body) {
      if (cur.tagName === 'DETAILS') cur.open = true;
      cur = cur.parentElement;
    }
    const innerFold = el.querySelector && el.querySelector(':scope > details.sec-fold');
    if (innerFold) innerFold.open = true;
    el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function revealHashTarget() {
    const h = window.location && window.location.hash;
    if (!h || h.length < 2) return;
    openTargetInDetails(h.slice(1));
  }
  window.addEventListener('hashchange', revealHashTarget);
  document.addEventListener('click', (e) => {
    const a = e.target.closest('a[href^="#"]');
    if (!a) return;
    const href = a.getAttribute('href') || '';
    if (href.length > 1) {
      const tid = href.slice(1);
      if (tid.startsWith('proj-') || ['hardware', 'pc-ceiling', 'ps5-watch', 'scoring', 'changelog-details'].includes(tid)) {
        openTargetInDetails(tid);
      }
    }
  });
  revealHashTarget();
  const sortSelectEl = document.getElementById('sort-select');
  if (sortSelectEl) {
    sortSelectEl.addEventListener('change', (e) => {
      activeSort = e.target.value;
      renderAllTracks(true);
    });
  }

  // Dynamic Overall header / Ticker / PC Ceiling / PS5 Watch renderers for instant i18n switch
  function renderOverallDynamic() {
    const nativeList = DATA.projects.filter(p => p.track === 'native' && !p.archived);
    const fastList = DATA.projects.filter(p => p.track === 'fast_track' && !p.archived);
    const nativeAll = nativeList.length ? nativeList : DATA.projects.filter(p => p.track === 'native');
    const fastAll = fastList.length ? fastList : DATA.projects.filter(p => p.track === 'fast_track');
    const mwSort = (a, b) => (Number(b.mw_score || 0) - Number(a.mw_score || 0)) || (b.score - a.score);
    const nativeMwBest = nativeAll.slice().sort(mwSort)[0];
    const fastMwBest = fastAll.slice().sort(mwSort)[0];
    const nativePwBest = nativeAll.slice().sort((a, b) => b.score - a.score)[0];
    const fastPwBest = fastAll.slice().sort((a, b) => b.score - a.score)[0];

    const leaderEl = document.getElementById('leader-line');
    if (leaderEl && fastMwBest && nativeMwBest) {
      const fFps = Number(fastMwBest.peak_fps || 0) > 0 ? ` · ${Number(fastMwBest.peak_fps).toFixed(1)} FPS` : '';
      const nFps = Number(nativeMwBest.peak_fps || 0) > 0 ? ` · ${Number(nativeMwBest.peak_fps).toFixed(1)} FPS` : '';
      leaderEl.innerHTML = `${esc(t('leader_fast'))}: <strong>${esc(fastMwBest.name)}</strong> (${Number(fastMwBest.mw_score || 0).toFixed(1)}/100 · ${esc(t('mw_grade_prefix'))} ${esc(fastMwBest.mw_grade || 'C')}${fFps}) · ${esc(t('leader_native'))}: <strong>${esc(nativeMwBest.name)}</strong> (${Number(nativeMwBest.mw_score || 0).toFixed(1)}/100 · ${esc(t('mw_grade_prefix'))} ${esc(nativeMwBest.mw_grade || 'C')}${nFps}).`;
    }

    const sparkFast = document.getElementById('spark-fast-lbl');
    if (sparkFast && fastPwBest) sparkFast.textContent = `${t('spark_fast')} (${fastPwBest.score.toFixed(1)}%)`;
    const sparkNat = document.getElementById('spark-native-lbl');
    if (sparkNat && nativePwBest) sparkNat.textContent = `${t('spark_native')} (${nativePwBest.score.toFixed(1)}%)`;

    const pcSub = document.getElementById('pc-sub');
    if (pcSub) {
      const syncUtc = DATA.meta.portwatch_synced_utc || DATA.meta.last_updated_utc;
      pcSub.textContent = `${t('pc_sub_prefix')} (${syncUtc}) ${t('pc_sub_suffix')}`;
    }
  }

  function renderTicker() {
    const mount = document.getElementById('ticker-scroll');
    if (!mount) return;
    mount.innerHTML = (DATA.changelog || []).map(c =>
      `<div class="ticker-item"><span class="ticker-dot"></span><div class="ticker-text"><span class="ticker-date">${esc(c.date)}</span>${esc(tr(c.text))}</div></div>`
    ).join('');
  }

  function renderPcCards() {
    const mount = document.getElementById('pc-grid');
    if (!mount) return;
    mount.innerHTML = (DATA.pc_refs || []).map(r => {
      const isPriv = String(r.milestone || '').toLowerCase().includes('private');
      return `<article class="mini-card">
        <div class="mini-top">
          <div class="mini-id">
            <div class="mini-av">${avatarHtml(r.initials, r.repo, isPriv)}</div>
            <div>
              <h3 class="mini-name">${esc(r.name)}</h3>
              <a class="mini-sub" href="${esc(r.url)}" target="_blank" rel="noopener noreferrer">${esc(r.repo)}</a>
            </div>
          </div>
          <div>
            <div class="mini-pct">${Number(r.score).toFixed(1)}%</div>
            <div class="mini-ms">${esc(tr(r.milestone))}</div>
          </div>
        </div>
        <div class="pill-row" style="margin:0">
          <span class="pill fast">${esc(r.gpu)}</span>
          <span class="pill verified">${esc(r.fps)}</span>
          <span class="pill">${esc(tr(r.status))}</span>
        </div>
        <p class="mini-desc">${esc(tr(r.summary))}</p>
      </article>`;
    }).join('');
  }

  function renderPs5Cards() {
    const mount = document.getElementById('ps5-grid');
    if (!mount) return;
    mount.innerHTML = (DATA.ps5_tools || []).map(item => {
      const isPriv = String(item.badge || '').toLowerCase().includes('private');
      const pctTxt = item.score != null ? `${Number(item.score).toFixed(1)}%` : t('tool_label');
      return `<article class="mini-card">
        <div class="mini-top">
          <div class="mini-id">
            <div class="mini-av">${avatarHtml(item.initials, item.repo, isPriv)}</div>
            <div>
              <h3 class="mini-name">${esc(item.name)}</h3>
              <a class="mini-sub" href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">${esc(item.repo)}</a>
            </div>
          </div>
          <div>
            <div class="mini-pct">${esc(pctTxt)}</div>
            <div class="mini-ms">${esc(tr(item.milestone))}</div>
          </div>
        </div>
        <div class="pill-row" style="margin:0">
          <span class="pill ps5">${esc(tr(item.badge))}</span>
          <span class="pill">${esc(tr(item.stack))}</span>
        </div>
        <p class="mini-desc">${esc(tr(item.summary))}</p>
      </article>`;
    }).join('');
  }

  // Curated Tested-on-Mac (M1-M6) filter + sort + top-8 collapsible preview
  let mtFamily = 'all';
  let mtRamTier = 'all';
  let mtTrack = 'all';
  let mtQuery = '';
  let mtSortKey = 'default';
  let mtSortDir = -1;
  let mtExpanded = false;
  const MT_PREVIEW_LIMIT = 8;

  const ramBuckets = {"16": [8, 18], "24": [20, 28], "32": [30, 40], "48": [48, null]};
  function matchesRamBucket(gb, tier) {
    if (tier === 'all') return true;
    const bounds = ramBuckets[tier];
    return !!bounds && gb >= bounds[0] && (bounds[1] === null || gb <= bounds[1]);
  }

  function isRegression(run) {
    return run.is_regression === true || /regression/i.test(run.scene || '') || /regression/i.test(run.fps_label || '');
  }

  function compareRuns(a, b) {
    return Number(b.status === 'Verified') - Number(a.status === 'Verified')
      || Number(isRegression(a)) - Number(isRegression(b))
      || Number(b.fps_sort || 0) - Number(a.fps_sort || 0)
      || String(b.date || '').localeCompare(String(a.date || ''));
  }

  function compareRunsTableDefault(a, b) {
    const aVer = (a.verification || a.status) === 'Verified' ? 1 : 0;
    const bVer = (b.verification || b.status) === 'Verified' ? 1 : 0;
    return (bVer - aVer)
      || (Number(isRegression(a)) - Number(isRegression(b)))
      || String(b.tested_at || b.date || '').localeCompare(String(a.tested_at || a.date || ''))
      || (Number(b.fps_sort || 0) - Number(a.fps_sort || 0));
  }

  function matchingMacTests() {
    return (DATA.mac_tests || []).filter(r => {
      const gb = Number(r.ram_gb || 0);
      return (mtFamily === 'all' || r.family === mtFamily) && matchesRamBucket(gb, mtRamTier);
    });
  }

  function renderMacTests() {
    const tbody = document.getElementById('mt-tbody');
    const moreWrap = document.getElementById('mt-more-wrap');
    const moreBtn = document.getElementById('mt-more-btn');
    if (!tbody) return;
    let rows = matchingMacTests();
    if (mtTrack !== 'all') rows = rows.filter(r => mtTrack === 'fast_track' ? (r.track === 'fast_track' || r.track === 'hybrid') : r.track === mtTrack);
    if (mtQuery) {
      rows = rows.filter(r => ((r.mac || '') + ' ' + (r.project || '') + ' ' + (r.profile || '') + ' ' + (r.fps_label || '') + ' ' + (r.notes || '') + ' ' + (r.status || '') + ' ' + (r.source_label || '')).toLowerCase().includes(mtQuery));
    }
    if (mtSortKey !== 'default') {
      rows.sort((a, b) => (Number(a[mtSortKey] || 0) - Number(b[mtSortKey] || 0)) * mtSortDir);
    } else {
      rows.sort(compareRunsTableDefault);
    }
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;padding:22px;color:var(--text-3)">${esc(t('mt_empty'))}</td></tr>`;
      if (moreWrap) moreWrap.style.display = 'none';
      return;
    }
    const totalRows = rows.length;
    const needsCollapse = totalRows > MT_PREVIEW_LIMIT;
    const showAll = mtExpanded || Boolean(mtQuery);
    const shownRows = (needsCollapse && !showAll) ? rows.slice(0, MT_PREVIEW_LIMIT) : rows;
    const moreNoteLbl = t('mt_show_note');
    const lessNoteLbl = t('mt_hide_note');

    tbody.innerHTML = shownRows.map(r => {
      const stackPill = r.track === 'native'
        ? `<span class="pill native mt-pill">${esc(t('mt_stack_native'))}</span>`
        : (r.track === 'hybrid'
          ? `<span class="pill hybrid mt-pill">${esc(t('mt_stack_hybrid'))}</span>`
          : `<span class="pill fast mt-pill">${esc(t('mt_stack_fast'))}</span>`);
      const isVer = r.status === 'Verified';
      const statusPill = isVer
        ? `<span class="pill verified mt-pill">${esc(t('ver_verified'))}</span>`
        : `<span class="pill warn mt-pill">${esc(t('ver_self'))}</span>`;
      return `
      <tr>
        <td class="hw-chip-name">${esc(r.mac)}</td>
        <td class="num-cell">${Number(r.ram_gb)} GB</td>
        <td class="mt-proj">${esc(r.project)}</td>
        <td>${stackPill}</td>
        <td class="mt-fps"><div>${esc(tr(r.fps_label))}</div><div class="mt-prof">${esc(r.profile)}</div></td>
        <td>${statusPill}</td>
        <td class="mt-notes"><div class="mt-note-txt" role="button" tabindex="0" aria-expanded="false" title="${esc(t('mt_note_toggle'))}">${esc(tr(r.notes))}</div><button type="button" class="mt-note-btn" aria-expanded="false" data-more="${esc(moreNoteLbl)}" data-less="${esc(lessNoteLbl)}">${esc(moreNoteLbl)}</button></td>
        <td><a class="mt-src" href="${esc(r.source_url)}" target="_blank" rel="noopener noreferrer">${esc(r.source_label)} ↗</a></td>
      </tr>`;
    }).join('');

    if (moreWrap && moreBtn) {
      if (needsCollapse && !mtQuery) {
        moreWrap.style.display = 'block';
        const tmpl = mtExpanded ? t('mt_show_less') : t('mt_show_all');
        moreBtn.textContent = tmpl.replace('{n}', String(totalRows)).replace('{k}', String(MT_PREVIEW_LIMIT));
      } else {
        moreWrap.style.display = 'none';
      }
    }
  }

  const mtSearchEl = document.getElementById('mt-search');
  if (mtSearchEl) {
    mtSearchEl.addEventListener('input', () => {
      mtQuery = (mtSearchEl.value || '').trim().toLowerCase();
      renderMacTests();
    });
  }

  const mtMoreBtnEl = document.getElementById('mt-more-btn');
  if (mtMoreBtnEl) {
    mtMoreBtnEl.addEventListener('click', () => {
      mtExpanded = !mtExpanded;
      renderMacTests();
    });
  }

  const mcRamEl = document.getElementById('mc-ram');
  const mcHintEl = document.getElementById('mc-hint');
  const mcVerdictRowEl = document.getElementById('mc-verdict-row');
  const mcVerdictEl = document.getElementById('mc-verdict');
  const mcCopyEl = document.getElementById('mc-copy');
  const mcHubLinkEl = document.getElementById('mc-hub-link');
  const mcJumpEl = document.getElementById('mc-jump-tests');

  function syncCheckerButtons() {
    document.querySelectorAll('[data-mt-family]').forEach(b => {
      const on = b.dataset.mtFamily === mtFamily;
      b.classList.toggle('active', on);
      if (b.classList.contains('mc-pill-btn')) b.setAttribute('aria-pressed', String(on));
    });
    document.querySelectorAll('[data-mc-ram]').forEach(b => {
      const on = b.dataset.mcRam === mtRamTier;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', String(on));
    });
  }

  function updateMacChecker(pushUrl) {
    if (!mcVerdictEl) return;
    const chip = mtFamily;
    const ram = mtRamTier;
    if (mcRamEl && mcRamEl.value !== ram) mcRamEl.value = ram;
    syncCheckerButtons();

    const matchTests = matchingMacTests().sort(compareRuns);
    if (mcJumpEl) {
      const cnt = matchTests.length;
      mcJumpEl.textContent = (chip === 'all' && ram === 'all')
        ? t('mc_jump_all').replace('{n}', String(cnt))
        : t('mc_jump_matching').replace('{n}', String(cnt));
    }

    if (chip === 'all' && ram === 'all') {
      if (mcHintEl) {
        mcHintEl.textContent = t('mc_default');
        mcHintEl.style.display = '';
      }
      if (mcVerdictRowEl) mcVerdictRowEl.style.display = 'none';
      mcVerdictEl.textContent = '';
    } else {
      if (mcHintEl) mcHintEl.style.display = 'none';
      if (mcVerdictRowEl) mcVerdictRowEl.style.display = 'flex';
      const bits = [];
      if (chip === 'm1' && ram === '24') bits.push(t('mc_m1_ram'));
      else if (ram !== 'all') bits.push(t('mc_v_' + ram));
      if (chip !== 'all') {
        const gk = (chip === 'm1' || chip === 'm2') ? 'mc_gpu_old' : 'mc_gpu_new';
        bits.push(t(gk).replace('{chip}', chip.toUpperCase()));
      }
      const verified = matchTests.filter(r => r.status === 'Verified');
      const usable = verified.filter(r => !isRegression(r));
      const bestRun = usable[0];
      const eligible = new Set(DATA.eligible_projects);
      const byId = new Map(DATA.projects.map(p => [p.id, p]));
      const recs = [];
      for (const run of usable) {
        const project = byId.get(run.project_id);
        if (!project || !eligible.has(project.id) || recs.includes(project)) continue;
        recs.push(project);
        if (recs.length === 2) break;
      }
      const pref = PAGE_LANG === 'en' ? '' : '../';
      const link = (path, label, event) =>
        `<a class="mc-rec-link" href="${localHref(pref + path)}" data-umami-event="${event}">${esc(t(label))}</a>`;
      const links = [link('compare/', 'mc_hub_compare', 'mc-compare')];
      if (!bestRun) links.push(link('bench/', 'nav_bench', 'mc-bench'));
      if (ram === '16') links.push(link('16gb/', 'mc_hub_16gb', 'mc-guide-16gb'));
      if (ram === '16' || ['m1', 'm2', 'm3', 'm4', 'm5'].includes(chip)) {
        links.push(link('air-mod/', 'mc_hub_air_mod', 'mc-air-mod'));
      }
      const result = bestRun
        ? `<strong>${esc(t('mc_top_bench'))}</strong> · ${esc(bestRun.project)} · ${esc(bestRun.fps_label)} (${esc(bestRun.mac)} ${Number(bestRun.ram_gb)} GB · ${esc(bestRun.date)})`
        : `<strong>${esc(t(verified.length ? 'mc_regression_only' : 'mc_no_verified'))}</strong>`;
      const recLinks = recs.map(p => `<a class="mc-rec-link" href="#proj-${esc(p.id)}" data-umami-event="mc-rec-proj">${esc(p.name)} · ${Number(p.mw_score != null ? p.mw_score : p.score).toFixed(1)} (${esc(p.mw_grade || '')})</a>`).join('');
      const recBar = recs.length ? `<div class="mc-rec-row"><span class="mc-rec-lbl">${esc(t('mc_rec_label'))}</span>${recLinks}</div>` : '';
      const warning = ram === '16' ? `<strong class="mc-warning">${esc(t('mc_air_warning'))}</strong>` : '';
      mcVerdictEl.innerHTML = `<div>${result}</div>${warning}<div>${esc(bits.join(' '))}</div>${recBar}<div class="mc-rec-row">${links.join('')}</div>`;
    }

    if (mcHubLinkEl) {
      const pref = PAGE_LANG === 'en' ? '' : '../';
      if (['m1', 'm2', 'm3', 'm4', 'm5', 'm6'].includes(chip)) {
        mcHubLinkEl.href = localHref(pref + chip + '/');
        mcHubLinkEl.textContent = t('mc_hub_cta').replace('{chip}', chip.toUpperCase());
        mcHubLinkEl.style.display = 'inline-flex';
      } else if (chip === 'all' && ram === '16') {
        mcHubLinkEl.href = localHref(pref + '16gb/');
        mcHubLinkEl.textContent = t('mc_hub_16gb');
        mcHubLinkEl.style.display = 'inline-flex';
      } else {
        mcHubLinkEl.style.display = 'none';
      }
    }

    if (pushUrl && window.location && /^https?:$/.test(window.location.protocol) && window.history && window.history.replaceState) {
      const qs = new URLSearchParams();
      if (chip !== 'all') qs.set('chip', chip);
      if (ram !== 'all') qs.set('ram', ram);
      const qStr = qs.toString();
      const nextUrl = window.location.pathname + (qStr ? '?' + qStr : '') + '#mac-checker';
      window.history.replaceState(null, '', nextUrl);
    }
  }

  document.querySelectorAll('[data-mt-family]').forEach(btn => {
    btn.addEventListener('click', () => {
      mtFamily = btn.dataset.mtFamily;
      updateMacChecker(true);
      renderMacTests();
    });
  });

  document.querySelectorAll('[data-mc-ram]').forEach(btn => {
    btn.addEventListener('click', () => {
      mtRamTier = btn.dataset.mcRam;
      updateMacChecker(true);
      renderMacTests();
      if (mtRamTier !== 'all') mwTrack('mac-checker-ram', { ram: mtRamTier });
    });
  });

  if (mcRamEl) {
    mcRamEl.addEventListener('change', () => {
      mtRamTier = mcRamEl.value;
      updateMacChecker(true);
      renderMacTests();
      if (mtRamTier !== 'all') mwTrack('mac-checker-ram', { ram: mtRamTier });
    });
  }
  if (mcCopyEl) {
    mcCopyEl.addEventListener('click', () => {
      const rootUrl = String((DATA.meta && DATA.meta.site_url) || 'https://metalwatch-vi.github.io/').replace(/\/+$/, '');
      const base = PAGE_LANG === 'en' ? rootUrl + '/' : rootUrl + '/' + PAGE_LANG + '/';
      const qs = new URLSearchParams();
      if (mtFamily !== 'all') qs.set('chip', mtFamily);
      if (mtRamTier !== 'all') qs.set('ram', mtRamTier);
      const qStr = qs.toString();
      copyTextClip(base + (qStr ? '?' + qStr : '') + '#mac-checker', mcCopyEl, t('mc_copy'));
    });
  }

  // Hydrate shareable ?chip=m4&ram=16 query parameters on load
  if (typeof window !== 'undefined' && window.location && window.location.search) {
    const sp = new URLSearchParams(window.location.search);
    const qChip = String(sp.get('chip') || '').toLowerCase();
    const qRam = String(sp.get('ram') || '');
    let changed = false;
    if (['m1', 'm2', 'm3', 'm4', 'm5', 'm6'].includes(qChip)) {
      mtFamily = qChip;
      document.querySelectorAll('[data-mt-family]').forEach(b => b.classList.toggle('active', b.dataset.mtFamily === mtFamily));
      changed = true;
    }
    if (['16', '24', '32', '48'].includes(qRam)) {
      mtRamTier = qRam;
      changed = true;
    }
    if (changed) {
      mtExpanded = true;
      updateMacChecker(false);
      renderMacTests();
    }
  }
  document.querySelectorAll('[data-mt-track]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-mt-track]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      mtTrack = btn.dataset.mtTrack;
      renderMacTests();
    });
  });
  document.querySelectorAll('th[data-mt-sort]').forEach(th => {
    th.setAttribute('tabindex', '0');
    th.setAttribute('role', 'button');
    const trigger = () => {
      const key = th.dataset.mtSort;
      if (mtSortKey === key) mtSortDir *= -1;
      else { mtSortKey = key; mtSortDir = -1; }
      document.querySelectorAll('th[data-mt-sort]').forEach(h => h.removeAttribute('aria-sort'));
      th.setAttribute('aria-sort', mtSortDir === -1 ? 'descending' : 'ascending');
      renderMacTests();
    };
    th.addEventListener('click', trigger);
    th.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); trigger(); } });
  });

  // Hardware table filter + sort
  let hwGroup = 'all';
  let hwSortKey = 'default';
  let hwSortDir = -1;

  function renderHardware(immediateBars) {
    const tbody = document.getElementById('hw-tbody');
    if (!tbody) return;
    let rows = DATA.hardware.slice();
    if (hwGroup !== 'all') rows = rows.filter(r => r.group === hwGroup);
    if (hwSortKey !== 'default') {
      rows.sort((a, b) => (a[hwSortKey] - b[hwSortKey]) * hwSortDir);
    }
    const maxTflops = 33.2;
    const maxBw = 1200;
    tbody.innerHTML = rows.map(r => {
      const tfPct = Math.min(100, (r.tflops / maxTflops) * 100);
      const bwPct = Math.min(100, (r.bw / maxBw) * 100);
      return `
      <tr class="${r.group === 'console' ? 'console-row' : ''}">
        <td class="hw-chip-name">${esc(r.name)}</td>
        <td>${esc(r.cpu)} / ${esc(r.gpu)}</td>
        <td class="num-cell">${r.tflops.toFixed(1)} TF<div class="inline-bar"><div class="inline-bar-fill" style="width:${immediateBars ? tfPct.toFixed(1) + '%' : '0%'}" data-width="${tfPct.toFixed(1)}%"></div></div></td>
        <td>${esc(r.ram_note)}</td>
        <td class="num-cell">${r.bw} GB/s<div class="inline-bar"><div class="inline-bar-fill" style="width:${immediateBars ? bwPct.toFixed(1) + '%' : '0%'}" data-width="${bwPct.toFixed(1)}%"></div></div></td>
        <td>${esc(trHwCell(r.hw_rt))} / ${esc(trHwCell(r.mesh))}</td>
        <td class="num-cell">${esc(r.simd)}</td>
        <td>${esc(tr(r.verdict))}</td>
      </tr>`;
    }).join('');
    observeBars(tbody, immediateBars);
  }

  document.querySelectorAll('[data-hw-filter]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-hw-filter]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      hwGroup = btn.dataset.hwFilter;
      renderHardware(true);
    });
  });
  document.querySelectorAll('th[data-sort]').forEach(th => {
    th.setAttribute('tabindex', '0');
    th.setAttribute('role', 'button');
    const trigger = () => {
      const key = th.dataset.sort;
      if (hwSortKey === key) hwSortDir *= -1;
      else { hwSortKey = key; hwSortDir = -1; }
      document.querySelectorAll('th[data-sort]').forEach(h => h.removeAttribute('aria-sort'));
      th.setAttribute('aria-sort', hwSortDir === -1 ? 'descending' : 'ascending');
      renderHardware(true);
    };
    th.addEventListener('click', trigger);
    th.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); trigger(); } });
  });

  // Cursor-following white popover card & leader-pill suppression on overall progress bar pins
  const pinPopover = document.getElementById('pin-popover');
  let popCloseTimer = null;
  function clearPopTimer() {
    if (popCloseTimer) { clearTimeout(popCloseTimer); popCloseTimer = null; }
  }
  function hidePopoverNow() {
    clearPopTimer();
    document.querySelectorAll('.bar-pins.has-hover').forEach(w => w.classList.remove('has-hover'));
    if (!pinPopover) return;
    pinPopover.classList.remove('is-open', 'is-interactive');
    pinPopover.setAttribute('aria-hidden', 'true');
  }
  function scheduleHidePopover(delayMs) {
    clearPopTimer();
    popCloseTimer = setTimeout(hidePopoverNow, delayMs);
  }
  function placePopover(e, anchorEl) {
    if (!pinPopover) return;
    const rect = pinPopover.getBoundingClientRect();
    const w = rect.width || 240;
    const h = rect.height || 58;
    let cx = e && typeof e.clientX === 'number' ? e.clientX + 16 : 0;
    let cy = e && typeof e.clientY === 'number' ? e.clientY + 18 : 0;
    if (!e && anchorEl) {
      const r = anchorEl.getBoundingClientRect();
      cx = r.left + r.width / 2 - w / 2;
      cy = r.bottom + 8;
    }
    const x = Math.max(8, Math.min(cx, window.innerWidth - w - 8));
    const y = Math.max(8, Math.min(cy, window.innerHeight - h - 8));
    pinPopover.style.left = `${x}px`;
    pinPopover.style.top = `${y}px`;
  }
  if (pinPopover) {
    pinPopover.addEventListener('mouseenter', clearPopTimer);
    pinPopover.addEventListener('mouseleave', () => {
      if (pinPopover.classList.contains('is-interactive')) scheduleHidePopover(180);
    });
    pinPopover.addEventListener('click', (e) => {
      const row = e.target.closest('.pop-cluster-row');
      if (!row) return;
      const pid = row.dataset.pid;
      if (pid) {
        const proj = (DATA.projects || []).find(item => item.id === pid);
        if (proj && proj.archived && activeVis !== 'all' && activeVis !== 'archived') {
          setVisFilter('all');
        }
      }
      hidePopoverNow();
    });
  }
  document.addEventListener('click', (e) => {
    if (!pinPopover || !pinPopover.classList.contains('is-open')) return;
    if (pinPopover.contains(e.target) || e.target.closest('.pin-cluster')) return;
    hidePopoverNow();
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') hidePopoverNow();
  });

  const barViewsWrap = document.querySelector('.bar-views-wrap');
  document.querySelectorAll('.bar-mode-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const mode = btn.dataset.barMode || 'full';
      if (barViewsWrap) barViewsWrap.setAttribute('data-active-view', mode);
      document.querySelectorAll('.bar-mode-btn').forEach(b => b.classList.toggle('is-active', b === btn));
      hidePopoverNow();
    });
  });

  function resolvePinCopy(pin) {
    const kind = pin.dataset.pinKind;
    if (kind === 'pc') {
      const pcTop = (DATA.pc_refs || []).slice().sort((a, b) => b.score - a.score)[0];
      if (pcTop) {
        return {
          title: `PC #1: ${pcTop.name} · ${Number(pcTop.score).toFixed(1)}%`,
          sub: `${t('pop_pc_ceiling')} · ${pcTop.name} · ${pcTop.fps} ${pcTop.gpu}`,
        };
      }
    }
    const pid = pin.dataset.pinId;
    if (pid) {
      const p = (DATA.projects || []).find(item => item.id === pid);
      if (p) {
        const mwSc = Number(p.mw_score != null ? p.mw_score : p.score);
        const mwGr = p.mw_grade ? ` · ${t('mw_grade_prefix')} ${p.mw_grade}` : '';
        const fpsNote = Number(p.peak_fps || 0) > 0 ? `${Number(p.peak_fps).toFixed(1)} FPS` : '';
        const trackLbl = p.is_private ? t('pop_private') : (p.track === 'native' ? t('pop_native') : t('pop_fast'));
        const parts = [trackLbl];
        if (fpsNote) parts.push(fpsNote);
        parts.push(`PortWatch ${Number(p.score).toFixed(1)}%`);
        return {
          title: `${p.name} · ${mwSc.toFixed(1)}/100${mwGr}`,
          sub: parts.join(' · '),
        };
      }
    }
    return { title: pin.dataset.popTitle || '', sub: pin.dataset.popSub || '' };
  }
  function openClusterPopover(pin) {
    if (!pinPopover) return;
    clearPopTimer();
    let items = [];
    try { items = JSON.parse(pin.dataset.clusterItems || '[]'); } catch (_) { items = []; }
    if (!items.length) return;
    const rowsHtml = items.map(it => {
      const dotCls = it.ver === 'Verified' ? 'is-ver' : 'is-self';
      const grTxt = it.grade ? ` · ${esc(it.grade)}` : '';
      return `<a class="pop-cluster-row" href="#proj-${esc(it.id)}" data-pid="${esc(it.id)}"><span class="pop-cluster-name"><span class="pop-cluster-dot ${dotCls}"></span><span>${esc(it.name)}</span></span><span class="pop-cluster-score">${Number(it.score).toFixed(1)}${grTxt}</span></a>`;
    }).join('');
    pinPopover.innerHTML = `<div class="pop-cluster-head">${items.length} ${esc(t('bar_cluster_projects') || 'projects')}</div><div class="pop-cluster-list">${rowsHtml}</div>`;
    pinPopover.classList.add('is-open', 'is-interactive');
    pinPopover.setAttribute('aria-hidden', 'false');
    placePopover(null, pin);
  }
  document.querySelectorAll('.bar-pin').forEach(pin => {
    const isCluster = pin.dataset.pinKind === 'cluster';
    pin.addEventListener('click', (e) => {
      if (isCluster) {
        e.preventDefault();
        openClusterPopover(pin);
        return;
      }
      const pid = pin.dataset.pinId;
      if (!pid) return;
      const proj = (DATA.projects || []).find(item => item.id === pid);
      if (proj && proj.archived && activeVis !== 'all' && activeVis !== 'archived') {
        setVisFilter('all');
      }
    });
    const isTouchOnly = () => Boolean(window.matchMedia && window.matchMedia('(hover: none)').matches);
    const showPop = (e) => {
      const wrap = pin.closest('.bar-pins'); if (wrap) wrap.classList.add('has-hover');
      if (isCluster) {
        openClusterPopover(pin);
        return;
      }
      clearPopTimer();
      if (!pinPopover) return;
      pinPopover.classList.remove('is-interactive');
      const copy = resolvePinCopy(pin);
      pinPopover.innerHTML = `<div class="pin-pop-title">${esc(copy.title)}</div><div class="pin-pop-sub">${esc(copy.sub)}</div>`;
      pinPopover.classList.add('is-open');
      pinPopover.setAttribute('aria-hidden', 'false');
      if (e && typeof e.clientX === 'number') placePopover(e, pin);
      else placePopover(null, pin);
    };
    const hidePop = () => {
      if (isCluster) {
        scheduleHidePopover(180);
        return;
      }
      hidePopoverNow();
    };
    pin.addEventListener('mouseenter', (e) => { if (!isTouchOnly()) showPop(e); });
    pin.addEventListener('mousemove', (e) => { if (!isTouchOnly() && !isCluster) placePopover(e, pin); });
    pin.addEventListener('mouseleave', hidePop);
    pin.addEventListener('focus', () => { if (!isTouchOnly()) showPop(null); });
    pin.addEventListener('blur', () => { if (!isCluster) hidePopoverNow(); });
  });

  // Language switcher menu (pre-rendered real <a> links for 5 static localized routes;
  // zero client-side auto-redirect so Googlebot/Bingbot index every hreflang cleanly).
  const langBtn = document.getElementById('lang-btn');
  const langMenu = document.getElementById('lang-menu');

  function closeLangMenu() {
    if (!langMenu || !langBtn) return;
    langMenu.classList.remove('is-open');
    langMenu.setAttribute('aria-hidden', 'true');
    langBtn.setAttribute('aria-expanded', 'false');
  }

  if (langBtn && langMenu) {
    langBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      const willOpen = !langMenu.classList.contains('is-open');
      langMenu.classList.toggle('is-open', willOpen);
      langMenu.setAttribute('aria-hidden', String(!willOpen));
      langBtn.setAttribute('aria-expanded', String(willOpen));
    });
    langMenu.addEventListener('click', (e) => {
      const opt = e.target.closest('[data-lang]');
      if (!opt) return;
      try { localStorage.setItem('mw-lang', opt.dataset.lang); } catch (_) {}
      closeLangMenu();
    });
    document.addEventListener('click', (e) => {
      if (!e.target.closest('.lang-wrap')) closeLangMenu();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') closeLangMenu();
    });
  }
})();
