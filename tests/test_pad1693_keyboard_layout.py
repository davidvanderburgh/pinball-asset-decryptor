"""PAD-1693: the Emulate keys follow the user's keyboard LAYOUT.

The playfield page sent KeyboardEvent.code, the key's physical position on a
US board, so on AZERTY the key printed A pressed the Q switch (and M, on
AZERTY's Semicolon position, pressed nothing). The page now sends the code of
the letter or digit the layout typed, keeping the position for anything else
(AZERTY's unshifted digit row, dead keys, non-Latin letters), and the game
windows take a digit from the key's shifted level when the unshifted keysym
does nothing (AZERTY types & e-acute " ' ( there).

The page's own handlers run here in node, unchanged, from pf.js.
"""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PF_JS = os.path.join(ROOT, "tools", "spike2_emu", "pfpage", "pf.js")
S1_JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs",
                     "emulate_spike1.js")
sys.path.insert(0, os.path.join(ROOT, "tools", "ap_emu"))
sys.path.insert(0, os.path.join(ROOT, "tools", "spike2_emu"))

NODE = shutil.which("node")


def _read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def _page_keys_block():
    js = _read(PF_JS)
    a = js.index("  const typing = (e) =>")
    b = js.index('  addEventListener("blur"')
    b = js.index("\n", b) + 1
    return js[a:b]


# (event, down) sequences -> what reaches api("key", code, ...)
_DRIVER = r"""
const handlers = {};
const sent = [];
function addEventListener(t, f) { handlers[t] = f; }
function api(...a) { sent.push(a); }
%s
const evs = %s;
for (const [type, e] of evs) {
  handlers[type](Object.assign({target: null, repeat: false, ctrlKey: false,
    metaKey: false, altKey: false, preventDefault() {}}, e));
}
console.log(JSON.stringify(sent));
"""


def _run_page(events):
    if not NODE:
        pytest.skip("node not installed")
    src = _DRIVER % (_page_keys_block(), json.dumps(events))
    out = subprocess.run([NODE, "-e", src], capture_output=True, text=True,
                         timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _tap(code, key):
    return [["keydown", {"code": code, "key": key}],
            ["keyup", {"code": code, "key": key}]]


def test_azerty_letters_press_the_printed_letter():
    # AZERTY: printed A sits at KeyQ, printed Q at KeyA, printed M at Semicolon
    sent = _run_page(_tap("KeyQ", "a") + _tap("KeyA", "q") + _tap("Semicolon", "m"))
    assert [s[1] for s in sent] == ["KeyA", "KeyA", "KeyQ", "KeyQ", "KeyM", "KeyM"]
    assert [s[3] for s in sent] == [True, False] * 3


def test_qwerty_is_unchanged():
    ev = (_tap("KeyA", "a") + _tap("Digit1", "1") + _tap("ArrowLeft", "ArrowLeft")
          + _tap("Space", " ") + _tap("Equal", "=") + _tap("F9", "F9"))
    sent = _run_page(ev)
    assert [s[1] for s in sent] == ["KeyA", "KeyA", "Digit1", "Digit1",
                                    "ArrowLeft", "ArrowLeft", "Space", "Space",
                                    "Equal", "Equal", "F9", "F9"]


def test_azerty_digit_row_needs_no_shift():
    # unshifted the 1 key types "&", the 5 key "(" - the position still names it
    sent = _run_page(_tap("Digit1", "&") + _tap("Digit5", "("))
    assert [s[1] for s in sent] == ["Digit1", "Digit1", "Digit5", "Digit5"]


def test_shift_let_go_first_still_releases_the_same_key():
    # AZERTY Shift+1 types "1"; Shift up before the key: the up says "&"
    sent = _run_page([["keydown", {"code": "Digit1", "key": "1"}],
                      ["keyup", {"code": "Digit1", "key": "&"}]])
    assert [(s[1], s[3]) for s in sent] == [("Digit1", True), ("Digit1", False)]


def test_caps_lock_and_non_latin_layouts():
    # caps lock: "A"; Russian: the KeyF position types a Cyrillic letter
    sent = _run_page(_tap("KeyQ", "A") + _tap("KeyF", "а"))
    assert [s[1] for s in sent] == ["KeyA", "KeyA", "KeyF", "KeyF"]


def test_unplayable_keys_and_modifiers_send_nothing():
    sent = _run_page(_tap("Comma", ",") + [["keydown", {"code": "KeyQ", "key": "a",
                                                        "ctrlKey": True}]])
    assert sent == []


def test_blur_forgets_held_keys():
    sent = _run_page([["keydown", {"code": "KeyQ", "key": "a"}], ["blur", {}],
                      ["keydown", {"code": "KeyQ", "key": "q"}]])
    assert [s[:2] for s in sent] == [["key", "KeyA"], ["blur"], ["key", "KeyQ"]]


def test_the_spike2_host_maps_the_sent_code_to_the_letter():
    pf = pytest.importorskip("playfield")
    assert pf.code_to_keysym("KeyA", "a") == "a"
    assert pf.code_to_keysym("Digit1", "&") == "1"


def test_spike1_tab_digits_need_no_shift():
    if not NODE:
        pytest.skip("node not installed")
    js = _read(S1_JS)
    a = js.index("const NAMED_KEYS")
    b = js.index("function keyDown")
    src = js[a:b] + r"""
const cases = %s;
console.log(JSON.stringify(cases.map(e => keysymOf(Object.assign(
  {ctrlKey: false, metaKey: false, altKey: false}, e)))));
""" % json.dumps([{"code": "Digit1", "key": "&"}, {"code": "Digit5", "key": "("},
                  {"code": "KeyQ", "key": "t"}, {"code": "Digit2", "key": "é"},
                  {"code": "Digit1", "key": "1"}, {"code": "KeyT", "key": "z"}])
    out = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == ["1", "5", "t", None, "1", None]


def test_game_window_listener_takes_the_shifted_digit():
    gk = pytest.importorskip("gamekeys")
    amp, eacute, paren = 0x26, 0xe9, 0x28
    assert gk.code_of_levels(amp, ord("1")) == "Digit1"        # AZERTY 1 key
    assert gk.code_of_levels(paren, ord("5")) == "Digit5"      # AZERTY 5 key
    assert gk.code_of_levels(ord("a"), ord("A")) == "KeyA"     # letters as before
    assert gk.code_of_levels(ord("1"), ord("!")) == "Digit1"   # QWERTY as before
    assert gk.code_of_levels(eacute, ord("2")) == "Digit2"
    assert gk.code_of_levels(ord(","), ord("?")) == gk.code_of(ord(","))


def test_padglhost_falls_back_to_the_shifted_digit():
    c = _read(os.path.join(ROOT, "tools", "spike2_emu", "padglhost.c"))
    i = c.index("unsigned long sym = XLookupKeysym(&ev, 0);")
    body = c[i:i + 1200]
    assert re.search(r"if \(bind_for\(sym\) < 0 && !cab_has\(sym\)\)", body)
    assert "XLookupKeysym(&ev, 1)" in body
    assert "up >= 0x30 && up <= 0x39" in body
    # the fallback is decided before the pause check, cab_key and bind_for use it
    assert body.index("XLookupKeysym(&ev, 1)") < body.index("cab_key(sym, press)")
