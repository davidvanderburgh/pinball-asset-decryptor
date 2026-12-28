"""PAD-2624: the Expression lights tab's long lists are picked from a drop-down with a search box."""
import json
import os
import re

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pinball_decryptor", "webui", "static")


def _read(*parts):
    with open(os.path.join(STATIC, *parts), encoding="utf-8") as f:
        return f.read()


def test_the_song_lists_have_a_search_box():
    src = _read("js", "tabs", "lights.js")
    picks = re.findall(r"<\$\{SearchSelect\}(.*?)onChange=", src, re.S)
    for value in ("songId(show)", "st.req", "st.rec"):
        assert any(value in p for p in picks), value
    assert "export function SearchSelect(" in _read("js", "core", "ui.js")


def test_its_words_are_translated():
    src = _read("js", "tabs", "lights.js")
    said = re.findall(r'(?:search|none)(?:: |=)"([^"]+)"', src)
    assert len(said) == 4
    for lang in ("de", "es", "fr"):
        words = json.loads(_read("i18n", lang + ".json"))
        assert not [w for w in said + ["(pick a song)"] if not words.get(w)], lang
