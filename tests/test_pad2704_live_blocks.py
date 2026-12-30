"""PAD-2704: a changed Blocks mode goes into the game Try it is running; what cannot says why and starts it again."""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import block_watch as SBW
from pinball_decryptor.plugins.stern import live_blocks as LB
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import mode_tryit as MT

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"
SHOTS = ["Right ramp", "Left ramp"]
needs_arm = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("arm-linux-gnueabihf-gcc")
                               or not shutil.which("bash"),
                               reason="needs arm-linux-gnueabihf-gcc (the PAD-Runtime distro has it)")


def _program(name="Test Mode", points=5000000, **more):
    p = BM.starter(name, SHOTS)
    p["scripts"][3]["do"][0]["points"]["v"] = points
    p.update(more)
    return BM.normalize(p)


def _project(tmp_path, *programs):
    project = tmp_path / "proj"
    project.mkdir(exist_ok=True)
    return str(project), [BM.new_blocks_mode(str(project), p["name"], program=p)[0] for p in programs]


def _why(project, slug, change, built=None):
    """Why the change *change* makes to the mode's program needs a new start."""
    before = LB.snapshot(project, slug)
    p = BM.load(project, slug)
    change(p)
    BM.save(project, slug, p)
    return LB.why_restart(before, LB.snapshot(project, slug), built or [slug])


# ---- what the running game can take ----------------------------------------------------------------
def test_scores_shots_and_variables_go_in_live(tmp_path):
    project, (slug,) = _project(tmp_path, _program())

    def change(p):
        p["scripts"][3]["do"][0]["points"]["v"] = 7000000
        p["vars"].append({"name": "extra", "reset": "game", "shared": True})
        p["scripts"][3]["do"].append({"op": "change", "var": "extra", "by": {"k": "num", "v": 1}})
        p["scripts"].append({"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [{"op": "start_mode"}]})
        p["seconds"] = 45
    assert _why(project, slug, change) == ""


def test_a_screen_needs_the_game_to_start_again(tmp_path):
    project, (slug,) = _project(tmp_path, _program())
    assert _why(project, slug, lambda p: p.update(screen=True)) == "its screen changed"


def test_a_clip_file_that_changed_needs_the_game_to_start_again(tmp_path):
    project, (slug,) = _project(tmp_path, _program())
    before = LB.snapshot(project, slug)
    now = dict(before, files={"boom.mp4": (10, 20)})
    assert LB.why_restart(dict(before, files={"boom.mp4": (9, 19)}), now, [slug]) == "a clip changed"


def test_a_mode_the_game_was_started_without(tmp_path):
    project, (slug,) = _project(tmp_path, _program())
    now = LB.snapshot(project, slug)
    assert "not in the game when it started" in LB.why_restart(None, now, [])
    assert LB.why_restart(now, dict(now, names=["other_mode"]), [slug]).startswith("it uses other_mode")
    assert LB.why_restart(now, dict(now, names=["other_mode"]), [slug, "Other-Mode"]) == ""


def test_the_cards_own_c_says_nothing_of_it(tmp_path):
    """What is added for a live change is compiled only by Try it (PM_LIVE)."""
    project, (slug,) = _project(tmp_path, _program())
    plain = BM.to_c(BM.load(project, slug), slug)
    assert "blk_busy" not in plain and "PM_LIVE" not in plain


# ---- the Modes tab ---------------------------------------------------------------------------------
class _Rig:
    """The rig's answers: every compile works, and the game says *said* of a change it is handed."""

    def __init__(self):
        self.ran, self.said, self.compile_out, self.busy = [], ["ok"], "", False

    def run(self, cmd, **_kw):
        self.ran.append(cmd)
        if "-s" in cmd:
            if self.compile_out:
                return False, self.compile_out
            Path(cmd[cmd.index("-o") + 1]).write_bytes(b"one mode")
            return True, ""
        if ("live" in cmd or "liveready" in cmd) and self.busy:
            return False, "@@busy"
        if "live" in cmd or "livesaid" in cmd:
            return True, "@@live %s\n" % (self.said.pop(0) if len(self.said) > 1 else self.said[0])
        return True, ""

    def lives(self):
        return [c for c in self.ran if "live" in c]


@pytest.fixture
def tab(tmp_path, monkeypatch, preview_modes_on):
    """A live Try it run of two Blocks modes."""
    from pinball_decryptor.webui import modes_liveblocks as WL
    from tests import test_app_run_logic_modes as T
    from tests.webui_harness import web_app

    (tmp_path / "stage").mkdir()
    monkeypatch.setattr(WL, "ASK_S", 0.01)
    project, slugs = _project(tmp_path, _program(), _program("Other Mode"))
    with web_app(tmp_path, mfr="stern") as w:
        T._project(w, Path(project))
        T._no_wsl(monkeypatch)
        svc = T._svc(w)
        rig, up = _Rig(), [True]
        svc._run = rig.run
        svc._linux_path = str
        svc._running_fn, svc._run_id_fn = lambda: up[0], lambda: 7
        svc._emulate_state = lambda: {"up": up[0]}
        svc._watch_follow = lambda *a, **k: None
        svc._live_blocks_begin(project)
        _src, modes = SBW.watched_sources(project, MT.code_mode_sources(project), svc._tryit_base)
        svc._live_blocks_built(str(tmp_path / "base.so"), modes)
        svc._tryit_live = {"project": project, "stage": str(tmp_path / "stage"), "watch": modes, "blocks": svc._live_blocks_take(modes), "run": None}
        svc._tryit["state"] = "live"
        svc._tryit["run"] = svc._run_id_fn()
        svc._tryit_live["run"] = svc._tryit["run"]
        assert svc._tryit_live["blocks"]
        yield type("Tab", (), dict(w=w, svc=svc, rig=rig, up=up, project=project, slugs=slugs, T=T))


def _save(tab, slug, points=None, **more):
    p = BM.load(tab.project, slug)
    p.update(more)
    if points:
        p["scripts"][3]["do"][0]["points"]["v"] = points
    tab.svc._code_slug = slug                       # open in the editor
    return tab.w.run(tab.svc.blocks_save, slug, p)


def _said(tab, text, tick=False):
    def ask():
        if tick:
            tab.w.run(tab.svc._live_blocks_tick)
        return text in tab.T._line(tab.w)
    return tab.T._wait(tab.w, ask)


def test_a_saved_change_goes_in_by_itself(tab):
    slug, watch = tab.slugs[0], tab.svc._tryit_live["watch"]
    _save(tab, slug, points=7000000)
    assert _said(tab, "Test Mode: the new rules are in the running game."), tab.T._line(tab.w)
    assert tab.rig.lives()[0][-2:] == [slug, "1"]
    now = tab.svc._tryit_live["watch"]
    assert now is not watch and now[tab.slugs[1]] is watch[tab.slugs[1]]          # only this mode's blocks are new
    _save(tab, slug, points=8000000)
    assert tab.T._wait(tab.w, lambda: len(tab.rig.lives()) == 2) and tab.rig.lives()[1][-1] == "2"


def test_a_save_that_changes_nothing_sends_nothing(tab):
    _save(tab, tab.slugs[0])
    assert tab.T._wait(tab.w, lambda: not tab.svc._tryit_live["blocks"]["working"])
    assert not tab.rig.lives()


def test_a_change_waits_until_the_bot_has_played(tab):
    """What the bot reports on is one program: a change saved meanwhile goes in after its last play."""
    tab.svc._bot_busy = lambda: True
    _save(tab, tab.slugs[0], points=7000000)
    tab.w.run(tab.svc._live_blocks_tick)
    lb = tab.svc._tryit_live["blocks"]
    assert lb["dirty"] == [tab.slugs[0]] and not lb["working"] and not tab.rig.lives()
    del tab.svc._bot_busy
    assert _said(tab, "Test Mode: the new rules are in the running game.", tick=True), tab.T._line(tab.w)


def test_a_trials_game_never_gets_the_saved_mode(tab):
    """Balance my mode (PAD-2665) plays other values than the saved ones: its game is not changed while it runs."""
    svc, (slug, _other) = tab.svc, tab.slugs
    trial = BM.load(tab.project, slug)
    trial["scripts"][3]["do"][0]["points"]["v"] = 9000000
    svc._trial = (tab.project, slug, trial)
    svc._live_blocks_begin(tab.project)
    _src, modes = SBW.watched_sources(tab.project, MT.code_mode_sources(tab.project), svc._tryit_base,
                                      trial=svc._trial_modes(tab.project))
    assert modes[slug]["program"] != BM.load(tab.project, slug)
    svc._live_blocks_built("base.so", modes)
    svc._tryit_live["blocks"] = svc._live_blocks_take(modes)
    assert svc._tryit_live["blocks"] is None
    tab.w.run(svc._live_blocks_tick, True)
    _save(tab, slug, points=7000000)
    time.sleep(0.3)
    assert not tab.rig.ran


def test_a_mode_being_played_takes_it_when_it_is_over(tab):
    tab.rig.said = ["wait", "wait", "ok"]
    _save(tab, tab.slugs[0], points=7000000)
    assert _said(tab, "the new rules go in as soon as its run is over.")
    assert _said(tab, "the new rules are in the running game.", tick=True)


def test_a_change_made_while_the_game_starts_goes_in_when_it_is_up(tab):
    tab.rig.busy = True
    _save(tab, tab.slugs[0], points=7000000)
    assert _said(tab, "the change goes in once the game has started.")
    assert tab.T._wait(tab.w, lambda: tab.w.run(tab.svc._live_blocks_tick) or
                       sum("liveready" in c for c in tab.rig.ran) > 2)
    assert sum("-s" in c for c in tab.rig.ran) == 1                 # built once, not at every look
    tab.rig.busy = False
    assert _said(tab, "the new rules are in the running game.", tick=True)


def test_what_the_running_game_lacks_is_a_new_start(tab):
    tab.rig.compile_out = "build_mode.sh: the running game's modes were built without: pm_x"
    _save(tab, tab.slugs[0], points=7000000)
    assert _said(tab, "needs the game to start again, because it uses something the running game was built without")


def test_a_change_that_does_not_build_keeps_the_old_rules(tab):
    tab.rig.compile_out = "error: no"
    _save(tab, tab.slugs[0], points=7000000)
    assert _said(tab, "the running game keeps the old rules")


def test_a_new_screen_says_why_and_try_it_starts_the_game_again(tab, monkeypatch):
    slug = tab.slugs[0]
    _save(tab, slug, screen=True)
    assert _said(tab, "needs the game to start again, because its screen changed. Press Try it to do that.")
    assert not tab.rig.lives()
    stopped = []

    class Emu:
        def stop(self):
            stopped.append(1)
            tab.up[0] = False
    monkeypatch.setattr(tab.svc, "_emu", lambda: Emu())
    assert tab.w.run(tab.svc._live_blocks_press, tab.project) is True
    assert stopped == [1] and "Starting the game again. Test Mode: its screen changed." in tab.T._line(tab.w)
    pressed = []
    monkeypatch.setattr(tab.svc, "on_try", lambda: pressed.append(1))
    assert tab.T._wait(tab.w, lambda: pressed)


def test_a_change_taken_back_needs_nothing(tab):
    _save(tab, tab.slugs[0], screen=True)
    assert _said(tab, "Press Try it to do that.")
    _save(tab, tab.slugs[0], screen=False)
    assert _said(tab, "is as the running game has it again.")
    assert tab.w.run(tab.svc._live_blocks_press, tab.project) is False


def test_a_new_mode_starts_the_game_again_on_try_it(tab, monkeypatch):
    BM.new_blocks_mode(tab.project, "Third", program=_program("Third"))
    why = []
    monkeypatch.setattr(tab.svc, "_live_blocks_restart", lambda w: why.append(w) or True)
    assert tab.w.run(tab.svc._live_blocks_press, tab.project) is True and why == ["third is new"]


def test_the_page_says_a_saved_change_goes_in(tab):
    tab.w.run(tab.svc._tryit_render)
    assert tab.svc.get("tryit")["takes"] is True
    tab.svc._tryit_live["blocks"] = None
    tab.w.run(tab.svc._tryit_render)
    assert tab.svc.get("tryit")["takes"] is False


def test_the_two_try_it_tips_say_the_same():
    from pinball_decryptor.webui.modes_tryit import TryItMixin
    js = (ROOT / "pinball_decryptor/webui/static/js/tabs/modes.js").read_text(encoding="utf-8")
    said = "and a Blocks mode's new rules within a few seconds. A new clip or screen needs Try it again."
    assert said in TryItMixin.TRYIT_TIP and said in js


# ---- the compile -----------------------------------------------------------------------------------
def _build(out, *args):
    return subprocess.run(["bash", str(SDK / "build_mode.sh"), "-o", str(out), *map(str, args)],
                          capture_output=True, text=True, timeout=600)


@needs_arm
def test_one_changed_mode_builds_against_the_running_object(tmp_path):
    project, (slug,) = _project(tmp_path, _program())
    sources, _m = SBW.watched_sources(project, MT.code_mode_sources(project), str(tmp_path))
    base, one = tmp_path / "base.so", tmp_path / "one.so"
    r = _build(base, "-l", *sources)
    assert r.returncode == 0, r.stderr[-2000:]
    r = _build(one, "-s", base, *sources)
    assert r.returncode == 0, r.stderr[-2000:]
    names = subprocess.run(["nm", "-D", "--defined-only", str(one)], capture_output=True, text=True).stdout
    assert "pad_live_offer" in names and one.stat().st_size < 60000
    lacks = tmp_path / "lacks.c"
    lacks.write_text('#include "pad_mode.h"\nextern void pm_not_there(void);\n'
                     "void pad_live_x(void) { pm_not_there(); }\n", encoding="utf-8")
    r = _build(one, "-s", base, lacks)
    assert r.returncode != 0 and "pm_not_there" in r.stderr + r.stdout


def test_a_saved_boot_is_kept_apart_from_one_with_a_changed_mode(tmp_path):
    """Restart game: the game loads the changed mode again as it boots, so that boot is not the first build's."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("pad2704_warm", str(ROOT / "tools" / "spike2_emu" / "warmstart.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    rig = m.Rig.__new__(m.Rig)
    rig.root = str(tmp_path)
    (tmp_path / "lib").mkdir()
    (tmp_path / "dump").mkdir()
    (tmp_path / "lib" / "pad_mode.so").write_bytes(b"base")
    first = rig._modes({})
    (tmp_path / "lib" / "pad_live_test_mode_2.so").write_bytes(b"changed")
    (tmp_path / "dump" / "live_test_mode.swap").write_text("2 /lib/pad_live_test_mode_2.so\n")
    changed = rig._modes({})
    assert changed != first and changed == rig._modes({})
    (tmp_path / "lib" / "pad_live_test_mode_2.so").write_bytes(b"changed again")
    assert rig._modes({}) != changed


def test_the_runtime_leaves_the_change_for_a_game_started_again():
    src = (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")
    tick = src[src.index("static void lswap_tick(void)\n{"):]
    tick = tick[:tick.index("\n}\n")]
    assert "unlink" not in tick
    assert "if (serial == v->took) return;" in tick
