"""The README's Supported machines table and the guide's per-machine Tabs lines
say what the app really offers (PAD-2121).

Both are made by scripts/support_docs.py from each platform's Capabilities run
through the web UI's own tab rules. These tests fail when the pages are out of
date (run `python scripts/support_docs.py --write`), and when a plugin gains a
Capabilities flag or the app a tab that the script does not place yet.
"""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import support_docs  # noqa: E402


class SupportDocsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = {f["name"]: f for f in support_docs.platform_facts()}

    def test_every_flag_and_tab_is_placed(self):
        self.assertEqual(support_docs.unplaced(), [])

    def test_the_pages_match_the_app(self):
        stale = [os.path.relpath(p, ROOT) for p, _ in support_docs.drift()]
        self.assertEqual(stale, [], "out of date: run python scripts/support_docs.py --write")

    def test_a_new_flag_fails_until_placed(self):
        with mock.patch.object(support_docs, "DETAIL_FLAGS",
                               support_docs.DETAIL_FLAGS - {"decode_dmd"}):
            self.assertEqual(len(support_docs.unplaced()), 1)
            self.assertIn("decode_dmd", support_docs.unplaced()[0])

    def test_a_new_tab_fails_until_placed(self):
        labels = dict(support_docs.TAB_LABELS)
        del labels["Plugins"]
        with mock.patch.object(support_docs, "TAB_LABELS", labels):
            self.assertIn("'Plugins'", " ".join(support_docs.unplaced()))

    def test_a_stale_row_is_caught(self):
        with open(support_docs.README, encoding="utf-8") as fh:
            text = fh.read()
        old = text.replace("| Stern Spike 3 | 9 |", "| Stern Spike 3 | 6 |")
        self.assertNotEqual(old, text)
        self.assertEqual(support_docs.fix_readme(old, list(self.facts.values())), text)

    def test_what_the_survey_found_missing(self):
        """The cross-manufacturer survey's list of what the old table left out."""
        want = {
            "Stern Spike 2": ["Modes", "Network"],
            "Stern Spike 3": ["Multi-boot", "Modes", "Mod Pack", "Default Settings"],
            "Jersey Jack Pinball": ["Modes", "Flash"],
            "Spooky Pinball": ["Modes"],
            "Pinball Brothers": ["Modes"],
            "Chicago Gaming Company": ["Flash", "Auto-transcribe"],
            "Dutch Pinball": ["Direct SSD"],
            "Stern Spike 1": ["Mod Pack", "Flash", "Default Settings"],
        }
        for name, items in want.items():
            for item in items:
                self.assertIn(item, self.facts[name]["readme"], name)
        self.assertIn("Replace Audio/Video/Images", self.facts["Jersey Jack Pinball"]["readme"])
        self.assertIn("Replace Audio/Video/Images/Text", self.facts["Pinball Brothers"]["readme"])
        # Spike 3 reads a card in place but Write builds an image, never onto the card
        self.assertIn("Direct SD (read only)", self.facts["Stern Spike 3"]["features"])
        self.assertIn("Direct SD", self.facts["Stern Spike 2"]["features"])

    def test_chip_sound_makers_have_both_extracts(self):
        for name in ("Data East (classic DMD)", "Sega (Whitestar DMD)", "Stern Whitestar"):
            self.assertEqual(self.facts[name]["readme"][:3], ["Extract", "PinMAME capture", "Write"], name)


if __name__ == "__main__":
    unittest.main()
