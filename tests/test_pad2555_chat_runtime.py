"""PAD-2555: the machine's reader of the app's vote (pad_mode_runtime.c "chat's vote"), lifted verbatim and run on the
host. Drawing it and doing what won are proven on the emulator."""
import json
import pathlib
import random

import pytest

from pinball_decryptor.core import twitch_votes as TV
from tests import test_spike2_mode_roster as R

RUNTIME = pathlib.Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "modes" / "sdk" / "pad_mode_runtime.c"

MAIN = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
@FNS@
static int rd(const char *s, unsigned n, struct ct_set *o, unsigned *chat)
{
    char *c = malloc(n ? n : 1);            /* ends where its bytes do: a read past the end is caught */
    int r;
    memcpy(c, s, n);
    r = ct_read(c, n, o, chat);
    free(c);
    return r;
}
int main(int argc, char **argv)
{
    static const char odd[] = "[]\x7b\x7d\",:\\09-u";
    struct ct_set o;
    unsigned chat, i, k, n, bad = 0, taken = 0;
    char b[4096];
    FILE *f = fopen(argv[1], "rb");
    while (fgets(b, sizeof b, f)) {
        n = (unsigned)strcspn(b, "\n");
        if (!rd(b, n, &o, &chat)) { printf("refused\n"); continue; }
        printf("%u|%s|%u|%u|%u|%s|%d|%u", o.id, o.state, o.left, o.votes, o.win, o.act, o.want, chat);
        for (k = 0; k < o.n; k++) printf("|%s=%u", o.opt[k], o.v[k]);
        printf("\n");
    }
    rewind(f);
    fgets(b, sizeof b, f);
    n = (unsigned)strcspn(b, "\n");
    for (i = 0; i < 200000; i++) {
        char c[4096];
        unsigned m = n - (unsigned)rand() % 3u;
        memcpy(c, b, n);
        for (k = (unsigned)rand() % 4u; k; k--) c[(unsigned)rand() % n] = rand() & 1 ? odd[(unsigned)rand() % (sizeof odd - 1)] : (char)rand();
        if (rd(c, m, &o, &chat)) taken++;
        if (o.n > 4 || !memchr(o.act, 0, sizeof o.act) || !memchr(o.state, 0, sizeof o.state)) bad++;
        for (k = 0; k < 4; k++) if (!memchr(o.opt[k], 0, CT_NAME)) bad++;
    }
    printf("fuzz %u %d\n", bad, taken > 0 && taken < 200000);
    return 0;
}
"""


def answers():
    """What core/twitch_votes.py really says over two votes, as the machine gets it."""
    now = [0.0]
    r = TV.Rounds(lambda: {"seconds": 15, "gap": 30, "choices": 4, "ticks": {}, "auto": True, "open": True}, clock=lambda: now[0],
                  rng=random.Random(2))
    can = [["mode 0", 'Zoë\'s "BIG" \\ RUSH'], ["mode 63", "W" * 60], ["award points", ""], ["handicap flippers", ""]]
    doc = {"game": "G", "in_play": True, "busy": False}
    out = [r.machine("m", doc)]
    out.append(r.machine("m", dict(doc, can=can)))
    for i in range(120):
        now[0] += 1
        r.vote(i, i % 3 + 1)
        out.append(r.machine("m", doc))
    return out


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    src = RUNTIME.read_text(encoding="utf-8")
    i = src.index("struct ct_set {")
    fns = "\n".join(["#define CT_NAME 40", src[i:src.index("};", i) + 2]] + [R._lift(src, sig) for sig in (
        "static int str_eq(const char *a, const char *b)",
        "static const char *nm_ws(const char *p, const char *end)",
        "static const char *nm_str(const char *p, const char *end, char *out, unsigned cap)",
        "static const char *nm_skip(const char *p, const char *end)",
        "static const char *ct_num(const char *p, const char *end, unsigned *v)",
        "static const char *ct_opts(const char *p, const char *end, struct ct_set *o)",
        "static int ct_read(const char *body, unsigned len, struct ct_set *o, unsigned *chat)")])
    d = tmp_path_factory.mktemp("chat")
    ours = answers()
    first = next(a for a in ours if a["state"] == "open")
    lines = [json.dumps(a, ensure_ascii=False, separators=(",", ":")) for a in [first] + ours]
    lines += ['{"rev":3,"names":["A"],"chat":1}', '{"id":0,"state":"off"}', '{"id":1,"opts":[["A",1],["B",2],["C",3],["D",4],["E",5]]}',
              '{"id":-1}', '{"id":99999999999}', '[]', '{"id":1,"win":3,"state":"won","opts":[["A",1]]}']
    (d / "in.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    out = R._host_run(d, MAIN.replace("@FNS@", fns), flags=("-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=undefined"),
                      args=[str(d / "in.txt")])
    return ours, out.splitlines()


def test_the_apps_own_answers_are_read(ran):
    ours, out = ran
    assert {a["state"] for a in ours} >= {"idle", "open", "won"} and any("do" in a for a in ours)
    for a, line in zip(ours, out[1:]):
        want = [a["id"], a["state"], a.get("left", 0), a.get("votes", 0), a.get("win", 0), a.get("do", ""), a.get("want", 0), 0]
        assert line == "|".join([str(w) for w in want] + ["%s=%d" % (n, v) for n, v in a.get("opts", [])])


def test_other_answers(ran):
    ours, out = ran
    rest = out[1 + len(ours):]
    assert rest[0] == "0||0|0|0||0|1"                       # a live event's answer: names, and that votes are on
    assert rest[1] == "0|off|0|0|0||0|0"
    assert rest[2:6] == ["refused"] * 4
    assert rest[6] == "1|won|0|0|0||0|0|A=1"                # a winner that is not there is none


def test_a_damaged_answer_never_reads_past_its_end(ran):
    assert ran[1][-1] == "fuzz 0 1"


def test_the_longest_answer_fits_what_the_machine_takes():
    longest = {"id": 2 ** 31 - 1, "state": "open", "left": 120, "votes": TV.MOST_VOTERS,
               "opts": [["Ü" * TV.NAME_CHARS, TV.MOST_VOTERS]] * 4, "want": 1}
    assert len(json.dumps(longest, ensure_ascii=False).encode()) < 1200                 # ct_resp is 2048 with the headers
