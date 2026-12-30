"""PAD-2718 rig proof: two trophies earned in an emulated two-player game, each by the right player, once.

python scripts/proof_pad2718_rig.py <out> --slot N [--card <sdcard.raw> --version 1.17] [--points 20000000]

The app on a scratch project of Godzilla LE, the score feed pointed at itself, Ann and Bob typed on the phone page; Try it boots
the card on rig slot N (take its lock first; never David's; muted, hidden). Ann starts the mode, scores in it and lets its clock
run out (played, not won); Bob starts it and makes its end shot (won). Ann passes the score trophy's points, Bob stays under.
Then the machine's last reports are sent again, the app is started again, and it reads the game's own recording: still one
trophy each. Last, a store that never heard a report gives the same two from the recording alone. Saved in <out>: posts.json,
result.json, mode.log, the recording, pictures of the TV and the phone page."""
import json
import os
import re
import shutil
import site
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad2608_rig as R  # noqa: E402
from proof_pad2657_rig import LAUNCHER  # noqa: E402

P, B = R.P, R.B
WHO = ["Ann", "Bob"]
SHOTS = ["Left ramp", "Right ramp"]


def program(BM):
    num = lambda v: {"k": "num", "v": v}                                        # noqa: E731
    p = BM.starter(R.MODE, SHOTS)
    p.update(seconds=15, wait_multiball=False, game_modes="stack", vars=[], scripts=[
        {"hat": {"kind": "shot", "shot": SHOTS[0], "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "shot", "shot": SHOTS[0], "when": "running"}, "do": [{"op": "score", "points": num(3000000)}]},
        {"hat": {"kind": "shot", "shot": SHOTS[1], "when": "running"},
         "do": [{"op": "score", "points": num(1000000)}, {"op": "end_mode", "won": True}]}])
    return p


def again(rig, port, host, docs):
    """The same reports once more, from the machine's own address."""
    path = os.path.join(rig.out, "again.py")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("import json, urllib.request\nfor path, d in json.loads(%r):\n    r = urllib.request.Request('http://%s:%s' + path, "
                "json.dumps(d).encode(), {'Content-Type': 'application/json'})\n    print(urllib.request.urlopen(r, timeout=10).status)\n"
                % (json.dumps(docs), host, port))
    r = subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "python3", P.win_to_wsl(path)], capture_output=True, text=True,
                       timeout=60, env=dict(os.environ, MSYS_NO_PATHCONV="1"))
    return (r.stdout + r.stderr[-300:]).split()


def main():
    out, slot = os.path.abspath(sys.argv[1]), R.B_arg("--slot", "")
    card, ver, points = R.B_arg("--card", R.CARD), R.B_arg("--version", "1.17"), int(R.B_arg("--points", "20000000"))
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of your own, 1 to 5")
        return 2
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    from pinball_decryptor.plugins.stern import block_modes as BM
    say, rig, began_at = P.say, P.Rig(slot, out), time.time()
    scratch = P.rig_scratch.make("PAD-2718_rig-")
    project, raw = os.path.join(scratch, "Godzilla LE Extract"), os.path.join(out, "posts.jsonl")
    os.makedirs(project)
    if os.path.exists(raw):
        os.remove(raw)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": ver}, f)
    slug, _ = BM.new_blocks_mode(project, R.MODE, shots=SHOTS)
    BM.save(project, slug, program(BM))
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch2718.py"), os.path.join(scratch, "settings.json")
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
    start = lambda s: P.webui_shot.start_server(s, scratch, app_cmd=[sys.executable, launcher], extra_env=env)   # noqa: E731
    proc, url = start(settings)
    api, state = P.webui_shot.api, P.webui_shot.state
    rc, wire, result, pw = 1, None, {}, sync_playwright().start()
    browser = pw.chromium.launch(channel="msedge")

    def posts():
        if not os.path.exists(raw):
            return []
        with open(raw, encoding="utf-8") as f:
            return [json.loads(ln) for ln in f if ln.strip()]

    def last(key):
        ps = [d for _t, d in posts() if d.get(key)]
        return ps[-1][key] if ps else []

    def net():
        return state(url).get("network") or {}

    def has():
        """{trophy: [who has it]} as the app's page shows it."""
        return {t["name"]: [a["name"] for a in t["has"]] for t in net()["trophies"]["items"]}

    def pages_on():
        for _ in range(40):
            n = net()
            if (n.get("live") or {}).get("tv") and (n.get("phone") or {}).get("link"):
                return n["phone"]["link"]
            time.sleep(1)
        raise SystemExit("the pages did not come on")

    def look(name, times=1):
        for i in range(times):
            tv.screenshot(path=os.path.join(out, "%s_tv%d.png" % (name, i)), animations="allow")
            phone.screenshot(path=os.path.join(out, "%s_phone%d.png" % (name, i)), animations="allow")
            if i < times - 1:
                time.sleep(1)

    try:
        api(url, "ui.pick_manufacturer", "stern")
        api(url, "ui.select_tab", "network")
        time.sleep(3)
        api(url, "network.phone_set", True)
        api(url, "network.live_do", "turn", True)
        link = pages_on()
        port, key = int(re.search(r":(\d+)/", link).group(1)), link.split("#k=")[1]
        for t in ({"name": "Big score", "rule": {"kind": "score", "points": points}},
                  {"name": "Kaiju tamer", "rule": {"kind": "mode", "mode": R.MODE, "won": True}, "game": "Godzilla"},
                  {"name": "Out of reach", "rule": {"kind": "score", "points": 10 ** 12}}):
            say("trophy:", t["name"], api(url, "network.trophies_do", "save", "", t))
        req = urllib.request.Request("http://127.0.0.1:%d/p/names" % port, json.dumps({"names": WHO}).encode(),
                                     {"X-PAD-Key": key, "Content-Type": "application/json"})
        say("names typed on the phone page:", urllib.request.urlopen(req, timeout=10).read()[:120])
        say("send scores here:", api(url, "network.phone_scores"))
        tv = browser.new_page(viewport={"width": 1280, "height": 720})
        tv.goto("http://127.0.0.1:%d/tv" % port)
        phone = browser.new_page(viewport={"width": 390, "height": 844})
        phone.goto(link.replace(re.search(r"//([^:/]+)", link).group(1), "127.0.0.1"))
        api(url, "ui.select_tab", "modes")
        time.sleep(3)
        api(url, "modes.select", slug, "code")
        time.sleep(2)
        say("tryit:", api(url, "modes.tryit"))
        t0, was, ts = time.time(), None, {}
        while time.time() - t0 < 1500:
            ts = (state(url).get("modes", {}) or {}).get("tryit") or {}
            now = (ts.get("state"), (ts.get("reason") or "")[:300])
            if now != was:
                say("%5ds tryit %s" % (time.time() - t0, now))
                was = now
            if ts.get("state") in ("live", "ended", "failed"):
                break
            if ts.get("state") in (None, "idle") and time.time() - t0 > 25 and int(time.time() - t0) % 30 < 5:
                say("tryit again:", api(url, "modes.tryit"))
            time.sleep(4)
        if ts.get("state") != "live":
            return 2
        for _ in range(150):                                    # the card may still be on its way into the cache
            time.sleep(5)
            armed = [ln for ln in rig("modelog").splitlines() if "score feed" in ln]
            if armed:
                break
        say("feed on the machine:", armed[:2])
        say(rig("ps")[:400])
        if not armed:
            return 4
        time.sleep(25)
        swl = rig("swlist")
        start_sw = B.buttons(swl, False)["start"]
        num = lambda pat, no="$^": [int(re.search(r"\d+", ln).group()) for ln in swl.splitlines()   # noqa: E731
                                    if re.search(pat, ln) and not re.search(no, ln)]
        tilt, left, right = num(r"(?i)tilt", r"(?i)slam")[0], num(r"(?i)\bL(eft)? ramp made"), num(r"(?i)\bR(ight)? ramp made")
        hits = [s for s in num(r"(?i)target|sling|standup|pop|bumper|spinner|lane") if s not in left + right][:6]
        say("start", start_sw, "tilt", tilt, "left", left, "right", right, [ln for ln in swl.splitlines() if "amp" in ln][:8])
        wire = R.Wire(os.path.join(R.REPO, "tools", "spike2_emu"), slot, scratch)
        time.sleep(3)
        wire.clock()
        began = None
        for _ in range(4):                                      # credits enough for the second player too
            rig("coin")
        for _ in range(6):
            n = len(wire.lines)
            wire.press(start_sw, 200)
            began = wire.find("LOG", r"new game \(|in_game 0 -> 1", n, 8)
            if began:
                break
            rig("coin")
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
        rig("plunge")
        time.sleep(6)

        def ended():
            return [d for _t, d in posts() if d.get("event") == "mode_result"]

        def play(up):
            """Ann starts the mode, scores in it and lets the clock run out, until she has the points; Bob wins it once."""
            told = len(ended())
            if up == 2 and any(d.get("won") for d in ended()):
                return
            if up == 1 and (last("scores") or [0])[0] >= points and told:
                return
            for _ in range(5):                                  # the start shot, until the mode says it runs
                n = len(wire.lines)
                wire.press(left[0])
                if wire.find("LOG", r"(?i)kaiju.*(start|began|running)|mode start", n, 3):
                    break
            for _ in range(8 if up == 1 else 0):
                wire.press(left[0])
                time.sleep(0.9)
            if up == 2:
                time.sleep(1)
                wire.press(right[0])
            end = time.time() + 40
            while time.time() < end and len(ended()) == told:
                time.sleep(0.3)
            say("player %d's run:" % up, [(d.get("player"), d.get("won"), d.get("points")) for d in ended()[told:]])
            if up == 2 and len(ended()) > told:
                look("won", 8)

        up = 1
        for turn in range(16):
            for i in range(3):
                wire.press(hits[i % len(hits)])
                time.sleep(0.8)
            play(up)
            say("turn %d, player %d: %s has %s" % (turn, up, last("scores"), has()))
            n, ch = len(wire.lines), None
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
        if rc:
            return 6
        look("over", 12)
        rc, result["after the game"] = 1, has()
        say("after the game:", result["after the game"])
        won = [d for d in ended() if d.get("won")]
        final = [d for _t, d in posts() if d.get("event") != "mode_result" and d.get("scores")][-1]
        host = re.search(r"//([^:/]+)", link).group(1)
        time.sleep(35)                                          # past the time in which the same report is simply dropped
        before = len(posts())
        say("sent again:", again(rig, port, host, [["/scores", won[0]], ["/scores", final]]), "heard", len(posts()) - before)
        time.sleep(4)
        result["the same reports again"] = has()
        say("again:", result["the same reports again"])

        # the recording the machine made of this game, as "Copy the games" brings it over
        up_dir = "/mnt/wsl/paddata/spike2/padslots/%s/root/dump/pad_history" % slot
        rec = os.path.join(out, "recording")
        shutil.rmtree(rec, ignore_errors=True)
        os.makedirs(rec)
        subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "bash", "-c",
                        "for i in 1 2 3 4 5 6; do find %s -name '*.rec' -newermt @%d | grep -q . && break; sleep 5; done; find %s -type f "
                        "-newermt @%d -exec cp {} %s/ \\;; ls -la %s" % (up_dir, began_at, up_dir, began_at, P.win_to_wsl(rec), up_dir)],
                       env=dict(os.environ, MSYS_NO_PATHCONV="1"), timeout=90)
        say("recording:", os.listdir(rec))
        proc.terminate()
        proc.wait(20)
        shutil.copytree(rec, os.path.join(cfgdir, "machine_history", "emulator"))
        shutil.copy2(os.path.join(cfgdir, "settings.json"), os.path.join(scratch, "settings2.json"))
        proc, url = start(os.path.join(scratch, "settings2.json"))
        api(url, "ui.pick_manufacturer", "stern")
        api(url, "ui.select_tab", "network")
        pages_on()
        time.sleep(12)
        result["app started again, recording read"] = has()
        say("restart + recording:", result["app started again, recording read"])
        with open(os.path.join(cfgdir, "trophies.json") if os.path.exists(os.path.join(cfgdir, "trophies.json"))
                  else next(os.path.join(d, f) for d, _s, fs in os.walk(cfgdir) for f in fs if f == "trophies.json"), encoding="utf-8") as f:
            result["store"] = json.load(f)
        api(url, "network.open_sub", "trophies")
        page = browser.new_page(viewport={"width": 1360, "height": 900})
        page.goto(url)
        page.wait_for_selector(".goto-net-trophies", timeout=20000)
        page.wait_for_timeout(1500)
        page.screenshot(path=os.path.join(out, "app_after_restart.png"))

        # the recording alone: a store with the same trophies that heard no report
        from pinball_decryptor.core import config, play_stats, trophies
        config.SETTINGS_FILE = os.path.join(cfgdir, "settings.json")
        games = play_stats.finished("emulator", began_at - 60)
        result["recorded games"] = games
        clock = [began_at - 5]
        alone = trophies.Trophies(os.path.join(scratch, "alone.json"), os.path.join(scratch, "alone"), now=lambda: clock[0])
        alone.put("", "Big score", {"kind": "score", "points": points})
        alone.put("", "Kaiju tamer", {"kind": "mode", "mode": R.MODE, "won": True}, game="Godzilla")
        clock[0] = time.time()
        alone.recorded(games), alone.recorded(games)
        result["from the recording alone"] = {t["name"]: [a["name"] for a in t["has"]] for t in alone.view()}
        say("recording alone:", result["from the recording alone"], games)
        want = {"Big score": ["Ann"], "Kaiju tamer": ["Bob"]}
        checks = [result[k] == dict(want, **more) for k, more in (
            ("after the game", {"Out of reach": []}), ("the same reports again", {"Out of reach": []}),
            ("app started again, recording read", {"Out of reach": []}), ("from the recording alone", {}))]
        lost = [d for d in ended() if d.get("player") == 1 and not d.get("won")]
        say("checks:", checks, "Ann's runs that were not won:", len(lost))
        rc = 0 if all(checks) and lost else 1
    finally:
        ps = posts()
        with open(os.path.join(out, "posts.json"), "w", encoding="utf-8") as f:
            json.dump([[round(t - ps[0][0], 2), d] for t, d in ps], f)
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)
        say(len(ps), "posts, scores at the end", last("scores"))
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))
        if wire:
            wire.p.kill()
        try:
            api(url, "ui.select_tab", "emulate")
            time.sleep(4)
            st = state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                api(url, "emulate.toggle")
                time.sleep(20)
        except Exception as e:                       # noqa: BLE001
            say("stop:", e)
        proc.terminate()
        browser.close()
        pw.stop()
        say("rig after:", rig("ps").strip() or "(nothing running)")
        say("DONE rc=%s" % rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
