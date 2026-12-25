"""PAD-2453: the video quality report reads an image's clips, not all of it.

Alice's stick and a Pinball Brothers ISO are read in place, Lebowski's ZIP
member by member, and a Jersey Jack game from the unpacked copy kept of it,
which must come through untouched.
"""
import os
import re
import zipfile

import pytest

from pinball_decryptor.core import clonezilla_image, image_videos as iv
from pinball_decryptor.core import source_match, video_quality
from pinball_decryptor.core.clonezilla_image import BackupImage
from pinball_decryptor.plugins.dp import manufacturer as dp
from pinball_decryptor.plugins.jjp import pipeline as P
from pinball_decryptor.plugins.jjp.executor import (CommandError,
                                                    DockerExecutor)
from pinball_decryptor.plugins.pb import manufacturer as pb
from tests import _backup_fake as fake
from tests.test_pad2328_kept_game import (Exec, _write, game,  # noqa: F401
                                    make_iso, needs_holes, store)
from tests.test_pad2426_backups import _backup_files, _pack

EXTS = {".txt"}         # what the little test filesystem has under /game/text
KEPT = "/var/tmp/jjp_Wonka/sda3.raw"


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path / "cache" / "payloads"))
    yield tmp_path / "cache" / "partitions"
    assert not clonezilla_image._cache, "an unpacked partition was left behind"


@pytest.fixture
def backup(tmp_path):
    return _pack(tmp_path, _backup_files(fake.mini_ext4(), "split gz"), "iso")


def _tree(root):
    return sorted(os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/")
                  for d, _s, fs in os.walk(root) for f in fs)


# ---- a disk backup ------------------------------------------------------------

@pytest.mark.parametrize("dest,first", [("game", "game/text/readme.txt"),
                                        (".", "text/readme.txt")])
def test_a_backup_gives_its_clips_alone(tmp_path, backup, cache, dest, first):
    out = tmp_path / "out"
    n = iv.extract_backup_videos(backup, [("/nowhere", "x"), ("/game", dest)],
                                 str(out), exts=EXTS)
    got = _tree(out)
    assert n == len(got) and first in got
    assert all(f.endswith(".txt") for f in got)
    assert not list(cache.rglob("*.img"))


def test_the_partition_explorers_folder_names_are_unchanged(tmp_path, backup):
    with BackupImage(backup) as img:
        img.prepare(1)
        for name in ("", None):
            out = tmp_path / ("o%s" % name)
            img.extract_tree(1, "/game", str(out), top_name=name)
            assert (out / "game" / "text" / "readme.txt").exists()


def test_a_cancel_stops_a_backup_read(tmp_path, backup):
    with pytest.raises(source_match.Cancelled):
        iv.extract_backup_videos(backup, [("/game", ".")],
                                 str(tmp_path / "out"), cancel=lambda: True)


def test_an_image_it_cannot_read_gets_the_whole_extract(tmp_path):
    out = tmp_path / "out"
    (out / "sub").mkdir(parents=True)
    (out / "half.webm").write_bytes(b"x")
    said, ran = [], []

    def broken():
        raise ValueError("cut short")

    for read in (broken, lambda: 0):
        iv.clips_or_extract(read, lambda: ran.append(os.listdir(out)),
                            str(out), lambda t, lvl="info": said.append(t))
    assert ran == [[], []] and "cut short" in said[0]
    iv.clips_or_extract(lambda: 3, lambda: ran.append(1), str(out))
    assert len(ran) == 2


def test_a_cancel_never_starts_the_whole_extract(tmp_path):
    def read():
        raise source_match.Cancelled()
    with pytest.raises(source_match.Cancelled):
        iv.clips_or_extract(read, lambda: pytest.fail("extracted"),
                            str(tmp_path))


# ---- each maker ---------------------------------------------------------------

def test_a_pinball_brothers_iso_keeps_its_folders(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(pb, "detect_iso_game", lambda p: None)
    monkeypatch.setattr(iv, "extract_backup_videos",
                        lambda i, trees, out, **k: seen.update(t=trees) or 1)
    pb.PBManufacturer().extract_videos("x.iso", str(tmp_path))
    assert seen["t"] == [("/game", "game"), ("/opt/game", "game")]


def test_alice_lands_where_extract_puts_it(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(dp, "detect_game", lambda p: "aaiw")
    monkeypatch.setattr(iv, "extract_backup_videos",
                        lambda i, trees, out, **k: seen.update(t=trees) or 1)
    dp.DutchPinballManufacturer().extract_videos("x.img", str(tmp_path))
    assert seen["t"] == [(dp.GAME_DB["aaiw"]["asset_subtree"], ".")]


def test_lebowski_brings_a_clips_sound_for_its_length(tmp_path, monkeypatch):
    z = str(tmp_path / "TBL.zip")
    with zipfile.ZipFile(z, "w") as f:
        for n in ("a/One.cdmd", "a/one.wav", "a/other.wav", "b/two.cdmd",
                  "../out.cdmd", "a/pic.png"):
            f.writestr(n, b"x")
    monkeypatch.setattr(dp, "detect_game", lambda p: "tbl")
    said, out = [], tmp_path / "out"
    out.mkdir()
    dp.DutchPinballManufacturer().extract_videos(
        z, str(out), log=lambda t, lvl="info": said.append(t))
    assert _tree(out) == ["a/One.cdmd", "a/one.wav", "b/two.cdmd", "out.cdmd"]
    assert not (tmp_path / "out.cdmd").exists()
    assert said == ["3 video clip(s) read."]


# ---- measuring side by side ---------------------------------------------------

def test_clips_are_probed_ahead_and_stay_in_order(monkeypatch):
    class Q:
        def __init__(self, path):
            self.error = path.endswith("bad.webm")

    probed = []
    monkeypatch.setattr(video_quality, "quality_of_file", Q)
    monkeypatch.setattr(iv, "probe_ahead", lambda ps, *a: probed.extend(ps))
    monkeypatch.setattr(iv, "clip_quality", lambda path, rel, q: rel)
    rels = ["%03d%s.webm" % (i, "bad" if i % 2 else "") for i in range(70)]
    clips = {r: "/c/" + r for r in rels}
    assert list(iv._qualities(clips, rels, lambda: False)) == rels
    assert probed == ["/c/" + r for r in rels if "bad" in r]
    assert list(iv._qualities(clips, rels, lambda: True)) == []


# ---- Jersey Jack: the scan ----------------------------------------------------

def test_the_scan_never_opens_what_is_not_a_clip():
    src = P._DECRYPT_SCRIPT
    at = src.index("    if VIDEOS_ONLY:\n")
    assert at < src.index('print("TOTAL_FILES={{}}".format(len(all_files))', at)
    assert at < src.index("pool.imap_unordered(_scan_one, all_files")
    cut = src[at:src.index("    if not HAS_FL_DAT or shared_files", at)]
    code = "if 1:\n" + cut.replace("{{", "{").replace("}}", "}")
    files = [("/e/a.WEBM", "a.WEBM"), ("/e/b.png", "b.png")]
    for only, want in ((True, files[:1]), (False, files)):
        ns = {"os": os, "VIDEOS_ONLY": only, "VIDEO_EXTS": (".webm",),
              "all_files": files}
        exec(code, ns)
        assert ns["all_files"] == want


# ---- Jersey Jack: the kept game -----------------------------------------------

class InPlace(Exec):
    """Exec, with a kept game that answers ``path``."""
    mounts = True

    def run(self, cmd, timeout=0):
        out = super().run(cmd, timeout)
        if " path " in cmd:
            if not self.kept:
                raise CommandError(cmd, 1, "")
            return "Kept: %s\n" % KEPT
        if "noload" in cmd and not self.mounts:
            raise CommandError(cmd, 32, "bad superblock")
        return out

    def stream(self, cmd, timeout=0):
        yield from super().stream(cmd, timeout)
        if " keep " in cmd:
            self.kept = True


def _check(monkeypatch, ex, videos_only=True):
    p = _write(monkeypatch, ex, P.StandaloneDecryptPipeline)
    p.videos_only = videos_only
    p._check_cancel = lambda: None
    p._kept_in_place = p.mount_point = None
    return p


def _harms(ex):
    """The commands that could change, move or let go of the kept game."""
    return [c for c in ex.ran if KEPT in c
            and re.search(r"\brm\b|\bmv\b|losetup -d|e2fsck|fuser", c)]


def test_a_check_reads_the_kept_game_where_it_is(monkeypatch):
    ex = InPlace(kept=True)
    p = _check(monkeypatch, ex)
    p._phase_extract()
    p._phase_mount()
    p._phase_cleanup_standalone()
    assert p._raw_img_path is None
    assert not ex.did(" take ") and not ex.did("partclone.restore -C")
    mounted = [c for c in ex.ran if KEPT in c and "mount -o" in c]
    assert len(mounted) == 1 and "-o loop,ro,noload " in mounted[0]
    assert not _harms(ex)


def test_a_first_check_keeps_the_game_without_a_second_copy(monkeypatch):
    ex = InPlace(kept=False)
    p = _check(monkeypatch, ex)
    p._phase_extract()
    assert ex.did("partclone.restore -C") and "--move" in ex.did(" keep ")[0]
    assert len(ex.did(" keep ")) == 1
    assert p._kept_in_place == KEPT and p._raw_img_path is None


def test_no_room_to_keep_it_reads_the_working_copy(monkeypatch):
    ex = InPlace(kept=False, room=False)
    p = _check(monkeypatch, ex)
    p._phase_extract()
    assert p._kept_in_place is None and p._raw_img_path


def test_a_kept_game_that_will_not_open_in_place_is_copied(monkeypatch):
    ex = InPlace(kept=True)
    ex.mounts = False
    p = _check(monkeypatch, ex)
    p._phase_extract()
    p._phase_mount()
    assert ex.did(" take ") and p._kept_in_place is None
    assert p._raw_img_path and p._raw_img_path != KEPT
    assert not ex.did(" drop ") and not _harms(ex)


def test_a_whole_extract_and_a_mac_work_as_before(monkeypatch):
    ex = InPlace(kept=True)
    p = _check(monkeypatch, ex, videos_only=False)
    p._phase_extract()
    assert ex.did(" take ") and not ex.did(" path ")
    p = _check(monkeypatch, DockerExecutor.__new__(DockerExecutor))
    assert not p._find_kept_game() and not p._move_to_kept()


# ---- the store ----------------------------------------------------------------

@needs_holes
def test_path_names_the_kept_game_and_no_other(game, store, capsys):  # noqa: F811
    iso, raw, base = game
    assert store.kept_path(iso, base) is None
    assert store.keep(iso, raw, base)
    kept = os.path.join(base, "sda3.raw")
    before = os.stat(kept).st_mtime_ns
    assert store.kept_path(iso, base) == os.path.realpath(kept)
    assert os.stat(kept).st_mtime_ns == before
    make_iso(iso, b"second game" * 300)
    assert store.kept_path(iso, base) is None


@needs_holes
def test_a_moved_game_is_the_kept_one_and_takes_no_room(game, tmp_path, store):  # noqa: F811
    iso, raw, base = game
    data, ino = open(raw, "rb").read(), os.stat(raw).st_ino
    assert store.keep(iso, raw, base, spare=10, room=10, move=True)
    kept = os.path.join(base, "sda3.raw")
    assert os.stat(kept).st_ino == ino and not os.path.exists(raw)
    assert store.state(iso, base) == "same"
    out = tmp_path / "out.img"
    assert store.take(iso, str(out), base) and out.read_bytes() == data


@needs_holes
def test_a_game_that_could_not_be_kept_stays_with_the_run(
        game, store, monkeypatch):  # noqa: F811
    iso, raw, base = game
    assert not store.keep(iso, raw, base, spare=10, room=9, move=True)
    assert os.path.exists(raw)
    monkeypatch.setattr(store, "stamp", lambda *a: False)
    assert not store.keep(iso, raw, base, move=True)
    assert os.path.exists(raw)
    assert not os.path.exists(os.path.join(base, "sda3.raw"))


@needs_holes
def test_another_disk_gets_a_copy(game, store, monkeypatch):  # noqa: F811
    iso, raw, base = game
    monkeypatch.setattr(store, "_same_disk", lambda *a: False)
    assert store.keep(iso, raw, base, move=True)
    assert os.path.exists(raw) and store.state(iso, base) == "same"
