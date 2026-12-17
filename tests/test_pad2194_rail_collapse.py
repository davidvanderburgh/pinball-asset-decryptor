"""PAD-2194 (Ben): the left menu collapses to its icons at any window size.

A button at the foot of the menu sets ``rail-min`` on <html>, which takes the
same icons-only look a narrow window gets (``w-rail``), and the choice is kept
in localStorage between launches.
"""
import json
import os
import re

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "pinball_decryptor", "webui", "static")


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


def test_toggle_is_on_the_rail_and_remembered():
    js = _read("js", "shell.js")
    assert 'const RAIL_MIN_KEY = "pad.rail.min"' in js
    assert 'cl.toggle("rail-min", railMin)' in js
    rail = js[js.index("function Rail("):js.index("function Spike3KeyGate(")]
    assert 'class="rail-foot"' in rail and "rail-toggle" in rail
    assert "setRailMin(!railMin)" in rail
    ui = _read("js", "core", "ui.js")
    assert '"rail-collapse":' in ui and '"rail-expand":' in ui


def test_every_icons_only_rule_also_applies_when_collapsed():
    css = _read("css", "app.css")
    # every rule that makes a narrow window's menu icons-only does the same for rail-min
    for rule in re.findall(r"^([^{}\n]*html\.w-rail\b[^{]*)\{", css, re.M):
        if ":not(.rail-min)" in rule:
            continue
        for sel in rule.split(","):
            sel = sel.strip()
            if sel.startswith("html.w-rail"):
                twin = "html.rail-min" + sel[len("html.w-rail"):]
                assert twin in css, "no collapsed twin for %r" % sel
    # a narrow window is icons-only anyway: the button only shows once the user collapsed it
    assert "html.w-rail:not(.rail-min) .rail .rail-foot { display: none; }" in css


def test_new_strings_are_translated():
    keys = ["Collapse menu",
            "Collapse menu: show only the tab icons, to give the page more room.",
            "Expand menu: show the tab names again."]
    js = _read("js", "shell.js")
    for k in keys:
        assert k in js
    for lang in ("de", "es", "fr"):
        cat = json.loads(_read("i18n", lang + ".json"))
        for k in keys:
            assert cat.get(k), (lang, k)
