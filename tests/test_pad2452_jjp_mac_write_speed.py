"""PAD-2452: a Jersey Jack Write on a Mac in minutes, with the same bytes out."""
import io
import os
import random
import subprocess
import sys
import wave
import re
import zlib
from types import SimpleNamespace

import pytest

from pinball_decryptor.plugins.jjp import audio, crypto, crypto_v3 as v3, executor as X, pipeline as P

M32 = 0xFFFFFFFF


# ------------------------------------------------- the loops the fast code replaced
def _crc_bytes(data, crc):
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ (0xEDB88320 if crc & 1 else 0)
    return crc


SIZES = [0, 1, 3, 4, 5, 1023, 32764, 32768, 32771, 33792, 70001]


@pytest.mark.parametrize("size", SIZES)
def test_the_fast_keystream_is_the_plain_one(size, monkeypatch):
    pytest.importorskip("numpy")
    data = random.Random(size).randbytes(size)
    out = []
    for blocked in (False, True):
        if blocked:
            monkeypatch.setattr(crypto, "_numpy", lambda: None)
        prng = v3._seeded_prng("/jjpe/gen1/Sonic/edata/%d.webm" % size, "Sonic")
        first = crypto.xor_keystream(data, prng)
        # what follows must go on from the same place
        out.append((bytes(first), bytes(crypto.xor_keystream(b"\0" * 64, prng))))
    assert out[0] == out[1]


@pytest.mark.parametrize("size", [0, 1, 7, 4096, 70001])
def test_the_crc_helpers_are_the_byte_loops(size):
    data = random.Random(size).randbytes(size)
    assert crypto._crc32_partial(data) == _crc_bytes(data, M32)
    for crc in (0, M32, 0x12345678):
        assert crypto._crc32_reverse(_crc_bytes(data, crc), data) == crc


def test_a_scheme_3_file_is_rebuilt_the_same_with_and_without_numpy(monkeypatch):
    pytest.importorskip("numpy")
    path, rnd = "/jjpe/gen1/Sonic/edata/sound/a.wav", random.Random(1)
    old, new = _wav(2, 2, 25000), _wav(2, 2, 25000, seed=9)
    buf = bytearray(rnd.randbytes(216) + old + rnd.randbytes(77))
    v3._unshuffle(buf, 216)
    enc = bytes(crypto.xor_keystream(bytes(buf), v3._seeded_prng(path, "Sonic")))
    fast = v3.reencrypt_asset(enc, new, path, "Sonic")
    given = v3.reencrypt_asset(enc, new, path, "Sonic", filler_size=216,
                               plain=v3.decrypt_plaintext(enc, path, "Sonic"))
    monkeypatch.setattr(crypto, "_numpy", lambda: None)
    plain = v3.reencrypt_asset(enc, new, path, "Sonic")
    assert fast == plain == given
    first = fast[0] if isinstance(fast, tuple) else fast
    assert len(first) == len(enc) and zlib.crc32(first) == zlib.crc32(enc)


# ------------------------------------------------------------------------ sounds
def _wav(sw, ch, frames=701, rate=44100, seed=0):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(sw)
        w.setframerate(rate)
        w.writeframes(random.Random(seed * 100 + sw * 10 + ch).randbytes(frames * sw * ch))
    return b.getvalue()


@pytest.mark.parametrize("src_sw", [1, 2, 3, 4])
@pytest.mark.parametrize("src_ch", [1, 2, 6])
def test_a_sound_converts_the_same_with_and_without_numpy(src_sw, src_ch, monkeypatch):
    pytest.importorskip("numpy")
    data = _wav(src_sw, src_ch)
    src = audio.detect_wav_format(data)
    targets = [dict(src, sampwidth=s, nchannels=c) for s in (1, 2, 3, 4) for c in (1, 2)]

    def convert():
        out = []
        for t in targets:
            try:
                out.append(audio.convert_wav_python(data, src, t))
            except Exception as e:                      # noqa: BLE001 - the same refusal both ways
                out.append(type(e))
        return out
    fast = convert()
    monkeypatch.setattr(audio, "_convert_samples_numpy", lambda *a: None)
    assert fast == convert()


# ------------------------------------------------------ one container call a file
class Shell:
    """The Mac's executor: remembers the commands and answers like debugfs."""
    shares_host_tmp = True

    def __init__(self, tmp, answer):
        self.tmp, self.answer, self.ran = str(tmp), answer, []

    def host_tmp_dir(self):
        return self.tmp

    def to_exec_path(self, p):
        return "/tmp/" + os.path.basename(p)

    def run(self, cmd, timeout=None):
        self.ran.append(cmd)
        return self.answer(self, cmd)


def _pipe(ex):
    p = object.__new__(P.StandaloneModPipeline)
    p.executor, p._native_debugfs_path = ex, None
    p._wsl_img, p._debugfs_tmp = "/var/tmp/jjp_raw_x.img", "/var/tmp/jjp_debugfs_x"
    p.cancelled, p.log = False, lambda *a, **k: None
    return p


STAT = "Inode: 12   Type: regular    Mode:  0755\nUser:  1000   Group:    44   Size: %d\n"


def _debugfs(files, broken=()):
    """debugfs -f: repeats each command, then prints what it says to it."""
    def answer(shell, cmd):
        out, bad = "", False
        for c in re.findall(r"'((?:rm|write|sif|stat|dump) [^']*)'", cmd):
            out += "debugfs: " + c + "\n"
            names = re.findall(r'"([^"]*)"', c)
            if c.startswith("write"):
                if names[1] in broken:
                    bad = True
                else:
                    with open(os.path.join(shell.tmp, os.path.basename(names[0])), "rb") as f:
                        files[names[1]] = f.read()
            elif c.startswith("dump") and names[0] in files:
                with open(os.path.join(shell.tmp, os.path.basename(names[1])), "wb") as f:
                    f.write(files[names[0]])
            elif c.startswith("stat") and names[0] in files:
                out += STAT % len(files[names[0]])
        # stderr is not buffered, so it can land ahead of everything
        return ("write: Could not allocate block in ext2 filesystem\n" if bad else "") + out
    return answer


def test_many_files_go_in_and_come_out_with_one_call_each_way(tmp_path):
    old = {f"/jjpe/a b{i}.webm": bytes([i]) * (i + 1) for i in range(20)}
    files = dict(old)
    ex = Shell(tmp_path, _debugfs(files))
    p = _pipe(ex)
    p._read_originals_ahead(list(old) + ["/jjpe/gone.webm"])
    assert {k: p._original_and_stat(k)[0] for k in old} == old and len(ex.ran) == 1
    jobs = [(k, v + b"new", (0o755, 0, 0), "n") for k, v in old.items()]
    assert p._debugfs_replace_many(jobs) == [None] * 20
    assert len(ex.ran) == 2 and files == {k: v + b"new" for k, v in old.items()}
    assert not p._originals and not os.listdir(tmp_path)


def test_a_file_that_fails_in_a_batch_is_the_only_one_reported(tmp_path):
    files = {}
    ex = Shell(tmp_path, _debugfs(files, broken=("/jjpe/2.webm",)))
    errors = _pipe(ex)._debugfs_replace_many(
        [(f"/jjpe/{i}.webm", b"x" * i, None, "n") for i in range(1, 5)])
    assert [e is None for e in errors] == [True, False, True, True]
    assert "allocate block" in errors[1].output and len(files) == 3


def test_the_send_record_reads_every_changed_file_in_a_few_trips(tmp_path):
    from pinball_decryptor.core import remote_send_jjp
    from pinball_decryptor.plugins.jjp import remote_access
    shared = tmp_path / "PadTest_modified.iso.send"
    files = {f"/jjpe/{i:03}.webm": bytes([i]) * (i + 1) for i in range(100)}
    ex = Shell(shared, _debugfs(files))
    p = _pipe(ex)
    p.image_path, p._send_paths = "Sonic.iso", set(files) | {"/jjpe/taken_off"}
    iso = tmp_path / "PadTest_modified.iso"
    iso.write_bytes(b"iso")
    ex.tmp = remote_send_jjp.set_dir(str(iso))
    made = remote_access.write_send_record(p, str(iso), None)
    assert {f["path"]: f["size"] for f in made["files"]} == {k: len(v) for k, v in files.items()}
    assert all((tmp_path / ex.tmp / f["file"]).read_bytes() == files[f["path"]] for f in made["files"])
    assert len(ex.ran) < 12


def test_a_trip_is_limited_by_count_and_by_size_and_is_one_file_elsewhere(tmp_path):
    (tmp_path / "f").write_bytes(b"x" * 100)
    files = [(str(i), str(tmp_path / "f")) for i in range(70)]
    p = _pipe(Shell(tmp_path, None))
    assert [len(t) for t in p._trips(files)] == [32, 32, 6]
    p._TRIP_BYTES = 250
    assert {len(t) for t in p._trips(files)} == {2}
    p.executor = SimpleNamespace(shares_host_tmp=False)
    assert {len(t) for t in p._trips(files)} == {1} and p._trips([]) is not None


def test_a_file_goes_in_with_one_call(tmp_path):
    ex = Shell(tmp_path, lambda s, c: "Allocated inode: 12\n" + STAT % 5)
    _pipe(ex)._debugfs_replace_file("/jjpe/a b\u2019s.webm", b"12345", (0o755, 1000, 44), "n")
    (cmd,) = ex.ran
    for word in ("rm ", "write ", "mode 0100755", "uid 1000", "gid 44", "stat "):
        assert word in cmd
    assert not os.listdir(tmp_path)


@pytest.mark.parametrize("said, why", [
    ("write: Could not allocate block in ext2 filesystem\n" + STAT % 5, "allocate block"),
    (STAT % 3, "expected 5 bytes, got 3"),
    ("stat: File not found by ext2_lookup\n", "not there")])
def test_a_file_that_did_not_land_whole_is_an_error(tmp_path, said, why):
    ex = Shell(tmp_path, lambda s, c: said)
    with pytest.raises(X.CommandError) as e:
        _pipe(ex)._debugfs_replace_file("/jjpe/a.webm", b"12345", None, "n")
    assert why in str(e.value) + e.value.output
    assert not os.listdir(tmp_path)


def test_an_original_is_read_with_one_call_and_only_once(tmp_path):
    def answer(shell, cmd):
        name = re.search(r"/tmp/([\w.-]+)", cmd).group(1)
        with open(os.path.join(shell.tmp, name), "wb") as f:
            f.write(b"original")
        return STAT % 8
    ex = Shell(tmp_path, answer)
    p = _pipe(ex)
    assert p._read_original_encrypted(SimpleNamespace(path="/jjpe/a.webm")) == b"original"
    data, stat = p._original_and_stat("/jjpe/a.webm")
    assert data == b"original" and "0755" in stat
    assert len(ex.ran) == 1 and not os.listdir(tmp_path)


# ------------------------------------------------------- the volume and what is in it
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the Linux container's own script")
def test_the_sweep_leaves_only_the_kept_games(tmp_path):
    import time
    def game(name, age=0, sidecar=True):
        d = tmp_path / name
        d.mkdir()
        (d / "sda3.raw").write_bytes(b"x")
        (d / "sda3.raw.part.77").write_bytes(b"x")
        if sidecar:
            (d / "sda3.id").write_bytes(b"{}")
        for f in list(d.iterdir()) + [d]:
            os.utime(f, (time.time() - age,) * 2)
    game("jjp_Sonic-v1.02")
    game("jjp_Old-v1", age=40 * 86400)
    game("jjp_Half-v1", sidecar=False)
    (tmp_path / "jjp_raw_Sonic.img").write_bytes(b"x")
    (tmp_path / "a name").mkdir()
    (tmp_path / ".hidden").write_bytes(b"x")
    subprocess.run(["bash", "-c", X._SWEEP.replace("/var/tmp", str(tmp_path))], check=True)
    assert os.listdir(tmp_path) == ["jjp_Sonic-v1.02"]
    assert sorted(os.listdir(tmp_path / "jjp_Sonic-v1.02")) == ["sda3.id", "sda3.raw"]


def _space(monkeypatch, tmp_path, frees):
    """A Write that is short of room until *frees* says the games are gone."""
    ex = Shell(tmp_path, None)
    kept = [frees is not None]
    ex.kept_games_bytes = lambda: 8 << 30 if kept[0] else None

    def delete():
        kept[0] = False
        ex.deleted = True
    ex.delete_kept_games, ex.deleted = delete, False
    p = _pipe(ex)
    p.image_path, p.assets_folder = str(tmp_path / "S.iso"), str(tmp_path)
    room = iter([1, 9])
    monkeypatch.setattr(P, "_engine_disk_free", lambda: next(room, 9))
    monkeypatch.setattr(P, "_output_space_shortfall",
                        lambda *a: None if ex.deleted and frees else (9 << 30, 1 << 30))
    return p, ex


def test_kept_games_make_room_for_the_new_image(monkeypatch, tmp_path):
    p, ex = _space(monkeypatch, tmp_path, frees=True)
    p._check_output_space()
    assert ex.deleted


@pytest.mark.parametrize("frees", [None, False])
def test_a_drive_that_is_too_full_anyway_still_stops_the_write(monkeypatch, tmp_path, frees):
    p, ex = _space(monkeypatch, tmp_path, frees)
    with pytest.raises(P.PipelineError):
        p._check_output_space()
