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
