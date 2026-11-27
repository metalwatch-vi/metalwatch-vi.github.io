#!/usr/bin/env python3
"""
MetalWatch-VI real-time radar (100% Python 3.9+ stdlib, zero external deps).
Reads tracked repos from data/*.json, fetches GitHub (ETag 304 + real comment snippets),
PortWatch live tracker.json, git.gtahub.st fallback, and ops/inbox.md.
Outputs radar_latest.md + zero-amnesia briefing_ia.md (auto-copied via pbcopy).

Uso:
  python3 scripts/radar.py 10 --discover
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
OPS_DIR = os.path.join(ROOT, "ops")
HOME = os.path.expanduser("~")
CACHE_FILE = os.path.join(HOME, ".metalwatch_cache.json")
TOKEN_FILE = os.path.join(HOME, ".watch_mac_token")
REQUEST_DELAY = 0.2

# Keep monitoring upstream/reference PC repos even when pc_refs.json holds Top 4 mixed public+private builds
UPSTREAM_WATCH_REPOS = [
    "Marvisak/VIctory",
    "avatarmanz/VIctory-7900XTX",
    "xcl-dev/xcl",
]
KNOWN_404_MIRRORS = [
    "codec-d/cool_fox",
]
# Core Mac repos monitored directly via /forks because GitHub code search omits forks by default
CORE_MAC_FORK_PARENTS = (
    "pragyaangaur/VIctory-macOS",
    "LakshanSivakumar/Native-Victory-macOS",
    "paveledits/ScarlettMac",
    "ranveersoni98/Xenora",
)
BOT_LOGINS = {"coderabbitai", "github-actions", "dependabot", "renovate", "mergify"}


def is_bot_login(login):
    """Return True for automated CI/review bots so comment slots keep human benchmark reports."""
    low = str(login or "").strip().lower()
    return bool(low) and (low.endswith("[bot]") or low in BOT_LOGINS)


def is_github_slug(val):
    """Return True only for valid 'owner/repo' GitHub slugs (excludes private descriptive labels)."""
    if not isinstance(val, str):
        return False
    s = val.strip()
    return "/" in s and " " not in s and "·" not in s and len(s.split("/")) == 2


def save_json_atomic(path, obj):
    """Write JSON atomically via temp file + os.replace so interrupted runs never corrupt data/*.json."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def get_token():
    for env_key in ("GITHUB_TOKEN", "GH_TOKEN"):
        val = os.environ.get(env_key)
        if val and val.strip():
            return val.strip()
    if os.path.exists(TOKEN_FILE):
        try:
            saved = open(TOKEN_FILE, "r", encoding="utf-8").read().strip()
            if saved:
                return saved
        except Exception:
            pass
    try:
        res = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=4)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        pass
    return None


def load_json_safe(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_cache(cache):
    """Persist only valid {etag, data, ts} entries; drops legacy v2 wrapper keys safely."""
    try:
        valid = [
            (k, v)
            for k, v in cache.items()
            if isinstance(v, dict) and "etag" in v and "data" in v
        ]
        items = sorted(valid, key=lambda kv: kv[1].get("ts", 0), reverse=True)[:200]
        tmp = CACHE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dict(items), f)
        os.replace(tmp, CACHE_FILE)
    except Exception:
        pass


def parse_iso(ts):
    if not ts:
        return None
    ts = re.sub(r"\.\d+", "", str(ts).strip())
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(ts).astimezone(timezone.utc)
    except Exception:
        return None


def time_ago(dt, now):
    if not dt:
        return "?"
    secs = max(0, int((now - dt).total_seconds()))
    if secs < 60:
        return f"hace {secs}s"
    mins = secs // 60
    if mins < 60:
        return f"hace {mins}m"
    hrs = mins / 60.0
    if hrs < 48:
        return f"hace {hrs:.1f}h"
    return f"hace {int(hrs // 24)}d"


def clean(text, limit=220):
    if not text:
        return ""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"```.*?```", "[code]", text, flags=re.S)
    text = re.sub(r"\s+", " ", text).strip()
    return (text[: limit - 1].rstrip() + "…") if len(text) > limit else text


def get_header(headers, name):
    target = name.lower()
    for k, v in headers.items():
        if k.lower() == target:
            return v
    return None


def fetch_json(url, headers, cache=None, use_cache=True, timeout=18):
    req_headers = dict(headers)
    cached = cache.get(url) if (use_cache and cache is not None) else None
    if cached and cached.get("etag"):
        req_headers["If-None-Match"] = cached["etag"]
    time.sleep(REQUEST_DELAY)
    req = urllib.request.Request(url, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            r_headers = dict(resp.headers)
            if use_cache and cache is not None:
                etag = get_header(r_headers, "ETag")
                if etag:
                    cache[url] = {"etag": etag, "data": data, "ts": time.time()}
            return resp.status, data, r_headers, False
    except urllib.error.HTTPError as e:
        r_headers = dict(e.headers)
        if e.code == 304 and cached is not None:
            cached["ts"] = time.time()
            return 304, cached["data"], r_headers, True
        raw = e.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw)
        except Exception:
            data = {"message": raw[:180]}
        return e.code, data, r_headers, False
    except Exception as e:
        return 0, {"message": str(e)}, {}, False


def check_gtahub(slug, since_dt, now):
    owner, repo = slug.split("/", 1)
    urls = [
        f"https://git.gtahub.st/api/v1/repos/{owner}/{repo}",
        f"https://git.gtahub.st/api/v1/repos/github/{owner}--{repo}",
    ]
    headers = {"User-Agent": "MetalWatch-VI/1.0"}
    last_err = "not found"
    for base in urls:
        code, info, _, _ = fetch_json(base, headers, use_cache=False, timeout=25)
        if code == 200 and isinstance(info, dict):
            c_code, commits, _, _ = fetch_json(f"{base}/commits?limit=20", headers, use_cache=False, timeout=25)
            lines = [f"- Mirror live: `{base.replace('/api/v1/repos/', '/')}`"]
            if c_code == 200 and isinstance(commits, list):
                recent = []
                for c in commits:
                    co = c.get("commit") or {}
                    dt = parse_iso((co.get("committer") or {}).get("date") or (co.get("author") or {}).get("date"))
                    if dt and dt >= since_dt:
                        sha = (c.get("sha") or "")[:7]
                        msg = clean((co.get("message") or "").splitlines()[0], 130)
                        recent.append(f"  - `{sha}` ({time_ago(dt, now)}) **{msg}**")
                lines.extend(recent if recent else ["  - Sin commits nuevos en el mirror en esta ventana."])
            return True, lines, "OK"
        last_err = f"HTTP {code}: {info.get('message', '')}" if isinstance(info, dict) else f"HTTP {code}"
    return False, [f"- Mirror check failed ({last_err})"], last_err


def inspect_github_repo(slug, since_dt, now, gh_headers, cache, gh_stats, gtahub_stats, include_comments=True):
    out = [f"### `{slug}`"]
    code, info, rh, hit = fetch_json(f"https://api.github.com/repos/{slug}", gh_headers, cache=cache)
    gh_stats["rem"] = get_header(rh, "X-RateLimit-Remaining") or gh_stats["rem"]
    if hit:
        gh_stats["hits"] += 1

    if code in (404, 451):
        gh_stats["known_or_gone"].append(f"{slug} (HTTP {code})")
        out.append(f"⚠️ GitHub HTTP {code} — comprobando `git.gtahub.st`:")
        ok, m_lines, m_status = check_gtahub(slug, since_dt, now)
        gtahub_stats["checks"] += 1
        if not ok:
            gtahub_stats["errors"].append(f"{slug}: {m_status}")
        out.extend(m_lines)
        return out

    if code not in (200, 304) or not isinstance(info, dict):
        msg = info.get("message", "error") if isinstance(info, dict) else str(info)
        gh_stats["errors"].append(f"{slug} HTTP {code}: {msg}")
        out.append(f"⚠️ Error GitHub HTTP {code}: {msg}")
        return out

    gh_stats["ok"] += 1
    stars = info.get("stargazers_count", 0)
    pushed_dt = parse_iso(info.get("pushed_at"))
    out.append(f"⭐ {stars} · último push: **{time_ago(pushed_dt, now)}**")

    sections = []

    # 1. Commits (solo si hubo push en ventana)
    if pushed_dt and pushed_dt >= (since_dt - timedelta(minutes=5)):
        c_code, commits, rh, hit = fetch_json(
            f"https://api.github.com/repos/{slug}/commits?per_page=30&page=1", gh_headers, cache=cache
        )
        gh_stats["rem"] = get_header(rh, "X-RateLimit-Remaining") or gh_stats["rem"]
        if hit:
            gh_stats["hits"] += 1
        if c_code in (200, 304) and isinstance(commits, list):
            gh_stats["ok"] += 1
            c_lines = []
            for c in commits:
                co = c.get("commit") or {}
                dt = parse_iso((co.get("committer") or {}).get("date") or (co.get("author") or {}).get("date"))
                if not dt or dt < since_dt:
                    continue
                sha = (c.get("sha") or "")[:7]
                lines_msg = (co.get("message") or "").strip().splitlines()
                title = clean(lines_msg[0] if lines_msg else "(no msg)", 135)
                author = (c.get("author") or {}).get("login") or (co.get("author") or {}).get("name") or "?"
                c_lines.append(f"- `{sha}` ({time_ago(dt, now)}) **{title}** — *{author}*")
            if c_lines:
                sections.append(f"**Commits ({len(c_lines)}):**\n" + "\n".join(c_lines[:20]))

    # 2. Issues & PRs (1 sola página, nunca paginar miles)
    i_url = f"https://api.github.com/repos/{slug}/issues?state=all&sort=updated&direction=desc&per_page=30&page=1"
    i_code, issues, rh, hit = fetch_json(i_url, gh_headers, cache=cache)
    gh_stats["rem"] = get_header(rh, "X-RateLimit-Remaining") or gh_stats["rem"]
    if hit:
        gh_stats["hits"] += 1
    if i_code in (200, 304) and isinstance(issues, list):
        gh_stats["ok"] += 1
        pr_lines, is_lines = [], []
        for it in issues:
            udt = parse_iso(it.get("updated_at"))
            if not udt or udt < since_dt:
                continue
            cdt = parse_iso(it.get("created_at"))
            num = it.get("number")
            title = clean(it.get("title") or "", 135)
            user = (it.get("user") or {}).get("login", "?")
            is_pr = "pull_request" in it
            if is_pr and (it.get("pull_request") or {}).get("merged_at"):
                st = "MERGED"
            else:
                st = (it.get("state") or "?").upper()
            tag = "NEW " if (cdt and cdt >= since_dt) else ""
            body = clean(it.get("body") or "", 180)
            line = f"- {tag}**#{num} [{st}]** ({time_ago(udt, now)}) **{title}** — *{user}*"
            if body and cdt and cdt >= since_dt:
                line += f" · _{body}_"
            (pr_lines if is_pr else is_lines).append(line)
        if pr_lines:
            sections.append(f"**PRs ({len(pr_lines)}):**\n" + "\n".join(pr_lines[:18]))
        if is_lines:
            sections.append(f"**Issues ({len(is_lines)}):**\n" + "\n".join(is_lines[:15]))

    # 3. Comentarios reales en Issues/PRs (donde salen FPS, chips y logs)
    if include_comments:
        cm_url = f"https://api.github.com/repos/{slug}/issues/comments?sort=updated&direction=desc&per_page=25&page=1"
        cm_code, comments, rh, hit = fetch_json(cm_url, gh_headers, cache=cache)
        gh_stats["rem"] = get_header(rh, "X-RateLimit-Remaining") or gh_stats["rem"]
        if hit:
            gh_stats["hits"] += 1
        if cm_code in (200, 304) and isinstance(comments, list):
            gh_stats["ok"] += 1
            cm_lines = []
            for cm in comments:
                user = (cm.get("user") or {}).get("login", "?")
                if is_bot_login(user):
                    continue
                dt = parse_iso(cm.get("updated_at") or cm.get("created_at"))
                if not dt or dt < since_dt:
                    continue
                issue_num = (cm.get("issue_url") or "").rstrip("/").split("/")[-1]
                body = clean(cm.get("body") or "", 220)
                if body:
                    cm_lines.append(f"- **#{issue_num}** ({time_ago(dt, now)}, *{user}*): {body}")
            if cm_lines:
                sections.append(f"**Comentarios recientes ({len(cm_lines)}):**\n" + "\n".join(cm_lines[:18]))

    if sections:
        out.extend(sections)
    else:
        out.append("_Sin actividad en esta ventana._")
    return out


def _parse_num(val):
    """Parse an int/float or percentage string like '91.3%' into float; return None otherwise."""
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        cleaned = val.strip().rstrip("%").strip()
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def _extract_portwatch_score(entry, weights=None):
    """
    Compute or extract the exact PortWatch VI rubric score from a tracker.json effort.
    Why: PortWatch tracker.json does NOT publish a precomputed scalar `score`; it publishes
    `gta` ({loads, boots, menu, world, playable, story, render, fps, stability}) and
    `groundwork` ({loader, shaders, graphics, proven}). Never inspect `stats` (GitHub
    stars/forks/issues), which previously caused bogus 100.0% / 50.5% averages.
    """
    if not isinstance(entry, dict):
        return None

    # 1. Exact PortWatch `gta` + `groundwork` rubric (primary live schema)
    gta = entry.get("gta")
    if isinstance(gta, dict):
        playable = _parse_num(gta.get("playable")) or 0.0
        if playable >= 1.0:
            story = max(0.0, min(1.0, _parse_num(gta.get("story")) or 0.0))
            render = max(0.0, min(1.0, _parse_num(gta.get("render")) or 0.0))
            fps = max(0.0, min(1000.0, _parse_num(gta.get("fps")) or 0.0))
            stability = max(0.0, min(1.0, _parse_num(gta.get("stability")) or 0.0))
            raw = 50.0 + 17.5 * story + 12.5 * render + 10.0 * min(fps / 30.0, 1.0) + 10.0 * stability
            return round(raw + 1e-9, 1)

        loads = _parse_num(gta.get("loads")) or 0.0
        boots = _parse_num(gta.get("boots")) or 0.0
        menu = _parse_num(gta.get("menu")) or 0.0
        world = _parse_num(gta.get("world")) or 0.0
        if loads > 0.0:
            return round(10.0 * (loads + boots + menu + world + playable) + 1e-9, 1)

    gw = entry.get("groundwork")
    if isinstance(gw, dict):
        loader = max(0.0, min(1.0, _parse_num(gw.get("loader")) or 0.0))
        shaders = max(0.0, min(1.0, _parse_num(gw.get("shaders") if "shaders" in gw else gw.get("shader")) or 0.0))
        graphics = max(0.0, min(1.0, _parse_num(gw.get("graphics")) or 0.0))
        proven = max(0.0, min(1.0, _parse_num(gw.get("proven")) or 0.0))
        return round(min(10.0, 2.0 * loader + 2.8 * shaders + 3.2 * graphics + 2.0 * proven) + 1e-9, 1)

    # 2. Fallback for alternate flat/nested score keys (never `stats`)
    scalar_keys = (
        "score", "totalScore", "total_score", "overallScore", "overall_score",
        "overall", "total", "pct", "percent", "percentage", "completion",
        "rating", "weightedScore", "finalScore",
    )
    for k in scalar_keys:
        num = _parse_num(entry.get(k))
        if num is not None:
            return num

    nested_keys = ("scores", "score", "metrics", "progress", "rating")
    agg_keys = ("total", "overall", "composite", "weighted", "score", "average", "avg", "pct", "percent", "value")
    for container_key in nested_keys:
        sub = entry.get(container_key)
        if not isinstance(sub, dict):
            continue
        for ak in agg_keys:
            num = _parse_num(sub.get(ak))
            if num is not None:
                return num

    return None


def _first_str(entry, keys):
    for k in keys:
        val = entry.get(k)
        if isinstance(val, (str, int, float)) and not isinstance(val, bool):
            s = str(val).strip()
            if s:
                return s
    return ""


def _is_macos_entry(entry):
    """Filter out Apple Silicon / macOS entries when building the x86-64 PC Ceiling Top 4."""
    blob = " ".join(
        str(entry.get(k) or "")
        for k in ("name", "title", "repo", "slug", "platform", "os", "target", "notes", "summary", "badge")
    ).lower()
    return any(tok in blob for tok in ("macos", "apple silicon", "scarlettmac", "macbox", "xcl-mac", "xenora", "xsxemu", "native-victory"))


def _is_mac_or_ps5_lead(entry):
    """Rescue macOS/Apple Silicon/PS5 leads present in PortWatch tracker.json without extra HTTP calls."""
    blob = " ".join(
        str(entry.get(k) or "")
        for k in ("name", "title", "repo", "slug", "platform", "os", "target", "notes", "summary", "badge", "url", "link")
    ).lower()
    return any(
        tok in blob
        for tok in (
            "macos", "apple silicon", "metal", "scarlettmac", "macbox", "xcl-mac",
            "xenora", "xsxemu", "native-victory", "ps5", "kyty", "ppsa38500", "moltenvk",
        )
    )


def _make_initials(name):
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", str(name or "")) if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    clean_name = "".join(parts)
    return (clean_name[:2] or "PC").upper()


def _format_pct_or_str(val):
    if val is None or val == "":
        return "—"
    num = _parse_num(val)
    if num is not None:
        return f"{round(num * 100) if num <= 1.0 else round(num)}%"
    return str(val).strip()


def _format_gpu(raw_gpu, existing_gpu=""):
    """PortWatch stores `gpu` as a list like ['AMD'] or None; keep richer existing model if same vendor."""
    if isinstance(raw_gpu, list):
        vendors = [str(x).strip() for x in raw_gpu if str(x).strip()]
        joined = ", ".join(vendors)
    elif isinstance(raw_gpu, str):
        joined = raw_gpu.strip()
    else:
        joined = ""
    if existing_gpu:
        if not joined or any(v.lower() in existing_gpu.lower() for v in joined.split(",")):
            return existing_gpu
    return joined or existing_gpu or "PC GPU"


def _normalize_pc_top4_entry(entry, score_val, is_private_flag, existing_by_name):
    """Normalize a PortWatch public or private effort into MetalWatch's data/pc_refs.json schema."""
    raw_name = _first_str(entry, ("name", "author", "title", "id")) or _first_str(entry, ("repo", "slug")).split("/")[-1] or "Unknown"
    existing = existing_by_name.get(raw_name.lower(), {})

    raw_repo = _first_str(entry, ("repo", "slug"))
    is_priv = bool(
        is_private_flag
        or entry.get("private")
        or entry.get("isPrivate")
        or not raw_repo
        or (raw_repo and not is_github_slug(raw_repo))
    )
    repo_label = raw_repo if (raw_repo and not is_priv) else (
        existing.get("repo") or "Private code · tracked by PortWatch"
    )

    if not is_priv and is_github_slug(repo_label):
        url = f"https://github.com/{repo_label}"
    else:
        link = _first_str(entry, ("link",))
        if link and link.startswith("http"):
            url = link
        elif link:
            url = f"https://portwatch-vi.xyz/{link.lstrip('/')}"
        else:
            url = existing.get("url") or "https://portwatch-vi.xyz/"

    gta = entry.get("gta") if isinstance(entry.get("gta"), dict) else {}
    metrics = entry.get("metrics") if isinstance(entry.get("metrics"), dict) else {}
    perf = entry.get("performance") if isinstance(entry.get("performance"), dict) else {}
    scores_obj = entry.get("scores") if isinstance(entry.get("scores"), dict) else {}

    fps_num = _parse_num(gta.get("fps"))
    if fps_num is not None and fps_num > 0:
        fps_int_str = str(int(fps_num)) if fps_num.is_integer() else f"{fps_num:.1f}"
        if existing.get("fps", "").startswith(fps_int_str + " FPS"):
            fps = existing["fps"]
        else:
            fps = f"{fps_int_str} FPS avg"
    else:
        fps = (
            _first_str(entry, ("fps", "avgFps", "avg_fps", "fpsLabel", "perf"))
            or _first_str(metrics, ("fps", "avgFps", "avg_fps"))
            or _first_str(perf, ("fps", "avgFps", "label"))
            or existing.get("fps")
            or "—"
        )
        if fps and fps.replace(".", "", 1).isdigit():
            fps = f"{fps} FPS avg"

    gpu = _format_gpu(entry.get("gpu"), existing_gpu=existing.get("gpu", ""))

    if is_priv:
        status = existing.get("status") or "No public code"
    else:
        status = "GitHub Public"

    playable_flag = (_parse_num(gta.get("playable")) or 0.0) >= 1.0 or score_val >= 50.0
    if playable_flag:
        milestone = "Playable · Private" if is_priv else "Playable · Public"
    else:
        milestone = _first_str(entry, ("milestone", "stage", "tier")) or "In progress"

    summary = _first_str(entry, ("summary", "notes", "description")) or existing.get("summary") or (
        f"PortWatch Top-4 {'private' if is_priv else 'public'} PC build ({round(score_val, 1)}% · {fps} on {gpu})."
    )

    ex_sub = existing.get("submetrics") if isinstance(existing.get("submetrics"), dict) else {}
    render_num = _parse_num(gta.get("render"))
    render_str = ex_sub.get("rendering") or (
        "Near console" if (render_num is not None and render_num >= 0.8)
        else ("Lit world" if (render_num is not None and render_num >= 0.5) else (f"{render_num:.2f}" if render_num is not None else "—"))
    )
    stab_num = _parse_num(gta.get("stability"))
    stab_str = ex_sub.get("stability") or (
        "Stable" if (stab_num is not None and stab_num >= 0.85)
        else ("Rare crash" if (stab_num is not None and stab_num >= 0.6) else (f"{stab_num:.2f}" if stab_num is not None else "Unknown"))
    )
    submetrics = {
        "story": _format_pct_or_str(gta.get("story") if "story" in gta else (scores_obj.get("story") or entry.get("story") or ex_sub.get("story"))),
        "rendering": render_str,
        "perf": fps.replace(" avg", "") if fps != "—" else "—",
        "stability": stab_str,
    }

    return {
        "name": raw_name,
        "initials": existing.get("initials") or _make_initials(raw_name),
        "repo": repo_label,
        "url": url,
        "score": round(float(score_val), 1),
        "milestone": milestone,
        "gpu": gpu,
        "fps": fps,
        "status": status,
        "summary": summary,
        "submetrics": submetrics,
    }


def _format_portwatch_lead(entry, score_val, source_bucket):
    """Format a rescued macOS/PS5 lead from tracker.json into a clean Markdown bullet."""
    name_or_repo = _first_str(entry, ("repo", "slug", "name", "title", "id")) or "?"
    sc_str = f"{score_val:.1f}%" if score_val is not None else "n/a"
    gta = entry.get("gta") if isinstance(entry.get("gta"), dict) else {}
    fps_num = _parse_num(gta.get("fps"))
    fps = f"{fps_num:g} FPS" if (fps_num is not None and fps_num > 0) else _first_str(entry, ("fps", "status", "milestone"))
    summary = clean(_first_str(entry, ("summary", "notes", "description", "badge")), 140)
    meta_bits = [part for part in (sc_str, fps, source_bucket) if part]
    suffix = f" — {summary}" if summary else ""
    return f"- **`{name_or_repo}`** ({' · '.join(meta_bits)}){suffix}"


def fetch_portwatch(cache, existing_pc_refs=None):
    """
    Fetch PortWatch tracker.json, compute exact rubric scores across public & private
    PC efforts, extract the ranked Top 4 PC Ceiling, and rescue Mac/PS5 leads at zero extra cost.
    """
    urls = [
        "https://portwatch-vi.xyz/data/tracker.json",
        "https://raw.githubusercontent.com/4lwayz/portwatch-vi/main/data/tracker.json",
    ]
    headers = {"User-Agent": "MetalWatch-VI/1.0"}
    existing_by_name = {
        str(r.get("name", "")).lower(): r for r in (existing_pc_refs or []) if isinstance(r, dict)
    }

    for url in urls:
        code, data, _, hit = fetch_json(url, headers, cache=cache, timeout=18)
        if code in (200, 304) and isinstance(data, (dict, list)):
            combined = []
            extra_buckets = []
            weights = None
            updated = "?"
            if isinstance(data, list):
                combined = [(p, bool(p.get("private") or not p.get("repo"))) for p in data if isinstance(p, dict)]
            else:
                meta_obj = data.get("meta") if isinstance(data.get("meta"), dict) else (
                    data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
                )
                updated = (
                    _first_str(data, ("updated", "updatedAt", "updated_at", "lastUpdated", "last_updated", "generatedAt", "generated_at", "timestamp", "date"))
                    or _first_str(meta_obj, ("updated", "updatedAt", "updated_at", "lastUpdated", "last_updated", "generatedAt", "timestamp", "date"))
                    or "?"
                )
                weights = data.get("weights") if isinstance(data.get("weights"), dict) else None
                for list_key in ("efforts", "projects", "ports", "entries", "items", "repos", "public", "publicBuilds"):
                    cand = data.get(list_key)
                    if isinstance(cand, list):
                        for p in cand:
                            if isinstance(p, dict):
                                is_p = bool(p.get("private") or p.get("isPrivate") or not p.get("repo"))
                                combined.append((p, is_p))
                for priv_key in ("private", "privateBuilds", "private_builds", "privateEfforts", "closed", "unofficial"):
                    cand = data.get(priv_key)
                    if isinstance(cand, list):
                        for p in cand:
                            if isinstance(p, dict):
                                combined.append((p, True))
                # Inspect watchlist/candidates/scout arrays without mixing them into the x86-64 PC Top 4
                for scout_key in ("watchlist", "candidates", "scout"):
                    cand = data.get(scout_key)
                    if isinstance(cand, list):
                        for p in cand:
                            if isinstance(p, dict):
                                extra_buckets.append((p, scout_key))

            # Collect macOS / Apple Silicon / PS5 leads across tracker.json (zero extra requests)
            lead_seen = set()
            mac_ps5_leads = []
            for p, is_priv in combined:
                if _is_mac_or_ps5_lead(p):
                    ident = (_first_str(p, ("id", "name", "repo", "slug")) or "").lower()
                    if ident and ident not in lead_seen:
                        lead_seen.add(ident)
                        sc = _extract_portwatch_score(p, weights=weights)
                        mac_ps5_leads.append(_format_portwatch_lead(p, sc, "private" if is_priv else "tracker"))
            for p, bucket in extra_buckets:
                if _is_mac_or_ps5_lead(p):
                    ident = (_first_str(p, ("id", "name", "repo", "slug")) or "").lower()
                    if ident and ident not in lead_seen:
                        lead_seen.add(ident)
                        sc = _extract_portwatch_score(p, weights=weights)
                        mac_ps5_leads.append(_format_portwatch_lead(p, sc, bucket))

            # Deduplicate by name/repo and exclude Apple Silicon entries from x86-64 PC Top 4
            seen_keys = set()
            scored = []
            for p, is_priv in combined:
                if _is_macos_entry(p):
                    continue
                ident = (_first_str(p, ("id", "name", "repo", "slug")) or "").lower()
                if not ident or ident in seen_keys:
                    continue
                seen_keys.add(ident)
                sc = _extract_portwatch_score(p, weights=weights)
                scored.append((p, sc, is_priv))

            ranked = sorted(
                scored,
                key=lambda item: item[1] if item[1] is not None else -1.0,
                reverse=True,
            )

            lines = [f"PortWatch timestamp: `{updated}` (source: `{url}`)"]
            top4_sync = []
            if ranked:
                lines.append("| # | Project / Repo | Score | FPS / Milestone | Status |")
                lines.append("| --- | --- | --- | --- | --- |")
                shown = 0
                for idx, (p, score_val, is_priv) in enumerate(ranked, 1):
                    repo_or_name = _first_str(p, ("repo", "slug", "name", "title", "id")) or "?"
                    score_str = f"{score_val:.1f}%" if score_val is not None else "?%"
                    gta = p.get("gta") if isinstance(p.get("gta"), dict) else {}
                    fps_num = _parse_num(gta.get("fps"))
                    fps = (f"{int(fps_num) if fps_num.is_integer() else fps_num} FPS" if (fps_num is not None and fps_num > 0) else "")
                    ms = "Playable" if ((_parse_num(gta.get("playable")) or 0.0) >= 1.0) else (_first_str(p, ("milestone", "stage", "tier")) or "")
                    st = "private" if is_priv else (_first_str(p, ("status", "visibility")) or "public")
                    is_key = any(k in repo_or_name.lower() for k in ("marvisak/victory", "xcl-dev/xcl", "avatarmanz"))
                    if shown < 6 or is_key:
                        fps_ms = " · ".join(part for part in (fps, ms) if part)
                        lines.append(f"| {idx} | `{repo_or_name}` | **{score_str}** | {fps_ms} | {st} |")
                        shown += 1
                    if len(top4_sync) < 4 and score_val is not None and score_val > 50.0:
                        top4_sync.append(_normalize_pc_top4_entry(p, score_val, is_priv, existing_by_name))

            return ("CACHE 304" if hit else "OK"), lines, top4_sync, updated, mac_ps5_leads
    return "ERROR", ["_No se pudo leer PortWatch tracker.json._"], [], "?", []


def build_private_signal_queries(since_dt):
    """Build 2 domain-scoped GitHub issue search queries so unrelated repos are excluded."""
    date_str = since_dt.strftime("%Y-%m-%d")
    return [
        (
            "Mac Private Fork Signals",
            f'("halfwave50" OR "Solarthis" OR "64bitmango" OR "arnaldocarpi") '
            f'(VIctory OR macOS OR Metal OR D3DMetal OR "Apple Silicon" OR Series) updated:>={date_str}',
        ),
        (
            "PS5 Private Fork Signals",
            f'("Shadowdog" OR "PPSA38500" OR "Axellito" OR "AnyPS5" OR "Frozzy") '
            f'(PS5 OR Kyty OR KytyPS5 OR MoltenVK OR Metal OR macOS OR VI) updated:>={date_str}',
        ),
    ]


def scan_private_fork_signals(private_watch, fetched_text_blocks, since_dt, now, gh_headers, cache):
    """
    Detect mentions of private/unlisted Apple Silicon, PS5, and tech lead keywords across:
      1) ALL already-fetched commit/PR/issue/comment lines from tracked repos (zero extra API cost)
      2) 2 domain-scoped ETag-cached GitHub issue/PR searches (Mac private & PS5 private).
    """
    apple_kw = private_watch.get("apple_silicon_private") or []
    ps5_kw = private_watch.get("ps5_private") or []
    tech_kw = private_watch.get("apple_silicon_tech_leads") or []
    all_kw = list(dict.fromkeys(apple_kw + ps5_kw + tech_kw))
    out = []

    # 1. Local scan of fetched repo activity across ALL keywords (no truncation)
    local_hits = []
    for slug, block_lines in fetched_text_blocks:
        for line in block_lines:
            if not line.startswith("-"):
                continue
            low = line.lower()
            matched = [kw for kw in all_kw if re.search(rf"\b{re.escape(kw.lower())}\b", low)]
            if matched:
                local_hits.append(f"- `{slug}` ({', '.join(matched)}): {clean(line.lstrip('- '), 190)}")
    if local_hits:
        out.append("### Local Repo Comment/Issue Hits\n" + "\n".join(local_hits[:20]))

    # 2. 2 focused domain-qualified GitHub issue/PR searches (avoids unrelated repo false positives)
    for label, q in build_private_signal_queries(since_dt):
        url = "https://api.github.com/search/issues?" + urllib.parse.urlencode(
            {"q": q, "sort": "updated", "order": "desc", "per_page": 10}
        )
        code, data, _, _ = fetch_json(url, gh_headers, cache=cache)
        if code in (200, 304) and isinstance(data, dict):
            hits = []
            for item in data.get("items") or []:
                repo_url = item.get("repository_url") or ""
                repo_slug = "/".join(repo_url.rstrip("/").split("/")[-2:]) if "/" in repo_url else "?"
                num = item.get("number")
                title = clean(item.get("title") or "", 130)
                udt = parse_iso(item.get("updated_at"))
                hits.append(f"- `{repo_slug}` **#{num}** ({time_ago(udt, now)}): {title}")
            if hits:
                out.append(f"### {label}\n" + "\n".join(hits))

    return out if out else ["_Sin menciones nuevas de forks privados en esta ventana._"]


def build_discover_queries(since_dt):
    """Build GitHub repo search queries with fork:true so downstream forks are surfaced."""
    date_str = since_dt.strftime("%Y-%m-%d")
    return [
        (
            "Xbox / Mac / Metal (Forks)",
            f'fork:true (VIctory OR Scarlett OR XCL OR RDNA2 OR D3DMetal OR libmetalirconverter OR MetalFX OR Halfwave) '
            f'(macOS OR Metal OR "Apple Silicon" OR ARM64 OR GPTK) pushed:>={date_str}',
        ),
        (
            "PS5 / Mac / MoltenVK (Forks)",
            f'fork:true (KytyPS5 OR AnyPS5 OR PPSA38500 OR PS5) '
            f'(macOS OR Metal OR MoltenVK OR "Apple Silicon" OR ARM64) pushed:>={date_str}',
        ),
    ]


def check_mac_forks(since_dt, now, gh_headers, cache, known_lower):
    """
    Poll /forks?sort=newest on the 4 core Mac repos (ETag cached) to catch new forks
    hours before they appear on Reddit or X.
    """
    found = []
    seen = set()
    for parent in CORE_MAC_FORK_PARENTS:
        url = f"https://api.github.com/repos/{parent}/forks?sort=newest&per_page=15"
        code, forks, _, _ = fetch_json(url, gh_headers, cache=cache)
        if code in (200, 304) and isinstance(forks, list):
            for item in forks:
                if not isinstance(item, dict):
                    continue
                full = item.get("full_name", "")
                if not full or full.lower() in known_lower or full.lower() in seen:
                    continue
                pdt = parse_iso(item.get("pushed_at"))
                stars = int(item.get("stargazers_count") or 0)
                if (pdt and pdt >= since_dt) or stars >= 3:
                    seen.add(full.lower())
                    desc = clean(item.get("description") or "", 130)
                    found.append(f"- **`{full}`** (fork of `{parent}`, ⭐ {stars}, push {time_ago(pdt, now)}): {desc}")
    if found:
        return [f"### Discovery · Direct Mac Repo Forks\n" + "\n".join(found)]
    return []


def discover_gtahub_catalog(now, known_lower):
    """Scan git.gtahub.st catalog once (when --discover is passed) for Mac/PS5/Metal repos."""
    url = "https://git.gtahub.st/api/v1/repos/search?sort=updated&order=desc&limit=50"
    code, info, _, _ = fetch_json(url, {"User-Agent": "MetalWatch-VI/1.0"}, use_cache=False, timeout=25)
    if code != 200 or not isinstance(info, (dict, list)):
        msg = info.get("message", f"HTTP {code}") if isinstance(info, dict) else f"HTTP {code}"
        return [f"### Discovery · git.gtahub.st\n- ⚠️ Catalog search failed ({msg})"]
    items = info.get("data") if isinstance(info, dict) else info
    if not isinstance(items, list):
        return []
    keywords = ("mac", "macos", "apple", "metal", "silicon", "arm64", "scarlett", "moltenvk", "ps5", "kyty", "xenora", "xsxemu")
    found = []
    for item in items:
        if not isinstance(item, dict):
            continue
        full = item.get("full_name") or item.get("name") or ""
        if not full or full.lower() in known_lower:
            continue
        blob = f"{full} {item.get('description') or ''}".lower()
        if any(k in blob for k in keywords):
            pdt = parse_iso(item.get("updated_at"))
            stars = int(item.get("stars_count") or 0)
            desc = clean(item.get("description") or "", 130)
            found.append(f"- **`{full}`** (git.gtahub.st, ⭐ {stars}, {time_ago(pdt, now)}): {desc}")
    if found:
        return ["### Discovery · git.gtahub.st\n" + "\n".join(found)]
    return []


def discover_repos(since_dt, now, gh_headers, cache, known_lower):
    out = []
    for label, q in build_discover_queries(since_dt):
        url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(
            {"q": q, "sort": "updated", "order": "desc", "per_page": 10}
        )
        code, data, _, _ = fetch_json(url, gh_headers, cache=cache)
        if code in (200, 304) and isinstance(data, dict):
            found = []
            for item in data.get("items") or []:
                full = item.get("full_name", "")
                if not full or full.lower() in known_lower:
                    continue
                stars = item.get("stargazers_count", 0)
                pdt = parse_iso(item.get("pushed_at"))
                desc = clean(item.get("description") or "", 130)
                found.append(f"- **`{full}`** (⭐ {stars}, push {time_ago(pdt, now)}): {desc}")
            if found:
                out.append(f"### Discovery · {label}\n" + "\n".join(found))
    out.extend(check_mac_forks(since_dt, now, gh_headers, cache, known_lower))
    out.extend(discover_gtahub_catalog(now, known_lower))
    return out if out else ["_Sin repos nuevos relevantes fuera de la lista actual._"]


def build_briefing_text(prompt_txt, memory_txt, health_md, top4_md, snap_lines, delta_sections):
    """Assemble briefing_ia.md with ops/PROMPT_EDITOR.md first, right before ops/MEMORY.md."""
    return "\n\n---\n\n".join(filter(None, [
        prompt_txt.strip(),
        memory_txt.strip(),
        health_md.strip(),
        "\n".join(top4_md),
        "\n".join(snap_lines),
        "\n".join(delta_sections).strip(),
    ])) + "\n"


def main():
    hours = 10.0
    do_discover = False
    for arg in sys.argv[1:]:
        if arg == "--discover":
            do_discover = True
        else:
            try:
                hours = float(arg)
            except ValueError:
                pass

    now = datetime.now(timezone.utc)
    since_dt = now - timedelta(hours=hours)
    since_iso = since_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    token = get_token()
    gh_headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "MetalWatch-VI/1.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        gh_headers["Authorization"] = f"Bearer {token}"

    cache = load_json_safe(CACHE_FILE, {})
    projects = load_json_safe(os.path.join(DATA_DIR, "projects.json"), [])
    pc_refs = load_json_safe(os.path.join(DATA_DIR, "pc_refs.json"), [])
    ps5_tools = load_json_safe(os.path.join(DATA_DIR, "ps5_tools.json"), [])
    private_watch = load_json_safe(os.path.join(DATA_DIR, "private_watch.json"), {})
    meta = load_json_safe(os.path.join(DATA_DIR, "meta.json"), {})

    gh_stats = {"ok": 0, "hits": 0, "errors": [], "known_or_gone": [], "rem": "?"}
    gtahub_stats = {"checks": 0, "errors": []}

    # Exclude private/unlisted descriptive repo labels so we only hit valid GitHub owner/repo slugs
    mac_repos = [p["repo"] for p in projects if not p.get("is_private") and is_github_slug(p.get("repo"))]
    ps5_repos = [t["repo"] for t in ps5_tools if is_github_slug(t.get("repo"))]
    pc_slugs_from_refs = [r["repo"] for r in pc_refs if is_github_slug(r.get("repo")) and "404" not in str(r.get("status", ""))]
    pc_live_repos = list(dict.fromkeys(pc_slugs_from_refs + UPSTREAM_WATCH_REPOS))
    known_404_repos = list(dict.fromkeys(
        [r["repo"] for r in pc_refs if is_github_slug(r.get("repo")) and "404" in str(r.get("status", ""))]
        + KNOWN_404_MIRRORS
    ))
    known_lower = {r.lower() for r in mac_repos + ps5_repos + pc_live_repos + known_404_repos}

    delta_sections = [f"# MetalWatch-VI Radar Delta — últimas {hours:g}h", f"- **UTC:** `{now.strftime('%Y-%m-%dT%H:%M:%SZ')}` (desde `{since_iso}`)", ""]
    fetched_text_blocks = []

    delta_sections.append("## Apple Silicon Repos (Native + Fast Track)")
    for slug in mac_repos:
        print(f"Consultando {slug}...", file=sys.stderr)
        lines_repo = inspect_github_repo(slug, since_dt, now, gh_headers, cache, gh_stats, gtahub_stats, include_comments=True)
        fetched_text_blocks.append((slug, lines_repo))
        delta_sections.extend(lines_repo)
        delta_sections.append("")

    delta_sections.append("## PS5 Watch & Tools")
    for slug in ps5_repos:
        print(f"Consultando {slug}...", file=sys.stderr)
        lines_repo = inspect_github_repo(slug, since_dt, now, gh_headers, cache, gh_stats, gtahub_stats, include_comments=False)
        fetched_text_blocks.append((slug, lines_repo))
        delta_sections.extend(lines_repo)
        delta_sections.append("")

    delta_sections.append("## PC Reference Repos (Upstream & Ceiling)")
    for slug in pc_live_repos:
        print(f"Consultando PC ref {slug}...", file=sys.stderr)
        lines_repo = inspect_github_repo(slug, since_dt, now, gh_headers, cache, gh_stats, gtahub_stats, include_comments=False)
        fetched_text_blocks.append((slug, lines_repo))
        delta_sections.extend(lines_repo)
        delta_sections.append("")

    for slug in known_404_repos:
        print(f"Comprobando mirror gtahub para {slug}...", file=sys.stderr)
        ok, m_lines, m_status = check_gtahub(slug, since_dt, now)
        gtahub_stats["checks"] += 1
        if not ok:
            gtahub_stats["errors"].append(f"{slug}: {m_status}")
        delta_sections.append(f"### `{slug}` (Known GitHub 404 -> Mirror)")
        delta_sections.extend(m_lines)
        delta_sections.append("")

    print("Consultando PortWatch tracker.json...", file=sys.stderr)
    pw_status, pw_lines, pw_top4, pw_ts, mac_ps5_leads = fetch_portwatch(cache, existing_pc_refs=pc_refs)
    pw_sync_note = "Read-only (fallback kept)"
    # Safety guard: refuse to overwrite if <4 entries, scores <= 50, or all scores collapse to identical values (e.g. 100.0%)
    distinct_scores = {round(float(x.get("score", 0.0)), 1) for x in pw_top4 if isinstance(x.get("score"), (int, float))}
    if (
        pw_status in ("OK", "CACHE 304")
        and len(pw_top4) == 4
        and all(isinstance(x.get("score"), (int, float)) and 50.0 < x["score"] <= 100.0 for x in pw_top4)
        and len(distinct_scores) > 1
    ):
        save_json_atomic(os.path.join(DATA_DIR, "pc_refs.json"), pw_top4)
        pc_refs = pw_top4
        meta["portwatch_synced_utc"] = now.strftime("%Y-%m-%dT%H:%M:%SZ") if pw_ts == "?" else pw_ts
        save_json_atomic(os.path.join(DATA_DIR, "meta.json"), meta)
        pw_sync_note = f"Auto-synced Top 4 to data/pc_refs.json ({meta['portwatch_synced_utc']})"

    delta_sections.append("## PortWatch Live PC Leaderboard (Top 4 Auto-Sync)")
    delta_sections.append(f"- **Sync status:** {pw_sync_note}")
    delta_sections.extend(pw_lines)
    delta_sections.append("")

    delta_sections.append("## PortWatch Mac/PS5 Leads")
    delta_sections.extend(mac_ps5_leads if mac_ps5_leads else ["_Sin leads Mac/PS5 en tracker.json._"])
    delta_sections.append("")

    # Private-fork keyword radar (apple_silicon_private + ps5_private)
    print("Escaneando señales de forks privados...", file=sys.stderr)
    priv_lines = scan_private_fork_signals(private_watch, fetched_text_blocks, since_dt, now, gh_headers, cache)
    delta_sections.append("## Private Fork Signals")
    delta_sections.extend(priv_lines)
    delta_sections.append("")

    if do_discover:
        print("Buscando repos nuevos Mac / PS5...", file=sys.stderr)
        delta_sections.append("## GitHub Discovery")
        delta_sections.extend(discover_repos(since_dt, now, gh_headers, cache, known_lower))
        delta_sections.append("")

    # ops/inbox.md
    inbox_path = os.path.join(OPS_DIR, "inbox.md")
    inbox_text = ""
    if os.path.exists(inbox_path):
        inbox_text = open(inbox_path, "r", encoding="utf-8").read().strip()
    if inbox_text:
        delta_sections.append("## Manual Inbox (ops/inbox.md)")
        delta_sections.append(inbox_text)
        delta_sections.append("")

    save_cache(cache)

    # Source health table
    gh_status = "OK" if not gh_stats["errors"] else f"WARN ({len(gh_stats['errors'])} errors)"
    gh_detail = f"{gh_stats['ok']} calls OK · {gh_stats['hits']} cache 304 · quota left: {gh_stats['rem']}"
    if gh_stats["known_or_gone"]:
        gh_detail += f" · gone/mirror: {', '.join(gh_stats['known_or_gone'])}"
    if gh_stats["errors"]:
        gh_detail += f" · errs: {'; '.join(gh_stats['errors'])}"

    gt_status = "SKIPPED" if gtahub_stats["checks"] == 0 else ("OK" if not gtahub_stats["errors"] else "WARN (timeout/unavailable)")
    gt_detail = f"{gtahub_stats['checks']} mirror checks" + (f" · {'; '.join(gtahub_stats['errors'])}" if gtahub_stats["errors"] else "")

    health_md = "\n".join([
        "## Source Health",
        "| Source | Status | Details |",
        "| --- | --- | --- |",
        f"| GitHub API | {gh_status} | {gh_detail} |",
        f"| PortWatch tracker.json | {pw_status} | {pw_sync_note} |",
        f"| git.gtahub.st | {gt_status} | {gt_detail} |",
        f"| ops/inbox.md | OK | {'Has notes' if inbox_text else 'Empty'} |",
        "",
    ])

    # Clear Top-4 PC Ceiling table for terminal & briefing_ia.md auditing
    top4_md = [
        "## Synced PC Ceiling Top 4 (`data/pc_refs.json`)",
        "| # | Name | Score | FPS | GPU | Status |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for idx, r in enumerate(pc_refs[:4], 1):
        top4_md.append(f"| {idx} | **{r.get('name', '?')}** | **{r.get('score', '?')}%** | {r.get('fps', '—')} | {r.get('gpu', '—')} | {r.get('status', '—')} |")

    raw_delta = health_md + "\n" + "\n".join(top4_md) + "\n\n" + "\n".join(delta_sections)
    with open(os.path.join(ROOT, "radar_latest.md"), "w", encoding="utf-8") as f:
        f.write(raw_delta)

    # Zero-amnesia briefing package
    snap_lines = [f"## Published Snapshot (`{meta.get('last_updated_utc', '?')}`)"]
    for p in projects:
        snap_lines.append(f"- `{p['repo']}` · {p['track']} · {p['score']}% · {p['milestone']}")
    for r in pc_refs:
        snap_lines.append(f"- PC `{r['name']}` ({r['repo']}) · {r['score']}% · {r['fps']}")

    prompt_path = os.path.join(OPS_DIR, "PROMPT_EDITOR.md")
    prompt_txt = open(prompt_path, "r", encoding="utf-8").read().strip() if os.path.exists(prompt_path) else ""
    memory_path = os.path.join(OPS_DIR, "MEMORY.md")
    memory_txt = open(memory_path, "r", encoding="utf-8").read().strip() if os.path.exists(memory_path) else ""

    briefing = build_briefing_text(prompt_txt, memory_txt, health_md, top4_md, snap_lines, delta_sections)

    with open(os.path.join(ROOT, "briefing_ia.md"), "w", encoding="utf-8") as f:
        f.write(briefing)

    print("\n" + health_md, file=sys.stderr)
    print("\n".join(top4_md) + "\n", file=sys.stderr)
    print(f"✅ Guardado radar_latest.md y briefing_ia.md (cuota GitHub restante: {gh_stats['rem']})", file=sys.stderr)

    if sys.platform == "darwin":
        try:
            subprocess.run(["pbcopy"], input=briefing.encode("utf-8"), check=True)
            print("📋 briefing_ia.md copiado al portapapeles. Haz Cmd+V en el chat.", file=sys.stderr)
        except Exception:
            pass


if __name__ == "__main__":
    main()