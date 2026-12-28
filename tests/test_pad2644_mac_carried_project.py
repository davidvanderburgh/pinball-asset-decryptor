"""PAD-2644: on a Mac a JJP build's project for PAD is made where the container can read it, not in the Mac's temp
folder, which it cannot see (xorriso: "Cannot determine attributes of source file")."""
import os
import zipfile

import pytest

from pinball_decryptor.core import project_carrier as PC
from pinball_decryptor.plugins.jjp import executor as X
from pinball_decryptor.plugins.jjp import pipeline as P


class _Docker(X.DockerExecutor):
    def __init__(self, cache):
        super().__init__()
        self.cache = str(cache)

    def _cache_dir(self):
        return self.cache


class _Local(X.CommandExecutor):
    def to_exec_path(self, host_path):
        return "/linux/" + os.path.basename(host_path)


def _carrier(tmp_path, monkeypatch):
    """A carrier whose bundle is one small file, whatever the level."""
    def settings(project, folder, **k):
        os.makedirs(folder)
        with open(os.path.join(folder, "pad_project.json"), "w") as f:
            f.write("{}")
        return {"settings": ["one"]}
    monkeypatch.setattr(PC.PB, "assemble_settings", settings)
    monkeypatch.setattr(PC, "_add_modes", lambda *a: 0)
    monkeypatch.setattr(PC, "level", lambda project: "standard")
    project = tmp_path / "project"
    project.mkdir()

    class _Jjp:
        key = "jjp"
    return PC.Carrier(str(project), _Jjp())


def _pipe(ex, carry):
    pipe = object.__new__(P.StandaloneModPipeline)
    pipe.executor, pipe.carry, pipe.cancelled, pipe.lines = ex, carry, False, []
    pipe.log = lambda text, *a: pipe.lines.append(text)
    return pipe


@pytest.fixture
def cache(tmp_path):
    d = tmp_path / "cache"
    d.mkdir()
    return d


@pytest.mark.parametrize("step", [None, 40])
def test_the_iso_gets_it_from_the_shared_folder(step, cache, tmp_path, monkeypatch):
    left = cache / "pad_project_killed"                 # a killed run's
    left.mkdir()
    (cache / "partclone_to_raw.py").write_text("x")
    pipe = _pipe(_Docker(cache), _carrier(tmp_path, monkeypatch))
    if step:
        pipe._CARRIED_PART = step
    parts = pipe._carried_parts()
    assert len(parts) > 1 if step else len(parts) == 1
    whole = b""
    for path, _name in parts:
        assert path.startswith("/tmp/pad_project_")     # /tmp is the shared folder in the container
        whole += (cache / path[len("/tmp/"):]).read_bytes()
    (tmp_path / "got.zip").write_bytes(whole)
    assert zipfile.is_zipfile(tmp_path / "got.zip")
    assert not left.exists()
    pipe.carry.close()
    assert os.listdir(cache) == ["partclone_to_raw.py"]


def test_elsewhere_it_stays_in_the_temp_folder(tmp_path, monkeypatch):
    pipe = _pipe(_Local(), _carrier(tmp_path, monkeypatch))
    assert pipe._carried_parts() == [("/linux/standard.zip", PC.NAME)]
    assert pipe.carry.root is None
    pipe.carry.close()


@pytest.mark.parametrize("native", [None, "/opt/homebrew/sbin/debugfs"])
def test_a_drive_image_gets_a_path_its_debugfs_can_open(native, cache, tmp_path, monkeypatch):
    pipe = _pipe(_Docker(cache), _carrier(tmp_path, monkeypatch))
    pipe._native_debugfs_path = native
    wrote = []

    def debugfs(command, writable=False, timeout=0):
        if command == "stats":
            return "Free blocks: 900000\nBlock size: 4096\n"
        if command.startswith("write"):
            wrote.append(command.split('"')[1])
        if command.startswith("stat "):
            return "Size: %d" % os.path.getsize(pipe.carry.packed())
        return ""
    pipe._debugfs_run = debugfs
    pipe._carry_in_root()
    assert pipe.lines == []
    if native:
        assert wrote == [pipe.carry.packed()]
    else:
        assert wrote[0].startswith("/tmp/pad_project_")
    pipe.carry.close()
