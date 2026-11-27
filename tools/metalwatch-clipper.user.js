// ==UserScript==
// @name         MetalWatch-VI Clipper (X + Reddit)
// @namespace    https://metalwatch-vi.github.io/
// @version      1.3.0
// @description  Captura suave y deduplicada de X y Reddit para MetalWatch-VI con soporte /top/?t=day, filtro anti-meme, anti-bots/GIFs y blindaje anti-DMCA.
// @match        https://x.com/*
// @match        https://twitter.com/*
// @match        https://www.reddit.com/r/*
// @match        https://old.reddit.com/r/*
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_setClipboard
// @grant        GM_openInTab
// @run-at       document-idle
// ==/UserScript==

/*
 * ============================================================================
 * ARQUITECTURA Y DECISIONES DE DISEÑO (Contexto para humanos y futuras IAs)
 * ============================================================================
 * 1. POR QUÉ USERSCRIPT EN FIREFOX (VIOLENTMONKEY) Y NO SCRAPER PYTHON:
 *    - Reddit apagó sus feeds RSS públicos el 13-nov-2026 y bloquea APIs sin login (403/429).
 *    - X/Twitter bloquea scraping externo sin API de pago.
 *    - Correr dentro del Firefox real logueado del dueño leyendo el DOM ya pintado a ritmo
 *      humano (~1.1-1.7s por paso) evita captchas/baneos y persiste al reiniciar Firefox.
 *
 * 2. CRONOLÓGICO (/new/ y X) VS ORDENADO POR VOTOS (/top/?t=day):
 *    - En perfiles X y /new/ los posts van en orden inverso de tiempo: parar tras 3 posts
 *      no-fijados fuera de ventana o al tocar seenIds ahorra tiempo sin perder nada.
 *    - En /top/?t=day el feed está ordenado por votos, NO por fecha: un post antiguo puede
 *      aparecer antes de otro muy reciente con menos votos. Por eso en /top/ NO disparamos
 *      freno temprano por 3 antiguos; escaneamos hasta MAX_SCROLLS_REDDIT_TOP (10) filtrando
 *      por cutoffMs. Además ignoramos fijados (Pinned/Fijado/Fixat — dueño usa X en catalán).
 *
 * 3. TWEETS LARGOS EN X ("Mostra'n més / Show more"):
 *    - Solo expande tweets que YA pasaron fecha y filtro temático, y solo in-place (sin
 *      navegar fuera del perfil para no romper el virtual scroll).
 *
 * 4. FILTRO ESTRICTO r/macgaming + ANTI-MEME r/FitGirlRepack + ANTI-GIF/BOT EN COMENTARIOS:
 *    - r/macgaming exige match estricto RE_PRIMARY para evitar ruido genérico de Wine/GPTK.
 *    - r/FitGirlRepack rechaza memes/shitposts evidentes y limita la captura a los top 25
 *      hilos técnicos para mantener limpio briefing_ia.md.
 *    - enrichRedditPost descarta u/AutoModerator, [deleted], [removed] y comentarios que
 *      son solo GIFs/imágenes para que los 3 comentarios capturados sean reportes humanos.
 *
 * 5. BLINDAJE ANTI-DMCA Y CESTA COMPARTIDA ENTRE PESTAÑAS (GM_getValue / GM_setValue):
 *    - Toda URL prohibida de descarga/torrent/repack se sustituye antes de guardar.
 *    - Captura en 4 pestañas independientes y copia un único bloque Markdown limpio al final.
 * ============================================================================
 */

(function () {
  'use strict';

  // --- CONFIGURACIÓN PRINCIPAL ---
  const RADAR_URLS = [
    'https://x.com/malexc_ai',
    'https://x.com/4lwayz_',
    'https://www.reddit.com/r/macgaming/new/',
    'https://www.reddit.com/r/FitGirlRepack/top/?t=day',
    // Opcional para vigilar AppleGamingWiki / Mac gaming:
    // 'https://x.com/Andytizer',
  ];

  // Límites suaves de scroll y enriquecimiento para simular lectura humana.
  const MAX_SCROLLS_X = 40;
  const MAX_SCROLLS_REDDIT_NEW = 35;
  const MAX_SCROLLS_REDDIT_TOP = 10;
  const CONSECUTIVE_OLD_LIMIT = 3;
  const MAX_REDDIT_DETAIL_FETCH = 10; // Máximo de hilos a enriquecer con cuerpo + top 3 comentarios
  const MAX_FITGIRL_POSTS = 25;       // Tope de hilos técnicos de FitGirlRepack por pasada

  // Claves de almacenamiento compartido entre pestañas en Violentmonkey.
  const STORE_BASKET = 'mw_clipper_basket_v1';
  const STORE_STATE = 'mw_clipper_source_state_v1';
  const STORE_WINDOW = 'mw_clipper_default_window_v1';

  // --- FILTRO TEMÁTICO DE 2 NIVELES + ANTI-MEME ---
  // Nivel 1: proyectos, builds privadas/no listadas y términos inequívocos de escena VI/Mac/PS5.
  const RE_PRIMARY =
    /\b(gta\s*(6|vi|six)|gtavi|grand\s+theft\s+auto\s*(6|vi)|leonida|port\s*gellhorn|vi?ctory|scarlettmac|scarlett\s*x|macbox|xcl-?mac|xcl\b|xenora|xsxemu|kytyps5|anyps5|portwatch|belobug|avatarmanz|dexnom|cgbj|halfwave\d*|solarthis|64bitmango|arnaldocarpi|notnozy|darkworldhm|doomsday|suri\b|sixm\b|axellito|stas\b|oplite|firme|shadowdog|rorodev|megafork|xyon|n37-fresh|ppsa38500|native-victory|gtahub|6stars|wave64|rdna\s*2)\b/i;

  // Nivel 2: requiere combinación de (contexto port/consola/DMCA) + (Apple Silicon / Metal / VI).
  const RE_CTX_A = /\b(ps5\s*dump|xbox\s*series|recompil|compatibilit|emulat|dmca|takedown|rockstar|take-?two|private\s+build|wine|d3dmetal|moltenvk|shader\s*conv)\b/i;
  const RE_CTX_B = /\b(vi\b|vice\s*city|apple\s*silicon|macos|metal\b|m[1-6]\s*(pro|max|ultra|air)?|crossover|gptk|arm64|rosetta)\b/i;

  // Anti-meme específico para r/FitGirlRepack (evita bromas y shitposts virales en /top/).
  const RE_FITGIRL_MEME =
    /\b(banned|crazy theory|water supply|shower away|obsessed|cover for|cuckstar|sleep to skip|imagine if|eat his own|when does this guy|third protagonist|popcorn|meme|shitpost|fever dream)\b/i;

  // Patrones prohibidos (anti-DMCA): jamás copiamos enlaces de descargas, torrents o repacks.
  const RE_FORBIDDEN_LINK =
    /(magnet:|torrent|1337x|rutracker|fitgirl-repacks\.site|dodi-repacks|fuckingfast|gofile\.io|mega\.nz|mediafire|pixeldrain|buzzheavier|qiwi\.gg|1fichier|rapidgator|anonfiles|\.pkg\b|\.exe\b|\.iso\b)/i;

  // --- UTILIDADES ---
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const humanPause = (minMs = 1100, maxMs = 1750) =>
    sleep(minMs + Math.floor(Math.random() * (maxMs - minMs)));

  function sanitizeText(raw, maxLen = 700) {
    if (!raw) return '';
    // Censura enlaces potencialmente DMCA/piratería antes de guardar cualquier texto.
    let txt = raw
      .replace(/https?:\/\/\S+/gi, (url) => (RE_FORBIDDEN_LINK.test(url) ? '[link-removed-dmca]' : url))
      .replace(/magnet:\?\S+/gi, '[magnet-removed-dmca]')
      .replace(/\s+/g, ' ')
      .trim();
    if (txt.length > maxLen) txt = txt.slice(0, maxLen - 1).trim() + '…';
    return txt;
  }

  function passesTopicFilter(text, sourceKey) {
    if (!text) return false;
    // En r/macgaming exigimos RE_PRIMARY para evitar ruido genérico de otros juegos bajo Wine/GPTK.
    if (sourceKey === 'reddit:r/macgaming') return RE_PRIMARY.test(text);
    if (RE_PRIMARY.test(text)) return true;
    return RE_CTX_A.test(text) && RE_CTX_B.test(text);
  }

  function isNoiseComment(author, rawBody) {
    const lowAuthor = String(author || '').trim().toLowerCase();
    if (!lowAuthor || lowAuthor === 'automoderator' || lowAuthor === '[deleted]') return true;
    const raw = String(rawBody || '').trim();
    if (!raw || raw === '[deleted]' || raw === '[removed]') return true;
    if (/^!\[gif\]\([^)]*\)$/i.test(raw)) return true;
    // Ignorar comentarios que solo contienen enlaces GIF/imagen sin texto técnico útil.
    const withoutMedia = raw
      .replace(/!\[[^\]]*\]\([^)]*\)/gi, '')
      .replace(/https?:\/\/(?:preview\.redd\.it|i\.redd\.it|media\d*\.giphy\.com|tenor\.com)\S*/gi, '')
      .trim();
    return withoutMedia.length === 0;
  }

  function getSiteType() {
    const h = location.hostname.toLowerCase();
    if (h.includes('x.com') || h.includes('twitter.com')) return 'x';
    if (h.includes('reddit.com')) return 'reddit';
    return null;
  }

  // Identificador estable por cuenta/subreddit (ej. "x:@malexc_ai" o "reddit:r/macgaming").
  function getSourceKey() {
    const site = getSiteType();
    const parts = location.pathname.split('/').filter(Boolean);
    if (site === 'x') {
      const handle = parts[0] ? '@' + parts[0].toLowerCase() : '@home';
      return `x:${handle}`;
    }
    if (site === 'reddit') {
      const sub = parts[0] === 'r' && parts[1] ? `r/${parts[1].toLowerCase()}` : 'r/unknown';
      return `reddit:${sub}`;
    }
    return 'unknown';
  }

  function loadBasket() {
    try {
      const raw = GM_getValue(STORE_BASKET, '[]');
      const arr = JSON.parse(raw);
      return Array.isArray(arr) ? arr : [];
    } catch {
      return [];
    }
  }

  function saveBasket(items) {
    GM_setValue(STORE_BASKET, JSON.stringify(items));
  }

  function loadSourceState() {
    try {
      return JSON.parse(GM_getValue(STORE_STATE, '{}')) || {};
    } catch {
      return {};
    }
  }

  function saveSourceState(state) {
    GM_setValue(STORE_STATE, JSON.stringify(state));
  }

  function fmtRel(iso) {
    if (!iso) return 'nunca';
    const sec = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
    if (sec < 60) return `hace ${sec}s`;
    if (sec < 3600) return `hace ${Math.floor(sec / 60)}m`;
    if (sec < 172800) return `hace ${(sec / 3600).toFixed(1)}h`;
    return `hace ${Math.floor(sec / 86400)}d`;
  }

  // Calcula el timestamp de corte según la opción elegida ("since_last", "6", "12", "24").
  function computeCutoff(windowMode, srcState) {
    const now = Date.now();
    if (windowMode === 'since_last' && srcState && srcState.lastCapturedIso) {
      // Restamos 5 min de margen de solapamiento; la deduplicación por ID evita repetidos.
      return new Date(srcState.lastCapturedIso).getTime() - 5 * 60 * 1000;
    }
    const hrs = windowMode === 'since_last' ? 12 : parseFloat(windowMode) || 12;
    return now - hrs * 3600 * 1000;
  }

  // --- CAPTURADOR PARA X / TWITTER ---
  async function captureX(cutoffMs, srcState, strictFilter, setStatus, shouldStop) {
    const sourceKey = getSourceKey();
    const seenIds = new Set((srcState && srcState.seenIds) || []);
    const collected = new Map();
    let consecutiveOld = 0;
    let reachedSeen = false;
    let noGrowthRounds = 0;
    let lastCount = 0;

    for (let step = 0; step < MAX_SCROLLS_X; step++) {
      if (shouldStop()) break;
      setStatus(`X · paso ${step + 1}/${MAX_SCROLLS_X} · encontrados: ${collected.size}`);

      const articles = Array.from(document.querySelectorAll('article[data-testid="tweet"]'));
      for (const art of articles) {
        if (shouldStop()) break;

        // 1. Extraer enlace canónico y ID único del tweet.
        const timeEl = art.querySelector('time[datetime]');
        if (!timeEl) continue; // Promocionados o bloques sin fecha
        const linkEl = timeEl.closest('a[href*="/status/"]');
        const href = linkEl ? linkEl.getAttribute('href') : '';
        const idMatch = href.match(/\/status\/(\d+)/);
        if (!idMatch) continue;
        const tweetId = idMatch[1];
        const url = `https://x.com${href.split('?')[0]}`;

        // 2. Detectar si está fijado (EN / ES / CA: Pinned / Fijado / Fixat).
        const ctxEl = art.querySelector('[data-testid="socialContext"]');
        const ctxText = ctxEl ? ctxEl.textContent || '' : '';
        const isPinned = /\b(pinned|fijad|fixat)\b/i.test(ctxText);

        // 3. Evaluar fecha y memoria de última pasada.
        const dtIso = timeEl.getAttribute('datetime');
        const dtMs = new Date(dtIso).getTime();

        if (!isPinned && seenIds.has(tweetId)) {
          reachedSeen = true;
          break;
        }
        if (!isPinned && dtMs < cutoffMs) {
          consecutiveOld++;
          if (consecutiveOld >= CONSECUTIVE_OLD_LIMIT) break;
          continue;
        }
        if (!isPinned) consecutiveOld = 0;

        if (collected.has(tweetId)) continue;

        // 4. Leer texto preliminar antes de decidir si expandir "Mostra'n més".
        const textEl = art.querySelector('[data-testid="tweetText"]');
        let text = textEl ? textEl.innerText : '';
        const authorEl = art.querySelector('[data-testid="User-Name"]');
        const author = authorEl ? (authorEl.innerText.split('\n')[1] || authorEl.innerText.split('\n')[0] || '') : '';

        // Aplicamos filtro temático ANTES de hacer clic en "Show more" para minimizar clics.
        if (strictFilter && !passesTopicFilter(text, sourceKey)) {
          continue;
        }

        // 5. Expansión segura de "Mostra'n més / Show more" solo si es in-place.
        let truncatedNote = '';
        const showMore = art.querySelector('[data-testid="tweet-text-show-more-link"]');
        if (showMore) {
          const isExternalNav =
            showMore.tagName === 'A' &&
            showMore.getAttribute('href') &&
            showMore.getAttribute('href') !== '#' &&
            showMore.getAttribute('href').includes('/status/');
          if (isExternalNav) {
            truncatedNote = ' [truncado: abrir enlace para texto completo]';
          } else {
            try {
              showMore.click();
              await sleep(650);
              const refreshed = art.querySelector('[data-testid="tweetText"]');
              if (refreshed && refreshed.innerText.length >= text.length) {
                text = refreshed.innerText;
              }
            } catch {
              truncatedNote = ' [truncado]';
            }
          }
        }

        collected.set(tweetId, {
          id: `x:${tweetId}`,
          rawId: tweetId,
          source: sourceKey,
          platform: 'X',
          author: author.trim(),
          datetime: dtIso,
          url,
          title: '',
          text: sanitizeText(text, 900) + truncatedNote,
          extra: [],
        });
      }

      if (reachedSeen || consecutiveOld >= CONSECUTIVE_OLD_LIMIT) break;

      if (collected.size === lastCount) {
        noGrowthRounds++;
        if (noGrowthRounds >= 5 && step >= 6) break;
      } else {
        noGrowthRounds = 0;
        lastCount = collected.size;
      }

      // Scroll suave ~82% de ventana para no saltarse tweets del virtual DOM de X.
      window.scrollBy({ top: Math.floor(window.innerHeight * 0.82), behavior: 'smooth' });
      await humanPause(1150, 1750);
    }

    return Array.from(collected.values());
  }

  // --- CAPTURADOR PARA REDDIT (Nuevo shreddit-post + Old Reddit) ---
  function readRedditPostsFromDOM() {
    const out = [];
    // Caso 1: Reddit moderno (web components <shreddit-post>)
    const shredditPosts = document.querySelectorAll('shreddit-post');
    if (shredditPosts.length > 0) {
      shredditPosts.forEach((el) => {
        const permalink = el.getAttribute('permalink') || '';
        const id = el.getAttribute('id') || permalink;
        const title = el.getAttribute('post-title') || '';
        const dtIso = el.getAttribute('created-timestamp') || '';
        const author = el.getAttribute('author') || '';
        const score = el.getAttribute('score') || '0';
        const comments = el.getAttribute('comment-count') || '0';
        const isPinned =
          el.hasAttribute('is-stickied') ||
          el.getAttribute('stickied') === 'true' ||
          !!el.querySelector('[icon-name="pin-fill"]');
        const bodyPreview = (el.querySelector('[slot="text-body"]')?.innerText || '').trim();
        if (permalink && dtIso) {
          out.push({ id, permalink, title, dtIso, author, score, comments, isPinned, bodyPreview });
        }
      });
      return out;
    }

    // Caso 2: Old Reddit (old.reddit.com)
    document.querySelectorAll('.thing.link').forEach((el) => {
      const id = el.getAttribute('data-fullname') || '';
      const permalink = el.getAttribute('data-permalink') || '';
      const title = el.querySelector('a.title')?.textContent?.trim() || '';
      const dtIso = el.querySelector('time[datetime]')?.getAttribute('datetime') || '';
      const author = el.getAttribute('data-author') || '';
      const score = el.getAttribute('data-score') || '0';
      const comments = el.getAttribute('data-comments-count') || '0';
      const isPinned = el.classList.contains('stickied');
      if (permalink && dtIso) {
        out.push({ id, permalink, title, dtIso, author, score, comments, isPinned, bodyPreview: '' });
      }
    });
    return out;
  }

  // Usa la sesión del Firefox logueado para leer cuerpo + top 3 comentarios humanos (sin bots/GIFs).
  async function enrichRedditPost(permalink) {
    try {
      const cleanPath = permalink.replace(/\/+$/, '');
      const url = `${location.origin}${cleanPath}.json?limit=12&sort=top`;
      const resp = await fetch(url, { credentials: 'include' });
      if (!resp.ok) return null;
      const json = await resp.json();
      const postData = json?.[0]?.data?.children?.[0]?.data || {};
      const selftext = sanitizeText(postData.selftext || '', 600);
      const commentNodes = json?.[1]?.data?.children || [];
      const topComments = [];
      for (const node of commentNodes) {
        if (node.kind !== 't1' || !node.data) continue;
        if (isNoiseComment(node.data.author, node.data.body)) continue;
        const cBody = sanitizeText(node.data.body || '', 260);
        if (!cBody) continue;
        topComments.push(`u/${node.data.author} (${node.data.score}↑): ${cBody}`);
        if (topComments.length >= 3) break;
      }
      return { selftext, topComments };
    } catch {
      return null;
    }
  }

  async function captureReddit(cutoffMs, srcState, strictFilter, setStatus, shouldStop) {
    const sourceKey = getSourceKey();
    const isTopSorted = /\/top\b/i.test(location.pathname);
    const isFitGirl = sourceKey === 'reddit:r/fitgirlrepack';
    const maxScrolls = isTopSorted ? MAX_SCROLLS_REDDIT_TOP : MAX_SCROLLS_REDDIT_NEW;
    const seenIds = new Set((srcState && srcState.seenIds) || []);
    const collected = new Map();
    let consecutiveOld = 0;
    let reachedSeen = false;

    for (let step = 0; step < maxScrolls; step++) {
      if (shouldStop()) break;
      if (isFitGirl && collected.size >= MAX_FITGIRL_POSTS) break;
      setStatus(`Reddit (${isTopSorted ? 'top' : 'new'}) · paso ${step + 1}/${maxScrolls} · relevantes: ${collected.size}`);

      const posts = readRedditPostsFromDOM();
      for (const p of posts) {
        if (shouldStop()) break;
        if (isFitGirl && collected.size >= MAX_FITGIRL_POSTS) break;
        const dtMs = new Date(p.dtIso).getTime();

        // Solo frenamos por orden temporal en feeds cronológicos (/new/); en /top/ solo filtramos por cutoffMs.
        if (!isTopSorted && !p.isPinned && seenIds.has(p.id)) {
          reachedSeen = true;
          break;
        }
        if (!p.isPinned && dtMs < cutoffMs) {
          if (isTopSorted) continue;
          consecutiveOld++;
          if (consecutiveOld >= CONSECUTIVE_OLD_LIMIT) break;
          continue;
        }
        if (!p.isPinned && !isTopSorted) consecutiveOld = 0;

        if (collected.has(p.id)) continue;

        if (isFitGirl && RE_FITGIRL_MEME.test(p.title || '')) {
          continue;
        }

        const combined = `${p.title} ${p.bodyPreview}`;
        if (strictFilter && !passesTopicFilter(combined, sourceKey)) continue;

        collected.set(p.id, {
          id: `reddit:${p.id}`,
          rawId: p.id,
          source: sourceKey,
          platform: 'Reddit',
          author: p.author ? `u/${p.author}` : '',
          datetime: p.dtIso,
          url: `https://www.reddit.com${p.permalink}`,
          permalink: p.permalink,
          title: sanitizeText(p.title, 200),
          text: sanitizeText(p.bodyPreview, 500),
          meta: `${p.score}↑ · ${p.comments} com.`,
          extra: [],
        });
      }

      if (!isTopSorted && (reachedSeen || consecutiveOld >= CONSECUTIVE_OLD_LIMIT)) break;
      if (isFitGirl && collected.size >= MAX_FITGIRL_POSTS) break;
      window.scrollBy({ top: Math.floor(window.innerHeight * 0.9), behavior: 'smooth' });
      await humanPause(1100, 1650);
    }

    // Enriquecimiento suave (máx. 10 hilos, con pausa de 1.1s entre cada uno).
    const items = Array.from(collected.values());
    const toEnrich = items.slice(0, MAX_REDDIT_DETAIL_FETCH);
    for (let i = 0; i < toEnrich.length; i++) {
      if (shouldStop()) break;
      setStatus(`Reddit · leyendo detalles ${i + 1}/${toEnrich.length}…`);
      const detail = await enrichRedditPost(toEnrich[i].permalink);
      if (detail) {
        if (detail.selftext && detail.selftext.length > toEnrich[i].text.length) {
          toEnrich[i].text = detail.selftext;
        }
        toEnrich[i].extra = detail.topComments;
      }
      await sleep(1100);
    }

    return items.map(({ permalink, ...rest }) => rest);
  }

  // --- GENERACIÓN DE MARKDOWN LIMPIO PARA CHAT / OPS/INBOX.MD ---
  function formatBasketMarkdown(items) {
    const nowIso = new Date().toISOString().replace(/\.\d+Z$/, 'Z');
    const grouped = {};
    for (const it of items) {
      if (!grouped[it.source]) grouped[it.source] = [];
      grouped[it.source].push(it);
    }
    const lines = [
      `# MetalWatch-VI Manual Radar Capture`,
      `- **Capturado (UTC):** \`${nowIso}\` · **Items:** ${items.length}`,
      `- **Política:** solo texto técnico; enlaces de descargas/repacks censurados automáticamente.`,
      '',
    ];
    for (const [source, list] of Object.entries(grouped)) {
      list.sort((a, b) => new Date(b.datetime) - new Date(a.datetime));
      lines.push(`## ${source} (${list.length})`);
      for (const it of list) {
        const dtShort = (it.datetime || '').replace(/\.\d+Z$/, 'Z');
        const head = it.title
          ? `- **${it.title}** (${dtShort}${it.meta ? ` · ${it.meta}` : ''} · ${it.author}) — ${it.url}`
          : `- **${it.author || source}** (${dtShort}) — ${it.url}`;
        lines.push(head);
        if (it.text) lines.push(`  > ${it.text}`);
        if (it.extra && it.extra.length) {
          for (const c of it.extra) lines.push(`  - *Top comment:* ${c}`);
        }
      }
      lines.push('');
    }
    return lines.join('\n');
  }

  // --- INTERFAZ FLOTANTE DISCRETA (ESTILO METALWATCH-VI) ---
  let running = false;
  let stopFlag = false;
  let lastUrl = location.href;

  function mountUI() {
    if (document.getElementById('mw-clipper-root')) return;

    const style = document.createElement('style');
    style.textContent = `
      #mw-clipper-root {
        position: fixed; right: 16px; bottom: 16px; z-index: 2147483647;
        font-family: -apple-system, BlinkMacSystemFont, 'Inter', system-ui, sans-serif;
        color: #f4f4f8; font-size: 12px;
      }
      #mw-clipper-pill {
        background: #111119; color: #f4f4f8; border: 1px solid rgba(236,72,153,0.55);
        border-radius: 999px; padding: 8px 14px; font-weight: 800; cursor: pointer;
        box-shadow: 0 8px 26px rgba(0,0,0,0.45); display: flex; align-items: center; gap: 7px;
      }
      #mw-clipper-dot {
        width: 8px; height: 8px; border-radius: 50%;
        background: linear-gradient(90deg, #8b5cf6, #ec4899, #fb923c);
      }
      #mw-clipper-panel {
        width: 296px; background: #111119; border: 1px solid rgba(255,255,255,0.14);
        border-radius: 14px; padding: 14px; box-shadow: 0 18px 46px rgba(0,0,0,0.62);
        display: none; flex-direction: column; gap: 10px;
      }
      #mw-clipper-panel.open { display: flex; }
      .mw-head { display: flex; justify-content: space-between; align-items: center; }
      .mw-brand { font-weight: 900; font-size: 13px; letter-spacing: -0.02em; }
      .mw-brand span { color: #ec4899; }
      .mw-min { background: none; border: none; color: #a5a5bc; cursor: pointer; font-size: 15px; }
      .mw-src { font-family: ui-monospace, Menlo, monospace; font-size: 11px; color: #a5a5bc; background: #181826; padding: 6px 8px; border-radius: 8px; }
      .mw-row { display: flex; gap: 6px; align-items: center; }
      .mw-seg {
        flex: 1; background: #181826; border: 1px solid rgba(255,255,255,0.1);
        color: #a5a5bc; border-radius: 8px; padding: 5px 4px; font-size: 11px; font-weight: 700; cursor: pointer;
      }
      .mw-seg.active { background: rgba(236,72,153,0.18); border-color: #ec4899; color: #fff; }
      .mw-btn {
        width: 100%; border: none; border-radius: 9px; padding: 9px 10px; font-weight: 800;
        font-size: 12px; cursor: pointer; color: #fff;
        background: linear-gradient(90deg, #8b5cf6, #ec4899, #fb923c);
      }
      .mw-btn:disabled { opacity: 0.55; cursor: wait; }
      .mw-btn.sec { background: #1a1a28; border: 1px solid rgba(255,255,255,0.14); color: #e4e4f0; font-weight: 700; }
      .mw-btn.danger { background: rgba(248,113,113,0.14); border: 1px solid rgba(248,113,113,0.35); color: #fca5a5; }
      .mw-status { font-family: ui-monospace, Menlo, monospace; font-size: 11px; color: #34d399; min-height: 15px; }
      .mw-chk { display: flex; align-items: center; gap: 6px; color: #a5a5bc; font-size: 11px; cursor: pointer; }
    `;
    document.head.appendChild(style);

    const root = document.createElement('div');
    root.id = 'mw-clipper-root';
    root.innerHTML = `
      <button id="mw-clipper-pill" type="button">
        <span id="mw-clipper-dot"></span><span>MW</span><span id="mw-pill-count">0</span>
      </button>
      <div id="mw-clipper-panel">
        <div class="mw-head">
          <div class="mw-brand">MetalWatch <span>VI</span> Clipper</div>
          <button class="mw-min" id="mw-close" title="Minimizar">✕</button>
        </div>
        <div class="mw-src" id="mw-src-info">Detectando fuente…</div>
        <div class="mw-row">
          <button class="mw-seg" data-win="since_last">Última</button>
          <button class="mw-seg" data-win="6">6h</button>
          <button class="mw-seg" data-win="12">12h</button>
          <button class="mw-seg" data-win="24">24h</button>
        </div>
        <label class="mw-chk">
          <input type="checkbox" id="mw-strict" checked>
          <span>Filtrar ruido (solo ports VI / Mac / PS5 / DMCA)</span>
        </label>
        <button class="mw-btn" id="mw-run">Capturar esta página</button>
        <div class="mw-status" id="mw-status">Listo.</div>
        <div class="mw-row">
          <button class="mw-btn sec" id="mw-copy">Copiar cesta (0)</button>
          <button class="mw-btn danger" id="mw-clear" style="width:auto;padding:9px 11px;" title="Vaciar">🗑</button>
        </div>
        <button class="mw-btn sec" id="mw-open-all">Abrir las 4 fuentes en pestañas</button>
      </div>
    `;
    document.body.appendChild(root);

    const pill = root.querySelector('#mw-clipper-pill');
    const panel = root.querySelector('#mw-clipper-panel');
    const srcInfo = root.querySelector('#mw-src-info');
    const statusEl = root.querySelector('#mw-status');
    const runBtn = root.querySelector('#mw-run');
    const copyBtn = root.querySelector('#mw-copy');
    const clearBtn = root.querySelector('#mw-clear');
    const openAllBtn = root.querySelector('#mw-open-all');
    const pillCount = root.querySelector('#mw-pill-count');
    const strictChk = root.querySelector('#mw-strict');

    let selectedWin = GM_getValue(STORE_WINDOW, 'since_last');

    function syncUI() {
      const basket = loadBasket();
      const srcKey = getSourceKey();
      const state = loadSourceState()[srcKey];
      pillCount.textContent = String(basket.length);
      copyBtn.textContent = `Copiar cesta (${basket.length})`;
      srcInfo.textContent = `${srcKey} · última: ${fmtRel(state?.lastCapturedIso)}`;
      root.querySelectorAll('.mw-seg').forEach((b) => {
        b.classList.toggle('active', b.dataset.win === selectedWin);
      });
    }

    pill.addEventListener('click', () => {
      pill.style.display = 'none';
      panel.classList.add('open');
      syncUI();
    });
    root.querySelector('#mw-close').addEventListener('click', () => {
      panel.classList.remove('open');
      pill.style.display = 'flex';
      syncUI();
    });

    root.querySelectorAll('.mw-seg').forEach((b) => {
      b.addEventListener('click', () => {
        selectedWin = b.dataset.win;
        GM_setValue(STORE_WINDOW, selectedWin);
        syncUI();
      });
    });

    openAllBtn.addEventListener('click', () => {
      for (const u of RADAR_URLS) {
        GM_openInTab(u, { active: false, insert: true });
      }
      statusEl.textContent = '4 pestañas abiertas en segundo plano.';
    });

    clearBtn.addEventListener('click', () => {
      saveBasket([]);
      statusEl.textContent = 'Cesta vaciada.';
      syncUI();
    });

    copyBtn.addEventListener('click', () => {
      const basket = loadBasket();
      if (!basket.length) {
        statusEl.textContent = 'La cesta está vacía.';
        return;
      }
      const md = formatBasketMarkdown(basket);
      GM_setClipboard(md, 'text');
      statusEl.textContent = `Copiado (${basket.length} items). Haz Cmd+V en el chat o Radar.`;
    });

    runBtn.addEventListener('click', async () => {
      if (running) {
        stopFlag = true;
        statusEl.textContent = 'Deteniendo…';
        return;
      }
      const site = getSiteType();
      if (!site) return;

      running = true;
      stopFlag = false;
      runBtn.textContent = 'Parar captura';
      const srcKey = getSourceKey();
      const allState = loadSourceState();
      const srcState = allState[srcKey] || {};
      const cutoffMs = computeCutoff(selectedWin, srcState);
      const setStatus = (msg) => { statusEl.textContent = msg; };

      try {
        window.scrollTo({ top: 0, behavior: 'smooth' });
        await sleep(500);

        const found =
          site === 'x'
            ? await captureX(cutoffMs, srcState, strictChk.checked, setStatus, () => stopFlag)
            : await captureReddit(cutoffMs, srcState, strictChk.checked, setStatus, () => stopFlag);

        // Fusionar con la cesta compartida deduplicando por id único.
        const basket = loadBasket();
        const map = new Map(basket.map((it) => [it.id, it]));
        let added = 0;
        for (const it of found) {
          if (!map.has(it.id)) added++;
          map.set(it.id, it);
        }
        saveBasket(Array.from(map.values()));

        // Actualizar memoria de última captura + últimos 60 IDs vistos de esta fuente.
        const prevIds = Array.isArray(srcState.seenIds) ? srcState.seenIds : [];
        const newIds = found.map((x) => x.rawId).filter(Boolean);
        allState[srcKey] = {
          lastCapturedIso: new Date().toISOString(),
          seenIds: Array.from(new Set([...newIds, ...prevIds])).slice(0, 60),
        };
        saveSourceState(allState);

        statusEl.textContent = `OK: +${added} nuevos (${found.length} en ventana).`;
      } catch (err) {
        statusEl.textContent = `Error: ${err.message || err}`;
      } finally {
        running = false;
        stopFlag = false;
        runBtn.textContent = 'Capturar esta página';
        syncUI();
      }
    });

    syncUI();
    // Detecta navegación SPA en X/Reddit para refrescar la fuente actual sin recargar.
    setInterval(() => {
      if (location.href !== lastUrl) {
        lastUrl = location.href;
        syncUI();
      }
    }, 1200);
  }

  mountUI();
})();
