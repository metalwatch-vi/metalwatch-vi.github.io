#!/usr/bin/env python3
"""
Account-less IndexNow URL submission for MetalWatch-VI (Bing, Copilot, DuckDuckGo, Yandex).
Python 3.9+ stdlib only. Run after pushing updated docs/ to GitHub Pages.
Usage:
  python3 scripts/indexnow.py --dry-run
  python3 scripts/indexnow.py
"""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
META_PATH = os.path.join(ROOT, "data", "meta.json")
ENDPOINT = "https://api.indexnow.org/indexnow"
SUPPORTED_LANGS = ("en", "es", "fr", "de", "pt")
CHIP_HUBS = ("m1", "m2", "m3", "m4", "m5")


def main():
    dry_run = "--dry-run" in sys.argv[1:]
    with open(META_PATH, "r", encoding="utf-8") as f:
        meta = json.load(f)

    site_root = str(meta["site_url"]).rstrip("/")
    key = str(meta.get("indexnow_key") or "").strip()
    if not key:
        print("ERROR: indexnow_key missing in data/meta.json. Run python3 scripts/build.py first.", file=sys.stderr)
        sys.exit(1)

    parsed = urllib.parse.urlparse(site_root)
    host = parsed.netloc
    key_location = f"{site_root}/{key}.txt"
    url_list = [f"{site_root}/" if lc == "en" else f"{site_root}/{lc}/" for lc in SUPPORTED_LANGS] + [f"{site_root}/{ck}/" for ck in CHIP_HUBS]

    payload = {
        "host": host,
        "key": key,
        "keyLocation": key_location,
        "urlList": url_list,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    if dry_run:
        print("DRY RUN — POST", ENDPOINT)
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return

    req = urllib.request.Request(
        ENDPOINT,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "MetalWatch-VI-IndexNow/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            status = resp.getcode()
            resp_body = resp.read().decode("utf-8", errors="replace").strip()
            print(f"IndexNow OK: HTTP {status} ({len(url_list)} URLs submitted){(' — ' + resp_body) if resp_body else ''}")
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace").strip()
        print(f"IndexNow HTTP {e.code}: {err_body}", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"IndexNow network error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
