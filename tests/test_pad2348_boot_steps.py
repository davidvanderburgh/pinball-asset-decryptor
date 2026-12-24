"""PAD-2348: the emulator's start shown as steps.  The two recorded starts
(Godzilla LE 1.16 on a real rig) are replayed through the reader, and the tab
is driven the way its run and its poll drive it."""

import io
import subprocess

import pytest
from PIL import Image

from pinball_decryptor.core import boot_steps
from pinball_decryptor.plugins.stern.boot_steps import FROM_SAVED, FULL, Spike2Boot
from pinball_decryptor.webui import boot_show, emulate_rig
from tests.test_webui_emulate import _svc, no_wsl, rig_on  # noqa: F401
from tests.webui_harness import web_app

SAVED_LINE = "[watch] Starting from the saved boot: 2 edits changed."
FULL_LINE = "[watch] Booting: this card has no saved boot yet."


def up(state, pct=None, words="", **kw):
    d = {"running": "1", "procs": "1", "state": state}
    if pct is not None:
        d.update(boot_pct=str(pct), boot_words=words)
    return dict(d, **kw)


OFF = {"running": "0", "procs": "0", "state": "off"}


def keys(boot):
    return [s.key for s in boot.steps]


def play(boot, events):
    seen = [boot.key]
    for ev in events:
        boot.line(ev) if isinstance(ev, str) else boot.status(ev)
        if boot.key != seen[-1]:
            seen.append(boot.key)
    return seen


def test_a_full_boot_lights_every_step_in_turn():
    b = Spike2Boot(1)
    seen = play(b, [OFF, FULL_LINE, up("booting", 55), up("techalerts", 80, "Bringing up node boards…"),
                    up("techalerts", 84, "Node boards: 8 found"), up("techalerts", 95), up("attract")])
    assert seen == ["start", "boot", "nodes", "alerts", "ready"]
    assert b.kind == FULL and b.done and b.pct == 100


def test_a_saved_boot_shows_the_load_and_not_the_boot_it_drops():
    b = Spike2Boot(1)
    seen = play(b, [OFF, SAVED_LINE, up("booting", 55), up("techalerts", 80), OFF, up("attract", game="7.200")])
    assert seen == ["start", "saved", "ready"]
    assert b.kind == FROM_SAVED and keys(b) == ["start", "saved", "ready"]


def test_a_status_ahead_of_the_verdict_is_put_right_by_it():
    b = Spike2Boot(1)
    seen = play(b, [up("booting", 55), SAVED_LINE, up("techalerts", 80), up("attract")])
    assert seen == ["start", "boot", "saved", "ready"]


def test_a_saved_boot_that_would_not_load_becomes_a_full_one():
    b = Spike2Boot(1)
    seen = play(b, [SAVED_LINE, "[watch] Booting: the saved boot would not load.", up("booting", 55), up("techalerts", 80),
                    up("attract")])
    assert seen == ["start", "saved", "boot", "nodes", "ready"]


def test_with_saved_boots_off_the_status_alone_tells():
    assert play(Spike2Boot(1), [OFF, up("booting", 55), up("techalerts", 82), up("attract")]) == \
        ["start", "boot", "nodes", "ready"]


def test_nothing_goes_back():
    b = Spike2Boot(1)
    play(b, [FULL_LINE, up("techalerts", 95), up("booting", 55), up("techalerts", 80)])
    assert b.key == "alerts" and b.pct == 95


def test_restart_reads_only_the_new_game():
    now = [0.0]

    def at(secs, ev):
        now[0] = secs
        return ev

    b = Spike2Boot(1, restart=True, clock=lambda: now[0])
    seen = play(b, (at(*e) for e in [
        (1, up("attract", game_age="60.0")), (5, FULL_LINE), (6, up("attract", game_age="65.0")),
        (8, up("attract")),             # gone while it was asked about
        (9, OFF), (12, up("booting", 55, game_age="1.5")), (40, up("attract", game_age="29.5"))]))
    assert seen == ["start", "boot", "ready"]


def test_a_restart_is_not_ready_on_the_closing_game():
    """Seen on the rig: another process of the old game answered as it closed,
    and the panel said Game running two seconds before it went."""
    now = [8.45]
    b = Spike2Boot(1, restart=True, clock=lambda: now[0])
    b._t0 = 0.0
    assert play(b, [up("attract", game_age="58.2")]) == ["start"]
    assert not b.new_game(up("attract", game_age="58.2"))
    assert play(b, [SAVED_LINE, up("attract", game_age="2.0")]) == ["start", "saved", "ready"]


def test_a_restart_the_run_refused_leaves_the_game_ready():
    b = Spike2Boot(1, restart=True)
    b.line("[watch] Restart game: the game did not stop; it is left running")
    assert b.done


def test_edits_and_card_copy_come_first_only_when_they_happen():
    b = Spike2Boot(1)
    b.before(boot_steps.EDITS, "Preparing 2 of 4", 50)
    assert keys(b) == ["edits", "start", "ready"] and b.key == "edits" and b.pct == 20
    b.before_over()
    b.before(boot_steps.COPY, "Copying the card 10%", 10)
    assert keys(b) == ["edits", "copy", "start", "ready"] and b.key == "copy"
    b.before_over()
    b.line(FULL_LINE)
    b.before(boot_steps.EDITS)
    assert keys(b) == ["edits", "copy", "start", "boot", "nodes", "alerts", "ready"] and b.key == "boot"


def test_stuck_says_so_and_lets_go_when_it_gets_through():
    b = Spike2Boot(1)
    b.line(FULL_LINE)
    b.status(up("techalerts", 92), stuck="Stuck at Tech Alerts")
    assert b.failed and b.key == "alerts" and b.words == "Stuck at Tech Alerts" and not b.under_way
    b.status(up("attract"))
    assert b.done and not b.failed


def _png(colours):
    im = Image.new("RGB", (1360, 768), colours[0])
    im.paste(colours[-1], (0, 0, 400, 400))
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def test_a_blank_frame_is_no_picture():
    assert boot_show.screen_jpeg(_png([(0, 0, 0)])) is None
    pic = boot_show.screen_jpeg(_png([(0, 0, 0), (240, 200, 90)]))
    assert pic.startswith("data:image/jpeg;base64,") and len(pic) < 60000


@pytest.fixture
def tab(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        monkeypatch.setattr(svc, "_tab_visible", lambda: True)
        w.call("ui.select_tab", "emulate")
        w.drain()
        monkeypatch.setattr(svc, "_schedule_poll", lambda *a, **k: None)
        monkeypatch.setattr(svc, "_thread", lambda fn: fn())
        monkeypatch.setattr(svc, "_post", lambda fn, *a: fn(*a))
        monkeypatch.setattr(emulate_rig, "status_cmd", lambda script="status.sh": ["AS-ROOT", script])
        shots = []

        def run(cmd, **kw):
            shots.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, _png([(0, 0, 0), (240, 200, 90)]), b"")
        monkeypatch.setattr(svc, "_run", run)
        svc.shots = shots
        yield w, svc


def test_the_tab_follows_a_saved_boot(tab):
    w, svc = tab

    def go():
        svc._launch_serial = 5
        svc._boot_begin(Spike2Boot)
        assert svc._boot_poll_ms() == svc.POLL_BOOT_MS
        svc._boot_line(4, FULL_LINE)                    # an earlier run's
        assert svc.get("boot")["key"] == "start"
        svc._boot_line(5, SAVED_LINE)
        svc._apply_inner(up("booting", 55))
        assert svc.get("vals")["state"] == "Loading the saved boot…" and not svc.shots
        svc._apply_inner(dict(OFF))
        assert svc.get("vals")["state"] == "Loading the saved boot…"
        svc._apply_inner(up("attract", game="7.200"))
        assert svc.get("boot")["done"] and svc.get("vals")["state"] == "Game running"
        assert svc.shots and svc.get("boot_pic").startswith("data:image/jpeg")
        assert svc._boot_poll_ms() is None
        svc._apply_inner(dict(OFF))
        assert svc.get("boot") is None and svc.get("boot_pic") == ""
    w.run(go)


def test_a_run_that_dies_on_the_way_keeps_its_step(tab):
    w, svc = tab

    def go():
        svc._launch_serial = 5
        svc._boot_begin(Spike2Boot)
        svc._boot_line(5, FULL_LINE)
        svc._boot_run_over(5, 1)
        b = svc.get("boot")
        assert b["failed"] and b["key"] == "boot" and b["words"] == "The game did not start."
        svc._boot_begin(Spike2Boot)
        svc._boot_run_over(5, 0)
        assert svc.get("boot") is None
    w.run(go)


def test_a_renderer_with_no_answer_is_left_alone(tab, monkeypatch):
    w, svc = tab
    asked = []
    monkeypatch.setattr(svc, "_run", lambda cmd, **kw: asked.append(cmd) or subprocess.CompletedProcess(cmd, 1, b"", b""))
    monkeypatch.setattr(svc, "BOOT_PIC_S", 0)

    def go():
        svc._boot_begin(Spike2Boot)
        svc._boot_line(svc._launch_serial, FULL_LINE)
        for _ in range(20):
            svc._apply_inner(up("booting", 55))
        assert len(asked) == svc.BOOT_PIC_TRIES
        assert "bootshot.sh" in " ".join(asked[0])
    w.run(go)


@pytest.mark.parametrize("key,era,shown", [("stern", "spike2", True), ("stern", "spike3", False), ("jjp", "", False)])
def test_offered(key, era, shown):
    class M:
        pass
    m = M()
    m.key, m.current_era = key, era
    assert boot_steps.offered(m) is shown
