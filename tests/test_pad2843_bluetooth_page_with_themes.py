"""PAD-2843: the Bluetooth headphones page on a card that also has themes or picture settings.

The plugin's menu.so is preloaded to the right of PAD's mode.so and draws its page in its own eglSwapBuffers, and only
when the game itself calls it. PAD's hooks of the game's eglSwapBuffers slot called libEGL by name, so with themes on
the card the page was never drawn and the row looked frozen. They now call on to the first definition in load order
(scope_first); that function is lifted here and run with real preloads."""
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "pad_mode_runtime.c"
SRC = RUNTIME.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def _body(head):
    at = SRC.index(head)
    return SRC[at:SRC.index("\n}\n", at) + 3]


def test_every_hook_of_the_frame_asks_for_the_first_definition():
    """One left on libEGL by name is enough to hide the page."""
    assert "scope_first(PIC_SYMS[k]" in _body("static void pic_arm(void)\n{")
    assert "scope_first(SCNV_SYMS[k]" in _body("static void scnv_arm(void)\n{")
    assert "scope_first(sym, lib" in _body("static void *hl_slot(const char *sym, const char *lib, void *wrap)\n{")
    assert 'scope_first("eglSwapBuffers"' in SRC
    assert not re.search(r'dlsym\([^;]*"eglSwapBuffers"', SRC)


@pytest.mark.parametrize("hook, onward", [("pic_watch_swap", "pic_real_swap"), ("pic_swap", "pic_real_swap"),
                                          ("scnv_swap", "scnv_real_swap"), ("hl_swap", "hl_next_swap"),
                                          ("gfx_swap", "gfx_next")])
def test_every_hook_of_the_frame_ends_in_the_call_on(hook, onward):
    """The plugin draws only for the game, so a hook must leave the game as the caller: the last thing it does."""
    at = re.search(r"static unsigned %s\(void \*dpy, void \*surf\)\n\{" % hook, SRC).start()
    assert SRC[at:SRC.index("\n}\n", at)].rstrip().endswith("return %s(dpy, surf);" % onward)


LIB = 'const char *eglSwapBuffers(void) { return "%s"; }\n'
MODE = """
typedef unsigned long pm_addr;
extern void *dlopen(const char *, int);
extern void *dlsym(void *, const char *);
#define PIC_RTLD_NOW 2
#define PIC_RTLD_NOLOAD 4
%s
const char *eglSwapBuffers(void) { return "mode"; }
const char *ask(const char *lib)
{
    const char *how, *(*f)(void) = (const char *(*)(void))scope_first("eglSwapBuffers", lib, &how);
    return f ? f() : "none";
}
"""
GAME = """
#include <stdio.h>
#include <dlfcn.h>
extern const char *eglSwapBuffers(void);
int main(int n, char **v)
{
    const char *(*ask)(const char *) = (const char *(*)(const char *))dlsym(RTLD_DEFAULT, "ask");
    if (n > 9) puts(eglSwapBuffers());
    puts(ask(v[1]));
    return 0;
}
"""


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    if not sys.platform.startswith("linux") or not shutil.which("gcc"):
        pytest.skip("needs Linux with gcc")
    d = tmp_path_factory.mktemp("scope")
    section = SRC[SRC.index("struct scope_phdr {"):SRC.index("static const char *const PIC_FILES[]")]

    def cc(out, text, *flags):
        (d / (out + ".c")).write_text(text)
        subprocess.run(["gcc", "-w", "-o", str(d / out), str(d / (out + ".c")), *flags], check=True)

    cc("libegl.so", LIB % "library", "-shared", "-fPIC")
    for name in ("left", "right"):
        cc(name + ".so", LIB % name, "-shared", "-fPIC")
    # needs the library but has no eglSwapBuffers of its own: must not be taken for a definition
    cc("other.so", "extern const char *eglSwapBuffers(void); const char *o(void) { return eglSwapBuffers(); }",
       "-shared", "-fPIC", str(d / "libegl.so"))
    cc("mode.so", MODE % section, "-shared", "-fPIC", "-ldl")
    cc("game", GAME, str(d / "libegl.so"), "-ldl")
    return d


@pytest.mark.parametrize("preload, want", [
    (["mode.so"], "library"),
    (["mode.so", "right.so"], "right"),                      # the Bluetooth plugin's place
    (["left.so", "mode.so"], "left"),                        # the boot menu's hold ring's place
    (["left.so", "mode.so", "right.so"], "left"),
    (["other.so", "mode.so", "right.so"], "right"),
])
def test_the_lookup_finds_what_the_game_would_have_called(built, preload, want):
    env = dict(os.environ, LD_PRELOAD=":".join(str(built / p) for p in preload))
    out = subprocess.run([str(built / "game"), str(built / "libegl.so")], env=env, capture_output=True, text=True,
                         timeout=30)
    assert out.stdout.strip() == want, out.stderr
