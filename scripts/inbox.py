"""Merge Clipper captures from stdin, keeping complete records in their source sections."""

import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

if __package__:
    from .clean_room import clean_radar_text
else:
    from clean_room import clean_radar_text


CAPTURE_TITLE = "# MetalWatch-VI Manual Radar Capture"


def parse_capture(text):
    """Return the preamble and (heading, records) pairs shared by merge and briefing."""
    preamble, sections = [], []
    for line in text.splitlines():
        if line.startswith("## "):
            sections.append((line, []))
        elif not sections:
            preamble.append(line)
        elif line.startswith("- **"):
            sections[-1][1].append([line])
        elif sections[-1][1]:
            if line.strip():
                sections[-1][1][-1].append(line)
        elif line.strip():
            # Keep manual notes preceding the first capture under their source.
            sections[-1][1].append([line])
    return preamble, sections


def record_key(block):
    # The source URL ends the heading. A nested link can be shared by unrelated posts.
    urls = re.findall(r"https?://[^\s<>]+", block[0], re.I)
    if urls:
        try:
            url = urlsplit(urls[-1].rstrip(").,"))
            host = (url.hostname or "").removeprefix("www.")
            if host in {"twitter.com", "mobile.twitter.com", "mobile.x.com"}:
                host = "x.com"
            if host in {"old.reddit.com", "new.reddit.com"}:
                host = "reddit.com"
            tracking = {"utm_source", "utm_campaign", "utm_medium", "utm_content", "utm_term"}
            if host in {"x.com", "reddit.com"}:
                tracking.update({"s", "t", "ref", "ref_source", "share_id"})
            query = tuple(sorted((k, v) for k, v in parse_qsl(url.query, keep_blank_values=True)
                                 if k.lower() not in tracking))
            fragment = url.fragment if host == "github.com" else ""
            if host:
                return ("url", host, url.path.rstrip("/"), query, fragment)
        except ValueError:
            pass
    return ("text", clean_radar_text(" ".join(" ".join(block).split())))


def merge_captures(existing, incoming):
    """Keep the first complete occurrence and recompute section and basket totals."""
    old_header, old_sections = parse_capture(existing)
    header, sections = parse_capture(incoming)
    if not any(records for _, records in sections):
        return existing
    groups, seen = {}, set()
    for title, records in old_sections + sections:
        name = re.sub(r"\s*\(\d+\)\s*$", "", title).strip()
        group = groups.setdefault(name, [])
        for block in records:
            key = record_key(block)
            if key not in seen:
                seen.add(key)
                group.append(block)

    out = [re.sub(r"(\*\*Items:\*\*\s*)\d+", rf"\g<1>{len(seen)}", line) for line in header]
    out.extend(line for line in old_header if line.strip() and line not in header
               and not line.startswith((CAPTURE_TITLE, "- **Capturado (UTC):**", "- **Política:**", "*(0 pending"))
               and not re.match(r"^\*\(.*\)\*$", line.strip()))
    for name, records in groups.items():
        if out and out[-1].strip():
            out.append("")
        out.append(f"{name} ({len(records)})")
        for block in records:
            out.extend(block)
    return clean_radar_text("\n".join(out).rstrip() + "\n")


def main():
    incoming = sys.stdin.read()
    if not incoming.startswith(CAPTURE_TITLE):
        return
    path = Path(__file__).resolve().parents[1] / "ops" / "inbox.md"
    path.parent.mkdir(exist_ok=True)
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    merged = merge_captures(old, incoming)
    if merged == old:
        return
    if old:
        archive = Path.home() / "metalwatch-archive"
        archive.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        with (archive / f"inbox_{stamp}.md").open("xb") as backup:
            backup.write(path.read_bytes())
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
        tmp.write(merged)
    Path(tmp.name).replace(path)
    print("Cesta actualizada en ops/inbox.md.")


if __name__ == "__main__":
    main()
