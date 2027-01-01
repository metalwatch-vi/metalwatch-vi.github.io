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

  const DATA = window.METALWATCH_DATA || {};
  const SUPPORTED_LANGS = ['en', 'es', 'fr', 'de', 'pt'];
  const I18N_UI = (DATA.i18n && DATA.i18n.ui) || {};
  const PAGE_LANG = (DATA.page_lang && SUPPORTED_LANGS.includes(DATA.page_lang)) ? DATA.page_lang : 'en';
  const PROJECTS = DATA.projects_slim || DATA.projects || [];
  const PROJECTS_BY_ID = new Map(PROJECTS.map(p => [p.id, p]));

  function t(key) {
    const pack = I18N_UI[PAGE_LANG] || I18N_UI.en || {};
    if (Object.prototype.hasOwnProperty.call(pack, key)) return pack[key];
    const enPack = I18N_UI.en || {};
    return Object.prototype.hasOwnProperty.call(enPack, key) ? enPack[key] : key;
  }

  function esc(val) {
    return String(val == null ? '' : val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  // Theme toggle (Dark default)
  const root = document.documentElement;
  let savedTheme = 'dark';
  try { savedTheme = localStorage.getItem('mw-theme') || 'dark'; } catch (_) {}
  if (savedTheme === 'light') root.setAttribute('data-theme', 'light');
  const themeBtn = document.getElementById('theme-toggle');
  function syncThemeBtn() {
    if (!themeBtn) return;
    const isLight = root.getAttribute('data-theme') === 'light';
    themeBtn.title = isLight ? t('theme_to_dark') : t('theme_to_light');
    themeBtn.textContent = isLight ? '☀' : '☾';
  }
  syncThemeBtn();
  if (themeBtn) {
    themeBtn.addEventListener('click', () => {
      const next = root.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
      if (next === 'light') root.setAttribute('data-theme', 'light');
      else root.removeAttribute('data-theme');
      try { localStorage.setItem('mw-theme', next); } catch (_) {}
      syncThemeBtn();
    });
  }

  // Relative updated time
  function updateAge() {
    if (!DATA.meta || !DATA.meta.last_updated_utc) return;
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

  // Live elapsed timer (guarded when Hero timer is removed)
  const releaseTs = DATA.meta && DATA.meta.dump_released_utc ? new Date(DATA.meta.dump_released_utc).getTime() : 0;
  function pad(n) { return String(n).padStart(2, '0'); }
  function tickCountdown() {
    const dEl = document.getElementById('cd-d');
    if (!dEl || !releaseTs) return;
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

  // Progress bar reveal observer
  let barObserver = null;
  if ('IntersectionObserver' in window) {
    barObserver = new IntersectionObserver((entries) => {
      entries.forEach(entry => {
        if (!entry.isIntersecting) return;
        const el = entry.target;
        if (el.dataset.width) el.style.width = el.dataset.width;
        barObserver.unobserve(el);
      });
    }, { threshold: 0.08, rootMargin: '0px 0px -16px 0px' });
  }
  function observeBars(scope, immediate) {
    (scope || document).querySelectorAll('[data-width]').forEach(el => {
      if (immediate || !barObserver) el.style.width = el.dataset.width;
      else barObserver.observe(el);
    });
  }
  window.addEventListener('beforeprint', () => {
    document.querySelectorAll('[data-width]').forEach(el => { el.style.width = el.dataset.width; });
  });
  observeBars(document, false);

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

  // Hydrate unified SSR leaderboard directly on existing <article> DOM nodes (zero innerHTML rebuild)
  let activeGen = 'all';
  let activeSort = 'mw';

  function matchesGenFilter(p, gen) {
    if (gen === 'all') return true;
    if (gen === 'zerowine') return p.gen === 'arm64' || p.gen === 'zero_wine';
    if (gen === 'hybrid') return p.gen === 'hybrid';
    if (gen === 'd3dmetal') return p.gen === 'd3dmetal';
    if (gen === '16gb') return Boolean(p.v16);
    if (gen === 'm1m2') return Boolean(p.m12);
    return true;
  }

  function hydrateList(mountId, renumber) {
    const mount = document.getElementById(mountId);
    if (!mount) return 0;
    const cards = Array.from(mount.querySelectorAll(':scope > article.race-card'));
    const projOf = (card) => PROJECTS_BY_ID.get(card.id && card.id.startsWith('proj-') ? card.id.slice(5) : '') || {};
    const visible = [];
    cards.forEach(card => {
      const p = projOf(card);
      const match = matchesGenFilter(p, activeGen);
      card.classList.toggle('is-filtered-out', !match);
      card.hidden = !match;
      if (match) visible.push(card);
    });

    visible.sort((a, b) => {
      const pa = projOf(a), pb = projOf(b);
      if (activeSort === 'name') return String(pa.name || '').localeCompare(String(pb.name || ''));
      if (activeSort === 'fps') {
        const fa = pa.verification === 'Verified' ? Math.max(Number(pa.fps_base || 0), Number(pa.fps_high || 0)) : 0;
        const fb = pb.verification === 'Verified' ? Math.max(Number(pb.fps_base || 0), Number(pb.fps_high || 0)) : 0;
        return (fb - fa) || (Number(pb.mw_score || 0) - Number(pa.mw_score || 0));
      }
      return (Number(pb.mw_score || 0) - Number(pa.mw_score || 0))
        || (Number(pb.score || 0) - Number(pa.score || 0));
    });

    visible.forEach((card, idx) => {
      if (renumber) {
        const rk = card.querySelector('.rc-rank');
        if (rk) rk.textContent = String(idx + 1);
      }
      mount.appendChild(card);
    });

    let emptyEl = mount.querySelector(':scope > .rc-empty-msg');
    if (!visible.length && renumber) {
      if (!emptyEl) {
        emptyEl = document.createElement('div');
        emptyEl.className = 'race-card rc-empty-msg';
        emptyEl.innerHTML = `<p class="rc-summary" style="margin:0">${esc(t('no_projects'))}</p>`;
        mount.appendChild(emptyEl);
      }
      emptyEl.hidden = false;
    } else if (emptyEl) {
      emptyEl.hidden = true;
    }
    return visible.length;
  }

  function hydrateLeaderboard() {
    hydrateList('leaderboard-main', true);
    const moreN = hydrateList('more-ports-list', false);
    const archN = hydrateList('archived-ports-list', false);
    const moreSum = document.getElementById('more-ports-summary-txt');
    if (moreSum) moreSum.textContent = t('lb_more_summary').replace('{n}', String(moreN));
    const archSum = document.getElementById('archived-ports-summary-txt');
    if (archSum) archSum.textContent = t('lb_archived_summary').replace('{n}', String(archN));
  }

  const lbSection = document.getElementById('leaderboard');
  if (lbSection) {
    lbSection.addEventListener('click', (e) => {
      const bBtn = e.target.closest('.rc-badge-btn');
      if (!bBtn) return;
      const pid = bBtn.dataset.badgeId;
      if (!pid) return;
      const rootUrl = String((DATA.meta && DATA.meta.site_url) || 'https://metalwatch-vi.github.io/').replace(/\/+$/, '');
      const md = `[![MetalWatch VI](${rootUrl}/badges/mw-${pid}.svg)](${rootUrl}/#proj-${pid})`;
      copyTextClip(md, bBtn, t('btn_badge'));
    });
  }

  function setGenFilter(nextGen) {
    activeGen = nextGen || 'all';
    document.querySelectorAll('[data-gen-filter]').forEach(b => {
      const on = b.dataset.genFilter === activeGen;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', String(on));
    });
    hydrateLeaderboard();
  }
  document.querySelectorAll('[data-gen-filter]').forEach(btn => {
    btn.addEventListener('click', () => setGenFilter(btn.dataset.genFilter));
  });

  const sortSelectEl = document.getElementById('sort-select');
  if (sortSelectEl) {
    sortSelectEl.addEventListener('change', (e) => {
      activeSort = e.target.value;
      hydrateLeaderboard();
    });
  }

  function openTargetInDetails(targetId) {
    if (!targetId) return;
    if (targetId.startsWith('proj-')) {
      let el = document.getElementById(targetId);
      if (el && (el.hidden || el.classList.contains('is-filtered-out'))) {
        setGenFilter('all');
        el = document.getElementById(targetId);
      }
      if (el) {
        let cur = el.parentElement;
        while (cur && cur !== document.body) {
          if (cur.tagName === 'DETAILS') cur.open = true;
          cur = cur.parentElement;
        }
        const det = el.querySelector('details.rc-tech-details');
        if (det) det.open = true;
        el.scrollIntoView({ behavior: 'smooth', block: 'start' });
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

  // Lazy file://-safe benchmark chunk loader via dynamic <script> injection
  let testsLoading = false;
  const testsQueue = [];
  function loadFullTests(cb) {
    if (Array.isArray(window.METALWATCH_TESTS)) {
      if (cb) cb();
      return;
    }
    if (cb) testsQueue.push(cb);
    if (testsLoading) return;
    testsLoading = true;
    const moreBtn = document.getElementById('mt-more-btn');
    if (moreBtn) moreBtn.textContent = t('mt_loading');
    const pref = PAGE_LANG === 'en' ? '' : '../';
    const src = (DATA.tests_src) ? (pref + DATA.tests_src) : (pref + 'data-tests-' + PAGE_LANG + '.js');
    const sc = document.createElement('script');
    sc.src = src;
    sc.async = true;
    sc.onload = () => {
      testsLoading = false;
      while (testsQueue.length) {
        const fn = testsQueue.shift();
        try { fn(); } catch (_) {}
      }
    };
    sc.onerror = () => {
      testsLoading = false;
      testsQueue.length = 0;
    };
    document.head.appendChild(sc);
  }

  // Curated Tested-on-Mac (M1-M6) filter + sort + workload filter + top-8 collapsible preview
  let mtFamily = 'all';
  let mtRamTier = 'all';
  let mtTrack = 'all';
  let mtWorkload = 'all';
  let mtQuery = '';
  let mtSortKey = 'default';
  let mtSortDir = -1;
  let mtExpanded = false;
  const MT_PREVIEW_LIMIT = 8;

  function wlBadgeHtml(wl) {
    const code = wl || 'open';
    const keyMap = { std: 'wl_badge_std', endurance: 'wl_badge_endurance', open: 'wl_badge_open', light: 'wl_badge_light' };
    const lbl = t(keyMap[code] || 'wl_badge_open');
    return `<span class="mt-wl wl-${esc(code)}">${esc(lbl)}</span>`;
  }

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
    const pool = Array.isArray(window.METALWATCH_TESTS) ? window.METALWATCH_TESTS : [];
    return pool.filter(r => {
      const gb = Number(r.ram_gb || 0);
      return (mtFamily === 'all' || r.family === mtFamily) && matchesRamBucket(gb, mtRamTier);
    });
  }

  function renderMacTests() {
    const tbody = document.getElementById('mt-tbody');
    const moreWrap = document.getElementById('mt-more-wrap');
    const moreBtn = document.getElementById('mt-more-btn');
    if (!tbody) return;
    if (!Array.isArray(window.METALWATCH_TESTS)) {
      loadFullTests(renderMacTests);
      return;
    }
    let rows = matchingMacTests();
    if (mtTrack !== 'all') rows = rows.filter(r => mtTrack === 'fast_track' ? (r.track === 'fast_track' || r.track === 'hybrid') : r.track === mtTrack);
    if (mtWorkload !== 'all') rows = rows.filter(r => (r.wl || 'open') === mtWorkload);
    if (mtQuery) {
      rows = rows.filter(r => ((r.mac || '') + ' ' + (r.project || '') + ' ' + (r.profile || '') + ' ' + (r.res_fmt || '') + ' ' + (r.fps_label || '') + ' ' + (r.notes || '') + ' ' + (r.status || '') + ' ' + (r.source_label || '')).toLowerCase().includes(mtQuery));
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
      const wlHtml = wlBadgeHtml(r.wl);
      const resLine = r.res_fmt ? `${r.res_fmt} · ${r.profile}` : r.profile;
      return `
      <tr>
        <td class="hw-chip-name">${esc(r.mac)}</td>
        <td class="num-cell">${Number(r.ram_gb)} GB</td>
        <td class="mt-proj">${esc(r.project)}</td>
        <td>${stackPill}</td>
        <td class="mt-fps"><div>${esc(r.fps_label)}${wlHtml}</div><div class="mt-prof">${esc(resLine)}</div></td>
        <td>${statusPill}</td>
        <td class="mt-notes"><div class="mt-note-txt" role="button" tabindex="0" aria-expanded="false" title="${esc(t('mt_note_toggle'))}">${esc(r.notes)}</div><button type="button" class="mt-note-btn" aria-expanded="false" data-more="${esc(moreNoteLbl)}" data-less="${esc(lessNoteLbl)}">${esc(moreNoteLbl)}</button></td>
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
      loadFullTests(renderMacTests);
    });
  }

  const mtMoreBtnEl = document.getElementById('mt-more-btn');
  if (mtMoreBtnEl) {
    mtMoreBtnEl.addEventListener('click', () => {
      mtExpanded = !mtExpanded;
      loadFullTests(renderMacTests);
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

  function highlightHeroTier(chip, ram) {
    const active = new Set();
    if (chip === 'all' && ram === 'all') {
      // no highlight on default all/all
    } else if (ram === '16' && ['all', 'm1', 'm2', 'm3', 'm4', 'm5'].includes(chip)) {
      active.add('base16');
    } else if (chip === 'm1' || chip === 'm2') {
      active.add('m12');
    } else if (['m3', 'm4', 'm5'].includes(chip)) {
      if (ram === '24') active.add('pro');
      else if (ram === '32' || ram === '48') active.add('max');
      else { active.add('pro'); active.add('max'); }
    } else if (chip === 'all') {
      if (ram === '24') active.add('pro');
      else if (ram === '32' || ram === '48') active.add('max');
    }
    document.querySelectorAll('.hero-tier-card[data-tier]').forEach(card => {
      card.classList.toggle('tier-highlight', active.has(card.dataset.tier));
    });
  }

  function updateMacChecker(pushUrl) {
    if (!mcVerdictEl) return;
    const chip = mtFamily;
    const ram = mtRamTier;
    if (mcRamEl && mcRamEl.value !== ram) mcRamEl.value = ram;
    syncCheckerButtons();
    highlightHeroTier(chip, ram);

    const key = `${chip}:${ram}`;
    const idxEntry = (DATA.checker_index && DATA.checker_index[key]) ? DATA.checker_index[key] : null;
    let cnt = 0;
    let status = 'no_evidence';
    let iq = null;
    let sb = null;
    let pk = null;
    let recs = [];

    if (idxEntry) {
      cnt = Number(idxEntry.c || 0);
      status = idxEntry.s || 'no_evidence';
      iq = Array.isArray(idxEntry.iq) ? idxEntry.iq : null;
      sb = idxEntry.sb || null;
      pk = idxEntry.pk || null;
      recs = (idxEntry.r || []).map(pid => PROJECTS_BY_ID.get(pid)).filter(Boolean);
    } else {
      const matchTests = matchingMacTests().sort(compareRuns);
      cnt = matchTests.length;
      const verified = matchTests.filter(r => r.status === 'Verified');
      const usable = verified.filter(r => !isRegression(r));
      const bestRun = usable[0] || null;
      status = (chip === 'm1' && ram === '24') ? 'm1_no_24' : (bestRun ? 'ok' : (verified.length ? 'regression_only' : 'no_evidence'));
      if (bestRun) {
        pk = { p: bestRun.project, f: Number(bestRun.fps_sort || 0), fm: bestRun.res_fmt || bestRun.profile, wl: bestRun.wl || 'open', m: bestRun.mac, r: bestRun.ram_gb, d: bestRun.date };
      }
      const eligible = new Set(DATA.eligible_projects || []);
      for (const run of usable) {
        const project = PROJECTS_BY_ID.get(run.project_id);
        if (!project || !eligible.has(project.id) || recs.includes(project)) continue;
        recs.push(project);
        if (recs.length === 2) break;
      }
    }

    if (mcJumpEl) {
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
      const pref = PAGE_LANG === 'en' ? '' : '../';
      const link = (path, label) =>
        `<a class="mc-rec-link" href="${localHref(pref + path)}">${esc(t(label))}</a>`;
      const links = [link('compare/', 'mc_hub_compare')];
      if (!pk) links.push(link('bench/', 'nav_bench'));
      if (ram === '16') links.push(link('16gb/', 'mc_hub_16gb'));
      if (ram === '16' || ['m1', 'm2', 'm3', 'm4', 'm5'].includes(chip)) {
        links.push(link('air-mod/', 'mc_hub_air_mod'));
      }
      const layers = [];
      if (status === 'ok' && (iq || sb || pk)) {
        if (iq) {
          const [p25, med, p75, n, w] = iq;
          const earlyTag = n < 3 ? `<span class="mc-early-pill">${esc(t('mc_early_sample'))}</span>` : '';
          const rangeStr = n < 3
            ? `${Number(med).toFixed(1)} FPS (n=${n})`
            : `${Math.round(p25)}-${Math.round(p75)} FPS · med ${Number(med).toFixed(1)} (n=${n} · ${esc(w)})`;
          layers.push(`<div class="mc-v-layer"><strong>${esc(t('mc_typical_lbl'))}:</strong> ${rangeStr}${earlyTag}</div>`);
        }
        if (sb) {
          layers.push(`<div class="mc-v-layer"><strong>${esc(t('mc_std_bench_lbl'))}:</strong> ${esc(sb.p)} · ${Number(sb.f).toFixed(1)} FPS · ${esc(sb.fm)} (${esc(sb.m)} ${Number(sb.r)} GB · ${esc(sb.d)})</div>`);
        }
        if (pk) {
          layers.push(`<div class="mc-v-layer"><strong>${esc(t('mc_clean_peak_lbl'))}:</strong> ${esc(pk.p)} · ${Number(pk.f).toFixed(1)} FPS · ${esc(pk.fm)}${wlBadgeHtml(pk.wl)} (${esc(pk.m)} ${Number(pk.r)} GB · ${esc(pk.d)})</div>`);
        }
      } else {
        layers.push(`<div class="mc-v-layer"><strong>${esc(t(status === 'regression_only' ? 'mc_regression_only' : 'mc_no_verified'))}</strong></div>`);
      }
      const recLinks = recs.map(p => `<a class="mc-rec-link" href="#proj-${esc(p.id)}">${esc(p.name)} · ${Number(p.mw_score != null ? p.mw_score : p.score).toFixed(1)} (${esc(p.mw_grade || '')})</a>`).join('');
      const recBar = recs.length ? `<div class="mc-rec-row"><span class="mc-rec-lbl">${esc(t('mc_rec_label'))}</span>${recLinks}</div>` : '';
      const warning = ram === '16' ? `<strong class="mc-warning">${esc(t('mc_air_warning'))}</strong>` : '';
      mcVerdictEl.innerHTML = `${layers.join('')}${warning}<div>${esc(bits.join(' '))}</div>${recBar}<div class="mc-rec-row">${links.join('')}</div>`;

      if (pushUrl && (status === 'no_evidence' || status === 'm1_no_24')) {
        const gChip = /^m[1-6]$/.test(chip) ? chip : '';
        const gRam = /^(16|24|32|48|all)$/.test(ram) ? ram : 'all';
        if (gChip && typeof window.mwTrack === 'function') {
          window.mwTrack('gap:' + gChip + '-' + gRam, { always: true, dedupe: true });
        }
      }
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
      loadFullTests(renderMacTests);
    });
  });

  document.querySelectorAll('[data-mc-ram]').forEach(btn => {
    btn.addEventListener('click', () => {
      mtRamTier = btn.dataset.mcRam;
      updateMacChecker(true);
      loadFullTests(renderMacTests);
    });
  });

  if (mcRamEl) {
    mcRamEl.addEventListener('change', () => {
      mtRamTier = mcRamEl.value;
      updateMacChecker(true);
      loadFullTests(renderMacTests);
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
      changed = true;
    }
    if (['16', '24', '32', '48'].includes(qRam)) {
      mtRamTier = qRam;
      changed = true;
    }
    if (changed) {
      mtExpanded = true;
      updateMacChecker(false);
      loadFullTests(renderMacTests);
    }
  }
  document.querySelectorAll('[data-mt-track]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-mt-track]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      mtTrack = btn.dataset.mtTrack;
      loadFullTests(renderMacTests);
    });
  });
  document.querySelectorAll('[data-mt-wl]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-mt-wl]').forEach(b => {
        b.classList.remove('active');
        b.setAttribute('aria-pressed', 'false');
      });
      btn.classList.add('active');
      btn.setAttribute('aria-pressed', 'true');
      mtWorkload = btn.dataset.mtWl || 'all';
      loadFullTests(renderMacTests);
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
      loadFullTests(renderMacTests);
    };
    th.addEventListener('click', trigger);
    th.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); trigger(); } });
  });

  // Hardware table filter + sort directly on existing SSR <tr> DOM nodes
  let hwGroup = 'all';
  let hwSortKey = 'default';
  let hwSortDir = -1;

  function hydrateHardware() {
    const tbody = document.getElementById('hw-tbody');
    if (!tbody) return;
    const rows = Array.from(tbody.querySelectorAll('tr'));
    const keyMap = { tflops: 'tf', ram_gb: 'r', bw: 'bw' };
    const dsKey = keyMap[hwSortKey] || hwSortKey;
    rows.forEach((tr, i) => {
      if (tr.dataset.i == null) tr.dataset.i = String(i);
      tr.hidden = (hwGroup !== 'all' && tr.dataset.g !== hwGroup);
    });
    const sorted = rows.slice().sort((a, b) => {
      if (hwSortKey === 'default') return Number(a.dataset.i || 0) - Number(b.dataset.i || 0);
      return (Number(a.dataset[dsKey] || 0) - Number(b.dataset[dsKey] || 0)) * hwSortDir;
    });
    sorted.forEach(tr => tbody.appendChild(tr));
    observeBars(tbody, true);
  }

  document.querySelectorAll('[data-hw-filter]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-hw-filter]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      hwGroup = btn.dataset.hwFilter;
      hydrateHardware();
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
      hydrateHardware();
    };
    th.addEventListener('click', trigger);
    th.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); trigger(); } });
  });

  // Cursor-following popover card & leader-pill suppression on overall progress bar pins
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
      if (pid) openTargetInDetails('proj-' + pid);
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
  let barMode = (barViewsWrap && barViewsWrap.getAttribute('data-active-view')) || 'zoom';
  document.querySelectorAll('.bar-mode-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      barMode = btn.dataset.barMode || 'zoom';
      if (barViewsWrap) barViewsWrap.setAttribute('data-active-view', barMode);
      document.querySelectorAll('.bar-mode-btn').forEach(b => b.classList.toggle('is-active', b === btn));
      hidePopoverNow();
    });
  });

  function resolvePinCopy(pin) {
    const pid = pin.dataset.pinId;
    if (pid) {
      const p = PROJECTS_BY_ID.get(pid);
      if (p) {
        const mwSc = Number(p.mw_score != null ? p.mw_score : p.score);
        const mwGr = p.mw_grade ? ` · ${t('mw_grade_prefix')} ${p.mw_grade}` : '';
        const peak = p.verification === 'Verified' ? Math.max(Number(p.fps_base || 0), Number(p.fps_high || 0)) : 0;
        const fpsNote = peak > 0 ? `${peak.toFixed(1)} FPS` : '';
        const trackLbl = p.is_private ? t('pop_private') : (p.track === 'native' ? t('pop_native') : t('pop_fast'));
        const parts = [trackLbl];
        if (fpsNote) parts.push(fpsNote);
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
    const ids = (pin.dataset.clusterIds || '').split(',').filter(Boolean);
    const items = ids.map(id => PROJECTS_BY_ID.get(id)).filter(Boolean);
    if (!items.length) return;
    const rowsHtml = items.map(p => {
      const dotCls = p.verification === 'Verified' ? 'is-ver' : 'is-self';
      const grTxt = p.mw_grade ? ` · ${esc(p.mw_grade)}` : '';
      const sc = Number(p.mw_score != null ? p.mw_score : p.score);
      return `<a class="pop-cluster-row" href="#proj-${esc(p.id)}" data-pid="${esc(p.id)}"><span class="pop-cluster-name"><span class="pop-cluster-dot ${dotCls}"></span><span>${esc(p.name)}</span></span><span class="pop-cluster-score">${sc.toFixed(1)}${grTxt}</span></a>`;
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
      openTargetInDetails('proj-' + pid);
    });
    const isTouchOnly = () => Boolean(window.matchMedia && window.matchMedia('(hover: none)').matches);
    const showPop = (e) => {
      const wrap = pin.closest('.bar-pins'); if (wrap) wrap.classList.add('has-hover');
      if (isCluster) { openClusterPopover(pin); return; }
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
      if (isCluster) { scheduleHidePopover(180); return; }
      hidePopoverNow();
    };
    pin.addEventListener('mouseenter', (e) => { if (!isTouchOnly()) showPop(e); });
    pin.addEventListener('mousemove', (e) => { if (!isTouchOnly() && !isCluster) placePopover(e, pin); });
    pin.addEventListener('mouseleave', hidePop);
    pin.addEventListener('focus', () => { if (!isTouchOnly()) showPop(null); });
    pin.addEventListener('blur', () => { if (!isCluster) hidePopoverNow(); });
  });

  // Language switcher menu (pre-rendered real <a> links for 5 static localized routes)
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
