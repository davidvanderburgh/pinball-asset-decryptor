"""PAD-2565: captions come up word by word, as the words are said."""
import json
import os
import random
import subprocess
import threading
import time
import wave

import numpy as np
import pytest

from pinball_decryptor.core import payloads
from pinball_decryptor.core import word_times as WT
from pinball_decryptor.core import captions as CC
from pinball_decryptor.plugins.stern import captions as CAP
from tests.test_pad1589_accessibility import ROOT, RUNTIME, _lift, _read


def _table(path, vocab=32):
    """Log chances for frames that say exactly the letter ids of *path*."""
    lp = np.full((len(path), vocab), -12.0, dtype=np.float32)
    lp[np.arange(len(path)), path] = -0.01
    return lp


def test_each_letter_is_placed_at_the_frame_it_is_said():
    a, b = [WT.LETTERS[c] for c in WT.letters("AT")]
    starts, fit = WT.place(_table([0, 0, a, a, 0, b, 0, 0]), [a, b])
    assert list(starts) == [2, 5] and fit > -0.1


def test_more_letters_than_frames_have_no_place():
    a, b = [WT.LETTERS[c] for c in WT.letters("AT")]
    starts, _fit = WT.place(_table([a, b]), [a, b, a, b, a, b])
    assert starts is None


def _wav(path, ms=500):
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", ""))
        w.writeframes(b"\1\0" * (16 * ms))
    return str(path)


def test_times_are_kept_by_the_sound_and_its_words(tmp_path, monkeypatch):
    monkeypatch.setattr(WT, "store_path", lambda: str(tmp_path / "word_times.json"))
    asked = []

    class Fake:
        def __init__(self, files, threads=2):
            pass

        def times(self, path, words):
            asked.append(" ".join(words))
            return [i * 100 for i in range(len(words))]

        def stop(self):
            pass
        close = stop
    monkeypatch.setattr(WT, "Helper", Fake)
    one, two = _wav(tmp_path / "a.wav"), _wav(tmp_path / "b.wav", 700)
    items = [(one, "Get the ball"), (two, "Shoot"), (one, "Get the ball")]
    assert WT.known(*items[0]) is None
    said = []
    assert WT.time_all(items, files=("l", "m"), progress=lambda n, of: said.append((n, of))) == [
        [0, 100, 200], [0], [0, 100, 200]]
    assert sorted(asked) == ["Get the ball", "Shoot"] and said[-1] == (2, 2)
    assert WT.time_all(items, files=("l", "m"))[1] == [0] and len(asked) == 2      # kept
    assert WT.known(one, "Get that ball") is None                                  # other words are timed again
    _wav(tmp_path / "a.wav", 900)
    assert WT.known(one, "Get the ball") is None                                   # and so is another recording


def test_captions_cfg_carries_the_times():
    rows = {"00000000000000a1": (900, "Hi there", [40, 380]), "00000000000000a2": (700, "Whole line", []),
            "00000000000000a3": (700, "Two words", [5])}
    assert CAP.cfg_text(rows) == ("00000000000000a1\t900,40,380\tHi there\n00000000000000a2\t700\tWhole line\n"
                                  "00000000000000a3\t700\tTwo words\n")


def test_times_that_do_not_fit_are_left_out_for_all(monkeypatch):
    rows = {"%016x" % i: (900, "Hi there", [40, 380]) for i in range(8)}
    monkeypatch.setattr(CC, "BYTES_MAX", 8 * 32)
    text = CAP.cfg_text(rows)
    assert text.count("\n") == 8 and "," not in text


def test_a_build_without_the_word_timer_keeps_whole_captions(tmp_path, monkeypatch):
    monkeypatch.setattr(WT, "known", lambda *a: None)

    def none(*a, **k):
        raise WT.WordTimesError("no model")
    monkeypatch.setattr(WT, "ensure", none)
    rows, said = {"00000000000000a1": (900, "Hi there")}, []
    got = CAP.timed(rows, {"00000000000000a1": _wav(tmp_path / "a.wav")}, lambda t, lvl="info": said.append((lvl, t)))
    assert got == rows and said[-1][0] == "warning" and "no model" in said[-1][1]


def test_the_model_is_pinned():
    assert payloads.HOST_PAYLOADS[WT.MODEL].sha256.startswith("cd5040c1")


def test_the_built_app_answers_the_helper_switch():
    assert "--word-times-worker" in _read(os.path.join(ROOT, "installer", "pyinstaller_entry.py"))


@pytest.mark.skipif(os.name == "nt", reason="needs a Linux C compiler")
def test_the_runtime_shows_each_word_when_it_is_said(tmp_path, monkeypatch):
    """The machine's own code: the words shown at a moment, the two lines they are on, and whole lines without times."""
    rt = _read(RUNTIME)
    head = [_lift(rt, h) for h in ("static int hexval(int c)", "static void str_copy(char *dst",
                                   "static uint64_t number(const char **p", "static int key_hex(const char *p, unsigned char out[8])\n{")]
    i = rt.index("struct cap_ent { unsigned char key[8];")
    data = rt[i:rt.index("static int cap_cmp(", i)]
    fns = [_lift(rt, h) for h in ("static int cap_cmp(", "static const struct cap_ent *cap_find(",
                                  "static int cap_parse(", "static int cap_wrap(", "static int cap_page(",
                                  "static int cap_times(", "static void cap_count(", "static int cap_step(")]
    import re
    defs = "\n".join(re.findall(r"^#define CAP_[A-Z_]+ .*$", rt, re.M))
    src = tmp_path / "t.c"
    src.write_text("""enum { CAP_LK_WORDS, CAP_LOOKS = 5 };
#include <stdio.h>
#include <stdint.h>
#include <string.h>
%s
%s
static float pm_gfx_text_width(int f, const char *t, float s) { (void)f; (void)s; return (float)strlen(t) * 10; }
%s
%s
int main(int c, char **v)
{
    static char raw[1 << 16]; FILE *f = fopen(v[1], "rb"); int k; unsigned long t;
    cap.look[CAP_LK_WORDS] = c > 2;                      /* a second argument: word by word */
    raw[fread(raw, 1, sizeof raw - 1, f)] = 0;
    printf("bad %%d\\n", cap_parse(raw));
    for (k = 0; k < cap.n; k++) {
        cap.e = &cap_ent[k];
        cap.lines = cap_wrap(cap.e->words, 0, 44, 100);
        cap.timed = cap_times(cap.e, cap.due);
        cap_count();
        printf("%%d timed %%d:", cap.lines, cap.timed);
        for (t = 0; t <= 600; t += 100) { cap_step(t); printf(" %%d/%%d", cap.shown, cap.page); }
        printf("\\n");
    }
    return 0;
}
""" % (defs, "\n".join(head), data, "\n".join(fns)), encoding="utf-8")
    rng = random.Random(2565)
    more = []
    for k in range(40):                                  # and the preview's own pages say the same as the machine's code
        words = ["x" * rng.randint(1, 12) for _ in range(rng.randint(1, 14))]
        more.append((" ".join(words), sorted(rng.randint(0, 60) * 10 for _ in words) if k % 3 else []))
    cfg = tmp_path / "captions.cfg"
    cfg.write_text(CAP.cfg_text({
        "00000000000000a1": (600, "aaaa bbbb cccc dddd eeee", [50, 100, 250, 300, 500]),
        "00000000000000a2": (600, "aaaa bbbb cccc dddd eeee", [])})
        + "00000000000000a3\t600,50\taaaa bbbb\n00000000000000a4\t600,90,20\taaaa bbbb\n"
        + CAP.cfg_text({"00000000000001%02x" % k: (600, w, t) for k, (w, t) in enumerate(more)}),
        encoding="utf-8", newline="\n")
    exe = str(tmp_path / "t")
    subprocess.run(["gcc", "-w", "-o", exe, str(src)], check=True)
    out = subprocess.run([exe, str(cfg), "on"], check=True, capture_output=True, text=True).stdout.split("\n")
    whole = subprocess.run([exe, str(cfg)], check=True, capture_output=True, text=True).stdout.split("\n")
    # CAPTION WORD BY WORD Off: every word at once, and the third line still comes when its first word is said
    assert whole[1] == "3 timed 5: 5/0 5/0 5/0 5/0 5/0 5/1 5/1" and whole[2] == out[2]
    assert out[0] == "bad 0"
    # two words a line: the third line's page comes with its first word, not before
    assert out[1] == "3 timed 5: 0/0 2/0 2/0 4/0 4/0 5/1 5/1"
    assert out[2] == "3 timed 0: 5/0 5/0 5/0 5/0 5/0 5/1 5/1"
    assert out[3].startswith("1 timed 0: 2/0") and out[4].startswith("1 timed 0: 2/0")   # a wrong count, going back
    monkeypatch.setattr(CAP, "WIDE", 100)
    monkeypatch.setattr(CAP, "_widths", lambda px: ({c: 10 for c in CAP.CHARS}, 44))
    for (words, times), line in zip(more, out[5:5 + len(more)], strict=True):
        pages, says = CAP.pages(words, 600, times), []
        for t in range(0, 601, 100):
            page = max([i for i, p in enumerate(pages) if p["at"] <= t] or [0])
            said = sum(at <= t for p in pages for l in p["lines"] for _w, at in l) if times else len(words.split())
            says.append("%d/%d" % (said, page))
        assert line == "%d timed %d: %s" % (sum(len(p["lines"]) for p in pages), len(times), " ".join(says))


def test_a_played_callout_goes_before_the_ones_in_sight(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(WT, "download_size", lambda: 0)
    kept, order, hold, begun = {}, [], threading.Event(), threading.Event()
    monkeypatch.setattr(WT, "known", lambda path, text: kept.get(path))
    monkeypatch.setattr(WT, "_key", lambda path, words: path)
    monkeypatch.setattr(WT, "_keep", kept.update)

    class Slow:
        def times(self, path, words):
            order.append(path)
            begun.set()
            hold.wait(5)
            return [len(order)] * len(words)

        def stop(self):
            hold.set()

        def close(self):
            order.append("closed")

    ahead = WT.Ahead(make=Slow)
    ahead.later([(n, "one two") for n in "abc"])
    assert begun.wait(5)
    got = []
    played = threading.Thread(target=lambda: got.append(ahead.ask("z", "hello")))
    played.start()
    while not ahead._asked:
        time.sleep(0.005)
    hold.set()
    played.join(5)
    end = time.time() + 5
    while "c" not in kept and time.time() < end:
        time.sleep(0.005)
    ahead.close()
    assert got == [[2]] and order == ["a", "z", "b", "c", "closed"]
    assert ahead.ask("new", "hello") == []                # closed: nothing starts again


def test_a_failed_timing_shows_the_caption_whole(monkeypatch):
    monkeypatch.setattr(WT, "download_size", lambda: 0)
    monkeypatch.setattr(WT, "known", lambda path, text: None)
    monkeypatch.setattr(WT, "_key", lambda path, words: path)

    def make():
        raise WT.WordTimesError("no helper")
    assert WT.Ahead(make=make).ask("a", "hello") == []
