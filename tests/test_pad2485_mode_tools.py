"""PAD-2485: a mode saved to and loaded from a file, copied to another game, and cut from a film, on every maker's
Modes page but Stern's own (core/mode_files.py, core/film_modes.py, webui/modes_share.py).
"""
import json
import os
import time
import wave
import zipfile

import pytest

from pinball_decryptor.core import audio
from pinball_decryptor.core import film_modes as FM
from pinball_decryptor.core import mode_files as MF
from pinball_decryptor.core import staged_modes, title_modes
from tests.webui_harness import web_app

HOMES = {"jjp_modes": "PAD_JJP_MODES_DIR", "spooky_modes": "PAD_SPOOKY_MODES_DIR", "pb_modes": "PAD_PB_MODES_DIR",
         "bof_modes": "PAD_BOF_MODES_DIR", "ap_modes": "PAD_AP_MODES_DIR", "dp_modes": "PAD_DP_MODES_DIR",
         "cgc_modes": "PAD_CGM_MODES_DIR", "spike1_modes": "PAD_S1M_MODES_DIR", "pedretti_modes": "PAD_PGM_MODES_DIR"}
FILM_MAKERS = ("jjp_modes", "spooky_modes", "pb_modes", "bof_modes", "ap_modes", "dp_modes")


@pytest.fixture(autouse=True)
def _folders(monkeypatch, tmp_path):
    for cap, env in HOMES.items():
        monkeypatch.setenv(env, str(tmp_path / cap))


@pytest.fixture(scope="module")
def ff():
    p = audio.find_ffmpeg()
    if not p:
        pytest.skip("no ffmpeg")
    return p


@pytest.fixture(scope="module")
def film(ff, tmp_path_factory):
    from tests.test_stern_film_cut import make_film
    path = make_film(str(tmp_path_factory.mktemp("film")), ff)
    if not path:
        pytest.skip("this ffmpeg cannot make the synthetic film (lavfi / libx264)")
    return path


def _titles(cap):
    return [t for t in staged_modes.module(cap).titles() if t["can_run"]]


def _home(cap, part=""):
    t = next(t for t in _titles(cap) if part in t["label"])
    h = title_modes.Home(cap, staged_modes.module(cap), t["label"])
    h.mod.title_dir(h.label)
    for fn in h.mod.mode_files(h.label):          # the starter modes: out of the way
        h.mod.delete_mode(h.label, fn)
    return h


def _tone(path):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\x01\x02\x03\x04" * 4410)


def _mode(h, name, **values):
    fn = h.mod.new_mode(h.label, name, "form")
    vals = h.mod.read_mode(h.label, fn)
    vals.update(values)
    h.mod.write_mode(h.label, fn, vals)
    return fn


def _empty(h):
    for fn in h.mod.mode_files(h.label):
        h.mod.delete_mode(h.label, fn)
    for n in os.listdir(h.folder):
        if n.endswith((".wav", ".png")):
            os.unlink(os.path.join(h.folder, n))


@pytest.mark.parametrize("cap", sorted(HOMES))
def test_a_saved_mode_loads_back_the_same(cap, tmp_path):
    h = _home(cap)
    extra = {}
    if FM.media_exts(h.mod, h.mod.load_port(h.label), "sound_file"):
        _tone(os.path.join(h.folder, "tune.wav"))
        extra = {"sound_start": "tune.wav"}
    fn = _mode(h, "Jungle Hunt", **extra)
    was = MF.signature(MF.read_bundle(h.mod, h.folder, fn))
    path = str(tmp_path / "saved.zip")
    assert MF.save_file(h, [fn], path) == 1
    _empty(h)
    opened = MF.open_file(path)
    try:
        assert opened.home.cap == cap and MF.clashes(h, opened) == []
        res = MF.load(h, opened)
    finally:
        opened.close()
    assert not res.skipped and [m["name"] for m in res.modes] == ["Jungle Hunt"]
    assert not res.modes[0]["left"]
    got = res.modes[0]["fn"]
    assert MF.signature(MF.read_bundle(h.mod, h.folder, got)) == was
    if extra:
        assert os.path.getsize(os.path.join(h.folder, h.mod.read_mode(h.label, got)["sound_start"])) > 1000


def test_a_clash_is_kept_skipped_or_replaced_with_a_backup(tmp_path):
    h = _home("spooky_modes", "beetlejuice")
    fn = _mode(h, "Jungle Hunt", seconds="33")
    path = str(tmp_path / "saved.zip")
    MF.save_file(h, [fn], path)

    def load(choice, **kw):
        opened = MF.open_file(path)
        try:
            clash = MF.clashes(h, opened)
            return clash, MF.load(h, opened, {clash[0]["i"]: choice(clash[0])}, **kw)
        finally:
            opened.close()
    clash, _res = load(lambda c: "skip")
    assert clash[0]["same"] is True
    h.mod.write_mode(h.label, fn, dict(h.mod.read_mode(h.label, fn), seconds="44"))
    clash, res = load(lambda c: "skip")
    assert clash[0]["same"] is False and not res.modes and h.mod.read_mode(h.label, fn)["seconds"] == "44"
    _clash, res = load(lambda c: "copy")
    names = {h.mod.read_mode(h.label, f)["name"]: h.mod.read_mode(h.label, f)["seconds"] for f in h.mod.mode_files(h.label)}
    assert len(names) == 2 and names["Jungle Hunt"] == "44" and set(names.values()) == {"33", "44"}
    _clash, res = load(lambda c: c["fn"], keep_backup=True)
    assert h.mod.read_mode(h.label, fn)["seconds"] == "33"
    # the backup is a modes file of its own, with what was there
    back = MF.open_file(res.backup)
    try:
        assert any(b.values.get("seconds") == "44" for b in back.bundles)
    finally:
        back.close()


def test_files_that_are_not_modes_are_refused_in_words(tmp_path):
    from pinball_decryptor.plugins.stern import mode_project  # noqa: F401 - the Stern side is there to be confused with
    text = tmp_path / "a.zip"
    text.write_text("hello")
    with pytest.raises(ValueError):
        MF.open_file(str(text))
    other = tmp_path / "b.zip"
    with zipfile.ZipFile(other, "w") as z:
        z.writestr("readme.txt", "hello")
    with pytest.raises(ValueError, match="not a modes file"):
        MF.open_file(str(other))
    h = _home("pb_modes")
    good = tmp_path / "good.zip"
    MF.save_file(h, [_mode(h, "One")], str(good))
    with zipfile.ZipFile(good) as z:
        rec, rest = json.loads(z.read(MF.MANIFEST)), {n: z.read(n) for n in z.namelist() if n != MF.MANIFEST}
    for change, words in (({"format": 99}, "newer version"), ({"maker": "nobody"}, "does not know")):
        bad = tmp_path / "bad.zip"
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr(MF.MANIFEST, json.dumps(dict(rec, **change)))
            for n, b in rest.items():
                z.writestr(n, b)
        with pytest.raises(ValueError, match=words):
            MF.open_file(str(bad))


def test_a_file_can_write_nowhere_but_its_own_folder(tmp_path):
    h = _home("pb_modes")
    good, bad = tmp_path / "good.zip", tmp_path / "bad.zip"
    MF.save_file(h, [_mode(h, "One")], str(good))
    with zipfile.ZipFile(good) as z, zipfile.ZipFile(bad, "w") as out:
        for n in z.namelist():
            out.writestr(n, z.read(n))
        out.writestr("../../escaped.txt", "x")
        out.writestr("C:/escaped.txt", "x")
    before = set(tmp_path.rglob("escaped.txt"))
    try:
        opened = MF.open_file(str(bad))
    except ValueError:
        pass
    else:
        MF.load(h, opened, {c["i"]: "copy" for c in MF.clashes(h, opened)})
        opened.close()
    assert set(tmp_path.rglob("escaped.txt")) == before == set()


def test_a_copy_leaves_out_what_the_other_game_lacks_and_says_so(tmp_path):
    src, dst = _home("ap_modes"), _home("dp_modes")
    port = src.mod.load_port(src.label)
    other = set(dst.mod.load_port(dst.label)["switches"])
    only = next(s for s in port["switches"] if s not in other)
    fn = _mode(src, "Jungle Hunt", start=only, seconds="25")
    res = MF.copy_to(src, dst, fn)
    m = res.modes[0]
    got = dst.mod.read_mode(dst.label, m["fn"])
    assert got["name"] == "Jungle Hunt" and got["seconds"] == "25"
    assert only not in got.get("start", "") and any(only in line for line in m["left"])
    assert src.mod.read_mode(src.label, fn)["start"] == only          # the mode here is as it was


def test_a_copy_converts_a_clip_for_the_other_game(film, ff, tmp_path):
    src, dst = _home("spooky_modes", "beetlejuice"), _home("spooky_modes", "tera")
    exts = [FM.media_exts(x.mod, x.mod.load_port(x.label), "video_file")[0] for x in (src, dst)]
    assert exts[0] != exts[1]
    from pinball_decryptor.plugins.stern import film_cut as FC
    clip = "clip." + exts[0]
    FC.cut_clip(film, 0, 1, os.path.join(src.folder, clip), ff, size=(320, 180), encode=FM.encode(exts[0], ff))
    fn = _mode(src, "Jungle Hunt", video=clip)
    res = MF.copy_to(src, dst, fn, ffmpeg=lambda: ff)
    video = dst.mod.read_mode(dst.label, res.modes[0]["fn"])["video"]
    assert video.endswith("." + exts[1])
    with open(os.path.join(dst.folder, video), "rb") as f:
        assert f.read(4) == {"ogv": b"OggS", "webm": b"\x1aE\xdf\xa3"}[exts[1]]


def test_blocks_do_not_go_where_no_blocks_play():
    src = _home("spooky_modes", "beetlejuice")
    fn = src.mod.new_mode(src.label, "Built", "blocks")
    with pytest.raises(ValueError, match="made of blocks"):
        MF.copy_to(src, _home("cgc_modes"), fn)


@pytest.mark.parametrize("cap", FILM_MAKERS)
def test_every_title_says_what_it_takes_of_a_film(cap):
    mod = staged_modes.module(cap)
    for t in _titles(cap):
        port = mod.load_port(t["label"])
        takes = FM.takes(mod, port)
        assert set(takes) == {"clip", "sound", "still"}
        for take, got in takes.items():
            assert bool(got["ok"]) != bool(got["why"]), (t["label"], take, got)
        assert FM.moments(mod, port) or not takes["sound"]["ok"]


def test_the_makers_with_nothing_to_show_have_no_film_cut():
    from pinball_decryptor.core import registry
    registry.load_plugins()
    seen = {}
    for mfr in registry.all_manufacturers():
        for era in [e[0] for e in getattr(mfr, "eras", None) or ()] or [""]:
            if hasattr(mfr, "set_era"):
                mfr.set_era(era)
            cap = staged_modes.capability(mfr)
            if cap:
                seen[cap] = (FM.offered(mfr), MF.offered(mfr))
        if hasattr(mfr, "set_era"):
            mfr.set_era("")
    for cap, (cut, files) in seen.items():
        assert files and cut == (cap in FILM_MAKERS), cap
    assert {"jjp_modes", "pb_modes"} <= set(seen)


# ---------------------------------------------------------------------- the page
def _wait(w, cond, timeout=60.0):
    end = time.time() + timeout
    while time.time() < end:
        w.drain()
        if cond():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def page(tmp_path, monkeypatch):
    from pinball_decryptor.core import preview
    from pinball_decryptor.webui import compat, theme
    monkeypatch.setattr(preview, "enabled", lambda feature: feature == "modes")
    monkeypatch.setattr(theme, "detect_system_theme", lambda: "light")
    with web_app(tmp_path, mfr="pb") as w:
        if "pb" not in {m.key for m in w.window.manufacturers}:
            pytest.skip("no Pinball Brothers plugin")
        svc = w.window.service("modes")
        w.call("ui.select_tab", "modes")
        label = _titles("pb_modes")[0]["label"]
        monkeypatch.setattr(staged_modes.module("pb_modes"), "label_for_card", lambda *a, **k: label)
        stock = tmp_path / "stock.upd"
        stock.write_bytes(b"x")
        w.run(lambda: w.window.extract_input_var.set(str(stock)))
        w.drain()
        w.run(svc.pb_refresh)
        assert w.state("modes")["pb"]["label"] == label
        for fn in [m["file"] for m in w.state("modes")["pb"]["modes"]]:
            staged_modes.module("pb_modes").delete_mode(label, fn)
        w.run(svc.pb_refresh)
        w.call("modes.pb_new", "Jungle Hunt", "form")
        w.drain()
        w.dialogs = compat
        yield w, svc


def _pb(w):
    return w.state("modes")["pb"]


def test_the_page_saves_and_loads(page, tmp_path, monkeypatch):
    w, _svc = page
    path = str(tmp_path / "out")
    monkeypatch.setattr(w.window, "ask_save", lambda *a, **k: path)
    assert w.call("modes.pb_save_file", "this") == path + ".zip"
    was = _pb(w)["form"]["seconds"]
    w.call("modes.pb_set", "seconds", "61")
    asked = []
    monkeypatch.setattr(w.window, "ask_open", lambda *a, **k: path + ".zip")
    monkeypatch.setattr(w.window, "ask_conflicts", lambda *a, **k: asked.append(a) or ("copies", set(), False))
    w.call("modes.pb_load_file")
    assert _wait(w, lambda: (w.state("modes").get("share") or {}).get("result"))
    assert len(asked) == 1 and len(_pb(w)["modes"]) == 2
    assert "added" in w.state("modes")["share"]["result"]["head"]
    w.call("modes.pb_share_close")
    w.drain()
    assert not w.state("modes").get("share")
    # with the mode here as it was saved, the file's is one here already: nothing is asked and nothing added
    w.call("modes.pb_open", "1_jungle_hunt.mode")
    w.call("modes.pb_set", "seconds", was)
    w.call("modes.pb_load_file")
    assert _wait(w, lambda: (w.state("modes").get("share") or {}).get("result"))
    assert len(asked) == 1 and len(_pb(w)["modes"]) == 2


def test_the_page_copies_to_another_makers_game(page):
    w, _svc = page
    w.call("modes.pb_copy_open")
    w.drain()
    games = w.state("modes")["share"]["copy"]["games"]
    there = next(g for g in games if g["value"].startswith("ap_modes/"))
    assert there["group"] == "American Pinball"
    w.call("modes.pb_copy_to", there["value"])
    assert _wait(w, lambda: (w.state("modes").get("share") or {}).get("result"))
    r = w.state("modes")["share"]["result"]
    assert not r.get("bad") and "copied" in r["head"]
    mod, label = staged_modes.module("ap_modes"), there["value"].split("/", 1)[1]
    assert "Jungle Hunt" in [mod.read_mode(label, f).get("name") for f in mod.mode_files(label)]


def test_the_page_cuts_a_clip_a_sound_and_a_picture(page, film):
    w, _svc = page
    assert _pb(w)["film"]["any"]
    w.call("modes.pb_film_open", "clip")
    w.drain()
    state = w.state("modes")["film"]
    assert state["take_clip"] and not state["take_sound"] and state["options"]["takes"]["clip"]["ok"]
    fields = {"film": film, "start": "0:00", "length": "1", "crop": "fill", "take_clip": True, "take_sound": True,
              "take_still": True, "sound_same": True, "sound_start": "", "sound_length": "", "still_at": "",
              "moment": "sound_complete"}
    w.call("modes.film_cut", fields)
    assert _wait(w, lambda: not w.state("modes").get("film")), w.state("modes")["film"]["status"]
    form = _pb(w)["form"]
    folder = _pb(w)["folder"]
    first = [form["video"], form["sound_complete"], form["picture"]]
    assert all(n.startswith("filmcut_") and os.path.getsize(os.path.join(folder, n)) > 100 for n in first), first
    # cut again: the dialog opens on the film last used, and the first clip is cleared away
    w.call("modes.pb_film_open", "clip")
    w.drain()
    assert w.state("modes")["film"]["film"] == film
    w.call("modes.film_cut", dict(fields, take_sound=False, take_still=False))
    assert _wait(w, lambda: not w.state("modes").get("film"))
    assert _pb(w)["form"]["video"] != first[0]
    assert not os.path.exists(os.path.join(folder, first[0])) and os.path.exists(os.path.join(folder, first[1]))


def test_a_looped_video_starts_again_on_an_old_godot():
    """Godot 4.1 (Looney Tunes) goes blank after a looped .ogv's end: the runtime restarts it with a fresh stream."""
    gd = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spooky_emu", "modes", "godot", "pad_modes.gd"),
              encoding="utf-8").read()
    assert 'elif m["video_loop"]:' in gd
    assert "vp.finished.connect(_video_again.bind(vp))" in gd
    body = gd.split("func _video_again(", 1)[1].split("\nfunc ", 1)[0].split("\nstatic func ", 1)[0]
    assert "VideoStreamTheora.new()" in body and body.index("vp.stream = v") < body.index("vp.play()")
