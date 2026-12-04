import json
import unittest
from unittest.mock import patch
from urllib.error import URLError
import social_legal as legal


class SocialLegalTests(unittest.TestCase):
    def test_duplicate_markers_and_group_notes(self):
        rules = legal.fallback_rules()
        text, notes = legal.legal_teaser("Meta", "Meta* и Instagram. Meta снова.", rules)
        self.assertEqual(text, "Meta* и Instagram*. Meta снова.")
        self.assertEqual(len(notes), 1)
        self.assertEqual(legal.strip_notes(text + "\n\n* " + notes[0], rules), text)

    def test_title_only_and_no_hidden_mentions(self):
        text, notes = legal.legal_teaser("Meta", "Текст без названий.", legal.fallback_rules())
        self.assertEqual(text, "Текст без названий.")
        self.assertEqual(len(notes), 1)

    def test_false_positives_and_url(self):
        text = "Moore Threads, MetaX, Telegram, WhatsApp, Muse, https://example.org/Instagram."
        self.assertEqual(legal.legal_teaser("Новость", text, legal.fallback_rules()), (text, ()))

    def test_registry_failure_uses_snapshot(self):
        with patch.object(legal, "urlopen", side_effect=URLError("offline")):
            self.assertEqual(legal.load_rules(), legal.fallback_rules())

    def test_remote_registry_parses_same_schema(self):
        self.assertEqual(len(legal.compile_rules(json.loads(legal.FALLBACK.read_text()))),
                         len(legal.fallback_rules()))
