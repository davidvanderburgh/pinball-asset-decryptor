"""PAD-2280: the Replace tabs work while an Extract is still running."""

import os
import threading
import time

import pytest

from pinball_decryptor.core import checksums, extract_feed, hashcache, staged_originals
from pinball_decryptor.core.extract_feed import ExtractFeed, active_feed, is_incomplete


def _write(folder, rel, data=b"original"):
    path = os.path.join(str(folder), *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


@pytest.fixture
def feed(tmp_path):
    f = ExtractFeed(str(tmp_path / "card"))
    f.begin()
    yield f
    f.finish(False)


def test_planned_rows_open_the_tab_before_any_file(feed):
    assert active_feed(feed.folder) is feed
    feed.expect("audio", [("audio/idx0001.wav", 2.5, 0), ("audio/idx0002.wav", 1.0, 0)])
    assert feed.open_kinds() == ["audio"]
    assert feed.counts("audio") == (0, 2)
    _write(feed.folder, "audio/idx0001.wav")
    feed.landed("audio/idx0001.wav", final=True)
    feed.settle()
    assert feed.counts("audio") == (1, 2)
    assert list(checksums.read_baseline_any(feed.folder)) == ["audio/idx0001.wav"]


def test_a_kind_opens_once_all_of_it_is_listed(feed):
    _write(feed.folder, "graphics/logo.png")
    feed.landed("graphics\\logo.png")
    feed.settle()
    assert feed.open_kinds() == []          # there may be more pictures to come
    feed.kind_done("images")
    assert feed.open_kinds() == ["images"]


def test_edit_during_the_run_keeps_the_original_md5(feed):
    path = _write(feed.folder, "text/strings.tsv")
    _write(feed.folder, "audio/a.wav", b"a")
    for rel in ("text/strings.tsv", "audio/a.wav"):
        feed.landed(rel, final=True)
    feed.settle()
    with open(path, "wb") as f:
        f.write(b"edited by the user")
    checksums.generate_checksums(feed.folder)
    feed.finish(True)
    base = checksums.read_baseline_any(feed.folder)
    assert base["text/strings.tsv"] == checksums.hashlib.md5(b"original").hexdigest()
    assert "text/strings.tsv" not in hashcache.load(feed.folder)
    # the fast scan must see it too, though the file is older than the baseline
    assert checksums.all_changed(feed.folder) == {"text/strings.tsv"}
    assert checksums.all_changed(feed.folder, quick=True) == {"text/strings.tsv"}


def test_a_file_the_run_itself_rewrites_is_hashed_again(feed):
    path = _write(feed.folder, "a.txt")
    feed.landed("a.txt")
    feed.settle()
    with open(path, "wb") as f:
        f.write(b"the maker's own later step")
    checksums.generate_checksums(feed.folder)
    assert checksums.all_changed(feed.folder) == set()


def test_landed_files_are_not_hashed_twice(feed, monkeypatch):
    for i in range(5):
        _write(feed.folder, "audio/%d.wav" % i, b"%d" % i)
        feed.landed("audio/%d.wav" % i, final=True)
    _write(feed.folder, "manifest.txt")
    feed.settle()
    hashed = []
    real = checksums._stat_and_md5
    monkeypatch.setattr(checksums, "_stat_and_md5", lambda p: hashed.append(os.path.basename(p)) or real(p))
    checksums.generate_checksums(feed.folder)
    assert hashed == ["manifest.txt"]


def test_same_baseline_as_a_run_without_a_feed(tmp_path):
    out = []
    for with_feed in (False, True):
        folder = str(tmp_path / str(with_feed))
        feed = ExtractFeed(folder)
        if with_feed:
            feed.begin()
        for i in range(20):
            rel = "%s/%02d.wav" % ("ba"[i % 2], i)
            _write(folder, rel, b"%d" % i)
            if i % 3:
                feed.landed(rel, final=True)
        checksums.generate_checksums(folder)
        feed.finish(True)
        with open(os.path.join(folder, ".checksums.md5"), "rb") as f:
            out.append(f.read())
        assert not is_incomplete(folder)
        assert not os.path.exists(os.path.join(folder, extract_feed.MARKER))
    assert out[0] == out[1]


def test_cancel_marks_the_folder_and_writes_no_baseline(feed):
    _write(feed.folder, "a.wav")
    feed.landed("a.wav")
    checksums.generate_checksums(feed.folder, cancel=lambda: True)
    assert not os.path.exists(os.path.join(feed.folder, ".checksums.md5"))
    assert not os.path.exists(os.path.join(feed.folder, ".checksums.md5.part"))
    assert not is_incomplete(feed.folder)              # still running
    feed.finish(False)
    assert is_incomplete(feed.folder)
    assert active_feed(feed.folder) is None


@pytest.mark.parametrize("landed, kept", [(None, True), (b"original", True), (b"another card", False)])
def test_a_stopped_second_extract(tmp_path, landed, kept):
    folder = str(tmp_path)
    _write(folder, "a.wav")
    checksums.generate_checksums(folder)
    staged_originals.snapshot(folder, "a.wav", None)
    _write(folder, "a.wav", b"mine")
    feed = ExtractFeed(folder)
    feed.begin()
    assert not os.path.exists(os.path.join(folder, ".checksums.md5"))
    assert not staged_originals.has_snapshot(folder, "a.wav")
    if landed:
        _write(folder, "a.wav", landed)
        feed.landed("a.wav")
    feed.finish(False)
    assert os.path.isfile(os.path.join(folder, ".checksums.md5")) is kept
    assert staged_originals.has_snapshot(folder, "a.wav") is kept
    assert is_incomplete(folder) is not kept


def test_a_run_that_never_begins_changes_nothing(tmp_path):
    _write(tmp_path, "a.wav")
    checksums.generate_checksums(str(tmp_path))
    feed = ExtractFeed(str(tmp_path))
    feed.landed("a.wav")
    feed.finish(False)
    assert os.path.isfile(str(tmp_path / ".checksums.md5"))
    assert not is_incomplete(str(tmp_path))


def test_wanted_jumps_the_queue_newest_first(feed):
    feed.expect("audio", [("%d.wav" % i, 0, 0) for i in range(5)])
    todo = {"%d.wav" % i for i in range(5)}
    assert feed.next_wanted(todo) is None
    assert feed.want("2.wav") and feed.want("4.wav")
    assert not feed.want("9.wav")
    assert feed.next_wanted(todo) == "4.wav"
    assert feed.next_wanted(todo - {"4.wav"}) == "2.wav"
    assert feed.next_wanted(todo) is None


def test_failed_and_dropped_rows_go(feed):
    feed.expect("audio", [("1.wav", 0, 0), ("2.wav", 0, 0)])
    feed.failed("1.wav")
    assert [r.rel for r in feed.rows("audio")] == ["2.wav"]
    feed.dropped("2.wav")
    assert feed.rows("audio") == []


def test_the_listener_is_batched(tmp_path):
    calls, done = [], threading.Event()

    def listener(f, fresh):
        calls.append(set(fresh))
        if f.finished:
            done.set()
    feed = ExtractFeed(str(tmp_path / "c"), listener)
    feed.begin()
    for i in range(200):
        _write(feed.folder, "%d.wav" % i)
        feed.landed("%d.wav" % i)
    feed.settle()
    time.sleep(extract_feed.EVENT_GAP * 2)
    feed.finish(True)
    assert done.wait(5)
    assert set().union(*calls) == {"%d.wav" % i for i in range(200)}
    assert len(calls) < 20


def test_an_archive_lists_its_sounds_before_it_is_unpacked(tmp_path):
    feed = ExtractFeed(str(tmp_path))
    feed.begin()
    feed.plan([("snd/a.wav", 10), ("snd/b.wav", 20), ("clip.mp4", 5),
               ("pic.png", 7), ("snd/c.mp3", 9), (".hid/d.wav", 1)])
    assert [r.rel for r in feed.rows("audio")] == ["snd/a.wav", "snd/b.wav"]
    assert feed.open_kinds() == ["audio", "video"]
    # Play on b: it is unpacked first
    feed.want("snd/b.wav")
    order = list(feed.in_order(["snd/a.wav", "snd/b.wav"], rel=str))
    assert order == ["snd/b.wav", "snd/a.wav"]
    feed.finish(False)


def test_the_baseline_opens_every_kind_and_drops_what_never_came(tmp_path):
    feed = ExtractFeed(str(tmp_path))
    feed.begin()
    feed.plan([("a.wav", 10), ("gone.wav", 10)])
    (tmp_path / "a.wav").write_bytes(b"1")
    (tmp_path / "pic.png").write_bytes(b"2")
    feed.landed("a.wav", final=True)
    checksums.generate_checksums(str(tmp_path))
    assert feed.open_kinds() == ["audio", "images"]
    assert [r.rel for r in feed.rows("audio")] == ["a.wav"]
    feed.finish(True)


def test_a_whole_stage_lands_without_a_stat_per_file(feed, monkeypatch):
    """Fallout writes 30,000 pictures in one stage: asking Windows for each
    one's date added over a minute to its extract."""
    for i in range(600):
        _write(feed.folder, "images/a/%03d.png" % i, b"%d" % i)
    _write(feed.folder, "images/a/half.png.part")
    _write(feed.folder, "images/.cache/x.png")
    old = _write(feed.folder, "images/old.png")
    since = time.time()
    os.utime(old, (since - 900, since - 900))
    feed.landed("images/a/000.png", final=True)
    asked = []
    real = os.path.getmtime
    monkeypatch.setattr(extract_feed.os.path, "getmtime",
                        lambda p: asked.append(os.path.basename(p)) or real(p))
    hashed = []
    md5 = checksums._stat_and_md5
    monkeypatch.setattr(checksums, "_stat_and_md5",
                        lambda p: hashed.append(p) or md5(p))
    feed.landed_tree("images", final=True, since=since)
    feed.settle()
    assert asked == ["old.png"]
    assert len(hashed) in (599, 600)        # 000.png may be hashing already
    rows = {r.rel: r for r in feed.rows("images")}
    assert sorted(rows) == ["images/a/%03d.png" % i for i in range(600)]
    assert all(r.md5 and r.final for r in rows.values())
