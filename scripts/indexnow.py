#!/usr/bin/env python3
"""
Account-less IndexNow URL submission for MetalWatch-VI (Bing, Copilot, DuckDuckGo, Yandex).
Reads canonical URLs directly from docs/sitemap.xml (single source of truth).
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
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
META_PATH = os.path.join(ROOT, "data", "meta.json")
SITEMAP_PATH = os.path.join(ROOT, "docs", "sitemap.xml")
ENDPOINT = "https://api.indexnow.org/indexnow"
SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


def load_sitemap_urls(sitemap_path, site_root, expected_host):
    if not os.path.isfile(sitemap_path):
        print(f"ERROR: {sitemap_path} missing. Run python3 scripts/build.py first.", file=sys.stderr)
        sys.exit(1)
    try:
        tree = ET.parse(sitemap_path)
    except ET.ParseError as e:
        print(f"ERROR: Invalid XML in {sitemap_path}: {e}", file=sys.stderr)
        sys.exit(1)

    root = tree.getroot()
    prefix = site_root + "/"
    urls = []
    seen = set()
    for elem in root.iter():
        if elem.tag == f"{SITEMAP_NS}loc" or elem.tag == "loc":
            loc = (elem.text or "").strip()
            if not loc:
                continue
            parsed_loc = urllib.parse.urlparse(loc)
            if parsed_loc.netloc != expected_host or not loc.startswith(prefix):
                print(f"ERROR: Unexpected sitemap URL outside {prefix}: {loc}", file=sys.stderr)
                sys.exit(1)
            if loc not in seen:
                seen.add(loc)
                urls.append(loc)

    if not urls:
        print(f"ERROR: No <loc> URLs found in {sitemap_path}.", file=sys.stderr)
        sys.exit(1)
    return urls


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
    url_list = load_sitemap_urls(SITEMAP_PATH, site_root, host)

    payload = {
        "host": host,
        "key": key,
        "keyLocation": key_location,
        "urlList": url_list,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    if dry_run:
        print(f"DRY RUN - POST {ENDPOINT} ({len(url_list)} URLs from docs/sitemap.xml)")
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
            print(f"IndexNow OK: HTTP {status} ({len(url_list)} URLs submitted){(' - ' + resp_body) if resp_body else ''}")
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace").strip()
        print(f"IndexNow HTTP {e.code}: {err_body}", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"IndexNow network error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
