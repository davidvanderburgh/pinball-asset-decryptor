"""PAD-2556: the Partition Explorer's map: the card to scale, which comes apart into its partitions, and a click that zooms into
one and its folders by size (webui/tabs/partitions.py, static/js/core/cardmap.js, cardmapview.js)."""

import functools
import http.server
import json
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from pinball_decryptor.core.partition_image import Partition
from pinball_decryptor.webui.tabs import partitions as T
from tests._ext4_fake import install_fake_reader, materialize_files, write_fake_card
from tests.test_pad2303_reels import _Quiet, browser  # noqa: F401
from tests.webui_harness import web_app

STATIC = Path(__file__).resolve().parents[1] / "pinball_decryptor" / "webui" / "static"

SPEC = {"game": {"assets": {"big.bin": b"x" * 600, "small.bin": b"y" * 100}, "image.bin": b"z" * 200},
        "etc": {"conf": b"c" * 50, "empty": {}}, "readme": b"r" * 10}


@pytest.fixture(autouse=True)
def _journal(tmp_path, monkeypatch):
    from pinball_decryptor.core import card_edits
    monkeypatch.setattr(card_edits, "CARD_EDITS_FILE", str(tmp_path / "card_edits.json"))


@pytest.fixture
def card(tmp_path, monkeypatch):
    install_fake_reader(monkeypatch, SPEC)
    return write_fake_card(tmp_path / "card.raw")


def wait(w, cond, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        if w.run(cond):
            return
        time.sleep(.02)
    raise AssertionError("never came true")


def the_map(w):
    return w.state("partitions")["map"]


def measured(w):
    svc = w.window.service("partitions")
    wait(w, lambda: svc._map_sizes is not None)
    return svc


# ---- what a folder holds -----------------------------------------------------------------------------------------------

def test_folder_sizes_agree_with_properties(card):
    from pinball_decryptor.plugins.stern.explorer import CardImage
    with CardImage(card) as img:
        part = next(p for p in img.partitions() if p.browsable).index
        got = img.folder_sizes(part)
        assert set(got) == {"/", "/game", "/game/assets", "/etc"}              # one with no file in it isn't there
        for path, d in got.items():
            assert (d["files"], d["size"]) == img.dir_stats(part, path), path
            assert sum(k[3] for k in d["kids"]) == d["size"] and sum(k[4] for k in d["kids"]) == d["files"]
        assert [k[:4] for k in got["/"]["kids"]] == [("game", "/game", True, 900), ("etc", "/etc", True, 50),
                                                     ("readme", "/readme", False, 10)]
        assert img.folder_sizes(part, lambda: True) is None


# ---- which pieces the card has -----------------------------------------------------------------------------------------

def part(index, offset, size, kind="ext", host=-1):
    return Partition(index=index, ptype=0, lba_start=offset // 512, sectors=size // 512, offset=offset, size=size, kind=kind,
                     browsable=kind == "ext", label=kind, device="p%d" % index, host=host)


def pieces(*parts):
    return [(t["value"], t["size"], [k["value"] for k in t["kids"]]) for t in T.map_pieces({"p%d" % p.index: p for p in parts})]


def test_an_extended_partition_is_not_counted_twice():
    assert pieces(part(0, 0, 100), part(3, 100, 300, "extended"), part(4, 110, 90), part(5, 210, 190)) == [
        ("p0", 100, []), ("", 10, []), ("p4", 90, []), ("", 10, []), ("p5", 190, [])]
    assert pieces(part(0, 0, 100), part(3, 100, 300, "extended"))[1] == ("p3", 300, [])   # nothing in it is listed


def test_pieces_lie_as_on_the_disk_with_the_unused_space():
    assert pieces(part(1, 5000, 5000), part(0, 0, 4000)) == [("p0", 4000, []), ("", 1000, []), ("p1", 5000, [])]
    assert pieces(part(0, 0, 5000), part(1, 5010, 5000)) == [("p0", 5000, []), ("p1", 5000, [])]        # a sliver is left out


def test_a_partition_inside_a_file_goes_into_its_host():
    assert pieces(part(0, 0, 1000), part(1, 1000, 9000), part(1000, 0, 4000, host=1)) == [
        ("p0", 1000, []), ("p1", 9000, ["p1000"])]


def test_a_backup_that_only_knows_sizes_keeps_its_order():
    assert pieces(part(0, 0, 100), part(1, 0, 900), part(2, 0, 0)) == [("p0", 100, []), ("p1", 900, [])]
    assert pieces() == []


# ---- the tab -----------------------------------------------------------------------------------------------------------

def test_the_card_opens_whole_and_a_click_goes_in(tmp_path, card):
    with web_app(tmp_path / "a", mfr="stern") as w:
        w.call("partitions.open_image", card)
        m = the_map(w)
        assert m["level"] is None and len(m["parts"]) >= 3 and m["card"] == 1
        shown = w.state("partitions")["part"]
        assert [p["value"] for p in m["parts"] if p["browsable"]] == [shown]
        off = next(p for p in m["parts"] if p["value"] and not p["browsable"])
        assert w.call("partitions.map_open", off["value"]) is False and w.call("partitions.map_open", "nope") is False
        assert w.call("partitions.map_open", shown) is True                    # measured or not: it goes in when it is
        measured(w)
        wait(w, lambda: w.window.service("partitions").get("map")["level"])
        level = the_map(w)["level"]
        assert level["path"] == "/" and level["files"] == 5 and [b["name"] for b in level["blocks"]] == ["game", "etc", "readme"]
        assert [k["name"] for k in level["blocks"][0]["kids"]] == ["assets", "image.bin"] and level["more"] is None

        w.call("partitions.map_zoom", "/game/assets")
        level = the_map(w)["level"]
        assert [c["path"] for c in level["crumbs"]] == ["/", "/game", "/game/assets"] and level["size_text"] == "700 B"
        rows = lambda: [r["id"] for r in w.state("partitions")["rows"]]        # noqa: E731
        assert "/game/assets" not in rows()                                    # the tree waits for the map to land
        assert w.call("partitions.map_landed", "/etc") is False
        assert w.call("partitions.map_landed", "/game/assets") is True and "/game/assets/big.bin" in rows()
        assert w.call("partitions.map_landed", "/game/assets") is False        # once

        w.call("partitions.map_zoom", "/game/image.bin")                       # a file is picked, the map stays
        assert the_map(w)["level"]["path"] == "/game/assets"
        assert w.state("partitions")["sel"] == "/game/image.bin"
        w.call("partitions.map_zoom", "")
        assert the_map(w)["level"] is None


def test_many_small_ones_become_one_block(tmp_path, monkeypatch):
    install_fake_reader(monkeypatch, {"f%03d" % i: b"x" * (200 - i) for i in range(T.MAP_BLOCKS + 7)})
    with web_app(tmp_path / "a", mfr="stern") as w:
        w.call("partitions.open_image", write_fake_card(tmp_path / "card.raw"))
        measured(w)
        w.call("partitions.map_zoom", "/")
        level = the_map(w)["level"]
        assert len(level["blocks"]) == T.MAP_BLOCKS and level["more"]["n"] == 7
        assert level["more"]["size"] == sum(200 - i for i in range(T.MAP_BLOCKS, T.MAP_BLOCKS + 7))


def test_the_filter_keeps_the_sizes_and_a_new_card_drops_them(tmp_path, card):
    with web_app(tmp_path / "a", mfr="stern") as w:
        w.call("partitions.open_image", card)
        svc = measured(w)
        w.call("partitions.map_zoom", "/game")
        sizes = svc._map_sizes
        w.call("partitions.set_show", "Changed")
        assert svc._map_sizes is sizes and the_map(w)["level"]["path"] == "/game"
        seq = svc._map_seq
        w.call("partitions.open_image", card)
        assert the_map(w)["level"] is None and the_map(w)["card"] == 2
        measured(w)
        w.run(lambda: svc._map_measured(seq, svc._part(), {"/": "late"}, ""))  # a worker of the card before
        assert svc._map_sizes["/"] != "late"


def test_a_replace_leaves_the_map_where_it_is(tmp_path, card):
    materialize_files(card, SPEC)
    src = tmp_path / "new.bin"
    src.write_bytes(b"w" * 200)
    with web_app(tmp_path / "a", mfr="stern") as w:
        w.call("partitions.open_image", card)
        svc = measured(w)
        w.call("partitions.map_zoom", "/game")
        w.answers.extend([str(src), "yes"])
        assert w.call("partitions.replace", "/game/image.bin") is True
        wait(w, lambda: not svc._busy and svc._map_sizes is not None)
        m = the_map(w)
        assert m["card"] == 1 and m["level"]["path"] == "/game" and m["sizing"] == ""


def test_folders_that_cannot_be_read_are_said_and_the_card_stays(tmp_path, card, monkeypatch):
    from pinball_decryptor.core.partition_image import PartitionImage

    def fails(self, *a):
        raise OSError("bad block")
    monkeypatch.setattr(PartitionImage, "folder_sizes", fails)
    with web_app(tmp_path / "a", mfr="stern") as w:
        w.call("partitions.open_image", card)
        svc = w.window.service("partitions")
        wait(w, lambda: svc.get("map")["note"])
        m = the_map(w)
        assert "bad block" in m["note"] and m["sizing"] == "" and m["parts"]
        assert w.call("partitions.map_zoom", "/game") is False


# ---- where the pieces go -----------------------------------------------------------------------------------------------

def node(body):
    if not shutil.which("node"):
        pytest.skip("needs node")
    src = "import * as M from %s;\n%s" % (json.dumps((STATIC / "js/core/cardmap.js").as_uri()), body)
    r = subprocess.run(["node", "--input-type=module"], input=src, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_the_strip_is_to_scale_but_for_the_small_ones():
    got = node("""console.log(JSON.stringify([M.strip([1, 3], 404, 4, 10), M.strip([1, 1000, 3000], 1020, 10, 10),
      M.strip([5, 5, 5], 20, 0, 10), M.strip([], 100, 4, 10), M.strip([0, 0], 100, 0, 10)]));""")
    assert got[0] == [100, 300]
    assert got[1][0] == 10 and sum(got[1]) == pytest.approx(1000) and got[1][2] == pytest.approx(3 * got[1][1])
    assert sum(got[2]) == pytest.approx(20) and got[3] == [] and sum(got[4]) == pytest.approx(100)


def test_the_boxes_fill_the_place_and_are_true_to_size():
    sizes = [600, 300, 200, 90, 40, 10, 5, 0]
    got = node("console.log(JSON.stringify(M.treemap(%s, 5, 7, 800, 120)));" % sizes)
    assert len(got) == len(sizes)
    for s, b in zip(sizes, got):
        assert b["w"] * b["h"] == pytest.approx(s * 800 * 120 / sum(sizes), abs=1e-6)
        assert b["x"] >= 5 - 1e-6 and b["y"] >= 7 - 1e-6 and b["x"] + b["w"] <= 805 + 1e-6 and b["y"] + b["h"] <= 127 + 1e-6
    for i, a in enumerate(got):
        for b in got[i + 1:]:
            assert min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"]) < 1e-6 or \
                min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"]) < 1e-6


def test_the_camera_puts_a_level_on_its_block_and_back():
    got = node("""const box = { x: 200, y: 20, w: 100, h: 50 }, p = M.onto(box, 800, 100);
      console.log(JSON.stringify([p, M.over(M.back(p), p), M.over(M.HOME, p)]));""")
    assert got[0] == {"x": 200, "y": 20, "sx": .125, "sy": .5}
    assert got[1] == {"x": 0, "y": 0, "sx": 1, "sy": 1} and got[2] == got[0]


# ---- the map itself, in a browser --------------------------------------------------------------------------------------

class _Server(http.server.ThreadingHTTPServer):
    request_queue_size = 128


@pytest.fixture(scope="module")
def site():
    srv = _Server(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(STATIC)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d" % srv.server_address[1]
    srv.shutdown()
    srv.server_close()


SETUP = """
async () => {
  const css = document.createElement("link"); css.rel = "stylesheet"; css.href = "/css/tabs/partitions.css";
  await new Promise((r) => { css.onload = r; document.head.append(css); });
  window.calls = [];
  window.fetch = async (url, o) => { const b = JSON.parse((o && o.body) || "{}"); calls.push([b.m, ...(b.a || [])]);
    const j = { ok: true, r: true }; return { ok: true, status: 200, json: async () => j, text: async () => JSON.stringify(j) }; };
  const { html, render } = await import("/js/vendor/preact-htm.js");
  const { CardMap } = await import("/js/core/cardmapview.js");
  document.body.innerHTML = '<div id="app" class="pex" style="width:1000px"></div>';
  const P = (value, size, more = {}) => ({ value, size, size_text: size + " B", share: "x%", name: value, kind: "Linux", browsable: true, why: "",
    kids: [], ...more });
  const parts = [P("a", 1, { browsable: false, why: "kind" }), P("b", 200), P("c", 800)];
  const D = (path, size, kids = []) => ({ name: path.split("/").pop(), path, dir: true, size, size_text: size + " B", files: 2, kids });
  const level = (path, blocks) => ({ part: "c", path, crumbs: [{ name: "c", path: "/" }].concat(path === "/" ? [] : [{ name: path.slice(1), path }]),
    size_text: "9 B", files: 4, blocks, more: null });
  const LEVELS = { "": null, "/": level("/", [D("/g", 600, [D("/g/x", 500), D("/g/y", 100)]), D("/h", 200)]), "/g": level("/g", [D("/g/x", 500), D("/g/y", 100)]) };
  window.show = (at, card = 1, w = 1000) => { document.getElementById("app").style.width = w + "px";
    render(html`<${CardMap} map=${{ card, whole: "1 KB", parts, level: LEVELS[at], sizing: "", note: "" }} shown="c" busy=${false} />`,
      document.getElementById("app")); };
  const r = (el) => { if (!el) return null; const s = document.querySelector(".pm-stage").getBoundingClientRect(), b = el.getBoundingClientRect();
    return [b.x - s.x, b.y - s.y, b.width, b.height].map((n) => Math.round(n * 10) / 10); };
  window.look = () => { const layers = [...document.querySelectorAll(".pm-layer")]; const now = layers[layers.length - 1];
    return { now: r(now), old: layers.length > 1 ? r(layers[0]) : null, boxes: Object.fromEntries([...now.querySelectorAll(".pm-box")].map((b) => [b.dataset.key, r(b)])),
      moving: !!document.querySelector(".pm-stage.moving"), runs: document.getAnimations().length, cover: !!document.querySelector(".pm-cover") }; };
  window.film = async (ms) => { const all = [], end = performance.now() + ms;
    while (performance.now() < end) { await new Promise(requestAnimationFrame); all.push(look()); } return all; };
}
"""


@pytest.fixture
def opened(browser, site):  # noqa: F811
    made = []

    def go(motion="no-preference"):
        page = browser.new_page(viewport={"width": 1200, "height": 700}, reduced_motion=motion)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(site + "/blank?motion=1")
        page.evaluate(SETUP)
        made.append((page, errors))
        return page
    yield go
    for page, errors in made:
        page.close()
        assert not errors, errors


def film(page, what, ms=1500):
    return page.evaluate("async () => { %s; return film(%d); }" % (what, ms))


def near(a, b, by=1.5):
    return all(abs(x - y) <= by for x, y in zip(a, b))


def test_a_card_comes_apart_once(opened):
    page = opened()
    frames = film(page, 'show("")')
    end = frames[-1]
    assert not end["moving"] and not end["cover"] and not end["runs"]
    a, b, c = (end["boxes"][k] for k in "abc")
    assert a[0] == 0 and a[2] == 10 and near([c[2] / b[2]], [4], .05) and near([c[0] + c[2]], [end["now"][2]])
    first = next(f for f in frames if f["cover"])["boxes"]
    assert first["a"][0] > 100 and first["c"][0] + first["c"][2] < end["now"][2] - 100          # closed, in the middle
    assert near([first["b"][0]], [first["a"][0] + first["a"][2]])                              # and no gaps in it
    assert len({f["boxes"]["c"][0] for f in frames}) > 5
    again = page.evaluate("""async () => { const { html, render } = await import("/js/vendor/preact-htm.js"); render(null, document.getElementById("app"));
      show(""); return film(300); }""")
    assert not any(f["moving"] for f in again)                                                 # back on the tab: it is open already
    assert any(f["cover"] for f in film(page, 'show("", 2)', 300))                             # another card comes apart too


def test_the_zoom_goes_in_through_the_block_and_out_again(opened):
    page = opened()
    rest = film(page, 'show("")')[-1]
    block = rest["boxes"]["c"]
    frames = film(page, 'show("/")', 1200)
    start, end = next(f for f in frames if f["old"]), frames[-1]
    assert start["now"][0] > 0 and near([start["now"][0] / block[0]], [1], .5)                  # the new level lies on its block
    for f in frames:
        if f["old"]:                                                                           # and stays on it all the way
            sx = f["old"][2] / rest["now"][2]
            assert near([f["now"][0]], [f["old"][0] + block[0] * sx], 3), f
    assert end["old"] is None and near(end["now"], rest["now"]) and not end["runs"]
    assert ["partitions.map_landed", "/"] not in page.evaluate("calls")
    out = film(page, 'show("")', 1200)
    last = [f for f in out if f["old"]][-1]
    assert last["old"][2] < rest["now"][2] and near(out[-1]["boxes"]["c"], block) and not out[-1]["runs"]


def test_a_zoom_that_is_interrupted_goes_on_from_where_it_is(opened):
    page = opened()
    film(page, 'show("")')
    film(page, 'show("/")', 1200)
    whole = page.evaluate("look()")["now"]
    half = film(page, 'show("/g")', 90)[-1]
    frames = film(page, 'show("/")', 1200)
    turn = next(f for f in frames if f["old"])
    assert half["now"][2] < whole[2] - 5
    assert turn["old"][2] < whole[2] + 5                                                       # not from its end, with a jump
    assert near(frames[-1]["now"], whole) and frames[-1]["old"] is None and not frames[-1]["runs"]
    assert ["partitions.map_landed", "/g"] not in page.evaluate("calls")                       # it never got there
    film(page, 'show("/g")', 1200)
    assert page.evaluate("calls").count(["partitions.map_landed", "/g"]) == 1


def test_a_window_that_is_resized_on_the_way_lands_at_once(opened):
    page = opened()
    film(page, 'show("")')
    film(page, 'show("/")', 100)
    end = film(page, 'show("/", 1, 700)', 300)[-1]
    assert not end["moving"] and end["now"][2] < 700 and not end["runs"]


def test_nothing_moves_under_reduced_motion(opened):
    page = opened("reduce")
    for at in ("", "/", "/g", "/"):
        frames = film(page, "show(%s)" % json.dumps(at), 300)[1:]
        assert not any(f["runs"] or f["moving"] or f["old"] or f["cover"] for f in frames), at
        assert all(f["boxes"] == frames[-1]["boxes"] for f in frames)
    assert ["partitions.map_landed", "/g"] in page.evaluate("calls")


def test_keys_and_clicks_say_where_to_go(opened):
    page = opened("reduce")
    film(page, 'show("")', 100)
    page.locator('[data-key="a"]').click(force=True)                                           # one that can't be opened
    page.locator('[data-key="c"]').click()
    film(page, 'show("/g")', 100)
    page.locator('[data-key="/g/x"]').click()
    page.keyboard.press("Escape")
    page.locator(".pm-crumb").first.click()
    asked = [c for c in page.evaluate("calls") if c[0] in ("partitions.map_open", "partitions.map_zoom")]
    assert asked == [["partitions.map_open", "c"], ["partitions.map_zoom", "/g/x"], ["partitions.map_zoom", "/"], ["partitions.map_zoom", ""]]
