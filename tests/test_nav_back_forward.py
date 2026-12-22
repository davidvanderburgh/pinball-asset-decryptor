"""Simon (2026-12-04): "is it possible in PAD generally to have forward and back mouse buttons work?" - the shell keeps
the tabs (and their own pages) visited; mouse buttons 4 / 5 and Alt+Left / Alt+Right step through them, an open
dialog stops them, and the buttons' own browser "back" is always stopped so the page never navigates away."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js")


def _read(*parts):
    with open(os.path.join(JS, *parts), encoding="utf-8") as f:
        return f.read()


def test_the_shell_keeps_the_places_visited():
    shell = _read("shell.js")
    assert 'import { useNavHistory } from "./core/navhistory.js";' in shell
    assert "useNavHistory(shell.tab, (paged[shell.tab] || {}).sub);" in shell


def test_buttons_keys_and_dialogs():
    js = _read("core", "navhistory.js")
    assert 'e.button === 3 ? -1 : e.button === 4 ? 1 : 0' in js          # back / forward mouse buttons
    assert 'e.key === "ArrowLeft" ? -1 : e.key === "ArrowRight" ? 1 : 0' in js and "e.altKey" in js
    assert 'if (document.querySelector(".scrim")) return false;' in js   # a dialog is open: nothing
    assert js.count("e.preventDefault()") >= 3                            # the browser's own back never runs
    assert "openPlace(to.tab, to.sub);" in js                             # the tab, on the page it was on
    assert "SETTLE_MS" in js                                              # a jump records where it settles


def test_play_options_pages_are_listed_only_while_it_is_open():
    """PAD-2272: "i expect it to close when i click another main tab (like video modes)"."""
    shell = _read("shell.js")
    assert 'cx("rail-subs", subs.length && shell.tab === t.ns && "open")' in shell
    # "show the sub-menu animating in and out": it slides, and is hidden (not just flat) once closed
    with open(os.path.join(os.path.dirname(JS), "css", "app.css"), encoding="utf-8") as f:
        css = f.read()
    box = css[css.index(".rail .rail-subs {"):]
    box = box[:box.index("}")]
    assert "transition: grid-template-rows" in box and "visibility: hidden" in box
    assert "@media (prefers-reduced-motion: reduce) { .rail .rail-subs { transition: none; } }" in css
    # clicked from another tab, with its list closed, it still opens its own page and not the page left last
    assert 'isPaged(t.ns) && !lock ? openPlace(t.ns, "") : call("ui.select_tab", t.ns)' in shell
