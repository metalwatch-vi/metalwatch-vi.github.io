(function(){
  const CAT = window.MW_PB_CAT || {};
  const copyTxt = window._mwPbCopy || function(){};
  const esc = s => String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const ab = id => '<button type="button" class="pb-ab">#' + esc(id) + '</button>';
  const da = (k, v) => v ? ' data-' + k + '="' + esc(v) + '"' : '';

  if (CAT.pat) {
    Object.keys(CAT.pat).forEach(t => {
      const el = document.getElementById('pb-mount-pat-' + t);
      if (!el) return;
      el.innerHTML = CAT.pat[t].map(r => {
        const g = r[9] ? ' · <a href="guides/' + esc(r[9]) + '/">Blueprint→</a>' : '';
        return '<article id="' + esc(r[0]) + '" class="pb-c pb-f"' + da('c', r[5]) + da('s', r[6]) + da('e', r[7]) + da('q', r[8]) + '>'
          + '<header>' + ab(r[0]) + '<h3>' + esc(r[1]) + '</h3></header>'
          + '<p>' + esc(r[2]) + '</p>'
          + '<footer><span>T' + esc(t) + ' · ' + esc(r[3]) + ' · ' + esc(r[4]) + '</span>'
          + '<span><a href="catalog/patterns.md">.md↗</a>' + g + '</span></footer></article>';
      }).join('');
    });
  }
  const trapsEl = document.getElementById('pb-mount-traps');
  if (trapsEl && CAT.traps) {
    trapsEl.innerHTML = CAT.traps.map(r =>
      '<article id="' + esc(r[0]) + '" class="pb-c pb-f' + (r[3] === 'Critical' ? ' trap-crit' : '') + '"' + da('c', r[6]) + da('s', r[7]) + '>'
      + '<header>' + ab(r[0]) + '<h3>' + esc(r[1]) + '</h3></header>'
      + '<p><strong>Fix:</strong> ' + esc(r[2]) + '</p>'
      + '<footer><span>' + esc(r[3]) + ' · ' + esc(r[4]) + ' · ' + esc(r[5]) + '</span>'
      + '<a href="catalog/traps-errata.md">.md↗</a></footer></article>'
    ).join('');
  }
  const errEl = document.getElementById('pb-mount-errata');
  if (errEl && CAT.errata) {
    errEl.innerHTML = CAT.errata.map(r =>
      '<tr id="' + esc(r[0]) + '" class="pb-f"' + da('c', r[5]) + da('s', r[6]) + '>'
      + '<td class="hw-chip-name pb-err-code">' + ab(r[0]) + ' ' + esc(r[1]) + '</td>'
      + '<td>' + esc(r[2]) + '</td>'
      + '<td>' + esc(r[3]) + '</td>'
      + '<td>' + esc(r[4]) + ' <a class="pb-cat-link" href="catalog/traps-errata.md">.md↗</a></td></tr>'
    ).join('');
  }
  const guestEl = document.getElementById('pb-mount-guest');
  if (guestEl && CAT.guest) {
    guestEl.innerHTML = CAT.guest.map(r =>
      '<tr id="' + esc(r[0]) + '" class="pb-f" data-s="arm64,hybrid,d3dmetal" data-e="guest_exact">'
      + '<td class="hw-chip-name pb-err-code">' + ab(r[0]) + ' ' + esc(r[1]) + '</td>'
      + '<td>' + esc(r[2]) + '</td>'
      + '<td>' + esc(r[3]) + ' <a class="pb-cat-link" href="catalog/traps-errata.md">.md↗</a></td></tr>'
    ).join('');
  }
  const deadEl = document.getElementById('pb-mount-dead');
  if (deadEl && CAT.dead) {
    deadEl.innerHTML = CAT.dead.map(r => {
      const ins = r[6] ? ' · <a class="pb-cat-link" href="#' + esc(r[6]) + '">#' + esc(r[6]) + '</a>' : '';
      return '<article id="' + esc(r[0]) + '" class="pb-c dead-end pb-f"' + da('s', r[4]) + da('e', r[5]) + '>'
        + '<header>' + ab(r[0]) + '<h3>' + esc(r[1]) + '</h3></header>'
        + '<p>' + esc(r[2]) + '</p>'
        + '<footer><span>' + esc(r[3]) + '</span><span><a href="catalog/dead-ends.md">.md↗</a>' + ins + '</span></footer></article>';
    }).join('');
  }
  if (CAT.hyp) {
    Object.keys(CAT.hyp).forEach(t => {
      const el = document.getElementById('pb-mount-hyp-' + t);
      if (!el) return;
      el.innerHTML = CAT.hyp[t].map(r => {
        const g = r[8] ? ' · <a href="guides/' + esc(r[8]) + '/">Blueprint→</a>' : '';
        return '<article id="' + esc(r[0]) + '" class="pb-c pb-hyp' + (t === '3' ? ' pb-hyp-t3' : '') + ' pb-f"' + da('c', r[5]) + da('s', r[6]) + da('e', r[7]) + '>'
          + '<header>' + ab(r[0]) + '<h3>' + esc(r[1]) + '</h3></header>'
          + '<p>' + esc(r[2]) + '</p>'
          + '<footer><span>T' + esc(t) + ' · ' + esc(r[3]) + ' · ' + esc(r[4]) + '</span>'
          + '<span><a href="catalog/hypotheses.md">1h A/B↗</a>' + g + '</span></footer></article>';
      }).join('');
    });
  }

  const curlBtn = document.getElementById('pb-copy-curl');
  if (curlBtn && CAT.curl) {
    const orig = curlBtn.textContent;
    curlBtn.addEventListener('click', () => copyTxt(CAT.curl, curlBtn, orig));
  }
  const agentsBtn = document.getElementById('pb-copy-agents');
  if (agentsBtn && CAT.agents) {
    const orig = agentsBtn.textContent;
    agentsBtn.addEventListener('click', () => copyTxt(CAT.agents, agentsBtn, orig));
  }
  document.querySelectorAll('.pb-copy-cmd').forEach(btn => {
    const orig = btn.textContent;
    btn.addEventListener('click', () => copyTxt(btn.dataset.cmd || '', btn, orig));
  });
  document.querySelectorAll('.pb-anchor-btn, .pb-ab').forEach(btn => {
    const orig = btn.textContent;
    btn.addEventListener('click', () => {
      const host = btn.closest('[id]');
      const aid = (host && host.id) || btn.textContent.replace(/^#/, '');
      const url = window.location.href.split('#')[0] + '#' + aid;
      try { history.replaceState(null, '', '#' + aid); } catch (_) {}
      copyTxt(url, btn, orig);
    });
  });

  const filterState = { chip: 'all', stack: 'all', ev: 'all', q: '', track: 'all' };
  const filterEls = Array.from(document.querySelectorAll('.pb-f'));
  const matchEl = document.getElementById('pb-match-count');

  function applyFilters() {
    let shown = 0;
    const q = filterState.q.trim().toLowerCase();
    filterEls.forEach(el => {
      const chips = el.dataset.c ? el.dataset.c.split(',') : null;
      const stacks = el.dataset.s ? el.dataset.s.split(',') : null;
      const evs = (el.dataset.e || 'mac_verified').split(',');
      const allowedEvs = filterState.ev === 'all' ? null : filterState.ev.split(',');
      const okChip = filterState.chip === 'all' || !chips || chips.includes(filterState.chip);
      const okStack = filterState.stack === 'all' || !stacks || stacks.includes(filterState.stack);
      const okEv = !allowedEvs || allowedEvs.some(e => evs.includes(e));
      const okTrack = !el.dataset.pbTrack || filterState.track === 'all' || el.dataset.pbTrack === filterState.track;
      const okQ = !q || ((el.dataset.q || '') + ' ' + (el.textContent || '')).toLowerCase().includes(q);
      const vis = okChip && okStack && okEv && okTrack && okQ;
      el.classList.toggle('pb-is-hidden', !vis);
      if (vis) shown++;
    });
    if (matchEl) matchEl.textContent = shown + ' / ' + filterEls.length + ' shown';
  }

  function bindGroup(attr, key) {
    document.querySelectorAll('[' + attr + ']').forEach(btn => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('[' + attr + ']').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        filterState[key] = btn.getAttribute(attr) || 'all';
        applyFilters();
      });
    });
  }
  bindGroup('data-f-chip', 'chip');
  bindGroup('data-f-stack', 'stack');
  bindGroup('data-f-ev', 'ev');

  document.querySelectorAll('[data-pb-filter]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-pb-filter]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      filterState.track = btn.dataset.pbFilter || 'all';
      applyFilters();
    });
  });

  const searchInput = document.getElementById('pb-search');
  if (searchInput) {
    searchInput.addEventListener('input', () => {
      filterState.q = searchInput.value || '';
      applyFilters();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === '/' && document.activeElement !== searchInput && !/INPUT|TEXTAREA/.test((document.activeElement || {}).tagName || '')) {
        e.preventDefault();
        searchInput.focus();
      } else if (e.key === 'Escape' && document.activeElement === searchInput) {
        searchInput.value = '';
        filterState.q = '';
        searchInput.blur();
        applyFilters();
      }
    });
  }

  const expandBtn = document.getElementById('pb-expand-toggle');
  if (expandBtn) {
    let expanded = false;
    expandBtn.addEventListener('click', () => {
      expanded = !expanded;
      document.querySelectorAll('.pb-tier-head, .pb-details').forEach(d => { d.open = expanded; });
      expandBtn.textContent = expanded ? 'Compact' : 'Expand All';
    });
  }

  function revealTarget(hash) {
    const id = (hash || '').replace(/^#/, '');
    if (!id) return;
    const el = document.getElementById(id);
    if (!el) return;
    el.classList.remove('pb-is-hidden');
    let p = el.parentElement;
    while (p) {
      if (p.tagName === 'DETAILS') p.open = true;
      p = p.parentElement;
    }
    el.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }
  document.querySelectorAll('.pb-rt a[href^="#"], .pb-c a[href^="#"], .pb-id-chip[href^="#"], .pb-cat-link[href^="#"]').forEach(a => {
    a.addEventListener('click', () => revealTarget(a.getAttribute('href')));
  });
  window.addEventListener('hashchange', () => revealTarget(window.location.hash));
  if (window.location.hash) revealTarget(window.location.hash);

  applyFilters();

  const tBtn = document.getElementById('pb-theme-toggle');
  if (tBtn) {
    const syncIcon = () => { tBtn.textContent = document.documentElement.getAttribute('data-theme') === 'light' ? '☀' : '☾'; };
    syncIcon();
    tBtn.addEventListener('click', () => {
      const next = document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
      if (next === 'light') document.documentElement.setAttribute('data-theme', 'light');
      else document.documentElement.removeAttribute('data-theme');
      try { localStorage.setItem('mw-theme', next); } catch (_) {}
      syncIcon();
    });
  }
})();
