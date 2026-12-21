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
import os
import re
import secrets
import shutil
import struct
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
I18N_DIR = os.path.join(DATA_DIR, "i18n")
DOCS_DIR = os.path.join(ROOT, "docs")
SUPPORTED_LANGS = ("en", "es", "fr", "de", "pt")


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
        if md_bytes > 65000:
            raise ValueError(f"playbook.md exceeds 65000-byte anti-snowball guard ({md_bytes} bytes)")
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


def compact_works_highlights(works, tr_py, limit=3, max_chars=170):
    out = []
    for w in (works or [])[:limit]:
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
    """Deterministically generate top 3 highest-ROI developer milestones to climb MW-Score v2.0."""
    bd = mw_res["breakdown"]
    tips = []

    if not mw_res.get("playable"):
        gain = round(max(0.0, 30.0 - float(mw_res["score"])), 1)
        tips.append((gain, t_py("climb_playable").replace("{pts}", f"{gain:.1f}")))
        return [msg for _, msg in tips[:3]]

    if mw_res.get("capped_self_reported"):
        tips.append((25.0, t_py("climb_verify_2nd_mac")))

    pen = float(bd.get("penalty") or 0.0)
    if pen < 0.0:
        reg_b = next(
            (b for b in (project.get("blockers") or []) if b.get("impact_state") == "active" and b.get("severity")),
            None,
        )
        reg_id = str(reg_b.get("source") or reg_b.get("id") or "active regression") if reg_b else "active regression"
        tips.append((
            abs(pen) + 5.0,
            t_py("climb_fix_regression").replace("{pts}", f"{abs(pen):.1f}").replace("{ref}", reg_id),
        ))

    if not mw_res.get("capped_self_reported"):
        p_base = float(bd.get("perf_base") or 0.0)
        if p_base < 5.0:
            g = round(5.0 - p_base, 1)
            if float(mw_res.get("fps_base") or 0.0) <= 0.0:
                tips.append((g, t_py("climb_add_base_air").replace("{pts}", f"{g:.1f}")))
            else:
                tips.append((g, t_py("climb_lift_base_air").replace("{pts}", f"{g:.1f}").replace("{fps}", f"{mw_res['fps_base']:.1f}")))

        p_high = float(bd.get("perf_high") or 0.0)
        if p_high < 15.0:
            g = round(15.0 - p_high, 1)
            tips.append((g, t_py("climb_push_60fps").replace("{pts}", f"{g:.1f}").replace("{fps}", f"{mw_res['fps_high']:.1f}")))

        p_con = float(bd.get("perf_console") or 0.0)
        if p_con < 4.0:
            g = round(4.0 - p_con, 1)
            tips.append((g, t_py("climb_console_4k").replace("{pts}", f"{g:.1f}")))

        p_br = float(bd.get("breadth") or 0.0)
        if p_br < 10.0:
            g = round(10.0 - p_br, 1)
            tips.append((g, t_py("climb_breadth_16g").replace("{pts}", f"{g:.1f}")))

    p_stab = float(bd.get("stability") or 0.0)
    if p_stab < 12.0:
        g = round(12.0 - p_stab, 1)
        tips.append((g, t_py("climb_stability").replace("{pts}", f"{g:.1f}")))

    p_vis = float(bd.get("visuals") or 0.0)
    if p_vis < 14.0:
        g = round(14.0 - p_vis, 1)
        tips.append((g, t_py("climb_visuals").replace("{pts}", f"{g:.1f}")))

    p_arch = float(bd.get("arch") or 0.0)
    if p_arch < 6.0:
        g = round(6.0 - p_arch, 1)
        tips.append((g, t_py("climb_arm64").replace("{pts}", f"{g:.1f}")))

    p_acc = float(bd.get("accessibility") or 0.0)
    if p_acc < 4.0:
        g = round(4.0 - p_acc, 1)
        tips.append((g, t_py("climb_accessibility").replace("{pts}", f"{g:.1f}")))

    tips.sort(key=lambda item: -item[0])
    return [msg for _, msg in tips[:3]]


def project_ram_floor(project):
    pid = project.get("id") or ""
    if pid in ("winmac-sahib453", "baremetalvi", "deya012-macos-metal", "vine-macos"):
        return "16 GB (tuned)"
    if pid == "neonframes-macbox-gdk":
        return "48 GB+"
    if pid in ("larp-macos", "zverdvd-m1-max", "metalx-saltignefer", "scarlettmac"):
        return "32 GB+"
    if not (project.get("scoring") or {}).get("playable"):
        return "TBD"
    return "24 GB+"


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


def compute_progress_pulse(meta, projects, mac_tests):
    """Compute deterministic 7-day Momentum Pulse metrics anchored to meta['last_updated_utc']."""
    as_of_str = str(meta.get("last_updated_utc") or "")[:10]
    as_of = date.fromisoformat(as_of_str)
    cur_start = as_of - timedelta(days=6)
    prev_start = as_of - timedelta(days=13)
    prev_end = as_of - timedelta(days=7)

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

    active_ports_updated = 0
    active_alerts = []
    mw_map = {}
    for p in projects or []:
        mw_res = compute_mw_score_v2(p, mac_tests, as_of_day=as_of_str)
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
        "runs": {
            "total_7d": len(cur_runs),
            "total_prior_7d": len(prev_runs),
            "total_delta": len(cur_runs) - len(prev_runs),
            "verified_7d": cur_verified,
            "verified_prior_7d": prev_verified,
            "verified_delta": cur_verified - prev_verified,
            "all_time_total": len(mac_tests or []),
            "all_time_verified": all_time_verified,
        },
        "active_ports_updated_7d": active_ports_updated,
        "new_hardware_configs_7d": len(cur_cfgs - earlier_cfgs),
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


def render_active_16gb_alert_html(asset_prefix="", t_py=None, on_16gb_page=False):
    """Reusable Active 16 GB Alert Banner for /, /16gb/, and /ports/winmac/."""
    kicker = t_py("alert_16gb_kicker") if t_py else "ACTIVE 16 GB ALERT"
    title = t_py("alert_16gb_title") if t_py else "M5 Air 16 GB: Stay on WinMac v0.1.13 with WINMAC_SET=16gb"
    body = t_py("alert_16gb_body") if t_py else (
        "WinMac v0.1.14 (#492) introduces a +833 MiB wrapped memory spike on M5 Air 16 GB, "
        "dropping rendered FPS from 14.4 to 8.8 avg. Stay on v0.1.13 with WINMAC_SET=16gb until fixed."
    )
    cta_guide = t_py("alert_16gb_cta_guide") if t_py else "16 GB Guide ->"
    cta_issue = t_py("alert_16gb_cta_issue") if t_py else "Track #492 ↗"
    guide_href = "#stacks" if on_16gb_page else f"{asset_prefix}16gb/"
    return (
        f'<aside class="alert-16gb" id="active-alert" role="note" aria-label="{html.escape(title)}">'
        f'<div class="alert-16gb-main">'
        f'<div class="alert-16gb-kicker" data-i18n="alert_16gb_kicker">{html.escape(kicker)}</div>'
        f'<div class="alert-16gb-title" data-i18n="alert_16gb_title">{html.escape(title)}</div>'
        f'<p class="alert-16gb-body" data-i18n="alert_16gb_body">{html.escape(body)}</p>'
        f'</div>'
        f'<div class="alert-16gb-actions">'
        f'<a class="alert-16gb-btn primary" href="{guide_href}" data-i18n="alert_16gb_cta_guide">{html.escape(cta_guide)}</a>'
        f'<a class="alert-16gb-btn" href="https://github.com/sahib453/WinMac/issues/492" target="_blank" rel="noopener noreferrer" data-i18n="alert_16gb_cta_issue">{html.escape(cta_issue)}</a>'
        f'</div>'
        f'</aside>'
    )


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
  --grad: linear-gradient(90deg, #8b5cf6 0%, #c026d3 36%, #ec4899 68%, #fb923c 100%);
  --grad-warm: linear-gradient(90deg, #fde047 0%, #fb923c 55%, #ec4899 100%);
  --font-sans: 'Inter', -apple-system, BlinkMacSystemFont, 'SF Pro Display', system-ui, sans-serif;
  --font-mono: 'JetBrains Mono', ui-monospace, 'SF Mono', Menlo, monospace;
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
}

*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
/* overflow-x: clip stops horizontal mobile overflow without breaking sticky .topbar */
html { scroll-behavior: smooth; overflow-x: clip; max-width: 100%; }
body {
  background: var(--bg);
  color: var(--text);
  font-family: var(--font-sans);
  line-height: 1.55;
  -webkit-font-smoothing: antialiased;
  overflow-x: clip;
  max-width: 100%;
}
a { color: inherit; text-decoration: none; }
:focus-visible { outline: 2px solid var(--pink); outline-offset: 2px; border-radius: 6px; }
.skip-link { position: fixed; top: -64px; left: 12px; z-index: 200; padding: 10px 14px; border-radius: 10px; background: var(--pink); color: var(--on-pink); font-weight: 800; font-size: 0.84rem; transition: top .15s; }
.skip-link:focus { top: 12px; }
.inline-code { font-family: var(--font-mono); font-size: 0.86em; padding: 1px 5px; border-radius: 5px; background: rgba(255,255,255,0.08); color: var(--text); }
[data-theme="light"] .inline-code { background: rgba(15,15,25,0.08); }
.mobile-nav { display: none; }

/* TOP NAV BAR (PortWatch exact glass bar) */
.topbar {
  position: sticky;
  top: 0;
  z-index: 60;
  height: 62px;
  background: rgba(10, 10, 16, 0.80);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
  border-bottom: 1px solid rgba(255, 255, 255, 0.06);
}
[data-theme="light"] .topbar {
  background: rgba(246, 245, 249, 0.86);
  border-bottom-color: rgba(15, 15, 25, 0.08);
}
.topbar-inner {
  max-width: 1220px;
  height: 100%;
  margin: 0 auto;
  padding: 0 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}
.brand-group { display: flex; align-items: center; gap: 24px; min-width: 0; }
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  font-weight: 800;
  font-size: 1.05rem;
  letter-spacing: -0.02em;
  white-space: nowrap;
  flex-shrink: 0;
}
.brand-ring { width: 24px; height: 24px; flex-shrink: 0; }
.brand-vi {
  background: var(--grad);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  font-weight: 900;
}
.nav-links { display: flex; min-width: 0; overflow-x: auto; scrollbar-width: none; align-items: center; gap: 16px; font-size: 0.86rem; color: var(--text-2); }
.nav-links::-webkit-scrollbar { display: none; }
.nav-links a { white-space: nowrap; }
.nav-links a:focus-visible { outline-offset: -2px; }
.nav-links a:hover { color: var(--text); }
.topbar-right { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
.live-pill {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 0.8rem;
  color: var(--text-2);
  padding: 6px 6px;
  white-space: nowrap;
}
.live-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--green);
  box-shadow: 0 0 8px rgba(52, 211, 153, 0.7);
  animation: pulseDot 2.2s ease-in-out infinite;
}
@keyframes pulseDot { 0%,100% { opacity: 1; transform: scale(1); } 50% { opacity: 0.45; transform: scale(0.85); } }
.icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 34px;
  padding: 0 12px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: rgba(255,255,255,0.03);
  color: var(--text-2);
  font-size: 0.8rem;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
  transition: border-color .15s, color .15s;
}
.icon-btn:hover { border-color: rgba(236,72,153,0.5); color: var(--text); }
.icon-btn.circle { width: 34px; padding: 0; }
/* Language dropdown in topbar (matches dark/light glass tokens) */
.lang-wrap { position: relative; }
.lang-btn { font-family: var(--font-mono); letter-spacing: 0.02em; }
.lang-menu {
  position: absolute;
  top: calc(100% + 8px);
  right: 0;
  min-width: 158px;
  padding: 6px;
  border-radius: 12px;
  background: rgba(17, 17, 25, 0.96);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
  border: 1px solid var(--border-strong);
  box-shadow: 0 16px 40px rgba(0, 0, 0, 0.48);
  display: none;
  z-index: 90;
}
.lang-menu.is-open { display: block; }
[data-theme="light"] .lang-menu {
  background: rgba(255, 255, 255, 0.96);
  box-shadow: 0 14px 36px rgba(15, 15, 25, 0.14);
}
.lang-opt {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 7px 10px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--text-2);
  font-family: var(--font-sans);
  font-size: 0.82rem;
  font-weight: 600;
  cursor: pointer;
  text-align: left;
  transition: background .12s, color .12s;
}
.lang-opt:hover, .lang-opt.active {
  background: rgba(236, 72, 153, 0.12);
  color: var(--text);
}
.lang-opt-code {
  font-family: var(--font-mono);
  font-size: 0.74rem;
  color: var(--pink);
}

/* HERO WITH REAL MIAMI NIGHT SKYLINE (Screenshot 4 exact split) */
.hero {
  position: relative;
  min-height: 670px;
  display: flex;
  align-items: center;
  padding: 72px 0 116px;
  overflow: hidden;
  background: #070812;
  color: #f4f4f8;
}
.hero-bg {
  position: absolute;
  inset: 0;
  background: url('__HERO_BG_FILE__') center 52% / cover no-repeat;
  filter: saturate(1.26) contrast(1.06) brightness(1.0);
  transform: scale(1.08);
  will-change: transform;
  /* Subtle settle on page load matching PortWatch hero depth */
  animation: heroZoomOut 2.8s cubic-bezier(0.16, 1, 0.3, 1) forwards;
}
@keyframes heroZoomOut {
  from { transform: scale(1.08); }
  to { transform: scale(1.0); }
}
.hero-scrim {
  position: absolute;
  inset: 0;
  /* Keep left dark for headline contrast while letting center-right skyline shine through frosted cards */
  background:
    linear-gradient(90deg, rgba(8,10,18,0.84) 0%, rgba(8,10,18,0.46) 44%, rgba(8,10,18,0.10) 100%),
    linear-gradient(180deg, rgba(10,10,16,0.35) 0%, rgba(10,10,16,0.06) 36%, rgba(10,10,16,0.58) 78%, var(--bg) 100%);
}
.container { max-width: 1120px; margin: 0 auto; padding: 0 24px; position: relative; z-index: 2; }
.hero-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.32fr) minmax(320px, 0.82fr);
  gap: 48px;
  align-items: center;
}
.hero-pills { display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 22px; }
.hero-cta {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 8px 16px;
  border-radius: 999px;
  font-size: 0.84rem;
  font-weight: 600;
  color: #ffffff;
  background: rgba(12, 12, 20, 0.75);
  backdrop-filter: blur(10px);
  border: 1px solid rgba(255, 255, 255, 0.2);
  transition: transform .15s, border-color .15s;
}
.hero-cta:hover { transform: translateY(-1px); border-color: rgba(255,255,255,0.45); }
.hero-cta.glow {
  border: 1px solid rgba(236, 72, 153, 0.75);
  box-shadow: 0 0 18px rgba(236, 72, 153, 0.28), inset 0 0 10px rgba(251, 146, 60, 0.14);
}
.hero-title {
  font-size: clamp(3.5rem, 6.6vw, 5.25rem);
  font-weight: 900;
  letter-spacing: -0.05em;
  line-height: 0.96;
  color: #ffffff;
  margin-bottom: 22px;
  text-shadow: 0 4px 28px rgba(0, 0, 0, 0.55);
}
.hero-verdict {
  display: block;
  background: var(--grad-warm);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  /* Extra bottom box prevents Safari gradient background-clip from slicing descenders ('y','g','p') */
  padding-bottom: 0.14em;
  margin-bottom: -0.06em;
  line-height: 1.04;
}
.hero-sub {
  max-width: 540px;
  font-size: 1.06rem;
  color: rgba(236, 236, 246, 0.84);
  line-height: 1.6;
  text-shadow: 0 2px 16px rgba(0, 0, 0, 0.7);
}
.hero-right { display: flex; flex-direction: column; gap: 16px; }
.timer-card {
  background: rgba(8, 48, 38, 0.42);
  backdrop-filter: blur(24px) saturate(155%);
  -webkit-backdrop-filter: blur(24px) saturate(155%);
  border: 1px solid rgba(74, 222, 128, 0.28);
  border-radius: 16px;
  padding: 20px 22px;
  box-shadow: 0 20px 48px rgba(0,0,0,0.38), inset 0 1px 0 rgba(255,255,255,0.12);
}
.kicker-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #a7f3d0;
  margin-bottom: 14px;
}
.kicker-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--gold); }
.countdown {
  display: flex;
  align-items: baseline;
  gap: 10px;
  margin-bottom: 12px;
}
.cd-unit { text-align: center; }
.cd-num {
  display: block;
  font-family: var(--font-sans);
  font-size: 2.65rem;
  font-weight: 800;
  letter-spacing: -0.03em;
  line-height: 1;
  color: #ffffff;
  font-variant-numeric: tabular-nums;
}
.cd-lbl {
  display: block;
  margin-top: 5px;
  font-family: var(--font-mono);
  font-size: 0.65rem;
  letter-spacing: 0.08em;
  color: rgba(209, 250, 229, 0.72);
}
.cd-sep { font-size: 1.7rem; font-weight: 700; color: rgba(209, 250, 229, 0.45); transform: translateY(-4px); }
.timer-note { font-size: 0.82rem; color: rgba(236, 253, 245, 0.85); line-height: 1.45; }
.timer-foot { margin-top: 6px; font-size: 0.73rem; color: rgba(167, 243, 208, 0.68); font-family: var(--font-mono); }

.pinned-card {
  background: rgba(20, 26, 42, 0.36);
  backdrop-filter: blur(24px) saturate(155%);
  -webkit-backdrop-filter: blur(24px) saturate(155%);
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 16px;
  padding: 18px 22px;
  box-shadow: 0 20px 48px rgba(0,0,0,0.40), inset 0 1px 0 rgba(255,255,255,0.14);
}
.pinned-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}
.pinned-tag {
  font-family: var(--font-mono);
  font-size: 0.7rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: #fde047;
  text-transform: uppercase;
}
.pinned-badge {
  font-family: var(--font-mono);
  font-size: 0.68rem;
  font-weight: 700;
  padding: 2px 8px;
  white-space: nowrap;
  flex-shrink: 0;
  border-radius: 999px;
  background: rgba(236, 72, 153, 0.22);
  color: #f9a8d4;
  border: 1px solid rgba(236, 72, 153, 0.4);
}
.pinned-title { font-size: 0.96rem; font-weight: 800; color: #ffffff; margin-bottom: 6px; }
.pinned-body { font-size: 0.84rem; color: rgba(228, 228, 240, 0.82); line-height: 1.5; }
.pinned-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}
.pinned-chip {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  padding: 5px 10px;
  border-radius: 7px;
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(255, 255, 255, 0.12);
  color: #e4e4f0;
  transition: border-color .15s, background .15s, transform .15s;
}
a.pinned-chip:hover {
  border-color: rgba(236, 72, 153, 0.65);
  background: rgba(236, 72, 153, 0.16);
  color: #ffffff;
  transform: translateY(-1px);
}

/* OVERALL PROGRESS MASTER CARD (Screenshot 3 exact clone) */
.main-wrap { padding-bottom: 72px; }
.overall-card {
  margin-top: -38px;
  min-width: 0;
  max-width: 100%;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 18px;
  padding: 28px 30px 26px;
  box-shadow: 0 20px 50px rgba(0, 0, 0, 0.35);
}
.overall-top {
  display: grid;
  grid-template-columns: minmax(320px, 1fr) minmax(0, 490px);
  align-items: center;
  gap: 28px;
  margin-bottom: 26px;
}
.overall-top > div { min-width: 0; }
.micro-kicker {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.09em;
  text-transform: uppercase;
  color: var(--text-3);
  margin-bottom: 6px;
}
.giant-pct {
  display: inline-block;
  width: fit-content;
  max-width: 100%;
  font-size: clamp(3.6rem, 6.2vw, 4.9rem);
  font-weight: 900;
  letter-spacing: -0.04em;
  line-height: 1.02;
  padding: 2px 0;
  background: linear-gradient(90deg, #a855f7 0%, #d946ef 42%, #ec4899 78%, #fb7185 100%);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
  color: transparent;
  font-variant-numeric: tabular-nums;
}
.giant-pct span { font-size: 0.55em; vertical-align: super; margin-left: 2px; }
.leader-line { margin-top: 10px; font-size: 0.9rem; color: var(--text-2); }
.leader-line strong { color: var(--text); text-decoration: underline; text-underline-offset: 3px; }
.stat-tiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; width: 100%; }
.stat-tile {
  min-width: 0;
  background: var(--card-2);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 13px 14px;
}
.stat-val {
  font-size: 1.12rem;
  font-weight: 800;
  letter-spacing: -0.02em;
  color: var(--text);
  font-variant-numeric: tabular-nums;
  line-height: 1.2;
  overflow-wrap: break-word;
}
.stat-lbl { margin-top: 3px; font-size: 0.74rem; color: var(--text-3); }

/* ANIMATED PROGRESS BAR + NON-OVERLAPPING FLOATING PROJECT AVATARS */
.bar-track-block { margin-top: 14px; }
.bar-track-block:first-of-type { margin-top: 4px; }
.bar-track-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 12px;
  margin-bottom: 2px;
}
.bar-track-title {
  font-family: var(--font-mono);
  font-size: 0.71rem;
  font-weight: 700;
  letter-spacing: 0.07em;
  color: var(--text-2);
}
.bar-track-pct {
  font-family: var(--font-mono);
  font-size: 0.84rem;
  font-weight: 800;
  color: var(--pink);
  font-variant-numeric: tabular-nums;
}
.bar-stage { position: relative; padding-top: 68px; margin-bottom: 10px; }
.bar-pins { position: absolute; left: 0; right: 0; top: 0; height: 72px; pointer-events: none; }
.pin-connectors {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  width: 100%;
  height: 30px;
  pointer-events: none;
  overflow: visible;
}
.bar-pin {
  position: absolute;
  top: 6px;
  transform: translateX(-50%);
  display: flex;
  flex-direction: column;
  align-items: center;
  pointer-events: auto;
  z-index: 2;
}
.bar-pin.pin-leader { z-index: 8; }
.bar-pin.pin-leader .pin-av-wrap,
.bar-pin.pin-leader .pin-avatar { width: 34px; height: 34px; }
.bar-pin:hover { z-index: 35; }
.bar-pin.pin-cluster {
  background: none;
  border: 0;
  padding: 0;
  font: inherit;
  color: inherit;
  cursor: pointer;
}
.pin-cluster-badge {
  height: 30px;
  min-width: 32px;
  padding: 0 8px;
  border-radius: 999px;
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 800;
  background: var(--card-2);
  border: 2px solid var(--pin-color, var(--pink));
  color: var(--text);
  box-shadow: 0 0 14px color-mix(in srgb, var(--pin-color, var(--pink)) 40%, transparent);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: transform .15s, box-shadow .15s;
}
.bar-pin.pin-cluster:hover .pin-cluster-badge { transform: scale(1.12); }
.bar-pin.pin-pc-flag {
  top: 8px;
  z-index: 6;
  text-decoration: none;
}
.pc-flag-pill {
  background: rgba(251, 146, 60, 0.16);
  border: 1px solid rgba(251, 146, 60, 0.55);
  color: #fb923c;
  border-radius: 999px;
  padding: 2px 8px;
  font-family: var(--font-mono);
  font-size: 0.66rem;
  font-weight: 800;
  white-space: nowrap;
  line-height: 1.35;
}
.bar-pin.pin-pc-flag:hover .pc-flag-pill { background: rgba(251, 146, 60, 0.26); }
[data-theme="light"] .pc-flag-pill {
  background: rgba(251, 146, 60, 0.14);
  border-color: rgba(194, 65, 12, 0.45);
  color: #c2410c;
}
.pc-flag-stem {
  width: 0;
  height: 36px;
  border-left: 1.5px dashed rgba(251, 146, 60, 0.72);
  margin-top: 2px;
  pointer-events: none;
}
.bar-mode-bar {
  display: flex;
  justify-content: flex-end;
  margin: 12px 0 6px;
}
.bar-mode-toggle {
  display: inline-flex;
  background: var(--card-2);
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 3px;
  gap: 3px;
}
.bar-mode-btn {
  background: transparent;
  border: 0;
  border-radius: 999px;
  padding: 5px 12px;
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 700;
  color: var(--text-2);
  cursor: pointer;
  transition: background .15s, color .15s;
}
.bar-mode-btn.is-active {
  background: var(--pink);
  color: var(--on-pink);
}
.bar-views-wrap[data-active-view="full"] .bar-view-zoom { display: none; }
.bar-views-wrap[data-active-view="zoom"] .bar-view-full { display: none; }
.pin-av-wrap {
  position: relative;
  width: 30px;
  height: 30px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.pin-avatar {
  position: relative;
  width: 30px;
  height: 30px;
  border-radius: 50%;
  overflow: hidden;
  background: var(--card-2);
  border: 2px solid var(--pin-color, var(--pink));
  box-shadow: 0 0 14px color-mix(in srgb, var(--pin-color, var(--pink)) 45%, transparent);
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-mono);
  font-size: 0.68rem;
  font-weight: 800;
  color: #ffffff;
  cursor: pointer;
  transition: transform .15s;
}
.av-txt { position: relative; z-index: 1; line-height: 1; }
.av-img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  border-radius: inherit;
  z-index: 2;
}
.av-emblem {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(135deg, #ec4899 0%, #7c3aed 48%, #1e1b4b 100%);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 2;
}
.av-emblem svg { width: 100%; height: 100%; display: block; }
.pin-lock {
  position: absolute;
  right: -3px;
  bottom: -3px;
  width: 15px;
  height: 15px;
  border-radius: 50%;
  background: #111119;
  border: 1px solid rgba(255, 255, 255, 0.22);
  display: flex;
  align-items: center;
  justify-content: center;
  color: #ffffff;
  z-index: 4;
  pointer-events: none;
}
.pin-dot {
  position: absolute;
  bottom: -2px;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  transform: translateX(-50%);
  background: var(--pin-color, var(--pink));
  box-shadow: 0 0 8px color-mix(in srgb, var(--pin-color, var(--pink)) 85%, transparent);
  pointer-events: none;
}
.bar-pin:hover .pin-avatar { transform: scale(1.16); }
.pin-tip {
  position: absolute;
  bottom: 38px;
  white-space: nowrap;
  padding: 4px 9px;
  border-radius: 8px;
  background: #1b1b28;
  border: 1px solid rgba(255,255,255,0.14);
  font-family: var(--font-mono);
  font-size: 0.7rem;
  font-weight: 600;
  color: #ffffff;
  opacity: 0;
  pointer-events: none;
  transition: opacity .15s;
  z-index: 10;
}
.bar-pin:hover .pin-tip, .bar-pin.pin-leader .pin-tip { opacity: 1; }
.bar-pin.pin-tip-right .pin-tip { right: -6px; left: auto; transform: none; }
/* Hide default leader pill while another pin is hovered so pills never collide */
.bar-pins.has-hover .bar-pin.pin-leader:not(:hover) .pin-tip { opacity: 0; }
.pin-popover {
  position: fixed;
  pointer-events: none;
  z-index: 120;
  background: #f8f8fc;
  color: #111118;
  border: 1px solid rgba(15, 15, 25, 0.12);
  border-radius: 12px;
  padding: 11px 15px;
  min-width: 220px;
  max-width: 310px;
  box-shadow: 0 14px 36px rgba(0, 0, 0, 0.52);
  opacity: 0;
  transform: translateY(4px);
  transition: opacity .12s ease, transform .12s ease;
}
.pin-popover.is-open { opacity: 1; transform: translateY(0); }
.pin-popover.is-interactive { pointer-events: auto; padding: 10px 10px 8px; max-width: 330px; }
.pop-cluster-head {
  font-family: var(--font-mono);
  font-size: 0.68rem;
  font-weight: 700;
  color: #6b7280;
  padding: 0 6px 6px;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
.pop-cluster-list { display: flex; flex-direction: column; gap: 3px; max-height: 260px; overflow-y: auto; }
.pop-cluster-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 6px 8px;
  border-radius: 8px;
  text-decoration: none;
  color: #111118;
  font-size: 0.78rem;
  font-weight: 600;
  transition: background .12s;
}
.pop-cluster-row:hover { background: rgba(236, 72, 153, 0.12); }
.pop-cluster-name {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.pop-cluster-dot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; }
.pop-cluster-dot.is-ver { background: #10b981; }
.pop-cluster-dot.is-self { background: #f59e0b; }
.pop-cluster-score {
  font-family: var(--font-mono);
  font-size: 0.74rem;
  font-weight: 800;
  color: var(--pink);
  flex-shrink: 0;
}
.pin-pop-title { font-weight: 800; font-size: 0.86rem; line-height: 1.25; color: #111118; }
.pin-pop-sub { margin-top: 3px; font-size: 0.76rem; line-height: 1.38; color: #4a4a60; }
.master-track {
  position: relative;
  height: 18px;
  border-radius: 999px;
  background: #1c1c29;
  overflow: hidden;
  border: 1px solid rgba(255,255,255,0.06);
}
[data-theme="light"] .master-track { background: #e3e0ec; }
.master-fill {
  position: relative;
  height: 100%;
  border-radius: 999px;
  background: var(--grad);
  overflow: hidden;
  transition: width .9s cubic-bezier(.22,1,.36,1);
}
.master-fill::after {
  content: '';
  position: absolute;
  inset: 0;
  background: linear-gradient(110deg, transparent 25%, rgba(255,255,255,0.32) 50%, transparent 75%);
  transform: translateX(-100%);
  animation: barSheen 3.2s ease-in-out infinite;
}
@keyframes barSheen { 0% { transform: translateX(-100%); } 55%, 100% { transform: translateX(180%); } }
.master-ticks {
  position: absolute;
  inset: 0;
  pointer-events: none;
}
.master-tick {
  position: absolute;
  top: 0;
  bottom: 0;
  width: 1px;
  background: rgba(10, 10, 16, 0.55);
}
.milestone-row {
  display: grid;
  grid-template-columns: 10% 10% 10% 10% 10% 42% 8%;
  margin-top: 10px;
  font-size: 0.72rem;
  color: var(--text-3);
}
.milestone-row.mw-ticks {
  grid-template-columns: 18% 12% 20% 20% 15% 7% 8%;
}
.milestone-row.mw-ticks .ms-item { min-width: 0; }
.milestone-row.mw-ticks .ms-name { font-size: 0.69rem; white-space: nowrap; }
.milestone-row.ms-zoom {
  grid-template-columns: 20% 20% 20% 20% 12% 8%;
}
.milestone-row.ms-zoom-mw {
  grid-template-columns: 20% 20% 20% 10% 16% 14%;
}
.milestone-row.ms-zoom-mw .ms-name { font-size: 0.69rem; white-space: nowrap; }
.ms-item { display: flex; flex-direction: column; gap: 2px; }
.ms-pct { font-family: var(--font-mono); font-size: 0.7rem; color: var(--pink); font-weight: 700; }
.ms-name { display: flex; align-items: center; gap: 5px; color: var(--text-2); font-weight: 500; }
.ms-dot { width: 5px; height: 5px; border-radius: 50%; background: var(--pink); flex-shrink: 0; }
.ms-end { text-align: right; align-items: flex-end; }
.ms-mid { justify-content: flex-end; padding-left: 8px; color: var(--text-3); }

/* SPARKLINE */
.spark-wrap { margin-top: 22px; padding-top: 16px; border-top: 1px solid var(--border); }
.spark-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; font-size: 0.76rem; color: var(--text-3); }
.spark-legend { display: flex; gap: 14px; font-family: var(--font-mono); font-size: 0.72rem; }
.spark-svg { width: 100%; height: 96px; display: block; overflow: visible; }

/* WHAT CHANGED · CONCENTRATED LATEST BRIEF + COMPACT HISTORY STRIP */
.ticker-bar {
  margin-top: 14px;
  min-width: 0;
  max-width: 100%;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 16px;
  padding: 16px 20px 14px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.brief-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 14px;
}
.brief-meta { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.ticker-lbl {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--pink);
  white-space: nowrap;
}
.brief-delta {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 700;
  padding: 3px 10px;
  border-radius: 999px;
  background: rgba(236, 72, 153, 0.12);
  border: 1px solid rgba(236, 72, 153, 0.34);
  color: var(--text);
}
.brief-title {
  font-size: 0.98rem;
  font-weight: 800;
  letter-spacing: -0.015em;
  color: var(--text);
  line-height: 1.35;
}
.brief-list {
  list-style: none;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 7px 20px;
}
.brief-list li {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  font-size: 0.83rem;
  line-height: 1.45;
  color: var(--text-2);
}
.brief-list li::before {
  content: '';
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--pink);
  margin-top: 7px;
  flex-shrink: 0;
}
.brief-list strong { color: var(--text); font-weight: 700; }
.brief-prev {
  display: flex;
  align-items: center;
  gap: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--border);
  min-width: 0;
}
.brief-prev-lbl {
  font-family: var(--font-mono);
  font-size: 0.68rem;
  font-weight: 700;
  letter-spacing: 0.07em;
  text-transform: uppercase;
  color: var(--text-3);
  white-space: nowrap;
}
.ticker-scroll {
  display: flex;
  gap: 10px;
  overflow-x: auto;
  padding-bottom: 3px;
  scrollbar-width: thin;
  min-width: 0;
  flex: 1;
}
.ticker-item {
  flex: 0 0 auto;
  max-width: 360px;
  background: var(--card-2);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 7px 12px;
  display: flex;
  gap: 8px;
  align-items: flex-start;
  font-size: 0.77rem;
  line-height: 1.36;
  color: var(--text-2);
}
.ticker-text {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.ticker-dot { width: 5px; height: 5px; border-radius: 50%; background: var(--text-3); margin-top: 6px; flex-shrink: 0; }
.ticker-date { font-family: var(--font-mono); font-size: 0.71rem; color: var(--text-3); margin-right: 6px; }

/* SECTION HEADERS + FILTER BAR (Screenshot 1 exact) */
.section-block { margin-top: 52px; }
.sec-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: 18px;
  margin-bottom: 20px;
}
.sec-title {
  font-size: clamp(1.75rem, 3.2vw, 2.35rem);
  font-weight: 900;
  letter-spacing: -0.03em;
  line-height: 1.1;
  margin-top: 4px;
}
.sec-sub { margin-top: 8px; max-width: 560px; font-size: 0.92rem; color: var(--text-2); }
.controls { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.seg-pills {
  display: inline-flex;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 4px;
  gap: 2px;
}
.seg-btn {
  border: none;
  background: transparent;
  color: var(--text-2);
  font-size: 0.8rem;
  font-weight: 600;
  padding: 6px 14px;
  border-radius: 999px;
  cursor: pointer;
  transition: background .15s, color .15s;
}
.seg-btn.active { background: var(--card-2); color: var(--text); box-shadow: 0 0 0 1px var(--border-strong); }
.sort-select {
  background: var(--card);
  border: 1px solid var(--border);
  color: var(--text);
  font-size: 0.8rem;
  font-weight: 600;
  padding: 8px 14px;
  border-radius: 999px;
  cursor: pointer;
}

/* PORTWATCH RACE CARD (Screenshot 1 EXACT) */
.race-list { display: flex; flex-direction: column; gap: 18px; }
.race-card {
  min-width: 0;
  max-width: 100%;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 18px;
  padding: 26px 28px;
  transition: border-color .18s, background .18s;
}
.race-card:hover { border-color: var(--border-strong); background: var(--card-hover); }
.rc-top {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 18px;
  margin-bottom: 14px;
}
.rc-left { display: flex; align-items: center; gap: 14px; min-width: 0; flex: 1 1 auto; }
.rc-left > div:last-child { min-width: 0; flex: 1; }
.rc-rank {
  font-size: 1.7rem;
  font-weight: 900;
  color: var(--pink);
  width: 24px;
  text-align: center;
  font-variant-numeric: tabular-nums;
  flex-shrink: 0;
}
.rc-avatar {
  position: relative;
  overflow: hidden;
  width: 46px;
  height: 46px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-mono);
  font-size: 0.95rem;
  font-weight: 800;
  color: #ffffff;
  background: linear-gradient(135deg, var(--accent, #ec4899), #1e1b4b);
  border: 1px solid rgba(255,255,255,0.16);
  flex-shrink: 0;
}
.rc-name { font-size: 1.24rem; font-weight: 800; letter-spacing: -0.02em; overflow-wrap: anywhere; word-break: break-word; }
.rc-repo { font-family: var(--font-mono); font-size: 0.8rem; color: var(--text-3); margin-top: 2px; display: inline-block; overflow-wrap: anywhere; word-break: break-word; max-width: 100%; }
.rc-repo:hover { color: var(--text); text-decoration: underline; }
.rc-score-box { text-align: right; flex: 0 0 auto; max-width: 42%; min-width: 0; }
.rc-score {
  font-size: 2.05rem;
  font-weight: 900;
  letter-spacing: -0.03em;
  line-height: 1;
  font-variant-numeric: tabular-nums;
}
.rc-score span { font-size: 0.6em; color: var(--text-2); margin-left: 1px; }
.rc-milestone { font-size: 0.78rem; color: var(--text-3); margin-top: 4px; font-weight: 600; overflow-wrap: break-word; white-space: normal; }

.rc-body-indent { padding-left: 40px; }
.pill-row { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; }
.pill {
  font-size: 0.74rem;
  font-weight: 600;
  padding: 4px 11px;
  border-radius: 999px;
  background: rgba(255,255,255,0.05);
  border: 1px solid var(--border);
  color: var(--text-2);
}
.pill.arm64 { background: rgba(56,189,248,0.15); border-color: rgba(56,189,248,0.45); color: #7dd3fc; }
.pill.native { background: rgba(236,72,153,0.14); border-color: rgba(236,72,153,0.38); color: #f9a8d4; }
.pill.hybrid { background: rgba(139,92,246,0.16); border-color: rgba(139,92,246,0.44); color: #c4b5fd; }
.pill.fast { background: rgba(251,146,60,0.14); border-color: rgba(251,146,60,0.38); color: #fdba74; }
.pill.archived { background: rgba(248,113,113,0.13); border-color: rgba(248,113,113,0.38); color: #fca5a5; }
.pill.xbox { background: rgba(52,211,153,0.12); border-color: rgba(52,211,153,0.34); color: #6ee7b7; }
.pill.ps5 { background: rgba(96,165,250,0.14); border-color: rgba(96,165,250,0.38); color: #93c5fd; }
.pill.verified { background: rgba(16,185,129,0.12); border-color: rgba(16,185,129,0.35); color: #34d399; }
.pill.warn { background: rgba(234,179,8,0.12); border-color: rgba(234,179,8,0.34); color: #fde047; }
.pill.private { background: rgba(168,85,247,0.16); border-color: rgba(168,85,247,0.42); color: #d8b4fe; }
.pill.link { background: rgba(236,72,153,0.10); border-color: rgba(236,72,153,0.30); color: var(--pink); }
.pill.link:hover { text-decoration: underline; }
[data-theme="light"] .pill.arm64 { color: #0369a1; }
[data-theme="light"] .pill.native { color: #be185d; }
[data-theme="light"] .pill.hybrid { color: #6d28d9; }
[data-theme="light"] .pill.fast { color: var(--orange); }
[data-theme="light"] .pill.archived { color: #b91c1c; }
[data-theme="light"] .pill.xbox, [data-theme="light"] .pill.verified { color: #047857; }
[data-theme="light"] .pill.ps5 { color: #1d4ed8; }
[data-theme="light"] .pill.warn { color: var(--gold); }
[data-theme="light"] .pill.private { color: #7e22ce; }
.race-card.is-archived { opacity: 0.76; border-style: dashed; }
.race-card.is-filtered-out { display: none; }

.rc-summary { font-size: 0.92rem; color: var(--text-2); line-height: 1.62; margin-bottom: 18px; }

/* BUILDS ON THIS CODE (downstream public & private forks) */
.builds-box {
  background: var(--card-2);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 12px 15px;
  margin-bottom: 16px;
}
.builds-head {
  font-family: var(--font-mono);
  font-size: 0.68rem;
  font-weight: 700;
  letter-spacing: 0.09em;
  text-transform: uppercase;
  color: var(--text-3);
  margin-bottom: 8px;
}
.builds-row {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) auto auto auto;
  align-items: center;
  gap: 12px;
  padding: 6px 0;
  border-top: 1px solid var(--border);
  font-size: 0.82rem;
}
.builds-row:first-of-type { border-top: none; padding-top: 2px; }
.builds-name { font-weight: 700; color: var(--text); }
.builds-type {
  font-family: var(--font-mono);
  font-size: 0.68rem;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid var(--border);
  color: var(--text-2);
}
.builds-type.priv {
  background: rgba(168,85,247,0.14);
  border-color: rgba(168,85,247,0.36);
  color: #d8b4fe;
}
[data-theme="light"] .builds-type.priv { color: #7e22ce; }
.builds-ms { font-size: 0.76rem; color: var(--text-3); }
.builds-score { font-family: var(--font-mono); font-weight: 800; color: var(--text); text-align: right; font-variant-numeric: tabular-nums; }

/* CONTINUOUS MILESTONE BAR ON PROJECT CARDS (1px ticks + unified left-to-right fill) */
.seg6-bar {
  position: relative;
  height: 10px;
  border-radius: 999px;
  background: #1d1d2b;
  overflow: hidden;
  margin-bottom: 8px;
  border: 1px solid rgba(255,255,255,0.05);
}
[data-theme="light"] .seg6-bar { background: #e5e3ef; }
.seg6-fill {
  position: relative;
  height: 100%;
  background: var(--grad);
  border-radius: 999px;
  transition: width .9s cubic-bezier(.22,1,.36,1);
}
.seg6-dots {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 0.72rem;
  color: var(--text-3);
  margin-bottom: 18px;
}
.seg6-dots span { display: inline-flex; align-items: center; gap: 5px; }
.seg6-dots span.on { color: var(--text-2); }
.seg6-dots i { width: 5px; height: 5px; border-radius: 50%; background: var(--text-3); display: inline-block; }
.seg6-dots span.on i { background: var(--pink); }

/* 4 SUB-METRIC BARS (Screenshot 1 EXACT) */
.submetrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 20px;
}
.submetrics > div { min-width: 0; }
.sm-head {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 0.73rem;
  margin-bottom: 5px;
  min-width: 0;
}
.sm-name { font-weight: 700; color: var(--text); flex-shrink: 0; }
.sm-val { color: var(--text-3); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; flex: 1; text-align: right; }
.sm-track { height: 4px; border-radius: 999px; background: #1e1e2c; overflow: hidden; }
[data-theme="light"] .sm-track { background: #e5e3ef; }
.sm-fill { height: 100%; background: var(--grad); border-radius: 999px; transition: width .9s cubic-bezier(.22,1,.36,1); }

/* COLLAPSIBLE DETAILS & DEVELOPER CARD FOOTER BAR */
.rc-details.is-collapsed { display: none; }
.rc-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--border);
}
.rc-stats-line {
  font-family: var(--font-mono);
  font-size: 0.74rem;
  color: var(--text-3);
}
.rc-footer-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.rc-reviewed {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  color: var(--text-3);
  margin-right: 4px;
}
.rc-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: rgba(255,255,255,0.03);
  color: var(--text-2);
  font-size: 0.75rem;
  font-weight: 600;
  cursor: pointer;
  transition: border-color .15s, color .15s, background .15s;
}
.rc-btn:hover { border-color: rgba(236,72,153,0.48); color: var(--text); background: rgba(255,255,255,0.06); }

/* WHAT WORKS / WHAT'S BLOCKING 2-COLUMN (Screenshot 1 EXACT) */
.wb-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 28px;
  padding-top: 16px;
  border-top: 1px solid var(--border);
}
.wb-title {
  font-family: var(--font-mono);
  font-size: 0.71rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--text-3);
  text-transform: uppercase;
  margin-bottom: 10px;
}
.wb-list { list-style: none; display: flex; flex-direction: column; gap: 8px; }
.wb-list li {
  display: flex;
  gap: 9px;
  align-items: flex-start;
  font-size: 0.85rem;
  color: var(--text-2);
  line-height: 1.48;
}
.wb-list.works li::before { content: '✓'; color: var(--green); font-weight: 800; flex-shrink: 0; }
.wb-list.blocking li::before { content: '–'; color: var(--red); font-weight: 800; flex-shrink: 0; }

/* DASHED 2-COLUMN BOXES (Screenshot 2 EXACT) */
.dashed-box {
  margin-top: 44px;
  min-width: 0;
  max-width: 100%;
  border: 1px dashed rgba(255, 255, 255, 0.14);
  border-radius: 18px;
  padding: 26px;
  background: rgba(255, 255, 255, 0.012);
}
[data-theme="light"] .dashed-box { border-color: rgba(15, 15, 25, 0.22); }
.dashed-head { margin-bottom: 18px; }
.dashed-title { font-size: 1.15rem; font-weight: 800; letter-spacing: -0.02em; }
.dashed-sub { margin-top: 4px; font-size: 0.88rem; color: var(--text-2); }
.mini-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }
.mini-card {
  min-width: 0;
  max-width: 100%;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.mini-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; }
.mini-top > :first-child { min-width: 0; flex: 1 1 54%; }
.mini-id { display: flex; align-items: center; gap: 12px; min-width: 0; flex: 1 1 54%; }
.mini-id > div:last-child { min-width: 0; flex: 1; }
.mini-top > div:last-child { flex: 0 1 auto; min-width: 0; max-width: 46%; }
.mini-av {
  position: relative;
  overflow: hidden;
  width: 38px;
  height: 38px;
  border-radius: 10px;
  background: var(--card-2);
  border: 1px solid var(--border-strong);
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-mono);
  font-size: 0.78rem;
  font-weight: 800;
  flex-shrink: 0;
}
.mini-name { font-weight: 800; font-size: 1.02rem; overflow-wrap: break-word; }
.mini-sub { font-family: var(--font-mono); font-size: 0.75rem; color: var(--text-3); display: inline-block; max-width: 100%; overflow-wrap: anywhere; word-break: break-word; }
.mini-pct { font-size: 1.45rem; font-weight: 900; font-variant-numeric: tabular-nums; line-height: 1; text-align: right; white-space: nowrap; }
.mini-ms { font-size: 0.72rem; color: var(--text-3); margin-top: 3px; text-align: right; overflow-wrap: break-word; line-height: 1.35; }
.mini-desc { font-size: 0.84rem; color: var(--text-2); line-height: 1.55; }

/* HARDWARE TABLE */
.hw-thresholds {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 18px;
}
.hw-th {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 14px 16px;
}
.hw-th-v { font-family: var(--font-mono); font-size: 0.96rem; font-weight: 800; color: var(--text); }
.hw-th-l { font-size: 0.76rem; color: var(--text-3); margin-top: 4px; }
.hw-table-wrap {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 16px;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}
table.hw-table { width: 100%; border-collapse: collapse; font-size: 0.84rem; }
table.hw-table th {
  text-align: left;
  padding: 13px 14px;
  font-family: var(--font-mono);
  font-size: 0.71rem;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text-3);
  border-bottom: 1px solid var(--border);
  cursor: pointer;
  white-space: nowrap;
}
table.hw-table th:hover { color: var(--text); }
table.hw-table td {
  padding: 12px 14px;
  border-bottom: 1px solid var(--border);
  color: var(--text-2);
  vertical-align: middle;
}
table.hw-table tr:last-child td { border-bottom: none; }
table.hw-table tr.console-row { background: rgba(139, 92, 246, 0.07); }
table.hw-table tr:hover td { background: var(--card-hover); }
.hw-chip-name { font-weight: 700; color: var(--text); white-space: nowrap; }
.num-cell { font-family: var(--font-mono); font-variant-numeric: tabular-nums; white-space: nowrap; color: var(--text); }
.inline-bar { width: 76px; height: 4px; border-radius: 999px; background: #202030; margin-top: 5px; overflow: hidden; }
.inline-bar-fill { height: 100%; background: var(--grad); border-radius: 999px; transition: width .9s cubic-bezier(.22,1,.36,1); }

/* CURATED MAC TESTS COMPACT HELPERS (reuses .hw-table & .pill tokens) */
.mt-cta {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 15px;
  border-radius: 999px;
  font-size: 0.8rem;
  font-weight: 700;
  color: #ffffff;
  background: rgba(236, 72, 153, 0.16);
  border: 1px solid rgba(236, 72, 153, 0.55);
  white-space: nowrap;
  transition: background .15s, border-color .15s, transform .15s;
}
.mt-cta:hover {
  background: rgba(236, 72, 153, 0.28);
  border-color: rgba(236, 72, 153, 0.85);
  transform: translateY(-1px);
}
[data-theme="light"] .mt-cta { color: #be185d; background: rgba(236, 72, 153, 0.10); }
.mt-pill { font-size: 0.7rem; padding: 2px 8px; white-space: nowrap; display: inline-block; }
.mt-prof { font-family: var(--font-mono); font-size: 0.67rem; color: var(--text-3); margin-top: 2px; }
table.mt-table { width: 100%; border-collapse: collapse; }
table.mt-table th, table.mt-table td { padding: 9px 8px; vertical-align: top; }
table.mt-table th:first-child, table.mt-table td:first-child { padding-left: 14px; }
table.mt-table th:last-child { padding-right: 14px; text-align: right; white-space: nowrap; }
table.mt-table td:last-child { padding-right: 14px; text-align: right; white-space: normal; line-height: 1.25; }
table.mt-table td.hw-chip-name { white-space: normal; line-height: 1.28; }
table.mt-table td.mt-fps { font-family: var(--font-mono); font-variant-numeric: tabular-nums; color: var(--text); white-space: normal; line-height: 1.3; font-size: 0.8rem; }
td.mt-proj { font-weight: 700; color: var(--text); white-space: normal; line-height: 1.25; }
td.mt-notes { line-height: 1.4; font-size: 0.8rem; }
.mt-note-txt { display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; cursor: pointer; }
.mt-note-txt.is-expanded { display: block; -webkit-line-clamp: unset; overflow: visible; }
.mt-note-txt:hover { color: var(--text); }
@media (min-width: 960px) {
  table.mt-table { table-layout: fixed; }
  table.mt-table th:nth-child(1) { width: 13%; }
  table.mt-table th:nth-child(2) { width: 6%; }
  table.mt-table th:nth-child(3) { width: 13%; }
  table.mt-table th:nth-child(4) { width: 12%; }
  table.mt-table th:nth-child(5) { width: 14%; }
  table.mt-table th:nth-child(6) { width: 9%; }
  table.mt-table th:nth-child(7) { width: 22%; }
  table.mt-table th:nth-child(8) { width: 11%; }
}
@media (max-width: 959px) { table.mt-table { min-width: 780px; } }
.mt-more-wrap {
  border-top: 1px solid var(--border);
  background: var(--card-2);
  padding: 8px 14px;
  text-align: center;
}
.mt-more-btn {
  background: transparent;
  border: none;
  color: var(--pink);
  font-family: var(--font-mono);
  font-size: 0.76rem;
  font-weight: 700;
  cursor: pointer;
  padding: 4px 12px;
  border-radius: 999px;
  transition: background .15s, color .15s;
}
.mt-more-btn:hover { background: rgba(236, 72, 153, 0.14); color: var(--text); }
.mt-src {
  font-family: var(--font-mono);
  font-size: 0.74rem;
  font-weight: 600;
  color: var(--pink);
  white-space: normal;
  display: inline-block;
  line-height: 1.25;
}
.mt-src:hover { text-decoration: underline; text-underline-offset: 3px; }
tr.mt-extra.is-collapsed { display: none; }

/* STICKY TOPBAR ANCHOR OFFSET + TARGET HIGHLIGHT (fixes #changelog & deep links) */
.section-block, .dashed-box, .launcher-box, .ticker-bar, .race-card { scroll-margin-top: 80px; }
.ticker-bar:target, .race-card:target {
  border-color: rgba(236, 72, 153, 0.72);
  box-shadow: 0 0 0 2px rgba(236, 72, 153, 0.22);
}
.rc-btn.is-copied {
  border-color: rgba(52, 211, 153, 0.65);
  color: var(--green);
  background: rgba(52, 211, 153, 0.12);
}

/* COMPACT 1-LINE "CHECK YOUR MAC" BAR + CHIP HUB STRIP */
.mac-checker {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 11px 16px;
  margin-bottom: 14px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}
.mc-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.mc-lbl {
  font-family: var(--font-mono);
  font-size: 0.74rem;
  font-weight: 700;
  color: var(--pink);
  text-transform: uppercase;
  letter-spacing: 0.06em;
  white-space: nowrap;
}
.mc-hint { font-size: 0.82rem; color: var(--text-3); }
.mc-hubs {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.mc-hub-pill {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 700;
  padding: 4px 9px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--card-2);
  color: var(--text-2);
  transition: border-color .15s, color .15s;
}
.mc-hub-pill:hover, .mc-hub-pill.active {
  border-color: rgba(236, 72, 153, 0.55);
  color: var(--text);
}
.mc-verdict-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding-top: 8px;
  border-top: 1px solid var(--border);
  font-size: 0.83rem;
  color: var(--text-2);
  line-height: 1.45;
}
.mc-verdict-txt { flex: 1 1 320px; display: flex; flex-direction: column; gap: 7px; }
.mc-rec-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 0.79rem; color: var(--text-2); }
.mc-warning { color: var(--red); }
.mc-rec-lbl { font-weight: 700; color: var(--text); }
.mc-rec-link { display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 999px; border: 1px solid rgba(236,72,153,0.4); background: rgba(236,72,153,0.1); color: var(--text); font-family: var(--font-mono); font-size: 0.74rem; font-weight: 700; }
.mc-rec-link:hover { border-color: var(--pink); background: rgba(236,72,153,0.2); }
.mc-actions { margin-left: auto; display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
.mt-hub-links { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 12px; margin-top: 10px; padding: 0 4px; font-size: 0.78rem; color: var(--text-3); }
.mt-hub-links a { font-family: var(--font-mono); font-weight: 600; color: var(--text-2); text-decoration: none; }
.mt-hub-links a:hover { color: var(--pink); text-decoration: underline; }
.hub-hero {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 18px;
  padding: 28px 30px;
  margin-top: 28px;
}
.hub-h1 {
  font-size: clamp(2rem, 4.2vw, 3rem);
  font-weight: 900;
  letter-spacing: -0.035em;
  line-height: 1.06;
  margin: 8px 0 12px;
}
.hub-crumb {
  font-family: var(--font-mono);
  font-size: 0.74rem;
  color: var(--text-3);
  margin-bottom: 10px;
}
.hub-crumb a:hover { color: var(--text); text-decoration: underline; }

/* COMPACT COLLAPSIBLE TECHNICAL FAQ */
.faq-list { display: flex; flex-direction: column; gap: 10px; }
.faq-item {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 14px;
  overflow: hidden;
  transition: border-color .15s;
}
.faq-item:hover, .faq-item[open] { border-color: var(--border-strong); }
.faq-summary {
  list-style: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 15px 20px;
  cursor: pointer;
}
.faq-summary::-webkit-details-marker { display: none; }
.faq-q {
  font-size: 0.94rem;
  font-weight: 700;
  color: var(--text);
  line-height: 1.4;
}
.faq-chev {
  font-family: var(--font-mono);
  font-size: 1.05rem;
  font-weight: 700;
  color: var(--pink);
  flex-shrink: 0;
  transition: transform .15s ease;
}
.faq-item[open] .faq-chev { transform: rotate(45deg); }
.faq-a {
  padding: 0 20px 16px;
  border-top: 1px solid var(--border);
  padding-top: 12px;
  font-size: 0.86rem;
  color: var(--text-2);
  line-height: 1.62;
}

/* METHODOLOGY / SCORING SECTION */
.scoring-grid {
  display: grid;
  grid-template-columns: 1fr 1.18fr;
  gap: 20px;
}
.scoring-card {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 16px;
  padding: 24px 26px;
  display: flex;
  flex-direction: column;
}
.sc-head-title {
  font-size: 1.08rem;
  font-weight: 800;
  letter-spacing: -0.02em;
  margin-bottom: 14px;
}
.sc-list { display: flex; flex-direction: column; gap: 11px; }
.sc-row {
  display: grid;
  grid-template-columns: 52px minmax(0, 1fr);
  gap: 12px;
  align-items: baseline;
  padding-bottom: 9px;
  border-bottom: 1px solid var(--border);
}
.sc-row:last-child { border-bottom: none; padding-bottom: 0; }
.sc-pct {
  font-family: var(--font-mono);
  font-size: 0.82rem;
  font-weight: 800;
  color: var(--pink);
}
.sc-title { font-weight: 700; font-size: 0.9rem; color: var(--text); }
.sc-desc { font-size: 0.81rem; color: var(--text-2); margin-top: 2px; line-height: 1.46; }
.sc-gw-strip {
  margin-top: auto;
  padding-top: 14px;
  border-top: 1px solid var(--border);
}
.sc-gw-strip-lbl {
  font-family: var(--font-mono);
  font-size: 0.7rem;
  font-weight: 700;
  letter-spacing: 0.05em;
  text-transform: uppercase;
  color: var(--text-3);
  margin-bottom: 8px;
}
.sc-gw-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.sc-gw-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 999px;
  background: var(--card-2);
  border: 1px solid var(--border);
  font-size: 0.74rem;
  color: var(--text-2);
}
.sc-gw-pill strong {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  color: var(--orange);
}
.sc-formula {
  font-family: var(--font-mono);
  font-size: 0.78rem;
  font-weight: 700;
  color: var(--text);
  background: var(--card-2);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px 13px;
  line-height: 1.45;
  overflow-x: auto;
}
.sc-track-grid {
  margin-top: 12px;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.sc-track-card {
  background: var(--card-2);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px 12px;
  font-size: 0.78rem;
  color: var(--text-2);
  line-height: 1.45;
}
.sc-track-card strong {
  color: var(--text);
  font-family: var(--font-mono);
  font-size: 0.75rem;
  display: block;
  margin-bottom: 4px;
}
.sc-policy {
  margin-top: auto;
  padding-top: 14px;
  border-top: 1px solid var(--border);
  font-size: 0.8rem;
  color: var(--text-2);
  line-height: 1.5;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.sc-policy a { color: var(--pink); text-decoration: underline; text-underline-offset: 3px; }

/* FOOTER */
.footer {
  margin-top: 64px;
  border-top: 1px solid var(--border);
  padding: 28px 0 42px;
  font-size: 0.8rem;
  color: var(--text-3);
}
.footer-inner {
  max-width: 1120px;
  margin: 0 auto;
  padding: 0 24px;
  display: flex;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 16px;
}
.footer-links { display: flex; gap: 16px; flex-wrap: wrap; }
.footer-links a:hover { color: var(--text); text-decoration: underline; }

@media (max-width: 1120px) {
  .topbar { height: auto; }
  .topbar-inner { height: 54px; }
  .nav-links { display: none; }
  .mobile-nav {
    display: flex;
    align-items: center;
    gap: 6px;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
    scrollbar-width: none;
    padding: 0 12px 8px;
    border-top: 1px solid rgba(255, 255, 255, 0.05);
  }
  .mobile-nav::-webkit-scrollbar { display: none; }
  .mobile-nav a {
    flex-shrink: 0;
    display: inline-flex;
    align-items: center;
    min-height: 32px;
    padding: 4px 11px;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: rgba(255, 255, 255, 0.04);
    font-size: 0.77rem;
    font-weight: 600;
    color: var(--text-2);
    white-space: nowrap;
  }
  .mobile-nav a:hover, .mobile-nav a:active { border-color: rgba(236, 72, 153, 0.5); color: var(--text); }
  [data-theme="light"] .mobile-nav { border-top-color: rgba(15, 15, 25, 0.06); }
  [data-theme="light"] .mobile-nav a { background: rgba(15, 15, 25, 0.04); }
  .mobile-nav .nav-pb { font-size: 0.84rem; font-weight: 800; border-color: rgba(236, 72, 153, 0.45); background: rgba(236, 72, 153, 0.12); }
  [data-theme="light"] .mobile-nav .nav-pb { color: var(--pink) !important; border-color: rgba(219, 39, 119, 0.35); background: rgba(219, 39, 119, 0.09); }
  .section-block, .dashed-box, .launcher-box, .ticker-bar, .race-card { scroll-margin-top: 110px; }
}
@media (max-width: 1020px) {
  .overall-top { grid-template-columns: minmax(0, 1fr); gap: 18px; }
}
@media (max-width: 980px) {
  .lch-steps { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 920px) {
  .hero-grid, .wb-grid, .mini-grid, .scoring-grid, .overall-top, .brief-list { grid-template-columns: minmax(0, 1fr); }
  .stat-tiles, .submetrics, .hw-thresholds, .sc-subtracks, .sc-track-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .rc-body-indent { padding-left: 0; }
  .nav-links { display: none; }
  .milestone-row { display: none; }
  .builds-row { grid-template-columns: minmax(0, 1fr) auto; }
}
@media (max-width: 640px) {
  .topbar-inner { padding: 0 12px; gap: 8px; }
  .brand { font-size: 0.94rem; gap: 7px; }
  .topbar-right { gap: 6px; }
  .live-pill { padding: 4px 6px; font-size: 0.73rem; white-space: nowrap; }
  .icon-btn { min-height: 36px; height: 36px; padding: 0 10px; font-size: 0.78rem; }
  .icon-btn.circle { width: 36px; }
  .container { padding: 0 14px; }
  .hero { min-height: auto; padding: 38px 0 64px; }
  .hero-title { font-size: clamp(2.35rem, 10vw, 3.2rem); }
  .timer-card, .pinned-card { padding: 16px; }
  .countdown { gap: 6px; }
  .cd-num { font-size: 1.95rem; }
  .cd-sep { font-size: 1.3rem; }
  .overall-card { padding: 20px 14px; margin-top: -22px; overflow: hidden; }
  .stat-tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .bar-stage { padding: 58px 8px 0; }
  .ticker-bar { padding: 14px; gap: 10px; }
  .brief-prev { flex-direction: column; align-items: stretch; gap: 6px; }
  .ticker-item { max-width: 82vw; }
  .controls { width: 100%; justify-content: space-between; gap: 8px; }
  .seg-btn { min-height: 36px; padding: 6px 11px; font-size: 0.78rem; }
  .sort-select { min-height: 38px; padding: 7px 10px; font-size: 16px; }
  .race-card { padding: 18px 14px; border-radius: 14px; }
  .rc-top { gap: 10px; flex-wrap: wrap; }
  .rc-top > :first-child { flex: 1 1 220px; min-width: 0; }
  .rc-top > :last-child { flex: 1 1 100%; display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; text-align: left; padding-left: 28px; }
  .rc-rank { font-size: 1.35rem; width: 18px; }
  .rc-avatar { width: 40px; height: 40px; }
  .rc-name { font-size: 1.08rem; line-height: 1.22; overflow-wrap: break-word; }
  .rc-repo { font-size: 0.74rem; overflow-wrap: anywhere; }
  .rc-score { font-size: 1.55rem; }
  .rc-milestone { font-size: 0.7rem; line-height: 1.25; }
  .rc-stats-line { overflow-wrap: anywhere; max-width: 100%; }
  .rc-footer { flex-direction: column; align-items: flex-start; gap: 10px; }
  .builds-row { display: flex; flex-wrap: wrap; gap: 6px; }
  .dashed-box { padding: 18px 14px; }
  .launcher-box { padding: 18px 14px; }
  .lch-brand { flex: 1 1 100%; width: 100%; }
  .lch-actions { width: 100%; }
  .lch-steps { grid-template-columns: minmax(0, 1fr); }
  .mini-card { padding: 16px 14px; }
  .mini-id { min-width: 0; flex: 1; }
  .hw-thresholds { grid-template-columns: minmax(0, 1fr); gap: 8px; }
  .mc-hubs { display: flex; flex-wrap: nowrap; gap: 4px; max-width: 56vw; overflow-x: auto; -webkit-overflow-scrolling: touch; scrollbar-width: none; }
  .mc-hubs::-webkit-scrollbar { display: none; }
  .mc-hub-pill { flex-shrink: 0; padding: 4px 8px; font-size: 0.72rem; }
  .hub-hero { padding: 18px 16px; margin-top: 16px; border-radius: 14px; }
  .hub-h1 { font-size: clamp(1.75rem, 8vw, 2.3rem); }
}
@media (max-width: 540px) {
  .submetrics { grid-template-columns: minmax(0, 1fr); gap: 10px; }
}

/* PORTING PLAYBOOK (/playbook/) & COMPACT #hardware TEASER */
.pb-teaser {
  margin-top: 16px;
  padding: 16px 20px;
  border-radius: 14px;
  border: 1px solid rgba(236, 72, 153, 0.34);
  background: linear-gradient(135deg, rgba(139, 92, 246, 0.10), rgba(236, 72, 153, 0.08) 55%, rgba(251, 146, 60, 0.07));
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}
.pb-teaser-main { flex: 1 1 380px; min-width: 0; }
.pb-teaser-kicker { font-family: var(--font-mono); font-size: 0.7rem; font-weight: 800; letter-spacing: 0.07em; color: var(--pink); text-transform: uppercase; }
.pb-teaser-title { font-size: 0.96rem; font-weight: 800; color: var(--text); margin-top: 3px; }
.pb-teaser-desc { font-size: 0.82rem; color: var(--text-2); margin-top: 3px; line-height: 1.48; }
.pb-teaser-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; flex-shrink: 0; }

/* NON-SCORED MACOS LAUNCHER UTILITY (#mac-launcher) */
.launcher-box {
  margin-top: 40px;
  min-width: 0;
  max-width: 100%;
  border: 1px solid rgba(6, 182, 212, 0.34);
  border-radius: 18px;
  padding: 24px 26px;
  background: linear-gradient(135deg, rgba(6, 182, 212, 0.08), rgba(16, 185, 129, 0.05) 55%, rgba(255, 255, 255, 0.015));
}
[data-theme="light"] .launcher-box {
  border-color: rgba(8, 145, 178, 0.32);
  background: linear-gradient(135deg, rgba(6, 182, 212, 0.07), rgba(16, 185, 129, 0.04) 60%, rgba(255, 255, 255, 0.88));
}
.lch-head { display: flex; align-items: center; justify-content: space-between; gap: 18px; flex-wrap: wrap; }
.lch-brand {
  flex: 0 0 176px;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  padding: 14px 14px 16px;
  border-radius: 16px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: linear-gradient(160deg, rgba(20, 29, 52, 0.72), rgba(10, 10, 16, 0.68));
  box-shadow: 0 10px 26px rgba(0, 0, 0, 0.32);
}
[data-theme="light"] .lch-brand {
  background: linear-gradient(160deg, #162038, #0b1020);
  border-color: rgba(15, 23, 42, 0.22);
}
[data-theme="light"] .lch-brand .lch-title { color: #f8fafc; }
.lch-logo {
  width: 112px;
  height: 112px;
  object-fit: contain;
  display: block;
  margin: -4px auto 2px;
  filter: drop-shadow(0 6px 16px rgba(0, 0, 0, 0.50)) drop-shadow(0 0 14px rgba(6, 182, 212, 0.22));
}
.lch-title { margin: 4px 0 0; font-size: 0.98rem; font-weight: 800; line-height: 1.22; letter-spacing: -0.015em; color: var(--text); }
.lch-head-main { flex: 1 1 420px; min-width: 0; }
.lch-kicker {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 800;
  letter-spacing: 0.07em;
  color: var(--cyan);
  text-transform: uppercase;
}
[data-theme="light"] .lch-kicker { color: #0e7490; }
.lch-meta-row { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; margin-top: 8px; }
.lch-pill {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 700;
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: rgba(255, 255, 255, 0.04);
  color: var(--text-2);
  white-space: nowrap;
}
[data-theme="light"] .lch-pill { border-color: rgba(15, 15, 25, 0.14); background: rgba(15, 15, 25, 0.04); }
.lch-pill.ver { color: #34d399; border-color: rgba(52, 211, 153, 0.40); background: rgba(16, 185, 129, 0.12); }
[data-theme="light"] .lch-pill.ver { color: #047857; border-color: rgba(4, 120, 87, 0.30); background: rgba(16, 185, 129, 0.10); }
.lch-sub { margin-top: 8px; font-size: 0.90rem; color: var(--text-2); line-height: 1.52; max-width: 74ch; }
.lch-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; flex-shrink: 0; }
.lch-cta-primary {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 9px 15px;
  border-radius: 10px;
  font-size: 0.84rem;
  font-weight: 800;
  text-decoration: none;
  color: #051318;
  background: linear-gradient(135deg, #22d3ee, #34d399);
  border: 1px solid rgba(52, 211, 153, 0.55);
  transition: transform 0.15s ease, filter 0.15s ease;
}
.lch-cta-primary:hover { transform: translateY(-1px); filter: brightness(1.06); }
.lch-steps { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-top: 18px; }
.lch-step {
  min-width: 0;
  padding: 14px;
  border-radius: 12px;
  border: 1px solid rgba(255, 255, 255, 0.08);
  background: rgba(10, 10, 16, 0.42);
}
[data-theme="light"] .lch-step { background: rgba(255, 255, 255, 0.82); border-color: rgba(15, 15, 25, 0.10); }
.lch-step-num { font-family: var(--font-mono); font-size: 0.72rem; font-weight: 800; color: var(--cyan); }
[data-theme="light"] .lch-step-num { color: #0e7490; }
.lch-step-title { font-size: 0.86rem; font-weight: 800; color: var(--text); margin-top: 4px; line-height: 1.3; }
.lch-step-desc { font-size: 0.79rem; color: var(--text-2); margin-top: 5px; line-height: 1.46; }
.lch-foot {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
[data-theme="light"] .lch-foot { border-top-color: rgba(15, 15, 25, 0.09); }
.lch-release { font-size: 0.81rem; color: var(--text-2); line-height: 1.48; }
.lch-release strong { color: var(--text); }
.lch-note { font-size: 0.75rem; color: var(--text-2); opacity: 0.86; line-height: 1.45; }
.nav-pb { color: var(--pink) !important; font-weight: 800; }
.nav-links .nav-pb { font-size: 0.96rem; letter-spacing: -0.01em; padding: 3px 9px; border-radius: 999px; background: rgba(236, 72, 153, 0.12); border: 1px solid rgba(236, 72, 153, 0.36); }
.nav-links .nav-pb:hover { background: rgba(236, 72, 153, 0.22); border-color: rgba(236, 72, 153, 0.65); }
[data-theme="light"] .nav-links .nav-pb { color: var(--pink) !important; background: rgba(219, 39, 119, 0.09); border-color: rgba(219, 39, 119, 0.30); }

.pb-agent-box {
  margin-top: 18px;
  padding: 20px 22px;
  border-radius: 16px;
  border: 1px solid rgba(236, 72, 153, 0.45);
  background: linear-gradient(135deg, rgba(139, 92, 246, 0.14), rgba(236, 72, 153, 0.10) 52%, rgba(251, 146, 60, 0.08));
  box-shadow: 0 12px 32px rgba(236, 72, 153, 0.08);
}
.pb-agent-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }
.pb-agent-kicker { font-family: var(--font-mono); font-size: 0.72rem; font-weight: 800; letter-spacing: 0.08em; color: var(--gold); text-transform: uppercase; }
.pb-agent-title { font-size: 1.18rem; font-weight: 900; letter-spacing: -0.02em; color: var(--text); margin-bottom: 6px; }
.pb-agent-pitch { font-size: 0.88rem; color: var(--text-2); line-height: 1.55; margin-bottom: 14px; }
.pb-agent-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.pb-cmd-strip {
  margin-top: 12px;
  padding: 9px 12px;
  border-radius: 10px;
  background: rgba(10, 10, 16, 0.55);
  border: 1px solid var(--border);
  font-family: var(--font-mono);
  font-size: 0.76rem;
  color: var(--text-2);
  overflow-x: auto;
  white-space: nowrap;
}
[data-theme="light"] .pb-cmd-strip { background: rgba(15, 15, 25, 0.05); }
.pb-qs { margin-top: 12px; border-top: 1px solid var(--border); padding-top: 10px; }
.pb-qs summary { cursor: pointer; font-size: 0.82rem; font-weight: 700; color: var(--text); list-style: none; display: flex; align-items: center; justify-content: space-between; }
.pb-qs summary::-webkit-details-marker { display: none; }
.pb-qs ol { margin: 10px 0 0 18px; display: flex; flex-direction: column; gap: 6px; font-size: 0.82rem; color: var(--text-2); line-height: 1.5; }
ul.guide-toc-list { list-style: none; margin: 10px 0 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
ul.guide-toc-list li { min-width: 0; }
ul.guide-toc-list a { display: block; white-space: normal; overflow-wrap: anywhere; line-height: 1.4; text-decoration: none; }
ul.guide-toc-list li.toc-h2 { margin-top: 5px; }
ul.guide-toc-list li.toc-h2:first-child { margin-top: 0; }
ul.guide-toc-list li.toc-h2 a { font-weight: 700; color: var(--text); font-size: 0.86rem; }
ul.guide-toc-list li.toc-h3 { padding-left: 14px; border-left: 1px solid var(--border); margin-left: 6px; }
ul.guide-toc-list li.toc-h3 a { color: var(--text-2); font-size: 0.8rem; }
ul.guide-toc-list a:hover { color: var(--pink); }
ul.guide-toc-list code { font-family: var(--font-mono); font-size: 0.88em; background: rgba(255,255,255,0.06); padding: 1px 4px; border-radius: 4px; }
[data-theme="light"] ul.guide-toc-list code { background: rgba(15,23,42,0.07); }
.pb-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.pb-card {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}
.pb-card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
.pb-card-title { font-size: 0.98rem; font-weight: 800; color: var(--text); line-height: 1.3; }
.pb-card-meta { font-family: var(--font-mono); font-size: 0.74rem; color: var(--text-3); }
.pb-card-impact { font-size: 0.84rem; font-weight: 700; color: var(--green); line-height: 1.42; }
.pb-card-body { font-size: 0.83rem; color: var(--text-2); line-height: 1.52; }
.pb-card-caveat { font-size: 0.78rem; color: var(--text-2); background: var(--card-2); border-left: 3px solid var(--orange); padding: 7px 10px; border-radius: 6px; line-height: 1.45; }
.pb-card.dead-end { border-color: rgba(248, 113, 113, 0.28); }
.pb-card.trap-crit { border-color: rgba(244, 63, 94, 0.4); }
.pb-diag-list { display: flex; flex-direction: column; gap: 10px; margin-top: 16px; }
.pb-diag-row {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.pb-diag-top { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.pb-diag-cmd {
  font-family: var(--font-mono);
  font-size: 0.76rem;
  color: var(--text);
  background: var(--card-2);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 7px 10px;
  overflow-x: auto;
  white-space: nowrap;
}
.pb-filter-bar {
  position: sticky;
  top: 58px;
  z-index: 35;
  margin-top: 22px;
  padding: 12px 14px;
  border-radius: 14px;
  border: 1px solid var(--border-strong);
  background: rgba(17, 17, 25, 0.90);
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
[data-theme="light"] .pb-filter-bar { background: rgba(255, 255, 255, 0.92); }
.pb-filter-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.pb-filter-label { font-family: var(--font-mono); font-size: 0.68rem; font-weight: 700; color: var(--text-3); text-transform: uppercase; letter-spacing: 0.06em; margin-right: 2px; }
.pb-f-pill {
  border: 1px solid var(--border);
  background: var(--card-2);
  color: var(--text-2);
  border-radius: 999px;
  padding: 4px 10px;
  font-size: 0.74rem;
  font-weight: 600;
  cursor: pointer;
  transition: border-color .15s, color .15s, background .15s;
}
.pb-f-pill:hover { border-color: rgba(236, 72, 153, 0.45); color: var(--text); }
.pb-f-pill.active { background: rgba(236, 72, 153, 0.16); border-color: rgba(236, 72, 153, 0.52); color: var(--text); }
[data-theme="light"] .pb-f-pill.active { background: rgba(236, 72, 153, 0.12); color: #9d174d; }
.pb-search-input {
  flex: 1 1 210px;
  min-width: 160px;
  background: var(--card-2);
  border: 1px solid var(--border);
  border-radius: 9px;
  padding: 6px 11px;
  color: var(--text);
  font-family: var(--font-mono);
  font-size: 0.8rem;
}
.pb-search-input::placeholder { color: var(--text-3); }
.pb-match-count { font-family: var(--font-mono); font-size: 0.74rem; font-weight: 700; color: var(--pink); margin-left: auto; }
.pb-tier-head {
  margin-top: 18px;
  margin-bottom: 12px;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--card-2);
  padding: 10px 14px;
}
.pb-tier-head > summary {
  cursor: pointer;
  list-style: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  font-size: 0.92rem;
  font-weight: 800;
  color: var(--text);
}
.pb-tier-head > summary::-webkit-details-marker { display: none; }
.pb-tier-head > .pb-grid { margin-top: 12px; }
.pb-card.pb-hyp {
  border-color: rgba(96, 165, 250, 0.40);
  border-left: 3px solid var(--blue);
  background: linear-gradient(180deg, rgba(96, 165, 250, 0.06), var(--card) 55%);
}
.pb-card.pb-hyp.pb-hyp-t3 {
  border-color: rgba(251, 146, 60, 0.42);
  border-left: 3px solid var(--orange);
  background: linear-gradient(180deg, rgba(251, 146, 60, 0.06), var(--card) 55%);
}
[data-theme="light"] .pb-card.pb-hyp { background: linear-gradient(180deg, rgba(59, 130, 246, 0.05), var(--card) 55%); }
[data-theme="light"] .pb-card.pb-hyp.pb-hyp-t3 { background: linear-gradient(180deg, rgba(249, 115, 22, 0.05), var(--card) 55%); }
.pb-details { margin-top: 4px; border-top: 1px solid var(--border); padding-top: 8px; }
.pb-details > summary {
  cursor: pointer;
  list-style: none;
  font-family: var(--font-mono);
  font-size: 0.74rem;
  font-weight: 700;
  color: var(--pink);
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.pb-details > summary::-webkit-details-marker { display: none; }
.pb-details-body { margin-top: 8px; display: flex; flex-direction: column; gap: 7px; }
.pb-warn-box {
  font-size: 0.78rem;
  color: #fecaca;
  background: rgba(248, 113, 113, 0.10);
  border: 1px solid rgba(248, 113, 113, 0.34);
  border-left: 3px solid var(--red);
  border-radius: 7px;
  padding: 7px 10px;
  line-height: 1.45;
}
[data-theme="light"] .pb-warn-box { color: #991b1b; background: rgba(239, 68, 68, 0.08); }
.pb-id-row { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.pb-id-chip {
  display: inline-flex;
  align-items: center;
  padding: 2px 7px;
  border-radius: 6px;
  border: 1px solid var(--border-strong);
  background: var(--card-2);
  color: var(--text-2);
  font-family: var(--font-mono);
  font-size: 0.70rem;
  font-weight: 600;
  text-decoration: none;
}
.pb-id-chip:hover { border-color: var(--pink); color: var(--text); }
.pb-anchor-btn {
  border: 1px solid var(--border);
  background: transparent;
  color: var(--text-3);
  border-radius: 6px;
  padding: 1px 6px;
  font-family: var(--font-mono);
  font-size: 0.70rem;
  font-weight: 700;
  cursor: pointer;
  flex-shrink: 0;
}
.pb-anchor-btn:hover { border-color: var(--pink); color: var(--pink); }
.pb-is-hidden { display: none !important; }
.pb-md-body {
  line-height: 1.65;
  font-size: 0.92rem;
  color: var(--text-2);
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.pb-md-body h2, .pb-md-body h3, .pb-md-body h4 {
  color: var(--text);
  font-weight: 800;
  scroll-margin-top: 84px;
}
.pb-md-body h2 {
  border-top: 1px solid var(--border);
  padding-top: 18px;
  margin-top: 12px;
  font-size: 1.32rem;
}
.pb-md-body h3 {
  font-size: 1.05rem;
  margin-top: 8px;
}
.pb-md-body ul, .pb-md-body ol {
  margin-left: 20px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.pb-md-body strong { color: var(--text); }
.pb-md-body a {
  color: var(--pink);
  text-decoration: underline;
  text-underline-offset: 3px;
}
.pb-md-pre {
  background: var(--card-2);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px 14px;
  overflow-x: auto;
  font-family: var(--font-mono);
  font-size: 0.78rem;
  line-height: 1.5;
  color: var(--text);
}
.pb-md-hr {
  border: 0;
  border-top: 1px solid var(--border);
  margin: 8px 0;
}
@media (max-width: 920px) {
  .pb-grid { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 640px) {
  .pb-agent-box { padding: 16px; }
  .pb-card { padding: 15px 14px; }
  .pb-teaser { padding: 14px; }
  .pb-filter-bar { top: 52px; padding: 10px; }
  .pb-search-input { font-size: 16px; }
}

/* WAVE 2: WOW HERO, SPOTLIGHT MAC CHECKER, 16 GB ALERT, COMPACT CARDS, LAUNCHERS & 390PX MOBILE BENCHMARKS */
.hero { min-height: auto; padding: 38px 0 48px; }
.hero-grid { grid-template-columns: minmax(0, 1.08fr) minmax(0, 1fr); gap: 30px; align-items: start; }
.hero-fresh-pill {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 12px;
  border-radius: 999px;
  background: rgba(14, 14, 22, 0.78);
  border: 1px solid rgba(255, 255, 255, 0.16);
  font-family: var(--font-mono);
  font-size: 0.74rem;
  font-weight: 600;
  color: #e8e8f4;
  margin-bottom: 14px;
}
.hero-title {
  font-size: clamp(2.3rem, 4.2vw, 3.55rem);
  line-height: 1.02;
  letter-spacing: -0.04em;
  margin-bottom: 12px;
}
.hero-verdict {
  font-size: clamp(1.32rem, 2.3vw, 1.9rem);
  font-weight: 800;
  letter-spacing: -0.025em;
  margin-top: 8px;
  line-height: 1.12;
}
.hero-sub {
  max-width: 54ch;
  font-size: 0.96rem;
  line-height: 1.5;
  margin-bottom: 14px;
}
.hero-pulse-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
  padding: 9px 13px;
  border-radius: 12px;
  background: rgba(14, 14, 22, 0.80);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border: 1px solid rgba(255, 255, 255, 0.15);
  font-family: var(--font-mono);
  font-size: 0.74rem;
  color: #e6e6f4;
  margin-bottom: 14px;
}
.hero-pulse-delta { color: #34d399; font-weight: 700; }
.hero-pulse-sep { opacity: 0.45; }
.hero-pulse-alert {
  color: #fca5a5;
  font-weight: 700;
  text-decoration: underline;
  text-underline-offset: 3px;
}
.hero-pulse-alert:hover { color: #ffffff; }
.hero-tier-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.hero-tier-card {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgba(13, 13, 21, 0.82);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border: 1px solid rgba(255, 255, 255, 0.14);
  color: #f4f4f8;
  transition: border-color .15s, transform .15s;
}
.hero-tier-card:hover { border-color: rgba(244, 114, 182, 0.65); transform: translateY(-1px); }
.hero-tier-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.hero-tier-lbl { font-family: var(--font-mono); font-size: 0.69rem; font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase; color: #b4b4c9; }
.hero-tier-grade { font-family: var(--font-mono); font-size: 0.69rem; font-weight: 800; padding: 1px 6px; border-radius: 999px; background: rgba(167, 139, 250, 0.18); color: #e9d5ff; border: 1px solid rgba(167, 139, 250, 0.4); }
.hero-tier-fps { font-family: var(--font-mono); font-size: 0.92rem; font-weight: 800; color: #ffffff; font-variant-numeric: tabular-nums; }
.hero-tier-port { font-size: 0.74rem; color: #c4c4d8; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

/* HERO SPOTLIGHT MAC CHECKER (static soft glow, 1px gradient border) */
.mac-checker-spotlight {
  scroll-margin-top: 84px;
  border-radius: 18px;
  padding: 18px 20px;
  border: 1px solid transparent;
  background:
    linear-gradient(rgba(15, 15, 24, 0.95), rgba(15, 15, 24, 0.95)) padding-box,
    linear-gradient(135deg, var(--purple), var(--pink), var(--orange)) border-box;
  box-shadow: 0 20px 50px rgba(0, 0, 0, 0.45), 0 0 34px rgba(236, 72, 153, 0.15);
  color: #f4f4f8;
  display: flex;
  flex-direction: column;
  gap: 11px;
}
[data-theme="light"] .mac-checker-spotlight {
  background:
    linear-gradient(rgba(255, 255, 255, 0.98), rgba(255, 255, 255, 0.98)) padding-box,
    linear-gradient(135deg, var(--purple), var(--pink), var(--orange)) border-box;
  box-shadow: 0 18px 42px rgba(15, 15, 25, 0.18), 0 0 26px rgba(190, 24, 93, 0.10);
  color: var(--text);
}
.mc-spot-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.mc-spot-title { font-size: 1.05rem; font-weight: 800; letter-spacing: -0.02em; }
.mc-group { display: flex; flex-direction: column; gap: 6px; }
.mc-group-lbl { font-family: var(--font-mono); font-size: 0.68rem; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase; color: var(--text-3); }
.mc-btn-row { display: flex; flex-wrap: wrap; gap: 6px; }
.mc-pill-btn {
  min-height: 34px;
  padding: 5px 11px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: var(--card-2);
  color: var(--text-2);
  font-family: var(--font-mono);
  font-size: 0.76rem;
  font-weight: 700;
  cursor: pointer;
  transition: border-color .15s, background .15s, color .15s;
}
.mc-pill-btn:hover { border-color: var(--pink); color: var(--text); }
.mc-pill-btn.active { background: var(--pink); border-color: var(--pink); color: var(--on-pink); }
.mc-spot-verdict {
  padding: 11px 13px;
  border-radius: 12px;
  background: var(--card-2);
  border: 1px solid var(--border);
  font-size: 0.83rem;
  color: var(--text-2);
  line-height: 1.48;
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.mc-spot-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; padding-top: 2px; }
.mc-spot-actions .rc-btn { font-size: 0.76rem; padding: 6px 11px; }
.mc-jump-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 6px 12px;
  border-radius: 999px;
  background: var(--pink);
  color: var(--on-pink);
  font-family: var(--font-mono);
  font-size: 0.75rem;
  font-weight: 800;
  border: 1px solid var(--pink);
}
.mc-jump-btn:hover { filter: brightness(1.06); }

/* ACTIVE 16 GB ALERT BANNER */
.alert-16gb {
  scroll-margin-top: 84px;
  margin: 18px 0 14px;
  padding: 14px 18px;
  border-radius: 14px;
  border: 1px solid rgba(248, 113, 113, 0.48);
  background: rgba(248, 113, 113, 0.09);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
}
[data-theme="light"] .alert-16gb {
  border-color: rgba(185, 28, 28, 0.36);
  background: #fef2f2;
}
.alert-16gb-main { flex: 1 1 420px; min-width: 0; }
.alert-16gb-kicker { font-family: var(--font-mono); font-size: 0.7rem; font-weight: 800; letter-spacing: 0.07em; text-transform: uppercase; color: var(--red); }
.alert-16gb-title { font-size: 0.96rem; font-weight: 800; color: var(--text); margin-top: 2px; }
.alert-16gb-body { font-size: 0.83rem; color: var(--text-2); margin-top: 3px; line-height: 1.46; }
.alert-16gb-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; flex-shrink: 0; }
.alert-16gb-btn {
  display: inline-flex;
  align-items: center;
  padding: 7px 13px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: var(--card);
  color: var(--text);
  font-family: var(--font-mono);
  font-size: 0.75rem;
  font-weight: 700;
}
.alert-16gb-btn:hover { border-color: var(--red); }
.alert-16gb-btn.primary { border-color: var(--red); color: var(--red); }

/* THIS WEEK'S REAL WINS + COLLAPSED TECHNICAL SYNC LOG */
.wins-section {
  scroll-margin-top: 84px;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 16px;
  padding: 18px 20px;
  margin-bottom: 18px;
}
.wins-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
.wins-title { font-size: 1.08rem; font-weight: 800; letter-spacing: -0.02em; color: var(--text); }
.wins-date { font-family: var(--font-mono); font-size: 0.74rem; color: var(--text-3); }
.wins-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
.win-card {
  padding: 11px 13px;
  border-radius: 11px;
  background: var(--card-2);
  border: 1px solid var(--border);
  font-size: 0.84rem;
  color: var(--text-2);
  line-height: 1.48;
}
.win-card strong { color: var(--text); }
.tech-log-details {
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--card-2);
  overflow: hidden;
}
.tech-log-summary {
  list-style: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 14px;
  cursor: pointer;
  font-family: var(--font-mono);
  font-size: 0.78rem;
  font-weight: 700;
  color: var(--text-2);
}
.tech-log-summary::-webkit-details-marker { display: none; }
.tech-log-summary:hover { color: var(--text); }
.tech-log-details[open] .faq-chev { transform: rotate(45deg); }
.tech-log-body { padding: 12px 14px 14px; border-top: 1px solid var(--border); display: flex; flex-direction: column; gap: 10px; }

/* COMPACT COLLAPSED PROJECT CARDS (MW-SCORE v2.0 + 0->60 FPS BAR) */
.race-card { padding: 15px 18px; border-radius: 14px; }
.race-card.is-extra-hidden { display: none; }
.rc-v2-top { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.rc-v2-left { display: flex; align-items: center; gap: 10px; min-width: 0; flex: 1 1 240px; }
.rc-v2-left .rc-avatar { width: 38px; height: 38px; flex-shrink: 0; }
.rc-v2-left .rc-rank { width: 22px; font-size: 1.15rem; }
.rc-v2-left .rc-name { font-size: 1.02rem; line-height: 1.2; }
.rc-v2-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; justify-content: flex-end; }
.mw-score-badge {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 6px 12px;
  border-radius: 10px;
  background: var(--card-2);
  border: 1px solid var(--border-strong);
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}
.mw-score-num, .rc-mw-score {
  font-size: 1.55rem;
  font-weight: 800;
  line-height: 1;
  letter-spacing: -0.03em;
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  color: var(--text);
}
.mw-grade-pill {
  font-size: 0.74rem;
  font-weight: 800;
  padding: 2px 7px;
  border-radius: 999px;
  background: rgba(167, 139, 250, 0.16);
  color: var(--purple);
  border: 1px solid rgba(167, 139, 250, 0.35);
}
.mw-grade-pill.grade-a { background: rgba(52, 211, 153, 0.14); color: var(--green); border-color: rgba(52, 211, 153, 0.38); }
[data-theme="light"] .mw-grade-pill.grade-a { background: #ecfdf5; border-color: rgba(4, 120, 87, 0.35); }
.mw-grade-pill.grade-b { background: rgba(96, 165, 250, 0.14); color: var(--blue); border-color: rgba(96, 165, 250, 0.38); }
[data-theme="light"] .mw-grade-pill.grade-b { background: #eff6ff; border-color: rgba(29, 78, 216, 0.30); }
.mw-grade-pill.grade-c { background: rgba(250, 204, 21, 0.14); color: var(--gold); border-color: rgba(250, 204, 21, 0.38); }
[data-theme="light"] .mw-grade-pill.grade-c { background: #fefce8; border-color: rgba(133, 77, 14, 0.30); }
.mw-grade-pill.grade-d { background: rgba(248, 113, 113, 0.14); color: var(--red); border-color: rgba(248, 113, 113, 0.38); }
[data-theme="light"] .mw-grade-pill.grade-d { background: #fef2f2; border-color: rgba(185, 28, 28, 0.30); }
.act-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 9px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--card-2);
  font-family: var(--font-mono);
  font-size: 0.7rem;
  font-weight: 700;
  color: var(--text-2);
  white-space: nowrap;
}
.act-badge i { width: 6px; height: 6px; border-radius: 50%; background: var(--text-3); display: inline-block; }
.act-badge.act-very-active { color: var(--green); border-color: rgba(52, 211, 153, 0.35); }
.act-badge.act-very-active i { background: var(--green); }
.act-badge.act-active { color: var(--blue); border-color: rgba(96, 165, 250, 0.35); }
.act-badge.act-active i { background: var(--blue); }
.act-badge.act-quiet { color: var(--gold); }
.act-badge.act-quiet i { background: var(--gold); }
.rc-v2-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px 14px;
  flex-wrap: wrap;
  margin-top: 10px;
}
.rc-v2-meta .pill-row { margin: 0; gap: 6px; }
.rc-spec-strip {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 14px;
  font-family: var(--font-mono);
  font-size: 0.75rem;
  color: var(--text-2);
}
.rc-spec-item strong { color: var(--text); font-weight: 700; }
.fps60-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 170px;
  flex: 1 1 190px;
  max-width: 260px;
}
.fps60-track {
  position: relative;
  flex: 1;
  height: 8px;
  border-radius: 999px;
  background: var(--card-2);
  border: 1px solid var(--border);
  overflow: visible;
}
.fps60-fill {
  height: 100%;
  border-radius: 999px;
  background: var(--grad);
}
.fps60-fill.is-unver { background: var(--text-3); opacity: 0.45; }
.fps60-tick30 {
  position: absolute;
  left: 50%;
  top: -3px;
  bottom: -3px;
  width: 1.5px;
  background: var(--text-2);
  opacity: 0.75;
}
.fps60-lbl { font-family: var(--font-mono); font-size: 0.69rem; color: var(--text-3); white-space: nowrap; }
.rc-short { font-size: 0.87rem; color: var(--text-2); line-height: 1.46; margin: 9px 0 10px; }
.rc-v2-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.rc-tech-details {
  width: 100%;
  margin-top: 6px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--card-2);
  overflow: hidden;
}
.rc-tech-summary {
  list-style: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 12px;
  cursor: pointer;
  font-family: var(--font-mono);
  font-size: 0.74rem;
  font-weight: 700;
  color: var(--text-2);
}
.rc-tech-summary::-webkit-details-marker { display: none; }
.rc-tech-summary:hover { color: var(--text); }
.rc-tech-details[open] .rc-tech-chev { transform: rotate(45deg); }
.rc-tech-chev { color: var(--pink); font-weight: 800; transition: transform .15s; }
.rc-tech-body { padding: 13px 15px 15px; border-top: 1px solid var(--border); display: flex; flex-direction: column; gap: 13px; }
.rc-drawer-sec { display: flex; flex-direction: column; gap: 7px; }
.rc-drawer-head {
  font-family: var(--font-mono);
  font-size: 0.7rem;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text-3);
}
.rc-mw-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}
.rc-mw-pill {
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--card);
  border: 1px solid var(--border);
  font-family: var(--font-mono);
  font-size: 0.72rem;
  color: var(--text-2);
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.rc-mw-pill-top { display: flex; justify-content: space-between; align-items: baseline; gap: 6px; }
.rc-mw-pill strong { color: var(--text); }
.rc-mw-bar-track {
  height: 5px;
  border-radius: 999px;
  background: var(--card-2);
  overflow: hidden;
}
.rc-mw-bar-fill {
  height: 100%;
  border-radius: 999px;
  background: var(--grad);
}
.rc-mw-pill.is-pen { border-color: rgba(248, 113, 113, 0.45); color: var(--red); }
.rc-mw-pill.is-pen strong { color: var(--red); }
.rc-mw-bar-fill.is-pen { background: var(--red); }
.rc-parity-foot {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  color: var(--text-3);
  padding: 6px 10px;
  border-radius: 8px;
  background: var(--card);
  border: 1px solid var(--border);
}
.rc-climb-box {
  padding: 11px 13px;
  border-radius: 10px;
  background: rgba(167, 139, 250, 0.08);
  border: 1px solid rgba(167, 139, 250, 0.28);
}
[data-theme="light"] .rc-climb-box {
  background: rgba(124, 58, 237, 0.06);
  border-color: rgba(124, 58, 237, 0.24);
}
.rc-climb-head {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 800;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--purple);
  margin-bottom: 6px;
}
.rc-climb-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 0.81rem;
  color: var(--text);
  line-height: 1.44;
}
.rc-climb-list li { display: flex; gap: 7px; align-items: flex-start; }
.rc-climb-list li::before {
  content: '→';
  font-family: var(--font-mono);
  font-weight: 800;
  color: var(--pink);
  flex-shrink: 0;
}
.rc-status-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.rc-blocker-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.rc-blocker-item {
  font-size: 0.8rem;
  color: var(--text-2);
  line-height: 1.44;
  padding-left: 12px;
  position: relative;
}
.rc-blocker-item::before {
  content: '';
  position: absolute;
  left: 0;
  top: 7px;
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--orange);
}
.rc-blocker-item.sev-major::before { background: var(--red); }
.rc-blocker-sev {
  font-family: var(--font-mono);
  font-size: 0.67rem;
  font-weight: 800;
  text-transform: uppercase;
  padding: 1px 5px;
  border-radius: 4px;
  margin-right: 5px;
  background: rgba(248, 113, 113, 0.16);
  color: var(--red);
  border: 1px solid rgba(248, 113, 113, 0.35);
}
.rc-blocker-link {
  font-family: var(--font-mono);
  font-size: 0.71rem;
  color: var(--pink);
  margin-left: 5px;
  text-decoration: underline;
  text-underline-offset: 2px;
  white-space: nowrap;
}
.rc-drawer-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 14px;
  padding-top: 10px;
  border-top: 1px solid var(--border);
  font-size: 0.76rem;
  color: var(--text-3);
}
.ports-reveal-wrap { display: flex; justify-content: center; margin-top: 18px; }
.ports-reveal-btn {
  padding: 10px 20px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: var(--card);
  color: var(--text);
  font-family: var(--font-mono);
  font-size: 0.8rem;
  font-weight: 700;
  cursor: pointer;
  transition: border-color .15s, background .15s;
}
.ports-reveal-btn:hover { border-color: var(--pink); background: var(--card-hover); }

/* UNIFIED COMPACT LAUNCHERS (#mac-launcher) */
.launcher-grid-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  margin-top: 12px;
}
.lch-col {
  padding: 14px 16px;
  border-radius: 14px;
  background: var(--card);
  border: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.lch-col-head { display: flex; align-items: center; gap: 12px; }
.lch-col-logo { width: 48px; height: 48px; object-fit: contain; flex-shrink: 0; border-radius: 10px; background: #0f172a; padding: 4px; }
.lch-col-title { font-size: 0.96rem; font-weight: 800; color: var(--text); line-height: 1.22; }
.lch-col-desc { font-size: 0.83rem; color: var(--text-2); line-height: 1.46; }
.lch-col-warn { font-size: 0.78rem; font-weight: 700; color: var(--red); }
.lch-col-foot { margin-top: auto; padding-top: 4px; display: flex; gap: 8px; flex-wrap: wrap; }
.lch-reqs-bar {
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--border);
  font-size: 0.79rem;
  color: var(--text-2);
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.lch-reqs-bar strong { color: var(--text); }

/* COLLAPSIBLE SECONDARY SECTIONS (.sec-fold) */
.sec-fold {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 16px;
  overflow: hidden;
  margin-top: 22px;
}
.sec-fold-summary {
  list-style: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 16px 20px;
  cursor: pointer;
}
.sec-fold-summary::-webkit-details-marker { display: none; }
.sec-fold-summary:hover { background: var(--card-hover); }
.sec-fold[open] > .sec-fold-summary .faq-chev { transform: rotate(45deg); }
.sec-fold-title { font-size: 1.05rem; font-weight: 800; color: var(--text); letter-spacing: -0.02em; }
.sec-fold-sub { font-size: 0.82rem; color: var(--text-2); margin-top: 2px; }
.sec-fold-body { padding: 16px 20px 20px; border-top: 1px solid var(--border); }
.mw-why-box {
  padding: 16px 18px;
  border-radius: 14px;
  background: var(--card-2);
  border: 1px solid var(--border-strong);
  margin-bottom: 18px;
}
.mw-why-title { font-size: 1.04rem; font-weight: 800; color: var(--text); margin-bottom: 6px; }
.mw-why-desc { font-size: 0.84rem; color: var(--text-2); line-height: 1.54; margin-bottom: 12px; }
.mw-pillars-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
.mw-pillar-card { padding: 10px 12px; border-radius: 10px; background: var(--card); border: 1px solid var(--border); font-size: 0.78rem; color: var(--text-2); line-height: 1.44; }
.mw-pillar-card strong { display: block; color: var(--text); font-family: var(--font-mono); font-size: 0.74rem; margin-bottom: 3px; }
.cmp-lch-strip {
  margin-top: 14px;
  padding: 13px 16px;
  border-radius: 12px;
  background: var(--card-2);
  border: 1px solid var(--border);
  font-size: 0.84rem;
  color: var(--text-2);
  line-height: 1.5;
  scroll-margin-top: 84px;
}
.cmp-lch-strip strong { color: var(--text); }
.mt-note-btn {
  display: none;
  margin-top: 4px;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: var(--card);
  color: var(--pink);
  font-family: var(--font-mono);
  font-size: 0.7rem;
  font-weight: 700;
  cursor: pointer;
}

@media (max-width: 920px) {
  .hero-grid, .wins-grid, .launcher-grid-2, .mw-pillars-grid, .rc-status-grid { grid-template-columns: minmax(0, 1fr); }
  .rc-mw-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}

/* 390px MOBILE STACKED CARDS FOR #mac-tests (ZERO HORIZONTAL OVERFLOW) */
@media (max-width: 640px) {
  .hero { padding: 24px 0 34px; }
  .hero-title { font-size: clamp(1.95rem, 8.2vw, 2.55rem); }
  .hero-verdict { font-size: clamp(1.15rem, 5vw, 1.45rem); }
  .hero-tier-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .mac-checker-spotlight { padding: 14px; border-radius: 14px; }
  .rc-mw-grid { grid-template-columns: minmax(0, 1fr); }
  .fps60-wrap { max-width: none; }
  table.mt-table { min-width: 0; width: 100%; display: block; }
  table.mt-table thead {
    position: absolute;
    width: 1px;
    height: 1px;
    padding: 0;
    margin: -1px;
    overflow: hidden;
    clip: rect(0, 0, 0, 0);
    white-space: nowrap;
    border: 0;
  }
  table.mt-table tbody { display: flex; flex-direction: column; gap: 10px; padding: 10px; }
  table.mt-table tr {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 6px 10px;
    padding: 12px 13px;
    border: 1px solid var(--border);
    border-radius: 12px;
    background: var(--card-2);
  }
  table.mt-table tr:hover td { background: transparent; }
  table.mt-table td { display: block; padding: 0; border: 0; text-align: left; min-width: 0; }
  table.mt-table td:first-child, table.mt-table td:last-child { padding: 0; text-align: left; }
  table.mt-table td:nth-child(1) { grid-column: 1; font-weight: 800; color: var(--text); }
  table.mt-table td:nth-child(2) { grid-column: 2; text-align: right; font-weight: 700; color: var(--text-2); }
  table.mt-table td:nth-child(3) { grid-column: 1; font-size: 0.84rem; }
  table.mt-table td:nth-child(4) { grid-column: 2; text-align: right; }
  table.mt-table td:nth-child(5) {
    grid-column: 1 / -1;
    padding: 7px 10px;
    border-radius: 8px;
    background: var(--card);
    border: 1px solid var(--border);
    font-size: 0.92rem;
    font-weight: 800;
  }
  table.mt-table td:nth-child(6) { grid-column: 1; grid-row: 4; }
  table.mt-table td:nth-child(7) { grid-column: 1 / -1; grid-row: 5; }
  table.mt-table td:nth-child(8) { grid-column: 2; grid-row: 4; text-align: right; }
  table.mt-table td[colspan] { grid-column: 1 / -1; text-align: center; }
  table.mt-table .mt-note-txt { -webkit-line-clamp: 2; }
  table.mt-table .mt-note-btn { display: inline-flex; align-items: center; }
}

@media (prefers-reduced-motion: reduce) {
  .hero-bg { animation: none; transform: scale(1.0); }
  .live-dot, .master-fill::after { animation: none; }
  .master-fill, .seg6-fill, .sm-fill, .inline-bar-fill { transition: none; }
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
  const DATA = window.METALWATCH_DATA;

  // 2-layer i18n: static UI keys live in DATA.i18n.ui; dynamic data strings are hash-cached
  // in data/i18n/content.json on disk and indexed here by English source text for instant
  // synchronous file:// switching with zero extra token cost on unchanged strings.
  const SUPPORTED_LANGS = ['en', 'es', 'fr', 'de', 'pt'];
  const LANG_LABELS = {
    en: 'English',
    es: 'Español',
    fr: 'Français',
    de: 'Deutsch',
    pt: 'Português',
  };
  const I18N_UI = (DATA.i18n && DATA.i18n.ui) || {};
  const I18N_CONTENT_BY_EN = {};
  if (DATA.i18n && DATA.i18n.content) {
    Object.keys(DATA.i18n.content).forEach((h) => {
      const entry = DATA.i18n.content[h];
      if (entry && entry.en) I18N_CONTENT_BY_EN[String(entry.en).trim()] = entry;
    });
  }

  const PAGE_LANG = (DATA && DATA.page_lang && SUPPORTED_LANGS.includes(DATA.page_lang))
    ? DATA.page_lang
    : 'en';
  let activeLang = PAGE_LANG;
  let barsRevealedOnce = true;
  const cardExpandedState = {};

  function t(key) {
    const pack = I18N_UI[activeLang] || I18N_UI.en || {};
    if (Object.prototype.hasOwnProperty.call(pack, key)) return pack[key];
    const enPack = I18N_UI.en || {};
    return Object.prototype.hasOwnProperty.call(enPack, key) ? enPack[key] : key;
  }

  function tr(enText) {
    if (enText == null) return '';
    const trimmed = String(enText).trim();
    if (!trimmed || activeLang === 'en') return String(enText);
    const entry = I18N_CONTENT_BY_EN[trimmed];
    return (entry && entry[activeLang]) ? entry[activeLang] : String(enText);
  }

  function verKey(ver) {
    const v = String(ver || '').toLowerCase();
    if (v.includes('verified')) return 'ver_verified';
    if (v.includes('provisional')) return 'ver_provisional';
    if (v.includes('self')) return 'ver_self';
    if (v.includes('documented')) return 'ver_documented';
    if (v.includes('groundwork')) return 'ver_groundwork';
    return '';
  }

  function trHwCell(val) {
    const s = String(val || '').trim();
    if (s === 'Yes') return t('yes');
    if (s === 'No') return t('no');
    if (s === 'Yes (Gen 3)') return t('yes_gen3');
    if (s === 'Yes + PSSR') return t('yes_pssr');
    if (s === 'Enhanced') return t('enhanced');
    if (s === 'Geometry Eng.') return t('geom_eng');
    return s;
  }

  function mwTrack(name, props) {
    try {
      if (window.umami && typeof window.umami.track === 'function') {
        if (props) window.umami.track(name, props);
        else window.umami.track(name);
      }
    } catch (_) {}
  }

  // Theme toggle (Dark default like PortWatch live)
  const root = document.documentElement;
  let savedTheme = 'dark';
  try { savedTheme = localStorage.getItem('mw-theme') || 'dark'; } catch (_) {}
  if (savedTheme === 'light') root.setAttribute('data-theme', 'light');
  const themeBtn = document.getElementById('theme-toggle');
  function syncThemeBtn() {
    const isLight = root.getAttribute('data-theme') === 'light';
    themeBtn.title = isLight ? t('theme_to_dark') : t('theme_to_light');
    themeBtn.textContent = isLight ? '☀' : '☾';
  }
  syncThemeBtn();
  themeBtn.addEventListener('click', () => {
    const next = root.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
    if (next === 'light') root.setAttribute('data-theme', 'light');
    else root.removeAttribute('data-theme');
    try { localStorage.setItem('mw-theme', next); } catch (_) {}
    syncThemeBtn();
  });

  // Relative updated time
  function updateAge() {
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

  // Live elapsed timer since executable release (guarded when Hero timer is removed)
  const releaseTs = new Date(DATA.meta.dump_released_utc).getTime();
  function pad(n) { return String(n).padStart(2, '0'); }
  function tickCountdown() {
    const dEl = document.getElementById('cd-d');
    if (!dEl) return;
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

  // Scroll-triggered progress bar animation (starts at 0% on initial reveal, preserves visible
  // widths when DOM re-renders on language switch/filter so bars never snap back to 0%).
  let barObserver = null;
  if ('IntersectionObserver' in window) {
    barObserver = new IntersectionObserver((entries) => {
      entries.forEach(entry => {
        if (!entry.isIntersecting) return;
        const el = entry.target;
        if (el.dataset.width) el.style.width = el.dataset.width;
        barsRevealedOnce = true;
        barObserver.unobserve(el);
      });
    }, { threshold: 0.08, rootMargin: '0px 0px -16px 0px' });
  }
  function observeBars(scope, immediate) {
    const els = (scope || document).querySelectorAll('[data-width]');
    els.forEach(el => {
      if (immediate || !barObserver) {
        el.style.width = el.dataset.width;
      } else {
        barObserver.observe(el);
      }
    });
  }
  window.addEventListener('beforeprint', () => {
    document.querySelectorAll('[data-width]').forEach(el => { el.style.width = el.dataset.width; });
  });
  observeBars(document, false);

  function esc(val) {
    return String(val == null ? '' : val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }
  function escBold(val) {
    return esc(val)
      .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
      .replace(/`([^`]+)`/g, '<code class="inline-code">$1</code>');
  }

  function nvMetalEmblemHtml() {
    // Custom inline Metal-prism + NV SVG replaces blank white GitHub profile avatars cleanly
    return `<span class="av-emblem" aria-hidden="true"><svg viewBox="0 0 46 46" fill="none"><polygon points="23,4 40,14 23,24 6,14" fill="rgba(255,255,255,0.14)" stroke="rgba(255,255,255,0.34)" stroke-width="1"/><polygon points="6,14 23,24 23,42 6,32" fill="rgba(10,10,16,0.28)" stroke="rgba(255,255,255,0.20)" stroke-width="1"/><polygon points="40,14 40,32 23,42 23,24" fill="rgba(255,255,255,0.06)" stroke="rgba(255,255,255,0.22)" stroke-width="1"/><text x="23" y="28.5" text-anchor="middle" fill="#ffffff" font-family="JetBrains Mono, monospace" font-size="14.5" font-weight="800" letter-spacing="-0.5">NV</text></svg></span>`;
  }

  function avatarHtml(initials, repo, isPrivate, useGithubAvatar) {
    if (useGithubAvatar === false && initials === 'NV') {
      return nvMetalEmblemHtml();
    }
    const allowGh = useGithubAvatar !== false;
    const ghOwner = (allowGh && !isPrivate && repo && repo.includes('/') && !repo.includes(' '))
      ? repo.split('/')[0]
      : '';
    const avImg = ghOwner
      ? `<img class="av-img" src="https://github.com/${esc(ghOwner)}.png?size=96" alt="" role="presentation" loading="lazy" onerror="this.remove()">`
      : '';
    return `<span class="av-txt">${esc(initials)}</span>${avImg}`;
  }

  // Visibility filter (Active default / Open-Source / Private / Archived / All) & sorting
  let activeVis = 'active';
  let activeSort = 'mw';
  let showAllPorts = false;
  const TRACK_PREVIEW_CAP = { fast_track: 5, native: 3 };

  function gradeTone(grade) {
    const g = String(grade || 'D');
    if (g.startsWith('S') || g.startsWith('A')) return 'grade-a';
    if (g.startsWith('B')) return 'grade-b';
    if (g.startsWith('C')) return 'grade-c';
    return 'grade-d';
  }

  function actCls(actKey) {
    if (actKey === 'act_very_active') return 'act-very-active';
    if (actKey === 'act_active') return 'act-active';
    if (actKey === 'act_quiet') return 'act-quiet';
    return '';
  }

  function shortStackPill(p) {
    if (p.pill_override === 'pill_arm64') return `<span class="pill arm64">${esc(t('stack_pure_arm64'))}</span>`;
    if (p.pill_override === 'pill_hybrid') return `<span class="pill hybrid">${esc(t('stack_hybrid_metal'))}</span>`;
    if (p.track === 'native') return `<span class="pill native">${esc(t('stack_native_metal'))}</span>`;
    return `<span class="pill fast">${esc(t('stack_d3dmetal'))}</span>`;
  }

  function renderCards(track, mountId, immediateBars) {
    const mount = document.getElementById(mountId);
    if (!mount) return;
    let items = DATA.projects.filter(p => p.track === track);
    if (activeVis === 'active') items = items.filter(p => !p.archived);
    else if (activeVis === 'public') items = items.filter(p => !p.is_private && !p.archived);
    else if (activeVis === 'private') items = items.filter(p => Boolean(p.is_private) && !p.archived);
    else if (activeVis === 'archived') items = items.filter(p => Boolean(p.archived));
    items.sort((a, b) => {
      if (activeSort === 'name') return a.name.localeCompare(b.name);
      if (activeSort === 'score') return (Number(a.archived) - Number(b.archived)) || (b.score - a.score);
      return (Number(a.archived) - Number(b.archived))
        || (Number(b.mw_score || 0) - Number(a.mw_score || 0))
        || (b.score - a.score);
    });

    if (!items.length) {
      mount.innerHTML = `<div class="race-card"><p class="rc-summary" style="margin:0">${esc(t('no_projects'))}</p></div>`;
      return;
    }

    const projectsById = {};
    DATA.projects.forEach(pr => { if (pr && pr.id) projectsById[pr.id] = pr; });
    const cap = (!showAllPorts && activeVis === 'active') ? (TRACK_PREVIEW_CAP[track] || 5) : 9999;

    mount.innerHTML = items.map((p, idx) => {
      const hiddenCls = idx >= cap ? ' is-extra-hidden' : '';
      const verClass = p.verification === 'Verified' ? 'verified' : 'warn';
      const vk = verKey(p.verification);
      const verLabel = vk ? t(vk) : p.verification;
      const stackPill = p.archived
        ? `<span class="pill archived">${esc(t('pill_archived'))}</span>`
        : shortStackPill(p);
      const hub = DATA.port_hubs[p.id];
      const pref = PAGE_LANG === 'en' ? '' : '../';
      const hubBtn = hub
        ? `<a class="rc-btn" href="${localHref(pref + 'ports/' + hub + '/')}">${esc(t('btn_deep_hub'))}</a>`
        : '';
      const mirrorBtn = p.mirror_url
        ? `<a class="rc-btn" href="${esc(p.mirror_url)}" target="_blank" rel="noopener noreferrer">${esc(t('pill_mirror'))}</a>`
        : '';
      const extLabel = p.is_private ? t('btn_thread') : t('btn_github');
      const mwScore = Number(p.mw_score != null ? p.mw_score : p.score);
      const mwGrade = p.mw_grade || 'C';
      const actKey = p.activity_key || 'act_dormant';
      const actLabel = t(actKey);
      const peakFps = Number(p.peak_fps || 0);
      const fpsPct = Math.max(0, Math.min(100, (peakFps / 60.0) * 100.0));
      const isUnver = p.verification !== 'Verified';
      const bd = p.mw_breakdown || {};
      const penVal = Number(bd.penalty || 0);

      let parityTxt = `PortWatch Parity: ${Number(p.score).toFixed(1)}% (${tr(p.milestone)})`;
      const sc = p.scoring || {};
      if (sc.playable) {
        const story = Math.max(0, Math.min(1, Number(sc.story || 0)));
        const rendering = Math.max(0, Math.min(1, Number(sc.rendering || 0)));
        const fpsAvg = Math.max(0, Number(sc.fps_avg || 0));
        const stability = Math.max(0, Math.min(1, Number(sc.stability || 0)));
        const verRaw = String(p.verification || '');
        const isSrCap = !p.archived && verRaw === 'Self-reported';
        const sPts = 17.5 * story;
        const rPts = 12.5 * rendering;
        const pPts = isSrCap ? 0.0 : 10.0 * Math.min(fpsAvg / 30.0, 1.0);
        const stPts = 10.0 * stability;
        const total = Math.round((50.0 + sPts + rPts + pPts + stPts) * 10) / 10;
        const perfPart = isSrCap ? '0.0 FPS (unverified)' : `${pPts.toFixed(2)} Perf (${Number(fpsAvg.toPrecision(12))}/30 FPS)`;
        parityTxt = `PortWatch Parity: ${total.toFixed(1)}% (50.0 Base + ${sPts.toFixed(2)} Story + ${rPts.toFixed(2)} Render + ${perfPart} + ${stPts.toFixed(2)} Stability)`;
      }

      const pillarRows = [
        [t('mw_p1_short'), Number(bd.perf || 0), 24],
        [t('mw_p2_short'), Number(bd.visuals || 0), 14],
        [t('mw_p3_short'), Number(bd.stability || 0), 12],
        [t('mw_p4_short'), Number(bd.breadth || 0), 10],
        [t('mw_p5_short'), Number(bd.arch || 0), 6],
        [t('mw_p6_short'), Number(bd.accessibility || 0), 4],
      ];
      const mwBarsHtml = pillarRows.map(([lbl, val, maxv]) => {
        const pct = Math.max(0, Math.min(100, (val / maxv) * 100));
        return `<div class="rc-mw-pill"><div class="rc-mw-pill-top"><span>${esc(lbl)}</span><strong>${val.toFixed(1)}/${maxv}</strong></div><div class="rc-mw-bar-track"><div class="rc-mw-bar-fill" style="width:${pct.toFixed(0)}%"></div></div></div>`;
      }).join('');
      const penBarHtml = penVal < 0
        ? `<div class="rc-mw-pill is-pen"><div class="rc-mw-pill-top"><span>${esc(t('mw_penalty_lbl'))}</span><strong>${penVal.toFixed(1)}</strong></div><div class="rc-mw-bar-track"><div class="rc-mw-bar-fill is-pen" style="width:${Math.min(100, (Math.abs(penVal) / 4) * 100).toFixed(0)}%"></div></div></div>`
        : '';
      const mwGridHtml = `<div class="rc-drawer-sec"><div class="rc-drawer-head">${esc(t('drawer_breakdown_head'))}</div><div class="rc-mw-grid">${mwBarsHtml}${penBarHtml}</div><div class="rc-parity-foot">${esc(parityTxt)}</div></div>`;

      const headroom = Math.max(0, Math.round((100 - mwScore) * 10) / 10);
      const climbList = Array.isArray(p.climb_tips) ? p.climb_tips : [];
      const climbHtml = climbList.length
        ? `<div class="rc-climb-box"><div class="rc-climb-head">${esc(t('drawer_climb_head').replace('{pts}', headroom.toFixed(1)))}</div><ul class="rc-climb-list">${climbList.map(tip => `<li><span>${esc(tip)}</span></li>`).join('')}</ul></div>`
        : '';

      const worksCompact = (Array.isArray(p.works_compact) && p.works_compact.length)
        ? p.works_compact
        : (p.works || []).slice(0, 3).map(w => tr(w));
      const worksUlHtml = worksCompact.length
        ? `<ul class="wb-list works">${worksCompact.map(w => `<li>${esc(w)}</li>`).join('')}</ul>`
        : `<p class="rc-summary" style="margin:0;font-size:0.8rem">${esc(tr(p.milestone))}</p>`;

      const actBlockers = Array.isArray(p.active_blockers) ? p.active_blockers : [];
      let blockersUlHtml = '';
      if (actBlockers.length) {
        blockersUlHtml = `<ul class="rc-blocker-list">${actBlockers.map(b => {
          const isMaj = b.severity === 'major_regression' || b.severity === 'disqualifying';
          const sevBadge = isMaj ? `<span class="rc-blocker-sev">${esc(b.severity.replace('_', ' '))}</span>` : '';
          const linkHtml = b.source_url && b.source_label
            ? `<a class="rc-blocker-link" href="${esc(b.source_url)}" target="_blank" rel="noopener noreferrer">${esc(b.source_label)} ↗</a>`
            : '';
          return `<li class="rc-blocker-item${isMaj ? ' sev-major' : ''}">${sevBadge}${esc(b.summary)}${linkHtml}</li>`;
        }).join('')}</ul>`;
      } else if (Array.isArray(p.blocking) && p.blocking.length) {
        blockersUlHtml = `<ul class="wb-list blocking">${p.blocking.slice(0, 3).map(b => `<li>${esc(tr(b))}</li>`).join('')}</ul>`;
      } else {
        blockersUlHtml = `<p class="rc-summary" style="margin:0;font-size:0.8rem">${esc(t('drawer_no_blockers'))}</p>`;
      }

      const histHref = hub ? localHref(pref + 'ports/' + hub + '/') : esc(p.url);
      const histAttrs = hub ? '' : ' target="_blank" rel="noopener noreferrer"';
      const detailsLbl = t('card_tech_details').replace('{score}', Number(p.score).toFixed(1));

      return `
      <article class="race-card${p.archived ? ' is-archived' : ''}${hiddenCls}" id="proj-${esc(p.id)}">
        <div class="rc-v2-top">
          <div class="rc-v2-left">
            <div class="rc-rank">${idx + 1}</div>
            <div class="rc-avatar" style="--accent:${esc(p.accent)}">${avatarHtml(p.initials, p.repo, p.is_private, p.use_github_avatar)}</div>
            <div style="min-width:0">
              <h3 class="rc-name">${esc(p.name)}</h3>
              <a class="rc-repo" href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">${esc(p.repo)}</a>
            </div>
          </div>
          <div class="rc-v2-right">
            <div class="mw-score-badge" title="MW-Score v2.0 (0-100)">
              <span class="mw-score-num rc-mw-score">${mwScore.toFixed(1)}</span>
              <span class="mw-grade-pill ${gradeTone(mwGrade)}">${esc(t('mw_grade_prefix'))} ${esc(mwGrade)}</span>
            </div>
            <span class="act-badge ${actCls(actKey)}"><i></i>${esc(actLabel)}</span>
          </div>
        </div>
        <div class="rc-v2-meta">
          <div class="pill-row">
            <span class="pill ${verClass}">${esc(verLabel)}</span>
            ${stackPill}
          </div>
          <div class="rc-spec-strip">
            <span class="rc-spec-item">${esc(t('spec_base_16g'))}: <strong>${esc(p.base_fps_label || t('spec_untested'))}</strong></span>
            <span class="rc-spec-item">${esc(t('spec_pro_max'))}: <strong>${esc(p.high_fps_label || t('spec_unverified'))}</strong></span>
            <span class="rc-spec-item">${esc(t('spec_min_ram'))}: <strong>${esc(p.ram_floor || '24 GB+')}</strong></span>
          </div>
          <div class="fps60-wrap" title="Verified native FPS on 0 to 60 scale (30 FPS tick at midpoint)">
            <div class="fps60-track">
              <div class="fps60-fill${isUnver ? ' is-unver' : ''}" style="width:${fpsPct.toFixed(1)}%"></div>
              <span class="fps60-tick30" aria-hidden="true"></span>
            </div>
            <span class="fps60-lbl">${isUnver ? esc(t('spec_unverified')) : (peakFps > 0 ? peakFps.toFixed(0) + '/60' : '0/60')}</span>
          </div>
        </div>
        <p class="rc-short">${esc(tr(p.summary_short || p.summary))}</p>
        <div class="rc-v2-actions">
          ${hubBtn}
          ${mirrorBtn}
          <a class="rc-btn" href="${esc(p.url)}" target="_blank" rel="noopener noreferrer" data-umami-event="project-outbound" data-umami-event-project="${esc(p.id)}">${esc(extLabel)}</a>
          <button class="rc-btn rc-badge-btn" type="button" data-badge-id="${esc(p.id)}" data-umami-event="badge-copy" data-umami-event-project="${esc(p.id)}">${esc(t('btn_badge'))}</button>
        </div>
        <details class="rc-tech-details" name="port-card">
          <summary class="rc-tech-summary"><span>${esc(detailsLbl)}</span><span class="rc-tech-chev" aria-hidden="true">+</span></summary>
          <div class="rc-tech-body">
            ${mwGridHtml}
            ${climbHtml}
            <div class="rc-status-grid">
              <div class="rc-drawer-sec"><div class="rc-drawer-head">${esc(t('drawer_highlights_head'))}</div>${worksUlHtml}</div>
              <div class="rc-drawer-sec"><div class="rc-drawer-head">${esc(t('drawer_blockers_head'))}</div>${blockersUlHtml}</div>
            </div>
            <div class="rc-drawer-foot">
              <span>${esc(p.stats_line || p.repo)} · ${esc(t('reviewed'))} ${esc(p.reviewed_date || '2026-12-21')}</span>
              <a class="rc-btn" href="${histHref}"${histAttrs}>${esc(t('drawer_full_history'))}</a>
            </div>
          </div>
        </details>
      </article>`;
    }).join('');
    observeBars(mount, true);
  }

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

  // Event delegation for collapsible details toggles & 1-click README SVG badge copy
  ['native-list', 'fast-list'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    el.addEventListener('click', (e) => {
      const bBtn = e.target.closest('.rc-badge-btn');
      if (bBtn) {
        const pid = bBtn.dataset.badgeId;
        if (!pid) return;
        const rootUrl = String((DATA.meta && DATA.meta.site_url) || 'https://metalwatch-vi.github.io/').replace(/\/+$/, '');
        const md = `[![MetalWatch VI](${rootUrl}/badges/${pid}.svg)](${rootUrl}/#proj-${pid})`;
        copyTextClip(md, bBtn, t('btn_badge'));
        return;
      }
      const btn = e.target.closest('.rc-toggle-btn');
      if (!btn) return;
      const card = btn.closest('.race-card');
      const details = card && card.querySelector('.rc-details');
      if (!details) return;
      const collapsed = details.classList.toggle('is-collapsed');
      const pid = card.id && card.id.startsWith('proj-') ? card.id.slice(5) : '';
      if (pid) cardExpandedState[pid] = !collapsed;
      btn.setAttribute('aria-expanded', String(!collapsed));
      btn.textContent = collapsed ? t('btn_details') : t('btn_hide_details');
    });
  });

  function renderAllTracks(immediateBars) {
    renderCards('native', 'native-list', immediateBars);
    renderCards('fast_track', 'fast-list', immediateBars);
  }

  const showAllPortsBtn = document.getElementById('show-all-ports-btn');
  function syncShowAllBtn() {
    if (!showAllPortsBtn) return;
    const totalN = (DATA.projects || []).length;
    showAllPortsBtn.textContent = showAllPorts
      ? t('ports_show_leaders')
      : t('ports_show_all').replace('{n}', String(totalN));
    showAllPortsBtn.setAttribute('aria-expanded', String(showAllPorts));
  }
  if (showAllPortsBtn) {
    showAllPortsBtn.addEventListener('click', () => {
      showAllPorts = !showAllPorts;
      activeVis = showAllPorts ? 'all' : 'active';
      document.querySelectorAll('[data-vis-filter]').forEach(b => {
        b.classList.toggle('active', b.dataset.visFilter === activeVis);
      });
      renderAllTracks(true);
      syncShowAllBtn();
    });
  }

  function setVisFilter(nextVis) {
    activeVis = nextVis;
    showAllPorts = true;
    document.querySelectorAll('[data-vis-filter]').forEach(b => {
      b.classList.toggle('active', b.dataset.visFilter === activeVis);
    });
    renderAllTracks(true);
    syncShowAllBtn();
  }
  document.querySelectorAll('[data-vis-filter]').forEach(btn => {
    btn.addEventListener('click', () => setVisFilter(btn.dataset.visFilter));
  });

  function openTargetInDetails(targetId) {
    if (!targetId) return;
    if (targetId.startsWith('proj-')) {
      const pid = targetId.slice(5);
      const proj = (DATA.projects || []).find(item => item.id === pid);
      if (proj) {
        let el = document.getElementById(targetId);
        if (!el || el.classList.contains('is-extra-hidden') || el.classList.contains('is-filtered-out') || proj.archived) {
          showAllPorts = true;
          if (proj.archived && activeVis !== 'all' && activeVis !== 'archived') {
            activeVis = 'all';
            document.querySelectorAll('[data-vis-filter]').forEach(b => b.classList.toggle('active', b.dataset.visFilter === activeVis));
          }
          renderAllTracks(true);
          syncShowAllBtn();
          el = document.getElementById(targetId);
        }
        if (el) {
          const det = el.querySelector('details.rc-tech-details');
          if (det) det.open = true;
          el.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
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
  const sortSelectEl = document.getElementById('sort-select');
  if (sortSelectEl) {
    sortSelectEl.addEventListener('change', (e) => {
      activeSort = e.target.value;
      renderAllTracks(true);
    });
  }

  // Dynamic Overall header / Ticker / PC Ceiling / PS5 Watch renderers for instant i18n switch
  function renderOverallDynamic() {
    const nativeList = DATA.projects.filter(p => p.track === 'native' && !p.archived);
    const fastList = DATA.projects.filter(p => p.track === 'fast_track' && !p.archived);
    const nativeAll = nativeList.length ? nativeList : DATA.projects.filter(p => p.track === 'native');
    const fastAll = fastList.length ? fastList : DATA.projects.filter(p => p.track === 'fast_track');
    const mwSort = (a, b) => (Number(b.mw_score || 0) - Number(a.mw_score || 0)) || (b.score - a.score);
    const nativeMwBest = nativeAll.slice().sort(mwSort)[0];
    const fastMwBest = fastAll.slice().sort(mwSort)[0];
    const nativePwBest = nativeAll.slice().sort((a, b) => b.score - a.score)[0];
    const fastPwBest = fastAll.slice().sort((a, b) => b.score - a.score)[0];

    const leaderEl = document.getElementById('leader-line');
    if (leaderEl && fastMwBest && nativeMwBest) {
      const fFps = Number(fastMwBest.peak_fps || 0) > 0 ? ` · ${Number(fastMwBest.peak_fps).toFixed(1)} FPS` : '';
      const nFps = Number(nativeMwBest.peak_fps || 0) > 0 ? ` · ${Number(nativeMwBest.peak_fps).toFixed(1)} FPS` : '';
      leaderEl.innerHTML = `${esc(t('leader_fast'))}: <strong>${esc(fastMwBest.name)}</strong> (${Number(fastMwBest.mw_score || 0).toFixed(1)}/100 · ${esc(t('mw_grade_prefix'))} ${esc(fastMwBest.mw_grade || 'C')}${fFps}) · ${esc(t('leader_native'))}: <strong>${esc(nativeMwBest.name)}</strong> (${Number(nativeMwBest.mw_score || 0).toFixed(1)}/100 · ${esc(t('mw_grade_prefix'))} ${esc(nativeMwBest.mw_grade || 'C')}${nFps}).`;
    }

    const sparkFast = document.getElementById('spark-fast-lbl');
    if (sparkFast && fastPwBest) sparkFast.textContent = `${t('spark_fast')} (${fastPwBest.score.toFixed(1)}%)`;
    const sparkNat = document.getElementById('spark-native-lbl');
    if (sparkNat && nativePwBest) sparkNat.textContent = `${t('spark_native')} (${nativePwBest.score.toFixed(1)}%)`;

    const pcSub = document.getElementById('pc-sub');
    if (pcSub) {
      const syncUtc = DATA.meta.portwatch_synced_utc || DATA.meta.last_updated_utc;
      pcSub.textContent = `${t('pc_sub_prefix')} (${syncUtc}) ${t('pc_sub_suffix')}`;
    }
  }

  function renderTicker() {
    const mount = document.getElementById('ticker-scroll');
    if (!mount) return;
    mount.innerHTML = (DATA.changelog || []).map(c =>
      `<div class="ticker-item"><span class="ticker-dot"></span><div class="ticker-text"><span class="ticker-date">${esc(c.date)}</span>${esc(tr(c.text))}</div></div>`
    ).join('');
  }

  function renderPcCards() {
    const mount = document.getElementById('pc-grid');
    if (!mount) return;
    mount.innerHTML = (DATA.pc_refs || []).map(r => {
      const isPriv = String(r.milestone || '').toLowerCase().includes('private');
      return `<article class="mini-card">
        <div class="mini-top">
          <div class="mini-id">
            <div class="mini-av">${avatarHtml(r.initials, r.repo, isPriv)}</div>
            <div>
              <h3 class="mini-name">${esc(r.name)}</h3>
              <a class="mini-sub" href="${esc(r.url)}" target="_blank" rel="noopener noreferrer">${esc(r.repo)}</a>
            </div>
          </div>
          <div>
            <div class="mini-pct">${Number(r.score).toFixed(1)}%</div>
            <div class="mini-ms">${esc(tr(r.milestone))}</div>
          </div>
        </div>
        <div class="pill-row" style="margin:0">
          <span class="pill fast">${esc(r.gpu)}</span>
          <span class="pill verified">${esc(r.fps)}</span>
          <span class="pill">${esc(tr(r.status))}</span>
        </div>
        <p class="mini-desc">${esc(tr(r.summary))}</p>
      </article>`;
    }).join('');
  }

  function renderPs5Cards() {
    const mount = document.getElementById('ps5-grid');
    if (!mount) return;
    mount.innerHTML = (DATA.ps5_tools || []).map(item => {
      const isPriv = String(item.badge || '').toLowerCase().includes('private');
      const pctTxt = item.score != null ? `${Number(item.score).toFixed(1)}%` : t('tool_label');
      return `<article class="mini-card">
        <div class="mini-top">
          <div class="mini-id">
            <div class="mini-av">${avatarHtml(item.initials, item.repo, isPriv)}</div>
            <div>
              <h3 class="mini-name">${esc(item.name)}</h3>
              <a class="mini-sub" href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">${esc(item.repo)}</a>
            </div>
          </div>
          <div>
            <div class="mini-pct">${esc(pctTxt)}</div>
            <div class="mini-ms">${esc(tr(item.milestone))}</div>
          </div>
        </div>
        <div class="pill-row" style="margin:0">
          <span class="pill ps5">${esc(tr(item.badge))}</span>
          <span class="pill">${esc(tr(item.stack))}</span>
        </div>
        <p class="mini-desc">${esc(tr(item.summary))}</p>
      </article>`;
    }).join('');
  }

  // Curated Tested-on-Mac (M1-M6) filter + sort + top-8 collapsible preview
  let mtFamily = 'all';
  let mtRamTier = 'all';
  let mtTrack = 'all';
  let mtQuery = '';
  let mtSortKey = 'default';
  let mtSortDir = -1;
  let mtExpanded = false;
  const MT_PREVIEW_LIMIT = 8;

  const ramBuckets = """ + json.dumps(RAM_BUCKETS) + r""";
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
    return (DATA.mac_tests || []).filter(r => {
      const gb = Number(r.ram_gb || 0);
      return (mtFamily === 'all' || r.family === mtFamily) && matchesRamBucket(gb, mtRamTier);
    });
  }

  function renderMacTests() {
    const tbody = document.getElementById('mt-tbody');
    const moreWrap = document.getElementById('mt-more-wrap');
    const moreBtn = document.getElementById('mt-more-btn');
    if (!tbody) return;
    let rows = matchingMacTests();
    if (mtTrack !== 'all') rows = rows.filter(r => mtTrack === 'fast_track' ? (r.track === 'fast_track' || r.track === 'hybrid') : r.track === mtTrack);
    if (mtQuery) {
      rows = rows.filter(r => ((r.mac || '') + ' ' + (r.project || '') + ' ' + (r.profile || '') + ' ' + (r.fps_label || '') + ' ' + (r.notes || '') + ' ' + (r.status || '') + ' ' + (r.source_label || '')).toLowerCase().includes(mtQuery));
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
      return `
      <tr>
        <td class="hw-chip-name">${esc(r.mac)}</td>
        <td class="num-cell">${Number(r.ram_gb)} GB</td>
        <td class="mt-proj">${esc(r.project)}</td>
        <td>${stackPill}</td>
        <td class="mt-fps"><div>${esc(tr(r.fps_label))}</div><div class="mt-prof">${esc(r.profile)}</div></td>
        <td>${statusPill}</td>
        <td class="mt-notes"><div class="mt-note-txt" role="button" tabindex="0" aria-expanded="false" title="${esc(t('mt_note_toggle'))}">${esc(tr(r.notes))}</div><button type="button" class="mt-note-btn" aria-expanded="false" data-more="${esc(moreNoteLbl)}" data-less="${esc(lessNoteLbl)}">${esc(moreNoteLbl)}</button></td>
        <td><a class="mt-src" href="${esc(r.source_url)}" target="_blank" rel="noopener noreferrer">${esc(r.source_label)} ↗</a></td>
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
      renderMacTests();
    });
  }

  const mtMoreBtnEl = document.getElementById('mt-more-btn');
  if (mtMoreBtnEl) {
    mtMoreBtnEl.addEventListener('click', () => {
      mtExpanded = !mtExpanded;
      renderMacTests();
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

  function updateMacChecker(pushUrl) {
    if (!mcVerdictEl) return;
    const chip = mtFamily;
    const ram = mtRamTier;
    if (mcRamEl && mcRamEl.value !== ram) mcRamEl.value = ram;
    syncCheckerButtons();

    const matchTests = matchingMacTests().sort(compareRuns);
    if (mcJumpEl) {
      const cnt = matchTests.length;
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
      const verified = matchTests.filter(r => r.status === 'Verified');
      const usable = verified.filter(r => !isRegression(r));
      const bestRun = usable[0];
      const eligible = new Set(DATA.eligible_projects);
      const byId = new Map(DATA.projects.map(p => [p.id, p]));
      const recs = [];
      for (const run of usable) {
        const project = byId.get(run.project_id);
        if (!project || !eligible.has(project.id) || recs.includes(project)) continue;
        recs.push(project);
        if (recs.length === 2) break;
      }
      const pref = PAGE_LANG === 'en' ? '' : '../';
      const link = (path, label, event) =>
        `<a class="mc-rec-link" href="${localHref(pref + path)}" data-umami-event="${event}">${esc(t(label))}</a>`;
      const links = [link('compare/', 'mc_hub_compare', 'mc-compare')];
      if (!bestRun) links.push(link('bench/', 'nav_bench', 'mc-bench'));
      if (ram === '16') links.push(link('16gb/', 'mc_hub_16gb', 'mc-guide-16gb'));
      if (ram === '16' || ['m1', 'm2', 'm3', 'm4', 'm5'].includes(chip)) {
        links.push(link('air-mod/', 'mc_hub_air_mod', 'mc-air-mod'));
      }
      const result = bestRun
        ? `<strong>${esc(t('mc_top_bench'))}</strong> · ${esc(bestRun.project)} · ${esc(bestRun.fps_label)} (${esc(bestRun.mac)} ${Number(bestRun.ram_gb)} GB · ${esc(bestRun.date)})`
        : `<strong>${esc(t(verified.length ? 'mc_regression_only' : 'mc_no_verified'))}</strong>`;
      const recLinks = recs.map(p => `<a class="mc-rec-link" href="#proj-${esc(p.id)}" data-umami-event="mc-rec-proj">${esc(p.name)} · ${Number(p.mw_score != null ? p.mw_score : p.score).toFixed(1)} (${esc(p.mw_grade || '')})</a>`).join('');
      const recBar = recs.length ? `<div class="mc-rec-row"><span class="mc-rec-lbl">${esc(t('mc_rec_label'))}</span>${recLinks}</div>` : '';
      const warning = ram === '16' ? `<strong class="mc-warning">${esc(t('mc_air_warning'))}</strong>` : '';
      mcVerdictEl.innerHTML = `<div>${result}</div>${warning}<div>${esc(bits.join(' '))}</div>${recBar}<div class="mc-rec-row">${links.join('')}</div>`;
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
      renderMacTests();
    });
  });

  document.querySelectorAll('[data-mc-ram]').forEach(btn => {
    btn.addEventListener('click', () => {
      mtRamTier = btn.dataset.mcRam;
      updateMacChecker(true);
      renderMacTests();
      if (mtRamTier !== 'all') mwTrack('mac-checker-ram', { ram: mtRamTier });
    });
  });

  if (mcRamEl) {
    mcRamEl.addEventListener('change', () => {
      mtRamTier = mcRamEl.value;
      updateMacChecker(true);
      renderMacTests();
      if (mtRamTier !== 'all') mwTrack('mac-checker-ram', { ram: mtRamTier });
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
      document.querySelectorAll('[data-mt-family]').forEach(b => b.classList.toggle('active', b.dataset.mtFamily === mtFamily));
      changed = true;
    }
    if (['16', '24', '32', '48'].includes(qRam)) {
      mtRamTier = qRam;
      changed = true;
    }
    if (changed) {
      mtExpanded = true;
      updateMacChecker(false);
      renderMacTests();
    }
  }
  document.querySelectorAll('[data-mt-track]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-mt-track]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      mtTrack = btn.dataset.mtTrack;
      renderMacTests();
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
      renderMacTests();
    };
    th.addEventListener('click', trigger);
    th.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); trigger(); } });
  });

  // Hardware table filter + sort
  let hwGroup = 'all';
  let hwSortKey = 'default';
  let hwSortDir = -1;

  function renderHardware(immediateBars) {
    const tbody = document.getElementById('hw-tbody');
    if (!tbody) return;
    let rows = DATA.hardware.slice();
    if (hwGroup !== 'all') rows = rows.filter(r => r.group === hwGroup);
    if (hwSortKey !== 'default') {
      rows.sort((a, b) => (a[hwSortKey] - b[hwSortKey]) * hwSortDir);
    }
    const maxTflops = 33.2;
    const maxBw = 1200;
    tbody.innerHTML = rows.map(r => {
      const tfPct = Math.min(100, (r.tflops / maxTflops) * 100);
      const bwPct = Math.min(100, (r.bw / maxBw) * 100);
      return `
      <tr class="${r.group === 'console' ? 'console-row' : ''}">
        <td class="hw-chip-name">${esc(r.name)}</td>
        <td>${esc(r.cpu)} / ${esc(r.gpu)}</td>
        <td class="num-cell">${r.tflops.toFixed(1)} TF<div class="inline-bar"><div class="inline-bar-fill" style="width:${immediateBars ? tfPct.toFixed(1) + '%' : '0%'}" data-width="${tfPct.toFixed(1)}%"></div></div></td>
        <td>${esc(r.ram_note)}</td>
        <td class="num-cell">${r.bw} GB/s<div class="inline-bar"><div class="inline-bar-fill" style="width:${immediateBars ? bwPct.toFixed(1) + '%' : '0%'}" data-width="${bwPct.toFixed(1)}%"></div></div></td>
        <td>${esc(trHwCell(r.hw_rt))} / ${esc(trHwCell(r.mesh))}</td>
        <td class="num-cell">${esc(r.simd)}</td>
        <td>${esc(tr(r.verdict))}</td>
      </tr>`;
    }).join('');
    observeBars(tbody, immediateBars);
  }

  document.querySelectorAll('[data-hw-filter]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-hw-filter]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      hwGroup = btn.dataset.hwFilter;
      renderHardware(true);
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
      renderHardware(true);
    };
    th.addEventListener('click', trigger);
    th.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); trigger(); } });
  });

  // Cursor-following white popover card & leader-pill suppression on overall progress bar pins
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
      if (pid) {
        const proj = (DATA.projects || []).find(item => item.id === pid);
        if (proj && proj.archived && activeVis !== 'all' && activeVis !== 'archived') {
          setVisFilter('all');
        }
      }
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
  document.querySelectorAll('.bar-mode-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const mode = btn.dataset.barMode || 'full';
      if (barViewsWrap) barViewsWrap.setAttribute('data-active-view', mode);
      document.querySelectorAll('.bar-mode-btn').forEach(b => b.classList.toggle('is-active', b === btn));
      hidePopoverNow();
    });
  });

  function resolvePinCopy(pin) {
    const kind = pin.dataset.pinKind;
    if (kind === 'pc') {
      const pcTop = (DATA.pc_refs || []).slice().sort((a, b) => b.score - a.score)[0];
      if (pcTop) {
        return {
          title: `PC #1: ${pcTop.name} · ${Number(pcTop.score).toFixed(1)}%`,
          sub: `${t('pop_pc_ceiling')} · ${pcTop.name} · ${pcTop.fps} ${pcTop.gpu}`,
        };
      }
    }
    const pid = pin.dataset.pinId;
    if (pid) {
      const p = (DATA.projects || []).find(item => item.id === pid);
      if (p) {
        const mwSc = Number(p.mw_score != null ? p.mw_score : p.score);
        const mwGr = p.mw_grade ? ` · ${t('mw_grade_prefix')} ${p.mw_grade}` : '';
        const fpsNote = Number(p.peak_fps || 0) > 0 ? `${Number(p.peak_fps).toFixed(1)} FPS` : '';
        const trackLbl = p.is_private ? t('pop_private') : (p.track === 'native' ? t('pop_native') : t('pop_fast'));
        const parts = [trackLbl];
        if (fpsNote) parts.push(fpsNote);
        parts.push(`PortWatch ${Number(p.score).toFixed(1)}%`);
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
    let items = [];
    try { items = JSON.parse(pin.dataset.clusterItems || '[]'); } catch (_) { items = []; }
    if (!items.length) return;
    const rowsHtml = items.map(it => {
      const dotCls = it.ver === 'Verified' ? 'is-ver' : 'is-self';
      const grTxt = it.grade ? ` · ${esc(it.grade)}` : '';
      return `<a class="pop-cluster-row" href="#proj-${esc(it.id)}" data-pid="${esc(it.id)}"><span class="pop-cluster-name"><span class="pop-cluster-dot ${dotCls}"></span><span>${esc(it.name)}</span></span><span class="pop-cluster-score">${Number(it.score).toFixed(1)}${grTxt}</span></a>`;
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
      const proj = (DATA.projects || []).find(item => item.id === pid);
      if (proj && proj.archived && activeVis !== 'all' && activeVis !== 'archived') {
        setVisFilter('all');
      }
    });
    const isTouchOnly = () => Boolean(window.matchMedia && window.matchMedia('(hover: none)').matches);
    const showPop = (e) => {
      const wrap = pin.closest('.bar-pins'); if (wrap) wrap.classList.add('has-hover');
      if (isCluster) {
        openClusterPopover(pin);
        return;
      }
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
      if (isCluster) {
        scheduleHidePopover(180);
        return;
      }
      hidePopoverNow();
    };
    pin.addEventListener('mouseenter', (e) => { if (!isTouchOnly()) showPop(e); });
    pin.addEventListener('mousemove', (e) => { if (!isTouchOnly() && !isCluster) placePopover(e, pin); });
    pin.addEventListener('mouseleave', hidePop);
    pin.addEventListener('focus', () => { if (!isTouchOnly()) showPop(null); });
    pin.addEventListener('blur', () => { if (!isCluster) hidePopoverNow(); });
  });

  // Language switcher menu (pre-rendered real <a> links for 5 static localized routes;
  // zero client-side auto-redirect so Googlebot/Bingbot index every hreflang cleanly).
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


def avatar_img_html(initials, owner, use_github_avatar=True):
    """Render monogram fallback, custom vector emblem (when disabled), or GitHub avatar img."""
    if use_github_avatar is False and initials == "NV":
        return NV_METAL_EMBLEM_SVG
    img = (
        f'<img class="av-img" src="https://github.com/{html.escape(owner)}.png?size=96" '
        f'width="48" height="48" decoding="async" alt="" role="presentation" loading="lazy" onerror="this.remove()">'
        if owner else ""
    )
    return f'<span class="av-txt">{html.escape(initials)}</span>{img}'


LOCK_BADGE_SVG = (
    '<span class="pin-lock" title="Private / Unlisted">'
    '<svg width="9" height="9" viewBox="0 0 12 12" fill="none" aria-hidden="true">'
    '<rect x="2.2" y="5.2" width="7.6" height="5.3" rx="1.2" stroke="currentColor" stroke-width="1.3"/>'
    '<path d="M3.8 5.2V3.8a2.2 2.2 0 1 1 4.4 0v1.4" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/>'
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


def slice_i18n_for_lang(i18n_payload, lang):
    """Slim embedded window.METALWATCH_DATA.i18n to only the active route's language."""
    ui_all = i18n_payload.get("ui") or {}
    merged_ui = dict(ui_all.get("en") or {})
    if lang != "en":
        for k, v in (ui_all.get(lang) or {}).items():
            if isinstance(v, str) and v.strip():
                merged_ui[k] = v
    return {"ui": {lang: merged_ui}, "content": {}}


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


def _enrich_project_for_ui(p, mac_tests, as_of_day, t_py, tr_py=None):
    mw = compute_mw_score_v2(p, mac_tests, as_of_day=as_of_day)
    is_ver = p.get("verification") == "Verified"
    base_fps = float(mw.get("fps_base") or 0.0)
    high_fps = float(mw.get("fps_high") or 0.0)
    base_lbl = f"{base_fps:.1f} FPS" if (is_ver and base_fps > 0.0) else (t_py("spec_untested") if is_ver else t_py("spec_unverified"))
    high_lbl = f"{high_fps:.1f} FPS" if (is_ver and high_fps > 0.0) else t_py("spec_unverified")
    peak_fps = max(base_fps, high_fps) if is_ver else 0.0
    _tr = tr_py or (lambda s: s)
    return {
        "mw": mw,
        "base_fps_label": base_lbl,
        "high_fps_label": high_lbl,
        "peak_fps": round(peak_fps, 1),
        "ram_floor": project_ram_floor(p),
        "climb_tips": compute_mw_climb_tips(p, mw, t_py),
        "works_compact": compact_works_highlights(p.get("works") or [], _tr, limit=3, max_chars=170),
        "active_blockers": top_active_blockers(p, limit=5),
    }


def render_cards_html(projects, track, t_py, tr_py, ver_key_py, asset_prefix="", mac_tests=None, as_of_day=None):
    enriched = {p["id"]: _enrich_project_for_ui(p, mac_tests or [], as_of_day, t_py, tr_py=tr_py) for p in projects}
    active_items = sorted(
        (p for p in projects if p["track"] == track and not p.get("archived")),
        key=lambda x: (-enriched[x["id"]]["mw"]["score"], -float(x["score"]), x["id"]),
    )
    archived_items = sorted(
        (p for p in projects if p["track"] == track and p.get("archived")),
        key=lambda x: (-enriched[x["id"]]["mw"]["score"], -float(x["score"]), x["id"]),
    )
    items = active_items + archived_items
    if not items:
        return f'<div class="race-card"><p class="rc-summary" style="margin:0">{html.escape(t_py("no_projects"))}</p></div>'

    preview_cap = 5 if track == "fast_track" else 3
    out = []
    for idx, p in enumerate(items):
        score = float(p["score"])
        ui_info = enriched[p["id"]]
        mw = ui_info["mw"]
        bd = mw["breakdown"]
        is_arch = bool(p.get("archived"))
        is_unver = p.get("verification") != "Verified"
        extra_cls = " is-extra-hidden" if (is_arch or idx >= preview_cap) else ""
        arch_cls = " is-archived" if is_arch else ""
        card_cls = f"race-card{arch_cls}{extra_cls}"

        ver_cls = "verified" if p.get("verification") == "Verified" else "warn"
        vk = ver_key_py(p.get("verification"))
        ver_label = t_py(vk) if vk else str(p.get("verification", ""))

        if is_arch:
            stack_pill = f'<span class="pill archived">{html.escape(t_py("pill_archived"))}</span>'
        elif p.get("pill_override") == "pill_arm64":
            stack_pill = f'<span class="pill arm64">{html.escape(t_py("stack_pure_arm64"))}</span>'
        elif p.get("pill_override") == "pill_hybrid":
            stack_pill = f'<span class="pill hybrid">{html.escape(t_py("stack_hybrid_metal"))}</span>'
        elif p["track"] == "native":
            stack_pill = f'<span class="pill native">{html.escape(t_py("stack_native_metal"))}</span>'
        else:
            stack_pill = f'<span class="pill fast">{html.escape(t_py("stack_d3dmetal"))}</span>'

        hub = PORT_HUB_BY_PID.get(p["id"])
        hub_btn = (
            f'<a class="rc-btn" href="{asset_prefix}ports/{hub}/">{html.escape(t_py("btn_deep_hub"))}</a>'
            if hub else ""
        )
        mirror_btn = (
            f'<a class="rc-btn" href="{html.escape(p["mirror_url"])}" target="_blank" rel="noopener noreferrer">{html.escape(t_py("pill_mirror"))}</a>'
            if p.get("mirror_url") else ""
        )
        p_url_low = str(p.get("url") or "").lower()
        ext_label = (
            t_py("btn_thread")
            if p.get("is_private")
            else (
                repo_host_label(p.get("url"))
                if ("codeberg.org" in p_url_low or "git.gtahub.st" in p_url_low)
                else t_py("btn_github")
            )
        )
        use_gh_av = p.get("use_github_avatar", True) is not False
        owner = github_owner(p.get("repo"), p.get("is_private"), use_gh_av)

        sc = p.get("scoring") or {}
        if sc.get("playable"):
            pw_bd = score_breakdown(p)
            fps_v = float(sc.get("fps_avg") or 0)
            is_sr_cap = (not is_arch) and str(p.get("verification") or "") == "Self-reported"
            perf_part = "0.0 FPS (unverified)" if is_sr_cap else f"{pw_bd['perf']:.2f} Perf ({fps_v:g}/30 FPS)"
            parity_txt = (
                f"PortWatch Parity: {pw_bd['total']:.1f}% (50.0 Base + {pw_bd['story']:.2f} Story + "
                f"{pw_bd['rendering']:.2f} Render + {perf_part} + {pw_bd['stability']:.2f} Stability)"
            )
        else:
            parity_txt = f"PortWatch Parity: {score:.1f}% ({tr_py(p['milestone'])})"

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
                f'<div class="rc-mw-bar-track"><div class="rc-mw-bar-fill" style="width:{p_pct:.0f}%"></div></div>'
                f'</div>'
            )
        pen_val = float(bd.get("penalty") or 0.0)
        if pen_val < 0.0:
            pen_pct = _clamp((abs(pen_val) / 4.0) * 100.0, 0.0, 100.0)
            mw_bars.append(
                f'<div class="rc-mw-pill is-pen">'
                f'<div class="rc-mw-pill-top"><span>{html.escape(t_py("mw_penalty_lbl"))}</span><strong>{pen_val:.1f}</strong></div>'
                f'<div class="rc-mw-bar-track"><div class="rc-mw-bar-fill is-pen" style="width:{pen_pct:.0f}%"></div></div>'
                f'</div>'
            )
        block_a_html = (
            f'<div class="rc-drawer-sec">'
            f'<div class="rc-drawer-head">{html.escape(t_py("drawer_breakdown_head"))}</div>'
            f'<div class="rc-mw-grid">{"".join(mw_bars)}</div>'
            f'<div class="rc-parity-foot">{html.escape(parity_txt)}</div>'
            f'</div>'
        )

        headroom = round(max(0.0, 100.0 - float(mw["score"])), 1)
        climb_tips = ui_info["climb_tips"]
        if climb_tips:
            climb_li = "".join(f'<li><span>{html.escape(tip)}</span></li>' for tip in climb_tips)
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
                f"<li>{html.escape(w)}</li>" for w in works_compact
            ) + "</ul>"
        else:
            works_ul_html = f'<p class="rc-summary" style="margin:0;font-size:0.8rem">{html.escape(tr_py(p["milestone"]))}</p>'

        act_blockers = ui_info["active_blockers"]
        if act_blockers:
            b_items = []
            for blk in act_blockers:
                sev_raw = str(blk.get("severity") or "")
                is_maj = sev_raw in ("major_regression", "disqualifying")
                sev_badge = (
                    f'<span class="rc-blocker-sev">{html.escape(sev_raw.replace("_", " "))}</span>'
                    if is_maj else ""
                )
                src_url = blk.get("source_url") or ""
                src_lbl = blk.get("source_label") or ""
                link_html = (
                    f'<a class="rc-blocker-link" href="{html.escape(src_url)}" target="_blank" rel="noopener noreferrer">{html.escape(src_lbl)} ↗</a>'
                    if (src_url and src_lbl) else ""
                )
                li_cls = "rc-blocker-item sev-major" if is_maj else "rc-blocker-item"
                b_items.append(f'<li class="{li_cls}">{sev_badge}{html.escape(blk["summary"])}{link_html}</li>')
            blockers_ul_html = f'<ul class="rc-blocker-list">{"".join(b_items)}</ul>'
        elif p.get("blocking"):
            b_fallback = compact_works_highlights(p.get("blocking") or [], tr_py, limit=3, max_chars=170)
            blockers_ul_html = '<ul class="wb-list blocking">' + "".join(
                f"<li>{html.escape(b)}</li>" for b in b_fallback
            ) + "</ul>"
        else:
            blockers_ul_html = f'<p class="rc-summary" style="margin:0;font-size:0.8rem">{html.escape(t_py("drawer_no_blockers"))}</p>'

        hist_href = f"{asset_prefix}ports/{hub}/" if hub else p["url"]
        hist_attrs = "" if hub else ' target="_blank" rel="noopener noreferrer"'
        peak_fps = float(ui_info["peak_fps"])
        fps_pct = _clamp((peak_fps / 60.0) * 100.0, 0.0, 100.0)
        fps_fill_cls = "fps60-fill is-unver" if is_unver else "fps60-fill"
        fps_lbl_txt = t_py("spec_unverified") if is_unver else f"{peak_fps:.0f}/60"
        act_key = mw["activity_key"]
        act_cls = _act_badge_cls(act_key)
        grade_tone = _mw_grade_tone(mw["grade"])
        details_lbl = t_py("card_tech_details").replace("{score}", f"{score:.1f}")
        short_txt = tr_py(p.get("summary_short") or p["summary"])
        stats_txt = p.get("stats_line") or p["repo"]
        rev_date = p.get("reviewed_date") or "2026-12-21"

        out.append(
            f'<article class="{card_cls}" id="proj-{html.escape(p["id"])}">'
            f'<div class="rc-v2-top">'
            f'<div class="rc-v2-left">'
            f'<div class="rc-rank">{idx + 1}</div>'
            f'<div class="rc-avatar" style="--accent:{html.escape(p["accent"])}">{avatar_img_html(p["initials"], owner, use_gh_av)}</div>'
            f'<div style="min-width:0"><h3 class="rc-name">{html.escape(p["name"])}</h3>'
            f'<a class="rc-repo" href="{html.escape(p["url"])}" target="_blank" rel="noopener noreferrer">{html.escape(p["repo"])}</a></div>'
            f'</div>'
            f'<div class="rc-v2-right">'
            f'<div class="mw-score-badge" title="MW-Score v2.0 (0-100)">'
            f'<span class="mw-score-num rc-mw-score">{mw["score"]:.1f}</span>'
            f'<span class="mw-grade-pill {grade_tone}">{html.escape(t_py("mw_grade_prefix"))} {html.escape(mw["grade"])}</span>'
            f'</div>'
            f'<span class="act-badge {act_cls}"><i></i>{html.escape(t_py(act_key))}</span>'
            f'</div></div>'
            f'<div class="rc-v2-meta">'
            f'<div class="pill-row"><span class="pill {ver_cls}">{html.escape(ver_label)}</span>{stack_pill}</div>'
            f'<div class="rc-spec-strip">'
            f'<span class="rc-spec-item">{html.escape(t_py("spec_base_16g"))}: <strong>{html.escape(ui_info["base_fps_label"])}</strong></span>'
            f'<span class="rc-spec-item">{html.escape(t_py("spec_pro_max"))}: <strong>{html.escape(ui_info["high_fps_label"])}</strong></span>'
            f'<span class="rc-spec-item">{html.escape(t_py("spec_min_ram"))}: <strong>{html.escape(ui_info["ram_floor"])}</strong></span>'
            f'</div>'
            f'<div class="fps60-wrap" title="Verified native FPS on 0 to 60 scale (30 FPS tick at midpoint)">'
            f'<div class="fps60-track"><div class="{fps_fill_cls}" style="width:{fps_pct:.1f}%"></div><span class="fps60-tick30" aria-hidden="true"></span></div>'
            f'<span class="fps60-lbl">{html.escape(fps_lbl_txt)}</span>'
            f'</div></div>'
            f'<p class="rc-short">{html.escape(short_txt)}</p>'
            f'<div class="rc-v2-actions">'
            f'{hub_btn}{mirror_btn}'
            f'<a class="rc-btn" href="{html.escape(p["url"])}" target="_blank" rel="noopener noreferrer" data-umami-event="project-outbound" data-umami-event-project="{html.escape(p["id"])}">{html.escape(ext_label)}</a>'
            f'<button class="rc-btn rc-badge-btn" type="button" data-badge-id="{html.escape(p["id"])}" data-umami-event="badge-copy" data-umami-event-project="{html.escape(p["id"])}">{html.escape(t_py("btn_badge"))}</button>'
            f'</div>'
            f'<details class="rc-tech-details" name="port-card">'
            f'<summary class="rc-tech-summary"><span>{html.escape(details_lbl)}</span><span class="rc-tech-chev" aria-hidden="true">+</span></summary>'
            f'<div class="rc-tech-body">'
            f'{block_a_html}{block_b_html}'
            f'<div class="rc-status-grid">'
            f'<div class="rc-drawer-sec"><div class="rc-drawer-head">{html.escape(t_py("drawer_highlights_head"))}</div>{works_ul_html}</div>'
            f'<div class="rc-drawer-sec"><div class="rc-drawer-head">{html.escape(t_py("drawer_blockers_head"))}</div>{blockers_ul_html}</div>'
            f'</div>'
            f'<div class="rc-drawer-foot">'
            f'<span>{html.escape(stats_txt)} · {html.escape(t_py("reviewed"))} {html.escape(rev_date)}</span>'
            f'<a class="rc-btn" href="{html.escape(hist_href)}"{hist_attrs}>{html.escape(t_py("drawer_full_history"))}</a>'
            f'</div></div></details></article>'
        )
    return "".join(out)


def render_mac_tests_html(mac_tests, t_py, tr_py, preview_limit=8):
    if not mac_tests:
        return f'<tr><td colspan="8" style="text-align:center;padding:22px;color:var(--text-3)">{html.escape(t_py("mt_empty"))}</td></tr>', False, ""
    ordered = sort_mac_tests_default(mac_tests)
    more_lbl = t_py("mt_show_note")
    less_lbl = t_py("mt_hide_note")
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
        rows.append(
            f'<tr>'
            f'<td class="hw-chip-name">{html.escape(r["mac"])}</td>'
            f'<td class="num-cell">{int(r["ram_gb"])} GB</td>'
            f'<td class="mt-proj">{html.escape(r["project"])}</td>'
            f'<td>{stack_pill}</td>'
            f'<td class="mt-fps"><div>{html.escape(tr_py(r["fps_label"]))}</div><div class="mt-prof">{html.escape(r["profile"])}</div></td>'
            f'<td>{status_pill}</td>'
            f'<td class="mt-notes"><div class="mt-note-txt" role="button" tabindex="0" aria-expanded="false" title="{html.escape(t_py("mt_note_toggle"))}">{html.escape(tr_py(r["notes"]))}</div>'
            f'<button type="button" class="mt-note-btn" aria-expanded="false" data-more="{html.escape(more_lbl)}" data-less="{html.escape(less_lbl)}">{html.escape(more_lbl)}</button></td>'
            f'<td><a class="mt-src" href="{html.escape(r["source_url"])}" target="_blank" rel="noopener noreferrer">{html.escape(r["source_label"])} ↗</a></td>'
            f'</tr>'
        )
    needs_more = len(ordered) > preview_limit
    btn_txt = t_py("mt_show_all").replace("{n}", str(len(ordered))).replace("{k}", str(preview_limit)) if needs_more else ""
    return "".join(rows), needs_more, btn_txt


def render_hardware_html(hardware, tr_py, tr_hw_py):
    max_tflops = 33.2
    max_bw = 1200.0
    rows = []
    for r in hardware:
        tf_pct = min(100.0, (float(r["tflops"]) / max_tflops) * 100.0)
        bw_pct = min(100.0, (float(r["bw"]) / max_bw) * 100.0)
        row_cls = ' class="console-row"' if r.get("group") == "console" else ""
        rows.append(
            f'<tr{row_cls}>'
            f'<td class="hw-chip-name">{html.escape(r["name"])}</td>'
            f'<td>{html.escape(r["cpu"])} / {html.escape(r["gpu"])}</td>'
            f'<td class="num-cell">{float(r["tflops"]):.1f} TF<div class="inline-bar"><div class="inline-bar-fill" style="width:{tf_pct:.1f}%" data-width="{tf_pct:.1f}%"></div></div></td>'
            f'<td>{html.escape(r["ram_note"])}</td>'
            f'<td class="num-cell">{r["bw"]} GB/s<div class="inline-bar"><div class="inline-bar-fill" style="width:{bw_pct:.1f}%" data-width="{bw_pct:.1f}%"></div></div></td>'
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
        f'<div class="micro-kicker" data-i18n="faq_kicker">{html.escape(t_py("faq_kicker"))}</div>'
        f'<h2 class="sec-title" data-i18n="faq_title">{html.escape(t_py("faq_title"))}</h2>'
        f'<p class="sec-sub" data-i18n="faq_sub">{html.escape(t_py("faq_sub"))}</p>'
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
        "alternateName": ["MetalWatch-VI", "MetalWatchVI", "MetalWatch"],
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
    ranked = sorted(projects, key=lambda x: -float(x["score"]))
    item_list_elements = []
    for pos, p in enumerate(ranked, start=1):
        track_lbl = t_py(p["pill_override"]) if p.get("pill_override") else (t_py("pill_native") if p["track"] == "native" else t_py("pill_fast"))
        item_list_elements.append(
            {
                "@type": "ListItem",
                "position": pos,
                "name": p["name"],
                "url": f"{canonical_url}#proj-{p['id']}",
                "description": f"{float(p['score']):.1f}% · {track_lbl} · {tr_py(p['milestone'])} ({p['repo']})",
            }
        )
    faq_entities = [
        {
            "@type": "Question",
            "name": t_py(f"faq_q{i}"),
            "acceptedAnswer": {"@type": "Answer", "text": t_py(f"faq_a{i}")},
        }
        for i in range(1, 8)
    ]
    date_pub = meta.get("date_published_utc") or meta.get("dump_released_utc") or meta["last_updated_utc"]
    graph = {
        "@context": "https://schema.org",
        "@graph": [
            _website_entity(site_root, desc=page_desc, include_langs=True),
            {
                "@type": "WebPage",
                "@id": f"{canonical_url}#webpage",
                "url": canonical_url,
                "name": page_title,
                "description": page_desc,
                "inLanguage": lang,
                "isPartOf": {"@id": f"{site_root}/#website"},
                "primaryImageOfPage": primary_img,
                "image": primary_img,
                "thumbnailUrl": f"{site_root}/assets/miami-night.jpg",
                "datePublished": date_pub,
                "dateModified": meta["last_updated_utc"],
                "isAccessibleForFree": True,
                "about": [
                    {"@type": "Thing", "name": "Apple Silicon (M1, M2, M3, M4, M5, M6)"},
                    {"@type": "Thing", "name": "Apple Metal graphics API"},
                    {"@type": "Thing", "name": "macOS CrossOver Wine and D3DMetal"},
                    {"@type": "Thing", "name": "Xbox Series X|S 1.0.2.1 compatibility layers"},
                    {"@type": "Thing", "name": "PlayStation 5 PPSA38500 compatibility layers"},
                ],
            },
            {
                "@type": "ItemList",
                "@id": f"{canonical_url}#projects",
                "name": f"MetalWatch VI: {t_py('fast_title')} & {t_py('native_title')}",
                "numberOfItems": len(item_list_elements),
                "itemListElement": item_list_elements,
            },
            {
                "@type": "Dataset",
                "@id": f"{canonical_url}#mac-tests-dataset",
                "name": f"MetalWatch VI - {t_py('mt_title')}",
                "description": t_py("mt_sub"),
                "url": f"{canonical_url}#mac-tests",
                "image": f"{site_root}/assets/miami-night.jpg",
                "inLanguage": lang,
                "datePublished": date_pub,
                "dateModified": meta["last_updated_utc"],
                "isAccessibleForFree": True,
                "keywords": [
                    "Apple Silicon",
                    "macOS",
                    "Native Metal",
                    "D3DMetal",
                    "CrossOver Wine",
                    "ARM64 AOT",
                    "Rosetta 2",
                    "M1 Max",
                    "M3 Pro",
                    "M4 Max",
                    "M5 Pro",
                    "Unified Memory",
                    "Native FPS",
                ],
                "variableMeasured": [
                    "Apple Silicon Chip",
                    "Unified Memory (GB)",
                    "macOS Version",
                    "Graphics & Translation Stack",
                    "Console Profile",
                    "Native FPS / Frame Time",
                    "Verification Status",
                ],
                "creator": org_entity,
            },
            {
                "@type": "FAQPage",
                "@id": f"{canonical_url}#faq-schema",
                "inLanguage": lang,
                "mainEntity": faq_entities,
            },
        ],
    }
    return json.dumps(graph, ensure_ascii=False).replace("</", "<\\/")


def build_analytics_tag(meta):
    wid = str((meta or {}).get("umami_website_id") or "").strip()
    if not wid:
        return ""
    src = str((meta or {}).get("umami_script_url") or "https://cloud.umami.is/script.js").strip()
    domains = str((meta or {}).get("umami_domains") or "").strip()
    dom_attr = f' data-domains="{html.escape(domains)}"' if domains else ""
    return f'\n  <script defer src="{html.escape(src)}" data-website-id="{html.escape(wid)}"{dom_attr}></script>'


def localize_payload_data(projects, pc_refs, ps5_tools, changelog, hardware, mac_tests, lang, tr_py, as_of_day=None, t_py=None):
    """Pre-translate display-text fields for non-EN routes, enrich MW-Score v2 fields, and slim changelog."""
    slim_changelog = [
        {"date": c.get("date", ""), "text": tr_py(c.get("text", ""))}
        for c in (changelog or [])[:12]
    ]
    # Mark regressions before translating the fields used for detection, preserving exact mac_tests order.
    mac_tests = [dict(m, is_regression=True) if is_regression(m) else m for m in mac_tests]
    _t = t_py or (lambda k: k)
    loc_projects = copy.deepcopy(projects)
    for p in loc_projects:
        ui_info = _enrich_project_for_ui(p, mac_tests, as_of_day, _t, tr_py=tr_py)
        mw = ui_info["mw"]
        p["mw_score"] = mw["score"]
        p["mw_grade"] = mw["grade"]
        p["mw_breakdown"] = mw["breakdown"]
        p["activity_key"] = mw["activity_key"]
        p["activity_status"] = mw["activity_status"]
        p["base_fps_label"] = ui_info["base_fps_label"]
        p["high_fps_label"] = ui_info["high_fps_label"]
        p["peak_fps"] = ui_info["peak_fps"]
        p["ram_floor"] = ui_info["ram_floor"]
        p["climb_tips"] = ui_info["climb_tips"]
        p["works_compact"] = ui_info["works_compact"]
        p["active_blockers"] = ui_info["active_blockers"]
        if lang != "en":
            if "milestone" in p:
                p["milestone"] = tr_py(p["milestone"])
            if "summary" in p:
                p["summary"] = tr_py(p["summary"])
            if "summary_short" in p:
                p["summary_short"] = tr_py(p["summary_short"])
            if isinstance(p.get("works"), list):
                p["works"] = [tr_py(w) for w in p["works"]]
            if isinstance(p.get("blocking"), list):
                p["blocking"] = [tr_py(b) for b in p["blocking"]]
            if isinstance(p.get("submetrics"), dict):
                for sm_obj in p["submetrics"].values():
                    if isinstance(sm_obj, dict) and "label" in sm_obj:
                        sm_obj["label"] = tr_py(sm_obj["label"])

    if lang == "en":
        return loc_projects, pc_refs, ps5_tools, slim_changelog, hardware, mac_tests

    loc_pc_refs = copy.deepcopy(pc_refs)
    for r in loc_pc_refs:
        for k in ("milestone", "status", "summary"):
            if k in r:
                r[k] = tr_py(r[k])

    loc_ps5_tools = copy.deepcopy(ps5_tools)
    for item in loc_ps5_tools:
        for k in ("milestone", "badge", "stack", "summary"):
            if k in item:
                item[k] = tr_py(item[k])

    loc_hardware = copy.deepcopy(hardware)
    for h in loc_hardware:
        if "verdict" in h:
            h["verdict"] = tr_py(h["verdict"])

    loc_mac_tests = copy.deepcopy(mac_tests)
    for m in loc_mac_tests:
        for k in ("fps_label", "notes"):
            if k in m:
                m[k] = tr_py(m[k])

    return loc_projects, loc_pc_refs, loc_ps5_tools, slim_changelog, loc_hardware, loc_mac_tests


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

    seo_fmt = dict(
        total=len(projects),
        native_count=len(native_projs),
        fast_count=len(fast_projs),
        top_score=f"{overall['score']:.1f}",
        tests_count=len(mac_tests),
    )
    page_title = t_py("seo_title_tpl").format(**seo_fmt)
    page_desc = t_py("seo_desc_tpl").format(**seo_fmt)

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
    mw_by_pid = {p["id"]: compute_mw_score_v2(p, mac_tests, as_of_day=as_of_day) for p in projects}
    fast_mw_best = max(fast_bar_projs or fast_projs, key=lambda x: (mw_by_pid[x["id"]]["score"], float(x["score"])))
    native_mw_best = max(native_bar_projs or native_projs, key=lambda x: (mw_by_pid[x["id"]]["score"], float(x["score"])))
    fast_mw_res = mw_by_pid[fast_mw_best["id"]]
    native_mw_res = mw_by_pid[native_mw_best["id"]]

    def render_track_pins(track_projects, leader_id, include_pc=False, min_score=0.0, max_score=100.0, use_clusters=True):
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
            sub_parts.append(f"PortWatch {float(p['score']):.1f}%")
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
            mac_pins, _ = cluster_track_pins(raw_pins, leader_id, max_span=6.5)
            placed = separate_pin_positions(mac_pins, min_gap=3.6, min_x=2.0, max_x=96.0)
            for pin in placed:
                lo = max(2.0, pin["true_pct"] - 4.5)
                hi = min(96.0, pin["true_pct"] + 4.5)
                pin["display_pct"] = max(lo, min(hi, pin["display_pct"]))
        else:
            placed = separate_pin_positions(raw_pins, min_gap=3.0, min_x=2.0, max_x=97.0)

        p_html, d_html, paths = [], [], []
        for pin in placed:
            if pin["pin_kind"] == "cluster":
                items_payload = [
                    {
                        "id": it["pin_id"],
                        "name": it["name"],
                        "score": round(it["score"], 1),
                        "grade": it.get("grade", ""),
                        "ver": it["verification"],
                        "arch": it["archived"],
                    }
                    for it in pin["items"]
                ]
                items_attr = html.escape(json.dumps(items_payload, ensure_ascii=False))
                p_html.append(
                    f'<button type="button" class="bar-pin pin-cluster" '
                    f'data-pin-kind="cluster" data-cluster-items="{items_attr}" '
                    f'data-umami-event="cluster-open" '
                    f'style="left:{pin["display_pct"]:.2f}%;--pin-color:{html.escape(pin["accent"])}" '
                    f'aria-label="{pin["count"]} projects">'
                    f'<span class="pin-cluster-badge">+{pin["count"]}</span></button>'
                )
            else:
                lock_html = LOCK_BADGE_SVG if pin["is_private"] else ""
                cls = pin["cls"]
                if pin["display_pct"] > 60.0:
                    cls = f"{cls} pin-tip-right"
                p_html.append(
                    f'<a href="{html.escape(pin["href"])}" class="{cls}" '
                    f'data-pin-kind="{pin["pin_kind"]}" data-pin-id="{html.escape(pin["pin_id"])}" '
                    f'data-pop-title="{html.escape(pin["pop_title"])}" data-pop-sub="{html.escape(pin["sub"])}" '
                    f'style="left:{pin["display_pct"]:.2f}%;--pin-color:{html.escape(pin["accent"])}">'
                    f'<span class="pin-tip">{html.escape(pin["tip"])}</span>'
                    f'<span class="pin-av-wrap"><span class="pin-avatar">{avatar_img_html(pin["initials"], pin["owner"], pin["use_github_avatar"])}</span>{lock_html}</span></a>'
                )
            d_html.append(
                f'<span class="pin-dot" style="left:{pin["true_pct"]:.2f}%;--pin-color:{html.escape(pin["accent"])}"></span>'
            )
            x1 = pin["display_pct"] * 10.0
            x2 = pin["true_pct"] * 10.0
            paths.append(
                f'<path d="M {x1:.1f},0 C {x1:.1f},14.0 {x2:.1f},14.0 {x2:.1f},28.0" '
                f'fill="none" stroke="{html.escape(pin["accent"])}" stroke-opacity="0.74" '
                f'stroke-width="1.4" stroke-dasharray="3 3" vector-effect="non-scaling-stroke"/>'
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
        fast_bar_projs, fast_mw_best["id"], include_pc=False, min_score=50.0, max_score=100.0, use_clusters=False
    )
    nat_pins_zoom, nat_dots_zoom, nat_lines_zoom = render_track_pins(
        native_bar_projs, native_mw_best["id"], include_pc=False, min_score=50.0, max_score=100.0, use_clusters=False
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
        for c in (changelog[1:] if len(changelog) > 1 else [])
    )
    human_wins = latest_cl.get("human_wins") or []
    if human_wins:
        wins_cards_html = "".join(
            f'<div class="win-card">{html.escape(tr_py(w))}</div>'
            for w in human_wins
        )
    else:
        wins_cards_html = f'<div class="win-card">{html.escape(latest_title_txt)}</div>'

    native_cards_html = render_cards_html(projects, "native", t_py, tr_py, ver_key_py, asset_prefix, mac_tests=mac_tests, as_of_day=as_of_day)
    fast_cards_html = render_cards_html(projects, "fast_track", t_py, tr_py, ver_key_py, asset_prefix, mac_tests=mac_tests, as_of_day=as_of_day)
    mt_rows_html, mt_needs_more, mt_more_txt = render_mac_tests_html(mac_tests, t_py, tr_py, preview_limit=8)
    hw_rows_html = render_hardware_html(hardware, tr_py, tr_hw_py)
    faq_html = render_faq_html(t_py)

    # 4 Live Hardware Tier Mini-Cards for Hero Left Column
    def _best_tier_run(pred):
        cand = [
            r for r in (mac_tests or [])
            if (r.get("verification") or r.get("status")) == "Verified"
            and not is_regression(r)
            and pred(r)
        ]
        if not cand:
            return None
        return max(cand, key=lambda r: (_test_native_fps(r), str(r.get("tested_at") or r.get("date") or "")))

    def _fmt_run_fps(r):
        if not r:
            return "TBD"
        med = r.get("fps_median")
        avg = r.get("fps_avg")
        if med is not None and avg is not None:
            return f"{float(med):.1f} med / {float(avg):.1f} avg"
        if med is not None:
            return f"{float(med):.1f} med FPS"
        if avg is not None:
            return f"{float(avg):.1f} avg FPS"
        return f"{_test_native_fps(r):.1f} FPS"

    proj_by_id = {p["id"]: p for p in projects}
    t_promax = _best_tier_run(lambda r: (not _is_base_air_run(r)) and int(r.get("ram_gb") or 0) >= 24)
    t_base16 = _best_tier_run(lambda r: _is_base_air_run(r) and matches_ram_bucket(r.get("ram_gb"), "16"))
    t_m1m2 = _best_tier_run(lambda r: str(r.get("family") or "").lower() in ("m1", "m2") and not _is_base_air_run(r))
    t_arm64 = _best_tier_run(lambda r: r.get("project_id") == "baremetalvi")

    def _tier_card(lbl_key, run, fallback_pid, href):
        pid = (run.get("project_id") if run else None) or fallback_pid
        p_obj = proj_by_id.get(pid) or fast_mw_best
        p_mw = mw_by_pid.get(p_obj["id"]) or fast_mw_res
        mac_bit = f" · {run['mac']}" if run else ""
        return (
            f'<a class="hero-tier-card" href="{href}">'
            f'<div class="hero-tier-top"><span class="hero-tier-lbl" data-i18n="{lbl_key}">{html.escape(t_py(lbl_key))}</span>'
            f'<span class="hero-tier-grade">{p_mw["score"]:.1f} · {html.escape(p_mw["grade"])}</span></div>'
            f'<div class="hero-tier-fps">{html.escape(_fmt_run_fps(run))}</div>'
            f'<div class="hero-tier-port">{html.escape(p_obj["name"])}{html.escape(mac_bit)}</div>'
            f'</a>'
        )

    hero_tiers_html = "".join([
        _tier_card("tier_promax", t_promax, "winmac-sahib453", "#proj-winmac-sahib453"),
        _tier_card("tier_base16", t_base16, "winmac-sahib453", f"{asset_prefix}16gb/"),
        _tier_card("tier_m1m2", t_m1m2, "zverdvd-m1-max", f"{asset_prefix}m1/"),
        _tier_card("tier_arm64", t_arm64, "baremetalvi", "#proj-baremetalvi"),
    ])

    fresh_date_str = updated.strftime("%b %d")
    hero_fresh_txt = t_py("hero_freshness_pill").replace("{date}", fresh_date_str).replace("{n}", str(len(mac_tests)))
    runs_p = progress_pulse["runs"]
    delta_sign = "+" if runs_p["verified_delta"] >= 0 else ""
    pulse_tests_txt = t_py("hero_pulse_tests").replace("{n}", str(runs_p["verified_7d"]))
    pulse_delta_txt = t_py("hero_pulse_delta").replace("{delta}", f"{delta_sign}{runs_p['verified_delta']}")
    pulse_ports_txt = t_py("hero_pulse_ports").replace("{n}", str(progress_pulse["active_ports_updated_7d"]))
    pulse_alert_txt = t_py("hero_pulse_alert").replace("{n}", str(progress_pulse["active_alerts_count"]))

    launchers_list = (ecosystem or {}).get("launchers") or []
    lch_americas = next((l for l in launchers_list if l.get("id") == "americas-launcher-macos"), launchers_list[0] if launchers_list else None)
    lch_winmac = next((l for l in launchers_list if l.get("id") == "winmac-launcher-macos"), launchers_list[1] if len(launchers_list) > 1 else None)

    def _compact_lch_col(lch, desc_key, warn_key="", col_id=""):
        if not lch:
            return ""
        l_id = html.escape(str(lch.get("id") or ""))
        l_name = html.escape(str(lch.get("name") or ""))
        l_ver = html.escape(str(lch.get("version") or ""))
        l_stars = lch.get("stars")
        stars_span = f'<span class="lch-pill">★ {html.escape(str(l_stars))}</span>' if l_stars is not None else ""
        logo_rel = lch.get("logo")
        logo_img = (
            f'<img class="lch-col-logo" src="{asset_prefix}{html.escape(logo_rel)}" alt="{l_name} logo" width="48" height="48" loading="lazy" decoding="async">'
            if logo_rel else ""
        )
        warn_html = f'<div class="lch-col-warn" data-i18n="{warn_key}">{html.escape(t_py(warn_key))}</div>' if warn_key else ""
        id_attr = f' id="{html.escape(col_id)}"' if col_id else ""
        return (
            f'<div class="lch-col"{id_attr}>'
            f'<div class="lch-col-head">{logo_img}<div><h3 class="lch-col-title">{l_name}</h3>'
            f'<div class="lch-meta-row" style="margin-top:4px"><span class="lch-pill ver">{l_ver}</span>{stars_span}</div></div></div>'
            f'<p class="lch-col-desc" data-i18n="{desc_key}">{html.escape(t_py(desc_key))}</p>'
            f'{warn_html}'
            f'<div class="lch-col-foot">'
            f'<a class="lch-cta-primary" href="{html.escape(lch.get("releases_url") or "")}" target="_blank" rel="noopener noreferrer" data-i18n="launcher_btn_download" data-umami-event="launcher-download" data-umami-event-launcher="{l_id}">{html.escape(t_py("launcher_btn_download"))}</a>'
            f'<a class="rc-btn" href="{html.escape(lch.get("url") or "")}" target="_blank" rel="noopener noreferrer" data-i18n="launcher_btn_repo" data-umami-event="launcher-repo" data-umami-event-launcher="{l_id}">{html.escape(t_py("launcher_btn_repo"))}</a>'
            f'</div></div>'
        )

    launcher_section_html = (
        f'\n    <section class="launcher-box" id="mac-launcher">\n'
        f'      <div class="lch-kicker" data-i18n="launcher_kicker">{html.escape(t_py("launcher_kicker"))}</div>\n'
        f'      <h2 class="sec-title" style="margin-top:4px;font-size:1.3rem" data-i18n="launcher_unified_title">{html.escape(t_py("launcher_unified_title"))}</h2>\n'
        f'      <div class="launcher-grid-2">\n'
        f'        {_compact_lch_col(lch_americas, "launcher_americas_short")}\n'
        f'        {_compact_lch_col(lch_winmac, "launcher_winmac_short", warn_key="launcher_winmac_16g_note", col_id="launcher-winmac-launcher-macos")}\n'
        f'      </div>\n'
        f'      <div class="lch-reqs-bar">\n'
        f'        <div data-i18n="launcher_req_hw">{html.escape(t_py("launcher_req_hw"))}</div>\n'
        f'        <div data-i18n="launcher_req_os">{html.escape(t_py("launcher_req_os"))}</div>\n'
        f'        <div data-i18n="launcher_req_clean">{html.escape(t_py("launcher_req_clean"))}</div>\n'
        f'      </div>\n'
        f'    </section>\n'
    ) if launchers_list else ""

    pc_cards_html = "".join(
        f"""<article class="mini-card">
          <div class="mini-top">
            <div class="mini-id">
              <div class="mini-av">{avatar_img_html(r["initials"], github_owner(r.get("repo"), "private" in r.get("milestone", "").lower()))}</div>
              <div>
                <h3 class="mini-name">{html.escape(r["name"])}</h3>
                <a class="mini-sub" href="{html.escape(r["url"])}" target="_blank" rel="noopener noreferrer">{html.escape(r["repo"])}</a>
              </div>
            </div>
            <div>
              <div class="mini-pct">{r["score"]:.1f}%</div>
              <div class="mini-ms">{html.escape(tr_py(r["milestone"]))}</div>
            </div>
          </div>
          <div class="pill-row" style="margin:0">
            <span class="pill fast">{html.escape(r["gpu"])}</span>
            <span class="pill verified">{html.escape(r["fps"])}</span>
            <span class="pill">{html.escape(tr_py(r["status"]))}</span>
          </div>
          <p class="mini-desc">{html.escape(tr_py(r["summary"]))}</p>
        </article>"""
        for r in pc_refs
    )

    ps5_cards_html = "".join(
        f"""<article class="mini-card">
          <div class="mini-top">
            <div class="mini-id">
              <div class="mini-av">{avatar_img_html(item["initials"], github_owner(item.get("repo"), "private" in item.get("badge", "").lower()))}</div>
              <div>
                <h3 class="mini-name">{html.escape(item["name"])}</h3>
                <a class="mini-sub" href="{html.escape(item["url"])}" target="_blank" rel="noopener noreferrer">{html.escape(item["repo"])}</a>
              </div>
            </div>
            <div>
              <div class="mini-pct">{(f'{item["score"]:.1f}%' if item["score"] is not None else html.escape(t_py("tool_label")))}</div>
              <div class="mini-ms">{html.escape(tr_py(item["milestone"]))}</div>
            </div>
          </div>
          <div class="pill-row" style="margin:0">
            <span class="pill ps5">{html.escape(tr_py(item["badge"]))}</span>
            <span class="pill">{html.escape(tr_py(item["stack"]))}</span>
          </div>
          <p class="mini-desc">{html.escape(tr_py(item["summary"]))}</p>
        </article>"""
        for item in ps5_tools
    )

    nav_links = [
        (f"{asset_prefix}compare/", "nav_compare"),
        (f"{asset_prefix}16gb/", "nav_16gb"),
        (f"{asset_prefix}fixes/", "nav_fixes"),
        ("#mac-tests", "nav_mac_tests"),
        (f"{asset_prefix}bench/", "nav_bench"),
    ]
    nav_html = "".join(
        f'<a href="{href}" data-i18n="{key}">{html.escape(t_py(key))}</a>'
        for href, key in nav_links
    ) + f'<a href="{asset_prefix}playbook/" class="nav-pb">Playbook</a>'

    lang_menu_html = "".join(
        f'<a class="lang-opt {"active" if lc == lang else ""}" role="menuitem" '
        f'href="{html.escape(lang_relative_href(lang, lc))}" hreflang="{lc}" lang="{lc}" data-lang="{lc}" data-umami-event="lang-switch" data-umami-event-lang="{lc}">'
        f'<span>{html.escape(LANG_LABELS[lc])}</span><span class="lang-opt-code">{lc.upper()}</span></a>'
        for lc in SUPPORTED_LANGS
    )

    slim_i18n = slice_i18n_for_lang(i18n_payload, lang)
    loc_projects, loc_pc_refs, loc_ps5_tools, slim_changelog, loc_hardware, loc_mac_tests = localize_payload_data(
        projects, pc_refs, ps5_tools, changelog, hardware, mac_tests, lang, tr_py, as_of_day=as_of_day, t_py=t_py
    )
    active_16gb_alert_html = render_active_16gb_alert_html(asset_prefix, t_py=t_py)
    pc_ps5_fold_summary = (
        t_py("fold_pc_ps5_summary")
        .replace("{pc_name}", str(pc_top["name"]))
        .replace("{pc_score}", f"{float(pc_top['score']):.1f}")
    )
    show_all_ports_txt = t_py("ports_show_all").replace("{n}", str(len(projects)))
    mc_jump_init_txt = t_py("mc_jump_all").replace("{n}", str(len(mac_tests)))
    hero_alert_link = (
        f'<span class="hero-pulse-sep" aria-hidden="true">·</span>'
        f'<a class="hero-pulse-alert" href="#active-alert">{html.escape(pulse_alert_txt)}</a>'
        if progress_pulse["active_alerts_count"] > 0 else ""
    )
    payload = json.dumps(
        {
            "page_lang": lang,
            "meta": meta,
            "projects": loc_projects,
            "eligible_projects": [p["id"] for p in projects if eligible_project(p)],
            "port_hubs": PORT_HUB_BY_PID,
            "pc_refs": loc_pc_refs,
            "ps5_tools": loc_ps5_tools,
            "changelog": slim_changelog,
            "hardware": loc_hardware,
            "mac_tests": loc_mac_tests,
            "i18n": slim_i18n,
        },
        ensure_ascii=False,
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
  <link rel="preload" as="image" href="{asset_prefix}{hero_bg_file}" fetchpriority="high">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=JetBrains+Mono:wght@500;600;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="{asset_prefix}style.css?v={css_v}">
  <script type="application/ld+json">{jsonld_str}</script>{analytics_tag}
</head>
<body>
  <a class="skip-link" href="#fast-race">Skip to tracker</a>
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
        <div class="live-pill"><span class="live-dot"></span><time id="updated-rel" datetime="{html.escape(meta['last_updated_utc'])}" data-i18n="updated_recently">{html.escape(t_py("updated_recently"))}</time></div>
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
          <div class="hero-fresh-pill"><span class="live-dot"></span><span>{html.escape(hero_fresh_txt)}</span></div>
          <h1 class="hero-title">
            <span data-i18n="hero_h1_q">{html.escape(t_py("hero_h1_q"))}</span>
            <span class="hero-verdict" id="hero-verdict" data-i18n="hero_h1_verdict">{html.escape(t_py("hero_h1_verdict"))}</span>
          </h1>
          <p class="hero-sub" data-i18n="hero_sub_v2">{html.escape(t_py("hero_sub_v2"))}</p>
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
              <span class="mc-lbl" data-i18n="mc_label">{html.escape(t_py("mc_label"))}</span>
              <span class="mc-spot-title" data-i18n="mc_spot_title">{html.escape(t_py("mc_spot_title"))}</span>
            </div>
            <div class="mc-group">
              <div class="mc-group-lbl" data-i18n="mc_pick_chip">{html.escape(t_py("mc_pick_chip"))}</div>
              <div class="mc-btn-row" role="group" aria-label="Apple Silicon chip">
                <button type="button" class="mc-pill-btn active" data-mt-family="all" aria-pressed="true" data-i18n="filter_all">{html.escape(t_py("filter_all"))}</button>
                <button type="button" class="mc-pill-btn" data-mt-family="m1" aria-pressed="false" data-umami-event="chip-filter" data-umami-event-chip="M1">M1</button>
                <button type="button" class="mc-pill-btn" data-mt-family="m2" aria-pressed="false" data-umami-event="chip-filter" data-umami-event-chip="M2">M2</button>
                <button type="button" class="mc-pill-btn" data-mt-family="m3" aria-pressed="false" data-umami-event="chip-filter" data-umami-event-chip="M3">M3</button>
                <button type="button" class="mc-pill-btn" data-mt-family="m4" aria-pressed="false" data-umami-event="chip-filter" data-umami-event-chip="M4">M4</button>
                <button type="button" class="mc-pill-btn" data-mt-family="m5" aria-pressed="false" data-umami-event="chip-filter" data-umami-event-chip="M5">M5</button>
                <button type="button" class="mc-pill-btn" data-mt-family="m6" aria-pressed="false" data-umami-event="chip-filter" data-umami-event-chip="M6">M6</button>
              </div>
            </div>
            <div class="mc-group">
              <div class="mc-group-lbl" data-i18n="mc_pick_ram">{html.escape(t_py("mc_pick_ram"))}</div>
              <div class="mc-btn-row" role="group" aria-label="Unified memory">
                <button type="button" class="mc-pill-btn active" data-mc-ram="all" aria-pressed="true" data-i18n="mc_ram_all">{html.escape(t_py("mc_ram_all"))}</button>
                <button type="button" class="mc-pill-btn" data-mc-ram="16" aria-pressed="false">16 GB</button>
                <button type="button" class="mc-pill-btn" data-mc-ram="24" aria-pressed="false">24 GB</button>
                <button type="button" class="mc-pill-btn" data-mc-ram="32" aria-pressed="false">32-36 GB</button>
                <button type="button" class="mc-pill-btn" data-mc-ram="48" aria-pressed="false">48 GB+</button>
              </div>
            </div>
            <div class="mc-spot-verdict">
              <div class="mc-hint" id="mc-hint" data-i18n="mc_default">{html.escape(t_py("mc_default"))}</div>
              <div class="mc-verdict-row" id="mc-verdict-row" style="display:none;border-top:0;padding-top:0">
                <div class="mc-verdict-txt" id="mc-verdict" aria-live="polite"></div>
              </div>
            </div>
            <div class="mc-spot-actions">
              <a id="mc-jump-tests" class="mc-jump-btn" href="#mac-tests">{html.escape(mc_jump_init_txt)}</a>
              <a id="mc-hub-link" class="rc-btn" href="{asset_prefix}m4/" style="display:none" data-umami-event="mc-hub-cta">Open guide →</a>
              <button id="mc-copy" class="rc-btn" type="button" data-i18n="mc_copy" data-umami-event="mac-checker-copy">{html.escape(t_py("mc_copy"))}</button>
              <a class="rc-btn" href="{bench_issue}" target="_blank" rel="noopener noreferrer" data-i18n="cta_benchmark" data-umami-event="submit-benchmark">{html.escape(t_py("cta_benchmark"))}</a>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>

  <main class="container main-wrap">
    {active_16gb_alert_html}

    <section class="wins-section" id="changelog" aria-label="This week's real wins">
      <div class="wins-head">
        <div>
          <div class="micro-kicker" data-i18n="wins_kicker">{html.escape(t_py("wins_kicker"))}</div>
          <h2 class="wins-title" data-i18n="wins_title">{html.escape(t_py("wins_title"))}</h2>
        </div>
        <time class="wins-date" datetime="{html.escape(latest_cl.get('timestamp') or meta['last_updated_utc'])}">{html.escape(latest_cl.get('date') or '')}</time>
      </div>
      <div class="wins-grid">{wins_cards_html}</div>
      <details id="changelog-details" class="tech-log-details">
        <summary class="tech-log-summary"><span data-i18n="tech_log_summary">{html.escape(t_py("tech_log_summary"))}</span><span class="faq-chev" aria-hidden="true">+</span></summary>
        <div class="tech-log-body">
          {f'<span class="brief-delta">{html.escape(latest_delta_txt)}</span>' if latest_delta_txt else ''}
          {f'<div class="brief-title" style="margin:0">{html.escape(latest_title_txt)}</div>' if latest_title_txt else ''}
          <ul class="brief-list">{brief_items_html}</ul>
          <div class="brief-prev">
            <span class="brief-prev-lbl" data-i18n="brief_earlier">{html.escape(t_py("brief_earlier"))}</span>
            <div class="ticker-scroll" id="ticker-scroll">{prev_ticker_html}</div>
          </div>
        </div>
      </details>
    </section>

    <section class="overall-card" style="margin-top:0">
      <div class="overall-top">
        <div>
          <div class="micro-kicker" data-i18n="overall_kicker_v2">{html.escape(t_py("overall_kicker_v2"))}</div>
          <div class="giant-pct">{fast_mw_res["score"]:.1f}<span>/100</span></div>
          <p class="leader-line" id="leader-line">{leader_html}</p>
        </div>
        <div class="stat-tiles">
          <div class="stat-tile"><div class="stat-val">{fast_mw_res["score"]:.1f} · {html.escape(fast_mw_res["grade"])}</div><div class="stat-lbl" data-i18n="stat_mw_leader">{html.escape(t_py("stat_mw_leader"))}</div></div>
          <div class="stat-tile"><div class="stat-val">{native_mw_res["score"]:.1f} · {html.escape(native_mw_res["grade"])}</div><div class="stat-lbl" data-i18n="stat_best_native">{html.escape(t_py("stat_best_native"))}</div></div>
          <div class="stat-tile"><div class="stat-val">{overall["score"]:.1f}%</div><div class="stat-lbl" data-i18n="stat_pw_parity">{html.escape(t_py("stat_pw_parity"))}</div></div>
          <div class="stat-tile"><div class="stat-val">{pc_top["score"]:.1f}%</div><div class="stat-lbl" data-i18n="stat_pc_ref_pw">{html.escape(t_py("stat_pc_ref_pw"))}</div></div>
        </div>
      </div>

      <div class="bar-mode-bar">
        <div class="bar-mode-toggle" role="group" aria-label="Progress bar scale">
          <button type="button" class="bar-mode-btn is-active" data-bar-mode="full" data-i18n="bar_mode_full" data-umami-event="bar-mode-full">{html.escape(t_py("bar_mode_full"))}</button>
          <button type="button" class="bar-mode-btn" data-bar-mode="zoom" data-i18n="bar_mode_zoom" data-umami-event="bar-mode-zoom">{html.escape(t_py("bar_mode_zoom"))}</button>
        </div>
      </div>

      <div class="bar-views-wrap" data-active-view="full">
        <div class="bar-view bar-view-full">
          <div class="bar-track-block">
            <div class="bar-track-head">
              <span class="bar-track-title" data-i18n="bar_fast_title">{html.escape(t_py("bar_fast_title"))}</span>
              <span class="bar-track-pct" style="color:var(--orange)">{fast_mw_res['score']:.1f}/100 · {html.escape(fast_mw_res['grade'])}</span>
            </div>
            <div class="bar-stage">
              <div class="bar-pins">
                <svg class="pin-connectors" viewBox="0 0 1000 30" preserveAspectRatio="none">{fast_lines_svg}</svg>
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
              <span class="bar-track-title" data-i18n="bar_native_title">{html.escape(t_py("bar_native_title"))}</span>
              <span class="bar-track-pct">{native_mw_res['score']:.1f}/100 · {html.escape(native_mw_res['grade'])}</span>
            </div>
            <div class="bar-stage">
              <div class="bar-pins">
                <svg class="pin-connectors" viewBox="0 0 1000 30" preserveAspectRatio="none">{nat_lines_svg}</svg>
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
                <div class="ms-item"><span class="ms-pct">0</span><span class="ms-name"><i class="ms-dot"></i><span data-i18n="ms_groundwork">{html.escape(t_py("ms_groundwork"))}</span></span></div>
                <div class="ms-item"><span class="ms-pct">18</span><span class="ms-name"><i class="ms-dot"></i><span data-i18n="mw_tick_menu">{html.escape(t_py("mw_tick_menu"))}</span></span></div>
                <div class="ms-item"><span class="ms-pct">30</span><span class="ms-name"><i class="ms-dot"></i><span data-i18n="ms_playable">{html.escape(t_py("ms_playable"))}</span></span></div>
                <div class="ms-item"><span class="ms-pct">50</span><span class="ms-name"><i class="ms-dot"></i><span data-i18n="mw_tick_tuned">{html.escape(t_py("mw_tick_tuned"))}</span></span></div>
                <div class="ms-item"><span class="ms-pct">70</span><span class="ms-name"><i class="ms-dot"></i><span data-i18n="mw_tick_smooth30">{html.escape(t_py("mw_tick_smooth30"))}</span></span></div>
                <div class="ms-item"><span class="ms-pct">85</span><span class="ms-name"><i class="ms-dot"></i><span data-i18n="mw_tick_4k_arm64">{html.escape(t_py("mw_tick_4k_arm64"))}</span></span></div>
                <div class="ms-item ms-end"><span class="ms-pct">100</span><span class="ms-name"><i class="ms-dot"></i><span data-i18n="mw_tick_60fps">{html.escape(t_py("mw_tick_60fps"))}</span></span></div>
              </div>
            </div>
          </div>
        </div>

        <div class="bar-view bar-view-zoom">
          <div class="bar-track-block">
            <div class="bar-track-head">
              <span class="bar-track-title" data-i18n="bar_fast_title">{html.escape(t_py("bar_fast_title"))}</span>
              <span class="bar-track-pct" style="color:var(--orange)">{fast_mw_res['score']:.1f}/100 · {html.escape(fast_mw_res['grade'])}</span>
            </div>
            <div class="bar-stage">
              <div class="bar-pins">
                <svg class="pin-connectors" viewBox="0 0 1000 30" preserveAspectRatio="none">{fast_lines_zoom}</svg>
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
              <span class="bar-track-title" data-i18n="bar_native_title">{html.escape(t_py("bar_native_title"))}</span>
              <span class="bar-track-pct">{native_mw_res['score']:.1f}/100 · {html.escape(native_mw_res['grade'])}</span>
            </div>
            <div class="bar-stage">
              <div class="bar-pins">
                <svg class="pin-connectors" viewBox="0 0 1000 30" preserveAspectRatio="none">{nat_lines_zoom}</svg>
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
                <div class="ms-item"><span class="ms-pct">50</span><span class="ms-name"><i class="ms-dot"></i><span data-i18n="mw_tick_tuned">{html.escape(t_py("mw_tick_tuned"))}</span></span></div>
                <div class="ms-item"><span class="ms-pct">60</span></div>
                <div class="ms-item"><span class="ms-pct">70</span><span class="ms-name"><i class="ms-dot"></i><span data-i18n="mw_tick_smooth30">{html.escape(t_py("mw_tick_smooth30"))}</span></span></div>
                <div class="ms-item"><span class="ms-pct">80</span></div>
                <div class="ms-item"><span class="ms-pct">85</span><span class="ms-name"><i class="ms-dot"></i><span data-i18n="mw_tick_4k_arm64">{html.escape(t_py("mw_tick_4k_arm64"))}</span></span></div>
                <div class="ms-item ms-end"><span class="ms-pct">100</span><span class="ms-name"><i class="ms-dot"></i><span data-i18n="mw_tick_60fps">{html.escape(t_py("mw_tick_60fps"))}</span></span></div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <div class="spark-wrap">
        <div class="spark-head">
          <span data-i18n="spark_title_pw">{html.escape(t_py("spark_title_pw"))}</span>
          <div class="spark-legend">
            <span id="spark-fast-lbl" style="color:#fb923c">{html.escape(t_py("spark_fast"))} ({fast_best["score"]:.1f}%)</span>
            <span id="spark-native-lbl" style="color:#ec4899">{html.escape(t_py("spark_native"))} ({native_best["score"]:.1f}%)</span>
          </div>
        </div>
        {build_sparkline_svg(history)}
      </div>
    </section>

    <section class="section-block" id="fast-race">
      <div class="sec-head">
        <div>
          <div class="micro-kicker" data-i18n="fast_kicker">{html.escape(t_py("fast_kicker"))}</div>
          <h2 class="sec-title" data-i18n="fast_title">{html.escape(t_py("fast_title"))}</h2>
          <p class="sec-sub" data-i18n="fast_sub">{html.escape(t_py("fast_sub"))}</p>
        </div>
        <div class="controls">
          <div class="seg-pills">
            <button class="seg-btn active" data-vis-filter="active" data-i18n="filter_active">{html.escape(t_py("filter_active"))}</button>
            <button class="seg-btn" data-vis-filter="public" data-i18n="filter_public" data-umami-event="filter-public">{html.escape(t_py("filter_public"))}</button>
            <button class="seg-btn" data-vis-filter="private" data-i18n="filter_private" data-umami-event="filter-private">{html.escape(t_py("filter_private"))}</button>
            <button class="seg-btn" data-vis-filter="archived" data-i18n="filter_archived" data-umami-event="filter-archived">{html.escape(t_py("filter_archived"))}</button>
            <button class="seg-btn" data-vis-filter="all" data-i18n="filter_all" data-umami-event="filter-all">{html.escape(t_py("filter_all"))}</button>
          </div>
          <select id="sort-select" class="sort-select" aria-label="Sort projects">
            <option value="mw" data-i18n="sort_mw">{html.escape(t_py("sort_mw"))}</option>
            <option value="score" data-i18n="sort_progress">{html.escape(t_py("sort_progress"))}</option>
            <option value="name" data-i18n="sort_name">{html.escape(t_py("sort_name"))}</option>
          </select>
        </div>
      </div>
      <div id="fast-list" class="race-list">{fast_cards_html}</div>
    </section>

    <section class="section-block" id="native-race">
      <div class="sec-head">
        <div>
          <div class="micro-kicker" data-i18n="native_kicker">{html.escape(t_py("native_kicker"))}</div>
          <h2 class="sec-title" data-i18n="native_title">{html.escape(t_py("native_title"))}</h2>
          <p class="sec-sub" data-i18n="native_sub">{html.escape(t_py("native_sub"))}</p>
        </div>
      </div>
      <div id="native-list" class="race-list">{native_cards_html}</div>
      <div class="ports-reveal-wrap">
        <button id="show-all-ports-btn" class="ports-reveal-btn" type="button" aria-expanded="false">{html.escape(show_all_ports_txt)}</button>
      </div>
    </section>
{launcher_section_html}
    <section class="section-block" id="mac-tests">
      <div class="sec-head">
        <div>
          <div class="micro-kicker" data-i18n="mt_kicker">{html.escape(t_py("mt_kicker"))}</div>
          <h2 class="sec-title" data-i18n="mt_title">{html.escape(t_py("mt_title"))}</h2>
          <p class="sec-sub" data-i18n="mt_sub">{html.escape(t_py("mt_sub"))}</p>
        </div>
        <div class="controls">
          <div class="seg-pills">
            <button class="seg-btn active" data-mt-family="all" data-i18n="filter_all">{html.escape(t_py("filter_all"))}</button>
            <button class="seg-btn" data-mt-family="m1" data-umami-event="chip-filter" data-umami-event-chip="M1">M1</button>
            <button class="seg-btn" data-mt-family="m2" data-umami-event="chip-filter" data-umami-event-chip="M2">M2</button>
            <button class="seg-btn" data-mt-family="m3" data-umami-event="chip-filter" data-umami-event-chip="M3">M3</button>
            <button class="seg-btn" data-mt-family="m4" data-umami-event="chip-filter" data-umami-event-chip="M4">M4</button>
            <button class="seg-btn" data-mt-family="m5" data-umami-event="chip-filter" data-umami-event-chip="M5">M5</button>
            <button class="seg-btn" data-mt-family="m6" data-umami-event="chip-filter" data-umami-event-chip="M6">M6</button>
          </div>
          <div class="seg-pills">
            <button class="seg-btn active" data-mt-track="all" data-i18n="mt_track_all">{html.escape(t_py("mt_track_all"))}</button>
            <button class="seg-btn" data-mt-track="native" data-i18n="mt_track_native">{html.escape(t_py("mt_track_native"))}</button>
            <button class="seg-btn" data-mt-track="fast_track" data-i18n="mt_track_fast">{html.escape(t_py("mt_track_fast"))}</button>
          </div>
          <input id="mt-search" class="sort-select" type="search" placeholder="{html.escape(t_py('mt_search_ph'))}" aria-label="{html.escape(t_py('mt_search_ph'))}" style="min-width:175px">
          <a class="rc-btn" href="{asset_prefix}bench/" data-i18n="mt_bench_cta" data-umami-event="open-bench-tool">{html.escape(t_py("mt_bench_cta"))}</a>
          <a class="mt-cta" href="{choose_issue}" target="_blank" rel="noopener noreferrer" data-i18n="mt_cta">{html.escape(t_py("mt_cta"))}</a>
        </div>
      </div>

      <div class="hw-table-wrap">
        <table class="hw-table mt-table">
          <thead>
            <tr>
              <th scope="col" data-i18n="mt_col_mac">{html.escape(t_py("mt_col_mac"))}</th>
              <th scope="col" data-mt-sort="ram_gb" data-i18n="mt_col_ram">{html.escape(t_py("mt_col_ram"))}</th>
              <th scope="col" data-i18n="mt_col_project">{html.escape(t_py("mt_col_project"))}</th>
              <th scope="col" data-i18n="mt_col_stack">{html.escape(t_py("mt_col_stack"))}</th>
              <th scope="col" data-mt-sort="fps_sort" data-i18n="mt_col_fps">{html.escape(t_py("mt_col_fps"))}</th>
              <th scope="col" data-i18n="mt_col_status">{html.escape(t_py("mt_col_status"))}</th>
              <th scope="col" data-i18n="mt_col_notes">{html.escape(t_py("mt_col_notes"))}</th>
              <th scope="col" data-i18n="mt_col_source">{html.escape(t_py("mt_col_source"))}</th>
            </tr>
          </thead>
          <tbody id="mt-tbody">{mt_rows_html}</tbody>
        </table>
        <div id="mt-more-wrap" class="mt-more-wrap" style="display:{"block" if mt_needs_more else "none"}">
          <button id="mt-more-btn" class="mt-more-btn" type="button">{html.escape(mt_more_txt)}</button>
        </div>
      </div>
      <div class="mt-hub-links"><span data-i18n="mt_guides_label">{html.escape(t_py("mt_guides_label"))}</span> <a class="mc-hub-pill" href="{asset_prefix}compare/">Compare</a> · <a class="mc-hub-pill" href="{asset_prefix}16gb/">16 GB</a> · <a href="{asset_prefix}m1/">M1</a> · <a href="{asset_prefix}m2/">M2</a> · <a href="{asset_prefix}m3/">M3</a> · <a href="{asset_prefix}m4/">M4</a> · <a href="{asset_prefix}m5/">M5</a> · <a href="{asset_prefix}m6/">M6</a></div>
    </section>

    <section class="section-block" id="pc-ceiling" style="margin-top:26px">
      <details class="sec-fold">
        <summary class="sec-fold-summary">
          <div>
            <div class="sec-fold-title">{html.escape(pc_ps5_fold_summary)}</div>
            <div class="sec-fold-sub" data-i18n="fold_pc_ps5_sub">{html.escape(t_py("fold_pc_ps5_sub"))}</div>
          </div>
          <span class="faq-chev" aria-hidden="true">+</span>
        </summary>
        <div class="sec-fold-body">
          <div class="dashed-head">
            <h2 class="dashed-title" data-i18n="pc_title">{html.escape(t_py("pc_title"))}</h2>
            <p class="dashed-sub" id="pc-sub">{html.escape(pc_sub_text)}</p>
          </div>
          <div class="mini-grid" id="pc-grid">{pc_cards_html}</div>
          <div id="ps5-watch" style="margin-top:24px;padding-top:20px;border-top:1px dashed var(--border-strong)">
            <div class="dashed-head">
              <h2 class="dashed-title" data-i18n="ps5_title">{html.escape(t_py("ps5_title"))}</h2>
              <p class="dashed-sub" data-i18n="ps5_sub">{html.escape(t_py("ps5_sub"))}</p>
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
            <div class="micro-kicker" data-i18n="hw_kicker">{html.escape(t_py("hw_kicker"))}</div>
            <h2 class="sec-fold-title" data-i18n="hw_title">{html.escape(t_py("hw_title"))}</h2>
            <div class="sec-fold-sub" data-i18n="fold_hw_sub">{html.escape(t_py("fold_hw_sub"))}</div>
          </div>
          <span class="faq-chev" aria-hidden="true">+</span>
        </summary>
        <div class="sec-fold-body">
          <div class="sec-head" style="margin-bottom:14px">
            <p class="sec-sub" style="margin:0" data-i18n="hw_sub">{html.escape(t_py("hw_sub"))}</p>
            <div class="seg-pills">
              <button class="seg-btn active" data-hw-filter="all" data-i18n="hw_filter_all">{html.escape(t_py("hw_filter_all"))}</button>
              <button class="seg-btn" data-hw-filter="console" data-i18n="hw_filter_console">{html.escape(t_py("hw_filter_console"))}</button>
              <button class="seg-btn" data-hw-filter="m1" data-i18n="hw_filter_m1">{html.escape(t_py("hw_filter_m1"))}</button>
              <button class="seg-btn" data-hw-filter="m2m3" data-i18n="hw_filter_m2m3">{html.escape(t_py("hw_filter_m2m3"))}</button>
              <button class="seg-btn" data-hw-filter="m4" data-i18n="hw_filter_m4">{html.escape(t_py("hw_filter_m4"))}</button>
              <button class="seg-btn" data-hw-filter="m5m6" data-i18n="hw_filter_m5m6">{html.escape(t_py("hw_filter_m5m6"))}</button>
            </div>
          </div>

          <div class="hw-thresholds">
            <div class="hw-th"><div class="hw-th-v" style="color:var(--red)" data-i18n="hw_th1_v">{html.escape(t_py("hw_th1_v"))}</div><div class="hw-th-l" data-i18n="hw_th1_l">{html.escape(t_py("hw_th1_l"))}</div></div>
            <div class="hw-th"><div class="hw-th-v" style="color:var(--gold)" data-i18n="hw_th2_v">{html.escape(t_py("hw_th2_v"))}</div><div class="hw-th-l" data-i18n="hw_th2_l">{html.escape(t_py("hw_th2_l"))}</div></div>
            <div class="hw-th"><div class="hw-th-v" style="color:var(--pink)" data-i18n="hw_th3_v">{html.escape(t_py("hw_th3_v"))}</div><div class="hw-th-l" data-i18n="hw_th3_l">{html.escape(t_py("hw_th3_l"))}</div></div>
            <div class="hw-th"><div class="hw-th-v" style="color:var(--purple)" data-i18n="hw_th4_v">{html.escape(t_py("hw_th4_v"))}</div><div class="hw-th-l" data-i18n="hw_th4_l">{html.escape(t_py("hw_th4_l"))}</div></div>
          </div>

          <div class="hw-table-wrap">
            <table class="hw-table">
              <thead>
                <tr>
                  <th scope="col" data-i18n="hw_col_platform">{html.escape(t_py("hw_col_platform"))}</th>
                  <th scope="col" data-i18n="hw_col_cpugpu">{html.escape(t_py("hw_col_cpugpu"))}</th>
                  <th scope="col" data-sort="tflops" data-i18n="hw_col_tflops">{html.escape(t_py("hw_col_tflops"))}</th>
                  <th scope="col" data-sort="ram_gb" data-i18n="hw_col_memory">{html.escape(t_py("hw_col_memory"))}</th>
                  <th scope="col" data-sort="bw" data-i18n="hw_col_bw">{html.escape(t_py("hw_col_bw"))}</th>
                  <th scope="col" data-i18n="hw_col_rtmesh">{html.escape(t_py("hw_col_rtmesh"))}</th>
                  <th scope="col" data-i18n="hw_col_simd">{html.escape(t_py("hw_col_simd"))}</th>
                  <th scope="col" data-i18n="hw_col_verdict">{html.escape(t_py("hw_col_verdict"))}</th>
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
          <a class="hero-cta" href="{asset_prefix}playbook.md" target="_blank" rel="noopener noreferrer" data-umami-event="playbook-raw-md">{html.escape(t_py("pb_raw"))}</a>
          <a class="hero-cta" href="{asset_prefix}playbook.json" target="_blank" rel="noopener noreferrer" data-umami-event="playbook-raw-json">JSON ↗</a>
        </div>
      </div>
    </section>

    <section class="section-block" id="scoring" style="margin-top:18px">
      <details class="sec-fold">
        <summary class="sec-fold-summary">
          <div>
            <div class="micro-kicker" data-i18n="sc_kicker">{html.escape(t_py("sc_kicker"))}</div>
            <h2 class="sec-fold-title" data-i18n="mw_why_heading">{html.escape(t_py("mw_why_heading"))}</h2>
            <div class="sec-fold-sub" data-i18n="fold_scoring_sub">{html.escape(t_py("fold_scoring_sub"))}</div>
          </div>
          <span class="faq-chev" aria-hidden="true">+</span>
        </summary>
        <div class="sec-fold-body">
          <div class="mw-why-box">
            <h3 class="mw-why-title" data-i18n="mw_why_title">{html.escape(t_py("mw_why_title"))}</h3>
            <p class="mw-why-desc" data-i18n="mw_why_desc">{html.escape(t_py("mw_why_desc"))}</p>
            <div class="mw-pillars-grid">
              <div class="mw-pillar-card"><strong data-i18n="mw_p1_t">{html.escape(t_py("mw_p1_t"))}</strong><span data-i18n="mw_p1_d">{html.escape(t_py("mw_p1_d"))}</span></div>
              <div class="mw-pillar-card"><strong data-i18n="mw_p2_t">{html.escape(t_py("mw_p2_t"))}</strong><span data-i18n="mw_p2_d">{html.escape(t_py("mw_p2_d"))}</span></div>
              <div class="mw-pillar-card"><strong data-i18n="mw_p3_t">{html.escape(t_py("mw_p3_t"))}</strong><span data-i18n="mw_p3_d">{html.escape(t_py("mw_p3_d"))}</span></div>
              <div class="mw-pillar-card"><strong data-i18n="mw_p4_t">{html.escape(t_py("mw_p4_t"))}</strong><span data-i18n="mw_p4_d">{html.escape(t_py("mw_p4_d"))}</span></div>
              <div class="mw-pillar-card"><strong data-i18n="mw_p5_t">{html.escape(t_py("mw_p5_t"))}</strong><span data-i18n="mw_p5_d">{html.escape(t_py("mw_p5_d"))}</span></div>
              <div class="mw-pillar-card"><strong data-i18n="mw_p6_t">{html.escape(t_py("mw_p6_t"))}</strong><span data-i18n="mw_p6_d">{html.escape(t_py("mw_p6_d"))}</span></div>
            </div>
          </div>

          <div class="scoring-grid">
            <div class="scoring-card">
              <div class="micro-kicker" data-i18n="sc_pre_kicker">{html.escape(t_py("sc_pre_kicker"))}</div>
              <h3 class="sc-head-title" data-i18n="sc_pre_title">{html.escape(t_py("sc_pre_title"))}</h3>
              <div class="sc-list">
                <div class="sc-row"><div class="sc-pct">0–10</div><div><div class="sc-title" data-i18n="sc_0_title">{html.escape(t_py("sc_0_title"))}</div><div class="sc-desc" data-i18n="sc_0_desc">{html.escape(t_py("sc_0_desc"))}</div></div></div>
                <div class="sc-row"><div class="sc-pct">10</div><div><div class="sc-title" data-i18n="sc_10_title">{html.escape(t_py("sc_10_title"))}</div><div class="sc-desc" data-i18n="sc_10_desc">{html.escape(t_py("sc_10_desc"))}</div></div></div>
                <div class="sc-row"><div class="sc-pct">20</div><div><div class="sc-title" data-i18n="sc_20_title">{html.escape(t_py("sc_20_title"))}</div><div class="sc-desc" data-i18n="sc_20_desc">{html.escape(t_py("sc_20_desc"))}</div></div></div>
                <div class="sc-row"><div class="sc-pct">30</div><div><div class="sc-title" data-i18n="sc_30_title">{html.escape(t_py("sc_30_title"))}</div><div class="sc-desc" data-i18n="sc_30_desc">{html.escape(t_py("sc_30_desc"))}</div></div></div>
                <div class="sc-row"><div class="sc-pct">40</div><div><div class="sc-title" data-i18n="sc_40_title">{html.escape(t_py("sc_40_title"))}</div><div class="sc-desc" data-i18n="sc_40_desc">{html.escape(t_py("sc_40_desc"))}</div></div></div>
                <div class="sc-row"><div class="sc-pct">50</div><div><div class="sc-title" data-i18n="sc_50_title">{html.escape(t_py("sc_50_title"))}</div><div class="sc-desc" data-i18n="sc_50_desc">{html.escape(t_py("sc_50_desc"))}</div></div></div>
              </div>
              <div class="sc-gw-strip">
                <div class="sc-gw-strip-lbl" data-i18n="sc_gw_strip_title">{html.escape(t_py("sc_gw_strip_title"))}</div>
                <div class="sc-gw-pills">
                  <span class="sc-gw-pill"><span data-i18n="sc_gw_p_loader">{html.escape(t_py("sc_gw_p_loader"))}</span><strong>2.0</strong></span>
                  <span class="sc-gw-pill"><span data-i18n="sc_gw_p_shader">{html.escape(t_py("sc_gw_p_shader"))}</span><strong>2.8</strong></span>
                  <span class="sc-gw-pill"><span data-i18n="sc_gw_p_gfx">{html.escape(t_py("sc_gw_p_gfx"))}</span><strong>3.2</strong></span>
                  <span class="sc-gw-pill"><span data-i18n="sc_gw_p_proven">{html.escape(t_py("sc_gw_p_proven"))}</span><strong>2.0</strong></span>
                </div>
              </div>
            </div>

            <div class="scoring-card">
              <div class="micro-kicker" data-i18n="sc_post_kicker">{html.escape(t_py("sc_post_kicker"))}</div>
              <h3 class="sc-head-title" data-i18n="sc_post_title">{html.escape(t_py("sc_post_title"))}</h3>
              <div class="sc-formula">50 + 17.5·Story + 12.5·Render + 10·(Native FPS / 30) + 10·Stability</div>
              <div class="sc-track-grid">
                <div class="sc-track-card"><strong data-i18n="sc_t_story_t">{html.escape(t_py("sc_t_story_t"))}</strong><span data-i18n="sc_t_story_d">{html.escape(t_py("sc_t_story_d"))}</span></div>
                <div class="sc-track-card"><strong data-i18n="sc_t_render_t">{html.escape(t_py("sc_t_render_t"))}</strong><span data-i18n="sc_t_render_d">{html.escape(t_py("sc_t_render_d"))}</span></div>
                <div class="sc-track-card"><strong data-i18n="sc_t_perf_t">{html.escape(t_py("sc_t_perf_t"))}</strong><span data-i18n="sc_t_perf_d">{html.escape(t_py("sc_t_perf_d"))}</span></div>
                <div class="sc-track-card"><strong data-i18n="sc_t_stab_t">{html.escape(t_py("sc_t_stab_t"))}</strong><span data-i18n="sc_t_stab_d">{html.escape(t_py("sc_t_stab_d"))}</span></div>
              </div>
              <div class="sc-policy">
                <p data-i18n="sc_policy_ceiling">{html.escape(t_py("sc_policy_ceiling"))}</p>
                <p><span data-i18n="sc_policy_verify_pre">{html.escape(t_py("sc_policy_verify_pre"))}</span> <a href="{bench_issue}" target="_blank" rel="noopener noreferrer" data-i18n="sc_policy_link" data-umami-event="submit-benchmark">{html.escape(t_py("sc_policy_link"))}</a> <span data-i18n="sc_policy_verify_post">{html.escape(t_py("sc_policy_verify_post"))}</span></p>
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
        <div data-i18n="footer_disclaimer">{html.escape(t_py("footer_disclaimer"))}</div>
        <div style="margin-top:4px"><span data-i18n="footer_photo">{html.escape(t_py("footer_photo"))}</span> · <span data-i18n="footer_updated">{html.escape(t_py("footer_updated"))}</span> <time datetime="{html.escape(meta['last_updated_utc'])}">{html.escape(meta["last_updated_utc"])}</time> · <span data-i18n="footer_day_lbl">{html.escape(t_py("footer_day_lbl"))}</span> <span id="cd-d">{days:02d}</span></div>
      </div>
      <div class="footer-links">
        <a href="{gh_url}/blob/main/{meta['latest_audit']}" target="_blank" rel="noopener noreferrer" data-i18n="footer_audit">{html.escape(t_py("footer_audit"))}</a>
        <a href="{bench_issue}" target="_blank" rel="noopener noreferrer" data-i18n="footer_submit" data-umami-event="submit-benchmark">{html.escape(t_py("footer_submit"))}</a>
        <a href="{suggest_issue}" target="_blank" rel="noopener noreferrer" data-i18n="footer_suggest">{html.escape(t_py("footer_suggest"))}</a>
        <a href="{asset_prefix}feed.xml" data-i18n="footer_feed">{html.escape(t_py("footer_feed"))}</a>
        <a href="{asset_prefix}api/v1/latest.json">API</a>
        <a href="{asset_prefix}latest.txt">latest.txt</a>
        <a href="{gh_url}" target="_blank" rel="noopener noreferrer">GitHub</a>
      </div>
    </div>
  </footer>

  <div id="pin-popover" class="pin-popover" aria-hidden="true"></div>
  <script src="{asset_prefix}data-{lang}.js?v={data_ver}" defer></script>
  <script src="{asset_prefix}app.js?v={app_ver}" defer></script>
</body>
</html>
"""
    return html_out, data_js_text


AIR_16_WARNING = (
    "On the 16 GB M5 Air, stay on v0.1.13 with WINMAC_SET=16gb. "
    "WinMac v0.1.14 has a memory regression (#492, +833 MiB wrapped, 14.4 to 8.8 avg FPS)."
)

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

def build_chip_hub_html(chip_key, meta, projects, hardware, mac_tests, site_root, css_ver, img_size):
    prof = CHIP_PROFILES[chip_key]
    up = prof["short"]
    canonical = f"{site_root}/{chip_key}/"
    gh_url = f'https://github.com/{meta["repo_slug"]}'
    bench_issue = f'{gh_url}/issues/new?template=benchmark_report.yml'
    img_w, img_h = img_size
    analytics_tag = build_analytics_tag(meta)

    proj_by_id = {p["id"]: p for p in projects if p and p.get("id")}
    chip_tests = [r for r in mac_tests if str(r.get("family", "")).lower() == chip_key]
    chip_tests.sort(
        key=lambda r: (
            1 if (r.get("project_id") in proj_by_id and proj_by_id[r["project_id"]].get("archived")) else 0,
            0 if r.get("status") == "Verified" else 1,
            -float(r.get("fps_sort") or 0.0),
            -int(re.sub(r"\D", "", str(r.get("tested_at") or r.get("date") or ""))[:8] or "0"),
        )
    )
    verified_tests = [r for r in chip_tests if r.get("status") == "Verified" and not is_regression(r) and float(r.get("fps_sort") or 0.0) > 0]
    title_pool = verified_tests if verified_tests else chip_tests
    best_fps = max((float(r.get("fps_sort") or 0.0) for r in title_pool), default=0.0)
    best_fps_txt = (
        f"up to {best_fps:g} verified native FPS"
        if verified_tests else
        (f"up to {best_fps:g} native FPS" if best_fps > 0 else "early benchmarks tracked")
    )
    best_fps_short = f"{round(best_fps)}" if best_fps >= 10 else (f"{best_fps:.1f}".rstrip("0").rstrip(".") if best_fps > 0 else "")

    pat = re.compile(rf"\b{up}\b", re.I)
    chip_hw = [h for h in hardware if pat.search(str(h.get("name", ""))) or h.get("group") == "console"]

    playable_n = sum(1 for p in projects if not p.get("archived") and float(p.get("score") or 0) >= 50)
    tested_ids = {r["project_id"] for r in verified_tests}
    tested = sorted((p for p in projects if p["id"] in tested_ids and eligible_project(p)),
                    key=lambda p: (-float(p["score"]), p["id"]))
    native_top = [p for p in tested if p["track"] == "native"][:4]
    fast_top = [p for p in tested if p["track"] == "fast_track"][:4]

    def project_label(p):
        return f"{p['name']} ({p['score']:.1f}% {p['verification']})"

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
    if chip_key == "m5":
        ram_guidance += " " + AIR_16_WARNING
    faq_items = [(q.format(**ctx), a.format(**ctx)) for q, a in prof["faq"]]

    page_title = (
        f"VI on Apple {up}: Up to {best_fps_short} FPS ({len(chip_tests)} Tests) | MetalWatch VI"
        if best_fps > 0 else
        f"VI on Apple {up} Macs: RAM & Port Guide | MetalWatch VI"
    )
    page_desc = (
        f"Can your {prof['title']} run VI? {len(chip_tests)} Mac tests ({best_fps_txt}, no Frame Gen): "
        "compare tested ports, RAM and stability."
    )
    org_entity = _org_entity(site_root)

    if chip_tests:
        mt_rows = "".join(
            f'<tr>'
            f'<td class="hw-chip-name">{html.escape(r["mac"])}</td>'
            f'<td class="num-cell">{int(r["ram_gb"])} GB</td>'
            f'<td class="mt-proj">{html.escape(r["project"])}</td>'
            f'<td><span class="pill {"native" if r["track"] == "native" else ("hybrid" if r["track"] == "hybrid" else "fast")} mt-pill">'
            f'{"Native Metal" if r["track"] == "native" else ("Wine + Direct Metal" if r["track"] == "hybrid" else "Wine + D3DMetal")}</span></td>'
            f'<td class="mt-fps"><div>{html.escape(r["fps_label"])}</div><div class="mt-prof">{html.escape(r["profile"])}</div></td>'
            f'<td><span class="pill {"verified" if r["status"] == "Verified" else "warn"} mt-pill">{html.escape(r["status"])}</span></td>'
            f'<td class="mt-notes"><div class="mt-note-txt" role="button" tabindex="0" aria-expanded="false" title="Click to expand/collapse">{html.escape(r["notes"])}</div><button type="button" class="mt-note-btn" aria-expanded="false" data-more="Show note +" data-less="Hide note -">Show note +</button></td>'
            f'<td><a class="mt-src" href="{html.escape(r["source_url"])}" target="_blank" rel="noopener noreferrer" data-umami-event="chip-bench-source" data-umami-event-chip="{up}">{html.escape(r["source_label"])} ↗</a></td>'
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
        return "".join(
            f'<article class="mini-card">'
            f'<div class="mini-top"><div><h3 class="mini-name"><a href="../#proj-{html.escape(p["id"])}" data-umami-event="chip-to-project" data-umami-event-project="{html.escape(p["id"])}">{html.escape(p["name"])}</a></h3>'
            f'<div class="mini-sub">{html.escape(p["repo"])}</div></div>'
            f'<div><div class="mini-pct">{float(p["score"]):.1f}%</div><div class="mini-ms">{html.escape(p["verification"])}</div></div></div>'
            f'<p class="mini-desc">{html.escape(p["milestone"])}</p>'
            f'</article>'
            for p in plist
        )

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
                _website_entity(site_root),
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
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=JetBrains+Mono:wght@500;600;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../style.css?v={css_ver}">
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
      <h1 class="hub-h1">Does VI run on {html.escape(prof['title'])}?</h1>
      <p class="rc-summary" style="margin-bottom:16px">{html.escape(ram_guidance)}</p>
      <div class="pill-row">
        <span class="pill {'verified' if prof['hw_rt'] else 'warn'}">HW Ray Tracing: {'Yes' if prof['hw_rt'] else 'No'}</span>
        <span class="pill {'verified' if prof['mesh'] else 'warn'}">HW Mesh Shaders: {'Yes' if prof['mesh'] else 'No'}</span>
        <span class="pill">{html.escape(prof['arch'])}</span>
        <span class="pill native">{len(chip_tests)} Audited {up} Tests</span>
      </div>
      <div class="hero-pills" style="margin-bottom:0">
        <a class="hero-cta glow" href="../?chip={chip_key}#mac-tests">Filter Full Dashboard for {up} →</a>
        <a class="hero-cta" href="../compare/" data-umami-event="chip-to-compare" data-umami-event-chip="{up}">Compare {playable_n} Ports →</a>
        {('<a class="hero-cta" href="../air-mod/" data-umami-event="chip-to-air-mod">Air Thermal Mod →</a>' if chip_key in ("m2", "m4", "m5") else '')}
        <a class="hero-cta" href="../bench/" data-umami-event="open-bench-tool">Analyze Your Log →</a>
        <a class="hero-cta" href="{bench_issue}" target="_blank" rel="noopener noreferrer" data-umami-event="submit-benchmark" data-umami-event-chip="{up}">Submit {up} Benchmark</a>
      </div>
    </section>

    <section class="section-block" id="benchmarks">
      <div class="sec-head"><div>
        <div class="micro-kicker">AUDITED APPLE {up} MEASUREMENTS · NO FRAME GEN</div>
        <h2 class="sec-title">Tested on Apple {up} ({len(chip_tests)} runs)</h2>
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


def build_16gb_hub_html(meta, projects, hardware, mac_tests, ecosystem, playbook, site_root, css_ver, img_size):
    canonical = f"{site_root}/16gb/"
    gh_url = f'https://github.com/{meta["repo_slug"]}'
    bench_issue = f'{gh_url}/issues/new?template=benchmark_report.yml'
    img_w, img_h = img_size
    analytics_tag = build_analytics_tag(meta)

    tests_16 = sort_mac_tests_default([r for r in mac_tests if matches_ram_bucket(r.get("ram_gb"), "16")])
    best_16 = next((r for r in tests_16 if r["status"] == "Verified" and not is_regression(r)), None)
    best_fps = float(best_16.get("fps_sort") or 0.0) if best_16 else 0.0
    best_16_txt = (
        f"{best_16['project']} ({best_16['fps_label']} on {best_16['mac']} {int(best_16['ram_gb'])} GB)"
        if best_16 else "tuned Series S community builds"
    )

    as_of_day = str(meta.get("last_updated_utc") or "")[:10]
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
        return f"{p['name']} ({float(p['score']):.1f}% {p['verification']})"

    primary_16_txt = _proj_stat(primary_16, "Insufficient verified evidence for 16 GB")
    arm64_16_txt = _proj_stat(arm64_16, "BareMetalVI")
    vivid_txt = _proj_stat(vivid, "VIvid")
    vine_txt = _proj_stat(vine, "VIne")
    srt_txt = _proj_stat(srt, "MacBox GDK (srt54558)")
    primary_16_flag = (
        f'Use <code>WINMAC_SET=16gb</code> for Series S memory tuning. <strong>{html.escape(AIR_16_WARNING)}</strong>'
        if primary_16 and primary_16.get("id") == "winmac-sahib453"
        else f"Selected via unified Verified rubric ({html.escape(rec_16_reason)})."
    )
    primary_16_faq_flag = (
        " with WINMAC_SET=16gb (use v0.1.13 on M5 Air 16 GB due to #492)"
        if primary_16 and primary_16.get("id") == "winmac-sahib453"
        else ""
    )

    page_title = f"16 GB Mac VI Guide: {len(tests_16)} Real Benchmarks & OOM Fix | MetalWatch VI"
    page_desc = (
        f"Yes on Series S: compare {len(tests_16)} audited 16-18 GB Mac benchmarks "
        f"(up to {best_fps:g} native FPS, no FG), WinMac 16gb vs Pure ARM64 & OOM fixes."
    )
    org_entity = _org_entity(site_root)
    playable_n = sum(1 for p in projects if not p.get("archived") and float(p.get("score") or 0) >= 50)

    if tests_16:
        mt_rows = "".join(
            f'<tr>'
            f'<td class="hw-chip-name">{html.escape(r["mac"])}</td>'
            f'<td class="num-cell">{int(r["ram_gb"])} GB</td>'
            f'<td class="mt-proj">{html.escape(r["project"])}</td>'
            f'<td><span class="pill {"native" if r["track"] == "native" else ("hybrid" if r["track"] == "hybrid" else "fast")} mt-pill">'
            f'{"Native Metal" if r["track"] == "native" else ("Wine + Direct Metal" if r["track"] == "hybrid" else "Wine + D3DMetal")}</span></td>'
            f'<td class="mt-fps"><div>{html.escape(r["fps_label"])}</div><div class="mt-prof">{html.escape(r["profile"])}</div></td>'
            f'<td><span class="pill {"verified" if r["status"] == "Verified" else "warn"} mt-pill">{html.escape(r["status"])}</span></td>'
            f'<td class="mt-notes"><div class="mt-note-txt" role="button" tabindex="0" aria-expanded="false" title="Click to expand/collapse">{html.escape(r["notes"])}</div><button type="button" class="mt-note-btn" aria-expanded="false" data-more="Show note +" data-less="Hide note -">Show note +</button></td>'
            f'<td><a class="mt-src" href="{html.escape(r["source_url"])}" target="_blank" rel="noopener noreferrer" data-umami-event="hub-16gb-source">{html.escape(r["source_label"])} ↗</a></td>'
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
            f"Yes on the Series S profile: across {len(tests_16)} audited 16-18 GB Apple Silicon runs, the top measured result is {best_16_txt}. "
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
                _website_entity(site_root),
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
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=JetBrains+Mono:wght@500;600;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../style.css?v={css_ver}">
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
      <p class="rc-summary" style="margin-bottom:16px">Yes on Series S with the right stack. Across {len(tests_16)} audited 16-18 GB Apple Silicon runs, the top measured result is {html.escape(best_16_txt)}.</p>
      <div class="pill-row">
        <span class="pill ps5">Series S Profile Only</span>
        <span class="pill warn">~11.8 GiB Metal Working Set</span>
        <span class="pill native">{len(tests_16)} Audited 16-18 GB Runs</span>
        <span class="pill">Native FPS Only · No Frame Gen</span>
      </div>
      <div class="hero-pills" style="margin-bottom:0">
        <a class="hero-cta glow" href="../?ram=16#mac-tests" data-umami-event="hub-16gb-filter">Filter Full Dashboard for 16 GB →</a>
        <a class="hero-cta" href="../compare/" data-umami-event="hub-16gb-compare">Compare {playable_n} Ports →</a>
        <a class="hero-cta" href="../air-mod/" data-umami-event="hub-16gb-air-mod">Air Thermal Mod →</a>
        <a class="hero-cta" href="../bench/" data-umami-event="open-bench-tool">Analyze Your Log →</a>
        <a class="hero-cta" href="../playbook/guides/mach-vm-uma/" data-umami-event="hub-16gb-blueprint">Read UMA Memory Blueprint →</a>
        <a class="hero-cta" href="{bench_issue}" target="_blank" rel="noopener noreferrer" data-umami-event="submit-benchmark" data-umami-event-chip="16GB">Submit 16 GB Benchmark</a>
      </div>
    </section>

    {render_active_16gb_alert_html(asset_prefix="../", on_16gb_page=True)}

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
    pure_arm64: "Pure ARM64 + Direct Metal - Zero Wine, Zero Rosetta (e.g., BareMetalVI, shitisix)",
    native_rosetta: "Native Metal + Rosetta 2 - Zero Wine, Zero D3DMetal (e.g., VIvid, Native-Victory, VIa/Mandy)",
    hybrid: "Hybrid - Wine + Direct Metal, No D3DMetal (e.g., MacBox GDK, ForjaVI, VIne, MetalVI, ApplePickerVI)",
    fast_track: "Fast Track - Rosetta 2 + CrossOver/Wine + D3DMetal or Mullion (e.g., larp-macos, 3r1-MetalBridge, BetterXen, ScarlettMac)",
    experimental: "PS5 / Vulkan / Experimental (MoltenVK, FEXCore, other)"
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
    const m = raw.match(/Apple\\s+(M[1-6](?:\\s+(?:Pro|Max|Ultra))?)/i) || raw.match(/\\b(M[1-6]\\s+(?:Pro|Max|Ultra))\\b/i) || raw.match(/\\b(M[1-6])\\b/);
    if (!m) return "Apple Silicon (Unspecified)";
    const norm = m[1].replace(/\\s+/g, " ").trim();
    return norm.charAt(0).toUpperCase() + norm.slice(1).replace(/\\b(pro|max|ultra)\\b/i, (x) => x.charAt(0).toUpperCase() + x.slice(1).toLowerCase());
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
    if (/winmac|score-bench\\.sh|WINMAC_SET/i.test(raw)) return "WinMac (sahib453)";
    if (/baremetalvi|tools\\/macos\\/bench\\.sh/i.test(raw)) return "BareMetalVI";
    if (/neonframes/i.test(raw)) return "MacBox GDK · NeonFrames (Stefan2142)";
    if (/0xjohnny/i.test(raw)) return "MacBox GDK (0xjohnny Direct Metal)";
    if (/vodka-macos|\\bvodka\\b/i.test(raw)) return "vodka-macos (mathiash98)";
    if (/florida[\\s-]*driving[\\s-]*sim/i.test(raw)) return "Florida Driving Sim";
    if (/3r1[\\s-]*(?:metalbridge|graphics)/i.test(raw)) return "3r1 MetalBridge (ex 3r1 Graphics)";
    if (/\\bmixvi\\b|mixviteam/i.test(raw)) return "mixVI (mixVITeam)";
    if (/\\bvine\\b|vine-macos|eleshvaishnav/i.test(raw)) return "VIne (EleshVaishnav)";
    if (/\\btroy\\b|fugegate/i.test(raw)) return "Troy (fugegate)";
    if (/\\bvivid\\b|deya012/i.test(raw)) return "VIvid (Deya012 Native Metal · 16 GB)";
    if (/shitisix/i.test(raw)) return "shitisix Native-Victory (ARM64)";
    if (/leonida[\\s-]*native|lakshansivakumar/i.test(raw)) return "Leonida Native (LakshanSivakumar)";
    if (/arnaldocarpi|mar[eé]\\s*\\(/i.test(raw)) return "Maré (arnaldocarpi)";
    if (/mandy-macos|via\\s*\\(mandy/i.test(raw)) return "VIa (Mandy-MacOS)";
    if (/larp-macos|baghdady92usa/i.test(raw)) return "larp-macos (baghdady92usa)";
    if (/scarlettmac|fps-report\\.py/i.test(raw)) return "ScarlettMac";
    if (/zverdvd/i.test(raw)) return "ZverDVD M1 Max (Animacustoms)";
    if (/forjavi/i.test(raw)) return "ForjaVI (devkingsos)";
    if (/metalx/i.test(raw)) return "MetalX (saltignefer / @Jolymmiels)";
    if (/rustory/i.test(raw)) return "Rustory VI";
    if (/macbox|MACBOX_METAL_STATS|profile-harness\\.sh|srt54558/i.test(raw)) return "MacBox GDK · srt54558 Fork (@1kristijan)";
    return "Other / Unspecified";
  }

  function mapTrackOption(port) {
    if (/BareMetalVI|Rustory|shitisix/i.test(port)) return TRACK_OPTIONS.pure_arm64;
    if (/VIvid|Mandy|Leonida Native|Mar[eé]/i.test(port)) return TRACK_OPTIONS.native_rosetta;
    if (/WinMac|MacBox|ForjaVI|MetalX|Florida Driving Sim|mixVI|VIne|Troy|ScarlettMac|ZverDVD/i.test(port)) return TRACK_OPTIONS.hybrid;
    if (/vodka-macos|larp-macos|3r1/i.test(port)) return TRACK_OPTIONS.fast_track;
    return TRACK_OPTIONS.hybrid;
  }

  function detectProfile(raw) {
    if (elProfile.value !== "auto") return elProfile.value;
    if (/PPSA38500|PS5/i.test(raw)) return "PS5 (PPSA38500)";
    if (/Series\\s*X/i.test(raw)) return "Xbox Series X";
    if (/Series\\s*S/i.test(raw)) return "Xbox Series S";
    if (/synthetic|fixture/i.test(raw)) return "Synthetic fixture / Non-retail test";
    return "Xbox Series S";
  }

  function runAnalysis() {
    const raw = (elInput.value || "").trim();
    if (!raw) {
      elStatus.textContent = "Paste a log or click one of the 3 demos above first.";
      return;
    }
    elStatus.textContent = "Analyzed locally in browser (0 bytes uploaded).";

    const chip = detectChip(raw);
    const fam = chipFamily(chip);
    const ram = detectRam(raw);
    const port = detectPort(raw);
    const trackOpt = mapTrackOption(port);
    const profile = detectProfile(raw);
    const scene = elScene.value;

    const commitMatch = firstMatch(raw, /(?:commit|sha|rev)[=:\\s]+([0-9a-f]{7,12})/i) || firstMatch(raw, /(AmericasLauncher\\s+v[0-9.]+)/i);
    const commitVal = (elCommit.value || "").trim() || commitMatch || "";
    if (!elCommit.value && commitMatch) elCommit.value = commitMatch;

    const fgHudPairA = raw.match(/(\\d+(?:\\.\\d+)?)\\s*FPS\\s*FG\\s*\\(\\s*(\\d+(?:\\.\\d+)?)\\s*real\\s*\\)/i);
    const fgHudPairB = raw.match(/(\\d+(?:\\.\\d+)?)\\s*real\\s*FPS\\s*\\/\\s*(\\d+(?:\\.\\d+)?)\\s*(?:displayed|FG)/i);

    const nativeFpsStr = firstMatch(raw, /native_fps\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i) || firstMatch(raw, /([0-9]+(?:\\.[0-9]+)?)\\s*native\\s*FPS/i);
    const medFpsStr = firstMatch(raw, /\\bmed\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i) || firstMatch(raw, /Median\\s+fps[\\s|:=]+([0-9]+(?:\\.[0-9]+)?)/i);
    let meanFpsStr = firstMatch(raw, /\\bmean\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i);
    const p5FpsStr = firstMatch(raw, /\\bp5\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i);
    const avgFpsStr = firstMatch(raw, /(?:avg|median|fps)\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i) || firstMatch(raw, /([0-9]+(?:\\.[0-9]+)?)\\s*FPS/i);
    const dispFpsStr = firstMatch(raw, /(?:displayed_fps|fg_fps)\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i);
    let minFpsStr = firstMatch(raw, /min\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i);
    const p10FpsStr = firstMatch(raw, /p10\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i);
    let samplesStr = firstMatch(raw, /samples\\s*[=:]\\s*(\\d+)/i) || firstMatch(raw, /\\bn\\s*=\\s*(\\d+)/i);
    const durStr = firstMatch(raw, /duration\\s*[=:]\\s*([0-9]+\\s*[mh])/i);
    const medNum = (arr) => {
      const a = arr.slice().sort((x, y) => x - y);
      const k = Math.floor(a.length / 2);
      return a.length % 2 === 1 ? a[k] : (a[k - 1] + a[k]) / 2;
    };
    const sumRe = /metal frame summary[^\\n]*?frame_ms=([0-9]+(?:\\.[0-9]+)?)[^\\n]*?gpu_ms=([0-9]+(?:\\.[0-9]+)?)/gi;
    const sumPairs = [];
    let sm;
    while ((sm = sumRe.exec(raw)) !== null) {
      sumPairs.push({ f: parseFloat(sm[1]), g: parseFloat(sm[2]) });
    }
    const warmPairs = sumPairs.filter((p) => p.g >= 5.0 && p.f < 500.0);
    const pickPairs = warmPairs.length ? warmPairs : sumPairs;
    const winGpuMs = firstMatch(raw, /\\bGPU\\s+([0-9]+(?:\\.[0-9]+)?)\\s*ms\\/frame/i);

    const frameMsFallback = firstMatch(raw, /(?:Median\\s+frame\\s+time|wall)[\\s|:=]+([0-9]+(?:\\.[0-9]+)?)\\s*ms/i)
      || firstMatch(raw, /(?:frame_ms|cpu_union)\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i);
    const frameMs = pickPairs.length ? Math.round(medNum(pickPairs.map((p) => p.f)) * 10) / 10 : (frameMsFallback ? parseFloat(frameMsFallback) : null);
    const frameMsStr = frameMs !== null ? String(frameMs) : null;

    const gpuMsExplicit = winGpuMs || firstMatch(raw, /(?:gpu_ms|gpu_busy_ms|gpu_busy|gpu_union|GPU\\s+busy[^0-9\\n]{0,16})[\\s|:=]+([0-9]+(?:\\.[0-9]+)?)\\s*ms/i);
    const gpuMsUnitless = firstMatch(raw, /\\bgpu_ms\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)(?![0-9.])(?!\\s*%)/i);
    const gpuBusyUnitless = firstMatch(raw, /\\bgpu_busy\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)(?![0-9.])(?!\\s*%)/i);
    const gpuBusyCandidate = (gpuBusyUnitless && parseFloat(gpuBusyUnitless) > 1.0 && (!frameMs || parseFloat(gpuBusyUnitless) <= frameMs * 1.35)) ? gpuBusyUnitless : null;
    const gpuMsRaw = winGpuMs || (pickPairs.length ? String(Math.round(medNum(pickPairs.map((p) => p.g)) * 100) / 100) : null) || gpuMsExplicit || gpuMsUnitless || gpuBusyCandidate;
    const gpuMsStr = (gpuMsRaw && parseFloat(gpuMsRaw) >= 2.0) ? gpuMsRaw : null;

    const gpuMs = gpuMsStr ? parseFloat(gpuMsStr) : null;
    const msCeiling = (gpuMs || frameMs) ? (1000.0 / Math.max(gpuMs || 0, frameMs || 0)) : null;

    let nativeFps = nativeFpsStr ? parseFloat(nativeFpsStr) : (medFpsStr ? parseFloat(medFpsStr) : (avgFpsStr ? parseFloat(avgFpsStr) : null));
    let displayedFps = dispFpsStr ? parseFloat(dispFpsStr) : (avgFpsStr ? parseFloat(avgFpsStr) : null);

    let fgDetected = false;
    let fgReason = "No Frame Generation flags or timing mismatch found.";
    if (fgHudPairA) {
      displayedFps = parseFloat(fgHudPairA[1]);
      nativeFps = parseFloat(fgHudPairA[2]);
      fgDetected = true;
      fgReason = "Explicit Frame Generation HUD pair detected (" + displayedFps.toFixed(1) + " FG vs " + nativeFps.toFixed(1) + " real native FPS). Reporting real physical Native FPS only.";
    } else if (fgHudPairB) {
      nativeFps = parseFloat(fgHudPairB[1]);
      displayedFps = parseFloat(fgHudPairB[2]);
      fgDetected = true;
      fgReason = "Explicit Frame Generation HUD pair detected (" + displayedFps.toFixed(1) + " displayed vs " + nativeFps.toFixed(1) + " real native FPS). Reporting real physical Native FPS only.";
    } else if (!nativeFpsStr && !medFpsStr) {
      const fpsListRe = /(?:([0-9]+(?:\\.[0-9]+)?)\\s*fps|\\bfps\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?))/gi;
      const allSamples = [];
      let fm;
      while ((fm = fpsListRe.exec(raw)) !== null) {
        const v = parseFloat(fm[1] || fm[2]);
        if (!isNaN(v)) allSamples.push(v);
      }
      const nonZero = allSamples.filter((v) => v > 0);
      const validSamples = nonZero.length >= 3 ? nonZero : (allSamples.length >= 2 ? allSamples : []);
      if (validSamples.length >= 2) {
        const sorted = validSamples.slice().sort((a, b) => a - b);
        const mid = Math.floor(sorted.length / 2);
        const p50 = (sorted.length % 2 === 1) ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
        const meanVal = validSamples.reduce((acc, v) => acc + v, 0) / validSamples.length;
        nativeFps = Math.round(p50 * 10) / 10;
        if (!minFpsStr) minFpsStr = sorted[0].toFixed(1);
        if (!meanFpsStr) meanFpsStr = meanVal.toFixed(1);
        if (!samplesStr) samplesStr = String(validSamples.length);
      }
    }

    if (elFg.value === "on") {
      fgDetected = true;
      fgReason = "User selected FG was ON (2x Display). Dividing displayed FPS if needed.";
      if (!nativeFpsStr && !fgHudPairA && !fgHudPairB && displayedFps) nativeFps = Math.round((displayedFps / 2) * 10) / 10;
    } else if (elFg.value === "off") {
      fgDetected = false;
      fgReason = "User confirmed Frame Generation was OFF (Native).";
    } else if (!fgDetected) {
      const explicitFg = /FG_HUD\\s*=\\s*ON|Frame\\s+Generation\\s*(?:ON|enabled|2x)|Frame\\s+Interpolation|METALFX_FI\\s*=\\s*1|2x\\s+Display/i.test(raw);
      const ratioMismatch = (displayedFps && msCeiling && displayedFps > msCeiling * 1.35);
      if (explicitFg || ratioMismatch) {
        fgDetected = true;
        if (!nativeFpsStr && !medFpsStr && msCeiling) nativeFps = Math.round(msCeiling * 10) / 10;
        fgReason = explicitFg
          ? "Explicit Frame Generation / 2x HUD flag detected in log. Reporting real physical Native FPS only."
          : "Reported FPS (" + displayedFps.toFixed(1) + ") exceeds physical 1000/ms ceiling (" + msCeiling.toFixed(1) + " FPS), indicating Frame Gen inflation.";
      }
    }

    const workSetStr = firstMatch(raw, /working_set_gib\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i)
      || firstMatch(raw, /device\\s*[=:\\s]+([0-9]+(?:\\.[0-9]+)?)\\s*GiB/i)
      || firstMatch(raw, /of\\s+([0-9]+(?:\\.[0-9]+)?)\\s*GiB\\s+working\\s+set/i);
    const peakRamStr = firstMatch(raw, /(?:peak_ram_gib|wired_gib)\\s*[=:]\\s*([0-9]+(?:\\.[0-9]+)?)/i);
    const gpuErrStr = firstMatch(raw, /gpu_errors\\s*[=:]\\s*(\\d+)/i);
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
    if (minFpsStr) subParts.push("min " + minFpsStr);
    if (p5FpsStr) subParts.push("p5 " + p5FpsStr);
    if (p10FpsStr) subParts.push("p10 " + p10FpsStr);
    if (meanFpsStr) subParts.push("mean " + meanFpsStr);
    if (samplesStr) subParts.push(samplesStr + " samples");
    if (durStr) subParts.push(durStr);
    const msTxt = [gpuMs !== null ? ("GPU " + gpuMs + " ms") : "", frameMs !== null ? ("Frame " + frameMs + " ms") : ""].filter(Boolean).join(" / ") || "Not logged";

    document.getElementById("bn-card-fps").innerHTML =
      '<div class="bn-card-kicker">1. REAL NATIVE FPS &amp; ANTI-FRAME GEN CHECK</div>' +
      '<div class="bn-fps-hero"><span class="bn-fps-num">' + escHtml(fpsHead) + '</span><span class="bn-fps-unit">Native FPS</span></div>' +
      '<div class="bn-badge ' + (fgDetected ? "warn" : "ok") + '">' + (fgDetected ? "Frame Generation Detected / Suspected" : "Verified Native FPS") + '</div>' +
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

    const memSummary = (workSetStr ? (workSetStr + " / 11.84 GiB") : (peakRamStr ? (peakRamStr + " GiB peak") : "Not logged"));
    const errCount = gpuErrStr ? gpuErrStr : (hasPageFault ? "Page Fault" : "0");

    document.getElementById("bn-card-bottleneck").innerHTML =
      '<div class="bn-card-kicker">2. BOTTLENECK VERDICT &amp; AUDITED MAC COMPARISON</div>' +
      '<div class="bn-badge ' + verdictBadge.cls + '">' + escHtml(verdictBadge.label) + '</div>' +
      '<p class="bn-body">' + escHtml(verdictText) + '</p>' +
      '<div class="bn-kv">' +
        '<div class="bn-kv-box"><div class="bn-kv-lbl">Memory / Working Set</div><div class="bn-kv-val">' + escHtml(memSummary) + '</div></div>' +
        '<div class="bn-kv-box"><div class="bn-kv-lbl">GPU Errors</div><div class="bn-kv-val">' + escHtml(errCount) + '</div></div>' +
      '</div>' +
      '<div class="bn-card-kicker" style="margin-top:4px">AUDITED METALWATCH-VI RUNS (' + escHtml((fam || "all").toUpperCase()) + ')</div>' +
      '<div class="bn-ref-list">' + refHtml + '</div>';

    // Card 3: Matched Playbook & Guide Fixes
    const fixes = [];
    const addFix = (title, desc, href) => {
      if (!fixes.some((f) => f.href === href && f.title === title)) fixes.push({ title, desc, href });
    };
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
    if (/Rosetta|FEX|ARM64EC/i.test(raw)) {
      addFix("AOT, HW TSO & Post-Rosetta Blueprint", "Optimize Rosetta 2, FEX, and ARM64EC translation overhead.", "../playbook/guides/aot-hw-tso-post-rosetta/");
    }

    let fixesHtml = "";
    if (!fixes.length) {
      fixesHtml = '<div class="bn-badge ok">Zero critical errors detected in this log</div>' +
        '<p class="bn-body">Your log shows no critical GPU page faults, OOMs, or code-signing fallbacks. Browse the full Playbook for next-step optimizations.</p>' +
        '<a class="bn-fix-item" href="' + escHtml(localHref("../playbook/")) + '" data-umami-event="bench-playbook-jump"><span class="bn-fix-title">Open Apple Silicon Porting Playbook</span><span class="bn-fix-desc">Explore all 8 deep architectural blueprints and autonomous profiling commands.</span><span class="bn-fix-path">../playbook/</span></a>';
    } else {
      fixesHtml = '<div class="bn-fix-list">' + fixes.map((f) =>
        '<a class="bn-fix-item" href="' + escHtml(localHref(f.href)) + '" data-umami-event="bench-playbook-jump">' +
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
    const metricsLine = (nativeFps !== null ? (nativeFps.toFixed(1) + " native FPS") : "Native FPS n/a") +
      (msTxt !== "Not logged" ? (" (" + msTxt + ")") : "") +
      (durStr ? (", " + durStr) : "") +
      (fgDetected ? " [FG excluded]" : "");

    const rawSummary = [
      "Mac: " + chip + " (" + ramTxt + ") | Port: " + port + (commitVal ? (" [" + commitVal + "]") : ""),
      "Profile: " + profile + " | Scene: " + scene,
      "Performance: " + metricsLine + " | Memory: " + memSummary,
      "Verdict: " + verdictBadge.label + " (GPU errors: " + errCount + ")"
    ].join("\\n");
    const cleanSummary = scrubPrivacy(rawSummary);

    document.getElementById("bn-summary-pre").textContent = cleanSummary;
    elCopySum.onclick = () => copyText(cleanSummary, elCopySum, "Copy Clean Summary (Reddit / X / Discord)");

    const rtGuess = /BVH_BUILDER=0|RT\\s*skip/i.test(raw)
      ? "RT / BVH Disabled (e.g., BVH_BUILDER=0 or RT skip)"
      : (/BVH/i.test(raw) ? "Software BVH ON (default translated compute RT)" : "Stock defaults / Not sure");

    const params = new URLSearchParams({
      template: "benchmark_report.yml",
      title: "[Mac Test] " + port + " on " + chip + " / " + ramTxt + ": " + (nativeFps !== null ? (nativeFps.toFixed(1) + " native FPS") : scene),
      project: port,
      source_url: commitVal || "Public GitHub repo / launcher version",
      hardware: "Chip: " + chip + " | RAM: " + ramTxt,
      track: trackOpt,
      profile: profile,
      scene: scene,
      ray_tracing: rtGuess,
      metrics: metricsLine,
      visuals: firstMatch(raw, /res\\s*[:=]\\s*([^\\n|]+)/i) || "",
      notes: scrubPrivacy("Analyzed via MetalWatch /bench/: " + verdictBadge.label + " | Memory: " + memSummary + " | GPU errors: " + errCount)
    });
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
    } else {
      elIssueLink.setAttribute("target", "_blank");
      elIssueLink.setAttribute("aria-disabled", "false");
      elIssueLink.style.opacity = "";
      elIssueLink.style.cursor = "";
      elIssueLink.textContent = "Submit Verified Benchmark on GitHub ↗";
      elIssueLink.onclick = null;
      elIssueLink.href = "https://github.com/metalwatch-vi/metalwatch-vi.github.io/issues/new?" + params.toString();
    }

    elResults.hidden = false;
    elResults.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  if (elRun) elRun.addEventListener("click", runAnalysis);
})();
"""


def build_bench_html(meta, projects, mac_tests, site_root, css_ver, img_size):
    canonical = f"{site_root}/bench/"
    gh_url = f'https://github.com/{meta["repo_slug"]}'
    img_w, img_h = img_size
    analytics_tag = build_analytics_tag(meta)
    org_entity = _org_entity(site_root)

    page_title = "Apple Silicon FPS Log Analyzer & Benchmark Checker | MetalWatch VI"
    page_desc = "100% local Mac browser tool: drop your MacBox GDK, WinMac, or BareMetalVI log to check real Native FPS (anti-FG), match Playbook fixes & file a report."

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
            "It parses WinMac (score-bench.sh / play-logged.sh), MacBox GDK (metal frame summary / profile-harness.sh), BareMetalVI and Rustory VI (bench.sh), ScarlettMac (fps-report.py), and generic Apple Silicon FPS/ms logs.",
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
                _website_entity(site_root),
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
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=JetBrains+Mono:wght@500;600;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../style.css?v={css_ver}">
  <style>__BENCH_CSS__</style>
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
        <span class="pill hybrid">MacBox · WinMac · BareMetalVI · larp-macos</span>
      </div>
      <details class="pb-qs" style="margin-top:14px;margin-bottom:0">
        <summary>New here? Where to find your log &amp; Mac specs (10-second guide)</summary>
        <div class="bn-guide-grid">
          <div class="bn-guide-item"><strong>Americas Launcher MacOS</strong><code>~/AmericasLauncher/</code></div>
          <div class="bn-guide-item"><strong>WinMac</strong><code>bench-logs/&lt;name&gt;.log</code> or <code>score-bench.sh</code></div>
          <div class="bn-guide-item"><strong>MacBox GDK</strong><code>MACBOX_METAL_STATS=1</code> / <code>profile-harness.sh</code></div>
          <div class="bn-guide-item"><strong>BareMetalVI / Rustory VI</strong><code>tools/macos/bench.sh</code></div>
          <div class="bn-guide-item"><strong>ScarlettMac</strong><code>fps-report.py</code></div>
        </div>
        <div class="bn-cmd-row">
          <button type="button" id="bn-copy-specs" class="rc-btn" data-umami-event="bench-copy-specs">Copy Mac Specs Command</button>
          <code class="bn-cmd-preview">{html.escape(specs_cmd_display)}</code>
        </div>
      </details>
    </section>

    <section class="section-block" id="analyzer">
      <div class="overall-card" style="margin-top:0">
        <div class="micro-kicker">STEP 1 &amp; 2 · PASTE OR DROP YOUR LOG (OR TRY A DEMO)</div>
        <h2 class="sec-title" style="margin:6px 0 12px">Analyze Your Apple Silicon Benchmark Log</h2>
        <div class="bn-demo-row">
          <button type="button" class="rc-btn" data-demo="demo1" data-umami-event="bench-demo">Demo 1: WinMac 16 GB M5 (45m + Memory Cliff)</button>
          <button type="button" class="rc-btn" data-demo="demo2" data-umami-event="bench-demo">Demo 2: MacBox (FG Trap + GPU Page Fault + Unsigned Preloader)</button>
          <button type="button" class="rc-btn" data-demo="demo3" data-umami-event="bench-demo">Demo 3: BareMetalVI ARM64 (CPU-Bound Submit Lock)</button>
        </div>

        <div id="bn-drop" class="bn-drop" role="button" tabindex="0" aria-label="Drop .log or .txt file here or browse">
          Drop <code>.log</code> / <code>.txt</code> file here or <strong>Browse</strong> - read locally in browser, max 2 MB
          <input type="file" id="bn-file" accept=".log,.txt,.md,.csv" hidden>
        </div>

        <textarea id="bn-input" class="bn-textarea" placeholder="Paste your score-bench.sh, profile-harness.sh, metal frame summary, or bench.sh log here..."></textarea>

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
              <option value="on">FG was ON (2x Display)</option>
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
            </select>
          </div>
          <div class="bn-field bn-field-wide">
            <label for="bn-scene">Benchmark Scene / Workload</label>
            <select id="bn-scene" class="sort-select">
              <option value="Menus / Intro / Cutscene (non-gameplay)">Menus / Intro / Cutscene (non-gameplay)</option>
              <option value="Prologue - Cell / Corridor (light interior)">Prologue - Cell / Corridor (light interior)</option>
              <option value="Prologue - Interior / Rooftop / Street Chase (mixed)">Prologue - Interior / Rooftop / Street Chase (mixed)</option>
              <option value="Chapter 1 - Boat &amp; Water Sequence (GPU-heavy exterior)">Chapter 1 - Boat &amp; Water Sequence (GPU-heavy exterior)</option>
              <option value="Open World - Free Roam / Driving / City / Highway (heaviest)" selected>Open World - Free Roam / Driving / City / Highway (heaviest)</option>
              <option value="Automated Replay / Headless (e.g., fixed-camera / frame replay)">Automated Replay / Headless (e.g., fixed-camera / frame replay)</option>
            </select>
          </div>
          <div class="bn-field">
            <label for="bn-commit">Commit SHA / Launcher</label>
            <input id="bn-commit" class="sort-select" type="text" placeholder="Auto or e.g. c84f19a">
          </div>
        </div>

        <div class="bn-actions">
          <button type="button" id="bn-run" class="hero-cta glow" data-umami-event="bench-analyze">Analyze My Mac Log</button>
          <button type="button" id="bn-clear" class="hero-cta">Clear</button>
          <span id="bn-status" class="bn-status-msg" aria-live="polite"></span>
        </div>
      </div>

      <div id="bn-results" class="bn-results-grid" hidden>
        <article id="bn-card-fps" class="bn-card"></article>
        <article id="bn-card-bottleneck" class="bn-card"></article>
        <article id="bn-card-fixes" class="bn-card"></article>
        <article class="bn-card">
          <div class="bn-card-kicker">4. SHARE CLEAN SUMMARY OR SUBMIT VERIFIED BENCHMARK</div>
          <p class="bn-body">Privacy-scrubbed summary (auto-redacts <code>/Users/</code> paths, executable filenames, and IPv4 addresses):</p>
          <pre id="bn-summary-pre" class="bn-summary-pre"></pre>
          <div class="bn-share-btns">
            <button type="button" id="bn-copy-sum" class="hero-cta" data-umami-event="bench-copy-summary">Copy Clean Summary (Reddit / X / Discord)</button>
            <a id="bn-issue-link" class="hero-cta glow" href="#" target="_blank" rel="noopener noreferrer" data-umami-event="bench-submit-issue">Submit Verified Benchmark on GitHub ↗</a>
          </div>
        </article>
      </div>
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
        .replace("__BENCH_CSS__", BENCH_CSS)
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


def build_compare_html(meta, projects, mac_tests, ecosystem, site_root, css_ver, img_size):
    canonical = f"{site_root}/compare/"
    gh_url = f'https://github.com/{meta["repo_slug"]}'
    img_w, img_h = img_size
    analytics_tag = build_analytics_tag(meta)

    active = [p for p in projects if not p.get("archived")]
    by_id = {p["id"]: p for p in active}
    playable_active = sorted(
        [p for p in active if (p.get("scoring") or {}).get("playable")],
        key=lambda x: (0 if x.get("verification") == "Verified" else 1, -float(x["score"]), x["id"]),
    )
    fast_list = [p for p in playable_active if p["track"] == "fast_track"]
    native_list = [p for p in playable_active if p["track"] == "native"]
    fast_top = fast_list[0] if fast_list else (playable_active[0] if playable_active else active[0])
    native_top = native_list[0] if native_list else (playable_active[0] if playable_active else active[0])

    as_of_day = str(meta.get("last_updated_utc") or "")[:10]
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
        return f"{p['name']} ({float(p['score']):.1f}% {p['verification']})"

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

    matrix_rows = []
    for p in playable_active:
        stack_lbl, stack_cls = _exec_stack(p)
        ver_cls = "verified" if p.get("verification") == "Verified" else "warn"
        obs_txt = _best_observed(p)
        p_mw = compute_mw_score_v2(p, mac_tests, as_of_day=as_of_day)
        hub_slug = PORT_HUB_BY_PID.get(p["id"])
        hub_link = (
            f'<a class="mt-src" href="../ports/{hub_slug}/" data-umami-event="compare-to-port-hub" data-umami-event-hub="{hub_slug}">Deep Hub →</a>'
            if hub_slug else ""
        )
        matrix_rows.append(
            f'<tr>'
            f'<td><div class="cmp-port-cell">'
            f'<a class="hw-chip-name" href="../#proj-{html.escape(p["id"])}" style="text-decoration:none">{html.escape(p["name"])}</a>'
            f'<a class="mt-src" href="{html.escape(p["url"])}" target="_blank" rel="noopener noreferrer" data-umami-event="compare-outbound" data-umami-event-project="{html.escape(p["id"])}">{html.escape(repo_host_label(p.get("url")))}</a>'
            f'{hub_link}'
            f'</div></td>'
            f'<td><div class="cmp-score-cell"><strong class="cmp-score-num">{p_mw["score"]:.1f} ({html.escape(p_mw["grade"])})</strong>'
            f'<span style="font-family:var(--font-mono);font-size:0.73rem;color:var(--text-3)">PW {float(p["score"]):.1f}%</span>'
            f'<span class="pill {ver_cls} mt-pill">{html.escape(p["verification"])}</span></div></td>'
            f'<td><span class="pill {stack_cls} mt-pill">{html.escape(stack_lbl)}</span></td>'
            f'<td class="num-cell">{html.escape(project_ram_floor(p))}</td>'
            f'<td class="mt-fps"><div>{html.escape(obs_txt)}</div></td>'
            f'<td>{_launcher_cell(p)}</td>'
            f'</tr>'
        )
    matrix_html = "".join(matrix_rows)

    page_title = f"MacBox GDK vs WinMac vs BareMetalVI: {len(playable_active)} Mac Ports | MetalWatch VI"
    vodka_desc_bit = f"vodka-macos ({float(vodka_macos['score']):.1f}%), " if vodka_macos else ""
    if pick_24["id"] == pick_16["id"]:
        pick_desc_lead = f"{pick_24['name']} ({float(pick_24['score']):.1f}% 24 GB+ & 16 GB pick)"
    else:
        pick_desc_lead = f"{pick_24['name']} ({float(pick_24['score']):.1f}% 24 GB+ pick), {pick_16['name']} ({float(pick_16['score']):.1f}% 16 GB)"
    page_desc = (
        f"Compare {pick_desc_lead}, "
        f"{vodka_desc_bit}{pick_arm64['name']} ({float(pick_arm64['score']):.1f}% Pure ARM64) & {len(playable_active)} Apple Silicon ports (Native FPS only)."
    )
    org_entity = _org_entity(site_root)

    larp_txt = _pstat(larp) if larp else "larp-macos"
    vodka_txt = _pstat(vodka_macos) if vodka_macos else "vodka-macos"
    neon_txt = _pstat(neon) if neon else "NeonFrames"
    spec_m1 = _pstat(zverdvd) if zverdvd else (_pstat(forjavi) if forjavi else "ForjaVI")

    pick_16_flag = " with WINMAC_SET=16gb" if pick_16["id"] == "winmac-sahib453" else ""
    pick_16_warning = f"{AIR_16_WARNING} " if pick_16["id"] == "winmac-sahib453" else ""
    pick_16_card_detail = (
        'Build <code>3dda229</code> sustained 20-24 native FPS for 45 min on a base M5 with 16 GB '
        '(full run 14.0 mean / 16.3 median). '
        f'<strong>{html.escape(AIR_16_WARNING)}</strong>'
        if pick_16["id"] == "winmac-sahib453"
        else f'Selected by the unified Verified rubric ({html.escape(rec_16_reason)}).'
    )
    lch_16_card_detail = (
        f'Available via <a href="../#mac-launcher">{html.escape(lch_label)}</a> or standalone WinMac.app. {html.escape(AIR_16_WARNING)}'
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
            f"For 24 GB+ Fast Track setups, {pick_24['name']} leads on Verified stability at {float(pick_24['score']):.1f}% ({pick_24['verification']}). "
            f"For 16-18 GB Macs, {pick_16['name']} leads at {float(pick_16['score']):.1f}% ({pick_16['verification']}). {pick_16_warning}"
            f"For CrossArch testing, check {vodka_txt}. "
            f"For zero-Wine Pure ARM64 execution, {pick_arm64['name']} leads at {float(pick_arm64['score']):.1f}% ({pick_arm64['verification']}).",
        ),
        (
            "Should I pick Hybrid Direct Metal (MacBox GDK / WinMac) or Pure ARM64 (BareMetalVI)?",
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
            f"For 24 GB+ Fast Track, pick {lch_24['name']} ({float(lch_24['score']):.1f}% {lch_24['verification']}). "
            f"For 16-18 GB Macs, pick {lch_16['name']} ({float(lch_16['score']):.1f}% {lch_16['verification']}){pick_16_flag}. {pick_16_warning}"
            f"For CrossArch, pick {vodka_txt} (also available via standalone Vodka Launcher); for 4K HW RT, pick {larp_txt} (live on git.gtahub.st). "
            f"For a zero-Wine Pure ARM64 alternative (~9.4-9.6 GB wired RAM), pick {lch_arm64['name']} ({float(lch_arm64['score']):.1f}% {lch_arm64['verification']}).",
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
                _website_entity(site_root),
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
                            "name": f"{p['name']} ({float(p['score']):.1f}% {p['verification']})",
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
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=JetBrains+Mono:wght@500;600;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../style.css?v={css_ver}">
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
      <h1 class="hub-h1">MacBox GDK vs WinMac vs BareMetalVI: Which Mac Port Should You Pick?</h1>
      <p class="rc-summary" style="margin-bottom:16px">Compare all {len(playable_active)} active playable Apple Silicon builds side by side: execution stack, unified RAM floor, observed native FPS (no Frame Gen), and 1-click launcher support.</p>
      <div class="pill-row">
        <span class="pill native">{len(playable_active)} Active Playable Ports</span>
        <span class="pill">Native FPS Only · No Frame Gen</span>
        <span class="pill verified">Updated Live From Audited Benchmarks</span>
      </div>
      <div class="hero-pills" style="margin-bottom:0">
        <a class="hero-cta glow" href="../#mac-checker" data-umami-event="compare-checker">Check Your Mac (Chip + RAM) →</a>
        <a class="hero-cta" href="../16gb/" data-umami-event="compare-16gb">16 GB Survival Guide →</a>
        <a class="hero-cta" href="../bench/" data-umami-event="open-bench-tool">Analyze Your Log →</a>
        <a class="hero-cta" href="../ports/winmac/" data-umami-event="compare-to-port-hub" data-umami-event-hub="winmac">WinMac Hub →</a>
        <a class="hero-cta" href="../ports/macbox-gdk/" data-umami-event="compare-to-port-hub" data-umami-event-hub="macbox-gdk">MacBox GDK Hub →</a>
        <a class="hero-cta" href="../ports/baremetalvi/" data-umami-event="compare-to-port-hub" data-umami-event-hub="baremetalvi">BareMetalVI Hub →</a>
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

    <section class="section-block" id="matrix">
      <div class="sec-head"><div>
        <div class="micro-kicker">LIVE DATA FROM PORTWATCH RUBRIC &amp; AUDITED BENCHMARKS</div>
        <h2 class="sec-title">Full Side-by-Side Comparison ({len(playable_active)} Active Playable Ports)</h2>
      </div></div>
      <div class="hw-table-wrap">
        <table class="hw-table">
          <thead>
            <tr>
              <th>Port</th>
              <th>Score &amp; Status</th>
              <th>Execution Stack</th>
              <th>Practical RAM Floor</th>
              <th>Observed Native FPS &amp; Scene</th>
              <th>1-Click Launcher</th>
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



def build_fixes_html(meta, projects, mac_tests, ecosystem, playbook, site_root, css_ver, img_size):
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

    page_title = "Mac Crash, 16 GB OOM, Stutter & Save Fixes | MetalWatch VI"
    page_desc = (
        "Fix Apple Silicon (M1-M6) crashes, 16 GB OOM blur, Wine audio_client_timer 74% CPU stutter, "
        "fake Frame Gen FPS, Americas Launcher saves & HTTP 451 archived repos."
    )
    org_entity = _org_entity(site_root)

    archived_rows = []
    for p in archived_projs:
        is_native = p.get("track") == "native"
        track_lbl = "Native Metal" if is_native else "Fast Track"
        track_cls = "native" if is_native else "fast"
        if is_native:
            succ_html = (
                f'<a class="mt-src" href="../#proj-{html.escape(native_top["id"])}" data-umami-event="fixes-successor">'
                f'{html.escape(native_top["name"])} ({float(native_top["score"]):.1f}% Pure ARM64) →</a>'
            )
        else:
            succ_html = (
                f'<a class="mt-src" href="../#proj-{html.escape(macbox["id"])}" data-umami-event="fixes-successor">'
                f'{html.escape(macbox["name"])} (24 GB+ MacBox GDK)</a> · '
                f'<a class="mt-src" href="../#proj-{html.escape(winmac["id"])}" data-umami-event="fixes-successor">'
                f'{html.escape(winmac["name"])} (#1 / 16 GB) →</a>'
            )
        archived_rows.append(
            f'<tr>'
            f'<td><strong>{html.escape(p["name"])}</strong><div class="mt-prof"><code>{html.escape(p["repo"])}</code></div></td>'
            f'<td><span class="pill {track_cls} mt-pill">{html.escape(track_lbl)}</span></td>'
            f'<td><strong>{float(p.get("score") or 0.0):.1f}%</strong><div class="mt-prof">{html.escape(str(p.get("milestone") or "Archived"))}</div></td>'
            f'<td>{succ_html}</td>'
            f'</tr>'
        )
    archived_html = "".join(archived_rows)

    faq_items = [
        (
            "Why does MacBox GDK or WinMac crash or turn blurry on a 16 GB Mac?",
            f"16 GB Apple Silicon Macs hit a hard ~11.8 GiB UMA working set cliff under Wine + D3DMetal, causing mip-downscale texture blur or Mach VM OOM crashes. {AIR_16_WARNING} For other 16 GB Macs, test the WinMac Series S memory preset, or run zero-Wine Pure ARM64 {native_top['name']} at ~9.4 GiB wired memory. See /16gb/, /air-mod/, and /playbook/guides/mach-vm-uma/.",
            f'16 GB Apple Silicon Macs hit a hard <strong>~11.8 GiB UMA working set cliff</strong> under Wine + D3DMetal, causing mip-downscale texture blur or Mach VM OOM crashes. <strong>{html.escape(AIR_16_WARNING)}</strong> For other 16 GB Macs, test the WinMac Series S memory preset, or run zero-Wine Pure ARM64 <strong>{html.escape(native_top["name"])}</strong> at ~9.4 GiB wired memory. See the <a href="../16gb/">16 GB Survival Guide</a>, <a href="../air-mod/">Air Thermal Mod Guide</a>, and <a href="../playbook/guides/mach-vm-uma/">Mach VM &amp; UMA Blueprint</a>.',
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
            f"Early community repositories were archived, consolidated, or became unavailable as maintainers merged efforts into cleaner builds (and baghdady92usa/larp-macos moved from GitHub HTTP 451 to its live git.gtahub.st mirror). Active clean-room successors are {macbox['name']} ({float(macbox['score']):.1f}% MacBox GDK, 24 GB+), {winmac['name']} ({float(winmac['score']):.1f}% #1 / 16 GB), and {native_top['name']} ({float(native_top['score']):.1f}% Pure ARM64 Native Metal).",
            f'Early community repositories were archived, consolidated, or became unavailable as maintainers merged efforts into cleaner builds (and <code>baghdady92usa/larp-macos</code> moved from GitHub HTTP 451 to its live <code>git.gtahub.st</code> mirror). Active clean-room successors are <a href="../#proj-{html.escape(macbox["id"])}">{html.escape(macbox["name"])}</a> ({float(macbox["score"]):.1f}% MacBox GDK, 24 GB+), <a href="../#proj-{html.escape(winmac["id"])}">{html.escape(winmac["name"])}</a> ({float(winmac["score"]):.1f}% #1 / 16 GB), and <a href="../#proj-{html.escape(native_top["id"])}">{html.escape(native_top["name"])}</a> ({float(native_top["score"]):.1f}% Pure ARM64 Native Metal).',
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
                _website_entity(site_root),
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
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=JetBrains+Mono:wght@500;600;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../style.css?v={css_ver}">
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
        <a class="hero-cta glow" href="../bench/" data-umami-event="fixes-open-bench">Analyze Your Log in /bench/ →</a>
        <a class="hero-cta" href="../16gb/" data-umami-event="fixes-to-16gb">16 GB Survival Guide →</a>
        <a class="hero-cta" href="../compare/" data-umami-event="fixes-to-compare">Compare Active Ports →</a>
        <a class="hero-cta" href="../air-mod/" data-umami-event="fixes-to-air-mod">Air Thermal Mod →</a>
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
          <p class="pb-card-desc">Wine + D3DMetal world heaps exceed the ~11.8 GiB UMA working set cliff on 16 GB Macs, causing mip-downscale blur or swap stalls. <strong>{html.escape(AIR_16_WARNING)}</strong> Other options include {html.escape(winmac['name'])} (<code>WINMAC_SET=16gb</code> native Metal memory governor, optional FSR 4 v4.7 <code>#133 isDepthReversed</code> fix, <code>KEPT_MIPS_MB=320</code>) or Pure ARM64 <strong>{html.escape(native_top['name'])}</strong> (~9.4 GiB wired). Read the <a href="../16gb/">16 GB Guide</a>, <a href="../air-mod/">Air Thermal Mod</a>, and <a href="../playbook/guides/mach-vm-uma/">Mach VM &amp; UMA Blueprint</a>.</p>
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
          <p class="pb-card-desc">Interpolated Frame Gen inflates counters while hiding real Metal 3-drawable stalls. Drop any runtime log into <a href="../bench/" data-umami-event="fixes-open-bench">/bench/ Log Analyzer</a> (100% local, zero upload) to strip fake FPS and check the <a href="../playbook/guides/darwin-io-tdp-runtime/">Darwin I/O &amp; TDP Runtime Blueprint</a>.</p>
        </article>
        <article class="pb-card">
          <div class="pb-card-head">
            <h3 class="pb-card-title">5. Switching Saves &amp; Runners in {html.escape(lch_label)}</h3>
            <span class="pb-card-meta">Prefix Save Picker</span>
          </div>
          <p class="pb-card-desc">Use <a href="../compare/#americas-launcher">{html.escape(lch_label)}</a> built-in Save page to detect and switch MacBox GDK and WinMac prefix folders cleanly without losing progress. See <a href="../#mac-launcher">Americas Launcher MacOS setup</a> for runner selection and <code>settings.ini</code> presets.</p>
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


def build_air_mod_html(meta, projects, mac_tests, ecosystem, site_root, css_ver, img_size):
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

    page_title = "MacBook Air M4 and M5 Thermal Pad Mod | MetalWatch VI"
    page_desc = (
        "Compare thermal pads for the M4 and M5 MacBook Air. Check placement diagrams, "
        "reported temperature changes and the risks of modifying the case."
    )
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
            "Does the thermal pad mod fit 16 GB, 24 GB, and 32 GB MacBook Air M4 & M5 identically?",
            "Check your specific model. Unified Memory (16 GB, 24 GB, 32 GB) sits directly on the Apple Silicon package. Internal layout, bottom cover clearance, and the 1.0 mm pad thickness are expected to be similar across RAM tiers for M4 (A3240/A3241) and M5 (A3449/A3448). Note that no 18 GB MacBook Air exists; 18 GB was M3 Pro only.",
            "Check your specific model. Unified Memory (16 GB, 24 GB, 32 GB) sits directly on the Apple Silicon package. Internal layout, bottom cover clearance, and the <strong>1.0 mm pad thickness</strong> are expected to be similar across RAM tiers for M4 (A3240/A3241) and M5 (A3449/A3448). (Note: no 18 GB MacBook Air exists; 18 GB was M3 Pro only.)",
        ),
        (
            "Should I buy 1.0 mm or 1.5 mm thermal pads for M4 and M5 MacBook Air?",
            "Buy 1.0 mm soft pads such as Arctic TP-3 (55 Shore 00) for M4 and M5 MacBook Airs. The goal is minimal cover pressure with a soft 1.0 mm pad. Stiff 1.5 mm to 2.0 mm pads can stress the thin bottom plate and perimeter clips.",
            "Buy <strong>1.0 mm soft pads</strong> such as <strong>Arctic TP-3</strong> (55 Shore 00) for M4 and M5 MacBook Airs. The goal is minimal cover pressure with a soft 1.0 mm pad. Stiff 1.5-2.0 mm pads can stress the thin bottom plate and perimeter clips.",
        ),
        (
            "How much real FPS and wattage improvement do I get in VI / Leonida and heavy games?",
            f"Pad-only mods triple peak GPU run time (~5 min to ~15 min, Max Tech) and lift M5 13-inch early sustained wattage from ~7 W to ~12 W (+71% watts, +21.7% Cinebench 2026). With light airflow or an open desk stand, M4/M5 Airs hold 19-22.5 W (+32% sustained on M5 15-inch). On fanless M5 Air 16 GB, audited tests show both sides honestly: earlier Self-reported MetalWatch #23 logged ~8-10 native FPS (~100 ms, commit/res unspecified), while newer Verified mt-121 (WinMac #201, {mt_121_ref}) logged {mt_121_fps} med real FPS (14-20 range, 330 s A/B, 0 leaks), versus 15.8-19.0 real FPS on an actively cooled M4 10c 16 GB Mac mini ({winmac['name']} #42).",
            f'Pad-only mods triple peak GPU run time (~5 min to ~15 min, Max Tech) and lift M5 13-inch early sustained wattage from ~7 W to ~12 W (+71% watts, +21.7% Cinebench 2026). With light airflow or an open desk stand, M4/M5 Airs hold 19-22.5 W (+32% sustained on M5 15-inch). On fanless M5 Air 16 GB, audited tests show both sides honestly: earlier Self-reported <code>#23</code> (<code>mt-105</code>) logged ~8-10 native FPS (~100 ms, commit/res unspecified), while newer Verified <code>mt-121</code> (WinMac <code>#201</code>, {html.escape(mt_121_ref)}) logged {html.escape(mt_121_fps)} med real FPS (14-20 range, 330 s A/B, 0 leaks), versus 15.8-19.0 real FPS on an actively cooled M4 10c 16 GB Mac mini (<strong>{html.escape(winmac["name"])}</strong> <code>#42</code>).',
        ),
        (
            "Does the thermal pad mod overheat or damage the MacBook Air battery?",
            "Under normal and video workloads, the thermal pad spreads heat into the aluminum bottom lid and keeps the chassis cooler. Under a 30-minute fanless synthetic max load, johnfintech's 6-sensor M5 telemetry showed +1.7 C peak battery delta vs stock, while pairing the pad with light desk airflow dropped battery temps to 39.1 C (-1.8 C below stock). Always use a hard desk under heavy gaming load and enable macOS 80% Charge Limit so battery charging heat does not stack with GPU load.",
            "Under normal and video workloads, spreading heat into the aluminum bottom lid keeps peak localized hotspots lower. Under a 30-minute fanless synthetic max load, johnfintech's 6-sensor M5 telemetry showed +1.7 C peak battery delta vs stock, while pairing the pad with light desk airflow dropped battery temps to 39.1 C (-1.8 C below stock). Use a hard desk under heavy load and enable macOS <strong>80% Charge Limit</strong> so charging heat does not stack with GPU load.",
        ),
        (
            "Why doesn't Honeywell PTM7950 work alone for the MacBook Air thermal mod?",
            "Honeywell PTM7950 is a 0.25 mm phase-change material designed to replace paste between two clamped metal surfaces under screw pressure. Inside a MacBook Air, the gap between the SoC EMI shield and the bottom cover is 1.0 to 1.5 mm of empty air, so a 0.25 mm sheet never touches the bottom lid.",
            "Honeywell PTM7950 is a 0.25 mm phase-change material built to replace paste between two clamped metal surfaces under screw pressure. Inside a MacBook Air, the gap between the SoC EMI shield and the bottom cover is <strong>1.0-1.5 mm of empty air</strong>, so a 0.25 mm sheet never touches the bottom lid.",
        ),
        (
            "Is the mod reversible, and does opening the bottom lid void my warranty?",
            "The pad can usually be removed without glue or soldering, but removal may leave residue. Check the service terms for your Mac before opening it.",
            "The pad can usually be removed without glue or soldering, but removal may leave residue. Check the service terms for your Mac before opening it.",
        ),
    ]

    jsonld = json.dumps(
        {
            "@context": "https://schema.org",
            "@graph": [
                _website_entity(site_root),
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
                    "@type": "HowTo",
                    "name": "How to Install a 1.0 mm Thermal Pad Mod on MacBook Air M4 & M5 (13-inch & 15-inch)",
                    "description": page_desc,
                    "totalTime": "PT10M",
                    "estimatedCost": {"@type": "MonetaryAmount", "currency": "USD", "value": "12"},
                    "supply": [
                        {"@type": "HowToSupply", "name": "Arctic TP-3 1.0 mm (100x100 mm) non-conductive thermal pad"}
                    ],
                    "tool": [
                        {"@type": "HowToTool", "name": "Pentalobe P5 (1.2 mm) precision driver"},
                        {"@type": "HowToTool", "name": "Suction cup"},
                        {"@type": "HowToTool", "name": "Plastic opening pick"},
                        {"@type": "HowToTool", "name": "Scissors"},
                    ],
                    "step": [
                        {"@type": "HowToStep", "position": idx, "name": st_title, "text": st_desc}
                        for idx, (_num, st_title, st_desc) in enumerate(step_items, 1)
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
    .am-kpi-num{font-family:var(--font-mono);font-size:clamp(1.35rem,2.4vw,1.9rem);font-weight:800;line-height:1.1;background:var(--grad);-webkit-background-clip:text;background-clip:text;color:transparent;margin-bottom:6px}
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
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=JetBrains+Mono:wght@500;600;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../style.css?v={css_ver}">{scoped_css}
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
      <h1 class="hub-h1">Unlock Your MacBook Air M4 &amp; M5: The $10 Thermal Pad Mod for VI / Leonida</h1>
      <p class="rc-summary" style="margin-bottom:16px">Your fanless M4 or M5 MacBook Air carries the exact same Apple Silicon GPU architecture as an actively cooled Mac mini or MacBook Pro, yet Apple leaves a 1.0-1.5 mm insulating air gap between the chip shield and the aluminum bottom lid. A soft 1.0 mm pad can move heat into the bottom cover. The fit and sustained performance vary by model and workload.</p>
      <div class="pill-row">
        <span class="pill native">M4 &amp; M5 (13&quot; &amp; 15&quot;)</span>
        <span class="pill verified">16 GB, 24 GB &amp; 32 GB</span>
        <span class="pill">Reversible DIY mod</span>
        <span class="pill">~$10-$12 USD</span>
      </div>
      <div class="am-kpi-grid">
        <article class="am-kpi-card">
          <div class="am-kpi-num">~3x</div>
          <div class="am-kpi-lbl">Longer Peak GPU Window</div>
          <div class="am-kpi-sub">Delays 108 C throttle from 28 s to 83 s and triples peak GPU run time (~5 -&gt; ~15 min, Max Tech)</div>
        </article>
        <article class="am-kpi-card">
          <div class="am-kpi-num">+15% to +21.7%</div>
          <div class="am-kpi-lbl">Pad-Only Speed Jump</div>
          <div class="am-kpi-sub">M5 13-inch jumps ~7 W -&gt; ~12 W (+71% watts, +21.7% Cinebench 2026); M5 15-inch +15.1% at 10 min; up to +32% with light airflow</div>
        </article>
        <article class="am-kpi-card">
          <div class="am-kpi-num">10 Min · ~$10</div>
          <div class="am-kpi-lbl">4 Screws · Zero Bulge</div>
          <div class="am-kpi-sub">One 1.0 mm Arctic TP-3 sheet seats flush on M4 &amp; M5 (16/24/32 GB) with no fans, stands, or glue</div>
        </article>
      </div>
      <div class="am-quickbuy">
        <div class="am-quickbuy-title">The 10-Second Recipe (M4 &amp; M5, 13&quot; &amp; 15&quot;, 16 / 24 / 32 GB):</div>
        <p>1) Buy one 100x100 mm sheet of <strong>Arctic TP-3 (1.0 mm, ~$10-$12)</strong> + an $8 P5 (1.2 mm) driver kit. 2) Remove 4 bottom screws. 3) Lay a 1.0 mm cut square gently over the black SoC shield (never 1.5 mm on M4/M5). 4) Close the lid flush. Done in 10 minutes.</p>
      </div>
      <div class="hero-pills" style="margin-bottom:0">
        <a class="hero-cta glow" href="#install" data-umami-event="air-mod-jump-install">Jump to 10-Min Install ↓</a>
        <a class="hero-cta" href="#benchmarks" data-umami-event="air-mod-jump-bench">See Measured Charts ↓</a>
        <a class="hero-cta" href="../16gb/" data-umami-event="air-mod-to-16gb">16 GB Survival Guide →</a>
      </div>
      <div class="am-callout">
        <div class="am-callout-title">Why This Matters Specifically for VI / Leonida on 16 GB &amp; 24 GB Airs</div>
        <p>Our own {total_tests} audited Mac benchmarks show the full picture without cherry-picking: an actively cooled Mac mini M4 10c / 16 GB holds 15.8-19.0 real FPS at 480p-&gt;720p (52 ms GPU, 0 errors on <strong>{html.escape(winmac['name'])}</strong> <code>#42</code>). On a fanless MacBook Air M5 16 GB, an earlier Self-reported run via Americas Launcher v2.2.6 dropped to ~8-10 real FPS (~100 ms, commit and resolution unspecified, <code>#23</code> / <code>mt-105</code>), whereas a newer Verified 330 s A/B run on <strong>{html.escape(winmac['name'])}</strong> {html.escape(mt_121_ref)} reached {html.escape(mt_121_fps)} median real FPS (15.7 with governor ON, 14-20 range, 0 leaks, <code>mt-121</code> / WinMac <code>#201</code>). Newer WinMac optimizations help short runs substantially, while bridging the internal air gap still lifts the passive 8-9 W ceiling for long sustained sessions.</p>
      </div>
    </section>

    <section class="section-block" id="benchmarks">
      <div class="sec-head"><div>
        <div class="micro-kicker">MEASURED BEFORE VS AFTER</div>
        <h2 class="sec-title">Why One $10 Thermal Sheet Unlocks Hidden Speed</h2>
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
        <button class="am-tab active" type="button" role="tab" aria-selected="true" data-target="am-panel-m45" data-umami-event="air-mod-model-tab">M4 &amp; M5 (13&quot; &amp; 15&quot; · Best ROI)</button>
        <button class="am-tab" type="button" role="tab" aria-selected="false" data-target="am-panel-m23" data-umami-event="air-mod-model-tab">M2 &amp; M3 (13&quot; &amp; 15&quot;)</button>
        <button class="am-tab" type="button" role="tab" aria-selected="false" data-target="am-panel-m1" data-umami-event="air-mod-model-tab">M1 (13&quot; Wedge A2337)</button>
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
          <p><strong>{html.escape(AIR_16_WARNING)}</strong> For other 16 GB models, test {html.escape(winmac['name'])} with <code>WINMAC_SET=16gb</code> (native Metal memory governor), <code>RAYS=0</code>, optional FSR 4 v4.7 M1-M6 defaults, and <code>WINMAC_OUTPUT=1280x720</code> (480p-&gt;720p) and check usage against the ~11.8 GiB working set. Also test macOS Game Mode ON vs OFF (some M4 testers saw Game Mode trigger premature throttling). See <a href="../16gb/" data-umami-event="air-mod-to-16gb">16 GB Guide</a> and <a href="../bench/" data-umami-event="air-mod-to-bench">/bench/ Log Analyzer</a>.</p>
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
        "stack_label": "Hybrid Direct Metal (Rosetta 2 + Wine + native Metal backend, zero D3DMetal)",
        "ram_guidance": "16 GB tuned minimum · 24 GB+ Series S · 32-48+ GB Series X and 4K RT. " + AIR_16_WARNING,
        "launcher_note": "Supported via Americas Launcher MacOS (1-click) AND the official standalone WinMac.app SwiftUI launcher (zero bundled title shaders, native Metal ray queries).",
        "blueprints": ("mach-vm-uma", "shaders-air-agx", "rt-bvh-metalfx-denoised", "tbdr-pass-fusion"),
        "keywords": ["WinMac", "sahib453/WinMac", "WinMac.app", "WINMAC_SET=16gb", "Apple Silicon", "macOS", "Native Metal", "Direct Metal", "Native FPS"],
        "crumb": "WinMac (sahib453)",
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
)


PORT_HUB_BY_PID = {pid: hub["slug"] for hub in FLAGSHIP_PORT_HUBS for pid in hub["project_ids"]}


def build_port_hub_html(hub, meta, projects, mac_tests, ecosystem, playbook, site_root, css_ver, img_size):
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
    p_mw = compute_mw_score_v2(primary, mac_tests, as_of_day=as_of_day)
    winmac_alert_html = render_active_16gb_alert_html(asset_prefix="../../") if slug == "winmac" else ""
    primary_short = str(primary.get("summary_short") or primary.get("milestone") or "")
    primary_full = str(primary.get("summary") or "")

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
    tests_16 = [r for r in hub_tests if matches_ram_bucket(r.get("ram_gb"), "16")]
    best_16 = next((r for r in tests_16 if r["status"] == "Verified" and not is_regression(r)), None)

    launchers = (ecosystem or {}).get("launchers") or []
    americas_lch = next((l for l in launchers if l and l.get("id") == "americas-launcher-macos"), None)
    winmac_lch = next((l for l in launchers if l and l.get("id") == "winmac-launcher-macos"), None)
    americas_ver = str((americas_lch or {}).get("version") or "").strip()
    winmac_ver = str((winmac_lch or {}).get("version") or "").strip()
    americas_lbl = f"Americas Launcher MacOS {americas_ver}".strip() if americas_ver else "Americas Launcher MacOS"
    winmac_lbl = f"WinMac.app {winmac_ver}".strip() if winmac_ver else "WinMac.app"

    page_title = f"{hub['short']} Benchmarks and Setup for Mac | MetalWatch VI"

    best_mt_txt = (
        f"{best_mt['fps_label']} on {best_mt['mac']} ({int(best_mt['ram_gb'])} GB, {best_mt['status']})"
        if best_mt else "no audited runs yet"
    )
    best_16_txt = (
        f"{best_16['fps_label']} on {best_16['mac']} ({int(best_16['ram_gb'])} GB, {best_16['status']})"
        if best_16 else "no audited <=18 GB runs logged yet"
    )
    page_desc = (
        f"Explore {len(hub_tests)} {hub['short']} benchmarks on Apple Silicon. "
        f"Compare native FPS, RAM requirements, setup options and the {p_score:.1f}% {p_ver} score."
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
        overview_cards.append(
            f'<article class="pb-card">'
            f'<div class="pb-card-head">'
            f'<h3 class="pb-card-title">{html.escape(p["name"])}</h3>'
            f'<span class="pill {ver_cls} mt-pill">{float(p["score"]):.1f}% · {html.escape(p["verification"])}</span>'
            f'</div>'
            f'<p class="pb-card-desc"><strong>{html.escape(str(p.get("milestone") or ""))}</strong></p>'
            f'<p class="pb-card-desc" style="font-family:var(--font-mono);font-size:0.78rem;color:var(--text-3)">{html.escape(_score_formula(p))}</p>'
            f'<p class="pb-card-desc" style="font-size:0.82rem;color:var(--text-3)">{html.escape(str(p.get("stats_line") or ""))}</p>'
            f'{works_block}'
            f'{block_block}'
            f'<div style="margin-top:10px;display:flex;flex-wrap:wrap;gap:10px;font-size:0.84rem">'
            f'<a class="mt-src" href="../../#proj-{html.escape(p["id"])}">Tracker Card →</a>'
            f'<a class="mt-src" href="{html.escape(p["url"])}" target="_blank" rel="noopener noreferrer" data-umami-event="port-hub-outbound" data-umami-event-hub="{slug}" data-umami-event-project="{html.escape(p["id"])}">{html.escape(repo_host_label(p.get("url")))}</a>'
            f'</div>'
            f'</article>'
        )
    tracked_lch_card_txt = (
        f"Tracked launcher versions: {americas_lbl} · {winmac_lbl}."
        if slug == "winmac"
        else f"Tracked launcher version: {americas_lbl}."
    )
    tracked_lch_faq_txt = (
        f"Tracked launcher versions: {americas_lbl} and {winmac_lbl}."
        if slug == "winmac"
        else f"Tracked launcher version: {americas_lbl}."
    )
    launcher_card = (
        f'<article class="pb-card">'
        f'<div class="pb-card-head">'
        f'<h3 class="pb-card-title">RAM Floor &amp; 1-Click Launcher Setup</h3>'
        f'<span class="pill mt-pill">Setup</span>'
        f'</div>'
        f'<p class="pb-card-desc"><strong>RAM guidance:</strong> {html.escape(hub["ram_guidance"])}</p>'
        f'<p class="pb-card-desc"><strong>Launcher support:</strong> {html.escape(hub["launcher_note"])}</p>'
        f'<p class="pb-card-desc" style="font-size:0.82rem;color:var(--text-3)">{html.escape(tracked_lch_card_txt)}</p>'
        f'<div style="margin-top:10px;display:flex;flex-wrap:wrap;gap:10px;font-size:0.84rem">'
        f'<a class="mt-src" href="../../#mac-launcher">Launcher Guide →</a>'
        f'<a class="mt-src" href="../../16gb/" data-umami-event="port-hub-16gb" data-umami-event-hub="{slug}">16 GB Guide →</a>'
        f'</div>'
        f'</article>'
    )
    overview_html = "".join(overview_cards) + launcher_card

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
            f'{"Native Metal" if r["track"] == "native" else ("Wine + Direct Metal" if r["track"] == "hybrid" else "Wine + D3DMetal")}</span></td>'
            f'<td class="mt-fps"><div>{html.escape(r["fps_label"])}</div><div class="mt-prof">{html.escape(r["profile"])}</div></td>'
            f'<td><span class="pill {"verified" if r["status"] == "Verified" else "warn"} mt-pill">{html.escape(r["status"])}</span></td>'
            f'<td class="mt-notes"><div class="mt-note-txt" role="button" tabindex="0" aria-expanded="false" title="Click to expand/collapse">{html.escape(r["notes"])}</div><button type="button" class="mt-note-btn" aria-expanded="false" data-more="Show note +" data-less="Hide note -">Show note +</button></td>'
            f'<td><a class="mt-src" href="{html.escape(r["source_url"])}" target="_blank" rel="noopener noreferrer" data-umami-event="port-hub-outbound" data-umami-event-hub="{slug}">{html.escape(r["source_label"])} ↗</a></td>'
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
    faq_items = [
        (
            f"What is {hub['title_name']}'s current compatibility score on Apple Silicon?",
            f"The primary tracked build ({primary['name']}) is scored at {p_score:.1f}% ({p_ver}) under the MetalWatch VI 0-50-100 rubric. "
            f"Across this hub, {len(hub_tests)} community runs are audited ({len(verified_tests)} Verified, native FPS only, zero Frame Gen).",
        ),
        (
            f"What is the highest observed native FPS for {hub['short']}?",
            f"The best audited run is {best_mt_txt}. All MetalWatch VI headline numbers report native rendered frames only without interpolation or Frame Gen.",
        ),
        (
            f"How much unified RAM does {hub['short']} need on macOS?",
            f"{hub['ram_guidance']} Best audited <=18 GB run for this hub: {best_16_txt}.",
        ),
        (
            f"How do I install {hub['short']} and what are the closest alternatives?",
            f"{hub['launcher_note']} {tracked_lch_faq_txt} "
            f"Compare sibling flagship hubs: {other_hubs_txt}.",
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
                _website_entity(site_root),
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
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../../style.css?v={css_ver}">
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
      <p class="rc-summary" style="margin-bottom:16px">{html.escape(primary_short)}</p>
      <div class="pill-row">
        <span class="pill {'verified' if p_ver == 'Verified' else 'warn'}">MW {p_mw["score"]:.1f} · Grade {html.escape(p_mw["grade"])}</span>
        <span class="pill">PortWatch {p_score:.1f}% {html.escape(p_ver)}</span>
        <span class="pill">{html.escape(hub["stack_label"])}</span>
        <span class="pill native">{len(hub_tests)} Audited Runs</span>
        <span class="pill verified">{len(verified_tests)} Verified</span>
      </div>
      <div class="hero-pills" style="margin-bottom:0">
        <a class="hero-cta glow" href="../../#proj-{html.escape(primary['id'])}">Full Tracker Card →</a>
        <a class="hero-cta" href="../../compare/" data-umami-event="port-hub-compare" data-umami-event-hub="{slug}">Compare All Ports →</a>
        <a class="hero-cta" href="../../16gb/" data-umami-event="port-hub-16gb" data-umami-event-hub="{slug}">16 GB Guide →</a>
        <a class="hero-cta" href="../../bench/" data-umami-event="open-bench-tool">Analyze Your Log →</a>
        <a class="hero-cta" href="{bench_issue}" target="_blank" rel="noopener noreferrer" data-umami-event="submit-benchmark" data-umami-event-hub="{slug}">Submit Benchmark</a>
      </div>
    </section>

    {winmac_alert_html}

    <section class="section-block" id="overview">
      <div class="sec-head"><div>
        <div class="micro-kicker">LIVE TRACKER BREAKDOWN · MW-SCORE v2.0 &amp; PORTWATCH PARITY</div>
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
          <thead><tr>
            <th scope="col">Chip Family</th>
            <th scope="col">Audited Runs</th>
            <th scope="col">Verified Runs</th>
            <th scope="col">Best Observed Native FPS</th>
            <th scope="col">RAM &amp; Proof</th>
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
          <thead><tr>
            <th scope="col">Mac / Chip</th><th scope="col">RAM</th><th scope="col">Project</th><th scope="col">Stack</th>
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
  <script>{FILE_LINKS_JS}{NOTE_TOGGLE_JS}</script>
</body>
</html>
"""


def build_404_html(meta, css_ver):
    gh_url = f'https://github.com/{meta["repo_slug"]}'
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <base href="./">
  <script>if (/^https?:$/.test(location.protocol)) document.querySelector('base').href = '/';</script>
  <title>404 - Page Not Found | MetalWatch VI</title>
  <meta name="description" content="Page not found on MetalWatch VI. Jump back to the Apple Silicon VI compatibility tracker, benchmarks, port comparison, fixes, or MacBook Air thermal mod guide.">
  <meta name="robots" content="noindex, follow">
  <meta name="theme-color" content="#0a0a10">
  <meta name="application-name" content="MetalWatch VI">
  <link rel="icon" href="./favicon.ico?v=2" sizes="48x48">
  <link rel="icon" type="image/svg+xml" href="./assets/favicon.svg?v=2">
  <link rel="icon" type="image/png" sizes="48x48" href="./assets/favicon-48.png?v=2">
  <link rel="icon" type="image/png" sizes="96x96" href="./assets/favicon-96.png?v=2">
  <link rel="icon" type="image/png" sizes="192x192" href="./assets/favicon-192.png?v=2">
  <link rel="apple-touch-icon" sizes="180x180" href="./assets/apple-touch-icon.png?v=2">
  <link rel="stylesheet" href="./style.css?v={css_ver}">
  <script>try{{if(localStorage.getItem('mw-theme')==='light')document.documentElement.setAttribute('data-theme','light');}}catch(_){{}}</script>{build_analytics_tag(meta)}
</head>
<body>
  <main class="container" style="min-height:86vh;display:flex;align-items:center;justify-content:center;padding:48px 24px">
    <div class="overall-card" style="margin-top:0;max-width:650px;width:100%;text-align:center">
      <div class="micro-kicker">HTTP 404 · ROUTE NOT FOUND</div>
      <h1 class="giant-pct" style="margin:6px auto 12px">404</h1>
      <p class="rc-summary" style="margin-bottom:22px">This MetalWatch-VI URL does not exist. Jump to any localized Apple Silicon tracker edition or audited benchmark section:</p>
      <div class="hero-pills" style="justify-content:center;margin-bottom:14px">
        <a class="hero-cta glow" href="./" data-umami-event="404-recovery">English (/)</a>
        <a class="hero-cta" href="./es/" data-umami-event="404-recovery">Español (/es/)</a>
        <a class="hero-cta" href="./fr/" data-umami-event="404-recovery">Français (/fr/)</a>
        <a class="hero-cta" href="./de/" data-umami-event="404-recovery">Deutsch (/de/)</a>
        <a class="hero-cta" href="./pt/" data-umami-event="404-recovery">Português (/pt/)</a>
      </div>
      <div class="hero-pills" style="justify-content:center;margin-bottom:0">
        <a class="pinned-chip" href="./#native-race" data-umami-event="404-recovery">Native Metal Race</a>
        <a class="pinned-chip" href="./#mac-tests" data-umami-event="404-recovery">Tested on Mac (M1–M6)</a>
        <a class="pinned-chip" href="./compare/" data-umami-event="404-recovery">Compare Ports</a>
        <a class="pinned-chip" href="./16gb/" data-umami-event="404-recovery">16 GB Guide</a>
        <a class="pinned-chip" href="./fixes/" data-umami-event="404-recovery">Fixes</a>
        <a class="pinned-chip" href="./air-mod/" data-umami-event="404-recovery">Air Mod</a>
        <a class="pinned-chip" href="./m1/" data-umami-event="404-recovery">M1</a>
        <a class="pinned-chip" href="./m2/" data-umami-event="404-recovery">M2</a>
        <a class="pinned-chip" href="./m3/" data-umami-event="404-recovery">M3</a>
        <a class="pinned-chip" href="./m4/" data-umami-event="404-recovery">M4</a>
        <a class="pinned-chip" href="./m5/" data-umami-event="404-recovery">M5</a>
        <a class="pinned-chip" href="./m6/" data-umami-event="404-recovery">M6</a>
        <a class="pinned-chip" href="./playbook/" data-umami-event="404-recovery">Playbook</a>
        <a class="pinned-chip" href="./bench/" data-umami-event="404-recovery">Log Analyzer</a>
        <a class="pinned-chip" href="./#hardware" data-umami-event="404-recovery">Hardware Matrix</a>
        <a class="pinned-chip" href="{gh_url}" target="_blank" rel="noopener noreferrer" data-umami-event="404-recovery">GitHub ↗</a>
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


def build_guide_html(guide, md_text, all_guides, playbook, meta, site_root, css_ver, img_size):
    slug = guide["slug"]
    pm = playbook["meta"]
    canonical = f"{site_root}/playbook/guides/{slug}/"
    raw_md_url = f"{site_root}/playbook/guides/{slug}.md"
    curl_cmd = f"curl -sL {raw_md_url}"
    gh_url = f'https://github.com/{meta["repo_slug"]}'
    img_w, img_h = img_size
    analytics_tag = build_analytics_tag(meta)

    body_html, toc_entries = render_guide_markdown(md_text)
    page_title = guide.get("seo_title") or f"{guide['title']} | MetalWatch VI"
    page_desc = guide.get("seo_description") or guide["summary"]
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
            f'<a class="hero-cta" href="../{html.escape(sg["slug"])}.md" target="_blank" rel="noopener noreferrer" data-umami-event="blueprint-raw-md" data-umami-event-slug="{html.escape(sg["slug"])}">Raw .md ↗</a>'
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
                _website_entity(site_root),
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
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=JetBrains+Mono:wght@500;600;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../../../style.css?v={css_ver}">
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
        <a class="icon-btn" href="../{html.escape(slug)}.md" target="_blank" rel="noopener noreferrer" data-umami-event="blueprint-raw-md" data-umami-event-slug="{html.escape(slug)}">{html.escape(slug)}.md ↗</a>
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
          <button type="button" id="pb-copy-md" class="hero-cta glow" style="cursor:pointer" data-umami-event="blueprint-copy-md" data-umami-event-slug="{html.escape(slug)}">Copy Blueprint (.md)</button>
          <a class="hero-cta" href="../{html.escape(slug)}.md" target="_blank" rel="noopener noreferrer" data-umami-event="blueprint-raw-md" data-umami-event-slug="{html.escape(slug)}">Open Raw .md ↗</a>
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
        <a href="../{html.escape(slug)}.md">{html.escape(slug)}.md</a>
        <a href="../../../llms.txt">llms.txt</a>
        <a href="{gh_url}" target="_blank" rel="noopener noreferrer">GitHub</a>
      </div>
    </div>
  </footer>
  <script>
  (function(){{
    function mwTrack(name, props) {{
      try {{
        if (window.umami && typeof window.umami.track === 'function') {{
          if (props) window.umami.track(name, props);
          else window.umami.track(name);
        }}
      }} catch (_) {{}}
    }}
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
    "|`Apple7`|M1|No HW RT, no mesh ICB, 1,024 mesh TGs, no 64-bit atomics, no compute forward progress|",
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
        ids = row["ids"][:5] if compact else row["ids"]
        lines.append(md_row(row["symptom"], guide, ", ".join(ids)))

    guides = playbook["guides"]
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


def build_playbook_html(playbook, playbook_index_md, meta, site_root, css_ver, img_size):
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

    page_title = f"Apple Silicon Metal Porting Playbook ({pm['version']}) | MetalWatch VI"
    page_desc = (
        f"How to hit 30 FPS on Apple Silicon (M1-M6): {len(patterns)} verified Metal 3/4 patterns, "
        f"{len(traps)} Darwin traps, {len(dead_ends)} dead ends & {len(guides)} deep engineering blueprints (+ raw .md/JSON)."
    )
    org_entity = _org_entity(site_root)

    def evidence_pill(ev):
        mapping = {
            "mac_verified": ("verified", "Mac-Verified"),
            "mac_verified_adjacent": ("hybrid", "Mac-Verified · Adjacent"),
            "apple_docs": ("arm64", "Apple Docs"),
            "guest_exact": ("xbox", "Guest-Exact"),
            "pc_verified_mac_untested": ("ps5", "PC-Proven · Mac-Untested"),
            "hypothesis": ("warn", "Moonshot Hypothesis"),
            "pc_verified": ("warn", "PC-Verified Neg."),
        }
        cls, lbl = mapping.get(ev, ("arm64", ev))
        return f'<span class="pill {cls}">{html.escape(lbl)}</span>'

    def id_chips(ids, guide_slug=None):
        if not ids and not guide_slug:
            return ""
        chips_html = "".join(
            f'<a class="pb-id-chip" href="#{html.escape(rid)}">#{html.escape(rid)}</a>'
            for rid in (ids or [])
        )
        if guide_slug:
            chips_html += f'<a class="pb-id-chip" href="guides/{html.escape(guide_slug)}/">Blueprint: {html.escape(guide_slug)} -&gt;</a>'
        return f'<div class="pb-id-row">{chips_html}</div>'

    def anchor_btn(item_id):
        return f'<button type="button" class="pb-anchor-btn" data-anchor="{html.escape(item_id)}" title="Copy permalink #{html.escape(item_id)}">#{html.escape(item_id)}</button>'

    wn_items = "".join(f"<li>{html.escape(r)}</li>" for r in pm.get("whats_new", []))
    qs_items = "".join(f"<li>{html.escape(r)}</li>" for r in pm["agent_quickstart"])
    rt_rows = "".join(
        f'<tr><td style="color:var(--text);font-weight:600">{html.escape(r["symptom"])}</td><td>{id_chips(r["ids"], r.get("guide"))}</td></tr>'
        for r in pm.get("routing_table", [])
    )

    def render_pattern_card(p):
        chips_attr = ",".join(p.get("applies_to_chips", []))
        stacks_attr = _stack_tokens(p.get("applies_to_stacks"), p.get("title", ""))
        search_blob = " ".join([
            p["id"], p["title"], p["domain"], p["impact_measured"], p["mechanism"],
            " ".join(p.get("symbols_or_flags", [])), " ".join(p.get("applies_to_stacks", [])),
            " ".join(p.get("caveats", [])),
        ]).lower()
        flags_html = "".join(
            f'<span class="pb-id-chip" style="border-style:dashed">{html.escape(sf)}</span>'
            for sf in p.get("symbols_or_flags", [])
        )
        donors_html = " · ".join(
            f'<a href="{html.escape(dn["url"])}" target="_blank" rel="noopener noreferrer" style="text-decoration:underline">{html.escape(dn["label"])} ↗</a>'
            for dn in p.get("donors", [])
        )
        caveats_html = (
            "".join(f'<div class="pb-card-caveat"><strong>Caveat:</strong> {html.escape(c)}</div>' for c in p.get("caveats", []))
        )
        dnc_html = ""
        if p.get("do_not_combine_with"):
            dnc_items = "".join(
                f'<div><a class="pb-id-chip" href="#{html.escape(d["id"])}">#{html.escape(d["id"])}</a> {html.escape(d["reason"])}</div>'
                for d in p["do_not_combine_with"]
            )
            dnc_html = f'<div class="pb-warn-box"><strong>DO NOT COMBINE WITH:</strong>{dnc_items}</div>'
        rel_html = id_chips(p.get("related_ids", []), p.get("guide"))
        req_html = id_chips(p.get("requires", []))
        return (
            f'<article id="{html.escape(p["id"])}" class="pb-card pb-filterable" '
            f'data-chips="{html.escape(chips_attr)}" data-stacks="{html.escape(stacks_attr)}" '
            f'data-evidence="{html.escape(p["evidence"])}" data-search="{html.escape(search_blob)}">'
            f'<div class="pb-card-head"><div style="min-width:0">'
            f'<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:5px">'
            f'{anchor_btn(p["id"])}<span class="pill hybrid">Tier {p["tier"]}</span>{evidence_pill(p["evidence"])}'
            f'<span class="pb-card-meta">Effort: {html.escape(p["effort"])}</span></div>'
            f'<h3 class="pb-card-title">{html.escape(p["title"])}</h3></div></div>'
            f'<div class="pb-card-meta">Chips: {html.escape(", ".join(p["applies_to_chips"]))} · Stacks: {html.escape(", ".join(p["applies_to_stacks"]))}</div>'
            + (f'<div class="pb-id-row">{flags_html}</div>' if flags_html else '')
            + f'<div class="pb-card-impact">{html.escape(p["impact_measured"])}</div>'
            f'<details class="pb-details"><summary><span>Mechanism, Caveats &amp; Links</span><span>+</span></summary>'
            f'<div class="pb-details-body">'
            f'<p class="pb-card-body">{html.escape(p["mechanism"])}</p>'
            f'{caveats_html}{dnc_html}'
            + (f'<div class="pb-card-meta">Donors: {donors_html}</div>' if donors_html else '')
            + (f'<div class="pb-card-meta">Requires:</div>{req_html}' if req_html else '')
            + (f'<div class="pb-card-meta">Related IDs:</div>{rel_html}' if rel_html else '')
            + f'</div></details></article>'
        )

    active_pats = [p for p in patterns if p.get("lifecycle") != "baseline"]
    baseline_pats = [p for p in patterns if p.get("lifecycle") == "baseline"]
    tier_blocks = []
    for t_num, t_title, t_open in (
        (0, "Tier 0 - Critical Cliffs, Crashes, Parity & 2–4x Wins", " open"),
        (1, "Tier 1 - High-ROI Performance, Memory & Correctness", ""),
        (2, "Tier 2 - Runtime and peripheral patterns", ""),
        (3, "Tier 3 - Auxiliary Offload", ""),
    ):
        tp = [p for p in active_pats if p["tier"] == t_num]
        if not tp:
            continue
        cards = "".join(render_pattern_card(p) for p in tp)
        tier_blocks.append(
            f'<details class="pb-tier-head"{t_open}>'
            f'<summary><span>{html.escape(t_title)} ({len(tp)})</span><span class="pb-card-meta">Toggle Tier</span></summary>'
            f'<div class="pb-grid">{cards}</div></details>'
        )
    baseline_note = ""
    if baseline_pats:
        b_chips = id_chips([p["id"] for p in baseline_pats])
        baseline_note = f'<div class="pb-card-meta" style="margin-top:10px">Baseline checklist: {b_chips}</div>'

    track_labels = {"shared": ("Shared GPU/Metal", "arm64"), "native": ("Pure ARM64", "native"), "fast_track": ("Fast Track / Hybrid", "hybrid")}
    bn_rows = ""
    for b in bottlenecks:
        chips_attr = ",".join(b.get("affected_chips", []))
        trk_extra = "pure arm64" if b["track"] == "native" else ("hybrid direct metal" if b["track"] == "fast_track" else "arm64 hybrid d3dmetal mvk")
        stacks_attr = _stack_tokens(b.get("affected_repos"), trk_extra)
        search_blob = " ".join([
            b["id"], b["name"], b["measured_wall"], b["attack_summary"],
            " ".join(b.get("affected_repos", [])), " ".join(b.get("linked_ids", [])),
        ]).lower()
        bn_rows += (
            f'<tr id="{html.escape(b["id"])}" class="pb-filterable" data-pb-track="{html.escape(b["track"])}" '
            f'data-chips="{html.escape(chips_attr)}" data-stacks="{html.escape(stacks_attr)}" '
            f'data-evidence="mac_verified,pc_verified_mac_untested,hypothesis" data-search="{html.escape(search_blob)}">'
            f'<td><span class="pill {track_labels[b["track"]][1]} mt-pill">{html.escape(track_labels[b["track"]][0])}</span>'
            f'<div style="margin-top:5px">{anchor_btn(b["id"])}</div></td>'
            f'<td><div style="font-weight:700;color:var(--text)">{html.escape(b["name"])}</div>'
            f'<div class="pb-card-meta" style="margin-top:3px">{html.escape(", ".join(b["affected_repos"]))}</div></td>'
            f'<td><div>{html.escape(b["status"])}</div><div class="pb-card-meta" style="margin-top:4px">{html.escape(b["measured_wall"])}</div></td>'
            f'<td><div style="margin-bottom:6px">{html.escape(b["attack_summary"])}</div>{id_chips(b.get("linked_ids", []))}</td>'
            f'<td style="font-weight:600;color:var(--text)">{html.escape(b["est_impact"])}</td>'
            f'<td class="num-cell">{html.escape(b["effort"])}</td>'
            f'</tr>'
        )

    trap_cards = ""
    for tr in traps:
        chips_attr = ",".join(tr.get("applies_to_chips", []))
        stacks_attr = _stack_tokens([], tr["title"] + " " + tr["symptom"] + " " + tr["fix"])
        search_blob = " ".join([tr["id"], tr["category"], tr["title"], tr["symptom"], tr["fix"], " ".join(tr.get("refs", []))]).lower()
        trap_cards += (
            f'<article id="{html.escape(tr["id"])}" class="pb-card pb-filterable {"trap-crit" if tr["severity"] == "Critical" else ""}" '
            f'data-chips="{html.escape(chips_attr)}" data-stacks="{html.escape(stacks_attr)}" '
            f'data-evidence="mac_verified" data-search="{html.escape(search_blob)}">'
            f'<div class="pb-card-head"><div style="min-width:0">'
            f'<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:5px">'
            f'{anchor_btn(tr["id"])}<span class="pill {"private" if tr["severity"] == "Critical" else "warn"}">{html.escape(tr["severity"])}</span>'
            f'<span class="pill arm64">{html.escape(tr["category"])}</span></div>'
            f'<h3 class="pb-card-title">{html.escape(tr["title"])}</h3></div></div>'
            f'<div class="pb-card-meta">Chips: {html.escape(", ".join(tr["applies_to_chips"]))} · OS: {html.escape(", ".join(tr["applies_to_os"]))}</div>'
            f'<p class="pb-card-body"><strong>Symptom:</strong> {html.escape(tr["symptom"])}</p>'
            f'<p class="pb-card-body" style="color:var(--text)"><strong>Fix:</strong> {html.escape(tr["fix"])}</p>'
            + (id_chips(tr.get("related_ids", [])))
            + f'</article>'
        )

    errata_rows = ""
    for er in errata:
        chips_attr = ",".join(er.get("applies_to_chips", []))
        stacks_attr = _stack_tokens([], er["code"] + " " + er["bug"] + " " + er["workaround"])
        search_blob = " ".join([er["id"], er["code"], er["bug"], er["workaround"]]).lower()
        errata_rows += (
            f'<tr id="{html.escape(er["id"])}" class="pb-filterable" data-chips="{html.escape(chips_attr)}" '
            f'data-stacks="{html.escape(stacks_attr)}" data-evidence="mac_verified" data-search="{html.escape(search_blob)}">'
            f'<td class="hw-chip-name" style="font-family:var(--font-mono);font-size:0.78rem">'
            f'<div style="margin-bottom:4px">{anchor_btn(er["id"])}</div>{html.escape(er["code"])}</td>'
            f'<td>{html.escape(", ".join(er["applies_to_chips"]))}<div class="pb-card-meta">{html.escape(", ".join(er["applies_to_os"]))}</div></td>'
            f'<td>{html.escape(er["bug"])}</td>'
            f'<td style="color:var(--text)"><div style="margin-bottom:6px">{html.escape(er["workaround"])}</div>{id_chips(er.get("related_ids", []))}</td>'
            f'</tr>'
        )

    guest_rows = ""
    for gq in guest_quirks:
        search_blob = " ".join([gq["id"], gq["symbol"], gq["symptom"], gq["clean_room_fix"], " ".join(gq.get("refs", []))]).lower()
        guest_rows += (
            f'<tr id="{html.escape(gq["id"])}" class="pb-filterable" data-chips="M1,M2,M3,M4,M5,M6" '
            f'data-stacks="arm64,hybrid,d3dmetal" data-evidence="guest_exact" data-search="{html.escape(search_blob)}">'
            f'<td class="hw-chip-name" style="font-family:var(--font-mono);font-size:0.78rem">'
            f'<div style="margin-bottom:4px">{anchor_btn(gq["id"])}</div>{html.escape(gq["symbol"])}</td>'
            f'<td>{html.escape(gq["symptom"])}</td>'
            f'<td style="color:var(--text)">{html.escape(gq["clean_room_fix"])}<div class="pb-card-meta" style="margin-top:4px">{html.escape(", ".join(gq["refs"]))}</div></td>'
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

    neg_cards = ""
    for nr in dead_ends:
        stacks_attr = _stack_tokens([], nr["title"] + " " + nr["source"] + " " + nr["outcome"])
        search_blob = " ".join([nr["id"], nr["title"], nr["domain"], nr["source"], nr["outcome"], nr["lesson"]]).lower()
        neg_cards += (
            f'<article id="{html.escape(nr["id"])}" class="pb-card dead-end pb-filterable" '
            f'data-chips="M1,M2,M3,M4,M5,M6" data-stacks="{html.escape(stacks_attr)}" '
            f'data-evidence="{html.escape(nr["evidence"])}" data-search="{html.escape(search_blob)}">'
            f'<div class="pb-card-head"><div style="min-width:0">'
            f'<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:5px">'
            f'{anchor_btn(nr["id"])}{evidence_pill(nr["evidence"])}<span class="pill warn">{html.escape(nr["source"])}</span></div>'
            f'<h3 class="pb-card-title">{html.escape(nr["title"])}</h3></div></div>'
            f'<p class="pb-card-body"><strong>Observed failure:</strong> {html.escape(nr["outcome"])}</p>'
            f'<div class="pb-card-caveat"><strong>Lesson:</strong> {html.escape(nr["lesson"])}</div>'
            + (f'<div class="pb-card-meta">Instead see:</div>{id_chips(nr.get("instead_see", []))}' if nr.get("instead_see") else '')
            + f'</article>'
        )

    def render_hyp_card(h):
        chips_attr = ",".join(h.get("applies_to_chips", []))
        stacks_attr = _stack_tokens(h.get("applies_to_stacks"), h.get("title", ""))
        search_blob = " ".join([
            h["id"], h["title"], h["domain"], h["pc_or_engine_anchor"], h["expected_mac_impact"],
            h["metal_mechanism"], h["validation_test_1h"], " ".join(h.get("symbols_or_flags", [])),
        ]).lower()
        flags_html = "".join(
            f'<span class="pb-id-chip" style="border-style:dashed">{html.escape(sf)}</span>'
            for sf in h.get("symbols_or_flags", [])
        )
        donors_html = " · ".join(
            f'<a href="{html.escape(dn["url"])}" target="_blank" rel="noopener noreferrer" style="text-decoration:underline">{html.escape(dn["label"])} ↗</a>'
            for dn in h.get("donors", [])
        )
        caveats_html = "".join(
            f'<div class="pb-card-caveat"><strong>Mac Caveat:</strong> {html.escape(c)}</div>'
            for c in h.get("mac_caveats", [])
        )
        t3_cls = " pb-hyp-t3" if h.get("tier") == 3 else ""
        return (
            f'<article id="{html.escape(h["id"])}" class="pb-card pb-hyp{t3_cls} pb-filterable" '
            f'data-chips="{html.escape(chips_attr)}" data-stacks="{html.escape(stacks_attr)}" '
            f'data-evidence="{html.escape(h["evidence"])}" data-search="{html.escape(search_blob)}">'
            f'<div class="pb-card-head"><div style="min-width:0">'
            f'<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:5px">'
            f'{anchor_btn(h["id"])}<span class="pill ps5">Tier {h["tier"]}</span>{evidence_pill(h["evidence"])}'
            f'<span class="pb-card-meta">Effort: {html.escape(h["effort"])}</span></div>'
            f'<h3 class="pb-card-title">{html.escape(h["title"])}</h3></div></div>'
            f'<div class="pb-card-meta">Chips: {html.escape(", ".join(h["applies_to_chips"]))} · Stacks: {html.escape(", ".join(h["applies_to_stacks"]))}</div>'
            + (f'<div class="pb-id-row">{flags_html}</div>' if flags_html else '')
            + f'<p class="pb-card-body"><strong>PC / Engine Anchor:</strong> {html.escape(h["pc_or_engine_anchor"])}</p>'
            f'<div class="pb-card-impact">Expected Mac Impact: {html.escape(h["expected_mac_impact"])}</div>'
            f'<details class="pb-details"><summary><span>Metal Mechanism, Caveats &amp; 1-Hour Validation Test</span><span>+</span></summary>'
            f'<div class="pb-details-body">'
            f'<p class="pb-card-body"><strong>Metal Mechanism:</strong> {html.escape(h["metal_mechanism"])}</p>'
            f'{caveats_html}'
            f'<div class="pb-card-body" style="color:var(--text)"><strong>1-Hour Validation Test:</strong> {html.escape(h["validation_test_1h"])}</div>'
            + (f'<div class="pb-card-meta">Donors: {donors_html}</div>' if donors_html else '')
            + (f'<div class="pb-card-meta">Related IDs:</div>{id_chips(h.get("related_ids", []), h.get("guide"))}' if (h.get("related_ids") or h.get("guide")) else '')
            + f'</div></details></article>'
        )

    hyp_blocks = []
    for ht_num, ht_title, ht_open in (
        (2, "Tier 2 - Quarantined PC -> Mac Hypotheses (PC-Proven · Mac-Untested)", " open"),
        (3, "Tier 3 - Apple Silicon Moonshots (Requires Full Prototype & 1h A/B)", ""),
    ):
        th = [h for h in hypotheses if h.get("tier") == ht_num]
        if not th:
            continue
        hyp_blocks.append(
            f'<details class="pb-tier-head"{ht_open}>'
            f'<summary><span>{html.escape(ht_title)} ({len(th)})</span><span class="pb-card-meta">Toggle Tier</span></summary>'
            f'<div class="pb-grid">{"".join(render_hyp_card(h) for h in th)}</div></details>'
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
            f'<button type="button" class="rc-btn pb-copy-cmd" data-cmd="{html.escape(dg["cmd_or_pattern"])}" data-umami-event="playbook-copy-cmd">Copy cmd</button>'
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
            f'<a class="hero-cta" href="guides/{html.escape(g["slug"])}.md" target="_blank" rel="noopener noreferrer" data-umami-event="blueprint-raw-md" data-umami-event-slug="{html.escape(g["slug"])}">Raw .md ↗</a>'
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

    shared_n = sum(1 for b in bottlenecks if b["track"] == "shared")
    native_n = sum(1 for b in bottlenecks if b["track"] == "native")
    fast_n = sum(1 for b in bottlenecks if b["track"] == "fast_track")

    primary_img = _primary_image_obj(site_root, img_size, page_title)
    jsonld = json.dumps(
        {
            "@context": "https://schema.org",
            "@graph": [
                _website_entity(site_root),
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
  <link rel="alternate" type="text/markdown" title="MetalWatch-VI AI Agent Playbook (Markdown)" href="{html.escape(raw_md_url)}">
  <link rel="alternate" type="application/json" title="MetalWatch-VI Playbook Schema v{html.escape(pb_schema)} (JSON)" href="{html.escape(raw_json_url)}">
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
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=JetBrains+Mono:wght@500;600;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../style.css?v={css_ver}">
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
        <a class="icon-btn" href="../playbook.md" target="_blank" rel="noopener noreferrer" data-umami-event="playbook-raw-md">playbook.md ↗</a>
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
          <button type="button" id="pb-copy-md" class="hero-cta glow" style="cursor:pointer" data-umami-event="playbook-copy-md">Copy Playbook overview (.md)</button>
          <button type="button" id="pb-copy-agents" class="hero-cta" style="cursor:pointer" data-umami-event="playbook-copy-agents">Copy AGENTS.md Snippet</button>
          <button type="button" id="pb-copy-curl" class="hero-cta" style="cursor:pointer" data-umami-event="playbook-copy-curl">Copy curl command</button>
          <a class="hero-cta" href="index.md" target="_blank" rel="noopener noreferrer" data-umami-event="playbook-raw-index">Router /index.md ↗</a>
          <a class="hero-cta" href="delta.md" target="_blank" rel="noopener noreferrer" data-umami-event="playbook-raw-delta">Delta /delta.md ↗</a>
          <a class="hero-cta" href="../playbook.md" target="_blank" rel="noopener noreferrer" data-umami-event="playbook-raw-md">Open /playbook.md ↗</a>
          <a class="hero-cta" href="../playbook.json" target="_blank" rel="noopener noreferrer" data-umami-event="playbook-raw-json">Open /playbook.json ↗</a>
          <a class="hero-cta" href="{html.escape(tip_issue)}" target="_blank" rel="noopener noreferrer" data-umami-event="playbook-submit-tip">Submit Trick / Feedback ↗</a>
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
            <table class="hw-table">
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
      <div class="pb-grid" style="margin-bottom:18px">{trap_cards}</div>
      <div class="hw-table-wrap" style="margin-bottom:18px">
        <table class="hw-table">
          <thead><tr>
            <th scope="col">Erratum / Code</th><th scope="col">Affected Chips &amp; OS</th><th scope="col">Compiler Bug</th><th scope="col">Exact Workaround &amp; Related IDs</th>
          </tr></thead>
          <tbody>{errata_rows}</tbody>
        </table>
      </div>
      <div class="hw-table-wrap">
        <table class="hw-table">
          <thead><tr>
            <th scope="col">Xbox 1.0.2.1 Guest Module / ID</th><th scope="col">Observed Symptom</th><th scope="col">Clean-Room Fix &amp; Refs</th>
          </tr></thead>
          <tbody>{guest_rows}</tbody>
        </table>
      </div>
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
      <div class="pb-grid">{neg_cards}</div>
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
      </div><a class="hero-cta" href="../bench/" data-umami-event="open-bench-tool">Analyze Your Log in /bench/ →</a></div>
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
        <a href="../playbook.md" data-umami-event="playbook-raw-md">playbook.md</a>
        <a href="../playbook.json" data-umami-event="playbook-raw-json">playbook.json</a>
        <a href="../m1/">M1</a><a href="../m4/">M4</a><a href="../m5/">M5</a><a href="../m6/">M6</a>
        <a href="../llms.txt">llms.txt</a>
        <a href="{gh_url}" target="_blank" rel="noopener noreferrer">GitHub</a>
      </div>
    </div>
  </footer>
  <template id="pb-offline-md">{html.escape(playbook_index_md)}</template>
  <script>
  (function(){{
    function mwTrack(name, props) {{
      try {{
        if (window.umami && typeof window.umami.track === 'function') {{
          if (props) window.umami.track(name, props);
          else window.umami.track(name);
        }}
      }} catch (_) {{}}
    }}
{PLAYBOOK_COPY_JS}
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
    const curlBtn = document.getElementById('pb-copy-curl');
    if (curlBtn) {{
      const orig = curlBtn.textContent;
      curlBtn.addEventListener('click', () => copyTxt({json.dumps(curl_cmd)}, curlBtn, orig));
    }}
    const agentsBtn = document.getElementById('pb-copy-agents');
    if (agentsBtn) {{
      const orig = agentsBtn.textContent;
      agentsBtn.addEventListener('click', () => copyTxt({json.dumps(agents_snippet)}, agentsBtn, orig));
    }}
    document.querySelectorAll('.pb-copy-cmd').forEach(btn => {{
      const orig = btn.textContent;
      btn.addEventListener('click', () => copyTxt(btn.dataset.cmd || '', btn, orig));
    }});
    document.querySelectorAll('.pb-anchor-btn').forEach(btn => {{
      const orig = btn.textContent;
      btn.addEventListener('click', () => {{
        const aid = btn.dataset.anchor || '';
        const url = window.location.href.split('#')[0] + '#' + aid;
        try {{ history.replaceState(null, '', '#' + aid); }} catch (_) {{}}
        copyTxt(url, btn, orig);
      }});
    }});

    const filterState = {{ chip: 'all', stack: 'all', ev: 'all', q: '', track: 'all' }};
    const filterEls = Array.from(document.querySelectorAll('.pb-filterable'));
    const matchEl = document.getElementById('pb-match-count');

    function applyFilters() {{
      let shown = 0;
      const q = filterState.q.trim().toLowerCase();
      filterEls.forEach(el => {{
        const chips = (el.dataset.chips || '').split(',');
        const stacks = (el.dataset.stacks || '').split(',');
        const evs = (el.dataset.evidence || '').split(',');
        const allowedEvs = filterState.ev === 'all' ? null : filterState.ev.split(',');
        const okChip = filterState.chip === 'all' || chips.includes(filterState.chip);
        const okStack = filterState.stack === 'all' || stacks.includes(filterState.stack);
        const okEv = !allowedEvs || allowedEvs.some(e => evs.includes(e));
        const okTrack = !el.dataset.pbTrack || filterState.track === 'all' || el.dataset.pbTrack === filterState.track;
        const okQ = !q || (el.dataset.search || '').includes(q);
        const vis = okChip && okStack && okEv && okTrack && okQ;
        el.classList.toggle('pb-is-hidden', !vis);
        if (vis) shown++;
      }});
      if (matchEl) matchEl.textContent = shown + ' / ' + filterEls.length + ' shown';
    }}

    function bindGroup(attr, key) {{
      document.querySelectorAll('[' + attr + ']').forEach(btn => {{
        btn.addEventListener('click', () => {{
          document.querySelectorAll('[' + attr + ']').forEach(b => b.classList.remove('active'));
          btn.classList.add('active');
          filterState[key] = btn.getAttribute(attr) || 'all';
          applyFilters();
          if (filterState[key] !== 'all') mwTrack('playbook-filter', {{ filter: key + ':' + filterState[key] }});
        }});
      }});
    }}
    bindGroup('data-f-chip', 'chip');
    bindGroup('data-f-stack', 'stack');
    bindGroup('data-f-ev', 'ev');

    document.querySelectorAll('[data-pb-filter]').forEach(btn => {{
      btn.addEventListener('click', () => {{
        document.querySelectorAll('[data-pb-filter]').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        filterState.track = btn.dataset.pbFilter || 'all';
        applyFilters();
      }});
    }});

    const searchInput = document.getElementById('pb-search');
    if (searchInput) {{
      searchInput.addEventListener('input', () => {{
        filterState.q = searchInput.value || '';
        applyFilters();
      }});
      document.addEventListener('keydown', (e) => {{
        if (e.key === '/' && document.activeElement !== searchInput && !/INPUT|TEXTAREA/.test((document.activeElement || {{}}).tagName || '')) {{
          e.preventDefault();
          searchInput.focus();
        }} else if (e.key === 'Escape' && document.activeElement === searchInput) {{
          searchInput.value = '';
          filterState.q = '';
          searchInput.blur();
          applyFilters();
        }}
      }});
    }}

    const expandBtn = document.getElementById('pb-expand-toggle');
    if (expandBtn) {{
      let expanded = false;
      expandBtn.addEventListener('click', () => {{
        expanded = !expanded;
        document.querySelectorAll('.pb-tier-head, .pb-details').forEach(d => {{ d.open = expanded; }});
        expandBtn.textContent = expanded ? 'Compact' : 'Expand All';
      }});
    }}

    function revealTarget(hash) {{
      const id = (hash || '').replace(/^#/, '');
      if (!id) return;
      const el = document.getElementById(id);
      if (!el) return;
      el.classList.remove('pb-is-hidden');
      let p = el.parentElement;
      while (p) {{
        if (p.tagName === 'DETAILS') p.open = true;
        p = p.parentElement;
      }}
      el.scrollIntoView({{ behavior: 'smooth', block: 'center' }});
    }}
    document.querySelectorAll('.pb-id-chip[href^="#"]').forEach(a => {{
      a.addEventListener('click', () => revealTarget(a.getAttribute('href')));
    }});
    window.addEventListener('hashchange', () => revealTarget(window.location.hash));
    if (window.location.hash) revealTarget(window.location.hash);

    applyFilters();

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


def build_badges(projects, mac_tests):
    """Build per-project and track-summary SVG badges keyed by filename."""
    badges = {}
    for p in projects:
        score = float(p["score"])
        is_ver = p.get("verification") == "Verified"
        if p.get("pill_override") == "pill_arm64":
            tag, col = ("ARM64 ✓" if is_ver else "ARM64"), "#0284c7"
        elif p.get("pill_override") == "pill_hybrid":
            tag, col = ("Hybrid ✓" if is_ver else "Hybrid"), "#7c3aed"
        elif p["track"] == "native":
            tag, col = ("Native ✓" if is_ver else "Native"), "#db2777"
        else:
            tag, col = ("Verified ✓" if is_ver else "Fast Track"), "#ea580c"
        badges[f"{p['id']}.svg"] = render_badge_svg("MetalWatch VI", f"{score:.1f}% · {tag}", col)

    native_best = max((p for p in projects if p["track"] == "native"), key=lambda x: x["score"])
    fast_best = max((p for p in projects if p["track"] == "fast_track"), key=lambda x: x["score"])
    badges["native-leader.svg"] = render_badge_svg("Native Metal #1", f"{native_best['name']} {native_best['score']:.1f}%", "#db2777")
    badges["fast-leader.svg"] = render_badge_svg("Fast Track #1", f"{fast_best['name']} {fast_best['score']:.1f}%", "#ea580c")
    badges["benchmarks.svg"] = render_badge_svg("Mac Benchmarks", f"{len(mac_tests)} audited M1-M6", "#7c3aed")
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
        mw_res = compute_mw_score_v2(p, mac_tests, as_of_day=as_of_day)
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
    active_count = sum(1 for p in projects if not p.get("archived"))
    archived_count = len(projects) - active_count
    native_top = sorted(
        (p for p in projects if p["track"] == "native" and not p.get("archived")),
        key=lambda x: (0 if x.get("verification") == "Verified" else 1, -float(x["score"]), x["id"]),
    )[:6]
    fast_top = sorted(
        (p for p in projects if p["track"] == "fast_track" and not p.get("archived")),
        key=lambda x: (0 if x.get("verification") == "Verified" else 1, -float(x["score"]), x["id"]),
    )[:6]
    as_of_day = str(meta.get("last_updated_utc") or "")[:10]
    rec_24, rec_24_reason = recommend_port(projects, mac_tests, ram_gb=24, track="fast_track", as_of=as_of_day)
    rec_16, rec_16_reason = recommend_port(projects, mac_tests, ram_gb=16, as_of=as_of_day)
    rec_arm64, rec_arm64_reason = recommend_port(projects, mac_tests, zero_wine=True, as_of=as_of_day)
    lch_24, _ = recommend_port(projects, mac_tests, ram_gb=24, track="fast_track", require_launcher=True, ecosystem=ecosystem, as_of=as_of_day)
    lch_16, _ = recommend_port(projects, mac_tests, ram_gb=16, require_launcher=True, ecosystem=ecosystem, as_of=as_of_day)
    lch_arm64, _ = recommend_port(projects, mac_tests, zero_wine=True, require_launcher=True, ecosystem=ecosystem, as_of=as_of_day)
    vodka = next((p for p in projects if p.get("id") == "vodka-macos" and not p.get("archived")), None)

    rec_24_line = (
        f"- Best 24 GB+ Fast Track port: {rec_24['name']} ({rec_24['score']:.1f}% {rec_24['verification']}, {rec_24_reason}) | {site_root}/compare/"
        if rec_24 else f"- Best 24 GB+ Fast Track port: {rec_24_reason} | {site_root}/compare/"
    )
    if rec_16:
        r16_extra = ", WINMAC_SET=16gb" if rec_16["id"] == "winmac-sahib453" else f", {rec_16_reason}"
        rec_16_line = f"- Best 16-18 GB port: {rec_16['name']} ({rec_16['score']:.1f}% {rec_16['verification']}{r16_extra}) | {site_root}/16gb/"
    else:
        rec_16_line = f"- Best 16-18 GB port: {rec_16_reason} | {site_root}/16gb/"
    if rec_arm64:
        rarm_extra = ", ~9.4-9.6 GB wired" if rec_arm64["id"] == "baremetalvi" else f", {rec_arm64_reason}"
        rec_arm64_line = f"- Best zero-Wine Pure ARM64 port: {rec_arm64['name']} ({rec_arm64['score']:.1f}% {rec_arm64['verification']}{rarm_extra}) | {site_root}/compare/"
    else:
        rec_arm64_line = f"- Best zero-Wine Pure ARM64 port: {rec_arm64_reason} | {site_root}/compare/"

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
        f"- Americas Launcher MacOS runner pick: {', '.join(lch_parts)} | {site_root}/compare/#americas-launcher"
        if lch_parts
        else f"- Americas Launcher MacOS runner pick: {site_root}/compare/#americas-launcher"
    )
    hybrid_lines = []
    if rec_24:
        alt_24 = next((p for p in fast_top if eligible_project(p) and p["id"] != rec_24["id"]), None)
        hybrid_lines.append(f"- Fast Track options: {fast_track_choices(rec_24, rec_16, alt_24)} | {site_root}/compare/")
    lines = [
        "# MetalWatch-VI",
        "",
        f"> {meta['tagline']}",
        "",
        f"- Canonical URL: {site_root}/",
        f"- Localized editions: {site_root}/ (EN), {site_root}/es/ (ES), {site_root}/fr/ (FR), {site_root}/de/ (DE), {site_root}/pt/ (PT)",
        f"- Dedicated chip guides: {site_root}/16gb/ (16 GB Guide), {', '.join(f'{site_root}/{ck}/' for ck in CHIP_HUBS)}",
        f"- Side-by-Side Port Comparison: {site_root}/compare/",
        f"- Apple Silicon Log Analyzer (Anti-FG & Playbook Matcher): {site_root}/bench/",
        f"- Flagship Port Hubs: {site_root}/ports/winmac/ (WinMac), {site_root}/ports/macbox-gdk/ (MacBox GDK), {site_root}/ports/baremetalvi/ (BareMetalVI)",
        f"- Troubleshooting, Crashes & Archived Repo Successors: {site_root}/fixes/",
        f"- MacBook Air M4 & M5 Thermal Pad Mod Guide (16 GB / 24 GB / 32 GB): {site_root}/air-mod/",
        f"- Last updated (UTC): {meta['last_updated_utc']}",
        f"- Tracked Apple Silicon projects: {len(projects)} ({active_count} active, {archived_count} archived) | Audited M1–M6 Mac benchmarks: {len(mac_tests)}",
        f"- Policy: {meta['disclaimer']}",
        "",
        "## Key Hardware & RAM Thresholds (Apple Silicon)",
        "- 16 GB unified RAM: tight Series S floor (Wine+D3DMetal heap ~17-18 GB triggers swap unless tuned; Verified WinMac build 3dda229 with WINMAC_SET=16gb sustained 45 min at 20-24 real FPS on base M5 16 GB, BareMetalVI Pure ARM64 sustains 25 min at 9.4 GB wired, and VIvid fits ~12.3 GB).",
        f"- {AIR_16_WARNING}",
        "- 24 GB unified RAM: practical testing floor for Series S.",
        "- 32–48+ GB unified RAM: comfortable headroom for Series S and Series X.",
        "- M3/M4/M5/M6 cutoff: hardware Ray Tracing and hardware Mesh Shaders (absent on M1/M2); all Apple GPUs use Wave32 vs console RDNA2 Wave64.",
        "",
        "## Quick Port & Launcher Decision Matrix",
        rec_24_line,
        rec_16_line,
        rec_arm64_line,
        *hybrid_lines,
        lch_line,
        "",
        "## Top Fast Track & Hybrid Track (Rosetta 2 + Wine + D3DMetal / Direct Metal)",
    ]
    for p in fast_top:
        lines.append(f"- {p['name']} - {p['score']:.1f}% ({p['verification']}): {p['milestone']} | {site_root}/#proj-{p['id']}")
    lines += [
        "",
        "## Top Native Metal Track (Zero Wine · Direct to Metal / ARM64)",
    ]
    for p in native_top:
        lines.append(f"- {p['name']} - {p['score']:.1f}% ({p['verification']}): {p['milestone']} | {site_root}/#proj-{p['id']}")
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
        f"- Live SVG Badges: {site_root}/badges/<project-id>.svg",
        f"- Atom Changelog Feed: {site_root}/feed.xml",
        f"- Audited Mac Benchmarks: {site_root}/#mac-tests",
        f"- Apple Silicon Log Analyzer (Client-Side Anti-FG & Playbook Matcher): {site_root}/bench/",
        f"- Hardware Readiness Matrix: {site_root}/#hardware",
        f"- PortWatch Scoring Methodology: {site_root}/#scoring",
        f"- Technical FAQ: {site_root}/#faq",
        "",
    ]
    lines += [
        "",
        "## AI Coding Agent Drop-in (AGENTS.md / CLAUDE.md)",
        f"- Fetch `{site_root}/playbook/index.md` first (or `{site_root}/playbook/delta.md` for recent changes), then `{site_root}/playbook.md` for the core rules, hardware limits and catalog links.",
        f"- Load `{site_root}/playbook/guides/<slug>.md` on demand when working on a specific subsystem (UMA, AIR/AGX shaders, RT/BVH, HLE/CPU, TBDR, Darwin I/O, or AOT).",
        "",
    ]
    if playbook:
        lines += ["## Playbook catalogs"]
        for filename, (title, _) in PLAYBOOK_CATALOGS.items():
            lines.append(f"- {title}: {site_root}/playbook/catalog/{filename}")
        lines.append("")
    guides = (playbook or {}).get("guides") or []
    if guides:
        lines += ["## Deep Architectural Blueprints (On-Demand Raw Markdown)"]
        for g in guides:
            lines.append(f"- {g['title']}: {site_root}/playbook/guides/{g['slug']}.md")
        lines.append("")
    return "\n".join(lines)


def build_readme(meta, projects, pc_refs, ps5_tools, mac_tests=None, playbook=None):
    site_root = meta["site_url"].rstrip("/")
    lang_links = " · ".join(
        f"[{lc.upper()}]({lang_canonical_url(site_root, lc)})" for lc in SUPPORTED_LANGS
    )
    pb = playbook or {}
    pb_ver = (pb.get("meta") or {}).get("version", "v3.2")
    pb_guides = pb.get("guides") or []
    bp_vers = "/".join(sorted({str(g.get("version") or "").strip() for g in pb_guides if g.get("version")}, reverse=True))
    bp_suffix = f" · {len(pb_guides)} Ranked Deep Blueprints ({bp_vers})" if (pb_guides and bp_vers) else (f" · {len(pb_guides)} Ranked Deep Blueprints" if pb_guides else "")
    guide_links = " · ".join(
        f"[{g['slug']}]({site_root}/playbook/guides/{g['slug']}/)"
        for g in pb_guides
    )
    lines = [
        "# MetalWatch VI",
        "",
        f"> **{meta['tagline']}**",
        "",
        f"> **Official Live Web App & Benchmarks:** [{site_root}/]({site_root}/) - use the live web tracker for interactive chip filtering, native FPS benchmarks, and hubs: [Compare Ports]({site_root}/compare/) · [16 GB Guide]({site_root}/16gb/) · [Mac Fixes & Archived Repos]({site_root}/fixes/) · [Log Analyzer (/bench/)]({site_root}/bench/) · [Porting Playbook]({site_root}/playbook/).",
        "",
        "> [!IMPORTANT]",
        f"> **Apple Silicon Porting Playbook ({pb_ver}): For Mac Graphics Devs & AI Coding Agents**",
        f"> {len(pb.get('patterns', []))} Mac-verified & clean-room patterns (Tier 0-3) · {len(pb.get('hypotheses', []))} quarantined PC->Mac hypotheses (with 1h validation tests) · {len(pb.get('traps', []))} Darwin/Metal traps · {len(pb.get('compiler_errata', []))} compiler errata · {len(pb.get('guest_quirks', []))} clean-room guest quirks · {len(pb.get('dead_ends', []))} verified dead ends{bp_suffix}.",
        f"> **Ranked Deep Blueprints ({len(pb_guides)}):** {guide_links}" if pb_guides else "",
        f"> **Read HTML:** [metalwatch-vi.github.io/playbook/]({site_root}/playbook/) · **Router:** [index.md]({site_root}/playbook/index.md) · **Delta:** [delta.md]({site_root}/playbook/delta.md) · **Raw AI Agent `.md`:** [playbook.md]({site_root}/playbook.md) · **Structured JSON:** [playbook.json]({site_root}/playbook.json)",
        f"> Quick agent pull: `curl -sL {site_root}/playbook/index.md`",
        "",
        f"- **Live dashboard:** [{site_root}/]({site_root}/) ({lang_links})",
        f"- **Chip guides:** [Compare Ports]({site_root}/compare/) · [16 GB Guide]({site_root}/16gb/) · " + " · ".join(f"[Apple {ck.upper()}]({site_root}/{ck}/)" for ck in CHIP_HUBS) + f" · **[Log Analyzer]({site_root}/bench/)** · **[Porting Playbook]({site_root}/playbook/)** ([Raw AI Agent `.md`]({site_root}/playbook.md))",
        f"- **Direct sections:** [Fast Track]({site_root}/#fast-race) · [Native Metal]({site_root}/#native-race) · [{len(mac_tests or [])} Mac Benchmarks]({site_root}/#mac-tests) · [Hardware Matrix]({site_root}/#hardware) · [Scoring]({site_root}/#scoring) · [FAQ]({site_root}/#faq) · [Atom Feed]({site_root}/feed.xml) · [llms.txt]({site_root}/llms.txt)",
        f"- **Last updated (UTC):** `{meta['last_updated_utc']}`",
        f"- **Audit log:** `{meta['latest_audit']}`",
        f"- **Policy:** {meta['disclaimer']}",
        "",
        "## Apple Silicon Unified RAM & GPU Floors",
        "",
        "| Hardware Tier | Role | Technical Reality |",
        "| :--- | :--- | :--- |",
        "| **16 GB Unified RAM** | Extreme limit | Wine + D3DMetal world heap hits ~17–18 GB (Series S 720p only); select Native Metal builds run ~12.3 GB |",
        "| **24 GB Unified RAM** | Practical floor | Usable Series S testing without severe swap stalls |",
        "| **32–48+ GB Unified RAM** | Comfortable | Headroom for Series S and Series X profiles |",
        "| **Apple M3 / M4 / M5+** | Architecture cutoff | Hardware Ray Tracing + Mesh Shaders (absent on M1/M2); Wave32 vs RDNA2 Wave64 |",
        "",
        "## Fast Track Race (Rosetta 2 + CrossOver Wine + D3DMetal / Hybrid Direct Metal)",
        "",
        "| Project | Dump | Upstream | Score | Milestone | Repo |",
        "| :--- | :---: | :--- | :---: | :--- | :--- |",
    ]
    for p in sorted((x for x in projects if x["track"] == "fast_track"), key=lambda x: -x["score"]):
        lines.append(f"| **{p['name']}** | {p['dump']} | {p['upstream']} | [**{p['score']:.1f}%**]({site_root}/#proj-{p['id']}) | {p['milestone']} | [{p['repo']}]({p['url']}) |")
    lines += [
        "",
        "## Native Metal Race (Zero Wine · Direct to Metal / ARM64)",
        "",
        "| Project | Dump | Upstream | Score | Milestone | Repo |",
        "| :--- | :---: | :--- | :---: | :--- | :--- |",
    ]
    for p in sorted((x for x in projects if x["track"] == "native"), key=lambda x: -x["score"]):
        lines.append(f"| **{p['name']}** | {p['dump']} | {p['upstream']} | [**{p['score']:.1f}%**]({site_root}/#proj-{p['id']}) | {p['milestone']} | [{p['repo']}]({p['url']}) |")
    lines += [
        "",
        f"## PC Ceiling Reference (PortWatch Lab Live Top {len(pc_refs)})",
        "",
        "| Project | Score | GPU / Performance | Status |",
        "| :--- | :---: | :--- | :--- |",
    ]
    for r in pc_refs:
        lines.append(f"| **{r['name']}** | **{r['score']:.1f}%** | {r['gpu']} · {r['fps']} | {r['status']} |")
    lines += [
        "",
        "## PS5 Dump Watch & Native Tools",
        "",
    ]
    for t in ps5_tools:
        sc = f"{t['score']:.1f}%" if t["score"] is not None else "Tool"
        lines.append(f"- **{t['name']}** ({t['badge']}, {sc}): {t['summary']}")
    lines += [
        "",
        "## Live Status Badges for Maintainers",
        "",
        "Embed an auto-updating MetalWatch-VI SVG status badge in your repository README (rebuilt automatically on every verified update):",
        "",
        "```markdown",
        f"[![MetalWatch VI]({site_root}/badges/<project-id>.svg)]({site_root}/#proj-<project-id>)",
        "```",
        "",
        f"- **Summary badges:** `badges/native-leader.svg` · `badges/fast-leader.svg` · `badges/benchmarks.svg`",
        f"- **Static JSON API (bots, launchers & trackers):** [`api/v1/latest.json`]({site_root}/api/v1/latest.json)",
        f"- **Plain-text briefing wire (10-line summary):** [`latest.txt`]({site_root}/latest.txt)",
        f"- **Private / Unlisted Mac fork?** [Register or update via GitHub Issue](https://github.com/{meta['repo_slug']}/issues/new?template=private_fork.yml) - no public code required.",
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
    resolved_css = STYLE_CSS.replace("__HERO_BG_FILE__", hero_bg_file).strip() + "\n"
    css_ver = text_hash(resolved_css)[:8]

    with open(os.path.join(DOCS_DIR, ".nojekyll"), "w", encoding="utf-8") as f:
        f.write("")
    with open(os.path.join(DOCS_DIR, "style.css"), "w", encoding="utf-8") as f:
        f.write(resolved_css)
    with open(os.path.join(DOCS_DIR, "404.html"), "w", encoding="utf-8") as f:
        f.write(build_404_html(meta, css_ver))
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
    badges = build_badges(projects, mac_tests)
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
        html_out, data_js_text = build_html(meta, projects, pc_refs, ps5_tools, changelog, history, hardware, mac_tests, i18n_payload, lang=lc, img_size=img_size, hero_bg_file=hero_bg_file, css_ver=css_ver, playbook=playbook, ecosystem=ecosystem)
        with open(out_file, "w", encoding="utf-8") as f:
            f.write(html_out)
        data_js_file = os.path.join(DOCS_DIR, f"data-{lc}.js")
        with open(data_js_file, "w", encoding="utf-8") as f:
            f.write(data_js_text)
        built_pages.append(os.path.relpath(out_file, ROOT))

    for ck in CHIP_HUBS:
        hub_dir = os.path.join(DOCS_DIR, ck)
        os.makedirs(hub_dir, exist_ok=True)
        hub_file = os.path.join(hub_dir, "index.html")
        with open(hub_file, "w", encoding="utf-8") as f:
            f.write(build_chip_hub_html(ck, meta, projects, hardware, mac_tests, site_root, css_ver, img_size))
        built_pages.append(os.path.relpath(hub_file, ROOT))

    hub_16_dir = os.path.join(DOCS_DIR, "16gb")
    os.makedirs(hub_16_dir, exist_ok=True)
    hub_16_file = os.path.join(hub_16_dir, "index.html")
    with open(hub_16_file, "w", encoding="utf-8") as f:
        f.write(build_16gb_hub_html(meta, projects, hardware, mac_tests, ecosystem, playbook, site_root, css_ver, img_size))
    built_pages.append(os.path.relpath(hub_16_file, ROOT))

    bench_dir = os.path.join(DOCS_DIR, "bench")
    os.makedirs(bench_dir, exist_ok=True)
    bench_file = os.path.join(bench_dir, "index.html")
    with open(bench_file, "w", encoding="utf-8") as f:
        f.write(build_bench_html(meta, projects, mac_tests, site_root, css_ver, img_size))
    built_pages.append(os.path.relpath(bench_file, ROOT))

    compare_dir = os.path.join(DOCS_DIR, "compare")
    os.makedirs(compare_dir, exist_ok=True)
    compare_file = os.path.join(compare_dir, "index.html")
    with open(compare_file, "w", encoding="utf-8") as f:
        f.write(build_compare_html(meta, projects, mac_tests, ecosystem, site_root, css_ver, img_size))
    built_pages.append(os.path.relpath(compare_file, ROOT))

    fixes_dir = os.path.join(DOCS_DIR, "fixes")
    os.makedirs(fixes_dir, exist_ok=True)
    fixes_file = os.path.join(fixes_dir, "index.html")
    with open(fixes_file, "w", encoding="utf-8") as f:
        f.write(build_fixes_html(meta, projects, mac_tests, ecosystem, playbook, site_root, css_ver, img_size))
    built_pages.append(os.path.relpath(fixes_file, ROOT))

    air_dir = os.path.join(DOCS_DIR, "air-mod")
    os.makedirs(air_dir, exist_ok=True)
    air_file = os.path.join(air_dir, "index.html")
    with open(air_file, "w", encoding="utf-8") as f:
        f.write(build_air_mod_html(meta, projects, mac_tests, ecosystem, site_root, css_ver, img_size))
    built_pages.append(os.path.relpath(air_file, ROOT))

    for hub in FLAGSHIP_PORT_HUBS:
        port_dir = os.path.join(DOCS_DIR, "ports", hub["slug"])
        os.makedirs(port_dir, exist_ok=True)
        port_file = os.path.join(port_dir, "index.html")
        with open(port_file, "w", encoding="utf-8") as f:
            f.write(build_port_hub_html(hub, meta, projects, mac_tests, ecosystem, playbook, site_root, css_ver, img_size))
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
    pb_file = os.path.join(pb_dir, "index.html")
    with open(pb_file, "w", encoding="utf-8") as f:
        f.write(build_playbook_html(playbook, playbook_index_md, meta, site_root, css_ver, img_size))
    pb_index_md_file = os.path.join(pb_dir, "index.md")
    with open(pb_index_md_file, "w", encoding="utf-8") as f:
        f.write(playbook_index_md)
    pb_delta_md_file = os.path.join(pb_dir, "delta.md")
    with open(pb_delta_md_file, "w", encoding="utf-8") as f:
        f.write(playbook_delta_md)
    built_pages.append(os.path.relpath(pb_file, ROOT))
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
                f.write(build_guide_html(g, guide_md, guides_list, playbook, meta, site_root, css_ver, img_size))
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
    print(f"Build OK: {', '.join(built_pages)}, docs/404.html, docs/style.css, docs/app.js, docs/data-*.js ({len(SUPPORTED_LANGS)} files), docs/robots.txt, docs/sitemap.xml, docs/feed.xml, docs/llms.txt, docs/latest.txt, docs/api/v1/latest.json, docs/progress.json, docs/badges/ ({len(badges)} SVGs), docs/{indexnow_key}.txt, README.md")
    mem_file = os.path.join(ROOT, "ops", "MEMORY.md")
    if os.path.exists(mem_file):
        mem_bytes = os.path.getsize(mem_file)
        if mem_bytes > 8192:
            print(f"WARN: ops/MEMORY.md has {mem_bytes} bytes (>8192 B anti-snowball target); consolidate superseded bullets.")
    print(f"i18n coverage: {pct:.0f}% ({covered_dyn}/{total_dyn} dynamic strings, {len(missing_dyn)} dynamic + {len(missing_ui)} UI missing across EN/ES/FR/DE/PT)")


if __name__ == "__main__":
    main()
