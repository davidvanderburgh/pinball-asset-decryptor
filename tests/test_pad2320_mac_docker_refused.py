"""PAD-2320: a Mac's Docker container that may not write to the project folder.

macOS answered "Resource deadlock would occur" (EDEADLK) for 6644 of 6955
decrypted files, and the next try died in partclone, which did not make its own
target file.
"""

import errno
import hashlib
import os
import re
import subprocess
import sys

import pytest

from pinball_decryptor.core import cloud_files as cf
from pinball_decryptor.plugins.jjp import ecoredata as ec
from pinball_decryptor.plugins.jjp import executor as jjp_exec
from pinball_decryptor.plugins.jjp import pipeline as P
from pinball_decryptor.plugins.jjp.crypto import PRNG, xor_keystream
from pinball_decryptor.plugins.spooky import clonezilla as sc
from pinball_decryptor.plugins.spooky import executor as spooky_exec

linux = pytest.mark.skipif(not sys.platform.startswith("linux"),
                           reason="runs the container's own script")


# -- partclone makes no file of its own ------------------------------------

def _bare(cls, executor, **attrs):
    pipe = object.__new__(cls)
    pipe.executor = executor
    pipe.lines = []

    def log(text, *a, **k):
        pipe.lines.append(text)
        print(text)
    pipe.log = log
    pipe.on_progress = lambda *a, **k: None
    pipe.cancelled = False
    for k, v in attrs.items():
        setattr(pipe, k, v)
    return pipe


def test_jjp_makes_the_raw_image_before_partclone():
    cmds = []

    class Ex:
        def stream(self, cmd, timeout=None):
            cmds.append(cmd)
            yield "Completed: 100.00%,"

        def run(self, cmd, timeout=None):
            return ""

    pipe = _bare(P.DecryptionPipeline, Ex(), _raw_img_path="/var/tmp/r.img")
    pipe._extract_with_partclone(["/iso/a.gz.aa"])
    cmd = cmds[0]
    assert cmd.index(": > '/var/tmp/r.img' &&") < cmd.index("partclone.restore")
    assert "-O '/var/tmp/r.img'" in cmd


def test_spooky_makes_the_raw_image_before_partclone(tmp_path):
    import zipfile
    z = tmp_path / "scooby_clonezilla.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("mmcblk1p3.ext4-ptcl-img.gz.aa", b"x")
    cmds = []

    class Ex:
        def run(self, cmd, timeout=None, **k):
            cmds.append(cmd)
            # partclone failed and left the file that was made for it
            return "0" if "stat -c%s /tmp/spooky_raw" in cmd else ""

        def to_exec_path(self, p):
            return p

    with pytest.raises(RuntimeError, match="partclone.restore failed"):
        sc.extract_clonezilla(str(z), str(tmp_path / "out"), Ex(),
                              game_key="scooby")
    cmd, = [c for c in cmds if "partclone.restore" in c]
    assert re.match(r": > (\S+) && partclone\.restore .* -O \1$", cmd)


# -- the decrypt, with the container's real script -------------------------

REFUSE = '''
import builtins as _b, errno as _e, os as _o
_open = _b.open
def _refusing(path, mode="r", *a, **k):
    if (isinstance(path, str) and path.startswith({out!r})
            and ("w" in mode or "a" in mode)
            and ({how!r} == "all" or _o.path.exists(path))):
        raise OSError(_e.EDEADLK, "Resource deadlock would occur", path)
    return _open(path, mode, *a, **k)
_b.open = _refusing
'''


class _Container(jjp_exec.DockerExecutor):
    """The container's commands run here, its /tmp being *tmp*."""

    def __init__(self, tmp, out, how):
        self.tmp, self.out, self.how = str(tmp), str(out), how
        self.killed = False

    def host_tmp_dir(self):
        return self.tmp

    _cache_dir = host_tmp_dir

    def to_exec_path(self, p):
        return str(p)

    def _mine(self, text):
        return re.sub(r"/tmp/(?=jjp_|fl_)", self.tmp + "/", text)

    def run(self, cmd, timeout=None, **k):
        return subprocess.run(["bash", "-c", self._mine(cmd)], check=True,
                              capture_output=True, text=True).stdout

    def stream(self, cmd, timeout=None, **k):
        script = os.path.join(self.tmp, "jjp_decrypt_run.py")
        if "jjp_decrypt_run.py" in cmd:
            with open(script, encoding="utf-8") as f:
                text = self._mine(f.read()).replace('"/tmp"', repr(self.tmp))
            if self.how:
                text = REFUSE.format(out=self.out, how=self.how) + text
            with open(script, "w", encoding="utf-8") as f:
                f.write(text)
        p = subprocess.Popen(["bash", "-c", self._mine(cmd)], text=True,
                             stdout=subprocess.PIPE, encoding="utf-8")
        yield from p.stdout
        if p.wait():
            raise jjp_exec.CommandError(cmd, p.returncode, "failed")

    def kill(self):
        self.killed = True


class _Feed:
    begun = True

    def __init__(self, out):
        self.out, self.planned, self.landed_ok = out, [], []

    def plan(self, items):
        self.planned = [rel for rel, _size in items]

    def landed(self, rel, final=False, md5=None):
        data = (self.out / rel).read_bytes()
        assert hashlib.md5(data).hexdigest() == md5
        self.landed_ok.append(rel)


FILES = {f"graphics/pic {i} \u00e9.png":
         b"\x89PNG\r\n\x1a\n" + bytes([i]) * (40 + i)
         + b"\0\0\0\0IEND\xaeB`\x82" for i in range(12)}


def _decrypt(tmp_path, how, old=()):
    mp, out, tmp = (tmp_path / d for d in ("card", "project", "ctmp"))
    edata = "/jjpe/gen1/ToyStory/edata/"
    for rel, content in FILES.items():
        prng = PRNG()
        prng.set_seeds_for_crypto(edata + rel)
        f = mp / (edata + rel)[1:]
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(xor_keystream(bytes(264) + content, prng))
    out.mkdir()
    tmp.mkdir()
    for rel in old:
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).write_bytes(b"an older extract")
    pipe = _bare(P.StandaloneDecryptPipeline, _Container(tmp, out, how),
                 mount_point=str(mp), output_path=str(out),
                 game_name="ToyStory", fl_dat_path=None,
                 extract_graphics=True, extract_sounds=True,
                 _decrypt_feed=lambda: pipe.feed)
    pipe.feed = _Feed(out)
    return pipe, out, tmp


def _all_there(pipe, out, tmp):
    for rel, content in FILES.items():
        assert (out / rel).read_bytes() == content, rel
    sums = (out / ".checksums.edata.md5").read_text("utf-8")
    for rel, content in FILES.items():
        assert hashlib.md5(content).hexdigest() in sums and rel in sums
    assert (out / "fl_decrypted.dat").read_text("utf-8").count(".png") == 12
    # the app heard of every file up front, and of each once it was in place
    assert sorted(pipe.feed.planned) == sorted(FILES)
    assert sorted(pipe.feed.landed_ok) == sorted(FILES)
    assert not (out / ".extract_plan.txt").exists()
    assert not (tmp / "jjp_spill").exists()
    log = "\n".join(pipe.lines)
    assert "12 OK, 0 failed" in log
    assert "[FAIL]" not in log and "Traceback" not in log
    return log


@linux
def test_every_file_refused_is_moved_in_by_the_app(tmp_path):
    pipe, out, tmp = _decrypt(tmp_path, "all")
    pipe._phase_decrypt_standalone()
    log = _all_there(pipe, out, tmp)
    assert log.count("The app is moving the files there itself") == 1


@linux
def test_an_old_file_that_cannot_be_opened_is_replaced(tmp_path):
    pipe, out, tmp = _decrypt(
        tmp_path, "old", old=[*FILES, "fl_decrypted.dat",
                              ".checksums.edata.md5"])
    pipe._phase_decrypt_standalone()
    assert "The app is moving" not in _all_there(pipe, out, tmp)


@linux
def test_a_folder_that_takes_files_is_written_directly(tmp_path):
    pipe, out, tmp = _decrypt(tmp_path, "")
    pipe._phase_decrypt_standalone()
    assert "The app is moving" not in _all_there(pipe, out, tmp)


@linux
def test_a_kept_file_list_reaches_the_project_and_the_container(tmp_path):
    pipe, out, tmp = _decrypt(tmp_path, "all")
    pipe._phase_decrypt_standalone()
    kept = tmp_path / "kept.dat"
    os.replace(out / "fl_decrypted.dat", kept)
    pipe.fl_dat_path = str(kept)
    pipe.lines.clear()
    pipe.feed = _Feed(out)
    pipe._phase_decrypt_standalone()
    _all_there(pipe, out, tmp)


@linux
def test_a_folder_the_app_cannot_write_to_either_stops_the_run(
        tmp_path, monkeypatch):
    pipe, out, tmp = _decrypt(tmp_path, "all")

    def no(src, dst):
        raise OSError(errno.EDEADLK, "Resource deadlock avoided")
    monkeypatch.setattr(cf, "_move", no)
    with pytest.raises(P.PipelineError) as exc:
        pipe._phase_decrypt_standalone()
    assert "Pick a project folder that is not synced" in str(exc.value)
    assert pipe.executor.killed


@linux
def test_cancel_leaves_nothing_in_the_cache(tmp_path):
    pipe, out, tmp = _decrypt(tmp_path, "all")
    pipe.on_progress = lambda *a, **k: setattr(pipe, "cancelled", True)
    with pytest.raises(P.PipelineError, match="Cancel"):
        pipe._phase_decrypt_standalone()
    # a worker that was still busy when the run stopped
    (tmp / "jjp_spill").mkdir(exist_ok=True)
    (tmp / "jjp_spill" / "late.png").write_bytes(b"x")
    pipe.mount_point = pipe._raw_img_path = None
    pipe._discard_iso_scratch = pipe.executor.stop_container = lambda: None
    pipe._phase_cleanup_standalone()
    assert not (tmp / "jjp_spill").exists()


def test_no_spill_folder_without_a_container(tmp_path):
    pipe = _bare(P.StandaloneDecryptPipeline, object(),
                 output_path=str(tmp_path))
    assert pipe._spill() is None


# -- the other bulk copies -------------------------------------------------

@pytest.mark.parametrize("why", ["Resource deadlock", "File exists"])
def test_spooky_extract_moves_the_tree_in_when_refused(tmp_path, why):
    out, tmp = tmp_path / "out", tmp_path / "ctmp"
    out.mkdir()
    tmp.mkdir()
    cmds = []

    class Ex(spooky_exec.DockerExecutor):
        def __init__(self):
            pass

        def host_tmp_dir(self):
            return str(tmp)

        def to_exec_path(self, p):
            return "/host/out"

        def run(self, cmd, timeout=None, **k):
            cmds.append(cmd)
            if "/host/out" in cmd:
                return why + "\n"
            if "rdump" in cmd:
                d = tmp / "spooky_spill" / "game"
                d.mkdir(parents=True)
                (d / "a.png").write_bytes(b"a")
                if os.name != "nt":
                    d.chmod(0o500)
            return ""

    got = sc._extract_ext4_recursive("/tmp/r.img", "/game", str(out), Ex())
    assert got == [os.path.join("game", "a.png")]
    assert (out / "game" / "a.png").read_bytes() == b"a"
    assert not (tmp / "spooky_spill").exists()
    assert sum("rdump" in c for c in cmds) == 2


def test_collect_all_keeps_links_and_replaces_old_files(tmp_path):
    class Ex:
        def host_tmp_dir(self):
            return str(tmp_path / "t")
    spill = cf.Spill(Ex(), "s", str(tmp_path / "out"))
    src = tmp_path / "t" / "s" / "d"
    src.mkdir(parents=True)
    (src / "f").write_bytes(b"new")
    links = True
    try:
        os.symlink("nowhere", src / "link")
    except OSError:
        links = False           # Windows without the right to make one
    (tmp_path / "out" / "d").mkdir(parents=True)
    (tmp_path / "out" / "d" / "f").write_bytes(b"old")
    spill.collect_all()
    assert (tmp_path / "out" / "d" / "f").read_bytes() == b"new"
    if links:
        assert os.readlink(tmp_path / "out" / "d" / "link") == "nowhere"
    assert spill.moved == 1 + links


def test_move_copies_when_a_rename_will_not_do(tmp_path, monkeypatch):
    (tmp_path / "a").write_bytes(b"new")
    (tmp_path / "b").write_bytes(b"old")

    def no(*a):
        raise OSError(errno.EXDEV, "other disk")
    monkeypatch.setattr(cf.os, "replace", no)
    cf._move(str(tmp_path / "a"), str(tmp_path / "b"))
    assert (tmp_path / "b").read_bytes() == b"new"
    assert not (tmp_path / "a").exists()


@linux
def test_full_copy_is_done_again_through_the_app_when_refused(tmp_path):
    pipe, out, tmp = _decrypt(tmp_path, "")
    (tmp_path / "card" / "etc").mkdir()
    (tmp_path / "card" / "etc" / "hosts").write_bytes(b"h")
    real = pipe.executor.stream

    def stream(cmd, timeout=None, **k):
        if "tar xvf" in cmd and str(out) in cmd:
            yield "tar: ./etc/hosts: Cannot open: Resource deadlock would occur"
            return
        yield from real(cmd, timeout)
    pipe.executor.stream = stream
    pipe._phase_copy_full_filesystem()
    assert (out / "system" / "etc" / "hosts").read_bytes() == b"h"
    assert not (tmp / "jjp_spill").exists()


# -- a game image that is only in the cloud --------------------------------

class _St:
    def __init__(self, flags):
        self.st_flags = flags


class _Os:
    """``os`` on a Mac whose image has only its cloud copy left."""
    path = os.path

    def __init__(self, fstat):
        self.fstat = fstat

    def stat(self, path):
        return _St(cf.SF_DATALESS)


def test_a_cloud_only_image_is_downloaded_first(tmp_path, monkeypatch):
    img = tmp_path / "game.iso"
    img.write_bytes(b"x" * (3 * cf._CHUNK))
    reads = []

    def fstat(fd):
        reads.append(fd)
        return _St(cf.SF_DATALESS if len(reads) < 2 else 0)
    said = []
    with monkeypatch.context() as m:
        m.setattr(cf.sys, "platform", "darwin")
        # open() asks os for the real thing, so only this module's calls change
        m.setattr(cf, "os", _Os(fstat))
        cf.ensure_local(str(img), lambda t, *a: said.append(t))
    assert len(reads) == 2
    assert said == ["Downloading game.iso from your cloud drive..."]


def test_a_cloud_only_image_that_will_not_download(tmp_path, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(cf.sys, "platform", "darwin")
        m.setattr(cf, "os", _Os(None))
        with pytest.raises(cf.CloudFileError, match="Download it in Finder"):
            cf.ensure_local(str(tmp_path / "gone.iso"))


def test_an_image_on_the_disk_is_left_alone(tmp_path, monkeypatch):
    img = tmp_path / "game.iso"
    img.write_bytes(b"x")
    said = []
    with monkeypatch.context() as m:
        m.setattr(cf.sys, "platform", "darwin")
        cf.ensure_local(str(img), said.append)
    assert not said
