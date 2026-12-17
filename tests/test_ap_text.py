"""PAD-2159: the Text tab on American Pinball games (plugins/ap/ap_text.py)."""
import os

from pinball_decryptor.core import text_manifest
from pinball_decryptor.core.checksums import generate_checksums
from pinball_decryptor.plugins.ap import ap_text

DEFS = (
    '# a comment with "text": "NOT ME"\n'
    '{"type": "Text", "id": "title", "text": "INSTRUCTIONS"}\n'
    '{"type": "Text", "id": "body", "text": " "}\n'
    '{"type": "Text", "id": "info", "text": "Mode Value Now XXX%"}\n'
)
CODE = (
    "class BbqMode(Mode):\n"
    "    display_name = 'PIG OUT'\n"
    "    sound_name = 'sfx_pig_out'\n"
    "    mode_instructions_text = \"SHOOT FLASHING PURPLE SHOTS!\"\n"
    "    def start(self):\n"
    "        AVObject(self.game, 'hud.title').set_text('FREE PLAY')\n"
    "        AVObject(self.game, 'hud.body').set_text(f'{self.n} LEFT')\n"
    "        self.log.info('Free play started')\n"
    "        self.game.av_controller.set_global('ATTRACT_PROMPT',\n"
    "            'PRESS START' if self.n else 'INSERT CREDITS')\n"
)


def _project(tmp_path):
    p = tmp_path / "proj"
    (p / "bbq" / "assets" / "defs").mkdir(parents=True)
    (p / "bbq" / "assets" / "defs" / "bbqMode.json").write_text(DEFS)
    (p / "bbq" / "bbqMode.py").write_text(CODE)
    (p / "procgame").mkdir()
    (p / "procgame" / "game.py").write_text("x.set_text('GAME OVER')\n")
    generate_checksums(str(p))
    return str(p)


def test_only_screen_text_is_offered(tmp_path):
    p = _project(tmp_path)
    assert ap_text.extract_text(p) == 7
    got = {(r["path"], r["original"]) for r in text_manifest.load(p)}
    assert got == {
        ("bbq/assets/defs/bbqMode.json", "INSTRUCTIONS"),
        ("bbq/assets/defs/bbqMode.json", "Mode Value Now XXX%"),
        ("bbq/bbqMode.py", "PIG OUT"),
        ("bbq/bbqMode.py", "SHOOT FLASHING PURPLE SHOTS!"),
        ("bbq/bbqMode.py", "FREE PLAY"),
        # an A/V global's value, never its name
        ("bbq/bbqMode.py", "PRESS START"),
        ("bbq/bbqMode.py", "INSERT CREDITS"),
    }
    assert all(r["grow"] for r in text_manifest.load(p))


def _set(p, want):
    rows = text_manifest.load(p)
    for r in rows:
        r["replacement"] = want.get(r["original"], "")
    text_manifest.save(p, rows)


def test_write_edits_then_takes_them_back(tmp_path):
    p = _project(tmp_path)
    ap_text.extract_text(p)
    code = os.path.join(p, "bbq", "bbqMode.py")
    defs = os.path.join(p, "bbq", "assets", "defs", "bbqMode.json")
    _set(p, {"FREE PLAY": "IT'S FREE\\nPLAY NOW", "PIG OUT": "PIGGING OUT",
             "INSTRUCTIONS": 'HOW "TO" PLAY'})
    assert ap_text.apply_text_edits(p) == 3
    src = open(code).read()
    assert "set_text('IT\\'S FREE\\nPLAY NOW')" in src
    assert "display_name = 'PIGGING OUT'" in src
    compile(src, code, "exec")
    assert '"text": "HOW \\"TO\\" PLAY"' in open(defs).read()
    # a scan after the Write still offers the shipped lines (kept originals)
    assert {r["original"] for r in ap_text.scan(p)} >= {
        "FREE PLAY", "PIG OUT", "INSTRUCTIONS"}
    assert "PIGGING OUT" not in {r["original"] for r in ap_text.scan(p)}
    _set(p, {})
    ap_text.apply_text_edits(p)
    assert open(code).read() == CODE
    assert open(defs).read() == DEFS


# ------------------------------------------------- Python 2.7 bytecode
def _s(kind, text):
    import struct
    raw = text.encode("utf-8")
    return kind + struct.pack("<i", len(raw)) + raw


def _pyc():
    """A Python 2.7 module: ``set_text('FREE PLAY')``, ``display_name =
    'PIG OUT'`` and ``key = 'ATTRACT KEY'`` (code, never shown)."""
    import struct
    ops = bytes([101, 0, 0,          # LOAD_NAME set_text
                 100, 0, 0,          # LOAD_CONST 'FREE PLAY'
                 131, 1, 0, 1,       # CALL_FUNCTION 1, POP_TOP
                 100, 1, 0, 90, 1, 0,    # 'PIG OUT' -> display_name
                 100, 2, 0, 90, 2, 0,    # 'ATTRACT KEY' -> key
                 100, 3, 0, 83])         # return None
    tup = lambda items: b"(" + struct.pack("<i", len(items)) + b"".join(items)
    code = (b"c" + struct.pack("<iiii", 0, 0, 2, 64)
            + b"s" + struct.pack("<i", len(ops)) + ops
            + tup([_s(b"s", "FREE PLAY"), _s(b"s", "PIG OUT"),
                   _s(b"s", "ATTRACT KEY"), b"N"])
            + tup([_s(b"t", "set_text"), _s(b"t", "display_name"),
                   _s(b"t", "key")])
            + tup([]) + tup([]) + tup([])
            + _s(b"s", "bbq.py") + b"R" + struct.pack("<i", 0)
            + struct.pack("<i", 1) + _s(b"s", ""))
    return b"\x03\xf3\x0d\x0a" + b"\0" * 4 + code


def test_python27_bytecode_text_is_offered_and_may_grow(tmp_path):
    p = tmp_path / "proj"
    (p / "game").mkdir(parents=True)
    pyc = p / "game" / "attract.pyc"
    pyc.write_bytes(_pyc())
    generate_checksums(str(p))
    assert ap_text.extract_text(str(p)) == 2
    rows = text_manifest.load(str(p))
    assert {r["original"] for r in rows} == {"FREE PLAY", "PIG OUT"}
    for r in rows:
        r["replacement"] = {"FREE PLAY": "PAD FREE PLAY FOR EVERYONE"}.get(
            r["original"], "")
    text_manifest.save(str(p), rows)
    assert ap_text.apply_text_edits(str(p)) == 1
    raw = pyc.read_bytes()
    assert _s(b"s", "PAD FREE PLAY FOR EVERYONE") in raw
    assert _s(b"s", "FREE PLAY") not in raw
    assert _s(b"s", "ATTRACT KEY") in raw
    # the edited file still reads as the same module, one constant longer
    from pinball_decryptor.core import py27_text
    assert [t for _a, _b, t in py27_text.spans(
        raw, ap_text._SHOW_CALLS, ap_text._VALUE_CALLS, ap_text._FIELD)] == [
            "PAD FREE PLAY FOR EVERYONE", "PIG OUT"]
    ap_text.extract_text(str(p))          # offers the shipped lines again
    assert "FREE PLAY" in {r["original"] for r in text_manifest.load(str(p))}
    for r in rows:
        r["replacement"] = ""
    text_manifest.save(str(p), rows)
    ap_text.apply_text_edits(str(p))
    assert pyc.read_bytes() == _pyc()
