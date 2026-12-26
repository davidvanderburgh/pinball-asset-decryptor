"""PAD-2513: remote buttons on Chicago Gaming games.

The library itself (tools/cgc_emu/cgc_buttons.c) is proven on the rig, in the real Medieval Madness and Cactus Canyon
programs; these hold what the app does with it."""
import hashlib
import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from pinball_decryptor.core import card_extras, network_apply, remote_buttons as B, ssh_cgc as C
from pinball_decryptor.plugins.cgc import remote_access as RA, score_feed as SF
from tests.webui_harness import web_app

ROOT = Path(__file__).resolve().parents[1]
MM, PF, CC117 = "/home/debian/emumm", "/home/ubuntu/pin", "/opt/pin"
START_SH = b"#!/bin/sh\nBIN_NAME=./emumm\ncd /home/debian/emumm\n\tnice -n -20 $BIN_NAME &\n"
OPEN, SHUT = "0001000000000000", "0000000000000000"            # bytes: bit 8 is the second one's first


class Maker:
    def __init__(self, key, era=""):
        self.key, self._era = key, era


# ---- the library -------------------------------------------------------------------------------------------------
def test_the_shipped_library_is_built_from_the_source_here():
    spec = importlib.util.spec_from_file_location("cgc_build_buttons", os.path.join(SF.tools_dir(), "build_buttons.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with open(os.path.join(SF.tools_dir(), "cgc_buttons.sha256"), encoding="ascii") as f:
        assert f.read().strip() == mod.source_hash(), "run tools/cgc_emu/build_buttons.py and commit both files"


def test_the_library_and_the_app_agree_on_files_and_bits():
    so = RA.buttons_library()
    assert so[:4] == b"\x7fELF" and so[18:20] == b"\x28\x00"                 # an ARM object
    versions = {bytes(v) for v in __import__("re").findall(rb"GLIBC_[0-9.]+", so)}
    assert versions == {b"GLIBC_2.4"}                                        # every CGC system has at least this
    src = (ROOT / "tools/cgc_emu/cgc_buttons.c").read_text(encoding="utf-8")
    assert "/dev" in src and "pad-buttons" in src and B.CTL_CGC == "/dev/pad-buttons"
    assert B.BITS_CGC == {"back": 4, "minus": 5, "plus": 6, "enter": 7} and set(B.BITS_CGC) == set(B.BITS)


# ---- the script that starts the game -----------------------------------------------------------------------------
def test_the_start_script_gets_the_buttons_beside_the_feed_and_loses_each_alone():
    feed = C.hook_start(START_SH, True, MM)
    both = C.hook_buttons(feed, True, MM)
    assert both.count(b"LD_PRELOAD=") == 2 and C.hook_buttons(both, True, MM) == both
    assert both.splitlines()[-1] == START_SH.splitlines()[-1]                # both before the line that starts the game
    assert C.hook_buttons(both, False, MM) == feed
    assert C.hook_start(both, False, MM) == C.hook_buttons(START_SH, True, MM)
    assert C.hook_start(C.hook_buttons(both, False, MM), False, MM) == START_SH
    with pytest.raises(Exception, match="remote buttons"):
        C.hook_buttons(b"#!/bin/sh\n./emumm\n", True, MM)


def test_the_buttons_alone_bring_no_login_folders():
    files = C.buttons_files(MM)
    cmds = C.debugfs_commands(files, {n: "/tmp/x/" + n for n in files}, files)
    assert [c for c in cmds if c.startswith("mkdir")] == ["mkdir %s/pad_mods" % MM]
    both = dict(files, **C.feed_files(MM))
    cmds = C.debugfs_commands(both, {n: "/tmp/x/" + n for n in both}, both)
    assert cmds.count("mkdir %s/pad_mods" % MM) == 1


# ---- what a project asks for -------------------------------------------------------------------------------------
def test_games_that_cannot_have_them_are_refused_by_name(tmp_path):
    want = {"config": None, "network": False, "feed": None, "buttons": True}
    with pytest.raises(RA.RemoteAccessError, match="Pulp Fiction"):
        RA.check_root(want, PF)
    with pytest.raises(RA.RemoteAccessError, match="1.1.7"):
        RA.check_root(want, CC117)
    RA.check_root(want, MM)
    RA.check_root(dict(want, buttons=False), PF)
    assert not C.buttons_refusal(MM) and C.buttons_refusal(PF) == C.BUTTONS_REFUSED


def test_the_build_itself_refuses_too_when_the_folder_is_only_known_late():
    """An installer card's folder is not known at the early check: buttons were once left out without a word."""
    want = {"config": None, "network": False, "feed": None, "buttons": True}
    for root, name in ((PF, "Pulp Fiction"), (CC117, "1.1.7")):
        with pytest.raises(RA.RemoteAccessError, match=name):
            RA.apply(None, "part.img", want, "pulp_fiction", [], root)


def test_a_plan_says_on_off_or_never_set(tmp_path):
    assert RA.plan(str(tmp_path)) is None
    for on in (True, False):
        card_extras.save_buttons(str(tmp_path), on)
        got = RA.plan(str(tmp_path))
        assert got["buttons"] is on and got["feed"] is None


# ---- the machine's answer ----------------------------------------------------------------------------------------
@pytest.mark.skipif(not shutil.which("sh"), reason="needs a shell")
def test_the_question_run_by_a_shell_tells_a_cgc_machine(tmp_path):
    def ask():
        script = B.STATUS.replace(C.GAME_FILE, "game").replace(B.STATE_CGC, "state").replace(B.SO, "none.so")
        script = script.replace("/proc/uptime", "uptime")
        return B.parse_status(subprocess.run(["sh", "-c", script], cwd=tmp_path, capture_output=True, text=True,
                                             check=True).stdout)
    (tmp_path / "uptime").write_text("50.00 1.00\n", newline="\n")
    (tmp_path / "service.sh").write_bytes(START_SH)
    (tmp_path / "game").write_text("%s\n./service.sh\n" % MM, newline="\n")
    st = ask()
    assert st["platform"] == B.CGC and st["need"] == "build" and "Write or Send" in st["reason"]
    (tmp_path / "service.sh").write_bytes(C.hook_buttons(START_SH, True, MM))
    assert ask()["need"] == "wait"
    (tmp_path / "state").write_text("4990 %s\n" % OPEN, newline="\n")
    assert ask() == dict(ready=True, door_open=True, reason="", need="", platform=B.CGC)
    (tmp_path / "state").write_text("4990 %s\n" % SHUT, newline="\n")
    assert ask()["need"] == "door"
    (tmp_path / "state").unlink()
    (tmp_path / "game").write_text("%s\n/home/ubuntu/startup.sh\n" % PF, newline="\n")
    assert "Pulp Fiction" in ask()["reason"]


def test_a_press_uses_the_librarys_own_bits_file_and_door():
    assert '"80 $((u + 15)) 8 1" > /dev/pad-buttons' in B.press_script("enter", platform=B.CGC)
    assert '"50 $((u + 15)) 8 1"' in B.press_script(["plus", "back"], platform=B.CGC)


# ---- who is offered them -----------------------------------------------------------------------------------------
def test_the_offer():
    assert B.platform_of(Maker("cgc")) == B.CGC and B.offered(Maker("cgc"))
    assert B.platform_of(Maker("stern", "spike2")) == B.SPIKE2 and B.platform_of(Maker("stern", "spike3")) == B.SPIKE3
    assert B.platform_of(Maker("jjp")) == B.RUNTIME and not B.offered(Maker("stern", "spike1")) and not B.offered(None)
    assert any("cgc_buttons.so" in r[1] for r in B.details(B.CGC))
    assert network_apply.ways("buttons_built") != network_apply.ways("buttons")


def test_the_network_tab_has_a_page_of_buttons_without_the_screen(tmp_path):
    with web_app(tmp_path, mfr="cgc") as w:
        project = tmp_path / "project"
        project.mkdir()
        w.run(w.window.write_assets_var.set, str(project))
        w.run(w.window.service("network").on_show)
        st = w.state("network")
        page = next(x for x in st["subs"] if x["key"] == "screen")
        assert page["label"] == "Remote buttons" and not page["on"]
        assert st["buttons_offered"] and st["buttons_supported"]
        assert st["ways"]["buttons"] == network_apply.ways("buttons_built")
        assert w.call("network.configure_buttons", True, str(project))
        assert card_extras.load_buttons(str(project)) == {"enabled": True}
        assert next(x for x in w.state("network")["subs"] if x["key"] == "screen")["on"]
