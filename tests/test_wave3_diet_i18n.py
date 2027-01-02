"""Wave 3 contracts: visual polish, -75% payload diet, file://-safe lazy chunks, split CSS, clean Capa 1 i18n, and Umami funnels."""

import gzip
import json
import re
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
sys.path.insert(0, str(ROOT / "scripts"))

import build  # noqa: E402


def read(path):
    return path.read_text(encoding="utf-8")


def parse_js_window_assignment(path, var_name):
    raw = read(path).strip()
    prefix = f"window.{var_name} = "
    if not raw.startswith(prefix) or not raw.endswith(";"):
        raise AssertionError(f"{path} does not assign window.{var_name}")
    return json.loads(raw[len(prefix):-1])


class Wave3PayloadDietTests(unittest.TestCase):
    def test_html_and_data_and_css_byte_budgets(self):
        idx_bytes = (DOCS / "index.html").read_bytes()
        idx_gz = gzip.compress(idx_bytes, compresslevel=9)
        pb_bytes = (DOCS / "playbook/index.html").read_bytes()
        data_en_bytes = (DOCS / "data-en.js").read_bytes()
        data_en_gz = gzip.compress(data_en_bytes, compresslevel=9)
        style_bytes = (DOCS / "style.css").read_bytes()

        self.assertLessEqual(len(idx_bytes), 243 * 1024, f"docs/index.html raw too large: {len(idx_bytes):,} B")
        self.assertLessEqual(len(idx_gz), 50 * 1024, f"docs/index.html gz too large: {len(idx_gz):,} B")
        self.assertLessEqual(len(pb_bytes), 220 * 1024, f"docs/playbook/index.html too large: {len(pb_bytes):,} B")
        self.assertLessEqual(len(data_en_bytes), 54 * 1024, f"docs/data-en.js raw too large: {len(data_en_bytes):,} B")
        self.assertLessEqual(len(data_en_gz), 15 * 1024, f"docs/data-en.js gz too large: {len(data_en_gz):,} B")
        self.assertLessEqual(len(style_bytes), 50 * 1024, f"docs/style.css too large: {len(style_bytes):,} B")
        self.assertTrue((DOCS / "hubs.css").is_file(), "docs/hubs.css missing")
        self.assertTrue((DOCS / "playbook.css").is_file(), "docs/playbook.css missing")
        self.assertTrue((DOCS / "bench.css").is_file(), "docs/bench.css missing")
        self.assertNotIn("hubs.css", idx_bytes.decode("utf-8"))

        pb_html = pb_bytes.decode("utf-8")
        self.assertIn("../hubs.css?v=", pb_html)
        self.assertIn("../playbook.css?v=", pb_html)
        bench_html = read(DOCS / "bench/index.html")
        self.assertIn("../hubs.css?v=", bench_html)
        self.assertIn("../bench.css?v=", bench_html)
        for rel_page, expected_href in (
            ("compare/index.html", "../hubs.css?v="),
            ("fixes/index.html", "../hubs.css?v="),
            ("16gb/index.html", "../hubs.css?v="),
            ("m1/index.html", "../hubs.css?v="),
            ("air-mod/index.html", "../hubs.css?v="),
            ("ports/winmac/index.html", "../../hubs.css?v="),
            ("playbook/guides/mach-vm-uma/index.html", "../../../hubs.css?v="),
        ):
            self.assertIn(expected_href, read(DOCS / rel_page), rel_page)

    def test_lazy_data_tests_chunks_and_zero_fetch_and_zero_dead_renderers(self):
        mac_tests = build.load_json("mac_tests.json")
        expected_n = len(mac_tests)
        self.assertGreaterEqual(expected_n, 162)
        self.assertEqual(len({r["id"] for r in mac_tests}), expected_n)

        for lang in build.SUPPORTED_LANGS:
            chunk_path = DOCS / f"data-tests-{lang}.js"
            self.assertTrue(chunk_path.is_file(), f"Missing {chunk_path}")
            rows = parse_js_window_assignment(chunk_path, "METALWATCH_TESTS")
            self.assertEqual(len(rows), expected_n, f"{chunk_path} row count mismatch")
            self.assertEqual(rows[0]["id"], mac_tests[0]["id"])

            slim = parse_js_window_assignment(DOCS / f"data-{lang}.js", "METALWATCH_DATA")
            self.assertIn("projects_slim", slim)
            self.assertIn("checker_index", slim)
            self.assertIn("tests_src", slim)
            self.assertIn(f"data-tests-{lang}.js?v=", slim["tests_src"])
            # Stripped heavy/unused fields must not leak back into initial data-{lang}.js
            for dead_key in ("changelog", "pc_refs", "ps5_tools", "hardware", "mac_tests", "port_hubs", "active_alerts", "folded_active_7d"):
                self.assertNotIn(dead_key, slim, f"{dead_key} leaked into data-{lang}.js")
            for p in slim["projects_slim"]:
                for heavy in ("summary", "works", "blocking", "blockers", "archived"):
                    self.assertNotIn(heavy, p, f"{heavy} leaked into projects_slim")

        app_js = read(DOCS / "app.js")
        self.assertNotIn("fetch(", app_js, "docs/app.js must be file://-safe with zero fetch()")
        for dead_fn in ("renderOverallDynamic", "renderTicker", "renderPcCards", "renderPs5Cards"):
            self.assertNotIn(dead_fn, app_js, f"Dead function {dead_fn} still present in docs/app.js")
        self.assertIn("loadFullTests", app_js)
        self.assertIn("createElement('script')", app_js)

    def test_all_project_anchors_jsonld_body_and_mobile_hero_preload(self):
        projects = build.load_json("projects.json")
        idx_html = read(DOCS / "index.html")
        for p in projects:
            self.assertIn(f'id="proj-{p["id"]}"', idx_html, f"Missing #proj-{p['id']} in docs/index.html")
        self.assertEqual(len(re.findall(r'id="proj-[^"]+"', idx_html)), len(projects))

        # JSON-LD is compact (<= 8 KB) and placed after </main> inside <body>
        m_ld = re.search(r'<script type="application/ld\+json">(.*?)</script>', idx_html, re.S)
        self.assertIsNotNone(m_ld)
        self.assertLessEqual(len(m_ld.group(1).encode("utf-8")), 8192)
        self.assertGreater(idx_html.index('type="application/ld+json"'), idx_html.index("</main>"))

        # Hero photo preload is desktop-only (media="(min-width: 641px)")
        self.assertIn('as="image" href="assets/miami-night.webp" media="(min-width: 641px)"', idx_html)
        # Trimmed 4-weight Google Fonts
        self.assertIn("Inter:wght@400;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap", idx_html)

    def test_playbook_anchors_and_pill_budget(self):
        pb = build.load_json("playbook.json")
        pb_html = read(DOCS / "playbook/index.html")
        pb_cat = parse_js_window_assignment(DOCS / "playbook/playbook-data.js", "MW_PB_CAT")
        cat_ids = set()
        for tier_rows in pb_cat.get("pat", {}).values():
            cat_ids.update(row[0] for row in tier_rows)
        for sec_key in ("traps", "errata", "guest", "dead"):
            cat_ids.update(row[0] for row in pb_cat.get(sec_key, []))
        for tier_rows in pb_cat.get("hyp", {}).values():
            cat_ids.update(row[0] for row in tier_rows)
        all_ids = [
            item["id"]
            for sec in (
                "patterns", "hypotheses", "bottlenecks", "traps", "compiler_errata",
                "guest_quirks", "apple_limits", "dead_ends", "architectures", "diagnostics",
            )
            for item in pb.get(sec, [])
        ]
        for item_id in all_ids:
            in_ssr = f'id="{item_id}"' in pb_html
            in_cat = item_id in cat_ids
            self.assertTrue(in_ssr or in_cat, f"Missing #{item_id} in docs/playbook/index.html and playbook-data.js")
        pill_count = len(re.findall(r'class="[^"]*\b(?:pill|pb-id-chip)\b', pb_html))
        self.assertLessEqual(pill_count, 450, f"Playbook pill count too high: {pill_count}")


class Wave3VisualPolishI18nAndFunnelTests(unittest.TestCase):
    def test_package1_visual_polish(self):
        # 1. Newest highlights first in card drawer (works[-3:][::-1])
        sample = ["Dec 8 oldest", "Dec 9 second", "Dec 19 third", "Dec 20 fourth", "Dec 21 newest"]
        got = build.compact_works_highlights(sample, lambda s: s, limit=3)
        self.assertEqual(got, ["Dec 21 newest", "Dec 20 fourth", "Dec 19 third"])

        # 2. Desktop #mac-tests widened Native FPS (21%) & Observed Result (30%) columns
        css = read(DOCS / "style.css")
        self.assertIn("nth-child(5){width:21%}", css)
        self.assertIn("nth-child(7){width:30%}", css)

        # 3. Localized short dates and Capa 2 English drawer footnote on non-EN editions
        dt = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        expected_dates = {"en": "Dec 21", "es": "21 dic", "fr": "21 déc.", "de": "21. Dez.", "pt": "21 dez"}
        meta = build.load_json("meta.json")
        live_dt = datetime.fromisoformat(meta["last_updated_utc"].replace("Z", "+00:00"))
        for lang, expected in expected_dates.items():
            self.assertEqual(build.format_short_date(dt, lang), expected)
            live_expected = build.format_short_date(live_dt, lang)
            page = read(DOCS / ("index.html" if lang == "en" else f"{lang}/index.html"))
            self.assertIn(live_expected, page, f"Missing localized date {live_expected} in {lang}")
            if lang == "en":
                self.assertNotIn("rc-drawer-lang-note", page)
            else:
                self.assertIn("rc-drawer-lang-note", page, f"Missing drawer English footnote in {lang}")

    def test_capa1_zero_english_leaks_on_localized_editions(self):
        meta = build.load_json("meta.json")
        live_dt = datetime.fromisoformat(meta["last_updated_utc"].replace("Z", "+00:00"))
        live_en_date = build.format_short_date(live_dt, "en")
        leaks = (
            "Score Formula:",
            "Click to expand/collapse",
            "Show note +",
            "Hide note -",
            "PortWatch Parity:",
            "How to Climb",
            "Skip to tracker",
            "Dec 21",
            live_en_date,
            "major regression",
            "16 GB (tuned)",
            ">Verified<",
            ">Self-reported<",
            ">Untested<",
        )
        for lang in ("es", "fr", "de", "pt"):
            page = read(DOCS / f"{lang}/index.html")
            body = re.sub(r"<script\b[^>]*>.*?</script>", "", page, flags=re.S | re.I)
            for phrase in leaks:
                self.assertNotIn(phrase, body, f"English UI leak {phrase!r} found in docs/{lang}/index.html")

    def test_umami_zero_property_allowlist_kpis_wired(self):
        app_js = read(DOCS / "app.js")
        idx_html = read(DOCS / "index.html")
        combined = app_js + "\n" + idx_html
        self.assertNotIn("data-umami-event", combined)
        for token in (
            "window.mwTrack('gap:'",
            'data-mw-kpi="mc-hub-cta"',
            'data-mw-kpi="submit-benchmark"',
            'data-mw-kpi="out:winmac-sahib453"',
            'data-mw-kpi="badge:winmac-sahib453"',
            'data-mw-kpi="launcher-out:americas"',
            'data-mw-kpi="launcher-out:winmac"',
            'data-mw-kpi="pb-raw"',
        ):
            self.assertIn(token, combined, f"Missing allowlisted KPI token {token!r}")

    def test_wave35_gradient_text_and_visual_polish(self):
        css = read(DOCS / "style.css")
        am_html = read(DOCS / "air-mod/index.html")

        # 1. Gradient text selectors MUST NOT reset background-clip via background: shorthand
        def rules_for(stylesheet, cls_name):
            out = []
            for m in re.finditer(r"([^{}@]+)\{([^{}]+)\}", stylesheet):
                sels = [s.strip() for s in m.group(1).split(",")]
                if cls_name in sels:
                    out.append(m.group(2))
            return out

        for cls_name in (".brand-vi", ".hero-verdict", ".giant-pct"):
            decls = rules_for(css, cls_name)
            self.assertTrue(decls, f"No CSS rule found for {cls_name}")
            seen_clip = False
            for body in decls:
                has_clip = "background-clip:text" in body
                has_bg_shorthand = bool(re.search(r"(?:^|;)background:", body))
                if seen_clip:
                    self.assertFalse(has_bg_shorthand, f"{cls_name} resets background-clip via background: shorthand")
                if has_clip:
                    seen_clip = True
                    # Also ensure background: shorthand never follows background-clip:text in the same rule
                    clip_idx = body.index("background-clip:text")
                    self.assertNotRegex(body[clip_idx:], r"(?:^|;)background:", f"{cls_name} resets background-clip in same rule")
                    self.assertIn("-webkit-background-clip:text", body)
                    self.assertIn("-webkit-text-fill-color:transparent", body)
                    self.assertIn("background-image:var(--grad", body)
                    self.assertFalse(has_bg_shorthand, f"{cls_name} should use background-image instead of background:")
            self.assertTrue(seen_clip, f"{cls_name} missing background-clip:text")

        am_decls = rules_for(am_html, ".am-kpi-num")
        self.assertTrue(am_decls, "Missing .am-kpi-num in docs/air-mod/index.html")
        self.assertIn("background-image:var(--grad)", am_decls[0])
        self.assertIn("-webkit-text-fill-color:transparent", am_decls[0])
        self.assertNotRegex(am_decls[0], r"(?:^|;)background:")

        # 2. Full 2-sentence summary_short on all project cards (no mid-sentence ... clipping)
        idx_html = read(DOCS / "index.html")
        projects = build.load_json("projects.json")
        for p in projects:
            card = idx_html.split(f'id="proj-{p["id"]}"', 1)[1].split("</article>", 1)[0]
            m_short = re.search(r'<p class="rc-short">(.*?)</p>', card, re.S)
            self.assertIsNotNone(m_short, p["id"])
            self.assertFalse(m_short.group(1).endswith("..."), f"Truncated summary_short on {p['id']}")

        # 3. Hero frosted glass & non-wrapping mobile tier grade pill
        self.assertIn("backdrop-filter:blur(18px)", css)
        self.assertIn("white-space:nowrap", "".join(rules_for(css, ".hero-tier-grade")))
        self.assertIn("flex-shrink:0", "".join(rules_for(css, ".hero-tier-grade")))

        # 4. Unified GitHub avatars in 50-100 Zoom + history.json additive mw_* fields + clean short ticks
        zoom = re.search(r'<div class="bar-view bar-view-zoom">(.*?)</div>\s*</div>\s*</section>', idx_html, re.S)
        self.assertIsNotNone(zoom)
        self.assertGreaterEqual(len(re.findall(r'class="av-img"', zoom.group(1))), 10)
        history = build.load_json("history.json")
        meta = build.load_json("meta.json")
        mac_tests = build.load_json("mac_tests.json")
        as_of = str(meta.get("last_updated_utc") or "")[:10]
        pulse = build.compute_progress_pulse(meta, projects, mac_tests)
        self.assertIn("mw_fast", history[-1])
        self.assertIn("mw_native", history[-1])
        by_id = {p["id"]: p for p in projects}
        fast_leader_id = pulse["leaders_mw_v2"]["fast_track"]["id"]
        nat_leader_id = pulse["leaders_mw_v2"]["native"]["id"]
        self.assertAlmostEqual(
            build.compute_mw_score_v21(by_id[fast_leader_id], mac_tests, as_of_day=as_of)["score"],
            pulse["leaders_mw_v2"]["fast_track"]["mw_score"],
            places=1,
        )
        self.assertAlmostEqual(
            build.compute_mw_score_v21(by_id[nat_leader_id], mac_tests, as_of_day=as_of)["score"],
            pulse["leaders_mw_v2"]["native"]["mw_score"],
            places=1,
        )
        for tick_lbl in ("Base", "Menu", "Playable", "Tuned", "30 FPS", "4K+", "60 FPS"):
            self.assertIn(f">{tick_lbl}<", idx_html)

        # 5. Crisp 1-line #mac-tests stack pills & eager launcher logos
        self.assertIn("white-space:nowrap", "".join(rules_for(css, ".mt-pill")))
        tbody = re.search(r'<tbody id="mt-tbody">(.*?)</tbody>', idx_html, re.S).group(1)
        self.assertNotIn("Wine + Direct Metal", tbody)
        self.assertIn("Hybrid Metal", tbody)
        lch = re.search(r'<section class="launcher-box" id="mac-launcher">(.*?)</section>', idx_html, re.S).group(1)
        lch_imgs = re.findall(r"<img[^>]+>", lch)
        self.assertEqual(len(lch_imgs), 3)
        for img in lch_imgs:
            self.assertIn('loading="eager"', img)
            self.assertNotIn('loading="lazy"', img)
        self.assertEqual(len(re.findall(r'class="lch-col lch-full"', lch)), 1)
        self.assertEqual(len(re.findall(r'class="lch-col"', lch)), 4)


if __name__ == "__main__":
    unittest.main()
