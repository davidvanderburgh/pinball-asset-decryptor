"""PAD-2289: See it in the game on the makers whose games play the project's own file as a small mode."""
import os
import re
import shutil
import subprocess
import sys
import types

import pytest

from pinball_decryptor.core import see_in_game as SIG
from pinball_decryptor.plugins import see_over_game as SOG
from pinball_decryptor.webui import see_in_game as WSG
from pinball_decryptor.webui import see_over_game as WOG

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAKERS = sorted(SOG.MAKERS)


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


# -- the folder with one mode ----------------------------------------------------------------------
class _Maker(SOG._Maker):
    exts_, problems, staged = ("wav",), (), None

    def __init__(self, port=True):
        super().__init__("bof")
        self.port_ = {"id": "x"} if port else {}

    def label(self, project, source):
        return "thing"

    def name(self, label):
        return "Thing"

    def port(self, label):
        return self.port_

    def exts(self, port, media):
        return self.exts_

    def check(self, d, port):
        return list(self.problems)

    def stage(self, d, out, port, source, run):
        self.staged = (d, out, source)
        return out


def _plan(monkeypatch, tmp_path, maker, kind=SIG.AUDIO, rel="audio/horn hit!.wav", source=True):
    src = tmp_path / "game.fun"
    src.write_bytes(b"x")
    monkeypatch.setitem(SOG.MAKERS, "bof", maker)
    from pinball_decryptor.core import extract_source
    monkeypatch.setattr(extract_source, "read_extract_source",
                        lambda p: {"input_path": str(src) if source is True else source})
    return SOG.plan("bof", str(tmp_path), kind, rel)


def test_plan_says_why_it_cannot(monkeypatch, tmp_path):
    assert _plan(monkeypatch, tmp_path, _Maker(), source="").why == SOG.NO_SOURCE
    assert _plan(monkeypatch, tmp_path, _Maker(), source="Z:/gone.fun").why == SOG.SOURCE_GONE % "Z:/gone.fun"
    assert _plan(monkeypatch, tmp_path, _Maker(port=False)).why == SOG.NO_PORT % "Thing"
    m = _Maker()
    m.exts_ = ()
    p = _plan(monkeypatch, tmp_path, m, kind=SIG.VIDEO)
    assert p.why == SOG.CANNOT[SIG.VIDEO] % "Thing" and not p.targets


def test_the_file_goes_in_a_mode_that_starts_with_the_ball(monkeypatch, tmp_path):
    m = _Maker()
    p = _plan(monkeypatch, tmp_path, m)
    assert [t.how for t in p.targets] == [SIG.OVER_GAME] and not p.why
    src = tmp_path / "horn.wav"
    src.write_bytes(b"RIFFdata")
    name, out = SOG.prepare(p, str(src), str(tmp_path / "base"))
    d = m.staged[0]
    assert out == m.staged[1] and m.staged[2] == p.source
    text = _all(d)
    assert re.fullmatch(r"HORN HIT [A-Z]{2}", name)
    assert "name = %s\n" % name in text and "start_on = ball_start\n" in text
    assert "sound_start = asset.wav\n" in text and "seconds = %d\n" % SOG.SHORTEST_S in text
    with open(os.path.join(d, "asset.wav"), "rb") as f:
        assert f.read() == b"RIFFdata"


def _all(d):
    return "".join(open(os.path.join(d, n), encoding="utf-8").read() for n in sorted(os.listdir(d)) if n.endswith(".mode"))


def test_a_kind_the_game_does_not_play_is_converted(monkeypatch, tmp_path):
    m = _Maker()
    m.exts_ = ("png",)
    p = _plan(monkeypatch, tmp_path, m, kind=SIG.IMAGE, rel="images/a.bmp")
    from PIL import Image
    src = tmp_path / "a.bmp"
    Image.new("RGB", (40, 30), (255, 0, 255)).save(src)
    SOG.prepare(p, str(src), str(tmp_path / "base"))
    with Image.open(os.path.join(m.staged[0], "asset.png")) as im:
        assert im.format == "PNG" and im.size == (40, 30)
    assert "picture = asset.png\n" in _all(m.staged[0])


def test_what_cannot_be_read_or_checked_is_said(monkeypatch, tmp_path):
    m = _Maker()
    p = _plan(monkeypatch, tmp_path, m)
    with pytest.raises(SOG.Cannot, match="could not be read"):
        SOG.prepare(p, str(tmp_path / "none.wav"), str(tmp_path / "base"))
    src = tmp_path / "h.wav"
    src.write_bytes(b"RIFF")
    m.problems = ("1_see.mode: too long",)
    with pytest.raises(SOG.Cannot, match="could not be put in the game: too long"):
        SOG.prepare(p, str(src), str(tmp_path / "base"))


def test_the_jersey_jack_part_is_built_once_by_the_command_itself(monkeypatch, tmp_path):
    """The build step is a callable on Windows and Linux and a list on a Mac: both have to run."""
    m = SOG._Jjp("jjp")
    out = tmp_path / "rt" / "jjpmodes.so"
    cm = types.SimpleNamespace(runtime_path=lambda s: str(out), runtime_args=lambda s, o, w: ["build", o])
    monkeypatch.setattr(m, "cm", lambda: cm)
    from pinball_decryptor.webui import multiboot_core as MC
    ran = []

    def run(argv):
        ran.append(argv)
        out.write_bytes(b"so")
        return 0, ""
    for shape in (lambda a: (lambda texts: a), lambda a: a):
        monkeypatch.setattr(MC, "root_command", shape)
        assert m.stage("d", "o", {}, "w.iso", run) == (str(out), "d")
        assert m.stage("d", "o", {}, "w.iso", run) == (str(out), "d")       # there already: not built again
        out.unlink()
    assert ran == [["build", str(out)]] * 2
    monkeypatch.setattr(MC, "root_command", lambda a: a)
    with pytest.raises(SOG.Cannot, match="no key"):
        m.stage("d", "o", {}, "w.iso", lambda argv: (1, "x\nrefused: no key\n"))


def test_the_big_lebowski_takes_a_sound_but_no_picture_or_clip():
    """Its screen program draws a mode's text only: a file it would leave out is refused, not "playing now"."""
    from pinball_decryptor.plugins import proc_modes
    cm = proc_modes.maker("dp")
    port = cm.mk().load_port("big_lebowski-1.15")
    maker = SOG._Proc("dp")
    assert maker.exts(port, "sound_file")
    assert not maker.exts(port, "picture_file") and not maker.exts(port, "video_file")
    why = cm.mk().ms().check_value("picture_file", "a.png", port)
    assert "Big Lebowski" in why and "only text" in why
    assert {"picture", "video", "picture_at", "video_at", "video_loop"} <= cm.screen_keys_out(port)


def test_dutch_pinball_asks_for_the_disk_image_first():
    emu = types.SimpleNamespace(img_path=lambda: "")
    assert SOG.MAKERS["dp"].needs(emu) == SOG.NO_DISK
    assert SOG.MAKERS["ap"].needs(emu) == ""
    emu.img_path = lambda: "tbl.img"
    assert SOG.MAKERS["dp"].needs(emu) == ""


# -- the run ---------------------------------------------------------------------------------------
class _Emu(WOG.OverGameMixin):
    def __init__(self, up=False, own=False, boots=True, plays_after=1, loads=True):
        self._busy, self._last_up = False, up
        self.boots, self.plays_after, self.loads = boots, plays_after, loads
        self.state, self.said, self.did = {}, [], []
        self._see_init()
        self._see_own = own

    def set(self, see=None):
        self.state = see or {}
        self.said.append(self.state.get("text"))

    def _post(self, fn, *a):
        fn(*a)

    def _log(self, *a):
        pass

    def _stop_async(self):
        self.did.append("stop")
        self._last_up = False

    def _see_rig(self, maker, act, *args):
        if act == "log":
            started = self.did.count("plunge") >= self.plays_after
            return "@@loaded %d\n@@started %d\n" % (self.loads, started)
        self.did.append(act)
        return ""

    def click(self):
        self._see_token += 1
        self._see_work(self._see_token, self._see_run, _RUN, SIG.AUDIO, "audio/horn.wav", "proj", "horn.wav")
        return self.state["text"]


class _Run:
    key, missing, says_sound, says_clip = "bof", "", False, False

    def needs(self, emu):
        return self.missing

    def launch(self, emu, source, staged):
        emu.did.append(("launch", source, staged))
        emu._see_rig_starting()
        emu._busy = True
        booting.append(emu)


_RUN = _Run()
booting = []


def _sleep(secs):
    """The game comes up while the worker waits."""
    while booting:
        emu = booting.pop()
        emu._busy, emu._last_up = False, emu.boots


@pytest.fixture
def quick(monkeypatch):
    for n in ("PRESS_S", "PLUNGE_S"):
        monkeypatch.setattr(WOG, n, 0)
    monkeypatch.setattr(WOG, "TRIES_S", 0.5)
    monkeypatch.setattr(_RUN, "missing", "", raising=False)
    monkeypatch.setattr(WOG.time, "sleep", _sleep)

    def plan(key, project, kind, rel):
        p = SOG.Plan(kind, rel, "horn")
        p.source, p.targets = "g.fun", [SIG.Target(SIG.OVER_GAME, "horn")]
        return p
    monkeypatch.setattr(SOG, "plan", plan)
    monkeypatch.setattr(SOG, "prepare", lambda p, src, base: ("HORN AB", "pad"))


def test_one_click_starts_the_game_and_a_ball(quick):
    e = _Emu()
    assert e.click() == "horn is playing now, over the game."
    assert e.did == [("launch", "g.fun", "pad"), "press", "plunge"] and not e.state["busy"]
    assert e._see_own


def test_a_picture_ticked_for_sharpening_goes_on_sharpened(quick, monkeypatch):
    from pinball_decryptor.core import sharpen
    monkeypatch.setattr(sharpen, "ready", lambda: True)
    job = types.SimpleNamespace(done=lambda: False, run=lambda cancel: "sharp.png")
    svc = types.SimpleNamespace(_sh_blocked=lambda rel: "", _sh_entry=lambda rel, look: ("t", job, None, None))
    used = []
    monkeypatch.setattr(SOG, "prepare", lambda p, src, base: used.append(src) or ("HORN AB", "pad"))

    def click(sharp):
        e = _Emu()
        e._see_token += 1
        e._see_work(e._see_token, e._see_run, _RUN, SIG.IMAGE, "images/b.png", "proj", "b.png", sharp)
    click(svc)
    click(None)
    job.run = lambda cancel: 1 / 0          # it can't be made: the plain file, as in a build
    click(svc)
    svc._sh_blocked = lambda rel: "goes on as it is"
    click(svc)
    assert used == ["sharp.png", "b.png", "b.png", "b.png"]


def test_its_own_run_is_started_again_and_the_users_is_left_alone(quick):
    e = _Emu(up=True, own=True)
    e.click()
    assert e.did[:2] == ["stop", ("launch", "g.fun", "pad")] and WOG.TEXT_RESTARTING % "horn" in e.said
    e = _Emu(up=True)
    assert e.click() == WOG.TEXT_USER_RUN and not e.did
    e = _Emu()
    e._busy = True
    assert e.click() == WOG.TEXT_BUSY and not e.did


def test_a_run_the_user_starts_later_is_theirs():
    e = _Emu(own=True)
    e._see_rig_starting()
    assert not e._see_own


def test_a_tab_that_lacks_a_file_says_so_and_starts_nothing(quick):
    _RUN.missing = SOG.NO_DISK
    e = _Emu()
    assert e.click() == SOG.NO_DISK and not e.did


def test_a_missed_ball_is_tried_again_and_giving_up_says_why(quick):
    e = _Emu(plays_after=3)
    assert "playing now" in e.click() and e.did.count("plunge") == 3
    assert _Emu(plays_after=10 ** 9).click() == WOG.TEXT_NO_BALL % "horn"
    assert _Emu(loads=False, plays_after=10 ** 9).click() == WOG.TEXT_NO_RUNTIME % "horn"


# -- every maker has all of it ---------------------------------------------------------------------
@pytest.mark.parametrize("key", MAKERS)
def test_the_makers_tab_has_the_run_and_the_card(key):
    import importlib
    if key == "spike3":                 # the Stern tab's own card, with the run in a class beside it
        mfr = types.SimpleNamespace(key="stern", _era="spike3")
        assert WOG.adapter(mfr) is SOG.MAKERS[key] and WSG.service_of(mfr) == "emulate"
        assert "spike3) s3 plunge" in _read("tools", "see_over_game.sh")
        return
    mod = importlib.import_module("pinball_decryptor.webui.tabs.emulate_%s" % key)
    tab = [c for c in vars(mod).values() if isinstance(c, type) and issubclass(c, WOG.OverGameMixin)
           and c.__module__ == mod.__name__]
    assert tab, "no tab class with OverGameMixin"
    text = _read("pinball_decryptor", "webui", "tabs", "emulate_%s.py" % key)
    assert "self._see_rig_starting()" in text.split("def _start_async", 1)[1].split("\n    def ", 1)[0]
    assert "SeeInGame" in _read("pinball_decryptor", "webui", "static", "js", "tabs", "emulate_%s.js" % key)
    mfr = types.SimpleNamespace(key=key)
    assert WOG.adapter(mfr) is SOG.MAKERS[key] and WSG.service_of(mfr) == SOG.MAKERS[key].service


# -- Spike 3 ---------------------------------------------------------------------------------------
class _SternTab:
    """The Stern Emulate tab as the Spike 3 run sees it."""

    def __init__(self, accepts=True):
        self.window = types.SimpleNamespace(current_mfr=types.SimpleNamespace(key="stern", _era="spike3"))
        self._starting = self._stopping = self._last_up = False
        self._preparing, self._s3_slot, self.accepts, self.begun = None, None, accepts, []
        self._s3_foot, self.launcher = None, False

    def _launched(self):
        return self._starting or self.launcher

    def _see_call(self, fn, *a):
        return fn(*a)

    def _see_picks(self):
        return {(SIG.AUDIO, "audio/horn.wav"): "D:/new.wav"}

    def _see_begin(self, name, *args, run=None):
        self.begun.append((name, args, run))
        return True


def test_a_spike3_click_runs_on_the_stern_tab_with_the_picked_file():
    tab = _SternTab()
    see = WOG.Spike3Run(tab)
    assert see.see_asset(SIG.AUDIO, "audio/horn.wav", "proj")
    (name, args, run), = tab.begun
    assert name == "horn" and args[0] is SOG.MAKERS["spike3"] and args[-2:] == ("D:/new.wav", None) and run == see._see_run


def test_a_spike3_run_is_its_own_until_the_user_starts_one():
    tab = _SternTab()
    see = WOG.Spike3Run(tab)

    def launch(emu, source, staged):
        see._see_rig_starting()          # the tab's start() says so
        emu._starting = True
        return True
    assert see._see_state() == "idle"
    assert see._see_launch(types.SimpleNamespace(launch=launch), "card", "folder") and see._see_state() == "busy"
    tab._starting, tab._last_up = False, True
    assert see._see_state() == "own"
    see._see_rig_starting()
    assert see._see_state() == "user"


def test_a_spike3_game_is_up_once_its_launcher_says_it_runs():
    tab = _SternTab()
    see = WOG.Spike3Run(tab)
    tab.launcher = True
    for up in (True, False, True):               # the tab's count comes and goes while the card is unpacked
        tab._last_up, tab._s3_foot = up, ("copy", 40, "Preparing the Spike 3 card")
        assert see._busy and not see._last_up
    tab._s3_foot = ("run", 100, "Running")
    for tab._last_up in (True, False):
        assert see._last_up and not see._busy
    tab.launcher, tab._s3_foot = False, None
    assert not see._last_up and not see._busy
    tab._last_up = True                          # a run left by an earlier start of the app
    assert see._see_state() == "user"


def test_a_spike3_run_asks_its_own_slot(monkeypatch):
    from pinball_decryptor.webui import emulate_core
    monkeypatch.setattr(emulate_core, "_s3_argv", lambda *a: list(a))
    asked = []
    monkeypatch.setattr(WOG.subprocess, "run", lambda argv, **k: asked.append(argv) or types.SimpleNamespace(
        stdout=b"@@loaded 1\n@@started 2\n"))
    tab = _SternTab()
    see = WOG.Spike3Run(tab)
    m = SOG.MAKERS["spike3"]
    assert see._see_log(m, "SEE AB") == (False, False) and not asked        # no run yet
    tab._s3_slot = 4
    assert see._see_log(m, "SEE AB") == (True, True) and asked == [["--see", 4, "log", "SEE AB"]]


def test_a_spike3_project_has_one_mode_and_names_the_same_card(tmp_path):
    pytest.importorskip("numpy")
    m = SOG.MAKERS["spike3"]
    mp = m.cm()
    label = mp.profile_for_card("fallout_le", "0.83.0", arch="a64").key
    project, d = tmp_path / "project", tmp_path / "see"
    project.mkdir(), d.mkdir()
    (project / ".extract_source.json").write_text(
        '{"input_path": "D:/x.raw", "input_name": "x.raw", "size": 5, "mtime": 6}')
    for kind, fn, want in ((SIG.AUDIO, "a.wav", "sound_start"), (SIG.IMAGE, "a.png", "screen_art"),
                           (SIG.VIDEO, "a.mp4", "clip_file")):
        (d / fn).write_bytes(b"x")
        m.write(str(d), "SEE AB", types.SimpleNamespace(kind=kind, label=label, project=str(project)), fn, 9)
        spec = mp.load(os.path.join(mp.mode_folder(str(d), m.SLUG), mp.MODE_FILE))
        assert (spec.name, spec.starts_on, getattr(spec, want)) == ("SEE AB", "event ball_start", fn)
        assert os.path.isfile(os.path.join(mp.mode_folder(str(d), m.SLUG), fn))
    assert "x.raw" in (d / ".extract_source.json").read_text()


def test_the_other_makers_have_no_adapter():
    for key in ("stern", "cgc", "williams", "tpf", ""):
        assert WOG.adapter(types.SimpleNamespace(key=key)) is None


def test_the_rig_helper_ships_on_every_system():
    assert "see_over_game.sh" in _read("installer", "pinball_decryptor.iss")
    for n in ("build_linux.sh", "build_macos.sh"):
        assert "see_over_game.sh" in _read("installer", n)


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="the rig's own shell")
def test_the_helper_counts_this_modes_starts_only(tmp_path):
    log = tmp_path / "rig3" / "pad" / "pad_modes.log"
    log.parent.mkdir(parents=True)

    def read(name):
        r = subprocess.run(["bash", os.path.join(ROOT, "tools", "see_over_game.sh"), "bof", "log", name],
                           env=dict(os.environ, BOF_ROOT=str(tmp_path), PAD_SLOT="3"), capture_output=True, text=True)
        return r.stdout.split()
    assert read("HORN AB") == ["@@loaded", "0", "@@started", "0", "@@sound", "0", "@@clip", "0"]
    log.write_text("mode HORN AB: started\nmode HORN XY: started\nHORN AB: ended\n")
    assert read("HORN AB") == ["@@loaded", "1", "@@started", "1", "@@sound", "0", "@@clip", "0"]
    assert read("RN AB") == ["@@loaded", "1", "@@started", "0", "@@sound", "0", "@@clip", "0"]


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="the rig's own shell")
def test_the_helper_counts_the_sound_after_this_modes_start(tmp_path):
    log = tmp_path / "rig3" / "pad" / "pad_modes.log"
    log.parent.mkdir(parents=True)

    def sound(text):
        log.write_text(text)
        r = subprocess.run(["bash", os.path.join(ROOT, "tools", "see_over_game.sh"), "bof", "log", "HORN AB"],
                           env=dict(os.environ, BOF_ROOT=str(tmp_path), PAD_SLOT="3"), capture_output=True, text=True)
        return re.search(r"@@sound (\d+)", r.stdout).group(1)
    played = "own sound: start call 12 played (its own record, swapped in)\n"
    assert sound(played + "HORN AB started\n") == "0"
    assert sound("HORN AB started\nown sound: start call 12 not played: the game is busy\n") == "0"
    assert sound("HORN AB started\n" + played) == "1"


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="the rig's own shell")
def test_the_helper_counts_the_clip_this_mode_ends_with(tmp_path):
    log = tmp_path / "rig3" / "pad" / "pad_modes.log"
    log.parent.mkdir(parents=True)

    def clip(text):
        log.write_text(text)
        r = subprocess.run(["bash", os.path.join(ROOT, "tools", "see_over_game.sh"), "bof", "log", "HORN AB"],
                           env=dict(os.environ, BOF_ROOT=str(tmp_path), PAD_SLOT="3"), capture_output=True, text=True)
        return re.search(r"@@clip (\d+)", r.stdout).group(1)
    played = '[mode] clip "PadMode_see_Clip" played (mode end)\n'
    assert clip(played + "[mode] HORN AB START (event ball_start)\n") == "0"
    assert clip("[mode] HORN AB START (event ball_start)\n") == "0"
    assert clip("[mode] HORN AB START (event ball_start)\n" + played) == "1"


def test_a_mode_that_started_without_its_clip_is_not_called_playing(quick, monkeypatch):
    monkeypatch.setattr(WOG, "SOUND_S", 0)
    monkeypatch.setattr(_RUN, "says_clip", True, raising=False)
    audio = SOG.plan

    def plan(*a):
        p = audio(*a)
        p.kind = SIG.VIDEO
        return p
    monkeypatch.setattr(SOG, "plan", plan)
    assert _Emu().click() == WOG.TEXT_NO_CLIP % "horn"
    e = _Emu()
    rig = e._see_rig
    e._see_rig = lambda m, act, *a: rig(m, act, *a) + ("@@clip 1\n" if act == "log" else "")
    assert e.click() == "horn is playing now, over the game."


def test_a_spike3_clip_plays_a_few_seconds_into_the_ball(tmp_path):
    """Pokemon starts a clip of its own right after the ball starts, over one that started with the ball."""
    pytest.importorskip("numpy")
    m = SOG.MAKERS["spike3"]
    mp = m.cm()
    label = mp.profile_for_card("fallout_le", "0.83.0", arch="a64").key
    project, d = tmp_path / "project", tmp_path / "see"
    project.mkdir(), d.mkdir()
    (d / "a.mp4").write_bytes(b"x")
    m.write(str(d), "SEE AB", types.SimpleNamespace(kind=SIG.VIDEO, label=label, project=str(project)), "a.mp4", 15)
    spec = mp.load(os.path.join(mp.mode_folder(str(d), m.SLUG), mp.MODE_FILE))
    assert (spec.clip_when, spec.seconds, spec.screen) == ("end", m.CLIP_AFTER_S, False)


# -- a Spike 3 game's own calls carry the sound ------------------------------------------------------
def test_a_mode_that_started_without_its_sound_is_not_called_playing(quick, monkeypatch):
    monkeypatch.setattr(WOG, "SOUND_S", 0)
    monkeypatch.setattr(_RUN, "says_sound", True, raising=False)
    assert _Emu().click() == WOG.TEXT_NO_SOUND % "horn"
    e = _Emu()
    rig = e._see_rig
    e._see_rig = lambda m, act, *a: rig(m, act, *a) + ("@@sound 1\n" if act == "log" else "")
    assert e.click() == "horn is playing now, over the game."


def test_a_spike3_sound_says_any_call_may_carry_it(tmp_path):
    pytest.importorskip("numpy")
    from pinball_decryptor.plugins.stern import spike3_modes as S3
    m = SOG.MAKERS["spike3"]
    label = m.cm().profile_for_card("fallout_le", "0.83.0", arch="a64").key
    project = tmp_path / "project"
    project.mkdir()
    (project / ".extract_source.json").write_text('{"input_path": "D:/x.raw", "input_name": "x.raw"}')
    for kind, fn in ((SIG.AUDIO, "a.wav"), (SIG.IMAGE, "a.png")):
        d = tmp_path / fn[-3:]
        d.mkdir()
        (d / fn).write_bytes(b"x")
        m.write(str(d), "SEE AB", types.SimpleNamespace(kind=kind, label=label, project=str(project)), fn, 9)
        assert (d / S3.ANY_CALL).exists() == (kind == SIG.AUDIO)


def test_the_borrowed_calls_are_the_loud_ones_first(tmp_path, monkeypatch):
    pytest.importorskip("numpy")
    from pinball_decryptor.plugins.stern import mode_sounds as MS
    from pinball_decryptor.plugins.stern import spike3_modes as S3
    rec = [types.SimpleNamespace(channels=c, frames=n) for c, n in
           ((1, 10), (1, 900), (1, 50), (2, 800), (1, 700), (1, 600))]
    img = types.SimpleNamespace(records=rec, count=len(rec))
    #      request 0 is never used; 6 plays two sounds; 7 and 8 play the same record
    lists = [[9], [0], [1], [2], [3], [], [0, 9], [4], [5]]
    parts = {0: [0], 1: [1], 2: [2], 3: [3], 4: [4], 5: [4], 9: [5]}
    levels = {0: 5, 1: 80, 2: 5, 3: 0, 4: 0, 5: 0}
    monkeypatch.setattr(S3, "_carrier_tables", lambda r, g: ("x", img, None, lists, parts, levels))
    known, new = (types.SimpleNamespace(key=k) for k in (next(iter(MS.TITLES_A64)), "nothing_measured"))
    assert S3.any_call(str(tmp_path), None, b"", new) is None               # an ordinary project borrows nothing
    (tmp_path / S3.ANY_CALL).write_text("")
    c = S3.any_call(str(tmp_path), None, b"", new)
    assert c.swap and not c.music
    # the loud mono one, then the loud stereo one, and the quiet one last though it is the longest
    assert list(c.calls) == [3, 4, 2]
    monkeypatch.setattr(MS, "profile_carriers", lambda k: "measured")
    assert S3.any_call(str(tmp_path), None, b"", known) is None
