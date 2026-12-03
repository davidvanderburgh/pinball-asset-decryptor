"""PAD-1843 (DoomWalrus666): an attract photo's or text card's LOOK - the font, the words' colour, size and place, a
background colour or picture, and pictures turned, cropped and several on one slide - kept in the record, drawn into the
item's picture by the build, edited on the Attract tab with a preview, and carried by mod packs with every file it
names (the flipper code set's too)."""
import json
import os
import time
import zipfile

from PIL import Image

from pinball_decryptor.plugins.stern import attract_items as AI
from pinball_decryptor.plugins.stern import clip_variants as CV


def _pic(path, size, colour):
    Image.new("RGB", size, colour).save(path)
    return path


def _two_tone(path):
    """A 200 x 100 picture: red on its left 40 %, green on the rest."""
    im = Image.new("RGB", (200, 100), (255, 0, 0))
    im.paste((0, 255, 0), (80, 0, 200, 100))
    im.save(path)
    return path


# ---- the record -------------------------------------------------------------------------------------------------
def test_a_look_keeps_only_what_differs_and_what_can_be_drawn(tmp_path):
    lk = AI.clean_look({"color": "#FFD000", "bg": "#000", "size": "huge", "place": "bottom", "font": "x.png",
                        "pics": [{"file": "a.jpg", "turn": 450, "crop": [5, 99, -3, 0], "fill": True},
                                 {"file": ""}, "b.jpg", "c.jpg", "d.jpg", "e.jpg"]}, "text")
    assert lk == {"color": "#ffd000", "place": "bottom",
                  "pics": [{"file": "a.jpg", "turn": 90, "crop": [5, AI.CROP_MAX, 0, 0], "fill": True},
                           {"file": "b.jpg"}, {"file": "c.jpg"}, {"file": "d.jpg"}]}
    assert AI.clean_look({"bg": "#123456", "font": "f.ttf"}, "clip") == {}
    # a photo's own file is its first picture; the photo alone with no other change is no look at all
    assert AI.clean_look({"pics": [{"file": "b.jpg"}]}, "photo", "a.jpg") == {
        "pics": [{"file": "a.jpg"}, {"file": "b.jpg"}]}
    assert AI.clean_look({"pics": [{"file": "a.jpg"}], "color": "#ff0000"}, "photo", "a.jpg") == {}
    assert AI.clean_look({"pics": [{"file": "a.jpg", "turn": 180}]}, "photo", "a.jpg") == {
        "pics": [{"file": "a.jpg", "turn": 180}]}


def test_the_look_rides_the_sidecar_and_the_label_counts_the_pictures():
    raw = {"items": [{"kind": "photo", "entry": 1, "file": "a.jpg", "seconds": 5,
                      "look": {"bg": "#101010", "pics": [{"file": "a.jpg"}, {"file": "b.jpg", "turn": 270}]}},
                     {"kind": "text", "entry": 1, "text": "HI", "look": {"font": "C:/f.ttf", "size": "small"}},
                     {"kind": "clip", "entry": 1, "file": "c.mp4", "look": {"bg": "#ffffff"}}]}
    rec = AI.clean(raw)
    assert rec.items[0].label() == "Photo: a.jpg and 1 more"
    assert AI.clean(rec.as_dict()).as_dict() == rec.as_dict()
    d = rec.as_dict()["items"]
    assert d[0]["look"]["pics"][1] == {"file": "b.jpg", "turn": 270}
    assert d[1]["look"] == {"font": "C:/f.ttf", "size": "small"}
    assert "look" not in d[2]
    assert rec.items[1].look_files() == ["C:/f.ttf"]
    # an item with no look is written as it always was
    assert "look" not in AI.clean({"items": [{"kind": "text", "entry": 0, "text": "A"}]}).as_dict()["items"][0]


# ---- the drawing ------------------------------------------------------------------------------------------------
def test_a_styled_text_card_draws_its_colours_and_puts_the_words_beside_the_picture(tmp_path):
    blue = _pic(str(tmp_path / "blue.png"), (300, 300), (0, 0, 255))
    it = AI._clean_item({"kind": "text", "entry": 0, "text": "GODZILLA",
                         "look": {"color": "#ffd000", "bg": "#3a0000", "place": "bottom",
                                  "pics": [{"file": blue, "fill": True}]}})
    out, missing = AI.render_card(it, str(tmp_path / "card.png"), 640, 360)
    assert missing == []
    im = Image.open(out).convert("RGB")
    assert im.size == (640, 360)
    assert im.getpixel((320, 60)) == (0, 0, 255)                  # the picture fills the top
    band = [im.getpixel((x, y)) for x in range(0, 640, 2) for y in range(300, 360, 2)]
    assert (0x3a, 0, 0) in band                                     # the words' band is the background colour
    assert any(abs(r - 255) < 40 and abs(g - 208) < 40 and b < 60 for r, g, b in band)   # yellow words
    assert all(b < 60 for r, g, b in band)                          # no picture under the words


def test_the_words_in_a_font_of_the_owners(tmp_path):
    from pinball_decryptor.plugins.stern import mode_assets
    fonts = [f for f in mode_assets.FONTS if os.path.isfile(f)]
    if len(fonts) < 1:
        import pytest
        pytest.skip("no TTF font on this machine")
    plain = AI._clean_item({"kind": "text", "entry": 0, "text": "HELLO", "look": {"bg": "#000001"}})
    other = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", n) for n in ("impact.ttf", "comic.ttf")]
    other = [f for f in other if os.path.isfile(f)]
    if not other:
        import pytest
        pytest.skip("no second font to tell apart")
    styled = AI._clean_item({"kind": "text", "entry": 0, "text": "HELLO", "look": {"bg": "#000001", "font": other[0]}})
    a, _ = AI.render_card(plain, str(tmp_path / "a.png"), 400, 200)
    b, _ = AI.render_card(styled, str(tmp_path / "b.png"), 400, 200)
    assert Image.open(a).tobytes() != Image.open(b).tobytes()
    assert AI.font_name(other[0]) and not AI.font_name(other[0]).endswith(".ttf")


def test_pictures_side_by_side_turned_and_cropped(tmp_path):
    red_green = _two_tone(str(tmp_path / "rg.png"))
    tall = _pic(str(tmp_path / "tall.png"), (100, 200), (0, 0, 255))
    it = AI._clean_item({"kind": "photo", "entry": 0, "file": red_green,
                         "look": {"pics": [{"file": red_green, "crop": [AI.CROP_MAX, 0, 0, 0]},
                                           {"file": tall, "turn": 90}]}})
    out, missing = AI.render_card(it, str(tmp_path / "s.png"), 800, 400)
    im = Image.open(out).convert("RGB")
    left = [im.getpixel((x, 200)) for x in range(20, 390, 10)]
    right_mid = im.getpixel((600, 200))
    assert (255, 0, 0) not in left and (0, 255, 0) in left         # its red left part cropped off
    assert right_mid == (0, 0, 255)
    # turned a quarter: the tall picture lies wide, so its blue reaches further across than up
    blue = [(x, y) for x in range(400, 800, 4) for y in range(0, 400, 4) if im.getpixel((x, y)) == (0, 0, 255)]
    xs, ys = [x for x, _ in blue], [y for _, y in blue]
    assert max(xs) - min(xs) > (max(ys) - min(ys)) * 1.5


def test_four_pictures_two_by_two_and_a_missing_one_said(tmp_path):
    cols = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]
    files = [_pic(str(tmp_path / ("p%d.png" % k)), (160, 90), c) for k, c in enumerate(cols)]
    it = AI._clean_item({"kind": "photo", "entry": 0, "file": files[0],
                         "look": {"pics": [{"file": f, "fill": True} for f in files]}})
    out, missing = AI.render_card(it, str(tmp_path / "g.png"), 800, 450)
    im = Image.open(out).convert("RGB")
    assert [im.getpixel(p) for p in ((200, 110), (600, 110), (200, 340), (600, 340))] == cols
    os.remove(files[3])
    _, missing = AI.render_card(it, str(tmp_path / "g2.png"), 800, 450)
    assert missing == [files[3]]


def test_words_over_a_background_picture_get_an_outline(tmp_path):
    bg = _pic(str(tmp_path / "bg.png"), (64, 36), (200, 200, 200))
    it = AI._clean_item({"kind": "text", "entry": 0, "text": "START", "look": {"bg_file": bg}})
    out, _ = AI.render_card(it, str(tmp_path / "o.png"), 640, 360)
    cols = {Image.open(out).convert("RGB").getpixel((x, 180)) for x in range(0, 640)}
    assert (200, 200, 200) in cols and (255, 255, 255) in cols and (0, 0, 0) in cols


# ---- the build --------------------------------------------------------------------------------------------------
def test_the_build_makes_a_styled_item_from_its_drawn_card(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import video_bank as VB
    proj = str(tmp_path / "proj")
    os.makedirs(proj)
    photo = _pic(str(tmp_path / "p.png"), (100, 100), (0, 0, 255))
    gone = str(tmp_path / "gone.png")
    rec = AI.clean({"items": [
        {"kind": "photo", "entry": 0, "file": photo, "seconds": 4,
         "look": {"bg": "#ff0000", "pics": [{"file": photo}, {"file": gone}]}},
        {"kind": "photo", "entry": 0, "file": photo, "seconds": 4},
        {"kind": "text", "entry": 0, "text": "HI", "seconds": 4}]})
    stills = []

    class Lib:
        entries = []

    monkeypatch.setattr(AI, "title_refusal", lambda prof: "")
    monkeypatch.setattr(AI, "port_table", lambda prof: {"count": 3, "video_clip": ""})
    monkeypatch.setattr(CV, "attract_scene", lambda prof: "a/scene.radium")
    monkeypatch.setattr(CV, "bank_scene", lambda prof: "a/scene.radium")
    monkeypatch.setattr(AI, "reference_slot", lambda p, prof: ("video/x.mp4", type("I", (), {"width": 320,
                                                                                            "height": 180})()))
    monkeypatch.setattr(VB, "parse_scene", lambda data: type("S", (), {"library": Lib})())
    monkeypatch.setattr(VB, "add_clip", lambda data, name, size: (data, {"path": name + ".mp4"}))

    def still(image, seconds, out, w, h, ffmpeg=None):
        stills.append(image)
        with open(out, "wb") as f:
            f.write(b"x")
        return out
    monkeypatch.setattr(AI, "still_clip", still)
    monkeypatch.setattr(AI, "_stage", lambda project, rel, info, src, out, cancel=None: src)
    said = []
    got = AI.build(proj, object(), b"BANK", str(tmp_path / "out"), rec=rec,
                   log=lambda m, lvl="info": said.append((lvl, m)))
    assert got is not None and len(stills) == 3
    card = Image.open(stills[0]).convert("RGB")
    assert card.size == (320, 180) and card.getpixel((2, 2)) == (255, 0, 0)    # drawn with its look
    assert stills[1] == photo                                                      # the plain photo as ever
    assert os.path.basename(stills[2]).startswith("text")                          # the plain text card as ever
    assert any(lvl == "warning" and "made without gone.png" in m for lvl, m in said)


# ---- mod packs --------------------------------------------------------------------------------------------------
def test_a_mod_pack_carries_every_file_the_items_name(tmp_path):
    from pinball_decryptor.core import checksums, modpack, staged_changes
    from tests.test_pad494_mod_routes import _extract, _write
    mine = tmp_path / "mine"
    files = {n: str(mine / n) for n in ("p.jpg", "q.jpg", "bg.png", "f.ttf", "song.mp3", "c.mp4", "r.png")}
    for n, f in files.items():
        _write(f, n.encode() * 20)
    src = tmp_path / "src"
    _extract(src, {"video/attract.mov": b"ATT" * 50})
    raw = {"items": [{"kind": "photo", "entry": 0, "file": files["p.jpg"], "seconds": 5,
                      "look": {"pics": [{"file": files["p.jpg"]}, {"file": files["q.jpg"], "turn": 90}],
                               "bg_file": files["bg.png"]}},
                     {"kind": "text", "entry": 0, "text": "HI", "sound": files["song.mp3"],
                      "look": {"font": files["f.ttf"], "pics": [{"file": files["r.png"]},
                                                                {"file": str(mine / "gone.png")}]}}],
           "champions": True,
           "code": {"keys": "LLRR", "loop": True, "items": [
               {"kind": "clip", "entry": 0, "file": files["c.mp4"], "sound": "own"},
               {"kind": "text", "entry": 0, "text": "SET", "look": {"bg_file": files["bg.png"]}}]}}
    staged_changes.save(str(src), {AI.STAGED_KEY: AI.clean(raw).as_dict()})
    zip_path = str(tmp_path / "pack.zip")
    modpack.export_mod_pack(str(src), zip_path, log_cb=lambda t, lvl="info": None)
    with zipfile.ZipFile(zip_path) as zf:
        man = json.loads(zf.read(modpack.MANIFEST_NAME).decode("utf-8"))
        names = set(zf.namelist())
    packed = man["extras"][AI.STAGED_KEY]
    members = [m for m in names if m.startswith(modpack.ATTRACT_DIR + "/")]
    assert sorted(os.path.basename(m) for m in members) == sorted(files)          # each once, the gone one not
    assert str(mine) not in json.dumps(packed)                                     # no path of the packer's PC
    dest = tmp_path / "dest"
    _extract(dest, {"video/attract.mov": b"ATT" * 50})
    plan = modpack.inspect_mod_pack(zip_path, str(dest))
    modpack.import_mod_pack(zip_path, str(dest), plan=plan)
    got = AI.load(str(dest))
    folder = str(dest / checksums.ATTRACT_FILES_DIR)
    here = lambda n: os.path.join(folder, n)                                       # noqa: E731
    p, t = got.items
    assert p.file == here("p.jpg") and [q["file"] for q in p.look["pics"]] == [here("p.jpg"), here("q.jpg")]
    assert p.look["pics"][1]["turn"] == 90 and p.look["bg_file"] == here("bg.png")
    assert t.look["font"] == here("f.ttf") and t.sound == here("song.mp3")
    assert [q["file"] for q in t.look["pics"]] == [here("r.png")]
    assert got.code == "LLRR" and [i.file or i.text for i in got.code_items] == [here("c.mp4"), "SET"]
    assert got.code_items[0].sound == "own" and got.code_items[1].look["bg_file"] == here("bg.png")
    for n in files:
        assert os.path.isfile(here(n))


# ---- the Attract tab --------------------------------------------------------------------------------------------
def test_the_look_editor_changes_the_item_and_draws_a_preview(tmp_path, monkeypatch):
    from tests.test_webui_attract import _open, _stub, _wait
    from tests.webui_harness import web_app
    _stub(monkeypatch)
    proj = str(tmp_path / "proj")
    os.makedirs(proj)
    photo = _pic(str(tmp_path / "p.png"), (160, 90), (0, 0, 255))
    more = _pic(str(tmp_path / "m.png"), (90, 160), (0, 255, 0))
    font = str(tmp_path / "f.ttf")
    open(font, "wb").close()
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        w.answers.append([photo])
        assert w.call("attract.add", "photo", 0, 0, "after") is True
        assert w.call("attract.add", "text", 0, 0, "after") is True
        seq = [r for r in w.state("attract")["seq"] if r["t"] == "item"]
        ph = next(r for r in seq if r["kind"] == "photo")
        tx = next(r for r in seq if r["kind"] == "text")
        assert not ph["styled"]
        # a photo slide: a second picture, turned, the first cropped
        assert w.call("attract.look_open", "round", ph["i"]) is True
        lk = w.state("attract")["look"]
        assert lk["kind"] == "photo" and [p["name"] for p in lk["pics"]] == ["p.png"]
        assert os.path.isfile(lk["preview"]) and lk["pw"] == 640 and lk["ph"] == 360
        w.answers.append([more])
        assert w.call("attract.look_pic", 0, "add") is True
        assert w.call("attract.look_pic", 1, "turn", 90) is True
        assert w.call("attract.look_pic", 0, "crop", [10, 0, 10, 0]) is True
        assert w.call("attract.look_pic", 0, "remove") is True       # two pictures: one may go
        assert w.call("attract.look_pic", 0, "remove") is False      # the last stays: take the item off instead
        it = AI.load(proj).items[ph["i"]]
        assert it.file == more and it.look == {"pics": [{"file": more, "turn": 90}]}
        assert w.state("attract")["look"]["pics"][0]["turn"] == 90
        assert w.call("attract.look_close") is True and w.state("attract")["look"] is None
        # a text card: words, font, colours, size, place and a background picture
        assert w.call("attract.look_open", "round", tx["i"]) is True
        assert w.call("attract.look_set", "text", "GODZILLA\nPRESS START") is True
        assert w.call("attract.look_set", "color", "#FFD000") is True
        assert w.call("attract.look_set", "bg", "#3a0000") is True
        assert w.call("attract.look_set", "size", "small") is True
        assert w.call("attract.look_set", "place", "top") is True
        w.answers.append(font)
        assert w.call("attract.look_file", "font", "pick") is True
        w.answers.append(photo)
        assert w.call("attract.look_file", "bg_file", "pick") is True
        it = AI.load(proj).items[tx["i"]]
        assert it.text == "GODZILLA\nPRESS START"
        assert it.look == {"color": "#ffd000", "bg": "#3a0000", "size": "small", "place": "top", "font": font,
                           "bg_file": photo}
        lk = w.state("attract")["look"]
        assert lk["font"] == "f" and lk["bg_file"] == "p.png"           # a font that does not read: its name
        assert any(r.get("styled") for r in w.state("attract")["seq"] if r["t"] == "item")
        assert w.call("attract.look_file", "font", "clear") is True
        assert w.call("attract.look_reset") is True
        assert AI.load(proj).items[tx["i"]].look == {}
