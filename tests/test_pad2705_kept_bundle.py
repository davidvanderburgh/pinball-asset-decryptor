"""PAD-2705: the project a card carries is kept packed between builds, and only what changed is packed again
(core/kept_bundle, core/project_bundle.assemble_kept)."""
import hashlib
import inspect
import json
import os
import shutil
import subprocess
import sys
import wave

import pytest

from pinball_decryptor.core import audio, hidden_data, kept_bundle as KB, project_bundle as PB, project_ops

WORDS = [("your home folder", "C:\\Users\\somebody")]
needs_ffmpeg = pytest.mark.skipif(not (audio.find_ffmpeg() and audio.find_ffprobe()), reason="needs ffmpeg")


def _old(path, ago=3600):
    """As if saved an hour ago: a file saved this very second is not remembered."""
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns - ago * 10 ** 9))


def _file(path, data, ago=3600):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    _old(path, ago)


def _wav(path, freq):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(b"".join(((i * freq) % 20000 - 10000).to_bytes(2, "little", signed=True) for i in range(5000)))
    _old(path)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(PB, "personal_words", lambda: list(WORDS))
    p = tmp_path / "proj"
    for i in range(6):
        _file(str(p / "modes" / ("part%d.dat" % i)), b"part %d " % i * 500)
    _file(str(tmp_path / "picked" / "shot.txt"), b"a picked file")
    _file(str(p / ".staged_changes.json"), json.dumps(
        {"image": {"images/a.png": str(tmp_path / "picked" / "shot.txt")}}).encode())
    return str(p)


@pytest.fixture
def packed(monkeypatch):
    """Every file packed, by name."""
    seen, real = [], PB._Pieces._pack
    monkeypatch.setattr(PB._Pieces, "_pack", lambda self, path, media: seen.append(os.path.basename(path))
                        or real(self, path, media))
    return seen


def _build(project, tmp_path, log=None):
    work = str(tmp_path / "work")
    man, folder, keep = PB.assemble_kept(project, work, log=log)
    if keep is not None:
        keep.close()
    return man, folder


def _same_as_new(project, tmp_path, folder):
    """The kept bundle is what a bundle made from nothing is, byte for byte."""
    new = str(tmp_path / "from_nothing")
    PB.assemble(project, new)
    assert sorted(os.listdir(new)) == sorted(os.listdir(folder))
    for n in os.listdir(new):
        with open(os.path.join(new, n), "rb") as a, open(os.path.join(folder, n), "rb") as b:
            assert a.read() == b.read(), n


def test_a_second_build_packs_nothing_again(project, tmp_path, packed):
    said = []
    _man, folder = _build(project, tmp_path)
    assert folder == os.path.join(KB.home(project), "bundle")
    assert len(packed) == 7
    del packed[:]
    _build(project, tmp_path, log=lambda t, *a: said.append(t))
    assert packed == []
    assert any("none was packed again" in t for t in said)
    _same_as_new(project, tmp_path, folder)


def test_only_the_changed_file_is_packed(project, tmp_path, packed):
    _build(project, tmp_path)
    del packed[:]
    _file(os.path.join(project, "modes", "part3.dat"), b"PART 3 " * 500, ago=1800)     # the same size
    said = []
    _man, folder = _build(project, tmp_path, log=lambda t, *a: said.append(t))
    assert packed == ["part3.dat"]
    assert any(t.startswith("1 of them changed") for t in said)
    _same_as_new(project, tmp_path, folder)


def test_a_picked_file_that_changed_is_packed(project, tmp_path, packed):
    _build(project, tmp_path)
    del packed[:]
    _file(str(tmp_path / "picked" / "shot.txt"), b"another picked file")
    _man, folder = _build(project, tmp_path)
    assert packed == ["shot.txt"]
    _same_as_new(project, tmp_path, folder)


def test_a_file_put_in_its_place_with_the_same_time_is_packed(project, tmp_path, packed):
    _build(project, tmp_path)
    del packed[:]
    p = os.path.join(project, "modes", "part1.dat")
    st = os.stat(p)
    _file(p + ".new", b"PART 1 " * 500)
    os.utime(p + ".new", ns=(st.st_atime_ns, st.st_mtime_ns))
    os.replace(p + ".new", p)
    assert KB.stamp(p)[:2] == [st.st_size, st.st_mtime_ns]
    _man, folder = _build(project, tmp_path)
    assert packed == ["part1.dat"]
    _same_as_new(project, tmp_path, folder)


def test_a_file_saved_this_moment_is_packed_again_next_time(project, tmp_path, packed):
    _file(os.path.join(project, "modes", "part2.dat"), b"new", ago=0)
    _build(project, tmp_path)
    del packed[:]
    _build(project, tmp_path)
    assert packed == ["part2.dat"]


def test_a_removed_files_piece_goes(project, tmp_path):
    man, folder = _build(project, tmp_path)
    piece = next(e["piece"] for e in man["files"] if e["rel"] == "modes/part4.dat")
    os.remove(os.path.join(project, "modes", "part4.dat"))
    _file(os.path.join(folder, "7.part"), b"left by a stopped Write")
    _man, folder = _build(project, tmp_path)
    assert piece not in os.listdir(folder) and "7.part" not in os.listdir(folder)
    _same_as_new(project, tmp_path, folder)


@pytest.mark.parametrize("harm", ["missing", "short"])
def test_a_harmed_piece_is_made_again(project, tmp_path, packed, harm):
    man, folder = _build(project, tmp_path)
    del packed[:]
    piece = os.path.join(folder, next(e["piece"] for e in man["files"] if e["rel"] == "modes/part0.dat"))
    os.remove(piece)
    if harm == "short":
        _file(piece, b"pa")
    _man, folder = _build(project, tmp_path)
    assert packed == ["part0.dat"]
    _same_as_new(project, tmp_path, folder)


@pytest.mark.parametrize("text", ["", "{", "[]", '{"recipe": 1}', '{"recipe": 1, "files": 3}'])
def test_a_harmed_index_starts_again(project, tmp_path, packed, text):
    _build(project, tmp_path)
    del packed[:]
    with open(os.path.join(KB.home(project), "index.json"), "w") as f:
        f.write(text)
    _man, folder = _build(project, tmp_path)
    assert len(packed) == 7
    _same_as_new(project, tmp_path, folder)


def test_a_new_recipe_starts_again(project, tmp_path, packed, monkeypatch):
    _build(project, tmp_path)
    del packed[:]
    monkeypatch.setattr(KB, "RECIPE", KB.RECIPE + 1)
    _build(project, tmp_path)
    assert len(packed) == 7


# ---- the search for personal details
def test_a_personal_detail_is_refused_every_time(project, tmp_path):
    _file(os.path.join(project, "modes", "note.dat"), b"made in c:\\users\\SOMEBODY\\desk")
    for _ in range(3):
        with pytest.raises(PB.BundleError, match="note.dat"):
            _build(project, tmp_path)
    os.remove(os.path.join(project, "modes", "note.dat"))
    _build(project, tmp_path)                           # and its folder was let go


def test_a_new_personal_word_is_looked_for_in_kept_pieces(project, tmp_path, monkeypatch):
    _build(project, tmp_path)
    monkeypatch.setattr(PB, "personal_words", lambda: WORDS + [("this computer's name", "part 5")])
    with pytest.raises(PB.BundleError, match="part5.dat"):
        _build(project, tmp_path)


def test_kept_pieces_are_not_read_again(project, tmp_path, monkeypatch):
    _build(project, tmp_path)
    found, real = [], PB.privacy_problems

    def look(folder, words=None, clean=None):
        found.append(sorted(n for n in os.listdir(folder) if n not in clean))
        return real(folder, words, clean)
    monkeypatch.setattr(PB, "privacy_problems", look)
    _build(project, tmp_path)
    assert found == [[PB.MANIFEST]]


# ---- a Write never fails for it
def test_two_writes_at_once(project, tmp_path):
    held = KB.open_for(project)
    try:
        man, folder = _build(project, tmp_path)
        assert folder == str(tmp_path / "work") and len(man["files"]) == 7
        KB.drop(project)
        assert os.path.isdir(KB.home(project))          # in use: left alone
    finally:
        held.close()
    KB.drop(project)
    assert not os.path.exists(KB.home(project))


def test_short_of_room_nothing_is_kept(project, tmp_path, monkeypatch):
    _build(project, tmp_path)
    monkeypatch.setattr(shutil, "disk_usage", lambda p: type("U", (), {"free": KB.MARGIN - 1})())
    _man, folder = _build(project, tmp_path)
    assert folder == str(tmp_path / "work")
    assert not os.path.exists(KB.home(project))


def test_a_folder_that_cannot_be_written(project, tmp_path, monkeypatch):
    def full(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(KB.Kept, "save", full)
    man, folder = _build(project, tmp_path)
    assert folder == str(tmp_path / "work") and len(man["files"]) == 7


def test_a_quote_in_the_path_is_not_for_the_card_writer():
    assert not KB._reachable('/home/me/my "best" game/x')


@pytest.mark.skipif(sys.platform != "win32", reason="Windows paths")
def test_a_network_or_very_long_path_is_not_kept():
    assert not KB._reachable("\\\\nas\\pinball\\proj")
    assert not KB._reachable("C:\\" + "d" * 200)
    assert KB._reachable("C:\\proj\\.write_cache\\project")


def test_a_stopped_build_leaves_no_half_piece(project, tmp_path, monkeypatch):
    real, n = PB._copy_hashed, []

    def stop(src, dst):
        n.append(1)
        if len(n) == 3:
            with open(dst, "wb") as f:
                f.write(b"half")
            raise KeyboardInterrupt
        return real(src, dst)
    monkeypatch.setattr(PB, "_copy_hashed", stop)
    with pytest.raises(KeyboardInterrupt):
        _build(project, tmp_path)
    monkeypatch.setattr(PB, "_copy_hashed", real)
    folder = os.path.join(KB.home(project), "bundle")
    for name in os.listdir(folder):
        if len(name) == 64:
            with open(os.path.join(folder, name), "rb") as f:
                assert hashlib.sha256(f.read()).hexdigest() == name
    _man, folder = _build(project, tmp_path)
    _same_as_new(project, tmp_path, folder)


# ---- pictures, clips and sounds
@needs_ffmpeg
def test_sounds_are_made_into_flac_once(project, tmp_path, packed):
    for i in range(4):
        _wav(os.path.join(project, "modes", "s%d.wav" % i), 40 + i)
    man, folder = _build(project, tmp_path)
    assert sum(1 for e in man["files"] if e.get("flac")) == 4
    del packed[:]
    _wav(os.path.join(project, "modes", "s1.wav"), 90)
    _man, folder = _build(project, tmp_path)
    assert packed == ["s1.wav"]
    _same_as_new(project, tmp_path, folder)
    back = str(tmp_path / "back")
    PB.restore_files(folder, back)
    for i in range(4):
        with wave.open(os.path.join(project, "modes", "s%d.wav" % i)) as a, \
                wave.open(os.path.join(back, "modes", "s%d.wav" % i)) as b:
            assert a.readframes(a.getnframes()) == b.readframes(b.getnframes())


@needs_ffmpeg
def test_a_sound_that_could_not_be_made_into_flac_is_tried_again(project, tmp_path, packed, monkeypatch):
    _wav(os.path.join(project, "modes", "s.wav"), 40)
    real = PB._to_flac
    monkeypatch.setattr(PB, "_to_flac", lambda src, dst: False)
    _build(project, tmp_path)
    monkeypatch.setattr(PB, "_to_flac", real)
    del packed[:]
    man, _folder = _build(project, tmp_path)
    assert packed == ["s.wav"]
    assert next(e for e in man["files"] if e["rel"] == "modes/s.wav")["flac"]


def test_a_clip_that_could_not_be_read_is_tried_again(project, tmp_path, packed, monkeypatch):
    _file(os.path.join(project, "modes", "c.mp4"), b"a clip")
    monkeypatch.setattr(hidden_data, "_media_tags", lambda path: None)     # no ffprobe
    _build(project, tmp_path)
    monkeypatch.setattr(hidden_data, "_media_tags", lambda path: [])
    del packed[:]
    _build(project, tmp_path)
    assert packed == ["c.mp4"]
    del packed[:]
    _build(project, tmp_path)
    assert packed == []


def test_a_changed_way_of_packing_needs_a_new_recipe():
    """A piece already packed is used as it is. When how one is made changes, so that the old ones are not good
    enough, add one to kept_bundle.RECIPE; then put the new hash here."""
    parts = [PB._Pieces._pack_media, PB._to_flac, PB._pcm_codec, PB.privacy_problems, PB.personal_words]
    parts += [getattr(hidden_data, n) for n in (
        "_look", "_picture_found", "_media_found", "_personal_tag", "_media_tags", "clean_copy", "_clean_picture",
        "_jpeg", "_png", "_gif", "_webp", "_resave", "_clean_media")]
    text = "\n".join(" ".join(inspect.getsource(p).split()) for p in parts)
    assert (KB.RECIPE, hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]) == (1, "5163a06c1219f3b4")


# ---- the Writes that use it
def test_save_as_leaves_it_behind(project, tmp_path):
    _build(project, tmp_path)
    _file(os.path.join(project, ".write_cache", "audio_staged.json"), b"{}")
    rels = [rel.replace("\\", "/") for _p, rel in project_ops.iter_fork_files(project)]
    assert ".write_cache/audio_staged.json" in rels
    assert not [r for r in rels if r.startswith(".write_cache/project/")]


# ---- the original card's own bytes, which go on beside the project (Spike 2)
class _Tree:
    def __init__(self, files):
        self.files, self.read = files, []

    def get(self, path):
        data = self.files.get(path)
        return None if data is None else ("file", {"size": len(data), "path": path, "mode": 0o100644, "uid": 0,
                                                   "gid": 0}, ())

    def chunks(self, node):
        self.read.append(node["path"])
        yield 0, self.files[node["path"]]


@pytest.fixture
def card(tmp_path, monkeypatch):
    from pinball_decryptor.core import remote_send as RS
    stock = str(tmp_path / "stock.raw")
    _file(stock, b"the card")
    src = _Tree({"/games/a.mp4": b"A" * 900, "/games/b.mp4": b"B" * 800})
    ops = [RS.Op("put", "/games/a.mp4"), RS.Op("put", "/games/b.mp4"), RS.Op("put", "/games/new.mp4"),
           RS.Op("patch", "/games/image.bin", ranges=[(8, b"new", b"old")])]
    plan = type("P", (), {"source": stock, "ops": ops, "trees": {RS.GAMES: (None, src), RS.ROOT: (None, src)},
                          "close": lambda self: None})()
    monkeypatch.setattr(RS, "_open_spike2", lambda *a, **k: plan)
    return plan, src


def _undo(project, tmp_path):
    from pinball_decryptor.plugins.stern import project_on_card as POC
    keep = KB.open_for(project)
    try:
        return POC._undo_kept("card.raw", {}, str(tmp_path / "undo"), None, keep)
    finally:
        keep.close()


def test_the_original_cards_files_are_read_once(project, tmp_path, card):
    from pinball_decryptor.plugins.stern import project_on_card as POC
    plan, src = card
    first, size, folder = _undo(project, tmp_path)
    assert src.read == ["/games/a.mp4", "/games/b.mp4"] and folder == os.path.join(KB.home(project), "undo")
    del src.read[:]
    assert _undo(project, tmp_path) == (first, size, folder) and src.read == []
    new = str(tmp_path / "new")
    assert POC.undo_entries("card.raw", {}, new, None) == (first, size)
    assert sorted(os.listdir(new)) == sorted(os.listdir(folder))
    del src.read[:], plan.ops[1]                        # b.mp4 is the original's again: its bytes go
    assert _undo(project, tmp_path)[1] == 903 and src.read == []
    assert len(os.listdir(folder)) == 2
    _file(plan.source, b"another card")                 # the same path, another card
    _undo(project, tmp_path)
    assert src.read == ["/games/a.mp4"]


def test_the_projects_own_folder_never_holds_the_original_cards_files(project, tmp_path, card):
    _man, folder = _build(project, tmp_path)
    before = sorted(os.listdir(folder))
    _undo(project, tmp_path)
    assert sorted(os.listdir(folder)) == before
    keep = KB.open_for(project)                         # and both are remembered in the one index
    try:
        assert keep.had and keep.undo.kept()["files"]
    finally:
        keep.close()


def test_short_of_room_the_original_cards_files_go_to_the_temp_folder(project, tmp_path, card, monkeypatch):
    monkeypatch.setattr(shutil, "disk_usage", lambda p: type("U", (), {"free": KB.MARGIN})())
    entries, size, folder = _undo(project, tmp_path)
    assert folder == str(tmp_path / "undo") and size == 1703 and len(entries) == 4
    assert os.listdir(os.path.join(KB.home(project), "undo")) == []


class _Maker:
    key = "ap"


def test_the_other_makers_writes_use_it(project, tmp_path, packed, monkeypatch):
    from pinball_decryptor.core import project_carrier as PC
    monkeypatch.setattr(PC, "level", lambda p: "full")
    outs = []
    for _ in range(2):
        c = PC.Carrier(project, _Maker())
        try:
            zipped = c.packed()
            folder = str(tmp_path / ("read%d" % len(outs)))
            shutil.unpack_archive(zipped, folder, "zip")
            back = str(tmp_path / ("back%d" % len(outs)))
            PB.restore_files(folder, back)
            outs.append(sorted(os.listdir(folder)))
            for i in range(6):
                with open(os.path.join(back, "modes", "part%d.dat" % i), "rb") as f:
                    assert f.read() == b"part %d " % i * 500
        finally:
            c.close()
        assert os.path.isfile(os.path.join(KB.home(project), "bundle", PB.MANIFEST))
        if len(outs) == 1:
            assert len(packed) == 7
            del packed[:]
    assert packed == [] and outs[0] == outs[1]
    monkeypatch.setattr(PC, "level", lambda p: "standard")
    c = PC.Carrier(project, _Maker())
    try:
        c.packed()
    finally:
        c.close()
    assert not os.path.exists(KB.home(project))         # its settings only: the packed project goes
