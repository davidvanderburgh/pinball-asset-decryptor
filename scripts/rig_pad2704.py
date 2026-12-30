"""PAD-2704 emulator proof: a changed Blocks rule goes into the game Try it is running.

    python scripts/rig_pad2704.py serve <out dir> [--slot N] [--rewind] [--card <raw image>] [--ver 1.17]
    python scripts/rig_pad2704.py do <out dir> <step> [args] [-- <step> [args]] ...

``serve`` serves the app from this tree on scratch settings, with a scratch project of two Blocks modes, on a rig slot of
its own (hidden and muted), writes <out>/live.json and stays until <out>/stop is there. ``do`` drives that page and that
game, a step after another, and says when each was done (seconds since the first):

    try                    press Try it, wait until the run is live or refused
    attract                wait until the game's attract show is up
    game                   a coin, Start and the plunge, until a game is on
    open SLUG              the mode open in the editor
    points SLUG N          the mode's jackpot is worth N now: saved as the editor saves it
    edit SLUG FILE         the mode's program is FILE's (json)
    said TEXT [S]          wait until the Try it line has TEXT
    log REGEX [S]          wait until mode.log has a new line like it
    start SLUG             the mode started now
    hit NAME               that shot's switch pressed
    stop                   the Emulate tab's Stop, until the run is down
    restart                the Emulate tab's Restart game, until another game process is up
    rewind | rwlog         ten seconds back (serve --rewind); what Rewind said
    warm                   what the saved boots of this game are made of (the modes in each)
    drain | sleep S | png NAME | page NAME | line | mark | pid | tail N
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
import proof_pad1668_rig as P  # noqa: E402
import rig_scratch  # noqa: E402
import webui_shot  # noqa: E402

WHO = "PAD-2704"
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-1668", WHO).replace("    modelog) cat", """    ls2704) ls -la "$ROOT/dump/" "$ROOT/lib/" | grep -E 'blk_|live|pad_mode' ;;
    state)   bash status.sh | sed -n 's/^state=//p' ;;
    show)    . ./gamestate.sh; gs_show_up "$PAD_LOGDIR/gzwatch.log" && echo SHOW ;;
    switches) cat "$ROOT"/dump/tables/godzilla_pro/switch_list.txt ;;
    gamepid) . ./padslot.sh; p=$(pad_pids -x game | head -1); [ -z "$p" ] || ps -o pid=,lstart= -p $p ;;
    rewind)  python3 -c 'import mmap,sys,padsw; f=open(sys.argv[1],"r+b"); m=mmap.mmap(f.fileno(),0); padsw.request_rewind(m)' "$ROOT/dump/padsw" ;;
    rwlog)   grep -a '\[rewind\]' "$PAD_LOGDIR/padglhost.log" | tail -12 ;;
    warm)    head -c 60000 "$ROOT"/saves/godzilla_pro/.boot/record.json; tail -5 "$PAD_LOGDIR"/padwarm.log 2>/dev/null ;;
    modelog) cat""")
say = P.say
RIGHT, LEFT = "Right ramp", "Left ramp"


def arg(name, default=""):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def riglock(*args):
    d = "/mnt/" + P.REPO[0].lower() + P.REPO[2:].replace("\\", "/") + "/tools/spike2_emu/riglock.sh"
    return subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "bash", d] + list(args),
                          capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout


def take_slot(wait=5400):
    end = time.time() + wait
    while time.time() < end:
        m = re.search(r"slot=([1-7])", riglock("take", arg("--slot") or "--any", WHO, "a changed rule into the running game"))
        if m:
            return m.group(1)
        time.sleep(5)
    return None


def program(name, jackpot):
    """The starter, its jackpot on the left ramp, sharing a count with the other mode."""
    from pinball_decryptor.plugins.stern import block_modes as BM
    p = BM.starter(name, [RIGHT, LEFT])
    p["scripts"][3]["do"][0]["points"]["v"] = jackpot
    p["vars"].append({"name": "together", "reset": "game", "shared": True})
    p["scripts"][3]["do"].append({"op": "change", "var": "together", "by": {"k": "num", "v": 1}})
    p["scripts"][5]["do"].append({"op": "log", "text": "shared count", "value": {"k": "var", "name": "together"}})
    return BM.normalize(p)


def serve(out):
    slot = take_slot()
    card = arg("--card", r"D:\Pinball\images\Stern\spike2\godzilla_pro-1_17_0_spike2.Release.8G.sdcard.raw")
    if not slot:
        return "no rig slot"
    say("slot", slot)

    def keep():
        while True:
            time.sleep(30)
            riglock("use", slot, WHO, "a changed rule into the running game")
    threading.Thread(target=keep, daemon=True).start()
    stop, live = os.path.join(out, "stop"), os.path.join(out, "live.json")
    for f in (stop, live):
        if os.path.exists(f):
            os.remove(f)
    rig = P.Rig(slot, out)
    scratch = rig_scratch.make("pad2704rig-")
    project = os.path.join(scratch, "Live Extract")
    os.makedirs(project)
    from pinball_decryptor.plugins.stern import block_modes as BM
    slugs = [BM.new_blocks_mode(project, n, program=program(n, v))[0] for n, v in (("Test Mode", 5000000), ("Other Mode", 1000000))]
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": arg("--ver", "1.17")}, f)
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % P.REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes, "emulate_card": card, "emulate_rewind": "--rewind" in sys.argv,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfg = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfg, exist_ok=True)
    with open(os.path.join(cfg, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(out, "tmp")                           # kept between runs: the compiled runtime is in it
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "", "PAD_SLOT": slot,
           "PAD_TICKET": "", "PAD_LABEL": WHO, "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        webui_shot.api(url, "modes.select", slugs[0], "code")
        with open(live, "w", encoding="utf-8") as f:
            json.dump({"url": url, "slugs": slugs, "slot": slot, "project": project, "scratch": scratch,
                       "log": os.path.join(cfg, "logs", "session.log")}, f)
        say("SERVING", url, slugs, project)
        while not os.path.exists(stop) and proc.poll() is None:
            time.sleep(1)
    finally:
        try:
            if (webui_shot.state(url).get("emulate") or {}).get("up"):
                webui_shot.api(url, "ui.select_tab", "emulate")
                webui_shot.api(url, "emulate.toggle")
                time.sleep(15)
        except Exception as e:                               # noqa: BLE001
            say("stop:", e)
        try:
            shutil.copy(os.path.join(cfg, "logs", "session.log"), os.path.join(out, "session.log"))
        except OSError as e:
            say("log:", e)
        say("rig after:", rig("ps").strip() or "(nothing running)")
        say(riglock("release", slot, WHO).strip()[-120:])
        proc.terminate()
        say("DONE")
    return 0


class Steps:
    def __init__(self, out):
        with open(os.path.join(out, "live.json"), encoding="utf-8") as f:
            self.live = json.load(f)
        self.out, self.url = out, self.live["url"]
        self.rig = P.Rig(self.live["slot"], out)
        self.t0 = time.time()
        self.seen = len(self.rig("modelog"))

    def tab(self, name):
        return webui_shot.state(self.url).get(name, {}) or {}

    def until(self, what, ask, wait, nap=0.2):
        end = time.time() + wait
        while time.time() < end:
            got = ask()
            if got:
                return got
            time.sleep(nap)
        raise SystemExit("%7.1f s  NOT %s (Try it line: %s)" % (time.time() - self.t0, what, self.tab("modes").get("tryit_line")))

    def try_(self):
        was = self.tab("modes").get("tryit_line")
        webui_shot.api(self.url, "modes.tryit")
        while "starting or stopping" in str(self.tab("modes").get("tryit_line")):
            time.sleep(1)
            webui_shot.api(self.url, "modes.tryit")
        last = [None]

        def ask():
            t = self.tab("modes")
            now = ((t.get("tryit") or {}).get("state"), t.get("tryit_line"))
            if now != last[0]:
                last[0] = now
                say("   %6.1f %s" % (time.time() - self.t0, now))
            return now[0] in ("live", "failed") and now[1] != was and now
        return self.until("live", ask, 1500)

    def attract(self):
        return self.until("attract", lambda: "SHOW" in self.rig("show") and "armed:" in self.rig("modelog"), 900, 1)

    def game(self):
        for _ in range(6):
            self.rig("coin")
            self.rig("game")
            if re.search(r"in_game 0 -> 1", self.rig("modelog")):
                return "in a game"
            time.sleep(5)
        raise SystemExit("no game")

    def open(self, slug):
        webui_shot.api(self.url, "modes.select", slug, "code")
        return slug

    def _load(self, slug):
        with open(os.path.join(self.live["project"], "modes", slug, "blocks.json"), encoding="utf-8") as f:
            return json.load(f)

    def points(self, slug, n):
        p = self._load(slug)
        p["scripts"][3]["do"][0]["points"]["v"] = int(n)
        return webui_shot.api(self.url, "modes.blocks_save", slug, p)

    def edit(self, slug, path):
        with open(path, encoding="utf-8") as f:
            return webui_shot.api(self.url, "modes.blocks_save", slug, json.load(f))

    def said(self, text, wait=60):
        return self.until("said %r" % text, lambda: text in str(self.tab("modes").get("tryit_line")) and
                          self.tab("modes").get("tryit_line"), float(wait), 0.1)

    def log(self, regex, wait=60):
        def ask():
            m = re.search(r"^.*(?:%s).*$" % regex, self.rig("modelog")[self.seen:], re.M)
            return m and m.group(0).strip()
        return self.until("in mode.log: %s" % regex, ask, float(wait))

    def mark(self):
        self.seen = len(self.rig("modelog"))
        return self.seen

    def start(self, slug):
        self.open(slug)
        webui_shot.api(self.url, "modes.start_now")
        return slug

    def hit(self, *name):
        sys.path.insert(0, os.path.join(P.REPO, "tools", "spike2_emu"))
        import shotmap
        rows = [l.split(None, 4) for l in self.rig("switches").splitlines() if l[:1].isdigit()]
        have = {r[4].strip(): r[0] for r in rows if len(r) > 4}
        want = shotmap.words(" ".join(name))
        sym = next((n for n in have if shotmap.words(n) == want), None) or shotmap._switch_for(set(want), have)
        self.rig("press", have[sym], 150)
        return "%s (%s)" % (sym, have[sym])

    def stop(self):
        if not self.tab("emulate").get("up"):              # the button is Start then
            return "was down"
        webui_shot.api(self.url, "ui.select_tab", "emulate")
        webui_shot.api(self.url, "emulate.toggle")
        self.until("down", lambda: not self.tab("emulate").get("up") and not self.tab("emulate").get("busy"), 120)
        webui_shot.api(self.url, "ui.select_tab", "modes")
        return "down"

    def restart(self):
        was = self.pid()
        webui_shot.api(self.url, "ui.select_tab", "emulate")
        webui_shot.api(self.url, "emulate.restart")
        webui_shot.api(self.url, "ui.select_tab", "modes")
        return self.until("restarted", lambda: self.pid() not in ("", was) and self.pid(), 300, 1)

    def warm(self):
        got = self.rig("warm")
        return "\n" + "\n".join(sorted(set(re.findall(r'"[^"]*(?:pad_mode|live_|pad_live)[^"]*": "[0-9a-f]{8}', got)))) + "\n" + got[-500:]

    def rewind(self):
        return self.rig("rewind").strip()[-300:]

    def rwlog(self):
        return "\n" + self.rig("rwlog")

    def drain(self):
        return self.rig("drain").strip()[-100:]

    def sleep(self, s):
        time.sleep(float(s))

    def png(self, name):
        return self.rig.shot(name + ".png")

    def page(self, name):
        from playwright.sync_api import sync_playwright
        path = os.path.join(self.out, name + ".png")
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="chrome")
            page = b.new_page(viewport={"width": 1500, "height": 1000})
            page.goto(self.url)
            page.wait_for_timeout(5000)
            if page.get_by_text("Got it", exact=True).count():
                page.get_by_text("Got it", exact=True).first.click()
                page.wait_for_timeout(700)
            page.screenshot(path=path)
            b.close()
        return path

    def line(self):
        return self.tab("modes").get("tryit_line")

    def pid(self):
        return self.rig("gamepid").strip()

    def watch(self):
        """What the block watch shows of the run: the variables and the blocks that ran."""
        t = self.tab("modes")
        return json.dumps({k: t[k] for k in t if "watch" in k})[:1400]

    def files(self):
        return "\n" + self.rig("ls2704")

    def tail(self, n=15):
        return "\n" + "\n".join(self.rig("modelog").splitlines()[-int(n):])


def do(out, words):
    s, step = Steps(out), []
    for w in words + ["--"]:
        if w != "--":
            step.append(w)
            continue
        if step:
            got = getattr(s, {"try": "try_"}.get(step[0], step[0]))(*step[1:])
            say("%7.1f s  %s: %s" % (time.time() - s.t0, " ".join(step)[:80], str(got)[:1500]))
        step = []


if __name__ == "__main__":
    folder = os.path.abspath(sys.argv[2])
    os.makedirs(folder, exist_ok=True)
    if sys.argv[1] == "serve":
        sys.exit(serve(folder))
    do(folder, sys.argv[3:])
