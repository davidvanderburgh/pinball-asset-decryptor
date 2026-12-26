"""PAD-2475: on My machines a found machine slides in, its light comes on once, a finished download settles, a card map fills."""
import json
import re
import types

from pinball_decryptor.core import machine_scan, machines
from pinball_decryptor.webui import shellx_machines as SM
from tests.test_pad2294_motion import STATIC, read
from tests.test_pad2471_shell_motion import ROWS, node, run

JS, APP = STATIC / "js", read(STATIC / "css" / "app.css")


@node
def test_a_found_row_slides_in_after_the_one_above_and_the_rest_keep_gliding():
    old, one, two = run({"L": "listmove.js"}, ROWS + """
const a = row("a", 0), all = box([a]), was = L.places(all);
const b = row("b", 0), c = row("c", 40);
a.offsetTop = 20; all.children = [b, a, c];
L.glide(was, all, { ms: 240, easing: "linear", arrive: true });
console.log(JSON.stringify([a.moves, b.moves, c.moves]));""")
    assert "-20px" in json.dumps(old[0][0]) and old[0][1].get("delay", 0) == 0
    for (move,), delay in ((one, 0), (two, 60)):
        assert move[0][0] == {"opacity": 0, "transform": "translateX(-24px)"}
        assert move[1]["delay"] == delay and move[1]["fill"] == "backwards"      # not seen before its turn


@node
def test_the_first_found_rows_slide_in_too_but_only_where_they_were_found():
    found, plain, still = run({"L": "listmove.js"}, ROWS + """
const go = (o) => { const a = row("a", 0); L.glide(new Map(), box([a]), { ms: 240, easing: "linear", ...o }); return a.moves.length; };
console.log(JSON.stringify([go({ arrive: true }), go({}), go({ arrive: true, ms: 0 })]));""")
    assert (found, plain, still) == (1, 0, 0)                                    # ms 0: reduced motion


@node
def test_the_light_flashes_when_a_machine_comes_on_and_not_again_after_a_check():
    got = run({"P": "lamp.js"}, """
const walk = (...on) => { let was = null; return on.map((o) => (was = P.lampNext(was, o)).lit); };
console.log(JSON.stringify([walk(true, true), walk(undefined, true), walk(false, true, undefined, true), walk(true, undefined, true),
  walk(true, false, true)]));""")
    assert got == [[False, False], [False, True], [False, True, True, True], [False, False, False], [False, False, True]]


def test_only_rows_that_come_after_the_page_loaded_are_found_ones():
    shell = read(JS / "shell.js")
    assert shell.count("arrive=${arrive}") == 2                                  # the machines and the ones on the network
    assert re.search(r"loaded\.current = !!m\.loaded", shell)


def test_the_motion_goes_by_the_apps_own_times():
    card = read(STATIC / "css" / "tabs" / "shellx.css")
    assert re.search(r"\.mach-dot\.lit \{ animation: lamp-on calc\(var\(--dur-slow\)", APP)
    assert re.search(r"md-fill [^;]*var\(--dur", card) and "var(--i)" in card


def _page(monkeypatch, online, moved):
    monkeypatch.setattr(machine_scan, "remember", lambda found: ([], moved))
    monkeypatch.setattr(machines, "entries", lambda settings: [])
    monkeypatch.setattr(SM, "_network_machines", lambda: [])
    monkeypatch.setattr(SM, "find_words", lambda *a: "")
    page = types.SimpleNamespace(_mach_online=dict(online), _mach_settings=lambda: {}, _mach_save=lambda: None,
                                 _machines_refresh=lambda: None)
    SM.MachinesMixin._machines_found(page, [], "")
    return page._mach_online


def test_a_search_keeps_the_lights_it_already_knows(monkeypatch):
    on = {"192.0.2.21": True, "192.0.2.34": False}
    assert _page(monkeypatch, on, {}) == on
    assert _page(monkeypatch, on, {"192.0.2.21": "192.0.2.50"}) == {"192.0.2.34": False}      # it moved: that address is not known


def test_the_page_says_when_its_rows_were_read():
    src = read(STATIC.parent / "shellx_machines.py")
    assert '"rows": [], "loaded": False' in src
    body = src[src.index("def _machines_publish"):]
    assert body.index("self._mach_loaded = True") < body.index("self._machines_set()")       # with the first rows, not after them
