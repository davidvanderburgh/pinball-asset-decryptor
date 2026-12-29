"""PAD-2610: every maker's Extract and Write has one bar that only moves forward, its steps named under it.

Three nets, no skip list: every pipeline a maker's factories return names its steps; every such plan is walked the
rough way the old code counted (0-100 several times a step, a step lit again); and JJP's real runs go through with the
disk work stubbed.  The makers with a sample in the suite run their real pipelines in their own tests, where the
``_no_bar_ever_goes_back`` fixture (conftest) watches the bar."""
import ast
import importlib
import inspect
import re
import textwrap
import threading
from unittest import mock

import pytest

from pinball_decryptor.core import progress_plan as PP
from pinball_decryptor.core.registry import all_manufacturers, load_plugins
from tests._bar import Bar

_FACTORY = re.compile(r"make_(dongle_|direct_ssd_)?(extract|write|capture)_pipeline$")


def _returned_classes():
    """``(maker, factory, class)`` for every pipeline class a maker's Extract, Write or Capture factory names."""
    load_plugins()
    out = []
    for mfr in all_manufacturers():
        home = importlib.import_module(type(mfr).__module__)
        for name, fn in inspect.getmembers(type(mfr), inspect.isfunction):
            if not _FACTORY.match(name) or fn.__module__ == "pinball_decryptor.core.registry":
                continue
            tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
            names = dict(vars(home))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):        # an import inside the factory
                    base = importlib.import_module("." * node.level + (node.module or ""), home.__package__)
                    for a in node.names:
                        got = getattr(base, a.name, None)
                        names[a.asname or a.name] = got if got is not None else \
                            importlib.import_module(base.__name__ + "." + a.name)
            for node in ast.walk(tree):
                word = getattr(node, "id", "") or getattr(node, "attr", "")
                if not re.search(r"(Pipeline|Wrapper|pipeline_class)$", word):
                    continue
                cls = names.get(word) if isinstance(node, ast.Name) else \
                    getattr(mfr if node.value.id == "self" else names[node.value.id], word)
                assert inspect.isclass(cls), "%s %s: %s not found" % (mfr.key, name, word)
                out.append((mfr.key, name, cls))
    return sorted(set(out), key=lambda r: (r[0], r[1], r[2].__module__, r[2].__name__))


CLASSES = _returned_classes()
PLANNED = sorted({c for _m, _f, c in CLASSES if c.PLAN_PHASES}, key=lambda c: (c.__module__, c.__name__)) \
    if all(hasattr(c, "PLAN_PHASES") for _m, _f, c in CLASSES) else []


def _source(cls):
    """The code of the methods *cls* really runs: an overridden ``run`` of its base is not one."""
    return "\n".join(textwrap.dedent(inspect.getsource(fn)) for _n, fn in inspect.getmembers(cls, inspect.isfunction)
                     if fn.__module__.startswith("pinball_decryptor.plugins"))


def test_every_maker_is_here():
    makers = {m.key for m in all_manufacturers()}
    assert {m for m, _f, _c in CLASSES} == makers
    for m in makers:
        assert any("extract" in f or "capture" in f for k, f, _c in CLASSES if k == m), m


@pytest.mark.parametrize("maker,factory,cls", CLASSES, ids=lambda v: getattr(v, "__name__", v))
def test_every_extract_and_write_names_its_steps(maker, factory, cls):
    assert issubclass(cls, PP.PlannedRun)
    src = _source(cls)
    if not cls.PLAN_PHASES:
        assert "self.use_plan(" in src, "%s of %s names no steps" % (cls.__name__, maker)
        return
    assert cls.PLAN_KIND and "begin_plan()" in src + inspect.getsource(
        importlib.import_module("pinball_decryptor.core.pipeline_base"))
    assert all(label and share > 0 for label, share, *_r in cls.PLAN_PHASES)
    chips = {n.args[0].value for n in ast.walk(ast.parse(src))
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("_set_phase", "on_phase")
             and n.args and isinstance(n.args[0], ast.Constant)}
    assert max(chips, default=0) < len(cls.PLAN_PHASES), "%s lights a step its plan has no name for" % cls.__name__


def test_no_two_kinds_of_run_share_step_times():
    kinds = {}
    for c in PLANNED:
        kinds.setdefault(c.PLAN_KIND, set()).add(tuple(c.PLAN_BEFORE) + tuple(c.PLAN_PHASES) + tuple(c.PLAN_AFTER))
    assert all(len(v) == 1 for v in kinds.values()), {k: v for k, v in kinds.items() if len(v) > 1}


def _bare(cls, bar):
    """One of *cls* with the callbacks of a run and nothing else: what the plan needs."""
    p = cls.__new__(cls)
    phase, progress, done = cls.PLAN_CALLBACKS
    p.__dict__.update({phase: bar.phase, progress: bar.progress, done: bar.finished, "_cancelled": threading.Event()})
    p.__dict__.setdefault("zip_path", "")
    p.set_step_cb(bar.step)
    return p


@pytest.mark.parametrize("cls", PLANNED, ids=lambda c: c.__module__.split(".")[-2] + "-" + c.__name__)
@pytest.mark.parametrize("end", ["well", "failed", "cancelled"])
def test_a_rough_walk_through_the_steps_never_moves_the_bar_back(cls, end, tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PROGRESS_TIMES", str(tmp_path / "times.json"))
    bar = Bar()
    p = _bare(cls, bar)
    adapter = p.begin_plan()
    phase, progress, done = (getattr(p, n) for n in cls.PLAN_CALLBACKS)
    n = len(p.PLAN_PHASES)
    for key, _label, _share in cls.PLAN_BEFORE:
        adapter.step(key)
        progress(50, 100, key)
    for i in range(n):
        phase(i)
        for job in ("first", "second"):                 # two jobs in one step, each counting 0 to 100
            for at in (0, 40, 100):
                progress(at, 100, job)
        progress(0, 0, "no count")
        if i:
            phase(i - 1)                                # and a step gone back to (a re-extract, slot B)
            progress(0, 100, "again")
            progress(100, 100, "again")
            phase(i)
    if end == "cancelled":
        p._cancelled.set()
    done(end == "well", "")
    if cls.PLAN_ENDS_LATE:
        p.end_plan(end == "well")
    assert adapter.over, "the watchdog goes on after the end"
    bar.check_whole_run(cls.__name__)
    assert bar.phases[:2] == [0, 1] or n < 2            # the step chips still light as before
    assert (tmp_path / "times.json").exists() == (end == "well"), "only a run that went well says how long steps take"


# ---- JJP's own `run`, the disk work stubbed: each phase counts 0 to 100 as the real one does

def _counted(p, words):
    def phase(*_a, **_k):
        p.on_progress(0, 100, words)
        p.on_progress(100, 100, words)
    return phase


@pytest.fixture(autouse=True)
def _no_send_record(monkeypatch):
    from pinball_decryptor.plugins.jjp import remote_access
    monkeypatch.setattr(remote_access, "write_send_record", lambda *a, **k: None)


def _jjp(name, bar, tmp_path, *extra, **attrs):
    from pinball_decryptor.plugins.jjp import pipeline as J
    (tmp_path / "game.iso").write_bytes(b"iso")
    cls = getattr(J, name) if isinstance(name, str) else name
    p = cls(str(tmp_path / "game.iso"), str(tmp_path), *extra, *bar.cbs())
    p.set_step_cb(bar.step)
    ex = mock.MagicMock()
    ex.check_path_accessible.return_value = (True, "")
    ex.to_exec_path.side_effect = str
    p.executor = ex
    for attr in dir(cls):
        if attr != "_phase_plan" and re.match(r"_phase_|_mount_ssd|_cleanup_ssd|_detect_game|_generate_checksums|_ensure_compiler|"
                    r"_mirror_writes|_log_system|_title_|_ssd_left_out|_carry_in_root", attr):
            setattr(p, attr, _counted(p, attr))
    p._check_output_space = p._title_gather = p._title_stage = lambda *a, **k: None
    p._ssd_left_out = p._title_summary = lambda *a, **k: ""
    p._move_image = lambda *a, **k: None
    p.changed_files = [("a", "b")]
    p._output_iso_path = str(tmp_path / "game.iso")
    p._wsl_img = str(tmp_path / "raw.img")
    p._is_iso = lambda: True
    for k, v in attrs.items():
        setattr(p, k, v)
    return p


@pytest.mark.parametrize("name,extra", [
    ("DecryptionPipeline", ()), ("ModPipeline", ()), ("StandaloneDecryptPipeline", ("",)),
    ("StandaloneModPipeline", ("",)), ("DirectSSDDecryptPipeline", ("",)), ("DirectSSDModPipeline", ("",))])
@pytest.mark.parametrize("fails", [False, True])
def test_jjp_real_runs(name, extra, fails, tmp_path):
    from pinball_decryptor.plugins.jjp.pipeline import PipelineError
    bar = Bar()
    p = _jjp(name, bar, tmp_path, *extra)
    if fails:
        def broken(*_a, **_k):
            p.on_progress(70, 100, "half way")
            raise PipelineError("Mount", "no")
        p._phase_mount = p._phase_mount_rw = p._mount_ssd = broken
    p.run()
    assert bar.done is not None and bar.done[0] is (not fails), (bar.done, bar.lines[-3:])
    bar.check_whole_run(name)
    assert p._phase_plan.over
    assert len(bar.steps) > 1


def test_jjp_an_image_that_has_to_be_extracted_again(tmp_path):
    # the mount finds the kept copy bad and goes back to Extract: the bar stays, Mount's step goes on
    bar = Bar()
    p = _jjp("StandaloneDecryptPipeline", bar, tmp_path, "")
    mount = p._phase_mount

    def again():
        mount()
        p.on_phase(0)
        p._phase_extract()
        p.on_phase(1)
        mount()
    p._phase_mount = again
    p.run()
    assert bar.phases[:4] == [0, 1, 0, 1]
    bar.check_whole_run("jjp again")


def test_jjp_write_goes_on_to_the_move_to_the_chosen_folder(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.jjp.manufacturer import _WriteWrapper
    bar = Bar()
    p = _jjp(_WriteWrapper, bar, tmp_path, str(tmp_path / "out" / "mine.iso"))
    monkeypatch.setattr(p, "_move_output", lambda summary: summary)
    p._user_done_cb = lambda ok, words: (bar.check("before the end"), bar.finished(ok, words))
    p.run()
    bar.check_whole_run("jjp write")
    assert bar.steps[-1][2] == "Saving the file to your folder"
    assert p._phase_plan.over


def test_the_check_bites_without_the_plan(tmp_path):
    # the same real run with its plan off is the old bar: every phase starts at the left again
    bar = Bar()
    p = _jjp("StandaloneDecryptPipeline", bar, tmp_path, "", plan_progress=False)
    p.run()
    with pytest.raises(AssertionError, match="the bar went back"):
        bar.check("old")


@pytest.mark.parametrize("cls", [c for c in PLANNED if c.PLAN_BEFORE], ids=lambda c: c.__name__)
def test_a_write_with_nothing_to_convert_starts_at_the_left(cls):
    bar = Bar()
    p = _bare(cls, bar)
    p.begin_plan()
    getattr(p, cls.PLAN_CALLBACKS[0])(0)
    assert bar.bar[0][0] == 0.0
    assert bar.steps[0][:2] == (1, len(p.PLAN_PHASES) + len(cls.PLAN_AFTER))
    p.end_plan(False)
