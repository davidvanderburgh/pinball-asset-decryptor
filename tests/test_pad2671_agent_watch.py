"""PAD-2671: watch your agent work.  What an agent's call changed is found, tied to its line in the chat, shown on its tab,
and never at the cost of what the user is doing.  The finding is tested bare; the rest in the app, and in a browser with a
stand-in agent (agent_standin.py) that goes through PAD's own MCP server."""
import json
import os
import re
import sys
import threading
import time

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))

from pinball_decryptor.core.agent_drivers import call_digest, tool_digest  # noqa: E402
from pinball_decryptor.webui import agent_watch as A  # noqa: E402
from tests.webui_harness import web_app  # noqa: E402

JS = os.path.join(REPO, "pinball_decryptor", "webui", "static", "js")


class Held:
    """What Look reads of the store."""

    def __init__(self, **ns):
        self._lock, self._ns = threading.RLock(), {k: dict(v) for k, v in ns.items()}


def deed(ns, before, after):
    return A.differs(ns, A.Look(Held(**{ns: before}), ns), A.Look(Held(**{ns: after}), ns))


# ------------------------------------------------------------------ what changed
def _r(rows, **more):
    return dict({"rows": rows}, **more)


CHANGES = [
    ("audio", _r([{"k": "a", "rep": "Choose…"}, {"k": "b", "rep": ""}]), _r([{"k": "a", "rep": "roar.wav"}, {"k": "b", "rep": ""}]),
     ["a"], "Original", "roar.wav"),
    ("video", _r([{"rel": "v", "name": "V", "rep": ""}]), _r([{"rel": "v", "name": "V", "rep": "x.mp4"}]), ["v"], "Original", "x.mp4"),
    ("images", {"nchunks": 1, "rows_0": [{"r": "p", "p": ""}]}, {"nchunks": 1, "rows_0": [{"r": "p", "p": "x.png"}]}, ["p"], "Original", "x.png"),
    ("defaults", {"form": [{"name": "BALLS", "label": "Balls"}], "values": {"BALLS": 3}},
     {"form": [{"name": "BALLS", "label": "Balls"}], "values": {"BALLS": 5}}, ["BALLS"], "3", "5"),
    ("svcmenu", {"settings": [{"key": "coop", "name": "Co-op", "on": False}]}, {"settings": [{"key": "coop", "name": "Co-op", "on": True}]},
     ["coop"], "Off", "On"),
    ("titleopts", {"options": [{"key": "o", "name": "O", "on": True}]}, {"options": [{"key": "o", "name": "O", "on": False}]}, ["o"], "On", "Off"),
]


@pytest.mark.parametrize("ns,before,after,keys,was,now", CHANGES, ids=[c[0] for c in CHANGES])
def test_a_changed_value_names_its_row_and_both_values(ns, before, after, keys, was, now):
    d = deed(ns, before, after)
    assert (d["ns"], d["kind"], d["keys"], d["n"], d["was"], d["now"]) == (ns, "change", keys, 1, was, now)


def test_what_only_moves_the_view_is_no_change():
    rows = [{"k": k, "rep": ""} for k in "abc"]
    for after in (_r(rows[::-1]), _r(rows[:1]), _r(rows, filter="x", sel="b")):      # sorted, filtered, selected
        assert deed("audio", _r(rows), after) is None
    assert deed("audio", _r([]), _r(rows)) is None                                   # scanned


def test_a_run_in_one_call_is_counted_and_only_so_many_are_named():
    d = deed("audio", _r([{"k": i, "rep": ""} for i in range(900)]), _r([{"k": i, "rep": "x.wav"} for i in range(900)]))
    assert d["n"] == 900 and len(d["keys"]) == A.MOST_KEYS and not d["now"]


def test_a_switch_kept_by_modes_is_shown_where_it_is():
    d = deed("modes", {"comp_on": False}, {"comp_on": True})
    assert (d["ns"], d["sub"], d["keys"], d["now"]) == ("playopts", "", ["comp_on"], "On")


def test_a_field_of_the_open_mode_but_not_another_mode_opened():
    one = {"sel": {"slug": "m", "kind": "form"}, "form": {"seconds": "30"}, "awards": {"Ramp": "1"}}
    d = deed("modes", one, dict(one, form={"seconds": "45"}))
    assert d["keys"] == ["f:seconds"] and d["sel"] == {"slug": "m", "kind": "form"}
    assert deed("modes", one, dict(one, awards={"Ramp": "5"}))["keys"] == ["award:Ramp"]
    assert deed("modes", one, {"sel": {"slug": "n", "kind": "form"}, "form": {"seconds": "45"}, "awards": {"Ramp": "9"}}) is None


@pytest.mark.parametrize("maker", A.MAKERS)
def test_every_makers_modes(maker):
    from pinball_decryptor.webui.tabs.modes import ModesTab
    assert hasattr(ModesTab, maker + "_open")
    prog = {"name": "P", "scripts": [{"hat": {"kind": "mode_start"}, "do": []}]}
    more = {"name": "P", "scripts": [{"hat": {"kind": "mode_start"}, "do": [{"op": "score"}]}]}
    st = {"on": True, "open": "p.c", "modes": [{"file": "p.c", "name": "P"}], "form": {"seconds": 30}, "blocks": {"program": prog}}
    d = deed("modes", {maker: st}, {maker: dict(st, blocks={"program": more})})
    assert d["blocks"] and d["keys"] == [["scripts", 0, "do"]] or d["keys"] == [["scripts", 0, "do", 0]]
    assert d["sel"] == {"maker": maker, "file": "p.c"}
    assert deed("modes", {maker: st}, {maker: dict(st, form={"seconds": 20})})["keys"] == ["k:seconds"]


def test_every_tab_that_is_watched_can_be_found_on_its_page():
    with open(os.path.join(JS, "core", "agentmark.js"), encoding="utf-8") as f:
        src = f.read()
    named = set(re.findall(r"^  (\w+): \(k\) =>", src, re.M))
    for ns, specs in A.TABS.items():
        if ns in named or not any(isinstance(s, A.Rows) for s in specs):
            continue
        with open(os.path.join(JS, "tabs", ns + ".js"), encoding="utf-8") as f:
            page = f.read()
        assert "data-ak=" in page or 'agent="%s"' % ns in page, ns


# ------------------------------------------------------------------ whose change it was
class Calls:
    """A Watch over one audio tab; *do(state)* is what the call does."""

    def __init__(self):
        self.store = Held(audio=_r([{"k": "a", "rep": ""}, {"k": "b", "rep": ""}]))
        self.told, self.later = [], []
        self.w = A.Watch(self.store, self.told.append, lambda: {"audio"}, lambda s, fn: self.later.append(fn))

    def put(self, **reps):
        rows = self.store._ns["audio"]["rows"]
        self.store._ns["audio"] = _r([dict(r, rep=reps.get(r["k"], r["rep"])) for r in rows])

    def call(self, name, *args, do=None, ok=True):
        def dispatch(_payload):
            if do:
                do()
            return {"ok": ok}
        return self.w.run({"m": name, "a": list(args), "by": "agent", "panel": True}, dispatch)


def test_a_call_that_failed_changed_nothing():
    c = Calls()
    assert c.call("audio.choose", "a", ok=False) == {"ok": False} and not c.told


def test_a_change_made_after_the_call_has_returned_is_still_its():
    c = Calls()
    c.call("audio.choose", "a")
    assert not c.told and c.w.waiting
    c.put(a="late.wav")
    c.later.pop()()
    assert [d["keys"] for d in c.told] == [["a"]] and not c.w.waiting


def test_what_the_user_does_meanwhile_is_not_the_agents():
    c = Calls()
    c.call("audio.choose", "a")
    c.w.page_call("audio.choose", ["b"])
    c.put(b="mine.wav")
    while c.later:
        c.later.pop()()
    assert [d["kind"] for d in c.told] == ["read"]


def test_two_calls_in_a_row_each_get_their_own():
    c = Calls()
    c.call("audio.choose", "a", do=lambda: c.put(a="1.wav"))
    c.call("audio.choose", "b", do=lambda: c.put(b="1.wav"))
    assert [d["keys"] for d in c.told] == [["a"], ["b"]]


def test_a_fault_in_the_watching_costs_the_agent_nothing(monkeypatch):
    c = Calls()
    monkeypatch.setattr(A, "Look", lambda *a: 1 / 0)
    done = []
    assert c.call("audio.choose", "a", do=lambda: done.append(1)) == {"ok": True}
    assert done == [1]


# ------------------------------------------------------------------ the panel
@pytest.fixture
def app(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        w.panel = w.window.service("agentpanel")
        w.heard = []
        real = w.ctx.bus.publish
        w.ctx.bus.publish = lambda t, **d: (w.heard.append(d["deed"]) if t == "agent_deed" else None, real(t, **d))[1]
        w.as_agent = lambda m, *a: w.ctx.registry.dispatch({"m": m, "a": list(a), "by": "agent", "panel": True})
        yield w


def _deed(digest, **more):
    return dict(A._deed("audio", ["a"]), digest=digest, panel=True, **more)


def test_the_line_and_the_change_find_each_other_in_either_order(app):
    p, dig = app.panel, call_digest("audio.choose", ["a"], {})
    line = lambda rid: {"id": rid, "k": "tool", "tool": "pad_call", "pad": True, "state": "ok", "arg": "audio.choose", "call": dig}    # noqa: E731
    app.run(lambda: (p._items.append(line("t1")), p._items.append(line("t2"))))
    app.run(p._deed, _deed(dig))                                 # two equal calls: the first line is the first change's
    app.run(p._deed, _deed(dig))
    assert [bool(r.get("deed")) for r in p._items[-2:]] == [True, True]
    assert [d["row"] for d in app.heard] == ["t1", "t2"]
    app.run(p._deed, _deed(dig))                                 # and one that is here before its line
    late = line("t3")
    app.run(lambda: (p._items.append(late), p._claim(late)))
    assert p._row("t3")["deed"]["keys"] == ["a"] and app.heard[-1]["row"] == "t3"


def test_a_line_still_leads_back_after_the_app_was_restarted(app, tmp_path):
    p = app.panel
    row = {"id": "t9", "k": "tool", "tool": "pad_call", "pad": True, "state": "ok", "arg": "audio.choose", "call": "x"}
    app.run(lambda: (p.set(agent="claude_code"), p._items.append(row), p._deed(_deed("x")), p._save()))
    app.run(lambda: (p._items.clear(), p._load()))
    assert p._row("t9")["deed"]["keys"] == ["a"]


def test_the_two_sides_make_the_same_mark_of_a_call():
    args = {"method": "audio.choose", "args": ["a", 1], "kwargs": {"x": None}}
    assert tool_digest("pad_call", args) == call_digest("audio.choose", ["a", 1], {"x": None})


def test_the_agent_does_not_take_the_tab_from_a_busy_user(app):
    app.call("ui.select_tab", "audio")
    app.as_agent("agentpanel.busy", True)                        # not the agent's to say
    app.call("agentpanel.busy", True)
    said = app.as_agent("ui.select_tab", "text")
    assert not said["ok"] and "working in another tab" in said["error"] and app.state("shell")["tab"] == "audio"
    app.call("agentpanel.busy", False)
    assert app.as_agent("ui.select_tab", "text")["ok"]
    app.drain()
    assert app.state("shell")["tab"] == "text"


def test_blocks_an_agent_saved_are_told_to_the_open_editor(app):
    n = app.state("agentpanel")["outside"]["n"]
    d = dict(A._deed("modes", [["scripts", 0]], sel={"slug": "ramps", "kind": "code"}, blocks=True), digest="", panel=False)
    app.run(app.panel._deed, d)
    now = app.state("agentpanel")["outside"]
    assert now["open"] == "ramps" and now["n"] > n


# ------------------------------------------------------------------ in the window
WATCH = """() => { window.__seen = []; let was = ""; setInterval(() => {
  const tab = (document.querySelector('.rail .item.on, .rail .item.has-child') || {dataset: {}}).dataset.ns;
  const on = [...document.querySelectorAll('[data-undone]')].map((e) => e.dataset.ak || e.dataset.bkPath || e.className);
  const news = [...document.querySelectorAll('.rail .am-lit')].map((e) => e.dataset.ns + (e.querySelector('.am-n') || {textContent: ''}).textContent);
  const x = JSON.stringify([tab, on, news]);
  if (x !== was) { was = x; window.__seen.push([Date.now() / 1000, tab, on, news]); } }, 16); }"""
A1 = "audio/idx0001 - "


@pytest.fixture(scope="module")
def win(tmp_path_factory):
    sync = pytest.importorskip("playwright.sync_api")
    import shot_pad2546 as F
    import shot_pad2632 as S
    import webui_shot
    from pinball_decryptor.plugins.stern import block_modes as BM
    scratch = str(tmp_path_factory.mktemp("PAD-2671"))
    project = F.make_project(os.path.join(scratch, "Godzilla"), 60, 1, 2, 40)
    name = "godzilla_pro-1_17_0_spike2.raw"
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": os.path.join(scratch, name), "input_name": name, "manufacturer": "stern"}, f)
    slug, _ = BM.new_blocks_mode(project, "RAMP FRENZY", example="ramps")
    plan = os.path.join(scratch, "steps.json")
    agent = os.path.join(REPO, "tests", "agent_standin.py")
    proc, url = S.serve(REPO, scratch, project, agent_access=True, agent_panel=True, agent_panel_open=True, agent_panel_agent="other",
                        agent_panel_command='"%s" "%s" "%s"' % (sys.executable, agent, plan))
    pw, b = sync.sync_playwright().start(), None
    for how in ({}, {"channel": "msedge"}, {"channel": "chrome"}):
        try:
            b = pw.chromium.launch(headless=True, **how)
            break
        except Exception:                               # noqa: BLE001 - the next one
            continue
    if b is None:
        pw.stop()
        proc.terminate()
        pytest.skip("no browser for playwright")
    page = b.new_page(viewport={"width": 1600, "height": 900})
    page.goto(url)
    page.wait_for_function("window.__padReady === true", timeout=60000)

    class Win:
        pass
    w = Win()
    w.page, w.slug, w.project = page, slug, project
    w.api = lambda m, *a: webui_shot.api(url, m, *a)
    w.st = lambda ns, *k: w.api("agent.state", ns, list(k) or None)
    w.tab = lambda: page.evaluate("import('/static/js/core/store.js').then((m) => m.state.shell.tab)")
    w.seen = lambda since=0: [x for x in page.evaluate("window.__seen") if x[0] >= since]

    def ask(*steps):
        """What the agent does; returns when, once it is under way."""
        with open(plan, "w", encoding="utf-8") as f:
            json.dump({"go": list(steps)}, f)
        t = time.time()
        page.evaluate("import('/static/js/core/rpc.js').then((m) => m.call('agentpanel.send', 'go'))")
        return t

    def until(ok, what, ms=15000):
        end = time.time() + ms / 1000
        while time.time() < end:
            got = ok()
            if got:
                return got
            page.wait_for_timeout(40)
        raise AssertionError("never: %s; seen %s" % (what, page.evaluate("window.__seen")[-6:]))

    def idle(quiet=True):
        until(lambda: w.st("agentpanel", "status")["status"] == "idle", "the agent is done")
        if quiet:                                       # the hands were off long enough
            page.evaluate("document.activeElement && document.activeElement.blur()")
            page.wait_for_timeout(4300)
    w.ask, w.until, w.idle = ask, until, idle
    w.api("ui.pick_manufacturer", "stern")
    w.api("ui.select_tab", "modes")
    until(lambda: w.st("modes", "rows")["rows"], "the modes")
    w.api("modes.select", slug, "code")
    w.api("ui.select_tab", "audio")
    w.rows = until(lambda: w.st("audio", "rows")["rows"], "the sounds")
    w.wav = os.path.join(scratch, "new roar.wav")
    with open(os.path.join(project, *w.rows[0]["k"].split("/")), "rb") as f, open(w.wav, "wb") as g:
        g.write(f.read())
    page.evaluate(WATCH)
    w.agent = lambda m, *a: {"tool": "pad_call", "args": {"method": m, "args": list(a)}}
    w.file = {"tool": "pad_use_files", "args": {"paths": [w.wav]}, "quiet": True}
    yield w
    b.close()
    pw.stop()
    proc.terminate()


def _marked(w, since, key):
    return next((x for x in w.seen(since) if key in x[2]), None)


def test_each_change_is_shown_on_its_tab_and_its_line_leads_back(win):
    w, k = win, win.rows[-1]["k"]                       # the last of the list: it has to be scrolled to
    blocks = os.path.join(w.project, "modes", w.slug, "blocks.json")
    w.api("ui.select_tab", "write")
    t = w.ask(w.file, w.agent("audio.choose", k), {"wait": 2.5},
              {"add_block": w.slug, "file": blocks, "block": {"op": "score", "points": {"k": "num", "v": 1000000}}})
    w.until(lambda: _marked(w, t, k), "the sound is marked")
    assert w.tab() == "audio"
    row = w.until(lambda: next((x for x in w.seen(t) if any(str(p).startswith("scripts/") for p in x[2])), None), "the block is marked")
    assert row[1] == "modes"
    w.idle(quiet=False)
    has = lambda: w.page.evaluate("[...document.querySelectorAll('.bk input')].some((i) => i.value === '1000000')")    # noqa: E731
    w.until(has, "the block is in the editor")
    lines = w.page.locator(".ap-tool.ap-go")
    assert lines.count() == 2 and "new roar.wav" in lines.nth(0).inner_text()
    t = time.time()
    lines.nth(0).click()
    w.until(lambda: _marked(w, t, k), "its line leads back")
    assert w.tab() == "audio"
    # also when a filter hides the row
    w.api("ui.set", "audio", "filter", "nothing is called this") if "filter" in w.st("audio") else None
    t = time.time()
    lines.nth(0).click()
    w.until(lambda: _marked(w, t, k), "its line leads back past a filter")
    lines.nth(1).click()
    w.until(has, "the block again")


def test_a_block_added_to_the_open_mode_is_a_step_undo_takes_back(win):
    w = win
    w.idle()
    w.api("ui.select_tab", "modes")
    has = lambda: w.page.evaluate("[...document.querySelectorAll('.bk input')].some((i) => i.value === '777000')")    # noqa: E731
    undo = w.page.locator(".bk-progbar button", has_text="Undo")
    w.until(undo.count, "the editor")
    assert undo.is_disabled() and not has()
    w.ask({"add_block": w.slug, "file": os.path.join(w.project, "modes", w.slug, "blocks.json"),
           "block": {"op": "score", "points": {"k": "num", "v": 777000}}})
    w.until(has, "the open editor takes the block in")
    undo.click()
    w.until(lambda: not has(), "Undo takes the agent's block back")


def test_typing_in_another_tab_is_never_interrupted(win):
    w = win
    w.idle()
    w.api("ui.select_tab", "text")
    box = w.page.locator(".page input").first
    box.click()
    t = w.ask(w.file, w.agent("audio.choose", w.rows[3]["k"]), w.agent("ui.select_tab", "audio"))
    typed = ""
    while time.time() - t < 4 or not any("audio" in x[3] for x in w.seen(t)):
        assert time.time() - t < 20
        w.page.keyboard.type("roar"[len(typed) % 4])
        typed += "roar"[len(typed) % 4]
        w.page.wait_for_timeout(60)
    assert box.input_value() == typed and {x[1] for x in w.seen(t)} <= {"text"}
    assert w.page.evaluate("document.activeElement.tagName") == "INPUT"
    t = time.time()                                     # the lit tab, opened by the user, shows what waited there
    w.page.locator('.rail button[data-ns="audio"]').click()
    w.until(lambda: _marked(w, t, w.rows[3]["k"]), "what waited is shown")
    assert not w.seen()[-1][3]


def test_a_run_is_a_count_on_the_tab(win):
    w = win
    w.idle()
    w.api("ui.select_tab", "write")
    t = w.ask(*[s for r in w.rows[10:22] for s in (w.file, w.agent("audio.choose", r["k"]))])
    w.until(lambda: any("audio+12" in x[3] for x in w.seen(t)), "all twelve counted")
    assert len({str(x[2]) for x in w.seen(t) if x[2]}) <= 3      # and not twelve flashes


def test_with_reduced_motion_the_row_is_lit_and_nothing_moves(win):
    w, k = win, win.rows[5]["k"]
    w.idle()
    w.api("ui.select_tab", "write")
    w.page.emulate_media(reduced_motion="reduce")
    try:
        w.page.evaluate("""() => { window.__moved = 0; const was = Element.prototype.animate;
            Element.prototype.animate = function (...a) { window.__moved++; return was.apply(this, a); }; }""")
        t = w.ask(w.file, w.agent("audio.choose", k))
        w.until(lambda: _marked(w, t, k), "the row is lit")
        assert w.tab() == "audio" and w.page.evaluate("window.__moved") == 0
    finally:
        w.page.emulate_media(reduced_motion="no-preference")
