"""PAD-2669: a real game drives the topper screen: how long after each thing in the game its clip is on the screen.

python scripts/proof_pad2669_rig.py <out> --slot N [--card <sdcard.raw> --version 1.17]

The app, on a scratch project of Godzilla LE with one mode, points the score feed at itself; Try it boots the card on rig
slot N (never David's; muted, hidden). A browser has /topper open. One player starts a game, starts the mode, makes a high
score, tilts to the end and types initials. <out>/result.json has every clip the browser showed and every post, on one clock.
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
from shot_pad2669 import clips  # noqa: E402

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
    import os
    from pinball_decryptor.webui import live_host
    def picked(**k):
        with open(os.environ["PAD_SHOT_PICK"], encoding="utf-8") as f:
            return f.read()
    live_host.compat.filedialog.askopenfilename = picked
    sys.argv = ["host"] + sys.argv[1:]
    sys.exit(host.main())
'''


WHAT = {"wait": "", "start": "", "mode": R.MODE, "over": "", "high": ""}
#: every clip as it comes on the screen, on this computer's clock
LOOK = r"""
(() => {
  window.seen = []; let last = null;
  const look = () => {
    const up = [...document.querySelectorAll(".layer.up")].sort((a, b) => b.style.zIndex - a.style.zIndex)[0];
    const v = up && up.querySelector("video"), id = v && v.dataset.clip;
    if (id && id !== last && v.currentTime > 0) { last = id; window.seen.push([(performance.timeOrigin + performance.now()) / 1000, id]); }
    requestAnimationFrame(look);
  };
  addEventListener("DOMContentLoaded", look);
})()
"""


def main():
    out, slot = os.path.abspath(sys.argv[1]), R.B_arg("--slot", "")
    card, ver = R.B_arg("--card", R.CARD), R.B_arg("--version", "1.17")
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of your own, 1 to 5")
        return 2
    os.makedirs(out, exist_ok=True)
    from pinball_decryptor.plugins.stern import block_modes as BM
    say, rig = P.say, P.Rig(slot, out)
    scratch = P.rig_scratch.make("PAD-2669_rig-")
    project, raw = os.path.join(scratch, "Godzilla LE Extract"), os.path.join(out, "posts.jsonl")
    os.makedirs(project)
    if os.path.exists(raw):
        os.remove(raw)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": ver}, f)
    slug, _ = BM.new_blocks_mode(project, R.MODE, shots=["Left ramp"])
    p = BM.starter(R.MODE, ["Left ramp"])
    p.update(seconds=12, wait_multiball=False)
    p = json.loads(json.dumps(p).replace('"v": 5000000}', '"v": 900000000}'))       # two ramps make a high score
    BM.save(project, slug, p)
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch2669.py"), os.path.join(scratch, "settings.json")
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
           "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-2669", "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_SHOT_PICK": os.path.join(scratch, "pick.txt")}
    proc, url = P.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    api, state = P.webui_shot.api, P.webui_shot.state
    rc, wire, web, page, result = 1, None, None, None, {}

    def posts():
        if not os.path.exists(raw):
            return []
        with open(raw, encoding="utf-8") as f:
            return [json.loads(ln) for ln in f if ln.strip()]

    def scores():
        ps = [d for _t, d in posts() if d.get("scores")]
        return ps[-1]["scores"] if ps else []

    ids = {}

    def shown():
        return [[round(t, 3), ids.get(one, one)] for t, one in page.evaluate("window.seen")]

    try:
        api(url, "ui.pick_manufacturer", "stern")
        api(url, "ui.select_tab", "network")
        time.sleep(4)
        api(url, "network.live_do", "turn", True)
        for _ in range(30):
            time.sleep(1)
            if ((state(url).get("network") or {}).get("live") or {}).get("tv"):
                break
        from playwright.sync_api import sync_playwright
        made = clips(scratch)
        for what, words in WHAT.items():
            with open(env["PAD_SHOT_PICK"], "w", encoding="utf-8") as f:
                f.write(made[what])
            api(url, "network.live_do", "topper_pick", what, words if what == "mode" else "")
            for _ in range(100):
                time.sleep(0.2)
                top = state(url)["network"]["live"]["topper"]
                got = next((x for x in top["rows"] if x["what"] == what), None)
                if got and got["clip"]:
                    ids[os.path.basename(got["clip"]["thumb"])[:16]] = what
                    break
        say("clips:", ids)
        web = sync_playwright().start()
        page = web.chromium.launch(channel="chrome").new_page(viewport={"width": 1280, "height": 720})
        page.add_init_script(LOOK)
        page.goto("http://127.0.0.1:%s/topper" % re.search(r":(\d+)/", state(url)["network"]["live"]["tv"]).group(1))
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
        rig("plunge")
        time.sleep(8)

        def event(what):
            return [d for _t, d in posts() if d.get("event") == what]

        for i in range(40):                                     # the ramp starts the mode, then scores in it
            wire.press(ramp[0])
            time.sleep(1.5)
            if event("mode_start") and scores() and max(scores()) > 3e9:
                break
        say("mode:", event("mode_start")[:1], scores())
        time.sleep(4)
        for turn in range(8):                                   # three balls, tilted away
            n = len(wire.lines)
            for _ in range(4):
                wire.press(tilt)
                time.sleep(1.2)
            for _ in range(4):
                rig("drain")
                if wire.find("LOG", r"score feed: game \d+ over|ball \d", n, 10):
                    break
            if event("game_end"):
                break
            rig("plunge")
            time.sleep(4)
        say("over:", len(event("game_end")))
        for i in range(30):                                     # Start takes each letter of the initials
            wire.press(start_sw, 150)
            time.sleep(1.5)
            if i % 5 == 0:
                rig.shot("initials_%d.png" % i)
            if event("high_score"):
                rc = 0
                break
        time.sleep(8)
        page.screenshot(path=os.path.join(out, "page_after.png"))
    finally:
        ps = posts()
        if page:
            result = {"shown": shown(), "posts": [[round(t, 3), d] for t, d in ps if d.get("event") != "score"],
                      "moments": [[round(float(ln.split(" ", 1)[0]) - wire.offset, 3), ln.split(" ", 2)[2][:160]] for ln in wire.lines
                                  if " LOG " in ln and re.search(r"new game|KAIJU|game \d+ over|high score", ln)] if wire else []}
            with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
                json.dump(result, f, indent=0)
            page.context.browser.close()
            web.stop()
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
