"""Wave B contracts: 5 Flagship Port Hubs, /air-mod/, /compare/, /fixes/, GEO/AI search assets, MW-Score SVG badges, and ops/MEMORY.md."""

import html
import json
from pathlib import Path
import re
import unittest
import xml.etree.ElementTree as ET

from scripts import build


ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
EXPECTED_HUBS = ("winmac", "florida-driving-sim", "vodka-macos", "baremetalvi", "macbox-gdk")


def read(path):
    return path.read_text(encoding="utf-8")


def parse_jsonld_graph(html_text):
    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html_text, re.S)
    if len(blocks) != 1:
        raise AssertionError(f"Expected 1 JSON-LD block, found {len(blocks)}")
    return json.loads(blocks[0])["@graph"]


class WaveBFlagshipPortHubTests(unittest.TestCase):
    def test_five_flagship_hubs_sitemap_seo_jsonld_and_badges(self):
        sitemap = ET.parse(DOCS / "sitemap.xml")
        urls = {loc.text for loc in sitemap.findall(".//{*}loc")}
        self.assertEqual(len(urls), 36)
        self.assertEqual(len(list(DOCS.rglob("*.html"))), 37)
        self.assertFalse((DOCS / "ports/hybridmac/index.html").exists())
        self.assertNotIn("https://metalwatch-vi.github.io/ports/hybridmac/", urls)

        for slug in EXPECTED_HUBS:
            with self.subTest(hub=slug):
                self.assertIn(f"https://metalwatch-vi.github.io/ports/{slug}/", urls)
                page_path = DOCS / "ports" / slug / "index.html"
                self.assertTrue(page_path.is_file())
                txt = read(page_path)
                self.assertNotIn("\u2014", html.unescape(txt))
                self.assertNotIn("data-umami-event", txt)

                title = html.unescape(re.search(r"<title>(.*?)</title>", txt, re.S).group(1)).strip()
                desc = html.unescape(re.search(r'<meta name="description" content="([^"]*)"', txt).group(1)).strip()
                self.assertLessEqual(len(title), 60, f"{slug} title={title!r}")
                self.assertLessEqual(len(desc), 155, f"{slug} desc={desc!r}")

                # Answer-First Citation Capsule directly below <h1>
                self.assertRegex(txt, r'<h1 class="hub-h1">.*?</h1>\s*<section class="verdict-capsule" id="verdict"')
                self.assertIn("MW-Score v2.1", txt)
                self.assertIn("zero Frame Gen", txt)

                # Maintainer badge embed box with allowlisted zero-prop KPI
                self.assertIn(f'data-mw-kpi="badge:{slug}"', txt)
                self.assertRegex(txt, r'<img src="\.\./\.\./badges/mw-[a-z0-9-]+\.svg"[^>]*width="\d+" height="20"')

                # Accessible tables with <caption>, <th scope="col">, explicit units
                tables = re.findall(r"<table\b[^>]*>(.*?)</table>", txt, re.S)
                self.assertGreaterEqual(len(tables), 2)
                for tbl in tables:
                    self.assertIn("<caption>", tbl)
                    self.assertIn('<th scope="col">', tbl)
                    self.assertIn("FPS", tbl)
                    self.assertIn("GB", tbl)

                # JSON-LD: TechArticle + SoftwareSourceCode + BreadcrumbList + FAQPage (3 Q&As, no downloadUrl / AggregateRating)
                graph = parse_jsonld_graph(txt)
                raw_ld = json.dumps(graph)
                self.assertNotIn("downloadUrl", raw_ld)
                self.assertNotIn("AggregateRating", raw_ld)

                tech = next((n for n in graph if isinstance(n.get("@type"), list) and "TechArticle" in n["@type"]), None)
                self.assertIsNotNone(tech, slug)
                self.assertIn("WebPage", tech["@type"])
                about = tech.get("about") or {}
                self.assertEqual(about.get("@type"), "SoftwareSourceCode")
                self.assertTrue(about.get("name"))
                self.assertTrue(about.get("version"))
                self.assertTrue(str(about.get("codeRepository") or "").startswith("https://"))
                self.assertEqual(about.get("runtimePlatform"), "Apple Silicon ARM64 / macOS Metal 3-4")

                self.assertTrue(any(n.get("@type") == "BreadcrumbList" for n in graph))
                faq = next((n for n in graph if n.get("@type") == "FAQPage"), None)
                self.assertIsNotNone(faq)
                self.assertEqual(len(faq.get("mainEntity") or []), 3)

    def test_hub_specific_provenance_and_anchors(self):
        fds = html.unescape(read(DOCS / "ports/florida-driving-sim/index.html"))
        self.assertIn('id="16gb"', fds)
        self.assertIn("codeberg.org/RobinWithoutBatman/florida-driving-sim", fds)
        self.assertIn("CrossArchitecture", fds)
        self.assertIn("Rosetta 2", fds)
        for tid in ("mt-205", "mt-220", "mt-221", "mt-218"):
            self.assertIn(tid, fds)
        self.assertIn("M1 runs are 32 GB so far", fds)
        self.assertIn('href="../winmac/"', fds)
        self.assertIn('href="../../compare/"', fds)
        self.assertIn('href="../../16gb/#m6-16gb"', fds)
        self.assertIn('href="../../bench/"', fds)

        vodka = html.unescape(read(DOCS / "ports/vodka-macos/index.html"))
        self.assertIn('id="vs-americas-launcher"', vodka)
        self.assertIn("macos-vodka", vodka)
        self.assertIn("skuza-oss/vodka", vodka)
        self.assertIn("vodka-continued", vodka)
        self.assertIn("Anachronic", vodka)
        self.assertIn("D3DMetal 4.0b4", vodka)
        self.assertIn("#40", vodka)
        self.assertIn("Americas Launcher MacOS", vodka)

        winmac = html.unescape(read(DOCS / "ports/winmac/index.html"))
        self.assertIn('id="issue-538"', winmac)
        self.assertIn("#546", winmac)
        self.assertIn("v0.1.16", winmac)
        self.assertNotIn('id="active-alert"', winmac)


class WaveBAirCompareFixesAndGeoTests(unittest.TestCase):
    def test_air_mod_clean_h1_matrix_comparison_and_faq(self):
        air = html.unescape(read(DOCS / "air-mod/index.html"))
        self.assertIn('<h1 class="hub-h1">MacBook Air M4 & M5 Thermal Pad Mod: Temps, Placement & Risks</h1>', air)
        self.assertIn('id="m5-thickness-table"', air)
        self.assertIn('id="m4"', air)
        self.assertIn('id="m5"', air)
        self.assertIn("1.0 mm", air)
        self.assertIn("mt-121", air)
        self.assertIn("mt-224", air)
        self.assertIn("Internal 1.0 mm Thermal Pad vs External Cooling Pad", air)

        graph = parse_jsonld_graph(air)
        self.assertTrue(any(isinstance(n.get("@type"), list) and "TechArticle" in n["@type"] for n in graph))
        self.assertTrue(any(n.get("@type") == "BreadcrumbList" for n in graph))
        faq = next((n for n in graph if n.get("@type") == "FAQPage"), None)
        self.assertIsNotNone(faq)
        self.assertEqual(len(faq.get("mainEntity") or []), 4)

    def test_compare_and_fixes_anchors_and_links(self):
        cmp_html = html.unescape(read(DOCS / "compare/index.html"))
        self.assertIn('id="verdict"', cmp_html)
        self.assertIn('id="winmac-vs-baremetalvi"', cmp_html)
        self.assertIn('id="launchers"', cmp_html)
        self.assertIn('id="hybridmac"', cmp_html)
        self.assertIn('href="../ports/florida-driving-sim/"', cmp_html)
        self.assertIn('href="../ports/vodka-macos/"', cmp_html)
        self.assertIn('href="../fixes/#americas-launcher-macos"', cmp_html)
        self.assertIn('href="../#mac-launcher"', cmp_html)
        self.assertIn("Americas Launcher MacOS", cmp_html)
        self.assertIn("WinMac.app", cmp_html)

        fixes_html = html.unescape(read(DOCS / "fixes/index.html"))
        self.assertIn('id="americas-launcher-macos"', fixes_html)
        self.assertIn("shader cache", fixes_html.lower())
        self.assertIn("vodka-macos", fixes_html)
        self.assertIn('href="../ports/vodka-macos/#vs-americas-launcher"', fixes_html)

    def test_16gb_and_playbook_symbol_index(self):
        hub_16 = html.unescape(read(DOCS / "16gb/index.html"))
        self.assertIn('id="verdict"', hub_16)
        self.assertIn('id="m6-16gb"', hub_16)
        self.assertIn("27.4 median native FPS", hub_16)
        self.assertIn("26.9 avg native FPS", hub_16)
        self.assertIn("<caption>", hub_16)

        pb_html = html.unescape(read(DOCS / "playbook/index.html"))
        self.assertIn('id="symbol-index"', pb_html)
        sym_sec = re.search(r'<section[^>]*id="symbol-index"[^>]*>(.*?)</section>', pb_html, re.S).group(1)
        expected_symbols = (
            "MTL4CounterHeap",
            "KK_WORKAROUND_13",
            "FB22683138",
            "PTHREAD_YIELD_TO_ZERO=0",
            "WINMAC_METAL_SMALL_ATOMICS",
            "GroupsStateAcrossBarrier",
            "MTLResidencySet",
            "HW-TSO",
            "TBDR",
        )
        pb_corpus = read(ROOT / "data/playbook.json") + "\n" + "\n".join(
            read(p) for p in sorted((ROOT / "data/guides").glob("*.md"))
        )
        for sym in expected_symbols:
            self.assertIn(sym, pb_corpus, f"Symbol {sym} not backed by playbook/guides")
            self.assertIn(f"<code>{sym}</code>", sym_sec)
        self.assertRegex(sym_sec, r'href="guides/[a-z0-9-]+/"')

    def test_mw_score_badges_and_legacy_preserved(self):
        meta = build.load_json("meta.json")
        projects = build.load_json("projects.json")
        mac_tests = build.load_json("mac_tests.json")
        as_of = meta["last_updated_utc"][:10]
        by_id = {p["id"]: p for p in projects}

        for pid in ("winmac-sahib453", "florida-driving-sim", "vodka-macos", "baremetalvi"):
            mw_svg = DOCS / "badges" / f"mw-{pid}.svg"
            legacy_svg = DOCS / "badges" / f"{pid}.svg"
            self.assertTrue(mw_svg.is_file(), f"Missing {mw_svg}")
            self.assertTrue(legacy_svg.is_file(), f"Missing legacy {legacy_svg}")
            mw_res = build.compute_mw_score_v21(by_id[pid], mac_tests, as_of_day=as_of)
            mw_txt = read(mw_svg)
            self.assertIn("MW-Score v2.1", mw_txt)
            self.assertIn(f"{mw_res['score']:.1f} {mw_res['grade']}", mw_txt)
            self.assertIn("%", read(legacy_svg))

        self.assertTrue((DOCS / "badges/mw-fast-leader.svg").is_file())
        self.assertTrue((DOCS / "badges/mw-native-leader.svg").is_file())
        self.assertIn("badges/mw-<project-id>.svg", read(ROOT / "README.md"))

    def test_llms_txt_definitions_hubs_anchors_and_blueprints(self):
        llms = read(DOCS / "llms.txt")
        self.assertNotIn("\u2014", llms)
        for term in ("Native FPS", "Pure ARM64", "MW-Score v2.1"):
            self.assertIn(term, llms)
        for slug in EXPECTED_HUBS:
            self.assertIn(f"https://metalwatch-vi.github.io/ports/{slug}/", llms)
        for anchor in (
            "https://metalwatch-vi.github.io/16gb/#m6-16gb",
            "https://metalwatch-vi.github.io/compare/#winmac-vs-baremetalvi",
            "https://metalwatch-vi.github.io/compare/#launchers",
            "https://metalwatch-vi.github.io/fixes/#americas-launcher-macos",
            "https://metalwatch-vi.github.io/air-mod/#m5-thickness-table",
            "https://metalwatch-vi.github.io/playbook/#symbol-index",
            "https://metalwatch-vi.github.io/ports/winmac/#issue-538",
            "https://metalwatch-vi.github.io/ports/florida-driving-sim/#16gb",
            "https://metalwatch-vi.github.io/ports/vodka-macos/#vs-americas-launcher",
        ):
            self.assertIn(anchor, llms)
        pb = build.load_json("playbook.json")
        self.assertEqual(len(pb["guides"]), 14)
        for g in pb["guides"]:
            self.assertIn(f"https://metalwatch-vi.github.io/playbook/guides/{g['slug']}/", llms)
            self.assertIn(f"https://metalwatch-vi.github.io/playbook/guides/{g['slug']}.md", llms)

    def test_ops_memory_baseline_and_byte_budget(self):
        mem_path = ROOT / "ops/MEMORY.md"
        if not mem_path.is_file():
            self.skipTest("local-only ops/MEMORY.md is gitignored and absent in CI")
        raw = mem_path.read_bytes()
        self.assertLessEqual(len(raw), 8192, f"ops/MEMORY.md exceeded 8192 B: {len(raw)} B")
        txt = raw.decode("utf-8")
        self.assertNotIn("\u2014", txt)
        for token in (
            "2026-12-27 Baseline",
            "606 clicks",
            "10.4k impr",
            "metalwatch-vi.github.io",
            "2027-01-01",
            "umami_sample_rate=1.0",
            "1 + num_props",
            "hybridmac",
        ):
            self.assertIn(token, txt)


if __name__ == "__main__":
    unittest.main()
