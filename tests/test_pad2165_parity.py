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
        self.assertEqual(self.rows["Replace Audio"]["DE"], "on")        # PAD-2712

    def test_a_port_ticket_shows_in_its_cells(self):
        row, platform = next((r, p) for r, p, ticket in parity.gaps(self.m) if not ticket)     # any gap of today's
        with mock.patch.dict(parity.PORTS, {row: [("PAD-1", [platform])]}):
            m = parity.matrix()
        self.assertEqual({r["row"]: r["cells"] for r in m["rows"]}[row][platform], "PAD-1")
        self.assertIn((row, platform, "PAD-1"), parity.gaps(m))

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


_S23 = "Spike 3,Spike 2"
_TWELVE = "AP,BoF,CGC,DP,JJP,Pedretti,PB,Spooky,Spike 3,Spike 2,Spike 1,SAM"
_CHIPS = ",Capcom,DE,Sega,Whitestar"                    # PAD-2712: sounds written to new chips
_FORMS = "AP,BoF,CGC,DP,JJP,Pedretti,PB,Spooky,Spike 3,Spike 2,Spike 1"

#: PAD-2355: which platforms have each feature, checked against the app by hand
EXPECTED = {
    "Music modes": "JJP,PB,Spooky,BoF,AP,DP," + _S23,
    "Start Menu": "Spike 2,Spike 3,JJP,Spooky,PB,BoF,AP,DP",
    "Themes": "AP,BoF,DP,JJP,PB,Spooky," + _S23,                   # PAD-2497
    "Voice studio": _TWELVE + ",P2K,WPC" + _CHIPS,
    "Split a song": _TWELVE + ",P2K,WPC" + _CHIPS,
    "Use part of a song": _TWELVE + ",P2K,WPC" + _CHIPS,
    "Longer replacement sounds": _TWELVE.replace(",SAM", "") + ",DE,Sega,Whitestar",
    "Before and after wipe": _TWELVE + ",WPC",
    "Animated pictures": "AP,BoF,Spooky," + _S23,
    "Video quality report": "AP,BoF,DP,JJP,Pedretti,PB,Spooky," + _S23,
    "Video source search": "AP,BoF,DP,JJP,Pedretti,PB,Spooky," + _S23,
    "Partition Explorer": "BoF,CGC,DP,JJP,PB,Spooky," + _S23 + ",Spike 1",
    "Random clips": "JJP,PB,Spooky,BoF,DP," + _S23,
    "Theme video look and music": "AP,BoF,DP,JJP,PB,Spooky," + _S23,
    "Godot projects": "BoF,Spooky,Spike 3",
    "Full frame clips": _S23,
    "Best size for every clip": "Spike 2",
    "Build for a bigger SD card": _S23,
    "Editions": _S23,
    "Fan out": "AP,BoF,Spooky," + _S23,
    "Build queue": _TWELVE + ",P2K,WPC" + _CHIPS,
    "Write list shows settings, clips and modes": _FORMS,
    "Copy an update to a USB stick": "SAM,AP,BoF,DP,JJP,Pedretti,PB,Spooky",
    "Keep the unpacked game between builds": "JJP,BoF",       # PAD-2409
    "Keep decoded sounds for the next extract": "Spike 2,SAM",       # PAD-2390
    "Project on the card": _S23 + ",Spike 1,AP,BoF,CGC,DP,JJP,Pedretti,PB,Spooky",
    "Modes in a mod pack": "AP,BoF,CGC,DP,JJP,Pedretti,PB,Spooky,Spike 1," + _S23,       # PAD-2363
    "Transfer to a new version": "AP,BoF,CGC,DP,JJP,Pedretti,PB,Spooky,SAM,Spike 1," + _S23,       # PAD-2364
    "Fast multi-boot build and update": "AP,BoF,CGC,DP,JJP,PB,Spooky,Spike 1," + _S23,       # PAD-2408, PAD-2454, PAD-2524
    "My machines": "AP,BoF,CGC,DP,JJP,Pedretti,PB,Spooky,Spike 1," + _S23,
    "Get the maker's newer code": "AP,BoF,CGC,DP,JJP,PB,Spooky,Spike 1," + _S23,       # PAD-2446, PAD-2449
    "Captions": "AP,BoF,DP,JJP,PB,Spooky,Spike 1," + _S23,       # PAD-2489
    "Co-op play": _FORMS,
    "Handicap": _FORMS,
    "Remote buttons": "AP,BoF,CGC,DP,JJP,PB,Spooky," + _S23,       # PAD-2373
    "Competition": "AP,BoF,DP,JJP,PB,Spooky," + _S23,
    "Saved progress": "AP,BoF,DP,JJP,PB,Spooky," + _S23,
    "Change the game's own modes": "AP,BoF,DP,JJP,PB,Spooky," + _S23,
    "Emulate on a Mac": "Spooky,AP,BoF,CGC,DP,PB,SAM,Sega,DE,Whitestar,Spike 1,Pedretti,P2K," + _S23,
    "Emulator save states": _S23 + ",Spike 1,CGC,AP,Pedretti,BoF,PB,Spooky,DP",
    "Replay a machine's game": "AP,BoF,DP,JJP,PB,Spooky," + _S23,
    "Replay speed and jump": "AP,BoF,DP,JJP,PB,Spooky," + _S23,
    "Video of a recorded game": "AP,BoF,DP,JJP,PB,Spooky," + _S23,
}

#: tickets of the 2026-12 parity survey still open: each is on a cell (PORTS) or under the table (PARTLY).
#: A ticket that ships comes off this list and out of PORTS.
SURVEY = set()


class SurveyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = parity.matrix()
        cls.cells = {r["row"]: r["cells"] for r in cls.m["rows"]}

    def test_the_features_are_on_where_the_app_has_them(self):
        for row, want in EXPECTED.items():
            on = {p for p, c in self.cells[row].items() if c == "on"}
            self.assertEqual(on, set(want.split(",")), row)

    def test_every_survey_ticket_is_named(self):
        named = {t for entries in parity.PORTS.values() for t, _p in entries} | {t for _r, _p, t, _w in parity.PARTLY}
        self.assertEqual(sorted(SURVEY - {int(t[4:]) for t in named}), [])

    def test_lists_name_real_rows_and_platforms(self):
        plats = set(parity.SHORT.values())
        used = [(row, ps) for row, entries in parity.PORTS.items() for _t, ps in entries]
        used += [(row, ps) for row, ps, _w in parity.CANT + parity.NATIVE]
        used += [(row, ps) for row, ps, _t, _w in parity.PARTLY] + list(parity.NOT_YET)
        for row, ps in used:
            self.assertIn(row, self.cells)
            self.assertEqual(set(ps) - plats, set(), row)

    def test_every_port_shows_and_every_partly_cell_is_ticked(self):
        """A ticket on a cell that is already on, or can't apply, is a stale entry."""
        for row, entries in parity.PORTS.items():
            for ticket, ps in entries:
                for p in ps:
                    self.assertEqual(self.cells[row][p], ticket, (row, p))
        for row, ps, _t, _w in parity.PARTLY:
            for p in ps:
                self.assertEqual(self.cells[row][p], "on", (row, p))

    def test_no_ticket_here_has_shipped(self):
        """PAD-2517: PAD-2390, 2408 and 2409 shipped and the page went on naming them for days."""
        done = parity.shipped()
        if done is None:
            self.skipTest("no git history to read")
        self.assertEqual(parity.stale(done), [], "shipped: update its row, and take it out of PORTS or PARTLY")

    def test_a_shipped_ticket_left_behind_is_found(self):
        def git(*args):
            return {"rev-parse --is-shallow-repository": "false\n",
                    "rev-parse --abbrev-ref HEAD": "ticket/PAD-3\n"}.get(
                        " ".join(args), "PAD-1: merge ticket branch\nPAD-2: merge ticket branch, again\n")
        with mock.patch.object(parity, "_git", git), \
                mock.patch.dict(parity.PORTS, {"Remote buttons": [("PAD-1", ["Spooky"]), ("PAD-9", ["JJP"])]}), \
                mock.patch.object(parity, "PARTLY", [("Modes", ["DP"], "PAD-3", "x")]):
            self.assertEqual(parity.shipped(), {"PAD-1", "PAD-2", "PAD-3"})
            self.assertEqual(parity.stale(), [("Remote buttons", "PAD-1"), ("Modes", "PAD-3")])
        for shallow in ("true\n", ""):
            with mock.patch.object(parity, "_git", lambda *a, _s=shallow: _s):
                self.assertIsNone(parity.shipped())
                self.assertEqual(parity.stale(), [])

    def test_fan_out_is_wherever_scenes_is(self):
        self.assertEqual({p for p, c in self.cells["Fan out"].items() if c == "on"},
                         {p for p, c in self.cells["Scenes"].items() if c == "on"})

    def test_what_comes_with_replace_video_says_why_where_it_is_not(self):
        """A feature on exactly the makers with Replace Video can't go on the rest (PAD-2807)."""
        def on(row):
            return {p for p, c in self.cells[row].items() if c == "on"}
        rows = [r for r in self.cells if on(r) == on("Replace Video")]
        self.assertIn("Record a clip", rows)
        self.assertEqual([(r, p) for r in rows for p, c in self.cells[r].items() if c not in ("on", "n/a")], [])

    def test_american_and_dutch_pinball_play_video_modes(self):
        """PAD-2517: the page once said they had none, by a stand-in only the rules makers need."""
        from pinball_decryptor.plugins import proc_modes
        from pinball_decryptor.plugins.spooky import video_modes as SV
        from pinball_decryptor.webui import modes_proc
        for key, label in (("ap", "houdini-"), ("dp", "big_lebowski-")):
            self.assertNotIn("SV = _NoVideo", modes_proc._rewrite(modes_proc._source(), key))
            for t in proc_modes.maker(key).titles():
                if t["label"].startswith(label):
                    self.assertEqual(SV.can_play(t["label"]), (True, ""), t["label"])
        self.assertIn("SV = _NoVideo", modes_proc._rewrite(modes_proc._source(), "s1m"))

    def test_one_row_per_feature(self):
        names = [r["row"].lower() for r in self.m["rows"]]
        self.assertEqual(len(names), len(set(names)))

    def test_a_page_that_does_nothing_yet_gets_no_tick(self):
        for row, ps in parity.NOT_YET:
            for p in ps:
                self.assertNotEqual(self.cells[row][p], "on", (row, p))

    def test_start_menu_works_on_spike_3(self):
        self.assertEqual(self.cells["Start Menu"]["Spike 3"], "on")         # PAD-2371

    def test_the_page_says_what_is_still_missing(self):
        with open(parity.PAGE, encoding="utf-8") as fh:
            text = fh.read()
        for _row, _ps, ticket, what in parity.PARTLY:
            self.assertIn(what, text)
            self.assertIn(ticket, text)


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
