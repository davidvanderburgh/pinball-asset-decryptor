"""PAD-2706: the first Emulate has nothing to compile.

The rigs' own programs ship built (``tools/*_emu/prebuilt``), and the American Pinball and Predator
Pythons come from pinned lists (``tools/ap_emu/locks``).  A shipped program is only used for the
sources it was built from, so an edited source costs its users the compile again: the first tests
here fail then and name the script to run.
"""
import fnmatch
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import time

import pytest

from tests.conftest import HAS_BASH
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
RIGS = ("spike2_emu", "spike3_emu", "jjp_emu", "ap_emu", "dp_emu")
LOCKS = os.path.join(TOOLS, "ap_emu", "locks")

#: what a "guest" file is on each rig: (ELF class, machine)
GUEST = {"spike2_emu": (1, 40), "spike3_emu": (2, 183)}

needs_bash = pytest.mark.skipif(
    not HAS_BASH or not shutil.which("sha256sum") and sys.platform == "darwin",
    reason="needs a working bash with sha256sum")


def _text(*parts):
    with open(os.path.join(TOOLS, *parts), encoding="utf-8") as f:
        return f.read()


def _stamp(rig):
    """{group: {"arch", "digest", "src": [...], "bin": {file: sha}}}, and the compiler lines."""
    groups, compilers = {}, []
    for line in _text(rig, "prebuilt", "SOURCES.sha256").splitlines():
        w = line.split()
        if not w or w[0] == "#":
            continue
        if w[0] == "group":
            groups[w[1]] = {"arch": w[2], "digest": w[3], "src": [], "bin": {}}
        elif w[0] == "src":
            groups[w[1]]["src"].append(w[2])
        elif w[0] == "bin":
            groups[w[1]]["bin"][w[3]] = w[2]
        elif w[0] == "compiler":
            compilers.append(line)
    return groups, compilers


ALL = [(rig, g) for rig in RIGS for g in _stamp(rig)[0]]


# ---------------------------------------------------------------- the shipped files
@pytest.mark.parametrize("rig,group", ALL)
def test_a_shipped_program_is_built_from_these_sources(rig, group):
    g = _stamp(rig)[0][group]
    h = hashlib.sha256()
    for name in g["src"]:
        with open(os.path.join(TOOLS, rig, *name.split("/")), "rb") as f:
            h.update(f.read().replace(b"\r", b""))
    assert h.hexdigest() == g["digest"], (
        "a source of %s's %r changed (%s), so every user's first Emulate compiles it: run "
        "tools/%s/build_prebuilt.sh and commit what it writes" % (rig, group, " ".join(g["src"]), rig))


@pytest.mark.parametrize("rig", RIGS)
def test_the_stamp_names_every_shipped_file_as_it_is(rig):
    groups, compilers = _stamp(rig)
    named = {}
    for g in groups.values():
        assert g["src"] and g["bin"]
        named.update(g["bin"])
    folder = os.path.join(TOOLS, rig, "prebuilt")
    assert sorted(named) == sorted(set(os.listdir(folder)) - {"SOURCES.sha256"})
    for name, want in named.items():
        with open(os.path.join(folder, name), "rb") as f:
            assert hashlib.sha256(f.read()).hexdigest() == want, (
                "%s/prebuilt/%s is not the file build_prebuilt.sh recorded" % (rig, name))
    assert compilers, "the stamp says which compiler built the files"


@pytest.mark.parametrize("rig,group", ALL)
def test_a_shipped_program_is_for_the_right_processor(rig, group):
    g = _stamp(rig)[0][group]
    want = GUEST[rig] if g["arch"] == "guest" else (2, 62)
    assert g["arch"] in ("guest", "x86_64")
    for name in g["bin"]:
        with open(os.path.join(TOOLS, rig, "prebuilt", name), "rb") as f:
            head = f.read(20)
        assert head[:4] == b"\x7fELF", name
        assert (head[4], struct.unpack_from("<H", head, 18)[0]) == want, name


# ---------------------------------------------------------------- how a rig decides
def _sh(script, env=None, cwd=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith(("PAD_", "JJP_"))}
    e.update(env or {})
    # over stdin: a Windows PC's `bash` can be WSL's, which mangles a quoted -c argument
    p = subprocess.run(["bash"], input=script.replace("\r", "").encode(), stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, timeout=120, env=e, cwd=cwd)
    return p.returncode, p.stdout.decode("utf-8", "replace")


@pytest.fixture
def rig_copy(tmp_path):
    """A rig folder of our own, with one guest group and one of an unknown processor."""
    shutil.copy(os.path.join(TOOLS, "spike2_emu", "prebuilt.sh"), tmp_path / "prebuilt.sh")
    (tmp_path / "a.c").write_bytes(b"int a;\n")
    (tmp_path / "b.h").write_bytes(b"int b;\n")
    (tmp_path / "prebuilt").mkdir()
    (tmp_path / "prebuilt" / "a.so").write_bytes(b"built a")
    rc, out = _sh('. ./prebuilt.sh; { pad_prebuilt_record prebuilt shim guest "a.c b.h" "a.so"\n'
                  'pad_prebuilt_record prebuilt other sparc "a.c" "a.so"; } > prebuilt/SOURCES.sha256',
                  cwd=tmp_path)
    assert rc == 0, out
    return tmp_path


def _ok(folder, group="shim", pre=""):
    return _sh(pre + '. ./prebuilt.sh; pad_prebuilt_ok prebuilt %s && echo YES || echo NO' % group,
               cwd=folder)[1].strip()


@needs_bash
def test_a_shipped_program_is_used_while_its_sources_match(rig_copy):
    assert _ok(rig_copy) == "YES"
    # a Windows checkout's line ends change nothing
    (rig_copy / "a.c").write_bytes(b"int a;\r\n")
    assert _ok(rig_copy) == "YES"


@needs_bash
@pytest.mark.parametrize("spoil", ["edit", "missing source", "damaged file", "missing file",
                                   "no stamp", "asked not to"])
def test_anything_out_of_step_compiles(rig_copy, spoil):
    pre = ""
    if spoil == "edit":
        (rig_copy / "b.h").write_bytes(b"int c;\n")
    elif spoil == "missing source":
        (rig_copy / "b.h").unlink()
    elif spoil == "damaged file":
        (rig_copy / "prebuilt" / "a.so").write_bytes(b"built")
    elif spoil == "missing file":
        (rig_copy / "prebuilt" / "a.so").unlink()
    elif spoil == "no stamp":
        (rig_copy / "prebuilt" / "SOURCES.sha256").unlink()
    else:
        pre = "export PAD_NO_PREBUILT=1\n"
    assert _ok(rig_copy, pre=pre) == "NO"


@needs_bash
def test_another_processors_program_or_an_unknown_group_compiles(rig_copy):
    assert _ok(rig_copy, "other") == "NO"
    assert _ok(rig_copy, "nosuch") == "NO"


@needs_bash
def test_a_program_this_linux_cannot_load_compiles(rig_copy):
    fake = "ldd() { echo 'libGL.so.1 => not found'; }\n"
    assert _sh(fake + '. ./prebuilt.sh; pad_prebuilt_runs x && echo YES || echo NO',
               cwd=rig_copy)[1].strip() == "NO"
    fine = "ldd() { echo 'libc.so.6 => /lib/libc.so.6'; }\n"
    assert _sh(fine + '. ./prebuilt.sh; pad_prebuilt_runs x && echo YES || echo NO',
               cwd=rig_copy)[1].strip() == "YES"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="how a Linux disk replaces an open file")
def test_putting_a_file_never_writes_over_the_old_one(rig_copy):
    """A game that has the old file open keeps the old bytes."""
    (rig_copy / "live.so").write_bytes(b"old")
    rc, out = _sh('. ./prebuilt.sh; exec 7< live.so; pad_prebuilt_put prebuilt a.so live.so; '
                  'cat <&7; echo; cat live.so; [ -x live.so ] && echo " x"', cwd=rig_copy)
    assert rc == 0 and out.split("\n")[0] == "old" and "built a x" in out


@pytest.mark.parametrize("rig,script", [
    ("spike2_emu", "build.sh"), ("spike2_emu", "buildbridge.sh"), ("spike2_emu", "buildselect.sh"),
    ("spike3_emu", "s3build.sh"), ("jjp_emu", "build.sh"), ("jjp_emu", "run_game.sh"),
    ("ap_emu", "run_game.sh"),
    ("dp_emu", "run_game.sh"), ("dp_emu", "run_aaiw.sh")])
def test_the_scripts_that_compiled_look_for_the_shipped_file_first(rig, script):
    text = _text(rig, script)
    assert "prebuilt.sh" in text and "pad_prebuilt_ok" in text
    # ... and can still compile
    assert re.search(r"\b(gcc|make|GCC|CC|S3CC)\b", text)


def test_jjp_wants_no_compiler_only_when_everything_it_builds_is_shipped():
    """rigtools.sh leaves gcc out then, so a group it does not ask about would never get built. The sound log's
    listener is not one of them: it is only ever used as shipped (PAD-2754)."""
    line = re.search(r"^ *gcc\) .*$", _text("jjp_emu", "rigtools.sh"), re.M).group()
    assert set(re.findall(r"shipped (\w+)", line)) == set(_stamp("jjp_emu")[0]) - {"playlog"}


@pytest.mark.skipif(not HAS_BASH or not sys.platform.startswith("linux"), reason="x86-64 Linux programs")
@pytest.mark.parametrize("shipped", [True, False])
def test_jjp_puts_its_no_sync_library_in_the_game(tmp_path, shipped):
    """run_game.sh's own jjp_nosync, with a compiler that only leaves a note."""
    text = _text("jjp_emu", "run_game.sh")
    code = text[text.index('. "$HERE/../spike2_emu/prebuilt.sh"'):text.index("\njjp_nosync\n")]
    for d in ("lib", "etc"):
        (tmp_path / "jail" / d).mkdir(parents=True)
    rc, out = _sh("HERE=%s JJP_JAIL=%s/jail JJP_NOSYNC_SO=%s/n.so\n" % (os.path.join(TOOLS, "jjp_emu"), tmp_path, tmp_path)
                  + 'gcc() { echo GCC; while [ "$1" != -o ]; do shift; done; echo compiled > "$2"; }\n'
                  + code + "\njjp_nosync", {} if shipped else {"PAD_NO_PREBUILT": "1"})
    assert rc == 0 and "WARNING" not in out, out
    assert ("GCC" in out) != shipped
    got = (tmp_path / "jail" / "lib" / "pad_nosync.so").read_bytes()
    assert got[:4] == (b"\x7fELF" if shipped else b"comp")
    assert (tmp_path / "jail" / "etc" / "ld.so.preload").read_text() == "/lib/pad_nosync.so\n"


def test_the_boot_menu_ships_what_its_makefile_installs():
    """buildselect.sh puts the shipped menu in place itself, so its list is the Makefile's."""
    mk = _text("spike2_emu", "codeselect", "Makefile")
    recipe = mk[mk.rindex("\ninstall:"):]
    want = set(re.findall(r'"\$\(DESTDIR\)\$\(PREFIX\)/([\w.]+)"', recipe)) - {"font.ttf", "media"}
    assert not os.path.isdir(os.path.join(TOOLS, "spike2_emu", "codeselect", "media")), (
        "the Makefile installs codeselect/media: buildselect.sh has to as well")
    sh = _text("spike2_emu", "buildselect.sh")
    assert want and set(re.findall(r'"\$P/([\w.]+)"', sh)) == want


# ---------------------------------------------------------------- they reach the user
def test_the_windows_installer_carries_every_shipped_file():
    with open(os.path.join(ROOT, "installer", "pinball_decryptor.iss"), encoding="utf-8") as f:
        iss = f.read()
    for rig in RIGS:
        m = re.search(r'Source: "\{#ProjectDir\}\\tools\\%s\\\*";.*?Excludes: "([^"]*)"' % rig, iss, re.S)
        assert m, rig
        for name in os.listdir(os.path.join(TOOLS, rig, "prebuilt")):
            hit = [p for p in m.group(1).split(",") if fnmatch.fnmatch("prebuilt\\" + name, p)]
            assert not hit, "the installer leaves out %s/prebuilt/%s (%s)" % (rig, name, hit)


@pytest.mark.parametrize("name", ["build_macos.sh", "build_linux.sh"])
def test_the_mac_and_linux_packages_carry_the_whole_rig_folders(name):
    with open(os.path.join(ROOT, "installer", name), encoding="utf-8") as f:
        text = f.read()
    for rig in RIGS + ("pb_emu",):
        assert '/tools/%s:tools/%s"' % (rig, rig) in text, rig


def test_git_never_converts_the_shipped_files():
    if not os.path.exists(os.path.join(ROOT, ".git")) or not shutil.which("git"):
        pytest.skip("not a git checkout")
    files = ["tools/%s/prebuilt/%s" % (r, n) for r in RIGS
             for n in os.listdir(os.path.join(TOOLS, r, "prebuilt")) if n != "SOURCES.sha256"]
    lists = ["tools/ap_emu/locks/" + n for n in os.listdir(LOCKS)]
    p = subprocess.run(["git", "check-attr", "text", "eol", "--"] + files + lists, cwd=ROOT,
                       capture_output=True, text=True)
    if p.returncode:
        pytest.skip("git cannot read this checkout: " + p.stderr[:200])
    got = dict(l.rsplit(": ", 1) for l in p.stdout.splitlines())
    assert [f for f in files if got[f + ": text"] != "unset"] == []
    assert [f for f in lists if got[f + ": eol"] != "lf"] == []


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("objdump")
                    or not shutil.which("readelf"), reason="Linux with binutils")
def test_the_linux_package_check_passes_over_the_shipped_programs(tmp_path):
    """They run in the emulators' Linux, so a newer glibc in one must not stop a release."""
    shutil.copy(sys.executable, tmp_path / "pinball-decryptor")
    env = dict(os.environ, GLIBC_MAX="2.0")
    pre = tmp_path / "tools" / "ap_emu" / "prebuilt"
    pre.mkdir(parents=True)
    shutil.copy(os.path.join(TOOLS, "ap_emu", "prebuilt", "apquit.so"), pre)
    check = ["bash", os.path.join(ROOT, "installer", "check_glibc.sh"), str(tmp_path)]
    assert "apquit.so" in subprocess.run(check, env=env, capture_output=True, text=True).stdout
    (pre / "SOURCES.sha256").write_text("x")
    assert "apquit.so" not in subprocess.run(check, env=env, capture_output=True, text=True).stdout


# ---------------------------------------------------------------- the pinned downloads
@pytest.mark.parametrize("name", ["py27", "av", "py3", "pb"])
def test_a_download_list_pins_every_package(name):
    with open(os.path.join(LOCKS, name + ".txt"), encoding="utf-8") as f:
        lines = f.read().splitlines()
    assert lines[0] == "@EXPLICIT", "micromamba 2.10 crashes when this is not the first line"
    assert re.fullmatch(r"# \d+ MB.*", lines[1]), "setup.sh shows the size from the second line"
    pkgs = lines[2:]
    assert len(pkgs) > 5
    for url in pkgs:
        assert re.fullmatch(r"https://conda\.anaconda\.org/conda-forge/(linux-64|noarch)/"
                            r"[^/\s#]+\.(conda|tar\.bz2)#[0-9a-f]{32}", url), url
    assert len(set(pkgs)) == len(pkgs)


def test_the_downloads_other_parts_are_pinned_too():
    env = _text("ap_emu", "condaenv.sh")
    assert re.search(r"^CENV_MM_URL=https://\S+/micromamba-[\d.]+-\d+\.tar\.bz2$", env, re.M)
    assert re.search(r"^CENV_MM_SHA256=[0-9a-f]{64}$", env, re.M)
    for rig in ("ap_emu", "pb_emu"):
        sh = _text(rig, "setup.sh")
        assert "cenv_lock" in sh and "micro.mamba.pm" not in sh
        for spec in re.findall(r'pip3?" install (?:-\S+ )*(.*?)(?: &)?$', sh, re.M):
            for one in re.findall(r'"([^"]+)"', spec):
                assert "==" in one, "%s: %s is not pinned" % (rig, one)


FAKE_MM = r'''#!/bin/bash
# stands in for micromamba: create ... -p PREFIX ... -f LIST
while [ $# -gt 0 ]; do case $1 in -p) p=$2; shift ;; esac; shift; done
echo "$p" >> "$CALLS"
d=$MAMBA_ROOT_PREFIX/pkgs/https/conda.anaconda.org/conda-forge/linux-64
mkdir -p "$d/x/lib"; head -c 60000000 /dev/zero > "$d/x.conda"; head -c 9000000 /dev/zero > "$d/x/lib/unpacked"
sleep 2.5
! rm "$FAIL" 2>/dev/null || { echo "no route"; exit 1; }   # rm: only one of the two can take it
mkdir -p "$p"
'''


def _condaenv(tmp_path, script):
    shutil.copy(os.path.join(TOOLS, "ap_emu", "condaenv.sh"), tmp_path / "condaenv.sh")
    (tmp_path / "locks").mkdir(exist_ok=True)
    for n, mb in (("a", 60), ("b", 60)):
        (tmp_path / "locks" / (n + ".txt")).write_bytes(b"@EXPLICIT\n# %d MB\nhttp://x/%s\n" % (mb, n.encode()))
    (tmp_path / "bin").mkdir(exist_ok=True)
    (tmp_path / "bin" / "micromamba").write_bytes(FAKE_MM.encode())
    return _sh('set -eu\nR=$(pwd); export CALLS=$R/calls FAIL=$R/fail; . ./condaenv.sh; '
               'chmod +x bin/micromamba; echo $CENV_MM_SHA256 > bin/micromamba.sha256\n' + script, cwd=tmp_path)


@pytest.mark.skipif(not HAS_BASH or not sys.platform.startswith("linux"), reason="flock, GNU find: Linux")
class TestTheSetUp:
    MAKE = 'cenv_begin "$R" a "$R/a"; cenv_begin "$R" b "$R/b"; cenv_wait "$R"\n'

    def test_it_says_how_far_the_download_is(self, tmp_path):
        rc, out = _condaenv(tmp_path, self.MAKE)
        assert rc == 0, out
        assert "downloading 120 MB" in out
        # the archives, not what they were unpacked to
        assert "downloaded 120 of 120 MB" in out
        assert not list(tmp_path.glob("mamba*")), "the archives are gone when it is done"

    def test_it_tries_again_and_a_finished_part_is_not_made_twice(self, tmp_path):
        (tmp_path / "fail").write_text("")
        rc, out = _condaenv(tmp_path, self.MAKE + self.MAKE)
        assert rc == 0, out
        assert len((tmp_path / "calls").read_text().split()) == 3      # two, and the one that failed

    def test_a_second_one_waits_and_makes_nothing(self, tmp_path):
        rc, out = _condaenv(tmp_path, '''
one() { cenv_lock "$R" test -f "$R/done"; cenv_begin "$R" a "$R/a"; cenv_wait "$R"; touch "$R/done"; }
( one ) > first.txt & sleep 1; ( one ); wait
''')
        assert rc == 0, out
        assert "already under way" in out and "setup.sh: ready" in out
        assert len((tmp_path / "calls").read_text().split()) == 1


# ---------------------------------------------------------------- the download starts at the pick
TABS = [("ap", "emulate_ap", "houdini.pkg"), ("pb", "emulate_pb", "predator.upd")]
STATUS = {"wsl": "1", "ready": "0", "running": "0", "_rt": "ready"}


@pytest.fixture
def tab(request, tmp_path, monkeypatch):
    import importlib
    mfr, ns, game = request.param
    core = importlib.import_module("pinball_decryptor.webui.%s_core" % ns)
    monkeypatch.setattr(core, "rig_available", lambda: True)
    monkeypatch.setattr(core, "platform_ok", lambda: True)
    with web_app(tmp_path, mfr=mfr) as w:
        svc = w.window.service(ns)
        svc.set(file=game)
        monkeypatch.setattr(sys.modules[type(svc).__module__], "rig_off", lambda: False)
        monkeypatch.setattr(svc, "_poll_now", lambda *a, **k: None)
        monkeypatch.setattr(core, "rig_cmd_root", lambda *a, **k: list(a))      # Windows only
        if ns == "emulate_pb":
            monkeypatch.setattr(core, "kind_of", lambda path: "pb")
        ran = []
        hold = {"on": True}

        def run(cmd, on_line=None, **k):
            ran.append(cmd)
            if on_line:
                on_line("setup.sh: downloaded 26 of 568 MB")
            end = time.time() + 10
            while hold["on"] and time.time() < end:
                time.sleep(0.01)
            return 0
        monkeypatch.setattr(svc, "_run_streaming", run)
        yield w, svc, ns, ran, hold
        hold["on"] = False


def _until(test, seconds=5):
    end = time.time() + seconds
    while time.time() < end and not test():
        time.sleep(0.02)
    return test()


@pytest.mark.parametrize("tab", TABS, indirect=True, ids=["ap", "pb"])
def test_picking_a_game_starts_the_download_once(tab):
    w, svc, ns, ran, hold = tab
    svc._apply(dict(STATUS))
    assert ran == [], "opening the tab downloads nothing"
    svc._ahead_pick()
    svc._ahead_pick()
    svc._apply(dict(STATUS))
    assert _until(lambda: "26 of 568 MB" in w.state(ns)["setup_msg"])
    s = w.state(ns)
    assert "You can press Start now" in s["setup_msg"] and not s["setup_btn"]
    assert len(ran) == 1 and any("setup.sh" in str(a) for a in ran[0])
    assert svc._ahead_env() == ["CENV_QUIET=1"]
    assert not svc.setup(), "one set-up at a time"
    hold["on"] = False
    assert _until(lambda: not svc._ahead_on)
    svc._apply(dict(STATUS, ready="1"))
    assert w.state(ns)["setup_msg"] == "" and svc._ahead_env() == []


@pytest.mark.parametrize("tab", TABS, indirect=True, ids=["ap", "pb"])
def test_a_pick_before_the_first_status_waits_for_it(tab):
    w, svc, ns, ran, hold = tab
    svc._info = None
    svc._ahead_pick()
    assert ran == []
    svc._apply(dict(STATUS, _rt="absent"))          # the app's Linux comes first: Set up does both
    assert ran == []
    svc._apply(dict(STATUS))
    assert _until(lambda: len(ran) == 1)


@pytest.mark.parametrize("tab", TABS, indirect=True, ids=["ap", "pb"])
def test_a_rig_that_is_set_up_downloads_nothing(tab):
    w, svc, ns, ran, hold = tab
    svc._apply(dict(STATUS, ready="1"))
    svc._ahead_pick()
    svc._apply(dict(STATUS, ready="0"))
    time.sleep(0.1)
    assert ran == []


def test_spike3_run_fills_its_build_folder_before_it_looks_in_it():
    """s3run.sh picks its device path by whether $B/s3dev.so is there: on a
    first run the folder is empty, and the game aborted in its amplifier."""
    with open(os.path.join(ROOT, "tools", "spike3_emu", "s3run.sh"), encoding="utf-8") as f:
        body = f.read()
    assert body.index('bash "$S/s3build.sh" "$B"') < body.index('[ ! -e "$B/s3dev.so" ]')
