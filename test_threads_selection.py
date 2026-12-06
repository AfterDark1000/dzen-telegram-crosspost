import unittest
from datetime import datetime, timedelta, timezone
from threads_selection import select_matches

NOW = datetime(2026, 12, 7, 6, 15, tzinfo=timezone.utc)  # 11:15 local


def item(identifier, age=2, status="approved", millis=False):
    stamp = int((NOW - timedelta(hours=age)).timestamp())
    return ({"date": stamp * (1000 if millis else 1)}, {"id": identifier, "status": status})


def policy(mode="selective", date="2026-12-07", slots=None, cutoff=None):
    return {"schema_version": 1, "mode": mode, "resume_after": cutoff,
            "plan": {"date": date, "slots": [{"hour": 11, "id": "a"}] if slots is None else slots}}


class SelectionTests(unittest.TestCase):
    def test_legacy_normal(self):
        matches = [item("a"), item("b")]
        self.assertEqual(select_matches(matches, policy("normal"), NOW), matches)

    def test_only_selected(self):
        a, b = item("a", millis=True), item("b")
        self.assertEqual(select_matches([a,b], policy(), NOW), [a])

    def test_no_fallback(self):
        self.assertEqual(select_matches([item("b")], policy(), NOW), [])
        self.assertEqual(select_matches([item("a")], policy(date="2026-12-06"), NOW), [])

    def test_unapproved_old_future_and_invalid(self):
        for a in (item("a", status="queued"), item("a", age=49), item("a", age=-1),
                  ({"date": 0}, {"id":"a","status":"approved"})):
            self.assertEqual(select_matches([a], policy(), NOW), [])

    def test_slot_and_no_catchup(self):
        self.assertEqual(select_matches([item("a")], policy(), NOW + timedelta(hours=3)), [])

    def test_rollback_cutoff(self):
        a,b = item("a", age=2), item("b", age=4)
        cutoff = (NOW - timedelta(hours=3)).isoformat()
        self.assertEqual(select_matches([a,b], policy("normal", cutoff=cutoff), NOW), [a])

    def test_duplicate_slots(self):
        with self.assertRaises(ValueError):
            select_matches([item("a")], policy(slots=[{"hour":11,"id":"a"},{"hour":11,"id":"b"}]), NOW)

    def test_invalid_mode(self):
        with self.assertRaises(ValueError):
            select_matches([], policy("invalid"), NOW)


if __name__ == "__main__":
    unittest.main()
