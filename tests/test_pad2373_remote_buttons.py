"""PAD-2373: the service buttons, Start and the flippers of the other makers' games, pressed from the Network tab, My
machines and the phone page. What each game does with them was proven on its rig; here: what a build carries, what the
app asks the machine, and when it refuses."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from pinball_decryptor.core import card_extras, remote_buttons as B, staged_modes, title_buttons as T
from tests.webui_harness import web_app

ROOT = Path(__file__).resolve().parents[1]
MAKERS = ("jjp", "pb", "bof", "spooky", "ap", "dp")
#: no way to take a press: pinHeck boards have no system of their own, Predator, Winchester and Alice in Wonderland have
#: no remote access to carry it
# PAD-2516: Alice's rules engine presses no switches, and Bon Jovi's signed update takes no modes
WITHOUT = {"AAIW", "bonjovi", "dominos", "jetsons", "rob_zombie", "predator", "winchester"}


class Maker:
    def __init__(self, key, era=None):
        self.key, self._era = key, era


# ---- what a build carries
def test_every_known_game_has_its_switches_or_a_reason():
    seen = {}
    for path in ROOT.glob("tools/*_emu/modes/ports/*.json"):
        port = json.loads(path.read_text(encoding="utf-8"))
        maker = path.parts[-4].split("_")[0]
        if maker in ("proc", "pb", "bof", "spooky", "ap", "dp", "pinheck"):
            seen[port.get("game")] = maker
    assert seen, "no ports found"
    left = {g for g in seen if g and g not in T.SWITCHES}
    assert not {g for g in left if not any(g.startswith(w) for w in WITHOUT)}, left


@pytest.mark.parametrize("game", sorted(T.SWITCHES))
def test_the_words_a_game_reads(game):
    said = T.text("x_modes", game).splitlines()
    assert said[0] == "remote_buttons = on"
    keys = [ln.split(" = ")[0] for ln in said[1:]]
    assert keys[:7] == list(T.NAMES) and keys[7:] in ([], ["door"])
    assert len(set(ln.split(" = ")[1] for ln in said[1:])) == len(keys)          # no switch twice


def test_jersey_jack_needs_no_switches_and_an_unknown_game_gets_nothing():
    assert T.text("jjp_modes", "gnr") == "remote_buttons = on\n"
    assert T.text("spooky_modes", "jetsons") == ""


class Mod:
    def __init__(self, folder, game):
        self.folder, self.game = str(folder), game

    def load_port(self, label):
        return {"game": self.game}

    def title_dir(self, label, seed=True):
        if seed:
            os.makedirs(self.folder, exist_ok=True)
        return self.folder


def _project(tmp_path, on=None):
    project = tmp_path / "project"
    project.mkdir(exist_ok=True)
    if on is not None:
        card_extras.save_buttons(str(project), on)
    return str(project)


def test_off_unless_ticked_and_unticked_says_off(tmp_path):
    mod, log = Mod(tmp_path / "title", "queen"), []

    def sync(label="q"):
        del log[:]
        return T.sync("pb_modes", mod, label, project, log=lambda m, lv="": log.append((m, lv)))
    project, cfg = _project(tmp_path), tmp_path / "title" / T.CFG
    assert not sync() and not cfg.parent.exists() and not log                    # never touched: no folder, no word
    _project(tmp_path, False)
    assert not sync() and not cfg.exists()
    _project(tmp_path, True)
    assert sync() and T.is_on(str(cfg)) and (T.NEEDS_REMOTE, "warning") in log
    assert T.CFG in staged_modes.EXTRAS                                           # alone it is enough for a build
    _project(tmp_path, False)
    assert not sync() and cfg.read_text() == T.OFF_TEXT and not T.is_on(str(cfg))
    _project(tmp_path, True)
    assert not sync(label="") and log == [(T.UNKNOWN, "warning")]
    mod.game = "jetsons"
    assert not sync() and log == [(T.NO_BUTTONS, "warning")] and cfg.read_text() == T.OFF_TEXT


@pytest.mark.parametrize("cap,game,at", [("dp_modes", "big_lebowski", "vm/"), ("bof_modes", "labyrinth", "pad/modes/")])
def test_the_two_that_ride_with_remote_access(tmp_path, monkeypatch, cap, game, at):
    mod = Mod(tmp_path / "title", game)

    def stage(label, pad, folder):
        shutil.copytree(folder, os.path.join(pad, "modes"))
    mod.stage = stage

    def files(n):
        scratch = tmp_path / ("scratch%d" % n)
        scratch.mkdir()
        return {f[0]: f[1] for f in T.remote_files(cap, mod, "x", project, str(scratch))}
    project = _project(tmp_path)
    assert files(0) == {}
    _project(tmp_path, False)
    assert files(1) == {at + T.CFG: T.OFF_TEXT.encode()}
    _project(tmp_path, True)
    assert files(2) == {}                                                        # no remote access: nothing to reach
    monkeypatch.setattr(T, "_remote_on", lambda p: True)
    got = files(3)
    assert got[at + T.CFG].startswith(b"remote_buttons = on\n") and len(got) >= 2
    assert not T.sync(cap, mod, "x", project)                                    # never also with the modes


# ---- what the app asks the machine
def _state(door, names="back minus plus enter start left right", at=4990):
    return "plat runtime\nup 5000\npad1 %d %s %s\n" % (at, door, names)


class Machine:
    def __init__(self, state):
        self.state, self.ran = state, []

    def sh(self, script, timeout=20, check=True):
        self.ran.append(script)
        return self.state if len(self.ran) == 1 else ""


def test_a_press_needs_the_door_open_or_someone_who_says_it_is_safe():
    m = Machine(_state("open"))
    assert B.press(m, "start")["ok"] and m.ran[1].endswith('echo "$((u + 25)) start" > /dev/shm/pad-buttons')
    m = Machine(_state("shut"))
    res = B.press(m, "start", sure=True)                                         # a known door can't be talked past
    assert not res["ok"] and res["need"] == "door" and res["reason"] == B.DOOR_CLOSED and len(m.ran) == 1
    m = Machine(_state("none"))
    res = B.press(m, "left")
    assert not res["ok"] and res["need"] == "sure" and res["reason"] == B.ASK_SURE and len(m.ran) == 1
    m = Machine(_state("none"))
    assert B.press(m, "left", sure=True)["ok"] and '"$((u + 25)) sure left"' in m.ran[1]
    m = Machine(_state("open", "back enter"))
    assert not B.press(m, "start")["ok"] and len(m.ran) == 1                      # the game named the ones it takes
    m = Machine("up 5000\n4980 ffffffffffffffff\n")
    assert not B.press(m, "start")["ok"] and len(m.ran) == 1                      # a Stern machine takes four
    for gone in ("plat runtime\nup 5000\nnone\n", _state("open", at=4000)):
        res = B.press(Machine(gone), "plus")
        assert not res["ok"] and res["need"] == "build" and res["reason"] == B.NOT_ON_RUNTIME
    with pytest.raises(card_extras.ExtrasError):
        B.press_script("start; reboot", platform=B.RUNTIME)


@pytest.mark.skipif(not (sys.platform.startswith("linux") and os.path.isdir("/dev/shm")), reason="runs the shell words")
def test_the_words_themselves_run(tmp_path):
    state, ctl = str(tmp_path / "s"), str(tmp_path / "c")
    up = int(float(open("/proc/uptime").read().split()[0]) * 100)
    Path(state).write_text("pad1 %d none back start\n" % up)
    status = B.STATUS.replace(B.STATE_RUNTIME, state)
    assert subprocess.run(["sh", "-n", "-c", status]).returncode == 0
    subprocess.run(["sh", "-c", B.press_script("start", platform=B.RUNTIME, sure=True).replace(B.CTL_RUNTIME, ctl)],
                   check=True)
    words = Path(ctl).read_text().split()
    assert words[1:] == ["sure", "start"] and 0 < int(words[0]) - up <= 300


# ---- who is offered them, and what the app says
def test_the_offer():
    for key in MAKERS:
        assert B.platform_of(Maker(key)) == B.RUNTIME and B.offered(Maker(key))
        assert [k for k, _l in B.by_maker()[key]] == list(T.NAMES)
        assert B.DOOR_WORDS[key]
    assert not B.offered(Maker("pedretti")) and "pedretti" not in B.by_maker()
    assert [k for k, _l in B.by_maker()["stern"]] == ["back", "minus", "plus", "enter"] == \
        [k for k, _l in B.by_maker()["cgc"]]


def _drain(w, until, tries=200):
    import time
    for _ in range(tries):
        w.drain()
        if until(w.state("network")):
            return w.state("network")
        time.sleep(0.02)
    raise AssertionError(w.state("network").get("buttons_note"))


def test_the_network_tab_asks_once(tmp_path, monkeypatch):
    from pinball_decryptor.core import remote_send
    ran = []

    class M:
        def sh(self, script, timeout=20, check=True):
            if "pad-buttons.state" in script:
                return _state("none")
            ran.append(script)
            return ""

        def close(self):
            pass
    monkeypatch.setattr(remote_send, "connect", lambda a: M())
    with web_app(tmp_path, mfr="spooky") as w:
        st = w.state("network")
        assert st["buttons_offered"] and [k for k, _l in st["buttons_labels"]] == list(T.NAMES)
        w.call("network.set_address", "192.168.1.40")
        assert not w.call("network.buttons_sure")                                # nothing was asked yet
        assert w.call("network.press_button", "start")
        st = _drain(w, lambda s: not s.get("buttons_busy"))
        assert st["buttons_need"] == "sure" and st["buttons_note"] == B.ASK_SURE and not ran
        assert w.call("network.buttons_sure") and not w.state("network")["buttons_need"]
        assert w.call("network.press_button", "start")
        st = _drain(w, lambda s: not s.get("buttons_busy"))
        assert not st["buttons_need"] and len(ran) == 1 and " sure start" in ran[0]
        w.call("network.set_address", "192.168.1.41")                            # another machine: asked again
        assert w.call("network.press_button", "start")
        assert _drain(w, lambda s: not s.get("buttons_busy"))["buttons_need"] == "sure" and len(ran) == 1


def test_the_write_tab_lists_a_ticked_box(tmp_path):
    from pinball_decryptor.webui import write_scan as W
    rows = W.buttons_rows(None, _project(tmp_path, True), Maker("pb"))
    assert len(rows) == 1 and "emote buttons" in rows[0][0]
