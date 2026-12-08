"""A directory entry's type, as a machine's kernel gives it (PAD-1976).

Rush's "Startup In Progress" picture is one of 19 album covers, picked at
random out of assets/lcd/GameLogos - but only among the entries whose d_type
is DT_REG. A card run reads the title through fuse2fs, which hands every entry
over as DT_UNKNOWN, so the game counted no covers and fell back to
GameLogo.png (the 1974 cover) on every boot.

hwshim's readdir hooks now give a DT_UNKNOWN entry its real type from a
no-follow stat beside it. This compiles the REAL dt_fill() out of hwshim.c
against a fake libc and checks what is worth failing on:

  * AN UNKNOWN TYPE IS FILLED from the stat: file 8, directory 4, symlink 10,
    through glibc 2.21's __fxstatat64 and through a newer glibc's fstatat64.
  * A KNOWN TYPE IS NEVER TOUCHED (and costs no stat).
  * AN ENTRY THE STAT CANNOT SEE STAYS UNKNOWN, and errno is what it was.
  * EVERY HOOK USES THE LAYOUT MEASURED IN THE GUEST'S libc: readdir's d_type
    at +10 and d_name at +11, readdir64's at +18 and +19.
"""
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIM = os.path.join(ROOT, "tools", "spike2_emu", "hwshim.c")
CC = shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")

pytestmark = [
    pytest.mark.skipif(not os.path.isfile(SHIM), reason="rig not present"),
]

HARNESS = r"""
#include <stdio.h>
#include <string.h>
#define RTLD_NEXT ((void *)-1L)
static int fake_errno;
#define __errno_location() (&fake_errno)
static int new_glibc, stats;

static int fake_dirfd(void *d) { (void)d; return 7; }

static int mode_of(const char *name, void *buf)
{
    unsigned *st = buf;
    stats++;
    memset(buf, 0xee, 104);
    if (!strcmp(name, "cover.png")) st[4] = 0100664;
    else if (!strcmp(name, "GameLogos")) st[4] = 040755;
    else if (!strcmp(name, "link")) st[4] = 0120777;
    else { fake_errno = 2; return -1; }
    return 0;
}

static int fake_fxstatat64(int ver, int fd, const char *name, void *buf, int fl)
{
    if (ver != 3 || fd != 7 || fl != 0x100) { fake_errno = 22; return -1; }
    return mode_of(name, buf);
}

static int fake_fstatat64(int fd, const char *name, void *buf, int fl)
{
    if (fd != 7 || fl != 0x100) { fake_errno = 22; return -1; }
    return mode_of(name, buf);
}

static void *dlsym(void *h, const char *s)
{
    (void)h;
    if (!strcmp(s, "dirfd")) return (void *)fake_dirfd;
    if (!strcmp(s, "__fxstatat64")) return new_glibc ? 0 : (void *)fake_fxstatat64;
    if (!strcmp(s, "fstatat64")) return (void *)fake_fstatat64;
    return 0;
}

%s

int main(int argc, char **argv)
{
    static const char *names[] = { "cover.png", "GameLogos", "link", "gone" };
    unsigned i;
    unsigned char t;
    new_glibc = argc > 1 && !strcmp(argv[1], "new");
    for (i = 0; i < 4; i++) {
        t = 0;
        fake_errno = 1234;
        dt_fill((void *)1, &t, names[i]);
        printf("%%s %%u %%d\n", names[i], t, fake_errno);
    }
    stats = 0;
    t = 8;
    dt_fill((void *)1, &t, "GameLogos");
    printf("known %%u %%d\n", t, stats);
    return 0;
}
"""


def _src():
    return open(SHIM, encoding="utf-8", errors="replace").read()


def _extract(name):
    src = _src()
    m = re.search(r"^static [^\n]*\b%s\([^;{]*\)\s*\{" % re.escape(name), src, re.M)
    assert m, "%s not found in hwshim.c - did it get renamed?" % name
    depth, j = 0, src.index("{", m.start())
    while j < len(src):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[m.start():j + 1]
        j += 1
    raise AssertionError("unbalanced braces reading %s" % name)


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    if not CC:
        pytest.skip("no C compiler on this host")
    d = tmp_path_factory.mktemp("dtfill")
    src = d / "dtfill.c"
    src.write_text(HARNESS % _extract("dt_fill"), encoding="utf-8")
    out = d / ("dtfill.exe" if os.name == "nt" else "dtfill")
    r = subprocess.run([CC, "-O1", "-Wall", "-o", str(out), str(src)],
                       capture_output=True, text=True)
    assert r.returncode == 0, "dt_fill did not compile:\n" + r.stderr
    got = {}
    for which in ("old", "new"):
        r = subprocess.run([str(out), which], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        got[which] = {ln.split()[0]: [int(x) for x in ln.split()[1:]]
                      for ln in r.stdout.splitlines() if ln.strip()}
    return got


@pytest.mark.parametrize("which", ["old", "new"])
def test_an_unknown_type_is_filled_from_the_stat(runs, which):
    got = runs[which]
    assert got["cover.png"][0] == 8      # DT_REG: what Rush counts
    assert got["GameLogos"][0] == 4      # DT_DIR
    assert got["link"][0] == 10          # DT_LNK, not what it points at


@pytest.mark.parametrize("which", ["old", "new"])
def test_errno_is_kept(runs, which):
    for name in ("cover.png", "GameLogos", "link", "gone"):
        assert runs[which][name][1] == 1234, name


@pytest.mark.parametrize("which", ["old", "new"])
def test_an_entry_the_stat_cannot_see_stays_unknown(runs, which):
    assert runs[which]["gone"][0] == 0


@pytest.mark.parametrize("which", ["old", "new"])
def test_a_known_type_is_never_touched(runs, which):
    assert runs[which]["known"] == [8, 0]


def test_every_hook_uses_the_measured_layout():
    src = _src()
    for sym, t, n in (("readdir", 10, 11), ("readdir64", 18, 19)):
        m = re.search(r'__asm__\("%s"\);\n[^{]*\{(.*?)\n\}' % sym, src, re.S)
        assert m, "no %s hook in hwshim.c" % sym
        assert "dt_fill(d, e + %d, (const char *)e + %d)" % (t, n) in m.group(1), sym
        m = re.search(r'__asm__\("%s_r"\);\n[^{]*\{(.*?)\n\}' % sym, src, re.S)
        assert m, "no %s_r hook in hwshim.c" % sym
        assert ("(unsigned char *)*res + %d, (const char *)*res + %d" % (t, n)
                in m.group(1)), sym + "_r"


def test_the_node_firmware_scan_reads_the_whole_name():
    body = _extract("nb_fw_title")
    assert "nm = (const char *)e + 11;" in body
    assert "e + 19" not in body
