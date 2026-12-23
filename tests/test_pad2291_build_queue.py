"""PAD-2291: the build queue, the computer kept awake, the taskbar button and the notice at the end.

The queue runs the app's own ``_start_write``; only the pipeline is a stand-in (it writes a small file, or fails).
"""

import json
import os
import threading
import time

import pytest

from pinball_decryptor.core import build_queue, desktop_notice, keep_awake, project_file, staged_changes
from pinball_decryptor.core.registry import get_manufacturer
from pinball_decryptor.webui import compat
from pinball_decryptor.webui.taskbar import Taskbar
from tests.webui_harness import web_app

YES_NO = [{"id": "yes"}, {"id": "no"}]
YES_NO_CANCEL = YES_NO + [{"id": "cancel"}]
OK = [{"id": "ok"}]


def test_no_test_can_reach_the_real_settings():
    from pinball_decryptor import app
    from pinball_decryptor.core import config
    real = os.path.join(config._settings_root(), "settings.json")
    assert config.SETTINGS_FILE != real and app.SETTINGS_FILE != real


# ------------------------------------------------------------------ the answers
def test_answers_that_lose_nothing_are_given():
    a = build_queue.Answers()
    assert a(build_queue.UPDATE_TITLE, "", YES_NO_CANCEL) == "yes"
    assert a("Save the update as a new file?", "", YES_NO_CANCEL) == "no"
    assert a("Build the new file from the original?", "", [{"id": "ok"}, {"id": "cancel"}]) == "ok"
    assert a("Write Complete", "done", OK) == "ok"
    assert a.asked is None and a.said == [("Write Complete", "done")]


def test_a_file_is_only_replaced_when_agreed():
    a = build_queue.Answers()
    assert a("File Exists", "x.raw", YES_NO) == "no"
    assert a.asked == ("File Exists", "x.raw") and a.can_agree
    assert build_queue.Answers(["File Exists"])("File Exists", "x.raw", YES_NO) == "yes"


def test_an_unknown_question_is_refused_and_kept():
    a = build_queue.Answers()
    assert a("Something new?", "text", YES_NO_CANCEL) == "cancel"
    assert a.asked == ("Something new?", "text")
    assert not a.can_agree                      # yes and no may both go on: only the user can tell


def test_the_titles_are_the_apps_own():
    """A reworded question would fall through to "needs you"."""
    from pinball_decryptor import app
    with open(app.__file__, encoding="utf-8") as fh:
        text = fh.read()
    assert app.MISMATCH_TITLE in build_queue.SAFE_ANSWERS
    for title in (*build_queue.SAFE_ANSWERS, build_queue.EXISTS_TITLE, *build_queue.REFUSED_OFFERS, "Write Complete"):
        assert '"%s"' % title in text, title


def test_unattended_only_answers_its_own_thread():
    seen = []
    with compat.unattended(build_queue.Answers()) as a:
        assert compat.messagebox.askyesno("Q?", "m") is False
        t = threading.Thread(target=lambda: seen.append(getattr(compat._policy, "answer", None)))
        t.start()
        t.join()
    assert a.asked == ("Q?", "m") and seen == [None]
    assert compat._policy.answer is None


# ------------------------------------------------------------------ the list
def test_the_list_survives_a_restart_and_a_running_build_waits_again(tmp_path):
    path = str(tmp_path / "q" / "build_queue.json")
    q = build_queue.BuildQueue(path)
    a, b, c = (q.add(folder="/p/%s" % n, name=n) for n in "abc")
    q.end(a, build_queue.DONE)
    q.begin(b)
    assert not q.remove(b["id"])
    again = build_queue.BuildQueue(path)
    assert [(r["name"], r["state"]) for r in again.rows] == [("a", "done"), ("b", "waiting"), ("c", "waiting")]
    assert again.move(c["id"], -1) and not again.move(c["id"], -1)
    assert [r["name"] for r in again.rows] == ["a", "c", "b"]
    again.clear_ended()
    assert [r["name"] for r in build_queue.BuildQueue(path).rows] == ["c", "b"]
    with open(path, "w") as fh:
        fh.write("{broken")
    assert build_queue.BuildQueue(path).rows == []


def test_yes_to_a_question_goes_with_the_row(tmp_path):
    q = build_queue.BuildQueue()
    r = q.add(folder="/p")
    q.end(r, build_queue.NEEDS_YOU, "text", "File Exists")
    q.again(r["id"], agree=True)
    assert r["agreed"] == ["File Exists"] and r["state"] == "waiting" and not r["note"]


# ------------------------------------------------------------------ in the app
class Pipe:
    """A build: writes the output (``fail`` in the project folder: it fails), and remembers the options it saw."""
    ran = []
    hold = None

    def __init__(self, mfr, original, assets, output, log, phase, progress, done, **kw):
        self.__dict__.update(mfr=mfr, original=original, assets=assets, output=output, progress=progress, done=done)

    def run(self):
        if Pipe.hold is not None:
            Pipe.hold.wait(20)
        Pipe.ran.append({"mfr": self.mfr.key, "assets": self.assets, "output": self.output,
                         "original": self.original, "era": getattr(self.mfr, "_era", ""),
                         "size": os.environ.get("PAD_STERN_CARD_SIZE", ""), "awake": keep_awake.held()})
        self.progress(1, 2, "half")
        if os.path.exists(os.path.join(self.assets, "fail")):
            self.done(False, "It broke.\nDetails")
            return
        with open(self.output, "wb") as fh:
            fh.write(b"built from " + os.path.basename(self.assets).encode())
        self.done(True, "Built it")

    def cancel(self):
        if Pipe.hold is not None:
            Pipe.hold.set()


MAKERS = ("spooky", "bof")


@pytest.fixture
def rig(tmp_path, monkeypatch):
    Pipe.ran, Pipe.hold = [], None
    notices = []
    monkeypatch.setattr(desktop_notice, "send", lambda title, text: notices.append((title, text)))
    projects = []
    for i, key in enumerate(("spooky", "bof", "spooky")):
        mfr = get_manufacturer(key)
        ext = mfr.input_spec.extensions[0]
        original = tmp_path / ("card%d%s" % (i, ext))
        original.write_bytes(b"x" * 64)
        folder = tmp_path / ("project%d" % i)
        folder.mkdir()
        project_file.save(project_file.anchor_path(str(folder)), manufacturer_key=key, paths={},
                          extract_options={}, stock_image=str(original), write_filename="out%d%s" % (i, ext))
        projects.append(str(folder))
    for key in MAKERS:
        monkeypatch.setattr(type(get_manufacturer(key)), "make_write_pipeline",
                            lambda self, *a, **k: Pipe(self, *a, **k), raising=False)
        monkeypatch.setattr(type(get_manufacturer(key)), "detect", lambda self, p: None, raising=False)
    settings = {"known_projects": []}
    with web_app(tmp_path, mfr="spooky", settings=settings) as w:
        w.projects, w.notices = projects, notices
        w.run(lambda: w.app._settings.update(
            {__import__("pinball_decryptor.core.project_registry", fromlist=["x"]).SECTION: [
                {"folder": f, "manufacturer": project_file.load_anchor(f)["manufacturer"]} for f in projects]}))
        yield w


def add_all(w, folders=None):
    for f in folders or w.projects:
        assert w.call("write.queue_add", f), w.asked


def until(w, test, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if w.run(test):
            return
        time.sleep(0.02)
    raise AssertionError("still waiting: %r" % [(r["name"], r["state"], r["note"]) for r in w.app.builds.queue.rows])


def finish(w):
    until(w, lambda: not w.app.builds.active)


def states(w):
    return [r["state"] for r in w.app.builds.queue.rows]


def test_three_builds_run_back_to_back_with_a_notice_for_each(rig):
    w = rig
    add_all(w)
    assert w.call("write.queue_start")
    finish(w)
    assert states(w) == ["done"] * 3
    assert [os.path.basename(r["assets"]) for r in Pipe.ran] == ["project0", "project1", "project2"]
    assert [r["mfr"] for r in Pipe.ran] == ["spooky", "bof", "spooky"]
    assert all(r["awake"] for r in Pipe.ran)
    assert not keep_awake.held()
    assert [t for t, _ in w.notices] == ["Built: project0", "Built: project1", "Built: project2",
                                         "Build queue finished"]
    assert w.notices[1][1] == "Build 2 of 3." and w.notices[-1][1] == "3 of 3 built."
    for r in w.app.builds.queue.rows:
        assert os.path.isfile(r["output"])
    assert w.asked == []


def test_a_failure_and_a_question_do_not_stop_the_rest(rig):
    w = rig
    open(os.path.join(w.projects[0], "fail"), "w").close()
    add_all(w)
    # a file turns up after the project was added: replacing it was never agreed to
    out = w.app.builds.queue.rows[1]["output"]
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "wb") as fh:
        fh.write(b"mine")
    w.call("write.queue_start")
    finish(w)
    assert states(w) == ["failed", "needs you", "done"]
    rows = w.app.builds.queue.rows
    assert rows[0]["note"].startswith("It broke.")
    assert rows[1]["question"] == "File Exists"
    with open(out, "rb") as fh:
        assert fh.read() == b"mine"
    assert w.notices[0] == ("Not built: project0", "It broke.")
    assert w.notices[1][0] == "Needs you: project1" and "already exists" in w.notices[1][1]
    assert "project0, project1" in w.notices[-1][1]
    # yes, later
    assert w.call("write.queue_again", rows[1]["id"], True)
    w.call("write.queue_start")
    finish(w)
    assert states(w)[1] == "done"
    with open(out, "rb") as fh:
        assert fh.read() == b"built from project1"
    assert w.asked == []


def test_a_half_finished_extract_is_not_built_and_the_rest_go_on(rig):
    """PAD-2280 refuses a build from an Extract that was stopped; the queue presses Build itself and must too."""
    from pinball_decryptor.core import extract_feed
    w = rig
    open(os.path.join(w.projects[1], extract_feed.MARKER), "w").close()
    add_all(w)
    w.call("write.queue_start")
    finish(w)
    assert states(w) == ["done", "failed", "done"]
    assert "Extract the card again first" in w.app.builds.queue.rows[1]["note"]
    assert [os.path.basename(r["assets"]) for r in Pipe.ran] == ["project0", "project2"]
    assert w.asked == []


def test_the_open_project_and_settings_come_back(rig, monkeypatch):
    # a Mac cannot grow a card, so there a row's card size reads as the original's
    monkeypatch.setattr("pinball_decryptor.webui.tabs.write.card_size_supported", lambda platform=None: True)
    w = rig
    app = w.app
    w.run(lambda: app._apply_project_folder(w.projects[2], project_file.load_anchor(w.projects[2])))
    w.run(lambda: w.window.write_filename_var.set("mine.pkg"))
    w.run(app._save_settings)
    names = ("write_upd_var", "write_assets_var", "write_output_var", "write_filename_var", "write_card_size_var")
    before = w.run(lambda: {n: getattr(w.window, n).get() for n in names})
    kept = json.dumps(w.run(lambda: app._settings.get("manufacturers")), sort_keys=True)
    anchors = [project_file.load_anchor(p) for p in w.projects[:2]]
    add_all(w, w.projects[:2])
    w.run(lambda: app.builds.queue.rows[0]["options"].update(card_size="32G"))
    w.call("write.queue_start")
    finish(w)
    assert states(w) == ["done", "done"]
    assert [r["size"] for r in Pipe.ran][0] == "32G"
    assert app._project_path == w.projects[2] and app._current_mfr.key == "spooky"
    assert w.run(lambda: {n: getattr(w.window, n).get() for n in names}) == before
    assert app._settings.get("card_size", "") != "32G"
    assert json.dumps(w.run(lambda: app._settings.get("manufacturers")), sort_keys=True) == kept
    for p, was in zip(w.projects, anchors):
        now = project_file.load_anchor(p)
        assert now["write_filename"] == was["write_filename"] and now.get("build_dir") == was.get("build_dir")


def test_cancel_stops_the_queue_and_the_rest_wait(rig):
    w = rig
    add_all(w)
    Pipe.hold = threading.Event()
    w.call("write.queue_start")
    until(w, lambda: w.app.builds.owns_run())
    w.run(w.app._cancel)
    finish(w)
    assert states(w) == ["canceled", "waiting", "waiting"]
    assert w.notices == [] and not keep_awake.held() and not w.app.builds.driving


def test_stop_after_this_build(rig):
    w = rig
    add_all(w)
    Pipe.hold = threading.Event()
    w.call("write.queue_start")
    until(w, lambda: w.app.builds.owns_run())
    w.call("write.queue_stop_after", True)
    assert w.state("write")["queue"]["of"] == 1
    Pipe.hold.set()
    finish(w)
    assert states(w) == ["done", "waiting", "waiting"]


def test_a_running_job_goes_first(rig):
    w = rig
    add_all(w, w.projects[:1])
    w.run(lambda: w.window.set_running(True, mode="extract"))
    w.call("write.queue_start")
    assert states(w) == ["waiting"] and w.state("write")["queue"]["held"] and not w.app.builds.driving
    w.run(lambda: w.window.set_running(False, mode="extract"))
    finish(w)
    assert states(w) == ["done"]


def test_closing_in_the_middle_keeps_the_users_project(rig):
    w = rig
    app = w.app
    w.run(lambda: app._apply_project_folder(w.projects[2], project_file.load_anchor(w.projects[2])))
    add_all(w, w.projects[:2])
    Pipe.hold = threading.Event()
    w.call("write.queue_start")
    until(w, lambda: app.builds.owns_run())
    assert app._project_path == w.projects[0]
    w.run(app.builds.close)
    w.run(app._save_session_state)
    from pinball_decryptor import app as app_module
    with open(app_module.SETTINGS_FILE, encoding="utf-8") as fh:
        saved = json.load(fh)
    assert os.path.basename(saved["manufacturers"]["spooky"]["write_assets"]) == "project2"
    again = build_queue.BuildQueue(app.builds.queue.path)
    assert [r["state"] for r in again.rows] == ["waiting", "waiting"]
    w.run(app.jobs.close)
    Pipe.hold.set()
    until(w, lambda: Pipe.ran)
    time.sleep(0.2)                                     # its end is dealt with before the test's folder goes
    w.run(lambda: None)


def test_what_can_not_be_queued(rig):
    w = rig
    add_all(w, w.projects[:1])
    w.answers.extend(["ok"] * 4)
    assert not w.call("write.queue_add", w.projects[0])
    os.remove(project_file.load_anchor(w.projects[1])["stock_image"])
    assert not w.call("write.queue_add", w.projects[1])
    assert "original file is missing" in str(w.asked[-1])
    assert len(w.app.builds.queue.rows) == 1


def test_the_window_lists_projects_and_says_when_notices_are_off(rig, monkeypatch):
    w = rig
    monkeypatch.setattr(desktop_notice, "blocked", lambda platform=None: True)
    add_all(w, w.projects[:1])
    w.call("write.queue_open")
    w.call("write.queue_pick", True)
    q = w.state("write")["queue"]
    assert [(p["name"], p["queued"]) for p in q["projects"]] == [
        ("project0", True), ("project1", False), ("project2", False)]
    assert q["notices_off"] and q["open"] and q["waiting"] == 1


# ------------------------------------------------------------------ any job
def test_a_long_job_nobody_is_watching_gets_a_notice(rig, monkeypatch):
    w = rig
    jobs, shown = w.app.jobs, []
    monkeypatch.setattr(w.app, "_on_done", lambda ok, text: shown.append(len(w.notices)))
    monkeypatch.setattr(jobs, "in_front", lambda: False)

    def end(success, ago, text="First line\nmore"):
        w.window._start_time = time.time() - ago
        w.app._active_mode = "extract"
        w.app._job_done(success, text)
    w.run(end, True, 5)
    assert w.notices == []
    w.run(end, True, 100)
    assert w.notices == [("Extract finished", "First line")] and shown == [0, 1]     # the notice first
    w.run(end, False, 100)
    assert w.notices[-1][0] == "Extract failed"
    w.app._cancel_requested = True
    w.run(end, False, 100)
    w.app._cancel_requested = False
    w.app._chain_flash_after_build = ("d", "o", True)
    w.run(end, True, 100)
    w.app._chain_flash_after_build = None
    monkeypatch.setattr(jobs, "in_front", lambda: True)
    w.run(end, True, 100)
    assert len(w.notices) == 2


def test_the_gear_turns_both_off_and_a_running_job_follows(rig):
    w = rig
    w.run(lambda: w.window.set_running(True, mode="extract"))
    assert keep_awake.held()
    assert w.call("ui.settings_action", "toggle_keep_awake") is not False
    assert w.app._settings["keep_awake"] is False and not keep_awake.held()
    w.call("ui.settings_action", "toggle_keep_awake")
    assert keep_awake.held()
    w.run(lambda: w.window.set_running(False, mode="extract"))
    assert not keep_awake.held()
    w.call("ui.settings_action", "toggle_job_notice")
    w.run(w.app.jobs.notice, "a", "b")
    assert w.notices == []


# ------------------------------------------------------------------ the system's side
def test_keep_awake_counts_its_holders(monkeypatch):
    calls = []
    monkeypatch.setattr(keep_awake._Request, "begin", lambda self, reason: calls.append("on") or True)
    monkeypatch.setattr(keep_awake._Request, "end", lambda self: calls.append("off"))
    a, b = keep_awake.KeepAwake("a"), keep_awake.KeepAwake("b")
    a.acquire(), a.acquire(), b.acquire()
    a.release()
    assert calls == ["on"] and keep_awake.held()
    b.release(), b.release()
    assert calls == ["on", "off"] and not keep_awake.held()


def test_the_other_systems_commands():
    mac = keep_awake.helper_command("darwin", 42, "why")
    assert mac[0].endswith("caffeinate") and "42" in mac
    lin = keep_awake.helper_command("linux", 42, "why")
    assert lin is None or "systemd-inhibit" in lin[0]
    mac = desktop_notice.command("darwin", 'He said "hi"', "a \\ b")
    assert mac[0].endswith("osascript")


def test_a_notice_is_plain_text_to_windows():
    xml = desktop_notice.toast_xml("A & B <1>", 'say "x"')
    import xml.etree.ElementTree as ET
    assert [t.text for t in ET.fromstring(xml).iter("text")] == ["A & B <1>", 'say "x"']


def test_the_taskbar_button_shows_the_whole_queue(rig):
    w = rig
    seen = []
    w.app.jobs.taskbar.progress = seen.append
    add_all(w)
    w.call("write.queue_start")
    finish(w)
    assert [round(p) for p in seen if p] == [17, 33, 50, 67, 83]
    builds = w.app.builds
    builds.batch, builds._far = [1], 0.0
    assert builds._overall(60) == builds._overall(10) == 60   # a build's next step starts over; the button does not


def test_no_window_no_button():
    t = Taskbar(lambda: None, platform="win32")
    t.progress(10), t.failed(), t.clear(), t.flash()
    assert t.in_front() is False


# ------------------------------------------------------------------ sounds of a project nobody looked at
def test_loop_and_length_ticks_count_without_opening_the_audio_tab(tmp_path):
    folder = tmp_path / "p"
    folder.mkdir()
    pick = str(tmp_path / "x.wav")
    staged_changes.save(str(folder), {
        "audio": {"a/one.wav": pick, "a/loop_two.wav": pick, "a/three.wav": pick, "a/none.wav": ""},
        "audio_loop": {"a/one.wav": True, "a/three.wav": False}, "audio_keep": {"a/three.wav": True},
        "audio_cut_rels": ["a/one.wav"]})
    seen = {}
    for key in ("jjp", "bof", "cgc", "stern"):
        (tmp_path / key).mkdir()
        with web_app(tmp_path / key, mfr=key) as w:
            tab = w.window.service("audio")
            caps = tab.mfr.capabilities
            loops, keeps = w.run(tab.audio_loop_basenames, str(folder)), w.run(tab.audio_keep_full_rels, str(folder))
            assert loops == ({"loop_two.wav", "one.wav"} if getattr(caps, "audio_loop_inject", False) else set()), key
            if getattr(caps, "audio_keep_length_override", False):
                assert keeps == ({"a/loop_two.wav", "a/three.wav"} if w.run(tab._audio_grow_active, str(folder))
                                 else {"a/three.wav"}), key
            seen[key] = (bool(loops), bool(keeps))
    assert any(l for l, _ in seen.values()) and any(k for _, k in seen.values()), seen


def test_a_saved_file_name_is_not_changed_by_the_generation_last_opened(tmp_path):
    """A SAM build is a .BIN; with a Spike 2 card opened last, the row said .raw and an existing build went unseen."""
    folder, original = tmp_path / "Metallica", tmp_path / "MTL170.BIN"
    folder.mkdir()
    original.write_bytes(b"\0" * 64)
    project_file.save(project_file.anchor_path(str(folder)), manufacturer_key="stern", paths={}, extract_options={},
                      stock_image=str(original), write_filename="MTL170-modified.BIN")
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        tab = next(t for t in w.app.window.tabs if hasattr(t, "_queue_row"))
        row = w.run(lambda: tab._queue_row(str(folder), False))
        assert os.path.basename(row["output"]) == "MTL170-modified.BIN"
