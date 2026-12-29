"""PAD-2207: every bulk read of a card image off a Windows drive takes the machine's one copy lock.

2026-12-18: a Spike 2 card copy and a Spike 3 store build read D: at once through 9p and both crawled at 2-3 MB/s
(~150 MB/s alone). cardstage.sh's copies took turns with each other, but s3store.py builds, a plain boot's copier and
the Pinball Brothers restore took no lock at all. Now they share tools/spike2_emu/copylock.sh's lock (s3store.py keeps
the same path rules in Python).
"""
import os
import subprocess
import sys
import textwrap
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "spike2_emu")
sys.path.insert(0, os.path.join(ROOT, "tools", "spike3_emu"))
import s3store  # noqa: E402

LINUX = sys.platform.startswith("linux")


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


# --- the one lock: same path rules in the shell helper and in s3store ---------------------------------------------
def test_s3store_and_copylock_sh_name_the_same_lock(monkeypatch):
    cl = _read("tools", "spike2_emu", "copylock.sh")
    for lit in ("/mnt/wsl/pad-cardstage-copy.lock", "/tmp/pad-cardstage-copy.lock", "PAD_COPY_LOCK"):
        assert lit in cl
        assert lit in _read("tools", "spike3_emu", "s3store.py")
    monkeypatch.setenv("PAD_COPY_LOCK", "/x/my.lock")
    assert s3store.copy_lock_path() == "/x/my.lock"
    monkeypatch.delenv("PAD_COPY_LOCK")
    assert s3store.copy_lock_path() in ("/mnt/wsl/pad-cardstage-copy.lock", "/tmp/pad-cardstage-copy.lock")


@pytest.mark.parametrize("img, want", [
    ("/mnt/d/Pinball/images/Stern/spike3/wd.raw", True),
    ("/mnt/c/tmp/card.raw", True),
    ("/mnt/wsl/cards/library/card.raw", False),     # the shared store's own tmpfs-backed disk
    ("/root/cards/card.raw", False),                # a Linux disk: no 9p
])
def test_only_a_windows_drive_needs_the_lock(img, want):
    assert s3store.reads_through_9p(img) is want


# --- s3store build: copy lock first, then the store's build lock --------------------------------------------------
def _fake_build(monkeypatch, built_doc=None):
    calls = []
    monkeypatch.setattr(s3store.os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(s3store, "win_to_wsl", lambda p: p)
    monkeypatch.setattr(s3store, "card_partitions", lambda img: [(1, "game", 0, 8, True)])
    monkeypatch.setattr(s3store, "card_id", lambda img, plist=None: "wd-0_95_0")
    monkeypatch.setattr(s3store, "built", lambda store, cid: built_doc)
    monkeypatch.setattr(s3store, "_copy_lock", lambda img, what: calls.append(("copy", img)) or 42)
    monkeypatch.setattr(s3store, "_copy_unlock", lambda fd: calls.append(("uncopy", fd)))
    monkeypatch.setattr(s3store, "_lock", lambda store: calls.append(("build",)) or os.open(os.devnull, os.O_RDONLY))

    def stop(img, given=None):
        calls.append(("key",))
        raise SystemExit("stop here")
    monkeypatch.setattr(s3store, "resolve_key", stop)
    monkeypatch.setattr(s3store, "fit_store", lambda *a: None)
    monkeypatch.setattr(s3store, "box_make_room", lambda *a: None)
    return calls


def test_build_takes_the_copy_lock_before_the_build_lock(monkeypatch):
    calls = _fake_build(monkeypatch)
    a = types.SimpleNamespace(card="/mnt/d/wd.raw", store="/tmp/st", force=False, key=None, roles=None)
    with pytest.raises(SystemExit):
        s3store.cmd_build(a)
    names = [c[0] for c in calls]
    assert names[:3] == ["copy", "build", "key"]       # copy -> build: a copy evicting via `remove` holds copy first
    assert ("uncopy", 42) in calls                      # let go even when the build fails


def test_a_built_card_waits_for_no_copy(monkeypatch):
    calls = _fake_build(monkeypatch, built_doc={"tree_rev": s3store.TREE_REV})
    a = types.SimpleNamespace(card="/mnt/d/wd.raw", store="/tmp/st", force=False, key=None, roles=None)
    assert s3store.cmd_build(a) == 0
    assert "copy" not in [c[0] for c in calls]


def test_build_lets_the_copy_lock_go_once_the_partitions_are_read():
    src = _read("tools", "spike3_emu", "s3store.py")
    body = src[src.index("def cmd_build(a):"):src.index("def fit_store(")]
    assert body.index("cfd = _copy_lock(") < body.index("lockfd = _lock(store)")
    assert body.index("meter.total = objs.meter.done") < body.index("cfd = _copy_unlock(cfd)") < body.index("manifest.json")
    assert "_copy_unlock(cfd)\n    # PAD-2088" in body.replace("\r\n", "\n")


# --- the shell side -----------------------------------------------------------------------------------------------
def test_every_reader_off_the_drive_takes_the_lock():
    cs = _read("tools", "spike2_emu", "cardstage.sh")
    pc = _read("tools", "spike2_emu", "precache.sh")
    cm = _read("tools", "spike2_emu", "cardmount.sh")
    pp = _read("tools", "pbio_emu", "prepare.sh")
    assert '. "$RIG/copylock.sh"' in cs and '. "$RIG/copylock.sh"' in pc
    assert pc.count('pad_copy_lock "$card"') == 2                     # the cache copy and the library take-in
    # a plain boot's copier: takes it unless inherited, says it waits, lets go before the dedupe pass
    body = cm[cm.index("setsid bash -c '\n            img=") + 16:cm.index("' _ \"$img\" \"$copy\"")]
    assert "'" not in body                                            # one single-quoted string
    assert '. "$self/copylock.sh"' in body and 'pad_copy_lock "$img"' in body
    assert 'PAD_COPY_LOCK_WAITFILE="$copy.lockwait" pad_copy_lock "$img"' in body     # marked only while it waits
    assert body.index("exec 9<&-") < body.index("storededupe.py")
    wait = cm[cm.index("cache_wait() {"):cm.index("cache_pick() {")]
    lw = wait[wait.index('if [ -e "$copy.lockwait" ]'):]
    assert lw.index("queued") < lw.index("still=0") < lw.index("continue") < lw.index("240 s without a byte")
    # the Pinball Brothers restore, around the read of the ISO
    restore = pp[pp.index('copylock_on "$iso"'):]
    assert restore.index('cat "$img/$best"') < restore.index("copylock_off")
    assert '"$HERE/../spike2_emu/copylock.sh"' in pp


def _sh(script, env=None, timeout=60):
    e = dict(os.environ, **(env or {}))
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=e, timeout=timeout)


@pytest.mark.skipif(not LINUX, reason="flock on Linux; Windows' bash may be WSL, whose env does not cross")
def test_two_holders_take_turns_and_an_inherited_lock_goes_straight_on(tmp_path):
    lock = str(tmp_path / "copy.lock")
    env = {"PAD_COPY_LOCK": lock, "PAD_LABEL": "PAD-9999"}
    cl = os.path.join(RIG, "copylock.sh")
    holder = subprocess.Popen(["bash", "-c", '. "%s"; pad_copy_lock /mnt/d/kk.raw; echo held; sleep 3' % cl],
                              stdout=subprocess.PIPE, text=True, env=dict(os.environ, **env))
    assert holder.stdout.readline().strip() == "held"
    r = _sh('. "%s"; s=$(date +%%s); pad_copy_lock /mnt/d/wd.raw; echo waited $(( $(date +%%s) - s ))' % cl, env)
    holder.wait()
    assert "waiting for the machine's copy lock: PAD-9999 copying kk.raw" in r.stderr
    assert int(r.stdout.split()[-1]) >= 2
    # a child of a holder (fd 9 inherited) neither waits nor deadlocks
    r = _sh('. "%s"; pad_copy_lock a; bash -c \'. "%s"; pad_copy_lock b; echo child-in\'; pad_copy_unlock' % (cl, cl),
            env, timeout=10)
    assert r.stdout.strip() == "child-in" and "waiting" not in r.stderr
    # the wait file exists only while it waits
    wf = str(tmp_path / "w")
    holder = subprocess.Popen(["bash", "-c", '. "%s"; pad_copy_lock x; echo held; sleep 2' % cl],
                              stdout=subprocess.PIPE, text=True, env=dict(os.environ, **env))
    assert holder.stdout.readline().strip() == "held"
    r = _sh('. "%s"; PAD_COPY_LOCK_WAITFILE=%s pad_copy_lock y & sleep 1; [ -e %s ] && echo during; wait; '
            '[ -e %s ] || echo after' % (cl, wf, wf, wf), env)
    holder.wait()
    assert r.stdout.split() == ["during", "after"]
    r = _sh('. "%s"; PAD_COPY_LOCK_WAITFILE=%s pad_copy_lock z; [ -e %s ] || echo never' % (cl, wf, wf), env)
    assert r.stdout.strip() == "never"                                  # a free lock: no wait file at all


@pytest.mark.skipif(not LINUX, reason="flock on Linux")
def test_s3store_waits_for_a_shell_copy_and_names_it(tmp_path):
    lock = str(tmp_path / "copy.lock")
    env = dict(os.environ, PAD_COPY_LOCK=lock, PAD_LABEL="PAD-2205")
    cl = os.path.join(RIG, "copylock.sh")
    holder = subprocess.Popen(["bash", "-c", '. "%s"; pad_copy_lock /mnt/d/kk.raw; echo held; sleep 2' % cl],
                              stdout=subprocess.PIPE, text=True, env=env)
    assert holder.stdout.readline().strip() == "held"
    code = textwrap.dedent("""
        import sys; sys.path.insert(0, %r)
        import s3store
        fd = s3store._copy_lock("/mnt/d/Pinball/images/wd.raw", "wd.raw")
        print("fd", fd is not None)
        print(open(s3store.copy_lock_path() + ".who/holder").read().strip())
        s3store._copy_unlock(fd)
    """ % os.path.join(ROOT, "tools", "spike3_emu"))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=30)
    holder.wait()
    assert "waiting for the machine's copy lock (one read off the drive at a time): PAD-2205 copying kk.raw" in r.stdout
    assert "got the copy lock after" in r.stdout and "fd True" in r.stdout
    assert "PAD-2205 copying wd.raw since" in r.stdout
    assert not os.path.exists(lock + ".who/holder")                     # its own note goes with it
