// ==UserScript==
// @name         MetalWatch-VI Clipper (X + Reddit)
// @namespace    https://metalwatch-vi.github.io/
// @version      1.9.0
// @description  Captura suave y deduplicada de X (/status/ threads + /search) y Reddit (/search + minería recursiva de dev-comments) para MetalWatch-VI con blindaje anti-DMCA.
// @match        https://x.com/*
// @match        https://twitter.com/*
// @match        https://www.reddit.com/r/*
// @match        https://old.reddit.com/r/*
// @match        https://www.reddit.com/search*
// @match        https://old.reddit.com/search*
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_setClipboard
// @grant        GM_openInTab
// @run-at       document-idle
// ==/UserScript==

/*
 * ============================================================================
 * ARQUITECTURA Y DECISIONES DE DISEÑO (v1.4.0)
 * ============================================================================
 * 1. POR QUÉ USERSCRIPT EN FIREFOX (VIOLENTMONKEY) Y NO SCRAPER PYTHON:
 *    - Reddit cerró sus RSS públicos el 13-nov-2026 y bloquea APIs sin login (403/429).
 *    - X bloquea scraping externo sin API de pago.
 *    - Leer el DOM real del Firefox logueado a ritmo humano (~1.1-1.7s) evita captchas/baneos.
 *
 * 2. CORRECCIONES CRÍTICAS EN X (v1.4.0):
 *    - Cuentas curadas (@malexc_ai, @4lwayz_): ya están filtradas por origen; exigir "GTA 6"
 *      o "VIctory" en cada tweet descartaba >80% de avisos breves ("20 FPS en M5 Pro").
 *    - Quote Tweets + Link Cards + URLs técnicas: se leen TODOS los tweetText y card.wrapper.
 *    - "Leer más / Show more / Mostra'n més": se despliega ANTES de filtrar (polling hasta 1.8s)
 *      solo si es botón in-place; si es enlace <a> externo, marca [truncado] sin salir del perfil.
 *    - Reposts: su <time> es del tweet original; nunca cuentan para consecutiveOld ni cortan el loop.
 *    - seenIds solo frena en modo "since_last" (en 6h/12h/24h siempre reescanea la ventana elegida).
 *
 * 3. CORRECCIONES CRÍTICAS EN REDDIT (v1.4.0):
 *    - r/macgaming -> SIEMPRE /new/ (poco volumen, caza tests frescos con pocos votos) + términos
 *      autocensurados ("Xbox Series dump", "D3DMetal 4", "leaked console build").
 *    - r/FitGirlRepack -> SIEMPRE /top/?t=day (volumen altísimo; la comunidad filtra spam).
 *      Exige señal técnica real (no basta decir "GTA 6") y descarta flairs Meme/Humor/Shitpost.
 *    - En feeds /top/ con modo "Última", usa suelo de 24h + exclusión por seenIds (200 IDs) para
 *      NO perder hilos publicados justo antes de tu pasada anterior que luego explotan en votos.
 *    - Prioriza el enriquecimiento de comentarios (.json) ordenando por upvotes descendente y
 *      captura content-href (enlaces directos a GitHub/PortWatch) pasando siempre el filtro anti-DMCA.
 * ============================================================================
 */

(function () {
  'use strict';

  // --- CONFIGURACIÓN PRINCIPAL ---
  const CORE_RADAR_URLS = [
    'https://x.com/malexc_ai',
    'https://x.com/0xjohnny/with_replies',
    'https://x.com/0xrif0/with_replies',
    'https://www.reddit.com/r/macgaming/new/',
    'https://www.reddit.com/r/FitGirlRepack/top/?t=day',
  ];

  const DEEP_HUNT_URLS = [
    'https://x.com/JasonBotterill',
    'https://x.com/Annunziatabor',
    'https://x.com/Sentaxic',
    `https://x.com/search?q=${encodeURIComponent('("GTA 6" OR "GTA VI" OR "GTA6") ("Mac" OR "macOS" OR "Apple Silicon" OR "Metal") (fps OR port OR running OR ARM64 OR Rosetta OR D3DMetal OR MetalFX) -filter:retweets')}&f=live`,
    `https://x.com/search?q=${encodeURIComponent('("BareMetalVI" OR "macbox-gdk" OR "StrongMetal" OR "ForjaVI" OR "3r1-MetalBridge" OR "Mullion" OR "florida_boot" OR "d3d12_metal") -filter:retweets')}&f=live`,
  ];

  // Cuentas X ya curadas para la escena VI/Mac/PS5: capturamos posts y respuestas técnicas sin exigir keywords rígidas.
  const CURATED_X_SOURCES = new Set([
    'x:@malexc_ai',
    'x:@0xjohnny',
    'x:@0xrif0',
    'x:@annunziatabor',
    'x:@sentaxic',
    'x:@4lwayz_',
    'x:@jasonbotterill',
    'x:@sudomota',
    'x:@whosbasch',
    'x:@fruvss',
  ]);

  // Límites suaves de scroll y enriquecimiento para simular lectura humana.
  const MAX_SCROLLS_X = 40;
  const MAX_SCROLLS_REDDIT_NEW = 35;
  const MAX_SCROLLS_REDDIT_TOP = 16;
  const CONSECUTIVE_OLD_LIMIT = 3;
  const MAX_REDDIT_DETAIL_FETCH = 8;  // Máximo de hilos (los más votados) a enriquecer con cuerpo + top 2 comentarios
  const MAX_FITGIRL_POSTS = 12;       // Tope de hilos técnicos de FitGirlRepack por pasada
  const MAX_SEEN_IDS = 200;           // Memoria por fuente para evitar duplicados en /top/?t=day

  // Claves de almacenamiento compartido entre pestañas en Violentmonkey.
  const STORE_BASKET = 'mw_clipper_basket_v1';
  const STORE_STATE = 'mw_clipper_source_state_v1';
  const STORE_WINDOW = 'mw_clipper_default_window_v1';

  // --- FILTROS TEMÁTICOS POR TIPO DE FUENTE + ANTI-MEME ---
  // Nivel 1: proyectos, forks/devs conocidos y términos inequívocos de escena VI/Mac/PS5.
  const RE_PRIMARY =
    /\b(gta\s*(6|vi|six)|gtavi|grand\s+theft\s+auto\s*(6|vi)|leonida|port\s*gellhorn|vi?ctory|native-victory|scarlettmac|scarlett\s*x|macbox|macbox-?gdk|gdkrt|forjavi|vivid|darner|pengvin|xcl-?mac|xcl\b|xenora|xsxemu|kytyps5|kyty\b|anyps5|metaspero|portwatch|metalwatch|belobug|avatarmanz|dexnom|cgbj|halfwave\d*|solarthis|64bitmango|arnaldocarpi|mar[eé]\b|baremetal|metalvi|aoody743|3r1|deya012|shitisix|jussisma|anastasiskon|froziiik|ottco|cherrypicker|aeroup|betterxen|vilauncher|viportlive|vicehex|veyra|whiplash|hotscarlett|hotdaduska|kelvaroq|lobomfz|vilocity|klbf|notnozy|darkworldhm|doomsday|suri\b|sixm\b|axellito|stas\b|oplite|firme|shadowdog|rorodev|megafork|xyon|n37-fresh|ppsa38500|gtahub|codefloe|git\.gay|6stars|percy6stars|sixng|wave64|rdna\s*2|gfx10|foxhound|marvisak|pragyaangaur|lakshansivakumar|paveledits|trustno1-coder|ahmet-dedeler|libmetalirconverter|winemetal|victorymetal|mach_vm_remap|d3dmetal\s*[34]?|metvl|florida_boot|gmac|zarexdevs|cloverfield11|madeira|anyps5-osx|rinnecoder|x64-arm64-aot|applepickervi|3r1-native-metal|klbf-lab|leonida-macos-status|sudomota|whosbasch|fruvss|jasonbotterill|ok_bite_67|rtfm_pls|zachshallbetter|salttoe6928|cametallayer|d3d12_metal|0xjohnny|0xjohnnydev|johnnyfranks|0xrif0|sentaxic|annunziatabor|devkingsos|yomariano|pumpinator|aronsz26|victory_gpu|macbox_gpu|victory_host|strongmetal|metalbridge|3r1-metalbridge|mullion|radicle|vine-m5-metal|neitsab_fr|niviniyahi|sharpemu)\b/i;

  // Extra específico para r/macgaming (captura hilos que evitan escribir "GTA 6" por moderación/DMCA).
  const RE_MACGAMING_EXTRA =
    /\b(xbox\s*series|series\s*[sx]\s*(dump|build|emu|port|profile)|ps5\s*(dump|build|emu|port)|leaked\s*(console|xbox|ps5|build|game)|vice\s*city|race\s+and\s+chase|most\s+hyped\s+game|2026\s+open[- ]world|recompil(er|ation)|native\s+metal\s+port|direct\s+to\s+metal|shader\s+refusal|mesh\s+shader|winemetal|victorymetal|metal\s+shader\s+converter|mach_vm_remap|zero[- ]copy|dstorage|directstorage|static\s+recomp|cametallayer|d3d12_metal|florida_boot)\b/i;

  // Para r/FitGirlRepack NO basta decir "GTA 6": exigimos señal técnica/port/Mac/PS5/DMCA real.
  const RE_FITGIRL_TECH =
    /\b(vi?ctory|native-victory|scarlettmac|macbox|xcl-?mac|xcl\b|xenora|xsxemu|kytyps5|kyty\b|anyps5|portwatch|belobug|avatarmanz|dexnom|cgbj|halfwave\d*|solarthis|64bitmango|arnaldocarpi|notnozy|darkworldhm|doomsday|shadowdog|ppsa38500|gtahub|foxhound|marvisak|pragyaangaur|lakshansivakumar|paveledits|trustno1-coder|apple\s*silicon|macos|mac\s*mini|macbook|metal\b|metalfx|d3dmetal|moltenvk|rosetta|arm64|crossover|gptk|m[1-6]\s*(pro|max|ultra|air)?|ps5|xbox\s*series|dmca|takedown|github|mirror|fork|commit|pr\s*#\d+|fps|playable|shader|wave64|bvh|recompil|emulat|benchmark|lighting|vram|unified\s*ram|world\s*heap|metvl|gmac|madeira|florida_boot|cametallayer|d3d12_metal|libmetalirconverter)\b/i;

  // Nivel 2 genérico (para perfiles X no curados u otros subreddits).
  const RE_CTX_A = /\b(ps5\s*dump|xbox\s*series|recompil|compatibilit|emulat|dmca|takedown|rockstar|take-?two|private\s+build|wine|d3dmetal|moltenvk|shader\s*conv)\b/i;
  const RE_CTX_B = /\b(vi\b|vice\s*city|apple\s*silicon|macos|metal\b|m[1-6]\s*(pro|max|ultra|air)?|crossover|gptk|arm64|rosetta)\b/i;

  // Respuestas de desarrolladores en hilos /status/ de X y comentarios de Reddit con señal técnica.
  const MAC_DEV_REPLY_RE =
    /\b(m[1-6]|fps|\d+\s*ms\b|\d+\s*gb|metal|arm64|rosetta|wine|d3dmetal|moltenvk|github\.com|gitlab\.com|codefloe\.com|gtahub\.st|git\.gay|private|repo|build|fork|shader|oom|mip|bvh|wave64|florida_boot|macbox|gdkrt|forjavi|vivid|strongmetal|metalbridge|mullion|radicle|darner)\b/i;
  const RE_COMMENT_DEV_SIGNAL =
    /\b(static\s*recomp|native\s*metal|arm64|github\.com|gitlab\.com|codefloe\.com|gtahub\.st|d3dmetal|moltenvk|libmetalirconverter|m[1-6]\s*(?:pro|max|ultra|air|\d+\s*gb)|working\s+on\s+(?:a|the)|my\s+own\s+private|private\s+(?:build|fork|port|repo)|florida_boot|ppsa38500|3r1|baremetal|strongmetal|metalbridge|mullion|radicle|macbox-?gdk|gdkrt|forjavi|vivid)\b/i;

  // Filtro específico para cuentas X curadas (incluye respuestas técnicas en /with_replies).
  const RE_X_CURATED_KEEP =
    /\b(gta|leonida|vi?ctory|portwatch|metalwatch|apple\s*silicon|macos|mac\b|metal\b|metalfx|d3dmetal|moltenvk|ps5|xbox|series\s*[sx]|fps|\d+\s*ms\b|\d+\s*gb|frame\s*gen|ray\s*trac|dxr|vram|unified|whiplash|foxhound|hotscarlett|op-?lite|vilauncher|sparkiv|vicehex|kyty|anyps5|dmca|takedown|rtx\s*\d{4}|rx\s*\d{4}|m[1-6]\b|shader|recompil|benchmark|metvl|gmac|madeira|florida_boot|cametallayer|d3d12_metal|arm64|rosetta|macbox|gdkrt|forjavi|vivid|darner|pengvin|baremetal|applepicker|3r1|winemetal|victorymetal|victory_gpu|macbox_gpu|victory_host|mip|oom|bvh|wave64|fork|repo|commit|pr\s*#\d+|github\.com|gitlab\.com|codefloe\.com|gtahub\.st|git\.gay|0xjohnny|0xjohnnydev|johnnyfranks|0xrif0|sentaxic|strongmetal|metalbridge|mullion|radicle|vine-m5-metal|neitsab_fr|niviniyahi|sharpemu)\b/i;
  const RE_X_OFFTOPIC =
    /\b(qwen\s*code|cogact|hugging\s*face|arena\s*detection|inkling\s*2|glm[-\s]?\d|minimax\s*m\d|terminal-bench|vals\s*index|ppl\/sptm|backbone\s*neo|facebook\s+account|good\s+night|time\s+to\s+get\s+some\s+sleep|i\s+meant\s+today\s+when\s+i\s+wake)\b/i;

  // Anti-meme / anti-spam para Reddit (r/FitGirlRepack y r/macgaming).
  const RE_NOISE_FLAIR = /\b(meme|humor|humour|shitpost|joke|funny|fluff|rant)\b/i;
  const RE_FITGIRL_MEME =
    /\b(banned|crazy theory|water supply|shower away|obsessed|cover for|cuckstar|sleep to skip|imagine if|eat his own|when does this guy|third protagonist|popcorn|meme|shitpost|fever dream|repack\s+when|when\s+repack|is\s+it\s+safe|false\s+positive|antivirus|torrent\s+link|download\s+link|magnet\s+link|where\s+to\s+download|can\s+we\s+ban|can\s+we\s+stop|don't\s+give\s+a\s+fuck|groyper|ddr3|13\s+months\s+left|john\s+ram|potato\s+build|the\s+truth\s+about|runs\s+worse\s+than)\b/i;
  const RE_MACGAMING_NOISE =
    /\b(powerbook\s+3400|in\s+firefox|iphone\s+18|without\s+a\s+license|god\s+of\s+war|overlord\s+in\s+hd|rickroll)\b/i;

  // Patrones prohibidos (blindaje anti-DMCA): jamás copiamos enlaces de descargas, torrents o repacks.
  const RE_FORBIDDEN_LINK =
    /(magnet:|torrent|1337x|rutracker|fitgirl-repacks\.site|dodi-repacks|fuckingfast|gofile\.io|mega\.nz|mediafire|pixeldrain|buzzheavier|qiwi\.gg|1fichier|rapidgator|anonfiles|\.pkg\b|\.exe\b|\.iso\b)/i;

  // Dominios técnicos que sí queremos preservar si aparecen como enlace en Reddit/X.
  const RE_TECH_URL = /^https?:\/\/(?:github\.com|gist\.github\.com|gitlab\.com|codeberg\.org|codefloe\.com|git\.gay|git\.gtahub\.st|radicle\.network|portwatch-vi\.xyz|doesleonidaboot\.com|metalwatch-vi\.github\.io|x\.com|twitter\.com|www\.reddit\.com|old\.reddit\.com)\//i;

  // --- UTILIDADES ---
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const humanPause = (minMs = 1100, maxMs = 1750) =>
    sleep(minMs + Math.floor(Math.random() * (maxMs - minMs)));

  function sanitizeText(raw, maxLen = 700) {
    if (!raw) return '';
    // Censura enlaces potencialmente DMCA/piratería antes de guardar cualquier texto.
    let txt = String(raw)
      .replace(/https?:\/\/\S+/gi, (url) => (RE_FORBIDDEN_LINK.test(url) ? '[link-removed-dmca]' : url))
      .replace(/magnet:\?\S+/gi, '[magnet-removed-dmca]')
      .replace(/\s+/g, ' ')
      .trim();
    if (txt.length > maxLen) txt = txt.slice(0, maxLen - 1).trim() + '…';
    return txt;
  }

  function sanitizeTechLink(rawUrl) {
    if (!rawUrl || typeof rawUrl !== 'string') return '';
    const u = rawUrl.trim();
    if (!/^https?:\/\//i.test(u)) return '';
    if (RE_FORBIDDEN_LINK.test(u)) return '';
    return RE_TECH_URL.test(u) ? u : '';
  }

  function passesTopicFilter(text, sourceKey) {
    if (!text) return false;
    if (sourceKey === 'reddit:r/macgaming') {
      return RE_PRIMARY.test(text) || RE_MACGAMING_EXTRA.test(text);
    }
    if (sourceKey.startsWith('reddit:r/fitgirlrepack')) {
      return RE_FITGIRL_TECH.test(text);
    }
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

  function getRedditSortMode() {
    if (/\/comments\//i.test(location.pathname)) return 'thread';
    const qs = new URLSearchParams(location.search || '');
    const sortParam = (qs.get('sort') || '').toLowerCase();
    if (/\/new\b/i.test(location.pathname) || sortParam === 'new') return 'new';
    if (/\/top\b/i.test(location.pathname) || sortParam === 'top') return 'top';
    if (/\/rising\b/i.test(location.pathname) || sortParam === 'rising') return 'rising';
    if (/\/search\b/i.test(location.pathname)) return 'search';
    return 'hot';
  }

  // Identificador estable por cuenta/subreddit/búsqueda (ej. "x:@malexc_ai", "reddit:r/macgaming", "reddit:search").
  function getSourceKey() {
    const site = getSiteType();
    const parts = location.pathname.split('/').filter(Boolean);
    if (site === 'x') {
      if (parts[0] === 'search') {
        const qs = decodeURIComponent(location.search || '').toLowerCase();
        if (qs.includes('macbox-gdk') || qs.includes('baremetalvi') || qs.includes('forjavi') || qs.includes('strongmetal') || qs.includes('metalbridge')) return 'x:search:cleanroom';
        if (qs.includes('apple silicon') || qs.includes('gta6') || qs.includes('macos')) return 'x:search:mac';
        return 'x:search';
      }
      const handle = parts[0] ? '@' + parts[0].toLowerCase() : '@home';
      return `x:${handle}`;
    }
    if (site === 'reddit') {
      if (parts[0] === 'r' && parts[1]) {
        const sub = `r/${parts[1].toLowerCase()}`;
        return parts[2] === 'search' ? `reddit:${sub}:search` : `reddit:${sub}`;
      }
      if (parts[0] === 'search') return 'reddit:search';
      return 'reddit:r/unknown';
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

  // --- UTILIDADES ESPECÍFICAS DE X (Quote Tweets, Cards y "Leer más") ---
  function extractTweetText(art) {
    // Lee TODOS los tweetText del artículo: el primero es el tweet principal, el segundo (si existe) es el Quote Tweet.
    const textNodes = Array.from(art.querySelectorAll('[data-testid="tweetText"]'))
      .map((el) => (el.innerText || '').trim())
      .filter(Boolean);

    let combined = textNodes[0] || '';
    if (textNodes.length > 1) {
      combined = combined ? `${combined} | [Quote] ${textNodes.slice(1).join(' | ')}` : `[Quote] ${textNodes.slice(1).join(' | ')}`;
    }

    // Añade texto de tarjeta de enlace (ej. preview de GitHub / PortWatch) si aporta información nueva.
    const cardEl = art.querySelector('[data-testid="card.wrapper"]');
    const cardText = cardEl ? (cardEl.innerText || '').replace(/\s+/g, ' ').trim() : '';
    if (cardText && !combined.toLowerCase().includes(cardText.slice(0, 32).toLowerCase())) {
      combined = combined ? `${combined} | [Card] ${cardText.slice(0, 180)}` : `[Card] ${cardText.slice(0, 180)}`;
    }

    // Preserva menciones visibles a repos/mirrors técnicos si X los abrevió en un enlace.
    const techLinks = [];
    art.querySelectorAll('a[href]').forEach((a) => {
      const visible = (a.innerText || '').trim();
      const href = a.getAttribute('href') || '';
      const candidate = /^https?:\/\//i.test(visible) ? visible : (visible.includes('github.com/') || visible.includes('gitlab.com/') || visible.includes('codefloe.com/') || visible.includes('git.gay/') || visible.includes('git.gtahub.st/') || visible.includes('radicle.network/') || visible.includes('portwatch-vi.xyz/') ? `https://${visible.replace(/^https?:\/\//i, '')}` : href);
      const safe = sanitizeTechLink(candidate);
      if (safe && !combined.includes(safe) && !techLinks.includes(safe)) {
        techLinks.push(safe);
      }
    });
    if (techLinks.length) {
      combined = combined ? `${combined} | [Links] ${techLinks.slice(0, 2).join(' ')}` : `[Links] ${techLinks.slice(0, 2).join(' ')}`;
    }

    return combined.trim();
  }

  function findShowMoreControl(art) {
    const direct = art.querySelector('[data-testid="tweet-text-show-more-link"]');
    if (direct) return direct;
    // Fallback por texto multilingüe (EN / ES / CA) solo sobre <button> para no navegar fuera.
    const buttons = Array.from(art.querySelectorAll('button'));
    return (
      buttons.find((b) => /^(show more|mostrar más|leer más|mostra'n més|mostrar-ne més)$/i.test((b.innerText || '').trim())) ||
      null
    );
  }

  async function tryExpandTweetInline(art, initialLen) {
    const ctrl = findShowMoreControl(art);
    if (!ctrl) return '';
    const isExternalNav =
      ctrl.tagName === 'A' &&
      ctrl.getAttribute('href') &&
      ctrl.getAttribute('href') !== '#' &&
      ctrl.getAttribute('href').includes('/status/');
    if (isExternalNav) {
      return ' [truncado: abrir enlace para texto completo]';
    }
    try {
      ctrl.click();
      // Polling suave hasta ~1.8s porque el payload GraphQL de NoteTweet a veces tarda >650ms.
      for (let i = 0; i < 9; i++) {
        await sleep(200);
        const nowLen = extractTweetText(art).length;
        if (nowLen > initialLen + 15 || !findShowMoreControl(art)) {
          return '';
        }
      }
      return '';
    } catch {
      return ' [truncado]';
    }
  }

  // --- CAPTURADOR PARA X / TWITTER ---
  async function captureX(cutoffMs, windowMode, srcState, strictFilter, setStatus, shouldStop) {
    const sourceKey = getSourceKey();
    const isStatusThread = /\/status\/\d+/.test(location.pathname);
    const isSearchPage = location.pathname.startsWith('/search');
    const isCuratedX = CURATED_X_SOURCES.has(sourceKey);
    // En hilos /status/ no cortamos por seenIds ni por consecutiveOld para capturar respuestas frescas bajo tweets virales antiguos.
    const useSeenBreak = !isStatusThread && windowMode === 'since_last';
    const seenIds = new Set((srcState && srcState.seenIds) || []);
    const collected = new Map();
    const processedIds = new Set();
    const maxScrolls = isStatusThread ? 12 : (isSearchPage ? 15 : MAX_SCROLLS_X);
    let consecutiveOld = 0;
    let reachedSeen = false;
    let stalledScrolls = 0;

    for (let step = 0; step < maxScrolls; step++) {
      if (shouldStop()) break;
      setStatus(`X${isStatusThread ? ' (thread)' : isSearchPage ? ' (search)' : ''} · paso ${step + 1}/${maxScrolls} · encontrados: ${collected.size}`);

      const articles = Array.from(document.querySelectorAll('article[data-testid="tweet"]'));
      for (const art of articles) {
        if (shouldStop()) break;

        // 1. Extraer enlace canónico y ID único del tweet (el primer <time> pertenece al tweet exterior).
        const timeEl = art.querySelector('time[datetime]');
        if (!timeEl) continue; // Promocionados o bloques sin fecha
        const linkEl = timeEl.closest('a[href*="/status/"]');
        const href = linkEl ? linkEl.getAttribute('href') : '';
        const idMatch = href.match(/\/status\/(\d+)/);
        if (!idMatch) continue;
        const tweetId = idMatch[1];
        if (processedIds.has(tweetId)) continue;
        const url = `https://x.com${href.split('?')[0]}`;

        // 2. Detectar si está fijado o es repost (EN / ES / CA).
        const ctxEl = art.querySelector('[data-testid="socialContext"]');
        const ctxText = ctxEl ? ctxEl.textContent || '' : '';
        const isPinned = /\b(pinned|fijad|fixat)\b/i.test(ctxText);
        const isRepost = /(repost|retweet|republica|reposte)/i.test(ctxText);

        // 3. Evaluar fecha y memoria de última pasada.
        const dtIso = timeEl.getAttribute('datetime');
        const dtMs = new Date(dtIso).getTime();

        if (!isPinned && useSeenBreak && seenIds.has(tweetId)) {
          reachedSeen = true;
          break;
        }
        if (Number.isFinite(dtMs) && !isPinned && !isStatusThread && dtMs < cutoffMs) {
          if (isRepost) {
            // Un repost muestra la fecha del tweet original: nunca debe cortar el bucle principal.
            // Solo descartamos reposts de tweets muy antiguos (>48h antes del corte).
            if (dtMs < cutoffMs - 48 * 3600 * 1000) {
              processedIds.add(tweetId);
              continue;
            }
          } else {
            consecutiveOld++;
            if (consecutiveOld >= CONSECUTIVE_OLD_LIMIT) break;
            processedIds.add(tweetId);
            continue;
          }
        }
        if (!isPinned && !isRepost && !isStatusThread) consecutiveOld = 0;

        processedIds.add(tweetId);
        if (collected.has(tweetId)) continue;

        // 4. Leer texto + Quote + Card, y expandir "Leer más" ANTES de filtrar en cuentas curadas/hilos
        //    (evita descartar tweets cuya keyword técnica cae en la segunda mitad plegada).
        let text = extractTweetText(art);
        let truncatedNote = '';
        if (isCuratedX || isStatusThread || !strictFilter || passesTopicFilter(text, sourceKey)) {
          truncatedNote = await tryExpandTweetInline(art, text.length);
          text = extractTweetText(art);
        }

        // 5. Filtro temático: en cuentas X curadas aceptamos posts con señal; en /status/ aceptamos respuestas
        //    que pasen passesTopicFilter o MAC_DEV_REPLY_RE; en /search o perfiles aplicamos passesTopicFilter.
        if (strictFilter) {
          if (isCuratedX && !isStatusThread) {
            if (text.length < 12) continue;
            if (RE_X_OFFTOPIC.test(text) && !RE_X_CURATED_KEEP.test(text)) continue;
            if (!RE_X_CURATED_KEEP.test(text)) continue;
          } else if (isStatusThread || isSearchPage) {
            if (text.length < 8) continue;
            if (!passesTopicFilter(text, sourceKey) && !MAC_DEV_REPLY_RE.test(text)) continue;
          } else if (!passesTopicFilter(text, sourceKey)) {
            continue;
          }
        }

        const authorEl = art.querySelector('[data-testid="User-Name"]');
        const authorRaw = authorEl ? (authorEl.innerText.split('\n')[1] || authorEl.innerText.split('\n')[0] || '') : '';
        const author = `${isRepost ? '[RT] ' : ''}${authorRaw.trim()}`.trim();

        collected.set(tweetId, {
          id: `x:${tweetId}`,
          rawId: tweetId,
          source: sourceKey,
          platform: 'X',
          author,
          datetime: dtIso,
          url,
          title: '',
          text: sanitizeText(text, 1100) + truncatedNote,
          linkUrl: '',
          extra: [],
        });
      }

      if (reachedSeen || consecutiveOld >= CONSECUTIVE_OLD_LIMIT) break;

      // Scroll suave ~82% de ventana; solo paramos por estancamiento si realmente llegamos al fondo.
      const prevY = window.scrollY;
      window.scrollBy({ top: Math.floor(window.innerHeight * 0.82), behavior: 'smooth' });
      await humanPause(1150, 1750);

      if (Math.abs(window.scrollY - prevY) < 20) {
        stalledScrolls++;
        if (stalledScrolls >= 3) break;
      } else {
        stalledScrolls = 0;
      }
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
        const contentHref = el.getAttribute('content-href') || '';
        const flair = (
          el.querySelector('shreddit-post-flair')?.innerText ||
          el.querySelector('[slot="post-flair"]')?.innerText ||
          ''
        ).trim();
        const isPinned =
          el.hasAttribute('is-stickied') ||
          el.getAttribute('stickied') === 'true' ||
          !!el.querySelector('[icon-name="pin-fill"]') ||
          !!el.shadowRoot?.querySelector('[icon-name="pin-fill"]');
        const bodyPreview = (el.querySelector('[slot="text-body"]')?.innerText || '').trim();
        if (permalink && dtIso) {
          out.push({ id, permalink, title, dtIso, author, score, comments, isPinned, bodyPreview, flair, contentHref });
        }
      });
      return out;
    }

    // Caso 2: Old Reddit (old.reddit.com)
    const oldPosts = document.querySelectorAll('.thing.link');
    if (oldPosts.length > 0) {
      oldPosts.forEach((el) => {
        const id = el.getAttribute('data-fullname') || '';
        const permalink = el.getAttribute('data-permalink') || '';
        const title = el.querySelector('a.title')?.textContent?.trim() || '';
        const contentHref = el.querySelector('a.title')?.getAttribute('href') || '';
        const flair = el.querySelector('.linkflairlabel')?.textContent?.trim() || '';
        const dtIso = el.querySelector('time[datetime]')?.getAttribute('datetime') || '';
        const author = el.getAttribute('data-author') || '';
        const score = el.getAttribute('data-score') || '0';
        const comments = el.getAttribute('data-comments-count') || '0';
        const isPinned = el.classList.contains('stickied');
        if (permalink && dtIso) {
          out.push({ id, permalink, title, dtIso, author, score, comments, isPinned, bodyPreview: '', flair, contentHref });
        }
      });
      return out;
    }

    // Caso 3: Reddit /search/ (posts o comentarios cuando no hay <shreddit-post> ni .thing.link)
    const seenSearchLinks = new Set();
    document.querySelectorAll('a[href*="/comments/"]').forEach((a) => {
      try {
        const rawHref = a.getAttribute('href') || '';
        const m = rawHref.match(/(\/r\/[^/]+\/comments\/([a-z0-9]+)\/[^?#]*)/i);
        if (!m) return;
        const permalink = m[1];
        const postId = m[2];
        if (seenSearchLinks.has(postId)) return;
        const container = a.closest('faceplate-tracker, [data-testid="search-post-with-content-preview"], [data-testid="search-comment-unit"], div[role="article"], .search-result') || a.parentElement;
        const title = (a.innerText || a.textContent || '').trim();
        if (!title || title.length < 4) return;
        seenSearchLinks.add(postId);
        const dtEl = container?.querySelector('time[datetime], faceplate-timeago');
        const dtIso = dtEl?.getAttribute('datetime') || dtEl?.getAttribute('ts') || '';
        const bodyPreview = (container?.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 400);
        out.push({
          id: `t3_${postId}`,
          permalink,
          title,
          dtIso,
          author: '',
          score: '0',
          comments: '0',
          isPinned: false,
          bodyPreview,
          flair: '',
          contentHref: '',
        });
      } catch {
        // Ignorar nodos malformados en resultados de búsqueda
      }
    });
    return out;
  }

  // Usa la sesión del Firefox logueado para leer cuerpo + top 2 comentarios + hasta 3 dev-signal comments (profundidad <= 4).
  async function enrichRedditPost(permalink, limit = 40) {
    try {
      const cleanPath = permalink.replace(/\/+$/, '');
      const url = `${location.origin}${cleanPath}.json?limit=${limit}&sort=top`;
      const resp = await fetch(url, { credentials: 'include' });
      if (!resp.ok) return null;
      const json = await resp.json();
      const postData = json?.[0]?.data?.children?.[0]?.data || {};
      const selftext = sanitizeText(postData.selftext || '', 650);
      const extUrl = sanitizeTechLink(postData.url_overridden_by_dest || postData.url || '');
      const commentNodes = json?.[1]?.data?.children || [];
      const topComments = [];
      const devComments = [];
      const seenDev = new Set();

      for (const node of commentNodes) {
        if (node.kind !== 't1' || !node.data) continue;
        if (isNoiseComment(node.data.author, node.data.body)) continue;
        const cBody = sanitizeText(node.data.body || '', 200);
        if (!cBody) continue;
        seenDev.add(`${node.data.id || cBody.slice(0, 40)}`);
        topComments.push(`u/${node.data.author} (${node.data.score}↑): ${cBody}`);
        if (topComments.length >= 2) break;
      }

      function walkComments(nodes, depth) {
        if (!Array.isArray(nodes) || depth > 4 || devComments.length >= 3) return;
        for (const node of nodes) {
          if (devComments.length >= 3) break;
          if (!node || node.kind !== 't1' || !node.data) continue;
          const d = node.data;
          if (!isNoiseComment(d.author, d.body)) {
            const rawBody = String(d.body || '');
            if (RE_COMMENT_DEV_SIGNAL.test(rawBody)) {
              const cBody = sanitizeText(rawBody, 240);
              const cKey = `${d.id || cBody.slice(0, 40)}`;
              if (cBody && !seenDev.has(cKey)) {
                seenDev.add(cKey);
                devComments.push(`u/${d.author} (${d.score}↑): ${cBody}`);
              }
            }
          }
          const replies = d.replies && typeof d.replies === 'object' ? d.replies?.data?.children : null;
          if (replies) walkComments(replies, depth + 1);
        }
      }
      walkComments(commentNodes, 0);

      return {
        selftext,
        extUrl,
        topComments,
        devComments,
        title: sanitizeText(postData.title || '', 200),
        author: postData.author ? `u/${postData.author}` : '',
        dtIso: postData.created_utc ? new Date(postData.created_utc * 1000).toISOString() : '',
        score: postData.score ?? 0,
        comments: postData.num_comments ?? 0,
        flair: postData.link_flair_text || '',
        id: postData.name || postData.id || cleanPath,
      };
    } catch {
      return null;
    }
  }

  async function captureReddit(cutoffMs, windowMode, srcState, strictFilter, setStatus, shouldStop) {
    const sourceKey = getSourceKey();
    const sortMode = getRedditSortMode();

    // Si el usuario está dentro de un hilo /comments/<id>/..., minamos directamente el hilo y su árbol de comentarios.
    if (/\/comments\/[a-z0-9]+/i.test(location.pathname)) {
      setStatus('Reddit (thread) · minando post y dev-comments…');
      const detail = await enrichRedditPost(location.pathname, 80);
      if (!detail) return [];
      const cleanPath = location.pathname.replace(/\/+$/, '');
      return [{
        id: `reddit:${detail.id}`,
        rawId: detail.id,
        source: sourceKey,
        platform: 'Reddit',
        author: detail.author,
        datetime: detail.dtIso || new Date().toISOString(),
        url: `https://www.reddit.com${cleanPath}`,
        linkUrl: detail.extUrl || '',
        title: detail.title,
        text: detail.selftext,
        meta: `${detail.score}↑ · ${detail.comments} com.${detail.flair ? ` · [${detail.flair}]` : ''}`,
        extra: detail.topComments || [],
        devComments: detail.devComments || [],
      }];
    }

    const isSearch = sourceKey.endsWith(':search') || sourceKey === 'reddit:search';
    const isChronological = sortMode === 'new';
    const isFitGirl = sourceKey.startsWith('reddit:r/fitgirlrepack');
    const maxScrolls = isSearch ? 8 : (isChronological ? MAX_SCROLLS_REDDIT_NEW : MAX_SCROLLS_REDDIT_TOP);

    // En /new/ solo frenamos por seenIds cuando windowMode === 'since_last'.
    // En /top/ o /hot/ con 'since_last', usamos suelo de 24h + skip por seenIds para capturar
    // hilos publicados antes de tu pasada anterior que acaban de explotar en votos.
    const useSeenBreak = isChronological && !isSearch && windowMode === 'since_last';
    const skipSeenNonChrono = !isChronological && windowMode === 'since_last';
    const effectiveCutoff = skipSeenNonChrono ? Date.now() - 24 * 3600 * 1000 : cutoffMs;

    const seenIds = new Set((srcState && srcState.seenIds) || []);
    const collected = new Map();
    let consecutiveOld = 0;
    let reachedSeen = false;
    let stalledScrolls = 0;
    let lastDomCount = 0;

    for (let step = 0; step < maxScrolls; step++) {
      if (shouldStop()) break;
      if (isFitGirl && collected.size >= MAX_FITGIRL_POSTS) break;
      setStatus(`Reddit (${sortMode}) · paso ${step + 1}/${maxScrolls} · relevantes: ${collected.size}`);

      const posts = readRedditPostsFromDOM();
      for (const p of posts) {
        if (shouldStop()) break;
        if (isFitGirl && collected.size >= MAX_FITGIRL_POSTS) break;
        const dtMs = new Date(p.dtIso).getTime();

        if (useSeenBreak && !p.isPinned && seenIds.has(p.id)) {
          reachedSeen = true;
          break;
        }
        if (skipSeenNonChrono && seenIds.has(p.id)) {
          continue;
        }
        if (Number.isFinite(dtMs) && !p.isPinned && dtMs < effectiveCutoff) {
          if (!isChronological) continue;
          consecutiveOld++;
          if (consecutiveOld >= CONSECUTIVE_OLD_LIMIT) break;
          continue;
        }
        if (!p.isPinned && isChronological) consecutiveOld = 0;

        if (collected.has(p.id)) continue;

        if (isFitGirl && (RE_NOISE_FLAIR.test(p.flair || '') || RE_FITGIRL_MEME.test(p.title || ''))) {
          continue;
        }
        if (sourceKey === 'reddit:r/macgaming' && RE_MACGAMING_NOISE.test(`${p.title || ''} ${p.bodyPreview || ''}`)) {
          continue;
        }

        const safeLink = sanitizeTechLink(p.contentHref);
        const combined = `${p.title} ${p.flair} ${p.bodyPreview} ${safeLink}`;
        if (strictFilter && !passesTopicFilter(combined, sourceKey)) continue;

        const scoreNum = parseInt(p.score, 10) || 0;
        collected.set(p.id, {
          id: `reddit:${p.id}`,
          rawId: p.id,
          source: sourceKey,
          platform: 'Reddit',
          author: p.author ? `u/${p.author}` : '',
          datetime: p.dtIso,
          url: `https://www.reddit.com${p.permalink}`,
          permalink: p.permalink,
          linkUrl: safeLink,
          scoreNum,
          title: sanitizeText(p.title, 200),
          text: sanitizeText(p.bodyPreview, 500),
          meta: `${p.score}↑ · ${p.comments} com.${p.flair ? ` · [${p.flair}]` : ''}`,
          extra: [],
        });
      }

      if (isChronological && (reachedSeen || consecutiveOld >= CONSECUTIVE_OLD_LIMIT)) break;
      if (isFitGirl && collected.size >= MAX_FITGIRL_POSTS) break;

      const prevY = window.scrollY;
      window.scrollBy({ top: Math.floor(window.innerHeight * 0.9), behavior: 'smooth' });
      await humanPause(1150, 1750);

      if (Math.abs(window.scrollY - prevY) < 20 && posts.length === lastDomCount) {
        stalledScrolls++;
        if (stalledScrolls >= 3) break;
      } else {
        stalledScrolls = 0;
        lastDomCount = posts.length;
      }
    }

    // Prioriza el enriquecimiento (.json) en los hilos con más votos (más señal técnica y comentarios útiles).
    const items = Array.from(collected.values());
    const toEnrich = [...items]
      .sort((a, b) => (b.scoreNum || 0) - (a.scoreNum || 0))
      .slice(0, MAX_REDDIT_DETAIL_FETCH);

    for (let i = 0; i < toEnrich.length; i++) {
      if (shouldStop()) break;
      setStatus(`Reddit · leyendo detalles ${i + 1}/${toEnrich.length}…`);
      const detail = await enrichRedditPost(toEnrich[i].permalink, 40);
      if (detail) {
        if (detail.selftext && detail.selftext.length > toEnrich[i].text.length) {
          toEnrich[i].text = detail.selftext;
        }
        if (detail.extUrl && !toEnrich[i].linkUrl) {
          toEnrich[i].linkUrl = detail.extUrl;
        }
        toEnrich[i].extra = detail.topComments;
        toEnrich[i].devComments = detail.devComments || [];
      }
      await sleep(1100);
    }

    return items.map(({ permalink, scoreNum, ...rest }) => rest);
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
        if (it.linkUrl && it.linkUrl !== it.url) lines.push(`  - *Link:* ${it.linkUrl}`);
        if (it.text) lines.push(`  > ${it.text}`);
        if (it.extra && it.extra.length) {
          for (const c of it.extra) lines.push(`  - *Top comment:* ${c}`);
        }
        if (it.devComments && it.devComments.length) {
          for (const dc of it.devComments) lines.push(`  - *Dev signal comment:* ${dc}`);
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
        width: 304px; background: #111119; border: 1px solid rgba(255,255,255,0.14);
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
          <div class="mw-brand">MetalWatch <span>VI</span> Clipper v1.9.0</div>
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
        <button class="mw-btn sec" id="mw-open-all">Abrir 5 fuentes core</button>
        <button class="mw-btn sec" id="mw-open-deep">Abrir 5 caza opcional</button>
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
    const openDeepBtn = root.querySelector('#mw-open-deep');
    const pillCount = root.querySelector('#mw-pill-count');
    const strictChk = root.querySelector('#mw-strict');

    let selectedWin = GM_getValue(STORE_WINDOW, 'since_last');

    function syncUI() {
      const basket = loadBasket();
      const srcKey = getSourceKey();
      const site = getSiteType();
      const sortTag = site === 'reddit' ? ` [${getRedditSortMode()}]` : '';
      const state = loadSourceState()[srcKey];
      pillCount.textContent = String(basket.length);
      copyBtn.textContent = `Copiar cesta (${basket.length})`;
      srcInfo.textContent = `${srcKey}${sortTag} · última: ${fmtRel(state?.lastCapturedIso)}`;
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
      for (const u of CORE_RADAR_URLS) {
        GM_openInTab(u, { active: false, insert: true });
      }
      statusEl.textContent = `${CORE_RADAR_URLS.length} fuentes core abiertas en segundo plano.`;
    });

    openDeepBtn.addEventListener('click', () => {
      for (const u of DEEP_HUNT_URLS) {
        GM_openInTab(u, { active: false, insert: true });
      }
      statusEl.textContent = `${DEEP_HUNT_URLS.length} pestañas de caza oculta abiertas.`;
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
            ? await captureX(cutoffMs, selectedWin, srcState, strictChk.checked, setStatus, () => stopFlag)
            : await captureReddit(cutoffMs, selectedWin, srcState, strictChk.checked, setStatus, () => stopFlag);

        // Fusionar con la cesta compartida deduplicando por id único.
        const basket = loadBasket();
        const map = new Map(basket.map((it) => [it.id, it]));
        let added = 0;
        for (const it of found) {
          if (!map.has(it.id)) added++;
          map.set(it.id, it);
        }
        saveBasket(Array.from(map.values()));

        // Actualizar memoria de última captura + últimos MAX_SEEN_IDS vistos de esta fuente.
        const prevIds = Array.isArray(srcState.seenIds) ? srcState.seenIds : [];
        const newIds = found.map((x) => x.rawId).filter(Boolean);
        allState[srcKey] = {
          lastCapturedIso: new Date().toISOString(),
          seenIds: Array.from(new Set([...newIds, ...prevIds])).slice(0, MAX_SEEN_IDS),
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
