"""PAD-1694: with Layers set to "Less" the Scenes inspector's selection box took the whole column's spare height,
so with little picked the Layers list sat squashed at the bottom under a blank gap.  The selection now takes only
what it needs and the list fills the rest, never shorter than its first two lines."""
import os
import re

CSS = os.path.join(os.path.dirname(__file__), os.pardir, "pinball_decryptor", "webui", "static", "css", "tabs",
                   "text_scenes.css")


def _rule(selector):
    with open(CSS, encoding="utf-8") as f:
        text = re.sub(r"/\*.*?\*/", "", f.read(), flags=re.S)
    found = [body for sels, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text)
             if selector in (s.strip() for s in sels.split(","))]
    assert found, selector
    props = {}
    for body in found:                                  # later rules win, as in the browser
        for decl in body.split(";"):
            if ":" in decl:
                k, v = decl.split(":", 1)
                props[k.strip()] = v.strip()
    return props


def _grow(props):
    return props["flex"].split()[0]


def test_selection_does_not_grow_into_blank_space():
    top = _rule(".insp-top.insp-top-full")
    assert _grow(top) == "0"
    assert top["min-height"] == "0"                    # it shrinks (and scrolls) before the list does


def test_shut_layers_panel_takes_the_rest_of_the_column():
    panel = _rule(".scenes-inspector > .scenes-top.shut")
    assert _grow(panel) == "1"
    assert panel["min-height"] == "auto"               # its content's floor: the bar and two lines


def test_shut_list_fills_its_panel_and_keeps_two_lines():
    lst = _rule(".scenes-top.shut > .scenes-contents")
    grow, shrink = lst["flex"].split()[:2]
    assert (grow, shrink) == ("1", "0")
    assert "84px" in lst["height"]
