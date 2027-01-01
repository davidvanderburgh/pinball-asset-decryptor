"""PAD-2554 emulator proof: the app's own Let a bot play it, on a rig slot.

    python scripts/rig_pad2554.py <out dir> --modes a,b,c [--plays 20] [--skill average] [--card <raw image>] [--ver 1.17]
                                  [--speed 4] [--who PAD-n] [--seed N] [--maser "<shot name>"] [--right "<shot name>"]
                                  [--watch N] [--unwatch N]   (Watch it play ticked / unticked at play N)

Serves the app from this tree on scratch settings with a scratch project holding three modes, then lets the bot play each:
a can be finished, b needs the Maser target at a stage that never comes, c has no clock and no End block. The first press
has to start the emulator by itself. Writes <out>/<mode>.json (what the page showed), <mode>-running.json,
<mode>.field.json and <mode>.games.json (what the games are drawn from) and <mode>.mode.log (the game's own log of those plays). Hidden and muted. Ends by itself.

--balance <mode>:<target percent>[:scores] (PAD-2665): Balance it, take everything offered, let the bot play the mode as it
is then, and press Balance once more (nothing to change). Writes <mode>-balance.json, <mode>-offer.json, <mode>-fresh.json
and <mode>-again.json. The mode "h" asks for more ramps than its time has room for.

With --keep the emulator is started by Try it and stays up: each "<mode> <plays> <skill>" written to <out>/next is played
(the bot then uses the run it finds), until <out>/stop is there.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rig_pad2338 as R  # noqa: E402  (its slot helpers and the rig helper)

R.P.RIG_HELPER = R.P.RIG_HELPER.replace(
    "    modelog) cat", "    botlog)  cat \"$ROOT/dump/modebot.log\" 2>/dev/null ;;\n    modelog) cat")

P, webui_shot, rig_scratch, say, arg = R.P, R.webui_shot, R.rig_scratch, R.say, R.arg
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-2338", arg("--who", "PAD-2554"))
LABEL = arg("--who", "PAD-2664")         # an OPEN ticket: a closed one's rigs are stopped. Two runs at once need two names
WHO = (LABEL, "a bot plays a Blocks mode")


def num(v):
    return {"k": "num", "v": v}


def programs(maser, right="Right ramp"):
    """name -> program: the same three stages, one number apart, and a mode nothing ends."""
    def is_(v, n):
        return {"k": "cmp", "op": "=", "a": {"k": "var", "name": v}, "b": num(n)}

    def set_(v, n):
        return {"op": "set", "var": v, "value": num(n)}

    def shot(name, *do):
        return {"hat": {"kind": "shot", "shot": name, "when": "running"}, "do": list(do)}

    def score(n):
        return {"op": "score", "points": num(n)}

    def stages(name, last):
        return {"name": name, "seconds": 60, "vars": [{"name": "stage", "reset": "mode"}], "timers": [], "scripts": [
            {"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [{"op": "start_mode"}]},
            shot("Left ramp", {"op": "if", "cond": is_("stage", 0), "then": [set_("stage", 1), score(1000000)]}),
            shot(right, {"op": "if", "cond": is_("stage", 1), "then": [set_("stage", 2), score(2000000)]}),
            shot(maser, {"op": "if", "cond": is_("stage", last), "then": [score(5000000), {"op": "end_mode", "won": True}]})]}

    # "d": hard, but it can be finished: the first two shots three times over before the last one, in 90 seconds
    chain = [("Left ramp", 0), (right, 1), ("Left ramp", 2), (right, 3), ("Left ramp", 4), (right, 5)]
    hard = {"name": "HARD ONE", "seconds": 90, "vars": [{"name": "stage", "reset": "mode"}], "timers": [], "scripts": [
        {"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [{"op": "start_mode"}]},
        *[shot(name, {"op": "if", "cond": is_("stage", n), "then": [set_("stage", n + 1), score(500000)]})
          for name, n in chain],
        shot(maser, {"op": "if", "cond": is_("stage", 6), "then": [score(5000000), {"op": "end_mode", "won": True}]})]}

    # "h" (PAD-2665): the right ramp again and again, too often for the time it has
    rush = {"name": "RAMP RUSH", "seconds": 40, "vars": [{"name": "ramps", "reset": "mode"}], "timers": [], "scripts": [
        {"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [{"op": "start_mode"}]},
        shot(right, {"op": "change", "var": "ramps", "by": num(1)}, score(500000),
             {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": {"k": "var", "name": "ramps"}, "b": num(12)},
              "then": [score(5000000), {"op": "end_mode", "won": True}]})]}

    return {"h": rush, "a": stages("CAN DO", 2), "b": stages("CANNOT", 3), "d": hard,
            "c": {"name": "NO END", "seconds": 0, "vars": [], "timers": [], "scripts": [
                {"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [{"op": "start_mode"}]},
                shot(right, score(1000))]}}


def main():
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    out = os.path.abspath(sys.argv[1])
    card = arg("--card", r"E:\PAD-2443-cards\godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw")
    os.makedirs(out, exist_ok=True)
    m = re.search(r"slot=([1-5])", R.riglock("take", "--any", *WHO))
    if not m:
        print("refused: no rig slot for PAD-2554")
        return 2
    slot = m.group(1)
    say("slot", slot)
    done = threading.Event()

    def keep():
        while not done.wait(60):
            R.riglock("use", slot, *WHO)
    threading.Thread(target=keep, daemon=True).start()
    rig = P.Rig(slot, out)
    scratch = rig_scratch.make("PAD-2554-rig-")
    project = os.path.join(scratch, "Bot Extract")
    os.makedirs(project)
    from pinball_decryptor.plugins.stern import block_modes as BM
    slugs = {}
    for key, prog in programs(arg("--maser", "Maser target"), arg("--right", "Right ramp")).items():
        slugs[key] = BM.new_blocks_mode(project, prog["name"], example="ramps")[0]
        BM.save(project, slugs[key], BM.normalize(prog))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": arg("--ver", "1.17")}, f)
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        more = "import pinball_decryptor.core.mode_bot as MB\nMB.SPEED = %d\n" % int(arg("--speed", "4"))
        if arg("--seed"):
            more += "import time\ntime.time_ns = lambda: %d\n" % int(arg("--seed"))
        body = P.LAUNCHER % P.REPO
        at = body.index("sys.path.insert")
        at = body.index("\n", at) + 1
        f.write(body[:at] + more + body[at:])
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes, "emulate_card": card,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfg = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfg, exist_ok=True)
    with open(os.path.join(cfg, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(out, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "", "PAD_SLOT": slot,
           "PAD_TICKET": "", "PAD_LABEL": LABEL, "PAD_HIDDEN": "1", "PAD_AUDIO": "0",
           "PAD_BOT_GAMES": arg("--games", "")}     # PAD-2664: one number of games against another; none: the app's own
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)

    def modes():
        return webui_shot.state(url).get("modes", {}) or {}

    def save(name, what):
        with open(os.path.join(out, name), "w", encoding="utf-8") as f:
            json.dump(what, f, indent=1)

    at_n, _sep, at_what = arg("--at", "0:").partition(":")        # --at <plays>:stop|dead|kill
    at_n = int(at_n)

    def play(key, plays, skill):
        nonlocal at_n
        webui_shot.api(url, "modes.select", slugs[key], "code")
        time.sleep(2)
        say(key, "press:", str(webui_shot.api(url, "modes.bot_start", plays, skill))[:200])
        t0, last, half = time.time(), None, False
        while time.time() - t0 < 5400:
            b = modes().get("bot") or {}
            now = (b.get("state"), b.get("n"), (b.get("text") or "")[:200])
            if now != last:
                say("%4ds %s" % (time.time() - t0, now))
                last = now
            if at_n and b.get("state") == "playing" and ((b.get("report") or {}).get("plays") or 0) >= at_n:
                at_n = 0                                     # PAD-2664: what goes wrong in the middle of it
                say("AT", at_what)
                if at_what == "stop":
                    say(webui_shot.api(url, "modes.bot_stop"))
                elif at_what == "dead":
                    subprocess.run(["taskkill", "/F", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL)
                    return
                else:                                        # an extra game's program, killed on its rig
                    subprocess.Popen(["wsl.exe", "-d", "PAD-Runtime", "-u", "root", "-e", "bash", "-c",
                                      r"for p in $(pidof game); do tr '\0' '\n' < /proc/$p/environ | grep -qx "
                                      "PAD_LABEL=%s-bot && kill -9 $p && echo killed $p && break; done" % LABEL])
            if b.get("state") == "playing" and not half and ((b.get("report") or {}).get("plays") or 0) >= 8:
                half = True
                save(key + "-running.json", b)
            if b.get("state") in ("done", "failed", "stopped"):
                break
            for at, on in ((arg("--watch"), True), (arg("--unwatch"), False)):
                if at and b.get("n") == int(at) and b.get("watch") is not on:
                    say("watch", on, webui_shot.api(url, "modes.bot_watch", on))
            time.sleep(1)
        save(key + ".json", b)
        # PAD-2613: the picture the games are drawn on, and each game with its paths
        save(key + ".field.json", webui_shot.api(url, "modes.bot_field"))
        save(key + ".games.json", [webui_shot.api(url, "modes.bot_game", p["n"])
                                   for p in (b.get("report") or {}).get("rows") or []])
        with open(os.path.join(out, key + ".mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))
        with open(os.path.join(out, key + ".bot.log"), "w", encoding="utf-8") as f:
            f.write(rig("botlog"))
        rep = b.get("report") or {}
        say(key, b.get("state"), json.dumps({k: v for k, v in rep.items() if k != "rows"})[:1500])

    def until_done(what, t0=None):
        t0, last, seen = t0 or time.time(), None, None
        while time.time() - t0 < 5400:
            b = modes().get("bot") or {}
            n = b.get("balance") or {}
            if b != seen:                                    # PAD-2757: each state the page got, for a film of the run
                seen = b
                with open(os.path.join(out, what + "-states.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps({"t": round(time.time() - t0, 2), "bot": b}) + "\n")
            now = (b.get("state"), n.get("stage"), n.get("round"), n.get("got"), n.get("finished"), n.get("games"), (n.get("text") or b.get("text") or "")[:120])
            if now != last:
                say("%4ds %s" % (time.time() - t0, now))
                last = now
            if n.get("stage") == "play" and (n.get("got") or 0) >= 8 and not os.path.exists(os.path.join(out, what + "-running.json")):
                save(what + "-running.json", b)
            if not b.get("busy") and b.get("state") in ("done", "failed", "stopped"):
                say(what, "took %ds:" % (time.time() - t0), b.get("state"), b.get("text"), json.dumps({k: v for k, v in n.items() if v not in (None, "")}))
                return b
            time.sleep(1)
        return {}

    def share(b):
        r = b.get("report") or {}
        return "%s of %s" % (r.get("finished"), r.get("counted"))

    def balance(key, target, scores):
        slug = slugs[key]
        with open(BM.blocks_path(project, slug), "rb") as f:
            was = f.read()
        webui_shot.api(url, "modes.select", slug, "code")
        time.sleep(2)
        say(key, "press Balance:", str(webui_shot.api(url, "modes.bot_balance", target, arg("--skill", "average"), scores))[:200])
        b = until_done(key + "-balance")
        save(key + "-balance.json", b)
        save(key + "-balance.field.json", webui_shot.api(url, "modes.bot_field"))
        with open(os.path.join(out, key + ".mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))
        n = b.get("balance") or {}
        with open(BM.blocks_path(project, slug), "rb") as f:
            say("the mode's file is as it was:", f.read() == was)
        if n.get("kind") != "offer":
            return
        program = webui_shot.api(url, "modes.bot_accept", [r["key"] for r in n["rows"]])

        say("accepted:", webui_shot.api(url, "modes.blocks_save", slug, program))
        time.sleep(2)
        say("play it again:", webui_shot.api(url, "modes.bot_start", 40, arg("--skill", "average")))
        b = until_done(key + "-fresh")
        save(key + "-fresh.json", b)
        say("BEFORE %s of %s, OFFER %s of %s, FRESH %s, target %d%%" % (*n["before"], *n["rate"], share(b), target))
        say("press Balance again:", webui_shot.api(url, "modes.bot_balance", target, arg("--skill", "average"), scores))
        save(key + "-again.json", until_done(key + "-again"))

    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        if "--keep" in sys.argv:
            nxt, stop = os.path.join(out, "next"), os.path.join(out, "stop")
            for f in (nxt, stop):
                if os.path.exists(f):
                    os.remove(f)
            webui_shot.api(url, "modes.select", slugs["a"], "code")
            webui_shot.api(url, "modes.tryit")
            t0 = time.time()
            while (modes().get("tryit") or {}).get("state") != "live" and time.time() - t0 < 900:
                time.sleep(1)
            with open(os.path.join(out, "live.json"), "w", encoding="utf-8") as f:
                json.dump({"url": url, "slugs": slugs, "helper": rig.sh, "slot": slot}, f)
            say("LIVE", (modes().get("tryit") or {}).get("state"))
            while not os.path.exists(stop) and proc.poll() is None:
                if os.path.exists(nxt):
                    with open(nxt, encoding="utf-8") as f:
                        key, plays, skill = f.read().split()
                    os.remove(nxt)
                    play(key, int(plays), skill)
                    say("PLAYED", key)
                time.sleep(0.5)
            return 0
        if arg("--balance"):
            key, target, *more = arg("--balance").split(":")
            balance(key, int(target), "scores" in more)
            return 0
        for key in arg("--modes", "a").split(","):
            play(key, int(arg("--plays", "20")), arg("--skill", "average"))
        return 0
    finally:
        done.set()
        try:
            for _ in range(30):                              # a run the bot started is stopped by the bot
                emu = webui_shot.state(url).get("emulate") or {}
                if not emu.get("up"):
                    break
                time.sleep(1)
            say("after the last play the emulator is", "up" if emu.get("up") else "down")
            if emu.get("up"):
                webui_shot.api(url, "ui.select_tab", "emulate")
                webui_shot.api(url, "emulate.toggle")
                time.sleep(15)
        except Exception as e:                               # noqa: BLE001
            say("stop:", e)
        try:
            shutil.copy(os.path.join(cfg, "logs", "session.log"), os.path.join(out, "session.log"))
        except OSError as e:
            say("log:", e)
        board = os.path.join(os.path.expanduser("~"), ".pad-rig")
        for _ in range(20):                                  # the extra games hand their rigs back first (PAD-2664)
            left = []
            for f in os.listdir(board):
                try:
                    with open(os.path.join(board, f), encoding="utf-8", errors="replace") as r:
                        left += [f] if LABEL + "-bot" in r.read() else []
                except OSError:
                    pass
            if not left:
                break
            time.sleep(1)
        say("extra rigs still held:", left or "none")
        say("rig after:", rig("ps").strip() or "(nothing running)")
        proc.terminate()
        say(R.riglock("release", slot, LABEL).strip()[-120:])
        say("DONE")


if __name__ == "__main__":
    sys.exit(main() or 0)
