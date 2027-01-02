#!/usr/bin/env python3
"""
MetalWatch-VI real-time radar v2.10.0 (Python 3.9+ stdlib, GitHub, Forgejo/Codeberg/Codefloe, GitLab and Radicle watch).
Reads tracked repos from data/*.json, fetches GitHub (ETag 304, gzip, per-host pacing, prioritized Apple Silicon
benchmarks, ETag-cached README delta diffs, non-default branch push fallback, GraphQL Discussions,
code dorks, doesleonidaboot index, github/dmca), direct Forgejo/Codeberg/Radicle mirrors, PortWatch live
tracker.json + community.json (preserving mirror_url/404 status + headlines/news/off-GitHub leads), and ops/inbox.md.
Outputs radar_latest.md + zero-amnesia briefing_ia.md (pbcopy).

Uso:
  python3 scripts/radar.py 6
  python3 scripts/radar.py 10 --discover
"""

import base64
import gzip
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple

if __package__:
    from . import build as mw_build
    from .clean_room import clean_radar_text
    from .inbox import parse_capture
else:
    import build as mw_build
    from clean_room import clean_radar_text
    from inbox import parse_capture

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
OPS_DIR = os.path.join(ROOT, "ops")
HOME = os.path.expanduser("~")
CACHE_FILE = os.path.join(HOME, ".metalwatch_cache.json")
TOKEN_FILE = os.path.join(HOME, ".watch_mac_token")
CODEBERG_TOKEN_FILE = os.path.join(HOME, ".watch_codeberg_token")
REQUEST_DELAY = 0.12
RADAR_VERSION = "2.11.0"

# Per-host transport pacing & circuit-breaker state (single-threaded, reset on startup)
_HOST_NEXT_TS = {}
_HOST_FAILS = {}
_HOST_BROKEN = {}
_HOST_PACE_SECONDS = {
    "codefloe.com": 0.30,
    "git.gtahub.st": 0.30,
    "git.getmandy.ch": 0.30,
    "iris.radicle.network": 0.30,
    "seed.radicle.garden": 0.30,
    "oak.radicle.garden": 0.30,
    "gitlab.com": 0.30,
}
FORGEJO_SOFT_FAIL_HOSTS = {"oceanport.site"}
RADICLE_SEEDS = ("iris.radicle.network", "seed.radicle.garden", "oak.radicle.garden")
RADICLE_DIRECT_WATCH = (
    ("rad:zzTqBG2epgPMY3n6xDmGw1L9eERL", "0xjohnnydev/macbox-gdk", "Mac Mirror"),
    ("rad:z2K8fticzSEZb5PF9YDFk2GHY3V3b", "PengVIn", "PC Upstream PengVIn"),
    ("rad:zAcnoYcDAjaT2pVwiEwrtdHZ2DRk", "victory-bogdy", "PC Upstream victory-bogdy"),
    ("rad:z3jnQhPdrqGfy1WTBNJPwV5q1KvCt", "vodka-continued", "PC Upstream vodka-continued"),
    ("rad:z3LpR11DDTA6XyYrPfBAXGt4DGCho", "WingVIn", "PC Upstream WingVIn"),
    ("rad:z3ULDktgDAGeQZNxJa1e6gfoNzFzt", "Darner", "PC Upstream Darner"),
)
RE_RADICLE_RID = re.compile(r"\brad:z[1-9A-HJ-NP-Za-km-z]{20,40}\b")

# Unpromoted Mac watch repos (promoted repos are pulled automatically from data/projects.json)
# Why: Pruned promoted Silica01/Silica and TheHandsomeShr3k/HybridMac in v2.11.0 (auto-pulled from projects.json); pruned GitHub 404 froziiik/strongmetal on 2027-01-02
EXTRA_MAC_WATCH = (
    "masterhej/HedgehogWSI",
    "Shadeslyf/vodka-macos-optimisation",
    "Aditay7/xbox-metal-layer",
    "filipef101/florida-driving-sim",
    "Dhwaj1108/WinMac-16GB",
    "hike05/vodka-macos-m1-patch",
    "dttdrv/mullion",
    "zzoko/larp-macos",
)
# Cross-platform ecosystem tools monitored in compact release/macOS-only mode (avoids Windows support ticket noise)
# Why: PastiiJay/klbf-lab (HTTP 451, author stepped back) pruned in v2.5.0
ECOSYSTEM_TOOL_WATCH = (
    "dazacode/vilauncher",
    "JzM1ckey/AmericasLauncher-MacOS",
    "metalsharp/MetalSharp-Wine",
    "metalsharp/MetalVulkan",
    "zidhuship/silvex",
    "MandyFR/mandy",
    "LuckyHead11/ViceLauncher",
)
# Specific non-default feature branches actively developing Mac/Metal backends
# Why: Pruned HTTP 451 PigBun branches in v2.6.0; pruned HTTP 451 2vv22mchg6-star/VIctory-macOS & LeonMarzollDev/VIctory-macOS in v2.8.0; removed duplicate froziiik/strongmetal@main in v2.10.0
EXTRA_MAC_BRANCH_WATCH = (
    ("BareMetalVI/BareMetalVI", "beta"),
    ("srt54558/macbox-gdk", "beta"),
    ("AnyTogether/AnyPS5-ARM", "native-arm64"),
)
# Repos whose non-default branches are discovered dynamically via /branches (ETag 304 cached)
DYNAMIC_BRANCH_WATCH_REPOS = ("srt54558/macbox-gdk", "sahib453/WinMac")
MIGRATION_SIGNALS = (
    r"vodka\.build|oceanport\.site|larpcity\.xyz|hedgehogwsi|xbox-metal-layer|shadeslyf|jasonbotterill|leonidamp|mastframework|metalsharp|m4vice|silvex|silica01|anachronic|coroq|sebmac|hybridmac|thehandsomeshr3k|xnative|everycardcollected|cnf-macos|txcsoff|vicelauncher|getmandy"
)
# Why: Require explicit port/clean-room/technical tokens to drop generic macOS launchers
RE_DISCOVER_RELEVANT = re.compile(
    rf"\b({MIGRATION_SIGNALS}|vi?ctory(?:[\s-]*macos|[\s-]*metal|[\s-]*sebmac)?|scarlett(?:mac)?|leonida|mandy|xcl|xenora|xsxemu|kyty(?:ps5)?|metaspero|anyps5(?:-(?:arm|osx))?|"
    r"ppsa(?:38500)?|gta\s*(?:6|vi)|gtavi|rage|rpf|rdna2?|gfx10|baremetal(?:vi)?|betterxen|halfwave|foxhound|winemetal|victorymetal|"
    r"libmetalirconverter|d3dmetal|metalfx|metalvi|game_scarlett_master|"
    r"3r1(?:-metalbridge|-native-metal)?|vicehex|veyra|metvl|gmac|florida_boot|d3d12_metal|bink-player|applepicker(?:vi)?|madeira|"
    r"macbox-?gdk|gdkrt|forjavi|larp-?macos|mullion|americaslauncher|strongmetal|metalbridge|darner|pengvin|bcpack|d3d12_xs|macbox_gpu|victory_gpu|victory_host|"
    r"winmac|sahib453|neonframes|stefan2142|metalx|saltignefer|zverdvd|animacustoms|rustory|larpcity-macos|"
    r"vodka-(?:macos|continued|x|ultra|reflection)|vodka\s*macos|mathiash98|zzoko|maaalrey|winmac\.app|mixvi|"
    r"florida[\s-]+driving[\s-]+sim|robinwithoutbatman|hybridmac|silica|mangrove|oceandrive|kerosene|vicehook|"
    r"xnative|everycardcollected|cnf-?macos|txcsoff|vicelauncher|getmandy|"
    r"crossarchitecture|arm64ec|fex(?:core)?|mtl4|d3dm_mtl4|metal\s*4)\b",
    re.I,
)
RE_DISCOVER_AMBIGUOUS_ONLY = re.compile(
    r"\b(?:silica|mangrove|vodka|metal|scarlett|crossarchitecture|arm64ec|fex(?:core)?|mullion|metal\s*4|mtl4|rage|rpf)\b",
    re.I,
)
RE_DISCOVER_STRONG_VI_ANCHOR = re.compile(
    r"\b(?:gta\s*(?:6|vi)|gtavi|leonida|vi?ctory(?:[\s-]*macos|[\s-]*metal|[\s-]*sebmac)?|scarlettmac|baremetalvi|macbox-?gdk|winmac|larp-?macos|"
    r"forjavi|strongmetal|betterxen|xenora|xsxemu|kyty(?:ps5)?|metaspero|anyps5(?:-(?:arm|osx))?|ppsa38500|"
    r"florida[\s-]+driving[\s-]+sim|hybridmac|vodka-(?:macos|continued|x|ultra|reflection)|"
    r"d3d12_metal|d3dm_mtl4|libmetalirconverter|game_scarlett_master|winemetal|victorymetal|"
    r"3r1(?:-metalbridge|-native-metal)?|neonframes|zverdvd|rustory|mixvi|oceandrive|vicehook|"
    r"xnative|everycardcollected|cnf-?macos|txcsoff|vicelauncher|getmandy|"
    r"kerosene-macos|mastframework|pengvin|darner|bcpack|rdna2|gfx10|xbox\s*series|gdkrt)\b",
    re.I,
)
RE_DISCOVER_MAC_ANCHOR = re.compile(
    r"\b(?:macos|osx|apple\s*silicon|m[1-6](?:\s*(?:pro|max|ultra|air))?|metal(?:fx)?|d3dmetal|"
    r"moltenvk|rosetta|arm64|gptk|crossover|wine)\b",
    re.I,
)
# Why: Drop known off-topic Mac launchers, non-VI game ports, Focusrite Scarlett audio app, spam bots, and generic GTA5/awesome-list repos from discovery
RE_OFFTOPIC_DISCOVER_REPO = re.compile(
    r"(xiv-on-mac|gw2-on-mac|jdrly/dxmt|astral-chain|darling-lol|what-to-beat|native-ports|"
    r"bridgeplay|playhub|arcane|gta5|playglide|saros-recomp|awesome-gta6-reverse-engineering|"
    r"macintofh4|macgacha|Echarnus/Cellar|sorane-dev/docs|gta6-gtavi-pc-port|scarlett-mix-desktop|church-media-tools|victory-faith|whisper|crabbyfiles)",
    re.I,
)
# Why: Dormant PS5 forks (AnyPS5-OSX, RINNECODER/*, madeira-anyps5, 24-65d idle) pruned in v2.4.2; upstream fork hunter catches them automatically if they wake up
EXTRA_PS5_WATCH = (
    "alamshafil/metaspero",  # Native ARM64 macOS PS5 emulator (KytyPS5 + FEXCore + MoltenVK)
    "AnyTogether/AnyPS5-ARM",
)

# Keep monitoring live upstream/reference PC repos (Dec 3 HTTP 451 mandy & xcl moved to KNOWN_404_MIRRORS)
UPSTREAM_WATCH_REPOS = []
KNOWN_404_MIRRORS = [
    "Marvisak/VIctory",
    "codec-d/cool_fox",
    "avatarmanz/VIctory-7900XTX",  # https://git.gtahub.st/github/avatarmanz--VIctory-7900XTX
    "ProjectLeonida/mandy",  # HTTP 451 on Dec 3; mirror live on git.gtahub.st
    "xcl-dev/xcl",  # HTTP 451 on Dec 3; mirror live on git.gtahub.st
]
# Optional mirror alias overrides when an active upstream moves owners on Forgejo.
GTAHUB_ALIAS_SLUGS = {}
FORGEJO_DIRECT_WATCH = (
    ("git.getmandy.ch", "Mandy/Mandy", "Mac+PC Upstream Mandy"),
    ("git.gtahub.st", "LITH/vodka-reflection-fixes", "PC Upstream VODKA/Anachronic"),
    ("git.gtahub.st", "ClemEsBot1/vodka-continued", "PC Upstream VODKA Continued"),
    ("git.gtahub.st", "InternalEXE/coroq", "PC Upstream Coroq"),
    ("git.gtahub.st", "baghdady92usa/WinMac", "Mac Fork"),
    ("git.gtahub.st", "baghdady92usa/Kerosene-macos", "Mac Tool"),
    ("git.gtahub.st", "baghdady92usa/vicehook-macos", "Mac Tool"),
    ("git.gtahub.st", "TrustNo1/Darner", "PC Upstream Darner"),
    ("git.gtahub.st", "github/git.larpcity.xyz--larpcity--larp", "PC Upstream LarpCity"),
    ("oceanport.site", "SpaYco/OceanDrive", "PC Upstream OceanDrive"),
)
RE_PC_MAC_CROSSOVER = re.compile(
    r"(\.pkg\b|\.dmg\b|macos[-_]?arm64|apple\s*silicon|mac\s*installer)",
    re.I,
)
FORGEJO_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"
)
# Core live Mac repos monitored directly via /forks because GitHub search omits forks by default
# Why: Updated in v2.9.4: baghdady92usa/larp-macos returns HTTP 451 on GitHub while its live mirror on git.gtahub.st is checked automatically via check_gtahub; v2.9.2 added mathiash98/vodka-macos & zzoko/larp-macos (v2.6.0 pruned Dec 3 HTTP 451/404 parents; pruned GitHub 404 froziiik/strongmetal on 2027-01-02)
CORE_MAC_FORK_PARENTS = (
    "0xjohnnydev/macbox-gdk",
    "srt54558/macbox-gdk",
    "mathiash98/vodka-macos",
    "zzoko/larp-macos",
    "BareMetalVI/BareMetalVI",
    "Deya012/VIvid",
    "devkingsos/ForjaVI",
    "EleshVaishnav/VIne",
    "fabriziodee/3r1-MetalBridge",
    "fabriziodee/3r1-Native-Metal",
    "MacosPorters/betterxen",
    "paveledits/ScarlettMac",
    "ranveersoni98/Xenora",
    "Aoody743/MetalVI",
    "AeroUp/scarlettmac-native",
    "sahib453/WinMac",
    "Stefan2142/macbox-gdk-neonframes",
    "saltignefer/MetalX",
    "Animacustoms/ZverDVD_M1_Max",
    "starsix55/rustory-vi",
    "mixVITeam/mixVI",
)
# Poll only live GitHub parents. Migrated repos are watched directly above.
UPSTREAM_FORK_HUNTER_PARENTS = (
    "boykopovar/AnyPS5",
    "larp-more-better/larp-more-better",
)
BOT_LOGINS = {"coderabbitai", "github-actions", "dependabot", "renovate", "mergify"}

# Regexes used to prioritize hardware telemetry and README deltas without extra API calls
MAC_HW_RE = re.compile(
    r"\b(m[1-6](?:\s*(?:pro|max|ultra|air))?|apple\s*silicon|mac\s*mini|macbook|macos|"
    r"metal(?:fx)?|d3dmetal|moltenvk|arm64|rosetta|16\s*gb|18\s*gb|24\s*gb|32\s*gb|36\s*gb|"
    r"48\s*gb|64\s*gb|128\s*gb|ps5|ppsa38500)\b",
    re.I,
)
STRICT_MAC_HW_RE = re.compile(
    r"\b(?:m[1-6](?:\s*(?:pro|max|ultra|air))?|apple\s*silicon|mac\s*(?:mini|studio|pro)|"
    r"macbook(?:\s*(?:pro|air))?|imac|ppsa38500|"
    r"(?:16|18|24|32|36|48|64|96|128|192|256|512)\s*g(?:b|ib)?\s+(?:mac|unified|ram|m[1-6])|"
    r"m[1-6]\w*\s+(?:16|18|24|32|36|48|64|96|128|192)\s*g(?:b|ib)?)\b",
    re.I,
)
METRIC_RE = re.compile(
    r"\b(\d+(?:\.\d+)?\s*fps|\d+(?:\.\d+)?\s*ms\b|playable|controls?|free\s*roam|save(?:d)?\s*game|"
    r"lit\s+world|sunlight|water|reflection|bvh|ray\s*trac|wave64|wave32|shader|oom|crash|hang|"
    r"lockup|menu|prologue|boat|prison|frame\s*\d+|check\s*#\d+)\b",
    re.I,
)
STRICT_BENCH_METRIC_RE = re.compile(
    r"\b(?:\d+(?:[.,]\d+)?\s*(?:native\s+|real\s+|avg\s+|med(?:ian)?\s+)?fps|"
    r"(?:frame|gpu|cpu|frametime|frame[_\s-]*time|med(?:ian)?|avg|p95|p99)?[\s:=_-]*\d+(?:[.,]\d+)?\s*ms\b|"
    r"(?:fps|frame_ms|gpu_ms|cpu_ms)\s*[:=]\s*\d+(?:[.,]\d+)?|"
    r"playable|prologue|boat|free[- ]?roam)\b",
    re.I,
)
RE_COMMIT_BULLET = re.compile(r"^-\s+(?:`[^`]+`\s+)?`[0-9a-f]{7,12}`\s+\(", re.I)
ORG_AUTHOR_ASSOCIATIONS = {"OWNER", "MEMBER", "COLLABORATOR"}
README_SIGNAL_RE = re.compile(
    r"\b(fps|ms\b|m[1-6]|gb\b|playable|status|tested|world|metal|metalfx|d3dmetal|moltenvk|"
    r"arm64|rosetta|bvh|wave64|water|reflection|free\s*roam|save|prologue|boat|prison|shader|crash|oom)\b",
    re.I,
)
DMCA_RE = re.compile(
    r"\b(take[- ]?two|rockstar|gta|grand\s+theft|leonida|vi?ctory|scarlett|xcl|belobug|"
    r"macbox|xenora|xsxemu|kyty|ppsa38500|foxhound|halfwave|"
    r"vodka|winmac|baremetal|strongmetal|larp|mandy|anyps5|florida[\s-]driving|hybridmac)\b",
    re.I,
)
RE_SPAM_ISSUE = re.compile(
    r"(download\s*&\s*guide|where\s+do\s+i\s+get\s+the\s+game|no\s+fake\s+surveys|"
    r"no\s+viruses|direct\s+playable\s+files|install\s+failed\s*\(see\s+the\s+log\)|"
    r"free\s+download\s+link|youtube\.com/@[a-z0-9_-]*release)",
    re.I,
)
# Why: Keep KytyPS5 & boykopovar/AnyPS5 Discussions strictly scoped to VI/PS5 so unrelated PS5 games never leak
RE_KYTY_VI_SIGNAL = re.compile(
    r"\b(ppsa38500|gta\s*(?:6|vi)|grand\s+theft\s+auto\s*(?:6|vi)|leonida|01\.002\.00[12])\b",
    re.I,
)
# Why: Mac/ARM64 AnyPS5 forks (AnyPS5-ARM, AnyPS5-OSX, RINNECODER, madeira-anyps5) legitimately discuss macOS/MoltenVK/FEX
RE_ANYPS5_MAC_SIGNAL = re.compile(
    r"\b(ppsa38500|gta\s*(?:6|vi)|leonida|macos|apple\s*silicon|moltenvk|metaldevice|native-arm64|m[1-6]\s*(?:pro|max|ultra|air)?|rosetta|fex)\b",
    re.I,
)
RE_PC_ARCH_SIGNAL = re.compile(
    r"\b(macos|apple\s*silicon|metal\b|moltenvk|wave32|wave64|ray\s*trac|dxr|hw_rt|"
    r"uma\b|unified\s*mem|in-?place|inplace|vram\s*budget|16\s*gb|8\s*gb|bcpack|"
    r"copy-?back|d3d12|release|v2026\.|v0\.\d+|frame\s*time|benchmark|\d+\s*fps)\b",
    re.I,
)
RE_TOOL_MAC_SIGNAL = re.compile(
    r"\b(macos|mac\b|apple\s*silicon|metal\b|d3dmetal|crossover|benchmark|release|"
    r"v\d+\.\d+|dualsense|save\s*protection|redesign|security)\b",
    re.I,
)
# Why: Strict Mac/Metal-only filter for PastiiJay/klbf-lab so Windows RX 9070 XT / 7700 XT issues never leak
RE_KLBF_MAC_SIGNAL = re.compile(
    r"\b(macos|mac\b|apple\s*silicon|rosetta|d3dmetal|metal\b|m[1-6]\s*(?:pro|max|ultra|air)?)\b",
    re.I,
)
RE_GROUNDWORK_SIGNAL = re.compile(
    r"\b(boot|first\s*frame|menu|world|metal\b|shader|fps|ms\b|retail|scarlett|"
    r"xbox|m[1-6]\b|apple\s*silicon|dxil|rdna|gfx10|playable|milestone|probe)\b",
    re.I,
)
RE_PLAYBOOK_GOLD = re.compile(
    r"BIF0|PageFault|SubmissionsIgnored|AGX:\s*NOP|MTLSharedEvent|CS_VALID|working_set|"
    r"IOGPUGroupMemory|fMemoryCountedSet|OutOfMemory|ARM64EC|FEX|lane\s*pair|simd_shuffle|"
    r"auto\s*exposure|RT_NO_PFV|DeviceAtomics64|\b0x100\b|v_perm_b32|keep_until_done|timer_pump|"
    r"cpu_union|gpu_gap|enc_cpu|A/B\b|score-bench\.sh|bench\.sh",
    re.I,
)
RE_FG_MENTION = re.compile(
    r"(?:"
    r"\b(?:frame[ -]*gen(?:eration)?|framegen|macframegen|afmf|"
    r"metalfx_f[gi]\s*[:=]\s*(?:1|on|true)|"
    r"lossless\s+scaling|"
    r"frame\s+interpolat(?:ed|ion)|interpolat(?:ed|ion)\s+(?:fps|frames?)|"
    r"displayed\s*fps|"
    r"fg(?:\s*\d+x|\s+(?:on|enabled|active|fps)|\s*[:=]\s*(?:1|on|true|enabled))|"
    r"(?:with|using|via|enable[ds]?|enabling|fps|m[1-6](?:\s*(?:pro|max|ultra|air))?)\s+fg(?!/\s*bg\b))\b"
    r"|\(\s*fg\s*\)"
    r")",
    re.I,
)
RE_FG_EXPLICIT_OFF = re.compile(
    r"(?:--no-fg|"
    r"\bmetalfx_f[gi]\s*[:=]\s*(?:0|off|false)\b|"
    r"\b(?:fg|frame[ -]*gen(?:eration)?|framegen)\s+(?:is\s+)?(?:off|disabled|excluded)\b|"
    r"\b(?:fg|frame[ -]*gen(?:eration)?|framegen)\s*[:=]\s*(?:0|off|false|excluded|disabled)\b|"
    r"\b(?:no|without|zero|not\s+using)\s+(?:fg|frame[ -]*gen(?:eration)?|framegen)\b)",
    re.I,
)
RE_REGRESSION_NEGATED = re.compile(
    r"\b(?:"
    r"(?:no|zero|0|without|non|free\s+of|fix(?:es|ed|ing)?|resolv(?:es|ed|ing)|"
    r"prevent(?:s|ed|ing)?|avoid(?:s|ed|ing)?|check(?:s|ed|ing)?|test(?:s|ed|ing)?|"
    r"guard(?:s|ed|ing)?(?:\s+against)?|catch(?:es|ing)?)"
    r"(?:[\s-]+\w+){0,3}[\s-]+regress(?:ed|ion|ions)?"
    r"|(?:add(?:s|ed|ing)?|have|has|with|write|wrote|include(?:s|d)?|and)\s+(?:a\s+)?regress(?:ion|ions)\s+(?:test|tests|check|for)"
    r"|regress(?:ion|ions)?[\s-]+(?:fix(?:es|ed)?|tests?|suite|check|guard|free)"
    r")\b",
    re.I,
)
RE_REGRESSION = re.compile(
    r"\b(?:regress(?:ed|ion|ions)?|fps\s+(?:drop(?:ped|s)?|loss)|performance\s+drop|"
    r"(?:drop(?:ped)?|fell)\s+from\s+\d+(?:[.,]\d+)?\s*(?:to|->)\s*\d+(?:[.,]\d+)?\s*fps)\b",
    re.I,
)
RE_PR_FIX_INTENT = re.compile(
    r"\b(?:fix(?:es|ed|ing)?|patch(?:es|ed|ing)?|resolve[ds]?|improve[ds]?|optimi[sz](?:e[ds]?|ing)|add(?:s|ed|ing)?|clean(?:up)?|refactor|feat)\b",
    re.I,
)
RE_EXPLICIT_REGRESSION_TITLE = re.compile(
    r"\b(?:revert\b|regress(?:ed|ion|ions)?\b|fps\s+(?:drop(?:ped|s)?|loss)\b|performance\s+drop\b)",
    re.I,
)
RE_BOILERPLATE_BATCH = re.compile(
    r"ported\s+from\s+the\s+core\s+team|tested\s+as\s+part\s+of\s+a\s+\d+-pr\s+batch",
    re.I,
)
RE_INBOX_MAC_PS5_KEEP = re.compile(
    rf"\b({MIGRATION_SIGNALS}|apple\s*silicon|macos|mac\b|macbook|mac\s*mini|m[1-6](?:\s*(?:pro|max|ultra|air))?|"
    r"metal\b|metalfx|d3dmetal|moltenvk|crossover|rosetta|arm64|gptk|winemetal|victorymetal|"
    r"mach_vm_remap|metalwatch|portwatch|ps5\s*(?:dump|recomp|port|emu|mac|arm|build|patch|sdk)|ppsa38500|kyty|metaspero|anyps5|sparkiv|vicehex|"
    r"veyra|macframegen|dmca|takedown|native-victory|scarlettmac|macbox|macbox-?gdk|gdkrt|forjavi|"
    r"halfwave|metalvi|betterxen|rustory|pigbun|baremetal|mar[eé]\b|mangrove|shitisix|deya012|solarthis|3r1|"
    r"xenora|xsxemu|mandy-macos|vilauncher|metvl|florida_boot|gmac|zarexdevs|cloverfield11|"
    r"madeira|anyps5-osx|rinnecoder|x64-arm64-aot|applepickervi|3r1-native-metal|darner|codeberg|codefloe|git\.gay|"
    r"sudomota|whosbasch|fruvss|ok_bite_67|rtfm_pls|zachshallbetter|salttoe6928|"
    r"0xjohnny|0xjohnnydev|johnnyfranks|0xrif0|sentaxic|annunziatabor|yomariano|pumpinator|aronsz26|"
    r"kingansham|eleshvaishnav|devkingsos|froziiik|strongmetal|metalbridge|mullion|radicle|vine-m5-metal|cnocnalog|ritr1t|tathatvama|anastasiskon|teamusec-krause|neitsab_fr|niviniyahi|wine\s*11\.23|sharpemu|larp-?macos|srt54558|baghdady92usa|1kristijan|americaslauncher|"
    r"winmac|sahib453|neonframes|stefan2142|sizzle_png|metalx|saltignefer|jolymmiels|zverdvd|animacustoms|dartersfloss|ahmet-dedeler|noobtechynerd|poenixman|amantechwiz|babyjiang7|larpcity-macos|kosmickrisp|arm64ec|fex\b|vodka-?macos|mathiash98|zzoko|maaalrey|goodshepard|winmac\.app|d3dm_mtl4|mtl4|crossarchitecture|metal\s*4|fitgirlremac|mixvi|florida[\s-]driving[\s-]sim|silica|hayt|direct-?air|mast\s*framework|mastframework|nethergamerhd|hybridmac|thehandsomeshr3k|victory-?sebmac|amd\s+redstone|tavern|oak\.radicle\.garden|seed\.radicle\.garden|winemsync)\b",
    re.I,
)
RE_INBOX_OFFTOPIC = re.compile(
    r"(qwen\s*code|cogact|hugging\s*face|arena\s*detection|inkling\s*2|glm[-\s]?\d|minimax\s*m\d|terminal-bench|vals\s*index|ppl/sptm|backbone\s*neo|"
    r"facebook\s+account|time\s+to\s+get\s+some\s+sleep|i\s+meant\s+today\s+when\s+i\s+wake|"
    r"powerbook\s+3400|in\s+firefox|iphone\s+18|groyper|can\s+we\s+ban|can\s+we\s+stop|"
    r"don't\s+give\s+a\s+fuck|without\s+a\s+license|god\s+of\s+war|overlord\s+in\s+hd|"
    r"ddr3|13\s+months\s+left|potato\s+build|john\s+ram|rickroll|shitpost|"
    r"metal\s+channel|rain\s+animation|how\s+i\s+refunded|replace\s+lucia|baseball\s+bat|"
    r"uncapped\s+v0\.\d|introducing\s+gtimea|morbianai|gemini\s+neon\s*4|pump\.fun|5\s+new\s+free\s+(?:github\s+)?repos|bagwork|rutracker)",
    re.I,
)
RE_INBOX_PC_SIGNAL = re.compile(
    rf"\b({MIGRATION_SIGNALS}|ray\s*trac|dxr|hardware\s*rt|unified\s*memory|uma\b|xmem|released|v0\.\d+|"
    r"v2026\.|pr\s*#\d+|frame\s*time|copy-?back|whiplash|foxhound|op-?lite|hotscarlett|"
    r"victory-nvidia|darner|pengvin|codefloe|rtx\s*50[89]0|rx\s*9070|rx\s*6700|benchmark|ghidra)\b",
    re.I,
)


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


def get_codeberg_token():
    val = os.environ.get("CODEBERG_TOKEN")
    if val and val.strip():
        return val.strip()
    if os.path.exists(CODEBERG_TOKEN_FILE):
        try:
            saved = open(CODEBERG_TOKEN_FILE, "r", encoding="utf-8").read().strip()
            if saved:
                return saved
        except Exception:
            pass
    return None


def reset_transport_state():
    """Reset per-host pacing and circuit-breaker dicts between runs or tests."""
    _HOST_NEXT_TS.clear()
    _HOST_FAILS.clear()
    _HOST_BROKEN.clear()


def load_json_required(path):
    """Read master data before touching the network, reports or cache."""
    path = Path(path)

    def reject_constant(value):
        raise ValueError(f"invalid JSON number {value}")

    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f, parse_constant=reject_constant)
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read required JSON {path}: {exc}") from exc
    if path.name in {"projects.json", "mac_tests.json", "pc_refs.json", "ps5_tools.json"}:
        if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
            raise ValueError(f"Invalid required JSON {path}: expected an array of objects")
    elif path.name in {"meta.json", "ecosystem.json"} and not isinstance(data, dict):
        raise ValueError(f"Invalid required JSON {path}: expected an object")
    return data


def load_json_safe(path, default):
    """Only the disposable cache and optional private watch may fall back."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def _is_cacheable_key(key):
    """Avoid caching ephemeral date-stamped /search/* URLs so /readme baselines are never evicted."""
    low = str(key or "").lower()
    if "/search/" in low and re.search(r"(?:pushed|updated|created)(?:%3a|:)", low):
        return False
    return True


def save_cache(cache):
    """Persist valid ETag and Radicle head-SHA entries (cap 1200) without ephemeral /search/ URLs."""
    try:
        valid = [
            (k, v)
            for k, v in cache.items()
            if _is_cacheable_key(k)
            and isinstance(v, dict)
            and (("etag" in v and "data" in v) or "radicle_head" in v)
        ]
        items = sorted(valid, key=lambda kv: kv[1].get("ts", 0), reverse=True)[:1200]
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


def is_benchmark_signal(text):
    """Return True when text contains strict Apple Silicon/PS5 hardware context and an explicit metric/milestone."""
    if not text:
        return False
    return bool(STRICT_MAC_HW_RE.search(text) and STRICT_BENCH_METRIC_RE.search(text))


def clean_multiline(text, limit=1400):
    """Preserve newlines and Markdown tables while stripping HTML comments, images, and excess whitespace."""
    if not text:
        return ""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"<img\b[^>]*>", "", text, flags=re.I)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r" {4,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text.strip()
    return (text[: limit - 3].rstrip() + "...") if len(text) > limit else text


def has_fg_warning(text):
    """An FG-off run cannot vouch for a second, interpolated result in the same record."""
    return bool(RE_FG_MENTION.search(RE_FG_EXPLICIT_OFF.sub("", text or "")))


class _ScoredHeadline(str):
    """String subclass storing a numeric priority score without changing headlines dict shape."""

    def __new__(cls, text, score=0):
        obj = super().__new__(cls, text)
        obj.score = score
        return obj


def _set_ranked_headline(headlines, key, label, score):
    prev = headlines.get(key)
    prev_score = getattr(prev, "score", -1) if prev is not None else -1
    if prev is None or score > prev_score:
        headlines[key] = _ScoredHeadline(label, score)


def record_candidate(headlines, source, text, second_mac=False, *, is_pr=False, state="", title=""):
    """Keep the highest-signal short lead per category. Unverified reports never change measured totals."""
    if not text or has_fg_warning(text) or "[⚠️ FG]" in text:
        return
    label = clean(f"{source} {text}".strip(), 125)
    has_hw = bool(STRICT_MAC_HW_RE.search(text))
    has_num_metric = bool(re.search(r"\b\d+(?:[.,]\d+)?\s*(?:fps|ms)\b", text, re.I))
    if second_mac:
        sec_score = 20 + (15 if has_hw else 0) + (15 if has_num_metric else 0) + (5 if not is_pr else 0)
        _set_ranked_headline(headlines, "second", label, sec_score)

    title_for_check = title or (text.splitlines()[0] if text else "")
    title_clean = RE_REGRESSION_NEGATED.sub("", title_for_check)
    body_clean = RE_REGRESSION_NEGATED.sub("", text)
    if is_pr:
        st_up = str(state or "").upper()
        is_fix_pr = (st_up == "MERGED") or bool(RE_PR_FIX_INTENT.search(title_for_check))
        if is_fix_pr:
            is_reg = bool(RE_EXPLICIT_REGRESSION_TITLE.search(title_clean))
        else:
            is_reg = bool(RE_EXPLICIT_REGRESSION_TITLE.search(title_clean)) or bool(RE_REGRESSION.search(body_clean))
    else:
        is_reg = bool(RE_REGRESSION.search(body_clean))

    if is_reg:
        reg_score = (
            (30 if not is_pr else 5)
            + (20 if has_num_metric else 0)
            + (15 if has_hw else 0)
            + (10 if RE_EXPLICIT_REGRESSION_TITLE.search(title_clean) else 0)
            + (5 if second_mac else 0)
        )
        _set_ranked_headline(headlines, "regression", label, reg_score)

    if has_hw and has_num_metric:
        bench_score = (
            20
            + (15 if second_mac else 0)
            + (10 if not is_pr else 0)
            + (5 if re.search(r"\bfps\b", text, re.I) else 0)
        )
        _set_ranked_headline(headlines, "benchmark", label, bench_score)


def score_deep_signal(slug, title, raw_body, user, self_reported_repos, author_association=""):
    """Score an issue/PR/comment for Auto-Deep-Dive extraction and 2nd-Mac verification detection."""
    owner = slug.split("/", 1)[0].lower() if "/" in slug else ""
    raw_body = raw_body or ""
    blob = f"{title} {raw_body}"
    assoc = str(author_association or "").strip().upper()
    is_second_mac = bool(
        self_reported_repos
        and slug.lower() in self_reported_repos
        and user
        and user.lower() != owner
        and assoc not in ORG_AUTHOR_ASSOCIATIONS
        and not is_bot_login(user)
        and STRICT_MAC_HW_RE.search(blob)
        and STRICT_BENCH_METRIC_RE.search(blob)
    )
    score = 0
    if is_second_mac:
        score += 40
    if ("|---" in raw_body or "| ---" in raw_body) and STRICT_BENCH_METRIC_RE.search(blob):
        score += 25
    if RE_PLAYBOOK_GOLD.search(blob):
        score += 20
    if is_benchmark_signal(blob) and len(raw_body) > 380:
        score += 15
    if RE_BOILERPLATE_BATCH.search(raw_body):
        score -= 20
    return (score, is_second_mac)


def get_header(headers, name):
    target = name.lower()
    for k, v in headers.items():
        if k.lower() == target:
            return v
    return None


def _decode_response_bytes(raw_bytes, headers):
    enc = str(get_header(headers or {}, "Content-Encoding") or "").lower()
    if "gzip" in enc and raw_bytes:
        try:
            raw_bytes = gzip.decompress(raw_bytes)
        except Exception:
            pass
    return raw_bytes.decode("utf-8", errors="replace")


def _format_http_error(code, payload, prefix=""):
    raw_msg = ""
    if isinstance(payload, dict):
        raw_msg = str(payload.get("message", "") or "")
    elif isinstance(payload, str):
        raw_msg = payload
    low_msg = raw_msg.lower()
    if "<html" in low_msg or "<!doctype" in low_msg:
        detail = f"HTTP {code} (HTML error page)"
    else:
        clean_msg = clean(raw_msg, 120)
        if code == 0:
            detail = clean_msg or "HTTP 0"
        else:
            detail = f"HTTP {code}: {clean_msg}" if clean_msg else f"HTTP {code}"
    return f"{prefix} {detail}".strip() if prefix else detail


def _record_gh_call(gh_stats, code, rh, hit, *, err_label=None, payload=None):
    """Record GitHub API call accurately without double-counting 304 cache hits inside ok."""
    if gh_stats is None:
        return
    rem = get_header(rh or {}, "X-RateLimit-Remaining")
    if rem is not None:
        gh_stats["rem"] = rem
    if hit or code == 304:
        gh_stats["hits"] += 1
    elif code == 200:
        gh_stats["ok"] += 1
    elif err_label and code not in (404, 451):
        gh_stats["errors"].append(_format_http_error(code, payload, err_label))


def _host_delay(host, path, discover=False):
    if host == "api.github.com":
        return 0.55 if "/search/" in path else 0.08
    if host == "codeberg.org":
        return 2.5 if discover else 1.5
    return _HOST_PACE_SECONDS.get(host, REQUEST_DELAY)


def _pace_host_before(host):
    now_ts = time.monotonic()
    next_ts = _HOST_NEXT_TS.get(host, 0.0)
    if next_ts > now_ts:
        time.sleep(next_ts - now_ts)


def _pace_host_after(host, delay):
    _HOST_NEXT_TS[host] = time.monotonic() + delay


def fetch_json(
    url,
    headers,
    cache=None,
    use_cache=True,
    timeout=18,
    *,
    soft_fail=False,
    discover=False,
):
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""

    if _HOST_BROKEN.get(host):
        return 0, {"message": f"host circuit-breaker open ({host}: {_HOST_BROKEN[host]})"}, {}, False
    if discover and _HOST_BROKEN.get((host, "discover")):
        return 429, {"message": _HOST_BROKEN[(host, "discover")]}, {}, False

    effective_cache = bool(use_cache and cache is not None and _is_cacheable_key(url))
    req_headers = dict(headers or {})
    # Clean-room transport safety: never send GitHub Authorization headers to non-api.github.com hosts
    if host != "api.github.com":
        for hk in list(req_headers.keys()):
            if hk.lower() == "authorization":
                val = str(req_headers[hk])
                if not (host == "codeberg.org" and val.startswith("token ")):
                    del req_headers[hk]
    if not any(hk.lower() == "accept-encoding" for hk in req_headers):
        req_headers["Accept-Encoding"] = "gzip"

    cached = cache.get(url) if effective_cache else None
    if cached and cached.get("etag"):
        req_headers["If-None-Match"] = cached["etag"]

    delay = _host_delay(host, path, discover=discover)
    max_attempts = 1 if soft_fail else 2
    for attempt in range(max_attempts):
        _pace_host_before(host)
        req = urllib.request.Request(url, headers=req_headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                r_headers = dict(resp.headers)
                raw = _decode_response_bytes(resp.read(), r_headers)
                data = json.loads(raw)
                _pace_host_after(host, delay)
                _HOST_FAILS[host] = 0
                if effective_cache:
                    etag = get_header(r_headers, "ETag")
                    if etag:
                        cache[url] = {"etag": etag, "data": data, "ts": time.time()}
                return resp.status, data, r_headers, False
        except urllib.error.HTTPError as e:
            r_headers = dict(e.headers) if e.headers else {}
            _pace_host_after(host, delay)
            if e.code == 304 and cached is not None:
                cached["ts"] = time.time()
                _HOST_FAILS[host] = 0
                return 304, cached["data"], r_headers, True
            raw = _decode_response_bytes(e.read(), r_headers)
            try:
                data = json.loads(raw)
            except Exception:
                data = {"message": raw[:180]}
            if e.code == 429:
                retry_after = None
                ra_hdr = get_header(r_headers, "Retry-After")
                if ra_hdr is not None:
                    try:
                        retry_after = float(str(ra_hdr).strip())
                    except ValueError:
                        retry_after = None
                if (
                    not discover
                    and attempt + 1 < max_attempts
                    and retry_after is not None
                    and 0 < retry_after <= 5.0
                ):
                    time.sleep(retry_after)
                    continue
                _HOST_BROKEN[(host, "discover")] = "HTTP 429 rate limited"
                _HOST_FAILS[host] = _HOST_FAILS.get(host, 0) + 1
                if _HOST_FAILS[host] >= 2:
                    _HOST_BROKEN[host] = "HTTP 429 rate limited"
                return 429, data, r_headers, False
            if e.code in (502, 503, 504) and attempt + 1 < max_attempts:
                time.sleep(1.5)
                continue
            if 500 <= e.code < 600:
                _HOST_FAILS[host] = _HOST_FAILS.get(host, 0) + 1
                if _HOST_FAILS[host] >= 2:
                    _HOST_BROKEN[host] = _format_http_error(e.code, data)
            else:
                _HOST_FAILS[host] = 0
            return e.code, data, r_headers, False
        except Exception as e:
            _pace_host_after(host, delay)
            err_msg = f"{type(e).__name__}: {clean(str(e), 90)}"
            if attempt + 1 < max_attempts:
                time.sleep(1.5)
                continue
            _HOST_FAILS[host] = _HOST_FAILS.get(host, 0) + 1
            if _HOST_FAILS[host] >= 2:
                _HOST_BROKEN[host] = err_msg
            return 0, {"message": err_msg}, {}, False
    return 0, {"message": "exhausted retries"}, {}, False


def fetch_graphql(query, gh_headers, timeout=15):
    """Execute a fail-soft GitHub GraphQL query using stdlib urllib.request (requires Bearer token)."""
    if not gh_headers.get("Authorization"):
        return 0, {"message": "no auth token"}
    host = "api.github.com"
    if _HOST_BROKEN.get(host):
        return 0, {"message": f"host circuit-breaker open ({host}: {_HOST_BROKEN[host]})"}
    req_headers = {
        "Authorization": gh_headers["Authorization"],
        "Content-Type": "application/json",
        "Accept-Encoding": "gzip",
        "User-Agent": gh_headers.get("User-Agent", f"MetalWatch-VI/{RADAR_VERSION}"),
    }
    payload = json.dumps({"query": query}).encode("utf-8")
    delay = _host_delay(host, "/graphql", discover=False)
    _pace_host_before(host)
    req = urllib.request.Request("https://api.github.com/graphql", data=payload, headers=req_headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            r_headers = dict(resp.headers)
            raw = _decode_response_bytes(resp.read(), r_headers)
            _pace_host_after(host, delay)
            _HOST_FAILS[host] = 0
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as e:
        r_headers = dict(e.headers) if e.headers else {}
        _pace_host_after(host, delay)
        raw = _decode_response_bytes(e.read(), r_headers)
        try:
            data = json.loads(raw)
        except Exception:
            data = {"message": raw[:180]}
        return e.code, data
    except Exception as e:
        _pace_host_after(host, delay)
        return 0, {"message": f"{type(e).__name__}: {clean(str(e), 90)}"}


def detect_pc_to_mac_crossover(repo_label, release_obj):
    """Detect macOS artifacts or Apple Silicon notes in PC upstream releases."""
    if not isinstance(release_obj, dict) or release_obj.get("draft"):
        return None
    tag = str(release_obj.get("tag_name") or release_obj.get("name") or "").strip()
    body = str(release_obj.get("body") or "")
    title = str(release_obj.get("name") or "")
    assets = release_obj.get("assets") or []
    matched_assets = []
    signals = []
    for a in assets:
        if not isinstance(a, dict):
            continue
        aname = str(a.get("name") or "").strip()
        if aname and RE_PC_MAC_CROSSOVER.search(aname):
            matched_assets.append(aname)
            for m in RE_PC_MAC_CROSSOVER.finditer(aname):
                signals.append(m.group(1).lower())
    for txt in (tag, title, body):
        for m in RE_PC_MAC_CROSSOVER.finditer(txt):
            signals.append(m.group(1).lower())
    uniq_signals = sorted(set(signals))
    if not uniq_signals:
        return None
    return {
        "repo": str(repo_label),
        "tag": tag or "(untagged)",
        "assets": matched_assets,
        "signals": uniq_signals,
    }


def _forgejo_headers(host):
    headers = {"User-Agent": FORGEJO_BROWSER_UA}
    if host == "codeberg.org":
        cb_tok = get_codeberg_token()
        if cb_tok:
            headers["Authorization"] = f"token {cb_tok}"
    return headers


def _forgejo_timeout_and_soft_fail(host):
    if host in FORGEJO_SOFT_FAIL_HOSTS:
        return 10, True
    return 30, False


def check_forgejo_repo(
    host,
    slug,
    role,
    since_dt,
    now,
    active_repos,
    deep_candidates=None,
    *,
    fetch_releases=True,
    active_key=None,
    crossover_hits=None,
):
    """Unified Forgejo/Gitea/Codeberg client with idle-skip, lightweight commits, and soft-fail support."""
    full = f"{host}/{slug}"
    base = f"https://{host}/api/v1/repos/{slug}"
    headers = _forgejo_headers(host)
    timeout, soft_fail = _forgejo_timeout_and_soft_fail(host)
    lines = [f"### `{full}`"]
    code, info, _, _ = fetch_json(base, headers, use_cache=False, timeout=timeout, soft_fail=soft_fail)
    if code != 200 or not isinstance(info, dict):
        status = _format_http_error(code, info) if code != 200 else "invalid metadata"
        lines.append(f"- ⚠️ {role} ({status})")
        return False, lines, status, False

    stars = info.get("stars_count", 0)
    default_branch = info.get("default_branch") or "main"
    updated_dt = parse_iso(info.get("updated_at"))
    lines.append(f"⭐ {stars} · rama `{default_branch}` · {role} · act.: **{time_ago(updated_dt, now)}**")

    if updated_dt is not None and updated_dt < (since_dt - timedelta(minutes=10)):
        lines.append("_Sin actividad relevante en esta ventana._")
        return True, lines, "OK", False

    errors = []

    def fetch_list(endpoint, query):
        url = f"{base}/{endpoint}?{query}"
        status, items, _, _ = fetch_json(url, headers, use_cache=False, timeout=timeout, soft_fail=soft_fail)
        if status != 200 or not isinstance(items, list):
            errors.append(_format_http_error(status, items, endpoint) if status != 200 else f"invalid {endpoint}")
            return []
        return [item for item in items if isinstance(item, dict)]

    commits = fetch_list("commits", "limit=20&stat=false&verification=false&files=false")
    releases = fetch_list("releases", "limit=5") if fetch_releases else []
    recent = []
    latest_tag = ""
    for rel in releases:
        if rel.get("draft"):
            continue
        tag = str(rel.get("tag_name") or rel.get("name") or "").strip()
        published = parse_iso(rel.get("published_at") or rel.get("created_at"))
        if not tag or (published and published > now):
            continue
        latest_tag = latest_tag or tag
        if not published or published < since_dt:
            continue
        age = time_ago(published, now)
        body = clean_multiline(clean_radar_text(rel.get("body") or ""), 500)
        source = "CODEBERG" if host == "codeberg.org" else "FORGEJO"
        title = f"NEW {source} RELEASE: `{tag}`"
        hit = detect_pc_to_mac_crossover(full, rel) if crossover_hits is not None else None
        if hit:
            crossover_hits.append(hit)
            title += " [PC-to-Mac Crossover]"
        recent.append(f"- 🚀 **{title}** (published {age})" + (f"\n{body}" if body else ""))
        if deep_candidates is not None:
            excerpt = f"{title} (published {age})" + (f"\n\n{body}" if body else "")
            deep_candidates.append((50, published.timestamp(), full, f"Release {tag}", slug.split("/")[0],
                                    age, False, "", excerpt))
    if latest_tag and not recent:
        lines[1] += f" · Latest release: `{latest_tag}`"

    for c in commits:
        co = c.get("commit") or {}
        dt = parse_iso((co.get("committer") or {}).get("date") or (co.get("author") or {}).get("date")
                       or c.get("created"))
        if dt and since_dt <= dt <= now:
            sha = (c.get("sha") or "")[:7]
            msg = clean((co.get("message") or "").partition("\n")[0], 130)
            recent.append(f"- `{sha}` ({time_ago(dt, now)}) **{msg or '(no msg)'}**")

    if recent:
        active_repos.add((active_key or full).lower())
        lines.extend(recent)
    if errors:
        lines.append("- ⚠️ " + ", ".join(errors))
    elif not recent:
        lines.append("_Sin actividad relevante en esta ventana._")
    return not errors, lines, ", ".join(errors) or "OK", bool(recent)


def check_gtahub(slug, since_dt, now, active_repos, *, skip_targets=(), prefer_github_mirror=None):
    owner, repo = slug.split("/", 1)
    aliases = GTAHUB_ALIAS_SLUGS.get(slug.lower())
    if prefer_github_mirror is None:
        prefer_github_mirror = slug.lower() in {s.lower() for s in KNOWN_404_MIRRORS}
    if aliases:
        targets = aliases
    elif prefer_github_mirror:
        targets = [
            ("git.gtahub.st", f"github/{owner}--{repo}"),
            ("git.gtahub.st", slug),
        ]
    else:
        targets = [
            ("git.gtahub.st", slug),
            ("git.gtahub.st", f"github/{owner}--{repo}"),
        ]
    last_err = "not found"
    for host, target in targets:
        if (host, target) in skip_targets:
            continue
        act_key = f"{host}/{target}" if aliases else slug
        ok, repo_lines, status, _ = check_forgejo_repo(
            host,
            target,
            "Mirror",
            since_dt,
            now,
            active_repos,
            fetch_releases=False,
            active_key=act_key,
        )
        if ok:
            lines = [f"- Mirror live: `https://{host}/{target}`"]
            commit_lines = ["  " + ln for ln in repo_lines[2:] if ln.startswith("- `")]
            lines.extend(commit_lines if commit_lines else ["  - Sin commits nuevos en el mirror en esta ventana."])
            return True, lines, "OK"
        last_err = status
    return False, [f"- Mirror check failed ({last_err})"], last_err


def check_codeberg(slug, since_dt, now):
    """Keep the original Codeberg result contract for callers."""
    candidates = []
    result = check_forgejo_repo("codeberg.org", slug, "Codeberg", since_dt, now, set(), candidates)
    return (*result, candidates)


def _parse_radicle_time(val):
    if isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0:
        try:
            return datetime.fromtimestamp(float(val), tz=timezone.utc)
        except (OSError, OverflowError, ValueError):
            return None
    if isinstance(val, str):
        if val.strip().isdigit():
            try:
                return datetime.fromtimestamp(float(val.strip()), tz=timezone.utc)
            except (OSError, OverflowError, ValueError):
                return None
        return parse_iso(val)
    return None


def _extract_radicle_meta(info, fallback_name=""):
    proj = (info.get("payloads") or {}).get("xyz.radicle.project")
    proj = proj if isinstance(proj, dict) else {}
    pdata = proj.get("data") if isinstance(proj.get("data"), dict) else {}
    pmeta = proj.get("meta") if isinstance(proj.get("meta"), dict) else {}
    rname = str(pdata.get("name") or info.get("name") or fallback_name or "").strip()
    desc = str(pdata.get("description") or info.get("description") or "").strip()
    branch = str(pdata.get("defaultBranch") or info.get("defaultBranch") or "main").strip()
    head = str(pmeta.get("head") or info.get("head") or "").strip()
    delegates = []
    for d in (info.get("delegates") or []):
        if isinstance(d, str) and d.startswith("did:"):
            delegates.append(d)
        elif isinstance(d, dict) and str(d.get("id") or "").startswith("did:"):
            delegates.append(str(d["id"]))
    return rname, desc, branch, head, delegates


def check_radicle_repo(rid, label, role, since_dt, now, active_repos, cache=None):
    """Watch a Radicle repository with head-SHA caching and seed fallback (never pages /api/v1/repos)."""
    headers = {"User-Agent": f"MetalWatch-VI/{RADAR_VERSION}"}
    used_seed = ""
    info = None
    last_err = "unreachable"
    for seed in RADICLE_SEEDS:
        url = f"https://{seed}/api/v1/repos/{rid}"
        code, data, _, _ = fetch_json(url, headers, use_cache=False, timeout=15)
        if code == 200 and isinstance(data, dict):
            used_seed = seed
            info = data
            break
        last_err = _format_http_error(code, data)

    lines = [f"### `radicle/{label}` (`{rid}`)"]
    if info is None:
        lines.append(f"- ⚠️ {role} ({last_err})")
        return False, lines, last_err, False, []

    rname, desc, branch, head, delegates = _extract_radicle_meta(info, fallback_name=label)
    seeding = info.get("seeding")
    seed_note = f" · {seeding} seeds" if isinstance(seeding, int) else ""
    head_short = f" · HEAD `{head[:7]}`" if head else ""
    lines.append(f"🌱 `{used_seed}` · `{rname}` · rama `{branch}`{head_short}{seed_note} · {role}")

    if not head:
        lines.append("_Sin actividad relevante en esta ventana._")
        return True, lines, "OK", False, delegates

    cache_key = f"radicle:head:{rid}"
    prev_entry = cache.get(cache_key) if isinstance(cache, dict) else None
    prev_head = prev_entry.get("radicle_head") if isinstance(prev_entry, dict) else None
    if prev_head and prev_head == head:
        prev_entry["ts"] = time.time()
        lines.append("_Sin cambios en HEAD en esta ventana (cache SHA)._")
        return True, lines, "OK", False, delegates

    c_url = f"https://{used_seed}/api/v1/repos/{rid}/commits?perPage=15"
    c_code, c_data, _, _ = fetch_json(c_url, headers, use_cache=False, timeout=15)
    raw_commits = c_data.get("commits") if isinstance(c_data, dict) else c_data
    if c_code != 200 or not isinstance(raw_commits, list):
        err = _format_http_error(c_code, c_data, "commits") if c_code != 200 else "invalid commits"
        lines.append(f"- ⚠️ {err}")
        return False, lines, err, False, delegates

    if isinstance(cache, dict):
        cache[cache_key] = {"radicle_head": head, "ts": time.time()}

    recent = []
    for item in raw_commits:
        if not isinstance(item, dict):
            continue
        co = item.get("commit") if isinstance(item.get("commit"), dict) else item
        committer = co.get("committer") if isinstance(co.get("committer"), dict) else {}
        author = co.get("author") if isinstance(co.get("author"), dict) else {}
        dt = (
            _parse_radicle_time(committer.get("time") or committer.get("date"))
            or _parse_radicle_time(author.get("time") or author.get("date"))
        )
        if dt and since_dt <= dt <= now:
            sha = str(co.get("id") or item.get("id") or item.get("sha") or "")[:7]
            summary = clean(str(co.get("summary") or co.get("message") or "").partition("\n")[0], 130)
            recent.append(f"- `{sha}` ({time_ago(dt, now)}) **{summary or '(no msg)'}**")

    if recent:
        active_repos.add(f"radicle/{rid}".lower())
        lines.extend(recent)
    else:
        lines.append("_Sin actividad relevante en esta ventana._")
    return True, lines, "OK", bool(recent), delegates


def check_readme_delta(slug, gh_headers, cache, gh_stats):
    """
    ETag-cached README.md delta watcher for active Mac/PS5 repos.
    Validates base64 + UTF-8 decoding BEFORE overwriting any cached baseline/ETag.
    """
    r_url = f"https://api.github.com/repos/{slug}/readme"
    prev_entry = dict(cache[r_url]) if (isinstance(cache, dict) and isinstance(cache.get(r_url), dict)) else None
    old_lines = None
    if prev_entry and isinstance(prev_entry.get("data"), dict):
        if isinstance(prev_entry["data"].get("lines"), list):
            old_lines = prev_entry["data"]["lines"]

    stage_cache = {r_url: dict(prev_entry)} if prev_entry else {}
    r_code, r_data, rh, hit = fetch_json(r_url, gh_headers, cache=stage_cache)
    _record_gh_call(gh_stats, r_code, rh, hit)
    if hit or r_code == 304:
        if isinstance(cache, dict) and isinstance(cache.get(r_url), dict):
            cache[r_url]["ts"] = time.time()
        return []
    if r_code != 200 or not isinstance(r_data, dict) or not r_data.get("content"):
        return []

    try:
        b64_clean = re.sub(r"\s+", "", str(r_data["content"]))
        if not b64_clean:
            return []
        raw_bytes = base64.b64decode(b64_clean, validate=True)
        raw_md = raw_bytes.decode("utf-8")
    except Exception:
        return []

    new_lines = []
    for ln in raw_md.splitlines():
        s = re.sub(r"\s+", " ", ln).strip()
        if not s or len(s) < 6:
            continue
        if s.startswith(("![", "<img", "---", "```")) or re.fullmatch(r"[\|\-\:\s]+", s):
            continue
        new_lines.append(s)

    etag = (stage_cache.get(r_url) or {}).get("etag") or get_header(rh or {}, "ETag")
    if isinstance(cache, dict) and etag:
        cache[r_url] = {"etag": etag, "data": {"lines": new_lines}, "ts": time.time()}

    if old_lines is None:
        sig = [clean(ln, 200) for ln in new_lines if README_SIGNAL_RE.search(ln)][:8]
        if sig:
            return ["**README baseline (señales clave):**\n" + "\n".join(f"- {ln}" for ln in sig)]
        return []

    old_set = set(old_lines)
    added = [ln for ln in new_lines if ln not in old_set]
    if not added:
        return []

    # Prioritize benchmark/status lines inside README changes
    ranked = sorted(added, key=lambda ln: (0 if README_SIGNAL_RE.search(ln) else 1))
    shown = [f"- {clean(ln, 210)}" for ln in ranked[:12]]
    return [f"**README actualizado ({len(added)} líneas nuevas):**\n" + "\n".join(shown)]


def check_non_default_pushes(slug, default_branch, since_dt, now, gh_headers, cache, gh_stats):
    """
    Fallback for repos that work on feature branches (e.g. mac/upstream-next, arm64) when
    pushed_at is fresh but the default branch had 0 new commits in window.
    """
    ev_url = f"https://api.github.com/repos/{slug}/events?per_page=100"
    code, events, rh, hit = fetch_json(ev_url, gh_headers, cache=cache)
    _record_gh_call(gh_stats, code, rh, hit)
    if code not in (200, 304) or not isinstance(events, list):
        return []

    lines = []
    for ev in events:
        if ev.get("type") != "PushEvent":
            continue
        dt = parse_iso(ev.get("created_at"))
        if not dt or not since_dt <= dt <= now:
            continue
        payload = ev.get("payload") or {}
        ref = str(payload.get("ref") or "").replace("refs/heads/", "")
        if not ref or ref == default_branch:
            continue
        gh_stats["active_repos"].add(slug.lower())
        actor = (ev.get("actor") or {}).get("login") or "?"
        commits = payload.get("commits") or []
        if commits:
            for c in commits[:4]:
                sha = (c.get("sha") or "")[:7]
                msg = clean((c.get("message") or "").splitlines()[0], 130)
                lines.append(f"- `{ref}` `{sha}` ({time_ago(dt, now)}) **{msg}** - *{actor}*")
        else:
            lines.append(f"- `{ref}` ({time_ago(dt, now)}) push ({payload.get('size', '?')} commits) - *{actor}*")
    if lines:
        return [f"**Pushes en otras ramas ({len(lines)}):**\n" + "\n".join(lines[:10])]
    return []


def inspect_github_repo(
    slug,
    since_dt,
    now,
    gh_headers,
    cache,
    gh_stats,
    gtahub_stats,
    include_comments=True,
    check_readme=False,
    body_limit=300,
    max_commits=14,
    max_prs=14,
    max_issues=12,
    max_comments=12,
    item_filter_re=None,
    compact_summary=False,
    strict_topic_filter=False,
    skip_mirror_probe=False,
    self_reported_repos=None,
    deep_candidates=None,
    headlines=None,
):
    out = [f"### `{slug}`"]
    code, info, rh, hit = fetch_json(f"https://api.github.com/repos/{slug}", gh_headers, cache=cache)
    _record_gh_call(gh_stats, code, rh, hit)

    if code in (404, 451):
        gh_stats["known_or_gone"].append(f"{slug} (HTTP {code})")
        if skip_mirror_probe:
            out.append(f"⚠️ GitHub HTTP {code} (conocido, sin mirror en `git.gtahub.st`).")
            return out
        out.append(f"⚠️ GitHub HTTP {code} - comprobando `git.gtahub.st`:")
        ok, m_lines, m_status = check_gtahub(slug, since_dt, now, gh_stats["active_repos"])
        gtahub_stats["checks"] += 1
        if not ok:
            gtahub_stats["errors"].append(f"{slug}: {m_status}")
        out.extend(m_lines)
        return out

    if code not in (200, 304) or not isinstance(info, dict):
        err_detail = _format_http_error(code, info, slug)
        gh_stats["errors"].append(err_detail)
        out.append(f"⚠️ Error GitHub {err_detail}")
        return out

    stars = info.get("stargazers_count", 0)
    default_branch = info.get("default_branch") or "main"
    pushed_dt = parse_iso(info.get("pushed_at"))
    out.append(f"⭐ {stars} · rama `{default_branch}` · último push: **{time_ago(pushed_dt, now)}**")

    sections = []
    has_recent_push = bool(pushed_dt and pushed_dt >= (since_dt - timedelta(minutes=5)))
    if pushed_dt and since_dt <= pushed_dt <= now:
        gh_stats["active_repos"].add(slug.lower())

    # 1. Commits on default branch (prioritize signal commits when item_filter_re is active, always keep latest SHA)
    c_lines = []
    if has_recent_push:
        c_code, commits, rh, hit = fetch_json(
            f"https://api.github.com/repos/{slug}/commits?per_page=100&page=1", gh_headers, cache=cache
        )
        _record_gh_call(gh_stats, c_code, rh, hit)
        if c_code in (200, 304) and isinstance(commits, list):
            all_c = []
            for idx_c, c in enumerate(commits):
                co = c.get("commit") or {}
                dt = parse_iso((co.get("committer") or {}).get("date") or (co.get("author") or {}).get("date"))
                if not dt or not since_dt <= dt <= now:
                    continue
                gh_stats["active_repos"].add(slug.lower())
                sha = (c.get("sha") or "")[:7]
                lines_msg = (co.get("message") or "").strip().splitlines()
                title = clean(lines_msg[0] if lines_msg else "(no msg)", 135)
                author = (c.get("author") or {}).get("login") or (co.get("author") or {}).get("name") or "?"
                line = f"- `{sha}` ({time_ago(dt, now)}) **{title}** - *{author}*"
                matched = (item_filter_re is None) or (idx_c < 2) or bool(item_filter_re.search(title))
                all_c.append((matched, line))
            if all_c:
                kept_c = [ln for m, ln in all_c if m][:max_commits]
                if kept_c:
                    suffix = f" ({len(kept_c)}/{len(all_c)} relevantes)" if len(kept_c) < len(all_c) else f" ({len(all_c)})"
                    sections.append(f"**Commits{suffix}:**\n" + "\n".join(kept_c))
                c_lines = kept_c

        # Why: Repos that push docs/CI to main and active Metal/ARM64 code to feature branches (e.g. mac/livetr)
        # often have <=2 commits on main; still inspect non-default branch pushes so real code isn't skipped.
        if has_recent_push and include_comments and len(c_lines) <= 2:
            sections.extend(check_non_default_pushes(slug, default_branch, since_dt, now, gh_headers, cache, gh_stats))

        if check_readme:
            sections.extend(check_readme_delta(slug, gh_headers, cache, gh_stats))

    # 2. Issues & PRs (spam-filtered, benchmark-prioritized, optional topic filter for noisy/PC/multi-game repos)
    spam_issue_nums = set()
    i_url = f"https://api.github.com/repos/{slug}/issues?state=all&sort=updated&direction=desc&per_page=100&page=1"
    i_code, issues, rh, hit = fetch_json(i_url, gh_headers, cache=cache)
    _record_gh_call(gh_stats, i_code, rh, hit)
    any_updated_issue = True
    if i_code in (200, 304) and isinstance(issues, list):
        any_updated_issue = False
        pr_rows, is_rows = [], []
        total_prs, total_issues = 0, 0
        for it in issues:
            udt = parse_iso(it.get("updated_at"))
            if not udt or not since_dt <= udt <= now:
                continue
            any_updated_issue = True
            num = str(it.get("number"))
            title = clean(it.get("title") or "", 135)
            raw_body = it.get("body") or ""
            blob = f"{title} {raw_body}"
            if RE_SPAM_ISSUE.search(blob):
                spam_issue_nums.add(num)
                continue
            # Why: Skip automated bot issues/PRs (e.g. github-actions[bot] test matrices)
            user = (it.get("user") or {}).get("login", "?")
            if is_bot_login(user):
                continue
            is_pr = "pull_request" in it
            if is_pr:
                total_prs += 1
            else:
                total_issues += 1
            # Why: Multi-game/multi-tool repos require topic match BEFORE benchmark keywords can rescue an item
            topic_hit = True if item_filter_re is None else bool(item_filter_re.search(blob))
            if strict_topic_filter and not topic_hit:
                continue
            is_bench = is_benchmark_signal(blob)
            if not strict_topic_filter and item_filter_re is not None and not is_bench and not topic_hit:
                continue
            gh_stats["active_repos"].add(slug.lower())
            cdt = parse_iso(it.get("created_at"))
            if is_pr and (it.get("pull_request") or {}).get("merged_at"):
                st = "MERGED"
            else:
                st = (it.get("state") or "?").upper()
            tag = "NEW " if (cdt and cdt >= since_dt) else ""
            b_lim = max(body_limit, 360) if (is_bench and not compact_summary) else body_limit
            body = clean(raw_body, b_lim)
            bench_mark = "📊 " if is_bench else ""
            assoc = it.get("author_association") or ""
            d_score, is_2nd = score_deep_signal(slug, title, raw_body, user, self_reported_repos, author_association=assoc)
            if headlines is not None:
                record_candidate(headlines, f"{slug} #{num}", blob, is_2nd, is_pr=is_pr, state=st, title=title)
            fg_tag = " [⚠️ FG]" if has_fg_warning(blob) else ""
            verify_tag = "🎯 2ND-MAC " if is_2nd else ""
            line = f"- {verify_tag}{bench_mark}{tag}**#{num} [{st}]** ({time_ago(udt, now)}) **{title}** - *{user}*{fg_tag}"
            if body and (is_bench or (not compact_summary and cdt and cdt >= since_dt)):
                line += f" · _{body}_"
            prio = -1 if is_2nd else (0 if is_bench else (1 if st == "MERGED" else 2))
            (pr_rows if is_pr else is_rows).append((prio, -udt.timestamp(), line))
            min_deep_len = 80 if is_2nd else 360
            if deep_candidates is not None and d_score >= 30 and len(raw_body) > min_deep_len:
                deep_candidates.append(
                    (d_score, udt.timestamp(), slug, f"#{num} [{st}]", user, time_ago(udt, now), is_2nd, fg_tag, clean_multiline(raw_body, 1400))
                )

        pr_rows.sort(key=lambda x: (x[0], x[1]))
        is_rows.sort(key=lambda x: (x[0], x[1]))
        if pr_rows:
            shown_prs = [r[2] for r in pr_rows[:max_prs]]
            sfx = f" ({len(shown_prs)}/{total_prs} relevantes)" if len(shown_prs) < total_prs else f" ({total_prs})"
            sections.append(f"**PRs{sfx}:**\n" + "\n".join(shown_prs))
        elif total_prs and item_filter_re is not None:
            sections.append(f"_PRs en ventana: {total_prs} (0 con señal relevante filtrada)._")
        if is_rows:
            shown_is = [r[2] for r in is_rows[:max_issues]]
            sfx = f" ({len(shown_is)}/{total_issues} relevantes)" if len(shown_is) < total_issues else f" ({total_issues})"
            sections.append(f"**Issues{sfx}:**\n" + "\n".join(shown_is))
        elif total_issues and item_filter_re is not None:
            sections.append(f"_Issues en ventana: {total_issues} (0 con señal relevante filtrada)._")

    # 3. Human comments on Issues/PRs (skip bots, spam issues, and off-topic noise)
    if include_comments and any_updated_issue:
        cm_url = f"https://api.github.com/repos/{slug}/issues/comments?sort=updated&direction=desc&per_page=100&page=1"
        cm_code, comments, rh, hit = fetch_json(cm_url, gh_headers, cache=cache)
        _record_gh_call(gh_stats, cm_code, rh, hit)
        if cm_code in (200, 304) and isinstance(comments, list):
            parsed_comments = []
            for cm in comments:
                user = (cm.get("user") or {}).get("login", "?")
                if is_bot_login(user):
                    continue
                issue_num = (cm.get("issue_url") or "").rstrip("/").split("/")[-1]
                if issue_num in spam_issue_nums:
                    continue
                dt = parse_iso(cm.get("updated_at") or cm.get("created_at"))
                if not dt or not since_dt <= dt <= now:
                    continue
                raw_body = cm.get("body") or ""
                if RE_SPAM_ISSUE.search(raw_body):
                    continue
                # Why: Enforce strict topic match before benchmark rescue on noisy multi-game repos
                topic_hit = True if item_filter_re is None else bool(item_filter_re.search(raw_body))
                if strict_topic_filter and not topic_hit:
                    continue
                is_bench = is_benchmark_signal(raw_body)
                if not strict_topic_filter and item_filter_re is not None and not is_bench and not topic_hit:
                    continue
                body = clean(raw_body, 360 if is_bench else 200)
                if not body or (len(body) < 16 and not re.search(r"[\d#]", body)):
                    continue
                gh_stats["active_repos"].add(slug.lower())
                cm_assoc = cm.get("author_association") or ""
                d_score, is_2nd = score_deep_signal(slug, f"#{issue_num}", raw_body, user, self_reported_repos, author_association=cm_assoc)
                if headlines is not None:
                    record_candidate(headlines, f"{slug} #{issue_num}", raw_body, is_2nd, is_pr=False)
                fg_tag = " [⚠️ FG]" if has_fg_warning(raw_body) else ""
                verify_tag = "🎯 2ND-MAC " if is_2nd else ""
                prefix = "📊 " if is_bench else ""
                c_prio = -1 if is_2nd else (0 if is_bench else 1)
                parsed_comments.append(
                    (c_prio, -dt.timestamp(), f"- {verify_tag}{prefix}**#{issue_num}** ({time_ago(dt, now)}, *{user}*){fg_tag}: {body}")
                )
                min_deep_len = 80 if is_2nd else 360
                if deep_candidates is not None and d_score >= 30 and len(raw_body) > min_deep_len:
                    deep_candidates.append(
                        (d_score, dt.timestamp(), slug, f"#{issue_num} (comment)", user, time_ago(dt, now), is_2nd, fg_tag, clean_multiline(raw_body, 1400))
                    )
            if parsed_comments:
                parsed_comments.sort(key=lambda x: (x[0], x[1]))
                cm_lines = [row[2] for row in parsed_comments[:max_comments]]
                sfx = f" ({len(cm_lines)}/{len(parsed_comments)})" if len(cm_lines) < len(parsed_comments) else f" ({len(parsed_comments)})"
                sections.append(f"**Comentarios recientes{sfx}:**\n" + "\n".join(cm_lines))

    if sections:
        out.extend(sections)
    else:
        out.append("_Sin actividad relevante en esta ventana._")
    return out


def check_github_notifications(now, gh_headers, gh_stats):
    """
    Poll unread GitHub /notifications (mentions, replies in external repos or closed issues)
    so the owner never needs to open the GitHub Notifications inbox manually.
    Prioritizes high-signal reasons before consuming comment-body fetches.
    Fails soft if the gh token lacks the `notifications` scope.
    """
    if not gh_headers.get("Authorization"):
        return ["_Sin token GitHub para leer notificaciones._"]

    url = "https://api.github.com/notifications?all=false&per_page=30"
    code, notifs, rh, _ = fetch_json(url, gh_headers, use_cache=False)
    _record_gh_call(gh_stats, code, rh, False)
    if code in (401, 403):
        return ["_Sin permiso `notifications` en `gh` (ejecuta una vez: `gh auth refresh -h github.com -s notifications`)._"]
    if code != 200 or not isinstance(notifs, list):
        return [f"_Error consultando `/notifications` ({_format_http_error(code, notifs)})._"]

    if not notifs:
        return ["_Sin notificaciones ni menciones pendientes._"]

    prio_rank = {
        "mention": 0,
        "team_mention": 0,
        "author": 1,
        "comment": 1,
        "assign": 2,
        "review_requested": 2,
        "state_change": 3,
    }
    def _sort_key(n):
        udt = parse_iso(n.get("updated_at"))
        ts = udt.timestamp() if udt else 0.0
        return (prio_rank.get(n.get("reason") or "", 9), -ts)

    ordered = sorted(notifs, key=_sort_key)
    out = []
    fetched_bodies = 0
    for n in ordered[:20]:
        tid = n.get("id") or "?"
        reason = n.get("reason") or "?"
        repo = (n.get("repository") or {}).get("full_name") or "?"
        subj = n.get("subject") or {}
        s_type = subj.get("type") or ""
        title = clean(subj.get("title") or "", 120)
        s_url = subj.get("url") or ""
        m_num = re.search(r"/(?:issues|pulls|discussions)/(\d+)$", s_url)
        ref = f"`{repo}` **#{m_num.group(1)}**" if m_num else f"`{repo}`"
        udt = parse_iso(n.get("updated_at"))
        icon = "🔔 " if reason in ("mention", "team_mention", "comment", "author") else ""
        line = f"- {icon}[`{reason}`] {ref} ({time_ago(udt, now)}, thread `{tid}`): **{title}**"
        c_url = subj.get("latest_comment_url")
        c_parsed = urllib.parse.urlparse(str(c_url or ""))
        is_safe_gh_url = (c_parsed.scheme == "https" and (c_parsed.hostname or "").lower() == "api.github.com")
        skip_body = reason == "ci_activity" or s_type in ("Release", "Commit", "CheckSuite")
        if is_safe_gh_url and not skip_body and fetched_bodies < 10:
            c_code, c_data, c_rh, _ = fetch_json(c_url, gh_headers, use_cache=False)
            _record_gh_call(gh_stats, c_code, c_rh, False)
            if c_code == 200 and isinstance(c_data, dict):
                fetched_bodies += 1
                c_user = (c_data.get("user") or {}).get("login") or "?"
                c_body = clean(c_data.get("body") or "", 600)
                if c_body:
                    line += f" | *{c_user}*: _{c_body}_"
        out.append(line)
    return out


def check_external_citations(own_repo, since_dt, now, gh_headers, cache, gh_stats):
    """
    Poll GitHub Search Issues API (1 cached call) for external Issues/PRs citing
    metalwatch-vi or metalwatch-vi.github.io without directly @mentioning the account.
    """
    if not gh_headers.get("Authorization"):
        return []
    from urllib.parse import quote
    q = quote(f'"metalwatch-vi" -repo:{own_repo}', safe="")
    url = f"https://api.github.com/search/issues?q={q}&sort=updated&order=desc&per_page=10"
    code, data, rh, hit = fetch_json(url, gh_headers, cache=cache)
    _record_gh_call(gh_stats, code, rh, hit)
    if code not in (200, 304) or not isinstance(data, dict):
        return []

    eff_since = min(since_dt, now - timedelta(hours=36))
    out = []
    for it in (data.get("items") or [])[:10]:
        udt = parse_iso(it.get("updated_at"))
        if udt and udt < eff_since:
            continue
        repo_url = it.get("repository_url") or ""
        m_repo = re.search(r"/repos/([^/]+/[^/]+)$", repo_url)
        repo_slug = m_repo.group(1) if m_repo else "?"
        num = it.get("number") or "?"
        state = it.get("state") or "?"
        title = clean(it.get("title") or "", 110)
        html_url = it.get("html_url") or ""
        user = (it.get("user") or {}).get("login") or "?"
        out.append(f"- `{repo_slug}` **#{num}** ({state}, by `{user}`, {time_ago(udt, now)}): **{title}** ({html_url})")
    return out


def check_own_repo_inbox(repo_slug, since_dt, now, gh_headers, cache, gh_stats):
    """
    Poll open Issues/PRs and recent human comments on MetalWatch-VI's own repository.
    Why: Eliminates manual GitHub Issue checks by surfacing every unresolved submission
    at the top of briefing_ia.md until explicitly closed (ETag 304 cached).
    """
    if not is_github_slug(repo_slug):
        return ["_repo_slug no configurado en data/meta.json._"]

    out = []
    i_url = f"https://api.github.com/repos/{repo_slug}/issues?state=open&sort=updated&direction=desc&per_page=100"
    code, items, rh, hit = fetch_json(i_url, gh_headers, cache=cache)
    _record_gh_call(gh_stats, code, rh, hit)
    if code in (200, 304) and isinstance(items, list):
        for it in items:
            num = it.get("number")
            kind = "PR" if "pull_request" in it else "ISSUE"
            title = clean(it.get("title") or "", 140)
            user = (it.get("user") or {}).get("login", "?")
            cdt = parse_iso(it.get("created_at"))
            udt = parse_iso(it.get("updated_at"))
            tag = "NEW " if (cdt and cdt >= since_dt) else ""
            body = clean(it.get("body") or "", 4000)
            line = f"- {tag}**{kind} #{num} [OPEN]** (act. {time_ago(udt, now)}) **{title}** - *{user}*"
            if body:
                line += f" · _{body}_"
            out.append(line)
    elif code != 0:
        err_detail = _format_http_error(code, items, f"{repo_slug} issues")
        gh_stats["errors"].append(err_detail)
        out.append(f"⚠️ Error leyendo issues propios {err_detail}")

    cm_url = f"https://api.github.com/repos/{repo_slug}/issues/comments?sort=updated&direction=desc&per_page=100"
    cm_code, comments, rh, hit = fetch_json(cm_url, gh_headers, cache=cache)
    _record_gh_call(gh_stats, cm_code, rh, hit)
    if cm_code in (200, 304) and isinstance(comments, list):
        cm_lines = []
        for cm in comments:
            user = (cm.get("user") or {}).get("login", "?")
            if is_bot_login(user):
                continue
            dt = parse_iso(cm.get("updated_at") or cm.get("created_at"))
            if not dt or dt < since_dt:
                continue
            issue_num = (cm.get("issue_url") or "").rstrip("/").split("/")[-1]
            body = clean(cm.get("body") or "", 2500)
            if body:
                cm_lines.append(f"- Comentario en **#{issue_num}** ({time_ago(dt, now)}, *{user}*): {body}")
        if cm_lines:
            out.append("**Comentarios recientes en repo propio:**\n" + "\n".join(cm_lines[:12]))

    return out if out else ["_Sin Issues/PRs abiertos ni comentarios nuevos en el repo propio._"]


def check_dmca_takedowns(since_dt, now, gh_headers, cache, gh_stats):
    """
    Watch github/dmca commits per YYYY/MM path so month rollovers (days 1-4 or cross-month
    windows) and high-volume DMCA months (>1,000 files) never miss Take-Two/Rockstar notices.
    """
    dmca_since = min(since_dt, now - timedelta(hours=48))
    since_day_iso = dmca_since.strftime("%Y-%m-%dT00:00:00Z")

    months = [(now.year, now.month)]
    if now.day <= 4 or (dmca_since.year, dmca_since.month) != (now.year, now.month):
        prev_month_end = now.replace(day=1) - timedelta(days=1)
        prev_ym = (prev_month_end.year, prev_month_end.month)
        if prev_ym not in months:
            months.append(prev_ym)
    if (dmca_since.year, dmca_since.month) not in months:
        months.append((dmca_since.year, dmca_since.month))

    hits = []
    seen_dmca = set()
    any_ok = False
    for y, m in months:
        url = (
            f"https://api.github.com/repos/github/dmca/commits?"
            f"path={y}/{m:02d}&since={since_day_iso}&per_page=100"
        )
        code, commits, rh, hit = fetch_json(url, gh_headers, cache=cache)
        _record_gh_call(gh_stats, code, rh, hit)
        if code not in (200, 304) or not isinstance(commits, list):
            continue
        any_ok = True
        for c in commits:
            if not isinstance(c, dict):
                continue
            co = c.get("commit") or {}
            dt = parse_iso((co.get("committer") or {}).get("date") or (co.get("author") or {}).get("date"))
            if not dt or dt < dmca_since:
                continue
            full_msg = clean(co.get("message") or "", 350)
            if DMCA_RE.search(full_msg):
                sha = (c.get("sha") or "")[:7]
                if sha and sha not in seen_dmca:
                    seen_dmca.add(sha)
                    hits.append(
                        f"- `{sha}` ({time_ago(dt, now)}): **{clean(full_msg, 180)}** - "
                        f"https://github.com/github/dmca/commit/{c.get('sha', '')}"
                    )
    if not any_ok and not hits:
        return ["_No se pudo consultar `github/dmca`._"]
    return hits if hits else ["_Sin avisos DMCA relacionados en `github/dmca` (últimas 48h)._"]


def extract_benchmark_digest(mac_ps5_blocks, inbox_text):
    """
    Build a balanced Apple Silicon & PS5 hardware benchmark digest from already-fetched
    text (zero extra API calls), skipping raw commit bullets and deduplicating comments cleanly.
    """
    seen = set()
    candidates = []
    for slug, block_lines in mac_ps5_blocks:
        slug_low = slug.lower()
        for raw_ln in block_lines:
            for ln in raw_ln.splitlines():
                s = ln.strip()
                if not s.startswith("-"):
                    continue
                if RE_COMMIT_BULLET.match(s):
                    continue
                if not is_benchmark_signal(s) or has_fg_warning(s) or "[⚠️ FG]" in s:
                    continue
                cleaned = clean(s.lstrip("- 📊").strip(), 230)
                title_part = re.sub(
                    r"^(?:🎯\s*2ND-MAC\s+)?(?:📊\s+)?(?:NEW\s+)?\*\*#\d+(?:\s+\[[^\]]+\])?\*\*\s*\([^)]+\)(?:\s*\[[^\]]+\])?\s*:?\s*",
                    "",
                    cleaned,
                )
                key = f"{slug_low}:{title_part[:48].lower()}"
                if key in seen:
                    continue
                seen.add(key)
                prio = 0 if "🎯 2ND-MAC" in s else (1 if "📊" in s else 2)
                candidates.append((prio, slug_low, f"- `{slug}`: {cleaned}"))
    if inbox_text:
        _, sections = parse_capture(inbox_text)
        records = [block for _, items in sections for block in items] or [inbox_text.splitlines()]
        for block in records:
            if has_fg_warning(" ".join(block)):
                continue
            for ln in block:
                s = ln.strip()
                if not is_benchmark_signal(s):
                    continue
                cleaned = clean(s.lstrip("->* ").strip(), 230)
                key = f"inbox:{cleaned[:48].lower()}"
                if key in seen:
                    continue
                seen.add(key)
                prio = 0 if "🎯 2ND-MAC" in s else (1 if "📊" in s else 2)
                candidates.append((prio, "inbox", f"- `inbox`: {cleaned}"))
    candidates.sort(key=lambda x: x[0])
    digest = []
    repo_counts = {}
    for _, slug_low, line in candidates:
        if repo_counts.get(slug_low, 0) >= 3:
            continue
        repo_counts[slug_low] = repo_counts.get(slug_low, 0) + 1
        digest.append(line)
        if len(digest) >= 22:
            break
    return digest


def format_auto_deep_dive(deep_candidates, max_items=8, max_per_repo=2):
    """Format top high-signal tables, 2nd-Mac candidates, and Playbook leads into an Auto-Deep-Dive section."""
    if not deep_candidates:
        return []
    ordered = sorted(deep_candidates, key=lambda x: (x[0], x[1]), reverse=True)
    seen = set()
    repo_counts = {}
    out = ["## Auto-Deep-Dive (Top High-Signal Tables & Playbook Leads)"]
    kept = 0
    for _, _, slug, ref_label, user, age, is_2nd, fg_tag, excerpt in ordered:
        slug_low = slug.lower()
        dedup_key = (slug_low, ref_label)
        if dedup_key in seen:
            continue
        if repo_counts.get(slug_low, 0) >= max_per_repo:
            continue
        seen.add(dedup_key)
        repo_counts[slug_low] = repo_counts.get(slug_low, 0) + 1
        verify_tag = "🎯 2ND-MAC " if is_2nd else ""
        out.append(f"### {verify_tag}`{slug}` {ref_label} (*{user}*, {age}){fg_tag}")
        out.append(excerpt)
        out.append("")
        kept += 1
        if kept >= max_items:
            break
    return out if kept else []


def check_launcher_release(slug, tracked_tag, gh_headers, cache, gh_stats, now, since_dt):
    """Check ETag-cached tagged GitHub Releases for a tracked ecosystem launcher."""
    url = f"https://api.github.com/repos/{slug}/releases?per_page=10"
    code, releases, rh, hit = fetch_json(url, gh_headers, cache=cache)
    _record_gh_call(gh_stats, code, rh, hit)
    if code not in (200, 304) or not isinstance(releases, list):
        return ([], None)
    rel = next((r for r in releases if isinstance(r, dict) and not r.get("draft") and not r.get("prerelease")), None)
    if not rel:
        return ([], None)
    tag_name = str(rel.get("tag_name") or "").strip()
    if not tag_name:
        return ([], None)
    if tag_name == tracked_tag:
        return ([f"_Latest tagged release: `{tag_name}` (synced in data/ecosystem.json)._"], None)
    pub_dt = parse_iso(rel.get("published_at") or rel.get("created_at"))
    if pub_dt and since_dt <= pub_dt <= now:
        gh_stats["active_repos"].add(slug.lower())
    pub_age = time_ago(pub_dt, now)
    body = clean_multiline(rel.get("body") or "", 500)
    lines = [f"- 🚀 **NEW TAGGED RELEASE: `{tag_name}`** (tracked in ecosystem.json: `{tracked_tag}`, published {pub_age})"]
    if body:
        lines.append(body)
    excerpt = f"NEW TAGGED RELEASE: `{tag_name}` (tracked in ecosystem.json: `{tracked_tag}`, published {pub_age})"
    if body:
        excerpt += f"\n\n{body}"
    owner = slug.split("/", 1)[0] if "/" in slug else slug
    ts = pub_dt.timestamp() if pub_dt else now.timestamp()
    cand = (50, ts, slug, f"Release {tag_name}", owner, pub_age, False, "", excerpt)
    return (lines, cand)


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
    Why: PortWatch tracker.json publishes `gta` and `groundwork` subfields rather than a
    precomputed scalar `score`. Never inspect GitHub `stats` (stars/forks/issues).
    """
    if not isinstance(entry, dict):
        return None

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
    return any(
        tok in blob
        # Match macOS-specific Leonida/Mandy forks without filtering out PC Leonida builds
        for tok in (
            "macos", "apple silicon", "scarlettmac", "macbox", "xcl-mac", "xenora", "xsxemu",
            "native-victory", "halfwave", "64bitmango", "mandy-macos", "leonida-macos",
        )
    )


def _is_mac_or_ps5_lead(entry):
    """Rescue macOS/Apple Silicon/PS5 leads present in PortWatch tracker.json without extra HTTP calls."""
    blob = " ".join(
        str(entry.get(k) or "")
        for k in ("name", "title", "repo", "slug", "platform", "os", "target", "notes", "summary", "badge", "url", "link")
    ).lower()
    return any(
        tok in blob
        # Keep macOS-specific tokens (mandy-macos / leonida-macos) so PC upstream entries stay separate
        for tok in (
            "macos", "apple silicon", "metal", "metalfx", "d3dmetal", "scarlettmac", "macbox",
            "xcl-mac", "xenora", "xsxemu", "native-victory", "halfwave", "64bitmango", "solarthis",
            "arnaldocarpi", "ps5", "kyty", "metaspero", "anyps5", "shadowdog", "ppsa38500", "moltenvk",
            "mandy-macos", "leonida-macos",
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
        return "-"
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


PUBLIC_DMCA_SUBS = (
    (re.compile(r"\bGrand\s+Theft\s+Auto\s+(?:VI|6)\b", re.I), "VI"),
    (re.compile(r"\bGTA\s*(?:VI|6)\b", re.I), "VI"),
    (re.compile(r"\bGTA\b", re.I), "VI"),
    (re.compile(r"\bRockstar(?:\s+Games)?\b", re.I), "the studio"),
)


def _sanitize_public_text(text):
    """
    Strip forbidden franchise/studio names from external PortWatch prose before writing
    data/pc_refs.json so auto-sync never violates MetalWatch-VI's strict anti-DMCA rule.
    """
    out = str(text or "")
    for pattern, repl in PUBLIC_DMCA_SUBS:
        out = pattern.sub(repl, out)
    return out


def _normalize_pc_top4_entry(entry, score_val, is_private_flag, existing_by_name):
    """
    Normalize a PortWatch public or private effort into MetalWatch's data/pc_refs.json schema.
    Why: Preserves curated `mirror_url` and `404` status (e.g. Belobug on git.gtahub.st) so
    automatic PortWatch syncs never wipe mirror links or revert 404 takedowns to "GitHub Public".
    """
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
            or "-"
        )
        if fps and fps.replace(".", "", 1).isdigit():
            fps = f"{fps} FPS avg"

    gpu = _format_gpu(entry.get("gpu"), existing_gpu=existing.get("gpu", ""))

    existing_status = str(existing.get("status") or "")
    if is_priv:
        status = existing_status or "No public code"
    elif "404" in existing_status or "451" in existing_status:
        status = existing_status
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
        else ("Lit world" if (render_num is not None and render_num >= 0.5) else (f"{render_num:.2f}" if render_num is not None else "-"))
    )
    stab_num = _parse_num(gta.get("stability"))
    stab_str = ex_sub.get("stability") or (
        "Stable" if (stab_num is not None and stab_num >= 0.85)
        else ("Rare crash" if (stab_num is not None and stab_num >= 0.6) else (f"{stab_num:.2f}" if stab_num is not None else "Unknown"))
    )
    submetrics = {
        "story": _format_pct_or_str(gta.get("story") if "story" in gta else (scores_obj.get("story") or entry.get("story") or ex_sub.get("story"))),
        "rendering": render_str,
        "perf": fps.replace(" avg", "") if fps != "-" else "-",
        "stability": stab_str,
    }

    # Sanitize external PortWatch text fields while preserving URLs and valid GitHub slugs
    safe_name = _sanitize_public_text(raw_name)
    safe_repo = repo_label if is_github_slug(repo_label) else _sanitize_public_text(repo_label)
    normalized = {
        "name": safe_name,
        "initials": existing.get("initials") or _make_initials(safe_name),
        "repo": safe_repo,
        "url": url,
        "score": round(float(score_val), 1),
        "milestone": _sanitize_public_text(milestone),
        "gpu": gpu,
        "fps": fps,
        "status": _sanitize_public_text(status),
        "summary": _sanitize_public_text(summary),
        "submetrics": submetrics,
    }
    if existing.get("mirror_url"):
        normalized["mirror_url"] = existing["mirror_url"]
    return normalized


def _format_portwatch_lead(entry, score_val, source_bucket):
    """Format a rescued macOS/PS5 lead from tracker.json into a clean Markdown bullet."""
    # Why: changes/headlines entries may store their label in headline/text/summary rather than repo/name
    name_or_repo = _first_str(entry, ("repo", "slug", "name", "title", "headline", "text", "summary", "id")) or "?"
    sc_str = f"{score_val:.1f}%" if score_val is not None else "n/a"
    gta = entry.get("gta") if isinstance(entry.get("gta"), dict) else {}
    fps_num = _parse_num(gta.get("fps"))
    fps = f"{fps_num:g} FPS" if (fps_num is not None and fps_num > 0) else _first_str(entry, ("fps", "status", "milestone"))
    summary = clean(_first_str(entry, ("summary", "notes", "description", "badge")), 140)
    meta_bits = [part for part in (sc_str, fps, source_bucket) if part]
    suffix = f" - {summary}" if summary else ""
    return f"- **`{name_or_repo}`** ({' · '.join(meta_bits)}){suffix}"


def fetch_portwatch(cache, existing_pc_refs=None, *, harvested_rids=None):
    """
    Fetch PortWatch tracker.json + decoupled community.json, compute rubric scores across
    public & private PC efforts, extract Top 4 PC Ceiling, and rescue Mac/PS5/off-GitHub/Radicle leads.
    """
    urls = [
        "https://portwatch-vi.xyz/data/tracker.json",
        "https://raw.githubusercontent.com/4lwayz/portwatch-vi/main/data/tracker.json",
    ]
    headers = {"User-Agent": f"MetalWatch-VI/{RADAR_VERSION}"}
    existing_by_name = {
        str(r.get("name", "")).lower(): r for r in (existing_pc_refs or []) if isinstance(r, dict)
    }
    stale_pw_leads = {"realdody/americas-recomp", "jamescicada/gtavi-recomp", "dark3581/anybox", "macosporters/betterxen"}
    strict_mac_headline_re = re.compile(
        r"\b(apple\s*silicon|macos|macbook|mac\s*mini|m[1-6](?:\s*(?:pro|max|ultra|air))?|metal(?:fx)?|d3dmetal|moltenvk|arm64|rosetta)\b",
        re.I,
    )
    off_github_re = re.compile(
        r"(?:codeberg\.org|codefloe\.com|git\.gtahub\.st|gitlab\.com|\brad:z[1-9A-HJ-NP-Za-km-z]{20,40}\b)",
        re.I,
    )

    tracker_ok = False
    tracker_hit = False
    updated = "?"
    tracker_lines = []
    top4_sync = []
    lead_seen = set()
    mac_ps5_leads = []

    for url in urls:
        code, data, _, hit = fetch_json(url, headers, cache=cache, timeout=18)
        if code in (200, 304) and isinstance(data, (dict, list)):
            tracker_ok = True
            tracker_hit = bool(hit)
            if harvested_rids is not None:
                harvested_rids.update(RE_RADICLE_RID.findall(json.dumps(data, ensure_ascii=False)))
            combined = []
            extra_buckets = []
            weights = None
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
                for scout_key in ("watchlist", "candidates", "scout", "tools", "changes", "headlines", "news"):
                    cand = data.get(scout_key)
                    if isinstance(cand, list):
                        for p in cand:
                            if isinstance(p, dict):
                                extra_buckets.append((p, scout_key))
                            elif isinstance(p, str) and p.strip():
                                extra_buckets.append(({"title": p.strip(), "name": p.strip()}, scout_key))

            for p, is_priv in combined:
                if _is_mac_or_ps5_lead(p):
                    ident = (_first_str(p, ("id", "name", "repo", "slug")) or "").lower()
                    if ident and ident not in stale_pw_leads and ident not in lead_seen:
                        lead_seen.add(ident)
                        sc = _extract_portwatch_score(p, weights=weights)
                        mac_ps5_leads.append(_format_portwatch_lead(p, sc, "private" if is_priv else "tracker"))
            for p, bucket in extra_buckets:
                title_blob = _first_str(p, ("title", "headline", "text", "summary", "name", "repo"))
                if bucket in ("headlines", "news", "changes"):
                    is_lead = bool(
                        title_blob and (
                            strict_mac_headline_re.search(title_blob)
                            or re.search(r"\b(ppsa38500|anyps5-arm|kyty|metaspero|madeira|ps5\s*(?:port|emu|build|dump|runtime))\b", title_blob, re.I)
                        )
                    )
                else:
                    is_lead = _is_mac_or_ps5_lead(p) or bool(
                        title_blob and (
                            MAC_HW_RE.search(title_blob)
                            or re.search(r"\b(ppsa38500|anyps5|metaspero|madeira)\b", title_blob, re.I)
                        )
                    )
                if is_lead:
                    ident = (_first_str(p, ("id", "name", "repo", "slug", "title", "headline")) or title_blob or "").lower()
                    if ident and ident not in stale_pw_leads and ident not in lead_seen:
                        lead_seen.add(ident)
                        sc = _extract_portwatch_score(p, weights=weights)
                        mac_ps5_leads.append(_format_portwatch_lead(p, sc, bucket))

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

            tracker_lines = [f"PortWatch timestamp: `{updated}` (source: `{url}`)"]
            if ranked:
                tracker_lines.append("| # | Project / Repo | Score | FPS / Milestone | Status |")
                tracker_lines.append("| --- | --- | --- | --- | --- |")
                shown = 0
                for idx, (p, score_val, is_priv) in enumerate(ranked, 1):
                    repo_or_name = _first_str(p, ("repo", "slug", "name", "title", "id")) or "?"
                    score_str = f"{score_val:.1f}%" if score_val is not None else "?%"
                    gta = p.get("gta") if isinstance(p.get("gta"), dict) else {}
                    fps_num = _parse_num(gta.get("fps"))
                    fps = (f"{int(fps_num) if fps_num.is_integer() else fps_num} FPS" if (fps_num is not None and fps_num > 0) else "")
                    ms = "Playable" if ((_parse_num(gta.get("playable")) or 0.0) >= 1.0) else (_first_str(p, ("milestone", "stage", "tier")) or "")
                    st = "private" if is_priv else (_first_str(p, ("status", "visibility")) or "public")
                    is_key = any(k in repo_or_name.lower() for k in ("marvisak/victory", "xcl-dev/xcl", "avatarmanz", "foxhound"))
                    if shown < 6 or is_key:
                        fps_ms = " · ".join(part for part in (fps, ms) if part)
                        tracker_lines.append(f"| {idx} | `{repo_or_name}` | **{score_str}** | {fps_ms} | {st} |")
                        shown += 1
                    if len(top4_sync) < 4 and score_val is not None and score_val > 50.0:
                        top4_sync.append(_normalize_pc_top4_entry(p, score_val, is_priv, existing_by_name))
            break

    # Decoupled PortWatch Lab community.json fetch (runs even if legacy tracker.json fails)
    lab_ok = False
    lab_hit = False
    lab_lines = []
    try:
        lab_code, lab_data, _, l_hit = fetch_json("https://portwatch-vi.xyz/data/community.json", headers, cache=cache, timeout=18)
        if lab_code in (200, 304) and isinstance(lab_data, dict):
            lab_ok = True
            lab_hit = bool(l_hit)
            if harvested_rids is not None:
                harvested_rids.update(RE_RADICLE_RID.findall(json.dumps(lab_data, ensure_ascii=False)))
            builds_obj = lab_data.get("builds") or {}
            builds_iter = builds_obj.values() if isinstance(builds_obj, dict) else (builds_obj if isinstance(builds_obj, list) else ())
            builds = sorted(
                (b for b in builds_iter if isinstance(b, dict)),
                key=lambda b: float((b.get("lab") or {}).get("score") or 0),
                reverse=True,
            )
            if builds:
                lab_updated = _first_str(lab_data, ("updated", "updatedAt", "updated_at", "timestamp")) or "?"
                if updated == "?":
                    updated = lab_updated
                tot_testers = sum(
                    int(_parse_num(b.get("testers") if b.get("testers") is not None else (b.get("lab") or {}).get("testers")) or 0)
                    for b in builds
                )
                tot_reports = sum(
                    int(_parse_num(b.get("reports") if b.get("reports") is not None else (b.get("lab") or {}).get("reports")) or 0)
                    for b in builds
                )
                lab_lines = [
                    f"**PortWatch Lab Live Top 5** ({lab_updated}, {tot_testers} testers / {tot_reports} reports)",
                    "| # | Build | Repo | Lab Score | Native FPS | Crashes/h | Testers |",
                    "| --- | --- | --- | --- | --- | --- | --- |",
                ]
                for lidx, b in enumerate(builds[:5], 1):
                    lab = b.get("lab") or {}
                    bgta = b.get("gta") if isinstance(b.get("gta"), dict) else {}
                    boff = (b.get("modes") or {}).get("off") if isinstance(b.get("modes"), dict) else {}
                    if not isinstance(boff, dict):
                        boff = {}
                    bname = b.get("name") or b.get("id") or "?"
                    brepo = b.get("repo") or "-"
                    lscore = _parse_num(lab.get("score")) or 0.0
                    lfps = None
                    for cand in (
                        bgta.get("fps"),
                        boff.get("fps"),
                        b.get("fps"),
                        lab.get("fps_median"),
                        lab.get("fps"),
                    ):
                        lfps = _parse_num(cand)
                        if lfps is not None:
                            break
                    lfps_str = f"{lfps:.1f}" if lfps is not None else "?"
                    lcrashes = None
                    for cand in (
                        b.get("crashesPerHour"),
                        boff.get("crashesPerHour"),
                        lab.get("crashes_per_hour"),
                        lab.get("crashes"),
                    ):
                        lcrashes = _parse_num(cand)
                        if lcrashes is not None:
                            break
                    lcrashes_str = f"{lcrashes:.2f}" if lcrashes is not None else "?"
                    ltesters = int(_parse_num(b.get("testers") if b.get("testers") is not None else lab.get("testers")) or 0)
                    lab_lines.append(f"| {lidx} | {bname} | `{brepo}` | **{lscore:.1f}%** | {lfps_str} | {lcrashes_str} | {ltesters} |")

                # Scan all community.json builds for Mac/PS5/off-GitHub/Radicle leads (0 extra HTTP calls)
                for b in builds:
                    b_blob = " ".join(
                        str(b.get(k) or "")
                        for k in ("id", "name", "repo", "slug", "url", "link", "mirror", "source", "platform", "os", "notes", "summary")
                    )
                    is_lead = _is_mac_or_ps5_lead(b) or bool(off_github_re.search(b_blob))
                    if not is_lead:
                        continue
                    ident = (_first_str(b, ("repo", "slug", "id", "name")) or "").lower()
                    if not ident or ident in stale_pw_leads or ident in lead_seen:
                        continue
                    lead_seen.add(ident)
                    lscore = _parse_num((b.get("lab") or {}).get("score"))
                    mac_ps5_leads.append(_format_portwatch_lead(b, lscore, "community"))
    except Exception:
        pass

    if tracker_ok:
        combined_lines = (lab_lines + [""] + tracker_lines) if lab_lines else tracker_lines
        return ("CACHE 304" if tracker_hit else "OK"), combined_lines, top4_sync, updated, mac_ps5_leads
    if lab_ok:
        combined_lines = lab_lines + ["", "_Nota: legacy tracker.json no respondió; community.json activo._"]
        return ("CACHE 304 (Lab only)" if lab_hit else "OK (Lab only)"), combined_lines, top4_sync, updated, mac_ps5_leads
    return "ERROR", ["_No se pudo leer PortWatch tracker.json ni community.json._"], [], "?", []


def build_private_signal_queries(since_dt):
    """Build GitHub issue search queries with <=4 ORs each to avoid GitHub API HTTP 422."""
    date_str = since_dt.strftime("%Y-%m-%d")
    return [
        (
            "Mac Private & Clean-Room Signals (A)",
            # Why: Pure flat OR group (<=4 ORs, zero mixed AND/OR) so GitHub search honors boolean precedence
            f'("macbox-gdk" OR "StrongMetal" OR "ForjaVI" OR "BareMetalVI" OR "3r1-MetalBridge") updated:>={date_str}',
        ),
        (
            "Mac Private & Hybrid Signals (B)",
            f'("victorymetal" OR "BetterXen" OR "mach_vm_remap" OR "Deya012" OR "jussisma") updated:>={date_str}',
        ),
        (
            "PS5 Private Fork Signals",
            f'("Shadowdog" OR "PPSA38500" OR "AnyPS5" OR "Metaspero" OR "ps5-mvfg") updated:>={date_str}',
        ),
        (
            "Mac/Metal Private & Scarlett Signals",
            # Why: Pure flat OR group (<=4 ORs, zero mixed AND/OR)
            f'("game_scarlett_master" OR "libmetalirconverter" OR "d3d12_metal" OR "florida_boot" OR "MACBOX_GPU") updated:>={date_str}',
        ),
        (
            "Mac Hybrid & ARM64 Signals (C)",
            f'("WinMac" OR "NeonFrames" OR "ZverDVD" OR "larp-macos" OR "larpcity-macos") updated:>={date_str}',
        ),
    ]


def _dedup_ci(items):
    """Case-insensitive deduplication preserving first-seen casing and order."""
    seen = set()
    out = []
    for item in items:
        key = str(item).lower()
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _passes_discover_relevance(full, desc):
    """Enforce strict Mac/VI relevance and require secondary evidence for ambiguous terms."""
    blob = f"{full} {desc}"
    if RE_OFFTOPIC_DISCOVER_REPO.search(blob):
        return False
    if not RE_DISCOVER_RELEVANT.search(blob):
        return False
    if RE_DISCOVER_STRONG_VI_ANCHOR.search(blob):
        return True
    stripped = RE_DISCOVER_AMBIGUOUS_ONLY.sub("", blob)
    if RE_DISCOVER_RELEVANT.search(stripped):
        return True
    emu_anchor = re.search(
        r"\b(?:xbox|ps5|emulator|compat|shader|d3d12|dx12|recomp|port|game|gtavi|leonida|vi)\b",
        blob,
        re.I,
    )
    return bool(RE_DISCOVER_MAC_ANCHOR.search(blob) and emu_anchor)


def _seed_host_dedup(known_lower, default_host="github.com", extra_host_slugs=None):
    """Build a shared (host, slug.lower()) dedup set preventing cross-forge slug collisions."""
    if extra_host_slugs is not None:
        return {(str(h).lower(), str(s).lower()) for h, s in extra_host_slugs}
    dedup = set()
    for item in (known_lower or ()):
        if isinstance(item, tuple) and len(item) == 2:
            dedup.add((str(item[0]).lower(), str(item[1]).lower()))
            continue
        s = str(item).strip().lower()
        if not s:
            continue
        if s.startswith(("git.gtahub.st/", "codeberg.org/", "codefloe.com/", "gitlab.com/", "oceanport.site/", "radicle/")):
            h, sl = s.split("/", 1)
            dedup.add((h, sl))
        else:
            dedup.add((default_host, s))
    return dedup


def scan_private_fork_signals(
    private_watch,
    fetched_text_blocks,
    since_dt,
    now,
    gh_headers,
    cache,
    known_lower=None,
    gh_stats=None,
):
    """
    Detect cross-repo mentions of private/unlisted Apple Silicon, PS5, and tech lead keywords
    without echoing a repo's own name back to itself or pulling unrelated XIV/AnyPS5 SDK PRs.
    """
    apple_kw = private_watch.get("apple_silicon_private") or []
    ps5_kw = private_watch.get("ps5_private") or []
    priv_only_kw = list(dict.fromkeys(apple_kw + ps5_kw))
    out = []

    local_hits = []
    seen_local = set()
    for slug, block_lines in fetched_text_blocks:
        slug_low = slug.lower()
        for raw_ln in block_lines:
            for line in raw_ln.splitlines():
                if not line.startswith("-") or "|" in line:
                    continue
                low = line.lower()
                matched = [
                    kw for kw in priv_only_kw
                    if kw.lower() not in slug_low and re.search(rf"\b{re.escape(kw.lower())}\b", low)
                ]
                if matched:
                    cleaned_ln = clean(line.lstrip("- 📊"), 170)
                    dedup_key = f"{slug_low}:{cleaned_ln[:55].lower()}"
                    if dedup_key in seen_local:
                        continue
                    seen_local.add(dedup_key)
                    local_hits.append(f"- `{slug}` ({', '.join(matched)}): {cleaned_ln}")
    if local_hits:
        out.append("### Cross-Repo Private & Tech Signals\n" + "\n".join(local_hits[:12]))

    for label, q in build_private_signal_queries(since_dt):
        url = "https://api.github.com/search/issues?" + urllib.parse.urlencode(
            {"q": q, "sort": "updated", "order": "desc", "per_page": 30}
        )
        code, data, rh, hit = fetch_json(url, gh_headers, cache=cache, discover=True)
        _record_gh_call(gh_stats, code, rh, hit, err_label=f"search/issues ({label})", payload=data)
        if code in (200, 304) and isinstance(data, dict):
            hits = []
            for item in data.get("items") or []:
                repo_url = item.get("repository_url") or ""
                repo_slug = "/".join(repo_url.rstrip("/").split("/")[-2:]) if "/" in repo_url else "?"
                repo_low = repo_slug.lower()
                if known_lower and repo_low in known_lower:
                    continue
                title = clean(item.get("title") or "", 130)
                body_snip = clean(item.get("body") or "", 400)
                item_blob = f"{repo_slug} {title} {body_snip}"
                if RE_OFFTOPIC_DISCOVER_REPO.search(f"{repo_slug} {title}"):
                    continue
                if not RE_DISCOVER_RELEVANT.search(item_blob):
                    continue
                if "anyps5" in repo_low and not RE_KYTY_VI_SIGNAL.search(f"{title} {body_snip}"):
                    continue
                if repo_low == "projectleonida/mandy" and not MAC_HW_RE.search(f"{title} {body_snip}"):
                    continue
                if RE_SPAM_ISSUE.search(f"{title} {body_snip}"):
                    continue
                num = item.get("number")
                udt = parse_iso(item.get("updated_at"))
                hits.append(f"- `{repo_slug}` **#{num}** ({time_ago(udt, now)}): {title}")
            if hits:
                out.append(f"### {label}\n" + "\n".join(hits[:8]))

    return out if out else ["_Sin menciones nuevas de forks privados en esta ventana._"]


def build_discover_queries(since_dt):
    """
    Build GitHub repo search queries with <=4 boolean operators and <200 chars each.
    Why: GitHub /search/repositories rejects >5 OR operators with HTTP 422 and does not
    support parenthesized (A OR B) (C OR D) boolean AND grouping.
    """
    date_str = since_dt.strftime("%Y-%m-%d")
    return [
        (
            "Mac Port Lineages (VIctory / BareMetalVI / ScarlettMac / Xenora / VIctory-SebMac)",
            f'fork:true (VIctory-macOS OR BareMetalVI OR ScarlettMac OR Xenora OR "VIctory-SebMac") pushed:>={date_str}',
        ),
        (
            "Post-DMCA Clean-Room Mac Lineages (macbox-gdk / StrongMetal / ForjaVI / 3r1-MetalBridge / BetterXen)",
            f'fork:true (macbox-gdk OR StrongMetal OR ForjaVI OR "3r1-MetalBridge" OR BetterXen) pushed:>={date_str}',
        ),
        (
            "Direct Metal & GPTK Backends (D3DMetal / MetalFX / libmetalirconverter / winemetal / D3DM_MTL4)",
            f'fork:true (D3DMetal OR MetalFX OR libmetalirconverter OR winemetal OR "D3DM_MTL4") pushed:>={date_str}',
        ),
        (
            "Modern Mac Ports (Florida Driving Sim / HybridMac / vodka-macos / Mullion)",
            f'fork:true ("florida-driving-sim" OR "Florida Driving Sim" OR HybridMac OR "vodka-macos" OR Mullion) pushed:>={date_str}',
        ),
        (
            "PS5 / MoltenVK / AnyPS5 / PPSA38500 Repos",
            f'fork:true (KytyPS5 OR Metaspero OR AnyPS5 OR PPSA38500) pushed:>={date_str}',
        ),
        (
            "Modern ARM64 & Metal Translators (CrossArchitecture / ARM64EC / MastFramework / d3d12_metal / 3r1-Native-Metal)",
            f'fork:true ("CrossArchitecture" OR "ARM64EC" OR MastFramework OR d3d12_metal OR "3r1-Native-Metal") pushed:>={date_str}',
        ),
        (
            "Active Hybrid & Larp Mac Lineages (WinMac / NeonFrames / MetalX / ZverDVD / larp-macos)",
            f'fork:true (WinMac OR NeonFrames OR MetalX OR ZverDVD OR "larp-macos") pushed:>={date_str}',
        ),
        (
            "Emerging Mac Lineages (Silica / Mangrove / victorymetal)",
            f'fork:true (Silica OR Mangrove OR victorymetal) pushed:>={date_str}',
        ),
    ]


def check_mac_forks(since_dt, now, gh_headers, cache, known_lower, gh_stats=None):
    """
    Poll /forks?sort=newest on core Mac repos AND UPSTREAM_FORK_HUNTER_PARENTS, skipping
    0-fork parents, 0-star PR-contributor clones, stale forks, and Windows-only forks.
    """
    found = []
    seen_host = _seed_host_dedup(known_lower) if not (
        isinstance(known_lower, set) and all(isinstance(x, tuple) and len(x) == 2 for x in known_lower)
    ) else known_lower
    for parent in CORE_MAC_FORK_PARENTS:
        parent_name = parent.split("/", 1)[1].lower()
        p_cached = cache.get(f"https://api.github.com/repos/{parent}") if isinstance(cache, dict) else None
        p_data = (p_cached or {}).get("data") or {}
        if isinstance(p_data, dict) and p_data.get("forks_count") == 0:
            continue
        parent_desc = clean(p_data.get("description") or "", 130).lower() if isinstance(p_data, dict) else ""
        url = f"https://api.github.com/repos/{parent}/forks?sort=newest&per_page=15"
        code, forks, rh, hit = fetch_json(url, gh_headers, cache=cache)
        _record_gh_call(gh_stats, code, rh, hit, err_label=f"forks ({parent})", payload=forks)
        if code in (200, 304) and isinstance(forks, list):
            for item in forks:
                if not isinstance(item, dict):
                    continue
                full = item.get("full_name", "")
                key = ("github.com", full.lower())
                if not full or key in seen_host or RE_OFFTOPIC_DISCOVER_REPO.search(full):
                    continue
                pdt = parse_iso(item.get("pushed_at"))
                stars = int(item.get("stargazers_count") or 0)
                desc = clean(item.get("description") or "", 130)
                fork_name = full.split("/", 1)[1].lower()
                is_distinct = (stars >= 1) or (fork_name != parent_name) or (desc.lower() and desc.lower() != parent_desc)
                if is_distinct and ((pdt and pdt >= since_dt) or stars >= 2):
                    seen_host.add(key)
                    found.append((stars, f"- **`{full}`** (fork of `{parent}`, ⭐ {stars}, push {time_ago(pdt, now)}): {desc}"))

    upstream_mac_re = re.compile(
        r"\b(macos|osx|apple\s*silicon|m[1-6]\b|metal(?:fx)?|moltenvk|native-arm64|madeira|ipad|rosetta|fex)\b",
        re.I,
    )
    for parent in UPSTREAM_FORK_HUNTER_PARENTS:
        parent_name = parent.split("/", 1)[1].lower()
        p_cached = cache.get(f"https://api.github.com/repos/{parent}") if isinstance(cache, dict) else None
        p_data = (p_cached or {}).get("data") or {}
        if isinstance(p_data, dict) and p_data.get("forks_count") == 0:
            continue
        parent_desc = clean(p_data.get("description") or "", 130).lower() if isinstance(p_data, dict) else ""
        url = f"https://api.github.com/repos/{parent}/forks?sort=newest&per_page=30"
        code, forks, rh, hit = fetch_json(url, gh_headers, cache=cache)
        _record_gh_call(gh_stats, code, rh, hit, err_label=f"forks ({parent})", payload=forks)
        if code in (200, 304) and isinstance(forks, list):
            for item in forks:
                if not isinstance(item, dict):
                    continue
                full = item.get("full_name", "")
                key = ("github.com", full.lower())
                if not full or key in seen_host or RE_OFFTOPIC_DISCOVER_REPO.search(full):
                    continue
                pdt = parse_iso(item.get("pushed_at"))
                cdt = parse_iso(item.get("created_at"))
                stars = int(item.get("stargazers_count") or 0)
                desc = clean(item.get("description") or "", 130)
                fork_name = full.split("/", 1)[1].lower()
                fork_blob = f"{full} {desc}".lower()
                is_distinct = (stars >= 2) or (fork_name != parent_name) or (desc.lower() != parent_desc)
                has_work = (pdt is not None and cdt is not None and pdt > cdt and pdt >= since_dt)
                if has_work and is_distinct and upstream_mac_re.search(fork_blob):
                    seen_host.add(key)
                    found.append((stars, f"- **`{full}`** (upstream fork of `{parent}`, ⭐ {stars}, push {time_ago(pdt, now)}): {desc}"))

    if found:
        found.sort(key=lambda x: -x[0])
        return ["### Discovery · Direct Mac Repo Forks\n" + "\n".join(x[1] for x in found[:12])]
    return []


def _normalize_gtahub_slug(full):
    """Normalize git.gtahub.st mirror slug 'github/Owner--Repo' -> 'owner/repo' for deduplication."""
    low = (full or "").strip().lower()
    if low.startswith("github/") and "--" in low:
        mirror = low[len("github/"):].removeprefix("git.larpcity.xyz--")
        return mirror.replace("--", "/", 1)
    return low


RE_GTAHUB_CATALOG_RELEVANT = re.compile(
    r"\b(?:mac|macos|apple|metal|silicon|arm64|scarlett|moltenvk|ps5|"
    r"kyty(?:ps5)?|metaspero|xenora|xsxemu|halfwave|anyps5(?:-(?:arm|osx))?|macbox(?:-?gdk)?|gdkrt|"
    r"forjavi|vivid|baremetal(?:vi)?|strongmetal|metalbridge|3r1|applepicker|"
    r"vodka(?:-(?:macos|continued|x|ultra|reflection))?|larp(?:-?macos)?|winmac|kerosene|vicehook|zverdvd|larpcity|pengvin|"
    r"hybridmac|silica|mullion|florida[\s-]+driving[\s-]+sim|mixvi|oceandrive)\b",
    re.I,
)


def discover_forgejo_catalog(
    host,
    queries,
    now,
    seen_host_slugs,
    *,
    limit=25,
    strict_relevance=False,
    abort_on_429=False,
    since_dt=None,
    stats=None,
):
    """Unified Forgejo/Gitea/Codeberg/Codefloe catalog discovery with shared (host, slug) dedup and 429 guard."""
    host_low = host.lower()
    headers = _forgejo_headers(host_low)
    timeout, soft_fail = _forgejo_timeout_and_soft_fail(host_low)
    use_discover_pacing = (host_low != "git.gtahub.st")

    if abort_on_429 and (_HOST_BROKEN.get((host_low, "discover")) or _HOST_BROKEN.get(host_low)):
        if stats is not None:
            stats.append(f"{host_low} discover skipped (rate-limited/breaker)")
        return []

    found = []
    any_ok = False
    last_err = ""
    aborted_429 = False
    for q in queries:
        if q is None:
            url = f"https://{host_low}/api/v1/repos/search?sort=updated&order=desc&limit=50"
        else:
            url = f"https://{host_low}/api/v1/repos/search?q={urllib.parse.quote(q)}&limit={limit}"
        code, info, _, _ = fetch_json(
            url,
            headers,
            use_cache=False,
            timeout=timeout,
            soft_fail=soft_fail,
            discover=use_discover_pacing,
        )
        if code == 429 and abort_on_429:
            aborted_429 = True
            if stats is not None:
                stats.append(f"{host_low} discover aborted on HTTP 429 (safe)")
            break
        if code != 200 or not isinstance(info, (dict, list)):
            last_err = _format_http_error(code, info)
            continue
        any_ok = True
        items = info.get("data") if isinstance(info, dict) else info
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            full = (item.get("full_name") or item.get("name") or "").strip()
            if not full:
                continue
            low_full = full.lower()
            norm = _normalize_gtahub_slug(full) if host_low == "git.gtahub.st" else low_full
            if host_low == "git.gtahub.st":
                if norm.endswith("/darner"):
                    continue
                if (host_low, low_full) in seen_host_slugs or (host_low, norm) in seen_host_slugs:
                    continue
                if low_full.startswith("github/") and ("github.com", norm) in seen_host_slugs:
                    continue
            else:
                if (host_low, low_full) in seen_host_slugs:
                    continue

            pdt = parse_iso(item.get("updated_at"))
            if since_dt is not None and pdt is not None and pdt < since_dt:
                continue

            desc_raw = item.get("description") or ""
            if strict_relevance:
                if not _passes_discover_relevance(full, desc_raw):
                    continue
            else:
                if RE_OFFTOPIC_DISCOVER_REPO.search(f"{full} {desc_raw}"):
                    continue
                if not RE_GTAHUB_CATALOG_RELEVANT.search(f"{full} {desc_raw}"):
                    continue

            seen_host_slugs.add((host_low, low_full))
            if host_low == "git.gtahub.st":
                seen_host_slugs.add((host_low, norm))
            stars = int(item.get("stars_count") or 0)
            desc = clean(desc_raw, 130)
            found.append(f"- **`{full}`** ({host_low}, ⭐ {stars}, {time_ago(pdt, now)}): {desc}")

    if aborted_429 and not found:
        return []
    if not any_ok and last_err and not aborted_429:
        return [f"### Discovery · {host_low}\n- ⚠️ Catalog search failed ({last_err})"]
    if found:
        return [f"### Discovery · {host_low}\n" + "\n".join(found[:15])]
    return []


def discover_gtahub_catalog(now, known_lower):
    """Scan git.gtahub.st catalog + keyword searches once (when --discover is passed) for Mac/PS5/Metal repos."""
    is_host_set = isinstance(known_lower, set) and all(isinstance(x, tuple) and len(x) == 2 for x in known_lower)
    seen_host = known_lower if is_host_set else _seed_host_dedup(known_lower)
    for host, slug, _ in FORGEJO_DIRECT_WATCH:
        h_low = host.lower()
        seen_host.add((h_low, slug.lower()))
        seen_host.add(("git.gtahub.st", slug.lower()))
        seen_host.add(("git.gtahub.st", _normalize_gtahub_slug(slug)))
    queries = (None, "mac", "metal", "baremetal", "anyps5", "vodka", "winmac", "larp", "victory")
    return discover_forgejo_catalog("git.gtahub.st", queries, now, seen_host, limit=25, strict_relevance=False)


def discover_codefloe_catalog(now, seen_host_slugs, *, since_dt=None, stats=None):
    """Weekly --discover search on codefloe.com with strict Mac/VI filtering."""
    queries = ("vodka", "macbox", "winmac", "leonida", "scarlett", "hybridmac")
    return discover_forgejo_catalog(
        "codefloe.com",
        queries,
        now,
        seen_host_slugs,
        limit=15,
        strict_relevance=True,
        since_dt=since_dt,
        stats=stats,
    )


def discover_codeberg_catalog(now, seen_host_slugs, *, since_dt=None, stats=None):
    """Weekly --discover search on codeberg.org (max 2 narrow queries, 2.5s pacing, immediate abort on 429)."""
    queries = ("florida-driving-sim", "macbox")
    return discover_forgejo_catalog(
        "codeberg.org",
        queries,
        now,
        seen_host_slugs,
        limit=10,
        strict_relevance=True,
        abort_on_429=True,
        since_dt=since_dt,
        stats=stats,
    )


def harvest_radicle_rids(texts, known_rids=()):
    """Passively harvest unseen rad:z... RIDs from fetched text, inbox, PortWatch, or indexes."""
    seen = {str(r).lower() for r in known_rids}
    found = []
    for txt in texts:
        if not txt:
            continue
        for rid in RE_RADICLE_RID.findall(str(txt)):
            low = rid.lower()
            if low not in seen:
                seen.add(low)
                found.append(rid)
    return found


def discover_radicle(now, seen_host_slugs, *, delegate_dids=(), candidate_rids=(), max_probe=3, stats=None):
    """
    Weekly Radicle discovery without ever paging /api/v1/repos:
      1) Query /api/v1/delegates/{did}/repos?perPage=50 for tracked Mac mirror delegates.
      2) Probe at most max_probe passively harvested unseen rad:z... RIDs.
    """
    headers = {"User-Agent": f"MetalWatch-VI/{RADAR_VERSION}"}
    found = []
    seen_dids = set()
    for did in delegate_dids:
        if not did or did in seen_dids:
            continue
        seen_dids.add(did)
        did_q = urllib.parse.quote(did, safe=":")
        repos = None
        for seed in RADICLE_SEEDS:
            url = f"https://{seed}/api/v1/delegates/{did_q}/repos?perPage=50"
            code, data, _, _ = fetch_json(url, headers, use_cache=False, timeout=15, discover=True)
            if code == 200 and isinstance(data, list):
                repos = data
                break
        if not repos:
            continue
        for item in repos:
            if not isinstance(item, dict):
                continue
            rid = str(item.get("rid") or "").strip()
            if not rid or ("radicle", rid.lower()) in seen_host_slugs:
                continue
            rname, desc, _, head, _ = _extract_radicle_meta(item, fallback_name=rid)
            if not _passes_discover_relevance(rname, desc):
                continue
            seen_host_slugs.add(("radicle", rid.lower()))
            head_s = f", HEAD `{head[:7]}`" if head else ""
            found.append(f"- **`radicle:{rname}`** (`{rid}`, delegate `{did[:18]}...`{head_s}): {clean(desc, 120)}")

    probed = 0
    for rid in candidate_rids:
        if probed >= max_probe:
            break
        if not rid or ("radicle", rid.lower()) in seen_host_slugs:
            continue
        probed += 1
        seen_host_slugs.add(("radicle", rid.lower()))
        info = None
        used_seed = ""
        for seed in RADICLE_SEEDS:
            url = f"https://{seed}/api/v1/repos/{rid}"
            code, data, _, _ = fetch_json(url, headers, use_cache=False, timeout=15, discover=True)
            if code == 200 and isinstance(data, dict):
                info = data
                used_seed = seed
                break
        if info is None:
            continue
        rname, desc, _, head, _ = _extract_radicle_meta(info, fallback_name=rid)
        head_s = f", HEAD `{head[:7]}`" if head else ""
        found.append(f"- **`radicle:{rname}`** (`{rid}`, harvested via `{used_seed}`{head_s}): {clean(desc, 120)}")

    if found:
        return ["### Discovery · Radicle\n" + "\n".join(found[:12])]
    return []


def discover_code_dorks(now, gh_headers, cache, known_lower, gh_stats=None):
    """
    Run 4 targeted /search/code dorks ONLY when an Authorization token is present.
    Why: GitHub /search/code requires auth and stricter pacing (handled by fetch_json); fail-soft on 403/422.
    """
    if not gh_headers.get("Authorization"):
        return []
    dorks = [
        ("Scarlett + CAMetalLayer", '"game_scarlett_master" CAMetalLayer'),
        ("Metal Shader Converter + Scarlett", '"libmetalirconverter" scarlett'),
        ("Metal Shader Converter + Xbox BCPack", '"libmetalirconverter" bcpack'),
        ("PPSA38500 + MoltenVK", '"PPSA38500" MoltenVK'),
    ]
    found = []
    seen_host = known_lower if (
        isinstance(known_lower, set) and all(isinstance(x, tuple) and len(x) == 2 for x in known_lower)
    ) else _seed_host_dedup(known_lower)
    for label, q in dorks:
        url = "https://api.github.com/search/code?" + urllib.parse.urlencode({"q": q, "per_page": 30})
        code, data, rh, hit = fetch_json(url, gh_headers, cache=cache, discover=True)
        _record_gh_call(gh_stats, code, rh, hit, err_label=f"search/code ({label})", payload=data)
        if code in (403, 422) or code not in (200, 304) or not isinstance(data, dict):
            continue
        for item in data.get("items") or []:
            repo = item.get("repository") or {}
            full = repo.get("full_name", "")
            key = ("github.com", full.lower())
            if not full or key in seen_host or RE_OFFTOPIC_DISCOVER_REPO.search(full):
                continue
            seen_host.add(key)
            path = clean(item.get("path") or "", 80)
            desc = clean(repo.get("description") or "", 110)
            found.append(f"- **`{full}`** (`{label}`, file `{path}`): {desc}")
    if found:
        return ["### Discovery · GitHub Code Dorks\n" + "\n".join(found[:10])]
    return []


def discover_gitlab_and_indexes(since_dt, now, gh_headers, cache, known_lower, *, harvested_rids=None):
    """
    Scan doesleonidaboot.com/api/snapshot (multi-forge + Radicle harvesting) and targeted
    GitLab dev watch + 3 tight weekly GitLab project searches with strict Mac/VI evidence.
    """
    out = []
    discover_since = min(since_dt, now - timedelta(days=7))
    seen_host = known_lower if (
        isinstance(known_lower, set) and all(isinstance(x, tuple) and len(x) == 2 for x in known_lower)
    ) else _seed_host_dedup(known_lower)
    extra_sig_re = re.compile(r"\b(metal|moltenvk|arm64|scarlett|anyps5|bink|rdna2)\b", re.I)

    # Fail-soft doesleonidaboot.com/api/snapshot
    dl_code, dl_data, _, _ = fetch_json(
        "https://doesleonidaboot.com/api/snapshot",
        {"User-Agent": f"MetalWatch-VI/{RADAR_VERSION}"},
        use_cache=False,
        timeout=12,
    )
    if dl_code == 200 and isinstance(dl_data, (dict, list)):
        if harvested_rids is not None:
            harvested_rids.update(RE_RADICLE_RID.findall(json.dumps(dl_data, ensure_ascii=False)))
        entries = dl_data if isinstance(dl_data, list) else (
            dl_data.get("projects") or dl_data.get("entries") or dl_data.get("repos") or dl_data.get("items") or []
        )
        dl_found = []
        if isinstance(entries, list):
            for ent in entries:
                if not isinstance(ent, dict):
                    continue
                repo_val = _first_str(ent, ("repo", "slug", "github", "url", "link", "mirror", "name", "title"))
                blob = " ".join(
                    str(ent.get(k) or "")
                    for k in ("name", "title", "repo", "slug", "url", "link", "mirror", "platform", "os", "notes", "summary", "status")
                )
                if harvested_rids is not None:
                    harvested_rids.update(RE_RADICLE_RID.findall(blob))
                m = re.search(
                    r"(github\.com|gitlab\.com|codeberg\.org|codefloe\.com|git\.gtahub\.st)/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)",
                    repo_val,
                    re.I,
                )
                if m:
                    link_host = m.group(1).lower()
                    slug = m.group(2).rstrip(").,;\"'").removesuffix(".git")
                elif is_github_slug(repo_val):
                    link_host = "github.com"
                    slug = repo_val.removesuffix(".git")
                else:
                    link_host, slug = "", ""
                if not slug or RE_OFFTOPIC_DISCOVER_REPO.search(slug):
                    continue
                key = (link_host, slug.lower())
                if key in seen_host:
                    continue
                if link_host == "git.gtahub.st" and (link_host, _normalize_gtahub_slug(slug)) in seen_host:
                    continue
                if MAC_HW_RE.search(blob) or extra_sig_re.search(blob) or link_host != "github.com":
                    if link_host != "github.com" and not (
                        MAC_HW_RE.search(blob) or extra_sig_re.search(blob) or RE_DISCOVER_RELEVANT.search(blob)
                    ):
                        continue
                    seen_host.add(key)
                    label = slug if link_host == "github.com" else f"{link_host}/{slug}"
                    dl_found.append(f"- **`{label}`** (doesleonidaboot.com): {clean(blob, 120)}")
        if dl_found:
            out.append("### Discovery · doesleonidaboot.com\n" + "\n".join(dl_found[:8]))

    # Targeted GitLab dev watch + 3 tight weekly --discover project searches
    gl_found = []
    gl_headers = {"User-Agent": f"MetalWatch-VI/{RADAR_VERSION}"}
    for gl_user in ("Ahmet-Dedeler",):
        gl_url = f"https://gitlab.com/api/v4/users/{gl_user}/projects?order_by=updated_at&per_page=10"
        gl_code, gl_items, _, _ = fetch_json(gl_url, gl_headers, use_cache=False, timeout=12, discover=True)
        if gl_code == 200 and isinstance(gl_items, list):
            for proj in gl_items:
                if not isinstance(proj, dict):
                    continue
                path_ns = (proj.get("path_with_namespace") or "").removesuffix(".git")
                key = ("gitlab.com", path_ns.lower())
                if not path_ns or key in seen_host:
                    continue
                desc = clean(proj.get("description") or "", 130)
                blob = f"{path_ns} {desc}"
                if RE_DISCOVER_RELEVANT.search(blob) or MAC_HW_RE.search(blob) or extra_sig_re.search(blob):
                    pdt = parse_iso(proj.get("last_activity_at"))
                    if pdt and pdt < discover_since:
                        continue
                    seen_host.add(key)
                    stars = int(proj.get("star_count") or 0)
                    gl_found.append(f"- **`gitlab:{path_ns}`** (⭐ {stars}, {time_ago(pdt, now)}): {desc}")

    gl_search_anchor_re = re.compile(
        r"\b(?:macos|osx|apple\s*silicon|metal|d3d12|arm64|gta\s*(?:6|vi)|gtavi|xbox|ps5|scarlett|macbox|winmac|vodka|larp|emulator|port)\b",
        re.I,
    )
    for term in ("leonida", "macbox-gdk", "winmac"):
        gl_url = (
            "https://gitlab.com/api/v4/projects?"
            + urllib.parse.urlencode(
                {"search": term, "order_by": "last_activity_at", "sort": "desc", "per_page": 15}
            )
        )
        gl_code, gl_items, _, _ = fetch_json(gl_url, gl_headers, use_cache=False, timeout=15, discover=True)
        if gl_code != 200 or not isinstance(gl_items, list):
            continue
        for proj in gl_items:
            if not isinstance(proj, dict):
                continue
            path_ns = (proj.get("path_with_namespace") or "").removesuffix(".git")
            key = ("gitlab.com", path_ns.lower())
            if not path_ns or key in seen_host:
                continue
            pdt = parse_iso(proj.get("last_activity_at"))
            if not pdt or pdt < discover_since:
                continue
            desc = clean(proj.get("description") or "", 130)
            blob = f"{path_ns} {desc}"
            if not _passes_discover_relevance(path_ns, desc) or not gl_search_anchor_re.search(blob):
                continue
            seen_host.add(key)
            stars = int(proj.get("star_count") or 0)
            gl_found.append(f"- **`gitlab:{path_ns}`** (⭐ {stars}, {time_ago(pdt, now)}): {desc}")
    if gl_found:
        out.append("### Discovery · GitLab\n" + "\n".join(gl_found[:10]))

    return out


def discover_repos(
    since_dt,
    now,
    gh_headers,
    cache,
    known_lower,
    *,
    gh_stats=None,
    extra_host_slugs=None,
    radicle_delegates=(),
    harvested_rids=None,
    discover_notes=None,
):
    out = []
    discover_since = min(since_dt, now - timedelta(days=7))
    seen_host = _seed_host_dedup(known_lower, extra_host_slugs=extra_host_slugs)
    rids_pool = set(harvested_rids) if harvested_rids is not None else set()

    for label, q in build_discover_queries(discover_since):
        url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(
            {"q": q, "sort": "updated", "order": "desc", "per_page": 15}
        )
        code, data, rh, hit = fetch_json(url, gh_headers, cache=cache, discover=True)
        _record_gh_call(gh_stats, code, rh, hit, err_label=f"search/repos ({label})", payload=data)
        if code in (200, 304) and isinstance(data, dict):
            found = []
            for item in data.get("items") or []:
                full = item.get("full_name", "")
                key = ("github.com", full.lower())
                if not full or key in seen_host:
                    continue
                desc_raw = item.get("description") or ""
                if not _passes_discover_relevance(full, desc_raw):
                    continue
                stars = int(item.get("stargazers_count") or 0)
                if "anyps5" in full.lower() and stars < 5 and not RE_KYTY_VI_SIGNAL.search(f"{full} {desc_raw}"):
                    continue
                seen_host.add(key)
                pdt = parse_iso(item.get("pushed_at"))
                desc = clean(desc_raw, 135)
                found.append(f"- **`{full}`** (⭐ {stars}, push {time_ago(pdt, now)}): {desc}")
            if found:
                out.append(f"### Discovery · {label}\n" + "\n".join(found[:8]))
        elif code not in (200, 304):
            out.append(f"### Discovery · {label}\n- ⚠️ GitHub Search {_format_http_error(code, data)}")

    out.extend(discover_code_dorks(now, gh_headers, cache, seen_host, gh_stats=gh_stats))
    out.extend(check_mac_forks(discover_since, now, gh_headers, cache, seen_host, gh_stats=gh_stats))
    out.extend(discover_gtahub_catalog(now, seen_host))
    out.extend(discover_codefloe_catalog(now, seen_host, since_dt=discover_since, stats=discover_notes))
    out.extend(discover_codeberg_catalog(now, seen_host, since_dt=discover_since, stats=discover_notes))
    out.extend(
        discover_gitlab_and_indexes(
            discover_since, now, gh_headers, cache, seen_host, harvested_rids=rids_pool
        )
    )
    out.extend(
        discover_radicle(
            now,
            seen_host,
            delegate_dids=radicle_delegates,
            candidate_rids=sorted(rids_pool),
            max_probe=3,
            stats=discover_notes,
        )
    )
    return out if out else ["_Sin repos nuevos relevantes fuera de la lista actual._"]


RE_VIVID_EXACT = re.compile(r"\bVIvid\b")


def filter_inbox_for_briefing(inbox_text):
    """
    Compress ops/inbox.md for briefing_ia.md without modifying ops/inbox.md on disk:
      - Keeps 100% of Apple Silicon / Mac / PS5 / DMCA / PortWatch / MetalWatch signals.
      - Drops off-topic AI news, personal chatter, and Reddit shitposts/dramas (without
        letting casual comment chatter like firefox/ddr3 drop strong Mac/PS5 posts).
      - Caps PC-only threads/tweets to the top 8 high-signal technical breakthroughs per source.
    """
    if not inbox_text or "## " not in inbox_text:
        return inbox_text
    header_lines, sections = parse_capture(inbox_text)
    if not sections:
        return inbox_text

    out = list(header_lines)
    total_in = 0
    total_kept = 0
    dropped_noise = 0
    capped_pc = 0

    for head, items in sections:
        total_in += len(items)
        kept_blocks = []
        pc_kept = 0
        is_mac_section = bool(re.search(r"reddit:r/(?:fitgirlremac|codeweavers_crossover)", head, re.I))
        for blk in items:
            blob = " ".join(blk)
            title_line = blk[0] if blk else ""
            is_mac_ps5 = is_mac_section or bool(RE_INBOX_MAC_PS5_KEEP.search(blob) or RE_VIVID_EXACT.search(blob))
            if RE_INBOX_OFFTOPIC.search(title_line) or (RE_INBOX_OFFTOPIC.search(blob) and not is_mac_ps5):
                dropped_noise += 1
                continue
            if is_mac_ps5:
                if has_fg_warning(blob) and "[⚠️ FG]" not in blk[0]:
                    blk = [blk[0].replace("- ", "- [⚠️ FG] ", 1)] + blk[1:]
                kept_blocks.append(blk)
                continue
            if RE_INBOX_PC_SIGNAL.search(blob) and pc_kept < 8:
                compact_blk = [blk[0]]
                comment_cnt = 0
                for sub in blk[1:]:
                    if sub.lstrip().startswith(">"):
                        compact_blk.append("  > " + clean(sub.lstrip("> "), 280))
                    elif sub.lstrip().startswith("- *Link:*"):
                        compact_blk.append(sub)
                    elif sub.lstrip().startswith("- *Top comment:*") and comment_cnt < 1:
                        compact_blk.append("  - *Top comment:* " + clean(sub.split("*Top comment:*", 1)[1], 180))
                        comment_cnt += 1
                kept_blocks.append(compact_blk)
                pc_kept += 1
            else:
                capped_pc += 1
        if kept_blocks:
            total_kept += len(kept_blocks)
            clean_head = re.sub(r"\(\d+\)\s*$", f"({len(kept_blocks)}/{len(items)})", head)
            out.append("")
            out.append(clean_head)
            for blk in kept_blocks:
                out.extend(blk)

    out.append("")
    out.append(f"_Filtro automático radar v{RADAR_VERSION}: {total_kept}/{total_in} items retenidos ({dropped_noise} off-topic/memes + {capped_pc} PC secundarios omitidos; original completo en ops/inbox.md)._")
    return "\n".join(out)


def check_anyps5_discussions(since_dt, now, gh_headers, active_repos, hours=10.0, gh_stats=None):
    """
    Poll boykopovar/AnyPS5 GitHub Discussions via GraphQL when an auth token is available.
    Why: High-signal Mac/PPSA38500 relinker/256-bit reports often live in Discussions rather than Issues.
    """
    if not gh_headers.get("Authorization"):
        return []
    eff_since = min(since_dt, now - timedelta(hours=72)) if hours < 24 else since_dt
    query = """
    query {
      repository(owner: "boykopovar", name: "AnyPS5") {
        discussions(first: 12, orderBy: {field: UPDATED_AT, direction: DESC}) {
          nodes {
            number
            title
            updatedAt
            url
            author { login }
            bodyText
            comments(last: 12) {
              nodes {
                updatedAt
                author { login }
                bodyText
              }
            }
          }
        }
      }
    }
    """
    code, data = fetch_graphql(query, gh_headers, timeout=15)
    if gh_stats is not None:
        if code == 200 and isinstance(data, dict) and not data.get("errors"):
            gh_stats["ok"] += 1
        elif code == 200 and isinstance(data, dict) and data.get("errors"):
            err_msg = clean(str(data["errors"][0].get("message") if isinstance(data["errors"][0], dict) else data["errors"][0]), 120)
            gh_stats["errors"].append(f"graphql AnyPS5: {err_msg}")
        else:
            gh_stats["errors"].append(_format_http_error(code, data, "graphql AnyPS5"))
    if code != 200 or not isinstance(data, dict):
        return []
    nodes = (((data.get("data") or {}).get("repository") or {}).get("discussions") or {}).get("nodes") or []
    # Why: Require strict VI/PS5 tokens OR explicit Mac/Apple Silicon hardware (excluding generic "ps5") + AnyPS5/relinker
    mac_only_re = re.compile(
        r"\b(m[1-6](?:\s*(?:pro|max|ultra|air))?|apple\s*silicon|mac\s*mini|macbook|macos|metal(?:fx)?|moltenvk|arm64|rosetta)\b",
        re.I,
    )
    anyps5_mac_topic_re = re.compile(r"\b(anyps5|relinker|256-bit|madeira)\b", re.I)
    hits = []
    for d in nodes:
        if not isinstance(d, dict):
            continue
        num = d.get("number")
        title = clean(d.get("title") or "", 120)
        d_dt = parse_iso(d.get("updatedAt"))
        d_author = (d.get("author") or {}).get("login") or "?"
        d_blob = f"{title} {d.get('bodyText') or ''}"
        matched_comments = []
        for c in ((d.get("comments") or {}).get("nodes") or []):
            if not isinstance(c, dict):
                continue
            c_dt = parse_iso(c.get("updatedAt"))
            if not c_dt or c_dt < eff_since:
                continue
            c_txt = c.get("bodyText") or ""
            c_blob = f"{title} {c_txt}"
            if RE_KYTY_VI_SIGNAL.search(c_blob) or (mac_only_re.search(c_blob) and anyps5_mac_topic_re.search(c_blob)):
                if since_dt <= c_dt <= now:
                    active_repos.add("boykopovar/anyps5")
                c_auth = (c.get("author") or {}).get("login") or "?"
                matched_comments.append(f"  - *{c_auth}* ({time_ago(c_dt, now)}): {clean(c_txt, 160)}")
        title_hit = bool(
            d_dt and d_dt >= eff_since and (
                RE_KYTY_VI_SIGNAL.search(d_blob) or (mac_only_re.search(d_blob) and anyps5_mac_topic_re.search(d_blob))
            )
        )
        if title_hit or matched_comments:
            if title_hit and since_dt <= d_dt <= now:
                active_repos.add("boykopovar/anyps5")
            hits.append(f"- **#{num}** ({time_ago(d_dt, now)}) **{title}** - *{d_author}*")
            hits.extend(matched_comments[:4])
    if hits:
        return ["### `boykopovar/AnyPS5` Discussions (Mac / PPSA38500)"] + hits
    return []


class PlaybookQueue(NamedTuple):
    lines: list
    gold_count: int
    expired_count: int


def load_playbook_queue_section(today=None):
    """Report expired watches without moving or promoting local evidence."""
    today = today or datetime.now(timezone.utc).date()
    path = Path(OPS_DIR) / "engineering_log.md"
    section = ""
    if not path.exists():
        path = Path(OPS_DIR) / "playbook_queue.md"
        section = "gold"
        if not path.exists():
            return PlaybookQueue([], 0, 0)
    raw = re.sub(r"<!--.*?-->", "", path.read_text(encoding="utf-8"), flags=re.S)
    pending = []
    expired = 0
    for line in raw.splitlines():
        if line.startswith("## "):
            heading = line[3:].strip()
            if re.match(r"GOLD\s*/\s*IRIDIO\b", heading, re.I):
                section = "gold"
            elif re.match(r"WATCH\b", heading, re.I):
                section = "watch"
            else:
                section = ""
        if not line.startswith("- ") or re.match(r"- \[x\]", line, re.I):
            continue
        if section == "gold":
            pending.append(line.rstrip())
        elif section == "watch":
            opened = re.search(r"\[opened:\s*(\d{4}-\d{2}-\d{2})\]", line, re.I)
            if opened:
                try:
                    age = (today - date.fromisoformat(opened[1])).days
                except ValueError:
                    print(f"WARN: invalid WATCH date {opened[1]} in {path}", file=sys.stderr)
                    continue
                if age > 21:
                    expired += 1
    lines = [f"## Playbook Delta Queue (GOLD: {len(pending)} pending)", *pending, ""] if pending else []
    return PlaybookQueue(lines, len(pending), expired)


def playbook_health():
    limit = mw_build.PLAYBOOK_MAX_BYTES
    try:
        size = (Path(ROOT) / "docs" / "playbook.md").stat().st_size
    except OSError as exc:
        return "WARN", f"margen desconocido ({exc.strerror})"
    delta = limit - size
    margin = f"{delta:,} B libres" if delta >= 0 else f"{-delta:,} B de exceso"
    return ("OK" if delta >= 0 else "WARN"), f"{margin} ({size:,}/{limit:,} B)"


def check_github_pc_crossover(slug, since_dt, now, gh_headers, cache, gh_stats, crossover_hits):
    """Scan recent GitHub releases of PC upstream repos for macOS/Apple Silicon crossover signals."""
    rel_url = f"https://api.github.com/repos/{slug}/releases?per_page=5"
    code, releases, rh, hit = fetch_json(rel_url, gh_headers, cache=cache)
    _record_gh_call(gh_stats, code, rh, hit)
    found = []
    if code not in (200, 304) or not isinstance(releases, list):
        return found
    for rel in releases:
        if not isinstance(rel, dict) or rel.get("draft"):
            continue
        published = parse_iso(rel.get("published_at") or rel.get("created_at"))
        if not published or not (since_dt <= published <= now):
            continue
        cx = detect_pc_to_mac_crossover(slug, rel)
        if cx:
            found.append(cx)
            if crossover_hits is not None:
                crossover_hits.append(cx)
    return found


def executive_summary(hours, discover, active_repos, headlines, counts, recent_runs,
                      new_configs, queue, playbook_detail, partial=False, crossover_hits=None):
    mode = "weekly --discover" if discover else "daily fast"
    coverage = " · **Cobertura parcial**" if partial else ""
    regressions = [r for r in recent_runs if mw_build.is_regression(r)]
    local = ""
    if regressions:
        r = max(regressions, key=lambda row: row.get("tested_at") or row.get("date") or "")
        local = f" · {r.get('project', '?')} · {r.get('mac', '?')} ({r.get('id', '?')})"
        if r.get("frame_generation") in {"off", "on_excluded"}:
            if r.get("fps_avg") is not None:
                local += f" · media de {r['fps_avg']} FPS nativos"
            elif r.get("fps_median") is not None:
                local += f" · mediana de {r['fps_median']} FPS nativos"
    cx_list = crossover_hits or []
    if cx_list:
        cx_parts = []
        for cx in cx_list[:4]:
            det = ", ".join(cx["assets"][:2]) if cx.get("assets") else ", ".join(cx.get("signals") or [])
            cx_parts.append(f"`{cx['repo']}` `{cx['tag']}` ({det})")
        cx_text = " · ".join(cx_parts)
    else:
        cx_text = "sin señales nuevas"
    return "\n".join([
        "## Executive Radar Summary",
        f"- **Repositorios con cambios en {hours:g} h** {len(active_repos)} · **Modo** {mode}{coverage}",
        f"- **Pruebas Mac** {counts['all_time_verified']} de {counts['all_time_total']} verificadas · "
        f"**Últimos 7 días** {counts['verified_7d']} de {counts['total_7d']} verificadas · "
        f"**Configuraciones nuevas** {len(new_configs)}",
        f"- **Benchmark candidato** · {headlines.get('benchmark', 'sin señales nuevas')}",
        f"- **2nd-Mac** · {headlines.get('second', 'sin candidatos')}",
        f"- **PC-to-Mac Crossover** · {cx_text}",
        f"- **Posible regresión** · {headlines.get('regression', 'sin avisos nuevos')} · "
        f"Casos marcados en 7 días · {len(regressions)}{local}",
        f"- **GOLD pendiente** {queue.gold_count} · **WATCH >21d** {queue.expired_count} "
        f"para archivar · **Playbook** {playbook_detail}",
    ])


def build_briefing_text(prompt_txt, memory_txt, health_md, summary_md, top4_md, snap_lines, delta_sections):
    """Put health and decisions first, then retain the editor contract and evidence."""
    sections = [
        health_md.strip(),
        summary_md.strip(),
        prompt_txt.strip(),
        memory_txt.strip(),
        "\n".join(top4_md),
        "\n".join(snap_lines),
        "\n".join(delta_sections).strip(),
    ]
    return clean_radar_text("\n\n---\n\n".join(filter(None, sections)) + "\n")


def main():
    reset_transport_state()
    hours = 10.0
    do_discover = False
    check_archived = False
    for arg in sys.argv[1:]:
        if arg == "--discover":
            do_discover = True
        elif arg == "--check-archived":
            check_archived = True
        else:
            try:
                hours = float(arg)
            except ValueError:
                pass

    now = datetime.now(timezone.utc)
    since_dt = now - timedelta(hours=hours)
    since_iso = since_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        projects = load_json_required(os.path.join(DATA_DIR, "projects.json"))
        mac_tests = load_json_required(os.path.join(DATA_DIR, "mac_tests.json"))
        pc_refs = load_json_required(os.path.join(DATA_DIR, "pc_refs.json"))
        ps5_tools = load_json_required(os.path.join(DATA_DIR, "ps5_tools.json"))
        meta = load_json_required(os.path.join(DATA_DIR, "meta.json"))
        ecosystem = load_json_required(os.path.join(DATA_DIR, "ecosystem.json"))
    except ValueError as exc:
        sys.exit(f"ERROR: {exc}")

    counts, recent_runs, new_configs = mw_build.summarize_mac_runs(now.date(), mac_tests)
    queue = load_playbook_queue_section(now.date())
    playbook_status, playbook_detail = playbook_health()
    token = get_token()
    gh_headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"MetalWatch-VI/{RADAR_VERSION}",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        gh_headers["Authorization"] = f"Bearer {token}"

    cache = load_json_safe(CACHE_FILE, {})
    private_watch = load_json_safe(os.path.join(DATA_DIR, "private_watch.json"), {})
    launcher_tags = {
        str(l.get("repo", "")).lower(): str(l.get("release_tag", ""))
        for l in (ecosystem.get("launchers") or [])
        if is_github_slug(l.get("repo"))
    }
    self_reported_repos = {
        str(p.get("repo", "")).lower()
        for p in projects
        if not p.get("archived") and p.get("verification") == "Self-reported" and is_github_slug(p.get("repo"))
    }
    deep_candidates = []
    headlines = {}
    crossover_hits = []

    # Count distinct repositories, never their branches, idle probes or errors.
    active_repos = set()
    gh_stats = {"ok": 0, "hits": 0, "errors": [], "known_or_gone": [], "rem": "?", "active_repos": active_repos}
    gtahub_stats = {"checks": 0, "errors": []}

    mac_repos = _dedup_ci(
        [p["repo"] for p in projects if not p.get("is_private") and is_github_slug(p.get("repo"))]
        + list(EXTRA_MAC_WATCH)
    )
    ps5_repos = _dedup_ci(
        [t["repo"] for t in ps5_tools if is_github_slug(t.get("repo"))]
        + list(EXTRA_PS5_WATCH)
    )
    pc_slugs_from_refs = [
        r["repo"] for r in pc_refs
        if is_github_slug(r.get("repo"))
        and "404" not in str(r.get("status", ""))
        and "451" not in str(r.get("status", ""))
    ]
    pc_live_repos = _dedup_ci(pc_slugs_from_refs + UPSTREAM_WATCH_REPOS)
    known_404_repos = _dedup_ci(
        [
            r["repo"] for r in pc_refs
            if is_github_slug(r.get("repo"))
            and ("404" in str(r.get("status", "")) or "451" in str(r.get("status", "")))
            and "discontinued" not in str(r.get("status", "")).lower()
            and "no mirror" not in str(r.get("status", "")).lower()
        ]
        + KNOWN_404_MIRRORS
    )
    tool_repos = _dedup_ci(ECOSYSTEM_TOOL_WATCH)
    own_repo = meta.get("repo_slug") or "metalwatch-vi/metalwatch-vi.github.io"
    archived_repos = {str(p.get("repo", "")).lower() for p in projects if p.get("archived") and is_github_slug(p.get("repo"))}
    active_mac_repos = [r for r in mac_repos if check_archived or r.lower() not in archived_repos]

    github_known = {
        r.lower() for r in active_mac_repos + tool_repos + ps5_repos + pc_live_repos + known_404_repos + [own_repo]
    }
    known_lower = set(github_known)
    known_lower.update(GTAHUB_ALIAS_SLUGS)
    known_host_slugs = {("github.com", r) for r in github_known}
    for host, slug, _ in FORGEJO_DIRECT_WATCH:
        known_lower.update((slug.lower(), _normalize_gtahub_slug(slug)))
        known_host_slugs.add((host.lower(), slug.lower()))
        if host.lower() == "git.gtahub.st":
            known_host_slugs.add((host.lower(), _normalize_gtahub_slug(slug)))
    for rid, _, _ in RADICLE_DIRECT_WATCH:
        known_host_slugs.add(("radicle", rid.lower()))
    proj_scores = {str(p.get("repo", "")).lower(): float(p.get("score", 0.0)) for p in projects if is_github_slug(p.get("repo"))}

    delta_sections = [
        f"# MetalWatch-VI Radar Delta - últimas {hours:g}h",
        f"- **UTC:** `{now.strftime('%Y-%m-%dT%H:%M:%SZ')}` (desde `{since_iso}`)",
        "",
    ]
    fetched_text_blocks = []
    mac_ps5_blocks = []

    no_mirror_gone = {
        str(p.get("repo", "")).lower()
        for p in projects
        if is_github_slug(p.get("repo"))
        and not p.get("mirror_url")
        and ("451" in str(p.get("repo_status", "")) or "404" in str(p.get("repo_status", "")))
        and "no mirror" in str(p.get("repo_status", "")).lower()
    }
    skipped_archived = []
    idle_mac_summaries = []
    mac_section = ["## Apple Silicon Repos (Native + Fast Track)"]
    for slug in mac_repos:
        if not check_archived and slug.lower() in archived_repos:
            skipped_archived.append(slug)
            continue
        print(f"Consultando {slug}...", file=sys.stderr)
        is_groundwork = slug.lower() in proj_scores and proj_scores[slug.lower()] < 10.0
        lines_repo = inspect_github_repo(
            slug, since_dt, now, gh_headers, cache, gh_stats, gtahub_stats,
            include_comments=not is_groundwork,
            check_readme=True,
            body_limit=220 if is_groundwork else 300,
            max_commits=6 if is_groundwork else 12,
            max_prs=6 if is_groundwork else 12,
            max_issues=5 if is_groundwork else 10,
            max_comments=0 if is_groundwork else 10,
            item_filter_re=RE_GROUNDWORK_SIGNAL if is_groundwork else None,
            compact_summary=is_groundwork,
            skip_mirror_probe=(slug.lower() in no_mirror_gone),
            self_reported_repos=self_reported_repos,
            deep_candidates=deep_candidates,
            headlines=headlines,
        )
        was_idle = (len(lines_repo) == 3 and lines_repo[-1] == "_Sin actividad relevante en esta ventana._")
        if slug.lower() in launcher_tags:
            rel_lines, rel_cand = check_launcher_release(
                slug, launcher_tags[slug.lower()], gh_headers, cache, gh_stats, now, since_dt
            )
            if rel_cand:
                if was_idle:
                    lines_repo.pop()
                    was_idle = False
                lines_repo.extend(rel_lines)
                deep_candidates.append(rel_cand)
            elif rel_lines and not was_idle:
                lines_repo.extend(rel_lines)
        fetched_text_blocks.append((slug, lines_repo))
        mac_ps5_blocks.append((slug, lines_repo))
        if was_idle:
            idle_mac_summaries.append(f"`{slug}` ({lines_repo[1]})")
        else:
            mac_section.extend(lines_repo)
            mac_section.append("")

    codeberg_repos = _dedup_ci(
        f"{parts[0]}/{parts[1]}"
        for p in projects
        if not p.get("archived") and not p.get("is_private")
        and str(p.get("url") or "").lower().startswith("https://codeberg.org/")
        for parts in [urllib.parse.urlparse(p["url"]).path.strip("/").split("/")]
        if len(parts) >= 2
    )
    cb_stats = {"checks": 0, "errors": []}
    for cb_slug in codeberg_repos:
        known_host_slugs.add(("codeberg.org", cb_slug.lower()))
        print(f"Consultando Codeberg {cb_slug}...", file=sys.stderr)
        ok, cb_lines, cb_status, cb_active, cb_cands = check_codeberg(cb_slug, since_dt, now)
        cb_stats["checks"] += 1
        if not ok:
            cb_stats["errors"].append(f"{cb_slug}: {cb_status}")
        if cb_active:
            active_repos.add(f"codeberg.org/{cb_slug.lower()}")
        deep_candidates.extend(cb_cands)
        fetched_text_blocks.append((f"codeberg.org/{cb_slug}", cb_lines))
        mac_ps5_blocks.append((f"codeberg.org/{cb_slug}", cb_lines))
        if cb_active or not ok:
            mac_section.extend(cb_lines)
            mac_section.append("")
        else:
            idle_mac_summaries.append(f"`codeberg.org/{cb_slug}` ({cb_lines[1]})")

    pc_section = ["## PC Reference Repos (Upstream & Ceiling - Compact Mac/Arch Signals)"]
    direct_checked = set()
    direct_resolved = set()
    forgejo_errors = []
    forgejo_soft_errors = []
    for host, slug, role in FORGEJO_DIRECT_WATCH:
        full = f"{host}/{slug}"
        print(f"Consultando Forgejo/Gitea {full}...", file=sys.stderr)
        is_pc_upstream = "pc" in role.lower()
        ok, lines, status, active = check_forgejo_repo(
            host, slug, role, since_dt, now, active_repos, deep_candidates,
            crossover_hits=crossover_hits if is_pc_upstream else None,
        )
        direct_checked.add((host, slug))
        if ok or active:
            direct_resolved.add((host, slug))
        if not ok:
            if host.lower() in FORGEJO_SOFT_FAIL_HOSTS:
                forgejo_soft_errors.append(f"{full}: {status}")
            else:
                forgejo_errors.append(f"{full}: {status}")
        fetched_text_blocks.append((full, lines))
        if role.startswith("Mac"):
            mac_ps5_blocks.append((full, lines))
            if ok and not active:
                idle_mac_summaries.append(f"`{full}` ({lines[1]})")
            else:
                mac_section.extend([*lines, ""])
        else:
            pc_section.extend([*lines, ""])

    radicle_stats = {"checks": 0, "errors": []}
    radicle_mac_delegates = []
    for rid, r_label, r_role in RADICLE_DIRECT_WATCH:
        print(f"Consultando Radicle {r_label} ({rid})...", file=sys.stderr)
        ok, r_lines, r_status, r_active, r_dids = check_radicle_repo(
            rid, r_label, r_role, since_dt, now, active_repos, cache=cache
        )
        radicle_stats["checks"] += 1
        if not ok:
            radicle_stats["errors"].append(f"{r_label}: {r_status}")
        if r_role.startswith("Mac"):
            radicle_mac_delegates.extend(r_dids)
            fetched_text_blocks.append((f"radicle/{r_label}", r_lines))
            mac_ps5_blocks.append((f"radicle/{r_label}", r_lines))
            if ok and not r_active:
                idle_mac_summaries.append(f"`radicle/{r_label}` ({r_lines[1]})")
            else:
                mac_section.extend([*r_lines, ""])
        else:
            fetched_text_blocks.append((f"radicle/{r_label}", r_lines))
            pc_section.extend([*r_lines, ""])

    if idle_mac_summaries:
        mac_section.append(f"_Sin actividad en ventana ({len(idle_mac_summaries)} repos activos):_ " + " · ".join(idle_mac_summaries))
        mac_section.append("")

    for slug in tool_repos:
        print(f"Consultando herramienta {slug}...", file=sys.stderr)
        is_strict_mac_tool = ("klbf-lab" in slug.lower()) or ("vilauncher" in slug.lower())
        lines_repo = inspect_github_repo(
            slug, since_dt, now, gh_headers, cache, gh_stats, gtahub_stats,
            include_comments=False, check_readme=True, body_limit=160,
            max_commits=6, max_prs=6, max_issues=4,
            item_filter_re=RE_KLBF_MAC_SIGNAL if is_strict_mac_tool else RE_TOOL_MAC_SIGNAL,
            compact_summary=True,
            strict_topic_filter=is_strict_mac_tool,
        )
        if slug.lower() in launcher_tags:
            rel_lines, rel_cand = check_launcher_release(
                slug, launcher_tags[slug.lower()], gh_headers, cache, gh_stats, now, since_dt
            )
            if rel_lines:
                lines_repo.extend(rel_lines)
            if rel_cand:
                deep_candidates.append(rel_cand)
        fetched_text_blocks.append((slug, lines_repo))
        mac_section.extend(lines_repo)
        mac_section.append("")

    branch_watch_targets = list(EXTRA_MAC_BRANCH_WATCH)
    seen_branch_keys = {(s.lower(), b) for s, b in branch_watch_targets}
    for d_slug in DYNAMIC_BRANCH_WATCH_REPOS:
        print(f"Descubriendo ramas en {d_slug}...", file=sys.stderr)
        br_url = f"https://api.github.com/repos/{d_slug}/branches?per_page=30"
        br_code, branches, rh, hit = fetch_json(br_url, gh_headers, cache=cache)
        _record_gh_call(gh_stats, br_code, rh, hit)
        if br_code in (200, 304) and isinstance(branches, list):
            for br in branches:
                b_name = br.get("name") or ""
                if not b_name or b_name == "main":
                    continue
                key = (d_slug.lower(), b_name)
                if key not in seen_branch_keys:
                    seen_branch_keys.add(key)
                    branch_watch_targets.append((d_slug, b_name))

    idle_branch_summaries = []
    for b_slug, b_name in branch_watch_targets:
        print(f"Consultando rama {b_slug}@{b_name}...", file=sys.stderr)
        c_url = f"https://api.github.com/repos/{b_slug}/commits?sha={urllib.parse.quote(b_name)}&per_page=20"
        c_code, commits, rh, hit = fetch_json(c_url, gh_headers, cache=cache)
        _record_gh_call(gh_stats, c_code, rh, hit)
        if c_code in (200, 304) and isinstance(commits, list):
            recent_c = []
            for c in commits:
                co = c.get("commit") or {}
                dt = parse_iso((co.get("committer") or {}).get("date") or (co.get("author") or {}).get("date"))
                if dt and since_dt <= dt <= now:
                    sha = (c.get("sha") or "")[:7]
                    msg = clean((co.get("message") or "").splitlines()[0], 135)
                    recent_c.append(f"- `{sha}` ({time_ago(dt, now)}) **{msg}**")
            if recent_c:
                active_repos.add(b_slug.lower())
                b_lines = [f"### `{b_slug}` (rama `{b_name}`)"] + recent_c
                fetched_text_blocks.append((f"{b_slug}@{b_name}", b_lines))
                mac_ps5_blocks.append((f"{b_slug}@{b_name}", b_lines))
                mac_section.extend(b_lines)
                mac_section.append("")
            else:
                idle_branch_summaries.append(f"`{b_slug}@{b_name}`")
    if idle_branch_summaries:
        mac_section.append(
            f"_Ramas extra sin commits en ventana ({len(idle_branch_summaries)}): "
            + " · ".join(idle_branch_summaries)
            + "_"
        )
        mac_section.append("")

    ps5_section = ["## PS5 Watch & Tools"]
    for slug in ps5_repos:
        print(f"Consultando PS5 {slug}...", file=sys.stderr)
        low_slug = slug.lower()
        is_kyty_or_upstream_ps5 = "kytyps5" in low_slug or low_slug == "boykopovar/anyps5"
        is_anyps5_mac = any(k in low_slug for k in ("anyps5-arm", "anyps5-osx", "rinnecoder", "madeira"))
        is_noisy_ps5 = is_kyty_or_upstream_ps5 or is_anyps5_mac
        is_compact_ps5 = any(k in low_slug for k in ("anyps5", "madeira"))
        ps5_filter = RE_KYTY_VI_SIGNAL if is_kyty_or_upstream_ps5 else (RE_ANYPS5_MAC_SIGNAL if is_anyps5_mac else None)
        lines_repo = inspect_github_repo(
            slug, since_dt, now, gh_headers, cache, gh_stats, gtahub_stats,
            include_comments=True, check_readme=True,
            body_limit=260 if is_noisy_ps5 else 300,
            max_commits=8, max_prs=8, max_issues=8, max_comments=8,
            item_filter_re=ps5_filter,
            compact_summary=is_compact_ps5,
            strict_topic_filter=is_noisy_ps5,
            self_reported_repos=self_reported_repos,
            deep_candidates=deep_candidates,
            headlines=headlines,
        )
        fetched_text_blocks.append((slug, lines_repo))
        mac_ps5_blocks.append((slug, lines_repo))
        ps5_section.extend(lines_repo)
        ps5_section.append("")

    disc_lines = check_anyps5_discussions(since_dt, now, gh_headers, active_repos, hours=hours, gh_stats=gh_stats)
    if disc_lines:
        fetched_text_blocks.append(("boykopovar/AnyPS5#discussions", disc_lines))
        mac_ps5_blocks.append(("boykopovar/AnyPS5#discussions", disc_lines))
        ps5_section.extend(disc_lines)
        ps5_section.append("")

    for slug in pc_live_repos:
        print(f"Consultando PC ref {slug}...", file=sys.stderr)
        lines_repo = inspect_github_repo(
            slug, since_dt, now, gh_headers, cache, gh_stats, gtahub_stats,
            include_comments=False, check_readme=False, body_limit=140,
            max_commits=5, max_prs=6, max_issues=4,
            item_filter_re=RE_PC_ARCH_SIGNAL, compact_summary=True,
        )
        cx_found = check_github_pc_crossover(slug, since_dt, now, gh_headers, cache, gh_stats, crossover_hits)
        for cx in cx_found:
            det = ", ".join(cx["assets"][:2]) if cx.get("assets") else ", ".join(cx.get("signals") or [])
            lines_repo.append(f"- 🍎 **PC-to-Mac Crossover:** release `{cx['tag']}` ({det})")
        fetched_text_blocks.append((slug, lines_repo))
        pc_section.extend(lines_repo)
        pc_section.append("")

    for slug in known_404_repos:
        # A successful direct probe already rendered this upstream. Only try untested fallbacks.
        if direct_resolved.intersection(GTAHUB_ALIAS_SLUGS.get(slug.lower(), ())):
            continue
        print(f"Comprobando mirror gtahub para {slug}...", file=sys.stderr)
        ok, m_lines, m_status = check_gtahub(
            slug, since_dt, now, active_repos, skip_targets=direct_checked, prefer_github_mirror=True
        )
        gtahub_stats["checks"] += 1
        if not ok:
            gtahub_stats["errors"].append(f"{slug}: {m_status}")
        pc_section.append(f"### `{slug}` (Known GitHub 404/451 -> Mirror)")
        pc_section.extend(m_lines)
        pc_section.append("")

    # Read ops/inbox.md early so its Mac/PS5 benchmarks feed the top Hardware Digest too
    inbox_path = Path(OPS_DIR) / "inbox.md"
    inbox_text = inbox_path.read_text(encoding="utf-8").strip() if inbox_path.exists() else ""

    print("Comprobando GitHub Notifications (menciones/respuestas sin leer)...", file=sys.stderr)
    notif_lines = check_github_notifications(now, gh_headers, gh_stats)
    delta_sections.append("## GitHub Unread Notifications & Mentions")
    delta_sections.extend(notif_lines)
    delta_sections.append("")

    print(f"Comprobando Issues/PRs propios ({own_repo})...", file=sys.stderr)
    own_inbox_lines = check_own_repo_inbox(own_repo, since_dt, now, gh_headers, cache, gh_stats)
    delta_sections.append(f"## MetalWatch-VI Incoming Issues & PRs (`{own_repo}`)")
    delta_sections.extend(own_inbox_lines)
    delta_sections.append("")

    print("Comprobando citas externas de metalwatch-vi en otros repos...", file=sys.stderr)
    ext_cite_lines = check_external_citations(own_repo, since_dt, now, gh_headers, cache, gh_stats)
    if ext_cite_lines:
        delta_sections.append("## GitHub External Citations (Non-Mentioned Issues/PRs, 36h)")
        delta_sections.extend(ext_cite_lines)
        delta_sections.append("")

    # Place high-signal Apple Silicon & PS5 hardware benchmarks right at the top of the delta
    bench_digest = extract_benchmark_digest(mac_ps5_blocks, inbox_text)
    for item in bench_digest:
        record_candidate(headlines, "", item.removeprefix("- "), "2ND-MAC" in item)
    delta_sections.append("## Apple Silicon & PS5 Benchmark Digest")
    delta_sections.extend(bench_digest if bench_digest else ["_Sin nuevos benchmarks hardware detectados en esta ventana._"])
    delta_sections.append("")

    deep_dive_lines = format_auto_deep_dive(deep_candidates)
    if deep_dive_lines:
        delta_sections.extend(deep_dive_lines)

    delta_sections.extend(mac_section)
    delta_sections.extend(ps5_section)
    delta_sections.extend(pc_section)

    print("Comprobando github/dmca...", file=sys.stderr)
    dmca_lines = check_dmca_takedowns(since_dt, now, gh_headers, cache, gh_stats)
    delta_sections.append("## Official GitHub DMCA Watch (`github/dmca`)")
    delta_sections.extend(dmca_lines)
    delta_sections.append("")

    print("Consultando PortWatch tracker.json + community.json...", file=sys.stderr)
    harvested_rids = set()
    pw_status, pw_lines, pw_top4, pw_ts, mac_ps5_leads = fetch_portwatch(
        cache, existing_pc_refs=pc_refs, harvested_rids=harvested_rids
    )
    pw_sync_note = f"Read-only (legacy tracker.json {pw_ts}; curated live pc_refs.json preserved)"

    delta_sections.append("## PortWatch Live PC Leaderboard (Top 4 Auto-Sync)")
    delta_sections.append(f"- **Sync status:** {pw_sync_note}")
    delta_sections.extend(pw_lines)
    delta_sections.append("")

    delta_sections.append("## PortWatch Mac/PS5 Leads")
    delta_sections.extend(mac_ps5_leads if mac_ps5_leads else ["_Sin leads Mac/PS5 en tracker.json._"])
    delta_sections.append("")

    print("Escaneando señales de forks privados...", file=sys.stderr)
    priv_lines = scan_private_fork_signals(
        private_watch,
        fetched_text_blocks,
        since_dt,
        now,
        gh_headers,
        cache,
        known_lower=known_lower,
        gh_stats=gh_stats,
    )
    delta_sections.append("## Private Fork Signals")
    delta_sections.extend(priv_lines)
    delta_sections.append("")

    discover_notes = []
    if do_discover:
        discover_since = min(since_dt, now - timedelta(days=7))
        tracked_rids = {rid.lower() for rid, _, _ in RADICLE_DIRECT_WATCH}
        text_blobs = [inbox_text] + [
            "\n".join(lines) for _, lines in fetched_text_blocks
        ] + pw_lines + mac_ps5_leads
        harvested_rids.update(harvest_radicle_rids(text_blobs, known_rids=tracked_rids))
        print("Buscando repos nuevos Mac / PS5 (multi-forge 7d window)...", file=sys.stderr)
        delta_sections.append("## GitHub Discovery")
        delta_sections.extend(
            discover_repos(
                discover_since,
                now,
                gh_headers,
                cache,
                known_lower,
                gh_stats=gh_stats,
                extra_host_slugs=known_host_slugs,
                radicle_delegates=radicle_mac_delegates,
                harvested_rids=harvested_rids,
                discover_notes=discover_notes,
            )
        )
        delta_sections.append("")

    delta_sections.extend(queue.lines)

    if inbox_text:
        delta_sections.append("## Manual Inbox (ops/inbox.md - Filtered)")
        delta_sections.append(filter_inbox_for_briefing(inbox_text))
        delta_sections.append("")

    gh_status = "OK" if not gh_stats["errors"] else f"WARN ({len(gh_stats['errors'])} errors)"
    gh_detail = f"{gh_stats['ok']} calls 200 OK · {gh_stats['hits']} cache 304 · quota left: {gh_stats['rem']}"
    if skipped_archived:
        gh_detail += f" · archived skipped: {len(skipped_archived)} (--check-archived to probe)"
    if gh_stats["known_or_gone"]:
        gh_detail += f" · gone/mirror: {', '.join(gh_stats['known_or_gone'])}"
    if gh_stats["errors"]:
        gh_detail += f" · errs: {'; '.join(gh_stats['errors'])}"

    gt_status = "SKIPPED" if gtahub_stats["checks"] == 0 else ("OK" if not gtahub_stats["errors"] else "WARN (timeout/unavailable)")
    gt_detail = f"{gtahub_stats['checks']} mirror checks" + (f" · {'; '.join(gtahub_stats['errors'])}" if gtahub_stats["errors"] else "")

    health_rows = [
        "## Source Health",
        "| Source | Status | Details |",
        "| --- | --- | --- |",
        f"| GitHub API | {gh_status} | {gh_detail} |",
        f"| PortWatch tracker.json | {pw_status} | {pw_sync_note} |",
        f"| git.gtahub.st | {gt_status} | {gt_detail} |",
    ]
    if direct_checked:
        if forgejo_errors:
            direct_status = f"WARN ({len(forgejo_errors)} errors)"
        elif forgejo_soft_errors:
            direct_status = f"OK ({len(forgejo_soft_errors)} soft-fail)"
        else:
            direct_status = "OK"
        hosts = ", ".join(sorted({host for host, _ in direct_checked}))
        detail = f"{len(direct_checked)} direct repo checks ({hosts})"
        if forgejo_errors:
            detail += " · " + "; ".join(forgejo_errors)
        if forgejo_soft_errors:
            detail += " · soft-fail: " + "; ".join(forgejo_soft_errors)
        health_rows.append(f"| Forgejo/Gitea | {direct_status} | {detail} |")
    if codeberg_repos or any("codeberg" in n.lower() for n in discover_notes):
        cb_status_str = "OK" if not cb_stats["errors"] else f"WARN ({len(cb_stats['errors'])} errors)"
        cb_detail = f"{cb_stats['checks']} direct repo checks"
        if cb_stats["errors"]:
            cb_detail += " · " + "; ".join(cb_stats["errors"])
        cb_disc_notes = [n for n in discover_notes if "codeberg" in n.lower()]
        if cb_disc_notes:
            cb_detail += " · " + "; ".join(cb_disc_notes)
        health_rows.append(f"| Codeberg API | {cb_status_str} | {cb_detail} |")
    if radicle_stats["checks"]:
        rad_status = "OK" if not radicle_stats["errors"] else f"WARN ({len(radicle_stats['errors'])} errors)"
        rad_detail = f"{radicle_stats['checks']} direct repo checks" + (
            f" · {'; '.join(radicle_stats['errors'])}" if radicle_stats["errors"] else ""
        )
        health_rows.append(f"| Radicle API | {rad_status} | {rad_detail} |")
    health_rows.extend([
        f"| data/mac_tests.json | OK | {counts['all_time_verified']} verified · "
        f"{counts['total_7d']} in 7d ({counts['verified_7d']} verified) · {len(new_configs)} new configs |",
        f"| docs/playbook.md | {playbook_status} | {playbook_detail} |",
        f"| ops/inbox.md | OK | {'Has notes' if inbox_text else 'Empty'} |",
        "",
    ])
    health_md = clean_radar_text("\n".join(health_rows))
    partial = bool(gh_stats["errors"] or cb_stats["errors"] or gtahub_stats["errors"]
                   or forgejo_errors or pw_status == "ERROR")
    summary_md = executive_summary(hours, do_discover, active_repos, headlines, counts, recent_runs,
                                   new_configs, queue, playbook_detail, partial=partial, crossover_hits=crossover_hits)

    top4_md = [
        "## Synced PC Ceiling Top 4 (`data/pc_refs.json`)",
        "| # | Name | Score | FPS | GPU | Status |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for idx, r in enumerate(pc_refs[:4], 1):
        top4_md.append(f"| {idx} | **{r.get('name', '?')}** | **{r.get('score', '?')}%** | {r.get('fps', '-')} | {r.get('gpu', '-')} | {r.get('status', '-')} |")

    raw_delta = health_md + "\n" + summary_md + "\n\n" + "\n".join(top4_md) + "\n\n" + "\n".join(delta_sections)
    with open(os.path.join(ROOT, "radar_latest.md"), "w", encoding="utf-8") as f:
        f.write(clean_radar_text(raw_delta))

    snap_lines = [f"## Published Snapshot (`{meta.get('last_updated_utc', '?')}`)"]
    for p in projects:
        snap_lines.append(f"- `{p['repo']}` · {p['track']} · {p['score']}% · {p['milestone']}")
    for r in pc_refs:
        snap_lines.append(f"- PC `{r['name']}` ({r['repo']}) · {r['score']}% · {r['fps']}")

    prompt_path = Path(OPS_DIR) / "PROMPT_EDITOR.md"
    if not prompt_path.exists():
        prompt_path = Path(OPS_DIR) / "WORKFLOW.md"
    prompt_txt = prompt_path.read_text(encoding="utf-8").strip() if prompt_path.exists() else ""
    memory_path = Path(OPS_DIR) / "MEMORY.md"
    memory_txt = memory_path.read_text(encoding="utf-8").strip() if memory_path.exists() else ""

    briefing = build_briefing_text(prompt_txt, memory_txt, health_md, summary_md, top4_md, snap_lines, delta_sections)

    with open(os.path.join(ROOT, "briefing_ia.md"), "w", encoding="utf-8") as f:
        f.write(briefing)

    save_cache(cache)

    print("\n" + health_md, file=sys.stderr)
    print(clean_radar_text(summary_md) + "\n", file=sys.stderr)
    print("\n".join(top4_md) + "\n", file=sys.stderr)
    print(f"✅ Guardado radar_latest.md y briefing_ia.md (cuota GitHub restante: {gh_stats['rem']})", file=sys.stderr)

    if sys.platform == "darwin":
        try:
            subprocess.run(["pbcopy"], input=briefing.encode("utf-8"), check=True, timeout=10)
            print("📋 briefing_ia.md copiado al portapapeles. Haz Cmd+V en el chat.", file=sys.stderr)
        except (OSError, subprocess.SubprocessError) as exc:
            print(f"WARN: pbcopy failed ({exc})", file=sys.stderr)


if __name__ == "__main__":
    main()
