"""PAD-2578: captions word by word on the makers beside Stern Spike 2 and 3: when each word is said goes in
captions.cfg, every runtime shows the words said so far, and Check the words plays them on every maker's page."""
import os
import subprocess
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
for p in (("tools", "jjp_emu"), ("tools", "spooky_emu", "modes"), ("tools", "spooky_emu", "modes", "proc")):
    sys.path.insert(0, os.path.join(ROOT, *p))
import mkjjpmodes as MJ      # noqa: E402
import mkspkmodes as M       # noqa: E402
import padcaptions as PC     # noqa: E402
from pinball_decryptor.core import captions, runtime, word_times  # noqa: E402
from pinball_decryptor.plugins import mode_access, title_store  # noqa: E402
from pinball_decryptor.plugins.stern import spike1_captions as SC  # noqa: E402
from tests.test_pad2489_captions import project  # noqa: E402,F401
from tests.test_pad2450_s1_page import needs_gcc  # noqa: E402

LINE = "voice/a.wav\t4000,200,600,1500,2500,3100\tone two three four five\n"


# ---- the file

def _timed(monkeypatch, times):
    monkeypatch.setattr(word_times, "known", lambda *_a: None)
    monkeypatch.setattr(runtime, "_on_ui_thread", lambda: False)        # a build is on a thread of its own
    monkeypatch.setattr(word_times, "download_size", lambda: 0)
    monkeypatch.setattr(word_times, "time_all", lambda items, **_k: [times(t) for _p, t in items])


def test_the_file_says_when_each_word_is_said(project, tmp_path, monkeypatch):      # noqa: F811
    _timed(monkeypatch, lambda text: [100 * i for i in range(len(text.split()))] if "ramp" in text else [])
    home = tmp_path / "modes"
    home.mkdir()
    assert captions.sync(project, str(home), {"captions": "on"}) == 2
    assert (home / "captions.cfg").read_text(encoding="utf-8").splitlines() == [
        "audio/voice/hello.wav\t1500\tHello there",                       # not known: the line shows whole
        "audio/voice/two.wav\t2000,0,100,200,300\tShoot the ramp, now!"]
    captions.sync(project, str(home), {"captions": "on"}, times=False)
    assert "," not in (home / "captions.cfg").read_text(encoding="utf-8").splitlines()[1].split("\t")[1]


def test_a_game_with_no_row_for_it_gets_the_apps_choice():
    jets = (title_store.store("spooky"), "jetsons-V004")
    assert MJ.caption_parts(jets[0].load_port(jets[1])) == ("words_built",)
    assert mode_access._word_times({"captions": "on"}, jets)
    assert not mode_access._word_times({"captions": "on whole"}, jets)
    # a machine with the row keeps the times: the operator may switch it on
    jjp = title_store.store("jjp")
    label = next(f[:-5] for f in sorted(os.listdir(jjp.ports_dir())) if f.endswith(".json")
                 and "words" in (MJ.caption_parts(jjp.load_port(f[:-5])) or ()))
    assert mode_access._word_times({"captions": "on whole"}, (jjp, label))


def test_every_title_with_captions_can_take_the_words_one_by_one():
    for key in captions.MODE_FILE_MAKERS + ("s1m",):
        store = title_store.store(key)
        for f in os.listdir(store.ports_dir()):
            parts = MJ.caption_parts(store.load_port(f[:-5])) if f.endswith(".json") else None
            assert parts is None or {"words", "words_built"} & set(parts), f


# ---- the runtime in Python (American Pinball, Dutch Pinball, Spooky's P-ROC games)

@pytest.fixture
def cap(tmp_path):
    def make(value="on"):
        (tmp_path / "captions.cfg").write_text(LINE, encoding="utf-8")
        c = PC.Captions()
        assert c.load(value, str(tmp_path))
        c.saved({"captions": "on"})
        c.say(c.find("x/voice/a.wav"), None, 10)
        return c, lambda at: c.page(c.now, lambda t: len(t) <= 9, 10 + at)
    return make


def test_python_words_come_as_they_are_said(cap):
    _c, page = cap()
    assert page(.1) is None                                             # nothing said yet: no box either
    assert page(.3) == (["one two", "three"], ["one", ""])              # the lines are broken whole, so none moves
    assert page(1.6) == (["one two", "three"], ["one two", "three"])
    assert page(2.6) == (["four five"], ["four"])                       # the page turns with its first word
    assert page(3.5)[1] == ["four five"]


def test_python_whole_lines_still_turn_with_the_words(cap):
    _c, page = cap("on whole")
    assert page(.1) is None and page(.3) == (["one two", "three"],) * 2 and page(2.6) == (["four five"],) * 2


@pytest.mark.parametrize("field", ["4000,200,600", "4000,200,600,500,2500,3100", "4000,a,b,c,d,e", "4000"])
def test_times_that_make_no_sense_show_the_line_whole(field):
    assert PC.times(field, "one two three four five") == ()
    assert SC._times(field, "one two three four five")[1] == ()


# ---- the C runtimes' shared part (Jersey Jack, Pinball Brothers, Alice's Adventures in Wonderland)

@needs_gcc
def test_c_says_the_same_as_python(tmp_path):
    src = tmp_path / "t.c"
    src.write_text(r'''
#include <stdio.h>
#include <string.h>
#include "cap_words.h"
int main(int argc, char **argv)
{
    unsigned due[CW_MAX]; int n = cw_times(argv[1], argv[2], due), i, k;
    char *line[64];
    printf("%d\n", n);
    for (i = 4; i < argc; i++) line[i - 4] = argv[i];
    if (n) for (k = 0; k <= 4000; k += 50) {
        int said, first = cw_page(line, argc - 4, due, n, k, &said), a = cw_cut(line[first], said);
        const char *two = first + 1 < argc - 4 ? line[first + 1] : "";
        int b = cw_cut(two, said - cw_words(line[first]));
        printf("%d|%.*s|%.*s\n", due[0] <= (unsigned)k, a, line[first], b, two);
    }
    return 0;
}
''', encoding="utf-8")
    exe = str(tmp_path / "t")
    subprocess.run(["gcc", "-Wall", "-Wextra", "-Werror", "-I", os.path.join(ROOT, "tools", "jjp_emu"), "-o", exe, str(src)],
                   check=True)

    def run(field, words, lines=("one two", "three", "four five")):
        return subprocess.run([exe, field, words, "-", *lines], check=True, capture_output=True, text=True).stdout.split("\n")
    field, words = LINE.split("\t")[1], LINE.split("\t")[2].strip()
    got = run(field, words)
    c = PC.Captions()
    c.look = {"words": 1}
    now = {"pages": None, "words": words, "secs": 4.0, "due": PC.times(field, words), "t0": 0, "shows": None}
    want = []
    for k in range(0, 4001, 50):
        p = c.page(now, lambda t: len(t) <= 9, k / 1000.0)
        said = (list(p[1]) + [""])[:2] if p else ["", ""]
        want.append("%d|%s|%s" % (p is not None, said[0], said[1]))
    assert got[0] == "5" and got[1:-1] == want
    for bad in ("4000", "4000,1,2", "4000,5,4,3,2,1", "4000,1,2,3,4,x", "4000,1,2,3,4,99999999999", ",1,2,3,4,5"):
        assert run(bad, words)[0] == "0", bad


@needs_gcc
def test_jersey_jack_reads_the_length_in_front_of_the_times(tmp_path):
    """Its own num() takes nothing after a number, so a caption with times came down as it went up."""
    with open(os.path.join(ROOT, "tools", "jjp_emu", "jjp_captions.c"), encoding="utf-8") as f:
        code = f.read()
    assert "ms = cap_ms(t1 + 1)" in code
    at = code.index("static int cap_ms(")
    src = tmp_path / "ms.c"
    src.write_text(code[at:code.index("\n}", at) + 3] + "#include <stdio.h>\nint main(int c, char **v)"
                   "{ for (int i = 1; i < c; i++) printf(\"%d \", cap_ms(v[i])); return 0; }\n")
    subprocess.run(["gcc", "-Wall", "-Werror", "-o", str(tmp_path / "ms"), str(src)], check=True)
    got = subprocess.run([str(tmp_path / "ms"), "2500", "5000,250,440", "x"], capture_output=True, text=True, check=True)
    assert got.stdout.split() == ["2500", "5000", "0"]


def test_the_c_runtimes_ask_nothing_of_a_newer_c_library():
    """strtoul and its like get a new name from a new glibc, which the games' own do not have."""
    with open(os.path.join(ROOT, "tools", "jjp_emu", "cap_words.h"), encoding="utf-8") as f:
        text = f.read()
    assert "strtoul(" not in text and "#include" not in text


# ---- the dot displays: the times go into the game's own data

def test_pinheck_packs_the_words_times():
    P = M.ph()
    import struct
    sec = P.pack_captions("sfx/_fa/a01.wav\t900,100,500\tHi you\n", "JET_V004")
    _key, pages, at = struct.unpack_from("<3sBI", sec, 12)
    end, steps = struct.unpack_from("<HB", sec, at)
    got = [struct.unpack_from("<HB", sec, at + 3 + 3 * i) for i in range(steps)]
    assert pages == 1 and got == [(100, 2), (500, 6)] and sec[at + 3 + 3 * steps:].startswith(b"HI YOU\0") and end >= 900


def test_spike1_keeps_one_time_for_each_word_it_shows():
    assert SC._times("900,100,500", "Hi you") == (900, (100, 500))
    # a word the display cannot show takes its time with it
    assert SC._times("900,100,200,500", "Hi \u4e16 you") == (900, (100, 500))


# ---- Check the words, on every maker's page

def test_the_words_window_times_them_on_every_makers_page(project, tmp_path, monkeypatch):      # noqa: F811
    from pinball_decryptor.webui.caption_timer import CaptionTimerMixin
    from pinball_decryptor.webui.tabs.modes import ModesTab
    from pinball_decryptor.webui.tabs.titleopts import TitleOptionsTab
    assert issubclass(ModesTab, CaptionTimerMixin) and issubclass(TitleOptionsTab, CaptionTimerMixin)
    asked = []

    class Timer:
        def ask(self, path, text):
            asked.append(path)
            return [100, 700]

        def later(self, items):
            asked.extend(p for p, _t in items)

        def close(self):
            asked.append("closed")
    monkeypatch.setattr(word_times, "problem", lambda: "")
    monkeypatch.setattr(word_times, "download_size", lambda: 0)
    monkeypatch.setattr(word_times, "Ahead", Timer)
    tab = TitleOptionsTab.__new__(TitleOptionsTab)
    tab._cap_value = "on large whole"
    tab.project = lambda: project
    assert tab._cap_picked() == {"words": 0, "size": 2, "place": 0, "color": 0, "back": 1}
    got = tab.caption_play("audio/Voice/Hello.wav", "Hello there")
    assert got["why"] == "" and got["get"] == 0
    assert [tuple(w) for p in got["pages"] for ln in p["lines"] for w in ln] == [("Hello", 100), ("there", 700)]
    assert tab.caption_play("audio/Voice/none.wav", "x") is None
    assert tab.caption_ahead(["audio/Voice/two.wav", "gone"]) and tab.caption_close()
    assert [os.path.basename(a) for a in asked] == ["Hello.wav", "two.wav", "closed"]


def test_the_looks_numbers_are_the_same_on_both_pages():
    """The picture of the look is drawn from Stern's table with the other makers' numbers."""
    from pinball_decryptor.core.accessibility import CAPTION_LOOK
    assert list(CAPTION_LOOK) == list(MJ.CAPTION_PARTS)
    for k, v in CAPTION_LOOK.items():
        assert len(v["choices"]) == len(MJ.CAPTION_PARTS[k][3]) and v["default"] == MJ.CAPTION_PARTS[k][5], k
