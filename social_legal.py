"""Render-only notes for Telegram, mirrored unchanged to MAX by Repostbot.
The public site registry is authoritative; the reviewed local snapshot is an
offline fallback, never a reason to stop a valid crosspost.
"""
from functools import lru_cache
import json
from pathlib import Path
import re
import sys
from urllib.request import Request, urlopen

REGISTRY_URL = "https://iipike.ru/data/legal_notices.json"
FALLBACK = Path(__file__).with_name("legal_notices_fallback.json")
URL = re.compile(r"(?:https?://|www\.)[^\s<>]+", re.I)


def compile_rules(data):
    if data.get("schema_version") != 1:
        raise ValueError("Invalid legal registry")
    result, ids = [], set()
    for group in data["groups"]:
        if group["id"] in ids or not group["note"] or not group["source_url"].startswith("https://"):
            raise ValueError("Invalid legal group")
        ids.add(group["id"])
        for entity in group["entities"]:
            result.append((group["id"], group["note"], entity["id"],
                           re.compile(entity["pattern"]),
                           re.compile(entity["context_pattern"]) if entity.get("context_pattern") else None))
    return tuple(result)


@lru_cache(maxsize=1)
def fallback_rules():
    try:
        return compile_rules(json.loads(FALLBACK.read_text(encoding="utf-8")))
    except Exception as error:
        print("SOCIAL_LEGAL_FALLBACK_FAILED:", type(error).__name__, file=sys.stderr, flush=True)
        return ()


def load_rules():
    try:
        request = Request(REGISTRY_URL, headers={"User-Agent": "HPII-Social-Legal/1.0"})
        with urlopen(request, timeout=5) as response:
            raw = response.read(262145)
        if len(raw) > 262144:
            raise ValueError("Registry too large")
        return compile_rules(json.loads(raw))
    except Exception as error:
        print("SOCIAL_LEGAL_REGISTRY_UNAVAILABLE: using reviewed snapshot;",
              type(error).__name__, file=sys.stderr, flush=True)
        return fallback_rules()


def strip_notes(text, rules):
    """Remove known existing footer notes before the teaser is shortened."""
    text = text or ""
    for note in dict.fromkeys(rule[1] for rule in rules):
        # Dzen sometimes flattens paragraph breaks in feedData.
        text = re.sub(r"\*\s+" + re.escape(note), "", text)
    return text.strip()


def matches(text, pattern):
    urls = [m.span() for m in URL.finditer(text)]
    return [m for m in pattern.finditer(text)
            if not any(m.start() < b and a < m.end() for a, b in urls)]


def legal_teaser(title, teaser, rules):
    """Mark the first visible mention in the actual caption, never its title.
    A title-only match gets a footnote. No notes copied from hidden full text.
    """
    try:
        context = title + "\n" + teaser
        notes, positions, seen = {}, set(), set()
        for group, note, ident, pattern, required in rules:
            if required and not required.search(context):
                continue
            body = matches(teaser, pattern)
            if matches(title, pattern) or body:
                notes[group] = note
            if body and ident not in seen:
                seen.add(ident)
                pos = body[0].end()
                if not teaser[pos:].startswith("*"):
                    positions.add(pos)
        for pos in sorted(positions, reverse=True):
            teaser = teaser[:pos] + "*" + teaser[pos:]
        return teaser, tuple(notes.values())
    except Exception as error:
        print("SOCIAL_LEGAL_FAILED:", type(error).__name__, file=sys.stderr, flush=True)
        return teaser, ()
