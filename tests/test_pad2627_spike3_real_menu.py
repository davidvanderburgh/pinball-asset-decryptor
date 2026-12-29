"""PAD-2627: the Service menu tab's real picture on Spike 3 - the walk by name over the menu's own draw list, the
hidden run's script, and the app's side."""
import json
import os
import queue
import re
import struct
import subprocess
import sys
from types import SimpleNamespace

import pytest

from pinball_decryptor.plugins.stern import service_menu as SM
from tests.test_webui_emulate import _svc, _wait, web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG3 = os.path.join(ROOT, "tools", "spike3_emu")


@pytest.fixture
def S3(monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(ROOT, "tools", "spike2_emu"))
    monkeypatch.syspath_prepend(RIG3)
    import s3menuwalk
    return s3menuwalk


# ---------------------------------------------------------------- the walk
HEAP, LIST, SHOWN = 0x7f0000001000, 0x340, 8
COILS = ["Coil %d Power" % i for i in range(1, 20)] + ["Shaker Motor Power (Optional)"]
MENU = {"Stern Pinball Main Menu": ["Diagnostics", "Audits", "Adjustments", "Utilities"],
        "Adjustments": ["Game Settings", "Machine Settings"],
        "Machine Settings": ["Machine Operation", "Coil Settings", "Test Menu Settings"],
        "Machine Operation": ["Start Game On Credit", "Game ID"],
        "Coil Settings": COILS,
        "Test Menu Settings": ["Menu Colors"]}


def text_cmd(x, y, colour, height, text):
    raw = text.encode("utf-8")
    size = (57 + len(raw) + 7) & ~7
    return (struct.pack("<II8xQIIhhHHfI", 16, 0, 0x5000, 0, colour, x, y, 100, 20, height, len(raw)) + raw).ljust(
        size, b"\0")


class FakeGame:
    """A Spike 3 game in attract. *drops*: numbers of the presses it does not take."""

    def __init__(self, menu=MENU, drops=()):
        self.menu, self.drops = menu, set(drops)
        self.t, self.n, self.credits, self.edits = 0.0, 0, 0, 0
        self.splash, self.stack, self.opened, self.left = False, [], -9.0, b""
        self.shots = []

    def alive(self):
        return True

    def speed(self, _k):
        pass

    def now(self):
        return self.t

    def sleep(self, secs):
        self.t += secs

    def press(self, bit):
        self.n += 1
        self.t += 0.06
        if self.n in self.drops:
            return
        if not self.stack:
            if bit == 3:
                self.credits += 1
            elif bit == 0 and not self.splash:
                self.splash = True
            elif bit == 0:
                self.stack = [["Stern Pinball Main Menu", 0]]
            return
        title, at = self.stack[-1]
        rows = self.menu[title]
        if bit == 1:
            self.stack[-1][1] = (at + 1) % len(rows)
        elif bit == 3:
            self.left = self.draw()             # the list stays in memory as it was
            self.stack.pop()
            self.splash = bool(self.stack)
        elif rows[at] in self.menu:
            self.stack.append([rows[at], 0])
        else:
            self.edits += 1

    def draw(self):
        title, at = self.stack[-1]
        rows, first = self.menu[title], at // SHOWN * SHOWN
        shown = [(r, first + k == at) for k, r in enumerate(rows[first:first + SHOWN])]
        if first:
            shown.insert(0, ("[more]", False))
        if first + SHOWN < len(rows):
            shown.append(("[more]", False))
        pulse = 0xff00ff00 + int(self.t * 20) % 200
        cmds = [text_cmd(600, 10, 0xffffffff, 60, title)]
        for k, (r, lit) in enumerate(shown):
            cmds.append(text_cmd(20, 100 + 30 * k, pulse if lit else 0xffffffff, 28, r))
            cmds.append(text_cmd(400, 100 + 30 * k, pulse if lit else 0xffffffff, 28, "Yes"))
        cmds.reverse()                          # the list's order is not the page's
        out = b""
        for c in cmds:
            out += c[:8] + struct.pack("<Q", len(out) + len(c)) + c[16:]
        return out + bytes(64)

    def memory(self):
        words = b"Coil Settings\0Machine Settings\0Stern Pinball Main Menu\0"      # plain text, not a list
        return (words.ljust(LIST, b"\0") + (self.draw() if self.stack else self.left)).ljust(1 << 15, b"\0")

    def heaps(self):
        yield HEAP, 1 << 15

    def read(self, at, n):
        return self.memory()[at - HEAP:at - HEAP + n] if at >= HEAP else b""

    def shot(self, png):
        title, at = self.stack[-1]
        self.shots.append((title, self.menu[title][at]))


def _walker(S3, **kw):
    g = FakeGame(**kw)
    w = S3.Walker(g, lambda text: said.append(text))
    said = w.said = []
    return g, w


@pytest.mark.parametrize("page,row,there", [
    ("Machine Operation", "Game Id", "Game ID"),                            # the machine's own spelling
    ("Coil Settings", "Coil 18 Power", "Coil 18 Power"),                    # on the third screen of the page
    ("Coil Settings", "Shaker Motor Power", "Shaker Motor Power (Optional)"),
    ("Test Menu Settings", "Menu Colors", "Menu Colors"),                   # a page of one row
])
def test_it_goes_to_the_row_by_name(S3, page, row, there):
    g, w = _walker(S3)
    assert w.read("a.png", [page, row]) == "" and g.shots == [(page, there)]
    assert w.out() and not g.stack and g.credits == 0 and g.edits == 0


def test_a_second_page_off_the_same_game_is_not_misled_by_the_old_list(S3):
    g, w = _walker(S3)
    assert w.read("a.png", ["Coil Settings", "Coil 3 Power"]) == "" and w.out()
    assert w.read("b.png", ["Machine Operation", "Game ID"]) == "" and w.out()
    assert g.shots == [("Coil Settings", "Coil 3 Power"), ("Machine Operation", "Game ID")]
    assert g.credits == 0 and g.edits == 0


@pytest.mark.parametrize("drop", range(1, 14))
def test_a_dropped_press_never_gives_another_page_or_opens_a_setting(S3, drop):
    g, w = _walker(S3, drops=[drop])
    assert w.read("a.png", ["Coil Settings", "Coil 4 Power"]) == "" and g.shots[-1] == ("Coil Settings", "Coil 4 Power")
    assert g.edits == 0 and w.out() and g.credits == 0


@pytest.mark.parametrize("page,row,name", [("Machine Operation", "Location ID", "Location ID"),
                                           ("Test Menu Settings", "No Such Row", "No Such Row"),
                                           ("Audio Content", "Music Mode", "Audio Content")])
def test_a_row_the_game_leaves_out_is_said_and_the_game_is_kept(S3, monkeypatch, page, row, name):
    import menuwalk
    g = FakeGame()
    lines, said = queue.Queue(), []
    lines.put(json.dumps({"png": "b.png", "steps": ["Machine Operation", "Game ID"]}))
    lines.put(json.dumps({"png": "c.png", "steps": ["25", "w2", "25"]}))
    lines.put(None)
    menuwalk.serve(g, {"png": "a.png", "steps": [page, row]}, lines, 5, said.append, walker=S3.Walker,
                   check=S3.good_steps)
    assert said[0] == 'SHOT none The game does not show "%s" right now.' % name
    assert said[1] == "SHOT ok" and said[2].startswith("SHOT fail not a page and a row")
    assert g.shots == [("Machine Operation", "Game ID")] and g.edits == 0 and g.credits == 0


def test_an_open_editor_is_not_a_picked_row(S3):
    drawn = [(600, 10, 0xffffffff, 60.0, "Machine Operation"), (20, 100, 0xff00ff11, 28.0, "Game ID"),
             (400, 200, 0xffffffff, 28.0, "Set new value")]
    assert S3.Page(drawn[:2]).picked == "Game ID" and S3.Page(drawn).picked is None


# ---------------------------------------------------------------- the rig's side
def _sh(name):
    with open(os.path.join(RIG3, name), "rb") as f:
        raw = f.read()
    assert b"\r" not in raw
    return raw.decode("utf-8")


def test_nothing_is_pressed_before_the_boot_is_saved():
    sh = _sh("s3menushot.sh")
    assert sh.index("'^run 100'") < sh.index("s3warm.py keep $SLOT ") < sh.index("s3press.py") \
        < sh.index('s3menuwalk.py" "$SLOT"')
    assert "--menushot)" in _sh("s3launch.sh")


@pytest.mark.skipif(sys.platform == "win32", reason="s3warm.py is the rig's (Linux)")
def test_the_saved_boot_is_the_one_start_uses(monkeypatch):
    monkeypatch.syspath_prepend(RIG3)
    import s3warm
    sh = _sh("s3menushot.sh")
    sets = re.findall(r"(PAD_\w+)=", " ".join(re.findall(r"^export (.*)$", sh, re.M)))
    assert "PAD_S3_AUDIO_PLAYER" in sets and "PAD_HIDDEN" in sets           # muted, and never a window
    for name in sets:
        assert name in s3warm.IGNORED or name.startswith(s3warm.IGNORED_HEADS), name
    assert re.search(r"^unset PAD_MENUSHOT_WAIT", sh, re.M)


def test_a_game_already_on_the_slot_is_left_alone():
    sh = _sh("s3menushot.sh")
    look = sh.index('if pgrep -f "s3run.sh .* --slot $SLOT( |\\$)"')
    assert look < sh.index("trap stop EXIT") < sh.index('rm -f "$SD/dump/s3boot"') < sh.index("RUN=$!")


def test_a_killed_app_does_not_leave_its_hidden_game():
    sh = _sh("s3menushot.sh")
    guard = sh[sh.index("setsid bash -c"):]
    assert sh.index("RUN=$!") < sh.index("setsid bash -c") < sh.index("'^run 100'")
    assert "--stop" in guard and '$$ "$RUN" "$S" "$SLOT"' in guard


# ---------------------------------------------------------------- the tab's page list
def test_the_names_asked_for():
    page = {"name": "Coil Settings", "rows": [{"caption": "Left Flipper Power"}, {"caption": "Right Flipper Power"}]}
    assert SM.walk_names(page, 1) == ["Coil Settings", "Right Flipper Power"]
    assert SM.walk_names(page, -1) == SM.walk_names(page, 9) == ["Coil Settings", ""]


def test_spike3_rows_go_on_the_page_they_name(monkeypatch):
    from pinball_decryptor.plugins.stern import menu_visibility as MV
    cats = [10, 9, 10, 8, 12, 10]
    data = b"".join(bytes(0x3a) + struct.pack("<HI", c, 0) for c in cats)
    t = SimpleNamespace(wide=True, elem=64, count=len(cats), data=data)
    monkeypatch.setattr(SM, "_desc", lambda _t, i: i * 64)
    monkeypatch.setattr(MV, "MenuVisibility64",
                        lambda _t: SimpleNamespace(range_getter=lambda: (0, 4), hidden_rows=lambda: {3}))
    assert SM._category_rows(t) == {10: [0, 2], 9: [1], 12: [4]}


# ---------------------------------------------------------------- the app's side
#: a stand-in for s3menushot.sh
RUN = r"""
import json, sys
def answer(png, steps):
    if steps[1] == "hidden":
        print('SHOT none The game does not show "hidden" right now.', flush=True)
    else:
        open(png, "w").write("x"); print("SHOT ok", flush=True)
answer(sys.argv[1], sys.argv[2:4])
for line in sys.stdin:
    job = json.loads(line)
    answer(job["png"], job["steps"])
"""


@pytest.fixture
def shots3(tmp_path, monkeypatch):
    from pinball_decryptor.core import rigslot
    from pinball_decryptor.webui import emulate_menushot as EM
    card, project = tmp_path / "ac_dc_remastered-0_87_0_spike3.raw", tmp_path / "project"
    card.write_bytes(b"card")
    project.mkdir()
    runs, real = [], subprocess.Popen
    monkeypatch.setattr(EM.rig, "spike3_rig_present", lambda: True)
    monkeypatch.setattr(EM.rig, "rig_available", lambda *a, **k: False)     # Spike 2's rig is not asked for
    monkeypatch.setattr(EM.rig, "wsl_path", lambda p: p)
    monkeypatch.setattr(EM.rig, "spike3_check_cmd", lambda: ["check"])
    monkeypatch.setattr(EM.rig, "parse_s3check", lambda text: (True, ""))
    monkeypatch.setattr(EM.rig, "spike3_keyfile", lambda *a, **k: "keys.json")
    monkeypatch.setattr(EM.rig, "assets_fingerprint", lambda p: sorted(os.listdir(p)))
    monkeypatch.setattr(EM.rig, "spike3_menushot_cmd",
                        lambda card, slot, png, page, row, **kw: [png, page, row, slot, kw])
    monkeypatch.setattr(rigslot, "claim_for_run", lambda *a, **k: 0)
    with web_app(tmp_path / "app", mfr="stern") as w:
        svc = _svc(w)

        def popen(cmd, **kw):
            p = real([sys.executable, "-c", RUN] + cmd[:3], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                     stderr=subprocess.STDOUT)
            p.slot, p.kw = cmd[3:]
            runs.append(p)
            return p
        monkeypatch.setattr(svc, "_popen", popen)
        monkeypatch.setattr(svc, "_run", lambda cmd, **kw: SimpleNamespace(stdout=b""))
        monkeypatch.setattr(svc, "_reattach_card_store", lambda *a, **k: None)
        monkeypatch.setattr(svc, "_no_rig", lambda: False)
        monkeypatch.setattr(svc, "_stage_pending", lambda assets: True)
        monkeypatch.setattr(svc, "_s3_prepare_overrides", lambda *a, **k: ("mode.so", "files"))

        def shot(row="Game ID", name="p.png"):
            return svc.menu_shot(str(card), str(project), ["Machine Operation", row], str(tmp_path / name), spike3=True)
        yield w, svc, shot, runs, project
        for p in runs:
            if p.poll() is None:
                p.kill()


def test_a_spike3_read_carries_the_edits_and_the_next_one_starts_nothing(shots3):
    _w, svc, shot, runs, _project = shots3
    assert shot() == "" and shot("Language", "q.png") == ""
    assert len(runs) == 1 and runs[0].slot == 1
    assert runs[0].kw["mode_so"] == "mode.so" and runs[0].kw["mode_files"] == "files"
    assert runs[0].kw["keyfile"] == "keys.json" and runs[0].kw["wait"] > 0
    svc._menu_end()
    assert runs[0].wait(10) == 0 and svc._menu_s3 is None


@pytest.mark.parametrize("first", [True, False])
def test_a_row_not_shown_keeps_the_game(shots3, first):
    _w, svc, shot, runs, _project = shots3
    if not first:
        assert shot() == ""
    assert shot("hidden") == 'The game does not show "hidden" right now.'
    assert shot(name="q.png") == "" and len(runs) == 1 and runs[0].poll() is None


def test_a_changed_spike3_project_starts_the_game_again(shots3):
    _w, _s, shot, runs, project = shots3
    assert shot() == ""
    (project / "edited.txt").write_text("x")
    assert shot(name="q.png") == "" and len(runs) == 2 and runs[0].poll() is not None


def test_a_rig_not_set_up_is_said_and_nothing_starts(shots3, monkeypatch):
    from pinball_decryptor.webui import emulate_menushot as EM
    _w, _s, shot, runs, _project = shots3
    monkeypatch.setattr(EM.rig, "parse_s3check", lambda text: (False, "packages: squashfs-tools"))
    assert "Press Start on the Emulate tab" in shot() and not runs


def test_a_spike3_start_ends_the_waiting_game_first(shots3, monkeypatch):
    from pinball_decryptor.webui import emulate_menushot as EM
    w, svc, shot, runs, project = shots3
    assert shot() == ""
    alive = []
    monkeypatch.setattr(EM.rig, "parse_s3check", lambda text: (alive.append(runs[0].poll() is None), (False, "x"))[1])
    svc.emulate_card_var.set(str(project.parent / "ac_dc_remastered-0_87_0_spike3.raw"))
    w.run(svc._start_spike3)
    _wait(w, lambda: bool(alive))
    assert alive == [False]
