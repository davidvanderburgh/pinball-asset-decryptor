"""PAD-2793: the Spike 3 boot menu plays its music, move and confirm sounds.

A Spike 3 cabinet's amplifier (a TAS57xx, I2C 0x1b) is in reset until the running
program raises its power pins on the cabinet chain and sets it up, so the menu does
that itself (codeselect s3amp.c), with the bytes two running games wrote. s3amp.c is
aarch64 machine code but plain Linux C: built natively here against a made-up bus
that keeps every write and every change of the pins, in order.
"""
import os
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from pinball_decryptor.webui import multiboot_core as mbc

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools")
SEL = os.path.join(ROOT, "spike2_emu", "codeselect")
S3 = os.path.join(ROOT, "spike3_emu")
sys.path[:0] = [p for p in (S3, os.path.join(ROOT, "spike2_emu"), os.path.join(ROOT, "bof_emu")) if p not in sys.path]

HARNESS = r"""
#define _GNU_SOURCE
#include <stdarg.h>
#include <time.h>
#include "s3amp.c"

static const char *how;
static int last_pins = -1, writes, refused;
unsigned char s3_chain_pins;
void sel_log(const char *f, ...) { va_list a; va_start(a, f); printf("log "); vprintf(f, a); puts(""); va_end(a); }
long long sel_now_ms(void)
{
    struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
}
int s3_chain_open(void) { if (!strcmp(how, "nospi")) { errno = ENOENT; return -1; } return open("/dev/null", O_RDWR); }
int s3_chain_send(int fd)
{
    (void)fd;
    if (s3_chain_pins != last_pins) { last_pins = s3_chain_pins; printf("pins %02x at %lld\n", last_pins, sel_now_ms()); }
    usleep(600);
    return 0;
}
int ioctl(int fd, unsigned long q, ...)
{
    va_list a; struct i2c_rdwr *d; int i;
    va_start(a, q); d = va_arg(a, void *); va_end(a); (void)fd;
    if (q != I2C_RDWR) return 0;
    if (d->msgs[0].addr == AMP && (!strcmp(how, "noamp") || (last_pins & 0x2c) != 0x2c)) { refused++; errno = ENXIO; return -1; }
    if (d->msgs[0].addr == HP && !strcmp(how, "nohp")) { errno = ENXIO; return -1; }
    if (d->nmsgs == 2) { d->msgs[1].buf[0] = 0x40; return 2; }
    if (!strcmp(how, "breaks") && ++writes > 20) { refused++; errno = EIO; return -1; }
    printf("%02x ", d->msgs[0].addr);
    for (i = 0; i < d->msgs[0].len; i++) printf("%02x", d->msgs[0].buf[i]);
    puts("");
    return 1;
}
int main(int argc, char **argv)
{
    how = argv[1];
    setvbuf(stdout, NULL, _IONBF, 0);
    if (!strcmp(how, "volume")) { for (int i = 2; i < argc; i++) { s3amp_volume(atoi(argv[i])); printf("vol %02x\n", A.vol); } return 0; }
    if (!strcmp(how, "never")) { printf("ready %d\n", s3amp_ready()); s3amp_unmute(); s3amp_mute(); s3amp_stop(); return 0; }
    if (getenv("NODES")) s3_chain_set(S3_PIN_NODES);     /* stubs_s3.c, for the flippers */
    s3amp_volume(50);
    s3amp_start();
    if (!strcmp(how, "quit")) { usleep(30000); s3amp_stop(); printf("pins %02x\n", s3_chain_pins); return 0; }
    printf("ready %d\n", s3amp_ready());
    if (!strcmp(how, "exit")) exit(2);
    puts("unmute"); s3amp_unmute(); s3amp_unmute();
    puts("mute"); s3amp_mute();
    puts("stop"); s3amp_stop(); s3amp_stop();
    printf("refused %d\n", refused);
    return 0;
}
"""

#: every write to the amplifier and the headphone chip, in order, as the two games made them, up to
#: the volume (the channels are muted before the master goes to 0 dB: the one change of order)
GAME = """
1b 1b00|1b 0405|1b 11b8|1b 1260|1b 13a0|1b 1448|1b 1a94|1b 1007|1b 1c07|1b 2000897772|1b 2100004203
1b 2501012345|1b 500f708010|1b 4600000000|1b 0ed1|1b 0830|1b 0930|1b 0a30|1b 058e|1b 07ff
1b 5b00800000ff01a467007e65ed00fe5b99ff819a13|1b 2b00800000ff03581a007cd0f300fca7e6ff832f0d
1b 2c00800000ff06ec420079b5e200f913beff864a1e|1b 2d00800000ff0ebf840073b8ae00f1407cff8c4752
1b 2e00800000ff20d1e200688ed800df2e1eff977128|1b 2f00800000ff4cace80054fc8600b35318ffab037a
1b 5800800000ffb4050f0035defa004bfaf1ffca2106|1b 59008000000055dec30003eafaffaa213dfffc1506
1b 5a00000a230000144600000a2300f98db8ff8649bc|1b 29007cd0ffff065e02007cd0ff00f98db8ff8649bc
1b 08ff|1b 09ff|1b 0aff|1b 0730
1b 5b00811faaff057b0100799ed600fa9356ff854fd8|1b 2a00a900b0ff280c0900508edf0093f9b1ffca6ab7
11 0331|11 0400|11 0600|11 0748|11 0800|11 0910|11 0a08|11 05fd|11 0267
""".replace("\n", "|").strip("|").split("|")


@pytest.fixture(scope="module")
def amp(tmp_path_factory):
    if not shutil.which("gcc") or not sys.platform.startswith("linux"):
        pytest.skip("needs a Linux C compiler")
    d = tmp_path_factory.mktemp("s3amp")
    (d / "h.c").write_text(HARNESS)
    subprocess.run(["gcc", "-std=gnu17", "-Wall", "-I" + SEL, "-o", str(d / "h"), str(d / "h.c"), "-lpthread"], check=True)

    def run(*args, rc=0, **more):
        env = dict(os.environ, **more, PADSELECT_I2C="/none/i2c" if args[0] == "nobus" else "/dev/null")
        r = subprocess.run([str(d / "h")] + list(args), env=env, capture_output=True, text=True, timeout=30)
        assert r.returncode == rc, r.stdout + r.stderr
        return r.stdout.splitlines()
    return run


def _writes(lines):
    return [ln for ln in lines if re.match(r"(1b|11) [0-9a-f]+$", ln)]


def _pins(lines):
    return [(ln.split()[1], int(ln.split()[3])) for ln in lines if re.match(r"pins \w+ at", ln)]


def test_the_amplifier_is_set_up_as_the_game_does(amp):
    out = amp("ok")
    up = out[:out.index("ready 0")]
    pins = _pins(up)
    assert [p for p, _ in pins] == ["08", "28", "2c"]
    assert pins[1][1] - pins[0][1] >= 9 and pins[2][1] - pins[1][1] >= 9
    assert _writes(up) == GAME
    # nothing reaches the chip before its pins are up (the made-up bus refuses it)
    assert out[-1] == "refused 0"


def test_it_is_heard_once_and_muted_before_it_stops(amp):
    out = amp("ok")
    a, b, c = out.index("unmute"), out.index("mute"), out.index("stop")
    assert _writes(out[a:b]) == ["1b 0860", "1b 0960", "1b 0a60"]
    assert _writes(out[b:c]) == ["1b 08ff", "1b 09ff", "1b 0aff"]
    assert _writes(out[c:]) == ["1b 0540"]
    assert [p for p, _ in _pins(out[c:])] == ["24", "20", "00"]


def test_the_node_boards_keep_their_power(amp):
    """Bit 0x40 is the flippers' and START's: the amplifier starting, failing or stopping leaves it alone."""
    out = amp("ok", NODES="1")
    assert [p for p, _ in _pins(out)] == ["48", "68", "6c", "64", "60", "40"]
    assert any("amp: playing (chain 0x6c, error register" in ln for ln in out)
    assert any("playing with the node boards' power off (chain 0x2c" in ln for ln in amp("ok"))
    for how in ("noamp", "breaks"):
        assert _pins(amp(how, NODES="1"))[-1][0] == "40"


def test_the_volume_is_the_games_own_scale(amp):
    got = [ln.split()[1] for ln in amp("volume", "0", "1", "50", "100", "250") if ln.startswith("vol ")]
    # 0 mutes; 50 is -24 dB; 100 is the game's own 63 of 63, and nothing goes above it
    assert got[0] == "ff" and got[2] == "60" and got[3] == got[4] == "2e"
    assert int(got[1], 16) > int(got[2], 16) > int(got[3], 16)


@pytest.mark.parametrize("how", ["noamp", "nobus", "nospi", "breaks"])
def test_no_amplifier_is_a_silent_menu(amp, how):
    out = amp(how)
    assert "ready -1" in out and any("the menu is silent" in ln for ln in out)
    assert not _writes(out[out.index("unmute"):])
    pins = _pins(out)
    assert not pins or pins[-1][0] == "00"


def test_no_headphone_chip_still_plays(amp):
    out = amp("nohp")
    assert "ready 0" in out and "1b 0860" in out


def test_an_error_exit_powers_it_down(amp):
    out = amp("exit", rc=2)
    assert _writes(out)[-1] == "1b 0540" and _pins(out)[-1][0] == "00"


def test_a_menu_that_ends_while_it_starts(amp):
    assert amp("quit")[-1] == "pins 00"


def test_a_card_without_sounds_leaves_it_alone(amp):
    assert amp("never") == ["ready -1"]
    src = open(os.path.join(SEL, "codeselect.c"), encoding="utf-8").read()
    assert "conf_has_sound(&c)) s3amp_start();" in src


def test_every_transfer_on_the_chain_carries_the_pins():
    """A button poll that sent zeros while the menu plays would switch the amplifier off."""
    src = open(os.path.join(SEL, "stubs_s3.c"), encoding="utf-8").read()
    assert src.count("SPI_IOC_MESSAGE_1,") == 1 and "0, 0, 0, 0, 0, 0, 0, s3_chain_now()" in src
    # the node power goes up before the first word on the node bus, and down after the last
    up, bus = src.index("s3_chain_set(S3_PIN_NODES)"), src.index("s->bus = s3bus_open")
    assert up < bus and src.index("s3bus_close(s->bus)") < src.index("s3_chain_clear(S3_PIN_NODES)")


def test_the_cards_hook_lets_the_menu_play():
    hook = open(os.path.join(SEL, "padselect_s3.sh"), encoding="utf-8").read()
    assert "--input hw --audio auto" in hook and "--audio none" not in hook


# ---- the builder and the tab ------------------------------------------------------------------------------------
def test_the_media_step_makes_the_sounds(tmp_path, monkeypatch):
    import mks3multi as mk
    ran = []
    monkeypatch.setitem(sys.modules, "selectmedia", SimpleNamespace(
        parse_index_spec=lambda spec, n, default: [default] * n, main=lambda argv: ran.append(argv) or 0))
    base = ["media", "--primary", "/a.raw", "--extra", "/b.raw", "--out", str(tmp_path / "m")]
    mk.main(base + ["--music", "0=/s/a.wav", "--soundtrack", "/s/menu.wav", "--sound-move", "auto",
                    "--sound-confirm", "/s/c.wav", "--sound-confirm", "1=auto", "--keep-sound", "music:1=/k/1.wav",
                    "--volume", "35"])
    a = ran[0]

    def vals(flag):
        return [a[i + 1] for i, x in enumerate(a) if x == flag]
    assert vals("--music") == ["0=/s/a.wav"] and vals("--soundtrack") == ["/s/menu.wav"]
    assert vals("--sound-move") == ["synth"] and vals("--sound-confirm") == ["/s/c.wav", "1=synth"]
    assert vals("--keep-sound") == ["music:1=/k/1.wav"] and vals("--volume") == ["35"]
    assert "--visual-only" not in a
    mk.main(base + ["--visual-only"])
    assert "--visual-only" in ran[1]
    with pytest.raises((mk.Refused, SystemExit)):
        if mk.main(base + ["--volume", "101"]):
            raise SystemExit(1)


def test_the_tab_offers_and_sends_them(tmp_path):
    song = tmp_path / "song.wav"
    song.write_bytes(b"RIFF")
    form = mbc.MultibootForm(images=[mbc.ImageRow(path="C:/x/a.raw", music=str(song)), mbc.ImageRow(path="C:/x/b.raw")],
                             out="C:/x/out.raw", platform="s3", soundtrack=str(song), sound_move="auto")
    args = mbc.prepare_args(form, "/m")
    assert mbc.S3.sound
    assert args[args.index("--soundtrack") + 1].endswith("song.wav")
    assert args[args.index("--music") + 1].startswith("0=") and args[args.index("--music") + 1].endswith("song.wav")
    assert args[args.index("--sound-move") + 1] == "auto"
    assert "--soundtrack" not in mbc.prepare_args(form, "/m", visual_only=True)


def test_the_words_fit_a_spike_3_menu(tmp_path):
    from tests.test_webui_multiboot import _add, _raw, _st
    from tests.webui_harness import web_app
    from pinball_decryptor.webui.multiboot_backend import backend_for
    assert "flipper" in mbc.footer_example(True, "")
    with web_app(tmp_path, mfr="stern") as w:
        for name in ("a_pro-1_59_0.Release.8G.sdcard.raw", "b_pro-1_59_0.Other.8G.sdcard.raw"):
            _add(w, _raw(tmp_path, name))
        w.call("multiboot.menu_settings")
        assert "With the box ticked" in _st(w)["md"]["sounds_note"]
        w.run(lambda: setattr(w.window._multiboot_panel, "_backend", backend_for("s3")))
        w.call("multiboot.menu_ok")
        w.call("multiboot.menu_settings")
        md = _st(w)["md"]
        for word in ("box", "flipper", "START", "stinger"):
            assert word not in md["sounds_note"]


def test_a_card_with_no_sound_does_not_say_sound_off():
    """PAD-2796: such a card leaves the amplifier alone, and the menu took that for a fault."""
    path = os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "codeselect", "codeselect.c")
    src = open(path, encoding="utf-8").read()
    assert 'if (conf_has_sound(&c)) s3amp_start();\n            else o.audio = "none";' in src
