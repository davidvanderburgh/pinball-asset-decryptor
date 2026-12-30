"""PAD-2374: several versions of one American Pinball game in one update (tools/ap_emu/mkapmulti.py)."""
import io
import json
import os
import struct
import subprocess
import sys
import zipfile

import pytest

pytest.importorskip("Crypto")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _d in ("ap_emu", "spike2_emu"):
    sys.path.insert(0, os.path.join(ROOT, "tools", _d))
import diffmulti                                                    # noqa: E402
import mkapmulti as m                                               # noqa: E402
import rawzip                                                       # noqa: E402
from pinball_decryptor.plugins.ap import crypto                     # noqa: E402

LAUNCHER = b"#!/usr/bin/env python2\n# -*- coding: latin-1 -*-\nimport sys\nif __name__ == '__main__':\n    print(1)\n"
YAML = (b"PRGame:\r\n    machineType: pdb\r\nPRSwitches:\r\n    flipperLwL:\r\n        number: SD0\r\n"
        b"        label: 'Left'\r\n    flipperLwR:\r\n        label: x\r\n        number: 'SD1'\r\n"
        b"    startButton:\r\n        number: SD8\r\n")
PY2, PY312, PY314 = 62211, 3531, 3627


def pyc(magic, body=b""):
    return struct.pack("<H", magic) + b"\r\n" + body


def pkg(folder, name, files, umlaut=False):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, data in files.items():
            z.writestr(rel, data)
    data = buf.getvalue()
    if umlaut:                          # a maker's zip: UTF-8 bytes in a name, and no flag that says so
        data = data.replace(b"F__r.wav", b"F\xc3\xbcr.wav")
    plain, out = os.path.join(str(folder), name + ".zip"), os.path.join(str(folder), name)
    with open(plain, "wb") as f:
        f.write(data)
    crypto.encrypt_aes_pkg(plain, out)
    os.unlink(plain)
    return out


def lov(version=b"1", magic=PY2, **more):
    files = {"launcher.py": LAUNCHER, "legend_main.pyc": pyc(magic, version), "config/machine.yaml": YAML,
             "assets/same.png": b"P" * 5000, "assets/F__r.wav": b"W" * 300, "config.yaml": b"v" + version}
    files.update({k.replace("__", "/", 1): v for k, v in more.items()})
    return files


@pytest.fixture
def two(tmp_path):
    a = pkg(tmp_path, "lov-gamecode_25.08.27.pkg", lov(b"1", old__gone=b"x"), umlaut=True)
    b = pkg(tmp_path, "lov-gamecode_26.08.22-mod.pkg", lov(b"2", new__file=b"n"), umlaut=True)
    return a, b


@pytest.fixture
def sel(tmp_path):
    d = tmp_path / "sel"
    d.mkdir()
    for n in m.ApMulti.selector_files:
        (d / n).write_bytes(b"prog " + n.encode())
    return str(d)


def build(two, sel, tmp_path, *more):
    out = str(tmp_path / "lov-gamecode_multi.pkg")
    rc = m.main(["build", "--primary", two[0], "--extra", two[1], "--selector-dir", sel, "--out", out, *more])
    return rc, out


def unzip(path):
    return zipfile.ZipFile(crypto.AesPkgReader(path))


def test_build_carries_the_first_game_whole_and_of_the_other_only_what_differs(two, sel, tmp_path):
    rc, out = build(two, sel, tmp_path)
    assert rc == 0
    z, a = unzip(out), unzip(two[0])
    assert z.testzip() is None
    for n in a.namelist():
        assert z.read(n) == a.read(n) or n == "launcher.py"
        assert n in z.namelist()        # the umlaut too: the same bytes, the same way
    files = sorted(n for n in z.namelist() if n.startswith("pad/boot/files/"))
    assert files == ["pad/boot/files/26.08.22-mod/" + n for n in
                     ("config.yaml", "launcher.py", "legend_main.pyc", "new/file")]
    assert z.read(files[1]) == LAUNCHER                     # its own launcher, without the menu's lines
    assert z.read("pad/boot/removed/26.08.22-mod.txt") == b"old/gone\n"
    assert z.read("pad/boot/launch.conf").decode().splitlines()[1:] == ["title=lov", "L=SD0", "R=SD1", "S=SD8"]
    conf = z.read("pad/boot/images.conf").decode()
    assert "image=stock|LEGENDS OF VALHALLA|Version 25.08.27" in conf
    assert "image=26.08.22-mod|LEGENDS OF VALHALLA|Version 26.08.22-mod" in conf
    assert not os.path.exists(out + ".part")


def test_the_system_python_reads_and_writes_the_envelope_without_the_crypto_package(two, sel, tmp_path):
    if not sys.platform.startswith("linux"):
        pytest.skip("libcrypto is the Linux side's")
    code = ("import sys; sys.modules['Crypto'] = None; sys.path.insert(0, %r); import mkapmulti; "
            "sys.exit(mkapmulti.main(sys.argv[1:]))" % os.path.join(ROOT, "tools", "ap_emu"))
    out = str(tmp_path / "lov-gamecode_x.pkg")
    subprocess.run([sys.executable, "-c", code, "build", "--primary", two[0], "--extra", two[1],
                    "--selector-dir", sel, "--out", out], check=True)
    assert unzip(out).testzip() is None


def test_the_launcher_asks_the_menu_first_and_stays_a_program():
    out = m.hook(LAUNCHER)
    lines = out.decode().split("\n")
    assert lines[:2] == LAUNCHER.decode().split("\n")[:2] and lines[2].startswith(m.MARK)
    assert m.hook(out) == out
    compile(out, "launcher.py", "exec")
    crlf = m.hook(b"from __future__ import (print_function,\r\n  division)\r\nx = '\xe9'\r\n")
    assert b"\n" not in crlf.replace(b"\r\n", b"") and b"\xe9" in crlf
    assert crlf.index(b"division") < crlf.index(m.MARK.encode())


def test_the_menus_lines_start_the_picked_version_and_survive_anything(tmp_path):
    boot = tmp_path / "game" / "pad" / "boot"
    boot.mkdir(parents=True)
    script = tmp_path / "game" / "launcher.py"
    script.write_bytes(m.hook(b"import os\nif __name__ == '__main__':\n    print(os.environ.get('PAD_BOOT'))\n"))
    env = {k: v for k, v in os.environ.items() if k != "PAD_BOOT"}

    def run(**more):
        return subprocess.run([sys.executable, str(script)], env=dict(env, **more), stdout=subprocess.PIPE,
                              universal_newlines=True).stdout.strip()
    assert run() == "None"                                  # no menu there: the game, untouched
    (boot / "padselect.sh").write_text("exit 0\n")
    assert run() == "stock"
    assert run(PAD_BOOT="x") == "x"                         # asked already


@pytest.mark.parametrize("other,words", [
    (lambda: {"apiav": b"x", "bbq/launcher.py": LAUNCHER, "bbq/config/bbq.yaml": YAML, "launcher.py": LAUNCHER},
     "must be the same title"),
    (lambda: lov(b"2", magic=PY312), "another Python"),
    (lambda: {"legend_main.pyc": pyc(PY2), "assets/a.png": b"x"}, "only a part of"),
    (lambda: {"assets/a.png": b"x"}, "no whole American Pinball game"),
    (lambda: lov(b"2", pad__boot=b"") | {"pad/boot/images.conf": b""}, "a multi-boot already"),
])
def test_a_set_the_machine_cannot_carry_is_refused_with_the_reason(tmp_path, capsys, other, words):
    a = pkg(tmp_path, "lov-gamecode_1.pkg", lov())
    b = pkg(tmp_path, "other-gamecode_2.pkg", other())
    assert m.main(["plan", "--primary", a, "--extra", b]) == 2
    assert words in capsys.readouterr().out


def test_games_that_come_with_their_source_share_a_python_by_its_major(tmp_path):
    def bbq(magic):
        return {"launcher.py": LAUNCHER, "bbq/launcher.py": b"print('x')\n" + LAUNCHER, "bbq/config/bbq.yaml": YAML,
                "bbq/a.py": b"", "bbq/a.pyc": pyc(magic)}
    a = pkg(tmp_path, "bbq-gamecode_1.pkg", bbq(PY312))
    b = pkg(tmp_path, "bbq-gamecode_2.pkg", bbq(PY314))
    assert m.main(["plan", "--primary", a, "--extra", b]) == 0


def test_not_a_package_and_a_damaged_one_are_refused(tmp_path, two, capsys):
    bad = tmp_path / "lov-gamecode_9.pkg"
    bad.write_bytes(b"\xff" * 4000)
    assert m.main(["plan", "--primary", two[0], "--extra", str(bad)]) == 2
    bad.write_bytes(open(two[1], "rb").read()[:-64])
    assert m.main(["plan", "--primary", two[0], "--extra", str(bad)]) == 2
    assert "Traceback" not in capsys.readouterr().out


def test_an_update_the_machine_would_not_see_is_not_written(two, sel, tmp_path, capsys):
    for name in ("my multi.pkg", "lov-gamecode my.pkg", "tank-gamecode_1.pkg"):
        assert m.main(["build", "--primary", two[0], "--extra", two[1], "--selector-dir", sel,
                       "--out", str(tmp_path / name)]) == 2
    assert "no spaces" in capsys.readouterr().out


def test_inspect_verify_and_a_new_menu(two, sel, tmp_path, capsys):
    _rc, out = build(two, sel, tmp_path, "--timeout", "9", "--titles", "ONE;TWO", "--theme", "arcade")
    capsys.readouterr()
    before = {n: unzip(out).read(n) for n in unzip(out).namelist()}
    assert m.main(["inject", "--pkg", out, "--titles", "THREE;FOUR"]) == 0
    assert m.main(["verify", "--pkg", out]) == 0
    assert "verify: OK" in capsys.readouterr().out
    assert m.main(["inspect", "--pkg", out, "--json"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert [i["title"] for i in rep["images"]] == ["THREE", "FOUR"]
    assert [i["device"] for i in rep["images"]] == ["stock", "26.08.22-mod"]
    assert rep["timeout"] == 9 and rep["theme"] == "arcade" and rep["hook"] and rep["builds"] == {"26.08.22-mod": 4}
    after = {n: unzip(out).read(n) for n in unzip(out).namelist()}
    assert {n for n in after if after[n] != before.get(n)} == {"pad/boot/images.conf", "pad/boot/build.json"}
    assert set(after) == set(before)


def test_verify_finds_a_menu_with_no_lines_in_the_launcher(two, sel, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(m, "hook", lambda b: b)
    _rc, out = build(two, sel, tmp_path)
    assert m.main(["verify", "--pkg", out, "--quick"]) == 1
    assert "launcher does not start the menu" in capsys.readouterr().out


def test_a_versions_folder_name_is_its_own_and_steady():
    P = lambda v: diffmulti.Package("x.pkg", "t", "T", v, {})      # noqa: E731
    assert diffmulti.slugs_of([P("1"), P("26.08 (mod)"), P("26.08 (mod)"), P(""), P("stock"), P("../x")]) == [
        "26.08-mod", "26.08-mod-2", "game", "stock-2", "x"]


def test_zip64_offsets_survive(tmp_path):
    """A member past 4 GB carries a zip64 field of its old place: it must not go along"""
    keep = struct.pack("<HH4s", 0x7875, 4, b"abcd")
    assert rawzip._no_zip64(struct.pack("<HHQ", 1, 8, 5 << 30) + keep) == keep


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the launcher script runs on Linux")
def test_the_launcher_script_on_a_stand_in_machine(tmp_path):
    test = os.path.join(ROOT, "tools", "spike2_emu", "codeselect", "test", "padselect_ap_test.sh")
    r = subprocess.run(["bash", test], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True,
                       timeout=300)
    if r.returncode == 77:
        pytest.skip(r.stdout.strip())
    assert r.returncode == 0, r.stdout


# ------------------------------------------------------------------ extract (PAD-2699)
def held(path):
    with unzip(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def test_extract_gives_both_games_back(two, sel, tmp_path, capsys):
    _rc, out = build(two, sel, tmp_path)
    assert [im["recoverable"] for im in m.ApMulti().inspect(out)["images"]] == [True, True]
    to = tmp_path / "rec"
    assert m.main(["extract", "--pkg", out, "--out-dir", str(to), "--media-out", str(to / "m")]) == 0
    assert "[extract] image 1: %s\n" % (to / os.path.basename(two[1])) in capsys.readouterr().out
    for src in two:
        assert held(str(to / os.path.basename(src))) == held(src)
    # ...and they make the same multi-boot again
    again = tmp_path / "again"
    again.mkdir()
    rc, out2 = build([str(to / os.path.basename(p)) for p in two], sel, again)
    assert rc == 0
    a, b = held(out), held(out2)
    a.pop("pad/boot/build.json"), b.pop("pad/boot/build.json")
    a.pop("pad/boot/builds.txt"), b.pop("pad/boot/builds.txt")
    assert a == b


@pytest.mark.parametrize("script", [LAUNCHER, LAUNCHER.replace(b"\n", b"\r\n"), b"x = 1\nif __name__ == '__main__':\n    x\n",
                                    b"from __future__ import print_function\nif __name__ == '__main__':\n    pass\n"])
def test_unhook_is_hook_undone(script):
    assert m.hook(script) != script and m.unhook(m.hook(script)) == script


def test_extract_leaves_pads_own_files_out_and_refuses_a_damaged_game(tmp_path, sel, capsys):
    two = [pkg(tmp_path, "lov-gamecode_1.pkg", lov(b"1", padssh__a=b"one")),
           pkg(tmp_path, "lov-gamecode_2.pkg", lov(b"2", padssh__a=b"two"))]
    _rc, out = build(two, sel, tmp_path)
    to = tmp_path / "rec"
    assert m.main(["extract", "--pkg", out, "--out-dir", str(to)]) == 0
    assert held(str(to / "lov-gamecode_1.pkg")) == held(two[0])
    want = held(two[1])
    del want["padssh/a"]
    assert held(str(to / "lov-gamecode_2.pkg")) == want
    row = {"id": "x", "size": 10}
    with pytest.raises(m.Refused):
        m.ApMulti.check_game(row, 0, [("a", 9, 1)])
    with pytest.raises(m.Refused):
        m.ApMulti.check_game(row, 1, [("a", 11, 1)])
