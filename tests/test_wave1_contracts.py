"""Wave 1 contracts against the generated site and small recommendation fixtures."""

import copy
from datetime import datetime
import html
import json
from pathlib import Path
import re
import unittest
from unittest.mock import DEFAULT, patch
import xml.etree.ElementTree as ET

from scripts import build, publish


ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def read(path):
    return path.read_text(encoding="utf-8")


class RecommendationTests(unittest.TestCase):
    def setUp(self):
        self.port = {"id": "test", "verification": "Verified", "score": 55,
                     "scoring": {"playable": True, "stability": 0.2}}
        self.run_data = {"project_id": "test", "family": "m3", "ram_gb": 24,
                         "verification": "Verified", "date": "2026-12-01"}

    def test_ram_buckets_and_client_boundaries(self):
        bounds = {"16": [8, 18], "24": [20, 28], "32": [30, 40], "48": [48, None]}
        script = read(DOCS / "app.js")
        client = json.loads(re.search(r"const ramBuckets = (.*?);", script).group(1))
        self.assertEqual(client, bounds)
        for gb in range(514):
            expected = [k for k, (lo, hi) in bounds.items() if lo <= gb and (hi is None or gb <= hi)]
            self.assertEqual([k for k in bounds if build.matches_ram_bucket(gb, k)], expected, gb)
        self.assertFalse(build.matches_ram_bucket(None, "16"))
        self.assertIn("let rows = matchingMacTests()", script)
        self.assertIn("const matchTests = matchingMacTests().sort(compareRuns)", script)

    def test_exact_bucket_wins_over_fresher_lower_tier(self):
        fast = dict(self.port, id="fast", score=99)
        lower = dict(self.run_data, project_id="fast", ram_gb=16, date="2026-12-21")
        for tier, gb in [(16, 18), (24, 28), (32, 36), (48, 256)]:
            with self.subTest(tier=tier):
                runs = [dict(self.run_data, ram_gb=gb)]
                if tier != 16:
                    runs.extend([lower, dict(lower, project_id="test")])
                winner, reason = build.recommend_port([fast, self.port], runs, chip="M3", ram_gb=tier,
                                                      as_of="2026-12-21")
                self.assertEqual(winner, self.port)
                self.assertIn("latest 2026-12-01", reason)
        winner, reason = build.recommend_port([fast], [lower], chip="m3", ram_gb=24)
        self.assertEqual(winner, fast)
        self.assertIn("fallback", reason)

    def test_missing_m3_24gb(self):
        projects = build.load_json("projects.json")
        runs = build.load_json("mac_tests.json")
        # Since mt-192 added Verified M3 10c 24 GB for FDS, M3 24 GB resolves on exact 20-28 GB tier.
        winner, reason = build.recommend_port(projects, runs, chip="m3", ram_gb=24)
        self.assertEqual(winner["id"], "florida-driving-sim")
        self.assertIn("20-28 GB tier", reason)
        # Without exact M3 20-28 GB evidence, M3 24 GB falls back to <=24 GB (WinMac mt-174 18 GB).
        runs_no_m3_exact24 = [r for r in runs if not (r.get("family") == "m3" and 20 <= int(r.get("ram_gb") or 0) <= 28)]
        winner, reason = build.recommend_port(projects, runs_no_m3_exact24, chip="m3", ram_gb=24)
        self.assertEqual(winner["id"], "winmac-sahib453")
        self.assertIn("fallback outside requested tier", reason)
        # Without <=24 GB M3 evidence, M3 24 GB must report insufficient verified evidence.
        runs_no_m3_le24 = [r for r in runs if not (r.get("family") == "m3" and int(r.get("ram_gb") or 0) <= 24)]
        winner, reason = build.recommend_port(projects, runs_no_m3_le24, chip="m3", ram_gb=24)
        self.assertIsNone(winner)
        self.assertIn("Insufficient verified evidence", reason)
        winner, _ = build.recommend_port(projects, runs, chip="m5", ram_gb=24)
        self.assertTrue(any(r["project_id"] == winner["id"] and r["family"] == "m5"
                            and r["verification"] == "Verified" and 20 <= r["ram_gb"] <= 28
                            and not build.is_regression(r) for r in runs))

    def test_rejects_mismatches_and_regressions(self):
        for change in ({"family": "m5"}, {"ram_gb": 32}, {"verification": "Self-reported"},
                       {"scene": "Regression on Air"}, {"fps_label": "20 FPS REGRESSION"},
                       {"is_regression": True}):
            with self.subTest(change=change):
                winner, _ = build.recommend_port([self.port], [dict(self.run_data, **change)],
                                                chip="m3", ram_gb=24)
                self.assertIsNone(winner)
        regression = dict(self.run_data, is_regression=True, date="2026-12-21")
        _, reason = build.recommend_port([self.port], [regression, self.run_data])
        self.assertIn("latest 2026-12-01", reason)

    def test_compare_evidence_and_native_fps(self):
        page = html.unescape(read(DOCS / "compare/index.html"))
        for pid, tid in (("scarlettmac", "mt-158"), ("3r1-graphics-macos", "mt-054")):
            row = next(s for s in re.findall(r"<tr>(.*?)</tr>", page, re.S) if f'#proj-{pid}"' in s)
            run = next(m for m in build.load_json("mac_tests.json") if m["id"] == tid)
            for value in (tid, run["fps_label"], run["verification"]):
                self.assertIn(value, row)
        self.assertIn("3dda229", page)
        self.assertNotIn("#492", page)
        self.assertNotIn("v0.1.13", page)
        self.assertNotIn("v0.1.16", page)
        hub_16 = html.unescape(read(DOCS / "16gb/index.html"))
        hub_16_live = re.sub(r'<table class="hw-table mt-table">.*?</table>', "", hub_16, flags=re.S)
        self.assertNotIn('id="active-alert"', hub_16_live)
        self.assertNotIn("#492", hub_16_live)
        self.assertNotIn("v0.1.13", hub_16_live)
        self.assertNotIn("v0.1.16", hub_16_live)
        self.assertNotIn("stay on v0.1.13", hub_16)
        home = read(DOCS / "index.html")
        home_live = re.sub(r'<details id="changelog-details".*?</details>', "", home, flags=re.S)
        home_live_no_cards = re.sub(r'<details class="rc-tech-details".*?</details>', "", home_live, flags=re.S)
        home_live_no_tables = re.sub(r'<table class="hw-table mt-table">.*?</table>', "", home_live_no_cards, flags=re.S)
        eco = build.load_json("ecosystem.json")
        winmac_lch = next(l for l in eco["launchers"] if l["id"] == "winmac-launcher-macos")
        americas_lch = next(l for l in eco["launchers"] if l["id"] == "americas-launcher-macos")
        self.assertIn(winmac_lch["version"], home_live_no_tables)
        self.assertIn(americas_lch["version"], home_live_no_tables)
        self.assertIn("Mods page", home_live_no_tables)
        self.assertNotIn('id="active-alert"', home_live_no_tables)
        self.assertNotIn("#492", home_live_no_tables)
        self.assertNotIn("v0.1.16", home_live_no_tables)
        self.assertNotIn("stay on v0.1.13", home)
        for sec_id in ("mac-launcher", "hardware", "faq"):
            m_sec = re.search(rf'id="{sec_id}"[^>]*>(.*?)</(?:aside|section)>', home, re.S)
            self.assertIsNotNone(m_sec, sec_id)
            self.assertNotIn("#492", m_sec.group(1), sec_id)
            self.assertNotIn("v0.1.13", m_sec.group(1), sec_id)
            self.assertNotIn("v0.1.16", m_sec.group(1), sec_id)
        self.assertIn('id="dev-breakthroughs"', home)
        book = build.load_json("playbook.json")
        self.assertIn(f'Playbook {book["meta"]["version"]} · {len(book["guides"])} Blueprints', home)
        self.assertIn(f'{book["meta"]["version"]} Delta ↗', home)
        featured = book["meta"]["featured_breakthroughs"]
        self.assertEqual(len(featured), 3)
        for item in featured:
            self.assertIn(f'id="{item["id"]}"', home)
            self.assertIn(f'href="playbook/guides/{item["guide_slug"]}/"', home)
        self.assertIn('href="playbook/delta.md"', home)
        tests = build.load_json("mac_tests.json")
        self.assertGreaterEqual(len(tests), 200)
        self.assertIn(f">{len(tests)}<", home)
        latest_api = json.loads(read(DOCS / "api/v1/latest.json"))
        self.assertEqual(len(latest_api["mac_tests"]), len(tests))
        for lang in build.SUPPORTED_LANGS:
            raw = read(DOCS / f"data-tests-{lang}.js").split(" = ", 1)[1].strip().rstrip(";")
            rows = json.loads(raw)
            for field in ("id", "fps_avg", "fps_median", "frame_generation"):
                self.assertEqual([r[field] for r in rows], [r[field] for r in tests])
            self.assertTrue(next(r for r in rows if r["id"] == "mt-160")["is_regression"])

    def test_no_duplicate_recommendations(self):
        for path in ("compare/index.html", "llms.txt"):
            self.assertIsNone(publish.duplicate_recommendation(read(DOCS / path)), path)
        self.assertTrue(publish.duplicate_recommendation("WinMac (sahib453) or <b>WinMac (sahib453)</b>"))
        a = dict(self.port, name="A", track="fast_track")
        self.assertEqual(build.fast_track_choices(a, a, None), "A")
        self.assertEqual(build.fast_track_choices(a, a, dict(a, id="b", name="B")), "A or B")


class PlaybookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = build.load_json("playbook.json")
        cls.catalogs = {p.name: read(p) for p in (DOCS / "playbook/catalog").glob("*.md")}

    def test_lossless_catalogs(self):
        mapping = {"patterns.md": ("patterns",), "dead-ends.md": ("dead_ends",),
                   "hypotheses.md": ("hypotheses",),
                   "traps-errata.md": ("traps", "compiler_errata", "guest_quirks")}
        self.assertEqual(set(self.catalogs), set(mapping))
        self.assertEqual(json.loads(read(DOCS / "playbook.json")), self.book)

        def leaves(value):
            if isinstance(value, dict):
                for v in value.values():
                    yield from leaves(v)
            elif isinstance(value, list) and value:
                for v in value:
                    yield from leaves(v)
            else:
                yield str(value)

        for filename, sections in mapping.items():
            body = self.catalogs[filename]
            rows = [item for section in sections for item in self.book[section]]
            headings = re.findall(r"^### (\S+)$", body, re.M)
            self.assertCountEqual(headings, [item["id"] for item in rows])
            entries = dict(zip(headings, re.split(r"^### \S+$", body, flags=re.M)[1:]))
            for row in rows:
                with self.subTest(filename=filename, entry=row["id"]):
                    entry = entries[row["id"]]
                    for field, value in row.items():
                        if field != "id":
                            self.assertIn(f"**{field}**", entry)
                            for leaf in leaves(value):
                                self.assertIn(leaf, entry)

    def test_guide_version_parity(self):
        guides = self.book["guides"]
        self.assertEqual(len(guides), 17)
        for guide in guides:
            name = guide["slug"] + ".md"
            source = read(ROOT / "data/guides" / name)
            self.assertEqual(source, read(DOCS / "playbook/guides" / name))
            self.assertTrue(guide["title"].endswith(f" ({guide['version']})"))
            self.assertTrue(source.splitlines()[2].startswith(
                f"> **Blueprint `{guide['version']}` · `Playbook {self.book['meta']['version']}` · "))

    def test_validation_rejects_stale_titles_headers_and_missing_entries(self):
        bad = copy.deepcopy(self.book)
        bad["guides"][0]["version"] = "v0.0"
        with self.assertRaisesRegex(ValueError, "title"):
            build.validate_playbook(bad)
        bad["guides"][0]["title"] = "Old (v0.0)"
        with self.assertRaisesRegex(ValueError, "line 3"):
            build.validate_playbook(bad)
        catalogs = self.catalogs.copy()
        catalogs["patterns.md"] = catalogs["patterns.md"].replace("### ", "## ", 1)
        with self.assertRaisesRegex(ValueError, "IDs mismatch"):
            build.validate_playbook(self.book, catalogs=catalogs)
        with self.assertRaisesRegex(ValueError, "65000"):
            build.validate_playbook(self.book, playbook_md="é" * 32501)

    def test_markdown_budgets_links_and_conflicts(self):
        core = read(DOCS / "playbook.md")
        router = read(DOCS / "playbook/index.md")
        self.assertLessEqual(len(core.encode()), 65000)
        self.assertLessEqual(len(router.encode()), 8500)
        for path in [*("catalog/" + name for name in self.catalogs),
                     *("guides/" + g["slug"] + ".md" for g in self.book["guides"])]:
            self.assertIn(f"](playbook/{path})", core)
            self.assertIn(f"]({path})", router)
        for b in self.book["bottlenecks"]:
            self.assertIn(b["id"], core)
        for pattern in self.book["patterns"]:
            for edge in pattern["do_not_combine_with"]:
                self.assertIn(edge["reason"], core)
                self.assertIn(edge["id"], core)


class SiteTests(unittest.TestCase):
    def test_fds_local_avatar_and_asset_prefixes(self):
        icon_path = DOCS / "assets/florida-driving-sim-icon.png"
        self.assertTrue(icon_path.is_file())
        raw = icon_path.read_bytes()
        self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertLessEqual(len(raw), 15000)
        w = int.from_bytes(raw[16:20], "big")
        h = int.from_bytes(raw[20:24], "big")
        self.assertEqual((w, h), (96, 96))

        for prefix in ("", "../", "../../"):
            frag = build.avatar_img_html(
                "FD", "", use_github_avatar=False,
                local_avatar="assets/florida-driving-sim-icon.png",
                asset_prefix=prefix,
            )
            self.assertIn(f'src="{prefix}assets/florida-driving-sim-icon.png"', frag)
            self.assertIn('width="48" height="48"', frag)

        for lang in build.SUPPORTED_LANGS:
            prefix = "" if lang == "en" else "../"
            page = read(DOCS / ("" if lang == "en" else lang) / "index.html")
            expected_src = f'src="{prefix}assets/florida-driving-sim-icon.png"'
            self.assertIn(expected_src, page, lang)
            card = page.split('id="proj-florida-driving-sim"', 1)[1].split("</article>", 1)[0]
            self.assertIn(expected_src, card, lang)

    def test_no_em_dashes(self):
        for path in [ROOT / "data/i18n/ui.json", ROOT / "scripts/build.py", *DOCS.rglob("*.html")]:
            self.assertNotIn("\u2014", html.unescape(read(path)), str(path))

    def test_aa_contrast_and_negative_controls(self):
        css = read(DOCS / "style.css")
        self.assertAlmostEqual(publish.contrast_ratio("#ffffff", "#000000"), 21)
        ratios = publish.verify_contrast(css)
        self.assertEqual(set(ratios), {"light", "dark"})
        for value in ratios.values():
            self.assertGreaterEqual(value, 4.5)
        for old, new in (("--green: #047857", "--green: #bbbbbb"),
                         ("--text-3: #9191ab", "--text-3: #121212"),
                         ("--on-pink: #0a0a10", "--on-pink: #ffffff")):
            with self.assertRaisesRegex(ValueError, "contrast"):
                publish.verify_contrast(css.replace(old, new))

    def test_navigation_and_elapsed_days(self):
        meta = build.load_json("meta.json")
        times = [datetime.fromisoformat(meta[k].replace("Z", "+00:00"))
                 for k in ("last_updated_utc", "dump_released_utc")]
        days = (times[0] - times[1]).days
        for lang in build.SUPPORTED_LANGS:
            prefix = "" if lang == "en" else "../"
            page = read(DOCS / ("" if lang == "en" else lang) / "index.html")
            self.assertIn(f'id="cd-d">{days:02d}</span>', page)
            navs = re.findall(r'<nav class="(?:nav-links|mobile-nav)".*?>(.*?)</nav>', page, re.S)
            self.assertEqual(len(navs), 2)
            for nav in navs:
                self.assertEqual(re.findall(r'href="([^"]+)"', nav),
                                 [prefix + path if path != "#mac-tests" else path for path in
                                  ("playbook/", "compare/", "16gb/", "fixes/", "#mac-tests", "bench/")])
            for pid, slug in build.PORT_HUB_BY_PID.items():
                card = page.split(f'id="proj-{pid}"', 1)[1].split("</article>", 1)[0]
                self.assertIn(f'href="{prefix}ports/{slug}/"', card)

    def test_sitemap_and_seo(self):
        sitemap = ET.parse(DOCS / "sitemap.xml")
        urls = {loc.text for loc in sitemap.findall(".//{*}loc")}
        self.assertEqual(len(urls), 39)
        for path in ("air-mod", "m6", "ports/winmac", "ports/florida-driving-sim", "ports/vodka-macos", "ports/macbox-gdk", "ports/baremetalvi"):
            self.assertIn(f"https://metalwatch-vi.github.io/{path}/", urls)
            page = read(DOCS / path / "index.html")
            if path == "m6":
                self.assertNotRegex(re.search("<h1.*?</h1>", page).group(), "M6 (Pro|Max)")
                continue
            title = re.search(r"<title>(.*?)</title>", page).group(1)
            desc = re.search(r'<meta name="description" content="([^"]*)"', page).group(1)
            self.assertLessEqual(len(html.unescape(title)), 65)
            self.assertLessEqual(len(html.unescape(desc)), 158)

    def test_offline_links_and_copy(self):
        for path in DOCS.rglob("*.html"):
            page = read(path)
            if "app.js?v=" in page:
                page += read(DOCS / "app.js")
            self.assertIn(build.FILE_LINKS_JS.strip(), page, str(path))
            notes = re.findall(r'<div class="mt-note-txt"[^>]+>', page)
            if notes:
                self.assertIn(build.NOTE_TOGGLE_JS.strip(), page)
                for tag in notes:
                    self.assertIn('role="button" tabindex="0"', tag)
        page = read(DOCS / "playbook/index.html")
        md = re.search(r'<template id="pb-offline-md">(.*?)</template>', page, re.S).group(1)
        self.assertEqual(html.unescape(md), read(DOCS / "playbook/index.md"))
        self.assertLess(page.index("if (offline)"), page.index("fetch('../playbook.md')"))
        pb_data_path = DOCS / "playbook/playbook-data.js"
        pb_js_path = DOCS / "playbook/playbook.js"
        self.assertTrue(pb_data_path.is_file(), "Missing docs/playbook/playbook-data.js")
        self.assertTrue(pb_js_path.is_file(), "Missing docs/playbook/playbook.js")
        self.assertIn('<script src="playbook-data.js?v=', page)
        self.assertIn('<script src="playbook.js?v=', page)
        pb_data_txt = read(pb_data_path)
        pb_js_txt = read(pb_js_path)
        self.assertTrue(pb_data_txt.startswith("window.MW_PB_CAT = "))
        self.assertNotIn("fetch(", pb_data_txt)
        self.assertNotIn("fetch(", pb_js_txt)

    def test_shared_publish_gates(self):
        checks = (
            "check_anti_dmca", "check_site_integrity", "check_ssot_integrity",
            "check_history_coherence", "check_recommendations_parity",
            "check_wave1_contracts", "warn_ops_sizes",
        )
        with patch.object(publish, "run") as run:
            run.return_value.stdout = ""
            for rebuild in (False, True):
                with self.subTest(rebuild=rebuild), patch.multiple(publish, **dict.fromkeys(checks, DEFAULT)) as gates:
                    run.reset_mock()
                    publish.run_all_gates(rebuild=rebuild, allow_stale=True)
                    for gate in gates.values():
                        gate.assert_called_once_with()
                    commands = [call.args[0][1:] for call in run.call_args_list]
                    self.assertEqual(["scripts/build.py"] in commands, rebuild)


if __name__ == "__main__":
    unittest.main()
