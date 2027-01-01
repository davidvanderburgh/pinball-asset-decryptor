"""PAD-2713: the translite, from its sizes to the PDF a print shop gets."""
import io
import json
import re
import threading
import time
import zipfile

import pytest
from PIL import Image

from pinball_decryptor.core import checksums, modpack, original_match, pdf_sheet, staged_changes
from pinball_decryptor.core import translite as T
from pinball_decryptor.core.registry import all_manufacturers
from tests.test_webui_images import _set_folder
from tests.webui_harness import web_app

MM = 25.4 / 72


def _picture(path, size=(800, 600), color=(200, 30, 30), mode="RGB"):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new(mode, size, color).save(path)
    return str(path)


def _project(tmp_path, size=(800, 600), **fields):
    """A project whose translite has a red picture of *size*, and its settings."""
    data = T.clean(fields)
    data["picture"]["file"] = T.keep(str(tmp_path), "picture", _picture(tmp_path / "images" / "red.png", size))
    return str(tmp_path), T.save(str(tmp_path), data)


def _boxes(pdf):
    """Each page box of the PDF in mm, as (x0, y0, x1, y1)."""
    return {k.decode(): [float(v) * MM for v in nums.split()]
            for k, nums in re.findall(rb"/(MediaBox|TrimBox|BleedBox) \[([^\]]+)\]", pdf)}


def _wide(box):
    return box[2] - box[0], box[3] - box[1]


def _art(pdf):
    """The PDF's picture."""
    start = pdf.index(b"\xff\xd8\xff")
    return Image.open(io.BytesIO(pdf[start:])).convert("RGB")


# ------------------------------------------------------------------ the opening
JJP = T.cabinet("jjp")
GLASS, HOLE = (JJP.w, JJP.h), JJP.opening


def test_the_jersey_jack_opening_is_a_27_inch_screen_centered_on_the_glass():
    assert (HOLE.w ** 2 + HOLE.h ** 2) ** 0.5 == pytest.approx(27 * 25.4, abs=1)
    assert HOLE.w / HOLE.h == pytest.approx(16 / 9, abs=0.01)
    assert HOLE.left * 2 + HOLE.w == pytest.approx(JJP.w, abs=0.1) and T.fits(HOLE, GLASS)
    assert T.opening(T.clean({}), JJP) == HOLE and T.opening(T.clean({"opening": False}), JJP) is None
    assert [c.key for c in T.CABINETS if c.opening] == ["jjp"] and T.opening(T.clean({}), None) is None


@pytest.mark.parametrize("marks", [True, False])
def test_nothing_is_printed_in_the_opening(tmp_path, marks):
    fitz = pytest.importorskip("fitz")
    project, data = _project(tmp_path, marks=marks)
    page = fitz.open(stream=T.to_pdf(project, data, GLASS, dpi=30, hole=HOLE), filetype="pdf")[0]
    k, trim = 2, page.trimbox
    pix = page.get_pixmap(matrix=fitz.Matrix(k, k))
    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    left, bottom = trim.x0 + HOLE.left / MM, trim.y1 - HOLE.bottom / MM
    right, top = left + HOLE.w / MM, bottom - HOLE.h / MM

    def white(x, y):
        return min(im.getpixel((round(x * k), round(y * k)))) > 250
    over, mid = (6.35 if marks else 0) / MM, ((left + right) / 2, (top + bottom) / 2)
    for x, y, dx, dy in ((left, mid[1], 1, 0), (right, mid[1], -1, 0), (mid[0], top, 0, 1), (mid[0], bottom, 0, -1)):
        assert white(x + dx * (over + 2), y + dy * (over + 2))
        assert not white(x + dx * (over - 2), y + dy * (over - 2))
    cuts = [d["rect"] for d in page.get_drawings() if d["color"] == (1, 0, 1)]
    if marks:
        assert list(cuts[0]) == pytest.approx([left, top, right, bottom], abs=0.3) and len(cuts) == 1
        assert "597.7 x 336.3 mm" in page.get_text() and "44.1 mm" in page.get_text()
    else:
        assert not cuts


@pytest.mark.parametrize("y", [0, 40, 96, 100])
@pytest.mark.parametrize("what", ["title", "logo"])
def test_the_title_and_the_logo_keep_clear_of_the_opening(tmp_path, what, y):
    fields = {"title": {"text": "GODZILLA\nRETHEME", "size": 40, "y": y, "color": "#00ff00", "edge": "#00ff00"}}
    project, data = _project(tmp_path, **(fields if what == "title" else {}))
    if what == "logo":
        data["logo"].update(size=90, y=y, file=T.keep(project, "logo", _picture(tmp_path / "l.png", (300, 200), (0, 255, 0))))
    im, said = T.draw(project, data, GLASS, 30, hole=HOLE)
    green = im.getchannel("G").point(lambda v: 255 if v > 150 else 0)
    k = 30 / 25.4
    top = GLASS[1] - HOLE.bottom - HOLE.h
    hole = tuple(round(v * k) for v in (HOLE.left - 9, top - 9, HOLE.left + HOLE.w + 9, top + HOLE.h + 9))
    assert green.getbbox() and not green.crop(hole).getbbox() and not said.covered
    box = green.getbbox()
    assert box[0] >= 9 * k and box[1] >= 9 * k and box[2] <= im.width - 9 * k and box[3] <= im.height - 9 * k


def test_an_opening_with_no_room_around_it_is_said(tmp_path):
    project, data = _project(tmp_path, title={"text": "A"})
    assert T.draw(project, data, (400, 300), 30, hole=T.Opening(390, 290, 5, 5))[1].covered


def test_a_kept_opening_is_read_back_and_a_bad_one_is_not(tmp_path):
    hole = {"w": 500.0, "h": 300.0, "left": 90.0, "bottom": 50.0}
    project, data = _project(tmp_path, opening=hole)
    assert T.load(project)["opening"] == hole and T.opening(data, None) == T.Opening(**hole)
    for bad in (None, [], "x", {"w": 1}, {"w": 500, "h": 300, "left": "x", "bottom": 0}):
        assert T.clean({"opening": bad})["opening"] is None


def test_the_opening_from_the_window(tmp_path, monkeypatch):
    project = tmp_path / "p"
    _picture(project / "images" / "x.png")
    checksums.generate_checksums(str(project))
    with web_app(tmp_path, mfr="jjp") as w:
        _set_folder(w, str(project))
        w.call("shellx.translite_open")
        st = _until(w, _drawn)
        assert st["opening"]["fits"] and st["opening"]["w"] == HOLE.w
        assert w.call("shellx.translite_opening_size", "23,4", "13.1", "1.8", "2.25", "in")
        st = _until(w, _drawn)
        assert st["opening"]["w"] == pytest.approx(594.36) and st["opening"]["bottom"] == pytest.approx(57.15)
        for bad in (("24", "13", "9", "2"), ("x", "13", "1", "2"), ("24", "13", "-1", "2"), ("nan", "13", "1", "2")):
            assert not w.call("shellx.translite_opening_size", *bad, "in")
            assert w.window.service("shellx").get("translite")["holed"]
        seen, real = [], T.to_pdf
        monkeypatch.setattr(T, "to_pdf", lambda *a, **k: seen.append(k["hole"]) or real(*a, dpi=30, **k))
        monkeypatch.setattr(w.window, "ask_save", lambda *a, **k: str(tmp_path / "o.pdf"))
        assert w.call("shellx.translite_save") and _until(w, lambda s: s["saved"])
        assert seen[0].w == pytest.approx(594.36)
        assert w.call("shellx.translite_size", "20", "20", "in")        # too small for it
        assert _until(w, _drawn)["opening"]["fits"] is False
        assert w.call("shellx.translite_opening", False) and _until(w, _drawn)["opening"] is None
        assert w.call("shellx.translite_cabinet", "stern-spike2") and _until(w, _drawn)["opening"] is None
        assert w.call("shellx.translite_opening", True) and _until(w, _drawn)["opening"]["fits"]
        assert w.call("shellx.translite_cabinet", "jjp") and _until(w, _drawn)["opening"]["w"] == HOLE.w
        w.call("shellx.translite_close")


# ------------------------------------------------------------------- the sizes
@pytest.mark.parametrize("maker, era, inches", [
    ("stern", "spike2", (25.875, 16.5)), ("stern", "spike3", (25.875, 16.5)), ("stern", "spike1", (25.875, 19.125)),
    ("stern", "sam", (25.875, 19.125)), ("stern", "whitestar", (25.875, 19.125)), ("jjp", "", (27, 24.5)),
    ("williams", "", (27, 18.875))])
@pytest.mark.parametrize("marks", [True, False])
def test_the_pdf_measures_the_glass(tmp_path, maker, era, inches, marks):
    cab = T.cabinet_for(maker, era)
    size = (cab.w, cab.h)
    assert size == pytest.approx([v * 25.4 for v in inches], abs=0.001)
    project, data = _project(tmp_path, marks=marks)
    boxes = _boxes(T.to_pdf(project, data, size, dpi=30))
    assert _wide(boxes["TrimBox"]) == pytest.approx(size, abs=0.1)
    if marks:
        assert _wide(boxes["BleedBox"]) == pytest.approx([v + 12.7 for v in size], abs=0.1)
        assert _wide(boxes["MediaBox"]) == pytest.approx(T.page_size(data, size), abs=0.1)
        assert all(m > b for m, b in zip(_wide(boxes["MediaBox"]), _wide(boxes["BleedBox"])))
    else:
        assert _wide(boxes["MediaBox"]) == pytest.approx(size, abs=0.1)
        assert boxes["BleedBox"] == pytest.approx(boxes["TrimBox"])


def test_the_cut_marks_are_on_the_cut_lines_and_off_the_art(tmp_path):
    project, data = _project(tmp_path)
    cab = T.cabinet("jjp")
    fitz = pytest.importorskip("fitz")
    page = fitz.open(stream=T.to_pdf(project, data, (cab.w, cab.h), dpi=30), filetype="pdf")[0]
    trim, bleed = page.trimbox, page.bleedbox
    lines = [(i[1], i[2]) for d in page.get_drawings() for i in d["items"] if i[0] == "l"]
    assert len(lines) == 8
    for a, b in lines:
        upright = abs(a.x - b.x) < 0.01
        assert min(abs((a.x if upright else a.y) - v) for v in ((trim.x0, trim.x1) if upright else (trim.y0, trim.y1))) < 0.1
        assert not any(bleed.contains(p) for p in (a, b))


def test_the_picture_reaches_the_edge_of_the_bleed(tmp_path):
    project, data = _project(tmp_path, bleed=10)
    im = _art(T.to_pdf(project, data, (400, 300), dpi=50))
    assert im.size == (round(420 / 25.4 * 50), round(320 / 25.4 * 50))
    for at in ((0, 0), (im.width - 1, 0), (0, im.height - 1), (im.width - 1, im.height - 1)):
        assert im.getpixel(at)[0] > 180 and im.getpixel(at)[1] < 60


def test_the_print_is_drawn_at_300_dots_per_inch(tmp_path):
    project, data = _project(tmp_path, marks=False)
    assert _art(T.to_pdf(project, data, (254, 127))).size == (3000, 1500)


def test_a_maker_with_no_known_size_gets_none():
    known = {m for c in T.CABINETS for m in c.makers}
    for mfr in all_manufacturers():
        assert T.offered(mfr)
        if mfr.key not in ("stern", "jjp", "williams"):
            assert mfr.key not in known and T.cabinet_for(mfr.key) is None, mfr.key


def test_every_size_says_where_it_came_from():
    assert all(c.source and c.url.startswith("https://") for c in T.CABINETS)
    assert len({c.key for c in T.CABINETS}) == len(T.CABINETS)


# --------------------------------------------------------- too small for print
@pytest.mark.parametrize("across, low", [(1490, True), (1510, False)])
def test_the_dots_per_inch_either_side_of_the_limit(tmp_path, across, low):
    project, data = _project(tmp_path, (across, across // 2), marks=False)
    _im, said = T.draw(project, data, (254, 127), dpi=20)       # 10 x 5 in
    assert (said.dpi < T.SHARP) is low


def test_zoom_and_bleed_count(tmp_path):
    project, data = _project(tmp_path, (3000, 1500))
    assert T.draw(project, data, (254, 127), 20)[1].dpi == pytest.approx(300)
    data["picture"]["zoom"] = 300
    said = T.draw(project, data, (254, 127), 20)[1]
    assert said.dpi == pytest.approx(100) and said.need == (4500, 2250)
    data["picture"]["zoom"] = 100
    assert T.draw(project, data, (254, 127), 20, bleed=12.7)[1].dpi < 300


def test_a_picture_of_the_size_asked_for_is_enough(tmp_path):
    project, data = _project(tmp_path)
    size = T.cabinet("stern-spike2")[3:5]
    need = T.preview(project, data, size)[1].need
    data["picture"]["file"] = T.keep(project, "picture", _picture(tmp_path / "images" / "big.png", need))
    assert T.preview(project, data, size)[1].dpi >= T.SHARP


def test_a_small_logo_is_measured_too(tmp_path):
    project, data = _project(tmp_path)
    data["logo"].update(file=T.keep(project, "logo", _picture(tmp_path / "logo.png", (100, 50), (0, 255, 0, 255), "RGBA")),
                        size=100)
    assert T.draw(project, data, (254, 127), 50)[1].logo_dpi == pytest.approx(50 / (107 / 25.4), rel=0.02)   # as high as fits


# --------------------------------------------------------------- what is drawn
def test_a_logo_keeps_its_see_through_parts_and_loses_its_border(tmp_path):
    im = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
    im.paste((0, 255, 0, 255), (100, 100, 200, 300))
    im.paste((0, 0, 255, 255), (200, 200, 300, 300))
    im.save(tmp_path / "l.png")
    project, data = _project(tmp_path)
    data["logo"].update(file=T.keep(project, "logo", str(tmp_path / "l.png")), size=50, x=50, y=50)
    assert Image.open(tmp_path / T.TRANSLITE_DIR / data["logo"]["file"]).size == (200, 200)
    out, _said = T.draw(project, data, (254, 254), 100)
    assert out.getpixel((400, 600))[1] > 200                    # its left half
    assert out.getpixel((600, 400))[0] > 150                    # its hole shows the red picture
    with pytest.raises(T.TransliteError):
        T.keep(project, "logo", _picture(tmp_path / "none.png", (9, 9), (0, 0, 0, 0), "RGBA"))


@pytest.mark.parametrize("x, y", [(0, 0), (100, 100)])
def test_the_title_keeps_clear_of_the_edge_and_is_made_to_fit(tmp_path, x, y):
    project, data = _project(tmp_path, title={"text": "A VERY LONG TITLE FOR ONE SMALL GLASS\nTwo", "size": 60, "x": x,
                                              "y": y, "color": "#00ff00", "edge": "#00ff00"})
    im, said = T.draw(project, data, (254, 127), 100)
    assert said.smaller and not said.lost
    box = im.getchannel("G").point(lambda v: 255 if v > 120 else 0).getbbox()
    edge = T.SAFE / 25.4 * 100
    assert box[0] >= edge - 1 and box[1] >= edge - 1 and box[2] <= 1000 - edge + 1 and box[3] <= 500 - edge + 1


def test_a_font_that_is_not_here_is_said_and_stood_in_for(tmp_path):
    project, data = _project(tmp_path, title={"text": "Hi", "font": "No Such Font At All"})
    im, said = T.draw(project, data, (254, 127), 50)
    assert said.font_gone
    data["title"]["font"] = ""
    assert not T.draw(project, data, (254, 127), 50)[1].font_gone


def test_a_picture_gone_from_the_folder_is_said_and_never_printed(tmp_path):
    project, data = _project(tmp_path)
    (tmp_path / T.TRANSLITE_DIR / data["picture"]["file"]).unlink()
    assert T.preview(project, data, (254, 127))[1].gone == ["picture"]
    with pytest.raises(T.TransliteError):
        T.to_pdf(project, data, (254, 127), dpi=20)


# ---------------------------------------------------------------- what is kept
def test_any_file_gives_every_field():
    whole = T.clean({})
    for bad in (None, [], "x", {"picture": 3, "title": {"text": 5, "size": "big"}, "size": [1], "bleed": "x"},
                {"picture": {"file": "../../x.jpg", "color": "red"}, "size": [9999, 1], "logo": {"file": "a.exe"},
                 "cabinet": "no"}):
        got = T.clean(bad)
        assert got.keys() == whole.keys() and got["picture"]["file"] == "" and got["logo"]["file"] == ""
        assert T.clean(got) == got
    assert T.clean({"size": [9999, 1]})["size"] == [T.MAX_SIDE, T.MIN_SIDE]


def test_a_picture_that_is_not_used_any_more_is_dropped(tmp_path):
    project, data = _project(tmp_path)
    first = data["picture"]["file"]
    data["picture"].update(file=T.keep(project, "picture", _picture(tmp_path / "images" / "b.png", color=(0, 0, 9))),
                           original=first)
    T.save(project, data)
    assert (tmp_path / T.TRANSLITE_DIR / first).is_file()       # there to undo the sharpening
    data["picture"]["original"] = ""
    T.save(project, data)
    assert not (tmp_path / T.TRANSLITE_DIR / first).exists()


def test_the_folder_is_the_projects_own_and_never_a_game_file():
    assert T.TRANSLITE_DIR in checksums.NON_ASSET_DIRS and T.TRANSLITE_DIR in staged_changes.OWN_DIRS
    assert T.TRANSLITE_DIR in original_match._EXTRACT_SKIP


# --------------------------------------------------------------- the mod pack
def test_a_mod_pack_carries_the_translite(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for p in (a, b):
        _picture(p / "images" / "x.png")
        checksums.generate_checksums(str(p))
    project, data = _project(a, title={"text": "Mine"}, cabinet="jjp")
    data["logo"]["file"] = T.keep(project, "logo", _picture(tmp_path / "l.png", (40, 20), (0, 9, 0, 255), "RGBA"))
    data["picture"]["original"] = data["picture"]["file"]
    data = T.save(project, data)
    pack = tmp_path / "p.zip"
    modpack.export_mod_pack(project, str(pack))
    extras = modpack.import_mod_pack(str(pack), str(b))
    assert "its translite" in " ".join(modpack.extras_words(json.loads(json.dumps({"translite": data})))) or extras
    got = T.load(str(b))
    assert got["title"]["text"] == "Mine" and got["cabinet"] == "jjp" and got["picture"]["original"] == ""
    for part in ("picture", "logo"):
        assert (b / T.TRANSLITE_DIR / got[part]["file"]).read_bytes() == (a / T.TRANSLITE_DIR / data[part]["file"]).read_bytes()


def test_a_bad_member_is_left_out(tmp_path):
    name = "picture-%s.jpg" % ("0" * 12)
    with zipfile.ZipFile(tmp_path / "p.zip", "w") as z:
        z.writestr("%s/%s" % (T.PACK_DIR, name), b"not a picture")
    with zipfile.ZipFile(tmp_path / "p.zip") as z:
        assert T.unpack(z, {"picture": {"file": name}, "logo": {"file": "../../evil.png"}, "title": {"text": "T"}},
                        str(tmp_path / "x")) == 1
    got = T.load(str(tmp_path / "x"))
    assert got["picture"]["file"] == "" and got["title"]["text"] == "T"
    assert [p.name for p in (tmp_path / "x").rglob("*") if p.is_file()] == [T.FILE]


# ------------------------------------------------------------- the other PDFs
def test_a_page_without_a_cut_line_is_written_as_before():
    page = pdf_sheet._Page()
    page.size = (200, 100)
    pdf = pdf_sheet._document([page], 0, 0, "x", exact=True)
    assert b"TrimBox" not in pdf and b"BleedBox" not in pdf and b"/MediaBox [0 0 200.00 100.00] /Contents" in pdf


# ----------------------------------------------------------------- the window
def _until(w, ok, seconds=30):
    end = time.monotonic() + seconds
    while True:
        st = w.window.service("shellx").get("translite")
        if ok(st):
            return st
        assert time.monotonic() < end, st
        time.sleep(0.05)


def _drawn(st):
    return st and not st["drawing"]


@pytest.mark.parametrize("mfr, era, inches", [("stern", "spike2", (25.875, 16.5)), ("jjp", None, (27, 24.5))])
def test_from_the_window_to_the_pdf(tmp_path, monkeypatch, mfr, era, inches):
    project = tmp_path / "My retheme"
    small = _picture(project / "images" / "small.png", (640, 480))
    checksums.generate_checksums(str(project))
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        _set_folder(w, str(project))
        assert w.call("shellx.translite_open")
        st = _until(w, _drawn)
        assert st["info"] and st["info"]["dpi"] is None
        monkeypatch.setattr(w.window, "ask_open", lambda *a, **k: small)
        assert w.call("shellx.translite_browse", "picture")
        assert _until(w, lambda s: _drawn(s) and s["info"]["dpi"])["info"]["low"]
        assert not w.call("shellx.translite_size", "2", "x", "in")
        assert w.window.service("shellx").get("translite")["sized"]
        out = tmp_path / "out.pdf"
        monkeypatch.setattr(w.window, "ask_save", lambda *a, **k: str(out))
        monkeypatch.setattr(T, "DPI", 30)
        assert w.call("shellx.translite_save")
        assert _until(w, lambda s: s["saved"])["saved"] == "out.pdf"
        assert _wide(_boxes(out.read_bytes())["TrimBox"]) == pytest.approx([v * 25.4 for v in inches], abs=0.1)
        w.call("shellx.translite_close")
        assert w.window.service("shellx").get("translite") is None
    assert T.load(str(project))["picture"]["file"]


def test_a_maker_without_a_size_asks_for_one(tmp_path):
    project = tmp_path / "p"
    _picture(project / "images" / "x.png")
    checksums.generate_checksums(str(project))
    with web_app(tmp_path, mfr="spooky") as w:
        _set_folder(w, str(project))
        assert w.call("shellx.translite_open")
        st = _until(w, _drawn)
        assert st["known"] == "" and st["pic"] == "" and not w.call("shellx.translite_save")
        assert w.call("shellx.translite_size", "20", "15,5", "in")
        st = _until(w, lambda s: _drawn(s) and s["pic"])
        assert st["data"]["size"] == [508.0, 393.7]
        assert w.call("shellx.translite_cabinet", "de-32")
        assert w.window.service("shellx").get("translite")["data"]["size"] is None
        w.call("shellx.translite_close")


def test_sharpening_swaps_the_picture_and_can_be_undone(tmp_path, monkeypatch):
    from pinball_decryptor.core import sharpen
    project = tmp_path / "p"
    small = _picture(project / "images" / "s.png", (320, 240))
    checksums.generate_checksums(str(project))
    asked = threading.Event()

    def run(job, cancel=None, progress=None):
        asked.set()
        out = tmp_path / "big.png"
        Image.open(job.src).resize(job.target).save(out)
        return str(out)
    monkeypatch.setattr(sharpen, "installed", lambda: True)
    monkeypatch.setattr(sharpen, "prepare", lambda *a, **k: (True, ""))
    monkeypatch.setattr(sharpen.Job, "run", run)
    with web_app(tmp_path, mfr="jjp") as w:
        _set_folder(w, str(project))
        w.call("shellx.translite_open")
        monkeypatch.setattr(w.window, "ask_open", lambda *a, **k: small)
        w.call("shellx.translite_browse", "picture")
        before = _until(w, lambda s: _drawn(s) and s["info"]["sharpens"])
        assert w.call("shellx.translite_sharpen")
        st = _until(w, lambda s: _drawn(s) and not s["sharp"] and s["data"]["picture"]["original"]
                    and s["info"]["dpi"] != before["info"]["dpi"])
        assert asked.is_set() and st["info"]["dpi"] == pytest.approx(before["info"]["dpi"] * 4, abs=4)
        assert not w.call("shellx.translite_sharpen")
        assert w.call("shellx.translite_unsharpen")
        assert _until(w, _drawn)["data"]["picture"] == before["data"]["picture"]
        w.call("shellx.translite_close")
