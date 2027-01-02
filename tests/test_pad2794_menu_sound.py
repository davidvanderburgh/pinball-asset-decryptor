"""PAD-2794: music and move / select sounds in the boot menu of a Spike 1 or Chicago Gaming multi-boot card."""
import os
import shutil
import subprocess
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(REPO, "pinball_decryptor", "core", "video_mode", "engine")
needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="needs gcc on Linux")

# ------------------------------------------------------------------- the player inside the game's program (pb_sound.h)
PLAYER = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "vm_dots.h"
#include "vm_total.h"
#include "vm_words.h"
#include "pb_menu.h"
#include "pb_sound.h"
#define RATE 44100
static uint8_t *wav(int level, int frames, int ch, int rate, int bits, uint32_t *size)
{
    uint32_t data = frames * ch * 2, v; uint16_t h;
    uint8_t *b = calloc(1, 54 + data); int i;
    memcpy(b, "RIFF", 4); v = 46 + data; memcpy(b + 4, &v, 4); memcpy(b + 8, "WAVELIST", 8);
    v = 2; memcpy(b + 16, &v, 4);                                   /* a chunk before the sound's own */
    memcpy(b + 22, "fmt ", 4); v = 16; memcpy(b + 26, &v, 4);
    h = 1; memcpy(b + 30, &h, 2); h = ch; memcpy(b + 32, &h, 2); v = rate; memcpy(b + 34, &v, 4);
    h = bits; memcpy(b + 44, &h, 2);
    memcpy(b + 46, "data", 4); memcpy(b + 50, &data, 4);
    for (i = 0; i < frames * ch; i++) ((int16_t *)(b + 54))[i] = level;
    *size = 54 + data;
    return b;
}
static int16_t out[2 * RATE * 10];
static pb_t m; static pbs_t s;
static int play(int ms) { int n = RATE / 1000 * ms, k; for (k = 0; k < n; k += 200) pbs_mix(&s, out + 2 * k, n - k < 200 ? n - k : 200, RATE); return 2 * (n - 1); }
static int clip(const char *name) { int i; for (i = 0; i < s.n; i++) if (!strcmp(s.clip[i].name, name)) return i; return -1; }
static void give(const char *name, int level, int frames, int rate)
{
    uint32_t n; uint8_t *b = wav(level, frames, 2, rate, 16, &n);
    assert(clip(name) >= 0 && pbs_wav(&s.clip[clip(name)], b, n));
}
static void fresh(void)
{
    static const char conf[] =
        "# a list\nvolume=100\nsoundtrack=song.wav\nsound_move=move.wav\nsound_confirm=go.wav\n"
        "image=stock|A|1||||\nimage=v1|B|2|||own.wav|ownpick.wav\nimage=v2|C|3|||own.wav|../go.wav\n";
    memset(&m, 0, sizeof m);
    pb_load(&m, conf, sizeof conf - 1);
    pbs_load(&s, &m, conf, sizeof conf - 1);
    assert(m.n == 3 && s.n == 5 && s.vol == 100);                   /* own.wav once; a path out of the folder never */
    assert(s.own[0] == -1 && s.own[1] == s.own[2] && s.own_confirm[1] >= 0 && s.own_confirm[2] == -1);
    s.gain = 65536;
    give("song.wav", 1000, RATE * 2, RATE); give("own.wav", 2000, RATE, RATE / 2);
    give("move.wav", 100, RATE / 10, RATE); give("go.wav", 300, RATE / 2, RATE); give("ownpick.wav", 500, RATE / 2, RATE);
}
int main(void)
{
    int e, i; uint32_t n, pos; int64_t t; uint8_t *b; pbs_clip c;
    fresh();
    pbs_show(&s, 0, 0, 0);
    e = play(5000);                                                 /* the soundtrack, round and round */
    for (i = 0; i <= e; i++) assert(out[i] == 1000);
    pbs_show(&s, 0, 1, 0);
    e = play(200);                                                  /* the move sound over it, once */
    assert(out[0] == 1100 && out[e] == 1000);
    pbs_show(&s, 0, 2, 0); play(50); pbs_show(&s, 0, 3, 0);         /* and never over itself */
    e = play(200);
    assert(out[0] == 1100 && out[e] == 1000);
    pos = s.v[PBS_TRACK].pos;
    pbs_show(&s, 1, 3, 0);                                          /* a version's own music instead, at its own rate */
    e = play(3000);
    assert(out[0] > 2500 && out[e] == 2000 && !s.v[PBS_TRACK].on);
    assert(s.v[PBS_TRACK].pos - pos <= RATE * PBS_FADE_MS / 1000 + 1);
    for (i = 2; i <= e; i += 2) assert(out[i] <= out[i - 2] && out[i - 2] - out[i] < 8);           /* no click */
    pos = s.v[PBS_TRACK].pos;
    pbs_show(&s, 0, 3, 0);                                          /* back: the soundtrack goes on where it was */
    play(100);
    assert(s.v[PBS_TRACK].pos == (pos + 4400 + 0) % (RATE * 2));
    t = 1000;
    pbs_show(&s, 1, 3, 1);                                          /* chosen: its own confirm sound, the music gone */
    assert(!pbs_done(&s, t));
    play(400); assert(out[2 * 40000 / 4] == 500 && !pbs_done(&s, t + 400));
    play(200); assert(!pbs_done(&s, t + 600));
    play(100); assert(pbs_done(&s, t + 700));

    fresh();                                                        /* the menu's confirm sound where there is no own */
    pbs_show(&s, 2, 0, 0); play(50); pbs_show(&s, 2, 0, 1); play(300);
    assert(out[2 * 8820] == 300);

    fresh();                                                        /* no speakers: it starts all the same */
    pbs_show(&s, 0, 0, 1);
    assert(!pbs_done(&s, 5000) && !pbs_done(&s, 5400) && pbs_done(&s, 5500));

    fresh();                                                        /* loud sounds are held at the top, silence is 0 */
    for (i = 0; i < 2; i++) ((int16_t *)0, s.gain = i ? 0 : 65536 * 40), pbs_show(&s, 0, 0, 0), e = play(20), assert(out[e] == (i ? 0 : 32767));

    fresh();                                                        /* no sounds at all: silence, and no waiting */
    for (i = 0; i < s.n; i++) s.clip[i].pcm = 0;
    pbs_show(&s, 1, 5, 0); e = play(100); assert(!out[0] && !out[e]);
    pbs_show(&s, 1, 5, 1); play(200); assert(pbs_done(&s, 10));

    b = wav(7, 1000, 1, 48000, 16, &n); assert(pbs_wav(&c, b, n) && c.frames == 1000 && c.ch == 1);
    for (i = 0; i < (int)n; i++) {                                  /* a file cut short anywhere is read to its end at most */
        uint8_t *cut = malloc(i ? i : 1); memcpy(cut, b, i);
        if (pbs_wav(&c, cut, i)) assert(c.pcm + c.frames * 2 * c.ch <= cut + i);
        free(cut);
    }
    b = wav(7, 1000, 1, 48000, 24, &n); assert(!pbs_wav(&c, b, n));
    b = wav(7, 1000, 1, 4000, 16, &n); assert(!pbs_wav(&c, b, n));
    b = wav(7, 1000, 6, 48000, 16, &n); assert(!pbs_wav(&c, b, n));
    puts("ok");
    return 0;
}
"""


@needs_gcc
def test_the_menu_plays_its_sounds_as_the_other_makers_menus_do(tmp_path):
    src = tmp_path / "p.c"
    src.write_text(PLAYER, encoding="utf-8")
    exe = str(tmp_path / "p")
    r = subprocess.run(["gcc", "-g", "-O1", "-w", "-fsanitize=address,undefined", "-fno-sanitize-recover=undefined",
                        "-I", ENGINE, "-o", exe, str(src)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([exe], capture_output=True, text=True, env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"))
    assert r.returncode == 0 and r.stdout == "ok\n", r.stderr


# ------------------------------------------------------------------- the card (tools/spike2_emu/cardmulti.py)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_pad2524_card_update as T                                # noqa: E402
from test_pad2524_card_update import cards                          # noqa: E402,F401  (a fixture)

mounts = T.pytestmark


def wav(path, seconds, value=1000):
    import wave
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(44100)
        w.writeframes(value.to_bytes(2, "little") * int(2 * 44100 * seconds))
    return str(path)


def media(tmp_path, name, song, own=None, count=3):
    import json
    d = tmp_path / name
    d.mkdir()
    wav(d / "song.wav", song), wav(d / "move.wav", 0.1), wav(d / "go.wav", 0.5)
    images = [{} for _ in range(count)]
    if own:
        wav(d / "own.wav", own, 77)
        images[1] = {"music": "own.wav", "confirm": "go.wav"}
    (d / "media.json").write_text(json.dumps({"images": images, "soundtrack": "song.wav", "sound_move": "move.wav",
                                              "sound_confirm": "go.wav", "volume": 60}))
    return str(d)


def on_card(out):
    return {n.split("/")[-1]: v[0] for n, v in T.tree(out).items()
            if n.startswith("pad_boot/media/") and isinstance(v, tuple)}


@mounts
def test_the_sounds_go_on_and_stay_on(cards, tmp_path, capsys):             # noqa: F811
    out = str(tmp_path / "multi.img")
    first = media(tmp_path, "m1", 8, own=2)                                 # a song of 1.4 MB
    assert T.run("build", cards, out, "--media-dir", first) == 0
    had = on_card(out)
    assert set(had) == {"song.wav", "move.wav", "go.wav", "own.wav"} and len(had["song.wav"]) > T.c.MB
    assert had["song.wav"] == open(os.path.join(first, "song.wav"), "rb").read()
    conf = T.tree(out)["pad_boot/images.conf"][0].decode()
    assert "soundtrack=song.wav" in conf and "volume=60" in conf and "|own.wav|go.wav" in conf
    assert T.run("verify", cards, out) == 0
    rep = T.Bare().inspect(out, str(tmp_path / "back"))                     # opened in the app: they come back out
    assert rep["soundtrack"] == "song.wav" and rep["images"][1]["music"] == "own.wav"
    assert open(tmp_path / "back" / "song.wav", "rb").read() == had["song.wav"]
    assert T.run("inject", cards, out, "--titles", "X;Y;Z") == 0            # new words
    assert on_card(out) == had
    T.card(cards[2], T.game(b"C"))                                          # a changed game
    assert T.run("update", cards, out, "--media-dir", first) == 0             # the app sends the sounds with it
    assert on_card(out) == had and "soundtrack=song.wav" in T.tree(out)["pad_boot/images.conf"][0].decode()
    other = media(tmp_path, "m2", 3)                                        # other sounds: the old ones go
    assert T.run("update", cards, out, "--media-dir", other) == 0
    assert set(on_card(out)) == {"song.wav", "move.wav", "go.wav"} and T.run("verify", cards, out) == 0
    capsys.readouterr()
    assert T.run("update", cards[:2], out) == 0                             # another list: its sounds are given anew
    assert on_card(out) == {} and "pad_boot/media.json" not in T.tree(out) and T.run("verify", cards, out) == 0


@mounts
def test_sounds_that_do_not_fit_are_refused_by_name(cards, tmp_path, capsys):                   # noqa: F811
    out = str(tmp_path / "multi.img")
    assert T.run("build", cards, out) == 0
    before, big = T.tree(out), media(tmp_path, "m", 300)                    # 53 MB on a card of 64
    for cmd in ("inject", "update"):
        capsys.readouterr()
        assert T.run(cmd, cards, out, "--media-dir", big) == 2
        text = capsys.readouterr().out
        assert "the menu's sounds" in text and "horter music" in text and T.tree(out) == before


@mounts
def test_a_sound_that_is_missing_fails_the_check(cards, tmp_path, capsys):                       # noqa: F811
    out = str(tmp_path / "multi.img")
    assert T.run("build", cards, out, "--media-dir", media(tmp_path, "m", 1)) == 0
    with T.Bare().games(out, 0) as root:
        os.unlink(os.path.join(root, "pad_boot", "media", "song.wav"))
    capsys.readouterr()
    assert T.run("verify", cards, out) == 1 and "the menu's sound song.wav is not on the card" in capsys.readouterr().out


@mounts
def test_a_new_menu_brings_a_menu_program_that_plays_it(cards, tmp_path):                        # noqa: F811
    """A card built before PAD-2794 has a menu program without sound: changing its menu alone renews it"""
    class Shipped(T.Bare):
        def menu_files(self, pkgs, slugs):
            return {"first": b"GAME\n", "menu.so": b"old"}

        def programs(self):
            return {"menu.so": b"new"}
    out = str(tmp_path / "multi.img")
    assert T.run("build", cards, out, tool=Shipped) == 0
    assert T.run("inject", cards, out, "--titles", "X;Y;Z", tool=Shipped) == 0
    assert T.tree(out)["pad_boot/menu.so"][0] == b"new"
