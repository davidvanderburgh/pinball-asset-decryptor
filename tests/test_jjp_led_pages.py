"""JJP5: the shared block keeps the last frame of EVERY LED page (PAD-1924).

The game cycles ~11 LED pages some 2,000 times a second.  Up to JJP3 the shim
kept one frame per board, so a reader saw whichever page came last.  JJP5 adds
``led_pages[board][page][64]`` and a counter per page, appended after the
JJP4 recording ring so every older offset stays put.

Two layers are covered: the Python reader (offsets, the magic gate, the UI's
fallback to gathering pages itself against an older shim) and, where gcc is
available (Linux), the real shim compiled and preloaded under a writer that
pushes pages at /dev/jjpled100 exactly as the game does.
"""

import importlib.util
import mmap
import os
import shutil
import subprocess
import sys
import tempfile
import types

import pytest

pytest.importorskip("tkinter")  # jjpsw imports tkinter at module load

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, "tools", "jjp_emu")
JJPSW = os.path.join(EMU, "jjpsw.py")


@pytest.fixture(scope="module")
def m():
    spec = importlib.util.spec_from_file_location("jjpsw_ledpages", JJPSW)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _scratch(m, path):
    class ScratchShm(m.SwitchShm):
        def __init__(self, p):
            f = os.open(p, os.O_RDWR | os.O_CREAT, 0o666)
            os.ftruncate(f, m.SHM_SIZE)
            self.map = mmap.mmap(f, m.SHM_SIZE)
            os.close(f)
    return ScratchShm(path)


@pytest.fixture
def shm(m):
    fd, path = tempfile.mkstemp()
    os.close(fd)
    s = _scratch(m, path)
    yield s
    s.map.close()
    os.unlink(path)


def _put_page(m, shm, board, page, payload, count=1):
    o = m.OFF_LED_PAGES + (board * m.LED_PAGES + page) * m.FRAME_LEN
    frame = bytes(payload).ljust(m.LED_PAYLOAD, b"\0") + bytes([m.LED_PAGE_FLAG | page])
    shm.map[o:o + m.FRAME_LEN] = frame
    c = m.OFF_LED_PAGE_COUNT + (board * m.LED_PAGES + page) * 4
    shm.map[c:c + 4] = count.to_bytes(4, "little")


def test_magic_is_jjp5_and_the_pages_are_appended(m):
    assert m.SHM_MAGIC == 0x4a4a5036                       # "JJP6" (PAD-1973 appended the LilyPad pages)
    # Appended AFTER the JJP4 recording ring: nothing a JJP4 reader knew moved.
    assert m.OFF_LED_PAGE_COUNT == m.jjpblock.OFF_REC_RING + m.jjpblock.REC_SLOTS * m.jjpblock.REC.size
    assert m.OFF_LED_PAGES == m.OFF_LED_PAGE_COUNT + m.BOARD_COUNT * m.LED_PAGES * 4
    assert m.OFF_LILY_PAGE_COUNT == m.OFF_LED_PAGES + m.BOARD_COUNT * m.LED_PAGES * m.FRAME_LEN
    assert m.SHM_SIZE == m.OFF_LILY_PAGES + m.UNIT_MAX * m.LILY_PAGES * m.FRAME_LEN
    assert m.LED_PAYLOAD == m.FRAME_LEN - 1
    assert m.LED_PAGE_FLAG == 0x80
    assert m.LED_PAGES >= 11                               # most a title uses


def test_led_pages_reads_every_written_page(m, shm):
    shm.map[0:4] = m.SHM_MAGIC.to_bytes(4, "little")
    for p in range(11):
        _put_page(m, shm, m.BOARD_LED, p, [p + 1, 0, 0x40])
    pages = shm.led_pages()
    assert sorted(pages) == [(m.BOARD_LED, 0x80 | p) for p in range(11)]
    assert pages[(m.BOARD_LED, 0x83)][:3] == bytes([4, 0, 0x40])
    assert all(len(v) == m.LED_PAYLOAD for v in pages.values())


def test_a_never_written_page_is_left_out(m, shm):
    shm.map[0:4] = m.SHM_MAGIC.to_bytes(4, "little")
    _put_page(m, shm, m.BOARD_LED, 2, [9], count=0)        # slot holds bytes, count 0
    _put_page(m, shm, m.BOARD_LED, 5, [7])
    assert list(shm.led_pages()) == [(m.BOARD_LED, 0x85)]


def test_an_older_block_reads_as_no_pages(m, shm):
    # A block made by a JJP3 shim has the old magic and no page region worth
    # trusting: the reader must say "nothing" so the UI gathers pages itself.
    shm.map[0:4] = (0x4a4a5033).to_bytes(4, "little")
    _put_page(m, shm, m.BOARD_LED, 1, [1])
    assert shm.led_pages() == {}


def test_accumulate_takes_all_pages_at_once_from_jjp4(m, shm):
    shm.map[0:4] = m.SHM_MAGIC.to_bytes(4, "little")
    for p in range(11):
        _put_page(m, shm, m.BOARD_LED, p, [p])
    stub = types.SimpleNamespace(shm=shm, _led_pages={}, _led_buf=b"")
    m.MatrixUI._accumulate_leds(stub)                      # ONE call
    assert len(stub._led_pages) == 11
    assert len(stub._led_buf) == 11 * m.LED_PAYLOAD
    # Concatenated in page order: page p's first byte at p * 63.
    assert [stub._led_buf[p * m.LED_PAYLOAD] for p in range(11)] == list(range(11))


def test_accumulate_still_gathers_against_an_older_shim(m, shm):
    o = m.OFF_OUT + m.BOARD_LED * m.FRAME_LEN
    off = m.OFF_OUT_CHANGES + m.BOARD_LED * 4
    shm.map[off:off + 4] = (1).to_bytes(4, "little")
    shm.map[o + m.FRAME_LEN - 1] = 0x81
    stub = types.SimpleNamespace(shm=shm, _led_pages={}, _led_buf=b"")
    m.MatrixUI._accumulate_leds(stub)
    assert (m.BOARD_LED, 0x81) in stub._led_pages


def test_status_and_watch_derive_the_layout_from_the_header():
    # status.sh used to hard-code the JJP1 layout and read the frame counters
    # 32 bytes early; both mirrors must parse jjpshm.h instead.
    status = open(os.path.join(EMU, "status.sh"), encoding="utf-8").read()
    watch = open(os.path.join(EMU, "watch.sh"), encoding="utf-8").read()
    assert "12 + 16 + 16" not in status
    assert "JJP_FRAME_LEN" in status and "JJP_BOARD_COUNT" in status
    assert "import jjpblock" in watch and "OFF_LED_PAGE_COUNT" in watch


def test_watch_zeroes_the_counters_and_pages_only(tmp_path):
    # watch.sh's counter reset, run on a block of 0xff: the frame counters and
    # (JJP5) the LED pages go to zero; in_frame and the JJP4 fields between
    # them (timing, unit rows, recording ring) are left as they were.
    import re
    import subprocess
    import sys
    sys.path.insert(0, EMU)
    import jjpblock as jb
    watch = open(os.path.join(EMU, "watch.sh"), encoding="utf-8").read()
    code = re.search(r"python3 - <<'PYEOF'.*?\n(.*?)\nPYEOF", watch, re.S).group(1)
    blk = tmp_path / "shm"
    blk.write_bytes(b"\xff" * jb.SHM_SIZE)
    env = dict(os.environ, JJPHERE=EMU, SHMDEV=str(blk))
    subprocess.run([sys.executable, "-c", code], env=env, check=True)
    got = blk.read_bytes()
    assert len(got) == jb.SHM_SIZE
    assert set(got[jb.OFF_OUT_CHANGES:jb.OFF_WRITE_COUNT + 4]) == {0}
    assert set(got[jb.OFF_LED_PAGE_COUNT:]) == {0}
    assert set(got[:jb.OFF_OUT_CHANGES]) == {0xff}                  # in_frame, out
    assert set(got[jb.OFF_WRITE_COUNT + 4:jb.OFF_LED_PAGE_COUNT]) == {0xff}


# --------------------------------------------------------------------------
# The real shim, compiled and preloaded (Linux with gcc only).
# --------------------------------------------------------------------------

WRITER = r"""
#include <fcntl.h>
#include <string.h>
#include <unistd.h>
int main(void)
{
    unsigned char f[64];
    int led = open("/dev/jjpled100", O_RDWR);
    int io = open("/dev/jjpio100", O_RDWR);
    int cab = open("/dev/jjpcab100", O_RDWR);
    if (led < 0 || io < 0 || cab < 0) return 2;
    for (int p = 0; p < 11; p++) {
        memset(f, 0, sizeof f);
        f[0] = (unsigned char)(p + 1); f[62] = 0x40; f[63] = (unsigned char)(0x80 | p);
        if (write(led, f, 64) != 64) return 3;
    }
    memset(f, 0, sizeof f); f[0] = 0x77; f[63] = 0x83;      /* page 3 again */
    if (write(led, f, 64) != 64) return 3;
    memset(f, 0, sizeof f); f[1] = 0x10; f[63] = 0x85;      /* IO: NOT a page */
    if (write(io, f, 64) != 64) return 3;
    memset(f, 0, sizeof f); f[0] = 0x2a; f[63] = 0x80 | 28;  /* CAB: a page */
    if (write(cab, f, 64) != 64) return 3;
    memset(f, 0, sizeof f); f[63] = 0x80 | 40;               /* past the slots */
    if (write(led, f, 64) != 64) return 3;
    return 0;
}
"""


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                    reason="needs Linux and gcc to build the shim")
def test_the_real_shim_keeps_every_page(m, tmp_path):
    so = tmp_path / "shim.so"
    w = tmp_path / "writer"
    src = tmp_path / "writer.c"
    src.write_text(WRITER)
    subprocess.run(["gcc", "-shared", "-fPIC", "-O2", "-std=gnu11", "-Wall",
                    "-Wextra", "-Werror", "-I", EMU, "-o", str(so),
                    os.path.join(EMU, "jjphwshim.c"), "-ldl", "-lrt"], check=True)
    subprocess.run(["gcc", "-O2", "-o", str(w), str(src)], check=True)
    name = f"/pad1924_test_{os.getpid()}"
    env = dict(os.environ, LD_PRELOAD=str(so), JJP_SHM_NAME=name)
    try:
        r = subprocess.run([str(w)], env=env)
        assert r.returncode == 0
        s = _scratch(m, "/dev/shm" + name)
        assert s.magic() == m.SHM_MAGIC
        pages = s.led_pages()
        cab = m.BOARDS["JJP_BOARD_CAB"]
        # PAD-1927: the cabinet board's pages are kept too (led_cab_realtime).
        assert sorted(pages) == [(m.BOARD_LED, 0x80 | p) for p in range(11)] + [(cab, 0x80 | 28)]
        assert pages[(cab, 0x80 | 28)][0] == 0x2a
        assert pages[(m.BOARD_LED, 0x83)][0] == 0x77        # the LAST write wins
        assert pages[(m.BOARD_LED, 0x84)][:1] == bytes([5])
        assert s.led_page_count(m.BOARD_LED, 3) == 2
        assert s.led_page_count(m.BOARD_LED, 4) == 1
        assert all(s.led_page_count(m.BOARD_IO, p) == 0 for p in range(m.LED_PAGES))
        # The old single-frame view still works: it holds the last LED write.
        assert bytes(s.out_frame(m.BOARD_LED))[63] == 0x80 | 40
        assert bytes(s.out_frame(m.BOARD_IO))[1] == 0x10
        s.map.close()
    finally:
        try:
            os.unlink("/dev/shm" + name)
        except OSError:
            pass
