"""PAD-2541: the made-up pinball table behind the loading screen, the screensaver and the game in the gear menu.

The table maker, the ball and the rules are plain sums and run in Node, the same files the page's worker runs.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "pinball_decryptor", "webui", "static")
ARCADE = os.path.join(STATIC, "js", "arcade")


def _read(*path):
    with open(os.path.join(STATIC, *path), encoding="utf-8") as f:
        return f.read()


def _node(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    base = "file:///" + ARCADE.replace("\\", "/").lstrip("/") + "/"
    js = "".join("const %s = await import(%s);\n" % (n, json.dumps(base + f)) for n, f in (
        ("T", "table.js"), ("P", "physics.js"), ("R", "rules.js"), ("I", "idle.js")))
    r = subprocess.run([node, "--input-type=module", "-e", js + "const out = (x) => console.log(JSON.stringify(x));\n" + body],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_a_table_number_always_makes_the_same_table_and_game():
    got = _node("""
      const same = [1, 77, 4242, 999999].every((n) => JSON.stringify(T.makeTable(n)) === JSON.stringify(T.makeTable(n)));
      const play = (n) => { const g = new R.Game(T.makeTable(n), "saver"); for (let i = 0; i < 240 * 20; i++) g.tick(); return [g.score, g.sim.balls.map((b) => [b.x, b.y])]; };
      out([same, JSON.stringify(play(9)) === JSON.stringify(play(9)), JSON.stringify(T.makeTable(1)) !== JSON.stringify(T.makeTable(2)),
           T.makeTable(5).seed, T.makeTable(1e12).seed <= T.TABLES]);""")
    assert got == [True, True, True, 5, True]


def test_every_table_has_its_parts_and_room_for_the_ball():
    got = _node("""
      const bad = [], looks = {};
      for (let n = 1; n <= 500; n++) {
        const t = T.makeTable(n); looks[t.theme] = (looks[t.theme] || 0) + 1;
        const need = t.bumpers.length >= 3 && t.slings.length === 2 && t.banks.length && t.targets.length >= 3 && t.lanes.length >= 2
          && t.saucer && t.inserts.length >= 15 && t.flippers.length === 2;
        const solid = [...t.bumpers.map((b) => ({ x1: b.x, y1: b.y, x2: b.x, y2: b.y, r: b.r }))];
        let tight = false;
        solid.forEach((a, i) => solid.forEach((b, j) => { if (j > i && T.segGap(a, b) < T.GAP - 0.01) tight = true; }));
        const off = t.inserts.some((o) => o.x < T.LEFT || o.x > T.RIGHT || o.y < 20 || o.y > 560);
        if (!need || tight || off) bad.push([n, !!need, tight, off]);
      }
      out([bad, Object.keys(looks).sort(), Object.values(looks).every((v) => v > 20)]);""")
    assert got[0] == []
    assert got[1] == ["circuit", "city", "desert", "peaks", "sea", "space"] and got[2]


def test_the_ball_stays_on_the_table_and_reaches_everything():
    got = _node("""
      const seen = {}, bad = [];
      for (let n = 1; n <= 24; n++) {
        const t = T.makeTable(n * 31), S = new P.Sim(t), pl = new P.Player(S, n); S.toPlunger();
        let nudges = 0;
        for (let i = 0; i < 240 * 30; i++) {
          pl.step();
          for (const e of S.step()) { seen[e.t] = (seen[e.t] || 0) + 1; if (e.t === "nudge") nudges++; if (e.t === "drain" || e.t === "lost") S.toPlunger(); if (e.t === "lost") bad.push([n, "lost"]); }
          for (const b of S.balls) if (!(b.x > 0 && b.x < T.W && b.y > 0 && b.y < T.H + 40)) bad.push([n, b.x, b.y]);
        }
        if (nudges > 6) bad.push([n, "stuck", nudges]);
      }
      out([bad.slice(0, 5), ["bumper", "sling", "target", "lane", "saucer", "spinner"].filter((k) => !(seen[k] > 5))]);""")
    assert got == [[], []]


def test_a_game_is_three_balls_and_the_tables_that_play_themselves_never_end():
    got = _node("""
      const g = new R.Game(T.makeTable(12), "game"); let t = 0;
      for (; t < 240 * 400 && !g.over; t++) { if (g.sim.waiting()) g.plunger(t % 480 < 400); g.tick(); }
      const over = g.over, score = g.score; g.flip(-1, true); for (let i = 0; i < 240; i++) g.tick();
      const s = new R.Game(T.makeTable(12), "loading"); let least = 9;
      for (let i = 0; i < 240 * 60; i++) { s.tick(); if (i % 240 === 0) least = Math.min(least, s.sim.balls.length); }
      out([over, score > 0 && g.score === score, s.over, s.score > 0]);""")
    assert got == [True, True, False, True]


def test_with_less_motion_no_light_show_plays():
    got = _node("""
      const g = new R.Game(T.makeTable(3), "game", true), h = new R.Game(T.makeTable(3), "game", false);
      g.play("hello"); h.play("hello"); g.spark(10, 10, "#ffffff", 5);
      out([!!g.show, g.sparks.length, !!h.show]);""")
    assert got == [False, 0, True]


def test_the_table_names_are_made_up():
    names = _node("const s = new Set(); for (let n = 1; n <= 2500; n++) s.add(T.makeTable(n).name.join(' ')); out([...s]);")
    with open(os.path.join(ROOT, "docs", "guide", "manufacturers.md"), encoding="utf-8") as f:
        real = " ".join(re.sub(r"[^A-Z0-9]+", " ", f.read().upper()).split())
    assert len(names) >= 100
    assert [n for n in names if " %s " % n in " %s " % real] == []


def test_the_worker_files_touch_no_page_and_no_graphics_card_code():
    for name in ("table.js", "physics.js", "rules.js", "engine.js", "worker.js", "idle.js"):
        src = re.sub(r"//.*", "", _read("js", "arcade", name))
        assert not re.search(r"\b(document|window|localStorage)\b", src), name
    for name in os.listdir(ARCADE):
        assert not re.search(r"webgl|webgpu", _read("js", "arcade", name), re.I), name


def test_the_screensaver_waits_its_turn():
    got = _node("""
      const idle = {}, m = 60000, quiet = { shell: {}, emulate: { vals: { state: "Not running" } }, emulate_jjp: { up: false } };
      out([I.due(10 * m, 0, true, false), I.due(9.9 * m, 0, true, false), I.due(99 * m, 0, false, false), I.due(99 * m, 0, true, true),
           I.occupied(quiet, idle), I.occupied({ shell: { running: true } }, idle),
           I.occupied({ emulate: { vals: { state: "Game running" } } }, idle), I.occupied({ emulate_jjp: { up: true } }, idle),
           I.occupied({ emulate_sam: { busy: true } }, idle),
           ...["menu", "overlay", "playing", "hidden", "still"].map((k) => I.occupied(quiet, { [k]: true }))]);""")
    assert got == [True, False, False, False, False] + [True] * 9


def test_the_starting_screen_never_waits_for_its_table():
    page = _read("index.html")
    main, field = page.index('src="/static/js/main.js"'), page.index('src="/static/js/arcade/bootfield.js"')
    assert main < field and '<script type="module" async src="/static/js/arcade/bootfield.js">' in page
    # the app's own code never loads any of it before it has started
    for name in ("main.js", "shell.js", "core/pageboot.js"):
        assert not re.search(r'^import .*arcade/', _read("js", *name.split("/")), re.M), name
    # and the worker ends with the starting screen, on every way out
    boot = _read("js", "core", "pageboot.js")
    assert "if (el.endField) el.endField();" in boot and boot.count("el.remove()") == 1
    assert "worker.terminate()" in _read("js", "arcade", "field.js")


def test_the_screensaver_can_be_turned_off(tmp_path):
    from tests.webui_harness import web_app
    with web_app(tmp_path) as w:
        assert w.state("shellx").get("screensaver") is True
        w.call("shellx.screensaver", False)
        assert w.state("shellx").get("screensaver") is False and w.app._settings["screensaver"] is False
        w.call("shellx.screensaver", True)
        assert w.state("shellx").get("screensaver") is True
    menu = _read("js", "shell.js")
    assert "Screensaver after 10 minutes" in menu and "Play pinball…" in menu


def test_no_file_is_turned_away_while_the_app_is_busy_starting():
    """The page asks for its scripts all at once. One refused, and the app never comes up in its window."""
    import socket
    from pinball_decryptor.webui.server import _Handler, _Server
    server = _Server(("127.0.0.1", 0), _Handler)      # listening, but nothing is let in yet: the app has the CPU
    callers = []
    try:
        for _ in range(40):
            callers.append(socket.create_connection(server.server_address[:2], timeout=5))
    finally:
        for c in callers:
            c.close()
        server.server_close()
    assert len(callers) == 40
