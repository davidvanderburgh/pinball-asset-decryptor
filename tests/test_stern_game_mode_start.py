"""PAD-1988: the Emulate tab's Start a mode - the port's mode list and the card's flow."""
import os
import types

from pinball_decryptor.plugins.stern import game_mode_start as GMS
from pinball_decryptor.webui import emulate_modestart as EMS

HERE = os.path.dirname(os.path.abspath(__file__))
PORTS = os.path.join(HERE, "..", "tools", "spike2_emu", "modes", "sdk", "ports")
TRYIT = os.path.join(HERE, "..", "tools", "spike2_emu", "modes", "tryit.sh")
SOUNDLOG = os.path.join(HERE, "..", "tools", "spike2_emu", "modes", "soundlog.sh")
RUNTIME = os.path.join(HERE, "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")


def _port(name):
    return GMS.modes_for_port(os.path.join(PORTS, name + ".port"))


def _by_label(found):
    return {m["label"]: m for m in found}


def test_godzilla_lists_planet_x_by_the_games_own_starts():
    le = _by_label(_port("godzilla_le-1.16"))
    assert le["Planet X Multiball"]["value"] == "wizard 3"
    assert le["Planet X Hurry Up"]["value"] == "rule 22"
    assert len(le) >= 20
    pro = _by_label(_port("godzilla_pro-1.16"))
    assert "Planet X Multiball" in pro


def test_list_is_sorted_and_has_no_repeated_names():
    found = _port("godzilla_le-1.16")
    labels = [m["label"] for m in found]
    assert labels == sorted(labels, key=str.lower)
    norm = [" ".join(l.lower().split()) for l in labels]
    assert len(norm) == len(set(norm))
    for m in found:
        assert m["route"] in GMS.ROUTES and m["value"] == "%s %d" % (m["route"], m["n"])


def test_no_list_without_a_start_the_runtime_can_call():
    # PAD-2745: Bond's modes are plain C: its gmode rows (its wizards start through a selector table, not listed)
    assert {m["route"] for m in _port("james_bond_le-1.06")} == {"gmode"}
    assert GMS.modes_for_port(os.path.join(PORTS, "no-such.port")) == []
    assert GMS.modes_for_port("") == []
    # a block named but without its object, and a wizard without the slot rows: nothing
    assert GMS.modes("site block_start_4 0x00100000\ntext block_name_4 Frenzy\n") == []
    assert GMS.modes("data wizard_obj_2 0x00600000\ntext wizard_name_2 Big One\n") == []
    full = ("site block_start_4 0x00100000\ndata block_obj_4 0x00600000\ntext block_name_4 Frenzy\n")
    assert [m["value"] for m in GMS.modes(full)] == ["block 4"]


def test_answers_and_outcome():
    log = ("x\n[pm] start a mode: armed (startmode.on) - the Emulate tab can start the game's own modes\n"
           "[pm] start a mode: Planet X Multiball waits for a game in play\n")
    assert GMS.outcome(GMS.answers(log))[0] == "waiting"
    log += "[pm] start a mode: Planet X Multiball started (the game's own start, wizard 3, player 1)\n"
    assert GMS.outcome(GMS.answers(log))[0] == "started"
    st, line = GMS.outcome(GMS.answers("start a mode: Kaiju not started - the game's own rules said not now"))
    assert st == "refused" and line.endswith("said not now")
    assert GMS.outcome(GMS.answers("nothing here")) == ("", "")


# -- the card's flow, with the rig faked ------------------------------------
class _Tab(EMS.EmulateModeStartMixin):
    def __init__(self, replies):
        self.state, self.logs, self.calls = {}, [], []
        self.replies = list(replies)
        self._last_up = True
        self._gms_init()

    def set(self, **kw):
        self.state.update(kw)

    def get(self, key):
        return self.state.get(key)

    def _post(self, fn, *a):
        fn(*a)

    def _log(self, msg):
        self.logs.append(msg)

    def _cmd(self, script, *args):
        return [script] + list(args)

    def _run(self, cmd, **_kw):
        self.calls.append(cmd[1:])
        out = self.replies.pop(0) if self.replies else ""
        return types.SimpleNamespace(returncode=0, stdout=out, stderr="")


def _start(tab, monkeypatch):
    monkeypatch.setattr(EMS.time, "sleep", lambda _s: None)
    tab._gms_modes = _port("godzilla_le-1.16")
    tab._gms_sel = tab._gms_modes[0]["value"]
    assert tab.gms_pick("Planet X Multiball") == "wizard 3"
    mode = next(m for m in tab._gms_modes if m["value"] == "wizard 3")
    tab._gms_busy = True
    tab._gms_work(mode)


def test_start_with_a_game_in_play(monkeypatch):
    tab = _Tab(["@@modelog 120\n[tryit] startmode.go: wizard 3",
                "@@modelog 300\nstart a mode: Planet X Multiball started (the game's own start, wizard 3, player 1)"])
    _start(tab, monkeypatch)
    assert tab.calls == [["startmode", "wizard", "3"], ["modelog", "120"]]
    assert tab.state["gms"]["text"] == "Planet X Multiball started."
    assert tab.state["gms"]["busy"] is False


def test_start_waits_while_the_rig_saves_or_loads_its_boot(monkeypatch):
    """PAD-2289: asked for then, the mode would be saved with the boot (PAD-2281)."""
    tab = _Tab(["@@busy", "@@busy", "@@modelog 120",
                "start a mode: Planet X Multiball started (the game's own start, wizard 3, player 1)"])
    _start(tab, monkeypatch)
    assert tab.calls == [["startmode", "wizard", "3"]] * 3 + [["modelog", "120"]]
    assert tab.state["gms"]["text"] == "Planet X Multiball started."


def test_start_puts_a_game_in_play_first(monkeypatch):
    tab = _Tab(["@@modelog 50",
                "start a mode: Planet X Multiball waits for a game in play",
                "game in play",
                "start a mode: Planet X Multiball waits for a game in play\n"
                "start a mode: Planet X Multiball started (the game's own start, wizard 3, player 1)"])
    _start(tab, monkeypatch)
    assert ["game"] in tab.calls
    assert tab.calls[-1] == ["modelog", "50"]
    assert tab.state["gms"]["text"] == "Planet X Multiball started."


def test_a_refusal_says_why(monkeypatch):
    tab = _Tab(["@@modelog 0",
                "start a mode: Planet X Multiball not started - the game's own rules said not now"])
    _start(tab, monkeypatch)
    assert tab.state["gms"]["text"] == "Planet X Multiball did not start: the game's own rules said not now."


def test_start_needs_a_running_emulator():
    tab = _Tab([])
    tab._gms_modes = _port("godzilla_le-1.16")
    tab._gms_sel = "wizard 3"
    tab._last_up = False
    assert tab.gms_start() is False
    assert tab.state["gms"]["text"] == EMS.TEXT_NOT_RUNNING and tab.calls == []


# -- the rig side's text contracts --------------------------------------------
def test_rig_scripts_carry_the_request():
    tryit = open(TRYIT, encoding="utf-8").read()
    assert "startmode)" in tryit and "@@modelog" in tryit and "startmode.go" in tryit
    soundlog = open(SOUNDLOG, encoding="utf-8").read()
    assert "startmode.on" in soundlog
    src = open(RUNTIME, encoding="utf-8").read()
    for text in ("startmode.on", "startmode.go", "waits for a game in play", " started (the game's own start",
                 " not started - "):
        assert text in src, text

