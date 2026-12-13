"""PAD-2087: a JJP write run checks the output folder has room first.

A tester's Mac spent 47 minutes encrypting a Sonic build, then xorriso
refused to write the 8.9 GB ISO onto a drive with 5.9 GB free
("Image size 4346976s exceeds free space on media 2870678s").  The run now
stops before it starts when the new image can't be saved, and the xorriso
failure, should it still happen, says the same thing in plain words.
"""

import os
from collections import namedtuple

import pytest

from pinball_decryptor.plugins.jjp import pipeline as P
from pinball_decryptor.plugins.jjp.executor import CommandError

_Usage = namedtuple("_Usage", "total used free")
MB = 1024 * 1024


def _free(monkeypatch, free):
    monkeypatch.setattr(P.shutil, "disk_usage",
                        lambda _p: _Usage(10 ** 12, 0, free))


def _image(tmp_path, size=MB, name="Sonic-v00.970.iso"):
    p = tmp_path / name
    p.write_bytes(b"\0" * size)
    return str(p)


def test_room_enough_is_no_shortfall(tmp_path, monkeypatch):
    _free(monkeypatch, 2 * MB)
    assert P._output_space_shortfall(_image(tmp_path), str(tmp_path)) is None


def test_too_little_room_is_a_shortfall(tmp_path, monkeypatch):
    _free(monkeypatch, MB // 2)
    need, free = P._output_space_shortfall(_image(tmp_path), str(tmp_path))
    assert need >= MB and free == MB // 2


def test_the_output_a_rerun_replaces_counts_as_free(tmp_path, monkeypatch):
    """The last run's _modified.iso is deleted before the new one is written."""
    _free(monkeypatch, MB // 2)
    old = tmp_path / "Sonic-v00.970_modified.iso"
    old.write_bytes(b"\0" * MB)
    assert P._output_space_shortfall(_image(tmp_path), str(tmp_path),
                                     str(old)) is None


def test_an_unreadable_image_never_stops_the_run(tmp_path, monkeypatch):
    _free(monkeypatch, 0)
    assert P._output_space_shortfall(str(tmp_path / "gone.iso"),
                                     str(tmp_path)) is None


def test_the_message_names_the_numbers_plainly():
    """The reporter's own sizes: 4339238 and 2870678 blocks of 2 KB."""
    msg = P._no_room_message(4346976 * 2048, 2870678 * 2048,
                             "/Volumes/Mac SSD/sonichedgehogcode")
    assert "8.9 GB" in msg and "5.9 GB" in msg and "3.1 GB" in msg
    assert "/Volumes/Mac SSD/sonichedgehogcode" in msg
    assert "xorriso" not in msg and "media" not in msg


def test_a_small_shortfall_never_reads_as_nothing():
    msg = P._no_room_message(9 * 10 ** 9, 9 * 10 ** 9 - 30 * 10 ** 6, "/x")
    assert "at least 0.1 GB" in msg


class _Exec:
    def check_path_accessible(self, _p):
        return True, ""


def _pipe(cls, tmp_path, monkeypatch):
    pipe = object.__new__(cls)
    pipe.image_path = _image(tmp_path)
    pipe.assets_folder = str(tmp_path)
    pipe.executor = _Exec()
    pipe.cancelled = False
    pipe._remote_key = None
    pipe.log = lambda *a, **k: None
    pipe.on_phase = lambda *a, **k: None
    pipe.on_progress = lambda *a, **k: None
    pipe._phase_cleanup = lambda: None
    pipe._phase_cleanup_standalone = lambda: None
    pipe._log_system_diagnostics = lambda: None
    pipe.scanned = False

    def scan():
        pipe.scanned = True
        pipe.changed_files = []
    pipe._phase_scan = scan
    done = []
    pipe.on_done = lambda ok, msg: done.append((ok, msg))
    monkeypatch.setattr(P, "check_prerequisites", lambda *a, **k: {})
    monkeypatch.setattr(P, "_mod_blocking_prereqs", lambda *a, **k: [])
    return pipe, done


@pytest.mark.parametrize("cls", [P.StandaloneModPipeline, P.ModPipeline])
def test_a_full_drive_stops_the_run_before_it_starts(cls, tmp_path,
                                                     monkeypatch):
    _free(monkeypatch, MB // 2)
    pipe, done = _pipe(cls, tmp_path, monkeypatch)
    pipe.run()
    assert not pipe.scanned, "the long run went ahead on a full drive"
    assert done and done[0][0] is False
    assert "enough free space" in done[0][1]


@pytest.mark.parametrize("cls", [P.StandaloneModPipeline, P.ModPipeline])
def test_room_enough_lets_the_run_go_on(cls, tmp_path, monkeypatch):
    _free(monkeypatch, 4 * MB)
    pipe, done = _pipe(cls, tmp_path, monkeypatch)
    if cls is P.StandaloneModPipeline:
        from pinball_decryptor.plugins.jjp import remote_access
        monkeypatch.setattr(remote_access, "config_for", lambda _p: None)
    pipe.run()
    assert pipe.scanned
    assert done and done[0][0] is True  # nothing changed: a clean stop


_XORRISO_OUT = (
    "xorriso : FAILURE : Image size 4346976s exceeds free space on media "
    "2870678s\nlibisofs: MISHAP : Image write cancelled\n"
    "xorriso : aborting : -abort_on 'FAILURE' encountered 'FAILURE'")


class _FailingExec:
    def to_exec_path(self, p):
        return "/host/" + os.path.basename(str(p))

    def run(self, cmd, timeout=None):
        if cmd.startswith("ls -1 "):
            return "/var/tmp/c/sda3.ext4-ptcl-img.gz.aa\n"
        return ""

    def stream(self, cmd, timeout=None):
        yield "xorriso : FAILURE : Image size 4346976s exceeds free space"
        raise CommandError(cmd, 5, _XORRISO_OUT)


def test_xorriso_out_of_room_gets_the_plain_hint(tmp_path):
    pipe = object.__new__(P.ModPipeline)
    pipe.executor = _FailingExec()
    pipe.assets_folder = str(tmp_path)
    pipe.image_path = str(tmp_path / "Sonic-v00.970.iso")
    pipe._chunks_dir = "/var/tmp/c"
    pipe._iso_mount = None
    pipe.cancelled = False
    pipe.log = lambda *a, **k: None
    pipe.on_progress = lambda *a, **k: None
    with pytest.raises(P.PipelineError) as e:
        pipe._phase_build_iso()
    assert "isn't enough free space" in str(e.value)
    assert "8.9 GB" in str(e.value) and "5.9 GB" in str(e.value)


def test_the_left_out_file_line_is_plain():
    src = open(P.__file__, encoding="utf-8").read()
    assert "not found in fl.dat)\", \"error\")" not in src
    assert src.count("(left out: the game has no file") == 2
