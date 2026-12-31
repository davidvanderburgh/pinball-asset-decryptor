"""One picture behind the whole boot menu (PAD-2788): the picture tool crops it, every card
maker writes it into images.conf and reads it back, and the tab asks for it and keeps it.
"""
import importlib
import json
import os
import sys
from dataclasses import replace

import pytest

from pinball_decryptor.webui import multiboot_core as mt
from tests.test_multiboot_tab import _form
from tests.test_webui_multiboot import (_add, _no_tools, _raw, _st)      # noqa: F401
from tests.webui_harness import web_app

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
sys.path.insert(0, os.path.join(TOOLS, "spike2_emu"))
import mkmulticard as mkc                                                # noqa: E402
import selectmedia as sm                                                 # noqa: E402

Image = pytest.importorskip("PIL.Image")


def _pic(path, size=(400, 400)):
    im = Image.new("RGB", size, (200, 40, 60))
    im.paste((20, 220, 40), (0, 0, size[0], size[1] // 10))       # a top edge the crop cuts away
    im.save(path)
    return str(path)


def _prepare(out, *extra):
    argv = ["prepare", "--primary", "a.raw", "--extra", "b.raw", "--out", str(out), "--visual-only",
            "--art", "none", "--anim", "none"] + list(extra)
    assert sm.main(argv) == 0
    with open(out / "media.json") as f:
        return json.load(f)


# ------------------------------------------------------------ the picture tool
def test_it_is_cropped_to_the_screen_and_swept_when_dropped(tmp_path):
    out, pic = tmp_path / "set", _pic(tmp_path / "p.png")
    man = _prepare(out, "--backdrop", pic)
    assert man["backdrop"] == "backdrop.png" and man["backdrop_source"].endswith("p.png")
    im = Image.open(out / "backdrop.png").convert("RGB")
    assert im.size == (1920, 1080)
    assert im.getpixel((0, 0)) == im.getpixel((1919, 1079)) == (200, 40, 60)     # covered, not squeezed
    _prepare(out, "--backdrop", pic, "--backdrop-size", "1360x768")
    assert Image.open(out / "backdrop.png").size == (1360, 768)
    # a card's own copy, made again from itself
    own = _prepare(out, "--backdrop", str(out / "backdrop.png"))
    assert own["backdrop"] == "backdrop.png" and own["backdrop_source"] is None
    assert Image.open(out / "backdrop.png").size == (1920, 1080)
    man = _prepare(out)
    assert "backdrop" not in man and not (out / "backdrop.png").exists()


def test_a_missing_picture_is_refused(tmp_path):
    with pytest.raises((SystemExit, sm.Refused, AssertionError)):
        _prepare(tmp_path / "set", "--backdrop", str(tmp_path / "gone.png"))


# ------------------------------------------------------------ the card makers
MAKERS = [("bof_emu", "mkbofmulti"), ("dp_emu", "mkdpmulti"), ("jjp_emu", "mkjjpmulti"),
          ("spike3_emu", "mks3multi"), ("spooky_emu", "mkspkmulti"),
          ("ap_emu", "mkapmulti"), ("pbio_emu", "mkpbmulti")]


@pytest.mark.parametrize("folder,mod", MAKERS)
def test_every_maker_passes_it_on(folder, mod, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(TOOLS, folder))
    maker = importlib.import_module(mod)
    seen = []
    monkeypatch.setattr(sm, "main", lambda argv: seen.append(argv) or 0)
    a, b, pic = _raw(tmp_path, "a.raw"), _raw(tmp_path, "b.raw"), _pic(tmp_path / "p.png")
    argv = ["media", "--primary", a, "--extra", b, "--out", str(tmp_path / "set"),
            "--art", "0=none", "--art", "1=none", "--backdrop", pic]
    assert not maker.main(argv)
    assert seen[0][seen[0].index("--backdrop") + 1] == pic
    maker.main(argv[:-2])
    assert "--backdrop" not in seen[1]


def test_the_stern_list_round_trips():
    rows = ["p3", "p7"], ["A", "B"], ["a", "b"]
    plain = mkc.render_images_conf(*rows)
    assert "backdrop" not in plain
    text = mkc.render_images_conf(*rows, backdrop="backdrop.png")
    conf = mkc.parse_images_conf(text)
    assert conf["backdrop"] == "backdrop.png" and "backdrop.png" in mkc.conf_media_names(conf)
    assert mkc.parse_images_conf(plain)["backdrop"] is None
    with pytest.raises(mkc.Refused):
        mkc.render_images_conf(*rows, backdrop="../x.png")


# ------------------------------------------------------------ the tab's form
@pytest.mark.parametrize("platform,sized", [("stern", True), ("s3", False), ("jjp", False), ("bof", False),
                                            ("dp", False), ("spooky", False), ("ap", False), ("pb", False)])
def test_the_form_asks_for_it(platform, sized, tmp_path):
    form = replace(_form(tmp_path, 2), platform=platform)
    before = mt.media_fingerprint(form), mt.preview_fingerprint(form)
    for visual in (True, False):
        assert "--backdrop" not in mt.prepare_args(form, "/m", visual_only=visual)
    assert "backdrop" not in mt.write_preview_conf(form)
    form.backdrop = _pic(tmp_path / "p.png")
    for visual in (True, False):
        args = mt.prepare_args(form, "/m", visual_only=visual)
        assert args[args.index("--backdrop") + 1] == mt.wsl(form.backdrop)
        assert ("--backdrop-size" in args) is sized
    assert "\nbackdrop=backdrop.png\n" in mt.write_preview_conf(form)
    after = mt.media_fingerprint(form), mt.preview_fingerprint(form)
    form.backdrop = _pic(tmp_path / "q.png")
    assert len({*before, *after, mt.media_fingerprint(form), mt.preview_fingerprint(form)}) == 6
    assert form.backdrop in mt.media_source_paths(form)
    assert "background q.png" in mt.menu_summary(form)


def test_a_menu_with_nothing_else_still_wants_its_media(tmp_path):
    form = _form(tmp_path, 2)
    for r in form.images:
        r.art = r.anim = r.music = "none"
    form.sound_move = form.sound_confirm = "none"
    assert not mt.form_wants_media(form)
    form.backdrop = _pic(tmp_path / "p.png")
    assert mt.form_wants_media(form)


def test_a_file_that_is_gone_is_named(tmp_path):
    form = _form(tmp_path, 2)
    form.backdrop = str(tmp_path / "gone.png")
    errs = mt.media_file_errors(mt.validate_form(form))
    assert [e for e in errs if e.startswith("The background picture file was not found: ")]
    form.backdrop = '"%s"' % _pic(tmp_path / "p.png")
    assert not [e for e in mt.validate_form(form) if "background" in e]
    form.backdrop = ""
    assert not [e for e in mt.validate_form(form) if "background" in e]


def test_a_change_of_it_is_one_the_card_can_take_in_place(tmp_path):
    a = _form(tmp_path, 2)
    b = replace(a, backdrop=_pic(tmp_path / "p.png"))
    menu, rebuild = mt.diff_forms(a, b)
    assert "background picture" in menu and not rebuild
    assert "background picture" in mt.MEDIA_FIELDS and "background picture" in mt.MENU_FIELD_ORDER
    assert mt.diff_forms(b, replace(b)) == mt.diff_forms(a, replace(a))


def test_a_card_read_back(tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    pic = _pic(tmp_path / "p.png")
    _pic(media / "backdrop.png")
    back = lambda **k: mt.backdrop_from_card(k, str(media))                # noqa: E731
    assert back() == back(backdrop=None) == ""
    assert back(backdrop="backdrop.png", backdrop_source=pic) == mt.host_path(pic)
    assert back(backdrop="backdrop.png", media={"backdrop_source": pic}) == mt.host_path(pic)
    # made on another computer, or not written down: the card's own copy
    own = str(media / "backdrop.png")
    assert back(backdrop="backdrop.png", backdrop_source="/mnt/g/away/x.png") == own
    assert back(backdrop="backdrop.png") == own


def test_a_saved_form_keeps_it():
    assert mt.menu_from_state({})["backdrop"] == ""
    assert mt.menu_from_state({"backdrop": "C:/p.png"}, resolve=lambda p: p.upper())["backdrop"] == "C:/P.PNG"
    old, new = {"images": [], "menu": {"move": "auto"}}, {"images": [], "menu": {"move": "auto", "backdrop": ""}}
    assert mt._state_edits(old) == mt._state_edits(new)
    new["menu"]["backdrop"] = "p.png"
    assert mt._state_edits(old) != mt._state_edits(new)


@pytest.mark.parametrize("script,binary", [
    ("spike3_emu/ensures3select.sh", "s3preview"), ("dp_emu/ensuredpselect.sh", "dpselect"),
    ("bof_emu/ensurebofselect.sh", "bofselect"), ("spooky_emu/ensurespkselect.sh", "spkselect"),
    ("ap_emu/ensureapselect.sh", "dpselect"), ("pbio_emu/ensurepbselect.sh", "dpselect")])
def test_the_preview_replaces_a_menu_from_before_it(script, binary):
    with open(os.path.join(TOOLS, script), encoding="utf-8") as f:
        assert 'grep -q -e "backdrop: " "$SEL/%s" || stale=1' % binary in f.read()
    with open(os.path.join(TOOLS, "spike2_emu", "codeselect", "codeselect.c"), encoding="utf-8") as f:
        assert '"backdrop: ' in f.read()


# ------------------------------------------------------------ the page
def test_the_row_in_menu_settings(tmp_path, monkeypatch):
    from pinball_decryptor.webui import multiboot_panel as mbp
    pic = _pic(tmp_path / "p.png")
    with web_app(tmp_path, mfr="stern") as w:
        for name in ("a_pro-1_59_0.Release.8G.sdcard.raw", "b_pro-1_59_0.Other.8G.sdcard.raw"):
            _add(w, _raw(tmp_path, name))
        panel = w.window._multiboot_panel
        w.call("multiboot.menu_settings")
        s = _st(w)
        assert s["md"]["backdrop_ok"] is True and s["backdrop"] == ""
        monkeypatch.setattr(mbp._FILEDIALOG, "askopenfilename", lambda **k: pic, raising=False)
        w.call("multiboot.backdrop_browse")
        assert _st(w)["backdrop"] == pic and panel.form().backdrop == pic
        w.call("multiboot.menu_cancel")
        assert panel.form().backdrop == ""
        w.call("multiboot.menu_settings")
        w.call("ui.set", "multiboot", "backdrop", pic)
        w.call("multiboot.menu_ok")
        assert panel.form().backdrop == pic and panel.state()["menu"]["backdrop"] == pic
        doc = json.loads(json.dumps(panel.state()))
        panel._backdrop_var.set("")
        panel.restore_state(doc)
        assert panel.form().backdrop == pic
