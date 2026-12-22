"""PAD-2230 (David): the left menu's items only need a tooltip when the menu is
folded to its icons.  Open, the label is already in view, so the tooltip only
says what the label does not: why a greyed-out tab is locked, or whether a
Play options page is on.
"""
import os

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "pinball_decryptor", "webui", "static", "js")


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


def test_tip_takes_an_open_menu_text():
    ui = _read("core", "ui.js")
    assert 'function railOpen() { return !document.documentElement.classList.contains("w-rail"); }' in ui
    # hover: the open-menu text wins while the menu is open ("" = no tooltip)
    assert 'if (el.hasAttribute("data-tip-open") && railOpen()) return el.getAttribute("data-tip-open");' in ui
    assert 'tipBox(text, open ? null : src.getAttribute("data-tip-rich"));' in ui
    # keyboard focus follows the same rule
    tip = ui[ui.index("export function tip(text, opts)"):]
    assert '"data-tip-open": openText' in tip
    assert "if (open && !openText) return;" in tip


def test_rail_items_tip_only_when_folded():
    js = _read("shell.js")
    rail = js[js.index("function Rail({ shell })"):js.index("function railFolded()")]
    assert 'tip(lock ? t.label + ": " + lock.short : t.label, { open: lock ? lock.short : "" })' in rail
    assert "{ open: pageState(x) }" in rail                      # PAD-2273: core/subpages.js, "On - ..." or "Off"
    # every tooltip in the menu has an open-menu text
    assert rail.count("tip(") == rail.count("{ open:")
