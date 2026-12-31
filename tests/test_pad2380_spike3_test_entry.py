"""PAD-2380: a TEST CARD entry in the menu of a Spike 3 multi-boot card (tools/spike3_emu/mks3multi.py and the
Multi-boot tab), the parts that need no root and no card."""
import importlib.util
import os
from types import SimpleNamespace

import pytest

from pathlib import Path

from pinball_decryptor.webui import multiboot_core as mbc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load():
    spec = importlib.util.spec_from_file_location(
        "mks3multi_2380", os.path.join(ROOT, "tools", "spike3_emu", "mks3multi.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mk = _load()
CARDS = [SimpleNamespace(label=lambda: "POKEMON LE 0.87.0", path="/x/a.raw"),
         SimpleNamespace(label=lambda: "POKEMON LE 0.88.0", path="/x/b.raw")]


def _flags(**kw):
    base = dict(conf=None, titles=None, subtitles=None, volume=None, footer=None, footer_own=False, default=0,
                timeout=None, theme=None, color=None, heading=None, text_size=None, counter=None,
                countdown_word=None, test_entry=False, no_test_entry=False)
    base.update(kw)
    return SimpleNamespace(**base)


def _media(tmp_path, *tests):
    files = {}
    tests = [tuple(t.split("|")) for t in tests]
    for name, *_rest in tests:
        (tmp_path / name).write_bytes(b"x" * 1000)
        files[name] = str(tmp_path / name)
    return {"rows": [("", "", "", "")] * 2, "sound_move": None, "sound_confirm": None, "files": {}, "total": 0,
            "tests": tests, "test_files": files, "test_bytes": 1000 * len(files)}


# ---- images.conf ------------------------------------------------------------------------------------------------
def test_the_entry_is_the_last_line_and_no_game():
    text = mk.conf_from_args(_flags(test_entry=True), CARDS, None)
    images = [ln for ln in text.splitlines() if ln.startswith("image=")]
    assert [i.split("|")[0] for i in images] == ["image=img0", "image=img1", "image=testcard"]
    assert "test_dir=/games/pad/padtest" in text.splitlines()
    conf = mk.parse_conf(text)
    # nothing that walks the games may see it: it has no folder of its own
    assert [d for d, _t, _s in conf["images"]] == ["img0", "img1"] and len(conf["media"]) == 2
    assert conf["test_entry"][0] == "TEST CARD"
    assert mk.parse_conf(mk.conf_from_args(_flags(), CARDS, None))["test_entry"] is None


def test_the_entry_is_kept_and_taken_off():
    old = mk.with_test_entry(mk.conf_from_args(_flags(), CARDS, None), True, {"tests": [("a.png", "A"), ("b.mp4", "B")]})
    kept = mk.conf_from_args(_flags(), CARDS, None, old)
    assert mk.parse_conf(kept)["test_entry"] and mk.conf_test_files(kept) == ["a.png", "b.mp4"]
    assert kept.count("test_dir=") == 1 and kept.count("image=testcard|") == 1
    off = mk.conf_from_args(_flags(no_test_entry=True), CARDS, None, old)
    assert "testcard" not in off and "test" not in [ln.split("=")[0] for ln in off.splitlines()]
    assert "test_dir" not in off
    new = mk.conf_from_args(_flags(test_entry=True), CARDS, None, old)
    assert mk.conf_test_files(new) == ["a.png", "b.mp4"]


def test_power_up_can_start_on_the_entry():
    text = mk.conf_from_args(_flags(test_entry=True, default=2), CARDS, None)
    assert "default=2" in text.splitlines()
    with pytest.raises(mk.Refused):
        mk.conf_from_args(_flags(default=2), CARDS, None)


def test_an_editions_card_cannot_have_it():
    text = mk.conf_from_args(_flags(test_entry=True), CARDS, None)
    with pytest.raises(mk.Refused, match="no menu"):
        mk.with_edition(text, "node")


# ---- the files --------------------------------------------------------------------------------------------------
def test_the_files_follow_the_entry(tmp_path):
    pad = tmp_path / "pad"
    pad.mkdir()
    d = pad / mk.TEST_ENTRY_SUBDIR
    src = tmp_path / "src"
    src.mkdir()
    mk._put_test_entry(str(pad), _media(src, "a.png|A", "b.png|B"), True)
    assert sorted(os.listdir(str(d))) == ["a.png", "b.png"]
    mk._put_test_entry(str(pad), None, True)                       # no new media: kept
    assert sorted(os.listdir(str(d))) == ["a.png", "b.png"]
    mk._put_test_entry(str(pad), _media(src, "c.png|C"), True)     # new media: in place of the old
    assert os.listdir(str(d)) == ["c.png"]
    mk._put_test_entry(str(pad), None, False)                      # off: gone
    assert not d.exists()


def test_a_full_card_is_refused():
    with pytest.raises(mk.Refused, match="free"):
        mk.check_test_files_room(500_000_000, 100_000_000)
    mk.check_test_files_room(1000, 100_000_000)
    mk.check_test_files_room(0, 0)


def test_a_media_folder_made_with_tests_is_not_counted_without_the_entry(tmp_path, monkeypatch):
    seen, tests = {}, ["a.png|A|image"]

    def plan(folder, n, tests_apart=False):
        seen.update(apart=tests_apart, screen=mk.mkc.PNG_MAX)
        return _media(tmp_path, tests[0])
    monkeypatch.setattr(mk.mkc, "plan_media", plan)
    was = mk.mkc.PNG_MAX
    off = mk.plan_menu_media("m", 2, False)
    assert off["tests"] == [] and off["test_bytes"] == 0 and not off["test_files"]
    assert mk.plan_menu_media("m", 2, True)["test_bytes"] == 1000
    assert seen == {"apart": True, "screen": mk.SCREEN} and mk.mkc.PNG_MAX == was
    tests[0] = "a.png|A"                                           # no kind: its file would not be copied
    with pytest.raises(mk.Refused, match="kind"):
        mk.plan_menu_media("m", 2, True)


def test_the_media_step_passes_the_test_files_on(tmp_path, monkeypatch):
    import sys
    ran = []
    monkeypatch.setitem(sys.modules, "selectmedia", SimpleNamespace(
        parse_index_spec=lambda spec, n, default: [default] * n, main=lambda argv: ran.append(argv) or 0))
    base = ["media", "--primary", "/a.raw", "--extra", "/b.raw", "--out", str(tmp_path / "m")]
    mk.main(base)
    mk.main(base + ["--test", "/t/a.png|A", "--test", "/t/b.mp4|B", "--screen", "1920x1080"])
    assert "--test" not in ran[0] and "--screen" not in ran[0]
    # PAD-2793: only a pictures-only run leaves the sounds and tests out
    assert not any("--visual-only" in r for r in ran)
    assert ran[1][ran[1].index("--sound-move") + 1] == ran[1][ran[1].index("--sound-confirm") + 1] == "synth"
    assert ran[1].count("--test") == 2 and ran[1][ran[1].index("--screen") + 1] == "1920x1080"


# ---- the Multi-boot tab -----------------------------------------------------------------------------------------
def _form(platform="s3", on=True, **kw):
    form = mbc.MultibootForm(images=[mbc.ImageRow(path="C:/x/a.raw"), mbc.ImageRow(path="C:/x/b.raw")],
                             out="C:/x/out.raw", platform=platform, test_entry=on,
                             test_specs=("--test", "/t/a.png|A") if on else ())
    for k, v in kw.items():
        setattr(form, k, v)
    return form


def test_the_tab_asks_the_spike3_builder_for_it():
    on, off = _form(), _form(on=False)
    for args in (mbc.build_args, lambda f: mbc.inject_args(f, "C:/x/card.raw"),
                 lambda f: mbc.s3_update_args(f, "C:/x/card.raw")):
        assert "--test-entry" in args(on) and "--no-test-entry" not in args(on)
        assert "--no-test-entry" in args(off) and "--test-entry" not in args(off)
    assert "--test-entry" in mbc.plan_args(on) and "--no-test-entry" not in mbc.plan_args(off)
    media = mbc.prepare_args(on, "/m")
    assert media[media.index("--test") + 1] == "/t/a.png|A" and media[media.index("--screen") + 1] == "1920x1080"
    assert "--test" not in mbc.prepare_args(off, "/m")
    assert "--test" not in mbc.prepare_args(on, "/m", visual_only=True)


def test_other_makers_builders_are_not_asked():
    for key in ("jjp", "bof", "spooky", "dp"):
        form = _form(platform=key)
        assert mbc.test_entry_args(form) == [] and mbc.test_entry_media_args(form) == []


def test_the_spike3_entry_leaves_out_clips():
    s3, stern = mbc.S3, mbc.BACKENDS["stern"]
    assert (s3.test_entry, s3.sound, s3.test_clips) == (True, True, False)
    assert (stern.test_entry, stern.sound, stern.test_clips, stern.test_screen) == (True, True, True, "")


def test_the_spike3_test_card_words_say_sounds_play():
    js = Path(mbc.__file__).parent / "static" / "js" / "tabs"
    card = (js / "testcard.js").read_text(encoding="utf-8")
    multi = (js / "multiboot.js").read_text(encoding="utf-8")
    assert "sounds are left off" not in card
    assert "and plays sounds. Layered tests are left off." in card
    assert "pictures, videos, scenes and sounds" in multi
