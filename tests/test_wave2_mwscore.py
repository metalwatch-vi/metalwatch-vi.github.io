"""Wave 2 contracts: MW-Score v2.0, 7-day progress pulse, Hero Spotlight, compact cards, and 390px mobile benchmarks."""

import copy
from datetime import date
import html
import json
from pathlib import Path
import re
import unittest

from scripts import build


ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def read(path):
    return path.read_text(encoding="utf-8")


class MWScoreV2Tests(unittest.TestCase):
    def setUp(self):
        self.base_proj = {
            "id": "demo-port",
            "name": "Demo Port",
            "track": "fast_track",
            "archived": False,
            "verification": "Verified",
            "score": 70.0,
            "updated_at": "2026-12-21",
            "scoring": {"playable": True, "story": 0.2, "rendering": 0.5, "fps_avg": 25.0, "stability": 0.35},
            "blockers": [],
            "mw_v2": {
                "visuals": {
                    "world_lit": 2.5,
                    "characters_faces": 2.5,
                    "water_fog_color": 2.5,
                    "rt_tier": "hw",
                    "upscaling": 2.0,
                    "display_polish": 1.5,
                },
                "stability": {"endurance_min": 60, "pacing": 2.0, "features": 2.0},
                "arch_tier": "arm64_default",
                "accessibility_tier": "native_app_1click",
            },
        }
        self.base_run = {
            "id": "t-base",
            "project_id": "demo-port",
            "family": "m4",
            "mac": "Mac mini M4 (10c)",
            "gpu_cores": 10,
            "ram_gb": 16,
            "profile": "Series S · 720p",
            "resolution": "1280x720",
            "fps_median": 20.0,
            "fps_avg": 20.0,
            "fps_sort": 20.0,
            "verification": "Verified",
            "status": "Verified",
            "date": "2026-12-21",
            "frame_generation": "off",
        }
        self.high_run = {
            "id": "t-high",
            "project_id": "demo-port",
            "family": "m5",
            "mac": "MacBook Pro M5 Max (40c)",
            "gpu_cores": 40,
            "ram_gb": 64,
            "profile": "Series S · 1080p",
            "resolution": "1920x1080",
            "fps_median": 30.0,
            "fps_avg": 30.0,
            "fps_sort": 30.0,
            "verification": "Verified",
            "status": "Verified",
            "date": "2026-12-21",
            "frame_generation": "off",
        }

    def test_determinism_and_pre_playable(self):
        r1 = build.compute_mw_score_v2(self.base_proj, [self.base_run, self.high_run], as_of_day="2026-12-21")
        r2 = build.compute_mw_score_v2(self.base_proj, [self.base_run, self.high_run], as_of_day="2026-12-21")
        self.assertEqual(r1, r2)

        pre = copy.deepcopy(self.base_proj)
        pre["score"] = 45.0
        pre["scoring"]["playable"] = False
        pre_res = build.compute_mw_score_v2(pre, [self.high_run], as_of_day="2026-12-21")
        self.assertEqual(pre_res["score"], 27.0)
        self.assertFalse(pre_res["playable"])
        self.assertEqual(pre_res["breakdown"]["perf"], 0.0)

    def test_base_air_isolated_from_pro_max_ultra(self):
        only_ultra = dict(self.high_run, mac="Mac Studio M5 Ultra (80c)", gpu_cores=80, fps_median=60.0, fps_avg=60.0)
        res_ultra = build.compute_mw_score_v2(self.base_proj, [only_ultra], as_of_day="2026-12-21")
        self.assertEqual(res_ultra["breakdown"]["perf_base"], 0.0)
        self.assertEqual(res_ultra["breakdown"]["perf_high"], 15.0)

        only_m4_pro = dict(self.high_run, mac="MacBook Pro M4 Pro", gpu_cores=None, fps_median=45.0, fps_avg=45.0)
        res_pro = build.compute_mw_score_v2(self.base_proj, [only_m4_pro], as_of_day="2026-12-21")
        self.assertEqual(res_pro["breakdown"]["perf_base"], 0.0)
        self.assertAlmostEqual(res_pro["breakdown"]["perf_high"], 12.5, places=2)

        res_with_base = build.compute_mw_score_v2(self.base_proj, [self.base_run, only_ultra], as_of_day="2026-12-21")
        self.assertEqual(res_with_base["breakdown"]["perf_base"], 4.0)

    def test_scaling_past_30_toward_60_native_fps(self):
        r30 = build.compute_mw_score_v2(self.base_proj, [dict(self.high_run, fps_median=30.0, fps_avg=30.0)], as_of_day="2026-12-21")
        r45 = build.compute_mw_score_v2(self.base_proj, [dict(self.high_run, fps_median=45.0, fps_avg=45.0)], as_of_day="2026-12-21")
        r60 = build.compute_mw_score_v2(self.base_proj, [dict(self.high_run, fps_median=60.0, fps_avg=60.0)], as_of_day="2026-12-21")
        self.assertEqual(r30["breakdown"]["perf_high"], 10.0)
        self.assertEqual(r45["breakdown"]["perf_high"], 12.5)
        self.assertEqual(r60["breakdown"]["perf_high"], 15.0)
        self.assertLess(r30["score"], r45["score"])
        self.assertLess(r45["score"], r60["score"])

        b20 = build.compute_mw_score_v2(self.base_proj, [dict(self.base_run, fps_median=20.0, fps_avg=20.0)], as_of_day="2026-12-21")
        b25 = build.compute_mw_score_v2(self.base_proj, [dict(self.base_run, fps_median=25.0, fps_avg=25.0)], as_of_day="2026-12-21")
        self.assertEqual(b20["breakdown"]["perf_base"], 4.0)
        self.assertEqual(b25["breakdown"]["perf_base"], 5.0)

    def test_series_s_vs_series_x_differentiation(self):
        ss = dict(self.high_run, profile="Series S · 720p", resolution="1280x720", fps_median=28.0)
        sx_1440 = dict(self.high_run, profile="Series X · 1440p", resolution="2560x1440", fps_median=22.0)
        uw_1440 = dict(self.high_run, profile="Series S · 3440x1440", resolution="3440x1440", fps_median=24.9)
        sx_4k = dict(self.high_run, profile="Series X · 4K", resolution="3840x2160", fps_median=28.0)
        self.assertEqual(build.compute_mw_score_v2(self.base_proj, [ss], as_of_day="2026-12-21")["breakdown"]["perf_console"], 1.0)
        self.assertEqual(build.compute_mw_score_v2(self.base_proj, [sx_1440], as_of_day="2026-12-21")["breakdown"]["perf_console"], 2.5)
        self.assertEqual(build.compute_mw_score_v2(self.base_proj, [uw_1440], as_of_day="2026-12-21")["breakdown"]["perf_console"], 2.5)
        self.assertEqual(build.compute_mw_score_v2(self.base_proj, [sx_4k], as_of_day="2026-12-21")["breakdown"]["perf_console"], 4.0)

    def test_wave25_live_rankings_and_climb_tips(self):
        meta = build.load_json("meta.json")
        projects = build.load_json("projects.json")
        mac_tests = build.load_json("mac_tests.json")
        as_of = meta["last_updated_utc"][:10]
        by_id = {p["id"]: build.compute_mw_score_v2(p, mac_tests, as_of_day=as_of) for p in projects}
        active_fast = sorted(
            (p for p in projects if not p.get("archived") and p.get("track") == "fast_track"),
            key=lambda p: (-by_id[p["id"]]["score"], -float(p.get("score") or 0.0), p["id"]),
        )
        active_native = sorted(
            (p for p in projects if not p.get("archived") and p.get("track") == "native"),
            key=lambda p: (-by_id[p["id"]]["score"], -float(p.get("score") or 0.0), p["id"]),
        )
        self.assertEqual(active_fast[0]["id"], "winmac-sahib453")
        self.assertEqual(by_id["winmac-sahib453"]["grade"], "S")
        self.assertEqual(active_fast[1]["id"], "florida-driving-sim")
        self.assertGreaterEqual(by_id["florida-driving-sim"]["score"], 86.0)
        self.assertEqual(by_id["florida-driving-sim"]["grade"], "A+")
        self.assertEqual(active_native[0]["id"], "baremetalvi")
        self.assertGreaterEqual(by_id["baremetalvi"]["score"], 71.0)
        self.assertGreater(by_id["winmac-sahib453"]["score"], by_id["florida-driving-sim"]["score"])
        self.assertGreater(by_id["florida-driving-sim"]["score"], by_id["hybridmac"]["score"])
        self.assertGreater(by_id["hybridmac"]["score"], by_id["vodka-macos"]["score"])
        self.assertGreater(by_id["vodka-macos"]["score"], by_id["baremetalvi"]["score"])
        self.assertGreater(by_id["baremetalvi"]["score"], by_id["srt54558-macbox-gdk"]["score"])
        self.assertGreater(by_id["srt54558-macbox-gdk"]["score"], by_id["0xjohnny-halfwave-metal"]["score"])
        self.assertGreaterEqual(by_id["zverdvd-m1-max"]["score"], 62.0)
        self.assertFalse(by_id["hybridmac"]["capped_self_reported"])
        self.assertFalse(by_id["florida-driving-sim"]["capped_self_reported"])

        i18n = {"ui": json.loads(read(ROOT / "data/i18n/ui.json")), "content": {}}
        t_py, _, _, _ = build.make_translators(i18n, "en")
        wm_p = next(p for p in projects if p["id"] == "winmac-sahib453")
        wm_tips = build.compute_mw_climb_tips(wm_p, by_id["winmac-sahib453"], t_py)
        self.assertTrue(wm_tips and all(isinstance(s, str) for s in wm_tips))
        self.assertFalse(any("#663" in s for s in wm_tips))

        pre_p = next(p for p in projects if not (p.get("scoring") or {}).get("playable"))
        pre_tips = build.compute_mw_climb_tips(pre_p, by_id[pre_p["id"]], t_py)
        self.assertTrue(pre_tips and all(isinstance(s, str) for s in pre_tips))

    def test_active_regression_penalty_and_winmac_live_blockers(self):
        # Clean fixture penalty math: warning (-1.0), major_regression (-2.0), disqualifying/cap (-4.0)
        for sev, expected_pen in (("warning", -1.0), ("major_regression", -2.0), ("disqualifying", -4.0)):
            fx = copy.deepcopy(self.base_proj)
            fx["blockers"] = [{"id": f"b-{sev}", "impact_state": "active", "severity": sev}]
            base_res = build.compute_mw_score_v2(self.base_proj, [self.high_run], as_of_day="2026-12-24")
            pen_res = build.compute_mw_score_v2(fx, [self.high_run], as_of_day="2026-12-24")
            self.assertEqual(pen_res["breakdown"]["penalty"], expected_pen)
            self.assertAlmostEqual(base_res["score"] - pen_res["score"], abs(expected_pen), places=1)

        heavy = copy.deepcopy(self.base_proj)
        heavy["blockers"] = [
            {"id": "b1", "impact_state": "active", "severity": "major_regression"},
            {"id": "b2", "impact_state": "active", "severity": "major_regression"},
            {"id": "b3", "impact_state": "active", "severity": "warning"},
        ]
        self.assertEqual(build.compute_mw_score_v2(heavy, [self.high_run], as_of_day="2026-12-24")["breakdown"]["penalty"], -4.0)

        # Live WinMac state: #492/#538/#663/#517 all resolved -> 91.1 (Grade S, 0 active penalty)
        meta = build.load_json("meta.json")
        projects = build.load_json("projects.json")
        mac_tests = build.load_json("mac_tests.json")
        as_of = meta["last_updated_utc"][:10]
        winmac = next(p for p in projects if p["id"] == "winmac-sahib453")
        b492 = next(b for b in winmac["blockers"] if b["id"] == "winmac-492")
        self.assertEqual(b492["ticket_state"], "closed")
        self.assertEqual(b492["impact_state"], "resolved")
        b538 = next(b for b in winmac["blockers"] if b["id"] == "winmac-538")
        self.assertEqual(b538["ticket_state"], "open")
        self.assertEqual(b538["impact_state"], "resolved")
        b663 = next(b for b in winmac["blockers"] if b["id"] == "winmac-663")
        self.assertEqual(b663["ticket_state"], "open")
        self.assertEqual(b663["impact_state"], "resolved")
        b517 = next(b for b in winmac["blockers"] if b["id"] == "winmac-517")
        self.assertEqual(b517["ticket_state"], "open")
        self.assertEqual(b517["impact_state"], "resolved")

        res = build.compute_mw_score_v2(winmac, mac_tests, as_of_day=as_of)
        self.assertEqual(res["breakdown"]["penalty"], 0.0)
        self.assertAlmostEqual(res["score"], 91.1, places=1)
        self.assertEqual(res["grade"], "S")

        # Dynamic 16-18 GB / Metal 4 alert banner auto-hides cleanly when 0 active warnings exist
        self.assertEqual(build.render_active_16gb_alert_html(projects), "")

        # Inject a synthetic active warning blocker to prove the dynamic banner & penalty trigger cleanly
        synth_copy = copy.deepcopy(winmac)
        synth_copy["blockers"].append({
            "id": "winmac-synth-999",
            "source": "sahib453/WinMac#999",
            "date": "2026-12-26",
            "ticket_state": "open",
            "impact_state": "active",
            "severity": "warning",
            "summary": "Synthetic 16 GB Metal 4 advisory check for dynamic banner verification.",
        })
        res_synth = build.compute_mw_score_v2(synth_copy, mac_tests, as_of_day=as_of)
        self.assertEqual(res_synth["breakdown"]["penalty"], -1.0)
        self.assertAlmostEqual(res["score"] - res_synth["score"], 1.0, places=1)
        banner_synth = build.render_active_16gb_alert_html([synth_copy])
        self.assertIn('id="active-alert"', banner_synth)
        self.assertIn("WinMac (sahib453)", banner_synth)
        self.assertIn("WARNING", banner_synth)
        self.assertIn("issues/999", banner_synth)
        self.assertNotIn("#492", banner_synth)
        self.assertNotIn("v0.1.13", banner_synth)

    def test_self_reported_hard_cap(self):
        sr = copy.deepcopy(self.base_proj)
        sr["verification"] = "Self-reported"
        runs = [
            dict(self.base_run, fps_median=60.0, fps_avg=60.0),
            dict(self.high_run, profile="Series X · 4K", resolution="3840x2160", fps_median=60.0, fps_avg=60.0),
        ]
        res = build.compute_mw_score_v2(sr, runs, as_of_day="2026-12-21")
        self.assertEqual(res["breakdown"]["perf"], 0.0)
        self.assertLessEqual(res["breakdown"]["breadth"], 1.0)
        self.assertLessEqual(res["score"], 52.0)
        self.assertEqual(res["grade"], "C-")
        self.assertIn("Unverified", res["grade_label"])
        self.assertTrue(res["capped_self_reported"])

        # Real data check: every Self-reported playable project in projects.json <= 52.0
        projects = build.load_json("projects.json")
        mac_tests = build.load_json("mac_tests.json")
        for p in projects:
            if p.get("verification") == "Self-reported" and (p.get("scoring") or {}).get("playable"):
                out = build.compute_mw_score_v2(p, mac_tests, as_of_day="2026-12-21")
                self.assertEqual(out["breakdown"]["perf"], 0.0, p["id"])
                self.assertLessEqual(out["breakdown"]["breadth"], 1.0, p["id"])
                self.assertLessEqual(out["score"], 52.0, p["id"])

    def test_activity_badge_independent_of_score(self):
        fresh = copy.deepcopy(self.base_proj)
        stale = copy.deepcopy(self.base_proj)
        fresh["updated_at"] = "2026-12-21"
        stale["updated_at"] = "2026-10-01"
        rf = build.compute_mw_score_v2(fresh, [self.high_run], as_of_day="2026-12-21")
        rs = build.compute_mw_score_v2(stale, [self.high_run], as_of_day="2026-12-21")
        self.assertEqual(rf["activity_status"], "Very Active")
        self.assertEqual(rs["activity_status"], "Dormant")
        self.assertEqual(rf["score"], rs["score"])


class Wave2ArtifactsAndSiteTests(unittest.TestCase):
    def test_progress_json_deterministic_counts(self):
        meta = build.load_json("meta.json")
        projects = build.load_json("projects.json")
        mac_tests = build.load_json("mac_tests.json")
        expected = build.compute_progress_pulse(meta, projects, mac_tests)
        on_disk = json.loads(read(DOCS / "progress.json"))
        self.assertEqual(on_disk, expected)
        self.assertEqual(on_disk["window_days"], 7)
        as_of = date.fromisoformat(meta["last_updated_utc"][:10])
        cur_start, prev_start, prev_end = build.progress_dates(as_of)

        def _run_day(run):
            s = str(run.get("tested_at") or run.get("date") or "")[:10]
            return date.fromisoformat(s) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else None

        ver_7d = sum(
            1 for r in mac_tests
            if (r.get("verification") or r.get("status")) == "Verified"
            and (_run_day(r) is not None and cur_start <= _run_day(r) <= as_of)
        )
        ver_prev = sum(
            1 for r in mac_tests
            if (r.get("verification") or r.get("status")) == "Verified"
            and (_run_day(r) is not None and prev_start <= _run_day(r) <= prev_end)
        )
        active_upd = sum(
            1 for p in projects
            if not p.get("archived")
            and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(p.get("updated_at") or "")[:10])
            and cur_start <= date.fromisoformat(str(p.get("updated_at"))[:10]) <= as_of
        )
        active_alerts = sum(
            1 for p in projects if not p.get("archived")
            for b in (p.get("blockers") or [])
            if b.get("impact_state") == "active"
            and str(b.get("severity") or "").lower() in ("warning", "major_regression", "disqualifying")
        )
        self.assertEqual(on_disk["runs"]["verified_7d"], ver_7d)
        self.assertEqual(on_disk["runs"]["verified_delta"], ver_7d - ver_prev)
        self.assertEqual(on_disk["runs"]["all_time_total"], len(mac_tests))
        self.assertEqual(on_disk["active_ports_updated_7d"], active_upd)
        self.assertEqual(on_disk["active_alerts_count"], active_alerts)

        latest_api = json.loads(read(DOCS / "api/v1/latest.json"))
        self.assertIn("progress", latest_api["endpoints"])
        wm = next(p for p in latest_api["projects"] if p["id"] == "winmac-sahib453")
        self.assertEqual(wm["score"], 71.0)
        self.assertIn("mw_score", wm)
        self.assertIn("mw_grade", wm)
        self.assertIn("mw_breakdown", wm)
        self.assertIn("activity_status", wm)

    def test_hero_spotlight_and_compact_cards_and_verified_first(self):
        for lang in build.SUPPORTED_LANGS:
            page = read(DOCS / ("" if lang == "en" else lang) / "index.html")
            hero = re.search(r'<section class="hero">(.*?)</section>', page, re.S).group(1)
            self.assertIn('id="mac-checker"', hero, lang)
            self.assertIn('class="hero-top-row"', hero, lang)
            self.assertIn('class="hero-star-pill"', hero, lang)
            self.assertNotIn("data-umami-event", hero, lang)
            self.assertIn('data-mw-kpi="mc-hub-cta"', hero, lang)
            self.assertIn('data-mw-kpi="submit-benchmark"', hero, lang)
            self.assertIn("hero-pulse-bar", hero, lang)
            self.assertIn("hero-tier-grid", hero, lang)
            self.assertNotIn("timer-card", hero, lang)
            self.assertNotIn('id="cd-d"', hero, lang)

            # Zero active 16 GB alert auto-hides cleanly; human wins + collapsed technical sync log remain
            self.assertNotIn('id="active-alert"', page, lang)
            self.assertIn('id="changelog-details"', page, lang)
            self.assertNotIn('<details id="changelog-details" class="tech-log-details" open', page, lang)

            # Zero expanded project cards by default
            self.assertIn('<details class="rc-tech-details" name="port-card">', page, lang)
            self.assertNotIn('<details class="rc-tech-details" name="port-card" open', page, lang)

            # Top 5 Fast Track + Top 3 Native Metal visible by default
            fast_sec = re.search(r'<div id="fast-list"[^>]*>(.*?)</div>\s*</section>', page, re.S).group(1)
            nat_sec = re.search(r'<div id="native-list"[^>]*>(.*?)</div>\s*<div class="ports-reveal-wrap">', page, re.S).group(1)
            fast_articles = re.findall(r'<article class="([^"]+)" id="proj-', fast_sec)
            nat_articles = re.findall(r'<article class="([^"]+)" id="proj-', nat_sec)
            self.assertEqual(sum(1 for c in fast_articles if "is-extra-hidden" not in c), 5, lang)
            self.assertEqual(sum(1 for c in nat_articles if "is-extra-hidden" not in c), 3, lang)

            # Collapsed project fold exposes active-this-week count + Dev Activity & Next-to-climb on active folded cards
            reveal_btn = re.search(r'<button id="show-all-ports-btn"[^>]*>(.*?)</button>', page, re.S).group(1)
            self.assertIn("·", reveal_btn, lang)
            folded_active_cards = re.findall(
                r'<article class="race-card is-compact is-extra-hidden"[^>]*>.*?</article>',
                page,
                re.S,
            )
            self.assertGreater(len(folded_active_cards), 0, lang)
            for fc in folded_active_cards:
                self.assertIn('class="act-badge ', fc, lang)
                self.assertIn('class="rc-compact-climb"', fc, lang)

            # Verified-first SSR order in #mac-tests
            tbody = re.search(r'<tbody id="mt-tbody">(.*?)</tbody>', page, re.S).group(1)
            first_row = re.search(r'<tr>(.*?)</tr>', tbody, re.S).group(1)
            self.assertIn('pill verified mt-pill', first_row, lang)

    def test_mobile_390px_css_and_secondary_hubs(self):
        css = read(DOCS / "style.css")
        m_640 = re.search(
            r"@media\s*\(max-width:\s*640px\)\s*\{(?:[^{}]*\{[^{}]*\})*?[^{}]*table\.mt-table\s*\{([^}]*)\}",
            css,
            re.S,
        )
        self.assertIsNotNone(m_640)
        self.assertIn("min-width: 0", m_640.group(1))
        self.assertIn("scroll-margin-top: 84px", css)

        # Reusable 16 GB alert auto-hides cleanly on /16gb/ and /ports/winmac/ when 0 active warnings exist
        self.assertNotIn('id="active-alert"', read(DOCS / "16gb/index.html"))
        self.assertNotIn('id="active-alert"', read(DOCS / "ports/winmac/index.html"))

        # Compare keeps #americas-launcher anchor merged neatly inside #pick
        cmp_html = read(DOCS / "compare/index.html")
        self.assertIn('id="americas-launcher"', cmp_html)

        # App.js guards tickCountdown cleanly
        app_js = read(DOCS / "app.js")
        self.assertIn("if (document.getElementById('cd-d'))", app_js)

        # Zero em-dashes in Wave 2/2.5 data files too
        for p in (ROOT / "data/projects.json", ROOT / "data/ecosystem.json", ROOT / "data/changelog.json", ROOT / "data/i18n/content.json", DOCS / "progress.json"):
            self.assertNotIn("\u2014", html.unescape(read(p)), str(p))

    def test_wave25_overall_card_sparkline_drawer_and_launcher_v360(self):
        page = read(DOCS / "index.html")
        css = read(DOCS / "style.css")

        # 1. .overall-card plots 100% MW-Score v2.0 with zero mixed PC pin inside Apple Silicon bars
        ov = re.search(r'<section class="overall-card"[^>]*>(.*?)</section>', page, re.S).group(1)
        self.assertNotIn("pin-pc-flag", ov)
        self.assertIn('data-i18n="stat_pc_ref_pw"', ov)
        self.assertIn('class="milestone-row mw-ticks"', ov)
        self.assertIn('class="milestone-row ms-zoom-mw"', ov)
        leader = re.search(r'id="leader-line">(.*?)</p>', ov, re.S).group(1)
        self.assertIn("/100", leader)
        self.assertNotIn("71.0%", leader)

        # 2. Legacy 71.0% PortWatch sparkline removed from .overall-card; build_sparkline_svg still thins x-axis labels cleanly
        self.assertNotIn("spark-wrap", ov)
        self.assertNotIn("spark-svg", ov)
        spark_svg = build.build_sparkline_svg(build.load_json("history.json"))
        spark_texts = re.findall(r"<text[^>]*>(.*?)</text>", spark_svg)
        self.assertGreaterEqual(len(spark_texts), 3)
        self.assertLessEqual(len(spark_texts), 7)
        self.assertEqual(len(spark_texts), len(set(spark_texts)))

        # 3. Bigger .rc-mw-score (1.55rem) + structured 3-block developer drawer (no legacy raw summary/submetrics wall)
        self.assertRegex(css, r"\.mw-score-num,\s*\.rc-mw-score\s*\{[^}]*font-size:\s*1\.55rem")
        self.assertIn('class="mw-score-num rc-mw-score"', page)
        self.assertIn('class="rc-climb-box"', page)
        self.assertIn('class="rc-mw-bar-track"', page)
        self.assertIn('class="rc-status-grid"', page)
        self.assertNotIn('class="submetrics"', page)
        self.assertNotIn('class="builds-box"', page)

        # 4. Americas Launcher MacOS latest version & auto-synced short_desc synced on / and /compare/
        eco = build.load_json("ecosystem.json")
        americas = next(l for l in eco["launchers"] if l["id"] == "americas-launcher-macos")
        americas_ver = americas["version"]
        self.assertIn(americas_ver, page)
        self.assertIn("Mods page", page)
        self.assertIn("Rosetta 2", page)
        self.assertIn("Palmera", page)
        cmp_html = read(DOCS / "compare/index.html")
        self.assertIn(americas_ver, cmp_html)
        self.assertIn("Palmera", cmp_html)


if __name__ == "__main__":
    unittest.main()
