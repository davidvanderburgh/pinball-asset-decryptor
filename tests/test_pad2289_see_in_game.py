"""PAD-2289: See it in the game - from a sound, clip or picture to the running game playing it."""
import os
import subprocess
import sys
import threading
import types

import pytest

from pinball_decryptor.core import see_in_game as SIG
from pinball_decryptor.plugins.stern import clip_modes as CM
from pinball_decryptor.plugins.stern import clip_sounds as CS
from pinball_decryptor.plugins.stern import engine
from pinball_decryptor.plugins.stern import see_in_game as SSG
from pinball_decryptor.webui import see_in_game as WSG

HERE = os.path.dirname(os.path.abspath(__file__))
TRYIT = os.path.join(HERE, "..", "tools", "spike2_emu", "modes", "tryit.sh")

STARTS = [{"value": "rule 7", "route": "rule", "n": 7, "label": "Battle Mystique"},
          {"value": "go 3", "route": "go", "n": 3, "label": "Agony"},
          {"value": "wizard 3", "route": "wizard", "n": 3, "label": "Planet X Multiball"}]


def _clips(**kw):
    labels = kw.pop("labels", {})
    base = dict(name_of={}, twin_of={}, scene_of={}, sound_reading=types.SimpleNamespace(modes={}),
                reading=types.SimpleNamespace(label=lambda c: labels.get(c, "")), modes_of_rel=lambda rel: [])
    base.update(kw)
    return types.SimpleNamespace(**base)


# -- the joins ----------------------------------------------------------------
@pytest.mark.parametrize("cls,label,start", [
    ("cbattle_mystique", "", "rule 7"),
    ("cagony_mode", "", "go 3"),
    ("cmode_agony", "", "go 3"),
    ("cpx", "Planet X Multiball", "wizard 3"),
    ("cother", "", None),
])
def test_a_mode_class_is_matched_to_a_start_by_name(cls, label, start):
    got = [m["value"] for m in SSG.starts_for([cls], STARTS, lambda _c: label)]
    assert got == ([start] if start else [])


def test_two_classes_of_one_mode_start_it_once():
    assert len(SSG.starts_for(["cagony", "cagony_mode"], STARTS, lambda _c: "")) == 1


def _sounds(monkeypatch, uses, reqs=None, keys=None):
    monkeypatch.setattr(CS, "sound_uses", lambda p: uses)
    monkeypatch.setattr(CS, "sound_uses_why", lambda p: "no list")
    monkeypatch.setattr(CS, "read_requests", lambda p: reqs or {})
    monkeypatch.setattr(CS, "read_keys", lambda p: keys or {})


def test_sound_goes_to_its_mode_then_to_the_request_itself(monkeypatch):
    _sounds(monkeypatch, {31: [(500, "Roar")]}, {500: {"idx": (31,)}}, {"00112233aabbccdd": 31})
    clips = _clips(sound_reading=types.SimpleNamespace(modes={"cagony_mode": [[500, 1, 1]], "cother": [[500, 1, 1]]}))
    plan = SSG.plan_sound("p", "audio/idx0031.wav", clips, STARTS)
    assert plan.name == "Roar"
    assert [(t.how, t.args) for t in plan.targets] == [
        (SIG.MODE, ("go", "3")), (SIG.DIRECT, ("sound", "500", "00112233aabbccdd"))]


def test_sound_without_a_reading_is_still_asked_for(monkeypatch):
    _sounds(monkeypatch, {31: [(9, ""), (500, "")]}, {9: {"idx": (30,)}, 500: {"idx": (31,)}})
    plan = SSG.plan_sound("p", "audio/idx0031.wav", None, STARTS)
    assert [t.args for t in plan.targets] == [("sound", "500")]      # the request that starts with it first


def test_sound_nothing_asks_for_says_so(monkeypatch):
    _sounds(monkeypatch, {})
    plan = SSG.plan_sound("p", "audio/idx0031.wav", None, STARTS)
    assert not plan.targets and plan.why == SSG.WHY_SOUND
    _sounds(monkeypatch, None)
    assert SSG.plan_sound("p", "audio/idx0031.wav", None, STARTS).why == "no list"


def test_clip_goes_to_its_mode_then_to_the_clip_itself(monkeypatch):
    monkeypatch.setattr(CM, "records", lambda p: [])
    clips = _clips(name_of={"video/a.mp4": "agony_loop"}, modes_of_rel=lambda rel: ["cagony_mode"])
    plan = SSG.plan_clip("p", "video/a.mp4", clips, STARTS)
    assert [(t.how, t.args) for t in plan.targets] == [(SIG.MODE, ("go", "3")), (SIG.DIRECT, ("clip", "agony_loop"))]
    monkeypatch.setattr(CM, "records", lambda p: [{"rel": "video/copy.mp4", "name": "x1", "mode": "cbattle_mystique"}])
    plan = SSG.plan_clip("p", "video/copy.mp4", clips, STARTS)       # a mode's own copy: that mode only
    assert [t.args for t in plan.targets] == [("rule", "7"), ("clip", "x1")]


def test_clip_with_no_name_goes_with_its_scene(monkeypatch):
    monkeypatch.setattr(CM, "records", lambda p: [])
    monkeypatch.setattr(engine, "program_mode_scenes", lambda p: {"cagony_mode": ["agony/total"]})
    clips = _clips(scene_of={"video/s.mp4": "/g/scenes/agony/total"})
    assert [t.args for t in SSG.plan_clip("p", "video/s.mp4", clips, STARTS).targets] == [("go", "3")]
    plan = SSG.plan_clip("p", "video/none.mp4", clips, STARTS)
    assert not plan.targets and plan.why == SSG.WHY_CLIP


def _picture_project(tmp_path):
    tex = tmp_path / "images" / "scene_textures"
    tex.mkdir(parents=True)
    (tex / "radium_images.txt").write_text(
        "radium_images/a.png\t/g/scenes/agony/total/scene.assets/0.radium\t1\n"
        "radium_images/b.png\t/g/scenes/other/scene.assets/0.radium\t1\n", encoding="utf-8")
    return str(tmp_path)


def test_picture_goes_to_the_mode_that_names_its_scene(monkeypatch, tmp_path):
    project = _picture_project(tmp_path)
    monkeypatch.setattr(engine, "program_mode_scenes",
                        lambda p: {"cagony_mode": ["agony/total"], "cstrange": ["scenes/other"]})
    rel = "scene_textures/radium_images/a.png"
    scenes = SSG.picture_scenes(project, rel)
    if not scenes:                                       # the lists name the file from their own folder
        rel = "images/radium_images/a.png"
        scenes = SSG.picture_scenes(project, rel)
    assert scenes == ["/g/scenes/agony/total"]
    plan = SSG.plan_picture(project, rel, _clips(), STARTS)
    assert [(t.how, t.args) for t in plan.targets] == [(SIG.MODE, ("go", "3"))]
    # a picture has no direct way: a mode the app cannot start is named, an unknown one is not guessed
    other = SSG.plan_picture(project, rel.replace("a.png", "b.png"), _clips(labels={"cstrange": "Strange"}), STARTS)
    assert not other.targets and "Strange" in other.why
    assert SSG.plan_picture(project, rel.replace("a.png", "c.png"), _clips(), STARTS).why == SSG.WHY_PICTURE


def test_a_screen_of_one_modes_own_comes_before_a_shared_one(monkeypatch):
    monkeypatch.setattr(engine, "program_mode_scenes", lambda p: {
        "cagony_mode": ["hud/score"], "cbattle_mystique": ["hud/score", "mystique/intro"]})
    plan = SSG._scene_plan(SIG.Plan(SIG.IMAGE, "r", "n"), "p", ["/s/hud/score", "/s/mystique/intro"], STARTS,
                           lambda c: "", "")
    assert [t.label for t in plan.targets] == ["Battle Mystique", "Agony"] and plan.scene == "intro"


def test_resolve_without_the_card_or_a_port(monkeypatch):
    monkeypatch.setattr(SSG, "card_of", lambda p: "")
    assert SSG.resolve("p", SIG.AUDIO, "audio\\idx1.wav")[1].why == SSG.WHY_NO_CARD


# -- the click's flow, with the rig faked ---------------------------------------
class _Var:
    def __init__(self, v):
        self.v = v

    def get(self):
        return self.v

    def set(self, v):
        self.v = v


class _Emu(WSG.SeeInGameMixin):
    """*answers*: what the runtime says to each startmode, in order; *seen*: whether the run's log
    then shows the asset."""
    def __init__(self, plan, answers=(), seen=(), up=False, card="c.raw"):
        self.plan, self.answers, self.seen = plan, list(answers), list(seen)
        self._last_up, self._starting, self._stopping, self._preparing = up, False, False, None
        self._start_error = self._last_refusal = ""
        self._live_set = None
        self._last_info, self.launcher = {"running": "1"}, False
        self.emulate_card_var, self.emulate_overrides_var = _Var(card if up else ""), _Var(False)
        self.window = types.SimpleNamespace(service=lambda ns: None)
        self.state, self.logs, self.asked, self.started, self.boots = {}, [], [], 0, True
        self._see_init()

    def set(self, **kw):
        self.state.update(kw)

    def _post(self, fn, *a, **kw):
        fn(*a, **kw)

    def _log(self, text, *a):
        self.logs.append(text)

    def _card(self):
        return self.emulate_card_var.get()

    def _launched(self):
        return self.launcher

    def start(self):
        self.started += 1
        self._last_up = self.boots

    def _see_resolve(self, project, kind, rel, cancel):
        return "c.raw", self.plan

    def _gms_tryit(self, *args, timeout=60):
        self.asked.append(args)
        if args[0] == "heard" and args[1] != "end":
            return True, "HIT start a mode: x plays the recording asked for" if self.seen and self.seen.pop(0) else ""
        return True, "@@modelog 10" if args[0] == "startmode" else ""

    def _gms_answer(self, since, wait_s, want=None):
        return self.answers.pop(0)

    def click(self, edited=False, repicked=False):
        self._see_token += 1
        self._see_work(self._see_token, self._see_run, self.plan.kind, self.plan.rel, "proj", edited, repicked)
        return self.state["see"]["text"]


MODE = SIG.Target(SIG.MODE, "Agony", ("go", "3"))
DIRECT = SIG.Target(SIG.DIRECT, "Roar", ("sound", "500"))
OK = ("started", "start a mode: started")


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(WSG.time, "sleep", lambda s: None)
    monkeypatch.setattr(WSG, "MODE_SEEN_S", 0.0)
    monkeypatch.setattr(SSG, "heard_reader", lambda *a: lambda out: "HIT" in out)
    monkeypatch.setattr(WSG, "DIRECT_SEEN_S", 0.0)


def _plan(kind=SIG.AUDIO, targets=(MODE, DIRECT), why=""):
    return SIG.Plan(kind, "audio/idx0031.wav", "Roar", list(targets), why)


def test_one_click_from_cold_starts_the_run_with_the_edits():
    emu = _Emu(_plan(), [OK], [True])
    assert emu.click() == "Roar is playing now, in Agony."
    assert emu.started == 1 and emu._card() == "c.raw" and emu.emulate_overrides_var.get() is True
    assert emu.state["see"]["busy"] is False


def test_a_mode_that_does_not_play_it_is_followed_by_the_sound_itself():
    emu = _Emu(_plan(), [OK, OK], [False, True])
    assert emu.click() == "Roar is playing now, over the game."
    assert [a[1:] for a in emu.asked if a[0] == "startmode"] == [("go", "3"), ("sound", "500")]


def test_a_game_still_booting_is_coined_again_and_the_mode_is_not_given_up():
    late = ("refused", "start a mode: Agony not started - no game was put in play")
    emu = _Emu(_plan(), [("waiting", ""), ("", ""), late, ("waiting", ""), OK], [True])
    assert emu.click() == "Roar is playing now, in Agony."
    assert [a[0] for a in emu.asked if a[0] != "heard"] == ["startmode", "game", "game", "startmode", "game"]


def test_a_refused_mode_is_followed_by_the_sound_itself():
    emu = _Emu(_plan(), [("refused", "start a mode: Agony not started - not now"), OK], [True])
    assert emu.click().endswith("over the game.")


def test_a_game_is_put_in_play_when_none_is():
    emu = _Emu(_plan(), [("waiting", "waits"), OK], [True])
    emu.click()
    assert ("game",) in emu.asked


def test_the_mode_is_seen_while_the_ball_is_still_being_plunged(monkeypatch):
    """The plunge command can outlast the mode's clip: waiting for it said "is playing now" once it was over."""
    plunging, over = threading.Event(), []

    class Slow(_Emu):
        def _gms_tryit(self, *args, timeout=60):
            if args[0] == "game":
                over.append(plunging.wait(20))
            return super()._gms_tryit(*args, timeout=timeout)

    monkeypatch.setattr(WSG, "COIN_POLL_S", 0.01)
    emu = Slow(_plan(), [("waiting", ""), ("", ""), OK], [True])
    try:
        assert emu.click() == "Roar is playing now, in Agony."
        assert not over                                    # told with the plunge still going
    finally:
        plunging.set()


def test_a_picture_is_done_when_its_mode_started():
    assert "one of this mode's screens" in _Emu(_plan(SIG.IMAGE, [MODE]), [OK]).click()


def test_nothing_plays_it_starts_nothing():
    emu = _Emu(_plan(targets=(), why="Nobody knows."))
    assert emu.click() == "Nobody knows." and emu.started == 0


def test_a_run_of_another_card_is_left_alone():
    emu = _Emu(_plan(), up=True, card="other.raw")
    assert emu.click() == WSG.TEXT_OTHER_CARD and not emu.asked and emu.started == 0


def test_a_run_that_lacks_the_last_edits_says_so(monkeypatch):
    emu = _Emu(_plan(), [OK], [True], up=True)
    monkeypatch.setattr(emu, "_see_stale", lambda p: False)
    assert "last edits" not in emu.click(edited=True)
    emu.answers, emu.seen = [OK], [True]
    assert "Stop it and click again to include them" in emu.click(edited=True, repicked=True)
    emu.answers, emu.seen = [OK], [True]
    assert "last edits" not in emu.click(edited=False, repicked=True)   # nothing of this asset to miss
    assert emu.started == 0


def test_a_start_that_fails_gives_its_reason():
    emu = _Emu(_plan())
    emu.boots = False
    emu.start = lambda: setattr(emu, "_last_refusal", "No checksums in this project.")
    assert emu.click() == "No checksums in this project."


def test_nothing_is_asked_of_the_game_while_its_card_is_still_being_copied(monkeypatch):
    emu = _Emu(_plan(), [OK], [True])
    emu._last_info, waits = {"running": "0"}, []

    def sleep(s):                                # the tab is up, and the count of its parts drops out once
        waits.append(emu.asked[:])
        emu._last_up, emu.launcher = len(waits) != 3, True
        if len(waits) == 9:
            emu._last_info = {"running": "1"}
    monkeypatch.setattr(WSG.time, "sleep", sleep)
    emu.click()
    assert len(waits) >= 9 and not any(waits[:9]) and [a[0] for a in emu.asked].count("startmode") == 1


def test_cancel_ends_the_wait():
    emu = _Emu(_plan(), [OK], [False])
    emu._gms_answer = lambda *a, **k: (emu.see_dismiss(), OK)[1]
    emu._see_token += 1
    emu._see_work(emu._see_token, emu._see_run, SIG.AUDIO, "r", "proj", False)
    assert emu.state["see"] is None


def test_picks_since_the_start_are_noticed():
    emu = _Emu(_plan())
    tabs = {"audio": types.SimpleNamespace(_assign={"a.wav": "x.wav"}),
            "images": types.SimpleNamespace(_assignments={"b.png": "y.png"})}
    emu.window = types.SimpleNamespace(service=tabs.get)
    emu._see_started()
    assert emu._see_ran == {("audio", "a.wav"): "x.wav", ("image", "b.png"): "y.png"}
    tabs["audio"]._assign["a.wav"] = "z.wav"
    assert emu._see_picks()[("audio", "a.wav")] != emu._see_ran[("audio", "a.wav")]
    tabs["images"]._sharp = {"b.png", "gone.png"}       # ticked after the start: the game has the plain one
    new = set(emu._see_picks()) - set(emu._see_ran)
    assert new == {("image", "b.png", "sharpen")}


# -- the menus ------------------------------------------------------------------
def _window(key="stern", era="spike2"):
    return types.SimpleNamespace(current_mfr=types.SimpleNamespace(key=key, _era=era), service=lambda ns: object())


def test_menu_entry_only_where_the_game_can_be_asked():
    assert WSG.menu_entry(_window())["label"] == "See it in the game"
    assert WSG.menu_entry(_window(era="spike1")) is None
    assert WSG.menu_entry(_window(key="pinheck", era="")) is None


@pytest.mark.parametrize("tab,call", [("audio", '"action": "see_game"'), ("images", '"act": "see_game"'),
                                      ("video", '"see": see_in_game.menu_entry')])
def test_every_asset_tab_has_the_entry(tab, call):
    base = os.path.join(HERE, "..", "pinball_decryptor", "webui")
    with open(os.path.join(base, "tabs", tab + ".py"), encoding="utf-8") as f:
        text = f.read()
    assert call in text and "see_in_game.go(self.window" in text


# -- the rig script and the cache ------------------------------------------------
@pytest.mark.skipif(sys.platform == "win32", reason="runs the rig's shell script")
@pytest.mark.parametrize("args,ok", [
    (("sound", "500"), True), (("sound", "500", "00112233aabbccdd"), True), (("clip", "Agony_Loop 2"), True),
    (("sound", "x"), False), (("sound", "5", "12"), False), (("clip", "a;b"), False), (("clip", ""), False),
    (("rule", "7", "00112233aabbccdd"), False), (("other", "1"), False)])
def test_startmode_takes_only_plain_requests(tmp_path, args, ok):
    env = dict(os.environ, PAD_ROOT=str(tmp_path), DUMP=str(tmp_path))
    r = subprocess.run(["bash", TRYIT, "startmode", *args], capture_output=True, text=True, env=env, timeout=60)
    said = r.stdout + r.stderr
    if ok:
        assert "@@modelog" in said, said
    else:
        assert r.returncode != 0 and "@@modelog" not in said, said


def test_a_clip_reading_is_kept_per_set_of_scene_folders(tmp_path):
    card = tmp_path / "c.raw"
    card.write_bytes(b"x")
    a, b = CM._cache_path(str(card), ()), CM._cache_path(str(card), ("/g/scenes/a",))
    assert a != b and a == CM._cache_path(str(card), ())


_heard_reader = SSG.heard_reader


def _heard_project(tmp_path, monkeypatch, keys=True):
    from pinball_decryptor.plugins.stern import clip_seen, emulator_log

    class Names:
        def __init__(self, project):
            pass

        def has_keys(self):
            return keys

        def idx_of_key(self, key):
            return {"e08831aa00000209": 1}.get(key)

        def rel_of(self, idx):
            return {1: "audio/a.wav"}.get(idx, "")

        def sound(self, n):
            return "x", ["audio/a.wav", "audio/late.wav"] if int(n) == 1107 else [], [1, 2], 1

    monkeypatch.setattr(emulator_log, "Names", Names)
    monkeypatch.setattr(clip_seen, "project_game", lambda p: "godzilla_le")
    monkeypatch.setattr(clip_seen, "names_of", lambda p, g="": {"./assets/x/0.asset": ["video/a.mp4", "a"]})


PLAYED = ("  115680 [pad] sound 1107 0\n  115682 [pad] sound key e08831aa00000209\n")
STARTED = "  111014 [pad] start a mode: Bridge started (the game's own start, rule 3, player 1)\n"


@pytest.mark.parametrize("keys", [True, False])
def test_a_sound_the_mode_played_is_read_from_the_runs_log(tmp_path, monkeypatch, keys):
    _heard_project(tmp_path, monkeypatch, keys)
    heard = _heard_reader("p", SIG.AUDIO, "audio/a.wav")
    assert heard("@@modelog 9\n" + STARTED + PLAYED + "@@cliplog 0\n")
    assert not heard("@@modelog 9\n" + PLAYED + STARTED + "@@cliplog 0\n")      # before the mode
    assert not _heard_reader("p", SIG.AUDIO, "audio/late.wav")("@@modelog 9\n" + STARTED + PLAYED)


def test_a_clip_the_mode_played_is_read_from_the_video_hosts_log(tmp_path, monkeypatch):
    _heard_project(tmp_path, monkeypatch)
    heard = _heard_reader("p", SIG.VIDEO, "video/a.mp4")
    line = "[padvid  351.24] ch0 serving 1360x768 164 frames (acked 0.8 ms after notice) %s  (30.000 fps)\n"
    assert heard("@@modelog 0\n@@cliplog 9\n" + line % "./assets/x/0.asset")
    assert not heard("@@modelog 0\n@@cliplog 9\n" + line % "./assets/y/0.asset")


@pytest.mark.skipif(os.name == "nt", reason="runs tryit.sh with bash")
def test_heard_reads_both_logs_from_their_offsets(tmp_path):
    root = tmp_path / "root"
    (root / "dump").mkdir(parents=True)
    (root / "dump" / "mode.log").write_text("one\ntwo\n")
    (tmp_path / "padvid.log").write_text("[padvid 1] old serving x\n[padvid 2] noise\n[padvid 3] ch0 serving y\n")
    sh = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu", "modes", "tryit.sh")
    env = dict(os.environ, PAD_HOME=str(tmp_path), PAD_ROOT=str(root), PAD_LOGDIR=str(tmp_path), PAD_SLOT="0",
               PAD_PATHS_SLOT="0")

    def run(*a):
        return subprocess.run(["bash", sh, "heard", *a], env=env, capture_output=True, text=True).stdout
    size = (tmp_path / "padvid.log").stat().st_size
    assert run("end", "end") == "@@modelog 8\n@@cliplog %d\n" % size
    assert run("4", "25") == "@@modelog 8\ntwo\n@@cliplog %d\n[padvid 3] ch0 serving y\n" % size
    assert "old serving" in run("8", "99999")       # a restarted video host's log is shorter


def test_nothing_is_asked_while_the_rig_saves_or_loads_its_boot(monkeypatch):
    """PAD-2281: a request waiting then would be saved with the boot."""
    said, emu = [], _Emu(_plan(), [OK], [True], up=True)
    asks, plain = [], emu._gms_tryit
    monkeypatch.setattr(WSG.time, "sleep", lambda s: None)
    emu.set = lambda see=None: (said.append(see and see["text"]), emu.state.update(see=see))

    def tryit(*args, timeout=60):
        if args[0] == "startmode":
            asks.append(args)
            if len(asks) < 4:
                return False, "@@busy"
        return plain(*args, timeout=timeout)
    emu._gms_tryit = tryit
    assert emu.click() == "Roar is playing now, in Agony."
    assert len(asks) == 4 and WSG.TEXT_BOOTING in said


@pytest.mark.skipif(os.name == "nt", reason="runs tryit.sh with bash")
@pytest.mark.skipif(sys.platform == "darwin", reason="tryit.sh is the rig's (WSL/Linux): it reads /proc")
def test_startmode_is_refused_only_while_the_saved_boot_is_at_work(tmp_path):
    (tmp_path / "root" / "dump").mkdir(parents=True)
    rig = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu")
    env = dict(os.environ, PAD_HOME=str(tmp_path), PAD_ROOT=str(tmp_path / "root"), PAD_LOGDIR=str(tmp_path),
               PAD_SLOT="0", PAD_PATHS_SLOT="0")
    go = tmp_path / "root" / "dump" / "startmode.go"

    def ask():
        return subprocess.run(["bash", os.path.join(rig, "modes", "tryit.sh"), "startmode", "rule", "3"], env=env,
                              capture_output=True, text=True)
    fake = tmp_path / "watch.sh"
    fake.write_text("sleep 60 & wait\n")
    held = subprocess.Popen(["bash", str(fake)], start_new_session=True)
    try:
        (tmp_path / "padwarm.pid").write_text("%d\n" % held.pid)
        r = ask()
        assert r.returncode == 4 and r.stdout == "@@busy\n" and not go.exists()
    finally:
        os.killpg(held.pid, 9)
        held.wait()
    assert ask().returncode == 0 and go.read_text() == "rule 3\n"


def test_a_project_still_being_extracted_starts_nothing(monkeypatch):
    """PAD-2280 lists files the Extract has yet to write."""
    from pinball_decryptor.core import extract_feed
    emu, went = _Emu(_plan(), [OK], [True]), []
    emu.see_asset = lambda *a: went.append(a)
    monkeypatch.setattr(WSG, "_tab", lambda window: ("emulate", emu))
    window = types.SimpleNamespace(select_tab=lambda name: None)
    monkeypatch.setattr(extract_feed, "active_feed", lambda folder: object())
    emu._see_begin = lambda name, run: went.append(run(None, None))
    WSG.go(window, "audio", "a.wav", "proj")
    assert went == [WSG.TEXT_EXTRACTING]
    monkeypatch.setattr(extract_feed, "active_feed", lambda folder: None)
    WSG.go(window, "audio", "a.wav", "proj")
    assert went[1:] == [("audio", "a.wav", "proj", False)]
