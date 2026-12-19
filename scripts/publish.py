#!/usr/bin/env python3
"""
MetalWatch-VI 1-command publisher (Python 3.9+ stdlib only).
Runs i18n check, full SSG build, syntax verification, Anti-DMCA link tripwire,
MEMORY.md line check, clean staging (never staging briefing_ia.md / radar_latest.md),
auto-commit message from data/meta.json + changelog.json, and git push.

Usage:
  python3 scripts/publish.py --dry-run
  python3 scripts/publish.py
  python3 scripts/publish.py "Custom commit message"
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRACKED_PATHS = [
    ".gitignore",
    ".github",
    "README.md",
    "data",
    "docs",
    "ops/MEMORY.md",
    "ops/PROMPT_EDITOR.md",
    "ops/WORKFLOW.md",
    "ops/inbox.md",
    "ops/playbook_queue.md",
    "ops/runs",
    "scripts",
    "tools",
]
FORBIDDEN_TEMP = {"briefing_ia.md", "radar_latest.md"}
RE_FORBIDDEN_DISTRIBUTION = re.compile(
    r"(magnet:\?|fitgirl-repacks\.site|dodi-repacks|1337x\.|rutracker\.org|"
    r"mega\.nz/|pixeldrain\.com/|gofile\.io/|mediafire\.com/|1fichier\.com/|"
    r"buzzheavier\.com|qiwi\.gg|rapidgator\.net|anonfiles\.com|"
    r"medal\.tv/|streamable\.com/|fluxer\.(?:gg|com)|youtu\.be/|youtube\.com/watch)",
    re.I,
)
RE_FORBIDDEN_BRAND = re.compile(
    r"\b(?:grand\s+theft\s+auto|gta\s*(?:6|vi)\b|gta6|rockstar(?:\s+games)?|take[- ]?two)\b",
    re.I,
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
    scan_files = [
        ROOT / "README.md",
        ROOT / "docs" / "latest.txt",
        ROOT / "docs" / "llms.txt",
        ROOT / "docs" / "api" / "v1" / "latest.json",
        ROOT / "docs" / "playbook.json",
        ROOT / "docs" / "playbook.md",
        ROOT / "docs" / "playbook" / "index.md",
        ROOT / "docs" / "playbook" / "delta.md",
        ROOT / "docs" / "fixes" / "index.html",
        ROOT / "docs" / "air-mod" / "index.html",
        ROOT / "docs" / "feed.xml",
        ROOT / "ops" / "playbook_queue.md",
    ]
    scan_files.extend((ROOT / "data").glob("*.json"))
    scan_files.extend((ROOT / "data" / "i18n").glob("*.json"))
    scan_files.extend((ROOT / "docs").rglob("*.html"))
    scan_files.extend((ROOT / "docs").glob("data-*.js"))
    if (ROOT / "data" / "guides").is_dir():
        scan_files.extend((ROOT / "data" / "guides").rglob("*.md"))
    if (ROOT / "docs" / "playbook" / "guides").is_dir():
        scan_files.extend((ROOT / "docs" / "playbook" / "guides").rglob("*.md"))
    brand_files = [
        ROOT / "data" / "projects.json",
        ROOT / "data" / "mac_tests.json",
        ROOT / "data" / "pc_refs.json",
        ROOT / "data" / "hardware.json",
        ROOT / "data" / "ps5_tools.json",
        ROOT / "data" / "ecosystem.json",
        ROOT / "data" / "meta.json",
        ROOT / "data" / "i18n" / "ui.json",
        ROOT / "data" / "playbook.json",
        ROOT / "docs" / "playbook.json",
        ROOT / "docs" / "playbook.md",
        ROOT / "docs" / "playbook" / "index.md",
        ROOT / "docs" / "playbook" / "delta.md",
        ROOT / "docs" / "latest.txt",
        ROOT / "docs" / "llms.txt",
        ROOT / "docs" / "16gb" / "index.html",
        ROOT / "docs" / "bench" / "index.html",
        ROOT / "docs" / "compare" / "index.html",
        ROOT / "docs" / "fixes" / "index.html",
        ROOT / "docs" / "air-mod" / "index.html",
        ROOT / "docs" / "playbook" / "index.html",
        ROOT / "docs" / "api" / "v1" / "latest.json",
        *(ROOT / "docs" / f"m{i}" / "index.html" for i in range(1, 7)),
        ROOT / "ops" / "playbook_queue.md",
    ]
    brand_files.extend((ROOT / "docs").glob("data-*.js"))
    if (ROOT / "data" / "guides").is_dir():
        brand_files.extend((ROOT / "data" / "guides").rglob("*.md"))
    if (ROOT / "docs" / "playbook" / "guides").is_dir():
        brand_files.extend((ROOT / "docs" / "playbook" / "guides").rglob("*.md"))
        brand_files.extend((ROOT / "docs" / "playbook" / "guides").rglob("*.html"))
    if (ROOT / "docs" / "ports").is_dir():
        brand_files.extend((ROOT / "docs" / "ports").rglob("*.html"))
    meta_path = ROOT / "data" / "meta.json"
    if meta_path.exists():
        meta_data = json.loads(meta_path.read_text(encoding="utf-8"))
        latest_audit_rel = meta_data.get("latest_audit")
        if latest_audit_rel:
            latest_audit_path = ROOT / latest_audit_rel
            if latest_audit_path.exists():
                scan_files.append(latest_audit_path)
                brand_files.append(latest_audit_path)
    if (ROOT / "ops" / "runs").is_dir():
        for audit_path in sorted((ROOT / "ops" / "runs").glob("*.md"))[-3:]:
            scan_files.append(audit_path)
            brand_files.append(audit_path)
    scan_files = list(dict.fromkeys(scan_files))
    brand_files = list(dict.fromkeys(brand_files))
    hits = []
    for p in scan_files:
        if not p.exists():
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        m = RE_FORBIDDEN_DISTRIBUTION.search(txt)
        if m:
            hits.append(f"{p.relative_to(ROOT)}: forbidden link '{m.group(0)}'")
    for p in brand_files:
        if not p.exists():
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        m = RE_FORBIDDEN_BRAND.search(txt)
        if m:
            hits.append(f"{p.relative_to(ROOT)}: forbidden brand '{m.group(0)}'")
    cl_path = ROOT / "data" / "changelog.json"
    if cl_path.exists():
        cl_data = json.loads(cl_path.read_text(encoding="utf-8"))
        if cl_data:
            m = RE_FORBIDDEN_BRAND.search(json.dumps(cl_data[0], ensure_ascii=False))
            if m:
                hits.append(f"data/changelog.json[0]: forbidden brand '{m.group(0)}'")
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

    # 4. Scan all docs/**/*.html files for JSON-LD and relative href/src links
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

    # 5. Verify docs/index.html has 0 <img> tags missing width= or height=
    idx_path = docs_dir / "index.html"
    if idx_path.exists():
        idx_txt = idx_path.read_text(encoding="utf-8", errors="ignore")
        for idx, m in enumerate(re.finditer(r'<img\b[^>]*>', idx_txt, re.I), 1):
            tag = m.group(0)
            if not re.search(r'\bwidth\s*=', tag, re.I) or not re.search(r'\bheight\s*=', tag, re.I):
                errors.append(f"docs/index.html: <img> #{idx} missing width= or height=: {tag[:80]}")

    # 6. Verify JavaScript syntax via macOS JavaScriptCore (jsc) if available
    jsc_path = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc")
    js_checked = 0
    if jsc_path.is_file():
        js_sources = []
        app_js = docs_dir / "app.js"
        if app_js.is_file():
            js_sources.append(("docs/app.js", app_js.read_text(encoding="utf-8", errors="ignore")))
        for data_js in sorted(docs_dir.glob("data-*.js")):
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

    if errors:
        print("ABORT [Integrity Gate]: site integrity check failed:", file=sys.stderr)
        for e in errors:
            print("  -", e, file=sys.stderr)
        sys.exit(4)
    print(f"Integrity Gate OK ({len(html_files)} HTML pages, {len(sitemap_urls)} sitemap URLs, {js_checked} JS scripts verified, 0 broken links, 0 JSON-LD/XML/JS errors).")


def main():
    args = sys.argv[1:]
    dry_run = "--dry-run" in args
    allow_stale = "--allow-stale" in args
    msg_args = [a for a in args if a not in ("--dry-run", "--allow-stale")]
    custom_msg = " ".join(msg_args).strip()

    # 1. Verify 0 missing i18n translations
    miss = run([sys.executable, "scripts/build.py", "--i18n-missing"], capture=True)
    if miss.stdout.strip():
        print("ABORT: missing i18n translations (run Antigravity Hydrogen Medium first):", file=sys.stderr)
        print(miss.stdout.strip(), file=sys.stderr)
        sys.exit(1)

    # 2. Rebuild site & syntax-check all Python scripts
    run([sys.executable, "scripts/build.py"])
    run([sys.executable, "-m", "py_compile", "scripts/build.py", "scripts/radar.py", "scripts/indexnow.py", "scripts/publish.py"])

    # 3. Anti-DMCA distribution tripwire, Integrity Gate & MEMORY.md hygiene check
    check_anti_dmca()
    check_site_integrity()
    mem_path = ROOT / "ops" / "MEMORY.md"
    if mem_path.exists():
        mem_lines = len(mem_path.read_text(encoding="utf-8").splitlines())
        if mem_lines > 100:
            print(f"WARN: ops/MEMORY.md has {mem_lines} lines (>100 target).")

    # 4. Build default commit message from meta.json + latest changelog title
    meta = json.loads((ROOT / "data" / "meta.json").read_text(encoding="utf-8"))
    changelog = json.loads((ROOT / "data" / "changelog.json").read_text(encoding="utf-8"))

    # Why: prevent recycling stale commit titles and sparklines when meta.json advances without changelog/history (as happened in c96dc1f)
    if not allow_stale:
        meta_dt = datetime.fromisoformat(str(meta["last_updated_utc"]).replace("Z", "+00:00"))
        if not changelog:
            print("ABORT [Freshness Gate]: data/changelog.json is older than data/meta.json (update changelog.json or pass --allow-stale).", file=sys.stderr)
            sys.exit(3)
        cl_dt = datetime.fromisoformat(str(changelog[0]["timestamp"]).replace("Z", "+00:00"))
        if meta_dt - cl_dt > timedelta(hours=2):
            print("ABORT [Freshness Gate]: data/changelog.json is older than data/meta.json (update changelog.json or pass --allow-stale).", file=sys.stderr)
            sys.exit(3)

        projects = json.loads((ROOT / "data" / "projects.json").read_text(encoding="utf-8"))
        history = json.loads((ROOT / "data" / "history.json").read_text(encoding="utf-8"))
        max_native = max((float(p["score"]) for p in projects if p.get("track") == "native"), default=0.0)
        max_fast = max((float(p["score"]) for p in projects if p.get("track") == "fast_track"), default=0.0)
        if not history or abs(float(history[-1]["native"]) - max_native) > 0.05 or abs(float(history[-1]["fast"]) - max_fast) > 0.05:
            print("ABORT [Freshness Gate]: data/history.json last entry does not match live track leaders in data/projects.json.", file=sys.stderr)
            sys.exit(3)

    ts = str(meta.get("last_updated_utc") or "")[:16].replace("T", " ") + "Z"
    latest_title = str((changelog[0].get("title") if changelog else "") or "snapshot update").strip()
    if len(latest_title) > 88:
        latest_title = latest_title[:85].rstrip() + "..."
    commit_msg = custom_msg or f"Update MetalWatch-VI ({ts}): {latest_title}"

    if dry_run:
        st = run(["git", "status", "-s"], capture=True)
        print("DRY RUN OK — All gates passed.")
        print("Commit message:", commit_msg)
        print(st.stdout.strip() or "(working tree clean)")
        return

    # 5. Stage only safe tracked paths (never staging briefing_ia.md or radar_latest.md)
    existing_paths = [p for p in TRACKED_PATHS if (ROOT / p).exists()]
    run(["git", "add", "--"] + existing_paths)
    for forbidden in FORBIDDEN_TEMP:
        run(["git", "reset", "-q", "HEAD", "--", forbidden], check=False)

    diff_check = run(["git", "diff", "--cached", "--quiet"], check=False)
    if diff_check.returncode == 0:
        print("Nothing to publish (no staged changes).")
        return

    run(["git", "status", "-s"])
    run(["git", "commit", "-m", commit_msg])
    run(["git", "push"])
    print("Published OK. GitHub Actions (.github/workflows/indexnow.yml) will auto-ping IndexNow once Pages finishes building.")


if __name__ == "__main__":
    main()
