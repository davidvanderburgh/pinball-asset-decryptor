"""PAD-2362: the Video tab's check and source search on Pedretti."""
import os
import subprocess

import pytest

from pinball_decryptor.core import image_videos as iv
from pinball_decryptor.core import registry
from pinball_decryptor.core import source_match
from pinball_decryptor.core.audio import find_ffmpeg
from tests import synthetic

FH2 = "update/pinball/assets/fh2/"
A, B = FH2 + "videos/a/a.mp4", FH2 + "videos/b/b.mp4"
EXTRA = FH2 + "emulation/dot/bg.mp4"


@pytest.fixture
def ped():
    registry.load_plugins()
    return registry.get_manufacturer("pedretti")


def _code(path, clips, **kw):
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(synthetic.make_fh2_code(
        path, assets={n: (b, True) for n, b in clips.items()}, **kw))


def _project(root, clips):
    for rel, blob in clips.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(blob)
    return str(root)


def _search(ped, tmp_path, built, stock, project):
    (tmp_path / "empty").mkdir()
    return iv.find_video_sources(ped, built, stock, project,
                                 [str(tmp_path / "empty")])


@pytest.fixture
def no_picture(monkeypatch):
    """What ffmpeg finds in these stand-in clips, on a computer without it too."""
    monkeypatch.setattr(source_match, "fingerprint", lambda *a, **k: None)


def test_only_the_clips_come_out_at_their_slot_paths(ped, tmp_path):
    code = _code(tmp_path / "pinball-fh2-10.code", {
        A: b"one", EXTRA: b"bg", FH2 + "pictures/p.png": b"png"})
    out = tmp_path / "out"
    assert ped.extract_videos(code, str(out)) == 2
    found = {os.path.relpath(os.path.join(d, f), out).replace(os.sep, "/")
             for d, _s, fs in os.walk(out) for f in fs}
    assert found == {A, EXTRA}
    slots = {r.replace("\\", "/") for r in iv._slots(ped, str(out))}
    assert slots == {A, EXTRA}


def test_the_kits_own_patch_clip_is_not_the_users(ped, tmp_path, no_picture):
    stock = _code(tmp_path / "s" / "pinball-fh2-10.code",
                  {A: b"one", B: b"two"})
    _code(tmp_path / "s" / "pinball-fh2-1010_1.code", {EXTRA: b"bg"},
          with_packs=False)
    built = _code(tmp_path / "pinball-fh2-mine.code",
                  {A: b"mine", EXTRA: b"bg"}, with_packs=False)
    proj = _project(tmp_path / "proj", {A: b"mine", B: b"two"})
    r = _search(ped, tmp_path, built, stock, proj)
    assert [k.replace("\\", "/") for k in r["clips"]] == [A]
    assert r["unnamed"] == []


def test_another_build_beside_the_stock_hides_nothing(ped, tmp_path, no_picture):
    stock = _code(tmp_path / "pinball-fh2-10.code", {A: b"one"})
    _code(tmp_path / "pinball-fh2-old.code", {A: b"mine"}, with_packs=False)
    built = _code(tmp_path / "pinball-fh2-mine.code", {A: b"mine"},
                  with_packs=False)
    proj = _project(tmp_path / "proj", {A: b"mine"})
    r = _search(ped, tmp_path, built, stock, proj)
    assert [k.replace("\\", "/") for k in r["clips"]] == [A]


def test_a_cut_off_update_says_so(ped, tmp_path):
    code = _code(tmp_path / "pinball-fh2-10.code",
                 {A: os.urandom(200_000)}, with_packs=False)
    blob = open(code, "rb").read()
    with open(code, "wb") as f:
        f.write(blob[:len(blob) // 2])
    with pytest.raises(ValueError, match="truncated"):
        ped.extract_videos(code, str(tmp_path / "out"))


def test_other_files(ped, tmp_path):
    totan = synthetic.make_totan_zip(tmp_path / "totan.zip")
    assert iv.quality_report(ped, str(totan)) == []
    bad = tmp_path / "x.code"
    bad.write_bytes(b"nope")
    with pytest.raises(ValueError, match="not a Funhouse 2.0"):
        ped.extract_videos(str(bad), str(tmp_path / "o"))


def test_search_finds_a_16_9_file_behind_a_1280x390_clip(ped, tmp_path):
    """The conversion puts a 16:9 file between wide side bars on Funhouse's
    display; the search has to fit it the same way to know it again."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        pytest.skip("ffmpeg not available")

    def make(path, src, *vf):
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i",
                        src + "=size=640x360:rate=25:duration=3", "-vf",
                        ",".join((*vf, "format=yuv420p")), "-c:v", "libx264",
                        "-preset", "ultrafast", str(path)], check=True)
        return path.read_bytes()
    make(tmp_path / "mine" / "holiday.mp4", "testsrc2")
    make(tmp_path / "mine" / "other.mp4", "rgbtestsrc")
    fit = ("scale=1280:390:force_original_aspect_ratio=decrease",
           "pad=1280:390:(ow-iw)/2:(oh-ih)/2")
    mine = make(tmp_path / "w" / "mine.mp4", "testsrc2", *fit)
    old = make(tmp_path / "w" / "old.mp4", "smptebars", *fit)
    stock = _code(tmp_path / "s" / "pinball-fh2-10.code", {A: old})
    built = _code(tmp_path / "pinball-fh2-mine.code", {A: mine},
                  with_packs=False)
    proj = _project(tmp_path / "proj", {A: old})
    r = iv.find_video_sources(ped, built, stock, proj,
                              [str(tmp_path / "mine")])
    (m,) = r["matches"].values()
    assert m.best is not None and m.sure
    assert os.path.basename(m.best.path) == "holiday.mp4"
