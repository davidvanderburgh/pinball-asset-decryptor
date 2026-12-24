"""A rebuilt multi-boot card keeps the menu sounds the card had (PAD-2397).

A load copies the card's own finished sounds aside; a build carries over every
one whose field the owner left alone, instead of making it again from the file
the card remembers - which may be gone, may be louder than what the owner
levelled for the card, or may be a record (``roar.wav@1.30``) no tool reads.
"""
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import wave

import pytest

from pinball_decryptor.webui import multiboot_core as mt
from tests.test_webui_multiboot import _no_tools, _panel    # noqa: F401 (autouse)
from tests.webui_harness import web_app

RIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "tools", "spike2_emu")


@pytest.fixture
def sm():
    if RIG not in sys.path:
        sys.path.insert(0, RIG)
    import selectmedia
    return selectmedia


def _tone(path, peak, seconds=0.2, step=40):
    """A WAV the menu can play as it is, unlike any other peak / step's."""
    n = int(44100 * seconds)
    data = b"".join(struct.pack("<h", peak if (i // step) % 2 else -peak) for i in range(n))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(data)
    return str(path)


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha1(f.read()).hexdigest()


def _native(arg):
    """A command-line value as this machine's own Python can open it."""
    return re.sub(r"/mnt/([a-z])/", lambda m: m.group(1).upper() + ":/", arg) \
        if os.name == "nt" else arg


def _image(d, name):
    p = d / name
    p.write_bytes(bytes(16))
    return str(p)


CARD_SOUNDS = {"move.wav": 3000, "confirm.wav": 4000, "music0.wav": 5000,
               "music1.wav": 6000, "confirm1.wav": 7000}


def _card(tmp_path):
    """A loaded card: three sounds made from a file on this machine and
    quietened since, one from a file that is gone, one whose record nothing
    can read."""
    src = tmp_path / "src"
    src.mkdir()
    beds = [_tone(src / ("bed%d.wav" % i), 20000 + i) for i in (0, 1)]
    click, roar = _tone(src / "click.wav", 21000), _tone(src / "roar.wav", 22000)
    for p in beds + [click, roar]:
        os.utime(p, (1000000000, 1000000000))
    a = _image(tmp_path, "godzilla_pro-1_20_0.8G.sdcard.raw")
    b = _image(tmp_path, "tmnt_le-1_59_0.8G.sdcard.raw")
    d = tmp_path / "multi"
    d.mkdir()
    card = str(d / "card.multi.raw")
    with open(card, "wb") as f:
        f.write(bytes(16))
    media = mt.loaded_media_dir(card)
    os.makedirs(media, exist_ok=True)
    for name, peak in CARD_SOUNDS.items():
        _tone(os.path.join(media, name), peak)
    gone = str(src / "gone.wav")
    report = {
        "card": card, "layout": "parts", "size": 16,
        "images": [
            {"index": 0, "device": "/dev/mmcblk0p3", "title": "Godzilla", "subtitle": "",
             "art": None, "anim": None, "music": "music0.wav", "confirm": None,
             "art_source": "none", "anim_source": "none", "music_source": mt.wsl(beds[0]),
             "confirm_source": None, "source": mt.wsl(a), "source_exists": True,
             "title_dir": "godzilla_pro", "bypass": "bypassed"},
            {"index": 1, "device": "/dev/mmcblk0p7", "title": "Turtles", "subtitle": "",
             "art": None, "anim": None, "music": "music1.wav", "confirm": "confirm1.wav",
             "art_source": "none", "anim_source": "none", "music_source": mt.wsl(gone),
             "confirm_source": mt.wsl(roar) + "@1.30", "source": mt.wsl(b), "source_exists": True,
             "title_dir": "tmnt_le", "bypass": "bypassed"}],
        "timeout": 20, "default": 0, "volume": 50,
        "sound_move": "move.wav", "sound_move_source": mt.wsl(click),
        "sound_confirm": "confirm.wav", "sound_confirm_source": "auto",
        "media": [{"name": n, "bytes": 1} for n in CARD_SOUNDS],
        "has_media_json": True, "has_build_json": True, "warnings": []}
    return report, card, media, {"a": a, "b": b, "bed0": beds[0], "click": click, "roar": roar}


def _kept(form, **kw):
    return {slot: os.path.basename(p).split("-", 1)[1] for slot, p in mt.kept_sounds(form, **kw)}


ALL = {"move": "move.wav", "confirm": "confirm.wav", "music:0": "music0.wav",
       "music:1": "music1.wav", "confirm:1": "confirm1.wav"}


def _prepare(sm, form, media, **kw):
    """The media step a fresh build runs, for real."""
    args = mt.prepare_args(form, media, **kw)
    return sm.main([_native(a) for a in args[args.index("prepare"):]])


# ------------------------------------------------------------ the whole way
def test_a_rebuilt_card_has_the_sounds_the_card_had(tmp_path, sm, capsys):
    report, card, media, src = _card(tmp_path)
    before = {n: _sha(os.path.join(media, n)) for n in CARD_SOUNDS}
    new = _image(tmp_path, "godzilla_pro-1_30_0.8G.sdcard.raw")
    with web_app(tmp_path / "app", mfr="stern") as w:
        panel = _panel(w)
        w.run(panel.load_inspect, report, card, media)
        assert _kept(w.run(panel.form)) == ALL
        assert w.run(panel._unsaved_changes) == 0
        w.run(panel.replace_image, new, 0)
        w.run(panel._out_var.set, str(tmp_path / "multi" / "fresh.multi.raw"))
        form = w.run(panel.form)
    # 'auto' is the game's own sound, and 1.30 is the same game
    assert _kept(form) == ALL
    assert not [e for e in mt.validate_form(form) if "sound" in e or "music" in e]
    assert mt.rebuild_blockers(form) == []
    # the preview renders into the very directory first; twice is the same
    assert _prepare(sm, form, media, visual_only=True) == 0, capsys.readouterr().out
    out = str(tmp_path / "set")
    for target in (media, out, out):
        assert _prepare(sm, form, target) == 0, capsys.readouterr().out
        assert {n: _sha(os.path.join(target, n)) for n in CARD_SOUNDS} == before
    with open(os.path.join(out, "media.json")) as f:
        m = json.load(f)
    # the records are carried over with the sounds, for the next load
    assert m["images"][1]["confirm_source"].endswith("roar.wav@1.30")
    assert m["images"][1]["music_source"].endswith("gone.wav")
    # without the card's own, the same form cannot be built at all
    for r in form.images:
        r.kept_music = r.kept_confirm = ""
    form.kept_menu = {}
    assert _prepare(sm, form, out) == 2
    assert "refused" in capsys.readouterr().out


def test_a_sound_the_owner_changed_is_made_again(tmp_path, sm, capsys):
    report, card, media, src = _card(tmp_path)
    other = _tone(tmp_path / "other.wav", 9000)
    with web_app(tmp_path / "app", mfr="stern") as w:
        panel = _panel(w)
        w.run(panel.load_inspect, report, card, media)
        panel._rows[0].music = other
        w.run(panel._confirm_var.set, "synth")
        form = w.run(panel.form)
        left = {k: v for k, v in ALL.items() if k not in ("music:0", "confirm")}
        assert _kept(form) == left
        assert _kept(form, visual_only=True) == {"music:1": "music1.wav"}
        out = str(tmp_path / "set")
        assert _prepare(sm, form, out) == 0, capsys.readouterr().out
        assert _sha(os.path.join(out, "music0.wav")) != _sha(os.path.join(media, "music0.wav"))
        # ...and put back, it is the card's own again
        panel._rows[0].music = src["bed0"]
        assert "music:0" in _kept(w.run(panel.form))


def test_a_bad_record_the_card_does_not_hold_says_what_to_do(tmp_path, sm, capsys):
    a = _image(tmp_path, "a.raw")
    roar = _tone(tmp_path / "roar.wav", 9000)
    rc = sm.main(["prepare", "--primary", a, "--out", str(tmp_path / "o"), "--art", "none",
                  "--sound-move", "none", "--sound-confirm", roar + "@1.30"])
    assert rc == 2 and "always plays from its start" in capsys.readouterr().out


# ------------------------------------------------------------ what is kept
def test_auto_follows_the_game(tmp_path):
    report, card, media, src = _card(tmp_path)
    form, _ = mt.form_from_inspect(report, card, media)
    mt.snapshot_sounds(form, media)
    form.images[0].path = _image(tmp_path, "jaws_pro-1_10_0.8G.sdcard.raw")
    assert "confirm" not in _kept(form), "another game's own sound"
    assert "music:0" in _kept(form), "a named file is the same file on any game"
    # moved elsewhere, it is still the same game
    form.images[0].path = str(tmp_path / "x" / "godzilla_pro-1_20_0.8G.sdcard.raw")
    assert "confirm" in _kept(form)


@pytest.mark.parametrize("a,b,same", [
    ("godzilla_pro-1_20_0.8G.raw", "godzilla_le-1_30_0.8G.raw", True),
    ("Godzilla Premium 1.16 Heisei V1.6.raw", "godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw", True),
    ("heisei v2.4.raw", "heisei v3.0.raw", True),
    ("star_wars_pro-1_1_0.raw", "star_trek_pro-1_1_0.raw", False),
    ("godzilla_pro-1_20_0.raw", "", False), ("", "1.2.raw", False)])
def test_same_game_by_name(a, b, same):
    assert mt._same_game(a, b) is same and mt._same_game(b, a) is same


def test_an_unrecorded_sound_is_the_cards_whatever_the_images_are(tmp_path):
    report, card, media, src = _card(tmp_path)
    report["sound_move_source"] = None
    report["images"][0]["music_source"] = None
    form, warnings = mt.form_from_inspect(report, card, media)
    mt.snapshot_sounds(form, media)
    assert form.sound_move == "auto" and form.images[0].music_on_card
    form.images[0].path = _image(tmp_path, "jaws_pro-1_10_0.8G.sdcard.raw")
    kept = _kept(form)
    assert kept["move"] == "move.wav" and kept["music:0"] == "music0.wav"
    # neither has a maker to record, and nothing blocks the build
    args = mt.prepare_args(form, media)
    assert args[args.index("--sound-move") + 1] == "none" and "0=none" in args
    assert mt.rebuild_blockers(form) == []
    assert any("kept until you pick another" in x for x in warnings)
    assert any("The card's own music1.wav is kept" in x for x in warnings)
    # with the copy gone the build is stopped as it always was
    form.images[0].kept_music = ""
    assert mt.rebuild_blockers(form)


def test_an_edited_or_re_picked_source_is_made_again(tmp_path):
    report, card, media, src = _card(tmp_path)
    with web_app(tmp_path / "app", mfr="stern") as w:
        panel = _panel(w)
        w.run(panel.load_inspect, report, card, media)
        # Browse on the very same file, for a row and for the menu
        w.call("multiboot.edit", 0)
        w.answers.append(panel._ed_music.get())
        w.call("multiboot.sound_browse", "ed_music")
        w.drain()
        assert "music:0" not in _kept(w.run(panel.form))
        assert w.run(panel._unsaved_changes) == 1
        w.call("multiboot.edit_cancel")
        assert _kept(w.run(panel.form)) == ALL
        w.call("multiboot.menu_settings")
        w.answers.append(panel._move_var.get())
        w.call("multiboot.sound_browse", "move")
        w.drain()
        assert "move" not in _kept(w.run(panel.form))
        assert "the move sound" in w.run(panel._sounds_missing)
        w.call("multiboot.menu_cancel")
        assert _kept(w.run(panel.form)) == ALL
        assert w.run(panel._unsaved_changes) == 0
    # a source saved over since the load
    form, _ = mt.form_from_inspect(report, card, media)
    mt.snapshot_sounds(form, media)
    os.utime(src["click"], (4000000000, 4000000000))
    assert "move" not in _kept(form)
    print_before = mt.media_fingerprint(form)
    form.images[0].remake_music = True
    assert mt.media_fingerprint(form) != print_before


def test_a_reordered_card_keeps_each_images_sound(tmp_path):
    report, card, media, src = _card(tmp_path)
    form, _ = mt.form_from_inspect(report, card, media)
    mt.snapshot_sounds(form, media)
    form.images.reverse()
    kept = _kept(form)
    assert kept["music:0"] == "music1.wav" and kept["music:1"] == "music0.wav"
    assert kept["confirm:0"] == "confirm1.wav"


def test_a_random_cards_sounds_are_kept(tmp_path):
    report, card, media, src = _card(tmp_path)
    _tone(os.path.join(media, "gmusic0.wav"), 8000)
    _tone(os.path.join(media, "gconfirm0.wav"), 8100)
    report["groups"] = [{"members": [0, 1], "keep": True, "pos": 2, "title": "SURPRISE", "subtitle": "", "art": None,
                         "anim": None, "music": "gmusic0.wav", "confirm": "gconfirm0.wav"}]
    form, _ = mt.form_from_inspect(report, card, media)
    mt.snapshot_sounds(form, media)
    kept = _kept(form)
    assert kept["gmusic:0"] == "gmusic0.wav" and kept["gconfirm:0"] == "gconfirm0.wav"
    assert [e for e in mt.rebuild_blockers(form) if "music" in e or "sound" in e] == []
    assert {"gmusic0.wav", "gconfirm0.wav"} <= {n for t in mt.card_media_names(form) for n in t}


# ------------------------------------------------------------ over a restart
def test_a_restart_keeps_them_with_and_without_an_edit(tmp_path):
    report, card, media, src = _card(tmp_path)
    new = _image(tmp_path, "godzilla_pro-1_30_0.8G.sdcard.raw")
    with web_app(tmp_path / "a", mfr="stern") as w:
        panel = _panel(w)
        w.run(panel.load_inspect, report, card, media)
        same = json.loads(json.dumps(w.run(panel.state)))
        w.run(panel.replace_image, new, 0)
        edited = json.loads(json.dumps(w.run(panel.state)))
    older = json.loads(json.dumps(edited))              # what an older PAD saved
    older["menu"].pop("kept")
    for r in older["images"]:
        for k in [k for k in r if k.startswith(("kept_", "remake_"))]:
            del r[k]
    for i, (doc, changes) in enumerate(((same, 0), (edited, 1), (older, 1))):
        with web_app(tmp_path / ("b%d" % i), mfr="stern") as w:
            panel = _panel(w)
            w.run(panel.restore_state, doc)
            if doc is not older:                        # before anything is read
                assert _kept(w.run(panel.form)) == ALL
            panel._carry_edits = doc
            w.run(panel.load_inspect, report, card, media)
            assert _kept(w.run(panel.form)) == ALL, i
            assert w.run(panel._unsaved_changes) >= changes
            if not changes:
                assert w.run(panel._unsaved_changes) == 0
            assert len(os.listdir(os.path.join(media, mt.KEPT_SOUNDS_DIR))) == len(ALL)
            w.run(panel.new_card)
            assert panel._kept_menu == {}


def test_an_update_makes_the_new_sounds_the_cards():
    row = mt.ImageRow(path="a.raw", kept_music="x", kept_confirm="y", remake_music=True)
    kept = mt.sounds_written([row], {"move": "m", "remake_move": True, "confirm": "c"})
    assert (row.kept_music, row.remake_music, row.kept_confirm) == ("", False, "y")
    assert kept == {"move": "", "confirm": "c"}


def test_recovering_the_images_leaves_a_kept_sound_alone(tmp_path):
    report, card, media, src = _card(tmp_path)
    form, _ = mt.form_from_inspect(report, card, media)
    mt.snapshot_sounds(form, media)
    got = str(tmp_path / "recovered" / "0.raw")
    was = form.images[1].music
    mt.recover_rows(form.images, {0: got, 1: got}, media, report)
    assert form.images[1].music == was and form.images[1].kept_from == got
    assert "music:1" in _kept(form)


# ------------------------------------------------------------ every maker
@pytest.mark.parametrize("platform,ext", [("stern", ".raw"), ("spooky", ".iso"), ("jjp", ".iso"),
                                          ("dp", ".iso"), ("bof", ".fun"), ("ap", ".pkg"), ("pb", ".upd")])
def test_every_makers_media_step_is_told(tmp_path, platform, ext):
    # parity: a Spike 3 menu plays no sounds, so it has none to keep
    assert platform in mt.BACKENDS
    wav = _tone(tmp_path / "m.wav", 3000)
    rows = [mt.ImageRow(path=str(tmp_path / (n + ext)), title=n, music=wav, kept_music=wav,
                        kept_music_spec=wav) for n in ("a", "b")]
    form = mt.MultibootForm(images=rows, out=str(tmp_path / "o"), platform=platform,
                            sound_move=wav, kept_menu={"move": wav, "move_spec": wav})
    args = mt.prepare_args(form, str(tmp_path / "set"))
    got = [args[i + 1].split("=")[0] for i, a in enumerate(args) if a == "--keep-sound"]
    assert got == ["move", "music:0", "music:1"]


# ------------------------------------------------------------ the tool alone
def test_tool_keeps_byte_for_byte_and_never_levels(tmp_path, sm, capsys):
    a, b = _image(tmp_path, "a.raw"), _image(tmp_path, "b.raw")
    keep = {s: _tone(tmp_path / ("k%d.wav" % i), 1000 + i) for i, s in enumerate(
        ("move", "confirm", "music:0", "confirm:1", "gmusic:0", "gconfirm:0"))}
    made = _tone(tmp_path / "made.wav", 2000)
    out = str(tmp_path / "set")
    args = ["prepare", "--primary", a, "--extra", b, "--out", out, "--art", "none",
            "--sound-move", "none", "--sound-confirm", "none", "--music", "0=nowhere.wav",
            "--music", "1=" + made, "--group-members", "0=0,1", "--peak-dbfs", "-3"]
    for s, p in keep.items():
        args += ["--keep-sound", "%s=%s" % (s, p)]
    assert sm.main(args) == 0, capsys.readouterr().out
    names = {"move": "move.wav", "confirm": "confirm.wav", "music:0": "music0.wav",
             "confirm:1": "confirm1.wav", "gmusic:0": "gmusic0.wav", "gconfirm:0": "gconfirm0.wav"}
    for s, n in names.items():
        assert _sha(os.path.join(out, n)) == _sha(keep[s]), s
        assert not os.path.exists(os.path.join(out, n + ".src.json")), s
    assert _sha(os.path.join(out, "music1.wav")) != _sha(made), "a made one is levelled"


def test_tool_makes_a_sound_whose_kept_file_is_unusable(tmp_path, sm, capsys):
    a = _image(tmp_path, "a.raw")
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"not a wav")
    made, out = _tone(tmp_path / "made.wav", 2000), str(tmp_path / "set")
    base = ["prepare", "--primary", a, "--out", out, "--art", "none", "--sound-move", made,
            "--sound-confirm", "none"]
    for k in (str(bad), str(tmp_path / "nowhere.wav")):
        shutil.rmtree(out, ignore_errors=True)
        assert sm.main(base + ["--keep-sound", "move=" + k]) == 0, capsys.readouterr().out
        assert sm.wav_contract_error(sm.wav_info(os.path.join(out, "move.wav"))) is None
        with open(os.path.join(out, "media.json")) as f:
            assert json.load(f)["sound_move_source"] == made
    assert sm.main(base + ["--keep-sound", "music:7=" + made]) == 2
