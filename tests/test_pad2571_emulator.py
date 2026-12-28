"""PAD-2571: Pinball 2000 on the Emulate tab, and what its rig (tools/p2k_emu) and the tab agree on.

The real games are proven on the rig; nothing of them is here."""

import json
import os
import re
import sys
import zipfile

import pytest

from pinball_decryptor.plugins.pinball2000 import chips, machine
from pinball_decryptor.plugins.pinball2000.boot_steps import Pinball2000Boot
from pinball_decryptor.webui import emulate_pinball2000_core as core
from pinball_decryptor.webui import macbox
from tests.webui_harness import web_app

NS = "emulate_pinball2000"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "p2k_emu")


def _keys():
    with open(os.path.join(RIG, "keys.json"), encoding="utf-8") as f:
        return json.load(f)


def _src(name):
    with open(os.path.join(RIG, name), encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def full(tmp_path, monkeypatch):
    monkeypatch.setattr(machine, "GAME_CHIP", 64)

    def make(name="rfm.zip", numbers=("u100", "u101"), prefix=""):
        path = tmp_path / name
        with zipfile.ZipFile(path, "w") as z:
            for n in numbers:
                z.writestr("%s%s.rom" % (prefix, n), b"x" * 64)
        return str(path)
    return make


# ---------------------------------------------------------------- the file
def test_a_whole_machines_chips_can_be_played(full):
    path = full()
    assert core.supported_file(path) and core.kinds_to_try(path) == ["p2k"]
    assert core.title_of(path) == "Revenge From Mars"
    assert core.title_of(full("my chips.zip", prefix="swe1_")) == "Star Wars Episode I"
    assert core.title_of(full("mine.zip")) == ""


def test_the_sound_chips_alone_can_not(full, tmp_path):
    path = full("sounds.zip", numbers=("u109", "u110"))
    assert not core.supported_file(path) and core.kinds_to_try(path) == []
    assert "U100" in core.refusal(path)
    broken = tmp_path / "broken.zip"
    broken.write_bytes(b"PK\3\4 not a zip")
    assert not core.supported_file(str(broken))
    assert not core.supported_file(str(tmp_path / "gone.zip")) and not core.supported_file("")


def test_half_dumps_are_refused_with_the_reason(tmp_path, monkeypatch):
    path = str(tmp_path / "swEP1.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for i in range(8):
            z.writestr("sw1_u10%d.322" % i, bytes(0x400000))
    assert core.kinds_to_try(path) == []
    assert "U100-U107 are cut in half" in core.refusal(path)
    monkeypatch.setattr(core, "can_run", lambda: True)
    with web_app(tmp_path, mfr="pinball2000") as w:
        svc = w.window.service(NS)
        assert svc.file_path() == ""
        # picked on Extract only: Start still says what is wrong with it
        w.window.extract_input_var.set(path)
        assert svc.file_path() == path


# ---------------------------------------------------------------- the rig
def test_the_shipped_rig_is_complete(monkeypatch):
    monkeypatch.delenv("PAD_P2K_EMU_DIR", raising=False)
    assert core.rig_available()


def test_every_exit_code_of_the_rig_has_its_words():
    said = re.search(r"# Exit: (.*?)\nset -u", _src("watch.sh"), re.S).group(1)
    codes = {int(n) for n in re.findall(r"\b(\d) ", said)} - {0, 2}
    assert codes == set(core.EXIT_TEXT) - {macbox.UNSEEN}    # a Mac's box has one more


def test_pad_carries_no_copy_of_the_emulator():
    """It has no licence: the user's PC downloads the one checked release."""
    names = [f for _d, _s, files in os.walk(RIG) for f in files]
    assert not [n for n in names if "qemu" in n.lower() or n.endswith((".tar.gz", ".rom"))]
    assert re.search(r"[0-9a-f]{64}", _src("encore.py"))


@pytest.mark.parametrize("game", sorted(chips.GAMES))
def test_each_key_and_ball_switch_is_used_once(game):
    table = _keys()
    mine = table[game]
    assert mine["title"] == chips.GAMES[game]
    fixed = {**{q: int(n) for n, q in table["cabinet"].items()},
             **mine["trough"], **mine["lane"], **mine["clear"]}
    assert len(set(fixed.values())) == len(fixed)            # one key per switch
    letters = [k for k, _n, _d in mine["keys"]]
    assert len(set(letters)) == len(letters) and "C" not in letters and "S" not in letters
    assert len(mine["trough"]) == mine["balls"]


# ---------------------------------------------------------------- the tab
def test_the_keys_card_lists_both_kinds_of_key():
    assert [g["title"] for g in core.keys_for("")] == ["Any game"]
    any_game, mine = core.keys_for("Star Wars Episode I")
    assert {"key": "C", "does": "Coin"} in any_game["rows"]
    assert mine["title"] == "Star Wars Episode I"
    assert {"key": "L", "does": "Launch button"} in mine["rows"]


def test_a_start_reads_as_steps():
    boot = Pinball2000Boot()
    seen = []
    for line in ("== Emulator ==", "progress 40", "== Chips ==", "== Game ==", "== Ready =="):
        boot.line(line)
        seen.append(boot.key)
        if line.startswith("progress"):
            assert boot.words == "Downloading the emulator… 40%"
    assert seen == ["start", "setup", "setup", "game", "ready"]


def test_the_tab_is_there_with_its_own_words(tmp_path):
    with web_app(tmp_path, mfr="pinball2000") as w:
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert tabs[NS]["visible"] and not tabs["emulate_cgc"]["visible"]
        s = w.state(NS)
        assert s["supported"] == ["Revenge From Mars", "Star Wars Episode I"]
        assert not s["save_states"] and s["playfield"] is False
        assert [c["label"] for c in s["cells"]] == ["Game", "Balls", "Window", "Memory", "Uptime"]
        assert [g["title"] for g in s["keys"]] == ["Any game"]


def test_the_keys_follow_the_picked_file_and_the_running_game(tmp_path, full, monkeypatch):
    monkeypatch.setattr(core, "can_run", lambda: True)
    with web_app(tmp_path, mfr="pinball2000") as w:
        svc = w.window.service(NS)
        w.window.pinball2000_emulate_file_var.set(full())
        svc._apply({"wsl": "1", "running": "0"})
        assert w.state(NS)["keys"][1]["title"] == "Revenge From Mars"
        svc._apply({"wsl": "1", "running": "1", "attract": "1", "balls": "3/0/1",
                    "title_name": "Star Wars Episode I"})
        s = w.state(NS)
        assert s["keys"][1]["title"] == s["game"] == "Star Wars Episode I"
        assert "in play 1" in {c["key"]: c["value"] for c in s["cells"]}["balls"]
        assert svc._open_switches({"switches_json": "x"}) is False


def test_it_runs_on_windows_and_a_mac(monkeypatch):
    for plat, ok in (("win32", True), ("darwin", True), ("linux", False)):
        monkeypatch.setattr(sys, "platform", plat)
        assert core.platform_ok() is ok


def test_the_games_sound_reaches_the_relays_pipe_through_alsa():
    """SDL 2.30's file driver refuses a pipe, and the game then plays silent;
    ALSA needs its own ``null`` device spelled out in the config."""
    with open(os.path.join(ROOT, "tools", "p2k_emu", "run_game.sh"), encoding="utf-8") as f:
        text = f.read()
    assert "SDL_DISKAUDIOFILE=$P2K_RIG/audio.fifo" not in text
    assert "SDL_AUDIODRIVER=alsa" in text
    assert "pcm.null { type null }" in text
