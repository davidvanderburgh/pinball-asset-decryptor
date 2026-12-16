"""PAD-2180: the Video tab's notes about a clip (its size, its sound, where it plays) fold into one
bar so the players and the clip list get the room; the choice is kept, warnings never fold."""
import json
import os
import re

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(HERE, "pinball_decryptor", "webui", "static")


def _read(*parts):
    with open(os.path.join(STATIC, *parts), encoding="utf-8") as f:
        return f.read()


def test_the_info_notes_sit_inside_the_fold_and_a_warning_stays_out():
    js = _read("js", "tabs", "video.js")
    assert 'const NOTES_KEY = "pad.video.notes";' in js
    assert 'const noteFolds = (n) => n.kind !== "err" && n.kind !== "warn";' in js
    start = js.index('<div class="vid-notes">')
    end = js.index('<div class="lookbar-row">')
    fold = js[start:end]
    for part in ('class="vid-modes"', 'class="vid-sounds inline"', 'class="vid-sounds"', 'class="vid-seen"',
                 "pv.note && noteFolds(pv.note)"):
        assert part in fold, part
    before = js[js.index('<div class="vid-preview">'):start]
    assert "pv.note && !noteFolds(pv.note)" in before          # a warning or error is drawn outside it
    assert "infoCount && notesOpen" in before


def test_the_choice_is_remembered_and_open_is_the_default():
    js = _read("js", "tabs", "video.js")
    assert re.search(r'localStorage\.getItem\(NOTES_KEY\) !== "0"', js)
    assert re.search(r'localStorage\.setItem\(NOTES_KEY, o \? "0" : "1"\)', js)


def test_the_bar_words_are_in_every_catalog():
    js = _read("js", "tabs", "video.js")
    words = ["Clip notes", "{} hidden"] + re.findall(r'notes(?:Hide|Show): "([^"]+)"', js)
    assert len(words) == 4
    for code in ("de", "es", "fr"):
        cat = json.loads(_read("i18n", code + ".json"))
        for w in words:
            assert cat.get(w), (code, w)
