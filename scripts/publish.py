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
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRACKED_PATHS = [
    ".github",
    "README.md",
    "data",
    "docs",
    "ops/MEMORY.md",
    "ops/PROMPT_EDITOR.md",
    "ops/WORKFLOW.md",
    "ops/inbox.md",
    "ops/runs",
    "scripts",
    "tools",
]
FORBIDDEN_TEMP = {"briefing_ia.md", "radar_latest.md"}
RE_FORBIDDEN_DISTRIBUTION = re.compile(
    r"(magnet:\?|fitgirl-repacks\.site|dodi-repacks|1337x\.|rutracker\.org|"
    r"mega\.nz/|pixeldrain\.com/|gofile\.io/|mediafire\.com/|1fichier\.com/)",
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
        ROOT / "docs" / "api" / "v1" / "latest.json",
    ]
    scan_files.extend((ROOT / "data").glob("*.json"))
    scan_files.extend((ROOT / "docs").rglob("*.html"))
    hits = []
    for p in scan_files:
        if not p.exists():
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        m = RE_FORBIDDEN_DISTRIBUTION.search(txt)
        if m:
            hits.append(f"{p.relative_to(ROOT)}: matched '{m.group(0)}'")
    if hits:
        print("ABORT [Anti-DMCA Tripwire]: forbidden download/repack link detected:", file=sys.stderr)
        for h in hits:
            print("  -", h, file=sys.stderr)
        sys.exit(2)


def main():
    args = sys.argv[1:]
    dry_run = "--dry-run" in args
    msg_args = [a for a in args if a != "--dry-run"]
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

    # 3. Anti-DMCA distribution tripwire & MEMORY.md hygiene check
    check_anti_dmca()
    mem_path = ROOT / "ops" / "MEMORY.md"
    if mem_path.exists():
        mem_lines = len(mem_path.read_text(encoding="utf-8").splitlines())
        if mem_lines > 100:
            print(f"WARN: ops/MEMORY.md has {mem_lines} lines (>100 target).")

    # 4. Build default commit message from meta.json + latest changelog title
    meta = json.loads((ROOT / "data" / "meta.json").read_text(encoding="utf-8"))
    changelog = json.loads((ROOT / "data" / "changelog.json").read_text(encoding="utf-8"))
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
