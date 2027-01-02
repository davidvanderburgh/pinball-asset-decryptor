"""PAD-2321: on a Mac every page that runs a Linux tool starts the container itself.

Only the Multi-boot tab did, so a JJP modes stick died on "No such container:
pad-multiboot-worker" on a Mac whose Docker was fine.  The engine is a fake here; the real
one was run by hand (Toy Story, Docker 29).
"""
import os
import sys
import threading
import types

import pytest

from pinball_decryptor.webui import modes_jjp
from pinball_decryptor.webui import multiboot_core as mt
from pinball_decryptor.webui import multiboot_docker as D
from tests.test_multiboot_docker import _Fake, mac  # noqa: F401
from tests.test_webui_modes_jjp import (_fake_runtime, _jjp, _open_wonka, _stock_iso, _wait,  # noqa: F401
                                        preview_on)
from tests.webui_harness import web_app

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def engine(mac, monkeypatch):  # noqa: F811
    """A Mac with the image built and no container."""
    fake = _Fake(arch=D.ARCH)
    monkeypatch.setattr(D, "_docker", fake)
    monkeypatch.setattr(D, "unavailable_reason", lambda: "")
    monkeypatch.setattr(D, "unseen_mounts", lambda dirs: [])
    monkeypatch.setattr(D, "settle_reads", lambda reads, log=None: None)
    monkeypatch.setattr(D, "_HELD", {"runs": 0})
    monkeypatch.setattr(D, "_PREVIEW_BUSY", {})
    fake.staged = []
    monkeypatch.setattr(D, "stage_rig", fake.staged.append)
    return fake


def _runs(fake):
    return [c for c in fake.calls if c[0] == "run"]


def _up(fake, *dirs):
    fake.container = (fake.image_id, {D.cache_root()} | set(dirs))


# ------------------------------------------------------------------ the container
def test_acquire_starts_the_container_with_the_runs_folders_and_holds_it(engine):
    release = D.acquire(["/Volumes/SSD/a.iso", "/Users/t/out/x.so"], ["/Volumes/SSD/a.iso"], "/repo")
    run = _runs(engine)[0]
    assert "/Volumes/SSD:/host/Volumes/SSD" in run and "/Users/t/out:/host/Users/t/out" in run
    assert D.held() == 1
    release()
    release()                                   # once too often is harmless
    assert D.held() == 0


def test_a_container_that_has_the_folders_already_is_kept(engine):
    _up(engine, "/Users/t", "/Volumes/SSD")
    D.ensure_container(["/Users/t/deep/a.iso"], "/repo")
    assert not _runs(engine)
    D.ensure_container(["/Users/tom/a.iso"], "/repo")      # /Users/t is not above /Users/tom
    assert len(_runs(engine)) == 1


def test_a_restart_keeps_the_folders_it_had_so_two_pages_do_not_take_turns(engine, monkeypatch):
    monkeypatch.setattr(D.os.path, "isdir", lambda p: p != "/Volumes/Gone" and not p.endswith(".iso"))
    _up(engine, "/Users/t", "/Volumes/Gone")
    D.ensure_container(["/Volumes/SSD/a.iso"], "/repo")
    run = _runs(engine)[0]
    assert "/Volumes/SSD:/host/Volumes/SSD" in run and "/Users/t:/host/Users/t" in run
    assert not any("Gone" in a for a in run)
    D.ensure_container(["/Users/t/b.iso"], "/repo")
    assert len(_runs(engine)) == 1


def test_an_old_folder_the_engine_refuses_does_not_fail_the_run(engine, monkeypatch):
    monkeypatch.setattr(D.os.path, "isdir", lambda p: not p.endswith(".iso"))
    _up(engine, "/Users/t")
    real = D._docker

    def docker(args, timeout=30):
        if args[0] == "run" and any(a.startswith("/Users/t:") for a in args):
            engine.calls.append(list(args))
            return types.SimpleNamespace(returncode=125, stdout="", stderr="mounts denied")
        return real(args, timeout)
    monkeypatch.setattr(D, "_docker", docker)
    D.ensure_container(["/Volumes/SSD/a.iso"], "/repo")
    runs = _runs(engine)
    assert len(runs) == 2 and "/Volumes/SSD:/host/Volumes/SSD" in runs[1]
    assert "/Users/t:/host/Users/t" not in runs[1]


def test_a_disk_plugged_in_later_restarts_a_container_that_only_has_the_folder_above(engine, monkeypatch):
    _up(engine, "/Volumes")
    monkeypatch.setattr(D, "unseen_mounts", lambda dirs: [] if _runs(engine) else ["/Volumes/New"])
    D.ensure_container(["/Volumes/New/a.iso"], "/repo")
    assert len(_runs(engine)) == 1


def test_a_run_in_the_container_is_never_restarted_or_its_scripts_rewritten(engine):
    _up(engine, "/Users/t")
    with D.session(["/Users/t/a.iso"], [], "/repo"):
        D.ensure_container(["/Users/t/b.iso"], "/repo")
        assert engine.staged == ["/repo"]
        with pytest.raises(D.Busy) as e:
            D.ensure_container(["/Volumes/SSD/a.iso"], "/repo")
        assert "busy with another build" in str(e.value) and "/Volumes/SSD" in str(e.value)
        assert D.ensure_ready_container(["/Volumes/SSD/a.iso"], "/repo") is False
        assert "busy" in D.preview_reason(["/Volumes/SSD/a.iso"])
        assert not any(c[0] in ("rm", "run") for c in engine.calls)
    # the run is over: the same preview gets its container
    assert D.ensure_ready_container(["/Volumes/SSD/a.iso"], "/repo") is True
    assert len(_runs(engine)) == 1


def test_a_cancel_while_the_image_builds_is_a_cancel_not_an_error(engine, monkeypatch):
    stop = []

    def broken(log=None):
        stop.append(1)
        raise RuntimeError("the build was killed")
    monkeypatch.setattr(D, "ensure_image", broken)
    with pytest.raises(D.Cancelled):
        D.acquire(["/Users/t/a.iso"], [], "/repo", cancelled=lambda: bool(stop))
    assert D.held() == 0


def test_nothing_happens_off_a_mac(monkeypatch):
    monkeypatch.setattr(D, "enabled", lambda: False)
    monkeypatch.setattr(D, "_docker", lambda *a, **k: pytest.fail("no engine off a Mac"))
    with D.session(["/a"], ["/a"], "/repo"):
        assert D.held() == 0


def test_the_stage_has_what_the_jjp_tools_read(mac):  # noqa: F811
    root = D.stage_rig(REPO)
    eng = os.path.join(root, "pinball_decryptor", "core", "video_mode", "engine")
    src = os.path.join(REPO, "pinball_decryptor", "core", "video_mode", "engine")
    want = {n for n in os.listdir(src) if n.endswith((".c", ".h", ".py"))}
    assert want and set(os.listdir(eng)) == want
    assert os.path.isfile(os.path.join(root, "pinball_decryptor", "__init__.py"))
    assert " g++ " in D.DOCKERFILE and " procps " in D.DOCKERFILE


def test_a_file_the_app_ships_is_named_by_its_staged_copy(mac, monkeypatch):  # noqa: F811
    app = "/Applications/PAD.app/Contents/Resources"
    monkeypatch.setattr(mt, "rig_repo_dir", lambda: app)
    assert mt.wsl(app + "/tools/jjp_emu/modes/ports/ToyStory-v02.04.json") == \
        "/tmp/repo/tools/jjp_emu/modes/ports/ToyStory-v02.04.json"
    assert mt.wsl("/Users/t/a.iso") == "/host/Users/t/a.iso"


# ------------------------------------------------------------------ the JJP Modes page
@pytest.fixture
def toolbox(monkeypatch):
    """The Mac route on, its container a record of what was asked for."""
    t = types.SimpleNamespace(asked=[], up=0, exc=None, signals=[], gate=None, cancels=[])

    def acquire(paths, reads, repo_src, log=None, cancelled=None):
        t.asked.append(([str(p) for p in paths], [str(p) for p in reads]))
        if log:
            log("still building the Linux toolbox image")
        if t.gate is not None:
            t.gate.wait(20)
            if cancelled():
                raise D.Cancelled("canceled")
        if t.exc:
            raise t.exc
        t.up += 1

        def release():
            t.up -= 1
        return release
    monkeypatch.setattr(D, "enabled", lambda: True)
    monkeypatch.setattr(D, "acquire", acquire)
    monkeypatch.setattr(D, "remap_argv", lambda argv: argv)
    monkeypatch.setattr(D, "signal_running", t.signals.append)

    def cancel_build():
        t.cancels.append(1)
        if t.gate is not None:
            t.gate.set()
    monkeypatch.setattr(D, "cancel_build", cancel_build)
    real = modes_jjp.JjpModesMixin._jjp_stream

    def stream(self, argv, lines, tick):
        assert t.up == 1, "a tool ran with no container up"
        return real(self, argv, lines, tick)
    monkeypatch.setattr(modes_jjp.JjpModesMixin, "_jjp_stream", stream)
    return t


def _stick_page(w, tmp_path):
    iso, stick = _stock_iso(tmp_path), tmp_path / "E"
    stick.mkdir()
    _open_wonka(w)
    w.call("modes.jjp_set_iso", str(iso))
    w.call("modes.jjp_set_stick", str(stick))
    return iso


def test_the_stick_starts_the_container_first(tmp_path, preview_on, monkeypatch, toolbox):  # noqa: F811
    calls = _fake_runtime(tmp_path, monkeypatch)
    with web_app(tmp_path, mfr="jjp") as w:
        iso = _stick_page(w, tmp_path)
        w.call("modes.jjp_write_stick")
        assert _wait(w, lambda: _jjp(w)["stick"].get("done"))
        assert _jjp(w)["stick"]["ok"], _jjp(w)["stick"]
        assert len(calls) == 1
        assert toolbox.asked == [([str(iso), modes_jjp.CM.modes_root()], [str(iso)])]
        assert toolbox.up == 0
        # the runtime is kept, so the next stick needs no container
        w.call("modes.jjp_write_stick")
        assert _wait(w, lambda: _jjp(w)["stick"].get("done"))
        assert len(toolbox.asked) == 1


def test_a_container_that_will_not_start_says_why(tmp_path, preview_on, monkeypatch, toolbox):  # noqa: F811
    _fake_runtime(tmp_path, monkeypatch)
    toolbox.exc = RuntimeError("Docker is not running.")
    with web_app(tmp_path, mfr="jjp") as w:
        _stick_page(w, tmp_path)
        w.call("modes.jjp_write_stick")
        assert _wait(w, lambda: _jjp(w)["stick"].get("done"))
        assert _jjp(w)["stick"]["msg"] == "Docker is not running."


def test_cancel_stops_the_first_set_up(tmp_path, preview_on, monkeypatch, toolbox):  # noqa: F811
    _fake_runtime(tmp_path, monkeypatch)
    toolbox.gate = threading.Event()
    with web_app(tmp_path, mfr="jjp") as w:
        _stick_page(w, tmp_path)
        w.call("modes.jjp_write_stick")
        assert _wait(w, lambda: toolbox.asked)
        w.call("modes.jjp_stick_cancel")
        assert _wait(w, lambda: _jjp(w)["stick"].get("done"))
        assert _jjp(w)["stick"]["msg"] == "Canceled." and toolbox.cancels
        assert not _jjp(w)["stick"]["runtime_ready"]


def test_cancel_stops_the_tool_inside_the_container(tmp_path, preview_on, monkeypatch, toolbox):  # noqa: F811
    slow = [sys.executable, "-u", "-c", "import time; print('restoring', flush=True); time.sleep(60)"]
    monkeypatch.setattr(modes_jjp.JjpModesMixin, "jjp_runtime_argv", lambda self, i, o: slow)
    svc = {}

    def signal(pattern):
        toolbox.signals.append(pattern)
        svc["p"].terminate()
    monkeypatch.setattr(D, "signal_running", signal)
    with web_app(tmp_path, mfr="jjp") as w:
        _stick_page(w, tmp_path)
        w.call("modes.jjp_write_stick")
        page = w.window.service("modes")
        assert _wait(w, lambda: hasattr(page._jjp_proc, "terminate"))
        svc["p"] = page._jjp_proc
        w.call("modes.jjp_stick_cancel")
        assert _wait(w, lambda: _jjp(w)["stick"].get("done"))
        assert _jjp(w)["stick"]["msg"] == "Canceled."
        assert toolbox.signals == ["tools/jjp_emu/mkjjp[m]odes.py runtime"] and toolbox.up == 0


def test_the_iso_build_starts_the_container_with_its_folders(tmp_path, preview_on, monkeypatch,  # noqa: F811
                                                             toolbox):
    out = tmp_path / "new" / "Wonka-modes.iso"
    out.parent.mkdir()
    monkeypatch.setattr(modes_jjp.JjpModesMixin, "jjp_build_argv", lambda self, i, o: [
        sys.executable, "-c", "import sys; open(sys.argv[1], 'wb').write(b'x')", o])
    with web_app(tmp_path, mfr="jjp") as w:
        iso = _stick_page(w, tmp_path)
        w.call("modes.jjp_set_out", str(out))
        w.call("modes.jjp_build")
        assert _wait(w, lambda: _jjp(w)["build"].get("done"))
        assert _jjp(w)["build"]["ok"], _jjp(w)["build"]
        paths, reads = toolbox.asked[0]
        assert paths == [str(iso), str(out), modes_jjp.CM.modes_root()]
        assert reads == [str(iso)]


def test_running_a_game_is_refused_on_a_mac(tmp_path, preview_on, toolbox):  # noqa: F811
    with web_app(tmp_path, mfr="jjp") as w:
        _stick_page(w, tmp_path)
        page = w.window.service("modes")
        for name in ("jjp_try", "jjp_show_in_game"):
            with pytest.raises(ValueError, match="do not run in the app on a Mac"):
                w.run(getattr(page, name))
        assert not toolbox.asked


# ------------------------------------------------------------------ the test card and the card preview
def test_the_test_card_runs_its_steps_with_its_folders_mounted(tmp_path, monkeypatch):
    from pinball_decryptor.webui.tabs import testcard as T
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(D, "enabled", lambda: True)
    monkeypatch.setattr(D, "cache_root", lambda: str(cache))
    asked, works = [], []

    def acquire(paths, reads, repo_src, log=None, cancelled=None):
        asked.append((paths, reads))
        return lambda: asked.append("released")
    monkeypatch.setattr(D, "acquire", acquire)
    monkeypatch.setattr(T.tc, "is_spike3_source", lambda s: False)
    monkeypatch.setattr(T.tc, "stage", lambda items, d, *a, **k: works.append(d) or [])
    monkeypatch.setattr(mt, "testcard_commands", lambda *a, **k: [("testcard", ["x"])])
    seen = types.SimpleNamespace(end=None)
    me = types.SimpleNamespace(_cancel=False, _say=lambda s: None, _pub_soon=lambda: None,
                               _steps=lambda m, c: (asked.append("steps"), (True, ""))[1],
                               _extras=lambda *a: (True, ""),
                               _finish=lambda ok, why, out: setattr(seen, "end", (ok, why)))
    cls = next(c for c in vars(T).values() if isinstance(c, type) and "_steps" in vars(c))
    cls._run(me, "/Volumes/a.raw", "/Users/t/out.raw", [])
    assert asked == [(("/Volumes/a.raw", "/Users/t/out.raw"), ("/Volumes/a.raw",)), "steps", "released"]
    assert seen.end == (True, "") and works[0].startswith(str(cache))


def test_the_card_preview_never_builds_the_image(tmp_path, monkeypatch):
    from pinball_decryptor.webui import card_preview as CP
    monkeypatch.setattr(D, "enabled", lambda: True)
    monkeypatch.setattr(D, "image_ready", lambda: False)
    monkeypatch.setattr(D, "ensure_ready_container", lambda *a, **k: pytest.fail("built behind the user"))
    with pytest.raises(RuntimeError, match="not set up on this Mac yet"):
        CP.menu_png("/Volumes/a.raw", str(tmp_path / "o"), None)
