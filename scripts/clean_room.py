"""Shared publication checks and local radar text filters."""
import re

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


def clean_radar_text(text):
    """Apply the publication tripwires to untrusted input before persisting local reports."""
    def safe_url(match):
        url = match[0]
        if RE_FORBIDDEN_DISTRIBUTION.search(url) or RE_FORBIDDEN_BRAND.search(url):
            return "[link removed]"
        return url

    text = text.replace("\u2014", "-")
    text = re.sub(r"(?:https?://|magnet:\?)\S+", safe_url, text, flags=re.I)
    text = RE_FORBIDDEN_DISTRIBUTION.sub("[link removed]", text)
    text = RE_FORBIDDEN_BRAND.sub("[redacted]", text)
    return re.sub(r"(?:\+\s*|\bRVA\s*[:=]?\s*)0x[0-9a-f]+", "[offset removed]", text, flags=re.I)
