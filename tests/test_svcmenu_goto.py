"""Simon (2026-12-04): "On each setting we need one of those small shortcut icons. On mouse over - 'Take me to this
settings tab'. On mouse click - jump to the page and on arrival flash (ideally) a red border around the section or
checkbox area for a few seconds." Every setting the map shows has a place to go (Game History is set only in the
service menu), and every place it goes is marked in its tab."""
import os
import re


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js")


def _read(*parts):
    with open(os.path.join(JS, *parts), encoding="utf-8") as f:
        return f.read()


def _goto():
    js = _read("tabs", "svcmenu.js")
    block = js[js.index("const GOTO = {"):js.index("};", js.index("const GOTO = {"))]
    return {k: (tab, sel) for k, tab, sel in re.findall(r'(\w+): \{ tab: "(\w+)",[^}]*?sel: "([^"]+)"', block)}


def test_every_setting_but_game_history_has_a_place():
    where = _goto()
    from pinball_decryptor.webui.tabs import svcmenu
    keys = {row[0] for row in svcmenu.SETTINGS}       # Spike 3's Co-op Play and the Write tab's Picture settings too
    missing = sorted(k for k in keys if k not in where and k not in ("game_history", "quiet_hours", "play_times", "race_best", "duel", "mode_select", "practice_save", "practice_idle"))   # PAD-2004: set here only too
    assert not missing, missing
    assert "game_history" not in where and "mode_select" not in where and "practice_save" not in where
    js = _read("tabs", "svcmenu.js")
    assert "Take me to this setting's tab" in js and "Only set here, in the service menu" in js


def test_every_place_is_marked_in_its_tab():
    files = {"playopts": "playopts.js", "write": "write.js", "audio": "audio.js", "modes": "modes.js",
             "vmodes": "vmodes.js", "multiboot": "multiboot.js", "themes": "themes.js", "attractmenu": "attractmenu.js"}
    for key, (tab, sel) in _goto().items():
        cls = sel.lstrip(".")
        if tab == "images":
            assert "unlock-box" in _read("core", "unlock_box.js")
            continue
        src = _read("tabs", files[tab])
        if cls.startswith("goto-") and tab == "playopts" and cls[5:] in src:
            continue                                    # Option's goto="name" makes the class
        assert cls in src, (key, sel)


def test_the_jump_flashes_red():
    js = _read("core", "goto.js")
    assert "openPlace(where.tab, where.sub);" in js
    assert "goto-flash" in js
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "css", "app.css"), encoding="utf-8") as f:
        assert ".goto-flash" in f.read()
