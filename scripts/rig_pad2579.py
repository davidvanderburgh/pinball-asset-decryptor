"""PAD-2579 emulator proof: the app's own Let a bot play it, on another maker's emulator.

    python scripts/rig_pad2579.py <game of rig_pad2392.GAMES> <out dir> [--shots A,B,C] [--plays 20] [--skill average]
                                  [--modes a,b] [--balance 50 [--hits 12]] [--slot N] [--iso <file>] [--image <a Dutch Pinball disk image>]

Serves the app from this tree on scratch settings with two Blocks modes: a can be finished (A, then B, then A), b needs C
at a stage that never comes. The first press has to start the emulator by itself; the second finds that run. Writes
<out>/<mode>.json (what the page showed) and says PASS or FAIL. --balance (PAD-2665): instead of the two, a mode that asks
for B too often is balanced to that percent, the offer is taken, and the bot plays the mode as it is then. Hidden and muted, on a rig slot of this ticket's own.
"""
import glob
import importlib
import json
import os
import re
import subprocess
import sys
import threading
import time

os.environ.setdefault("PAD_WHO", "PAD-2579")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rig_pad2392 as R  # noqa: E402  (its games, its slot helpers)

webui_shot, rig_scratch, say, arg = R.webui_shot, R.rig_scratch, R.say, R.arg
WHAT = "a bot plays a Blocks mode"
#: David's D: drive is failing and the usual images folder is a link into it: its backup is read instead
if not os.environ.get("PAD_IMAGES"):
    R.IMAGES = r"E:\D-drive backup 2026-12-23\Pinball\images"


def safe(path):
    """*path*, or the end of the script when it is really on the failing drive."""
    if os.path.realpath(path).upper().startswith("D:"):
        sys.exit("refused: %s is on D:, which is failing. Use the backup on E:." % path)
    return path
LIKELY = (r"(switch_)?left_?ramp(_?(made|exit|enter|entry|entrance|complete))?", r"(switch_)?right_?ramp(_?(made|exit|enter|entry|entrance|complete))?",
          r".*ramp.*(made|exit|enter|entry|complete).*", r".*(left|right).*orbit.*", r".*orbit.*", r".*loop.*", r".*ramp.*",
          r".*spinner.*", r".*target.*", r".*(left|right)_?inlane.*")


def num(v):
    return {"k": "num", "v": v}


def program(name, last, a, b, c):
    def is_(n):
        return {"k": "cmp", "op": "=", "a": {"k": "var", "name": "stage"}, "b": num(n)}

    def set_(n):
        return {"op": "set", "var": "stage", "value": num(n)}

    def score(n):
        return {"op": "score", "points": num(n)}

    def shot(which, *do):
        return {"hat": {"kind": "shot", "shot": which, "when": "running"}, "do": list(do)}

    def when(n, *do):
        return {"op": "if", "cond": is_(n), "then": list(do)}

    return {"format": 1, "name": name, "seconds": 60, "vars": [{"name": "stage", "reset": "mode"}], "timers": [], "scripts": [
        {"hat": {"kind": "shot", "shot": a, "when": "idle"}, "do": [{"op": "start_mode"}]},
        shot(a, when(0, set_(1), score(1000))),
        shot(b, when(1, set_(2), score(2000))),
        shot(c, when(last, score(5000), {"op": "end_mode", "won": True}))]}


def rush(shot, hits):
    """PAD-2665: a mode that asks for one shot too often for its time."""
    return {"format": 1, "name": "RUSH", "seconds": 40, "vars": [{"name": "made", "reset": "mode"}], "timers": [], "scripts": [
        {"hat": {"kind": "shot", "shot": shot, "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "shot", "shot": shot, "when": "running"}, "do": [
            {"op": "change", "var": "made", "by": num(1)}, {"op": "score", "points": num(1000)},
            {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": {"k": "var", "name": "made"}, "b": num(hits)},
             "then": [{"op": "score", "points": num(5000)}, {"op": "end_mode", "won": True}]}]}]}


def balance(url, out, path, save, target, check):
    """PAD-2665: Balance the open mode, take everything offered, and let the bot play it as it is then."""
    api = webui_shot.api

    def until_done(what):
        t0, last = time.time(), None
        while time.time() - t0 < 10000:               # a full computer plays slowly
            bot = (webui_shot.state(url).get("modes") or {}).get("bot") or {}
            n = bot.get("balance") or {}
            now = (bot.get("state"), n.get("stage"), n.get("round"), n.get("got"), n.get("finished"), n.get("games"),
                   (bot.get("report") or {}).get("plays"), (n.get("text") or bot.get("text") or "")[:160])
            if now != last:
                say(what, *now)
                last = now
            if not bot.get("busy") and bot.get("state") in ("done", "failed", "stopped"):
                break
            time.sleep(1)
        with open(os.path.join(out, what + ".json"), "w", encoding="utf-8") as f:
            json.dump(bot, f, indent=1)
        say(what, "took %ds" % (time.time() - t0), bot.get("state"), json.dumps(n))
        return bot, n

    def saved():
        """The mode as it is on disk: a maker's form, which has the clock, is a file beside its blocks."""
        got = b""
        for one in filter(os.path.isfile, (path, path.replace(".blocks.json", ".mode"))):
            with open(one, "rb") as f:
                got += f.read()
        return got
    was = saved()
    skill = arg("--skill", "average")
    say("press Balance:", api(url, "modes.bot_balance", target, skill, False))
    bot, n = until_done("balance")
    check("the mode's files are as they were", saved() == was)
    check("other values are offered", n.get("kind") == "offer", [(r["label"], r["was"], r["now"]) for r in n.get("rows") or []] or bot.get("text"))
    if n.get("kind") != "offer":
        return
    save(api(url, "modes.bot_accept", [r["key"] for r in n["rows"]]))
    time.sleep(2)
    check("accepted values are saved", saved() != was)
    say("play it again:", api(url, "modes.bot_start", 40, skill))
    bot, _ = until_done("fresh")
    rep = bot.get("report") or {}
    done, of = rep.get("finished") or 0, rep.get("counted") or 0
    check("before %d of %d, offered %d of %d, a fresh report %d of %d, wanted %d%%" % (*n["before"], *n["rate"], done, of, target),
          of >= 20 and abs(100.0 * done / of - target) <= 15)


def switches(label):
    found = glob.glob(os.path.join(R.REPO, "tools", "*", "**", "ports", label + ".json"), recursive=True)
    port = json.load(open(found[0], encoding="utf-8")) if found else {}
    return list(port.get("switch_ids") or port.get("switches") or [])


def pick(names):
    picks = [n for n in arg("--shots").split(",") if n]
    for pat in LIKELY:
        picks += [n for n in names if n not in picks and re.fullmatch(pat, n, re.I)]
    return picks[:3]


def keep_bot(url, out, key, bot):
    """The page's bot, and what its report draws: the playfield and every game (scripts/shot_pad2679.py shows them)."""
    played = [r["n"] for r in (bot.get("report") or {}).get("rows") or []]
    kept = {".json": bot}
    if bot.get("drawn"):
        kept[".field.json"] = webui_shot.api(url, "modes.bot_field")
        kept[".games.json"] = [g for g in (webui_shot.api(url, "modes.bot_game", i) for i in played) if g]
        aims = [s for g in kept[".games.json"] for s in g["steps"] if s["how"] != "press"]
        say(key, "drawn:", {k: str(v)[:60] for k, v in kept[".field.json"].items()}, "games", len(kept[".games.json"]),
            "shots", len(aims), "with a line", sum(len(s["path"]) > 1 for s in aims))
    else:
        say(key, "NOT DRAWN")
    for end, what in kept.items():
        with open(os.path.join(out, key + end), "w", encoding="utf-8") as f:
            json.dump(what, f, indent=1 if end == ".json" else None)


def write_modes(M, maker, label, folder, a, b, c):
    for f in glob.glob(os.path.join(folder, "*.mode")):
        os.remove(f)
    progs = {"a": program("CAN DO", 2, a, b, a), "b": program("CANNOT", 3, a, b, c)}
    if arg("--balance"):
        progs = {"h": rush(b, int(arg("--hits", "12")))}
    for key, prog in progs.items():
        stem, code = "bot_" + key, ("code = bot_%s\n" % key if maker == "jjp" else "")
        text = "name = %s\ntitle = %s\nseconds = %d\npoints = 0\n%s" % (
            prog["name"], prog["name"], prog["seconds"] if arg("--balance") else 60, code)      # the clock is in the form
        with open(os.path.join(folder, stem + ".mode"), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        with open(os.path.join(folder, stem + ".blocks.json"), "w", encoding="utf-8") as f:
            json.dump(prog, f)
        if maker == "jjp":                                  # saved as its editor does: with the C++ its blocks make
            M.save_blocks(label, stem + ".mode", prog)


def main():
    if len(sys.argv) < 3 or sys.argv[1] not in R.GAMES:
        sys.exit(__doc__)
    game, out = sys.argv[1], os.path.abspath(sys.argv[2])
    maker, label, stock = R.GAMES[game]
    label = arg("--label", label)
    ns, plugin, core, env_name = R.MAKER[maker]
    if maker == "jjp":
        R.LOCK, R.DISTRO = "jjp_emu/jjplock.sh", "Ubuntu"
    stock = safe(arg("--iso") or os.path.join(R.IMAGES, stock))
    if arg("--image"):
        safe(arg("--image"))
    os.makedirs(out, exist_ok=True)
    slot = arg("--slot")
    if not slot:
        m = re.search(r"slot=(\d+)", R.riglock("take", "--any", R.WHO, WHAT))
        slot = m.group(1) if m else ""
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: no rig slot for", R.WHO)
        return 2
    say(game, "slot", slot)
    done = threading.Event()

    def keep():
        while not done.wait(60):
            if maker != "jjp":
                R.riglock("use", slot, R.WHO, WHAT)
    threading.Thread(target=keep, daemon=True).start()

    scratch = rig_scratch.make("PAD-2579-rig-")
    own = {env_name: os.path.join(scratch, "modes"), "PAD_SLOT": slot, "PAD_LABEL": R.WHO, "PAD_TICKET": "",
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    os.environ.update(own)
    if maker in ("ap", "dp"):
        from pinball_decryptor.plugins import proc_modes
        M = proc_modes.maker(plugin)
    else:
        M = importlib.import_module("pinball_decryptor.plugins." + plugin)
    C = importlib.import_module("pinball_decryptor.webui." + core)

    def rig(*cmd, whole=False):
        cmd = list(cmd) if whole else ["wsl", "-d", R.DISTRO, "-u", "root", "--"] + list(cmd)
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                           stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        return ((r.stdout or "") + (r.stderr or "")).strip()

    names = switches(label)
    picks = pick(names)
    if len(picks) < 3:
        print("name three with --shots:", names)
        return 2
    a, b, c = picks[:3]
    say("shots:", a, b, c, "of", len(names))
    folder = M.title_dir(label) if maker == "jjp" else M.title_dir(label, seed=False)
    os.makedirs(folder, exist_ok=True)
    write_modes(M, maker, label, folder, a, b, c)

    settings, launcher = os.path.join(scratch, "settings.json"), os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(R.LAUNCHER % R.REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker}, f)
    import site
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=dict(
        own, PYTHONPATH=site.getusersitepackages(), PAD_UI_NO_RIG=""))
    api = webui_shot.api

    def tab(name):
        return webui_shot.state(url).get(name, {}) or {}

    bad = 0

    def check(what, ok, seen=""):
        nonlocal bad
        bad += not ok
        print("%s  %s: %s  %s" % ("PASS" if ok else "FAIL", game, what, seen), flush=True)

    def play(key):
        api(url, "modes.%s_open" % ns, "bot_%s.mode" % key)
        time.sleep(2)
        first = tab("modes").get("bot") or {}
        say(key, "bot:", first)
        say(key, "press:", api(url, "modes.bot_start", int(arg("--plays", "20")), arg("--skill", "average")))
        t0, last = time.time(), None
        while time.time() - t0 < 2700:
            s = webui_shot.state(url)
            bot, e = s.get("modes", {}).get("bot") or {}, s.get("emulate_" + maker) or {}
            now = (bot.get("state"), bot.get("n"), (bot.get("text") or "")[:260],
                   "" if bot.get("state") == "playing" else [str(e.get(k))[:90] for k in ("up", "busy", "label", "hint", "note", "status", "error", "msg") if e.get(k)])
            if now != last:
                say(*now)
                last = now
            if bot.get("state") in ("done", "failed", "stopped"):
                if bot["state"] == "failed":
                    say("emulator:", str({k: v for k, v in e.items() if isinstance(v, (str, bool)) and v and not k.endswith(("_tip", "_help", "help"))})[-900:],
                        str(s.get("log") or "")[-600:])
                break
            time.sleep(1)
        keep_bot(url, out, key, bot)
        return bot

    try:
        api(url, "ui.pick_manufacturer", maker)
        api(url, "ui.set", "extract", "input", stock)
        if maker == "dp":
            api(url, "ui.set", "emulate_dp", "img", arg("--image"))
        api(url, "ui.select_tab", "modes")
        time.sleep(2)
        if maker == "jjp":
            for left in range(60, -1, -1):                  # the page has its game once the image was looked into
                try:
                    api(url, "modes.jjp_set_iso", stock)
                    break
                except Exception:                           # noqa: BLE001
                    if not left:
                        raise
                    time.sleep(2)
        time.sleep(2)
        for key in arg("--modes", "h" if arg("--balance") else "a,b").split(","):
            if maker == "jjp" and M.code_stale(label):
                api(url, "modes.jjp_open", "bot_%s.mode" % key)
                api(url, "modes.jjp_build_code")
                t = time.time()
                while M.code_stale(label) and time.time() - t < 300:
                    time.sleep(1)
                say("built" if not M.code_stale(label) else "NOT BUILT")
            if key == "h":
                fn = "bot_h.mode"
                api(url, "modes.%s_open" % ns, fn)
                time.sleep(2)
                balance(url, out, os.path.join(folder, "bot_h.blocks.json"),
                        lambda prog: api(url, "modes.%s_blocks_save" % ns, fn, prog), int(arg("--balance")), check)
                continue
            bot = play(key)
            rep = bot.get("report") or {}
            say(key, "report:", json.dumps(rep)[:1500])
            won = rep.get("finished", rep.get("won"))
            check("the bot played %s" % key, bot.get("state") == "done", bot.get("text"))
            check("mode a can be finished" if key == "a" else "mode b never is",
                  bool(won) if key == "a" else won == 0, won)
    finally:
        done.set()
        say("log:", (tab("modes").get("log") or "")[-300:])
        proc.terminate()
        time.sleep(2)
        for name in ("mode.log", "modebot.log"):            # the game's own log of the plays, and the helper's
            got = rig("bash", "-c", "cat $(ls -t $(find /var/tmp /tmp /run -xdev -name %s -mmin -60 2>/dev/null) | head -1)" % name) \
                if "--logs" in sys.argv else ""
            if got:
                open(os.path.join(out, name), "w", encoding="utf-8").write(got)
        kind = {"kind": C.kind_of(stock)} if maker == "pb" else {}
        say("stop", rig(*R.runtime(C.rig_cmd_root("stop.sh", **kind)), whole=True)[-160:])
        if maker == "jjp":                                  # its lock goes by the slot in the environment
            say(rig("env", "PAD_SLOT=" + slot, "bash", R.linux(R.REPO) + "/tools/" + R.LOCK, "release", R.WHO)[-200:])
        else:
            say(R.riglock("release", slot, R.WHO).strip()[-200:])
    print("%s: %s" % (game, "ALL PASS" if not bad else "%d FAILED" % bad), flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
