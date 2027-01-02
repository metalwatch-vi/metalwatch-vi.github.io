"""Wave 4 contracts. No live network, desktop, clipboard, private ops or Git writes."""

import base64
import gzip
import io
import json
import re
import subprocess
import tempfile
import unittest
import urllib.error
import urllib.parse
from contextlib import redirect_stderr
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import build, inbox, publish, radar
from scripts.clean_room import clean_radar_text


ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 21)
LOG = """<!--
## GOLD / IRIDIO
- [hidden] do not import
-->
## GOLD / IRIDIO (Ready for Playbook)
- [2026-12-21] measured A/B
- [x] already published
- [ ] second finding
## WATCH (Open / Unmeasured · 21-Day Auto-Expiry)
### Group
- [opened: 2026-11-29] expired
- [opened: 2026-11-30] exactly 21 days
- recent [opened: 2026-12-20]
- [x] done [opened: 2026-10-01]
## SUPERSEDED (Retire on Next Playbook Cycle)
- [opened: 2026-01-01] retired
"""


class RadarTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = self.root / "data"
        self.ops = self.root / "ops"
        self.book = self.root / "docs" / "playbook.md"
        for path in (self.data, self.ops, self.book.parent):
            path.mkdir()
        state = patch.multiple(radar, ROOT=str(self.root), DATA_DIR=str(self.data), OPS_DIR=str(self.ops),
                               CACHE_FILE=str(self.root / "cache.json"))
        state.start()
        self.addCleanup(state.stop)

    def test_required_json_and_optional_cache(self):
        path = self.data / "projects.json"
        for content in (None, b"[", b"\xff", b"null", b"[NaN]", b"{}"):
            with self.subTest(content=content):
                if content is not None:
                    path.write_bytes(content)
                with self.assertRaisesRegex(ValueError, "projects.json"):
                    radar.load_json_required(path)
                self.assertEqual(radar.load_json_safe(path, {}), {})
        path.write_text('[{"name":"demo"}]', encoding="utf-8")
        self.assertEqual(radar.load_json_required(path), [{"name": "demo"}])

    def write_masters(self):
        masters = {
            "projects": [{"repo": "owner/Demo", "score": 40, "milestone": "test", "track": "native",
                          "verification": "Self-reported"}],
            "pc_refs": [], "ps5_tools": [], "meta": {}, "ecosystem": {},
            "mac_tests": [
                {"date": "2026-12-14", "mac": "M2", "ram_gb": 16, "status": "Verified"},
                {"tested_at": "2026-12-15", "mac": "M2", "ram_gb": 16, "verification": "Verified"},
                {"date": "2026-12-18", "mac": "M2", "ram_gb": 24, "status": "Self-reported"},
                {"date": "2026-12-21", "mac": "M2", "ram_gb": 24, "status": "Verified",
                 "project": "Demo", "id": "test-drop", "scene": "Regression", "fps_median": 12.5,
                 "frame_generation": "on_excluded"},
            ],
        }
        for name, value in masters.items():
            (self.data / (name + ".json")).write_text(json.dumps(value), encoding="utf-8")

    def test_all_six_masters_fail_before_network_or_output(self):
        self.write_masters()
        masters = list(self.data.glob("*.json"))
        self.assertEqual(len(masters), 6)
        with patch.object(radar, "get_token") as token:
            for path in masters:
                with self.subTest(name=path.name):
                    original = path.read_bytes()
                    path.write_bytes(b"{")
                    with self.assertRaisesRegex(SystemExit, path.name) as err:
                        radar.main()
                    self.assertTrue(err.exception.code)
                    path.write_bytes(original)
            token.assert_not_called()
        self.assertFalse((self.root / "briefing_ia.md").exists())

    def test_only_gold_and_strict_21_day_expiry(self):
        path = self.ops / "engineering_log.md"
        path.write_text(LOG, encoding="utf-8")
        (self.ops / "playbook_queue.md").write_text("- [legacy] ignore", encoding="utf-8")
        queue = radar.load_playbook_queue_section(TODAY)
        self.assertEqual((queue.gold_count, queue.expired_count), (2, 1))
        self.assertEqual(queue.lines[1:-1], ["- [2026-12-21] measured A/B", "- [ ] second finding"])
        self.assertEqual(path.read_text(encoding="utf-8"), LOG)

    def test_no_ops_legacy_and_watch_only(self):
        self.assertEqual(radar.load_playbook_queue_section(TODAY), ([], 0, 0))
        (self.ops / "playbook_queue.md").write_text("- [legacy] keep\n- [X] skip", encoding="utf-8")
        self.assertEqual(radar.load_playbook_queue_section(TODAY).gold_count, 1)
        (self.ops / "engineering_log.md").write_text("## WATCH\n- [opened: 2026-11-10] watch", encoding="utf-8")
        self.assertEqual(radar.load_playbook_queue_section(TODAY), ([], 0, 1))

    def test_playbook_margin_in_bytes(self):
        self.assertEqual(radar.playbook_health()[0], "WARN")
        self.book.write_text("é" * 32500, encoding="utf-8")
        self.assertEqual(radar.playbook_health(), ("OK", "0 B libres (65,000/65,000 B)"))
        with self.book.open("ab") as f:
            f.write(b"x")
        self.assertEqual(radar.playbook_health(), ("WARN", "1 B de exceso (65,001/65,000 B)"))

    def test_generated_frames_never_headline_a_benchmark(self):
        headlines = {}
        radar.record_candidate(headlines, "Demo", "M4 71 FPS with FG", True)
        radar.record_candidate(headlines, "Demo", "FG off 21 FPS, M4 FG on 71 FPS", True)
        self.assertEqual(headlines, {})
        captured = "## X\n- **M4 FG**\n  > M4 71 FPS"
        self.assertEqual(radar.extract_benchmark_digest([], captured), [])
        radar.record_candidate(headlines, "Demo", "M4 21 FPS regression, FG off", True)
        self.assertEqual(set(headlines), {"benchmark", "second", "regression"})

    def test_forgejo_window_releases_commits_and_partial_failure(self):
        since = radar.parse_iso("2026-12-21T07:00:00Z")
        now = radar.parse_iso("2026-12-21T10:00:00Z")
        base = "https://git.vodka.build/api/v1/repos/skuza/vodka"
        releases = [
            {"tag_name": "draft", "draft": True, "created_at": now.isoformat()},
            {"tag_name": "future", "published_at": "2026-12-22T00:00:00Z"},
            {"tag_name": "v0.9.1", "published_at": since.isoformat(), "body": "Release notes"},
        ]
        commit = {"sha": "abcd1234", "commit": {"author": {"date": now.isoformat()}, "message": "fix\nnotes"}}
        active, candidates = set(), []
        replies = [(200, {}, {}, False), (200, [commit], {}, False), (200, releases, {}, False)]
        with patch.object(radar, "fetch_json", side_effect=replies) as fetch:
            ok, lines, status, changed = radar.check_forgejo_repo(
                "git.vodka.build", "skuza/vodka", "PC Upstream VODKA", since, now, active, candidates
            )
        self.assertEqual((ok, status, changed), (True, "OK", True))
        self.assertEqual([c.args[0] for c in fetch.call_args_list],
                         [base, base + "/commits?limit=20&stat=false&verification=false&files=false",
                          base + "/releases?limit=5"])
        for call in fetch.call_args_list:
            self.assertEqual(call.kwargs["timeout"], 30)
            self.assertFalse(call.kwargs.get("soft_fail", False))
            self.assertNotIn("Authorization", call.args[1])
            self.assertEqual(call.args[1].get("User-Agent"), radar.FORGEJO_BROWSER_UA)
        self.assertEqual(active, {"git.vodka.build/skuza/vodka"})
        self.assertIn("abcd123", "\n".join(lines))
        self.assertEqual([c[3] for c in candidates], ["Release v0.9.1"])

        with patch.object(radar, "fetch_json", side_effect=[replies[0], (503, {}, {}, False), replies[2]]):
            ok, lines, status, changed = radar.check_forgejo_repo(
                "git.vodka.build", "skuza/vodka", "PC Upstream VODKA", since, now, set()
            )
        self.assertEqual((ok, status, changed), (False, "commits HTTP 503", True))
        self.assertIn("v0.9.1", "\n".join(lines))

    def test_gtahub_alias_fallback_and_html_error_sanitization(self):
        # Deleted skuza/vodka removed from live alias & direct watch; post-VODKA continuations added
        self.assertNotIn("skuza-oss/vodka", radar.GTAHUB_ALIAS_SLUGS)
        direct_slugs = {slug for _, slug, _ in radar.FORGEJO_DIRECT_WATCH}
        self.assertNotIn("skuza/vodka", direct_slugs)
        self.assertTrue({
            "LITH/vodka-reflection-fixes",
            "ClemEsBot1/vodka-continued",
            "InternalEXE/coroq",
            "Mandy/Mandy",
        } <= direct_slugs)
        self.assertNotIn("Silica01/Silica", radar.EXTRA_MAC_WATCH)
        self.assertNotIn("TheHandsomeShr3k/HybridMac", radar.EXTRA_MAC_WATCH)
        self.assertIn("zidhuship/silvex", radar.ECOSYSTEM_TOOL_WATCH)
        self.assertIn("MandyFR/mandy", radar.ECOSYSTEM_TOOL_WATCH)
        self.assertIn("LuckyHead11/ViceLauncher", radar.ECOSYSTEM_TOOL_WATCH)
        self.assertIn("oak.radicle.garden", radar.RADICLE_SEEDS)
        rad_rids = {rid for rid, _, _ in radar.RADICLE_DIRECT_WATCH}
        self.assertTrue({
            "rad:z3jnQhPdrqGfy1WTBNJPwV5q1KvCt",
            "rad:z3LpR11DDTA6XyYrPfBAXGt4DGCho",
            "rad:z3ULDktgDAGeQZNxJa1e6gfoNzFzt",
        } <= rad_rids)

        now = radar.parse_iso("2026-12-24T19:00:00Z")
        aliases = {"old/demo": [("git.gtahub.st", "new/demo"), ("git.alt.test", "new/demo")]}
        replies = [(503, {}, {}, False), (200, {}, {}, False), (200, [], {}, False)]
        with patch.dict(radar.GTAHUB_ALIAS_SLUGS, aliases, clear=True), \
                patch.object(radar, "fetch_json", side_effect=replies) as fetch:
            ok, lines, status = radar.check_gtahub("old/demo", now, now, set())
        self.assertEqual((ok, status), (True, "OK"))
        self.assertEqual(fetch.call_args_list[0].args[0], "https://git.gtahub.st/api/v1/repos/new/demo")
        self.assertIn("https://git.alt.test/new/demo", lines[0])
        self.assertNotIn("old/demo", str(fetch.call_args_list))

        # HTML error payloads (dict message or raw str) are sanitized to single-line concise errors
        for payload in ({"message": "<!DOCTYPE html>\n<html><body>503 Service Unavailable</body></html>"},
                        "<html>\n<head><title>502</title></head>\n</html>"):
            with patch.object(radar, "fetch_json", return_value=(503, payload, {}, False)):
                ok, lines, status = radar.check_gtahub("owner/repo", now, now, set())
            self.assertFalse(ok)
            self.assertEqual(status, "HTTP 503 (HTML error page)")
            self.assertNotIn("\n", status)
            self.assertNotIn("<html", lines[0].lower())

    def test_catalog_excludes_direct_targets_and_normalized_mirrors(self):
        slugs = [slug for _, slug, _ in radar.FORGEJO_DIRECT_WATCH]
        slugs.extend(["github/Baghdady92usa--WinMac", "larpcity/larp",
                      "github/LITH--vodka-reflection-fixes", "github/skuza-oss--vodka",
                      "new/PengVIn", "github/new--PengVIn"])
        items = [{"full_name": slug, "description": "Metal"} for slug in slugs[:-2]]
        items += [{"full_name": slug} for slug in slugs[-2:]]
        with patch.object(radar, "fetch_json", return_value=(200, {"data": items}, {}, False)) as fetch:
            result = radar.discover_gtahub_catalog(datetime.now(timezone.utc), {"skuza-oss/vodka"})
        self.assertEqual(re.findall(r"`([^`]+)`", "\n".join(result)), ["new/PengVIn"])
        urls = [c.args[0] for c in fetch.call_args_list]
        for term in ("vodka", "winmac", "larp", "victory"):
            self.assertTrue(any(url.endswith(f"q={term}&limit=25") for url in urls))

    def test_direct_watch_routes_sections_and_skips_discontinued_or_duplicate_451_probe(self):
        self.write_masters()
        refs = [
            {"name": "Vodka", "repo": "skuza-oss/vodka", "status": "Discontinued (GitHub 451 · No Mirror)", "score": 93.4, "fps": "-"},
            {"name": "Alias", "repo": "owner/alias", "status": "451", "score": 90, "fps": "-"},
        ]
        (self.data / "pc_refs.json").write_text(json.dumps(refs), encoding="utf-8")
        targets = (("git.gtahub.st", "LITH/vodka-reflection-fixes", "PC Upstream VODKA/Anachronic"),
                   ("git.gtahub.st", "baghdady92usa/WinMac", "Mac Fork"))
        aliases = {"owner/alias": [("git.gtahub.st", "LITH/vodka-reflection-fixes")]}
        stamp = "2026-12-21T09:00:00Z"

        def fake_fetch(url, *args, **kwargs):
            if "/api/v1/repos/" in url:
                if "/releases?" in url:
                    old = "2026-12-20T09:00:00Z"
                    tag, published = ("v0.9.1", old) if "vodka-reflection-fixes" in url else ("mac-1", stamp)
                    return 200, [{"tag_name": tag, "published_at": published}], {}, False
                return 200, [] if "/commits?" in url else {}, {}, False
            return 503, {}, {}, False

        with patch.multiple(radar, EXTRA_MAC_WATCH=(), EXTRA_PS5_WATCH=(), ECOSYSTEM_TOOL_WATCH=(),
                            EXTRA_MAC_BRANCH_WATCH=(), DYNAMIC_BRANCH_WATCH_REPOS=(), KNOWN_404_MIRRORS=[],
                            FORGEJO_DIRECT_WATCH=targets, GTAHUB_ALIAS_SLUGS=aliases,
                            get_token=lambda: None, fetch_json=fake_fetch), \
                patch.object(radar, "datetime", wraps=datetime) as clock, \
                patch.object(radar, "discover_repos", return_value=[]) as discover, \
                patch.object(radar, "check_gtahub") as mirror, patch.object(radar.subprocess, "run"), \
                patch.object(radar.sys, "argv", ["radar.py", "3", "--discover"]), redirect_stderr(io.StringIO()):
            clock.now.return_value = datetime(2026, 12, 21, 10, tzinfo=timezone.utc)
            radar.main()
        mirror.assert_not_called()
        self.assertTrue({"lith/vodka-reflection-fixes", "baghdady92usa/winmac"} <= discover.call_args.args[-1])
        report = (self.root / "radar_latest.md").read_text(encoding="utf-8")
        mac = report.split("## Apple Silicon Repos", 1)[1].split("## PS5 Watch", 1)[0]
        pc = report.split("## PC Reference Repos", 1)[1].split("## Official GitHub", 1)[0]
        self.assertIn("git.gtahub.st/baghdady92usa/WinMac", mac)
        self.assertIn("mac-1", mac)
        self.assertIn("Latest release: `v0.9.1`", pc)
        self.assertEqual(report.count("git.gtahub.st/LITH/vodka-reflection-fixes"), 1)
        self.assertIn("Repositorios con cambios en 3 h** 1", report)
        self.assertIn("| Forgejo/Gitea | OK | 2 direct repo checks", report)

    def test_offline_radar_summary_and_clipboard_failure(self):
        self.write_masters()
        self.book.write_bytes(b"a" * 50)
        (self.ops / "engineering_log.md").write_text(LOG, encoding="utf-8")
        (self.ops / "WORKFLOW.md").write_text("Editor contract", encoding="utf-8")
        stamp = "2026-12-21T09:00:00Z"

        def fake_fetch(url, *args, **kwargs):
            if url.endswith("/repos/owner/Demo"):
                return 200, {"pushed_at": stamp}, {}, False
            if "/repos/owner/Demo/issues?" in url:
                issue = {"number": 7, "updated_at": stamp, "user": {"login": "tester"},
                         "title": "M3 20 FPS regression", "body": "Full benchmark evidence"}
                return 200, [issue], {}, False
            if "/repos/owner/Demo/commits?" in url:
                commit = {"sha": "abc1234", "commit": {"message": "Test change", "author": {"date": stamp}}}
                return 200, [commit], {}, False
            return 503, {}, {}, False

        stderr = io.StringIO()
        with patch.multiple(radar, EXTRA_MAC_WATCH=("owner/Offline",), EXTRA_PS5_WATCH=(),
                            ECOSYSTEM_TOOL_WATCH=(), EXTRA_MAC_BRANCH_WATCH=(("owner/Demo", "dev"),),
                            DYNAMIC_BRANCH_WATCH_REPOS=(), KNOWN_404_MIRRORS=[], UPSTREAM_WATCH_REPOS=[],
                            FORGEJO_DIRECT_WATCH=(),
                            get_token=lambda: None, fetch_json=fake_fetch), \
                patch.object(radar, "datetime", wraps=datetime) as clock, \
                patch.object(radar, "discover_repos", return_value=["weekly evidence"]) as discover, \
                patch.object(radar.sys, "platform", "darwin"), \
                patch.object(radar.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "pbcopy")), \
                redirect_stderr(stderr):
            clock.now.return_value = datetime(2026, 12, 21, 10, tzinfo=timezone.utc)
            for weekly in (False, True):
                argv = ["radar.py", "6"] + (["--discover"] if weekly else [])
                with patch.object(radar.sys, "argv", argv):
                    radar.main()
                report = (self.root / "briefing_ia.md").read_text(encoding="utf-8")
                self.assertTrue(report.startswith("## Source Health"))
                self.assertIn("| docs/playbook.md | OK | 64,950 B libres", report)
                summary = report.split("## Executive Radar Summary\n", 1)[1].split("\n---", 1)[0]
                for signal in ("weekly --discover" if weekly else "daily fast", "Repositorios con cambios en 6 h** 1",
                               "3 de 4 verificadas", "2 de 3 verificadas", "Configuraciones nuevas** 1",
                               "test-drop", "**2nd-Mac** · owner/Demo #7", "M3 20 FPS", "64,950 B libres",
                               "**GOLD pendiente** 2", "**WATCH >21d** 1", "mediana de 12.5 FPS nativos"):
                    self.assertIn(signal, summary)
                self.assertIn("Editor contract", report)
                self.assertIn("Cobertura parcial", summary)
                self.assertIn("Full benchmark evidence", report)
                self.assertIn("measured A/B", report)
                self.assertNotIn("exactly 21 days", report)
                self.assertEqual(discover.call_count, int(weekly))
        self.assertIn("WARN: pbcopy failed (", stderr.getvalue())
        self.assertNotIn("copiado al portapapeles", stderr.getvalue())

    def test_v210_regression_classifier_and_ranked_selection(self):
        headlines = {}
        # BareMetalVI #1176 fix PR must never trigger regression false positive
        radar.record_candidate(
            headlines,
            "BareMetalVI/BareMetalVI #1176",
            "Fix POS_W_FLOAT W vs 1/W sand artifact. Tested on M5 Pro, no regression in FPS and fixes regression from earlier pass.",
            second_mac=False,
            is_pr=True,
            state="OPEN",
            title="Fix POS_W_FLOAT W vs 1/W sand artifact",
        )
        radar.record_candidate(
            headlines,
            "BareMetalVI/BareMetalVI #1174",
            "Merge v11 audio and RT improvements; caused a regression in test draft before fix.",
            second_mac=False,
            is_pr=True,
            state="MERGED",
            title="Merge v11 audio and RT improvements",
        )
        # Negated and fix-intent phrases on issues must not trigger regression
        for benign in (
            "Verified M4 Pro 24 GB: 0 regressions after shader rebuild",
            "No regression observed on M5 Max 64 GB free roam",
            "Fixes regression in water reflections without performance regression",
            "Added regression test suite for 16 GB retention",
            "Checked for regressions: regression-free build",
        ):
            radar.record_candidate(headlines, "owner/Demo #2", benign, is_pr=False)
        self.assertNotIn("regression", headlines)

        # Vague mention gets replaced by explicit user issue with numeric FPS drop
        radar.record_candidate(headlines, "owner/Demo #5", "Possible regression on new build", is_pr=False)
        self.assertIn("#5", headlines["regression"])
        radar.record_candidate(
            headlines,
            "owner/Demo #9",
            "M4 Pro 24 GB FPS dropped from 28 to 15 FPS in free roam",
            is_pr=False,
            title="M4 Pro 24 GB FPS drop in free roam",
        )
        self.assertIn("#9", headlines["regression"])
        self.assertIn("28 to 15 FPS", headlines["regression"])

        # Explicit Revert PR title still surfaces if no stronger issue exists
        revert_hl = {}
        radar.record_candidate(
            revert_hl,
            "owner/Demo #11",
            "Revert shader cache due to 8 FPS drop",
            is_pr=True,
            state="MERGED",
            title="Revert shader cache",
        )
        self.assertIn("regression", revert_hl)

    def test_v210_micro_polish_regression_test_and_crabbyfiles_filter(self):
        # 1. BareMetalVI #1177 phrasing ("and a regression for lift_settings_key") must NOT trigger regression
        hl = {}
        for phrasing in (
            "Adds unit coverage and a regression for lift_settings_key",
            "Add a regression for lift_settings_key on M4 Pro",
            "Includes regression check for shader cache lift_settings_key",
            "Wrote a regression test for ARM64 pipeline keys",
        ):
            radar.record_candidate(
                hl,
                "BareMetalVI/BareMetalVI #1177",
                phrasing,
                is_pr=False,
                title=phrasing,
            )
        self.assertNotIn("regression", hl)

        # 2. crabbyfiles blocked by RE_OFFTOPIC_DISCOVER_REPO and filtered in scan_private_fork_signals
        self.assertIsNotNone(radar.RE_OFFTOPIC_DISCOVER_REPO.search("someone/crabbyfiles"))
        self.assertIsNotNone(radar.RE_OFFTOPIC_DISCOVER_REPO.search("owner/misc crabbyfiles Metal port"))
        now = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
        since_dt = now - timedelta(hours=6)
        fake_payload = {
            "items": [
                {
                    "repository_url": "https://api.github.com/repos/foo/crabbyfiles",
                    "number": 7,
                    "title": "macOS Apple Silicon MetalFX direct Metal issue",
                    "body": "D3DMetal macbox-gdk reference",
                    "updated_at": "2026-12-27T11:30:00Z",
                },
                {
                    "repository_url": "https://api.github.com/repos/bar/unrelated-repo",
                    "number": 9,
                    "title": "crabbyfiles D3DMetal Apple Silicon discussion",
                    "body": "macbox-gdk MetalFX",
                    "updated_at": "2026-12-27T11:35:00Z",
                },
            ]
        }
        with patch.object(radar, "fetch_json", return_value=(200, fake_payload, {}, False)):
            out = radar.scan_private_fork_signals(
                {"apple_silicon_private": [], "ps5_private": []},
                [],
                since_dt,
                now,
                {},
                {},
                known_lower=set(),
            )
        self.assertEqual(out, ["_Sin menciones nuevas de forks privados en esta ventana._"])

    def test_v210_fg_warning_precision(self):
        # Shader interpolation, BG/FG, and explicit FG-off forms must NOT trigger [FG]
        for safe_text in (
            "Fix perspective interpolation in POS_W_FLOAT pixel shader",
            "Barycentric interpolation mismatch on Apple Silicon",
            "Split BG/FG render targets cleanly",
            "M4 Pro 24 GB: 24.5 FPS native (FG is off)",
            "M5 Pro 48 GB: 28 FPS, FG is disabled, FG=false",
            "M3 Max: 21 FPS, not using FG, METALFX_FG=0 METALFX_FI=false",
        ):
            with self.subTest(safe_text=safe_text):
                self.assertFalse(radar.has_fg_warning(safe_text))

        # True frame generation / interpolation mentions MUST trigger [FG]
        for fg_text in (
            "M4 Pro 55 FPS with frame interpolation enabled",
            "Showing 60 interpolated frames on M4 Max",
            "Interpolated FPS reached 72 on M5",
            "Running MacFrameGen at 2x on M3 Pro",
            "AFMF / framegen gives 64 FPS",
            "Tested with METALFX_FG=1 and 60 FPS",
            "M4 Pro 48 FPS with FG on",
            "M4 Max FG 2x mode 58 FPS",
            "FG=true benchmark run",
            "FG=1 enabled",
        ):
            with self.subTest(fg_text=fg_text):
                self.assertTrue(radar.has_fg_warning(fg_text))

    def test_v210_strict_benchmark_second_mac_and_inbox_filter(self):
        # Routine commit mentioning metal/shader/crash/macOS is NOT a benchmark signal
        self.assertFalse(radar.is_benchmark_signal("metal: fix shader crash on macOS"))
        self.assertTrue(radar.is_benchmark_signal("M3 Pro 36 GB: 24.5 FPS in free roam (40.8 ms)"))
        self.assertIsNotNone(radar.RE_PLAYBOOK_GOLD.search("alignment 0x100 boundary"))
        self.assertIsNone(radar.RE_PLAYBOOK_GOLD.search("offset 0x1000 padding"))

        # extract_benchmark_digest skips raw commit bullets and deduplicates comment prefixes
        blocks = [(
            "owner/Demo",
            [
                "- `abcdef1` (hace 1h) **M4 Pro 30 FPS shader tweak** - *dev*",
                "- `beta` `1234567` (hace 1h) **M5 Pro 28 FPS branch test** - *dev*",
                "- 🎯 2ND-MAC 📊 **#12** (hace 1h, *alice*): M3 Pro 24.5 FPS native in free roam",
                "- 📊 **#12** (hace 2h, *bob*): M3 Pro 24.5 FPS native in free roam",
            ],
        )]
        digest = radar.extract_benchmark_digest(blocks, "")
        self.assertEqual(len(digest), 1)
        self.assertIn("alice", digest[0])
        self.assertNotIn("abcdef1", digest[0])
        self.assertNotIn("1234567", digest[0])

        # score_deep_signal excludes org MEMBER/OWNER/COLLABORATOR and includes concise 110-char external 2nd-Mac
        self_rep = {"org/demo"}
        concise_body = "Tested on M3 Pro 36 GB macOS 27.3: 24.2 native FPS median in free roam (41.3 ms), 0 crashes over 12 minutes."
        self.assertGreater(len(concise_body), 80)
        self.assertLess(len(concise_body), 200)
        for assoc in ("OWNER", "MEMBER", "COLLABORATOR"):
            score, is_2nd = radar.score_deep_signal(
                "org/Demo", "M3 Pro benchmark", concise_body, "teammate", self_rep, author_association=assoc
            )
            self.assertFalse(is_2nd, assoc)
            self.assertEqual(score, 0, assoc)

        score, is_2nd = radar.score_deep_signal(
            "org/Demo", "M3 Pro benchmark", concise_body, "external_user", self_rep, author_association="NONE"
        )
        self.assertTrue(is_2nd)
        self.assertGreaterEqual(score, 40)

        # inspect_github_repo promotes 110-char external 2nd-Mac into deep_candidates (>80 threshold)
        now = radar.parse_iso("2026-12-27T12:00:00Z")
        since = now - timedelta(hours=6)
        stamp = "2026-12-27T11:00:00Z"
        deep_cands = []
        gh_stats = {"ok": 0, "hits": 0, "errors": [], "known_or_gone": [], "rem": "?", "active_repos": set()}
        gt_stats = {"checks": 0, "errors": []}

        def fake_repo_fetch(url, *args, **kwargs):
            if url.endswith("/repos/org/Demo"):
                return 200, {"pushed_at": "2026-12-20T00:00:00Z", "stargazers_count": 5}, {"X-RateLimit-Remaining": "4999"}, False
            if "/issues?" in url:
                return 200, [{
                    "number": 42,
                    "updated_at": stamp,
                    "created_at": stamp,
                    "state": "open",
                    "user": {"login": "external_user"},
                    "author_association": "NONE",
                    "title": "M3 Pro free roam FPS report",
                    "body": concise_body,
                }], {"X-RateLimit-Remaining": "4998"}, False
            if "/issues/comments?" in url:
                return 304, [], {"X-RateLimit-Remaining": "4998"}, True
            return 404, {}, {}, False

        with patch.object(radar, "fetch_json", side_effect=fake_repo_fetch):
            radar.inspect_github_repo(
                "org/Demo", since, now, {}, {}, gh_stats, gt_stats,
                self_reported_repos=self_rep, deep_candidates=deep_cands, headlines={},
            )
        self.assertEqual(len(deep_cands), 1)
        self.assertTrue(deep_cands[0][6])
        # Honest gh_stats: two 200 OK calls, one 304 cache hit (NOT double-counted in ok)
        self.assertEqual((gh_stats["ok"], gh_stats["hits"]), (2, 1))

        # filter_inbox_for_briefing keeps Mac/PS5 posts even when a comment casually mentions firefox/ddr3
        inbox_sample = (
            "# MetalWatch-VI Manual Radar Capture\n"
            "- **Capturado (UTC):** 2026-12-27 · **Items:** 2\n\n"
            "## Reddit (2)\n"
            "- **Florida Driving Sim on Codeberg adds MTL4 support** https://codeberg.org/dev/fds\n"
            "  > Tested Silica and mixVI too, 26 FPS native\n"
            "  - *Top comment:* I read the notes in firefox on my ddr3 desktop\n"
            "- **Qwen Code released today** https://x.com/ai/status/1\n"
            "  > Big AI benchmark\n"
        )
        filtered = radar.filter_inbox_for_briefing(inbox_sample)
        self.assertIn("Florida Driving Sim on Codeberg", filtered)
        self.assertNotIn("Qwen Code released today", filtered)

    def test_v350_inbox_filter_keeps_modern_mac_signals_and_drops_spam(self):
        inbox_sample = (
            "# MetalWatch-VI Manual Radar Capture\n"
            "- **Capturado (UTC):** 2026-12-29 · **Items:** 14\n\n"
            "## x:search:core#123456 (14)\n"
            "- **@dev1** (2026-12-29T00:00:00Z) - https://x.com/dev1/status/1\n"
            "  > Hayt progress update on shader pipeline\n"
            "- **@dev2** (2026-12-29T00:01:00Z) - https://x.com/dev2/status/2\n"
            "  > Mast Framework 1.0 milestone writeup\n"
            "- **@dev3** (2026-12-29T00:02:00Z) - https://x.com/dev3/status/3\n"
            "  > HybridMac new commit by TheHandsomeShr3k\n"
            "- **@dev4** (2026-12-29T00:03:00Z) - https://x.com/dev4/status/4\n"
            "  > Direct-AIR shader lowering test\n"
            "- **@nethergamerhd** (2026-12-29T00:04:00Z) - https://x.com/nethergamerhd/status/5\n"
            "  > Quick stability check after update\n"
            "- **@dev6** (2026-12-29T00:05:00Z) - https://x.com/dev6/status/6\n"
            "  > VIctory-SebMac testing branch update\n"
            "- **@dev7** (2026-12-29T00:06:00Z) - https://x.com/dev7/status/7\n"
            "  > AMD Redstone feature notes\n"
            "- **@dev8** (2026-12-29T00:07:00Z) - https://x.com/dev8/status/8\n"
            "  > Tavern UI wrapper update\n"
            "- **@dev9** (2026-12-29T00:08:00Z) - https://x.com/dev9/status/9\n"
            "  > Mirror seeded at oak.radicle.garden and seed.radicle.garden\n"
            "- **@dev10** (2026-12-29T00:09:00Z) - https://x.com/dev10/status/10\n"
            "  > Testing winemsync synchronization patch\n"
            "- **@spam1** (2026-12-29T00:10:00Z) - https://x.com/spam1/status/11\n"
            "  > New coin launching on pump.fun right now\n"
            "- **@spam2** (2026-12-29T00:11:00Z) - https://x.com/spam2/status/12\n"
            "  > 5 New Free GitHub Repos you need to bookmark\n"
            "- **@spam3** (2026-12-29T00:12:00Z) - https://x.com/spam3/status/13\n"
            "  > Pure bagwork memecoin alpha\n"
            "- **@spam4** (2026-12-29T00:13:00Z) - https://x.com/spam4/status/14\n"
            "  > Found a link on rutracker today\n"
        )
        filtered = radar.filter_inbox_for_briefing(inbox_sample)
        for keep_token in (
            "Hayt progress update",
            "Mast Framework 1.0",
            "HybridMac new commit",
            "Direct-AIR shader lowering",
            "@nethergamerhd",
            "VIctory-SebMac testing",
            "AMD Redstone feature",
            "Tavern UI wrapper",
            "oak.radicle.garden",
            "winemsync synchronization",
        ):
            self.assertIn(keep_token, filtered, keep_token)
        for drop_token in ("pump.fun", "5 New Free GitHub Repos", "bagwork", "rutracker"):
            self.assertNotIn(drop_token, filtered, drop_token)
        self.assertIn("10/14 items retenidos (4 off-topic/memes", filtered)

    def test_v210_forgejo_idle_skip_errors_gtahub_mirror_order_and_soft_fail(self):
        since = radar.parse_iso("2026-12-27T06:00:00Z")
        now = radar.parse_iso("2026-12-27T12:00:00Z")

        # 1) Idle-skip: updated_at older than since - 10m makes only 1 call (skips /commits and /releases)
        with patch.object(radar, "fetch_json", return_value=(200, {"updated_at": "2026-12-26T00:00:00Z", "stars_count": 9}, {}, False)) as fetch:
            ok, lines, status, changed = radar.check_forgejo_repo(
                "codeberg.org", "RobinWithoutBatman/florida-driving-sim", "Codeberg", since, now, set()
            )
        self.assertEqual((ok, status, changed), (True, "OK", False))
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(fetch.call_args.kwargs["timeout"], 30)
        self.assertFalse(fetch.call_args.kwargs["soft_fail"])

        # 2) Real error detail surfaced (not opaque "commits HTTP 0") + lightweight commits query
        replies = [
            (200, {"updated_at": "2026-12-27T11:30:00Z"}, {}, False),
            (0, {"message": "TimeoutError: timed out"}, {}, False),
            (200, [], {}, False),
        ]
        with patch.object(radar, "fetch_json", side_effect=replies) as fetch:
            ok, lines, status, changed = radar.check_forgejo_repo(
                "codeberg.org", "RobinWithoutBatman/florida-driving-sim", "Codeberg", since, now, set()
            )
        self.assertFalse(ok)
        self.assertIn("TimeoutError: timed out", status)
        self.assertNotIn("HTTP 0", status)
        self.assertIn("stat=false&verification=false&files=false", fetch.call_args_list[1].args[0])

        # 3) KNOWN_404_MIRRORS probes github/{owner}--{repo} FIRST on git.gtahub.st
        with patch.object(
            radar,
            "fetch_json",
            side_effect=[(200, {"updated_at": "2026-12-20T00:00:00Z"}, {}, False)],
        ) as fetch:
            ok, m_lines, m_status = radar.check_gtahub("Marvisak/VIctory", since, now, set())
        self.assertTrue(ok)
        self.assertEqual(fetch.call_count, 1)
        self.assertTrue(fetch.call_args.args[0].endswith("/api/v1/repos/github/Marvisak--VIctory"))

        # 4) oceanport.site uses timeout=10, soft_fail=True and does NOT flip partial=True in main()
        self.write_masters()
        (self.data / "projects.json").write_text(json.dumps([
            {"repo": "RobinWithoutBatman/florida-driving-sim", "url": "https://codeberg.org/RobinWithoutBatman/florida-driving-sim",
             "score": 84.6, "milestone": "Playable", "track": "native", "verification": "Verified"}
        ]), encoding="utf-8")
        self.book.write_bytes(b"a" * 50)

        def fake_soft_and_429(url, *args, **kwargs):
            if "oceanport.site" in url:
                self.assertEqual(kwargs.get("timeout"), 10)
                self.assertTrue(kwargs.get("soft_fail"))
                return 0, {"message": "URLError: connection refused"}, {}, False
            if "codeberg.org/api/v1/repos/search" in url:
                return 429, {"message": "rate limited"}, {}, False
            if "codeberg.org/api/v1/repos/RobinWithoutBatman/florida-driving-sim" in url:
                return 200, {"updated_at": "2026-12-20T00:00:00Z", "stars_count": 42}, {}, False
            if "portwatch-vi.xyz" in url:
                return 200, {"updated": "2026-12-27", "builds": {}}, {}, False
            if "api.github.com/repos/github/dmca/commits" in url:
                return 200, [], {}, False
            if "api.github.com/search/" in url:
                return 200, {"items": []}, {}, False
            if "api.github.com/repos/" in url:
                return 200, [] if ("/issues" in url or "/commits" in url or "/forks" in url or "/branches" in url) else {"pushed_at": "2026-12-20T00:00:00Z"}, {}, False
            return 200, [], {}, False

        with patch.multiple(
            radar,
            EXTRA_MAC_WATCH=(),
            EXTRA_PS5_WATCH=(),
            ECOSYSTEM_TOOL_WATCH=(),
            EXTRA_MAC_BRANCH_WATCH=(),
            DYNAMIC_BRANCH_WATCH_REPOS=(),
            KNOWN_404_MIRRORS=[],
            UPSTREAM_WATCH_REPOS=[],
            CORE_MAC_FORK_PARENTS=(),
            UPSTREAM_FORK_HUNTER_PARENTS=(),
            RADICLE_DIRECT_WATCH=(),
            FORGEJO_DIRECT_WATCH=(("oceanport.site", "SpaYco/OceanDrive", "PC Upstream OceanDrive"),),
            get_token=lambda: None,
            fetch_json=fake_soft_and_429,
        ), patch.object(radar, "datetime", wraps=datetime) as clock, \
                patch.object(radar.subprocess, "run"), \
                patch.object(radar.sys, "argv", ["radar.py", "6", "--discover"]), \
                redirect_stderr(io.StringIO()):
            clock.now.return_value = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
            radar.main()
        report = (self.root / "briefing_ia.md").read_text(encoding="utf-8")
        self.assertIn("OK (1 soft-fail)", report)
        self.assertIn("oceanport.site/SpaYco/OceanDrive", report)
        self.assertIn("codeberg.org discover aborted on HTTP 429 (safe)", report)
        self.assertNotIn("Cobertura parcial", report)

        # 5) Codeberg discovery aborts on first HTTP 429 (never issues 2nd query)
        radar.reset_transport_state()
        notes = []
        with patch.object(radar, "fetch_json", return_value=(429, {"message": "too many requests"}, {}, False)) as fetch:
            res = radar.discover_codeberg_catalog(now, set(), since_dt=since, stats=notes)
        self.assertEqual(res, [])
        self.assertEqual(fetch.call_count, 1)
        self.assertTrue(any("429" in n for n in notes))

    def test_v210_transport_gzip_auth_safety_breaker_and_readme_cache(self):
        radar.reset_transport_state()

        class FakeResp:
            def __init__(self, body_bytes, headers, status=200):
                self._body = body_bytes
                self.headers = headers
                self.status = status

            def read(self):
                return self._body

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        # Gzip decode + clean-room stripping of GitHub Bearer token on non-api.github.com hosts
        captured_reqs = []

        def fake_urlopen(req, timeout=18):
            captured_reqs.append(req)
            gz = gzip.compress(b'{"ok": true}')
            return FakeResp(gz, {"Content-Encoding": "gzip", "ETag": '"e1"'})

        cache = {}
        with patch.object(radar.urllib.request, "urlopen", side_effect=fake_urlopen), \
                patch.object(radar.time, "sleep"):
            code, data, _, _ = radar.fetch_json(
                "https://git.gtahub.st/api/v1/repos/a/b",
                {"Authorization": "Bearer secret-gh-token", "User-Agent": "test"},
                cache=cache,
            )
        self.assertEqual((code, data), (200, {"ok": True}))
        sent_headers = {k.lower(): v for k, v in captured_reqs[0].header_items()}
        self.assertEqual(sent_headers.get("accept-encoding"), "gzip")
        self.assertNotIn("authorization", sent_headers)

        # check_github_notifications refuses non-api.github.com latest_comment_url
        gh_stats = {"ok": 0, "hits": 0, "errors": [], "known_or_gone": [], "rem": "?", "active_repos": set()}
        notif_item = {
            "id": "1",
            "reason": "mention",
            "updated_at": "2026-12-27T11:00:00Z",
            "repository": {"full_name": "org/repo"},
            "subject": {
                "type": "Issue",
                "title": "Hi",
                "url": "https://api.github.com/repos/org/repo/issues/1",
                "latest_comment_url": "https://evil.example.com/steal-token",
            },
        }
        with patch.object(radar, "fetch_json", return_value=(200, [notif_item], {}, False)) as fetch:
            radar.check_github_notifications(
                datetime(2026, 12, 27, 12, tzinfo=timezone.utc),
                {"Authorization": "Bearer gh"},
                gh_stats,
            )
        self.assertEqual(fetch.call_count, 1)

        # Circuit breaker trips after 2 consecutive transport errors without stalling on 3rd call
        radar.reset_transport_state()
        with patch.object(radar.urllib.request, "urlopen", side_effect=TimeoutError("timed out")) as mock_open, \
                patch.object(radar.time, "sleep"):
            c1, d1, _, _ = radar.fetch_json("https://down.forge.test/api/1", {}, use_cache=False, soft_fail=True)
            c2, d2, _, _ = radar.fetch_json("https://down.forge.test/api/2", {}, use_cache=False, soft_fail=True)
            c3, d3, _, _ = radar.fetch_json("https://down.forge.test/api/3", {}, use_cache=False, soft_fail=True)
        self.assertEqual((c1, c2, c3), (0, 0, 0))
        self.assertIn("TimeoutError: timed out", d1["message"])
        self.assertIn("circuit-breaker", d3["message"])
        self.assertEqual(mock_open.call_count, 2)

        # check_readme_delta preserves previous baseline when response has invalid base64/UTF-8
        r_url = "https://api.github.com/repos/org/Demo/readme"
        readme_cache = {r_url: {"etag": '"good-etag"', "data": {"lines": ["M4 Pro 25 FPS native"]}, "ts": 1.0}}
        with patch.object(
            radar,
            "fetch_json",
            return_value=(200, {"content": "!!!not-base64!!!"}, {"ETag": '"bad-etag"'}, False),
        ):
            res = radar.check_readme_delta("org/Demo", {}, readme_cache, gh_stats)
        self.assertEqual(res, [])
        self.assertEqual(readme_cache[r_url]["etag"], '"good-etag"')
        self.assertEqual(readme_cache[r_url]["data"]["lines"], ["M4 Pro 25 FPS native"])

        # save_cache drops ephemeral date-stamped /search/* URLs and keeps /readme + radicle_head
        radar.save_cache({
            r_url: readme_cache[r_url],
            "https://api.github.com/search/repositories?q=WinMac+pushed%3A%3E%3D2026-12-20": {"etag": '"s1"', "data": {}, "ts": 9999},
            "radicle:head:rad:zzTqBG2epgPMY3n6xDmGw1L9eERL": {"radicle_head": "abc1234", "ts": 50},
        })
        saved = json.loads((self.root / "cache.json").read_text(encoding="utf-8"))
        self.assertIn(r_url, saved)
        self.assertIn("radicle:head:rad:zzTqBG2epgPMY3n6xDmGw1L9eERL", saved)
        self.assertFalse(any("/search/" in k for k in saved))

    def test_v210_radicle_cache_delegates_and_passive_harvest(self):
        now = radar.parse_iso("2026-12-27T12:00:00Z")
        since = now - timedelta(hours=6)
        rid = "rad:zzTqBG2epgPMY3n6xDmGw1L9eERL"
        did = "did:key:z6MksExampleDelegateKey12345"
        meta_payload = {
            "rid": rid,
            "payloads": {
                "xyz.radicle.project": {
                    "data": {"name": "macbox-gdk", "defaultBranch": "main", "description": "Mac mirror"},
                    "meta": {"head": "aaaa1111bbbb2222"},
                }
            },
            "delegates": [{"id": did, "alias": "cnocnalog"}],
            "seeding": 4,
        }
        commit_ts = int((now - timedelta(hours=1)).timestamp())
        commits_payload = [{"id": "aaaa1111", "summary": "Metal shader update", "committer": {"time": commit_ts}}]
        cache = {}
        active = set()

        # 1st check: iris fails -> falls back to seed.radicle.garden, fetches /commits, stores head SHA
        with patch.object(
            radar,
            "fetch_json",
            side_effect=[
                (503, {"message": "down"}, {}, False),
                (200, meta_payload, {}, False),
                (200, commits_payload, {}, False),
            ],
        ) as fetch:
            ok, lines, status, changed, delegates = radar.check_radicle_repo(
                rid, "0xjohnnydev/macbox-gdk", "Mac Mirror", since, now, active, cache=cache
            )
        self.assertEqual((ok, status, changed), (True, "OK", True))
        self.assertEqual(delegates, [did])
        self.assertIn("seed.radicle.garden", fetch.call_args_list[1].args[0])
        self.assertIn("/commits?perPage=15", fetch.call_args_list[2].args[0])
        self.assertEqual(cache[f"radicle:head:{rid}"]["radicle_head"], "aaaa1111bbbb2222")

        # 2nd check with unchanged head: skips /commits completely (only 1 call!)
        with patch.object(radar, "fetch_json", return_value=(200, meta_payload, {}, False)) as fetch:
            ok, lines, status, changed, _ = radar.check_radicle_repo(
                rid, "0xjohnnydev/macbox-gdk", "Mac Mirror", since, now, set(), cache=cache
            )
        self.assertEqual((ok, changed), (True, False))
        self.assertEqual(fetch.call_count, 1)
        self.assertIn("cache SHA", "\n".join(lines))

        # Decoupled PortWatch community.json runs even when tracker.json fails and harvests rad:z... RIDs
        r1 = "rad:z3gqcJUoA1n9HaHKufZs5FCSGazv5"
        r2 = "rad:z42hL2jL4XNk6K8oHQaSWfMgCL7ji"
        r3 = "rad:z3trNP3EAF7c5q2K1x9M8vB4nJ6wP"
        r4 = "rad:z2pQ7mN9vK3xR8sT5wY1cL6hD4fG2"
        pw_harvest = set()

        def fake_pw_fetch(url, *args, **kwargs):
            if "tracker.json" in url:
                return 503, {"message": "frozen"}, {}, False
            if "community.json" in url:
                return 200, {
                    "updated": "2026-12-27T11:00:00Z",
                    "builds": {
                        "pengvin": {"name": "PengVIn", "repo": r1, "lab": {"score": 97.2, "testers": 200}, "fps": 30.0},
                        "macfork": {"name": "WinMac-Codeberg", "repo": "https://codeberg.org/dev/winmac", "lab": {"score": 88.0, "testers": 12}},
                    },
                }, {}, False
            return 404, {}, {}, False

        with patch.object(radar, "fetch_json", side_effect=fake_pw_fetch):
            pw_st, pw_lines, _, _, pw_leads = radar.fetch_portwatch({}, harvested_rids=pw_harvest)
        self.assertEqual(pw_st, "OK (Lab only)")
        self.assertIn(r1, pw_harvest)
        self.assertTrue(any("codeberg.org/dev/winmac" in ln for ln in pw_leads))

        # Delegate discovery + passive harvesting (probes at most 3 new RIDs, never calls /api/v1/repos list)
        inbox_rids = radar.harvest_radicle_rids([f"See {r1}, {r2}, {r3}, {r4} and tracked {rid}"], known_rids={rid})
        self.assertEqual(inbox_rids, [r1, r2, r3, r4])
        seen_host = {("radicle", rid.lower())}

        def fake_rad_disc(url, *args, **kwargs):
            self.assertFalse(url.rstrip("/").endswith("/api/v1/repos"))
            if "/api/v1/delegates/" in url:
                return 200, [{
                    "rid": "rad:zDelegateNewMacPort1234567890123",
                    "payloads": {"xyz.radicle.project": {"data": {"name": "vodka-macos-rad", "description": "macOS Metal port"}, "meta": {"head": "9999aaa"}}},
                }], {}, False
            return 200, {
                "rid": url.rsplit("/", 1)[-1],
                "payloads": {"xyz.radicle.project": {"data": {"name": "harvested-port", "description": "VI Mac mirror"}, "meta": {"head": "1111bbb"}}},
            }, {}, False

        with patch.object(radar, "fetch_json", side_effect=fake_rad_disc) as fetch:
            disc_out = radar.discover_radicle(now, seen_host, delegate_dids=[did], candidate_rids=inbox_rids, max_probe=3)
        joined = "\n".join(disc_out)
        self.assertIn("vodka-macos-rad", joined)
        self.assertIn(r1, joined)
        self.assertIn(r2, joined)
        self.assertIn(r3, joined)
        self.assertNotIn(r4, joined)
        # 1 delegate query + 3 harvested RID probes = 4 calls total
        self.assertEqual(fetch.call_count, 4)

    def test_v210_dmca_rollover_discover_window_queries_and_relevance(self):
        # 1) DMCA month-boundary rollover on 2027-01-02 queries BOTH 2027/01 and 2026/12 commits (never /contents/)
        now_jan = datetime(2027, 1, 2, 10, 0, tzinfo=timezone.utc)
        since_jan = now_jan - timedelta(hours=6)
        gh_stats = {"ok": 0, "hits": 0, "errors": [], "known_or_gone": [], "rem": "?", "active_repos": set()}
        dmca_commit = {
            "sha": "deadbeef123",
            "commit": {
                "committer": {"date": "2026-12-31T23:00:00Z"},
                "message": "2026-12-31-hybridmac-vodka-notice.md",
            },
        }

        def fake_dmca(url, *args, **kwargs):
            self.assertNotIn("/contents/", url)
            if "path=2026/12" in url:
                return 200, [dmca_commit], {}, False
            return 200, [], {}, False

        with patch.object(radar, "fetch_json", side_effect=fake_dmca) as fetch:
            dmca_lines = radar.check_dmca_takedowns(since_jan, now_jan, {}, {}, gh_stats)
        called_urls = [c.args[0] for c in fetch.call_args_list]
        self.assertTrue(any("path=2027/01" in u and "per_page=100" in u for u in called_urls))
        self.assertTrue(any("path=2026/12" in u and "per_page=100" in u for u in called_urls))
        self.assertTrue(any("deadbee" in ln for ln in dmca_lines))
        for term in ("vodka", "winmac", "baremetal", "strongmetal", "larp", "mandy", "anyps5", "florida-driving", "hybridmac"):
            self.assertIsNotNone(radar.DMCA_RE.search(f"2026-12-31-{term}.md"), term)

        # 2) Query operator/length bounds (<=4 boolean operators, <200 chars) + 7-day discover_since window
        now = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
        since_6h = now - timedelta(hours=6)
        queries = radar.build_discover_queries(now - timedelta(days=7))
        self.assertGreaterEqual(len(queries), 7)
        for label, q in queries:
            ops = re.findall(r"\b(?:OR|AND|NOT)\b", q)
            self.assertLessEqual(len(ops), 4, f"{label}: {q}")
            self.assertLess(len(q), 200, f"{label}: {q}")

        # discover_repos widens a 6h window to 7 days (2026-12-20)
        seen_urls = []
        with patch.object(radar, "fetch_json", side_effect=lambda u, *a, **k: (seen_urls.append(u) or (200, {"items": []}, {}, False))), \
                patch.multiple(radar, CORE_MAC_FORK_PARENTS=(), UPSTREAM_FORK_HUNTER_PARENTS=()):
            radar.discover_repos(since_6h, now, {}, {}, set())
        repo_search_urls = [u for u in seen_urls if "/search/repositories" in u]
        self.assertTrue(repo_search_urls)
        self.assertTrue(all("2026-12-20" in urllib.parse.unquote(u) for u in repo_search_urls))

        # check_mac_forks skips forks_count==0 parents and enforces since_dt on UPSTREAM_FORK_HUNTER_PARENTS
        fork_cache = {
            "https://api.github.com/repos/zero/parent": {"etag": '"z"', "data": {"forks_count": 0}, "ts": 1},
        }
        stale_fork = {
            "full_name": "old/AnyPS5-macOS",
            "created_at": "2026-11-01T00:00:00Z",
            "pushed_at": "2026-11-10T00:00:00Z",
            "stargazers_count": 5,
            "description": "macOS ARM64 port",
        }
        fresh_fork = {
            "full_name": "new/AnyPS5-macOS",
            "created_at": "2026-12-20T00:00:00Z",
            "pushed_at": "2026-12-25T00:00:00Z",
            "stargazers_count": 3,
            "description": "macOS ARM64 port",
        }
        with patch.multiple(radar, CORE_MAC_FORK_PARENTS=("zero/parent",), UPSTREAM_FORK_HUNTER_PARENTS=("boykopovar/AnyPS5",)), \
                patch.object(radar, "fetch_json", return_value=(200, [stale_fork, fresh_fork], {}, False)) as fetch:
            fork_out = radar.check_mac_forks(now - timedelta(days=7), now, {}, fork_cache, set())
        self.assertEqual(fetch.call_count, 1)
        self.assertIn("new/AnyPS5-macOS", "\n".join(fork_out))
        self.assertNotIn("old/AnyPS5-macOS", "\n".join(fork_out))

        # 3) RE_DISCOVER_RELEVANT parity for all modern terms + ambiguous noise guard
        for term in (
            "BareMetalVI", "ScarlettMac", "BetterXen", "KytyPS5", "PPSA38500",
            "libmetalirconverter", "CrossArchitecture", "ARM64EC", "FEXCore",
            "MTL4", "D3DM_MTL4", "Metal 4", "Florida Driving Sim", "florida-driving-sim",
            "HybridMac", "Silica", "VIctory-SebMac", "Mangrove", "MastFramework",
            "Mullion", "vodka-macos", "OceanDrive", "Kerosene", "vicehook",
        ):
            self.assertIsNotNone(radar.RE_DISCOVER_RELEVANT.search(term), term)

        self.assertFalse(radar._passes_discover_relevance("botany/mangrove-mapper", "Satellite mangrove trees"))
        self.assertFalse(radar._passes_discover_relevance("bar/vodka-recipes", "Cocktail database"))
        self.assertFalse(radar._passes_discover_relevance("web/silica-db", "Rust key-value store"))
        self.assertTrue(radar._passes_discover_relevance("RobinWithoutBatman/florida-driving-sim", "Native ARM64 Mac port"))
        self.assertTrue(radar._passes_discover_relevance("TheHandsomeShr3k/HybridMac", "Hybrid Wine + Metal"))

        # 4) Cross-forge (host, slug) dedup + doesleonidaboot .git normalization & GitLab 3-search window filter
        seen_cf = {("codeberg.org", "dev/demo")}
        dl_payload = [
            {"url": "https://github.com/dev/demo.git", "notes": "Apple Silicon M4 Metal port"},
            {"url": "https://codefloe.com/dev/vodka-macos.git", "notes": "macOS Metal port"},
        ]
        gl_payload = [
            {"path_with_namespace": "macdev/winmac-metal", "last_activity_at": "2026-12-25T10:00:00Z", "star_count": 4, "description": "Apple Silicon WinMac port"},
            {"path_with_namespace": "stale/winmac-old", "last_activity_at": "2026-11-01T10:00:00Z", "star_count": 9, "description": "Old Apple Silicon WinMac port"},
            {"path_with_namespace": "random/leonida-blog", "last_activity_at": "2026-12-26T10:00:00Z", "star_count": 1, "description": "Personal travel notes"},
        ]

        def fake_idx_fetch(url, *args, **kwargs):
            if "doesleonidaboot" in url:
                return 200, dl_payload, {}, False
            if "gitlab.com/api/v4/projects?" in url:
                return 200, gl_payload, {}, False
            return 200, [], {}, False

        with patch.object(radar, "fetch_json", side_effect=fake_idx_fetch) as idx_fetch:
            idx_out = radar.discover_gitlab_and_indexes(now - timedelta(days=7), now, {}, {}, seen_cf)
        idx_txt = "\n".join(idx_out)
        self.assertIn("`dev/demo`", idx_txt)
        self.assertIn("`codefloe.com/dev/vodka-macos`", idx_txt)
        self.assertNotIn(".git`", idx_txt)
        self.assertIn("`gitlab:macdev/winmac-metal`", idx_txt)
        self.assertNotIn("stale/winmac-old", idx_txt)
        self.assertNotIn("random/leonida-blog", idx_txt)
        gl_urls = [c.args[0] for c in idx_fetch.call_args_list if "gitlab.com/api/v4/projects?" in c.args[0]]
        self.assertEqual(len(gl_urls), 3)
        for term in ("leonida", "macbox-gdk", "winmac"):
            self.assertTrue(any(f"search={term}" in u for u in gl_urls), term)


class InboxTests(unittest.TestCase):
    def test_merge_whole_records_and_recount_sections(self):
        title = inbox.CAPTURE_TITLE + "\n- **Capturado (UTC):** today · **Items:** 2\n\n"
        old = title + """## X (1)
- **Old** https://twitter.com/demo/status/7?s=20
  > Shared quote
  - *Top comment:* one
## Reddit (1)
- **Thread** https://www.reddit.com/r/demo/comments/test/
  - *Dev signal comment:* two
"""
        new = title + """## Reddit (2)
- **Renamed** https://reddit.com/r/demo/comments/test?utm_source=share
  > orphan
- **New** https://reddit.com/r/demo/comments/test/next
  > Shared quote
  - *Top comment:* one
## X (1)
- **Duplicate** https://x.com/demo/status/7
  > another orphan
"""
        result = inbox.merge_captures(old, new)
        self.assertIn("**Items:** 3", result)
        self.assertEqual(result.count("## Reddit (2)"), 1)
        self.assertEqual(result.count("## X (1)"), 1)
        self.assertEqual(result.count("  > Shared quote\n  - *Top comment:* one"), 2)
        self.assertIn("  - *Dev signal comment:* two", result)
        self.assertNotIn("orphan", result)
        self.assertEqual(inbox.merge_captures(result, new), result)
        self.assertEqual(inbox.merge_captures(result, title), result)

    def test_merge_strips_old_italic_cleared_header_note(self):
        old = inbox.CAPTURE_TITLE + "\n\n*(Inbox cleared after 2026-12-24 AM daily radar.)*\n"
        incoming = (
            inbox.CAPTURE_TITLE + "\n- **Capturado (UTC):** 2026-12-24 · **Items:** 1\n\n"
            "## X (1)\n- **Fresh** https://x.com/demo/status/99\n"
        )
        merged = inbox.merge_captures(old, incoming)
        self.assertIn("**Items:** 1", merged)
        self.assertNotIn("Inbox cleared", merged)
        self.assertNotIn("*(", merged)

    def test_url_fallback_compares_full_blocks(self):
        block = "- **Local**\n  > Same title\n  - *Top comment:* "
        clip = "## Notes (2)\n" + block + "A\n" + block + "B\n"
        merged = inbox.merge_captures(clip, clip)
        self.assertEqual(merged, clip)
        base = "https://github.com/org/demo/issues/1#issuecomment-"
        self.assertNotEqual(inbox.record_key([base + "1"]), inbox.record_key([base + "2"]))

    def test_remote_prose_is_cleaned_before_writing(self):
        text = "M3 20 FPS " + chr(0x2014) + " see +" + "0x1234 " + "https://youtu" + ".be/test"
        cleaned = clean_radar_text(text)
        self.assertIn("M3 20 FPS", cleaned)
        self.assertNotIn(chr(0x2014), cleaned)
        self.assertNotIn("1234", cleaned)
        self.assertNotIn("https:", cleaned)


class Wave4ContractTests(unittest.TestCase):
    def test_pin_css_keeps_valid_calc_and_headroom(self):
        css = (ROOT / "docs/style.css").read_text(encoding="utf-8")
        tip = re.search(r"\.pin-tip\{position:absolute;([^}]+)\}", css)[1]
        self.assertIn("top:auto", tip)
        # Without spaces, calc(100%+6px) is invalid and the tip falls onto the avatar.
        self.assertIn("bottom:calc(100% + 6px)", tip)
        self.assertIn("calc(100% + 6px)", build.minify_css(".pin-tip { bottom: calc(100% + 6px); }"))
        offsets = re.findall(r"\.bar-pin\{(?:position:absolute;)?top:(\d+)px", css)
        self.assertEqual([int(n) for n in offsets], [32, 28])
        self.assertGreaterEqual(publish.contrast_ratio("#ffffff", "#1b1b28"), 4.5)

    def test_ci_compiles_runs_tests_and_checks_untracked_outputs(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        for command in ("python3 -m py_compile scripts/*.py tests/*.py",
                        "python3 -m unittest discover -s tests -v",
                        "git status --porcelain -- docs README.md",
                        "python3 scripts/publish.py --check"):
            self.assertIn(command, workflow)

    def test_publisher_allows_wave_artifacts_and_rejects_private_files(self):
        paths = ["docs/playbook/catalog/patterns.md", "docs/progress.json", "docs/data-tests-en.js",
                 "docs/playbook.css", "docs/bench.css", "tests/test_wave4_ops_radar.py",
                 ".github/workflows/ci.yml", "scripts/inbox.py", "scripts/clean_room.py"]
        self.assertEqual(publish.find_staging_violations(paths), [])
        for rel in paths:
            self.assertTrue(publish.is_allowed_tracked_path(rel), rel)
            self.assertIn(rel.split("/")[0], publish.TRACKED_PATHS)
            self.assertTrue((ROOT / rel).is_file(), rel)
        private = ["ops/engineering_log.md", "data/private_watch.json", "briefing_ia.md", "scripts/test.command"]
        self.assertEqual(len(publish.find_staging_violations(private)), len(private))

    def test_ops_budgets_are_utf8_bytes(self):
        budgets = dict(publish.OPS_BYTE_BUDGETS)
        self.assertEqual(budgets, {"ops/WORKFLOW.md": 8192, "ops/MEMORY.md": 8192,
                                   "ops/engineering_log.md": 10240, "ops/inbox.md": 16384})
        with tempfile.TemporaryDirectory() as folder, patch.object(publish, "ROOT", Path(folder)):
            path = Path(folder) / "ops/engineering_log.md"
            path.parent.mkdir()
            path.write_text("é" * 5120, encoding="utf-8")
            with patch("builtins.print") as warn:
                publish.warn_ops_sizes()
                warn.assert_not_called()
                with path.open("ab") as f:
                    f.write(b"x")
                publish.warn_ops_sizes()
                warn.assert_called_once()
                self.assertIn("10241 B", warn.call_args.args[0])

    def test_bench_fps_parser_rejects_bogus_avg_and_derives_from_frame_ms(self):
        html = (ROOT / "docs/bench/index.html").read_text(encoding="utf-8")
        scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)
        bench_js = max(scripts, key=len)
        self.assertIn("avg_fps|median_fps|fps_avg|fps_median|fps", bench_js)
        self.assertIn("1000 / frameMs", bench_js)
        jsc = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc")
        if not jsc.is_file():
            return
        harness = (
            "const els = {};\n"
            "function mk(id){ if(!els[id]) els[id]={id,value:'',href:'',innerHTML:'',textContent:'',style:{},classList:{remove(){},add(){}},setAttribute(){},removeAttribute(){},scrollIntoView(){},click(){},focus(){},addEventListener(e,fn){this['on_'+e]=fn;}}; return els[id]; }\n"
            "['bn-input','bn-chip','bn-ram','bn-port','bn-profile','bn-scene','bn-fg','bn-commit','bn-status','bn-results','bn-card-fps','bn-card-bottleneck','bn-card-fixes','bn-summary-pre','bn-issue-link','bn-copy-sum','bn-copy-specs','bn-drop','bn-file','bn-run','bn-clear'].forEach(mk);\n"
            "['bn-chip','bn-ram','bn-port','bn-profile','bn-fg'].forEach(id => els[id].value = 'auto');\n"
            "els['bn-scene'].value = 'Open-world driving';\n"
            "const document = { getElementById: mk, querySelectorAll: () => [] };\n"
            "const window = { location: { origin: 'https://metalwatch-vi.github.io', pathname: '/bench/' } };\n"
            "const navigator = { clipboard: { writeText: () => Promise.resolve() } };\n"
            "function localHref(p) { return p; }\n"
            "class URLSearchParams { constructor(o) { this.m = {}; if (o) Object.keys(o).forEach(k => this.m[k] = String(o[k])); } set(k, v) { this.m[k] = String(v); } toString() { return Object.keys(this.m).map(k => encodeURIComponent(k) + '=' + encodeURIComponent(this.m[k])).join('&'); } }\n"
            + bench_js + "\n"
            "els['bn-input'].value = 'Apple M4 Pro 24 GB\\nstat counter avg=37316.5\\nmetal frame summary: frame_ms=53.8 gpu_ms=43.65\\n';\n"
            "els['bn-run'].on_click();\n"
            "print(els['bn-card-fps'].innerHTML);\n"
        )
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tmp:
            tmp.write(harness)
            tmp_path = Path(tmp.name)
        try:
            proc = subprocess.run([str(jsc), str(tmp_path)], capture_output=True, text=True, check=True)
        finally:
            tmp_path.unlink(missing_ok=True)
        self.assertIn(">18.6<", proc.stdout)
        self.assertNotIn("37316.5", proc.stdout)

    @staticmethod
    def _parse_issue_form_fields(yml_text):
        fields = {}
        cur_id = None
        in_opts = False
        for line in yml_text.splitlines():
            m_id = re.match(r"^\s+id:\s*(\S+)\s*$", line)
            if m_id:
                cur_id = m_id.group(1)
                fields[cur_id] = []
                in_opts = False
                continue
            if cur_id is not None:
                if re.match(r"^\s+options:\s*$", line):
                    in_opts = True
                    continue
                if in_opts:
                    m_opt = re.match(r'^\s+-\s+"(.*)"\s*$', line)
                    if m_opt:
                        fields[cur_id].append(m_opt.group(1))
                    elif re.match(r"^\s+\w+:", line) or line.startswith("  - "):
                        in_opts = False
        return fields

    def test_readme_uses_live_mw_score_leaders_excludes_archived_and_stays_concise(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertLess(len(readme.encode("utf-8")), 11264)
        self.assertNotIn("\u2014", readme)
        for token in ("MW-Score v2.1", "Grade S Excellence Gate", "Rush Hour", "VIrage"):
            self.assertIn(token, readme, token)
        self.assertNotIn("v2.1 Preview", readme)

        meta = build.load_json("meta.json")
        projects = build.load_json("projects.json")
        mac_tests = build.load_json("mac_tests.json")
        as_of = str(meta.get("last_updated_utc") or "")[:10]
        mw_by_id = {
            p["id"]: build.compute_mw_score_v21(p, mac_tests, as_of_day=as_of)
            for p in projects
            if not p.get("archived")
        }
        for leader_id in ("hybridmac", "florida-driving-sim", "winmac-sahib453", "hayt", "baremetalvi"):
            score_str = f"**{mw_by_id[leader_id]['score']:.1f}**"
            self.assertIn(score_str, readme, leader_id)
        for expected_score in ("87.7", "87.5", "84.9", "84.8", "69.4"):
            self.assertIn(expected_score, readme)

        top_section = readme.split("## Live Top Active Ports", 1)[1].split("## Apple Silicon Reality Check", 1)[0]
        for p in projects:
            if p.get("archived"):
                self.assertNotIn(f"#proj-{p['id']})", top_section, p["id"])
                self.assertNotIn(f"**{p['name']}**", top_section, p["id"])

    def test_issue_templates_and_bench_prefill_options_match_verbatim(self):
        tpl_dir = ROOT / ".github/ISSUE_TEMPLATE"
        for fname in ("benchmark_report.yml", "dev_correction.yml", "private_fork.yml"):
            txt = (tpl_dir / fname).read_text(encoding="utf-8")
            self.assertNotIn("\u2014", txt, fname)

        bench_yml = (tpl_dir / "benchmark_report.yml").read_text(encoding="utf-8")
        fields = self._parse_issue_form_fields(bench_yml)
        for required_id in (
            "project", "source_url", "build_type", "hardware", "track", "profile",
            "scene", "ray_tracing", "fg_mode", "metrics", "stability", "visuals",
            "notes", "compliance",
        ):
            self.assertIn(required_id, fields, required_id)
        self.assertTrue(fields["track"][0].startswith("Hybrid - Wine"))

        bench_html = (ROOT / "docs/bench/index.html").read_text(encoding="utf-8")
        bench_js = max(re.findall(r"<script[^>]*>(.*?)</script>", bench_html, re.S), key=len)

        def js_const_values(const_name):
            m = re.search(rf"const {const_name} = \{{(.*?)\}};", bench_js, re.S)
            self.assertIsNotNone(m, const_name)
            return re.findall(r':\s*"([^"]+)"', m.group(1))

        for const_name, yml_id in (
            ("TRACK_OPTIONS", "track"),
            ("RT_OPTIONS", "ray_tracing"),
            ("BUILD_TYPE_OPTIONS", "build_type"),
            ("FG_MODE_OPTIONS", "fg_mode"),
            ("PROFILE_OPTIONS", "profile"),
            ("SCENE_OPTIONS", "scene"),
        ):
            emitted = js_const_values(const_name)
            self.assertEqual(set(emitted), set(fields[yml_id]), f"{const_name} vs {yml_id}")
            for opt in emitted:
                self.assertIn(opt, fields[yml_id], f"{const_name}: {opt}")

        # Verify /bench/ HTML <select> options match benchmark_report.yml verbatim too
        import html as _html
        for sel_id, yml_id in (("bn-profile", "profile"), ("bn-scene", "scene")):
            m_sel = re.search(rf'<select id="{sel_id}"[^>]*>(.*?)</select>', bench_html, re.S)
            self.assertIsNotNone(m_sel, sel_id)
            opts = [_html.unescape(v) for v in re.findall(r'<option value="([^"]+)"', m_sel.group(1)) if v != "auto"]
            self.assertEqual(opts, fields[yml_id], f"{sel_id} HTML options mismatch {yml_id}")

        # Bug 3/4 UI contracts & collapsible developer spec card on /bench/
        self.assertNotIn("displayedFps / 2", bench_js)
        self.assertNotIn("Submit Verified Benchmark on GitHub", bench_html)
        self.assertIn("Submit Benchmark for Review on GitHub", bench_html)
        self.assertIn("Reference runs for same chip/RAM (check scene, RT &amp; preset parity)", bench_js)
        self.assertIn('id="dev-bench-spec"', bench_html)
        self.assertIn("PORT DEVELOPER SPEC · MW-SCORE v2.1 &amp; v2.2 TELEMETRY SPEC", bench_html)
        self.assertIn("For Port Developers: Standard Benchmark (Rush Hour / VIrage) &amp; 2-Click Submit Spec", bench_html)
        spec = bench_html.split('id="dev-bench-spec"', 1)[1].split("</details>", 1)[0]
        spec_plain = _html.unescape(spec)
        self.assertIn("Pre-Test Checklist (Fair Hardware Baselines)", spec_plain)
        self.assertIn("Gold Standard Preset (Rush Hour ~150s, FG=0, 720p->1080p Series S)", spec_plain)
        self.assertIn("Frozen 9-Field MW_BENCH_V22 1-Line JSON Contract", spec_plain)
        self.assertIn('"world_density":"full"', spec_plain)
        self.assertIn('"power":"ac"', spec_plain)
        self.assertEqual(spec.count("<li>"), 8)
        self.assertIn("16 GB MACS", bench_yml)
        self.assertIn("AC power vs Battery", bench_yml)
        self.assertIn("World: Full / 100% density", bench_yml)
        for port in ("Hayt", "Silica"):
            self.assertNotIn(port, fields["track"][0])
            self.assertTrue(any("Zero-Wine / Native Metal" in item and port in item for item in fields["track"]))

    def test_bench_parser_fds_hybridmac_winmac_and_issue52_under_jsc(self):
        jsc = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc")
        if not jsc.is_file():
            self.skipTest("macOS jsc binary unavailable")

        bench_yml = (ROOT / ".github/ISSUE_TEMPLATE/benchmark_report.yml").read_text(encoding="utf-8")
        fields = self._parse_issue_form_fields(bench_yml)
        bench_html = (ROOT / "docs/bench/index.html").read_text(encoding="utf-8")
        bench_js = max(re.findall(r"<script[^>]*>(.*?)</script>", bench_html, re.S), key=len)

        samples = {
            "issue52_raw": "Apple M4 Pro 24 GB\n37316.5 FPS\nFrame 53.8 ms / GPU 43.65 ms\n",
            "issue52_contradict": "Apple M4 Pro 24 GB\nnative_fps=120.0\nFrame 53.8 ms / GPU 43.65 ms\n",
            "fds": (
                "Florida Driving Sim v0.10.6\n"
                "Model: Mac17,2 | Chip: Apple M5 | GPU: 10c | RAM: 16 GB | macOS: 27.3.1\n"
                "Runtime: Native ARM64 (CrossArchitecture)\n"
                "Profile: Xbox Series S | RT: HW RT Full | FG: OFF\n"
                "19.4 native FPS med | Frame 51.6 ms / GPU 43.1 ms\n"
                "Duration: 6m 05s | Peak RAM: 11.3 GB | GPU errors: 0\n"
            ),
            "hybridmac": (
                "HybridMac benchmark log (commit 9921af4b5955)\n"
                "Model: Mac15,14 | Chip: Apple M3 Ultra | GPU: 60c | RAM: 96 GB | macOS: 27.3.1\n"
                "profile: Xbox Series X | res: 1920x1080 | RT: HW RT Full | fg=OFF\n"
                "duration=4m native_fps=29.8 median_fps=30.01 p10=29.0 frame_ms=33.3 gpu_ms=28.5\n"
                "peak_ram_gib=16.4 gpu_errors=0\n"
            ),
            "winmac": (
                "[WinMac score-bench.sh] commit=60f9694\n"
                "Model: Mac17,9 | Chip: Apple M5 Pro | GPU: 20c | RAM: 48 GB | macOS: 27.2.1\n"
                "profile: Xbox Series S | res: 1280x720->1920x1080 | RT: HW RT Full | fg=OFF\n"
                "duration=45m n=540 min=28.1 p5=29.4 p10=30.2 med=33.9 mean=32.9 gpu_ms=27.8 frame_ms=29.5\n"
                "memory: peak_ram_gib=14.1 | swap_mb=0 | gpu_errors=0\n"
            ),
            "vodka": (
                "vodka-macos commit=05f2b82 | CrossArch | D3DM_MTL4=1\n"
                "Chip: Apple M5 Max | GPU: 40c | RAM: 64 GB | macOS: 27.3.1\n"
                "Profile: Xbox Series X | 1920x1080 | HW RT\n"
                "Real FPS, median: 30.0 | Avg FPS: 29.89 | frame_ms=33.4 gpu_ms=29.1 | duration=150s | gpu_errors=0\n"
            ),
        }
        harness = (
            "const els = {};\n"
            "function mk(id){ if(!els[id]) els[id]={id,value:'',href:'',innerHTML:'',textContent:'',style:{},classList:{remove(){},add(){}},setAttribute(){},removeAttribute(){},scrollIntoView(){},click(){},focus(){},addEventListener(e,fn){this['on_'+e]=fn;}}; return els[id]; }\n"
            "['bn-input','bn-chip','bn-ram','bn-port','bn-profile','bn-scene','bn-fg','bn-commit','bn-status','bn-results','bn-card-fps','bn-card-bottleneck','bn-card-fixes','bn-summary-pre','bn-issue-link','bn-copy-sum','bn-copy-specs','bn-drop','bn-file','bn-run','bn-clear'].forEach(mk);\n"
            "els['bn-scene'].value = 'Open World - Free Roam / Driving / City / Highway (heaviest)';\n"
            "const document = { getElementById: mk, querySelectorAll: () => [] };\n"
            "const window = { location: { origin: 'https://metalwatch-vi.github.io', pathname: '/bench/' } };\n"
            "const navigator = { clipboard: { writeText: () => Promise.resolve() } };\n"
            "function localHref(p) { return p; }\n"
            "class URLSearchParams { constructor(o) { this.m = {}; if (o) Object.keys(o).forEach(k => this.m[k] = String(o[k])); } set(k, v) { this.m[k] = String(v); } toString() { return Object.keys(this.m).map(k => encodeURIComponent(k) + '=' + encodeURIComponent(this.m[k])).join('&'); } }\n"
            + bench_js
            + "\nconst SAMPLES = " + json.dumps(samples) + ";\n"
            "const out = {};\n"
            "for (const [k, log] of Object.entries(SAMPLES)) {\n"
            "  ['bn-chip','bn-ram','bn-port','bn-profile','bn-fg'].forEach(id => els[id].value = 'auto');\n"
            "  els['bn-commit'].value = '';\n"
            "  els['bn-input'].value = log;\n"
            "  els['bn-run'].on_click();\n"
            "  out[k] = { card: els['bn-card-fps'].innerHTML, href: els['bn-issue-link'].href };\n"
            "}\n"
            "print(JSON.stringify(out));\n"
        )
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tmp:
            tmp.write(harness)
            tmp_path = Path(tmp.name)
        try:
            proc = subprocess.run([str(jsc), str(tmp_path)], capture_output=True, text=True, check=True)
        finally:
            tmp_path.unlink(missing_ok=True)
        parsed = json.loads(proc.stdout)

        for key in ("issue52_raw", "issue52_contradict"):
            self.assertIn(">18.6<", parsed[key]["card"], key)
            self.assertNotIn("37316.5", parsed[key]["card"], key)
            self.assertIn("Sanity Guard Applied", parsed[key]["card"], key)

        for key, res in parsed.items():
            q = dict(urllib.parse.parse_qsl(res["href"].split("?", 1)[1]))
            for yml_id in ("track", "ray_tracing", "fg_mode", "build_type", "profile", "scene"):
                self.assertIn(q[yml_id], fields[yml_id], f"{key}.{yml_id}={q[yml_id]!r}")

        fds_q = dict(urllib.parse.parse_qsl(parsed["fds"]["href"].split("?", 1)[1]))
        self.assertEqual(fds_q["project"], "Florida Driving Sim")
        self.assertEqual(fds_q["track"], fields["track"][0])
        self.assertEqual(fds_q["ray_tracing"], fields["ray_tracing"][1])
        self.assertIn(">19.4<", parsed["fds"]["card"])
        self.assertIn("11.3 GB peak RAM", fds_q["stability"])
        self.assertIn("0 GPU errors", fds_q["stability"])

        hm_q = dict(urllib.parse.parse_qsl(parsed["hybridmac"]["href"].split("?", 1)[1]))
        self.assertEqual(hm_q["project"], "HybridMac (TheHandsomeShr3k)")
        self.assertEqual(hm_q["track"], fields["track"][0])
        self.assertIn("29.8 avg / 30.0 median", hm_q["metrics"])
        self.assertIn("4m", hm_q["stability"])
        self.assertIn("16.4 GB peak RAM", hm_q["stability"])

        wm_q = dict(urllib.parse.parse_qsl(parsed["winmac"]["href"].split("?", 1)[1]))
        self.assertEqual(wm_q["project"], "WinMac (sahib453)")
        self.assertEqual(wm_q["track"], fields["track"][0])
        self.assertIn("32.9 avg / 33.9 median", wm_q["metrics"])

        vk_q = dict(urllib.parse.parse_qsl(parsed["vodka"]["href"].split("?", 1)[1]))
        self.assertEqual(vk_q["project"], "vodka-macos (mathiash98)")
        self.assertEqual(vk_q["track"], fields["track"][3])
        self.assertIn("29.9 avg / 30.0 median", vk_q["metrics"])

    def test_bench_v21_bugfixes_unknown_profile_scene_and_no_fg_division_under_jsc(self):
        jsc = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc")
        if not jsc.is_file():
            self.skipTest("macOS jsc binary unavailable")

        bench_yml = (ROOT / ".github/ISSUE_TEMPLATE/benchmark_report.yml").read_text(encoding="utf-8")
        fields = self._parse_issue_form_fields(bench_yml)
        bench_html = (ROOT / "docs/bench/index.html").read_text(encoding="utf-8")
        bench_js = max(re.findall(r"<script[^>]*>(.*?)</script>", bench_html, re.S), key=len)

        cases = [
            ("unknown_prof_scene", "auto", "Apple M4 Pro 24 GB\n24.0 native FPS\nframe_ms=41.7\n"),
            ("rush_hour", "auto", "Apple M5 Max 64 GB\nXbox Series X\nRush Hour benchmark 150s\n30.0 native FPS\n"),
            ("virage", "auto", "Apple M4 Max 64 GB\nXbox Series X\n6-zone VIrage Reference\n39.05 med / 37.53 avg native FPS\n"),
            ("fg_on_auto_no_ms", "auto", "Apple M4 Pro 24 GB\nFG_HUD=ON\n60 FPS\n"),
            ("fg_on_manual_no_ms", "on", "Apple M4 Pro 24 GB\n60 FPS\n"),
            ("fg_on_with_frame_ms", "on", "Apple M4 Pro 24 GB\n60 FPS\nframe_ms=40.0\n"),
            ("structured", "auto", "Apple M1 16 GB\nfps_avg=85 p10=80\nMetalFX FG ON\nMW_BENCH_V22 " + json.dumps({
                "project": "Hayt", "hardware": {"chip": "M5 Pro", "gpu_cores": 20, "ram_gb": 48},
                "fps_avg": 29.8, "fps_median": 30, "low1": 21.3, "p10": 28.5, "fg": 0,
                "res_in": "1280x720", "res_out": "1920x1080", "rt": "Indoors", "duration_s": 150,
                "extended": {"peak_ram_gb": 15.1, "swap_mb": 0, "gpu_err": 0, "audio_drop": 2,
                             "prewarm_s": 45, "frames_gt100ms": 0},
                "unknown": "private text",
            })),
            ("structured_fg", "auto", "MW_BENCH_V22 " + json.dumps({
                "chip": "M4 Max", "ram_gb": 64, "project": "Silica", "fg": True, "fps_avg": 28,
                "rt": "Reduced switches", "p10": 23, "gpu_err": 1, "audio_drop": 0,
            })),
            ("broken", "auto", "MW_BENCH_V22 {bad\nViceMac\nApple M4 Max 64 GB\n25 native FPS\np10=22"),
            ("hayt_amd", "auto", "Hayt AMD Redstone FG ON\n30 rendered FPS\np10 28, 1% low 21"),
            ("hayt_mfx", "auto", "Hayt MetalFX FG ON\n29.2 native FPS\n"),
            ("hayt_display", "auto", "Hayt AMD Redstone FG ON\n60 FPS\n"),
            ("structured_v22_9field", "auto", "MW_BENCH_V22 " + json.dumps({
                "project": "HybridMac", "hardware": {"chip": "M5 Pro", "gpu_cores": 20, "ram_gb": 48},
                "fps_avg": 29.8, "fps_median": 30.0, "low1": 21.3, "res_in": "1280x720", "rt": "Full",
                "duration_s": 150, "fg": 0, "world_density": "full",
                "extended": {"res_out": "1920x1080", "power": "ac", "p10": 28.5, "frames_gt100ms": 0,
                             "peak_ram_gb": 15.1, "swap_mb": 0, "gpu_err": 0, "audio_drop": 0, "prewarm_s": 45},
            })),
            ("structured_v22_bat_light", "auto", "MW_BENCH_V22 " + json.dumps({
                "project": "Florida Driving Sim", "hardware": {"chip": "M4", "gpu_cores": 10, "ram_gb": 16},
                "fps_avg": 15.2, "fps_median": 15.5, "low1": 10.1, "res_in": "1280x720", "rt": "Full",
                "duration_s": 180, "fg": 0, "world_density": "light",
                "extended": {"res_out": "1920x1080", "power": "battery", "gpu_err": 0},
            })),
            ("structured_display", "auto", 'MW_BENCH_V22 {"fg":1,"fps":60}\n'),
        ]
        harness = (
            "const els = {};\n"
            "function mk(id){ if(!els[id]) els[id]={id,value:'',href:'',innerHTML:'',textContent:'',attrs:{},style:{},classList:{remove(){},add(){}},setAttribute(k,v){this.attrs[k]=String(v);},removeAttribute(k){delete this.attrs[k];},scrollIntoView(){},click(){},focus(){},addEventListener(e,fn){this['on_'+e]=fn;}}; return els[id]; }\n"
            "['bn-input','bn-chip','bn-ram','bn-port','bn-profile','bn-scene','bn-fg','bn-commit','bn-status','bn-results','bn-card-fps','bn-card-bottleneck','bn-card-fixes','bn-summary-pre','bn-issue-link','bn-copy-sum','bn-copy-specs','bn-drop','bn-file','bn-run','bn-clear'].forEach(mk);\n"
            "const document = { getElementById: mk, querySelectorAll: () => [] };\n"
            "const window = { location: { origin: 'https://metalwatch-vi.github.io', pathname: '/bench/' } };\n"
            "const navigator = { clipboard: { writeText: () => Promise.resolve() } };\n"
            "function localHref(p) { return p; }\n"
            "class URLSearchParams { constructor(o) { this.m = {}; if (o) Object.keys(o).forEach(k => this.m[k] = String(o[k])); } set(k, v) { this.m[k] = String(v); } toString() { return Object.keys(this.m).map(k => encodeURIComponent(k) + '=' + encodeURIComponent(this.m[k])).join('&'); } }\n"
            + bench_js
            + "\nconst CASES = " + json.dumps(cases) + ";\n"
            "const out = {};\n"
            "for (const [k, fgVal, log] of CASES) {\n"
            "  ['bn-chip','bn-ram','bn-port','bn-profile','bn-scene'].forEach(id => els[id].value = 'auto');\n"
            "  els['bn-fg'].value = fgVal;\n"
            "  els['bn-commit'].value = '';\n"
            "  els['bn-input'].value = log;\n"
            "  els['bn-run'].on_click();\n"
            "  out[k] = { card: els['bn-card-fps'].innerHTML, bn: els['bn-card-bottleneck'].innerHTML, href: els['bn-issue-link'].href, cta: els['bn-issue-link'].textContent, disabled: els['bn-issue-link'].attrs['aria-disabled'] || '' };\n"
            "}\n"
            "print(JSON.stringify(out));\n"
        )
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tmp:
            tmp.write(harness)
            tmp_path = Path(tmp.name)
        try:
            proc = subprocess.run([str(jsc), str(tmp_path)], capture_output=True, text=True, check=True)
        finally:
            tmp_path.unlink(missing_ok=True)
        parsed = json.loads(proc.stdout)

        # Bug 1 & Bug 2: unknown profile & scene never silently default to Series S / Open World
        unk_q = dict(urllib.parse.parse_qsl(parsed["unknown_prof_scene"]["href"].split("?", 1)[1]))
        self.assertEqual(unk_q["profile"], "Unknown / Not sure")
        self.assertEqual(unk_q["scene"], "Unknown / Not stated")
        self.assertIn(unk_q["profile"], fields["profile"])
        self.assertIn(unk_q["scene"], fields["scene"])
        self.assertEqual(parsed["unknown_prof_scene"]["cta"], "Submit Benchmark for Review on GitHub ↗")
        self.assertIn("Reference runs for same chip/RAM", parsed["unknown_prof_scene"]["bn"])

        # Scene auto-detection for Standard Benchmarks
        rh_q = dict(urllib.parse.parse_qsl(parsed["rush_hour"]["href"].split("?", 1)[1]))
        self.assertEqual(rh_q["scene"], "Rush Hour (Standard Benchmark ~150s)")
        vr_q = dict(urllib.parse.parse_qsl(parsed["virage"]["href"].split("?", 1)[1]))
        self.assertEqual(vr_q["scene"], "VIrage Reference (6-Zone Standard Benchmark)")

        # Bug 3: FG ON without real native FPS or frame_ms leaves nativeFps === null (N/A, NEVER 30.0!)
        for k in ("fg_on_auto_no_ms", "fg_on_manual_no_ms"):
            self.assertIn(">N/A<", parsed[k]["card"], k)
            self.assertNotIn(">30.0<", parsed[k]["card"], k)
            self.assertIn("Frame Gen detected with no real native FPS or frame_ms in log", parsed[k]["card"], k)
            self.assertEqual(parsed[k]["disabled"], "true", k)

        # When frame_ms IS present with FG ON, derive 25.0 from 1000/40.0 (not 60/2=30.0)
        self.assertIn(">25.0<", parsed["fg_on_with_frame_ms"]["card"])
        self.assertNotIn(">30.0<", parsed["fg_on_with_frame_ms"]["card"])

        def prefill(key):
            return dict(urllib.parse.parse_qsl(parsed[key]["href"].split("?", 1)[1]))

        q = prefill("structured")
        self.assertEqual(q["hardware"], "Chip: Apple M5 Pro | GPU: 20c | RAM: 48 GB")
        self.assertIn("29.8 avg / 30.0 median", q["metrics"])
        self.assertIn("1% low 21.3, p10 28.5, 0 frames >100 ms", q["metrics"])
        self.assertEqual(q["visuals"], "1280x720->1920x1080, RT Indoors")
        self.assertEqual(q["ray_tracing"], fields["ray_tracing"][1])
        self.assertEqual(q["fg_mode"], fields["fg_mode"][0])
        self.assertEqual(q["stability"], "150s, 15.1 GB peak RAM, 0 MB swap, 0 GPU errors, 2 audio dropouts, 45s prewarm")
        self.assertNotIn("private", parsed["structured"]["href"])
        for key in ("hayt_amd", "hayt_mfx", "structured_fg"):
            q = prefill(key)
            self.assertIn("Zero-Wine / Native Metal", q["track"])
            self.assertEqual(q["fg_mode"], fields["fg_mode"][1])
        self.assertIn("1% low 21, p10 28", prefill("hayt_amd")["metrics"])
        self.assertEqual(parsed["hayt_display"]["disabled"], "true")
        self.assertEqual(parsed["structured_display"]["disabled"], "true")
        self.assertIn("Reduced switches", prefill("structured_fg")["ray_tracing"])
        self.assertIn("28.0 avg", prefill("structured_fg")["metrics"])
        self.assertIn("0 audio dropouts", prefill("structured_fg")["stability"])
        self.assertEqual(prefill("broken")["project"], "ViceMac")
        self.assertIn("25.0 native FPS", prefill("broken")["metrics"])
        for key in ("broken", "structured_fg"):
            self.assertIn("p10", prefill(key)["metrics"])
            self.assertNotIn("1% low", prefill(key)["metrics"])
        q_v22 = prefill("structured_v22_9field")
        self.assertEqual(q_v22["visuals"], "1280x720->1920x1080, RT Full, World: Full")
        self.assertIn("AC power", q_v22["stability"])
        q_bat = prefill("structured_v22_bat_light")
        self.assertEqual(q_bat["visuals"], "1280x720->1920x1080, RT Full, World: Light")
        self.assertIn("Battery", q_bat["stability"])

    def test_readme_freshness_gate_in_publish_check(self):
        # Fresh README.md passes; stale README.md triggers sys.exit(4) in publish.check_site_integrity()
        meta = build.load_json("meta.json")
        projects = build.load_json("projects.json")
        build.sync_builds_on_this(projects)
        expected = build.build_readme(
            meta, projects, build.load_json("pc_refs.json"), build.load_json("ps5_tools.json"),
            build.load_json("mac_tests.json"), build.load_json("playbook.json"),
        )
        self.assertEqual((ROOT / "README.md").read_text(encoding="utf-8"), expected)
        self.assertIn("MW-Score v2.2 Calibration (Target: Jan 15)", expected)
        with patch.object(publish.mw_build, "build_readme", return_value="# Stale README\n"), \
             redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                publish.check_site_integrity()
            self.assertEqual(cm.exception.code, 4)

    def test_clipper_v350_urls_filters_and_extractors_under_jsc(self):
        clipper_path = ROOT / "tools/metalwatch-clipper.user.js"
        if not clipper_path.is_file():
            self.skipTest("local-only tools/metalwatch-clipper.user.js is gitignored and absent in CI")
        src = clipper_path.read_text(encoding="utf-8")
        self.assertNotIn("\u2014", src)
        self.assertIn("@version      3.6.1", src)
        self.assertIn("8 Core + 13 Caza opcional", src)
        self.assertIn('id="mw-src-clock"', src)
        self.assertIn('data-win="48"', src)
        self.assertIn('data-win="72"', src)
        self.assertIn("devComments.length >= 4", src)
        self.assertIn("sanitizeText(rawBody, 340)", src)
        self.assertIn("650 : 1150", src)

        workflow_path = ROOT / "ops/WORKFLOW.md"
        if workflow_path.is_file():
            workflow_text = workflow_path.read_text(encoding="utf-8")
            self.assertIn("Clipper v3.6.1", workflow_text)
            self.assertLessEqual(len(workflow_text.encode("utf-8")), 8192)
            self.assertNotIn("\u2014", workflow_text)

        jsc = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc")
        if not jsc.is_file():
            return

        stub_env = (
            "var location = { href: 'https://x.com/malexc_ai', hostname: 'x.com', pathname: '/malexc_ai', search: '', origin: 'https://x.com' };\n"
            "var window = { scrollY: 0, innerHeight: 900, scrollBy() {}, scrollTo() {} };\n"
            "function mkEl(tag) { return { tagName: (tag || 'DIV').toUpperCase(), id: '', textContent: '', innerHTML: '', innerText: '', style: {}, dataset: {}, classList: { toggle() {}, add() {}, remove() {} }, appendChild() {}, querySelector() { return mkEl('div'); }, querySelectorAll() { return []; }, addEventListener() {}, getAttribute() { return ''; }, closest() { return null; } }; }\n"
            "var document = { documentElement: { dataset: {}, scrollHeight: 900 }, head: mkEl('head'), body: mkEl('body'), getElementById() { return null; }, createElement: mkEl, querySelector() { return null; }, querySelectorAll() { return []; } };\n"
            "function setInterval() { return 1; }\n"
            "function setTimeout(fn) { return 1; }\n"
            "function clearTimeout() {}\n"
            "function GM_getValue(k, d) { return d; }\n"
            "function GM_setValue() {}\n"
            "function GM_setClipboard() { return true; }\n"
            "function GM_openInTab() {}\n"
            "class URLSearchParams {\n"
            "  constructor(s) {\n"
            "    this.m = {};\n"
            "    String(s || '').replace(/^\\?/, '').split('&').filter(Boolean).forEach(p => {\n"
            "      const i = p.indexOf('=');\n"
            "      const k = decodeURIComponent((i >= 0 ? p.slice(0, i) : p).replace(/\\+/g, ' '));\n"
            "      const v = decodeURIComponent((i >= 0 ? p.slice(i + 1) : '').replace(/\\+/g, ' '));\n"
            "      this.m[k] = v;\n"
            "    });\n"
            "  }\n"
            "  get(k) { return Object.prototype.hasOwnProperty.call(this.m, k) ? this.m[k] : null; }\n"
            "}\n"
        )
        # 1. Exact userscript syntax + boot check
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tmp:
            tmp.write(stub_env + "\n" + src + "\nprint('BOOT_OK');\n")
            boot_path = Path(tmp.name)
        try:
            boot_proc = subprocess.run([str(jsc), str(boot_path)], capture_output=True, text=True, check=True)
        finally:
            boot_path.unlink(missing_ok=True)
        self.assertEqual(boot_proc.stdout.strip(), "BOOT_OK")

        # 2. Behavioral verification of v3.6.0 URLs, clocks, filters, and extractors
        tail = "  mountUI();\n})();"
        self.assertTrue(src.rstrip().endswith(tail))
        exposed = src.rstrip()[:-len(tail)] + (
            "  globalThis.__mw = {\n"
            "    VERSION, CORE_RADAR_URLS, DEEP_HUNT_URLS, IGNORE_X_AUTHORS, CURATED_X_HANDLES,\n"
            "    RE_X_SEARCH_NOISE, RE_REPACK_INSTALL_NOISE, RE_TECH_URL, RE_COMMENT_DEV_SIGNAL,\n"
            "    getSourceKey, getEffectiveSourceState, shouldPersistSourceWatermark, computeCutoff, passesTopicFilter,\n"
            "    shouldKeepXTweet, extractXTweetContent, readRedditPostsFromDOM, formatBasketMarkdown\n"
            "  };\n})();\n"
        )
        check_js = (
            stub_env + "\n" + exposed + "\n"
            "const mw = globalThis.__mw;\n"
            "const allUrls = [...mw.CORE_RADAR_URLS, ...mw.DEEP_HUNT_URLS];\n"
            "const decodedAll = allUrls.map(u => decodeURIComponent(u));\n"
            "const xTags = [];\n"
            "const xOrCounts = [];\n"
            "for (const u of [...allUrls, 'https://x.com/search?q=' + encodeURIComponent('from:malexc_ai Metal') + '&f=live']) {\n"
            "  const m = u.match(/^https:\\/\\/x\\.com(\\/search)(\\?.*)$/);\n"
            "  if (!m) continue;\n"
            "  location.hostname = 'x.com'; location.pathname = m[1]; location.search = m[2];\n"
            "  xTags.push(mw.getSourceKey().split('#')[0]);\n"
            "  const qVal = new URLSearchParams(m[2]).get('q') || '';\n"
            "  const firstGroup = qVal.match(/^\\(([^()]+)\\)/);\n"
            "  if (firstGroup) xOrCounts.push(firstGroup[1].split(/\\s+OR\\s+/).length);\n"
            "}\n"
            "function redditKey(pathname, search) {\n"
            "  location.hostname = 'www.reddit.com'; location.pathname = pathname; location.search = search || '';\n"
            "  return mw.getSourceKey();\n"
            "}\n"
            "const rKeyNew = redditKey('/r/fitgirlremac/new/', '');\n"
            "const rKeyTop = redditKey('/r/fitgirlremac/top/', '?t=day');\n"
            "const rKeyThread = redditKey('/r/fitgirlremac/comments/abc123/some_post/', '');\n"
            "const rKeySearchA = redditKey('/r/GTA6PCRecomp/search/', '?q=WinMac&restrict_sr=1&sort=new');\n"
            "const rKeySearchB = redditKey('/r/GTA6PCRecomp/search/', '?q=Metal+Mac&restrict_sr=1&sort=new');\n"
            "const legacyAll = { 'reddit:r/fitgirlremac': { lastCapturedIso: '2026-12-28T10:00:00Z', seenIds: ['t3_old'] } };\n"
            "const fallbackNew = mw.getEffectiveSourceState(legacyAll, 'reddit:r/fitgirlremac:new');\n"
            "const fallbackTop = mw.getEffectiveSourceState(legacyAll, 'reddit:r/fitgirlremac:top');\n"
            "const fallbackThread = mw.getEffectiveSourceState(legacyAll, 'reddit:r/fitgirlremac:thread');\n"
            "const legacyIntact = Boolean(legacyAll['reddit:r/fitgirlremac']);\n"
            "const nowMs = Date.now();\n"
            "const cutoff48Delta = Math.abs((nowMs - mw.computeCutoff('48', {})) - 48 * 3600 * 1000);\n"
            "const cutoff72Delta = Math.abs((nowMs - mw.computeCutoff('72', {})) - 72 * 3600 * 1000);\n"
            "const cutoffSince = mw.computeCutoff('since_last', { lastCapturedIso: '2026-12-28T12:00:00Z' });\n"
            "const cutoffSinceExpected = Date.parse('2026-12-28T12:00:00Z') - 5 * 60 * 1000;\n"
            "const symlinkOpts = { strictFilter: true, isCuratedProfile: true, isMixedSceneProfile: false, isStatusThread: false, isSearchPage: false, sourceKey: 'x:@symlink420' };\n"
            "const dropSymlinkSources = !mw.shouldKeepXTweet('Sources: v0.8.1 changes (@V1ztay): https://github.com/example/repo', symlinkOpts);\n"
            "const keepSymlinkRelease = mw.shouldKeepXTweet('WinMac v0.8.1 release cuts 4 GB VRAM on M4 Pro 24 GB with MetalFX', symlinkOpts);\n"
            "const origQsa = document.querySelectorAll;\n"
            "function mkShredditPost(attrs, childMap) {\n"
            "  return {\n"
            "    getAttribute(k) { return Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : ''; },\n"
            "    querySelector(sel) { return Object.prototype.hasOwnProperty.call(childMap, sel) ? childMap[sel] : null; }\n"
            "  };\n"
            "}\n"
            "const pTimeEl = mkShredditPost(\n"
            "  { permalink: '/r/fitgirlremac/comments/t1/post_time/', id: 't3_t1', 'post-title': 'Time fallback post', 'created-timestamp': '', author: 'dev1', score: '10', 'comment-count': '2' },\n"
            "  { 'time[datetime]': { getAttribute(k) { return k === 'datetime' ? '2026-12-28T08:30:00Z' : ''; } } }\n"
            ");\n"
            "const pFaceplateEl = mkShredditPost(\n"
            "  { permalink: '/r/fitgirlremac/comments/t2/post_ts/', id: 't3_t2', 'post-title': 'Faceplate fallback post', 'created-timestamp': '', author: 'dev2', score: '5', 'comment-count': '1' },\n"
            "  { 'faceplate-timeago': { getAttribute(k) { return k === 'ts' ? '2026-12-28T09:45:00Z' : ''; } } }\n"
            ");\n"
            "document.querySelectorAll = (sel) => sel === 'shreddit-post' ? [pTimeEl, pFaceplateEl] : [];\n"
            "const domPosts = mw.readRedditPostsFromDOM(false);\n"
            "const distantCommentBox = { contains() { return false; } };\n"
            "const distantTime = { getAttribute(k) { return k === 'datetime' ? '2025-01-01T00:00:00Z' : ''; }, closest(sel) { return sel.includes('search-comment-unit') ? distantCommentBox : null; } };\n"
            "const searchPostUnit = {\n"
            "  innerText: 'Search fallback title',\n"
            "  getAttribute() { return ''; },\n"
            "  querySelector(sel) { return sel.includes('credit-bar') ? null : distantTime; },\n"
            "  querySelectorAll() { return [distantTime]; }\n"
            "};\n"
            "const searchAnchor = {\n"
            "  innerText: 'Search fallback title',\n"
            "  getAttribute(k) { return k === 'href' ? '/r/GTA6PCRecomp/comments/s1/search_fallback/' : ''; },\n"
            "  closest(sel) { return sel.includes('search-post-with-content-preview') ? searchPostUnit : null; }\n"
            "};\n"
            "document.querySelectorAll = (sel) => sel === 'a[href*=\"/comments/\"]' ? [searchAnchor] : [];\n"
            "const domSearchPosts = mw.readRedditPostsFromDOM(true);\n"
            "document.querySelectorAll = origQsa;\n"
            "const mdUndated = mw.formatBasketMarkdown([{ id: 'reddit:t3_x', source: 'reddit:r/fitgirlremac:thread', author: 'u/tester', datetime: '', url: 'https://www.reddit.com/r/fitgirlremac/comments/x/t', title: 'Undated post', text: 'Body', meta: '3↑ · 1 com.', extra: [], devComments: [] }]);\n"
            "function mkTweetNode(body, anchors) {\n"
            "  const textNode = { cloneNode() { return { querySelectorAll() { return []; }, innerText: body, textContent: body }; }, closest(sel) { return sel === 'article' ? node : null; } };\n"
            "  const node = {\n"
            "    tagName: 'ARTICLE',\n"
            "    querySelector(sel) { return null; },\n"
            "    querySelectorAll(sel) {\n"
            "      if (sel === '[data-testid=\"tweetText\"]') return [textNode];\n"
            "      if (sel === 'a[href]') return anchors.map(a => ({ innerText: a.visible || '', getAttribute(k) { return a[k] || ''; } }));\n"
            "      return [];\n"
            "    }\n"
            "  };\n"
            "  return node;\n"
            "}\n"
            "const tFull = mw.extractXTweetContent(mkTweetNode('Check github.com/owner/repo/is\\u2026', [{ href: 'https://t.co/1', title: 'https://github.com/owner/repo/issues/42', visible: 'github.com/owner/repo/is\\u2026' }]));\n"
            "const tAria = mw.extractXTweetContent(mkTweetNode('Mirror oak.radicle.garden/nod\\u2026', [{ href: 'https://t.co/2', 'aria-label': 'https://oak.radicle.garden/nodes/rad:z123', visible: 'oak.radicle.garden/nod\\u2026' }]));\n"
            "const tDup = mw.extractXTweetContent(mkTweetNode('Check github.com/owner/repo/is\\u2026', [{ href: 'https://t.co/3', visible: 'github.com/owner/repo/is\\u2026' }]));\n"
            "print(JSON.stringify({\n"
            "  version: mw.VERSION,\n"
            "  coreLen: mw.CORE_RADAR_URLS.length,\n"
            "  deepLen: mw.DEEP_HUNT_URLS.length,\n"
            "  decodedAll,\n"
            "  xTags,\n"
            "  xOrCounts,\n"
            "  rKeyNew, rKeyTop, rKeyThread, rKeySearchA, rKeySearchB,\n"
            "  fallbackNewIso: fallbackNew && fallbackNew.lastCapturedIso,\n"
            "  fallbackTopIso: fallbackTop && fallbackTop.lastCapturedIso,\n"
            "  fallbackThreadIsNull: fallbackThread === null,\n"
            "  legacyIntact,\n"
            "  cutoff48Delta, cutoff72Delta,\n"
            "  cutoffSinceExact: cutoffSince === cutoffSinceExpected,\n"
            "  dropSymlinkSources, keepSymlinkRelease,\n"
            "  domPostIsos: domPosts.map(p => p.dtIso),\n"
            "  domSearchNoSteal: domSearchPosts.length === 1 && domSearchPosts[0].dtIso === '',\n"
            "  mdUndated,\n"
            "  devSignalIntact: ['hayt', 'hybridmac', 'mast framework', 'direct-air', 'silica', 'victory-sebmac'].every(s => mw.RE_COMMENT_DEV_SIGNAL.test(s)),\n"
            "  ignoreHas: ['@shoumya23', '@roundtablespace', '@zidhuxdofficial', '@zidhuxdev'].every(h => mw.IGNORE_X_AUTHORS.has(h)),\n"
            "  curatedHas: ['@nethergamerhd', '@symlink420', '@myrhex', '@sizzle_png', '@iamsoulresin', '@robinsansbatman'].every(h => mw.CURATED_X_HANDLES.has(h)),\n"
            "  radicleUrlsOk: ['https://seed.radicle.garden/a', 'https://oak.radicle.garden/b', 'https://rosa.radicle.network/c', 'https://git.getmandy.ch/Mandy/Mandy', 'https://everycardcollected.github.io/v74/index.html'].every(u => mw.RE_TECH_URL.test(u)),\n"
            "  persistOn429Fallback: mw.shouldPersistSourceWatermark(false, { scanned: 8, saved: 2, old: 0, seen: 0 }, { blocked: true, undatedSearch: false }, 2),\n"
            "  noPersistOnStop: !mw.shouldPersistSourceWatermark(true, { scanned: 8, saved: 2, old: 0, seen: 0 }, { blocked: false }, 2),\n"
            "  noPersistOnZeroScanned: !mw.shouldPersistSourceWatermark(false, { scanned: 0, saved: 0, old: 0, seen: 0 }, { blocked: false }, 0),\n"
            "  noPersistOnEmptyUndated: !mw.shouldPersistSourceWatermark(false, { scanned: 4, saved: 0, old: 0, seen: 0 }, { blocked: false, droppedUndated: 4 }, 0),\n"
            "  keepDirectAir: mw.passesTopicFilter('Direct-AIR shader lowering on M4', 'x:search:devs#1'),\n"
            "  keepHaytCtx: mw.passesTopicFilter('Hayt running via MetalFX at 28 FPS', 'x:search:core#1'),\n"
            "  dropSilicaGel: mw.passesTopicFilter('Silica gel packets keep shoes dry', 'x:search:ports#1'),\n"
            "  dropTavern: mw.passesTopicFilter('Meet me at the local tavern tonight', 'x:search:ports#1'),\n"
            "  dropMangroveTrees: mw.passesTopicFilter('Restoring mangrove forests in swamps', 'x:search:ps5#1'),\n"
            "  keepMangroveMac: mw.passesTopicFilter('Mangrove Metal port hits 25 FPS on M4', 'x:search:ps5#1'),\n"
            "  dropSpamNoise: ['pump.fun token', '5 new free github repos', 'bookmark this thread', 'bagwork', 'rutracker'].every(s => mw.RE_X_SEARCH_NOISE.test(s)),\n"
            "  dropRepackStuck: !mw.passesTopicFilter('Setup.exe stuck at 0.0% extracting 76 rars', 'reddit:r/fitgirlremac:new'),\n"
            "  dropRepackFifa: !mw.passesTopicFilter('FIFA 26 repack how do i extract', 'reddit:r/fitgirlrepack:top'),\n"
            "  dropRecompSellPs5: !mw.passesTopicFilter('Selling my PS5 tomorrow, switched to Tequila', 'reddit:r/gta6pcrecomp:new'),\n"
            "  dropRecompM2Nvme: !mw.passesTopicFilter('Installed on my M2 NVMe drive with RTX 4060', 'reddit:r/gta6pcrecomp:new'),\n"
            "  keepRecompWinMac: mw.passesTopicFilter('Running WinMac on M4 Pro 24 GB', 'reddit:r/gta6pcrecomp:new'),\n"
            "  keepRecompAnyPs5: mw.passesTopicFilter('AnyPS5 PPSA38500 macOS update', 'reddit:r/gta6pcrecomp:new'),\n"
            "  dropFitGirlConsolePs5: !mw.passesTopicFilter('Selling my PS5 after seeing the PS5 Pro preset benchmark', 'reddit:r/fitgirlrepack:top'),\n"
            "  keepFitGirlVodkaRel: mw.passesTopicFilter('Vodka v0.9.1 release changelog', 'reddit:r/fitgirlrepack:top'),\n"
            "  dropMacGamingGta5: !mw.passesTopicFilter('GTA 5 running on Mac mini', 'reddit:r/macgaming:new'),\n"
            "  keepMacGamingVi: mw.passesTopicFilter('GTA 6 WinMac running on M4 Pro', 'reddit:r/macgaming:new'),\n"
            "  keepRemacBench: mw.passesTopicFilter('Florida Driving Sim M4 Pro 24.5 FPS native benchmark', 'reddit:r/fitgirlremac:new'),\n"
            "  tFull, tAria, tDup\n"
            "}));\n"
        )
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tmp:
            tmp.write(check_js)
            eval_path = Path(tmp.name)
        try:
            eval_proc = subprocess.run([str(jsc), str(eval_path)], capture_output=True, text=True, check=True)
        finally:
            eval_path.unlink(missing_ok=True)

        res = json.loads(eval_proc.stdout)
        self.assertEqual(res["version"], "3.6.1")
        self.assertEqual(res["coreLen"], 8)
        self.assertEqual(res["deepLen"], 13)
        joined_urls = "\n".join(res["decodedAll"])
        for dead in ("silvex", "vodka.build", "oceanport.site", "coroq"):
            self.assertNotIn(dead, joined_urls.lower(), dead)
        for required in (
            "codefloe.com",
            "Florida Driving Sim",
            "dartersfloss",
            "robinsansbatman",
            "nethergamerhd",
            "TheHandsomeShr3k",
            "Silica01",
        ):
            self.assertIn(required, joined_urls, required)
        self.assertEqual(
            res["xTags"],
            [
                "x:search:core",
                "x:search:ports",
                "x:search:devs",
                "x:search:ps5",
                "x:search:open",
                "x:search:migration",
                "x:search:malexc",
            ],
        )
        self.assertTrue(all(c <= 9 for c in res["xOrCounts"]), res["xOrCounts"])
        self.assertEqual(res["rKeyNew"], "reddit:r/fitgirlremac:new")
        self.assertEqual(res["rKeyTop"], "reddit:r/fitgirlremac:top")
        self.assertEqual(res["rKeyThread"], "reddit:r/fitgirlremac:thread")
        self.assertTrue(res["rKeySearchA"].startswith("reddit:r/gta6pcrecomp:search#"))
        self.assertTrue(res["rKeySearchB"].startswith("reddit:r/gta6pcrecomp:search#"))
        self.assertNotEqual(res["rKeySearchA"], res["rKeySearchB"])
        self.assertEqual(res["fallbackNewIso"], "2026-12-28T10:00:00Z")
        self.assertEqual(res["fallbackTopIso"], "2026-12-28T10:00:00Z")
        self.assertLess(res["cutoff48Delta"], 5000)
        self.assertLess(res["cutoff72Delta"], 5000)
        self.assertEqual(res["domPostIsos"], ["2026-12-28T08:30:00Z", "2026-12-28T09:45:00Z"])
        self.assertIn("(sin-fecha", res["mdUndated"])
        self.assertNotIn("\u2014", res["mdUndated"])
        for flag in (
            "fallbackThreadIsNull",
            "legacyIntact",
            "cutoffSinceExact",
            "dropSymlinkSources",
            "keepSymlinkRelease",
            "domSearchNoSteal",
            "devSignalIntact",
            "ignoreHas",
            "curatedHas",
            "radicleUrlsOk",
            "keepDirectAir",
            "keepHaytCtx",
            "dropSpamNoise",
            "dropRepackStuck",
            "dropRepackFifa",
            "dropRecompSellPs5",
            "dropRecompM2Nvme",
            "keepRecompWinMac",
            "keepRecompAnyPs5",
            "dropFitGirlConsolePs5",
            "keepFitGirlVodkaRel",
            "dropMacGamingGta5",
            "keepMacGamingVi",
            "keepRemacBench",
            "keepMangroveMac",
            "persistOn429Fallback",
            "noPersistOnStop",
            "noPersistOnZeroScanned",
            "noPersistOnEmptyUndated",
        ):
            self.assertTrue(res[flag], flag)
        for false_flag in ("dropSilicaGel", "dropTavern", "dropMangroveTrees"):
            self.assertFalse(res[false_flag], false_flag)
        self.assertIn("[Links] https://github.com/owner/repo/issues/42", res["tFull"])
        self.assertIn("[Links] https://oak.radicle.garden/nodes/rad:z123", res["tAria"])
        self.assertNotIn("[Links]", res["tDup"])

    def test_radar_pc_to_mac_crossover_detector(self):
        win_only = {
            "tag_name": "v3.3.1",
            "name": "Suspect v3.3.1",
            "body": "Windows DX12 perf fixes",
            "assets": [{"name": "suspect-win64.zip"}],
        }
        self.assertIsNone(radar.detect_pc_to_mac_crossover("DKSus17/Suspect", win_only))

        mac_pkg = {
            "tag_name": "v2.2.7",
            "name": "Mandy v2.2.7",
            "body": "Adds Apple Silicon Mac installer",
            "assets": [{"name": "Mandy.pkg"}, {"name": "Mandy-win64.zip"}],
        }
        hit = radar.detect_pc_to_mac_crossover("git.getmandy.ch/Mandy/Mandy", mac_pkg)
        self.assertIsNotNone(hit)
        self.assertEqual(hit["assets"], ["Mandy.pkg"])
        self.assertIn(".pkg", hit["signals"])
        self.assertIn("apple silicon", hit["signals"])

        since = radar.parse_iso("2027-01-01T00:00:00Z")
        now = radar.parse_iso("2027-01-02T00:00:00Z")
        gh_rels = [
            {
                "tag_name": "v1.0-mac",
                "published_at": "2027-01-01T12:00:00Z",
                "body": "Experimental macos-arm64 bundle",
                "assets": [{"name": "Demo-macos-arm64.dmg"}],
            },
            {
                "tag_name": "v0.9-old",
                "published_at": "2026-12-20T12:00:00Z",
                "body": "Old Apple Silicon build",
                "assets": [{"name": "Old.dmg"}],
            },
        ]
        hits = []
        gh_stats = {"ok": 0, "hits": 0, "rem": None, "errors": []}
        with patch.object(radar, "fetch_json", return_value=(200, gh_rels, {}, False)):
            found = radar.check_github_pc_crossover("owner/pc-port", since, now, {}, {}, gh_stats, hits)
        self.assertEqual(len(found), 1)
        self.assertEqual(hits[0]["tag"], "v1.0-mac")
        self.assertEqual(hits[0]["assets"], ["Demo-macos-arm64.dmg"])

        from types import SimpleNamespace
        summary = radar.executive_summary(
            24, False, set(), {},
            {"all_time_verified": 10, "all_time_total": 12, "verified_7d": 3, "total_7d": 4},
            [], [], SimpleNamespace(gold_count=6, expired_count=0), "6/10 GOLD", crossover_hits=hits,
        )
        self.assertIn("PC-to-Mac Crossover", summary)
        self.assertIn("Demo-macos-arm64.dmg", summary)


if __name__ == "__main__":
    unittest.main()
