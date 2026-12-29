"""PAD-2647: a Write reads only the files that moved since the last check,
not every file of the extract again."""

import hashlib
import os
import threading
import types

import pytest

from pinball_decryptor.core import checksums, hashcache
from pinball_decryptor.core.checksums import modified_files
from pinball_decryptor.plugins.jjp import pipeline as jjp


def _md5(data):
    return hashlib.md5(data).hexdigest()


@pytest.fixture
def reads(monkeypatch):
    """The names of the files whose bytes were read, in no set order."""
    seen, lock, real = [], threading.Lock(), checksums.md5_file

    def md5_file(path):
        with lock:
            seen.append(os.path.basename(path))
        return real(path)
    monkeypatch.setattr(checksums, "md5_file", md5_file)
    return seen


def _files(folder, n=20):
    base = {}
    for i in range(n):
        rel = f"edata/s{i:02d}.ogg"
        path = folder / rel
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"sound %02d" % i)
        base[rel] = _md5(b"sound %02d" % i)
    return base


def _jjp(folder):
    p = types.SimpleNamespace(
        assets_folder=str(folder), changed_files=None, cancelled=False, lines=[],
        on_progress=lambda *a: None)
    p.log = lambda msg, level="info": p.lines.append(msg)
    p._project_bytes = p._hold_changed_files = lambda *a: None      # PAD-2672
    return p


def _jjp_extract(folder):
    """An extract by JJP's own baseline writer."""
    base = _files(folder)
    jjp.DecryptionPipeline._write_checksums_parallel(_jjp(folder), str(folder))
    return base


def _scan(folder):
    p = _jjp(folder)
    jjp.ModPipeline._phase_scan(p)
    return p


def test_jjp_first_write_reads_only_the_changed_file(tmp_path, reads):
    _jjp_extract(tmp_path)
    (tmp_path / "edata/s03.ogg").write_bytes(b"my own sound")
    reads.clear()
    p = _scan(tmp_path)
    assert reads == ["s03.ogg"]
    assert [rel for rel, _ in p.changed_files] == ["edata/s03.ogg"]
    assert any("Checking 1 new or changed file. The other 19 were" in line for line in p.lines)


def test_jjp_next_write_still_finds_an_older_change(tmp_path, reads):
    _jjp_extract(tmp_path)
    (tmp_path / "edata/s03.ogg").write_bytes(b"my own sound")
    _scan(tmp_path)
    (tmp_path / "edata/s07.ogg").write_bytes(b"another one")
    reads.clear()
    p = _scan(tmp_path)
    assert reads == ["s07.ogg"]
    # listed in the order the folder is walked, which Linux does not sort
    assert sorted(rel for rel, _ in p.changed_files) == ["edata/s03.ogg", "edata/s07.ogg"]


def test_jjp_older_extract_is_read_in_full_once(tmp_path, reads):
    _jjp_extract(tmp_path)
    os.remove(tmp_path / hashcache.CACHE_FILE)
    reads.clear()
    p = _scan(tmp_path)
    assert len(reads) == 20 and p.changed_files == []
    assert "Checking 20 files for changes..." in p.lines
    reads.clear()
    _scan(tmp_path)
    assert reads == []


def test_jjp_same_size_edit_is_found(tmp_path):
    _jjp_extract(tmp_path)
    path = tmp_path / "edata/s05.ogg"
    st = os.stat(path)
    path.write_bytes(b"SOUND 05")
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns - 10**10))   # an OLDER file copied in
    assert [rel for rel, _ in _scan(tmp_path).changed_files] == ["edata/s05.ogg"]


def test_jjp_put_back_original_is_unchanged(tmp_path):
    _jjp_extract(tmp_path)
    path = tmp_path / "edata/s05.ogg"
    path.write_bytes(b"mine")
    assert _scan(tmp_path).changed_files
    path.write_bytes(b"sound 05")
    assert _scan(tmp_path).changed_files == []


def test_jjp_edit_made_while_extracting_is_not_taken_for_the_original(tmp_path):
    """The decrypt hashed the bytes it wrote; the user's edit came before the
    baseline was. Its stat must not be remembered with the original's md5."""
    base = _files(tmp_path)
    (tmp_path / ".checksums.edata.md5").write_text(
        "".join(f"{md5}  ./{rel}\n" for rel, md5 in base.items()), encoding="utf-8")
    (tmp_path / "edata/s02.ogg").write_bytes(b"edited early")
    p = _jjp(tmp_path)
    p._edata_checksum_partial = True
    jjp.DecryptionPipeline._write_checksums_parallel(p, str(tmp_path))
    assert [rel for rel, _ in _scan(tmp_path).changed_files] == ["edata/s02.ogg"]


def test_jjp_feed_fills_the_cache(tmp_path, reads, monkeypatch):
    """The usual extract: the feed saw each file land, so none is read twice."""
    base = _files(tmp_path)
    (tmp_path / ".checksums.edata.md5").write_text(
        "".join(f"{md5}  ./{rel}\n" for rel, md5 in base.items()), encoding="utf-8")
    known = {}
    for rel, md5 in base.items():
        st = os.stat(tmp_path / rel)
        known[rel] = (st.st_size, st.st_mtime_ns, md5, True)
    (tmp_path / "edata/s02.ogg").write_bytes(b"edited early")
    monkeypatch.setattr(jjp, "active_feed", lambda _d: types.SimpleNamespace(
        all_listed=lambda: None, known=lambda: known))
    p = _jjp(tmp_path)
    p._edata_checksum_partial = True
    jjp.DecryptionPipeline._write_checksums_parallel(p, str(tmp_path))
    reads.clear()
    assert [rel for rel, _ in _scan(tmp_path).changed_files] == ["edata/s02.ogg"]
    assert reads == ["s02.ogg"]


def test_missing_is_left_out_and_unreadable_raises(tmp_path, monkeypatch):
    base = _files(tmp_path, 3)
    os.remove(tmp_path / "edata/s01.ogg")
    assert modified_files(str(tmp_path), base) == []
    os.remove(tmp_path / hashcache.CACHE_FILE)

    def boom(_path):
        raise PermissionError("locked")
    monkeypatch.setattr(checksums, "md5_file", boom)
    with pytest.raises(PermissionError):
        modified_files(str(tmp_path), base)


def test_cancel_stops_the_scan(tmp_path):
    _jjp_extract(tmp_path)
    p = _jjp(tmp_path)
    p.cancelled = True
    with pytest.raises(jjp.PipelineError, match="Canceled"):
        jjp.ModPipeline._phase_scan(p)


@pytest.mark.parametrize("module", [
    "ap.pipeline", "bof.pipeline", "dp.pipeline", "dp.alice", "jjp.pipeline",
    "pb.pipeline", "pedretti.pipeline", "pedretti.totan", "spooky.pipeline"])
def test_no_write_hashes_the_whole_extract_itself(module):
    path = os.path.join(os.path.dirname(checksums.__file__), "..", "plugins",
                        *module.split(".")) + ".py"
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert "modified_files(" in text and "md5_file(" not in text
