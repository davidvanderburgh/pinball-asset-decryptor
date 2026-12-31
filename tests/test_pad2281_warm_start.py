"""PAD-2281: the emulator starts an edited card from the boot it saved."""
import json
import os
import struct

import pytest

from pinball_decryptor.core import warm_start as W
from pinball_decryptor.plugins.stern import warm_start as S
from tests.test_webui_emulate import NS, _lines, _patch, _svc, _wait, web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FACTS = {"card": ["a", "the card changed"], "modes": ["m", "a mode changed"]}
SET = {"1": 5}


def _f(kind, what, size=10, digest="d", stamp=1.0):
    return W.File(kind, size, digest, what, stamp)


FILES = {"g/1.asset": _f(W.LATE, "video", digest=""),
         "g/image.bin": _f(W.SAME_SIZE, "sound"),
         "g/scene.radium": _f(W.FROZEN, "scene")}


def _decide(files=None, facts=None, settings=None, record=0):
    if record == 0:
        # as the rig keeps it: through JSON
        record = json.loads(json.dumps(W.make_record(FACTS, FILES, SET)))
    return W.decide(record, FACTS if facts is None else facts,
                    FILES if files is None else files,
                    SET if settings is None else settings)


def _with(path, **change):
    return dict(FILES, **{path: FILES[path]._replace(**change)})


def test_nothing_changed_loads_and_says_so():
    assert _decide() == W.Decision(True, "nothing changed since then", False)


@pytest.mark.parametrize("files, words", [
    (_with("g/1.asset", size=99, stamp=2.0), "only videos changed"),
    (_with("g/image.bin", stamp=2.0), "only sounds changed"),
    (dict(FILES, **{"g/2.asset": _f(W.LATE, "video", digest="")}),
     "only videos changed"),
])
def test_what_the_game_reads_late_loads(files, words):
    assert _decide(files) == W.Decision(True, words, True)


@pytest.mark.parametrize("files, words", [
    (_with("g/scene.radium", digest="x"), "a scene changed"),
    (_with("g/image.bin", digest="x"), "a sound changed"),
    (_with("g/image.bin", size=11), "the sounds no longer fit where they were"),
    ({k: v for k, v in FILES.items() if k != "g/1.asset"}, "a video changed"),
    (dict(FILES, **{"g/n": _f(W.FROZEN, "new file")}), "a new file changed"),
])
def test_what_the_boot_read_boots(files, words):
    assert _decide(files) == W.Decision(False, words, True)


def test_a_fresh_copy_of_the_same_scene_is_no_change():
    """Staging again gives every file a new time; the bytes are what count."""
    assert not _decide(_with("g/scene.radium", stamp=9.0)).changed


def test_facts_and_settings_boot_with_their_own_words():
    assert _decide(facts=dict(FACTS, modes=["z", "a mode changed"])).reason == "a mode changed"
    assert _decide(settings={"1": 6}).reason == "a game setting changed"
    assert not _decide(settings={}).load


@pytest.mark.parametrize("record", [None, {}, [], {"version": 0},
                                    {"version": W.VERSION},
                                    {"version": W.VERSION, "facts": {}, "files": {"a": [1]},
                                     "settings": {}}])
def test_no_usable_record_boots(record):
    assert not _decide(record=record).load


# -- what each staged file is ------------------------------------------------

def _bank(path, body=b"b", added=b"a"):
    head = bytearray(4096)
    struct.pack_into("<I", head, 0x40, 8192)
    path.write_bytes(bytes(head) + body * 4096 + b"DIR" + added * 100)


def test_the_files_of_a_set_are_sorted_by_when_the_game_reads_them(tmp_path):
    g = tmp_path / "gz"
    g.mkdir()
    (g / "1.asset").write_bytes(b"\0\0\0\x18ftypmp42")
    (g / "2.asset").write_bytes(b"\x89PNG....")
    (g / "game").write_bytes(b"x")
    (g / "scene.radium").write_bytes(b"x")
    (g / "extra").write_bytes(b"x")
    _bank(g / "image.bin")
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "game").write_bytes(b"x")
    (tmp_path / S.NEW_FILES).write_text("gz/extra\n")
    (tmp_path / S.MANIFEST).write_text(json.dumps(
        {"files": [{"path": "gz/1.asset", "mtime": 77.0}]}))
    got = S.files(str(tmp_path), "gz")
    assert {k: (v.kind, v.what) for k, v in got.items()} == {
        "gz/1.asset": (W.LATE, "video"),
        "gz/2.asset": (W.FROZEN, "picture"),
        "gz/game": (W.FROZEN, "part of the game program"),
        "gz/scene.radium": (W.FROZEN, "scene"),
        "gz/extra": (W.FROZEN, "new file"),
        "gz/image.bin": (W.SAME_SIZE, "sound")}
    assert got["gz/1.asset"].stamp == 77.0


def test_only_a_sound_replaced_in_place_keeps_the_bank_digest(tmp_path):
    p = tmp_path / "image.bin"
    _bank(p)
    was = S.bank_digest(str(p))
    _bank(p, body=b"c")
    assert S.bank_digest(str(p)) == was
    _bank(p, added=b"z")
    assert S.bank_digest(str(p)) != was


# -- the rig's scripts ---------------------------------------------------------

def _rig(name):
    with open(os.path.join(ROOT, "tools", "spike2_emu", name), encoding="utf8") as f:
        return f.read()


def test_the_rig_tries_the_saved_boot_before_a_reboot():
    t = _rig("watch.sh")
    poll = t[t.index('if [ -f "$REBOOT_REQ" ]'):][:600]
    assert poll.index("warm_restart") < poll.index("reboot_game")
    gate = t[t.index('WARM=""'):][:300]
    for need in ("PAD_OVERRIDE_DIR", "PAD_PIVOT", "PAD_SELECT", "PAD_WARM"):
        assert need in gate


# -- Restart game takes the edits made since Start ------------------------------

def _up(w, svc, ran, extra, monkeypatch):
    monkeypatch.setattr(svc, "_card", lambda: "card.raw")
    monkeypatch.setattr(svc, "_overrides_wanted", lambda: ("card.raw", "proj"))
    asked = []
    monkeypatch.setattr(svc, "_prepare_overrides",
                        lambda *a, **k: asked.append((a, k)) or extra)
    w.run(lambda: (setattr(svc, "_last_up", True), setattr(svc, "_run_ovr", ran)))
    return asked


def _restart(w, svc):
    assert w.call(NS + ".restart") is True
    _wait(w, lambda: not svc._rebooting)


def _asked(rec, script):
    return any(script in " ".join(c) for c in rec.calls)


@pytest.mark.parametrize("extra, restarts", [(["PAD_OVERRIDE_DIR=/x"], True), (None, False)])
def test_restart_prepares_the_edits_first(tmp_path, monkeypatch, extra, restarts):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch)
        asked = _up(w, svc, ("card.raw", False, ["PAD_OVERRIDE_DIR=/x"]), extra, monkeypatch)
        monkeypatch.setattr(svc, "_see_picks", lambda: {("audio", "a.wav"): "new.wav"})
        _restart(w, svc)
        assert asked == [(("card.raw", "proj"), {"selector": False})]
        assert _asked(rec, "restartgame.sh") is restarts
        assert not _asked(rec, "killgame.sh")       # refused: the game plays on
        assert any("was not restarted" in ln for ln in _lines(w)) is not restarts
        # PAD-2289: a restart that took the edits plays the picks of now, a refused one still the old ones
        assert (svc._see_ran == {("audio", "a.wav"): "new.wav"}) is restarts


def test_edits_the_run_was_started_without_take_a_stop_and_a_start(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch)
        _up(w, svc, ("card.raw", False, []), ["PAD_OVERRIDE_DIR=/x"], monkeypatch)
        _restart(w, svc)
        _wait(w, lambda: _asked(rec, "killgame.sh"))
        assert not _asked(rec, "restartgame.sh")


@pytest.mark.parametrize("ran", [None, ("another.raw", False, [])])
def test_a_run_whose_edits_are_not_this_tabs_only_reboots(tmp_path, monkeypatch, ran):
    """A run with its own preparation (the Modes tab), or another card picked."""
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch)
        asked = _up(w, svc, ran, [], monkeypatch)
        _restart(w, svc)
        assert not asked and _asked(rec, "restartgame.sh")


def test_launch_on_a_slot_does_not_load_the_saved_boot_too(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        _patch(svc, monkeypatch)
        assert "PAD_WARM=0" not in w.run(lambda: svc._launch_env([]))
        w.run(lambda: setattr(svc, "_launch_slot", "g/one"))
        assert "PAD_WARM=0" in w.run(lambda: svc._launch_env([]))


def test_every_spike_offers_it():
    class M:
        key, current_era = "stern", "spike2"
    assert S.offered(M)
    M.current_era = "spike3"                    # PAD-2381
    assert S.offered(M)
    M.current_era = "spike1"                    # PAD-2502
    assert S.offered(M)
    M.current_era = "sam"
    assert not S.offered(M)


def test_a_library_put_in_again_unchanged_is_not_a_changed_emulator(tmp_path, monkeypatch):
    """Every Start copies pad_mode.so in again, with a new stamp."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("pad2281_rig", os.path.join(ROOT, "tools", "spike2_emu", "warmstart.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    rig = m.Rig.__new__(m.Rig)
    rig.root = str(tmp_path)
    lib = tmp_path / "pad_mode.so"
    lib.write_bytes(b"same")
    os.utime(lib, (1, 1))
    was = rig._libs(["/pad_mode.so", "/gone.so"])
    os.utime(lib, (2, 2))
    assert rig._libs(["/pad_mode.so", "/gone.so"]) == was
    lib.write_bytes(b"diff")
    assert rig._libs(["/pad_mode.so", "/gone.so"]) != was


@pytest.mark.parametrize("name", ["game.port", "kaiju_battle.assets", "kaiju_battle.padgfx", "mode.cfg"])
def test_a_changed_port_or_picture_pack_is_a_boot(tmp_path, name):
    """PAD-2078: a corrected Foo Fighters port was not used until the next full boot: the saved boot still held the
    old one. Whatever the runtime reads once as it boots counts as a changed mode."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("pad2078_rig", os.path.join(ROOT, "tools", "spike2_emu", "warmstart.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    rig = m.Rig.__new__(m.Rig)
    rig.root = str(tmp_path)
    (tmp_path / "dump").mkdir()
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "pad_mode.so").write_bytes(b"so")
    f = tmp_path / "dump" / name
    f.write_bytes(b"one")
    was = rig._modes({})
    assert rig._modes({}) == was
    f.write_bytes(b"two")
    assert rig._modes({}) != was


def test_a_start_before_the_editions_are_read_says_the_same_model():
    from pinball_decryptor.webui.tabs.emulate import EmulateTab as E
    tab = type("T", (), {"_editions": None,
                         "emulate_edition_var": type("V", (), {"get": lambda s: ""})()})()
    early = E._edition_env(tab)
    tab._editions = {"built": "LE", "choices": [("Premium", "I2"), ("LE", "I0")]}
    assert early == E._edition_env(tab) == ["PAD_MODEL=999"]


def test_the_apps_stop_ends_the_game_first_and_the_settings_are_kept(tmp_path, monkeypatch):
    """killgame.sh notes them (`stopping`); the teardown finds no game left."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("pad2281_stop", os.path.join(ROOT, "tools", "spike2_emu", "warmstart.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setenv("PAD_GAME", "g")
    monkeypatch.setenv("PAD_HOME", str(tmp_path))
    monkeypatch.delenv("PAD_WARM_WATCH", raising=False)
    monkeypatch.setattr(m.padpath, "root", lambda: str(tmp_path))
    slot = tmp_path / "saves" / "g" / m.SLOT
    slot.mkdir(parents=True)
    (slot / "record.json").write_text("{}")
    up = [7]
    monkeypatch.setattr(m.Rig, "guest", lambda s: up[0])
    monkeypatch.setattr(m.Rig, "settings", lambda s, pid: {"5": 3})
    monkeypatch.setattr(m.Rig, "nvram", lambda s: "n")
    m.main(["", "stopping"])
    up[0] = None
    m.main(["", "settings"])
    m.main(["", "close"])
    rig = m.Rig()
    assert m._load(rig.seal) == {"nvram": "n", "settings": {"5": 3}}
    m.main(["", "open"])
    assert m._load(rig.now) == {"5": 3}
    # a game that ends by itself in the next run has no settings to keep
    m.main(["", "settings"])
    m.main(["", "close"])
    assert not os.path.exists(rig.seal) and not os.path.exists(rig.now)
    kill = open(os.path.join(ROOT, "tools", "spike2_emu", "killgame.sh"), encoding="utf-8").read()
    assert kill.index("warm stopping") < kill.index("pad_pkill -9") < kill.index("warm close")


def test_a_boot_whose_video_did_not_start_is_not_saved(tmp_path, monkeypatch, capsys):
    """Measured: on a stalled PC the video decoder was not up in time, and
    every start from that save would have had no video."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("pad2281_novid", os.path.join(ROOT, "tools", "spike2_emu", "warmstart.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    rig = m.Rig.__new__(m.Rig)
    rig.log, rig.record = str(tmp_path / "game.out"), str(tmp_path / "record.json")
    ran = []
    monkeypatch.setattr(m.Rig, "files", lambda s: {})
    monkeypatch.setattr(m.Rig, "facts", lambda s, libs: {})
    monkeypatch.setattr(m.Rig, "mapped", lambda s, pid: [])
    monkeypatch.setattr(m.Rig, "settings", lambda s, pid: {"1": 1})
    monkeypatch.setattr(m.subprocess, "run", lambda *a, **k: ran.append(a) or type("R", (), {"returncode": 1})())
    up = "[led] light show running\n"
    (tmp_path / "game.out").write_text(up + "Video::InitializeGraphics: could not start the video pipeline with clip 'A'\n")
    rig.save(1)
    assert not ran and "not saved" in capsys.readouterr().out
    (tmp_path / "game.out").write_text(up)
    rig.save(1)
    assert len(ran) == 1
