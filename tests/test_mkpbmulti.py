"""PAD-2374: several versions of one Pinball Brothers game in one update (tools/pbio_emu/mkpbmulti.py)."""
import gzip
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _d in ("pbio_emu", "spike2_emu"):
    sys.path.insert(0, os.path.join(ROOT, "tools", _d))
import mkpbmulti as m                                               # noqa: E402
import pbiotitles                                                   # noqa: E402

FILMS = {"game/abba/media/f%02d.mp4" % i: b"film%d" % i * 90 for i in range(25)}


def upd(folder, name, files, dot="./"):
    out = os.path.join(str(folder), name)
    with tarfile.open(out, "w:gz") as tf:
        for rel, data in files.items():
            ti = tarfile.TarInfo(dot + rel)
            ti.size, ti.mode = len(data), 0o755 if rel.endswith("prog") else 0o644
            tf.addfile(ti, io.BytesIO(data))
    return out


def progs(v, title="abba"):
    return {"game/%s/%s" % (title, p): (p + v).encode() * 40 for p in ("pinprog", "vidprog")}


@pytest.fixture
def abba(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "FULL_MIN", 1000)
    whole = upd(tmp_path, "pbap141.upd", {**progs("1.4.1"), **FILMS, "game/abba/media/a.png": b"one",
                                          "etc/init.d/S99finish": b"#!/bin/sh\n"})
    part = upd(tmp_path, "pbap145.upd", {**progs("1.4.5"), "game/abba/media/a.png": b"two!",
                                         "usr/bin/sysinfo.sh": b"x"})
    return whole, part


@pytest.fixture
def sel(tmp_path):
    d = tmp_path / "sel"
    d.mkdir()
    for n in m.PbMulti.selector_files:
        (d / n).write_bytes(b"prog " + n.encode())
    return str(d)


def build(ups, sel, tmp_path, *more):
    out = str(tmp_path / "pbap_multi.upd")
    args = ["build", "--primary", ups[0], "--selector-dir", sel, "--out", out, *more]
    for e in ups[1:]:
        args += ["--extra", e]
    return m.main(args), out


def unpacked(path):
    """What zcat | tar leaves: every gzip member, up to the tar's end mark"""
    out = {}
    with gzip.open(path) as g, tarfile.open(fileobj=g, mode="r|") as tf:
        for t in tf:
            if t.isreg():
                out[t.name[2:] if t.name.startswith("./") else t.name] = (tf.extractfile(t).read(), t.mode)
    return out


def test_the_makers_update_is_carried_byte_for_byte_after_the_menu(abba, sel, tmp_path):
    rc, out = build(abba, sel, tmp_path)
    assert rc == 0
    with open(out, "rb") as f, open(abba[0], "rb") as g:
        assert f.read().endswith(g.read())
    got = unpacked(out)
    assert got["game/abba/pinprog"][0] == progs("1.4.1")["game/abba/pinprog"]
    assert got["game/padboot/files/1.4.5/pinprog"] == (progs("1.4.5")["game/abba/pinprog"], 0o755)
    assert got["game/padboot/files/1.4.5/media/a.png"][0] == b"two!"
    assert sum(n.startswith("game/padboot/files/") for n in got) == 3       # no film twice
    assert got["game/padboot/pinprog"][1] == got["game/padboot/vidprog"][1] == 0o755
    assert got["game/padboot/removed/1.4.5.txt"][0] == b""                  # a part-only update takes nothing away
    assert b"title=abba\nL=16\nR=18\nS=5\n" in got["game/padboot/launch.conf"][0]
    conf = got["etc/pinball.conf"][0].decode()
    assert conf.splitlines()[1] == "gamedir=/game/abba"                     # what PAD's remote tools read


@pytest.mark.skipif(sys.platform in ("win32", "darwin"), reason="the machine's own zcat and tar (Linux)")
@pytest.mark.parametrize("zcat, tar", [("zcat", "tar"), ("busybox zcat", "busybox tar")])
def test_the_machines_own_command_unpacks_it(abba, sel, tmp_path, zcat, tar):
    if not shutil.which(zcat.split()[0]):
        pytest.skip("no " + zcat)
    _rc, out = build(abba, sel, tmp_path)
    root = tmp_path / "root"
    root.mkdir()
    flags = "xf -" if "busybox" in tar else "xf - -U"
    r = subprocess.run("%s %s | %s %s -C %s" % (zcat, out, tar, flags, root), shell=True, capture_output=True, text=True)
    assert r.returncode == 0 and not r.stderr, r.stderr
    for rel, (data, _mode) in unpacked(out).items():
        assert (root / rel).read_bytes() == data, rel
    assert os.access(str(root / "game/padboot/pinprog"), os.X_OK)


def test_the_start_settings_play_the_menu_only_while_it_is_there(tmp_path):
    if sys.platform == "win32":
        pytest.skip("a POSIX sh")
    text = m.conf_text("queen").replace("/game/", str(tmp_path) + "/")
    (tmp_path / "conf").write_text(text)
    ask = ["sh", "-c", ". %s; echo $gamedir" % (tmp_path / "conf")]
    assert subprocess.check_output(ask, text=True).strip() == "%s/queen" % tmp_path
    (tmp_path / "padboot").mkdir()
    (tmp_path / "padboot" / "pinprog").write_text("x")
    assert subprocess.check_output(ask, text=True).strip() == "%s/padboot" % tmp_path


def test_a_part_only_update_first_wants_the_whole_one_first(abba, sel, tmp_path, capsys):
    rc, out = build(abba[::-1], sel, tmp_path)
    assert rc and not os.path.exists(out)
    assert "put the whole one first" in capsys.readouterr().out


def test_part_only_updates_alone_go_over_the_game_on_the_machine(sel, tmp_path, capsys):
    a = upd(tmp_path, "pbap412.upd", progs("4.1.2", "alien"), dot="")
    b = upd(tmp_path, "pbap414.upd", {**progs("4.1.4", "alien"), "game/alien/media/new.png": b"n"})
    rc, out = build((a, b), sel, tmp_path)
    assert rc == 0 and "the one on the machine" in capsys.readouterr().out
    assert "game/padboot/files/4.1.4/media/new.png" in unpacked(out)
    rc, _out = build((b, a), sel, tmp_path, "--force")          # the other way round 4.1.2 would show 4.1.4's picture
    assert rc and "would mix" in capsys.readouterr().out


@pytest.mark.parametrize("name, files, words", [
    ("pbpp_predator_game_1_0_1.upd", {"opt/game/lib/x.so": b"x"}, "Predator"),
    ("pbq0210G.upd", progs("2.1", "queen"), "same title"),
    ("pbap146.upd", {**progs("1.4.6"), "etc/pinball.conf": b"gamedir=/game/abba\n"}, "video mode"),
    ("pbap147.upd", {"usr/bin/sysinfo.sh": b"x"}, "holds no game"),
])
def test_what_the_machine_cannot_carry_is_refused_with_the_reason(abba, sel, tmp_path, capsys, name, files, words):
    rc, out = build((abba[0], upd(tmp_path, name, files)), sel, tmp_path)
    assert rc and not os.path.exists(out)
    assert words in capsys.readouterr().out


def test_a_damaged_update_and_a_finished_multi_boot_are_refused(abba, sel, tmp_path, capsys):
    _rc, out = build(abba, sel, tmp_path)
    os.rename(out, str(tmp_path / "pbdone.upd"))
    assert build((str(tmp_path / "pbdone.upd"), abba[1]), sel, tmp_path)[0]
    assert "multi-boot already" in capsys.readouterr().out
    data = open(abba[1], "rb").read()
    (tmp_path / "pbap148.upd").write_bytes(data[:len(data) // 2])
    assert build((abba[0], str(tmp_path / "pbap148.upd")), sel, tmp_path)[0]
    assert "damaged" in capsys.readouterr().out


def test_an_update_the_machine_would_not_find_is_not_written(abba, sel, tmp_path, capsys):
    rc = m.main(["build", "--primary", abba[0], "--extra", abba[1], "--selector-dir", sel,
                 "--out", str(tmp_path / "my multi.upd")])
    assert rc and "with no spaces" in capsys.readouterr().out


def test_inspect_verify_and_a_new_menu(abba, sel, tmp_path, capsys):
    _rc, out = build(abba, sel, tmp_path, "--titles", "OLD;NEW", "--timeout", "9")
    before = unpacked(out)
    capsys.readouterr()
    assert m.main(["inspect", "--upd", out, "--json"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["hook"] and rep["timeout"] == 9 and rep["builds"] == {"1.4.5": 3}
    assert [(i["title"], i["game_version"]) for i in rep["images"]] == [("OLD", "1.4.1"), ("NEW", "1.4.5")]
    assert m.main(["inject", "--upd", out, "--titles", "OLD;NEWER", "--timeout", "20"]) == 0
    assert m.main(["verify", "--upd", out]) == 0
    after = unpacked(out)
    assert b"NEWER" in after["game/padboot/images.conf"][0] and b"timeout=20" in after["game/padboot/images.conf"][0]
    assert {n for n in before if before[n] != after[n]} <= {"game/padboot/images.conf", "game/padboot/build.json"}
    data = open(out, "rb").read()
    open(out, "wb").write(data[:-200])
    assert m.main(["verify", "--upd", out]) == 1


def test_a_plan_reads_an_update_once(abba, tmp_path, monkeypatch, capsys):
    args = ["plan", "--primary", abba[0], "--extra", abba[1], "--cache-dir", str(tmp_path / "cache")]
    assert m.main(args) == 0
    text = capsys.readouterr().out
    assert "3 files differ, 0 gone" in text and "machine-free" in text
    monkeypatch.setattr(m, "walk", lambda path: pytest.fail("read again"))
    assert m.main(args) == 0


@pytest.mark.parametrize("name, version", [("pbap412.upd", "4.1.2"), ("pbap141-modified.upd", "1.4.1"),
                                           ("pbq0210G.upd", "2.10G"), ("pbmine.upd", "")])
def test_versions_from_the_names(name, version):
    assert m.version_of(name) == version


def test_the_menus_switches_are_the_emulators_own():
    for k, t in m.TITLES.items():
        rig = pbiotitles.TITLES[k]
        assert rig["dir"] == k and rig["buttons"]["start"] == t.S and {t.L, t.R} <= set(rig["eos"])


def test_the_launcher_script_on_a_stand_in_machine():
    if sys.platform in ("win32", "darwin"):
        pytest.skip("runs under WSL and on Linux: the machine's own dash, stat and md5sum")
    r = subprocess.run(["bash", os.path.join(ROOT, "tools/spike2_emu/codeselect/test/padselect_pb_test.sh")],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr


# ------------------------------------------------------------------ extract (PAD-2699)
def test_extract_gives_both_games_back(abba, sel, tmp_path):
    _rc, out = build(abba, sel, tmp_path)
    assert [im["recoverable"] for im in m.PbMulti().inspect(out)["images"]] == [True, True]
    to = tmp_path / "rec"
    assert m.main(["extract", "--upd", out, "--out-dir", str(to)]) == 0
    with open(abba[0], "rb") as f:
        assert (to / "pbap141.upd").read_bytes() == f.read()
    # the added one was laid over the whole one: it comes back whole, with the first one's files beside the game
    want = {**unpacked(abba[0]), **{n: v for n, v in unpacked(abba[1]).items() if n.startswith("game/")}}
    assert unpacked(str(to / "pbap145.upd")) == want
    again = tmp_path / "again"
    again.mkdir()
    rc, out2 = build([str(to / "pbap141.upd"), str(to / "pbap145.upd")], sel, again)
    a, b = unpacked(out), unpacked(out2)
    assert rc == 0 and [n for n in set(a) | set(b) if a.get(n) != b.get(n) and not n.endswith(("build.json", "builds.txt"))] == []


def test_extract_reads_a_multiboot_whose_pieces_have_no_keys(abba, sel, tmp_path):
    _rc, out = build(abba, sel, tmp_path)
    old = str(tmp_path / "pbap_old.upd")
    with open(out, "rb") as f, open(old, "wb") as w:
        for p in m.pu.pieces(out):
            f.seek(p.at)
            w.write(gzip.compress(gzip.decompress(f.read(p.size))))
        w.write(f.read())
    assert m.pu.pieces(old) == []
    assert m.main(["extract", "--upd", old, "--out-dir", str(tmp_path / "rec"), "--image", "0"]) == 0
    with open(abba[0], "rb") as f:
        assert (tmp_path / "rec" / "pbap141.upd").read_bytes() == f.read()


def test_extract_refuses_a_cut_short_file_and_leaves_nothing(abba, sel, tmp_path):
    _rc, out = build(abba, sel, tmp_path)
    with open(out, "r+b") as f:
        f.truncate(os.path.getsize(out) - 200)
    to = tmp_path / "rec"
    for i in "0", "1":
        assert m.main(["extract", "--upd", out, "--out-dir", str(to), "--image", i]) == 2
    assert list(to.iterdir()) == []
