"""PAD-2616: the drawn room follows a game started from the Room lights page itself, on Stern's rigs, hidden and muted.

    python scripts/proof_pad2616_app.py <out> --slot N [--card <sdcard.raw> --version 1.17] [--light PORT] [--play 60] [--s3]

The app, on a scratch project of the card with no modes in it (and no lights, or with --light the stand-in in WSL), opens
Network > Room lights and presses "Play the game and watch the room".  A game by hand: Start, random switches, tilts, game
over.  --s3: the card is a Spike 3 one.  <out>: room.txt (what the page's state said, with the clock), film.gif (the drawn room, real speed), page pictures."""
import io
import json
import os
import random
import re
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad2251_rig as B  # noqa: E402
from proof_pad2608_rig import CARD, Wire  # noqa: E402

P, REPO = B.P, os.path.dirname(HERE)
arg = lambda name, no="": sys.argv[sys.argv.index(name) + 1] if name in sys.argv else no      # noqa: E731


def main():
    out, slot, card, light = os.path.abspath(sys.argv[1]), arg("--slot"), arg("--card", CARD), arg("--light")
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of your own, 1 to 5")
        return 2
    os.makedirs(out, exist_ok=True)
    from PIL import Image
    from playwright.sync_api import sync_playwright
    from pinball_decryptor.core import room_lights as RL
    from pinball_decryptor.plugins.stern import room_lights as SRL
    s3 = "--s3" in sys.argv
    say, rig = P.say, (B.S3Rig if s3 else P.Rig)(slot, out)
    scratch = P.rig_scratch.make("PAD-2616_rig-")
    project = os.path.join(scratch, "Godzilla LE Extract")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": arg("--version", "1.17")}, f)
    kids = []
    if light:
        rec = RL.default()
        rec["on"], rec["lights"] = True, [RL.new_light("wled", "127.0.0.1:" + light)]
        SRL.save(project, rec)
        log = os.path.join(out, "light.jsonl")
        if os.path.exists(log):
            os.remove(log)
        kids.append(subprocess.Popen(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "python3", P.win_to_wsl(
            os.path.join(REPO, "tests", "wled_stand_in.py")), "--port", light, "--log", P.win_to_wsl(log)], stdin=subprocess.DEVNULL))
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir, tmp = os.path.join(scratch, "cfg", "pinball_decryptor"), os.path.join(scratch, "tmp")
    os.makedirs(cfgdir)
    os.makedirs(tmp)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    env = {"PYTHONPATH": os.pathsep.join([__import__("site").getusersitepackages()]), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
           "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": os.environ["PAD_LABEL"], "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    proc, url = P.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    api, state = P.webui_shot.api, P.webui_shot.state
    room = lambda: (state(url).get("network") or {}).get("room") or {}                      # noqa: E731
    heard, stop = open(os.path.join(out, "room.txt"), "w", buffering=1), threading.Event()

    def listen():
        """The page's own state, as the follower's lines: what the compare of proof_pad2616_follow.py reads."""
        was = {}
        while not stop.wait(0.02):
            try:
                r = room()
            except Exception:                               # the app is closing
                continue
            said = [w for k, on, off in (("ready", "ready", ""), ("playing", "playing", "over"),
                                         ("multiball", "multiball on", "multiball off")) if r.get(k) != was.get(k)
                    for w in [on if r.get(k) else off] if w and (was or r.get(k))]
            said += [r["shot"]] * (r.get("shots", 0) > was.get("shots", 0))
            for w in said:
                heard.write("%.3f now %s\n" % (time.time(), w))
            was = r
    rc, wire = 1, None
    try:
        with sync_playwright() as pw:
            page = pw.chromium.launch(channel="msedge", args=["--mute-audio"]).new_page(viewport={"width": 1500, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api(url, "ui.pick_manufacturer", "stern")
            time.sleep(1)
            api(url, "ui.select_tab", "network")
            api(url, "network.open_sub", "lights")
            time.sleep(2)
            hint = page.get_by_role("button", name="Got it")
            hint.count() and hint.first.click()
            page.get_by_role("button", name="Play the game and watch the room").click()
            t0, last = time.time(), None
            while time.time() - t0 < 1500:
                r = room()
                now = {k: r.get(k) for k in ("known", "ready", "up", "busy", "note")}
                if now != last:
                    say("%4ds" % (time.time() - t0), now, ((state(url).get("modes") or {}).get("tryit") or {}).get("state"))
                    last = now
                if r.get("ready") or (r.get("note") and "starting" not in r["note"] and not r.get("busy") and "Reading" not in r["note"]):
                    break
                time.sleep(1)
            page.screenshot(path=os.path.join(out, "up.png"))
            if not room().get("ready"):
                return 3
            threading.Thread(target=listen, daemon=True).start()
            time.sleep(float(arg("--settle", "50")))
            swl = rig("swlist")
            start = B.buttons(swl, s3)["start"]
            num = lambda pat, no="$^": [ln.split(None, 4)[4].strip() if s3 else int(ln.split()[0])     # noqa: E731
                                        for ln in swl.splitlines()
                                        if re.search(pat, ln) and not re.search(no, ln)]
            tilt = num(r"(?i)tilt", r"(?i)slam")[0]
            play = num(r"(?i)target|sling|standup|pop|bumper|spinner|lane|ramp|orbit|loop", r"(?i)trough|outlane|shooter|launch|eos|exit")
            say("start", start, "tilt", tilt, "play", play)
            if s3:
                press = lambda sw, ms=80: rig("press", sw, str(ms))                          # noqa: E731
            else:
                wire = Wire(os.path.join(REPO, "tools", "spike2_emu"), slot, scratch)
                press = wire.press
            time.sleep(2)
            frames, film, filming = [], page.locator(".rl-room"), [True]

            def shoot(secs, until=lambda: False):
                """*secs* of film."""
                end = time.time() + secs
                while time.time() < end and not until():
                    im = Image.open(io.BytesIO(film.screenshot())).convert("RGB")
                    if filming[0]:
                        frames.append((time.time(), im))
            shoot(1.5)
            for _ in range(5):
                rig("coin")
                press(start, 200)
                shoot(8, lambda: room().get("playing"))
                if room().get("playing"):
                    break
            say("a game is on:", room())
            shoot(2.5)
            page.screenshot(path=os.path.join(out, "playing.png"))
            rig("plunge")
            shoot(1)
            filming[0], end, was = False, time.time() + float(arg("--play", "60")), room()
            while time.time() < end:                        # filmed from where a jackpot or a multiball comes
                press(random.choice(play), 60)
                r = room()
                if (r["shots"], r["multiball"]) != (was["shots"], was["multiball"]):
                    filming[0] = True
                    shoot(4)
                    page.screenshot(path=os.path.join(out, "play_%d.png" % len(frames)))
                    filming[0], was = False, room()
            say("after play:", room())
            filming[0] = True
            for ball in range(5):
                n = room()["shots"]
                for _ in range(5):
                    press(tilt)
                    shoot(1.3, lambda: room()["shots"] > n)
                    if room()["shots"] > n:
                        break
                shoot(0.8)
                if ball == 0:
                    page.screenshot(path=os.path.join(out, "tilt.png"))
                    shoot(3)
                filming[0] = False
                for _ in range(4):                          # every ball of a multiball, and one in flight
                    rig("drain")
                    shoot(3, lambda: not room()["playing"])
                shoot(8, lambda: not room()["playing"])
                filming[0] = True
                if not room()["playing"]:
                    break
                rig("plunge")
                time.sleep(4)
            shoot(4)
            say("the end:", room(), "errors", errors)
            page.screenshot(path=os.path.join(out, "over.png"))
            ims = [im.resize((round(im.width * .8), round(im.height * .8)), Image.LANCZOS) for _t, im in frames]
            ms = [max(20, min(400, round((b[0] - a[0]) * 100) * 10)) for a, b in zip(frames, frames[1:])] + [900]
            ims[0].save(os.path.join(out, "film.gif"), save_all=True, append_images=ims[1:], duration=ms, loop=0, optimize=True)
            say("film: %d frames, %.0f s" % (len(ims), sum(ms) / 1000))
            rc = 0 if not room()["playing"] and not errors else 4
    finally:
        stop.set()
        try:
            api(url, "emulate.toggle")
            time.sleep(8)
        except Exception as e:                              # the app is gone: the rig is stopped below all the same
            say("stop:", e)
        wire and wire.p.kill()
        proc.kill()
        [k.kill() for k in kids]
        say("RUN-DONE rc", rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
