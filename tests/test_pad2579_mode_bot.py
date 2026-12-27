"""PAD-2579: the bot of PAD-2554 on the other makers' games: their switches, the board's helper and the page."""
import glob
import json
import os
import re
import sys
from types import SimpleNamespace as N

import pytest

from pinball_decryptor.core import mode_bot_run as MR
from pinball_decryptor.webui import modes_bot_pages as MP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools", "replay"), os.path.join(ROOT, "tools")]
import boardbot as BB  # noqa: E402


def port_ids():
    out = {}
    for f in glob.glob(os.path.join(ROOT, "tools", "*", "**", "ports", "*.json"), recursive=True):
        with open(f, encoding="utf-8") as h:
            d = json.load(h)
        if isinstance(d, dict) and (d.get("switch_ids") or d.get("switches")):
            out[os.path.basename(f)[:-5]] = d.get("switch_ids") or d["switches"]
    return out


def test_a_miss_never_lands_on_the_cabinet():
    for name in ("tilt", "slamTilt", "coin_1", "credit1", "start_button", "startButton", "start", "launchBall", "flipper_eos_ll",
                 "trough_jam", "shooter_lane", "right_outlane", "volume_up", "menuButton", "up", "exit", "switch_38"):
        assert MP.NOT_A_SHOT.search(name), name


def test_what_a_ball_can_reach_stays():
    for name in ("left_ramp", "ramp_left_enter", "heart_exit", "frank_table_down", "switch_gobstopper_hole", "spinner",
                 "leftOrbit", "drop_bank_left", "standup1", "scoop", "switch_target_tv"):
        assert not MP.NOT_A_SHOT.search(name), name
    from pinball_decryptor.plugins.spooky import custom_modes as SM
    for label, ids in port_ids().items():               # every game keeps something to aim at
        if SM.is_pinheck(label):                        # the bot is not offered there
            continue
        assert sum(not MP.NOT_A_SHOT.search(n) for n in ids) >= 8, label


class Tab(dict):
    """The page, as far as the driver reads it."""

    def __init__(self, page, **state):
        super().__init__({page: dict(on=True, kind="blocks", open="m.mode", **state)})
        self._watch_other, self._watch_live = None, False
        self.window = N(current_mfr=N(key="spooky"), service=lambda name: N())


def test_the_shots_are_the_switches_with_their_numbers():
    program = {"scripts": [{"hat": {"kind": "shot", "shot": "tilt"}, "do": []}]}
    tab = Tab("spk", label="beetlejuice-2026.09.15.11", blocks={"program": program, "choices": {"shots": []}},
              modes=[{"file": "m.mode", "name": "My mode"}])
    page = MP.page_of(tab)
    shots = page.shots()
    assert shots["left_ramp"] == [42] and "start_button" not in shots
    assert "tilt" in shots                              # the mode itself waits for it
    assert page.name("m.mode") == "My mode" and page.name("other.mode") is None


def test_a_run_the_bot_has_ended_is_not_joined():
    stopped = []
    tab = Tab("spk", label="x", blocks={"program": {"scripts": []}})
    tab.window.service = lambda name: N(_stop_async=lambda: stopped.append(1))
    tab._watch_live, tab._bot_fast = True, True
    tab._watch_other = {"page": "spk", "label": "x", "cmd": [], "watched": N(
        files={"m": "m.mode"}, modes={"m": {"program": {"scripts": []}}}, normalize=lambda p: p)}
    page, job = MP.page_of(tab), {"slug": "m.mode", "program": {"scripts": []}, "project": ("spk", "x")}
    assert page.has(job)
    page.give_back()
    assert stopped and not tab._bot_fast and page.has(job) is None


def test_the_helper_is_told_the_numbers():
    said = []
    hands = MR.Hands.__new__(MR.Hands)
    hands.tell = said.append
    hands.ready = hands.told_can = True
    hands._tell_speed = lambda: None
    hands.begin({"left_ramp": [42], "x": None})
    assert json.loads(next(s for s in said if s.startswith("can "))[4:]) == {"left_ramp": [42], "x": None}


@pytest.mark.parametrize("table,want", [
    ({"coin_door": 1, "coin_1": 2, "start_button": 3, "launch_button": 4}, (2, 3, 4)),
    ({"credit1": 5, "startButton": 6, "launchBall": 7}, (5, 6, 7)),
    ({"dswitch_coin_1": 8, "dswitch_start_button": 9}, (8, 9, None)),
])
def test_the_cabinets_keys_are_found_by_name(table, want):
    assert tuple(BB.pick(table, k) for k in ("coin", "start", "launch")) == want


class Board:
    def __init__(self):
        self.did, self.game_on = [], None

    def balls(self):
        return 1, False

    def switch(self, n, on):
        self.did.append((n, on))

    def plunge(self):
        self.did.append("plunge")

    def drain(self):
        self.did.append("drain")

    def close(self):
        self.did.append("closed")


def test_a_boards_hands(tmp_path):
    board = Board()
    rig = BB.Rig(board, str(tmp_path), str(tmp_path), {"left_ramp": 4, "coin_1": 1, "start": 2, "launch": 3})
    assert rig.balls() == (1, False) and rig.find("left_ramp") == 4 and rig.find("none") is None
    rig.wake()
    assert board.did == [(3, True), (3, False)]
    rig.touch("m.start")
    assert os.listdir(str(tmp_path)) == ["m.start"]     # whole at once: no half-written trigger is ever seen
    rig.drain()
    rig.close()
    assert board.did[-2:] == ["drain", "closed"]


def test_a_run_that_is_not_ours_is_refused(tmp_path):
    (tmp_path / "watch.id").write_text("another")
    with pytest.raises(ValueError, match="Another game"):
        BB.make("dp", str(tmp_path), str(tmp_path), "mine")


def test_every_runtime_writes_the_log_the_app_reads():
    """The words the app goes by are in each maker's own runtime."""
    read = {n: open(os.path.join(ROOT, "tools", *n.split("/")), encoding="utf-8").read() for n in (
        "jjp_emu/blk_rt.h", "spooky_emu/modes/unity/PadModes.cs")}
    read.update({f: open(f, encoding="utf-8").read() for f in glob.glob(
        os.path.join(ROOT, "tools", "**", "pad_modes.gd"), recursive=True) + glob.glob(
        os.path.join(ROOT, "tools", "**", "padmodes_proc.py"), recursive=True)})
    assert len(read) >= 4
    for name, text in read.items():
        assert "mode.log" in text or "bot_log" in text, name
    for line, rx in (("1200 [bot_a] START (60 s)", MR.START_RE), ("9000 [bot_a] END (its blocks): 3 shots, total 8000", MR.END_RE),
                     ("5 [bot_a] not started: bot_b is running", MR.NOT_RE)):
        assert rx.search(line.split("] ", 1)[1]), line


def test_each_maker_has_its_helper():
    for folder in ("spooky_emu", "spooky_emu/proc", "bof_emu", "pb_emu", "pbio_emu", "ap_emu", "dp_emu", "jjp_emu"):
        with open(os.path.join(ROOT, "tools", *folder.split("/"), "modebot.sh"), "rb") as f:
            text = f.read()
        assert b"\r" not in text and b"boardbot.py" in text, folder
