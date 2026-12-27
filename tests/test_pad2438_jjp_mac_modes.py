"""PAD-2438: a JJP Write on a Mac puts attract items and modes in the image too, with the Modes tab's toolbox."""
import os
import threading

import pytest

from pinball_decryptor.plugins.jjp import custom_modes as CM
from pinball_decryptor.plugins.jjp import executor as X
from pinball_decryptor.plugins.jjp import pipeline as P
from pinball_decryptor.webui import multiboot_docker as MD

LABEL = "ToyStory-v02.04"


class _Docker(X.DockerExecutor):
    """The Mac's executor with every docker command recorded, not run."""

    def __init__(self, tmp, out=("ok",)):
        super().__init__()
        self.tmp, self.out, self.streamed, self.ready = str(tmp), out, [], []
        self._container_running = True

    def host_tmp_dir(self):
        return self.tmp

    _cache_dir = host_tmp_dir

    def _cli(self):
        return "docker"

    def _env(self):
        return {}

    def toolbox_ready(self, repo, log=None):
        self.ready.append(repo)

    def _stream_argv(self, argv, bash_cmd, timeout):
        self.streamed.append(argv)
        yield from self.out


@pytest.fixture
def ran(monkeypatch):
    calls = []

    class _Done:
        returncode, stdout, stderr = 0, "", ""

    def run(argv, **k):
        calls.append(argv)
        return _Done()
    monkeypatch.setattr(X.subprocess, "run", run)
    return calls


@pytest.fixture
def staged(monkeypatch, tmp_path):
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "modes"))
    d = CM.title_dir(LABEL, seed=False)
    os.makedirs(d)
    with open(os.path.join(d, "one.mp4"), "wb") as f:
        f.write(b"x")
    with open(os.path.join(d, "title.cfg"), "w") as f:
        f.write("attract_item = one.mp4\n")
    return d


def _pipe(ex, tmp_path, changed=()):
    pipe = object.__new__(P.StandaloneModPipeline)
    pipe.executor, pipe.lines = ex, []
    pipe.assets_folder = str(tmp_path)
    pipe.log = lambda text, *a: pipe.lines.append(text)
    pipe.on_progress = lambda *a: None
    pipe.cancelled, pipe.changed_files, pipe._remote_config = False, list(changed), None
    pipe.default_settings, pipe._title_left_out = None, ""
    pipe._title_label, pipe._title_words = LABEL, "attract mode items (1 clip)"
    pipe._raw_img_path, pipe.image_path = "/var/tmp/jjp_raw_x.img", str(tmp_path / (LABEL + ".iso"))
    return pipe


def test_the_toolbox_gets_the_folder_and_the_unpacked_game(staged, ran, tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    ex = _Docker(cache)
    pipe = _pipe(ex, tmp_path)
    pipe._title_stage()
    assert ex.ready and not pipe._title_left_out, pipe.lines
    (argv,) = ex.streamed
    assert argv[:2] == ["docker", "run"] and "--rm" in argv and MD.IMAGE in argv
    assert argv[argv.index("--volumes-from") + 1] == X._DOCKER_CONTAINER
    assert argv[argv.index("--name") + 1] == X._TOOLBOX_CONTAINER
    tool = argv[argv.index(MD.IMAGE) + 1:]
    assert tool[:4] == ["python3", "-u", "tools/jjp_emu/mkjjpmodes.py", "stage"]
    assert tool[tool.index("--raw") + 1] == "/var/tmp/jjp_raw_x.img"
    assert tool[tool.index("--modes") + 1].startswith("/tmp/")
    assert tool[tool.index("--port") + 1] == "tools/jjp_emu/modes/ports/%s.json" % LABEL
    assert os.listdir(cache) == [], "the copy is gone after the build"
    assert os.path.isfile(os.path.join(staged, "title.cfg"))


@pytest.mark.parametrize("changed", [(), ("a.png",)])
def test_no_toolbox_says_why(staged, ran, tmp_path, changed):
    ex = _Docker(tmp_path)

    def none(repo, log=None):
        raise RuntimeError("Docker is not running.")
    ex.toolbox_ready = none
    pipe = _pipe(ex, tmp_path, changed)
    if changed:
        pipe._title_stage()
        said = pipe._title_left_out
    else:
        with pytest.raises(P.PipelineError) as e:
            pipe._title_stage()
        said = str(e.value)
    assert "attract mode items (1 clip)" in said and "Docker is not running." in said


def test_the_worker_has_a_var_tmp_volume(ran, tmp_path):
    ex = _Docker(tmp_path)
    ex._container_running = False
    ex.start_container()
    start = next(a for a in ran if a[1] == "run")
    vol = X._GAMES_VOLUME + ":/var/tmp"         # PAD-2452: a named one, so the unpacked games stay
    assert vol in start and start[start.index(vol) - 1] == "-v"
    del ran[:]
    ex.stop_container()
    assert ["docker", "rm", "-f", "-v", X._DOCKER_CONTAINER] in ran


@pytest.mark.parametrize("doing", ["", "image", "run"])
def test_cancel_stops_what_the_toolbox_is_doing(ran, monkeypatch, tmp_path, doing):
    built = []
    monkeypatch.setattr(MD, "cancel_build", lambda: built.append(1))
    ex = _Docker(tmp_path)
    ex._toolbox = doing
    ex.kill()
    for t in threading.enumerate():
        if t is not threading.current_thread() and t.daemon and "_stop_toolbox" in t.name:
            t.join(5)
    assert bool(built) == (doing == "image")
    assert any(a[1] == "stop" and a[-1] == X._TOOLBOX_CONTAINER for a in ran) == (doing == "run")
