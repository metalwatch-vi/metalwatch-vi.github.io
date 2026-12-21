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
    const note = e.target.closest('.mt-note-txt');
    if (!note) return;
    if (e.type === 'keydown') {
      if (e.key !== 'Enter' && e.key !== ' ') return;
      e.preventDefault();
      if (e.repeat) return;
    }
    note.setAttribute('aria-expanded', String(note.classList.toggle('is-expanded')));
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

  // Live elapsed timer since executable release
  const releaseTs = new Date(DATA.meta.dump_released_utc).getTime();
  function pad(n) { return String(n).padStart(2, '0'); }
  function tickCountdown() {
    const s = Math.max(0, Math.floor((Date.now() - releaseTs) / 1000));
    const d = Math.floor(s / 86400);
    const h = Math.floor((s % 86400) / 3600);
    const m = Math.floor((s % 3600) / 60);
    const sec = s % 60;
    document.getElementById('cd-d').textContent = pad(d);
    document.getElementById('cd-h').textContent = pad(h);
    document.getElementById('cd-m').textContent = pad(m);
    document.getElementById('cd-s').textContent = pad(sec);
  }
  tickCountdown();
  setInterval(tickCountdown, 1000);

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
  let activeSort = 'score';

  function renderCards(track, mountId, immediateBars) {
    const mount = document.getElementById(mountId);
    if (!mount) return;
    let items = DATA.projects.filter(p => p.track === track);
    if (activeVis === 'active') items = items.filter(p => !p.archived);
    else if (activeVis === 'public') items = items.filter(p => !p.is_private && !p.archived);
    else if (activeVis === 'private') items = items.filter(p => Boolean(p.is_private) && !p.archived);
    else if (activeVis === 'archived') items = items.filter(p => Boolean(p.archived));
    items.sort((a, b) => activeSort === 'name' ? a.name.localeCompare(b.name) : b.score - a.score);

    if (!items.length) {
      mount.innerHTML = `<div class="race-card"><p class="rc-summary" style="margin:0">${esc(t('no_projects'))}</p></div>`;
      return;
    }

    const milestones = [
      t('ms_groundwork'),
      t('ms_exe'),
      t('ms_first_frame'),
      t('ms_main_menu'),
      t('ms_in_world'),
      t('ms_playable'),
    ];
    mount.innerHTML = items.map((p, idx) => {
      const segs = `<div class="seg6-fill" style="width:${immediateBars ? p.score.toFixed(1) + '%' : '0%'}" data-width="${p.score.toFixed(1)}%"></div>
        <div class="master-ticks">
          <span class="master-tick" style="left:10%"></span>
          <span class="master-tick" style="left:20%"></span>
          <span class="master-tick" style="left:30%"></span>
          <span class="master-tick" style="left:40%"></span>
          <span class="master-tick" style="left:50%"></span>
        </div>`;
      const dots = milestones.map((m, i) => {
        const thresh = i === 0 ? 1 : i * 10;
        return `<span class="${p.score >= thresh ? 'on' : ''}"><i></i>${esc(m)}</span>`;
      }).join('');
      const pillCls = p.pill_override === 'pill_arm64'
        ? 'arm64'
        : (p.pill_override === 'pill_hybrid'
          ? 'hybrid'
          : (p.track === 'native' ? 'native' : 'fast'));
      const trackBadge = p.pill_override
        ? `<span class="pill ${pillCls}">${esc(t(p.pill_override))}</span>`
        : (p.track === 'native'
          ? `<span class="pill native">${esc(t('pill_native'))}</span>`
          : `<span class="pill fast">${esc(t('pill_fast'))}</span>`);
      const dumpBadge = p.dump === 'PS5'
        ? `<span class="pill ps5">${esc(t('pill_ps5'))}</span>`
        : `<span class="pill xbox">${esc(t('pill_xbox'))}</span>`;
      const privBadge = p.is_private ? `<span class="pill private">${esc(t('pill_private'))}</span>` : '';
      const archBadge = p.archived ? `<span class="pill archived">${esc(t('pill_archived'))}</span>` : '';
      const verClass = p.verification === 'Verified' ? 'verified' : 'warn';
      const vk = verKey(p.verification);
      const verLabel = vk ? t(vk) : p.verification;
      const hub = DATA.port_hubs[p.id];
      const hubPill = hub
        ? `<a class="pill link" href="${localHref((PAGE_LANG === 'en' ? '' : '../') + 'ports/' + hub + '/')}">${esc(t('pill_port_hub'))}</a>`
        : '';
      const mirrorPill = p.mirror_url ? `<a class="pill link" href="${esc(p.mirror_url)}" target="_blank" rel="noopener">${esc(t('pill_mirror'))}</a>` : '';
      const sm = p.submetrics || {};
      const firstMetricLabel = sm.story ? t('sm_story') : t('sm_progress');
      const firstMetricObj = sm.story || sm.progress || { label: '-', pct: 0 };
      const smHtml = [
        [firstMetricLabel, firstMetricObj],
        [t('sm_rendering'), sm.rendering || { label: '-', pct: 0 }],
        [t('sm_performance'), sm.performance || { label: '-', pct: 0 }],
        [t('sm_stability'), sm.stability || { label: '-', pct: 0 }],
      ].map(([label, obj]) => {
        const pct = Number(obj.pct || 0);
        return `
        <div>
          <div class="sm-head"><span class="sm-name">${esc(label)}</span><span class="sm-val">${esc(tr(obj.label))}</span></div>
          <div class="sm-track"><div class="sm-fill" style="width:${immediateBars ? pct + '%' : '0%'}" data-width="${pct}%"></div></div>
        </div>`;
      }).join('');

      const projectsById = {};
      DATA.projects.forEach(pr => { if (pr && pr.id) projectsById[pr.id] = pr; });
      const buildsHtml = (Array.isArray(p.builds_on_this) && p.builds_on_this.length)
        ? `<div class="builds-box">
            <div class="builds-head">${esc(t('builds_on_this'))}</div>
            ${p.builds_on_this.map(ref => {
              const child = typeof ref === 'string' ? projectsById[ref] : ref;
              if (!child) return '';
              const cVerKey = verKey(child.verification);
              const cVerLabel = cVerKey ? t(cVerKey) : String(child.verification || '');
              const isPriv = Boolean(child.is_private);
              return `<div class="builds-row">
                <span class="builds-name">${esc(child.name)}</span>
                <span class="builds-type ${isPriv ? 'priv' : ''}">${esc(cVerLabel)}</span>
                <span class="builds-ms">${esc(tr(child.milestone))}</span>
                <span class="builds-score">${Number(child.score).toFixed(1)}%</span>
              </div>`;
            }).join('')}
          </div>`
        : '';

      // Top 3 cards per track start expanded; #4+ start collapsed unless user toggled them
      const isExpanded = Object.prototype.hasOwnProperty.call(cardExpandedState, p.id)
        ? cardExpandedState[p.id]
        : (idx < 3);
      const startCollapsed = !isExpanded;
      const extLabel = p.is_private ? t('btn_thread') : t('btn_github');
      let formulaHtml = '';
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
        const tag = verRaw === 'Verified'
          ? '[Verified]'
          : (verRaw === 'Self-reported'
            ? (p.archived ? '[Self-reported · archived]' : '[Self-reported cap <= 58.9%]')
            : `[${verRaw}]`);
        const fpsStr = Number(fpsAvg.toPrecision(12)).toString();
        const perfPart = isSrCap
          ? '0.0 FPS (unverified)'
          : `${pPts.toFixed(2)} Perf (${fpsStr}/30 FPS)`;
        const formulaText = `Score Formula: 50.0 Base + ${sPts.toFixed(2)} Story (${Math.round(story * 100)}%) + ${rPts.toFixed(2)} Render (${Math.round(rendering * 100)}%) + ${perfPart} + ${stPts.toFixed(2)} Stability (${Math.round(stability * 100)}%) = ${total.toFixed(1)}% ${tag}`;
        formulaHtml = `<div class="rc-formula" style="font-family:var(--font-mono);font-size:0.74rem;color:var(--text-3);margin:0 0 10px;padding:7px 10px;border-radius:8px;background:var(--card-2);border:1px solid var(--border)">${esc(formulaText)}</div>`;
      }

      return `
      <article class="race-card${p.archived ? ' is-archived' : ''}" id="proj-${esc(p.id)}">
        <div class="rc-top">
          <div class="rc-left">
            <div class="rc-rank">${idx + 1}</div>
            <div class="rc-avatar" style="--accent:${esc(p.accent)}">${avatarHtml(p.initials, p.repo, p.is_private, p.use_github_avatar)}</div>
            <div>
              <h3 class="rc-name">${esc(p.name)}</h3>
              <a class="rc-repo" href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">${esc(p.repo)}</a>
            </div>
          </div>
          <div class="rc-score-box">
            <div class="rc-score">${p.score.toFixed(1)}<span>%</span></div>
            <div class="rc-milestone">${esc(tr(p.milestone))}</div>
          </div>
        </div>
        <div class="rc-body-indent">
          <div class="pill-row">
            ${trackBadge}
            ${archBadge}
            ${privBadge}
            ${dumpBadge}
            <span class="pill">${esc(p.upstream)}</span>
            <span class="pill ${verClass}">${esc(verLabel)}</span>
            ${mirrorPill}${hubPill}
          </div>
          <p class="rc-summary">${esc(tr(p.summary))}</p>
          ${buildsHtml}
          <div class="seg6-bar">${segs}</div>
          <div class="seg6-dots">${dots}</div>
          <div class="submetrics">${smHtml}</div>
          <div class="rc-details ${startCollapsed ? 'is-collapsed' : ''}">
            ${formulaHtml}
            <div class="wb-grid">
              <div>
                <div class="wb-title">${esc(t('what_works'))}</div>
                <ul class="wb-list works">${(p.works || []).map(w => `<li>${esc(tr(w))}</li>`).join('')}</ul>
              </div>
              <div>
                <div class="wb-title">${esc(t('whats_blocking'))}</div>
                <ul class="wb-list blocking">${(p.blocking || []).map(b => `<li>${esc(tr(b))}</li>`).join('')}</ul>
              </div>
            </div>
          </div>
          <div class="rc-footer">
            <div class="rc-stats-line">${esc(p.stats_line || p.repo)}</div>
            <div class="rc-footer-actions">
              <span class="rc-reviewed">${esc(t('reviewed'))} ${esc(p.reviewed_date || '2026-11-27')}</span>
              <button class="rc-btn rc-toggle-btn" type="button" aria-expanded="${!startCollapsed}">${esc(startCollapsed ? t('btn_details') : t('btn_hide_details'))}</button>
              <button class="rc-btn rc-badge-btn" type="button" data-badge-id="${esc(p.id)}" data-umami-event="badge-copy" data-umami-event-project="${esc(p.id)}">${esc(t('btn_badge'))}</button>
              <a class="rc-btn" href="${esc(p.url)}" target="_blank" rel="noopener noreferrer" data-umami-event="project-outbound" data-umami-event-project="${esc(p.id)}">${esc(extLabel)}</a>
            </div>
          </div>
        </div>
      </article>`;
    }).join('');
    observeBars(mount, immediateBars);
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

  function setVisFilter(nextVis) {
    activeVis = nextVis;
    document.querySelectorAll('[data-vis-filter]').forEach(b => {
      b.classList.toggle('active', b.dataset.visFilter === activeVis);
    });
    renderAllTracks(true);
  }
  document.querySelectorAll('[data-vis-filter]').forEach(btn => {
    btn.addEventListener('click', () => setVisFilter(btn.dataset.visFilter));
  });
  function revealHashTarget() {
    const h = window.location && window.location.hash;
    if (!h || !h.startsWith('#proj-')) return;
    const pid = h.slice(6);
    const proj = (DATA.projects || []).find(item => item.id === pid);
    if (proj && proj.archived && activeVis !== 'all' && activeVis !== 'archived') {
      setVisFilter('all');
      const el = document.getElementById('proj-' + pid);
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }
  window.addEventListener('hashchange', revealHashTarget);
  revealHashTarget();
  document.getElementById('sort-select').addEventListener('change', (e) => {
    activeSort = e.target.value;
    renderAllTracks(true);
  });

  // Dynamic Overall header / Ticker / PC Ceiling / PS5 Watch renderers for instant i18n switch
  function renderOverallDynamic() {
    const nativeList = DATA.projects.filter(p => p.track === 'native');
    const fastList = DATA.projects.filter(p => p.track === 'fast_track');
    const nativeBest = nativeList.slice().sort((a, b) => b.score - a.score)[0];
    const fastBest = fastList.slice().sort((a, b) => b.score - a.score)[0];
    const overall = (fastBest && nativeBest && fastBest.score >= nativeBest.score) ? fastBest : (nativeBest || fastBest);

    const leaderEl = document.getElementById('leader-line');
    if (leaderEl && fastBest && nativeBest) {
      leaderEl.innerHTML = `${esc(t('leader_fast'))}: <strong>${esc(fastBest.name)}</strong> (${fastBest.score.toFixed(1)}% · ${esc(tr(fastBest.milestone))}) · ${esc(t('leader_native'))}: <strong>${esc(nativeBest.name)}</strong> (${nativeBest.score.toFixed(1)}%).`;
    }
    const statFurthest = document.getElementById('stat-furthest-val');
    if (statFurthest && overall) {
      const sc = Number(overall.score || 0);
      const tk = sc >= 50 ? 'ms_playable'
        : sc >= 40 ? 'ms_in_world'
        : sc >= 30 ? 'ms_main_menu'
        : sc >= 20 ? 'ms_first_frame'
        : sc >= 10 ? 'ms_exe'
        : 'ms_groundwork';
      statFurthest.setAttribute('data-i18n', tk);
      statFurthest.textContent = t(tk);
    }

    const sparkFast = document.getElementById('spark-fast-lbl');
    if (sparkFast && fastBest) sparkFast.textContent = `${t('spark_fast')} (${fastBest.score.toFixed(1)}%)`;
    const sparkNat = document.getElementById('spark-native-lbl');
    if (sparkNat && nativeBest) sparkNat.textContent = `${t('spark_native')} (${nativeBest.score.toFixed(1)}%)`;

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
        <td class="mt-notes"><div class="mt-note-txt" role="button" tabindex="0" aria-expanded="false" title="${esc(t('mt_note_toggle'))}">${esc(tr(r.notes))}</div></td>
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

  function updateMacChecker(pushUrl) {
    if (!mcVerdictEl) return;
    const chip = mtFamily;
    const ram = mtRamTier;
    if (mcRamEl && mcRamEl.value !== ram) mcRamEl.value = ram;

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
      const matchTests = matchingMacTests().sort(compareRuns);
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
      const recLinks = recs.map(p => `<a class="mc-rec-link" href="#proj-${esc(p.id)}" data-umami-event="mc-rec-proj">${esc(p.name)} · ${Number(p.score).toFixed(1)}%</a>`).join('');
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
      const nextUrl = window.location.pathname + (qStr ? '?' + qStr : '') + '#mac-tests';
      window.history.replaceState(null, '', nextUrl);
    }
  }

  document.querySelectorAll('[data-mt-family]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-mt-family]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      mtFamily = btn.dataset.mtFamily;
      updateMacChecker(true);
      renderMacTests();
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
      copyTextClip(base + (qStr ? '?' + qStr : '') + '#mac-tests', mcCopyEl, t('mc_copy'));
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
        const sm = p.submetrics || {};
        const perfLbl = (sm.performance && sm.performance.label) ? tr(sm.performance.label) : '';
        const trackLbl = p.is_private ? t('pop_private') : (p.track === 'native' ? t('pop_native') : t('pop_fast'));
        const parts = [tr(p.milestone), trackLbl];
        if (perfLbl) parts.push(perfLbl);
        return {
          title: `${p.name} · ${Number(p.score).toFixed(1)}%`,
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
      return `<a class="pop-cluster-row" href="#proj-${esc(it.id)}" data-pid="${esc(it.id)}"><span class="pop-cluster-name"><span class="pop-cluster-dot ${dotCls}"></span><span>${esc(it.name)}</span></span><span class="pop-cluster-score">${Number(it.score).toFixed(1)}%</span></a>`;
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
