"""Opt-in Threads selection. No text generation, no editorial approval changes."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

POLICY = Path("threads_selection.json")
TZ = timezone(timedelta(hours=5))
SLOT_HOURS = (8, 11, 14, 17, 20)
MAX_AGE = timedelta(hours=48)


def parse_time(value):
    if not isinstance(value, str):
        raise ValueError("expected ISO timestamp")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamp must include timezone")
    return dt


def article_time(article):
    try:
        stamp = int(article.get("date") or 0)
        if stamp >= 100_000_000_000:
            stamp /= 1000
        if stamp <= 0:
            return None
        return datetime.fromtimestamp(stamp, timezone.utc)
    except (ValueError, TypeError, OSError, OverflowError):
        return None


def select_matches(matches, policy, now):
    """One named approved match per active slot, no catch-up or substitutions."""
    if not isinstance(policy, dict) or policy.get("schema_version") != 1:
        raise ValueError("unknown Threads selection policy")
    mode = policy.get("mode")
    if mode not in ("normal", "selective"):
        raise ValueError("invalid Threads mode")
    cutoff = policy.get("resume_after")
    if cutoff is not None:
        cutoff = parse_time(cutoff)
        matches = [(a, e) for a, e in matches
                   if article_time(a) is not None and article_time(a) > cutoff]
    if mode == "normal":
        return matches
    local = now.astimezone(TZ)
    plan = policy.get("plan")
    if not isinstance(plan, dict) or plan.get("date") != local.date().isoformat():
        return []
    slots = plan.get("slots")
    if not isinstance(slots, list) or len(slots) > len(SLOT_HOURS):
        raise ValueError("invalid Threads daily plan")
    ids, hours = set(), set()
    chosen = None
    for slot in slots:
        if not isinstance(slot, dict):
            raise ValueError("invalid Threads slot")
        hour, identifier = slot.get("hour"), slot.get("id")
        if type(hour) is not int or hour not in SLOT_HOURS or hour in hours:
            raise ValueError("invalid or duplicate Threads slot hour")
        if not isinstance(identifier, str) or not identifier or identifier in ids:
            raise ValueError("invalid or duplicate Threads selection ID")
        hours.add(hour)
        ids.add(identifier)
        if hour <= local.hour < hour + 3:
            chosen = identifier
    if chosen is None:
        return []
    eligible = []
    for article, entry in matches:
        published = article_time(article)
        if (entry.get("status") == "approved" and entry.get("id") == chosen
                and published is not None and timedelta(0) <= now - published <= MAX_AGE):
            eligible.append((article, entry))
    if len(eligible) > 1:
        raise ValueError("ambiguous Threads selection")
    return eligible


def apply_policy(matches, path=POLICY, now=None):
    # Missing or malformed config must not silently switch to the full stream.
    policy = json.loads(path.read_text(encoding="utf-8"))
    return select_matches(matches, policy, now or datetime.now(timezone.utc))
