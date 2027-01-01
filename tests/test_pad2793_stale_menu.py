"""PAD-2793: after an app update a multi-boot card was still built with the OLD
boot menu: no music, and flippers and START that do nothing on a Spike 3.

Each maker's ensure*select.sh asked whether a source was NEWER than the
installed menu. An installed app's files carry the time of their release, so a
menu compiled after an update was published but before it was installed looked
newer than the update's sources. And when a rebuild did start, make skipped
the older sources too, the link failed, and the old menu was used after all.

The scripts themselves run here, with a stand-in make and compiler."""
import os
import shutil
import subprocess
import sys

import pytest

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
SRC = os.path.join("spike2_emu", "codeselect")
#: script -> (the menu the machine runs, where the preview's line points)
SCRIPTS = {
    "spike3_emu/ensures3select.sh": ("s3select", "s3preview"),
    "bof_emu/ensurebofselect.sh": ("bofselect", "bofselect"),
    "dp_emu/ensuredpselect.sh": ("dpselect", "dpselect"),
    "spooky_emu/ensurespkselect.sh": ("spkselect", "spkselect"),
    "ap_emu/ensureapselect.sh": ("dpselect", "dpselect"),
    "pbio_emu/ensurepbselect.sh": ("dpselect", "dpselect"),
    "jjp_emu/ensurejjpselect.sh": ("jjpe/gen1/padselect/jjpselect",) * 2,
}
linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="runs the rig's scripts under a Linux bash")

#: a `make` that, like the real one, keeps what an earlier build left behind
FAKE_MAKE = r"""#!/bin/bash
dest= build= src= goal=
while [ $# -gt 0 ]; do
    case "$1" in
        -C) src=$2; shift ;;
        BUILD=*) build=${1#BUILD=} ;;
        DESTDIR=*) dest=${1#DESTDIR=} ;;
        install) goal=install ;;
    esac
    shift
done
echo run >> "$FAKE_RUNS"
[ -z "${FAKE_FAIL:-}" ] || { echo "ld: undefined reference to s3amp_open"; exit 2; }
mkdir -p "$build"
for n in s3select padmenu.so dpselect dpprocsw pbiosw bofselect paddelta spkselect spksw jjpselect; do
    [ -e "$build/$n" ] || cp "$src/codeselect.c" "$build/$n"
done
if [ "$goal" = install ]; then
    d=$dest/jjpe/gen1; mkdir -p "$d/padselect" "$d/scripts"
    install -m 755 "$build/jjpselect" "$d/padselect/jjpselect"
    install -m 755 "$src/padselect.sh" "$d/scripts/padselect.sh"
fi
"""


class Rig:
    def __init__(self, tmp, script):
        self.tmp, self.script = tmp, script
        self.menu, self.preview = SCRIPTS[script]
        self.sel, self.build = tmp / "sel", tmp / "build"
        self.src = tmp / "tools" / SRC
        maker = os.path.dirname(script)
        shutil.copytree(os.path.join(TOOLS, SRC), str(self.src),
                        ignore=shutil.ignore_patterns("build*", "test", "third_party", "__pycache__"))
        (tmp / "tools" / maker).mkdir(exist_ok=True)
        for n in os.listdir(os.path.join(TOOLS, maker)):
            if n.endswith(".sh"):
                shutil.copy(os.path.join(TOOLS, maker, n), str(tmp / "tools" / maker / n))
        fakes = {"make": FAKE_MAKE, "gcc": "#!/bin/sh\n", "id": "#!/bin/sh\necho 0\n",
                 "uname": "#!/bin/sh\necho x86_64\n"}
        (tmp / "bin").mkdir()
        for n, text in fakes.items():
            (tmp / "bin" / n).write_text(text)
            (tmp / "bin" / n).chmod(0o755)
        if maker == "spike3_emu":
            (tmp / "tools" / maker / "xgcc.sh").write_text("echo cross-gcc\n")
        root = tmp / "sysroot"          # JJP links against a root's libraries
        (root / "usr/lib/x86_64-linux-gnu").mkdir(parents=True)
        (root / "usr/lib/x86_64-linux-gnu/libc.so.6").write_text("")
        (root / ".complete").write_text("")
        self.runs = tmp / "runs"

    def version(self, text, mtime):
        """An app version's sources, carrying their release's time."""
        (self.src / "codeselect.c").write_text(text)
        for d, _dirs, files in os.walk(str(self.tmp / "tools")):
            for n in files:
                os.utime(os.path.join(d, n), (mtime, mtime))

    def run(self, preview=False, fail=False):
        env = dict(os.environ, PATH="%s:%s" % (self.tmp / "bin", os.environ["PATH"]), HOME=str(self.tmp),
                   FAKE_RUNS=str(self.runs), FAKE_FAIL="1" if fail else "", JJP_SELECTOR_SYSROOT=str(self.tmp / "sysroot"),
                   JJP_SELECTOR_CACHES=str(self.tmp / "none"), JJP_SELECTOR_PREVIEW=str(self.tmp / "pv"))
        for k in ("S3", "BOF", "DP", "SPK", "AP", "PB", "JJP"):
            env[k + "_SELECTOR_BUILD"] = str(self.build)
        before = self.count()
        p = subprocess.run(["bash", str(self.tmp / "tools" / self.script)] + (["--preview"] if preview else [])
                           + ["", str(self.sel)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True, env=env)
        return p.returncode, p.stdout, self.count() > before

    def count(self):
        return self.runs.read_text().count("run") if self.runs.exists() else 0

    def installed(self, name=None):
        return (self.sel / (name or self.menu)).read_text()


@pytest.fixture(params=sorted(SCRIPTS))
def rig(request, tmp_path):
    return Rig(tmp_path, request.param)


@linux
def test_an_update_older_than_the_installed_menu_still_replaces_it(rig):
    rig.version("old", 1_700_000_000)
    rc, out, made = rig.run()
    assert (rc, made) == (0, True), out
    assert rig.installed() == "old" and "[selector] menu program: %s" % rig.sel in out
    assert rig.run()[2] is False                            # nothing to do twice
    rig.version("new", 1_700_003_600)                       # years older than the menu just built
    rc, out, made = rig.run()
    assert (rc, made) == (0, True), out
    assert rig.installed() == "new" and rig.installed(rig.preview) == "new"
    assert rig.run()[2] is False
    assert not [n for n in os.listdir(str(rig.build)) if n.startswith("menu.")]


@linux
def test_a_menu_from_before_the_stamp_is_replaced(rig):
    rig.version("old", 1_700_000_000)
    assert rig.run()[0] == 0
    (rig.sel / "menu.stamp").unlink()
    rig.version("new", 1_700_003_600)
    assert rig.run()[0] == 0 and rig.installed() == "new"


@linux
def test_a_build_never_goes_on_with_the_old_menu(rig):
    rig.version("old", 1_700_000_000)
    assert rig.run()[0] == 0
    rig.version("new", 1_700_003_600)
    rc, out, _made = rig.run(fail=True)
    assert rc == 1 and "[selector] error: " in out and "menu program: " not in out
    # ...nor is the failed one taken for current next time
    rc, out, _made = rig.run()
    assert rc == 0 and rig.installed() == "new", out


@linux
def test_a_preview_draws_with_what_is_there_when_the_rebuild_fails(rig):
    rig.version("old", 1_700_000_000)
    assert rig.run()[0] == 0
    rig.version("new", 1_700_003_600)
    rc, out, made = rig.run(preview=True, fail=True)
    assert (rc, made) == (0, True) and "[preview] selector: " in out, out
    # the next redraw does not compile the same failure again
    rc, out, made = rig.run(preview=True, fail=True)
    assert (rc, made) == (0, False) and "[preview] selector: " in out, out
    # a build does, and then the preview is current
    assert rig.run()[0] == 0
    rc, out, made = rig.run(preview=True)
    assert (rc, made) == (0, False) and rig.installed(rig.preview) == "new", out


@linux
def test_a_preview_replaces_an_old_menu(rig):
    rig.version("old", 1_700_000_000)
    assert rig.run()[0] == 0
    rig.version("new", 1_700_003_600)
    rc, out, _made = rig.run(preview=True)
    assert rc == 0 and rig.installed(rig.preview) == "new", out


@pytest.mark.parametrize("script", sorted(SCRIPTS))
def test_no_script_goes_by_file_times(script):
    with open(os.path.join(TOOLS, script), encoding="utf-8") as f:
        code = "\n".join(ln for ln in f.read().splitlines() if not ln.lstrip().startswith("#"))
    assert " -nt " not in code and '. "$SRC/selstamp.sh"' in code
    assert code.index("sel_unstamp") < code.index("sel_stamped")


def test_the_spike3_card_carries_the_menus_stamp():
    with open(os.path.join(TOOLS, "spike3_emu", "mks3multi.py"), encoding="utf-8") as f:
        assert '("menu.stamp", (0o644, False))' in f.read()
