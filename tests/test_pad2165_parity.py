"""Parity rules (PAD-2165): the feature x platform matrix in docs/guide/parity.md
is made from the code, and every place the code keeps a feature to one maker,
era or CPU says why (a ticket that ports it, or a technical reason).

Fix a red here with `python scripts/parity.py --write` (the page) or by adding a
`# parity: ...` marker to the gate it names (see scripts/parity.py).
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import parity  # noqa: E402


class ParityMatrixTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = parity.matrix()
        cls.rows = {r["row"]: r["cells"] for r in cls.m["rows"]}

    def test_the_page_matches_the_code(self):
        self.assertIsNone(parity.drift(), "out of date: run python scripts/parity.py --write")

    def test_every_platform_is_a_column(self):
        import support_docs
        self.assertEqual(len(self.m["platforms"]), len(support_docs.PLATFORMS))
        self.assertEqual(set(parity.SHORT), {p[2] for p in support_docs.PLATFORMS})

    def test_spike2_has_every_feature_that_applies(self):
        missing = [r for r, cells in self.rows.items() if cells["Spike 2"] not in ("on", "n/a")]
        self.assertEqual(missing, [])

    def test_core_checks_are_read_from_the_code(self):
        self.assertEqual(self.rows["Wi-Fi options"]["Spike 2"], "on")
        self.assertNotEqual(self.rows["Wi-Fi options"]["Spike 3"], "on")
        self.assertEqual(self.rows["Remote access"]["JJP"], "on")
        self.assertEqual(self.rows["Bluetooth"]["Spike 3"], "on")
        with mock.patch("pinball_decryptor.core.ssh_card.offered", return_value=False):
            m = parity.matrix()
        # a row no platform has is left out of the page altogether
        cells = {r["row"]: r["cells"] for r in m["rows"]}.get("Remote access", {})
        self.assertNotIn("on", cells.values())

    def test_rom_machines_are_not_gaps_for_machine_features(self):
        self.assertEqual(self.rows["Network"]["WPC"], "n/a")
        self.assertEqual(self.rows["Remote access"]["SAM"], "n/a")
        self.assertEqual(self.rows["Replace Audio"]["WPC"], "")  # could apply: a gap

    def test_a_port_ticket_shows_in_its_cells(self):
        with mock.patch.dict(parity.PORTS, {"Remote buttons": [("PAD-1", ["Spooky"])]}):
            m = parity.matrix()
        self.assertEqual({r["row"]: r["cells"] for r in m["rows"]}["Remote buttons"]["Spooky"], "PAD-1")
        self.assertIn(("Remote buttons", "Spooky", "PAD-1"), parity.gaps(m))

    def test_a_shipped_port_turns_its_cells_on(self):
        """A PORTS entry never hides a cell the code already has."""
        with mock.patch.dict(parity.PORTS, {"Extract": [("PAD-1", ["Spike 2"])]}):
            m = parity.matrix()
        self.assertEqual({r["row"]: r["cells"] for r in m["rows"]}["Extract"]["Spike 2"], "on")

    def test_a_stale_page_is_caught(self):
        with open(parity.PAGE, encoding="utf-8") as fh:
            text = fh.read()
        stale = text.replace("| Extract | ✓", "| Extract | ", 1)
        self.assertNotEqual(stale, text)
        self.assertEqual(parity.fix_page(stale, self.m), text)

    def test_json_for_the_review(self):
        j = parity.as_json()
        self.assertEqual(j["unmarked"], [])
        self.assertTrue(j["gaps"])
        self.assertTrue(all(set(g) == {"row", "platform", "ticket"} for g in j["gaps"]))


class GateMarkerTest(unittest.TestCase):
    def test_every_gate_says_why(self):
        bad = ["%s:%d %s" % (f, n, line[:60]) for f, n, line, _m in parity.unmarked()]
        self.assertEqual(bad, [], "add a '# parity: PAD-n' or '# parity: <reason>' marker")

    def test_the_scan_finds_the_known_gates(self):
        found = parity.gates()
        self.assertGreater(len(found), 150)
        files = {f for f, *_ in found}
        for f in ("pinball_decryptor/core/wifi_card.py", "pinball_decryptor/core/ssh_card.py",
                  "pinball_decryptor/plugins/stern/spike3_music.py", "pinball_decryptor/webui/tabs/write.py"):
            self.assertIn(f, files)

    def _scan(self, source):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "m.py"), "w", encoding="utf-8") as fh:
                fh.write(source)
            return parity.gates(d)

    def test_marker_forms(self):
        src = (
            'if key == "stern":\n'                                   # 1 no marker
            '    pass\n'
            'if era == "spike2":   # parity: PAD-2141\n'             # 3 ticket
            '    pass\n'
            '# parity: Spike 3 cards are encrypted here\n'
            'x = 1\n'
            'if arch != "a64":\n'                                    # 7 marker 2 above
            '    pass\n'
            'if era in ("spike2", "spike3"):   # parity: fix\n'      # 9 too short
            '    pass\n'
            'FAMILY_LEFT_OUT = {}\n'                                 # 11 no marker
            '# "stern" == key in a comment is not a gate\n'
            '"""\nif key == "stern": in a docstring\n"""\n'
        )
        found = self._scan(src)
        self.assertEqual([n for _f, n, _l, _m in found], [1, 3, 7, 9, 11])
        self.assertEqual([n for _f, n, _l, _m in parity.unmarked(found)], [1, 9, 11])

    def test_a_marker_too_far_above_does_not_count(self):
        src = '# parity: a reason of words\na = 1\nb = 2\nc = 3\nif key == "stern":\n    pass\n'
        self.assertEqual(len(parity.unmarked(self._scan(src))), 1)


if __name__ == "__main__":
    unittest.main()
