"""PAD-2765: the dock in the status bar, where a job whose window is closed shows how far it is.

The dock's own rules and the page's half.  Each job's part (closing its window, stopping, failing, finishing) is in that
job's tests: look for ``chips()``."""
import json
import pathlib
import re
import shutil
import subprocess

import pytest

pytest.importorskip("aiohttp")

from pinball_decryptor.webui import job_dock  # noqa: E402
from tests.webui_harness import web_app  # noqa: E402

WEBUI = pathlib.Path(job_dock.__file__).parent
JS = WEBUI / "static" / "js"
node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


@pytest.fixture
def app(tmp_path):
    with web_app(tmp_path, mfr="jjp") as w:
        yield w, w.window.dock


def jobs(w):
    return w.state("dock")["jobs"]


def test_a_job_from_start_to_looked_at(app):
    w, dock = app
    assert jobs(w) == []
    w.run(lambda: dock.run("a", "Job A", "music", name="x.wav", pct=0))
    w.run(lambda: dock.run("b", "Job B", "video", pct=12.7, text="Step 2"))
    a, b = jobs(w)
    assert (a["key"], a["state"], a["pct"], a["name"]) == ("a", "work", None, "x.wav")      # 0: not known yet
    assert (b["pct"], b["text"]) == (12, "Step 2")
    w.run(lambda: dock.run("a", "Job A", "music", pct=140))
    assert [j["key"] for j in jobs(w)] == ["a", "b"] and jobs(w)[0]["pct"] == 100           # it keeps its place
    assert jobs(w)[0]["run"] == a["run"]
    assert w.call("dock.seen", "a", a["run"]) is False                                      # still at work: it stays
    w.run(lambda: dock.end("a"))
    w.run(lambda: dock.end("b", failed=True, stopped=True))
    assert w.chips() == {"a": "done", "b": "failed"}
    assert w.call("dock.seen", "a", a["run"]) is True and w.chips() == {"b": "failed"}


def test_another_go_is_a_new_chip(app):
    w, dock = app
    w.run(lambda: dock.run("a", "Job A", "music"))
    w.run(lambda: dock.run("b", "Job B", "music"))
    old = jobs(w)[0]["run"]
    w.run(lambda: dock.end("a"))
    w.run(lambda: dock.run("a", "Job A", "music"))
    w.run(lambda: dock.end("a"))
    assert [j["key"] for j in jobs(w)] == ["b", "a"] and jobs(w)[1]["run"] != old
    assert w.call("dock.seen", "a", old) is False and "a" in w.chips()                      # a late word about the old one


def test_stopped_and_gone_leave_no_chip(app):
    w, dock = app
    w.run(lambda: dock.run("a", "Job A", "music"))
    w.run(lambda: dock.end("a", stopped=True))
    w.run(lambda: dock.end("a"))                                    # was not at work
    w.run(lambda: dock.run("b", "Job B", "music"))
    w.run(lambda: dock.gone("b"))
    w.run(lambda: dock.gone("never"))
    assert jobs(w) == []


def test_a_click_opens_the_window_or_says_why_not(app):
    w, dock = app
    opened = []
    w.run(lambda: dock.run("a", "Job A", "music", reopen=lambda: opened.append(1) or ""))
    assert w.call("dock.open", "a") is True and opened == [1]
    w.run(lambda: dock.run("a", "Job A", "music", reopen=lambda: job_dock.NOT_HERE))
    assert w.call("dock.open", "a") is False and job_dock.NOT_HERE in json.dumps(w.asked[-1])
    assert w.chips() == {"a": "work"}                               # at work: its chip stays
    w.run(lambda: dock.end("a"))
    assert w.call("dock.open", "a") is False and w.chips() == {}    # over, and nothing to open
    assert w.call("dock.open", "a") is False


def test_a_tab_the_maker_lacks_is_not_gone_to(app):
    w, dock = app
    assert w.run(lambda: dock.show("nothing")) is False
    assert w.run(lambda: dock.show("images")) is True and w.state("shell")["tab"] == "images"


def test_every_window_has_its_job():
    """<Modal dock="x"> is half of it: dock_of(self).run("x", ...) is the other."""
    page = "".join(p.read_text(encoding="utf-8") for p in (JS / "tabs").glob("*.js"))
    python = "".join(p.read_text(encoding="utf-8") for p in WEBUI.glob("*.py"))
    keys = set(re.findall(r'\bdock="([\w:]+)"', page)) | set(re.findall(r'\bdock=\$\{[^}`]*?"(\w+)"\s*:\s*null\}', page))
    assert keys == {"mkpic", "mkclip", "mksnd", "split", "cutout", "film", "battle"}
    for key in keys:
        assert re.search(r'(dock_of\(self\)|dock)\.run\("%s"|bot_dock\([^)]*"%s"' % (key, key), python), key
    assert "dock=${`bot:${" in page and '"bot:" + self._bot["slug"]' in python


def test_the_files_import_what_they_use():
    """A name from a neighbouring file with no import is only found when the window is opened."""
    for path in (JS / "tabs").glob("*.js"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"\bHIDE_TIP\b", text):
            assert re.search(r"(import \{[^}]*|export const )\bHIDE_TIP\b", text), path.name


# ---------------------------------------------------------------- the page
def run_js(script):
    stub = "globalThis.document = { documentElement: { style: {} }, addEventListener() {}, querySelectorAll: () => [] };" \
           "globalThis.window = globalThis; globalThis.addEventListener = () => {}; globalThis.location = { search: '' };"
    src = stub + "const D = await import(%s);\n" % json.dumps((JS / "core" / "dock.js").as_uri())
    r = subprocess.run(["node", "--input-type=module"], input=src + script, capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@node
def test_only_a_job_without_its_window_has_a_chip():
    got = run_js("""
const jobs = [{ key: "a", run: 1 }, { key: "b", run: 2 }, { key: "c", run: 3 }];
console.log(JSON.stringify([D.docked(jobs, (k) => k === "b", (r) => r === 3).map((j) => j.key), D.docked(undefined)]));""")
    assert got == [["a"], []]


@node
def test_a_window_lands_on_its_chip():
    got = run_js("""
const box = { left: 200, top: 100, width: 800, height: 600 }, chip = { left: 1186, top: 736, width: 28, height: 28 };
console.log(JSON.stringify([D.onto(box, chip), D.onto(box, chip, 1.25)]));""")
    assert got == ["translate(600.0px, 350.0px) scale(0.0350)", "translate(480.0px, 280.0px) scale(0.0350)"]


def test_the_motion_is_the_apps_own():
    """Its times come from the tokens, which are 0 with reduced motion, and the chips stand in the bar's own row."""
    js = (JS / "core" / "dock.js").read_text(encoding="utf-8")
    assert js.count('dur("--dur-slow")') == 2 and not re.search(r"duration:\s*\d", js)
    css = (WEBUI / "static" / "css" / "app.css").read_text(encoding="utf-8")
    assert re.search(r"\.bar-end \{[^}]*margin-left: auto", css)
    assert "position" not in re.search(r"\.dock \{([^}]*)\}", css)[1]
    shell = (JS / "shell.js").read_text(encoding="utf-8")
    assert re.search(r'class="bar-end"><\$\{DockBar\} />[\s\S]{0,300}ui\.cancel', shell)
