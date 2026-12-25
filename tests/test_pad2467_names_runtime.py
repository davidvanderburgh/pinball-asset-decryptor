"""PAD-2467: the players' names on the machine (pad_mode_runtime.c "the players' names"): the app's answer read, the
WAVs, and the voice mixed into the game's sound. The pure parts are lifted verbatim and run on the host; the drawing
and the sockets are proven on the emulator."""
import json
import pathlib
import re

import pytest

from tests import test_spike2_mode_roster as R

ROOT = pathlib.Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "pad_mode_runtime.c"

MAIN = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define NM_NAME_MAX 100
#define NM_VOICE_MAX 48
#define NM_RATE 22050u
#define NM_SAMPLES (3u * NM_RATE)
@FNS@

/* a copy that ends where its bytes do, so a read past the end is caught */
static int rd(const char *s, unsigned n, struct nm_set *o)
{
    char *c = malloc(n ? n : 1);
    int r;
    memcpy(c, s, n);
    r = nm_read(c, n, o);
    free(c);
    return r;
}

static void show(const char *tag, const char *s)
{
    struct nm_set o;
    unsigned k;
    int r = rd(s, (unsigned)strlen(s), &o);
    if (!r) memset(&o, 0, sizeof o);        /* the runtime looks at a set only when it was taken */
    printf("%s %d %u", tag, r, o.rev);
    for (k = 0; k < 4; k++) printf("|%s", o.name[k]);
    for (k = 0; k < 4; k++) printf("|%s", o.show[k]);
    printf("|%s\n", o.voice);
}

static const char GOOD[] = "{\"rev\":7,\"names\":[\"Ann\",\"\",\"Zo\303\253 \\\"Z\\\"\"],\"show\":[\"Ann\",\"\",\"Zo\303\253\"],"
                           "\"voice\":\"/names/voice/7/\"}";

int main(int argc, char **argv)
{
    unsigned i, n, k, bad = 0, taken = 0, at, want;
    char b[4096];
    struct nm_set o;
    show("good", GOOD);
    show("extra", " { \"later\" : {\"a\":[1,{\"b\":\"}\"}],\"c\":null} , \"x\":-1.5e3, \"a key longer than any of ours\":true,"
                  "\"names\" : [ \"A\" , \"B\" ] , \"rev\" : 2147483647 } ");
    show("away", "{\"rev\":3,\"names\":[\"A\"],\"voice\":\"http://x/names/voice/3/\"}");
    show("away2", "{\"rev\":3,\"names\":[\"A\"],\"voice\":\"/names/voice/3/ HTTP\"}");
    show("norev", "{\"names\":[\"A\"]}");
    show("rev0", "{\"rev\":0,\"names\":[\"A\"]}");
    show("bigrev", "{\"rev\":2147483648,\"names\":[\"A\"]}");
    show("empty", "{\"rev\":4,\"names\":[\"\",\"\"]}");
    show("five", "{\"rev\":4,\"names\":[\"a\",\"b\",\"c\",\"d\",\"e\"]}");
    show("ctrl", "{\"rev\":4,\"names\":[\"a\tb\"]}");
    show("esc", "{\"rev\":4,\"names\":[\"a\\u0041\"]}");
    show("utf", "{\"rev\":4,\"names\":[\"a\303\"]}");
    show("html", "<html>no</html>");
    memset(b, 0, sizeof b);
    strcpy(b, "{\"rev\":4,\"names\":[\"");
    n = (unsigned)strlen(b);
    memset(b + n, 'x', 100);
    strcpy(b + n + 100, "\"]}");
    show("long", b);
    /* every cut of a good answer is refused, and no damage to one reads or writes past an end */
    for (i = 0; i < sizeof GOOD - 1; i++) bad += rd(GOOD, i, &o);
    printf("cuts %u\n", bad);
    srand(2467);
    for (i = 0; i < 300000; i++) {
        static const char odd[] = "{}[]\",:\\ 0\377\303\200\001";
        n = sizeof GOOD - 1;
        memcpy(b, GOOD, n);
        for (k = 1u + (unsigned)rand() % 4u; k--; )
            b[(unsigned)rand() % n] = rand() & 1 ? odd[(unsigned)rand() % (sizeof odd - 1)] : (char)rand();
        n -= (unsigned)rand() % 3u;
        if (rd(b, n, &o)) taken++;
        for (k = 0; k < 4; k++)
            if (!memchr(o.name[k], 0, NM_NAME_MAX) || !memchr(o.show[k], 0, NM_NAME_MAX)) printf("unended\n");
        if (!memchr(o.voice, 0, NM_VOICE_MAX)) printf("unended\n");
    }
    printf("fuzz %d\n", taken > 0 && taken < 300000);

    /* the HTTP side: where the body is and when all of it is here */
#define A(s) (printf("whole %d", nm_whole(s, (unsigned)strlen(s), 1536)), at = nm_body(s, (unsigned)strlen(s), &want), \
              printf(" %u %d\n", at, (int)want))
    A("HTTP/1.1 20");
    A("HTTP/1.1 204");
    A("HTTP/1.1 500");
    A("HTTP/1.1 200");
    A("HTTP/1.1 200 OK\r\nDate: x\r\n");
    A("HTTP/1.1 200 OK\r\nDate: x\r\n\r\n");
    A("HTTP/1.1 200 OK\r\nCONTENT-length:  5\r\n\r\nabcd");
    A("HTTP/1.1 200 OK\r\ncontent-length: 5\r\n\r\nabcde");
    A("HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n");
    A("HTTP/1.1 200 OK\r\nContent-Length: 99999999999\r\n\r\nab");

    /* the voice */
    {
        static unsigned char w[200044];
        static short v[1000], in[20000], out[20000], again[20000];
        FILE *f;
        unsigned rates[] = {8000, 22050, 44100, 48000, 96000, 192000};
        for (i = 1; i < (unsigned)argc; i++) {
            f = fopen(argv[i], "rb");
            n = (unsigned)fread(w, 1, sizeof w, f);
            fclose(f);
            at = 0;
            k = nm_wave(w, n, &at);
            printf("wave %u %u", k, k ? at : 0);
            for (k = 0, bad = 0; k < 3000; k++) {        /* cut and damaged */
                unsigned len = (unsigned)rand() % 64u, samples;
                unsigned char *c = malloc(len + 1);
                memcpy(c, w, len);
                if (len) c[(unsigned)rand() % len] = (unsigned char)rand();
                samples = nm_wave(c, len, &at);
                if (samples && at + samples * 2 > len) bad++;
                free(c);
            }
            printf(" %u\n", bad);
        }
        for (i = 0; i < 1000; i++) v[i] = 20000;
        for (i = 0; i < 20000; i++) in[i] = i & 1 ? -10000 : 10000;
        for (k = 0; k < 6; k++) printf("frames %u %u\n", rates[k], nm_frames(22050, rates[k]));
        nm_blend(out, in, 10000, 2, 48000, v, 1000, 0);
        printf("blend %d %d %d %d\n", out[0], out[1], out[2 * 2100], out[2 * 2100 + 1]);
        n = nm_frames(1000, 48000);
        printf("after %d %d %d\n", out[2 * (n + 1)], out[2 * (n + 7300)], out[2 * 9999 + 1]);
        /* the same from any place in it */
        memset(again, 0, sizeof again);
        for (i = 0; i < 10000; i += k) {
            k = 1u + (unsigned)rand() % 700u;
            if (k > 10000 - i) k = 10000 - i;
            nm_blend(again + 2 * i, in + 2 * i, k, 2, 48000, v, 1000, i);
        }
        printf("pieces %d\n", memcmp(again, out, sizeof out));
        for (i = 0; i < 20000; i++) in[i] = 32767;
        for (i = 0; i < 1000; i++) v[i] = 32767;
        nm_blend(out, in, 4000, 4, 48000, v, 1000, 0);
        printf("loud %d %d\n", out[4 * 100], out[4 * 2399 + 2]);
    }
    return 0;
}
"""


def _wav(path, rate=22050, channels=1, n=2205):
    import wave
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x10\x20" * n * channels)
    return str(path)


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    src = RUNTIME.read_text(encoding="utf-8")
    i = src.index("struct nm_set {")
    fns = "\n".join([src[i:src.index("};", i) + 2]] + [R._lift(src, sig) for sig in (
        "static int str_eq(const char *a, const char *b)",
        "static int str_starts(const char *s, const char *prefix)\n{",
        "static const char *nm_ws(const char *p, const char *end)",
        "static const char *nm_str(const char *p, const char *end, char *out, unsigned cap)",
        "static const char *nm_skip(const char *p, const char *end)",
        "static const char *nm_list(const char *p, const char *end, char out[4][NM_NAME_MAX])",
        "static int nm_read(const char *body, unsigned len, struct nm_set *o)",
        "static unsigned nm_body(const char *resp, unsigned len, unsigned *want)",
        "static int nm_whole(const char *resp, unsigned len, unsigned cap)",
        "static unsigned nm_wave(const unsigned char *b, unsigned len, unsigned *at)",
        "static unsigned nm_frames(unsigned vn, unsigned rate)",
        "static void nm_blend(short *out, const short *in, unsigned frames, unsigned ch, unsigned rate, const short *v, "
        "unsigned vn,")])
    d = tmp_path_factory.mktemp("names")
    args = [_wav(d / "a.wav"), _wav(d / "rate.wav", rate=44100), _wav(d / "two.wav", channels=2),
            _wav(d / "long.wav", n=80000)]
    out = R._host_run(d, MAIN.replace("@FNS@", fns), flags=("-g", "-fsanitize=address,undefined",
                                                            "-fno-sanitize-recover=undefined"), args=args)
    assert out.rstrip().splitlines()[-1].startswith("loud "), out[-600:]
    return out.splitlines()


def _all(out, tag):
    return [l[len(tag) + 1:] for l in out if l.startswith(tag + " ")]


def test_the_apps_answer_is_read(run):
    assert _all(run, "good") == ['1 7|Ann||Zoë "Z"||Ann||Zoë||/names/voice/7/']
    assert _all(run, "extra") == ["1 2147483647|A|B|||||||"]


def test_the_apps_own_answer_is_read(run):
    """What player_names.py sends is inside what the reader takes: only \\" and \\\\ escaped, a short voice path."""
    from pinball_decryptor.core import player_names as PN
    b = PN.Book(speak=lambda names: [b"RIFF"] * 4)
    got = b.answer(b.type(['Zoë "Z" \\', "😀" * 24, "", "ÿ"]))
    text = json.dumps(got, ensure_ascii=False, separators=(",", ":"))
    assert "\\u" not in text and len(text.encode()) < 1536 - 300
    assert all(len(n.encode()) < 100 for n in got["names"] + got["show"]) and 0 < got["rev"] < 2 ** 31


def test_a_voice_somewhere_else_is_not_asked_for(run):
    assert _all(run, "away") == ["1 3|A||||||||"] == _all(run, "away2")


@pytest.mark.parametrize("tag", ["norev", "rev0", "bigrev", "empty", "five", "ctrl", "esc", "utf", "html", "long"])
def test_what_is_no_answer_holds_no_names(run, tag):
    assert _all(run, tag)[0].startswith("0 0|")


def test_a_damaged_answer_does_no_harm(run):
    assert _all(run, "cuts") == ["0"] and _all(run, "fuzz") == ["1"] and "unended" not in run


def test_only_an_answer_with_names_is_waited_for(run):
    """A server of the owner's own is done with after its status line or headers, as before."""
    assert [l.split()[0] for l in _all(run, "whole")] == ["0", "1", "1", "0", "0", "1", "0", "1", "1", "1"]
    assert _all(run, "whole")[6].split()[2] == "5"


def test_only_a_voice_of_the_agreed_kind_is_played(run):
    assert _all(run, "wave") == ["2205 44 0", "0 0 0", "0 0 0", "66150 44 0"]


def test_the_voice_over_the_games_sound(run):
    assert _all(run, "frames") == ["%d %d" % (r, r) for r in (8000, 22050, 44100, 48000, 96000, 192000)]
    first_l, first_r, mid_l, mid_r = map(int, _all(run, "blend")[0].split())
    assert (first_l, first_r) == (27500, 7500)                     # the game's sound whole, going down
    assert mid_l - mid_r in range(8800, 9200) and mid_l + mid_r == 2 * 17500 - (mid_l + mid_r) % 2 or \
        abs((mid_l + mid_r) // 2 - 17500) < 200                    # 45% of the game with the voice in the middle
    over, back, last = map(int, _all(run, "after")[0].split())
    assert 4400 < over < 4700 and back == 10000 and last == -10000
    assert _all(run, "pieces") == ["0"]
    loud, third = map(int, _all(run, "loud")[0].split())
    assert loud == 32767 and 14500 < third < 15400                 # never past the end; the voice in two channels only


def test_the_live_posts_ask_and_the_app_may_not_answer():
    src = RUNTIME.read_text(encoding="utf-8")
    send = R._lift(src, "static void live_send_step(void)")
    assert "X-PAD-Names: 1" in send and "nm_whole(" in send
    assert "nm_no_answer(lv.req_seq)" in R._lift(src, "static void live_post_done(const char *why)")
    assert re.search(r"int voice = nm_snd == .*\n\s*long r = voice \? nm_write\(", src)
    assert "X-PAD-Names" not in R._lift(src, "static void feed_send_step(void)")    # a report's answer is not read


def test_a_card_with_the_live_feed_has_the_letters(tmp_path):
    from pinball_decryptor.plugins.stern import captions as CAP, mode_write as MW
    import types
    r = types.SimpleNamespace(asset_files=None, lines=[])
    MW._names_font(r, str(tmp_path))
    MW._names_font(r, str(tmp_path))
    assert [n for n, _ in r.asset_files] == [CAP.FONT_NAME] and len(r.lines) == 1
    MW._captions_into(r, str(tmp_path), {}, 0) if CAP.cfg_text({}) is not None else None
    assert [n for n, _ in r.asset_files].count(CAP.FONT_NAME) == 1
