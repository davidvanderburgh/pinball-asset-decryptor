"""PAD-2657: records what a machine posts while two players play one game, for the moments on the TV and stream pages.

python scripts/proof_pad2657_rig.py <out> --slot N [--card <sdcard.raw> --version 1.17]

The app, on a scratch project of Godzilla LE, points the score feed at itself; Try it boots the card on rig slot N (never
David's; muted, hidden). Player 1 scores, player 2 passes them, and the game is tilted to its end. Every post is kept with
its time in <out>/posts.json ([[seconds, doc], ...]): scripts/shot_pad2657.py plays it into the pages again.
"""
import json
import os
import re
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad2608_rig as R  # noqa: E402

P, B = R.P, R.B
LAUNCHER = r'''
import json, sys, time
sys.path.insert(0, %r)
if __name__ == "__main__":
    from pinball_decryptor.core import phone_page
    from pinball_decryptor.webui import host
    take = phone_page.ScoreBoard.take
    def keep(self, source, doc, *a, **k):
        with open(%r, "a", encoding="utf-8") as f:
            f.write(json.dumps([time.time(), doc]) + "\n")
        return take(self, source, doc, *a, **k)
    phone_page.ScoreBoard.take = keep
    sys.argv = ["host"] + sys.argv[1:]
    sys.exit(host.main())
'''


def main():
    out, slot = os.path.abspath(sys.argv[1]), R.B_arg("--slot", "")
    card, ver = R.B_arg("--card", R.CARD), R.B_arg("--version", "1.17")
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of your own, 1 to 5")
        return 2
    os.makedirs(out, exist_ok=True)
    from pinball_decryptor.plugins.stern import block_modes as BM
    say, rig = P.say, P.Rig(slot, out)
    scratch = P.rig_scratch.make("PAD-2657_rig-")
    project, raw = os.path.join(scratch, "Godzilla LE Extract"), os.path.join(out, "posts.jsonl")
    os.makedirs(project)
    if os.path.exists(raw):
        os.remove(raw)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": ver}, f)
    slug, _ = BM.new_blocks_mode(project, R.MODE, shots=["Left ramp"])
    p = BM.starter(R.MODE, ["Left ramp"])
    p.update(seconds=12, wait_multiball=False)
    BM.save(project, slug, p)
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch2657.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % (R.REPO, raw))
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
    rc, wire = 1, None

    def posts():
        if not os.path.exists(raw):
            return []
        with open(raw, encoding="utf-8") as f:
            return [json.loads(ln) for ln in f if ln.strip()]

    def scores():
        ps = [d for _t, d in posts() if d.get("scores")]
        return ps[-1]["scores"] if ps else []

    try:
        api(url, "ui.pick_manufacturer", "stern")
        api(url, "ui.select_tab", "network")
        time.sleep(4)
        api(url, "network.live_do", "turn", True)
        for _ in range(30):
            time.sleep(1)
            if ((state(url).get("network") or {}).get("live") or {}).get("tv"):
                break
        say("send scores here:", api(url, "network.phone_scores"))
        time.sleep(2)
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
        for _ in range(75):                                     # the card may still be on its way into the cache
            time.sleep(10)
            armed = [ln for ln in rig("modelog").splitlines() if "score feed" in ln]
            if armed:
                break
        say("feed on the machine:", armed[:2], ts)
        say(rig("ps")[:600])
        rig.shot("attract.png")
        if not armed:
            return 4
        time.sleep(25)
        swl = rig("swlist")
        start_sw = B.buttons(swl, False)["start"]
        num = lambda pat, no="$^": [int(re.search(r"\d+", ln).group()) for ln in swl.splitlines()   # noqa: E731
                                    if re.search(pat, ln) and not re.search(no, ln)]
        tilt, ramp = num(r"(?i)tilt", r"(?i)slam")[0], num(r"(?i)\bL(eft)? ramp made")
        hits = [s for s in num(r"(?i)target|sling|standup|pop|bumper|spinner|lane") if s not in ramp][:6]
        wire = R.Wire(os.path.join(R.REPO, "tools", "spike2_emu"), slot, scratch)
        time.sleep(3)
        wire.clock()
        began = None
        for _ in range(4):                                      # credits enough for the second player too
            rig("coin")
        for _ in range(5):
            rig("coin")
            n = len(wire.lines)
            wire.press(start_sw, 200)
            began = wire.find("LOG", r"new game \(|in_game 0 -> 1", n, 8)
            if began:
                break
        say("game:", began)
        if not began:
            return 3
        for _ in range(6):                                      # Start again on ball 1 adds player 2
            time.sleep(3)
            wire.press(start_sw, 200)
            time.sleep(2)
            if any(d.get("players") == 2 for _t, d in posts()):
                break
        else:
            say("player 2 did not join")
            return 5
        say("two players")
        rig("plunge")
        time.sleep(6)
        ball, up = 1, 1
        for turn in range(16):
            mine = 0
            for i in range(40):                                 # the one up scores: player 1 a little, player 2 until past them
                wire.press(hits[i % len(hits)])
                time.sleep(1.1)
                mine += 1
                s = scores()
                if up == 1 and mine >= 5:
                    break
                if up == 2 and len(s) > 1 and s[1] > s[0] * 1.1 and mine >= 6:
                    break
            say("turn %d, player %d: %s" % (turn, up, scores()))
            time.sleep(2)
            n = len(wire.lines)
            for _ in range(4):
                wire.press(tilt)
                time.sleep(1.5)
            for _ in range(4):                                  # a ball can still be on its way to the trough
                rig("drain")
                ch = wire.find("LOG", r"in_game 0 -> 1|score feed: game \d+ over", n, 14)
                if ch:
                    break
            say(ch)
            if ch and "over" in ch[1]:
                rc = 0
                break
            if ch:
                m = re.search(r"player \d -> (\d)", ch[1])
                up = int(m.group(1)) if m else up
            rig("plunge")
            time.sleep(4)
        time.sleep(20)
        rig.shot("over_machine.png")
    finally:
        ps = posts()
        with open(os.path.join(out, "posts.json"), "w", encoding="utf-8") as f:
            json.dump([[round(t - ps[0][0], 2), d] for t, d in ps], f)
        say(len(ps), "posts, scores at the end", scores())
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))
        if wire:
            wire.p.kill()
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
