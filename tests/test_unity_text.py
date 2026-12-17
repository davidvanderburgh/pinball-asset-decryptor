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


def test_patch_pads_in_place_and_refuses_longer_text():
    data = _dll()
    new, done, refused = il_strings.patch(
        data, {"EXTRA BALL!": "BONUS BALL", "JACKPOT ": "JACKPOT AND MORE"})
    assert len(new) == len(data)
    assert done == ["EXTRA BALL!"]
    assert [o for o, _ in refused] == ["JACKPOT "]
    assert set(il_strings.display_strings(new).values()) == {
        "BONUS BALL ", "JACKPOT ", "MULTIBALL\nSHOOT THE RAMPS"}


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
    want = {"EXTRA BALL!": "EXTRA BALL", "SHAGGY": "SHAGGY ROGERS"}
    for r in rows:
        r["replacement"] = want.get(r["original"], "")
    text_manifest.save(P, rows)
    assert unity_text.apply_text_edits(P, str(data)) >= 2
    seen = {r["original"] for r in unity_text.scan(P, str(data))}
    assert "SHAGGY ROGERS" in seen and "SHAGGY" not in seen
    for r in rows:
        r["replacement"] = ""
    text_manifest.save(P, rows)
    unity_text.apply_text_edits(P, str(data))
    seen = {r["original"] for r in unity_text.scan(P, str(data))}
    assert "SHAGGY" in seen and "EXTRA BALL!" in seen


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
