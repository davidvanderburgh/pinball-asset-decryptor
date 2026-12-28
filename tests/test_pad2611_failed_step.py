"""PAD-2611: a run that fails keeps the step it was in, how far its bar was and the log line that says why, for the page to
show in red until the next run.  (The look itself: scripts/shot_pad2611.py.)"""
import os

import pytest

import pinball_decryptor.app as app_mod
from pinball_decryptor.core import remote_send
from pinball_decryptor.webui import multiboot_core as mt
from tests.webui_harness import web_app

STATIC = os.path.join(os.path.dirname(__file__), os.pardir, "pinball_decryptor", "webui", "static")


@pytest.fixture(scope="module")
def shared(tmp_path_factory):
    with web_app(tmp_path_factory.mktemp("pad2611"), mfr="stern") as w:
        yield w


@pytest.fixture
def w(shared, monkeypatch):
    boxes = []
    for box in ("showinfo", "showwarning", "showerror"):
        monkeypatch.setattr(app_mod.messagebox, box, lambda *a, **k: boxes.append((a[0], failed(shared))))
    monkeypatch.setattr(app_mod.messagebox, "askyesno", lambda *a, **k: False)
    shared.boxes = boxes
    yield shared
    shared.run(lambda: (setattr(shared.app, "_cancel_requested", False), shared.window.set_running(True),
                        shared.window.set_running(False)))


def footer(w):
    return w.window.ctx.store.get("shell", "footer")


def failed(w):
    return footer(w).get("failed")


def lines(w):
    return list(w.window._log["stern"])


def line(w):
    return next(e for e in lines(w) if e["id"] == failed(w)["line"])


def go(w, mode, phase, pct, *log):
    win = w.window
    win.set_running(True, mode=mode)
    win.reset_steps(mode=mode)
    win.set_phase(phase, mode=mode)
    if pct is not None:
        win.set_progress(pct, 100, mode=mode)
    for text in log:
        win.append_log(text, "error")


def end(w, mode, summary, success=False, **attrs):
    w.app._active_mode = mode
    w.app._staging_failures = []
    for k, v in attrs.items():
        setattr(w.app, k, v)
    w.app._on_done(success, summary)


@pytest.mark.parametrize("mode,attrs,box", [
    ("extract", {}, "Extract Failed"),
    ("write", {}, "Write Failed"),
    ("write", {"_send_active": True, "_send_kind": ""}, "Send to machine"),
    ("write", {"_send_active": True, "_send_kind": "grow"}, "Grow the card"),
    ("write", {"_revert_active": True}, "Revert Failed"),
    ("extract", {"_read_card_active": True}, "Card Read Failed"),
    ("extract", {"_autoname_active": True}, "Auto-name Failed"),
])
def test_every_run_that_fails_shows_where(w, mode, attrs, box):
    def run():
        go(w, mode, 1, 42)
        phases = list(w.window._phases[mode])
        end(w, mode, "The disk went away. (%s)" % box, **attrs)
        return phases
    phases = w.run(run)
    f = failed(w)
    assert (f["index"], f["pct"], f["phases"], f["mfr"]) == (1, 42, phases, "stern")
    assert line(w)["text"] == "The disk went away. (%s)" % box and line(w)["level"] == "error"
    assert [e["text"] for e in lines(w)].count(line(w)["text"]) == 1
    # it is there before the dialog, which holds everything else up until it is clicked
    assert w.boxes == [(box, f)]


def test_a_sends_own_steps_stay_when_the_tab_gets_its_row_back(w):
    def run():
        w.window.set_write_phases(remote_send.SEND_PHASES)
        w.window.show_phase_row("write", borrow=True)
        go(w, "write", 2, 43)
        end(w, "write", "It stopped answering.", _send_active=True, _send_kind="")
        w.window.set_write_phases(("Something", "else"))
        w.window.reset_steps(mode="write")
        w.window.show_phase_row("extract")
    w.run(run)
    assert failed(w)["phases"] == list(remote_send.SEND_PHASES) and failed(w)["index"] == 2


def test_a_cancel_or_a_success_is_not_a_failure(w):
    w.run(lambda: (go(w, "write", 1, 10), end(w, "write", "Cancelled", _cancel_requested=True)))
    assert failed(w) is None
    w.run(lambda: (go(w, "write", 1, 10), end(w, "write", "Sent.", True, _send_active=True, _send_kind="")))
    assert failed(w) is None


def test_the_next_run_starts_clean(w):
    w.run(lambda: (go(w, "write", 1, 10), end(w, "write", "It broke.")))
    assert failed(w)
    w.run(lambda: w.window.set_running(True, mode="write"))
    assert failed(w) is None


def test_the_bar_is_never_guessed(w):
    win = w.window

    def fail():
        win.fail_run("It broke.")
        win.set_running(False)
        return failed(w)["pct"], failed(w)["index"]
    # busy after a number: the bar was last seen there
    assert w.run(lambda: (go(w, "write", 1, 30), win.set_progress(0, 0, mode="write"), fail())[-1]) == (30, 1)
    # no number yet, and no step yet
    assert w.run(lambda: (win.set_running(True, mode="write"), win.reset_steps(mode="write"), fail())[-1]) == (None, 0)
    # without a plan a new step's bar starts again: the last step's 100% is not where this one stopped
    assert w.run(lambda: (go(w, "write", 0, 100), win.set_phase(1, mode="write"), fail())[-1]) == (None, 1)
    # with a plan the bar is the whole run's
    assert w.run(lambda: (go(w, "write", 0, 40), win.set_step(1, 3, "One", 100), win.set_phase(1, mode="write"),
                          fail())[-1]) == (40, 1)
    # past the last step
    n = len(win._phases["write"])
    assert w.run(lambda: (go(w, "write", n, 100), fail())[-1]) == (100, n - 1)


def test_the_line_marked_is_the_one_that_says_why(w):
    # the run said it itself, and a traceback followed
    w.run(lambda: (go(w, "write", 1, 5, "Unexpected error: no\nbank", "Traceback ..."),
                   end(w, "write", "Unexpected error: no\nbank")))
    assert line(w)["text"] == "Unexpected error: no\nbank" and lines(w)[-1]["text"].startswith("Traceback")
    # another error earlier in the run is not why
    w.run(lambda: (go(w, "write", 1, 5, "3 pictures could not be read"), end(w, "write", "The disk is full.")))
    assert line(w)["text"] == "The disk is full." and lines(w)[-1] == line(w)
    # nor is the same failure of the run before
    before = failed(w)["line"]
    w.run(lambda: (go(w, "write", 1, 5), end(w, "write", "The disk is full.")))
    assert failed(w)["line"] > before


def test_whatever_takes_the_footer_takes_the_red_with_it(w):
    def fail():
        go(w, "write", 1, 10)
        end(w, "write", "It broke.")
    w.run(lambda: (fail(), w.window.set_task(True, "Comparing")))
    assert failed(w) is None
    w.run(lambda: (w.window.set_task(False), fail(), w.window.set_multiboot_phase(0)))
    assert failed(w) is None
    w.run(lambda: w.window.set_multiboot_phase(None))


@pytest.mark.parametrize("at,pct", [(2.5, 62), (None, None)])
def test_a_multiboot_build(w, at, pct):
    panel = mt.MultibootPanel.__new__(mt.MultibootPanel)
    panel._phase_fn, panel._fail_fn = w.window.set_multiboot_phase, w.window.multiboot_failed

    def run():
        w.window.set_multiboot_phase(at, total=4)
        panel._phase_done(1, "the menu step")
    w.run(run)
    f = failed(w)
    assert f["phases"] == list(w.window._phases["multiboot"]) and (f["index"], f["pct"]) == (int(at or 0), pct)
    assert line(w)["text"] == footer(w)["status"] == "the menu step failed"
    w.run(lambda: panel._phase_done(0, None))
    assert failed(w) is None


def test_the_page_shows_it():
    with open(os.path.join(STATIC, "js", "shell.js"), encoding="utf-8") as fh:
        js = fh.read()
    with open(os.path.join(STATIC, "css", "app.css"), encoding="utf-8") as fh:
        css = fh.read()
    shake = js[js.index("function shake("):js.index("function StatusBar()")]
    # reduced motion: nothing moves, and the dialog does not wait for a shake that never comes
    assert shake.index("if (still()) return;") < shake.index('root.add("shaking")') < shake.index(".animate(")
    for rule in (".phase.bad", ".pbar.bad i", ".lprog .pct.bad", ".logdrawer .line.failed"):
        assert rule + " {" in css
