"""The web UI's Emulate tab (Stern Spike 2), the port of the Tk EmulatePanel.

Driven through the in-process harness exactly as the page drives it: the
``@rpc`` calls run on the UI loop, modals and file pickers are answered from
``w.answers``.  ``PAD_UI_NO_RIG`` is set by the harness, so nothing here can
reach WSL, Docker or the rig: every rig command goes through the service's
``_run`` / ``_popen``, which each test replaces with a recorder.
"""

import json
import os
import subprocess
import sys
import time

import pytest

from tests.webui_harness import web_app

NS = "emulate"


def _svc(w):
    return w.window.service(NS)


def _wait(w, cond, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if w.run(cond):
            return
        time.sleep(0.02)
    raise AssertionError("condition never came true")


def _lines(w):
    key = w.window.current_mfr.key if w.window.current_mfr else ""
    return [e["text"] for e in w.window._log.get(key, ())]


class _Done:
    def __init__(self, out=b"", err=b"", rc=0):
        self.stdout = out
        self.stderr = err
        self.returncode = rc


class _Proc:
    def __init__(self, lines=()):
        self.stdout = iter([ln.encode("utf-8") + b"\n" for ln in lines])
        self.returncode = 0

    def wait(self, timeout=None):
        return 0

    def poll(self):
        return 0

    def kill(self):
        pass


class _Recorder:
    """Stands in for the service's ``_run`` / ``_popen``."""

    def __init__(self, answers=None, lines=()):
        self.calls = []
        self.answers = answers or {}
        self.lines = lines

    def run(self, cmd, **kw):
        self.calls.append(list(map(str, cmd)))
        joined = " ".join(map(str, cmd))
        for key, value in self.answers.items():
            if key in joined:
                return value
        return _Done()

    def popen(self, cmd, **kw):
        self.calls.append(list(map(str, cmd)))
        return _Proc(self.lines)


@pytest.fixture(autouse=True)
def no_wsl(monkeypatch):
    """Nothing in these tests may start wsl.exe, docker or a rig script:
    any attempt is refused and fails the test."""
    real = subprocess.Popen
    tried = []

    class Guard(real):
        def __init__(self, args, *a, **kw):
            argv = list(args) if isinstance(args, (list, tuple)) \
                else str(args).split()
            name = os.path.basename(str(argv[0] if argv else "")).lower()
            if name in ("wsl.exe", "wsl", "docker", "bash", "env", "open",
                        "osascript") or any(".sh" in str(a) for a in argv):
                tried.append(argv)
                raise OSError("the Emulate tests may not run %s" % name)
            super().__init__(args, *a, **kw)
    monkeypatch.setattr(subprocess, "Popen", Guard)
    yield
    assert not tried, "tried to run: %r" % tried


@pytest.fixture(autouse=True)
def rig_on(monkeypatch):
    """conftest points PAD_EMU_DIR at an empty folder (no rig); most tests
    here want the tab as it is on a machine that has one."""
    from pinball_decryptor.webui import emulate_rig
    monkeypatch.setattr(emulate_rig, "rig_available", lambda: True)


def _own_assets(w, svc):
    """A private stand-in for the Write tab's Assets Folder variable, bound
    the way the service binds the real one (the Write tab's own traces are
    that tab's business, not this test's)."""
    from pinball_decryptor.webui import compat

    def make():
        var = compat.StringVar()
        var.trace_add("write", lambda *_a: svc._overrides_paint())
        svc._assets_var = var
        return var
    return w.run(make)


def _patch(svc, monkeypatch, **kw):
    rec = _Recorder(**kw)
    monkeypatch.setattr(svc, "_run", rec.run)
    monkeypatch.setattr(svc, "_popen", rec.popen)
    return rec


# ---------------------------------------------------------------- gating
@pytest.mark.parametrize("mfr,era,visible", [
    ("stern", "", True), ("stern", "spike1", False),
    ("stern", "whitestar", False), ("jjp", "", False), ("spooky", "", False),
    ("pb", "", False), ("williams", "", False), ("cgc", "", False),
    ("dp", "", False), ("ap", "", False), ("bof", "", False),
    ("data_east", "", False), ("sega", "", False),
    ("capcom", "", False)])
def test_tab_follows_the_capability(tmp_path, mfr, era, visible):
    with web_app(tmp_path, mfr=mfr, era=era or None) as w:
        if mfr not in {m.key for m in w.window.manufacturers}:
            pytest.skip("no %s plugin" % mfr)
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert tabs[NS]["visible"] is visible
        assert tabs[NS]["group"] == "Play"
        s = w.state(NS)
        # the tab's state is there whatever the manufacturer (the Tk panel
        # was built for every one, and its variables persist regardless)
        assert s["vals"]["state"] == "—"
        assert s["run_btn"]["label"] == "Start emulator"
        assert s["countries"][0] == "As set in the game"
        assert len(s["countries"]) == 31
        assert s["powers"] == ["60 Hz mains", "50 Hz mains, European machine",
                               "50 Hz mains, US machine"]
        missing = getattr(w.window, "missing_exports", None) or {}
        for name in _svc(w).exports:
            assert name not in missing


def test_no_rig_on_this_machine(tmp_path, monkeypatch):
    from pinball_decryptor.webui import emulate_core, emulate_rig
    monkeypatch.setattr(emulate_rig, "rig_available",
                        emulate_core.rig_available)
    with web_app(tmp_path, mfr="stern") as w:
        s = w.state(NS)
        assert s["rig"] is False
        assert s["rig_missing"].startswith("The emulator rig was not found in")
        assert s["run_btn"] == {"label": "Start emulator", "enabled": False,
                                "mode": "start"}
        assert s["fixaud_enabled"] is False
        assert s["winreset_enabled"] is False
        assert w.call(NS + ".open_cache") is False
        assert w.state(NS)["hint"] == ("No emulator rig on this machine — "
                                       "there is no card cache to manage.")
        svc = _svc(w)
        assert w.run(svc.launch_with, lambda c: []) is False
        assert svc.last_refusal.startswith("the emulator is not set up")


def test_exports_are_the_run_logic_variables(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        win = w.window
        assert win.emulate_card_var.get() == ""
        assert win.emulate_savestates_var.get() in (True, False)
        assert win.emulate_overrides_var.get() is False
        assert win.emulate_country_var.get() == "As set in the game"
        assert win.emulate_power_var.get() == "60 Hz mains"
        # the page's edit reaches the variable (and its traces)
        w.call("ui.set", NS, "overrides", True)
        assert win.emulate_overrides_var.get() is True
        w.call("ui.set", NS, "country", "Denmark")
        assert win.emulate_country_var.get() == "Denmark"
        svc = _svc(w)
        assert svc.machine_choices("emulate_country")[1] == "U.S.A."
        assert svc.machine_choices("emulate_power")[0] == "60 Hz mains"
        assert svc.machine_choices("other") == []


def test_the_page_says_when_the_card_is_not_the_projects(tmp_path):
    # PAD-199: the header names the project, the field runs any card.  The
    # page says which the card is and switches back to the project's own.
    from pinball_decryptor.core.extract_source import write_extract_source
    src = tmp_path / "godzilla_le-1_16_0.Release.16G.sdcard.raw"
    src.write_bytes(bytes(64))
    other = tmp_path / "Heisei Custom.raw"
    other.write_bytes(bytes(64))
    proj = tmp_path / "proj"
    proj.mkdir()
    write_extract_source(str(proj), str(src))
    with web_app(tmp_path, mfr="stern") as w:
        w.run(w.window.write_assets_var.set, str(proj))
        w.run(w.window.emulate_card_var.set, str(other))
        _wait(w, lambda: (w.state(NS).get("which") or {}).get("kind")
              == "other")
        which = w.state(NS)["which"]
        assert which["project"] == "proj"
        assert which["source"] == str(src)
        assert w.call("emulate.use_card", "source") is True
        assert w.window.emulate_card_var.get() == str(src)
        _wait(w, lambda: (w.state(NS).get("which") or {}).get("kind")
              == "source")
        # the card already picked is not offered again
        assert w.state(NS)["which"]["source"] == ""
        assert w.call("emulate.use_card", "build") is False
        w.run(w.window.emulate_card_var.set, "")
        _wait(w, lambda: w.state(NS).get("which") is None)


def test_a_browsed_foreign_card_runs_as_it_is(tmp_path, monkeypatch):
    # PAD-205: a card picked with Browse that is not the project's ran with
    # the project's edits laid over it, so it looked like the project's card.
    # Picking it unticks the Apply box; the project's own card leaves it be.
    from pinball_decryptor.core.extract_source import write_extract_source
    src = tmp_path / "godzilla_le-1_16_0.Release.16G.sdcard.raw"
    src.write_bytes(bytes(64))
    other = tmp_path / "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
    other.write_bytes(bytes(64))
    proj = tmp_path / "proj"
    proj.mkdir()
    write_extract_source(str(proj), str(src))
    with web_app(tmp_path, mfr="stern") as w:
        w.run(w.window.write_assets_var.set, str(proj))
        w.run(w.window.emulate_overrides_var.set, True)
        picked = []
        monkeypatch.setattr(w.window, "ask_open",
                            lambda *a, **k: picked.pop(0))
        picked.append(str(src))
        w.call("emulate.browse")
        _wait(w, lambda: (w.state(NS).get("which") or {}).get("kind")
              == "source")
        assert w.window.emulate_overrides_var.get() is True
        picked.append(str(other))
        w.call("emulate.browse")
        _wait(w, lambda: (w.state(NS).get("which") or {}).get("kind")
              == "other")
        _wait(w, lambda: w.window.emulate_overrides_var.get() is False)
        # ticked again by hand, it stays ticked for that card
        w.run(w.window.emulate_overrides_var.set, True)
        w.run(w.window.write_assets_var.set, str(proj))
        time.sleep(0.3)
        assert w.window.emulate_overrides_var.get() is True

def test_machine_settings_restore_globally(tmp_path):
    settings = {"emulate_country": "Denmark",
                "emulate_power": "not a real choice"}
    with web_app(tmp_path, mfr="stern", settings=settings) as w:
        w.run(w.app._restore_emulate_machine)
        assert w.window.emulate_country_var.get() == "Denmark"
        assert w.window.emulate_power_var.get() == "60 Hz mains"


def test_a_game_with_no_mains_lock_says_so_under_the_power_row(tmp_path,
                                                               monkeypatch):
    """PAD-173: the Power row can ask for the 50 Hz refusal, but whether it
    comes is the GAME's decision - two titles have no check at all and the
    Godzilla-era builds answer the question themselves at power-up. Sam read
    that as the setting being broken, twice, so the card is asked and the
    answer sits beside the row."""
    from pinball_decryptor.plugins.stern import mains_check
    card = tmp_path / "jurassic_park_the_pin-1_05_0.Release.8G.sdcard.raw"
    card.write_bytes(b"\0" * 512)
    asked = []

    def fake(path, title=None):
        asked.append(path)
        return "jurassic_park_the_pin", mains_check.NONE
    monkeypatch.setattr(mains_check, "verdict_card", fake)

    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        w.run(lambda: w.window.emulate_card_var.set(str(card)))
        w.drain()
        # 60 Hz asks for no lock, so the card is not read at all.
        assert w.state(NS)["mains_note"] == ""
        assert asked == []

        w.call("ui.set", NS, "power", "50 Hz mains, US machine")
        _wait(w, lambda: w.state(NS)["mains_note"])
        note = w.state(NS)["mains_note"]
        assert "jurassic_park_the_pin" in note and "no mains check" in note
        assert asked == [str(card)]

        # ...and it is in the log at Start, which is what a user sends.
        rec = _patch(svc, monkeypatch)
        w.call(NS + ".toggle")
        _wait(w, lambda: any("watch.sh" in " ".join(c) for c in rec.calls))
        _wait(w, lambda: svc._proc is None and not svc._starting)
        w.drain()
        assert any("no mains check" in ln for ln in _lines(w))

        # Back to 60 Hz and the note goes: it belongs to the pair.
        w.call("ui.set", NS, "power", "60 Hz mains")
        w.drain()
        assert w.state(NS)["mains_note"] == ""


def test_a_game_that_does_refuse_says_nothing(tmp_path, monkeypatch):
    """The lock working is the promise the row already makes; a note there
    would be noise on every 50 Hz run."""
    from pinball_decryptor.plugins.stern import mains_check
    card = tmp_path / "stranger_things_le-1_12_0.Release.8G.sdcard.raw"
    card.write_bytes(b"\0" * 512)
    monkeypatch.setattr(mains_check, "verdict_card",
                        lambda *a, **kw: ("stranger_things_le",
                                          mains_check.SHOWS))
    with web_app(tmp_path, mfr="stern") as w:
        w.run(lambda: w.window.emulate_card_var.set(str(card)))
        w.call("ui.set", NS, "power", "50 Hz mains, US machine")
        w.drain()
        assert w.state(NS)["mains_note"] == ""


def test_no_rig_means_no_probe_and_no_poll(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        w.drain()
        assert svc._poll_job is None
        assert not svc._setup_busy
        assert w.state(NS)["no_rig"] is True
        with pytest.raises(OSError):
            svc._run(["true"])


def test_the_status_poll_runs_the_root_status_command(tmp_path, monkeypatch):
    """PAD-496: the poll asks through rig.status_cmd (root on Windows), not
    the desktop user's rig_cmd, which read another rig's game as this one's:
    the button said Stop over a rig that ran nothing."""
    from pinball_decryptor.core import runtime
    from pinball_decryptor.webui import emulate_rig as rig
    from pinball_decryptor.webui.tabs import emulate as emod
    monkeypatch.setenv("PAD_BOARD_WIN", str(tmp_path / "board"))
    monkeypatch.setattr(runtime, "status", lambda *a, **k: None)
    monkeypatch.setattr(rig, "status_cmd", lambda: ["STATUS-AS-ROOT"])
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch, answers={
            "STATUS-AS-ROOT": _Done(b"procs=0\nrunning=0\nstate=off\n")})
        w.run(lambda: setattr(svc, "_docker", "ok"))
        with monkeypatch.context() as m:
            m.setattr(emod, "no_rig", lambda: False)
            w.run(svc._poll)
            _wait(w, lambda: svc._polled_once and not svc._poll_busy)
        assert rec.calls[0] == ["STATUS-AS-ROOT"]
        assert w.state(NS)["run_btn"]["label"] == "Start emulator"


def test_on_show_paints_the_stern_ladder(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        w.call("ui.select_tab", NS)
        footer = w.state("shell")["footer"]
        assert footer["mode"] == "emulate"
        assert footer["phases"] == ["Copy card", "Boot", "Node boards",
                                    "Ready"]
        assert footer["index"] == -1


# ------------------------------------------------------------ Start/Stop
def test_start_refuses_without_a_card(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        w.call(NS + ".toggle")
        s = w.state(NS)
        assert s["hint"].startswith("Pick a card image first")
        assert s["vals"]["state"] == "Not running"
        assert s["run_btn"]["label"] == "Start emulator"
        assert svc.last_refusal == s["hint"]
        w.run(lambda: w.window.emulate_card_var.set(
            str(tmp_path / "missing.raw")))
        w.call(NS + ".toggle")
        assert w.state(NS)["hint"] == "No such image: %s" % (
            tmp_path / "missing.raw")


def test_start_launches_watch_with_the_machine_env(tmp_path, monkeypatch):
    card = tmp_path / "godzilla_le-1_16_0.Release.8G.sdcard.raw"
    card.write_bytes(b"\0" * 512)
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch, lines=[
            "[card] copying godzilla_le-1_16_0: 3121 / 7497 MB (41%)",
            "[card] local cache ready",
        ])
        w.run(lambda: w.window.emulate_card_var.set(str(card)))
        assert w.state(NS)["game"] == "godzilla_le"
        w.call("ui.set", NS, "country", "Denmark")
        w.call("ui.set", NS, "power", "50 Hz mains, US machine")
        w.call("ui.set", NS, "topper", False)
        w.call("ui.set", NS, "launch_hold", True)       # PAD-1487
        w.call(NS + ".set_select", True)
        serial = svc._launch_serial
        w.call(NS + ".toggle")
        _wait(w, lambda: any("watch.sh" in " ".join(c) for c in rec.calls))
        _wait(w, lambda: svc._proc is None and not svc._starting)
        w.drain()
        cmd = next(c for c in rec.calls if "watch.sh" in " ".join(c))
        assert any(a.startswith("PAD_CARD=") for a in cmd)
        assert "PAD_TOPPER=0" in cmd
        assert "PAD_LAUNCH_HOLD=1" in cmd
        assert "PAD_CAB_DIP=9" in cmd and "PAD_COUNTRY=9" in cmd
        assert "PAD_MAINS_HZ=50" in cmd and "PAD_FACTORY_HZ=60" in cmd
        assert "PAD_SELECT=1" in cmd
        assert any(a.startswith("PAD_AUDIO_CTL=") for a in cmd)
        assert svc._launch_serial == serial + 1
        log = _lines(w)
        assert any("[card] copying godzilla_le-1_16_0" in ln for ln in log)


def test_the_edition_row_offers_the_cards_models_and_start_sends_the_code(tmp_path,
                                                                          monkeypatch):
    """PAD-519: a Premium/LE card runs every Premium, LE and SLE of its title; the board's
    model code says which. The row lists what the card's own game takes, its first choice
    sends the engine's "999" (the card's own), and a Pro card has nothing to pick."""
    from pinball_decryptor.plugins.stern import cabinet_model
    card = tmp_path / "batman-1_14_0.Release.8G.sdcard.raw"
    card.write_bytes(b"\0" * 512)
    pro = tmp_path / "star_wars_pro-1_31_0.Release.8G.sdcard.raw"
    pro.write_bytes(b"\0" * 512)

    def fake(path, title=None):
        if path == str(pro):
            return "star_wars_pro", {"built": "Pro", "choices": []}
        return "batman", {"built": "Premium", "choices": [
            ("Premium", "I2"), ("LE", "I0"), ("SLE", "I3")]}
    monkeypatch.setattr(cabinet_model, "editions_card", fake)

    def started(w, svc, rec):
        rec.calls.clear()
        w.call(NS + ".toggle")
        _wait(w, lambda: any("watch.sh" in " ".join(c) for c in rec.calls))
        _wait(w, lambda: svc._proc is None and not svc._starting)
        w.drain()
        return next(c for c in rec.calls if "watch.sh" in " ".join(c))

    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch)
        w.run(lambda: w.window.emulate_card_var.set(str(card)))
        _wait(w, lambda: w.state(NS)["editions_on"])
        st = w.state(NS)
        assert [o["label"] for o in st["editions"]] == [
            "Premium (the card's own)", "LE", "SLE"]
        assert st["edition_note"] == ""
        assert "PAD_MODEL=999" in started(w, svc, rec)

        w.call("ui.set", NS, "edition", "SLE")
        assert "PAD_MODEL=I3" in started(w, svc, rec)

        # A Pro card: nothing to pick, nothing sent, and the row says why.
        w.run(lambda: w.window.emulate_card_var.set(str(pro)))
        _wait(w, lambda: w.state(NS)["edition_note"])
        st = w.state(NS)
        assert not st["editions_on"] and st["edition"] == ""
        assert "Pro build" in st["edition_note"]
        assert not any(a.startswith("PAD_MODEL=") for a in started(w, svc, rec))


class _LiveProc:
    """A watch.sh that stays up (copying the card) until it is stopped."""

    def __init__(self):
        import threading
        self.gone = threading.Event()
        self.returncode = None

    @property
    def stdout(self):
        def lines():
            yield b"[card] copying godzilla_le-1_16_0: 1349 / 7497 MB (18%)\n"
            self.gone.wait(15)
        return lines()

    def poll(self):
        return 0 if self.gone.is_set() else None

    def wait(self, timeout=None):
        # stop()'s wait: killgame.sh has taken it down
        self.gone.set()
        return 0

    def kill(self):
        self.gone.set()


def test_one_launcher_while_watch_is_up(tmp_path, monkeypatch):
    """Must survive #0: right after watch.sh is launched the one button keeps
    the disabled "Starting…" (as Tk's did) and the rig is asked at once; a
    poll sampled before the rig counted watch.sh cannot offer Start again, and
    neither the button, start() nor launch_with can start a second one."""
    card = tmp_path / "godzilla_le-1_16_0.raw"
    card.write_bytes(b"\0" * 512)
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch)
        live = _LiveProc()

        def popen(cmd, **kw):
            rec.calls.append(list(map(str, cmd)))
            return live
        monkeypatch.setattr(svc, "_popen", popen)
        polls = []
        monkeypatch.setattr(svc, "_poll_soon", lambda: polls.append(1))
        w.run(lambda: w.window.emulate_card_var.set(str(card)))
        w.call(NS + ".toggle")
        _wait(w, lambda: svc._proc is live and not svc._starting)
        _wait(w, lambda: bool(polls))
        w.drain()

        def watches():
            return [c for c in rec.calls if "watch.sh" in " ".join(c)]
        try:
            assert w.state(NS)["run_btn"] == {
                "label": "Starting…", "enabled": False, "mode": "busy"}
            # a poll that sampled the rig before watch.sh showed up in it
            w.run(svc._apply, {"running": "0", "state": "off", "procs": "0"})
            assert w.state(NS)["run_btn"]["label"] == "Stop emulator"
            # every way in refuses a second launcher
            w.run(svc.start)
            assert svc.last_refusal.startswith("the emulator is already "
                                               "running")
            assert w.run(svc.launch_with, lambda c: []) is False
            assert len(watches()) == 1
            # the button dispatches on what is running: Stop, not Start
            w.call(NS + ".toggle")
            _wait(w, lambda: any("killgame.sh" in " ".join(c)
                                 for c in rec.calls))
            _wait(w, lambda: svc._proc is None and not svc._stopping)
            w.drain()
            assert len(polls) >= 2          # Stop asks the rig again too
            # ...and the verified answer gives the button back
            w.run(svc._apply, {"running": "0", "state": "off", "procs": "0"})
            assert len(watches()) == 1
            assert w.state(NS)["run_btn"] == {
                "label": "Start emulator", "enabled": True, "mode": "start"}
        finally:
            live.gone.set()


def test_no_stale_cancel_once_the_preparation_ends(tmp_path, monkeypatch):
    """The button reads Cancel while a preparation runs, and "Starting…" the
    moment it ends, not a dead Cancel until the next poll."""
    import threading
    card = tmp_path / "godzilla_le-1_16_0.raw"
    card.write_bytes(b"\0" * 512)
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch)
        hold, entered, gate = (threading.Event(), threading.Event(),
                               threading.Event())

        def popen(cmd, **kw):
            rec.calls.append(list(map(str, cmd)))
            entered.set()
            gate.wait(10)
            return _Proc()
        monkeypatch.setattr(svc, "_popen", popen)

        def prepare(path):
            hold.wait(10)
            return []
        w.run(lambda: w.window.emulate_card_var.set(str(card)))
        try:
            assert w.run(svc.launch_with, prepare) is True
            _wait(w, lambda: svc._preparing is not None)
            w.drain()
            assert w.state(NS)["run_btn"]["label"] == "Cancel"
            hold.set()
            _wait(w, lambda: entered.is_set())
            w.drain()
            assert w.state(NS)["run_btn"] == {
                "label": "Starting…", "enabled": False, "mode": "busy"}
        finally:
            hold.set()
            gate.set()
        _wait(w, lambda: svc._proc is None and not svc._starting)


def test_stop_is_verified_and_offers_the_wsl_cure(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch, answers={
            "killgame.sh": _Done(b"killed 5\nPAD_STOP_NEEDS_WSL_RESTART\n")})
        w.run(lambda: setattr(svc, "_last_up", True))
        w.answers.append("no")
        w.call(NS + ".toggle")
        assert w.state(NS)["vals"]["state"] == "Stopping…"
        assert w.state(NS)["run_btn"]["label"] == "Stopping…"
        _wait(w, lambda: not svc._stopping)
        w.drain()
        assert any("killgame.sh" in " ".join(c) for c in rec.calls)
        if sys.platform == "win32":
            _wait(w, lambda: any("leftovers kept" in ln for ln in _lines(w)))
            assert w.asked[-1]["title"] == "Stop emulator"


def test_apply_paints_the_status_grid_and_footer(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        ended = []
        svc.run_ended_cb = ended.append
        w.call("ui.select_tab", NS)
        w.run(svc._apply, {"running": "1", "state": "attract", "procs": "5",
                           "cpu": "138", "rss": "412", "host_cpu": "23",
                           "fps": "59", "pcm": "1841152", "drop": "96"})
        s = w.state(NS)
        assert s["vals"]["state"] == "Game running"
        assert s["state_kind"] == "ok"
        assert s["state_tip"] == ("Attract loop, operator menu, or a game "
                                  "in play.")
        assert s["vals"]["procs"] == "5 running"
        assert s["vals"]["cpu"] == "138% of one core, 412 MB"
        assert s["vals"]["host"] == "23% CPU, 59 fps"
        assert s["vals"]["audio"] == ("1841152 frames played, 96 dropped"
                                      "   <-- dropping")
        assert s["run_btn"]["label"] == "Stop emulator"
        assert s["fixaud_enabled"] is False and s["winreset_enabled"] is False
        footer = w.state("shell")["footer"]
        assert footer["index"] == 4 and footer["pct"] == 100
        assert footer["status"] == "Game running"
        w.run(svc._apply, {"running": "1", "state": "techalerts",
                           "auto": "1", "procs": "5"})
        assert w.state(NS)["vals"]["state"] == "Bringing up node boards…"
        assert w.state("shell")["footer"]["index"] == 2
        w.run(svc._apply, {"running": "1", "state": "techalerts",
                           "auto": "0", "auto_result": "mainslock",
                           "procs": "5"})
        assert w.state(NS)["vals"]["state"] == "Locked: US machine on 50 Hz"
        assert w.state(NS)["state_kind"] == "warn"
        w.run(svc._apply, {"running": "0", "state": "off", "procs": "0"})
        s = w.state(NS)
        assert s["vals"]["state"] == "Not running"
        assert s["vals"]["procs"] == "0 running  (all stopped)"
        assert s["vals"]["cpu"] == "—"
        assert s["run_btn"]["label"] == "Start emulator"
        assert ended == [svc._launch_serial]
        assert w.state("shell")["footer"]["status"] == "Ready"


def test_a_renderer_that_lost_the_gpu_says_so_in_its_row(tmp_path):
    """PAD-497: David saw King Kong's video stutter; the cause - WSL had lost
    the graphics card and the game was drawn in software - was in the run log
    only, and this row read "200% CPU, 30 fps" as if nothing had changed."""
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        w.call("ui.select_tab", NS)
        run = {"running": "1", "state": "attract", "procs": "5",
               "host_cpu": "200", "fps": "30.0"}
        w.run(svc._apply, dict(run, gl_fallback="gpulost"))
        s = w.state(NS)
        assert s["vals"]["host"] == "200% CPU, 30.0 fps · no GPU"
        assert "lost the graphics card" in s["host_tip"]
        assert "stutter" in s["host_tip"]
        assert "Restart WSL…" in s["host_tip"]
        # A reason watch.sh has no words for still names the cost and a cure.
        w.run(svc._apply, dict(run, gl_fallback="unknown"))
        s = w.state(NS)
        assert s["vals"]["host"].endswith("· no GPU")
        assert "stutter" in s["host_tip"] and "Restart WSL…" in s["host_tip"]
        # The GPU back (or software by request): no word, no badge.
        w.run(svc._apply, run)
        s = w.state(NS)
        assert s["vals"]["host"] == "200% CPU, 30.0 fps"
        assert s["host_tip"] == ""
        w.run(svc._apply, dict(run, gl_fallback="gpulost"))
        w.run(svc._apply, {"running": "0", "state": "off", "procs": "0"})
        s = w.state(NS)
        assert s["vals"]["host"] == "—" and s["host_tip"] == ""


def test_copy_and_preparing_hold_the_state_over_the_poll(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        w.call("ui.select_tab", NS)
        w.run(svc._push_copy, "[card] copying x: 1 / 2 MB (50%)", 50)
        svc._copying, svc._copying_pct = "[card] copying x: 1 / 2 MB (50%)", 50
        w.run(svc._apply, {"running": "0", "state": "off", "procs": "0"})
        s = w.state(NS)
        assert s["vals"]["state"].startswith("[card] copying x")
        assert s["state_tip"].startswith("First boot of this card")
        assert w.state("shell")["footer"]["pct"] == 20
        svc._copying = None
        svc.set_preparing("Preparing your modes…", 30)
        w.drain()
        s = w.state(NS)
        assert s["vals"]["state"] == "Preparing your modes…"
        assert s["state_tip"].startswith("Your modes are built")
        assert s["run_btn"]["label"] == "Cancel"
        w.call(NS + ".toggle")
        assert svc.prepare_cancelled() is True
        svc.set_preparing(None)
        w.drain()


def test_launch_with_refuses_beside_the_edits_box(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        assets = _own_assets(w, svc)
        w.run(lambda: assets.set(str(tmp_path)))
        w.call("ui.set", NS, "overrides", True)
        ok = w.run(svc.launch_with, lambda card: [])
        w.drain()
        assert ok is False
        assert "Try it runs your modes as an override set" in svc.last_refusal
        s = w.state(NS)
        assert s["ovr_refused"] is True
        assert s["ovr_hint"] == svc.last_refusal
        # the box or the folder changing takes the refusal down
        w.call("ui.set", NS, "overrides", False)
        assert w.state(NS)["ovr_refused"] is False
        w.run(lambda: setattr(svc, "_last_up", True))
        assert w.run(svc.launch_with, lambda card: []) is False
        assert svc.last_refusal.startswith("the emulator is already running")


def test_launch_with_runs_the_preparation(tmp_path, monkeypatch):
    card = tmp_path / "godzilla_le-1_16_0.raw"
    card.write_bytes(b"\0" * 512)
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch)
        w.run(lambda: w.window.emulate_card_var.set(str(card)))
        seen = []

        def prepare(path):
            seen.append(path)
            return ["PAD_MODE_SO=/lib/x.so"]
        assert w.run(svc.launch_with, prepare) is True
        _wait(w, lambda: any("watch.sh" in " ".join(c) for c in rec.calls))
        assert seen == [str(card)]
        cmd = next(c for c in rec.calls if "watch.sh" in " ".join(c))
        assert "PAD_MODE_SO=/lib/x.so" in cmd
        _wait(w, lambda: svc._proc is None and not svc._starting)

        # a preparation that says no: its reason stays beside the opt-in
        def refuse(path):
            return None
        refuse.last_reason = "the modes did not build"
        rec.calls.clear()
        assert w.run(svc.launch_with, refuse) is True
        _wait(w, lambda: not svc._starting)
        w.drain()
        assert w.state(NS)["ovr_hint"] == "the modes did not build"
        assert not any("watch.sh" in " ".join(c) for c in rec.calls)


def test_try_it_starts_the_run_and_leaves_the_page_where_it_is(tmp_path, monkeypatch):
    """PAD-314: Try it no longer switches to the Emulate tab, refused or accepted; the
    page it was pressed on shows the run."""
    card = tmp_path / "godzilla_le-1_16_0.raw"
    card.write_bytes(b"\0" * 512)
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        _patch(svc, monkeypatch)
        w.call("ui.select_tab", "extract")
        ok, why = w.run(svc.try_it, lambda c: [])
        assert ok is False and why.startswith("Pick a card image first")
        assert w.state("shell")["tab"] == "extract"
        w.run(lambda: w.window.emulate_card_var.set(str(card)))
        ok, why = w.run(svc.try_it, lambda c: [])
        assert ok is True and why == ""
        assert w.state("shell")["tab"] == "extract"
        _wait(w, lambda: svc._proc is None and not svc._starting)
        st = w.run(svc.launch_state)
        assert st["card"] == str(card) and st["overrides"] is False
        assert svc.launch_as_root() is False


def test_launch_card_holds_the_boot_selector(tmp_path, monkeypatch):
    card = tmp_path / "multi-1_0.raw"
    card.write_bytes(b"\0" * 512)
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch)
        w.run(svc.run_card, str(card))
        assert w.state("shell")["tab"] == NS
        assert w.state(NS)["select"] is True
        _wait(w, lambda: any("watch.sh" in " ".join(c) for c in rec.calls))
        cmd = next(c for c in rec.calls if "watch.sh" in " ".join(c))
        assert "PAD_SELECT=1" in cmd


# ---------------------------------------------------------------- volume
def test_volume_and_mute_write_the_live_control_file(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        from pinball_decryptor.webui.tabs import emulate as emod
        w.call("ui.set", NS, "volume", 35)
        w.call("ui.set", NS, "mute", True)
        path = emod.audio_ctl_file()
        assert os.path.dirname(path) == str(tmp_path / "cfg")
        data = json.load(open(path, encoding="utf-8"))
        assert data == {"gain": 0.35, "muted": True}


def test_the_slider_follows_the_playfield_window(tmp_path):
    """PAD-204: the virtual playfield's status bar writes the same control
    file; the status poll brings the slider and Mute along, and never writes
    the file back while it does."""
    with web_app(tmp_path, mfr="stern") as w:
        from pinball_decryptor.webui.tabs import emulate as emod
        svc = _svc(w)
        path = emod.audio_ctl_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"gain": 0.6, "muted": True}, f)
        before = os.stat(path).st_mtime_ns
        w.run(svc._follow_audio_ctl)
        st = w.state(NS)
        assert round(st["volume"]) == 60 and st["mute"] is True
        assert os.stat(path).st_mtime_ns == before
        # and the tab's own slider still writes it afterwards
        w.call("ui.set", NS, "volume", 20)
        assert json.load(open(path, encoding="utf-8")) == {"gain": 0.2, "muted": True}


def test_the_playfield_window_is_handed_the_control_file():
    """The app opens the window itself when WSL cannot; it must get the file
    too, or its volume row never appears (watch.sh forwards it otherwise)."""
    import inspect
    from pinball_decryptor.webui.tabs import emulate as emod
    src = inspect.getsource(emod.EmulateTab._open_playfield)
    assert 'env["PAD_AUDIO_CTL"] = audio_ctl_file()' in src


# ---------------------------------------------------------- card, select
def test_browse_sets_the_card(tmp_path):
    card = tmp_path / "star_wars_le-1_30_0.raw"
    card.write_bytes(b"\0")
    with web_app(tmp_path, mfr="stern") as w:
        w.answers.append(str(card))
        w.call(NS + ".browse")
        assert w.window.emulate_card_var.get() == os.path.normpath(str(card))
        assert w.asked[-1]["title"] == "Pick a Spike 2 card image"
        assert w.state(NS)["game"] == "star_wars_le"


def test_browse_does_no_filesystem_call_on_the_loop(tmp_path, monkeypatch):
    """A card on a sleeping NAS share: Browse works the start folder out of
    the path's text, and never stats it on the UI loop (Tk's Browse made no
    filesystem call at all)."""
    from pinball_decryptor.webui.tabs import emulate as emod
    nas = r"\\sleepy-nas\pinball\cards\godzilla_le-1_16_0.raw"
    with web_app(tmp_path, mfr="stern") as w:
        w.run(lambda: w.window.emulate_card_var.set(nas))

        touched = []

        def guard(real):
            def fn(p, *a, **k):
                if "sleepy-nas" in str(p):
                    touched.append(p)
                    raise OSError("the share is asleep")
                return real(p, *a, **k)
            return fn

        def no_stat(*_a, **_k):
            raise AssertionError("Browse touched the filesystem on the loop")
        monkeypatch.setattr(w.window, "_initialdir_for", no_stat)
        with monkeypatch.context() as m:
            for mod, name in ((emod.os.path, "isdir"), (emod.os.path, "exists"),
                              (emod.os.path, "isfile"), (emod.os, "stat")):
                m.setattr(mod, name, guard(getattr(mod, name)))
            w.answers.append("")
            assert w.call(NS + ".browse") == ""
        assert touched == []
        assert w.asked[-1]["kind"] == "file"
        assert w.asked[-1]["initialdir"] == os.path.dirname(nas)
        assert w.window.emulate_card_var.get() == nas


def test_boot_selector_the_card_decides_a_hand_overrides(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        w.run(lambda: w.window.emulate_card_var.set("x-1.raw"))
        w.run(svc._select_apply, "x-1.raw", "yes", "images.conf names 3 "
              "images", (1, 2))
        s = w.state(NS)
        assert s["select"] is True
        assert s["select_tip"].startswith("This card carries a boot menu "
                                          "(images.conf names 3 images)")
        w.call(NS + ".set_select", False)
        w.run(svc._select_apply, "x-1.raw", "yes", "again", (1, 2))
        assert w.state(NS)["select"] is False       # the hand wins
        assert "PAD_SELECT=0" in w.run(svc._launch_env, ["PAD_CARD=x"])
        # the tab's run is the one a rig makes sound for (PAD-253)
        assert "PAD_AUDIO=1" in w.run(svc._launch_env, ["PAD_CARD=x"])
        # a new card forgets the verdict and the touch
        w.run(lambda: w.window.emulate_card_var.set("y-1.raw"))
        assert svc._select_touched is False
        w.run(svc._select_apply, "y-1.raw", "no", "no codeselect on the card",
              (3, 4))
        assert w.state(NS)["select_tip"].startswith(
            "This card has no boot menu - no codeselect on the card")
        assert not any(a.startswith("PAD_SELECT")
                       for a in w.run(svc._launch_env, ["PAD_CARD=y"]))


def test_overrides_hint_follows_the_box_and_folder(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        from pinball_decryptor.webui import emulate_rig as rig
        assets = _own_assets(w, _svc(w))
        w.run(lambda: assets.set(""))
        assert w.state(NS)["ovr_hint"] == rig.OVR_OFF
        w.call("ui.set", NS, "overrides", True)
        assert w.state(NS)["ovr_hint"] == rig.OVR_NO_ASSETS
        w.run(lambda: assets.set(str(tmp_path)))
        s = w.state(NS)
        assert s["assets"] == str(tmp_path)
        # the WHOLE Tk paragraph is on the page, not its first sentence: it
        # names the wait and that a Replace-tab pick is written into the
        # project folder at Start (must survive #4)
        assert s["ovr_hint"].startswith(rig.OVR_ON)
        assert "the scene edits made on the Scenes tab" in s["ovr_hint"]     # PAD-251
        assert "ovr_short" not in s
        assert "Start prepares them first" in s["ovr_hint"]
        assert "Start applies it to your project folder" in s["ovr_hint"]


def test_overrides_hint_says_scene_edits_ride_along(tmp_path, monkeypatch):
    """PAD-251 (DragonRR): "You don't state whether Emulate will take the new scene
    information".  The opt-in says it carries the Scenes tab's edits, counts this project's,
    and names modes only while the mode maker's preview is on (the clean surface)."""
    from pinball_decryptor.plugins.stern import scene_edit
    with web_app(tmp_path, mfr="stern") as w:
        from pinball_decryptor.webui import emulate_rig as rig
        svc = _svc(w)
        assets = _own_assets(w, svc)
        scene_edit.add(str(tmp_path), "/g/a/scene.radium", {"op": "move", "node": 1, "dx": 4, "dy": 0})
        scene_edit.add(str(tmp_path), "/g/a/scene.radium", {"op": "visible", "node": 2, "on": False})
        scene_edit.add(str(tmp_path), "/g/b/scene.radium", {"op": "visible", "node": 3, "on": False})
        monkeypatch.setattr(type(w.window), "modes_preview_on", lambda self, mfr=None: False)
        w.run(lambda: assets.set(str(tmp_path)))
        hint = w.state(NS)["ovr_hint"]
        assert hint.startswith(rig.OVR_OFF)
        assert "This project has 3 scene edits in 2 scenes." in hint
        assert "modes" not in hint
        monkeypatch.setattr(type(w.window), "modes_preview_on", lambda self, mfr=None: True)
        w.call("ui.set", NS, "overrides", True)
        hint = w.state(NS)["ovr_hint"]
        assert hint.startswith(rig.OVR_ON) and "this project's modes" in hint


def test_overrides_refuse_without_a_baseline(tmp_path, monkeypatch):
    card = tmp_path / "godzilla_le-1_16_0.raw"
    card.write_bytes(b"\0" * 512)
    assets = tmp_path / "assets"
    assets.mkdir()
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch)
        own = _own_assets(w, svc)
        w.run(lambda: own.set(str(assets)))
        w.run(lambda: w.window.emulate_card_var.set(str(card)))
        w.call("ui.set", NS, "overrides", True)
        w.call(NS + ".toggle")
        _wait(w, lambda: not svc._starting)
        w.drain()
        s = w.state(NS)
        assert s["ovr_refused"] is True
        assert "has no .checksums.md5 baseline" in s["ovr_hint"]
        assert s["vals"]["state"] == "Not running"
        assert not any("watch.sh" in " ".join(c) for c in rec.calls)


# ------------------------------------------------------------ save states
_SLOTS = [["godzilla_le/slot1", str(96 << 20), "godzilla_le",
           "Kaiju Rush start", "1758050640"],
          ["godzilla_le/slot2", str(1288490188), "godzilla_le", "",
           "1758101460"],
          ["star_wars_le/slot4", str(88 << 20), "star_wars_le",
           "before wizard", "1756559520"]]


def _slots(w, svc):
    def fill():
        svc._slots_rows = [list(r) for r in _SLOTS]
        svc._slots_total = 1500000000
        svc._slots_free = 65712999999
        svc._slots_paint()
    w.run(fill)


def test_slots_not_read_yet_is_not_no_slots(tmp_path, monkeypatch):
    """Before the first slot read (and all through a WSL boot) the table
    claims nothing: the page shows "No save states" only after a read that
    answered, and a failed read says so in the summary instead."""
    monkeypatch.setattr(sys, "platform", "linux")   # not the Mac's words (PAD-835)
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        s = w.state(NS)
        assert s["slots"] == [] and s["slots_read"] is False

        def failed():
            svc._slots_rows, svc._slots_total, svc._slots_free = [], None, None
            svc._slots_paint()
        w.run(failed)
        s = w.state(NS)
        assert s["slots_read"] is False
        # a Linux desktop has no WSL to blame (PAD-871)
        assert s["slots_sum"] == "Could not read the slots."

        def empty():
            svc._slots_rows, svc._slots_total, svc._slots_free = [], 0, 1 << 30
            svc._slots_paint()
        w.run(empty)
        assert w.state(NS)["slots_read"] is True


def test_macos_manages_its_slots_through_the_box(tmp_path, monkeypatch):
    """★ PAD-835: the Mac's container carries criu now, so its Save states
    panel works. The slot scripts go to padbox.sh as the ORDINARY command
    (it runs them as root inside the box; there is no `wsl -u root` to ask),
    and the words name the Mac's disk and engine, not WSL."""
    from pinball_decryptor.webui.tabs import emulate as tab
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        monkeypatch.setattr(tab, "no_rig", lambda: False)
        monkeypatch.setattr(tab.rig, "rig_cmd",
                            lambda script, *a, env=(): ["padbox.sh", script]
                            + list(a))

        def root(*_a):
            raise AssertionError("rig_cmd_root is WSL-only")
        monkeypatch.setattr(tab.rig, "rig_cmd_root", root)
        monkeypatch.setattr(sys, "platform", "darwin")
        assert w.run(lambda: svc._cmd_root("slots.sh", "list")) == [
            "padbox.sh", "slots.sh", "list"]

        def failed():
            svc._slots_rows, svc._slots_total, svc._slots_free = [], None, None
            svc._slots_paint()
        w.run(failed)
        assert w.state(NS)["slots_sum"] == ("Could not read the slots - is "
                                            "Docker running?")
        _slots(w, svc)
        assert w.state(NS)["slots_sum"].endswith(
            "free on the emulator's disk: 61.2 GB")
        rec = _patch(svc, monkeypatch, answers={
            "slots.sh list": _Done(b"total|0\nfree|1\n")})
        assert w.call(NS + ".slots_refresh") is True
        _wait(w, lambda: any(c[-1] == "list" for c in rec.calls))
        monkeypatch.setattr(sys, "platform", "linux")
        assert w.call(NS + ".slots_refresh") is False


def test_slots_are_scoped_to_the_card(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")   # not the Mac's words (PAD-835)
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        _slots(w, svc)
        assert w.state(NS)["slots_read"] is True
        assert len(w.state(NS)["slots"]) == 3
        assert w.state(NS)["slots_sum"].startswith("3 slots · all slots")
        w.run(lambda: w.window.emulate_card_var.set(
            r"D:\cards\godzilla_le-1_16_0.Release.8G.sdcard.raw"))
        s = w.state(NS)
        assert [r["slot"] for r in s["slots"]] == ["slot1", "slot2"]
        assert s["slots"][0]["name"] == "Kaiju Rush start"
        assert s["slots"][0]["size"] == "96 MB"
        assert s["slots"][1]["size"] == "1.2 GB"
        assert s["slots_sum"] == ("2 slots for godzilla_le · 1 for other game "
                                  "hidden · all slots 1.4 GB · free on the "
                                  "emulator's disk: 61.2 GB")


def test_slot_guards_and_launch(tmp_path, monkeypatch):
    card = tmp_path / "godzilla_le-1_16_0.raw"
    card.write_bytes(b"\0" * 512)
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch)
        _slots(w, svc)
        w.call(NS + ".slot_launch")
        assert w.state(NS)["slots_sum"] == "Pick a slot to launch first."
        w.call(NS + ".slot_rename_begin")
        assert w.state(NS)["slots_sum"] == "Pick a slot to rename first."
        w.call(NS + ".slot_delete")
        assert w.state(NS)["slots_sum"] == "Pick a slot to delete first."
        w.run(lambda: w.window.emulate_card_var.set(
            str(tmp_path / "star_wars_le-1_30_0.raw")))
        assert w.call(NS + ".select_slot", "star_wars_le/slot4") is True
        w.run(lambda: w.window.emulate_card_var.set(str(card)))
        # the slot went out of scope with the card: nothing selected
        assert w.state(NS)["slot_sel"] is None
        w.call(NS + ".select_slot", "godzilla_le/slot1")
        w.call(NS + ".slot_launch")
        assert svc._launch_slot == "godzilla_le/slot1"
        assert any("will load slot 'godzilla_le/slot1' once the game is up"
                   in ln for ln in _lines(w))
        _wait(w, lambda: any("watch.sh" in " ".join(c) for c in rec.calls))
        cmd = next(c for c in rec.calls if "watch.sh" in " ".join(c))
        assert "PAD_SELECT=0" in cmd
        _wait(w, lambda: svc._proc is None and not svc._starting)
        # up: Launch loads into the run
        rec.calls.clear()
        w.run(lambda: setattr(svc, "_last_up", True))
        w.call(NS + ".slot_launch")
        assert w.state(NS)["vals"]["state"] == "Loading save…"
        _wait(w, lambda: any("loadgame.sh" in " ".join(c) for c in rec.calls))
        _wait(w, lambda: not svc._loading)


def test_slot_foreign_title_is_refused(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        _slots(w, svc)
        w.call(NS + ".select_slot", "star_wars_le/slot4")
        w.run(lambda: setattr(svc, "_slot_sel", "star_wars_le/slot4"))
        w.run(lambda: w.window.emulate_card_var.set("godzilla_le-1_16_0.raw"))
        w.run(lambda: svc._slot_by_iid.__setitem__(
            "star_wars_le/slot4", {"game": "star_wars_le", "size": "88 MB"}))
        w.run(lambda: setattr(svc, "_slot_sel", "star_wars_le/slot4"))
        w.call(NS + ".slot_launch")
        assert w.state(NS)["slots_sum"] == ("That save is for star_wars_le - "
                                            "pick that title's card first.")


def test_slot_rename_filters_and_delete_confirms(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        listing = "".join("slot|%s\n" % "|".join(r) for r in _SLOTS) + \
            "total|1500000000\nfree|65712999999\n"
        rec = _patch(svc, monkeypatch, answers={
            "slots.sh list": _Done(listing.encode()),
            "slots.sh": _Done(b"labelled godzilla_le/slot1\n")})
        _slots(w, svc)
        w.call(NS + ".select_slot", "godzilla_le/slot1")
        w.call(NS + ".slot_rename_begin")
        assert w.state(NS)["rename"] == {"slot": "godzilla_le/slot1",
                                         "value": "Kaiju Rush start"}
        w.call(NS + ".slot_rename", "Wizard; rm -rf / $(x) " + "y" * 60)
        assert w.state(NS)["rename"] is None
        _wait(w, lambda: any("label" in c for c in rec.calls))
        cmd = next(c for c in rec.calls if "label" in c)
        label = cmd[-1]
        assert label.startswith("Wizard rm -rf  (x) yyy")
        assert len(label) <= 40 and ";" not in label and "$" not in label
        _wait(w, lambda: w.state(NS)["slots_enabled"] is True)
        if sys.platform == "win32":     # the list is read again after a change
            _wait(w, lambda: any(c[-1] == "list" for c in rec.calls))
            time.sleep(0.2)
            w.drain()
        w.call(NS + ".select_slot", "godzilla_le/slot1")
        w.answers.append("no")
        assert w.call(NS + ".slot_delete") is False
        assert w.asked[-1]["title"] == "Delete save state"
        assert w.asked[-1]["message"].startswith(
            "Delete slot 'godzilla_le/slot1' (96 MB)?")
        w.answers.append("yes")
        rec.calls.clear()
        assert w.call(NS + ".slot_delete") is True
        _wait(w, lambda: any("delete" in c for c in rec.calls))


# ------------------------------------------------------------ card cache
_CACHE = ("entry\tgodzilla_le-1_16_0\t6606028\t7680000\t0\tD:\\Pinball\\cards\\"
          "godzilla_le-1_16_0.raw\n"
          "entry\tjurassic_park_le-1_16_0\t6396314\t7680000\t0\tD:\\x y\\jp.raw\n"
          "disk\t64172851\t262144000\n")


def test_card_cache_manager(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch, answers={
            "--cache-list": _Done(_CACHE.encode()),
            "--cache-drop": _Done(b"dropped\n")})
        assert w.call(NS + ".open_cache") is True
        _wait(w, lambda: (w.state(NS)["cache"] or {}).get("busy") is False)
        c = w.state(NS)["cache"]
        assert [r["label"] for r in c["rows"]] == ["godzilla_le-1_16_0",
                                                   "jurassic_park_le-1_16_0"]
        assert c["rows"][0]["size"] == "6.3 GB"
        assert c["rows"][0]["booted"] == "never"
        assert c["head"] == ("2 cached cards — 12.4 GB on disk · 61.2 GB "
                             "free of 250.0 GB (WSL disk)")
        assert w.call(NS + ".cache_select", ["godzilla_le-1_16_0", "nope"]) == 1
        w.answers.append("no")
        assert w.call(NS + ".cache_delete") is False
        assert w.asked[-1]["message"].startswith(
            "Delete 1 cached card, freeing about 6.3 GB inside WSL?")
        w.answers.append("yes")
        assert w.call(NS + ".cache_delete") is True
        _wait(w, lambda: any("--cache-drop" in c for c in rec.calls))
        _wait(w, lambda: (w.state(NS)["cache"] or {}).get("busy") is False)
        w.call(NS + ".cache_close")
        assert w.state(NS)["cache"] is None


# PAD-739: the Cache window shows each card's image and use, selects what will
# not be missed, keeps the cache under a limit, never deletes a card in use and
# says which deletes failed.
def _cache_739(now):
    d = 86400
    return ("entry\tgz_v1\t9437184\t15000000\t%d\t/mnt/c/Users/u/Desktop/gz v1.raw\n"
            "state\tgz_v1\tchanged\t-\t%d\n"
            "entry\tgz_v2\t9437184\t15000000\t0\t/mnt/c/Users/u/Desktop/gz v2.raw\n"
            "state\tgz_v2\tok\t-\t%d\n"
            "entry\tgz_v3\t8000000\t15000000\t%d\t/mnt/c/Users/u/Desktop/gz v3.raw\n"
            "state\tgz_v3\tok\tmounted\t%d\n"
            "entry\tgz_v4\t7000000\t15000000\t%d\t/mnt/c/Users/u/Desktop/gz v4.raw\n"
            "state\tgz_v4\tgone\t-\t%d\n"
            "leftover\thalf\t600000\t%d\t-\n"
            "limit\t64\t34474368\t/home/u/cardcache\tdistro\n"
            "disk\t900000000\t1000000000\n"
            % (now - 2 * d, now - 9 * d, now - 40 * d, now - 60 * d,
               now - 60 * d, now - d, now - 5 * d, now - 3 * d)).encode()


def test_card_cache_window_pad739(tmp_path, monkeypatch):
    now = int(time.time())
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch, answers={
            "--cache-list": _Done(_cache_739(now)),
            "--cache-limit": _Done(b"[card] cache limit 32 GB (0 = none)\n"),
            "--cache-drop gz_v4": _Done(b"[card] could not delete gz_v4.boot "
                                        b"(permission denied?)\n", rc=1),
            "--cache-drop": _Done(b"[card] dropped cached x\n")})
        assert w.call(NS + ".open_cache") is True
        _wait(w, lambda: (w.state(NS)["cache"] or {}).get("busy") is False)
        c = w.state(NS)["cache"]
        rows = {r["label"]: r for r in c["rows"]}
        assert rows["gz_v1"]["source"] == "Image rebuilt since: copy never used again"
        assert rows["gz_v2"]["booted"].startswith("copied ")      # never booted
        assert rows["gz_v3"]["use"] == "In use" and rows["gz_v3"]["locked"]
        assert rows["gz_v4"]["source"] == "Image deleted or renamed"
        assert rows["half"]["source"] == "Unfinished copy"
        assert c["limit"] == 64 and [o["gb"] for o in c["limits"]] == [32, 64, 128, 256, 0]
        assert "kept under 64 GB" in c["head"] and "4 unused" in c["head"]
        assert "Reclaim space to Windows" in c["note"]
        # Select unused: the rebuilt one, the never-booted 40-day one, the
        # deleted image's and the unfinished copy - not the one in use
        assert w.call(NS + ".cache_select_unused") == 4
        c = w.state(NS)["cache"]
        assert sorted(c["sel"]) == ["gz_v1", "gz_v2", "gz_v4", "half"]
        assert c["sel_text"] == "4 selected — frees about 25.2 GB"
        # a selection holding the card in use: it is left out and said so
        w.call(NS + ".cache_select", ["gz_v3", "gz_v4"])
        w.answers.append("yes")
        assert w.call(NS + ".cache_delete") is True
        msg = w.asked[-1]["message"]
        assert msg.startswith("Delete 1 cached card, freeing about 6.7 GB inside WSL?")
        assert "cannot boot again until its image is back" in msg
        assert "1 selected card is in use and will be kept." in msg
        _wait(w, lambda: any("--cache-drop" in " ".join(x) for x in rec.calls))
        assert not any("gz_v3" in " ".join(x) for x in rec.calls)
        _wait(w, lambda: "Not deleted" in ((w.state(NS)["cache"] or {}).get("hint") or ""))
        assert w.state(NS)["cache"]["hint"] == (
            "Deleted 0 of 1. Not deleted: gz_v4 (could not delete gz_v4.boot "
            "(permission denied?))")
        # a delete that went through points at Reclaim: the cache is on the
        # distro's own disk (/home/u/cardcache), whose file only shrinks then
        w.call(NS + ".cache_select", ["gz_v1"])
        w.answers.append("yes")
        assert w.call(NS + ".cache_delete") is True
        _wait(w, lambda: "Deleted 1 cached card" in ((w.state(NS)["cache"] or {}).get("hint") or ""))
        assert w.state(NS)["cache"]["hint"] == (
            "Deleted 1 cached card, about 9.0 GB freed inside WSL. Windows "
            "gets the space back when you use Reclaim space to Windows in "
            "Settings ▸ Manage disk space.")
        # only the card in use: nothing to ask, nothing run
        _wait(w, lambda: (w.state(NS)["cache"] or {}).get("busy") is False)
        w.call(NS + ".cache_select", ["gz_v3"])
        n = len(rec.calls)
        assert w.call(NS + ".cache_delete") is False
        assert len(rec.calls) == n
        # a lower limit than the cache holds asks first, then runs the rig's trim
        w.answers.append("yes")
        assert w.call(NS + ".cache_set_limit", 32) is True
        assert w.asked[-1]["title"] == "Card cache limit"
        _wait(w, lambda: any("--cache-limit" in x for x in rec.calls))
        assert [x for x in rec.calls if "--cache-limit" in x][-1][-1] == "32"


def test_card_cache_window_on_its_own_disk_pad1459(tmp_path, monkeypatch):
    # a user's cache on its own XFS disk: the cards share identical blocks, so
    # what they hold is the disk's real use, not their sizes added up
    now = int(time.time())
    text = _cache_739(now).replace(b"limit	64	34474368	/home/u/cardcache	distro",
                                   b"limit	64	16766020	/mnt/wsl/padcache/cardcache	disk")
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        _patch(svc, monkeypatch, answers={"--cache-list": _Done(text)})
        assert w.call(NS + ".open_cache") is True
        _wait(w, lambda: (w.state(NS)["cache"] or {}).get("busy") is False)
        head = w.state(NS)["cache"]["head"]
        assert head.startswith("5 cached cards — 16.0 GB on disk (32.9 GB of cards: "
                               "identical blocks are stored once)"), head
        assert "kept under 64 GB" in head


def test_card_cache_disk_made_on_start_and_moved_after_stop_pad1459(tmp_path, monkeypatch):
    # a user (no card store): Start makes the cache's own disk, sized from the
    # old cache, and moves the old cache in the background; a move that finds
    # the old cache in use is tried again after Stop, and once it has moved it
    # is never asked again
    from pinball_decryptor.core import rigdata
    from pinball_decryptor.webui import emulate_rig
    from pinball_decryptor.webui.tabs import emulate as tab_mod
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        logs = []
        monkeypatch.setattr(svc, "_log", logs.append)
        monkeypatch.setattr(tab_mod.sys, "platform", "win32")
        monkeypatch.setattr(rigdata, "cards_exists", lambda: False)
        state = {"exists": False}
        monkeypatch.setattr(rigdata, "cache_disk_exists", lambda: state["exists"])
        made = []

        def ensure(d, mkfs, size_gb=0, log=None, runner=None):
            made.append((d, list(mkfs), size_gb))
            state["exists"] = True
            return "/mnt/wsl/padcache"
        monkeypatch.setattr(rigdata, "ensure_cache_disk", ensure)
        moves = [b"busy the old cache is in use; copied, switching at the next run\n",
                 b"[cachedisk] moving the card cache (12G) onto its own disk, sharing identical blocks\n"
                 b"moved 2 12575016\n"]
        calls = []

        def run(cmd, **kw):
            j = " ".join(map(str, cmd))
            calls.append(j)
            if "--cache-list" in j:
                return _Done(b"limit\t64\t30000000\t/home/pad/cardcache\tdistro\n")
            if "cachedisk.sh move" in j:
                return _Done(moves.pop(0))
            return _Done(b"")
        monkeypatch.setattr(svc, "_run", run)
        monkeypatch.setattr(emulate_rig, "rig_cmd_root", lambda s, *a: ["wsl-root", s] + list(a))
        svc._ensure_cache_disk("PAD-Runtime")
        assert made and made[0][0] == "PAD-Runtime" and made[0][2] == 64 + 32
        assert made[0][1][0] == "bash" and made[0][1][1].endswith("/cachedisk.sh") and made[0][1][2] == "mkfs"
        _wait(w, lambda: len(moves) == 1 and not svc._cache_moving)   # Start's move ran
        assert not getattr(svc, "_cache_moved", False)             # in use: nothing switched yet
        svc._cache_move_later()                                     # what Stop runs
        _wait(w, lambda: getattr(svc, "_cache_moved", False) and not svc._cache_moving)
        assert any("(2 cards, 12.0 GB) is on its own disk now" in l for l in logs), logs
        assert any(l.startswith("[emulate] moving the card cache") for l in logs), logs
        n = len(calls)
        svc._cache_move_later()
        svc._ensure_cache_disk("PAD-Runtime")
        assert [c for c in calls[n:] if "cachedisk.sh" in c] == []   # moved: never asked again
        # the card store's machine: none of it
        monkeypatch.setattr(rigdata, "cards_exists", lambda: True)
        made.clear()
        svc._cache_moved = False
        svc._ensure_cache_disk("PAD-Runtime")
        svc._cache_move_later()
        assert made == [] and [c for c in calls[n:] if "cachedisk.sh" in c] == []


# ------------------------------------------------- setup, runtime, Docker
def test_check_setup_without_a_rig_says_so(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        assert w.call(NS + ".check_setup") is False
        assert w.state(NS)["check_label"] == "Check setup…"
        assert w.state(NS)["check_enabled"] is True
        log = _lines(w)
        assert "[emulate] checking what this PC needs…" in log


def test_setup_notice_and_fix_button(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        from pinball_decryptor.webui import emulate_rig as rig
        svc = _svc(w)
        monkeypatch.setattr(rig, "setup_settled", lambda f: False)
        monkeypatch.setattr(rig, "setup_fixable", lambda f: True)
        monkeypatch.setattr(rig, "setup_notice",
                            lambda f, can_fix: "This PC cannot run the "
                                               "emulator yet.")
        monkeypatch.setattr(rig, "setup_report", lambda f: ["setup check:"])
        svc._setup_report_next = True
        w.run(svc._setup_apply, {"x": 1})
        s = w.state(NS)
        assert s["setup_msg"] == "This PC cannot run the emulator yet."
        assert s["setup_btn"] is (sys.platform == "win32")
        assert "[emulate] setup check:" in _lines(w)
        monkeypatch.setattr(rig, "setup_settled", lambda f: True)
        w.run(svc._setup_apply, {"x": 1})
        assert w.state(NS)["setup_msg"] == ""
        assert w.state(NS)["setup_btn"] is False


def test_setup_fix_asks_with_every_step(tmp_path, monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Set up emulator… is the WSL route")
    with web_app(tmp_path, mfr="stern") as w:
        from pinball_decryptor.webui import emulate_rig as rig
        svc = _svc(w)
        rec = _patch(svc, monkeypatch)
        monkeypatch.setattr(rig, "setup_fix_steps",
                            lambda f: ["Install in WSL:  ffmpeg"])
        w.answers.append("no")
        assert w.call(NS + ".setup_fix") is False
        q = w.asked[-1]
        assert q["title"] == "Set up the emulator"
        assert "  •  Install in WSL:  ffmpeg" in q["message"]
        assert not rec.calls


def test_runtime_notice_only_when_stale(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        w.run(svc._runtime_apply, ("absent", ""))
        assert w.state(NS)["rt_msg"] == ""
        w.run(svc._runtime_apply, ("stale", "old"))
        s = w.state(NS)
        assert s["rt_msg"].startswith("The emulator's Linux is from an older")
        assert s["rt_btn"] is (sys.platform == "win32")
        w.run(svc._runtime_apply, ("foreign", ""))
        assert w.state(NS)["rt_btn"] is False
        assert "will not touch it" in w.state(NS)["rt_msg"]


def test_runtime_offered_when_own_wsl_logs_in_as_root(tmp_path, monkeypatch):
    """PAD-659: the app's installer leaves Ubuntu logging in as root, and the
    game window is black there.  With no runtime yet, the tab offers the
    app's own Linux (an ordinary user) as one button - whichever of the
    status poll and the setup facts arrives first."""
    from pinball_decryptor.webui import emulate_rig as rig
    monkeypatch.setattr(rig._runtime_ui, "can_install", lambda: True)
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        w.run(svc._runtime_apply, ("absent", ""))
        assert w.state(NS)["rt_msg"] == ""          # facts not in yet
        w.run(svc._setup_apply, {"user": "root"})
        s = w.state(NS)
        assert "set up with an ordinary user account" in s["rt_msg"]
        assert "Your own WSL distro is not changed" in s["rt_msg"]
        from pinball_decryptor.core import runtime
        assert "about %d MB" % round(runtime.IMAGE.size / 1e6) in s["rt_msg"]
        assert s["rt_btn"] is True
        assert s["rt_label"] == "Install emulator Linux…"
        assert sum("its own Linux for the emulator" in ln
                   for ln in _lines(w)) == 1
        # the poll repeats; the log line does not
        w.run(svc._runtime_apply, ("absent", ""))
        assert sum("its own Linux for the emulator" in ln
                   for ln in _lines(w)) == 1
        # once installed (or for an ordinary user) the offer goes away
        w.run(svc._runtime_apply, ("ready", ""))
        assert w.state(NS)["rt_msg"] == "" and w.state(NS)["rt_btn"] is False
        w.run(svc._setup_apply, {"user": "dave"})
        w.run(svc._runtime_apply, ("absent", ""))
        assert w.state(NS)["rt_msg"] == ""
        # a stale runtime keeps its own wording and button label
        w.run(svc._runtime_apply, ("stale", "old"))
        assert w.state(NS)["rt_label"] == "Update emulator Linux…"


def test_runtime_install_rechecks_setup(tmp_path, monkeypatch):
    """After the install the setup facts are asked again, in the Linux the
    emulator now runs in, so the root warning does not linger."""
    from pinball_decryptor.webui import emulate_rig as rig
    from pinball_decryptor.webui.tabs import emulate as emod
    monkeypatch.setattr(rig._runtime_ui, "can_install", lambda: True)
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        w.run(svc._setup_apply, {"user": "root"})
        w.run(svc._runtime_apply, ("absent", ""))
        monkeypatch.setattr(rig._runtime_ui, "ensure",
                            lambda say, **k: "ready")
        monkeypatch.setattr(svc, "_ensure_data_disk", lambda: None)
        rechecked = []
        monkeypatch.setattr(svc, "_setup_recheck",
                            lambda: rechecked.append(1))
        with monkeypatch.context() as m:
            m.setattr(emod, "no_rig", lambda: False)
            assert w.call(NS + ".runtime_fix") is True
            assert w.state(NS)["rt_label"] == "Installing…"
            _wait(w, lambda: w.state(NS)["rt_enabled"] is True)
            _wait(w, lambda: rechecked == [1])


def test_runtime_replace_asks_the_one_consent(tmp_path, monkeypatch):
    """Replacing the emulator's Linux deletes save states: the question is
    ``_runtime_ui.ask_before_replacing``'s own (one wording), on the page."""
    from pinball_decryptor.webui import emulate_rig as rig
    from pinball_decryptor.webui.tabs import emulate as emod
    with web_app(tmp_path, mfr="stern") as w:
        seen = []

        def ensure(say, progress=None, ask=None, on_blocked=None):
            seen.append(ask())
            return "stale"
        monkeypatch.setattr(rig._runtime_ui, "ensure", ensure)
        assert not hasattr(rig, "replace_runtime_question")
        with monkeypatch.context() as m:
            m.setattr(emod, "no_rig", lambda: False)
            w.answers.append("no")
            assert w.call(NS + ".runtime_fix") is True
            _wait(w, lambda: w.state(NS)["rt_enabled"] is True)
        assert seen == [False]
        asked = w.asked[-1]
        assert asked["title"] == "Replace the emulator's Linux?"
        assert "any SAVE STATES you made while running in it" in \
            asked["message"]


def test_runtime_from_a_file_installs_off_the_loop(tmp_path, monkeypatch):
    """The blocked-download route: the questions on the page (the replace one
    is _runtime_ui's own), and the status check and the install on a
    worker, never on the UI loop."""
    import threading
    from pinball_decryptor.core import runtime
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        loop_thread = w.run(threading.current_thread)
        where = []

        def status(*_a, **_k):
            where.append(threading.current_thread())
            return ("stale", "old")

        def install(**kw):
            where.append(threading.current_thread())
            installs.append(kw)
        installs = []
        monkeypatch.setattr(runtime, "status", status)
        monkeypatch.setattr(runtime, "install", install)
        image = tmp_path / runtime.IMAGE.filename
        image.write_bytes(b"x")
        w.answers.extend(["yes", str(image), "yes"])
        w.run(svc._offer_from_file, RuntimeError("the download was blocked"))
        _wait(w, lambda: bool(installs))
        titles = [a["title"] for a in w.asked[-3:]]
        assert titles == ["Install the runtime from a file",
                          "Choose the downloaded %s" % runtime.IMAGE.filename,
                          "Replace the emulator's Linux?"]
        assert w.asked[-3]["message"].startswith("the download was blocked")
        assert installs[0]["source"] == str(image)
        assert installs[0]["replace"] is True
        assert loop_thread not in where


def test_docker_notice_states(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        from pinball_decryptor.webui import emulate_rig as rig
        svc = _svc(w)
        monkeypatch.setattr(rig, "engine_setup_plan", lambda cli=None: None)
        w.run(svc._docker_apply, "stopped")
        s = w.state(NS)
        assert s["docker_btn"] == "Start Docker"
        assert s["docker_msg"].startswith("Docker is installed but not "
                                          "running")
        w.run(svc._docker_apply, "absent")
        assert w.state(NS)["docker_btn"] == "Get Docker…"
        w.run(svc._docker_apply, "ok")
        assert w.state(NS)["docker_msg"] == ""
        assert w.state(NS)["docker_btn"] is None


# ------------------------------------------------ Restart WSL / windows
def test_restart_wsl_and_reset_windows_refuse_while_up(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch)
        w.run(lambda: setattr(svc, "_last_up", True))
        assert w.call(NS + ".reset_windows") is False
        assert w.asked[-1]["title"] == "Reset windows"
        assert w.asked[-1]["message"].startswith("Stop the emulator first.")
        if sys.platform == "win32":
            assert w.call(NS + ".restart_wsl") is False
            assert w.asked[-1]["title"] == "Restart WSL"
        else:
            assert w.call(NS + ".restart_wsl") is False
        assert not rec.calls


def test_reset_windows_runs_winreset(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        from pinball_decryptor.webui import emulate_rig as rig
        svc = _svc(w)
        rec = _patch(svc, monkeypatch, answers={
            "winreset.sh": _Done(b"forgot ~/.pad_windows\n")})
        monkeypatch.setattr(rig, "forget_playfield_pos",
                            lambda: "forgot the playfield window position "
                                    "(10, 20)")
        w.answers.append("yes")
        assert w.call(NS + ".reset_windows") is True
        assert w.asked[-1]["message"].startswith(
            "Forget where the emulator windows were?")
        _wait(w, lambda: not svc._winresetting)
        w.drain()
        assert any("winreset.sh" in " ".join(c) for c in rec.calls)
        assert any("forgot the playfield window position" in ln
                   for ln in _lines(w))
        assert w.state(NS)["winreset_enabled"] is True


def test_restart_wsl_shuts_wsl_down(tmp_path, monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Restart WSL… is Windows only")
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch)
        w.answers.append("yes")
        assert w.call(NS + ".restart_wsl") is True
        assert w.state(NS)["vals"]["state"] == "Restarting WSL…"
        _wait(w, lambda: not svc._resetting)
        w.drain()
        joined = [" ".join(c) for c in rec.calls]
        assert any("killgame.sh" in c for c in joined)
        assert "wsl.exe --shutdown" in joined
        assert any("WSL is down; it restarts by itself" in ln
                   for ln in _lines(w))


# ---------------------------------------------------------------- quit
def test_shutdown_takes_a_run_down(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        rec = _patch(svc, monkeypatch)
        w.run(w.window.emulate_shutdown)
        assert rec.calls == []
        # a run on the rig this app did not start - a session's hidden run
        # on rig 0 - is not the app's to end (PAD-253)
        w.run(lambda: setattr(svc, "_last_up", True))
        w.run(w.window.emulate_shutdown)
        assert rec.calls == []
        # the one it started is
        w.run(lambda: setattr(svc, "_started_here", True))
        w.run(w.window.emulate_shutdown)
        assert any("killgame.sh" in " ".join(c) for c in rec.calls)



def test_a_scene_edit_is_handed_to_the_running_game(tmp_path, monkeypatch):
    """PAD-251: the game running over a project's edits takes a scene live
    (tools/spike2_emu/livescene.sh); another project's, or a stopped one, does not."""
    import subprocess
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        assert svc.live_scene_target(str(tmp_path)) is None
        out = str(tmp_path / "set")
        assert svc._live_ready(str(tmp_path), out, ["PAD_OVERRIDE_DIR=x"]) == ["PAD_OVERRIDE_DIR=x"]
        assert svc.live_scene_target(str(tmp_path)) is None            # nothing up yet
        svc._last_up = True
        assert svc.live_scene_target(str(tmp_path)) == out
        assert svc.live_scene_target(str(tmp_path / "other")) is None
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, calls[-1][-2].endswith("x.radium") and 3 or 0,
                                               b"", b"")
        monkeypatch.setattr(svc, "_run", fake_run)
        monkeypatch.setattr(svc, "_cmd", lambda script, *a, env=(): [script, *a])
        assert svc.push_live_scene("/g/demand_loaded/a/scene.radium", b"new") == "sent"
        assert calls[-1][0] == "livescene.sh" and calls[-1][1] == "/g/demand_loaded/a/scene.radium"
        assert svc.push_live_scene("/g/x.radium", b"new") == "not_in_set"
        svc._live_ready(str(tmp_path), out, None)                       # a refused set
        assert svc.live_scene_target(str(tmp_path)) is None
        svc._last_up = False


def test_the_scenes_tab_edits_have_their_own_tick_under_the_opt_in(tmp_path, monkeypatch):
    """PAD-251 (DragonRR: "there is no separate on off checkbox"): with the opt-in on, a
    project with Scenes tab edits offers "Include my Scenes tab edits"; off, the set is built
    without them, a set built the other way is not reused, and nothing is handed to a running
    game live."""
    from pinball_decryptor.plugins.stern import scene_edit
    from pinball_decryptor.webui import emulate_core
    with web_app(tmp_path, mfr="stern") as w:
        from pinball_decryptor.webui import emulate_rig as rig
        svc = _svc(w)
        assets = _own_assets(w, svc)
        w.run(lambda: assets.set(str(tmp_path)))
        assert not w.state(NS).get("scene_edits_offer")
        scene_edit.add(str(tmp_path), "/g/a/scene.radium", {"op": "move", "node": 1, "dx": 4, "dy": 0})
        w.call("ui.set", NS, "overrides", True)
        s = w.state(NS)
        assert s["scene_edits_offer"] and s["scene_edits"] is True
        assert "the scene edits made on the Scenes tab" in s["ovr_hint"]
        w.call("ui.set", NS, "scene_edits", False)
        assert "except the Scenes tab's edits" in w.state(NS)["ovr_hint"]
        assert svc._live_ready(str(tmp_path), str(tmp_path / "set"), ["x"]) == ["x"]
        svc._last_up = True
        assert svc.live_scene_target(str(tmp_path)) is None           # nothing live when off
        svc._last_up = False
    card = tmp_path / "c.raw"
    card.write_bytes(b"\0" * 64)
    st = os.stat(str(card))
    man = {"card": {"path": os.path.abspath(str(card)), "size": st.st_size, "mtime": int(st.st_mtime)},
           "assets": os.path.abspath(str(tmp_path)), "assets_fingerprint": "fp", "scene_edits": True}
    assert emulate_core.overrides_reason(man, str(card), str(tmp_path), "fp") == ""
    assert "switched off" in emulate_core.overrides_reason(man, str(card), str(tmp_path), "fp",
                                                          scene_edits=False)
    old = dict(man)
    old.pop("scene_edits")                                           # a set from before the tick
    assert emulate_core.overrides_reason(old, str(card), str(tmp_path), "fp") == ""


def test_start_refuses_a_game_code_package(tmp_path, monkeypatch):
    """PAD-1644: Stern's .spk.zip download is not a card: Start says so and what to use,
    before any rig is claimed (the rig's own guard said "no games partition")."""
    from pinball_decryptor.webui import emulate_rig
    from pinball_decryptor.core import rigslot
    monkeypatch.setattr(emulate_rig, "rig_available", lambda: True)
    claims = []
    monkeypatch.setattr(rigslot, "claim_for_run", lambda *a, **k: claims.append(1))
    pkg = tmp_path / "iron_maiden_le-1_18_0.spk.zip"
    pkg.write_bytes(b"PK\x05\x06" + b"\0" * 18)
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        w.run(lambda: w.window.emulate_card_var.set(str(pkg)))
        w.call(NS + ".toggle")
        assert svc.last_refusal.startswith(
            "iron_maiden_le-1_18_0.spk.zip is Stern's game code download")
        assert "SD card image" in svc.last_refusal
        assert claims == []


def test_a_new_start_takes_down_an_old_refusal(tmp_path, monkeypatch):
    """PAD-2166: "the preparation was canceled" stayed beside the edits box
    through the next Start's own (successful) preparation."""
    from pinball_decryptor.core import rigslot
    from pinball_decryptor.webui import emulate_rig as rig
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        assets = _own_assets(w, svc)
        w.run(lambda: assets.set(str(tmp_path)))
        w.call("ui.set", NS, "overrides", True)
        w.run(svc._overrides_refuse, "the preparation was canceled; nothing was started")
        w.drain()
        assert w.state(NS)["ovr_refused"] is True
        monkeypatch.setattr(rigslot, "claim_for_run", lambda *a, **k: None)
        monkeypatch.setattr(rigslot, "board", lambda *a, **k: [{}])
        w.run(svc.start)                         # refused (no rig), but past the old note
        w.drain()
        s = w.state(NS)
        assert s["ovr_refused"] is False
        assert s["ovr_hint"].startswith(rig.OVR_ON)
