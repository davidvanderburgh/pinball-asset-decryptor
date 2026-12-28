"""Save states for the makers whose game is a PC program (PAD-2523): Barrels of
Fun, Spooky, American Pinball, Pinball Brothers, Dutch Pinball and Pedretti.

The tab half runs in the harness with the rig stubbed; the script half runs
boxslots.sh over scratch folders.  No game is started here.
"""
import importlib
import os
import re
import shutil
import subprocess
import sys
import time

import pytest

from tests.webui_harness import web_app

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(REPO, "tools")
BASH = shutil.which("bash")

#: maker -> (core module, rigs, ticked to begin with, sound follows live)
MAKERS = {
    "bof": ("emulate_bof_core", "bof", False, False),
    "spooky": ("emulate_spooky_core", "spooky", False, True),
    "ap": ("emulate_ap_core", "ap", True, True),
    "pb": ("emulate_pb_core", "pb,pbio", True, True),
    "dp": ("emulate_dp_core", "dp", True, False),
    "pedretti": ("emulate_pedretti_core", "pedretti", True, True),
}


def _read(*parts):
    with open(os.path.join(REPO, *parts), encoding="utf-8") as fh:
        return fh.read()


@pytest.fixture
def saves(monkeypatch):
    """Save states on offer whatever this machine is, and every command kept."""
    from pinball_decryptor.webui import box_saves
    from pinball_decryptor.webui import emulate_jjp_common as common
    monkeypatch.setattr(box_saves.BoxSavesMixin, "_slots_ok", lambda self: True)
    monkeypatch.setattr(common, "rig_off", lambda: False)
    calls = []

    def use(mfr):
        core = importlib.import_module("pinball_decryptor.webui." + MAKERS[mfr][0])
        monkeypatch.setattr(core, "rig_cmd_root", lambda *a, **k: calls.append(
            (a, list(k.get("env") or []))) or ["x"])
        return calls

    return use


def _svc(w, mfr):
    return w.window.service("emulate_" + mfr)


@pytest.mark.parametrize("mfr", MAKERS)
def test_every_maker_shows_the_card_and_its_tick(saves, tmp_path, mfr):
    _, rigs, ticked, _ = MAKERS[mfr]
    saves(mfr)
    with web_app(tmp_path, mfr=mfr) as w:
        s, svc = w.state("emulate_" + mfr), _svc(w, mfr)
        assert s["save_states"] and s["saves_tick"]
        assert svc.saves_var.get() is ticked
        assert svc.BOX_RIGS == rigs
        assert svc._saves_env() == (["PAD_SAVES=1", "PAD_WARM=1"] if ticked else [])
        svc.saves_var.set(not ticked)
        assert svc._saves_env() == ([] if ticked else ["PAD_SAVES=1", "PAD_WARM=1"])


@pytest.mark.parametrize("mfr", MAKERS)
def test_no_runtime_means_an_ordinary_start(monkeypatch, tmp_path, mfr):
    from pinball_decryptor.webui import box_saves
    monkeypatch.setattr(box_saves.BoxSavesMixin, "_slots_ok", lambda self: False)
    with web_app(tmp_path, mfr=mfr) as w:
        svc = _svc(w, mfr)
        svc.saves_var.set(True)
        assert svc._saves_env() == []


@pytest.mark.parametrize("mfr", MAKERS)
def test_list_and_load_name_the_makers_rigs(saves, monkeypatch, tmp_path, mfr):
    from pinball_decryptor.webui import box_saves
    monkeypatch.setattr(box_saves, "load_audio_ctl", lambda: (1.0, True))
    calls = saves(mfr)
    _, rigs, _, live = MAKERS[mfr]
    with web_app(tmp_path, mfr=mfr) as w:
        svc = _svc(w, mfr)
        del calls[:]
        svc._slots_cmd(svc.SLOTS_LIST, "list")
        svc._slots_cmd(svc.SLOTS_LOAD, "Game/quick")
        got = [c for c in calls if c[0][0] != "status.sh"]
        assert got[0][0] == ("../xbox_emu/boxslots.sh", rigs, "list")
        assert got[1][0] == ("../xbox_emu/boxload.sh", rigs, "Game/quick")
        env = got[1][1]
        assert "PAD_VISIBLE=1" in env
        # muted: a rig with live sound reads the file, the others stay silent
        assert ("PAD_AUDIO=1" if live else "PAD_AUDIO=0") in env
        assert any(e.startswith("PAD_AUDIO_CTL=") for e in env) is live


@pytest.mark.parametrize("mfr", MAKERS)
def test_a_game_started_without_the_tick_says_what_to_do(saves, monkeypatch,
                                                         tmp_path, mfr):
    from pinball_decryptor.webui import compat
    saves(mfr)
    said = []
    monkeypatch.setattr(compat.messagebox, "showinfo", lambda t, m: said.append(m))
    with web_app(tmp_path, mfr=mfr) as w:
        svc = _svc(w, mfr)
        svc._running = lambda: True
        svc._boxed = False
        svc.slot_save()
        assert said and "Tick Allow save states" in said[0]


@pytest.mark.parametrize("mfr", MAKERS)
def test_the_window_asks_a_saved_game_as_root(saves, tmp_path, mfr):
    calls = saves(mfr)
    with web_app(tmp_path, mfr=mfr) as w:
        svc = _svc(w, mfr)
        svc._run_status = lambda cmd: {"boxed": "1", "running": "1"}
        del calls[:]
        svc._box_status()
        assert ("status.sh",) in [c[0] for c in calls]
        assert svc._window_env()["PAD_BOXED"] == "1"
        svc._run_status = lambda cmd: {"boxed": "0", "running": "1"}
        svc._box_status()
        assert svc._window_env() is None


def test_a_load_frees_the_start_button_again(saves, tmp_path):
    saves("ap")
    with web_app(tmp_path, mfr="ap") as w:
        svc = _svc(w, "ap")
        ran, opened = [], []
        svc._slot_run = lambda args, what: ran.append(args) or 0
        svc._open_switches = lambda info=None: opened.append(1)
        svc._slot_load("Houdini/quick")
        end = time.time() + 5
        while svc._busy and time.time() < end:
            time.sleep(0.02)
        assert ran == [("boxload.sh", "Houdini/quick")] and opened
        assert not svc._busy


def test_a_pinball_brothers_load_switches_to_the_saves_own_rig(saves, tmp_path):
    saves("pb")
    with web_app(tmp_path, mfr="pb") as w:
        svc = _svc(w, "pb")
        svc._before_load("Alien/quick")
        assert svc._kind == "pbio"
        svc._before_load("Predator/quick")
        assert svc._kind == "pb"


# ------------------------------------------------------------------ the rest
def test_the_matrix_says_why_jjp_cannot():
    import sys
    sys.path.insert(0, os.path.join(REPO, "scripts"))
    try:
        parity = importlib.import_module("parity")
    finally:
        sys.path.pop(0)
    rows = [c for c in parity.CANT if c[0] == "Emulator save states"]
    assert rows and rows[0][1] == {"JJP"} and "debugger" in rows[0][2]


@pytest.mark.parametrize("f", ["pinball_decryptor.iss", "build_linux.sh",
                               "build_macos.sh"])
def test_every_package_ships_the_scripts(f):
    assert "xbox_emu" in _read("installer", f)


def test_every_rig_the_tabs_name_is_in_the_scripts_table():
    table = _read("tools", "xbox_emu", "boxrigs.sh")
    for _, rigs, _, _ in MAKERS.values():
        for rig in rigs.split(","):
            assert re.search(r"^\s+%s\) R_ROOT=" % rig, table, re.M), rig
            d = os.path.join(TOOLS, rig + "_emu")
            assert any("box_hook " in _read(d, f) for f in os.listdir(d)
                       if f.endswith("path.sh")), rig


@pytest.mark.skipif(not BASH or sys.platform == "darwin",
                    reason="the rig's scripts run on Linux: they speak GNU sed/du/df")
def test_two_rigs_make_one_list():
    t = TOOLS.replace("\\", "/")
    head = 'T="%s"\n' % t
    if re.match(r"^[A-Za-z]:/", t):     # Git Bash says /c/, WSL's bash /mnt/c/
        d, rest = t[0].lower(), t[2:]
        head = 'T=/mnt/%s%s; [ -d "$T" ] || T=/%s%s\n' % (d, rest, d, rest)
    out = subprocess.run([BASH, "-c", head + r'''
id() { echo 0; }; export -f id        # (it asks for root; scratch folders need none)
W=$(mktemp -d); export PB_ROOT=$W/pb PBIO_ROOT=$W/pbio
mk() { mkdir -p "$1"; printf 'label=%s\ntitle=x\nname=%s\nepoch=5\n' "$2" "$3" > "$1/slot.meta"
       head -c 1000 /dev/zero > "$1/slot.tar.zst"; echo 'slot 0' > "$1/restore.env"; }
mk "$W/pb/saves/predator/quick" one Predator
mk "$W/pbio/saves/alien/quick" two Alien
S="$T/xbox_emu/boxslots.sh"
bash "$S" pb,pbio list
bash "$S" pb,pbio label alien/quick "new name"
grep label= "$W/pbio/saves/alien/quick/slot.meta"
bash "$S" pb,pbio delete ../../etc; echo "bad=$?"
bash "$S" pb,pbio delete alien/quick
[ -d "$W/pbio/saves/alien/quick" ] || echo gone
[ -d "$W/pb/saves/predator/quick" ] && echo kept
bash "$S" nosuch list; echo "rig=$?"
rm -rf "$W"
'''], capture_output=True, text=True, timeout=60)
    o = out.stdout
    assert re.search(r"^slot\|predator/quick\|\d+\|Predator\|one ?\|5", o, re.M), o + out.stderr
    assert re.search(r"^slot\|alien/quick\|\d+\|Alien\|two ?\|5", o, re.M), o
    assert len(re.findall(r"^total\|", o, re.M)) == 1
    assert "label=new name" in o and "gone" in o and "kept" in o
    assert "bad=0" not in o and "rig=2" in o


def test_a_saved_dutch_pinball_window_has_its_keys(tmp_path, monkeypatch):
    """Its rig keeps a key per switch, not a key map like the others."""
    import json
    import sys
    monkeypatch.setattr(sys, "path", [os.path.join(TOOLS, "xbox_emu")] + sys.path)
    boxview = importlib.import_module("boxview")
    table = tmp_path / "switches.json"
    table.write_text(json.dumps({"switches": [
        {"n": 4, "key": "1"}, {"n": 7, "key": "LShift"},
        {"n": 8, "key": "LShift"}, {"n": 9, "key": ""}]}))
    got = {tuple(k["codes"]): k["ns"] for k in boxview.keymap_from_dp(str(table))}
    assert got == {("Digit1", "Numpad1"): [4], ("ShiftLeft",): [7, 8]}


@pytest.mark.skipif(BASH is None, reason="needs bash")
def test_a_barrels_of_fun_window_is_titled_with_the_games_name():
    rigs = _read("tools", "xbox_emu", "boxrigs.sh")
    assert "box_name" in rigs
    for script in ("box.sh", "boxsave.sh"):
        assert "$(box_name)" in _read("tools", "xbox_emu", script)
    dune = _read("tools", "bof_emu", "profiles", "dune.json")
    assert re.search(r'^ "title": "Dune",$', dune, re.M)


def test_split_screens_win_over_save_states(saves, monkeypatch, tmp_path):
    """Barrels of Fun's split shows parts of the game's own window, which a
    game that can be saved has none of."""
    from pinball_decryptor.webui import compat
    saves("bof")
    said, ended = [], []
    monkeypatch.setattr(compat.messagebox, "showinfo", lambda t, m: said.append(m))
    with web_app(tmp_path, mfr="bof") as w:
        svc = _svc(w, "bof")
        svc.saves_var.set(True)
        assert svc._run_saves_env([]) == ["PAD_SAVES=1", "PAD_WARM=1"]
        assert svc._run_saves_env(["PAD_BOF_SPLIT=1"]) == []
        svc._running, svc._boxed, svc._split_proc = (lambda: True), False, object()
        svc.slot_save()
        svc._split_proc = None
        assert "Untick Show each display" in said[0]
        svc._split_end = lambda: ended.append(1)
        svc._busy = True
        svc._slot_load("Dune/quick")        # something else is under way: left alone
        assert ended == []
