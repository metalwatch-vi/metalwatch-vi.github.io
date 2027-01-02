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
        self.assertEqual(active_fast[0]["id"], "florida-driving-sim")
        self.assertGreaterEqual(by_id["florida-driving-sim"]["score"], 90.0)
        self.assertEqual(by_id["florida-driving-sim"]["grade"], "S")
        self.assertEqual(active_fast[1]["id"], "winmac-sahib453")
        self.assertEqual(by_id["winmac-sahib453"]["grade"], "S")
        self.assertEqual(active_native[0]["id"], "hayt")
        self.assertGreaterEqual(by_id["hayt"]["score"], 85.0)
        self.assertEqual(active_native[1]["id"], "baremetalvi")
        self.assertGreaterEqual(by_id["baremetalvi"]["score"], 72.0)
        self.assertGreaterEqual(by_id["florida-driving-sim"]["score"], by_id["winmac-sahib453"]["score"])
        self.assertGreater(by_id["winmac-sahib453"]["score"], by_id["hybridmac"]["score"])
        self.assertGreater(by_id["hybridmac"]["score"], by_id["vodka-macos"]["score"])
        self.assertGreater(by_id["hayt"]["score"], by_id["baremetalvi"]["score"])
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

    def test_v21_real_4k_vs_virtual_4k_and_no_free_console_floor(self):
        virt_4k = dict(
            self.high_run,
            profile="Series X · 1440p MetalFX 4 Balanced + Virtual 4K UI",
            resolution="2560x1440",
            fps_median=35.0,
            fps_avg=35.0,
        )
        real_4k = dict(
            self.high_run,
            profile="Series X · 4K Quality + RAYS=1",
            resolution="3840x2160->4572x2572",
            fps_median=29.0,
            fps_avg=29.0,
        )
        plain_ss = dict(
            self.high_run,
            profile="Xbox Series S",
            resolution="1280x720",
            fps_median=28.0,
            fps_avg=28.0,
        )
        self.assertFalse(build._is_real_4k_run(virt_4k))
        self.assertTrue(build._is_real_4k_run(real_4k))
        self.assertEqual(build.compute_mw_score_v21(self.base_proj, [virt_4k], as_of_day="2026-12-28")["breakdown"]["perf_console"], 2.5)
        self.assertEqual(build.compute_mw_score_v21(self.base_proj, [real_4k], as_of_day="2026-12-28")["breakdown"]["perf_console"], 4.0)
        self.assertEqual(build.compute_mw_score_v21(self.base_proj, [plain_ss], as_of_day="2026-12-28")["breakdown"]["perf_console"], 0.0)

    def test_v21_pr_branch_exclusion_and_30fps_binary_cap(self):
        pr_run = dict(
            self.high_run,
            id="t-pr",
            run_class="pr_branch",
            fps_median=58.0,
            fps_avg=58.0,
            low1_fps=45.0,
        )
        open_prs_run = dict(
            self.high_run,
            id="t-open-prs",
            build_ref="v0.1.19 (60f9694 + open PRs)",
            notes="non-stock open PRs run",
            fps_median=55.0,
            fps_avg=55.0,
        )
        res_pr_only = build.compute_mw_score_v21(self.base_proj, [pr_run, open_prs_run], as_of_day="2026-12-28")
        self.assertEqual(res_pr_only["breakdown"]["perf"], 0.0)
        self.assertEqual(res_pr_only["breakdown"]["breadth"], 0.0)

        flyover = dict(
            self.high_run,
            id="t-fly",
            profile="Xbox Series X 4K",
            resolution="3840x2160",
            scene="60s scripted day/night flyover",
            fps_median=48.0,
            fps_avg=48.0,
        )
        reduced = dict(
            self.high_run,
            id="t-red",
            preset="Series X (70% draw, 50% peds/traffic)",
            fps_median=46.0,
            fps_avg=46.0,
        )
        short_clip = dict(
            self.high_run,
            id="t-short",
            scene="2m 37s open-world free roam",
            fps_median=42.0,
            fps_avg=42.0,
        )
        std_rush = dict(
            self.high_run,
            id="t-rush",
            scene="2x 140s Rush Hour (FG off)",
            fps_median=42.0,
            fps_avg=42.0,
        )
        draw_150 = dict(
            self.high_run,
            id="t-150",
            profile="Xbox Series X · 4K 150% Draw Scale",
            resolution="3840x2160",
            preset="Series X (150% draw scale)",
            fps_median=29.0,
            fps_avg=29.0,
        )
        self.assertTrue(build._is_capped_30_run(flyover))
        self.assertTrue(build._is_capped_30_run(reduced))
        self.assertTrue(build._is_capped_30_run(short_clip))
        self.assertFalse(build._is_capped_30_run(std_rush))
        self.assertFalse(build._is_capped_30_run(draw_150))

        # Capped 4K flyover cannot exceed 30 FPS (perf_high=6.0) and cannot unlock 4.0 4K credit
        res_fly = build.compute_mw_score_v21(self.base_proj, [flyover], as_of_day="2026-12-28")
        self.assertEqual(res_fly["breakdown"]["perf_high"], 6.0)
        self.assertEqual(res_fly["breakdown"]["perf_console"], 2.5)

        # Standard benchmark Rush Hour is NOT capped by <5m duration
        res_rush = build.compute_mw_score_v21(self.base_proj, [std_rush], as_of_day="2026-12-28")
        self.assertAlmostEqual(res_rush["breakdown"]["perf_high"], 8.4, places=2)

    def test_v21_sample_count_and_minimum_are_not_duration(self):
        run = next(r for r in build.load_json("mac_tests.json") if r["id"] == "mt-140")
        self.assertEqual(build._parse_run_minutes_v21(run), 41.0)
        for label in ("n=493 min=1.0", "n = 493 minutes", "n=493m", "493 mins : 3", "493 m=0"):
            self.assertEqual(build._parse_run_minutes_v21({"notes": label}), 0.0, label)
        self.assertEqual(build._parse_run_minutes_v21({"scene": "4m 30s", "notes": "n=493 min=1"}), 4.5)
        self.assertEqual(build._parse_run_minutes_v21(dict(run, duration_min=35)), 35)

    def test_v21_light_scenes_and_internal_resolution_before_upscaling(self):
        run = next(r for r in build.load_json("mac_tests.json") if r["id"] == "mt-301")
        self.assertTrue(build._is_capped_30_run(run))
        for scene in ("Menu", "Menus", "Intro", "Cutscene"):
            self.assertTrue(build._is_capped_30_run(dict(self.high_run, scene=scene)), scene)
        for res in ("960x544 -> 3840x2160", "992x560", "1024x576", "1120x624", "1296x544",
                    "1066x600->1280x720->1920x1080", "960 × 544 → 3840x2160", "540p"):
            r = dict(self.high_run, resolution=res, profile="Series X 4K", scene="Rush Hour", fps_median=55)
            self.assertTrue(build._is_sub_720p_run(r), res)
            self.assertTrue(build._is_capped_30_run(r), res)
            self.assertFalse(build._is_real_4k_run(r), res)
            s = build.compute_mw_score_v21(self.base_proj, [r])
            self.assertEqual((s["fps_high"], s["breakdown"]["perf_console"]), (30.0, 2.5))
        for res in (None, "1280x720->1920x1080", "720p", "1920x1080->960x544"):
            self.assertFalse(build._is_sub_720p_run({"resolution": res}), res)

    def test_v21_non_stock_main_pr_stack_and_rt_cuts(self):
        runs = {r["id"]: r for r in build.load_json("mac_tests.json")}
        self.assertTrue(build._is_non_stock_run(runs["mt-153"]))
        self.assertTrue(build._is_non_stock_run({"build_ref": "main + #440-#463"}))
        self.assertFalse(build._is_non_stock_run({"build_ref": "main", "notes": "stock HW RT"}))
        # #926 switches, including equivalent cuts from other ports.
        for cut in ("WINMAC_RT_MAX_DIST=50", "WINMAC_RT_GI_CADENCE=2", "WINMAC_RT_SKIP_ALPHA=1",
                    "RT distance reduced", "RT_CADENCE=2", "RT skip alpha"):
            r = dict(self.high_run, preset=cut, fps_median=60, low1_fps=30)
            self.assertTrue(build._is_non_stock_run(r), cut)
            self.assertEqual(build.compute_mw_score_v21(self.base_proj, [r])["breakdown"]["perf"], 0)

    def test_v21_independent_speed_and_measured_low_only(self):
        fast = dict(self.high_run, fps_median=40.8, notes="p10 31.7, slowest 5s 28.0")
        slow = dict(self.high_run, fps_median=48, scene="Intro", low1_fps=29.0)
        for runs in ([fast, slow], [slow, fast]):
            s = build.compute_mw_score_v21(self.base_proj, runs)
            self.assertEqual((s["fps_high"], s["low_fps"]), (40.8, 29.0))
            self.assertEqual((s["breakdown"]["perf_high"], s["breakdown"]["perf_low"]), (8.16, 2.9))
        self.assertEqual(build.compute_mw_score_v21(self.base_proj, [fast])["breakdown"]["perf_low"], 0.0)
        self.assertEqual(build._extract_low_fps(dict(fast, low1_fps=17, notes="1% low 25")), 17)
        self.assertEqual(build._extract_low_fps({"notes": "30 avg (p10 29, 1% low 21.01)"}), 21.01)
        self.assertEqual(build._extract_low_fps({"notes": "14.8 FPS 1% low vs 20 FPS 1% low"}), 14.8)
        for notes in ("30 avg (vs 1% low 26)", "p10=27 earlier 1% low=22", "0.1% low 17",
                      "30 avg vs 25 1% low", "30 avg (other run: 1% low 29)"):
            self.assertEqual(build._extract_low_fps({"notes": notes}), 0.0, notes)
        run = next(r for r in build.load_json("mac_tests.json") if r["id"] == "mt-336")
        self.assertEqual(build._extract_low_fps(run), 0.0)

    def test_v21_m5_air_and_strict_16gb_are_independent(self):
        air = dict(self.base_run, mac="M5 Air", family="m5", gpu_cores=12, duration_min=3, fps_median=25)
        s = build.compute_mw_score_v21(self.base_proj, [air])
        self.assertEqual(s["breakdown"]["perf_base"], 4.67)
        self.assertEqual(s["breakdown"]["breadth"], 5.0)
        short = dict(air, duration_min=2.5)
        self.assertEqual(build.compute_mw_score_v21(self.base_proj, [short])["breakdown"]["perf_base"], 0)
        self.assertEqual(build.compute_mw_score_v21(self.base_proj, [dict(short, scene="Rush Hour")])["breakdown"]["perf_base"], 4.67)
        self.assertTrue(build.matches_ram_bucket(18, "16"))
        for size in (None, 0, 18):
            res = build.compute_mw_score_v21(self.base_proj, [dict(air, ram_gb=size)])
            self.assertEqual(res["breakdown"]["breadth"], 1.0)
        mt174 = next(r for r in build.load_json("mac_tests.json") if r["id"] == "mt-174")
        s = build.compute_mw_score_v21(self.base_proj, [dict(mt174, project_id=self.base_proj["id"])])
        self.assertEqual(s["breakdown"]["breadth"], 1.0)

    def test_v21_non_m6_16gb_anti_double_dip_and_hitch_capped_endurance(self):
        # M6-only 16 GB at 26.2 FPS: cannot earn M1-M5 p1_base share and caps 16 GB breadth at 2.0
        m6_only = dict(
            self.base_run,
            id="t-m6-16",
            family="m6",
            mac="Mac mini M6 (12c)",
            gpu_cores=12,
            ram_gb=16,
            fps_median=26.2,
            fps_avg=26.2,
        )
        res_m6 = build.compute_mw_score_v21(self.base_proj, [m6_only], as_of_day="2026-12-28")
        self.assertAlmostEqual(res_m6["breakdown"]["perf_base"], round(2.0 * 26.2 / 30.0, 2), places=2)
        # Breadth: 1 gen >=15 (1.0) + M6-only 16 GB (2.0) + 0 SX = 3.0
        self.assertEqual(res_m6["breakdown"]["breadth"], 3.0)

        # Adding non-M6 M4 16 GB >=15 FPS unlocks full 4.0 ram16_pts + M1-M5 base share
        m4_16 = dict(self.base_run, id="t-m4-16", family="m4", ram_gb=16, fps_median=16.5, fps_avg=16.5)
        res_both = build.compute_mw_score_v21(self.base_proj, [m6_only, m4_16], as_of_day="2026-12-28")
        self.assertEqual(res_both["breakdown"]["breadth"], 6.0)  # 2 gens (2.0) + 16GB full (4.0)
        self.assertGreater(res_both["breakdown"]["perf_base"], res_m6["breakdown"]["perf_base"])

        # Hitch-capped endurance on FDS longest soak (>1.5 hitches/min -> caps at 4.0)
        projects = build.load_json("projects.json")
        mac_tests = build.load_json("mac_tests.json")
        fds = next(p for p in projects if p["id"] == "florida-driving-sim")
        fds_logged = copy.deepcopy(mac_tests)
        longest_fds = max(
            (r for r in fds_logged if r.get("project_id") == "florida-driving-sim"),
            key=build._parse_run_minutes_v21,
        )
        dur = build._parse_run_minutes_v21(longest_fds)
        longest_fds["hitches_gt100ms"] = int(dur * 3.77)
        longest_fds["duration_min"] = dur
        longest_fds["notes"] = longest_fds["notes"] + f" ({longest_fds['hitches_gt100ms']} frames >100 ms)."
        res_fds_hitch = build.compute_mw_score_v21(fds, fds_logged, as_of_day="2026-12-28")
        # 4.0 (hitch cap) + 1.5 pacing + 1.8 features = 7.3
        self.assertEqual(res_fds_hitch["breakdown"]["stability"], 7.3)

        # Unlogged >=120m soak caps at 6.0 (+ 1.5 + 1.8 = 9.3)
        res_fds_unlogged = build.compute_mw_score_v21(fds, mac_tests, as_of_day="2026-12-28")
        self.assertEqual(res_fds_unlogged["breakdown"]["stability"], 9.3)

        # Clean soak <=0.5/min unlocks full 7.5 (+ 1.5 + 1.8 = 10.8)
        fds_clean = copy.deepcopy(fds)
        fds_clean["mw_v2"]["stability"]["soak_hitches_per_min"] = 0.4
        res_fds_clean = build.compute_mw_score_v21(fds_clean, mac_tests, as_of_day="2026-12-28")
        self.assertEqual(res_fds_clean["breakdown"]["stability"], 10.8)

    def test_v21_rounded_s_requires_same_uncapped_fg_off_run(self):
        project = copy.deepcopy(self.base_proj)
        project["mw_v2"].update(
            arch_tier="rosetta_direct_metal",
            stability={"endurance_min": 120, "pacing": 2.5, "features": 2, "soak_hitches_per_min": 0},
        )
        runs = [
            dict(self.base_run, family="m5", fps_median=30),
            dict(self.high_run, family="m3", ram_gb=36, profile="Series X HW RT"),
            dict(self.high_run, family="m2"),
        ]
        fast = dict(self.high_run, family="m4", profile="Series X 4K", resolution="3840x2160", fps_median=42.3)
        result = build.compute_mw_score_v21(project, runs + [fast])
        bd = result["breakdown"]
        raw = sum(bd[key] for key in ("base", "perf", "visuals", "stability", "breadth", "arch", "accessibility", "penalty"))
        self.assertAlmostEqual(raw, 89.96)
        self.assertEqual(round(raw, 1), 90.0)
        self.assertEqual((result["score"], result["grade"], result["s_gate_capped"]), (89.9, "A+", True))
        for fg in ("on_excluded", "unknown", None):
            bad = dict(fast, low1_fps=25, frame_generation=fg)
            self.assertTrue(build.compute_mw_score_v21(project, runs + [bad])["s_gate_capped"])
        separate_low = dict(fast, scene="Menus", low1_fps=28)
        self.assertTrue(build.compute_mw_score_v21(project, runs + [fast, separate_low])["s_gate_capped"])
        good = dict(fast, low1_fps=25, frame_generation="OFF")
        self.assertEqual(build.compute_mw_score_v21(project, runs + [good])["grade"], "S")

    def test_v21_climb_tips_and_preview_localization(self):
        ui = build.load_json("i18n/ui.json")
        fast = dict(self.high_run, fps_median=40.8)
        v21 = build.compute_mw_score_v21(self.base_proj, [fast])
        v20 = build.compute_mw_score_v2(self.base_proj, [fast])
        for lang in build.SUPPORTED_LANGS:
            t = build.make_translators({"ui": ui}, lang)[0]
            for key, value in ui["en"].items():
                if key.startswith("climb_"):
                    self.assertTrue(ui[lang].get(key), (lang, key))
                    self.assertEqual(set(re.findall(r"{\w+}", value)), set(re.findall(r"{\w+}", ui[lang][key])))
            caps = dict(v21, s_gate_capped=True)
            tips = build.compute_mw_climb_tips(self.base_proj, caps, t)
            self.assertEqual(tips[0], t("climb_s_gate"))
            self.assertIn(t("climb_add_low"), tips)
            self.assertTrue(all(tok in tips[0] for tok in ("40+", "25+", "FG=off", "18+", "M1-M5")))
            self.assertNotIn(t("climb_add_low"), build.compute_mw_climb_tips(self.base_proj, v20, t))
        t = build.make_translators({"ui": ui}, "en")[0]
        for port in ("florida-driving-sim", "vodka-macos", "winmac-sahib453"):
            p = next(p for p in build.load_json("projects.json") if p["id"] == port)
            info = build._enrich_project_for_ui(p, build.load_json("mac_tests.json"), "2026-12-31", t, meta={"mw_score_mode": "preview_v21"})
            self.assertNotIn("perf_low", info["mw"]["breakdown"])
            if port == "florida-driving-sim":
                self.assertNotIn(t("climb_add_low"), info["climb_tips"])
                self.assertIn(t("climb_push_60fps").format(fps="47.4", pts="2.5"), info["climb_tips"])
            else:
                self.assertIn(t("climb_add_low"), info["climb_tips"])
        full = dict(v21, breakdown=dict(v21["breakdown"], perf_high=12, perf_low=0, perf_base=5,
                                        perf_console=4, visuals=14, stability=12, breadth=10, arch=6, accessibility=4))
        self.assertEqual(build.compute_mw_climb_tips(self.base_proj, full, t), [t("climb_add_low")])
        full["breakdown"]["perf_low"] = 3
        self.assertEqual(build.compute_mw_climb_tips(self.base_proj, full, t), [])

    def test_v21_grade_s_excellence_gate_and_mode_switch(self):
        elite_proj = copy.deepcopy(self.base_proj)
        elite_proj["mw_v2"]["stability"] = {"endurance_min": 130, "pacing": 2.5, "features": 2.0, "soak_hitches_per_min": 0.2}
        elite_proj["mw_v2"]["arch_tier"] = "pure_arm64_aot"
        elite_proj["mw_v2"]["accessibility_tier"] = "native_app_1click"

        base_m4 = dict(self.base_run, id="e-m4", family="m4", gpu_cores=10, ram_gb=16, fps_median=22.0, fps_avg=22.0, duration_min=15.0)
        run_m3 = dict(self.high_run, id="e-m3", family="m3", ram_gb=36, profile="Xbox Series X (HW RT)", fps_median=28.0, fps_avg=28.0)
        run_m2 = dict(self.high_run, id="e-m2", family="m2", ram_gb=32, fps_median=20.0, fps_avg=20.0)
        run_m5_4k_38 = dict(
            self.high_run,
            id="e-m5",
            family="m5",
            ram_gb=64,
            profile="Xbox Series X · 4K (HW RT)",
            resolution="3840x2160",
            fps_median=38.0,
            fps_avg=38.0,
            low1_fps=30.0,
            duration_min=30.0,
        )
        # Raw >= 90 but best uncapped FPS is 38 (<40) -> Grade S gate caps at 89.9 A+
        res_capped = build.compute_mw_score_v21(elite_proj, [base_m4, run_m3, run_m2, run_m5_4k_38], as_of_day="2026-12-28")
        self.assertEqual(res_capped["score"], 89.9)
        self.assertEqual(res_capped["grade"], "A+")
        self.assertTrue(res_capped["s_gate_capped"])

        # Raise stock uncapped run to 42 FPS with 1% low 28 -> all 3 conditions pass -> unlocks Grade S!
        run_m5_4k_42 = dict(run_m5_4k_38, fps_median=42.0, fps_avg=42.0, low1_fps=28.0)
        res_s = build.compute_mw_score_v21(elite_proj, [base_m4, run_m3, run_m2, run_m5_4k_42], as_of_day="2026-12-28")
        self.assertGreaterEqual(res_s["score"], 90.0)
        self.assertEqual(res_s["grade"], "S")
        self.assertFalse(res_s["s_gate_capped"])

        # Fails condition (b) when M1-M5 base drops below 18 FPS (16 FPS) -> caps at 89.9 A+
        base_m4_slow = dict(base_m4, fps_median=16.0, fps_avg=16.0)
        res_no_base = build.compute_mw_score_v21(elite_proj, [base_m4_slow, run_m3, run_m2, run_m5_4k_42], as_of_day="2026-12-28")
        self.assertEqual(res_no_base["score"], 89.9)
        self.assertTrue(res_no_base["s_gate_capped"])

        # Fails condition (c) when an active regression blocker exists -> caps at 89.9 A+
        pen_proj = copy.deepcopy(elite_proj)
        pen_proj["blockers"] = [{"id": "b-warn", "impact_state": "active", "severity": "warning"}]
        res_pen = build.compute_mw_score_v21(pen_proj, [base_m4, run_m3, run_m2, run_m5_4k_42], as_of_day="2026-12-28")
        self.assertEqual(res_pen["score"], 89.9)
        self.assertTrue(res_pen["s_gate_capped"])

        # Mode switch helper: preview_v21 vs v21
        p_prev, prev_res = build.resolve_active_mw_scores(elite_proj, [base_m4, run_m5_4k_38], {"mw_score_mode": "preview_v21"}, "2026-12-28")
        self.assertIsNotNone(prev_res)
        self.assertEqual(p_prev, build.compute_mw_score_v2(elite_proj, [base_m4, run_m5_4k_38], "2026-12-28"))
        self.assertEqual(prev_res, build.compute_mw_score_v21(elite_proj, [base_m4, run_m5_4k_38], "2026-12-28"))

        p_v21, no_prev = build.resolve_active_mw_scores(elite_proj, [base_m4, run_m5_4k_38], {"mw_score_mode": "v21"}, "2026-12-28")
        self.assertIsNone(no_prev)
        self.assertEqual(p_v21, prev_res)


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
        self.assertIn("mw_score_v21", wm)
        self.assertIn("mw_grade_v21", wm)
        self.assertIn("mw_breakdown_v21", wm)
        self.assertEqual(latest_api["mw_score_mode"], "v21")
        self.assertEqual(latest_api["mw_score_preview_until"], "2027-01-01")
        self.assertIn("activity_status", wm)

    def test_hero_spotlight_and_compact_cards_and_verified_first(self):
        meta = build.load_json("meta.json")
        projects = build.load_json("projects.json")
        as_of = str(meta.get("last_updated_utc") or "")[:10]
        exp_main = [p["id"] for p in projects if build._project_organic_bucket(p, as_of) == "main"]
        exp_more = [p["id"] for p in projects if build._project_organic_bucket(p, as_of) == "more"]
        exp_arch = [p["id"] for p in projects if build._project_organic_bucket(p, as_of) == "archived"]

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

            # Zero active 16 GB alert auto-hides cleanly; 3 player win cards + collapsed technical sync log remain
            self.assertNotIn('id="active-alert"', page, lang)
            self.assertIn('id="changelog-details"', page, lang)
            self.assertNotIn('<details id="changelog-details" class="tech-log-details" open', page, lang)

            # Zero expanded project cards by default
            self.assertIn('<details class="rc-tech-details" name="port-card">', page, lang)
            self.assertNotIn('<details class="rc-tech-details" name="port-card" open', page, lang)

            # Unified Apple Silicon leaderboard with organic visibility + nested double fold
            self.assertIn('id="leaderboard"', page, lang)
            self.assertIn('id="fast-race"', page, lang)
            self.assertIn('id="native-race"', page, lang)
            self.assertIn('id="best-pick-strip"', page, lang)
            main_sec = re.search(r'<div id="leaderboard-main"[^>]*>(.*?)</div>\s*<details id="more-ports-fold"', page, re.S).group(1)
            fold_sec = re.search(r'<details id="more-ports-fold"[^>]*>(.*?)<details id="archived-ports-fold"', page, re.S).group(1)
            arch_sec = re.search(r'<details id="archived-ports-fold"[^>]*>(.*?)</details>', page, re.S).group(1)
            main_ids = re.findall(r'id="proj-([^"]+)"', main_sec)
            fold_ids = re.findall(r'id="proj-([^"]+)"', fold_sec)
            arch_ids = re.findall(r'id="proj-([^"]+)"', arch_sec)
            self.assertEqual(set(main_ids), set(exp_main), lang)
            self.assertEqual(set(fold_ids), set(exp_more), lang)
            self.assertEqual(set(arch_ids), set(exp_arch), lang)
            self.assertNotIn('<details id="more-ports-fold" class="lb-fold" open', page, lang)
            self.assertNotIn('<details id="archived-ports-fold" class="lb-fold-nested" open', page, lang)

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

        # 1. .overall-card plots 100% MW-Score v2.1 with zero mixed PC pin or PW % clutter inside Apple Silicon card
        ov = re.search(r'<section class="overall-card"[^>]*>(.*?)</section>', page, re.S).group(1)
        self.assertNotIn("pin-pc-flag", ov)
        self.assertNotIn('data-i18n="stat_pc_ref_pw"', ov)
        self.assertIn('data-i18n="stat_active_verified"', ov)
        self.assertIn('data-i18n="stat_audited_runs"', ov)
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
        self.assertIn('class="rc-mw-bar"', page)
        self.assertNotIn('class="rc-mw-bar-track"', page)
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

    def test_default_zoom_bar_mode_and_v21_live_frontpage_ui(self):
        app_js = read(DOCS / "app.js")
        self.assertIn("let barMode = (barViewsWrap && barViewsWrap.getAttribute('data-active-view')) || 'zoom'", app_js)

        for lang in build.SUPPORTED_LANGS:
            page = read(DOCS / ("" if lang == "en" else lang) / "index.html")
            self.assertIn('class="bar-mode-btn is-active" data-bar-mode="zoom"', page, lang)
            self.assertIn('class="bar-mode-btn" data-bar-mode="full"', page, lang)
            self.assertNotIn('class="bar-mode-btn is-active" data-bar-mode="full"', page, lang)
            self.assertIn('<div class="bar-views-wrap" data-active-view="zoom">', page, lang)

            # v2.1 is officially LIVE: no transition preview banner or dual preview pills remain
            self.assertNotIn('id="v21-preview-banner"', page, lang)
            self.assertNotIn('class="rc-v21-prev"', page, lang)
            self.assertNotIn("MW-Score v2.0", page, lang)
            self.assertIn("MW-Score v2.1", page, lang)
            self.assertIn('id="scoring"', page, lang)
            self.assertIn('id="scoring-v21"', page, lang)

    def test_hero_four_tiers_iqr_excludes_m6_and_symmetric_res_upscaler(self):
        meta = build.load_json("meta.json")
        mac_tests = build.load_json("mac_tests.json")
        by_id = {t["id"]: t for t in mac_tests}
        as_of = str(meta.get("last_updated_utc") or "")[:10]

        # 1. Symmetric resolution + upscaler formatter & render scale estimator (Hayt vs FDS vs MetalFX vs Native)
        self.assertEqual(build._format_res_upscaler(by_id["mt-398"]), "1080p (FSR4 Bal)")
        self.assertEqual(build._estimate_render_scale_pct(by_id["mt-398"]), 58)
        self.assertEqual(build._format_res_upscaler(by_id["mt-397"]), "1440p (FSR4 66%)")
        self.assertEqual(build._estimate_render_scale_pct(by_id["mt-397"]), 66)
        self.assertEqual(build._format_res_upscaler(by_id["mt-353"]), "1080p (MetalFX Bal)")
        self.assertEqual(build._estimate_render_scale_pct(by_id["mt-353"]), 58)
        self.assertEqual(build._format_res_upscaler(by_id["mt-371"]), "720p->1080p")
        self.assertEqual(build._estimate_render_scale_pct(by_id["mt-371"]), 67)
        self.assertEqual(build._format_res_upscaler(by_id["mt-385"]), "1080p Native")
        self.assertEqual(build._estimate_render_scale_pct(by_id["mt-385"]), 100)
        self.assertEqual(build._format_res_upscaler(by_id["mt-393"]), "1440p->4K")
        # Never returns bare "1080p" when an upscaler is mentioned in preset/profile/notes
        self.assertNotEqual(build._format_res_upscaler(by_id["mt-398"]), "1080p")

        # 2. 4 homogeneous hardware tiers: base16 strictly excludes M6; pro & max use dynamic peak pid
        tiers = build._compute_hero_tier_stats(mac_tests, as_of_day=as_of)
        self.assertEqual(set(tiers.keys()), {"base16", "m12", "pro", "max"})
        self.assertNotEqual(tiers["base16"]["peak"]["family"], "m6")
        self.assertLess(tiers["base16"]["peak_fps"], 25.0)
        self.assertEqual(tiers["base16"]["win_lbl"], "14d")
        self.assertLessEqual(tiers["base16"]["p25"], tiers["base16"]["p75"])
        self.assertEqual(tiers["pro"]["peak_pid"], "hybridmac")
        self.assertEqual(tiers["max"]["peak_pid"], "florida-driving-sim")

        # Synthetic 30d fallback check when 14d window has < 5 runs
        syn_runs = [
            {"id": f"s-{i}", "project_id": "demo-pro", "verification": "Verified", "family": "m4", "mac": "M4 Pro 20c", "ram_gb": 24, "fps_median": 20.0 + i, "resolution": "1280x720->1920x1080", "date": "2026-12-10", "notes": "15m open world"}
            for i in range(6)
        ] + [
            {"id": "s-new", "project_id": "demo-pro", "verification": "Verified", "family": "m4", "mac": "M4 Pro 20c", "ram_gb": 24, "fps_median": 33.0, "resolution": "1280x720->1920x1080", "date": "2026-12-30", "notes": "15m open world"},
        ]
        syn_tiers = build._compute_hero_tier_stats(syn_runs, as_of_day="2027-01-01")
        self.assertEqual(syn_tiers["pro"]["win_lbl"], "30d")
        self.assertEqual(syn_tiers["pro"]["n"], 7)
        self.assertEqual(syn_tiers["pro"]["peak_pid"], "demo-pro")

        # Rendered Hero HTML: 4 data-tier cards, dynamic hrefs (never hardcoded winmac-sahib453), sample pill, no M6 in base16
        page = read(DOCS / "index.html")
        hero = re.search(r'<section class="hero">(.*?)</section>', page, re.S).group(1)
        cards = re.findall(r'<a class="hero-tier-card" data-tier="([^"]+)" href="([^"]+)">(.*?)</a>', hero, re.S)
        self.assertEqual([c[0] for c in cards], ["base16", "m12", "pro", "max"])
        by_tier = {t: (href, body) for t, href, body in cards}
        self.assertEqual(by_tier["base16"][0], "16gb/")
        self.assertNotIn("27.4", by_tier["base16"][1])
        self.assertEqual(by_tier["m12"][0], "m1/")
        self.assertEqual(by_tier["pro"][0], "#proj-hybridmac")
        self.assertEqual(by_tier["max"][0], "#proj-florida-driving-sim")
        self.assertNotIn("#proj-winmac-sahib453", by_tier["pro"][0])
        self.assertNotIn("#proj-winmac-sahib453", by_tier["max"][0])
        for tk, (_, body) in by_tier.items():
            self.assertIn("n=", body, tk)
            self.assertIn("hero-tier-typ", body, tk)
            self.assertNotIn("MW-Score", body, tk)

    def test_check_your_mac_excludes_cutscenes_and_flyovers(self):
        meta = build.load_json("meta.json")
        projects = build.load_json("projects.json")
        mac_tests = build.load_json("mac_tests.json")
        as_of = str(meta.get("last_updated_utc") or "")[:10]
        idx = build.build_checker_index(projects, mac_tests, lambda s: s, as_of_day=as_of)

        # M5 24 GB must exclude cutscene mt-248; M4 48 GB+ must exclude flyover mt-162
        m5_24 = idx["m5:24"]
        self.assertNotEqual((m5_24.get("pk") or {}).get("id"), "mt-248")
        self.assertNotEqual((m5_24.get("sb") or {}).get("id"), "mt-248")
        self.assertIsNotNone(m5_24.get("iq"))
        self.assertIsNotNone(m5_24.get("sb"))
        self.assertIsNotNone(m5_24.get("pk"))

        m4_48 = idx["m4:48"]
        self.assertNotEqual((m4_48.get("pk") or {}).get("id"), "mt-162")
        self.assertNotEqual((m4_48.get("sb") or {}).get("id"), "mt-162")
        self.assertIn("FSR4", (m4_48.get("pk") or {}).get("fm") or "")

        # Low-sample bucket (M6 16 GB has n < 3) triggers Early sample badge in app.js
        m6_16 = idx.get("m6:16") or {}
        self.assertLess((m6_16.get("iq") or [0, 0, 0, 0])[3], 3)
        app_js = read(DOCS / "app.js")
        self.assertIn("highlightHeroTier", app_js)
        self.assertIn("tier-highlight", app_js)
        self.assertIn("mc_early_sample", app_js)
        self.assertIn(".tier-highlight", read(DOCS / "style.css"))

    def test_unified_leaderboard_organic_visibility_genetics_and_no_pw_pct(self):
        page = read(DOCS / "index.html")
        # 4-card Best Pick by Mac strip auto-surfaces flagship, pro, 16gb, and M1/M2 (ZverDVD)
        bp = re.search(r'<div class="bp-strip" id="best-pick-strip"[^>]*>(.*?)</div>\s*<div class="controls"', page, re.S)
        self.assertIsNotNone(bp)
        bp_cards = re.findall(r'<a class="bp-card" href="([^"]+)">(.*?)</a>', bp.group(1), re.S)
        self.assertEqual(len(bp_cards), 4)
        self.assertIn("#proj-zverdvd-m1-max", [h for h, _ in bp_cards])

        # Genetics filter bar present
        for gf in ("all", "zerowine", "hybrid", "d3dmetal", "16gb", "m1m2"):
            self.assertIn(f'data-gen-filter="{gf}"', page)

        # Zero visual PW % anywhere in Hero, Overall card, or Mac Leaderboard across all 5 languages
        for lang in build.SUPPORTED_LANGS:
            lp = read(DOCS / ("" if lang == "en" else lang) / "index.html")
            hero = re.search(r'<section class="hero">(.*?)</section>', lp, re.S).group(1)
            ov = re.search(r'<section class="overall-card"[^>]*>(.*?)</section>', lp, re.S).group(1)
            lb = re.search(r'<section class="section-block" id="leaderboard">(.*?)</section>', lp, re.S).group(1)
            for name, sec in (("hero", hero), ("overall", ov), ("leaderboard", lb)):
                self.assertNotIn("rc-parity-foot", sec, f"{lang}:{name}")
                self.assertNotIn("PW <strong>", sec, f"{lang}:{name}")
                self.assertNotIn("PortWatch", sec, f"{lang}:{name}")

        # PC Ceiling retains Windows PC Lab % reference
        pc_sec = re.search(r'<div class="mini-grid" id="pc-grid">(.*?)</article></div>', page, re.S)
        self.assertIsNotNone(pc_sec)
        self.assertEqual(pc_sec.group(1).count("Windows PC Lab"), 4)
        self.assertIn("%", pc_sec.group(1))

    def test_workload_classifier_filters_and_flyover_never_standard(self):
        mac_tests = build.load_json("mac_tests.json")
        by_id = {t["id"]: t for t in mac_tests}
        self.assertEqual(build._classify_workload(by_id["mt-398"]), "standard")
        self.assertEqual(build._classify_workload(by_id["mt-389"]), "endurance")
        self.assertEqual(build._classify_workload(by_id["mt-371"]), "open_world")
        self.assertEqual(build._classify_workload(by_id["mt-162"]), "light")
        self.assertEqual(build._classify_workload(by_id["mt-248"]), "light")

        # Flyover must NEVER classify as standard even if Rush Hour / VIrage appears in text
        for synth_note in ("Rush Hour flyover camera sweep", "VIrage flyover 3m", "Built-in Flyover"):
            r = {"id": "syn-fly", "verification": "Verified", "fps_median": 55.0, "resolution": "1920x1080", "profile": synth_note, "notes": synth_note}
            self.assertEqual(build._classify_workload(r), "light", synth_note)

        # Exported data-tests-en.js contains wl and res_fmt on every row
        dt_js = read(DOCS / "data-tests-en.js")
        m_json = re.search(r"window\.METALWATCH_TESTS\s*=\s*(\[.*\]);", dt_js, re.S)
        self.assertIsNotNone(m_json)
        rows = json.loads(m_json.group(1))
        self.assertEqual(len(rows), len(mac_tests))
        valid_wl = {"std", "endurance", "open", "light"}
        for row in rows:
            self.assertIn(row.get("wl"), valid_wl, row.get("id"))
            self.assertIn("res_fmt", row, row.get("id"))

        # #mac-tests UI exposes workload filters and SSR .mt-wl badges in all 5 languages
        for lang in build.SUPPORTED_LANGS:
            lp = read(DOCS / ("" if lang == "en" else lang) / "index.html")
            for wf in ("all", "std", "open", "endurance"):
                self.assertIn(f'data-mt-wl="{wf}"', lp, f"{lang}:{wf}")
            tbody = re.search(r'<tbody id="mt-tbody">(.*?)</tbody>', lp, re.S).group(1)
            self.assertIn('class="mt-wl ', tbody, lang)

    def test_player_wins_three_auto_cards_human_no_slop(self):
        meta = build.load_json("meta.json")
        projects = build.load_json("projects.json")
        mac_tests = build.load_json("mac_tests.json")
        ui_all = build.load_json("i18n/ui.json")
        as_of = str(meta.get("last_updated_utc") or "")[:10]
        banned_re = re.compile(r"#\d{2,}|\b[0-9a-f]{7}\b|MTL4|SPIR-V|DXIL|mach_vm|game-changing|revolutionary|delve", re.I)

        for lang in build.SUPPORTED_LANGS:
            t_py = lambda k, _u=ui_all[lang]: _u.get(k, ui_all["en"].get(k, k))
            res = build.compute_player_wins_cards(meta, projects, mac_tests, t_py, lang=lang)
            cards = res["cards"]
            self.assertEqual(len(cards), 3, lang)
            self.assertTrue(res["subtitle"], lang)
            for c in cards:
                self.assertTrue(c["title"], lang)
                self.assertTrue(c["body"], lang)
                self.assertLessEqual(len(c["body"]), 130, f"{lang}: {c['body']!r}")
                if lang == "en":
                    self.assertLessEqual(len(c["body"]), 110, c["body"])
                self.assertIsNone(banned_re.search(c["body"]), f"{lang}: {c['body']!r}")
                self.assertNotIn("\u2014", c["body"], lang)

            lp = read(DOCS / ("" if lang == "en" else lang) / "index.html")
            wins_sec = re.search(r'<section class="wins-section"[^>]*>(.*?)</section>', lp, re.S).group(1)
            self.assertIn('class="wins-sub"', wins_sec, lang)
            rendered_cards = re.findall(r'<a class="win-card"[^>]*>.*?</a>', wins_sec, re.S)
            self.assertEqual(len(rendered_cards), 3, lang)
            self.assertIn('id="changelog-details"', wins_sec, lang)

    def test_v22_beta_strict_fg0_dedup_bands_res_arch_and_grade_s_gate(self):
        base_proj = {
            "id": "v22-demo",
            "name": "V22 Demo",
            "score": 68.0,
            "verification": "Verified",
            "scoring": {"playable": True, "rendering": 0.9, "stability": 0.9},
            "mw_v2": {
                "arch_tier": "zero_wine_mast",
                "accessibility_tier": "native_app",
                "visuals": {
                    "world_lit": True, "characters_faces": True, "water_fog_color": True,
                    "rt_tier": "hw", "upscaling": 2.0, "display_polish": 1.5,
                },
                "stability": {"endurance_min": 0, "pacing": 2.0, "features": 1.5},
            },
            "blockers": [],
        }
        # 1. Strict FG=0 excludes on_excluded from P1 native speed & 1% low, while retaining verified soak in P3
        fg_only_soak = [
            {
                "id": "s-1", "project_id": "v22-demo", "verification": "Verified",
                "date": "2027-01-01", "mac": "Mac mini M4 Pro 16c 24 GB", "ram_gb": 24,
                "profile": "Xbox Series S", "resolution": "1280x720 -> 1920x1080",
                "res_in": "1280x720", "res_out": "1920x1080", "frame_generation": "on_excluded",
                "fps_avg": 45.0, "fps_median": 45.0, "fps_sort": 45.0, "low1_fps": 32.0,
                "duration_min": 150, "hitches_per_min": 0.2, "notes": "150m Open World by testerA",
            },
        ]
        res_soak_only = build.compute_mw_score_v22_beta(base_proj, fg_only_soak, as_of_day="2027-01-02")
        self.assertEqual(res_soak_only["breakdown"]["perf"], 0.0)
        self.assertEqual(res_soak_only["coverage"]["fg0_runs_21d"], 0)
        self.assertEqual(res_soak_only["coverage"]["tier"], "Low")
        self.assertGreaterEqual(res_soak_only["breakdown"]["stability"], 9.0)
        self.assertEqual(res_soak_only["axes"]["fg_ane_pacing"], "ANE/FG Only (needs FG=0)")
        self.assertTrue(res_soak_only["readiness_hints"])
        self.assertLessEqual(len(res_soak_only["readiness_hints"]), 2)
        for h in res_soak_only["readiness_hints"]:
            self.assertNotRegex(h, r"\+\d+(?:\.\d+)?\s*pts", h)

        # 2. Per-tester dedup + Empirical-Bayes shrinkage (mu0=0.35, k=2.0, P65):
        # 10 runs by testerA at 60 FPS (eff=1.0) + 1 run by testerB at 20 FPS (eff=1/3)
        # P65([1/3, 1.0]) = 0.7667; EB(n=2) = (2*0.7667 + 2*0.35)/4 = 0.5583 -> 14*0.5583 = 7.82
        dedup_runs = []
        for idx in range(10):
            dedup_runs.append({
                "id": f"a-{idx}", "project_id": "v22-demo", "verification": "Verified",
                "date": "2027-01-01", "mac": "MacBook Pro M5 Max 40c 48 GB", "ram_gb": 48,
                "profile": "Xbox Series X", "resolution": "1280x720 -> 1920x1080",
                "res_in": "1280x720", "res_out": "1920x1080", "frame_generation": "off",
                "fps_median": 60.0, "fps_sort": 60.0, "low1_fps": 42.0,
                "duration_min": 15, "notes": "15m Open World by testerA",
            })
        dedup_runs.append({
            "id": "b-0", "project_id": "v22-demo", "verification": "Verified",
            "date": "2027-01-01", "mac": "MacBook Pro M5 Max 40c 48 GB", "ram_gb": 48,
            "profile": "Xbox Series X", "resolution": "1280x720 -> 1920x1080",
            "res_in": "1280x720", "res_out": "1920x1080", "frame_generation": "off",
            "fps_median": 20.0, "fps_sort": 20.0, "low1_fps": 14.0,
            "duration_min": 15, "notes": "15m Open World by testerB",
        })
        res_dedup = build.compute_mw_score_v22_beta(base_proj, dedup_runs, as_of_day="2027-01-02")
        self.assertEqual(res_dedup["coverage"]["testers"], 2)
        self.assertEqual(res_dedup["coverage"]["bands"], 1)
        self.assertEqual(res_dedup["coverage"]["bands_list"], ["flagship"])
        self.assertAlmostEqual(res_dedup["breakdown"]["perf_speed"], 7.82, places=2)

        # Single-tester n=1 shrinkage: 1 tester at 100% eff gets EB=(1*1.0 + 2*0.35)/3 = 0.5667 (NOT 1.0)
        res_n1 = build.compute_mw_score_v22_beta(base_proj, [dedup_runs[0]], as_of_day="2027-01-02")
        self.assertAlmostEqual(res_n1["breakdown"]["perf_speed"], round(14.0 * (1.70 / 3.0), 2), places=2)
        self.assertLess(res_n1["breakdown"]["perf_low"], 1.6)  # shrunk by n/(n+1) = 0.5

        # 3. Pixel-area res_factor_px anchored strictly at 720p (1280x720 = 921,600 px) = 1.00
        self.assertAlmostEqual(build._v22_res_factor_px({"res_in": "1280x720"}), 1.0, places=2)
        self.assertAlmostEqual(build._v22_res_factor_px({}), 1.0, places=2)
        self.assertGreaterEqual(build._v22_res_factor_px({"res_in": "1267x713"}), 0.99)  # fixes 713p cliff
        self.assertGreater(build._v22_res_factor_px({"res_in": "1296x544"}), 0.87)  # fair 21:9 pixel area
        self.assertLess(build._v22_res_factor_px({"res_in": "960x540"}), 1.0)
        self.assertAlmostEqual(build._v22_res_factor_px({"res_in": "640x360"}), 0.75, places=2)
        self.assertAlmostEqual(build._v22_res_factor_px({"res_in": "1920x1080"}), 1.12, places=2)
        self.assertAlmostEqual(build._v22_res_factor_px({"res_in": "2560x1440"}), 1.22, places=2)
        self.assertAlmostEqual(build._v22_res_factor_px({"res_in": "3840x2160"}), 1.32, places=2)

        # 4. World density fairness (1.00 / 0.92 / 0.85) & RT fairness (M3+ RT Off 0.80x, M1/M2 RT Off 1.00x)
        self.assertAlmostEqual(build._v22_density_factor({"preset": "World: Full"}), 1.0, places=2)
        self.assertAlmostEqual(build._v22_density_factor({"preset": "World: Balanced"}), 0.92, places=2)
        self.assertAlmostEqual(build._v22_density_factor({"preset": "World: Light"}), 0.85, places=2)
        self.assertAlmostEqual(build._v22_density_factor({"preset": "70/50/50"}), 0.85, places=2)
        self.assertAlmostEqual(build._v22_density_factor({"preset": "peds/traffic 50/50"}), 0.85, places=2)
        self.assertAlmostEqual(build._v22_density_factor({"draw_scale": 0.7}), 0.85, places=2)
        self.assertAlmostEqual(build._v22_density_factor({"crowd_density": 0.5}), 0.85, places=2)
        self.assertAlmostEqual(build._v22_rt_factor({"family": "m4", "preset": "RT Off"}, fam="m4"), 0.80, places=2)
        self.assertAlmostEqual(build._v22_rt_factor({"family": "m5", "notes": "BVH=0"}, fam="m5"), 0.80, places=2)
        self.assertAlmostEqual(build._v22_rt_factor({"family": "m1", "preset": "RT Off"}, fam="m1"), 1.00, places=2)
        self.assertAlmostEqual(build._v22_rt_factor({"family": "m2", "preset": "RT Off"}, fam="m2"), 1.00, places=2)

        # 5. Battery, non-gameplay (menus/intro/cutscene/flyover), and <3m non-standard exclusions
        self.assertTrue(build._v22_is_battery_run({"notes": "10m Open World on battery"}))
        self.assertTrue(build._v22_is_battery_run({"notes": "10m Open World on battery (not AC)"}))
        self.assertFalse(build._v22_is_battery_run({"notes": "10m Open World on AC power (not battery)"}))
        self.assertTrue(build._v22_is_battery_run({"power": "battery"}))
        self.assertFalse(build._v22_is_battery_run({"power": "ac", "notes": "battery test note"}))
        excluded_runs = [
            {
                "id": "bat-1", "project_id": "v22-demo", "verification": "Verified", "date": "2027-01-01",
                "mac": "MacBook Pro M5 Max 40c 48 GB", "ram_gb": 48, "frame_generation": "off",
                "fps_median": 55.0, "duration_min": 10, "notes": "10m Open World on Battery by uBat",
            },
            {
                "id": "cut-1", "project_id": "v22-demo", "verification": "Verified", "date": "2027-01-01",
                "mac": "MacBook Pro M5 Pro 20c 24 GB", "ram_gb": 24, "frame_generation": "off",
                "fps_median": 48.0, "duration_min": 5, "scene": "Opening cutscene", "notes": "by uCut",
            },
            {
                "id": "short-1", "project_id": "v22-demo", "verification": "Verified", "date": "2027-01-01",
                "mac": "MacBook Pro M4 Pro 20c 24 GB", "ram_gb": 24, "frame_generation": "off",
                "fps_median": 40.0, "duration_min": 1.8, "scene": "Open World", "notes": "by uShort",
            },
        ]
        res_excl = build.compute_mw_score_v22_beta(base_proj, excluded_runs, as_of_day="2027-01-02")
        self.assertEqual(res_excl["breakdown"]["perf"], 0.0)
        self.assertEqual(res_excl["coverage"]["fg0_runs_21d"], 0)

        # 6. Monotonicity: adding M1 Air 6.7 FPS or same-tester 1440p Native stress test NEVER drops score
        clean_set = [
            {
                "id": "c-1", "project_id": "v22-demo", "verification": "Verified", "date": "2027-01-01",
                "family": "m4", "mac": "MacBook Pro M4 Pro 20c 24 GB", "gpu_cores": 20, "ram_gb": 24,
                "profile": "Xbox Series S", "res_in": "1280x720", "res_out": "1920x1080",
                "frame_generation": "off", "fps_median": 32.0, "duration_min": 10, "notes": "10m Open World by tOne",
            },
            {
                "id": "c-2", "project_id": "v22-demo", "verification": "Verified", "date": "2027-01-01",
                "family": "m5", "mac": "MacBook Pro M5 Max 40c 48 GB", "gpu_cores": 40, "ram_gb": 48,
                "profile": "Xbox Series X", "res_in": "1280x720", "res_out": "1920x1080",
                "frame_generation": "off", "fps_median": 45.0, "duration_min": 10, "notes": "10m Open World by tTwo",
            },
        ]
        base_mono = build.compute_mw_score_v22_beta(base_proj, clean_set, as_of_day="2027-01-02")
        m1_air_run = {
            "id": "m1-air", "project_id": "v22-demo", "verification": "Verified", "date": "2027-01-01",
            "family": "m1", "mac": "MacBook Air M1 8c 16 GB", "gpu_cores": 8, "ram_gb": 16,
            "profile": "Xbox Series S", "res_in": "1024x576", "res_out": "1920x1080",
            "frame_generation": "off", "fps_median": 6.7, "duration_min": 5.4, "notes": "5.4m Open World by tM1",
        }
        stress_1440 = {
            "id": "st-1440", "project_id": "v22-demo", "verification": "Verified", "date": "2027-01-01",
            "family": "m4", "mac": "MacBook Pro M4 Pro 20c 24 GB", "gpu_cores": 20, "ram_gb": 24,
            "profile": "Xbox Series X", "res_in": "2560x1440", "res_out": "2560x1440",
            "frame_generation": "off", "fps_median": 11.0, "duration_min": 10, "notes": "10m Open World 1440p Native by tOne",
        }
        after_m1 = build.compute_mw_score_v22_beta(base_proj, clean_set + [m1_air_run], as_of_day="2027-01-02")
        after_stress = build.compute_mw_score_v22_beta(base_proj, clean_set + [stress_1440], as_of_day="2027-01-02")
        self.assertGreaterEqual(after_m1["score"], base_mono["score"])
        self.assertGreater(after_m1["breakdown"]["perf_legacy"], 0.0)
        self.assertGreaterEqual(after_stress["score"], base_mono["score"])

        # 7. 21-day window stale fallback + stock_build=False exclusion
        stale_runs = [
            {
                "id": "old-1", "project_id": "v22-demo", "verification": "Verified",
                "date": "2026-12-01", "mac": "MacBook Pro M4 Pro 20c 24 GB", "ram_gb": 24,
                "profile": "Xbox Series S", "res_in": "1280x720", "res_out": "1920x1080",
                "frame_generation": "off", "fps_median": 28.0, "fps_sort": 28.0,
                "duration_min": 10, "notes": "10m Open World by oldTester",
            },
            {
                "id": "nonstock-1", "project_id": "v22-demo", "verification": "Verified",
                "date": "2027-01-01", "mac": "MacBook Pro M5 Max 40c 48 GB", "ram_gb": 48,
                "profile": "Xbox Series X", "res_in": "2560x1440", "res_out": "3840x2160",
                "frame_generation": "off", "fps_median": 65.0, "fps_sort": 65.0,
                "stock_build": False, "duration_min": 10, "notes": "10m Open World by patchTester",
            },
        ]
        res_stale = build.compute_mw_score_v22_beta(base_proj, stale_runs, as_of_day="2027-01-02")
        self.assertTrue(res_stale["coverage"]["window_stale"])
        self.assertEqual(res_stale["coverage"]["fg0_runs_21d"], 0)
        self.assertEqual(res_stale["coverage"]["testers"], 1)
        self.assertEqual(res_stale["coverage"]["bands_list"], ["mid_pro"])

        # 8. Balanced 5-level P5 architecture ladder (+1.0 per eliminated layer) + M6 unbanded
        self.assertEqual(build._v22_arch_level_and_pts({"mw_v2": {"arch_tier": "rosetta_d3dmetal"}}), (1, 1.5))
        self.assertEqual(build._v22_arch_level_and_pts({"mw_v2": {"arch_tier": "rosetta_direct_metal"}}), (1, 2.0))
        self.assertEqual(build._v22_arch_level_and_pts({"mw_v2": {"arch_tier": "arm64_default"}}), (2, 3.0))
        self.assertEqual(build._v22_arch_level_and_pts({"mw_v2": {"arch_tier_v22": "fex_d3dmetal"}}), (2, 3.0))
        self.assertEqual(build._v22_arch_level_and_pts({"pill_override": "pill_hybrid", "mw_v2": {"arch_tier": "arm64_default"}}), (3, 4.0))
        self.assertEqual(build._v22_arch_level_and_pts({"mw_v2": {"arch_tier_v22": "zero_wine_direct_air"}}), (4, 5.0))
        self.assertEqual(build._v22_arch_level_and_pts({"mw_v2": {"arch_tier": "pure_arm64"}}), (5, 6.0))
        self.assertIsNone(build._v22_hardware_band({"mac": "MacBook Pro M6 12c 24 GB"}))
        self.assertEqual(build._v22_hardware_band({"mac": "MacBook Pro M5 10c 16 GB"}), "entry_modern")
        self.assertEqual(build._v22_hardware_band({"mac": "MacBook Air M1 8c 16 GB"}), "entry_legacy")

        # 9. Grade S gate blocks 90+ when 1% low < 25
        high_no_low1 = [
            {
                "id": "hi-1", "project_id": "v22-demo", "verification": "Verified",
                "date": "2027-01-01", "mac": "MacBook Pro M5 Max 40c 64 GB", "ram_gb": 64,
                "profile": "Xbox Series X", "res_in": "2560x1440", "res_out": "3840x2160",
                "frame_generation": "off", "fps_median": 58.0, "fps_sort": 58.0, "low1_fps": 20.0,
                "duration_min": 140, "hitches_per_min": 0.1, "notes": "140m Open World HW RT by u1",
            },
            {
                "id": "hi-2", "project_id": "v22-demo", "verification": "Verified",
                "date": "2027-01-01", "mac": "MacBook Pro M5 10c 16 GB", "ram_gb": 16,
                "profile": "Xbox Series S", "res_in": "1280x720", "res_out": "1920x1080",
                "frame_generation": "off", "fps_median": 28.0, "fps_sort": 28.0, "low1_fps": 19.0,
                "duration_min": 40, "hitches_per_min": 0.2, "notes": "40m Open World HW RT by u2",
            },
        ]
        s_proj = dict(base_proj, mw_v2=dict(base_proj["mw_v2"], arch_tier="pure_arm64"))
        res_gate = build.compute_mw_score_v22_beta(s_proj, high_no_low1, as_of_day="2027-01-02")
        self.assertLessEqual(res_gate["score"], 89.9)
        self.assertNotEqual(res_gate["grade"], "S")

    def test_v22_beta_ui_standardized_compare_and_fair_launcher_order(self):
        page = read(DOCS / "index.html")
        # Upgraded v2.2 pills (no Greek beta symbol!) + v2.2 Ready hints in drawers & hubs + v2.1 Live Climb Tips
        lb = re.search(r'<section class="section-block" id="leaderboard">(.*?)</section>', page, re.S).group(1)
        self.assertNotIn("v2.2β", lb)
        self.assertGreaterEqual(len(re.findall(r'<span class="mw-v22b"[^>]*>\d+\.\d+ [A-Z][+-]? · v2\.2</span>', lb)), 20)
        self.assertGreaterEqual(len(re.findall(r'<div class="rc-v22-box">', lb)), 12)
        self.assertIn("v2.1 Live Climb Tips", lb)
        self.assertIn("<b>v2.2 Ready:</b>", lb)
        self.assertIn('id="scoring-v22-beta"', page)

        # Zero "meritocratic" (or translated variants) across public surfaces
        for lang in build.SUPPORTED_LANGS:
            lp = read(DOCS / ("" if lang == "en" else lang) / "index.html")
            self.assertNotRegex(lp, r"meritocrat|méritocrat", lang)
        self.assertNotRegex(read(DOCS / "llms.txt"), r"meritocrat", "llms.txt")
        self.assertNotRegex(read(ROOT / "README.md"), r"meritocrat", "README.md")

        # Port hub page carries v2.2 Preview + v2.2 Ready breakdown
        fds_hub = read(DOCS / "ports/florida-driving-sim/index.html")
        self.assertIn('class="rc-v22-box"', fds_hub)
        self.assertIn("<strong>v2.2 Ready:</strong>", fds_hub)

        # API latest.json exports mw_v22_beta (with readiness_hints) while data-en.js does NOT bloat with it
        latest = json.loads(read(DOCS / "api/v1/latest.json"))
        self.assertEqual(latest.get("mw_score_beta"), "v22")
        self.assertEqual(latest.get("mw_score_beta_target"), "2027-01-15")
        self.assertTrue(all("mw_v22_beta" in p and "readiness_hints" in p["mw_v22_beta"] for p in latest["projects"]))
        self.assertNotIn("mw_v22_beta", read(DOCS / "data-en.js"))

        # /compare/ renders Verified-only Apples-to-Apples Standardized Tracks block
        cmp_html = read(DOCS / "compare/index.html")
        std_m = re.search(r'<section class="section-block" id="standardized-tracks">(.*?)</section>', cmp_html, re.S)
        self.assertIsNotNone(std_m)
        std_sec = std_m.group(1)
        self.assertIn("Rush Hour (~150s)", std_sec)
        self.assertIn("VIrage Reference", std_sec)
        for self_rep_id in ("mt-409", "mt-411", "mt-412", "mt-413", "mt-435"):
            self.assertNotIn(self_rep_id, std_sec)

        # #mac-launcher renders 1 full-width multi-port card + 4 official port apps sorted by live MW-Score v2.1
        # and has ZERO stale MW-Score v2.0 references
        lch = re.search(r'<section class="launcher-box" id="mac-launcher">(.*?)</section>', page, re.S).group(1)
        self.assertNotIn("MW-Score v2.0", lch)
        self.assertNotIn("MW-Score v2.0", read(ROOT / "data/ecosystem.json"))
        ids = re.findall(r'id="launcher-([^"]+)"', lch)
        self.assertEqual(ids[0], "americas-launcher-macos")
        self.assertEqual(len(ids), 5)
        self.assertEqual(set(ids[1:]), {"hybridmac-app", "fds-app", "hayt-app", "winmac-launcher-macos"})
        meta = build.load_json("meta.json")
        projects = {p["id"]: p for p in build.load_json("projects.json")}
        mac_tests = build.load_json("mac_tests.json")
        as_of = str(meta.get("last_updated_utc") or "")[:10]
        lch_to_pid = {
            "hybridmac-app": "hybridmac",
            "fds-app": "florida-driving-sim",
            "hayt-app": "hayt",
            "winmac-launcher-macos": "winmac-sahib453",
        }
        scores = [build.compute_mw_score_v21(projects[lch_to_pid[lid]], mac_tests, as_of_day=as_of)["score"] for lid in ids[1:]]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_base16g_non_m6_filter_and_best_pick_16gb_gate(self):
        meta = build.load_json("meta.json")
        projects = build.load_json("projects.json")
        mac_tests = build.load_json("mac_tests.json")
        as_of = str(meta.get("last_updated_utc") or "")[:10]

        # 1. Clean Base/16G UI metric strictly excludes M6 (mt-265, mt-330, mt-118) & 32 GB sub-720p RT-Off (mt-428)
        self.assertLess(build._compute_ui_base16_fps("hybridmac", mac_tests), 25.0)
        self.assertAlmostEqual(build._compute_ui_base16_fps("florida-driving-sim", mac_tests), 13.8, places=1)
        self.assertAlmostEqual(build._compute_ui_base16_fps("winmac-sahib453", mac_tests), 16.3, places=1)
        self.assertAlmostEqual(build._compute_ui_base16_fps("hayt", mac_tests), 26.3, places=1)
        self.assertEqual(build._compute_ui_base16_fps("3r1-graphics-macos", mac_tests), 0.0)

        # Synthetic M6-only port returns 0.0
        m6_only = [
            {"id": "syn-m6", "project_id": "m6-demo", "verification": "Verified", "family": "m6",
             "mac": "Mac mini M6 (12c)", "gpu_cores": 12, "ram_gb": 16, "fps_median": 29.0, "duration_min": 10},
        ]
        self.assertEqual(build._compute_ui_base16_fps("m6-demo", m6_only), 0.0)

        # Rendered leaderboard cards reflect clean Base/16G values (zero M6 / 32 GB leaks)
        page = read(DOCS / "index.html")
        fds_card = page.split('id="proj-florida-driving-sim"', 1)[1].split("</article>", 1)[0]
        self.assertIn("Base/16G: <strong>13.8 FPS</strong>", fds_card)
        hm_card = page.split('id="proj-hybridmac"', 1)[1].split("</article>", 1)[0]
        self.assertIn("Base/16G: <strong>21.2 FPS</strong>", hm_card)
        wm_card = page.split('id="proj-winmac-sahib453"', 1)[1].split("</article>", 1)[0]
        self.assertIn("Base/16G: <strong>16.3 FPS</strong>", wm_card)

        # 2. Best Pick 16 GB Base / Air requires >=2 verified stock 16 GB M1-M5 runs OR >=15m soak
        mw_by_pid = {p["id"]: build.compute_mw_score_v21(p, mac_tests, as_of_day=as_of) for p in projects if not p.get("archived")}
        picks = {bp["tier"]: bp for bp in build._compute_best_picks_by_mac(projects, mac_tests, mw_by_pid, as_of)}
        self.assertNotEqual(picks["base16"]["project_id"], "osx-box")
        self.assertIn(picks["base16"]["project_id"], ("hybridmac", "florida-driving-sim", "winmac-sahib453"))
        self.assertEqual(picks["max"]["project_id"], "florida-driving-sim")
        self.assertEqual(picks["pro"]["project_id"], "hybridmac")
        self.assertEqual(picks["m12"]["project_id"], "zverdvd-m1-max")


if __name__ == "__main__":
    unittest.main()
