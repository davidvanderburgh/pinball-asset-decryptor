"""PAD-2342: the share reel, one short video of a retheme.

The promise tested most: nothing the user did not replace is shown or heard as theirs.
"""

import hashlib
import json
import os
import subprocess
import types
import wave

import numpy as np
import pytest

from pinball_decryptor.core import asset_origin, checksums, registry, retheme_map as RM, share_reel as S, staged_changes
from pinball_decryptor.core.audio import find_ffmpeg
from tests.test_origin_columns import _set_project, _wait
from tests.webui_harness import web_app

pytestmark = pytest.mark.skipif(not find_ffmpeg(), reason="needs ffmpeg")

COLOURS = {"red": (220, 40, 40), "green": (40, 200, 60), "blue": (60, 80, 230), "yellow": (230, 220, 40),
           "black": (0, 0, 0)}


@pytest.fixture(scope="session")
def clips(tmp_path_factory):
    """One 2.5 s clip of each colour, with a tone of its own."""
    root = tmp_path_factory.mktemp("reel-clips")
    jobs = []
    for i, c in enumerate(COLOURS):
        jobs.append(subprocess.Popen(
            [find_ffmpeg(), "-y", "-v", "error", "-f", "lavfi", "-i",
             "color=0x%02x%02x%02x:s=160x90:r=15:d=2.5" % COLOURS[c],
             "-f", "lavfi", "-i", "sine=%d:d=2.5" % (300 + 100 * i), "-pix_fmt", "yuv420p", "-c:v", "libx264",
             "-c:a", "aac", "-shortest", str(root / (c + ".mp4"))], stdin=subprocess.DEVNULL))
    assert [j.wait(60) for j in jobs] == [0] * len(jobs)
    return {c: (root / (c + ".mp4")) for c in COLOURS}


def _sound(path, seconds, freq=440, noise=False, level=0.4):
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(22050 * seconds)
    x = np.random.default_rng(1).uniform(-1, 1, n) if noise else np.sin(np.arange(n) * 2 * np.pi * freq / 22050)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(22050)
        w.writeframes((x * level * 32000).astype("<i2").tobytes())
    return str(path)


def _mfr(key="stern"):
    if not registry.all_manufacturers():
        registry.load_plugins()
    return registry.get_manufacturer(key)


@pytest.fixture
def project(tmp_path, clips):
    """Two clips and two callouts as extracted, nothing replaced."""
    root = tmp_path / "proj"
    (root / "video").mkdir(parents=True)
    (root / "video" / "Intro.mp4").write_bytes(clips["red"].read_bytes())
    (root / "video" / "Outro.mp4").write_bytes(clips["green"].read_bytes())
    _sound(root / "audio" / "idx0001 - CALLOUT GET READY.wav", 1.0, 500)
    _sound(root / "audio" / "idx0002 - CALLOUT JACKPOT.wav", 1.2, 700)
    checksums.generate_checksums(str(root))
    return root


def _plan(root, key="stern", **kw):
    return S.plan(str(root), _mfr(key), **kw)


def _asset(rel, kind, replaced=True):
    return {"key": rel, "rel": rel, "kind": kind, "modes": [], "replaced": replaced, "unused": False, "mark": ""}


def test_an_untouched_project_has_nothing_to_show(project):
    with pytest.raises(S.ReelError):
        _plan(project)


@pytest.mark.parametrize("key", ["stern", "jjp", "pb"])
def test_a_pick_is_shown_beside_the_projects_own_clip(project, clips, key):
    staged_changes.save(str(project), {"video": {"video/Intro.mp4": str(clips["blue"])}})
    reel = _plan(project, key)
    try:
        c, = reel.clips
        assert (c.rel, c.new) == ("video/Intro.mp4", str(clips["blue"]))
        assert os.path.samefile(c.old, project / "video" / "Intro.mp4")
        assert c.old_label == S.BEFORE                  # nothing here says the card was untouched
        assert reel.counts == ["1 clip"] and not reel.callouts and not reel.songs
    finally:
        reel.close()


def test_an_untouched_card_makes_the_other_half_the_original(project, clips, monkeypatch):
    monkeypatch.setattr(asset_origin, "origin_of", lambda info, rel: asset_origin.ORIGINAL)
    staged_changes.save(str(project), {"video": {"video/Intro.mp4": str(clips["blue"])}})
    reel = _plan(project)
    assert [c.old_label for c in reel.clips] == [S.ORIGINAL]


def test_an_edit_in_place_shows_the_kept_original_or_plays_alone(project, clips, monkeypatch):
    slot = project / "video" / "Outro.mp4"
    slot.write_bytes(clips["yellow"].read_bytes())
    reel = _plan(project)
    c, = reel.clips
    assert os.path.samefile(c.new, slot) and not c.old and not c.old_label and reel.no_original == 1
    kept = project / "kept.mp4"                         # the snapshot an apply keeps
    kept.write_bytes(clips["green"].read_bytes())
    monkeypatch.setattr(S.staged_originals, "pristine_path",
                        lambda root, p: str(kept) if p.endswith("Outro.mp4") else p)
    c, = _plan(project).clips
    assert c.old == str(kept) and c.old_label == S.BEFORE
    kept.write_bytes(clips["blue"].read_bytes())        # not what the extract wrote: not called anything
    c, = _plan(project).clips
    assert not c.old and not c.old_label


def test_a_random_take_is_the_new_side(project, clips):
    staged_changes.save(str(project), {"video_variants": {"video/Intro.mp4": [str(clips["yellow"])]}})
    c, = _plan(project).clips
    assert c.new == str(clips["yellow"]) and os.path.samefile(c.old, project / "video" / "Intro.mp4")


def test_a_custom_cards_clip_is_never_called_the_original(project, clips, monkeypatch):
    monkeypatch.setattr(asset_origin, "origin_of", lambda info, rel: asset_origin.CUSTOM)
    assets = [_asset("video/Intro.mp4", RM.CLIPS), _asset("video/Outro.mp4", RM.CLIPS, replaced=False)]
    c, = _plan(project, assets=assets).clips
    assert c.rel == "video/Intro.mp4" and os.path.samefile(c.new, project / "video" / "Intro.mp4") and not c.old
    # the user's own pick over a custom clip: the custom one is still not the game's
    staged_changes.save(str(project), {"video": {"video/Intro.mp4": str(clips["blue"])}})
    c, = _plan(project, assets=assets).clips
    assert c.new == str(clips["blue"]) and not c.old

    def stock(folder, card, rels, out, cancel=None):    # the official card has it
        assert card == "the card" and rels == ["video/Intro.mp4"]
        return {"video/Intro.mp4": str(clips["green"])}
    mfr = _mfr()
    monkeypatch.setattr(type(mfr), "stock_clips", lambda self, *a, **k: stock(*a, **k))
    c, = _plan(project, card="the card", assets=assets).clips
    assert (c.old, c.old_label) == (str(clips["green"]), S.ORIGINAL)


def test_the_same_clip_twice_and_a_copy_of_the_original_are_left_out(project, clips):
    staged_changes.save(str(project), {"video": {"video/Intro.mp4": str(clips["blue"]),
                                                 "video/Outro.mp4": str(clips["blue"])}})
    assert len(_plan(project).clips) == 1
    same = project.parent / "same.mp4"
    same.write_bytes(clips["red"].read_bytes())
    staged_changes.save(str(project), {"video": {"video/Intro.mp4": str(same)}})
    with pytest.raises(S.ReelError):
        _plan(project)


def test_a_dark_clip_is_a_last_resort(project, clips):
    staged_changes.save(str(project), {"video": {"video/Intro.mp4": str(clips["black"]),
                                                 "video/Outro.mp4": str(clips["blue"])}})
    assert _plan(project).clips[0].rel == "video/Outro.mp4"


def test_only_replaced_callouts_and_music_are_heard(project, clips, tmp_path):
    ready, jackpot = "audio/idx0001 - CALLOUT GET READY.wav", "audio/idx0002 - CALLOUT JACKPOT.wav"
    music = "audio/idx0003 - MUSIC MAIN.wav"
    _sound(project / music, 20, 200)
    mine, song = _sound(tmp_path / "mine.wav", 1.5, 300), _sound(tmp_path / "song.wav", 20, 250)
    staged_changes.save(str(project), {"video": {"video/Intro.mp4": str(clips["blue"])},
                                       "audio": {ready: mine, music: song}})
    assets = [_asset("video/Intro.mp4", RM.CLIPS), _asset(ready, RM.CALLOUTS), _asset(jackpot, RM.CALLOUTS, False),
              _asset(music, RM.MUSIC)]
    reel = _plan(project, assets=assets)
    assert [c.path for c in reel.callouts] == [mine] and [s.path for s in reel.songs] == [song]
    assert reel.callouts[0].words == "In place of: CALLOUT GET READY"
    assert reel.counts == ["1 clip", "1 music track", "1 callout"]
    staged_changes.save(str(project), {"video": {"video/Intro.mp4": str(clips["blue"])}})
    reel = _plan(project, assets=[dict(a, replaced=a["kind"] == RM.CLIPS) for a in assets])
    assert not reel.callouts and not reel.songs


def test_a_custom_sound_that_did_not_decode_is_left_out(project, clips, monkeypatch):
    monkeypatch.setattr(asset_origin, "origin_of", lambda info, rel: asset_origin.CUSTOM)
    noise, good = "audio/idx0005 - CALLOUT A.wav", "audio/idx0001 - CALLOUT GET READY.wav"
    _sound(project / noise, 1.0, noise=True)
    reel = _plan(project, assets=[_asset("video/Intro.mp4", RM.CLIPS), _asset(noise, RM.CALLOUTS),
                                  _asset(good, RM.CALLOUTS)])
    assert [(c.rel, c.words) for c in reel.callouts] == [(good, "CALLOUT GET READY")]


def test_music_mode_files_count_as_new_music(project, clips, tmp_path, monkeypatch):
    rel = "audio/idx0001 - CALLOUT GET READY.wav"
    song = _sound(tmp_path / "song.wav", 20, 250)
    staged_changes.save(str(project), {"video": {"video/Intro.mp4": str(clips["blue"])},
                                       "sound_modes": {"names": {"5": "My mix"}, "slots": {rel: {"5": song}}}})
    reel = _plan(project, assets=[_asset("video/Intro.mp4", RM.CLIPS), _asset(rel, RM.MUSIC)])
    assert [s.path for s in reel.songs] == [song]


# ------------------------------------------------------------------------------------------------- the official card
class _Card:
    files = {}

    def __init__(self, path):
        assert path == "card.raw"

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def partitions(self):
        return [types.SimpleNamespace(index=0, browsable=True, size=9), types.SimpleNamespace(index=1, browsable=True, size=99)]

    def list_dir(self, part, path):
        return [types.SimpleNamespace(name=n, is_dir=True) for n in ("etc", "game_pro")]

    def extract_file(self, part, path, out, progress=None):
        assert part == 1
        if path not in self.files:
            raise FileNotFoundError(path)
        with open(out, "wb") as f:
            f.write(self.files[path])


def test_a_card_clip_is_only_taken_when_the_release_table_knows_it(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import explorer, stock_clips, stock_prints
    root = tmp_path / "p"
    (root / "video").mkdir(parents=True)
    (root / "video" / "manifest.txt").write_text(
        "# output\tcard path\tbytes\n" + "".join("%s.mp4\t/game_le/%s.asset\t4\n" % (n, n) for n in "abc"), encoding="utf-8")
    md5 = lambda b: hashlib.md5(b).hexdigest()[:stock_prints.FILE_DIGITS]  # noqa: E731
    release = {"files": {"game_le/%s.asset" % n: [4, md5(n.encode() * 4)] for n in "abc"}}
    monkeypatch.setattr(stock_prints, "project_release", lambda p, table=None: ("game.sidx", release))
    monkeypatch.setattr(explorer, "CardImage", _Card)
    # a: this edition's folder; b: the Pro's folder; c: another custom card's clip
    monkeypatch.setattr(_Card, "files", {"/game_le/a.asset": b"aaaa", "/game_pro/b.asset": b"bbbb", "/game_le/c.asset": b"XXXX"})
    out = tmp_path / "out"
    out.mkdir()
    rels = ["video/%s.mp4" % n for n in "abcd"]
    got = stock_clips.stock_clips(str(root), "card.raw", rels, str(out))
    assert set(got) == {"video/a.mp4", "video/b.mp4"} and len(os.listdir(out)) == 2
    assert open(got["video/b.mp4"], "rb").read() == b"bbbb"
    # no record of the release: only a card known to be official counts
    monkeypatch.setattr(stock_prints, "project_release", lambda p, table=None: (None, None))
    monkeypatch.setattr(stock_prints, "card_print", lambda card, table=None: {"official": False})
    assert stock_clips.stock_clips(str(root), "card.raw", rels, str(out)) == {}


def test_only_a_card_whose_clips_check_out_is_found(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import stock_clips
    root, cards = tmp_path / "p", tmp_path / "cards"
    (root / "video").mkdir(parents=True), cards.mkdir()
    (root / "video" / "manifest.txt").write_text("a.mp4\t/game_le/a.asset\t4\n", encoding="utf-8")
    for n in ("game_le-1_2_0.Release.raw", "game_le-1_10_0.Release.raw", "game_le custom.raw", "other-1.raw", "game_le.txt"):
        (cards / n).write_bytes(b"")
    tried = []
    monkeypatch.setattr(stock_clips, "_wanted", lambda p, rels: ({r: ("x", "y") for r in rels}, {}))
    monkeypatch.setattr(stock_clips, "stock_clips", lambda p, card, rels, out, cancel=None:
                        tried.append(os.path.basename(card)) or ({"a": "b"} if "1_2_0" in card else {}))
    found = stock_clips.find_stock_card(str(root), [str(cards), str(tmp_path / "gone")])
    assert os.path.basename(found) == "game_le-1_2_0.Release.raw"
    assert tried == ["game_le-1_10_0.Release.raw", "game_le-1_2_0.Release.raw"]


def test_makers_that_cannot_read_a_card_say_so(project):
    from pinball_decryptor.plugins.stern.manufacturer import SternManufacturer
    assert _mfr("jjp").find_stock_card(str(project), []) is None
    m = SternManufacturer()
    m.set_era("spike1")
    assert m.find_stock_card(str(project), []) is None and m.stock_clips(str(project), "x", [], "") == {}
    # PAD-2508: a Spike 3 project is looked for as a Spike 2 one is ("" = could, found none)
    m.set_era("spike3")
    assert m.find_stock_card(str(project), []) == ""


# -------------------------------------------------------------------------------------------------------- the video
def _probe(path):
    exe = os.path.join(os.path.dirname(find_ffmpeg()), "ffprobe" + (".exe" if os.name == "nt" else ""))
    out = subprocess.run([exe if os.path.isfile(exe) else "ffprobe", "-v", "error", "-show_streams", "-show_format",
                          "-of", "json", str(path)], stdin=subprocess.DEVNULL, capture_output=True, check=True).stdout
    return json.loads(out)


def _frame(path, at):
    raw = subprocess.run([find_ffmpeg(), "-v", "error", "-ss", str(at), "-i", str(path), "-frames:v", "1", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], stdin=subprocess.DEVNULL, capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(S.HEIGHT, S.WIDTH, 3).astype(int)


def test_the_video_plays_in_a_browser_and_shows_the_two_sides(project, clips, tmp_path, monkeypatch):
    monkeypatch.setattr(S, "CARD", 1.0)
    ready = "audio/idx0001 - CALLOUT GET READY.wav"
    staged_changes.save(str(project), {"video": {"video/Intro.mp4": str(clips["blue"])},
                                       "audio": {ready: _sound(tmp_path / "mine.wav", 1.5, 300)}})
    out, said = tmp_path / "reel.mp4", []
    before = sorted(os.listdir(project))
    reel = S.make(str(project), _mfr(), str(out), "My ゴジラ retheme", assets=[
        _asset("video/Intro.mp4", RM.CLIPS), _asset(ready, RM.CALLOUTS)], progress=lambda f, t: said.append(f))
    got = _probe(out)
    v, a = [next(s for s in got["streams"] if s["codec_type"] == k) for k in ("video", "audio")]
    assert (v["codec_name"], v["pix_fmt"], v["width"], v["height"]) == ("h264", "yuv420p", S.WIDTH, S.HEIGHT)
    assert a["codec_name"] == "aac"
    assert abs(float(got["format"]["duration"]) - reel.seconds) < 0.15
    head = out.read_bytes()
    assert 0 < head.index(b"moov") < head.index(b"mdat")            # plays while it loads
    mid = _frame(out, 1.0 + reel.clips[0].seconds / 2)
    left, right = mid[330, 300], mid[330, 960]
    assert left[0] > 150 > left[2] and right[2] > 150 > right[0]    # red is the game's, blue is new
    assert said == sorted(said) and said[-1] == 1.0
    assert sorted(os.listdir(tmp_path)) == ["mine.wav", "proj", "reel.mp4"] and sorted(os.listdir(project)) == before
    sound = S.decode(str(out))
    assert S._rms(sound[int(1.2 * S.RATE):int(3 * S.RATE)]) > 0.02  # the new clip's own sound, there being no music


def test_a_cancel_or_a_fault_keeps_the_old_file_and_leaves_no_other(project, clips, tmp_path, monkeypatch):
    staged_changes.save(str(project), {"video": {"video/Intro.mp4": str(clips["blue"])}})
    folder = tmp_path / "out"
    folder.mkdir()
    out = folder / "reel.mp4"
    out.write_bytes(b"old")
    reel = _plan(project)
    n = []
    with pytest.raises(S.Cancelled):
        S.render(reel, str(out), cancel=lambda: n.append(1) or len(n) > 20)
    assert os.listdir(folder) == ["reel.mp4"] and out.read_bytes() == b"old"

    def broken(reel):
        yield np.zeros((S.HEIGHT, S.WIDTH, 3), np.uint8)
        raise ValueError("broken")
    monkeypatch.setattr(S, "frames", broken)
    with pytest.raises(ValueError):
        S.render(reel, str(out))
    assert os.listdir(folder) == ["reel.mp4"] and out.read_bytes() == b"old"
    with pytest.raises(S.Cancelled):
        _plan(project, cancel=lambda: True)


def test_long_titles_and_names_fit():
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (S.WIDTH, S.HEIGHT))
    S._text(ImageDraw.Draw(img), "Averyveryverylongwordwithoutanyspaces" * 6, 104, 360, (255, 255, 255))
    a = np.asarray(img)
    assert a.any() and not a[:, :60].any() and not a[:, -60:].any()


# ------------------------------------------------------------------------------------------------------- the window
def test_the_window_makes_the_video(project, clips, tmp_path, monkeypatch):
    from pinball_decryptor.webui import compat, shellx_reel
    out = tmp_path / "from window.mp4"
    asked = []
    monkeypatch.setattr(compat.filedialog, "asksaveasfilename", lambda **k: asked.append(k["initialfile"]) or str(out))
    monkeypatch.setattr(compat.messagebox, "askyesno", lambda t, m, **k: asked.append(m) or False)
    monkeypatch.setattr(S, "CARD", 0.5)
    with web_app(tmp_path / "app", mfr="stern", era="spike2") as w:
        _set_project(w, project)
        w.call("ui.select_tab", "retheme")
        assert _wait(w, lambda: w.state("retheme")["all"] and not w.state("retheme")["busy"])
        assert w.state("retheme")["reel"] is True
        staged_changes.save(str(project), {"video": {"video/Intro.mp4": str(clips["blue"])}})
        assert w.call("shellx.reel_open") is True
        assert _wait(w, lambda: not w.state("shellx")["reel"]["finding"])
        st = w.state("shellx")["reel"]
        assert st["title"] == "proj" and st["cards"] is True and st["card"] == ""
        assert w.call("shellx.reel_choose", "Mine: a/b") is True
        assert _wait(w, lambda: w.state("shellx")["reel"]["step"] == "ready", timeout=60)
        assert w.call("shellx.reel_make", "Mine: a/b") is True
        assert _wait(w, lambda: len(asked) > 1, timeout=60)
        assert asked[0] == "Mine a b reel.mp4" and str(out) in asked[1] and out.stat().st_size > 5000
        w.call("shellx.reel_close")
        assert not w.state("shellx")["reel"]
    assert shellx_reel._folders({"manufacturers": {"stern": {"extract_input": str(clips["red"]), "x": 3}},
                                 "path_history": {"stern": {"a": [str(project), "rel", r"\\.\PhysicalDrive3"]}}},
                                "stern") == [str(clips["red"].parent), str(project)]
