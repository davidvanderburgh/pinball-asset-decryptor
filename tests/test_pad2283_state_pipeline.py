"""PAD-2283: the page stays responsive during big jobs.

The way of a change from Python to the page: the event buffer is capped by bytes, row updates made together go out
together (and a long list with few changed rows as those rows), and the page puts rows in once a frame and redraws only
the components that read a key that changed.  The page half runs js/core/store.js itself in a browser.
"""

import functools
import http.server
import json
import os
import re
import threading

import pytest

from pinball_decryptor.webui.state import EventBus, Store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEBUI = os.path.join(ROOT, "pinball_decryptor", "webui")


def _events(bus, seq=0):
    return [json.loads(t) for _s, t in bus.since(seq)[0]]


def _weight(bus):
    return sum(len(t) for _s, t in bus._events)


# ------------------------------------------------------------ the buffer
def test_events_a_page_has_had_are_dropped_over_the_cap():
    bus = EventBus(keep_bytes=1000, keep_bytes_unsent=100000)
    for i in range(50):
        bus.publish("e", n=i, pad="x" * 100)
        bus.since(i)
    assert bus.held_bytes == _weight(bus) <= 1000
    seqs = [s for s, _t in bus._events]
    assert seqs == list(range(seqs[0], 51))
    assert bus.since(10)[1] is True         # too old: the page reloads
    assert bus.since(48) == ([tuple(e) for e in list(bus._events)[-2:]], False)


def test_events_no_page_has_had_survive_up_to_the_hard_cap():
    bus = EventBus(keep_bytes=1000, keep_bytes_unsent=5000)
    for i in range(20):
        bus.publish("e", n=i, pad="x" * 100)
    assert len(bus._events) == 20 and bus.held_bytes > 1000
    events, gap = bus.since(0)
    assert len(events) == 20 and not gap     # all handed over, then let go
    assert bus.held_bytes == _weight(bus) <= 1000
    for i in range(200):
        bus.publish("e", n=i, pad="x" * 100)
    assert bus.held_bytes == _weight(bus) <= 5000


def test_the_newest_event_stays_whatever_its_size():
    bus = EventBus(keep_bytes=10, keep_bytes_unsent=10)
    bus.publish("e", n=1)
    bus.publish("e", pad="x" * 500)
    events, gap = bus.since(1)
    assert len(events) == 1 and not gap
    assert len(bus._events) == 1


def test_a_refreshed_big_list_no_longer_piles_up():
    """The ticket's own case, a tenth of the size: 100 refreshes of a list."""
    bus = EventBus(keep_bytes=1 << 20)
    store = Store(bus)
    seq = 0
    for n in range(100):
        store.set("audio", rows=[{"rel": "sound/%05d.wav" % i, "n": n, "pad": "x" * 120} for i in range(600)])
        seq = bus.since(seq)[0][-1][0]
    assert bus.held_bytes <= 1 << 20


# ------------------------------------------------------------ the store
@pytest.fixture
def store():
    s = Store(EventBus())
    s.set("t", rows=[{"rel": str(i), "len": ""} for i in range(200)], status="")
    return s


def _apply(state, e):
    """The page's side of it, as plainly as it can be put."""
    space = state.setdefault(e["ns"], {})
    if e["t"] == "state":
        if e.get("replace"):
            space.clear()
        for key, rows in e.get("items", {}).items():
            for i, row in rows:
                space[key][i] = row
        space.update(e["patch"])
    elif e["t"] == "item":
        space[e["key"]][e["index"]] = e["value"]
    elif e["t"] == "items":
        for i, row in e["rows"]:
            space[e["key"]][i] = row


def _mirror(store):
    state = {}
    for e in _events(store._bus):
        _apply(state, e)
    return state


def test_a_batch_is_one_event_and_the_store_changes_at_once(store):
    before = store._bus.last_seq
    with store.batch("t", "rows"):
        for i in range(150):
            assert store.patch_item("t", "rows", i, len="0:0%d" % (i % 10))
            assert store.get("t", "rows")[i]["len"] == "0:0%d" % (i % 10)
        assert store._bus.last_seq == before
    (e,) = _events(store._bus, before)
    assert e["t"] == "items" and len(e["rows"]) == 150
    assert _mirror(store) == store.snapshot()


def test_nothing_changed_sends_nothing(store):
    before = store._bus.last_seq
    with store.batch("t", "rows"):
        assert store.patch_item("t", "rows", 3, len="") is False
        assert store.patch_item("t", "rows", 999, len="x") is False
        assert store.set_item("t", "nosuch", 0, {}) is False
    assert store.patch_items("t", "rows", {1: {"len": ""}}) is False
    assert store._bus.last_seq == before


def test_another_change_sends_the_held_rows_first(store):
    before = store._bus.last_seq
    with store.batch("t", "rows"):
        store.patch_item("t", "rows", 1, len="a")
        store.set("t", status="half")
        store.set("other", x=1)
        store.patch_item("t", "rows", 1, len="b")
        store.patch_item("t", "rows", 2, len="b")
        store.set("t", rows=[{"rel": "only"}])
        store.patch_item("t", "rows", 0, len="c")
    assert [e["t"] for e in _events(store._bus, before)] == ["item", "state", "state", "items", "state", "item"]
    assert _mirror(store) == store.snapshot()
    assert store.get("t", "rows") == [{"rel": "only", "len": "c"}]


def test_a_batch_inside_a_batch_and_one_that_fails(store):
    before = store._bus.last_seq
    with pytest.raises(ValueError):
        with store.batch("t", "rows"):
            with store.batch("t", "rows"):
                store.patch_item("t", "rows", 1, len="a")
            assert store._bus.last_seq == before
            store.patch_item("t", "rows", 2, len="b")
            raise ValueError()
    assert len(_events(store._bus, before)) == 1
    store.patch_item("t", "rows", 3, len="c")            # no batch left open
    assert _mirror(store) == store.snapshot()


def test_a_long_list_with_few_changes_is_sent_as_those_rows(store):
    rows = store.get("t", "rows")
    rows[7]["len"] = rows[190]["len"] = "1:00"
    before = store._bus.last_seq
    changed = store.set("t", rows=rows, status="done")
    assert set(changed) == {"rows", "status"} and len(changed["rows"]) == 200
    (e,) = _events(store._bus, before)
    assert e["patch"] == {"status": "done"}
    assert [i for i, _r in e["items"]["rows"]] == [7, 190]
    assert _mirror(store) == store.snapshot()


@pytest.mark.parametrize("change", [
    lambda rows: rows + [{"rel": "new"}],
    lambda rows: rows[::-1],
    lambda rows: [dict(r, len="x") for r in rows],
    lambda rows: [1] + rows[1:],
])
def test_a_list_changed_otherwise_is_sent_whole(store, change):
    rows = change(store.get("t", "rows"))
    before = store._bus.last_seq
    store.set("t", rows=rows)
    (e,) = _events(store._bus, before)
    assert e["patch"]["rows"] == rows and "items" not in e


def test_changes_from_many_threads_arrive_in_the_order_they_were_made(store):
    def work(n):
        for k in range(40):
            if k % 5 == 0:
                rows = store.get("t", "rows")
                rows[n]["len"] = "s%d" % k
                store.set("t", rows=rows)
            with store.batch("t", "rows"):
                for i in range(n, 200, 17):
                    store.patch_item("t", "rows", i, len="%d.%d" % (n, k))
    threads = [threading.Thread(target=work, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert _mirror(store) == store.snapshot()


# ------------------------------------------------------------ the page
PAGE = """<!doctype html><body><div id="app"></div><script type="module">
import { html, render } from "/static/js/vendor/preact-htm.js";
import * as store from "/static/js/core/store.js";
window.drawn = {};
const n = (name) => { window.drawn[name] = (window.drawn[name] || 0) + 1; };
const Child = ({ s }) => { n("child"); return html`<i id="child">${s.childkey}</i>`; };
const Rows = () => { const s = store.useNs("t"); n("rows");
  return html`<b id="rows">${(s.rows || []).map((r) => r.len).join(",")}</b>`; };
const Status = () => { const s = store.useNs("t"); n("status"); window.handler = () => s.quiet;
  return html`<u id="status">${s.status}</u>`; };
const Parent = () => { const s = store.useNs("t"); n("parent"); return html`<${Child} s=${s} />`; };
const Spread = () => { const s = store.useNs("t"); n("spread"); const v = { ...s };
  return html`<s id="spread">${Object.keys(v).sort().join(",")}</s>`; };
const Late = () => { const s = store.useNs("t"); n("late"); return html`<em id="late">${"late" in s ? s.late : "none"}</em>`; };
const Other = () => { const s = store.useNs("nowhere"); n("other"); return html`<q id="other">${s.x || "-"}</q>`; };
render(html`<${Rows} /><${Status} /><${Parent} /><${Spread} /><${Late} /><${Other} />`, document.getElementById("app"));
Object.assign(window, { store });
store.connect();
let id = 0;
window.send = (e) => window.__es.onmessage({ data: JSON.stringify(e), lastEventId: String(++id) });
window.settle = () => new Promise((ok) => setTimeout(ok, 180));
window.text = (x) => document.getElementById(x).textContent;
window.count = async (fn) => { await settle(); const a = { ...drawn }; fn(); await settle();
  return Object.fromEntries(Object.keys(drawn).map((k) => [k, drawn[k] - (a[k] || 0)]).filter(([, v]) => v)); };
window.ready_ = true;
</script>"""

INIT = "window.EventSource = class { constructor() { window.__es = this; } addEventListener() {} close() {} };"


class _Files(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/api/state"):
            body = PAGE if path == "/" else json.dumps(
                {"seq": 9, "log": [], "state": {"t": {"status": "fresh", "rows": [{"len": "z"}]}, "nowhere": {"x": "here"}}})
            body = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8" if path == "/" else "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def guess_type(self, path):
        # Windows can have .js registered as text/plain, which a module script refuses
        return "text/javascript" if str(path).endswith(".js") else super().guess_type(path)

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    try:
        pw = sync_api.sync_playwright().start()
    except Exception as e:                              # noqa: BLE001
        pytest.skip("no playwright: %s" % e)
    b = None
    for kw in ({}, {"channel": "msedge"}, {"channel": "chrome"}):
        try:
            b = pw.chromium.launch(**kw)
            break
        except Exception:                               # noqa: BLE001
            continue
    if b is None:
        pw.stop()
        pytest.skip("no browser for playwright")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Files, directory=WEBUI))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield b, "http://127.0.0.1:%d/" % srv.server_port
    b.close()
    pw.stop()
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def page(browser):
    b, url = browser
    ctx = b.new_context()
    p = ctx.new_page()
    p.errors = []
    p.on("pageerror", lambda e: p.errors.append(str(e)))
    p.on("console", lambda m: p.errors.append(m.text) if m.type == "error" and "favicon" not in m.location.get("url", "") else None)
    p.add_init_script(INIT)
    p.goto(url)
    p.wait_for_function("window.ready_")
    p.evaluate("""() => send({t: "state", ns: "t", replace: true, patch: {
        status: "a", quiet: 1, childkey: "c", rows: Array.from({length: 500}, () => ({len: ""}))}})""")
    p.evaluate("settle()")
    yield p
    assert p.errors == []
    ctx.close()


def test_only_who_reads_a_key_redraws(page):
    got = page.evaluate("""() => count(() => send({t: "state", ns: "t", patch: {status: "b"}}))""")
    assert got == {"status": 1, "spread": 1}
    assert page.evaluate("text('status')") == "b"
    # what a child reads off its parent's object redraws the parent, and so the child
    got = page.evaluate("""() => count(() => send({t: "state", ns: "t", patch: {childkey: "d"}}))""")
    assert got == {"parent": 1, "child": 1, "spread": 1}
    assert page.evaluate("text('child')") == "d"


def test_a_handler_reads_the_state_as_it_is_now(page):
    got = page.evaluate("""() => count(() => send({t: "state", ns: "t", patch: {quiet: 2}}))""")
    assert "status" not in got
    assert page.evaluate("handler()") == 2


def test_a_key_or_a_namespace_that_turns_up_later(page):
    assert page.evaluate("[text('late'), text('other')]") == ["none", "-"]
    page.evaluate("""async () => { send({t: "state", ns: "t", patch: {late: "now"}});
        send({t: "state", ns: "nowhere", patch: {x: "y"}}); await settle(); }""")
    assert page.evaluate("[text('late'), text('other')]") == ["now", "y"]
    assert "late" in page.evaluate("text('spread')")


def test_replace_tells_who_read_a_key_that_is_gone(page):
    page.evaluate("""async () => { send({t: "state", ns: "t", replace: true, patch: {rows: []}}); await settle(); }""")
    assert page.evaluate("['status', 'child', 'rows', 'spread'].map(text)") == ["", "", "", "rows"]


def test_five_hundred_rows_are_one_redraw(page):
    got = page.evaluate("""() => count(() => { for (let i = 0; i < 500; i++)
        send({t: "item", ns: "t", key: "rows", index: i, value: {len: "" + i}}); })""")
    assert 1 <= got["rows"] <= 2 and "status" not in got and "parent" not in got
    assert page.evaluate("text('rows')") == ",".join(str(i) for i in range(500))
    got = page.evaluate("""() => count(() => send({t: "items", ns: "t", key: "rows", rows: [[0, {len: "x"}], [499, {len: "y"}], [900, {}]]}))""")
    assert got["rows"] == 1
    assert page.evaluate("[store.state.t.rows.length, text('rows').slice(0, 3), text('rows').slice(-2)]") == [500, "x,1", ",y"]


def test_rows_on_a_slow_computer_leave_time_for_a_click(page):
    """A redraw of 60 ms: rows landing every frame would leave the page no moment for anything else."""
    got = page.evaluate("""async () => {
        let n = 0, sent = 0;
        const off = store.subscribe("t", (keys) => {
          if (!keys.includes("rows")) return;
          n += 1;
          const end = performance.now() + 60;
          while (performance.now() < end) ;
        });
        const end = performance.now() + 1200;
        while (performance.now() < end) {
          send({t: "item", ns: "t", key: "rows", index: 0, value: {len: "" + ++sent}});
          await new Promise((ok) => setTimeout(ok, 5));
        }
        await new Promise((ok) => setTimeout(ok, 600));
        off();
        return [n, store.state.t.rows[0].len === "" + sent]; }""")
    assert 2 <= got[0] <= 8 and got[1]


def test_the_footer_asks_for_the_shell_itself():
    """Read off the Shell's own object, every progress message redrew the whole page."""
    with open(os.path.join(WEBUI, "static", "js", "shell.js"), encoding="utf-8") as f:
        parts = re.split(r"^(?:export )?function ", f.read(), flags=re.M)
    readers = [p for p in parts if "shell.footer" in p]
    assert len(readers) == 2
    for p in readers:
        assert 'useNs("shell")' in p, p[:60]


def test_rows_and_what_follows_them_keep_their_order(page):
    got = page.evaluate("""() => {
        const seen = [];
        store.onEvent("open_dialog", () => seen.push(store.state.t.rows[0].len));
        send({t: "item", ns: "t", key: "rows", index: 0, value: {len: "one"}});
        send({t: "open_dialog"});
        send({t: "item", ns: "t", key: "rows", index: 0, value: {len: "two"}});
        send({t: "state", ns: "t", patch: {status: "s"}, items: {rows: [[1, {len: "three"}]]}});
        seen.push(store.state.t.rows[0].len, store.state.t.rows[1].len, store.state.t.status);
        send({t: "item", ns: "t", key: "rows", index: 0, value: {len: "late"}});
        send({t: "state", ns: "t", patch: {rows: [{len: "whole"}]}});
        seen.push(store.state.t.rows[0].len);
        return seen; }""")
    assert got == ["one", "two", "three", "s", "whole"]
    page.evaluate("settle()")
    assert page.evaluate("text('rows')") == "whole"


def test_a_reload_drops_the_waiting_rows_and_redraws_everyone(page):
    page.evaluate("""async () => { const p = store.loadAll();
        send({t: "item", ns: "t", key: "rows", index: 0, value: {len: "old"}}); await p; await settle(); }""")
    assert page.evaluate("['rows', 'status', 'child', 'other'].map(text)") == ["z", "fresh", "", "here"]
