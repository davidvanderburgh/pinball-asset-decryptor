"""PAD-2267 emulator proof: Godzilla keeps three shots in one variable with the bit operators.

The project: one blocks mode, BIT BANK (60 s). The Building starts it. Each "Mecha exit bottom" hit while it runs does
targets OR (1 << n) and n up by 1, so three hits set bits 1, 2 and 4; an If on (targets AND 4) says whether the third
is in yet. "Mecha exit top" then flips and clears bits, and shifts a bit up by 40 and back down by 39. The start runs
every operator once (tools/mode_views/bits_case.py). On Godzilla LE 1.16, hidden and muted on rig slot N.

    python scripts/proof_pad2267_rig.py <out dir> --slot N

Saved in <out>: a rig shot, mode.log, result.json."""

import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools", "mode_views"))
import bits_case as BC  # noqa: E402
import proof_pad1668_rig as P  # noqa: E402

P.RIG_HELPER = P.RIG_HELPER.replace("PAD-1668", "PAD-2267")
REPO, say, webui_shot, rig_scratch = P.REPO, P.say, P.webui_shot, P.rig_scratch
CARD, VER, LABEL = P.CARDS["godzilla"][:3]
if not os.path.isfile(CARD):
    CARD = os.path.join(os.path.dirname(CARD), "older versions", os.path.basename(CARD))
BLOCKS = "bit_bank"
BOTTOM, TOP, BUILDING = 51, 50, 77


def program():
    n = lambda v: {"k": "num", "v": v}                                                     # noqa: E731
    var = lambda name: {"k": "var", "name": name}                                          # noqa: E731
    op = lambda o, a, b: {"k": "op", "op": o, "a": a, "b": b}                              # noqa: E731
    log = lambda text: {"op": "log", "text": text}                                         # noqa: E731
    change = lambda name, how, by: {"op": "change", "var": name, "how": how, "by": by}     # noqa: E731

    def on(cond_op, a, b, yes, no=None):
        return {"op": "if", "cond": {"k": "cmp", "op": cond_op, "a": a, "b": b}, "then": [log(yes)],
                "else": [log(no)] if no else []}
    t = var("targets")
    return {
        "name": "BIT BANK", "seconds": 60, "ends_on_drain": False, "game_modes": "block",
        "vars": [{"name": "targets", "reset": "mode"}, {"name": "n", "reset": "mode"}] + BC.VARS, "timers": [],
        "scripts": [
            {"hat": {"kind": "shot", "shot": "Building", "when": "idle"}, "do": [{"op": "start_mode"}]},
            {"hat": {"kind": "mode_start"}, "do": BC.blocks()},
            {"hat": {"kind": "shot", "shot": "Mecha exit bottom", "when": "running"}, "do": [
                change("targets", "or", op("<<", n(1), var("n"))), change("n", "add", n(1)),
                on("==", t, n(1), "CHECK targets 1"), on("==", t, n(3), "CHECK targets 3"),
                on("==", t, n(7), "CHECK targets 7"),
                on("!=", op("&", t, n(4)), n(0), "CHECK bit 4 on", "CHECK bit 4 off")]},
            {"hat": {"kind": "shot", "shot": "Mecha exit top", "when": "running"}, "do": [
                change("targets", "xor", n(5)), on("==", t, n(2), "CHECK xor 2", "CHECK xor WRONG"),
                change("targets", "or", n(9)), change("targets", "clear", n(10)),
                on("==", t, n(1), "CHECK clear 1", "CHECK clear WRONG"),
                change("targets", "shl", n(40)), on(">", t, n(1000000000000), "CHECK far up", "CHECK far WRONG"),
                change("targets", "shr", n(39)), on("==", t, n(2), "CHECK back 2", "CHECK back WRONG")]},
        ],
    }


def main():
    out = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else ""
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of 1 to 5 taken for PAD-2267, not %r" % slot)
        return 2
    os.makedirs(out, exist_ok=True)
    result = {"card": LABEL}
    rig = P.Rig(slot, out)
    scratch = rig_scratch.make("pad2267rig-")
    project = os.path.join(scratch, "%s Extract" % LABEL)
    bdir = os.path.join(project, "modes", BLOCKS)
    os.makedirs(bdir)
    with open(os.path.join(bdir, "blocks.json"), "w", encoding="utf-8") as f:
        json.dump(program(), f, indent=1)
    from pinball_decryptor.plugins.stern import block_modes as BM
    BM.save(project, BLOCKS, BM.load(project, BLOCKS))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": VER}, f)
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch2267.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "emulate_card": CARD, "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-2267",
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_PWLIB": r"C:\tmp\pwlib"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0], "scratch", scratch)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        say("rig before:", rig("ps").strip() or "(nothing running)")
        webui_shot.api(url, "modes.tryit")
        t0, last, ts = time.time(), None, {}
        while time.time() - t0 < 3600:
            ts = (webui_shot.state(url).get("modes", {}) or {}).get("tryit") or {}
            now = (ts.get("state"), (ts.get("reason") or "")[:300])
            if now != last:
                say("%5ds tryit %s" % (time.time() - t0, now))
                last = now
            if ts.get("state") in ("live", "ended", "failed"):
                break
            time.sleep(10)
        result["tryit"] = {"state": ts.get("state"), "reason": ts.get("reason")}
        if (ts.get("state") or "") != "live":
            return 2
        time.sleep(90)
        for _ in range(6):
            say("coin", rig("coin").strip()[-80:])
            say("game", rig("game").strip()[-120:])
            time.sleep(25)
            if re.search(r"in_game 0 -> 1", rig("modelog")):
                break
            time.sleep(30)
        result["game_started"] = bool(re.search(r"in_game 0 -> 1", rig("modelog")))
        say("plunge", rig("plunge").strip()[-80:])
        time.sleep(8)
        say("building", rig("press", BUILDING, 150).strip()[-80:])
        time.sleep(6)
        for sw in (BOTTOM, BOTTOM, BOTTOM, TOP):
            say("running press", sw, rig("press", sw, 150).strip()[-80:])
            time.sleep(3)
        rig.shot("rig_after.png")
        log = rig("modelog")
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(log)
        result["checks"] = [ln for ln in log.splitlines() if "CHECK " in ln or "bits " in ln]
        want = ["CHECK targets 1", "CHECK bit 4 off", "CHECK targets 3", "CHECK bit 4 off", "CHECK targets 7",
                "CHECK bit 4 on", "CHECK xor 2", "CHECK clear 1", "CHECK far up", "CHECK back 2"]
        got = [w.group(0) for w in re.finditer(r"CHECK [a-z0-9 ]+(?:WRONG)?", log)]
        result["passed"] = ([g.strip() for g in got] == want and all(e in log for e in BC.expect())
                            and "WRONG" not in log)
        say("passed", result["passed"], got)
        return 0
    finally:
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1, default=str)
        try:
            webui_shot.api(url, "ui.select_tab", "emulate")
            st = webui_shot.state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                webui_shot.api(url, "emulate.toggle")
                time.sleep(20)
        except Exception as e:                        # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        say("rig after:", rig("ps").strip() or "(nothing running)")


if __name__ == "__main__":
    sys.exit(main() or 0)
