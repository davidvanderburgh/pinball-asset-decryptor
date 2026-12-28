"""PAD-2622 rig proof: 48 character variable names on the machine, two saved ones alike but for their last character.

python scripts/proof_pad2622_rig.py <out> --slot N [--card <sdcard.raw> --version 1.17]

Two blocks modes of Godzilla LE. A CHILD adds 1 to one saved variable, 10 to the other and 1 to a shared one at any
shot, and logs all three; B PARENT logs the shared one. Try it puts both on rig slot N (never David's; muted, hidden).
A short game of two balls. Saved in <out>: result.json, mode.log, frames, and the store's file as the game wrote it.
"""
import json
import os
import re
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad2251_rig as B  # noqa: E402

P, REPO = B.P, os.path.dirname(HERE)
CARD = r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike2\godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw"
ONE = "ramp shots made while the whole city is on fire1"
TWO, SHARED = ONE[:-1] + "2", "ramp shots both of these modes count as their ow"


def arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def program(name, child):
    from pinball_decryptor.plugins.stern import block_modes as BM
    say = lambda n: {"op": "log", "what": "data", "value": {"k": "var", "name": n}}               # noqa: E731
    add = lambda n, by: {"op": "change", "var": n, "by": {"k": "num", "v": by}}                   # noqa: E731
    vars_ = [{"name": SHARED, "reset": "game", "shared": True}]
    do = [say(SHARED)]
    if child:
        vars_ += [{"name": ONE, "reset": "saved_all"}, {"name": TWO, "reset": "saved_all"}]
        do = [add(ONE, 1), add(TWO, 10), add(SHARED, 1), say(ONE), say(TWO), say(SHARED)]
    p = BM.starter(name, ["Left ramp"])
    p.update(name=name, vars=vars_, screen=False, music="", scripts=[{"hat": {"kind": "any_shot", "when": "any"}, "do": do}])
    return p


def main():
    out, slot = os.path.abspath(sys.argv[1]), arg("--slot", "")
    card, ver = arg("--card", CARD), arg("--version", "1.17")
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of your own, 1 to 5")
        return 2
    os.makedirs(out, exist_ok=True)
    from pinball_decryptor.plugins.stern import block_modes as BM, mode_project as MP
    say, rig = P.say, P.Rig(slot, out)
    scratch = P.rig_scratch.make("PAD-2622_rig-")
    project = os.path.join(scratch, "Godzilla LE Extract")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": ver}, f)
    slugs = []
    for name, child in (("A CHILD", True), ("B PARENT", False)):
        slug, _ = BM.new_blocks_mode(project, name, shots=["Left ramp"])
        BM.save(project, slug, program(name, child))
        slugs.append(slug)
        say(slug, "problems:", BM.problems(BM.load(project, slug), folder=MP.mode_folder(project, slug)))
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch2622.py"), os.path.join(scratch, "settings.json")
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
    result, rc = {"card": os.path.basename(card), "modes": slugs, "steps": []}, 1

    def values(label, sws):
        rig.new_lines()
        for sw in sws:
            rig("press", sw, 120)
            time.sleep(2)
        got = [(m.group(1)[0] + " " + m.group(2), int(m.group(3))) for ln in rig.new_lines()
               for m in [re.search(r"\[(A CHILD|B PARENT)\].*?(\S+) = (\d+)", ln)] if m]
        result["steps"].append({"step": label, "values": got})
        say("%-34s %s" % (label, " ".join("%s=%d" % (n, v) for n, v in got)))
        return got

    def count(pat):
        return len(re.findall(pat, rig("modelog")))

    def begin(players):
        """A new game, Start pressed again only when the log shows none began (a second press adds a player)."""
        was = count(r"\] new game \(")
        for _ in range(5):
            rig("coin")
            rig("game")
            time.sleep(4)
            if count(r"\] new game \(") > was or count(r"in_game 0 -> 1, player \d -> 1, player 1 score .* -> 0") > was:
                break
            time.sleep(8)
        else:
            say("no new game began")
        for _ in range(players - 1):
            rig("press", start_sw, 200)
            time.sleep(3)
        rig("plunge")
        time.sleep(6)

    def end_ball():
        for _ in range(4):
            rig("press", tilt, 120)
            time.sleep(3)
        time.sleep(3)
        rig("drain")
        time.sleep(18)
        rig("plunge")
        time.sleep(6)

    try:
        api(url, "ui.pick_manufacturer", "stern")
        api(url, "ui.select_tab", "modes")
        time.sleep(3)
        api(url, "modes.select", slugs[1], "code")
        time.sleep(2)
        say("tryit:", api(url, "modes.tryit"))
        t0, last, ts = time.time(), None, {}
        while time.time() - t0 < 2400:
            ts = (state(url).get("modes", {}) or {}).get("tryit") or {}
            now = (ts.get("state"), (ts.get("reason") or "")[:300])
            if now != last:
                say("%5ds tryit %s" % (time.time() - t0, now))
                last = now
            if ts.get("state") in ("live", "ended", "failed"):
                break
            if ts.get("state") in (None, "idle") and time.time() - t0 > 25 and int(time.time() - t0) % 30 < 5:
                say("tryit again:", api(url, "modes.tryit"))      # refused while the card is still being cached
            time.sleep(5)
        if ts.get("state") != "live":
            return 2
        time.sleep(60)
        swl = rig("swlist")
        with open(os.path.join(out, "switches.txt"), "w", encoding="utf-8") as f:
            f.write(swl)
        start_sw = B.buttons(swl, False)["start"]
        tilt = next(int(re.search(r"\d+", ln).group()) for ln in swl.splitlines()
                    if re.search(r"(?i)tilt", ln) and not re.search(r"(?i)slam", ln))
        hit = [int(re.search(r"\d+", ln).group()) for ln in swl.splitlines()
               if re.search(r"(?i)ramp.*(made|exit)|scoop|powerline|power line", ln)][:3]
        say("start", start_sw, "tilt", tilt, "hits", hit)
        begin(1)
        values("game 1, ball 1", hit)
        rig.shot("game1.png")
        end_ball()
        values("game 1, ball 2", hit[:2])
        rig.shot("game1_ball2.png")
        rc = 0
    finally:
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))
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


if __name__ == "__main__":
    sys.exit(main())
