"""PAD-2730: a Barrels of Fun Write changes the game program where it lies, and packs, encrypts and writes the
update in one pass."""
import base64
import hashlib
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import time

import pytest

from pinball_decryptor.plugins.bof import executor as X
from pinball_decryptor.plugins.bof import pck_directory as D
from pinball_decryptor.plugins.bof import pipeline as P
from pinball_decryptor.plugins.bof import splice_tool
from pinball_decryptor.plugins.bof.may_packer import pack_pck

S = splice_tool.tool()


# ------------------------------------------------------------------ the program changed where it lies
def _program(path, rng, version, n=12):
    """A program with a pack of *n* files and a plain directory."""
    names = [b"a/%02d.sample" % i for i in range(n)]
    datas = [rng.randbytes(rng.randrange(1, 5000)) for _ in names]
    entries, body = [], b""
    for name, data in zip(names, datas):
        body += b"\0" * (-len(body) % 16)
        entries.append({"praw": name + b"\0" * (-len(name) % 4), "ofs": len(body), "size": len(data),
                        "md5": hashlib.md5(data).digest(), "flags": 0})
        body += data
    table = struct.pack("<I", n) + D._serialize_body(entries)
    elf = b"\x7fELF" + rng.randbytes(1000)
    if version == 2:
        base = 96 + len(table) + (-len(table) % 16)
        head = b"GDPC" + struct.pack("<IIII", 2, 4, 4, 1) + struct.pack("<IQ", D.PACK_REL_FILEBASE, base)
        pack = (head.ljust(96, b"\0") + table).ljust(base, b"\0") + body
    else:
        base = 112
        head = b"GBOF" + struct.pack("<IIII", 3, 4, 5, 1) + struct.pack("<IQQ", D.PACK_REL_FILEBASE, base,
                                                                        base + len(body))
        pack = head.ljust(base, b"\0") + body + table
    with open(path, "wb") as f:
        f.write(elf + pack + struct.pack("<Q", len(pack)) + (b"GDPC" if version == 2 else b"GBOF"))
    return names, datas


@pytest.mark.parametrize("version", [2, 3])
@pytest.mark.parametrize("seed", range(25))
def test_the_program_in_place_is_the_one_written_anew(tmp_path, monkeypatch, version, seed):
    rng = random.Random(seed)
    monkeypatch.setattr(S, "BLOCK", rng.choice([7, 64, 4096]))
    prog, new = str(tmp_path / "game"), str(tmp_path / "new")
    _program(prog, rng, version)
    d = D.read(prog)
    picked = rng.sample(d.entries, rng.randrange(0, 6))
    subs = {e["ofs"]: rng.randbytes(rng.choice([0, 1, e["size"], e["size"] * 2, 9000])) for e in picked}
    adds = {"pad/%d.gd" % i: rng.randbytes(rng.randrange(0, 900)) for i in range(rng.randrange(0, 4))}
    drop = {e["praw"] for e in rng.sample(d.entries, rng.randrange(0, 3))}
    D.rewrite(d, subs, new, adds=adds, drop=drop)
    pieces, stats = D.plan_rewrite(d, subs, adds=adds, drop=drop)
    plan, blob = splice_tool.write_plan(pieces, os.path.getsize(prog), str(tmp_path))
    said = []
    todo = __import__("json").load(open(plan))
    assert S.apply(prog, todo["pieces"], blob, todo["old_size"], say=said.append)
    a, b = open(prog, "rb").read(), open(new, "rb").read()
    assert a == b and len(a) == stats["new_binary_size"]
    assert said[0] == S.STARTED == splice_tool.STARTED and said[-1] == "Completed: 100%"
    # and it reads back as the game would read it
    back = D.read(prog)
    at = back.pck_off + back.base
    for e in back.entries:
        assert hashlib.md5(a[at + e["ofs"]:at + e["ofs"] + e["size"]]).digest() == e["md5"]


def test_a_v2_directory_is_read_without_the_data_behind_it(tmp_path):
    prog = str(tmp_path / "game")
    _program(prog, random.Random(1), 2)
    whole = open(prog, "rb").read()
    asked = []

    class Spy(bytes):
        def __getitem__(self, i):
            got = bytes.__getitem__(self, i)
            asked.append(len(got) if isinstance(i, slice) else 1)
            return got
    d = D._parse(prog, Spy(whole))
    assert len(d.entries) == 12 and max(asked) <= d.base


@pytest.mark.parametrize("pieces, old", [
    ([["copy", 50, 10], ["copy", 0, 10]], 100),          # out of order
    ([["copy", 0, 60], ["copy", 50, 10]], 100),          # overlapping
    ([["copy", 90, 20]], 100),                           # past the end
    ([["data", 0, 50]], 100),                            # past the new data
    ([["copy", 0, 100]], 99),                            # not this program
])
def test_a_plan_that_does_not_fit_changes_nothing(tmp_path, pieces, old):
    prog, blob = tmp_path / "game", tmp_path / "blob"
    prog.write_bytes(bytes(range(100)))
    blob.write_bytes(b"x" * 10)
    said = []
    with pytest.raises(S.Refused):
        S.apply(str(prog), pieces, str(blob), old, say=said.append)
    assert prog.read_bytes() == bytes(range(100)) and S.STARTED not in said


def test_a_pack_without_a_directory_gives_no_plan(tmp_path):
    prog = tmp_path / "game"
    prog.write_bytes(b"\x7fELF" + bytes(400))
    assert pack_pck(str(prog), str(tmp_path), None, changed_pck=[], modes={"a": b""}, plan_only=True) is None


# ------------------------------------------------------------------ the Write's own step
class Exec(X.CommandExecutor):
    """Runs the splice as the Windows app does: a command beside the file."""

    def __init__(self, view=True, rc=0, began=True):
        super().__init__()
        self.ran, self.view, self.rc, self.began = [], view, rc, began

    def to_exec_path(self, p):
        return p

    def local_view(self, p):
        return p if self.view else None

    def run(self, cmd, timeout=0):
        self.ran.append(cmd)
        words = cmd.split()
        if words[0] == "cp":
            shutil.copyfile(words[1].strip("'").replace("\\\\", "\\"), words[2].strip("'").replace("\\\\", "\\"))
        return ""

    def stream(self, cmd, timeout=0):
        self.ran.append(cmd)
        if self.rc:
            if self.began:
                yield S.STARTED
            raise X.CommandError(cmd, self.rc, "no room")
        _py, _tool, prog, plan, blob = __import__("shlex").split(cmd.split(" 2>&1")[0])
        out = subprocess.run([sys.executable, _tool, prog, plan, blob], capture_output=True, text=True)
        assert out.returncode == 0, out
        yield from out.stdout.splitlines()


def _pipe(ex, monkeypatch, platform="win32"):
    monkeypatch.setattr(P, "_platform", lambda: platform)
    p = P.ModifyPipeline.__new__(P.ModifyPipeline)
    p.said, p.bar = [], []
    P._BasePipeline.__init__(p, lambda t, *_a: p.said.append(t), lambda *a: None, lambda *a: p.bar.append(a),
                             lambda *a: None)
    p.executor, p.default_settings = ex, None
    return p


def _edit(tmp_path):
    prog = str(tmp_path / "game.x86_64")
    names, datas = _program(prog, random.Random(5), 3)
    d = D.read(prog)
    (tmp_path / "pck" / "a").mkdir(parents=True)
    (tmp_path / "pck" / "a" / "03.sample").write_bytes(b"new sound" * 999)
    want = str(tmp_path / "want")
    D.rewrite(d, {d.by_path()[b"a/03.sample"]["ofs"]: b"new sound" * 999}, want)
    return prog, open(want, "rb").read()


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_the_write_changes_the_program_without_a_copy(tmp_path, monkeypatch, platform):
    prog, want = _edit(tmp_path)
    ex = Exec()
    p = _pipe(ex, monkeypatch, platform)
    p._may_pack_binary(prog, str(tmp_path / "pck"), ["a/03.sample"])
    assert open(prog, "rb").read() == want
    assert not any(c.startswith("cp ") for c in ex.ran)
    assert any("chmod +x" in c for c in ex.ran)
    assert any("splice.py" in c for c in ex.ran) == (platform == "win32")


@pytest.mark.parametrize("ex", [Exec(view=False), Exec(rc=127, began=False), Exec(rc=S.EXIT_REFUSED, began=False)])
def test_when_it_cannot_the_old_way_gives_the_same_program(tmp_path, monkeypatch, ex):
    prog, want = _edit(tmp_path)
    ex.ran.clear()
    p = _pipe(ex, monkeypatch)
    p._may_pack_binary(prog, str(tmp_path / "pck"), ["a/03.sample"])
    assert open(prog, "rb").read() == want
    assert len([c for c in ex.ran if c.startswith("cp ")]) == 2


def test_a_failure_part_way_ends_the_write(tmp_path, monkeypatch):
    prog, _want = _edit(tmp_path)
    ex = Exec(rc=1)
    with pytest.raises(P.PipelineError) as e:
        _pipe(ex, monkeypatch)._may_pack_binary(prog, str(tmp_path / "pck"), ["a/03.sample"])
    assert "no room" in e.value.message and not any(c.startswith("cp ") for c in ex.ran)


def test_the_windows_view_is_in_the_distro_the_commands_run_in(monkeypatch):
    seen = []
    monkeypatch.setattr(X, "_readable", lambda p: seen.append(p))
    ex = X.WslExecutor()
    monkeypatch.setattr(X.runtime, "wsl_distro", lambda: "PAD-Runtime")
    assert ex.local_view("/var/tmp/a/b.x86_64") is None
    monkeypatch.setattr(X.runtime, "wsl_distro", lambda: None)
    monkeypatch.setattr(ex, "run", lambda cmd, timeout=0: "Ubuntu\n")
    ex.local_view("/var/tmp/c")
    assert seen == [r"\\wsl.localhost\PAD-Runtime\var\tmp\a\b.x86_64", r"\\wsl$\PAD-Runtime\var\tmp\a\b.x86_64",
                    r"\\wsl.localhost\Ubuntu\var\tmp\c", r"\\wsl$\Ubuntu\var\tmp\c"]


def test_the_step_chips_and_the_bar_agree():
    from pinball_decryptor.plugins.bof import games, manufacturer
    chips = manufacturer.BOFManufacturer.write_phases
    assert list(chips) == games.MODIFY_PHASES and len(chips) == len(P.ModifyPipeline.PLAN_PHASES)


# ------------------------------------------------------------------ one pass: pack, encrypt, write
posix = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("gpg"), reason="needs a real shell and gpg")


def _update(tmp_path, monkeypatch, tree=None, **env):
    tree = tree or tmp_path / "tree"
    if not tree.exists():
        (tree / "sub").mkdir(parents=True)
        (tree / "game.x86_64").write_bytes(random.Random(1).randbytes(300000))
        (tree / "sub" / "a.txt").write_text("hello")
        (tree / ".from_card").mkdir()
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    # not in tmp_path: a Mac's is too long for the socket of gpg's agent (104 characters); conftest's temp folder is short
    monkeypatch.setenv("GNUPGHOME", tempfile.mkdtemp())
    p = _pipe(X.MacExecutor(), monkeypatch, "darwin")
    p.executor._EXTRA_PATH = env.get("PATH", "/usr/bin")
    p.carry = None
    p.original_fun = str(tmp_path / "old.fun")
    with open(p.original_fun, "wb") as f:
        f.write(bytes(300000))
    return p, str(tree), str(tmp_path / "it's a job"), str(tmp_path / "my new.fun")


def _opened(fun, tmp_path):
    tar = str(tmp_path / "back.tgz")
    subprocess.run(["gpg", "--batch", "--yes", "--passphrase=key", "--output", tar, "--decrypt", fun], check=True,
                   capture_output=True)
    return tar


@posix
def test_the_update_opens_as_the_machine_opens_it(tmp_path, monkeypatch):
    p, tree, job, out = _update(tmp_path, monkeypatch)
    p._pack_update(tree, job, "gpg", "key", out)
    tar = _opened(out, tmp_path)
    with tarfile.open(tar) as t:
        names = t.getnames()
        assert sorted(names) == ["game.x86_64", "sub", "sub/a.txt"]
        assert t.extractfile("game.x86_64").read() == open(tree + "/game.x86_64", "rb").read()
    assert not os.path.exists(out + ".part")
    from pinball_decryptor.plugins.bof import fun_head
    name = fun_head.first_member(out, "key")
    assert (name[0] if isinstance(name, tuple) else name) is not None
    packets = subprocess.run(["gpg", "--batch", "--passphrase=key", "--list-packets", out], capture_output=True,
                             text=True).stdout
    assert "literal data" in packets and ":compressed packet:" not in packets


@posix
def test_the_project_goes_in_after_the_archive(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from pinball_decryptor.core import project_carrier as PC
    p, tree, job, out = _update(tmp_path, monkeypatch)
    zipped = tmp_path / "project.zip"
    zipped.write_bytes(b"PK" + random.Random(2).randbytes(90000))
    p.carry = SimpleNamespace(packed=lambda: str(zipped))
    p._pack_update(tree, job, "gpg", "key", out)
    tar = _opened(out, tmp_path)
    end = open(tar, "rb").read()
    size = PC.gz_tail_size(end[-PC.GZ_MARK:][:16])
    import gzip
    assert gzip.decompress(end[-size:]) == zipped.read_bytes()
    subprocess.run(["tar", "-tzf", tar], check=True, capture_output=True)
    assert not os.path.exists(str(zipped) + ".tail")


def _tools(tmp_path, **fakes):
    """A PATH with the real tools, some of them replaced by *fakes* (None: not there)."""
    d = tmp_path / "bin"
    d.mkdir()
    for n in ("bash", "sh", "tar", "gzip", "pigz", "gpg", "gpg-agent", "dd", "cat", "stat", "sleep", "mv", "rm",
              "grep", "tail", "mkdir", "base64", "env", "seq"):
        real = shutil.which(n)
        if n in fakes:
            if fakes[n]:
                (d / n).write_text("#!/bin/sh\n" + fakes[n] + "\n")
                (d / n).chmod(0o755)
        elif real:
            os.symlink(real, d / n)
    return str(d)


@posix
@pytest.mark.parametrize("tool, body, said", [
    ("tar", "echo lost a file >&2; exit 2", "Packing the game failed:\nlost a file"),
    ("gzip", "cat >/dev/null; echo gz broke >&2; exit 1", "Compressing the game failed:\ngz broke"),
    ("gpg", "echo no agent >&2; exit 2", "GPG encryption failed:\nno agent"),
    ("dd", "echo No space left on device >&2; exit 1", "could not be written:\nNo space left"),
    ("mv", "echo file in use >&2; exit 1", "could not be put in place of the old one:\nfile in use"),
])
def test_each_step_that_fails_says_so_and_keeps_the_old_update(tmp_path, monkeypatch, tool, body, said):
    fakes = {tool: body}
    fakes.setdefault("pigz", None)                 # no pigz: gzip does it
    p, tree, job, out = _update(tmp_path, monkeypatch, PATH=_tools(tmp_path, **fakes))
    with open(out, "w") as f:
        f.write("the old one")
    with pytest.raises(P.PipelineError) as e:
        p._pack_update(tree, job, "gpg", "key", out)
    assert said in e.value.message
    assert open(out).read() == "the old one" and not os.path.exists(out + ".part")


@posix
def test_without_pigz_gzip_packs_it(tmp_path, monkeypatch):
    p, tree, job, out = _update(tmp_path, monkeypatch, PATH=_tools(tmp_path, pigz=None))
    p._pack_update(tree, job, "gpg", "key", out)
    assert tarfile.open(_opened(out, tmp_path)).getnames()


PS = shutil.which("ps")           # before a test trims the PATH


def _running(word):
    out = subprocess.run([PS, "-eo", "args"], capture_output=True, text=True).stdout
    return [x for x in out.splitlines() if word in x]


@posix
@pytest.mark.parametrize("how", ["cancel", "the window has gone", "the app has gone"])
def test_a_stop_while_packing_leaves_nothing_running(tmp_path, monkeypatch, how):
    mark = "314%d" % (os.getpid() % 100000)
    p, tree, job, out = _update(tmp_path, monkeypatch, PATH=_tools(tmp_path, tar="echo x; exec sleep " + mark))
    if how == "cancel":
        # heard at the first line that comes once the pipe runs
        p._bp = lambda *a: p.cancel()
        with pytest.raises(P.PipelineError) as e:
            p._pack_update(tree, job, "gpg", "key", out)
        assert e.value.phase == "Canceled"
    else:
        lines = iter(())
        real = p.executor.stream

        def stream(cmd, timeout=0):
            nonlocal lines
            lines = real(cmd, timeout=timeout)
            yield next(lines)
            assert _running(mark)
            p.executor._current_proc.stdout.close()
            raise X.CommandError("", 1, "gone")
        p.executor.stream = stream
        if how == "the app has gone":                # nobody left to stop it: it stops itself
            p._stop_pack = lambda *a: None
        with pytest.raises(P.PipelineError) as e:
            p._pack_update(tree, job, "gpg", "key", out)
        assert "cut off" in e.value.message and "SIZE" not in e.value.message
    end = time.time() + 5
    while _running(mark) and time.time() < end:
        time.sleep(0.1)
    assert not _running(mark)
    while os.path.exists(out + ".part") and time.time() < end:
        time.sleep(0.1)
    assert not os.path.exists(out + ".part")


@posix
def test_it_stops_when_what_started_it_is_killed_but_its_output_stays_open(tmp_path, monkeypatch):
    # a WSL window that is killed: the Linux side can go on writing into nothing (seen on a real Dune Write)
    mark = "315%d" % (os.getpid() % 100000)
    p, tree, job, out = _update(tmp_path, monkeypatch, PATH=_tools(tmp_path, tar="echo x; exec sleep " + mark))
    def stream(cmd, timeout=0):
        with open(tmp_path / "said", "w") as f:
            sh = subprocess.Popen(["bash", "-c", cmd + "; true"], stdout=f, start_new_session=True)
        end = time.time() + 5
        while not _running(mark) and time.time() < end:
            time.sleep(0.05)
        assert _running(mark)
        sh.kill()
        sh.wait()
        raise X.CommandError("", 1, "gone")
        yield
    p.executor.stream = stream
    p._stop_pack = lambda *a: None
    with pytest.raises(P.PipelineError):
        p._pack_update(tree, job, "gpg", "key", out)
    end = time.time() + 5
    while (_running(mark) or os.path.exists(out + ".part")) and time.time() < end:
        time.sleep(0.1)
    assert not _running(mark) and not os.path.exists(out + ".part")


# ------------------------------------------------------------------ the Send record
@posix
def test_the_send_records_program_is_read_once(tmp_path):
    from pinball_decryptor.plugins.bof import remote_access
    src = open(remote_access.__file__, encoding="utf-8").read()
    cmd = re.search(r"out = executor\.run\((.*?)\n\s*% \(program", src, re.S).group(1)
    cmd = "".join(re.findall(r"'([^']*)'", cmd))
    prog, to = tmp_path / "game", tmp_path / "f0"
    prog.write_bytes(random.Random(3).randbytes(700001))
    out = subprocess.run(["bash", "-c", cmd % (str(prog), str(to), str(prog))], capture_output=True, text=True)
    words = out.stdout.split()
    assert words[0] == hashlib.sha1(prog.read_bytes()).hexdigest() and int(words[-1]) == 700001
    assert to.read_bytes() == prog.read_bytes()
    bad = subprocess.run(["bash", "-c", cmd % (str(prog), str(tmp_path / "no" / "f"), str(prog))],
                         capture_output=True)
    assert bad.returncode != 0
