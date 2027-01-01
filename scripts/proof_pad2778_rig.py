"""PAD-2778 emulator proof: a two-player timed game, then a normal game straight after it.

    python scripts/proof_pad2778_rig.py <out> --slot N --title godzilla_pro|deadpool_pro|king_kong_le|dnd_le|xmen_le|...
        [--minutes 2] [--map] [--tryit] [--film]

The app Writes a card with TIMED GAME ticked at --minutes, and nothing else but the score feed posting to a listener in
the rig's own Linux, and the Emulate tab starts it (--tryit: the stock card with Try it, which wants a mode beside it). Coins, the start menu (or the BALL line where the build's menu takes no
entry), TIMED GAME picked, Start twice: two players. Each player's ball is launched and drained a few times; player 1
also tilts with time left. Once their time is up, one more drain must end the turn. After the game over a normal game is
started and its ball drained: nothing of the timed game may show in it.

--map: the start menu laid out on the Start menu tab, TIMED GAME in a folder PLAY TYPES. --film: 30 screenshots back to
back as a ball is given back (film_NN.png), for the clock's picture.
Saved in <out>: result.json (each check, true or false), mode.log, feed.jsonl, frames.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad2004_rig as M  # noqa: E402

P, say = M.P, M.say
REPO = P.REPO
IMAGES = r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike2"
CARDS = {
    "godzilla_pro": ("godzilla_pro-1_17_0", "1.17"), "godzilla_le": ("godzilla_le-1_17_0", "1.17"),
    "deadpool_pro": ("deadpool_pro-1_16_0", "1.16"), "king_kong_le": ("king_kong_le-1_01_0", "1.01"),
    "king_kong_le3": ("king_kong_le-1_03_0", "1.03"), "dnd_le": ("dungeons_and_dragons_le-1_11_0", "1.11"),
    "bond60": ("james_bond_60th_le-1_11_0", "1.11"), "bond_le": ("james_bond_le-1_06_0", "1.06"),
    "xmen_le": ("uncanny_xmen_le-0_98_0", "0.98"),
}


def arg(name, default=""):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


TITLE, SLOT, MINUTES = arg("--title", "godzilla_pro"), arg("--slot"), int(arg("--minutes", "2"))
STEM, VER = CARDS[TITLE]
KEY = STEM.rsplit("-", 1)[0]
CARDS_DIR = r"C:\tmp\PAD-2778\cards"
PORT_NO = 18770 + int(SLOT or 0)
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-2004", "PAD-2778").replace("PAD-1668", "PAD-2778").replace(
    "    modelog)", "    ids)     python3 modes/newbuild/vmdrive.py ids \"$CFG\" ;;\n"
    "    film)    for i in $(seq -w 1 $3); do bash glshot.sh \"$2/film_$i.png\" >/dev/null; date +%%s.%%N; done ;;\n"
    "    modelog)", 1)
# the rig's own Linux by its address there: the feed takes no 127.0.0.1
HOST = subprocess.run(["wsl", "-d", "PAD-Runtime", "-e", "hostname", "-I"], capture_output=True, text=True).stdout.split()[0]
LISTEN = """
import http.server, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        b = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        open(sys.argv[2], "ab").write(b.replace(b"\\n", b" ") + b"\\n")
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
http.server.HTTPServer(("0.0.0.0", int(sys.argv[1])), H).serve_forever()
"""


def project_of(scratch, card):
    from pinball_decryptor.plugins.stern import practice_menu as PMn, score_feed as SF, service_menu as SM, timed_game as TG
    project = os.path.join(scratch, "timed Extract")
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": VER}, f)
    data = SM.load(project)
    data["on"], data["values"] = [TG.KEY], {TG.KEY: TG.row_default(MINUTES)}
    SM.save(project, data)
    SF.save(project, True, "http://%s:%d/scores" % (HOST, PORT_NO))
    if "--map" in sys.argv:
        tree = [n for n in PMn.load(project) if n["kind"] != "timed"]
        PMn.save(project, tree + [{"name": "PLAY TYPES", "kind": "folder", "items": [PMn.timed_node()]}], [], from_map=True)
    if "--tryit" in sys.argv:                                # Try it wants a mode
        from pinball_decryptor.plugins.stern import block_modes as BM, video_mode_build as VMB
        P.PROJ.make(project, {"godzilla_pro": "Right scoop"}.get(TITLE, "Left orbit"), media=False)
        BM.save(project, P.PROJ.BLOCKS, BM.load(project, P.PROJ.BLOCKS))
        VMB.refresh(project, log=say)
    assert TG.on_card(project), TG.title_refusal(TG.project_title(project))
    return project


class Drive:
    def __init__(self, rig, result):
        self.rig, self.result, self.lines, self.n = rig, result, [], 0

    def read(self):
        new = self.rig.new_lines()
        for ln in new:
            if re.search(r"timed game:|feed|in_game|challenge: |insider", ln):
                say("   |", ln.strip()[-190:])
        self.lines += new
        return new

    def wait(self, pat, secs, since=None, every=None):
        """The first line from *since* (an index of the lines read) that has *pat*; *every* is called while waiting."""
        i = len(self.lines) if since is None else since
        t0 = time.time()
        while True:
            self.read()
            while i < len(self.lines):
                if re.search(pat, self.lines[i]):
                    return self.lines[i]
                i += 1
            if time.time() - t0 > secs:
                say("   (not seen in %d s: %s)" % (secs, pat))
                return None
            if every:
                every()
            time.sleep(1)

    def check(self, name, ok, more=""):
        self.result["checks"][name] = bool(ok)
        say("%s %s %s" % ("PASS" if ok else "FAIL", name, more))
        return bool(ok)

    def shot(self, name):
        self.n += 1
        self.rig.shot("%02d_%s.png" % (self.n, name))


def running(d):
    """Whether the clock runs, by the last thing said of it: many games launch a ball given back on their own."""
    said = [x for x in d.lines if re.search(r"the clock (runs|waits)|time is up|turn is over|ball ended", x)]
    return bool(said) and "the clock runs" in said[-1]


def launch(d, k):
    d.read()
    if running(d):
        return True
    at = len(d.lines)
    d.rig("plunge")
    return d.wait(r"the clock runs", 25, at)


def drain(d, pat, secs=40):
    at = len(d.lines)
    d.rig("drain")
    return d.wait(pat, secs, at)


def left_s(ln):
    m = re.search(r"(\d+) s left", ln or "")
    return int(m.group(1)) if m else None


def turn(d, who, tap, tilt=False, film=False):
    """One player's whole turn; their time as the clock has it."""
    began = len(d.lines)
    got = {"launched": bool(launch(d, None))}
    t0 = time.time()
    tap(4)
    d.shot("p%d_play" % who)
    gave = []
    for n in range(3):
        before = d.lines[:]
        if film and n == 1:
            th = threading.Thread(target=lambda: got.__setitem__("film", d.rig("film", P.win_to_wsl(d.rig.out), 40, timeout=400)))
            th.start()
            time.sleep(1)
        ln = drain(d, r"a ball is given back|ball ended with|turn is over")
        gave.append((ln or "").split("timed game: ")[-1].strip())
        if n == 0:
            d.shot("p%d_given_back" % who)
        time.sleep(3)
        launch(d, None)
        if film and n == 1:
            tap(4)
            th.join()
        tap(5)
        del before
    got["given_back"] = gave
    d.check("p%d_drains_give_the_ball_back" % who, all("a ball is given back" in g for g in gave), gave)
    if tilt:
        at = len(d.lines)
        d.rig("tilt")
        time.sleep(2)
        d.rig("drain")
        ln = d.wait(r"ball ended with|turn is over", 60, at)
        d.check("p%d_tilt_with_time_left_shoots_again" % who, ln and "they shoot again" in ln, ln)
        got["tilt"] = ln
        ok = d.wait(r"player %d, \d+ s left - the clock waits for the launch" % who, 60, at)
        d.check("p%d_same_player_up_after_the_tilt" % who, ok, ok)
        time.sleep(6)
        d.shot("p%d_after_tilt" % who)
        launch(d, None)
    up = d.wait(r"player %d's time is up" % who, MINUTES * 60 + 90, began, lambda: tap(1))
    got["wall_s"] = round(time.time() - t0)
    d.check("p%d_time_runs_out" % who, up, "after %d s of wall time" % got["wall_s"])
    time.sleep(2)
    d.shot("p%d_last_ball" % who)
    ln = drain(d, r"a ball is given back|ball ended with|turn is over", 60)
    if ln and "given back" in ln:                            # the game's own ball save can still be running
        got["own_save"] = ln
        time.sleep(3)
        d.rig("plunge")
        time.sleep(12)
        ln = drain(d, r"a ball is given back|ball ended with|turn is over", 60)
    d.check("p%d_first_drain_after_zero_ends_the_turn" % who, ln and "turn is over" in ln, ln)
    got["over"] = ln
    return got


def pick(d, k):
    """TIMED GAME on the start menu (or on the BALL line), and Start."""
    rig = d.rig
    armed = next((x for x in d.lines if "timed game: armed" in x), "")
    on_line = "BALL line" in armed
    if on_line:
        rig("press", k["start"], 200)
        time.sleep(12)
        rig.shot("menu_lane.png")
    else:
        rig("both", 3500, k["left"], k["right"])
        time.sleep(2)
    d.shot("menu_open")
    got = None
    for step in range(0 if on_line else 40):
        side = "right" if step // 8 % 2 else "left"         # Godzilla steps on with the left one
        if step and not step % 8:                       # the menu closes by itself: open it again
            time.sleep(12)
            rig("both", 3500, k["left"], k["right"])
        at = len(d.lines)
        rig("press", k[side], 150)
        got = d.wait(r"timed game: .+ picked|caption reads TIMED GAME|PLAY TYPES", 1, at)
        if step < 4 and not got:
            rig.shot("step%d.png" % step)
        if got and "PLAY TYPES" in got and "TIMED GAME" not in got and "--map" in sys.argv:
            rig("press", k.get("action", k["start"]), 150)
            got = d.wait(r"timed game: .+ picked|caption reads TIMED GAME", 4, at)
        if got and "TIMED GAME" in got and "no longer" not in got:
            break
        got = None
    if on_line:                                              # the character select's presses must not pick it
        at = len(d.lines)
        for side in ("right", "right", "left"):
            rig("press", k[side], 150)
            time.sleep(1)
        if "action" in k:                                    # the character taken
            rig("press", k["action"], 150)
        time.sleep(4)
        d.read()
        d.check("flipper_presses_do_not_pick_it", not any("TIMED GAME" in x for x in d.lines[at:]))
        rig.shot("menu_before_hold.png")
        at = len(d.lines)
        rig("both", 2000, k["left"], k["right"])
        got = d.wait(r"the BALL line shows TIMED GAME", 5, at)
    time.sleep(1)
    d.shot("menu_timed_game")
    d.check("timed_game_is_on_the_menu", got, got)
    at = len(d.lines)
    if not on_line:
        rig("press", k["start"], 200)
    ok = d.wait(r"timed game: \d+ minute\(s\) for each player", 60, at) if not on_line else got
    time.sleep(3)
    rig("press", k["start"], 200)                            # player 2
    time.sleep(3)
    return ok


def run(rig, result):
    d = Drive(rig, result)
    ln = d.wait(r"timed game: (armed|off|on the start menu)", 1200, 0)
    ln = d.wait(r"timed game: (armed|off)", 30, 0)
    if not d.check("armed", ln and "armed" in ln, ln):
        return
    time.sleep(45)
    ids = dict(re.findall(r"(\w+)=(\d+)", rig("ids")))
    k = {n: int(v) for n, v in ids.items()}
    k.setdefault("start", 36)
    names = dict((int(a), b) for a, b in re.findall(r"^(\d+) (.+)$", rig("names"), re.M))
    for side in ("left", "right"):                      # Godzilla Pro's ids leave them out: by name, else Stern's usual ones
        named = [i for i, n in names.items() if re.search(side + r" flipper( button)?$", n, re.I)]
        k.setdefault(side, named[0] if named else {"left": 60, "right": 59}[side])
    taps = [i for i, n in names.items() if re.search(r"BUMPER|SLING", n)] or [i for i, n in names.items() if "TARGET" in n]
    say("switches", k, "taps", [names[i] for i in taps])
    turn_n = [0]

    def tap(n):
        for _ in range(n):
            rig("press", taps[turn_n[0] % len(taps)], 40)
            turn_n[0] += 1
            time.sleep(0.5)
    for _ in range(4):
        rig("coin")
    time.sleep(3)
    d.shot("attract")
    began = pick(d, k)
    d.check("game_began_timed", began, began)
    if not began:
        return
    time.sleep(5)
    d.shot("p1_waiting")
    result["p1"] = turn(d, 1, tap, tilt="--no-tilt" not in sys.argv, film="--film" in sys.argv)
    ln = d.wait(r"player 2, \d+ s left - the clock waits for the launch", 90, len(d.lines) - 6)
    d.check("p2_gets_their_own_minutes", ln and (left_s(ln) or 0) >= MINUTES * 60 - 1, ln)
    time.sleep(5)
    d.shot("p2_waiting")
    at = len(d.lines)
    result["p2"] = turn(d, 2, tap)
    ln = d.wait(r"timed game: over|in_game 1 -> 0", 120, at)
    d.check("game_over_after_both", ln, ln)
    time.sleep(25)
    d.shot("game_over")
    for _ in range(10):                                      # initials, if the game asks for them
        rig("press", k["start"], 150)
        time.sleep(1)
    time.sleep(30)
    d.read()
    feed = [json.loads(x) for x in open(result["feed_file"], encoding="utf-8")] if os.path.exists(result["feed_file"]) else []
    timed = [f for f in feed if f.get("game_type") == "timed"]
    if "--tryit" in sys.argv:                                # Try it posts nowhere: the card names the game all the same
        d.check("named_a_timed_game", any("score feed: this game is a timed game" in x for x in d.lines))
    else:
        d.check("feed_says_timed", timed and timed[-1].get("minutes") == MINUTES and len(timed[-1].get("scores", [])) == 2,
                {x: timed[-1].get(x) for x in ("game_type", "minutes", "scores", "challenge")} if timed else feed)
    at = len(d.lines)                                        # a normal game straight after
    for _ in range(2):
        rig("coin")
    rig("press", k["start"], 200)
    d.wait(r"in_game 0 -> 1", 40, at)
    time.sleep(10)
    rig("plunge")
    time.sleep(3)
    tap(3)
    time.sleep(20)                                           # the game's own ball save over
    tap(2)
    d.shot("normal_game")
    rig("drain")
    time.sleep(20)
    d.read()
    d.shot("normal_game_ball_2")
    stray = [x for x in d.lines[at:] if re.search(r"timed game: (player|\d+ minute)|this is a timed game", x)]
    d.check("normal_game_has_nothing_of_it", not stray, stray[:3])


def main():
    out = os.path.abspath(sys.argv[1])
    if SLOT not in ("0", "1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot taken for PAD-2778, not %r" % SLOT)
        return 2
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, REPO)
    card = next(os.path.join(IMAGES, n) for n in os.listdir(IMAGES) if n.startswith(STEM) and n.endswith(".raw"))
    feed = os.path.join(out, "feed.jsonl")
    if os.path.exists(feed):
        os.remove(feed)
    result = {"card": os.path.basename(card), "minutes": MINUTES, "map": "--map" in sys.argv, "checks": {}, "feed_file": feed}
    rig = P.Rig(SLOT, out)
    scratch = P.rig_scratch.make("PAD-2778rig-")
    project = project_of(scratch, card)
    tryit = "--tryit" in sys.argv
    if not tryit:
        from pinball_decryptor.plugins.stern import engine
        made = os.path.join(CARDS_DIR, "pad2778_%s.raw" % TITLE)
        os.makedirs(CARDS_DIR, exist_ok=True)
        if "--reuse" not in sys.argv:
            with open(os.path.join(out, "write.log"), "w", encoding="utf-8") as f:
                engine.write_image(card, project, made, log=lambda m, *a, **k: f.write(str(m) + "\n"), update=False)
        say("card written")
        card = made
    listen = os.path.join(out, "listen.py")
    with open(listen, "w", newline="\n") as f:
        f.write(LISTEN)
    side = subprocess.Popen(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "timeout", "5400", "python3", P.win_to_wsl(listen),
                             str(PORT_NO), P.win_to_wsl(feed)], env=dict(os.environ, MSYS_NO_PATHCONV="1"))
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch2778.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes, "emulate_card": card,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "1",
           "PAD_SLOT": SLOT, "PAD_TICKET": "", "PAD_LABEL": "PAD-2778", "PAD_HIDDEN": "1", "PAD_AUDIO": "0",
           "PAD_GL_WIN_EVERY": "1"}
    proc, url = P.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    api, state = P.webui_shot.api, P.webui_shot.state
    old = rig("modelog")                                     # the slot's last game's, there until this card has loaded
    try:
        api(url, "ui.pick_manufacturer", "stern")
        api(url, "ui.select_tab", "modes" if tryit else "emulate")
        time.sleep(3)
        api(url, "modes.tryit" if tryit else "emulate.toggle")
        t0, last, ts = time.time(), None, {}
        while time.time() - t0 < 2400:
            full = state(url)
            em = full.get("emulate", {}) or {}
            ts = ((full.get("modes", {}) or {}).get("tryit") or {}) if tryit else {
                "state": "live" if em.get("up") and "timed game: " in rig("modelog") and rig("modelog") != old else "starting",
                "reason": str(em.get("status") or em.get("note") or "")}
            now = (ts.get("state"), (ts.get("reason") or "")[:200])
            if now != last:
                say("%5ds %s" % (time.time() - t0, now))
                last = now
            if ts.get("state") in ("live", "ended", "failed"):
                break
            time.sleep(5)
        result["tryit"] = {"state": ts.get("state"), "reason": ts.get("reason")}
        if ts.get("state") == "live":
            run(rig, result)
    finally:
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))
        ok = bool(result["checks"]) and all(result["checks"].values()) and "normal_game_has_nothing_of_it" in result["checks"]
        result["ok"] = ok
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1, default=str)
        try:
            api(url, "ui.select_tab", "emulate")
            st = state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                api(url, "emulate.toggle")
                time.sleep(20)
        except Exception as e:                               # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        side.terminate()
        say("rig after:", rig("ps").strip() or "(nothing running)")
        say("RESULT", TITLE, "OK" if ok else "NOT OK", [n for n, v in result["checks"].items() if not v])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
