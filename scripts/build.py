#!/usr/bin/env python3
"""
MetalWatch-VI static site generator (PortWatch VI dark-mode 1:1 visual clone).
Python 3.9+ stdlib only. Outputs docs/index.html, docs/style.css, docs/app.js, README.md.
"""

import copy
from datetime import date, datetime, timedelta
import hashlib
import html
import json
import math
import os
import re
import secrets
import shutil
import struct
import sys
import tempfile

if __package__:
    from .clean_room import RE_FORBIDDEN_BRAND, RE_FORBIDDEN_DISTRIBUTION
else:
    from clean_room import RE_FORBIDDEN_BRAND, RE_FORBIDDEN_DISTRIBUTION

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
I18N_DIR = os.path.join(DATA_DIR, "i18n")
DOCS_DIR = os.path.join(ROOT, "docs")
SUPPORTED_LANGS = ("en", "es", "fr", "de", "pt")
PLAYBOOK_MAX_BYTES = 65_000


def load_json(name):
    with open(os.path.join(DATA_DIR, name), "r", encoding="utf-8") as f:
        return json.load(f)


def text_hash(text):
    """Short stable SHA-256 prefix matching data/i18n/content.json keys."""
    return hashlib.sha256(str(text).strip().encode("utf-8")).hexdigest()[:12]


def collect_dynamic_strings(projects, pc_refs, ps5_tools, changelog, hardware, mac_tests=None, ecosystem=None):
    """
    Collect every unique English dynamic string that appears in data/*.json.
    Why: Keeps all source data files clean English-only and enables incremental
    hash-cached translations without re-translating unchanged entries on radar runs.
    """
    out = {}

    def add(val):
        if val is None:
            return
        s = str(val).strip()
        if s:
            out[text_hash(s)] = s

    for p in projects:
        add(p.get("milestone"))
        add(p.get("summary"))
        add(p.get("summary_short"))
        for item in p.get("works") or []:
            add(item)
        for item in p.get("blocking") or []:
            add(item)
        for sm in (p.get("submetrics") or {}).values():
            if isinstance(sm, dict):
                add(sm.get("label"))
        for b in p.get("blockers") or []:
            if b.get("impact_state") == "active" and str(b.get("severity") or "").lower() in ("warning", "major_regression", "disqualifying"):
                add(b.get("summary"))

    for r in pc_refs:
        add(r.get("milestone"))
        add(r.get("summary"))
        add(r.get("status"))

    for t in ps5_tools:
        add(t.get("milestone"))
        add(t.get("summary"))
        add(t.get("badge"))
        add(t.get("stack"))

    for c in changelog:
        add(c.get("title"))
        add(c.get("text"))
        add(c.get("tag"))
        for hl in (c.get("highlights") or []):
            add(hl)
        for hw_item in (c.get("human_wins") or []):
            add(hw_item)

    for hw in hardware:
        add(hw.get("verdict"))

    for mt in (mac_tests or []):
        add(mt.get("notes"))
        add(mt.get("fps_label"))

    for lch in ((ecosystem or {}).get("launchers") or []):
        add(lch.get("short_desc"))
        add(lch.get("tagline"))
        add(lch.get("platforms"))
        add(lch.get("ui_stack"))
        add(lch.get("latest_release_note"))
        add(lch.get("disclaimer"))
        for st in (lch.get("steps") or []):
            add(st.get("title"))
            add(st.get("desc"))

    return out


def build_i18n_payload(projects, pc_refs, ps5_tools, changelog, hardware, mac_tests=None, ecosystem=None):
    """
    Build the embedded 2-layer i18n bundle (ui + active content hashes) and check coverage.
    Why: Only active strings are serialized into docs/index.html (stale historical hashes
    remain cached in data/i18n/content.json without bloating the static HTML), and
    embedding inside window.METALWATCH_DATA ensures instant offline file:// support.
    """
    ui_path = os.path.join(I18N_DIR, "ui.json")
    content_path = os.path.join(I18N_DIR, "content.json")
    with open(ui_path, "r", encoding="utf-8") as f:
        ui_data = json.load(f)
    content_cache = {}
    if os.path.exists(content_path):
        with open(content_path, "r", encoding="utf-8") as f:
            content_cache = json.load(f)

    needed = collect_dynamic_strings(projects, pc_refs, ps5_tools, changelog, hardware, mac_tests, ecosystem)
    active_content = {}
    missing = []
    target_langs = ("es", "fr", "de", "pt")

    for h, en_text in needed.items():
        cached = content_cache.get(h) or {}
        entry = {"en": en_text}
        miss_langs = []
        for lang in target_langs:
            val = cached.get(lang)
            if isinstance(val, str) and val.strip():
                entry[lang] = val
            else:
                entry[lang] = en_text
                miss_langs.append(lang)
        if miss_langs:
            missing.append({"hash": h, "en": en_text, "missing_langs": miss_langs})
        active_content[h] = entry

    return {"ui": ui_data, "content": active_content}, needed, missing


def score_breakdown(project):
    """
    Compute the exact PortWatch VI rubric breakdown for a project.
    Returns dict with keys: base, story, rendering, perf, stability, total (rounded 1 decimal).
    Active (non-archived) Self-reported playable builds get perf = 0.0 (max 58.9%).
    """
    scoring = project.get("scoring") or {}
    if scoring.get("playable") is True:
        story = max(0.0, min(1.0, float(scoring.get("story", 0.0))))
        rendering = max(0.0, min(1.0, float(scoring.get("rendering", 0.0))))
        fps_avg = max(0.0, float(scoring.get("fps_avg", 0.0)))
        stability = max(0.0, min(1.0, float(scoring.get("stability", 0.0))))
        is_sr_cap = (not project.get("archived")) and project.get("verification") == "Self-reported"
        s_pts = 17.5 * story
        r_pts = 12.5 * rendering
        p_pts = 0.0 if is_sr_cap else 10.0 * min(fps_avg / 30.0, 1.0)
        st_pts = 10.0 * stability
        total = round(50.0 + s_pts + r_pts + p_pts + st_pts, 1)
        return {
            "base": 50.0,
            "story": s_pts,
            "rendering": r_pts,
            "perf": p_pts,
            "stability": st_pts,
            "total": total,
        }

    gw = scoring.get("groundwork")
    if isinstance(gw, dict):
        gw_score = (
            max(0.0, min(1.0, float(gw.get("loader", 0.0)))) * 2.0
            + max(0.0, min(1.0, float(gw.get("shader", 0.0)))) * 2.8
            + max(0.0, min(1.0, float(gw.get("graphics", 0.0)))) * 3.2
            + max(0.0, min(1.0, float(gw.get("proven", 0.0)))) * 2.0
        )
        total = round(min(10.0, gw_score), 1)
    else:
        total = round(float(project.get("score", 0.0)), 1)
    return {
        "base": total,
        "story": 0.0,
        "rendering": 0.0,
        "perf": 0.0,
        "stability": 0.0,
        "total": total,
    }


def compute_portwatch_score(project):
    """
    Compute the exact PortWatch VI rubric score for a project via score_breakdown().
    Why: Keeps MetalWatch scores mathematically aligned with PortWatch VI and prevents
    editorial drift or accidental FPS inflation from Frame Generation or unverified runs.
    - Pre-playable (playable == False): 0.0 to <50.0 along the milestone ladder.
    - Post-playable (playable == True, total 50 pts above the 50% base):
      50.0 + 17.5*story + 12.5*rendering + perf + 10.0*stability
      (perf = 0.0 for active Self-reported builds; 10.0*min(fps_avg/30.0, 1.0) otherwise).
    """
    return score_breakdown(project)["total"]


def validate_project_scores(projects):
    """Fail fast at build time if any project score deviates from the PortWatch rubric."""
    for p in projects:
        scoring = p.get("scoring") or {}
        score = float(p.get("score", -1.0))
        if scoring.get("playable") is True:
            bd = score_breakdown(p)
            expected = bd["total"]
            if abs(score - expected) > 0.05:
                raise ValueError(
                    f"Score mismatch for {p.get('id')}: data has {score}, formula expects {expected}"
                )
            if not p.get("archived") and p.get("verification") == "Self-reported":
                pid = p.get("id")
                story = float(scoring.get("story", 0.0))
                rendering = float(scoring.get("rendering", 0.0))
                stability = float(scoring.get("stability", 0.0))
                if story > 0.10 + 1e-6:
                    raise ValueError(
                        f"Self-reported ceiling violated for {pid}: story={story} > 0.10"
                    )
                if rendering > 0.45 + 1e-6:
                    raise ValueError(
                        f"Self-reported ceiling violated for {pid}: rendering={rendering} > 0.45"
                    )
                if stability > 0.15 + 1e-6:
                    raise ValueError(
                        f"Self-reported ceiling violated for {pid}: stability={stability} > 0.15"
                    )
                if bd["perf"] != 0.0:
                    raise ValueError(
                        f"Self-reported ceiling violated for {pid}: perf={bd['perf']} != 0.0"
                    )
                if score > 58.9 + 1e-6:
                    raise ValueError(
                        f"Self-reported ceiling violated for {pid}: score={score} > 58.9"
                    )
        else:
            if not (0.0 <= score < 50.0):
                raise ValueError(
                    f"Non-playable project {p.get('id')} has invalid score {score} (must be 0.0 <= score < 50.0)"
                )


def resolve_builds_on_this(project, by_id):
    """Resolve builds_on_this project_id string references into live child summaries at build time."""
    resolved = []
    for ref in project.get("builds_on_this") or []:
        if not isinstance(ref, str) or ref not in by_id:
            raise ValueError(
                f"Project {project.get('id')} builds_on_this contains invalid project_id {ref!r}"
            )
        child = by_id[ref]
        resolved.append({
            "project_id": child["id"],
            "name": child["name"],
            "score": float(child["score"]),
            "milestone": child.get("milestone", ""),
            "verification": child.get("verification", ""),
        })
    return resolved


def sync_builds_on_this(projects):
    """Validate that builds_on_this uses only existing project_id strings (resolved live at build time)."""
    by_id = {p["id"]: p for p in projects if p.get("id")}
    for p in projects:
        resolve_builds_on_this(p, by_id)


def validate_ssot_integrity(projects, mac_tests, changelog, meta, warn_stale=True):
    """Validate SSOT foreign keys, ID uniqueness, enums, summary_short hygiene, and warn on stale active playables."""
    valid_ticket_states = {"open", "closed", "merged", "unknown"}
    valid_impact_states = {"active", "mitigated", "resolved", "unknown"}
    valid_fg_states = {"off", "on_excluded", "unknown"}
    valid_mt_ver = {"Verified", "Self-reported"}
    valid_audiences = {"user", "dev"}
    re_sha = re.compile(r"\b[0-9a-f]{7,}\b", re.I)
    re_pr = re.compile(r"#\d+")

    proj_ids = set()
    for idx, p in enumerate(projects):
        pid = p.get("id")
        if not isinstance(pid, str) or not pid.strip():
            raise ValueError(f"SSOT: projects[{idx}] missing/invalid id {pid!r}")
        if pid in proj_ids:
            raise ValueError(f"SSOT: duplicate project id {pid!r}")
        proj_ids.add(pid)

    mt_ids = set()
    for idx, mt in enumerate(mac_tests):
        tid = mt.get("id")
        if not isinstance(tid, str) or not tid.strip():
            raise ValueError(f"SSOT: mac_tests[{idx}] missing/invalid id {tid!r}")
        if tid in mt_ids:
            raise ValueError(f"SSOT: duplicate mac_test id {tid!r}")
        mt_ids.add(tid)

    today = date.fromisoformat(str(meta["last_updated_utc"])[:10])
    for p in projects:
        pid = p["id"]
        for ref in p.get("builds_on_this") or []:
            if not isinstance(ref, str) or ref not in proj_ids:
                raise ValueError(f"SSOT: project {pid} builds_on_this invalid ref {ref!r}")
        ref_tid = p.get("reference_test_id")
        if ref_tid is not None and ref_tid not in mt_ids:
            raise ValueError(f"SSOT: project {pid} reference_test_id {ref_tid!r} missing from mac_tests.json")
        ss = p.get("summary_short")
        if not isinstance(ss, str) or not ss.strip():
            raise ValueError(f"SSOT: project {pid} missing summary_short")
        if len(ss) > 280:
            raise ValueError(f"SSOT: project {pid} summary_short exceeds 280 chars ({len(ss)})")
        if "\u2605" in ss:
            raise ValueError(f"SSOT: project {pid} summary_short contains star glyph")
        if re_pr.search(ss):
            raise ValueError(f"SSOT: project {pid} summary_short contains #PR reference: {ss!r}")
        if re_sha.search(ss):
            raise ValueError(f"SSOT: project {pid} summary_short contains 7+ hex SHA: {ss!r}")
        for b in p.get("blockers") or []:
            if not isinstance(b, dict):
                raise ValueError(f"SSOT: project {pid} blocker entry must be an object")
            if b.get("ticket_state") not in valid_ticket_states:
                raise ValueError(f"SSOT: project {pid} blocker {b.get('id')} invalid ticket_state {b.get('ticket_state')!r}")
            if b.get("impact_state") not in valid_impact_states:
                raise ValueError(f"SSOT: project {pid} blocker {b.get('id')} invalid impact_state {b.get('impact_state')!r}")
            bsum = b.get("summary")
            if not isinstance(bsum, str) or len(bsum) > 140:
                raise ValueError(f"SSOT: project {pid} blocker {b.get('id')} summary missing or >140 chars")
        if not p.get("archived") and (p.get("scoring") or {}).get("playable") is True:
            upd = p.get("updated_at")
            if isinstance(upd, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", upd):
                age_days = (today - datetime.strptime(upd, "%Y-%m-%d").date()).days
                if warn_stale and age_days > 14:
                    print(
                        f"WARN [SSOT Freshness]: active playable {pid} updated_at={upd} ({age_days} days old > 14).",
                        file=sys.stderr,
                    )

    for mt in mac_tests:
        tid = mt["id"]
        pid = mt.get("project_id")
        if pid is not None and pid not in proj_ids:
            raise ValueError(f"SSOT: mac_test {tid} project_id {pid!r} missing from projects.json")
        if mt.get("frame_generation") not in valid_fg_states:
            raise ValueError(f"SSOT: mac_test {tid} invalid frame_generation {mt.get('frame_generation')!r}")
        if mt.get("verification") not in valid_mt_ver:
            raise ValueError(f"SSOT: mac_test {tid} invalid verification {mt.get('verification')!r}")

    for idx, c in enumerate(changelog):
        aud = c.get("audience")
        if aud not in valid_audiences:
            raise ValueError(f"SSOT: changelog[{idx}] invalid audience {aud!r}")


def validate_playbook(playbook, playbook_md=None, playbook_index_md=None, playbook_delta_md=None, catalogs=None):
    """Enforce Schema v2.0/v2.1 invariants, epistemic separation, zero dangling IDs, guides, and .md byte budgets."""
    if playbook.get("schema_version") not in {"2.0", "2.1"}:
        raise ValueError(f"Playbook schema_version must be '2.0' or '2.1', got {playbook.get('schema_version')!r}")

    pb_meta = playbook.get("meta") or {}
    pb_ver = str(pb_meta.get("version") or "").strip()
    wn = pb_meta.get("whats_new") or []
    if pb_ver and (not wn or not str(wn[0]).strip().startswith(pb_ver)):
        raise ValueError(f"Playbook meta.whats_new[0] must start with meta.version ({pb_ver!r})")

    sv = str(playbook.get("schema_version") or "")
    for fld in ("cadence", "agent_headline", "agent_pitch"):
        txt = str(pb_meta.get(fld) or "")
        m_sv = re.search(r"Schema\s+v(\d+\.\d+)", txt, re.I)
        if m_sv and m_sv.group(1) != sv:
            raise ValueError(f"Playbook meta.{fld} cites Schema v{m_sv.group(1)} != schema_version {sv}")

    if "gamingwithhomie/larp" in json.dumps(playbook, ensure_ascii=False).lower():
        raise ValueError("Stale repo slug 'gamingwithhomie/larp' in data/playbook.json; use 'larpcity/larp'")

    sections = (
        "patterns",
        "hypotheses",
        "bottlenecks",
        "traps",
        "compiler_errata",
        "guest_quirks",
        "apple_limits",
        "dead_ends",
        "architectures",
        "diagnostics",
    )
    all_ids = set()
    for sec in sections:
        items = playbook.get(sec)
        if not isinstance(items, list):
            raise ValueError(f"Playbook section {sec!r} must be a list")
        for idx, item in enumerate(items):
            item_id = item.get("id")
            if not isinstance(item_id, str) or not item_id.strip():
                raise ValueError(f"Missing/invalid id in {sec}[{idx}]")
            if item_id in all_ids:
                raise ValueError(f"Duplicate playbook id {item_id!r} in {sec}[{idx}]")
            all_ids.add(item_id)

    for p in playbook["patterns"]:
        if p.get("evidence") not in {"mac_verified", "mac_verified_adjacent", "apple_docs", "guest_exact"}:
            raise ValueError(f"Pattern {p['id']} has invalid evidence {p.get('evidence')!r}")

    for h in playbook["hypotheses"]:
        if h.get("evidence") not in {"pc_verified_mac_untested", "hypothesis"}:
            raise ValueError(f"Hypothesis {h['id']} has invalid evidence {h.get('evidence')!r}")
        if not str(h.get("validation_test_1h") or "").strip():
            raise ValueError(f"Hypothesis {h['id']} is missing validation_test_1h")

    dangling = []

    def check_refs(source_label, ref_list):
        for rid in (ref_list or []):
            if rid not in all_ids:
                dangling.append((source_label, rid))

    for row in (playbook.get("meta") or {}).get("routing_table") or []:
        check_refs(f"routing_table:{row.get('symptom', '')[:40]}", row.get("ids"))
    for p in playbook["patterns"]:
        check_refs(p["id"], p.get("requires"))
        check_refs(p["id"], p.get("related_ids"))
        check_refs(p["id"], [d.get("id") for d in (p.get("do_not_combine_with") or [])])
    for h in playbook["hypotheses"]:
        check_refs(h["id"], h.get("related_ids"))
    for b in playbook["bottlenecks"]:
        check_refs(b["id"], b.get("linked_ids"))
    for t in playbook["traps"]:
        check_refs(t["id"], t.get("related_ids"))
    for e in playbook["compiler_errata"]:
        check_refs(e["id"], e.get("related_ids"))
    for d in playbook["dead_ends"]:
        check_refs(d["id"], d.get("instead_see"))

    guide_slugs = set()
    guides_raw = playbook.get("guides")
    if guides_raw is not None:
        if not isinstance(guides_raw, list):
            raise ValueError("Playbook 'guides' must be a list")
        for idx, g in enumerate(guides_raw):
            if not isinstance(g, dict):
                raise ValueError(f"Playbook guides[{idx}] must be an object")
            slug = g.get("slug")
            if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9-]+", slug):
                raise ValueError(f"Playbook guides[{idx}] has invalid slug {slug!r}")
            if slug in guide_slugs:
                raise ValueError(f"Duplicate guide slug {slug!r}")
            for req_str in ("title", "version", "priority", "summary", "updated_utc"):
                if not isinstance(g.get(req_str), str) or not g.get(req_str).strip():
                    raise ValueError(f"Guide {slug!r} missing/invalid {req_str!r}")
            for req_list in ("chips", "stacks", "related_ids"):
                if not isinstance(g.get(req_list), list):
                    raise ValueError(f"Guide {slug!r} field {req_list!r} must be a list")
            check_refs(f"guide:{slug}", g.get("related_ids"))
            guide_path = os.path.join(DATA_DIR, "guides", f"{slug}.md")
            if not os.path.isfile(guide_path):
                raise ValueError(f"Guide {slug!r} missing source file data/guides/{slug}.md")
            with open(guide_path, "r", encoding="utf-8") as gf:
                g_txt = gf.read()
            version = g["version"]
            if not re.fullmatch(r"v\d+(?:\.\d+)+", version) or not g["title"].endswith(f" ({version})"):
                raise ValueError(f"Guide {slug!r} title must end with ({version})")
            expected = f"> **Blueprint `{version}` · `Playbook {pb_ver}` · "
            header = g_txt.splitlines()
            if len(header) < 3 or not header[2].startswith(expected):
                raise ValueError(f"Guide {slug!r} line 3 must start with {expected!r}")
            guide_bytes = len(g_txt.encode("utf-8"))
            if guide_bytes > 56000:
                raise ValueError(f"Guide {slug!r} exceeds 56000-byte guard ({guide_bytes} bytes)")
            if re.search(r"\$[^$\n]*\^[^$\n]*\$", g_txt):
                raise ValueError(f"Guide {slug!r} contains raw LaTeX math ($...^...$); use plain text")
            if "\u2014" in g_txt:
                raise ValueError(f"Guide {slug!r} contains em-dash (U+2014); replace with ':', ';', or '-'")
            guide_slugs.add(slug)

    def check_guide_ref(source_label, item):
        g_ref = item.get("guide")
        if g_ref is None or g_ref == "":
            return
        if not isinstance(g_ref, str) or g_ref not in guide_slugs:
            raise ValueError(f"{source_label} references unknown guide {g_ref!r}")

    for row in (playbook.get("meta") or {}).get("routing_table") or []:
        check_guide_ref(f"routing_table:{row.get('symptom', '')[:40]}", row)
    routed_slugs = {row.get("guide") for row in (pb_meta.get("routing_table") or []) if row.get("guide")}
    orphans = guide_slugs - routed_slugs
    if orphans:
        raise ValueError(f"Unrouted playbook guides missing from meta.routing_table: {sorted(orphans)}")
    for p in playbook["patterns"]:
        check_guide_ref(p["id"], p)
    for h in playbook["hypotheses"]:
        check_guide_ref(h["id"], h)
    for b in playbook["bottlenecks"]:
        check_guide_ref(b["id"], b)

    if dangling:
        raise ValueError(f"Dangling playbook ID references: {dangling[:10]}")

    if catalogs is not None:
        for filename, (_, sections) in PLAYBOOK_CATALOGS.items():
            body = catalogs.get(filename, "")
            # Only dedicated entries count. Cross-references cannot hide a missing record.
            headings = re.findall(r"^### (\S+)$", body, re.M)
            expected_ids = [item["id"] for section in sections for item in playbook[section]]
            if sorted(headings) != sorted(expected_ids):
                missing = sorted(set(expected_ids) - set(headings))
                raise ValueError(f"playbook/catalog/{filename} IDs mismatch (missing {missing}, check for duplicates or extra IDs)")
    if playbook_md is not None:
        md_bytes = len(playbook_md.encode("utf-8"))
        if md_bytes > PLAYBOOK_MAX_BYTES:
            raise ValueError(f"playbook.md exceeds {PLAYBOOK_MAX_BYTES}-byte anti-snowball guard ({md_bytes} bytes)")
    if playbook_index_md is not None:
        idx_bytes = len(playbook_index_md.encode("utf-8"))
        if idx_bytes > 8500:
            raise ValueError(f"playbook/index.md exceeds 8500-byte anti-snowball guard ({idx_bytes} bytes)")
    if playbook_delta_md is not None:
        dlt_bytes = len(playbook_delta_md.encode("utf-8"))
        if dlt_bytes > 8500:
            raise ValueError(f"playbook/delta.md exceeds 8500-byte anti-snowball guard ({dlt_bytes} bytes)")


def validate_site_coherence(projects, pc_refs, history, i18n_payload, playbook):
    """Verify cross-file coherence across history.json, ui.json, pc_refs.json, and playbook.json."""
    active_fast = [p for p in projects if p.get("track") == "fast_track" and not p.get("archived")]
    active_nat = [p for p in projects if p.get("track") == "native" and not p.get("archived")]
    if history and active_fast and active_nat:
        live_fast = max(float(p["score"]) for p in active_fast)
        live_nat = max(float(p["score"]) for p in active_nat)
        last_h = history[-1]
        if abs(float(last_h.get("fast", 0)) - live_fast) > 0.05 or abs(float(last_h.get("native", 0)) - live_nat) > 0.05:
            raise ValueError(
                f"data/history.json[-1] ({last_h}) lags live leaders (fast={live_fast:.1f}, native={live_nat:.1f}); append latest point"
            )

    ui_en = (i18n_payload.get("ui") or {}).get("en") or {}
    if playbook:
        pb_ver = str((playbook.get("meta") or {}).get("version") or "")
        guides_n = len(playbook.get("guides") or [])
        for uk in ("pinned_title", "pinned_body"):
            uval = str(ui_en.get(uk) or "")
            for m in re.finditer(r"Playbook\s+(v\d+\.\d+)", uval):
                if pb_ver and m.group(1) != pb_ver:
                    raise ValueError(f"ui.json en.{uk} cites Playbook {m.group(1)} != {pb_ver}")
            for m in re.finditer(r"\b(\d+)\s+(?:Audited\s+|ranked\s+)?Deep\s+Blueprints\b", uval, re.I):
                if guides_n and int(m.group(1)) != guides_n:
                    raise ValueError(f"ui.json en.{uk} cites {m.group(1)} Deep Blueprints != {guides_n}")

    m_top = re.search(r"Top\s+(\d+)", str(ui_en.get("pc_title") or ""))
    if m_top and int(m_top.group(1)) != len(pc_refs):
        raise ValueError(f"ui.json en.pc_title says Top {m_top.group(1)} != len(pc_refs) ({len(pc_refs)})")
    if "gamingwithhomie/larp" in json.dumps(pc_refs, ensure_ascii=False).lower():
        raise ValueError("Stale repo slug 'gamingwithhomie/larp' in data/pc_refs.json; use 'larpcity/larp'")


LAUNCHER_SUPPORTED_PROJECTS = {
    "americas-launcher-macos": (
        "winmac-sahib453",
        "0xjohnny-halfwave-metal",
        "srt54558-macbox-gdk",
        "baremetalvi",
        "vodka-macos",
        "larp-macos",
    ),
    "hybridmac-app": (
        "hybridmac",
    ),
    "fds-app": (
        "florida-driving-sim",
    ),
    "hayt-app": (
        "hayt",
    ),
    "winmac-launcher-macos": (
        "winmac-sahib453",
    ),
}


def get_supported_launchers(project_id, ecosystem=None):
    """Return launcher dicts supporting project_id from the single shared mapping."""
    if not project_id:
        return []
    by_id = {
        l["id"]: l
        for l in ((ecosystem or {}).get("launchers") or [])
        if isinstance(l, dict) and l.get("id")
    }
    supported = []
    for lid, pids in LAUNCHER_SUPPORTED_PROJECTS.items():
        if project_id in pids:
            if lid in by_id:
                supported.append(by_id[lid])
            elif ecosystem is None:
                supported.append({"id": lid, "name": lid, "version": ""})
    return supported


# Serialized into app.js so the checker and the build share the same boundaries.
RAM_BUCKETS = {"16": (8, 18), "24": (20, 28), "32": (30, 40), "48": (48, None)}


def matches_ram_bucket(gb, tier):
    if tier == "all":
        return True
    bounds = RAM_BUCKETS.get(str(tier))
    if not bounds or gb is None:
        return False
    low, high = bounds
    size = float(gb)
    return low <= size and (high is None or size <= high)


def is_regression(run):
    return run.get("is_regression") is True or any(
        "regression" in str(run.get(field) or "").lower() for field in ("scene", "fps_label")
    )


def eligible_project(project):
    return (
        project and not project.get("archived")
        and project.get("verification") == "Verified"
        and (project.get("scoring") or {}).get("playable") is True
        and not any(
            b.get("impact_state") == "active" and b.get("severity") == "disqualifying"
            for b in project.get("blockers") or []
        )
    )


def recommend_port(
    projects,
    mac_tests,
    chip=None,
    ram_gb=None,
    track=None,
    zero_wine=False,
    require_launcher=False,
    ecosystem=None,
    as_of=None,
):
    """
    Single source of truth for Apple Silicon port recommendations (Astra rule).
    Returns (project, reason_short) or (None, "Insufficient verified evidence for this exact configuration").
    """
    chip_norm = str(chip).strip().lower() if chip is not None else None
    ram_req = int(ram_gb) if ram_gb is not None else None
    if chip_norm == "m1" and ram_req == 24:
        return (None, "Insufficient verified evidence for this exact configuration (no 24 GB M1)")
    as_of_date = None
    if as_of is not None:
        s_as_of = str(as_of).strip()[:10]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s_as_of):
            as_of_date = date.fromisoformat(s_as_of)

    ranked = []
    for p in (projects or []):
        if not eligible_project(p):
            continue
        sc = p["scoring"]
        if track is not None and p.get("track") != track:
            continue
        if zero_wine and p.get("pill_override") != "pill_arm64":
            continue
        pid = p.get("id")
        if require_launcher and not get_supported_launchers(pid, ecosystem=ecosystem):
            continue

        v_tests = [
            mt for mt in (mac_tests or [])
            if mt.get("project_id") == pid
            and (mt.get("verification") or mt.get("status")) == "Verified"
            and not is_regression(mt)
            and (chip_norm is None or str(mt.get("family") or mt.get("chip") or "").strip().lower() == chip_norm)
        ]
        # Only the winning tier may supply freshness and the displayed test date.
        matched = v_tests
        hw_rank = 0
        if ram_req is not None:
            matched = [mt for mt in v_tests if matches_ram_bucket(mt.get("ram_gb"), ram_req)]
            if not matched:
                hw_rank = 1
                matched = [mt for mt in v_tests if 0 < int(mt.get("ram_gb") or 0) <= ram_req]
        if not matched:
            continue
        stability = float(sc.get("stability") or 0.0)
        score = float(p.get("score") or 0.0)
        max_tested_at = max(
            (str(mt.get("tested_at") or mt.get("date") or "")[:10] for mt in matched),
            default="",
        )
        tested_int = int(re.sub(r"\D", "", max_tested_at)[:8] or "0")
        fresh_rank = 1
        if as_of_date is not None and re.fullmatch(r"\d{4}-\d{2}-\d{2}", max_tested_at):
            delta_days = (as_of_date - date.fromisoformat(max_tested_at)).days
            if 0 <= delta_days <= 7:
                fresh_rank = 0

        sort_key = (hw_rank, fresh_rank, -stability, -score, -tested_int, str(pid))
        ranked.append((sort_key, p, stability, score, max_tested_at))

    if not ranked:
        return (None, "Insufficient verified evidence for this exact configuration")

    ranked.sort(key=lambda item: item[0])
    best_key, winner, stability, score, max_tested_at = ranked[0]
    hw_parts = []
    if chip_norm is not None:
        hw_parts.append(chip_norm.upper())
    if ram_req is not None:
        if best_key[0] == 1:
            hw_parts.append(f"<={ram_req} GB (fallback outside requested tier)")
        else:
            low, high = RAM_BUCKETS[str(ram_req)]
            hw_parts.append(f"{low}-{high} GB tier" if high else f"{low}+ GB tier")
    hw_label = " ".join(hw_parts)
    if hw_label:
        reason = f"Verified on {hw_label} (stability {stability:.2f}, score {score:.1f}%, latest {max_tested_at})"
    else:
        reason = f"Verified (stability {stability:.2f}, score {score:.1f}%, latest {max_tested_at})"
    return (winner, reason)


MW_ARCH_POINTS = {
    "rosetta_d3dmetal": 1.5,
    "rosetta_direct_metal": 2.5,
    "arm64_optin": 4.0,
    "arm64_default": 4.5,
    "pure_arm64_aot": 6.0,
}
MW_ACCESS_POINTS = {
    "manual_script": 1.5,
    "gui_launcher": 3.0,
    "native_app_1click": 4.0,
}
MW_RT_POINTS = {
    "none": 0.0,
    "sw": 1.2,
    "hw": 3.0,
}
MW_PENALTY_BY_SEV = {
    "warning": -1.0,
    "major_regression": -2.0,
    "disqualifying": -4.0,
}


def _clamp(val, lo, hi):
    return max(lo, min(hi, float(val)))


def mw_grade_from_score(score):
    s = float(score)
    if s >= 90.0:
        return "S"
    if s >= 85.0:
        return "A+"
    if s >= 80.0:
        return "A"
    if s >= 76.0:
        return "A-"
    if s >= 70.0:
        return "B+"
    if s >= 65.0:
        return "B"
    if s >= 60.0:
        return "B-"
    if s >= 54.0:
        return "C+"
    if s >= 48.0:
        return "C"
    if s >= 40.0:
        return "C-"
    return "D"


def compute_activity_status(project, as_of_day=None):
    """Independent Dev Activity Badge (never included in MW-Score v2.0)."""
    if project.get("archived"):
        return ("act_archived", "Archived")
    upd = str(project.get("updated_at") or project.get("reviewed_date") or "")[:10]
    ref = str(as_of_day or "")[:10]
    if not (re.fullmatch(r"\d{4}-\d{2}-\d{2}", upd) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", ref)):
        return ("act_dormant", "Dormant")
    age_days = max(0, (date.fromisoformat(ref) - date.fromisoformat(upd)).days)
    if age_days <= 2:
        return ("act_very_active", "Very Active")
    if age_days <= 7:
        return ("act_active", "Active")
    if age_days <= 21:
        return ("act_quiet", "Quiet")
    return ("act_dormant", "Dormant")


def _test_native_fps(run):
    """Extract deterministic native FPS without Frame Generation inflation."""
    for key in ("fps_median", "fps_avg", "fps_sort"):
        val = run.get(key)
        if val is not None:
            try:
                f = float(val)
                if f > 0.0:
                    return f
            except (TypeError, ValueError):
                pass
    return 0.0


def _is_base_air_run(run):
    """Return True strictly for Base/Air Apple Silicon runs (<=12-core GPU)."""
    gc = run.get("gpu_cores")
    if gc is not None:
        try:
            return int(gc) <= 12
        except (TypeError, ValueError):
            pass
    mac_txt = f"{run.get('mac') or ''} {run.get('model') or ''} {run.get('chip') or ''}".lower()
    if re.search(r"\bm[1-6]\s+(pro|max|ultra)\b", mac_txt):
        return False
    return bool(re.search(r"\bm[1-6]\b", mac_txt))


def _is_series_x_run(run):
    txt = f"{run.get('profile') or ''} {run.get('scene') or ''} {run.get('fps_label') or ''}".lower()
    return ("series x" in txt) or bool(re.search(r"\bsx\b", txt))


def _is_4k_run(run):
    txt = f"{run.get('resolution') or ''} {run.get('profile') or ''} {run.get('fps_label') or ''}".lower()
    return bool(re.search(r"\b(?:4k|2160p?|3840x2160|4572x2572|4676x2572|5120x2560)\b", txt))


def _is_1080_1440_run(run):
    txt = f"{run.get('resolution') or ''} {run.get('profile') or ''} {run.get('fps_label') or ''}".lower()
    return bool(re.search(r"(?:1080|1440|1674|1728x1080|1920x1080|2560x1440|2976x1674|3440x1440|3k|retina)", txt))


def _parse_run_minutes(run):
    txt = f"{run.get('fps_label') or ''} {run.get('profile') or ''} {run.get('notes') or ''}".lower()
    best = 0.0
    for m in re.finditer(r"\b(\d+(?:\.\d+)?)\s*(?:min|mins|minutes|m)\b", txt):
        best = max(best, float(m.group(1)))
    for m in re.finditer(r"\b(\d+(?:\.\d+)?)\s*(?:h|hr|hrs|hours)\b", txt):
        best = max(best, float(m.group(1)) * 60.0)
    return best


def _is_ultrawide_1440_run(run):
    txt = f"{run.get('resolution') or ''} {run.get('profile') or ''} {run.get('fps_label') or ''}".lower()
    return "3440x1440" in txt


def _chip_family_bucket(run):
    fam = str(run.get("family") or run.get("chip") or "").strip().lower()
    m = re.search(r"m([1-6])", fam)
    if not m:
        return None
    return f"m{m.group(1)}"


def blocker_source_url(blocker, fallback_url=""):
    src = str((blocker or {}).get("source") or "").strip()
    m_gh = re.fullmatch(r"([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(\d+)", src)
    if m_gh:
        return f"https://github.com/{m_gh.group(1)}/issues/{m_gh.group(2)}", f"#{m_gh.group(2)}"
    m_cb = re.fullmatch(r"codeberg\.org/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(\d+)", src)
    if m_cb:
        return f"https://codeberg.org/{m_cb.group(1)}/issues/{m_cb.group(2)}", f"#{m_cb.group(2)}"
    return fallback_url or "", src


def top_active_blockers(project, limit=5):
    sev_rank = {"disqualifying": 0, "major_regression": 1, "warning": 2}
    active = [b for b in (project.get("blockers") or []) if b.get("impact_state") == "active"]
    active.sort(
        key=lambda b: (
            sev_rank.get(str(b.get("severity") or "").lower(), 9),
            -int(re.sub(r"\D", "", str(b.get("date") or ""))[:8] or "0"),
            str(b.get("id") or ""),
        )
    )
    out = []
    for b in active[:limit]:
        url, label = blocker_source_url(b, project.get("url") or "")
        out.append({
            "id": b.get("id") or "",
            "summary": b.get("summary") or "",
            "severity": b.get("severity") or "",
            "source_label": label,
            "source_url": url,
        })
    return out


def compact_works_highlights(works, tr_py, limit=3, max_chars=170, newest_first=True):
    items = list(works or [])
    if newest_first:
        items = items[-limit:][::-1]
    else:
        items = items[:limit]
    out = []
    for w in items:
        txt = str(tr_py(w) or "").strip()
        if len(txt) > max_chars:
            cut = txt[:max_chars]
            sp = max(cut.rfind("; "), cut.rfind(". "), cut.rfind(", "))
            if sp > 70:
                txt = cut[:sp].rstrip(".,; ") + "."
            else:
                txt = cut.rsplit(" ", 1)[0].rstrip(".,; ") + "..."
        if txt:
            out.append(txt)
    return out


def compute_mw_climb_tips(project, mw_res, t_py):
    """Show up to three actionable tips using the budget of the supplied score."""
    bd = mw_res["breakdown"]
    v21 = "perf_low" in bd
    if not mw_res.get("playable"):
        return [t_py("climb_playable")]

    priority = []
    if mw_res.get("s_gate_capped"):
        priority.append(t_py("climb_s_gate"))
    if mw_res.get("capped_self_reported"):
        priority.append(t_py("climb_verify_2nd_mac"))

    if float(bd.get("penalty") or 0.0) < 0:
        refs = [
            str(b.get("source") or b.get("id") or "?") for b in project.get("blockers") or []
            if b.get("impact_state") == "active"
            and MW_PENALTY_BY_SEV.get(str(b.get("severity") or "").strip().lower(), 0.0) < 0
        ]
        priority.append(t_py("climb_fix_regression").format(ref=", ".join(refs)))
    if mw_res.get("capped_self_reported"):
        return priority

    tips = []

    def suggest(field, limit, key, **values):
        gain = round(limit - float(bd.get(field) or 0.0), 2)
        if gain > 0.0:
            pts = f"{gain:.1f}" if gain >= 0.1 else f"{gain:.2f}"
            tips.append((gain, t_py(key).format(pts=pts, **values)))

    base = float(mw_res.get("fps_base_m1_m5" if v21 else "fps_base") or 0.0)
    if v21 and base >= 25.0:
        suggest("perf_base", 5.0, "climb_base_any")
    else:
        key = "climb_lift_base_air" if base else "climb_add_base_air"
        suggest("perf_base", 5.0, key if v21 else key + "_v20", fps=f"{base:.1f}")

    high = float(mw_res.get("fps_high") or 0.0)
    suggest("perf_high", 12.0 if v21 else 15.0, "climb_push_60fps", fps=f"{high:.1f}")
    if v21:
        if bd["perf_low"] == 0.0:
            priority.append(t_py("climb_add_low"))
        else:
            suggest("perf_low", 3.0, "climb_lift_low")

    console_key = "climb_console_4k" if v21 else "climb_console_4k_v20"
    if v21 and bd.get("perf_console") == 2.5:
        console_key = "climb_real_4k"
    suggest("perf_console", 4.0, console_key)
    suggest("breadth", 10.0, "climb_breadth_16g")
    suggest("stability", 12.0, "climb_stability" if v21 else "climb_stability_v20")
    suggest("visuals", 14.0, "climb_visuals")
    suggest("arch", 6.0, "climb_arm64")
    suggest("accessibility", 4.0, "climb_accessibility")

    tips.sort(key=lambda item: -item[0])
    return (priority + [msg for _, msg in tips])[:3]


def project_ram_floor(project, t_py=None):
    pid = project.get("id") or ""
    if pid in ("winmac-sahib453", "florida-driving-sim", "baremetalvi", "deya012-macos-metal", "vine-macos"):
        return t_py("ram_16_tuned") if t_py else "16 GB (tuned)"
    if pid == "neonframes-macbox-gdk":
        return "48 GB+"
    if pid in ("larp-macos", "zverdvd-m1-max", "metalx-saltignefer", "scarlettmac"):
        return "32 GB+"
    if not (project.get("scoring") or {}).get("playable"):
        return t_py("ram_tbd") if t_py else "TBD"
    return "24 GB+"


SHORT_MONTHS = {
    "en": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
    "es": ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"),
    "fr": ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."),
    "de": ("Jan.", "Feb.", "März", "Apr.", "Mai", "Juni", "Juli", "Aug.", "Sept.", "Okt.", "Nov.", "Dez."),
    "pt": ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"),
}


def format_short_date(dt, lang="en"):
    m_name = SHORT_MONTHS.get(lang, SHORT_MONTHS["en"])[dt.month - 1]
    if lang == "en":
        return f"{m_name} {dt.day}"
    if lang == "de":
        return f"{dt.day}. {m_name}"
    return f"{dt.day} {m_name}"


HOME_JS_UI_KEYS = (
    "theme_to_light", "theme_to_dark", "updated_prefix",
    "time_s_ago", "time_m_ago", "time_h_ago", "time_d_ago",
    "btn_badge", "btn_copied", "no_projects",
    "mw_grade_prefix", "pop_fast", "pop_native", "pop_private", "bar_cluster_projects",
    "mc_default", "mc_jump_all", "mc_jump_matching", "mc_m1_ram",
    "mc_v_16", "mc_v_24", "mc_v_32", "mc_v_48", "mc_gpu_old", "mc_gpu_new",
    "mc_hub_compare", "nav_bench", "mc_hub_16gb", "mc_hub_air_mod",
    "mc_typical_lbl", "mc_std_bench_lbl", "mc_clean_peak_lbl",
    "mc_early_sample", "mc_regression_only", "mc_no_verified", "mc_rec_label",
    "mc_air_warning", "mc_hub_cta", "mc_copy",
    "mt_empty", "mt_show_note", "mt_hide_note", "mt_stack_native",
    "mt_stack_hybrid", "mt_stack_fast", "ver_verified", "ver_self",
    "mt_note_toggle", "mt_show_all", "mt_show_less", "mt_loading",
    "wl_badge_std", "wl_badge_endurance", "wl_badge_open", "wl_badge_light",
    "lb_more_summary", "lb_archived_summary",
)


def build_checker_index(projects, mac_tests, tr_py, active_alerts=None, as_of_day=None):
    """Precompute all 35 (chip x ram) #mac-checker verdicts (stock, non-capped IQR + Standard Bench + Clean Peak)."""
    eligible_ids = {p["id"] for p in (projects or []) if eligible_project(p)}
    proj_by_id = {p["id"]: p for p in (projects or []) if p and p.get("id")}
    alert_ids = [a.get("blocker_id") for a in (active_alerts or []) if a.get("blocker_id")]

    as_of_dt = None
    if as_of_day and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(as_of_day)[:10]):
        as_of_dt = date.fromisoformat(str(as_of_day)[:10])
    else:
        dates = [d for d in (_run_date_iso(r) for r in (mac_tests or [])) if d is not None]
        as_of_dt = max(dates) if dates else date.today()

    def _clean_rank(r):
        return (
            -_test_native_fps(r),
            -int(re.sub(r"\D", "", str(r.get("tested_at") or r.get("date") or ""))[:8] or "0"),
            str(r.get("id") or ""),
        )

    def _pack_run(r, include_wl=False):
        pid = r.get("project_id") or ""
        pname = _short_port_name(pid, (proj_by_id.get(pid) or {}).get("name") or r.get("project") or "")
        obj = {
            "id": r.get("id") or "",
            "p": pname,
            "f": round(_test_native_fps(r), 1),
            "fm": _format_res_upscaler(r),
            "m": r.get("mac") or "",
            "r": int(r.get("ram_gb") or 0),
            "d": str(r.get("tested_at") or r.get("date") or "")[:10],
        }
        if include_wl:
            obj["wl"] = _workload_short_code(_classify_workload(r))
        return obj

    out = {}
    for chip in ("all", "m1", "m2", "m3", "m4", "m5", "m6"):
        for ram in ("all", "16", "24", "32", "48"):
            matched = [
                r for r in (mac_tests or [])
                if (chip == "all" or r.get("family") == chip)
                and matches_ram_bucket(r.get("ram_gb"), ram)
            ]
            verified = [r for r in matched if (r.get("verification") or r.get("status")) == "Verified"]
            clean = [
                r for r in verified
                if not is_regression(r)
                and not _is_non_stock_run(r)
                and not _is_capped_30_run(r)
                and _test_native_fps(r) > 0.0
            ]
            clean.sort(key=_clean_rank)
            std_runs = [r for r in clean if _classify_workload(r) == "standard"]
            best_std = std_runs[0] if std_runs else None
            best_peak = clean[0] if clean else None

            r14 = [r for r in clean if _run_date_iso(r) and 0 <= (as_of_dt - _run_date_iso(r)).days <= 14]
            r30 = [r for r in clean if _run_date_iso(r) and 0 <= (as_of_dt - _run_date_iso(r)).days <= 30]
            if len(r14) >= 5:
                iq_pool, iq_w = r14, "14d"
            elif len(r30) >= 3:
                iq_pool, iq_w = r30, "30d"
            else:
                iq_pool, iq_w = clean, "all"

            recs = []
            for run in clean:
                pid = run.get("project_id")
                if pid and pid in eligible_ids and pid not in recs:
                    recs.append(pid)
                    if len(recs) == 2:
                        break

            if chip == "m1" and ram == "24":
                status = "m1_no_24"
            elif best_peak:
                status = "ok"
            elif verified and all(is_regression(r) for r in verified):
                status = "regression_only"
            else:
                status = "no_evidence"

            entry = {"c": len(matched), "s": status}
            if iq_pool:
                vals = sorted(_test_native_fps(r) for r in iq_pool)
                entry["iq"] = [
                    round(_percentile_sorted(vals, 0.25), 1),
                    round(_percentile_sorted(vals, 0.50), 1),
                    round(_percentile_sorted(vals, 0.75), 1),
                    len(vals),
                    iq_w,
                ]
            if best_std:
                entry["sb"] = _pack_run(best_std, include_wl=False)
            if best_peak:
                entry["pk"] = _pack_run(best_peak, include_wl=True)
            if recs:
                entry["r"] = recs
            if ram == "16" and alert_ids:
                entry["a"] = alert_ids
            out[f"{chip}:{ram}"] = entry
    return out


def compute_mw_score_v2(project, mac_tests, as_of_day=None):
    """
    Deterministic MW-Score v2.0 (0-100 + Grade) hardware-normalized Apple Silicon engine.
    Preserves legacy p['score'] untouched; computes 6 objective pillars + live regression penalty.
    """
    act_key, act_label = compute_activity_status(project, as_of_day)
    sc = project.get("scoring") or {}
    playable = sc.get("playable") is True
    pid = project.get("id")

    if not playable:
        pre_total = round(_clamp(float(project.get("score") or 0.0) * 0.6, 0.0, 30.0), 1)
        grade = mw_grade_from_score(pre_total)
        return {
            "score": pre_total,
            "grade": grade,
            "grade_label": f"Grade {grade}",
            "playable": False,
            "capped_self_reported": False,
            "activity_key": act_key,
            "activity_status": act_label,
            "fps_base": 0.0,
            "fps_high": 0.0,
            "breakdown": {
                "base": pre_total,
                "perf": 0.0,
                "perf_base": 0.0,
                "perf_high": 0.0,
                "perf_console": 0.0,
                "visuals": 0.0,
                "stability": 0.0,
                "breadth": 0.0,
                "arch": 0.0,
                "accessibility": 0.0,
                "penalty": 0.0,
            },
        }

    base = 30.0
    ver = str(project.get("verification") or "")
    is_sr = (ver != "Verified")
    mw = project.get("mw_v2") or {}

    all_proj_runs = [
        r for r in (mac_tests or [])
        if r.get("project_id") == pid and not is_regression(r)
    ]
    verified_runs = [
        r for r in all_proj_runs
        if (r.get("verification") or r.get("status")) == "Verified"
    ]

    # Pillar 1: Hardware-Normalized Native Performance (0 - 24.0 pts, ZERO Frame Gen)
    # Primary Verified Speed (0-15) + Base/Air <=12c Merit (0-5) + Console Profile/Res (0-4)
    fps_base = 0.0
    fps_high = 0.0
    p1_base = 0.0
    p1_high = 0.0
    p1_console = 0.0
    if not is_sr:
        base_runs = [r for r in verified_runs if _is_base_air_run(r)]
        fps_base = max((_test_native_fps(r) for r in base_runs), default=0.0)
        fps_high = max((_test_native_fps(r) for r in verified_runs), default=0.0)
        p1_high = round(
            10.0 * min(fps_high / 30.0, 1.0)
            + 5.0 * _clamp((fps_high - 30.0) / 30.0, 0.0, 1.0),
            2,
        )
        p1_base = round(5.0 * min(fps_base / 25.0, 1.0), 2)
        for r in verified_runs:
            rfps = _test_native_fps(r)
            is_sx = _is_series_x_run(r)
            if is_sx and _is_4k_run(r) and rfps >= 25.0:
                p1_console = max(p1_console, 4.0)
            elif rfps >= 15.0 and ((is_sx and (_is_1080_1440_run(r) or _is_4k_run(r) or is_sx)) or _is_ultrawide_1440_run(r)):
                p1_console = max(p1_console, 2.5)
            else:
                p1_console = max(p1_console, 1.0)
    p1_total = round(min(24.0, p1_base + p1_high + p1_console), 2)

    # Pillar 2: Visuals, Ray Tracing & Display (0 - 14.0 pts)
    vis = mw.get("visuals")
    if isinstance(vis, dict):
        def _vscore(val, mx):
            if isinstance(val, bool):
                return mx if val else 0.0
            return _clamp(val or 0.0, 0.0, mx)

        rt_raw = vis.get("rt_tier", "none")
        if isinstance(rt_raw, str):
            rt_pts = MW_RT_POINTS.get(rt_raw.strip().lower(), 0.0)
        else:
            rt_pts = _clamp(rt_raw or 0.0, 0.0, 3.0)
        p2_total = round(
            min(
                14.0,
                _vscore(vis.get("world_lit"), 2.5)
                + _vscore(vis.get("characters_faces"), 2.5)
                + _vscore(vis.get("water_fog_color"), 2.5)
                + rt_pts
                + _clamp(vis.get("upscaling", 0.0), 0.0, 2.0)
                + _clamp(vis.get("display_polish", 0.0), 0.0, 1.5),
            ),
            2,
        )
    else:
        p2_total = round(_clamp(float(sc.get("rendering") or 0.0) * 14.0, 0.0, 14.0), 2)

    # Pillar 3: Stability, Endurance & Pacing (0 - 12.0 pts)
    st = mw.get("stability")
    if isinstance(st, dict):
        mins = float(st.get("endurance_min") or 0.0)
        if mins >= 120.0:
            end_pts = 7.5
        elif mins >= 60.0:
            end_pts = 6.0
        elif mins >= 30.0:
            end_pts = 4.0
        elif mins >= 10.0:
            end_pts = 2.0
        else:
            end_pts = 0.0
        pacing_pts = _clamp(st.get("pacing", 0.0), 0.0, 2.5)
        feat_pts = _clamp(st.get("features", 0.0), 0.0, 2.0)
        p3_total = round(min(12.0, end_pts + pacing_pts + feat_pts), 2)
    else:
        p3_total = round(_clamp(float(sc.get("stability") or 0.0) * 12.0, 0.0, 12.0), 2)

    # Pillar 4: Apple Silicon Breadth & 16 GB Survival (0 - 10.0 pts)
    if is_sr:
        buckets = {b for b in (_chip_family_bucket(r) for r in all_proj_runs) if b}
        p4_total = min(1.0, float(len(buckets)))
    else:
        buckets = {b for b in (_chip_family_bucket(r) for r in verified_runs) if b}
        fam_pts = min(4.0, float(len(buckets)))
        runs_16 = [r for r in verified_runs if matches_ram_bucket(r.get("ram_gb"), "16")]
        best_16_fps = max((_test_native_fps(r) for r in runs_16), default=0.0)
        best_16_min = max((_parse_run_minutes(r) for r in runs_16), default=0.0)
        if runs_16 and mw.get("survival_16gb_min"):
            best_16_min = max(best_16_min, float(mw.get("survival_16gb_min") or 0.0))
        if best_16_fps >= 20.0:
            ram16_pts = 4.0
        elif best_16_fps >= 15.0:
            ram16_pts = 3.0
        elif best_16_min >= 15.0:
            ram16_pts = 1.5
        else:
            ram16_pts = 0.0
        has_sx_mid = any(
            _is_series_x_run(r)
            and r.get("ram_gb") is not None
            and 16 <= int(r.get("ram_gb") or 0) <= 36
            and _test_native_fps(r) > 0.0
            for r in verified_runs
        )
        has_sx_high = any(
            _is_series_x_run(r)
            and _test_native_fps(r) >= 14.0
            for r in verified_runs
        )
        sx_pts = 2.0 if has_sx_mid else (1.0 if has_sx_high else 0.0)
        p4_total = round(min(10.0, fam_pts + ram16_pts + sx_pts), 2)

    # Pillar 5: Native Architecture & Post-Rosetta (0 - 6.0 pts)
    arch_tier = mw.get("arch_tier")
    if isinstance(arch_tier, str) and arch_tier in MW_ARCH_POINTS:
        p5_total = MW_ARCH_POINTS[arch_tier]
    elif project.get("pill_override") == "pill_arm64":
        p5_total = 6.0
    elif project.get("pill_override") == "pill_hybrid" or project.get("track") == "native":
        p5_total = 2.5
    else:
        p5_total = 1.5

    # Pillar 6: User Accessibility (0 - 4.0 pts)
    acc_tier = mw.get("accessibility_tier")
    if isinstance(acc_tier, str) and acc_tier in MW_ACCESS_POINTS:
        p6_total = MW_ACCESS_POINTS[acc_tier]
    elif get_supported_launchers(pid):
        p6_total = 3.0
    else:
        p6_total = 1.5

    # Live Regression Penalty (0.0 to -4.0 pts) from active blockers
    pen = 0.0
    for b in project.get("blockers") or []:
        if b.get("impact_state") == "active":
            sev = str(b.get("severity") or "").strip().lower()
            pen += MW_PENALTY_BY_SEV.get(sev, 0.0)
    penalty = round(max(-4.0, pen), 2)

    raw_total = base + p1_total + p2_total + p3_total + p4_total + p5_total + p6_total + penalty
    if is_sr:
        total = round(_clamp(raw_total, 0.0, 52.0), 1)
        grade = "C-" if total >= 40.0 else "D"
        grade_label = f"Grade {grade} · Unverified"
    else:
        total = round(_clamp(raw_total, 0.0, 100.0), 1)
        grade = mw_grade_from_score(total)
        grade_label = f"Grade {grade}"

    return {
        "score": total,
        "grade": grade,
        "grade_label": grade_label,
        "playable": True,
        "capped_self_reported": is_sr,
        "activity_key": act_key,
        "activity_status": act_label,
        "fps_base": round(fps_base, 1),
        "fps_high": round(fps_high, 1),
        "breakdown": {
            "base": base,
            "perf": p1_total,
            "perf_base": p1_base,
            "perf_high": p1_high,
            "perf_console": p1_console,
            "visuals": p2_total,
            "stability": p3_total,
            "breadth": p4_total,
            "arch": p5_total,
            "accessibility": p6_total,
            "penalty": penalty,
        },
    }


RE_V21_NON_STOCK = re.compile(
    r"pr\s+stack|open\s+prs|non-stock|seriesx-all-prs|local\s+tweak|all-prs|"
    r"\bmain(?:\s+\(?[0-9a-f]{7,40}\)?)?\s*\+\s*#\d+|"
    r"(?:\b|_)rt[_ -]+(?:max[_ -]+dist(?:ance)?|gi[_ -]+cadence|skip[_ -]+alpha)\b|"
    r"(?:\b|_)rt[_ -]+(?:dist(?:ance)?|cadence|alpha)[_ -]*(?:[=:]|cut|reduc|skip|off|disabled)|"
    r"\brt\s+(?:workload\s+)?(?:cuts?|reduced switches)\b|"
    r"\b(?:cut|reduced|shortened|lowered|skip(?:ped)?)\s+rt\s+(?:dist(?:ance)?|cadence|alpha)\b",
    re.I,
)
RE_V21_STD_BENCH = re.compile(
    r"(?:rush\s+hour|virage|built-in|bench-native|score-bench|bench\.sh|bench-ab)",
    re.I,
)
RE_V21_CAPPED_30 = re.compile(
    r"\bmenus?\b|\bintro\b|\bcutscene\b|"
    r"(?:flyover|prologue|corridor|cell|standing\s+still|on-foot|(?<!\d)(?:70|50)\s*%|traffic\s+0\.1|draw\s+0\.5|draw_scale=0\.5)",
    re.I,
)
RE_V21_REAL_4K = re.compile(
    r"(?:3840x2160|4096x|4572x2572|4676x2572|5120x2560|\b(?:4k|2160p?)\b)",
    re.I,
)
RE_V21_1440_UW = re.compile(r"(?:2560x1440|3440x1440|\b1440p\b)", re.I)
RE_V21_HW_RT = re.compile(
    r"(?:\bhw\s*(?:metal\s*)?rt\b|\bhw\s*dxr\b|hardware\s+(?:metal\s+)?rt|rays\s*=\s*1|"
    r"--hardware-rays|fds_ray_walks\s*=\s*1|larp_rt\s*=\s*hardware|"
    r"winmac_ray_queries\s*=\s*1|hardware\s+ray\s+queries)",
    re.I,
)


def _is_non_stock_run(run):
    """Return True for non-stock PR branches / local tweaks (excluded from MW-Score v2.1 & v2.2)."""
    if run.get("stock_build") is False:
        return True
    if str(run.get("run_class") or "").strip().lower() == "pr_branch":
        return True
    txt = " ".join(str(run.get(k) or "") for k in ("build_ref", "profile", "preset", "scene", "flags", "notes"))
    return bool(RE_V21_NON_STOCK.search(txt))


def _is_standard_bench_run(run):
    """Return True for repeatable standard benchmark suites (Rush Hour, VIrage, built-in, bench scripts)."""
    if str(run.get("run_class") or "").strip().lower() == "standard_bench":
        return True
    txt = " ".join(str(run.get(k) or "") for k in ("scene", "profile", "preset", "notes", "build_ref"))
    return bool(RE_V21_STD_BENCH.search(txt))


def _parse_run_minutes_v21(run):
    """Parse session duration in minutes, preferring explicit duration_min then scene/profile/notes."""
    if run.get("duration_min") is not None:
        try:
            val = float(run["duration_min"])
            if val > 0.0:
                return val
        except (TypeError, ValueError):
            pass
    best = 0.0
    for field in ("scene", "fps_label", "profile", "notes"):
        txt = str(run.get(field) or "").lower()
        # A sample count can sit immediately before a minimum-FPS field.
        txt = re.sub(r"\bn\s*=\s*\d+(?:\.\d+)?", "", txt)
        for m in re.finditer(r"\b(\d+)\s*m\s*(\d+)\s*s\b", txt):
            best = max(best, float(m.group(1)) + float(m.group(2)) / 60.0)
        for m in re.finditer(r"\b(\d+(?:\.\d+)?)\s*(?:min|mins|minutes|m)\b(?!\s*[=:])", txt):
            best = max(best, float(m.group(1)))
        for m in re.finditer(r"\b(\d+(?:\.\d+)?)\s*(?:h|hr|hrs|hours)\b", txt):
            best = max(best, float(m.group(1)) * 60.0)
    if best > 0.0:
        return best
    for field in ("scene", "fps_label", "profile", "notes"):
        txt = str(run.get(field) or "").lower()
        cleaned = re.sub(r"slowest\s*5\s*s|5-s\s+windows|>\s*\d+\s*s\b", "", txt)
        for m in re.finditer(r"\b(\d+(?:\.\d+)?)\s*(?:sec|secs|seconds|s)\b", cleaned):
            val = float(m.group(1))
            if val >= 20.0:
                best = max(best, val / 60.0)
        if best > 0.0:
            break
    return best


def _is_sub_720p_run(run):
    """Only the declared input height counts, before any upscale or display size."""
    internal = re.split(r"->|→", str(run.get("res_in") or run.get("resolution") or ""), maxsplit=1)[0]
    match = re.search(r"\b(?:\d+\s*[x×]\s*(\d+)|(\d+)p)\b", internal, re.I)
    return bool(match and int(match.group(1) or match.group(2)) < 720)


def _is_capped_30_run(run):
    """Cap light, reduced, sub-720p or short non-standard runs at 30 FPS."""
    if _is_sub_720p_run(run) or str(run.get("run_class") or "").strip().lower() in ("reduced", "light_scene"):
        return True
    txt = " ".join(str(run.get(k) or "") for k in ("scene", "profile", "preset", "notes"))
    if RE_V21_CAPPED_30.search(txt):
        return True
    dur = _parse_run_minutes_v21(run)
    if (not _is_standard_bench_run(run)) and (0.0 < dur < 5.0):
        return True
    return False


def _is_real_4k_run(run):
    """Return True only for real 4K render/output runs (strips Virtual 4K UI false positives)."""
    if _is_sub_720p_run(run):
        return False
    raw_txt = f"{run.get('resolution') or ''} {run.get('profile') or ''} {run.get('fps_label') or ''}".lower()
    cleaned = re.sub(r"virtual[\s-]+4k(?:\s+ui)?", "", raw_txt)
    res_txt = str(run.get("resolution") or "").lower()
    if (
        "virtual" in raw_txt
        and ("2560x1440" in res_txt or "1440p" in res_txt)
        and not re.search(r"3840x2160|4096x|4572x2572|4676x2572|5120x2560", res_txt)
    ):
        return False
    return bool(RE_V21_REAL_4K.search(cleaned))


def _extract_low_fps(run):
    """Read this run's measured 1% low. Other percentiles and windows are distinct."""
    if run.get("low1_fps") is not None:
        try:
            val = float(run["low1_fps"])
            if math.isfinite(val) and val >= 0.0:
                return val
        except (TypeError, ValueError):
            pass
    notes = str(run.get("notes") or "")
    # Keep parenthesized stats for this run, discard comparisons and cross-checks.
    comparison = r"\b(?:vs\.?|versus|earlier|previous|prior|other run|cross[- ]?check|compared (?:to|with))[\s:]+"
    notes = re.sub(r"\(\s*" + comparison + r"[^()]*\)", "", notes, flags=re.I)
    notes = re.split(comparison, notes, maxsplit=1, flags=re.I)[0]
    for pat in (
        r"(?<![\d.])1\s*%\s*low\b\s*[:=]?\s*(\d+(?:\.\d+)?)",
        r"\b(\d+(?:\.\d+)?)\s+(?:fps\s+)?1\s*%\s*low\b",
    ):
        m = re.search(pat, notes, re.I)
        if m:
            return float(m.group(1))
    return 0.0


def _extract_hitches_per_min(run):
    """Extract >100 ms hitch rate per minute from explicit fields or notes (None if unlogged)."""
    if run.get("hitches_per_min") is not None:
        try:
            val = float(run["hitches_per_min"])
            if val >= 0.0:
                return val
        except (TypeError, ValueError):
            pass
    dur = _parse_run_minutes_v21(run)
    if run.get("hitches_gt100ms") is not None and dur > 0.0:
        try:
            cnt = float(run["hitches_gt100ms"])
            if cnt >= 0.0:
                return round(cnt / dur, 3)
        except (TypeError, ValueError):
            pass
    notes = str(run.get("notes") or "")
    if re.search(r"(?:hitch|long\s+frame|>\s*100\s*ms)", notes, re.I):
        m_rate = re.search(r"(\d+(?:\.\d+)?)\s*(?:hitches|long\s+frames)?\s*/\s*min\b", notes, re.I)
        if m_rate:
            return float(m_rate.group(1))
        m_cnt = (
            re.search(r"\b(\d+)\s+(?:frames|hitches|gaps)\s*>\s*100\s*ms\b", notes, re.I)
            or re.search(r"hitches\s*>\s*100\s*ms\s*[:=]\s*(\d+)\b", notes, re.I)
        )
        if m_cnt and dur > 0.0:
            return round(float(m_cnt.group(1)) / dur, 3)
        if re.search(r"\b(?:0\s+(?:summary\s+)?hitches|hitches\s*=\s*0|0\s+errors/hitches|0\s+frames\s*>\s*100\s*ms)\b", notes, re.I):
            return 0.0
    return None


def _is_hw_rt_run_v21(run):
    """Return True when a benchmark run exercised Hardware Metal RT / DXR."""
    head = " ".join(str(run.get(k) or "") for k in ("profile", "preset", "scene"))
    if re.search(r"\b(?:rt\s+off|rays\s*=\s*0|rt\s*=\s*off)\b", head, re.I) and not RE_V21_HW_RT.search(head):
        return False
    return bool(RE_V21_HW_RT.search(head + " " + str(run.get("notes") or "")))


def compute_mw_score_v21(project, mac_tests, as_of_day=None):
    """
    Deterministic MW-Score v2.1 (0-100 + Grade) hardware-normalized Apple Silicon engine.
    Budget: 30 Playable base + 24 P1 + 14 P2 + 12 P3 + 10 P4 + 6 P5 + 4 P6 = 100.
    Binary anti-gaming rules (stock-only, real 4K, 30 FPS cap on reduced/light/<5m non-standard,
    hitch-capped endurance, non-M6 16 GB survival) + Grade S Excellence Gate.
    """
    act_key, act_label = compute_activity_status(project, as_of_day)
    sc = project.get("scoring") or {}
    playable = sc.get("playable") is True
    pid = project.get("id")

    if not playable:
        pre_total = round(_clamp(float(project.get("score") or 0.0) * 0.6, 0.0, 30.0), 1)
        grade = mw_grade_from_score(pre_total)
        return {
            "score": pre_total,
            "grade": grade,
            "grade_label": f"Grade {grade}",
            "playable": False,
            "capped_self_reported": False,
            "s_gate_capped": False,
            "activity_key": act_key,
            "activity_status": act_label,
            "fps_base": 0.0,
            "fps_high": 0.0,
            "low_fps": 0.0,
            "breakdown": {
                "base": pre_total,
                "perf": 0.0,
                "perf_base": 0.0,
                "perf_high": 0.0,
                "perf_low": 0.0,
                "perf_console": 0.0,
                "visuals": 0.0,
                "stability": 0.0,
                "breadth": 0.0,
                "arch": 0.0,
                "accessibility": 0.0,
                "penalty": 0.0,
            },
        }

    base = 30.0
    ver = str(project.get("verification") or "")
    is_sr = (ver != "Verified")
    mw = project.get("mw_v2") or {}

    all_proj_runs = [
        r for r in (mac_tests or [])
        if r.get("project_id") == pid and not is_regression(r)
    ]
    verified_runs = [
        r for r in all_proj_runs
        if (r.get("verification") or r.get("status")) == "Verified"
    ]
    stock_runs = [r for r in verified_runs if not _is_non_stock_run(r)]

    def _eff_fps(run):
        fps = _test_native_fps(run)
        if fps <= 0.0:
            return 0.0
        return min(fps, 30.0) if _is_capped_30_run(run) else fps

    # Pillar 1: Native Performance (0 - 24.0, verified stock runs only; 0.0 for Self-reported)
    p1_high = 0.0
    p1_low = 0.0
    p1_base = 0.0
    p1_console = 0.0
    fps_high = 0.0
    low_fps = 0.0
    best_base_m1_m5 = 0.0
    best_base_any = 0.0
    if not is_sr:
        for r in stock_runs:
            ef = _eff_fps(r)
            if ef <= 0.0:
                continue
            fps_high = max(fps_high, ef)
            low_fps = max(low_fps, _extract_low_fps(r))
        p1_high = round(12.0 * min(fps_high / 60.0, 1.0), 2)
        p1_low = round(3.0 * min(low_fps / 30.0, 1.0), 2)

        base_runs = [
            r for r in stock_runs
            if _is_base_air_run(r)
            and (_is_standard_bench_run(r) or not (0.0 < _parse_run_minutes_v21(r) < 3.0))
        ]
        best_base_m1_m5 = max(
            (_eff_fps(r) for r in base_runs if _chip_family_bucket(r) in ("m1", "m2", "m3", "m4", "m5")),
            default=0.0,
        )
        best_base_any = max((_eff_fps(r) for r in base_runs), default=0.0)
        p1_base = round(
            3.0 * min(best_base_m1_m5 / 25.0, 1.0)
            + 2.0 * min(best_base_any / 30.0, 1.0),
            2,
        )

        for r in stock_runs:
            ef = _eff_fps(r)
            if ef <= 0.0:
                continue
            is_sx = _is_series_x_run(r)
            capped = _is_capped_30_run(r)
            if is_sx and _is_real_4k_run(r) and (not capped) and ef >= 25.0:
                p1_console = max(p1_console, 4.0)
            elif is_sx and ef >= 18.0:
                p1_console = max(p1_console, 2.5)
            else:
                res_txt = f"{r.get('resolution') or ''} {r.get('profile') or ''} {r.get('fps_label') or ''}"
                if (is_sx and ef >= 12.0) or (bool(RE_V21_1440_UW.search(res_txt)) and ef >= 15.0):
                    p1_console = max(p1_console, 1.0)
    p1_total = round(min(24.0, p1_high + p1_low + p1_base + p1_console), 2)

    # Pillar 2: Visuals, RT & Display (0 - 14.0)
    vis = mw.get("visuals")
    if isinstance(vis, dict):
        def _vscore(val, mx):
            if isinstance(val, bool):
                return mx if val else 0.0
            return _clamp(val or 0.0, 0.0, mx)

        rt_raw = vis.get("rt_tier", "none")
        if isinstance(rt_raw, str):
            rt_key = rt_raw.strip().lower()
            if rt_key == "hw":
                has_hw_20 = (not is_sr) and any(
                    _is_hw_rt_run_v21(r) and _eff_fps(r) >= 20.0 for r in stock_runs
                )
                rt_pts = 3.0 if has_hw_20 else 2.0
            else:
                rt_pts = MW_RT_POINTS.get(rt_key, 0.0)
        else:
            rt_pts = _clamp(rt_raw or 0.0, 0.0, 3.0)
        p2_total = round(
            min(
                14.0,
                _vscore(vis.get("world_lit"), 2.5)
                + _vscore(vis.get("characters_faces"), 2.5)
                + _vscore(vis.get("water_fog_color"), 2.5)
                + rt_pts
                + _clamp(vis.get("upscaling", 0.0), 0.0, 2.0)
                + _clamp(vis.get("display_polish", 0.0), 0.0, 1.5),
            ),
            2,
        )
    else:
        p2_total = round(_clamp(float(sc.get("rendering") or 0.0) * 14.0, 0.0, 14.0), 2)

    # Pillar 3: Stability, Endurance & Pacing (0 - 12.0, hitch-capped)
    st = mw.get("stability")
    if isinstance(st, dict):
        mins = float(st.get("endurance_min") or 0.0)
        if mins >= 120.0:
            end_pts = 7.5
        elif mins >= 60.0:
            end_pts = 6.0
        elif mins >= 30.0:
            end_pts = 4.0
        elif mins >= 10.0:
            end_pts = 2.0
        else:
            end_pts = 0.0
        hitch_rate = st.get("soak_hitches_per_min")
        if hitch_rate is not None:
            try:
                hitch_rate = float(hitch_rate)
            except (TypeError, ValueError):
                hitch_rate = None
        else:
            soaks = [r for r in stock_runs if _parse_run_minutes_v21(r) >= 30.0]
            if soaks:
                longest_soak = max(
                    soaks,
                    key=lambda r: (
                        _parse_run_minutes_v21(r),
                        1 if _extract_hitches_per_min(r) is not None else 0,
                        str(r.get("id") or ""),
                    ),
                )
                hitch_rate = _extract_hitches_per_min(longest_soak)
        if hitch_rate is not None:
            if hitch_rate <= 0.5:
                end_pts = min(end_pts, 7.5)
            elif hitch_rate <= 1.5:
                end_pts = min(end_pts, 6.0)
            else:
                end_pts = min(end_pts, 4.0)
        elif mins >= 120.0:
            end_pts = min(end_pts, 6.0)
        pacing_pts = _clamp(st.get("pacing", 0.0), 0.0, 2.5)
        feat_pts = _clamp(st.get("features", 0.0), 0.0, 2.0)
        p3_total = round(min(12.0, end_pts + pacing_pts + feat_pts), 2)
    else:
        p3_total = round(_clamp(float(sc.get("stability") or 0.0) * 12.0, 0.0, 12.0), 2)

    # Pillar 4: Breadth & 16 GB Survival (0 - 10.0)
    if is_sr:
        buckets = {b for b in (_chip_family_bucket(r) for r in all_proj_runs) if b}
        p4_total = min(1.0, float(len(buckets)))
    else:
        best_by_gen = {}
        for r in stock_runs:
            g = _chip_family_bucket(r)
            if g:
                best_by_gen[g] = max(best_by_gen.get(g, 0.0), _eff_fps(r))
        fam_pts = min(4.0, sum(1.0 if fps >= 15.0 else 0.5 for fps in best_by_gen.values()))

        runs_16 = [r for r in stock_runs if 1 <= int(r.get("ram_gb") or 0) <= 16]
        runs_16_non_m6 = [r for r in runs_16 if _chip_family_bucket(r) in ("m1", "m2", "m3", "m4", "m5")]
        best_16_fps = max((_eff_fps(r) for r in runs_16), default=0.0)
        best_16_non_m6 = max((_eff_fps(r) for r in runs_16_non_m6), default=0.0)
        best_16_min = max((_parse_run_minutes_v21(r) for r in runs_16), default=0.0)
        if runs_16 and mw.get("survival_16gb_min"):
            best_16_min = max(best_16_min, float(mw.get("survival_16gb_min") or 0.0))
        has_18_for_15m = any(_eff_fps(r) >= 18.0 and _parse_run_minutes_v21(r) >= 15.0 for r in runs_16)
        if best_16_non_m6 >= 15.0 and (best_16_fps >= 20.0 or has_18_for_15m):
            ram16_pts = 4.0
        elif best_16_non_m6 >= 15.0:
            ram16_pts = 3.0
        elif best_16_fps >= 15.0 or best_16_min >= 15.0:
            ram16_pts = 2.0
        else:
            ram16_pts = 0.0

        has_sx_mid = any(
            _is_series_x_run(r)
            and r.get("ram_gb") is not None
            and 16 <= int(r.get("ram_gb") or 0) <= 36
            and _eff_fps(r) >= 15.0
            for r in stock_runs
        )
        has_sx_high = any(
            _is_series_x_run(r)
            and r.get("ram_gb") is not None
            and int(r.get("ram_gb") or 0) >= 48
            and _eff_fps(r) >= 15.0
            for r in stock_runs
        )
        sx_pts = 2.0 if has_sx_mid else (1.0 if has_sx_high else 0.0)
        p4_total = round(min(10.0, fam_pts + ram16_pts + sx_pts), 2)

    # Pillar 5: Native Architecture & Post-Rosetta (0 - 6.0)
    arch_tier = mw.get("arch_tier")
    if isinstance(arch_tier, str) and arch_tier in MW_ARCH_POINTS:
        p5_total = MW_ARCH_POINTS[arch_tier]
    elif project.get("pill_override") == "pill_arm64":
        p5_total = 6.0
    elif project.get("pill_override") == "pill_hybrid" or project.get("track") == "native":
        p5_total = 2.5
    else:
        p5_total = 1.5

    # Pillar 6: User Accessibility (0 - 4.0)
    acc_tier = mw.get("accessibility_tier")
    if isinstance(acc_tier, str) and acc_tier in MW_ACCESS_POINTS:
        p6_total = MW_ACCESS_POINTS[acc_tier]
    elif get_supported_launchers(pid):
        p6_total = 3.0
    else:
        p6_total = 1.5

    # Live Regression Penalty (0.0 to -4.0)
    pen = 0.0
    for b in project.get("blockers") or []:
        if b.get("impact_state") == "active":
            sev = str(b.get("severity") or "").strip().lower()
            pen += MW_PENALTY_BY_SEV.get(sev, 0.0)
    penalty = round(max(-4.0, pen), 2)

    raw_total = base + p1_total + p2_total + p3_total + p4_total + p5_total + p6_total + penalty
    s_gate_capped = False
    if is_sr:
        total = round(_clamp(raw_total, 0.0, 52.0), 1)
        grade = "C-" if total >= 40.0 else "D"
        grade_label = f"Grade {grade} · Unverified"
    else:
        total = round(_clamp(raw_total, 0.0, 100.0), 1)
        if raw_total >= 90.0 or total >= 90.0:
            cond_a = any(
                str(r.get("frame_generation") or "").lower() == "off"
                and not _is_capped_30_run(r) and _eff_fps(r) >= 40.0 and _extract_low_fps(r) >= 25.0
                for r in stock_runs
            )
            cond_b = best_base_m1_m5 >= 18.0
            cond_c = penalty == 0.0
            if not (cond_a and cond_b and cond_c):
                total = 89.9
                s_gate_capped = True
        grade = mw_grade_from_score(total)
        grade_label = f"Grade {grade}"

    return {
        "score": total,
        "grade": grade,
        "grade_label": grade_label,
        "playable": True,
        "capped_self_reported": is_sr,
        "s_gate_capped": s_gate_capped,
        "activity_key": act_key,
        "activity_status": act_label,
        "fps_base": round(best_base_any, 1),
        "fps_base_m1_m5": round(best_base_m1_m5, 1),
        "fps_high": round(fps_high, 1),
        "low_fps": round(low_fps, 1),
        "breakdown": {
            "base": base,
            "perf": p1_total,
            "perf_base": p1_base,
            "perf_high": p1_high,
            "perf_low": p1_low,
            "perf_console": p1_console,
            "visuals": p2_total,
            "stability": p3_total,
            "breadth": p4_total,
            "arch": p5_total,
            "accessibility": p6_total,
            "penalty": penalty,
        },
    }


def resolve_active_mw_scores(project, mac_tests, meta=None, as_of_day=None):
    """
    Return (primary, preview) MW-Score dicts controlled by meta['mw_score_mode'].
    - 'preview_v21': primary=v2.0, preview=v2.1
    - 'v21': primary=v2.1, preview=None
    - otherwise: primary=v2.0, preview=None
    """
    mode = str((meta or {}).get("mw_score_mode") or "v20").strip().lower()
    if mode == "v21":
        return compute_mw_score_v21(project, mac_tests, as_of_day=as_of_day), None
    if mode == "preview_v21":
        return (
            compute_mw_score_v2(project, mac_tests, as_of_day=as_of_day),
            compute_mw_score_v21(project, mac_tests, as_of_day=as_of_day),
        )
    return compute_mw_score_v2(project, mac_tests, as_of_day=as_of_day), None


def _mw_version_label(meta=None):
    return "MW-Score v2.1" if str((meta or {}).get("mw_score_mode") or "").strip().lower() == "v21" else "MW-Score v2.0"


MW_V22_BAND_TARGETS = {
    "entry_legacy": 24.0,
    "entry_modern": 30.0,
    "mid_pro": 45.0,
    "flagship": 60.0,
}
MW_V22_SILICON_TARGETS = {
    ("m1", "base"): 18.0, ("m1", "pro"): 26.0, ("m1", "max"): 34.0,
    ("m2", "base"): 20.0, ("m2", "pro"): 30.0, ("m2", "max"): 40.0,
    ("m3", "base"): 24.0, ("m3", "pro"): 36.0, ("m3", "max"): 48.0,
    ("m4", "base"): 27.0, ("m4", "pro"): 42.0, ("m4", "max"): 54.0,
    ("m5", "base"): 30.0, ("m5", "pro"): 46.0, ("m5", "max"): 60.0,
}
MW_V22_ARCH_POINTS = {
    "rosetta_d3dmetal": (1, 1.5),
    "rosetta_direct_metal": (1, 2.0),
    "fex_d3dmetal": (2, 3.0),
    "arm64_d3dmetal": (2, 3.0),
    "wine_arm64_metal": (3, 4.0),
    "arm64_direct_metal": (3, 4.0),
    "zero_wine_mast": (4, 5.0),
    "zero_wine_direct_air": (4, 5.0),
    "pure_arm64": (5, 6.0),
    "pure_arm64_aot": (5, 6.0),
}
RE_V22_TESTER_BY = re.compile(r"\bby\s+@?([A-Za-z0-9][A-Za-z0-9_.-]{1,38})\b")
V22_TESTER_STOPWORDS = frozenset({
    "default", "design", "the", "a", "an", "author", "user", "tester", "community", "apple", "metal", "gpu", "cpu",
})
RE_V22_BATTERY = re.compile(r"\bbattery\b", re.I)
RE_V22_AC_POWER = re.compile(r"\b(?:ac\s*power|on\s+ac|power\s+adapter|plugged\s+in)\b|\bAC\b")
RE_V22_NOT_AC = re.compile(r"\b(?:not|no|without)\s+(?:on\s+)?(?:ac\b|power\s+adapter|plugged\s+in)", re.I)
RE_V22_NON_GAMEPLAY = re.compile(r"\b(?:menus?|intro|cutscene|flyover)\b", re.I)
RE_V22_WORLD_BAL = re.compile(r"\bworld\s*[:=]?\s*balanced\b", re.I)
RE_V22_WORLD_LIGHT = re.compile(
    r"\bworld\s*[:=]?\s*light\b|"
    r"\b(?:70/50/50|70/70/70|70/20/20|50/50|50/20/20)\b|"
    r"(?:draw|peds?|traffic|crowd)[^\n,.;]{0,20}(?:70|50|20)\s*%|"
    r"(?:70|50|20)\s*%\s*(?:draw|peds?|traffic|crowd|density)|"
    r"\b(?:draw_scale|crowd_density)\s*[=:]\s*0\.[0-8]\d*\b|"
    r"\b(?:draw|traffic)\s+0\.[0-8]\d*\b",
    re.I,
)
RE_V22_RT_OFF = re.compile(r"\brt\s*[:=]?\s*off\b|\bbvh(?:_builder)?\s*=\s*0\b|\brays\s*=\s*0\b", re.I)


def _extract_tester_key(run):
    """Extract normalized per-tester key for v2.2 deduplication."""
    for field in ("author", "tester"):
        raw = str(run.get(field) or "").strip().lstrip("@")
        if raw:
            return raw.lower()
    notes = str(run.get("notes") or "")
    for m in RE_V22_TESTER_BY.finditer(notes):
        cand = m.group(1).strip(".,;:()").lower()
        if cand and cand not in V22_TESTER_STOPWORDS:
            return cand
    for field in ("source_url", "source_label", "id"):
        raw = str(run.get(field) or "").strip()
        if raw:
            return raw.lower()
    return "unknown"


def _v22_is_battery_run(run):
    """Return True for battery-powered runs unless explicitly on AC / power adapter."""
    pw = str(run.get("power") or "").strip().lower()
    if pw == "battery":
        return True
    if pw == "ac":
        return False
    txt = " ".join(str(run.get(k) or "") for k in ("notes", "scene", "profile", "preset"))
    if not RE_V22_BATTERY.search(txt):
        return False
    return not (RE_V22_AC_POWER.search(txt) and not RE_V22_NOT_AC.search(txt))


def _v22_is_non_gameplay_run(run):
    """Return True for non-gameplay scenes (menus, intro, cutscene, flyover)."""
    if str(run.get("run_class") or "").strip().lower() == "light_scene":
        return True
    txt = " ".join(str(run.get(k) or "") for k in ("scene", "profile", "preset", "notes"))
    cleaned = re.sub(r"\bskip\s+intro\b", "", txt, flags=re.I)
    return bool(RE_V22_NON_GAMEPLAY.search(cleaned))


def _v22_gen_and_tier(run):
    """Return (family, tier) where tier is base(<=12c), pro(13-24c), max(>=30c), or None."""
    fam = _chip_family_bucket(run)
    cores = _parse_gpu_cores(run)
    mac_low = f"{run.get('mac') or ''} {run.get('chip') or ''}".lower()
    if fam is None:
        m_fam = re.search(r"\bm([1-6])\b", mac_low)
        if m_fam:
            fam = f"m{m_fam.group(1)}"
    if cores is None:
        if re.search(r"\bm[1-6]\s+ultra\b", mac_low):
            cores = 60
        elif re.search(r"\bm[1-6]\s+max\b", mac_low):
            cores = 32
        elif re.search(r"\bm[1-6]\s+pro\b", mac_low):
            cores = 16
        elif fam in ("m1", "m2", "m3", "m4", "m5", "m6"):
            cores = 10
    if cores is None or fam is None:
        return fam, None
    if cores >= 30:
        return fam, "max"
    if 13 <= cores <= 24:
        return fam, "pro"
    if cores <= 12:
        return fam, "base"
    return fam, None


def _v22_hardware_band(run):
    """Classify a run into one of the 4 v2.2 hardware bands, or None if unbanded (25-29c or M6 <=12c)."""
    fam, tier = _v22_gen_and_tier(run)
    if tier == "max":
        return "flagship"
    if tier == "pro":
        return "mid_pro"
    if tier == "base":
        if fam in ("m1", "m2"):
            return "entry_legacy"
        if fam in ("m3", "m4", "m5"):
            return "entry_modern"
        return None
    return None


def _v22_internal_dims(run):
    """Extract internal (width, height) pixels before upscaling, or None if unknown."""
    res_in = str(run.get("res_in") or "").strip()
    if res_in:
        dims = _parse_res_dims(res_in)
        if dims:
            return dims
    res_raw = str(run.get("resolution") or "").strip()
    if "->" in res_raw or "→" in res_raw:
        left, right = re.split(r"->|→", res_raw, maxsplit=1)
        dims = _parse_res_dims(left)
        if dims:
            return dims
        m_pct = re.match(r"^\s*(\d{2,3})\s*%\s*$", left)
        r_dims = _parse_res_dims(right)
        if m_pct and r_dims:
            pct = int(m_pct.group(1))
            if 20 <= pct <= 200:
                return (int(round(r_dims[0] * pct / 100.0)), int(round(r_dims[1] * pct / 100.0)))
    scale_pct = _estimate_render_scale_pct(run)
    out_dims = _parse_res_dims(run.get("res_out") or res_raw or run.get("profile") or "")
    if scale_pct is not None and out_dims:
        return (
            int(round(out_dims[0] * float(scale_pct) / 100.0)),
            int(round(out_dims[1] * float(scale_pct) / 100.0)),
        )
    return None


def _v22_internal_height(run):
    """Extract internal vertical resolution height (pixels) before upscaling, or None if unknown."""
    dims = _v22_internal_dims(run)
    return dims[1] if dims else None


def _v22_res_factor_px(run):
    """Pixel-area internal resolution multiplier anchored strictly at 720p (1280x720 = 921,600 px) = 1.00."""
    dims = _v22_internal_dims(run)
    if not dims:
        return 1.0
    w, h = dims
    ratio = math.sqrt(float(w * h) / 921600.0)
    if ratio < 1.0:
        return max(0.75, round(ratio, 4))
    if ratio <= 1.5:
        return round(1.0 + 0.12 * ((ratio - 1.0) / 0.5), 4)
    if ratio <= 2.0:
        return round(1.12 + 0.10 * ((ratio - 1.5) / 0.5), 4)
    if ratio <= 3.0:
        return round(1.22 + 0.10 * ((ratio - 2.0) / 1.0), 4)
    return 1.32


_v22_res_factor = _v22_res_factor_px


def _v22_density_factor(run):
    """World density fairness factor: 1.00 stock/full, 0.92 World: Balanced, 0.85 explicit <100% density."""
    wd = str(run.get("world_density") or "").strip().lower()
    if wd in ("full", "100", "100%", "stock"):
        return 1.0
    if wd == "balanced":
        return 0.92
    if wd in ("light", "reduced", "low"):
        return 0.85
    for key in ("draw_scale", "crowd_density"):
        val = run.get(key)
        if val is not None:
            try:
                if float(val) < 1.0:
                    return 0.85
            except (TypeError, ValueError):
                pass
    txt = " ".join(str(run.get(k) or "") for k in ("profile", "preset", "scene", "notes"))
    if RE_V22_WORLD_LIGHT.search(txt):
        return 0.85
    if RE_V22_WORLD_BAL.search(txt):
        return 0.92
    return 1.0


def _v22_rt_factor(run, fam=None):
    """RT fairness factor: 1.00 for HW RT on M3-M6 and ANY RT on M1/M2; 0.80 for explicit RT Off on M3-M6."""
    if fam is None:
        fam, _ = _v22_gen_and_tier(run)
    if fam in ("m1", "m2"):
        return 1.0
    rt_f = str(run.get("rt") or run.get("rt_mode") or "").strip().lower()
    if rt_f in ("off", "0", "disabled", "none"):
        return 0.80
    txt = " ".join(str(run.get(k) or "") for k in ("profile", "preset", "scene", "notes"))
    head = RE_NOTES_COMPARISON.split(txt, maxsplit=1)[0]
    if RE_V22_RT_OFF.search(head) and not _is_hw_rt_run_v21(run):
        return 0.80
    return 1.0


def _v22_arch_level_and_pts(project):
    """Map project architecture onto the balanced 5-level v2.2 ladder (+1.0 per eliminated layer)."""
    mw = project.get("mw_v2") or {}
    explicit = str(mw.get("arch_tier_v22") or "").strip().lower()
    if explicit in MW_V22_ARCH_POINTS:
        return MW_V22_ARCH_POINTS[explicit]
    arch_tier = str(mw.get("arch_tier") or "").strip().lower()
    track = str(project.get("track") or "").strip().lower()
    pill = str(project.get("pill_override") or "").strip().lower()
    if pill == "pill_arm64" or arch_tier in ("pure_arm64_aot", "pure_arm64"):
        return (5, 6.0)
    if track == "native" and arch_tier == "arm64_default":
        return (4, 5.0)
    if arch_tier in ("arm64_default", "arm64_optin"):
        return (3, 4.0) if pill == "pill_hybrid" else (2, 3.0)
    if arch_tier in MW_V22_ARCH_POINTS:
        return MW_V22_ARCH_POINTS[arch_tier]
    if pill == "pill_hybrid" or track == "native":
        return (1, 2.0)
    return (1, 1.5)


def compute_mw_score_v22_beta(project, mac_tests, as_of_day=None):
    """
    Non-breaking MW-Score v2.2 Candidate A+ shadow calibration engine (target Jan 15).
    Budget: 30 Playable base + 24 P1 (14+3+2+3+2) + 14 P2 + 12 P3 + 10 P4 + 6 P5 + 4 P6 = 100.
    Strict FG=0 clean pool, 5x3 silicon target normalization, pixel-area res_factor_px,
    world density & RT fairness, per-tester best clean efficiency, Empirical-Bayes shrinkage,
    strictly additive M1-M2 legacy credit, balanced 5-level P5 ladder, separate Coverage,
    3 orthogonal non-scored axes, and concise qualitative readiness_hints.
    """
    act_key, act_label = compute_activity_status(project, as_of_day)
    sc = project.get("scoring") or {}
    playable = sc.get("playable") is True
    pid = project.get("id")
    arch_lvl, p5_total = _v22_arch_level_and_pts(project)

    post_rosetta_lbl = (
        "Pure ARM64" if arch_lvl >= 5
        else ("Zero-Wine Mast" if arch_lvl == 4
              else ("ARM64 Wine + Metal" if arch_lvl == 3
                    else ("ARM64 Wine/FEX" if arch_lvl == 2 else "Rosetta 2")))
    )

    if not playable:
        pre_total = round(_clamp(float(project.get("score") or 0.0) * 0.6, 0.0, 30.0), 1)
        grade = mw_grade_from_score(pre_total)
        return {
            "score": pre_total,
            "grade": grade,
            "grade_label": f"Grade {grade}",
            "playable": False,
            "capped_self_reported": False,
            "s_gate_capped": False,
            "activity_key": act_key,
            "activity_status": act_label,
            "coverage": {
                "tier": "Low",
                "bands": 0,
                "bands_list": [],
                "testers": 0,
                "testers_all": 0,
                "fg0_runs_21d": 0,
                "fg0_runs_total": 0,
                "window_stale": False,
                "unbanded_runs": 0,
                "label": "0/4 bands · 0 testers",
            },
            "axes": {
                "air_16gb": "Unverified",
                "fg_ane_pacing": "Pending",
                "post_rosetta": post_rosetta_lbl,
            },
            "readiness_hints": [],
            "breakdown": {
                "base": pre_total,
                "perf": 0.0,
                "perf_speed": 0.0,
                "perf_entry": 0.0,
                "perf_legacy": 0.0,
                "perf_low": 0.0,
                "perf_hires": 0.0,
                "visuals": 0.0,
                "stability": 0.0,
                "breadth": 0.0,
                "arch": 0.0,
                "accessibility": 0.0,
                "penalty": 0.0,
            },
        }

    base = 30.0
    ver = str(project.get("verification") or "")
    is_sr = (ver != "Verified")
    mw = project.get("mw_v2") or {}

    if as_of_day and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(as_of_day)[:10]):
        as_of_dt = date.fromisoformat(str(as_of_day)[:10])
    else:
        dates = [d for d in (_run_date_iso(r) for r in (mac_tests or [])) if d is not None]
        as_of_dt = max(dates) if dates else date(2027, 1, 2)

    all_proj_runs = [
        r for r in (mac_tests or [])
        if r.get("project_id") == pid and not is_regression(r)
    ]
    verified_runs = [
        r for r in all_proj_runs
        if (r.get("verification") or r.get("status")) == "Verified"
    ]
    stock_runs = [r for r in verified_runs if not _is_non_stock_run(r)]

    def _is_clean_fg0_run(run):
        if str(run.get("frame_generation") or "").strip().lower() != "off":
            return False
        if _test_native_fps(run) <= 0.0:
            return False
        if _v22_is_battery_run(run) or _v22_is_non_gameplay_run(run):
            return False
        dur = _parse_run_minutes_v21(run)
        if (not _is_standard_bench_run(run)) and (0.0 < dur < 3.0):
            return False
        return True

    # Strict FG=0 pool for P1 with 21-day rolling window (stale fallback instead of fabricating zeros)
    fg0_all = [r for r in stock_runs if _is_clean_fg0_run(r)]
    fg0_21d = [
        r for r in fg0_all
        if _run_date_iso(r) is not None and 0 <= (as_of_dt - _run_date_iso(r)).days <= 21
    ]
    if fg0_21d:
        fg0_pool = fg0_21d
        window_stale = False
    elif fg0_all:
        fg0_pool = fg0_all
        window_stale = True
    else:
        fg0_pool = []
        window_stale = False

    # Per-tester best clean normalized efficiency (running a 1440p stress test or World: Light never drags down)
    tester_modern = {}
    tester_entry = {}
    tester_legacy = {}
    tester_low = {}
    tester_unbanded = {}
    bands_seen = set()
    unbanded_fg0 = []

    for r in fg0_pool:
        fam, tier = _v22_gen_and_tier(r)
        band = _v22_hardware_band(r)
        if band:
            bands_seen.add(band)
        else:
            unbanded_fg0.append(r)

        fps = _test_native_fps(r)
        rfac = _v22_res_factor_px(r)
        dfac = _v22_density_factor(r)
        rtfac = _v22_rt_factor(r, fam)
        tester = _extract_tester_key(r)
        target = MW_V22_SILICON_TARGETS.get((fam, tier))

        if target is None:
            u_target = 36.0 if (fam == "m6" and tier == "base") else 40.0
            u_eff = min(1.0, (fps * rfac * dfac * rtfac) / u_target)
            tester_unbanded[tester] = max(tester_unbanded.get(tester, 0.0), u_eff)
        else:
            eff = min(1.0, (fps * rfac * dfac * rtfac) / target)
            if fam in ("m3", "m4", "m5") and tier in ("base", "pro", "max"):
                tester_modern[tester] = max(tester_modern.get(tester, 0.0), eff)
                if tier == "base":
                    tester_entry[tester] = max(tester_entry.get(tester, 0.0), eff)
            elif fam in ("m1", "m2") and tier in ("base", "pro", "max"):
                tester_legacy[tester] = max(tester_legacy.get(tester, 0.0), eff)

        low_v = _extract_low_fps(r)
        if low_v > 0.0:
            low_target = (0.65 * target) if target else 23.4
            low_eff = min(1.0, (low_v * rfac * dfac * rtfac) / low_target)
            tester_low[tester] = max(tester_low.get(tester, 0.0), low_eff)

    def _eb_p65(vals, mu0=0.35, k=2.0):
        if not vals:
            return 0.0
        sv = sorted(vals)
        raw = _percentile_sorted(sv, 0.65)
        n = float(len(sv))
        return (n * raw + k * mu0) / (n + k)

    bands_list = sorted(bands_seen)
    bands_covered = len(bands_list)
    testers_fg0 = {_extract_tester_key(r) for r in fg0_pool}
    testers_all_stock = {_extract_tester_key(r) for r in stock_runs}

    # Pillar 1: Candidate A+ Normalized Native Performance (24.0 = 14 + 3 + 2 + 3 + 2)
    p1_speed = 0.0
    p1_entry = 0.0
    p1_legacy = 0.0
    p1_low = 0.0
    p1_hires = 0.0
    if not is_sr:
        mod_eb = _eb_p65(list(tester_modern.values()), mu0=0.35, k=2.0)
        leg_fb = 0.72 * _eb_p65(list(tester_legacy.values()), mu0=0.35, k=2.0) if tester_legacy else 0.0
        if tester_modern or tester_legacy:
            p1_speed = round(14.0 * max(mod_eb, leg_fb), 2)
        elif tester_unbanded:
            p1_speed = round(14.0 * _eb_p65(list(tester_unbanded.values()), mu0=0.35, k=2.0) * 0.75, 2)

        if tester_entry:
            n_e = len(tester_entry)
            raw_e = _percentile_sorted(sorted(tester_entry.values()), 0.65)
            p1_entry = round(3.0 * raw_e * (n_e / (n_e + 1.0)), 2)

        if tester_legacy:
            top3_leg = sorted(tester_legacy.values(), reverse=True)[:3]
            p1_legacy = round(2.0 * (sum(top3_leg) / 3.0), 2)

        if tester_low:
            n_l = len(tester_low)
            raw_l = _percentile_sorted(sorted(tester_low.values()), 0.65)
            p1_low = round(3.0 * raw_l * (n_l / (n_l + 1.0)), 2)

        for r in fg0_pool:
            fps = _test_native_fps(r)
            dims = _v22_internal_dims(r)
            if _is_real_4k_run(r) and (not _is_sub_720p_run(r)) and fps >= 25.0:
                p1_hires = max(p1_hires, 2.0)
            elif dims and dims[1] >= 1080 and fps >= 15.0:
                p1_hires = max(p1_hires, 1.5)
            elif _is_series_x_run(r) and fps >= 18.0:
                p1_hires = max(p1_hires, 1.2)
    p1_total = round(min(24.0, p1_speed + p1_entry + p1_legacy + p1_low + p1_hires), 2)

    # Pillar 2: Visuals & HW RT (0 - 14.0; full 3.0 RT requires verified FG=0 stock HW RT >= 20 FPS)
    vis = mw.get("visuals")
    if isinstance(vis, dict):
        def _vscore(val, mx):
            if isinstance(val, bool):
                return mx if val else 0.0
            return _clamp(val or 0.0, 0.0, mx)

        rt_raw = vis.get("rt_tier", "none")
        if isinstance(rt_raw, str):
            rt_key = rt_raw.strip().lower()
            if rt_key == "hw":
                has_hw_fg0_20 = (not is_sr) and any(
                    _is_hw_rt_run_v21(r) and _test_native_fps(r) >= 20.0 for r in fg0_pool
                )
                rt_pts = 3.0 if has_hw_fg0_20 else 2.0
            else:
                rt_pts = MW_RT_POINTS.get(rt_key, 0.0)
        else:
            rt_pts = _clamp(rt_raw or 0.0, 0.0, 3.0)
        p2_total = round(
            min(
                14.0,
                _vscore(vis.get("world_lit"), 2.5)
                + _vscore(vis.get("characters_faces"), 2.5)
                + _vscore(vis.get("water_fog_color"), 2.5)
                + rt_pts
                + _clamp(vis.get("upscaling", 0.0), 0.0, 2.0)
                + _clamp(vis.get("display_polish", 0.0), 0.0, 1.5),
            ),
            2,
        )
    else:
        p2_total = round(_clamp(float(sc.get("rendering") or 0.0) * 14.0, 0.0, 14.0), 2)

    # Pillar 3: Soak Endurance & Pacing (0 - 12.0; includes verified stock on_excluded multi-hour soaks)
    st = mw.get("stability")
    if isinstance(st, dict):
        mins = float(st.get("endurance_min") or 0.0)
        if stock_runs:
            mins = max(mins, max((_parse_run_minutes_v21(r) for r in stock_runs), default=0.0))
        if mins >= 120.0:
            end_pts = 7.5
        elif mins >= 60.0:
            end_pts = 6.0
        elif mins >= 30.0:
            end_pts = 4.0
        elif mins >= 10.0:
            end_pts = 2.0
        else:
            end_pts = 0.0
        hitch_rate = st.get("soak_hitches_per_min")
        if hitch_rate is not None:
            try:
                hitch_rate = float(hitch_rate)
            except (TypeError, ValueError):
                hitch_rate = None
        else:
            soaks = [r for r in stock_runs if _parse_run_minutes_v21(r) >= 30.0]
            if soaks:
                longest_soak = max(
                    soaks,
                    key=lambda r: (
                        _parse_run_minutes_v21(r),
                        1 if _extract_hitches_per_min(r) is not None else 0,
                        str(r.get("id") or ""),
                    ),
                )
                hitch_rate = _extract_hitches_per_min(longest_soak)
        if hitch_rate is not None:
            if hitch_rate <= 0.5:
                end_pts = min(end_pts, 7.5)
            elif hitch_rate <= 1.5:
                end_pts = min(end_pts, 6.0)
            else:
                end_pts = min(end_pts, 4.0)
        elif mins >= 120.0:
            end_pts = min(end_pts, 6.0)
        pacing_pts = _clamp(st.get("pacing", 0.0), 0.0, 2.5)
        feat_pts = _clamp(st.get("features", 0.0), 0.0, 2.0)
        p3_total = round(min(12.0, end_pts + pacing_pts + feat_pts), 2)
    else:
        p3_total = round(_clamp(float(sc.get("stability") or 0.0) * 12.0, 0.0, 12.0), 2)

    # Pillar 4: Breadth & Coverage (0 - 10.0) + Separate Coverage object
    runs_16_m1_m5 = [
        r for r in stock_runs
        if 1 <= int(r.get("ram_gb") or 0) <= 16
        and _chip_family_bucket(r) in ("m1", "m2", "m3", "m4", "m5")
    ]
    if is_sr:
        buckets_sr = {b for b in (_chip_family_bucket(r) for r in all_proj_runs) if b}
        p4_total = min(1.0, float(len(buckets_sr)))
    else:
        bands_pts = float(min(4, bands_covered)) if bands_covered else (0.5 if unbanded_fg0 else 0.0)
        tester_pts = min(2.0, 0.5 * float(len(testers_fg0)))
        best_16_fps = max((_test_native_fps(r) for r in runs_16_m1_m5), default=0.0)
        best_16_min = max((_parse_run_minutes_v21(r) for r in runs_16_m1_m5), default=0.0)
        if best_16_fps >= 18.0 or best_16_min >= 30.0:
            ram16_pts = 3.0
        elif best_16_fps >= 15.0 or best_16_min >= 15.0:
            ram16_pts = 2.0
        elif runs_16_m1_m5:
            ram16_pts = 1.0
        else:
            ram16_pts = 0.0
        gens_stock = {b for b in (_chip_family_bucket(r) for r in stock_runs) if b}
        span_pts = min(1.0, 0.25 * float(len(gens_stock)))
        p4_total = round(min(10.0, bands_pts + tester_pts + ram16_pts + span_pts), 2)

    if is_sr or bands_covered == 0 or len(testers_fg0) == 0:
        cov_tier = "Low"
    elif bands_covered >= 3 and len(testers_fg0) >= 4 and not window_stale:
        cov_tier = "High"
    elif bands_covered >= 2 and len(testers_fg0) >= 2:
        cov_tier = "Medium"
    else:
        cov_tier = "Low"
    t_word = "tester" if len(testers_fg0) == 1 else "testers"
    cov_lbl = f"{bands_covered}/4 bands · {len(testers_fg0)} {t_word}" + (" (stale >21d)" if window_stale else "")
    coverage = {
        "tier": cov_tier,
        "bands": bands_covered,
        "bands_list": bands_list,
        "testers": len(testers_fg0),
        "testers_all": len(testers_all_stock),
        "fg0_runs_21d": len(fg0_21d),
        "fg0_runs_total": len(fg0_all),
        "window_stale": window_stale,
        "unbanded_runs": len(unbanded_fg0),
        "label": cov_lbl,
    }

    # Pillar 6: User Accessibility (0 - 4.0)
    acc_tier = mw.get("accessibility_tier")
    if isinstance(acc_tier, str) and acc_tier in MW_ACCESS_POINTS:
        p6_total = MW_ACCESS_POINTS[acc_tier]
    elif get_supported_launchers(pid):
        p6_total = 3.0
    else:
        p6_total = 1.5

    # Orthogonal non-scored axes
    has_air_m1_m5 = any(
        "air" in str(r.get("mac") or "").lower()
        and _chip_family_bucket(r) in ("m1", "m2", "m3", "m4", "m5")
        for r in stock_runs
    )
    if (not is_sr) and runs_16_m1_m5 and (max((_test_native_fps(r) for r in runs_16_m1_m5), default=0.0) >= 15.0 or max((_parse_run_minutes_v21(r) for r in runs_16_m1_m5), default=0.0) >= 30.0):
        axis_air_16gb = "Air + 16 GB" if has_air_m1_m5 else "16 GB Verified"
    elif (not is_sr) and runs_16_m1_m5:
        axis_air_16gb = "16 GB Tested"
    else:
        axis_air_16gb = "Unverified"

    has_fg_on_stock = any(str(r.get("frame_generation") or "").strip().lower() == "on_excluded" for r in stock_runs)
    if (not is_sr) and fg0_all and has_fg_on_stock:
        axis_fg_ane = "FG=0 + ANE/FG Logged"
    elif (not is_sr) and fg0_all:
        axis_fg_ane = "FG=0 Verified"
    elif (not is_sr) and has_fg_on_stock:
        axis_fg_ane = "ANE/FG Only (needs FG=0)"
    else:
        axis_fg_ane = "Pending"

    axes = {
        "air_16gb": axis_air_16gb,
        "fg_ane_pacing": axis_fg_ane,
        "post_rosetta": post_rosetta_lbl,
    }

    # Concise qualitative readiness_hints (max 2 short actionable telemetry strings, zero brittle point promises)
    readiness_hints = []
    if is_sr:
        readiness_hints = ["Add independent FG=0 verified run", "Log res_in->res_out & 100% density"]
    else:
        if not fg0_pool:
            readiness_hints.append("Add uncapped FG=0 full-world run")
        else:
            if not tester_low:
                readiness_hints.append("Add FG=0 1% low")
            if len(testers_fg0) < 3:
                readiness_hints.append("Add >=3 FG=0 testers")
            if window_stale:
                readiness_hints.append("Refresh FG=0 run (<=21d)")
            has_full_world_res = any(
                (r.get("res_in") or ("->" in str(r.get("resolution") or "")) or ("→" in str(r.get("resolution") or "")))
                and _v22_density_factor(r) >= 1.0
                for r in fg0_pool
            )
            if not has_full_world_res:
                readiness_hints.append("Log res_in->res_out & 100% density")
            if not any(_is_standard_bench_run(r) for r in fg0_pool):
                readiness_hints.append("Add Rush Hour / VIrage run")
            if not tester_entry:
                readiness_hints.append("Add M3-M5 Base/Air FG=0 run")
            if not readiness_hints:
                readiness_hints.append("Add uncapped FG=0 full-world run")
        readiness_hints = readiness_hints[:2]

    # Live Regression Penalty (0.0 to -4.0)
    pen = 0.0
    for b in project.get("blockers") or []:
        if b.get("impact_state") == "active":
            sev = str(b.get("severity") or "").strip().lower()
            pen += MW_PENALTY_BY_SEV.get(sev, 0.0)
    penalty = round(max(-4.0, pen), 2)

    raw_total = base + p1_total + p2_total + p3_total + p4_total + p5_total + p6_total + penalty
    s_gate_capped = False
    if is_sr:
        total = round(_clamp(raw_total, 0.0, 52.0), 1)
        grade = "C-" if total >= 40.0 else "D"
        grade_label = f"Grade {grade} · Unverified"
    else:
        total = round(_clamp(raw_total, 0.0, 100.0), 1)
        if raw_total >= 90.0 or total >= 90.0:
            cond_a = any(
                (not _is_sub_720p_run(r))
                and _v22_density_factor(r) >= 1.0
                and _test_native_fps(r) >= 40.0
                and _extract_low_fps(r) >= 25.0
                for r in fg0_pool
            )
            cond_b = any(
                _v22_hardware_band(r) in ("entry_legacy", "entry_modern") and _test_native_fps(r) >= 18.0
                for r in fg0_pool
            )
            cond_c = (bands_covered >= 2) and (penalty == 0.0)
            if not (cond_a and cond_b and cond_c):
                total = 89.9
                s_gate_capped = True
        grade = mw_grade_from_score(total)
        grade_label = f"Grade {grade}"

    return {
        "score": total,
        "grade": grade,
        "grade_label": grade_label,
        "playable": True,
        "capped_self_reported": is_sr,
        "s_gate_capped": s_gate_capped,
        "activity_key": act_key,
        "activity_status": act_label,
        "coverage": coverage,
        "axes": axes,
        "readiness_hints": readiness_hints,
        "breakdown": {
            "base": base,
            "perf": p1_total,
            "perf_speed": p1_speed,
            "perf_entry": p1_entry,
            "perf_legacy": p1_legacy,
            "perf_low": p1_low,
            "perf_hires": p1_hires,
            "visuals": p2_total,
            "stability": p3_total,
            "breadth": p4_total,
            "arch": p5_total,
            "accessibility": p6_total,
            "penalty": penalty,
        },
    }


RE_WORKLOAD_FLYOVER = re.compile(r"\bflyover\b", re.I)
RE_WORKLOAD_NORMALIZED_OW = re.compile(r"(?:normalized\s+from|misclicked)\s+(?:rush\s+hour|built-in)", re.I)
RE_RES_PAIR = re.compile(r"\b(\d{3,4})\s*[x×]\s*(\d{3,4})\b", re.I)
RE_RES_P = re.compile(r"\b(2160|1440|1080|900|720|540|480)p\b|\b4k\b", re.I)
RE_NATIVE_RES = re.compile(
    r"native\s*1\s*:\s*1|scale\s*[:=]?\s*native|\(\s*native\s*\)|"
    r"no\s+upscal(?:e|er|ing)|upscal(?:e|er|ing)\s*[:=]?\s*(?:off|none)|"
    r"100\s*%\s*(?:render\s*)?scale|\b(?:2160|1440|1080|720)p\s+native\b|\b\d{3,4}x\d{3,4}\s+native\b",
    re.I,
)
RE_UPSCALER_FSR4 = re.compile(r"\bfsr\s*4(?:\s*lite)?\b|\bfsr4\b", re.I)
RE_UPSCALER_FSR = re.compile(r"\bfsr(?:\s*[23](?:\.\d)?)?\b", re.I)
RE_UPSCALER_METALFX = re.compile(r"\bmetalfx(?!\s*(?:fg\b|frame\s*gen|frame\s*interp))", re.I)
RE_SCALE_PCT = re.compile(
    r"(?:fsr\s*4?|metalfx|render[_\s-]*scale)\s*[/=@:]\s*(\d{2,3})\s*%|"
    r"(?<!draw\s)\b(\d{2,3})\s*%\s*(?:render\s+)?scale\b",
    re.I,
)
RE_SCALE_DEC = re.compile(r"(?:@\s*|render[_\s-]*scale\s*[=:]\s*)0\.(\d{1,4})\b|\b0\.(\d{1,4})\s*scale\b", re.I)
RE_NOTES_COMPARISON = re.compile(
    r"\b(?:vs\.?|versus|earlier|previous|prior|other run|cross[- ]?check|compared (?:to|with))\b",
    re.I,
)

SHORT_PORT_NAMES = {
    "florida-driving-sim": "FDS",
    "winmac-sahib453": "WinMac",
    "hybridmac": "HybridMac",
    "hayt": "Hayt",
    "vodka-macos": "vodka-macos",
    "baremetalvi": "BareMetalVI",
    "zverdvd-m1-max": "ZverDVD",
    "srt54558-macbox-gdk": "MacBox (srt)",
    "0xjohnny-halfwave-metal": "MacBox (0x)",
    "victory-sebmac": "VIctory-SebMac",
    "deya012-macos-metal": "VIvid",
    "3r1-graphics-macos": "3r1 MetalBridge",
}


def _short_port_name(project_id, fallback_name=""):
    if project_id in SHORT_PORT_NAMES:
        return SHORT_PORT_NAMES[project_id]
    clean = re.sub(r"\s*\([^)]*\)", "", str(fallback_name or project_id or "")).strip()
    return clean or str(project_id or "")


def _classify_workload(run):
    """Unified deterministic workload classifier consistent with v2.1: standard | light | endurance | open_world."""
    all_txt = " ".join(str(run.get(k) or "") for k in ("scene", "profile", "preset", "notes", "build_ref"))
    if RE_WORKLOAD_FLYOVER.search(all_txt):
        return "light"
    dur = _parse_run_minutes_v21(run)
    head_txt = " ".join(str(run.get(k) or "") for k in ("scene", "profile", "preset"))
    notes_clean = RE_WORKLOAD_NORMALIZED_OW.sub("", str(run.get("notes") or ""))
    is_std = (
        str(run.get("run_class") or "").strip().lower() == "standard_bench"
        or bool(RE_V21_STD_BENCH.search(head_txt))
        or (dur < 30.0 and bool(RE_V21_STD_BENCH.search(notes_clean)))
    )
    if is_std and dur < 30.0 and not _is_sub_720p_run(run):
        return "standard"
    if _is_capped_30_run(run):
        return "light"
    if dur >= 30.0:
        return "endurance"
    if is_std:
        return "standard"
    return "open_world"


def _workload_short_code(workload):
    return {
        "standard": "std",
        "endurance": "endurance",
        "open_world": "open",
        "light": "light",
    }.get(str(workload or ""), "open")


def _abbrev_res_wh(w, h):
    known = {
        (3840, 2160): "4K",
        (2560, 1440): "1440p",
        (1920, 1080): "1080p",
        (1600, 900): "900p",
        (1280, 720): "720p",
        (960, 540): "540p",
    }
    return known.get((int(w), int(h)), f"{int(w)}x{int(h)}")


def _parse_res_token(text):
    txt = str(text or "")
    m_wh = RE_RES_PAIR.search(txt)
    if m_wh:
        return _abbrev_res_wh(int(m_wh.group(1)), int(m_wh.group(2)))
    m_p = RE_RES_P.search(txt)
    if m_p:
        raw = m_p.group(0).lower()
        if raw == "4k" or m_p.group(1) == "2160":
            return "4K"
        return f"{m_p.group(1)}p"
    return ""


def _parse_res_dims(text):
    txt = str(text or "")
    m_wh = RE_RES_PAIR.search(txt)
    if m_wh:
        return int(m_wh.group(1)), int(m_wh.group(2))
    m_p = RE_RES_P.search(txt)
    if m_p:
        p_map = {
            "2160": (3840, 2160),
            "1440": (2560, 1440),
            "1080": (1920, 1080),
            "900": (1600, 900),
            "720": (1280, 720),
            "540": (960, 540),
            "480": (854, 480),
        }
        if m_p.group(0).lower() == "4k":
            return (3840, 2160)
        return p_map.get(m_p.group(1))
    return None


def _estimate_render_scale_pct(run):
    """Estimate explicit internal render scale percentage (100, 67, 58, 50, 33, etc.), or None if unstated."""
    res_in = str(run.get("res_in") or "").strip()
    res_out = str(run.get("res_out") or "").strip()
    res_raw = str(run.get("resolution") or "").strip()
    if res_in and res_out:
        d1, d2 = _parse_res_dims(res_in), _parse_res_dims(res_out)
        if d1 and d2 and d2[1] > 0:
            return 100 if d1 == d2 else max(10, min(200, int(round(100.0 * d1[1] / d2[1]))))
    if "->" in res_raw or "→" in res_raw:
        segs = re.split(r"->|→", res_raw)
        if len(segs) >= 2:
            d1, d2 = _parse_res_dims(segs[0]), _parse_res_dims(segs[1])
            if d1 and d2 and d2[1] > 0:
                return 100 if d1 == d2 else max(10, min(200, int(round(100.0 * d1[1] / d2[1]))))
    meta_txt = " ".join(str(run.get(k) or "") for k in ("resolution", "preset", "profile"))
    m_pct = RE_SCALE_PCT.search(meta_txt)
    if m_pct:
        val = int(m_pct.group(1) or m_pct.group(2))
        if 20 <= val <= 200:
            return val
    m_dec = RE_SCALE_DEC.search(meta_txt)
    if m_dec:
        frac = m_dec.group(1) or m_dec.group(2)
        val = int(round(float("0." + frac) * 100.0))
        if 20 <= val <= 100:
            return val
    has_mode_word = bool(re.search(r"\b(?:ultra\s*perf|balanced|performance|ultra\s+quality)\b", meta_txt, re.I))
    if RE_NATIVE_RES.search(meta_txt) and not has_mode_word:
        return 100
    low = meta_txt.lower()
    if re.search(r"\bultra\s*perf(?:ormance)?\b", low):
        return 33
    if re.search(r"\bbal(?:anced)?\b", low):
        return 58
    if re.search(r"\bultra\s+qual(?:ity)?\b", low):
        return 77
    has_ups = bool(RE_UPSCALER_FSR4.search(meta_txt) or RE_UPSCALER_METALFX.search(meta_txt) or RE_UPSCALER_FSR.search(meta_txt))
    if has_ups and re.search(r"\bperf(?:ormance)?\b", low):
        return 50
    if (has_ups or _parse_res_token(res_raw)) and re.search(r"\bqual(?:ity)?\b", low):
        return 67
    return None


def _format_res_upscaler(run):
    """Symmetric resolution + upscaler label across all ports (never bare 1080p when upscaling is present)."""
    res_raw = str(run.get("resolution") or "").strip()
    preset_txt = str(run.get("preset") or "").strip()
    profile_txt = str(run.get("profile") or "").strip()
    meta_txt = f"{res_raw} {preset_txt} {profile_txt}".strip()
    notes_head = RE_NOTES_COMPARISON.split(str(run.get("notes") or ""), maxsplit=1)[0]

    arrow_src = ""
    if "->" in res_raw or "→" in res_raw:
        arrow_src = res_raw
    elif not res_raw:
        m_ar = re.search(
            r"\b(?:\d{3,4}x\d{3,4}|\d{3,4}p|4k)\s*(?:->|→)\s*(?:\d{3,4}x\d{3,4}|\d{3,4}p|4k)\b",
            profile_txt + " " + preset_txt,
            re.I,
        )
        if m_ar:
            arrow_src = m_ar.group(0)

    if arrow_src:
        segs = re.split(r"->|→", arrow_src)
        if len(segs) >= 2:
            s0 = _parse_res_token(segs[0])
            s1 = _parse_res_token(segs[1])
            if s0 and s1:
                if s0 == s1:
                    return f"{s0} Native"
                return f"{s0}->{s1}"

    base_res = _parse_res_token(res_raw) or _parse_res_token(preset_txt + " " + profile_txt)

    def _detect_tech(txt):
        if RE_UPSCALER_FSR4.search(txt):
            return "FSR4"
        if RE_UPSCALER_METALFX.search(txt):
            return "MetalFX"
        if RE_UPSCALER_FSR.search(txt):
            return "FSR"
        return ""

    tech = _detect_tech(meta_txt) or _detect_tech(notes_head)

    pct_str = ""
    m_pct = RE_SCALE_PCT.search(meta_txt)
    if m_pct:
        val = int(m_pct.group(1) or m_pct.group(2))
        if 20 <= val <= 200:
            pct_str = f"{val}%"
    else:
        m_dec = RE_SCALE_DEC.search(meta_txt)
        if m_dec:
            frac = m_dec.group(1) or m_dec.group(2)
            val = int(round(float("0." + frac) * 100.0))
            if 20 <= val <= 100:
                pct_str = f"{val}%"

    low_meta = meta_txt.lower()
    mode = ""
    if re.search(r"\bultra\s*perf(?:ormance)?\b", low_meta):
        mode = "Ultra Perf"
    elif re.search(r"\bbal(?:anced)?\b", low_meta):
        mode = "Bal"
    elif tech and re.search(r"\bperf(?:ormance)?\b", low_meta):
        mode = "Perf"
    elif re.search(r"\bultra\s+qual(?:ity)?\b", low_meta):
        mode = "Ultra Qual"
    elif (tech or base_res) and re.search(r"\bqual(?:ity)?\b", low_meta):
        mode = "Qual"

    is_explicit_native = bool(
        RE_NATIVE_RES.search(meta_txt)
        or re.search(r"\bnative\s*1\s*:\s*1\b|\bno\s+upscal(?:e|er|ing)\b", notes_head, re.I)
    )
    if is_explicit_native and not (pct_str and pct_str != "100%") and mode not in ("Bal", "Perf", "Ultra Perf"):
        return f"{base_res} Native" if base_res else "Native 1:1"

    ups_parts = [part for part in (tech, pct_str or mode) if part]
    ups_str = " ".join(ups_parts)
    if base_res and ups_str:
        return f"{base_res} ({ups_str})"
    if base_res:
        return base_res
    series_lbl = "Series X" if _is_series_x_run(run) else "Series S"
    return f"{series_lbl} ({ups_str})" if ups_str else series_lbl


def _parse_gpu_cores(run):
    c = run.get("gpu_cores")
    if c is not None:
        try:
            return int(c)
        except (TypeError, ValueError):
            pass
    m = re.search(r"\b(\d{1,2})\s*c\b", f"{run.get('mac') or ''} {run.get('chip') or ''}", re.I)
    return int(m.group(1)) if m else None


def _run_date_iso(run):
    s = str(run.get("tested_at") or run.get("date") or "")[:10]
    return date.fromisoformat(s) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else None


def _percentile_sorted(vals, p):
    if not vals:
        return 0.0
    if len(vals) == 1:
        return float(vals[0])
    k = (len(vals) - 1) * float(p)
    lo = int(math.floor(k))
    hi = int(math.ceil(k))
    if lo == hi:
        return float(vals[lo])
    return float(vals[lo]) + (float(vals[hi]) - float(vals[lo])) * (k - lo)


def _hero_tier_predicates():
    def is_base16(r):
        fam = str(r.get("family") or "").lower()
        ram = int(r.get("ram_gb") or 0)
        return fam in ("m1", "m2", "m3", "m4", "m5") and 1 <= ram <= 16 and _is_base_air_run(r)

    def is_m12(r):
        fam = str(r.get("family") or "").lower()
        cores = _parse_gpu_cores(r)
        mac = str(r.get("mac") or "").lower()
        return fam in ("m1", "m2") and (
            (cores is not None and cores >= 14)
            or any(w in mac for w in ("pro", "max", "ultra"))
            or not _is_base_air_run(r)
        )

    def is_pro(r):
        fam = str(r.get("family") or "").lower()
        cores = _parse_gpu_cores(r)
        mac = str(r.get("mac") or "").lower()
        ram = int(r.get("ram_gb") or 0)
        return (
            fam in ("m3", "m4", "m5")
            and ram >= 24
            and "max" not in mac
            and "ultra" not in mac
            and ("pro" in mac or (cores is not None and 14 <= cores <= 24))
        )

    def is_max(r):
        fam = str(r.get("family") or "").lower()
        cores = _parse_gpu_cores(r)
        mac = str(r.get("mac") or "").lower()
        ram = int(r.get("ram_gb") or 0)
        return (
            fam in ("m3", "m4", "m5")
            and ram >= 32
            and ("max" in mac or "ultra" in mac or (cores is not None and cores >= 30))
        )

    return {
        "base16": is_base16,
        "m12": is_m12,
        "pro": is_pro,
        "max": is_max,
    }


def _compute_hero_tier_stats(mac_tests, as_of_day):
    """Compute recent 14d (fallback 30d if n<5) IQR + clean peak across the 4 homogeneous hardware tiers."""
    as_of_dt = date.fromisoformat(str(as_of_day)[:10])
    preds = _hero_tier_predicates()
    clean_all = [
        r for r in (mac_tests or [])
        if (r.get("verification") or r.get("status")) == "Verified"
        and not is_regression(r)
        and not _is_non_stock_run(r)
        and not _is_capped_30_run(r)
        and _test_native_fps(r) > 0.0
    ]
    out = {}
    for tier_key in ("base16", "m12", "pro", "max"):
        pred = preds[tier_key]
        pool = [r for r in clean_all if pred(r)]
        r14 = [r for r in pool if _run_date_iso(r) and 0 <= (as_of_dt - _run_date_iso(r)).days <= 14]
        r30 = [r for r in pool if _run_date_iso(r) and 0 <= (as_of_dt - _run_date_iso(r)).days <= 30]
        if len(r14) >= 5:
            win, win_lbl = r14, "14d"
        elif r30:
            win, win_lbl = r30, "30d"
        else:
            win, win_lbl = pool, "all"
        vals = sorted(_test_native_fps(r) for r in win)
        peak = max(
            win,
            key=lambda r: (_test_native_fps(r), str(r.get("tested_at") or r.get("date") or ""), str(r.get("id") or "")),
            default=None,
        )
        out[tier_key] = {
            "tier": tier_key,
            "n": len(win),
            "win_lbl": win_lbl,
            "p25": round(_percentile_sorted(vals, 0.25), 1) if vals else 0.0,
            "med": round(_percentile_sorted(vals, 0.50), 1) if vals else 0.0,
            "p75": round(_percentile_sorted(vals, 0.75), 1) if vals else 0.0,
            "peak": peak,
            "peak_fps": round(_test_native_fps(peak), 1) if peak else 0.0,
            "peak_pid": (peak.get("project_id") or "") if peak else "",
            "peak_res": _format_res_upscaler(peak) if peak else "",
            "peak_wl": _classify_workload(peak) if peak else "open_world",
            "runs": win,
        }
    return out


def _project_genetics(project):
    """Classify execution genetics: arm64 | zero_wine | hybrid | d3dmetal."""
    pill = str(project.get("pill_override") or "").strip().lower()
    arch = str((project.get("mw_v2") or {}).get("arch_tier") or "").strip().lower()
    track = str(project.get("track") or "").strip().lower()
    if pill == "pill_arm64" or arch == "pure_arm64_aot":
        return "arm64"
    if track == "native":
        return "zero_wine"
    if pill == "pill_hybrid":
        return "hybrid"
    return "d3dmetal"


def _project_organic_bucket(project, as_of_day):
    """Organic visibility rule: main (Active Verified Playable <=21d), more (Level 1), archived (Level 2)."""
    if project.get("archived"):
        return "archived"
    playable = (project.get("scoring") or {}).get("playable") is True
    is_ver = project.get("verification") == "Verified"
    if not (playable and is_ver):
        return "more"
    upd = str(project.get("updated_at") or project.get("reviewed_date") or "")[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", upd):
        return "more"
    as_of_dt = date.fromisoformat(str(as_of_day)[:10])
    age_days = (as_of_dt - date.fromisoformat(upd)).days
    return "main" if age_days <= 21 else "more"


def _compute_best_picks_by_mac(projects, mac_tests, mw_by_pid, as_of_day):
    """Auto-compute 4 Best Pick by Mac slots from verified clean stock benchmarks."""
    proj_by_id = {p["id"]: p for p in (projects or []) if p and p.get("id")}
    tier_stats = _compute_hero_tier_stats(mac_tests, as_of_day)
    # Precompute all verified stock M1-M5 16 GB evidence per project so a 1-run reduced-density port
    # cannot displace multi-run / multi-hour proven 16 GB survivors.
    all_16_m1_m5_by_pid = {}
    for r in mac_tests or []:
        if (
            (r.get("verification") or r.get("status")) == "Verified"
            and not is_regression(r)
            and not _is_non_stock_run(r)
            and _chip_family_bucket(r) in ("m1", "m2", "m3", "m4", "m5")
            and 1 <= int(r.get("ram_gb") or 0) <= 16
            and _test_native_fps(r) > 0.0
        ):
            all_16_m1_m5_by_pid.setdefault(r.get("project_id") or "", []).append(r)

    order = (
        ("max", "bp_flagship"),
        ("pro", "bp_pro"),
        ("base16", "bp_base16"),
        ("m12", "bp_m12"),
    )
    picks = []
    for tier_key, lbl_key in order:
        st = tier_stats[tier_key]
        by_pid = {}
        for r in st["runs"]:
            pid = r.get("project_id") or ""
            p = proj_by_id.get(pid)
            if not p or p.get("archived") or p.get("verification") != "Verified":
                continue
            by_pid.setdefault(pid, []).append(r)
        if tier_key == "base16" and by_pid:
            proven = {}
            for pid, runs in by_pid.items():
                ev16 = all_16_m1_m5_by_pid.get(pid) or []
                max_dur16 = max((_parse_run_minutes_v21(x) for x in ev16), default=0.0)
                if len(ev16) >= 2 or max_dur16 >= 15.0:
                    proven[pid] = runs
            if proven:
                full_density_proven = {
                    pid: [x for x in runs if _v22_density_factor(x) >= 1.0]
                    for pid, runs in proven.items()
                }
                full_density_proven = {pid: runs for pid, runs in full_density_proven.items() if runs}
                by_pid = full_density_proven or proven
        winner_pid = ""
        best_run = None
        if by_pid:
            ranked = []
            for pid, runs in by_pid.items():
                top_r = max(runs, key=lambda r: (_test_native_fps(r), str(r.get("tested_at") or r.get("date") or "")))
                mw_s = float((mw_by_pid.get(pid) or {}).get("score") or 0.0)
                ranked.append((_test_native_fps(top_r), mw_s, pid, top_r))
            ranked.sort(key=lambda item: (-item[0], -item[1], item[2]))
            winner_pid = ranked[0][2]
            best_run = ranked[0][3]
        p_obj = proj_by_id.get(winner_pid)
        mw_obj = mw_by_pid.get(winner_pid) or {}
        picks.append({
            "tier": tier_key,
            "lbl_key": lbl_key,
            "project_id": winner_pid,
            "project_name": _short_port_name(winner_pid, p_obj["name"] if p_obj else ""),
            "full_name": p_obj["name"] if p_obj else "",
            "fps": round(_test_native_fps(best_run), 1) if best_run else 0.0,
            "res_fmt": _format_res_upscaler(best_run) if best_run else "",
            "mw_score": float(mw_obj.get("score") or 0.0),
            "mw_grade": str(mw_obj.get("grade") or ""),
            "genetics": _project_genetics(p_obj) if p_obj else "hybrid",
        })
    return picks


def _fmt_duration_human(mins):
    m = int(round(float(mins or 0.0)))
    if m >= 60:
        return f"{m // 60}h {m % 60:02d}m"
    return f"{m}m"


def _short_chip_human(mac_label):
    s = re.sub(r"\s*\([^)]*\)", "", str(mac_label or "")).strip()
    s = re.sub(r"^(?:MacBook\s+(?:Pro|Air)(?:\s+\d{2})?|Mac\s+(?:Studio|mini)|iMac)\s+", "", s, flags=re.I)
    return s.strip() or str(mac_label or "")


def compute_player_wins_cards(meta, projects, mac_tests, t_py, lang="en"):
    """Auto-compute 3 short optimistic player-facing cards + 1-line subtitle (14d window, zero jargon/PRs/SHAs)."""
    as_of_str = str(meta.get("last_updated_utc") or "")[:10]
    as_of_dt = date.fromisoformat(as_of_str)
    updated_dt = datetime.fromisoformat(meta["last_updated_utc"].replace("Z", "+00:00"))
    proj_by_id = {p["id"]: p for p in (projects or []) if p and p.get("id")}

    verified_stock = [
        r for r in (mac_tests or [])
        if (r.get("verification") or r.get("status")) == "Verified"
        and not is_regression(r)
        and not _is_non_stock_run(r)
        and _test_native_fps(r) > 0.0
    ]
    recent14 = [r for r in verified_stock if _run_date_iso(r) and 0 <= (as_of_dt - _run_date_iso(r)).days <= 14]
    recent30 = [r for r in verified_stock if _run_date_iso(r) and 0 <= (as_of_dt - _run_date_iso(r)).days <= 30]
    win = recent14 if len(recent14) >= 5 else (recent30 or verified_stock)

    # 1) New Native Speed High (clean FG=off uncapped peak)
    fg0_pool = [
        r for r in win
        if str(r.get("frame_generation") or "").lower() == "off"
        and not _is_capped_30_run(r)
    ] or [r for r in win if not _is_capped_30_run(r)]
    speed_run = max(
        fg0_pool,
        key=lambda r: (_test_native_fps(r), str(r.get("tested_at") or r.get("date") or ""), str(r.get("id") or "")),
        default=None,
    )
    if speed_run:
        sp_pid = speed_run.get("project_id") or ""
        sp_port = _short_port_name(sp_pid, (proj_by_id.get(sp_pid) or {}).get("name") or speed_run.get("project") or "")
        sp_chip = _short_chip_human(speed_run.get("mac") or "")
        sp_fps = f"{_test_native_fps(speed_run):.1f}"
        sp_key = "pwin_speed_body_rt" if _is_hw_rt_run_v21(speed_run) else "pwin_speed_body"
        sp_body = t_py(sp_key).format(port=sp_port, fps=sp_fps, chip=sp_chip)
        sp_href = f"#proj-{sp_pid}" if sp_pid else "#leaderboard"
    else:
        sp_body = t_py("pwin_speed_fallback")
        sp_href = "#leaderboard"

    # 2) Longest Crash-Free Run (top 2 distinct projects)
    endur_pool = sorted(
        win,
        key=lambda r: (-_parse_run_minutes_v21(r), -_test_native_fps(r), str(r.get("id") or "")),
    )
    e1 = endur_pool[0] if endur_pool else None
    e2 = next((r for r in endur_pool[1:] if r.get("project_id") != (e1 or {}).get("project_id") and _parse_run_minutes_v21(r) >= 60.0), None)
    if e1 and e2:
        p1_id, p2_id = e1.get("project_id") or "", e2.get("project_id") or ""
        p1 = _short_port_name(p1_id, (proj_by_id.get(p1_id) or {}).get("name") or e1.get("project") or "")
        p2 = _short_port_name(p2_id, (proj_by_id.get(p2_id) or {}).get("name") or e2.get("project") or "")
        d1 = _fmt_duration_human(_parse_run_minutes_v21(e1))
        d2 = _fmt_duration_human(_parse_run_minutes_v21(e2))
        en_body = t_py("pwin_endurance_body_pair").format(port1=p1, dur1=d1, port2=p2, dur2=d2)
        en_href = f"#proj-{p1_id}" if p1_id else "#leaderboard"
    elif e1:
        p1_id = e1.get("project_id") or ""
        p1 = _short_port_name(p1_id, (proj_by_id.get(p1_id) or {}).get("name") or e1.get("project") or "")
        d1 = _fmt_duration_human(_parse_run_minutes_v21(e1))
        en_body = t_py("pwin_endurance_body_one").format(port1=p1, dur1=d1)
        en_href = f"#proj-{p1_id}" if p1_id else "#leaderboard"
    else:
        en_body = t_py("pwin_endurance_fallback")
        en_href = "#leaderboard"

    # 3) Zero-Wine & 16 GB Jump (best recent Zero-Wine Native run + fanless 16 GB Air soak)
    nat_pool = [
        r for r in win
        if (proj_by_id.get(r.get("project_id") or "") or {}).get("track") == "native"
        and not _is_capped_30_run(r)
    ]
    nat_top = max(
        nat_pool,
        key=lambda r: (
            1 if str(r.get("frame_generation") or "").lower() == "off" else 0,
            _test_native_fps(r),
            str(r.get("tested_at") or r.get("date") or ""),
        ),
        default=None,
    )
    air_pool = [
        r for r in win
        if int(r.get("ram_gb") or 0) <= 16
        and "air" in str(r.get("mac") or "").lower()
        and not _is_capped_30_run(r)
    ]
    air_top = max(
        air_pool,
        key=lambda r: (_parse_run_minutes_v21(r), _test_native_fps(r), str(r.get("tested_at") or r.get("date") or "")),
        default=None,
    )
    if nat_top:
        n_pid = nat_top.get("project_id") or ""
        n_port = _short_port_name(n_pid, (proj_by_id.get(n_pid) or {}).get("name") or nat_top.get("project") or "")
        m_ver = re.search(r"\bv\d+(?:\.\d+)*\b", str(nat_top.get("build_ref") or ""))
        if not m_ver and n_pid in proj_by_id:
            m_ver = re.search(r"\bv\d+(?:\.\d+)*\b", str(proj_by_id[n_pid].get("stats_line") or ""))
        n_ver = f" {m_ver.group(0)}" if m_ver else ""
        n_fps = f"{_test_native_fps(nat_top):.1f}"
        n_chip = _short_chip_human(nat_top.get("mac") or "")
        if air_top and _parse_run_minutes_v21(air_top) >= 30.0:
            a_chip = _short_chip_human(air_top.get("mac") or "")
            a_dur = _fmt_duration_human(_parse_run_minutes_v21(air_top))
            jm_body = t_py("pwin_jump_body_pair").format(
                port=n_port, ver=n_ver, fps=n_fps, chip=n_chip, air_chip=a_chip, air_dur=a_dur
            )
        else:
            jm_body = t_py("pwin_jump_body_one").format(port=n_port, ver=n_ver, fps=n_fps, chip=n_chip)
        jm_href = f"#proj-{n_pid}" if n_pid else "#leaderboard"
    else:
        jm_body = t_py("pwin_jump_fallback")
        jm_href = "#leaderboard"

    subtitle = t_py("wins_sub_tpl").format(
        runs=len(mac_tests or []),
        ports=len(projects or []),
        date=format_short_date(updated_dt, lang),
    )
    return {
        "subtitle": subtitle,
        "cards": [
            {"id": "speed", "title": t_py("pwin_speed_title"), "body": sp_body, "href": sp_href},
            {"id": "endurance", "title": t_py("pwin_endurance_title"), "body": en_body, "href": en_href},
            {"id": "jump", "title": t_py("pwin_jump_title"), "body": jm_body, "href": jm_href},
        ],
    }


def sort_mac_tests_default(mac_tests):
    """Sort benchmarks Verified-first, non-regression first, newest date first, then FPS desc."""
    return sorted(
        mac_tests or [],
        key=lambda r: (
            0 if (r.get("verification") or r.get("status")) == "Verified" else 1,
            1 if is_regression(r) else 0,
            -int(re.sub(r"\D", "", str(r.get("tested_at") or r.get("date") or ""))[:8] or "0"),
            -float(r.get("fps_sort") or 0.0),
            str(r.get("id") or ""),
        ),
    )


def progress_dates(as_of):
    """Current start, prior start and prior end, all inclusive UTC dates."""
    return as_of - timedelta(days=6), as_of - timedelta(days=13), as_of - timedelta(days=7)


def summarize_mac_runs(as_of, mac_tests):
    """Use the same calendar windows in the site and daily radar."""
    cur_start, prev_start, prev_end = progress_dates(as_of)

    def _run_date(r):
        s = str(r.get("tested_at") or r.get("date") or "")[:10]
        return date.fromisoformat(s) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else None

    cur_runs, prev_runs, earlier_cfgs, cur_cfgs = [], [], set(), set()
    all_time_verified = 0
    for r in mac_tests or []:
        is_v = (r.get("verification") or r.get("status")) == "Verified"
        if is_v:
            all_time_verified += 1
        d = _run_date(r)
        if d is None:
            continue
        cfg = (str(r.get("mac") or "").strip().lower(), int(r.get("ram_gb") or 0))
        if cur_start <= d <= as_of:
            cur_runs.append(r)
            cur_cfgs.add(cfg)
        elif prev_start <= d <= prev_end:
            prev_runs.append(r)
        if d < cur_start:
            earlier_cfgs.add(cfg)

    cur_verified = sum(1 for r in cur_runs if (r.get("verification") or r.get("status")) == "Verified")
    prev_verified = sum(1 for r in prev_runs if (r.get("verification") or r.get("status")) == "Verified")

    counts = {
        "total_7d": len(cur_runs),
        "total_prior_7d": len(prev_runs),
        "total_delta": len(cur_runs) - len(prev_runs),
        "verified_7d": cur_verified,
        "verified_prior_7d": prev_verified,
        "verified_delta": cur_verified - prev_verified,
        "all_time_total": len(mac_tests or []),
        "all_time_verified": all_time_verified,
    }
    return counts, cur_runs, cur_cfgs - earlier_cfgs


def compute_progress_pulse(meta, projects, mac_tests):
    """Compute deterministic 7-day Momentum Pulse metrics anchored to meta['last_updated_utc']."""
    as_of_str = str(meta.get("last_updated_utc") or "")[:10]
    as_of = date.fromisoformat(as_of_str)
    cur_start, prev_start, prev_end = progress_dates(as_of)

    counts, _, new_configs = summarize_mac_runs(as_of, mac_tests)
    active_ports_updated = 0
    active_alerts = []
    mw_map = {}
    for p in projects or []:
        mw_res, _ = resolve_active_mw_scores(p, mac_tests, meta=meta, as_of_day=as_of_str)
        mw_map[p["id"]] = mw_res
        if not p.get("archived"):
            upd = str(p.get("updated_at") or "")[:10]
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", upd):
                ud = date.fromisoformat(upd)
                if cur_start <= ud <= as_of:
                    active_ports_updated += 1
            for b in p.get("blockers") or []:
                if b.get("impact_state") == "active" and str(b.get("severity") or "").lower() in ("warning", "major_regression", "disqualifying"):
                    active_alerts.append({
                        "project_id": p["id"],
                        "project_name": p["name"],
                        "blocker_id": b.get("id") or "",
                        "severity": b.get("severity"),
                        "summary": b.get("summary") or "",
                    })

    active_projs = [p for p in (projects or []) if not p.get("archived")]
    fast_projs = [p for p in active_projs if p.get("track") == "fast_track"]
    nat_projs = [p for p in active_projs if p.get("track") == "native"]

    def _leader_obj(pool):
        if not pool:
            return None
        top = max(pool, key=lambda x: (mw_map[x["id"]]["score"], float(x.get("score") or 0.0)))
        res = mw_map[top["id"]]
        return {
            "id": top["id"],
            "name": top["name"],
            "mw_score": res["score"],
            "mw_grade": res["grade"],
            "legacy_score": float(top.get("score") or 0.0),
        }

    return {
        "schema_version": "1.0",
        "as_of_date": as_of_str,
        "last_updated_utc": meta["last_updated_utc"],
        "window_days": 7,
        "current_window": {"start": cur_start.isoformat(), "end": as_of.isoformat()},
        "prior_window": {"start": prev_start.isoformat(), "end": prev_end.isoformat()},
        "runs": counts,
        "active_ports_updated_7d": active_ports_updated,
        "new_hardware_configs_7d": len(new_configs),
        "active_alerts_count": len(active_alerts),
        "active_alerts": active_alerts,
        "leaders_mw_v2": {
            "overall": _leader_obj(active_projs),
            "fast_track": _leader_obj(fast_projs),
            "native": _leader_obj(nat_projs),
        },
    }


def build_progress_json(meta, projects, mac_tests):
    return json.dumps(compute_progress_pulse(meta, projects, mac_tests), indent=2, ensure_ascii=False) + "\n"


EVERGREEN_16GB_GUIDANCE = "Use WINMAC_SET=16gb for tuned Series S memory budgets on 16 GB Macs."
_UMA_ALERT_RE = re.compile(
    r"\b(?:(?:16|18)(?:\s*[-/]\s*\d+)?\s*(?:gb|gib|g)|metal\s*4|mtl4|apple9|uma)\b",
    re.I,
)


def find_active_uma_blocker(projects, project_id=None):
    """Return top active warning/critical blocker affecting 16-18 GB / Metal 4 UMA, or None."""
    sev_rank = {"disqualifying": 0, "major_regression": 1, "warning": 2}
    matches = []
    for p in projects or []:
        if not p or p.get("archived"):
            continue
        if project_id and p.get("id") != project_id:
            continue
        for b in p.get("blockers") or []:
            if b.get("impact_state") != "active":
                continue
            sev = str(b.get("severity") or "").lower()
            if sev not in sev_rank:
                continue
            summary_raw = str(b.get("summary") or "").strip()
            if not _UMA_ALERT_RE.search(summary_raw):
                continue
            dt_num = int(re.sub(r"\D", "", str(b.get("date") or ""))[:8] or "0")
            matches.append((sev_rank[sev], -dt_num, str(b.get("id") or ""), p, b, sev))
    if not matches:
        return None
    matches.sort(key=lambda item: (item[0], item[1], item[2]))
    _, _, _, top_p, top_b, top_sev = matches[0]
    return top_p, top_b, top_sev


def active_project_warning(projects, project_id):
    """Return (tag, raw_summary) for top active warning/critical blocker on project_id, or ('', '')."""
    sev_rank = {"disqualifying": 0, "major_regression": 1, "warning": 2}
    matches = []
    for p in projects or []:
        if not p or p.get("archived") or p.get("id") != project_id:
            continue
        for b in p.get("blockers") or []:
            if b.get("impact_state") != "active":
                continue
            sev = str(b.get("severity") or "").lower()
            if sev not in sev_rank:
                continue
            dt_num = int(re.sub(r"\D", "", str(b.get("date") or ""))[:8] or "0")
            matches.append((sev_rank[sev], -dt_num, str(b.get("id") or ""), b))
    if not matches:
        return "", ""
    matches.sort(key=lambda item: (item[0], item[1], item[2]))
    top_b = matches[0][3]
    summary_raw = str(top_b.get("summary") or "").strip()
    src = str(top_b.get("source") or "").strip()
    m_num = re.search(r"#(\d+)$", src)
    tag = f"#{m_num.group(1)}" if m_num else ""
    return tag, summary_raw


def active_uma_warning_text(projects, project_id=None):
    """Live active 16-18 GB / Metal 4 UMA warning summary from projects.json, with evergreen fallback."""
    hit = find_active_uma_blocker(projects, project_id=project_id)
    if not hit:
        return EVERGREEN_16GB_GUIDANCE
    top_p, top_b, _ = hit
    summary_raw = str(top_b.get("summary") or "").strip()
    src = str(top_b.get("source") or "").strip()
    m_num = re.search(r"#(\d+)$", src)
    ref = f" #{m_num.group(1)}" if m_num else ""
    return f"Active advisory ({top_p.get('name') or top_p.get('id')}{ref}): {summary_raw}"


def render_active_16gb_alert_html(projects, asset_prefix="", t_py=None, on_16gb_page=False, tr_py=None):
    """Data-driven Active 16-18 GB / Metal 4 Advisory Banner for /, /16gb/, and /ports/<slug>/."""
    sev_labels = {
        "disqualifying": "DISQUALIFYING",
        "major_regression": "MAJOR REGRESSION",
        "warning": "WARNING",
    }
    hit = find_active_uma_blocker(projects)
    if not hit:
        return ""
    top_p, top_b, top_sev = hit

    base_kicker = t_py("alert_16gb_kicker") if t_py else "ACTIVE 16 GB ALERT"
    sev_badge = sev_labels[top_sev]
    kicker = f"{base_kicker} · {sev_badge}"
    proj_name = str(top_p.get("name") or top_p.get("id") or "Port")
    title_tpl = t_py("alert_16gb_title") if t_py else "{project}: Active 16 GB Advisory ({severity})"
    title = title_tpl.replace("{project}", proj_name).replace("{severity}", sev_badge)

    raw_summary = str(top_b.get("summary") or "").strip()
    summary_txt = tr_py(raw_summary) if tr_py else raw_summary
    body_tpl = t_py("alert_16gb_body") if t_py else "{summary}"
    body = body_tpl.replace("{summary}", summary_txt)

    cta_guide = t_py("alert_16gb_cta_guide") if t_py else "16 GB Guide ->"
    guide_href = "#stacks" if on_16gb_page else f"{asset_prefix}16gb/"

    issue_url, issue_ref = blocker_source_url(top_b, top_p.get("url") or "")
    cta_issue_tpl = t_py("alert_16gb_cta_issue") if t_py else "Track {ref} ↗"
    cta_issue = cta_issue_tpl.replace("{ref}", issue_ref or proj_name)
    issue_btn = (
        f'<a class="alert-16gb-btn" href="{html.escape(issue_url)}" target="_blank" rel="noopener">{html.escape(cta_issue)}</a>'
        if issue_url else ""
    )
    return (
        f'<aside class="alert-16gb" id="active-alert" role="note" aria-label="{html.escape(title)}">'
        f'<div class="alert-16gb-main">'
        f'<div class="alert-16gb-kicker">{html.escape(kicker)}</div>'
        f'<div class="alert-16gb-title">{html.escape(title)}</div>'
        f'<p class="alert-16gb-body">{html.escape(body)}</p>'
        f'</div>'
        f'<div class="alert-16gb-actions">'
        f'<a class="alert-16gb-btn primary" href="{guide_href}">{html.escape(cta_guide)}</a>'
        f'{issue_btn}'
        f'</div>'
        f'</aside>'
    )


def minify_css(text):
    """Pure-stdlib CSS minifier preserving WCAG contrast tokens and Wave 1/2 test invariants."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"\s+", " ", text).strip()
    # A binary + in calc() needs whitespace on both sides.
    text = re.sub(r"\s*([{};,>~])\s*", r"\1", text)
    text = re.sub(r":\s+", ":", text)
    text = re.sub(r";\}", "}", text)
    text = re.sub(r"\b0\.(\d)", r".\1", text)
    text = re.sub(r"(?<![\d.])0px\b", "0", text)
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"\s+\)", ")", text)
    def _rgba(m):
        r, g, b, a = int(m.group(1)), int(m.group(2)), int(m.group(3)), float(m.group(4))
        ai = max(0, min(255, round(a * 255)))
        hx = f"{r:02x}{g:02x}{b:02x}{ai:02x}"
        if hx[0] == hx[1] and hx[2] == hx[3] and hx[4] == hx[5] and hx[6] == hx[7]:
            return "#" + hx[0] + hx[2] + hx[4] + hx[6]
        return "#" + hx
    text = re.sub(r"rgba\((\d+),(\d+),(\d+),([0-9.]+)\)", _rgba, text)
    for tok in (":root{", '[data-theme="light"]{', ".bar-mode-btn.is-active{"):
        text = text.replace(tok, "\n" + tok)
    text = re.sub(r"(--[a-z0-9-]+):(#)", r"\1: \2", text)
    text = text.replace("table.mt-table{min-width:0", "table.mt-table{min-width: 0")
    text = text.replace("scroll-margin-top:84px", "scroll-margin-top: 84px")
    text = text.replace("font-size:1.55rem", "font-size: 1.55rem")
    text = text.replace(".mw-score-num,.rc-mw-score{", ".mw-score-num, .rc-mw-score {")
    return text.strip() + "\n"


STYLE_CSS = r"""
:root {
  --bg: #0a0a10;
  --bg-2: #0f0f17;
  --card: #111119;
  --card-2: #161622;
  --card-hover: #191926;
  --border: rgba(255, 255, 255, 0.08);
  --border-strong: rgba(255, 255, 255, 0.14);
  --text: #f4f4f8;
  --text-2: #b4b4c9;
  --text-3: #9191ab;
  --purple: #a78bfa;
  --pink: #f472b6;
  --on-pink: #0a0a10;
  --coral: #fb7185;
  --orange: #fb923c;
  --gold: #facc15;
  --green: #34d399;
  --red: #f87171;
  --blue: #60a5fa;
  --cyan: #22d3ee;
  --grad: linear-gradient(90deg,#8b5cf6,#c026d3 36%,#ec4899 68%,#fb923c);
  --grad-warm: linear-gradient(90deg,#fde047,#fb923c 55%,#ec4899);
  --font-sans: 'Inter',system-ui,-apple-system,sans-serif;
  --font-mono: 'JetBrains Mono',ui-monospace,Menlo,monospace;
}

[data-theme="light"] {
  --bg: #f6f5f9;
  --bg-2: #eceaf2;
  --card: #ffffff;
  --card-2: #f3f1f8;
  --card-hover: #f9f8fc;
  --border: rgba(15, 15, 25, 0.10);
  --border-strong: rgba(15, 15, 25, 0.18);
  --text: #111118;
  --text-2: #434357;
  --text-3: #57576e;
  --purple: #6d28d9;
  --pink: #be185d;
  --on-pink: #ffffff;
  --coral: #be123c;
  --orange: #9a3412;
  --gold: #854d0e;
  --green: #047857;
  --red: #b91c1c;
  --blue: #1d4ed8;
  --cyan: #0e7490;
}

*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
html, body { overflow-x: clip; max-width: 100%; }
html { scroll-behavior: smooth; }
body { background: var(--bg); color: var(--text); font-family: var(--font-sans); line-height: 1.55; -webkit-font-smoothing: antialiased; --pk12: color-mix(in srgb,var(--pink) 12%,transparent); --pk40: color-mix(in srgb,var(--pink) 40%,transparent); }
a { color: inherit; text-decoration: none; }
:focus-visible { outline: 2px solid var(--pink); outline-offset: 2px; border-radius: 6px; }
summary::-webkit-details-marker { display: none; }
.skip-link { position: fixed; top: -64px; left: 12px; z-index: 200; padding: 10px 14px; border-radius: 10px; background: var(--pink); color: var(--on-pink); font-weight: 800; font-size: .84rem; transition: top .15s; }
.skip-link:focus { top: 12px; }
.inline-code { font-family: var(--font-mono); font-size: .86em; padding: 1px 5px; border-radius: 6px; background: var(--border); }
.mobile-nav { display: none; }

/* SHARED PRIMITIVES */
.micro-kicker, .mc-lbl, .mc-group-lbl, .rc-drawer-head, .brief-prev-lbl, .alert-16gb-kicker, .pb-teaser-kicker, .lch-kicker, .sc-gw-strip-lbl, .pop-cluster-head, .hero-tier-lbl, .bar-track-title, .rc-climb-head, .bp-kicker, .bt-kicker {
  font-family: var(--font-mono); font-size: .7rem; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: var(--text-3);
}
.lang-btn, .lang-opt-code, .hero-fresh-pill, .hero-star-pill, .hero-pulse-bar, .hero-tier-grade, .hero-tier-fps, .mc-pill-btn, .mc-rec-link, .mc-jump-btn, .mc-hub-pill, .alert-16gb-btn, .wins-date, .wins-sub, .tech-log-summary, .brief-delta, .ticker-date, .bar-mode-btn, .bar-track-pct, .pin-cluster-badge, .pin-avatar, .pin-tip, .pop-cluster-score, .ms-pct, .rc-avatar, .rc-repo, .mw-score-badge, .act-badge, .rc-spec-strip, .fps60-lbl, .rc-tech-summary, .rc-mw-pill, .rc-climb-list li::before, .rc-blocker-sev, .rc-blocker-link, .lch-pill, .hw-th-v, .num-cell, .mt-prof, .mt-table .mt-fps, .mt-note-btn, .mt-more-btn, .mt-src, .mt-hub-links a, .mini-av, .mini-sub, .mw-pillar-card strong, .sc-track-card strong, .sc-pct, .sc-gw-pill strong, .sc-formula, .faq-chev, .bp-meta, .mt-wl, .mc-early-pill, .bt-ver-pill, .bt-tier, .bt-hw, .bt-metric, .bt-src, .bt-link { font-family: var(--font-mono); }
.giant-pct, .stat-val, .bar-track-pct, .rc-rank, .mw-score-badge, .mw-score-num, .rc-mw-score, .num-cell, .mt-table .mt-fps, .mini-pct, .hero-tier-fps, .bp-meta { font-variant-numeric: tabular-nums; }
.topbar-inner, .mc-spot-head, .mc-verdict-row, .alert-16gb, .wins-head, .bar-track-head, .sec-head, .rc-v2-top, .rc-v2-meta, .rc-drawer-foot, .pb-teaser, .footer-inner, .pop-cluster-row, .hero-tier-top, .lang-opt, .mini-top, .rc-mw-pill-top, .bt-top, .bt-card-foot, .bt-foot { display: flex; align-items: center; justify-content: space-between; }
.tech-log-details[open] .faq-chev, .faq-item[open] .faq-chev, .sec-fold[open] > .sec-fold-summary .faq-chev, .rc-tech-details[open] .rc-tech-chev, .lb-fold[open] > summary .faq-chev, .lb-fold-nested[open] > summary .faq-chev { transform: rotate(45deg); }
.nav-links::-webkit-scrollbar, .mobile-nav::-webkit-scrollbar { display: none; }
.section-block, .launcher-box, .bt-box, .race-card, .mac-checker-spotlight, .alert-16gb, .wins-section, .sr-anchor, tr[id], article[id] { scroll-margin-top: 84px; }
.wins-section, .overall-card, .scoring-card, .sec-fold, .hw-table-wrap, .faq-item, .mini-card, .race-card, .lch-col, .hw-th, .mw-pillar-card, .rc-mw-pill, .bp-card, .lb-fold, .bt-card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; }
.mc-spot-verdict, .mc-hub-pill, .win-card, .tech-log-details, .ticker-item, .stat-tile, .bar-mode-toggle, .act-badge, .fps60-track, .rc-tech-details, .sc-track-card, .sc-gw-pill, .sc-formula, .lb-fold-nested { background: var(--card-2); border: 1px solid var(--border); border-radius: 10px; }
.nav-links .nav-pb, .icon-btn, .hero-cta, .hero-fresh-pill, .hero-star-pill, .hero-tier-grade, .mc-pill-btn, .mc-rec-link, .mc-jump-btn, .mc-hub-pill, .alert-16gb-btn, .brief-delta, .bar-mode-toggle, .bar-mode-btn, .pin-cluster-badge, .master-track, .master-fill, .seg-pills, .seg-btn, .sort-select, .pill, .mw-grade-pill, .act-badge, .fps60-track, .fps60-fill, .rc-btn, .rc-mw-bar, .rc-mw-bar::after, .mw-v22b, .lch-pill, .inline-bar, .inline-bar-fill, .mt-cta, .mt-note-btn, .mt-more-btn, .sc-gw-pill, .mt-wl, .mc-early-pill, .bt-ver-pill, .bt-tier { border-radius: 99px; }
.icon-btn, .hero-cta, .hero-fresh-pill, .hero-star-pill, .mc-rec-link, .mc-jump-btn, .alert-16gb-btn, .pin-cluster-badge, .pin-av-wrap, .pin-avatar, .pop-cluster-name, .mw-score-badge, .act-badge, .rc-btn, .lch-cta-primary, .mt-cta, .sc-gw-pill { display: inline-flex; align-items: center; }
.launcher-grid-2, .rc-status-grid, .mini-grid, .sc-track-grid, .hero-tier-grid, .brief-list { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 12px; }
.mc-group, .rc-drawer-sec, .sc-list, .faq-list, .race-list, .hero-right, .mc-verdict-txt, .rc-climb-list, .wb-list, .rc-blocker-list, .pop-cluster-list, .tech-log-body, .rc-tech-body, .mc-spot-verdict, .sc-policy, .lch-reqs-bar, .rc-score-col, .bt-card, .bp-card, .hero-tier-card, .win-card, .rc-mw-pill, .lch-col, .mini-card, .scoring-card, .ms-item, .bar-pin, .mac-checker-spotlight { display: flex; flex-direction: column; gap: 8px; }
.brand-group, .topbar-right, .nav-links, .brand, .live-pill, .rc-v2-left, .rc-v2-right, .fps60-wrap, .lch-col-head, .mini-id, .ms-name, .brief-prev { display: flex; align-items: center; }
.hero, .tech-log-details, .pin-avatar, .master-track, .master-fill, .rc-avatar, .lb-fold, .lb-fold-nested, .rc-tech-details, .rc-mw-bar, .inline-bar, .sec-fold, .faq-item, .hero-tier-port, .bp-port, .pop-cluster-name, .ticker-text, .mt-note-txt { overflow: hidden; }
.brand-group, .topbar-right, .nav-links, .hero-tier-lbl, .alert-16gb-main, .brief-prev, .ticker-scroll, .overall-top > div, .stat-tile, .bar-track-title, .pop-cluster-name, .ms-item, .rc-v2-left, .bp-card, .bt-card, .bt-foot-txt, .mini-card, .mini-id, .mini-top > div:last-child, .pb-teaser-main { min-width: 0; }
.lang-menu, .overall-card, .pin-popover { box-shadow: 0 16px 40px rgba(0,0,0,.45); }
.hero-tier-port, .bp-port, .pop-cluster-name { white-space: nowrap; text-overflow: ellipsis; }
.controls, .pill-row, .rc-v2-actions, .mc-btn-row, .mc-spot-actions, .lch-meta-row, .lch-col-foot, .pb-teaser-actions, .sc-gw-pills, .alert-16gb-actions, .mc-rec-row, .footer-links, .bt-foot-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.brand, .nav-links a, .live-pill, .icon-btn, .hero-star-pill, .mc-lbl, .brief-prev-lbl, .bar-track-pct, .pin-tip, .hero-tier-grade, .act-badge, .fps60-lbl, .rc-blocker-link, .lch-pill, .hw-table th, .hw-chip-name, .num-cell, .mt-cta, .mini-pct, .bt-ver-pill, .mt-wl, .mc-early-pill, .mw-v22b { white-space: nowrap; }
.topbar-right, .brand, .brand-ring, .hero-tier-grade, .bar-track-pct, .alert-16gb-actions, .brief-list li::before, .ticker-dot, .pop-cluster-dot, .pop-cluster-score, .ms-dot, .rc-rank, .rc-avatar, .rc-climb-list li::before, .wb-list li::before, .lch-col-logo, .mini-av, .faq-chev, .pb-teaser-actions { flex-shrink: 0; }
.icon-btn, .lang-opt, .mc-pill-btn, .bar-mode-btn, .bar-pin.pin-cluster, .pin-cluster-badge, .pin-avatar, .seg-btn, .sort-select, .rc-btn, .hw-table th, .mt-note-txt, .mt-note-btn, .mt-more-btn { cursor: pointer; }
.icon-btn, .hero-cta, .hero-star-pill, .hero-tier-card, .mc-pill-btn, .pin-cluster-badge, .pin-avatar, .rc-btn, .lch-cta-primary, .mt-cta, .bp-card, .win-card { transition: .15s; }
.win-card strong, .brief-list strong, .lch-reqs-bar strong, .rc-spec-item strong, .rc-mw-pill strong, .mc-rec-lbl { color: var(--text); }
.hero-pulse-alert, .leader-line strong, .rc-blocker-link, .sc-policy a { text-decoration: underline; text-underline-offset: 3px; }
.nav-links a:hover, .tech-log-summary:hover, .rc-tech-summary:hover, .mt-note-txt:hover, .hw-table th:hover, .rc-repo:hover, .footer-links a:hover, .lb-fold > summary:hover, .lb-fold-nested > summary:hover { color: var(--text); }
.rc-repo:hover, .mt-src:hover, .mt-hub-links a:hover, .footer-links a:hover, .bt-link:hover { text-decoration: underline; }
.icon-btn:hover, .mc-pill-btn:hover, .mc-hub-pill:hover, .mc-hub-pill.active, .rc-btn:hover, .bp-card:hover, .win-card:hover { border-color: var(--pink); color: var(--text); }

/* TOPBAR */
.topbar { position: sticky; top: 0; z-index: 60; height: 62px; background: rgba(10,10,16,.84); backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px); border-bottom: 1px solid var(--border); }
[data-theme="light"] .topbar { background: rgba(246,245,249,.9); }
.tech-log-summary, .sec-fold-summary, .faq-summary, .rc-tech-summary, .lb-fold > summary, .lb-fold-nested > summary { list-style: none; display: flex; align-items: center; justify-content: space-between; gap: 12px; cursor: pointer; }
.topbar-inner { max-width: 1220px; height: 100%; margin: 0 auto; padding: 0 24px; gap: 16px; }
.brand-group { gap: 18px; }
.topbar-right { gap: 8px; }
.brand { gap: 10px; font-weight: 800; font-size: 1.04rem; letter-spacing: -.02em; }
.brand-ring { width: 24px; height: 24px; }
.brand-vi { background-image: var(--grad); -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent; color: transparent; font-weight: 900; }
.nav-links { overflow-x: auto; scrollbar-width: none; gap: 16px; font-size: .84rem; color: var(--text-2); }
.nav-links a:focus-visible { outline-offset: -2px; }
.nav-pb { color: var(--pink) !important; font-weight: 800; }
.nav-links .nav-pb { font-size: .92rem; padding: 3px 9px; background: var(--pk12); border: 1px solid var(--pk40); }
.nav-links .nav-pb:hover { background: color-mix(in srgb,var(--pink) 22%,transparent); border-color: var(--pink); }
.live-pill { gap: 7px; font-size: .8rem; color: var(--text-2); padding: 6px; }
.live-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--green); box-shadow: 0 0 8px var(--green); animation: pulseDot 2.2s ease-in-out infinite; }
@keyframes pulseDot { 0%,100% { opacity: 1; transform: scale(1); } 50% { opacity: .45; transform: scale(.85); } }
.icon-btn { justify-content: center; gap: 6px; height: 34px; padding: 0 12px; border: 1px solid var(--border-strong); background: rgba(255,255,255,.03); color: var(--text-2); font-size: .8rem; font-weight: 600; }
.icon-btn.circle { width: 34px; padding: 0; }
.lang-wrap { position: relative; }
.lang-menu { position: absolute; top: 42px; right: 0; min-width: 158px; padding: 6px; border-radius: 12px; background: var(--card); border: 1px solid var(--border-strong); display: none; z-index: 90; }
.lang-menu.is-open { display: block; }
.lang-opt { width: 100%; gap: 10px; padding: 7px 10px; border: 0; border-radius: 8px; background: transparent; color: var(--text-2); font-size: .82rem; font-weight: 600; }
.lang-opt:hover, .lang-opt.active { background: var(--pk12); color: var(--text); }
.lang-opt-code { font-size: .74rem; color: var(--pink); }

/* HERO & CHECKER */
.hero { position: relative; display: flex; align-items: center; min-height: 580px; padding: 44px 0 54px; background: #070812; color: #f4f4f8; }
.hero-bg { position: absolute; inset: 0; background: url('__HERO_BG_FILE__') center 46%/cover no-repeat; filter: saturate(1.25) contrast(1.06); }
.hero-scrim { position: absolute; inset: 0; background: linear-gradient(90deg,rgba(8,10,18,.84),rgba(8,10,18,.46) 44%,rgba(8,10,18,.1)),linear-gradient(180deg,rgba(10,10,16,.35),rgba(10,10,16,.06) 36%,rgba(10,10,16,.58) 78%,var(--bg)); }
.container { max-width: 1120px; margin: 0 auto; padding: 0 24px; position: relative; z-index: 2; }
.hero-grid { display: grid; grid-template-columns: minmax(0,1.08fr) minmax(0,1fr); gap: 28px; align-items: start; }
.hero-pills { display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 20px; }
.hero-cta, .hero-fresh-pill, .hero-star-pill, .hero-pulse-bar, .hero-tier-card { backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px); }
.hero-cta { gap: 8px; padding: 8px 16px; font-size: .84rem; font-weight: 600; color: #fff; background: rgba(12,12,20,.75); border: 1px solid rgba(255,255,255,.2); }
.hero-cta:hover { transform: translateY(-1px); border-color: rgba(255,255,255,.45); }
.hero-cta.glow { border-color: rgba(236,72,153,.75); box-shadow: 0 0 18px rgba(236,72,153,.28); }
.hero-top-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 14px; }
.hero-fresh-pill, .hero-star-pill, .hero-pulse-bar, .hero-tier-card { background: rgba(14,14,22,.82); border: 1px solid rgba(255,255,255,.15); color: #e8e8f4; }
.hero-fresh-pill, .hero-star-pill { gap: 8px; padding: 5px 12px; font-size: .74rem; font-weight: 600; }
.hero-star-pill { border-color: rgba(255,255,255,.24); color: #f4f4f8; }
.hero-star-pill:hover { border-color: var(--pink); background: rgba(24,24,38,.94); color: #fff; transform: translateY(-1px); }
.hero-title, .hero-sub { text-shadow: 0 2px 20px rgba(0,0,0,.6); }
.hero-title { font-size: clamp(2.85rem,5.1vw,4.3rem); font-weight: 900; letter-spacing: -.035em; line-height: 1.0; color: #fff; margin-bottom: 8px; }
.hero-verdict { display: block; width: fit-content; max-width: 100%; background-image: var(--grad-warm); -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent; color: transparent; text-shadow: none; padding-bottom: .14em; margin: 0 0 12px; font-size: clamp(1.65rem,3.0vw,2.45rem); font-weight: 800; letter-spacing: -.025em; line-height: 1.1; }
.hero-sub { max-width: 54ch; font-size: .96rem; color: rgba(236,236,246,.86); line-height: 1.5; margin-bottom: 14px; }
.hero-right { gap: 16px; }
.hero-pulse-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; padding: 9px 13px; border-radius: 12px; font-size: .74rem; margin-bottom: 14px; }
.hero-pulse-delta { color: #34d399; font-weight: 700; }
.hero-pulse-sep { opacity: .45; }
.hero-pulse-alert { color: #fca5a5; font-weight: 700; }
.hero-pulse-alert:hover { color: #fff; }
.hero-tier-grid { gap: 10px; }
.hero-tier-card { gap: 4px; padding: 10px 12px; border-radius: 12px; color: #f4f4f8; }
.hero-tier-card:hover { border-color: var(--pink); transform: translateY(-1px); }
.hero-tier-card.tier-highlight { border-color: var(--pink); box-shadow: 0 0 0 2px color-mix(in srgb,var(--pink) 28%,transparent), 0 8px 22px rgba(236,72,153,.22); }
.hero-tier-top { gap: 6px; }
.hero-tier-lbl { font-size: .7rem; color: #b4b4c9; }
.hero-tier-grade { font-size: .68rem; font-weight: 800; padding: 1px 6px; background: rgba(167,139,250,.18); color: #e9d5ff; border: 1px solid rgba(167,139,250,.4); }
.hero-tier-fps { font-size: 1.02rem; font-weight: 800; color: #fff; line-height: 1.18; }
.hero-tier-typ { font-size: .68rem; font-weight: 600; color: #b4b4c9; margin-left: 4px; }
.hero-tier-port { font-size: .72rem; color: #c4c4d8; }
.mc-early-pill { display: inline-block; font-size: .66rem; font-weight: 800; padding: 1px 6px; margin-left: 5px; color: var(--gold); border: 1px solid color-mix(in srgb,var(--gold) 42%,transparent); }
.mc-v-layer { font-size: .82rem; line-height: 1.44; }
.sr-anchor { display: block; height: 0; width: 0; overflow: hidden; }

.mac-checker-spotlight { border-radius: 18px; padding: 18px 20px; border: 1px solid rgba(236,72,153,.42); background: rgba(15,15,24,.72); backdrop-filter: blur(18px); -webkit-backdrop-filter: blur(18px); box-shadow: 0 18px 46px rgba(0,0,0,.5), inset 0 1px 0 rgba(255,255,255,.12); color: var(--text); gap: 11px; }
[data-theme="light"] .mac-checker-spotlight { background: rgba(255,255,255,.88); border-color: rgba(190,24,93,.34); box-shadow: 0 18px 46px rgba(15,15,25,.22), inset 0 1px 0 rgba(255,255,255,.75); }
.mc-spot-head { align-items: baseline; gap: 10px; flex-wrap: wrap; }
.mc-lbl { font-size: .74rem; color: var(--pink); }
.mc-spot-title { font-size: 1.04rem; font-weight: 800; letter-spacing: -.02em; }
.mc-group, .mc-btn-row { gap: 6px; }
.mc-group-lbl { font-size: .68rem; }
.mc-pill-btn { min-height: 34px; padding: 5px 11px; border: 1px solid var(--border-strong); background: var(--card-2); color: var(--text-2); font-size: .76rem; font-weight: 700; }
.mc-pill-btn.active, .mc-jump-btn { background: var(--pink); border: 1px solid var(--pink); color: var(--on-pink); }
.mc-spot-verdict { padding: 11px 13px; border-radius: 12px; font-size: .84rem; color: var(--text-2); line-height: 1.46; gap: 7px; }
.mc-hint { font-size: .82rem; color: var(--text-3); }
.mc-verdict-row { gap: 12px; flex-wrap: wrap; font-size: .84rem; color: var(--text-2); line-height: 1.46; }
.mc-verdict-txt { flex: 1 1 320px; gap: 7px; }
.mc-rec-row { gap: 6px; font-size: .8rem; color: var(--text-2); }
.mc-warning { color: var(--red); }
.mc-rec-lbl { font-weight: 700; }
.mc-rec-link { padding: 2px 8px; border: 1px solid var(--pk40); background: var(--pk12); color: var(--text); font-size: .74rem; font-weight: 700; }
.mc-rec-link:hover { border-color: var(--pink); background: color-mix(in srgb,var(--pink) 22%,transparent); }
.mc-spot-actions { padding-top: 2px; }
.mc-spot-actions .rc-btn { font-size: .76rem; padding: 6px 11px; }
.mc-jump-btn { gap: 5px; padding: 6px 12px; font-size: .75rem; font-weight: 800; }
.mc-jump-btn:hover { filter: brightness(1.06); }
.mc-hub-pill { font-size: .72rem; font-weight: 700; padding: 4px 9px; color: var(--text-2); }

/* MAIN, 16GB ALERT, WEEKLY WINS */
.main-wrap { padding-bottom: 72px; }
.alert-16gb { margin: 18px 0 14px; padding: 14px 18px; border-radius: 14px; border: 1px solid color-mix(in srgb,var(--red) 42%,transparent); background: color-mix(in srgb,var(--red) 9%,var(--card)); gap: 14px; flex-wrap: wrap; }
.alert-16gb-main { flex: 1 1 420px; }
.alert-16gb-kicker { font-weight: 800; color: var(--red); }
.alert-16gb-title { font-size: .96rem; font-weight: 800; margin-top: 2px; }
.alert-16gb-body { font-size: .84rem; color: var(--text-2); margin-top: 3px; line-height: 1.46; }
.alert-16gb-btn { padding: 7px 13px; border: 1px solid var(--border-strong); background: var(--card); font-size: .75rem; font-weight: 700; }
.alert-16gb-btn:hover, .alert-16gb-btn.primary { border-color: var(--red); }
.alert-16gb-btn.primary { color: var(--red); }

.wins-section { padding: 18px 20px; margin-bottom: 18px; }
.wins-head { align-items: baseline; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
.wins-title { font-size: 1.06rem; font-weight: 800; letter-spacing: -.02em; }
.wins-sub { font-size: .74rem; color: var(--text-3); margin-top: 2px; }
.wins-date { font-size: .74rem; color: var(--text-3); }
.wins-grid { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 10px; margin-bottom: 12px; }
.win-card { gap: 4px; padding: 11px 13px; font-size: .82rem; color: var(--text-2); line-height: 1.44; }
.win-card-title { font-size: .86rem; font-weight: 800; color: var(--text); }
.tech-log-details { border-radius: 12px; }
.tech-log-summary { padding: 10px 14px; font-size: .78rem; font-weight: 700; color: var(--text-2); }
.tech-log-body { padding: 12px 14px 14px; border-top: 1px solid var(--border); gap: 10px; }
.brief-delta { font-size: .72rem; font-weight: 700; padding: 3px 10px; background: var(--pk12); border: 1px solid var(--pk40); width: fit-content; }
.brief-title { font-size: .96rem; font-weight: 800; line-height: 1.35; }
.brief-list { list-style: none; gap: 7px 20px; }
.brief-list li { display: flex; gap: 8px; align-items: flex-start; font-size: .84rem; line-height: 1.46; color: var(--text-2); }
.brief-list li::before { content: ''; width: 6px; height: 6px; border-radius: 50%; background: var(--pink); margin-top: 7px; }
.brief-prev { gap: 12px; padding-top: 10px; border-top: 1px solid var(--border); }
.brief-prev-lbl { font-size: .68rem; }
.ticker-scroll { display: flex; gap: 10px; overflow-x: auto; padding-bottom: 3px; scrollbar-width: thin; flex: 1; }
.ticker-item { flex: 0 0 auto; max-width: 360px; padding: 7px 12px; display: flex; gap: 8px; align-items: flex-start; font-size: .78rem; line-height: 1.38; color: var(--text-2); }
.ticker-text { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.ticker-dot { width: 5px; height: 5px; border-radius: 50%; background: var(--text-3); margin-top: 6px; }
.ticker-date { font-size: .72rem; color: var(--text-3); margin-right: 6px; }

/* OVERALL MASTER CARD + PINS + POPOVER */
.overall-card { border-radius: 18px; padding: 28px 30px 26px; }
.overall-top { display: grid; grid-template-columns: minmax(320px,1fr) minmax(0,490px); align-items: center; gap: 28px; margin-bottom: 24px; }
.micro-kicker { font-size: .72rem; letter-spacing: .08em; margin-bottom: 6px; }
.giant-pct { display: inline-block; width: fit-content; max-width: 100%; font-size: clamp(3.6rem,6.2vw,4.9rem); font-weight: 900; letter-spacing: -.035em; line-height: 1.02; padding: 2px 0; background-image: var(--grad); -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent; color: transparent; }
.giant-pct span { font-size: .55em; vertical-align: super; margin-left: 2px; }
.leader-line { margin-top: 10px; font-size: .9rem; color: var(--text-2); }
.leader-line strong { color: var(--text); }
.stat-tiles { display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); gap: 10px; width: 100%; }
.stat-tile { border-radius: 12px; padding: 13px 14px; }
.stat-val { font-size: 1.12rem; font-weight: 800; line-height: 1.2; overflow-wrap: break-word; }
.stat-lbl { margin-top: 3px; font-size: .74rem; color: var(--text-3); }

.bar-mode-bar { display: flex; justify-content: flex-end; margin: 12px 0 6px; }
.bar-mode-toggle { display: inline-flex; padding: 3px; gap: 3px; }
.bar-mode-btn { background: transparent; border: 0; padding: 5px 12px; font-size: .72rem; font-weight: 700; color: var(--text-2); }
.bar-mode-btn.is-active { background: var(--pink); color: var(--on-pink); }
.bar-views-wrap[data-active-view="full"] .bar-view-zoom, .bar-views-wrap[data-active-view="zoom"] .bar-view-full { display: none; }
.bar-track-block { margin-top: 18px; }
.bar-track-block:first-of-type { margin-top: 4px; }
.bar-track-head { align-items: baseline; gap: 12px; margin-bottom: 4px; }
.bar-track-title { font-size: .72rem; color: var(--text-2); }
.bar-track-pct { font-size: .84rem; font-weight: 800; color: var(--pink); }
.bar-stage { position: relative; margin-top: 14px; padding-top: 84px; margin-bottom: 10px; }
.bar-pins { position: absolute; inset: 0 0 auto; height: 88px; pointer-events: none; }
.pin-connectors { position: absolute; inset: auto 0 0; width: 100%; height: 30px; pointer-events: none; overflow: visible; }
.pin-connectors path { vector-effect: non-scaling-stroke; }
.bar-pin { position: absolute; top: 32px; transform: translateX(-50%); gap: 0; align-items: center; pointer-events: auto; z-index: 2; }
.bar-pin.pin-leader { z-index: 8; }
.bar-pin.pin-leader .pin-av-wrap, .bar-pin.pin-leader .pin-avatar { width: 34px; height: 34px; }
.bar-pin:hover { z-index: 35; }
.bar-pin.pin-cluster { background: none; border: 0; padding: 0; font: inherit; color: inherit; }
.pin-cluster-badge, .pin-avatar { background: var(--card-2); border: 2px solid var(--pin-color,var(--pink)); box-shadow: 0 0 14px color-mix(in srgb,var(--pin-color,var(--pink)) 42%,transparent); justify-content: center; font-size: .7rem; font-weight: 800; }
.pin-cluster-badge { height: 30px; min-width: 32px; padding: 0 8px; color: var(--text); }
.bar-pin.pin-cluster:hover .pin-cluster-badge, .bar-pin:hover .pin-avatar { transform: scale(1.14); }
.pin-av-wrap, .pin-avatar { position: relative; width: 30px; height: 30px; justify-content: center; }
.pin-avatar { border-radius: 50%; color: #fff; }
.av-img, .av-emblem { position: absolute; inset: 0; width: 100%; height: 100%; border-radius: inherit; z-index: 2; }
.av-img { object-fit: cover; }
.av-emblem { background: linear-gradient(135deg,#ec4899,#7c3aed 48%,#1e1b4b); display: flex; align-items: center; justify-content: center; }
.pin-lock { position: absolute; right: -3px; bottom: -3px; width: 15px; height: 15px; border-radius: 50%; background: #111119; border: 1px solid rgba(255,255,255,.22); display: flex; align-items: center; justify-content: center; color: #fff; z-index: 4; pointer-events: none; }
.pin-dot { position: absolute; bottom: -2px; width: 6px; height: 6px; border-radius: 50%; transform: translateX(-50%); background: var(--pin-color,var(--pink)); box-shadow: 0 0 8px var(--pin-color,var(--pink)); pointer-events: none; }
.pin-tip { position: absolute; top: auto; bottom: calc(100% + 6px); padding: 4px 9px; border-radius: 8px; background: #1b1b28; border: 1px solid var(--border-strong); font-size: .7rem; line-height: 1.2; font-weight: 600; color: #fff; opacity: 0; pointer-events: none; transition: opacity .15s; z-index: 10; }
.bar-pin:hover .pin-tip, .bar-pin.pin-leader .pin-tip { opacity: 1; }
.bar-pin.pin-tip-right .pin-tip { right: -6px; left: auto; transform: none; }
.bar-pins.has-hover .bar-pin.pin-leader:not(:hover) .pin-tip { opacity: 0; }
.pin-popover { position: fixed; pointer-events: none; z-index: 120; background: var(--card); color: var(--text); border: 1px solid var(--border-strong); border-radius: 12px; padding: 11px 14px; min-width: 220px; max-width: 320px; opacity: 0; transform: translateY(4px); transition: .12s; }
.pin-popover.is-open { opacity: 1; transform: translateY(0); }
.pin-popover.is-interactive { pointer-events: auto; padding: 10px 10px 8px; }
.pop-cluster-head { font-size: .68rem; padding: 0 6px 6px; }
.pop-cluster-list { gap: 3px; max-height: 260px; overflow-y: auto; }
.pop-cluster-row { gap: 10px; padding: 6px 8px; border-radius: 8px; font-size: .78rem; font-weight: 600; }
.pop-cluster-row:hover { background: var(--pk12); }
.pop-cluster-name { gap: 6px; }
.pop-cluster-dot { width: 7px; height: 7px; border-radius: 50%; }
.pop-cluster-dot.is-ver { background: var(--green); }
.pop-cluster-dot.is-self { background: var(--gold); }
.pop-cluster-score { font-size: .74rem; font-weight: 800; color: var(--pink); }
.pin-pop-title { font-weight: 800; font-size: .86rem; line-height: 1.25; }
.pin-pop-sub { margin-top: 3px; font-size: .76rem; line-height: 1.38; color: var(--text-2); }
.master-track { position: relative; height: 18px; background: #1c1c29; border: 1px solid var(--border); }
[data-theme="light"] .master-track { background: #e3e0ec; }
.master-fill { position: relative; height: 100%; background: var(--grad); transition: width .9s cubic-bezier(.22,1,.36,1); }
.master-fill::after { content: ''; position: absolute; inset: 0; background: linear-gradient(110deg,transparent 25%,rgba(255,255,255,.32) 50%,transparent 75%); transform: translateX(-100%); animation: barSheen 3.2s ease-in-out infinite; }
@keyframes barSheen { 0% { transform: translateX(-100%); } 55%,100% { transform: translateX(180%); } }
.master-ticks { position: absolute; inset: 0; pointer-events: none; }
.master-tick { position: absolute; inset: 0 auto; width: 1px; background: rgba(10,10,16,.55); }
.milestone-row { display: grid; grid-template-columns: 18% 12% 20% 20% 15% 7% 8%; margin-top: 10px; font-size: .72rem; color: var(--text-3); }
.milestone-row.ms-zoom-mw { grid-template-columns: 20% 20% 20% 10% 16% 14%; }
.ms-item { gap: 2px; }
.ms-pct { font-size: .7rem; color: var(--pink); font-weight: 700; }
.ms-name { gap: 5px; color: var(--text-2); font-size: .7rem; white-space: nowrap; }
.ms-dot { width: 5px; height: 5px; border-radius: 50%; background: var(--pink); }
.ms-end { text-align: right; align-items: flex-end; }
.ms-end .ms-name { justify-content: flex-end; }

/* SECTIONS, CONTROLS, PILLS */
.section-block { margin-top: 48px; }
.sec-head { align-items: flex-end; flex-wrap: wrap; gap: 18px; margin-bottom: 20px; }
.sec-title { font-size: clamp(1.75rem,3.2vw,2.35rem); font-weight: 900; letter-spacing: -.035em; line-height: 1.1; margin-top: 4px; }
.sec-sub { margin-top: 8px; max-width: 560px; font-size: .92rem; color: var(--text-2); }
.controls { gap: 10px; }
.seg-pills { display: inline-flex; background: var(--card); border: 1px solid var(--border); padding: 4px; gap: 2px; }
.seg-btn { border: 0; background: transparent; color: var(--text-2); font-size: .8rem; font-weight: 600; padding: 6px 14px; }
.seg-btn.active { background: var(--card-2); color: var(--text); box-shadow: 0 0 0 1px var(--border-strong); }
.sort-select { background: var(--card); border: 1px solid var(--border); color: var(--text); font-size: .8rem; font-weight: 600; padding: 8px 14px; }

.pill-row { margin-bottom: 14px; }
.pill { --pc: var(--text-2); font-size: .74rem; font-weight: 600; padding: 4px 11px; background: color-mix(in srgb,var(--pc) 13%,transparent); border: 1px solid color-mix(in srgb,var(--pc) 36%,transparent); color: var(--pc); }
.pill.arm64 { --pc: #7dd3fc; } .pill.native { --pc: #f9a8d4; } .pill.hybrid { --pc: #c4b5fd; } .pill.fast { --pc: #fdba74; } .pill.archived { --pc: #fca5a5; }
.pill.xbox { --pc: #6ee7b7; } .pill.ps5 { --pc: #93c5fd; } .pill.verified { --pc: #34d399; } .pill.warn { --pc: #fde047; } .pill.private { --pc: #d8b4fe; }
[data-theme="light"] .pill.arm64 { --pc: #0369a1; } [data-theme="light"] .pill.native { --pc: #be185d; } [data-theme="light"] .pill.hybrid { --pc: #6d28d9; } [data-theme="light"] .pill.fast { --pc: var(--orange); } [data-theme="light"] .pill.archived { --pc: #b91c1c; }
[data-theme="light"] .pill.xbox, [data-theme="light"] .pill.verified { --pc: #047857; } [data-theme="light"] .pill.ps5 { --pc: #1d4ed8; } [data-theme="light"] .pill.warn { --pc: var(--gold); } [data-theme="light"] .pill.private { --pc: #7e22ce; }

/* PROJECT CARDS */
.race-list { gap: 14px; }
.race-card { padding: 15px 18px; transition: .15s; }
.race-card:hover { border-color: var(--border-strong); background: var(--card-hover); }
.race-card:target { border-color: var(--pink); box-shadow: 0 0 0 2px color-mix(in srgb,var(--pink) 22%,transparent); }
.race-card.is-compact { padding: 13px 16px; }
.race-card.is-archived { opacity: .76; border-style: dashed; }
.race-card.is-filtered-out { display: none; }
.rc-v2-top { gap: 12px; flex-wrap: wrap; }
.rc-v2-left { gap: 10px; flex: 1 1 240px; }
.rc-rank { font-size: 1.15rem; font-weight: 900; color: var(--pink); width: 22px; text-align: center; }
.rc-avatar { position: relative; width: 38px; height: 38px; border-radius: 10px; display: flex; align-items: center; justify-content: center; font-size: .88rem; font-weight: 800; color: #fff; background: linear-gradient(135deg,var(--accent,#ec4899),#1e1b4b); border: 1px solid rgba(255,255,255,.16); }
.rc-name { font-size: 1.02rem; font-weight: 800; letter-spacing: -.02em; line-height: 1.2; overflow-wrap: anywhere; }
.rc-repo { font-size: .78rem; color: var(--text-3); margin-top: 2px; display: inline-block; overflow-wrap: anywhere; max-width: 100%; }
.rc-v2-right { gap: 8px; flex-wrap: wrap; justify-content: flex-end; }
.mw-score-badge { gap: 8px; padding: 6px 12px; border-radius: 10px; background: var(--card-2); border: 1px solid var(--border-strong); }
.mw-score-num, .rc-mw-score { font-size: 1.55rem; font-weight: 800; line-height: 1; letter-spacing: -.02em; font-family: var(--font-mono); color: var(--text); }
.rc-score-col { align-items: flex-end; gap: 4px; }
.bp-strip { display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); gap: 10px; margin-bottom: 16px; }
.bp-card { gap: 3px; padding: 10px 12px; border-radius: 12px; }
.bp-card:hover { background: var(--card-hover); }
.bp-kicker { font-size: .66rem; }
.bp-port { font-size: .9rem; font-weight: 800; color: var(--text); }
.bp-meta { font-size: .72rem; font-weight: 700; color: var(--pink); }
.lb-fold { margin-top: 16px; }
.lb-fold-nested { margin-top: 14px; border-style: dashed; border-color: var(--border-strong); }
.lb-fold > summary, .lb-fold-nested > summary { padding: 12px 16px; font-size: .84rem; font-weight: 700; color: var(--text-2); }
.lb-fold-body { padding: 14px 16px 16px; border-top: 1px solid var(--border); }
.mt-wl { --wc: var(--text-2); display: inline-block; font-size: .62rem; font-weight: 800; letter-spacing: .04em; text-transform: uppercase; padding: 1px 6px; margin-left: 5px; vertical-align: middle; background: var(--card-2); color: var(--wc); border: 1px solid color-mix(in srgb,var(--wc) 40%,transparent); }
.mt-wl.wl-std { --wc: var(--purple); } .mt-wl.wl-endurance { --wc: var(--green); } .mt-wl.wl-open { --wc: var(--blue); } .mt-wl.wl-light { --wc: var(--gold); }
.mw-grade-pill { --gc: var(--purple); font-size: .74rem; font-weight: 800; padding: 2px 7px; background: color-mix(in srgb,var(--gc) 14%,transparent); color: var(--gc); border: 1px solid color-mix(in srgb,var(--gc) 36%,transparent); }
.mw-grade-pill.grade-a { --gc: var(--green); } .mw-grade-pill.grade-b { --gc: var(--blue); } .mw-grade-pill.grade-c { --gc: var(--gold); } .mw-grade-pill.grade-d { --gc: var(--red); }
.act-badge { gap: 5px; padding: 4px 9px; font-size: .7rem; font-weight: 700; color: var(--text-2); }
.act-badge i { width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
.act-badge.act-very-active { color: var(--green); border-color: color-mix(in srgb,var(--green) 36%,transparent); }
.act-badge.act-active { color: var(--blue); border-color: color-mix(in srgb,var(--blue) 36%,transparent); }
.act-badge.act-quiet { color: var(--gold); }
.rc-v2-meta { gap: 10px 14px; flex-wrap: wrap; margin-top: 10px; }
.rc-v2-meta .pill-row { margin: 0; gap: 6px; }
.rc-spec-strip { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 14px; font-size: .76rem; color: var(--text-2); }
.fps60-wrap { gap: 8px; min-width: 170px; flex: 1 1 190px; max-width: 260px; }
.fps60-track { position: relative; flex: 1; height: 8px; }
.fps60-fill { height: 100%; background: var(--grad); }
.fps60-fill.is-unver { background: var(--text-3); opacity: .45; }
.fps60-tick30 { position: absolute; left: 50%; inset-block: -3px; width: 1.5px; background: var(--text-2); opacity: .75; }
.fps60-lbl { font-size: .7rem; color: var(--text-3); }
.rc-short { font-size: .86rem; color: var(--text-2); line-height: 1.46; margin: 9px 0 10px; }
.rc-summary { font-size: .9rem; color: var(--text-2); line-height: 1.56; margin-bottom: 14px; }
.rc-btn { gap: 5px; padding: 5px 12px; border: 1px solid var(--border-strong); background: rgba(255,255,255,.03); color: var(--text-2); font-size: .75rem; font-weight: 600; }
.rc-btn:hover { background: var(--card-hover); }
.rc-btn.is-copied { border-color: var(--green); color: var(--green); background: color-mix(in srgb,var(--green) 12%,transparent); }
.rc-tech-details { width: 100%; margin-top: 8px; }
.rc-tech-summary { padding: 8px 12px; font-size: .74rem; font-weight: 700; color: var(--text-2); }
.rc-tech-chev, .faq-chev { color: var(--pink); font-weight: 800; transition: transform .15s; }
.rc-tech-body { padding: 13px 15px 15px; border-top: 1px solid var(--border); gap: 13px; }
.rc-drawer-sec { gap: 7px; }
.rc-mw-grid { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 8px; }
.rc-mw-pill { padding: 8px 10px; border-radius: 8px; font-size: .72rem; color: var(--text-2); gap: 5px; }
.rc-mw-pill-top { align-items: baseline; gap: 6px; }
.rc-mw-bar { display: block; height: 5px; background: var(--card-2); }
.rc-mw-bar::after { content: ''; display: block; height: 100%; width: var(--w, 0); background: var(--grad); }
.rc-mw-pill.is-pen { border-color: color-mix(in srgb,var(--red) 42%,transparent); color: var(--red); }
.rc-mw-pill.is-pen strong { color: var(--red); }
.rc-mw-bar.is-pen::after { background: var(--red); }
.rc-climb-box { padding: 11px 13px; border-radius: 10px; background: color-mix(in srgb,var(--purple) 8%,transparent); border: 1px solid color-mix(in srgb,var(--purple) 28%,transparent); }
.rc-climb-head { font-size: .72rem; font-weight: 800; color: var(--purple); margin-bottom: 6px; }
.rc-climb-list, .wb-list, .rc-blocker-list { list-style: none; gap: 6px; }
.rc-climb-list { font-size: .82rem; line-height: 1.46; }
.rc-climb-list li { display: flex; gap: 7px; align-items: flex-start; }
.rc-climb-list li::before { content: '→'; font-weight: 800; color: var(--pink); }
.rc-compact-climb { margin: 0 0 8px; padding: 6px 10px; border-radius: 8px; font-size: .76rem; line-height: 1.4; color: var(--text-2); background: color-mix(in srgb,var(--purple) 8%,transparent); border: 1px solid color-mix(in srgb,var(--purple) 26%,transparent); }
.rc-compact-climb strong { color: var(--purple); font-weight: 800; }
.wb-list li { display: flex; gap: 9px; align-items: flex-start; font-size: .84rem; color: var(--text-2); line-height: 1.46; }
.wb-list.works li::before { content: '✓'; color: var(--green); font-weight: 800; }
.wb-list.blocking li::before { content: '–'; color: var(--red); font-weight: 800; }
.rc-blocker-item { font-size: .8rem; color: var(--text-2); line-height: 1.46; padding-left: 12px; position: relative; }
.rc-blocker-item::before { content: ''; position: absolute; left: 0; top: 7px; width: 5px; height: 5px; border-radius: 50%; background: var(--orange); }
.rc-blocker-item.sev-major::before { background: var(--red); }
.rc-blocker-sev { font-size: .68rem; font-weight: 800; text-transform: uppercase; padding: 1px 5px; border-radius: 4px; margin-right: 5px; background: color-mix(in srgb,var(--red) 16%,transparent); color: var(--red); border: 1px solid color-mix(in srgb,var(--red) 36%,transparent); }
.rc-blocker-link { font-size: .72rem; color: var(--pink); margin-left: 5px; }
.rc-drawer-lang-note { font-size: .72rem; color: var(--text-3); font-style: italic; }
.rc-drawer-foot { flex-wrap: wrap; gap: 8px 14px; padding-top: 10px; border-top: 1px solid var(--border); font-size: .76rem; color: var(--text-3); }

/* ADAMANTIUM BREAKTHROUGHS SPOTLIGHT */
.bt-box { margin-top: 34px; border: 1px solid color-mix(in srgb,var(--purple) 36%,transparent); border-radius: 18px; padding: 22px 24px; background: linear-gradient(135deg,color-mix(in srgb,var(--purple) 9%,var(--card)),color-mix(in srgb,var(--pink) 6%,var(--card)) 56%,var(--card)); }
.bt-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.bt-kicker { font-weight: 800; color: var(--purple); }
.bt-sub { font-size: .84rem; color: var(--text-2); margin-top: 4px; max-width: 72ch; }
.bt-ver-pill { font-size: .72rem; font-weight: 800; padding: 4px 10px; border: 1px solid color-mix(in srgb,var(--pink) 42%,transparent); background: color-mix(in srgb,var(--pink) 12%,var(--card)); color: var(--pink); }
.bt-grid { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 12px; margin-top: 14px; }
.bt-card { border-color: var(--border-strong); padding: 14px 15px; }
.bt-card:hover { border-color: color-mix(in srgb,var(--purple) 55%,transparent); }
.bt-top { gap: 6px; flex-wrap: wrap; }
.bt-tier { font-size: .66rem; font-weight: 800; letter-spacing: .05em; padding: 2px 8px; border: 1px solid color-mix(in srgb,var(--gold) 45%,transparent); background: color-mix(in srgb,var(--gold) 12%,var(--card-2)); color: var(--gold); }
.bt-hw, .bt-src { font-size: .68rem; color: var(--text-3); }
.bt-metric { font-size: .75rem; font-weight: 800; color: var(--green); }
.bt-title { font-size: .92rem; font-weight: 800; line-height: 1.3; color: var(--text); }
.bt-desc { font-size: .8rem; color: var(--text-2); line-height: 1.46; }
.bt-card-foot { margin-top: auto; padding-top: 8px; border-top: 1px solid var(--border); gap: 8px; flex-wrap: wrap; }
.bt-link { font-size: .74rem; font-weight: 800; color: var(--pink); }
.bt-foot { margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--border); gap: 12px; flex-wrap: wrap; }
.bt-foot-txt { font-size: .79rem; color: var(--text-2); flex: 1 1 380px; }

/* LAUNCHERS */
.launcher-box { margin-top: 40px; border: 1px solid color-mix(in srgb,var(--cyan) 36%,transparent); border-radius: 18px; padding: 24px 26px; background: linear-gradient(135deg,color-mix(in srgb,var(--cyan) 8%,var(--card)),color-mix(in srgb,var(--green) 5%,var(--card)) 55%,var(--card)); }
.lch-kicker { font-size: .72rem; font-weight: 800; color: var(--cyan); }
.lch-meta-row { gap: 7px; margin-top: 8px; }
.lch-pill { font-size: .72rem; font-weight: 700; padding: 3px 9px; border: 1px solid var(--border-strong); background: var(--card-2); color: var(--text-2); }
.lch-pill.ver { color: var(--green); border-color: color-mix(in srgb,var(--green) 36%,transparent); background: color-mix(in srgb,var(--green) 12%,transparent); }
.lch-cta-primary { gap: 6px; padding: 9px 15px; border-radius: 10px; font-size: .84rem; font-weight: 800; color: #051318; background: linear-gradient(135deg,#22d3ee,#34d399); border: 1px solid rgba(52,211,153,.55); }
.lch-cta-primary:hover { transform: translateY(-1px); filter: brightness(1.06); }
.launcher-grid-2 { gap: 14px; margin-top: 12px; }
.lch-col { padding: 14px 16px; }
.lch-col-head { gap: 12px; }
.lch-col-logo { width: 48px; height: 48px; object-fit: contain; border-radius: 10px; background: #0f172a; padding: 4px; }
.lch-col-title { font-size: .96rem; font-weight: 800; line-height: 1.25; }
.lch-col-desc { font-size: .84rem; color: var(--text-2); line-height: 1.46; }
.lch-col-warn { font-size: .78rem; font-weight: 700; color: var(--red); }
.lch-col-foot { margin-top: auto; padding-top: 4px; }
.lch-full { grid-column: 1 / -1; }
.mw-v22b, .rc-v22-box { border: 1px dashed var(--border-strong); }
.mw-v22b { font: 700 .74rem/1.35 var(--font-mono); color: var(--text-2); background: var(--card-2); padding: 2px 8px; }
.rc-v22-box { padding: 8px 10px; border-radius: 9px; font-size: .74rem; color: var(--text-2); line-height: 1.45; }
.lch-reqs-bar { margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--border); font-size: .8rem; color: var(--text-2); gap: 3px; }

/* TABLES (#mac-tests, #hardware) */
.hw-thresholds { display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); gap: 12px; margin-bottom: 18px; }
.hw-th { border-radius: 12px; padding: 14px 16px; }
.hw-th-v { font-size: .96rem; font-weight: 800; }
.hw-th-l { font-size: .76rem; color: var(--text-3); margin-top: 4px; }
.hw-table-wrap { overflow-x: auto; }
.hw-table, .mt-table { width: 100%; border-collapse: collapse; font-size: .84rem; }
.hw-table th { text-align: left; padding: 13px 14px; font-family: var(--font-mono); font-size: .72rem; letter-spacing: .06em; text-transform: uppercase; color: var(--text-3); border-bottom: 1px solid var(--border); }
.hw-table td { padding: 12px 14px; border-bottom: 1px solid var(--border); color: var(--text-2); vertical-align: middle; }
.hw-table tr:last-child td { border-bottom: none; }
.hw-table tr.console-row { background: rgba(139,92,246,.07); }
.hw-table tr:hover td { background: var(--card-hover); }
.hw-chip-name { font-weight: 700; color: var(--text); }
.num-cell { color: var(--text); }
.inline-bar { width: 76px; height: 4px; background: #202030; margin-top: 5px; }
.inline-bar-fill { height: 100%; background: var(--grad); transition: width .9s cubic-bezier(.22,1,.36,1); }
.mt-cta { gap: 6px; padding: 8px 15px; font-size: .8rem; font-weight: 700; color: var(--text); background: var(--pk12); border: 1px solid var(--pk40); }
.mt-cta:hover { background: color-mix(in srgb,var(--pink) 22%,transparent); border-color: var(--pink); transform: translateY(-1px); }
.mt-pill { font-size: .66rem; padding: 2px 7px; white-space: nowrap; line-height: 1.25; text-align: center; display: inline-block; }
.mt-prof { font-size: .68rem; color: var(--text-3); margin-top: 2px; }
.mt-table th { font-size: .66rem; letter-spacing: .04em; padding: 11px 7px; vertical-align: top; }
.mt-table td { padding: 9px 7px; vertical-align: top; }
.mt-table th:first-child, .mt-table td:first-child { padding-left: 14px; }
.mt-table th:last-child, .mt-table td:last-child { padding-right: 14px; text-align: right; }
.mt-table th:nth-child(6), .mt-table td:nth-child(6) { padding-right: 12px; }
.mt-table th:nth-child(7), .mt-table td:nth-child(7) { padding-left: 10px; }
.mt-table .num-cell { font-size: .78rem; }
.mt-table td:last-child, .mt-table .hw-chip-name, .mt-table .mt-fps, .mt-proj { white-space: normal; line-height: 1.28; }
.mt-table .mt-fps, .mt-proj { color: var(--text); }
.mt-table .mt-fps { font-size: .8rem; }
.mt-proj { font-weight: 700; }
.mt-notes { line-height: 1.4; font-size: .8rem; }
.mt-note-txt { display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; }
.mt-note-txt.is-expanded { display: block; -webkit-line-clamp: unset; overflow: visible; }
.mt-note-btn { display: none; margin-top: 4px; padding: 2px 8px; border: 1px solid var(--border-strong); background: var(--card); color: var(--pink); font-size: .7rem; font-weight: 700; }
.mt-more-wrap { border-top: 1px solid var(--border); background: var(--card-2); padding: 8px 14px; text-align: center; }
.mt-more-btn { background: transparent; border: 0; color: var(--pink); font-size: .76rem; font-weight: 700; padding: 4px 12px; }
.mt-more-btn:hover { background: var(--pk12); color: var(--text); }
.mt-src { font-size: .74rem; font-weight: 600; line-height: 1.25; color: var(--pink); display: inline-block; }
.mt-hub-links { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 12px; margin-top: 10px; padding: 0 4px; font-size: .78rem; color: var(--text-3); }
.mt-hub-links a { font-weight: 600; color: var(--text-2); }
.mt-hub-links a:hover { color: var(--pink); }

/* FOLDS, MINI CARDS, METHODOLOGY, FAQ, HUBS */
.sec-fold { margin-top: 22px; }
.sec-fold-summary { padding: 16px 20px; }
.sec-fold-summary:hover { background: var(--card-hover); }
.sec-fold-title { font-size: 1.04rem; font-weight: 800; letter-spacing: -.02em; }
.sec-fold-sub { font-size: .82rem; color: var(--text-2); margin-top: 2px; }
.sec-fold-body { padding: 16px 20px 20px; border-top: 1px solid var(--border); }
.dashed-head { margin-bottom: 16px; }
.dashed-title { font-size: 1.15rem; font-weight: 800; letter-spacing: -.02em; }
.dashed-sub { margin-top: 4px; font-size: .88rem; color: var(--text-2); }
.mini-grid { gap: 16px; }
.mini-card { padding: 18px; gap: 10px; }
.mini-top { align-items: flex-start; gap: 14px; }
.mini-id { gap: 12px; flex: 1 1 54%; }
.mini-id > div:last-child { min-width: 0; flex: 1; }
.mini-top > div:last-child { flex: 0 1 auto; max-width: 46%; }
.mini-av { width: 38px; height: 38px; border-radius: 10px; background: var(--card-2); border: 1px solid var(--border-strong); display: flex; align-items: center; justify-content: center; font-size: .78rem; font-weight: 800; }
.mini-name { font-weight: 800; font-size: 1.02rem; overflow-wrap: break-word; }
.mini-sub { font-size: .75rem; color: var(--text-3); display: inline-block; max-width: 100%; overflow-wrap: anywhere; }
.mini-pct { font-size: 1.45rem; font-weight: 900; line-height: 1; text-align: right; }
.mini-ms { font-size: .72rem; color: var(--text-3); margin-top: 3px; text-align: right; line-height: 1.35; }
.mini-desc { font-size: .84rem; color: var(--text-2); line-height: 1.54; }

.mw-why-box { padding: 16px 18px; border-radius: 14px; background: var(--card-2); border: 1px solid var(--border-strong); margin-bottom: 18px; }
.mw-why-title { font-size: 1.04rem; font-weight: 800; margin-bottom: 6px; }
.mw-why-desc { font-size: .84rem; color: var(--text-2); line-height: 1.54; margin-bottom: 12px; }
.mw-pillars-grid { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 10px; }
.mw-pillar-card, .sc-track-card { padding: 10px 12px; border-radius: 10px; font-size: .78rem; color: var(--text-2); line-height: 1.46; }
.mw-pillar-card strong, .sc-track-card strong { display: block; color: var(--text); font-size: .74rem; margin-bottom: 3px; }
.scoring-grid { display: grid; grid-template-columns: 1fr 1.18fr; gap: 20px; }
.scoring-card { padding: 24px 26px; gap: 0; }
.sc-head-title { font-size: 1.06rem; font-weight: 800; letter-spacing: -.02em; margin-bottom: 14px; }
.sc-list { gap: 11px; }
.sc-row { display: grid; grid-template-columns: 52px minmax(0,1fr); gap: 12px; align-items: baseline; padding-bottom: 9px; border-bottom: 1px solid var(--border); }
.sc-row:last-child { border-bottom: none; padding-bottom: 0; }
.sc-pct { font-size: .82rem; font-weight: 800; color: var(--pink); }
.sc-title { font-weight: 700; font-size: .9rem; }
.sc-desc { font-size: .82rem; color: var(--text-2); margin-top: 2px; line-height: 1.46; }
.sc-gw-strip, .sc-policy { margin-top: auto; padding-top: 14px; border-top: 1px solid var(--border); }
.sc-gw-strip-lbl { margin-bottom: 8px; }
.sc-gw-pills { gap: 6px; }
.sc-gw-pill { gap: 5px; padding: 4px 10px; font-size: .74rem; color: var(--text-2); }
.sc-gw-pill strong { font-size: .72rem; color: var(--orange); }
.sc-formula { font-size: .78rem; font-weight: 700; padding: 10px 13px; line-height: 1.46; overflow-x: auto; }
.sc-track-grid { margin-top: 12px; gap: 10px; }
.sc-policy { font-size: .8rem; color: var(--text-2); line-height: 1.5; gap: 6px; }
.sc-policy a { color: var(--pink); }

.faq-list { gap: 10px; }
.faq-item:hover, .faq-item[open] { border-color: var(--border-strong); }
.faq-summary { padding: 15px 20px; }
.faq-q { font-size: .94rem; font-weight: 700; line-height: 1.4; }
.faq-chev { font-size: 1.05rem; }
.faq-a { padding: 12px 20px 16px; border-top: 1px solid var(--border); font-size: .86rem; color: var(--text-2); line-height: 1.6; }

/* PLAYBOOK TEASER */
.pb-teaser { margin-top: 16px; padding: 16px 20px; border-radius: 14px; border: 1px solid var(--pk40); background: linear-gradient(135deg,rgba(139,92,246,.1),rgba(236,72,153,.08) 55%,rgba(251,146,60,.07)); gap: 16px; flex-wrap: wrap; }
.pb-teaser-main { flex: 1 1 380px; }
.pb-teaser-kicker { font-weight: 800; color: var(--pink); }
.pb-teaser-title { font-size: .96rem; font-weight: 800; margin-top: 3px; }
.pb-teaser-desc { font-size: .82rem; color: var(--text-2); margin-top: 3px; line-height: 1.46; }

/* FOOTER */
.footer { margin-top: 64px; border-top: 1px solid var(--border); padding: 28px 0 42px; font-size: .8rem; color: var(--text-3); }
.footer-inner { max-width: 1120px; margin: 0 auto; padding: 0 24px; flex-wrap: wrap; gap: 16px; }
.footer-links { gap: 16px; }

/* RESPONSIVE */
@media (min-width: 960px) {
  .mt-table { table-layout: fixed; }
  .mt-table th:nth-child(1) { width: 8%; }
  .mt-table th:nth-child(2) { width: 5.5%; }
  .mt-table th:nth-child(3) { width: 7.5%; }
  .mt-table th:nth-child(4) { width: 10%; }
  .mt-table th:nth-child(5) { width: 21%; }
  .mt-table th:nth-child(6) { width: 11%; }
  .mt-table th:nth-child(7) { width: 30%; }
  .mt-table th:nth-child(8) { width: 7%; }
}
@media (max-width: 959px) { .mt-table { min-width: 780px; } }
@media (max-width: 1120px) {
  .topbar { height: auto; }
  .topbar-inner { height: 54px; }
  .nav-links { display: none; }
  .mobile-nav { display: flex; align-items: center; gap: 6px; overflow-x: auto; scrollbar-width: none; padding: 0 12px 8px; border-top: 1px solid var(--border); }
  .mobile-nav a { flex-shrink: 0; display: inline-flex; align-items: center; min-height: 32px; padding: 4px 11px; border-radius: 99px; border: 1px solid var(--border); background: var(--card-2); font-size: .78rem; font-weight: 600; color: var(--text-2); white-space: nowrap; }
  .mobile-nav a:hover { border-color: var(--pink); color: var(--text); }
  .mobile-nav .nav-pb { font-size: .84rem; font-weight: 800; border-color: var(--pk40); background: var(--pk12); }
  .section-block, .launcher-box, .race-card { scroll-margin-top: 110px; }
}
@media (max-width: 920px) {
  .hero { min-height: 0; }
  .overall-top, .hero-grid, .wins-grid, .bt-grid, .launcher-grid-2, .mw-pillars-grid, .rc-status-grid, .mini-grid, .scoring-grid, .brief-list { grid-template-columns: minmax(0,1fr); }
  .stat-tiles, .hw-thresholds, .sc-track-grid, .rc-mw-grid, .bp-strip { grid-template-columns: repeat(2,minmax(0,1fr)); }
  .milestone-row { display: none; }
}
@media (max-width: 640px) {
  .topbar-inner { padding: 0 12px; gap: 8px; }
  .brand { font-size: .94rem; gap: 7px; }
  .topbar-right { gap: 6px; }
  .live-pill { padding: 4px 6px; font-size: .74rem; }
  .icon-btn { min-height: 36px; height: 36px; padding: 0 10px; font-size: .78rem; }
  .icon-btn.circle { width: 36px; }
  .container { padding: 0 14px; }
  .hero { min-height: 0; padding: 24px 0 34px; }
  .hero-bg { background: linear-gradient(135deg,#120b24,#1c1030 48%,#0a0a10); }
  .hero-title { font-size: clamp(2.05rem,8.4vw,2.65rem); line-height: 1.04; }
  .hero-verdict { font-size: clamp(1.2rem,5.2vw,1.55rem); }
  .hero-tier-grid, .stat-tiles { gap: 8px; }
  .hero-tier-card { padding: 9px 10px; }
  .hero-tier-lbl { font-size: .66rem; }
  .hero-tier-grade { font-size: .66rem; padding: 1px 5px; }
  .mac-checker-spotlight, .race-card, .bt-box, .launcher-box, .mini-card, .pb-teaser { padding: 14px; }
  .overall-card { padding: 20px 14px; overflow: hidden; }
  .bar-track-head { align-items: flex-start; gap: 8px; }
  .bar-track-title { font-size: .66rem; line-height: 1.35; }
  .bar-track-pct { font-size: .78rem; }
  .bar-stage { margin-top: 14px; padding: 72px 8px 0; }
  .bar-pins { height: 76px; }
  .pin-connectors { height: 24px; }
  .bar-pin { top: 28px; }
  .pin-av-wrap, .pin-avatar { width: 26px; height: 26px; }
  .bar-pin.pin-leader .pin-av-wrap, .bar-pin.pin-leader .pin-avatar { width: 28px; height: 28px; }
  .pin-cluster-badge { height: 26px; min-width: 28px; padding: 0 6px; font-size: .66rem; }
  .pin-tip { font-size: .66rem; padding: 3px 7px; }
  .brief-prev { flex-direction: column; align-items: stretch; gap: 6px; }
  .ticker-item { max-width: 82vw; }
  .controls { width: 100%; justify-content: space-between; gap: 8px; }
  .seg-btn { min-height: 36px; padding: 6px 11px; font-size: .78rem; }
  .sort-select { min-height: 38px; padding: 7px 10px; font-size: 16px; }
  .rc-mw-grid, .hw-thresholds { grid-template-columns: minmax(0,1fr); }
  .fps60-wrap { max-width: none; }
  .mc-hub-pill { flex-shrink: 0; padding: 4px 8px; }
  table.mt-table { min-width: 0; width: 100%; display: block; }
  .mt-table thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  .mt-table tbody { display: flex; flex-direction: column; gap: 10px; padding: 10px; }
  .mt-table tr { display: grid; grid-template-columns: minmax(0,1fr) auto; gap: 6px 10px; padding: 12px 13px; border: 1px solid var(--border); border-radius: 12px; background: var(--card-2); }
  .mt-table tr:hover td { background: transparent; }
  .mt-table td { display: block; padding: 0; border: 0; text-align: left; min-width: 0; }
  .mt-table td:nth-child(1) { grid-column: 1; font-weight: 800; color: var(--text); }
  .mt-table td:nth-child(2), .mt-table td:nth-child(4), .mt-table td:nth-child(8) { grid-column: 2; text-align: right; }
  .mt-table td:nth-child(2) { font-weight: 700; color: var(--text-2); }
  .mt-table td:nth-child(3) { grid-column: 1; font-size: .84rem; }
  .mt-table td:nth-child(5) { grid-column: 1/-1; padding: 7px 10px; border-radius: 8px; background: var(--card); border: 1px solid var(--border); font-size: .92rem; font-weight: 800; }
  .mt-table td:nth-child(6) { grid-column: 1; grid-row: 4; }
  .mt-table td:nth-child(7) { grid-column: 1/-1; grid-row: 5; }
  .mt-table td:nth-child(8) { grid-row: 4; }
  .mt-table td[colspan] { grid-column: 1/-1; text-align: center; }
  .mt-table .mt-note-txt { -webkit-line-clamp: 2; }
  .mt-table .mt-note-btn { display: inline-flex; align-items: center; }
}
@media (prefers-reduced-motion: reduce) {
  .live-dot, .master-fill::after { animation: none; }
  .master-fill, .inline-bar-fill { transition: none; }
}
"""

HUBS_CSS = r"""
/* Secondary hubs & subpages shared stylesheet (/compare/, /ports/, /fixes/, /16gb/, /m1..m6/, /air-mod/, /bench/, /playbook/) */
.hub-crumb, .pb-card-meta, .verdict-kicker, .mw-badge-code, .hw-table caption { font-family: var(--font-mono); }
.hub-hero, .pb-card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; }
.hub-hero { border-radius: 18px; padding: 28px 30px; margin-top: 28px; }
.hub-h1 { font-size: clamp(2rem,4.2vw,3rem); font-weight: 900; letter-spacing: -.035em; line-height: 1.06; margin: 8px 0 12px; }
.hub-crumb { font-size: .74rem; color: var(--text-3); margin-bottom: 10px; }
.hub-crumb a:hover { color: var(--text); text-decoration: underline; }
.mc-hubs { margin-left: auto; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.mc-hubs::-webkit-scrollbar { display: none; }
.cmp-lch-strip { margin-top: 14px; padding: 13px 16px; border-radius: 12px; background: var(--card-2); border: 1px solid var(--border); font-size: .84rem; color: var(--text-2); line-height: 1.5; scroll-margin-top: 84px; }
.cmp-lch-strip strong, .verdict-capsule strong { color: var(--text); }
.pb-grid { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 14px; }
.pb-card { display: flex; flex-direction: column; gap: 8px; min-width: 0; padding: 18px 20px; }
.pb-card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
.pb-card-title { font-size: .98rem; font-weight: 800; line-height: 1.3; }
.pb-card-meta { font-size: .74rem; color: var(--text-3); }
.pb-card-impact { font-size: .84rem; font-weight: 700; color: var(--green); line-height: 1.42; }
.pb-card-body { font-size: .84rem; color: var(--text-2); line-height: 1.5; }
.pb-card-caveat { font-size: .78rem; color: var(--text-2); background: var(--card-2); border-left: 3px solid var(--orange); padding: 7px 10px; border-radius: 6px; line-height: 1.46; }
.pb-card.dead-end { border-color: color-mix(in srgb,var(--red) 36%,transparent); }
.pb-card.trap-crit { border-color: color-mix(in srgb,var(--coral) 42%,transparent); }
.verdict-capsule { margin: 12px 0 16px; padding: 13px 16px; border-radius: 12px; border: 1px solid var(--border-strong); border-left: 3px solid var(--purple); background: var(--card-2); scroll-margin-top: 84px; }
.verdict-kicker { font-size: .68rem; font-weight: 800; letter-spacing: .06em; text-transform: uppercase; color: var(--purple); margin-bottom: 5px; }
.verdict-capsule p { margin: 0; font-size: .88rem; line-height: 1.54; color: var(--text-2); }
.mw-badge-box { display: flex; flex-direction: column; gap: 8px; margin-top: 14px; padding: 13px 16px; border-radius: 12px; border: 1px solid var(--border-strong); background: var(--card-2); }
.mw-badge-row { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
.mw-badge-code { flex: 1 1 260px; font-size: .72rem; color: var(--text-2); background: var(--bg-2); border: 1px solid var(--border); border-radius: 8px; padding: 6px 10px; overflow-x: auto; white-space: nowrap; }
.hw-table caption { caption-side: top; text-align: left; font-size: .72rem; color: var(--text-3); padding: 10px 14px 4px; }
#m6-16gb { scroll-margin-top: 84px; }
@media (max-width: 920px) { .pb-grid { grid-template-columns: minmax(0,1fr); } }
@media (max-width: 640px) {
  .pb-card, .hub-hero { padding: 14px; }
  .hub-hero { margin-top: 16px; }
  .hub-h1 { font-size: clamp(1.75rem,8vw,2.3rem); }
  .mc-hubs { flex-wrap: nowrap; gap: 4px; max-width: 56vw; overflow-x: auto; }
  .mt-table caption { display: block; }
}
"""

PLAYBOOK_CSS = r"""
/* Playbook & Deep Blueprint dedicated stylesheet (/playbook/ & /playbook/guides/*) */
.pb-qs { margin-top: 12px; border-top: 1px solid var(--border); padding-top: 10px; }
.pb-qs summary { list-style: none; display: flex; align-items: center; justify-content: space-between; gap: 12px; cursor: pointer; font-size: .82rem; font-weight: 700; }
.pb-qs ol { margin: 10px 0 0 18px; display: flex; flex-direction: column; gap: 6px; font-size: .82rem; color: var(--text-2); line-height: 1.5; }
.pb-agent-box { margin-top: 18px; padding: 20px 22px; border-radius: 16px; border: 1px solid rgba(236,72,153,.45); background: linear-gradient(135deg,rgba(139,92,246,.14),rgba(236,72,153,.1) 52%,rgba(251,146,60,.08)); box-shadow: 0 12px 32px rgba(236,72,153,.08); }
.pb-agent-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }
.pb-agent-kicker { font-family: var(--font-mono); font-size: .72rem; font-weight: 800; letter-spacing: .08em; color: var(--gold); text-transform: uppercase; }
.pb-agent-title { font-size: 1.18rem; font-weight: 900; letter-spacing: -.02em; color: var(--text); margin-bottom: 6px; }
.pb-agent-pitch { font-size: .88rem; color: var(--text-2); line-height: 1.55; margin-bottom: 14px; }
.pb-agent-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.pb-cmd-strip { margin-top: 12px; padding: 9px 12px; border-radius: 10px; background: var(--card-2); border: 1px solid var(--border); font-family: var(--font-mono); font-size: .76rem; color: var(--text-2); overflow-x: auto; white-space: nowrap; }
ul.guide-toc-list { list-style: none; margin: 10px 0 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
ul.guide-toc-list li { min-width: 0; }
ul.guide-toc-list a { display: block; white-space: normal; overflow-wrap: anywhere; line-height: 1.4; }
ul.guide-toc-list li.toc-h2 { margin-top: 5px; }
ul.guide-toc-list li.toc-h2:first-child { margin-top: 0; }
ul.guide-toc-list li.toc-h2 a { font-weight: 700; color: var(--text); font-size: .86rem; }
ul.guide-toc-list li.toc-h3 { padding-left: 14px; border-left: 1px solid var(--border); margin-left: 6px; }
ul.guide-toc-list li.toc-h3 a { color: var(--text-2); font-size: .8rem; }
ul.guide-toc-list a:hover { color: var(--pink); }
ul.guide-toc-list code { font-family: var(--font-mono); font-size: .88em; background: var(--border); padding: 1px 4px; border-radius: 4px; }
.pb-diag-list { display: flex; flex-direction: column; gap: 10px; margin-top: 16px; }
.pb-diag-row { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; display: flex; flex-direction: column; gap: 6px; }
.pb-diag-top { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.pb-diag-cmd { font-family: var(--font-mono); font-size: .76rem; color: var(--text); background: var(--card-2); border: 1px solid var(--border); border-radius: 8px; padding: 7px 10px; overflow-x: auto; white-space: nowrap; }
.pb-filter-bar { position: sticky; top: 58px; z-index: 35; margin-top: 22px; padding: 12px 14px; border-radius: 14px; border: 1px solid var(--border-strong); background: rgba(17,17,25,.92); backdrop-filter: blur(14px); display: flex; flex-direction: column; gap: 8px; }
[data-theme="light"] .pb-filter-bar { background: rgba(255,255,255,.94); }
.pb-filter-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.pb-filter-label { font-family: var(--font-mono); font-size: .68rem; font-weight: 700; color: var(--text-3); text-transform: uppercase; letter-spacing: .06em; margin-right: 2px; }
.pb-f-pill { border: 1px solid var(--border); background: var(--card-2); color: var(--text-2); border-radius: 99px; padding: 4px 10px; font-size: .74rem; font-weight: 600; cursor: pointer; }
.pb-f-pill:hover { border-color: var(--pink); color: var(--text); }
.pb-f-pill.active { background: color-mix(in srgb,var(--pink) 16%,transparent); border-color: var(--pink); color: var(--text); }
.pb-search-input { flex: 1 1 210px; min-width: 160px; background: var(--card-2); border: 1px solid var(--border); border-radius: 9px; padding: 6px 11px; color: var(--text); font-family: var(--font-mono); font-size: .8rem; }
.pb-search-input::placeholder { color: var(--text-3); }
.pb-match-count { font-family: var(--font-mono); font-size: .74rem; font-weight: 700; color: var(--pink); margin-left: auto; }
.pb-tier-head { margin: 18px 0 12px; border: 1px solid var(--border); border-radius: 12px; background: var(--card-2); padding: 10px 14px; }
.pb-tier-head > summary { cursor: pointer; list-style: none; display: flex; align-items: center; justify-content: space-between; gap: 10px; font-size: .92rem; font-weight: 800; color: var(--text); }
.pb-tier-head > .pb-grid { margin-top: 12px; }
.pb-card.pb-hyp { border-color: color-mix(in srgb,var(--blue) 42%,transparent); border-left: 3px solid var(--blue); background: linear-gradient(180deg,color-mix(in srgb,var(--blue) 6%,transparent),var(--card) 55%); }
.pb-card.pb-hyp.pb-hyp-t3 { border-color: color-mix(in srgb,var(--orange) 42%,transparent); border-left: 3px solid var(--orange); background: linear-gradient(180deg,color-mix(in srgb,var(--orange) 6%,transparent),var(--card) 55%); }
.pb-details { margin-top: 4px; border-top: 1px solid var(--border); padding-top: 8px; }
.pb-details > summary { cursor: pointer; list-style: none; font-family: var(--font-mono); font-size: .74rem; font-weight: 700; color: var(--pink); display: flex; align-items: center; justify-content: space-between; }
.pb-details-body { margin-top: 8px; display: flex; flex-direction: column; gap: 7px; }
.pb-warn-box { font-size: .78rem; color: var(--red); background: color-mix(in srgb,var(--red) 10%,transparent); border: 1px solid color-mix(in srgb,var(--red) 34%,transparent); border-left: 3px solid var(--red); border-radius: 7px; padding: 7px 10px; line-height: 1.45; }
.pb-id-row { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.pb-id-chip { display: inline-flex; align-items: center; padding: 2px 7px; border-radius: 6px; border: 1px solid var(--border-strong); background: var(--card-2); color: var(--text-2); font-family: var(--font-mono); font-size: .7rem; font-weight: 600; }
.pb-id-chip:hover { border-color: var(--pink); color: var(--text); }
.pb-anchor-btn, .pb-ab { border: 1px solid var(--border); background: transparent; color: var(--text-3); border-radius: 6px; padding: 1px 6px; font-family: var(--font-mono); font-size: .7rem; font-weight: 700; cursor: pointer; flex-shrink: 0; }
.pb-anchor-btn:hover, .pb-ab:hover { border-color: var(--pink); color: var(--pink); }
.pb-is-hidden { display: none !important; }
.pb-t0-top { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: 5px; }
.pb-err-code { font-family: var(--font-mono); font-size: .76rem; }
.pb-rt a { display: inline-flex; align-items: center; padding: 2px 6px; margin: 2px 3px 2px 0; border-radius: 6px; border: 1px solid var(--border-strong); background: var(--card-2); color: var(--text-2); font-family: var(--font-mono); font-size: .7rem; font-weight: 600; }
.pb-rt a:hover { border-color: var(--pink); color: var(--text); }
.pb-c { background: var(--card); border: 1px solid var(--border); border-radius: 14px; display: flex; flex-direction: column; min-width: 0; padding: 11px 14px; gap: 5px; }
.pb-c.dead-end { border-color: color-mix(in srgb,var(--red) 36%,transparent); }
.pb-c.trap-crit { border-color: color-mix(in srgb,var(--coral) 42%,transparent); }
.pb-c.pb-hyp { border-color: color-mix(in srgb,var(--blue) 42%,transparent); border-left: 3px solid var(--blue); }
.pb-c.pb-hyp.pb-hyp-t3 { border-color: color-mix(in srgb,var(--orange) 42%,transparent); border-left: 3px solid var(--orange); }
.pb-c header { display: flex; align-items: center; gap: 6px; min-width: 0; }
.pb-c h3 { font-size: .88rem; font-weight: 800; color: var(--text); line-height: 1.28; min-width: 0; }
.pb-c p { font-size: .79rem; color: var(--text-2); line-height: 1.42; }
.pb-c footer { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; font-family: var(--font-mono); font-size: .7rem; color: var(--text-3); }
.pb-c footer a, .pb-cat-link { color: var(--pink); font-weight: 700; text-decoration: underline; text-underline-offset: 2px; }
.pb-md-body { line-height: 1.65; font-size: .92rem; color: var(--text-2); display: flex; flex-direction: column; gap: 12px; }
.pb-md-body h2, .pb-md-body h3, .pb-md-body h4 { color: var(--text); font-weight: 800; scroll-margin-top: 84px; }
.pb-md-body h2 { border-top: 1px solid var(--border); padding-top: 18px; margin-top: 12px; font-size: 1.32rem; }
.pb-md-body h3 { font-size: 1.05rem; margin-top: 8px; }
.pb-md-body ul, .pb-md-body ol { margin-left: 20px; display: flex; flex-direction: column; gap: 6px; }
.pb-md-body strong { color: var(--text); }
.pb-md-body a { color: var(--pink); text-decoration: underline; text-underline-offset: 3px; }
.pb-md-pre { background: var(--card-2); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; overflow-x: auto; font-family: var(--font-mono); font-size: .78rem; line-height: 1.5; color: var(--text); }
.pb-md-hr { border: 0; border-top: 1px solid var(--border); margin: 8px 0; }
@media (max-width: 640px) {
  .pb-agent-box { padding: 16px; }
  .pb-filter-bar { top: 52px; padding: 10px; }
  .pb-search-input { font-size: 16px; }
}
"""

# Reuse the same directory handling in the tracker, guides and standalone hubs.
FILE_LINKS_JS = r"""
  function localHref(href) {
    if (location.protocol !== 'file:' || /^(?:[a-z][a-z0-9+.-]*:|\/|#|\?)/i.test(href)) return href;
    return href.replace(/^([^?#]*\/)(?=[?#]|$)/, '$1index.html');
  }
  if (location.protocol === 'file:') {
    document.querySelectorAll('a[href]').forEach(a => {
      const href = a.getAttribute('href');
      const path = localHref(href);
      if (path !== href) a.setAttribute('href', path);
    });
  }
"""

NOTE_TOGGLE_JS = r"""
  function toggleNote(e) {
    const btn = e.target.closest('.mt-note-btn');
    const note = btn ? (btn.previousElementSibling && btn.previousElementSibling.classList.contains('mt-note-txt') ? btn.previousElementSibling : null) : e.target.closest('.mt-note-txt');
    if (!note) return;
    if (e.type === 'keydown') {
      if (btn) return;
      if (e.key !== 'Enter' && e.key !== ' ') return;
      e.preventDefault();
      if (e.repeat) return;
    }
    const expanded = note.classList.toggle('is-expanded');
    note.setAttribute('aria-expanded', String(expanded));
    const sibBtn = btn || (note.nextElementSibling && note.nextElementSibling.classList.contains('mt-note-btn') ? note.nextElementSibling : null);
    if (sibBtn) {
      sibBtn.setAttribute('aria-expanded', String(expanded));
      sibBtn.textContent = expanded ? (sibBtn.dataset.less || 'Hide note -') : (sibBtn.dataset.more || 'Show note +');
    }
  }
  document.addEventListener('click', toggleNote);
  document.addEventListener('keydown', toggleNote);
"""

APP_JS = "(function () {\n" + FILE_LINKS_JS + NOTE_TOGGLE_JS + r"""
  const DATA = window.METALWATCH_DATA || {};
  const SUPPORTED_LANGS = ['en', 'es', 'fr', 'de', 'pt'];
  const I18N_UI = (DATA.i18n && DATA.i18n.ui) || {};
  const PAGE_LANG = (DATA.page_lang && SUPPORTED_LANGS.includes(DATA.page_lang)) ? DATA.page_lang : 'en';
  const PROJECTS = DATA.projects_slim || DATA.projects || [];
  const PROJECTS_BY_ID = new Map(PROJECTS.map(p => [p.id, p]));

  function t(key) {
    const pack = I18N_UI[PAGE_LANG] || I18N_UI.en || {};
    if (Object.prototype.hasOwnProperty.call(pack, key)) return pack[key];
    const enPack = I18N_UI.en || {};
    return Object.prototype.hasOwnProperty.call(enPack, key) ? enPack[key] : key;
  }

  function esc(val) {
    return String(val == null ? '' : val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  // Theme toggle (Dark default)
  const root = document.documentElement;
  let savedTheme = 'dark';
  try { savedTheme = localStorage.getItem('mw-theme') || 'dark'; } catch (_) {}
  if (savedTheme === 'light') root.setAttribute('data-theme', 'light');
  const themeBtn = document.getElementById('theme-toggle');
  function syncThemeBtn() {
    if (!themeBtn) return;
    const isLight = root.getAttribute('data-theme') === 'light';
    themeBtn.title = isLight ? t('theme_to_dark') : t('theme_to_light');
    themeBtn.textContent = isLight ? '☀' : '☾';
  }
  syncThemeBtn();
  if (themeBtn) {
    themeBtn.addEventListener('click', () => {
      const next = root.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
      if (next === 'light') root.setAttribute('data-theme', 'light');
      else root.removeAttribute('data-theme');
      try { localStorage.setItem('mw-theme', next); } catch (_) {}
      syncThemeBtn();
    });
  }

  // Relative updated time
  function updateAge() {
    if (!DATA.meta || !DATA.meta.last_updated_utc) return;
    const dt = new Date(DATA.meta.last_updated_utc);
    const diffSec = Math.max(0, Math.floor((Date.now() - dt.getTime()) / 1000));
    let txt;
    if (diffSec < 60) txt = t('time_s_ago').replace('{n}', diffSec);
    else if (diffSec < 3600) txt = t('time_m_ago').replace('{n}', Math.floor(diffSec / 60));
    else if (diffSec < 172800) txt = t('time_h_ago').replace('{n}', Math.floor(diffSec / 3600));
    else txt = t('time_d_ago').replace('{n}', Math.floor(diffSec / 86400));
    const el = document.getElementById('updated-rel');
    if (el) {
      el.textContent = `${t('updated_prefix')} ${txt}`;
      el.title = `UTC: ${DATA.meta.last_updated_utc} | Local: ${dt.toLocaleString()}`;
    }
  }
  updateAge();
  setInterval(updateAge, 30000);

  // Live elapsed timer (guarded when Hero timer is removed)
  const releaseTs = DATA.meta && DATA.meta.dump_released_utc ? new Date(DATA.meta.dump_released_utc).getTime() : 0;
  function pad(n) { return String(n).padStart(2, '0'); }
  function tickCountdown() {
    const dEl = document.getElementById('cd-d');
    if (!dEl || !releaseTs) return;
    const s = Math.max(0, Math.floor((Date.now() - releaseTs) / 1000));
    dEl.textContent = pad(Math.floor(s / 86400));
    const hEl = document.getElementById('cd-h');
    const mEl = document.getElementById('cd-m');
    const sEl = document.getElementById('cd-s');
    if (hEl) hEl.textContent = pad(Math.floor((s % 86400) / 3600));
    if (mEl) mEl.textContent = pad(Math.floor((s % 3600) / 60));
    if (sEl) sEl.textContent = pad(s % 60);
  }
  if (document.getElementById('cd-d')) {
    tickCountdown();
    setInterval(tickCountdown, 1000);
  }

  // Progress bar reveal observer
  let barObserver = null;
  if ('IntersectionObserver' in window) {
    barObserver = new IntersectionObserver((entries) => {
      entries.forEach(entry => {
        if (!entry.isIntersecting) return;
        const el = entry.target;
        if (el.dataset.width) el.style.width = el.dataset.width;
        barObserver.unobserve(el);
      });
    }, { threshold: 0.08, rootMargin: '0px 0px -16px 0px' });
  }
  function observeBars(scope, immediate) {
    (scope || document).querySelectorAll('[data-width]').forEach(el => {
      if (immediate || !barObserver) el.style.width = el.dataset.width;
      else barObserver.observe(el);
    });
  }
  window.addEventListener('beforeprint', () => {
    document.querySelectorAll('[data-width]').forEach(el => { el.style.width = el.dataset.width; });
  });
  observeBars(document, false);

  function copyTextClip(text, btn, idleLabel) {
    const done = () => {
      btn.textContent = t('btn_copied');
      btn.classList.add('is-copied');
      setTimeout(() => { btn.textContent = idleLabel; btn.classList.remove('is-copied'); }, 1800);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(() => {
        const ta = document.createElement('textarea');
        ta.value = text; document.body.appendChild(ta); ta.select();
        try { document.execCommand('copy'); } catch (_) {}
        ta.remove(); done();
      });
    } else {
      const ta = document.createElement('textarea');
      ta.value = text; document.body.appendChild(ta); ta.select();
      try { document.execCommand('copy'); } catch (_) {}
      ta.remove(); done();
    }
  }

  // Hydrate unified SSR leaderboard directly on existing <article> DOM nodes (zero innerHTML rebuild)
  let activeGen = 'all';
  let activeSort = 'mw';

  function matchesGenFilter(p, gen) {
    if (gen === 'all') return true;
    if (gen === 'zerowine') return p.gen === 'arm64' || p.gen === 'zero_wine';
    if (gen === 'hybrid') return p.gen === 'hybrid';
    if (gen === 'd3dmetal') return p.gen === 'd3dmetal';
    if (gen === '16gb') return Boolean(p.v16);
    if (gen === 'm1m2') return Boolean(p.m12);
    return true;
  }

  function hydrateList(mountId, renumber) {
    const mount = document.getElementById(mountId);
    if (!mount) return 0;
    const cards = Array.from(mount.querySelectorAll(':scope > article.race-card'));
    const projOf = (card) => PROJECTS_BY_ID.get(card.id && card.id.startsWith('proj-') ? card.id.slice(5) : '') || {};
    const visible = [];
    cards.forEach(card => {
      const p = projOf(card);
      const match = matchesGenFilter(p, activeGen);
      card.classList.toggle('is-filtered-out', !match);
      card.hidden = !match;
      if (match) visible.push(card);
    });

    visible.sort((a, b) => {
      const pa = projOf(a), pb = projOf(b);
      if (activeSort === 'name') return String(pa.name || '').localeCompare(String(pb.name || ''));
      if (activeSort === 'fps') {
        const fa = pa.verification === 'Verified' ? Math.max(Number(pa.fps_base || 0), Number(pa.fps_high || 0)) : 0;
        const fb = pb.verification === 'Verified' ? Math.max(Number(pb.fps_base || 0), Number(pb.fps_high || 0)) : 0;
        return (fb - fa) || (Number(pb.mw_score || 0) - Number(pa.mw_score || 0));
      }
      return (Number(pb.mw_score || 0) - Number(pa.mw_score || 0))
        || (Number(pb.score || 0) - Number(pa.score || 0));
    });

    visible.forEach((card, idx) => {
      if (renumber) {
        const rk = card.querySelector('.rc-rank');
        if (rk) rk.textContent = String(idx + 1);
      }
      mount.appendChild(card);
    });

    let emptyEl = mount.querySelector(':scope > .rc-empty-msg');
    if (!visible.length && renumber) {
      if (!emptyEl) {
        emptyEl = document.createElement('div');
        emptyEl.className = 'race-card rc-empty-msg';
        emptyEl.innerHTML = `<p class="rc-summary" style="margin:0">${esc(t('no_projects'))}</p>`;
        mount.appendChild(emptyEl);
      }
      emptyEl.hidden = false;
    } else if (emptyEl) {
      emptyEl.hidden = true;
    }
    return visible.length;
  }

  function hydrateLeaderboard() {
    hydrateList('leaderboard-main', true);
    const moreN = hydrateList('more-ports-list', false);
    const archN = hydrateList('archived-ports-list', false);
    const moreSum = document.getElementById('more-ports-summary-txt');
    if (moreSum) moreSum.textContent = t('lb_more_summary').replace('{n}', String(moreN));
    const archSum = document.getElementById('archived-ports-summary-txt');
    if (archSum) archSum.textContent = t('lb_archived_summary').replace('{n}', String(archN));
  }

  const lbSection = document.getElementById('leaderboard');
  if (lbSection) {
    lbSection.addEventListener('click', (e) => {
      const bBtn = e.target.closest('.rc-badge-btn');
      if (!bBtn) return;
      const pid = bBtn.dataset.badgeId;
      if (!pid) return;
      const rootUrl = String((DATA.meta && DATA.meta.site_url) || 'https://metalwatch-vi.github.io/').replace(/\/+$/, '');
      const md = `[![MetalWatch VI](${rootUrl}/badges/mw-${pid}.svg)](${rootUrl}/#proj-${pid})`;
      copyTextClip(md, bBtn, t('btn_badge'));
    });
  }

  function setGenFilter(nextGen) {
    activeGen = nextGen || 'all';
    document.querySelectorAll('[data-gen-filter]').forEach(b => {
      const on = b.dataset.genFilter === activeGen;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', String(on));
    });
    hydrateLeaderboard();
  }
  document.querySelectorAll('[data-gen-filter]').forEach(btn => {
    btn.addEventListener('click', () => setGenFilter(btn.dataset.genFilter));
  });

  const sortSelectEl = document.getElementById('sort-select');
  if (sortSelectEl) {
    sortSelectEl.addEventListener('change', (e) => {
      activeSort = e.target.value;
      hydrateLeaderboard();
    });
  }

  function openTargetInDetails(targetId) {
    if (!targetId) return;
    if (targetId.startsWith('proj-')) {
      let el = document.getElementById(targetId);
      if (el && (el.hidden || el.classList.contains('is-filtered-out'))) {
        setGenFilter('all');
        el = document.getElementById(targetId);
      }
      if (el) {
        let cur = el.parentElement;
        while (cur && cur !== document.body) {
          if (cur.tagName === 'DETAILS') cur.open = true;
          cur = cur.parentElement;
        }
        const det = el.querySelector('details.rc-tech-details');
        if (det) det.open = true;
        el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
      return;
    }
    const el = document.getElementById(targetId);
    if (!el) return;
    let cur = el;
    while (cur && cur !== document.body) {
      if (cur.tagName === 'DETAILS') cur.open = true;
      cur = cur.parentElement;
    }
    const innerFold = el.querySelector && el.querySelector(':scope > details.sec-fold');
    if (innerFold) innerFold.open = true;
    el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function revealHashTarget() {
    const h = window.location && window.location.hash;
    if (!h || h.length < 2) return;
    openTargetInDetails(h.slice(1));
  }
  window.addEventListener('hashchange', revealHashTarget);
  document.addEventListener('click', (e) => {
    const a = e.target.closest('a[href^="#"]');
    if (!a) return;
    const href = a.getAttribute('href') || '';
    if (href.length > 1) {
      const tid = href.slice(1);
      if (tid.startsWith('proj-') || ['hardware', 'pc-ceiling', 'ps5-watch', 'scoring', 'changelog-details'].includes(tid)) {
        openTargetInDetails(tid);
      }
    }
  });
  revealHashTarget();

  // Lazy file://-safe benchmark chunk loader via dynamic <script> injection
  let testsLoading = false;
  const testsQueue = [];
  function loadFullTests(cb) {
    if (Array.isArray(window.METALWATCH_TESTS)) {
      if (cb) cb();
      return;
    }
    if (cb) testsQueue.push(cb);
    if (testsLoading) return;
    testsLoading = true;
    const moreBtn = document.getElementById('mt-more-btn');
    if (moreBtn) moreBtn.textContent = t('mt_loading');
    const pref = PAGE_LANG === 'en' ? '' : '../';
    const src = (DATA.tests_src) ? (pref + DATA.tests_src) : (pref + 'data-tests-' + PAGE_LANG + '.js');
    const sc = document.createElement('script');
    sc.src = src;
    sc.async = true;
    sc.onload = () => {
      testsLoading = false;
      while (testsQueue.length) {
        const fn = testsQueue.shift();
        try { fn(); } catch (_) {}
      }
    };
    sc.onerror = () => {
      testsLoading = false;
      testsQueue.length = 0;
    };
    document.head.appendChild(sc);
  }

  // Curated Tested-on-Mac (M1-M6) filter + sort + workload filter + top-8 collapsible preview
  let mtFamily = 'all';
  let mtRamTier = 'all';
  let mtTrack = 'all';
  let mtWorkload = 'all';
  let mtQuery = '';
  let mtSortKey = 'default';
  let mtSortDir = -1;
  let mtExpanded = false;
  const MT_PREVIEW_LIMIT = 8;

  function wlBadgeHtml(wl) {
    const code = wl || 'open';
    const keyMap = { std: 'wl_badge_std', endurance: 'wl_badge_endurance', open: 'wl_badge_open', light: 'wl_badge_light' };
    const lbl = t(keyMap[code] || 'wl_badge_open');
    return `<span class="mt-wl wl-${esc(code)}">${esc(lbl)}</span>`;
  }

  const ramBuckets = {"16": [8, 18], "24": [20, 28], "32": [30, 40], "48": [48, null]};
  function matchesRamBucket(gb, tier) {
    if (tier === 'all') return true;
    const bounds = ramBuckets[tier];
    return !!bounds && gb >= bounds[0] && (bounds[1] === null || gb <= bounds[1]);
  }

  function isRegression(run) {
    return run.is_regression === true || /regression/i.test(run.scene || '') || /regression/i.test(run.fps_label || '');
  }

  function compareRuns(a, b) {
    return Number(b.status === 'Verified') - Number(a.status === 'Verified')
      || Number(isRegression(a)) - Number(isRegression(b))
      || Number(b.fps_sort || 0) - Number(a.fps_sort || 0)
      || String(b.date || '').localeCompare(String(a.date || ''));
  }

  function compareRunsTableDefault(a, b) {
    const aVer = (a.verification || a.status) === 'Verified' ? 1 : 0;
    const bVer = (b.verification || b.status) === 'Verified' ? 1 : 0;
    return (bVer - aVer)
      || (Number(isRegression(a)) - Number(isRegression(b)))
      || String(b.tested_at || b.date || '').localeCompare(String(a.tested_at || a.date || ''))
      || (Number(b.fps_sort || 0) - Number(a.fps_sort || 0));
  }

  function matchingMacTests() {
    const pool = Array.isArray(window.METALWATCH_TESTS) ? window.METALWATCH_TESTS : [];
    return pool.filter(r => {
      const gb = Number(r.ram_gb || 0);
      return (mtFamily === 'all' || r.family === mtFamily) && matchesRamBucket(gb, mtRamTier);
    });
  }

  function renderMacTests() {
    const tbody = document.getElementById('mt-tbody');
    const moreWrap = document.getElementById('mt-more-wrap');
    const moreBtn = document.getElementById('mt-more-btn');
    if (!tbody) return;
    if (!Array.isArray(window.METALWATCH_TESTS)) {
      loadFullTests(renderMacTests);
      return;
    }
    let rows = matchingMacTests();
    if (mtTrack !== 'all') rows = rows.filter(r => mtTrack === 'fast_track' ? (r.track === 'fast_track' || r.track === 'hybrid') : r.track === mtTrack);
    if (mtWorkload !== 'all') rows = rows.filter(r => (r.wl || 'open') === mtWorkload);
    if (mtQuery) {
      rows = rows.filter(r => ((r.mac || '') + ' ' + (r.project || '') + ' ' + (r.profile || '') + ' ' + (r.res_fmt || '') + ' ' + (r.fps_label || '') + ' ' + (r.notes || '') + ' ' + (r.status || '') + ' ' + (r.source_label || '')).toLowerCase().includes(mtQuery));
    }
    if (mtSortKey !== 'default') {
      rows.sort((a, b) => (Number(a[mtSortKey] || 0) - Number(b[mtSortKey] || 0)) * mtSortDir);
    } else {
      rows.sort(compareRunsTableDefault);
    }
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;padding:22px;color:var(--text-3)">${esc(t('mt_empty'))}</td></tr>`;
      if (moreWrap) moreWrap.style.display = 'none';
      return;
    }
    const totalRows = rows.length;
    const needsCollapse = totalRows > MT_PREVIEW_LIMIT;
    const showAll = mtExpanded || Boolean(mtQuery);
    const shownRows = (needsCollapse && !showAll) ? rows.slice(0, MT_PREVIEW_LIMIT) : rows;
    const moreNoteLbl = t('mt_show_note');
    const lessNoteLbl = t('mt_hide_note');

    tbody.innerHTML = shownRows.map(r => {
      const stackPill = r.track === 'native'
        ? `<span class="pill native mt-pill">${esc(t('mt_stack_native'))}</span>`
        : (r.track === 'hybrid'
          ? `<span class="pill hybrid mt-pill">${esc(t('mt_stack_hybrid'))}</span>`
          : `<span class="pill fast mt-pill">${esc(t('mt_stack_fast'))}</span>`);
      const isVer = r.status === 'Verified';
      const statusPill = isVer
        ? `<span class="pill verified mt-pill">${esc(t('ver_verified'))}</span>`
        : `<span class="pill warn mt-pill">${esc(t('ver_self'))}</span>`;
      const wlHtml = wlBadgeHtml(r.wl);
      const resLine = r.res_fmt ? `${r.res_fmt} · ${r.profile}` : r.profile;
      return `
      <tr>
        <td class="hw-chip-name">${esc(r.mac)}</td>
        <td class="num-cell">${Number(r.ram_gb)} GB</td>
        <td class="mt-proj">${esc(r.project)}</td>
        <td>${stackPill}</td>
        <td class="mt-fps"><div>${esc(r.fps_label)}${wlHtml}</div><div class="mt-prof">${esc(resLine)}</div></td>
        <td>${statusPill}</td>
        <td class="mt-notes"><div class="mt-note-txt" role="button" tabindex="0" aria-expanded="false" title="${esc(t('mt_note_toggle'))}">${esc(r.notes)}</div><button type="button" class="mt-note-btn" aria-expanded="false" data-more="${esc(moreNoteLbl)}" data-less="${esc(lessNoteLbl)}">${esc(moreNoteLbl)}</button></td>
        <td><a class="mt-src" href="${esc(r.source_url)}" target="_blank" rel="noopener">${esc(r.source_label)} ↗</a></td>
      </tr>`;
    }).join('');

    if (moreWrap && moreBtn) {
      if (needsCollapse && !mtQuery) {
        moreWrap.style.display = 'block';
        const tmpl = mtExpanded ? t('mt_show_less') : t('mt_show_all');
        moreBtn.textContent = tmpl.replace('{n}', String(totalRows)).replace('{k}', String(MT_PREVIEW_LIMIT));
      } else {
        moreWrap.style.display = 'none';
      }
    }
  }

  const mtSearchEl = document.getElementById('mt-search');
  if (mtSearchEl) {
    mtSearchEl.addEventListener('input', () => {
      mtQuery = (mtSearchEl.value || '').trim().toLowerCase();
      loadFullTests(renderMacTests);
    });
  }

  const mtMoreBtnEl = document.getElementById('mt-more-btn');
  if (mtMoreBtnEl) {
    mtMoreBtnEl.addEventListener('click', () => {
      mtExpanded = !mtExpanded;
      loadFullTests(renderMacTests);
    });
  }

  const mcRamEl = document.getElementById('mc-ram');
  const mcHintEl = document.getElementById('mc-hint');
  const mcVerdictRowEl = document.getElementById('mc-verdict-row');
  const mcVerdictEl = document.getElementById('mc-verdict');
  const mcCopyEl = document.getElementById('mc-copy');
  const mcHubLinkEl = document.getElementById('mc-hub-link');
  const mcJumpEl = document.getElementById('mc-jump-tests');

  function syncCheckerButtons() {
    document.querySelectorAll('[data-mt-family]').forEach(b => {
      const on = b.dataset.mtFamily === mtFamily;
      b.classList.toggle('active', on);
      if (b.classList.contains('mc-pill-btn')) b.setAttribute('aria-pressed', String(on));
    });
    document.querySelectorAll('[data-mc-ram]').forEach(b => {
      const on = b.dataset.mcRam === mtRamTier;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', String(on));
    });
  }

  function highlightHeroTier(chip, ram) {
    const active = new Set();
    if (chip === 'all' && ram === 'all') {
      // no highlight on default all/all
    } else if (ram === '16' && ['all', 'm1', 'm2', 'm3', 'm4', 'm5'].includes(chip)) {
      active.add('base16');
    } else if (chip === 'm1' || chip === 'm2') {
      active.add('m12');
    } else if (['m3', 'm4', 'm5'].includes(chip)) {
      if (ram === '24') active.add('pro');
      else if (ram === '32' || ram === '48') active.add('max');
      else { active.add('pro'); active.add('max'); }
    } else if (chip === 'all') {
      if (ram === '24') active.add('pro');
      else if (ram === '32' || ram === '48') active.add('max');
    }
    document.querySelectorAll('.hero-tier-card[data-tier]').forEach(card => {
      card.classList.toggle('tier-highlight', active.has(card.dataset.tier));
    });
  }

  function updateMacChecker(pushUrl) {
    if (!mcVerdictEl) return;
    const chip = mtFamily;
    const ram = mtRamTier;
    if (mcRamEl && mcRamEl.value !== ram) mcRamEl.value = ram;
    syncCheckerButtons();
    highlightHeroTier(chip, ram);

    const key = `${chip}:${ram}`;
    const idxEntry = (DATA.checker_index && DATA.checker_index[key]) ? DATA.checker_index[key] : null;
    let cnt = 0;
    let status = 'no_evidence';
    let iq = null;
    let sb = null;
    let pk = null;
    let recs = [];

    if (idxEntry) {
      cnt = Number(idxEntry.c || 0);
      status = idxEntry.s || 'no_evidence';
      iq = Array.isArray(idxEntry.iq) ? idxEntry.iq : null;
      sb = idxEntry.sb || null;
      pk = idxEntry.pk || null;
      recs = (idxEntry.r || []).map(pid => PROJECTS_BY_ID.get(pid)).filter(Boolean);
    } else {
      const matchTests = matchingMacTests().sort(compareRuns);
      cnt = matchTests.length;
      const verified = matchTests.filter(r => r.status === 'Verified');
      const usable = verified.filter(r => !isRegression(r));
      const bestRun = usable[0] || null;
      status = (chip === 'm1' && ram === '24') ? 'm1_no_24' : (bestRun ? 'ok' : (verified.length ? 'regression_only' : 'no_evidence'));
      if (bestRun) {
        pk = { p: bestRun.project, f: Number(bestRun.fps_sort || 0), fm: bestRun.res_fmt || bestRun.profile, wl: bestRun.wl || 'open', m: bestRun.mac, r: bestRun.ram_gb, d: bestRun.date };
      }
      const eligible = new Set(DATA.eligible_projects || []);
      for (const run of usable) {
        const project = PROJECTS_BY_ID.get(run.project_id);
        if (!project || !eligible.has(project.id) || recs.includes(project)) continue;
        recs.push(project);
        if (recs.length === 2) break;
      }
    }

    if (mcJumpEl) {
      mcJumpEl.textContent = (chip === 'all' && ram === 'all')
        ? t('mc_jump_all').replace('{n}', String(cnt))
        : t('mc_jump_matching').replace('{n}', String(cnt));
    }

    if (chip === 'all' && ram === 'all') {
      if (mcHintEl) {
        mcHintEl.textContent = t('mc_default');
        mcHintEl.style.display = '';
      }
      if (mcVerdictRowEl) mcVerdictRowEl.style.display = 'none';
      mcVerdictEl.textContent = '';
    } else {
      if (mcHintEl) mcHintEl.style.display = 'none';
      if (mcVerdictRowEl) mcVerdictRowEl.style.display = 'flex';
      const bits = [];
      if (chip === 'm1' && ram === '24') bits.push(t('mc_m1_ram'));
      else if (ram !== 'all') bits.push(t('mc_v_' + ram));
      if (chip !== 'all') {
        const gk = (chip === 'm1' || chip === 'm2') ? 'mc_gpu_old' : 'mc_gpu_new';
        bits.push(t(gk).replace('{chip}', chip.toUpperCase()));
      }
      const pref = PAGE_LANG === 'en' ? '' : '../';
      const link = (path, label) =>
        `<a class="mc-rec-link" href="${localHref(pref + path)}">${esc(t(label))}</a>`;
      const links = [link('compare/', 'mc_hub_compare')];
      if (!pk) links.push(link('bench/', 'nav_bench'));
      if (ram === '16') links.push(link('16gb/', 'mc_hub_16gb'));
      if (ram === '16' || ['m1', 'm2', 'm3', 'm4', 'm5'].includes(chip)) {
        links.push(link('air-mod/', 'mc_hub_air_mod'));
      }
      const layers = [];
      if (status === 'ok' && (iq || sb || pk)) {
        if (iq) {
          const [p25, med, p75, n, w] = iq;
          const earlyTag = n < 3 ? `<span class="mc-early-pill">${esc(t('mc_early_sample'))}</span>` : '';
          const rangeStr = n < 3
            ? `${Number(med).toFixed(1)} FPS (n=${n})`
            : `${Math.round(p25)}-${Math.round(p75)} FPS · med ${Number(med).toFixed(1)} (n=${n} · ${esc(w)})`;
          layers.push(`<div class="mc-v-layer"><strong>${esc(t('mc_typical_lbl'))}:</strong> ${rangeStr}${earlyTag}</div>`);
        }
        if (sb) {
          layers.push(`<div class="mc-v-layer"><strong>${esc(t('mc_std_bench_lbl'))}:</strong> ${esc(sb.p)} · ${Number(sb.f).toFixed(1)} FPS · ${esc(sb.fm)} (${esc(sb.m)} ${Number(sb.r)} GB · ${esc(sb.d)})</div>`);
        }
        if (pk) {
          layers.push(`<div class="mc-v-layer"><strong>${esc(t('mc_clean_peak_lbl'))}:</strong> ${esc(pk.p)} · ${Number(pk.f).toFixed(1)} FPS · ${esc(pk.fm)}${wlBadgeHtml(pk.wl)} (${esc(pk.m)} ${Number(pk.r)} GB · ${esc(pk.d)})</div>`);
        }
      } else {
        layers.push(`<div class="mc-v-layer"><strong>${esc(t(status === 'regression_only' ? 'mc_regression_only' : 'mc_no_verified'))}</strong></div>`);
      }
      const recLinks = recs.map(p => `<a class="mc-rec-link" href="#proj-${esc(p.id)}">${esc(p.name)} · ${Number(p.mw_score != null ? p.mw_score : p.score).toFixed(1)} (${esc(p.mw_grade || '')})</a>`).join('');
      const recBar = recs.length ? `<div class="mc-rec-row"><span class="mc-rec-lbl">${esc(t('mc_rec_label'))}</span>${recLinks}</div>` : '';
      const warning = ram === '16' ? `<strong class="mc-warning">${esc(t('mc_air_warning'))}</strong>` : '';
      mcVerdictEl.innerHTML = `${layers.join('')}${warning}<div>${esc(bits.join(' '))}</div>${recBar}<div class="mc-rec-row">${links.join('')}</div>`;

      if (pushUrl && (status === 'no_evidence' || status === 'm1_no_24')) {
        const gChip = /^m[1-6]$/.test(chip) ? chip : '';
        const gRam = /^(16|24|32|48|all)$/.test(ram) ? ram : 'all';
        if (gChip && typeof window.mwTrack === 'function') {
          window.mwTrack('gap:' + gChip + '-' + gRam, { always: true, dedupe: true });
        }
      }
    }

    if (mcHubLinkEl) {
      const pref = PAGE_LANG === 'en' ? '' : '../';
      if (['m1', 'm2', 'm3', 'm4', 'm5', 'm6'].includes(chip)) {
        mcHubLinkEl.href = localHref(pref + chip + '/');
        mcHubLinkEl.textContent = t('mc_hub_cta').replace('{chip}', chip.toUpperCase());
        mcHubLinkEl.style.display = 'inline-flex';
      } else if (chip === 'all' && ram === '16') {
        mcHubLinkEl.href = localHref(pref + '16gb/');
        mcHubLinkEl.textContent = t('mc_hub_16gb');
        mcHubLinkEl.style.display = 'inline-flex';
      } else {
        mcHubLinkEl.style.display = 'none';
      }
    }

    if (pushUrl && window.location && /^https?:$/.test(window.location.protocol) && window.history && window.history.replaceState) {
      const qs = new URLSearchParams();
      if (chip !== 'all') qs.set('chip', chip);
      if (ram !== 'all') qs.set('ram', ram);
      const qStr = qs.toString();
      const nextUrl = window.location.pathname + (qStr ? '?' + qStr : '') + '#mac-checker';
      window.history.replaceState(null, '', nextUrl);
    }
  }

  document.querySelectorAll('[data-mt-family]').forEach(btn => {
    btn.addEventListener('click', () => {
      mtFamily = btn.dataset.mtFamily;
      updateMacChecker(true);
      loadFullTests(renderMacTests);
    });
  });

  document.querySelectorAll('[data-mc-ram]').forEach(btn => {
    btn.addEventListener('click', () => {
      mtRamTier = btn.dataset.mcRam;
      updateMacChecker(true);
      loadFullTests(renderMacTests);
    });
  });

  if (mcRamEl) {
    mcRamEl.addEventListener('change', () => {
      mtRamTier = mcRamEl.value;
      updateMacChecker(true);
      loadFullTests(renderMacTests);
    });
  }
  if (mcCopyEl) {
    mcCopyEl.addEventListener('click', () => {
      const rootUrl = String((DATA.meta && DATA.meta.site_url) || 'https://metalwatch-vi.github.io/').replace(/\/+$/, '');
      const base = PAGE_LANG === 'en' ? rootUrl + '/' : rootUrl + '/' + PAGE_LANG + '/';
      const qs = new URLSearchParams();
      if (mtFamily !== 'all') qs.set('chip', mtFamily);
      if (mtRamTier !== 'all') qs.set('ram', mtRamTier);
      const qStr = qs.toString();
      copyTextClip(base + (qStr ? '?' + qStr : '') + '#mac-checker', mcCopyEl, t('mc_copy'));
    });
  }

  // Hydrate shareable ?chip=m4&ram=16 query parameters on load
  if (typeof window !== 'undefined' && window.location && window.location.search) {
    const sp = new URLSearchParams(window.location.search);
    const qChip = String(sp.get('chip') || '').toLowerCase();
    const qRam = String(sp.get('ram') || '');
    let changed = false;
    if (['m1', 'm2', 'm3', 'm4', 'm5', 'm6'].includes(qChip)) {
      mtFamily = qChip;
      changed = true;
    }
    if (['16', '24', '32', '48'].includes(qRam)) {
      mtRamTier = qRam;
      changed = true;
    }
    if (changed) {
      mtExpanded = true;
      updateMacChecker(false);
      loadFullTests(renderMacTests);
    }
  }
  document.querySelectorAll('[data-mt-track]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-mt-track]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      mtTrack = btn.dataset.mtTrack;
      loadFullTests(renderMacTests);
    });
  });
  document.querySelectorAll('[data-mt-wl]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-mt-wl]').forEach(b => {
        b.classList.remove('active');
        b.setAttribute('aria-pressed', 'false');
      });
      btn.classList.add('active');
      btn.setAttribute('aria-pressed', 'true');
      mtWorkload = btn.dataset.mtWl || 'all';
      loadFullTests(renderMacTests);
    });
  });
  document.querySelectorAll('th[data-mt-sort]').forEach(th => {
    th.setAttribute('tabindex', '0');
    th.setAttribute('role', 'button');
    const trigger = () => {
      const key = th.dataset.mtSort;
      if (mtSortKey === key) mtSortDir *= -1;
      else { mtSortKey = key; mtSortDir = -1; }
      document.querySelectorAll('th[data-mt-sort]').forEach(h => h.removeAttribute('aria-sort'));
      th.setAttribute('aria-sort', mtSortDir === -1 ? 'descending' : 'ascending');
      loadFullTests(renderMacTests);
    };
    th.addEventListener('click', trigger);
    th.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); trigger(); } });
  });

  // Hardware table filter + sort directly on existing SSR <tr> DOM nodes
  let hwGroup = 'all';
  let hwSortKey = 'default';
  let hwSortDir = -1;

  function hydrateHardware() {
    const tbody = document.getElementById('hw-tbody');
    if (!tbody) return;
    const rows = Array.from(tbody.querySelectorAll('tr'));
    const keyMap = { tflops: 'tf', ram_gb: 'r', bw: 'bw' };
    const dsKey = keyMap[hwSortKey] || hwSortKey;
    rows.forEach((tr, i) => {
      if (tr.dataset.i == null) tr.dataset.i = String(i);
      tr.hidden = (hwGroup !== 'all' && tr.dataset.g !== hwGroup);
    });
    const sorted = rows.slice().sort((a, b) => {
      if (hwSortKey === 'default') return Number(a.dataset.i || 0) - Number(b.dataset.i || 0);
      return (Number(a.dataset[dsKey] || 0) - Number(b.dataset[dsKey] || 0)) * hwSortDir;
    });
    sorted.forEach(tr => tbody.appendChild(tr));
    observeBars(tbody, true);
  }

  document.querySelectorAll('[data-hw-filter]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-hw-filter]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      hwGroup = btn.dataset.hwFilter;
      hydrateHardware();
    });
  });
  document.querySelectorAll('th[data-sort]').forEach(th => {
    th.setAttribute('tabindex', '0');
    th.setAttribute('role', 'button');
    const trigger = () => {
      const key = th.dataset.sort;
      if (hwSortKey === key) hwSortDir *= -1;
      else { hwSortKey = key; hwSortDir = -1; }
      document.querySelectorAll('th[data-sort]').forEach(h => h.removeAttribute('aria-sort'));
      th.setAttribute('aria-sort', hwSortDir === -1 ? 'descending' : 'ascending');
      hydrateHardware();
    };
    th.addEventListener('click', trigger);
    th.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); trigger(); } });
  });

  // Cursor-following popover card & leader-pill suppression on overall progress bar pins
  const pinPopover = document.getElementById('pin-popover');
  let popCloseTimer = null;
  function clearPopTimer() {
    if (popCloseTimer) { clearTimeout(popCloseTimer); popCloseTimer = null; }
  }
  function hidePopoverNow() {
    clearPopTimer();
    document.querySelectorAll('.bar-pins.has-hover').forEach(w => w.classList.remove('has-hover'));
    if (!pinPopover) return;
    pinPopover.classList.remove('is-open', 'is-interactive');
    pinPopover.setAttribute('aria-hidden', 'true');
  }
  function scheduleHidePopover(delayMs) {
    clearPopTimer();
    popCloseTimer = setTimeout(hidePopoverNow, delayMs);
  }
  function placePopover(e, anchorEl) {
    if (!pinPopover) return;
    const rect = pinPopover.getBoundingClientRect();
    const w = rect.width || 240;
    const h = rect.height || 58;
    let cx = e && typeof e.clientX === 'number' ? e.clientX + 16 : 0;
    let cy = e && typeof e.clientY === 'number' ? e.clientY + 18 : 0;
    if (!e && anchorEl) {
      const r = anchorEl.getBoundingClientRect();
      cx = r.left + r.width / 2 - w / 2;
      cy = r.bottom + 8;
    }
    const x = Math.max(8, Math.min(cx, window.innerWidth - w - 8));
    const y = Math.max(8, Math.min(cy, window.innerHeight - h - 8));
    pinPopover.style.left = `${x}px`;
    pinPopover.style.top = `${y}px`;
  }
  if (pinPopover) {
    pinPopover.addEventListener('mouseenter', clearPopTimer);
    pinPopover.addEventListener('mouseleave', () => {
      if (pinPopover.classList.contains('is-interactive')) scheduleHidePopover(180);
    });
    pinPopover.addEventListener('click', (e) => {
      const row = e.target.closest('.pop-cluster-row');
      if (!row) return;
      const pid = row.dataset.pid;
      if (pid) openTargetInDetails('proj-' + pid);
      hidePopoverNow();
    });
  }
  document.addEventListener('click', (e) => {
    if (!pinPopover || !pinPopover.classList.contains('is-open')) return;
    if (pinPopover.contains(e.target) || e.target.closest('.pin-cluster')) return;
    hidePopoverNow();
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') hidePopoverNow();
  });

  const barViewsWrap = document.querySelector('.bar-views-wrap');
  let barMode = (barViewsWrap && barViewsWrap.getAttribute('data-active-view')) || 'zoom';
  document.querySelectorAll('.bar-mode-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      barMode = btn.dataset.barMode || 'zoom';
      if (barViewsWrap) barViewsWrap.setAttribute('data-active-view', barMode);
      document.querySelectorAll('.bar-mode-btn').forEach(b => b.classList.toggle('is-active', b === btn));
      hidePopoverNow();
    });
  });

  function resolvePinCopy(pin) {
    const pid = pin.dataset.pinId;
    if (pid) {
      const p = PROJECTS_BY_ID.get(pid);
      if (p) {
        const mwSc = Number(p.mw_score != null ? p.mw_score : p.score);
        const mwGr = p.mw_grade ? ` · ${t('mw_grade_prefix')} ${p.mw_grade}` : '';
        const peak = p.verification === 'Verified' ? Math.max(Number(p.fps_base || 0), Number(p.fps_high || 0)) : 0;
        const fpsNote = peak > 0 ? `${peak.toFixed(1)} FPS` : '';
        const trackLbl = p.is_private ? t('pop_private') : (p.track === 'native' ? t('pop_native') : t('pop_fast'));
        const parts = [trackLbl];
        if (fpsNote) parts.push(fpsNote);
        return {
          title: `${p.name} · ${mwSc.toFixed(1)}/100${mwGr}`,
          sub: parts.join(' · '),
        };
      }
    }
    return { title: pin.dataset.popTitle || '', sub: pin.dataset.popSub || '' };
  }

  function openClusterPopover(pin) {
    if (!pinPopover) return;
    clearPopTimer();
    const ids = (pin.dataset.clusterIds || '').split(',').filter(Boolean);
    const items = ids.map(id => PROJECTS_BY_ID.get(id)).filter(Boolean);
    if (!items.length) return;
    const rowsHtml = items.map(p => {
      const dotCls = p.verification === 'Verified' ? 'is-ver' : 'is-self';
      const grTxt = p.mw_grade ? ` · ${esc(p.mw_grade)}` : '';
      const sc = Number(p.mw_score != null ? p.mw_score : p.score);
      return `<a class="pop-cluster-row" href="#proj-${esc(p.id)}" data-pid="${esc(p.id)}"><span class="pop-cluster-name"><span class="pop-cluster-dot ${dotCls}"></span><span>${esc(p.name)}</span></span><span class="pop-cluster-score">${sc.toFixed(1)}${grTxt}</span></a>`;
    }).join('');
    pinPopover.innerHTML = `<div class="pop-cluster-head">${items.length} ${esc(t('bar_cluster_projects') || 'projects')}</div><div class="pop-cluster-list">${rowsHtml}</div>`;
    pinPopover.classList.add('is-open', 'is-interactive');
    pinPopover.setAttribute('aria-hidden', 'false');
    placePopover(null, pin);
  }

  document.querySelectorAll('.bar-pin').forEach(pin => {
    const isCluster = pin.dataset.pinKind === 'cluster';
    pin.addEventListener('click', (e) => {
      if (isCluster) {
        e.preventDefault();
        openClusterPopover(pin);
        return;
      }
      const pid = pin.dataset.pinId;
      if (!pid) return;
      openTargetInDetails('proj-' + pid);
    });
    const isTouchOnly = () => Boolean(window.matchMedia && window.matchMedia('(hover: none)').matches);
    const showPop = (e) => {
      const wrap = pin.closest('.bar-pins'); if (wrap) wrap.classList.add('has-hover');
      if (isCluster) { openClusterPopover(pin); return; }
      clearPopTimer();
      if (!pinPopover) return;
      pinPopover.classList.remove('is-interactive');
      const copy = resolvePinCopy(pin);
      pinPopover.innerHTML = `<div class="pin-pop-title">${esc(copy.title)}</div><div class="pin-pop-sub">${esc(copy.sub)}</div>`;
      pinPopover.classList.add('is-open');
      pinPopover.setAttribute('aria-hidden', 'false');
      if (e && typeof e.clientX === 'number') placePopover(e, pin);
      else placePopover(null, pin);
    };
    const hidePop = () => {
      if (isCluster) { scheduleHidePopover(180); return; }
      hidePopoverNow();
    };
    pin.addEventListener('mouseenter', (e) => { if (!isTouchOnly()) showPop(e); });
    pin.addEventListener('mousemove', (e) => { if (!isTouchOnly() && !isCluster) placePopover(e, pin); });
    pin.addEventListener('mouseleave', hidePop);
    pin.addEventListener('focus', () => { if (!isTouchOnly()) showPop(null); });
    pin.addEventListener('blur', () => { if (!isCluster) hidePopoverNow(); });
  });

  // Language switcher menu (pre-rendered real <a> links for 5 static localized routes)
  const langBtn = document.getElementById('lang-btn');
  const langMenu = document.getElementById('lang-menu');
  function closeLangMenu() {
    if (!langMenu || !langBtn) return;
    langMenu.classList.remove('is-open');
    langMenu.setAttribute('aria-hidden', 'true');
    langBtn.setAttribute('aria-expanded', 'false');
  }
  if (langBtn && langMenu) {
    langBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      const willOpen = !langMenu.classList.contains('is-open');
      langMenu.classList.toggle('is-open', willOpen);
      langMenu.setAttribute('aria-hidden', String(!willOpen));
      langBtn.setAttribute('aria-expanded', String(willOpen));
    });
    langMenu.addEventListener('click', (e) => {
      const opt = e.target.closest('[data-lang]');
      if (!opt) return;
      try { localStorage.setItem('mw-lang', opt.dataset.lang); } catch (_) {}
      closeLangMenu();
    });
    document.addEventListener('click', (e) => {
      if (!e.target.closest('.lang-wrap')) closeLangMenu();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') closeLangMenu();
    });
  }
})();
"""

def build_sparkline_svg(history):
    """Render a clean SVG sparkline with reference gridlines, endpoint dots, and day labels."""
    w, h = 1040, 96
    pad_x, pad_top, pad_bot = 16, 12, 22
    plot_h = h - pad_top - pad_bot
    n = max(2, len(history))

    def y_of(pct):
        return pad_top + plot_h * (1.0 - max(0.0, min(100.0, pct)) / 100.0)

    def pts(key):
        out = []
        for i, item in enumerate(history):
            x = pad_x + (w - 2 * pad_x) * (i / (n - 1))
            out.append((x, y_of(item[key])))
        return out

    fp = pts("fast")
    np = pts("native")
    base_y = pad_top + plot_h
    fast_line = " ".join(f"{x:.1f},{y:.1f}" for x, y in fp)
    fast_area = f"{fp[0][0]:.1f},{base_y:.1f} " + fast_line + f" {fp[-1][0]:.1f},{base_y:.1f}"
    nat_line = " ".join(f"{x:.1f},{y:.1f}" for x, y in np)

    grid_svg = "".join(
        f'<line x1="{pad_x}" y1="{y_of(lvl):.1f}" x2="{w - pad_x}" y2="{y_of(lvl):.1f}" '
        f'stroke="rgba(165,165,188,0.12)" stroke-width="1" stroke-dasharray="3 4"/>'
        for lvl in (25, 50, 75)
    )
    if (len(history) > 6):
        label_indices = [0]
        seen_days = {str(history[0]["day"]).strip()}
        end_x = fp[-1][0]
        end_day = str(history[-1]["day"]).strip()
        min_gap_x = 135.0
        target_mid = 4
        span_x = max(1.0, end_x - fp[0][0])
        desired_xs = [fp[0][0] + span_x * (k / (target_mid + 1)) for k in range(1, target_mid + 1)]
        last_x = fp[0][0]
        for target_x in desired_xs:
            best_i = None
            best_dist = 1e9
            for i in range(1, n - 1):
                day_str = str(history[i]["day"]).strip()
                if "AM" in day_str or "16h" in day_str or day_str in seen_days or day_str == end_day:
                    continue
                x = fp[i][0]
                if x - last_x < min_gap_x or end_x - x < min_gap_x:
                    continue
                dist = abs(x - target_x)
                if dist < best_dist:
                    best_dist = dist
                    best_i = i
            if best_i is not None:
                label_indices.append(best_i)
                seen_days.add(str(history[best_i]["day"]).strip())
                last_x = fp[best_i][0]
        label_indices.append(n - 1)
    else:
        label_indices = list(range(n))
    labels_svg = "".join(
        f'<text x="{fp[i][0]:.1f}" y="{h - 4}" '
        f'text-anchor="{"start" if i == 0 else ("end" if i == n - 1 else "middle")}" '
        f'fill="rgba(165,165,188,0.65)" font-family="JetBrains Mono, monospace" font-size="10">'
        f'{html.escape(str(history[i]["day"]))}</text>'
        for i in label_indices
    )
    fx_end, fy_end = fp[-1]
    nx_end, ny_end = np[-1]
    return f"""
    <svg class="spark-svg" viewBox="0 0 {w} {h}">
      <defs>
        <linearGradient id="spGrad" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0%" stop-color="#8b5cf6"/>
          <stop offset="55%" stop-color="#ec4899"/>
          <stop offset="100%" stop-color="#fb923c"/>
        </linearGradient>
        <linearGradient id="spFill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#ec4899" stop-opacity="0.18"/>
          <stop offset="100%" stop-color="#ec4899" stop-opacity="0"/>
        </linearGradient>
      </defs>
      {grid_svg}
      <polygon points="{fast_area}" fill="url(#spFill)"/>
      <polyline points="{fast_line}" fill="none" stroke="url(#spGrad)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
      <polyline points="{nat_line}" fill="none" stroke="#ec4899" stroke-width="1.8" stroke-dasharray="5 5" stroke-linecap="round"/>
      <circle cx="{fx_end:.1f}" cy="{fy_end:.1f}" r="7" fill="#fb923c" fill-opacity="0.22"/>
      <circle cx="{fx_end:.1f}" cy="{fy_end:.1f}" r="3.6" fill="#fb923c"/>
      <circle cx="{nx_end:.1f}" cy="{ny_end:.1f}" r="3.2" fill="#ec4899"/>
      {labels_svg}
    </svg>"""


def cluster_track_pins(raw_pins, leader_id, max_span=6.5):
    """Group tightly packed non-leader Mac pins into clickable +N cluster pills at their true centroid."""
    pc_pins = [p for p in raw_pins if p.get("pin_kind") == "pc"]
    leader_pins = [p for p in raw_pins if p.get("pin_kind") != "pc" and p.get("pin_id") == leader_id]
    others = sorted(
        [p for p in raw_pins if p.get("pin_kind") != "pc" and p.get("pin_id") != leader_id],
        key=lambda p: p["true_pct"],
    )
    grouped = []
    bucket = []
    for p in others:
        if not bucket or (p["true_pct"] - bucket[0]["true_pct"]) <= max_span:
            bucket.append(p)
        else:
            grouped.append(bucket)
            bucket = [p]
    if bucket:
        grouped.append(bucket)

    mac_pins = list(leader_pins)
    for b in grouped:
        if len(b) == 1:
            mac_pins.append(b[0])
        else:
            items_sorted = sorted(b, key=lambda x: x["score"], reverse=True)
            avg_true = sum(x["true_pct"] for x in b) / len(b)
            mac_pins.append(
                {
                    "true_pct": avg_true,
                    "href": "#",
                    "cls": "bar-pin pin-cluster",
                    "accent": b[-1]["accent"],
                    "tip": "",
                    "sub": "",
                    "initials": "",
                    "owner": "",
                    "use_github_avatar": False,
                    "local_avatar": "",
                    "is_private": False,
                    "pin_kind": "cluster",
                    "pin_id": "",
                    "count": len(b),
                    "items": items_sorted,
                }
            )
    return mac_pins, pc_pins


def short_pin_tip(name, score):
    """Format a concise leader pill label (<= 26 chars) while full title stays in popover."""
    clean = str(name or "").split(" (", 1)[0].strip()
    if len(clean) > 18:
        clean = clean[:17].rstrip() + "…"
    return f"{clean} · {score:.1f}"


def separate_pin_positions(pins, min_gap=3.1, min_x=2.0, max_x=98.0):
    """
    Symmetrically relax overlapping floating avatar pins left and right around cluster centers.
    Why: One-way left-to-right pushing shoved 55-64% clusters out to 90%+ on the right.
    Splitting into 2 track bars (Native Metal + Fast Track) and relaxing symmetrically keeps
    every pin within a few percent of its true_pct anchor with near-vertical connector lines.
    """
    if not pins:
        return []
    ordered = sorted(pins, key=lambda p: p["true_pct"])
    xs = [max(min_x, min(max_x, float(p["true_pct"]))) for p in ordered]
    for _ in range(45):
        moved = False
        for i in range(len(xs) - 1):
            overlap = min_gap - (xs[i + 1] - xs[i])
            if overlap > 1e-4:
                shift = 0.5 * overlap
                xs[i] -= shift
                xs[i + 1] += shift
                moved = True
        if xs[0] < min_x:
            xs[0] = min_x
        for i in range(1, len(xs)):
            if xs[i] - xs[i - 1] < min_gap:
                xs[i] = xs[i - 1] + min_gap
        if xs[-1] > max_x:
            xs[-1] = max_x
            for i in range(len(xs) - 2, -1, -1):
                if xs[i + 1] - xs[i] < min_gap:
                    xs[i] = xs[i + 1] - min_gap
        if not moved:
            break
    for i in range(len(xs)):
        xs[i] = max(min_x, min(max_x, xs[i]))
    for p, disp in zip(ordered, xs):
        p["display_pct"] = disp
    return ordered


NV_METAL_EMBLEM_SVG = (
    '<span class="av-emblem" aria-hidden="true">'
    '<svg viewBox="0 0 46 46" fill="none">'
    '<polygon points="23,4 40,14 23,24 6,14" fill="rgba(255,255,255,0.14)" stroke="rgba(255,255,255,0.34)" stroke-width="1"/>'
    '<polygon points="6,14 23,24 23,42 6,32" fill="rgba(10,10,16,0.28)" stroke="rgba(255,255,255,0.20)" stroke-width="1"/>'
    '<polygon points="40,14 40,32 23,42 23,24" fill="rgba(255,255,255,0.06)" stroke="rgba(255,255,255,0.22)" stroke-width="1"/>'
    '<text x="23" y="28.5" text-anchor="middle" fill="#ffffff" font-family="JetBrains Mono, monospace" font-size="14.5" font-weight="800" letter-spacing="-0.5">NV</text>'
    '</svg></span>'
)


def github_owner(repo, is_private=False, use_github_avatar=True):
    """Return GitHub owner login for public 'owner/repo' slugs unless disabled via use_github_avatar=False."""
    if is_private or use_github_avatar is False or not isinstance(repo, str):
        return ""
    s = repo.strip()
    if "/" in s and " " not in s and "·" not in s:
        return s.split("/", 1)[0]
    return ""


def avatar_img_html(initials, owner, use_github_avatar=True, local_avatar="", asset_prefix=""):
    """Render monogram fallback, local project icon, custom vector emblem (when disabled), or GitHub avatar img."""
    loc = str(local_avatar or "").strip()
    if loc:
        src = loc if re.match(r"^(?:https?:|data:|/)", loc) else f"{asset_prefix}{loc}"
        img = (
            f'<img class="av-img" src="{html.escape(src)}" '
            f'width="48" height="48" decoding="async" alt="" loading="lazy" onerror="this.remove()">'
        )
        return f'<span class="av-txt">{html.escape(initials)}</span>{img}'
    if use_github_avatar is False and initials == "NV":
        return NV_METAL_EMBLEM_SVG
    img = (
        f'<img class="av-img" src="https://github.com/{html.escape(owner)}.png?size=96" '
        f'width="48" height="48" decoding="async" alt="" loading="lazy" onerror="this.remove()">'
        if owner else ""
    )
    return f'<span class="av-txt">{html.escape(initials)}</span>{img}'


LOCK_BADGE_SVG = (
    '<span class="pin-lock" aria-hidden="true">'
    '<svg width="9" height="9" viewBox="0 0 12 12" fill="none">'
    '<rect x="2.2" y="5.2" width="7.6" height="5.3" rx="1.2" stroke="currentColor" stroke-width="1.3"/>'
    '<path d="M3.8 5.2V3.8a2.2 2.2 0 1 1 4.4 0v1.4" stroke="currentColor" stroke-width="1.3"/>'
    '</svg></span>'
)


LANG_LABELS = {
    "en": "English",
    "es": "Español",
    "fr": "Français",
    "de": "Deutsch",
    "pt": "Português",
}
OG_LOCALES = {
    "en": "en_US",
    "es": "es_ES",
    "fr": "fr_FR",
    "de": "de_DE",
    "pt": "pt_BR",
}


def read_jpeg_size(path, fallback=(2400, 1491)):
    """Pure-stdlib JPEG SOF dimension parser for accurate og:image metadata and zero CLS."""
    try:
        with open(path, "rb") as f:
            if f.read(2) != b"\xff\xd8":
                return fallback
            while True:
                b = f.read(1)
                if not b:
                    break
                while b != b"\xff":
                    b = f.read(1)
                    if not b:
                        return fallback
                while b == b"\xff":
                    b = f.read(1)
                    if not b:
                        return fallback
                marker = b[0]
                if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                    continue
                seg_len = struct.unpack(">H", f.read(2))[0]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    _prec, h, w = struct.unpack(">BHH", f.read(5))
                    if w > 0 and h > 0:
                        return (w, h)
                    return fallback
                f.seek(seg_len - 2, os.SEEK_CUR)
    except OSError:
        return fallback
    return fallback


def lang_canonical_url(site_root, lang):
    return f"{site_root}/" if lang == "en" else f"{site_root}/{lang}/"


def lang_relative_href(current_lang, target_lang):
    if current_lang == "en":
        return "./" if target_lang == "en" else f"{target_lang}/"
    if target_lang == "en":
        return "../"
    return "./" if target_lang == current_lang else f"../{target_lang}/"


def slice_i18n_for_lang(i18n_payload, lang, keys=None):
    """Slim embedded window.METALWATCH_DATA.i18n to only the active route's language (and optional UI key subset)."""
    ui_all = i18n_payload.get("ui") or {}
    merged_ui = dict(ui_all.get("en") or {})
    if lang != "en":
        for k, v in (ui_all.get(lang) or {}).items():
            if isinstance(v, str) and v.strip():
                merged_ui[k] = v
    if keys is not None:
        merged_ui = {k: merged_ui[k] for k in keys if k in merged_ui}
    return {"ui": {lang: merged_ui}}


def make_translators(i18n_payload, lang):
    ui_all = i18n_payload.get("ui") or {}
    en_ui = ui_all.get("en") or {}
    lang_ui = ui_all.get(lang) or {}
    by_en = {}
    for entry in (i18n_payload.get("content") or {}).values():
        en_s = str(entry.get("en", "")).strip()
        if en_s:
            by_en[en_s] = entry

    def t_py(key):
        val = lang_ui.get(key)
        if isinstance(val, str) and val != "":
            return val
        return str(en_ui.get(key, key))

    def tr_py(en_text):
        if en_text is None:
            return ""
        s = str(en_text).strip()
        if not s or lang == "en":
            return str(en_text)
        entry = by_en.get(s)
        return str(entry.get(lang) or en_text) if entry else str(en_text)

    def ver_key_py(ver):
        v = str(ver or "").lower()
        if "verified" in v:
            return "ver_verified"
        if "provisional" in v:
            return "ver_provisional"
        if "self" in v:
            return "ver_self"
        if "documented" in v:
            return "ver_documented"
        if "groundwork" in v:
            return "ver_groundwork"
        return ""

    def tr_hw_py(val):
        s = str(val or "").strip()
        mapping = {
            "Yes": "yes",
            "No": "no",
            "Yes (Gen 3)": "yes_gen3",
            "Yes + PSSR": "yes_pssr",
            "Enhanced": "enhanced",
            "Geometry Eng.": "geom_eng",
        }
        return t_py(mapping[s]) if s in mapping else s

    return t_py, tr_py, ver_key_py, tr_hw_py


def render_inline_bold(text):
    out = html.escape(str(text or ""))
    out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)
    return re.sub(r"`([^`]+)`", r'<code class="inline-code">\1</code>', out)


def _mw_grade_tone(grade):
    g = str(grade or "D")
    if g.startswith(("S", "A")):
        return "grade-a"
    if g.startswith("B"):
        return "grade-b"
    if g.startswith("C"):
        return "grade-c"
    return "grade-d"


def _act_badge_cls(act_key):
    if act_key == "act_very_active":
        return "act-very-active"
    if act_key == "act_active":
        return "act-active"
    if act_key == "act_quiet":
        return "act-quiet"
    return ""


def _compute_ui_base16_fps(project_id, mac_tests):
    """Dedicated clean M1-M5 Base/16G UI metric (never includes M6; prefers exact 16 GB >=720p)."""
    stock = [
        r for r in (mac_tests or [])
        if r.get("project_id") == project_id
        and not is_regression(r)
        and (r.get("verification") or r.get("status")) == "Verified"
        and not _is_non_stock_run(r)
        and _chip_family_bucket(r) in ("m1", "m2", "m3", "m4", "m5")
        and _is_base_air_run(r)
        and (_parse_gpu_cores(r) is None or _parse_gpu_cores(r) <= 12)
        and _test_native_fps(r) > 0.0
        and (_is_standard_bench_run(r) or not (0.0 < _parse_run_minutes_v21(r) < 3.0))
    ]
    if not stock:
        return 0.0

    def _is_sub720_ui(run):
        if _is_sub_720p_run(run):
            return True
        h_in = _v22_internal_height(run)
        return h_in is not None and h_in < 700

    t1_16g_720p = [r for r in stock if int(r.get("ram_gb") or 0) == 16 and not _is_sub720_ui(r)]
    t2_base_720p = [r for r in stock if not _is_sub720_ui(r)]
    pool = t1_16g_720p or t2_base_720p or stock
    return round(max((_test_native_fps(r) for r in pool), default=0.0), 1)


def _enrich_project_for_ui(p, mac_tests, as_of_day, t_py, tr_py=None, meta=None):
    mw, mw_prev = resolve_active_mw_scores(p, mac_tests, meta=meta, as_of_day=as_of_day)
    mw_v22 = (
        compute_mw_score_v22_beta(p, mac_tests, as_of_day=as_of_day)
        if str((meta or {}).get("mw_score_beta") or "").strip().lower() == "v22"
        else None
    )
    is_ver = p.get("verification") == "Verified"
    base_fps = _compute_ui_base16_fps(p.get("id"), mac_tests) if is_ver else 0.0
    high_fps = float(mw.get("fps_high") or 0.0)
    base_lbl = f"{base_fps:.1f} FPS" if (is_ver and base_fps > 0.0) else (t_py("spec_untested") if is_ver else t_py("spec_unverified"))
    high_lbl = f"{high_fps:.1f} FPS" if (is_ver and high_fps > 0.0) else t_py("spec_unverified")
    peak_fps = max(float(mw.get("fps_base") or 0.0), high_fps) if is_ver else 0.0
    _tr = tr_py or (lambda s: s)
    return {
        "mw": mw,
        "mw_preview": mw_prev,
        "mw_v22": mw_v22,
        "base_fps": base_fps,
        "base_fps_label": base_lbl,
        "high_fps_label": high_lbl,
        "peak_fps": round(peak_fps, 1),
        "ram_floor": project_ram_floor(p, t_py=t_py),
        "climb_tips": compute_mw_climb_tips(p, mw_prev or mw, t_py),
        "works_compact": compact_works_highlights(p.get("works") or [], _tr, limit=3, max_chars=125, newest_first=True),
        "active_blockers": top_active_blockers(p, limit=2),
    }


def _localized_parity_text(p, score, is_arch, t_py, tr_py):
    sc = p.get("scoring") or {}
    pw_lbl = t_py("pw_parity_lbl")
    if sc.get("playable"):
        pw_bd = score_breakdown(p)
        fps_v = float(sc.get("fps_avg") or 0)
        is_sr_cap = (not is_arch) and str(p.get("verification") or "") == "Self-reported"
        if is_sr_cap:
            perf_part = t_py("pw_unver_fps")
        else:
            perf_part = f"{pw_bd['perf']:.2f} {t_py('pw_perf_lbl')} ({fps_v:g}/30 FPS)"
        return (
            f"{pw_lbl}: {pw_bd['total']:.1f}% (50.0 {t_py('pw_base_lbl')} + "
            f"{pw_bd['story']:.2f} {t_py('pw_story_lbl')} + {pw_bd['rendering']:.2f} {t_py('pw_render_lbl')} + "
            f"{perf_part} + {pw_bd['stability']:.2f} {t_py('pw_stab_lbl')})"
        )
    return f"{pw_lbl}: {score:.1f}% ({tr_py(p['milestone'])})"


def count_folded_active_7d(projects, mac_tests, as_of_day, meta=None):
    """Count non-archived ports inside the collapsed fold updated within 7 days."""
    total = 0
    for tr_key, cap in (("fast_track", 5), ("native", 3)):
        active_items = [p for p in (projects or []) if p.get("track") == tr_key and not p.get("archived")]
        mw_map = {p["id"]: resolve_active_mw_scores(p, mac_tests or [], meta=meta, as_of_day=as_of_day)[0] for p in active_items}
        active_items.sort(key=lambda x: (-mw_map[x["id"]]["score"], -float(x["score"]), x["id"]))
        for p in active_items[cap:]:
            act_k, _ = compute_activity_status(p, as_of_day)
            if act_k in ("act_very_active", "act_active"):
                total += 1
    return total


RE_LEGACY_PW_PCT = re.compile(
    r"(?:\b(?:PortWatch|PW)\s*\d+(?:\.\d+)?%|\b\d{2}\.\d%\s*(?:Verified|Self-reported|Pure ARM64|24 GB|16 GB|score|pick))",
    re.I,
)


def _assert_seo_bounds(title, desc, label, allow_engineering_pct=False):
    """Enforce strict SERP title (<=60c), meta description (<=155c), clean-room, and zero legacy % bounds."""
    t_plain = html.unescape(str(title or "")).strip()
    d_plain = html.unescape(str(desc or "")).strip()
    if not (1 <= len(t_plain) <= 60):
        raise ValueError(f"SEO title out of bounds (<=60c) on {label}: {len(t_plain)}c -> {t_plain!r}")
    if not (1 <= len(d_plain) <= 155):
        raise ValueError(f"SEO description out of bounds (<=155c) on {label}: {len(d_plain)}c -> {d_plain!r}")
    for field_name, val in (("title", t_plain), ("description", d_plain)):
        if "\u2014" in val:
            raise ValueError(f"SEO {field_name} contains U+2014 on {label}: {val!r}")
        if RE_FORBIDDEN_BRAND.search(val):
            raise ValueError(f"SEO {field_name} contains forbidden brand on {label}: {val!r}")
        if RE_FORBIDDEN_DISTRIBUTION.search(val):
            raise ValueError(f"SEO {field_name} contains forbidden distribution link on {label}: {val!r}")
        if RE_LEGACY_PW_PCT.search(val) or (not allow_engineering_pct and "%" in val):
            raise ValueError(f"SEO {field_name} contains legacy '%' on {label}: {val!r}")


def _top_kpi_port_ids(projects, mac_tests, as_of_day=None, limit=12, meta=None):
    active = [p for p in (projects or []) if p and not p.get("archived")]
    scored = sorted(
        active,
        key=lambda p: (
            -resolve_active_mw_scores(p, mac_tests or [], meta=meta, as_of_day=as_of_day)[0]["score"],
            -float(p.get("score") or 0.0),
            str(p.get("id") or ""),
        ),
    )
    return {p["id"] for p in scored[:limit]}


def _kpi_port_slug(project_id, top_ids=None):
    pid = str(project_id or "").strip().lower()
    if top_ids is not None and project_id not in top_ids:
        return "other"
    slug = re.sub(r"[^a-z0-9-]+", "-", pid).strip("-")
    return slug or "other"


def _extract_port_ver(project, fallback="main"):
    stats = str((project or {}).get("stats_line") or "")
    m = re.search(r"\bv\d+(?:\.\d+)*\b", stats)
    return m.group(0) if m else fallback


def _pos_finite(val):
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if (math.isfinite(f) and f > 0.0) else None


def compute_16gb_peaks(mac_tests):
    """Return (latest_16, best_16_med, best_16_avg) over strict verified non-regression 16 GB native runs."""
    strict_16 = [
        r for r in (mac_tests or [])
        if isinstance(r, dict)
        and int(r.get("ram_gb") or 0) == 16
        and (r.get("verification") or r.get("status")) == "Verified"
        and not is_regression(r)
        and r.get("frame_generation") in ("off", "on_excluded")
    ]
    latest_16 = max(
        strict_16,
        key=lambda r: (
            str(r.get("tested_at") or r.get("date") or ""),
            1 if r.get("frame_generation") == "off" else 0,
            float(_pos_finite(r.get("fps_median")) or _pos_finite(r.get("fps_avg")) or 0.0),
            str(r.get("id") or ""),
        ),
        default=None,
    )
    best_16_med = max(
        (r for r in strict_16 if _pos_finite(r.get("fps_median")) is not None),
        key=lambda r: (
            float(r["fps_median"]),
            1 if r.get("frame_generation") == "off" else 0,
            str(r.get("tested_at") or r.get("date") or ""),
            str(r.get("id") or ""),
        ),
        default=None,
    )
    best_16_avg = max(
        (r for r in strict_16 if _pos_finite(r.get("fps_avg")) is not None),
        key=lambda r: (
            float(r["fps_avg"]),
            1 if r.get("frame_generation") == "off" else 0,
            str(r.get("tested_at") or r.get("date") or ""),
            str(r.get("id") or ""),
        ),
        default=None,
    )
    return latest_16, best_16_med, best_16_avg


def _genetics_pill_html(project, is_arch, t_py):
    if is_arch:
        return f'<span class="pill archived">{html.escape(t_py("pill_archived"))}</span>'
    gen = _project_genetics(project)
    if gen == "arm64":
        return f'<span class="pill arm64">{html.escape(t_py("gen_arm64"))}</span>'
    if gen == "zero_wine":
        return f'<span class="pill native">{html.escape(t_py("gen_zero_wine"))}</span>'
    if gen == "hybrid":
        return f'<span class="pill hybrid">{html.escape(t_py("gen_hybrid"))}</span>'
    return f'<span class="pill fast">{html.escape(t_py("gen_d3dmetal"))}</span>'


def _project_verified_flags(mac_tests):
    """Return (verified_16gb_pids, verified_m1m2_pids) from clean verified non-regression runs."""
    v16, m12 = set(), set()
    for r in mac_tests or []:
        if (r.get("verification") or r.get("status")) != "Verified" or is_regression(r):
            continue
        pid = r.get("project_id")
        if not pid:
            continue
        ram = int(r.get("ram_gb") or 0)
        fam = str(r.get("family") or "").lower()
        if 1 <= ram <= 16 and not _is_non_stock_run(r):
            v16.add(pid)
        if fam in ("m1", "m2"):
            m12.add(pid)
    return v16, m12


def _render_project_card_item(p, idx, ui_info, is_compact, bucket, v16_set, m12_set, top_kpi_ids, t_py, tr_py, ver_key_py, asset_prefix, lang):
    mw = ui_info["mw"]
    bd = mw["breakdown"]
    is_arch = bool(p.get("archived"))
    is_priv = bool(p.get("is_private"))
    is_unver = p.get("verification") != "Verified"
    gen = _project_genetics(p)
    v16_flag = "1" if p["id"] in v16_set else "0"
    m12_flag = "1" if p["id"] in m12_set else "0"
    arch_cls = " is-archived" if is_arch else ""
    compact_cls = " is-compact" if is_compact else ""
    card_cls = f"race-card{compact_cls}{arch_cls}"
    data_attrs = (
        f' data-gen="{html.escape(gen)}" data-v16="{v16_flag}" '
        f'data-m12="{m12_flag}" data-bucket="{html.escape(bucket)}"'
    )

    ver_cls = "verified" if p.get("verification") == "Verified" else "warn"
    vk = ver_key_py(p.get("verification"))
    ver_label = t_py(vk) if vk else str(p.get("verification", ""))
    stack_pill = _genetics_pill_html(p, is_arch, t_py)

    hub = PORT_HUB_BY_PID.get(p["id"])
    hub_btn = (
        f'<a class="rc-btn" href="{asset_prefix}ports/{hub}/">{html.escape(t_py("btn_deep_hub"))}</a>'
        if hub else ""
    )
    mirror_btn = (
        f'<a class="rc-btn" href="{html.escape(p["mirror_url"])}" target="_blank" rel="noopener">{html.escape(t_py("pill_mirror"))}</a>'
        if p.get("mirror_url") else ""
    )
    p_url_low = str(p.get("url") or "").lower()
    ext_label = (
        t_py("btn_thread")
        if is_priv
        else (
            repo_host_label(p.get("url"))
            if ("codeberg.org" in p_url_low or "git.gtahub.st" in p_url_low)
            else t_py("btn_github")
        )
    )

    act_key = mw["activity_key"]
    act_cls = _act_badge_cls(act_key)
    grade_tone = _mw_grade_tone(mw["grade"])
    details_lbl = t_py("card_tech_details_v21")

    def _clip(txt, lim):
        s = re.sub(r"\s+", " ", str(txt or "")).strip()
        if len(s) <= lim:
            return s
        cut = s[:lim].rsplit(" ", 1)[0].rstrip(" ,;:-")
        return (cut or s[:lim]) + "..."

    short_txt = tr_py(p.get("summary_short") or p["summary"])
    stats_txt = _clip(p.get("stats_line") or p["repo"], 115)
    rev_date = p.get("reviewed_date") or "2026-12-21"
    hist_href = f"{asset_prefix}ports/{hub}/" if hub else p["url"]
    hist_attrs = "" if hub else ' target="_blank" rel="noopener"'
    kpi_slug = _kpi_port_slug(p["id"], top_kpi_ids)

    mw_v22 = ui_info.get("mw_v22")
    v22_pill_html = ""
    v22_drawer_html = ""
    if mw_v22 and mw_v22.get("playable") and not is_arch:
        cov22 = mw_v22["coverage"]
        bd22 = mw_v22["breakdown"]
        ax22 = mw_v22["axes"]
        hints22 = mw_v22.get("readiness_hints") or []
        v22_tip = t_py("v22_pill_tip").replace("{cov}", f"{cov22['tier']} ({cov22['label']})")
        v22_pill_html = (
            f'<span class="mw-v22b" title="{html.escape(v22_tip)}">'
            f'{mw_v22["score"]:.1f} {html.escape(mw_v22["grade"])} · v2.2</span>'
        )
        hints_html = (
            f'<br><b>{html.escape(t_py("v22_ready_lbl"))}:</b> {html.escape(" · ".join(hints22))}'
            if hints22 else ""
        )
        v22_drawer_html = (
            f'<div class="rc-v22-box">'
            f'<b>{html.escape(t_py("v22_drawer_head"))}: {mw_v22["score"]:.1f} {html.escape(mw_v22["grade"])}</b> · '
            f'P1 {bd22["perf"]:.1f} · P2 {bd22["visuals"]:.1f} · P3 {bd22["stability"]:.1f} · '
            f'P4 {bd22["breadth"]:.1f} · P5 {bd22["arch"]:.1f} · P6 {bd22["accessibility"]:.1f}<br>'
            f'<b>{html.escape(t_py("v22_cov_lbl"))}:</b> {html.escape(cov22["tier"])} ({html.escape(cov22["label"])}) · '
            f'<b>Air/16G:</b> {html.escape(ax22["air_16gb"])} · '
            f'<b>FG/ANE:</b> {html.escape(ax22["fg_ane_pacing"])} · '
            f'<b>Post-Rosetta:</b> {html.escape(ax22["post_rosetta"])}'
            f'{hints_html}'
            f'</div>'
        )

    if is_compact:
        sec_actions = f'<div class="rc-v2-actions">{hub_btn}{mirror_btn}</div>' if (hub_btn or mirror_btn) else ""
        sec_act_html = ""
        sec_climb_html = ""
        if not is_arch:
            sec_act_txt = t_py(act_key)
            upd_iso = str(p.get("updated_at") or p.get("reviewed_date") or "")[:10]
            if act_key in ("act_very_active", "act_active") and re.fullmatch(r"\d{4}-\d{2}-\d{2}", upd_iso):
                upd_dt = date.fromisoformat(upd_iso)
                sec_act_txt = f"{sec_act_txt} · {format_short_date(upd_dt, lang)}"
            sec_act_html = f'<span class="act-badge {act_cls}"><i></i>{html.escape(sec_act_txt)}</span>'
            if ui_info["climb_tips"]:
                top_tip = ui_info["climb_tips"][0]
                sec_climb_html = (
                    f'<div class="rc-compact-climb"><strong>{html.escape(t_py("next_to_climb"))}:</strong> '
                    f'{html.escape(top_tip)}</div>'
                )
        return (
            f'<article class="{card_cls}" id="proj-{html.escape(p["id"])}"{data_attrs}>'
            f'<div class="rc-v2-top">'
            f'<div class="rc-v2-left"><span class="rc-rank">{idx + 1}</span>'
            f'<h3 class="rc-name"><a href="{html.escape(p["url"])}" target="_blank" rel="noopener" data-mw-kpi="out:{kpi_slug}">{html.escape(p["name"])} ↗</a></h3></div>'
            f'<div class="rc-v2-right">'
            f'<div class="rc-score-col">'
            f'<div class="mw-score-badge"><span class="mw-score-num rc-mw-score">{mw["score"]:.1f}</span>'
            f'<span class="mw-grade-pill {grade_tone}">{html.escape(mw["grade"])}</span></div>'
            f'{v22_pill_html}'
            f'</div>'
            f'{sec_act_html}</div></div>'
            f'<div class="rc-v2-meta"><div class="pill-row"><span class="pill {ver_cls}">{html.escape(ver_label)}</span>{stack_pill}</div>'
            f'<span class="rc-spec-strip">{html.escape(t_py("spec_min_ram"))}: <strong>{html.escape(ui_info["ram_floor"])}</strong></span></div>'
            f'<p class="rc-short">{html.escape(short_txt)}</p>'
            f'{sec_climb_html}'
            f'{sec_actions}</article>'
        )

    en_note_html = (
        f'<div class="rc-drawer-lang-note">{html.escape(t_py("drawer_en_note"))}</div>'
        if lang != "en" else ""
    )
    fps60_title = html.escape(t_py("fps60_title"))
    use_gh_av = p.get("use_github_avatar", True) is not False
    owner = github_owner(p.get("repo"), is_priv, use_gh_av)
    pillar_specs = [
        (t_py("mw_p1_short"), float(bd["perf"]), 24),
        (t_py("mw_p2_short"), float(bd["visuals"]), 14),
        (t_py("mw_p3_short"), float(bd["stability"]), 12),
        (t_py("mw_p4_short"), float(bd["breadth"]), 10),
        (t_py("mw_p5_short"), float(bd["arch"]), 6),
        (t_py("mw_p6_short"), float(bd["accessibility"]), 4),
    ]
    mw_bars = []
    for p_lbl, p_val, p_max in pillar_specs:
        p_pct = _clamp((p_val / float(p_max)) * 100.0, 0.0, 100.0)
        mw_bars.append(
            f'<div class="rc-mw-pill">'
            f'<div class="rc-mw-pill-top"><span>{html.escape(p_lbl)}</span><strong>{p_val:.1f}/{p_max}</strong></div>'
            f'<i class="rc-mw-bar" style="--w:{p_pct:.0f}%"></i>'
            f'</div>'
        )
    pen_val = float(bd.get("penalty") or 0.0)
    if pen_val < 0.0:
        pen_pct = _clamp((abs(pen_val) / 4.0) * 100.0, 0.0, 100.0)
        mw_bars.append(
            f'<div class="rc-mw-pill is-pen">'
            f'<div class="rc-mw-pill-top"><span>{html.escape(t_py("mw_penalty_lbl"))}</span><strong>{pen_val:.1f}</strong></div>'
            f'<i class="rc-mw-bar is-pen" style="--w:{pen_pct:.0f}%"></i>'
            f'</div>'
        )
    block_a_html = (
        f'<div class="rc-drawer-sec">'
        f'<div class="rc-drawer-head">{html.escape(t_py("drawer_breakdown_head"))}</div>'
        f'<div class="rc-mw-grid">{"".join(mw_bars)}</div>'
        f'</div>'
    )

    headroom = round(max(0.0, 100.0 - float(mw["score"])), 1)
    climb_tips = ui_info["climb_tips"]
    if climb_tips:
        climb_li = "".join(f'<li>{html.escape(tip)}</li>' for tip in climb_tips)
        climb_head = t_py("drawer_climb_head").replace("{pts}", f"{headroom:.1f}")
        block_b_html = (
            f'<div class="rc-climb-box">'
            f'<div class="rc-climb-head">{html.escape(climb_head)}</div>'
            f'<ul class="rc-climb-list">{climb_li}</ul>'
            f'</div>'
        )
    else:
        block_b_html = ""

    works_compact = ui_info["works_compact"]
    if works_compact:
        works_ul_html = '<ul class="wb-list works">' + "".join(
            f"<li>{html.escape(_clip(w, 135))}</li>" for w in works_compact
        ) + "</ul>"
    else:
        works_ul_html = f'<p class="rc-summary" style="margin:0;font-size:.8rem">{html.escape(tr_py(p["milestone"]))}</p>'

    act_blockers = ui_info["active_blockers"]
    if act_blockers:
        b_items = []
        for blk in act_blockers:
            sev_raw = str(blk.get("severity") or "")
            is_maj = sev_raw in ("major_regression", "disqualifying")
            sev_txt = t_py(f"sev_{sev_raw}") if sev_raw in ("major_regression", "disqualifying") else sev_raw.replace("_", " ")
            sev_badge = f'<span class="rc-blocker-sev">{html.escape(sev_txt)}</span>' if is_maj else ""
            src_url = blk.get("source_url") or ""
            src_lbl = blk.get("source_label") or ""
            link_html = (
                f'<a class="rc-blocker-link" href="{html.escape(src_url)}" target="_blank" rel="noopener">{html.escape(src_lbl)} ↗</a>'
                if (src_url and src_lbl) else ""
            )
            li_cls = "rc-blocker-item sev-major" if is_maj else "rc-blocker-item"
            b_items.append(f'<li class="{li_cls}">{sev_badge}{html.escape(_clip(blk["summary"], 135))}{link_html}</li>')
        blockers_ul_html = f'<ul class="rc-blocker-list">{"".join(b_items)}</ul>'
    elif p.get("blocking"):
        b_fallback = compact_works_highlights(p.get("blocking") or [], tr_py, limit=3, max_chars=170, newest_first=False)
        blockers_ul_html = '<ul class="wb-list blocking">' + "".join(
            f"<li>{html.escape(b)}</li>" for b in b_fallback
        ) + "</ul>"
    else:
        blockers_ul_html = f'<p class="rc-summary" style="margin:0;font-size:0.8rem">{html.escape(t_py("drawer_no_blockers"))}</p>'

    peak_fps = float(ui_info["peak_fps"])
    fps_pct = _clamp((peak_fps / 60.0) * 100.0, 0.0, 100.0)
    fps_fill_cls = "fps60-fill is-unver" if is_unver else "fps60-fill"
    fps_lbl_txt = t_py("spec_unverified") if is_unver else f"{peak_fps:.0f}/60"

    return (
        f'<article class="{card_cls}" id="proj-{html.escape(p["id"])}"{data_attrs}>'
        f'<div class="rc-v2-top">'
        f'<div class="rc-v2-left">'
        f'<div class="rc-rank">{idx + 1}</div>'
        f'<div class="rc-avatar" style="--accent:{html.escape(p["accent"])}">{avatar_img_html(p["initials"], owner, use_gh_av, local_avatar=p.get("local_avatar") or "", asset_prefix=asset_prefix)}</div>'
        f'<div style="min-width:0"><h3 class="rc-name">{html.escape(p["name"])}</h3>'
        f'<a class="rc-repo" href="{html.escape(p["url"])}" target="_blank" rel="noopener" data-mw-kpi="out:{kpi_slug}">{html.escape(p["repo"])}</a></div>'
        f'</div>'
        f'<div class="rc-v2-right">'
        f'<div class="rc-score-col">'
        f'<div class="mw-score-badge">'
        f'<span class="mw-score-num rc-mw-score">{mw["score"]:.1f}</span>'
        f'<span class="mw-grade-pill {grade_tone}">{html.escape(t_py("mw_grade_prefix"))} {html.escape(mw["grade"])}</span>'
        f'</div>{v22_pill_html}</div>'
        f'<span class="act-badge {act_cls}"><i></i>{html.escape(t_py(act_key))}</span>'
        f'</div></div>'
        f'<div class="rc-v2-meta">'
        f'<div class="pill-row"><span class="pill {ver_cls}">{html.escape(ver_label)}</span>{stack_pill}</div>'
        f'<div class="rc-spec-strip">'
        f'<span class="rc-spec-item">{html.escape(t_py("spec_base_16g"))}: <strong>{html.escape(ui_info["base_fps_label"])}</strong></span>'
        f'<span class="rc-spec-item">{html.escape(t_py("spec_pro_max"))}: <strong>{html.escape(ui_info["high_fps_label"])}</strong></span>'
        f'<span class="rc-spec-item">{html.escape(t_py("spec_min_ram"))}: <strong>{html.escape(ui_info["ram_floor"])}</strong></span>'
        f'</div>'
        f'<div class="fps60-wrap" title="{fps60_title}">'
        f'<div class="fps60-track"><div class="{fps_fill_cls}" style="width:{fps_pct:.1f}%"></div><span class="fps60-tick30" aria-hidden="true"></span></div>'
        f'<span class="fps60-lbl">{html.escape(fps_lbl_txt)}</span>'
        f'</div></div>'
        f'<p class="rc-short">{html.escape(short_txt)}</p>'
        f'<div class="rc-v2-actions">'
        f'{hub_btn}{mirror_btn}'
        f'<a class="rc-btn" href="{html.escape(p["url"])}" target="_blank" rel="noopener" data-mw-kpi="out:{kpi_slug}">{html.escape(ext_label)}</a>'
        f'<button class="rc-btn rc-badge-btn" type="button" data-badge-id="{html.escape(p["id"])}" data-mw-kpi="badge:{kpi_slug}">{html.escape(t_py("btn_badge"))}</button>'
        f'</div>'
        f'<details class="rc-tech-details" name="port-card">'
        f'<summary class="rc-tech-summary"><span>{html.escape(details_lbl)}</span><span class="rc-tech-chev" aria-hidden="true">+</span></summary>'
        f'<div class="rc-tech-body">'
        f'{block_a_html}{v22_drawer_html}{block_b_html}'
        f'<div class="rc-status-grid">'
        f'<div class="rc-drawer-sec"><div class="rc-drawer-head">{html.escape(t_py("drawer_highlights_head"))}</div>{works_ul_html}</div>'
        f'<div class="rc-drawer-sec"><div class="rc-drawer-head">{html.escape(t_py("drawer_blockers_head"))}</div>{blockers_ul_html}</div>'
        f'</div>'
        f'{en_note_html}'
        f'<div class="rc-drawer-foot">'
        f'<span>{html.escape(stats_txt)} · {html.escape(t_py("reviewed"))} {html.escape(rev_date)}</span>'
        f'<a class="rc-btn" href="{html.escape(hist_href)}"{hist_attrs}>{html.escape(t_py("drawer_full_history"))}</a>'
        f'</div></div></details></article>'
    )


def render_unified_leaderboard_html(projects, t_py, tr_py, ver_key_py, asset_prefix="", mac_tests=None, as_of_day=None, lang="en", meta=None):
    """Render organic unified leaderboard: Main (Active Verified <=21d), Level 1 fold, nested Level 2 archived fold."""
    enriched = {p["id"]: _enrich_project_for_ui(p, mac_tests or [], as_of_day, t_py, tr_py=tr_py, meta=meta) for p in projects}
    top_kpi_ids = _top_kpi_port_ids(projects, mac_tests or [], as_of_day=as_of_day, limit=12, meta=meta)
    v16_set, m12_set = _project_verified_flags(mac_tests)

    buckets = {"main": [], "more": [], "archived": []}
    for p in projects:
        bk = _project_organic_bucket(p, as_of_day)
        buckets[bk].append(p)
    for bk in buckets:
        buckets[bk].sort(key=lambda x: (-enriched[x["id"]]["mw"]["score"], -float(x["score"]), x["id"]))

    main_html = "".join(
        _render_project_card_item(p, i, enriched[p["id"]], False, "main", v16_set, m12_set, top_kpi_ids, t_py, tr_py, ver_key_py, asset_prefix, lang)
        for i, p in enumerate(buckets["main"])
    )
    more_html = "".join(
        _render_project_card_item(p, i, enriched[p["id"]], True, "more", v16_set, m12_set, top_kpi_ids, t_py, tr_py, ver_key_py, asset_prefix, lang)
        for i, p in enumerate(buckets["more"])
    )
    arch_html = "".join(
        _render_project_card_item(p, i, enriched[p["id"]], True, "archived", v16_set, m12_set, top_kpi_ids, t_py, tr_py, ver_key_py, asset_prefix, lang)
        for i, p in enumerate(buckets["archived"])
    )
    return {
        "main_html": main_html,
        "more_html": more_html,
        "archived_html": arch_html,
        "main_ports": buckets["main"],
        "more_ports": buckets["more"],
        "archived_ports": buckets["archived"],
    }


def render_cards_html(projects, track, t_py, tr_py, ver_key_py, asset_prefix="", mac_tests=None, as_of_day=None, lang="en", meta=None):
    """Compatibility helper rendering cards for a single track."""
    sub = [p for p in projects if p.get("track") == track]
    res = render_unified_leaderboard_html(sub, t_py, tr_py, ver_key_py, asset_prefix, mac_tests=mac_tests, as_of_day=as_of_day, lang=lang, meta=meta)
    return res["main_html"] + res["more_html"] + res["archived_html"]


def render_mac_tests_html(mac_tests, t_py, tr_py, preview_limit=8):
    if not mac_tests:
        return f'<tr><td colspan="8" style="text-align:center;padding:22px;color:var(--text-3)">{html.escape(t_py("mt_empty"))}</td></tr>', False, ""
    ordered = sort_mac_tests_default(mac_tests)
    more_lbl = t_py("mt_show_note")
    less_lbl = t_py("mt_hide_note")
    wl_key_map = {
        "std": "wl_badge_std",
        "endurance": "wl_badge_endurance",
        "open": "wl_badge_open",
        "light": "wl_badge_light",
    }
    rows = []
    for r in ordered[:preview_limit]:
        if r["track"] == "native":
            stack_pill = f'<span class="pill native mt-pill">{html.escape(t_py("mt_stack_native"))}</span>'
        elif r["track"] == "hybrid":
            stack_pill = f'<span class="pill hybrid mt-pill">{html.escape(t_py("mt_stack_hybrid"))}</span>'
        else:
            stack_pill = f'<span class="pill fast mt-pill">{html.escape(t_py("mt_stack_fast"))}</span>'
        status_pill = (
            f'<span class="pill verified mt-pill">{html.escape(t_py("ver_verified"))}</span>'
            if r.get("status") == "Verified"
            else f'<span class="pill warn mt-pill">{html.escape(t_py("ver_self"))}</span>'
        )
        wl_code = _workload_short_code(_classify_workload(r))
        wl_lbl = t_py(wl_key_map.get(wl_code, "wl_badge_open"))
        wl_badge = f'<span class="mt-wl wl-{wl_code}">{html.escape(wl_lbl)}</span>'
        res_fmt = _format_res_upscaler(r)
        prof_line = f"{res_fmt} · {r['profile']}" if res_fmt else r["profile"]
        rows.append(
            f'<tr>'
            f'<td class="hw-chip-name">{html.escape(r["mac"])}</td>'
            f'<td class="num-cell">{int(r["ram_gb"])} GB</td>'
            f'<td class="mt-proj">{html.escape(r["project"])}</td>'
            f'<td>{stack_pill}</td>'
            f'<td class="mt-fps"><div>{html.escape(tr_py(r["fps_label"]))}{wl_badge}</div><div class="mt-prof">{html.escape(prof_line)}</div></td>'
            f'<td>{status_pill}</td>'
            f'<td class="mt-notes"><div class="mt-note-txt" role="button" tabindex="0" aria-expanded="false" title="{html.escape(t_py("mt_note_toggle"))}">{html.escape(tr_py(r["notes"]))}</div>'
            f'<button type="button" class="mt-note-btn" aria-expanded="false" data-more="{html.escape(more_lbl)}" data-less="{html.escape(less_lbl)}">{html.escape(more_lbl)}</button></td>'
            f'<td><a class="mt-src" href="{html.escape(r["source_url"])}" target="_blank" rel="noopener">{html.escape(r["source_label"])} ↗</a></td>'
            f'</tr>'
        )
    needs_more = len(ordered) > preview_limit
    btn_txt = t_py("mt_show_all").replace("{n}", str(len(ordered))).replace("{k}", str(preview_limit)) if needs_more else ""
    return "".join(rows), needs_more, btn_txt


def render_hardware_html(hardware, tr_py, tr_hw_py):
    max_tflops = 33.2
    max_bw = 1200.0
    rows = []
    for idx, r in enumerate(hardware):
        tf_pct = min(100.0, (float(r["tflops"]) / max_tflops) * 100.0)
        bw_pct = min(100.0, (float(r["bw"]) / max_bw) * 100.0)
        row_cls = ' class="console-row"' if r.get("group") == "console" else ""
        rows.append(
            f'<tr{row_cls} data-g="{html.escape(str(r.get("group") or ""))}" '
            f'data-tf="{float(r["tflops"]):.1f}" data-r="{float(r.get("ram_gb") or 0):.0f}" data-bw="{float(r["bw"]):.0f}">'
            f'<td class="hw-chip-name">{html.escape(r["name"])}</td>'
            f'<td>{html.escape(r["cpu"])} / {html.escape(r["gpu"])}</td>'
            f'<td class="num-cell">{float(r["tflops"]):.1f} TF<div class="inline-bar"><div class="inline-bar-fill" style="width:{tf_pct:.0f}%"></div></div></td>'
            f'<td>{html.escape(r["ram_note"])}</td>'
            f'<td class="num-cell">{r["bw"]} GB/s<div class="inline-bar"><div class="inline-bar-fill" style="width:{bw_pct:.0f}%"></div></div></td>'
            f'<td>{html.escape(tr_hw_py(r["hw_rt"]))} / {html.escape(tr_hw_py(r["mesh"]))}</td>'
            f'<td class="num-cell">{html.escape(r["simd"])}</td>'
            f'<td>{html.escape(tr_py(r["verdict"]))}</td>'
            f'</tr>'
        )
    return "".join(rows)


def render_faq_html(t_py):
    items = []
    for i in range(1, 8):
        q = t_py(f"faq_q{i}")
        a = t_py(f"faq_a{i}")
        items.append(
            f'<details class="faq-item">'
            f'<summary class="faq-summary"><h3 class="faq-q">{html.escape(q)}</h3><span class="faq-chev" aria-hidden="true">+</span></summary>'
            f'<div class="faq-a"><p>{html.escape(a)}</p></div>'
            f'</details>'
        )
    return (
        f'<section class="section-block" id="faq">'
        f'<div class="sec-head"><div>'
        f'<div class="micro-kicker">{html.escape(t_py("faq_kicker"))}</div>'
        f'<h2 class="sec-title">{html.escape(t_py("faq_title"))}</h2>'
        f'<p class="sec-sub">{html.escape(t_py("faq_sub"))}</p>'
        f'</div></div>'
        f'<div class="faq-list">{"".join(items)}</div>'
        f'</section>'
    )


def _org_entity(site_root):
    return {
        "@type": "Organization",
        "@id": f"{site_root}/#organization",
        "name": "MetalWatch VI",
        "alternateName": "MetalWatch-VI",
        "url": f"{site_root}/",
        "logo": {
            "@type": "ImageObject",
            "url": f"{site_root}/assets/favicon-192.png",
            "width": 192,
            "height": 192,
        },
    }


def _primary_image_obj(site_root, img_size, caption):
    return {
        "@type": "ImageObject",
        "@id": f"{site_root}/#primaryimage",
        "url": f"{site_root}/assets/miami-night.jpg",
        "contentUrl": f"{site_root}/assets/miami-night.jpg",
        "width": img_size[0],
        "height": img_size[1],
        "caption": caption,
    }


def _website_entity(site_root, desc=None, include_langs=False):
    node = {
        "@type": "WebSite",
        "@id": f"{site_root}/#website",
        "url": f"{site_root}/",
        "name": "MetalWatch VI",
        "alternateName": ["MetalWatch-VI", "MetalWatch"],
        "publisher": _org_entity(site_root),
    }
    if include_langs:
        node["inLanguage"] = list(SUPPORTED_LANGS)
    if desc:
        node["description"] = desc
    return node


def build_jsonld(meta, projects, mac_tests, lang, site_root, canonical_url, page_title, page_desc, t_py, tr_py, img_size=(2400, 1491)):
    org_entity = _org_entity(site_root)
    primary_img = _primary_image_obj(site_root, img_size, t_py("og_image_alt"))
    as_of_day = str(meta.get("last_updated_utc") or "")[:10]
    ranked = sorted(
        (p for p in projects if not p.get("archived")),
        key=lambda x: (-resolve_active_mw_scores(x, mac_tests, meta=meta, as_of_day=as_of_day)[0]["score"], -float(x["score"]), x["id"]),
    )[:10]
    item_list_elements = [
        {
            "@type": "ListItem",
            "position": pos,
            "name": p["name"],
            "url": f"{canonical_url}#proj-{p['id']}",
        }
        for pos, p in enumerate(ranked, start=1)
    ]

    def _short_ans(txt, max_c=220):
        s = str(txt or "").strip()
        if len(s) <= max_c:
            return s
        cut = s[:max_c]
        sp = cut.rfind(". ")
        return (cut[:sp + 1]) if sp > 80 else (cut.rsplit(" ", 1)[0].rstrip(".,; ") + "...")

    faq_entities = [
        {
            "@type": "Question",
            "name": t_py(f"faq_q{i}"),
            "acceptedAnswer": {"@type": "Answer", "text": _short_ans(t_py(f"faq_a{i}"))},
        }
        for i in range(1, 8)
    ]
    date_pub = meta.get("date_published_utc") or meta.get("dump_released_utc") or meta["last_updated_utc"]
    graph_nodes = []
    if lang == "en":
        graph_nodes.append(_website_entity(site_root, desc=page_desc, include_langs=True))
    graph_nodes.extend([
        {
            "@type": "WebPage",
            "@id": f"{canonical_url}#webpage",
            "url": canonical_url,
            "name": page_title,
            "description": page_desc,
            "inLanguage": lang,
            "isPartOf": {"@id": f"{site_root}/#website"},
            "primaryImageOfPage": primary_img,
            "thumbnailUrl": f"{site_root}/assets/miami-night.jpg",
            "datePublished": date_pub,
            "dateModified": meta["last_updated_utc"],
            "isAccessibleForFree": True,
        },
        {
            "@type": "ItemList",
            "@id": f"{canonical_url}#projects",
            "name": f"MetalWatch VI: {t_py('lb_title')}",
            "numberOfItems": len(projects),
            "itemListElement": item_list_elements,
        },
        {
            "@type": "Dataset",
            "@id": f"{canonical_url}#mac-tests-dataset",
            "name": f"MetalWatch VI - {t_py('mt_title')}",
            "description": t_py("mt_sub"),
            "url": f"{canonical_url}#mac-tests",
            "inLanguage": lang,
            "datePublished": date_pub,
            "dateModified": meta["last_updated_utc"],
            "isAccessibleForFree": True,
            "creator": org_entity,
        },
        {
            "@type": "FAQPage",
            "@id": f"{canonical_url}#faq-schema",
            "inLanguage": lang,
            "mainEntity": faq_entities,
        },
    ])
    graph = {"@context": "https://schema.org", "@graph": graph_nodes}
    return json.dumps(graph, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def build_analytics_tag(meta):
    wid = str((meta or {}).get("umami_website_id") or "").strip()
    if not wid:
        return ""
    src = str((meta or {}).get("umami_script_url") or "https://cloud.umami.is/script.js").strip()
    domains = str((meta or {}).get("umami_domains") or "").strip()
    try:
        raw_rate = float((meta or {}).get("umami_sample_rate", 1.0))
        sample_rate = _clamp(raw_rate, 0.0, 1.0) if math.isfinite(raw_rate) else 1.0
    except (TypeError, ValueError):
        sample_rate = 1.0
    cfg_wid = json.dumps(wid)
    cfg_src = json.dumps(src)
    cfg_dom = json.dumps(domains)
    ctrl_js = (
        "(function(){"
        f"var PV_SAMPLE={sample_rate:.4g},WID={cfg_wid},SRC={cfg_src},DOMAINS={cfg_dom};"
        "var ALLOW=/^(out:[a-z0-9-]+|gap:m[1-6]-(16|24|32|48|all)|launcher-out:[a-z0-9-]+|badge:[a-z0-9-]+|mc-hub-cta|submit-benchmark|bench-analyze|bench-submit|pb-raw)$/;"
        "var AI={'chatgpt.com':1,'gemini.google.com':1,'perplexity.ai':1,'www.perplexity.ai':1,'copilot.microsoft.com':1,'claude.ai':1};"
        "var isProd=false;"
        "try{var l=window.location||{};var ds=DOMAINS?DOMAINS.split(',').map(function(d){return d.trim().toLowerCase();}):[];"
        "isProd=l.protocol==='https:'&&(!ds.length||ds.indexOf(String(l.hostname||'').toLowerCase())!==-1);}catch(_){}"
        "var mem={};"
        "function sGet(k){try{return window.sessionStorage?window.sessionStorage.getItem(k):mem[k];}catch(_){return mem[k];}}"
        "function sSet(k,v){mem[k]=v;try{if(window.sessionStorage)window.sessionStorage.setItem(k,v);}catch(_){}}"
        "function sampled(){if(PV_SAMPLE>=1)return true;if(PV_SAMPLE<=0)return false;"
        "var v=sGet('mw_um_s_v1');if(v==='1')return true;if(v==='0')return false;"
        "var p=Math.random()<PV_SAMPLE?'1':'0';sSet('mw_um_s_v1',p);return p==='1';}"
        "function parseRef(){var raw=(document&&document.referrer)||'';if(!raw)return{ref:'',ai:false};"
        "try{var u=new URL(raw);var h=String(u.hostname||'').toLowerCase();"
        "var c=(u.protocol==='http:'||u.protocol==='https:')?(u.origin+u.pathname):'';"
        "return{ref:c,ai:Boolean(AI[h])};}catch(_){return{ref:'',ai:false};}}"
        "var q=[];"
        "function flush(){if(!isProd||!window.umami||typeof window.umami.track!=='function')return;"
        "while(q.length){var it=q.shift();try{if(it.t==='pv')window.umami.track(it.fn);else window.umami.track(it.n);}catch(_){}}}"
        "function sendPv(){if(!isProd)return;"
        "var path=String((window.location&&window.location.pathname)||'/');"
        "var pk='mw_um_p_:'+path;if(sGet(pk)==='1')return;"
        "var r=parseRef();if(!(sampled()||r.ai))return;sSet(pk,'1');"
        "var fn=function(props){var out={};if(props&&typeof props==='object'){for(var k in props){if(Object.prototype.hasOwnProperty.call(props,k))out[k]=props[k];}}out.url=path;out.referrer=r.ref;return out;};"
        "if(window.umami&&typeof window.umami.track==='function'){try{window.umami.track(fn);}catch(_){}}"
        "else if(q.length<16){q.push({t:'pv',fn:fn});}}"
        "window.mwTrack=function(name,opts){if(!isProd)return false;"
        "var n=String(name||'').trim();if(!ALLOW.test(n))return false;"
        "var o=(opts&&typeof opts==='object')?opts:{};"
        "if(!o.always&&!sampled())return false;"
        "if(o.dedupe){var dk='mw_um_e_:'+n;if(sGet(dk)==='1')return false;sSet(dk,'1');}"
        "if(window.umami&&typeof window.umami.track==='function'){try{window.umami.track(n);}catch(_){}}"
        "else if(q.length<16){q.push({t:'ev',n:n});}return true;};"
        "if(document&&typeof document.addEventListener==='function'){"
        "document.addEventListener('click',function(e){"
        "var t=e&&e.target&&e.target.closest?e.target.closest('[data-mw-kpi]'):null;"
        "if(!t||t.getAttribute('aria-disabled')==='true')return;"
        "var kpi=t.getAttribute('data-mw-kpi')||'';var ded=t.getAttribute('data-mw-dedupe')==='1';"
        "window.mwTrack(kpi,{always:true,dedupe:ded});});}"
        "if(isProd){"
        "if(document&&document.head&&typeof document.createElement==='function'&&(!document.querySelector||!document.querySelector('script[data-website-id=\"'+WID+'\"]'))){"
        "var s=document.createElement('script');s.defer=true;s.src=SRC;"
        "s.setAttribute('data-website-id',WID);if(DOMAINS)s.setAttribute('data-domains',DOMAINS);"
        "s.setAttribute('data-exclude-hash','true');s.setAttribute('data-exclude-search','true');s.setAttribute('data-auto-track','false');"
        "s.onload=flush;document.head.appendChild(s);}"
        "if(window&&typeof window.addEventListener==='function'){window.addEventListener('load',function(){sendPv();flush();});}"
        "}})();"
    )
    return f"\n  <script>{ctrl_js}</script>"


def localize_payload_data(projects, pc_refs, ps5_tools, changelog, hardware, mac_tests, lang, tr_py, as_of_day=None, t_py=None, meta=None):
    """Build slim initial home payload structures and full localized lazy benchmark chunk."""
    # Mark regressions before translating display fields, preserving exact mac_tests order.
    marked_tests = [dict(m, is_regression=True) if is_regression(m) else dict(m) for m in (mac_tests or [])]
    v16_set, m12_set = _project_verified_flags(marked_tests)
    projects_slim = []
    for p in projects:
        mw, _ = resolve_active_mw_scores(p, marked_tests, meta=meta, as_of_day=as_of_day)
        item = {
            "id": p["id"],
            "name": p["name"],
            "track": p["track"],
            "gen": _project_genetics(p),
            "is_private": bool(p.get("is_private")),
            "score": float(p["score"]),
            "mw_score": mw["score"],
            "mw_grade": mw["grade"],
            "verification": p.get("verification") or "",
            "fps_base": mw["fps_base"],
            "fps_high": mw["fps_high"],
        }
        if p["id"] in v16_set:
            item["v16"] = 1
        if p["id"] in m12_set:
            item["m12"] = 1
        projects_slim.append(item)

    full_tests_chunk = []
    for m in marked_tests:
        row = {
            "id": m["id"],
            "project_id": m.get("project_id"),
            "family": m.get("family"),
            "mac": m.get("mac") or "",
            "ram_gb": m.get("ram_gb"),
            "project": m.get("project") or "",
            "track": m.get("track") or "",
            "profile": m.get("profile") or "",
            "res_fmt": _format_res_upscaler(m),
            "wl": _workload_short_code(_classify_workload(m)),
            "fps_label": tr_py(m.get("fps_label") or "") if lang != "en" else (m.get("fps_label") or ""),
            "fps_avg": m.get("fps_avg"),
            "fps_median": m.get("fps_median"),
            "fps_sort": m.get("fps_sort"),
            "frame_generation": m.get("frame_generation"),
            "status": m.get("status") or "",
            "verification": m.get("verification") or m.get("status") or "",
            "date": m.get("date") or "",
            "tested_at": m.get("tested_at") or m.get("date") or "",
            "notes": tr_py(m.get("notes") or "") if lang != "en" else (m.get("notes") or ""),
            "source_label": m.get("source_label") or "",
            "source_url": m.get("source_url") or "",
        }
        if m.get("is_regression") is True:
            row["is_regression"] = True
        full_tests_chunk.append(row)

    return projects_slim, full_tests_chunk


def build_html(meta, projects, pc_refs, ps5_tools, changelog, history, hardware, mac_tests, i18n_payload, lang="en", img_size=(2400, 1491), hero_bg_file="assets/miami-night.jpg", css_ver="", playbook=None, ecosystem=None):
    t_py, tr_py, ver_key_py, tr_hw_py = make_translators(i18n_payload, lang)
    site_root = meta["site_url"].rstrip("/")
    canonical_url = lang_canonical_url(site_root, lang)
    asset_prefix = "" if lang == "en" else "../"
    updated = datetime.fromisoformat(meta["last_updated_utc"].replace("Z", "+00:00"))
    released = datetime.fromisoformat(meta["dump_released_utc"].replace("Z", "+00:00"))
    days, remainder = divmod(max(0, int((updated - released).total_seconds())), 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, seconds = divmod(remainder, 60)
    img_w, img_h = img_size
    css_v = css_ver or text_hash(STYLE_CSS.replace("__HERO_BG_FILE__", hero_bg_file))[:8]
    gsc = str(meta.get("google_site_verification") or "").strip()
    gsc_tag = f'\n  <meta name="google-site-verification" content="{html.escape(gsc)}">' if gsc else ""
    analytics_tag = build_analytics_tag(meta)

    native_projs = [p for p in projects if p["track"] == "native"]
    fast_projs = [p for p in projects if p["track"] == "fast_track"]
    native_bar_projs = [p for p in native_projs if not p.get("archived")]
    fast_bar_projs = [p for p in fast_projs if not p.get("archived")]
    native_best = max(native_bar_projs or native_projs, key=lambda x: x["score"])
    fast_best = max(fast_bar_projs or fast_projs, key=lambda x: x["score"])
    overall = fast_best if fast_best["score"] >= native_best["score"] else native_best
    pc_top = max(pc_refs, key=lambda x: x["score"])
    booting = sum(1 for p in projects if p["score"] >= 20)
    pb_ver = (playbook or {}).get("meta", {}).get("version", "v3.2")
    pb_schema = (playbook or {}).get("schema_version", "2.1")
    guides_n = len((playbook or {}).get("guides") or [])
    pb = playbook or {}
    pb_teaser_desc = t_py("pb_teaser_desc").format(
        guides=guides_n, catalogs=len(PLAYBOOK_CATALOGS), patterns=len(pb.get("patterns", [])),
        traps=len(pb.get("traps", [])), errata=len(pb.get("compiler_errata", [])),
        dead=len(pb.get("dead_ends", [])), hypotheses=len(pb.get("hypotheses", [])),
    )

    active_count = sum(1 for p in projects if not p.get("archived"))
    seo_fmt = dict(
        total=len(projects),
        active_count=active_count,
        native_count=len(native_projs),
        fast_count=len(fast_projs),
        top_score=f"{overall['score']:.1f}",
        tests_count=len(mac_tests),
    )
    page_title = t_py("seo_title_tpl").format(**seo_fmt)
    page_desc = t_py("seo_desc_tpl").format(**seo_fmt)
    _assert_seo_bounds(page_title, page_desc, f"home/{lang}")

    hreflang_tags = "\n  ".join(
        [
            f'<link rel="alternate" hreflang="{lc}" href="{html.escape(lang_canonical_url(site_root, lc))}">'
            for lc in SUPPORTED_LANGS
        ]
        + [f'<link rel="alternate" hreflang="x-default" href="{html.escape(site_root + "/")}">']
    )
    og_alt_locales = "\n  ".join(
        f'<meta property="og:locale:alternate" content="{OG_LOCALES[lc]}">'
        for lc in SUPPORTED_LANGS
        if lc != lang
    )

    as_of_day = str(meta.get("last_updated_utc") or "")[:10]
    progress_pulse = compute_progress_pulse(meta, projects, mac_tests)
    mw_by_pid = {p["id"]: resolve_active_mw_scores(p, mac_tests, meta=meta, as_of_day=as_of_day)[0] for p in projects}
    fast_mw_best = max(fast_bar_projs or fast_projs, key=lambda x: (mw_by_pid[x["id"]]["score"], float(x["score"])))
    native_mw_best = max(native_bar_projs or native_projs, key=lambda x: (mw_by_pid[x["id"]]["score"], float(x["score"])))
    fast_mw_res = mw_by_pid[fast_mw_best["id"]]
    native_mw_res = mw_by_pid[native_mw_best["id"]]

    def render_track_pins(track_projects, leader_id, include_pc=False, min_score=0.0, max_score=100.0, use_clusters=True, include_avatars=True):
        raw_pins = []
        span = max(1.0, max_score - min_score)
        for p in track_projects:
            mw_p = mw_by_pid[p["id"]]
            sc = float(mw_p["score"])
            gr = str(mw_p["grade"])
            if not (min_score <= sc <= max_score):
                continue
            true_pct = max(0.0, min(100.0, ((sc - min_score) / span) * 100.0))
            peak_p = max(float(mw_p.get("fps_base") or 0.0), float(mw_p.get("fps_high") or 0.0))
            track_lbl = t_py("pop_private") if p.get("is_private") else (t_py("pop_native") if p["track"] == "native" else t_py("pop_fast"))
            sub_parts = [track_lbl]
            if peak_p > 0.0 and p.get("verification") == "Verified":
                sub_parts.append(f"{peak_p:.1f} FPS")
            use_gh_av = p.get("use_github_avatar", True) is not False
            is_leader = p["id"] == leader_id
            raw_pins.append(
                {
                    "true_pct": true_pct,
                    "href": f'#proj-{p["id"]}',
                    "cls": "bar-pin pin-leader" if is_leader else "bar-pin",
                    "accent": p["accent"],
                    "name": p["name"],
                    "score": sc,
                    "grade": gr,
                    "verification": p.get("verification", ""),
                    "archived": bool(p.get("archived")),
                    "tip": short_pin_tip(p["name"], sc) if is_leader else f'{p["name"]} · {sc:.1f}',
                    "pop_title": f'{p["name"]} · {sc:.1f}/100 · {t_py("mw_grade_prefix")} {gr}',
                    "sub": " · ".join(sub_parts),
                    "initials": p["initials"],
                    "owner": github_owner(p.get("repo"), p.get("is_private"), use_gh_av),
                    "use_github_avatar": use_gh_av,
                    "local_avatar": str(p.get("local_avatar") or "").strip(),
                    "is_private": bool(p.get("is_private")),
                    "pin_kind": "project",
                    "pin_id": p["id"],
                }
            )
        pc_pins = []
        if include_pc:
            pc_sc = float(pc_top["score"])
            if min_score <= pc_sc <= max_score:
                pc_pct = max(0.0, min(100.0, ((pc_sc - min_score) / span) * 100.0))
                pc_pins.append(
                    {
                        "true_pct": pc_pct,
                        "display_pct": pc_pct,
                        "href": "#pc-ceiling",
                        "cls": "bar-pin pin-pc-flag",
                        "accent": "#fb923c",
                        "score": pc_sc,
                        "tip": f'PC #1 · {pc_sc:.1f}%',
                        "pop_title": f'PC #1: {pc_top["name"]} · {pc_sc:.1f}%',
                        "sub": f'{t_py("pop_pc_ceiling")} · {pc_top["name"]} · {pc_top["fps"]} {pc_top["gpu"]}',
                        "pin_kind": "pc",
                        "pin_id": "",
                    }
                )
        if use_clusters:
            mac_pins, _ = cluster_track_pins(raw_pins, leader_id, max_span=8.5)
            placed = separate_pin_positions(mac_pins, min_gap=8.2, min_x=2.5, max_x=95.5)
            for pin in placed:
                lo = max(2.5, pin["true_pct"] - 5.0)
                hi = min(95.5, pin["true_pct"] + 5.0)
                pin["display_pct"] = max(lo, min(hi, pin["display_pct"]))
        else:
            placed = separate_pin_positions(raw_pins, min_gap=3.6, min_x=2.5, max_x=96.5)

        p_html, d_html, paths = [], [], []
        cluster_lbl = html.escape(t_py("bar_cluster_projects"))
        for pin in placed:
            if pin["pin_kind"] == "cluster":
                ids_attr = html.escape(",".join(it["pin_id"] for it in pin["items"]))
                p_html.append(
                    f'<button type="button" class="bar-pin pin-cluster" '
                    f'data-pin-kind="cluster" data-cluster-ids="{ids_attr}" '
                    f'style="left:{pin["display_pct"]:.2f}%;--pin-color:{html.escape(pin["accent"])}" '
                    f'aria-label="{pin["count"]} {cluster_lbl}">'
                    f'<span class="pin-cluster-badge">+{pin["count"]}</span></button>'
                )
            else:
                lock_html = LOCK_BADGE_SVG if pin["is_private"] else ""
                cls = pin["cls"]
                if pin["display_pct"] > 60.0:
                    cls = f"{cls} pin-tip-right"
                pin_av = (
                    avatar_img_html(
                        pin["initials"],
                        pin["owner"],
                        pin["use_github_avatar"],
                        local_avatar=pin.get("local_avatar") or "",
                        asset_prefix=asset_prefix,
                    )
                    if include_avatars
                    else f'<span class="av-txt">{html.escape(pin["initials"])}</span>'
                )
                p_html.append(
                    f'<a href="{html.escape(pin["href"])}" class="{cls}" '
                    f'data-pin-kind="{pin["pin_kind"]}" data-pin-id="{html.escape(pin["pin_id"])}" '
                    f'style="left:{pin["display_pct"]:.2f}%;--pin-color:{html.escape(pin["accent"])}">'
                    f'<span class="pin-tip">{html.escape(pin["tip"])}</span>'
                    f'<span class="pin-av-wrap"><span class="pin-avatar">{pin_av}</span>{lock_html}</span></a>'
                )
            d_html.append(
                f'<span class="pin-dot" style="left:{pin["true_pct"]:.2f}%;--pin-color:{html.escape(pin["accent"])}"></span>'
            )
            x1 = pin["display_pct"] * 10.0
            x2 = pin["true_pct"] * 10.0
            paths.append(
                f'<path d="M{x1:.1f},0C{x1:.1f},14 {x2:.1f},14 {x2:.1f},28" stroke="{html.escape(pin["accent"])}"/>'
            )
        for pc in pc_pins:
            p_html.append(
                f'<a href="{html.escape(pc["href"])}" class="{pc["cls"]}" '
                f'data-pin-kind="pc" data-pin-id="" '
                f'data-pop-title="{html.escape(pc["pop_title"])}" data-pop-sub="{html.escape(pc["sub"])}" '
                f'style="left:{pc["true_pct"]:.2f}%">'
                f'<span class="pc-flag-pill">{html.escape(pc["tip"])}</span>'
                f'<span class="pc-flag-stem"></span></a>'
            )
        return "".join(p_html), "".join(d_html), "".join(paths)

    fast_pins_html, fast_dots_str, fast_lines_svg = render_track_pins(
        fast_bar_projs, fast_mw_best["id"], include_pc=False, min_score=0.0, max_score=100.0, use_clusters=True
    )
    nat_pins_html, nat_dots_str, nat_lines_svg = render_track_pins(
        native_bar_projs, native_mw_best["id"], include_pc=False, min_score=0.0, max_score=100.0, use_clusters=True
    )
    fast_pins_zoom, fast_dots_zoom, fast_lines_zoom = render_track_pins(
        fast_bar_projs, fast_mw_best["id"], include_pc=False, min_score=50.0, max_score=100.0, use_clusters=False, include_avatars=True
    )
    nat_pins_zoom, nat_dots_zoom, nat_lines_zoom = render_track_pins(
        native_bar_projs, native_mw_best["id"], include_pc=False, min_score=50.0, max_score=100.0, use_clusters=False, include_avatars=True
    )
    fast_zoom_fill = max(0.0, min(100.0, (float(fast_mw_res["score"]) - 50.0) * 2.0))
    nat_zoom_fill = max(0.0, min(100.0, (float(native_mw_res["score"]) - 50.0) * 2.0))

    latest_cl = changelog[0] if changelog else {}
    latest_hl = latest_cl.get("highlights") or []
    latest_title_txt = tr_py(latest_cl.get("title") or "") if latest_cl.get("title") else ""
    latest_delta_txt = str(latest_cl.get("delta") or "").strip()
    if latest_hl:
        brief_items_html = "".join(f"<li><span>{render_inline_bold(tr_py(hl))}</span></li>" for hl in latest_hl)
    else:
        brief_items_html = f"<li><span>{html.escape(tr_py(latest_cl.get('text') or ''))}</span></li>"
    prev_ticker_html = "".join(
        f'<div class="ticker-item"><span class="ticker-dot"></span><div class="ticker-text">'
        f'<time class="ticker-date" datetime="{html.escape(c.get("timestamp") or meta["last_updated_utc"])}">{html.escape(c["date"])}</time>'
        f'{html.escape(tr_py(c.get("title") or c["text"]))}</div></div>'
        for c in (changelog[1:4] if len(changelog) > 1 else [])
    )
    player_wins = compute_player_wins_cards(meta, projects, mac_tests, t_py, lang=lang)
    wins_sub_txt = player_wins["subtitle"]
    wins_cards_html = "".join(
        f'<a class="win-card" href="{html.escape(c["href"])}">'
        f'<span class="win-card-title">{html.escape(c["title"])}</span>'
        f'<span>{html.escape(c["body"])}</span></a>'
        for c in player_wins["cards"]
    )

    lb_res = render_unified_leaderboard_html(
        projects, t_py, tr_py, ver_key_py, asset_prefix,
        mac_tests=mac_tests, as_of_day=as_of_day, lang=lang, meta=meta,
    )
    main_cards_html = lb_res["main_html"]
    more_cards_html = lb_res["more_html"]
    archived_cards_html = lb_res["archived_html"]
    main_ports_n = len(lb_res["main_ports"])
    more_ports_n = len(lb_res["more_ports"])
    archived_ports_n = len(lb_res["archived_ports"])
    more_summary_txt = t_py("lb_more_summary").replace("{n}", str(more_ports_n))
    archived_summary_txt = t_py("lb_archived_summary").replace("{n}", str(archived_ports_n))

    best_picks = _compute_best_picks_by_mac(projects, mac_tests, mw_by_pid, as_of_day)
    best_picks_html = "".join(
        f'<a class="bp-card" href="#proj-{html.escape(bp["project_id"])}">'
        f'<span class="bp-kicker">{html.escape(t_py(bp["lbl_key"]))}</span>'
        f'<span class="bp-port">{html.escape(bp["project_name"])}</span>'
        f'<span class="bp-meta">{bp["fps"]:.1f} FPS · {html.escape(bp["res_fmt"])}</span>'
        f'</a>'
        for bp in best_picks if bp.get("project_id")
    )

    mt_rows_html, mt_needs_more, mt_more_txt = render_mac_tests_html(mac_tests, t_py, tr_py, preview_limit=8)
    hw_rows_html = render_hardware_html(hardware, tr_py, tr_hw_py)
    faq_html = render_faq_html(t_py)

    # 4 Homogeneous Hardware Tier Cards for Hero Left Column (recent 14d/30d IQR + symmetric clean Peak)
    proj_by_id = {p["id"]: p for p in projects}
    tier_stats = _compute_hero_tier_stats(mac_tests, as_of_day)
    wl_hero_map = {
        "standard": t_py("wl_short_std"),
        "endurance": t_py("wl_short_endurance"),
        "open_world": t_py("wl_short_open"),
        "light": t_py("wl_short_light"),
    }

    def _hero_tier_card(tier_key, lbl_key, static_href=None):
        st = tier_stats[tier_key]
        pk_pid = st["peak_pid"] or fast_mw_best["id"]
        href = static_href if static_href is not None else f"#proj-{pk_pid}"
        p_obj = proj_by_id.get(pk_pid) or fast_mw_best
        p_short = _short_port_name(pk_pid, p_obj["name"])
        sample_pill = f"n={st['n']} · {st['win_lbl']}" if st["n"] else "TBD"
        if st["n"] >= 2:
            lo_v = int(round(st["p25"]))
            hi_v = int(round(st["p75"]))
            iqr_str = f"{lo_v}-{hi_v} FPS" if hi_v > lo_v else f"{st['med']:.1f} FPS"
            fps_html = f'{html.escape(iqr_str)}<span class="hero-tier-typ">{html.escape(t_py("hero_typical"))}</span>'
        elif st["n"] == 1:
            fps_html = f'{st["med"]:.1f} FPS<span class="hero-tier-typ">{html.escape(t_py("hero_typical"))}</span>'
        else:
            fps_html = "TBD"
        wl_lbl = wl_hero_map.get(st["peak_wl"], t_py("wl_short_open"))
        peak_line = (
            f'{t_py("hero_peak_lbl")} {st["peak_fps"]:.1f} · {st["peak_res"]} · {wl_lbl} ({p_short})'
            if st["peak"] else p_short
        )
        return (
            f'<a class="hero-tier-card" data-tier="{tier_key}" href="{html.escape(href)}">'
            f'<div class="hero-tier-top"><span class="hero-tier-lbl">{html.escape(t_py(lbl_key))}</span>'
            f'<span class="hero-tier-grade">{html.escape(sample_pill)}</span></div>'
            f'<div class="hero-tier-fps">{fps_html}</div>'
            f'<div class="hero-tier-port">{html.escape(peak_line)}</div>'
            f'</a>'
        )

    hero_tiers_html = "".join([
        _hero_tier_card("base16", "tier_base16", f"{asset_prefix}16gb/"),
        _hero_tier_card("m12", "tier_m1m2", f"{asset_prefix}m1/"),
        _hero_tier_card("pro", "tier_pro", None),
        _hero_tier_card("max", "tier_max", None),
    ])

    fresh_date_str = format_short_date(updated, lang)
    hero_fresh_txt = t_py("hero_freshness_pill").replace("{date}", fresh_date_str).replace("{n}", str(len(mac_tests)))
    runs_p = progress_pulse["runs"]
    delta_sign = "+" if runs_p["verified_delta"] >= 0 else ""
    pulse_tests_txt = t_py("hero_pulse_tests").replace("{n}", str(runs_p["verified_7d"]))
    pulse_delta_txt = t_py("hero_pulse_delta").replace("{delta}", f"{delta_sign}{runs_p['verified_delta']}")
    pulse_ports_txt = t_py("hero_pulse_ports").replace("{n}", str(progress_pulse["active_ports_updated_7d"]))
    pulse_alert_txt = t_py("hero_pulse_alert").replace("{n}", str(progress_pulse["active_alerts_count"]))

    launchers_list = (ecosystem or {}).get("launchers") or []
    multi_port_lchs = [l for l in launchers_list if l.get("role") == "multi_port" or l.get("id") == "americas-launcher-macos"]
    official_port_lchs = [l for l in launchers_list if l not in multi_port_lchs]

    def _lch_port_id(lch):
        explicit_pid = str(lch.get("project_id") or "").strip()
        if explicit_pid:
            return explicit_pid
        mapped = LAUNCHER_SUPPORTED_PROJECTS.get(str(lch.get("id") or "")) or ()
        return mapped[0] if len(mapped) == 1 else ""

    def _lch_sort_key(lch):
        pid = _lch_port_id(lch)
        mw_l = mw_by_pid.get(pid) or {}
        p_l = proj_by_id.get(pid) or {}
        return (-float(mw_l.get("score") or 0.0), -float(p_l.get("score") or 0.0), str(lch.get("id") or ""))

    official_port_lchs.sort(key=_lch_sort_key)

    def _compact_lch_col(lch, full_width=False):
        if not lch:
            return ""
        l_id_raw = str(lch.get("id") or "")
        l_name = html.escape(str(lch.get("name") or ""))
        l_ver_raw = str(lch.get("version") or "")
        l_ver = html.escape(l_ver_raw)
        l_stars = lch.get("stars")
        stars_span = f'<span class="lch-pill">★ {html.escape(str(l_stars))}</span>' if l_stars is not None else ""
        pid = _lch_port_id(lch)
        mw_l = mw_by_pid.get(pid) if pid else None
        role_pill = (
            f'<span class="lch-pill">{html.escape(t_py("lch_role_multi"))}</span>'
            if full_width else (
                f'<span class="lch-pill">MW {mw_l["score"]:.1f} {html.escape(mw_l["grade"])}</span>'
                if mw_l else ""
            )
        )
        logo_rel = lch.get("logo")
        if logo_rel:
            logo_el = f'<img class="lch-col-logo" src="{asset_prefix}{html.escape(logo_rel)}" alt="{l_name} logo" width="48" height="48" loading="eager" decoding="async">'
        else:
            init_txt = html.escape(str(lch.get("initials") or (lch.get("name") or "MW")[:2]).upper())
            acc_col = html.escape(str(lch.get("accent") or "#38bdf8"))
            logo_el = f'<div class="rc-avatar" style="--accent:{acc_col};width:48px;height:48px;flex-shrink:0">{init_txt}</div>'
        short_desc_raw = lch.get("short_desc") or ""
        mw_lbl_lch = _mw_version_label(meta)
        desc_txt = tr_py(short_desc_raw).replace("{version}", l_ver_raw).replace("MW-Score v2.0", mw_lbl_lch)
        w_tag, w_raw = active_project_warning(projects, pid) if pid else ("", "")
        if w_raw:
            w_tr = tr_py(w_raw) if tr_py else w_raw
            w_prefix = f"{w_tag}: " if w_tag else ""
            warn_html = f'<div class="lch-col-warn">{html.escape(w_prefix + w_tr)}</div>'
        else:
            warn_html = ""
        id_attr = f' id="launcher-{html.escape(l_id_raw)}"' if l_id_raw else ""
        kpi_map = {
            "americas-launcher-macos": "launcher-out:americas",
            "winmac-launcher-macos": "launcher-out:winmac",
            "hybridmac-app": "launcher-out:hybridmac",
            "fds-app": "launcher-out:fds",
            "hayt-app": "launcher-out:hayt",
        }
        lch_kpi = kpi_map.get(l_id_raw.lower(), "launcher-out:other")
        url_low = str(lch.get("url") or "").lower()
        dl_label = t_py("launcher_btn_download_codeberg") if "codeberg.org" in url_low else t_py("launcher_btn_download")
        repo_label = t_py("launcher_btn_repo_codeberg") if "codeberg.org" in url_low else t_py("launcher_btn_repo")
        col_cls = "lch-col lch-full" if full_width else "lch-col"
        return (
            f'<div class="{col_cls}"{id_attr}>'
            f'<div class="lch-col-head">{logo_el}<div><h3 class="lch-col-title">{l_name}</h3>'
            f'<div class="lch-meta-row" style="margin-top:4px"><span class="lch-pill ver">{l_ver}</span>{role_pill}{stars_span}</div></div></div>'
            f'<p class="lch-col-desc">{html.escape(desc_txt)}</p>'
            f'{warn_html}'
            f'<div class="lch-col-foot">'
            f'<a class="lch-cta-primary" href="{html.escape(lch.get("releases_url") or "")}" target="_blank" rel="noopener" data-mw-kpi="{lch_kpi}">{html.escape(dl_label)}</a>'
            f'<a class="rc-btn" href="{html.escape(lch.get("url") or "")}" target="_blank" rel="noopener" data-mw-kpi="{lch_kpi}">{html.escape(repo_label)}</a>'
            f'</div></div>'
        )

    lch_cards_html = "".join(_compact_lch_col(lch, full_width=True) for lch in multi_port_lchs) + "".join(
        _compact_lch_col(lch, full_width=False) for lch in official_port_lchs
    )
    launcher_section_html = (
        f'\n    <section class="launcher-box" id="mac-launcher">\n'
        f'      <div class="lch-kicker">{html.escape(t_py("launcher_kicker"))}</div>\n'
        f'      <h2 class="sec-title" style="margin-top:4px;font-size:1.3rem">{html.escape(t_py("launcher_unified_title"))}</h2>\n'
        f'      <div class="launcher-grid-2">\n'
        f'        {lch_cards_html}\n'
        f'      </div>\n'
        f'      <div class="lch-reqs-bar">\n'
        f'        <div>{html.escape(t_py("launcher_req_hw"))}</div>\n'
        f'        <div>{html.escape(t_py("launcher_req_os"))}</div>\n'
        f'        <div>{html.escape(t_py("launcher_req_clean"))}</div>\n'
        f'      </div>\n'
        f'    </section>\n'
    ) if launchers_list else ""

    pb_meta_dict = pb.get("meta") or {}
    featured_bt = pb_meta_dict.get("featured_breakthroughs") or []
    bt_more_txt = str(pb_meta_dict.get("featured_more_leads") or "").strip() or t_py("bt_more_leads")
    bt_delta_tpl = str(t_py("bt_cta_delta") or "{ver} Delta ↗")
    bt_delta_lbl = bt_delta_tpl.replace("{ver}", pb_ver) if "{ver}" in bt_delta_tpl else f"{pb_ver} Delta ↗"
    bt_cards_html = "".join(
        f'<article class="bt-card" id="{html.escape(str(item.get("id") or ""))}">'
        f'<div class="bt-top"><span class="bt-tier">{html.escape(str(item.get("tier") or "ADAMANTIUM"))}</span>'
        f'<span class="bt-hw">{html.escape(str(item.get("hardware") or ""))}</span></div>'
        f'<div class="bt-metric">{html.escape(str(item.get("metric") or ""))}</div>'
        f'<h3 class="bt-title">{html.escape(str(item.get("title") or ""))}</h3>'
        f'<p class="bt-desc">{html.escape(str(item.get("summary") or ""))}</p>'
        f'<div class="bt-card-foot">'
        f'<span class="bt-src">{html.escape(str(item.get("source_ref") or ""))}</span>'
        f'<a class="bt-link" href="{asset_prefix}playbook/guides/{html.escape(str(item.get("guide_slug") or ""))}/">{html.escape(t_py("bt_read_guide"))}</a>'
        f'</div></article>'
        for item in featured_bt[:3]
    )
    breakthroughs_section_html = (
        f'\n    <section class="bt-box" id="dev-breakthroughs" aria-labelledby="bt-heading">\n'
        f'      <div class="bt-head">\n'
        f'        <div>\n'
        f'          <div class="bt-kicker">{html.escape(t_py("bt_kicker"))}</div>\n'
        f'          <h2 class="sec-title" id="bt-heading" style="margin-top:4px;font-size:1.28rem">{html.escape(t_py("bt_title"))}</h2>\n'
        f'          <p class="bt-sub">{html.escape(t_py("bt_sub"))}</p>\n'
        f'        </div>\n'
        f'        <span class="bt-ver-pill">Playbook {html.escape(pb_ver)} · {guides_n} Blueprints</span>\n'
        f'      </div>\n'
        f'      <div class="bt-grid">{bt_cards_html}</div>\n'
        f'      <div class="bt-foot">\n'
        f'        <div class="bt-foot-txt">{html.escape(bt_more_txt)}</div>\n'
        f'        <div class="bt-foot-actions">\n'
        f'          <a class="rc-btn" href="{asset_prefix}playbook/">{html.escape(t_py("bt_cta_playbook"))}</a>\n'
        f'          <a class="rc-btn" href="{asset_prefix}playbook/delta.md" data-mw-kpi="pb-raw">{html.escape(bt_delta_lbl)}</a>\n'
        f'        </div>\n'
        f'      </div>\n'
        f'    </section>\n'
    ) if featured_bt else ""

    def _clip_mini(txt, lim=145):
        s = re.sub(r"\s+", " ", str(txt or "")).strip()
        if len(s) <= lim:
            return s
        cut = s[:lim].rsplit(" ", 1)[0].rstrip(" ,;:-")
        return (cut or s[:lim]) + "..."

    pc_cards_html = "".join(
        f'<article class="mini-card"><div class="mini-top"><div class="mini-id">'
        f'<div class="mini-av">{html.escape(r["initials"])}</div>'
        f'<div><h3 class="mini-name">{html.escape(r["name"])}</h3>'
        f'<a class="mini-sub" href="{html.escape(r["url"])}" target="_blank" rel="noopener">{html.escape(r["repo"])}</a></div></div>'
        f'<div><div class="mini-pct">{r["score"]:.1f}%</div><div class="mini-ms">{html.escape(t_py("pc_win_lab"))} · {html.escape(tr_py(r["milestone"]))}</div></div></div>'
        f'<div class="pill-row" style="margin:0"><span class="pill">{html.escape(t_py("pc_win_lab"))}</span>'
        f'<span class="pill fast">{html.escape(r["gpu"])}</span>'
        f'<span class="pill verified">{html.escape(r["fps"])}</span><span class="pill">{html.escape(tr_py(r["status"]))}</span></div>'
        f'<p class="mini-desc">{html.escape(_clip_mini(tr_py(r["summary"])))}</p></article>'
        for r in pc_refs
    )

    ps5_cards_html = "".join(
        f'<article class="mini-card"><div class="mini-top"><div class="mini-id">'
        f'<div class="mini-av">{html.escape(item["initials"])}</div>'
        f'<div><h3 class="mini-name">{html.escape(item["name"])}</h3>'
        f'<a class="mini-sub" href="{html.escape(item["url"])}" target="_blank" rel="noopener">{html.escape(item["repo"])}</a></div></div>'
        f'<div><div class="mini-pct">{("%.1f%%" % item["score"] if item["score"] is not None else html.escape(t_py("tool_label")))}</div>'
        f'<div class="mini-ms">{html.escape(tr_py(item["milestone"]))}</div></div></div>'
        f'<div class="pill-row" style="margin:0"><span class="pill ps5">{html.escape(tr_py(item["badge"]))}</span>'
        f'<span class="pill">{html.escape(tr_py(item["stack"]))}</span></div>'
        f'<p class="mini-desc">{html.escape(_clip_mini(tr_py(item["summary"])))}</p></article>'
        for item in ps5_tools
    )

    nav_links = [
        (f"{asset_prefix}compare/", "nav_compare"),
        (f"{asset_prefix}16gb/", "nav_16gb"),
        (f"{asset_prefix}fixes/", "nav_fixes"),
        ("#mac-tests", "nav_mac_tests"),
        (f"{asset_prefix}bench/", "nav_bench"),
    ]
    nav_html = f'<a href="{asset_prefix}playbook/" class="nav-pb">Playbook</a>' + "".join(
        f'<a href="{href}">{html.escape(t_py(key))}</a>'
        for href, key in nav_links
    )

    lang_menu_html = "".join(
        f'<a class="lang-opt {"active" if lc == lang else ""}" role="menuitem" '
        f'href="{html.escape(lang_relative_href(lang, lc))}" hreflang="{lc}" lang="{lc}" data-lang="{lc}">'
        f'<span>{html.escape(LANG_LABELS[lc])}</span><span class="lang-opt-code">{lc.upper()}</span></a>'
        for lc in SUPPORTED_LANGS
    )

    slim_i18n = slice_i18n_for_lang(i18n_payload, lang, keys=HOME_JS_UI_KEYS)
    projects_slim, full_tests_chunk = localize_payload_data(
        projects, pc_refs, ps5_tools, changelog, hardware, mac_tests, lang, tr_py, as_of_day=as_of_day, t_py=t_py, meta=meta
    )
    tests_payload = json.dumps(full_tests_chunk, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    data_tests_js_text = f"window.METALWATCH_TESTS = {tests_payload};\n"
    tests_ver = text_hash(data_tests_js_text)[:8]

    active_16gb_alert_html = render_active_16gb_alert_html(projects, asset_prefix, t_py=t_py, tr_py=tr_py)
    v21_preview_banner_html = (
        f'\n    <aside class="v21-banner" id="v21-preview-banner" aria-label="{html.escape(t_py("mw_v21_banner_title"))}">\n'
        f'      <div class="v21-banner-t">{html.escape(t_py("mw_v21_banner_title"))}</div>\n'
        f'      <p class="v21-banner-b">{html.escape(t_py("mw_v21_banner_body"))} <a href="#scoring">{html.escape(t_py("mw_v21_banner_link"))}</a></p>\n'
        f'    </aside>\n'
    ) if str(meta.get("mw_score_mode") or "").strip().lower() == "preview_v21" else ""
    pc_ps5_fold_summary = (
        t_py("fold_pc_ps5_summary")
        .replace("{pc_name}", str(pc_top["name"]))
        .replace("{pc_score}", f"{float(pc_top['score']):.1f}")
    )
    mc_jump_init_txt = t_py("mc_jump_all").replace("{n}", str(len(mac_tests)))
    hero_alert_link = (
        f'<span class="hero-pulse-sep" aria-hidden="true">·</span>'
        f'<a class="hero-pulse-alert" href="#active-alert">{html.escape(pulse_alert_txt)}</a>'
        if active_16gb_alert_html and progress_pulse["active_alerts_count"] > 0 else ""
    )
    slim_meta = {
        k: meta[k]
        for k in ("last_updated_utc", "dump_released_utc", "site_url")
        if k in meta
    }
    checker_index = build_checker_index(
        projects, mac_tests, tr_py,
        active_alerts=progress_pulse.get("active_alerts"),
        as_of_day=as_of_day,
    )
    payload = json.dumps(
        {
            "page_lang": lang,
            "meta": slim_meta,
            "tests_src": f"data-tests-{lang}.js?v={tests_ver}",
            "projects_slim": projects_slim,
            "eligible_projects": [p["id"] for p in projects if eligible_project(p)],
            "checker_index": checker_index,
            "i18n": slim_i18n,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("</", "<\\/")
    data_js_text = f"window.METALWATCH_DATA = {payload};\n"
    data_ver = text_hash(data_js_text)[:8]
    app_ver = text_hash(APP_JS)[:8]

    jsonld_str = build_jsonld(meta, projects, mac_tests, lang, site_root, canonical_url, page_title, page_desc, t_py, tr_py, img_size=img_size)

    gh_url = f'https://github.com/{meta["repo_slug"]}'
    bench_issue = f'{gh_url}/issues/new?template=benchmark_report.yml'
    choose_issue = f'{gh_url}/issues/new/choose'
    suggest_issue = f'{gh_url}/issues/new?template=suggest_repo.yml'

    ov_score = float(overall["score"])
    if ov_score >= 75:
        verdict_key = "verdict_mostly"
    elif ov_score >= 50:
        verdict_key = "verdict_early_playable"
    elif ov_score >= 40:
        verdict_key = "verdict_in_world"
    else:
        verdict_key = "verdict_not_yet"

    if ov_score >= 50:
        overall_tier_key = "ms_playable"
    elif ov_score >= 40:
        overall_tier_key = "ms_in_world"
    elif ov_score >= 30:
        overall_tier_key = "ms_main_menu"
    elif ov_score >= 20:
        overall_tier_key = "ms_first_frame"
    elif ov_score >= 10:
        overall_tier_key = "ms_exe"
    else:
        overall_tier_key = "ms_groundwork"

    sync_utc = meta.get("portwatch_synced_utc", meta["last_updated_utc"])
    pc_sub_text = f'{t_py("pc_sub_prefix")} ({sync_utc}) {t_py("pc_sub_suffix")}'
    fast_lead_fps = max(float(fast_mw_res.get("fps_base") or 0.0), float(fast_mw_res.get("fps_high") or 0.0))
    nat_lead_fps = max(float(native_mw_res.get("fps_base") or 0.0), float(native_mw_res.get("fps_high") or 0.0))
    fast_fps_bit = f" · {fast_lead_fps:.1f} FPS" if fast_lead_fps > 0.0 else ""
    nat_fps_bit = f" · {nat_lead_fps:.1f} FPS" if nat_lead_fps > 0.0 else ""
    leader_html = (
        f'{html.escape(t_py("leader_fast"))}: <strong>{html.escape(fast_mw_best["name"])}</strong> '
        f'({fast_mw_res["score"]:.1f}/100 · {html.escape(t_py("mw_grade_prefix"))} {html.escape(fast_mw_res["grade"])}{fast_fps_bit}) · '
        f'{html.escape(t_py("leader_native"))}: <strong>{html.escape(native_mw_best["name"])}</strong> '
        f'({native_mw_res["score"]:.1f}/100 · {html.escape(t_py("mw_grade_prefix"))} {html.escape(native_mw_res["grade"])}{nat_fps_bit}).'
    )

    html_out = f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(page_title)}</title>
  <meta name="description" content="{html.escape(page_desc)}">
  <meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1">{gsc_tag}
  <link rel="canonical" href="{html.escape(canonical_url)}">
  {hreflang_tags}
  <link rel="alternate" type="application/atom+xml" title="MetalWatch-VI Changelog" href="{html.escape(site_root)}/feed.xml">
  <link rel="alternate" type="text/plain" title="LLMs Guide" href="{html.escape(site_root)}/llms.txt">
  <meta name="theme-color" content="#0a0a10">
  <meta name="application-name" content="MetalWatch VI">
  <link rel="icon" href="{asset_prefix}favicon.ico?v=2" sizes="48x48">
  <link rel="icon" type="image/svg+xml" href="{asset_prefix}assets/favicon.svg?v=2">
  <link rel="icon" type="image/png" sizes="48x48" href="{asset_prefix}assets/favicon-48.png?v=2">
  <link rel="icon" type="image/png" sizes="96x96" href="{asset_prefix}assets/favicon-96.png?v=2">
  <link rel="icon" type="image/png" sizes="192x192" href="{asset_prefix}assets/favicon-192.png?v=2">
  <link rel="apple-touch-icon" sizes="180x180" href="{asset_prefix}assets/apple-touch-icon.png?v=2">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="MetalWatch VI">
  <meta property="og:locale" content="{OG_LOCALES[lang]}">
  {og_alt_locales}
  <meta property="og:title" content="{html.escape(page_title)}">
  <meta property="og:description" content="{html.escape(page_desc)}">
  <meta property="og:url" content="{html.escape(canonical_url)}">
  <meta property="og:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta property="og:image:width" content="{img_w}">
  <meta property="og:image:height" content="{img_h}">
  <meta property="og:image:alt" content="{html.escape(t_py('og_image_alt'))}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{html.escape(page_title)}">
  <meta name="twitter:description" content="{html.escape(page_desc)}">
  <meta name="twitter:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta name="twitter:image:alt" content="{html.escape(t_py('og_image_alt'))}">
  <link rel="preload" as="image" href="{asset_prefix}{hero_bg_file}" media="(min-width: 641px)" fetchpriority="high">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="{asset_prefix}style.css?v={css_v}">{analytics_tag}
</head>
<body>
  <a class="skip-link" href="#fast-race">{html.escape(t_py("skip_to_tracker"))}</a>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand-group">
        <a href="./" class="brand">
          <svg class="brand-ring" viewBox="0 0 28 28" fill="none" aria-hidden="true">
            <defs>
              <linearGradient id="logoGrad" x1="0" y1="0" x2="28" y2="28" gradientUnits="userSpaceOnUse">
                <stop offset="0%" stop-color="#8b5cf6"/>
                <stop offset="52%" stop-color="#ec4899"/>
                <stop offset="100%" stop-color="#fb923c"/>
              </linearGradient>
            </defs>
            <circle cx="14" cy="14" r="10.5" stroke="url(#logoGrad)" stroke-width="3.6" stroke-dasharray="52 14" stroke-linecap="round"/>
          </svg>
          <span>MetalWatch <span class="brand-vi">VI</span></span>
        </a>
        <nav class="nav-links" aria-label="Primary">
          {nav_html}
        </nav>
      </div>
      <div class="topbar-right">
        <div class="live-pill"><span class="live-dot"></span><time id="updated-rel" datetime="{html.escape(meta['last_updated_utc'])}">{html.escape(t_py("updated_recently"))}</time></div>
        <div class="lang-wrap">
          <button id="lang-btn" class="icon-btn lang-btn" type="button" aria-haspopup="true" aria-expanded="false" aria-label="Language selector">🌐 <span id="lang-code">{lang.upper()}</span> ▾</button>
          <div id="lang-menu" class="lang-menu" role="menu" aria-hidden="true">{lang_menu_html}</div>
        </div>
        <button id="theme-toggle" class="icon-btn circle" type="button" aria-label="Toggle theme">☾</button>
      </div>
    </div>
    <nav class="mobile-nav" aria-label="Quick sections">
      {nav_html}
    </nav>
  </header>

  <section class="hero">
    <div class="hero-bg"></div>
    <div class="hero-scrim"></div>
    <div class="container">
      <div class="hero-grid">
        <div>
          <div class="hero-top-row">
            <div class="hero-fresh-pill"><span class="live-dot"></span><span>{html.escape(hero_fresh_txt)}</span></div>
            <a class="hero-star-pill" href="{gh_url}" target="_blank" rel="noopener">{html.escape(t_py("cta_star"))}</a>
          </div>
          <h1 class="hero-title">{html.escape(t_py("hero_h1_q"))}</h1>
          <p class="hero-verdict" id="hero-verdict" role="status" data-i18n="hero_h1_verdict">{html.escape(t_py("hero_h1_verdict"))}</p>
          <p class="hero-sub">{html.escape(t_py("hero_sub_v2"))}</p>
          <div class="hero-pulse-bar" aria-label="7-day momentum pulse">
            <span>{html.escape(pulse_tests_txt)} <span class="hero-pulse-delta">({html.escape(pulse_delta_txt)})</span></span>
            <span class="hero-pulse-sep" aria-hidden="true">·</span>
            <span>{html.escape(pulse_ports_txt)}</span>
            {hero_alert_link}
          </div>
          <div class="hero-tier-grid">{hero_tiers_html}</div>
        </div>

        <div class="hero-right">
          <div class="mac-checker-spotlight" id="mac-checker">
            <div class="mc-spot-head">
              <span class="mc-lbl">{html.escape(t_py("mc_label"))}</span>
              <span class="mc-spot-title">{html.escape(t_py("mc_spot_title"))}</span>
            </div>
            <div class="mc-group">
              <div class="mc-group-lbl">{html.escape(t_py("mc_pick_chip"))}</div>
              <div class="mc-btn-row" role="group" aria-label="Apple Silicon chip">
                <button type="button" class="mc-pill-btn active" data-mt-family="all" aria-pressed="true">{html.escape(t_py("filter_all"))}</button>
                <button type="button" class="mc-pill-btn" data-mt-family="m1" aria-pressed="false">M1</button>
                <button type="button" class="mc-pill-btn" data-mt-family="m2" aria-pressed="false">M2</button>
                <button type="button" class="mc-pill-btn" data-mt-family="m3" aria-pressed="false">M3</button>
                <button type="button" class="mc-pill-btn" data-mt-family="m4" aria-pressed="false">M4</button>
                <button type="button" class="mc-pill-btn" data-mt-family="m5" aria-pressed="false">M5</button>
                <button type="button" class="mc-pill-btn" data-mt-family="m6" aria-pressed="false">M6</button>
              </div>
            </div>
            <div class="mc-group">
              <div class="mc-group-lbl">{html.escape(t_py("mc_pick_ram"))}</div>
              <div class="mc-btn-row" role="group" aria-label="Unified memory">
                <button type="button" class="mc-pill-btn active" data-mc-ram="all" aria-pressed="true">{html.escape(t_py("mc_ram_all"))}</button>
                <button type="button" class="mc-pill-btn" data-mc-ram="16" aria-pressed="false">16 GB</button>
                <button type="button" class="mc-pill-btn" data-mc-ram="24" aria-pressed="false">24 GB</button>
                <button type="button" class="mc-pill-btn" data-mc-ram="32" aria-pressed="false">32-36 GB</button>
                <button type="button" class="mc-pill-btn" data-mc-ram="48" aria-pressed="false">48 GB+</button>
              </div>
            </div>
            <div class="mc-spot-verdict">
              <div class="mc-hint" id="mc-hint">{html.escape(t_py("mc_default"))}</div>
              <div class="mc-verdict-row" id="mc-verdict-row" style="display:none;border-top:0;padding-top:0">
                <div class="mc-verdict-txt" id="mc-verdict" aria-live="polite"></div>
              </div>
            </div>
            <div class="mc-spot-actions">
              <a id="mc-jump-tests" class="mc-jump-btn" href="#mac-tests">{html.escape(mc_jump_init_txt)}</a>
              <a id="mc-hub-link" class="rc-btn" href="{asset_prefix}m4/" style="display:none" data-mw-kpi="mc-hub-cta" data-mw-dedupe="1">{html.escape(t_py("mc_hub_cta").replace("{chip}", "M4"))}</a>
              <button id="mc-copy" class="rc-btn" type="button">{html.escape(t_py("mc_copy"))}</button>
              <a class="rc-btn" href="{bench_issue}" target="_blank" rel="noopener" data-mw-kpi="submit-benchmark">{html.escape(t_py("cta_benchmark"))}</a>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>

  <main class="container main-wrap">
    {active_16gb_alert_html}

    <section class="wins-section" id="changelog" aria-label="{html.escape(t_py('wins_title'))}">
      <div class="wins-head">
        <div>
          <div class="micro-kicker">{html.escape(t_py("wins_kicker"))}</div>
          <h2 class="wins-title">{html.escape(t_py("wins_title"))}</h2>
          <div class="wins-sub">{html.escape(wins_sub_txt)}</div>
        </div>
        <time class="wins-date" datetime="{html.escape(latest_cl.get('timestamp') or meta['last_updated_utc'])}">{html.escape(latest_cl.get('date') or '')}</time>
      </div>
      <div class="wins-grid">{wins_cards_html}</div>
      <details id="changelog-details" class="tech-log-details">
        <summary class="tech-log-summary"><span>{html.escape(t_py("tech_log_summary"))}</span><span class="faq-chev" aria-hidden="true">+</span></summary>
        <div class="tech-log-body">
          {f'<span class="brief-delta">{html.escape(latest_delta_txt)}</span>' if latest_delta_txt else ''}
          {f'<div class="brief-title" style="margin:0">{html.escape(latest_title_txt)}</div>' if latest_title_txt else ''}
          <ul class="brief-list">{brief_items_html}</ul>
          <div class="brief-prev">
            <span class="brief-prev-lbl">{html.escape(t_py("brief_earlier"))}</span>
            <div class="ticker-scroll" id="ticker-scroll">{prev_ticker_html}</div>
          </div>
        </div>
      </details>
    </section>

    <section class="overall-card" style="margin-top:0">
      <div class="overall-top">
        <div>
          <div class="micro-kicker">{html.escape(t_py("overall_kicker_v2"))}</div>
          <div class="giant-pct">{fast_mw_res["score"]:.1f}<span>/100</span></div>
          <p class="leader-line" id="leader-line">{leader_html}</p>
        </div>
        <div class="stat-tiles">
          <div class="stat-tile"><div class="stat-val">{fast_mw_res["score"]:.1f} · {html.escape(fast_mw_res["grade"])}</div><div class="stat-lbl">{html.escape(t_py("stat_mw_leader"))}</div></div>
          <div class="stat-tile"><div class="stat-val">{native_mw_res["score"]:.1f} · {html.escape(native_mw_res["grade"])}</div><div class="stat-lbl">{html.escape(t_py("stat_best_native"))}</div></div>
          <div class="stat-tile"><div class="stat-val">{main_ports_n}</div><div class="stat-lbl" data-i18n="stat_active_verified">{html.escape(t_py("stat_active_verified"))}</div></div>
          <div class="stat-tile"><div class="stat-val">{len(mac_tests)}</div><div class="stat-lbl" data-i18n="stat_audited_runs">{html.escape(t_py("stat_audited_runs"))}</div></div>
        </div>
      </div>

      <div class="bar-mode-bar">
        <div class="bar-mode-toggle" role="group" aria-label="Progress bar scale">
          <button type="button" class="bar-mode-btn" data-bar-mode="full">{html.escape(t_py("bar_mode_full"))}</button>
          <button type="button" class="bar-mode-btn is-active" data-bar-mode="zoom">{html.escape(t_py("bar_mode_zoom"))}</button>
        </div>
      </div>

      <div class="bar-views-wrap" data-active-view="zoom">
        <div class="bar-view bar-view-full">
          <div class="bar-track-block">
            <div class="bar-track-head">
              <span class="bar-track-title">{html.escape(t_py("bar_fast_title"))}</span>
              <span class="bar-track-pct" style="color:var(--orange)">{fast_mw_res['score']:.1f}/100 · {html.escape(fast_mw_res['grade'])}</span>
            </div>
            <div class="bar-stage">
              <div class="bar-pins">
                <svg class="pin-connectors" viewBox="0 0 1000 30" preserveAspectRatio="none" fill="none" stroke-opacity="0.74" stroke-width="1.4" stroke-dasharray="3 3">{fast_lines_svg}</svg>
                {fast_dots_str}
                {fast_pins_html}
              </div>
              <div class="master-track">
                <div class="master-fill" style="width:{fast_mw_res['score']:.1f}%;background:var(--grad-warm)" data-width="{fast_mw_res['score']:.1f}%"></div>
                <div class="master-ticks">
                  <span class="master-tick" style="left:18%"></span>
                  <span class="master-tick" style="left:30%"></span>
                  <span class="master-tick" style="left:50%"></span>
                  <span class="master-tick" style="left:70%"></span>
                  <span class="master-tick" style="left:85%"></span>
                </div>
              </div>
            </div>
          </div>

          <div class="bar-track-block">
            <div class="bar-track-head">
              <span class="bar-track-title">{html.escape(t_py("bar_native_title"))}</span>
              <span class="bar-track-pct">{native_mw_res['score']:.1f}/100 · {html.escape(native_mw_res['grade'])}</span>
            </div>
            <div class="bar-stage">
              <div class="bar-pins">
                <svg class="pin-connectors" viewBox="0 0 1000 30" preserveAspectRatio="none" fill="none" stroke-opacity="0.74" stroke-width="1.4" stroke-dasharray="3 3">{nat_lines_svg}</svg>
                {nat_dots_str}
                {nat_pins_html}
              </div>
              <div class="master-track">
                <div class="master-fill" style="width:{native_mw_res['score']:.1f}%" data-width="{native_mw_res['score']:.1f}%"></div>
                <div class="master-ticks">
                  <span class="master-tick" style="left:18%"></span>
                  <span class="master-tick" style="left:30%"></span>
                  <span class="master-tick" style="left:50%"></span>
                  <span class="master-tick" style="left:70%"></span>
                  <span class="master-tick" style="left:85%"></span>
                </div>
              </div>
              <div class="milestone-row mw-ticks">
                <div class="ms-item"><span class="ms-pct">0</span><span class="ms-name"><i class="ms-dot"></i><span>{html.escape(t_py("ms_groundwork"))}</span></span></div>
                <div class="ms-item"><span class="ms-pct">18</span><span class="ms-name"><i class="ms-dot"></i><span>{html.escape(t_py("mw_tick_menu"))}</span></span></div>
                <div class="ms-item"><span class="ms-pct">30</span><span class="ms-name"><i class="ms-dot"></i><span>{html.escape(t_py("ms_playable"))}</span></span></div>
                <div class="ms-item"><span class="ms-pct">50</span><span class="ms-name"><i class="ms-dot"></i><span>{html.escape(t_py("mw_tick_tuned"))}</span></span></div>
                <div class="ms-item"><span class="ms-pct">70</span><span class="ms-name"><i class="ms-dot"></i><span>{html.escape(t_py("mw_tick_smooth30"))}</span></span></div>
                <div class="ms-item"><span class="ms-pct">85</span><span class="ms-name"><i class="ms-dot"></i><span>{html.escape(t_py("mw_tick_4k_arm64"))}</span></span></div>
                <div class="ms-item ms-end"><span class="ms-pct">100</span><span class="ms-name"><i class="ms-dot"></i><span>{html.escape(t_py("mw_tick_60fps"))}</span></span></div>
              </div>
            </div>
          </div>
        </div>

        <div class="bar-view bar-view-zoom">
          <div class="bar-track-block">
            <div class="bar-track-head">
              <span class="bar-track-title">{html.escape(t_py("bar_fast_title"))}</span>
              <span class="bar-track-pct" style="color:var(--orange)">{fast_mw_res['score']:.1f}/100 · {html.escape(fast_mw_res['grade'])}</span>
            </div>
            <div class="bar-stage">
              <div class="bar-pins">
                <svg class="pin-connectors" viewBox="0 0 1000 30" preserveAspectRatio="none" fill="none" stroke-opacity="0.74" stroke-width="1.4" stroke-dasharray="3 3">{fast_lines_zoom}</svg>
                {fast_dots_zoom}
                {fast_pins_zoom}
              </div>
              <div class="master-track">
                <div class="master-fill" style="width:{fast_zoom_fill:.1f}%;background:var(--grad-warm)" data-width="{fast_zoom_fill:.1f}%"></div>
                <div class="master-ticks">
                  <span class="master-tick" style="left:20%"></span>
                  <span class="master-tick" style="left:40%"></span>
                  <span class="master-tick" style="left:60%"></span>
                  <span class="master-tick" style="left:70%"></span>
                  <span class="master-tick" style="left:80%"></span>
                </div>
              </div>
            </div>
          </div>

          <div class="bar-track-block">
            <div class="bar-track-head">
              <span class="bar-track-title">{html.escape(t_py("bar_native_title"))}</span>
              <span class="bar-track-pct">{native_mw_res['score']:.1f}/100 · {html.escape(native_mw_res['grade'])}</span>
            </div>
            <div class="bar-stage">
              <div class="bar-pins">
                <svg class="pin-connectors" viewBox="0 0 1000 30" preserveAspectRatio="none" fill="none" stroke-opacity="0.74" stroke-width="1.4" stroke-dasharray="3 3">{nat_lines_zoom}</svg>
                {nat_dots_zoom}
                {nat_pins_zoom}
              </div>
              <div class="master-track">
                <div class="master-fill" style="width:{nat_zoom_fill:.1f}%" data-width="{nat_zoom_fill:.1f}%"></div>
                <div class="master-ticks">
                  <span class="master-tick" style="left:20%"></span>
                  <span class="master-tick" style="left:40%"></span>
                  <span class="master-tick" style="left:60%"></span>
                  <span class="master-tick" style="left:70%"></span>
                  <span class="master-tick" style="left:80%"></span>
                </div>
              </div>
              <div class="milestone-row ms-zoom-mw">
                <div class="ms-item"><span class="ms-pct">50</span><span class="ms-name"><i class="ms-dot"></i><span>{html.escape(t_py("mw_tick_tuned"))}</span></span></div>
                <div class="ms-item"><span class="ms-pct">60</span></div>
                <div class="ms-item"><span class="ms-pct">70</span><span class="ms-name"><i class="ms-dot"></i><span>{html.escape(t_py("mw_tick_smooth30"))}</span></span></div>
                <div class="ms-item"><span class="ms-pct">80</span></div>
                <div class="ms-item"><span class="ms-pct">85</span><span class="ms-name"><i class="ms-dot"></i><span>{html.escape(t_py("mw_tick_4k_arm64"))}</span></span></div>
                <div class="ms-item ms-end"><span class="ms-pct">100</span><span class="ms-name"><i class="ms-dot"></i><span>{html.escape(t_py("mw_tick_60fps"))}</span></span></div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
{v21_preview_banner_html}
    <section class="section-block" id="leaderboard">
      <span id="fast-race" class="sr-anchor" aria-hidden="true"></span>
      <span id="native-race" class="sr-anchor" aria-hidden="true"></span>
      <div class="micro-kicker" style="margin-bottom:8px">{html.escape(t_py("bp_kicker"))}</div>
      <div class="bp-strip" id="best-pick-strip" aria-label="{html.escape(t_py('bp_kicker'))}">{best_picks_html}</div>
      <div class="sec-head">
        <div>
          <div class="micro-kicker">{html.escape(t_py("lb_kicker"))}</div>
          <h2 class="sec-title">{html.escape(t_py("lb_title"))}</h2>
          <p class="sec-sub">{html.escape(t_py("lb_sub"))}</p>
        </div>
        <div class="controls">
          <div class="seg-pills" role="group" aria-label="Architecture genetics filter">
            <button type="button" class="seg-btn active" data-gen-filter="all" aria-pressed="true">{html.escape(t_py("filter_all"))}</button>
            <button type="button" class="seg-btn" data-gen-filter="zerowine" aria-pressed="false">{html.escape(t_py("gen_filter_zerowine"))}</button>
            <button type="button" class="seg-btn" data-gen-filter="hybrid" aria-pressed="false">{html.escape(t_py("gen_filter_hybrid"))}</button>
            <button type="button" class="seg-btn" data-gen-filter="d3dmetal" aria-pressed="false">{html.escape(t_py("gen_filter_d3dmetal"))}</button>
            <button type="button" class="seg-btn" data-gen-filter="16gb" aria-pressed="false">{html.escape(t_py("gen_filter_16gb"))}</button>
            <button type="button" class="seg-btn" data-gen-filter="m1m2" aria-pressed="false">{html.escape(t_py("gen_filter_m1m2"))}</button>
          </div>
          <select id="sort-select" class="sort-select" aria-label="Sort projects">
            <option value="mw">{html.escape(t_py("sort_mw"))}</option>
            <option value="fps">{html.escape(t_py("sort_fps"))}</option>
            <option value="name">{html.escape(t_py("sort_name"))}</option>
          </select>
        </div>
      </div>
      <div id="leaderboard-main" class="race-list">{main_cards_html}</div>
      <details id="more-ports-fold" class="lb-fold">
        <summary><span id="more-ports-summary-txt">{html.escape(more_summary_txt)}</span><span class="faq-chev" aria-hidden="true">+</span></summary>
        <div class="lb-fold-body">
          <div id="more-ports-list" class="race-list">{more_cards_html}</div>
          <details id="archived-ports-fold" class="lb-fold-nested">
            <summary><span id="archived-ports-summary-txt">{html.escape(archived_summary_txt)}</span><span class="faq-chev" aria-hidden="true">+</span></summary>
            <div class="lb-fold-body">
              <div id="archived-ports-list" class="race-list">{archived_cards_html}</div>
            </div>
          </details>
        </div>
      </details>
    </section>
{breakthroughs_section_html}{launcher_section_html}
    <section class="section-block" id="mac-tests">
      <div class="sec-head">
        <div>
          <div class="micro-kicker">{html.escape(t_py("mt_kicker"))}</div>
          <h2 class="sec-title">{html.escape(t_py("mt_title"))}</h2>
          <p class="sec-sub">{html.escape(t_py("mt_sub"))}</p>
        </div>
        <div class="controls">
          <div class="seg-pills">
            <button class="seg-btn active" data-mt-family="all">{html.escape(t_py("filter_all"))}</button>
            <button class="seg-btn" data-mt-family="m1">M1</button>
            <button class="seg-btn" data-mt-family="m2">M2</button>
            <button class="seg-btn" data-mt-family="m3">M3</button>
            <button class="seg-btn" data-mt-family="m4">M4</button>
            <button class="seg-btn" data-mt-family="m5">M5</button>
            <button class="seg-btn" data-mt-family="m6">M6</button>
          </div>
          <div class="seg-pills">
            <button class="seg-btn active" data-mt-track="all">{html.escape(t_py("mt_track_all"))}</button>
            <button class="seg-btn" data-mt-track="native">{html.escape(t_py("mt_track_native"))}</button>
            <button class="seg-btn" data-mt-track="fast_track">{html.escape(t_py("mt_track_fast"))}</button>
          </div>
          <div class="seg-pills" role="group" aria-label="Workload filter">
            <button type="button" class="seg-btn active" data-mt-wl="all" aria-pressed="true">{html.escape(t_py("wl_all"))}</button>
            <button type="button" class="seg-btn" data-mt-wl="std" aria-pressed="false">{html.escape(t_py("wl_std"))}</button>
            <button type="button" class="seg-btn" data-mt-wl="open" aria-pressed="false">{html.escape(t_py("wl_open"))}</button>
            <button type="button" class="seg-btn" data-mt-wl="endurance" aria-pressed="false">{html.escape(t_py("wl_endurance"))}</button>
          </div>
          <input id="mt-search" class="sort-select" type="search" placeholder="{html.escape(t_py('mt_search_ph'))}" aria-label="{html.escape(t_py('mt_search_ph'))}" style="min-width:175px">
          <a class="rc-btn" href="{asset_prefix}bench/">{html.escape(t_py("mt_bench_cta"))}</a>
          <a class="mt-cta" href="{choose_issue}" target="_blank" rel="noopener" data-mw-kpi="submit-benchmark">{html.escape(t_py("mt_cta"))}</a>
        </div>
      </div>

      <div class="hw-table-wrap">
        <table class="hw-table mt-table">
          <thead>
            <tr>
              <th scope="col">{html.escape(t_py("mt_col_mac"))}</th>
              <th scope="col" data-mt-sort="ram_gb">{html.escape(t_py("mt_col_ram"))}</th>
              <th scope="col">{html.escape(t_py("mt_col_project"))}</th>
              <th scope="col">{html.escape(t_py("mt_col_stack"))}</th>
              <th scope="col" data-mt-sort="fps_sort">{html.escape(t_py("mt_col_fps"))}</th>
              <th scope="col">{html.escape(t_py("mt_col_status"))}</th>
              <th scope="col">{html.escape(t_py("mt_col_notes"))}</th>
              <th scope="col">{html.escape(t_py("mt_col_source"))}</th>
            </tr>
          </thead>
          <tbody id="mt-tbody">{mt_rows_html}</tbody>
        </table>
        <div id="mt-more-wrap" class="mt-more-wrap" style="display:{"block" if mt_needs_more else "none"}">
          <button id="mt-more-btn" class="mt-more-btn" type="button">{html.escape(mt_more_txt)}</button>
        </div>
      </div>
      <div class="mt-hub-links"><span>{html.escape(t_py("mt_guides_label"))}</span> <a class="mc-hub-pill" href="{asset_prefix}compare/">{html.escape(t_py("nav_compare"))}</a> · <a class="mc-hub-pill" href="{asset_prefix}16gb/">16 GB</a> · <a href="{asset_prefix}m1/">M1</a> · <a href="{asset_prefix}m2/">M2</a> · <a href="{asset_prefix}m3/">M3</a> · <a href="{asset_prefix}m4/">M4</a> · <a href="{asset_prefix}m5/">M5</a> · <a href="{asset_prefix}m6/">M6</a></div>
    </section>

    <section class="section-block" id="pc-ceiling" style="margin-top:26px">
      <details class="sec-fold">
        <summary class="sec-fold-summary">
          <div>
            <div class="sec-fold-title">{html.escape(pc_ps5_fold_summary)}</div>
            <div class="sec-fold-sub">{html.escape(t_py("fold_pc_ps5_sub"))}</div>
          </div>
          <span class="faq-chev" aria-hidden="true">+</span>
        </summary>
        <div class="sec-fold-body">
          <div class="dashed-head">
            <h2 class="dashed-title">{html.escape(t_py("pc_title"))}</h2>
            <p class="dashed-sub" id="pc-sub">{html.escape(pc_sub_text)}</p>
          </div>
          <div class="mini-grid" id="pc-grid">{pc_cards_html}</div>
          <div id="ps5-watch" style="margin-top:24px;padding-top:20px;border-top:1px dashed var(--border-strong)">
            <div class="dashed-head">
              <h2 class="dashed-title">{html.escape(t_py("ps5_title"))}</h2>
              <p class="dashed-sub">{html.escape(t_py("ps5_sub"))}</p>
            </div>
            <div class="mini-grid" id="ps5-grid">{ps5_cards_html}</div>
          </div>
        </div>
      </details>
    </section>

    <section class="section-block" id="hardware" style="margin-top:18px">
      <details class="sec-fold">
        <summary class="sec-fold-summary">
          <div>
            <div class="micro-kicker">{html.escape(t_py("hw_kicker"))}</div>
            <h2 class="sec-fold-title">{html.escape(t_py("hw_title"))}</h2>
            <div class="sec-fold-sub">{html.escape(t_py("fold_hw_sub"))}</div>
          </div>
          <span class="faq-chev" aria-hidden="true">+</span>
        </summary>
        <div class="sec-fold-body">
          <div class="sec-head" style="margin-bottom:14px">
            <p class="sec-sub" style="margin:0">{html.escape(t_py("hw_sub"))}</p>
            <div class="seg-pills">
              <button class="seg-btn active" data-hw-filter="all">{html.escape(t_py("hw_filter_all"))}</button>
              <button class="seg-btn" data-hw-filter="console">{html.escape(t_py("hw_filter_console"))}</button>
              <button class="seg-btn" data-hw-filter="m1">{html.escape(t_py("hw_filter_m1"))}</button>
              <button class="seg-btn" data-hw-filter="m2m3">{html.escape(t_py("hw_filter_m2m3"))}</button>
              <button class="seg-btn" data-hw-filter="m4">{html.escape(t_py("hw_filter_m4"))}</button>
              <button class="seg-btn" data-hw-filter="m5m6">{html.escape(t_py("hw_filter_m5m6"))}</button>
            </div>
          </div>

          <div class="hw-thresholds">
            <div class="hw-th"><div class="hw-th-v" style="color:var(--red)">{html.escape(t_py("hw_th1_v"))}</div><div class="hw-th-l">{html.escape(t_py("hw_th1_l"))}</div></div>
            <div class="hw-th"><div class="hw-th-v" style="color:var(--gold)">{html.escape(t_py("hw_th2_v"))}</div><div class="hw-th-l">{html.escape(t_py("hw_th2_l"))}</div></div>
            <div class="hw-th"><div class="hw-th-v" style="color:var(--pink)">{html.escape(t_py("hw_th3_v"))}</div><div class="hw-th-l">{html.escape(t_py("hw_th3_l"))}</div></div>
            <div class="hw-th"><div class="hw-th-v" style="color:var(--purple)">{html.escape(t_py("hw_th4_v"))}</div><div class="hw-th-l">{html.escape(t_py("hw_th4_l"))}</div></div>
          </div>

          <div class="hw-table-wrap">
            <table class="hw-table">
              <thead>
                <tr>
                  <th scope="col">{html.escape(t_py("hw_col_platform"))}</th>
                  <th scope="col">{html.escape(t_py("hw_col_cpugpu"))}</th>
                  <th scope="col" data-sort="tflops">{html.escape(t_py("hw_col_tflops"))}</th>
                  <th scope="col" data-sort="ram_gb">{html.escape(t_py("hw_col_memory"))}</th>
                  <th scope="col" data-sort="bw">{html.escape(t_py("hw_col_bw"))}</th>
                  <th scope="col">{html.escape(t_py("hw_col_rtmesh"))}</th>
                  <th scope="col">{html.escape(t_py("hw_col_simd"))}</th>
                  <th scope="col">{html.escape(t_py("hw_col_verdict"))}</th>
                </tr>
              </thead>
              <tbody id="hw-tbody">{hw_rows_html}</tbody>
            </table>
          </div>
        </div>
      </details>
      <div class="pb-teaser">
        <div class="pb-teaser-main">
          <div class="pb-teaser-kicker">APPLE SILICON PORTING PLAYBOOK · {html.escape(pb_ver)} (SCHEMA v{html.escape(pb_schema)} · EN)</div>
          <div class="pb-teaser-title">{html.escape(t_py("pb_teaser_title"))}</div>
          <div class="pb-teaser-desc">{html.escape(pb_teaser_desc)}</div>
        </div>
        <div class="pb-teaser-actions">
          <a class="hero-cta glow pb-teaser-link" href="{asset_prefix}playbook/">{html.escape(t_py("pb_open"))}</a>
          <a class="hero-cta" href="{asset_prefix}playbook.md" target="_blank" rel="noopener" data-mw-kpi="pb-raw">{html.escape(t_py("pb_raw"))}</a>
          <a class="hero-cta" href="{asset_prefix}playbook.json" target="_blank" rel="noopener" data-mw-kpi="pb-raw">JSON ↗</a>
        </div>
      </div>
    </section>

    <section class="section-block" id="scoring" style="margin-top:18px">
      <details class="sec-fold">
        <summary class="sec-fold-summary">
          <div>
            <div class="micro-kicker">{html.escape(t_py("sc_kicker"))}</div>
            <h2 class="sec-fold-title">{html.escape(t_py("mw_why_heading"))}</h2>
            <div class="sec-fold-sub">{html.escape(t_py("fold_scoring_sub"))}</div>
          </div>
          <span class="faq-chev" aria-hidden="true">+</span>
        </summary>
        <div class="sec-fold-body">
          <div class="mw-why-box">
            <h3 class="mw-why-title">{html.escape(t_py("mw_why_title"))}</h3>
            <p class="mw-why-desc">{html.escape(t_py("mw_why_desc"))}</p>
            <div class="mw-pillars-grid">
              <div class="mw-pillar-card"><strong>{html.escape(t_py("mw_p1_t"))}</strong><span>{html.escape(t_py("mw_p1_d"))}</span></div>
              <div class="mw-pillar-card"><strong>{html.escape(t_py("mw_p2_t"))}</strong><span>{html.escape(t_py("mw_p2_d"))}</span></div>
              <div class="mw-pillar-card"><strong>{html.escape(t_py("mw_p3_t"))}</strong><span>{html.escape(t_py("mw_p3_d"))}</span></div>
              <div class="mw-pillar-card"><strong>{html.escape(t_py("mw_p4_t"))}</strong><span>{html.escape(t_py("mw_p4_d"))}</span></div>
              <div class="mw-pillar-card"><strong>{html.escape(t_py("mw_p5_t"))}</strong><span>{html.escape(t_py("mw_p5_d"))}</span></div>
              <div class="mw-pillar-card"><strong>{html.escape(t_py("mw_p6_t"))}</strong><span>{html.escape(t_py("mw_p6_d"))}</span></div>
            </div>
          </div>

          <div class="mw-why-box" id="scoring-v21">
            <h3 class="mw-why-title">{html.escape(t_py("mw_v21_sc_title"))}</h3>
            <p class="mw-why-desc">{html.escape(t_py("mw_v21_sc_desc"))}</p>
            <div class="mw-pillars-grid">
              <div class="mw-pillar-card"><strong>{html.escape(t_py("mw_v21_r1_t"))}</strong><span>{html.escape(t_py("mw_v21_r1_d"))}</span></div>
              <div class="mw-pillar-card"><strong>{html.escape(t_py("mw_v21_r2_t"))}</strong><span>{html.escape(t_py("mw_v21_r2_d"))}</span></div>
              <div class="mw-pillar-card"><strong>{html.escape(t_py("mw_v21_r3_t"))}</strong><span>{html.escape(t_py("mw_v21_r3_d"))}</span></div>
            </div>
            <div class="micro-kicker" style="margin:14px 0 8px">{html.escape(t_py("mw_v21_cat_head"))}</div>
            <div class="mw-pillars-grid">
              <div class="mw-pillar-card"><strong>{html.escape(t_py("mw_v21_c1_t"))}</strong><span>{html.escape(t_py("mw_v21_c1_d"))}</span></div>
              <div class="mw-pillar-card"><strong>{html.escape(t_py("mw_v21_c2_t"))}</strong><span>{html.escape(t_py("mw_v21_c2_d"))}</span></div>
              <div class="mw-pillar-card"><strong>{html.escape(t_py("mw_v21_c3_t"))}</strong><span>{html.escape(t_py("mw_v21_c3_d"))}</span></div>
            </div>
          </div>

          <details class="faq-item" id="scoring-v22-beta" style="margin-bottom:16px">
            <summary class="faq-summary"><h3 class="faq-q">{html.escape(t_py("v22_sc_title"))}</h3><span class="faq-chev" aria-hidden="true">+</span></summary>
            <div class="faq-a">
              <p>{html.escape(t_py("v22_sc_p1"))}</p>
              <p>{html.escape(t_py("v22_sc_p2"))} <a href="{gh_url}/issues" target="_blank" rel="noopener">{html.escape(t_py("v22_sc_feedback"))}</a></p>
            </div>
          </details>

          <div class="scoring-grid">
            <div class="scoring-card">
              <div class="micro-kicker">{html.escape(t_py("sc_pre_kicker"))}</div>
              <h3 class="sc-head-title">{html.escape(t_py("sc_pre_title"))}</h3>
              <div class="sc-list">
                <div class="sc-row"><div class="sc-pct">0–10</div><div><div class="sc-title">{html.escape(t_py("sc_0_title"))}</div><div class="sc-desc">{html.escape(t_py("sc_0_desc"))}</div></div></div>
                <div class="sc-row"><div class="sc-pct">10</div><div><div class="sc-title">{html.escape(t_py("sc_10_title"))}</div><div class="sc-desc">{html.escape(t_py("sc_10_desc"))}</div></div></div>
                <div class="sc-row"><div class="sc-pct">20</div><div><div class="sc-title">{html.escape(t_py("sc_20_title"))}</div><div class="sc-desc">{html.escape(t_py("sc_20_desc"))}</div></div></div>
                <div class="sc-row"><div class="sc-pct">30</div><div><div class="sc-title">{html.escape(t_py("sc_30_title"))}</div><div class="sc-desc">{html.escape(t_py("sc_30_desc"))}</div></div></div>
                <div class="sc-row"><div class="sc-pct">40</div><div><div class="sc-title">{html.escape(t_py("sc_40_title"))}</div><div class="sc-desc">{html.escape(t_py("sc_40_desc"))}</div></div></div>
                <div class="sc-row"><div class="sc-pct">50</div><div><div class="sc-title">{html.escape(t_py("sc_50_title"))}</div><div class="sc-desc">{html.escape(t_py("sc_50_desc"))}</div></div></div>
              </div>
              <div class="sc-gw-strip">
                <div class="sc-gw-strip-lbl">{html.escape(t_py("sc_gw_strip_title"))}</div>
                <div class="sc-gw-pills">
                  <span class="sc-gw-pill"><span>{html.escape(t_py("sc_gw_p_loader"))}</span><strong>2.0</strong></span>
                  <span class="sc-gw-pill"><span>{html.escape(t_py("sc_gw_p_shader"))}</span><strong>2.8</strong></span>
                  <span class="sc-gw-pill"><span>{html.escape(t_py("sc_gw_p_gfx"))}</span><strong>3.2</strong></span>
                  <span class="sc-gw-pill"><span>{html.escape(t_py("sc_gw_p_proven"))}</span><strong>2.0</strong></span>
                </div>
              </div>
            </div>

            <div class="scoring-card">
              <div class="micro-kicker">{html.escape(t_py("sc_post_kicker"))}</div>
              <h3 class="sc-head-title">{html.escape(t_py("sc_post_title"))}</h3>
              <div class="sc-formula">{html.escape(t_py("sc_formula_txt"))}</div>
              <div class="sc-track-grid">
                <div class="sc-track-card"><strong>{html.escape(t_py("sc_t_story_t"))}</strong><span>{html.escape(t_py("sc_t_story_d"))}</span></div>
                <div class="sc-track-card"><strong>{html.escape(t_py("sc_t_render_t"))}</strong><span>{html.escape(t_py("sc_t_render_d"))}</span></div>
                <div class="sc-track-card"><strong>{html.escape(t_py("sc_t_perf_t"))}</strong><span>{html.escape(t_py("sc_t_perf_d"))}</span></div>
                <div class="sc-track-card"><strong>{html.escape(t_py("sc_t_stab_t"))}</strong><span>{html.escape(t_py("sc_t_stab_d"))}</span></div>
              </div>
              <div class="sc-policy">
                <p>{html.escape(t_py("sc_policy_ceiling"))}</p>
                <p><span>{html.escape(t_py("sc_policy_verify_pre"))}</span> <a href="{bench_issue}" target="_blank" rel="noopener" data-mw-kpi="submit-benchmark">{html.escape(t_py("sc_policy_link"))}</a> <span>{html.escape(t_py("sc_policy_verify_post"))}</span></p>
              </div>
            </div>
          </div>
        </div>
      </details>
    </section>

    {faq_html}
  </main>

  <footer class="footer">
    <div class="footer-inner">
      <div>
        <div>{html.escape(t_py("footer_disclaimer"))}</div>
        <div style="margin-top:4px"><span>{html.escape(t_py("footer_photo"))}</span> · <span>{html.escape(t_py("footer_updated"))}</span> <time datetime="{html.escape(meta['last_updated_utc'])}">{html.escape(meta["last_updated_utc"])}</time> · <span>{html.escape(t_py("footer_day_lbl"))}</span> <span id="cd-d">{days:02d}</span></div>
      </div>
      <div class="footer-links">
        <a href="{gh_url}/blob/main/{meta['latest_audit']}" target="_blank" rel="noopener">{html.escape(t_py("footer_audit"))}</a>
        <a href="{bench_issue}" target="_blank" rel="noopener" data-mw-kpi="submit-benchmark">{html.escape(t_py("footer_submit"))}</a>
        <a href="{suggest_issue}" target="_blank" rel="noopener">{html.escape(t_py("footer_suggest"))}</a>
        <a href="{asset_prefix}feed.xml">{html.escape(t_py("footer_feed"))}</a>
        <a href="{asset_prefix}api/v1/latest.json">API</a>
        <a href="{asset_prefix}latest.txt">latest.txt</a>
        <a href="{gh_url}" target="_blank" rel="noopener">GitHub</a>
      </div>
    </div>
  </footer>

  <div id="pin-popover" class="pin-popover" aria-hidden="true"></div>
  <script src="{asset_prefix}data-{lang}.js?v={data_ver}" defer></script>
  <script src="{asset_prefix}app.js?v={app_ver}" defer></script>
  <script type="application/ld+json">{jsonld_str}</script>
</body>
</html>
"""
    html_out = re.sub(r"\n[ \t]+", "\n", html_out)
    return html_out, data_js_text, data_tests_js_text


CHIP_HUBS = ("m1", "m2", "m3", "m4", "m5", "m6")
CHIP_PROFILES = {
    "m1": {
        "short": "M1",
        "title": "Apple M1 / M1 Pro / M1 Max / M1 Ultra",
        "hw_rt": False,
        "mesh": False,
        "arch": "Apple7 GPU · 32-lane SIMD (Wave32) · No HW Ray Tracing or Mesh Shaders",
        "ram_guidance": "16 GB unified RAM is a tight Series S limit (best audited 16 GB run: {best_16_run}), whereas 32-64 GB M1 Max systems provide comfortable headroom across {tests_n} audited M1 runs led by {best_run}. Active Apple7 options include ForjaVI, ZverDVD M1 Max, 3r1-MetalBridge, MacBox GDK, and Pure ARM64 {native_leader}.",
        "faq": [
            ("Can Apple M1 / M1 Pro / M1 Max run VI / Leonida console builds?", "Yes, with memory caveats: 16 GB M1 Macs sit at a tight Series S limit (best audited 16 GB run: {best_16_run}), while 32-64 GB M1 Max configurations avoid heavy swap across {tests_n} audited M1 runs led by {best_run}."),
            ("What hardware limitations affect Apple M1 GPUs?", "M1 (Apple7) GPUs lack hardware Ray Tracing and hardware Mesh Shaders, and execute 32-lane SIMD (Wave32) compared to RDNA2 Wave64 on Xbox Series and PS5, increasing shader translation overhead."),
            ("Which active stack works best on M1 Macs right now?", "Active Apple7 options include ForjaVI, ZverDVD M1 Max, 3r1-MetalBridge, {fast_leader}, and Pure ARM64 {native_leader} without Wine or Rosetta 2 overhead."),
        ],
    },
    "m2": {
        "short": "M2",
        "title": "Apple M2 / M2 Pro / M2 Max / M2 Ultra",
        "hw_rt": False,
        "mesh": False,
        "arch": "Apple8 GPU · 32-lane SIMD (Wave32) · No HW Ray Tracing or Mesh Shaders",
        "ram_guidance": "16 GB sits at the tight Series S limit while 24 GB is the practical floor and 32-64+ GB provides full headroom ({tests_n} audited M2 runs led by {best_run}). Active M2 stacks are led by ForjaVI Apple8 fixes, {fast_leader}, and Pure ARM64 {native_leader}.",
        "faq": [
            ("How does Apple M2 / M2 Pro / M2 Max perform with VI / Leonida?", "Across {tests_n} audited M2 runs led by {best_run}, active stacks on M2 Pro/Max are led by ForjaVI Apple8 fixes, {fast_leader}, and zero-Wine Pure ARM64 {native_leader}."),
            ("Does Apple M2 have hardware Ray Tracing or Mesh Shaders?", "No. Hardware Ray Tracing and hardware Mesh Shaders arrived with Apple M3; M2 (Apple8) shares M1's lack of both hardware units alongside Wave32 SIMD width."),
            ("How much unified RAM is recommended on an M2 Mac?", "16 GB is a tight Series S limit (best 16 GB run: {best_16_run}); 24 GB is the practical floor, while 32-64+ GB avoids swap pressure for sustained world sessions."),
        ],
    },
    "m3": {
        "short": "M3",
        "title": "Apple M3 / M3 Pro / M3 Max / M3 Ultra",
        "hw_rt": True,
        "mesh": True,
        "arch": "Apple9 GPU · Hardware Ray Tracing + Mesh Shaders · Dynamic Caching · Wave32",
        "ram_guidance": "M3 is the architectural cutoff for HW RT, Mesh Shaders, and Dynamic Caching. 18 GB systems hit swap in the 3D world while 36-48+ GB provides clean headroom ({tests_n} audited M3 runs led by {best_run}). Active stacks include {fast_pair_m3}, ScarlettMac Direct Metal Preview, MetalX, and Pure ARM64 {native_leader}.",
        "faq": [
            ("Why is Apple M3 an important cutoff for Apple Silicon ports?", "M3 (Apple9) is the first Apple Silicon generation with hardware-accelerated Ray Tracing, hardware Mesh Shaders, and Dynamic Caching alongside Wave32 SIMD, unlocking cleaner console mesh and RT passes than M1/M2."),
            ("Can an 18 GB M3 Pro run the 3D world?", "Yes, tuned Series S runs such as {best_16_run} reach the 3D world on 16-18 GB Macs, though swap limits frame rate compared to 36-48+ GB M3 Pro/Max configurations."),
            ("Which active stacks perform best on M3 Pro, M3 Max, and M3 Ultra?", "Across {tests_n} audited M3 runs led by {best_run}, active options include {fast_pair_m3}, ScarlettMac Direct Metal Preview, MetalX, and Pure ARM64 {native_leader}."),
        ],
    },
    "m4": {
        "short": "M4",
        "title": "Apple M4 / M4 Pro / M4 Max",
        "hw_rt": True,
        "mesh": True,
        "arch": "Apple9+ GPU · Hardware Ray Tracing + Mesh Shaders · High Memory Bandwidth · Wave32",
        "ram_guidance": "16 GB M4 runs tuned Series S builds ({best_16_run}), while 24-128 GB M4 Pro/Max delivers strong memory-bandwidth headroom ({tests_n} audited M4 runs led by {best_run}). Fast Track is led by {fast_pair_comma}, and larp-macos 4K HW RT, with Pure ARM64 led by {native_leader}.",
        "faq": [
            ("Does VI / Leonida run on a 16 GB Apple M4 Mac?", "Yes on Series S: tuned 16 GB builds (best 16 GB run: {best_16_run}) avoid out-of-memory crashes on 16 GB unified memory."),
            ("What FPS do M4 Pro and M4 Max achieve?", "Across {tests_n} audited M4 runs led by {best_run}, 24-128 GB M4 Pro and M4 Max configurations sustain higher native frame rates without swap bottlenecks."),
            ("Which active stack is best on Apple M4 right now?", "Fast Track is led by {fast_pair_comma}, and larp-macos 4K HW RT on 24-128 GB M4 Pro/Max, while Pure ARM64 is led by {native_leader}."),
        ],
    },
    "m5": {
        "short": "M5",
        "title": "Apple M5 / M5 Pro / M5 Max",
        "hw_rt": True,
        "mesh": True,
        "arch": "Apple10 GPU · Gen 3 Hardware Ray Tracing + Mesh Shaders · Wave32",
        "ram_guidance": "16 GB M5 handles tuned Series S runs ({best_16_run}), 24 GB is the practical floor, and 48-128 GB M5 Pro/Max unlocks full Series X headroom ({tests_n} audited M5 runs led by {best_run}). Fast Track is led by {fast_pair_and}, with Pure ARM64 led by {native_leader}.",
        "faq": [
            ("What is the fastest audited performance on Apple M5 / M5 Pro / M5 Max?", "Across {tests_n} audited M5 runs led by {best_run}, Fast Track builds led by {fast_pair_and} deliver the highest native frame rates on Apple10 GPUs."),
            ("How do Pure ARM64 (zero Wine / zero Rosetta) ports run on M5?", "Pure ARM64 builds led by {native_leader} eliminate Wine and Rosetta 2 translation overhead on M5 Pro and M5 Max."),
            ("Is 16 GB or 24 GB enough on an M5 Mac?", "16 GB works for tuned Series S runs ({best_16_run}), 24 GB serves as the practical floor, and 48-128 GB provides full Series X headroom for extended sessions."),
        ],
    },
    "m6": {
        "short": "M6",
        "title": "Apple M6",
        "hw_rt": True,
        "mesh": True,
        "arch": "2nm Apple Silicon GPU · Hardware Ray Tracing + Mesh Shaders · Wave32",
        "ram_guidance": "{tests_n} audited M6 runs are led by {best_run}; 24-32 GB+ unified RAM is recommended to avoid swap pressure. Verified M6 tests cover {fast_leader}, MacBox GDK and 3r1-MetalBridge.",
        "faq": [
            ("Does VI / Leonida run on Apple M6 Macs?", "Yes: {tests_n} audited Apple M6 runs are tracked and currently led by {best_run}."),
            ("How much unified RAM should an Apple M6 Mac have?", "16 GB remains a tight Series S floor; 24-32 GB+ unified RAM avoids swap pressure and sustains smooth native FPS on M6."),
            ("Which active stack is best on Apple M6 right now?", "Verified M6 tests cover {fast_leader}, MacBox GDK and 3r1-MetalBridge."),
        ],
    },
}

CHIP_SEO_TITLES = {
    "m1": "Can an Apple M1 Mac Run VI? Native FPS & Ports",
    "m2": "Can an Apple M2 Mac Run VI? Native FPS & Ports",
    "m3": "VI on Apple M3 | Native FPS, RAM & Best Mac Ports",
    "m4": "VI on Apple M4 | Native FPS, RAM & Best Mac Ports",
    "m5": "Can an Apple M5 Mac Run VI? Native FPS & Ports",
    "m6": "VI on Apple M6 | Native FPS, RAM & Best Mac Ports",
}
CHIP_H1S = {
    "m1": "Can an Apple M1 Mac Run VI? Native FPS & Ports",
    "m2": "Can an Apple M2 Mac Run VI? Native FPS & Ports",
    "m3": "VI on Apple M3: Native FPS, RAM & Best Mac Ports",
    "m4": "VI on Apple M4: Native FPS, RAM & Best Mac Ports",
    "m5": "Can an Apple M5 Mac Run VI? Native FPS & Ports",
    "m6": "VI on Apple M6: Native FPS, RAM & Best Mac Ports",
}


def build_chip_hub_html(chip_key, meta, projects, hardware, mac_tests, site_root, css_ver, img_size, hubs_css_ver=""):
    prof = CHIP_PROFILES[chip_key]
    up = prof["short"]
    canonical = f"{site_root}/{chip_key}/"
    gh_url = f'https://github.com/{meta["repo_slug"]}'
    bench_issue = f'{gh_url}/issues/new?template=benchmark_report.yml'
    img_w, img_h = img_size
    analytics_tag = build_analytics_tag(meta)
    as_of_day = str(meta.get("last_updated_utc") or "")[:10]

    proj_by_id = {p["id"]: p for p in projects if p and p.get("id")}
    mw_by_pid = {p["id"]: resolve_active_mw_scores(p, mac_tests, meta=meta, as_of_day=as_of_day)[0] for p in projects if p and p.get("id")}
    chip_tests = [r for r in mac_tests if str(r.get("family", "")).lower() == chip_key]
    chip_tests.sort(
        key=lambda r: (
            1 if (r.get("project_id") in proj_by_id and proj_by_id[r["project_id"]].get("archived")) else 0,
            0 if r.get("status") == "Verified" else 1,
            -float(r.get("fps_sort") or 0.0),
            -int(re.sub(r"\D", "", str(r.get("tested_at") or r.get("date") or ""))[:8] or "0"),
        )
    )
    verified_tests = [
        r for r in chip_tests
        if (r.get("verification") or r.get("status")) == "Verified"
        and not is_regression(r)
        and r.get("frame_generation") in ("off", "on_excluded")
    ]
    title_pool = [r for r in verified_tests if float(r.get("fps_sort") or 0.0) > 0] or chip_tests
    best_med = max(
        (r for r in verified_tests if _pos_finite(r.get("fps_median")) is not None),
        key=lambda r: (float(r["fps_median"]), 1 if r.get("frame_generation") == "off" else 0, str(r.get("tested_at") or r.get("date") or ""), str(r.get("id") or "")),
        default=None,
    )
    best_avg = max(
        (r for r in verified_tests if _pos_finite(r.get("fps_avg")) is not None),
        key=lambda r: (float(r["fps_avg"]), 1 if r.get("frame_generation") == "off" else 0, str(r.get("tested_at") or r.get("date") or ""), str(r.get("id") or "")),
        default=None,
    )
    med_v = float(best_med["fps_median"]) if best_med else 0.0
    avg_v = float(best_avg["fps_avg"]) if best_avg else 0.0
    if med_v > 0.0 and med_v >= avg_v:
        best_fps_str = f"{med_v:.1f} med"
    elif avg_v > 0.0:
        best_fps_str = f"{avg_v:.1f} avg"
    else:
        best_fps_str = ""

    pat = re.compile(rf"\b{up}\b", re.I)
    chip_hw = [h for h in hardware if pat.search(str(h.get("name", ""))) or h.get("group") == "console"]

    playable_n = sum(1 for p in projects if not p.get("archived") and float(p.get("score") or 0) >= 50)
    tested_ids = {r["project_id"] for r in verified_tests}
    tested = sorted((p for p in projects if p["id"] in tested_ids and eligible_project(p)),
                    key=lambda p: (-mw_by_pid[p["id"]]["score"], -float(p["score"]), p["id"]))
    native_top = [p for p in tested if p["track"] == "native"][:4]
    fast_top = [p for p in tested if p["track"] == "fast_track"][:4]

    def project_label(p):
        mw = mw_by_pid[p["id"]]
        return f"{p['name']} (MW {mw['score']:.1f} {mw['grade']})"

    fast_labels = [project_label(p) for p in fast_top[:2]]
    fast_leader = fast_labels[0] if fast_labels else "no verified Fast Track port"
    native_leader = project_label(native_top[0]) if native_top else "no verified native port"
    fast_pair_comma = ", ".join(fast_labels)
    fast_pair_and = " and ".join(fast_labels)
    best_test = max(title_pool, key=lambda r: float(r.get("fps_sort") or 0.0), default=None)
    best_run = f"{best_test['project']} ({best_test['fps_label']} on {best_test['mac']} {int(best_test['ram_gb'])} GB)" if best_test else f"early {up} community testing"
    tests_16 = [r for r in chip_tests if matches_ram_bucket(r.get("ram_gb"), "16") and not is_regression(r) and float(r.get("fps_sort") or 0.0) > 0]
    best_16 = max((r for r in tests_16 if r["status"] == "Verified"), key=lambda r: float(r.get("fps_sort") or 0.0), default=None)
    best_16_run = f"{best_16['project']} ({best_16['fps_label']} on {best_16['mac']} {int(best_16['ram_gb'])} GB)" if best_16 else "no Verified run yet"
    if best_16 and best_16.get("build_ref"):
        best_16_run += f" · build {best_16['build_ref']}"
    ctx = {
        "tests_n": len(chip_tests),
        "fast_leader": fast_leader,
        "native_leader": native_leader,
        "fast_pair_m3": fast_pair_comma,
        "fast_pair_comma": fast_pair_comma,
        "fast_pair_and": fast_pair_and,
        "best_run": best_run,
        "best_16_run": best_16_run,
    }
    ram_guidance = prof["ram_guidance"].format(**ctx)
    if chip_key in ("m3", "m4", "m5"):
        ram_guidance += " " + active_uma_warning_text(projects)
    faq_items = [(q.format(**ctx), a.format(**ctx)) for q, a in prof["faq"]]

    page_title = CHIP_SEO_TITLES[chip_key]
    h1_text = CHIP_H1S[chip_key]
    page_desc = (
        f"Explore {len(chip_tests)} audited Apple {up} runs by model, RAM & port "
        f"(verified up to {best_fps_str} native FPS, zero Frame Gen). See which setup fits your Mac."
        if best_fps_str else
        f"Explore {len(chip_tests)} audited Apple {up} runs by model, RAM & port "
        f"(native FPS only, zero Frame Gen). See which setup fits your Mac."
    )
    _assert_seo_bounds(page_title, page_desc, f"chip/{chip_key}")
    org_entity = _org_entity(site_root)

    if chip_tests:
        mt_rows = "".join(
            f'<tr>'
            f'<td class="hw-chip-name">{html.escape(r["mac"])}</td>'
            f'<td class="num-cell">{int(r["ram_gb"])} GB</td>'
            f'<td class="mt-proj">{html.escape(r["project"])}</td>'
            f'<td><span class="pill {"native" if r["track"] == "native" else ("hybrid" if r["track"] == "hybrid" else "fast")} mt-pill">'
            f'{"Pure ARM64" if r["track"] == "native" else ("Hybrid Metal" if r["track"] == "hybrid" else "D3DMetal")}</span></td>'
            f'<td class="mt-fps"><div>{html.escape(r["fps_label"])}</div><div class="mt-prof">{html.escape(r["profile"])}</div></td>'
            f'<td><span class="pill {"verified" if r["status"] == "Verified" else "warn"} mt-pill">{html.escape(r["status"])}</span></td>'
            f'<td class="mt-notes"><div class="mt-note-txt" role="button" tabindex="0" aria-expanded="false" title="Click to expand/collapse">{html.escape(r["notes"])}</div><button type="button" class="mt-note-btn" aria-expanded="false" data-more="Show note +" data-less="Hide note -">Show note +</button></td>'
            f'<td><a class="mt-src" href="{html.escape(r["source_url"])}" target="_blank" rel="noopener noreferrer">{html.escape(r["source_label"])} ↗</a></td>'
            f'</tr>'
            for r in chip_tests
        )
    else:
        mt_rows = f'<tr><td colspan="8" style="text-align:center;padding:22px;color:var(--text-3)">No audited {up} benchmarks published yet - submit yours via GitHub.</td></tr>'

    hw_rows = "".join(
        f'<tr class="{"console-row" if h.get("group") == "console" else ""}">'
        f'<td class="hw-chip-name">{html.escape(h["name"])}</td>'
        f'<td>{html.escape(h["cpu"])} / {html.escape(h["gpu"])}</td>'
        f'<td class="num-cell">{float(h["tflops"]):.1f} TF</td>'
        f'<td>{html.escape(h["ram_note"])}</td>'
        f'<td class="num-cell">{h["bw"]} GB/s</td>'
        f'<td>{html.escape(h["hw_rt"])} / {html.escape(h["mesh"])}</td>'
        f'<td class="num-cell">{html.escape(h["simd"])}</td>'
        f'<td>{html.escape(h["verdict"])}</td>'
        f'</tr>'
        for h in chip_hw
    )

    def mini_proj_cards(plist):
        cards = []
        for p in plist:
            mw = mw_by_pid[p["id"]]
            cards.append(
                f'<article class="mini-card">'
                f'<div class="mini-top"><div><h3 class="mini-name"><a href="../#proj-{html.escape(p["id"])}">{html.escape(p["name"])}</a></h3>'
                f'<div class="mini-sub">{html.escape(p["repo"])}</div></div>'
                f'<div><div class="mini-pct">{mw["score"]:.1f} {html.escape(mw["grade"])}</div><div class="mini-ms">{html.escape(p["verification"])}</div></div></div>'
                f'<p class="mini-desc">{html.escape(p["milestone"])}</p>'
                f'</article>'
            )
        return "".join(cards)

    faq_blocks = "".join(
        f'<details class="faq-item"><summary class="faq-summary"><h3 class="faq-q">{html.escape(q)}</h3><span class="faq-chev" aria-hidden="true">+</span></summary>'
        f'<div class="faq-a"><p>{html.escape(a)}</p></div></details>'
        for q, a in faq_items
    )
    sibling_links = '<a class="mc-hub-pill" href="../compare/">Compare</a><a class="mc-hub-pill" href="../16gb/">16 GB</a><a class="mc-hub-pill" href="../fixes/">Fixes</a>' + "".join(
        f'<a class="mc-hub-pill {"active" if ck == chip_key else ""}" href="../{ck}/">{ck.upper()}</a>'
        for ck in CHIP_HUBS
    )

    date_pub = meta.get("date_published_utc") or meta["last_updated_utc"]
    primary_img = _primary_image_obj(site_root, img_size, page_title)
    jsonld = json.dumps(
        {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "WebPage",
                    "@id": f"{canonical}#webpage",
                    "url": canonical,
                    "name": page_title,
                    "description": page_desc,
                    "inLanguage": "en",
                    "isPartOf": {"@id": f"{site_root}/#website"},
                    "primaryImageOfPage": primary_img,
                    "image": primary_img,
                    "thumbnailUrl": f"{site_root}/assets/miami-night.jpg",
                    "publisher": org_entity,
                    "datePublished": date_pub,
                    "dateModified": meta["last_updated_utc"],
                },
                {
                    "@type": "BreadcrumbList",
                    "itemListElement": [
                        {"@type": "ListItem", "position": 1, "name": "MetalWatch VI", "item": f"{site_root}/"},
                        {"@type": "ListItem", "position": 2, "name": f"Apple {up} Compatibility", "item": canonical},
                    ],
                },
                {
                    "@type": "Dataset",
                    "@id": f"{canonical}#dataset",
                    "name": f"MetalWatch VI - Apple {up} Audited Mac Benchmarks",
                    "description": page_desc,
                    "url": canonical,
                    "image": f"{site_root}/assets/miami-night.jpg",
                    "inLanguage": "en",
                    "dateModified": meta["last_updated_utc"],
                    "isAccessibleForFree": True,
                    "keywords": [f"Apple {up}", f"{up} Pro", f"{up} Max", "Apple Silicon", "macOS", "Native Metal", "Direct Metal", "MacBox GDK", "BareMetalVI", "MetalFX", "D3DMetal", "Native FPS"],
                    "creator": org_entity,
                },
                {
                    "@type": "FAQPage",
                    "mainEntity": [
                        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                        for q, a in faq_items
                    ],
                },
            ],
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(page_title)}</title>
  <meta name="description" content="{html.escape(page_desc)}">
  <meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1">
  <link rel="canonical" href="{html.escape(canonical)}">
  <link rel="alternate" type="application/atom+xml" title="MetalWatch-VI Changelog" href="{html.escape(site_root)}/feed.xml">
  <link rel="alternate" type="text/plain" title="LLMs Guide" href="{html.escape(site_root)}/llms.txt">
  <meta name="theme-color" content="#0a0a10">
  <meta name="application-name" content="MetalWatch VI">
  <link rel="icon" href="../favicon.ico?v=2" sizes="48x48">
  <link rel="icon" type="image/svg+xml" href="../assets/favicon.svg?v=2">
  <link rel="icon" type="image/png" sizes="48x48" href="../assets/favicon-48.png?v=2">
  <link rel="icon" type="image/png" sizes="96x96" href="../assets/favicon-96.png?v=2">
  <link rel="icon" type="image/png" sizes="192x192" href="../assets/favicon-192.png?v=2">
  <link rel="apple-touch-icon" sizes="180x180" href="../assets/apple-touch-icon.png?v=2">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="MetalWatch VI">
  <meta property="og:title" content="{html.escape(page_title)}">
  <meta property="og:description" content="{html.escape(page_desc)}">
  <meta property="og:url" content="{html.escape(canonical)}">
  <meta property="og:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta property="og:image:width" content="{img_w}">
  <meta property="og:image:height" content="{img_h}">
  <meta property="og:image:alt" content="{html.escape(page_title)}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{html.escape(page_title)}">
  <meta name="twitter:description" content="{html.escape(page_desc)}">
  <meta name="twitter:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta name="twitter:image:alt" content="{html.escape(page_title)}">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../style.css?v={css_ver}">
  <link rel="stylesheet" href="../hubs.css?v={hubs_css_ver}">
  <script type="application/ld+json">{jsonld}</script>
  <script>try{{if(localStorage.getItem('mw-theme')==='light')document.documentElement.setAttribute('data-theme','light');}}catch(_){{}}</script>{analytics_tag}
</head>
<body>
  <a class="skip-link" href="#benchmarks">Skip to benchmarks</a>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand-group">
        <a href="../" class="brand">
          <svg class="brand-ring" viewBox="0 0 28 28" fill="none" aria-hidden="true">
            <defs><linearGradient id="logoGrad" x1="0" y1="0" x2="28" y2="28" gradientUnits="userSpaceOnUse"><stop offset="0%" stop-color="#8b5cf6"/><stop offset="52%" stop-color="#ec4899"/><stop offset="100%" stop-color="#fb923c"/></linearGradient></defs>
            <circle cx="14" cy="14" r="10.5" stroke="url(#logoGrad)" stroke-width="3.6" stroke-dasharray="52 14" stroke-linecap="round"/>
          </svg>
          <span>MetalWatch <span class="brand-vi">VI</span></span>
        </a>
        <nav class="nav-links" aria-label="Chip guides">
          <a href="../playbook/" class="nav-pb">Playbook</a>
          <a href="../">← Full Tracker</a>
          <a href="#benchmarks">{up} Benchmarks ({len(chip_tests)})</a>
          <a href="#specs">{up} vs Consoles</a>
          <a href="#stacks">Top Stacks</a>
          <a href="#faq">FAQ</a>
        </nav>
      </div>
      <div class="topbar-right">
        <div class="mc-hubs">{sibling_links}</div>
      </div>
    </div>
    <nav class="mobile-nav" aria-label="Quick sections">
      <a href="../playbook/" class="nav-pb">Playbook</a>
      <a href="../">← Full Tracker</a>
      <a href="#benchmarks">{up} Benchmarks ({len(chip_tests)})</a>
      <a href="#specs">{up} vs Consoles</a>
      <a href="#stacks">Top Stacks</a>
      <a href="#faq">FAQ</a>
    </nav>
  </header>

  <main class="container main-wrap">
    <section class="hub-hero">
      <div class="hub-crumb"><a href="../">MetalWatch VI</a> / Apple {up} Compatibility Guide</div>
      <div class="micro-kicker">APPLE SILICON HARDWARE GUIDE · UPDATED <time datetime="{html.escape(meta['last_updated_utc'])}">{html.escape(meta['last_updated_utc'])}</time></div>
      <h1 class="hub-h1">{html.escape(h1_text)}</h1>
      <p class="rc-summary" style="margin-bottom:16px">{html.escape(ram_guidance)}</p>
      <div class="pill-row">
        <span class="pill {'verified' if prof['hw_rt'] else 'warn'}">HW Ray Tracing: {'Yes' if prof['hw_rt'] else 'No'}</span>
        <span class="pill {'verified' if prof['mesh'] else 'warn'}">HW Mesh Shaders: {'Yes' if prof['mesh'] else 'No'}</span>
        <span class="pill">{html.escape(prof['arch'])}</span>
        <span class="pill native">{len(chip_tests)} Audited {up} Tests</span>
      </div>
      <div class="hero-pills" style="margin-bottom:0">
        <a class="hero-cta glow" href="../?chip={chip_key}#mac-tests">Filter Full Dashboard for {up} →</a>
        <a class="hero-cta" href="../compare/">Compare {playable_n} Ports →</a>
        {('<a class="hero-cta" href="../air-mod/">Air Thermal Mod →</a>' if chip_key in ("m2", "m4", "m5") else '')}
        <a class="hero-cta" href="../bench/">Analyze Your Log →</a>
        <a class="hero-cta" href="{bench_issue}" target="_blank" rel="noopener noreferrer" data-mw-kpi="submit-benchmark">Submit {up} Benchmark</a>
      </div>
    </section>

    <section class="section-block" id="benchmarks">
      <div class="sec-head"><div>
        <div class="micro-kicker">AUDITED APPLE {up} MEASUREMENTS · NO FRAME GEN</div>
        <h2 class="sec-title">Verified Benchmark Runs by Model &amp; RAM</h2>
        <p class="sec-sub">{len(chip_tests)} audited Apple {up} runs ({len(verified_tests)} Verified), native rendered FPS only with zero Frame Generation.</p>
      </div></div>
      <div class="hw-table-wrap">
        <table class="hw-table mt-table">
          <thead><tr>
            <th scope="col">Mac / Chip</th><th scope="col">RAM</th><th scope="col">Project</th><th scope="col">Stack</th>
            <th scope="col">Native FPS</th><th scope="col">Verification</th><th scope="col">Observed Result</th><th scope="col">Proof</th>
          </tr></thead>
          <tbody>{mt_rows}</tbody>
        </table>
      </div>
    </section>

    <section class="section-block" id="specs">
      <div class="sec-head"><div>
        <div class="micro-kicker">HARDWARE REALITY · {up} FAMILY VS TARGET CONSOLES</div>
        <h2 class="sec-title">Apple {up} Hardware Matrix</h2>
      </div></div>
      <div class="hw-table-wrap">
        <table class="hw-table">
          <thead><tr>
            <th scope="col">Platform / Chip</th><th scope="col">CPU / GPU</th><th scope="col">FP32 TFLOPS</th><th scope="col">Memory</th>
            <th scope="col">Bandwidth</th><th scope="col">HW RT / Mesh</th><th scope="col">SIMD</th><th scope="col">Verdict</th>
          </tr></thead>
          <tbody>{hw_rows}</tbody>
        </table>
      </div>
    </section>

    <section class="section-block" id="stacks">
      <div class="sec-head"><div>
        <div class="micro-kicker">LEADING COMPATIBILITY LAYERS FOR APPLE {up}</div>
        <h2 class="sec-title">Active ports with verified {up} tests</h2>
      </div></div>
      <div class="mini-grid">{mini_proj_cards(fast_top + native_top)}</div>
    </section>

    <section class="section-block" id="faq">
      <div class="sec-head"><div>
        <div class="micro-kicker">APPLE {up} TECHNICAL FAQ</div>
        <h2 class="sec-title">Frequently Asked Questions ({up})</h2>
      </div></div>
      <div class="faq-list">{faq_blocks}</div>
    </section>
  </main>

  <footer class="footer">
    <div class="footer-inner">
      <div>{html.escape(meta["disclaimer"])}</div>
      <div class="footer-links">
        <a href="../">Full Tracker (EN)</a>
        <a href="../fixes/">Fixes</a>
        <a href="../es/">ES</a><a href="../fr/">FR</a><a href="../de/">DE</a><a href="../pt/">PT</a>
        <a href="../api/v1/latest.json">API</a>
        <a href="../latest.txt">latest.txt</a>
        <a href="{gh_url}" target="_blank" rel="noopener noreferrer">GitHub</a>
      </div>
    </div>
  </footer>
  <script>{FILE_LINKS_JS}{NOTE_TOGGLE_JS}</script>
</body>
</html>
"""


def build_16gb_hub_html(meta, projects, hardware, mac_tests, ecosystem, playbook, site_root, css_ver, img_size, hubs_css_ver=""):
    canonical = f"{site_root}/16gb/"
    gh_url = f'https://github.com/{meta["repo_slug"]}'
    bench_issue = f'{gh_url}/issues/new?template=benchmark_report.yml'
    img_w, img_h = img_size
    analytics_tag = build_analytics_tag(meta)

    tests_16 = sort_mac_tests_default([r for r in mac_tests if matches_ram_bucket(r.get("ram_gb"), "16")])
    latest_16, best_16_med, best_16_avg = compute_16gb_peaks(mac_tests)
    med_val = f"{float(best_16_med['fps_median']):.1f}" if best_16_med else ""
    avg_val = f"{float(best_16_avg['fps_avg']):.1f}" if best_16_avg else ""
    med_chip = str(best_16_med.get("family") or "m6").upper() if best_16_med else "M6"
    avg_port_short = "WinMac" if (best_16_avg and best_16_avg.get("project_id") == "winmac-sahib453") else (best_16_avg["project"] if best_16_avg else "WinMac")
    best_16_med_txt = (
        f"{med_val} median native FPS on {best_16_med['project']} ({best_16_med['mac']} {int(best_16_med['ram_gb'])} GB)"
        if best_16_med else ""
    )
    best_16_avg_txt = (
        f"{avg_val} avg native FPS on {best_16_avg['project']} ({best_16_avg['mac']} {int(best_16_avg['ram_gb'])} GB)"
        if best_16_avg else ""
    )
    if best_16_med_txt and best_16_avg_txt:
        best_16_txt = f"{best_16_med_txt} and {best_16_avg_txt}"
    elif best_16_med_txt or best_16_avg_txt:
        best_16_txt = best_16_med_txt or best_16_avg_txt
    else:
        best_16_txt = "tuned Series S community builds"

    as_of_day = str(meta.get("last_updated_utc") or "")[:10]
    mw_by_pid = {p["id"]: resolve_active_mw_scores(p, mac_tests, meta=meta, as_of_day=as_of_day)[0] for p in projects if p and p.get("id")}
    by_id = {p["id"]: p for p in projects if not p.get("archived")}
    rec_16, rec_16_reason = recommend_port(projects, mac_tests, ram_gb=16, as_of=as_of_day)
    rec_arm64_16, _ = recommend_port(projects, mac_tests, ram_gb=16, zero_wine=True, as_of=as_of_day)
    primary_16 = rec_16
    arm64_16 = rec_arm64_16 or by_id.get("baremetalvi")
    vivid = by_id.get("deya012-macos-metal")
    vine = by_id.get("vine-macos")
    srt = by_id.get("srt54558-macbox-gdk")
    launcher = ((ecosystem or {}).get("launchers") or [None])[0]
    lch_ver = str((launcher or {}).get("version") or "").strip()

    def _proj_stat(p, fallback_name):
        if not p:
            return fallback_name
        mw = mw_by_pid[p["id"]]
        return f"{p['name']} (MW {mw['score']:.1f} {mw['grade']} · {p['verification']})"

    primary_16_txt = _proj_stat(primary_16, "Insufficient verified evidence for 16 GB")
    arm64_16_txt = _proj_stat(arm64_16, "BareMetalVI")
    vivid_txt = _proj_stat(vivid, "VIvid")
    vine_txt = _proj_stat(vine, "VIne")
    srt_txt = _proj_stat(srt, "MacBox GDK (srt54558)")
    uma_warn = active_uma_warning_text(projects)
    primary_16_flag = (
        f'Use <code>WINMAC_SET=16gb</code> for Series S memory tuning. <strong>{html.escape(uma_warn)}</strong>'
        if primary_16 and primary_16.get("id") == "winmac-sahib453"
        else f"Selected via unified Verified rubric ({html.escape(rec_16_reason)})."
    )
    primary_16_faq_flag = (
        f" ({uma_warn})"
        if primary_16 and primary_16.get("id") == "winmac-sahib453"
        else ""
    )

    page_title = "Can a 16 GB Mac Run VI? Native FPS & OOM Fixes"
    if med_val and avg_val:
        page_desc = (
            f"On {med_chip} 16 GB, audited runs hit {med_val} median native FPS and {avg_val} avg on {avg_port_short} "
            "(no Frame Gen). Check chip limits, lean ports & OOM fixes."
        )
    elif med_val:
        page_desc = (
            f"On {med_chip} 16 GB, audited runs hit {med_val} median native FPS (no Frame Gen). "
            "Check chip limits, lean ports & OOM fixes."
        )
    else:
        page_desc = (
            f"Compare {len(tests_16)} audited 16-18 GB Apple Silicon benchmarks (no Frame Gen). "
            "Check chip limits, lean ports & OOM fixes."
        )
    _assert_seo_bounds(page_title, page_desc, "16gb")
    org_entity = _org_entity(site_root)
    playable_n = sum(1 for p in projects if not p.get("archived") and float(p.get("score") or 0) >= 50)

    if tests_16:
        mt_rows = "".join(
            f'<tr>'
            f'<td class="hw-chip-name">{html.escape(r["mac"])}</td>'
            f'<td class="num-cell">{int(r["ram_gb"])} GB</td>'
            f'<td class="mt-proj">{html.escape(r["project"])}</td>'
            f'<td><span class="pill {"native" if r["track"] == "native" else ("hybrid" if r["track"] == "hybrid" else "fast")} mt-pill">'
            f'{"Pure ARM64" if r["track"] == "native" else ("Hybrid Metal" if r["track"] == "hybrid" else "D3DMetal")}</span></td>'
            f'<td class="mt-fps"><div>{html.escape(r["fps_label"])}</div><div class="mt-prof">{html.escape(r["profile"])}</div></td>'
            f'<td><span class="pill {"verified" if r["status"] == "Verified" else "warn"} mt-pill">{html.escape(r["status"])}</span></td>'
            f'<td class="mt-notes"><div class="mt-note-txt" role="button" tabindex="0" aria-expanded="false" title="Click to expand/collapse">{html.escape(r["notes"])}</div><button type="button" class="mt-note-btn" aria-expanded="false" data-more="Show note +" data-less="Hide note -">Show note +</button></td>'
            f'<td><a class="mt-src" href="{html.escape(r["source_url"])}" target="_blank" rel="noopener noreferrer">{html.escape(r["source_label"])} ↗</a></td>'
            f'</tr>'
            for r in tests_16
        )
    else:
        mt_rows = '<tr><td colspan="8" style="text-align:center;padding:22px;color:var(--text-3)">No audited 16-18 GB benchmarks published yet.</td></tr>'

    launcher_note = (
        f' Supports 1-click install via <a href="../#mac-launcher">Americas Launcher {html.escape(lch_ver)}</a>.'
        if launcher and lch_ver else
        ' See <a href="../#mac-launcher">Americas Launcher</a> for 1-click setup.'
    )

    stacks_cards = f"""
      <div class="pb-grid">
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">1. Fastest Native FPS (Hybrid Direct Metal)</h3>
            <span class="pb-card-meta">{html.escape(primary_16['verification'] if primary_16 else 'Active')}</span>
          </div>
          <div class="pb-card-impact">{html.escape(primary_16_txt)}</div>
          <p class="pb-card-body">{primary_16_flag}{launcher_note}</p>
          <div class="pb-card-caveat">Best overall playability today on 16-18 GB Apple Silicon Macs when paired with Series S profiles.</div>
        </article>
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">2. Lowest Wired RAM / Zero Wine (Pure ARM64 Native Metal)</h3>
            <span class="pb-card-meta">Zero Wine</span>
          </div>
          <div class="pb-card-impact">{html.escape(arm64_16_txt)} &amp; {html.escape(vivid_txt)}</div>
          <p class="pb-card-body">Eliminates Wine, CrossOver, and D3DMetal completely. BareMetalVI holds ~9.4 GB wired on M1 16 GB, while VIvid fits in ~12.3 GB on M4 16 GB.</p>
          <div class="pb-card-caveat">Lowest memory footprint under macOS UMA limits, ideal for studying zero-Wine native Metal ceilings.</div>
        </article>
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">3. Other Tuned 16 GB Options</h3>
            <span class="pb-card-meta">Series S Tuned</span>
          </div>
          <div class="pb-card-impact">{html.escape(vine_txt)} &amp; {html.escape(srt_txt)}</div>
          <p class="pb-card-body">VIne keeps VRAM around ~6.0 GB on M5 16 GB, while MacBox GDK low-RAM profiles (srt54558 / 0xjohnny) trim pool budgets for 16-18 GB testing.</p>
          <div class="pb-card-caveat">Always select Series S presets and close background browsers before launching on 16 GB unified memory.</div>
        </article>
      </div>"""

    avoid_cards = """
      <div class="pb-grid">
        <article class="pb-card trap-crit">
          <div class="pb-card-head">
            <h3 class="pb-card-title">1. Default Wine + D3DMetal Heap (~17-18 GB)</h3>
            <span class="pb-card-meta">OOM / Swap Cliff</span>
          </div>
          <p class="pb-card-body">Default Wine + D3DMetal world heaps grow to ~17-18 GB, crossing macOS's ~11.84 GiB Metal working set and triggering heavy swap thrashing or <code>kIOGPUCommandBufferCallbackErrorOutOfMemory</code>.</p>
        </article>
        <article class="pb-card dead-end">
          <div class="pb-card-head">
            <h3 class="pb-card-title">2. Series X Profile &amp; High-RAM Decode Caches</h3>
            <span class="pb-card-meta">&gt;24 GB Required</span>
          </div>
          <p class="pb-card-body">Series X texture and geometry pools exceed 16 GB unified RAM. Decode-cache forks such as NeonFrames add +2-3 GiB of resident buffers and require 24+ GB RAM.</p>
        </article>
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">3. Fanless MacBook Air Thermal Throttling</h3>
            <span class="pb-card-meta">Sustained Load</span>
          </div>
          <p class="pb-card-body">Fanless M1-M5 MacBook Air chassis hold boost clocks for ~30-45 seconds before thermal throttling under sustained GPU load. Active cooling or lower internal render scale stabilizes frametimes.</p>
        </article>
        <article class="pb-card trap-crit">
          <div class="pb-card-head">
            <h3 class="pb-card-title">4. Hidden Per-Queue Compute Scratch (BareMetalVI #8)</h3>
            <span class="pb-card-meta">IOAccelerator</span>
          </div>
          <p class="pb-card-body">Separate <code>MTLCommandQueue</code> instances allocate ~950 MiB to 2.4+ GB per queue in hidden IOAccelerator memory invisible to <code>currentAllocatedSize</code>. Read the <a href="../playbook/guides/mach-vm-uma/">UMA Memory Blueprint</a>.</p>
        </article>
      </div>"""

    launcher_faq_bit = (
        f" Americas Launcher {lch_ver} also provides 1-click setup for WinMac and BareMetalVI."
        if launcher and lch_ver else ""
    )
    faq_items = [
        (
            "Can a 16 GB MacBook Air or MacBook Pro run VI today?",
            f"Yes on the Series S profile: across {len(tests_16)} audited 16-18 GB Apple Silicon runs, verified native peaks hit {best_16_txt} (zero Frame Gen). "
            f"16 GB sits right on macOS's ~11.84 GiB Metal working-set limit, so tuned Series S stacks are mandatory.",
        ),
        (
            "Which port works best on a 16 GB or 18 GB Mac right now?",
            f"For highest native FPS today, {primary_16_txt}{primary_16_faq_flag} leads on 16-18 GB Macs. "
            f"For lowest wired RAM without Wine, {arm64_16_txt} (~9.4 GB wired on M1 16 GB) and {vivid_txt} (~12.3 GB on M4 16 GB) lead.{launcher_faq_bit}",
        ),
        (
            "Why do 16 GB Macs slow down or OOM after 30-45 minutes or mission transitions?",
            "Default Wine + D3DMetal heaps (~17-18 GB) exceed macOS's ~11.84 GiB Metal working-set cliff, forcing unified memory into SSD swap or triggering kIOGPUCommandBufferCallbackErrorOutOfMemory. "
            "Mission transitions also spike transient streaming and shader allocations.",
        ),
        (
            "Series S vs Series X and first-run tips on 16 GB?",
            "Always use the Series S profile on 16-18 GB Macs (Series X pools exceed 16 GB). Close browsers and heavy background apps before launching, wait for first-run shader compilation to finish, then restart once for clean frame pacing.",
        ),
    ]

    faq_blocks = "".join(
        f'<details class="faq-item"><summary class="faq-summary"><h3 class="faq-q">{html.escape(q)}</h3><span class="faq-chev" aria-hidden="true">+</span></summary>'
        f'<div class="faq-a"><p>{html.escape(a)}</p></div></details>'
        for q, a in faq_items
    )

    sibling_links = (
        '<a class="mc-hub-pill" href="../compare/">Compare</a>'
        '<a class="mc-hub-pill active" href="./">16 GB</a>'
        '<a class="mc-hub-pill" href="../fixes/">Fixes</a>'
        + "".join(f'<a class="mc-hub-pill" href="../{ck}/">{ck.upper()}</a>' for ck in CHIP_HUBS)
        + '<a class="mc-hub-pill" href="../">All</a>'
    )

    date_pub = meta.get("date_published_utc") or meta["last_updated_utc"]
    primary_img = _primary_image_obj(site_root, img_size, page_title)
    jsonld = json.dumps(
        {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "WebPage",
                    "@id": f"{canonical}#webpage",
                    "url": canonical,
                    "name": page_title,
                    "description": page_desc,
                    "inLanguage": "en",
                    "isPartOf": {"@id": f"{site_root}/#website"},
                    "primaryImageOfPage": primary_img,
                    "image": primary_img,
                    "thumbnailUrl": f"{site_root}/assets/miami-night.jpg",
                    "publisher": org_entity,
                    "datePublished": date_pub,
                    "dateModified": meta["last_updated_utc"],
                },
                {
                    "@type": "BreadcrumbList",
                    "itemListElement": [
                        {"@type": "ListItem", "position": 1, "name": "MetalWatch VI", "item": f"{site_root}/"},
                        {"@type": "ListItem", "position": 2, "name": "16 GB Mac Guide", "item": canonical},
                    ],
                },
                {
                    "@type": "Dataset",
                    "@id": f"{canonical}#dataset",
                    "name": "MetalWatch VI: 16-18 GB Apple Silicon Audited Benchmarks",
                    "description": page_desc,
                    "url": canonical,
                    "image": f"{site_root}/assets/miami-night.jpg",
                    "inLanguage": "en",
                    "dateModified": meta["last_updated_utc"],
                    "isAccessibleForFree": True,
                    "keywords": ["16 GB Mac", "18 GB Mac", "Apple Silicon", "macOS", "WinMac", "BareMetalVI", "VIvid", "Series S", "Native Metal", "Direct Metal", "Native FPS"],
                    "creator": org_entity,
                },
                {
                    "@type": "FAQPage",
                    "mainEntity": [
                        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                        for q, a in faq_items
                    ],
                },
            ],
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    verdict_med_bit = (
        f"<strong>{html.escape(med_val)} median native FPS</strong> ({html.escape(best_16_med['project'])}, "
        f"{html.escape(best_16_med['mac'])} {int(best_16_med['ram_gb'])} GB, <code>{html.escape(best_16_med['id'])}</code>)"
        if best_16_med else "no audited median run yet"
    )
    verdict_avg_bit = (
        f"<strong>{html.escape(avg_val)} avg native FPS</strong> ({html.escape(best_16_avg['project'])}, "
        f"{html.escape(best_16_avg['mac'])} {int(best_16_avg['ram_gb'])} GB, <code>{html.escape(best_16_avg['id'])}</code>)"
        if best_16_avg else "no audited avg run yet"
    )
    verdict_capsule_16 = (
        f'<section class="verdict-capsule" id="verdict" aria-label="Answer-first 16 GB verdict">'
        f'<div class="verdict-kicker">VERDICT · UPDATED {html.escape(as_of_day)}</div>'
        f'<p>Yes, a 16 GB Apple Silicon Mac can run tuned Series S builds while staying under the ~11.84 GiB macOS Metal working-set cliff. '
        f'Across {len(tests_16)} audited 16-18 GB runs (native rendered frames only, zero Frame Gen), '
        f'peak verified median is {verdict_med_bit} and peak verified mean is {verdict_avg_bit} '
        f'(reported separately with zero conflation between median and average FPS).</p>'
        f'</section>'
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(page_title)}</title>
  <meta name="description" content="{html.escape(page_desc)}">
  <meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1">
  <link rel="canonical" href="{html.escape(canonical)}">
  <link rel="alternate" type="application/atom+xml" title="MetalWatch-VI Changelog" href="{html.escape(site_root)}/feed.xml">
  <link rel="alternate" type="text/plain" title="LLMs Guide" href="{html.escape(site_root)}/llms.txt">
  <meta name="theme-color" content="#0a0a10">
  <meta name="application-name" content="MetalWatch VI">
  <link rel="icon" href="../favicon.ico?v=2" sizes="48x48">
  <link rel="icon" type="image/svg+xml" href="../assets/favicon.svg?v=2">
  <link rel="icon" type="image/png" sizes="48x48" href="../assets/favicon-48.png?v=2">
  <link rel="icon" type="image/png" sizes="96x96" href="../assets/favicon-96.png?v=2">
  <link rel="icon" type="image/png" sizes="192x192" href="../assets/favicon-192.png?v=2">
  <link rel="apple-touch-icon" sizes="180x180" href="../assets/apple-touch-icon.png?v=2">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="MetalWatch VI">
  <meta property="og:title" content="{html.escape(page_title)}">
  <meta property="og:description" content="{html.escape(page_desc)}">
  <meta property="og:url" content="{html.escape(canonical)}">
  <meta property="og:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta property="og:image:width" content="{img_w}">
  <meta property="og:image:height" content="{img_h}">
  <meta property="og:image:alt" content="{html.escape(page_title)}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{html.escape(page_title)}">
  <meta name="twitter:description" content="{html.escape(page_desc)}">
  <meta name="twitter:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta name="twitter:image:alt" content="{html.escape(page_title)}">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../style.css?v={css_ver}">
  <link rel="stylesheet" href="../hubs.css?v={hubs_css_ver}">
  <script type="application/ld+json">{jsonld}</script>
  <script>try{{if(localStorage.getItem('mw-theme')==='light')document.documentElement.setAttribute('data-theme','light');}}catch(_){{}}</script>{analytics_tag}
</head>
<body>
  <a class="skip-link" href="#benchmarks">Skip to benchmarks</a>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand-group">
        <a href="../" class="brand">
          <svg class="brand-ring" viewBox="0 0 28 28" fill="none" aria-hidden="true">
            <defs><linearGradient id="logoGrad" x1="0" y1="0" x2="28" y2="28" gradientUnits="userSpaceOnUse"><stop offset="0%" stop-color="#8b5cf6"/><stop offset="52%" stop-color="#ec4899"/><stop offset="100%" stop-color="#fb923c"/></linearGradient></defs>
            <circle cx="14" cy="14" r="10.5" stroke="url(#logoGrad)" stroke-width="3.6" stroke-dasharray="52 14" stroke-linecap="round"/>
          </svg>
          <span>MetalWatch <span class="brand-vi">VI</span></span>
        </a>
        <nav class="nav-links" aria-label="16 GB guide navigation">
          <a href="../playbook/" class="nav-pb">Playbook</a>
          <a href="../">← Full Tracker</a>
          <a href="#stacks">Best Stacks</a>
          <a href="#benchmarks">16 GB Benchmarks ({len(tests_16)})</a>
          <a href="#avoid">What Breaks</a>
          <a href="#faq">FAQ</a>
        </nav>
      </div>
      <div class="topbar-right">
        <div class="mc-hubs">{sibling_links}</div>
      </div>
    </div>
    <nav class="mobile-nav" aria-label="Quick sections">
      <a href="../playbook/" class="nav-pb">Playbook</a>
      <a href="../">← Full Tracker</a>
      <a href="#stacks">Best Stacks</a>
      <a href="#benchmarks">16 GB Benchmarks ({len(tests_16)})</a>
      <a href="#avoid">What Breaks</a>
      <a href="#faq">FAQ</a>
    </nav>
  </header>

  <main class="container main-wrap">
    <section class="hub-hero overall-card" style="margin-top:22px">
      <div class="hub-crumb"><a href="../">MetalWatch VI</a> / 16-18 GB Apple Silicon Survival Guide</div>
      <div class="micro-kicker">16-18 GB APPLE SILICON SURVIVAL GUIDE · EVERGREEN · UPDATED <time datetime="{html.escape(meta['last_updated_utc'])}">{html.escape(meta['last_updated_utc'])}</time></div>
      <h1 class="hub-h1">Can a 16 GB Mac Run VI? Real Benchmarks &amp; Setup Paths</h1>
      {verdict_capsule_16}
      <p class="rc-summary" style="margin-bottom:16px">Yes on Series S with the right stack. Across {len(tests_16)} audited 16-18 GB Apple Silicon runs, verified native peaks hit {html.escape(best_16_txt)} (zero Frame Gen).</p>
      <div class="pill-row">
        <span class="pill ps5">Series S Profile Only</span>
        <span class="pill warn">~11.8 GiB Metal Working Set</span>
        <span class="pill native">{len(tests_16)} Audited 16-18 GB Runs</span>
        <span class="pill">Native FPS Only · No Frame Gen</span>
      </div>
      <div class="hero-pills" style="margin-bottom:0">
        <a class="hero-cta glow" href="../?ram=16#mac-tests">Filter Full Dashboard for 16 GB →</a>
        <a class="hero-cta" href="../compare/">Compare {playable_n} Ports →</a>
        <a class="hero-cta" href="../air-mod/">Air Thermal Mod →</a>
        <a class="hero-cta" href="../bench/">Analyze Your Log →</a>
        <a class="hero-cta" href="../playbook/guides/mach-vm-uma/">Read UMA Memory Blueprint →</a>
        <a class="hero-cta" href="{bench_issue}" target="_blank" rel="noopener noreferrer" data-mw-kpi="submit-benchmark">Submit 16 GB Benchmark</a>
      </div>
    </section>

    {render_active_16gb_alert_html(projects, asset_prefix="../", on_16gb_page=True)}

    <section class="section-block" id="stacks">
      <div class="sec-head"><div>
        <div class="micro-kicker">PROVEN CONFIGURATIONS FOR UNIFIED MEMORY LIMITS</div>
        <h2 class="sec-title">Best Proven Stacks on 16-18 GB Macs</h2>
      </div></div>
      {stacks_cards}
    </section>

    <section class="section-block" id="benchmarks">
      <div class="sec-head"><div>
        <div class="micro-kicker">AUDITED 16-18 GB APPLE SILICON MEASUREMENTS · NO FRAME GEN</div>
        <h2 class="sec-title">Tested on 16-18 GB Macs ({len(tests_16)} audited runs)</h2>
      </div></div>
      <div class="hw-table-wrap" id="m6-16gb">
        <table class="hw-table mt-table">
          <caption>Audited 16-18 GB Apple Silicon benchmarks (M1-M6, unified RAM in GB, native FPS only without Frame Gen).</caption>
          <thead><tr>
            <th scope="col">Mac / Chip</th><th scope="col">RAM (GB)</th><th scope="col">Project</th><th scope="col">Stack</th>
            <th scope="col">Native FPS</th><th scope="col">Verification</th><th scope="col">Observed Result</th><th scope="col">Proof</th>
          </tr></thead>
          <tbody>{mt_rows}</tbody>
        </table>
      </div>
    </section>

    <section class="section-block" id="avoid">
      <div class="sec-head"><div>
        <div class="micro-kicker">UNIFIED MEMORY &amp; THERMAL BOTTLENECKS</div>
        <h2 class="sec-title">What Breaks on 16 GB Macs (and Why)</h2>
      </div></div>
      {avoid_cards}
    </section>

    <section class="section-block" id="faq">
      <div class="sec-head"><div>
        <div class="micro-kicker">16-18 GB APPLE SILICON TECHNICAL FAQ</div>
        <h2 class="sec-title">Frequently Asked Questions (16 GB Macs)</h2>
      </div></div>
      <div class="faq-list">{faq_blocks}</div>
    </section>
  </main>

  <footer class="footer">
    <div class="footer-inner">
      <div>{html.escape(meta["disclaimer"])}</div>
      <div class="footer-links">
        <a href="../">Full Tracker (EN)</a>
        <a href="../fixes/">Fixes</a>
        <a href="../es/">ES</a><a href="../fr/">FR</a><a href="../de/">DE</a><a href="../pt/">PT</a>
        <a href="../api/v1/latest.json">API</a>
        <a href="../latest.txt">latest.txt</a>
        <a href="{gh_url}" target="_blank" rel="noopener noreferrer">GitHub</a>
      </div>
    </div>
  </footer>
  <script>{FILE_LINKS_JS}{NOTE_TOGGLE_JS}</script>
</body>
</html>
"""


BENCH_CSS = """
.pb-qs { margin-top: 12px; border-top: 1px solid var(--border); padding-top: 10px; }
.pb-qs summary { list-style: none; display: flex; align-items: center; justify-content: space-between; gap: 12px; cursor: pointer; font-size: .82rem; font-weight: 700; }
.pb-qs ol { margin: 10px 0 0 18px; display: flex; flex-direction: column; gap: 6px; font-size: .82rem; color: var(--text-2); line-height: 1.5; }
.bn-guide-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; margin: 12px 0; }
.bn-guide-item { background: var(--card-2); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; font-size: 0.8rem; color: var(--text-2); line-height: 1.45; }
.bn-guide-item strong { color: var(--text); display: block; margin-bottom: 3px; }
.bn-guide-item code { font-family: var(--font-mono); font-size: 0.74rem; color: var(--pink); word-break: break-all; }
.bn-cmd-row { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 10px; }
.bn-cmd-preview { flex: 1; min-width: 240px; font-family: var(--font-mono); font-size: 0.72rem; background: var(--bg-2); border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; color: var(--text-2); overflow-x: auto; white-space: nowrap; }
.bn-demo-row { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; }
.bn-drop { border: 1.5px dashed var(--border-strong); border-radius: 12px; padding: 14px 16px; text-align: center; background: var(--card-2); color: var(--text-2); font-size: 0.84rem; cursor: pointer; transition: border-color .15s, background .15s; margin-bottom: 12px; }
.bn-drop:hover, .bn-drop.is-drag { border-color: var(--pink); background: rgba(236, 72, 153, 0.08); color: var(--text); }
.bn-drop strong { color: var(--text); text-decoration: underline; text-underline-offset: 3px; }
.bn-textarea { width: 100%; min-height: 170px; resize: vertical; font-family: var(--font-mono); font-size: 0.78rem; line-height: 1.45; background: var(--bg-2); color: var(--text); border: 1px solid var(--border-strong); border-radius: 10px; padding: 12px; margin-bottom: 14px; }
.bn-textarea:focus { outline: 2px solid var(--purple); outline-offset: 1px; }
.bn-form-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 16px; }
.bn-field { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.bn-field-wide { grid-column: span 2; }
.bn-field label { font-family: var(--font-mono); font-size: 0.68rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-3); }
.bn-field select, .bn-field input { width: 100%; min-width: 0; }
.bn-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.bn-status-msg { font-family: var(--font-mono); font-size: 0.76rem; color: var(--text-3); }
.bn-results-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-top: 18px; }
.bn-card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 18px; display: flex; flex-direction: column; gap: 10px; min-width: 0; }
.bn-card-kicker { font-family: var(--font-mono); font-size: 0.68rem; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase; color: var(--text-3); }
.bn-fps-hero { display: flex; align-items: baseline; flex-wrap: wrap; gap: 10px; }
.bn-fps-num { font-family: var(--font-mono); font-size: 2.15rem; font-weight: 900; letter-spacing: -0.03em; color: var(--text); line-height: 1.05; }
.bn-fps-unit { font-family: var(--font-mono); font-size: 0.85rem; font-weight: 700; color: var(--text-2); }
.bn-badge { display: inline-flex; align-items: center; gap: 6px; font-family: var(--font-mono); font-size: 0.72rem; font-weight: 700; padding: 4px 10px; border-radius: 999px; border: 1px solid transparent; width: fit-content; }
.bn-badge.ok { background: rgba(52, 211, 153, 0.14); border-color: rgba(52, 211, 153, 0.42); color: var(--green); }
.bn-badge.warn { background: rgba(251, 146, 60, 0.14); border-color: rgba(251, 146, 60, 0.45); color: var(--orange); }
.bn-badge.crit { background: rgba(248, 113, 113, 0.14); border-color: rgba(248, 113, 113, 0.45); color: var(--red); }
[data-theme="light"] .bn-badge.ok { color: #047857; }
[data-theme="light"] .bn-badge.warn { color: #c2410c; }
[data-theme="light"] .bn-badge.crit { color: #b91c1c; }
.bn-kv { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.bn-kv-box { background: var(--card-2); border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; }
.bn-kv-lbl { font-family: var(--font-mono); font-size: 0.66rem; color: var(--text-3); text-transform: uppercase; }
.bn-kv-val { font-family: var(--font-mono); font-size: 0.84rem; font-weight: 700; color: var(--text); margin-top: 2px; }
.bn-body { font-size: 0.85rem; line-height: 1.5; color: var(--text-2); margin: 0; }
.bn-ref-list { display: flex; flex-direction: column; gap: 6px; margin-top: 4px; }
.bn-ref-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; background: var(--card-2); border: 1px solid var(--border); border-radius: 8px; padding: 7px 10px; font-size: 0.78rem; color: var(--text-2); }
.bn-ref-row strong { color: var(--text); font-family: var(--font-mono); }
.bn-fix-list { display: flex; flex-direction: column; gap: 8px; }
.bn-fix-item { display: flex; flex-direction: column; gap: 3px; background: var(--card-2); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; text-decoration: none; transition: border-color .15s, background .15s; }
.bn-fix-item:hover { border-color: var(--pink); background: var(--card-hover); }
.bn-fix-title { font-size: 0.84rem; font-weight: 700; color: var(--text); }
.bn-fix-desc { font-size: 0.78rem; color: var(--text-2); line-height: 1.4; }
.bn-fix-path { font-family: var(--font-mono); font-size: 0.7rem; color: var(--pink); margin-top: 2px; }
.bn-summary-pre { font-family: var(--font-mono); font-size: 0.75rem; line-height: 1.5; background: var(--bg-2); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; color: var(--text); white-space: pre-wrap; word-break: break-word; margin: 0; }
.bn-share-btns { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 4px; }
@media (max-width: 900px) {
  .bn-form-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .bn-results-grid { grid-template-columns: 1fr; }
}
@media (max-width: 560px) {
  .bn-form-grid { grid-template-columns: 1fr; }
  .bn-field-wide { grid-column: span 1; }
}
"""

BENCH_JS = """
(function() {
  const BENCH_REFS = __BENCH_REFS__;
  const SPECS_CMD = __SPECS_CMD_JSON__;
  let isDemoLog = false;

  const DEMOS = {
    demo1: [
      "[WinMac score-bench.sh] timestamp=2026-12-10T18:42:00Z commit=c84f19a",
      "host: Model: Mac17,1 | Chip: Apple M5 | GPU: 10c | RAM: 16 GB | macOS: 27.2.1",
      "profile: Xbox Series S | preset: WINMAC_SET=16gb | res: 1280x720 (scale 1.0) | fg=OFF",
      "duration=45m n=540 min=17.8 p5=18.5 p10=19.1 med=22.4 mean=21.9 gpu_ms=41.2 frame_ms=44.6",
      "memory: working_set_gib=11.42 / 11.84 cliff | peak_ram_gib=13.6 | swap_mb=180 | gpu_errors=0",
      "status: 45 min crash-free warm cache; slight pressure near 11.84 GiB UMA cliff"
    ].join("\\n"),
    demo2: [
      "[MacBox GDK profile-harness.sh] MACBOX_METAL_STATS=1 commit=f0118a9",
      "device: Apple M3 Pro (14c) | RAM: 18 GB | macOS 27.2",
      "profile: Xbox Series S | FG_HUD=ON (2x Display) | 60 FPS FG (22 real) | 45.5 ms",
      "metal frame summary: samples=310 gpu_ms=45.4 frame_ms=45.5",
      "preloader: CS_VALID=0 (spatial fallback active, unsigned preloader)",
      "IOGPU: kIOGPUCommandBufferCallbackErrorPageFault (code 3) BIF0 fault | AGX: NOP | SubmissionsIgnored=2",
      "memory: working_set_gib=11.95 / 11.84 | peak_ram_gib=15.8"
    ].join("\\n"),
    demo3: [
      "[BareMetalVI tools/macos/bench.sh] Pure ARM64 + Direct Metal commit=91a4e2c",
      "device: Apple M4 Max (40c) | RAM: 48 GB | macOS 27.2.1",
      "profile: Xbox Series S | res: 1920x1080 | fg=OFF | samples=300 duration=25m",
      "perf: Median fps | 12.1 | wall 82.5 ms | cpu_union=73.4 ms | gpu_busy=39.0 ms",
      "thread_sync: lock_held=60.6 ms enc_cpu=9.8 ms hold_sync=4.2 ms",
      "memory: wired_gib=9.6 | peak_ram_gib=12.4 | gpu_errors=0"
    ].join("\\n")
  };

  const TRACK_OPTIONS = {
    hybrid: "Hybrid - Wine (Native ARM64 CrossArch or Rosetta 2) + Direct Metal (WinMac, Florida Driving Sim, HybridMac, ViceMac, MacBox GDK, ZverDVD)",
    pure_arm64: "Pure ARM64 + Direct Metal - Zero Wine, Zero Rosetta (BareMetalVI, shitisix, Rustory VI)",
    native_rosetta: "Native Metal + Rosetta 2 - Zero Wine, Zero D3DMetal (VIvid, Native-Victory, VIa/Mandy)",
    fast_track: "Fast Track - Wine (CrossArch or Rosetta 2) + D3DMetal or Mullion (vodka-macos, larp-macos, 3r1-MetalBridge, BetterXen, ScarlettMac)",
    native: "Zero-Wine / Native Metal (Hayt, Silica)",
    experimental: "PS5 / Vulkan / Experimental (AnyPS5-ARM, MoltenVK, FEXCore, other)"
  };

  const RT_OPTIONS = {
    stock: "Stock defaults / Not sure",
    hw: "Hardware Metal RT (M3+ ray queries - Full or Indoors)",
    sw: "Software / Compute BVH RT (default translated compute RT)",
    reduced: "Reduced switches (RT distance, cadence or alpha)",
    off: "RT / BVH Disabled (RT Off / BVH_BUILDER=0)"
  };

  const BUILD_TYPE_OPTIONS = {
    stock: "Stock release / unmodified main",
    custom: "Custom build (open PRs, local patches, or custom branch)",
    unsure: "Not sure"
  };

  const FG_MODE_OPTIONS = {
    off: "Frame Generation OFF (preferred - pure native FPS)",
    on_rendered: "FG ON during run, reporting rendered-only native FPS (includes FG GPU cost)"
  };

  const PROFILE_OPTIONS = {
    series_s: "Xbox Series S",
    series_x: "Xbox Series X",
    ps5: "PS5 (PPSA38500)",
    synthetic: "Synthetic fixture / Non-retail test",
    unknown: "Unknown / Not sure"
  };

  const SCENE_OPTIONS = {
    rush_hour: "Rush Hour (Standard Benchmark ~150s)",
    virage: "VIrage Reference (6-Zone Standard Benchmark)",
    builtin: "Built-in Port Benchmark (e.g., HybridMac 4m, WinMac 5m)",
    other_scripted: "Other Scripted Benchmark",
    menus: "Menus / Intro / Cutscene (non-gameplay)",
    prologue_cell: "Prologue - Cell / Corridor (light interior)",
    prologue_mixed: "Prologue - Interior / Rooftop / Street Chase (mixed)",
    boat: "Chapter 1 - Boat & Water Sequence (GPU-heavy exterior)",
    open_world: "Open World - Free Roam / Driving / City / Highway (heaviest)",
    replay: "Automated Replay / Headless (e.g., fixed-camera / frame replay)",
    unknown: "Unknown / Not stated"
  };

  const elInput = document.getElementById("bn-input");
  const elFile = document.getElementById("bn-file");
  const elDrop = document.getElementById("bn-drop");
  const elChip = document.getElementById("bn-chip");
  const elRam = document.getElementById("bn-ram");
  const elPort = document.getElementById("bn-port");
  const elFg = document.getElementById("bn-fg");
  const elProfile = document.getElementById("bn-profile");
  const elScene = document.getElementById("bn-scene");
  const elCommit = document.getElementById("bn-commit");
  const elRun = document.getElementById("bn-run");
  const elClear = document.getElementById("bn-clear");
  const elStatus = document.getElementById("bn-status");
  const elResults = document.getElementById("bn-results");
  const elCopySpecs = document.getElementById("bn-copy-specs");
  const elCopySum = document.getElementById("bn-copy-sum");
  const elIssueLink = document.getElementById("bn-issue-link");

  function escHtml(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function copyText(txt, btn, origLabel) {
    const markCopied = () => {
      if (!btn) return;
      btn.textContent = "Copied!";
      setTimeout(() => { btn.textContent = origLabel; }, 1600);
    };
    const fallbackCopy = () => {
      try {
        const ta = document.createElement("textarea");
        ta.value = txt;
        ta.setAttribute("readonly", "");
        ta.style.position = "fixed";
        ta.style.top = "-9999px";
        ta.style.left = "-9999px";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        ta.setSelectionRange(0, txt.length);
        const ok = document.execCommand("copy");
        document.body.removeChild(ta);
        if (ok) markCopied();
      } catch (_e) {}
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(txt).then(markCopied).catch(fallbackCopy);
    } else {
      fallbackCopy();
    }
  }

  if (elCopySpecs) {
    elCopySpecs.addEventListener("click", () => copyText(SPECS_CMD, elCopySpecs, "Copy Mac Specs Command"));
  }

  document.querySelectorAll("[data-demo]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const k = btn.getAttribute("data-demo");
      if (DEMOS[k]) {
        elInput.value = DEMOS[k];
        elChip.value = "auto";
        elRam.value = "auto";
        elPort.value = "auto";
        elFg.value = "auto";
        elProfile.value = "auto";
        if (elScene) elScene.value = "auto";
        elCommit.value = "";
        isDemoLog = true;
        runAnalysis();
      }
    });
  });

  if (elInput) {
    elInput.addEventListener("input", () => {
      isDemoLog = false;
    });
  }

  function loadFile(file) {
    if (!file) return;
    isDemoLog = false;
    if (file.size > 2 * 1024 * 1024) {
      elStatus.textContent = "File too large (max 2 MB). Paste the relevant summary lines instead.";
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      isDemoLog = false;
      elInput.value = String(reader.result || "");
      elStatus.textContent = "Loaded " + file.name + " locally (" + Math.round(file.size / 1024) + " KB).";
      runAnalysis();
    };
    reader.readAsText(file);
  }

  if (elDrop && elFile) {
    elDrop.addEventListener("click", () => elFile.click());
    elDrop.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); elFile.click(); }
    });
    elFile.addEventListener("change", () => {
      if (elFile.files && elFile.files[0]) loadFile(elFile.files[0]);
    });
    ["dragenter", "dragover"].forEach((ev) => {
      elDrop.addEventListener(ev, (e) => { e.preventDefault(); elDrop.classList.add("is-drag"); });
    });
    ["dragleave", "drop"].forEach((ev) => {
      elDrop.addEventListener(ev, (e) => { e.preventDefault(); elDrop.classList.remove("is-drag"); });
    });
    elDrop.addEventListener("drop", (e) => {
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]) {
        loadFile(e.dataTransfer.files[0]);
      }
    });
  }

  if (elClear) {
    elClear.addEventListener("click", () => {
      isDemoLog = false;
      elInput.value = "";
      elCommit.value = "";
      elStatus.textContent = "";
      elResults.hidden = true;
    });
  }

  function scrubPrivacy(text) {
    const brandRe = new RegExp("\\\\b(?:grand\\\\s+theft\\\\s+auto|gt" + "a\\\\s*(?:6|vi)|gt" + "a6|rock" + "star(?:\\\\s+games)?|ta" + "ke[- ]?two)\\\\b", "gi");
    return String(text || "")
      .replace(/\\/Users\\/[^/\\s]+\\//g, "/Users/<redacted>/")
      .replace(/\\b\\S+\\.(?:exe|app|dmg|pkg|dylib|iso|xex)\\b/gi, "<binary>")
      .replace(/\\b(?:\\d{1,3}\\.){3}\\d{1,3}\\b/g, "<ip-redacted>")
      .replace(brandRe, "<redacted>");
  }

  function firstMatch(text, re) {
    const m = text.match(re);
    return m ? m[1] : null;
  }

  function detectChip(raw) {
    if (elChip.value !== "auto") return elChip.value;
    const m = raw.match(/Apple\\s+(M[1-6](?:\\s+(?:Pro|Max|Ultra))?)/i) || raw.match(/\\b(M[1-6]\\s+(?:Pro|Max|Ultra))\\b/i) || raw.match(/\\b(M[1-6])\\b/i);
    if (!m) return "Apple Silicon (Unspecified)";
    const norm = m[1].replace(/\\s+/g, " ").trim();
    const titled = norm.charAt(0).toUpperCase() + norm.slice(1).replace(/\\b(pro|max|ultra)\\b/i, (x) => x.charAt(0).toUpperCase() + x.slice(1).toLowerCase());
    return "Apple " + titled;
  }

  function chipFamily(chipStr) {
    const m = String(chipStr).match(/M([1-6])/i);
    return m ? ("m" + m[1]) : "";
  }

  function detectRam(raw) {
    if (elRam.value !== "auto") return parseInt(elRam.value, 10);
    const m = raw.match(/(?:RAM|memsize|memory)\\s*[:=]?\\s*(\\d{2,3})\\s*GB/i) || raw.match(/\\b(16|18|24|32|36|48|64|96|128|256)\\s*GB\\b/i);
    if (m) return parseInt(m[1], 10);
    const mBytes = raw.match(/(?:hw\\.memsize|memsize)\\s*[:=]?\\s*(\\d{10,12})\\b/i);
    if (mBytes) return Math.round(parseInt(mBytes[1], 10) / 1073741824);
    return null;
  }

  function detectPort(raw) {
    if (elPort.value !== "auto") return elPort.value;
    if (/\\bhayt\\b/i.test(raw)) return "Hayt (dartersfloss)";
    if (/\\bvicemac\\b/i.test(raw)) return "ViceMac";
    if (/winmac|score-bench\\.sh|WINMAC_SET/i.test(raw)) return "WinMac (sahib453)";
    if (/florida[\\s-]*driving[\\s-]*sim|RobinWithoutBatman|Runtime:\\s*Native\\s+ARM64\\s*\\(CrossArchitecture\\)/i.test(raw)) return "Florida Driving Sim";
    if (/hybridmac|TheHandsomeShr3k/i.test(raw)) return "HybridMac (TheHandsomeShr3k)";
    if (/vodka-macos|D3DM_MTL4|\\bvodka\\b/i.test(raw)) return "vodka-macos (mathiash98)";
    if (/baremetalvi|tools\\/macos\\/bench\\.sh|BAREMETAL_/i.test(raw)) return "BareMetalVI";
    if (/neonframes/i.test(raw)) return "MacBox GDK · NeonFrames (Stefan2142)";
    if (/0xjohnny/i.test(raw)) return "MacBox GDK (0xjohnny Direct Metal)";
    if (/3r1[\\s-]*(?:metalbridge|graphics)/i.test(raw)) return "3r1 MetalBridge (ex 3r1 Graphics)";
    if (/\\bmixvi\\b|mixviteam/i.test(raw)) return "mixVI (mixVITeam)";
    if (/\\bvine\\b|vine-macos|eleshvaishnav/i.test(raw)) return "VIne (EleshVaishnav)";
    if (/sebmac|victory-sebmac/i.test(raw)) return "VIctory-SebMac";
    if (/\\btroy\\b|fugegate/i.test(raw)) return "Troy (fugegate)";
    if (/\\bvivid\\b|deya012/i.test(raw)) return "VIvid (Deya012 Native Metal · 16 GB)";
    if (/shitisix/i.test(raw)) return "shitisix Native-Victory (ARM64)";
    if (/leonida[\\s-]*native|lakshansivakumar/i.test(raw)) return "Leonida Native (LakshanSivakumar)";
    if (/arnaldocarpi|mar[eé]\\s*\\(/i.test(raw)) return "Maré (arnaldocarpi)";
    if (/mandy-macos|via\\s*\\(mandy/i.test(raw)) return "VIa (Mandy-MacOS)";
    if (/larp-macos|baghdady92usa/i.test(raw)) return "larp-macos (baghdady92usa)";
    if (/scarlettmac|fps-report\\.py/i.test(raw)) return "ScarlettMac";
    if (/zverdvd|Animacustoms/i.test(raw)) return "ZverDVD M1 Max (Animacustoms)";
    if (/\\bsilica\\b|Silica01/i.test(raw)) return "Silica";
    if (/forjavi/i.test(raw)) return "ForjaVI (devkingsos)";
    if (/metalx/i.test(raw)) return "MetalX (saltignefer / @Jolymmiels)";
    if (/rustory/i.test(raw)) return "Rustory VI";
    if (/macbox|MACBOX_METAL_STATS|profile-harness\\.sh|srt54558/i.test(raw)) return "MacBox GDK · srt54558 Fork (@1kristijan)";
    if (/Real\\s+FPS,\\s*median/i.test(raw) && /CrossArch/i.test(raw)) return "vodka-macos (mathiash98)";
    if (/\\bVICTORY_[A-Z0-9_]+/.test(raw)) return "ZverDVD M1 Max (Animacustoms)";
    return "Other / Unspecified";
  }

  function mapTrackOption(port, raw) {
    if (/Hayt|Silica/i.test(port)) return TRACK_OPTIONS.native;
    if (/BareMetalVI|Rustory|shitisix/i.test(port)) return TRACK_OPTIONS.pure_arm64;
    if (/VIvid|Mandy|Leonida Native|Mar[eé]|Native-Victory/i.test(port)) return TRACK_OPTIONS.native_rosetta;
    if (/vodka-macos|larp-macos|3r1|BetterXen|ScarlettMac/i.test(port)) return TRACK_OPTIONS.fast_track;
    if (/WinMac|Florida Driving Sim|HybridMac|ViceMac|MacBox|ForjaVI|MetalX|mixVI|VIne|Troy|ZverDVD|VIctory-SebMac/i.test(port)) return TRACK_OPTIONS.hybrid;
    if (/PS5|PPSA38500|MoltenVK|FEXCore|AnyPS5/i.test(raw || "")) return TRACK_OPTIONS.experimental;
    if (/D3DM_MTL4|D3DMetal|Mullion/i.test(raw || "")) return TRACK_OPTIONS.fast_track;
    return TRACK_OPTIONS.hybrid;
  }

  function detectRayTracing(raw) {
    if (/RT[_ -](?:MAX_DIST|GI_CADENCE|SKIP_ALPHA|reduced)|Reduced switches/i.test(raw)) return RT_OPTIONS.reduced;
    if (/\\bRT[ :=]+(?:Full|Indoors|Hardware)\\b/i.test(raw)) return RT_OPTIONS.hw;
    if (/\\bRT[ :=]+Software\\b/i.test(raw)) return RT_OPTIONS.sw;
    if (/RT\\s*[:=]\\s*(?:HW\\s*RT\\s*)?(?:Off|Disabled|None|0)\\b|\\bRT\\s+Off\\b|\\bno[- ]?RT\\b|BVH_BUILDER\\s*=\\s*0|METAL_RT\\s*=\\s*0|RT\\s*skip/i.test(raw)) {
      return RT_OPTIONS.off;
    }
    if (/RT\\s*[:=]\\s*HW\\s*RT(?:\\s+(?:Full|Indoors))?|\\bHW\\s*(?:Metal\\s*)?RT\\b|Hardware\\s+(?:Metal\\s+)?RT|--hardware-rays|METAL_RT\\s*=\\s*1/i.test(raw)) {
      return RT_OPTIONS.hw;
    }
    if (/Software\\s*(?:\\/|\\s+)?(?:Compute\\s+)?BVH|Compute\\s+RT|\\bBVH\\b/i.test(raw)) {
      return RT_OPTIONS.sw;
    }
    return RT_OPTIONS.stock;
  }

  function detectBuildType(raw) {
    if (/custom\\s+build|local\\s+(?:patch|tweak|mod)|open\\s+PR|PR\\s*#\\d+|main(?:\\s+\\(?[0-9a-f]{7,40}\\)?)?\\s*\\+\\s*#\\d+|custom\\s+branch|non[- ]?stock|dirty\\b/i.test(raw)) {
      return BUILD_TYPE_OPTIONS.custom;
    }
    if (/unmodified\\s+main|stock\\s+(?:release|main|defaults?)|\\bv\\d+\\.\\d+\\.\\d+\\b|\\bcommit[=:\\s]+[0-9a-f]{7,12}\\b/i.test(raw)) {
      return BUILD_TYPE_OPTIONS.stock;
    }
    return BUILD_TYPE_OPTIONS.unsure;
  }

  function detectProfile(raw) {
    if (elProfile.value !== "auto") return elProfile.value;
    if (/PPSA38500|PS5/i.test(raw)) return PROFILE_OPTIONS.ps5;
    if (/Series\\s*X/i.test(raw)) return PROFILE_OPTIONS.series_x;
    if (/Series\\s*S/i.test(raw)) return PROFILE_OPTIONS.series_s;
    if (/synthetic|fixture/i.test(raw)) return PROFILE_OPTIONS.synthetic;
    return PROFILE_OPTIONS.unknown;
  }

  function detectScene(raw) {
    if (elScene && elScene.value && elScene.value !== "auto") return elScene.value;
    if (/rush\\s+hour/i.test(raw)) return SCENE_OPTIONS.rush_hour;
    if (/virage|6[- ]zone\\s+reference/i.test(raw)) return SCENE_OPTIONS.virage;
    if (/built[- ]in\\b|score-bench\\.sh|bench-native\\.sh|bench\\.sh|4m\\s+(?:built[- ]in|benchmark)|5m\\s+(?:built[- ]in|benchmark)/i.test(raw)) return SCENE_OPTIONS.builtin;
    if (/scripted\\s+(?:benchmark|camera|pan|flyover)|abba\\s+\\d+-zone/i.test(raw)) return SCENE_OPTIONS.other_scripted;
    if (/headless|fixed[- ]camera|automated\\s+replay|frame\\s+replay/i.test(raw)) return SCENE_OPTIONS.replay;
    if (/prologue[^\\n]{0,40}(?:cell|corridor)|prison\\s*(?:cell|corridor)/i.test(raw)) return SCENE_OPTIONS.prologue_cell;
    if (/\\bprologue\\b|rooftop|street\\s+chase/i.test(raw)) return SCENE_OPTIONS.prologue_mixed;
    if (/\\bboat\\b|chapter\\s*1\\b|water\\s+sequence/i.test(raw)) return SCENE_OPTIONS.boat;
    if (/open[- ]world|free[- ]?roam|\\bdriving\\b|\\bhighway\\b|city\\s+play/i.test(raw)) return SCENE_OPTIONS.open_world;
    if (/\\bmenus?\\b|main\\s+menu|\\bintro\\b|\\bcutscene\\b/i.test(raw)) return SCENE_OPTIONS.menus;
    return SCENE_OPTIONS.unknown;
  }

  function readBenchRecord(input) {
    let data = {};
    const raw = input.replace(/^[ \\t]*MW_BENCH_V22[ \\t]+([^\\r\\n]*)/gm, (_, line) => {
      try {
        const row = JSON.parse(line);
        if (row && typeof row === "object" && !Array.isArray(row)) data = row;
      } catch (_) { /* A truncated summary must not break plain-text parsing. */ }
      return "";
    });
    const hw = data.hardware || data.hw || {};
    const field = (...keys) => {
      for (const source of [data, hw, data.extended]) {
        if (!source || typeof source !== "object") continue;
        for (const key of keys) {
          const v = source[key];
          if (typeof v === "number" || typeof v === "string" || typeof v === "boolean") return String(v).trim();
        }
      }
      return "";
    };
    const num = (...keys) => {
      const v = field(...keys);
      return /^\\d+(?:\\.\\d+)?$/.test(v) && Number.isFinite(Number(v)) ? v : "";
    };
    const res = (key) => {
      const v = field(key);
      return /^\\d{3,5}\\s*[x×]\\s*\\d{3,5}$/i.test(v) ? v.replace(/\\s*[x×]\\s*/i, "x") : "";
    };
    const fg = field("fg", "frame_generation");
    const rt = field("rt", "rt_mode").toLowerCase().replace(/[_-]/g, " ").replace(/^hw /, "");
    const rtModes = {full: "Full", hw: "Hardware", indoors: "Indoors", reduced: "Reduced switches",
      "reduced switches": "Reduced switches", off: "Off", "0": "Off", sw: "Software"};
    const wdRaw = field("world_density", "density", "world").toLowerCase().replace(/[_-]+/g, " ");
    const wdMap = {full: "World: Full", "100": "World: Full", "100%": "World: Full", stock: "World: Full",
      balanced: "World: Balanced", light: "World: Light", reduced: "World: Light", low: "World: Light"};
    const worldDensity = Object.prototype.hasOwnProperty.call(wdMap, wdRaw)
      ? wdMap[wdRaw]
      : (/^\\d{2,3}\\/\\d{2,3}(?:\\/\\d{2,3})?$/.test(wdRaw) ? ("World: " + wdRaw) : "");
    const pwRaw = field("power", "power_source").toLowerCase().replace(/[_-]+/g, " ");
    const power = /^(?:ac|ac power|plugged|plugged in|adapter|power adapter)$/.test(pwRaw)
      ? "AC power"
      : (/^battery$/.test(pwRaw) ? "Battery" : "");
    return {
      raw, field, num, hardware: typeof hw === "string" ? hw : "",
      fg: /^(?:1|on|true|on_excluded)$/i.test(fg) ? true : (/^(?:0|off|false)$/i.test(fg) ? false : null),
      rt: Object.prototype.hasOwnProperty.call(rtModes, rt) ? rtModes[rt] : "",
      resolution: res("res_in") ? [res("res_in"), res("res_out")].filter(Boolean).join("->") : "",
      worldDensity,
      power
    };
  }

  function runAnalysis() {
    const input = (elInput.value || "").trim();
    if (!input) {
      elStatus.textContent = "Paste a log or click one of the 3 demos above first.";
      return;
    }
    elStatus.textContent = "Analyzed locally in browser (0 bytes uploaded).";

    const record = readBenchRecord(input);
    const {raw, field, num} = record;
    const hardware = [field("chip", "soc"), record.hardware].join(" ");
    const chip = chipFamily(hardware) ? detectChip(hardware) : detectChip(raw);
    const fam = chipFamily(chip);
    const ramGb = num("ram_gb", "ram");
    const ram = elRam.value === "auto" && ramGb ? Number(ramGb) : detectRam(hardware) || detectRam(raw);
    const port = detectPort(field("project", "port") || raw);
    const trackOpt = mapTrackOption(port, raw);
    const profile = detectProfile(field("profile") || raw);
    const scene = detectScene(field("scene", "bench").replace(/_/g, " ") || raw);

    const commitMatch = firstMatch(field("commit", "sha"), /^([0-9a-f]{7,12})$/i)
      || firstMatch(raw, /(?:commit|sha|rev)[=:\\s]+([0-9a-f]{7,12})/i)
      || firstMatch(raw, /(AmericasLauncher\\s+v[0-9.]+)/i)
      || firstMatch(raw, /\\b(v\\d+\\.\\d+(?:\\.\\d+)?)\\b/i);
    const commitVal = (elCommit.value || "").trim() || commitMatch || "";
    if (!elCommit.value && commitMatch) elCommit.value = commitMatch;

    const medNum = (arr) => {
      const a = arr.slice().sort((x, y) => x - y);
      const k = Math.floor(a.length / 2);
      return a.length % 2 === 1 ? a[k] : (a[k - 1] + a[k]) / 2;
    };

    const sumLineRe = /metal frame summary[^\\n]*/gi;
    const sumPairs = [];
    let sl;
    while ((sl = sumLineRe.exec(raw)) !== null) {
      const line = sl[0];
      const fmVal = firstMatch(line, /\\bframe_ms\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i);
      const gmVal = firstMatch(line, /\\bgpu_ms\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i);
      if (fmVal && gmVal) sumPairs.push({ f: parseFloat(fmVal), g: parseFloat(gmVal) });
    }
    const warmPairs = sumPairs.filter((p) => p.g >= 5.0 && p.f < 500.0);
    const pickPairs = warmPairs.length ? warmPairs : sumPairs;

    const frameMsFallback = firstMatch(raw, /\\bframe_ms\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i)
      || firstMatch(raw, /\\b(?:Median\\s+frame\\s+time|Frame\\s+time|Frame|wall)[\\s|:=]+([0-9]+(?:\\.[0-9]+)?)\\s*ms\\b/i)
      || firstMatch(raw, /\\b([0-9]+(?:\\.[0-9]+)?)\\s*ms\\s+frame\\b/i)
      || firstMatch(raw, /\\bcpu_union\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i);
    const frameMsCandidate = Number(num("frame_ms")) || (pickPairs.length ? (Math.round(medNum(pickPairs.map((p) => p.f)) * 10) / 10) : (frameMsFallback ? parseFloat(frameMsFallback) : null));
    const frameMs = (frameMsCandidate !== null && !isNaN(frameMsCandidate) && frameMsCandidate > 0 && frameMsCandidate < 5000) ? frameMsCandidate : null;

    const winGpuMs = firstMatch(raw, /\\bGPU\\s+([0-9]+(?:\\.[0-9]+)?)\\s*ms(?:\\/frame)?\\b/i)
      || firstMatch(raw, /\\b([0-9]+(?:\\.[0-9]+)?)\\s*ms\\s+GPU\\b/i);
    const gpuMsExplicit = winGpuMs || firstMatch(raw, /\\b(?:gpu_ms|gpu_busy_ms|gpu_busy|gpu_union|GPU\\s+time|GPU\\s+busy[^0-9\\n]{0,16})[\\s|:=]+([0-9]+(?:\\.[0-9]+)?)\\s*ms\\b/i);
    const gpuMsUnitless = firstMatch(raw, /\\bgpu_ms\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)(?![0-9.])(?!\\s*%)/i);
    const gpuBusyUnitless = firstMatch(raw, /\\bgpu_busy\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)(?![0-9.])(?!\\s*%)/i);
    const gpuBusyCandidate = (gpuBusyUnitless && parseFloat(gpuBusyUnitless) > 1.0 && (!frameMs || parseFloat(gpuBusyUnitless) <= frameMs * 1.35)) ? gpuBusyUnitless : null;
    const gpuMsRaw = num("gpu_ms") || (pickPairs.length ? String(Math.round(medNum(pickPairs.map((p) => p.g)) * 100) / 100) : null) || gpuMsExplicit || gpuMsUnitless || gpuBusyCandidate;
    const gpuMsStr = (gpuMsRaw && parseFloat(gpuMsRaw) >= 2.0 && parseFloat(gpuMsRaw) < 5000) ? gpuMsRaw : null;
    const gpuMs = gpuMsStr ? parseFloat(gpuMsStr) : null;

    const frameCeiling = (frameMs && frameMs >= 4) ? (1000.0 / frameMs) : null;
    const msCeiling = (gpuMs || frameMs) ? (1000.0 / Math.max(gpuMs || 0, frameMs || 0)) : null;

    const fgHudPairA = raw.match(/(\\d+(?:\\.\\d+)?)\\s*FPS\\s*FG\\s*\\(\\s*(\\d+(?:\\.\\d+)?)\\s*real\\s*\\)/i);
    const fgHudPairB = raw.match(/(\\d+(?:\\.\\d+)?)\\s*real\\s*FPS\\s*\\/\\s*(\\d+(?:\\.\\d+)?)\\s*(?:displayed|FG)/i);
    const explicitFg = /FG_HUD\\s*=\\s*ON|Frame\\s+Generation\\s*(?:ON|enabled|2x|3x)|Frame\\s+Interpolation|METALFX_FI\\s*=\\s*1|2x\\s+Display|\\bfg\\s*[:=]\\s*ON\\b|(?:AMD\\s+Redstone|MetalFX)\\s+FG\\s+ON\\b|rendered[- ]only\\s+native\\s+FPS/i.test(raw);
    const fgMode = elFg.value !== "auto" || record.fg === null ? elFg.value : (record.fg ? "on" : "off");
    const fgFlagged = (fgMode === "on") || (fgMode !== "off" && Boolean(fgHudPairA || fgHudPairB || explicitFg));

    let sanityRejected = false;
    const validFpsVal = (s) => {
      if (!s) return null;
      const v = parseFloat(s);
      if (isNaN(v) || v <= 0 || v > 240) {
        if (!isNaN(v) && v > 240) sanityRejected = true;
        return null;
      }
      if (frameCeiling && !fgFlagged && v > frameCeiling * 2.2) {
        sanityRejected = true;
        return null;
      }
      return v;
    };
    const validDispVal = (s) => {
      if (!s) return null;
      const v = parseFloat(s);
      return (!isNaN(v) && v > 0 && v <= 480) ? v : null;
    };

    const nativeEqRaw = firstMatch(raw, /\\bnative_fps\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i);
    const medFpsRaw = firstMatch(raw, /\\b(?:median_fps|fps_median|med_fps|p50_fps|med)\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i)
      || firstMatch(raw, /\\bMedian\\s+fps[\\s|:=]+([0-9]+(?:\\.[0-9]+)?)/i)
      || firstMatch(raw, /\\b(?:Real\\s+FPS\\s*,?\\s*median|Median\\s+native\\s+FPS|Native\\s+FPS\\s*\\(median\\)|FPS\\s*\\(median\\))\\s*[:=|]\\s*([0-9]+(?:\\.[0-9]+)?)/i)
      || firstMatch(raw, /\\b([0-9]+(?:\\.[0-9]+)?)\\s*(?:native\\s+)?FPS\\s+med(?:ian)?\\b/i)
      || firstMatch(raw, /\\b([0-9]+(?:\\.[0-9]+)?)\\s*med(?:ian)?\\s+(?:native\\s+)?FPS\\b/i)
      || firstMatch(raw, /\\b([0-9]+(?:\\.[0-9]+)?)\\s*(?:FPS\\s*)?\\(\\s*Real\\s+FPS\\s*,?\\s*median\\s*\\)/i)
      || firstMatch(raw, /\\b([0-9]+(?:\\.[0-9]+)?)\\s*med\\b(?!\\s*ms)/i);
    const avgFpsRaw = firstMatch(raw, /\\b(?:avg_fps|fps_avg|mean_fps|mean)\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i)
      || firstMatch(raw, /\\b(?:Real\\s+FPS\\s*,?\\s*(?:avg|mean)|Avg(?:erage)?\\s+(?:native\\s+)?FPS|Mean\\s+(?:native\\s+)?FPS|Native\\s+FPS\\s*\\(avg\\)|FPS\\s*\\(avg\\))\\s*[:=|]\\s*([0-9]+(?:\\.[0-9]+)?)/i)
      || firstMatch(raw, /\\b([0-9]+(?:\\.[0-9]+)?)\\s*(?:native\\s+)?FPS\\s+(?:avg|mean)\\b/i)
      || firstMatch(raw, /\\b([0-9]+(?:\\.[0-9]+)?)\\s*(?:avg|mean)\\s+(?:native\\s+)?FPS\\b/i)
      || firstMatch(raw, /\\b([0-9]+(?:\\.[0-9]+)?)\\s*avg\\b(?!\\s*ms)/i);
    const nativeLabelRaw = firstMatch(raw, /\\b([0-9]+(?:\\.[0-9]+)?)\\s*(?:native|rendered(?:[- ]only)?|real)\\s+FPS\\b(?!\\s*(?:med|median|avg|mean)\\b)/i)
      || firstMatch(raw, /\\b(?:native|rendered(?:[- ]only)?|real)\\s+FPS\\s*[:=]\\s*([0-9]+(?:\\.[0-9]+)?)/i);
    const genericFpsRaw = firstMatch(raw, /\\b(?:avg_fps|median_fps|fps_avg|fps_median|fps)\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i)
      || firstMatch(raw, /\\b([0-9]+(?:\\.[0-9]+)?)\\s*FPS\\b/i);
    const dispFpsRaw = firstMatch(raw, /\\b(?:displayed_fps|fg_fps)\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i);

    const recordMedian = validFpsVal(num("fps_median", "median_fps", "fps_med", "median"));
    const recordAvg = validFpsVal(num("fps_avg", "avg_fps", "avg", "native_fps") || (!fgFlagged && num("fps")));
    const recordFps = recordMedian !== null || recordAvg !== null;
    let fpsMedian = recordFps ? recordMedian : validFpsVal(medFpsRaw);
    let fpsAvg = recordFps ? recordAvg : validFpsVal(avgFpsRaw);
    const nativeEqVal = recordFps ? null : validFpsVal(nativeEqRaw);
    const nativeLabelVal = validFpsVal(nativeLabelRaw);
    const genericFpsVal = validFpsVal(genericFpsRaw);
    if (fpsAvg === null && nativeEqVal !== null && fpsMedian !== null) {
      fpsAvg = nativeEqVal;
    }

    const p5FpsStr = firstMatch(raw, /\\bp5\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i);
    let minFpsStr = firstMatch(raw, /\\bmin\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i);
    const low1FpsStr = num("low1", "low1_fps", "fps_low1") || firstMatch(raw, /(?:^|[^\\d.])(?:1%\\s*low|low1(?:_fps)?)\\s*[:=]?\\s*([0-9]+(?:\\.[0-9]+)?)/i)
      || firstMatch(raw, /\\b(\\d+(?:\\.\\d+)?)\\s+(?:FPS\\s+)?1%\\s*low\\b/i);
    const p10FpsStr = num("p10", "p10_fps") || firstMatch(raw, /\\bp10\\s*[=:]?\\s*([0-9]+(?:\\.[0-9]+)?)/i);
    const slow5sStr = firstMatch(raw, /slowest\\s*5\\s*s\\s*[=:]?\\s*([0-9]+(?:\\.[0-9]+)?)/i);
    const hitches100Str = num("frames_gt100ms", "hitches_gt100ms", "hitches_100ms") || firstMatch(raw, /\\b(\\d+)\\s+(?:frames|hitches)\\s*>\\s*100\\s*ms\\b/i)
      || firstMatch(raw, /hitches\\s*>\\s*100\\s*ms\\s*[:=]\\s*(\\d+)\\b/i);
    let samplesStr = firstMatch(raw, /\\bsamples\\s*[=:]\\s*(\\d+)/i) || firstMatch(raw, /\\bn\\s*=\\s*(\\d+)/i);
    const seconds = num("duration_s", "dur_s", "measured_s", "duration_sec", "duration");
    const minutes = num("duration_min", "dur_min");
    const durStr = (seconds && seconds + "s") || (minutes && minutes + "m")
      || firstMatch(field("duration"), /^(\\d+(?:\\.\\d+)?[mhs])$/i)
      || firstMatch(raw, /duration\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?\\s*[mhs](?:\\s*[0-9]+s)?)/i)
      || firstMatch(raw, /\\b([0-9]+m\\s*[0-9]+s)\\b/i)
      || firstMatch(raw, /\\b([0-9]+\\s*(?:min|m|h))\\s+crash[- ]?free\\b/i);

    let nativeFps = (fpsMedian !== null)
      ? fpsMedian
      : (nativeEqVal !== null ? nativeEqVal : (nativeLabelVal !== null ? nativeLabelVal : (fpsAvg !== null ? fpsAvg : genericFpsVal)));
    let displayedFps = validDispVal(dispFpsRaw) || validDispVal(genericFpsRaw);

    let fgDetected = false;
    let fgReason = "No Frame Generation flags or timing mismatch found.";
    if (recordFps) {
      nativeFps = recordMedian ?? recordAvg;
      displayedFps = null;
    } else if (fgHudPairA) {
      displayedFps = validDispVal(fgHudPairA[1]);
      nativeFps = validFpsVal(fgHudPairA[2]);
      fgDetected = true;
      fgReason = "Explicit Frame Generation HUD pair detected (" + (displayedFps !== null ? displayedFps.toFixed(1) : "?") + " FG vs " + (nativeFps !== null ? nativeFps.toFixed(1) : "?") + " real native FPS). Reporting real physical Native FPS only.";
    } else if (fgHudPairB) {
      nativeFps = validFpsVal(fgHudPairB[1]);
      displayedFps = validDispVal(fgHudPairB[2]);
      fgDetected = true;
      fgReason = "Explicit Frame Generation HUD pair detected (" + (displayedFps !== null ? displayedFps.toFixed(1) : "?") + " displayed vs " + (nativeFps !== null ? nativeFps.toFixed(1) : "?") + " real native FPS). Reporting real physical Native FPS only.";
    } else if (fpsMedian === null && fpsAvg === null && nativeEqVal === null && nativeLabelVal === null) {
      const fpsListRe = /(?:\\b([0-9]+(?:\\.[0-9]+)?)\\s*fps\\b|\\bfps\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?))/gi;
      const allSamples = [];
      let fm;
      while ((fm = fpsListRe.exec(raw)) !== null) {
        const v = parseFloat(fm[1] || fm[2]);
        if (!isNaN(v) && v > 0 && v <= 240 && (!frameCeiling || fgFlagged || v <= frameCeiling * 2.2)) {
          allSamples.push(v);
        } else if (!isNaN(v) && v > 240) {
          sanityRejected = true;
        }
      }
      if (allSamples.length >= 2) {
        const sorted = allSamples.slice().sort((a, b) => a - b);
        const mid = Math.floor(sorted.length / 2);
        const p50 = (sorted.length % 2 === 1) ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
        const meanVal = allSamples.reduce((acc, v) => acc + v, 0) / allSamples.length;
        nativeFps = Math.round(p50 * 10) / 10;
        fpsMedian = nativeFps;
        fpsAvg = Math.round(meanVal * 10) / 10;
        if (!minFpsStr) minFpsStr = sorted[0].toFixed(1);
        if (!samplesStr) samplesStr = String(allSamples.length);
      }
    }

    let fgBlockedNoNative = false;
    const hasExplicitNative = Boolean(
      recordFps || fgHudPairA || fgHudPairB || nativeEqVal !== null || nativeLabelVal !== null
      || /\\b(?:real|native|rendered(?:[- ]only)?)\\s+(?:fps|frames?)\\b/i.test(raw)
    );
    if (fgMode === "on") {
      fgDetected = true;
      if (hasExplicitNative && nativeFps !== null) {
        fgReason = "FG was ON. Reporting only rendered native FPS from the log.";
      } else if (msCeiling) {
        nativeFps = Math.round(msCeiling * 10) / 10;
        fpsMedian = null;
        fpsAvg = null;
        fgReason = "FG was ON. The native FPS ceiling is derived from frame_ms/gpu_ms.";
      } else {
        nativeFps = null;
        fpsMedian = null;
        fpsAvg = null;
        fgBlockedNoNative = true;
        fgReason = "Frame Gen detected with no real native FPS or frame_ms in log - disable FG or include raw frame_ms to submit.";
      }
    } else if (fgMode === "off") {
      fgDetected = false;
      fgReason = "Frame Generation was OFF (Native).";
    } else if (!fgDetected) {
      const ratioMismatch = (displayedFps !== null && msCeiling && !sanityRejected && displayedFps > msCeiling * 1.35 && displayedFps <= msCeiling * 2.2);
      if (explicitFg || ratioMismatch) {
        fgDetected = true;
        if (hasExplicitNative && nativeFps !== null) {
          fgReason = "Explicit Frame Generation / 2x HUD flag detected in log. Reporting real physical Native FPS only.";
        } else if (msCeiling) {
          nativeFps = Math.round(msCeiling * 10) / 10;
          fpsMedian = null;
          fpsAvg = null;
          fgReason = explicitFg
            ? "Explicit Frame Generation / 2x HUD flag detected in log. Derived real physical Native FPS from frame_ms/gpu_ms."
            : "Reported FPS (" + displayedFps.toFixed(1) + ") exceeds physical 1000/ms ceiling (" + msCeiling.toFixed(1) + " FPS), indicating Frame Gen inflation.";
        } else {
          nativeFps = null;
          fpsMedian = null;
          fpsAvg = null;
          fgBlockedNoNative = true;
          fgReason = "Frame Gen detected with no real native FPS or frame_ms in log - disable FG or include raw frame_ms to submit.";
        }
      }
    }

    if (nativeFps !== null && (isNaN(nativeFps) || nativeFps <= 0 || nativeFps > 240)) {
      nativeFps = null;
      sanityRejected = true;
    }
    if (frameMs && frameMs >= 4) {
      const physCap = 1000 / frameMs;
      if (nativeFps === null || (!fgFlagged && nativeFps > physCap * 2.2) || nativeFps > physCap * 3) {
        if (nativeFps !== null) sanityRejected = true;
        nativeFps = Math.round(physCap * 10) / 10;
      }
    }
    if (sanityRejected && !fgDetected) {
      fgReason = "Parser sanity warning: ignored out-of-range FPS counter (>240 or >2.2x physical 1000/frame_ms ceiling); derived Native FPS from frame time.";
    }

    const workSetStr = firstMatch(raw, /working_set_gib\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i)
      || firstMatch(raw, /device\\s*[=:\\s]+([0-9]+(?:\\.[0-9]+)?)\\s*GiB/i)
      || firstMatch(raw, /of\\s+([0-9]+(?:\\.[0-9]+)?)\\s*GiB\\s+working\\s+set/i);
    const peakRamStr = num("peak_ram_gb", "ram_peak_gb", "peak_ram_gib", "peak_gb", "peak_ram") || firstMatch(raw, /(?:peak_ram_gib|peak_ram_gb|wired_gib)\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i)
      || firstMatch(raw, /Peak\\s+RAM\\s*[:=]\\s*([0-9]+(?:\\.[0-9]+)?)\\s*(?:Gi?B)?/i)
      || firstMatch(raw, /([0-9]+(?:\\.[0-9]+)?)\\s*Gi?B\\s+peak(?:\\s+RAM)?/i);
    const swapMb = num("swap_mb", "swap_delta_mb");
    const swapGb = num("swap_gb", "swap_delta_gb");
    const swapStr = (swapMb && swapMb + " MB") || (swapGb && swapGb + " GB")
      || firstMatch(raw, /swap_mb\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i)?.concat(" MB")
      || firstMatch(raw, /\\b(\\d+(?:\\.\\d+)?\\s*(?:MB|GB)?)\\s*swap\\b/i);
    const thermalStr = firstMatch(raw, /thermal(?:\\s+level)?\\s*[:= ]\\s*([A-Za-z0-9]+)/i);
    const gpuErrStr = num("gpu_err", "gpu_errors") || firstMatch(raw, /(?:gpu_errors|GPU\\s+errors?)\\s*[=:]\\s*(\\d+)/i);
    const audioDrop = num("audio_drop", "audio_dropouts") || firstMatch(raw, /audio_drop(?:outs)?\\s*[=:]\\s*(\\d+)/i);
    const prewarm = num("prewarm_s") || firstMatch(raw, /prewarm_s\\s*[=:]\\s*(\\d+(?:\\.\\d+)?)/i);
    const cpuUnion = firstMatch(raw, /cpu_union\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i);
    const gpuBusy = firstMatch(raw, /gpu_busy\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i);

    const hasPageFault = /kIOGPUCommandBufferCallbackErrorPageFault|BIF0|SubmissionsIgnored|AGX:\\s*NOP|\\bcode\\s*[34]\\b/i.test(raw);
    const hasOom = /OutOfMemory|kIOGPUCommandBufferCallbackErrorOutOfMemory|IOGPUGroupMemory|fMemoryCountedSet|COLD_HEAP_EVICT/i.test(raw);
    const hasCsInvalid = /CS_VALID\\s*=\\s*0|spatial\\s+fallback/i.test(raw);
    const hasCpuWall = /cpu_union|lock_held|enc_cpu|hold_sync|timer_pump/i.test(raw) && (!gpuBusy || !cpuUnion || parseFloat(cpuUnion) > parseFloat(gpuBusy) * 1.25);
    const hasGapWall = (gpuMs !== null && frameMs !== null && frameMs > gpuMs * 1.25 && (frameMs - gpuMs) >= 5.0);
    const hasUmaCliff = (ram && ram <= 18) || (workSetStr && parseFloat(workSetStr) >= 11.2) || hasOom;

    let verdictBadge = { cls: "ok", label: "Healthy GPU-Bound" };
    let verdictText = "Frame pacing is governed by GPU shading/RT cost without critical driver faults.";
    if (hasPageFault) {
      verdictBadge = { cls: "crit", label: "GPU Page Fault / Command Abort" };
      verdictText = "Metal command buffer hit a GPU page fault (code 3/4 or BIF0). Usually caused by invalid BVH/descriptor addresses or heap eviction mid-frame.";
    } else if (Number(gpuErrStr) > 0) {
      verdictBadge = { cls: "warn", label: "GPU errors logged" };
      verdictText = "Check GPU errors and recovery before comparing sustained frame rates.";
    } else if (hasOom || (workSetStr && parseFloat(workSetStr) > 11.84)) {
      verdictBadge = { cls: "crit", label: "16 GB Working-Set Cliff Exceeded" };
      verdictText = "Resident working set crossed macOS's ~11.84 GiB Metal cliff, triggering swap thrashing or GPU OOM. Lower texture/stream pools or switch to Series S 16 GB tuning.";
    } else if (hasCsInvalid) {
      verdictBadge = { cls: "warn", label: "Unsigned Preloader Fallback (CS_VALID=0)" };
      verdictText = "Code-signing validation failed (CS_VALID=0), forcing slower spatial fallback or blocked JIT/metal library paths.";
    } else if (hasCpuWall || hasGapWall) {
      verdictBadge = { cls: "warn", label: "CPU-Bound Submit / Lock Wall" };
      verdictText = "CPU thread synchronization (lock_held / enc_cpu / hold_sync) is stalling GPU submission before the GPU is saturated.";
    } else if (hasUmaCliff) {
      verdictBadge = { cls: "warn", label: "16 GB UMA Headroom Tight" };
      verdictText = "Running close to the ~11.84 GiB Metal working-set cliff on 16-18 GB unified memory. Keep background apps closed and use Series S tuning.";
    }

    // Card 1: Native FPS & Anti-FG
    const fpsHead = nativeFps !== null ? nativeFps.toFixed(1) : "N/A";
    const subParts = [];
    if (fpsAvg !== null) subParts.push("avg " + fpsAvg.toFixed(1));
    if (fpsMedian !== null) subParts.push("med " + fpsMedian.toFixed(1));
    if (minFpsStr) subParts.push("min " + minFpsStr);
    if (low1FpsStr) subParts.push("1% low " + low1FpsStr);
    if (p5FpsStr) subParts.push("p5 " + p5FpsStr);
    if (p10FpsStr) subParts.push("p10 " + p10FpsStr);
    if (slow5sStr) subParts.push("slowest 5s " + slow5sStr);
    if (hitches100Str) subParts.push(hitches100Str + " frames >100 ms");
    if (samplesStr) subParts.push(samplesStr + " samples");
    if (durStr) subParts.push(durStr);
    const msTxt = [gpuMs !== null ? ("GPU " + gpuMs + " ms") : "", frameMs !== null ? ("Frame " + frameMs + " ms") : ""].filter(Boolean).join(" / ") || "Not logged";

    const fpsBadgeCls = fgBlockedNoNative ? "crit" : (fgDetected ? "warn" : (sanityRejected ? "warn" : "ok"));
    const fpsBadgeLabel = fgBlockedNoNative
      ? "Frame Gen Detected - Real Native FPS Missing"
      : (fgDetected
        ? "Frame Generation Detected / Suspected"
        : (sanityRejected ? "Sanity Guard Applied (Derived from Frame Time)" : "Verified Native FPS"));

    document.getElementById("bn-card-fps").innerHTML =
      '<div class="bn-card-kicker">1. REAL NATIVE FPS &amp; ANTI-FRAME GEN CHECK</div>' +
      '<div class="bn-fps-hero"><span class="bn-fps-num">' + escHtml(fpsHead) + '</span><span class="bn-fps-unit">Native FPS</span></div>' +
      '<div class="bn-badge ' + fpsBadgeCls + '">' + escHtml(fpsBadgeLabel) + '</div>' +
      '<p class="bn-body">' + escHtml(fgReason) + '</p>' +
      '<div class="bn-kv">' +
        '<div class="bn-kv-box"><div class="bn-kv-lbl">Frame / GPU Time</div><div class="bn-kv-val">' + escHtml(msTxt) + '</div></div>' +
        '<div class="bn-kv-box"><div class="bn-kv-lbl">Stats</div><div class="bn-kv-val">' + escHtml(subParts.join(" · ") || "Single summary") + '</div></div>' +
      '</div>';

    // Card 2: Bottleneck Verdict & Mac Comparison
    let matchingRefs = BENCH_REFS.filter((r) => (!fam || r.family === fam) && (!ram || Math.abs(r.ram_gb - ram) <= 6));
    if (!matchingRefs.length && fam) matchingRefs = BENCH_REFS.filter((r) => r.family === fam);
    if (!matchingRefs.length) matchingRefs = BENCH_REFS.slice(0, 3);
    matchingRefs = matchingRefs.slice().sort((a, b) => b.fps_sort - a.fps_sort).slice(0, 3);

    const refHtml = matchingRefs.map((r) =>
      '<div class="bn-ref-row"><span>' + escHtml(r.mac) + ' (' + r.ram_gb + ' GB) · ' + escHtml(r.project) + '</span><strong>' + escHtml(r.fps_label) + '</strong></div>'
    ).join("");

    const peakUnit = num("peak_ram_gib") ? " GiB" : " GB";
    const memSummary = (workSetStr ? (workSetStr + " / 11.84 GiB") : (peakRamStr ? (peakRamStr + peakUnit + " peak") : "Not logged"));
    const errCount = gpuErrStr || (hasPageFault ? "Page Fault" : "Not logged");

    document.getElementById("bn-card-bottleneck").innerHTML =
      '<div class="bn-card-kicker">2. BOTTLENECK VERDICT &amp; AUDITED MAC COMPARISON</div>' +
      '<div class="bn-badge ' + verdictBadge.cls + '">' + escHtml(verdictBadge.label) + '</div>' +
      '<p class="bn-body">' + escHtml(verdictText) + '</p>' +
      '<div class="bn-kv">' +
        '<div class="bn-kv-box"><div class="bn-kv-lbl">Memory / Working Set</div><div class="bn-kv-val">' + escHtml(memSummary) + '</div></div>' +
        '<div class="bn-kv-box"><div class="bn-kv-lbl">GPU Errors</div><div class="bn-kv-val">' + escHtml(errCount) + '</div></div>' +
      '</div>' +
      '<div class="bn-card-kicker" style="margin-top:4px">Reference runs for same chip/RAM (check scene, RT &amp; preset parity)</div>' +
      '<div class="bn-ref-list">' + refHtml + '</div>';

    // Card 3: Matched Playbook & Guide Fixes
    const fixes = [];
    const addFix = (title, desc, href) => {
      if (!fixes.some((f) => f.href === href && f.title === title)) fixes.push({ title, desc, href });
    };
    if (Number(gpuErrStr) > 0) {
      addFix("GPU errors", "Review the errors and repeat the same workload to verify recovery.", "../playbook/");
    }
    if (hasUmaCliff) {
      addFix("16 GB Unified Memory Survival Guide", "Best proven Series S stacks and working-set ceilings on 16-18 GB Macs.", "../16gb/");
      addFix("Mach VM & Unified Memory Blueprint", "Tune Metal heap budgets below the ~11.84 GiB working-set cliff.", "../playbook/guides/mach-vm-uma/");
    }
    if (hasCsInvalid) {
      addFix("Darwin I/O, Code Signing & Runtime Blueprint", "Resolve CS_VALID=0 spatial fallback and preloader signing issues.", "../playbook/guides/darwin-io-tdp-runtime/");
      addFix("RT, BVH & MetalFX Denoising Blueprint", "Avoid unintended spatial fallback when MetalFX/BVH flags reset.", "../playbook/guides/rt-bvh-metalfx-denoised/");
    }
    if (hasPageFault) {
      addFix("RT, BVH & MetalFX Denoising Blueprint", "Fix kIOGPUCommandBufferCallbackErrorPageFault (code 3/4, BIF0, AGX: NOP).", "../playbook/guides/rt-bvh-metalfx-denoised/");
      addFix("TBDR Pass Fusion Blueprint", "Eliminate SubmissionsIgnored and mid-frame tile/renderpass faults.", "../playbook/guides/tbdr-pass-fusion/");
    }
    if (/IOGPUGroupMemory|fMemoryCountedSet|COLD_HEAP_EVICT/i.test(raw)) {
      addFix("Mach VM & Unified Memory Blueprint", "Handle IOGPUGroupMemory / fMemoryCountedSet / COLD_HEAP_EVICT pressure.", "../playbook/guides/mach-vm-uma/");
    }
    if (hasCpuWall) {
      addFix("CPU Wall, HLE & Offloads Blueprint", "Reduce cpu_union, lock_held, enc_cpu, hold_sync, and timer_pump stalls.", "../playbook/guides/cpu-wall-hle-offloads/");
    }
    if (/RT_NO_PFV=1|water broken|black frames|auto exposure/i.test(raw)) {
      addFix("RT, BVH & MetalFX Denoising Blueprint", "Fix RT_NO_PFV=1 water, black frames, and auto-exposure artifacts.", "../playbook/guides/rt-bvh-metalfx-denoised/");
    }
    if (/0x100|flat colors|Apple 9|black world|v_perm_b32/i.test(raw)) {
      addFix("Shaders, AIR & AGX Blueprint", "Diagnose 0x100, flat colors, Apple 9 black world, and v_perm_b32 errata.", "../playbook/guides/shaders-air-agx/");
    }
    if (/AUDCLNT_E_BUFFER_TOO_LARGE|thermal throttle|MacBook Air|App Nap/i.test(raw)) {
      addFix("Darwin I/O, TDP & Runtime Blueprint", "Mitigate AUDCLNT_E_BUFFER_TOO_LARGE, Air thermal throttling, and App Nap.", "../playbook/guides/darwin-io-tdp-runtime/");
    }
    if (/Rosetta|FEX|ARM64EC|CrossArch/i.test(raw)) {
      addFix("AOT, HW TSO & Post-Rosetta Blueprint", "Optimize CrossArch ARM64 Wine, Rosetta 2, FEX, and ARM64EC translation overhead.", "../playbook/guides/aot-hw-tso-post-rosetta/");
    }

    let fixesHtml = "";
    if (!fixes.length) {
      fixesHtml = '<div class="bn-badge ok">Zero critical errors detected in this log</div>' +
        '<p class="bn-body">Your log shows no critical GPU page faults, OOMs, or code-signing fallbacks. Browse the full Playbook for next-step optimizations.</p>' +
        '<a class="bn-fix-item" href="' + escHtml(localHref("../playbook/")) + '"><span class="bn-fix-title">Open Apple Silicon Porting Playbook</span><span class="bn-fix-desc">Explore all deep architectural blueprints and autonomous profiling commands.</span><span class="bn-fix-path">../playbook/</span></a>';
    } else {
      fixesHtml = '<div class="bn-fix-list">' + fixes.map((f) =>
        '<a class="bn-fix-item" href="' + escHtml(localHref(f.href)) + '">' +
          '<span class="bn-fix-title">' + escHtml(f.title) + '</span>' +
          '<span class="bn-fix-desc">' + escHtml(f.desc) + '</span>' +
          '<span class="bn-fix-path">' + escHtml(f.href) + '</span>' +
        '</a>'
      ).join("") + '</div>';
    }
    document.getElementById("bn-card-fixes").innerHTML =
      '<div class="bn-card-kicker">3. MATCHED PLAYBOOK &amp; GUIDE FIXES</div>' + fixesHtml;

    // Card 4: Privacy-Scrubbed Clean Summary & GitHub Issue Pre-fill
    const ramTxt = ram ? (ram + " GB") : "RAM unspecified";
    let fpsPart = "Native FPS n/a";
    if (fpsAvg !== null && fpsMedian !== null) {
      fpsPart = fpsAvg.toFixed(1) + " avg / " + fpsMedian.toFixed(1) + " median native FPS";
    } else if (fpsMedian !== null) {
      fpsPart = fpsMedian.toFixed(1) + " median native FPS";
    } else if (fpsAvg !== null) {
      fpsPart = fpsAvg.toFixed(1) + " avg native FPS";
    } else if (nativeFps !== null) {
      fpsPart = nativeFps.toFixed(1) + " native FPS";
    }
    const extraPerf = [];
    if (msTxt !== "Not logged") extraPerf.push(msTxt);
    if (low1FpsStr) extraPerf.push("1% low " + low1FpsStr);
    if (p10FpsStr) extraPerf.push("p10 " + p10FpsStr);
    if (slow5sStr) extraPerf.push("slowest 5s " + slow5sStr);
    if (hitches100Str) extraPerf.push(hitches100Str + " frames >100 ms");
    const metricsLine = fpsPart +
      (extraPerf.length ? (" (" + extraPerf.join(", ") + ")") : "") +
      (fgDetected ? " [FG excluded]" : "");

    const stabParts = [];
    if (durStr) stabParts.push(durStr);
    if (peakRamStr) stabParts.push(peakRamStr + peakUnit + " peak RAM");
    else if (workSetStr) stabParts.push(workSetStr + " GiB working set");
    if (swapStr) stabParts.push(swapStr.trim() + " swap");
    if (thermalStr) stabParts.push("thermal " + thermalStr);
    if (gpuErrStr) stabParts.push(gpuErrStr + " GPU errors");
    else if (hasPageFault) stabParts.push("GPU page fault");
    if (audioDrop) stabParts.push(audioDrop + " audio dropouts");
    if (prewarm) stabParts.push(prewarm + "s prewarm");
    if (record.power) stabParts.push(record.power);
    const stabilityLine = stabParts.join(", ");

    const specs = record.hardware + "\\n" + raw;
    const modelStr = firstMatch(field("model"), /^(Mac\\d+,\\d+)$/i) || firstMatch(specs, /Model\\s*[:=]\\s*(Mac[0-9]+,[0-9]+)/i);
    const cores = firstMatch(field("gpu_cores", "gpu_c", "gpu"), /^(\\d{1,3})c?$/i);
    const gpuCoresStr = cores ? cores + "c" : firstMatch(specs, /GPU\\s*[:=]\\s*(\\d+c)\\b/i) || firstMatch(specs, /\\((\\d+c)\\)/i);
    const macosStr = firstMatch(field("macos", "os"), /^(\\d+(?:\\.\\d+){1,2})$/) || firstMatch(specs, /macOS\\s*[:=]?\\s*([0-9]+(?:\\.[0-9]+){1,2}(?:\\s*\\([0-9A-Za-z]+\\))?)/i);
    const hwParts = [];
    if (modelStr) hwParts.push("Model: " + modelStr);
    hwParts.push("Chip: " + chip);
    if (gpuCoresStr) hwParts.push("GPU: " + gpuCoresStr);
    hwParts.push("RAM: " + ramTxt);
    if (macosStr) hwParts.push("macOS: " + macosStr);
    const hwLine = hwParts.join(" | ");

    const rtGuess = record.rt ? detectRayTracing("RT " + record.rt) : detectRayTracing(raw);
    const resolution = record.resolution || firstMatch(raw, /res(?:olution)?\\s*[:=]\\s*([^\\n|]+)/i)
      || firstMatch(raw, /\\b(\\d{3,4}x\\d{3,4}(?:\\s*->\\s*\\d{3,4}x\\d{3,4})?)\\b/i);
    const visualsLine = scrubPrivacy([resolution, record.rt && "RT " + record.rt, record.worldDensity].filter(Boolean).join(", "));
    const rawSummary = [
      "Mac: " + chip + " (" + ramTxt + ") | Port: " + port + (commitVal ? (" [" + commitVal + "]") : ""),
      "Profile: " + profile + " | Scene: " + scene,
      "Performance: " + metricsLine + " | Memory: " + memSummary,
      visualsLine && "Visuals: " + visualsLine,
      stabilityLine && "Stability: " + stabilityLine,
      "Verdict: " + verdictBadge.label + " (GPU errors: " + errCount + ")"
    ].filter(Boolean).join("\\n");
    const cleanSummary = scrubPrivacy(rawSummary);

    document.getElementById("bn-summary-pre").textContent = cleanSummary;
    elCopySum.onclick = () => copyText(cleanSummary, elCopySum, "Copy Clean Summary (Reddit / X / Discord)");

    const buildTypeGuess = detectBuildType(raw);
    const fgModeOpt = fgDetected ? FG_MODE_OPTIONS.on_rendered : FG_MODE_OPTIONS.off;
    const notesLine = scrubPrivacy(
      "Analyzed via MetalWatch /bench/: " + verdictBadge.label +
      " | Memory: " + memSummary +
      " | GPU errors: " + errCount +
      (sanityRejected ? " | Sanity guard applied" : "")
    );

    const params = new URLSearchParams();
    params.set("template", "benchmark_report.yml");
    params.set("title", "[Mac Test] " + port + " on " + chip + " / " + ramTxt + ": " + (nativeFps !== null ? (nativeFps.toFixed(1) + " native FPS") : scene));
    params.set("project", port);
    params.set("source_url", commitVal || "Public GitHub repo / launcher version");
    params.set("build_type", buildTypeGuess);
    params.set("hardware", hwLine);
    params.set("track", trackOpt);
    params.set("profile", profile);
    params.set("scene", scene);
    params.set("ray_tracing", rtGuess);
    params.set("fg_mode", fgModeOpt);
    params.set("metrics", metricsLine);
    params.set("stability", stabilityLine);
    params.set("visuals", visualsLine);
    params.set("notes", notesLine);
    if (isDemoLog) {
      elIssueLink.href = "#bn-input";
      elIssueLink.removeAttribute("target");
      elIssueLink.setAttribute("aria-disabled", "true");
      elIssueLink.style.opacity = "0.55";
      elIssueLink.style.cursor = "not-allowed";
      elIssueLink.textContent = "Demo Data (Paste Your Own Log to Submit)";
      elIssueLink.onclick = (e) => {
        e.preventDefault();
        elStatus.textContent = "Demo logs cannot be submitted to MetalWatch-VI. Paste or drop your own Mac log first.";
        elInput.focus();
      };
    } else if (fgBlockedNoNative) {
      elIssueLink.href = "#bn-input";
      elIssueLink.removeAttribute("target");
      elIssueLink.setAttribute("aria-disabled", "true");
      elIssueLink.style.opacity = "0.55";
      elIssueLink.style.cursor = "not-allowed";
      elIssueLink.textContent = "FG Only - Include Native FPS or frame_ms to Submit";
      elIssueLink.onclick = (e) => {
        e.preventDefault();
        elStatus.textContent = "Frame Gen detected with no real native FPS or frame_ms in log - disable FG or include raw frame_ms to submit.";
        elInput.focus();
      };
    } else {
      elIssueLink.setAttribute("target", "_blank");
      elIssueLink.setAttribute("aria-disabled", "false");
      elIssueLink.style.opacity = "";
      elIssueLink.style.cursor = "";
      elIssueLink.textContent = "Submit Benchmark for Review on GitHub ↗";
      elIssueLink.onclick = null;
      elIssueLink.href = "https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/new?" + params.toString();
    }

    elResults.hidden = false;
    elResults.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  if (elRun) elRun.addEventListener("click", runAnalysis);
})();
"""


def build_bench_html(meta, projects, mac_tests, site_root, css_ver, img_size, bench_css_ver="", hubs_css_ver=""):
    canonical = f"{site_root}/bench/"
    gh_url = f'https://github.com/{meta["repo_slug"]}'
    img_w, img_h = img_size
    analytics_tag = build_analytics_tag(meta)
    org_entity = _org_entity(site_root)

    page_title = "Mac FPS Log Analyzer for VI | Native FPS & Bottlenecks"
    page_desc = "Drop your WinMac, Florida Driving Sim, HybridMac or BareMetalVI log locally in-browser to verify real Native FPS (no Frame Gen) & Playbook fixes."
    _assert_seo_bounds(page_title, page_desc, "bench")

    bench_refs = [
        {
            "family": r["family"],
            "ram_gb": int(r["ram_gb"]),
            "mac": r["mac"],
            "project": r["project"],
            "fps_sort": float(r["fps_sort"]),
            "fps_label": r["fps_label"],
            "status": r["status"],
        }
        for r in mac_tests
        if float(r.get("fps_sort") or 0) > 0
    ]
    bench_refs_json = json.dumps(bench_refs, ensure_ascii=False).replace("</", "<\\/")

    bench_port_projects = sorted(
        [p for p in projects if not p.get("archived") and (p.get("scoring") or {}).get("playable")],
        key=lambda p: (0 if p.get("verification") == "Verified" else 1, -float(p.get("score") or 0.0), p["id"]),
    )
    port_options = ['<option value="auto">Auto-detect</option>']
    for p in bench_port_projects:
        p_name_esc = html.escape(p["name"])
        port_options.append(f'<option value="{p_name_esc}">{p_name_esc}</option>')
    if not any(p["id"] == "rustory-vi" for p in bench_port_projects):
        port_options.append('<option value="Rustory VI">Rustory VI</option>')
    if not any(p["id"] == "silica" for p in bench_port_projects):
        port_options.append('<option value="Silica">Silica</option>')
    port_options.append('<option value="Other">Other</option>')
    port_options_html = "\n              ".join(port_options)

    faq_items = [
        (
            "Does this tool upload my log or need game files?",
            "No. Everything runs 100% locally in your browser using client-side JavaScript. Zero log bytes are uploaded to any server, zero game files are required, and /Users/ usernames and local binary paths are automatically scrubbed from shareable summaries.",
        ),
        (
            "How does it catch Frame Generation inflation?",
            "It checks for explicit Frame Generation or 2x HUD flags (such as FG_HUD=ON or MetalFX Frame Interpolation) and cross-checks any reported FPS against the physical 1000 / gpu_ms and 1000 / frame_ms ceiling so you always see real Native FPS.",
        ),
        (
            "Which Mac ports and log formats are supported?",
            "It parses WinMac (score-bench.sh / play-logged.sh), Florida Driving Sim (v0.10.x CrossArch summary), HybridMac (built-in 4m benchmark log), vodka-macos (D3DM_MTL4 / CrossArch), MacBox GDK (metal frame summary / profile-harness.sh), BareMetalVI and Rustory VI (bench.sh), ZverDVD, Silica, ScarlettMac (fps-report.py), and generic Apple Silicon FPS/ms logs.",
        ),
    ]
    faq_blocks = "".join(
        f'<details class="faq-item"><summary class="faq-summary"><h3 class="faq-q">{html.escape(q)}</h3><span class="faq-chev" aria-hidden="true">+</span></summary>'
        f'<div class="faq-a"><p>{html.escape(a)}</p></div></details>'
        for q, a in faq_items
    )

    sibling_links = (
        '<a class="mc-hub-pill" href="../compare/">Compare</a>'
        '<a class="mc-hub-pill" href="../16gb/">16 GB</a>'
        '<a class="mc-hub-pill" href="../fixes/">Fixes</a>'
        + "".join(f'<a class="mc-hub-pill" href="../{ck}/">{ck.upper()}</a>' for ck in CHIP_HUBS)
        + '<a class="mc-hub-pill" href="../">All</a>'
    )

    date_pub = meta.get("date_published_utc") or meta["last_updated_utc"]
    primary_img = _primary_image_obj(site_root, img_size, page_title)
    jsonld = json.dumps(
        {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "WebPage",
                    "@id": f"{canonical}#webpage",
                    "url": canonical,
                    "name": page_title,
                    "description": page_desc,
                    "inLanguage": "en",
                    "isPartOf": {"@id": f"{site_root}/#website"},
                    "primaryImageOfPage": primary_img,
                    "image": primary_img,
                    "thumbnailUrl": f"{site_root}/assets/miami-night.jpg",
                    "publisher": org_entity,
                    "datePublished": date_pub,
                    "dateModified": meta["last_updated_utc"],
                },
                {
                    "@type": "WebApplication",
                    "@id": f"{canonical}#webapp",
                    "name": "MetalWatch VI Apple Silicon FPS Log Analyzer",
                    "url": canonical,
                    "image": f"{site_root}/assets/miami-night.jpg",
                    "description": page_desc,
                    "applicationCategory": "UtilitiesApplication",
                    "operatingSystem": "macOS, Any (Browser)",
                    "browserRequirements": "Requires JavaScript",
                    "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
                    "creator": org_entity,
                },
                {
                    "@type": "FAQPage",
                    "mainEntity": [
                        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                        for q, a in faq_items
                    ],
                },
            ],
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    specs_cmd_display = (
        'printf "Model: %s | Chip: %s | GPU: %s | RAM: %d GB | macOS: %s (%s)\\n" '
        '"$(sysctl -n hw.model)" "$(sysctl -n machdep.cpu.brand_string)" '
        '"$(LC_ALL=C system_profiler SPDisplaysDataType 2>/dev/null | awk -F": " \'/Total Number of Cores/{print $2"c"; exit}\')" '
        '"$(( $(sysctl -n hw.memsize) / 1073741824 ))" "$(sw_vers -productVersion)" "$(sw_vers -buildVersion)"'
    )

    page_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(page_title)}</title>
  <meta name="description" content="{html.escape(page_desc)}">
  <meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1">
  <link rel="canonical" href="{html.escape(canonical)}">
  <link rel="alternate" type="application/atom+xml" title="MetalWatch-VI Changelog" href="{html.escape(site_root)}/feed.xml">
  <link rel="alternate" type="text/plain" title="LLMs Guide" href="{html.escape(site_root)}/llms.txt">
  <meta name="theme-color" content="#0a0a10">
  <meta name="application-name" content="MetalWatch VI">
  <link rel="icon" href="../favicon.ico?v=2" sizes="48x48">
  <link rel="icon" type="image/svg+xml" href="../assets/favicon.svg?v=2">
  <link rel="icon" type="image/png" sizes="48x48" href="../assets/favicon-48.png?v=2">
  <link rel="icon" type="image/png" sizes="96x96" href="../assets/favicon-96.png?v=2">
  <link rel="icon" type="image/png" sizes="192x192" href="../assets/favicon-192.png?v=2">
  <link rel="apple-touch-icon" sizes="180x180" href="../assets/apple-touch-icon.png?v=2">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="MetalWatch VI">
  <meta property="og:title" content="{html.escape(page_title)}">
  <meta property="og:description" content="{html.escape(page_desc)}">
  <meta property="og:url" content="{html.escape(canonical)}">
  <meta property="og:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta property="og:image:width" content="{img_w}">
  <meta property="og:image:height" content="{img_h}">
  <meta property="og:image:alt" content="{html.escape(page_title)}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{html.escape(page_title)}">
  <meta name="twitter:description" content="{html.escape(page_desc)}">
  <meta name="twitter:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta name="twitter:image:alt" content="{html.escape(page_title)}">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../style.css?v={css_ver}">
  <link rel="stylesheet" href="../hubs.css?v={hubs_css_ver}">
  <link rel="stylesheet" href="../bench.css?v={bench_css_ver}">
  <script type="application/ld+json">{jsonld}</script>
  <script>try{{if(localStorage.getItem('mw-theme')==='light')document.documentElement.setAttribute('data-theme','light');}}catch(_){{}}</script>{analytics_tag}
</head>
<body>
  <a class="skip-link" href="#analyzer">Skip to log analyzer</a>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand-group">
        <a href="../" class="brand">
          <svg class="brand-ring" viewBox="0 0 28 28" fill="none" aria-hidden="true">
            <defs><linearGradient id="logoGrad" x1="0" y1="0" x2="28" y2="28" gradientUnits="userSpaceOnUse"><stop offset="0%" stop-color="#8b5cf6"/><stop offset="52%" stop-color="#ec4899"/><stop offset="100%" stop-color="#fb923c"/></linearGradient></defs>
            <circle cx="14" cy="14" r="10.5" stroke="url(#logoGrad)" stroke-width="3.6" stroke-dasharray="52 14" stroke-linecap="round"/>
          </svg>
          <span>MetalWatch <span class="brand-vi">VI</span></span>
        </a>
        <nav class="nav-links" aria-label="Log analyzer navigation">
          <a href="../playbook/" class="nav-pb">Playbook</a>
          <a href="../">← Full Tracker</a>
          <a href="#analyzer">Log Analyzer</a>
          <a href="#faq">FAQ</a>
        </nav>
      </div>
      <div class="topbar-right">
        <div class="mc-hubs">{sibling_links}</div>
      </div>
    </div>
    <nav class="mobile-nav" aria-label="Quick sections">
      <a href="../playbook/" class="nav-pb">Playbook</a>
      <a href="../">← Full Tracker</a>
      <a href="#analyzer">Log Analyzer</a>
      <a href="#faq">FAQ</a>
    </nav>
  </header>

  <main class="container main-wrap">
    <section class="hub-hero overall-card" style="margin-top:22px">
      <div class="hub-crumb"><a href="../">MetalWatch VI</a> / Apple Silicon Log Analyzer</div>
      <div class="micro-kicker">FREE APPLE SILICON LOG ANALYZER · 100% LOCAL IN YOUR BROWSER</div>
      <h1 class="hub-h1">Check Your Real Mac FPS &amp; Diagnose Bottlenecks</h1>
      <p class="rc-summary" style="margin-bottom:14px">Nothing is uploaded to any server: this tool runs 100% locally in your browser with zero game files needed. It separates real Native FPS from Frame Generation inflation, explains CPU/GPU/16 GB RAM bottlenecks in plain English, matches Playbook fixes, and builds a privacy-scrubbed benchmark report.</p>
      <div class="pill-row">
        <span class="pill verified">Zero Uploads (Local JS)</span>
        <span class="pill native">Anti-Frame Gen Detector</span>
        <span class="pill">Auto-Strips /Users/ Paths</span>
        <span class="pill hybrid">WinMac · Florida Driving Sim · HybridMac · vodka-macos · MacBox GDK · BareMetalVI</span>
      </div>
      <details class="pb-qs" style="margin-top:14px;margin-bottom:0">
        <summary>New here? Where to find your log &amp; Mac specs (10-second guide)</summary>
        <div class="bn-guide-grid">
          <div class="bn-guide-item"><strong>WinMac</strong><code>bench-logs/&lt;name&gt;.log</code> or <code>score-bench.sh</code></div>
          <div class="bn-guide-item"><strong>Florida Driving Sim</strong><code>Benchmark summary / CrossArch log</code></div>
          <div class="bn-guide-item"><strong>HybridMac</strong><code>Built-in 4m benchmark log</code></div>
          <div class="bn-guide-item"><strong>vodka-macos</strong><code>D3DM_MTL4 / CrossArch Rush Hour log</code></div>
          <div class="bn-guide-item"><strong>MacBox GDK</strong><code>MACBOX_METAL_STATS=1</code> / <code>profile-harness.sh</code></div>
          <div class="bn-guide-item"><strong>BareMetalVI / Rustory VI</strong><code>tools/macos/bench.sh</code></div>
          <div class="bn-guide-item"><strong>Americas Launcher MacOS</strong><code>~/AmericasLauncher/</code></div>
        </div>
        <div class="bn-cmd-row">
          <button type="button" id="bn-copy-specs" class="rc-btn">Copy Mac Specs Command</button>
          <code class="bn-cmd-preview">{html.escape(specs_cmd_display)}</code>
        </div>
      </details>
    </section>

    <section class="section-block" id="analyzer">
      <div class="overall-card" style="margin-top:0">
        <div class="micro-kicker">STEP 1 &amp; 2 · PASTE OR DROP YOUR LOG (OR TRY A DEMO)</div>
        <h2 class="sec-title" style="margin:6px 0 12px">Analyze Your Apple Silicon Benchmark Log</h2>
        <div class="bn-demo-row">
          <button type="button" class="rc-btn" data-demo="demo1">Demo 1: WinMac 16 GB M5 (45m + Memory Cliff)</button>
          <button type="button" class="rc-btn" data-demo="demo2">Demo 2: MacBox (FG Trap + GPU Page Fault + Unsigned Preloader)</button>
          <button type="button" class="rc-btn" data-demo="demo3">Demo 3: BareMetalVI ARM64 (CPU-Bound Submit Lock)</button>
        </div>

        <div id="bn-drop" class="bn-drop" role="button" tabindex="0" aria-label="Drop .log or .txt file here or browse">
          Drop <code>.log</code> / <code>.txt</code> file here or <strong>Browse</strong> - read locally in browser, max 2 MB
          <input type="file" id="bn-file" accept=".log,.txt,.md,.csv" hidden>
        </div>

        <textarea id="bn-input" class="bn-textarea" placeholder="Paste your WinMac, Florida Driving Sim, HybridMac, vodka-macos, MacBox GDK, BareMetalVI, ZverDVD, or Silica log here..."></textarea>

        <div class="bn-form-grid">
          <div class="bn-field">
            <label for="bn-chip">Apple Silicon Chip</label>
            <select id="bn-chip" class="sort-select">
              <option value="auto">Auto-detect</option>
              <option value="Apple M1">Apple M1</option>
              <option value="Apple M1 Pro">Apple M1 Pro</option>
              <option value="Apple M1 Max">Apple M1 Max</option>
              <option value="Apple M1 Ultra">Apple M1 Ultra</option>
              <option value="Apple M2">Apple M2</option>
              <option value="Apple M2 Pro">Apple M2 Pro</option>
              <option value="Apple M2 Max">Apple M2 Max</option>
              <option value="Apple M3">Apple M3</option>
              <option value="Apple M3 Pro">Apple M3 Pro</option>
              <option value="Apple M3 Max">Apple M3 Max</option>
              <option value="Apple M4">Apple M4</option>
              <option value="Apple M4 Pro">Apple M4 Pro</option>
              <option value="Apple M4 Max">Apple M4 Max</option>
              <option value="Apple M5">Apple M5</option>
              <option value="Apple M5 Pro">Apple M5 Pro</option>
              <option value="Apple M5 Max">Apple M5 Max</option>
              <option value="Apple M5 Ultra">Apple M5 Ultra</option>
              <option value="Apple M6">Apple M6</option>
            </select>
          </div>
          <div class="bn-field">
            <label for="bn-ram">Unified RAM</label>
            <select id="bn-ram" class="sort-select">
              <option value="auto">Auto-detect</option>
              <option value="16">16 GB</option>
              <option value="18">18 GB</option>
              <option value="24">24 GB</option>
              <option value="32">32 GB</option>
              <option value="36">36 GB</option>
              <option value="48">48 GB</option>
              <option value="64">64 GB</option>
              <option value="96">96 GB</option>
              <option value="128">128 GB</option>
              <option value="256">256 GB</option>
            </select>
          </div>
          <div class="bn-field">
            <label for="bn-port">Port / Project</label>
            <select id="bn-port" class="sort-select">
              {port_options_html}
            </select>
          </div>
          <div class="bn-field">
            <label for="bn-fg">Frame Generation</label>
            <select id="bn-fg" class="sort-select">
              <option value="auto">Auto-detect</option>
              <option value="off">FG was OFF (Native)</option>
              <option value="on">FG was ON (rendered-only FPS)</option>
            </select>
          </div>
          <div class="bn-field">
            <label for="bn-profile">Build Profile</label>
            <select id="bn-profile" class="sort-select">
              <option value="auto">Auto-detect</option>
              <option value="Xbox Series S">Xbox Series S</option>
              <option value="Xbox Series X">Xbox Series X</option>
              <option value="PS5 (PPSA38500)">PS5 (PPSA38500)</option>
              <option value="Synthetic fixture / Non-retail test">Synthetic fixture / Non-retail test</option>
              <option value="Unknown / Not sure">Unknown / Not sure</option>
            </select>
          </div>
          <div class="bn-field bn-field-wide">
            <label for="bn-scene">Benchmark Scene / Workload</label>
            <select id="bn-scene" class="sort-select">
              <option value="auto" selected>Auto-detect</option>
              <option value="Rush Hour (Standard Benchmark ~150s)">Rush Hour (Standard Benchmark ~150s)</option>
              <option value="VIrage Reference (6-Zone Standard Benchmark)">VIrage Reference (6-Zone Standard Benchmark)</option>
              <option value="Built-in Port Benchmark (e.g., HybridMac 4m, WinMac 5m)">Built-in Port Benchmark (e.g., HybridMac 4m, WinMac 5m)</option>
              <option value="Other Scripted Benchmark">Other Scripted Benchmark</option>
              <option value="Menus / Intro / Cutscene (non-gameplay)">Menus / Intro / Cutscene (non-gameplay)</option>
              <option value="Prologue - Cell / Corridor (light interior)">Prologue - Cell / Corridor (light interior)</option>
              <option value="Prologue - Interior / Rooftop / Street Chase (mixed)">Prologue - Interior / Rooftop / Street Chase (mixed)</option>
              <option value="Chapter 1 - Boat &amp; Water Sequence (GPU-heavy exterior)">Chapter 1 - Boat &amp; Water Sequence (GPU-heavy exterior)</option>
              <option value="Open World - Free Roam / Driving / City / Highway (heaviest)">Open World - Free Roam / Driving / City / Highway (heaviest)</option>
              <option value="Automated Replay / Headless (e.g., fixed-camera / frame replay)">Automated Replay / Headless (e.g., fixed-camera / frame replay)</option>
              <option value="Unknown / Not stated">Unknown / Not stated</option>
            </select>
          </div>
          <div class="bn-field">
            <label for="bn-commit">Commit SHA / Launcher</label>
            <input id="bn-commit" class="sort-select" type="text" placeholder="Auto or e.g. c84f19a">
          </div>
        </div>

        <div class="bn-actions">
          <button type="button" id="bn-run" class="hero-cta glow" data-mw-kpi="bench-analyze">Analyze My Mac Log</button>
          <button type="button" id="bn-clear" class="hero-cta">Clear</button>
          <span id="bn-status" class="bn-status-msg" aria-live="polite"></span>
        </div>
      </div>

      <div id="bn-results" class="bn-results-grid" hidden>
        <article id="bn-card-fps" class="bn-card"></article>
        <article id="bn-card-bottleneck" class="bn-card"></article>
        <article id="bn-card-fixes" class="bn-card"></article>
        <article class="bn-card">
          <div class="bn-card-kicker">4. SHARE CLEAN SUMMARY OR SUBMIT BENCHMARK FOR REVIEW</div>
          <p class="bn-body">Privacy-scrubbed summary (auto-redacts <code>/Users/</code> paths, executable filenames, and IPv4 addresses):</p>
          <pre id="bn-summary-pre" class="bn-summary-pre"></pre>
          <div class="bn-share-btns">
            <button type="button" id="bn-copy-sum" class="hero-cta">Copy Clean Summary (Reddit / X / Discord)</button>
            <a id="bn-issue-link" class="hero-cta glow" href="#" target="_blank" rel="noopener noreferrer" data-mw-kpi="bench-submit">Submit Benchmark for Review on GitHub ↗</a>
          </div>
        </article>
      </div>

      <details class="sec-fold" id="dev-bench-spec" style="margin-top:18px">
        <summary class="sec-fold-summary">
          <div>
            <div class="micro-kicker">PORT DEVELOPER SPEC · MW-SCORE v2.1 &amp; v2.2 TELEMETRY SPEC</div>
            <h2 class="sec-fold-title">For Port Developers: Standard Benchmark (Rush Hour / VIrage) &amp; 2-Click Submit Spec</h2>
            <div class="sec-fold-sub">Exact clean-room GitHub Issue prefill parameters, pre-test checklist, and frozen 9-field MW_BENCH_V22 1-line JSON contract.</div>
          </div>
          <span class="faq-chev" aria-hidden="true">+</span>
        </summary>
        <div class="sec-fold-body">
          <div class="mw-pillar-card" style="margin-bottom:14px">
            <strong>Pre-Test Checklist (Fair Hardware Baselines)</strong>
            <ul class="bn-body" style="margin:6px 0 0 18px">
              <li><strong>16 GB Macs:</strong> Quit browsers and background apps before testing so macOS does not swap artificially.</li>
              <li><strong>MacBook Air (fanless) vs Mac mini / MacBook Pro (active fan):</strong> Plug into AC power, let a fanless Air start cool (<code>thermal 0</code>), and keep <code>Model:</code> + thermal level in the log.</li>
              <li><strong>Stock World Density (100%):</strong> Keep 100% draw distance, pedestrians, and traffic (<code>World: Full</code>) for comparable speed benchmarks; lower density is fine for 16 GB / M1-M2 survival logs when explicitly disclosed.</li>
            </ul>
          </div>
          <div class="mw-pillar-card" style="margin-bottom:14px">
            <strong>Gold Standard Preset (Rush Hour ~150s, FG=0, 720p-&gt;1080p Series S)</strong>
            <ol class="bn-body">
              <li>Run the same warm-cache route with frame generation off (FG=0).</li>
              <li>Render at 1280x720 minimum. Log internal and output resolution, ideally 1280x720-&gt;1920x1080.</li>
              <li>Keep stock RT distance, update cadence and alpha testing. Record the RT mode.</li>
              <li>Report native <code>fps_avg</code>, <code>fps_median</code> and the measured <code>1% low</code>. Label <code>p10</code> separately.</li>
              <li>Count <code>gpu_errors</code> and <code>frames &gt;100 ms</code> over the measured interval. Log zeroes explicitly.</li>
            </ol>
          </div>
          <div class="mw-pillar-card" style="margin-bottom:14px">
            <strong>Frozen 9-Field MW_BENCH_V22 1-Line JSON Contract (Target: Jan 15)</strong>
            <p class="bn-body" style="margin:6px 0">MW-Score v2.2 requires <code>FG=0</code> (<code>"fg":0</code>) for native speed credit and real measured <code>1% low</code> (<code>"low1"</code>, strictly separate from <code>p10</code>/<code>p99</code>) for pacing credit. Emit one clean-room summary line with 9 Core fields (8 original Core fields + <code>"world_density":"full"</code>) plus optional <code>"extended"</code> fields (<code>"power":"ac"</code>, <code>"frames_gt100ms":0</code>, etc.):</p>
            <pre class="bn-summary-pre">MW_BENCH_V22 {{"hardware":{{"chip":"M5 Pro","gpu_cores":20,"ram_gb":48}},"fps_avg":29.8,"fps_median":30.0,"low1":21.3,"res_in":"1280x720","rt":"Full","duration_s":150,"fg":0,"world_density":"full","extended":{{"res_out":"1920x1080","power":"ac","p10":28.5,"frames_gt100ms":0,"peak_ram_gb":15.1,"swap_mb":0,"gpu_err":0,"audio_drop":0,"prewarm_s":45}}}}</pre>
          </div>
          <div class="mw-pillars-grid" style="margin-bottom:14px">
            <div class="mw-pillar-card"><strong>Standard Benchmark (Rush Hour / VIrage)</strong><span>Repeatable fixed-route or multi-zone suites (Rush Hour ~150s, VIrage 6-zone, built-in 4m/5m). Exempt from the v2.1 &lt;5m duration cap.</span></div>
            <div class="mw-pillar-card"><strong>Real Gameplay (&gt;=5m Stock)</strong><span>Continuous open-world driving or combat at stock 100% draw distance, peds, and traffic (pure native FPS, FG OFF).</span></div>
            <div class="mw-pillar-card"><strong>Endurance (30m / 60m / 120m+)</strong><span>Crash-free continuous soak logging <code>frames &gt;100 ms</code> hitch rate (&lt;=0.5/min unlocks full 7.5 pts), measured vs total duration, peak RAM, and swap.</span></div>
          </div>
          <p class="bn-body" style="margin-bottom:8px">Also include the stock commit SHA, measured and total duration, peak RAM, swap, <code>frame_ms</code> and <code>gpu_ms</code>. Add audio dropouts and prewarm time if logged.</p>
          <p class="bn-body" style="margin-bottom:8px"><strong>Exact clean-room 2-click GitHub prefill URL params (<code>benchmark_report.yml</code>):</strong></p>
          <pre class="bn-summary-pre">https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/new?template=benchmark_report.yml
  &amp;title=[Mac Test] &lt;Port&gt; on &lt;Chip&gt; / &lt;RAM&gt;: &lt;Native FPS&gt;
  &amp;project=&lt;Port Name&gt;
  &amp;source_url=&lt;Public GitHub/Codeberg URL + short SHA&gt;
  &amp;build_type=Stock release / unmodified main
  &amp;hardware=Model: ... | Chip: ... | GPU: ...c | RAM: ... GB | macOS: ...
  &amp;track=&lt;Exact Execution Stack dropdown string&gt;
  &amp;profile=Xbox Series S | Xbox Series X | PS5 (PPSA38500) | Unknown / Not sure
  &amp;scene=Rush Hour (Standard Benchmark ~150s) | VIrage Reference (6-Zone Standard Benchmark) | ...
  &amp;ray_tracing=Hardware Metal RT (M3+ ray queries - Full or Indoors) | ...
  &amp;fg_mode=Frame Generation OFF (preferred - pure native FPS)
  &amp;metrics=&lt;avg / median native FPS, frame ms, GPU ms, 1% low, p10, frames &gt;100 ms&gt;
  &amp;stability=&lt;measured / total duration, peak RAM, swap delta, thermal, GPU errors&gt;
  &amp;visuals=&lt;res_in-&gt;res_out, upscaler, RT Full / Indoors / Reduced switches / Off, draw/peds/traffic&gt;
  &amp;notes=&lt;clean-room flags and hardware notes only; zero game files/links&gt;</pre>
        </div>
      </details>
    </section>

    <section class="section-block" id="faq">
      <div class="sec-head"><div>
        <div class="micro-kicker">PRIVACY, ANTI-FG METHODOLOGY &amp; SUPPORTED LOGS</div>
        <h2 class="sec-title">Frequently Asked Questions</h2>
      </div></div>
      <div class="faq-list">{faq_blocks}</div>
    </section>
  </main>

  <footer class="footer">
    <div class="footer-inner">
      <div>{html.escape(meta["disclaimer"])}</div>
      <div class="footer-links">
        <a href="../">Full Tracker (EN)</a>
        <a href="../fixes/">Fixes</a>
        <a href="../es/">ES</a><a href="../fr/">FR</a><a href="../de/">DE</a><a href="../pt/">PT</a>
        <a href="../api/v1/latest.json">API</a>
        <a href="../latest.txt">latest.txt</a>
        <a href="{gh_url}" target="_blank" rel="noopener noreferrer">GitHub</a>
      </div>
    </div>
  </footer>
  <script>{FILE_LINKS_JS}</script>
  <script>__BENCH_JS__</script>
</body>
</html>
"""
    specs_cmd = r'''printf "Model: %s | Chip: %s | GPU: %s | RAM: %d GB | macOS: %s (%s)\n" "$(sysctl -n hw.model)" "$(sysctl -n machdep.cpu.brand_string)" "$(LC_ALL=C system_profiler SPDisplaysDataType 2>/dev/null | awk -F": " '/Total Number of Cores/{print $2"c"; exit}')" "$(( $(sysctl -n hw.memsize) / 1073741824 ))" "$(sw_vers -productVersion)" "$(sw_vers -buildVersion)"'''
    return (
        page_html
        .replace("__BENCH_JS__", BENCH_JS)
        .replace("__SPECS_CMD_JSON__", json.dumps(specs_cmd))
        .replace("__BENCH_REFS__", bench_refs_json)
    )


def repo_host_label(url):
    u = str(url or "").lower()
    if "metalwatch-vi/metalwatch-vi.github.io/issues/" in u:
        return "Issue ↗"
    if "codeberg.org" in u:
        return "Codeberg ↗"
    if "git.gtahub.st" in u:
        return "git.gtahub.st ↗"
    if "reddit.com" in u:
        return "Reddit ↗"
    return "GitHub ↗"


def fast_track_choices(pick_24, pick_16, alt_24):
    """Use a distinct Fast Track alternative when both RAM tiers agree."""
    other = pick_16 if pick_16 and pick_16.get("track") == "fast_track" else None
    if not other or other["id"] == pick_24["id"]:
        other = alt_24
    if other and other["id"] != pick_24["id"] and other["name"] != pick_24["name"]:
        return f"{pick_24['name']} or {other['name']}"
    return pick_24["name"]


def build_compare_html(meta, projects, mac_tests, ecosystem, site_root, css_ver, img_size, hubs_css_ver=""):
    canonical = f"{site_root}/compare/"
    gh_url = f'https://github.com/{meta["repo_slug"]}'
    img_w, img_h = img_size
    analytics_tag = build_analytics_tag(meta)

    active = [p for p in projects if not p.get("archived")]
    by_id = {p["id"]: p for p in active}
    as_of_day = str(meta.get("last_updated_utc") or "")[:10]
    mw_by_pid = {p["id"]: resolve_active_mw_scores(p, mac_tests, meta=meta, as_of_day=as_of_day)[0] for p in active}
    top_kpi_ids = _top_kpi_port_ids(projects, mac_tests, as_of_day=as_of_day, limit=12, meta=meta)
    playable_active = sorted(
        [p for p in active if (p.get("scoring") or {}).get("playable")],
        key=lambda x: (0 if x.get("verification") == "Verified" else 1, -mw_by_pid[x["id"]]["score"], -float(x["score"]), x["id"]),
    )
    fast_list = [p for p in playable_active if p["track"] == "fast_track"]
    native_list = [p for p in playable_active if p["track"] == "native"]
    fast_top = fast_list[0] if fast_list else (playable_active[0] if playable_active else active[0])
    native_top = native_list[0] if native_list else (playable_active[0] if playable_active else active[0])

    rec_24, rec_24_reason = recommend_port(projects, mac_tests, ram_gb=24, track="fast_track", as_of=as_of_day)
    rec_16, rec_16_reason = recommend_port(projects, mac_tests, ram_gb=16, as_of=as_of_day)
    rec_arm64, rec_arm64_reason = recommend_port(projects, mac_tests, zero_wine=True, as_of=as_of_day)
    rec_24_lch, rec_24_lch_reason = recommend_port(projects, mac_tests, ram_gb=24, track="fast_track", require_launcher=True, ecosystem=ecosystem, as_of=as_of_day)
    rec_16_lch, _ = recommend_port(projects, mac_tests, ram_gb=16, require_launcher=True, ecosystem=ecosystem, as_of=as_of_day)
    rec_arm64_lch, _ = recommend_port(projects, mac_tests, zero_wine=True, require_launcher=True, ecosystem=ecosystem, as_of=as_of_day)

    pick_24 = rec_24 or fast_top
    pick_16 = rec_16 or fast_top
    pick_arm64 = rec_arm64 or native_top
    lch_24 = rec_24_lch or pick_24
    lch_16 = rec_16_lch or pick_16
    lch_arm64 = rec_arm64_lch or pick_arm64
    alt_24 = next((p for p in fast_list if eligible_project(p) and p["id"] != pick_24["id"]), None)
    alt_lch_24 = next((p for p in fast_list if eligible_project(p) and p["id"] != lch_24["id"]
                       and get_supported_launchers(p["id"], ecosystem=ecosystem)), None)
    hybrid_choices = fast_track_choices(pick_24, pick_16, alt_24)

    def _pick_date_html(reason_str):
        m = re.search(r"latest\s+(\d{4}-\d{2}-\d{2})", str(reason_str or ""))
        return f" Latest qualifying test for this RAM tier or track: <code>{m.group(1)}</code>." if m else ""

    vodka_macos = by_id.get("vodka-macos")
    winmac_lch = next((l for l in ((ecosystem or {}).get("launchers") or []) if l and l.get("id") == "winmac-launcher-macos"), None)
    winmac_lch_ver = str((winmac_lch or {}).get("version") or "").strip()
    winmac_lch_lbl = f"WinMac.app {winmac_lch_ver}".strip() if winmac_lch_ver else "WinMac.app"
    larp = by_id.get("larp-macos")
    neon = by_id.get("neonframes-macbox-gdk")
    zverdvd = by_id.get("zverdvd-m1-max")
    forjavi = by_id.get("forjavi")
    launcher = ((ecosystem or {}).get("launchers") or [None])[0]
    lch_ver = str((launcher or {}).get("version") or "").strip()
    lch_label = f"Americas Launcher {lch_ver}".strip() if lch_ver else "Americas Launcher"

    def _pstat(p):
        if not p:
            return "Insufficient verified evidence for this exact configuration"
        mw = mw_by_pid.get(p["id"]) or resolve_active_mw_scores(p, mac_tests, meta=meta, as_of_day=as_of_day)[0]
        return f"{p['name']} (MW {mw['score']:.1f} {mw['grade']} · {p['verification']})"

    def _best_observed(p):
        matches = [
            mt for mt in mac_tests
            if mt.get("project_id") == p["id"] and not is_regression(mt)
        ]
        if not matches:
            return str(p.get("milestone") or "Playable")

        # A reference may document stability without a numeric FPS (e.g. mt-054).
        reference = next((m for m in matches if m["id"] == p.get("reference_test_id")), None)
        verified = [m for m in matches if m["verification"] == "Verified"]

        def recency(m):
            return (m.get("tested_at") or m["date"], float(m.get("fps_sort") or 0))

        chosen = reference
        if p.get("verification") == "Verified" and verified:
            latest = max(verified, key=recency)
            if not reference or reference not in verified or (
                recency(latest) > recency(reference) and recency(latest)[1] >= recency(reference)[1]
            ):
                chosen = latest
        if not chosen:
            chosen = max(verified or matches, key=recency)
        build = f" · {chosen['build_ref']}" if chosen.get("build_ref") else ""
        return (
            f"{chosen['fps_label']} on {chosen['mac']} ({chosen['ram_gb']} GB)"
            f" · {chosen['verification']} · {chosen['id']}{build}"
        )

    def _exec_stack(p):
        po = p.get("pill_override")
        if po == "pill_arm64":
            return ("Pure ARM64 + Direct Metal", "arm64")
        if p.get("track") == "native":
            return ("Native Metal + Rosetta 2", "native")
        if po == "pill_hybrid":
            return ("Hybrid Direct Metal (Wine)", "hybrid")
        return ("Wine + D3DMetal", "fast")

    def _launcher_cell(p):
        supported = get_supported_launchers(p["id"], ecosystem=ecosystem)
        if not supported:
            return '<span style="color:var(--text-3)">Manual build</span>'
        labels = []
        for lch in supported:
            lid = lch.get("id")
            if lid == "americas-launcher-macos":
                labels.append(lch_label)
            elif lid == "winmac-launcher-macos":
                labels.append(winmac_lch_lbl)
            else:
                ver = str(lch.get("version") or "").strip()
                labels.append(f"{lch.get('name') or lid} {ver}".strip())
        return f'<a class="mt-src" href="../#mac-launcher">Yes ({html.escape(" / ".join(labels))})</a>'

    # Apples-to-Apples Standardized Tracks Only (Rush Hour ~150s & VIrage Reference, Verified only)
    std_track_runs = []
    for r in (mac_tests or []):
        if (r.get("verification") or r.get("status")) != "Verified" or is_regression(r):
            continue
        head_txt = " ".join(str(r.get(k) or "") for k in ("scene", "profile", "preset", "fps_label"))
        notes_clean = RE_WORKLOAD_NORMALIZED_OW.sub("", str(r.get("notes") or ""))
        comb_txt = f"{head_txt} {notes_clean}"
        if RE_WORKLOAD_FLYOVER.search(comb_txt):
            continue
        if re.search(r"\bvirage\b", comb_txt, re.I):
            tr_name = "VIrage Reference"
        elif re.search(r"\brush\s*hour\b", comb_txt, re.I):
            tr_name = "Rush Hour (~150s)"
        else:
            continue
        c_prof = "Series X" if _is_series_x_run(r) else "Series S"
        fg_raw = str(r.get("frame_generation") or "unknown").strip().lower()
        fg_lbl = "FG Off" if fg_raw == "off" else ("FG On (excl.)" if fg_raw == "on_excluded" else "Unknown")
        med_v = r.get("fps_median")
        fps_cell = f"{float(med_v):.1f} med" if med_v is not None else (
            f"{float(r['fps_avg']):.1f} avg" if r.get("fps_avg") is not None else html.escape(str(r.get("fps_label") or "n/a"))
        )
        low1_v = _extract_low_fps(r)
        low1_cell = f"{low1_v:.1f}" if low1_v > 0.0 else "-"
        res_cell = str(r.get("resolution") or "") or _format_res_upscaler(r)
        std_track_runs.append((tr_name, c_prof, -float(_test_native_fps(r)), r, fg_lbl, fps_cell, low1_cell, res_cell))

    std_track_runs.sort(key=lambda item: (0 if item[0] == "Rush Hour (~150s)" else 1, item[1], item[2], str(item[3].get("id") or "")))
    std_rows_html = "".join(
        f'<tr>'
        f'<td><span class="pill native mt-pill">{html.escape(tr_name)}</span></td>'
        f'<td>{html.escape(c_prof)}</td>'
        f'<td class="hw-chip-name">{html.escape(str(r.get("project") or ""))}</td>'
        f'<td>{html.escape(str(r.get("mac") or ""))} ({int(r.get("ram_gb") or 0)} GB)</td>'
        f'<td><code>{html.escape(res_cell)}</code></td>'
        f'<td>{html.escape(fg_lbl)}</td>'
        f'<td class="num-cell"><strong>{html.escape(fps_cell)}</strong></td>'
        f'<td class="num-cell">{html.escape(low1_cell)}</td>'
        f'<td><a class="mt-src" href="{html.escape(str(r.get("source_url") or ""))}" target="_blank" rel="noopener noreferrer">{html.escape(str(r.get("id") or ""))} ↗</a></td>'
        f'</tr>'
        for tr_name, c_prof, _neg, r, fg_lbl, fps_cell, low1_cell, res_cell in std_track_runs
    )
    virage_ver_count = sum(1 for item in std_track_runs if item[0] == "VIrage Reference")
    virage_note_txt = (
        "" if virage_ver_count > 0
        else " Note: VIrage Reference currently has 0 independent Verified submissions (contributor runs remain Self-reported)."
    )

    matrix_rows = []
    for p in playable_active:
        stack_lbl, stack_cls = _exec_stack(p)
        ver_cls = "verified" if p.get("verification") == "Verified" else "warn"
        obs_txt = _best_observed(p)
        p_mw = mw_by_pid[p["id"]]
        hub_slug = PORT_HUB_BY_PID.get(p["id"])
        kpi_slug = _kpi_port_slug(p["id"], top_kpi_ids)
        hub_link = (
            f'<a class="mt-src" href="../ports/{hub_slug}/">Deep Hub →</a>'
            if hub_slug else ""
        )
        row_id_attr = ' id="hybridmac"' if p["id"] == "hybridmac" else ""
        matrix_rows.append(
            f'<tr{row_id_attr}>'
            f'<td><div class="cmp-port-cell">'
            f'<a class="hw-chip-name" href="../#proj-{html.escape(p["id"])}" style="text-decoration:none">{html.escape(p["name"])}</a>'
            f'<a class="mt-src" href="{html.escape(p["url"])}" target="_blank" rel="noopener noreferrer" data-mw-kpi="out:{kpi_slug}">{html.escape(repo_host_label(p.get("url")))}</a>'
            f'{hub_link}'
            f'</div></td>'
            f'<td><div class="cmp-score-cell"><strong class="cmp-score-num">{p_mw["score"]:.1f} ({html.escape(p_mw["grade"])})</strong>'
            f'<span data-nosnippet style="font-family:var(--font-mono);font-size:0.73rem;color:var(--text-3)">PW {float(p["score"]):.1f}%</span>'
            f'<span class="pill {ver_cls} mt-pill">{html.escape(p["verification"])}</span></div></td>'
            f'<td><span class="pill {stack_cls} mt-pill">{html.escape(stack_lbl)}</span></td>'
            f'<td class="num-cell">{html.escape(project_ram_floor(p))}</td>'
            f'<td class="mt-fps"><div>{html.escape(obs_txt)}</div></td>'
            f'<td>{_launcher_cell(p)}</td>'
            f'</tr>'
        )
    matrix_html = "".join(matrix_rows)

    def _mw_pair(pid):
        m = mw_by_pid.get(pid)
        return f"{m['score']:.1f} {m['grade']}" if m else "n/a"

    wm_mw = _mw_pair("winmac-sahib453")
    fds_mw = _mw_pair("florida-driving-sim")
    vk_mw = _mw_pair("vodka-macos")
    bm_mw = _mw_pair("baremetalvi")
    wm_proj = by_id.get("winmac-sahib453") or fast_top
    bm_proj = by_id.get("baremetalvi") or native_top
    wm_ver = _extract_port_ver(wm_proj, "main")
    bm_ver = _extract_port_ver(bm_proj, "main")
    verdict_capsule_html = (
        f'<section class="verdict-capsule" id="verdict" aria-label="Answer-first comparison verdict">'
        f'<div class="verdict-kicker">VERDICT · UPDATED {html.escape(as_of_day)}</div>'
        f'<p>Across {len(playable_active)} active playable Apple Silicon ports (native rendered FPS only, zero Frame Gen): '
        f'<strong>{html.escape(_pstat(pick_24))}</strong> leads 24 GB+ Fast Track builds; '
        f'<strong>{html.escape(_pstat(pick_16))}</strong> leads audited 16-18 GB setups '
        f'(alongside <strong>Florida Driving Sim</strong> MW {html.escape(fds_mw)} across M2-M6 16 GB runs); '
        f'<strong>vodka-macos</strong> (MW {html.escape(vk_mw)}) leads multi-hour D3DMetal endurance on 24 GB+; '
        f'and <strong>{html.escape(_pstat(pick_arm64))}</strong> leads zero-Wine Pure ARM64 execution (~9.4-9.6 GB wired RAM).</p>'
        f'</section>'
    )
    mw_lbl = _mw_version_label(meta)
    page_title = "WinMac vs Florida Driving Sim vs vodka-macos | MetalWatch VI"
    page_desc = (
        f"Compare Mac ports by native FPS, RAM & {mw_lbl}: "
        f"WinMac ({wm_mw}), Florida Driving Sim ({fds_mw}), vodka-macos ({vk_mw}) & BareMetalVI."
    )
    _assert_seo_bounds(page_title, page_desc, "compare")
    org_entity = _org_entity(site_root)

    larp_txt = _pstat(larp) if larp else "larp-macos"
    vodka_txt = _pstat(vodka_macos) if vodka_macos else "vodka-macos"
    neon_txt = _pstat(neon) if neon else "NeonFrames"
    spec_m1 = _pstat(zverdvd) if zverdvd else (_pstat(forjavi) if forjavi else "ForjaVI")

    uma_warn = active_uma_warning_text(projects)
    pick_16_flag = " with WINMAC_SET=16gb" if pick_16["id"] == "winmac-sahib453" else ""
    pick_16_warning = f"{uma_warn} " if pick_16["id"] == "winmac-sahib453" else ""
    pick_16_card_detail = (
        'Build <code>3dda229</code> sustained 20-24 native FPS for 45 min on a base M5 with 16 GB '
        '(full run 14.0 mean / 16.3 median). '
        f'<strong>{html.escape(uma_warn)}</strong>'
        if pick_16["id"] == "winmac-sahib453"
        else f'Selected by the unified Verified rubric ({html.escape(rec_16_reason)}).'
    )
    lch_16_card_detail = (
        f'Available via <a href="../#mac-launcher">{html.escape(lch_label)}</a> or standalone WinMac.app. {html.escape(uma_warn)}'
        if lch_16["id"] == "winmac-sahib453"
        else f'Installed via <a href="../#mac-launcher">{html.escape(lch_label)}</a> with shared prefix save switching.'
    )
    pick_arm64_detail = (
        "Reopened <code>main+beta</code> Pure ARM64 + Direct Metal build with zero Wine or GPTK required and ~9.4-9.6 GB wired footprint."
        if pick_arm64["id"] == "baremetalvi"
        else f"Zero-Wine Pure ARM64 + Direct Metal build ({html.escape(rec_arm64_reason)})."
    )
    lch_arm64_detail = (
        "Standalone <code>main+beta</code> runner with zero Wine or Rosetta 2 and ~9.4-9.6 GB wired RAM."
        if lch_arm64["id"] == "baremetalvi"
        else "Standalone zero-Wine Pure ARM64 runner."
    )

    faq_items = [
        (
            "What is the best Mac port overall right now?",
            f"For 24 GB+ Fast Track setups, {_pstat(pick_24)} leads on Verified stability and native FPS. "
            f"For 16-18 GB Macs, {_pstat(pick_16)} leads. {pick_16_warning}"
            f"For CrossArch testing, check {vodka_txt}. "
            f"For zero-Wine Pure ARM64 execution, {_pstat(pick_arm64)} leads.",
        ),
        (
            "Should I pick Hybrid Direct Metal (WinMac / Florida Driving Sim) or Pure ARM64 (BareMetalVI)?",
            f"Pick Hybrid Direct Metal ({hybrid_choices}) if you want playable frame rates and 1-click setup via {lch_label} today. "
            f"Pick Pure ARM64 ({pick_arm64['name']}) if you want zero Wine and zero Rosetta 2 overhead, lower baseline wired memory (~9.4-9.6 GB), and direct native Metal research.",
        ),
        (
            "Which port should I pick for a 16 GB Mac vs a 32-48+ GB Mac?",
            f"On 16-18 GB Macs, stick to Series S presets with {pick_16['name']}{pick_16_flag} or Pure ARM64 {pick_arm64['name']} to limit swap. {pick_16_warning}"
            f"On 32-48+ GB Macs, {pick_24['name']}, {larp_txt} (live on git.gtahub.st, 4K HW RT), {vodka_txt}, and {neon_txt} (high-headroom low stutter) unlock higher presets without memory pressure.",
        ),
        (
            "What is the best runner for Americas Launcher MacOS?",
            f"For 24 GB+ Fast Track, pick {_pstat(lch_24)}. "
            f"For 16-18 GB Macs, pick {_pstat(lch_16)}{pick_16_flag}. {pick_16_warning}"
            f"For CrossArch, pick {vodka_txt} (also available via standalone Vodka Launcher); for 4K HW RT, pick {larp_txt} (live on git.gtahub.st). "
            f"For a zero-Wine Pure ARM64 alternative (~9.4-9.6 GB wired RAM), pick {_pstat(lch_arm64)}.",
        ),
    ]
    faq_blocks = "".join(
        f'<details class="faq-item"><summary class="faq-summary"><h3 class="faq-q">{html.escape(q)}</h3><span class="faq-chev" aria-hidden="true">+</span></summary>'
        f'<div class="faq-a"><p>{html.escape(a)}</p></div></details>'
        for q, a in faq_items
    )

    sibling_links = (
        '<a class="mc-hub-pill active" href="./">Compare</a>'
        '<a class="mc-hub-pill" href="../16gb/">16 GB</a>'
        '<a class="mc-hub-pill" href="../fixes/">Fixes</a>'
        + "".join(f'<a class="mc-hub-pill" href="../{ck}/">{ck.upper()}</a>' for ck in CHIP_HUBS)
        + '<a class="mc-hub-pill" href="../">All</a>'
    )

    date_pub = meta.get("date_published_utc") or meta["last_updated_utc"]
    primary_img = _primary_image_obj(site_root, img_size, page_title)
    jsonld = json.dumps(
        {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "WebPage",
                    "@id": f"{canonical}#webpage",
                    "url": canonical,
                    "name": page_title,
                    "description": page_desc,
                    "inLanguage": "en",
                    "isPartOf": {"@id": f"{site_root}/#website"},
                    "primaryImageOfPage": primary_img,
                    "image": primary_img,
                    "thumbnailUrl": f"{site_root}/assets/miami-night.jpg",
                    "datePublished": date_pub,
                    "dateModified": meta["last_updated_utc"],
                    "publisher": org_entity,
                },
                {
                    "@type": "BreadcrumbList",
                    "itemListElement": [
                        {"@type": "ListItem", "position": 1, "name": "MetalWatch VI", "item": f"{site_root}/"},
                        {"@type": "ListItem", "position": 2, "name": "Compare Ports", "item": canonical},
                    ],
                },
                {
                    "@type": "ItemList",
                    "@id": f"{canonical}#itemlist",
                    "name": f"Active Playable Apple Silicon Ports ({len(playable_active)})",
                    "numberOfItems": len(playable_active),
                    "itemListElement": [
                        {
                            "@type": "ListItem",
                            "position": i + 1,
                            "name": _pstat(p),
                            "url": f"{site_root}/#proj-{p['id']}",
                        }
                        for i, p in enumerate(playable_active)
                    ],
                },
                {
                    "@type": "FAQPage",
                    "mainEntity": [
                        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                        for q, a in faq_items
                    ],
                },
            ],
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(page_title)}</title>
  <meta name="description" content="{html.escape(page_desc)}">
  <meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1">
  <link rel="canonical" href="{html.escape(canonical)}">
  <link rel="alternate" type="application/atom+xml" title="MetalWatch-VI Changelog" href="{html.escape(site_root)}/feed.xml">
  <link rel="alternate" type="text/plain" title="LLMs Guide" href="{html.escape(site_root)}/llms.txt">
  <meta name="theme-color" content="#0a0a10">
  <meta name="application-name" content="MetalWatch VI">
  <link rel="icon" href="../favicon.ico?v=2" sizes="48x48">
  <link rel="icon" type="image/svg+xml" href="../assets/favicon.svg?v=2">
  <link rel="icon" type="image/png" sizes="48x48" href="../assets/favicon-48.png?v=2">
  <link rel="icon" type="image/png" sizes="96x96" href="../assets/favicon-96.png?v=2">
  <link rel="icon" type="image/png" sizes="192x192" href="../assets/favicon-192.png?v=2">
  <link rel="apple-touch-icon" sizes="180x180" href="../assets/apple-touch-icon.png?v=2">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="MetalWatch VI">
  <meta property="og:title" content="{html.escape(page_title)}">
  <meta property="og:description" content="{html.escape(page_desc)}">
  <meta property="og:url" content="{html.escape(canonical)}">
  <meta property="og:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta property="og:image:width" content="{img_w}">
  <meta property="og:image:height" content="{img_h}">
  <meta property="og:image:alt" content="{html.escape(page_title)}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{html.escape(page_title)}">
  <meta name="twitter:description" content="{html.escape(page_desc)}">
  <meta name="twitter:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta name="twitter:image:alt" content="{html.escape(page_title)}">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../style.css?v={css_ver}">
  <link rel="stylesheet" href="../hubs.css?v={hubs_css_ver}">
  <style>
    .cmp-port-cell {{ display: flex; flex-direction: column; gap: 3px; }}
    .cmp-score-cell {{ display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }}
    .cmp-score-num {{ font-family: var(--font-mono); font-size: 0.92rem; color: var(--text); }}
  </style>
  <script type="application/ld+json">{jsonld}</script>
  <script>try{{if(localStorage.getItem('mw-theme')==='light')document.documentElement.setAttribute('data-theme','light');}}catch(_){{}}</script>{analytics_tag}
</head>
<body>
  <a class="skip-link" href="#matrix">Skip to comparison matrix</a>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand-group">
        <a href="../" class="brand">
          <svg class="brand-ring" viewBox="0 0 28 28" fill="none" aria-hidden="true">
            <defs><linearGradient id="logoGrad" x1="0" y1="0" x2="28" y2="28" gradientUnits="userSpaceOnUse"><stop offset="0%" stop-color="#8b5cf6"/><stop offset="52%" stop-color="#ec4899"/><stop offset="100%" stop-color="#fb923c"/></linearGradient></defs>
            <circle cx="14" cy="14" r="10.5" stroke="url(#logoGrad)" stroke-width="3.6" stroke-dasharray="52 14" stroke-linecap="round"/>
          </svg>
          <span>MetalWatch <span class="brand-vi">VI</span></span>
        </a>
        <nav class="nav-links" aria-label="Port comparison navigation">
          <a href="../playbook/" class="nav-pb">Playbook</a>
          <a href="../">← Full Tracker</a>
          <a href="#pick">Quick Picker</a>
          <a href="#matrix">Full Matrix ({len(playable_active)})</a>
          <a href="#faq">FAQ</a>
        </nav>
      </div>
      <div class="topbar-right">
        <div class="mc-hubs">{sibling_links}</div>
      </div>
    </div>
    <nav class="mobile-nav" aria-label="Quick sections">
      <a href="../playbook/" class="nav-pb">Playbook</a>
      <a href="../">← Full Tracker</a>
      <a href="#pick">Quick Picker</a>
      <a href="#americas-launcher">Launcher Runners</a>
      <a href="#matrix">Full Matrix ({len(playable_active)})</a>
      <a href="#faq">FAQ</a>
    </nav>
  </header>

  <main class="container main-wrap">
    <section class="hub-hero overall-card" style="margin-top:22px">
      <div class="hub-crumb"><a href="../">MetalWatch VI</a> / Side-by-Side Port Comparison</div>
      <div class="micro-kicker">APPLE SILICON PORT COMPARISON · EVERGREEN MATRIX · UPDATED <time datetime="{html.escape(meta['last_updated_utc'])}">{html.escape(meta['last_updated_utc'])}</time></div>
      <h1 class="hub-h1">WinMac vs Florida Driving Sim vs vodka-macos: Compare Mac Ports</h1>
      {verdict_capsule_html}
      <p class="rc-summary" style="margin-bottom:16px">Compare all {len(playable_active)} active playable Apple Silicon builds side by side: execution stack, unified RAM floor, observed native FPS (no Frame Gen), and 1-click launcher support.</p>
      <div class="pill-row">
        <span class="pill native">{len(playable_active)} Active Playable Ports</span>
        <span class="pill">Native FPS Only · No Frame Gen</span>
        <span class="pill verified">Updated Live From Audited Benchmarks</span>
      </div>
      <div class="hero-pills" style="margin-bottom:0">
        <a class="hero-cta glow" href="../#mac-checker">Check Your Mac (Chip + RAM) →</a>
        <a class="hero-cta" href="../16gb/">16 GB Survival Guide →</a>
        <a class="hero-cta" href="../bench/">Analyze Your Log →</a>
        <a class="hero-cta" href="../ports/winmac/">WinMac Hub →</a>
        <a class="hero-cta" href="../ports/florida-driving-sim/">Florida Driving Sim Hub →</a>
        <a class="hero-cta" href="../ports/vodka-macos/">vodka-macos Hub →</a>
        <a class="hero-cta" href="../ports/baremetalvi/">BareMetalVI Hub →</a>
        <a class="hero-cta" href="../ports/macbox-gdk/">MacBox GDK Hub →</a>
      </div>
    </section>

    <section class="section-block" id="pick">
      <div class="sec-head"><div>
        <div class="micro-kicker">DECISION GUIDE BY APPLE SILICON HARDWARE</div>
        <h2 class="sec-title">Quick Picker: Best Port by Mac Setup</h2>
      </div></div>
      <div class="pb-grid">
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">1. 24 GB+ Macs (Highest Overall Speed &amp; Stability)</h3>
            <span class="pb-card-meta">{html.escape(pick_24['verification'])}</span>
          </div>
          <p class="pb-card-desc"><strong>{html.escape(_pstat(pick_24))}.</strong>{(f' Also check <strong>{html.escape(_pstat(alt_24))}</strong>.' if alt_24 else '')}{_pick_date_html(rec_24_reason)} 1-click install via <a href="../#mac-launcher">{html.escape(lch_label)}</a>.</p>
        </article>
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">2. 16-18 GB Macs (Tight Unified RAM)</h3>
            <span class="pb-card-meta">{html.escape(pick_16['verification'])}</span>
          </div>
          <p class="pb-card-desc"><strong>{html.escape(_pstat(pick_16))}.</strong> {pick_16_card_detail}{_pick_date_html(rec_16_reason)} See the <a href="../16gb/">16 GB Guide</a> or <a href="../#mac-launcher">Americas Launcher</a>.</p>
        </article>
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">3. Zero-Wine / Pure ARM64 (No Rosetta, Lowest Overhead)</h3>
            <span class="pb-card-meta">{html.escape(pick_arm64['verification'])}</span>
          </div>
          <p class="pb-card-desc"><strong>{html.escape(_pstat(pick_arm64))}.</strong> {pick_arm64_detail}{_pick_date_html(rec_arm64_reason)}</p>
        </article>
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">4. Specialists (4K HW RT, 48 GB+ Low Stutter, CrossArch, M1 Max)</h3>
            <span class="pb-card-meta">Targeted</span>
          </div>
          <p class="pb-card-desc"><strong>{html.escape(larp_txt)}</strong> (live on <code>git.gtahub.st</code>, 4K HW RT DXR 1.1), <strong>{html.escape(neon_txt)}</strong> (48 GB+ low stutter), <strong>{html.escape(vodka_txt)}</strong> (CrossArch), and <strong>{html.escape(spec_m1)}</strong> (M1/M2 Apple7/8 GPUs).</p>
        </article>
      </div>
      <div class="cmp-lch-strip" id="americas-launcher">
        <strong>1-Click Launcher Picks ({html.escape(lch_label)} &amp; {html.escape(winmac_lch_lbl)}):</strong>
        24 GB+ Fast Track: <strong>{html.escape(_pstat(lch_24))}</strong>{(f' (or <strong>{html.escape(_pstat(alt_lch_24))}</strong>)' if alt_lch_24 else '')} ·
        16-18 GB: <strong>{html.escape(_pstat(lch_16))}</strong> ·
        CrossArch: <strong>{html.escape(vodka_txt)}</strong> ·
        Pure ARM64: <strong>{html.escape(_pstat(lch_arm64))}</strong>.
        New in {html.escape(lch_label)}: pick <strong>Rosetta 2 vs Native ARM64 Wine 12</strong> before installing WinMac (shared saves with WinMac 0.1.14), tabbed Settings (Picture, Controls, DualSense, World, System), and Palmera save detection.
        <a class="mt-src" href="../#mac-launcher" style="margin-left:6px">Open Unified Launchers →</a>
      </div>
    </section>

    <section class="section-block" id="winmac-vs-baremetalvi">
      <div class="sec-head"><div>
        <div class="micro-kicker">HYBRID DIRECT METAL VS PURE ARM64 · HEAD-TO-HEAD</div>
        <h2 class="sec-title">WinMac vs BareMetalVI: Architecture, RAM &amp; Verified Tier FPS</h2>
      </div></div>
      <div class="hw-table-wrap">
        <table class="hw-table">
          <caption>Side-by-side comparison of WinMac (sahib453) vs BareMetalVI. Native FPS values reflect distinct hardware tiers, presets, and scenes; never extrapolate a single unmatched run as a universal speed ratio.</caption>
          <thead>
            <tr>
              <th scope="col">Dimension</th>
              <th scope="col">WinMac (sahib453)</th>
              <th scope="col">BareMetalVI</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td class="hw-chip-name">Architecture</td>
              <td>Hybrid Direct Metal: Wine (Rosetta 2 or Native ARM64 CrossArch) + custom native Metal backend (no D3DMetal).</td>
              <td>Pure ARM64 AOT + Direct Metal: zero Wine, zero Rosetta 2, zero D3DMetal / GPTK.</td>
            </tr>
            <tr>
              <td class="hw-chip-name">{html.escape(mw_lbl)} &amp; Version</td>
              <td><strong>MW {html.escape(wm_mw)}</strong> · <code>{html.escape(wm_ver)}</code> (<a class="mt-src" href="../ports/winmac/">WinMac Hub →</a>)</td>
              <td><strong>MW {html.escape(bm_mw)}</strong> · <code>{html.escape(bm_ver)}</code> (<a class="mt-src" href="../ports/baremetalvi/">BareMetalVI Hub →</a>)</td>
            </tr>
            <tr>
              <td class="hw-chip-name">16 GB Unified RAM Behavior</td>
              <td>Tuned Series S preset (<code>WINMAC_SET=16gb</code>) with memory governor; verified across M1/M4/M5/M6 16 GB.</td>
              <td>~9.4-9.6 GB baseline wired footprint (lowest unified RAM overhead; verified 25m crash-free on M1 16 GB).</td>
            </tr>
            <tr>
              <td class="hw-chip-name">Verified Native FPS by Tier (FG Off)</td>
              <td>Base 16 GB: 15.8 med / 15.9 avg (M5 Air 16 GB), 24.0 avg (M6 16 GB). Pro/Max: 33.9 med (M5 Pro 48 GB), 43.9 avg flyover (M4 Max 64 GB).</td>
              <td>Base 16 GB: ~3.3 FPS (M1 16 GB). Pro/Max: 17.7 med (M4 Pro 24 GB), 15.8 med Series X HW RT (M3 Max 48 GB).</td>
            </tr>
            <tr>
              <td class="hw-chip-name">Setup Path</td>
              <td>Official standalone <code>{html.escape(winmac_lch_lbl)}</code> (ready-built ~4 GB engine in minutes) or <code>{html.escape(lch_label)}</code>.</td>
              <td>Direct repo build (<code>main</code> + <code>beta</code>) or zero-Wine runner inside <code>{html.escape(lch_label)}</code>.</td>
            </tr>
            <tr>
              <td class="hw-chip-name">Key Trade-Offs</td>
              <td>Highest feature completeness (HDR10, FSR 4, hardware Metal RT, broad M1-M6 logs), still relies on a Wine userland layer.</td>
              <td>Eliminates Wine and Rosetta 2 entirely (post-Rosetta ready, lowest wired memory), currently CPU submit-bound on Pro/Max.</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="section-block" id="launchers">
      <div class="sec-head"><div>
        <div class="micro-kicker">GUI FRONTENDS &amp; RUNNER MANAGERS · ZERO GAME FILES</div>
        <h2 class="sec-title">Mac Launchers &amp; Frontends: Americas Launcher MacOS vs WinMac.app</h2>
      </div></div>
      <div class="hw-table-wrap">
        <table class="hw-table">
          <caption>Comparison of audited macOS setup frontends (setup helpers only; zero game files, keys, or SDKs included).</caption>
          <thead>
            <tr>
              <th scope="col">Feature</th>
              <th scope="col">{html.escape(lch_label)}</th>
              <th scope="col">{html.escape(winmac_lch_lbl)}</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td class="hw-chip-name">UI Stack &amp; Scope</td>
              <td>Multi-runner Avalonia macOS <code>.app</code> (<code>JzM1ckey/AmericasLauncher-MacOS</code>, GPL-3.0).</td>
              <td>Official WinMac-only native SwiftUI <code>.app</code> shipped directly with <code>sahib453/WinMac</code> (GPL-3.0).</td>
            </tr>
            <tr>
              <td class="hw-chip-name">Supported Runners</td>
              <td>WinMac (Rosetta 2 / Native ARM64 Wine 12), WinMac 16 GB, MacBox GDK (0xjohnny / srt54558), BareMetalVI, vodka-macos, larp-macos, Palmera save detection.</td>
              <td>WinMac only (Rosetta 2 and optional Native ARM64 Wine 12 + CrossArch).</td>
            </tr>
            <tr>
              <td class="hw-chip-name">Install &amp; Updates</td>
              <td>Live MetalWatch VI {html.escape(mw_lbl)} runner sorting + SHA-256 verified self-updates.</td>
              <td>Ready-built 49 MB download (~4 GB engine on disk in minutes, no Homebrew or Xcode required) + SHA-256 check.</td>
            </tr>
            <tr>
              <td class="hw-chip-name">Mods, Saves &amp; Tools</td>
              <td>Sidebar Mods page (per-runner <code>.dll</code>/<code>.asi</code> isolation for WinMac &amp; vodka-macos), shared saves + 10-slot auto-backups, per-runner shader-cache clear.</td>
              <td>4 hardware play goals, live F10 HDR page &amp; override indicators, filterable community configs, signed A/B benchmarks, shared saves folder.</td>
            </tr>
            <tr>
              <td class="hw-chip-name">Guides &amp; Fixes</td>
              <td><a class="mt-src" href="../fixes/#americas-launcher-macos">Troubleshooting &amp; Setup Notes →</a> · <a class="mt-src" href="../#mac-launcher">Launcher Section →</a></td>
              <td><a class="mt-src" href="../ports/winmac/">WinMac Hub →</a> · <a class="mt-src" href="../#mac-launcher">Launcher Section →</a></td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="section-block" id="standardized-tracks">
      <div class="sec-head"><div>
        <div class="micro-kicker">APPLES-TO-APPLES · VERIFIED REPEATABLE BENCHMARKS ONLY</div>
        <h2 class="sec-title">Standardized Tracks Only: Rush Hour (~150s) &amp; VIrage Reference</h2>
      </div></div>
      <div class="hw-table-wrap">
        <table class="hw-table">
          <caption>Verified runs strictly from repeatable Rush Hour (~150s) and VIrage Reference tracks, grouped by track and console profile (native FPS only; 1% low lists real 1% low only, never p10).{html.escape(virage_note_txt)}</caption>
          <thead>
            <tr>
              <th scope="col">Track</th>
              <th scope="col">Profile</th>
              <th scope="col">Port</th>
              <th scope="col">Chip &amp; RAM</th>
              <th scope="col">Internal → Output</th>
              <th scope="col">FG State</th>
              <th scope="col">Median FPS</th>
              <th scope="col">1% Low</th>
              <th scope="col">Proof</th>
            </tr>
          </thead>
          <tbody>{std_rows_html}</tbody>
        </table>
      </div>
    </section>

    <section class="section-block" id="matrix">
      <div class="sec-head"><div>
        <div class="micro-kicker">LIVE DATA FROM PORTWATCH RUBRIC &amp; AUDITED BENCHMARKS</div>
        <h2 class="sec-title">Full Side-by-Side Comparison ({len(playable_active)} Active Playable Ports)</h2>
      </div></div>
      <div class="hw-table-wrap">
        <table class="hw-table">
          <caption>Active playable Apple Silicon ports ranked by Verification and live {html.escape(mw_lbl)} (RAM in GB, native FPS only).</caption>
          <thead>
            <tr>
              <th scope="col">Port</th>
              <th scope="col">Score &amp; Status</th>
              <th scope="col">Execution Stack</th>
              <th scope="col">Practical RAM Floor (GB)</th>
              <th scope="col">Observed Native FPS &amp; Scene</th>
              <th scope="col">1-Click Launcher</th>
            </tr>
          </thead>
          <tbody>{matrix_html}</tbody>
        </table>
      </div>
    </section>

    <section class="section-block" id="faq">
      <div class="sec-head"><div>
        <div class="micro-kicker">FREQUENTLY ASKED QUESTIONS</div>
        <h2 class="sec-title">Port Selection FAQ</h2>
      </div></div>
      <div class="faq-list">{faq_blocks}</div>
    </section>
  </main>

  <footer class="site-footer">
    <div class="footer-inner">
      <div>{html.escape(meta["disclaimer"])}</div>
      <div class="footer-links">
        <a href="../">Full Tracker (EN)</a>
        <a href="../fixes/">Fixes</a>
        <a href="../es/">ES</a><a href="../fr/">FR</a><a href="../de/">DE</a><a href="../pt/">PT</a>
        <a href="../api/v1/latest.json">API</a>
        <a href="../latest.txt">latest.txt</a>
        <a href="{gh_url}" target="_blank" rel="noopener noreferrer">GitHub</a>
      </div>
    </div>
  </footer>
  <script>{FILE_LINKS_JS}</script>
</body>
</html>
"""



def build_fixes_html(meta, projects, mac_tests, ecosystem, playbook, site_root, css_ver, img_size, hubs_css_ver=""):
    canonical = f"{site_root}/fixes/"
    gh_url = f'https://github.com/{meta["repo_slug"]}'
    img_w, img_h = img_size
    analytics_tag = build_analytics_tag(meta)

    active = [p for p in projects if not p.get("archived")]
    by_id = {p["id"]: p for p in active}
    playable_active = sorted(
        [p for p in active if (p.get("scoring") or {}).get("playable")],
        key=lambda x: -float(x["score"]),
    )
    active_fast = sorted((p for p in active if p["track"] == "fast_track"), key=lambda x: -float(x["score"]))
    active_native = sorted((p for p in active if p["track"] == "native"), key=lambda x: -float(x["score"]))
    fast_top = active_fast[0] if active_fast else (playable_active[0] if playable_active else active[0])
    native_top = active_native[0] if active_native else (playable_active[0] if playable_active else active[0])
    winmac = by_id.get("winmac-sahib453") or fast_top
    macbox = by_id.get("srt54558-macbox-gdk") or fast_top
    archived_projs = sorted([p for p in projects if p.get("archived")], key=lambda x: -float(x.get("score") or 0.0))

    launcher = ((ecosystem or {}).get("launchers") or [None])[0]
    lch_name = str((launcher or {}).get("name") or "Americas Launcher MacOS").strip()
    lch_ver = str((launcher or {}).get("version") or "").strip()
    lch_label = f"{lch_name} {lch_ver}".strip() if lch_ver else lch_name

    as_of_day = str(meta.get("last_updated_utc") or "")[:10]
    mw_by_pid = {p["id"]: resolve_active_mw_scores(p, mac_tests, meta=meta, as_of_day=as_of_day)[0] for p in active}
    page_title = "VI Mac Fixes | 16 GB OOM, Crashes, Stutter & Saves"
    page_desc = (
        "Fix VI crashes on Apple Silicon M1-M6: 16 GB out-of-memory errors, Metal 3/4 hangs, "
        "audio stutter, save transfers & archived HTTP 451 repos."
    )
    _assert_seo_bounds(page_title, page_desc, "fixes")
    org_entity = _org_entity(site_root)

    def _fix_mw(p):
        m = mw_by_pid.get(p["id"]) or resolve_active_mw_scores(p, mac_tests, meta=meta, as_of_day=as_of_day)[0]
        return f"MW {m['score']:.1f} {m['grade']}"

    archived_rows = []
    for p in archived_projs:
        is_native = p.get("track") == "native"
        track_lbl = "Native Metal" if is_native else "Fast Track"
        track_cls = "native" if is_native else "fast"
        if is_native:
            succ_html = (
                f'<a class="mt-src" href="../#proj-{html.escape(native_top["id"])}">'
                f'{html.escape(native_top["name"])} ({_fix_mw(native_top)} Pure ARM64) →</a>'
            )
        else:
            succ_html = (
                f'<a class="mt-src" href="../#proj-{html.escape(macbox["id"])}">'
                f'{html.escape(macbox["name"])} (24 GB+ MacBox GDK)</a> · '
                f'<a class="mt-src" href="../#proj-{html.escape(winmac["id"])}">'
                f'{html.escape(winmac["name"])} ({_fix_mw(winmac)} · 16 GB) →</a>'
            )
        archived_rows.append(
            f'<tr>'
            f'<td><strong>{html.escape(p["name"])}</strong><div class="mt-prof"><code>{html.escape(p["repo"])}</code></div></td>'
            f'<td><span class="pill {track_cls} mt-pill">{html.escape(track_lbl)}</span></td>'
            f'<td><span data-nosnippet><strong>{float(p.get("score") or 0.0):.1f}%</strong></span><div class="mt-prof">{html.escape(str(p.get("milestone") or "Archived"))}</div></td>'
            f'<td>{succ_html}</td>'
            f'</tr>'
        )
    archived_html = "".join(archived_rows)

    uma_warn = active_uma_warning_text(projects)
    faq_items = [
        (
            "Why does MacBox GDK or WinMac crash or turn blurry on a 16 GB Mac?",
            f"16 GB Apple Silicon Macs hit a hard ~11.8 GiB UMA working set cliff under Wine + D3DMetal, causing mip-downscale texture blur or Mach VM OOM crashes. {uma_warn} For other 16 GB Macs, test the WinMac Series S memory preset, or run zero-Wine Pure ARM64 {native_top['name']} at ~9.4 GiB wired memory. See /16gb/, /air-mod/, and /playbook/guides/mach-vm-uma/.",
            f'16 GB Apple Silicon Macs hit a hard <strong>~11.8 GiB UMA working set cliff</strong> under Wine + D3DMetal, causing mip-downscale texture blur or Mach VM OOM crashes. <strong>{html.escape(uma_warn)}</strong> For other 16 GB Macs, test the WinMac Series S memory preset, or run zero-Wine Pure ARM64 <strong>{html.escape(native_top["name"])}</strong> at ~9.4 GiB wired memory. See the <a href="../16gb/">16 GB Survival Guide</a>, <a href="../air-mod/">Air Thermal Mod Guide</a>, and <a href="../playbook/guides/mach-vm-uma/">Mach VM &amp; UMA Blueprint</a>.',
        ),
        (
            "How do I fix severe stutter and high kernel CPU usage under Wine on macOS?",
            f"Severe frame-time spikes and ~74% kernel CPU usage are typically caused by the Wine audio_client_timer thread leak spawning ~4,500 threads. Update to {macbox['name']} (fixed in #182) and enable HALVES_COALESCE=1 plus WINEMSYNC=1. Validate your frame pacing in /bench/ and review /playbook/guides/cpu-wall-hle-offloads/.",
            f'Severe frame-time spikes and ~74% kernel CPU usage are typically caused by the Wine <code>audio_client_timer</code> thread leak spawning ~4,500 threads. Update to <strong>{html.escape(macbox["name"])}</strong> (fixed in <code>#182</code>) and enable <code>HALVES_COALESCE=1</code> plus <code>WINEMSYNC=1</code>. Validate your frame pacing in <a href="../bench/">/bench/</a> and review the <a href="../playbook/guides/cpu-wall-hle-offloads/">CPU Wall &amp; HLE Offloads Blueprint</a>.',
        ),
        (
            "Why do I get black screens or missing Ray Tracing on M1 and M2 Macs?",
            "Under the official Apple MTLGPUFamily cutoff, M1 (Apple7) and M2 (Apple8) lack hardware Ray Tracing and hardware Mesh Shaders, which start on M3/M4 (Apple9), M5 (Apple10), and M6 (Apple11). Disable DXR / HW Ray Tracing, stick to Series S / RT-off presets, and check /m1/, /m2/, and /playbook/guides/shaders-air-agx/.",
            'Under the official Apple <code>MTLGPUFamily</code> cutoff, <strong>M1 (Apple7)</strong> and <strong>M2 (Apple8)</strong> lack hardware Ray Tracing and hardware Mesh Shaders, which start on <strong>M3/M4 (Apple9)</strong>, <strong>M5 (Apple10)</strong>, and <strong>M6 (Apple11)</strong>. Disable DXR / HW Ray Tracing, stick to Series S / RT-off presets, and check the <a href="../m1/">M1</a> / <a href="../m2/">M2</a> guides and <a href="../playbook/guides/shaders-air-agx/">AIR &amp; AGX Shaders Blueprint</a>.',
        ),
        (
            "How do I switch saves between MacBox GDK and WinMac, and verify my FPS is real (no Frame Gen)?",
            f"Use {lch_label} built-in Save page to switch prefix folders cleanly between MacBox GDK and WinMac without overwriting profiles. To confirm your FPS is real native rendering rather than interpolated Frame Gen, drop your benchmark log into /bench/ for 100% local anti-Frame Gen and bottleneck detection.",
            f'Use <a href="../compare/#americas-launcher">{html.escape(lch_label)}</a> built-in Save page to switch prefix folders cleanly between MacBox GDK and WinMac without overwriting profiles. To confirm your FPS is real native rendering rather than interpolated Frame Gen, drop your benchmark log into <a href="../bench/">/bench/</a> for 100% local anti-Frame Gen and bottleneck detection.',
        ),
        (
            "What happened to archived or taken-down Mac repos like ApplePickerVI, Halfwave50, Native-Victory-macOS, or VIctory-macOS?",
            f"Early community repositories were archived, consolidated, or became unavailable as maintainers merged efforts into cleaner builds (and baghdady92usa/larp-macos moved from GitHub HTTP 451 to its live git.gtahub.st mirror). Active clean-room successors are {macbox['name']} ({_fix_mw(macbox)}, 24 GB+), {winmac['name']} ({_fix_mw(winmac)}, #1 / 16 GB), and {native_top['name']} ({_fix_mw(native_top)}, Pure ARM64 Native Metal).",
            f'Early community repositories were archived, consolidated, or became unavailable as maintainers merged efforts into cleaner builds (and <code>baghdady92usa/larp-macos</code> moved from GitHub HTTP 451 to its live <code>git.gtahub.st</code> mirror). Active clean-room successors are <a href="../#proj-{html.escape(macbox["id"])}">{html.escape(macbox["name"])}</a> ({_fix_mw(macbox)}, 24 GB+), <a href="../#proj-{html.escape(winmac["id"])}">{html.escape(winmac["name"])}</a> ({_fix_mw(winmac)}, #1 / 16 GB), and <a href="../#proj-{html.escape(native_top["id"])}">{html.escape(native_top["name"])}</a> ({_fix_mw(native_top)}, Pure ARM64 Native Metal).',
        ),
    ]
    faq_blocks = "".join(
        f'<details class="faq-item"><summary class="faq-summary"><h3 class="faq-q">{html.escape(q)}</h3><span class="faq-chev" aria-hidden="true">+</span></summary>'
        f'<div class="faq-a"><p>{a_html}</p></div></details>'
        for q, _a_txt, a_html in faq_items
    )

    sibling_links = (
        '<a class="mc-hub-pill" href="../compare/">Compare</a>'
        '<a class="mc-hub-pill" href="../16gb/">16 GB</a>'
        '<a class="mc-hub-pill active" href="./">Fixes</a>'
        + "".join(f'<a class="mc-hub-pill" href="../{ck}/">{ck.upper()}</a>' for ck in CHIP_HUBS)
        + '<a class="mc-hub-pill" href="../">All</a>'
    )

    date_pub = meta.get("date_published_utc") or meta["last_updated_utc"]
    primary_img = _primary_image_obj(site_root, img_size, page_title)
    jsonld = json.dumps(
        {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "WebPage",
                    "@id": f"{canonical}#webpage",
                    "url": canonical,
                    "name": page_title,
                    "description": page_desc,
                    "inLanguage": "en",
                    "isPartOf": {"@id": f"{site_root}/#website"},
                    "primaryImageOfPage": primary_img,
                    "image": primary_img,
                    "thumbnailUrl": f"{site_root}/assets/miami-night.jpg",
                    "datePublished": date_pub,
                    "dateModified": meta["last_updated_utc"],
                    "publisher": org_entity,
                },
                {
                    "@type": "BreadcrumbList",
                    "itemListElement": [
                        {"@type": "ListItem", "position": 1, "name": "MetalWatch VI", "item": f"{site_root}/"},
                        {"@type": "ListItem", "position": 2, "name": "Mac Fixes & Archived Repos", "item": canonical},
                    ],
                },
                {
                    "@type": "FAQPage",
                    "mainEntity": [
                        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a_txt}}
                        for q, a_txt, _a_html in faq_items
                    ],
                },
            ],
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(page_title)}</title>
  <meta name="description" content="{html.escape(page_desc)}">
  <meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1">
  <link rel="canonical" href="{html.escape(canonical)}">
  <link rel="alternate" type="application/atom+xml" title="MetalWatch-VI Changelog" href="{html.escape(site_root)}/feed.xml">
  <link rel="alternate" type="text/plain" title="LLMs Guide" href="{html.escape(site_root)}/llms.txt">
  <meta name="theme-color" content="#0a0a10">
  <meta name="application-name" content="MetalWatch VI">
  <link rel="icon" href="../favicon.ico?v=2" sizes="48x48">
  <link rel="icon" type="image/svg+xml" href="../assets/favicon.svg?v=2">
  <link rel="icon" type="image/png" sizes="48x48" href="../assets/favicon-48.png?v=2">
  <link rel="icon" type="image/png" sizes="96x96" href="../assets/favicon-96.png?v=2">
  <link rel="icon" type="image/png" sizes="192x192" href="../assets/favicon-192.png?v=2">
  <link rel="apple-touch-icon" sizes="180x180" href="../assets/apple-touch-icon.png?v=2">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="MetalWatch VI">
  <meta property="og:title" content="{html.escape(page_title)}">
  <meta property="og:description" content="{html.escape(page_desc)}">
  <meta property="og:url" content="{html.escape(canonical)}">
  <meta property="og:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta property="og:image:width" content="{img_w}">
  <meta property="og:image:height" content="{img_h}">
  <meta property="og:image:alt" content="{html.escape(page_title)}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{html.escape(page_title)}">
  <meta name="twitter:description" content="{html.escape(page_desc)}">
  <meta name="twitter:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta name="twitter:image:alt" content="{html.escape(page_title)}">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../style.css?v={css_ver}">
  <link rel="stylesheet" href="../hubs.css?v={hubs_css_ver}">
  <script type="application/ld+json">{jsonld}</script>
  <script>try{{if(localStorage.getItem('mw-theme')==='light')document.documentElement.setAttribute('data-theme','light');}}catch(_){{}}</script>{analytics_tag}
</head>
<body>
  <a class="skip-link" href="#crashes">Skip to common fixes</a>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand-group">
        <a href="../" class="brand">
          <svg class="brand-ring" viewBox="0 0 28 28" fill="none" aria-hidden="true">
            <defs><linearGradient id="logoGrad" x1="0" y1="0" x2="28" y2="28" gradientUnits="userSpaceOnUse"><stop offset="0%" stop-color="#8b5cf6"/><stop offset="52%" stop-color="#ec4899"/><stop offset="100%" stop-color="#fb923c"/></linearGradient></defs>
            <circle cx="14" cy="14" r="10.5" stroke="url(#logoGrad)" stroke-width="3.6" stroke-dasharray="52 14" stroke-linecap="round"/>
          </svg>
          <span>MetalWatch <span class="brand-vi">VI</span></span>
        </a>
        <nav class="nav-links" aria-label="Troubleshooting navigation">
          <a href="../playbook/" class="nav-pb">Playbook</a>
          <a href="../">← Full Tracker</a>
          <a href="#crashes">Common Fixes</a>
          <a href="#archived-repos">Archived Repos ({len(archived_projs)})</a>
          <a href="#faq">FAQ</a>
        </nav>
      </div>
      <div class="topbar-right">
        <div class="mc-hubs">{sibling_links}</div>
      </div>
    </div>
    <nav class="mobile-nav" aria-label="Quick sections">
      <a href="#crashes">Common Fixes</a>
      <a href="#archived-repos">Archived Repos ({len(archived_projs)})</a>
      <a href="#faq">FAQ</a>
      <a href="../bench/">/bench/</a>
      <a href="../compare/">Compare</a>
      <a href="../">← All</a>
    </nav>
  </header>

  <main class="container main-wrap">
    <section class="hub-hero overall-card" style="margin-top:22px">
      <div class="hub-crumb"><a href="../">MetalWatch VI</a> / Mac Fixes &amp; Archived Repos</div>
      <div class="micro-kicker">APPLE SILICON TROUBLESHOOTING · CLEAN-ROOM FIXES · UPDATED <time datetime="{html.escape(meta['last_updated_utc'])}">{html.escape(meta['last_updated_utc'])}</time></div>
      <h1 class="hub-h1">Apple Silicon Mac Fixes: 16 GB OOM, Stutter, Saves &amp; Archived Repos</h1>
      <p class="rc-summary" style="margin-bottom:16px">Diagnose 16 GB unified memory crashes, Wine <code>audio_client_timer</code> CPU leaks, M1/M2 (Apple7/8) shader/RT mismatches, fake Frame Gen FPS, save switching, and map archived repositories to active clean-room successors.</p>
      <div class="pill-row">
        <span class="pill native">M1–M6 Clean-Room Fixes</span>
        <span class="pill verified">Anti-Frame Gen Verified</span>
        <span class="pill">{len(archived_projs)} Archived Repos Mapped</span>
      </div>
      <div class="hero-pills" style="margin-bottom:0">
        <a class="hero-cta glow" href="../bench/">Analyze Your Log in /bench/ →</a>
        <a class="hero-cta" href="../16gb/">16 GB Survival Guide →</a>
        <a class="hero-cta" href="../compare/">Compare Active Ports →</a>
        <a class="hero-cta" href="../air-mod/">Air Thermal Mod →</a>
      </div>
    </section>

    <section class="section-block" id="crashes">
      <div class="sec-head"><div>
        <div class="micro-kicker">DIAGNOSTICS &amp; VERIFIED WORKAROUNDS</div>
        <h2 class="sec-title">6 Common Apple Silicon Issues &amp; Verified Fixes</h2>
      </div></div>
      <div class="pb-grid">
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">1. 16 GB Mac OOM Crash &amp; Blurry Textures</h3>
            <span class="pb-card-meta">~11.8 GiB UMA Cliff</span>
          </div>
          <p class="pb-card-desc">Wine + D3DMetal world heaps exceed the ~11.8 GiB UMA working set cliff on 16 GB Macs, causing mip-downscale blur or swap stalls. <strong>{html.escape(uma_warn)}</strong> Other options include {html.escape(winmac['name'])} (<code>WINMAC_SET=16gb</code> native Metal memory governor, optional FSR 4 v4.7 <code>#133 isDepthReversed</code> fix, <code>KEPT_MIPS_MB=320</code>) or Pure ARM64 <strong>{html.escape(native_top['name'])}</strong> (~9.4 GiB wired). Read the <a href="../16gb/">16 GB Guide</a>, <a href="../air-mod/">Air Thermal Mod</a>, and <a href="../playbook/guides/mach-vm-uma/">Mach VM &amp; UMA Blueprint</a>.</p>
        </article>
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">2. Wine Stutter &amp; audio_client_timer 74% Kernel CPU Leak</h3>
            <span class="pb-card-meta">~4,500 Threads</span>
          </div>
          <p class="pb-card-desc">Unpatched Wine builds can spawn ~4,500 <code>audio_client_timer</code> threads and burn ~74% kernel CPU. Update to <a href="../#proj-srt54558-macbox-gdk">{html.escape(macbox['name'])}</a> (fixed in <code>#182</code>), set <code>HALVES_COALESCE=1</code> + <code>WINEMSYNC=1</code>, and review the <a href="../playbook/guides/cpu-wall-hle-offloads/">CPU Wall &amp; HLE Offloads Blueprint</a>.</p>
        </article>
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">3. M1 / M2 Black Screen, Shader Stutter &amp; No HW Ray Tracing</h3>
            <span class="pb-card-meta">Apple7/8 vs Apple9–11</span>
          </div>
          <p class="pb-card-desc">Per official <code>MTLGPUFamily</code> limits, <strong>M1 (Apple7)</strong> and <strong>M2 (Apple8)</strong> lack hardware Ray Tracing and Mesh Shaders (added on <strong>M3/M4 Apple9</strong>, <strong>M5 Apple10</strong>, <strong>M6 Apple11</strong>). Keep RT off on M1/M2, restart once after first-run shader compilation (<code>srt54558</code> preserves warm caches across Metal 3 -&gt; Metal 4), and see <a href="../m1/">M1</a>, <a href="../m2/">M2</a>, and <a href="../playbook/guides/shaders-air-agx/">AIR &amp; AGX Shaders</a>.</p>
        </article>
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">4. Fake FPS &amp; Frame Pacing Stalls (Anti-Frame Gen)</h3>
            <span class="pb-card-meta">3-Drawable Stalls</span>
          </div>
          <p class="pb-card-desc">Interpolated Frame Gen inflates counters while hiding real Metal 3-drawable stalls. Drop any runtime log into <a href="../bench/">/bench/ Log Analyzer</a> (100% local, zero upload) to strip fake FPS and check the <a href="../playbook/guides/darwin-io-tdp-runtime/">Darwin I/O &amp; TDP Runtime Blueprint</a>.</p>
        </article>
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">5. Switching Saves &amp; Runners in {html.escape(lch_label)}</h3>
            <span class="pb-card-meta">Prefix Save Picker</span>
          </div>
          <p class="pb-card-desc">Use <a href="#americas-launcher-macos">{html.escape(lch_label)}</a> built-in Save page to detect and switch MacBox GDK and WinMac prefix folders cleanly without losing progress. See <a href="../#mac-launcher">Americas Launcher MacOS setup</a> for runner selection and <code>settings.ini</code> presets.</p>
        </article>
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">6. Low FPS on 24–48 GB+ Macs (Picking the Right Track &amp; Preset)</h3>
            <span class="pb-card-meta">Track &amp; RAM Match</span>
          </div>
          <p class="pb-card-desc">Running a 16 GB or unoptimized preset on a 24–48 GB+ Mac leaves performance on the table, while Series X presets choke 24 GB machines. Compare all active stacks in <a href="../compare/">Compare Ports</a> or match your exact chip + RAM in the <a href="../#mac-checker">Mac Hardware Checker</a>.</p>
        </article>
      </div>
    </section>

    <section class="section-block" id="americas-launcher-macos">
      <div class="sec-head"><div>
        <div class="micro-kicker">MULTI-RUNNER LAUNCHER · SAVES · SHADER CACHE · RUNNER SCOPE</div>
        <h2 class="sec-title">{html.escape(lch_label)}: Setup, Shared Saves &amp; Troubleshooting</h2>
      </div></div>
      <div class="pb-grid">
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">What Americas Launcher MacOS Does</h3>
            <span class="pb-card-meta">Multi-Runner Avalonia</span>
          </div>
          <p class="pb-card-desc"><code>JzM1ckey/AmericasLauncher-MacOS</code> ({html.escape(lch_ver or "latest")}, GPL-3.0) is a clean-room setup helper (zero game files or SDKs) that ranks runners via live MetalWatch VI {html.escape(_mw_version_label(meta))}, verifies self-updates with SHA-256, and manages WinMac (Rosetta 2 or Native ARM64 Wine 12), WinMac 16 GB, MacBox GDK (<code>0xjohnny</code> / <code>srt54558</code>), BareMetalVI (zero-Wine), <code>vodka-macos</code>, <code>larp-macos</code>, and Palmera save detection.</p>
        </article>
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">Shared Saves, Per-Runner Mods &amp; Shader Cache Clear</h3>
            <span class="pb-card-meta">Storage &amp; Saves</span>
          </div>
          <p class="pb-card-desc">Use the 3-tab Save Manager with 10-slot auto-backups to keep one save folder across Rosetta 2 and Native ARM64 Wine installs. Toggle <code>.dll</code>/<code>.asi</code> add-ons isolated per runner in the sidebar Mods page (WinMac &amp; <code>vodka-macos</code>). After upgrading macOS or switching runner builds, open <strong>Storage -&gt; Clear per-runner shader cache</strong> to fix stale pipeline stalls or black textures.</p>
        </article>
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">Americas Launcher vs Standalone vodka-macos</h3>
            <span class="pb-card-meta">Clean Separation</span>
          </div>
          <p class="pb-card-desc"><code>Americas Launcher MacOS</code> is a multi-runner GUI frontend, whereas <code>mathiash98/vodka-macos</code> is an independent upstream Wine + D3DMetal 4.0b4 port. Upstream runner limits (such as <code>vodka-macos #40</code> 16 GB RAM overflow or <code>#53</code>/<code>#54</code>) belong to the runner itself, not the launcher. Compare <a class="mt-src" href="../ports/vodka-macos/#vs-americas-launcher">Standalone vs Managed vodka-macos →</a> or <a class="mt-src" href="../compare/#launchers">Compare Launchers →</a>.</p>
        </article>
      </div>
    </section>

    <section class="section-block" id="archived-repos">
      <div class="sec-head"><div>
        <div class="micro-kicker">REPO CONTINUITY &amp; CLEAN-ROOM MAPPING</div>
        <h2 class="sec-title">Archived / Unavailable Mac Repos ({len(archived_projs)}) &amp; Active Successors</h2>
      </div></div>
      <div class="hw-table-wrap">
        <table class="hw-table">
          <thead>
            <tr>
              <th>Archived Repository</th>
              <th>Track</th>
              <th>Last Recorded State</th>
              <th>Active Clean-Room Successor</th>
            </tr>
          </thead>
          <tbody>{archived_html}</tbody>
        </table>
      </div>
    </section>

    <section class="section-block" id="faq">
      <div class="sec-head"><div>
        <div class="micro-kicker">FREQUENTLY ASKED QUESTIONS</div>
        <h2 class="sec-title">Mac Troubleshooting FAQ</h2>
      </div></div>
      <div class="faq-list">{faq_blocks}</div>
    </section>
  </main>

  <footer class="site-footer">
    <div class="footer-inner">
      <div>{html.escape(meta["disclaimer"])}</div>
      <div class="footer-links">
        <a href="../">Full Tracker (EN)</a>
        <a href="../compare/">Compare</a>
        <a href="../16gb/">16 GB</a>
        <a href="../bench/">/bench/</a>
        <a href="../playbook/">Playbook</a>
        <a href="{gh_url}" target="_blank" rel="noopener noreferrer">GitHub</a>
      </div>
    </div>
  </footer>
  <script>{FILE_LINKS_JS}</script>
</body>
</html>
"""


def build_air_mod_html(meta, projects, mac_tests, ecosystem, site_root, css_ver, img_size, hubs_css_ver=""):
    canonical = f"{site_root}/air-mod/"
    gh_url = f'https://github.com/{meta["repo_slug"]}'
    img_w, img_h = img_size
    analytics_tag = build_analytics_tag(meta)

    active = [p for p in projects if not p.get("archived")]
    by_id = {p["id"]: p for p in active}
    playable_active = sorted(
        [p for p in active if (p.get("scoring") or {}).get("playable")],
        key=lambda x: -float(x["score"]),
    )
    active_fast = sorted((p for p in active if p["track"] == "fast_track"), key=lambda x: -float(x["score"]))
    active_native = sorted((p for p in active if p["track"] == "native"), key=lambda x: -float(x["score"]))
    fast_top = active_fast[0] if active_fast else (playable_active[0] if playable_active else active[0])
    native_top = active_native[0] if active_native else (playable_active[0] if playable_active else active[0])
    winmac = by_id.get("winmac-sahib453") or fast_top
    total_tests = len(mac_tests)
    mt_by_id = {m.get("id"): m for m in (mac_tests or []) if isinstance(m, dict) and m.get("id")}
    mt_121 = mt_by_id.get("mt-121") or {}
    mt_121_ref = str(mt_121.get("build_ref") or "v0.1.7")
    mt_121_fps = f"{float(mt_121['fps_median']):.1f}" if mt_121.get("fps_median") is not None else "15.8"
    mt_224 = mt_by_id.get("mt-224") or {}
    mt_224_fps = f"{float(mt_224['fps_avg']):.1f}" if mt_224.get("fps_avg") is not None else "15.9"

    page_title = "MacBook Air Thermal Pad Mod (M4 & M5) | Temps & Risks"
    page_desc = (
        "Compare reported temperatures on fanless M4 & M5 MacBook Air models. "
        "Exact pad thickness (mm), placement map, cooling gains & battery risks."
    )
    _assert_seo_bounds(page_title, page_desc, "air-mod")
    org_entity = _org_entity(site_root)
    primary_img = _primary_image_obj(site_root, img_size, page_title)
    date_pub = "2026-12-14T09:45:00Z"
    date_mod = max("2026-12-14T13:30:00Z", meta["last_updated_utc"])

    step_items = [
        (
            "01",
            "Shut Down & Unplug",
            "Perform a full macOS Shut Down (not Sleep), unplug power, touch bare metal to discharge static, and place the Air screen-down on a soft microfiber cloth.",
        ),
        (
            "02",
            "Remove the 4 P5 Screws (Keep Order!)",
            "Unscrew all 4 Pentalobe P5 screws and lay them in a square map: the 2 rear hinge-side screws have shorter threads than the 2 front screws.",
        ),
        (
            "03",
            "Pop Clips & Slide Forward",
            "Place the suction cup near the rear/side edge, lift gently with a plastic pick to release the perimeter snap clips, then slide the bottom plate forward toward the trackpad to unhook the 4 rear tabs. Never pry upward at the hinge.",
        ),
        (
            "04",
            "Cut the 1.0 mm Pad Off the Board",
            "Leave Apple's black graphite tape completely untouched. Measure and cut your 1.0 mm Arctic TP-3 sheet (~55x55 mm, or neat smaller rectangles) with scissors BEFORE peeling the clear protective liners, trimming cleanly around the adjacent ribbon cable and keeping clear of rear clips.",
        ),
        (
            "05",
            "Place Gently & Close Flush",
            "Peel both liners, lay the pad lightly onto the black graphite SoC EMI shield (NEVER press hard onto the logic board), slide the bottom cover back into the rear hooks, snap the sides flush, and verify zero gap or bulge along the hinge seam.",
        ),
        (
            "06",
            "Reinstall Screws & Verify Clocks",
            "Refit the 2 short screws at the hinge and 2 long screws at the front without forcing. Boot up, launch your title, and watch sustained clocks/temps with free macmon (brew install macmon) or Stats.",
        ),
    ]

    faq_items = [
        (
            "What thermal pad thickness works on MacBook Air M2, M3, M4, and M5?",
            "Use a soft 1.0 mm non-conductive silicone thermal pad such as Arctic TP-3 (55 Shore 00) across M2, M3, M4 (A3240/A3241), and M5 (A3449/A3448) flat-slab MacBook Air models (16 GB, 24 GB, and 32 GB share the same package clearance). Avoid stiff 1.5-2.0 mm pads that bow the 4-screw bottom plate, and note that 0.25 mm PTM7950 alone cannot bridge the 1.0-1.5 mm air gap. Only the older 2020 M1 wedge (A2337) uses a stepped 1.5 mm + 3.0 mm stack.",
            "Use a soft <strong>1.0 mm non-conductive silicone thermal pad</strong> such as <strong>Arctic TP-3</strong> (55 Shore 00) across M2, M3, M4 (A3240/A3241), and M5 (A3449/A3448) flat-slab MacBook Air models (16 GB, 24 GB, and 32 GB share the same package clearance). Avoid stiff 1.5-2.0 mm pads that bow the 4-screw bottom plate, and note that 0.25 mm PTM7950 alone cannot bridge the 1.0-1.5 mm air gap. Only the older 2020 M1 wedge (A2337) uses a stepped 1.5 mm + 3.0 mm stack.",
        ),
        (
            "Are there differences between MacBook Air M4 and M5 for the thermal pad mod?",
            f"Both M4 (A3240/A3241) and M5 (A3449/A3448) use the same 4-screw P5 cover, rear slide hooks, and black graphite SoC EMI shield target for a 1.0 mm soft pad. Under sustained GPU load, third-party community runs logged M5 13-inch rising from ~7 W to ~12 W early sustained (+21.7% Cinebench 2026) and M5 15-inch +15.1% at 10 min (+6.2% at 30 min passive). Separately, MetalWatch-audited fanless M5 Air 16 GB logs record {mt_121_fps} med FPS over 330 s (mt-121, WinMac {mt_121_ref}) and {mt_224_fps} avg no-RT / 15.5 avg HW RT over 19 min (mt-224, reaching macOS thermal pressure level 2 in 72-134 s).",
            f'Both M4 (A3240/A3241) and M5 (A3449/A3448) use the same 4-screw P5 cover, rear slide hooks, and black graphite SoC EMI shield target for a 1.0 mm soft pad. Under sustained GPU load, third-party community runs logged M5 13-inch rising from ~7 W to ~12 W early sustained (+21.7% Cinebench 2026) and M5 15-inch +15.1% at 10 min (+6.2% at 30 min passive). Separately, MetalWatch-audited fanless M5 Air 16 GB logs record <strong>{html.escape(mt_121_fps)} med FPS</strong> over 330 s (<code>mt-121</code>, WinMac {html.escape(mt_121_ref)}) and <strong>{html.escape(mt_224_fps)} avg no-RT / 15.5 avg HW RT</strong> over 19 min (<code>mt-224</code>, reaching macOS thermal pressure level 2 in 72-134 s).',
        ),
        (
            "Is the thermal pad mod safe for bottom-case heat, battery temperatures, and warranty?",
            "Under heavy sustained gaming load, the aluminum bottom lid acts as a passive heatsink and can reach ~46-55 C, so run heavy sessions on a hard desk rather than bare skin. Third-party 6-sensor M5 telemetry (johnfintech) logged +1.7 C peak battery delta after 30 min of fanless synthetic max load versus stock, dropping to 39.1 C (-1.8 C below stock) with light desk airflow. Enable macOS 80% Charge Limit so charging heat does not stack with GPU heat. The silicone pad is removable without glue, though it can leave a faint oil sheen; wipe bare aluminum clean and review your AppleCare+ / regional service terms before opening the chassis.",
            "Under heavy sustained gaming load, the aluminum bottom lid acts as a passive heatsink and can reach <strong>~46-55 C</strong>, so run heavy sessions on a hard desk rather than bare skin. Third-party 6-sensor M5 telemetry (johnfintech) logged +1.7 C peak battery delta after 30 min of fanless synthetic max load versus stock, dropping to 39.1 C (-1.8 C below stock) with light desk airflow. Enable macOS <strong>80% Charge Limit</strong> so charging heat does not stack with GPU heat. The silicone pad is removable without glue, though it can leave a faint oil sheen; wipe bare aluminum clean and review your AppleCare+ / regional service terms before opening the chassis.",
        ),
        (
            "Should I choose an internal 1.0 mm thermal pad, an external cooling pad, or both?",
            "An internal 1.0 mm thermal pad bridges the stagnant internal air gap so heat actually reaches the bottom cover, staying completely silent and portable, though passive aluminum saturates over 30-minute runs. An external cooling pad requires zero disassembly and lowers surface temps, but cannot bypass the internal air gap on a stock Air. Combining a 1.0 mm internal pad with an external cooling pad or quiet open desk fan unlocks 19-22.5 W sustained power (+32% on M5 15-inch) while lowering battery temperature below stock.",
            "An <strong>internal 1.0 mm thermal pad</strong> bridges the stagnant internal air gap so heat actually reaches the bottom cover, staying completely silent and portable, though passive aluminum saturates over 30-minute runs. An <strong>external cooling pad</strong> requires zero disassembly and lowers surface temps, but cannot bypass the internal air gap on a stock Air. Combining both unlocks <strong>19-22.5 W sustained power</strong> (+32% on M5 15-inch) while keeping battery temperature below stock.",
        ),
    ]

    jsonld = json.dumps(
        {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": ["WebPage", "TechArticle"],
                    "@id": f"{canonical}#webpage",
                    "url": canonical,
                    "name": page_title,
                    "headline": page_title,
                    "description": page_desc,
                    "inLanguage": "en",
                    "primaryImageOfPage": primary_img,
                    "image": primary_img,
                    "thumbnailUrl": f"{site_root}/assets/miami-night.jpg",
                    "datePublished": date_pub,
                    "dateModified": date_mod,
                    "author": org_entity,
                    "publisher": org_entity,
                    "isPartOf": {"@id": f"{site_root}/#website"},
                },
                {
                    "@type": "BreadcrumbList",
                    "itemListElement": [
                        {"@type": "ListItem", "position": 1, "name": "MetalWatch VI", "item": f"{site_root}/"},
                        {"@type": "ListItem", "position": 2, "name": "MacBook Air Thermal Pad Mod", "item": canonical},
                    ],
                },
                {
                    "@type": "FAQPage",
                    "mainEntity": [
                        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a_txt}}
                        for q, a_txt, _a_html in faq_items
                    ],
                },
            ],
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    scoped_css = """
  <style>
    .am-kpi-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin:18px 0}
    .am-kpi-card{background:var(--card-2);border:1px solid var(--border);border-radius:14px;padding:16px 18px}
    .am-kpi-num{font-family:var(--font-mono);font-size:clamp(1.35rem,2.4vw,1.9rem);font-weight:800;line-height:1.1;background-image:var(--grad);-webkit-background-clip:text;background-clip:text;-webkit-text-fill-color:transparent;color:transparent;margin-bottom:6px}
    .am-kpi-lbl{font-weight:700;font-size:.95rem;color:var(--text);margin-bottom:4px}
    .am-kpi-sub{font-size:.82rem;line-height:1.45;color:var(--text-2)}
    .am-callout{margin:16px 0 6px;padding:16px 18px;border-radius:14px;border:1px solid rgba(139,92,246,.38);background:linear-gradient(135deg,rgba(139,92,246,.12),rgba(236,72,153,.08))}
    .am-callout-title{font-weight:800;font-size:.96rem;color:var(--text);margin-bottom:6px}
    .am-callout p{margin:0;font-size:.88rem;line-height:1.55;color:var(--text-2)}
    .am-quickbuy{margin:14px 0 16px;padding:14px 18px;border-radius:14px;border:1px solid rgba(16,185,129,.42);background:linear-gradient(135deg,rgba(16,185,129,.12),rgba(59,130,246,.08))}
    .am-quickbuy-title{font-weight:800;font-size:.94rem;color:var(--text);margin-bottom:5px}
    .am-quickbuy p{margin:0;font-size:.87rem;line-height:1.55;color:var(--text-2)}
    .am-svg-stack{display:grid;grid-template-columns:1fr;gap:18px}
    .am-svg-card{background:#0b0f17;border:1px solid rgba(255,255,255,.12);border-radius:16px;overflow:hidden;box-shadow:0 12px 30px rgba(0,0,0,.22)}
    [data-theme="light"] .am-svg-card{border-color:rgba(15,23,42,.18);box-shadow:0 10px 26px rgba(15,23,42,.1)}
    .am-svg-head{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:12px 16px;border-bottom:1px solid rgba(255,255,255,.08);background:#111726}
    .am-svg-title{font-weight:700;font-size:.92rem;color:#f3f4f6}
    .am-svg-tag{font-family:var(--font-mono);font-size:.72rem;font-weight:600;padding:3px 9px;border-radius:999px;background:rgba(139,92,246,.2);color:#c4b5fd;border:1px solid rgba(139,92,246,.35);white-space:nowrap}
    .am-svg-wrap{padding:12px 14px}
    .am-svg-wrap svg{width:100%;height:auto;display:block}
    .am-svg-foot{padding:9px 16px 12px;font-size:.78rem;color:#9ca3af;border-top:1px solid rgba(255,255,255,.06);background:#0d121d}
    .am-note{font-size:.88rem;line-height:1.55;color:var(--text-2);background:var(--card-2);border:1px solid var(--border);border-radius:12px;padding:12px 15px;margin:0 0 16px}
    .am-tabs{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:14px}
    .am-tab{cursor:pointer;font-family:inherit;font-size:.86rem;font-weight:700;padding:9px 15px;border-radius:999px;border:1px solid var(--border-strong);background:var(--card-2);color:var(--text-2);transition:all .15s ease}
    .am-tab:hover{border-color:var(--purple);color:var(--text)}
    .am-tab.active{background:var(--grad);color:#fff;border-color:transparent}
    .am-panel{background:var(--card);border:1px solid var(--border);border-radius:16px;padding:18px}
    .am-panel[hidden]{display:none}
    .am-spec-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin-top:10px}
    .am-spec-item{background:var(--card-2);border:1px solid var(--border);border-radius:12px;padding:12px 14px}
    .am-spec-k{font-family:var(--font-mono);font-size:.73rem;text-transform:uppercase;letter-spacing:.05em;color:var(--text-3);margin-bottom:4px}
    .am-spec-v{font-size:.88rem;line-height:1.5;color:var(--text)}
    .am-guide-links{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}
    .am-guide-links a{font-size:.8rem;font-weight:600;padding:5px 11px;border-radius:999px;border:1px solid var(--border-strong);background:var(--bg-2);color:var(--text);text-decoration:none}
    .am-guide-links a:hover{border-color:var(--purple)}
    .am-shop-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin-top:16px}
    .am-shop-card{background:var(--card);border:1px solid var(--border);border-radius:16px;padding:18px}
    .am-shop-card h3{margin:0 0 10px;font-size:1rem;color:var(--text)}
    .am-shop-card ul{margin:0;padding-left:18px;font-size:.88rem;line-height:1.6;color:var(--text-2)}
    .am-shop-card li+li{margin-top:6px}
    .am-steps{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin-top:16px}
    .am-step{background:var(--card);border:1px solid var(--border);border-radius:16px;padding:16px 18px}
    .am-step-head{display:flex;align-items:center;gap:10px;margin-bottom:8px}
    .am-step-num{font-family:var(--font-mono);font-size:.78rem;font-weight:800;padding:4px 9px;border-radius:8px;background:rgba(139,92,246,.16);color:var(--purple);border:1px solid rgba(139,92,246,.35)}
    .am-step h3{margin:0;font-size:.96rem;color:var(--text)}
    .am-step p{margin:0;font-size:.86rem;line-height:1.55;color:var(--text-2)}
    .am-tricks-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
    .am-trick{background:var(--card);border:1px solid var(--border);border-radius:16px;padding:16px 18px}
    .am-trick h3{margin:0 0 8px;font-size:.96rem;color:var(--text)}
    .am-trick p{margin:0;font-size:.86rem;line-height:1.55;color:var(--text-2)}
    .am-safety-box{background:var(--card-2);border:1px solid var(--border);border-radius:16px;padding:16px 18px;margin-bottom:12px}
    .am-safety-list{margin:0;padding-left:18px;font-size:.87rem;line-height:1.6;color:var(--text-2)}
    .am-safety-list li+li{margin-top:6px}
    @media (max-width:760px){
      .am-kpi-grid,.am-spec-grid,.am-shop-grid,.am-steps,.am-tricks-grid{grid-template-columns:1fr}
      .am-svg-head{flex-direction:column;align-items:flex-start}
    }
  </style>"""

    svg_1 = """<svg viewBox="0 0 880 260" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Stock insulating air gap vs 1.0 mm thermal pad bridge cross-section">
  <rect width="880" height="260" rx="10" fill="#0b0f17"/>
  <rect x="16" y="16" width="414" height="228" rx="10" fill="#111827" stroke="#ef4444" stroke-opacity="0.45"/>
  <text x="32" y="40" fill="#fca5a5" font-family="JetBrains Mono,monospace" font-size="12" font-weight="700">STOCK MACBOOK AIR M4 / M5 - HEAT TRAPPED</text>
  <rect x="36" y="54" width="374" height="26" rx="4" fill="#1f2937" stroke="#374151"/>
  <text x="223" y="71" text-anchor="middle" fill="#d1d5db" font-family="Inter,sans-serif" font-size="11" font-weight="600">Keyboard Deck &amp; Upper Chassis</text>
  <rect x="90" y="86" width="266" height="32" rx="5" fill="#7f1d1d" stroke="#ef4444"/>
  <text x="223" y="106" text-anchor="middle" fill="#fecaca" font-family="JetBrains Mono,monospace" font-size="11" font-weight="700">Apple M4 / M5 SoC Die (105 C Hotspot)</text>
  <rect x="76" y="122" width="294" height="16" rx="3" fill="#18181b" stroke="#52525b"/>
  <text x="223" y="134" text-anchor="middle" fill="#a1a1aa" font-family="Inter,sans-serif" font-size="10">EMI Shield + Black Graphite Tape</text>
  <rect x="52" y="143" width="342" height="26" rx="4" fill="#2a1215" stroke="#ef4444" stroke-dasharray="5 4"/>
  <text x="223" y="160" text-anchor="middle" fill="#fca5a5" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">1.0-1.5 mm STAGNANT AIR GAP (~0.026 W/mK Insulator)</text>
  <rect x="36" y="175" width="374" height="26" rx="4" fill="#1e293b" stroke="#475569"/>
  <text x="223" y="192" text-anchor="middle" fill="#94a3b8" font-family="Inter,sans-serif" font-size="11" font-weight="600">Cold Aluminum Bottom Lid (Unused Heatsink)</text>
  <rect x="36" y="209" width="374" height="24" rx="12" fill="#450a0a" stroke="#ef4444" stroke-opacity="0.6"/>
  <text x="223" y="225" text-anchor="middle" fill="#fca5a5" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">Throttles down to ~8-9 W sustained</text>

  <rect x="450" y="16" width="414" height="228" rx="10" fill="#111827" stroke="#10b981" stroke-opacity="0.55"/>
  <text x="466" y="40" fill="#6ee7b7" font-family="JetBrains Mono,monospace" font-size="12" font-weight="700">1.0 MM ARCTIC TP-3 MOD - CHASSIS HEATSINK</text>
  <rect x="470" y="54" width="374" height="26" rx="4" fill="#1f2937" stroke="#374151"/>
  <text x="657" y="71" text-anchor="middle" fill="#d1d5db" font-family="Inter,sans-serif" font-size="11" font-weight="600">Keyboard Deck &amp; Upper Chassis</text>
  <rect x="524" y="86" width="266" height="32" rx="5" fill="#1e3a8a" stroke="#60a5fa"/>
  <text x="657" y="106" text-anchor="middle" fill="#dbeafe" font-family="JetBrains Mono,monospace" font-size="11" font-weight="700">Apple M4 / M5 SoC Die (Heat Conducted Out)</text>
  <rect x="510" y="122" width="294" height="16" rx="3" fill="#18181b" stroke="#52525b"/>
  <text x="657" y="134" text-anchor="middle" fill="#d4d4d8" font-family="Inter,sans-serif" font-size="10">EMI Shield + Black Graphite (Untouched)</text>
  <rect x="510" y="142" width="294" height="28" rx="4" fill="#065f46" stroke="#34d399" stroke-width="1.5"/>
  <text x="657" y="160" text-anchor="middle" fill="#ecfdf5" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">1.0 mm Soft Arctic TP-3 Bridge (Non-Conductive)</text>
  <rect x="470" y="175" width="374" height="26" rx="4" fill="#0f766e" fill-opacity="0.35" stroke="#2dd4bf"/>
  <text x="657" y="192" text-anchor="middle" fill="#99f6e4" font-family="Inter,sans-serif" font-size="11" font-weight="600">Full Aluminum Bottom Lid (Active Passive Heatsink)</text>
  <rect x="470" y="209" width="374" height="24" rx="12" fill="#064e3b" stroke="#10b981" stroke-opacity="0.7"/>
  <text x="657" y="225" text-anchor="middle" fill="#6ee7b7" font-family="JetBrains Mono,monospace" font-size="10.2" font-weight="700">3x slower to 108 C | +15% to +21.7% pad | +32% airflow</text>
</svg>"""

    svg_2 = """<svg viewBox="0 0 880 390" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Measured Apple Silicon MacBook Air thermal pad performance gains">
  <defs>
    <linearGradient id="amG1" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stop-color="#8b5cf6"/><stop offset="100%" stop-color="#ec4899"/></linearGradient>
    <linearGradient id="amG2" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stop-color="#ec4899"/><stop offset="100%" stop-color="#fb923c"/></linearGradient>
    <linearGradient id="amG3" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stop-color="#10b981"/><stop offset="100%" stop-color="#34d399"/></linearGradient>
    <linearGradient id="amG4" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stop-color="#3b82f6"/><stop offset="100%" stop-color="#10b981"/></linearGradient>
  </defs>
  <rect width="880" height="390" rx="10" fill="#0b0f17"/>
  <line x1="315" y1="26" x2="315" y2="366" stroke="#1f2937" stroke-width="1"/>
  <line x1="402" y1="26" x2="402" y2="366" stroke="#1f2937" stroke-dasharray="4 4" stroke-width="1"/>
  <line x1="488" y1="26" x2="488" y2="366" stroke="#1f2937" stroke-dasharray="4 4" stroke-width="1"/>
  <line x1="575" y1="26" x2="575" y2="366" stroke="#1f2937" stroke-dasharray="4 4" stroke-width="1"/>
  <text x="315" y="18" fill="#6b7280" font-family="JetBrains Mono,monospace" font-size="10">0%</text>
  <text x="392" y="18" fill="#6b7280" font-family="JetBrains Mono,monospace" font-size="10">+25%</text>
  <text x="478" y="18" fill="#6b7280" font-family="JetBrains Mono,monospace" font-size="10">+50%</text>
  <text x="565" y="18" fill="#6b7280" font-family="JetBrains Mono,monospace" font-size="10">+75%</text>

  <text x="16" y="52" fill="#e5e7eb" font-family="Inter,sans-serif" font-size="11.5" font-weight="600">M5 13-in Early Power (Pad Only)</text>
  <rect x="315" y="37" width="246" height="22" rx="4" fill="url(#amG1)"/>
  <text x="571" y="52" fill="#f9a8d4" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">~7 -&gt; ~12 W (+71% Watts)</text>

  <text x="16" y="95" fill="#e5e7eb" font-family="Inter,sans-serif" font-size="11.5" font-weight="600">M5 Air Sustained CPU (Pad + Cooler)</text>
  <rect x="315" y="80" width="228" height="22" rx="4" fill="url(#amG4)"/>
  <text x="553" y="95" fill="#6ee7b7" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">13.55 -&gt; 22.46 W (+65.8% W, -32.6 C GPU)</text>

  <text x="16" y="138" fill="#e5e7eb" font-family="Inter,sans-serif" font-size="11.5" font-weight="600">M3 Air 20m 3DMark (Pad + Contact)</text>
  <rect x="315" y="123" width="126" height="22" rx="4" fill="url(#amG2)"/>
  <text x="451" y="138" fill="#fdba74" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">5,916 -&gt; 8,062 (+36.3% GPU)</text>

  <text x="16" y="181" fill="#e5e7eb" font-family="Inter,sans-serif" font-size="11.5" font-weight="600">M2 Air Lightroom 50x48MP (Pad Only)</text>
  <rect x="315" y="166" width="117" height="22" rx="4" fill="url(#amG3)"/>
  <text x="442" y="181" fill="#6ee7b7" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">2m55s -&gt; 1m56s (33.7% Faster, Beats MBP)</text>

  <text x="16" y="224" fill="#e5e7eb" font-family="Inter,sans-serif" font-size="11.5" font-weight="600">M5 15-in 30m CB R23 (TP-3 + Fan)</text>
  <rect x="315" y="209" width="111" height="22" rx="4" fill="#3b82f6"/>
  <text x="436" y="224" fill="#93c5fd" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">10,955 -&gt; 14,458 (+32.0% Sustained)</text>

  <text x="16" y="267" fill="#e5e7eb" font-family="Inter,sans-serif" font-size="11.5" font-weight="600">M1 60m Gaming SoC Drop (Pad Only)</text>
  <rect x="315" y="252" width="104" height="22" rx="4" fill="#06b6d4"/>
  <text x="429" y="267" fill="#67e8f9" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">99 -&gt; 70-75 C (-24 to -29 C, 99.8% stab.)</text>

  <text x="16" y="310" fill="#e5e7eb" font-family="Inter,sans-serif" font-size="11.5" font-weight="600">M2 / M5 13-in Cinebench (Pad Only)</text>
  <rect x="315" y="295" width="78" height="22" rx="4" fill="#8b5cf6"/>
  <text x="403" y="310" fill="#c4b5fd" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">+21.7% M5 / +22.4% M2 Score</text>

  <text x="16" y="353" fill="#e5e7eb" font-family="Inter,sans-serif" font-size="11.5" font-weight="600">M4 16 GB Cyberpunk &amp; M3 CrossOver</text>
  <rect x="315" y="338" width="73" height="22" rx="4" fill="#f59e0b"/>
  <text x="398" y="353" fill="#fde68a" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">30s -&gt; 45-50 FPS (M4) / 30-40 -&gt; 60 FPS (M3)</text>
</svg>"""

    svg_3 = """<svg viewBox="0 0 880 270" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Sustained package power envelope and MetalWatch-VI 16 GB FPS comparison">
  <rect width="880" height="270" rx="10" fill="#0b0f17"/>
  <rect x="16" y="16" width="424" height="238" rx="10" fill="#111827" stroke="#374151"/>
  <text x="28" y="42" fill="#f3f4f6" font-family="Inter,sans-serif" font-size="13" font-weight="700">Sustained Package Power Ceiling (Watts)</text>

  <text x="28" y="76" fill="#d1d5db" font-family="Inter,sans-serif" font-size="11">Stock Air M4/M5 Passive</text>
  <rect x="186" y="62" width="47" height="20" rx="4" fill="#ef4444"/>
  <text x="241" y="76" fill="#fca5a5" font-family="JetBrains Mono,monospace" font-size="11" font-weight="700">8-9 W</text>

  <text x="28" y="122" fill="#d1d5db" font-family="Inter,sans-serif" font-size="11">Pad-Only Mod (Burst/Mid)</text>
  <rect x="186" y="108" width="73" height="20" rx="4" fill="#8b5cf6"/>
  <text x="267" y="122" fill="#c4b5fd" font-family="JetBrains Mono,monospace" font-size="11" font-weight="700">12-14 W</text>

  <text x="28" y="168" fill="#d1d5db" font-family="Inter,sans-serif" font-size="11">Pad + Light Base / Airflow</text>
  <rect x="186" y="154" width="117" height="20" rx="4" fill="#10b981"/>
  <text x="311" y="168" fill="#6ee7b7" font-family="JetBrains Mono,monospace" font-size="11" font-weight="700">19-22.5 W ($15 USB base)</text>

  <text x="28" y="214" fill="#9ca3af" font-family="Inter,sans-serif" font-size="11">MacBook Pro M4/M5 (Ref)</text>
  <rect x="186" y="200" width="156" height="20" rx="4" fill="#4b5563"/>
  <text x="350" y="214" fill="#d1d5db" font-family="JetBrains Mono,monospace" font-size="11" font-weight="700">29-30 W</text>

  <rect x="456" y="16" width="408" height="238" rx="10" fill="#111827" stroke="#8b5cf6" stroke-opacity="0.45"/>
  <text x="472" y="42" fill="#f3f4f6" font-family="Inter,sans-serif" font-size="13" font-weight="700">MetalWatch-VI Audited 16 GB Proof (Real FPS)</text>

  <text x="472" y="74" fill="#fca5a5" font-family="Inter,sans-serif" font-size="11" font-weight="600">Air M5 16 GB (Self-rep. #23, earlier)</text>
  <rect x="472" y="82" width="100" height="20" rx="5" fill="#7f1d1d" stroke="#ef4444"/>
  <text x="582" y="96" fill="#fecaca" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">~8-10 FPS (~100 ms)</text>

  <text x="472" y="128" fill="#93c5fd" font-family="Inter,sans-serif" font-size="11" font-weight="600">Air M5 16 GB (Verified #201, {html.escape(mt_121_ref)})</text>
  <rect x="472" y="136" width="166" height="20" rx="5" fill="#1e3a8a" stroke="#3b82f6"/>
  <text x="648" y="150" fill="#bfdbfe" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">{html.escape(mt_121_fps)} med (14-20, 0 leaks)</text>

  <text x="472" y="182" fill="#6ee7b7" font-family="Inter,sans-serif" font-size="11" font-weight="600">Mac mini M4 10c 16 GB (Verified #42)</text>
  <rect x="472" y="190" width="200" height="20" rx="5" fill="#065f46" stroke="#10b981"/>
  <text x="682" y="204" fill="#a7f3d0" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">15.8-19.0 FPS (0 err)</text>

  <text x="472" y="232" fill="#9ca3af" font-family="Inter,sans-serif" font-size="10">Newer WinMac builds narrowed the short-run gap, while</text>
  <text x="472" y="246" fill="#9ca3af" font-family="Inter,sans-serif" font-size="10">passive cooling still caps long sustained wattage.</text>
</svg>"""

    svg_4 = """<svg viewBox="0 0 880 290" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Thermal pad thermal resistance comparison chart">
  <defs>
    <linearGradient id="amTP3" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stop-color="#3b82f6"/><stop offset="100%" stop-color="#38bdf8"/></linearGradient>
  </defs>
  <rect width="880" height="290" rx="10" fill="#0b0f17"/>
  <line x1="290" y1="24" x2="290" y2="246" stroke="#1f2937" stroke-width="1"/>
  <line x1="393" y1="24" x2="393" y2="246" stroke="#1f2937" stroke-dasharray="4 4" stroke-width="1"/>
  <line x1="496" y1="24" x2="496" y2="246" stroke="#1f2937" stroke-dasharray="4 4" stroke-width="1"/>
  <line x1="599" y1="24" x2="599" y2="246" stroke="#1f2937" stroke-dasharray="4 4" stroke-width="1"/>
  <text x="290" y="17" fill="#6b7280" font-family="JetBrains Mono,monospace" font-size="9.5">0.00</text>
  <text x="383" y="17" fill="#6b7280" font-family="JetBrains Mono,monospace" font-size="9.5">0.10</text>
  <text x="486" y="17" fill="#6b7280" font-family="JetBrains Mono,monospace" font-size="9.5">0.20</text>
  <text x="589" y="17" fill="#6b7280" font-family="JetBrains Mono,monospace" font-size="9.5">0.30 °C/W</text>

  <text x="16" y="50" fill="#e0f2fe" font-family="Inter,sans-serif" font-size="11.5" font-weight="700">ARCTIC TP-3 (1.0 mm · 55 Shore 00)</text>
  <rect x="290" y="35" width="158" height="22" rx="4" fill="url(#amTP3)"/>
  <text x="458" y="50" fill="#38bdf8" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">0.154 °C/W  #1 PICK (~$10-$12)</text>

  <text x="16" y="88" fill="#d1d5db" font-family="Inter,sans-serif" font-size="11.5" font-weight="600">Gelid GP-Extreme (12 W/mK)</text>
  <rect x="290" y="73" width="168" height="22" rx="4" fill="#4b5563"/>
  <text x="468" y="88" fill="#d1d5db" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="600">0.163 °C/W  (Backup)</text>

  <text x="16" y="126" fill="#d1d5db" font-family="Inter,sans-serif" font-size="11.5" font-weight="600">Thermalright Odyssey (12.8 W/mK)</text>
  <rect x="290" y="111" width="183" height="22" rx="4" fill="#4b5563"/>
  <text x="483" y="126" fill="#d1d5db" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="600">0.178 °C/W  (Firmer)</text>

  <text x="16" y="164" fill="#9ca3af" font-family="Inter,sans-serif" font-size="11.5" font-weight="600">Cooler Master Pad (13.3 W/mK)</text>
  <rect x="290" y="149" width="187" height="22" rx="4" fill="#3f3f46"/>
  <text x="487" y="164" fill="#9ca3af" font-family="JetBrains Mono,monospace" font-size="10.5">0.182 °C/W</text>

  <text x="16" y="202" fill="#9ca3af" font-family="Inter,sans-serif" font-size="11.5" font-weight="600">ARCTIC TP-2 (Older Gen)</text>
  <rect x="290" y="187" width="287" height="22" rx="4" fill="#374151"/>
  <text x="587" y="202" fill="#9ca3af" font-family="JetBrains Mono,monospace" font-size="10.5">0.279 °C/W</text>

  <text x="16" y="240" fill="#fca5a5" font-family="Inter,sans-serif" font-size="11.5" font-weight="600">Thermal Grizzly Minus Pad 8 (8 W/mK)</text>
  <rect x="290" y="225" width="329" height="22" rx="4" fill="#7f1d1d" stroke="#ef4444" stroke-opacity="0.7"/>
  <text x="629" y="240" fill="#fca5a5" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">0.320 °C/W  (2x worse &amp; pricier)</text>

  <text x="864" y="274" text-anchor="end" fill="#38bdf8" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="700">&lt;&lt;&lt; Lower = Better Heat Transfer</text>
</svg>"""

    svg_5 = """<svg viewBox="0 0 880 340" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Top-down placement map for 1.0 mm thermal pad on MacBook Air M4 and M5">
  <rect width="880" height="340" rx="10" fill="#0b0f17"/>
  <rect x="90" y="28" width="520" height="284" rx="22" fill="#161b26" stroke="#4b5563" stroke-width="2"/>
  <rect x="140" y="34" width="420" height="14" rx="4" fill="#3b1d22" stroke="#ef4444" stroke-dasharray="4 3"/>
  <text x="350" y="45" text-anchor="middle" fill="#fca5a5" font-family="JetBrains Mono,monospace" font-size="9.5" font-weight="700">REAR HINGE RAIL: 4 SLIDE HOOKS (LEAVE ~5 mm CLEAR)</text>

  <circle cx="114" cy="48" r="7" fill="#f59e0b"/>
  <circle cx="586" cy="48" r="7" fill="#f59e0b"/>
  <circle cx="114" cy="292" r="7" fill="#60a5fa"/>
  <circle cx="586" cy="292" r="7" fill="#60a5fa"/>

  <rect x="118" y="60" width="464" height="86" rx="8" fill="#1e293b" stroke="#475569"/>
  <text x="132" y="78" fill="#94a3b8" font-family="JetBrains Mono,monospace" font-size="10" font-weight="700">LOGIC BOARD (UPPER STRIP)</text>

  <rect x="255" y="72" width="128" height="64" rx="6" fill="#065f46" stroke="#34d399" stroke-width="2"/>
  <text x="319" y="96" text-anchor="middle" fill="#ecfdf5" font-family="JetBrains Mono,monospace" font-size="10.5" font-weight="800">PUT 1.0 mm PAD</text>
  <text x="319" y="111" text-anchor="middle" fill="#a7f3d0" font-family="Inter,sans-serif" font-size="9.5">Black SoC EMI Shield</text>
  <text x="319" y="125" text-anchor="middle" fill="#6ee7b7" font-family="JetBrains Mono,monospace" font-size="9">(~55x55 mm)</text>

  <rect x="392" y="66" width="22" height="80" rx="3" fill="#7f1d1d" stroke="#ef4444" stroke-width="1.5"/>
  <text x="403" y="109" text-anchor="middle" fill="#fecaca" font-family="JetBrains Mono,monospace" font-size="8" font-weight="700" transform="rotate(-90 403 109)">FLEX RIBBON</text>

  <rect x="118" y="160" width="464" height="132" rx="10" fill="#2a1519" stroke="#ef4444" stroke-opacity="0.7" stroke-dasharray="6 4"/>
  <text x="350" y="218" text-anchor="middle" fill="#fca5a5" font-family="JetBrains Mono,monospace" font-size="12" font-weight="800">NO PAD ZONE: BATTERY CELLS</text>
  <text x="350" y="238" text-anchor="middle" fill="#fda4af" font-family="Inter,sans-serif" font-size="11">Keep thermal bridge strictly on the black SoC shield</text>
  <text x="350" y="303" text-anchor="middle" fill="#93c5fd" font-family="JetBrains Mono,monospace" font-size="10" font-weight="700">FRONT TRACKPAD EDGE (SLIDE PLATE THIS WAY TO OPEN)</text>

  <rect x="630" y="34" width="234" height="272" rx="10" fill="#111827" stroke="#374151"/>
  <text x="646" y="58" fill="#f3f4f6" font-family="Inter,sans-serif" font-size="12" font-weight="700">Screw &amp; Zone Legend</text>
  <circle cx="654" cy="82" r="6" fill="#f59e0b"/>
  <text x="668" y="86" fill="#fde68a" font-family="Inter,sans-serif" font-size="10.5">2x SHORT P5 Screws (Hinge)</text>
  <circle cx="654" cy="108" r="6" fill="#60a5fa"/>
  <text x="668" y="112" fill="#bfdbfe" font-family="Inter,sans-serif" font-size="10.5">2x LONG P5 Screws (Front)</text>
  <rect x="646" y="132" width="16" height="12" rx="2" fill="#065f46" stroke="#34d399"/>
  <text x="668" y="142" fill="#6ee7b7" font-family="Inter,sans-serif" font-size="10.5" font-weight="700">1.0 mm Pad Target (~55x55)</text>
  <text x="668" y="157" fill="#9ca3af" font-family="Inter,sans-serif" font-size="9.5">Leave factory graphite intact</text>
  <rect x="646" y="176" width="16" height="12" rx="2" fill="#7f1d1d" stroke="#ef4444"/>
  <text x="668" y="186" fill="#fca5a5" font-family="Inter,sans-serif" font-size="10.5" font-weight="700">NO PAD: Flex Ribbon</text>
  <text x="668" y="201" fill="#9ca3af" font-family="Inter,sans-serif" font-size="9.5">Trim pad flush beside cable</text>
  <rect x="646" y="220" width="16" height="12" rx="2" fill="#2a1519" stroke="#ef4444" stroke-dasharray="3 2"/>
  <text x="668" y="230" fill="#fca5a5" font-family="Inter,sans-serif" font-size="10.5" font-weight="700">NO PAD: Battery &amp; Clips</text>
  <text x="668" y="245" fill="#9ca3af" font-family="Inter,sans-serif" font-size="9.5">Keep 5 mm clear of rear hooks</text>
  <text x="646" y="286" fill="#d1d5db" font-family="JetBrains Mono,monospace" font-size="9.5">M4 (A3240/A3241) &amp; M5 (A3449/A3448)</text>
</svg>"""

    inline_js = """<script>
(function(){
  var tabs = document.querySelectorAll('.am-tab');
  var panels = document.querySelectorAll('.am-panel');
  tabs.forEach(function(tab){
    tab.addEventListener('click', function(){
      var target = tab.getAttribute('data-target');
      tabs.forEach(function(t){
        var active = t === tab;
        t.classList.toggle('active', active);
        t.setAttribute('aria-selected', active ? 'true' : 'false');
      });
      panels.forEach(function(p){
        if (p.id === target) {
          p.removeAttribute('hidden');
        } else {
          p.setAttribute('hidden', 'hidden');
        }
      });
    });
  });
})();
""" + FILE_LINKS_JS + """
</script>"""

    steps_html = "".join(
        f'<article class="am-step"><div class="am-step-head"><span class="am-step-num">{num}</span>'
        f'<h3>{html.escape(st_title)}</h3></div><p>{html.escape(st_desc)}</p></article>'
        for num, st_title, st_desc in step_items
    )

    faq_blocks = "".join(
        f'<details class="faq-item"><summary class="faq-summary"><h3 class="faq-q">{html.escape(q)}</h3><span class="faq-chev" aria-hidden="true">+</span></summary>'
        f'<div class="faq-a"><p>{a_html}</p></div></details>'
        for q, _a_txt, a_html in faq_items
    )

    sibling_links = (
        '<a class="mc-hub-pill" href="../compare/">Compare</a>'
        '<a class="mc-hub-pill" href="../16gb/">16 GB</a>'
        '<a class="mc-hub-pill active" href="./">Air Mod</a>'
        '<a class="mc-hub-pill" href="../fixes/">Fixes</a>'
        + "".join(f'<a class="mc-hub-pill" href="../{ck}/">{ck.upper()}</a>' for ck in CHIP_HUBS)
        + '<a class="mc-hub-pill" href="../">All</a>'
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(page_title)}</title>
  <meta name="description" content="{html.escape(page_desc)}">
  <meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1">
  <link rel="canonical" href="{html.escape(canonical)}">
  <link rel="alternate" type="application/atom+xml" title="MetalWatch-VI Changelog" href="{html.escape(site_root)}/feed.xml">
  <link rel="alternate" type="text/plain" title="LLMs Guide" href="{html.escape(site_root)}/llms.txt">
  <meta name="theme-color" content="#0a0a10">
  <meta name="application-name" content="MetalWatch VI">
  <link rel="icon" href="../favicon.ico?v=2" sizes="48x48">
  <link rel="icon" type="image/svg+xml" href="../assets/favicon.svg?v=2">
  <link rel="icon" type="image/png" sizes="48x48" href="../assets/favicon-48.png?v=2">
  <link rel="icon" type="image/png" sizes="96x96" href="../assets/favicon-96.png?v=2">
  <link rel="icon" type="image/png" sizes="192x192" href="../assets/favicon-192.png?v=2">
  <link rel="apple-touch-icon" sizes="180x180" href="../assets/apple-touch-icon.png?v=2">
  <meta property="og:type" content="article">
  <meta property="og:site_name" content="MetalWatch VI">
  <meta property="og:title" content="{html.escape(page_title)}">
  <meta property="og:description" content="{html.escape(page_desc)}">
  <meta property="og:url" content="{html.escape(canonical)}">
  <meta property="og:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta property="og:image:width" content="{img_w}">
  <meta property="og:image:height" content="{img_h}">
  <meta property="og:image:alt" content="{html.escape(page_title)}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{html.escape(page_title)}">
  <meta name="twitter:description" content="{html.escape(page_desc)}">
  <meta name="twitter:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta name="twitter:image:alt" content="{html.escape(page_title)}">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../style.css?v={css_ver}">
  <link rel="stylesheet" href="../hubs.css?v={hubs_css_ver}">{scoped_css}
  <script type="application/ld+json">{jsonld}</script>
  <script>try{{if(localStorage.getItem('mw-theme')==='light')document.documentElement.setAttribute('data-theme','light');}}catch(_){{}}</script>{analytics_tag}
</head>
<body>
  <a class="skip-link" href="#benchmarks">Skip to measured charts</a>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand-group">
        <a href="../" class="brand">
          <svg class="brand-ring" viewBox="0 0 28 28" fill="none" aria-hidden="true">
            <defs><linearGradient id="logoGrad" x1="0" y1="0" x2="28" y2="28" gradientUnits="userSpaceOnUse"><stop offset="0%" stop-color="#8b5cf6"/><stop offset="52%" stop-color="#ec4899"/><stop offset="100%" stop-color="#fb923c"/></linearGradient></defs>
            <circle cx="14" cy="14" r="10.5" stroke="url(#logoGrad)" stroke-width="3.6" stroke-dasharray="52 14" stroke-linecap="round"/>
          </svg>
          <span>MetalWatch <span class="brand-vi">VI</span></span>
        </a>
        <nav class="nav-links" aria-label="Air Mod navigation">
          <a href="../playbook/" class="nav-pb">Playbook</a>
          <a href="../">← Full Tracker</a>
          <a href="#benchmarks">Benchmarks</a>
          <a href="#install">10-Min Install</a>
          <a href="#tricks">Free Boosts</a>
          <a href="#faq">FAQ</a>
        </nav>
      </div>
      <div class="topbar-right">
        <div class="mc-hubs">{sibling_links}</div>
      </div>
    </div>
    <nav class="mobile-nav" aria-label="Quick sections">
      <a href="#benchmarks">Benchmarks</a>
      <a href="#install">10-Min Install</a>
      <a href="#tricks">Free Boosts</a>
      <a href="#faq">FAQ</a>
      <a href="../16gb/">16 GB</a>
      <a href="../">← All</a>
    </nav>
  </header>

  <main class="container main-wrap">
    <section class="hub-hero overall-card" style="margin-top:22px">
      <div class="hub-crumb"><a href="../">MetalWatch VI</a> / MacBook Air Thermal Pad Mod</div>
      <div class="micro-kicker">APPLE SILICON HARDWARE BOOST · M4 &amp; M5 (16 GB / 24 GB / 32 GB) · UPDATED <time datetime="{html.escape(meta['last_updated_utc'])}">{html.escape(meta['last_updated_utc'])}</time></div>
      <h1 class="hub-h1">MacBook Air M4 &amp; M5 Thermal Pad Mod: Temps, Placement &amp; Risks</h1>
      <p class="rc-summary" style="margin-bottom:16px">Fanless Apple Silicon MacBook Air chassis leave a 1.0-1.5 mm air gap between the black graphite SoC EMI shield and the aluminum bottom lid. A soft 1.0 mm non-conductive silicone thermal pad conducts heat into the lower case to delay thermal throttling, with distinct trade-offs in bottom-case heat, battery temperature, and sustained wattage across M2, M3, M4, and M5.</p>
      <div class="pill-row">
        <span class="pill native">M2 / M3 / M4 / M5 (13&quot; &amp; 15&quot;)</span>
        <span class="pill verified">1.0 mm Soft Silicone Class</span>
        <span class="pill">Reversible DIY Mod</span>
        <span class="pill warn">Hard Desk Only Under Full Load</span>
      </div>
      <div class="am-kpi-grid">
        <article class="am-kpi-card">
          <div class="am-kpi-num">~3x</div>
          <div class="am-kpi-lbl">Longer Peak GPU Window</div>
          <div class="am-kpi-sub">Third-party tests delay 108 C throttle from 28 s to 83 s and triple peak GPU run time (~5 -&gt; ~15 min, Max Tech)</div>
        </article>
        <article class="am-kpi-card">
          <div class="am-kpi-num">1.0 mm</div>
          <div class="am-kpi-lbl">Soft Non-Conductive Pad</div>
          <div class="am-kpi-sub">Arctic TP-3 (55 Shore 00) fits M2-M5 flat-slab Airs flush on the graphite EMI shield without flexing the 4-screw cover</div>
        </article>
        <article class="am-kpi-card">
          <div class="am-kpi-num">72-134 s</div>
          <div class="am-kpi-lbl">Stock M5 Air Thermal Pressure</div>
          <div class="am-kpi-sub">MetalWatch-audited <code>mt-224</code> (M5 Air 8c 16 GB) hit macOS thermal pressure level 2 in 72-134 s while holding {html.escape(mt_224_fps)} avg FPS over 19m</div>
        </article>
      </div>
      <div class="am-quickbuy">
        <div class="am-quickbuy-title">Quick Spec Summary (M2, M3, M4 &amp; M5, 13&quot; &amp; 15&quot;, 16 / 24 / 32 GB):</div>
        <p>1) Soft <strong>1.0 mm</strong> non-conductive silicone pad (e.g. <strong>Arctic TP-3</strong>, 55 Shore 00) + Pentalobe P5 (1.2 mm) driver. 2) Remove 4 bottom screws (2 short rear, 2 long front). 3) Place a trimmed ~55x55 mm piece gently onto the black graphite SoC EMI shield (leave factory tape intact; avoid 1.5-2.0 mm pads on M2-M5). 4) Close cover flush with zero hinge bow.</p>
      </div>
      <div class="hero-pills" style="margin-bottom:0">
        <a class="hero-cta glow" href="#m5-thickness-table">M2-M5 Thickness &amp; Temps Table ↓</a>
        <a class="hero-cta" href="#internal-vs-external">Internal Pad vs Cooling Pad ↓</a>
        <a class="hero-cta" href="#install">Placement Map &amp; Steps ↓</a>
        <a class="hero-cta" href="../16gb/">16 GB Survival Guide →</a>
      </div>
    </section>

    <section class="section-block" id="m5-thickness-table">
      <div class="sec-head"><div>
        <div class="micro-kicker">MODEL MATRIX · PAD THICKNESS · COMMUNITY VS METALWATCH EVIDENCE</div>
        <h2 class="sec-title">MacBook Air M2, M3, M4 &amp; M5 Thermal Pad Matrix (mm, Temps &amp; Caveats)</h2>
      </div></div>
      <div class="hw-table-wrap">
        <table class="hw-table">
          <caption>Recommended 1.0 mm non-conductive silicone pad targets across M2-M5 MacBook Air models. Third-party community thermal/wattage tests are separated explicitly from MetalWatch-audited native FPS logs.</caption>
          <thead>
            <tr>
              <th scope="col">MacBook Air Model</th>
              <th scope="col">Recommended Pad (mm)</th>
              <th scope="col">Placement Target</th>
              <th scope="col">Observed Throttling &amp; Audited Runs</th>
              <th scope="col">Bottom-Case, Battery &amp; Warranty Caveats</th>
            </tr>
          </thead>
          <tbody>
            <tr id="m2">
              <td class="hw-chip-name">M2 Air 13&quot; / 15&quot; (A2681 / A2941)</td>
              <td class="num-cell"><strong>1.0 mm</strong> soft silicone</td>
              <td>Black graphite EMI shield over SoC (~55x55 mm; avoid flex ribbon &amp; clips)</td>
              <td><em>3rd-party:</em> 9to5Mac / community tests cut sustained Lightroom export time 33.7% and lifted Cinebench +22.4%. <em>MetalWatch-audited:</em> stock M2 Air 10c 16 GB logged <strong>8.6 med FPS</strong> (<code>mt-218</code>, FDS v0.10.6, Rosetta 2, RT off).</td>
              <td>Bottom lid warms to ~46-55 C under full load (desk only). Keep pads strictly off battery cells; remove &amp; wipe oil sheen before service.</td>
            </tr>
            <tr id="m3">
              <td class="hw-chip-name">M3 Air 13&quot; / 15&quot; (A3113 / A3114)</td>
              <td class="num-cell"><strong>1.0 mm</strong> soft silicone</td>
              <td>Black graphite EMI shield over SoC (4x P5 screws + rear slide hooks)</td>
              <td><em>3rd-party:</em> Max Tech measured ~3x longer peak GPU window (~5 -&gt; ~15 min) and +36.3% 20m 3DMark with pad + contact. <em>MetalWatch-audited:</em> stock M3 Air 8c 16 GB logged <strong>11.1 med FPS</strong> short run (<code>mt-213</code>, FDS v0.10.3).</td>
              <td>Avoid stiff 1.5-2.0 mm pads that bow the 4-screw cover. Clamshell mode drops GPU speed ~27-29%; keep lid open.</td>
            </tr>
            <tr id="m4">
              <td class="hw-chip-name">M4 Air 13&quot; / 15&quot; (A3240 / A3241)</td>
              <td class="num-cell"><strong>1.0 mm</strong> soft silicone</td>
              <td>Black graphite EMI shield over SoC (16 / 24 / 32 GB identical clearance)</td>
              <td><em>3rd-party:</em> Notebookcheck / community reviews show ~8-9 W passive stock ceiling vs 12-14 W pad-only burst and 19-22.5 W with light desk airflow. <em>MetalWatch-audited:</em> actively cooled M4 10c 16 GB Mac mini holds <strong>15.8-19.0 FPS</strong> (<code>mt-113</code>, WinMac) and <strong>16.3 med FPS</strong> (<code>mt-221</code>, FDS) as thermal reference.</td>
              <td>Bottom case reaches ~46-55 C on sustained load (off bare skin). Enable macOS 80% Charge Limit to prevent charging + GPU heat stacking; check AppleCare+ terms before opening.</td>
            </tr>
            <tr id="m5">
              <td class="hw-chip-name">M5 Air 13&quot; / 15&quot; (A3449 / A3448)</td>
              <td class="num-cell"><strong>1.0 mm</strong> soft silicone</td>
              <td>Black graphite EMI shield over SoC (16 / 24 / 32 GB; keep 5 mm clear of rear hooks)</td>
              <td><em>3rd-party:</em> johnfintech / community logs show M5 13&quot; lifting ~7 -&gt; ~12 W early (+21.7% CB 2026) and M5 15&quot; +15.1% at 10m (+6.2% at 30m passive; +32% with open fan). <em>MetalWatch-audited:</em> fanless M5 Air 16 GB hit <strong>{html.escape(mt_121_fps)} med FPS</strong> over 330 s (<code>mt-121</code>, WinMac {html.escape(mt_121_ref)}) and <strong>{html.escape(mt_224_fps)} avg no-RT / 15.5 avg HW RT</strong> over 19m (<code>mt-224</code>, reaching thermal pressure level 2 in 72-134 s across 22 runs).</td>
              <td><em>Battery telemetry (johnfintech):</em> +1.7 C peak battery delta after 30m fanless synthetic max load vs stock; drops to 39.1 C (-1.8 C below stock) with desk airflow. Hard desk only; wipe bare aluminum clean before AppleCare+ service.</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="am-callout">
        <div class="am-callout-title">MetalWatch-Audited Context for Fanless M5 Air 16 GB vs Actively Cooled Macs</div>
        <p>Across our {total_tests} audited Mac benchmarks, fanless M5 Air 16 GB runs show real progress without hiding thermal throttling: earlier Self-reported <code>mt-105</code> logged ~8-10 native FPS (~100 ms), newer Verified <code>mt-121</code> (WinMac {html.escape(mt_121_ref)}) hit {html.escape(mt_121_fps)} med native FPS over 330 s, and Verified <code>mt-224</code> (non-stock WinMac <code>1e07684</code> + open PRs, 19m on-foot rendered-only frames) held {html.escape(mt_224_fps)} avg no-RT / 15.5 avg HW RT while hitting macOS thermal pressure level 2 in 72-134 s. Bridging the internal air gap raises the passive ceiling without replacing active cooling.</p>
      </div>
    </section>

    <section class="section-block" id="internal-vs-external">
      <div class="sec-head"><div>
        <div class="micro-kicker">COOLING MOD VS COOLING PAD · TRADE-OFFS</div>
        <h2 class="sec-title">Internal 1.0 mm Thermal Pad vs External Cooling Pad</h2>
      </div></div>
      <div class="hw-table-wrap">
        <table class="hw-table">
          <caption>Comparison of MacBook Air M4/M5 cooling approaches: internal 1.0 mm heatsink pad mod, external cooling pad alone, and combined desk setup.</caption>
          <thead>
            <tr>
              <th scope="col">Approach</th>
              <th scope="col">Disassembly &amp; Warranty</th>
              <th scope="col">Sustained Power &amp; Throttling</th>
              <th scope="col">Bottom-Case &amp; Battery Temps</th>
              <th scope="col">Best Fit</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td class="hw-chip-name">Internal 1.0 mm Thermal Pad Only</td>
              <td>Opens 4x P5 screws; reversible without glue (wipe residue before AppleCare+ service).</td>
              <td>Bridges internal 1.0-1.5 mm air gap; delays throttle ~3x (~12-14 W early), tapers as shell saturates over 30 min.</td>
              <td>Warmer bottom lid (~46-55 C under full load); +1.7 C peak battery delta in 30m fanless synthetic max load.</td>
              <td>Silent, portable 10-20 min gaming &amp; burst loads on a hard desk.</td>
            </tr>
            <tr>
              <td class="hw-chip-name">External Cooling Pad / Desk Fan Only</td>
              <td>Zero disassembly; completely untouched chassis and warranty seals.</td>
              <td>Modest gain: airflow cools the aluminum shell, but the stagnant internal air gap still insulates the M4/M5 SoC die.</td>
              <td>Keeps bottom lid and battery cool, lowest chassis touch temperature.</td>
              <td>Users who will not open their MacBook Air and play mainly at a desk.</td>
            </tr>
            <tr>
              <td class="hw-chip-name">Combined: 1.0 mm Internal Pad + External Cooling Pad</td>
              <td>Opens 4x P5 screws once + external quiet USB fan / open stand at desk.</td>
              <td>Highest sustained output: holds <strong>19-22.5 W</strong> (+32% sustained on M5 15&quot; in 3rd-party 30m tests) by continuously evacuating shell heat.</td>
              <td>Prevents bottom-lid saturation and drops peak battery temp to <strong>39.1 C (-1.8 C below stock)</strong> in 3rd-party 30m telemetry.</td>
              <td>Long 45-90 min desk sessions approaching actively cooled performance.</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="section-block" id="benchmarks">
      <div class="sec-head"><div>
        <div class="micro-kicker">MEASURED BEFORE VS AFTER · THIRD-PARTY + METALWATCH</div>
        <h2 class="sec-title">Sustained Power, Thermal Resistance &amp; Audited FPS Charts</h2>
      </div></div>
      <div class="am-svg-stack">
        <article class="am-svg-card">
          <div class="am-svg-head">
            <span class="am-svg-title">How It Works: Stock Insulating Air Gap vs. 1.0 mm Thermal Pad Bridge</span>
            <span class="am-svg-tag">THERMAL ARCHITECTURE</span>
          </div>
          <div class="am-svg-wrap">{svg_1}</div>
          <div class="am-svg-foot">Architecture confirmed via iFixit M2-M4 teardowns &amp; Apple M4/M5 Repair Manuals (A3240/A3241/A3449/A3448).</div>
        </article>
        <article class="am-svg-card">
          <div class="am-svg-head">
            <span class="am-svg-title">Top Measured Gains Across Apple Silicon MacBook Airs (Pad-Only &amp; Light-Airflow Multipliers)</span>
            <span class="am-svg-tag">INSTRUMENTED RUNS</span>
          </div>
          <div class="am-svg-wrap">{svg_2}</div>
          <div class="am-svg-foot">Published instrumented runs: johnfintech M5 15-in suite, Max Tech, 9to5Mac, MacRumors M1 60m gaming (Lexdexia), r/macgaming M3 CrossOver, r/macbookair M4 16 GB &amp; M5 tests.</div>
        </article>
        <article class="am-svg-card">
          <div class="am-svg-head">
            <span class="am-svg-title">Power Envelope &amp; 16 GB Real-World Gaming Ceiling (Watts &amp; MetalWatch-VI FPS)</span>
            <span class="am-svg-tag">METALWATCH-VI + LAB</span>
          </div>
          <div class="am-svg-wrap">{svg_3}</div>
          <div class="am-svg-foot">Notebookcheck M4/M5 sustained lab reviews (8-9 W vs 29-30 W MBP) paired with MetalWatch-VI benchmarks mt-105 (#23, Self-reported), mt-121 (WinMac #201, Verified), and mt-113 (WinMac #42, Verified).</div>
        </article>
      </div>
    </section>

    <section class="section-block" id="picker">
      <div class="sec-head"><div>
        <div class="micro-kicker">EXACT FITMENT BY MODEL</div>
        <h2 class="sec-title">Pick Your MacBook Air (16 GB, 24 GB &amp; 32 GB Fit Identically)</h2>
      </div></div>
      <p class="am-note">Unified Memory (16 GB, 24 GB, 32 GB) sits directly on the Apple Silicon package. Internal layout, bottom cover clearance, and exact pad thickness are expected to be similar across RAM tiers for a given generation. (Note: no 18 GB MacBook Air exists; 18 GB was M3 Pro only.)</p>
      <div class="am-tabs" role="tablist" aria-label="MacBook Air generation selector">
        <button class="am-tab active" type="button" role="tab" aria-selected="true" data-target="am-panel-m45">M4 &amp; M5 (13&quot; &amp; 15&quot; · Best ROI)</button>
        <button class="am-tab" type="button" role="tab" aria-selected="false" data-target="am-panel-m23">M2 &amp; M3 (13&quot; &amp; 15&quot;)</button>
        <button class="am-tab" type="button" role="tab" aria-selected="false" data-target="am-panel-m1">M1 (13&quot; Wedge A2337)</button>
      </div>

      <div class="am-panel" id="am-panel-m45" role="tabpanel">
        <div class="am-spec-grid">
          <div class="am-spec-item"><div class="am-spec-k">Models Covered</div><div class="am-spec-v">M4 13&quot; (A3240) / 15&quot; (A3241) and M5 13&quot; (A3449) / 15&quot; (A3448), all 16 / 24 / 32 GB</div></div>
          <div class="am-spec-item"><div class="am-spec-k">Exact Pad Thickness</div><div class="am-spec-v">On M2-M5, aim for <strong>minimal cover pressure with a soft 1.0 mm pad</strong>. Check the fit before closing the case. Only the older 2020 M1 wedge (A2337) uses 1.5 mm + 3.0 mm.</div></div>
          <div class="am-spec-item"><div class="am-spec-k">Screws &amp; Clips</div><div class="am-spec-v">4x Pentalobe P5 (2 short near hinge, 2 long at front) + side snap clips + 4 rear slide hooks</div></div>
          <div class="am-spec-item"><div class="am-spec-k">Why Best ROI</div><div class="am-spec-v">Hardware Mesh Shaders + RT (Apple9/Apple10), 120-153.6 GB/s RAM bandwidth, and huge headroom trapped behind the 8-9 W passive cap.</div></div>
        </div>
        <div class="am-guide-links">
          <a href="https://support.apple.com/en-us/125721" target="_blank" rel="noopener noreferrer">Apple M5 13&quot; Manual</a>
          <a href="https://support.apple.com/en-us/125764" target="_blank" rel="noopener noreferrer">Apple M5 15&quot; Manual</a>
          <a href="https://support.apple.com/en-us/121938" target="_blank" rel="noopener noreferrer">Apple M4 Manual</a>
          <a href="https://www.ifixit.com/News/108697/m4-macbook-air-teardown-apple-when-will-macbooks-finally-get-repair-upgrades" target="_blank" rel="noopener noreferrer">iFixit M4 Teardown</a>
          <a href="https://www.ifixit.com/Guide/MacBook+Air+15-Inch+2026+Lower+Case+Replacement/218065" target="_blank" rel="noopener noreferrer">iFixit M5 15&quot; Cover Guide</a>
        </div>
      </div>

      <div class="am-panel" id="am-panel-m23" role="tabpanel" hidden="hidden">
        <div class="am-spec-grid">
          <div class="am-spec-item"><div class="am-spec-k">Models Covered</div><div class="am-spec-v">M2 (A2681 / A2941) and M3 (A3113 / A3114), 16 GB / 24 GB</div></div>
          <div class="am-spec-item"><div class="am-spec-k">Exact Pad Thickness</div><div class="am-spec-v">On M2-M5, aim for <strong>minimal cover pressure with a soft 1.0 mm pad</strong>. Check the fit before closing the case. Only the older 2020 M1 wedge (A2337) uses 1.5 mm + 3.0 mm.</div></div>
          <div class="am-spec-item"><div class="am-spec-k">Screws &amp; Clips</div><div class="am-spec-v">4x Pentalobe P5 (2 short rear, 2 long front) + rear slide hooks (same flat-slab chassis as M4/M5)</div></div>
          <div class="am-spec-item"><div class="am-spec-k">VI / Leonida Note</div><div class="am-spec-v">M3 supports HW RT/Mesh (Apple9) but trails M4/M5 bandwidth (102.4 GB/s); M2 (Apple8) runs Series S RT-off only. Thermal mod still cuts throttle spikes sharply.</div></div>
        </div>
        <div class="am-guide-links">
          <a href="https://www.ifixit.com/News/62674/m2-macbook-air-teardown-apple-forgot-the-heatsink" target="_blank" rel="noopener noreferrer">iFixit M2 Teardown</a>
          <a href="https://9to5mac.com/2022/08/11/m2-air-thermal-pad-mod/" target="_blank" rel="noopener noreferrer">9to5Mac M2 Step-by-Step</a>
        </div>
      </div>

      <div class="am-panel" id="am-panel-m1" role="tabpanel" hidden="hidden">
        <div class="am-spec-grid">
          <div class="am-spec-item"><div class="am-spec-k">Models Covered</div><div class="am-spec-v">M1 13.3&quot; Wedge (A2337), 16 GB recommended</div></div>
          <div class="am-spec-item"><div class="am-spec-k">Exact Pad Thickness</div><div class="am-spec-v"><strong>Stepped aluminum spreader:</strong> 1.5 mm over raised SoC block + 3.0 mm (or 2x 1.5 mm) on recessed wing</div></div>
          <div class="am-spec-item"><div class="am-spec-k">Screws &amp; Clips</div><div class="am-spec-v">10x Pentalobe P5 screws (no rear slide hooks; lifts straight off)</div></div>
          <div class="am-spec-item"><div class="am-spec-k">VI / Leonida Note</div><div class="am-spec-v">Apple7 GPU lacks HW RT/Mesh; use RT-off Series S builds. Famous +20.3% 10-min Cinebench R23 mod.</div></div>
        </div>
        <div class="am-guide-links">
          <a href="https://www.ifixit.com/News/46884/m1-macbook-teardowns-something-old-something-new" target="_blank" rel="noopener noreferrer">iFixit M1 Teardown</a>
          <a href="https://forums.macrumors.com/threads/m1-air-with-thermal-pad-mod.2272939/" target="_blank" rel="noopener noreferrer">MacRumors M1 Megathread</a>
        </div>
      </div>

      <article class="am-svg-card" style="margin-top:16px">
        <div class="am-svg-head">
          <span class="am-svg-title">Thermal Pad Comparison: Why Soft Arctic TP-3 (1.0 mm) Beats Stiffer High-W/mK Pads</span>
          <span class="am-svg-tag">THERMAL RESISTANCE (°C/W · LOWER = BETTER)</span>
        </div>
        <div class="am-svg-wrap">{svg_4}</div>
        <div class="am-svg-foot">Vendor lab thermal resistance (°C/W, lower is better) from ARCTIC TP-3 specification data. Under a thin 4-screw Air bottom cover, ultra-soft compressibility (55 Shore 00) beats stiffer pads.</div>
      </article>

      <div class="am-shop-grid">
        <article class="am-shop-card">
          <h3>The Pad (Pick 1 Only)</h3>
          <ul>
            <li><strong>Arctic TP-3 (1.0 mm, 100x100 mm sheet, ~$10-$12 USD)</strong> - Very soft (55 Shore 00, designed to compress under the cover), electrically non-conductive (7.6 kV/mm), proven across M4 &amp; M5 tests. One 100x100 mm sheet is more than enough.</li>
            <li><strong>Backup if out of stock:</strong> <strong>Gelid GP-Extreme (1.0 mm)</strong> or <strong>Thermalright Extreme Odyssey (1.0 mm)</strong> (both ~$10-$15 USD, non-conductive).</li>
          </ul>
        </article>
        <article class="am-shop-card">
          <h3>3 Cheap Tools + What to Skip</h3>
          <ul>
            <li><strong>Tools (~$8 kit):</strong> <strong>Pentalobe P5 (1.2 mm)</strong> precision driver, <strong>suction cup</strong>, <strong>plastic opening pick</strong>, and household scissors.</li>
            <li><strong>Skip these:</strong> No stiff 1.5-2.0 mm pads (bow the lid on M4/M5), no Honeywell PTM7950 alone (at 0.25 mm it never reaches the cover), no messy thermal putty, and NEVER copper shims or liquid metal (short-circuit &amp; aluminum corrosion hazard).</li>
          </ul>
        </article>
      </div>
    </section>

    <section class="section-block" id="install">
      <div class="sec-head"><div>
        <div class="micro-kicker">10-MINUTE INSTALL</div>
        <h2 class="sec-title">Exact Placement Map &amp; 6 Simple Steps</h2>
      </div></div>
      <article class="am-svg-card">
        <div class="am-svg-head">
          <span class="am-svg-title">M4 &amp; M5 MacBook Air Open-Chassis Placement Map (Top-Down View)</span>
          <span class="am-svg-tag">EXACT PLACEMENT</span>
        </div>
        <div class="am-svg-wrap">{svg_5}</div>
        <div class="am-svg-foot">Matches M2/M3/M4/M5 flat-slab internal layout. Always double-check real photos in Apple's official Repair Manual or iFixit guide linked above.</div>
      </article>
      <div class="am-steps">{steps_html}</div>
    </section>

    <section class="section-block" id="tricks">
      <div class="sec-head"><div>
        <div class="micro-kicker">ZERO-DOLLAR MULTIPLIERS</div>
        <h2 class="sec-title">4 Free 30-Second Tweaks (No Bulky Gear Needed)</h2>
      </div></div>
      <div class="am-tricks-grid">
        <article class="am-trick">
          <h3>1. Turn On Native 80% Charge Limit Before Playing (+Massive Thermal Drop)</h3>
          <p>Charging a battery from 20% to 80% while gaming dumps extra heat straight into the chassis right next to the SoC. On macOS Tahoe 26.4+ go to System Settings -&gt; Battery -&gt; Charge Limit (80%), let it reach 80%, and play plugged in (35 W+ adapter) so AC power bypasses the battery completely.</p>
        </article>
        <article class="am-trick">
          <h3>2. Keep the Lid Open (Saves Up to 27-29% GPU Speed)</h3>
          <p>Closing the lid (clamshell mode) traps heat rising through the keyboard deck (Max Tech measured a -26.8% to -29% 3DMark drop closed vs open on M3 Air). M4 and M5 Airs drive two external displays with the lid open, so leave it open whenever gaming.</p>
        </article>
        <article class="am-trick">
          <h3>3. Dial In the Exact VI / Leonida 16 GB Flags</h3>
          <p><strong>{html.escape(active_uma_warning_text(projects))}</strong> For other 16 GB models, test {html.escape(winmac['name'])} with <code>WINMAC_SET=16gb</code> (native Metal memory governor), <code>RAYS=0</code>, optional FSR 4 v4.7 M1-M6 defaults, and <code>WINMAC_OUTPUT=1280x720</code> (480p-&gt;720p) and check usage against the ~11.8 GiB working set. Also test macOS Game Mode ON vs OFF (some M4 testers saw Game Mode trigger premature throttling). See <a href="../16gb/">16 GB Guide</a> and <a href="../bench/">/bench/ Log Analyzer</a>.</p>
        </article>
        <article class="am-trick">
          <h3>4. Hard Desk Surface (Optional +32% Bonus for 1-Hour Sessions)</h3>
          <p>Never game on a bed or pillow (fabric insulates your new aluminum heatsink). Even resting the Air on a hard desk or propping the rear edge 1 cm helps. If you play 60+ minute sessions and want MacBook Pro parity (+32% sustained on M5 15-inch while dropping battery temp below stock to 39.1 C), a whisper-quiet open stand fan is an optional desk-only multiplier.</p>
        </article>
      </div>
    </section>

    <section class="section-block" id="safety">
      <div class="sec-head"><div>
        <div class="micro-kicker">QUICK SAFETY CHECK</div>
        <h2 class="sec-title">5 Simple Rules Before You Close the Lid</h2>
      </div></div>
      <div class="am-safety-box">
        <ol class="am-safety-list">
          <li><strong>Stick to 1.0 mm on M4 &amp; M5:</strong> Do not force stiff 1.5 mm pads or smash pads down onto the motherboard (let the cover seat flush with zero hinge bow).</li>
          <li><strong>Desk Only Under Heavy Load:</strong> Your aluminum bottom shell is now doing real cooling work and can reach ~46-55 C under full gaming load; keep it off bare skin (light browsing stays completely cool).</li>
          <li><strong>Never Scrub the Black Shield with Alcohol:</strong> Only clean bare aluminum with IPA; 91-99% IPA can discolor the matte black EMI/graphite coating.</li>
          <li><strong>Keep Pads Strictly on the SoC Shield:</strong> Never place pads over the battery cells, trackpad flex ribbon, or exposed bare SMDs, and never use copper shims or liquid metal.</li>
          <li><strong>Clean Removal Before AppleCare+ / Service:</strong> Peel pads off gently when warm and wipe any silicone sheen off the inner aluminum lid before sending your Mac in for service.</li>
        </ol>
      </div>
      <details class="faq-item">
        <summary class="faq-summary"><h3 class="faq-q">Technical Deep-Dive: 30-Minute Chassis Saturation, Battery Telemetry &amp; US/EU Warranty Notes</h3><span class="faq-chev" aria-hidden="true">+</span></summary>
        <div class="faq-a"><p>In lab-normalized 1.0 mm Arctic TP-3 testing on an M5 15-inch MacBook Air, pad-only Cinebench R23 gains peak at +15.1% at 10 minutes and taper to +6.2% at 30 minutes as the passive aluminum shell reaches thermal saturation. Across johnfintech's 6-sensor M5 battery telemetry, normal and video workloads stay cooler than stock, while a 30-minute fanless synthetic max load raises peak battery temp by +1.7 C; adding a silent 550 RPM open desk fan flips that to -1.8 C below stock (39.1 C) while holding +32.0% sustained score (14,458 vs 10,955). Under US Magnuson-Moss and EU 2-3 year statutory warranty rules, opening a chassis does not void statutory rights unless physical damage occurs, though AppleCare+ service centers inspect for internal aftermarket pads or residue, so always remove the pad and wipe bare aluminum clean before service.</p></div>
      </details>
    </section>

    <section class="section-block" id="faq">
      <div class="sec-head"><div>
        <div class="micro-kicker">FREQUENTLY ASKED QUESTIONS</div>
        <h2 class="sec-title">MacBook Air Thermal Pad Mod FAQ</h2>
      </div></div>
      <div class="faq-list">{faq_blocks}</div>
    </section>
  </main>

  <footer class="site-footer">
    <div class="footer-inner">
      <div>{html.escape(meta["disclaimer"])}</div>
      <div class="footer-links">
        <a href="../">Full Tracker (EN)</a>
        <a href="../compare/">Compare</a>
        <a href="../16gb/">16 GB</a>
        <a href="../fixes/">Fixes</a>
        <a href="../bench/">/bench/</a>
        <a href="../playbook/">Playbook</a>
        <a href="{gh_url}" target="_blank" rel="noopener noreferrer">GitHub</a>
      </div>
    </div>
  </footer>
  {inline_js}
</body>
</html>
"""


FLAGSHIP_PORT_HUBS = (
    {
        "slug": "winmac",
        "short": "WinMac",
        "title_name": "WinMac (sahib453)",
        "h1": "WinMac (sahib453): Apple Silicon Benchmarks, Setup & Compatibility",
        "project_ids": ("winmac-sahib453",),
        "stack_label": "Hybrid Direct Metal (Rosetta 2 / ARM64 Wine + native Metal backend, zero D3DMetal)",
        "ram_guidance": "16 GB tuned minimum · 24 GB+ Series S · 32-48+ GB Series X and 4K RT.",
        "launcher_note": "Supported via Americas Launcher MacOS (1-click) AND the official standalone WinMac.app SwiftUI launcher (zero bundled title shaders, native Metal ray queries).",
        "blueprints": ("mach-vm-uma", "shaders-air-agx", "rt-bvh-metalfx-denoised", "tbdr-pass-fusion"),
        "keywords": ["WinMac", "sahib453/WinMac", "WinMac.app", "WINMAC_SET=16gb", "Apple Silicon", "macOS", "Native Metal", "Direct Metal", "Native FPS"],
        "crumb": "WinMac (sahib453)",
    },
    {
        "slug": "florida-driving-sim",
        "short": "Florida Driving Sim",
        "title_name": "Florida Driving Sim (Codeberg)",
        "h1": "Florida Driving Sim: Apple Silicon Benchmarks, 16 GB Runs & Setup",
        "project_ids": ("florida-driving-sim",),
        "stack_label": "Hybrid Direct Metal (Rust SwiftUI · Native ARM64 CrossArch on macOS 27+ / Rosetta 2 on macOS 26)",
        "ram_guidance": "16 GB verified on M2 Air, M3 Air, M4, M5 & M6 (Series S tuned) · 24 GB+ recommended for Series X and long endurance.",
        "launcher_note": "Standalone Rust SwiftUI app hosted on Codeberg (RobinWithoutBatman/florida-driving-sim) with built-in 1-click SHA-256 updater, hardware Metal RT, FSR 4 Lite, and anonymized log export.",
        "blueprints": ("mach-vm-uma", "shaders-air-agx", "rt-bvh-metalfx-denoised", "aot-hw-tso-post-rosetta"),
        "keywords": ["Florida Driving Sim", "RobinWithoutBatman/florida-driving-sim", "Codeberg", "CrossArchitecture", "16 GB Mac", "Apple Silicon", "macOS", "Direct Metal", "Native FPS"],
        "crumb": "Florida Driving Sim",
    },
    {
        "slug": "vodka-macos",
        "short": "vodka-macos",
        "title_name": "vodka-macos (mathiash98)",
        "h1": "vodka-macos (mathiash98): Apple Silicon FPS, Endurance & Setup",
        "project_ids": ("vodka-macos",),
        "stack_label": "Wine + D3DMetal 4.0b4 (Metal 3 default · CrossArch ARM64 on macOS 27+ / Rosetta 2 fallback)",
        "ram_guidance": "24 GB+ practical floor for multi-hour endurance; 16 GB hits 18.5/16 GiB RAM even with --low-memory (#40).",
        "launcher_note": "Runs standalone from mathiash98/vodka-macos (CrossOver + GPTK/D3DMetal 4.0b4) or as a managed runner inside Americas Launcher MacOS (per-runner Mods page, shared saves & shader-cache controls).",
        "blueprints": ("darwin-io-tdp-runtime", "mach-vm-uma", "shaders-air-agx", "aot-hw-tso-post-rosetta"),
        "keywords": ["vodka-macos", "macos-vodka", "mathiash98/vodka-macos", "D3DMetal 4.0b4", "CrossArch", "Americas Launcher MacOS", "Apple Silicon", "macOS", "Native FPS"],
        "crumb": "vodka-macos",
    },
    {
        "slug": "baremetalvi",
        "short": "BareMetalVI",
        "title_name": "BareMetalVI (Pure ARM64)",
        "h1": "BareMetalVI: Pure ARM64 + Direct Metal Benchmarks & Guide (Zero Wine)",
        "project_ids": ("baremetalvi",),
        "stack_label": "Pure ARM64 + Direct Metal (Zero Wine, Zero Rosetta 2, Zero D3DMetal / GPTK)",
        "ram_guidance": "16 GB compatible (~9.4-9.6 GB baseline wired footprint, lowest unified RAM overhead across tracked ports).",
        "launcher_note": "Available as a zero-Wine standalone runner inside Americas Launcher MacOS as well as direct repo builds (main + beta flow).",
        "blueprints": ("aot-hw-tso-post-rosetta", "mach-vm-uma", "cpu-wall-hle-offloads", "shaders-air-agx"),
        "keywords": ["BareMetalVI", "Pure ARM64", "Zero Wine", "No Rosetta", "Apple Silicon", "macOS", "Native Metal", "Native FPS"],
        "crumb": "BareMetalVI",
    },
    {
        "slug": "macbox-gdk",
        "short": "MacBox GDK",
        "title_name": "MacBox GDK (srt54558 / 0xjohnny / NeonFrames)",
        "h1": "MacBox GDK: srt54558 vs 0xjohnny vs NeonFrames on Apple Silicon",
        "project_ids": ("srt54558-macbox-gdk", "0xjohnny-halfwave-metal", "neonframes-macbox-gdk"),
        "stack_label": "Hybrid Direct Metal (Rosetta 2 + Wine + Direct Metal backend, no D3DMetal)",
        "ram_guidance": "24 GB+ recommended for srt54558 and 0xjohnny · 48 GB+ recommended for NeonFrames low-stutter fork (16 GB Macs should check WinMac or BareMetalVI).",
        "launcher_note": "srt54558 and 0xjohnny install in 1 click via Americas Launcher MacOS with built-in prefix save switching alongside WinMac.",
        "blueprints": ("cpu-wall-hle-offloads", "tbdr-pass-fusion", "mach-vm-uma", "darwin-io-tdp-runtime"),
        "keywords": ["MacBox GDK", "srt54558/macbox-gdk", "0xjohnnydev/macbox-gdk", "NeonFrames", "Apple Silicon", "macOS", "Direct Metal", "Native FPS"],
        "crumb": "MacBox GDK",
    },
)


PORT_HUB_BY_PID = {pid: hub["slug"] for hub in FLAGSHIP_PORT_HUBS for pid in hub["project_ids"]}


PORT_BADGE_COPY_JS = """
(function(){
  document.querySelectorAll('.mw-badge-copy').forEach(function(btn){
    var orig = btn.textContent;
    btn.addEventListener('click', function(){
      var txt = btn.getAttribute('data-copy') || '';
      if (!txt) return;
      function done(){ btn.textContent = 'Copied ✓'; btn.classList.add('is-copied'); setTimeout(function(){ btn.textContent = orig; btn.classList.remove('is-copied'); }, 1700); }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(txt).then(done).catch(function(){ fallback(); });
      } else { fallback(); }
      function fallback(){
        try {
          var ta = document.createElement('textarea');
          ta.value = txt; ta.setAttribute('readonly',''); ta.style.position = 'fixed'; ta.style.opacity = '0';
          document.body.appendChild(ta); ta.select(); document.execCommand('copy'); document.body.removeChild(ta); done();
        } catch(_) {}
      }
    });
  });
})();
"""


def _best_verified_fps_detail(runs):
    """Return exact verified native FPS detail ('med' vs 'avg'), chip, RAM (GB), and run ID."""
    pool = [
        r for r in (runs or [])
        if (r.get("verification") or r.get("status")) == "Verified"
        and not is_regression(r)
        and _test_native_fps(r) > 0.0
    ]
    if not pool:
        return None
    pool.sort(key=lambda r: (-_test_native_fps(r), r.get("id", "")))
    top = pool[0]
    med_v = _pos_finite(top.get("fps_median"))
    avg_v = _pos_finite(top.get("fps_avg"))
    if med_v is not None and avg_v is not None:
        fps_txt = f"{med_v:.1f} med / {avg_v:.1f} avg native FPS"
    elif med_v is not None:
        fps_txt = f"{med_v:.1f} med native FPS"
    elif avg_v is not None:
        fps_txt = f"{avg_v:.1f} avg native FPS"
    else:
        fps_val = _test_native_fps(top)
        lbl_low = str(top.get("fps_label") or "").lower()
        stat = "med" if "med" in lbl_low else ("avg" if "avg" in lbl_low else "native")
        fps_txt = f"{fps_val:.1f} {stat} FPS"
    return {
        "run": top,
        "id": str(top.get("id") or ""),
        "fps_txt": fps_txt,
        "mac": str(top.get("mac") or ""),
        "ram_gb": int(top.get("ram_gb") or 0),
    }


def _project_badge_tag_color(p):
    is_ver = p.get("verification") == "Verified"
    if p.get("pill_override") == "pill_arm64":
        return ("ARM64 ✓" if is_ver else "ARM64"), "#0284c7"
    if p.get("pill_override") == "pill_hybrid":
        return ("Hybrid ✓" if is_ver else "Hybrid"), "#7c3aed"
    if p.get("track") == "native":
        return ("Native ✓" if is_ver else "Native"), "#db2777"
    return ("Verified ✓" if is_ver else "Fast Track"), "#ea580c"


def _badge_svg_width(label, value):
    return max(72, _badge_text_width(label)) + max(56, _badge_text_width(value))


def build_port_hub_html(hub, meta, projects, mac_tests, ecosystem, playbook, site_root, css_ver, img_size, hubs_css_ver=""):
    slug = hub["slug"]
    canonical = f"{site_root}/ports/{slug}/"
    gh_url = f'https://github.com/{meta["repo_slug"]}'
    bench_issue = f'{gh_url}/issues/new?template=benchmark_report.yml'
    img_w, img_h = img_size
    analytics_tag = build_analytics_tag(meta)
    org_entity = _org_entity(site_root)

    proj_by_id = {p["id"]: p for p in projects if p and p.get("id")}
    hub_projects = [proj_by_id[pid] for pid in hub["project_ids"] if pid in proj_by_id]
    primary = hub_projects[0] if hub_projects else next((p for p in projects if not p.get("archived")), projects[0])
    p_score = float(primary.get("score") or 0.0)
    p_ver = str(primary.get("verification") or "Unverified")
    as_of_day = str(meta.get("last_updated_utc") or "")[:10]
    p_mw, _ = resolve_active_mw_scores(primary, mac_tests, meta=meta, as_of_day=as_of_day)
    top_kpi_ids = _top_kpi_port_ids(projects, mac_tests, as_of_day=as_of_day, limit=12, meta=meta)
    primary_kpi_slug = _kpi_port_slug(primary["id"], top_kpi_ids)
    winmac_alert_html = render_active_16gb_alert_html(hub_projects, asset_prefix="../../")
    primary_short = str(primary.get("summary_short") or primary.get("milestone") or "")
    primary_full = str(primary.get("summary") or "")
    reviewed_date = str(primary.get("reviewed_date") or as_of_day)

    hub_pid_set = set(hub["project_ids"])
    hub_tests = [
        r for r in (mac_tests or [])
        if r.get("project_id") in hub_pid_set
    ]
    hub_tests.sort(
        key=lambda r: (
            0 if r.get("status") == "Verified" else 1,
            -float(r.get("fps_sort") or 0.0),
            -int(re.sub(r"\D", "", str(r.get("tested_at") or r.get("date") or ""))[:8] or "0"),
        )
    )
    verified_tests = [r for r in hub_tests if r.get("status") == "Verified"]
    best_mt = next((r for r in hub_tests if not is_regression(r) and r.get("fps_sort")), None)
    best_ver_detail = _best_verified_fps_detail(hub_tests)
    tests_16 = [r for r in hub_tests if matches_ram_bucket(r.get("ram_gb"), "16")]
    best_16 = next((r for r in tests_16 if r["status"] == "Verified" and not is_regression(r)), None)

    launchers = (ecosystem or {}).get("launchers") or []
    americas_lch = next((l for l in launchers if l and l.get("id") == "americas-launcher-macos"), None)
    winmac_lch = next((l for l in launchers if l and l.get("id") == "winmac-launcher-macos"), None)
    americas_ver = str((americas_lch or {}).get("version") or "").strip()
    winmac_ver = str((winmac_lch or {}).get("version") or "").strip()
    americas_lbl = f"Americas Launcher MacOS {americas_ver}".strip() if americas_ver else "Americas Launcher MacOS"
    winmac_lbl = f"WinMac.app {winmac_ver}".strip() if winmac_ver else "WinMac.app"

    best_mt_txt = (
        f"{best_mt['fps_label']} on {best_mt['mac']} ({int(best_mt['ram_gb'])} GB, {best_mt['status']})"
        if best_mt else "no audited runs yet"
    )
    best_16_txt = (
        f"{best_16['fps_label']} on {best_16['mac']} ({int(best_16['ram_gb'])} GB, {best_16['status']})"
        if best_16 else "no audited <=18 GB runs logged yet"
    )
    mw_lbl = _mw_version_label(meta)
    mw_lbl_up = mw_lbl.upper()
    primary_ver = _extract_port_ver(primary, "main")
    if slug == "winmac":
        page_title = f"WinMac (sahib453) | {p_mw['score']:.1f} {p_mw['grade']}, M1-M6 FPS & Setup"
        page_desc = (
            f"Independent benchmarks for sahib453/WinMac ({primary_ver}) on GitHub: "
            f"{mw_lbl} {p_mw['score']:.1f} ({p_mw['grade']}), {len(hub_tests)} M1-M6 native FPS runs, 16 GB setup & fixes."
        )
    elif slug == "florida-driving-sim":
        page_title = f"Florida Driving Sim | {p_mw['score']:.1f} {p_mw['grade']}, M1-M6 FPS & Setup"
        page_desc = (
            f"Independent guide to Florida Driving Sim ({primary_ver}) on Codeberg: "
            f"{mw_lbl} {p_mw['score']:.1f} ({p_mw['grade']}), {len(hub_tests)} M1-M6 native FPS runs & 16 GB evidence."
        )
    elif slug == "vodka-macos":
        page_title = f"vodka-macos | {p_mw['score']:.1f} {p_mw['grade']}, Apple Silicon FPS & Setup"
        page_desc = (
            f"Independent benchmarks for mathiash98/vodka-macos on GitHub: "
            f"{mw_lbl} {p_mw['score']:.1f} ({p_mw['grade']}), {len(hub_tests)} native FPS runs, CrossArch & RAM limits."
        )
    elif slug == "baremetalvi":
        page_title = f"BareMetalVI | Pure ARM64 {p_mw['score']:.1f} {p_mw['grade']} & Mac FPS"
        page_desc = (
            f"BareMetalVI leads Pure ARM64 (zero Wine, zero Rosetta) at {p_mw['score']:.1f} ({p_mw['grade']}) "
            f"{mw_lbl}. Check {primary_ver} on main, {len(hub_tests)} native FPS runs & 16 GB notes."
        )
    elif slug == "macbox-gdk":
        srt_p = proj_by_id.get("srt54558-macbox-gdk")
        ox_p = proj_by_id.get("0xjohnny-halfwave-metal")
        srt_mw_d = resolve_active_mw_scores(srt_p, mac_tests, meta=meta, as_of_day=as_of_day)[0] if srt_p else p_mw
        ox_mw_d = resolve_active_mw_scores(ox_p, mac_tests, meta=meta, as_of_day=as_of_day)[0] if ox_p else p_mw
        srt_mw = f"{srt_mw_d['score']:.1f} {srt_mw_d['grade']}"
        ox_mw = f"{ox_mw_d['score']:.1f} {ox_mw_d['grade']}"
        page_title = "MacBox GDK Benchmarks | srt54558 vs 0xjohnny on Mac"
        page_desc = (
            f"Compare srt54558 ({srt_mw}) vs 0xjohnny ({ox_mw}) MacBox GDK forks on Apple Silicon: "
            f"{len(hub_tests)} audited native FPS runs, RAM floors & repo links."
        )
    else:
        page_title = f"{hub['short']} | {p_mw['score']:.1f} {p_mw['grade']} Mac FPS & Setup"
        page_desc = (
            f"Explore {len(hub_tests)} audited {hub['short']} benchmarks on Apple Silicon "
            f"({mw_lbl} {p_mw['score']:.1f} {p_mw['grade']}), native FPS, RAM floors & setup."
        )
    _assert_seo_bounds(page_title, page_desc, f"ports/{slug}")

    if best_ver_detail:
        verdict_fps_phrase = (
            f"Top verified native run: <strong>{html.escape(best_ver_detail['fps_txt'])}</strong> on "
            f"{html.escape(best_ver_detail['mac'])} ({best_ver_detail['ram_gb']} GB, <code>{html.escape(best_ver_detail['id'])}</code>)"
        )
    else:
        verdict_fps_phrase = "No independent verified native FPS run logged yet"

    verdict_extra = ""
    if slug == "florida-driving-sim":
        verdict_extra = " Hosted on Codeberg (not GitHub); Native ARM64 CrossArchitecture runs on macOS 27+ with Rosetta 2 fallback on macOS 26."
    elif slug == "vodka-macos":
        verdict_extra = " Also searched as <strong>macos-vodka</strong>; independent macOS D3DMetal 4.0b4 port (separate from discontinued PC skuza-oss/vodka). Best on 24 GB+ Macs."
    elif slug == "winmac":
        verdict_extra = f" Includes the resolved 16-24 GB Metal 4 residency fix (<a href=\"#issue-538\">#538 / #546</a>) in {html.escape(primary_ver)}."
    elif slug == "baremetalvi":
        verdict_extra = " Runs Pure ARM64 AOT + Direct Metal with zero Wine, zero Rosetta 2, and ~9.4-9.6 GB baseline wired RAM."

    verdict_capsule_html = (
        f'<section class="verdict-capsule" id="verdict" aria-label="Answer-first summary">'
        f'<div class="verdict-kicker">VERDICT · REVIEWED {html.escape(reviewed_date)}</div>'
        f'<p><strong>{html.escape(primary["name"])}</strong> ({html.escape(primary_ver)}) scores '
        f'<strong>{html.escape(mw_lbl)} {p_mw["score"]:.1f}/100 ({html.escape(p_mw["grade"])})</strong> across '
        f'{len(hub_tests)} audited runs ({len(verified_tests)} Verified). {verdict_fps_phrase} '
        f'(native rendered frames only, zero Frame Gen). Official repository: '
        f'<a href="{html.escape(primary["url"])}" target="_blank" rel="noopener noreferrer" data-mw-kpi="out:{primary_kpi_slug}">{html.escape(primary["repo"])}</a>.'
        f'{verdict_extra}</p>'
        f'</section>'
    )

    mw_badge_tag, _mw_badge_col = _project_badge_tag_color(primary)
    mw_badge_lbl = mw_lbl
    mw_badge_val = f"{p_mw['score']:.1f} {p_mw['grade']} · {mw_badge_tag}"
    mw_badge_w = _badge_svg_width(mw_badge_lbl, mw_badge_val)
    mw_badge_rel = f"../../badges/mw-{primary['id']}.svg"
    mw_badge_abs = f"{site_root}/badges/mw-{primary['id']}.svg"
    mw_badge_md = f"[![MetalWatch VI]({mw_badge_abs})]({canonical})"
    badge_box_html = (
        f'<div class="mw-badge-box" aria-label="Embed live MW-Score badge">'
        f'<div class="verdict-kicker" style="margin-bottom:0">EMBED LIVE {html.escape(mw_lbl_up)} BADGE (FOR MAINTAINERS)</div>'
        f'<div class="mw-badge-row">'
        f'<img src="{html.escape(mw_badge_rel)}" alt="{html.escape(mw_lbl)}: {html.escape(mw_badge_val)}" width="{mw_badge_w}" height="20">'
        f'<code class="mw-badge-code">{html.escape(mw_badge_md)}</code>'
        f'<button type="button" class="rc-btn mw-badge-copy" data-copy="{html.escape(mw_badge_md)}" data-mw-kpi="badge:{html.escape(slug)}">Copy Markdown</button>'
        f'</div>'
        f'</div>'
    )

    def _score_formula(p):
        sc = p.get("scoring") or {}
        if sc.get("playable") is True:
            bd = score_breakdown(p)
            is_sr_cap = (not p.get("archived")) and p.get("verification") == "Self-reported"
            perf_part = "0.0 FPS (unverified)" if is_sr_cap else f"{bd['perf']:.2f} FPS"
            return (
                f"50.0 Base + {bd['story']:.2f} Story + {bd['rendering']:.2f} Rendering "
                f"+ {perf_part} + {bd['stability']:.2f} Stability = {bd['total']:.1f}%"
            )
        return str(p.get("milestone") or "Tracked pre-playable build")

    overview_cards = []
    for p in hub_projects:
        ver_cls = "verified" if p.get("verification") == "Verified" else "warn"
        works_items = "".join(f"<li>{html.escape(str(w))}</li>" for w in (p.get("works") or [])[:3])
        block_items = "".join(f"<li>{html.escape(str(b))}</li>" for b in (p.get("blocking") or [])[:2])
        works_block = (
            f'<div style="margin-top:8px"><strong style="font-size:0.82rem;color:var(--text-2)">What works:</strong>'
            f'<ul style="margin:4px 0 0 18px;padding:0;font-size:0.86rem;color:var(--text-2);line-height:1.45">{works_items}</ul></div>'
            if works_items else ""
        )
        block_block = (
            f'<div style="margin-top:8px"><strong style="font-size:0.82rem;color:var(--text-2)">Open blockers:</strong>'
            f'<ul style="margin:4px 0 0 18px;padding:0;font-size:0.86rem;color:var(--text-3);line-height:1.45">{block_items}</ul></div>'
            if block_items else ""
        )
        mw_card, _ = resolve_active_mw_scores(p, mac_tests, meta=meta, as_of_day=as_of_day)
        mw_v22_card = (
            compute_mw_score_v22_beta(p, mac_tests, as_of_day=as_of_day)
            if str((meta or {}).get("mw_score_beta") or "").strip().lower() == "v22"
            else None
        )
        v22_hub_html = ""
        if mw_v22_card and mw_v22_card.get("playable"):
            b22 = mw_v22_card["breakdown"]
            c22 = mw_v22_card["coverage"]
            a22 = mw_v22_card["axes"]
            h22 = mw_v22_card.get("readiness_hints") or []
            ui_en_hub = load_json("i18n/ui.json").get("en") or {}
            hub_climb = compute_mw_climb_tips(p, mw_card, lambda k, _u=ui_en_hub: _u.get(k, k))
            climb_hub_bit = (
                f'<br><strong>v2.1 Live Climb Tips:</strong> {html.escape(" · ".join(hub_climb[:2]))}'
                if hub_climb else ""
            )
            ready_hub_bit = (
                f'<br><strong>v2.2 Ready:</strong> {html.escape(" · ".join(h22))}'
                if h22 else ""
            )
            v22_hub_html = (
                f'<div class="rc-v22-box" style="margin-top:8px">'
                f'<strong>MW-Score v2.2 Preview (Target Jan 15): {mw_v22_card["score"]:.1f} {html.escape(mw_v22_card["grade"])}</strong> · '
                f'P1 {b22["perf"]:.1f}/24 · P2 {b22["visuals"]:.1f}/14 · P3 {b22["stability"]:.1f}/12 · '
                f'P4 {b22["breadth"]:.1f}/10 · P5 {b22["arch"]:.1f}/6 · P6 {b22["accessibility"]:.1f}/4<br>'
                f'<strong>Coverage:</strong> {html.escape(c22["tier"])} ({html.escape(c22["label"])}) · '
                f'<strong>Air/16 GB:</strong> {html.escape(a22["air_16gb"])} · '
                f'<strong>FG/ANE:</strong> {html.escape(a22["fg_ane_pacing"])} · '
                f'<strong>Post-Rosetta:</strong> {html.escape(a22["post_rosetta"])}'
                f'{climb_hub_bit}{ready_hub_bit}'
                f'</div>'
            )
        kpi_slug = _kpi_port_slug(p["id"], top_kpi_ids)
        overview_cards.append(
            f'<article class="pb-card">'
            f'<div class="pb-card-head">'
            f'<h3 class="pb-card-title">{html.escape(p["name"])}</h3>'
            f'<span class="pill {ver_cls} mt-pill">MW {mw_card["score"]:.1f} {html.escape(mw_card["grade"])} · {html.escape(p["verification"])}</span>'
            f'</div>'
            f'<p class="pb-card-desc"><strong>{html.escape(str(p.get("milestone") or ""))}</strong></p>'
            f'<p class="pb-card-desc" data-nosnippet style="font-family:var(--font-mono);font-size:0.78rem;color:var(--text-3)">{html.escape(_score_formula(p))}</p>'
            f'{v22_hub_html}'
            f'<p class="pb-card-desc" style="font-size:0.82rem;color:var(--text-3)">{html.escape(str(p.get("stats_line") or ""))}</p>'
            f'{works_block}'
            f'{block_block}'
            f'<div style="margin-top:10px;display:flex;flex-wrap:wrap;gap:10px;font-size:0.84rem">'
            f'<a class="mt-src" href="../../#proj-{html.escape(p["id"])}">Tracker Card →</a>'
            f'<a class="mt-src" href="{html.escape(p["url"])}" target="_blank" rel="noopener noreferrer" data-mw-kpi="out:{kpi_slug}">{html.escape(repo_host_label(p.get("url")))}</a>'
            f'</div>'
            f'</article>'
        )
    if slug == "winmac":
        tracked_lch_card_txt = f"Tracked launcher versions: {americas_lbl} · {winmac_lbl}."
        tracked_lch_faq_txt = f"Tracked launcher versions: {americas_lbl} and {winmac_lbl}."
    elif slug == "florida-driving-sim":
        tracked_lch_card_txt = f"Distributed directly on Codeberg ({primary_ver}); not bundled inside {americas_lbl}."
        tracked_lch_faq_txt = f"Distributed directly on Codeberg ({primary_ver}) as a standalone SwiftUI app."
    else:
        tracked_lch_card_txt = f"Tracked launcher version: {americas_lbl}."
        tracked_lch_faq_txt = f"Tracked launcher version: {americas_lbl}."
    hub_ram_guidance = hub["ram_guidance"] + (f" {active_uma_warning_text(hub_projects)}" if slug == "winmac" else "")
    launcher_card = (
        f'<article class="pb-card">'
        f'<div class="pb-card-head">'
        f'<h3 class="pb-card-title">RAM Floor &amp; Setup Path</h3>'
        f'<span class="pill mt-pill">Setup</span>'
        f'</div>'
        f'<p class="pb-card-desc"><strong>RAM guidance:</strong> {html.escape(hub_ram_guidance)}</p>'
        f'<p class="pb-card-desc"><strong>Setup &amp; launcher:</strong> {html.escape(hub["launcher_note"])}</p>'
        f'<p class="pb-card-desc" style="font-size:0.82rem;color:var(--text-3)">{html.escape(tracked_lch_card_txt)}</p>'
        f'<div style="margin-top:10px;display:flex;flex-wrap:wrap;gap:10px;font-size:0.84rem">'
        f'<a class="mt-src" href="../../#mac-launcher">Launcher Guide →</a>'
        f'<a class="mt-src" href="../../16gb/">16 GB Guide →</a>'
        f'</div>'
        f'</article>'
    )
    overview_html = "".join(overview_cards) + launcher_card

    special_section_html = ""
    if slug == "winmac":
        special_section_html = (
            '<section class="section-block" id="issue-538">'
            '<div class="sec-head"><div>'
            '<div class="micro-kicker">RESOLVED REGRESSION NOTE · METAL 4 RESIDENCY</div>'
            '<h2 class="sec-title">Issue #538 (16-24 GB Metal 4 Residency) &amp; #546 Fix in v0.1.16+</h2>'
            '</div></div>'
            '<div class="pb-grid">'
            '<article class="pb-card">'
            '<div class="pb-card-head"><h3 class="pb-card-title">What #538 Reported</h3><span class="pill verified mt-pill">Impact Resolved</span></div>'
            '<p class="pb-card-desc">GitHub issue <a class="mt-src" href="https://github.com/sahib453/WinMac/issues/538" target="_blank" rel="noopener noreferrer">sahib453/WinMac#538</a> tracked elevated GPU frame time on 16-24 GB Macs under Metal 4 residency attachment.</p>'
            '</article>'
            '<article class="pb-card">'
            '<div class="pb-card-head"><h3 class="pb-card-title">Resolution via #546 (v0.1.16+)</h3><span class="pill native mt-pill">0.0 Active Penalty</span></div>'
            f'<p class="pb-card-desc">PR <code>#546</code> merged on Dec 24 (<code>2b186a6</code>) and shipped in tagged <code>v0.1.16</code> (<code>7f643b4</code>) through current <code>{html.escape(primary_ver)}</code>, restoring 16-24 GB Metal 4 residency detach (-26.8% GPU frame time, 45.1 -&gt; 33.0 ms on 16 GB M5 Air). Issue #538 stays open upstream for tracking, while MetalWatch VI marks its live impact resolved with zero active score penalty.</p>'
            '</article>'
            '</div>'
            '</section>'
        )
    elif slug == "florida-driving-sim":
        fds_16_runs = [r for r in hub_tests if r.get("status") == "Verified" and not is_regression(r) and int(r.get("ram_gb") or 0) == 16]
        fds_16_rows = "".join(
            f'<tr>'
            f'<td class="hw-chip-name">{html.escape(r["mac"])}</td>'
            f'<td class="num-cell">{int(r["ram_gb"])} GB</td>'
            f'<td class="mt-fps"><div>{html.escape(r["fps_label"])}</div><div class="mt-prof">{html.escape(r["profile"])}</div></td>'
            f'<td><code>{html.escape(str(r.get("build_ref") or primary_ver))}</code></td>'
            f'<td><code>{html.escape(r["id"])}</code> · <a class="mt-src" href="{html.escape(r["source_url"])}" target="_blank" rel="noopener noreferrer">{html.escape(r["source_label"])} ↗</a></td>'
            f'</tr>'
            for r in fds_16_runs
        )
        special_section_html = (
            '<section class="section-block" id="16gb">'
            '<div class="sec-head"><div>'
            '<div class="micro-kicker">CODEBERG PROVENANCE · CROSSARCHITECTURE · 16 GB EVIDENCE</div>'
            '<h2 class="sec-title">Codeberg Provenance, CrossArch vs Rosetta 2 &amp; Verified 16 GB Runs</h2>'
            '</div></div>'
            '<div class="pb-grid" style="margin-bottom:16px">'
            '<article class="pb-card">'
            '<div class="pb-card-head"><h3 class="pb-card-title">Clean-Room Provenance: Codeberg vs GitHub</h3><span class="pill hybrid mt-pill">Codeberg Canonical</span></div>'
            '<p class="pb-card-desc">MetalWatch VI is an independent tracker not affiliated with the author. The canonical open-source GPL-3.0 Rust repository lives on Codeberg at <code>codeberg.org/RobinWithoutBatman/florida-driving-sim</code> (separate from unrelated or community GitHub mirrors/forks).</p>'
            '</article>'
            '<article class="pb-card">'
            '<div class="pb-card-head"><h3 class="pb-card-title">Native ARM64 CrossArch (macOS 27+) vs Rosetta 2 (macOS 26)</h3><span class="pill arm64 mt-pill">Dual Runtime</span></div>'
            '<p class="pb-card-desc">On <strong>macOS 27+</strong>, Florida Driving Sim runs via Native ARM64 CrossArchitecture (with ARM64 mod hooks &amp; controllers in <code>v0.10.6</code>). On <strong>macOS 26</strong>, it retains a Rosetta 2 fallback path verified on M2 Air 16 GB (<code>mt-218</code>) and M3 Ultra (<code>mt-214</code>).</p>'
            '</article>'
            '</div>'
            '<div class="hw-table-wrap">'
            '<table class="hw-table">'
            '<caption>Verified 16 GB Apple Silicon runs for Florida Driving Sim (native FPS only, zero Frame Gen). Note: M1-M6 Verified coverage means every chip family has at least one audited run, not that every chip generation has a 16 GB run (M1 runs are 32 GB so far).</caption>'
            '<thead><tr>'
            '<th scope="col">Mac / Chip</th><th scope="col">RAM (GB)</th><th scope="col">Verified Native FPS</th><th scope="col">Build</th><th scope="col">Audited Run ID &amp; Proof</th>'
            '</tr></thead>'
            f'<tbody>{fds_16_rows}</tbody>'
            '</table>'
            '</div>'
            '<div class="hero-pills" style="margin-top:12px;margin-bottom:0">'
            '<a class="hero-cta" href="../winmac/">Compare vs WinMac Hub →</a>'
            '<a class="hero-cta" href="../../compare/">Full Port Comparison →</a>'
            '<a class="hero-cta" href="../../16gb/#m6-16gb">All 16 GB Benchmarks →</a>'
            '<a class="hero-cta" href="../../bench/">Analyze Your Log →</a>'
            '</div>'
            '</section>'
        )
    elif slug == "vodka-macos":
        special_section_html = (
            '<section class="section-block" id="vs-americas-launcher">'
            '<div class="sec-head"><div>'
            '<div class="micro-kicker">PROVENANCE · ENDURANCE · STANDALONE VS LAUNCHER</div>'
            '<h2 class="sec-title">vodka-macos (macos-vodka): Provenance, 24 GB+ Endurance &amp; vs Americas Launcher</h2>'
            '</div></div>'
            '<div class="pb-grid">'
            '<article class="pb-card">'
            '<div class="pb-card-head"><h3 class="pb-card-title">Clean Provenance (Also Searched as macos-vodka)</h3><span class="pill fast mt-pill">GitHub Live</span></div>'
            '<p class="pb-card-desc"><code>mathiash98/vodka-macos</code> (often searched as <strong>macos-vodka</strong>) is an independent macOS Apple Silicon port using Wine + <strong>D3DMetal 4.0b4</strong> (<strong>Metal 3 default</strong>; forcing <code>D3DM_MTL4=1</code> triggers M4 Max HW RT crashes in <code>#2</code>/<code>#14</code>). It is completely separate from discontinued Windows PC <code>skuza-oss/vodka</code> and PC continuations <code>vodka-continued</code> / <code>Anachronic</code>.</p>'
            '</article>'
            '<article class="pb-card">'
            '<div class="pb-card-head"><h3 class="pb-card-title">Multi-Hour Endurance &amp; 16 GB Caveat (#40)</h3><span class="pill verified mt-pill">24 GB+ Floor</span></div>'
            '<p class="pb-card-desc">Leads multi-hour stability on 24 GB+ Macs: 78m crash-free on M4 Max 128 GB (<code>mt-112</code>), 80m ultrawide on M5 Pro 48 GB (<code>mt-156</code>), 30.0 med / 29.9 avg on Mac Studio M5 Max 64 GB (<code>mt-182</code>), and 5h crash-free CrossArch on M4 Pro 48 GB (<code>#61</code>). On 16 GB Macs, <code>#40</code> confirms <code>--low-memory</code> drops GPU memory to 7.8 GiB (DXGI 11.8 GiB) while total RAM still hits 18.5/16 GiB.</p>'
            '</article>'
            '<article class="pb-card">'
            '<div class="pb-card-head"><h3 class="pb-card-title">Standalone vodka-macos</h3><span class="pill mt-pill">CLI / Direct Repo</span></div>'
            '<p class="pb-card-desc">Best if you already run CrossOver + GPTK/D3DMetal 4.0b4, want direct <code>mathiash98/vodka-macos</code> main commits, custom CLI flags, or local testing without a wrapper frontend.</p>'
            '</article>'
            '<article class="pb-card">'
            f'<div class="pb-card-head"><h3 class="pb-card-title">Managed Inside {html.escape(americas_lbl)}</h3><span class="pill hybrid mt-pill">GUI Multi-Runner</span></div>'
            f'<p class="pb-card-desc">Best if you want 1-click GUI setup alongside WinMac, MacBox GDK, and BareMetalVI: adds live {html.escape(mw_lbl)} runner sorting, isolated per-runner <code>.dll</code>/<code>.asi</code> Mods toggles, shared saves, and per-runner shader-cache clearing. See <a class="mt-src" href="../../fixes/#americas-launcher-macos">Americas Launcher Guide →</a> or <a class="mt-src" href="../../compare/#launchers">Compare Launchers →</a>.</p>'
            '</article>'
            '</div>'
            '</section>'
        )

    chip_rows_list = []
    for ck in CHIP_HUBS:
        fam_runs = [r for r in hub_tests if str(r.get("family") or "").lower() == ck]
        if not fam_runs:
            chip_rows_list.append(
                f'<tr>'
                f'<td><a class="hw-chip-name" href="../../{ck}/" style="text-decoration:none">Apple {ck.upper()} →</a></td>'
                f'<td class="num-cell">0</td>'
                f'<td class="num-cell">0</td>'
                f'<td class="mt-fps"><div style="color:var(--text-3)">0 audited runs</div></td>'
                f'<td style="color:var(--text-3)">No audited runs yet</td>'
                f'</tr>'
            )
            continue
        fam_verified = [r for r in fam_runs if r.get("status") == "Verified"]
        fam_best = next((r for r in fam_runs if not is_regression(r)), fam_runs[0])
        fam_ver_cls = "verified" if fam_best.get("status") == "Verified" else "warn"
        chip_rows_list.append(
            f'<tr>'
            f'<td><a class="hw-chip-name" href="../../{ck}/" style="text-decoration:none">Apple {ck.upper()} →</a></td>'
            f'<td class="num-cell">{len(fam_runs)}</td>'
            f'<td class="num-cell">{len(fam_verified)}</td>'
            f'<td class="mt-fps"><div>{html.escape(str(fam_best.get("fps_label") or ""))}</div><div class="mt-prof">{html.escape(str(fam_best.get("profile") or ""))}</div></td>'
            f'<td>{html.escape(str(fam_best.get("mac") or ""))} · {int(fam_best.get("ram_gb") or 0)} GB · <span class="pill {fam_ver_cls} mt-pill">{html.escape(str(fam_best.get("status") or ""))}</span></td>'
            f'</tr>'
        )
    by_chip_rows = "".join(chip_rows_list) if chip_rows_list else (
        '<tr><td colspan="5" style="text-align:center;padding:18px;color:var(--text-3)">No Apple M1-M6 runs audited for this hub yet.</td></tr>'
    )

    if hub_tests:
        mt_rows = "".join(
            f'<tr>'
            f'<td class="hw-chip-name">{html.escape(r["mac"])}</td>'
            f'<td class="num-cell">{int(r["ram_gb"])} GB</td>'
            f'<td class="mt-proj">{html.escape(r["project"])}</td>'
            f'<td><span class="pill {"native" if r["track"] == "native" else ("hybrid" if r["track"] == "hybrid" else "fast")} mt-pill">'
            f'{"Pure ARM64" if r["track"] == "native" else ("Hybrid Metal" if r["track"] == "hybrid" else "D3DMetal")}</span></td>'
            f'<td class="mt-fps"><div>{html.escape(r["fps_label"])}</div><div class="mt-prof">{html.escape(r["profile"])}</div></td>'
            f'<td><span class="pill {"verified" if r["status"] == "Verified" else "warn"} mt-pill">{html.escape(r["status"])}</span></td>'
            f'<td class="mt-notes"><div class="mt-note-txt" role="button" tabindex="0" aria-expanded="false" title="Click to expand/collapse">{html.escape(r["notes"])}</div><button type="button" class="mt-note-btn" aria-expanded="false" data-more="Show note +" data-less="Hide note -">Show note +</button></td>'
            f'<td><a class="mt-src" href="{html.escape(r["source_url"])}" target="_blank" rel="noopener noreferrer">{html.escape(r["source_label"])} ↗</a></td>'
            f'</tr>'
            for r in hub_tests
        )
    else:
        mt_rows = f'<tr><td colspan="8" style="text-align:center;padding:22px;color:var(--text-3)">No audited {html.escape(hub["short"])} benchmarks published yet - submit yours via GitHub.</td></tr>'

    guides_raw = (playbook or {}).get("guides") or []
    guides_by_slug = {}
    if isinstance(guides_raw, list):
        for g in guides_raw:
            if isinstance(g, dict) and g.get("slug"):
                guides_by_slug[g["slug"]] = g
    blueprint_cards = []
    for b_slug in hub["blueprints"]:
        g = guides_by_slug.get(b_slug)
        if not g:
            continue
        g_title = str(g.get("title") or b_slug)
        blueprint_cards.append(
            f'<article class="pb-card">'
            f'<div class="pb-card-head">'
            f'<h3 class="pb-card-title">{html.escape(g_title)}</h3>'
            f'<span class="pb-card-meta">Blueprint</span>'
            f'</div>'
            f'<p class="pb-card-desc"><a class="mt-src" href="../../playbook/guides/{html.escape(b_slug)}/">Read Engineering Guide →</a></p>'
            f'</article>'
        )
    blueprints_html = "".join(blueprint_cards)

    other_hubs = [h for h in FLAGSHIP_PORT_HUBS if h["slug"] != slug]
    other_hubs_txt = ", ".join(f"{h['short']} ({site_root}/ports/{h['slug']}/)" for h in other_hubs)
    best_ver_faq_txt = (
        f"{best_ver_detail['fps_txt']} on {best_ver_detail['mac']} ({best_ver_detail['ram_gb']} GB, {best_ver_detail['id']})"
        if best_ver_detail else best_mt_txt
    )
    if slug == "florida-driving-sim":
        faq_items = [
            (
                "Where is the official Florida Driving Sim repository and how does it run on macOS?",
                f"The canonical open-source GPL-3.0 Rust repository is hosted on Codeberg at codeberg.org/RobinWithoutBatman/florida-driving-sim (distinct from GitHub mirrors). Current build {primary_ver} holds {mw_lbl} {p_mw['score']:.1f}/100 ({p_mw['grade']}) and uses Native ARM64 CrossArchitecture on macOS 27+ with a Rosetta 2 fallback on macOS 26.",
            ),
            (
                "How does Florida Driving Sim perform on 16 GB Macs and M1-M6 Apple Silicon?",
                f"Top verified native run is {best_ver_faq_txt} (zero Frame Gen). Verified 16 GB runs include 26.2 med on M6 16 GB (mt-205), 19.4 med on M5 16 GB (mt-220), 16.3 med on M4 16 GB (mt-221), 11.1 med on M3 Air 16 GB (mt-213), and 8.6 med on M2 Air 16 GB (mt-218). M1-M6 coverage means every chip family has audited runs, though M1 runs so far are 32 GB.",
            ),
            (
                "How does Florida Driving Sim compare to WinMac and other Apple Silicon ports?",
                f"Florida Driving Sim ships as a standalone Rust SwiftUI app with a built-in SHA-256 updater, hardware Metal RT, and FSR 4 Lite. Compare it directly against sibling hubs: {other_hubs_txt}.",
            ),
        ]
    elif slug == "vodka-macos":
        faq_items = [
            (
                "Is vodka-macos (macos-vodka) related to discontinued PC skuza-oss/vodka?",
                f"No. mathiash98/vodka-macos (also searched as macos-vodka) is an active, independent GitHub port for Apple Silicon using Wine + D3DMetal 4.0b4 (Metal 3 default). It is separate from discontinued Windows PC skuza-oss/vodka and PC continuations vodka-continued or Anachronic.",
            ),
            (
                "What native FPS and unified RAM floor does vodka-macos require?",
                f"vodka-macos holds {mw_lbl} {p_mw['score']:.1f}/100 ({p_mw['grade']}), with a top verified native run of {best_ver_faq_txt} (zero Frame Gen) and multi-hour crash-free endurance on 24 GB+ Macs. On 16 GB Macs, upstream #40 shows --low-memory cuts GPU memory to 7.8 GiB while total RAM still reaches 18.5/16 GiB.",
            ),
            (
                "Should I run vodka-macos standalone or inside Americas Launcher MacOS?",
                f"Run vodka-macos standalone from mathiash98/vodka-macos if you prefer direct main commits and CrossOver/GPTK CLI flags. Use {americas_lbl} if you want 1-click GUI installation, isolated per-runner Mods, shared saves across runners, and per-runner shader-cache clearing.",
            ),
        ]
    elif slug == "winmac":
        faq_items = [
            (
                f"What is WinMac (sahib453)'s current {mw_lbl} and best verified native FPS?",
                f"WinMac ({primary_ver}) holds {mw_lbl} {p_mw['score']:.1f}/100 ({p_mw['grade']}, {p_ver}) across {len(hub_tests)} audited runs ({len(verified_tests)} Verified). Top verified native run is {best_ver_faq_txt} (zero Frame Gen).",
            ),
            (
                "Is WinMac issue #538 fixed for 16-24 GB Macs on Metal 4?",
                f"Yes. PR #546 shipped in tagged v0.1.16 (7f643b4) and all subsequent releases through {primary_ver}, restoring 16-24 GB Metal 4 residency detach (-26.8% GPU time on 16 GB M5 Air). Best audited <=18 GB run for WinMac: {best_16_txt}.",
            ),
            (
                "How do I install WinMac and compare it with sibling ports?",
                f"{hub['launcher_note']} {tracked_lch_faq_txt} Compare sibling flagship hubs: {other_hubs_txt}.",
            ),
        ]
    else:
        faq_items = [
            (
                f"What is {hub['title_name']}'s current {mw_lbl} and top verified native FPS?",
                f"The primary tracked build ({primary['name']}, {primary_ver}) holds {mw_lbl} {p_mw['score']:.1f}/100 ({p_mw['grade']}, {p_ver}) across {len(hub_tests)} audited runs ({len(verified_tests)} Verified). Top verified native run: {best_ver_faq_txt} (zero Frame Gen).",
            ),
            (
                f"How much unified RAM does {hub['short']} need on Apple Silicon?",
                f"{hub_ram_guidance} Best audited <=18 GB run for this hub: {best_16_txt}.",
            ),
            (
                f"How do I install {hub['short']} and compare sibling hubs?",
                f"{hub['launcher_note']} {tracked_lch_faq_txt} Compare sibling flagship hubs: {other_hubs_txt}.",
            ),
        ]
    faq_blocks = "".join(
        f'<details class="faq-item"><summary class="faq-summary"><h3 class="faq-q">{html.escape(q)}</h3><span class="faq-chev" aria-hidden="true">+</span></summary>'
        f'<div class="faq-a"><p>{html.escape(a)}</p></div></details>'
        for q, a in faq_items
    )

    sibling_hub_pills = "".join(
        f'<a class="mc-hub-pill {"active" if h["slug"] == slug else ""}" href="{"./" if h["slug"] == slug else "../" + h["slug"] + "/"}">{html.escape(h["short"])}</a>'
        for h in FLAGSHIP_PORT_HUBS
    )
    sibling_links = (
        '<a class="mc-hub-pill" href="../../compare/">Compare</a>'
        '<a class="mc-hub-pill" href="../../16gb/">16 GB</a>'
        '<a class="mc-hub-pill" href="../../fixes/">Fixes</a>'
        + sibling_hub_pills
        + '<a class="mc-hub-pill" href="../../">All</a>'
    )

    date_pub = meta.get("date_published_utc") or meta["last_updated_utc"]
    primary_img = _primary_image_obj(site_root, img_size, page_title)
    jsonld = json.dumps(
        {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": ["WebPage", "TechArticle"],
                    "@id": f"{canonical}#webpage",
                    "url": canonical,
                    "name": page_title,
                    "headline": page_title,
                    "description": page_desc,
                    "inLanguage": "en",
                    "isPartOf": {"@id": f"{site_root}/#website"},
                    "primaryImageOfPage": primary_img,
                    "image": primary_img,
                    "thumbnailUrl": f"{site_root}/assets/miami-night.jpg",
                    "author": org_entity,
                    "publisher": org_entity,
                    "datePublished": date_pub,
                    "dateModified": meta["last_updated_utc"],
                    "about": {
                        "@type": "SoftwareSourceCode",
                        "name": primary["name"],
                        "version": primary_ver,
                        "codeRepository": primary["url"],
                        "runtimePlatform": "Apple Silicon ARM64 / macOS Metal 3-4",
                    },
                },
                {
                    "@type": "BreadcrumbList",
                    "itemListElement": [
                        {"@type": "ListItem", "position": 1, "name": "MetalWatch VI", "item": f"{site_root}/"},
                        {"@type": "ListItem", "position": 2, "name": "Compare Ports", "item": f"{site_root}/compare/"},
                        {"@type": "ListItem", "position": 3, "name": hub["crumb"], "item": canonical},
                    ],
                },
                {
                    "@type": "Dataset",
                    "@id": f"{canonical}#dataset",
                    "name": f"MetalWatch VI - {hub['title_name']} Audited Apple Silicon Benchmarks",
                    "description": page_desc,
                    "url": canonical,
                    "image": f"{site_root}/assets/miami-night.jpg",
                    "inLanguage": "en",
                    "dateModified": meta["last_updated_utc"],
                    "isAccessibleForFree": True,
                    "keywords": hub["keywords"],
                    "creator": org_entity,
                },
                {
                    "@type": "FAQPage",
                    "mainEntity": [
                        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                        for q, a in faq_items
                    ],
                },
            ],
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    chip_footer_links = "".join(f'<a href="../../{ck}/">{ck.upper()}</a>' for ck in CHIP_HUBS)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(page_title)}</title>
  <meta name="description" content="{html.escape(page_desc)}">
  <meta name="robots" content="index, follow, max-image-preview:large">
  <link rel="canonical" href="{canonical}">
  <link rel="alternate" type="text/plain" title="LLMs Guide" href="{html.escape(site_root)}/llms.txt">
  <meta name="theme-color" content="#0a0a10">
  <meta name="application-name" content="MetalWatch VI">
  <link rel="icon" href="../../favicon.ico?v=2" sizes="48x48">
  <link rel="icon" type="image/svg+xml" href="../../assets/favicon.svg?v=2">
  <link rel="icon" type="image/png" sizes="48x48" href="../../assets/favicon-48.png?v=2">
  <link rel="icon" type="image/png" sizes="96x96" href="../../assets/favicon-96.png?v=2">
  <link rel="icon" type="image/png" sizes="192x192" href="../../assets/favicon-192.png?v=2">
  <link rel="apple-touch-icon" sizes="180x180" href="../../assets/apple-touch-icon.png?v=2">
  <meta property="og:type" content="article">
  <meta property="og:site_name" content="MetalWatch VI">
  <meta property="og:title" content="{html.escape(page_title)}">
  <meta property="og:description" content="{html.escape(page_desc)}">
  <meta property="og:url" content="{canonical}">
  <meta property="og:image" content="{site_root}/assets/miami-night.jpg">
  <meta property="og:image:width" content="{img_w}">
  <meta property="og:image:height" content="{img_h}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{html.escape(page_title)}">
  <meta name="twitter:description" content="{html.escape(page_desc)}">
  <meta name="twitter:image" content="{site_root}/assets/miami-night.jpg">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../../style.css?v={css_ver}">
  <link rel="stylesheet" href="../../hubs.css?v={hubs_css_ver}">
  <script type="application/ld+json">{jsonld}</script>
  <script>try{{if(localStorage.getItem('mw-theme')==='light')document.documentElement.setAttribute('data-theme','light');}}catch(_){{}}</script>{analytics_tag}
</head>
<body>
  <a class="skip-link" href="#overview">Skip to port overview</a>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand-group">
        <a href="../../" class="brand">
          <svg class="brand-ring" viewBox="0 0 28 28" fill="none" aria-hidden="true">
            <defs><linearGradient id="logoGrad" x1="0" y1="0" x2="28" y2="28" gradientUnits="userSpaceOnUse"><stop offset="0%" stop-color="#8b5cf6"/><stop offset="52%" stop-color="#ec4899"/><stop offset="100%" stop-color="#fb923c"/></linearGradient></defs>
            <circle cx="14" cy="14" r="10.5" stroke="url(#logoGrad)" stroke-width="3.6" stroke-dasharray="52 14" stroke-linecap="round"/>
          </svg>
          <span>MetalWatch <span class="brand-vi">VI</span></span>
        </a>
        <nav class="nav-links" aria-label="Flagship port hub navigation">
          <a href="../../playbook/" class="nav-pb">Playbook</a>
          <a href="../../compare/">← Compare Ports</a>
          <a href="#benchmarks">Benchmarks ({len(hub_tests)})</a>
          <a href="#by-chip">By Chip</a>
          <a href="#blueprints">Lineage</a>
          <a href="#faq">FAQ</a>
        </nav>
      </div>
      <div class="topbar-right">
        <div class="mc-hubs">{sibling_links}</div>
      </div>
    </div>
    <nav class="mobile-nav" aria-label="Quick sections">
      <a href="../../playbook/" class="nav-pb">Playbook</a>
      <a href="../../compare/">← Compare Ports</a>
      <a href="#benchmarks">Benchmarks ({len(hub_tests)})</a>
      <a href="#by-chip">By Chip</a>
      <a href="#blueprints">Lineage</a>
      <a href="#faq">FAQ</a>
    </nav>
  </header>

  <main class="container main-wrap">
    <section class="hub-hero overall-card" style="margin-top:22px">
      <div class="hub-crumb"><a href="../../">MetalWatch VI</a> / <a href="../../compare/">Compare Ports</a> / {html.escape(hub["crumb"])}</div>
      <div class="micro-kicker">FLAGSHIP PORT HUB · CLEAN-ROOM AUDIT · UPDATED <time datetime="{html.escape(meta['last_updated_utc'])}">{html.escape(meta['last_updated_utc'])}</time></div>
      <h1 class="hub-h1">{html.escape(hub["h1"])}</h1>
      {verdict_capsule_html}
      <p class="rc-summary" style="margin-bottom:16px">{html.escape(primary_short)}</p>
      <div class="pill-row">
        <span class="pill {'verified' if p_ver == 'Verified' else 'warn'}">MW {p_mw["score"]:.1f} · Grade {html.escape(p_mw["grade"])}</span>
        <span class="pill" data-nosnippet>PortWatch {p_score:.1f}% {html.escape(p_ver)}</span>
        <span class="pill">{html.escape(hub["stack_label"])}</span>
        <span class="pill native">{len(hub_tests)} Audited Runs</span>
        <span class="pill verified">{len(verified_tests)} Verified</span>
      </div>
      <div class="hero-pills" style="margin-bottom:0">
        <a class="hero-cta glow" href="../../#proj-{html.escape(primary['id'])}">Full Tracker Card →</a>
        <a class="hero-cta" href="../../compare/">Compare All Ports →</a>
        <a class="hero-cta" href="../../16gb/">16 GB Guide →</a>
        <a class="hero-cta" href="../../bench/">Analyze Your Log →</a>
        <a class="hero-cta" href="{bench_issue}" target="_blank" rel="noopener noreferrer" data-mw-kpi="submit-benchmark">Submit Benchmark</a>
      </div>
      {badge_box_html}
    </section>

    {winmac_alert_html}

    {special_section_html}

    <section class="section-block" id="overview">
      <div class="sec-head"><div>
        <div class="micro-kicker">LIVE TRACKER BREAKDOWN · {html.escape(mw_lbl_up)}</div>
        <h2 class="sec-title">Tracked Build{'' if len(hub_projects) == 1 else 's'} &amp; Setup Overview</h2>
      </div></div>
      <div class="pb-grid">{overview_html}</div>
      <details class="tech-log-details" style="margin-top:14px">
        <summary class="tech-log-summary"><span>Full Technical Overview &amp; Commit Audit</span><span class="faq-chev" aria-hidden="true">+</span></summary>
        <div class="tech-log-body"><p class="rc-summary" style="margin:0">{html.escape(primary_full)}</p></div>
      </details>
    </section>

    <section class="section-block" id="by-chip">
      <div class="sec-head"><div>
        <div class="micro-kicker">AUTO-COMPUTED FROM AUDITED RUNS · APPLE SILICON FAMILIES</div>
        <h2 class="sec-title">Summary by Apple Chip (M1–M6)</h2>
      </div></div>
      <div class="hw-table-wrap">
        <table class="hw-table">
          <caption>{html.escape(hub["short"])} audited native FPS summary by Apple Silicon chip family (M1-M6, RAM in GB, native FPS only).</caption>
          <thead><tr>
            <th scope="col">Chip Family</th>
            <th scope="col">Audited Runs</th>
            <th scope="col">Verified Runs</th>
            <th scope="col">Best Observed Native FPS</th>
            <th scope="col">RAM (GB) &amp; Proof</th>
          </tr></thead>
          <tbody>{by_chip_rows}</tbody>
        </table>
      </div>
    </section>

    <section class="section-block" id="benchmarks">
      <div class="sec-head"><div>
        <div class="micro-kicker">AUDITED MEASUREMENTS · NATIVE FPS ONLY (NO FRAME GEN)</div>
        <h2 class="sec-title">{html.escape(hub["short"])} Benchmarks ({len(hub_tests)} runs)</h2>
      </div></div>
      <div class="hw-table-wrap">
        <table class="hw-table mt-table">
          <caption>All audited Apple Silicon runs for {html.escape(hub["short"])} (native rendered FPS only, unified RAM in GB).</caption>
          <thead><tr>
            <th scope="col">Mac / Chip</th><th scope="col">RAM (GB)</th><th scope="col">Project</th><th scope="col">Stack</th>
            <th scope="col">Native FPS</th><th scope="col">Verification</th><th scope="col">Observed Result</th><th scope="col">Proof</th>
          </tr></thead>
          <tbody>{mt_rows}</tbody>
        </table>
      </div>
    </section>

    <section class="section-block" id="blueprints">
      <div class="sec-head"><div>
        <div class="micro-kicker">ARCHITECTURE LINEAGE · ENGINEERING PLAYBOOK</div>
        <h2 class="sec-title">Matched Playbook Blueprints</h2>
      </div></div>
      <div class="pb-grid">{blueprints_html}</div>
    </section>

    <section class="section-block" id="faq">
      <div class="sec-head"><div>
        <div class="micro-kicker">FREQUENTLY ASKED QUESTIONS</div>
        <h2 class="sec-title">{html.escape(hub["short"])} FAQ</h2>
      </div></div>
      <div class="faq-list">{faq_blocks}</div>
    </section>
  </main>

  <footer class="site-footer">
    <div class="footer-inner">
      <div>{html.escape(meta["disclaimer"])}</div>
      <div class="footer-links">
        <a href="../../">Full Tracker (EN)</a>
        <a href="../../compare/">Compare</a>
        <a href="../../16gb/">16 GB</a>
        <a href="../../fixes/">Fixes</a>
        <a href="../../air-mod/">Air Mod</a>
        <a href="../../bench/">/bench/</a>
        <a href="../../playbook/">Playbook</a>
        {chip_footer_links}
        <a href="../../es/">ES</a><a href="../../fr/">FR</a><a href="../../de/">DE</a><a href="../../pt/">PT</a>
        <a href="../../api/v1/latest.json">API</a>
        <a href="../../latest.txt">latest.txt</a>
        <a href="{gh_url}" target="_blank" rel="noopener noreferrer">GitHub</a>
      </div>
    </div>
  </footer>
  <script>{FILE_LINKS_JS}{NOTE_TOGGLE_JS}{PORT_BADGE_COPY_JS}</script>
</body>
</html>
"""


def build_404_aliases(playbook=None):
    """Build closed, deterministic recovery alias list [from_path, to_path] for 404.html."""
    aliases = []
    seen = set()
    for g in (playbook or {}).get("guides") or []:
        slug = str((g or {}).get("slug") or "").strip()
        if not slug:
            continue
        dest = f"/playbook/guides/{slug}/"
        for src in (f"/guides/{slug}", f"/guides/{slug}/", f"/playbook/{slug}", f"/playbook/{slug}/"):
            if src not in seen:
                seen.add(src)
                aliases.append([src, dest])
    for ck in CHIP_HUBS:
        dest = f"/{ck}/"
        for src in (f"/chips/{ck}", f"/chips/{ck}/", f"/{ck}.html"):
            if src not in seen:
                seen.add(src)
                aliases.append([src, dest])
    return aliases


def build_404_html(meta, css_ver, playbook=None):
    gh_url = f'https://github.com/{meta["repo_slug"]}'
    site_root = str((meta or {}).get("site_url") or "https://metalwatch-vi.github.io/").rstrip("/")
    aliases_json = json.dumps(build_404_aliases(playbook), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    origin_json = json.dumps(site_root)
    router_js = (
        f"(function(){{try{{if(location.origin!=={origin_json})return;"
        f"var m=new Map({aliases_json});"
        "var t=m.get(location.pathname);"
        "if(t){var d=new URL(t,location.origin);location.replace(d.href);}"
        "}catch(_){}})();"
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <script>{router_js}</script>
  <base href="./">
  <script>if (/^https?:$/.test(location.protocol)) document.querySelector('base').href = '/';</script>
  <title>404 - Page Not Found | MetalWatch VI</title>
  <meta name="description" content="Page not found on MetalWatch VI. Jump to the Apple Silicon VI tracker, native FPS benchmarks, port comparison, fixes, or MacBook Air thermal mod.">
  <meta name="robots" content="noindex">
  <meta name="theme-color" content="#0a0a10">
  <meta name="application-name" content="MetalWatch VI">
  <meta property="og:site_name" content="MetalWatch VI">
  <link rel="alternate" type="text/plain" title="LLMs Guide" href="{html.escape(site_root)}/llms.txt">
  <link rel="icon" href="./favicon.ico?v=2" sizes="48x48">
  <link rel="icon" type="image/svg+xml" href="./assets/favicon.svg?v=2">
  <link rel="icon" type="image/png" sizes="48x48" href="./assets/favicon-48.png?v=2">
  <link rel="icon" type="image/png" sizes="96x96" href="./assets/favicon-96.png?v=2">
  <link rel="icon" type="image/png" sizes="192x192" href="./assets/favicon-192.png?v=2">
  <link rel="apple-touch-icon" sizes="180x180" href="./assets/apple-touch-icon.png?v=2">
  <link rel="stylesheet" href="./style.css?v={css_ver}">
  <script>try{{if(localStorage.getItem('mw-theme')==='light')document.documentElement.setAttribute('data-theme','light');}}catch(_){{}}</script>
</head>
<body>
  <main class="container" style="min-height:86vh;display:flex;align-items:center;justify-content:center;padding:48px 24px">
    <div class="overall-card" style="margin-top:0;max-width:650px;width:100%;text-align:center">
      <div class="micro-kicker">HTTP 404 · ROUTE NOT FOUND</div>
      <h1 class="giant-pct" style="margin:6px auto 12px">404</h1>
      <p class="rc-summary" style="margin-bottom:22px">This MetalWatch-VI URL does not exist. Jump to any localized Apple Silicon tracker edition or audited benchmark section:</p>
      <noscript><p class="rc-summary" style="margin-bottom:16px">JavaScript is disabled; choose a canonical tracker or Playbook route below.</p></noscript>
      <div class="hero-pills" style="justify-content:center;margin-bottom:14px">
        <a class="hero-cta glow" href="./">English (/)</a>
        <a class="hero-cta" href="./es/">Español (/es/)</a>
        <a class="hero-cta" href="./fr/">Français (/fr/)</a>
        <a class="hero-cta" href="./de/">Deutsch (/de/)</a>
        <a class="hero-cta" href="./pt/">Português (/pt/)</a>
      </div>
      <div class="hero-pills" style="justify-content:center;margin-bottom:0">
        <a class="mc-hub-pill" href="./#native-race">Native Metal Race</a>
        <a class="mc-hub-pill" href="./#mac-tests">Tested on Mac (M1–M6)</a>
        <a class="mc-hub-pill" href="./compare/">Compare Ports</a>
        <a class="mc-hub-pill" href="./16gb/">16 GB Guide</a>
        <a class="mc-hub-pill" href="./fixes/">Fixes</a>
        <a class="mc-hub-pill" href="./air-mod/">Air Mod</a>
        <a class="mc-hub-pill" href="./m1/">M1</a>
        <a class="mc-hub-pill" href="./m2/">M2</a>
        <a class="mc-hub-pill" href="./m3/">M3</a>
        <a class="mc-hub-pill" href="./m4/">M4</a>
        <a class="mc-hub-pill" href="./m5/">M5</a>
        <a class="mc-hub-pill" href="./m6/">M6</a>
        <a class="mc-hub-pill" href="./playbook/">Playbook</a>
        <a class="mc-hub-pill" href="./bench/">Log Analyzer</a>
        <a class="mc-hub-pill" href="./#hardware">Hardware Matrix</a>
        <a class="mc-hub-pill" href="{gh_url}" target="_blank" rel="noopener noreferrer">GitHub ↗</a>
      </div>
    </div>
  </main>
  <script>{FILE_LINKS_JS}</script>
</body>
</html>
"""


def build_robots_txt(site_root):
    return (
        "# MetalWatch-VI - Open technical compatibility tracker\n"
        "User-agent: *\n"
        "Allow: /\n\n"
        "User-agent: Googlebot\n"
        "Allow: /\n\n"
        "User-agent: Bingbot\n"
        "Allow: /\n\n"
        "User-agent: Applebot\n"
        "Allow: /\n\n"
        "User-agent: OAI-SearchBot\n"
        "Allow: /\n\n"
        "User-agent: PerplexityBot\n"
        "Allow: /\n\n"
        "User-agent: ChatGPT-User\n"
        "Allow: /\n\n"
        "User-agent: Claude-SearchBot\n"
        "Allow: /\n\n"
        "User-agent: Claude-User\n"
        "Allow: /\n\n"
        "User-agent: Applebot-Extended\n"
        "Allow: /\n\n"
        f"Sitemap: {site_root}/sitemap.xml\n"
    )




def _stack_tokens(stacks, extra_text=""):
    """Normalize arbitrary stack/repo strings into filterable canonical stack tokens."""
    blob = (" ".join(stacks or []) + " " + (extra_text or "")).lower()
    tokens = []
    if any(k in blob for k in ("arm64", "baremetalvi", "strongmetal", "vivid", "shitisix")):
        tokens.append("arm64")
    if any(k in blob for k in ("hybrid", "direct metal", "macbox", "forjavi", "metalvi")):
        tokens.append("hybrid")
    if any(k in blob for k in ("d3d12", "d3dmetal", "mullion", "vine", "betterxen", "3r1")):
        tokens.append("d3dmetal")
    if any(k in blob for k in ("moltenvk", "kosmickrisp", "anyps5", "ps5", "mach9")):
        tokens.append("mvk")
    if not tokens:
        tokens = ["arm64", "hybrid", "d3dmetal", "mvk"]
    return ",".join(tokens)


def render_guide_markdown(md_text):
    """Stdlib Markdown-to-HTML renderer for Deep Blueprints. Returns (body_html, toc_entries)."""
    code_re = re.compile(r"`([^`\n]+)`")
    link_re = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
    bold_re = re.compile(r"\*\*([^*]+)\*\*")
    italic_re = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")

    def format_inline(raw):
        tokens = []

        def _stash_code(m):
            tokens.append(f'<code class="inline-code">{html.escape(m.group(1))}</code>')
            return f"\x00C{len(tokens) - 1}\x00"

        staged = code_re.sub(_stash_code, raw)
        escaped = html.escape(staged)

        def _repl_link(m):
            ltxt, lurl = m.group(1), m.group(2)
            allowed = lurl.startswith(("http://", "https://", "/", "#", "./", "../"))
            if not allowed:
                return ltxt
            ext = ' target="_blank" rel="noopener noreferrer"' if lurl.startswith(("http://", "https://")) else ""
            return f'<a href="{lurl}"{ext}>{ltxt}</a>'

        escaped = link_re.sub(_repl_link, escaped)
        escaped = bold_re.sub(r"<strong>\1</strong>", escaped)
        escaped = italic_re.sub(r"<em>\1</em>", escaped)
        for idx, tok in enumerate(tokens):
            escaped = escaped.replace(f"\x00C{idx}\x00", tok)
        return escaped

    lines = (md_text or "").replace("\r\n", "\n").split("\n")
    out = []
    toc_entries = []
    used_ids = set()
    n = len(lines)
    i = 0

    def split_pipe_row(line_str):
        s = line_str.strip()
        if s.startswith("|"):
            s = s[1:]
        if s.endswith("|"):
            s = s[:-1]
        return [c.strip() for c in s.split("|")]

    sep_re = re.compile(r"^\s*\|?\s*:?-{3,}:?(?:\s*\|\s*:?-{3,}:?)*\s*\|?\s*$")
    hr_re = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
    heading_re = re.compile(r"^(#{2,4})\s+(.+?)\s*#*$")
    ul_re = re.compile(r"^\s*[-*]\s+(.+)$")
    ol_re = re.compile(r"^\s*\d+\.\s+(.+)$")

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            i += 1
            code_lines = []
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            out.append(f'<pre class="pb-md-pre"><code>{html.escape(chr(10).join(code_lines))}</code></pre>')
            continue

        # Headings ##, ###, ####
        hm = heading_re.match(stripped)
        if hm:
            lvl = len(hm.group(1))
            htext = hm.group(2).strip()
            base_slug = re.sub(r"[^a-z0-9]+", "-", htext.lower()).strip("-") or "section"
            anchor = base_slug
            suffix = 2
            while anchor in used_ids:
                anchor = f"{base_slug}-{suffix}"
                suffix += 1
            used_ids.add(anchor)
            if lvl in (2, 3):
                toc_entries.append((lvl, anchor, htext))
            out.append(f'<h{lvl} id="{html.escape(anchor)}">{format_inline(htext)}</h{lvl}>')
            i += 1
            continue

        # Horizontal rule
        if hr_re.match(stripped):
            out.append('<hr class="pb-md-hr">')
            i += 1
            continue

        # Pipe table
        if "|" in stripped and i + 1 < n and sep_re.match(lines[i + 1]):
            headers = split_pipe_row(stripped)
            i += 2
            body_rows = []
            while i < n and "|" in lines[i] and lines[i].strip():
                body_rows.append(split_pipe_row(lines[i]))
                i += 1
            th_html = "".join(f"<th scope=\"col\">{format_inline(h)}</th>" for h in headers)
            tr_html = "".join(
                "<tr>" + "".join(f"<td>{format_inline(c)}</td>" for c in row) + "</tr>"
                for row in body_rows
            )
            out.append(
                f'<div class="hw-table-wrap"><table class="hw-table">'
                f"<thead><tr>{th_html}</tr></thead><tbody>{tr_html}</tbody></table></div>"
            )
            continue

        # Blockquote
        if stripped.startswith(">"):
            q_lines = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(lines[i].strip()[1:].lstrip())
                i += 1
            q_html = "<br>".join(format_inline(ql) for ql in q_lines if ql)
            out.append(f'<blockquote class="pb-card-caveat">{q_html}</blockquote>')
            continue

        # Unordered list
        if ul_re.match(line):
            items = []
            while i < n:
                um = ul_re.match(lines[i])
                if not um:
                    break
                items.append(f"<li>{format_inline(um.group(1).strip())}</li>")
                i += 1
            out.append(f"<ul>{''.join(items)}</ul>")
            continue

        # Ordered list
        if ol_re.match(line):
            items = []
            while i < n:
                om = ol_re.match(lines[i])
                if not om:
                    break
                items.append(f"<li>{format_inline(om.group(1).strip())}</li>")
                i += 1
            out.append(f"<ol>{''.join(items)}</ol>")
            continue

        # Paragraph
        p_lines = []
        while i < n:
            cur = lines[i]
            cs = cur.strip()
            if (
                not cs
                or cs.startswith("```")
                or heading_re.match(cs)
                or hr_re.match(cs)
                or cs.startswith(">")
                or ul_re.match(cur)
                or ol_re.match(cur)
                or ("|" in cs and i + 1 < n and sep_re.match(lines[i + 1]))
            ):
                break
            p_lines.append(cs)
            i += 1
        if p_lines:
            out.append(f'<p>{format_inline(" ".join(p_lines))}</p>')
        else:
            i += 1

    return "\n".join(out), toc_entries


PLAYBOOK_COPY_JS = r"""
    async function copyTxt(txt, btn, orig) {
      let copied = false;
      try {
        await navigator.clipboard.writeText(txt);
        copied = true;
      } catch (_) {
        const ta = document.createElement('textarea');
        ta.value = txt;
        document.body.appendChild(ta);
        try {
          ta.select();
          copied = document.execCommand('copy');
        } catch (_) {
          // A local page can have both clipboard mechanisms disabled.
        } finally {
          ta.remove();
          btn.focus({ preventScroll: true });
        }
      }
      btn.textContent = copied ? 'Copied ✓' : 'Copy blocked';
      setTimeout(() => { btn.textContent = orig; }, 1800);
    }
"""


GUIDE_SEO_TITLES = {
    "mach-vm-uma": "Zero-Copy Guest Memory & UMA Budgets | MetalWatch VI",
    "shaders-air-agx": "Wave64 to Wave32, AIR Codegen & AGX Errata | MetalWatch VI",
    "rt-bvh-metalfx-denoised": "Metal HW RT, BVH & MetalFX Denoising | MetalWatch VI",
    "upscaling-nax-metalfx": "MetalFX 4, FSR 4 NAX & MTLTensor Upscaling | MetalWatch VI",
    "cpu-wall-hle-offloads": "Lock-Free Metal Recording, Descriptors & HLE | MetalWatch VI",
    "tbdr-pass-fusion": "TBDR Pass Fusion, Tile Limits & Barriers | MetalWatch VI",
    "darwin-io-tdp-runtime": "Darwin I/O, Fault Recovery, Audio & TDP | MetalWatch VI",
    "aot-hw-tso-post-rosetta": "Post-Rosetta Static AOT, HW TSO & ARM64 ABI | MetalWatch VI",
    "air-mtlb-archives": "In-Process AIR, MTLB & Pipeline Archives | MetalWatch VI",
    "darwin-scheduler-present": "Darwin Scheduling, Wine Exit & Split Present | MetalWatch VI",
    "residency-heaps-uma": "MTLResidencySet, Heaps & 16 GB UMA Budgets | MetalWatch VI",
    "metal4-sync-compute-tbdr": "Metal 4 Sync, Coherent Compute & Early-Z | MetalWatch VI",
    "zero-wine-jit-crossarch": "Zero-Wine Mast, ARM64EC JIT & Swift Fix | MetalWatch VI",
    "tbdr-tile-sizing-indirect-icb": "TBDR Tile Sizing, Indirect Barriers & ICBs | MetalWatch VI",
    "fg-ane-vrr-pacing": "Frame Gen, ANE XPC Offload & VRR Pacing | MetalWatch VI",
}


def _fit_guide_title(guide):
    slug = str(guide.get("slug") or "").strip()
    explicit = str(guide.get("seo_title") or "").strip()
    if explicit and len(explicit) <= 60:
        return explicit
    if slug in GUIDE_SEO_TITLES:
        return GUIDE_SEO_TITLES[slug]
    raw = str(guide.get("title") or slug).strip()
    if len(raw) <= 44:
        return f"{raw} | MetalWatch VI"
    if len(raw) <= 60:
        return raw
    base = re.sub(r"\s*\(v\d+(?:\.\d+)*\)\s*$", "", raw).strip()
    if len(base) <= 44:
        return f"{base} | MetalWatch VI"
    if len(base) <= 60:
        return base
    cut = base[:60].rsplit(" ", 1)[0].rstrip(" ,;:-&")
    return cut or base[:60]


def _fit_meta_desc(text, limit=155):
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(s) <= limit:
        return s
    head = s[:limit]
    sent_end = head.rfind(". ")
    if sent_end >= 80:
        return head[:sent_end + 1].strip()
    for sep in ("; ", ", "):
        pos = s[:limit - 1].rfind(sep)
        if pos >= 80:
            return s[:pos].rstrip(" ,;:-&") + "."
    cut = s[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:-&+")
    cut = re.sub(r"\b(?:and|or|with|for|of|to|in|on|at|via)\s*$", "", cut, flags=re.I).rstrip(" ,;:-&+")
    return (cut or s[:limit - 1]) + "."


def build_guide_html(guide, md_text, all_guides, playbook, meta, site_root, css_ver, img_size, pb_css_ver="", hubs_css_ver=""):
    slug = guide["slug"]
    pm = playbook["meta"]
    canonical = f"{site_root}/playbook/guides/{slug}/"
    raw_md_url = f"{site_root}/playbook/guides/{slug}.md"
    curl_cmd = f"curl -sL {raw_md_url}"
    gh_url = f'https://github.com/{meta["repo_slug"]}'
    img_w, img_h = img_size
    analytics_tag = build_analytics_tag(meta)

    body_html, toc_entries = render_guide_markdown(md_text)
    page_title = _fit_guide_title(guide)
    page_desc = _fit_meta_desc(guide.get("seo_description") or guide["summary"], limit=155)
    _assert_seo_bounds(page_title, page_desc, f"playbook/guides/{slug}", allow_engineering_pct=True)
    org_entity = _org_entity(site_root)

    def _fmt_toc_inline(raw_txt):
        return re.sub(r"`([^`]+)`", r"<code>\1</code>", html.escape(raw_txt))

    toc_html = ""
    if toc_entries:
        h2_count = sum(1 for lvl, _, _ in toc_entries if lvl == 2)
        h3_count = len(toc_entries) - h2_count
        sec_label = f"{h2_count} Sections" if h2_count else f"{len(toc_entries)} Sections"
        if h3_count and h2_count:
            sec_label += f" · {h3_count} Subsections"
        toc_items = "".join(
            f'<li class="{"toc-h3" if lvl == 3 else "toc-h2"}"><a href="#{html.escape(aid)}">{_fmt_toc_inline(htxt)}</a></li>'
            for lvl, aid, htxt in toc_entries
        )
        toc_html = (
            '<details class="pb-qs" open id="guide-toc" data-nosnippet>'
            f'<summary><span>Blueprint Contents ({sec_label})</span><span style="font-family:var(--font-mono);color:var(--pink)">+</span></summary>'
            f'<ul class="guide-toc-list">{toc_items}</ul></details>'
        )

    chip_pills = "".join(f'<span class="pill arm64">{html.escape(c)}</span>' for c in guide.get("chips", []))
    stack_pills = "".join(f'<span class="pill hybrid">{html.escape(s)}</span>' for s in guide.get("stacks", []))
    rel_chips = "".join(
        f'<a class="pb-id-chip" href="../../#{html.escape(rid)}">#{html.escape(rid)}</a>'
        for rid in guide.get("related_ids", [])
    )
    rel_block = f'<div class="pb-id-row" style="margin-top:10px">{rel_chips}</div>' if rel_chips else ""

    siblings = [g for g in (all_guides or []) if g["slug"] != slug]
    siblings_html = ""
    if siblings:
        sib_cards = "".join(
            f'<article class="pb-card">'
            f'<div class="pb-card-head"><div style="min-width:0">'
            f'<div style="margin-bottom:5px"><span class="pill hybrid">{html.escape(sg["priority"])}</span></div>'
            f'<h3 class="pb-card-title">{html.escape(sg["title"])}</h3></div></div>'
            f'<p class="pb-card-body">{html.escape(sg["summary"])}</p>'
            f'<div class="pb-agent-actions" style="margin-top:10px">'
            f'<a class="hero-cta glow" href="../{html.escape(sg["slug"])}/">Read Blueprint →</a>'
            f'<a class="hero-cta" href="../{html.escape(sg["slug"])}.md" target="_blank" rel="noopener noreferrer" data-mw-kpi="pb-raw">Raw .md ↗</a>'
            f'</div></article>'
            for sg in siblings
        )
        siblings_html = (
            '<section class="section-block" id="guide-siblings">'
            '<div class="sec-head"><div>'
            '<div class="micro-kicker">MORE DEEP BLUEPRINTS</div>'
            '<h2 class="sec-title">Related Architectural Blueprints</h2>'
            '</div></div>'
            f'<div class="pb-grid">{sib_cards}</div></section>'
        )

    primary_img = _primary_image_obj(site_root, img_size, page_title)
    jsonld = json.dumps(
        {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "WebPage",
                    "@id": f"{canonical}#webpage",
                    "url": canonical,
                    "name": page_title,
                    "description": page_desc,
                    "inLanguage": "en",
                    "isPartOf": {"@id": f"{site_root}/#website"},
                    "primaryImageOfPage": primary_img,
                    "thumbnailUrl": f"{site_root}/assets/miami-night.jpg",
                    "mainEntity": {"@id": f"{canonical}#article"},
                },
                {
                    "@type": "TechArticle",
                    "@id": f"{canonical}#article",
                    "url": canonical,
                    "headline": page_title,
                    "description": page_desc,
                    "image": primary_img,
                    "mainEntityOfPage": {"@id": f"{canonical}#webpage"},
                    "inLanguage": "en",
                    "datePublished": guide.get("published_utc") or guide["updated_utc"],
                    "dateModified": guide["updated_utc"],
                    "keywords": guide.get("seo_keywords") or (guide.get("chips", []) + guide.get("stacks", [])),
                    "proficiencyLevel": "Expert",
                    "isPartOf": {"@id": f"{site_root}/#website"},
                    "author": org_entity,
                    "publisher": org_entity,
                },
                {
                    "@type": "BreadcrumbList",
                    "itemListElement": [
                        {"@type": "ListItem", "position": 1, "name": "MetalWatch VI", "item": f"{site_root}/"},
                        {"@type": "ListItem", "position": 2, "name": "Porting Playbook", "item": f"{site_root}/playbook/"},
                        {"@type": "ListItem", "position": 3, "name": "Deep Blueprints", "item": f"{site_root}/playbook/#blueprints"},
                        {"@type": "ListItem", "position": 4, "name": guide["title"], "item": canonical},
                    ],
                },
            ],
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(page_title)}</title>
  <meta name="description" content="{html.escape(page_desc)}">
  <meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1">
  <link rel="canonical" href="{html.escape(canonical)}">
  <link rel="alternate" type="text/markdown" title="{html.escape(guide['title'])} (Markdown)" href="{html.escape(raw_md_url)}">
  <link rel="alternate" type="text/plain" title="LLMs Guide" href="{html.escape(site_root)}/llms.txt">
  <meta name="theme-color" content="#0a0a10">
  <meta name="application-name" content="MetalWatch VI">
  <link rel="icon" href="../../../favicon.ico?v=2" sizes="48x48">
  <link rel="icon" type="image/svg+xml" href="../../../assets/favicon.svg?v=2">
  <link rel="icon" type="image/png" sizes="48x48" href="../../../assets/favicon-48.png?v=2">
  <link rel="icon" type="image/png" sizes="96x96" href="../../../assets/favicon-96.png?v=2">
  <link rel="icon" type="image/png" sizes="192x192" href="../../../assets/favicon-192.png?v=2">
  <link rel="apple-touch-icon" sizes="180x180" href="../../../assets/apple-touch-icon.png?v=2">
  <meta property="og:type" content="article">
  <meta property="og:site_name" content="MetalWatch VI">
  <meta property="og:title" content="{html.escape(page_title)}">
  <meta property="og:description" content="{html.escape(page_desc)}">
  <meta property="og:url" content="{html.escape(canonical)}">
  <meta property="og:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta property="og:image:width" content="{img_w}">
  <meta property="og:image:height" content="{img_h}">
  <meta property="og:image:alt" content="{html.escape(page_title)}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{html.escape(page_title)}">
  <meta name="twitter:description" content="{html.escape(page_desc)}">
  <meta name="twitter:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta name="twitter:image:alt" content="{html.escape(page_title)}">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../../../style.css?v={css_ver}">
  <link rel="stylesheet" href="../../../hubs.css?v={hubs_css_ver}">
  <link rel="stylesheet" href="../../../playbook.css?v={pb_css_ver}">
  <script type="application/ld+json">{jsonld}</script>
  <script>try{{if(localStorage.getItem('mw-theme')==='light')document.documentElement.setAttribute('data-theme','light');}}catch(_){{}}</script>{analytics_tag}
</head>
<body>
  <a class="skip-link" href="#guide-body">Skip to Blueprint</a>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand-group">
        <a href="../../../" class="brand">
          <svg class="brand-ring" viewBox="0 0 28 28" fill="none" aria-hidden="true">
            <defs><linearGradient id="logoGrad" x1="0" y1="0" x2="28" y2="28" gradientUnits="userSpaceOnUse"><stop offset="0%" stop-color="#8b5cf6"/><stop offset="52%" stop-color="#ec4899"/><stop offset="100%" stop-color="#fb923c"/></linearGradient></defs>
            <circle cx="14" cy="14" r="10.5" stroke="url(#logoGrad)" stroke-width="3.6" stroke-dasharray="52 14" stroke-linecap="round"/>
          </svg>
          <span>MetalWatch <span class="brand-vi">VI</span></span>
        </a>
        <nav class="nav-links" aria-label="Blueprint sections">
          <a href="../../../">← Tracker</a>
          <a href="../../">← Playbook</a>
          <a href="#guide-toc">Contents</a>
          <a href="#guide-body">Blueprint</a>
          {('<a href="#guide-siblings">More Blueprints</a>' if siblings else '')}
        </nav>
      </div>
      <div class="topbar-right">
        <a class="icon-btn" href="../{html.escape(slug)}.md" target="_blank" rel="noopener noreferrer" data-mw-kpi="pb-raw">{html.escape(slug)}.md ↗</a>
        <button id="pb-theme-toggle" class="icon-btn circle" type="button" aria-label="Toggle theme">☾</button>
      </div>
    </div>
    <nav class="mobile-nav" aria-label="Quick sections">
      <a href="../../../">← Tracker</a>
      <a href="../../">← Playbook</a>
      <a href="#guide-toc">Contents</a>
      <a href="#guide-body">Blueprint</a>
    </nav>
  </header>

  <main class="container main-wrap">
    <section class="hub-hero">
      <div class="hub-crumb"><a href="../../../">MetalWatch VI</a> / <a href="../../">Playbook</a> / <a href="../../#blueprints">Deep Blueprints</a> / {html.escape(guide["title"])}</div>
      <div class="micro-kicker">{html.escape(guide["priority"])} · UPDATED <time datetime="{html.escape(guide["updated_utc"])}">{html.escape(guide["updated_utc"])}</time></div>
      <h1 class="hub-h1">{html.escape(guide["title"])}</h1>
      <p class="rc-summary">{html.escape(guide["summary"])}</p>
      <div class="pill-row" style="margin-top:12px" data-nosnippet>{chip_pills}{stack_pills}</div>
      {rel_block}
      <div class="pb-agent-box" style="margin-top:16px" data-nosnippet>
        <div class="pb-agent-actions">
          <button type="button" id="pb-copy-md" class="hero-cta glow" style="cursor:pointer">Copy Blueprint (.md)</button>
          <a class="hero-cta" href="../{html.escape(slug)}.md" target="_blank" rel="noopener noreferrer" data-mw-kpi="pb-raw">Open Raw .md ↗</a>
          <a class="hero-cta" href="../../">Back to Playbook</a>
        </div>
        <div class="pb-cmd-strip" aria-label="curl command">{html.escape(curl_cmd)}</div>
        {toc_html}
      </div>
    </section>

    <section class="section-block">
      <article class="pb-md-body" id="guide-body">
        {body_html}
      </article>
    </section>

    {siblings_html}
  </main>

  <footer class="footer">
    <div class="footer-inner">
      <div>{html.escape(meta["disclaimer"])} · {html.escape(pm["cadence"])}</div>
      <div class="footer-links">
        <a href="../../../">Full Tracker (EN)</a>
        <a href="../../">Playbook</a>
        <a href="../{html.escape(slug)}.md" data-mw-kpi="pb-raw">{html.escape(slug)}.md</a>
        <a href="../../../llms.txt">llms.txt</a>
        <a href="{gh_url}" target="_blank" rel="noopener noreferrer">GitHub</a>
      </div>
    </div>
  </footer>
  <script>
  (function(){{
{PLAYBOOK_COPY_JS}
    const mdBtn = document.getElementById('pb-copy-md');
    if (mdBtn) {{
      const orig = mdBtn.textContent;
      mdBtn.addEventListener('click', () => {{
        if (window.location && window.location.protocol === 'file:') {{
          window.open('../{html.escape(slug)}.md', '_blank', 'noopener');
          mdBtn.textContent = 'Opened {html.escape(slug)}.md ↗';
          setTimeout(() => {{ mdBtn.textContent = orig; }}, 1800);
          return;
        }}
        mdBtn.textContent = 'Fetching .md...';
        fetch('../{html.escape(slug)}.md').then(r => {{
          if (!r.ok) throw new Error('HTTP ' + r.status);
          return r.text();
        }}).then(txt => copyTxt(txt, mdBtn, orig)).catch(() => {{
          window.open('../{html.escape(slug)}.md', '_blank', 'noopener');
          mdBtn.textContent = 'Opened {html.escape(slug)}.md ↗';
          setTimeout(() => {{ mdBtn.textContent = orig; }}, 1800);
        }});
      }});
    }}
    const tBtn = document.getElementById('pb-theme-toggle');
    if (tBtn) {{
      const syncIcon = () => {{ tBtn.textContent = document.documentElement.getAttribute('data-theme') === 'light' ? '☀' : '☾'; }};
      syncIcon();
      tBtn.addEventListener('click', () => {{
        const next = document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
        if (next === 'light') document.documentElement.setAttribute('data-theme', 'light');
        else document.documentElement.removeAttribute('data-theme');
        try {{ localStorage.setItem('mw-theme', next); }} catch (_) {{}}
        syncIcon();
      }});
    }}
{FILE_LINKS_JS}
  }})();
  </script>
</body>
</html>
"""


PLAYBOOK_CATALOGS = {
    "patterns.md": ("Patterns", ("patterns",)),
    "traps-errata.md": ("Traps, compiler errata and guest quirks", ("traps", "compiler_errata", "guest_quirks")),
    "dead-ends.md": ("Dead ends", ("dead_ends",)),
    "hypotheses.md": ("Hypotheses for validation", ("hypotheses",)),
}


def build_playbook_catalogs(playbook):
    """Render every field, including empty lists, in source order under a stable ID heading."""
    catalogs = {}
    for filename, (title, sections) in PLAYBOOK_CATALOGS.items():
        lines = [
            f"# {title} | MetalWatch VI {playbook['meta']['version']}", "",
            "[Router](../index.md) · [Core](../../playbook.md) · [Source data](../../playbook.json)", "",
        ]
        if "hypotheses" in sections:
            lines += ["These hypotheses require validation on Apple Silicon before use.", ""]
        for section in sections:
            items = playbook[section]
            lines += [f"## {section.replace('_', ' ').capitalize()} ({len(items)})", ""]
            for item in items:
                lines += [f"### {item['id']}", ""]
                for field, value in item.items():
                    if field == "id":
                        continue
                    label = f"- **{field}**"
                    if field == "guide" and value:
                        lines.append(f"{label} [{value}](../guides/{value}.md)")
                    elif isinstance(value, list) and value:
                        lines.append(label)
                        for part in value:
                            if isinstance(part, dict):
                                # Both donor labels and URLs, or conflict IDs and reasons.
                                fields = [f"**{k}** <{v}>" if k == "url" else f"**{k}** {v}" for k, v in part.items()]
                                lines.append("  - " + " · ".join(fields))
                            elif field in {"symbols_or_flags", "related_ids", "requires", "instead_see"}:
                                lines.append(f"  - `{part}`")
                            else:
                                lines.append(f"  - {part}")
                    else:
                        lines.append(f"{label} {value}")
                lines.append("")
        catalogs[filename] = "\n".join(lines)
    return catalogs


GPU_FAMILY_TABLE = [
    "## MTLGPUFamily mapping (Metal Feature Set Tables, Oct 23, 2026)", "",
    "|Family|Apple Silicon|Hardware and compiler gates|",
    "|:--|:--|:--|",
    "|`Apple7`|M1|No HW RT, no mesh ICB, Placement Sparse (macOS Fn9), 1,024 mesh TGs, no 64-bit atomics|",
    "|`Apple8`|M2|macOS 64-bit ulong min/max (buffers+RG32Uint), Placement Sparse, 1,024 mesh TGs|",
    "|`Apple9`|M3 / M4|HW RT + RTU reorder, Mesh ICB, Dynamic Caching 1.0, full `atomic_ulong` + RG32Uint|",
    "|`Apple10`|M5|Universal Texture Compression (`ShaderWrite`), 3rd-gen RT, NAX `tensor_ops`, cube atomics|",
    "|`Apple11`|M6|Compute Forward Progress (safe spinlocks), FP32 denormals, vertex INF/NaN preserved|",
]


def md_row(*cells):
    return "|" + "|".join(str(cell).replace("|", r"\|").replace("\n", " ") for cell in cells) + "|"


def playbook_routes(playbook, site_root, compact=False):
    """Share routes between the entry points. Use relative links for local Markdown readers."""
    prefix = "" if compact else "playbook/"
    lines = ["## Symptom routing", "", "|Symptom|Blueprint|Key IDs|", "|:--|:--|:--|"]
    for row in playbook["meta"]["routing_table"]:
        slug = row.get("guide")
        guide = f"[{slug}]({prefix}guides/{slug}.md)" if slug else ("[Core](../playbook.md)" if compact else "Core")
        ids = row["ids"][:3] if compact else row["ids"]
        lines.append(md_row(row["symptom"], guide, ", ".join(ids)))

    guides = playbook["guides"]
    if compact:
        lines += ["", f"## Deep blueprints ({len(guides)})", "", "|Blueprint|Priority|", "|:--|:--|"]
        for g in guides:
            path = f"guides/{g['slug']}.md"
            lines.append(md_row(f"[{g['title']}]({prefix}{path})", g["priority"]))

        lines += ["", f"## Catalogs ({len(PLAYBOOK_CATALOGS)})", "", "|Catalog|Entries|", "|:--|--:|"]
        for filename, (title, sections) in PLAYBOOK_CATALOGS.items():
            count = sum(len(playbook[s]) for s in sections)
            path = f"catalog/{filename}"
            lines.append(md_row(f"[{title}]({prefix}{path})", count))
    else:
        lines += ["", f"## Deep blueprints ({len(guides)})", "", "|Blueprint|Priority|Markdown|", "|:--|:--|:--|"]
        for g in guides:
            path = f"guides/{g['slug']}.md"
            lines.append(md_row(f"[{g['title']}]({prefix}{path})", g["priority"], f"{site_root}/playbook/{path}"))

        lines += ["", f"## Catalogs ({len(PLAYBOOK_CATALOGS)})", "", "|Catalog|Entries|Markdown|", "|:--|--:|:--|"]
        for filename, (title, sections) in PLAYBOOK_CATALOGS.items():
            count = sum(len(playbook[s]) for s in sections)
            path = f"catalog/{filename}"
            lines.append(md_row(f"[{title}]({prefix}{path})", count, f"{site_root}/playbook/{path}"))
    return lines


def build_playbook_md(playbook, meta, site_root):
    pm = playbook["meta"]
    lines = [
        f"# MetalWatch-VI - {pm['title']} ({pm['version']})", "",
        f"> {pm['subtitle']}", "",
        f"Updated {pm['updated_utc']} · Schema v{playbook['schema_version']} · "
        "[Router](playbook/index.md) · [Changes](playbook/delta.md) · [Complete JSON](playbook.json)",
        "",
        f"[Browse online]({site_root}/playbook/) · [Submit a correction](https://github.com/{meta['repo_slug']}/issues/new?template=playbook_tip.yml)",
        "",
        meta["disclaimer"], "",
        "## Agent Quick-Start", "",
    ]
    lines.extend(f"{i}. {rule}" for i, rule in enumerate(pm["agent_quickstart"], 1))
    lines += ["", *GPU_FAMILY_TABLE, "", *playbook_routes(playbook, site_root)]

    def pattern_link(pid):
        return f"[{pid}](playbook/catalog/patterns.md#{pid})"

    lines += [
        "", "## 1. Tier 0 critical patterns", "",
        "Check the [full patterns catalog](playbook/catalog/patterns.md) for scope, prerequisites, flags, sources and caveats.", "",
        "|Pattern|Evidence|Measured impact|", "|:--|:--|:--|",
    ]
    for p in playbook["patterns"]:
        if p["tier"] == 0:
            lines.append(md_row(f"{pattern_link(p['id'])} · {p['title']}", p["evidence"], p["impact_measured"]))

    # Include conflicts across all tiers, even when only one endpoint is summarized here.
    targets = {item["id"]: filename for filename, (_, sections) in PLAYBOOK_CATALOGS.items()
               for section in sections for item in playbook[section]}
    lines += ["", "### DO NOT COMBINE", "", "|Pattern|Conflict|Reason|", "|:--|:--|:--|"]
    for p in playbook["patterns"]:
        for edge in p.get("do_not_combine_with", []):
            rid = edge["id"]
            target = f"[{rid}](playbook/catalog/{targets[rid]}#{rid})" if rid in targets else rid
            lines.append(md_row(pattern_link(p["id"]), target, edge["reason"]))

    lines += [
        "", f"## 2. Open bottlenecks ({len(playbook['bottlenecks'])})", "",
        "|ID and track|Scope|Measured wall|Approach and estimated impact|Related IDs|",
        "|:--|:--|:--|:--|:--|",
    ]
    for b in playbook["bottlenecks"]:
        label = f"`{b['id']}` · {b['track']} · {b['status']} · {b['effort']}"
        scope = f"{b['name']} ({', '.join(b['affected_chips'])}) · {', '.join(b['affected_repos'])}"
        approach = f"{b['attack_summary']} *{b['est_impact']}*"
        if b.get("guide"):
            approach += f" [Blueprint](playbook/guides/{b['guide']}.md)"
        lines.append(md_row(label, scope, b["measured_wall"], approach, ", ".join(b["linked_ids"])))

    lines += [
        "", "## 3. Traps, compiler errata and guest quirks", "",
        "Check the [symptoms, fixes and workarounds](playbook/catalog/traps-errata.md) before changing a driver or runtime.", "",
        "## 4. Silicon limits", "",
        "|ID|Feature|M1|M2|M3/M4|M5|M6|Impact|", "|:--|:--|:--|:--|:--|:--|:--|:--|",
    ]
    for lim in playbook["apple_limits"]:
        lines.append(md_row(*(lim[k] for k in ("id", "feature", "m1", "m2", "m34", "m5", "m6", "impact"))))

    lines += [
        "", "## 5. Dead ends", "",
        "Review [failed experiments and alternatives](playbook/catalog/dead-ends.md) before repeating a test.", "",
        "## 6. Hypotheses", "",
        "Run the [one-hour validation tests](playbook/catalog/hypotheses.md) before treating a hypothesis as verified.", "",
        "## 7. Architecture ceilings and diagnostics", "",
        "|ID|Stack and examples|30 FPS today|16 GB|Long term|Joint ROI|", "|:--|:--|:--|:--|:--|:--|",
    ]
    for ar in playbook["architectures"]:
        lines.append(md_row(ar["id"], f"{ar['stack']} ({ar['examples']})", ar["today_30fps"],
                            ar["ram_16gb"], ar["ceiling"], ar["joint_roi"]))
    lines += ["", "### Diagnostics", ""]
    for dg in playbook["diagnostics"]:
        lines.append(f"- **{dg['id']}** ({dg['tool']}, {dg['kind']}) · `{dg['cmd_or_pattern']}` · {dg['use']}")
    return "\n".join(lines) + "\n"


def build_playbook_index_md(playbook, meta, site_root):
    pm = playbook["meta"]
    lines = [
        f"# MetalWatch-VI Playbook Router ({pm['version']})", "",
        f"Updated {pm['updated_utc']} · Schema v{playbook['schema_version']} · Clean-room metadata only.", "",
        f"[Changes](delta.md) · [Core](../playbook.md) · [JSON](../playbook.json) · [Online]({site_root}/playbook/)", "",
        f"Start with {site_root}/playbook.md for full routing and conflicts. Load individual catalogs or blueprints as needed.", "",
        *GPU_FAMILY_TABLE, "", *playbook_routes(playbook, site_root, compact=True),
        "", "## Agent Quick-Start", "",
    ]
    lines.extend(f"{i}. {rule}" for i, rule in enumerate(pm["agent_quickstart"][:5], 1))
    return "\n".join(lines) + "\n"


def build_playbook_delta_md(playbook, meta, site_root):
    pm = playbook["meta"]
    lines = [
        f"# MetalWatch-VI Playbook Delta ({pm['version']})",
        "",
        f"- **Updated:** `{pm['updated_utc']}` | **Router:** {site_root}/playbook/index.md | **Core Hub:** {site_root}/playbook.md",
        "",
        f"## What Changed in {pm['version']}",
        "",
    ]
    for idx, item in enumerate(pm.get("whats_new") or [], 1):
        lines.append(f"{idx}. {item}")

    guides = playbook.get("guides") or []
    if guides:
        lines += [
            "",
            "## Deep Blueprints Status",
            "",
            "|Slug|Title|Updated (UTC)|Raw .md|",
            "|:--|:--|:--|:--|",
        ]
        for g in guides:
            lines.append(f"|`{g['slug']}`|{g['title']}|`{g['updated_utc']}`|{site_root}/playbook/guides/{g['slug']}.md|")
    lines.append("")
    return "\n".join(lines)


PLAYBOOK_JS = r"""(function(){
  const CAT = window.MW_PB_CAT || {};
  const copyTxt = window._mwPbCopy || function(){};
  const esc = s => String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const ab = id => '<button type="button" class="pb-ab">#' + esc(id) + '</button>';
  const da = (k, v) => v ? ' data-' + k + '="' + esc(v) + '"' : '';

  if (CAT.pat) {
    Object.keys(CAT.pat).forEach(t => {
      const el = document.getElementById('pb-mount-pat-' + t);
      if (!el) return;
      el.innerHTML = CAT.pat[t].map(r => {
        const g = r[9] ? ' · <a href="guides/' + esc(r[9]) + '/">Blueprint→</a>' : '';
        return '<article id="' + esc(r[0]) + '" class="pb-c pb-f"' + da('c', r[5]) + da('s', r[6]) + da('e', r[7]) + da('q', r[8]) + '>'
          + '<header>' + ab(r[0]) + '<h3>' + esc(r[1]) + '</h3></header>'
          + '<p>' + esc(r[2]) + '</p>'
          + '<footer><span>T' + esc(t) + ' · ' + esc(r[3]) + ' · ' + esc(r[4]) + '</span>'
          + '<span><a href="catalog/patterns.md">.md↗</a>' + g + '</span></footer></article>';
      }).join('');
    });
  }
  const trapsEl = document.getElementById('pb-mount-traps');
  if (trapsEl && CAT.traps) {
    trapsEl.innerHTML = CAT.traps.map(r =>
      '<article id="' + esc(r[0]) + '" class="pb-c pb-f' + (r[3] === 'Critical' ? ' trap-crit' : '') + '"' + da('c', r[6]) + da('s', r[7]) + '>'
      + '<header>' + ab(r[0]) + '<h3>' + esc(r[1]) + '</h3></header>'
      + '<p><strong>Fix:</strong> ' + esc(r[2]) + '</p>'
      + '<footer><span>' + esc(r[3]) + ' · ' + esc(r[4]) + ' · ' + esc(r[5]) + '</span>'
      + '<a href="catalog/traps-errata.md">.md↗</a></footer></article>'
    ).join('');
  }
  const errEl = document.getElementById('pb-mount-errata');
  if (errEl && CAT.errata) {
    errEl.innerHTML = CAT.errata.map(r =>
      '<tr id="' + esc(r[0]) + '" class="pb-f"' + da('c', r[5]) + da('s', r[6]) + '>'
      + '<td class="hw-chip-name pb-err-code">' + ab(r[0]) + ' ' + esc(r[1]) + '</td>'
      + '<td>' + esc(r[2]) + '</td>'
      + '<td>' + esc(r[3]) + '</td>'
      + '<td>' + esc(r[4]) + ' <a class="pb-cat-link" href="catalog/traps-errata.md">.md↗</a></td></tr>'
    ).join('');
  }
  const guestEl = document.getElementById('pb-mount-guest');
  if (guestEl && CAT.guest) {
    guestEl.innerHTML = CAT.guest.map(r =>
      '<tr id="' + esc(r[0]) + '" class="pb-f" data-s="arm64,hybrid,d3dmetal" data-e="guest_exact">'
      + '<td class="hw-chip-name pb-err-code">' + ab(r[0]) + ' ' + esc(r[1]) + '</td>'
      + '<td>' + esc(r[2]) + '</td>'
      + '<td>' + esc(r[3]) + ' <a class="pb-cat-link" href="catalog/traps-errata.md">.md↗</a></td></tr>'
    ).join('');
  }
  const deadEl = document.getElementById('pb-mount-dead');
  if (deadEl && CAT.dead) {
    deadEl.innerHTML = CAT.dead.map(r => {
      const ins = r[6] ? ' · <a class="pb-cat-link" href="#' + esc(r[6]) + '">#' + esc(r[6]) + '</a>' : '';
      return '<article id="' + esc(r[0]) + '" class="pb-c dead-end pb-f"' + da('s', r[4]) + da('e', r[5]) + '>'
        + '<header>' + ab(r[0]) + '<h3>' + esc(r[1]) + '</h3></header>'
        + '<p>' + esc(r[2]) + '</p>'
        + '<footer><span>' + esc(r[3]) + '</span><span><a href="catalog/dead-ends.md">.md↗</a>' + ins + '</span></footer></article>';
    }).join('');
  }
  if (CAT.hyp) {
    Object.keys(CAT.hyp).forEach(t => {
      const el = document.getElementById('pb-mount-hyp-' + t);
      if (!el) return;
      el.innerHTML = CAT.hyp[t].map(r => {
        const g = r[8] ? ' · <a href="guides/' + esc(r[8]) + '/">Blueprint→</a>' : '';
        return '<article id="' + esc(r[0]) + '" class="pb-c pb-hyp' + (t === '3' ? ' pb-hyp-t3' : '') + ' pb-f"' + da('c', r[5]) + da('s', r[6]) + da('e', r[7]) + '>'
          + '<header>' + ab(r[0]) + '<h3>' + esc(r[1]) + '</h3></header>'
          + '<p>' + esc(r[2]) + '</p>'
          + '<footer><span>T' + esc(t) + ' · ' + esc(r[3]) + ' · ' + esc(r[4]) + '</span>'
          + '<span><a href="catalog/hypotheses.md">1h A/B↗</a>' + g + '</span></footer></article>';
      }).join('');
    });
  }

  const curlBtn = document.getElementById('pb-copy-curl');
  if (curlBtn && CAT.curl) {
    const orig = curlBtn.textContent;
    curlBtn.addEventListener('click', () => copyTxt(CAT.curl, curlBtn, orig));
  }
  const agentsBtn = document.getElementById('pb-copy-agents');
  if (agentsBtn && CAT.agents) {
    const orig = agentsBtn.textContent;
    agentsBtn.addEventListener('click', () => copyTxt(CAT.agents, agentsBtn, orig));
  }
  document.querySelectorAll('.pb-copy-cmd').forEach(btn => {
    const orig = btn.textContent;
    btn.addEventListener('click', () => copyTxt(btn.dataset.cmd || '', btn, orig));
  });
  document.querySelectorAll('.pb-anchor-btn, .pb-ab').forEach(btn => {
    const orig = btn.textContent;
    btn.addEventListener('click', () => {
      const host = btn.closest('[id]');
      const aid = (host && host.id) || btn.textContent.replace(/^#/, '');
      const url = window.location.href.split('#')[0] + '#' + aid;
      try { history.replaceState(null, '', '#' + aid); } catch (_) {}
      copyTxt(url, btn, orig);
    });
  });

  const filterState = { chip: 'all', stack: 'all', ev: 'all', q: '', track: 'all' };
  const filterEls = Array.from(document.querySelectorAll('.pb-f'));
  const matchEl = document.getElementById('pb-match-count');

  function applyFilters() {
    let shown = 0;
    const q = filterState.q.trim().toLowerCase();
    filterEls.forEach(el => {
      const chips = el.dataset.c ? el.dataset.c.split(',') : null;
      const stacks = el.dataset.s ? el.dataset.s.split(',') : null;
      const evs = (el.dataset.e || 'mac_verified').split(',');
      const allowedEvs = filterState.ev === 'all' ? null : filterState.ev.split(',');
      const okChip = filterState.chip === 'all' || !chips || chips.includes(filterState.chip);
      const okStack = filterState.stack === 'all' || !stacks || stacks.includes(filterState.stack);
      const okEv = !allowedEvs || allowedEvs.some(e => evs.includes(e));
      const okTrack = !el.dataset.pbTrack || filterState.track === 'all' || el.dataset.pbTrack === filterState.track;
      const okQ = !q || ((el.dataset.q || '') + ' ' + (el.textContent || '')).toLowerCase().includes(q);
      const vis = okChip && okStack && okEv && okTrack && okQ;
      el.classList.toggle('pb-is-hidden', !vis);
      if (vis) shown++;
    });
    if (matchEl) matchEl.textContent = shown + ' / ' + filterEls.length + ' shown';
  }

  function bindGroup(attr, key) {
    document.querySelectorAll('[' + attr + ']').forEach(btn => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('[' + attr + ']').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        filterState[key] = btn.getAttribute(attr) || 'all';
        applyFilters();
      });
    });
  }
  bindGroup('data-f-chip', 'chip');
  bindGroup('data-f-stack', 'stack');
  bindGroup('data-f-ev', 'ev');

  document.querySelectorAll('[data-pb-filter]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-pb-filter]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      filterState.track = btn.dataset.pbFilter || 'all';
      applyFilters();
    });
  });

  const searchInput = document.getElementById('pb-search');
  if (searchInput) {
    searchInput.addEventListener('input', () => {
      filterState.q = searchInput.value || '';
      applyFilters();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === '/' && document.activeElement !== searchInput && !/INPUT|TEXTAREA/.test((document.activeElement || {}).tagName || '')) {
        e.preventDefault();
        searchInput.focus();
      } else if (e.key === 'Escape' && document.activeElement === searchInput) {
        searchInput.value = '';
        filterState.q = '';
        searchInput.blur();
        applyFilters();
      }
    });
  }

  const expandBtn = document.getElementById('pb-expand-toggle');
  if (expandBtn) {
    let expanded = false;
    expandBtn.addEventListener('click', () => {
      expanded = !expanded;
      document.querySelectorAll('.pb-tier-head, .pb-details').forEach(d => { d.open = expanded; });
      expandBtn.textContent = expanded ? 'Compact' : 'Expand All';
    });
  }

  function revealTarget(hash) {
    const id = (hash || '').replace(/^#/, '');
    if (!id) return;
    const el = document.getElementById(id);
    if (!el) return;
    el.classList.remove('pb-is-hidden');
    let p = el.parentElement;
    while (p) {
      if (p.tagName === 'DETAILS') p.open = true;
      p = p.parentElement;
    }
    el.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }
  document.querySelectorAll('.pb-rt a[href^="#"], .pb-c a[href^="#"], .pb-id-chip[href^="#"], .pb-cat-link[href^="#"]').forEach(a => {
    a.addEventListener('click', () => revealTarget(a.getAttribute('href')));
  });
  window.addEventListener('hashchange', () => revealTarget(window.location.hash));
  if (window.location.hash) revealTarget(window.location.hash);

  applyFilters();

  const tBtn = document.getElementById('pb-theme-toggle');
  if (tBtn) {
    const syncIcon = () => { tBtn.textContent = document.documentElement.getAttribute('data-theme') === 'light' ? '☀' : '☾'; };
    syncIcon();
    tBtn.addEventListener('click', () => {
      const next = document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
      if (next === 'light') document.documentElement.setAttribute('data-theme', 'light');
      else document.documentElement.removeAttribute('data-theme');
      try { localStorage.setItem('mw-theme', next); } catch (_) {}
      syncIcon();
    });
  }
})();
"""


def build_playbook_data_js(playbook, site_root):
    """Build classic file://-safe sibling script docs/playbook/playbook-data.js (window.MW_PB_CAT)."""
    pm = playbook["meta"]
    raw_md_url = f"{site_root}/playbook.md"
    raw_json_url = f"{site_root}/playbook.json"
    raw_index_url = f"{site_root}/playbook/index.md"
    raw_delta_url = f"{site_root}/playbook/delta.md"
    curl_cmd = f"curl -sL {raw_index_url}"
    slugs_list = ", ".join(g["slug"] for g in (playbook.get("guides") or []))
    agents_snippet = (
        "## Apple Silicon / Metal Porting Reference (MetalWatch-VI)\n"
        "Before modifying Metal rendering, UMA residency, shader lowering, Rosetta/FEX, or MetalFX code on Apple Silicon:\n"
        f"1. Open the router first with `curl -sL {raw_index_url}` (or `{raw_delta_url}` for {pm['version']} changes if already cached).\n"
        f"2. Use the matching catalog at `{site_root}/playbook/catalog/<name>.md`, Deep Blueprint (`{site_root}/playbook/guides/<slug>.md`: {slugs_list}) or core overview (`{raw_md_url}` / `{raw_json_url}`) on demand.\n"
        "3. Respect the 4-tier evidence ladder, exact MTLGPUFamily gates (Apple7=M1, Apple8=M2, Apple9=M3/M4, Apple10=M5, Apple11=M6), 1-hour A/B tests before shipping hypotheses, and listed traps/dead ends.\n"
    )
    ALL_CHIPS = ("M1", "M2", "M3", "M4", "M5", "M6")

    def _trunc(txt, limit=110):
        s = re.sub(r"\s+", " ", str(txt or "")).strip()
        if len(s) <= limit:
            return s
        cut = s[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
        return (cut or s[:limit]) + "..."

    def _fmt_chips(chips):
        c = list(chips or [])
        return "M1-M6" if tuple(c) == ALL_CHIPS else ",".join(c)

    def _c_val(chips):
        c = list(chips or [])
        return "" if (not c or tuple(c) == ALL_CHIPS) else ",".join(c)

    def _s_val(stacks_str):
        return "" if stacks_str == "arm64,hybrid,d3dmetal,mvk" else stacks_str

    def _e_val(ev):
        return "" if ev == "mac_verified" else ev

    def _q_val(tokens):
        s = " ".join(t for t in tokens if t).strip().lower()
        return s[:90] if s else ""

    active_pats = [p for p in playbook["patterns"] if p.get("lifecycle") != "baseline"]
    pat_tiers = {}
    for t_num in (1, 2, 3):
        tp = [p for p in active_pats if p["tier"] == t_num]
        if not tp:
            continue
        pat_tiers[str(t_num)] = [
            [
                p["id"],
                p["title"],
                _trunc(p["impact_measured"], 86),
                p["effort"],
                _fmt_chips(p.get("applies_to_chips")),
                _c_val(p.get("applies_to_chips")),
                _s_val(_stack_tokens(p.get("applies_to_stacks"), p.get("title", ""))),
                _e_val(p["evidence"]),
                _q_val(p.get("symbols_or_flags", [])[:3]),
                p.get("guide") or "",
            ]
            for p in tp
        ]

    traps_rows = [
        [
            tr["id"],
            tr["title"],
            _trunc(tr["fix"], 82),
            tr["severity"],
            tr["category"],
            _fmt_chips(tr.get("applies_to_chips")),
            _c_val(tr.get("applies_to_chips")),
            _s_val(_stack_tokens([], tr["title"] + " " + tr["symptom"] + " " + tr["fix"])),
        ]
        for tr in playbook["traps"]
    ]

    errata_rows = [
        [
            er["id"],
            er["code"],
            f'{_fmt_chips(er.get("applies_to_chips"))} · {", ".join(er.get("applies_to_os") or [])}',
            _trunc(er["bug"], 68),
            _trunc(er["workaround"], 76),
            _c_val(er.get("applies_to_chips")),
            _s_val(_stack_tokens([], er["code"] + " " + er["bug"] + " " + er["workaround"])),
        ]
        for er in playbook["compiler_errata"]
    ]

    guest_rows = [
        [
            gq["id"],
            gq["symbol"],
            _trunc(gq["symptom"], 75),
            _trunc(gq["clean_room_fix"], 88),
        ]
        for gq in playbook["guest_quirks"]
    ]

    dead_rows = [
        [
            nr["id"],
            nr["title"],
            _trunc(nr["lesson"], 84),
            nr["source"],
            _s_val(_stack_tokens([], nr["title"] + " " + nr["source"] + " " + nr["outcome"])),
            _e_val(nr["evidence"]),
            (nr.get("instead_see") or [""])[0],
        ]
        for nr in playbook["dead_ends"]
    ]

    hyp_tiers = {}
    for ht_num in (2, 3):
        th = [h for h in playbook["hypotheses"] if h.get("tier") == ht_num]
        if not th:
            continue
        hyp_tiers[str(ht_num)] = [
            [
                h["id"],
                h["title"],
                _trunc(h["expected_mac_impact"], 86),
                h["effort"],
                _fmt_chips(h.get("applies_to_chips")),
                _c_val(h.get("applies_to_chips")),
                _s_val(_stack_tokens(h.get("applies_to_stacks"), h.get("title", ""))),
                _e_val(h["evidence"]),
                h.get("guide") or "",
            ]
            for h in th
        ]

    payload = {
        "curl": curl_cmd,
        "agents": agents_snippet,
        "pat": pat_tiers,
        "traps": traps_rows,
        "errata": errata_rows,
        "guest": guest_rows,
        "dead": dead_rows,
        "hyp": hyp_tiers,
    }
    raw_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f"window.MW_PB_CAT = {raw_json};\n"


def build_playbook_html(playbook, playbook_index_md, meta, site_root, css_ver, img_size, pb_css_ver="", hubs_css_ver="", pb_data_ver="", pb_js_ver=""):
    pm = playbook["meta"]
    canonical = f"{site_root}/playbook/"
    raw_md_url = f"{site_root}/playbook.md"
    raw_json_url = f"{site_root}/playbook.json"
    raw_index_url = f"{site_root}/playbook/index.md"
    raw_delta_url = f"{site_root}/playbook/delta.md"
    curl_cmd = f"curl -sL {raw_index_url}"
    catalog_links = "".join(
        f'<a class="mc-hub-pill" href="catalog/{filename}">{html.escape(label)} ↗</a>'
        for filename, (label, _) in PLAYBOOK_CATALOGS.items()
    )
    slugs_list = ", ".join(g["slug"] for g in (playbook.get("guides") or []))
    agents_snippet = (
        "## Apple Silicon / Metal Porting Reference (MetalWatch-VI)\n"
        "Before modifying Metal rendering, UMA residency, shader lowering, Rosetta/FEX, or MetalFX code on Apple Silicon:\n"
        f"1. Open the router first with `curl -sL {raw_index_url}` (or `{raw_delta_url}` for {pm['version']} changes if already cached).\n"
        f"2. Use the matching catalog at `{site_root}/playbook/catalog/<name>.md`, Deep Blueprint (`{site_root}/playbook/guides/<slug>.md`: {slugs_list}) or core overview (`{raw_md_url}` / `{raw_json_url}`) on demand.\n"
        "3. Respect the 4-tier evidence ladder, exact MTLGPUFamily gates (Apple7=M1, Apple8=M2, Apple9=M3/M4, Apple10=M5, Apple11=M6), 1-hour A/B tests before shipping hypotheses, and listed traps/dead ends.\n"
    )
    gh_url = f'https://github.com/{meta["repo_slug"]}'
    tip_issue = f'{gh_url}/issues/new?template=playbook_tip.yml'
    img_w, img_h = img_size
    analytics_tag = build_analytics_tag(meta)

    patterns = playbook["patterns"]
    hypotheses = playbook["hypotheses"]
    bottlenecks = playbook["bottlenecks"]
    traps = playbook["traps"]
    errata = playbook["compiler_errata"]
    guest_quirks = playbook["guest_quirks"]
    dead_ends = playbook["dead_ends"]

    mac_n = sum(1 for p in patterns if p["evidence"] == "mac_verified")
    adj_n = sum(1 for p in patterns if p["evidence"] == "mac_verified_adjacent")
    docs_guest_n = sum(1 for p in patterns if p["evidence"] in ("apple_docs", "guest_exact"))
    guides = playbook.get("guides") or []
    guides_n = len(guides)
    pb_schema = playbook.get("schema_version", "2.1")
    hyp_n = len(hypotheses)
    bn_n = len(bottlenecks)
    trap_n = len(traps)
    err_n = len(errata)
    dead_n = len(dead_ends)

    page_title = "Apple Silicon Metal 3 & 4 Porting Playbook | MetalWatch VI"
    page_desc = (
        f"Port graphics workloads to Apple Silicon (M1-M6): {len(patterns)} verified patterns, "
        f"{len(traps)} Darwin traps, {len(dead_ends)} dead ends & {len(guides)} deep blueprints."
    )
    _assert_seo_bounds(page_title, page_desc, "playbook")
    org_entity = _org_entity(site_root)

    ev_labels = {
        "mac_verified": ("verified", "Mac-Verified"),
        "mac_verified_adjacent": ("hybrid", "Mac-Verified · Adjacent"),
        "apple_docs": ("arm64", "Apple Docs"),
        "guest_exact": ("xbox", "Guest-Exact"),
        "pc_verified_mac_untested": ("ps5", "PC-Proven · Mac-Untested"),
        "hypothesis": ("warn", "Moonshot Hypothesis"),
        "pc_verified": ("warn", "PC-Verified Neg."),
    }

    def evidence_pill(ev):
        cls, lbl = ev_labels.get(ev, ("arm64", ev))
        return f'<span class="pill {cls}">{html.escape(lbl)}</span>'

    def evidence_text(ev):
        return ev_labels.get(ev, ("arm64", ev))[1]

    def _trunc(txt, limit=110):
        s = re.sub(r"\s+", " ", str(txt or "")).strip()
        if len(s) <= limit:
            return s
        cut = s[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
        return (cut or s[:limit]) + "..."

    ALL_CHIPS = ("M1", "M2", "M3", "M4", "M5", "M6")

    def _fmt_chips(chips):
        c = list(chips or [])
        if tuple(c) == ALL_CHIPS:
            return "M1-M6"
        return ",".join(c)

    def _chip_attr(chips):
        c = list(chips or [])
        if not c or tuple(c) == ALL_CHIPS:
            return ""
        return f' data-c="{html.escape(",".join(c))}"'

    def _search_attr(tokens):
        s = " ".join(t for t in tokens if t).strip().lower()
        return f' data-q="{html.escape(s[:90])}"' if s else ""

    def inline_id_links(ids, limit=None):
        items = list(ids or [])
        if limit is not None:
            items = items[:limit]
        return " ".join(
            f'<a class="pb-cat-link" href="#{html.escape(rid)}">#{html.escape(rid)}</a>'
            for rid in items
        )

    def rt_links(ids, guide_slug=None):
        arr = list(ids or [])
        if len(arr) > 6:
            arr = arr[:2] + arr[-4:]
        out_l = "".join(f'<a href="#{html.escape(rid)}">#{html.escape(rid)}</a>' for rid in arr)
        if guide_slug:
            out_l += f'<a href="guides/{html.escape(guide_slug)}/">Blueprint: {html.escape(guide_slug)} -&gt;</a>'
        return out_l

    def _ev_attr(ev):
        return "" if ev == "mac_verified" else f' data-e="{html.escape(ev)}"'

    def _stk_attr(stacks_str):
        return "" if stacks_str == "arm64,hybrid,d3dmetal,mvk" else f' data-s="{html.escape(stacks_str)}"'

    def anchor_btn(item_id):
        return f'<button type="button" class="pb-ab">#{html.escape(item_id)}</button>'

    wn_items = "".join(f"<li>{html.escape(r)}</li>" for r in (pm.get("whats_new") or [])[:2])
    qs_items = "".join(f"<li>{html.escape(r)}</li>" for r in pm["agent_quickstart"])
    rt_rows = "".join(
        f'<tr><td><strong>{html.escape(r["symptom"])}</strong></td><td>{rt_links(r["ids"], r.get("guide"))}</td></tr>'
        for r in pm.get("routing_table", [])
    )

    def render_tier0_pattern_card(p):
        c_attr = _chip_attr(p.get("applies_to_chips"))
        stacks_attr = _stack_tokens(p.get("applies_to_stacks"), p.get("title", ""))
        flags_list = p.get("symbols_or_flags", [])
        q_attr = _search_attr([p["domain"], " ".join(flags_list[:4])])
        flags_html = (
            '<div class="pb-card-meta">Flags: '
            + " · ".join(f'<code class="inline-code">{html.escape(sf)}</code>' for sf in flags_list[:4])
            + '</div>'
            if flags_list else ""
        )
        dnc_html = ""
        if p.get("do_not_combine_with"):
            dnc_items = "".join(
                f'<div><a class="pb-cat-link" href="#{html.escape(d["id"])}">#{html.escape(d["id"])}</a> {html.escape(_trunc(d["reason"], 90))}</div>'
                for d in p["do_not_combine_with"]
            )
            dnc_html = f'<div class="pb-warn-box"><strong>DO NOT COMBINE WITH:</strong>{dnc_items}</div>'
        guide_link = (
            f' · <a class="pb-cat-link" href="guides/{html.escape(p["guide"])}/">Blueprint→</a>'
            if p.get("guide") else ""
        )
        cat_link = f'<a class="pb-cat-link" href="catalog/patterns.md#{html.escape(p["id"])}">Full spec (.md)↗</a>'
        return (
            f'<article id="{html.escape(p["id"])}" class="pb-card pb-f"{c_attr}'
            f'{_stk_attr(stacks_attr)}{_ev_attr(p["evidence"])}{q_attr}>'
            f'<div class="pb-t0-top">{anchor_btn(p["id"])}{evidence_pill(p["evidence"])}'
            f'<span class="pb-card-meta">T0 · {html.escape(p["effort"])} · {html.escape(_fmt_chips(p["applies_to_chips"]))}</span></div>'
            f'<h3 class="pb-card-title">{html.escape(p["title"])}</h3>'
            + flags_html
            + f'<div class="pb-card-impact">{html.escape(_trunc(p["impact_measured"], 190))}</div>'
            + dnc_html
            + f'<div class="pb-card-meta" style="margin-top:6px">{cat_link}{guide_link}</div>'
            + f'</article>'
        )

    def render_compact_pattern_card(p):
        c_attr = _chip_attr(p.get("applies_to_chips"))
        stacks_attr = _stack_tokens(p.get("applies_to_stacks"), p.get("title", ""))
        q_attr = _search_attr(p.get("symbols_or_flags", [])[:3])
        guide_link = (
            f' · <a href="guides/{html.escape(p["guide"])}/">Blueprint→</a>'
            if p.get("guide") else ""
        )
        return (
            f'<article id="{html.escape(p["id"])}" class="pb-c pb-f"{c_attr}'
            f'{_stk_attr(stacks_attr)}{_ev_attr(p["evidence"])}{q_attr}>'
            f'<header>{anchor_btn(p["id"])}<h3>{html.escape(p["title"])}</h3></header>'
            f'<p>{html.escape(_trunc(p["impact_measured"], 86))}</p>'
            f'<footer><span>T{p["tier"]} · {html.escape(p["effort"])} · {html.escape(_fmt_chips(p["applies_to_chips"]))}</span>'
            f'<span><a href="catalog/patterns.md">.md↗</a>{guide_link}</span></footer></article>'
        )

    active_pats = [p for p in patterns if p.get("lifecycle") != "baseline"]
    baseline_pats = [p for p in patterns if p.get("lifecycle") == "baseline"]
    tier_blocks = []
    for t_num, t_title, t_open in (
        (0, "Tier 0 - Critical Cliffs, Crashes, Parity & 2–4x Wins", " open"),
        (1, "Tier 1 - High-ROI Performance, Memory & Correctness (Compact Index -> catalog/patterns.md)", ""),
        (2, "Tier 2 - Runtime and peripheral patterns (Compact Index -> catalog/patterns.md)", ""),
        (3, "Tier 3 - Auxiliary Offload (Compact Index -> catalog/patterns.md)", ""),
    ):
        tp = [p for p in active_pats if p["tier"] == t_num]
        if not tp:
            continue
        if t_num == 0:
            cards = "".join(render_tier0_pattern_card(p) for p in tp)
            tier_blocks.append(
                f'<details class="pb-tier-head"{t_open}>'
                f'<summary><span>{html.escape(t_title)} ({len(tp)})</span><span class="pb-card-meta">Toggle Tier</span></summary>'
                f'<div class="pb-grid">{cards}</div></details>'
            )
        else:
            tier_blocks.append(
                f'<details class="pb-tier-head"{t_open}>'
                f'<summary><span>{html.escape(t_title)} ({len(tp)})</span><span class="pb-card-meta">Toggle Tier</span></summary>'
                f'<div class="pb-grid" id="pb-mount-pat-{t_num}"></div>'
                f'<noscript><p class="pb-card-meta">Browse Tier {t_num} patterns in <a href="catalog/patterns.md">catalog/patterns.md</a>.</p></noscript>'
                f'</details>'
            )
    baseline_note = ""
    if baseline_pats:
        b_links = inline_id_links([p["id"] for p in baseline_pats])
        baseline_note = f'<div class="pb-card-meta" style="margin-top:10px">Baseline checklist: {b_links}</div>'

    track_labels = {"shared": ("Shared GPU/Metal", "arm64"), "native": ("Pure ARM64", "native"), "fast_track": ("Fast Track / Hybrid", "hybrid")}
    bn_rows = ""
    for b in bottlenecks:
        c_attr = _chip_attr(b.get("affected_chips"))
        trk_extra = "pure arm64" if b["track"] == "native" else ("hybrid direct metal" if b["track"] == "fast_track" else "arm64 hybrid d3dmetal mvk")
        stacks_attr = _stack_tokens(b.get("affected_repos"), trk_extra)
        linked_html = inline_id_links(b.get("linked_ids", []))
        bn_rows += (
            f'<tr id="{html.escape(b["id"])}" class="pb-f" data-pb-track="{html.escape(b["track"])}"{c_attr} '
            f'data-s="{html.escape(stacks_attr)}" data-e="mac_verified,pc_verified_mac_untested,hypothesis">'
            f'<td><span class="pill {track_labels[b["track"]][1]} mt-pill">{html.escape(track_labels[b["track"]][0])}</span>'
            f'<div>{anchor_btn(b["id"])}</div></td>'
            f'<td><strong>{html.escape(b["name"])}</strong>'
            f'<div class="pb-card-meta">{html.escape(", ".join(b["affected_repos"]))}</div></td>'
            f'<td><div>{html.escape(b["status"])}</div><div class="pb-card-meta">{html.escape(b["measured_wall"])}</div></td>'
            f'<td><div>{html.escape(b["attack_summary"])}</div>'
            + (f'<div class="pb-card-meta">{linked_html}</div>' if linked_html else '')
            + f'</td>'
            f'<td><strong>{html.escape(b["est_impact"])}</strong></td>'
            f'<td class="num-cell">{html.escape(b["effort"])}</td>'
            f'</tr>'
        )

    limit_rows = "".join(
        f'<tr id="{html.escape(lim["id"])}">'
        f'<td class="hw-chip-name">{html.escape(lim["feature"])}</td>'
        f'<td class="num-cell">{html.escape(lim["m1"])}</td>'
        f'<td class="num-cell">{html.escape(lim["m2"])}</td>'
        f'<td class="num-cell">{html.escape(lim["m34"])}</td>'
        f'<td class="num-cell">{html.escape(lim["m5"])}</td>'
        f'<td class="num-cell">{html.escape(lim["m6"])}</td>'
        f'<td>{html.escape(lim["impact"])}</td>'
        f'</tr>'
        for lim in playbook["apple_limits"]
    )

    hyp_blocks = []
    for ht_num, ht_title, ht_open in (
        (2, "Tier 2 - Quarantined PC -> Mac Hypotheses (Compact Index -> catalog/hypotheses.md)", " open"),
        (3, "Tier 3 - Apple Silicon Moonshots (Compact Index -> catalog/hypotheses.md)", ""),
    ):
        th = [h for h in hypotheses if h.get("tier") == ht_num]
        if not th:
            continue
        hyp_blocks.append(
            f'<details class="pb-tier-head"{ht_open}>'
            f'<summary><span>{html.escape(ht_title)} ({len(th)})</span><span class="pb-card-meta">Toggle Tier</span></summary>'
            f'<div class="pb-grid" id="pb-mount-hyp-{ht_num}"></div>'
            f'<noscript><p class="pb-card-meta">Browse Tier {ht_num} hypotheses in <a href="catalog/hypotheses.md">catalog/hypotheses.md</a>.</p></noscript>'
            f'</details>'
        )

    arch_rows = "".join(
        f'<tr id="{html.escape(ar["id"])}">'
        f'<td><div class="hw-chip-name">{html.escape(ar["stack"])}</div><div class="pb-card-meta" style="margin-top:3px">{html.escape(ar["examples"])}</div></td>'
        f'<td>{html.escape(ar["today_30fps"])}</td>'
        f'<td>{html.escape(ar["ram_16gb"])}</td>'
        f'<td>{html.escape(ar["ceiling"])}</td>'
        f'<td>{html.escape(ar["joint_roi"])}</td>'
        f'</tr>'
        for ar in playbook["architectures"]
    )

    diag_rows = ""
    for dg in playbook["diagnostics"]:
        is_copyable = dg.get("kind") in ("cli_command", "env_var")
        action_el = (
            f'<button type="button" class="rc-btn pb-copy-cmd" data-cmd="{html.escape(dg["cmd_or_pattern"])}">Copy cmd</button>'
            if is_copyable
            else '<span class="pill hybrid">Recipe</span>'
        )
        kind_badge = f'<span class="pill arm64">{html.escape(dg["kind"])}</span>' if is_copyable else ""
        diag_rows += (
            f'<div id="{html.escape(dg["id"])}" class="pb-diag-row">'
            f'<div class="pb-diag-top"><div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">'
            f'{anchor_btn(dg["id"])}<strong style="font-size:0.86rem;color:var(--text)">{html.escape(dg["tool"])}</strong>{kind_badge}</div>'
            f'{action_el}</div>'
            f'<div class="pb-diag-cmd">{html.escape(dg["cmd_or_pattern"])}</div>'
            f'<div class="pb-card-body">{html.escape(dg["use"])}</div>'
            f'</div>'
        )

    blueprints_section = ""
    symbol_index_section = ""
    if guides:
        bp_cards = "".join(
            f'<article class="pb-card">'
            f'<div class="pb-card-head"><div style="min-width:0">'
            f'<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:5px">'
            f'<span class="pill hybrid">{html.escape(g["priority"])}</span>'
            f'<span class="pb-card-meta">{html.escape(", ".join(g.get("chips", [])))}</span></div>'
            f'<h3 class="pb-card-title">{html.escape(g["title"])}</h3></div></div>'
            f'<p class="pb-card-body">{html.escape(g["summary"])}</p>'
            f'<div class="pb-agent-actions" style="margin-top:10px">'
            f'<a class="hero-cta glow" href="guides/{html.escape(g["slug"])}/">Read Blueprint →</a>'
            f'<a class="hero-cta" href="guides/{html.escape(g["slug"])}.md" target="_blank" rel="noopener noreferrer" data-mw-kpi="pb-raw">Raw .md ↗</a>'
            f'</div></article>'
            for g in guides
        )
        blueprints_section = (
            '<section class="section-block" id="blueprints">'
            '<div class="sec-head"><div>'
            '<div class="micro-kicker">DEEP ARCHITECTURAL BLUEPRINTS (HUB &amp; SPOKE)</div>'
            f'<h2 class="sec-title">{len(guides)} On-Demand Engineering Blueprints</h2>'
            '<p class="sec-sub">Full-length architectural guides fetched on demand so /playbook.md stays compact.</p>'
            '</div></div>'
            f'<div class="pb-grid">{bp_cards}</div>'
            '</section>'
        )
        guide_by_slug = {g["slug"]: g for g in guides if isinstance(g, dict) and g.get("slug")}
        verified_symbols = (
            ("MTL4CounterHeap", "darwin-io-tdp-runtime", "Hardware timestamp counter heap used to verify non-zero GPU pass time before toggling render passes or denoisers."),
            ("KK_WORKAROUND_13", "mach-vm-uma", "Workaround for Metal 4 16-bit index buffer OOB garbage and >=4 GiB slab offsets via canonical 64-256 MiB slabs."),
            ("FB22683138", "air-mtlb-archives", "macOS 26 concurrent MTL4Compiler heap corruption erratum (KK_WORKAROUND_11); serialize or isolate compiler instances."),
            ("PTHREAD_YIELD_TO_ZERO=0", "darwin-scheduler-present", "Avoids XNU sched_yield() -> swtch_pri(0) 10 ms DEPRESSPRI priority-depression trap logged in WinMac #623."),
            ("WINMAC_METAL_SMALL_ATOMICS", "shaders-air-agx", "Promotes UAV 8/16-bit integer textures to R32Uint/R32Sint at creation to eliminate Apple9/M4 atomic page faults (WinMac #700)."),
            ("GroupsStateAcrossBarrier", "metal4-sync-compute-tbdr", "Narrow shader-reflection trigger applying the 512-threadgroup coherent compute cap strictly on Apple9 M3/M4 without penalizing Apple10+."),
            ("MTLResidencySet", "residency-heaps-uma", "Explicit Metal 3/4 resource residency container required to stay inside macOS's ~11.84 GiB working-set limit on 16 GB Macs."),
            ("HW-TSO", "aot-hw-tso-post-rosetta", "Apple Silicon hardware total-store-order memory mode used by static ARM64 AOT guest threads post-Rosetta."),
            ("TBDR", "tbdr-pass-fusion", "Tile-Based Deferred Rendering architecture governing pass fusion, memoryless render targets, and tile-memory limits across M1-M6."),
            ("MTLAccelerationStructure", "rt-bvh-metalfx-denoised", "Metal hardware ray-tracing BLAS/TLAS primitive compacted into MTLHeapTypePlacement on Apple9-11 GPUs."),
            ("MTLFXTemporalScaler", "upscaling-nax-metalfx", "MetalFX temporal reconstruction contract paired with HDR10 and FSR 4 INT8 NAX pipelines on Apple Silicon."),
            ("MTL4CommandAllocator", "cpu-wall-hle-offloads", "Metal 4 per-thread command memory allocator enabling lock-free parallel encoding to break the single-thread CPU wall."),
            ("BAREMETAL_TEXTURE_AT_REST", "streaming-upload-cpu-sync", "Amortized 1/8 idle-texture dirty-list pruning (-94.7% comparisons, ~-6.1 ms/f M4 Max; BareMetalVI #1205)."),
            ("raster_order_group", "agx-wave32-rog-invariance", "TBDR per-pixel serialization replacing 64-bit atomic spinlocks on Apple7/Apple8 (4.3-4.8x GPU speedup; HybridMac)."),
            ("LeastValidPointerValue", "zero-wine-jit-crossarch", "Swift 0x100000000 extra-inhabitant threshold crashing ARM64 Wine <4 GiB mallocs (ZverDVD #36: 11/36->0/36 via single-threaded malloc_zones[0] rotation)."),
            ("tile_kinds", "tbdr-tile-sizing-indirect-icb", "Welch-gated per-pass TBDR tile-size table (WinMac #948 -0.923 ms/f, Hayt #200 +1.55% med FPS, 16,994 px bit-exact) plus full-SIMD 8x8 dispatch sizing."),
            ("FG_COMPOSITION_STALL_MS", "fg-ane-vrr-pacing", "1500 ms composition / 2000 ms slot timeout guard (Hayt #241) paired with 3-way ANE XPC offload (#236) and VRR obs_least / way pacing recovery (FG-active only)."),
        )
        sym_rows = "".join(
            f'<tr>'
            f'<td><code>{html.escape(sym)}</code></td>'
            f'<td>{html.escape(mech)}</td>'
            f'<td><a class="mt-src" href="guides/{html.escape(g_slug)}/">{html.escape(guide_by_slug[g_slug]["title"])} →</a></td>'
            f'</tr>'
            for sym, g_slug, mech in verified_symbols
            if g_slug in guide_by_slug
        )
        if sym_rows:
            symbol_index_section = (
                '<section class="section-block" id="symbol-index">'
                '<div class="sec-head"><div>'
                '<div class="micro-kicker">STATIC QUICK INDEX · VERIFIED PLAYBOOK SYMBOLS &amp; UPSTREAM ERRATA</div>'
                '<h2 class="sec-title">Symbol &amp; Upstream Issue Quick Index</h2>'
                '<p class="sec-sub">Direct canonical routes from exact Metal 4 APIs, Darwin flags, and Apple Feedback IDs to their owning Blueprint.</p>'
                '</div></div>'
                '<div class="hw-table-wrap">'
                '<table class="hw-table">'
                '<caption>Verified Metal 3/4 symbols, Darwin flags, and upstream issue workarounds mapped to canonical Playbook Blueprints.</caption>'
                '<thead><tr><th scope="col">Symbol / Flag / Erratum</th><th scope="col">Verified Mechanism</th><th scope="col">Owning Blueprint</th></tr></thead>'
                f'<tbody>{sym_rows}</tbody>'
                '</table>'
                '</div>'
                '</section>'
            )

    shared_n = sum(1 for b in bottlenecks if b["track"] == "shared")
    native_n = sum(1 for b in bottlenecks if b["track"] == "native")
    fast_n = sum(1 for b in bottlenecks if b["track"] == "fast_track")

    primary_img = _primary_image_obj(site_root, img_size, page_title)
    jsonld = json.dumps(
        {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "WebPage",
                    "@id": f"{canonical}#webpage",
                    "url": canonical,
                    "name": page_title,
                    "description": page_desc,
                    "inLanguage": "en",
                    "isPartOf": {"@id": f"{site_root}/#website"},
                    "primaryImageOfPage": primary_img,
                    "thumbnailUrl": f"{site_root}/assets/miami-night.jpg",
                    "mainEntity": {"@id": f"{canonical}#article"},
                },
                {
                    "@type": "TechArticle",
                    "@id": f"{canonical}#article",
                    "url": canonical,
                    "headline": page_title,
                    "description": page_desc,
                    "image": primary_img,
                    "mainEntityOfPage": {"@id": f"{canonical}#webpage"},
                    "inLanguage": "en",
                    "datePublished": "2026-12-04T14:30:00Z",
                    "dateModified": pm["updated_utc"],
                    "proficiencyLevel": "Expert",
                    "isPartOf": {"@id": f"{site_root}/#website"},
                    "author": org_entity,
                    "publisher": org_entity,
                    "keywords": ["Apple Silicon", "Metal 4", "Direct Metal", "MTLResidencySet", "Wave32", "Wave64", "Unified Memory", "KosmicKrisp", "MetalFX", "macOS"],
                },
                {
                    "@type": "BreadcrumbList",
                    "itemListElement": [
                        {"@type": "ListItem", "position": 1, "name": "MetalWatch VI", "item": f"{site_root}/"},
                        {"@type": "ListItem", "position": 2, "name": "Porting Playbook", "item": canonical},
                    ],
                },
            ],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("</", "<\\/")

    pb_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(page_title)}</title>
  <meta name="description" content="{html.escape(page_desc)}">
  <meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1">
  <link rel="canonical" href="{html.escape(canonical)}">
  <link rel="alternate" type="text/markdown" title="MetalWatch-VI AI Agent Playbook (Markdown)" href="{html.escape(raw_md_url)}">
  <link rel="alternate" type="application/json" title="MetalWatch-VI Playbook Schema v{html.escape(pb_schema)} (JSON)" href="{html.escape(raw_json_url)}">
  <link rel="alternate" type="text/plain" title="LLMs Guide" href="{html.escape(site_root)}/llms.txt">
  <meta name="theme-color" content="#0a0a10">
  <meta name="application-name" content="MetalWatch VI">
  <link rel="icon" href="../favicon.ico?v=2" sizes="48x48">
  <link rel="icon" type="image/svg+xml" href="../assets/favicon.svg?v=2">
  <link rel="icon" type="image/png" sizes="48x48" href="../assets/favicon-48.png?v=2">
  <link rel="icon" type="image/png" sizes="96x96" href="../assets/favicon-96.png?v=2">
  <link rel="icon" type="image/png" sizes="192x192" href="../assets/favicon-192.png?v=2">
  <link rel="apple-touch-icon" sizes="180x180" href="../assets/apple-touch-icon.png?v=2">
  <meta property="og:type" content="article">
  <meta property="og:site_name" content="MetalWatch VI">
  <meta property="og:title" content="{html.escape(page_title)}">
  <meta property="og:description" content="{html.escape(page_desc)}">
  <meta property="og:url" content="{html.escape(canonical)}">
  <meta property="og:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta property="og:image:width" content="{img_w}">
  <meta property="og:image:height" content="{img_h}">
  <meta property="og:image:alt" content="{html.escape(page_title)}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{html.escape(page_title)}">
  <meta name="twitter:description" content="{html.escape(page_desc)}">
  <meta name="twitter:image" content="{html.escape(site_root)}/assets/miami-night.jpg">
  <meta name="twitter:image:alt" content="{html.escape(page_title)}">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../style.css?v={css_ver}">
  <link rel="stylesheet" href="../hubs.css?v={hubs_css_ver}">
  <link rel="stylesheet" href="../playbook.css?v={pb_css_ver}">
  <script type="application/ld+json">{jsonld}</script>
  <script>try{{if(localStorage.getItem('mw-theme')==='light')document.documentElement.setAttribute('data-theme','light');}}catch(_){{}}</script>{analytics_tag}
</head>
<body>
  <a class="skip-link" href="#agent-box">Skip to Playbook</a>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand-group">
        <a href="../" class="brand">
          <svg class="brand-ring" viewBox="0 0 28 28" fill="none" aria-hidden="true">
            <defs><linearGradient id="logoGrad" x1="0" y1="0" x2="28" y2="28" gradientUnits="userSpaceOnUse"><stop offset="0%" stop-color="#8b5cf6"/><stop offset="52%" stop-color="#ec4899"/><stop offset="100%" stop-color="#fb923c"/></linearGradient></defs>
            <circle cx="14" cy="14" r="10.5" stroke="url(#logoGrad)" stroke-width="3.6" stroke-dasharray="52 14" stroke-linecap="round"/>
          </svg>
          <span>MetalWatch <span class="brand-vi">VI</span></span>
        </a>
        <nav class="nav-links" aria-label="Playbook sections">
          <a href="../">← Tracker</a>
          {('<a href="#blueprints">Blueprints</a>' if guides else '')}
          <a href="#quick-wins">Patterns</a>
          <a href="#bottlenecks">Bottlenecks</a>
          <a href="#traps">Traps</a>
          <a href="#dead-ends">Dead Ends</a>
        </nav>
      </div>
      <div class="topbar-right">
        <a class="icon-btn" href="../playbook.md" target="_blank" rel="noopener noreferrer" data-mw-kpi="pb-raw">playbook.md ↗</a>
        <button id="pb-theme-toggle" class="icon-btn circle" type="button" aria-label="Toggle theme">☾</button>
      </div>
    </div>
    <nav class="mobile-nav" aria-label="Quick sections">
      <a href="../">← Tracker</a>
      <a href="#agent-box">AI Agent</a>
      {('<a href="#blueprints">Blueprints</a>' if guides else '')}
      <a href="#quick-wins">Quick Wins</a>
      <a href="#bottlenecks">3-Track Matrix</a>
      <a href="#traps">Traps &amp; Errata</a>
      <a href="#limits">M1–M6 Limits</a>
      <a href="#dead-ends">Dead Ends</a>
      <a href="#hypotheses">Hypotheses</a>
      <a href="#architectures">Architectures</a>
    </nav>
  </header>

  <main class="container main-wrap">
    <section class="hub-hero">
      <div class="hub-crumb"><a href="../">MetalWatch VI</a> / Apple Silicon Porting Playbook (Schema v{html.escape(pb_schema)})</div>
      <div class="micro-kicker">ENGINEERING DOSSIER ({html.escape(pm["version"])}) · UPDATED <time datetime="{html.escape(pm["updated_utc"])}">{html.escape(pm["updated_utc"])}</time></div>
      <h1 class="hub-h1">{html.escape(pm["title"])}</h1>
      <p class="rc-summary">{html.escape(pm["subtitle"])}</p>
      <div class="pill-row" style="margin-top:12px" data-nosnippet>
        <span class="pill verified">{mac_n} Mac-Verified Patterns</span>
        {(f'<span class="pill hybrid">{adj_n} Mac-Verified Adjacent</span>' if adj_n > 0 else '')}
        <span class="pill xbox">{docs_guest_n} Apple Docs / Guest Fixes</span>
        <span class="pill ps5">{hyp_n} PC→Mac Hypotheses</span>
        <span class="pill arm64">{bn_n} Bottlenecks (3 Tracks)</span>
        <span class="pill private">{trap_n} Darwin Traps</span>
        <span class="pill hybrid">{err_n} Errata</span>
        <span class="pill warn">{dead_n} Dead Ends</span>
      </div>

      <div class="pb-agent-box" id="agent-box" data-nosnippet>
        <div class="pb-agent-head">
          <span class="pb-agent-kicker">SCHEMA v{html.escape(pb_schema)} · {len(PLAYBOOK_CATALOGS)} CATALOGS · {guides_n} DEEP BLUEPRINTS</span>
          <span class="pill verified">Zero Game Files · Clean-Room Only</span>
        </div>
        <h2 class="pb-agent-title">{html.escape(pm["agent_headline"])}</h2>
        <p class="pb-agent-pitch">{html.escape(pm["agent_pitch"])}</p>
        <div class="pb-agent-actions">
          <button type="button" id="pb-copy-md" class="hero-cta glow" style="cursor:pointer">Copy Playbook overview (.md)</button>
          <button type="button" id="pb-copy-agents" class="hero-cta" style="cursor:pointer">Copy AGENTS.md Snippet</button>
          <button type="button" id="pb-copy-curl" class="hero-cta" style="cursor:pointer">Copy curl command</button>
          <a class="hero-cta" href="index.md" target="_blank" rel="noopener noreferrer" data-mw-kpi="pb-raw">Router /index.md ↗</a>
          <a class="hero-cta" href="delta.md" target="_blank" rel="noopener noreferrer" data-mw-kpi="pb-raw">Delta /delta.md ↗</a>
          <a class="hero-cta" href="../playbook.md" target="_blank" rel="noopener noreferrer" data-mw-kpi="pb-raw">Open /playbook.md ↗</a>
          <a class="hero-cta" href="../playbook.json" target="_blank" rel="noopener noreferrer" data-mw-kpi="pb-raw">Open /playbook.json ↗</a>
          <a class="hero-cta" href="{html.escape(tip_issue)}" target="_blank" rel="noopener noreferrer">Submit Trick / Feedback ↗</a>
        </div>
        <div class="mc-hubs" aria-label="Markdown catalogs">{catalog_links}</div>
        <div class="pb-cmd-strip" aria-label="curl command">{html.escape(curl_cmd)}</div>
        <details class="pb-qs" open>
          <summary><span>What's New in {html.escape(pm["version"])} ({html.escape(pm["updated_utc"][:10])})</span><span style="font-family:var(--font-mono);color:var(--pink)">+</span></summary>
          <ol>{wn_items}</ol>
        </details>
        <details class="pb-qs">
          <summary><span>Agent Quick-Start Protocol ({len(pm["agent_quickstart"])} Rules embedded in /playbook.md)</span><span style="font-family:var(--font-mono);color:var(--pink)">+</span></summary>
          <ol>{qs_items}</ol>
        </details>
        <details class="pb-qs">
          <summary><span>Symptom -&gt; ID Routing Table ({len(pm.get("routing_table", []))} Fast Lookups)</span><span style="font-family:var(--font-mono);color:var(--pink)">+</span></summary>
          <div class="hw-table-wrap" style="margin-top:10px">
            <table class="hw-table pb-rt">
              <thead><tr><th scope="col">Observed macOS Symptom / Wall</th><th scope="col">Jump Directly To</th></tr></thead>
              <tbody>{rt_rows}</tbody>
            </table>
          </div>
        </details>
      </div>
    </section>

    <div class="pb-filter-bar" id="pb-filter-bar" role="region" aria-label="Playbook filters">
      <div class="pb-filter-row">
        <span class="pb-filter-label">Chip</span>
        <button type="button" class="pb-f-pill active" data-f-chip="all">All</button>
        <button type="button" class="pb-f-pill" data-f-chip="M1">M1</button>
        <button type="button" class="pb-f-pill" data-f-chip="M2">M2</button>
        <button type="button" class="pb-f-pill" data-f-chip="M3">M3</button>
        <button type="button" class="pb-f-pill" data-f-chip="M4">M4</button>
        <button type="button" class="pb-f-pill" data-f-chip="M5">M5</button>
        <button type="button" class="pb-f-pill" data-f-chip="M6">M6</button>
        <span class="pb-filter-label" style="margin-left:8px">Stack</span>
        <button type="button" class="pb-f-pill active" data-f-stack="all">All Stacks</button>
        <button type="button" class="pb-f-pill" data-f-stack="arm64">Pure ARM64</button>
        <button type="button" class="pb-f-pill" data-f-stack="hybrid">Hybrid Wine</button>
        <button type="button" class="pb-f-pill" data-f-stack="d3dmetal">D3D12/D3DMetal</button>
        <button type="button" class="pb-f-pill" data-f-stack="mvk">MoltenVK/KK</button>
      </div>
      <div class="pb-filter-row">
        <span class="pb-filter-label">Evidence</span>
        <button type="button" class="pb-f-pill active" data-f-ev="all">All</button>
        <button type="button" class="pb-f-pill" data-f-ev="mac_verified">Mac Verified</button>
        <button type="button" class="pb-f-pill" data-f-ev="mac_verified_adjacent">Mac Adjacent</button>
        <button type="button" class="pb-f-pill" data-f-ev="apple_docs,guest_exact">Apple Docs / Guest</button>
        <button type="button" class="pb-f-pill" data-f-ev="pc_verified_mac_untested">PC→Mac Hypothesis</button>
        <button type="button" class="pb-f-pill" data-f-ev="hypothesis">Moonshot</button>
        <input id="pb-search" class="pb-search-input" type="search" placeholder="Search ID, flag, file, symptom... (press /)" aria-label="Search playbook entries">
        <button type="button" id="pb-expand-toggle" class="rc-btn">Expand All</button>
        <span id="pb-match-count" class="pb-match-count" aria-live="polite"></span>
      </div>
    </div>

    {blueprints_section}

    {symbol_index_section}

    <section class="section-block" id="quick-wins">
      <div class="sec-head"><div>
        <div class="micro-kicker">BLOCK 1 · VERIFIED APPLE SILICON PATTERNS (TIER 0 -&gt; TIER 3)</div>
        <h2 class="sec-title">{len(patterns)} Atomic Verified Patterns Worth Porting</h2>
        <p class="sec-sub">Mac-verified patches, Apple Silicon docs rules, and guest-exact decoder/ISA fixes. Enforce DO NOT COMBINE WITH edges before toggling.</p>
      </div></div>
      {"".join(tier_blocks)}
      {baseline_note}
    </section>

    <section class="section-block" id="bottlenecks">
      <div class="sec-head">
        <div>
          <div class="micro-kicker">BLOCK 2 · THREE-TRACK ENGINEERING MATRIX</div>
          <h2 class="sec-title">Remaining Walls Blocking 30–60 Native FPS &amp; 16 GB</h2>
          <p class="sec-sub">Slimmed, de-duplicated bottleneck matrix across Shared GPU/UMA, Pure ARM64, and Fast Track / PS5 with direct #id graph links.</p>
        </div>
        <div class="seg-pills">
          <button class="seg-btn active" type="button" data-pb-filter="all">All ({bn_n})</button>
          <button class="seg-btn" type="button" data-pb-filter="shared">Shared GPU/Metal ({shared_n})</button>
          <button class="seg-btn" type="button" data-pb-filter="native">Pure ARM64 ({native_n})</button>
          <button class="seg-btn" type="button" data-pb-filter="fast_track">Fast Track / PS5 ({fast_n})</button>
        </div>
      </div>
      <div class="hw-table-wrap">
        <table class="hw-table">
          <thead><tr>
            <th scope="col">Track / ID</th><th scope="col">Bottleneck &amp; Repos</th><th scope="col">Status &amp; Measured Wall</th>
            <th scope="col">Attack Summary &amp; Linked IDs</th><th scope="col">Est. Impact</th><th scope="col">Effort</th>
          </tr></thead>
          <tbody id="pb-bn-tbody">{bn_rows}</tbody>
        </table>
      </div>
    </section>

    <section class="section-block" id="traps">
      <div class="sec-head"><div>
        <div class="micro-kicker">BLOCK 3 · PLATFORM LANDMINES, COMPILER ERRATA &amp; GUEST QUIRKS</div>
        <h2 class="sec-title">{trap_n} Darwin/Metal Traps, {err_n} Compiler Errata &amp; {len(guest_quirks)} Guest Quirks</h2>
        <p class="sec-sub">3A: Darwin VM, Metal runtime &amp; silicon microarchitecture traps; 3B: verified MSL/Metal compiler bugs; 3C: clean-room Xbox 1.0.2.1 engine quirks.</p>
      </div></div>
      <div class="pb-grid" id="pb-mount-traps" style="margin-bottom:18px"></div>
      <div class="hw-table-wrap" style="margin-bottom:18px">
        <table class="hw-table">
          <thead><tr>
            <th scope="col">Erratum / Code</th><th scope="col">Affected Chips &amp; OS</th><th scope="col">Compiler Bug</th><th scope="col">Exact Workaround &amp; Related IDs</th>
          </tr></thead>
          <tbody id="pb-mount-errata"></tbody>
        </table>
      </div>
      <div class="hw-table-wrap">
        <table class="hw-table">
          <thead><tr>
            <th scope="col">Xbox 1.0.2.1 Guest Module / ID</th><th scope="col">Observed Symptom</th><th scope="col">Clean-Room Fix &amp; Refs</th>
          </tr></thead>
          <tbody id="pb-mount-guest"></tbody>
        </table>
      </div>
      <noscript><p class="pb-card-meta">JavaScript disabled: read all traps, compiler errata, and guest quirks in <a href="catalog/traps-errata.md">catalog/traps-errata.md</a>.</p></noscript>
    </section>

    <section class="section-block" id="limits">
      <div class="sec-head"><div>
        <div class="micro-kicker">BLOCK 4 · APPLE METAL FEATURE SET TABLES (OCT 23, 2026)</div>
        <h2 class="sec-title">Official Apple7 (M1) -&gt; Apple11 (M6) Porting Limits</h2>
        <p class="sec-sub">Hard silicon capabilities and ceilings that dictate shader lowering, mesh grid splitting, and residency partitioning across M1–M6.</p>
      </div></div>
      <div class="hw-table-wrap">
        <table class="hw-table">
          <thead><tr>
            <th scope="col">Hardware Feature / Limit</th><th scope="col">M1 (A7)</th><th scope="col">M2 (A8)</th>
            <th scope="col">M3/M4 (A9)</th><th scope="col">M5 (A10)</th><th scope="col">M6 (A11)</th><th scope="col">Porting Impact</th>
          </tr></thead>
          <tbody>{limit_rows}</tbody>
        </table>
      </div>
    </section>

    <section class="section-block" id="dead-ends">
      <div class="sec-head"><div>
        <div class="micro-kicker">BLOCK 5 · VERIFIED NEGATIVE RESULTS</div>
        <h2 class="sec-title">{dead_n} Dead Ends - Save Yourself 2 Days</h2>
        <p class="sec-sub">Approaches already benchmarked on Apple Silicon or PC donors that recorded regressions, corruption, or zero gain. Follow Instead see links.</p>
      </div></div>
      <div class="pb-grid" id="pb-mount-dead"></div>
      <noscript><p class="pb-card-meta">JavaScript disabled: read all verified dead ends in <a href="catalog/dead-ends.md">catalog/dead-ends.md</a>.</p></noscript>
    </section>

    <section class="section-block" id="hypotheses">
      <div class="sec-head"><div>
        <div class="micro-kicker">BLOCK 6 · QUARANTINED PC-&gt;MAC HYPOTHESES &amp; APPLE MOONSHOTS</div>
        <h2 class="sec-title">{hyp_n} Untested Hypotheses (1-Hour A/B Validation Required)</h2>
        <p class="sec-sub">Promising PC donor architectures and Apple Metal 4 moonshots quarantined from Block 1 until proven on Apple Silicon UMA via native A/B/B/A runs.</p>
      </div></div>
      {"".join(hyp_blocks)}
    </section>

    <section class="section-block" id="architectures">
      <div class="sec-head"><div>
        <div class="micro-kicker">BLOCK 7 · NEUTRAL STACK COMPARISON &amp; MACOS 27 TOOLING</div>
        <h2 class="sec-title">Architecture Ceilings &amp; Autonomous Profiling Toolkit</h2>
        <p class="sec-sub">Objective engineering trade-offs across all four active Mac compatibility stacks, plus CLI/env-var commands and instrumentation recipes.</p>
      </div><a class="hero-cta" href="../bench/">Analyze Your Log in /bench/ →</a></div>
      <div class="hw-table-wrap">
        <table class="hw-table">
          <thead><tr>
            <th scope="col">Stack</th><th scope="col">Fastest Path to 30 Native FPS</th><th scope="col">16 GB Ceiling</th>
            <th scope="col">Long-Term M3–M6 Ceiling</th><th scope="col">Highest-ROI Joint Work</th>
          </tr></thead>
          <tbody>{arch_rows}</tbody>
        </table>
      </div>
      <div class="pb-diag-list">{diag_rows}</div>
    </section>
  </main>

  <footer class="footer">
    <div class="footer-inner">
      <div>{html.escape(meta["disclaimer"])} · {html.escape(pm["cadence"])}</div>
      <div class="footer-links">
        <a href="../">Full Tracker (EN)</a>
        <a href="../fixes/">Fixes</a>
        <a href="../playbook.md" data-mw-kpi="pb-raw">playbook.md</a>
        <a href="../playbook.json" data-mw-kpi="pb-raw">playbook.json</a>
        <a href="../m1/">M1</a><a href="../m4/">M4</a><a href="../m5/">M5</a><a href="../m6/">M6</a>
        <a href="../llms.txt">llms.txt</a>
        <a href="{gh_url}" target="_blank" rel="noopener noreferrer">GitHub</a>
      </div>
    </div>
  </footer>
  <template id="pb-offline-md">__PB_OFFLINE_MD__</template>
  <script>
  (function(){{
{PLAYBOOK_COPY_JS}
    window._mwPbCopy = copyTxt;
    const mdBtn = document.getElementById('pb-copy-md');
    if (mdBtn) {{
      const offline = window.location.protocol === 'file:';
      if (offline) mdBtn.textContent = 'Copy offline router (.md)';
      const orig = mdBtn.textContent;
      mdBtn.addEventListener('click', () => {{
        if (offline) {{
          copyTxt(document.getElementById('pb-offline-md').content.textContent, mdBtn, orig);
          return;
        }}
        mdBtn.textContent = 'Fetching .md...';
        fetch('../playbook.md').then(r => {{
          if (!r.ok) throw new Error('HTTP ' + r.status);
          return r.text();
        }}).then(txt => copyTxt(txt, mdBtn, orig)).catch(() => {{
          window.open('../playbook.md', '_blank', 'noopener');
          mdBtn.textContent = 'Opened playbook.md ↗';
          setTimeout(() => {{ mdBtn.textContent = orig; }}, 1800);
        }});
      }});
    }}
  }})();
  </script>
  <script src="playbook-data.js?v={pb_data_ver}"></script>
  <script src="playbook.js?v={pb_js_ver}"></script>
  <script>(function(){{__FILE_LINKS_JS__}})();</script>
</body>
</html>
"""
    pb_html = re.sub(r"\n[ \t]+", "\n", pb_html)
    return pb_html.replace("__PB_OFFLINE_MD__", html.escape(playbook_index_md)).replace("__FILE_LINKS_JS__", FILE_LINKS_JS)


def build_sitemap_xml(meta, site_root, playbook=None):
    def _norm_lastmod(raw, fallback):
        s = str(raw or "").strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", s):
            return s
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return f"{s}T00:00:00Z"
        return fallback

    lastmod_raw = _norm_lastmod(meta["last_updated_utc"], str(meta["last_updated_utc"]))
    pb_lastmod_raw = _norm_lastmod(((playbook or {}).get("meta") or {}).get("updated_utc"), lastmod_raw)
    bench_lastmod_raw = pb_lastmod_raw if pb_lastmod_raw >= "2026-12-11T00:00:00Z" else "2026-12-11T00:00:00Z"
    lastmod = html.escape(lastmod_raw)
    pb_lastmod = html.escape(pb_lastmod_raw)
    bench_lastmod = html.escape(bench_lastmod_raw)
    alt_links = "\n".join(
        [
            f'    <xhtml:link rel="alternate" hreflang="{lc}" href="{html.escape(lang_canonical_url(site_root, lc))}"/>'
            for lc in SUPPORTED_LANGS
        ]
        + [f'    <xhtml:link rel="alternate" hreflang="x-default" href="{html.escape(site_root + "/")}"/>']
    )
    url_blocks = []
    for lc in SUPPORTED_LANGS:
        loc = html.escape(lang_canonical_url(site_root, lc))
        prio = "1.0" if lc == "en" else "0.9"
        url_blocks.append(
            f"  <url>\n"
            f"    <loc>{loc}</loc>\n"
            f"    <lastmod>{lastmod}</lastmod>\n"
            f"    <changefreq>daily</changefreq>\n"
            f"    <priority>{prio}</priority>\n"
            f"{alt_links}\n"
            f"  </url>"
        )
    url_blocks.append(
        f"  <url>\n"
        f"    <loc>{html.escape(site_root + '/compare/')}</loc>\n"
        f"    <lastmod>{lastmod}</lastmod>\n"
        f"    <changefreq>daily</changefreq>\n"
        f"    <priority>0.9</priority>\n"
        f"  </url>"
    )
    url_blocks.append(
        f"  <url>\n"
        f"    <loc>{html.escape(site_root + '/16gb/')}</loc>\n"
        f"    <lastmod>{lastmod}</lastmod>\n"
        f"    <changefreq>daily</changefreq>\n"
        f"    <priority>0.9</priority>\n"
        f"  </url>"
    )
    url_blocks.append(
        f"  <url>\n"
        f"    <loc>{html.escape(site_root + '/fixes/')}</loc>\n"
        f"    <lastmod>{lastmod}</lastmod>\n"
        f"    <changefreq>weekly</changefreq>\n"
        f"    <priority>0.9</priority>\n"
        f"  </url>"
    )
    url_blocks.append(
        f"  <url>\n"
        f"    <loc>{html.escape(site_root + '/air-mod/')}</loc>\n"
        f"    <lastmod>{lastmod}</lastmod>\n"
        f"    <changefreq>weekly</changefreq>\n"
        f"    <priority>0.9</priority>\n"
        f"  </url>"
    )
    for hub in FLAGSHIP_PORT_HUBS:
        url_blocks.append(
            f"  <url>\n"
            f"    <loc>{html.escape(site_root + '/ports/' + hub['slug'] + '/')}</loc>\n"
            f"    <lastmod>{lastmod}</lastmod>\n"
            f"    <changefreq>daily</changefreq>\n"
            f"    <priority>0.9</priority>\n"
            f"  </url>"
        )
    for ck in CHIP_HUBS:
        url_blocks.append(
            f"  <url>\n"
            f"    <loc>{html.escape(site_root + '/' + ck + '/')}</loc>\n"
            f"    <lastmod>{lastmod}</lastmod>\n"
            f"    <changefreq>daily</changefreq>\n"
            f"    <priority>0.85</priority>\n"
            f"  </url>"
        )
    url_blocks.append(
        f"  <url>\n"
        f"    <loc>{html.escape(site_root + '/bench/')}</loc>\n"
        f"    <lastmod>{bench_lastmod}</lastmod>\n"
        f"    <changefreq>weekly</changefreq>\n"
        f"    <priority>0.85</priority>\n"
        f"  </url>"
    )
    url_blocks.append(
        f"  <url>\n"
        f"    <loc>{html.escape(site_root + '/playbook/')}</loc>\n"
        f"    <lastmod>{pb_lastmod}</lastmod>\n"
        f"    <changefreq>weekly</changefreq>\n"
        f"    <priority>0.90</priority>\n"
        f"  </url>"
    )
    for g in ((playbook or {}).get("guides") or []):
        g_lastmod = html.escape(_norm_lastmod(g.get("updated_utc"), pb_lastmod_raw))
        url_blocks.append(
            f"  <url>\n"
            f"    <loc>{html.escape(site_root + '/playbook/guides/' + g['slug'] + '/')}</loc>\n"
            f"    <lastmod>{g_lastmod}</lastmod>\n"
            f"    <changefreq>weekly</changefreq>\n"
            f"    <priority>0.85</priority>\n"
            f"  </url>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"\n'
        '        xmlns:xhtml="http://www.w3.org/1999/xhtml">\n'
        + "\n".join(url_blocks)
        + "\n</urlset>\n"
    )


def build_atom_feed(meta, changelog, site_root):
    updated = html.escape(meta["last_updated_utc"])
    entries = []
    for idx, c in enumerate((changelog or [])[:25]):
        ts = str(c.get("timestamp") or meta["last_updated_utc"])
        title = str(c.get("title") or c.get("text") or "MetalWatch-VI Update")[:140]
        hls = c.get("highlights") or []
        summary = " | ".join(re.sub(r"\*\*(.+?)\*\*", r"\1", str(h)) for h in hls) if hls else str(c.get("text") or "")
        entry_id = f"{site_root}/#changelog-{text_hash(ts + title + str(idx))}"
        entries.append(
            "  <entry>\n"
            f"    <id>{html.escape(entry_id)}</id>\n"
            f"    <title>{html.escape(title)}</title>\n"
            f"    <updated>{html.escape(ts)}</updated>\n"
            f'    <link rel="alternate" href="{html.escape(site_root)}/#changelog"/>\n'
            f"    <summary>{html.escape(summary)}</summary>\n"
            "  </entry>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom">\n'
        f"  <id>{html.escape(site_root)}/</id>\n"
        "  <title>MetalWatch VI - Apple Silicon Compatibility Changelog</title>\n"
        f"  <subtitle>{html.escape(meta['tagline'])}</subtitle>\n"
        f"  <updated>{updated}</updated>\n"
        f'  <link rel="self" type="application/atom+xml" href="{html.escape(site_root)}/feed.xml"/>\n'
        f'  <link rel="alternate" type="text/html" href="{html.escape(site_root)}/"/>\n'
        "  <author><name>MetalWatch-VI</name></author>\n"
        + "\n".join(entries)
        + "\n</feed>\n"
    )


def _badge_text_width(text):
    """Estimate crisp Verdana 11px width in pixels (stdlib-only, zero font deps)."""
    narrow = set("ilI1.,:;|!'`· ")
    wide = set("MWmw%@#&")
    total = 0.0
    for ch in str(text):
        if ch in narrow:
            total += 4.2
        elif ch in wide:
            total += 9.4
        elif ch.isupper():
            total += 7.4
        else:
            total += 6.3
    return int(round(total)) + 14


def render_badge_svg(label, value, color="#ec4899"):
    """Generate a lightweight, shields-style static SVG badge with MetalWatch VI dark theme."""
    lw = max(72, _badge_text_width(label))
    rw = max(56, _badge_text_width(value))
    tw = lw + rw
    lx = lw / 2.0
    rx = lw + (rw / 2.0)
    lbl_esc = html.escape(str(label))
    val_esc = html.escape(str(value))
    col_esc = html.escape(str(color))
    aria = html.escape(f"{label}: {value}")
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{tw}" height="20" role="img" aria-label="{aria}">'
        f'<title>{aria}</title>'
        f'<linearGradient id="s" x2="0" y2="100%">'
        f'<stop offset="0" stop-color="#fff" stop-opacity=".12"/>'
        f'<stop offset="1" stop-opacity=".16"/>'
        f'</linearGradient>'
        f'<clipPath id="r"><rect width="{tw}" height="20" rx="3" fill="#fff"/></clipPath>'
        f'<g clip-path="url(#r)">'
        f'<rect width="{lw}" height="20" fill="#111119"/>'
        f'<rect x="{lw}" width="{rw}" height="20" fill="{col_esc}"/>'
        f'<rect width="{tw}" height="20" fill="url(#s)"/>'
        f'</g>'
        f'<g fill="#fff" text-anchor="middle" font-family="Verdana,Geneva,DejaVu Sans,sans-serif" text-rendering="geometricPrecision" font-size="11">'
        f'<text aria-hidden="true" x="{lx:.1f}" y="15" fill="#010101" fill-opacity=".35">{lbl_esc}</text>'
        f'<text x="{lx:.1f}" y="14" fill="#f4f4f8">{lbl_esc}</text>'
        f'<text aria-hidden="true" x="{rx:.1f}" y="15" fill="#010101" fill-opacity=".35">{val_esc}</text>'
        f'<text x="{rx:.1f}" y="14" fill="#ffffff" font-weight="700">{val_esc}</text>'
        f'</g></svg>\n'
    )


def build_badges(projects, mac_tests, as_of_day=None, meta=None):
    """Build legacy PortWatch % badges plus live MW-Score SVG badges keyed by filename."""
    badges = {}
    mw_by_pid = {}
    is_v21 = str((meta or {}).get("mw_score_mode") or "").strip().lower() == "v21"
    mw_lbl = "MW-Score v2.1" if is_v21 else "MW-Score v2.0"
    for p in projects:
        score = float(p["score"])
        tag, col = _project_badge_tag_color(p)
        badges[f"{p['id']}.svg"] = render_badge_svg("MetalWatch VI", f"{score:.1f}% · {tag}", col)
        if not p.get("archived"):
            mw, _ = resolve_active_mw_scores(p, mac_tests, meta=meta, as_of_day=as_of_day)
            mw_by_pid[p["id"]] = mw
            badges[f"mw-{p['id']}.svg"] = render_badge_svg(
                mw_lbl, f"{mw['score']:.1f} {mw['grade']} · {tag}", col
            )

    native_best = max((p for p in projects if p["track"] == "native"), key=lambda x: x["score"])
    fast_best = max((p for p in projects if p["track"] == "fast_track"), key=lambda x: x["score"])
    badges["native-leader.svg"] = render_badge_svg("Native Metal #1", f"{native_best['name']} {native_best['score']:.1f}%", "#db2777")
    badges["fast-leader.svg"] = render_badge_svg("Fast Track #1", f"{fast_best['name']} {fast_best['score']:.1f}%", "#ea580c")
    badges["benchmarks.svg"] = render_badge_svg("Mac Benchmarks", f"{len(mac_tests)} audited M1-M6", "#7c3aed")

    active_fast = [p for p in projects if not p.get("archived") and p["track"] == "fast_track"]
    active_native = [p for p in projects if not p.get("archived") and p["track"] == "native"]
    if active_fast:
        mw_fast = max(active_fast, key=lambda x: (mw_by_pid[x["id"]]["score"], float(x["score"])))
        fm = mw_by_pid[mw_fast["id"]]
        badges["mw-fast-leader.svg"] = render_badge_svg("Fast Track #1", f"{mw_fast['name']} {fm['score']:.1f} {fm['grade']}", "#7c3aed")
    if active_native:
        mw_nat = max(active_native, key=lambda x: (mw_by_pid[x["id"]]["score"], float(x["score"])))
        nm = mw_by_pid[mw_nat["id"]]
        badges["mw-native-leader.svg"] = render_badge_svg("Native Metal #1", f"{mw_nat['name']} {nm['score']:.1f} {nm['grade']}", "#0284c7")
    return badges


def build_api_latest_json(meta, projects, pc_refs, ps5_tools, changelog, mac_tests, site_root, playbook=None, ecosystem=None):
    """Build clean, versioned static JSON API (docs/api/v1/latest.json) for launchers, bots & trackers."""
    native_sorted = sorted((p for p in projects if p["track"] == "native"), key=lambda x: -float(x["score"]))
    fast_sorted = sorted((p for p in projects if p["track"] == "fast_track"), key=lambda x: -float(x["score"]))
    native_best = native_sorted[0]
    fast_best = fast_sorted[0]
    pub_count = sum(1 for p in projects if not p.get("is_private"))
    priv_count = len(projects) - pub_count

    by_id = {pr["id"]: pr for pr in projects if pr.get("id")}
    as_of_day = str(meta.get("last_updated_utc") or "")[:10]
    proj_out = []
    for p in sorted(projects, key=lambda x: -float(x["score"])):
        mw_res, mw_prev = resolve_active_mw_scores(p, mac_tests, meta=meta, as_of_day=as_of_day)
        mw_v21 = mw_prev if mw_prev is not None else (
            mw_res if str((meta or {}).get("mw_score_mode") or "").strip().lower() == "v21"
            else compute_mw_score_v21(p, mac_tests, as_of_day=as_of_day)
        )
        mw_v22 = compute_mw_score_v22_beta(p, mac_tests, as_of_day=as_of_day)
        proj_out.append({
            "id": p["id"],
            "name": p["name"],
            "repo": p["repo"],
            "url": p["url"],
            "mirror_url": p.get("mirror_url") or "",
            "track": "hybrid" if p.get("pill_override") == "pill_hybrid" else p["track"],
            "arch_pill": p.get("pill_override") or "",
            "archived": bool(p.get("archived")),
            "dump": p["dump"],
            "upstream": p["upstream"],
            "is_private": bool(p.get("is_private")),
            "verification": p["verification"],
            "score": float(p["score"]),
            "mw_score": mw_res["score"],
            "mw_grade": mw_res["grade"],
            "mw_breakdown": mw_res["breakdown"],
            "mw_score_v21": mw_v21["score"],
            "mw_grade_v21": mw_v21["grade"],
            "mw_breakdown_v21": mw_v21["breakdown"],
            "mw_v22_beta": {
                "score": mw_v22["score"],
                "grade": mw_v22["grade"],
                "s_gate_capped": mw_v22["s_gate_capped"],
                "breakdown": mw_v22["breakdown"],
                "coverage": mw_v22["coverage"],
                "axes": mw_v22["axes"],
                "readiness_hints": mw_v22.get("readiness_hints") or [],
            },
            "activity_status": mw_res["activity_status"],
            "playable": bool((p.get("scoring") or {}).get("playable")),
            "milestone": p["milestone"],
            "reviewed_date": p.get("reviewed_date") or "",
            "builds_on_this": resolve_builds_on_this(p, by_id),
            "permalink": f"{site_root}/#proj-{p['id']}",
            "badge_url": f"{site_root}/badges/{p['id']}.svg",
        })

    payload = {
        "schema_version": "1.0",
        "project": "MetalWatch-VI",
        "site_url": f"{site_root}/",
        "last_updated_utc": meta["last_updated_utc"],
        "portwatch_synced_utc": meta.get("portwatch_synced_utc", meta["last_updated_utc"]),
        "mw_score_mode": str(meta.get("mw_score_mode") or "v20"),
        "mw_score_preview_until": str(meta.get("mw_score_preview_until") or ""),
        "mw_score_beta": str(meta.get("mw_score_beta") or ""),
        "mw_score_beta_target": str(meta.get("mw_score_beta_target") or ""),
        "policy": meta["disclaimer"],
        "counts": {
            "projects_total": len(projects),
            "projects_public": pub_count,
            "projects_private": priv_count,
            "native_track": len(native_sorted),
            "fast_track": len(fast_sorted),
            "mac_tests": len(mac_tests),
        },
        "leaders": {
            "native": {"id": native_best["id"], "name": native_best["name"], "score": float(native_best["score"]), "verification": native_best["verification"], "milestone": native_best["milestone"]},
            "fast_track": {"id": fast_best["id"], "name": fast_best["name"], "score": float(fast_best["score"]), "verification": fast_best["verification"], "milestone": fast_best["milestone"]},
            "pc_ceiling": pc_refs[0] if pc_refs else None,
        },
        "endpoints": {
            "wire": f"{site_root}/latest.txt",
            "progress": f"{site_root}/progress.json",
            "feed": f"{site_root}/feed.xml",
            "llms": f"{site_root}/llms.txt",
            "playbook_html": f"{site_root}/playbook/",
            "playbook_index_md": f"{site_root}/playbook/index.md",
            "playbook_delta_md": f"{site_root}/playbook/delta.md",
            "playbook_md": f"{site_root}/playbook.md",
            "playbook_json": f"{site_root}/playbook.json",
            "badges_summary": {
                "native_leader": f"{site_root}/badges/native-leader.svg",
                "fast_leader": f"{site_root}/badges/fast-leader.svg",
                "benchmarks": f"{site_root}/badges/benchmarks.svg",
            },
        },
        "playbook": {
            "version": (playbook or {}).get("meta", {}).get("version", ""),
            "updated_utc": (playbook or {}).get("meta", {}).get("updated_utc", ""),
            "blueprints": [
                {"slug": g["slug"], "title": g["title"], "priority": g["priority"], "md_url": f"{site_root}/playbook/guides/{g['slug']}.md"}
                for g in ((playbook or {}).get("guides") or [])
            ],
        },
        "ecosystem": {
            "launchers": [
                {"id": l["id"], "name": l["name"], "version": l["version"], "repo": l["repo"], "releases_url": l["releases_url"], "release_date": l["release_date"]}
                for l in ((ecosystem or {}).get("launchers") or [])
            ],
        },
        "projects": proj_out,
        "mac_tests": mac_tests,
        "pc_refs": pc_refs,
        "ps5_tools": ps5_tools,
        "recent_changelog": (changelog or [])[:8],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def build_latest_txt(meta, projects, pc_refs, changelog, mac_tests, site_root):
    """Generate a compact plain-text wire (docs/latest.txt) for journalists, X accounts, YouTubers & curl."""
    native_best = max((p for p in projects if p["track"] == "native"), key=lambda x: x["score"])
    fast_best = max((p for p in projects if p["track"] == "fast_track"), key=lambda x: x["score"])
    pc_top = max(pc_refs, key=lambda x: x["score"])
    pub_n = sum(1 for p in projects if not p.get("is_private"))
    priv_n = len(projects) - pub_n
    gh_url = f"https://github.com/{meta['repo_slug']}"

    lines = [
        f"METALWATCH-VI WIRE - {meta['last_updated_utc']}",
        f"Dashboard: {site_root}/ (EN · ES · FR · DE · PT)",
        f"Fast Track #1:   {fast_best['name']} ({fast_best['score']:.1f}% · {fast_best['verification']}) - {fast_best['milestone']}",
        f"Native Metal #1: {native_best['name']} ({native_best['score']:.1f}% · {native_best['verification']}) - {native_best['milestone']}",
        f"PC #1 Ceiling:   {pc_top['name']} ({pc_top['score']:.1f}% · {pc_top['fps']} · {pc_top['gpu']})",
        f"Coverage: {len(projects)} Apple Silicon projects ({pub_n} open-source, {priv_n} private) · {len(mac_tests)} audited M1-M6 Mac benchmarks",
        "",
        "Latest updates:",
    ]
    if changelog and (changelog[0].get("highlights") or []):
        c0 = changelog[0]
        if c0.get("delta"):
            lines.append(f"Delta ({c0.get('date', '')}): {c0['delta']}")
        for hl in c0.get("highlights") or []:
            hl_clean = re.sub(r"\*\*(.+?)\*\*", r"\1", str(hl))
            lines.append(f"* {hl_clean}")
        lines.append("")
        lines.append("Earlier updates:")
        for c in (changelog or [])[1:4]:
            headline = str(c.get("title") or c.get("text") or "").strip()
            if len(headline) > 150:
                headline = headline[:147].rstrip() + "..."
            lines.append(f"- [{c.get('date', '')}] {headline}")
    else:
        for c in (changelog or [])[:3]:
            headline = str(c.get("title") or c.get("text") or "").strip()
            if len(headline) > 150:
                headline = headline[:147].rstrip() + "..."
            lines.append(f"- [{c.get('date', '')}] {headline}")
    lines += [
        "",
        f"JSON API: {site_root}/api/v1/latest.json",
        f"Submit Mac test or private fork: {gh_url}/issues/new/choose",
        "Policy: Text metadata & public benchmarks only. Zero game files, binaries, shaders, keys, screenshots, videos, or download links.",
    ]
    return "\n".join(lines) + "\n"


def build_llms_txt(meta, projects, pc_refs, ps5_tools, mac_tests, site_root, playbook=None, ecosystem=None):
    active_projects = [p for p in projects if not p.get("archived")]
    active_count = len(active_projects)
    archived_count = len(projects) - active_count
    as_of_day = str(meta.get("last_updated_utc") or "")[:10]
    mw_by_pid = {p["id"]: resolve_active_mw_scores(p, mac_tests, meta=meta, as_of_day=as_of_day)[0] for p in active_projects}

    ver_lbl = _mw_version_label(meta)
    def _mw_tag(p):
        m = mw_by_pid.get(p["id"]) or resolve_active_mw_scores(p, mac_tests, meta=meta, as_of_day=as_of_day)[0]
        return f"{ver_lbl} {m['score']:.1f}/100 ({m['grade']} · {p['verification']})"

    native_top = sorted(
        (p for p in active_projects if p["track"] == "native"),
        key=lambda x: (0 if x.get("verification") == "Verified" else 1, -mw_by_pid[x["id"]]["score"], -float(x["score"]), x["id"]),
    )[:6]
    fast_top = sorted(
        (p for p in active_projects if p["track"] == "fast_track"),
        key=lambda x: (0 if x.get("verification") == "Verified" else 1, -mw_by_pid[x["id"]]["score"], -float(x["score"]), x["id"]),
    )[:6]
    rec_24, rec_24_reason = recommend_port(projects, mac_tests, ram_gb=24, track="fast_track", as_of=as_of_day)
    rec_16, rec_16_reason = recommend_port(projects, mac_tests, ram_gb=16, as_of=as_of_day)
    rec_arm64, rec_arm64_reason = recommend_port(projects, mac_tests, zero_wine=True, as_of=as_of_day)
    lch_24, _ = recommend_port(projects, mac_tests, ram_gb=24, track="fast_track", require_launcher=True, ecosystem=ecosystem, as_of=as_of_day)
    lch_16, _ = recommend_port(projects, mac_tests, ram_gb=16, require_launcher=True, ecosystem=ecosystem, as_of=as_of_day)
    lch_arm64, _ = recommend_port(projects, mac_tests, zero_wine=True, require_launcher=True, ecosystem=ecosystem, as_of=as_of_day)
    vodka = next((p for p in active_projects if p.get("id") == "vodka-macos"), None)

    rec_24_line = (
        f"- Best 24 GB+ Fast Track port: {rec_24['name']} - {_mw_tag(rec_24)} ({rec_24_reason}) | {site_root}/compare/"
        if rec_24 else f"- Best 24 GB+ Fast Track port: {rec_24_reason} | {site_root}/compare/"
    )
    if rec_16:
        r16_extra = "; WINMAC_SET=16gb" if rec_16["id"] == "winmac-sahib453" else f"; {rec_16_reason}"
        rec_16_line = f"- Best 16-18 GB port: {rec_16['name']} - {_mw_tag(rec_16)}{r16_extra} | {site_root}/16gb/"
    else:
        rec_16_line = f"- Best 16-18 GB port: {rec_16_reason} | {site_root}/16gb/"
    if rec_arm64:
        rarm_extra = "; ~9.4-9.6 GB wired" if rec_arm64["id"] == "baremetalvi" else f"; {rec_arm64_reason}"
        rec_arm64_line = f"- Best zero-Wine Pure ARM64 port: {rec_arm64['name']} - {_mw_tag(rec_arm64)}{rarm_extra} | {site_root}/compare/#winmac-vs-baremetalvi"
    else:
        rec_arm64_line = f"- Best zero-Wine Pure ARM64 port: {rec_arm64_reason} | {site_root}/compare/#winmac-vs-baremetalvi"

    launcher_choices = {}

    def add_runner(project, use):
        if project:
            launcher_choices.setdefault(project["name"], []).append(use)

    add_runner(lch_24, "24 GB+ Fast Track")
    add_runner(lch_16, "16-18 GB")
    if vodka and get_supported_launchers(vodka["id"], ecosystem=ecosystem):
        add_runner(vodka, "CrossArch")
    add_runner(lch_arm64, "Pure ARM64")
    lch_parts = [f"{name} ({', '.join(uses)})" for name, uses in launcher_choices.items()]
    lch_line = (
        f"- Americas Launcher MacOS runner pick: {', '.join(lch_parts)} | {site_root}/compare/#launchers"
        if lch_parts
        else f"- Americas Launcher MacOS runner pick: {site_root}/compare/#launchers"
    )
    hybrid_lines = []
    if rec_24:
        alt_24 = next((p for p in fast_top if eligible_project(p) and p["id"] != rec_24["id"]), None)
        hybrid_lines.append(f"- Fast Track options: {fast_track_choices(rec_24, rec_16, alt_24)} | {site_root}/compare/")

    flagship_hub_links = ", ".join(
        f"{site_root}/ports/{h['slug']}/ ({h['short']})" for h in FLAGSHIP_PORT_HUBS
    )
    _latest_16, best_16_med, best_16_avg = compute_16gb_peaks(mac_tests)
    peak_16_bit = ""
    if best_16_med and best_16_avg:
        peak_16_bit = (
            f" Verified 16 GB native peaks: {float(best_16_med['fps_median']):.1f} med FPS "
            f"({best_16_med['project']}, {best_16_med['mac']} {int(best_16_med['ram_gb'])} GB) and "
            f"{float(best_16_avg['fps_avg']):.1f} avg FPS ({best_16_avg['project']}, {best_16_avg['mac']} {int(best_16_avg['ram_gb'])} GB)."
        )

    lines = [
        "# MetalWatch-VI",
        "",
        f"> {meta['tagline']}",
        "",
        "## Core Metric Definitions",
        "- Native FPS: real rendered frames per second on Apple Silicon with Frame Generation / MetalFX Frame Interpolation excluded (median `med` and mean `avg` are always reported separately).",
        "- Pure ARM64: native macOS ARM64 execution directly onto Metal with zero Wine, zero Rosetta 2, and zero D3DMetal/GPTK.",
        f"- {ver_lbl}: 0-100 Apple Silicon rubric (Grades S to D; 0-30 pre-playable milestones, 30+70 playable pillars from stock-only verified native runs across Native Perf + 1% low, Visuals/RT, Hitch-Capped Endurance, Breadth/Exact 16 GB, Native Arch, and Accessibility minus active penalties; Grade S requires 40+ native FPS & 25+ 1% low FG=off; self-reported caps at 52.0 C-).",
        "",
        f"- Canonical URL: {site_root}/",
        f"- Localized editions: {site_root}/ (EN), {site_root}/es/ (ES), {site_root}/fr/ (FR), {site_root}/de/ (DE), {site_root}/pt/ (PT)",
        f"- Dedicated chip guides: {site_root}/16gb/ (16 GB Guide), {', '.join(f'{site_root}/{ck}/' for ck in CHIP_HUBS)}",
        f"- Side-by-Side Port Comparison: {site_root}/compare/",
        f"- Apple Silicon Log Analyzer (Anti-FG & Playbook Matcher): {site_root}/bench/",
        f"- Flagship Port Hubs ({len(FLAGSHIP_PORT_HUBS)}): {flagship_hub_links}",
        f"- Troubleshooting, Crashes & Archived Repo Successors: {site_root}/fixes/",
        f"- MacBook Air M4 & M5 Thermal Pad Mod Guide (16 GB / 24 GB / 32 GB): {site_root}/air-mod/",
        f"- Last updated (UTC): {meta['last_updated_utc']}",
        f"- Tracked Apple Silicon projects: {len(projects)} ({active_count} active, {archived_count} archived) | Audited M1-M6 Mac benchmarks: {len(mac_tests)}",
        f"- Policy: {meta['disclaimer']}",
        "",
        "## Key Citation Anchors (Canonical URLs)",
        f"- 16 GB Verified M6 & M1-M6 Runs: {site_root}/16gb/#m6-16gb",
        f"- WinMac vs BareMetalVI Head-to-Head: {site_root}/compare/#winmac-vs-baremetalvi",
        f"- Mac Launchers (Americas Launcher MacOS vs WinMac.app): {site_root}/compare/#launchers",
        f"- Americas Launcher MacOS Troubleshooting & Shared Saves: {site_root}/fixes/#americas-launcher-macos",
        f"- MacBook Air M2-M5 Pad Thickness & Temps Table: {site_root}/air-mod/#m5-thickness-table",
        f"- Playbook Symbol & Upstream Issue Quick Index: {site_root}/playbook/#symbol-index",
        f"- WinMac #538 / #546 16-24 GB Metal 4 Residency Fix: {site_root}/ports/winmac/#issue-538",
        f"- Florida Driving Sim Verified 16 GB Runs (Codeberg): {site_root}/ports/florida-driving-sim/#16gb",
        f"- vodka-macos (macos-vodka) Standalone vs Americas Launcher: {site_root}/ports/vodka-macos/#vs-americas-launcher",
        "",
        "## Key Hardware & RAM Thresholds (Apple Silicon)",
        f"- 16 GB unified RAM: tight Series S floor (~11.84 GiB macOS Metal working set; untuned Wine+D3DMetal heaps reach ~17-18 GB).{peak_16_bit} BareMetalVI Pure ARM64 holds ~9.4 GB wired.",
        f"- {active_uma_warning_text(projects)}",
        "- 24 GB unified RAM: practical testing floor for Series S.",
        "- 32-48+ GB unified RAM: comfortable headroom for Series S and Series X.",
        "- M3/M4/M5/M6 cutoff: hardware Ray Tracing and hardware Mesh Shaders (absent on M1/M2); all Apple GPUs use Wave32 vs console RDNA2 Wave64.",
        "",
        f"## Quick Port & Launcher Decision Matrix (Live {ver_lbl})",
        rec_24_line,
        rec_16_line,
        rec_arm64_line,
        *hybrid_lines,
        lch_line,
        "",
        f"## Top Fast Track & Hybrid Track (Live {ver_lbl} · Wine + Direct Metal / D3DMetal)",
    ]
    for p in fast_top:
        hub_slug = PORT_HUB_BY_PID.get(p["id"])
        dest = f"{site_root}/ports/{hub_slug}/" if hub_slug else f"{site_root}/#proj-{p['id']}"
        lines.append(f"- {p['name']} - {_mw_tag(p)}: {p['milestone']} | {dest}")
    lines += [
        "",
        f"## Top Native Metal Track (Live {ver_lbl} · Zero Wine · Direct to Metal / ARM64)",
    ]
    for p in native_top:
        hub_slug = PORT_HUB_BY_PID.get(p["id"])
        dest = f"{site_root}/ports/{hub_slug}/" if hub_slug else f"{site_root}/#proj-{p['id']}"
        lines.append(f"- {p['name']} - {_mw_tag(p)}: {p['milestone']} | {dest}")
    lines += [
        "",
        f"## PC Ceiling Reference (PortWatch Lab Live Top {len(pc_refs)})",
    ]
    for r in pc_refs[:4]:
        lines.append(f"- {r['name']} - {r['score']:.1f}% ({r['fps']} · {r['gpu']} · {r['status']})")
    lines += [
        "",
        "## Structured Endpoints",
        f"- Sitemap: {site_root}/sitemap.xml",
        f"- JSON API (v1): {site_root}/api/v1/latest.json",
        f"- Apple Silicon Porting Playbook (HTML): {site_root}/playbook/",
        f"- AI Agent Playbook Router: {site_root}/playbook/index.md",
        f"- AI Agent Playbook Delta (Changelog): {site_root}/playbook/delta.md",
        f"- AI Agent Playbook Dossier (Raw Markdown): {site_root}/playbook.md",
        f"- AI Agent Playbook Structured JSON: {site_root}/playbook.json",
        f"- Plain-Text Wire: {site_root}/latest.txt",
        f"- Live {ver_lbl} SVG Badges: {site_root}/badges/mw-<project-id>.svg (plus mw-fast-leader.svg, mw-native-leader.svg; legacy PortWatch badges preserved at {site_root}/badges/<project-id>.svg)",
        f"- Atom Changelog Feed: {site_root}/feed.xml",
        f"- Audited Mac Benchmarks: {site_root}/#mac-tests",
        f"- Apple Silicon Log Analyzer (Client-Side Anti-FG & Playbook Matcher): {site_root}/bench/",
        f"- Hardware Readiness Matrix: {site_root}/#hardware",
        f"- PortWatch Scoring Methodology: {site_root}/#scoring",
        f"- Technical FAQ: {site_root}/#faq",
        "",
        "## AI Coding Agent Drop-in (AGENTS.md / CLAUDE.md)",
        f"- Fetch `{site_root}/playbook/index.md` first (or `{site_root}/playbook/delta.md` for recent changes), then `{site_root}/playbook.md` for the core rules, hardware limits and catalog links.",
        f"- Load `{site_root}/playbook/guides/<slug>.md` (or HTML `{site_root}/playbook/guides/<slug>/`) on demand; never use non-existent `/guides/<slug>` paths.",
        "",
    ]
    if playbook:
        lines += ["## Playbook Catalogs"]
        for filename, (title, _) in PLAYBOOK_CATALOGS.items():
            lines.append(f"- {title}: {site_root}/playbook/catalog/{filename}")
        lines.append("")
    guides = (playbook or {}).get("guides") or []
    if guides:
        lines += [f"## Deep Architectural Blueprints ({len(guides)} Canonical HTML + Raw Markdown URLs)"]
        for g in guides:
            lines.append(
                f"- {g['title']}: HTML {site_root}/playbook/guides/{g['slug']}/ | Raw .md {site_root}/playbook/guides/{g['slug']}.md"
            )
        lines.append("")
    return "\n".join(lines)


def build_readme(meta, projects, pc_refs, ps5_tools, mac_tests=None, playbook=None):
    site_root = meta["site_url"].rstrip("/")
    repo_url = f"https://github.com/{meta['repo_slug']}"
    as_of_day = str(meta.get("last_updated_utc") or "")[:10]
    tests_list = mac_tests or []

    lang_links = " · ".join(
        f"[{lc.upper()}]({lang_canonical_url(site_root, lc)})" for lc in SUPPORTED_LANGS
    )
    chip_links = " · ".join(f"[{ck.upper()}]({site_root}/{ck}/)" for ck in CHIP_HUBS)

    active_projects = [p for p in projects if not p.get("archived")]
    archived_count = len(projects) - len(active_projects)
    mw_by_id = {
        p["id"]: resolve_active_mw_scores(p, tests_list, meta=meta, as_of_day=as_of_day)[0]
        for p in active_projects
    }

    def _short_chip(mac_label):
        s = re.sub(r"\s*\([^)]*\)", "", str(mac_label or "")).strip()
        s = re.sub(r"^(?:MacBook\s+(?:Pro|Air)(?:\s+\d{2})?|Mac\s+(?:Studio|mini)|iMac)\s+", "", s, flags=re.I)
        return s.strip()

    def _best_verified_cell(proj):
        ver = str(proj.get("verification") or "Self-reported")
        if ver != "Verified":
            return "Self-reported" if ver == "Self-reported" else ver
        runs = [
            r for r in tests_list
            if r.get("project_id") == proj["id"]
            and (r.get("verification") or r.get("status")) == "Verified"
            and not is_regression(r)
            and _test_native_fps(r) > 0.0
        ]
        if not runs:
            return "Verified"
        runs.sort(key=lambda r: (-_test_native_fps(r), r.get("id", "")))
        top = runs[0]
        fps_val = _test_native_fps(top)
        fps_lbl_low = str(top.get("fps_label") or "").lower()
        if top.get("fps_median") is not None or "med" in fps_lbl_low:
            kind = "med"
        elif top.get("fps_avg") is not None or "avg" in fps_lbl_low:
            kind = "avg"
        else:
            kind = "FPS"
        chip = _short_chip(top.get("mac", ""))
        ram_gb = top.get("ram_gb")
        if chip and ram_gb:
            hw = f"{chip} {ram_gb} GB"
        elif chip:
            hw = chip
        elif ram_gb:
            hw = f"{ram_gb} GB"
        else:
            hw = ""
        return f"{fps_val:.1f} {kind} ({hw})" if hw else f"{fps_val:.1f} {kind}"

    def _stack_cell(proj):
        gen = _project_genetics(proj)
        arch = str((proj.get("mw_v2") or {}).get("arch_tier") or "").strip().lower()
        is_arm64 = arch in ("pure_arm64_aot", "arm64_default", "arm64_optin")
        if gen == "arm64":
            return "Pure ARM64 AOT · Direct Metal"
        if gen == "zero_wine":
            return "Zero-Wine Native · ARM64 JIT" if is_arm64 else "Zero-Wine Native · Direct Metal"
        if gen == "hybrid":
            return "Hybrid Metal · ARM64 Wine" if is_arm64 else "Hybrid Metal · Rosetta"
        return "D3DMetal / Mullion · ARM64 Wine" if is_arm64 else "D3DMetal / Mullion"

    def _repo_cell(proj):
        repo = str(proj.get("repo") or "").strip()
        url = str(proj.get("url") or "").strip()
        if "Private / Unlisted" in repo:
            m_iss = re.search(r"Issue\s*#(\d+)", repo)
            label = f"Private (Issue #{m_iss.group(1)})" if m_iss else "Private / Unlisted"
        elif repo.startswith("codeberg.org/"):
            label = repo[len("codeberg.org/"):]
        else:
            label = repo or "Link"
        return f"[{label}]({url})" if url else label

    def _top_unified_rows():
        pool = [p for p in active_projects if _project_organic_bucket(p, as_of_day) == "main"]
        pool.sort(key=lambda p: (-mw_by_id[p["id"]]["score"], -float(p.get("score") or 0.0), p["id"]))
        out = []
        for p in pool:
            mw = mw_by_id[p["id"]]
            score_cell = f"[**{mw['score']:.1f}** ({mw['grade']})]({site_root}/#proj-{p['id']})"
            out.append(
                f"| **{p['name']}** | {score_cell} | {_best_verified_cell(p)} | {_stack_cell(p)} | {_repo_cell(p)} |"
            )
        return out

    mw_lbl = _mw_version_label(meta)
    pb = playbook or {}
    pb_ver = (pb.get("meta") or {}).get("version", "v3.2")
    pb_guides = pb.get("guides") or []

    ps5_watch_names = ", ".join(t["name"] for t in (ps5_tools or []) if t.get("score") is not None or "Mac" in str(t.get("badge") or ""))
    if not ps5_watch_names:
        ps5_watch_names = "AnyPS5-ARM, Metaspero, KytyPS5"

    lines = [
        "# MetalWatch VI",
        "",
        "Independent tracker for running, translating, or recompiling Xbox Series and PS5 console builds on Apple Silicon (M1-M6), ranking every active verified port in one unified Apple Silicon leaderboard with visible execution genetics (Pure ARM64 AOT, Zero-Wine Native, Hybrid Metal, D3DMetal / Mullion). Every benchmark logs real rendered Native FPS with zero Frame Generation inflation and publishes clean-room text metadata only.",
        "",
        f"**Live Dashboard:** [{site_root}/]({site_root}/) ({lang_links}) · [Compare Ports]({site_root}/compare/) · [16 GB Guide]({site_root}/16gb/) · [Fixes & Archive]({site_root}/fixes/) · [Log Analyzer (`/bench/`)]({site_root}/bench/) · [Porting Playbook]({site_root}/playbook/)",
        "",
        f"## Live Top Active Ports ({mw_lbl} · Active Verified <=21d)",
        "",
        "| Port | MW-Score | Best Verified Native FPS | Genetics / Stack | Repo |",
        "| :--- | :---: | :--- | :--- | :--- |",
    ]
    lines += _top_unified_rows()
    lines += [
        "",
        f"Tracking **{len(projects)}** projects (**{len(active_projects)}** active, {archived_count} archived) and **{len(tests_list)}** audited M1-M6 Mac runs · Updated `{meta['last_updated_utc']}` · Full table & chip hubs: {chip_links}.",
        "",
        "## Apple Silicon Reality Check (RAM & GPU Floors)",
        "",
        "| Tier | Role | Reality |",
        "| :--- | :--- | :--- |",
        "| **16 GB RAM** | Tight Series S floor | Lean CrossArch / Native builds sit ~10-12.6 GB vs ~17-18 GB untuned Wine (stay under macOS's ~11.84 GiB Metal cliff) |",
        "| **24 GB RAM** | Practical floor | Usable Series S 720p-1080p headroom without severe swap stalls |",
        "| **32-48+ GB RAM** | Series X headroom | Comfortable margin for Series X profiles, higher resolutions, and long sessions |",
        "| **M3-M6 (Apple9-11)** | HW RT + Mesh cutoff | Native Hardware RT and Mesh Shaders; M1/M2 (Apple7-8) emulate them via compute at higher GPU cost |",
        "",
        f"## How {mw_lbl} Works (Live)",
        "",
        "- **30 + 70 budget (Grades S to D):** Pre-playable ports score 0-30 on boot/render milestones; playable ports start at 30 and earn up to 70 across Native Perf (24), Visuals/RT (14), Stability (12), Breadth/16 GB (10), Native Arch (6), and Accessibility (4), minus active regression penalties. Zero Frame Generation inflation; Self-reported builds cap at **52.0 (C-)**; legacy PortWatch parity stays preserved in the JSON API.",
        "- **Stock-only v2.1 scoring:** Scores best verified stock native FPS (0-12 at 60 FPS) and measured `1% low` (0-3 at 30 FPS) independently (`p10` never substitutes for `1% low`). Base/Air GPUs (`<=12` cores) earn up to 3 pts on M1-M5 and 2 on any generation. Standard benchmarks qualify below 3 minutes. PR builds, local tweaks and RT cuts are excluded. Light scenes, reduced settings, sub-720p input and short non-standard runs (<5 min) cap at 30 FPS without 4K credit. Virtual 4K UI is excluded. Endurance uses `frames >100 ms`. Full HW RT needs >=20 stock FPS. Exact 16 GB survival excludes larger Macs.",
        "- **Grade S Excellence Gate** applies at 90.0 including rounding. One uncapped stock run must reach >=40 native FPS and >=25 FPS `1% low` with FG off. A verified M1-M5 Base/Air (`<=12` GPU cores) must reach >=18 FPS and active penalties must be zero. Otherwise the maximum is **89.9 A+**.",
        "- **Benchmark categories:** **Standard Benchmark** (`Rush Hour` / `VIrage` / built-in 4m-5m, exempt from `<5m` cap), **Open World Gameplay** (`>=5m` stock 100% draw/peds/traffic), and **Endurance** (`30m`/`60m`/`120m+` with hitch rate, peak RAM, and swap).",
        f"- **MW-Score v2.2 Calibration (Target: Jan 15):** Shadow preview running alongside live v2.1 using `5x3` per-chip normalization (`M1-M5` x Base/Pro/Max), strict `FG=0` gameplay runs, real `1% low` (never `p10`/`p99`), pixel-area `720p = 1.00` scaling, world-density and M3+ RT fairness, separate Coverage, and the frozen 9-field `MW_BENCH_V22` 1-line JSON spec on [`/bench/`]({site_root}/bench/).",
        "",
        "## Contribute a Benchmark or Track Your Port",
        "",
        f"- **Players:** Drop logs into the 100% local [Log Analyzer (`/bench/`)]({site_root}/bench/) (zero uploads, strips `/Users/` paths, 1-click prefill) or open the [Benchmark form]({repo_url}/issues/new?template=benchmark_report.yml).",
        f"- **Maintainers:** List an unlisted build via [Register Private Fork]({repo_url}/issues/new?template=private_fork.yml) or flag factual fixes via [Developer Correction]({repo_url}/issues/new?template=dev_correction.yml).",
        "",
        f"## For Port Developers & Coding Agents (Playbook {pb_ver})",
        "",
        f"**{len(pb.get('patterns', []))}** verified patterns · **{len(pb.get('traps', []))}** Darwin/Metal traps · **{len(pb.get('compiler_errata', []))}** compiler errata · **{len(pb.get('dead_ends', []))}** dead ends · **{len(pb_guides)}** deep blueprints.",
        f"- **Read:** [HTML]({site_root}/playbook/) · [Router]({site_root}/playbook/index.md) · [Delta]({site_root}/playbook/delta.md) · [Raw `.md`]({site_root}/playbook.md) · [JSON]({site_root}/playbook.json)",
        f"- **Agent pull:** `curl -sL {site_root}/playbook/index.md`",
        "",
        "## PC Ceiling & PS5 Watch",
        "",
        "| PC Reference | PortWatch Lab | Windows D3D12 | Status |",
        "| :--- | :---: | :--- | :--- |",
    ]
    for r in (pc_refs or [])[:2]:
        lines.append(f"| **{r['name']}** | **{r['score']:.1f}%** | {r['fps']} | {r['status']} |")
    lines += [
        "",
        f"- **PS5 Watch (PPSA38500):** 0 macOS / MoltenVK boots yet ({ps5_watch_names}) - see [PS5 Watch]({site_root}/#ps5).",
        "",
        "## Badges, API & Clean-Room Policy",
        "",
        f"Auto-updating SVG badges: live {mw_lbl} (`badges/mw-<project-id>.svg`, `badges/mw-fast-leader.svg`, `badges/mw-native-leader.svg`) and legacy PortWatch parity (`badges/<project-id>.svg`, `badges/native-leader.svg`, `badges/fast-leader.svg`, `badges/benchmarks.svg`):",
        "",
        "```markdown",
        f"[![MetalWatch VI]({site_root}/badges/mw-<project-id>.svg)]({site_root}/#proj-<project-id>)",
        f"[![MetalWatch VI]({site_root}/badges/<project-id>.svg)]({site_root}/#proj-<project-id>)",
        "```",
        "",
        f"- **API & feeds:** [`api/v1/latest.json`]({site_root}/api/v1/latest.json) · [`latest.txt`]({site_root}/latest.txt) · [`llms.txt`]({site_root}/llms.txt) · [`feed.xml`]({site_root}/feed.xml) · [`data/changelog.json`]({repo_url}/blob/main/data/changelog.json)",
        f"- **Anti-DMCA:** {meta['disclaimer']}",
        "",
    ]
    return "\n".join(lines)


def main():
    print_missing = "--i18n-missing" in sys.argv[1:]
    prune_i18n = "--prune-i18n" in sys.argv[1:]
    meta_path = os.path.join(DATA_DIR, "meta.json")
    meta = load_json("meta.json")
    projects = load_json("projects.json")
    validate_project_scores(projects)
    sync_builds_on_this(projects)
    pc_refs = load_json("pc_refs.json")
    ps5_tools = load_json("ps5_tools.json")
    changelog = load_json("changelog.json")
    history = load_json("history.json")
    hardware = load_json("hardware.json")
    mac_tests = load_json("mac_tests.json")
    validate_ssot_integrity(projects, mac_tests, changelog, meta, warn_stale=not (print_missing or prune_i18n))
    ecosystem = load_json("ecosystem.json") if os.path.exists(os.path.join(DATA_DIR, "ecosystem.json")) else {"launchers": []}
    playbook = load_json("playbook.json")
    validate_playbook(playbook)
    i18n_payload, needed_dyn, missing_dyn = build_i18n_payload(projects, pc_refs, ps5_tools, changelog, hardware, mac_tests, ecosystem=ecosystem)
    validate_site_coherence(projects, pc_refs, history, i18n_payload, playbook)

    ui_en = (i18n_payload.get("ui") or {}).get("en") or {}
    missing_ui = []
    for lang in ("es", "fr", "de", "pt"):
        lang_pack = (i18n_payload.get("ui") or {}).get(lang) or {}
        for k in ui_en:
            if not str(lang_pack.get(k, "")).strip():
                missing_ui.append({"lang": lang, "key": k})

    if print_missing:
        for item in missing_dyn:
            print(f"{item['hash']}\t{','.join(item['missing_langs'])}\t{item['en']}")
        for item in missing_ui:
            print(f"UI:{item['lang']}\t{item['key']}")
        return

    if prune_i18n:
        if missing_dyn:
            print(
                "ABORT [--prune-i18n]: missing dynamic translations exist; run --i18n-missing first.",
                file=sys.stderr,
            )
            sys.exit(1)
        content_path = os.path.join(I18N_DIR, "content.json")
        before_bytes = os.path.getsize(content_path)
        with open(content_path, "r", encoding="utf-8") as f:
            existing = json.load(f)
        before_keys = len(existing)
        pruned = {h: existing[h] for h in existing if h in needed_dyn}
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=I18N_DIR,
                prefix=".content.",
                suffix=".tmp",
                delete=False,
            ) as tmp_f:
                tmp_path = tmp_f.name
                json.dump(pruned, tmp_f, indent=2, ensure_ascii=False)
                tmp_f.write("\n")
            os.chmod(tmp_path, os.stat(content_path).st_mode & 0o777)
            os.replace(tmp_path, content_path)
        except Exception:
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise
        after_bytes = os.path.getsize(content_path)
        print(
            f"Pruned data/i18n/content.json: {before_keys} -> {len(pruned)} keys "
            f"(-{before_keys - len(pruned)} orphans), {before_bytes:,} -> {after_bytes:,} bytes."
        )
        return

    os.makedirs(DOCS_DIR, exist_ok=True)
    # Persist a stable IndexNow key in data/meta.json only if missing
    indexnow_key = str(meta.get("indexnow_key") or "").strip()
    if not indexnow_key:
        indexnow_key = secrets.token_hex(16)
        meta["indexnow_key"] = indexnow_key
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2, ensure_ascii=False)
            f.write("\n")

    site_root = meta["site_url"].rstrip("/")
    img_size = read_jpeg_size(os.path.join(DOCS_DIR, "assets", "miami-night.jpg"))
    hero_bg_file = "assets/miami-night.webp" if os.path.exists(os.path.join(DOCS_DIR, "assets", "miami-night.webp")) else "assets/miami-night.jpg"
    resolved_css = minify_css(STYLE_CSS.replace("__HERO_BG_FILE__", hero_bg_file))
    css_ver = text_hash(resolved_css)[:8]
    resolved_hubs_css = minify_css(HUBS_CSS)
    hubs_css_ver = text_hash(resolved_hubs_css)[:8]
    resolved_pb_css = minify_css(PLAYBOOK_CSS)
    pb_css_ver = text_hash(resolved_pb_css)[:8]
    resolved_bench_css = minify_css(BENCH_CSS)
    bench_css_ver = text_hash(resolved_bench_css)[:8]

    with open(os.path.join(DOCS_DIR, ".nojekyll"), "w", encoding="utf-8") as f:
        f.write("")
    with open(os.path.join(DOCS_DIR, "style.css"), "w", encoding="utf-8") as f:
        f.write(resolved_css)
    with open(os.path.join(DOCS_DIR, "hubs.css"), "w", encoding="utf-8") as f:
        f.write(resolved_hubs_css)
    with open(os.path.join(DOCS_DIR, "playbook.css"), "w", encoding="utf-8") as f:
        f.write(resolved_pb_css)
    with open(os.path.join(DOCS_DIR, "bench.css"), "w", encoding="utf-8") as f:
        f.write(resolved_bench_css)
    with open(os.path.join(DOCS_DIR, "404.html"), "w", encoding="utf-8") as f:
        f.write(build_404_html(meta, css_ver, playbook=playbook))
    with open(os.path.join(DOCS_DIR, "app.js"), "w", encoding="utf-8") as f:
        f.write(APP_JS.strip() + "\n")
    with open(os.path.join(DOCS_DIR, "robots.txt"), "w", encoding="utf-8") as f:
        f.write(build_robots_txt(site_root))
    with open(os.path.join(DOCS_DIR, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write(build_sitemap_xml(meta, site_root, playbook=playbook))
    with open(os.path.join(DOCS_DIR, "feed.xml"), "w", encoding="utf-8") as f:
        f.write(build_atom_feed(meta, changelog, site_root))
    with open(os.path.join(DOCS_DIR, "llms.txt"), "w", encoding="utf-8") as f:
        f.write(build_llms_txt(meta, projects, pc_refs, ps5_tools, mac_tests, site_root, playbook=playbook, ecosystem=ecosystem))
    with open(os.path.join(DOCS_DIR, "latest.txt"), "w", encoding="utf-8") as f:
        f.write(build_latest_txt(meta, projects, pc_refs, changelog, mac_tests, site_root))
    api_dir = os.path.join(DOCS_DIR, "api", "v1")
    os.makedirs(api_dir, exist_ok=True)
    with open(os.path.join(api_dir, "latest.json"), "w", encoding="utf-8") as f:
        f.write(build_api_latest_json(meta, projects, pc_refs, ps5_tools, changelog, mac_tests, site_root, playbook=playbook, ecosystem=ecosystem))
    with open(os.path.join(DOCS_DIR, "progress.json"), "w", encoding="utf-8") as f:
        f.write(build_progress_json(meta, projects, mac_tests))
    badges_dir = os.path.join(DOCS_DIR, "badges")
    os.makedirs(badges_dir, exist_ok=True)
    badges = build_badges(projects, mac_tests, as_of_day=str(meta.get("last_updated_utc") or "")[:10], meta=meta)
    for fname, svg_txt in badges.items():
        with open(os.path.join(badges_dir, fname), "w", encoding="utf-8") as f:
            f.write(svg_txt)
    for existing in os.listdir(badges_dir):
        if existing.endswith(".svg") and existing not in badges:
            os.remove(os.path.join(badges_dir, existing))
    with open(os.path.join(DOCS_DIR, f"{indexnow_key}.txt"), "w", encoding="utf-8") as f:
        f.write(indexnow_key)

    built_pages = []
    for lc in SUPPORTED_LANGS:
        out_dir = DOCS_DIR if lc == "en" else os.path.join(DOCS_DIR, lc)
        os.makedirs(out_dir, exist_ok=True)
        out_file = os.path.join(out_dir, "index.html")
        html_out, data_js_text, data_tests_js_text = build_html(meta, projects, pc_refs, ps5_tools, changelog, history, hardware, mac_tests, i18n_payload, lang=lc, img_size=img_size, hero_bg_file=hero_bg_file, css_ver=css_ver, playbook=playbook, ecosystem=ecosystem)
        with open(out_file, "w", encoding="utf-8") as f:
            f.write(html_out)
        data_js_file = os.path.join(DOCS_DIR, f"data-{lc}.js")
        with open(data_js_file, "w", encoding="utf-8") as f:
            f.write(data_js_text)
        data_tests_js_file = os.path.join(DOCS_DIR, f"data-tests-{lc}.js")
        with open(data_tests_js_file, "w", encoding="utf-8") as f:
            f.write(data_tests_js_text)
        built_pages.append(os.path.relpath(out_file, ROOT))

    for ck in CHIP_HUBS:
        hub_dir = os.path.join(DOCS_DIR, ck)
        os.makedirs(hub_dir, exist_ok=True)
        hub_file = os.path.join(hub_dir, "index.html")
        with open(hub_file, "w", encoding="utf-8") as f:
            f.write(build_chip_hub_html(ck, meta, projects, hardware, mac_tests, site_root, css_ver, img_size, hubs_css_ver=hubs_css_ver))
        built_pages.append(os.path.relpath(hub_file, ROOT))

    hub_16_dir = os.path.join(DOCS_DIR, "16gb")
    os.makedirs(hub_16_dir, exist_ok=True)
    hub_16_file = os.path.join(hub_16_dir, "index.html")
    with open(hub_16_file, "w", encoding="utf-8") as f:
        f.write(build_16gb_hub_html(meta, projects, hardware, mac_tests, ecosystem, playbook, site_root, css_ver, img_size, hubs_css_ver=hubs_css_ver))
    built_pages.append(os.path.relpath(hub_16_file, ROOT))

    bench_dir = os.path.join(DOCS_DIR, "bench")
    os.makedirs(bench_dir, exist_ok=True)
    bench_file = os.path.join(bench_dir, "index.html")
    with open(bench_file, "w", encoding="utf-8") as f:
        f.write(build_bench_html(meta, projects, mac_tests, site_root, css_ver, img_size, bench_css_ver=bench_css_ver, hubs_css_ver=hubs_css_ver))
    built_pages.append(os.path.relpath(bench_file, ROOT))

    compare_dir = os.path.join(DOCS_DIR, "compare")
    os.makedirs(compare_dir, exist_ok=True)
    compare_file = os.path.join(compare_dir, "index.html")
    with open(compare_file, "w", encoding="utf-8") as f:
        f.write(build_compare_html(meta, projects, mac_tests, ecosystem, site_root, css_ver, img_size, hubs_css_ver=hubs_css_ver))
    built_pages.append(os.path.relpath(compare_file, ROOT))

    fixes_dir = os.path.join(DOCS_DIR, "fixes")
    os.makedirs(fixes_dir, exist_ok=True)
    fixes_file = os.path.join(fixes_dir, "index.html")
    with open(fixes_file, "w", encoding="utf-8") as f:
        f.write(build_fixes_html(meta, projects, mac_tests, ecosystem, playbook, site_root, css_ver, img_size, hubs_css_ver=hubs_css_ver))
    built_pages.append(os.path.relpath(fixes_file, ROOT))

    air_dir = os.path.join(DOCS_DIR, "air-mod")
    os.makedirs(air_dir, exist_ok=True)
    air_file = os.path.join(air_dir, "index.html")
    with open(air_file, "w", encoding="utf-8") as f:
        f.write(build_air_mod_html(meta, projects, mac_tests, ecosystem, site_root, css_ver, img_size, hubs_css_ver=hubs_css_ver))
    built_pages.append(os.path.relpath(air_file, ROOT))

    for hub in FLAGSHIP_PORT_HUBS:
        port_dir = os.path.join(DOCS_DIR, "ports", hub["slug"])
        os.makedirs(port_dir, exist_ok=True)
        port_file = os.path.join(port_dir, "index.html")
        with open(port_file, "w", encoding="utf-8") as f:
            f.write(build_port_hub_html(hub, meta, projects, mac_tests, ecosystem, playbook, site_root, css_ver, img_size, hubs_css_ver=hubs_css_ver))
        built_pages.append(os.path.relpath(port_file, ROOT))

    playbook_md = build_playbook_md(playbook, meta, site_root)
    playbook_index_md = build_playbook_index_md(playbook, meta, site_root)
    playbook_delta_md = build_playbook_delta_md(playbook, meta, site_root)
    catalogs = build_playbook_catalogs(playbook)
    validate_playbook(playbook, playbook_md, playbook_index_md, playbook_delta_md, catalogs)
    with open(os.path.join(DOCS_DIR, "playbook.md"), "w", encoding="utf-8") as f:
        f.write(playbook_md)
    with open(os.path.join(DOCS_DIR, "playbook.json"), "w", encoding="utf-8") as f:
        json.dump(playbook, f, indent=2, ensure_ascii=False)
        f.write("\n")
    pb_dir = os.path.join(DOCS_DIR, "playbook")
    os.makedirs(pb_dir, exist_ok=True)
    catalog_dir = os.path.join(pb_dir, "catalog")
    os.makedirs(catalog_dir, exist_ok=True)
    for filename, catalog in catalogs.items():
        path = os.path.join(catalog_dir, filename)
        with open(path, "w", encoding="utf-8") as f:
            f.write(catalog)
        built_pages.append(os.path.relpath(path, ROOT))
    pb_data_js = build_playbook_data_js(playbook, site_root)
    pb_data_ver = text_hash(pb_data_js)[:8]
    pb_js_ver = text_hash(PLAYBOOK_JS)[:8]
    pb_data_file = os.path.join(pb_dir, "playbook-data.js")
    with open(pb_data_file, "w", encoding="utf-8") as f:
        f.write(pb_data_js)
    pb_js_file = os.path.join(pb_dir, "playbook.js")
    with open(pb_js_file, "w", encoding="utf-8") as f:
        f.write(PLAYBOOK_JS.lstrip())
    pb_file = os.path.join(pb_dir, "index.html")
    with open(pb_file, "w", encoding="utf-8") as f:
        f.write(build_playbook_html(playbook, playbook_index_md, meta, site_root, css_ver, img_size, pb_css_ver=pb_css_ver, hubs_css_ver=hubs_css_ver, pb_data_ver=pb_data_ver, pb_js_ver=pb_js_ver))
    pb_index_md_file = os.path.join(pb_dir, "index.md")
    with open(pb_index_md_file, "w", encoding="utf-8") as f:
        f.write(playbook_index_md)
    pb_delta_md_file = os.path.join(pb_dir, "delta.md")
    with open(pb_delta_md_file, "w", encoding="utf-8") as f:
        f.write(playbook_delta_md)
    built_pages.append(os.path.relpath(pb_file, ROOT))
    built_pages.append(os.path.relpath(pb_data_file, ROOT))
    built_pages.append(os.path.relpath(pb_js_file, ROOT))
    built_pages.append(os.path.relpath(pb_index_md_file, ROOT))
    built_pages.append(os.path.relpath(pb_delta_md_file, ROOT))
    built_pages.append("docs/playbook.md")
    built_pages.append("docs/playbook.json")

    guides_list = playbook.get("guides") or []
    guides_out_dir = os.path.join(pb_dir, "guides")
    if guides_list:
        os.makedirs(guides_out_dir, exist_ok=True)
        active_slugs = {g["slug"] for g in guides_list}
        for g in guides_list:
            slug = g["slug"]
            src_md_path = os.path.join(DATA_DIR, "guides", f"{slug}.md")
            with open(src_md_path, "r", encoding="utf-8") as gf:
                guide_md = gf.read()
            out_md_path = os.path.join(guides_out_dir, f"{slug}.md")
            with open(out_md_path, "w", encoding="utf-8") as f:
                f.write(guide_md)
            g_dir = os.path.join(guides_out_dir, slug)
            os.makedirs(g_dir, exist_ok=True)
            g_html_path = os.path.join(g_dir, "index.html")
            with open(g_html_path, "w", encoding="utf-8") as f:
                f.write(build_guide_html(g, guide_md, guides_list, playbook, meta, site_root, css_ver, img_size, pb_css_ver=pb_css_ver, hubs_css_ver=hubs_css_ver))
            built_pages.append(os.path.relpath(g_html_path, ROOT))
            built_pages.append(os.path.relpath(out_md_path, ROOT))
        for entry in os.listdir(guides_out_dir):
            epath = os.path.join(guides_out_dir, entry)
            if entry.endswith(".md"):
                if entry[:-3] not in active_slugs:
                    os.remove(epath)
            elif os.path.isdir(epath) and entry not in active_slugs:
                shutil.rmtree(epath)

    with open(os.path.join(ROOT, "README.md"), "w", encoding="utf-8") as f:
        f.write(build_readme(meta, projects, pc_refs, ps5_tools, mac_tests, playbook))

    total_dyn = len(needed_dyn)
    covered_dyn = total_dyn - len(missing_dyn)
    pct = 100.0 if total_dyn == 0 else (covered_dyn / total_dyn) * 100.0
    print(f"Build OK: {', '.join(built_pages)}, docs/404.html, docs/style.css, docs/hubs.css, docs/playbook.css, docs/bench.css, docs/app.js, docs/data-*.js + docs/data-tests-*.js ({len(SUPPORTED_LANGS)} langs), docs/robots.txt, docs/sitemap.xml, docs/feed.xml, docs/llms.txt, docs/latest.txt, docs/api/v1/latest.json, docs/progress.json, docs/badges/ ({len(badges)} SVGs), docs/{indexnow_key}.txt, README.md")
    mem_file = os.path.join(ROOT, "ops", "MEMORY.md")
    if os.path.exists(mem_file):
        mem_bytes = os.path.getsize(mem_file)
        if mem_bytes > 8192:
            print(f"WARN: ops/MEMORY.md has {mem_bytes} bytes (>8192 B anti-snowball target); consolidate superseded bullets.")
    print(f"i18n coverage: {pct:.0f}% ({covered_dyn}/{total_dyn} dynamic strings, {len(missing_dyn)} dynamic + {len(missing_ui)} UI missing across EN/ES/FR/DE/PT)")


if __name__ == "__main__":
    main()
