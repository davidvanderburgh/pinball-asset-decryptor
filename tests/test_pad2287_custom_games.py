"""PAD-2287, round 2: custom games, the ``.padgame`` file, the label in an image, the shelf."""
import hashlib
import io
import json
import os
import re
import struct
import zipfile

import pytest

from pinball_decryptor.core import card_hash, config, custom_games as CG, mod_library as ML

PIL = pytest.importorskip("PIL.Image")


def rec(**kw):
    return dict({"id": "night-shift-0a1b2c3d", "title": "Night Shift", "creator": "Example Creator",
                 "version": "1.2", "about": "New art, music and two new modes.", "maker": "stern",
                 "era": "spike2", "base": "Example Game Pro",
                 "page": "https://pinside.com/pinball/forum/topic/night-shift"}, **kw)


def picture(size=(320, 180)):
    im = PIL.new("RGB", size, (10, 10, 30))
    im.paste((250, 200, 40), (size[0] // 4, size[1] // 4, size[0] // 2, size[1] // 2))
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def card(path, tail=1024, kind=0x83, fill=b"\0"):
    """A small image with an MBR, one partition of data, and *tail* bytes after it."""
    mbr = bytearray(512)
    mbr[446:462] = struct.pack("<BBBBBBBBII", 0x80, 0, 0, 0, kind, 0, 0, 0, 1, 64)
    mbr[510:] = b"\x55\xaa"
    path.write_bytes(bytes(mbr) + os.urandom(64 * 512) + (fill * tail)[:tail])
    return str(path)


@pytest.fixture(autouse=True)
def own_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SETTINGS_FILE", str(tmp_path / "app" / "settings.json"))
    monkeypatch.setattr(card_hash, "HASH_CACHE", str(tmp_path / "app" / "card_hashes.json"))


# ---- the label ----------------------------------------------------------------------------------
def test_a_label_changes_only_the_spare_kilobyte(tmp_path):
    p = card(tmp_path / "a.raw")
    os.utime(p, ns=(10 ** 18, 10 ** 18))
    before, was = open(p, "rb").read(), card_hash.card_sha256(p)
    assert CG.read_label(p) is None
    assert CG.stamp(p, rec(), CG.make_picture(picture()))
    after = open(p, "rb").read()
    assert after[:-1024] == before[:-1024] and len(after) == len(before) and after != before
    assert os.stat(p).st_mtime_ns == 10 ** 18           # "update this build" still knows its file
    assert card_hash.card_sha256(p) == hashlib.sha256(after).hexdigest() != was
    got = CG.read_label(p)
    dots = got.pop("dots")
    assert got == CG.clean(rec())
    assert len(bytes.fromhex(dots["bits"])) == dots["w"] * dots["h"] // 4
    assert CG.unstamp(p) and open(p, "rb").read() == before
    assert not CG.unstamp(p)


@pytest.mark.parametrize("kw", [{"tail": 0}, {"tail": 1023}, {"fill": b"x"}, {"kind": 0xEE}])
def test_an_image_without_spare_room_is_left_alone(tmp_path, kw):
    p = card(tmp_path / "a.raw", **kw)
    before = open(p, "rb").read()
    assert not CG.stamp(p, rec())
    assert open(p, "rb").read() == before and CG.read_label(p) is None


def test_other_files_get_no_label(tmp_path):
    for data in (b"", b"PK\x03\x04" + bytes(5000), bytes(5000)):
        p = tmp_path / "x.img"
        p.write_bytes(data)
        assert CG.label_place(str(p)) is None and not CG.stamp(str(p), rec())


def test_a_card_under_two_names_is_left_alone(tmp_path):
    p = card(tmp_path / "a.raw")
    try:
        os.link(p, str(tmp_path / "b.raw"))
    except OSError:
        pytest.skip("no hard links here")
    assert not CG.stamp(p, rec())


def test_long_details_still_fit(tmp_path):
    p = card(tmp_path / "a.raw")
    words = " ".join(hashlib.md5(str(i).encode()).hexdigest()[:7] for i in range(200))
    assert CG.stamp(p, rec(about=words[:600], base=words[:120]), CG.make_picture(picture()))
    got = CG.read_label(p)
    assert got["title"] == "Night Shift" and got["page"] == rec()["page"]
    assert got["base"] == words[:120].strip() and os.path.getsize(p) == 65 * 512 + 1024


def test_a_damaged_label_is_not_read(tmp_path):
    p = card(tmp_path / "a.raw")
    CG.stamp(p, rec())
    with open(p, "r+b") as f:
        f.seek(-1024 + 60, 2)
        f.write(b"\xff\x00\xff")
    assert CG.read_label(p) is None
    assert CG.stamp(p, rec()) and CG.read_label(p)["title"] == "Night Shift"


# ---- the file -----------------------------------------------------------------------------------
def test_a_file_goes_there_and_back(tmp_path):
    p = str(tmp_path / "g.padgame")
    pic = CG.make_picture(picture())
    CG.write_file(p, dict(rec(), image=r"C:\Users\someone\secret.raw", mine=True), pic)
    got, back = CG.read_file(p)
    assert got == CG.clean(rec()) and back.startswith(b"\xff\xd8")
    raw = zipfile.ZipFile(p).read("game.json")
    assert b"secret" not in raw and b"mine" not in raw


def test_bad_files_are_refused_in_plain_words(tmp_path):
    p = tmp_path / "g.padgame"
    p.write_bytes(b"not a zip")
    with pytest.raises(CG.GameError, match="could not read"):
        CG.read_file(str(p))
    for raw, why in (({"format": 99}, "newer version"), ({"id": "x"}, "no id"),
                     (rec(title=" "), "title and a creator")):
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("game.json", json.dumps(raw))
        with pytest.raises(CG.GameError, match=why):
            CG.read_file(str(p))
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:        # a zip bomb
        z.writestr("game.json", " " * (CG.MAX_JSON + 1))
    with pytest.raises(CG.GameError, match="too large"):
        CG.read_file(str(p))


def test_a_strangers_text_is_one_plain_line():
    got = CG.clean(rec(title="A\n\x1b[31mB\u202e" + "x" * 200, page="javascript:alert(1)"))
    assert "\n" not in got["title"] and "\x1b" not in got["title"] and "\u202e" not in got["title"]
    assert len(got["title"]) <= 80 and got["page"] == ""


@pytest.mark.parametrize("url, ok", [
    ("", True), ("https://pinside.com/pinball/forum/topic/x", True),
    ("https://discord.com/channels/1/2/3", True), ("https://example.com/my-game", True),
    ("http://example.com/x", False), ("file:///C:/x", False), ("https://user@example.com/", False),
    ("https://127.0.0.1/x", False), ("https://localhost/x", False), ("https://example.com:81/", False),
    ("https://example.com/card.raw", False), ("https://example.com/card.7z?x=1", False),
    ("https://drive.google.com" + "/file/d/abc/view", False), ("https://www.mediafire.com/x", False),
    ("https://github.com/a/b/releases/download/1/x", False), ("https://exa mple.com/", False)])
def test_a_page_is_a_page(url, ok):
    assert (CG.page_refusal(url) == "") is ok


# ---- receiving ----------------------------------------------------------------------------------
def test_an_image_is_recognized_by_label_or_by_the_file_beside_it(tmp_path):
    p = card(tmp_path / "a.raw")
    assert CG.look(p) is None and CG.look("") is None
    pic = CG.make_picture(picture())
    CG.stamp(p, rec(), pic)
    got, none = CG.look(p)
    assert got["title"] == "Night Shift" and none == b"" and got["dots"]
    CG.write_file(CG.beside(p), rec(), pic)
    got, with_pic = CG.look(p)
    assert with_pic and got["dots"]
    CG.write_file(CG.beside(p), rec(id="other-00000000", title="Other"), pic)
    assert CG.look(p)[0]["title"] == "Night Shift"      # another game's file does not rename it
    plain = card(tmp_path / "b.raw", tail=0)
    CG.write_file(CG.beside(plain), rec(), pic)
    assert CG.look(plain)[0]["title"] == "Night Shift"  # an image with no room for a label


def test_the_shelf(tmp_path):
    s = CG.Shelf()
    pic = CG.make_picture(picture())
    assert s.put(rec(), pic, image="a.raw", asked=False) == "new"
    assert s.put(rec(), None, asked=False) == "same"
    assert s.picture_path(rec()["id"])
    assert s.put(rec(version="1.3", about="New…"), None) == "updated"
    assert s.get(rec()["id"])["about"] == rec()["about"]        # the label's cut text does not win
    assert s.remove(rec()["id"]) and not s.games() and not s.picture_path(rec()["id"])
    assert s.put(rec(), None, asked=False) == ""                # taken off: stays off by itself
    assert s.put(rec(), None) == "new"                          # ... until it is asked for


def test_a_strangers_file_does_not_change_a_game_of_mine():
    s = CG.Shelf()
    s.put(rec(), mine=True)
    assert s.put(rec(title="Hijacked", page="https://example.com/x")) == "same"
    assert s.get(rec()["id"])["title"] == "Night Shift"


def test_a_registered_project_labels_its_builds(tmp_path):
    proj, out = tmp_path / "proj", card(tmp_path / "out.raw")
    proj.mkdir()
    assert CG.label_build(str(proj), out) is None
    CG.write_file(str(proj / CG.PROJECT_FILE), rec(), CG.make_picture(picture()))
    got, pic, inside = CG.label_build(str(proj), out)
    assert inside and pic and CG.read_label(out)["id"] == got["id"] and os.path.isfile(CG.beside(out))
    # another project, made from that image: its build is not that game any more
    other = tmp_path / "remix"
    other.mkdir()
    assert CG.label_build(str(other), out) is None and CG.read_label(out) is None


# ---- the public list ----------------------------------------------------------------------------
def test_the_public_list_takes_whole_entries_with_a_page():
    base = "https://raw.githubusercontent.com/%s/main/modlibrary/index.json" % config.GITHUB_REPO
    good, bad = CG.parse_list({"games": [
        rec(), rec(), rec(id="no-page-00000000", page=""), rec(id="dl-000000000", page="https://e.com/a.zip"),
        rec(id="no-base-00000000", base=""), "x"]}, base)
    assert [g["id"] for g in good] == [rec()["id"]] and len(bad) == 5
    assert CG.parse_list({"packs": []}) == ([], []) == CG.parse_list(None)
    assert ML.parse_index({"format": 1, "packs": []}, base) == ([], [])


def test_the_post_names_the_game_and_its_page():
    text = CG.post_text(rec(), "Stern")
    assert "**Night Shift** v1.2 by Example Creator" in text and rec()["page"] in text
    assert "For: Stern Example Game Pro" in text


# ---- the page -----------------------------------------------------------------------------------
def _until(w, ok, timeout=8.0):
    import time
    end = time.time() + timeout
    while time.time() < end and not ok():
        w.drain()
        time.sleep(0.05)
    return ok()


def _page(w):
    return w.state("shellx")["games"]


@pytest.fixture
def no_web(monkeypatch):
    monkeypatch.setattr(ML, "due", lambda *a, **k: False)


def test_a_received_image_shows_up_by_itself(tmp_path, no_web):
    from tests.webui_harness import web_app
    p = card(tmp_path / "night_shift.raw")
    CG.stamp(p, rec())
    with web_app(tmp_path) as w:
        assert _page(w) == {"open": False, "fresh": 0}
        w.run(w.window.games_look, p)
        assert _until(w, lambda: _page(w)["fresh"] == 1)
        assert w.call("shellx.games_open")
        row, = _page(w)["rows"]
        assert (row["title"], row["creator"], row["mine"], row["here"]) == ("Night Shift", "Example Creator", False, True)
        assert row["dots"] is None or row["dots"]["w"] in (64, 48, 32)
        # one page at a time
        assert w.call("shellx.getting_started_open")
        assert _until(w, lambda: not _page(w)["open"])
        # taken off, it stays off until it is asked for
        assert w.call("shellx.games_open")
        w.answers.append("yes")
        w.call("shellx.games_remove", row["id"])
        assert _until(w, lambda: _page(w)["rows"] == [])
        CG.stamp(p, rec(version="1.3"))
        w.run(w.window.games_look, p)
        w.drain()
        assert _page(w)["rows"] == []
        assert w.run(w.window.games_add_file, p) and len(_page(w)["rows"]) == 1


def test_registering_names_the_image_and_the_projects_builds(tmp_path, no_web):
    from tests.webui_harness import web_app
    p = card(tmp_path / "mine.raw")
    shot = tmp_path / "shot.png"
    shot.write_bytes(picture())
    with web_app(tmp_path) as w:
        form = w.call("shellx.games_form")
        assert form["title"] == form["id"] == "" and not form["in_project"]
        form.update(title="Night Shift", creator="Me", image=p, picture=str(shot), page="http://drive.google.com" + "/x")
        got = w.call("shellx.games_save", form)
        assert not got["ok"] and CG.read_label(p) is None       # a refused link changes nothing
        form["page"] = "https://example.com/night-shift"
        got = w.call("shellx.games_save", form)
        assert got["ok"] and CG.read_label(p)["title"] == "Night Shift"
        assert CG.read_file(CG.beside(p))[0]["creator"] == "Me"
        share = w.call("shellx.games_share", got["id"])
        assert share["file"] == CG.beside(p) and "https://example.com/night-shift" in share["text"]
        # editing it keeps the id and the picture
        form = w.call("shellx.games_form", got["id"])
        form["version"] = "2"
        assert w.call("shellx.games_save", form)["id"] == got["id"]
        assert CG.read_label(p)["version"] == "2" and CG.read_file(CG.beside(p))[1]
        # someone else's image is not taken over
        theirs = card(tmp_path / "theirs.raw")
        CG.stamp(theirs, rec())
        form = dict(w.call("shellx.games_form"), title="Mine now", creator="Me", image=theirs)
        assert not w.call("shellx.games_save", form)["ok"]
        assert CG.read_label(theirs)["title"] == "Night Shift"


def test_a_finished_build_of_a_registered_project_is_named(tmp_path, no_web):
    from tests.webui_harness import web_app
    proj = tmp_path / "proj"
    proj.mkdir()
    CG.write_file(str(proj / CG.PROJECT_FILE), rec(), CG.make_picture(picture()))
    out = card(tmp_path / "build.raw")
    with web_app(tmp_path) as w:
        def build(ok):
            w.app._custom_game_build = (str(proj), out)
            w.app._name_custom_game(ok)
        w.run(build, False)
        assert CG.read_label(out) is None
        w.run(build, True)
        assert CG.read_label(out)["title"] == "Night Shift"
        assert w.app._custom_game_last == (str(proj), out)
        w.run(lambda: w.app._name_custom_game(True))            # a job that built nothing


def test_a_padgame_opened_from_the_desktop_goes_on_the_shelf(tmp_path, no_web):
    from tests.webui_harness import web_app
    f = str(tmp_path / "night.padgame")
    CG.write_file(f, rec(), CG.make_picture(picture()))
    with web_app(tmp_path) as w:
        assert w.run(w.app.open_image, f)
        row, = _page(w)["rows"]
        assert row["picture"] and not row["here"] and not row["mine"]


# ---- the listing script --------------------------------------------------------------------------
def test_listing_a_game_from_its_file(tmp_path):
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
    import mod_library as script
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "index.json").write_text(json.dumps({"format": 1, "packs": []}), encoding="utf-8")
    f = str(tmp_path / "night.padgame")
    CG.write_file(f, rec(), CG.make_picture(picture()))
    args = script.parser().parse_args(["add-game", f, "--added", "2026-12-23"])
    for _again in range(2):
        script.add_game(args, str(lib))
    g, = script.read_index(str(lib))["games"]
    assert g["title"] == "Night Shift" and g["preview"]["url"] == "previews/game-night-shift-0a1b2c3d.jpg"
    assert script.check(str(lib)) == []
    (lib / "previews" / "game-night-shift-0a1b2c3d.jpg").write_bytes(b"x")
    assert script.check(str(lib))
    CG.write_file(f, rec(page=""), b"")
    with pytest.raises(SystemExit):
        script.add_game(args, str(lib))


# ---- the top bar ---------------------------------------------------------------------------------
def test_the_top_bar_keeps_the_quiet_buttons_to_an_icon_with_a_name():
    """David: "it feels far too cluttered". Then: ""My Machines" never collapses and the top bar feels too tall".
    Five buttons are icons whose name slides out; Getting started, which people could not find, keeps its words."""
    static = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pinball_decryptor", "webui", "static")
    with open(os.path.join(static, "js", "shell.js"), encoding="utf-8") as f:
        js = f.read()
    with open(os.path.join(static, "css", "tabs", "shellx.css"), encoding="utf-8") as f:
        css = f.read()
    bar = js[js.index("function TopBar("):js.index("const HINT_KEY")]
    folds = re.findall(r'<\$\{Fold\} icon="(\w+)" side="start" cls="[\w-]+" text="([^"]+)" label="([^"]+)"', bar)
    assert [(i, t) for i, t, _l in folds] == [("flag", "Report a problem"), ("discord", "Discord"), ("paw", "Donate")]
    assert "<${ShowcaseBtn} games=${sx.games} />" in bar and 'icon="shelf" text="Showcase" label="Showcase"' in js
    assert "<span>Getting started</span>" in bar
    # My machines' name stays out only while its panel is open
    assert 'text="My machines" label="My machines"' in bar and "pressed=${machOpen} show=${machOpen}" in bar
    with open(os.path.join(static, "css", "app.css"), encoding="utf-8") as f:
        assert int(re.search(r"\.topbar \{[^}]*?height: (\d+)px", f.read()).group(1)) <= 40
    fold = js[js.index("function Fold("):js.index("function ShowcaseBtn(")]
    assert "aria-label=${label}" in fold and "tip({ head: text" in fold        # said by a screen reader, and by the tooltip
    # it opens for the keyboard as for the mouse, and only where the bar has room for the name
    assert re.search(r'\.topbar:is\(\[data-room="1"\], \[data-room="2"\]\) \.sx-fold:is\(:hover, :focus-visible\) \.sx-fold-name', css)
    # the bar is measured right after it changes a width: a width that took its time made it flicker between two sizes
    assert re.search(r"\.topbar, \.topbar :where\(:not\(\.sx-fold, \.sx-fold \*\)\) \{ transition-property: color, [^}]*opacity; \}", css)
    # David: "the drop-downs are compacted together": one switcher, its menu's first row the manufacturer's own
    assert bar.count("▾") == 1 and 'class="btn ghost sm sx-proj-btn"' in bar
    menu = js[js.index("function projectMenu(anchor"):js.index("function eraItems(")]
    assert "submenu: eraItems(shell)" in menu and "...projectMenuItems(shell)" in menu and "openShellMenu(anchor, eraItems" not in js
    # PAD-1877: a user never noticed a quiet Donate, so it is the bar's one filled button
    assert re.search(r"\.btn\.sx-don-btn, [^{]*\{ background: var\(--accent\);", css)


def test_the_top_bar_names_can_always_show(tmp_path):
    """David: "always show all the icons expanded in the top bar for users who don't like the subtlety"."""
    from tests.webui_harness import web_app
    with web_app(tmp_path) as w:
        assert w.state("shellx").get("bar_names") is False
        w.call("shellx.top_bar_names", True)
        assert w.state("shellx").get("bar_names") is True and w.app._settings["top_bar_names"] is True
        w.call("shellx.top_bar_names", False)
        assert w.state("shellx").get("bar_names") is False
    static = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pinball_decryptor", "webui", "static")
    with open(os.path.join(static, "js", "shell.js"), encoding="utf-8") as f:
        js = f.read()
    # every icon whose name can slide out is in the list of the ones that stay out
    order = re.search(r"const NAMES_FIRST = \[(.*?)\];", js).group(1)
    folds = set(re.findall(r'<\$\{Fold\}[^>]*? cls="([\w-]+)', js))
    assert len(folds) == 5 and folds == set(re.findall(r'"\.([\w-]+)"', order))
