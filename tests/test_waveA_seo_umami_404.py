"""Wave A contracts: Umami quota diet, SERP/CTR bounds, /16gb/ peaks, H1 split, and smart 404 router."""

import html
import json
from pathlib import Path
import random
import re
import subprocess
import tempfile
import unittest

from scripts import build


ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc")
ALLOWLIST_RE = re.compile(
    r"^(out:[a-z0-9-]+|gap:m[1-6]-(16|24|32|48|all)|launcher-out:[a-z0-9-]+|"
    r"badge:[a-z0-9-]+|mc-hub-cta|submit-benchmark|bench-analyze|bench-submit|pb-raw)$"
)
URL_POLYFILL_JS = """
class URL {
  constructor(input, base) {
    let raw = String(input || '');
    if (base && !/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(raw)) {
      const b = new URL(base);
      raw = raw.startsWith('/') ? (b.origin + raw) : (b.origin + '/' + raw);
    }
    const m = raw.match(/^([a-zA-Z][a-zA-Z0-9+.-]*:)\\/\\/([^\\/?#]+)([^?#]*)(\\?[^#]*)?(#.*)?$/);
    if (!m) throw new TypeError('Invalid URL: ' + raw);
    this.protocol = m[1].toLowerCase();
    this.host = m[2];
    this.hostname = m[2].split(':')[0].toLowerCase();
    this.origin = this.protocol + '//' + this.host;
    this.pathname = m[3] || '/';
    this.search = m[4] || '';
    this.hash = m[5] || '';
    this.href = this.origin + this.pathname + this.search + this.hash;
  }
}
"""


def read(path):
    return path.read_text(encoding="utf-8")


def run_jsc(script_source):
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tmp:
        tmp.write(script_source)
        tmp_path = Path(tmp.name)
    try:
        proc = subprocess.run([str(JSC), str(tmp_path)], capture_output=True, text=True, check=True)
    finally:
        tmp_path.unlink(missing_ok=True)
    return proc.stdout


class WaveASeoAndMarkupTests(unittest.TestCase):
    def test_all_html_pages_seo_bounds_signals_and_no_legacy_pct(self):
        html_files = sorted(DOCS.rglob("*.html"))
        self.assertGreaterEqual(len(html_files), 30)
        for hp in html_files:
            rel = hp.relative_to(DOCS).as_posix()
            txt = read(hp)
            with self.subTest(page=rel):
                self.assertNotIn("\u2014", html.unescape(txt))
                self.assertIn('<meta property="og:site_name" content="MetalWatch VI">', txt)
                self.assertIn('<meta name="application-name" content="MetalWatch VI">', txt)
                self.assertIn(
                    '<link rel="alternate" type="text/plain" title="LLMs Guide" '
                    'href="https://metalwatch-vi.github.io/llms.txt">',
                    txt,
                )
                if rel == "404.html":
                    self.assertIn('<meta name="robots" content="noindex">', txt)
                    continue

                m_title = re.search(r"<title>(.*?)</title>", txt, re.S)
                m_desc = re.search(r'<meta name="description" content="([^"]*)"', txt)
                self.assertIsNotNone(m_title)
                self.assertIsNotNone(m_desc)
                title = html.unescape(m_title.group(1)).strip()
                desc = html.unescape(m_desc.group(1)).strip()
                self.assertLessEqual(len(title), 60, f"{rel} title too long ({len(title)}c): {title!r}")
                self.assertLessEqual(len(desc), 155, f"{rel} desc too long ({len(desc)}c): {desc!r}")
                self.assertFalse(build.RE_LEGACY_PW_PCT.search(title), title)
                self.assertFalse(build.RE_LEGACY_PW_PCT.search(desc), desc)
                if not rel.startswith("playbook/guides/"):
                    self.assertNotIn("%", title, f"{rel} title has '%': {title!r}")
                    self.assertNotIn("%", desc, f"{rel} desc has '%': {desc!r}")

                for prop in ("og:title", "twitter:title"):
                    m_p = re.search(rf'(?:property|name)="{prop}" content="([^"]*)"', txt)
                    self.assertIsNotNone(m_p, f"{rel} missing {prop}")
                    self.assertEqual(html.unescape(m_p.group(1)), title)
                for prop in ("og:description", "twitter:description"):
                    m_p = re.search(rf'(?:property|name)="{prop}" content="([^"]*)"', txt)
                    self.assertIsNotNone(m_p, f"{rel} missing {prop}")
                    self.assertEqual(html.unescape(m_p.group(1)), desc)

                ld_blocks = re.findall(
                    r'<script type="application/ld\+json">(.*?)</script>', txt, re.S
                )
                self.assertEqual(len(ld_blocks), 1, rel)
                graph = json.loads(ld_blocks[0])["@graph"]
                websites = [n for n in graph if n.get("@type") == "WebSite"]
                webpages = [
                    n for n in graph
                    if n.get("@type") == "WebPage"
                    or (isinstance(n.get("@type"), list) and "WebPage" in n.get("@type"))
                ]
                self.assertEqual(len(webpages), 1, rel)
                self.assertEqual(
                    webpages[0].get("isPartOf"),
                    {"@id": "https://metalwatch-vi.github.io/#website"},
                    rel,
                )
                if rel == "index.html":
                    self.assertEqual(len(websites), 1)
                    self.assertEqual(websites[0]["@id"], "https://metalwatch-vi.github.io/#website")
                    self.assertEqual(websites[0]["name"], "MetalWatch VI")
                    self.assertEqual(websites[0]["alternateName"], ["MetalWatch-VI", "MetalWatch"])
                    self.assertEqual(websites[0]["url"], "https://metalwatch-vi.github.io/")
                else:
                    self.assertEqual(len(websites), 0, f"{rel} should reference #website via isPartOf only")

    def test_assert_seo_bounds_negative_controls(self):
        build._assert_seo_bounds("Valid Short Title", "Valid meta description without forbidden terms.", "ok")
        with self.assertRaisesRegex(ValueError, "title"):
            build._assert_seo_bounds("A" * 61, "Valid description.", "long-title")
        with self.assertRaisesRegex(ValueError, "description"):
            build._assert_seo_bounds("Valid Title", "B" * 156, "long-desc")
        with self.assertRaisesRegex(ValueError, "U\\+2014"):
            build._assert_seo_bounds("Title \u2014 bad", "Valid description.", "em-dash")
        with self.assertRaisesRegex(ValueError, "legacy '%'"):
            build._assert_seo_bounds("Valid Title", "WinMac 71.0% Verified score.", "pw-pct")

    def test_localized_h1_excludes_hero_verdict(self):
        for lang in build.SUPPORTED_LANGS:
            page = read(DOCS / ("index.html" if lang == "en" else f"{lang}/index.html"))
            h1_match = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S)
            self.assertIsNotNone(h1_match, lang)
            h1_html = h1_match.group(1)
            self.assertNotIn("hero-verdict", h1_html, lang)
            self.assertNotIn("hero_h1_verdict", h1_html, lang)
            h1_text = html.unescape(re.sub(r"<[^>]+>", "", h1_html)).strip()
            self.assertTrue(h1_text.endswith("?"), f"{lang} H1 concatenated: {h1_text!r}")
            self.assertRegex(
                page,
                r'<p class="hero-verdict" id="hero-verdict" role="status" data-i18n="hero_h1_verdict">',
                lang,
            )

    def test_chip_hubs_h2_and_compare_h1_and_nosnippet_parity(self):
        for ck in build.CHIP_HUBS:
            page = read(DOCS / ck / "index.html")
            self.assertIn('<h2 class="sec-title">Verified Benchmark Runs by Model &amp; RAM</h2>', page, ck)
            self.assertNotRegex(page, rf"Tested on Apple {ck.upper()} \(\d+ runs\)", ck)

        cmp_html = read(DOCS / "compare/index.html")
        cmp_h1 = re.search(r"<h1[^>]*>(.*?)</h1>", cmp_html, re.S).group(1)
        self.assertIn("WinMac", cmp_h1)
        self.assertIn("Florida Driving Sim", cmp_h1)
        self.assertIn("vodka-macos", cmp_h1)
        self.assertNotIn("MacBox GDK vs WinMac vs BareMetalVI", cmp_h1)
        self.assertIn('<span data-nosnippet style="font-family:var(--font-mono);font-size:0.73rem;color:var(--text-3)">PW ', cmp_html)

        home_html = read(DOCS / "index.html")
        # Visual PW % retired from Mac homepage cards; kept in API and PC Ceiling only
        self.assertNotIn('<span data-nosnippet>PW <strong>', home_html)
        self.assertNotIn('<div class="rc-parity-foot" data-nosnippet>', home_html)

        winmac_hub = read(DOCS / "ports/winmac/index.html")
        self.assertIn('<span class="pill" data-nosnippet>PortWatch ', winmac_hub)


class WaveA16GbPeakTests(unittest.TestCase):
    def test_16gb_peaks_shuffle_invariant_and_never_uses_newest_19_4(self):
        mac_tests = build.load_json("mac_tests.json")
        latest, best_med, best_avg = build.compute_16gb_peaks(mac_tests)
        self.assertIsNotNone(latest)
        self.assertIsNotNone(best_med)
        self.assertIsNotNone(best_avg)
        self.assertAlmostEqual(float(best_med["fps_median"]), 27.4, places=1)
        self.assertEqual(best_med["family"], "m6")
        self.assertAlmostEqual(float(best_avg["fps_avg"]), 27.7, places=1)
        self.assertEqual(best_avg["family"], "m6")
        self.assertEqual(best_avg["project_id"], "hybridmac")
        self.assertNotAlmostEqual(float(best_med["fps_median"]), 19.4, places=1)

        rng = random.Random(20261227)
        for _ in range(10):
            shuffled = list(mac_tests)
            rng.shuffle(shuffled)
            s_latest, s_med, s_avg = build.compute_16gb_peaks(shuffled)
            self.assertEqual(s_med["id"], best_med["id"])
            self.assertEqual(s_avg["id"], best_avg["id"])
            self.assertEqual(s_latest["id"], latest["id"])

        # Synthetic filter guards: reject non-16 GB, Self-reported, regressions, FG=on, non-positive FPS
        synthetic = [
            {"id": "ok-med", "ram_gb": 16, "verification": "Verified", "frame_generation": "off", "fps_median": 21.0, "date": "2026-12-10"},
            {"id": "bad-ram", "ram_gb": 18, "verification": "Verified", "frame_generation": "off", "fps_median": 55.0, "date": "2026-12-27"},
            {"id": "bad-sr", "ram_gb": 16, "verification": "Self-reported", "frame_generation": "off", "fps_median": 60.0, "date": "2026-12-27"},
            {"id": "bad-reg", "ram_gb": 16, "verification": "Verified", "frame_generation": "off", "is_regression": True, "fps_median": 50.0, "date": "2026-12-27"},
            {"id": "bad-fg", "ram_gb": 16, "verification": "Verified", "frame_generation": "on", "fps_median": 70.0, "date": "2026-12-27"},
            {"id": "newer-low", "ram_gb": 16, "verification": "Verified", "frame_generation": "off", "fps_median": 12.0, "date": "2026-12-27"},
        ]
        _, syn_med, syn_avg = build.compute_16gb_peaks(synthetic)
        self.assertEqual(syn_med["id"], "ok-med")
        self.assertIsNone(syn_avg)

        hub_html = html.unescape(read(DOCS / "16gb/index.html"))
        desc = re.search(r'<meta name="description" content="([^"]*)"', hub_html).group(1)
        self.assertIn("27.4 median native FPS", desc)
        self.assertIn("27.7 avg on HybridMac", desc)
        self.assertNotIn("19.4", desc)
        lead = re.search(r'<section class="hub-hero[^>]*>(.*?)</section>', hub_html, re.S).group(1)
        self.assertIn("27.4 median native FPS", lead)
        self.assertIn("27.7 avg native FPS", lead)


class WaveAUmamiAnd404Tests(unittest.TestCase):
    def test_meta_sample_rate_and_zero_legacy_umami_attributes(self):
        meta = build.load_json("meta.json")
        self.assertAlmostEqual(float(meta["umami_sample_rate"]), 1.0, places=2)
        self.assertEqual(meta["mw_score_mode"], "v21")
        self.assertEqual(meta["mw_score_preview_until"], "2027-01-01")
        self.assertNotIn("data-umami-event", read(DOCS / "app.js"))

        for hp in sorted(DOCS.rglob("*.html")):
            rel = hp.relative_to(DOCS).as_posix()
            txt = read(hp)
            self.assertNotIn("data-umami-event", txt, rel)
            for kpi in re.findall(r'data-mw-kpi="([^"]+)"', txt):
                self.assertRegex(kpi, ALLOWLIST_RE, f"{rel}: disallowed KPI {kpi!r}")
            if rel == "404.html":
                self.assertNotIn("cloud.umami.is", txt)
                self.assertNotIn("mw_um_s_v1", txt)
            else:
                self.assertIn("data-exclude-hash", txt, rel)
                self.assertIn("data-exclude-search", txt, rel)
                self.assertIn("data-auto-track", txt, rel)

    def test_umami_controller_behavior_under_jsc(self):
        if not JSC.is_file():
            self.skipTest("macOS jsc binary unavailable")

        home_html = read(DOCS / "index.html")
        scripts = re.findall(r"<script(?:\s[^>]*)?>(.*?)</script>", home_html, re.S)
        ctrl_js = next(s for s in scripts if "mw_um_s_v1" in s and "window.mwTrack" in s)
        sampled_tag = build.build_analytics_tag(dict(build.load_json("meta.json"), umami_sample_rate=0.6))
        ctrl_js_sampled = re.search(r"<script(?:\s[^>]*)?>(.*?)</script>", sampled_tag, re.S).group(1)

        harness = (
            URL_POLYFILL_JS
            + "\nconst CTRL = " + json.dumps(ctrl_js) + ";\n"
            + "const CTRL_SAMPLED = " + json.dumps(ctrl_js_sampled) + ";\n"
            + """
function runScenario(cfg) {
  const createdScripts = [];
  const trackCalls = [];
  const storage = {};
  const loadListeners = [];
  const clickListeners = [];
  const window = {
    location: { protocol: cfg.protocol, hostname: cfg.hostname, pathname: cfg.pathname, search: cfg.search || '', hash: cfg.hash || '' },
    sessionStorage: cfg.throwStorage ? {
      getItem() { throw new Error('denied'); },
      setItem() { throw new Error('denied'); },
    } : {
      getItem(k) { return Object.prototype.hasOwnProperty.call(storage, k) ? storage[k] : null; },
      setItem(k, v) { storage[k] = String(v); },
    },
    umami: {
      track() {
        const args = Array.prototype.slice.call(arguments);
        if (args.length === 1 && typeof args[0] === 'function') {
          const payload = args[0]({ hostname: cfg.hostname, url: '/raw?x=1#h', referrer: 'raw' });
          trackCalls.push({ kind: 'pv', argc: args.length, payload });
        } else {
          trackCalls.push({ kind: 'ev', argc: args.length, args });
        }
      },
    },
    history: {
      replaceState(_s, _t, nextUrl) {
        window.location.search = nextUrl.indexOf('?') !== -1 ? nextUrl.slice(nextUrl.indexOf('?')).split('#')[0] : '';
        window.location.hash = nextUrl.indexOf('#') !== -1 ? nextUrl.slice(nextUrl.indexOf('#')) : '';
      },
    },
    addEventListener(ev, fn) { if (ev === 'load') loadListeners.push(fn); },
  };
  const document = {
    referrer: cfg.referrer || '',
    head: {
      appendChild(node) { createdScripts.push(node); },
    },
    querySelector() { return null; },
    createElement(tag) {
      return {
        tag,
        defer: false,
        src: '',
        attrs: {},
        setAttribute(k, v) { this.attrs[k] = String(v); },
        getAttribute(k) { return this.attrs[k]; },
      };
    },
    addEventListener(ev, fn) { if (ev === 'click') clickListeners.push(fn); },
  };
  const origRand = Math.random;
  Math.random = () => cfg.rand;
  try {
    const fn = new Function('window', 'document', 'URL', cfg.ctrl || CTRL);
    fn(window, document, URL);
    loadListeners.forEach(cb => cb());
    if (cfg.after) cfg.after(window, clickListeners);
  } finally {
    Math.random = origRand;
  }
  return { createdScripts, trackCalls, storage };
}

const out = {};
// 1. file:// emits zero script tags and zero calls
out.fileMode = runScenario({
  protocol: 'file:', hostname: '', pathname: '/Users/demo/docs/index.html', rand: 0.1,
  after(w) { w.mwTrack('gap:m4-16', { always: true, dedupe: true }); }
});

// 2. Production 100% live (umami_sample_rate=1.0): 1 clean PV, 10 chip/RAM replaceState updates = 0 extra PVs, gap:m4-16 dedupes once with 0 props
out.prodIn = runScenario({
  protocol: 'https:', hostname: 'metalwatch-vi.github.io', pathname: '/', search: '?chip=m4&ram=16', hash: '#mac-checker',
  referrer: 'https://google.com/search?q=secret#frag', rand: 0.95,
  after(w, clicks) {
    for (let i = 0; i < 10; i++) {
      w.history.replaceState(null, '', '/?chip=m' + ((i % 6) + 1) + '&ram=16#mac-checker');
    }
    w.mwTrack('gap:m4-16', { always: true, dedupe: true });
    w.mwTrack('gap:m4-16', { always: true, dedupe: true });
    w.mwTrack('checker-result', { always: true });
    const fakeBtn = {
      getAttribute(k) { return k === 'data-mw-kpi' ? 'out:winmac-sahib453' : null; },
      closest(sel) { return sel === '[data-mw-kpi]' ? this : null; },
    };
    clicks.forEach(cb => cb({ target: fakeBtn }));
    const disabledBtn = {
      getAttribute(k) { return k === 'data-mw-kpi' ? 'bench-submit' : (k === 'aria-disabled' ? 'true' : null); },
      closest(sel) { return sel === '[data-mw-kpi]' ? this : null; },
    };
    clicks.forEach(cb => cb({ target: disabledBtn }));
  }
});

// 3. Sampled-out non-AI referrer (under 0.6 rate): 0 pageviews, but always:true KPI still fires
out.prodOut = runScenario({
  ctrl: CTRL_SAMPLED,
  protocol: 'https:', hostname: 'metalwatch-vi.github.io', pathname: '/16gb/',
  referrer: 'https://reddit.com/r/macgaming?x=1', rand: 0.95,
  after(w) { w.mwTrack('submit-benchmark', { always: true }); }
});

// 4. Sampled-out AI referrer (under 0.6 rate) bypasses sampling and strips query/hash from referrer
out.aiRef = runScenario({
  ctrl: CTRL_SAMPLED,
  protocol: 'https:', hostname: 'metalwatch-vi.github.io', pathname: '/compare/',
  referrer: 'https://chatgpt.com/c/abc-123?utm_source=chatgpt#top', rand: 0.95,
});

// 5. sessionStorage throwing degrades gracefully
out.storageThrow = runScenario({
  protocol: 'https:', hostname: 'metalwatch-vi.github.io', pathname: '/m4/', rand: 0.1, throwStorage: true,
  after(w) {
    w.mwTrack('gap:m4-16', { always: true, dedupe: true });
    w.mwTrack('gap:m4-16', { always: true, dedupe: true });
  }
});

print(JSON.stringify(out));
"""
        )
        res = json.loads(run_jsc(harness))

        # 1. file:// zero requests / zero track calls
        self.assertEqual(res["fileMode"]["createdScripts"], [])
        self.assertEqual(res["fileMode"]["trackCalls"], [])

        # 2. Production script attributes + 1 PV + 0 extra PVs across 10 clicks + 0-prop gap:m4-16 once + delegated out:
        self.assertEqual(len(res["prodIn"]["createdScripts"]), 1)
        sc = res["prodIn"]["createdScripts"][0]
        self.assertTrue(sc["defer"])
        self.assertEqual(sc["src"], "https://cloud.umami.is/script.js")
        self.assertEqual(sc["attrs"]["data-exclude-hash"], "true")
        self.assertEqual(sc["attrs"]["data-exclude-search"], "true")
        self.assertEqual(sc["attrs"]["data-auto-track"], "false")

        calls = res["prodIn"]["trackCalls"]
        pvs = [c for c in calls if c["kind"] == "pv"]
        evs = [c for c in calls if c["kind"] == "ev"]
        self.assertEqual(len(pvs), 1)
        self.assertEqual(pvs[0]["payload"]["url"], "/")
        self.assertEqual(pvs[0]["payload"]["referrer"], "https://google.com/search")
        self.assertEqual(len(evs), 2)
        self.assertEqual(evs[0], {"kind": "ev", "argc": 1, "args": ["gap:m4-16"]})
        self.assertEqual(evs[1], {"kind": "ev", "argc": 1, "args": ["out:winmac-sahib453"]})

        # 3. Sampled-out non-AI: 0 PVs, 1 always-on KPI
        self.assertEqual(len([c for c in res["prodOut"]["trackCalls"] if c["kind"] == "pv"]), 0)
        self.assertEqual(
            [c for c in res["prodOut"]["trackCalls"] if c["kind"] == "ev"],
            [{"kind": "ev", "argc": 1, "args": ["submit-benchmark"]}],
        )

        # 4. Sampled-out AI referrer bypasses sampling with cleaned origin+pathname referrer
        ai_pvs = [c for c in res["aiRef"]["trackCalls"] if c["kind"] == "pv"]
        self.assertEqual(len(ai_pvs), 1)
        self.assertEqual(ai_pvs[0]["payload"]["url"], "/compare/")
        self.assertEqual(ai_pvs[0]["payload"]["referrer"], "https://chatgpt.com/c/abc-123")

        # 5. Throwing sessionStorage still dedupes in-memory cleanly
        st_evs = [c for c in res["storageThrow"]["trackCalls"] if c["kind"] == "ev"]
        self.assertEqual(st_evs, [{"kind": "ev", "argc": 1, "args": ["gap:m4-16"]}])

    def test_404_smart_router_under_jsc(self):
        if not JSC.is_file():
            self.skipTest("macOS jsc binary unavailable")

        html_404 = read(DOCS / "404.html")
        m_first = re.search(r"<head>.*?<script>(.*?)</script>", html_404, re.S)
        self.assertIsNotNone(m_first)
        router_js = m_first.group(1)

        cases = [
            ("https://metalwatch-vi.github.io", "/playbook/tbdr-pass-fusion", "?foo=bar", "https://metalwatch-vi.github.io/playbook/guides/tbdr-pass-fusion/"),
            ("https://metalwatch-vi.github.io", "/guides/mach-vm-uma", "", "https://metalwatch-vi.github.io/playbook/guides/mach-vm-uma/"),
            ("https://metalwatch-vi.github.io", "/guides/shaders-air-agx", "", "https://metalwatch-vi.github.io/playbook/guides/shaders-air-agx/"),
            ("https://metalwatch-vi.github.io", "/guides/aot-hw-tso-post-rosetta", "", "https://metalwatch-vi.github.io/playbook/guides/aot-hw-tso-post-rosetta/"),
            ("https://metalwatch-vi.github.io", "/chips/m2/", "?utm=1", "https://metalwatch-vi.github.io/m2/"),
            ("https://metalwatch-vi.github.io", "/m5.html", "", "https://metalwatch-vi.github.io/m5/"),
            ("https://metalwatch-vi.github.io", "/unknown-foo", "", None),
            ("file://", "/guides/mach-vm-uma", "", None),
        ]
        harness = (
            URL_POLYFILL_JS
            + "\nconst ROUTER = " + json.dumps(router_js) + ";\n"
            + "const CASES = " + json.dumps(cases) + ";\n"
            + """
const results = CASES.map(([origin, pathname, search, expected]) => {
  let replaced = null;
  const location = {
    origin,
    pathname,
    search,
    replace(href) { replaced = href; },
  };
  const fn = new Function('location', 'URL', ROUTER);
  fn(location, URL);
  return { origin, pathname, replaced, expected };
});
print(JSON.stringify(results));
"""
        )
        results = json.loads(run_jsc(harness))
        for item in results:
            with self.subTest(origin=item["origin"], pathname=item["pathname"]):
                self.assertEqual(item["replaced"], item["expected"])


if __name__ == "__main__":
    unittest.main()
