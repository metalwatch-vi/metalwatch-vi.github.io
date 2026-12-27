"""Wave 4 contracts. No live network, desktop, clipboard, private ops or Git writes."""

import io
import json
import re
import subprocess
import tempfile
import unittest
import urllib.parse
from contextlib import redirect_stderr
from datetime import date, datetime, timezone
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
                         [base, base + "/commits?limit=20", base + "/releases?limit=5"])
        for call in fetch.call_args_list:
            self.assertEqual(call.kwargs["timeout"], 25)
            self.assertNotIn("Authorization", call.args[1])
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
        } <= direct_slugs)
        self.assertIn("Silica01/Silica", radar.EXTRA_MAC_WATCH)
        self.assertIn("zidhuship/silvex", radar.ECOSYSTEM_TOOL_WATCH)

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
        self.assertLess(len(readme.encode("utf-8")), 14000)
        self.assertNotIn("\u2014", readme)

        meta = build.load_json("meta.json")
        projects = build.load_json("projects.json")
        mac_tests = build.load_json("mac_tests.json")
        as_of = str(meta.get("last_updated_utc") or "")[:10]
        mw_by_id = {
            p["id"]: build.compute_mw_score_v2(p, mac_tests, as_of_day=as_of)
            for p in projects
            if not p.get("archived")
        }
        for leader_id in ("winmac-sahib453", "florida-driving-sim", "baremetalvi"):
            score_str = f"**{mw_by_id[leader_id]['score']:.1f}**"
            self.assertIn(score_str, readme, leader_id)
        for expected_score in ("91.1", "84.6", "71.9"):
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
        ):
            emitted = js_const_values(const_name)
            self.assertEqual(set(emitted), set(fields[yml_id]), f"{const_name} vs {yml_id}")
            for opt in emitted:
                self.assertIn(opt, fields[yml_id], f"{const_name}: {opt}")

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


if __name__ == "__main__":
    unittest.main()
