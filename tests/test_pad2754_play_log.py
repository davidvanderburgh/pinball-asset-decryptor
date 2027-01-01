"""PAD-2754: the Sound and video log on every maker with an emulator.

The file a game's hook writes, the helper that follows it, what the app keeps, and the rows made of it.
"""
import io
import json
import os
import re
import sys
import wave

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "ap_emu"))

import playtail  # noqa: E402

from pinball_decryptor.core import play_log  # noqa: E402
from pinball_decryptor.webui import emulate_playlog as EP  # noqa: E402

JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs")


def _text(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


def _wav(path, secs=1.0):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * int(8000 * secs))


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "proj"
    _wav(str(p / "audio" / "sfx" / "bell.wav"), 1.5)
    _wav(str(p / "audio" / "a" / "hit.wav"))
    _wav(str(p / "audio" / "b" / "hit.wav"))
    (p / "video").mkdir()
    (p / "video" / "intro.mp4").write_bytes(b"x")
    return str(p)


# -- names -----------------------------------------------------------------
def test_a_path_the_game_opened_finds_the_project_file(project):
    f = play_log.Files(project)
    assert f.find("sound", "/game/assets/sound/sfx/BELL.ogg") == ("audio/sfx/bell.wav", False)
    assert f.find("sound", "C:\\g\\b\\hit.wav") == ("audio/b/hit.wav", False)
    assert f.find("sound", "hit.wav") == ("", True)          # two files of that name: neither is guessed
    assert f.find("video", "/x/intro.mp4") == ("video/intro.mp4", False)
    assert f.find("video", "/x/bell.mp4") == ("", False)     # a sound's file never names a clip


def test_rows_say_what_played(project, tmp_path):
    path = str(tmp_path / "played.jsonl")
    with open(path, "w", encoding="utf-8") as f:
        for ev in ({"t": 100.0, "k": "sound", "f": "sfx/bell.ogg", "ch": 2},
                   {"t": 101.0, "k": "music", "f": "zz/theme.ogg", "loop": 1},
                   {"t": 102.0, "k": "video", "f": "intro.mp4"},
                   {"t": 103.0, "k": "nonsense", "f": "x"}):
            f.write(json.dumps(ev) + "\n")
    lg = play_log.MakerLog(path, play_log.Files(project))
    assert lg.poll()
    bell, song, clip = lg.rows
    assert (bell["name"], bell["rel"], bell["secs"], bell["kind"]) == ("bell", "audio/sfx/bell.wav", 1.5, "sound")
    assert song["name"] == "theme" and song["rel"] == "" and song["loop"] and song["song"]
    assert "Not one of this project's files." in song["tip"]
    assert clip["kind"] == "video" and clip["rel"] == "video/intro.mp4"
    assert not any(r.get("replaced") for r in lg.rows)


def test_numbers_go_on_over_a_new_run(project, tmp_path):
    path = str(tmp_path / "played.jsonl")
    line = json.dumps({"t": 1.0, "k": "sound", "f": "bell.wav"}) + "\n"
    with open(path, "w") as f:
        f.write(line * 3)
    lg = play_log.MakerLog(path, play_log.Files(project))
    lg.poll()
    os.remove(path)
    with open(path, "w") as f:
        f.write(line)
    lg.poll()
    assert [r["i"] for r in lg.rows] == [3]                  # an open page asks for rows after 2
    after = play_log.MakerLog(path, play_log.Files(project), carry=lg)
    after.poll()
    assert after.rows[0]["i"] > 3


def test_a_game_that_cannot_be_listened_to_says_why(project, tmp_path):
    path = str(tmp_path / "played.jsonl")
    with open(path, "w") as f:
        f.write(json.dumps({"t": 1.0, "log": "off", "why": "This game is not one the log knows."}) + "\n")
    lg = play_log.MakerLog(path, play_log.Files(project))
    lg.poll()
    assert lg.status == "off" and lg.note == "This game is not one the log knows."


# -- the helper beside the game ----------------------------------------------
def test_the_helper_numbers_lines_and_says_a_pause(tmp_path, monkeypatch):
    rig = tmp_path / "rig3"
    rig.mkdir()
    said = []
    now = [1000.0]
    f = playtail.Follow([str(rig)], said.append, clock=lambda: now[0])
    f.look()
    assert said == []
    log = rig / "played.jsonl"
    log.write_text(json.dumps({"s": 998.0, "k": "sound", "f": "a"}) + "\n" + '{"s": 999')
    monkeypatch.setattr(playtail, "frozen", lambda d: False)
    f.look()
    assert [(e["f"], e["n"], e["ago"]) for e in said] == [("a", 1, 2.0)]
    with open(log, "a") as h:                                 # the half line is finished later
        h.write('.0, "k": "sound", "f": "b"}\nbroken\n')
    f.look()
    assert [e["f"] for e in said] == ["a", "b"] and said[1]["n"] == 2 and said[1]["run"] == said[0]["run"]
    monkeypatch.setattr(playtail, "frozen", lambda d: True)
    f.look()
    f.look()
    assert said[2:] == [{"paused": True, "ago": 0}]


def test_what_the_app_keeps_has_no_line_twice(tmp_path):
    path = str(tmp_path / "played_emulate_ap_0.jsonl")

    class Proc:
        stdin = stdout = io.BytesIO()

    def raw(run, n, f):
        return (json.dumps({"k": "sound", "f": f, "run": run, "n": n, "ago": 1.0}) + "\n").encode()
    k = EP.Keep(Proc(), path)
    k.line(raw("r1", 1, "a"), now=50.0)
    k.line(raw("r1", 2, "b"), now=51.0)
    k = EP.Keep(Proc(), path)                                # the app was closed and opened: the helper tells it all again
    for n, f in ((1, "a"), (2, "b"), (3, "c")):
        k.line(raw("r1", n, f), now=60.0)
    evs = [json.loads(x) for x in _text(path).splitlines()]
    assert [e["f"] for e in evs] == ["a", "b", "c"] and evs[0]["t"] == 49.0
    k.line(raw("r2", 1, "z"), now=70.0)
    assert [json.loads(x)["f"] for x in _text(path).splitlines()] == ["z"]


# -- the tabs ------------------------------------------------------------------
def test_every_tab_with_a_log_has_its_card_and_a_page():
    for ns in EP.TABS:
        if ns in ("emulate", "emulate_pedretti", "emulate_pinball2000"):   # its own row; the last two are emulate_cgc.js
            continue
        assert "LogCard" in _text(JS, ns + ".js"), ns
    page = _text(JS, "emulate_log.js")
    allowed = re.search(r"emulate[a-z_0-9|()\[\]?]*", page)
    assert allowed and "got.clips === false" in page


def test_the_log_is_asked_for_only_by_a_tab_that_has_it():
    class T(EP.PlayLogMixin):
        pass
    t = T.__new__(T)
    assert t._plog_env() == []
    t.PLAYLOG = "ap"
    assert t._plog_env() == ["PAD_PLAYLOG=1"]
    assert isinstance(EP.resolver_for("ap", ""), play_log.Files)
    assert type(EP.resolver_for("ap:no_such", "")) is play_log.Files


# ---- Spike 3 ------------------------------------------------------------------------------------------------------
def test_a_spike3_start_gets_the_64_bit_stage_and_names_its_files_by_its_own_rig(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import mode_runtime as MR
    from pinball_decryptor.plugins.stern import spike3_card
    from pinball_decryptor.webui import emulate_log as ELW
    said = []

    class Tab(ELW.EmulateLogMixin):
        _elog_rig = 1

        def _log(self, line):
            said.append(line)

    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(spike3_card, "card_title", lambda card: ("fallout_le", "0.83.0"))
    stage = Tab()._elog_stage3("card.raw")
    assert os.path.basename(stage) == "pad_soundlog_stage_1"
    so = [f for f in os.listdir(stage) if f.endswith(".so")]
    with open(os.path.join(stage, so[0]), "rb") as f, open(MR.prebuilt_object("a64"), "rb") as g:
        assert f.read() == g.read()
    with open(os.path.join(stage, "game.port"), "rb") as f, \
            open(MR.port_file("fallout_le", "0.83", "a64"), "rb") as g:
        assert f.read() == g.read()
    monkeypatch.setattr(spike3_card, "card_title", lambda card: ("some_title", "9.9"))
    assert Tab()._elog_stage3("card.raw") is None and "no port for some_title" in said[-1]


def test_the_spike3_rig_reads_the_stage_by_the_names_the_app_gives_it():
    """The app's folder, the launcher's option and what s3run.sh copies out of it are one contract."""
    from pinball_decryptor.plugins.stern import mode_tryit as MT
    with open(os.path.join(ROOT, "tools", "spike3_emu", "s3run.sh"), encoding="utf-8") as f:
        run = f.read()
    with open(os.path.join(ROOT, "tools", "spike3_emu", "s3launch.sh"), encoding="utf-8") as f:
        assert "--soundlog) export PAD_S3_SOUNDLOG=" in f.read()
    block = run[run.index('if [ -n "${PAD_S3_SOUNDLOG:-}" ]'):run.index("# PAD-1796: PAD_S3_REC=<host")]
    assert "$PAD_S3_SOUNDLOG/%s" % MT.OBJECT_NAME in block and "$PAD_S3_SOUNDLOG/%s" % MT.PORT_NAME in block
    # before the preload list is used, after the card's own modes were looked at
    assert run.index("PAD_S3_MODE_SO:+not }preloaded") < run.index(block) < run.index("PAD_S3_PRELOAD_FRONT")


def test_a_spike3_clip_is_named_from_the_same_map_as_a_spike2_one():
    sys.path.insert(0, os.path.join(ROOT, "tools", "spike2_emu"))
    import clipwatch
    names = {"./assets/lcd/a/7.asset": ["video/intro.mp4", "intro"]}
    for path in ("./assets/lcd/a/7.asset", "/games/fallout_le/assets/lcd/a/7.asset",
                 "/games/pad/img2/fallout_le/assets/lcd/a/7.asset"):
        assert clipwatch.named(names, path) == ["video/intro.mp4", "intro"]
    assert clipwatch.named(names, "/games/fallout_le/assets/lcd/b/7.asset") is None
