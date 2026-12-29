"""Apron cards (PAD-2656): the two printed cards beside the flippers, at their real size."""

import io
import json
import os
import re
import time
import zipfile
import zlib

import numpy as np
import pytest
from PIL import Image

from pinball_decryptor.core import (apron_cards as A, checksums, modpack, original_match, project_bundle, registry,
                                    staged_changes)
from pinball_decryptor.webui import shellx_apron
from tests.test_webui_images import _set_folder
from tests.webui_harness import web_app

MM = 72 / 25.4
STERN = A.SIZES["stern"]


def _mfr(key):
    if not registry.all_manufacturers():
        registry.load_plugins()
    return registry.get_manufacturer(key)


def _rules(n=3, stages=0):
    return {"title": "Godzilla Custom Modes", "game": "Godzilla", "rows": [
        {"slug": "m%d" % i, "name": "MODE %d" % i, "start": "Left ramp %d times." % (i + 1),
         "stages": ["Hit the building %d." % k for k in range(stages)]} for i in range(n)]}


def _pages(pdf):
    """Each page's drawing, unpacked."""
    out = []
    for m in re.finditer(rb"<<([^>]*)>>\s*stream\r?\n", pdf):
        body = pdf[m.end():pdf.index(b"endstream", m.end())]
        if b"/Subtype" in m.group(1) or b"/Length1" in m.group(1):
            continue
        try:
            text = zlib.decompress(body) if b"FlateDecode" in m.group(1) else body
        except zlib.error:
            continue
        if b" cm" in text:
            out.append(text.decode("latin-1"))
    return out


def _lines(page):
    n = r"(-?[\d.]+)"
    return [tuple(map(float, g)) for g in re.findall(r"%s %s m\s+%s %s l" % (n, n, n, n), page)]


# ------------------------------------------------------------------- the paper
@pytest.mark.parametrize("paper", list(A.PAPERS))
def test_the_cut_marks_are_the_cards_real_size(tmp_path, paper):
    """The marks are where Stern's own card is cut: 139.7 x 76.2 mm, to a tenth."""
    data = A.clean({"paper": paper})
    pics = {s: A.draw(str(tmp_path), data, s, STERN[:2], _rules(), 100)[0] for s in A.SIDES}
    pdf = A.to_pdf(pics, STERN[:2], paper, "cards")
    assert pdf.startswith(b"%PDF") and b"/PrintScaling /None" in pdf
    pages = _pages(pdf)
    assert len(pages) == 1                                  # both cards on one sheet
    xs, ys = set(), set()
    for x0, y0, x1, y1 in _lines(pages[0]):
        length = max(abs(x1 - x0), abs(y1 - y0)) / MM
        if abs(length - 6) < 0.1:                           # a cut mark, not the ruler
            (xs if x0 == x1 else ys).add(round((x0 if x0 == x1 else y0) / MM, 2))
    xs, ys = sorted(xs), sorted(ys)
    assert xs[-1] - xs[0] == pytest.approx(139.7, abs=0.1)
    assert len(ys) == 4
    assert ys[1] - ys[0] == pytest.approx(76.2, abs=0.1) and ys[3] - ys[2] == pytest.approx(76.2, abs=0.1)


def test_every_known_size_says_where_it_is_from():
    for key, size in A.SIZES.items():
        assert _mfr(key) is not None, key
        assert size.source and size.url.startswith("https://") or key == "stern" and size.source, key
        assert all(A.MIN_SIDE <= v <= A.MAX_SIDE for v in size[:2])
        for paper in A.PAPERS:
            A.arrange(size[:2], paper)
    assert A.size_for("jjp") is None and A.size_for("") is None


def test_a_card_larger_than_the_paper_is_refused():
    with pytest.raises(A.CardError):
        A.arrange((250, 250), "a4")


# -------------------------------------------------------------------- the text
def test_long_text_shrinks_then_says_what_is_left_out(tmp_path):
    sizes = []
    for n in (2, 20, 120):
        lay = A.draw(str(tmp_path), A.clean({}), "left", STERN[:2], _rules(n), 150)[1]
        sizes.append(lay.pt)
        assert bool(lay.left_out) == (n == 120)
    assert sizes[0] > sizes[1] > sizes[2] == A.MIN_PT
    assert "MODE 119" in lay.left_out and "MODE 0" not in lay.left_out


@pytest.mark.parametrize("text", ["W" * 400, "one long line " * 200, "\n".join("Row %d: words" % i for i in range(90))])
@pytest.mark.parametrize("side", A.SIDES)
def test_nothing_is_printed_outside_the_safe_edge(tmp_path, side, text):
    data = A.clean({"left": {"before": text}, "right": {"lines": text, "title": "T" * 100}})
    im = np.asarray(A.draw(str(tmp_path), data, side, STERN[:2], _rules(30, 3), 200)[0].convert("L"))
    edge = round((1.5 + 2) * 200 / 25.4)                    # the bleed, and at least 2 mm of the card
    inner = im[edge:-edge, edge:-edge]
    assert inner.min() < 60
    band = im.copy()
    band[edge:-edge, edge:-edge] = 255
    assert band.min() > 250


def test_letters_the_usual_font_lacks(tmp_path):
    lay = A.draw(str(tmp_path), A.clean({"left": {"before": "Łódź é ★ \U0010fffd"}}), "left", STERN[:2], None, 100)[1]
    assert len(lay.lost) == 1 and "\U0010fffd" in lay.lost[0]


# --------------------------------------------------------------- in the project
def _picture(path, color="navy", size=(300, 200)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return str(path)


def test_kept_with_the_project(tmp_path):
    p = str(tmp_path)
    assert not A.exists(p) and A.load(p) == A.clean({})
    assert not os.listdir(p)                                # looking makes nothing
    name = A.keep_background(p, _picture(tmp_path / "x" / "a.png"))
    data = A.save(p, {"left": {"title": "Hé", "back": {"file": name}}, "right": {"scores": [{"name": "A", "score": "1"}]}})
    assert A.exists(p) and A.load(p) == data and data["left"]["title"] == "Hé"
    for bad in ("", "[1", "[]", '{"left": 3, "size": ["a", null], "right": {"scores": [1, {}]}}'):
        for f in os.listdir(A.folder(p)):
            if f.endswith(".json"):
                open(os.path.join(A.folder(p), f), "w").write(bad)
        assert A.load(p)["left"]["title"] == ""
    assert A.clean({"left": {"back": {"file": "../../x.jpg"}}})["left"]["back"]["file"] == ""


def test_the_folder_is_never_game_files(tmp_path):
    (tmp_path / "a.bin").write_bytes(b"x")
    checksums.generate_checksums(str(tmp_path))
    A.save(str(tmp_path), {"left": {"title": "T"}})
    with pytest.raises(ValueError):                         # cards alone are packed on purpose, not as a changed file
        os.remove(os.path.join(A.folder(str(tmp_path)), os.listdir(A.folder(str(tmp_path)))[0]))
        modpack.export_mod_pack(str(tmp_path), str(tmp_path / "p.zip"))
    assert checksums.APRON_DIR in checksums.NON_ASSET_DIRS
    assert checksums.APRON_DIR in staged_changes.OWN_DIRS
    assert checksums.APRON_DIR in original_match._EXTRACT_SKIP


def _project(root):
    (root / "text").mkdir(parents=True)
    (root / "text" / "a.txt").write_text("a")
    checksums.generate_checksums(str(root))
    return root


def test_a_mod_pack_carries_the_cards(tmp_path):
    src, dst = _project(tmp_path / "src"), _project(tmp_path / "dst")
    name = A.keep_background(str(src), _picture(tmp_path / "a.png"))
    want = A.save(str(src), {"size": [140, 80], "left": {"title": "Mine", "back": {"file": name}}})
    A.save(str(dst), {"left": {"title": "Theirs"}})
    pack, said = str(tmp_path / "p.zip"), []
    modpack.export_mod_pack(str(src), pack, log_cb=lambda t, *_a: said.append(t))   # the cards alone are enough
    assert any("the apron cards" in t for t in said)
    plan = modpack.inspect_mod_pack(pack, str(dst))
    assert "apron cards" in modpack.extras_words(plan["extras"] if "extras" in plan else {"apron_cards": want})
    said.clear()
    modpack.import_mod_pack(pack, str(dst), log_cb=lambda t, *_a: said.append(t))
    assert A.load(str(dst)) == want
    assert Image.open(os.path.join(A.folder(str(dst)), name)).size == (300, 200)
    assert any("apron cards, in place of" in t for t in said)
    assert not os.path.exists(dst / A.PACK_DIR)


def test_a_pack_cannot_write_elsewhere(tmp_path):
    src = _project(tmp_path / "src")
    name = A.keep_background(str(src), _picture(tmp_path / "a.png"))
    A.save(str(src), {"left": {"back": {"file": name}}})
    rec, files = A.pack(str(src))
    text = json.dumps(rec).replace(name, "../evil.jpg")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(A.PACK_DIR + "/../evil.jpg", open(files[0][0], "rb").read())
        zf.writestr("../evil.jpg", b"x")
    dst = _project(tmp_path / "a" / "dst")
    with zipfile.ZipFile(buf) as zf:
        A.unpack(zf, json.loads(text), str(dst))
    assert not [f for _r, _d, fs in os.walk(tmp_path) for f in fs if "evil" in f]
    assert A.load(str(dst))["left"]["back"]["file"] == ""


def test_a_project_backup_carries_the_cards(tmp_path):
    src = _project(tmp_path / "src")
    A.save(str(src), {"left": {"title": "Mine"}})
    got = str(list(project_bundle._project_files(str(src))))
    assert checksums.APRON_DIR in got


# ------------------------------------------------------------------ the scores
def test_starting_scores_with_the_projects_own_changes():
    class Board:
        rows = [{"label": "GC", "display": "GRAND CHAMPION", "adjustment": "AD_GC", "initials": "FLN", "name": "x"},
                {"label": "H1", "display": "HIGH SCORE #1", "adjustment": "AD_1", "initials": "", "name": ""},
                {"label": "KM", "display": "KONG CHAMPION", "adjustment": None, "initials": "A", "name": ""}]
    res = ("ok", None, None, None, [{"name": "AD_GC", "default": 60000000}, {"name": "AD_1", "default": 5}], "", Board)
    assert shellx_apron.starting_scores(res, {}) == [
        {"name": "Grand Champion (FLN)", "score": "60,000,000"}, {"name": "High Score #1", "score": "5"}]
    staged = {"settings": {"AD_GC": 7000}, "high_scores": {"GC": {"initials": "DAV"}}}
    assert shellx_apron.starting_scores(res, staged)[0] == {"name": "Grand Champion (DAV)", "score": "7,000"}
    assert shellx_apron.starting_scores(("ok_spike1",), {}) == []


# ------------------------------------------------------------------ the window
def _apron(w, cond=lambda a: True, timeout=30):
    svc, end = w.window.service("shellx"), time.monotonic() + timeout
    while time.monotonic() < end:
        w.drain()
        a = svc.get("apron")
        if a and not a["reading"] and not a["drawing"] and not a["saving"] and cond(a):
            return a
        time.sleep(0.03)
    raise AssertionError(svc.get("apron"))


@pytest.fixture
def rules(monkeypatch):
    monkeypatch.setattr(shellx_apron, "rules_of", lambda _p, _m: _rules(3))


def test_the_window_from_open_to_pdf(tmp_path, rules, monkeypatch):
    proj = _project(tmp_path / "proj")
    pic = _picture(proj / "pics" / "big.png")
    checksums.generate_checksums(str(proj))
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _set_folder(w, proj)
        assert w.call("shellx.apron_open")
        a = _apron(w)
        assert (a["known"]["w"], a["known"]["h"]) == (139.7, 76.2) and a["titles"]["left"] == "Godzilla Custom Modes"
        assert not A.exists(str(proj))                      # opening it writes nothing
        assert w.call("shellx.apron_set", "left", "title", "House rules")
        assert w.call("shellx.apron_mode", "m1", False)
        assert not w.call("shellx.apron_set", "left", "back", {"file": "x"})
        a = _apron(w)
        assert a["cards"]["left"]["off"] == ["m1"] and Image.open(a["pics"]["left"]).width == 900
        # the maker's own size, typed, is no size of the user's
        assert w.call("shellx.apron_size", "139.7", "76,2", "mm") and _apron(w)["cards"]["size"] is None
        assert not w.call("shellx.apron_size", "2", "abc", "in") and "1.6 to 9.8 in" in _apron(w)["sized"]
        assert w.call("shellx.apron_size", "5", "3", "in") and _apron(w)["cards"]["size"] == [127, 76.2]
        assert w.call("shellx.apron_size", "", "", "mm") and _apron(w)["cards"]["size"] is None
        # a project picture behind both, then one of its own for the right card
        w.call("shellx.apron_pictures", "")
        a = _apron(w, lambda a: a["picker"] and not a["picker"]["finding"])
        assert [p["rel"] for p in a["picker"]["pics"]] == ["pics/big.png"]
        assert not w.call("shellx.apron_pick", "left", str(tmp_path / "other.png"))
        assert w.call("shellx.apron_pick", "left", a["picker"]["pics"][0]["path"])
        a = _apron(w)
        assert a["picker"] is None and a["cards"]["left"]["back"]["file"].startswith("background-")
        assert w.call("shellx.apron_same", False, "left")
        assert w.call("shellx.apron_back", "right", "file", "")
        a = _apron(w)
        assert a["cards"]["left"]["back"]["file"] and not a["cards"]["right"]["back"]["file"]
        out = tmp_path / "cards.pdf"
        monkeypatch.setattr(w.window, "ask_save", lambda *_a, **_k: str(out))
        assert w.call("shellx.apron_save")
        _apron(w)
        assert out.read_bytes().startswith(b"%PDF")
        assert os.path.isfile(pic)
        folder = w.window.service("shellx")._apron_dir
        w.call("shellx.apron_close")
        assert w.window.service("shellx").get("apron") is None
    assert not os.path.exists(folder)


def test_a_maker_with_no_known_size_takes_a_typed_one(tmp_path, rules):
    proj = _project(tmp_path / "proj")
    with web_app(tmp_path, mfr="jjp") as w:
        _set_folder(w, proj)
        assert w.call("shellx.apron_open")
        a = _apron(w)
        assert a["known"] is None and a["pics"] == {}
        assert not w.call("shellx.apron_save")
        assert w.call("shellx.apron_size", "140", "80", "mm")
        assert set(_apron(w, lambda a: a["pics"])["pics"]) == {"left", "right"}


def test_modes_that_cannot_be_read_leave_your_own_words(tmp_path, monkeypatch):
    def broken(_p, _m):
        raise ValueError("damaged")
    monkeypatch.setattr(shellx_apron, "rules_of", broken)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _set_folder(w, _project(tmp_path / "proj"))
        assert w.call("shellx.apron_open")
        a = _apron(w)
        assert "damaged" in a["note"] and set(a["pics"]) == {"left", "right"}


def test_make_a_picture_puts_it_behind_the_cards(tmp_path, rules):
    proj = _project(tmp_path / "proj")
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _set_folder(w, proj)
        w.call("shellx.apron_open")
        _apron(w)
        assert w.call("shellx.apron_make", "left")
        d = w.window.service("images").get("mkpic")
        assert d["open"] and d["target"] == "apron" and d["w"] / d["h"] == pytest.approx(139.7 / 76.2, abs=0.03)
        assert w.call("shellx.apron_same", False, "left") and w.call("shellx.apron_make", "right")
        assert w.window.service("images").get("mkpic")["name"] == "Apron cards, right card"
        assert w.call("shellx.apron_same", True, "left") and w.call("shellx.apron_make", "left")
        use = w.window.service("images")._mp_now["use"]
        assert use(_picture(tmp_path / "made.png", "red", (1210, 660)))
        assert _apron(w)["cards"]["left"]["back"]["file"]
        w.call("shellx.apron_close")
        assert not (w.window.service("images").get("mkpic") or {}).get("open")


def test_every_maker_is_offered_the_cards():
    _mfr("stern")
    assert all(A.offered(m) for m in registry.all_manufacturers())


def test_real_rules_of_a_project_with_no_modes(tmp_path):
    for key in ("stern", "jjp", "spooky", "williams"):
        assert shellx_apron.rules_of(str(_project(tmp_path / key)), _mfr(key))["rows"] == []
