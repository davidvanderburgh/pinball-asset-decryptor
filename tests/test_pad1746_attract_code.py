"""PAD-1746: a flipper code in attract plays a set of the owner's clips (DoomWalrus666: behind-the-scenes videos on
Godzilla, as its own flipper code shows cat pictures, without holding Insider Connected back).

The record (the code, its set, loop), attract.cfg's lines and the runtime that reads them, the Insider rule a set alone
keeps (attract_holds), the Write log's words, and the Attract page's Flipper code card."""
import os
import pathlib
import re

from pinball_decryptor.plugins.stern import attract_items as AI

ROOT = pathlib.Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "pad_mode_runtime.c"


# ---- the record ------------------------------------------------------------------------------------------------
def test_the_code_keeps_only_left_and_right_presses():
    assert AI.clean_code("l, L r x R") == "LLRR"
    assert AI.clean_code("L" * 40) == "L" * AI.CODE_MAX
    assert AI.code_words("LRR") == "left, right, right"


def test_the_record_carries_the_code_and_its_set():
    rec = AI.clean({"items": [], "code": {"keys": "llrr", "loop": False, "items": [
        {"kind": "clip", "file": "making-of.mp4", "seconds": 5000, "entry": 30, "where": "before"},
        {"kind": "text", "text": "BEHIND THE SCENES", "seconds": 8},
        {"kind": "clip", "file": ""},                        # nothing to show: dropped
    ] + [{"kind": "photo", "file": "p%d.jpg" % k} for k in range(30)]}})
    assert rec.code == "LLRR" and rec.code_loop is False
    assert len(rec.code_items) == AI.CODE_ITEMS
    clip = rec.code_items[0]
    assert clip.seconds == AI.CODE_SECONDS and clip.entry == AI.CODE_ENTRY and clip.where == "after"
    assert AI.clean(rec.as_dict()).as_dict() == rec.as_dict()
    assert rec.round_empty() and rec.code_live() and not rec.empty()
    assert AI.asks(rec.as_dict())


def test_a_set_with_no_code_asks_nothing():
    rec = AI.clean({"code": {"keys": "LR", "items": [{"kind": "text", "text": "HI"}]}})
    assert not rec.code_live() and rec.empty()
    assert AI.clean({}).as_dict() == {"items": [], "champions": True}      # no code: the sidecar as before


# ---- attract.cfg and the runtime -------------------------------------------------------------------------------
def test_attract_cfg_says_the_code_its_buttons_and_its_set():
    text = AI.cfg_text([(8, "after", "PadAttract1", 4000)], champions=True,
                       code=(0, "LLRR", (60, 59, 34), [("PadAttract2", 600000), ("PadAttract3", 8000)], False),
                       only=True)
    lines = [l for l in text.splitlines() if not l.startswith("#")]
    assert lines == ["only", "item 8 after PadAttract1 4000", "code 0 LLRR", "code_keys 60 59 34", "code_loop off",
                     "code_item PadAttract2 600000", "code_item PadAttract3 8000"]
    no_action = AI.cfg_text([], code=(0, "LRL", (60, 59, None), [("PadAttract1", 5000)], True))
    assert "code_keys 60 59 0" in no_action and "code_loop" not in no_action


def test_the_runtime_reads_every_line_the_app_writes():
    src = RUNTIME.read_text(encoding="utf-8")
    for word in ("only", "code", "code_keys", "code_item", "code_loop"):
        assert 'str_eq(f[0], "%s")' % word in src, word
    assert int(re.search(r"#define ACODE_ITEM_MS +(\d+)", src).group(1)) == AI.CODE_SECONDS * 1000
    assert int(re.search(r"#define ACODE_MAX +(\d+)", src).group(1)) == AI.CODE_MAX
    # the code's edges come off both switch hooks, next to the attract flipper sounds
    assert src.count("if (acode.live) acode_edge(") == 2


def test_a_set_alone_on_a_card_of_no_modes_keeps_insider_connected_the_games():
    src = RUNTIME.read_text(encoding="utf-8")
    holds = re.search(r"static int attract_holds\(void\)\n\{(.*?)\n\}", src, re.S).group(1)
    assert "(a & 2) || ((a & 1) && !(a & 4))" in holds
    asks = re.search(r"static int attract_asks\(void\)\n\{(.*?)\n\}", src, re.S).group(1)
    # an item, the champions off, a screen taken off hold it back (PAD-782); a code alone does not
    assert re.search(r'"item ".*?"census on"\)\)\s*got \|= 3;', asks, re.S)
    assert re.search(r'"code "\)\).*?got \|= 1;', asks, re.S)
    assert 'str_starts(raw + i, "only")) got |= 4;' in asks
    assert "insider_per_game = 1;                     /* PAD-1746" in src
    # the co-op rows' gates follow the same rule
    assert src.count("!attract_holds()") >= 3


# ---- the Write log ---------------------------------------------------------------------------------------------
def test_the_write_log_says_the_set_keeps_nothing_off_insider(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import clip_variants as CV
    from pinball_decryptor.plugins.stern import engine
    from pinball_decryptor.plugins.stern import mode_write as MW
    proj = str(tmp_path)
    rec = AI.clean({"code": {"keys": "LLRR", "items": [{"kind": "text", "text": "HI"}]}})
    AI.save(proj, rec)
    monkeypatch.setattr(MW, "host_refusal", lambda: "")
    monkeypatch.setattr(CV, "project_title", lambda p, probe=False: object())
    monkeypatch.setattr(AI, "title_refusal", lambda prof: "")
    said = []
    engine._attract_for_build(proj, False, lambda m, lvl="info": said.append(m), ext4_available=lambda: (True, ""))
    assert len(said) == 1 and "left, left, right, right" in said[0] and AI.CODE_INSIDER_WORDS in said[0]
    assert AI.INSIDER_WORDS not in said[0]


# ---- the page --------------------------------------------------------------------------------------------------
def test_the_page_sets_the_code_and_its_set(tmp_path, monkeypatch):
    from tests.test_webui_attract import _open, _stub, _sidecar
    from tests.webui_harness import web_app
    _stub(monkeypatch)
    proj = str(tmp_path / "proj")
    os.makedirs(proj)
    clips = [str(tmp_path / ("bts%d.mp4" % k)) for k in (1, 2)]
    for f in clips:
        open(f, "wb").close()
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        st = w.state("attract")
        assert st["code"] == "" and st["code_set"] == [] and st["insider_kind"] == "warn"
        # the first clips give the set the default code
        w.answers.append(clips)
        assert w.call("attract.code_add", "clip") is True
        st = w.state("attract")
        assert st["code"] == AI.CODE_DEFAULT and [r["file"] for r in st["code_set"]] == ["bts1.mp4", "bts2.mp4"]
        # a code-only set: Insider Connected is the game's own
        assert st["insider"] == AI.CODE_INSIDER_WORDS and st["insider_kind"] == "info"
        # the presses: cleared down to two (too short: said), then built up again
        assert w.call("attract.code_keys", "LR") is True
        assert "at least %d" % AI.CODE_MIN in w.state("attract")["code_why"]
        assert w.call("attract.code_press", "R") is True and w.call("attract.code_press", "back") is True
        assert w.call("attract.code_press", "L") is True and w.state("attract")["code"] == "LRL"
        assert w.state("attract")["code_why"] == ""
        # a text card, moved first; seconds up to 20 minutes; looping off
        assert w.call("attract.code_add", "text") is True
        assert w.call("attract.code_move", 2, -1) is True and w.call("attract.code_move", 1, -1) is True
        assert w.call("attract.code_seconds", 1, "99999") is True
        assert w.call("attract.code_set_loop", False) is True
        assert w.call("attract.code_remove", 2) is True
        rec = AI.load(proj)
        assert [i.kind for i in rec.code_items] == ["text", "clip"]
        assert rec.code_items[1].seconds == AI.CODE_SECONDS and rec.code_loop is False and rec.code == "LRL"
        assert _sidecar(proj)[AI.STAGED_KEY]["code"]["keys"] == "LRL"
        # an item of the round's own: the PAD-782 gate again
        w.call("attract.add", "text", 0, 0, "after")
        assert w.state("attract")["insider"] == AI.INSIDER_WORDS
