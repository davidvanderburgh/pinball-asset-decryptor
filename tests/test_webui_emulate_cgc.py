"""The Emulate tab on Chicago Gaming (webui/tabs/emulate_cgc.py, PAD-2382),
without ever touching a rig: the harness sets PAD_UI_NO_RIG, conftest points
both rig dirs at an empty directory, and the tests that need more stub it."""

import os
import subprocess
import time

import pytest

from tests.webui_harness import web_app

NS = "emulate_cgc"
MBR = b"\0" * 510 + b"\x55\xaa"


def _svc(w):
    return w.window.service(NS)


@pytest.fixture(autouse=True)
def _no_theme_probe(monkeypatch):
    """macOS asks for the theme through subprocess, which tests here spy on."""
    from pinball_decryptor.webui import theme
    monkeypatch.setattr(theme, "detect_system_theme", lambda: "light")


@pytest.fixture
def rig(monkeypatch):
    from pinball_decryptor.webui import emulate_cgc_core as core
    monkeypatch.setattr(core, "rig_available", lambda kind=None: True)
    monkeypatch.setattr(core, "platform_ok", lambda: True)


@pytest.fixture
def starts(rig, monkeypatch):
    """Every watch.sh the tab would run; ``answers`` are its exit codes."""
    from pinball_decryptor.webui import emulate_cgc_core as core
    from pinball_decryptor.webui.tabs import emulate_cgc as tab

    class Starts(list):
        answers = []
    seen = Starts()
    monkeypatch.setattr(core, "rig_cmd_root",
                        lambda *a, **k: seen.append((a, k)) or ["true"])
    monkeypatch.setattr(tab.EmulateCGCTab, "_refuse_off", lambda self: False)
    monkeypatch.setattr(
        tab.EmulateCGCTab, "_run_streaming",
        lambda self, *a, **k: seen.answers.pop(0) if seen.answers else 1)
    return seen


def _wait(until):
    end = time.time() + 5
    while not until() and time.time() < end:
        time.sleep(0.02)
    assert until()


def _image(tmp_path, name):
    f = tmp_path / name
    f.write_bytes(MBR)
    return str(f)


# ------------------------------------------------------------------ gating
def test_cgc_shows_the_tab_and_says_what_it_runs(rig, tmp_path):
    with web_app(tmp_path, mfr="cgc") as w:
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert tabs[NS]["visible"] and tabs[NS]["label"] == "Emulate"
        assert tabs[NS]["group"] == "Play"
        for other in tabs:
            if other.startswith("emulate") and other != NS:
                assert not tabs[other]["visible"], other
        s = w.state(NS)
        assert s["supported"] == ["Medieval Madness", "Attack From Mars",
                                  "Monster Bash", "Cactus Canyon",
                                  "Pulp Fiction"]
        assert s["go_label"] == "Start" and s["go_enabled"]
        assert [c["label"] for c in s["cells"]] == [
            "Game", "Balls", "Switches", "Lamps lit", "Window", "Memory",
            "Uptime"]


@pytest.mark.parametrize("mfr", ["stern", "spooky", "ap", "pb"])
def test_other_manufacturers_do_not_get_the_tab(tmp_path, mfr):
    with web_app(tmp_path, mfr=mfr) as w:
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert not tabs[NS]["visible"]


def test_a_missing_rig_says_so_and_greys_start(tmp_path):
    with web_app(tmp_path, mfr="cgc") as w:
        s = w.state(NS)
        assert not s["go_enabled"] and not s["rig_ok"]
        assert "tools/cgc_emu" in s["note"]


def test_the_shipped_rigs_are_complete(monkeypatch):
    """rig_available() checks the scripts the tab runs; the repo has them."""
    from pinball_decryptor.webui import emulate_cgc_core as core
    monkeypatch.delenv("PAD_CGC_EMU_DIR", raising=False)
    monkeypatch.delenv("PAD_CGCPF_EMU_DIR", raising=False)
    assert core.rig_available("cgc") and core.rig_available("cgcpf")
    assert core.rig_available()


def test_the_file_name_picks_the_rig(tmp_path):
    from pinball_decryptor.webui import emulate_cgc_core as core
    for name, title, kind in (
            ("MedievalMadness300Installer.img", "Medieval Madness", "cgc"),
            ("AttackFromMars100Installer.img", "Attack From Mars", "cgc"),
            ("MonsterBash103Installer.img", "Monster Bash", "cgc"),
            ("CactusCanyon_cc113_9-2-25_card.img", "Cactus Canyon", "cgc"),
            ("PulpFiction102Installer.img", "Pulp Fiction", "cgcpf")):
        path = _image(tmp_path, name)
        assert core.title_of(path) == title
        assert core.kinds_to_try(path) == [kind]
    # a name nobody knows: each rig looks inside
    assert core.kinds_to_try(_image(tmp_path, "my card.img")) == ["cgc", "cgcpf"]
    other = tmp_path / "game.upd"
    other.write_bytes(b"x")
    assert core.kinds_to_try(str(other)) == []


def test_browse_and_select_card(tmp_path):
    with web_app(tmp_path, mfr="cgc") as w:
        svc = _svc(w)
        w.window.extract_input_var.set(_image(tmp_path, "PulpFiction102Installer.img"))
        assert svc.file_path().endswith("PulpFiction102Installer.img")
        w.window.extract_input_var.set(r"E:\cards\pbq0210G.upd")
        assert svc.file_path() == ""
        f = _image(tmp_path, "MonsterBash103Installer.img")
        w.answers.append(f)
        assert w.call(NS + ".browse")
        assert w.window.cgc_emulate_file_var.get() == f
        assert svc.file_path() == f                    # its own field wins


def test_showing_the_tab_puts_up_its_ladder(tmp_path):
    with web_app(tmp_path, mfr="cgc") as w:
        w.call("ui.select_tab", NS)
        f = w.state("shell")["footer"]
        assert f["phases"] == ["Unpack", "Game", "Ready"]
        assert f["mode"] == "emulate"


# ------------------------------------------------------------------ start
def test_start_without_a_usable_file_runs_nothing(starts, tmp_path):
    with web_app(tmp_path, mfr="cgc") as w:
        w.call(NS + ".toggle")
        w.window.cgc_emulate_file_var.set(str(tmp_path / "gone.img"))
        w.call(NS + ".toggle")
        assert starts == [] and not _svc(w)._busy


def test_start_passes_sound_the_volume_control_and_the_title(starts, tmp_path):
    with web_app(tmp_path, mfr="cgc") as w:
        svc = _svc(w)
        assert svc.launch_file(_image(tmp_path, "PulpFiction102Installer.img"))
        _wait(lambda: starts and not svc._busy)
        (args, kw), = starts
        assert args[0] == "watch.sh" and kw["kind"] == "cgcpf"
        env = kw["env"]
        assert "PAD_TITLE=Pulp Fiction" in env and "PAD_AUDIO=1" in env
        assert any(e.startswith("PAD_AUDIO_CTL=") for e in env)
        assert not any(e.startswith("PAD_MODS=") for e in env)


def test_an_unknown_name_goes_to_the_second_rig(starts, tmp_path):
    """Exit 4 is "not this rig's game"; any other end is the answer."""
    with web_app(tmp_path, mfr="cgc") as w:
        svc = _svc(w)
        card = _image(tmp_path, "my card.img")
        starts.answers[:] = [4, 6]
        svc.launch_file(card)
        _wait(lambda: len(starts) == 2 and not svc._busy)
        assert [k["kind"] for _a, k in starts] == ["cgc", "cgcpf"]
        del starts[:]
        starts.answers[:] = [6]
        svc.launch_file(card)
        _wait(lambda: starts and not svc._busy)
        assert [k["kind"] for _a, k in starts] == ["cgc"]


def test_try_its_modes_are_for_one_start(starts, tmp_path):
    mods = tmp_path / "try mods"
    mods.mkdir()
    with web_app(tmp_path, mfr="cgc") as w:
        svc = _svc(w)
        card = _image(tmp_path, "MedievalMadness300Installer.img")
        svc.launch_file(card, mods_dir=str(mods))
        _wait(lambda: starts and not svc._busy)
        assert [e for e in starts[0][1]["env"] if e.startswith("PAD_MODS=")
                and e.endswith("try mods")]
        # refused (no file): the folder must not wait for the next Start
        svc.launch_file(str(tmp_path / "gone.img"), mods_dir=str(mods))
        del starts[:]
        svc.launch_file(card)
        _wait(lambda: starts and not svc._busy)
        assert not any(e.startswith("PAD_MODS=") for e in starts[0][1]["env"])


def test_launch_lines_move_the_footer(rig, tmp_path):
    with web_app(tmp_path, mfr="cgc") as w:
        svc = _svc(w)
        seen = []
        svc._footer = lambda kind, pct=None, text="": seen.append((kind, pct))
        for line in ("== Unpack ==", "progress 40", "== Game ==", "== Ready =="):
            svc._footer_line(line)
        assert seen == [("copy", 0), ("copy", 40), ("techalerts", None),
                        ("run", None)]


def test_every_exit_code_of_the_scripts_has_words():
    from pinball_decryptor.webui import emulate_cgc_core as core
    assert set(core.EXIT_TEXT) == {3, 4, 5, 6, 7, 8, 9}
    assert core.exit_text(1) == ""


def test_while_starting_the_button_is_cancel(rig, monkeypatch, tmp_path):
    from pinball_decryptor.webui import emulate_cgc_core as core
    ran = []
    monkeypatch.setattr(core, "rig_cmd_root", lambda *a, **k: ran.append((a, k)) or ["true"])
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k:
                        subprocess.CompletedProcess(cmd, 0, b"cancelled=1", b""))
    with web_app(tmp_path, mfr="cgc") as w:
        svc = _svc(w)
        svc._busy = svc._starting = True
        svc._kind = "cgcpf"
        assert w.call(NS + ".toggle")
        _wait(lambda: ran)
        assert ran[0] == (("cancel.sh",), {"kind": "cgcpf"})
        assert svc._cancelling


# ------------------------------------------------------------ the poll
RUNNING = {"wsl": "1", "running": "1", "title": "afm",
           "title_name": "Attack From Mars (CGC)",
           "build": "AttackFromMars100Installer-68c56b50", "pid": "42",
           "rss_kb": "48244", "uptime_s": "95", "display": ":0",
           "visible": "1", "window": "1280x768", "switches": "7", "slot": "0",
           "attract": "1", "balls": "3/1/0", "leds_lit": "12", "paused": "0",
           "switches_json": "/var/tmp/pad_cgc/rig0/switches.json"}


def test_apply_running_fills_the_grid(rig, tmp_path):
    with web_app(tmp_path, mfr="cgc") as w:
        _svc(w)._apply(dict(RUNNING))
        s = w.state(NS)
        assert s["up"] and s["ready"] and s["go_label"] == "Stop"
        assert s["state_label"] == "Running" and s["tone"] == "ok"
        v = {c["label"]: c["value"] for c in s["cells"]}
        assert v["Game"] == "Attack From Mars (CGC)"
        assert v["Balls"] == "trough 3 · lane 1 · in play 0"
        assert v["Lamps lit"] == "12" and v["Window"] == "1280 × 768"
        assert v["Memory"] == "47 MB" and v["Uptime"] == "1:35"
        _svc(w)._apply(dict(RUNNING, paused="1"))
        assert w.state(NS)["state_label"] == "Paused"
        _svc(w)._apply(dict(RUNNING, attract="0"))
        assert w.state(NS)["state_label"] == "Starting"
        assert not w.state(NS)["ready"]


def test_the_poll_follows_the_picked_file_until_a_game_runs(rig, tmp_path):
    with web_app(tmp_path, mfr="cgc") as w:
        svc = _svc(w)
        w.window.cgc_emulate_file_var.set(_image(tmp_path, "PulpFiction102Installer.img"))
        assert svc._poll_kind() == "cgcpf"
        svc._last_up = True
        w.window.cgc_emulate_file_var.set(_image(tmp_path, "MonsterBash103Installer.img"))
        assert svc._poll_kind() == "cgcpf"
        svc._last_up = False
        assert svc._poll_kind() == "cgc"


def test_pulp_fiction_says_what_its_picture_is(rig, tmp_path):
    with web_app(tmp_path, mfr="cgc") as w:
        svc = _svc(w)
        w.window.cgc_emulate_file_var.set(_image(tmp_path, "PulpFiction102Installer.img"))
        svc._apply({"wsl": "1", "running": "0"})
        assert "service monitor" in w.state(NS)["title_note"]
        assert "Try it" in w.state(NS)["title_note"]
        svc._apply(dict(RUNNING))                  # another game is running
        assert w.state(NS)["title_note"] == ""


@pytest.mark.parametrize("kind", ["cgc", "cgcpf"])
def test_the_switch_window_command(rig, monkeypatch, tmp_path, kind):
    from pinball_decryptor.webui import emulate_cgc_core as core
    from pinball_decryptor.webui.tabs import emulate_cgc as tab
    monkeypatch.setattr(tab, "windows_python", lambda: "pythonw.exe")
    monkeypatch.setattr(core, "rig_distro", lambda: "PAD-Runtime")
    with web_app(tmp_path, mfr="cgc") as w:
        cmd = _svc(w)._switch_window_cmd(dict(RUNNING, _kind=kind))
        assert cmd[0] == "pythonw.exe" and cmd[1].endswith("cgcpf.py")
        assert cmd[cmd.index("--rig") + 1] == kind
        assert cmd[cmd.index("--slot") + 1] == "0"
        assert "--parent-pipe" in cmd                  # Stop closes it
        assert cmd[cmd.index("--table") + 1] == (
            r"\\wsl.localhost\PAD-Runtime\var\tmp\pad_cgc\rig0\switches.json")
        assert _svc(w)._switch_window_cmd({"running": "1"}) is None


def test_quit_stops_only_a_run_this_app_started(rig, monkeypatch, tmp_path):
    ran = []
    from pinball_decryptor.webui import emulate_cgc_core as core
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: ran.append(a))
    monkeypatch.setattr(core, "rig_cmd_root", lambda *a, **k: ["bash"] + list(a))
    monkeypatch.setattr(
        "pinball_decryptor.webui.tabs.emulate_cgc.rig_off", lambda: False)
    with web_app(tmp_path, mfr="cgc") as w:
        svc = _svc(w)
        svc._last_up, svc._started_here = True, False
        svc.emulate_shutdown()
        assert ran == []
        svc._started_here = True
        svc.emulate_shutdown()
        assert len(ran) == 1 and "stop.sh" in " ".join(ran[0][0])


def test_the_cache_window_shows_both_rigs_and_deletes_on_each(rig, monkeypatch, tmp_path):
    from pinball_decryptor.webui import compat
    from pinball_decryptor.webui import emulate_cgc_core as core
    from pinball_decryptor.webui.tabs import emulate_cgc as tab
    ran = []
    lists = {"cgc": b"entry=MB-3cfed248 kind=build kb=300000 used=1 src=MB.img\n"
                    b"disk=1000000 2000000\n",
             "cgcpf": b"entry=PF-31c81be4 kind=build kb=3400000 used=1 src=PF.img\n"}
    monkeypatch.setattr(core, "rig_cmd_root",
                        lambda *a, **k: [k.get("kind")] + list(a))

    def run(cmd, **k):
        ran.append(cmd)
        return subprocess.CompletedProcess(
            cmd, 0, lists.get(cmd[0], b"") if "--list" in cmd else b"", b"")
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(tab, "rig_off", lambda: False)
    monkeypatch.setattr(compat.messagebox, "askyesno", lambda *a, **k: True)
    with web_app(tmp_path, mfr="cgc") as w:
        w.call(NS + ".open_cache")
        _wait(lambda: (w.state(NS)["cache"] or {}).get("rows"))
        rows = w.state(NS)["cache"]["rows"]
        assert [r["label"] for r in rows] == ["MB.img", "PF.img"]
        w.call(NS + ".cache_select", [r["name"] for r in rows])
        w.call(NS + ".cache_delete")
        _wait(lambda: sum("--drop" in c for c in ran) == 2)
        drops = [c for c in ran if "--drop" in c]
        assert [(c[0], c[-1]) for c in drops] == [
            ("cgc", "MB-3cfed248"), ("cgcpf", "PF-31c81be4")]


def test_the_page_and_its_style_ship():
    here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "pinball_decryptor", "webui", "static")
    for p in ("js/tabs/emulate_cgc.js", "css/tabs/emulate_cgc.css"):
        assert os.path.isfile(os.path.join(here, *p.split("/")))


def test_rig_commands_carry_the_apps_rig_slot(monkeypatch):
    from pinball_decryptor.core import rigslot
    from pinball_decryptor.webui import emulate_cgc_core as core
    monkeypatch.setattr(core, "rig_distro", lambda: "")
    monkeypatch.setattr(rigslot, "rig_env", lambda: ["PAD_SLOT=2"])
    for kind in ("cgc", "cgcpf"):
        assert "PAD_SLOT=2" in " ".join(core.rig_cmd("status.sh", kind=kind))


@pytest.mark.parametrize("kind", ["cgc", "cgcpf"])
def test_pulp_fictions_status_is_read_as_root(kind, tmp_path, monkeypatch):
    """It reads the game's memory: as the ordinary user the tab stayed on
    "Starting" with no credits."""
    from pinball_decryptor.webui import emulate_cgc_core as core
    monkeypatch.setattr(core, "rig_cmd", lambda *a, **k: ["user"])
    monkeypatch.setattr(core, "rig_cmd_root", lambda *a, **k: ["root"])
    with web_app(tmp_path, mfr="cgc") as w:
        svc = w.window.service("emulate_cgc")
        ran = []
        monkeypatch.setattr(svc, "_run_status", lambda cmd: ran.append(cmd) or {})
        monkeypatch.setattr(svc, "_poll_kind", lambda: kind)
        svc._read_status()
        assert ran[0] == [{"cgc": "user", "cgcpf": "root"}[kind]]


def test_an_unknown_name_finds_the_rig_its_game_runs_on(rig, tmp_path, monkeypatch):
    """The name says nothing about the rig: the tab asked only the remakes'
    and said "Stopped" while Pulp Fiction ran, and Stop went there too."""
    with web_app(tmp_path, mfr="cgc") as w:
        svc = _svc(w)
        svc.cgc_emulate_file_var.set(_image(tmp_path, "my card.img"))
        up = {"kind": "cgcpf"}
        asked = []

        def status(kind):
            asked.append(kind)
            return {"wsl": "1", "running": "1" if up["kind"] == kind else "0",
                    "_kind": kind}
        monkeypatch.setattr(svc, "_status_of", status)
        svc._last_up = svc._busy = False
        assert svc._read_status()["running"] == "1"
        assert svc._kind == "cgcpf"
        # and it stays there, one question a poll
        svc._last_up = True
        del asked[:]
        svc._read_status()
        assert asked == ["cgcpf"]
        # a file whose name says its rig never asks the other
        svc._last_up, up["kind"] = False, ""
        svc.cgc_emulate_file_var.set(_image(tmp_path, "PulpFiction102Installer.img"))
        del asked[:]
        svc._read_status()
        assert asked == ["cgcpf"]
