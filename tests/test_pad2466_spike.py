"""PAD-2466: what a Stern Spike 2 / Spike 3 machine asks the app for a high score's photo, and how it reads the answer:
the runtime's own functions, built and run against what core/champion_photos.py really says."""

import os
import re
import shutil
import subprocess
import sys
import urllib.parse

import pytest

from pinball_decryptor.core import champion_photos

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")

needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="the harness builds with gcc on Linux")

MAIN = r"""
int main(int argc, char **argv)
{
    static char b[4096], ids[8][13];
    char rev[16] = "", out[4096];
    int n, i;
    unsigned len;
    if (argc > 2) { ph_escape(out, (unsigned)atoi(argv[1]), argv[2]); puts(out); return 0; }
    len = (unsigned)fread(b, 1, sizeof b, stdin);
    n = ph_read(b, len, rev, sizeof rev, ids, 8);
    printf("%d %s\n", n, rev);
    for (i = 0; i < n; i++) puts(ids[i]);
    return 0;
}
"""


def _func(text, name):
    m = re.search(r"^static [^\n;=]*\b%s\([^;{]*\)\n\{.*?^\}" % name, text, re.S | re.M)
    assert m, name
    return m.group(0)


@pytest.fixture(scope="module")
def source():
    with open(RUNTIME, encoding="utf-8") as f:
        return f.read()


@pytest.fixture(scope="module")
def harness(source, tmp_path_factory):
    d = tmp_path_factory.mktemp("ph")
    (d / "h.c").write_text("#include <stdio.h>\n#include <stdlib.h>\n" + _func(source, "ph_escape") + "\n"
                           + _func(source, "ph_read") + MAIN, encoding="utf-8")
    exe = str(d / "h")
    subprocess.run(["gcc", "-O1", "-Wall", "-Werror", "-fsanitize=address,undefined", "-o", exe, str(d / "h.c")], check=True)
    return exe


def _read(exe, body):
    p = subprocess.run([exe], input=body, capture_output=True, timeout=30)
    assert p.returncode == 0, p.stderr
    head, *ids = p.stdout.decode().splitlines()
    return int(head.split()[0]), ids


@needs_gcc
def test_the_title_reaches_the_app_whole(harness):
    for title in ("Godzilla Premium/LE 1.17", "Dungeons & Dragons", "Pokémon + 100% #1?"):
        said = subprocess.run([harness, "400", title], capture_output=True, timeout=30).stdout.decode().strip()
        assert re.fullmatch(r"[A-Za-z0-9%._~-]+", said)
        assert urllib.parse.unquote(said) == title
    assert subprocess.run([harness, "6", "ab&&&"], capture_output=True, timeout=30).stdout.strip() == b"ab%26"


@needs_gcc
def test_the_apps_own_list_is_read(harness, tmp_path):
    store = champion_photos.Store(str(tmp_path / "photos"))
    assert _read(harness, store.listing("Godzilla")) == (0, [])
    image = pytest.importorskip("PIL.Image")
    face = tmp_path / "f.jpg"
    image.new("RGB", (600, 800), (40, 90, 160)).save(face)
    for n in range(2):
        store.add(face.read_bytes(), "Godzilla", "AB%d" % n, 1000 + n)
    count, ids = _read(harness, store.listing("Godzilla"))
    assert count == 2 and ids == [e["id"] for e in store.of("Godzilla")]


@needs_gcc
def test_anything_else_is_no_list(harness):
    one = b"0123456789ab"
    assert _read(harness, b"")[0] == _read(harness, b"<html>404</html>")[0] == _read(harness, b"PADPHOTOS1")[0] == -1
    assert _read(harness, b"PADPHOTOS1 7 3\n" + one + b"\n../../etc/pw\n" + one[:5] + b"\n") == (1, [one.decode()])
    assert _read(harness, b"PADPHOTOS1 7 99\n" + (one + b"\n") * 99)[0] == 8


def test_the_photos_are_asked_for_only_from_the_apps_own_phone_page(source):
    assert "/scores" in _func(source, "ph_arm")
    assert '"event\\":\\"high_score' in source and '&scores=' in source
