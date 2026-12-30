"""PAD-2738: the battle bot on Spike 2 games with no ball paths (tools/spike2_emu/switchbot.py, setupwalk.py)."""
import glob
import os
import sys

import pytest

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
sys.path[:0] = [os.path.join(TOOLS, "spike2_emu"), TOOLS]

import ballpath  # noqa: E402
import setupwalk  # noqa: E402
import shotmap  # noqa: E402
import switchbot  # noqa: E402

LIST = """1 1 0 1 START BUTTON
9 9 -1 -1 LEFT FLIPPER BUTTON
10 10 1 2 RIGHT FLIPPER BUTTON
12 12 1 4 LOCKDOWN BAR BUTTON
57 1 8 17 LEFT OUTLANE
61 3 9 2 DRAGULA TARGET
62 4 9 3 UP PF SPINNER
"""


@pytest.fixture
def ids(tmp_path):
    (tmp_path / "switch_list.txt").write_text(LIST)
    return ballpath.spike2_tables(str(tmp_path))["ids"]


def test_a_switch_list_alone_gives_the_buttons_their_names(ids):
    assert ids["switch_left_flipper_button"] == 9
    assert ids["switch_right_flipper_button"] == 10
    assert ids["switch_left_outlane"] == 57


def test_a_list_without_boards_still_reads(tmp_path):
    (tmp_path / "switch_list.txt").write_text("70 TROUGH 2\n")
    assert ballpath.spike2_tables(str(tmp_path))["ids"] == {"switch_trough_2": 70}


def test_every_title_without_ball_paths_that_names_its_switches_has_shots():
    routes = {os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(TOOLS, "spike2_emu", "routes", "*.json"))}
    for game in ("rush_pro", "venom_pro", "mando_pro", "aerosmith", "guardians", "elvira3", "sword_of_rage_pro"):
        assert game not in routes
        assert len(switchbot.port_switches(game)) >= 8, game


def test_a_shot_is_the_ports_switch_then_the_name_and_never_a_drain(ids):
    assert switchbot.switch_of("Left ramp", {"left ramp": 44}, ids) == 44
    assert switchbot.switch_of("Dragula target (x2)", {}, ids) == 61
    assert switchbot.switch_of("Upper pf spinner (0x1000)", {}, ids) == 62
    assert switchbot.switch_of("Left outlane", {"left outlane": 57}, ids) is None
    assert switchbot.switch_of("Action button", {}, ids) == 12
    assert switchbot.switch_of("Shot 0x4000", {}, ids) is None


def test_the_lockdown_button_is_the_action_button(ids):
    assert switchbot.action_button(ids) == 12
    assert switchbot.action_button({"switch_action_button": 3, "switch_lockdown_button": 4}) == 3
    assert switchbot.action_button({"switch_start_button": 3}) is None


def test_names_that_only_look_like_a_count_stay_whole():
    assert shotmap.words("2x target") == shotmap.words("target")
    assert shotmap.words("Upper loop") == shotmap.words("UP LOOP")


class Page:
    """A setup page of *rows* rows; Select on the last one saves and leaves."""

    def __init__(self, rows, up=True):
        self.rows, self.at, self.up, self.taps = rows, 0, up, []

    def tap(self, sid):
        self.taps.append(sid)
        if sid == 5:
            self.at = min(self.at + 1, self.rows - 1)
        else:
            assert self.at == self.rows - 1, "Select on a row that is a setting"
            self.up = False

    def look(self, _n):
        return self.at == self.rows - 1 if self.up else None


def test_the_setup_page_is_left_by_its_last_row():
    page = Page(6)
    both = {"switch_service_plus": 5, "switch_service_select": 6}
    assert setupwalk.leave(both, page.tap, lambda s: None, page.look)
    assert not page.up and page.taps == [5] * 5 + [6]


def test_no_setup_page_or_no_service_buttons_presses_nothing():
    page = Page(6, up=False)
    assert not setupwalk.leave({"switch_service_plus": 5, "switch_service_select": 6}, page.tap, lambda s: None, page.look)
    page = Page(6)
    assert not setupwalk.leave({}, page.tap, lambda s: None, page.look)
    assert not page.taps


class Hands:
    """The rig's switches, ball feeder and clock."""
    START, GAME_COINS = 1, 6

    def __init__(self):
        self.did = []

    def speed(self, _m):
        return 1.0

    def request_speed(self, _m, k):
        self.did.append(("speed", k))

    def take(self, _m, _sids):
        pass

    def set_held(self, _m, sid, on):
        self.did.append((sid, on))

    def game_sleep(self, _m, _s):
        pass

    def drain(self):
        self.did.append("drain")

    def now(self):
        return 5.0


def test_a_drained_ball_goes_out_by_the_outlane_and_the_rig_lets_go(ids, tmp_path):
    h = Hands()
    rig = switchbot.Rig("rush_pro", ids, None, h, h, h, h, str(tmp_path), lambda: True)
    rig.drain()
    assert h.did == [(57, 1), (57, 0), "drain"]
    assert rig.buttons() == {"left": "9", "right": "10", "action": "12", "start": "1"}
    h.did = []
    rig.close()
    assert h.did == [(57, 0), ("speed", 1.0)]


def test_a_game_without_flipper_buttons_has_no_start_menu(ids, tmp_path):
    h = Hands()
    del ids["switch_left_flipper_button"]
    assert switchbot.Rig("rush_pro", ids, None, h, h, h, h, str(tmp_path), lambda: True).buttons() is None


def test_a_game_that_is_gone_ends_the_run(ids, tmp_path):
    h = Hands()
    rig = switchbot.Rig("rush_pro", ids, None, h, h, h, h, str(tmp_path), lambda: False)
    rig.looked -= 60
    with pytest.raises(OSError):
        rig.now()
