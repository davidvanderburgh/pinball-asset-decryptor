"""PAD-2672: a Mac's JJP build ended on "[Errno 60] Operation timed out", and left the project's modes out."""
import builtins
import errno
import hashlib
import os
import re
import subprocess
import sys
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import checksums, cloud_files
from pinball_decryptor.plugins.jjp import pipeline as P
from pinball_decryptor.webui import multiboot_docker as MD

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREFIX = "/jjpe/gen1/ToyStory/edata/"
RELS = ["graphics/a.bin", "graphics/b.bin"]


class _Away:
    """Reads of the project's files that time out, as macOS answers them."""

    def __init__(self, monkeypatch, project):
        self.project, self.left, self.real = str(project), {}, builtins.open
        monkeypatch.setattr(builtins, "open", self.open)

    def open(self, path, mode="r", *a, **k):
        f = self.real(path, mode, *a, **k)
        n = self.left.get(os.path.basename(str(path)), 0)
        if not n or "r" not in mode or not str(path).startswith(self.project):
            return f
        self.left[os.path.basename(str(path))] = n - 1

        class Timed:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                f.close()

            def fileno(self):
                return f.fileno()

            def read(self, *_a):
                raise OSError(errno.ETIMEDOUT, "Operation timed out")
            readinto = read
        return Timed()


@pytest.fixture
def build(tmp_path, monkeypatch):
    """A Write of two changed files on a Mac, with the image faked."""
    project, tmp = tmp_path / "project", tmp_path / "tmp"
    tmp.mkdir()
    base = []
    for rel in RELS:
        f = project / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"new " + rel.encode())
        base.append("%s  ./%s\n" % (hashlib.md5(b"old").hexdigest(), rel))
    (project / ".checksums.md5").write_text("".join(base), encoding="utf-8")
    fl = tmp_path / "fl.dat"
    fl.write_text("".join("%s%s,16,%d,%d\n" % (PREFIX, r, 1000 + i, 2000 + i)
                          for i, r in enumerate(RELS)))
    ex = SimpleNamespace(host_tmp_dir=lambda: str(tmp), run=lambda *a, **k: "")
    p = P.StandaloneModPipeline(str(tmp_path / "ts.iso"), str(project), str(fl),
                                lambda m, level="info": p.lines.append(m),
                                lambda *a: None, lambda *a: None, lambda *a: None)
    p.lines, p.executor, p.game_name, p.landed = [], ex, "ToyStory", {}
    monkeypatch.setattr(P, "_detect_write_scheme", lambda *a, **k: 2)
    p._original_and_stat = lambda path: (b"", "")
    p._debugfs_run = lambda *a, **k: ""
    p._read_originals_ahead = lambda *a: None
    p._note_sent = lambda *a: None

    def many(jobs):
        p.landed.update({path: data for path, data, _m, _n in jobs})
        return [None] * len(jobs)
    p._debugfs_replace_many = many
    p.tmp, p.project = tmp, project
    p.away = _Away(monkeypatch, project)
    monkeypatch.setattr(P.sys, "platform", "darwin")
    monkeypatch.setattr(cloud_files, "_pause", lambda s, c: None, raising=False)
    return p


def _encrypt_phase(p):
    try:
        p._phase_encrypt_standalone()
    except P.PipelineError as e:
        # the spot-check reads the image back, which is not here
        if "b.bin" in str(e) or not p.landed:
            raise AssertionError("\n".join(p.lines)) from e


def test_a_file_that_goes_away_after_the_scan_is_still_built(build):
    build._phase_scan()
    build.away.left["b.bin"] = 10 ** 6
    _encrypt_phase(build)
    assert sorted(build.landed) == [PREFIX + r for r in RELS]


def test_a_file_that_is_slow_to_come_is_waited_for(build, monkeypatch):
    build._phase_scan()
    build._drop_held_files()
    build.away.left["b.bin"] = 2
    _encrypt_phase(build)
    assert len(build.landed) == 2
    assert sum("Waiting for b.bin" in x for x in build.lines) == 1


def test_a_file_that_never_comes_is_named(build):
    build._phase_scan()
    build._drop_held_files()
    build.away.left["b.bin"] = 10 ** 6
    with pytest.raises(P.PipelineError, match="b.bin could not be read") as e:
        build._phase_encrypt_standalone()
    assert "not synced" in str(e.value)


def test_the_scan_waits_too_and_says_which_file(build):
    build.away.left["b.bin"] = 3
    build._phase_scan()
    assert sorted(r for r, _p in build.changed_files) == RELS      # the disk gives them in any order (APFS)
    build.changed_files = []
    os.utime(build.project / RELS[1], (1, 1))
    build.away.left["b.bin"] = 10 ** 6
    with pytest.raises(P.PipelineError, match="b.bin could not be read"):
        build._phase_scan()


def test_the_copies_go_with_the_build_and_a_killed_ones_too(build):
    old = build.tmp / "pad_changed_old"
    old.mkdir()
    build._phase_scan()
    held = [d for d in os.listdir(build.tmp) if d.startswith("pad_changed_")]
    assert len(held) == 1 and held != ["pad_changed_old"]
    assert len(os.listdir(build.tmp / held[0])) == 2
    build._drop_held_files()
    assert not [d for d in os.listdir(build.tmp) if d.startswith("pad_changed_")]


def test_a_full_disk_holds_nothing_and_still_builds(build, monkeypatch):
    monkeypatch.setattr(P.shutil, "disk_usage", lambda p: SimpleNamespace(free=0))
    build._phase_scan()
    assert not build._held
    _encrypt_phase(build)
    assert len(build.landed) == 2


def test_cancel_ends_the_wait(build):
    build._phase_scan()
    build._drop_held_files()
    build.away.left["b.bin"] = 10 ** 6
    build.cancelled = True
    with pytest.raises(P.PipelineError, match="canceled by user"):
        build._project_bytes(str(build.project / RELS[1]))


def test_another_error_is_not_waited_for(tmp_path):
    said = []
    with pytest.raises(cloud_files.CloudFileError, match="gone.wav could not be read"):
        cloud_files.read_bytes(str(tmp_path / "gone.wav"), lambda *a: said.append(a))
    assert not said


def test_the_other_makers_scan_still_raises_the_error(tmp_path, monkeypatch):
    (tmp_path / "a").write_bytes(b"x")
    monkeypatch.setattr(checksums, "_stat_and_md5",
                        lambda p: (_ for _ in ()).throw(OSError(60, "timed out")))
    with pytest.raises(OSError):
        checksums.modified_files(str(tmp_path), {"a": "0"})


# ----------------------------------------- the tools a Mac's container is given
@pytest.fixture(scope="module")
def staged(tmp_path_factory):
    root = tmp_path_factory.mktemp("staged")
    mp = pytest.MonkeyPatch()
    mp.setattr(MD, "staged_repo", lambda: str(root))
    MD.stage_rig(REPO)
    mp.undo()
    return root


@pytest.mark.parametrize("tool", ["jjp_emu/mkjjpmodes.py", "spooky_emu/modes/mkspkmodes.py"])
def test_the_staged_mode_builders_start(staged, tool):
    r = subprocess.run([sys.executable, "-B", str(staged / "tools" / tool), "--help"],
                       capture_output=True, text=True, cwd=str(staged), timeout=60)
    assert r.returncode == 0, r.stderr


def test_what_a_dutch_pinball_build_adds_is_staged(staged):
    text = (staged / "tools/dp_emu/mkdpmulti.py").read_text(encoding="utf-8")
    block = text[text.index("MODES_RUNTIME = "):]
    names = re.findall(r'"((?:padvm|proc_modes|spooky_emu)/[^"]+)"', block)
    assert "proc_modes/padmodes_dp.py" in names
    assert [n for n in names if not (staged / "tools" / n).is_file()] == []


#: Only the emulators use these, and each has its own container.
EMULATOR_ONLY = {"cgcpf_emu", "pb_emu", "pedretti_emu", "proc_emu", "replay", "mode_views",
                 "spike3_emu", "rewind"}


def test_every_tools_folder_a_staged_tool_names_is_staged(staged):
    tools = os.path.join(REPO, "tools")
    others = [d for d in os.listdir(tools) if os.path.isdir(os.path.join(tools, d))
              and d not in MD._RIGS and d not in EMULATOR_ONLY]
    named = re.compile(r"""os\.path\.join\([^\n]*["'](%s)["'/]""" % "|".join(map(re.escape, others)))
    found = []
    for root, _dirs, files in os.walk(staged / "tools"):
        for name in files:
            if name.endswith(".py") and not name.startswith("proof_"):
                with open(os.path.join(root, name), encoding="utf-8", errors="replace") as f:
                    found += [(name, m) for m in named.findall(f.read())]
    assert found == []
