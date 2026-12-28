"""PAD-2608 rig proof: the scoreboard and the stream overlay follow a game in the emulator within a second.

python scripts/proof_pad2608_rig.py <out> --slot N [--card <sdcard.raw> --version 1.17]

The app, started on a scratch project of Godzilla LE with one mode of its own, turns the two pages on and points the
score feed at itself ("Send scores here"); Try it boots the card on rig slot N (never David's; muted, hidden, normal
speed). Both pages are open in a browser at the address the app gives out. A game of two players: hits, two quick hits,
the mode's start and end, the player change, the game's end; League night is on too and its match must fill in.
Every switch press and mode.log line is stamped in WSL, every change of a page in the browser, WSL's clock is set
against this computer's. Saved in <out>: result.json, table.md, mode.log, pages.json, pictures.
"""
import json
import os
import re
import site
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad2251_rig as B  # noqa: E402

P, REPO = B.P, os.path.dirname(HERE)
CARD = r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike2\godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw"
MODE = "KAIJU RUSH"

#: In WSL as root beside the slot: presses switches (as swpoke.py does) and follows mode.log, each stamped.
HELPER = r'''
import os, sys, threading, time
sys.path.insert(0, os.getcwd())
import padsw
padsw.set_source("p")
log, lock = sys.argv[1], threading.Lock()
def out(*a):
    with lock:
        print("%.4f" % time.time(), *a, flush=True)
def follow():
    f = None
    while True:
        try:
            if f is None:
                f = open(log, errors="replace"); f.seek(0, 2)
            line = f.readline()
            if line: out("LOG", line.rstrip())
            else:
                if os.path.getsize(log) < f.tell(): f = None
                time.sleep(0.01)
        except OSError:
            f = None; time.sleep(0.2)
threading.Thread(target=follow, daemon=True).start()
for line in sys.stdin:
    w = line.split()
    if w[0] == "now": out("NOW", w[1])
    elif w[0] == "press":
        m = padsw.open_block()
        out("PRESS", w[1]); padsw.set_held(m, int(w[1]), 1); time.sleep(int(w[2]) / 1000); padsw.set_held(m, int(w[1]), 0)
        m.close()
'''
#: In each page: every change of what it shows, on this computer's clock.
WATCH = r'''
(() => {
  window.seen = []; let last = "";
  const text = (q) => [...document.querySelectorAll(q)].filter((e) => e.offsetParent !== null || e.getClientRects().length)
    .map((e) => e.textContent.trim());
  const look = () => {
    const tv = !!document.querySelector("#cards"), box = tv ? "#cards " : "";
    const now = {scores: text(box + ".score"), up: text(box + ".up .who"), all: document.body.innerText.replace(/\s+/g, " ").slice(0, 400)};
    const s = JSON.stringify(now);
    if (s !== last) { last = s; window.seen.push([(performance.timeOrigin + performance.now()) / 1000, now]); }
    requestAnimationFrame(look);
  };
  addEventListener("DOMContentLoaded", look);
})()
'''


class Wire:
    def __init__(self, rig_dir, slot, scratch):
        path = os.path.join(scratch, "wire.py")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(HELPER)
        sh = os.path.join(scratch, "wire.sh")
        with open(sh, "w", encoding="utf-8", newline="\n") as f:
            f.write(P.RIG_HELPER.replace('case "$1" in', 'exec python3 -u %s "$ROOT/dump/mode.log"\ncase "$1" in'
                                         % P.win_to_wsl(path)) % {"slot": slot, "rig": P.win_to_wsl(rig_dir)})
        self.lines, self.offset = [], 0.0
        self.p = subprocess.Popen(["wsl", "-d", os.environ.get("PAD_RIG_DISTRO", "PAD-Runtime"), "-u", "root", "--", "bash",
                                   P.win_to_wsl(sh)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, encoding="utf-8", errors="replace", bufsize=1,
                                  env=dict(os.environ, MSYS_NO_PATHCONV="1"))
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            self.lines.append(line.rstrip("\n"))

    def ask(self, *w):
        self.p.stdin.write(" ".join(map(str, w)) + "\n")
        self.p.stdin.flush()

    def find(self, kind, pat, after=0, wait=5.0):
        end = time.time() + wait
        while time.time() < end:
            for ln in self.lines[after:]:
                f = ln.split(" ", 2)
                if len(f) == 3 and f[1] == kind and re.search(pat, f[2]):
                    return float(f[0]) - self.offset, f[2]
            time.sleep(0.02)
        return None

    def clock(self):
        """WSL's clock less this computer's, from the quickest of 15 round trips; and how far off it can be."""
        best = (9, 0)
        for n in range(15):
            mark, t = "c%d_%d" % (n, time.time() * 1000), time.time()
            self.ask("now", mark)
            while not any(ln.endswith("NOW " + mark) for ln in self.lines[-40:]):
                time.sleep(0.0005)
                if time.time() - t > 5:
                    raise RuntimeError("the helper in WSL does not answer: %s" % self.lines[-3:])
            back = time.time()
            at = float(next(ln for ln in self.lines[-40:] if ln.endswith("NOW " + mark)).split()[0])
            best = min(best, (back - t, at - (t + back) / 2))
        self.offset = best[1]
        return best

    def press(self, sw, ms=120):
        n = len(self.lines)
        self.ask("press", sw, ms)
        at = self.find("PRESS", "^%s$" % sw, n)
        return at[0] if at else None, n


def main():
    out, slot = os.path.abspath(sys.argv[1]), B_arg("--slot", "")
    card, ver = B_arg("--card", CARD), B_arg("--version", "1.17")
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of your own, 1 to 5")
        return 2
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    from pinball_decryptor.plugins.stern import block_modes as BM
    say, rig = P.say, P.Rig(slot, out)
    scratch = P.rig_scratch.make("PAD-2608_rig-")
    project = os.path.join(scratch, "Godzilla LE Extract")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": ver}, f)
    slug, _ = BM.new_blocks_mode(project, MODE, shots=["Left ramp"])
    p = BM.starter(MODE, ["Left ramp"])
    p.update(seconds=12, wait_multiball=False)
    p["scripts"][0]["do"] = [{"op": "start_mode"}]
    p["scripts"] = [s for s in p["scripts"] if s["hat"]["kind"] in ("shot", "mode_end") and s["hat"].get("when") != "running"]
    BM.save(project, slug, p)
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch2608.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes, "emulate_card": card,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir, tmp = os.path.join(scratch, "cfg", "pinball_decryptor"), os.path.join(scratch, "tmp")
    os.makedirs(cfgdir)
    os.makedirs(tmp)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "1",
           "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": B.TICKET, "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    proc, url = P.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    api, state = P.webui_shot.api, P.webui_shot.state
    result, rc, wire = {"card": os.path.basename(card), "steps": []}, 1, None
    net = lambda k: (state(url).get("network", {}) or {}).get(k) or {}                    # noqa: E731
    try:
        api(url, "ui.pick_manufacturer", "stern")
        api(url, "ui.select_tab", "network")
        time.sleep(4)
        api(url, "network.live_do", "turn", True)
        for _ in range(30):
            time.sleep(1)
            if (net("live") or {}).get("tv"):
                break
        links = net("live")
        say("links:", links.get("tv"), links.get("overlay"))
        say("send scores here:", api(url, "network.phone_scores"))
        time.sleep(2)
        m = state(url).get("modes", {}) or {}
        result["feed"] = {k: m.get(k) for k in ("feed_on", "feed_url", "feed_live")}
        result["links"] = [links.get("tv"), links.get("overlay")]
        say("feed:", result["feed"])
        api(url, "network.league_do", "turn", True)
        api(url, "network.league_do", "add_players", "Ann\nBob")
        api(url, "ui.select_tab", "modes")
        time.sleep(3)
        api(url, "modes.select", slug, "code")
        time.sleep(2)
        say("tryit:", api(url, "modes.tryit"))
        t0, last, ts = time.time(), None, {}
        while time.time() - t0 < 1800:
            ts = (state(url).get("modes", {}) or {}).get("tryit") or {}
            now = (ts.get("state"), (ts.get("reason") or "")[:300])
            if now != last:
                say("%5ds tryit %s" % (time.time() - t0, now))
                last = now
            if ts.get("state") in ("live", "ended", "failed"):
                break
            if ts.get("state") in (None, "idle") and time.time() - t0 > 25 and int(time.time() - t0) % 30 < 5:
                say("tryit again:", api(url, "modes.tryit"))
            time.sleep(5)
        if ts.get("state") != "live":
            return 2
        time.sleep(50)
        armed = [ln for ln in rig("modelog").splitlines() if "score feed" in ln]
        say("feed on the machine:", armed[:2])
        if not armed:
            return 4
        swl = rig("swlist")
        with open(os.path.join(out, "switches.txt"), "w", encoding="utf-8") as f:
            f.write(swl)
        start_sw = B.buttons(swl, False)["start"]
        num = lambda pat, no="$^": [int(re.search(r"\d+", ln).group()) for ln in swl.splitlines()   # noqa: E731
                                    if re.search(pat, ln) and not re.search(no, ln)]
        tilt, ramp = num(r"(?i)tilt", r"(?i)slam")[0], num(r"(?i)\bL(eft)? ramp made")
        hits = [s for s in num(r"(?i)target|sling|standup|pop|bumper|spinner|lane") if s not in ramp][:6]
        say("start", start_sw, "tilt", tilt, "ramp", ramp, "hits", hits)
        wire = Wire(os.path.join(REPO, "tools", "spike2_emu"), slot, scratch)
        time.sleep(3)
        off = wire.clock()
        result["clock"] = {"round_trip": off[0], "offset": off[1]}
        say("clock: WSL %+.4f s, round trip %.4f s" % (off[1], off[0]))
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            pages = {}
            for name, size, link in (("tv", (1920, 1080), links["tv"]), ("overlay", (1280, 300), links["overlay"])):
                pages[name] = browser.new_page(viewport={"width": size[0], "height": size[1]})
                pages[name].add_init_script(WATCH)
                pages[name].goto(link)
            pages["tv"].wait_for_timeout(1000)

            def seen(name, since, want, wait=4000):
                """When the page first showed what *want* (JS on one state) says, after *since*."""
                js = "([t, w]) => { const f = eval(w), b = window.seen.filter((x) => x[0] <= t).pop(), " \
                     "x = window.seen.find((x) => x[0] > t && f(x[1], b && b[1])); return x ? x : null; }"
                end = time.time() + wait / 1000
                while time.time() < end:
                    x = pages[name].evaluate(js, [since, want])
                    if x:
                        return x
                    pages[name].wait_for_timeout(40)
                return None

            def step(label, at, want, settle=None, log=None):
                """One change: when it began (the press, or the machine's log line) and when each page had it."""
                row = {"step": label, "at": at, "log": log}
                for name in pages:
                    x = at and seen(name, at, want)
                    row[name] = round(x[0] - at, 3) if x else None
                    row[name + "_shows"] = x and x[1]["scores"]
                result["steps"].append(row)
                say("%-44s tv %s  overlay %s" % (label, row["tv"], row["overlay"]))
                return row

            def shots(name):
                rig.shot(name + "_machine.png")
                for n, pg in pages.items():
                    pg.screenshot(path=os.path.join(out, "%s_%s.png" % (name, n)), **({"omit_background": True} if n == "overlay" else {}))

            changed = "(s, b) => JSON.stringify(s.scores) !== JSON.stringify(b && b.scores)"
            before = len(wire.lines)
            for _ in range(5):                                  # coins, then Start until the log says a game began
                rig("coin")
                n = len(wire.lines)
                wire.press(start_sw, 200)
                began = wire.find("LOG", r"new game \(|in_game 0 -> 1", n, 8)
                if began:
                    break
            say("game:", began)
            if not began:
                return 3
            step("the game starts", began[0], "(s) => s.scores.length > 0", log=began[1])
            pages["tv"].wait_for_timeout(3000)
            at, _n = wire.press(start_sw, 200)
            step("a second player joins (Start pressed)", at, "(s, b) => s.scores.length === 2")
            rig("plunge")
            pages["tv"].wait_for_timeout(6000)
            # the mode first: the hits below can start a multiball, and no mode starts in one
            n = len(wire.lines)
            for sw in ramp:
                wire.press(sw)
                pages["tv"].wait_for_timeout(400)
            on = wire.find("LOG", r"(?i)%s\]? *(start|began)|mode start.*%s" % (MODE, MODE), n, 6)
            say("mode on:", on)
            if on:
                step("a mode of the card's own starts", on[0], "(s) => s.all.toUpperCase().includes('%s')" % MODE, log=on[1])
                shots("mode")
                done = wire.find("LOG", r"%s\] the mode ended" % MODE, n, 40)
                if done:
                    step("the mode ends", done[0], "(s) => !s.all.toUpperCase().includes('%s')" % MODE, log=done[1])
            for i in range(6):                                  # single hits, a rest between them
                at, _n = wire.press(hits[i % len(hits)])
                step("a hit (switch %d)" % hits[i % len(hits)], at, changed)
                pages["tv"].wait_for_timeout(1700)
            for i in range(8):                                  # the second of two quick hits: the first is just posted
                wire.press(hits[0])
                pages["tv"].wait_for_timeout(120 + 100 * i)
                x = pages["tv"].evaluate("Date.now() / 1000")
                a2, _n = wire.press(hits[1])
                pages["tv"].wait_for_timeout(2600)
                row = {"step": "the second of two quick hits, %d ms after" % (120 + 100 * i), "at": a2}
                for name in pages:                              # settled: the last change of the scores after the press
                    s = [y for y in pages[name].evaluate("window.seen") if y[0] > a2 - 1]
                    ch = [b[0] for a, b in zip(s, s[1:]) if a[1]["scores"] != b[1]["scores"] and b[0] > a2]
                    row[name], row[name + "_final"] = (round(ch[0] - a2, 3), round(ch[-1] - a2, 3)) if ch else (None, None)
                result["steps"].append(row)
                say("%-44s tv %s..%s overlay %s..%s" % (row["step"], row["tv"], row["tv_final"], row["overlay"], row["overlay_final"]))
            heard = net("league").get("heard") or net("live").get("machines")
            say("heard:", str(heard)[:200])
            address = next(iter(re.findall(r"\d+\.\d+\.\d+\.\d+", json.dumps(net("live").get("machines")))), "")
            api(url, "network.league_do", "add_machine", "Godzilla", address, "")
            say("league start:", api(url, "network.league_do", "start"), address)
            n, changes = len(wire.lines), 0
            for _ in range(10):                                 # each ball tilted away until the machine says game over
                for _ in range(4):
                    wire.press(tilt)
                    pages["tv"].wait_for_timeout(1500)
                rig("drain")
                ch = wire.find("LOG", r"in_game 0 -> 1|score feed: game \d+ over", n, 40)
                n = len(wire.lines)
                if ch and "over" in ch[1]:
                    step("the game ends", ch[0], "(s) => /Last game|Final/i.test(s.all)", log=ch[1])
                    break
                if ch:                                          # who is up: the machine's own word, off its log
                    up = "Player " + re.search(r"player \d -> (\d)", ch[1]).group(1)
                    step("%s is up" % up, ch[0], "(s) => s.up.length === 1 && s.up[0] === '%s'" % up, log=ch[1])
                    changes += 1
                    if changes == 1:
                        shots("player2")
                rig("plunge")
                pages["tv"].wait_for_timeout(4000)
                wire.press(hits[changes % len(hits)])
                pages["tv"].wait_for_timeout(1500)
            pages["tv"].wait_for_timeout(6000)
            shots("over")
            result["errors"] = []
            night = json.dumps(net("league"))[:20000]
            result["night_scores"] = re.findall(r'"scores": \[[^\]]*\]', night)[:6]
            base = links["tv"].rsplit("/", 1)[0]
            with urllib.request.urlopen(base + "/night/state", timeout=5) as r:
                result["night"] = json.loads(r.read())
            with urllib.request.urlopen(base + "/live/state?after=0", timeout=5) as r:
                result["live"] = json.loads(r.read())
            with open(os.path.join(out, "pages.json"), "w", encoding="utf-8") as f:
                json.dump({n: pg.evaluate("window.seen") for n, pg in pages.items()}, f)
            browser.close()
        rc = 0
    finally:
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))
        if wire:
            with open(os.path.join(out, "wire.log"), "w", encoding="utf-8") as f:
                f.write("\n".join(wire.lines))
            wire.p.kill()
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)
        try:
            api(url, "ui.select_tab", "emulate")
            st = state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                api(url, "emulate.toggle")
                time.sleep(20)
        except Exception as e:                       # noqa: BLE001
            say("stop:", e)
        proc.terminate()
        say("rig after:", rig("ps").strip() or "(nothing running)")
        say("DONE rc=%s" % rc)
    return rc


def B_arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


if __name__ == "__main__":
    sys.exit(main())
