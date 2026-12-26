"""PAD-2524: updating a finished multi-boot.  Whatever is done to it, it ends up what a new build of the same list is."""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools", d) for d in ("spike2_emu", "ap_emu", "dp_emu", "pbio_emu", "spooky_emu",
                                                           "bof_emu")] + [
    os.path.join(ROOT, "tests")]
import mkapmulti                                                    # noqa: E402
import mkbofmulti                                                   # noqa: E402
import mkdpmulti                                                    # noqa: E402
import mkpbmulti                                                    # noqa: E402
import mkspkmulti                                                   # noqa: E402
import mkspkproc                                                    # noqa: E402
import packupdate as pu                                             # noqa: E402
import test_mkapmulti as ap                                         # noqa: E402
import test_mkbofmulti as bof                                       # noqa: E402
import test_mkdpmulti as dp                                         # noqa: E402
import test_mkpbmulti as pb                                         # noqa: E402
import test_mkspkmulti as spk                                       # noqa: E402

STAMPED = ("build.json", "builds.txt", "PAD_MULTIBOOT_LIVE")


class Pb:
    """Three Pinball Brothers updates: a whole one and two that change a few files of it"""
    m, name = mkpbmulti, "pbap_multi.upd"

    def __init__(self, d, monkeypatch):
        monkeypatch.setattr(mkpbmulti, "FULL_MIN", 1000)
        self.d = d
        self.first = self.make("pbap141.upd", "1.4.1", full=True)
        self.two, self.three = self.make("pbap145.upd", "1.4.5"), self.make("pbap150.upd", "1.5.0")

    def make(self, name, v, full=False, art=b""):
        more = pb.FILMS if full else {"usr/bin/sysinfo.sh": b"x"}
        return pb.upd(self.d, name, {**pb.progs(v), **more, "game/abba/media/a.png": v.encode() + art})

    def again(self, path):
        """The same version, changed"""
        name = os.path.basename(path)
        return self.make(name, "9.9", full=path == self.first, art=b"changed")

    files = staticmethod(pb.unpacked)


class Ap:
    """Three packages of Legends of Valhalla"""
    m, name = mkapmulti, "lov-gamecode_multi.pkg"

    def __init__(self, d, _monkeypatch):
        self.d = d
        self.first, self.two, self.three = (self.make("lov-gamecode_%s.pkg" % v, v.encode())
                                            for v in ("25.08.27", "26.08.22", "26.09.01"))

    def make(self, name, v, **more):
        return ap.pkg(self.d, name, ap.lov(v, **more), umlaut=True)

    def again(self, path):
        return self.make(os.path.basename(path), b"9", new__file=b"changed")

    @staticmethod
    def files(path):
        z = ap.unzip(path)
        try:
            assert z.testzip() is None
            return {i.filename: (z.read(i), i.external_attr >> 16) for i in z.infolist()}
        finally:
            z.fp.close()


class Dp:
    """A stock Big Lebowski, a mod laid over it and a whole older version.  Each is in the file on its own"""
    m, name, alone = mkdpmulti, "TBL-v9.1234.zip", True

    def __init__(self, d, _monkeypatch):
        self.d = d
        self.first, self.two, self.three = (self.make("TBL-v%s.zip" % v, v, v.encode()) for v in (
            "1.15", "1.10", "1.13"))

    def make(self, name, v, art):
        return dp._zip(os.path.join(self.d, name), v, {"start": b"#!" + art, "assets/a.png": art * 900, "lib.so.1": b"L"},
                       delta=None if v == "1.10" else "1.10,1.11")

    def again(self, path):
        name = os.path.basename(path)
        return self.make(name, name[5:-4], b"changed")

    @staticmethod
    def files(path):
        with dp.zipfile.ZipFile(path) as z:
            assert z.testzip() is None
            return {i.filename: (z.read(i), i.external_attr >> 16) for i in z.infolist()}


class Spk:
    """Three Scooby-Doo updates, each a tar.gz.  A build's files keep their folder, whatever its place in the menu"""
    m, name, mode, top = mkspkmulti, "v2025.12.01.09.scooby", "w:gz", ""
    names = [n for n, v in mkspkmulti.SELECTOR_FILES.items()]
    more = "v2025.12.01.%d.scooby"

    def __init__(self, d, monkeypatch):
        monkeypatch.setattr(mkspkmulti, "INDEX_CACHE", os.path.join(d, "lists"))
        self.d = d
        self.first, self.two, self.three = (self.make(n, n.encode()) for n in (
            self.name, self.more % 10, self.more % 11))

    def make(self, name, v):
        t = spk._tar(os.path.join(self.d, name + ".tar"), {
            self.top + "main.x86_64": b"\x7fELF", self.top + "main_Data/same": b"S" * 5000,
            self.top + "main_Data/v": v * 300, self.top + "own/" + name: v}, self.mode)
        self.pack(t, os.path.join(self.d, name))
        return os.path.join(self.d, name)

    pack = staticmethod(os.replace)

    def again(self, path):
        return self.make(os.path.basename(path), b"changed")

    def files(self, path):
        work = os.path.join(self.d, "look")
        u, got, _start, _n = mkspkmulti._menu_of(path, work)
        folder = {"d%d" % n: "k%d" % k for k, n in mkspkmulti._folders(got).items()}
        out = {}
        for r, ti, _bp in u.members(work):
            if ti.isfile():
                name = "/".join(folder.get(p.split(".")[0], p) if p.split(".")[0] in folder else p
                                for p in (ti.name or _bp).split("/"))
                out[name] = (r.extractfile(ti).read(), ti.mode)
        shutil.rmtree(work, ignore_errors=True)
        return out


class SpkPlain(Spk):
    """Looney Tunes: a tar that is not packed"""
    name, more, mode = "2025.10.08.looney", "2025.10.%d.looney", "w"


class SpkLocked(Spk):
    """Halloween: the tar.gz locked with a passphrase"""
    name, more, top = "code_H78.pkg", "code_H78-%d.pkg", "uptest/"

    @staticmethod
    def pack(tar, path):
        games = mkspkmulti._spooky()[2]
        mkspkmulti._spooky()[1].encrypt_gpg_symmetric(tar, path, games.GPG_PASSPHRASES["h78_pkg"])


class SpkSigned(Spk):
    """Beetlejuice: the tar.gz signed"""
    name, more = "v2026.09.15.11.beetlejuice", "v2026.09.15.%d.beetlejuice"

    @staticmethod
    def pack(tar, path):
        mkspkmulti._spooky()[1].sign_beetlejuice(tar, path)

    def __init__(self, d, monkeypatch):
        self.more = self.more.replace("%d", "2%d")
        Spk.__init__(self, d, monkeypatch)


class SpkProc(Spk):
    """Rick and Morty: a locked zip"""
    name, more = "rm-gamecode-1.pkg", "rm-gamecode-%d.pkg"
    names = [n for n, _mode in mkspkproc.SELECTOR_FILES]

    def make(self, name, v):
        path = os.path.join(self.d, name)
        with dp.zipfile.ZipFile(path + ".zip", "w", dp.zipfile.ZIP_DEFLATED) as z:
            for rel, data in {"RMGame.pyc": b"game", "run-on-update.sh": b"#!/bin/sh\n", "assets/same.png": b"S" * 5000,
                              "assets/v.dat": v * 300, "own/" + name: v}.items():
                z.writestr(rel, data)
        mkspkproc.aes_encrypt(path + ".zip", path, "rm_pkg")
        return path


class Bof:
    """Three Labyrinth updates.  A game's differences may have another name in the file, so they go by its number"""
    m, name, flag, stamped, needs_first = mkbofmulti, "lab.fun", "--fun", False, False
    names = [n for n, (_mode, required) in mkbofmulti.SELECTOR_FILES.items() if required] + ["font.ttf"]

    def __init__(self, d, monkeypatch):
        monkeypatch.setattr(mkbofmulti, "CACHE_DIR_DEFAULT", os.path.join(d, "unpacked"))
        self.d = d
        self.first, self.two, self.three = (self.make(n, n.encode()) for n in ("lab.fun", "lab2.fun", "lab3.fun"))

    def make(self, name, v):
        path = os.path.join(self.d, name)
        bof._fun(path, "GDCraze_linux_20260130.x86_64", b"S" * (2 << 20) + v * 300 + b"E" * (1 << 20))
        return path

    def again(self, path):
        return self.make(os.path.basename(path), b"changed")

    def files(self, path):
        packed = os.path.join(self.d, "look.tgz")
        mkbofmulti.open_packed(path, "funkey", packed)
        with bof.tarfile.open(packed) as tf:
            out = {m.name: (tf.extractfile(m).read(), m.mode) for m in tf if m.isfile()}
        text, mode = out["padselect/programs"]
        for line in text.decode().splitlines()[1:]:
            n, *_rest, delta = line.split()
            out["delta " + n] = out.pop(delta)
            text = text.replace(delta.encode(), b"delta " + n.encode())
        out["padselect/programs"] = (text, mode)
        return out


@pytest.fixture(params=[Pb, Ap, Dp, Spk, SpkPlain, SpkLocked, SpkSigned, SpkProc, pytest.param(
    Bof, marks=pytest.mark.skipif(not (bof.HAVE_TOOLS and shutil.which("cc")), reason="needs gpg, tar and cc (Linux)"))],
                ids=["pb", "ap", "dp", "spk", "spkplain", "spklocked", "spksigned", "spkproc", "bof"])
def mk(request, tmp_path, monkeypatch):
    d = tmp_path / "in"
    d.mkdir()
    k = request.param(str(d), monkeypatch)
    k.sel = str(tmp_path / "sel")
    os.mkdir(k.sel)
    k.alone, k.flag = getattr(k, "alone", False), getattr(k, "flag", "--zip")
    cls = next((c for c in vars(k.m).values() if isinstance(c, type) and getattr(c, "tool", "") == k.m.__name__), None)
    for n in cls.selector_files if cls else getattr(k, "names", k.m.SELECTOR_FILES):
        with open(os.path.join(k.sel, n), "wb") as f:
            f.write(b"#! multi-boot launcher " + n.encode())
    if k.name == "lab.fun":                 # verify runs the menu's own rebuilder, so it is the real one
        subprocess.run(["cc", "-O1", "-o", os.path.join(k.sel, "paddelta"),
                        os.path.join(ROOT, "tools", "spike2_emu", "codeselect", "paddelta.c")], check=True)
    k.out = str(tmp_path / k.name)
    return k


def run(k, command, games, *more, out=None, sel=True):
    args = [command, "--primary", games[0]]
    for g in games[1:]:
        args += ["--extra", g]
    args += ["--out" if command == "build" else getattr(k, "flag", "--zip"), out or k.out]
    return k.m.main(args + (["--selector-dir", k.sel] if sel else []) + list(more))


def same_as_new(k, games, *more):
    """The updated file holds what a new build of *games* does, but for when it was written"""
    fresh = os.path.join(os.path.dirname(k.out), "fresh", k.name)
    shutil.rmtree(os.path.dirname(fresh), ignore_errors=True)
    os.mkdir(os.path.dirname(fresh))
    assert run(k, "build", games, *more, out=fresh) == 0
    a, b = k.files(k.out), k.files(fresh)
    assert sorted(a) == sorted(b)
    assert [n for n in a if a[n] != b[n] and not n.endswith(STAMPED)] == []
    return a


def stamps(files):
    text = next(v[0] for n, v in files.items() if n.endswith("builds.txt")).decode()
    return dict(line.split(None, 1) for line in text.splitlines() if line and line[0] != "#")


def rows(text):
    """The dry run's {image: (how, files, bytes, what is done)}"""
    how = dict(re.findall(r"^update-source (\d+) \S+ (\w+)", text, re.M))
    return {int(n): (how[n], int(f), int(b), act) for n, f, b, act in
            re.findall(r"^update-files (\d+) \S+ (\d+) (\d+) (\w+)", text, re.M)}


def test_one_changed_game_goes_in_and_the_rest_is_taken_over(mk, capsys):
    games = [mk.first, mk.two, mk.three]
    assert run(mk, "build", games) == 0
    stamped = getattr(mk, "stamped", not mk.alone)
    was = stamps(mk.files(mk.out)) if stamped else None
    rep = mk.m.main(["inspect", mk.flag, mk.out, "--json"])
    text = capsys.readouterr().out
    trees = json.loads(text[text.index("{"):])["trees"]
    assert rep == 0 and trees["recorded"] and [i["source_changed"] for i in trees["images"]] == [False] * 3
    mk.again(mk.three)
    os.rename(mk.two, mk.two + ".away")                 # an unchanged game's own file need not be there
    before = open(mk.out, "rb").read()
    assert run(mk, "update", games, "--dry-run") == 0
    text = capsys.readouterr().out
    plan = rows(text)
    assert [plan[i][0] for i in range(3)] == ["unchanged", "missing", "changed"] and plan[2][3] == "replace"
    assert plan[2][2] > 0 == plan[0][2] == plan[1][2] and "update-fits YES" in text
    assert open(mk.out, "rb").read() == before
    assert run(mk, "update", games, "--expect-bytes", str(plan[2][2] + 1)) == 2
    assert open(mk.out, "rb").read() == before
    assert run(mk, "update", games, "--expect-bytes", str(plan[2][2])) == 0
    assert mk.m.main(["verify", mk.flag, mk.out]) == 0
    os.rename(mk.two + ".away", mk.two)
    now = same_as_new(mk, games)
    if not stamped:
        return
    now = stamps(now)
    a, b = [sorted(d.items()) for d in (was, now)]
    assert a[0] == b[0] and a[1][0] == b[1][0]          # only the changed game is made again on the machine
    assert not [n for n in os.listdir(os.path.dirname(mk.out)) if n.endswith(".part") or n.startswith("menuinject")]


def test_a_game_added_taken_out_and_moved(mk):
    assert run(mk, "build", [mk.first, mk.two]) == 0
    assert run(mk, "update", [mk.first, mk.three, mk.two]) == 0
    same_as_new(mk, [mk.first, mk.three, mk.two])
    assert run(mk, "update", [mk.first, mk.three]) == 0
    same_as_new(mk, [mk.first, mk.three])
    assert mk.m.main(["verify", mk.flag, mk.out]) == 0


def test_another_first_game(mk, capsys):
    games = [mk.first, mk.two]
    assert run(mk, "build", games) == 0
    mk.again(mk.first)
    os.rename(mk.two, mk.two + ".away")
    assert run(mk, "update", games) == (0 if mk.alone else 2)
    assert mk.alone or "every other game is worked out again" in capsys.readouterr().out
    os.rename(mk.two + ".away", mk.two)
    assert run(mk, "update", games) == 0
    same_as_new(mk, games)


def test_a_changed_game_needs_the_first_ones_file(mk, capsys):
    games = [mk.first, mk.two]
    assert run(mk, "build", games) == 0
    mk.again(mk.two)
    os.unlink(mk.first)
    if getattr(mk, "needs_first", not mk.alone):
        assert run(mk, "update", games) == 2
        assert "put that file back first" in capsys.readouterr().out
        return
    was = mk.files(mk.out)
    assert run(mk, "update", games) == 0
    assert mk.m.main(["verify", mk.flag, mk.out]) == 0 and mk.files(mk.out) != was


def test_only_the_words_of_the_menu(mk):
    games = [mk.first, mk.two]
    assert run(mk, "build", games, "--titles", "OLD;NEW") == 0
    was = mk.files(mk.out)
    os.rename(mk.first, mk.first + ".away")
    os.rename(mk.two, mk.two + ".away")
    assert run(mk, "update", games, "--titles", "OLD;NEWER", sel=False) == 0
    now = mk.files(mk.out)
    changed = {n.rsplit("/", 1)[-1] for n in now if now[n] != was.get(n)}
    assert sorted(was) == sorted(now) and changed <= {"images.conf", "build.json"}
    assert any(b"NEWER" in v[0] for n, v in now.items() if n.endswith("images.conf"))


def test_an_older_multi_boot_is_written_again(mk, capsys):
    """One made before the record was kept: every game counts as changed"""
    games = [mk.first, mk.two]
    assert run(mk, "build", games) == 0
    rows_were = pu.old_rows
    try:
        pu.old_rows = lambda build: [{k: v for k, v in r.items() if k not in ("id", "source_id", "piece")}
                                     for r in rows_were(build)]
        capsys.readouterr()
        assert run(mk, "update", games, "--dry-run") == 0
        text = capsys.readouterr().out
        assert {v[0] for v in rows(text).values()} == {"changed"} and "every game is written again" in text
        assert run(mk, "update", games) == 0
    finally:
        pu.old_rows = rows_were
    same_as_new(mk, games)


def test_an_update_that_fails_leaves_the_old_file(mk, monkeypatch, capsys):
    games = [mk.first, mk.two]
    assert run(mk, "build", games) == 0
    before = open(mk.out, "rb").read()
    mk.again(mk.two)
    monkeypatch.setattr(pu.shutil, "disk_usage", lambda p: type("U", (), {"free": 10})())
    assert run(mk, "update", games) == 2
    assert "GB free and the update needs" in capsys.readouterr().out
    assert open(mk.out, "rb").read() == before and not os.path.exists(mk.out + ".part")


@pytest.fixture
def lebowski(tmp_path, monkeypatch):
    os.mkdir(tmp_path / "in")
    k = Dp(str(tmp_path / "in"), monkeypatch)
    k.sel, k.out = str(tmp_path / "sel"), str(tmp_path / k.name)
    os.mkdir(k.sel)
    for n in mkdpmulti.SELECTOR_FILES:
        with open(os.path.join(k.sel, n), "wb") as f:
            f.write(b"#! multi-boot launcher")
    return k


def test_a_big_lebowski_update_gets_a_version_the_machine_has_not_got(lebowski, tmp_path, capsys):
    """Its USB update offers only versions it has not got, and reads the version off the file's name"""
    k, games = lebowski, [lebowski.first, lebowski.two, lebowski.three]
    vm = tmp_path / "vm"
    vm.mkdir()
    (vm / "game.vmcfg").write_text("x")
    assert run(k, "build", games, "--video-mode", str(vm)) == 0
    k.again(k.two)
    new = str(tmp_path / "TBL-v9.5678.zip")
    assert run(k, "update", games, "--out", str(tmp_path / "mine.zip")) == 2
    assert run(k, "update", games, "--out", new) == 0
    assert os.path.isfile(new) and not os.path.exists(k.out)
    assert mkdpmulti.main(["verify", "--zip", new]) == 0
    files = k.files(new)
    assert {n.split("/")[0] for n in files} == {"9.5678"}
    assert "9.56781 - b1" in files["9.5678/pad/builds.txt"][0].decode()
    assert files["9.5678/pad/vm/game.vmcfg"][0] == b"x" and "9.5678/pad/padvm_py.so" in files     # its video mode stays
    k.out = new
    k.name = "TBL-v9.5678.zip"
    same_as_new(k, games, "--video-mode", str(vm))


def test_a_damaged_big_lebowski_update_is_refused(lebowski, capsys):
    data = bytearray(open(lebowski.two, "rb").read())
    data[42] ^= 1
    open(lebowski.two, "wb").write(data)
    assert run(lebowski, "build", [lebowski.first, lebowski.two]) == 2
    assert "damaged at 1.10/start" in capsys.readouterr().out and not os.path.exists(lebowski.out)
