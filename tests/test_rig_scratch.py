"""PAD-1706: a rig proof run's scratch folder is removed when the run ends (also when it fails or is killed: the
next run's sweep), and no run keeps a card cache of its own."""
import glob
import json
import os
import re
import subprocess
import sys
import textwrap
import time

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(REPO, "scripts")
sys.path.insert(0, SCRIPTS)
import rig_scratch as RS  # noqa: E402


def _child(code, base, *extra):
    """Run ``code`` in a fresh python with rig_scratch importable; it prints its scratch path first."""
    pre = "import sys; sys.path.insert(0, %r); import rig_scratch\n" % SCRIPTS
    return subprocess.Popen([sys.executable, "-c", pre + textwrap.dedent(code), base] + list(extra),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def test_made_folder_names_its_owner_and_goes_at_exit(tmp_path):
    p = _child("""
        d = rig_scratch.make("pad1706rig-", sys.argv[1], log=None)
        open(d + "/big.bin", "wb").write(b"x" * 1000)
        print(d, flush=True)
    """, str(tmp_path))
    out, err = p.communicate(timeout=60)
    d = out.strip()
    assert p.returncode == 0, err
    assert os.path.basename(d).startswith("pad1706rig-")
    assert not os.path.exists(d)
    assert os.listdir(tmp_path) == []


def test_a_run_that_fails_still_removes_its_folder(tmp_path):
    p = _child("""
        d = rig_scratch.make("pad1706rig-", sys.argv[1], log=None)
        print(d, flush=True)
        raise RuntimeError("the rig said no")
    """, str(tmp_path))
    out, err = p.communicate(timeout=60)
    assert p.returncode == 1 and "the rig said no" in err
    assert not os.path.exists(out.strip())


def test_keep_env_keeps_it(tmp_path, monkeypatch):
    monkeypatch.setenv(RS.KEEP_ENV, "1")
    p = _child("""
        d = rig_scratch.make("pad1706rig-", sys.argv[1], log=None)
        print(d, flush=True)
    """, str(tmp_path))
    out, _ = p.communicate(timeout=60)
    d = out.strip()
    assert os.path.isdir(d)
    owner = RS.read_owner(d)
    assert owner and not RS.owner_alive(owner)        # its run is gone: the next sweep takes it
    assert RS.sweep(str(tmp_path)) == [d]


def test_a_killed_run_is_swept_by_the_next_and_a_live_one_is_not(tmp_path):
    live = _child("""
        import time
        d = rig_scratch.make("pad1706rig-", sys.argv[1], log=None)
        print(d, flush=True)
        time.sleep(120)
    """, str(tmp_path))
    killed = _child("""
        import time
        d = rig_scratch.make("pad1706rig-", sys.argv[1], log=None)
        open(d + "/image.bin", "wb").write(b"x" * 4096)
        print(d, flush=True)
        time.sleep(120)
    """, str(tmp_path))
    try:
        d_live = live.stdout.readline().strip()
        d_killed = killed.stdout.readline().strip()
        killed.kill()                                 # TerminateProcess: no finally, no atexit
        killed.wait(30)
        assert os.path.isdir(d_killed)
        assert RS.stale(d_killed) and not RS.stale(d_live)
        msgs = []
        d_new = RS.make("pad1706rig-", str(tmp_path), log=msgs.append)
        assert not os.path.exists(d_killed), msgs
        assert os.path.isdir(d_live)
        assert any("is gone" in m for m in msgs)
        RS.cleanup()
        assert not os.path.exists(d_new)
    finally:
        live.kill()
        live.wait(30)


def test_old_shape_folders_without_owner_go_only_when_long_untouched(tmp_path):
    old = tmp_path / "pad1660rig-8s_rz6dr"
    (old / "tmp" / "spike2_card_cache" / "de80eba7").mkdir(parents=True)
    (old / "tmp" / "spike2_card_cache" / "de80eba7" / "image.bin").write_bytes(b"x" * 100)
    young = tmp_path / "pad1715rig-xpwj5p1f"
    (young / "tmp").mkdir(parents=True)
    deep_new = tmp_path / "pad1668rig-ccjry85r"
    (deep_new / "tmp" / "spike2_mode_tryit" / "set").mkdir(parents=True)
    other = [tmp_path / "pad_state_1706.json", tmp_path / "spike2_card_cache", tmp_path / "pad1671h-abcdefgh",
             tmp_path / "padshot-abcdefgh"]
    other[0].write_text("{}")
    for o in other[1:]:
        o.mkdir()
    long_ago = time.time() - RS.OWNERLESS_GRACE - 3600
    for root, dirs, files in os.walk(old):
        for n in dirs + files:
            os.utime(os.path.join(root, n), (long_ago, long_ago))
    os.utime(old, (long_ago, long_ago))
    for root, dirs, files in os.walk(deep_new):           # old at the top, but written deep inside just now
        os.utime(root, (long_ago, long_ago))
    (deep_new / "tmp" / "spike2_mode_tryit" / "set" / "image.bin").write_bytes(b"y")
    gone = RS.sweep(str(tmp_path))
    assert gone == [str(old)]
    assert young.is_dir() and deep_new.is_dir()
    assert all(o.exists() for o in other)


def test_an_old_folder_held_only_by_an_orphaned_server_is_dead(tmp_path, monkeypatch):
    """A run killed before PAD-1706 left its app server running from its folder: the server keeps touching the
    folder (so it never ages), but its parent - the run - is gone. A server whose run is alive keeps it."""
    orphaned, running = tmp_path / "pad1715rig-bjlddh5i", tmp_path / "pad1715rig-xpwj5p1f"
    for d in (orphaned, running):
        d.mkdir()
    procs = [(101, 50, r'C:\Python314\python.exe %s launch1715.py --serve' % (orphaned / "x")),
             (102, 60, r'C:\Python314\python.exe %s --serve' % (running / "launch1715.py"))]
    starts = {101: 1000, 102: 1000, 60: 900}            # 50 is gone; 60 (the live run) started before its server
    monkeypatch.setattr(RS, "process_start", lambda pid: starts.get(int(pid)))
    assert "left running by its gone run" in RS.stale(str(orphaned), procs=procs)
    assert RS.stale(str(running), procs=procs) == ""
    starts[50] = 2000                                   # a NEWER process took the dead run's id: still an orphan
    assert RS.stale(str(orphaned), procs=procs)


def test_card_cache_dir_follows_the_shared_setting(monkeypatch, tmp_path):
    from pinball_decryptor.plugins.stern import engine
    monkeypatch.delenv(engine.CARD_CACHE_DIR_ENV, raising=False)
    import tempfile
    assert engine.card_cache_dir() == os.path.join(tempfile.gettempdir(), "spike2_card_cache")
    monkeypatch.setenv(engine.CARD_CACHE_DIR_ENV, str(tmp_path / "shared"))
    assert engine.card_cache_dir() == str(tmp_path / "shared")


FAKE_SERVER = """
import json, os, sys, time
json.dump({"cache": os.environ.get("PAD_CARD_CACHE_DIR"), "temp": os.environ.get("TEMP"), "pid": os.getpid()},
          open(os.path.join(os.environ["APPDATA"], "seen.json"), "w"))
print("http://127.0.0.1:1/?t=x", flush=True)
time.sleep(300)
"""


def test_a_run_with_its_own_temp_shares_the_host_card_cache(tmp_path):
    import tempfile
    import webui_shot
    fake = tmp_path / "fake_server.py"
    fake.write_text(FAKE_SERVER)
    seen = []
    for extra in ({"TEMP": str(tmp_path / "s1" / "tmp")}, {}, {"TEMP": "x", "PAD_CARD_CACHE_DIR": "mine"}):
        scratch = tmp_path / ("s%d" % (len(seen) + 1))
        scratch.mkdir()
        proc, _url = webui_shot.start_server(None, str(scratch), extra_env=extra, app_cmd=[sys.executable, str(fake)])
        for _ in range(100):
            if (scratch / "cfg" / "seen.json").exists():
                break
            time.sleep(0.1)
        time.sleep(0.3)
        seen.append(json.loads((scratch / "cfg" / "seen.json").read_text()))
    webui_shot.stop_all()
    assert seen[0]["cache"] == os.path.join(tempfile.gettempdir(), "spike2_card_cache")
    assert seen[1]["cache"] in (None, os.environ.get("PAD_CARD_CACHE_DIR"))
    assert seen[2]["cache"] == "mine"
    for s in seen:
        assert RS.process_start(s["pid"]) is None       # stop_all stopped them


@pytest.mark.skipif(os.name != "nt", reason="the job object is Windows' way to end a child with its parent")
def test_the_server_dies_with_a_killed_run(tmp_path):
    fake = tmp_path / "fake_server.py"
    fake.write_text(FAKE_SERVER)
    (tmp_path / "s").mkdir()
    parent = subprocess.Popen([sys.executable, "-c", textwrap.dedent("""
        import sys, time
        sys.path.insert(0, %r)
        import webui_shot
        proc, url = webui_shot.start_server(None, sys.argv[1], app_cmd=[sys.executable, sys.argv[2]])
        print(proc.pid, flush=True)
        time.sleep(300)
    """ % SCRIPTS), str(tmp_path / "s"), str(fake)], stdout=subprocess.PIPE, text=True)
    child = int(parent.stdout.readline().strip())
    assert RS.process_start(child) is not None
    parent.kill()
    parent.wait(30)
    for _ in range(50):
        if RS.process_start(child) is None:
            break
        time.sleep(0.2)
    assert RS.process_start(child) is None


def test_every_rig_proof_takes_its_scratch_from_rig_scratch():
    """A new proof copied from an old one must not bring back tempfile.mkdtemp for its scratch (55 GB, 2026-11-29)."""
    bad = []
    for f in sorted(glob.glob(os.path.join(SCRIPTS, "proof_pad*_rig.py"))):
        s = open(f, encoding="utf-8").read()
        if re.search(r'mkdtemp\(\s*prefix\s*=\s*["\']pad\d+(rig|app)-', s):
            bad.append(os.path.basename(f))
    assert not bad, "use rig_scratch.make() for the scratch: %s" % bad
