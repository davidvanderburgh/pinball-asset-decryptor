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
        ("T", "table.js"), ("P", "physics.js"), ("R", "rules.js"), ("I", "idle.js"), ("S", "sound.js"), ("B", "bounce.js"), ("W", "wipe.js")))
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
          && t.saucer && t.inserts.length >= 15 && t.flippers.length >= 2 && t.flippers.length <= 4 && t.mechs.length >= 1;
        const solid = [...t.bumpers.map((b) => ({ x1: b.x, y1: b.y, x2: b.x, y2: b.y, r: b.r }))];
        let tight = false;
        solid.forEach((a, i) => solid.forEach((b, j) => { if (j > i && T.segGap(a, b) < T.GAP - 0.01) tight = true; }));
        const off = t.inserts.some((o) => o.x < T.LEFT || o.x > t.right || o.y < 20 || o.y > 560);
        if (!need || tight || off) bad.push([n, !!need, tight, off]);
      }
      out([bad, Object.keys(looks).sort(), Object.values(looks).every((v) => v > 20)]);""")
    assert got[0] == []
    assert got[1] == ["circuit", "city", "desert", "peaks", "sea", "space"] and got[2]


def test_tables_come_wide_with_more_flippers_and_with_every_special_part():
    got = _node("""
      const n = {}, bad = [], add = (k) => { n[k] = (n[k] || 0) + 1; };
      for (let s = 1; s <= 600; s++) { const t = T.makeTable(s); add((t.wide ? "wide" : "std") + t.flippers.length); t.mechs.forEach(add);
        const ups = t.flippers.filter((f) => f.upper);
        if (t.W !== (t.wide ? 360 : 300) || ups.length !== t.flippers.length - 2) bad.push([s, "size"]);
        if (t.mechs.some((m) => !t[m])) bad.push([s, "part"]);
        // the ramp's wire lane hides neither an upper flipper nor the captive ball
        if (t.ramp) for (const p of t.ramp.pts) {
          if (ups.some((f) => T.segGap({ x1: f.x, y1: f.y, x2: f.x - f.side * Math.cos(f.rest) * f.len, y2: f.y + Math.sin(f.rest) * f.len, r: f.r }, { x1: p[0], y1: p[1], x2: p[0], y2: p[1], r: 6 }) < 0)) bad.push([s, "hidden flipper"]);
          if (t.captive && Math.hypot(p[0] - t.captive.x, p[1] - t.captive.y) < 15) bad.push([s, "hidden ball"]);
        } }
      out([n, bad.slice(0, 5), bad.length]);""")
    assert got[1:] == [[], 0]
    assert all(got[0].get(k, 0) >= 20 for k in ("std2", "std3", "std4", "wide2", "wide3", "wide4", "ramp", "captive", "magnet", "disc")), got[0]


def test_the_special_parts_all_get_played_and_score():
    got = _node("""
      const seen = {}; for (let n = 1; n <= 24; n++) { const g = new R.Game(T.makeTable(n), "game"); let on = false;
        for (let i = 0; i < 240 * 40 && !g.over; i++) { const w = i % 200 < 110; if (w !== on) g.plunger(on = w);
          if (i % 90 === 0) { g.flip(-1, true); g.flip(1, true); } if (i % 90 === 30) { g.flip(-1, false); g.flip(1, false); }
          g.tick(); for (const [k] of g.cues.splice(0)) seen[k] = (seen[k] || 0) + 1; } }
      const g = new R.Game(T.makeTable(5), "saver"); for (let i = 0; i < 240 * 20; i++) g.tick(); const quiet = g.cues.length;
      out([["ramp", "captive", "magnet", "fling", "disc", "flip", "launch", "bumper"].filter((k) => !seen[k]), quiet]);""")
    assert got == [[], 0]


def test_sound_is_off_until_it_is_turned_on_and_uses_no_files():
    page = _read("js", "arcade", "game.js")
    assert 'getItem(ON[k]) === "1"' in page and "if (on.fx || on.music) me.set(on);" in page
    assert not re.search(r"^import .*sound\.js", page, re.M) and 'await import("./sound.js")' in page
    src = _read("js", "arcade", "sound.js")
    assert not re.search(r"fetch|decodeAudio|new Audio|\.(mp3|ogg|wav)|https?:", src)
    for name in ("worker.js", "engine.js", "field.js", "bootfield.js", "bounce.js", "wipe.js", "saver.js"):
        path = os.path.join(ARCADE, name)
        assert not os.path.exists(path) or "sound.js" not in _read("js", "arcade", name), name


def test_every_table_keeps_its_own_tune():
    got = _node("""
      const all = new Set(); let same = true, ok = true;
      for (const k of Object.keys(T.THEMES)) for (let n = 1; n <= 20; n++) { const a = S.tune(k, n), t = JSON.stringify(a); all.add(t); same = same && t === JSON.stringify(S.tune(k, n));
        ok = ok && a.steps.length === 256 && a.steps.filter((s) => s.lead).length > 30 && a.steps.every((s) => [s.lead && s.lead[0], s.bass, s.run].every((x) => x === null || (x > 24 && x < 100))); }
      out([all.size, same, ok]);""")
    assert got == [120, True, True]


def test_the_ball_stays_on_the_table_and_reaches_everything():
    got = _node("""
      const seen = {}, bad = [];
      for (let n = 1; n <= 24; n++) {
        const t = T.makeTable(n * 31), S = new P.Sim(t), pl = new P.Player(S, n); S.toPlunger();
        let nudges = 0;
        for (let i = 0; i < 240 * 30; i++) {
          pl.step();
          for (const e of S.step()) { seen[e.t] = (seen[e.t] || 0) + 1; if (e.t === "nudge") nudges++; if (e.t === "drain" || e.t === "lost") S.toPlunger(); if (e.t === "lost") bad.push([n, "lost"]); }
          for (const b of S.balls) if (!(b.x > 0 && b.x < t.W && b.y > 0 && b.y < T.H + 40)) bad.push([n, b.x, b.y]);
        }
        if (nudges > 6) bad.push([n, "stuck", nudges]);
      }
      out([bad.slice(0, 5), ["bumper", "sling", "target", "lane", "saucer", "spinner"].filter((k) => !(seen[k] > 5))]);""")
    assert got == [[], []]


def test_a_game_is_three_balls_and_the_screensaver_never_ends():
    got = _node("""
      const g = new R.Game(T.makeTable(12), "game"); let t = 0;
      for (; t < 240 * 400 && !g.over; t++) { if (g.sim.waiting()) g.plunger(t % 480 < 400); g.tick(); }
      const over = g.over, score = g.score; g.flip(-1, true); for (let i = 0; i < 240; i++) g.tick();
      const s = new R.Game(T.makeTable(12), "saver"); let least = 9;
      for (let i = 0; i < 240 * 60; i++) { s.tick(); if (i % 240 === 0) least = Math.min(least, s.sim.balls.length); }
      out([over, score > 0 && g.score === score, s.over, s.score > 0]);""")
    assert got == [True, True, False, True]


def test_a_ball_rolls_off_the_inlane_onto_the_flipper_without_a_hop():
    got = _node("""
      const seen = { false: 0, true: 0 }; let worst = 0, over = 0, all = 0;
      for (let n = 1; n <= 30; n++) { const t = T.makeTable(n); for (const l of t.ins) for (const vy of [0, 120, 300]) {
        const S = new P.Sim(t), b = S.addBall(l.x, 430, 0, vy), left = l.x < t.mid, f = t.flippers.find((q) => !q.upper && (q.x < t.mid) === left), dir = left ? 1 : -1;
        const bat = P.flipCap({ ...f, a: f.rest }); let on = false; all++;
        for (let i = 0; i < 720; i++) {
          S.step(); const along = (b.x - f.x) * dir;
          if (!S.balls.includes(b)) break;
          if (along > T.FLIP.len * 0.85) { over++; seen[!!t.wide]++; break; }
          let gap = 1e9; for (const w of [...S.walls, bat]) { const [x, y] = T.segPoint(b.x, b.y, w); gap = Math.min(gap, Math.hypot(b.x - x, b.y - y) - w.r - T.BALL); }
          if (along > -20 && gap < 0.3) on = true;
          if (on) worst = Math.max(worst, gap);
        } } }
      out([worst < 0.5, over === all, seen.true > 5 && seen.false > 5, worst, over, all]);""")
    assert got[:3] == [True, True, True], got


def test_a_soft_pull_lands_in_the_top_lanes():
    got = _node("""
      const at = (p) => { let hit = 0; for (let n = 1; n <= 40; n++) { const S = new P.Sim(T.makeTable(n * 37)); S.toPlunger(); for (let i = 0; i < 120; i++) S.step(); S.plunge(p);
        let h = false; for (let i = 0; i < 600; i++) { for (const e of S.step()) if (e.t === "lane") h = true; const b = S.balls[0]; if (!b || (b.vy > 0 && b.y > 250)) break; } hit += h; } return hit / 40; };
      out([[0.25, 0.3, 0.35, 0.4, 0.45, 0.5].map(at), at(1), P.PULL, [0, .2, .4, .6, .8].every((p) => P.plungeSpeed(p) < P.plungeSpeed(p + .2))]);""")
    assert min(got[0]) >= 0.4 and got[1] == 0 and got[3]
    assert got[2] * 0.25 >= 0.3                          # that quarter of the pull is long enough to hit


def test_the_outlane_guards_stay_clear_of_the_targets():
    got = _node("""
      const low = []; for (let n = 1; n <= 400; n++) { const t = T.makeTable(n), g = t.walls.filter((w) => w.guard);
        if (g.length !== 2 || g.some((w) => w.y2 > 390) || t.targets.some((q) => (q.x1 < 20 || q.x1 > t.right - 20) && q.y2 > 357)) low.push(n); }
      out(low);""")
    assert got == []


def test_another_style_leaves_the_table_and_the_game_alone():
    got = _node("""
      const F = await import(new URL("field.js", "BASE"));
      const bare = (t) => JSON.stringify({ ...t, theme: 0, name: 0, inserts: t.inserts.map((o) => ({ ...o, color: 0 })) }), all = [];
      for (let n = 1; n <= 40; n++) { const t = T.makeTable(n), whole = JSON.stringify(t), first = bare(t);
        const g = new R.Game(t, "game"); g.score = 1234;
        for (const k of F.LOOKS) { T.dress(t, k); g.dress(); all.push(bare(t) === first && g.score === 1234 && (!k || t.theme === k)); }
        T.dress(t, ""); all.push(JSON.stringify(t) === whole); }
      out([all.every(Boolean), F.LOOKS.slice(1).sort().join() === Object.keys(T.THEMES).sort().join()]);""".replace("BASE", "file:///" + ARCADE.replace("\\", "/").lstrip("/") + "/"))
    assert got == [True, True]


def test_style_never_picks_the_look_already_on():
    got = _node("""
      const F = await import(new URL("field.js", "BASE")), kept = {}, seen = [];
      globalThis.localStorage = { getItem: (k) => kept[k] || null, setItem: (k, v) => { kept[k] = v; } };
      for (const made of F.LOOKS.slice(1)) for (const from of F.LOOKS) { kept[F.LOOK] = from;
        for (let i = 0; i < 7; i++) { const was = F.look() || made, now = F.nextLook(made) || made; seen.push(was !== now); } }
      out(seen.every(Boolean));""".replace("BASE", "file:///" + ARCADE.replace("\\", "/").lstrip("/") + "/"))
    assert got is True


def test_a_ball_is_saved_once_so_every_game_ends():
    got = _node("""
      const open = []; for (let n = 1; n <= 40; n++) for (const hold of [0.3, 0.55]) { const g = new R.Game(T.makeTable(n), "game"); let on = false;
        for (let i = 0; i < 240 * 200 && !g.over; i++) { const w = (i / 240) % (hold + 0.3) < hold; if (w !== on) g.plunger(on = w); g.tick(); }
        if (!g.over) open.push([n, hold]); }
      out(open);""")
    assert got == []


def test_the_loading_ball_always_finds_parts_and_never_leaves_the_window():
    got = _node("""
      const bad = [];
      for (const [w, h] of [[467, 300], [333, 213], [640, 325], [233, 167]]) for (let n = 1; n <= 60; n++) {
        const r = new B.Room(w, h, n), hits = []; let out = 0;
        const said = r.hit.bind(r); r.hit = (...a) => { hits.push(1); return said(...a); };
        for (let i = 0; i < 60 * 15; i++) { r.run(1 / 60); const b = r.ball;
          if (!(b.x >= 0 && b.x <= r.w && b.y >= 0 && b.y <= r.h)) out++; }
        if (out || hits.length < 5) bad.push([w, n, out, hits.length]); }
      out(bad);""")
    assert got == []


def test_the_loading_parts_come_in_over_three_seconds_and_never_around_the_ball():
    got = _node("""
      const bad = [];
      for (const [w, h] of [[467, 300], [233, 167]]) for (let n = 1; n <= 80; n++) {
        const r = new B.Room(w, h, n), all = [...r.parts, ...r.lamps], was = new Set();
        if (all.some((p) => r.seen(p) > 0) || r.parts.some((p) => p.solid)) bad.push([n, "there at once"]);
        while (r.time < 5) { r.tick();
          if (r.time > 0.45 && r.time < 0.46 && all.some((p) => r.seen(p) > 0.1)) bad.push([n, "too soon"]);
          for (const p of r.parts) if (p.solid && !was.has(p)) { was.add(p);
            if (r.seen(p) < 0.5) bad.push([n, "felt before it is seen"]);
            if (r.off(p, r.ball.x, r.ball.y) < B.R - 1) bad.push([n, "around the ball"]); }
          if (Math.abs(r.time - 3) < 0.002 && all.some((p) => r.seen(p) < 0.99)) bad.push([n, "late"]); }
        if (was.size < r.parts.length) bad.push([n, "never solid"]); }
      out(bad.slice(0, 9));""")
    assert got == []


def test_the_loading_screen_has_no_animation_that_would_cancel_its_fade_out():
    rule = re.search(r"#page-boot \{[^}]*\}", _read("index.html")).group(0)
    assert "transition: opacity" in rule and "animation:" not in rule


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
    for name in ("table.js", "physics.js", "rules.js", "engine.js", "worker.js", "idle.js", "bounce.js", "themes.js"):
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


def test_the_starting_screen_never_waits_for_its_picture():
    page = _read("index.html")
    main, field = page.index('src="/static/js/main.js"'), page.index('src="/static/js/arcade/bootfield.js"')
    assert main < field and '<script type="module" async src="/static/js/arcade/bootfield.js">' in page
    # the app's own code never loads any of it before it has started
    for name in ("main.js", "shell.js", "core/pageboot.js"):
        assert not re.search(r'^import .*arcade/', _read("js", *name.split("/")), re.M), name
    # and the worker ends with the starting screen, on every way out
    boot = _read("js", "core", "pageboot.js")
    assert "if (el.endField) el.endField();" in boot and boot.count("el.remove()") == 1
    assert ".terminate()" in _read("js", "arcade", "bootfield.js")


def test_the_screensaver_is_off_until_it_is_turned_on(tmp_path):
    from tests.webui_harness import web_app
    with web_app(tmp_path) as w:
        assert w.state("shellx").get("screensaver") is False
        w.call("shellx.screensaver", True)
        assert w.state("shellx").get("screensaver") is True and w.app._settings["screensaver"] is True
        w.call("shellx.screensaver", False)
        assert w.state("shellx").get("screensaver") is False
    assert "Screensaver after 10 minutes" in _read("js", "shell.js")
    assert "screensaver === true" in _read("js", "arcade", "saver.js")


def test_the_gear_menu_has_an_icon_on_every_row_and_the_game_last(tmp_path):
    src, ui = _read("js", "shell.js"), _read("js", "core", "ui.js")
    known = set(re.findall(r"^  (\w+): \[?\"M", ui, re.M))
    menu = src[src.index("export function settingsMenuItems"):]
    menu = menu[:menu.index("\n}\n")]
    rows = re.findall(r"\{ label: [^\n]*", menu)
    rows = [r for r in rows if 'label: "' in r or "GS_IN_BAR" in r]          # the others are the app's own rows, below
    named = [re.search(r'icon: "(\w+)"', r) for r in rows]
    assert len(named) >= 14 and all(named), [r[:60] for r in rows if "icon: " not in r]
    assert {m[1] for m in named} <= known
    assert rows[-1].startswith('{ label: "Play mini-game"')
    from tests.webui_harness import web_app
    with web_app(tmp_path) as w:
        def walk(items):
            for it in items:
                if not (it.get("sep") or it.get("header")):
                    yield it
                    yield from walk(it.get("submenu") or [])
        got = list(walk(w.state("shell")["settings_items"]))
    assert len(got) > 25
    assert [i.get("label") for i in got if i.get("icon") not in known] == []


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


def test_a_pinball_screen_opens_up_from_the_ball_onto_the_app():
    got = _node("""
      const w = 640, h = 400, w1 = new W.Wipe(160, 100, [255, 180, 40]), seen = [];
      const g = { save() {}, restore() {}, fillRect(x, y, a, b) {
        if (this.globalCompositeOperation === "destination-out") for (let j = y; j < y + b; j++) for (let i = x; i < x + a; i++) if (i < w && j < h) this.hole[j * w + i] = 1;
      } };
      for (const f of [0, 0.4, 0.7, 1]) {
        g.hole = new Uint8Array(w * h); w1.draw(g, w, h, f);
        seen.push([g.hole.reduce((a, b) => a + b) / g.hole.length, g.hole[100 * w + 160], g.hole[399 * w + 639]]);
      }
      out(seen);""")
    assert got[0] == [0, 0, 0] and got[3] == [1, 1, 1]
    assert 0 < got[1][0] < got[2][0] < 1
    assert got[1][1] == 1 and got[2][2] == 0        # the ball's place first, the far corner last


def test_both_pinball_screens_leave_the_same_way_and_never_get_stuck():
    boot, saver = _read("js", "arcade", "bootfield.js"), _read("js", "arcade", "saver.js")
    for src in (boot, saver):
        assert '"leave"' in src and '"gone"' in src and "setTimeout(end, 1500)" in src
    assert "fade()" in boot and "calm || document.hidden" in saver
    assert "if (el.leaveField) el.leaveField(end, fade); else fade();" in _read("js", "core", "pageboot.js")
