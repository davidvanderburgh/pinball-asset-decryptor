"""PAD-2414: the emulator's start shown as steps on every maker's rig.

Each reader is fed the lines its rig's script prints, for a first start (with
the work ahead of it), a warm one, and one that breaks."""

import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from pinball_decryptor.core.boot_steps import LineBoot
from pinball_decryptor.plugins.ap.boot_steps import ApBoot
from pinball_decryptor.plugins.bof.boot_steps import BofBoot
from pinball_decryptor.plugins.cgc.boot_steps import CgcBoot
from pinball_decryptor.plugins.dp.boot_steps import DpBoot
from pinball_decryptor.plugins.jjp.boot_steps import JjpBoot
from pinball_decryptor.plugins.pb.boot_steps import PbBoot
from pinball_decryptor.plugins.spooky.boot_steps import PinheckBoot, SpookyBoot
from pinball_decryptor.plugins.stern.boot_steps import Spike1Boot, Spike3Boot
from tests.webui_harness import web_app


def lit(boot, lines):
    """The steps *lines* light, in order, each once."""
    seen = [boot.key]
    for text in lines:
        boot.line(text)
        if boot.key != seen[-1]:
            seen.append(boot.key)
    return seen


def labels(boot):
    return [s.label for s in boot.steps]


STARTS = [
    # reader, first start, what it lights, warm start, what that lights
    (DpBoot, ["== Prepare ==", "progress 40", "== Game ==", "Ready: The Big Lebowski", "== Ready =="],
     ["start", "copy", "game", "check", "ready"],
     ["== Prepare ==", "== Game ==", "Ready: The Big Lebowski", "== Ready =="],
     ["start", "game", "check", "ready"]),
    (ApBoot, ["== Setup ==", "note: first start - setting up", "== Prepare ==", "decrypting hw.pkg", "progress 75",
              "== Game ==", "Ready: Hot Wheels", "== Ready =="],
     ["start", "setup", "unpack", "game", "check", "ready"],
     ["== Setup ==", "== Prepare ==", "== Game ==", "Ready: Hot Wheels", "== Ready =="],
     ["start", "game", "check", "ready"]),
    (BofBoot, ["== Decrypt ==", "progress 40", "== Boards ==", "== Game ==", "pid=42", "== Ready =="],
     ["start", "decrypt", "start", "game", "boards", "ready"],
     ["== Decrypt ==", "== Boards ==", "== Game ==", "pid=42", "== Ready =="],
     ["start", "game", "boards", "ready"]),
    (PbBoot, ["== Setup ==", "== Unpack ==", "progress 40", "== Board ==", "== Game ==", "== Ready =="],
     ["start", "setup", "unpack", "start", "game", "ready"],
     ["== Unpack ==", "== Board ==", "== Game ==", "== Ready =="],
     ["start", "game", "ready"]),
    (SpookyBoot, ["Setting up the games' Python", "== Unpack ==", "progress 40", "== Board ==", "== Game ==",
                  "== Ready =="],
     ["start", "setup", "unpack", "start", "game", "ready"],
     ["== Unpack ==", "== Board ==", "== Game ==", "== Ready =="],
     ["start", "game", "ready"]),
    (CgcBoot, ["== Unpack ==", "progress 5", "progress 80", "== Game ==", "== Ready =="],
     ["start", "unpack", "game", "ready"],
     ["== Unpack ==", "== Game ==", "== Ready =="], ["start", "game", "ready"]),
    (PinheckBoot, ["== Unpack ==", "== Game ==", "== Ready =="], ["start", "unpack", "game", "ready"],
     ["== Game ==", "== Ready =="], ["start", "game", "ready"]),
]


@pytest.mark.parametrize("make,cold,cold_lit,warm,warm_lit", STARTS, ids=[s[0].__name__ for s in STARTS])
def test_lines_light_the_steps(make, cold, cold_lit, warm, warm_lit):
    b = make()
    assert lit(b, cold) == cold_lit and b.done
    b = make()
    before = labels(b)
    assert lit(b, warm) == warm_lit
    assert labels(b) == before            # nothing was unpacked: no step for it


def test_the_words_carry_the_percent():
    b = ApBoot()
    b.line("progress 20")
    assert b.words == "Decrypting the game… 20%"
    b.line("progress 75")
    assert b.words == "Unpacking the game… 75%"


JJP = ["  sda3: restoring 9.1 GB", "  sda3: 40%", "== jail ==", "== dongle ==", "== boards ==",
       "== game (gui) =="]


def test_jjp_is_ready_when_its_lamps_move_not_when_the_script_ends():
    b = JjpBoot()
    assert lit(b, JJP) == ["start", "restore", "machine", "game"]
    # a measured Guns N' Roses boot: lamps set once at power-up, then nothing
    # until its light show starts with its first picture
    for lamps in (0, 0, 20, 34, 34, 34, 34, 1550):
        b.status({"game_procs": "3", "led_writes": str(lamps)})
        assert b.under_way, lamps
    b.status({"game_procs": "3", "led_writes": "32727"})
    assert b.done
    assert "Restore image" not in labels(JjpBoot()) and lit(JjpBoot(), JJP[2:]) == ["start", "machine", "game"]


def test_jjp_at_the_boot_menu_waits_for_a_pick():
    b = JjpBoot()
    lit(b, JJP[2:])
    for _ in range(20):
        b.status({"game_procs": "0", "selector_procs": "1"})
    assert b.under_way and "pick a game" in b.words


def test_jjp_restart_ignores_the_old_games_lamps():
    b = JjpBoot(restart=True)
    assert b.key == "game"
    for lamps in (500, 0, 34, 34, 900):
        b.status({"game_procs": "1", "led_writes": str(lamps)})
        assert b.under_way, lamps
    b.status({"game_procs": "1", "led_writes": "9000"})
    assert b.done


def test_spike1_is_ready_when_the_boards_answer():
    b = Spike1Boot()
    assert lit(b, ["Setup: building", "Extracting the game", "Game starting under the emulator", "READY"]) == [
        "start", "setup", "unpack", "boot"]
    b.status({"game_procs": "1", "dmd_frames": "0"})
    assert b.key == "boot"
    b.status({"game_procs": "1", "dmd_frames": "4"})
    assert b.key == "nodes"
    b.status({"game_procs": "1", "dmd_frames": "9", "nodes_registered": "1"})
    assert b.done


@pytest.mark.parametrize("make", [JjpBoot, Spike1Boot])
def test_a_game_that_dies_before_ready_fails_the_step(make):
    b = make()
    for _ in range(LineBoot.GONE_READINGS - 1):
        b.status({"game_procs": "0"})
    assert b.under_way                    # a moment without a game is not the end
    b.status({"game_procs": "0"})
    assert b.failed and "closed before it was ready" in b.words


def test_spike3_full_boot():
    b = Spike3Boot()
    assert lit(b, ["s3launch: decrypting the card", "s3launch: building the Spike 3 rig",
                   "s3launch: starting slot 4", "[s3run] progress boot 60 Starting the game",
                   "[s3run] progress nodes 80 Node boards 3 of 9", "[s3run] progress run 100 Running"]) == [
        "start", "copy", "setup", "boot", "nodes", "ready"]
    assert "Guided Setup" not in labels(b)


def test_spike3_guided_setup_boot_menu_and_save_state():
    b = Spike3Boot()
    b.line("s3launch: starting slot 4")
    b.line("[s3run] progress nodes 98 Guided Setup is waiting for you")
    assert labels(b)[-2:] == ["Guided Setup", "Ready"] and b.key == "guided"
    b = Spike3Boot()
    lit(b, ["s3launch: starting slot 4", "[s3run] multi-boot card: the menu runs first"])
    assert b.key == "menu"
    b.line("[s3run] progress boot 60 Starting the game")
    assert b.key == "menu"                # no game until one is picked
    b.line("[s3run] progress nodes 80 Node boards")
    assert b.key == "nodes"
    b = Spike3Boot()
    assert lit(b, ["s3launch: unpacking save state 2", "s3launch: starting slot 4",
                   "[s3run] progress run 100 Running"])[-1] == "ready"
    assert "Node boards" not in labels(b)


def test_spike3_from_the_saved_boot():
    """PAD-2381: a start that skips the boot is one step, and a full boot again when it would not load."""
    opening = ["s3launch: starting slot 4", "[s3run] Starting from the saved boot: nothing changed since then.",
               "[s3run] progress boot 50 Loading the saved boot"]
    b = Spike3Boot()
    assert lit(b, opening + ["[s3run] progress run 100 Running - the game is in attract"])[-2:] == ["saved", "ready"]
    assert labels(b) == ["Start", "Saved boot", "Ready"] and b.kind == "From the saved boot"
    b = Spike3Boot()
    assert lit(b, opening + ["[s3run] Booting: the saved boot would not load.",
                             "[s3run] progress boot 60 Starting the game",
                             "[s3run] progress nodes 80 Node boards 3 of 9",
                             "[s3run] progress run 100 Running"])[-4:] == ["saved", "boot", "nodes", "ready"]
    assert b.kind == "Full boot"


def test_spike3_says_why_it_ended():
    b = Spike3Boot()
    b.line("s3launch: failed - no key for this card")
    assert b.why == "The game did not start: no key for this card."
    b.line("[s3run]   5 = DISPATCH TIMEOUT")
    assert "dispatch timeout" in b.why
    assert b.status({"running": "1"}) is False and not b.new_game({})


# ------------------------------------------------------------ in the tab
TABS = [("dp", DpBoot), ("ap", ApBoot), ("bof", BofBoot), ("pb", PbBoot), ("spooky", SpookyBoot), ("jjp", JjpBoot),
        ("cgc", CgcBoot)]


@pytest.mark.parametrize("mfr,make", TABS, ids=[t[0] for t in TABS])
def test_the_tab_shows_and_fails_a_start(mfr, make, tmp_path, monkeypatch):
    from pinball_decryptor.webui import theme
    monkeypatch.setattr(theme, "detect_system_theme", lambda: "light")
    with web_app(tmp_path, mfr=mfr) as w:
        ns = "emulate_" + mfr
        svc = w.window.service(ns)

        def go():
            svc._boot_begin(make)
            svc._boot_line("== Game ==" if mfr != "jjp" else "== game (gui) ==")
            b = svc.get("boot")
            assert b["key"] == "game" and not b["done"] and not b["failed"]
            svc._boot_script_done()
            assert svc.get("boot")["done"] is not make.WAITS
            # a script that could not even start (no return code) is no success
            svc._boot_begin(make)
            assert svc._start_over(None, "") is False
        w.run(go)
        w.run(lambda: None)
        b = w.state(ns)["boot"]
        assert b["failed"] and b["words"]


@pytest.mark.skipif(sys.platform == "darwin", reason="the rig's scripts run on Linux; a Mac's own bash is 3.2")
def test_every_rig_script_parses():
    """An apostrophe inside ``"${NAME:-...}"`` kept Alice's Adventures in
    Wonderland from starting: nothing had read that script but its own run."""
    if not shutil.which("bash"):
        pytest.skip("no bash here")
    scripts = sorted((Path(__file__).parents[1] / "tools").glob("*_emu/*.sh"))
    assert len(scripts) > 50

    def parse(sh):
        # A script that does not parse always says where. A busy PC can fail to
        # start bash at all, which says nothing: only that is tried again.
        for _ in range(4):
            r = subprocess.run(["bash", "-n"], input=sh.read_bytes(), capture_output=True)
            if not r.returncode or r.stderr.strip():
                break
        return r.returncode and "%s: %s" % (sh.name, r.stderr.decode(errors="replace"))
    with ThreadPoolExecutor(8) as pool:
        assert [bad for bad in pool.map(parse, scripts) if bad] == []


@pytest.mark.parametrize("era, traffic, up", [
    ("early", "550002000 0fe00 880111", 0),                 # the one board being set up
    ("early", "880111 8802890 0 8801ff 000000", 1),         # then asked how it is, for good
    ("later", "8801ff", 0),
    ("later", "880211 65", 1),
])
def test_spike1_status_reads_both_eras_boards(era, traffic, up, tmp_path):
    """A 2012 card's boards never sent what status.sh looked for, so its start
    stayed on Node boards for as long as the game ran."""
    if sys.platform == "win32" or not shutil.which("bash"):
        pytest.skip("the rig's scripts run on Linux")
    (tmp_path / "s1era").write_text(era + "\n")
    (tmp_path / "ttyS4.cap").write_bytes(bytes.fromhex(traffic.replace(" ", "")))
    script = Path(__file__).parents[1] / "tools" / "spike1_emu" / "status.sh"
    out = subprocess.run(["bash", str(script)], capture_output=True, text=True,
                         env=dict(os.environ, S1_WORK=str(tmp_path))).stdout
    assert "nodes_registered=%d\n" % up in out


def test_a_hidden_tab_leaves_the_footer_alone(tmp_path, monkeypatch):
    """Stern has two Emulate tabs; the Spike 2 one wrote its step names over a
    Spike 1 start's."""
    with web_app(tmp_path, mfr="stern") as w:
        svc = w.window.service("emulate")
        seen = []
        monkeypatch.setattr(w.window, "set_emulate_phases", seen.append)
        monkeypatch.setattr(svc, "_tab_visible", lambda: False)
        w.run(svc._paint_footer)
        assert seen == []
        monkeypatch.setattr(svc, "_tab_visible", lambda: True)
        w.run(svc._paint_footer)
        assert seen
