"""PAD-2159: the Text tab on Spooky's Unity titles (spooky/unity_text.py)
and the .NET code reader behind its code lines (spooky/il_strings.py).

The fixture DLL is built from ``fixtures/il_shown/Shown.cs`` (our own code,
compiled with csc /target:library /optimize+)."""
import os
import struct

import pytest

from pinball_decryptor.plugins.spooky import il_strings, unity_text

HERE = os.path.dirname(os.path.abspath(__file__))
DLL = os.path.join(HERE, "fixtures", "il_shown", "shown.dll")
SCOOBY = os.environ.get("PAD_SCOOBY_DATA",
                        "C:/tmp/PAD-2159/spooky/scooby/main_Data")


def _dll():
    with open(DLL, "rb") as f:
        return f.read()


def test_only_lines_shown_on_screen_are_offered():
    shown = set(il_strings.display_strings(_dll()).values())
    assert shown == {"EXTRA BALL!", "JACKPOT ", "MULTIBALL\nSHOOT THE RAMPS"}


def test_patch_pads_a_shorter_line_in_place():
    data = _dll()
    new, done, refused = il_strings.patch(data, {"EXTRA BALL!": "BONUS BALL"})
    assert len(new) == len(data)
    assert done == ["EXTRA BALL!"] and refused == []
    assert set(il_strings.display_strings(new).values()) == {
        "BONUS BALL ", "JACKPOT ", "MULTIBALL\nSHOOT THE RAMPS"}


def test_a_longer_line_moves_the_metadata_and_grows():
    """PAD-2213: French runs longer than English.  A shorter and a longer
    edit land together; the file still reads, and grows only at its end."""
    data = _dll()
    long_line = "MULTIBALL !\nTIREZ SUR LES RAMPES " + "x" * 40  # 2-byte length
    new, done, refused = il_strings.patch(data, {
        "EXTRA BALL!": "BONUS BALL",
        "JACKPOT ": "LE JACKPOT D'OR",
        "MULTIBALL\nSHOOT THE RAMPS": long_line})
    assert refused == []
    assert sorted(done) == sorted(["EXTRA BALL!", "JACKPOT ",
                                   "MULTIBALL\nSHOOT THE RAMPS"])
    assert len(new) > len(data)
    assert set(il_strings.display_strings(new).values()) == {
        "BONUS BALL ", "LE JACKPOT D'OR", long_line}
    # the method bodies stay where they were: only the file's end grew
    old = [o for o, _c in il_strings.Assembly(data).method_body_spans()]
    assert [o for o, _c in il_strings.Assembly(new).method_body_spans()] == old
    # patching the grown file again still works
    again, done2, refused2 = il_strings.patch(new, {long_line: long_line + "!"})
    assert refused2 == [] and done2 == [long_line]
    assert long_line + "!" in il_strings.display_strings(again).values()


def test_a_line_past_the_limit_is_refused():
    data = _dll()
    new, done, refused = il_strings.patch(
        data, {"JACKPOT ": "J" * (il_strings.LINE_MAX + 1)})
    assert new == data and done == []
    assert [o for o, _ in refused] == ["JACKPOT "]


def test_a_signed_file_keeps_its_old_line():
    data = bytearray(_dll())
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    magic = struct.unpack_from("<H", data, pe + 24)[0]
    ddir = pe + 24 + (96 if magic == 0x10B else 112)
    struct.pack_into("<II", data, ddir + 4 * 8, len(data), 8)
    new, done, refused = il_strings.patch(bytes(data), {"JACKPOT ": "JACKPOT!!"})
    assert done == [] and "signed" in refused[0][1]


def test_code_rows_grow_on_the_text_tab():
    from pinball_decryptor.webui import text_rules
    row = {"path": "main_Data/Managed/Assembly-CSharp.dll",
           "original": "Spooky Space Kook", "budget": unity_text.BUDGET,
           "grow": True}
    assert text_rules.row_grows(row)
    assert text_rules.row_budget(row) >= 256
    assert text_rules.row_len(row, "Le fantome de l'espace") <= \
        text_rules.row_budget(row)


def test_new_lines_round_trip_through_the_manifest_form():
    assert unity_text.shown_form("A\nB\r\nC") == "A\\nB\\nC"
    assert unity_text.game_form("A\\nB\\nC") == "A\nB\nC"


def _component(name, text, extra=0):
    raw = b"\0" * 28 + struct.pack("<I", len(name)) + name
    raw += b"\0" * ((4 - len(raw) % 4) % 4)
    raw += b"\0" * unity_text._AFTER_GRAPHIC + struct.pack("<I", 0)
    raw += b"\0" * extra
    body = text.encode("utf-8")
    raw += struct.pack("<I", len(body)) + body
    raw += b"\0" * ((4 - len(raw) % 4) % 4) + b"TAIL"
    return raw


@pytest.mark.parametrize("cls", sorted(unity_text.TEXT_CLASSES))
def test_component_words_are_found_past_the_graphic_fields(cls):
    extra = unity_text.TEXT_CLASSES[cls]
    raw = _component(b"Score", "GAME OVER", extra)
    start, end, text = unity_text._text_at(raw, extra)
    assert text == "GAME OVER"
    assert raw[end:] == b"TAIL"
    assert struct.unpack_from("<I", raw, start)[0] == 9


def test_a_cull_state_callback_leaves_the_box_alone():
    raw = bytearray(_component(b"Score", "GAME OVER"))
    p = 32 + 8 + unity_text._AFTER_GRAPHIC
    raw[p:p + 4] = struct.pack("<I", 1)
    assert unity_text._text_at(bytes(raw), 0) is None


def test_placeholders_and_identifiers_are_not_offered():
    assert not unity_text._offered("New Text")
    assert not unity_text._offered("sfx_jackpot")
    assert unity_text._offered("WARDEN NOT DETECTED")


@pytest.mark.skipif(not os.path.isdir(SCOOBY),
                    reason="needs a Scooby-Doo extract (PAD_SCOOBY_DATA)")
def test_real_unity_title_write_and_revert(tmp_path):
    import shutil
    pytest.importorskip("UnityPy")
    from pinball_decryptor.core import text_manifest
    data = tmp_path / "main_Data"
    (data / "Managed").mkdir(parents=True)
    for n in os.listdir(SCOOBY):
        src = os.path.join(SCOOBY, n)
        if os.path.isfile(src) and not n.endswith((".resS", ".resource")):
            shutil.copy2(src, data / n)
    shutil.copy2(os.path.join(SCOOBY, "Managed", "Assembly-CSharp.dll"),
                 data / "Managed")
    P = str(tmp_path)
    assert unity_text.extract_text(P) > 100
    rows = text_manifest.load(P)
    want = {"EXTRA BALL!": "EXTRA BALL", "SHAGGY": "SHAGGY ROGERS",
            "Spooky Space Kook": "Le fantôme de l'espace"}
    code = [r for r in rows if r["path"].endswith(".dll")]
    assert code and all(r.get("grow") and not r.get("fixed") for r in code)
    # a list from before PAD-2213 marked code lines fixed: opening the tab
    # reads them again, keeping what was typed
    for r in code:
        r.pop("grow", None)
        r["fixed"], r["budget"] = True, len(r["original"])
    code[0]["replacement"] = "TYPED"
    text_manifest.save(P, rows)
    assert unity_text._code_rows_fixed(P)
    assert unity_text.ensure_manifest(P)
    again = text_manifest.load(P)
    assert not unity_text._code_rows_fixed(P)
    assert [r["replacement"] for r in again
            if r["original"] == code[0]["original"]
            and r["path"] == code[0]["path"]] == ["TYPED"]
    code[0]["replacement"] = ""
    for r in rows:
        r["replacement"] = want.get(r["original"], "")
    text_manifest.save(P, rows)
    assert unity_text.apply_text_edits(P, str(data)) >= 2
    seen = {r["original"] for r in unity_text.scan(P, str(data))}
    assert "SHAGGY ROGERS" in seen and "SHAGGY" not in seen
    # code rows keep their original (read from the kept copy); the live
    # assembly carries the longer French line
    live = (data / "Managed" / "Assembly-CSharp.dll").read_bytes()
    assert "Le fantôme de l'espace" in il_strings.display_strings(live).values()
    for r in rows:
        r["replacement"] = ""
    text_manifest.save(P, rows)
    unity_text.apply_text_edits(P, str(data))
    seen = {r["original"] for r in unity_text.scan(P, str(data))}
    assert "SHAGGY" in seen and "EXTRA BALL!" in seen
    live = (data / "Managed" / "Assembly-CSharp.dll").read_bytes()
    assert "Spooky Space Kook" in il_strings.display_strings(live).values()


def test_the_text_tabs_folder_stays_out_of_a_build(tmp_path):
    from pinball_decryptor.core.checksums import (CHECKSUMS_FILE,
                                                  pad_entries_at_root)
    (tmp_path / "text").mkdir()
    (tmp_path / "text" / "strings.tsv").write_text("x")
    (tmp_path / "game").mkdir()
    (tmp_path / CHECKSUMS_FILE).write_text("%s  game/a\n" % ("0" * 32))
    skip = pad_entries_at_root(str(tmp_path))
    assert "text" in skip and "game" not in skip
    (tmp_path / CHECKSUMS_FILE).write_text(
        "%s  game/a\n%s  text/a\n" % ("0" * 32, "1" * 32))
    assert "text" in pad_entries_at_root(str(tmp_path))  # only the manifest
    (tmp_path / "text" / "a").write_text("the game's")
    assert "text" not in pad_entries_at_root(str(tmp_path))


def test_code_rows_get_a_note_of_their_own():
    """PAD-2213: a Unity code line's note says what Write does to the game
    file, not the Stern game program's image-build wording."""
    from pinball_decryptor.webui import text_rules as R
    dll = {"path": "main_Data/Managed/Assembly-CSharp.dll",
           "original": "Spooky Space Kook", "budget": 256, "grow": True}
    note = R.program_note(dll)
    assert "up to 256 characters" in note
    assert "image build" not in note and "Direct-SD" not in note
    assert "Write makes room" in R.budget_readout(
        dll, "Le fantôme de l'espace")[0]
    stern = {"path": "/godzilla_le/game", "original": "GIGAN",
             "budget": 96, "grow": True}
    assert "image build" in R.program_note(stern)
    assert "new area of the game program" in R.budget_readout(
        stern, "GIGAN VS MOTHRA")[0]
    own = dict(stern, path="/godzilla_le/game#mode.x")
    assert R.row_in_stern_program(own)
