"""PAD-1665 emulator proof: a game made of rule cards only plays the same on the machine.

    python scripts/proof_pad1665_rig.py <out_dir> --slot N

Apple catch (core/video_mode/rules.apple_catch: an empty custom phase, a basket, an apple, a timer, a counter and
five rule cards) is put on James Bond LE 1.06 as a C code mode, ``vmcatch``, the way PAD-1663's proof put its rhythm
mode there: the video mode engine (vm_engine.c with the rule cards' vm_rules.c), built under mode.so's rules for the
machine's ARM, steps once a tick, 60 a second. It plays twice: on the buttons the engine's bot pressed natively (a
win: every apple caught for 30 s), then with no buttons (a loss: three apples missed). Each play's end (outcome,
score, steps, the draw list hash) is logged and held to the native build's on this PC.

Saved in <out_dir>: mode.log and catch.json.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import webui_shot  # noqa: E402
import rig_scratch  # noqa: E402  (PAD-1706: the scratch is removed when the run ends)
import proof_pad1667_rig as P  # noqa: E402  (its rig helper, launcher, card and C byte tables)

SLUG = "vmcatch"
ENGINE = P.ENGINE
IDLE_STEPS = 4000

MODE_C = r'''/* vmcatch.c - PAD-1665 rig proof: apple catch, a video mode of rule cards only, played by the video mode engine.
 * Start mode now (dump/vmcatch.start) starts it: the bot's buttons first (a win), then no buttons (a loss); each
 * play's end is logged with its draw list hash, for the native build's to be held against. */
#include "pad_mode.h"
#include "vm_engine.c"
#include "vm_proof_data.h"

#define FOLDER "vmcatch"
static vm_engine E;
static unsigned long step, t0;
static int running, play_no, scores, hurts;

static void begin(void)
{
    vm_start(&E, VM_SEED, 0);
    step = 0; t0 = pm_ms(); scores = hurts = 0;
    pm_log("vmcatch: play %d (%s) started at %lu ms", play_no, play_no == 1 ? "the bot's buttons" : "no buttons", t0);
}
static void start(const char *why)
{
    int err;
    if (running) return;
    err = vm_load(&E, VM_PACK, (uint32_t)sizeof VM_PACK);
    if (err) { pm_log("vmcatch: the pack did not load (%d at word %d)", err, (int)E.err_at); return; }
    pm_log("vmcatch: loaded (%s), %u rule cards, %u bytes of pack", why, (unsigned)E.doc.nrule, (unsigned)sizeof VM_PACK);
    running = 1; play_no = 1;
    begin();
}
static void end(const char *why)
{
    pm_log("vmcatch: play %d ended (%s) after %lu steps in %lu ms, outcome %d, score %d, scored %d times, hurt %d times, "
           "card runs %d dropped %d, hash %08x%08x", play_no, why, step, pm_ms() - t0, (int)E.outcome, (int)E.score, scores,
           hurts, (int)E.rules_fired, (int)E.rules_dropped, (unsigned)(E.hash >> 32), (unsigned)E.hash);
    if (play_no == 1) { play_no = 2; begin(); } else running = 0;
}
static void on_init(void) { pm_log("vmcatch: ready on %s %s", pm_game(), pm_version()); }
static void on_tick(void)
{
    int i, more;
    uint32_t in;
    if (pm_trigger(FOLDER ".start")) start("trigger file");
    if (!running) return;
    if (play_no == 1 && step >= sizeof VM_INPUTS) { end("out of recorded buttons"); return; }
    if (play_no == 2 && step >= VM_IDLE_STEPS) { end("out of steps"); return; }
    in = play_no == 1 ? VM_INPUTS[step] : 0;
    more = vm_step(&E, in);                    /* one engine step a tick: the engine's own 60 a second */
    for (i = 0; i < E.nevents; i++) {
        if (E.events[i].type == VM_EV_SCORE) scores++;
        else if (E.events[i].type == VM_EV_HURT) hurts++;
    }
    if (step % 300 == 0) pm_log("vmcatch: play %d step %lu at %lu ms, score %d, health %d, things %d", play_no, step,
                                pm_ms(), (int)E.score, (int)E.health, (int)E.nthings);
    step++;
    if (!more) end("the video mode finished");
}
static const struct pm_mode vmcatch = { .name = "vmcatch", .init = on_init, .tick = on_tick };
PM_REGISTER(vmcatch);
'''


def native(scratch):
    """Apple catch's pack, the bot's buttons, and both plays' ends from the native build on this PC."""
    from pinball_decryptor.core.video_mode import compiler as C, rules as RU
    from pinball_decryptor.core.video_mode.engine import build
    doc, _ = RU.apple_catch()
    comp = C.compile_doc(doc)
    assert comp.ok, comp.problems
    exe = build.build_native(os.path.join(scratch, "native"))
    pack, rec, idle = (os.path.join(scratch, n) for n in ("c.pack", "bot.inputs", "idle.inputs"))
    with open(pack, "wb") as f:
        f.write(comp.pack)
    with open(idle, "wb") as f:
        f.write(bytes(IDLE_STEPS))
    end = lambda o: dict(kv.split("=") for kv in [x for x in o.splitlines() if x.startswith("END")][-1].split()[1:])  # noqa: E731
    bot = end(subprocess.run([exe, pack, "--bot", "--record", rec, "--quiet"], capture_output=True, text=True, check=True).stdout)
    still = end(subprocess.run([exe, pack, "--inputs", idle, "--max", str(IDLE_STEPS), "--quiet"], capture_output=True,
                               text=True, check=True).stdout)
    with open(rec, "rb") as f:
        inputs = f.read()
    return comp, inputs, bot, still


def make_mode(project, comp, inputs):
    folder = os.path.join(project, "modes", SLUG)
    os.makedirs(folder, exist_ok=True)
    for f in os.listdir(ENGINE):            # the engine and every file it includes (vm_kinds2.c, vm_rules.c, ...)
        if f.endswith((".c", ".h")) and f not in ("vm_cli.c", "vm_wasm.c", "vm_bot.c", "vm_bot.h"):
            shutil.copy2(os.path.join(ENGINE, f), os.path.join(folder, f))
    with open(os.path.join(folder, "vm_proof_data.h"), "w", encoding="utf-8", newline="\n") as f:
        f.write("/* GENERATED by scripts/proof_pad1665_rig.py: apple catch's pack and the bot's buttons */\n")
        f.write("#define VM_SEED 1u\n#define VM_IDLE_STEPS %d\n" % IDLE_STEPS)
        f.write(P.c_bytes("VM_PACK", comp.pack))
        f.write(P.c_bytes("VM_INPUTS", inputs))
    with open(os.path.join(folder, SLUG + ".c"), "w", encoding="utf-8", newline="\n") as f:
        f.write(MODE_C)
    with open(os.path.join(folder, "assets.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"format": 1, "name": "APPLE CATCH CARDS", "seconds": 120, "screen": False}, f, indent=1)


def check(log):
    end_re = re.compile(r"vmcatch: play (\d) ended \(([^)]*)\) after (\d+) steps in (\d+) ms, outcome (-?\d+), score (\d+), "
                        r"scored (\d+) times, hurt (\d+) times, card runs (\d+) dropped (\d+), hash (\w+)")
    out = {"loaded": bool(re.search(r"vmcatch: loaded", log))}
    for m in end_re.finditer(log):
        out["play%s" % m.group(1)] = {"why": m.group(2), "steps": int(m.group(3)), "ms": int(m.group(4)),
                                      "outcome": int(m.group(5)), "score": int(m.group(6)), "scored": int(m.group(7)),
                                      "hurt": int(m.group(8)), "card_runs": int(m.group(9)), "dropped": int(m.group(10)),
                                      "hash": m.group(11)}
    return out


def main():
    out_dir = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else ""
    if slot not in ("1", "2", "3", "4", "5"):        # never the base rig (an empty or 0 slot is David's own)
        print("refused: --slot must be a rig slot of 1 to 5 taken for PAD-1665, not %r" % slot)
        return 2
    os.makedirs(out_dir, exist_ok=True)
    with open(P.RIGSH_WIN, "w", encoding="utf-8", newline="\n") as f:
        f.write(P.RIG_HELPER.replace("PAD-1030-check", "PAD-1665") % {"slot": slot, "rig": P.win_to_wsl(os.path.join(REPO, "tools", "spike2_emu"))})
    scratch = rig_scratch.make("pad1665rig-")
    project = os.path.join(scratch, "Bond LE 1.06 Extract")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": P.CARD, "input_name": os.path.basename(P.CARD), "card_version": "1.06"}, f)
    comp, inputs, bot, still = native(scratch)
    make_mode(project, comp, inputs)
    print("native: bot", bot, "idle", still, flush=True)
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch1665.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "emulate_card": P.CARD, "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")      # a rig run is always muted
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-1665",
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    print("server", url.split("?")[0], "scratch", scratch, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        webui_shot.api(url, "modes.select", SLUG, "code")
        time.sleep(2)
        webui_shot.api(url, "modes.tryit")
        t0, last, ts = time.time(), None, {}
        while time.time() - t0 < 3600:
            ts = (webui_shot.state(url).get("modes", {}) or {}).get("tryit") or {}
            now = (ts.get("state"), (ts.get("reason") or "")[:300])
            if now != last:
                print("%5ds tryit %s" % (time.time() - t0, now), flush=True)
                last = now
            if ts.get("state") in ("live", "ended", "failed"):
                break
            time.sleep(10)
        if (ts.get("state") or "") != "live":
            return 2
        time.sleep(90)
        for k in ("coin", "game"):
            print(k, P.rig(k)[1].strip()[-200:], flush=True)
        time.sleep(25)
        P.rig("plunge")
        time.sleep(10)
        webui_shot.api(url, "modes.start_now")
        time.sleep((len(inputs) + 600) / 60.0 + 30)
        log = P.rig("modelog")[1]
        with open(os.path.join(out_dir, "mode.log"), "w", encoding="utf-8") as f:
            f.write(log)
        res = check(log)
        res["native"] = {"play1": bot, "play2": still}
        res["same"] = {"play1": res.get("play1", {}).get("hash", "").lower() == bot["hash"].lower(),
                       "play2": res.get("play2", {}).get("hash", "").lower() == still["hash"].lower()}
        with open(os.path.join(out_dir, "catch.json"), "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)
        print(json.dumps(res), flush=True)
        return 0
    finally:
        try:
            webui_shot.api(url, "ui.select_tab", "emulate")
            st = webui_shot.state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                webui_shot.api(url, "emulate.toggle")
                time.sleep(20)
        except Exception as e:                        # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()


if __name__ == "__main__":
    if "--recheck" in sys.argv:
        with open(os.path.join(sys.argv[1], "mode.log"), encoding="utf-8") as f:
            print(json.dumps(check(f.read())))
        sys.exit(0)
    sys.exit(main() or 0)
