"""PAD-2127: the Video tab's quality check and source search on every maker.

Stern reads its clips off the ext4 card in place.  Every other maker's
clips are loose files inside its game image, so ``core.image_videos`` reads
them out with the maker's ``extract_videos`` hook and measures / matches the
files.  These pin that generic path with a fake maker whose "image" is a
plain folder, the readers the hooks use (AP's in-place AES package, Spooky's
member filter, a JJP WebM's padding), the wording for an image that is not
an SD card, and the caps on the six makers.
"""

import os
import shutil
import subprocess
import zipfile

import pytest

from pinball_decryptor.core import image_videos as iv
from pinball_decryptor.core import video_quality as vq
from pinball_decryptor.core.video import VIDEO_EXTS
from tests.test_video_quality import make_clip


class FolderMaker:
    """A maker whose game image is a folder: extract_videos copies the
    clips out, the way a real maker's hook reads them out of its image."""

    key = "fake"

    def __init__(self):
        self.calls = []

    def extract_videos(self, image, out_dir, log=None, progress=None,
                       cancel=None):
        self.calls.append(image)
        for base, _dirs, files in os.walk(image):
            for name in files:
                if iv.is_video_name(name):
                    src = os.path.join(base, name)
                    dst = os.path.join(out_dir, os.path.relpath(src, image))
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copyfile(src, dst)

    def video_slot_dirs(self, folder):
        return None

    def video_slot_exts(self, folder):
        return VIDEO_EXTS


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


# ---- the quality report ----------------------------------------------------

def test_quality_report_measures_every_clip_of_the_image(tmp_path):
    image = tmp_path / "image"
    # 4 s at 1360x768 30 fps: ~1.25 MB is the 0.03 bpp bar.
    _write(str(image / "video" / "fat.mp4"),
           make_clip(payload_bytes=4_000_000))
    _write(str(image / "video" / "thin.mp4"),
           make_clip(payload_bytes=200_000))
    _write(str(image / "notes.txt"), b"not a clip")
    logs = []
    clips = iv.quality_report(FolderMaker(), str(image),
                              log=lambda m, lv="info": logs.append(m))
    got = {c.name.replace("\\", "/"): c.verdict for c in clips}
    assert got == {"video/fat.mp4": "ok", "video/thin.mp4": "blocky"}
    assert any("Checked 2 clip(s): 1 below the quality bar" in m
               for m in logs)


def test_quality_report_of_an_image_with_no_clips(tmp_path):
    image = tmp_path / "image"
    _write(str(image / "a.wav"), b"RIFF")
    assert iv.quality_report(FolderMaker(), str(image)) == []


def test_quality_report_leaves_no_scratch_folder(tmp_path, monkeypatch):
    made = []
    real = iv.pad_temp.mkdtemp

    def spy(*a, **kw):
        made.append(real(*a, **kw))
        return made[-1]
    monkeypatch.setattr(iv.pad_temp, "mkdtemp", spy)
    image = tmp_path / "image"
    _write(str(image / "a.mp4"), make_clip(payload_bytes=2_000_000))
    iv.quality_report(FolderMaker(), str(image))
    assert made and not os.path.exists(made[0])


# ---- WebM padding ------------------------------------------------------------

def _ebml(eid, payload, size_len=1):
    if size_len == 1:
        size = bytes([0x80 | len(payload)])
    else:
        size = bytes([0x01]) + len(payload).to_bytes(7, "big")
    return eid + size + payload


def test_trailing_void_of_a_padded_webm_is_its_padding(tmp_path):
    head = _ebml(b"\x1a\x45\xdf\xa3", b"\x42\x82\x84webm")
    info = _ebml(b"\x15\x49\xa9\x66", b"\x00" * 10)
    plain = tmp_path / "plain.webm"
    plain.write_bytes(head + _ebml(b"\x18\x53\x80\x67", info, size_len=8))
    assert iv.matroska_trailing_void(str(plain)) == 0
    void = _ebml(b"\xec", b"\x00" * 500, size_len=8)
    padded = tmp_path / "padded.webm"
    padded.write_bytes(head + _ebml(b"\x18\x53\x80\x67", info + void,
                                    size_len=8))
    assert iv.matroska_trailing_void(str(padded)) == len(void)


def test_a_file_that_is_not_matroska_has_no_void(tmp_path):
    p = tmp_path / "x.webm"
    p.write_bytes(b"\x00" * 64)
    assert iv.matroska_trailing_void(str(p)) == 0


# ---- the wording for an image ------------------------------------------------

def _q(name, bpp_low, padded=False):
    fps, w, h, secs = 30.0, 1360, 768, 4.0
    bpp = 0.01 if bpp_low else 0.08
    payload = int(bpp * w * h * fps * secs / 8)
    return vq.ClipQuality(name=name, card_path=name, size=payload,
                          payload=payload, padded=padded, width=w, height=h,
                          fps=fps, duration=secs)


def test_an_image_summary_never_talks_about_sd_cards():
    clips = [_q("a.mp4", True), _q("b.mp4", False)]
    for best in (True, False):
        text = " ".join(vq.summary_lines(clips, card=False,
                                         best_offered=best))
        assert "SD card" not in text and "GB" not in text
        assert ("Best quality" in text) is best


def test_the_card_summary_is_unchanged_by_default():
    clips = [_q("a.mp4", True), _q("b.mp4", False)]
    assert vq.summary_lines(clips) == vq.summary_lines(clips, card=True)


def test_an_image_with_no_clips_says_so_plainly():
    assert vq.summary_lines([], card=False) == [
        "No video clips found in this image."]


# ---- the source search -----------------------------------------------------

def test_search_needs_the_projects_slots(tmp_path):
    (tmp_path / "project").mkdir()
    with pytest.raises(ValueError, match="no extracted videos"):
        iv.find_video_sources(FolderMaker(), str(tmp_path), str(tmp_path),
                              str(tmp_path / "project"), [str(tmp_path)])


def test_search_with_nothing_replaced_finds_nothing(tmp_path):
    clip = make_clip(payload_bytes=500_000)
    for d in ("stock", "card", "project"):
        _write(str(tmp_path / d / "video" / "a.mp4"), clip)
    res = iv.find_video_sources(
        FolderMaker(), str(tmp_path / "card"), str(tmp_path / "stock"),
        str(tmp_path / "project"), [str(tmp_path / "mine")])
    assert res == {"matches": {}, "clips": {}, "unnamed": [], "sources": 0}


def _ffmpeg():
    from pinball_decryptor.core.audio import find_ffmpeg
    return find_ffmpeg()


def _make(path, src, seconds=3):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    subprocess.run([_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i",
                    "%s=size=320x180:rate=30:duration=%d" % (src, seconds),
                    "-vf", "format=yuv420p", "-c:v", "libx264", "-preset",
                    "ultrafast", path], check=True)


@pytest.mark.skipif(not shutil.which("ffmpeg") and not _ffmpeg(),
                    reason="ffmpeg not available")
def test_search_finds_the_file_behind_a_replaced_clip(tmp_path):
    """A built image whose clip is a small re-encode of the user's file:
    the search names that file, skips the untouched clip, and reports the
    replaced clip the project has no slot for."""
    mine = tmp_path / "mine"
    _make(str(mine / "my_intro.mp4"), "testsrc2")
    _make(str(mine / "other.mp4"), "rgbtestsrc")
    stock = tmp_path / "stock"
    _make(str(stock / "video" / "intro.mp4"), "smptebars")
    _make(str(stock / "video" / "same.mp4"), "smptehdbars")
    _make(str(stock / "video" / "extra.mp4"), "smptebars")
    project = tmp_path / "project"
    shutil.copytree(str(stock / "video"), str(project / "video"))
    os.remove(str(project / "video" / "extra.mp4"))
    card = tmp_path / "card"
    shutil.copytree(str(stock), str(card))
    subprocess.run([_ffmpeg(), "-v", "error", "-y", "-i",
                    str(mine / "my_intro.mp4"), "-vf", "scale=160:90",
                    "-c:v", "libx264", "-b:v", "60k",
                    str(card / "video" / "intro.mp4")], check=True)
    shutil.copyfile(str(mine / "other.mp4"), str(card / "video" / "extra.mp4"))
    res = iv.find_video_sources(
        FolderMaker(), str(card), str(stock), str(project), [str(mine)],
        cache_dir=str(tmp_path / "cache"))
    rels = {k.replace("\\", "/"): m for k, m in res["matches"].items()}
    assert set(rels) == {"video/intro.mp4"}
    assert os.path.basename(rels["video/intro.mp4"].best.path) == \
        "my_intro.mp4"
    assert [u.replace("\\", "/") for u in res["unnamed"]] == \
        ["video/extra.mp4"]


# ---- AP: the package read in place --------------------------------------------

def test_ap_package_reader_reads_the_zip_inside_in_place(tmp_path):
    from pinball_decryptor.plugins.ap.crypto import (AesPkgReader,
                                                     encrypt_aes_pkg)
    plain = tmp_path / "game.zip"
    clip = make_clip(payload_bytes=300_000)
    with zipfile.ZipFile(str(plain), "w") as z:
        z.writestr("game/assets/a.mp4", clip)
        z.writestr("game/assets/b.wav", b"RIFF" + b"\x01" * 70_000)
        z.writestr("game/config.json", b"{}")
    pkg = tmp_path / "game.pkg"
    encrypt_aes_pkg(str(plain), str(pkg))
    with AesPkgReader(str(pkg)) as raw:
        assert raw.read(4) == b"PK\x03\x04"
        raw.seek(0, os.SEEK_END)
        assert raw.tell() == plain.stat().st_size
        raw.seek(0)
        with zipfile.ZipFile(raw) as z:
            out = tmp_path / "out"
            iv.extract_zip_videos(z, str(out))
    got = sorted(os.path.relpath(os.path.join(b, f), str(out)).replace(
        "\\", "/") for b, _d, fs in os.walk(str(out)) for f in fs)
    assert got == ["game/assets/a.mp4"]
    assert (out / "game" / "assets" / "a.mp4").read_bytes() == clip


def test_ap_reader_matches_the_plaintext_at_any_offset(tmp_path):
    from pinball_decryptor.plugins.ap.crypto import (AesPkgReader,
                                                     encrypt_aes_pkg)
    data = bytes(range(256)) * 9000 + b"tail"
    plain = tmp_path / "p.bin"
    plain.write_bytes(data)
    pkg = tmp_path / "p.pkg"
    encrypt_aes_pkg(str(plain), str(pkg))
    with AesPkgReader(str(pkg)) as raw:
        for off, n in ((0, 10), (15, 33), (1 << 20, 100),
                       ((1 << 20) - 5, 40), (len(data) - 3, 50)):
            raw.seek(off)
            assert raw.read(n) == data[off:off + n]


# ---- Spooky: just the clips out of an archive ---------------------------------

def test_spooky_zip_extract_can_take_only_the_clips(tmp_path):
    from pinball_decryptor.plugins.spooky.formats import extract_zip
    z = tmp_path / "g.zip"
    with zipfile.ZipFile(str(z), "w") as zf:
        zf.writestr("Game/Videos/a.mp4", b"x")
        zf.writestr("Game/Sounds/b.ogg", b"y")
    out = tmp_path / "out"
    extract_zip(str(z), str(out), only=iv.is_video_name)
    assert (out / "Game" / "Videos" / "a.mp4").exists()
    assert not (out / "Game" / "Sounds").exists()


def test_tar_extract_refuses_a_path_out_of_the_folder(tmp_path):
    import io
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for name in ("ok/a.mp4", "../evil.mp4"):
            info = tarfile.TarInfo(name)
            info.size = 1
            tf.addfile(info, io.BytesIO(b"x"))
    buf.seek(0)
    out = tmp_path / "out"
    with tarfile.open(fileobj=buf, mode="r|") as tf:
        iv.extract_tar_videos(tf, str(out))
    assert (out / "ok" / "a.mp4").exists()
    assert not (tmp_path / "evil.mp4").exists()


# ---- every maker, and the words the windows use ----------------------------------

MAKERS = ("ap", "pb", "spooky", "bof", "dp", "jjp", "pedretti")


@pytest.mark.parametrize("key", MAKERS)
def test_the_maker_offers_the_check_and_the_search(key):
    from pinball_decryptor.core import registry
    registry.load_plugins()
    mfr = registry.get_manufacturer(key)
    assert mfr.capabilities.video_quality_report
    assert mfr.capabilities.video_source_search
    assert callable(getattr(mfr, "extract_videos", None))


def test_window_words_for_stern_are_the_card_ones():
    from pinball_decryptor.core import registry
    from pinball_decryptor.webui import video_best as vb
    registry.load_plugins()
    w = vb.image_words(registry.get_manufacturer("stern"))
    assert w["stern"] and w["best_tick"] and w["q_label"] == "Card image:"
    assert w["intro"] == vb.INTRO and w["best_tip"] == vb.BEST_TIP
    assert vb.image_words(None)["stern"]


@pytest.mark.parametrize("key", MAKERS)
def test_window_words_for_other_makers_say_image(key):
    from pinball_decryptor.core import registry
    from pinball_decryptor.webui import video_best as vb
    registry.load_plugins()
    mfr = registry.get_manufacturer(key)
    w = vb.image_words(mfr)
    assert not w["stern"] and w["q_label"] == "Image:"
    assert w["check_menu"] == "Check image…"
    for text in (w["check_tip"], w["q_intro"], w["intro"], w["best_tip"],
                 w["find_intro"], w["best_btn_tip"]):
        assert "card" not in text.lower(), text
    for ext in mfr.input_spec.extensions:
        assert ("*" + ext) in w["filter"][0][1]
    # JJP holds every clip to its byte size: no Best quality tick there.
    assert w["best_tick"] is (key != "jjp")


def test_jjp_decrypt_script_takes_only_the_videos():
    from pinball_decryptor.plugins.jjp import pipeline as jp
    assert "VIDEOS_ONLY = {videos_only}" in jp._DECRYPT_SCRIPT
    script = jp._DECRYPT_SCRIPT.format(
        has_fl_dat="False", mp="/mnt", out_dir="/o", edata_dir="/e",
        ecore_dirs="[]", shared_prefixes="[]", game_name="g",
        extract_graphics="True", extract_sounds="True",
        videos_only="True", video_exts=repr(tuple(sorted(jp._video_exts()))),
        tell_files="True")
    compile(script, "jjp_decrypt", "exec")
    assert ".webm" in jp._video_exts()


def test_bof_check_skips_the_editable_conversion(monkeypatch, tmp_path):
    """BoF's clips are plain .ogv PCK entries, so the check unpacks the PCK
    but converts no audio / textures / fonts and writes no checksums."""
    from pinball_decryptor.plugins.bof import manufacturer as bm
    from pinball_decryptor.plugins.bof import pipeline as bp
    monkeypatch.setattr(bm, "create_executor", lambda: None)
    built = {}

    def fake_run(factory, **_kw):
        built["p"] = factory(*([lambda *a, **k: None] * 4))
        return str(tmp_path)

    monkeypatch.setattr(iv, "run_extract", fake_run)
    bm.BOFManufacturer().extract_videos("x.fun", str(tmp_path))
    assert isinstance(built["p"], bp.DecryptPipeline)
    assert built["p"].videos_only and built["p"].unpack_pck
    assert not bm._ExtractWrapper("x.fun", str(tmp_path),
                                  *([None] * 4)).videos_only
