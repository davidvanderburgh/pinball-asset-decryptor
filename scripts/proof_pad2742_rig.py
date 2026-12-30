"""PAD-2742 emulator proof: a Blocks mode turns the spinning disc and its magnet, on the game's own bus commands.

    python scripts/proof_pad2742_rig.py <out dir> <port key> <card .raw> --slot N

One blocks mode, DISC, through the app's Try it (Write's own code), hidden and muted on rig slot N (taken for PAD-2742).
Ball 1, by a timer: the disc alone, the magnet alone, both, the disc in pulses, the magnet in pulses, the other way and back,
both stopped early, the game's own spin during ours (it wins; ours is refused till it is over; ours works again after), the
operator's setting off (refused), and the mode's end while both are on. Then the mode starts again and the ball is tilted;
then once more and the ball drains.

A second, test-only code mode, GAMESPIN, reads /dump/gamespin: 1 calls the game's own starter for its disc, 2 / 3 write the
operator's setting off / back as it was.

PAD_NB_TRACE=1 writes every frame with pad_ms. Saved in <out>: mode.log, trace.txt, result.json, rig_running.png."""
import json
import os
import re
import site
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad1668_rig as P  # noqa: E402

P.RIG_HELPER = P.RIG_HELPER.replace("PAD-1668", "PAD-2742").replace(
    "    modelog) cat",
    '    tilt)    python3 modes/newbuild/vmdrive.py tilt "$CFG" ;;\n'
    '    trace)   grep -ahE "^\\[nbts\\] " "$PAD_HOME/padslots/%(slot)s/gzwatch.log" > "$2" ;;\n'
    '    poke)    printf %%s "$2" > "$ROOT/dump/gamespin"; chmod 666 "$ROOT/dump/gamespin" ;;\n'
    '    pops)    grep -hiE "bumper|sling" "$PAD_HOME/padslots/%(slot)s/root/dump/tables/$2/switch_list.txt" ;;\n'
    '    logs)    find "$PAD_HOME/padslots/%(slot)s" -maxdepth 2 -name "*.log" | head -20 ;;\n'
    "    modelog) bash riglock.sh use %(slot)s PAD-2742 spinning disc proof >/dev/null 2>&1; cat")
REPO, say, webui_shot, rig_scratch = P.REPO, P.say, P.webui_shot, P.rig_scratch


#: the game's own code and data for the test mode: (its starter, its argument, the disc: a getter or an address, the
#: settings' getter, the setting, its value for off)
GAME = {"turtles_le-1.59": (0x1296a0, 6, 0x5f96c, 0x1e2cc0, 172, 0), "beatles-1.29": (0x6e08c, 312, 0, 0x1a7f28, 182, 1),
        "turtles_pro-1.59": (0x127a14, 6, 0x5f96c, 0, 172, 0), "turtles_pro-1.58": (0x1274d8, 6, 0x5f838, 0, 143, 0)}

GAMESPIN = r"""#include "pad_mode.h"
extern int open(const char *, int, ...); extern long read(int, void *, unsigned long); extern int close(int);
static char last; static int kept = -1, kept2 = -1;
static unsigned *setting(unsigned id)          /* the setting's {value, check byte}, from the table its own getter reads */
{
    const unsigned *g = (const unsigned *)%(adj)#xu;
    int old = g[16] == 0xe3a01004u;            /* Turtles Pro 1.58: rows of 32 bytes, not 44 */
    unsigned lo = g[old ? 15 : 16], hi = g[17];
    lo = (lo >> 4 & 0xf000u) | (lo & 0xfffu); hi = (hi >> 4 & 0xf000u) | (hi & 0xfffu);
    return *(unsigned **)((hi << 16 | lo) + id * (old ? 32u : 44u));
}
static void put(unsigned id, unsigned v)
{
    unsigned *p = setting(id), was = p[0], c = *(unsigned char *)(p + 1), n;
    unsigned (*get)(unsigned) = (unsigned (*)(unsigned))%(adj)#xu;
    n = (unsigned char)~((v & 255u) + (v >> 8 & 255u) + (v >> 16 & 255u) + (v >> 24));
    p[0] = v; *(unsigned char *)(p + 1) = (unsigned char)n;
    pm_log("GAMESPIN setting %%u: %%u (check %%x) -> %%u (check %%x), its getter says %%u", id, was, c, v, n, get(id));
}
static void tick(void)
{
    char c = 0; int f; static int n, seen;
    if (++n %% 12) return;
    f = open("/dump/gamespin", 0);
    if (f < 0) { seen = 1; return; }
    if (read(f, &c, 1) != 1) c = 0;
    close(f);
    if (!seen) { seen = 1; last = c; return; }           /* an earlier run's */
    if (c == last) return;
    last = c;
    if (c == '1') {
        unsigned o = %(get)#xu ? ((unsigned (*)(unsigned))%(get)#xu)(1) : 0x583920u;
        pm_log("GAMESPIN the game starts its own spin");
        ((void (*)(unsigned, unsigned))%(start)#xu)(o, %(arg)du);
    }
    if (c == '2') {
        kept = (int)setting(%(id)du)[0]; put(%(id)du, %(off)du);
        if (%(id2)du) { kept2 = (int)setting(%(id2)du)[0]; put(%(id2)du, 0); }     /* the magnet's own, 0 = off */
    }
    if (c == '3' && kept >= 0) put(%(id)du, (unsigned)kept);
    if (c == '3' && kept2 >= 0) put(%(id2)du, (unsigned)kept2);
}
static const struct pm_mode m = { .name = "GAMESPIN", .tick = tick };
PM_REGISTER(m);
"""


def program():
    n = lambda v: {"k": "num", "v": v}                                                     # noqa: E731
    var = lambda name: {"k": "var", "name": name}                                          # noqa: E731
    log = lambda t: {"op": "log", "text": t}                                               # noqa: E731
    wait = lambda ms: {"op": "timer_start", "timer": "t", "ms": n(ms)}                     # noqa: E731
    stop = {"op": "disc", "to": "stop", "what": "both"}

    def disc(what, ms, way="cw", on=0, off=0):
        return {"op": "disc", "to": "run", "what": what, "dir": way, "ms": n(ms), "pulse": "pulses" if on else "steady",
                "on": n(on or 500), "off": n(off or 500)}
    steps = [("disc 3 s", 5000, disc("disc", 3000)), ("magnet 2 s", 6000, disc("magnet", 2000)),
             ("both 3 s", 7000, disc("both", 3000)), ("disc pulses 500/500 4 s", 5000, disc("disc", 4000, on=500, off=500)),
             ("magnet pulses 300/300 3 s", 7000, disc("magnet", 3000, on=300, off=300)),
             ("disc ccw 2 s", 1000, disc("disc", 2000, "ccw")), ("disc cw 2 s at once", 4000, disc("disc", 2000)),
             ("both 4 s", 1500, disc("both", 4000)), ("stop both", 4000, stop),
             ("disc 10 s, then the game", 4000, disc("disc", 10000)), ("disc while the game has it", 8000, disc("disc", 2000)),
             ("disc 1 s after the game", 5000, disc("disc", 1000)), ("both with the setting off", 7000, disc("both", 2000)),
             ("both 8 s", 1500, disc("both", 8000))]
    if_ = lambda k, do, other: {"op": "if", "cond": {"k": "cmp", "op": "=", "a": var("step"), "b": n(k)},    # noqa: E731
                                "then": do, "else": other}
    do = [log("STEP %d %s" % (i + 1, t)) for i, (t, _w, _b) in enumerate(steps)]
    timer = [{"op": "change", "var": "step", "how": "add", "by": n(1)}]
    timer += [if_(i, [do[i], steps[i][2], wait(steps[i][1])], []) for i in range(1, len(steps))]
    timer.append(if_(len(steps), [log("STEP mode ends"), {"op": "end_mode"}], []))
    return {
        "name": "DISC", "seconds": 0, "ends_on_drain": True, "game_modes": "block",
        "vars": [{"name": "step", "reset": "mode"}, {"name": "ran", "reset": "game"}], "timers": [{"name": "t"}],
        "scripts": [
            {"hat": {"kind": "switch", "when": "idle"}, "do": [{"op": "start_mode"}]},
            {"hat": {"kind": "any_shot", "when": "idle"}, "do": [{"op": "start_mode"}]},
            {"hat": {"kind": "mode_start"}, "do": [
                {"op": "if", "cond": {"k": "cmp", "op": "=", "a": var("ran"), "b": n(0)},
                 "then": [do[0], steps[0][2], wait(steps[0][1])], "else": [log("STEP again both 10 s"), disc("both", 10000)]},
                {"op": "change", "var": "ran", "how": "add", "by": n(1)}]},
            {"hat": {"kind": "timer_done", "timer": "t"}, "do": timer}]}


def main():
    out, key, card = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    slot = sys.argv[sys.argv.index("--slot") + 1]
    held = subprocess.run([r"C:\Program Files\Git\bin\bash.exe", "tools/spike2_emu/riglock.sh", "list"], cwd=REPO,
                          capture_output=True, text=True).stdout
    if not re.search(r"^%s\s+PAD-2742\b" % slot, held, re.M):
        print("refused: slot %s is not held by PAD-2742:\n%s" % (slot, held))
        return 2
    os.makedirs(out, exist_ok=True)
    from pinball_decryptor.plugins.stern import block_modes as BM, mode_project as MP
    prof = MP.profiles()[re.sub(r"[-.]", "_", key)]
    result = {"title": prof.label, "disc_dirs": prof.disc_dirs}
    rig = P.Rig(slot, out)
    scratch = rig_scratch.make("pad2742rig-")
    project = os.path.join(scratch, "%s Extract" % prof.label)
    bdir = os.path.join(project, "modes", "disc")
    os.makedirs(bdir)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": key.rsplit("-", 1)[1]}, f)
    with open(os.path.join(bdir, "blocks.json"), "w", encoding="utf-8") as f:
        json.dump(program(), f, indent=1)
    BM.save(project, "disc", BM.load(project, "disc"))
    result["problems"] = BM.problems(BM.load(project, "disc"), **BM.card_checks(prof))
    say("problems", result["problems"])
    start, arg, get, adj, setting, off = GAME[key]
    port = open(os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "ports", key + ".port"), encoding="utf-8").read()
    adj = adj or int(re.search(r"^site adjustment\s+(0x\w+)", port, re.M).group(1), 16)
    os.makedirs(os.path.join(project, "modes", "gamespin"))
    with open(os.path.join(project, "modes", "gamespin", "gamespin.c"), "w", encoding="utf-8", newline="\n") as f:
        f.write(GAMESPIN % {"adj": adj, "id": setting, "get": get, "start": start, "arg": arg, "off": off,
                            "id2": int((re.search(r"^value \w*magnet_on_adj\s+(\d+)", port, re.M) or [0, 0])[1])})
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch2742.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes, "emulate_card": card,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir, tmp = os.path.join(scratch, "cfg", "pinball_decryptor"), os.path.join(scratch, "tmp")
    os.makedirs(cfgdir, exist_ok=True)
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "1",
           "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-2742", "PAD_HIDDEN": "1", "PAD_AUDIO": "0",
           "PAD_PWLIB": r"C:\tmp\pwlib", "PAD_NB_TRACE": "1", "PAD_NB_HWID": "3e8",
           "WSLENV": (os.environ.get("WSLENV", "") + ":PAD_NB_TRACE/u:PAD_NB_HWID/u").lstrip(":")}
    rig("rm", "gamespin")                                 # an earlier run's in this slot
    attach = "--attach" in sys.argv                       # this slot has the game up already, with these modes on its card
    proc, url = (None, "") if attach else webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    log, pop_sw = "", []

    def wait_for(pat, secs, every=2.0, n=1):
        nonlocal log
        t = time.time()
        while time.time() - t < secs:
            log = rig("modelog")
            if len(re.findall(pat, log)) >= n:
                return True
            time.sleep(every)
        return False

    def start_mode(pat, n=1):
        for sw in pop_sw * 6:                          # the pop bumpers' own switches: each hit starts it and scores
            if wait_for(pat, 1, 0.5, n):
                return True
            rig("press", sw, 60)
        return wait_for(pat, 5, 1, n)

    try:
        if not attach:
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            webui_shot.api(url, "ui.select_tab", "modes")
            time.sleep(3)
            for _ in range(20):                              # the Emulate tab may still be looking at the slot
                began = webui_shot.api(url, "modes.tryit")
                say("Try it:", began, (webui_shot.state(url).get("modes", {}) or {}).get("tryit"))
                if began:
                    break
                rig("modelog")                               # keeps the slot ours
                time.sleep(5)
            t0, last, ts = time.time(), None, {}
            while time.time() - t0 < 2400:
                ts = (webui_shot.state(url).get("modes", {}) or {}).get("tryit") or {}
                now = (ts.get("state"), (ts.get("reason") or "")[:300])
                if now != last:
                    say("%5ds tryit %s" % (time.time() - t0, now))
                    last = now
                rig("modelog")                               # keeps the slot ours while the card is made
                if ts.get("state") in ("live", "ended", "failed"):
                    break
                if ts.get("state") == "idle" and time.time() - t0 > 40:          # refused before it began: what does it say?
                    st = webui_shot.state(url)
                    say("Try it never began:", json.dumps({k: st.get(k) for k in ("dialogs", "dialog", "ask", "toast", "toasts")})[:1500])
                    with open(os.path.join(out, "state.json"), "w", encoding="utf-8") as f:
                        json.dump(st, f, indent=1, default=str)
                    return 2
                time.sleep(5)
            result["tryit"] = {"state": ts.get("state"), "reason": ts.get("reason")}
            if ts.get("state") != "live":
                return 2
            result["game_up"] = wait_for(r"in_game 0, player 1", 900, 5)        # a first run copies the card off its drive
            time.sleep(15)
        for _ in range(30):                               # the game's first run here publishes its table a minute in
            table = rig("pops", key.rsplit("-", 1)[0])
            if re.search(r"^\s*\d+\s", table, re.M):
                break
            time.sleep(5)
        pop_sw = [ln.split()[0] for ln in table.splitlines() if re.match(r"\s*\d+\s", ln) and "arget" not in ln]
        say("pop switches", table)
        if key.startswith("turtles"):                    # its bumpers are no shots: its targets' own switches start it
            pop_sw = ["46", "62", "63", "79", "92"]
        games = len(re.findall("in_game 0 -> 1", rig("modelog")))
        for _ in range(6):
            say("coin", rig("coin").strip()[-80:])
            say("game", rig("game").strip()[-120:])
            if wait_for(r"in_game 0 -> 1", 45, n=games + 1):
                break
        result["game_started"] = "in_game 0 -> 1" in log
        say("plunge", rig("plunge").strip()[-80:])
        time.sleep(6)
        result["started"] = start_mode("STEP 1 ")
        rig.shot("rig_running.png")
        if wait_for("STEP 10 ", 90, 0.5):
            time.sleep(0.7)
            rig("poke", "1")                               # the game's own spin, during ours
        if wait_for("STEP 12 ", 40, 0.5):
            time.sleep(2)
            rig("poke", "2")                               # the operator switches the disc off
        if wait_for("STEP 13 ", 40, 0.5):
            time.sleep(1)
            rig("poke", "3")
        result["ended"] = wait_for("STEP mode ends", 60)
        time.sleep(4)
        result["started_2"] = start_mode("STEP again", 1)
        time.sleep(2)
        say("tilt", rig("tilt").strip()[-120:])
        time.sleep(20)
        for _ in range(3):
            say("plunge", rig("plunge").strip()[-80:])
            time.sleep(8)
            if start_mode("STEP again", 2):
                break
        result["started_3"] = len(re.findall("STEP again", log)) >= 2
        time.sleep(2)
        say("drain", rig("drain").strip()[-80:])
        wait_for("the ball ended", 60)
        time.sleep(5)
        log = rig("modelog")
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(log)
        rig("trace", P.win_to_wsl(os.path.join(out, "trace.txt")))
        coil = re.search(r"^text disc_magnet\s+(\S+)", port, re.M).group(1)
        result["log"] = [ln[-230:] for ln in log.splitlines() if re.search(r"disc: |STEP|GAMESPIN|%s: " % coil, ln)]
        print("\n".join(result["log"]))
        return 0
    finally:
        rig("rm", "gamespin")
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1, default=str)
        try:
            webui_shot.api(url, "ui.select_tab", "emulate")
            st = webui_shot.state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                webui_shot.api(url, "emulate.toggle")
                time.sleep(15)
        except Exception as e:                        # noqa: BLE001
            print("stop:", e, flush=True)
        if proc:
            proc.terminate()
        say("rig after:", rig("ps").strip() or "(nothing running)")
        say("FINISHED")


if __name__ == "__main__":
    sys.exit(main())
