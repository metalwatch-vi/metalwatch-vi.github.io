#!/usr/bin/env python3
"""
MetalWatch-VI 1-command publisher (Python 3.9+ stdlib only).
Runs i18n check, full SSG build, syntax verification, Anti-DMCA link/brand tripwire,
site integrity gate, ops/ UTF-8 byte budget warnings, history coherence check,
clean staging guards (never staging ops/, .venv/, private_watch.json, or temp files),
auto-commit message from data/meta.json + changelog.json, and git push.

Usage:
  python3 scripts/publish.py --check
  python3 scripts/publish.py --dry-run
  python3 scripts/publish.py --dry-run --allow-stale
  python3 scripts/publish.py
  python3 scripts/publish.py "Custom commit message"
"""

import gzip
import html
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path

if __package__:
    from . import build as mw_build
    from .clean_room import RE_FORBIDDEN_BRAND, RE_FORBIDDEN_DISTRIBUTION
else:
    import build as mw_build
    from clean_room import RE_FORBIDDEN_BRAND, RE_FORBIDDEN_DISTRIBUTION

ROOT = Path(__file__).resolve().parent.parent
TRACKED_PATHS = [".gitignore", ".github", "LICENSE", "README.md", "data", "docs", "scripts", "tests", "tools"]
FORBIDDEN_TEMP = {"briefing_ia.md", "radar_latest.md"}
FORBIDDEN_PREFIXES = ("ops/", ".venv/", "data/private_watch.json")
FORBIDDEN_EXTS = (".exe", ".dll", ".pkg", ".dmg", ".so", ".dylib", ".bin", ".key", ".pem", ".env", ".pyc", ".command")
FORBIDDEN_NAMES = {".DS_Store"}
DOCS_SCAN_EXTS = (".html", ".js", ".json", ".md", ".txt", ".xml", ".svg", ".css")
OPS_BYTE_BUDGETS = (
    ("ops/WORKFLOW.md", 8192),
    ("ops/MEMORY.md", 8192),
    ("ops/engineering_log.md", 10240),
    ("ops/inbox.md", 16384),
)


def run(cmd, capture=False, check=True):
    res = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=capture)
    if check and res.returncode != 0:
        if capture:
            if res.stdout:
                print(res.stdout, file=sys.stderr)
            if res.stderr:
                print(res.stderr, file=sys.stderr)
        sys.exit(res.returncode)
    return res


def check_anti_dmca():
    candidates = []
    readme = ROOT / "README.md"
    if readme.is_file():
        candidates.append(readme)
    candidates.extend((ROOT / "ops").glob("*.md"))
    for p in (ROOT / "data").glob("*.json"):
        if p.name == "private_watch.json":
            continue
        if p.is_file():
            candidates.append(p)
    i18n_dir = ROOT / "data" / "i18n"
    if i18n_dir.is_dir():
        for p in i18n_dir.glob("*.json"):
            if p.is_file():
                candidates.append(p)
    guides_dir = ROOT / "data" / "guides"
    if guides_dir.is_dir():
        for p in guides_dir.rglob("*.md"):
            if p.is_file():
                candidates.append(p)
    docs_dir = ROOT / "docs"
    if docs_dir.is_dir():
        for p in docs_dir.rglob("*"):
            if p.is_file() and p.suffix.lower() in DOCS_SCAN_EXTS:
                candidates.append(p)

    by_rel = {p.relative_to(ROOT).as_posix(): p for p in candidates}
    scan_files = [by_rel[k] for k in sorted(by_rel)]

    hits = []
    for p in scan_files:
        rel = p.relative_to(ROOT).as_posix()
        txt = p.read_text(encoding="utf-8", errors="ignore")
        if "\u2014" in txt:
            hits.append(f"{rel}: contains U+2014")
        m_dist = RE_FORBIDDEN_DISTRIBUTION.search(txt)
        if m_dist:
            hits.append(f"{rel}: forbidden link '{m_dist.group(0)}'")
        m_brand = RE_FORBIDDEN_BRAND.search(txt)
        if m_brand:
            hits.append(f"{rel}: forbidden brand '{m_brand.group(0)}'")

    if hits:
        print("ABORT [Anti-DMCA Tripwire]: forbidden link or brand detected:", file=sys.stderr)
        for h in hits:
            print("  -", h, file=sys.stderr)
        sys.exit(2)


def check_site_integrity():
    docs_dir = ROOT / "docs"
    errors = []

    # 1. Parse docs/sitemap.xml and docs/feed.xml with ET.fromstring
    sitemap_urls = []
    for xml_rel in ("sitemap.xml", "feed.xml"):
        xml_path = docs_dir / xml_rel
        if not xml_path.exists():
            errors.append(f"docs/{xml_rel}: file missing")
            continue
        try:
            tree = ET.fromstring(xml_path.read_text(encoding="utf-8"))
            if xml_rel == "sitemap.xml":
                for elem in tree.iter():
                    if elem.tag.endswith("loc") and elem.text:
                        sitemap_urls.append(elem.text.strip())
        except ET.ParseError as exc:
            errors.append(f"docs/{xml_rel}: XML parse error: {exc}")

    # 2. Verify every <loc> in docs/sitemap.xml maps to an existing file in docs/
    site_prefix = "https://metalwatch-vi.github.io/"
    for loc in sitemap_urls:
        if not loc.startswith(site_prefix):
            errors.append(f"docs/sitemap.xml: unexpected <loc> prefix '{loc}'")
            continue
        rel = loc[len(site_prefix):]
        if not rel or rel.endswith("/"):
            target = docs_dir / rel / "index.html"
        else:
            target = docs_dir / rel
        if not target.is_file():
            errors.append(f"docs/sitemap.xml: <loc> '{loc}' missing target '{target.relative_to(ROOT)}'")

    # 3. Validate docs/api/v1/latest.json and docs/playbook.json
    for json_rel in ("api/v1/latest.json", "playbook.json"):
        jp = docs_dir / json_rel
        if not jp.exists():
            errors.append(f"docs/{json_rel}: file missing")
            continue
        try:
            json.loads(jp.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"docs/{json_rel}: JSON parse error: {exc}")

    # 4. Scan all docs/**/*.html files for JSON-LD, relative href/src links, and <img> width/height
    html_files = sorted(docs_dir.rglob("*.html"))
    re_jsonld = re.compile(r'<script\b[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S)
    re_script = re.compile(r'<script\b[^>]*>.*?</script>', re.I | re.S)
    re_attr = re.compile(r'\b(?:href|src)\s*=\s*["\']([^"\']+)["\']', re.I)

    for hp in html_files:
        rel_hp = hp.relative_to(ROOT)
        txt = hp.read_text(encoding="utf-8", errors="ignore")
        for idx, m in enumerate(re_jsonld.finditer(txt), 1):
            try:
                json.loads(m.group(1))
            except json.JSONDecodeError as exc:
                errors.append(f"{rel_hp}: JSON-LD block #{idx} invalid JSON: {exc}")

        clean_html = re_script.sub("", txt)
        for m in re_attr.finditer(clean_html):
            val = m.group(1).strip()
            if not val or val.startswith(("#", "http://", "https://", "mailto:", "data:", "javascript:", "tel:")):
                continue
            path_part = val.split("#", 1)[0].split("?", 1)[0]
            if not path_part:
                continue
            if path_part.startswith("/"):
                base_target = docs_dir / path_part.lstrip("/")
            else:
                base_target = (hp.parent / path_part).resolve()
            if path_part.endswith("/"):
                resolved = base_target / "index.html"
            elif base_target.is_dir():
                resolved = base_target / "index.html"
            else:
                resolved = base_target
            try:
                resolved.relative_to(docs_dir.resolve())
            except ValueError:
                errors.append(f"{rel_hp}: internal link '{val}' escapes docs/")
                continue
            if not resolved.is_file():
                errors.append(f"{rel_hp}: broken internal link '{val}'")

        for idx, m in enumerate(re.finditer(r'<img\b[^>]*>', clean_html, re.I), 1):
            tag = m.group(0)
            if not re.search(r'\bwidth\s*=', tag, re.I) or not re.search(r'\bheight\s*=', tag, re.I):
                errors.append(f"{rel_hp}: <img> #{idx} missing width= or height=: {tag[:80]}")

    # 5. Verify JavaScript syntax via macOS JavaScriptCore (jsc) if available
    jsc_path = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc")
    js_checked = 0
    if jsc_path.is_file():
        js_sources = []
        app_js = docs_dir / "app.js"
        if app_js.is_file():
            js_sources.append(("docs/app.js", app_js.read_text(encoding="utf-8", errors="ignore")))
        for pb_js_rel in ("playbook/playbook-data.js", "playbook/playbook.js"):
            pb_js_path = docs_dir / pb_js_rel
            if pb_js_path.is_file():
                js_sources.append((f"docs/{pb_js_rel}", pb_js_path.read_text(encoding="utf-8", errors="ignore")))
            else:
                errors.append(f"docs/{pb_js_rel}: file missing")
        seen_js = set()
        for pat in ("data-*.js", "data-tests-*.js"):
            for data_js in sorted(docs_dir.glob(pat)):
                if data_js.name in seen_js:
                    continue
                seen_js.add(data_js.name)
                js_sources.append((f"docs/{data_js.name}", data_js.read_text(encoding="utf-8", errors="ignore")))
        re_js_tag = re.compile(r'<script\b([^>]*)>(.*?)</script>', re.I | re.S)
        for hp in html_files:
            rel_hp = hp.relative_to(ROOT)
            txt = hp.read_text(encoding="utf-8", errors="ignore")
            for idx, m in enumerate(re_js_tag.finditer(txt), 1):
                attrs, body = m.group(1), m.group(2).strip()
                if not body:
                    continue
                if re.search(r'\bsrc\s*=', attrs, re.I):
                    continue
                if re.search(r'\btype\s*=\s*["\']application/ld\+json["\']', attrs, re.I):
                    continue
                js_sources.append((f"{rel_hp} <script #{idx}>", body))

        if js_sources:
            tmp_js = None
            try:
                with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
                    tmp_js = tf.name
                for label, code in js_sources:
                    Path(tmp_js).write_text(code, encoding="utf-8")
                    res = subprocess.run(
                        [str(jsc_path), "-e", "new Function(readFile(arguments[0]))", "--", tmp_js],
                        capture_output=True,
                        text=True,
                    )
                    js_checked += 1
                    if res.returncode != 0:
                        msg = (res.stdout or res.stderr).strip().splitlines()
                        err_line = msg[0] if msg else f"jsc exited with {res.returncode}"
                        errors.append(f"{label}: JS syntax error: {err_line}")
            finally:
                if tmp_js and os.path.exists(tmp_js):
                    os.unlink(tmp_js)

    # 6. Verify README.md is freshly synced with build_readme()
    readme_path = ROOT / "README.md"
    if not readme_path.is_file():
        errors.append("README.md: file missing")
    else:
        meta = mw_build.load_json("meta.json")
        projects = mw_build.load_json("projects.json")
        mw_build.sync_builds_on_this(projects)
        pc_refs = mw_build.load_json("pc_refs.json")
        ps5_tools = mw_build.load_json("ps5_tools.json")
        mac_tests = mw_build.load_json("mac_tests.json")
        playbook = mw_build.load_json("playbook.json")
        expected_readme = mw_build.build_readme(meta, projects, pc_refs, ps5_tools, mac_tests, playbook)
        if readme_path.read_text(encoding="utf-8") != expected_readme:
            errors.append("README.md: out of sync with scripts/build.py build_readme() (run python3 scripts/build.py)")

    if errors:
        print("ABORT [Integrity Gate]: site integrity check failed:", file=sys.stderr)
        for e in errors:
            print("  -", e, file=sys.stderr)
        sys.exit(4)
    jsc_status = f"jsc=OK ({js_checked} scripts)" if jsc_path.is_file() else "jsc=SKIP (non-macOS)"
    print(f"Integrity Gate OK ({len(html_files)} HTML pages, {len(sitemap_urls)} sitemap URLs, {jsc_status}, 0 broken links, 0 JSON-LD/XML/JS errors).")
    for rel_sz, target_kb in (
        ("index.html", 250),
        ("data-en.js", 45),
        ("style.css", 48),
        ("playbook/index.html", 200),
    ):
        sz_path = docs_dir / rel_sz
        if sz_path.is_file():
            raw_bytes = sz_path.read_bytes()
            raw_b = len(raw_bytes)
            gz_b = len(gzip.compress(raw_bytes, compresslevel=9))
            print(
                f"INFO [Weight]: docs/{rel_sz} = {raw_b:,} B ({raw_b / 1024:.1f} KB raw) / "
                f"{gz_b:,} B ({gz_b / 1024:.1f} KB gz; Wave 3 target <= {target_kb} KB raw)"
            )


def check_recommendations_parity():
    """Verify docs/llms.txt and docs/compare/index.html #pick match recommend_port() in scripts/build.py."""

    meta = json.loads((ROOT / "data" / "meta.json").read_text(encoding="utf-8"))
    as_of_day = str(meta.get("last_updated_utc") or "")[:10]
    projects = json.loads((ROOT / "data" / "projects.json").read_text(encoding="utf-8"))
    mac_tests = json.loads((ROOT / "data" / "mac_tests.json").read_text(encoding="utf-8"))

    checks = (
        ("24 GB+", "- Best 24 GB+ Fast Track port:", 0, mw_build.recommend_port(projects, mac_tests, ram_gb=24, track="fast_track", as_of=as_of_day)),
        ("16 GB", "- Best 16-18 GB port:", 1, mw_build.recommend_port(projects, mac_tests, ram_gb=16, as_of=as_of_day)),
        ("Pure ARM64", "- Best zero-Wine Pure ARM64 port:", 2, mw_build.recommend_port(projects, mac_tests, zero_wine=True, as_of=as_of_day)),
    )

    errors = []
    llms_path = ROOT / "docs" / "llms.txt"
    compare_path = ROOT / "docs" / "compare" / "index.html"
    if not llms_path.is_file():
        errors.append("docs/llms.txt missing")
        llms_lines = []
    else:
        llms_lines = llms_path.read_text(encoding="utf-8").splitlines()

    pick_cards = []
    if not compare_path.is_file():
        errors.append("docs/compare/index.html missing")
    else:
        cmp_html = compare_path.read_text(encoding="utf-8")
        m_pick = re.search(r'<section\b[^>]*id=["\']pick["\'][^>]*>(.*?)</section>', cmp_html, re.I | re.S)
        if not m_pick:
            errors.append("docs/compare/index.html missing #pick section")
        else:
            pick_cards = [
                html.unescape(re.sub(r"<[^>]+>", " ", card))
                for card in re.findall(r'<article\b[^>]*class=["\'][^"\']*\bpb-card\b[^"\']*["\'][^>]*>(.*?)</article>', m_pick.group(1), re.I | re.S)
            ]

    summary = []
    for label, prefix, card_idx, (winner, reason) in checks:
        expected = winner["name"] if winner else reason
        summary.append(f"{label}={expected}")
        llms_line = next((ln for ln in llms_lines if ln.startswith(prefix)), None)
        if llms_line is None:
            errors.append(f"docs/llms.txt missing line starting with {prefix!r}")
        elif expected not in llms_line:
            errors.append(f"docs/llms.txt {label} mismatch: expected {expected!r} in {llms_line!r}")

        if card_idx >= len(pick_cards):
            errors.append(f"docs/compare/index.html #pick missing card #{card_idx + 1} for {label}")
        elif expected not in pick_cards[card_idx]:
            errors.append(f"docs/compare/index.html #pick card #{card_idx + 1} ({label}) missing expected winner {expected!r}")

    if errors:
        print("ABORT [Recommendations Parity]:", file=sys.stderr)
        for e in errors:
            print("  -", e, file=sys.stderr)
        sys.exit(6)
    print(f"Recommendations Parity OK ({', '.join(summary)}).")


def check_ssot_integrity():
    projects = json.loads((ROOT / "data" / "projects.json").read_text(encoding="utf-8"))
    mac_tests = json.loads((ROOT / "data" / "mac_tests.json").read_text(encoding="utf-8"))
    changelog = json.loads((ROOT / "data" / "changelog.json").read_text(encoding="utf-8"))
    mw_build.validate_project_scores(projects)
    mw_build.validate_ssot_integrity(projects, mac_tests, changelog, mw_build.load_json("meta.json"))


def check_history_coherence():
    projects = json.loads((ROOT / "data" / "projects.json").read_text(encoding="utf-8"))
    history = json.loads((ROOT / "data" / "history.json").read_text(encoding="utf-8"))
    max_native = max((float(p["score"]) for p in projects if p.get("track") == "native" and not p.get("archived")), default=0.0)
    max_fast = max((float(p["score"]) for p in projects if p.get("track") == "fast_track" and not p.get("archived")), default=0.0)
    if not history or abs(float(history[-1]["native"]) - max_native) > 0.05 or abs(float(history[-1]["fast"]) - max_fast) > 0.05:
        print("ABORT [Freshness Gate]: data/history.json last entry does not match live track leaders in data/projects.json.", file=sys.stderr)
        sys.exit(3)


def warn_ops_sizes():
    for rel, limit in OPS_BYTE_BUDGETS:
        p = ROOT / rel
        if p.exists():
            size_b = len(p.read_bytes())
            if size_b > limit:
                print(f"WARN: {rel} is {size_b} B (>{limit} B UTF-8 budget).")


def is_allowed_tracked_path(rel_path):
    for tp in TRACKED_PATHS:
        tp_norm = tp.rstrip("/")
        if rel_path == tp_norm or rel_path.startswith(tp_norm + "/"):
            return True
    return False


def find_staging_violations(staged_files):
    violations = []
    for rel in staged_files:
        name = Path(rel).name
        ext = Path(rel).suffix.lower()
        if rel in FORBIDDEN_TEMP:
            violations.append(f"{rel}: forbidden temp file")
        elif rel.startswith(FORBIDDEN_PREFIXES):
            violations.append(f"{rel}: forbidden prefix")
        elif name in FORBIDDEN_NAMES:
            violations.append(f"{rel}: forbidden filename")
        elif ext in FORBIDDEN_EXTS or name.lower() in FORBIDDEN_EXTS:
            violations.append(f"{rel}: forbidden extension")
        elif not is_allowed_tracked_path(rel):
            violations.append(f"{rel}: outside TRACKED_PATHS")
    return violations


def contrast_ratio(fg, bg):
    """WCAG relative luminance for opaque six-digit sRGB tokens."""
    def luminance(color):
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ValueError(f"Expected a six-digit CSS color, got {color!r}")
        channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in channels]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    dark, light = sorted((luminance(fg), luminance(bg)))
    return (light + 0.05) / (dark + 0.05)


def verify_contrast(css):
    def declarations(selector):
        blocks = re.findall(r"(?m)^\s*" + re.escape(selector) + r"\s*\{([^{}]*)\}", css)
        return {key.strip(): value.strip() for block in blocks for rule in block.split(";")
                if ":" in rule for key, value in [rule.split(":", 1)]}

    accents = ("purple", "pink", "coral", "orange", "gold", "green", "red", "blue")
    foregrounds = ("text", "text-2", "text-3") + accents
    surfaces = ("bg", "bg-2", "card", "card-2", "card-hover")
    active = ".bar-mode-btn.is-active"
    minima = {}
    for theme, selector in (("dark", ":root"), ("light", '[data-theme="light"]')):
        tokens = declarations(selector)
        missing = [key for key in foregrounds + surfaces if "--" + key not in tokens]
        if missing:
            raise ValueError(f"{theme} missing color tokens {missing}")
        pairs = {
            f"--{fg} on --{bg}": contrast_ratio(tokens["--" + fg], tokens["--" + bg])
            for fg in foregrounds for bg in surfaces
        }
        button = declarations(active)
        button.update(declarations(f"{selector} {active}"))

        def resolve(prop):
            value = button.get(prop, "")
            match = re.fullmatch(r"var\((--[\w-]+)\)", value)
            return tokens.get(match.group(1), "") if match else value

        pairs[active] = contrast_ratio(resolve("color"), resolve("background"))
        for label, ratio in pairs.items():
            if ratio < 4.5:
                raise ValueError(f"{theme} {label} contrast {ratio:.4f}:1 below 4.5:1")
        minima[theme] = min(pairs.values())
    return minima


def duplicate_recommendation(text):
    # Match the entire repeated phrase, including parenthesized owners and multi-word names.
    plain = html.unescape(re.sub(r"<[^>]*>", " ", text))
    plain = " ".join(plain.split())
    match = re.search(r"(?<![\w-])([\w@][\w .@/()+·-]{0,119}?) or \1(?![\w-])", plain, re.I)
    return match.group(0) if match else None


def check_wave1_contracts():
    docs = ROOT / "docs"
    try:
        for path in [ROOT / "data/i18n/ui.json", *docs.rglob("*.html")]:
            raw = path.read_text(encoding="utf-8")
            if "\u2014" in html.unescape(raw) or r"\u2014" in raw:
                raise ValueError(f"{path.relative_to(ROOT)} contains U+2014")
        for path in (docs / "compare/index.html", docs / "llms.txt"):
            duplicate = duplicate_recommendation(path.read_text(encoding="utf-8"))
            if duplicate:
                raise ValueError(f"{path.relative_to(ROOT)} repeats a recommendation: {duplicate}")

        minima = verify_contrast((docs / "style.css").read_text(encoding="utf-8"))
        playbook = mw_build.load_json("playbook.json")
        catalogs = {
            filename: (docs / "playbook/catalog" / filename).read_text(encoding="utf-8")
            for filename in mw_build.PLAYBOOK_CATALOGS
        }
        core = (docs / "playbook.md").read_text(encoding="utf-8")
        router = (docs / "playbook/index.md").read_text(encoding="utf-8")
        mw_build.validate_playbook(playbook, core, router, catalogs=catalogs)
        for filename, expected in mw_build.build_playbook_catalogs(playbook).items():
            if catalogs[filename] != expected:
                raise ValueError(f"playbook/catalog/{filename} differs from data/playbook.json")
    except (OSError, ValueError) as exc:
        print(f"ABORT [Wave 1]: {exc}", file=sys.stderr)
        sys.exit(7)
    print(f"Wave 1 OK (0 U+2014, 0 duplicate picks, minimum contrast dark {minima['dark']:.2f}:1, "
          f"light {minima['light']:.2f}:1, {len(catalogs)} catalogs, playbook.md {len(core.encode('utf-8')):,} B).")


def run_all_gates(*, rebuild=False, allow_stale=False):
    """Both workflows validate the same files. Only publishing regenerates them."""
    miss = run([sys.executable, "scripts/build.py", "--i18n-missing"], capture=True)
    if miss.stdout.strip():
        print("ABORT: missing i18n translations", file=sys.stderr)
        print(miss.stdout.strip(), file=sys.stderr)
        sys.exit(1)
    if rebuild:
        run([sys.executable, "scripts/build.py"])
    sources = [str(p.relative_to(ROOT)) for folder in ("scripts", "tests")
               for p in sorted((ROOT / folder).glob("*.py"))]
    run([sys.executable, "-m", "py_compile", *sources])
    check_anti_dmca()
    check_site_integrity()
    check_recommendations_parity()
    check_ssot_integrity()
    check_history_coherence()
    check_wave1_contracts()
    warn_ops_sizes()

    meta = mw_build.load_json("meta.json")
    changelog = mw_build.load_json("changelog.json")
    if not allow_stale:
        meta_dt = datetime.fromisoformat(meta["last_updated_utc"].replace("Z", "+00:00"))
        cl_dt = datetime.fromisoformat(changelog[0]["timestamp"].replace("Z", "+00:00")) if changelog else None
        if not cl_dt or meta_dt - cl_dt > timedelta(hours=2):
            print("ABORT [Freshness Gate]: data/changelog.json is older than data/meta.json (update changelog.json or pass --allow-stale).", file=sys.stderr)
            sys.exit(3)
    return meta, changelog


def main():
    args = sys.argv[1:]
    check_only = "--check" in args
    dry_run = "--dry-run" in args
    allow_stale = "--allow-stale" in args
    msg_args = [a for a in args if a not in ("--check", "--dry-run", "--allow-stale")]
    custom_msg = " ".join(msg_args).strip()

    meta, changelog = run_all_gates(rebuild=not check_only, allow_stale=allow_stale)
    if check_only:
        print("CHECK OK -- All read-only gates passed.")
        return

    ts = str(meta.get("last_updated_utc") or "")[:16].replace("T", " ") + "Z"
    latest_title = str((changelog[0].get("title") if changelog else "") or "snapshot update").strip()
    if len(latest_title) > 88:
        latest_title = latest_title[:85].rstrip() + "..."
    commit_msg = custom_msg or f"Update MetalWatch-VI ({ts}): {latest_title}"

    if dry_run:
        st = run(["git", "status", "-s"], capture=True)
        print("DRY RUN OK -- All gates passed.")
        print("Commit message:", commit_msg)
        print(st.stdout.strip() or "(working tree clean)")
        return

    # 5. Refuse unexpected pre-staged files before running git add
    pre_staged = run(["git", "-c", "core.quotepath=false", "diff", "--cached", "--name-only"], capture=True)
    pre_files = [ln.strip() for ln in pre_staged.stdout.splitlines() if ln.strip()]
    if pre_files:
        print("ABORT [Staging Gate]: unexpected pre-staged files detected before git add:", file=sys.stderr)
        for pf in pre_files:
            print("  -", pf, file=sys.stderr)
        sys.exit(5)

    # 6. Stage only safe tracked paths (never staging briefing_ia.md or radar_latest.md)
    existing_paths = [p for p in TRACKED_PATHS if (ROOT / p).exists()]
    run(["git", "add", "--"] + existing_paths)
    for forbidden in FORBIDDEN_TEMP:
        run(["git", "reset", "-q", "HEAD", "--", forbidden], check=False)

    # 7. Verify staged file list contains zero forbidden or out-of-scope entries
    post_staged = run(["git", "-c", "core.quotepath=false", "diff", "--cached", "--name-only"], capture=True)
    staged_files = [ln.strip() for ln in post_staged.stdout.splitlines() if ln.strip()]
    violations = find_staging_violations(staged_files)
    if violations:
        print("ABORT [Staging Gate]: forbidden or out-of-scope files staged:", file=sys.stderr)
        for v in violations:
            print("  -", v, file=sys.stderr)
        sys.exit(5)

    if not staged_files:
        print("Nothing to publish (no staged changes).")
        return

    run(["git", "status", "-s"])
    run(["git", "commit", "-m", commit_msg])
    run(["git", "push"])
    print("Published OK. GitHub Actions (.github/workflows/indexnow.yml) will auto-ping IndexNow once Pages finishes building.")


if __name__ == "__main__":
    main()
