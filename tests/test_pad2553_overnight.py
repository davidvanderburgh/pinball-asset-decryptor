"""PAD-2553: a machine's newer game code is downloaded and built at night, waits on My machines, and is never sent."""

import json
import os
import time

import pytest

from pinball_decryptor import overnight as run_module
from pinball_decryptor.core import code_watch, machines
from pinball_decryptor.core import overnight as rules
from pinball_decryptor.core.game_update import UpdateRefused
from pinball_decryptor.webui import compat, shellx_get, shellx_machines


def at(hour, day=10, minute=0):
    return time.mktime((2026, 11, day, hour, minute, 0, 0, 0, -1))


def row(**kw):
    r = {"id": "m1", "name": "Godzilla", "mfr": "stern", "newer": "1.17", "can_get": True, "transfer": True,
         "project": "p", "card": "c"}
    r.update(kw)
    return r


# ---- the rules ----------------------------------------------------------------------------------------------
def test_the_night():
    assert [h for h in range(24) if rules.in_window(at(h))] == [1, 2, 3, 4, 5]
    late = {rules.FROM_KEY: 22, rules.TO_KEY: 4}
    assert [h for h in range(24) if rules.in_window(at(h), late)] == [0, 1, 2, 3, 22, 23]
    # one night has one name, and by day it is the one to come
    assert rules.night_of(at(2)) == rules.night_of(at(14, day=9)) == "2026-11-10"
    assert rules.night_of(at(23), late) == rules.night_of(at(3, day=11), late) == rules.night_of(at(12), late)
    assert rules.hours({rules.FROM_KEY: 99, rules.TO_KEY: "x"}) == (1, 6) == rules.hours({rules.FROM_KEY: 6})
    assert rules.morning_after(at(3)) == at(8) and rules.morning_after(at(9)) == at(8, day=11)
    assert rules.idle(at(2), at(1)) and not rules.idle(at(2), at(1, minute=45))


@pytest.mark.parametrize("change, fits", [
    ({}, True), ({"multi": True, "project": ""}, True), ({"project": ""}, False), ({"project_missing": True}, False),
    ({"newer": ""}, False), ({"can_get": False}, False), ({"card_missing": True}, False), ({"patches": True}, False),
    ({"update_why": "no"}, False), ({"mfr": "jjp"}, True), ({"spike3": True}, True), ({"spike1": True}, True),
    ({"mfr": "pedretti"}, False), ({"mfr": "pb", "patches": True, "multi": True}, True), ({"transfer": False}, False)])
def test_which_machines(change, fits):
    assert rules.fits(row(**change)) is fits
    assert bool(rules.pick([row(**change)], rules.blank(), "n1")) is fits


def night(state, name, outcome, note="why"):
    if not rules.pick([row()], state, name):
        return None
    rules.begin(state, row(), name, 1)
    return rules.end(state, "m1", outcome, note, 2)


def test_failures_are_tried_three_nights_and_refusals_once():
    state = rules.blank()
    assert [night(state, n, rules.FAILED) for n in ("n1", "n1", "n2", "n3", "n4")] == [True, None, True, True, None]
    assert "again tonight" not in rules.note([row()], state)
    assert rules.pick([row(newer="1.18")], state, "n4")             # the next version starts afresh
    state = rules.blank()
    assert [night(state, n, rules.REFUSED) for n in ("n1", "n2")] == [True, None]
    assert rules.note([row()], state) == "Godzilla 1.17 could not be built: why."


def test_no_file_up_yet_is_looked_at_nightly_and_said_once():
    state = rules.blank()
    assert [night(state, "n%d" % i, rules.WAITING) for i in range(6)] == [True] + [False] * 5
    assert rules.pick([row()], state, "n9") and not rules.pick([row()], state, "n9", likely=True)


def test_cancel_ends_the_night():
    state = rules.blank()
    assert night(state, "n1", rules.CANCELED, "") is False
    assert not rules.pick([row(), row(id="m2")], state, "n1") and len(rules.pick([row(), row(id="m2")], state, "n2")) == 2
    assert rules.note([row()], state) == ""


def test_a_closed_app_is_a_failed_try(tmp_path):
    path, state = str(tmp_path / "o.json"), rules.blank()
    t = rules.begin(state, row(), "n1", 1)
    t["partial"].append("half.raw")
    rules.save(path, state)
    got = rules.load(path)["tried"]["m1"]
    assert (got["state"], got["closed"], got["partial"]) == (rules.FAILED, True, ["half.raw"])
    for bad in ("", "[]", '{"tried": 5, "notice": 3}', '{"tried": {"a": 1}, "notice": {"lines": 2}}'):
        (tmp_path / "o.json").write_text(bad, encoding="utf-8")
        assert rules.load(path) == rules.blank()


def test_a_forgotten_build_is_not_made_again():
    state = rules.blank()
    rules.dismiss(state, "m1", "1.17", "Godzilla")
    assert not rules.pick([row()], state, "n5") and rules.note([row()], state) == ""


def test_the_ready_build_goes_with_the_card():
    s = {}
    m = machines.add(s, "a.raw", {"sidx": "x.sidx"}, "G", "stern", stamp="")
    machines.set_ready(s, m["id"], {"build": "b.raw", "words": "1.17"})
    assert s["machines"][0]["ready"]["build"] == "b.raw"
    machines.rebind(s, m["id"], "b.raw", {"sidx": "x.sidx"})
    assert "ready" not in s["machines"][0]


# ---- the app ------------------------------------------------------------------------------------------------
def until(pred, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.03)
    return False


class Night:
    """The app with a Godzilla on 1.16 whose maker has 1.17 out, at two at night."""

    def __init__(self, w, tmp, monkeypatch):
        self.w, self.tmp, self.o = w, tmp, w.app.overnight
        self.quiet, self.downloads, self.notices, self.step = [], [], [], ("done", "", False)
        self.busy = False
        monkeypatch.setattr(w.app.jobs, "notice", lambda t, m: self.notices.append((t, m)))
        monkeypatch.setattr(run_module.OvernightRunner, "_no_room", staticmethod(lambda r: ""))
        monkeypatch.setattr(run_module, "RESULTS_MS", 50)
        svc = w.window.service("shellx")

        def download(mid, target, kind, folder, then, ended=None):
            self.downloads.append((mid, kind, folder))
            state, words, refused = self.step
            ended(state, words, str(tmp / "new.raw") if state == "done" else "", refused)
        monkeypatch.setattr(svc, "_sg_target", lambda mid: {"mfr": "stern"})
        monkeypatch.setattr(svc, "_sg_start", download)
        monkeypatch.setattr(svc, "_machines_check", lambda force=False: False)
        self.o.now = lambda: self.clock
        self.clock, self.o.last_used = at(2), at(0)
        self.stub(monkeypatch, w.app)

    def stub(self, monkeypatch, app):
        def update(mid, project, card, on_built=None, on_multi=None, raw=None, quiet=None):
            self.shown = app._project_path
            quiet.prepare(self.job)
            quiet.begin_run()
            app.window.set_running(True, mode="write")
            self.quiet.append(quiet)
            return True
        self.job = {"workspace": str(self.tmp / "G (1.17)"), "output": str(self.tmp / "G (1.17).raw")}
        monkeypatch.setattr(app, "_start_machine_update", update)

    def tick(self):
        self.w.run(self.o.tick)

    def end(self, state="ok", detail="", success=True, canceled=False):
        """The window's run ends, then its results come, as the chain does it."""
        os.makedirs(self.job["workspace"], exist_ok=True)
        if state == "ok":
            open(self.job["output"], "wb").close()

        def go():
            self.o.finished(success, detail or "Done", canceled)
            self.quiet[-1].ended([(self.job, state, detail)])
        self.w.run(go)

    def saved(self):
        return json.loads((self.tmp / "cfg" / "settings.json").read_text(encoding="utf-8"))

    def entry(self):
        return self.saved()["machines"][0]

    def row(self):
        return self.w.state("shellx")["machines"]["rows"][0]


@pytest.fixture
def home(tmp_path, monkeypatch):
    from tests.webui_harness import web_app
    old = tmp_path / "old.raw"
    old.write_bytes(b"\0" * 4096)
    (tmp_path / "new.raw").write_bytes(b"\0" * 4096)
    (tmp_path / "G").mkdir()
    (tmp_path / "down").mkdir()
    monkeypatch.setattr(code_watch, "allowed", lambda: True)
    monkeypatch.setattr(shellx_machines.MachinesMixin, "_machines_read_builds", lambda self: False)
    monkeypatch.setattr(shellx_machines.MachinesMixin, "_measure_card", lambda self, p: {
        "sidx": "godzilla_le-1_17_0.sidx", "manufacturer": "stern", "print": "p", "size": 1, "label": "Godzilla LE 1.17"})
    real = shellx_machines.MachinesMixin._machine_row
    monkeypatch.setattr(shellx_machines.MachinesMixin, "_machine_row", lambda self, m, f: dict(
        real(self, m, f), newer="1.17" if "1_16" in m["sidx"] else "", can_get=True, transfer=True, update_why=""))
    entry = {"id": "m1", "name": "Godzilla", "manufacturer": "stern", "added": "", "card": str(old), "size": 1,
             "print": "p", "sidx": "godzilla_le-1_16_0.sidx", "label": "Godzilla LE 1.16", "official": True,
             "address": "", "project": str(tmp_path / "G")}
    with web_app(tmp_path, settings={
            "machines": [entry], "overnight_updates": True, "machine_code_watch": True,
            shellx_get.DIR_KEY: str(tmp_path / "down")}) as w:
        assert until(lambda: w.state("shellx")["machines"]["rows"])
        yield Night(w, tmp_path, monkeypatch)


def test_a_night_builds_the_card_and_leaves_the_machine_alone(home):
    n, asked = home, len(home.w.asked)
    n.w.run(lambda: n.w.window.write_output_var.set("mine"))
    n.tick()
    assert n.downloads == [("m1", "card", str(n.tmp / "down"))] and n.o.active and n.o.awake
    n.quiet[0].report(n.job["workspace"], {"left_out": ["a sound"], "modes": "a mode"})
    n.end()
    assert not n.o.active and len(n.w.asked) == asked and n.w.window.write_output_var.get() == "mine"
    e = n.entry()
    assert e["card"].endswith("old.raw") and e["sidx"] == "godzilla_le-1_16_0.sidx"         # not rebound
    assert e["ready"]["build"] == n.job["output"] and e["ready"]["left"] == ["a sound", "a mode"]
    assert e["ready"]["workspaces"] == [n.job["workspace"]] and e["ready"]["raw"].endswith("new.raw")
    assert until(lambda: n.row()["ready"])
    assert (n.row()["ready"]["words"], n.row()["ready"]["left"]) == ("1.17", 2)
    # not again the same night, nor the next
    n.tick()
    n.clock = at(2, day=11)
    n.tick()
    assert len(n.downloads) == 1


def test_the_notice_waits_for_the_morning_and_comes_once(home):
    n = home
    n.tick()
    n.end()
    n.clock = at(7)
    n.tick()
    assert n.notices == []
    n.clock = at(8, minute=5)
    n.tick()
    n.tick()
    assert n.notices == [("Update ready", "Godzilla 1.17 is built and ready. Nothing has been sent to the machine.")]
    n.w.call("shellx.used")
    assert n.o.state["notice"] is None and n.o.last_used == n.clock


@pytest.mark.parametrize("why", ["day", "used", "running", "off", "dialog"])
def test_when_it_does_not_start(home, monkeypatch, why):
    n = home
    if why == "day":
        n.clock = at(12)
    elif why == "used":
        n.o.last_used = at(1, minute=50)
    elif why == "running":
        monkeypatch.setattr(n.w.window, "_is_running", lambda: True)
    elif why == "dialog":
        monkeypatch.setattr(n.w.window.ctx.dialogs, "_pending", {1: object()})
    else:
        n.w.call("shellx.machines_set_overnight", False)
    n.tick()
    assert not n.downloads and not n.o.active
    # the computer stays awake for tonight's build, and not with the option off
    assert n.o.awake is (why != "off")


def test_a_failure_is_said_and_tried_the_next_night(home):
    n = home
    n.tick()
    n.end("failed", "disk full", success=False)
    assert "ready" not in n.entry() and n.o.state["tried"]["m1"]["tries"] == 1
    assert os.path.isdir(n.job["workspace"])                                    # saves the next night its extract
    assert until(lambda: "disk full" in n.w.state("shellx")["machines"]["overnight_text"])
    n.tick()
    assert len(n.downloads) == 1
    n.clock = at(2, day=11)
    n.o.last_used = at(0)
    n.tick()
    assert len(n.downloads) == 2 and n.notices[0][0] == "Overnight updates"
    n.end()
    assert n.entry()["ready"]["workspaces"] == [n.job["workspace"]] and not n.o.state["tried"]


def test_a_run_that_ends_without_results_is_over_too(home):
    n = home
    n.tick()
    n.w.run(lambda: n.o.finished(False, "it broke", False))
    assert until(lambda: not n.o.active)
    assert n.o.state["tried"]["m1"]["note"] == "it broke"


def test_nothing_to_carry_leaves_no_new_project(home):
    n = home
    n.tick()
    n.end("skipped", "nothing fits")
    assert until(lambda: not os.path.isdir(n.job["workspace"]))
    n.clock = at(2, day=11)
    n.tick()
    assert len(n.downloads) == 1


def test_a_project_the_user_made_is_not_written_over(home):
    n = home
    os.makedirs(n.job["workspace"])
    (n.tmp / "G (1.17)" / "mine.txt").write_text("x")
    n.tick()
    assert not n.o.active and "already a project" in n.o.state["tried"]["m1"]["note"]
    assert (n.tmp / "G (1.17)" / "mine.txt").is_file()


def test_a_build_the_user_has_keeps_its_file(home):
    n = home
    (n.tmp / "G (1.17).raw").write_bytes(b"mine")
    n.tick()
    assert n.job["output"] == str(n.tmp / "G (1.17) (2).raw")
    n.end("failed", "x", success=False)
    assert (n.tmp / "G (1.17).raw").read_bytes() == b"mine"


def test_cancel_ends_it_for_the_night(home):
    n = home
    n.tick()
    n.end("cancelled", success=False, canceled=True)
    n.tick()
    assert len(n.downloads) == 1 and n.o.state["notice"] is None and not n.o.active


def test_the_user_back_during_the_download_puts_it_off(home, monkeypatch):
    n = home
    svc, start = n.w.window.service("shellx"), []
    monkeypatch.setattr(svc, "_sg_start", lambda *a, ended=None: start.append(ended))
    n.tick()
    n.w.call("shellx.used")
    n.w.run(lambda: start[0]("done", "", str(n.tmp / "new.raw"), False))
    assert not n.o.active and not n.quiet and "m1" not in n.o.state["tried"]
    n.clock = at(3)                                     # left alone again the same night
    n.tick()
    assert len(start) == 2


def test_no_card_up_yet(home):
    n = home
    n.step = ("failed", "Stern has no card image of it yet", True)
    n.tick()
    assert n.o.state["tried"]["m1"]["state"] == rules.WAITING and not n.o.awake


def test_a_question_is_answered_for_nobody(home, monkeypatch):
    n = home

    def asks(*a, quiet=None, **k):
        return compat.messagebox.askyesno("Really?", "Shall I?")
    monkeypatch.setattr(n.w.app, "_start_machine_update", asks)
    asked = len(n.w.asked)
    n.tick()
    assert not n.o.active and len(n.w.asked) == asked and "Shall I?" in n.o.state["tried"]["m1"]["note"]


def test_the_users_project_is_back(home):
    n, w = home, home.w
    before = w.app._project_path
    n.tick()
    assert n.o.driving and w.app._queue_driving()
    n.end()
    assert not n.o.driving and w.app._project_path == before


def ready(n):
    n.tick()
    n.end()
    assert until(lambda: n.row()["ready"])


def test_use_this_build(home, monkeypatch):
    n = home
    ready(n)
    opened = []
    monkeypatch.setattr(shellx_machines.MachinesMixin, "_open_machine_project",
                        lambda self, mid: opened.append(mid) or {"id": mid})
    assert n.w.call("shellx.machines_use_ready", "m1")
    e = n.entry()
    assert opened == ["m1"] and "ready" not in e and e["card"] == n.job["output"]
    win = n.w.window
    assert (win.write_assets_var.get(), win.write_filename_var.get()) == (n.job["workspace"], "G (1.17).raw")
    assert "Send to machine" in n.w.asked[-1]["message"]


def test_left_out_and_forget(home):
    n = home
    n.tick()
    n.quiet[0].report(n.job["workspace"], {"left_out": ["the horn"], "modes": ""})
    n.end()
    assert n.w.call("shellx.machines_ready_left", "m1") and "the horn" in n.w.asked[-1]["message"]
    assert n.w.call("shellx.machines_forget_ready", "m1")
    assert "ready" not in n.entry() and os.path.isfile(n.job["output"])
    n.clock = at(2, day=11)
    n.tick()
    assert len(n.downloads) == 1


def test_a_deleted_build_is_not_offered(home):
    n = home
    ready(n)
    os.remove(n.job["output"])
    n.w.run(lambda: n.w.window.service("shellx")._machines_refresh())
    assert until(lambda: n.row()["ready"] is None)


def test_the_option_brings_the_check_and_asks_for_a_folder(home):
    n, w = home, home.w
    w.call("shellx.machines_set_watch", False)
    assert not n.saved()["overnight_updates"]
    w.run(lambda: w.app._settings.pop(shellx_get.DIR_KEY))
    w.answers.append("")
    assert not w.call("shellx.machines_set_overnight", True) and not n.saved().get("overnight_updates")
    w.answers.append(str(n.tmp / "down"))
    assert w.call("shellx.machines_set_overnight", True)
    s = n.saved()
    assert s["overnight_updates"] and s["machine_code_watch"] and s[shellx_get.DIR_KEY] == str(n.tmp / "down")


def test_the_build_queue_waits_for_it(home):
    n = home
    n.tick()
    assert n.o.driving
    n.w.run(lambda: n.w.app.builds._next())
    assert not n.w.app.builds.driving


# ---- the update itself, with the chain's steps stood in for --------------------------------------------------
def test_the_real_update_asks_nothing(tmp_path, monkeypatch, home):
    from pinball_decryptor.core import game_update
    n, app = home, home.w.app
    monkeypatch.delattr(app, "_start_machine_update")                           # the class's own again
    monkeypatch.setattr(game_update, "check_new_card", lambda card, raw: ("1.16", "Godzilla LE 1.17"))
    monkeypatch.setattr(type(app), "_card_is_multiboot", staticmethod(lambda card: False))
    monkeypatch.setattr(game_update, "carry_report", lambda *a, **k: {
        "clean": False, "left_out": ["one picture"], "modes": ""})
    ran = []

    def chain(self, project, jobs, gate=None, after=None, quiet=None):
        from pinball_decryptor.app import DoneMsg, UiCallMsg
        gate(jobs[0]["workspace"], {})
        os.makedirs(jobs[0]["workspace"], exist_ok=True)
        open(jobs[0]["output"], "wb").close()
        ran.append(jobs[0])
        self._port_active = False
        self.msg_queue.put(DoneMsg(True, "Updated"))
        self.msg_queue.put(UiCallMsg(lambda: after([(jobs[0], "ok", "")])))
    monkeypatch.setattr(type(app), "_run_port_chain", chain)
    asked = len(n.w.asked)
    n.tick()
    assert until(lambda: ran and not n.o.active), n.o.state
    assert len(n.w.asked) == asked and not n.w.window._is_running()
    assert n.entry()["ready"]["left"] == ["one picture"] and n.entry()["ready"]["build"] == ran[0]["output"]


def test_too_old_a_card_is_refused_without_a_box(home, monkeypatch):
    from pinball_decryptor.core import game_update
    n, app = home, home.w.app
    monkeypatch.delattr(app, "_start_machine_update")
    monkeypatch.setattr(type(app), "_card_is_multiboot", staticmethod(lambda card: False))

    def no(card, raw):
        raise UpdateRefused("It is another game")
    monkeypatch.setattr(game_update, "check_new_card", no)
    asked = len(n.w.asked)
    n.tick()
    assert len(n.w.asked) == asked and n.o.state["tried"]["m1"]["state"] == rules.REFUSED


def test_a_multi_boot_is_updated_on_a_copy(home, monkeypatch):
    n = home
    svc = n.w.window.service("shellx")
    rows = [dict(r, multi=True, project="") for r in svc.get("machines")["rows"]]
    monkeypatch.setattr(n.o, "look", lambda: (rows, rules.night_of(n.clock)))
    got = []

    def update(mid, project, card, on_built=None, on_multi=None, raw=None, quiet=None):
        got.append(card)
        on_multi(card)
        return True
    monkeypatch.setattr(n.w.app, "_start_machine_update", update)
    n.tick()
    assert until(lambda: got and not n.o.active)
    assert got == [str(n.tmp / "old (1.17).multi.raw")] and os.path.getsize(got[0]) == 4096
    assert n.entry()["ready"]["multi"] and n.entry()["card"].endswith("old.raw")


def test_multi_boot_tab_answers_no_by_itself():
    from pinball_decryptor.webui.multiboot_core import MultibootPanel
    p = MultibootPanel.__new__(MultibootPanel)
    p.asks_nobody = True
    assert p._confirm_version_mismatch("x") is False
    assert MultibootPanel.asks_nobody is False

