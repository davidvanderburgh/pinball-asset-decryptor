"""PAD-2194 (Ben, David): the left menu's right edge drags like the log's top edge.

Dragging it narrow folds the menu to its icons (the w-rail look a narrow window
already gets), dragging it wider sets its width, double-click folds or unfolds
it, and the choice is kept in localStorage between launches.
"""
import json
import os

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "pinball_decryptor", "webui", "static")


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


TIP = ("Drag to make the menu wider or narrower. Drag it all the way left to show "
       "only the icons. Double-click to fold or unfold it.")


def test_menu_edge_drags_and_is_remembered():
    js = _read("js", "shell.js")
    assert 'const RAIL_KEY = "pad.rail"' in js
    # a dragged choice wins over the narrow-window fold; until then the window decides
    assert 'cl.toggle("w-rail", railPref ? !!railPref.min : w < 1180)' in js
    assert 'style.setProperty("--rail-w", rw + "px")' in js
    split = js[js.index("function RailSplit("):js.index("function Spike3KeyGate(")]
    assert 'class="railsplit" role="separator"' in split
    assert "onPointerDown=${startDrag} onDblClick=${toggle}" in split
    assert "w < RAIL_MIN_BELOW" in split
    assert "<${Rail} shell=${shell} />\n        <${RailSplit} />" in js
    assert "rail-toggle" not in js            # no button: the edge is the control


def test_splitter_styled_like_the_log_splitter():
    css = _read("css", "app.css")
    assert ".railsplit {" in css and "cursor: ew-resize" in css
    assert "html.dragging-rail .railsplit .knob" in css


def test_tooltip_is_translated():
    assert TIP in _read("js", "shell.js")
    for lang in ("de", "es", "fr"):
        cat = json.loads(_read("i18n", lang + ".json"))
        assert cat.get(TIP), lang
        assert "Collapse menu" not in cat, lang
