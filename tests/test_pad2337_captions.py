"""PAD-2337: captions - each callout's words on the game's screen while it plays.

The words are the project's transcripts, joined to what the game plays by the recording's key; a sound the user replaced
gets a caption once its new words are known. The runtime's own reading, line breaking and paging are compiled here from
its source. Proven in the emulator on Godzilla LE 1.17 (the ticket's artifacts)."""
import csv
import hashlib
import json
import os
import shutil
import subprocess
import wave

import pytest

from pinball_decryptor.core import caption_words
from pinball_decryptor.plugins.stern import accessibility as AC
from pinball_decryptor.plugins.stern import captions as CAP
from tests.test_pad1589_accessibility import ROOT, RUNTIME, _lift, _read
from tests.webui_harness import web_app

GCC = shutil.which("gcc") or shutil.which("cc")


def _wav(path, seconds=1.0, value=100):
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", ""))
        w.writeframes(int(value).to_bytes(2, "little") * int(8000 * seconds))


SOUNDS = [(1, "speech", "Shoot the ramp!", "00000000000000a1"), (2, "speech", "Tilt.", "00000000000000a2"),
          (3, "music", "la la la", "00000000000000a3"), (4, "speech", "", "00000000000000a4"),
          (5, "speech", "Take one Take two", "00000000000000a5"), (6, "", "\u201cMothra\u2019s here\u2026\u201d", "00000000000000a6")]


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "proj"
    (p / "audio").mkdir(parents=True)
    sums = []
    with open(p / "callouts.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["folder", "file", "seconds", "classification", "text"])
        for i, kind, text, _k in SOUNDS:
            name = "idx%04d.wav" % i
            _wav(p / "audio" / name, value=i)
            sums.append("audio/%s\t%s" % (name, hashlib.md5((p / "audio" / name).read_bytes()).hexdigest()))
            w.writerow(["audio", name, "1.0", kind, text])
    (p / ".checksums.md5").write_text("\n".join(sums) + "\n", encoding="utf-8")
    (p / "sound_keys.tsv").write_text("# keys\n" + "".join("%d\t%s\n" % (s[0], s[3]) for s in SOUNDS), encoding="utf-8")
    from pinball_decryptor.plugins.stern import clip_sounds as CS
    (p / CS.VARIANTS_JSON).write_text(json.dumps({"5": 2}), encoding="utf-8")
    return str(p)


# ---- which words go on the card ------------------------------------------------------------------------------------
def test_speech_with_words_goes_on_the_card_by_its_key(project):
    rows, left = CAP.collect(project)
    # music, a callout with no words and a sound of several takes are not there; curly quotes are written plain
    assert rows == {"00000000000000a1": (1000, "Shoot the ramp!"), "00000000000000a2": (1000, "Tilt."),
                    "00000000000000a6": (1000, "\"Mothra's here...\"")}
    assert left == []
    text = CAP.cfg_text(rows)
    assert text.splitlines()[0] == "00000000000000a1\t1000\tShoot the ramp!"
    assert text.splitlines() == sorted(text.splitlines()) and text.endswith("\n")


def test_a_sound_a_mode_took_over_has_no_caption(project):
    assert "00000000000000a2" not in CAP.collect(project, hosts=(2,))[0]


def test_a_longer_recording_is_found_by_its_new_key_too(project):
    params = [{"idx": 1, "findkey": bytes.fromhex("00000000000000ff"), "stock_findkey": bytes.fromhex("00000000000000a1")}]
    rows, _ = CAP.collect(project, params=params)
    assert rows["00000000000000ff"] == rows["00000000000000a1"]


def test_a_replaced_sound_waits_for_its_own_words(project):
    new = os.path.join(project, "audio", "idx0001.wav")
    _wav(new, seconds=2.0, value=77)
    edits = CAP.replaced(project)
    assert list(edits) == [1]
    rows, left = CAP.collect(project, edits)
    assert left == [1] and "00000000000000a1" not in rows
    first = CAP.word_list(project)[0]
    assert (first["idx"], first["why"]) == (1, "old")              # the list puts it first
    assert CAP.save_words(project, 1, "  Smash the   city! ")
    rows, left = CAP.collect(project, edits)
    assert left == [] and rows["00000000000000a1"] == (2000, "Smash the city!")   # the new recording's length
    assert CAP.word_list(project)[0]["why"] == ""
    _wav(new, value=78)                                              # replaced once more: checked again
    assert CAP.collect(project, CAP.replaced(project))[1] == [1]


def test_the_list_says_which_sounds_have_several_takes(project):
    assert {r["idx"]: r["why"] for r in CAP.word_list(project)} == {1: "", 2: "", 5: "takes", 6: ""}


def test_cleared_words_give_no_caption(project):
    assert CAP.save_words(project, 2, "")
    assert "00000000000000a2" not in CAP.collect(project)[0]
    assert not CAP.save_words(project, 99, "no such sound")


def test_words_nobody_can_say_in_time_are_left_out_until_corrected(project):
    CAP.save_words(project, 1, "Let's just grab a camera and we'll see. " * 8)
    assert CAP.impossible_words(project) == [1]
    assert "00000000000000a1" not in CAP.collect(project)[0]
    CAP.save_words(project, 1, "Grab a camera!")
    assert CAP.impossible_words(project) == []
    assert CAP.collect(project)[0]["00000000000000a1"] == (1000, "Grab a camera!")


def test_a_stock_sound_needs_no_mark(project):
    assert caption_words.mark(project, [os.path.join(project, "audio", "idx0001.wav")]) == {}


def test_what_stops_captions_is_said(project, tmp_path):
    assert CAP.refusal(project) == ""
    os.remove(os.path.join(project, "sound_keys.tsv"))
    assert CAP.refusal(project) == CAP.NO_KEYS
    assert CAP.refusal(str(tmp_path)) == CAP.NO_WORDS


def test_long_words_are_cut_at_a_word():
    got = CAP.clean("word " * 400)
    assert len(got) <= CAP.WORDS_MAX and got.endswith("word...")
    assert CAP.clean(" \u266a \u2014 ") == ""                        # nothing to read
    assert CAP.clean("Pok\u00e9mon \u0416") == "Pok\u00e9mon"


# ---- the app --------------------------------------------------------------------------------------------------------
def test_play_options_offers_captions_and_keeps_the_words(project, tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import handicap as HC
    monkeypatch.setattr(AC, "title_refusal", lambda prof, what: "")
    monkeypatch.setattr(HC, "project_title", lambda p: None)
    with web_app(tmp_path, "stern", "spike2") as app:
        svc = app.window.service("modes")
        monkeypatch.setattr(svc, "project", lambda: project)
        svc._publish_access(project)
        state = app.state("modes")
        assert state["cap_shown"] and not state["cap_on"] and state["cap_words"]
        assert state["cap_note"] == "4 callouts have words."
        assert svc.set_captions(True) and AC.load_captions(project)
        rows = svc.caption_words()
        assert [r["idx"] for r in rows] == [1, 2, 5, 6] and all(os.path.isfile(r["path"]) for r in rows)
        assert svc.save_caption_words(2, "Tilt!")
        assert CAP.callouts(project)[2]["text"] == "Tilt!"
        assert not svc.save_caption_words(3, "music has no caption")
        assert svc.set_captions(False) and not AC.load_captions(project)


def test_the_menu_tab_lists_the_row_and_leads_to_the_option():
    from pinball_decryptor.webui.tabs import svcmenu
    src = _read(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "svcmenu.js"))
    assert 'captions: { tab: "playopts", sub: "", sel: ".goto-captions" }' in src
    assert '("captions", "Captions"' in _read(svcmenu.__file__)
    assert len(AC.CAPTIONS_MENU_HELP) <= 63


# ---- the runtime ----------------------------------------------------------------------------------------------------
@pytest.mark.skipif(not GCC, reason="no C compiler")
def test_the_runtime_reads_breaks_and_pages_the_words(project, tmp_path):
    rt = _read(RUNTIME)
    parts = [_lift(rt, h) for h in ("static int hexval(int c)", "static void str_copy(char *dst", "static uint64_t number(const char **p",
                                    "static int key_hex(const char *p, unsigned char out[8])\n{")]
    caps = [ln for ln in rt.splitlines() if ln.startswith(("#define CAP_", "enum { CAP_LK_")) and "FILES" not in ln]
    i = rt.index("struct cap_ent { unsigned char key[8];")
    data = rt[i:rt.index("static int cap_cmp(", i)]
    fns = [_lift(rt, h) for h in ("static int cap_cmp(", "static const struct cap_ent *cap_find(", "static int cap_parse(",
                                  "static int cap_wrap(", "static int cap_page(")]
    src = """#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
static float pm_gfx_text_width(int f, const char *s, float size) { (void)f; (void)size; return 20.0f * strlen(s); }
%s
int main(int argc, char **argv)
{
    static char raw[1 << 20]; FILE *f = fopen(argv[1], "rb"); unsigned char k[8]; int i, bad; const struct cap_ent *e;
    raw[fread(raw, 1, sizeof raw - 1, f)] = 0;
    bad = cap_parse(raw);
    printf("%%d %%d\\n", cap.n, bad);
    key_hex("00000000000000a2", k); e = cap_find(k); printf("%%u %%s\\n", e ? e->ms : 0, e ? e->words : "-");
    key_hex("00000000000000a3", k); printf("%%s\\n", cap_find(k) ? "found" : "none");
    i = cap_wrap(argv[2], 0, 44, 1160);
    for (bad = 0; bad < i; bad++) printf("%%s\\n", cap.text + cap.line[bad]);
    for (bad = 0; bad <= 9000; bad += 1500) printf("%%d ", cap_page(cap.line, i, bad, 9000));
    printf("\\n"); (void)argc;
    return 0;
}
""" % "\n".join(parts + caps + [data] + fns)
    c, exe, cfg = tmp_path / "t.c", tmp_path / "t", tmp_path / "captions.cfg"
    c.write_text(src, encoding="utf-8")
    cfg.write_bytes(CAP.cfg_text(CAP.collect(project)[0]).encode("utf-8"))
    subprocess.run([GCC, "-O1", "-w", "-o", str(exe), str(c)], check=True)
    words = " ".join("word%02d" % n for n in range(38))              # 265 letters: five lines of at most 58
    out = subprocess.run([str(exe), str(cfg), words], check=True, capture_output=True, text=True).stdout.splitlines()
    assert out[:3] == ["3 0", "1000 Tilt.", "none"]
    lines = out[3:-1]
    assert " ".join(lines) == words and len(lines) == 5 and all(len(ln) <= 58 for ln in lines)
    pages = [int(n) for n in out[-1].split()]
    assert pages == sorted(pages) and pages[0] == 0 and pages[-1] == 2   # two lines at a time, to the last
