"""PAD-2409: a second run on the same Barrels of Fun update skips the unpack.

tools/bof_emu/bofstore.py keeps one unpacked copy per .fun, in the folder the
emulator runs its games from.  The emulator adds files of its own there, so
what matters most is that a build gets back exactly what the archive gave, and
never a copy that is another game's or has changed.
"""
import importlib.util
import os
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import space_keeper as sk
from pinball_decryptor.plugins.bof import pipeline as P
from pinball_decryptor.plugins.bof.executor import (CommandError,
                                                    CommandExecutor)

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(os.path.dirname(HERE), "tools", "bof_emu")
GB = 1024 ** 3

posix = pytest.mark.skipif(sys.platform == "win32",
                           reason="the store runs in Linux and on a Mac only")


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("BOF_ROOT", str(tmp_path / "root"))
    spec = importlib.util.spec_from_file_location(
        "bofstore", os.path.join(TOOLS, "bofstore.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def make_fun(tmp_path, name="Dune 1.2.fun", data=b"salted"):
    f = tmp_path / name
    f.write_bytes(data * 30000)
    return str(f)


def make_tree(top, game=b"godot"):
    """An unpacked update: a program, a script, a folder and a link."""
    os.makedirs(os.path.join(top, "lib", "empty"))
    for n, d, mode in (("Dune.x86_64", game * 9000, 0o744),
                       ("lib/a.so", b"so" * 500, 0o640),
                       ("version.txt", b"1.2", 0o600)):
        p = os.path.join(top, n)
        with open(p, "wb") as f:
            f.write(d)
        os.chmod(p, mode)
        os.utime(p, ns=(10 ** 18 + 7, 10 ** 18 + 7))
    os.symlink("lib/a.so", os.path.join(top, "a.so"))
    os.chmod(os.path.join(top, "lib"), 0o750)
    for d in ("lib/empty", "lib"):
        os.utime(os.path.join(top, d), ns=(10 ** 18, 10 ** 18))
    return str(top)


def everything(top):
    out = {}
    for d, dirs, files in os.walk(top):
        for n in dirs + files:
            p = os.path.join(d, n)
            st = os.lstat(p)
            body = (os.readlink(p) if os.path.islink(p) else
                    open(p, "rb").read() if os.path.isfile(p) else None)
            out[os.path.relpath(p, top)] = (
                st.st_mode, st.st_mtime_ns, st.st_uid, st.st_gid, body)
    return out


def emulate(base):
    """What a run of the emulator leaves in the folder it runs."""
    for n in ("override.cfg", "pfart.webp"):
        with open(os.path.join(base, n), "w") as f:
            f.write("rig")
    os.makedirs(os.path.join(base, "lib", "made"))
    os.chmod(os.path.join(base, "lib", "a.so"), 0o777)


# ------------------------------------------------------------------ the store
@posix
@pytest.mark.parametrize("move", [False, True])
def test_a_build_gets_exactly_what_the_archive_gave(store, tmp_path, move):
    fun, src = make_fun(tmp_path), make_tree(tmp_path / "src")
    want = everything(src)
    assert not store.take(fun, str(tmp_path / "x")) and store.state(fun) == "none"
    assert store.keep(fun, src, move=move)
    assert os.path.exists(src) != move
    base = store.base_for(fun)
    assert os.stat(os.path.join(base, "Dune.x86_64")).st_mode & 0o777 == 0o755
    emulate(base)
    assert store.state(fun) == "same"
    assert store.take(fun, str(tmp_path / "x"))
    assert everything(tmp_path / "x") == want
    assert not [n for n in os.listdir(store.cache_dir()) if "partial" in n]


@posix
def test_a_copied_or_renamed_update_is_the_same_game(store, tmp_path):
    fun = make_fun(tmp_path)
    store.keep(fun, make_tree(tmp_path / "src"))
    other = str(tmp_path / "renamed.fun")
    shutil.copy(fun, other)
    os.utime(other, (5, 5))
    assert store.folder(other) == store.base_for(fun)
    assert store.take(other, str(tmp_path / "x"))


@posix
def test_another_game_under_the_same_name_size_and_date_is_refused(store, tmp_path):
    fun = make_fun(tmp_path)
    store.keep(fun, make_tree(tmp_path / "src"))
    st = os.stat(fun)
    make_fun(tmp_path, data=b"SALTED")
    os.utime(fun, ns=(st.st_mtime_ns, st.st_mtime_ns))
    assert store.state(fun) == "other"
    assert not store.take(fun, str(tmp_path / "x"))
    assert not (tmp_path / "x").exists()
    new = make_tree(tmp_path / "new", b"other")
    assert store.keep(fun, new) and store.take(fun, str(tmp_path / "x"))
    assert everything(tmp_path / "x") == everything(new)


@posix
@pytest.mark.parametrize("hurt", ["edit", "size", "gone", "link", "no note",
                                  "bad note", "unfinished"])
def test_a_changed_copy_is_not_used(store, tmp_path, hurt):
    fun = make_fun(tmp_path)
    store.keep(fun, make_tree(tmp_path / "src"))
    base = store.base_for(fun)
    exe = os.path.join(base, "Dune.x86_64")
    if hurt == "edit":
        with open(exe, "r+b") as f:
            f.write(b"X")
    elif hurt == "size":
        os.truncate(exe, 5)
    elif hurt == "gone":
        os.unlink(os.path.join(base, "version.txt"))
    elif hurt == "link":
        os.unlink(os.path.join(base, "a.so"))
        os.symlink("elsewhere", os.path.join(base, "a.so"))
    elif hurt == "unfinished":
        os.unlink(os.path.join(base, ".complete"))
    else:
        os.unlink(os.path.join(base, ".pad_id"))
        if hurt == "bad note":
            open(os.path.join(base, ".pad_id"), "w").write('{"fun": 1}')
    assert store.state(fun) != "same"
    assert not store.take(fun, str(tmp_path / "x"))
    # and the next unpack takes its place
    assert store.keep(fun, make_tree(tmp_path / "again"))
    assert store.state(fun) == "same"


@posix
def test_a_file_that_changes_under_the_copy_leaves_nothing(store, tmp_path):
    fun = make_fun(tmp_path)
    store.keep(fun, make_tree(tmp_path / "src"))
    base = store.base_for(fun)

    def spoil(_pct):
        with open(os.path.join(base, "Dune.x86_64"), "ab") as f:
            f.write(b"X")
    with pytest.raises(OSError):
        store.take(fun, str(tmp_path / "x"), progress=spoil)
    assert not (tmp_path / "x").exists()


@posix
def test_no_room(store, tmp_path):
    fun, src = make_fun(tmp_path), make_tree(tmp_path / "src")
    with pytest.raises(store.NoRoom):
        store.keep(fun, src, room=10, spare=100)
    assert os.path.exists(src) and store.state(fun) == "none"
    want = everything(src)
    store.keep(fun, src)
    emulate(store.base_for(fun))
    # no room for a second copy: the kept one becomes the run's
    assert store.take(fun, str(tmp_path / "x"), room=10, spare=100)
    assert everything(tmp_path / "x") == want
    assert store.state(fun) == "none"


@posix
def test_the_folder_a_rig_runs_is_never_taken_away(store, tmp_path):
    fun = make_fun(tmp_path)
    store.keep(fun, make_tree(tmp_path / "src"))
    base = store.base_for(fun)
    rig = tmp_path / "root" / "rig3"
    rig.mkdir()
    (rig / "binary").write_text(base + "/Dune.x86_64\n")
    os.utime(rig / "binary", (5, 5))
    (rig / "game.pid").write_text(str(os.getpid()))
    assert store.take(fun, str(tmp_path / "x"), room=10, spare=100)
    assert store.state(fun) == "same"
    os.unlink(os.path.join(base, ".pad_id"))
    assert not store.keep(fun, make_tree(tmp_path / "again"))
    assert os.path.exists(base)
    assert store.trim(0, now=2e9 * 2) == []
    assert not store.make_room(1 << 60) and os.path.exists(base)
    (rig / "game.pid").write_text("999999999")      # the game has ended
    assert store.trim(0, now=2e9 * 2) == [base]


@posix
def test_only_dead_runs_half_made_copies_go(store, tmp_path):
    c = tmp_path / "root" / "cache"
    mine, dead, old = (c / ("a-1-1%s.partial" % s) for s in
                       (".%d" % os.getpid(), ".999999999", ""))
    for d in (mine, dead, old):
        d.mkdir(parents=True)
    store.drop_dead_parts()
    assert mine.exists() and not dead.exists() and not old.exists()


@posix
def test_the_cap_drops_the_least_recently_used(store, tmp_path):
    made = []
    for i in range(3):
        fun = make_fun(tmp_path, "g%d.fun" % i, b"%d" % i)
        store.keep(fun, make_tree(tmp_path / ("s%d" % i)))
        made.append(store.base_for(fun))
        os.utime(os.path.join(made[-1], ".complete"), (1000 + i, 1000 + i))
    one = max(g[1] for g in store._by_age())
    assert store.trim(3 * one) == []
    assert store.trim(2 * one) == made[:1]
    assert store.make_room(1, builds=2) and not os.path.exists(made[1])
    assert os.path.exists(made[2])


@posix
def test_into_the_output_folder_as_cp_would(store, tmp_path):
    fun = make_fun(tmp_path)
    store.keep(fun, make_tree(tmp_path / "src"))
    out = tmp_path / "out"
    (out / "lib").mkdir(parents=True)
    (out / "mine.txt").write_text("mine")
    (out / "version.txt").write_text("an older, longer one")
    for _ in range(2):
        assert store.take(fun, str(out), plain=True)
    assert (out / "mine.txt").read_text() == "mine"
    assert (out / "version.txt").read_text() == "1.2"
    assert os.readlink(out / "a.so") == "lib/a.so"
    assert os.stat(out / "version.txt").st_mtime_ns != 10 ** 18 + 7
    assert not (out / ".pad_id").exists() and not (out / ".complete").exists()


# -------------------------------------------------------- the emulator's half
FAKE_GPG = """#!/bin/bash
for a; do f=$a; done
[ -e "$FAKE_TGZ" ] && cat "$FAKE_TGZ"
exit ${FAKE_RC:-0}
"""


@pytest.fixture
def prepare(store, tmp_path):
    if sys.platform != "linux":
        pytest.skip("the rig runs in Linux")
    if not shutil.which("python3"):
        pytest.skip("no python3")
    b = tmp_path / "bin"
    b.mkdir()
    (b / "gpg").write_text(FAKE_GPG)
    os.chmod(b / "gpg", 0o755)
    src = make_tree(tmp_path / "game")
    tgz = str(tmp_path / "g.tgz")
    subprocess.run("cd '%s' && tar -czf '%s' *" % (src, tgz), shell=True, check=True)

    def run(fun, **env):
        return subprocess.run(
            ["bash", os.path.join(TOOLS, "prepare.sh"), fun], text=True,
            capture_output=True, env=dict(
                os.environ, BOF_ROOT=str(tmp_path / "root"), BOF_PASS="x",
                PATH="%s:%s" % (b, os.environ["PATH"]), FAKE_TGZ=tgz, **env))
    run.tgz, run.src = tgz, src
    return run


def test_the_emulators_unpack_serves_a_write(store, prepare, tmp_path):
    fun = make_fun(tmp_path)
    r = prepare(fun)
    assert r.returncode == 0, r.stderr
    base = store.base_for(fun)
    assert r.stdout.strip().endswith("binary=%s/Dune.x86_64" % base)
    emulate(base)
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    subprocess.run(["tar", "-xzf", prepare.tgz, "-C", str(fresh)], check=True)
    assert store.take(fun, str(tmp_path / "x"))
    assert everything(tmp_path / "x") == everything(fresh)


def test_the_emulator_runs_what_a_write_kept(store, prepare, tmp_path):
    fun = make_fun(tmp_path)
    store.keep(fun, make_tree(tmp_path / "src"))
    os.unlink(prepare.tgz)                  # nothing to unpack it from
    r = prepare(fun)
    assert r.returncode == 0 and "progress" not in r.stdout


def test_a_damaged_update_is_not_kept(store, prepare, tmp_path):
    fun = make_fun(tmp_path)
    r = prepare(fun, FAKE_RC="2")           # gpg says so only at the end
    assert r.returncode == 4
    assert store.state(fun) == "none" and not os.listdir(store.cache_dir())


def test_the_emulator_keeps_more_than_two_games(store, prepare, tmp_path):
    funs = [make_fun(tmp_path, "g%d.fun" % i, b"%d" % i) for i in range(4)]
    for f in funs[:3]:
        assert prepare(f).returncode == 0
    assert [store.state(f) for f in funs[:3]] == ["same"] * 3
    assert prepare(funs[3], BOF_CACHE_KEEP="2").returncode == 0
    assert [store.state(f) for f in funs].count("same") == 2


# ----------------------------------------------------------- the app's own run
class Exec(CommandExecutor):
    def __init__(self, take=0, keep=0):
        super().__init__()
        self.ran, self.rc = [], {" take ": take, " keep ": keep}

    def to_exec_path(self, p):
        return "/x/" + os.path.basename(p)

    def run(self, cmd, timeout=0):
        self.ran.append(cmd)
        return ""

    def stream(self, cmd, timeout=0):
        self.ran.append(cmd)
        for word, rc in self.rc.items():
            if word in cmd and rc:
                raise CommandError(cmd, rc, "")
        yield "Completed: 100%"

    def did(self, word):
        return [i for i, c in enumerate(self.ran) if word in c]


def _pipe(monkeypatch, tmp_path, ex, cls):
    monkeypatch.setattr(sk, "wsl_room", lambda: 90 * GB)
    monkeypatch.setattr(sk, "trim_games_soon", lambda: True)
    fun = make_fun(tmp_path)
    said = []
    p = cls.__new__(cls)
    P._BasePipeline.__init__(p, lambda t, *_a: said.append(t),
                             lambda *a: None, lambda *a: None, lambda *a: None)
    p.executor, p.said, p._resolve_gpg = ex, said, lambda: "gpg"
    p.fun_path = p.original_fun = fun
    p.output_dir = str(tmp_path / "out")
    return p


def test_an_extract_uses_the_kept_game_and_needs_no_gpg(monkeypatch, tmp_path):
    ex = Exec()
    p = _pipe(monkeypatch, tmp_path, ex, P.DecryptPipeline)
    p._resolve_gpg = lambda: None
    p._gpg_decrypt_untar("dune", {"passphrase": "x"})
    assert len(ex.ran) == 1 and "--dir /x/out" in ex.ran[0] and "--plain" in ex.ran[0]
    assert any("kept from an earlier run" in t for t in p.said)


def test_a_first_extract_keeps_its_staging_tree(monkeypatch, tmp_path):
    ex = Exec(take=1)
    p = _pipe(monkeypatch, tmp_path, ex, P.DecryptPipeline)
    p._gpg_decrypt_untar("dune", {"passphrase": "x"})
    order = [ex.did(w)[0] for w in (" take ", "--decrypt", "tar -xzf", "cp -r", " keep ")]
    assert order == sorted(order)
    assert "--move" in ex.ran[ex.did(" keep ")[0]]
    assert "--spare %d" % sk.FLOOR_BYTES in ex.ran[ex.did(" keep ")[0]]


def test_a_first_write_keeps_a_copy_and_not_its_own_tree(monkeypatch, tmp_path):
    ex = Exec()
    p = _pipe(monkeypatch, tmp_path, ex, P.ModifyPipeline)
    p._unpack_original("gpg", "x", "/var/tmp/t.tgz", "/var/tmp/t")
    keep = ex.ran[ex.did(" keep ")[0]]
    assert ex.did("tar -xzf")[0] < ex.did(" keep ")[0] and "--move" not in keep


@pytest.mark.parametrize("rc,said", [(3, True), (1, False), (127, False)])
def test_a_game_that_cannot_be_kept_never_fails_a_run(monkeypatch, tmp_path, rc, said):
    p = _pipe(monkeypatch, tmp_path, Exec(keep=rc), P.ModifyPipeline)
    p._unpack_original("gpg", "x", "/var/tmp/t.tgz", "/var/tmp/t")
    assert any("Not enough free space" in t for t in p.said) == said
    assert not any(t.startswith("Kept the") for t in p.said)


def test_a_cancel_while_copying_stops_the_run(monkeypatch, tmp_path):
    p = _pipe(monkeypatch, tmp_path, Exec(), P.ModifyPipeline)
    p.cancel()
    with pytest.raises(P.PipelineError):
        p._take_kept_game(p.original_fun, "/var/tmp/t")


def test_the_cap_and_the_age_rules_count_these_games():
    assert "/var/tmp/pad_*/cache/*/" in sk._SCAN and "$c/.complete" in sk._SCAN
