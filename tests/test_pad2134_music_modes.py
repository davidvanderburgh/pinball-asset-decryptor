"""PAD-2134: music modes and the other Audio-tab sound options on Jersey Jack, Spooky and Pinball Brothers.

The shared build side (plugins/mode_sounds.py: the offer, which game, sounds.cfg and sounds/ in the title's mode
folder), each maker's Audio-tab offer, and the three builds carrying the files to the machine."""
import importlib.util
import math
import os
import shutil
import struct
import sys
import tarfile
import wave

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinball_decryptor.core import staged_changes                      # noqa: E402
from pinball_decryptor.plugins import mode_sounds as MS                # noqa: E402


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _tone(path, secs=0.3, hz=440, amp=0.3):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    n = int(22050 * secs)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(b"".join(struct.pack("<h", int(amp * 32767 * math.sin(2 * math.pi * hz * i / 22050)))
                               for i in range(n)))
    return path


def _mfr(module, hook):
    return next(c for c in vars(module).values() if isinstance(c, type) and c.__module__ == module.__name__
                and hook in vars(c))


# ---- which game, the offer -----------------------------------------------------------------------------------------
def test_guess_label_by_sound_names():
    ports = {"a-1": {"sounds": ["se_Boom", "se_Bang", "se_Crash", "se_Whiz"]},
             "a-2": {"sounds": ["se_Boom", "se_Bang", "se_Crash", "se_Whiz"]},
             "b-1": {"sounds": ["Other", "Things"], "sound_paths": {"x": "audio/Boom.ogg"}}}
    rels = ["audio/Boom.ogg", "audio/bang.wav", "audio/Crash.ogg", "audio/whiz.ogg", "video/x.webm"]
    assert MS.guess_label(rels, ports) == "a-2"              # a tie goes to the later version
    assert MS.guess_label(rels[:2], ports) == ""             # too few to tell
    assert MS.guess_label([], ports) == ""


def test_shot_lists_from_a_port():
    modes, switches = MS.shot_lists({"game_modes": ["Multiball", {"name": "Wizard  Mode"}, "Multiball"],
                                     "switches": ["left_ramp", "right_orbit", "left_ramp"]})
    assert modes == [MS.ANY_MODE, (1, "Multiball"), (2, "Wizard Mode")]
    assert switches == [(1, "left_ramp"), (2, "right_orbit")]


def test_offer_keys_and_refusals(tmp_path):
    o = MS.offer(["audio/a.ogg", "video/b.webm"], port={"switches": ["s1"]}, project=str(tmp_path),
                 picks="the MUSIC MODE row")
    assert o["why"] == "" and list(o["slots"]) == ["audio/a.ogg"] and o["turn_slots"] == o["slots"]
    assert o["picks"] == "the MUSIC MODE row" and o["shot_lit"] is False
    assert o["shots_why"] == "" and o["shot_switches"] == [(1, "s1")]
    assert o["jukebox_pools"] == [MS.POOL] and o["jukebox_mark"] and o["jukebox_slots"] == {}
    o = MS.offer(["audio/a.ogg"], port={"title": "Zed"})
    assert "Zed" in o["shots_why"] and o["shot_switches"] == []
    o = MS.offer(["audio/a.ogg"], why="nope")
    assert o["slots"] == {} and o["turns_why"] == o["attract_why"] == o["shots_why"] == o["jukebox_why"] == "nope"
    assert not o["jukebox_mark"]


def test_mark_song_in_the_sidecar(tmp_path):
    p = str(tmp_path)
    staged_changes.save(p, {"other": 1})
    assert MS.mark_song(p, "audio/song.ogg") == ["audio/song.ogg"]
    assert MS.offer(["audio/song.ogg"], project=p)["jukebox_slots"] == {"audio/song.ogg": "songs"}
    assert staged_changes.load(p)["other"] == 1
    assert MS.mark_song(p, "audio/song.ogg", False) == []
    assert MS.MUSIC_KEY not in staged_changes.load(p)


def test_jjp_offer():
    from pinball_decryptor.plugins.jjp import custom_modes as CM, manufacturer as JM
    cls = _mfr(JM, "sound_modes_offer")
    import json
    port = json.load(open(os.path.join(ROOT, "tools", "jjp_emu", "modes", "ports", "Wonka-v03.03.json"),
                          encoding="utf-8"))
    names = [n[3:] if n.startswith("se_") else n for n in port["sounds"][:40]]
    rels = ["audio/%s.ogg" % n for n in names] + ["system/beep.ogg"]
    assert CM.label_for_sounds(rels).startswith("Wonka")
    o = cls.sound_modes_offer(object.__new__(cls), "", rels)
    assert o["why"] == "" and o["slots"]["system/beep.ogg"] == JM.MS_SYSTEM
    assert o["slots"][rels[0]] == "" and "CUSTOM CODE" in o["picks"]
    assert o["shot_switches"] and o["shot_modes"][0] == MS.ANY_MODE
    o = cls.sound_modes_offer(object.__new__(cls), "", ["audio/zzz_nothing.ogg"])
    assert o["why"] == MS.NO_TITLE


def test_pb_offer():
    from pinball_decryptor.plugins.pb import manufacturer as PM
    import json
    cls = _mfr(PM, "sound_modes_offer")
    port = json.load(open(os.path.join(ROOT, "tools", "pb_modes", "ports", "queen-2.1G.json"), encoding="utf-8"))
    rels = ["sound/%s.wav" % n for n in port["sounds"][:40]]
    o = cls.sound_modes_offer(object.__new__(cls), "", rels)
    assert o["why"] == "" and all(v == "" for v in o["slots"].values()) and "flipper" in o["picks"]
    assert o["shot_switches"]


def test_spooky_refusals():
    from pinball_decryptor.plugins.spooky import custom_modes as SM
    for label in ("halloween_78-1.18.1", "scooby_doo-2025.12.01.09", "legends_of_tera-2025.10.08",
                  "rick_and_morty-2022.09.02"):
        assert SM.sounds_refusal(label) == "", label
    assert SM.sounds_refusal("") == MS.NO_TITLE
    assert SM.sounds_refusal("jetsons-V004").startswith(SM.SOUNDS_PINHECK.split("%")[0])
    assert SM.sounds_refusal("nosuch-1.0")


# ---- the Write: sounds.cfg and sounds/ -----------------------------------------------------------------------------
@pytest.fixture
def project(tmp_path, monkeypatch):
    p = str(tmp_path / "proj")
    for rel in ("audio/music.wav", "audio/hit.wav", "audio/song.wav", "system/beep.wav"):
        _tone(os.path.join(p, rel))
    mine = str(tmp_path / "mine")
    for n in ("m2.wav", "m3.wav", "t2.wav", "t3.wav", "shot.wav", "flip.wav", "j1.wav"):
        _tone(os.path.join(mine, n), hz=300 + len(n) * 20)

    def fake(project, rel, src, db=0, eq=None, rule=None, match=True):   # the leveling is core's (tested there)
        out = os.path.join(project, MS.CACHE_DIR, "%s_%d_%s" % (os.path.basename(src), int(db), int(match)))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        shutil.copy2(src, out)
        return out
    monkeypatch.setattr(MS, "convert", fake)
    m = lambda n: os.path.join(mine, n)                                   # noqa: E731
    staged_changes.save(p, {
        "sound_modes": {"names": ["Stock", "Rock", "Jazz"],
                        "slots": {"audio/music.wav": {"2": m("m2.wav"), "3": m("m3.wav")},
                                  "system/beep.wav": {"2": m("m2.wav")}},
                        "levels": {"audio/music.wav": {"3": -4}},
                        "turns": {"audio/hit.wav": [m("t2.wav"), m("t3.wav")]}, "random": ["audio/hit.wav"],
                        "shots": [{"mode": 0, "mode_name": "Any mode", "switch": 1, "switch_name": "left_ramp",
                                   "file": m("shot.wav")},
                                  {"mode": 2, "mode_name": "Multiball", "switch": 2, "switch_name": "orbit",
                                   "file": m("shot.wav")}],
                        "attract": [m("flip.wav")], "attract_gap": 5},
        "jukebox": {"songs": [{"audio": m("j1.wav"), "weight": 3, "pool": "songs"}]},
        MS.MUSIC_KEY: ["audio/song.wav"]})
    return p


def test_sync_writes_cfg_and_files(project, tmp_path):
    d = str(tmp_path / "modes")
    os.makedirs(d)
    logs = []
    can = lambda rel: "system" if rel.startswith("system/") else ""      # noqa: E731
    n = MS.sync(project, d, log=lambda *a: logs.append(a), can=can)
    assert MS.any_wanted(project) and MS.wanted(d)
    cfg = MS.parse(open(MS.cfg_path(d), encoding="utf-8").read())
    assert cfg["names"] == ["Stock", "Rock", "Jazz"]
    assert set(cfg["set"]) == {(2, "audio/music.wav"), (3, "audio/music.wav")}
    assert len(cfg["turn"]["audio/hit.wav"]) == 2 and "audio/hit.wav" in cfg["random"]
    assert [(s, m) for s, _f, m in cfg["shot"]] == [("left_ramp", ""), ("orbit", "Multiball")]
    assert cfg["shot"][0][1] == cfg["shot"][1][1]                         # one file, said twice
    assert len(cfg["attract"]) == 1 and cfg["agap"] == 5
    assert cfg["jpool"] == {"songs": ["audio/song.wav"]} and cfg["jsong"][0][:2] == ("songs", 3)
    assert any("system/beep.wav keeps its own sound" in a[0] for a in logs)
    names = [k for k, _p in MS.files(d)]
    assert names[0] == MS.CFG_NAME and len(names) == n + 1
    for k, p in MS.files(d)[1:]:
        assert os.path.isfile(p) and k.startswith("sounds/s")
    # the project drops them: the folder does too
    staged_changes.save(project, {})
    assert MS.sync(project, d) == 0 and not MS.wanted(d) and not os.path.isdir(os.path.join(d, "sounds"))


def test_parse_and_matches():
    cfg = MS.parse("# c\nmodes\t2\tA|B\nset\t2\tsfx/x.ogg\ts001.ogg\nbad\nshot\tsw\ts002.ogg\nset\tx\n")
    assert cfg["names"] == ["A", "B"] and cfg["set"] == {(2, "sfx/x.ogg"): "s001.ogg"}
    assert cfg["shot"] == [("sw", "s002.ogg", "")]
    assert MS.matches("sfx/X.ogg", "/game/data/SFX/x.ogg") and MS.matches("sfx/x.ogg", "sfx/x.ogg")
    assert not MS.matches("sfx/x.ogg", "/game/data/notsfx/x.ogg") and not MS.matches("", "x")


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="the leveling needs ffmpeg")
def test_convert_keeps_the_game_format_and_length(tmp_path):
    p = str(tmp_path / "proj")
    _tone(os.path.join(p, "audio", "short.wav"), secs=0.2, amp=0.1)
    src = _tone(str(tmp_path / "long.wav"), secs=1.0, amp=0.8)
    out = MS.convert(p, "audio/short.wav", src, rule={"how": "match", "project": 0})
    assert out.endswith(".wav")
    with wave.open(out) as w:
        assert w.getnframes() / float(w.getframerate()) > 0.8            # not cut to the game sound's length
    assert MS.convert(p, "audio/short.wav", src, rule={"how": "match", "project": 0}) == out   # cached


# ---- the builds carry them -----------------------------------------------------------------------------------------
def _sounds_folder(d):
    os.makedirs(os.path.join(d, "sounds"), exist_ok=True)
    with open(os.path.join(d, "sounds.cfg"), "w") as f:
        f.write("# x\nset\t2\taudio/music.ogg\ts001.ogg\n")
    with open(os.path.join(d, "sounds", "s001.ogg"), "wb") as f:
        f.write(b"ogg")


def test_jjp_folder_files_carry_sounds(tmp_path):
    mk = _load("pad2134_mkjjp", os.path.join(ROOT, "tools", "jjp_emu", "mkjjpmodes.py"))
    _sounds_folder(str(tmp_path))
    names = [n if isinstance(n, str) else n[0] for n in mk.folder_files(str(tmp_path))]
    assert "sounds.cfg" in names and "sounds/s001.ogg" in names
    src = open(os.path.join(ROOT, "tools", "jjp_emu", "mkjjpmodes.py"), encoding="utf-8").read()
    gate = src[src.index("if not modes and not os.path.isfile(os.path.join(a.modes, FEED_CFG))"):
               src.index('raise Refused("no .mode files')]
    assert "SOUNDS_CFG" in gate                                           # sounds alone build


def test_spooky_sound_files(tmp_path):
    mk = _load("pad2134_mkspk", os.path.join(ROOT, "tools", "spooky_emu", "modes", "mkspkmodes.py"))
    assert mk.sound_files(str(tmp_path)) == []
    _sounds_folder(str(tmp_path))
    assert [n for n, _ in mk.sound_files(str(tmp_path))] == ["sounds.cfg", "sounds/s001.ogg"]
    src = open(os.path.join(ROOT, "tools", "spooky_emu", "modes", "mkspkmodes.py"), encoding="utf-8").read()
    assert "for n, f in sound_files(mode_dir)" in src[src.index("def pad_files"):]


def test_pb_stage_and_update_carry_sounds(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PB_MODES_DIR", str(tmp_path / "pbmodes"))
    from pinball_decryptor.plugins.pb import custom_modes as CM
    from pinball_decryptor.plugins.pb import video_modes as VM
    label = "queen-2.1G"
    d = CM.title_dir(label)
    for fn in os.listdir(d):
        if fn.endswith(".mode"):
            os.remove(os.path.join(d, fn))
    _sounds_folder(d)
    out = str(tmp_path / "vm")
    CM.stage(label, out)                                                  # sounds alone build
    assert open(os.path.join(out, "sounds", "s001.ogg"), "rb").read() == b"ogg"
    rt = tmp_path / "rt.so"
    rt.write_bytes(b"so")
    upd = str(tmp_path / "pbtest.upd")
    VM.write_update(out, "queen", b"pinprog", upd, runtime=str(rt))
    with tarfile.open(upd) as tf:
        names = tf.getnames()
    assert any(n.endswith("pad/vm/sounds/s001.ogg") for n in names)
    assert any(n.endswith("pad/vm/sounds.cfg") for n in names)
