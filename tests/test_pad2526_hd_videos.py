"""PAD-2526: the Spike 2 emulator at 1080p or 4K, with bigger AI copies of a
card's videos.  The upscaler is faked (it needs a graphics card and a
download); what is tested is everything round it: which clips are made, under
which name, what a stop or a failure leaves, that the emulator puts frame n of
a copy beside frame n of the original, and the row on the Emulate tab."""

import importlib.util
import io
import os
import re
import shutil
import subprocess
import time

import pytest

from pinball_decryptor.core import hd_videos, sharpen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "spike2_emu")
pytestmark = pytest.mark.skipif(not os.path.isdir(RIG), reason="rig not present")
FFMPEG = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                            reason="needs ffmpeg")


@pytest.fixture
def mod():
    return hd_videos.rules(RIG)


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    path = tmp_path / "store"
    monkeypatch.setenv("PAD_HD_VIDEOS", str(path))
    return path


def _mp4(path, w=64, h=36, n=6, fps=30, vf="testsrc"):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "%s=s=%dx%d:r=%d" % (vf, w, h, fps), "-frames:v", str(n),
                    "-pix_fmt", "yuv420p", "-c:v", "libx264", "-g", "5",
                    str(path)], check=True)
    return str(path)


def _clip(where, key, w=1360, h=768, frames=30):
    return hd_videos.Clip(where, "", key, w, h, frames, 30.0)


# -- the rules both sides share ---------------------------------------------
def test_the_frames_layout_is_the_same_in_c_and_python(mod):
    with open(os.path.join(RIG, "padvidhd.h"), encoding="utf-8") as f:
        c = f.read()
    with open(os.path.join(RIG, "padvid.h"), encoding="utf-8") as f:
        ring = f.read()

    def num(text, name):
        return int(re.search(r"#define\s+%s\s+(0x[0-9a-fA-F]+|\d+)" % name,
                             text).group(1), 0)
    assert num(c, "PADVIDHD_MAGIC") == mod.MAGIC
    assert num(c, "PADVIDHD_VERSION") == mod.VERSION
    assert (num(c, "PADVIDHD_MAX_W"), num(c, "PADVIDHD_MAX_H")) == (mod.MAX_W, mod.MAX_H)
    assert num(c, "PADVIDHD_HDR") == mod.HDR
    assert num(ring, "PADVID_CHANNELS") == mod.CHANNELS
    assert num(ring, "PADVID_SLOTS") == mod.SLOTS
    order = [c.index(" %s[PADVID_CHANNELS]" % n) for n in ("nat", "hd", "w", "h")]
    assert order == sorted(order)
    assert mod.OFF_H + mod.CHANNELS * mod.SLOTS * 4 <= mod.HDR


def test_a_copy_has_the_share_of_the_bigger_screen_its_clip_had(mod):
    assert mod.target(1360, 768, 1080, 1360) == (1920, 1084)
    assert mod.target(1360, 768, 2160, 1360) == (3840, 2168)
    assert mod.target(680, 384, 1080, 1360) == (960, 542)
    w, h = mod.target(400, 1080, 2160, 1360)            # never past a slot
    assert h <= mod.MAX_H and w * h * 3 // 2 <= mod.SLOT_BYTES


def test_the_setting_round_trips_and_anything_odd_is_off(mod, tmp_path):
    conf = str(tmp_path / "rig" / "hdvideo.conf")
    assert mod.load(conf)["size"] == 0
    mod.save(conf, 1080, r"C:\some where")
    assert mod.load(conf) == {"size": 1080, "store": r"C:\some where"}
    mod.save(conf, 0, "x")
    assert mod.load(conf)["size"] == 0
    for text in ("size=720\nstore=x\n", "size=1080\n", "size=abc\nstore=x\n"):
        with open(conf, "w") as f:
            f.write(text)
        assert mod.load(conf)["size"] == 0


def test_the_name_follows_the_clips_content(mod, tmp_path):
    a, b = tmp_path / "a.mp4", tmp_path / "b.mp4"
    big = bytearray(os.urandom(2 << 20))
    a.write_bytes(big)
    b.write_bytes(big)
    assert mod.key(str(a)) == mod.key(str(b))
    big[-1] ^= 1                                        # the last byte counts
    b.write_bytes(big)
    assert mod.key(str(a)) != mod.key(str(b))
    assert mod.key_of(io.BytesIO(big), len(big)) == mod.key(str(b))


# -- the batch --------------------------------------------------------------
@pytest.fixture
def batch(mod, monkeypatch, tmp_path):
    """Six clips of a card, and an upscaler that writes the bytes "made"."""
    found = [_clip("/v/%d.asset" % i, "%02d%030d" % (i, i), frames=60 - i)
             for i in range(6)]
    calls = []

    def fetch(image, clip, work):
        path = os.path.join(work, "clip.mp4")
        with open(path, "w") as f:
            f.write(clip.key)
        return path

    def key(path):
        with open(path) as f:
            return f.read()

    def enlarge(src, target, out, work, cancel, progress, fps, peek=None):
        calls.append((key(src), target))
        if cancel():
            raise sharpen.Cancelled()
        progress(0.5)
        with open(out, "wb") as f:
            f.write(b"made")
    monkeypatch.setattr(hd_videos, "_fetch", fetch)
    monkeypatch.setattr(mod, "key", key)
    monkeypatch.setattr(hd_videos, "_enlarge", enlarge)
    frames = {c.key: c.frames for c in found}
    monkeypatch.setattr(mod, "mp4_info", lambda f, most=None: (
        1920, 1084, frames[calls[-1][0]], 30, 1))
    return found, calls, frames


def test_a_run_makes_what_is_missing_short_clips_first(mod, batch, store):
    found, calls, _f = batch
    seen = []
    assert hd_videos.make(mod, "card", found, 1080,
                          progress=lambda *a: seen.append(a)) == (6, 0)
    assert [k for k, _t in calls] == [c.key for c in reversed(found)]
    assert calls[0][1] == (1920, 1084)
    assert hd_videos.missing(mod, found, 1080) == []
    assert len(hd_videos.missing(mod, found, 2160)) == 6    # 4K is its own set
    assert seen[-1][:2] == (6, 6)
    assert not [n for n in os.listdir(store) if n.startswith("work-")]
    calls.clear()
    assert hd_videos.make(mod, "card", found, 1080) == (0, 0) and not calls


def test_stop_keeps_what_is_done_and_the_next_run_goes_on(mod, batch, store):
    found, calls, _f = batch
    with pytest.raises(sharpen.Cancelled):
        hd_videos.make(mod, "card", found, 1080, cancel=lambda: len(calls) >= 3)
    left = len(hd_videos.missing(mod, found, 1080))
    assert 0 < left < 6
    assert not [n for n in os.listdir(store) if n.startswith("work-")]
    assert not hd_videos.making()
    assert hd_videos.make(mod, "card", found, 1080) == (left, 0)


def test_a_copy_out_of_step_is_left_out(mod, batch):
    found, _calls, frames = batch
    frames[found[2].key] += 5
    said = []
    assert hd_videos.make(mod, "card", found, 1080, log=said.append) == (5, 1)
    assert hd_videos.missing(mod, found, 1080) == [found[2]]
    assert "/v/2.asset" in said[0] and "frames" in said[0]


def test_three_failures_in_a_row_end_the_run(mod, batch, monkeypatch):
    found, calls, _f = batch

    def broken(*a, **k):
        calls.append(1)
        raise sharpen.Failed("no graphics card")
    monkeypatch.setattr(hd_videos, "_enlarge", broken)
    with pytest.raises(hd_videos.Stopped, match="no graphics card"):
        hd_videos.make(mod, "card", found, 1080)
    assert len(calls) == 3


def test_a_full_drive_stops_it_before_a_clip(mod, batch, monkeypatch):
    found, calls, _f = batch
    monkeypatch.setattr(hd_videos.shutil, "disk_usage",
                        lambda _p: shutil._ntuple_diskusage(10, 9, 1))
    with pytest.raises(hd_videos.Stopped, match="nearly full"):
        hd_videos.make(mod, "card", found, 1080)
    assert not calls


def test_usage_and_clear(mod, batch, store):
    found, _c, _f = batch
    hd_videos.make(mod, "card", found, 1080)
    (store / "mine.txt").write_text("not ours")
    assert hd_videos.usage()[1] == 6
    with hd_videos._RUNNING:
        assert hd_videos.clear() == 0                   # never under a run
    assert hd_videos.clear() == 24
    assert hd_videos.usage()[1] == 0 and (store / "mine.txt").exists()


def test_a_second_windows_work_folder_is_not_swept(store):
    for name, age in (("work-new", 0), ("work-old", 7200)):
        os.makedirs(store / name)
        f = store / name / "x"
        f.write_text("x")
        for p in (f, store / name):
            os.utime(p, (time.time() - age,) * 2)
    hd_videos._sweep(str(store))
    assert sorted(os.listdir(store)) == ["work-new"]


@FFMPEG
def test_a_replaced_clip_takes_the_cards_place(mod, tmp_path, monkeypatch):
    card = tmp_path / "card.raw"
    card.write_bytes(b"card")
    on_card = [_clip("/v/a.asset", "a" * 32), _clip("/v/b.asset", "b" * 32)]
    reads = []
    monkeypatch.setattr(hd_videos, "_card_clips",
                        lambda *a: reads.append(1) or list(on_card))
    over = tmp_path / "over"
    (over / "v").mkdir(parents=True)
    mine = _mp4(over / "v" / "b.asset.mp4")
    os.replace(mine, over / "v" / "b.asset")
    (over / "v" / "c.txt").write_text("not a video")
    got = hd_videos.clips(mod, str(card), str(over))
    assert [c.where for c in got] == ["/v/a.asset", "/v/b.asset"]
    assert got[1].src == str(over / "v" / "b.asset")
    assert got[1].key == mod.key(got[1].src) and got[1].frames == 6
    assert hd_videos.clips(mod, str(card)) == on_card and len(reads) == 1   # the list is kept


# -- the emulator plays the two in step -------------------------------------
@pytest.fixture
def host(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(RIG)
    monkeypatch.setenv("PAD_ROOT", str(tmp_path / "root"))
    spec = importlib.util.spec_from_file_location(
        "padvidhost_pad2526", os.path.join(RIG, "padvidhost.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m




def _frames(host, path, w, h, start_ms=0):
    raw = subprocess.run(host.decode_cmd(path, w, h, (w, h), start_ms),
                         stdout=subprocess.PIPE, check=True).stdout
    size = w * h * 3 // 2
    return [raw[i:i + size] for i in range(0, len(raw), size)]


def _feed(host, monkeypatch, path, w, h, start_ms=0, first=0, total=20):
    """Run one feed as the game would: a slot is let go one frame at a time.
    ``{frame: bytes}`` of what was shown, by the tag the renderer matches."""
    hd = host.hdvideo
    monkeypatch.setattr(hd, "SLOT_BYTES", w * h * 3 // 2)
    block = bytearray(hd.HDR + hd.CHANNELS * hd.SLOTS * hd.SLOT_BYTES)
    monkeypatch.setitem(host._HD, "m", block)
    ring = bytearray(host.HDR + 4096)
    c = 3
    host.put(ring, c, "req_gen", 7)
    host.put(ring, c, "playing", 1)
    read = [first]
    feed = host.HdFeed(ring, c, 7, path, start_ms, first,
                       lambda n: n >= read[0] + host.SLOTS, 5, None)
    feed.start()
    got = {}
    size = w * h * 3 // 2
    import struct
    for n in range(first, total):
        host.put(ring, c, "write_idx", n + 1)
        slot = c * host.SLOTS + n % host.SLOTS
        end = time.time() + 20
        while time.time() < end:
            if struct.unpack_from("<I", block, hd.OFF_HD + slot * 4)[0] == host.hd_id(5, n):
                off = hd.HDR + slot * hd.SLOT_BYTES
                got[n] = bytes(block[off:off + size])
                break
            if not feed.is_alive():
                break
            time.sleep(0.002)
        read[0] = n + 1
    feed.cancel()
    feed.join(10)
    assert not feed.is_alive()
    return got


@FFMPEG
def test_every_frame_of_the_copy_lands_under_its_own_number(host, monkeypatch, tmp_path):
    clip = _mp4(tmp_path / "copy.mp4", 160, 90, 20)
    want = _frames(host, clip, 160, 90)
    assert len(want) == 20 and len(set(want)) == 20
    for _again in range(2):             # the second time from the kept first frames
        got = _feed(host, monkeypatch, clip, 160, 90)
        assert sorted(got) == list(range(20))
        assert all(got[n] == want[n] for n in got)


@FFMPEG
def test_a_seek_and_a_late_start_keep_step_too(host, monkeypatch, tmp_path):
    clip = _mp4(tmp_path / "copy.mp4", 160, 90, 20)
    want = _frames(host, clip, 160, 90)
    got = _feed(host, monkeypatch, clip, 160, 90, start_ms=200, total=14)
    assert len(got) == 14 and all(got[n] == want[n + 6] for n in got)
    got = _feed(host, monkeypatch, clip, 160, 90, first=9)      # a restored save
    assert sorted(got) == list(range(9, 20))
    assert all(got[n] == want[n] for n in got)


@FFMPEG
def test_a_seek_lands_both_sizes_on_the_same_frame(host, tmp_path):
    """The copy is another encode with other keyframes: the time asked must
    still give the same picture."""
    small = _mp4(tmp_path / "s.mp4", 160, 90, 40)
    big = str(tmp_path / "b.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", small, "-vf",
                    "scale=320:180", "-c:v", "libx264", "-crf", "10", "-g", "60",
                    "-pix_fmt", "yuv420p", big], check=True)
    full = _frames(host, small, 160, 90)
    for ms in (0, 100, 334, 500, 967):
        a = _frames(host, small, 160, 90, ms)
        b = _frames(host, big, 320, 180, ms)
        assert len(a) == len(b)
        first = full.index(a[0])
        # luma of the big one, every other pixel, against the small ones
        mini = b"".join(b[0][y * 320:(y + 1) * 320:2] for y in range(0, 180, 2))

        def far(f):
            return sum(abs(x - y) for x, y in zip(f[:len(mini)], mini))
        near = min(range(len(full)), key=lambda i: far(full[i]))
        assert near == first, ms


def test_no_setting_means_no_block_and_no_names(host):
    assert host.hd_serial(0) == 0
    assert host.hd_file("whatever") is None
    assert host.hd_feed(bytearray(host.HDR), 0, 1, "x", 0, 0, None) == 0


# -- the row on the Emulate tab ---------------------------------------------
@pytest.fixture
def tab(tmp_path, monkeypatch):
    from pinball_decryptor.webui import hd_videos_ui as ui
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(ui.rig, "rig_dir", lambda: RIG)
    card = tmp_path / "card.raw"
    card.write_bytes(b"x")

    class Tab(ui.HdVideosMixin):
        _spike3 = False
        _stopped = False

        def __init__(self):
            self.state, self.said = {}, []
            self._hdv_init()

        def set(self, **k):
            self.state.update(k)

        def _log(self, text):
            self.said.append(text)

        def _thread(self, run):
            run()

        def _post(self, fn, *a):
            fn(*a)

        def _card(self):
            return str(card)

        def _spike3_era(self):
            return False

        def _assets(self):
            return ""
    found = [_clip("/v/1", "1" * 32), _clip("/v/2", "2" * 32)]
    monkeypatch.setattr(ui.hd_videos, "clips", lambda *a, **k: found)
    t = Tab()
    t.ui, t.found = ui, found
    return t


def test_the_row_is_off_to_begin_with_and_remembers(tab, mod, store):
    tab._hdv_paint()
    assert tab.state["hdv"]["size"] == "0"
    assert tab.hdv_size("1080")
    conf = mod.load(tab._hdv_conf(mod))
    assert conf == {"size": 1080, "store": str(store)}
    assert not tab.hdv_size("720") and not tab.hdv_size("x")
    assert mod.load(tab._hdv_conf(mod))["size"] == 1080
    assert tab.hdv_size("0") and tab.state["hdv"]["size"] == "0"


def test_a_spike_3_card_has_4k_only(tab, mod, monkeypatch):
    """Its screen is 1080p already: 1080p saved for the Spike 2 games is Off."""
    assert tab.hdv_size("1080")
    assert tab.state["hdv"]["sizes"] == ["0", "1080", "2160"]
    tab._spike3 = True
    tab._hdv_kick()
    assert tab.state["hdv"]["sizes"] == ["0", "2160"]
    assert tab.state["hdv"]["size"] == "0" and tab.state["hdv"]["text"] == tab.ui.TEXT_OFF
    assert not tab.hdv_size("1080")
    assert tab.hdv_size("2160") and tab.state["hdv"]["size"] == "2160"
    assert tab.state["hdv"]["total"] == 2

    def locked(*a, **k):
        raise hd_videos.Locked("this card's key is missing")
    listed = tab.ui.hd_videos.clips
    monkeypatch.setattr(tab.ui.hd_videos, "clips", locked)
    tab._hdv_kick()
    assert tab.state["hdv"]["text"] == tab.ui.TEXT_LOCKED and not tab.state["hdv"]["can"]
    monkeypatch.setattr(tab.ui.hd_videos, "clips", listed)
    tab._hdv_on_show()                      # unlocked on the Extract tab since
    assert tab.state["hdv"]["total"] == 2


@pytest.mark.parametrize("seconds, words", [
    (30, "about a minute left"), (600, "about 10 minutes left"),
    (7200, "about 2 hours left"), (3 * 86400, "about 3 days left")])
def test_time_left_in_words(seconds, words):
    from pinball_decryptor.webui.hd_videos_ui import left_words
    assert left_words(seconds) == words


def test_clean_all_leaves_the_sharper_videos():
    """Hours of the graphics card's work: only a tick of its own deletes them."""
    from pinball_decryptor.webui import shellx_disk
    with open(shellx_disk.__file__, encoding="utf-8") as f:
        text = f.read()
    assert 'e["location"] != LOC_HDV' in text
    with open(os.path.join(os.path.dirname(shellx_disk.__file__), "static", "js",
                           "shellx_dialogs.js"), encoding="utf-8") as f:
        assert '"L:hdv"' in f.read()
