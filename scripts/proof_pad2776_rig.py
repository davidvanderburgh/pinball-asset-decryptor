"""PAD-2776 rig proof: with PAD closed, an emulator game shows on /tv and on the phone, earns its trophy and sends its
alert; PAD opened and closed in the middle of a ball loses nothing and says nothing twice.

    python scripts/proof_pad2776_rig.py <out-dir> [--game-only-fake]

The real app (scripts/webui_shot.py's server) and the real tray program, on scratch settings and a port of their own; the
alerts go to a stand-in on this computer, never to a service. The game runs hidden and muted on a free rig slot. With
--game-only-fake posts of a made-up game stand in for the rig: a quick try of everything else.
Saved in <out-dir>: result.json, timeline.txt, the pictures, the job's folder."""
import json
import os
import random
import re
import shutil
import site
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PORT, ALERTS = 8797, 8897
TITLE, CARD = "Godzilla LE 1.17", "godzilla_le-1_17_0.Release.8G.sdcard.raw"
RAW = "/mnt/e/PAD-2443-cards/godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw"        # the copy the rigs have at hand
FROM_WSL = "172.24.0.1"


def patched():
    """The port and the alert service of this proof, in the app and in the tray alike."""
    sys.path.insert(0, REPO)
    from pinball_decryptor.core import config, phone_alerts, phone_firewall
    from pinball_decryptor.webui import phone_host
    assert "PAD-2776-proof" in config.SETTINGS_FILE, config.SETTINGS_FILE
    phone_host.PhoneHost.port = PORT
    phone_alerts.SERVICE = "http://127.0.0.1:%d/" % ALERTS
    from pinball_decryptor.core import net
    real = net.urlopen

    def here_only(req, timeout):                            # whatever goes wrong, nothing of a proof leaves this computer
        url = getattr(req, "full_url", req)
        if not url.startswith("http://127.0.0.1:"):
            with open(os.path.join(os.path.dirname(config.SETTINGS_FILE), "refused.txt"), "a") as f:
                f.write(url.split("?")[0] + "\n")
            raise OSError("the proof sends nothing outside")
        return real(req, timeout)
    net.urlopen = here_only
    phone_firewall.check = lambda *a: ("", False)


def tray(args):
    patched()
    from pinball_decryptor.tray import icon
    return icon.main([a for a in args if a != "--pages-tray"])


def app():
    patched()
    from pinball_decryptor.tray import launch
    from pinball_decryptor.webui import host
    launch.program = lambda *a, **k: [sys.executable, os.path.abspath(__file__), "tray"]
    made, build = [], host.build

    def built(*a, **k):
        got = build(*a, **k)
        made.append(got[0])
        return got
    host.build = built

    def closer():                                           # what the window's X does
        asked = os.environ["PAD2776_CLOSE"]
        while not os.path.exists(asked):
            time.sleep(0.05)
        os.remove(asked)
        host._close_app(made[0])
        os._exit(0)
    threading.Thread(target=closer, daemon=True).start()
    return host.main(["--serve"])


class Proof:
    def __init__(self, out):
        self.out, self.t0 = out, time.time()
        self.alerts, self.lines = [], []
        self.scratch = tempfile.mkdtemp(prefix="PAD-2776-proof-")
        self.close_file = os.path.join(self.scratch, "close")
        self.proc = self.url = None
        self.cfg = os.path.join(self.scratch, "cfg", "pinball_decryptor")

    def say(self, *what):
        line = "%7.1f  %s" % (time.time() - self.t0, " ".join(map(str, what)))
        self.lines.append(line)
        print(line, flush=True)

    def receiver(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        proof = self

        class Take(BaseHTTPRequestHandler):
            def do_POST(self):                              # noqa: N802
                got = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                proof.alerts.append(dict(got, t=round(time.time() - proof.t0, 1), app_open=proof.open()))
                proof.say("ALERT", got.get("title"), "|", got.get("message"), "| PAD open:", proof.open())
                self.send_response(200)
                self.end_headers()

            def log_message(self, *a):
                pass
        threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", ALERTS), Take).serve_forever, daemon=True).start()

    def open(self):
        return self.proc is not None and self.proc.poll() is None

    def start_app(self):
        import webui_shot
        webui_shot.REPO = REPO
        source = os.path.join(self.cfg, "settings.json")
        first = not os.path.exists(source)
        if first:
            os.makedirs(self.cfg)
            proj = os.path.join(self.scratch, "Godzilla")
            os.makedirs(proj)
            self.card = os.path.join(self.scratch, CARD)
            open(self.card, "wb").close()
            with open(os.path.join(proj, ".extract_source.json"), "w", encoding="utf-8") as f:
                json.dump({"input_path": self.card, "input_name": CARD}, f)
            source = os.path.join(self.scratch, "in.json")
            with open(source, "w", encoding="utf-8") as f:
                json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "last_manufacturer": "stern"}, f)
        else:
            shutil.copy(source, os.path.join(self.scratch, "again.json"))
            source = os.path.join(self.scratch, "again.json")
        self.say("opening PAD")
        self.proc, self.url = webui_shot.start_server(
            source, self.scratch, app_cmd=[sys.executable, os.path.abspath(__file__), "app"],
            extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(self.scratch, "titles"),
                       "PAD2776_CLOSE": self.close_file,
                       "PAD_NO_NOTICES": ""})              # they go to the stand-in, see here_only
        api = lambda m, *a: webui_shot.api(self.url, m, *a)     # noqa: E731
        self.api, self.state = api, lambda: webui_shot.state(self.url)["network"]
        if first:
            api("ui.pick_manufacturer", "stern")
            api("ui.set_era", "spike2")
            api("ui.set", "extract", "input", self.card)
            api("ui.set", "extract", "output", proj)
            api("ui.set", "write", "assets", proj)
        self.say("PAD is open")

    def close_app(self):
        t = time.time()
        open(self.close_file, "w").close()
        self.proc.wait(60)
        self.say("PAD is closed (its process ended after %.1f s)" % (time.time() - t))

    def live(self):
        with urllib.request.urlopen("http://127.0.0.1:%d/live/state?after=0" % PORT, timeout=40) as r:
            return json.loads(r.read())

    def machine(self):
        got = self.live()["machines"]
        got = [m for m in got if m["id"] != "127.0.0.1"] if self.real else got      # not the owner's own game, see run()
        return dict(got[0], scores=[int(s) for s in got[0]["scores"] or ()]) if got else {}

    def until(self, what, test, seconds):
        end = time.time() + seconds
        while time.time() < end:
            try:
                got = test()
            except OSError as e:
                got = None
                self.say("PAGE DID NOT ANSWER", repr(e))
            if got:
                return got
            time.sleep(0.25)
        raise SystemExit("never: " + what)

    def key(self):
        with open(os.path.join(self.cfg, "phone_page.json"), encoding="utf-8") as f:
            return json.load(f)["key"]

    def page(self, path, body=None):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (PORT, path), json.dumps(body).encode() if body else None,
                                     {"X-PAD-Key": self.key(), "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read())

    def shots(self, tag):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            for name, path, size in (("tv", "/tv", (1920, 1080)), ("phone", "/p#k=" + self.key(), (412, 880))):
                page = b.new_page(viewport=dict(width=size[0], height=size[1]))
                page.goto("http://127.0.0.1:%d%s" % (PORT, path))
                page.wait_for_timeout(1800)
                page.screenshot(path=os.path.join(self.out, "%s_%s.png" % (name, tag)))
            b.close()
        self.say("pictures:", tag, "| PAD open:", self.open())

    def awards(self):
        with open(os.path.join(self.cfg, "trophies.json"), encoding="utf-8") as f:
            return json.load(f).get("awards") or []

    def trays(self):
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | ? { $_.CommandLine -match "
                              "'proof_pad2776_rig.py.* tray' } | % { $_.ProcessId }"], capture_output=True, text=True).stdout
        return out.split()

    # ---- the game
    def rig(self):
        stage = os.path.join(self.out, "stage")
        shutil.rmtree(stage, ignore_errors=True)
        subprocess.run([sys.executable, os.path.join(HERE, "proof_pad2555_stage.py"),
                        os.path.join(REPO, "tools/spike2_emu/modes/sdk/ports/godzilla_le-1.17.port"), "1", stage], check=True,
                       env=dict(os.environ, PYTHONPATH=site.getusersitepackages()))
        os.remove(os.path.join(stage, "mode1.cfg"))

        def write(name, text):
            with open(os.path.join(stage, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        write("scorefeed.cfg", "feed http://%s:%d/scores\ntitle %s\nlive\n" % (FROM_WSL, PORT, TITLE))
        write("mode.cfg", "name KAIJU RUSH\ntrigger 0x08000000 9\nseconds 60\nshots 0x70300000\naward %d0\nstarts 1 ball\n"
              % random.randint(400_000_000_000, 900_000_000_000))
        wsl = lambda p: "/mnt/" + p[0].lower() + p[2:].replace("\\", "/")       # noqa: E731
        write("list.txt", "godzilla_le-1.17|%s|PR_STAGE=%s PR_OUT=%s\n" % (RAW, wsl(stage), wsl(os.path.join(self.out, "job"))))
        self.stage = stage
        cmd = "cd %s/tools/spike2_emu && bash rigbatch.sh -n 1 --who PAD-2776 --speed 1 --job-cap 1500 --no-stage --out %s %s -- bash %s" % (
            wsl(REPO), wsl(os.path.join(self.out, "batch")), wsl(os.path.join(stage, "list.txt")),
            wsl(os.path.join(HERE, "proof_pad2776_spike2.sh")))
        self.log = open(os.path.join(self.out, "rigbatch.log"), "w", encoding="utf-8")
        self.game = subprocess.Popen(["wsl", "-d", "PAD-Runtime", "-u", "root", "-e", "bash", "-c", cmd], stdout=self.log,
                                     stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=dict(os.environ, MSYS_NO_PATHCONV="1"))

    def post(self, **doc):
        urllib.request.urlopen(urllib.request.Request(
            "http://127.0.0.1:%d/scores" % PORT, json.dumps(dict({"source": "PAD score feed", "game": TITLE, "game_number": 5},
                                                                 **doc)).encode(), {"Content-Type": "application/json"}), timeout=15)

    def fake(self):
        self.stage = self.out

        post = self.post

        def play():
            s = [0, 0]
            post(event="game_start", players=2, player=1, ball=1, scores=s)
            for ball in (1, 2, 3):
                for who in (1, 2):
                    post(event="ball_start", players=2, player=who, ball=ball, scores=s)
                    for _ in range(8):
                        s[who - 1] += 7_000_010
                        post(event="score", players=2, player=who, ball=ball, scores=s)
                        time.sleep(0.25)
            post(event="game_end", players=2, scores=s)
            post(game_type="standard", players=2, scores=s)
            post(event="high_score", player=1, initials="AAA", score=s[0])
        self.game = threading.Thread(target=play, daemon=True)
        self.game.start()

    def run(self, fake):
        self.real = not fake
        self.receiver()
        self.start_app()
        self.api("network.phone_set", True)
        self.api("network.live_do", "turn", True)
        self.api("network.alerts_do", "turn", True)
        assert self.api("network.trophies_do", "save", "", {"name": "Big night", "rule": {"kind": "score", "points": 1_000_000}}) == ""
        self.until("the pages", lambda: self.live() is not None, 30)
        self.page("/p/names", {"names": ["Alex", "Billie"]})
        self.api("network.alerts_do", "names", "DAV")          # the owner is somebody else: nobody is told of their own scores
        self.post(game_number=4, game_type="standard", players=1, scores=[1000], names=["DAV"])     # the score to beat
        time.sleep(7)                                       # a game is judged 4 s after its last post
        assert not self.alerts, "the owner's own game was told"
        self.api("network.pages_keep", True)
        self.until("the tray", self.trays, 30)
        time.sleep(3)
        self.say("tray program:", self.trays(), "| the tab says", self.state().get("tray"))
        self.close_app()
        tray = self.trays()
        self.say("tray program:", tray, "| /tv answers:", self.until("the tray's pages", lambda: self.live() is not None, 10))
        (self.fake if fake else self.rig)()

        def ball(n, who=1):
            def test():
                if not fake and self.game.poll() is not None:
                    raise SystemExit("the rig ended early, see rigbatch.log")
                m = self.machine()
                return m if (m.get("ball") or 0) >= n and m.get("player") == who and sum(m.get("scores") or ()) else None
            return test
        m = self.until("ball 1", ball(1), 1400)
        self.say("PAD closed, game on the page:", m)
        if not fake:
            time.sleep(8)
        self.shots("ball1-closed")
        m = self.until("ball 2", ball(2), 400)
        self.say("PAD closed, ball 2:", m)
        before = self.machine()
        self.start_app()
        self.until("PAD has the pages", lambda: (self.state().get("live") or {}).get("tv"), 30)
        after = self.machine()
        self.say("before opening:", before)
        self.say("PAD has the pages:", after)
        assert after["names"] == before["names"] and len(after["scores"]) == 2 and after["ball"] >= before["ball"]
        assert all(a >= b for a, b in zip(after["scores"], before["scores"]))
        self.shots("ball2-open")
        self.close_app()
        again = self.machine()
        self.say("PAD closed again:", again)
        assert again["names"] == before["names"] and all(a >= b for a, b in zip(again["scores"], after["scores"]))
        assert self.trays() == tray, "another tray program"
        self.until("the trophy", self.awards, 900)
        self.say("trophy:", self.awards(), "| PAD open:", self.open())
        self.until("the alert", lambda: self.alerts, 90)
        self.shots("over-closed")
        time.sleep(30)                                      # a second notice of the same game would have come
        with open(os.path.join(self.stage, "seen"), "w", encoding="utf-8", newline="\n") as f:
            f.write("%d notice, %d trophy, PAD closed" % (len(self.alerts), len(self.awards())))
        if not fake:
            self.game.wait(300)
        self.start_app()
        time.sleep(4)
        self.say("PAD opened after the game:", self.state()["trophies"] and "trophies there", "| last:", self.live().get("machines"))
        self.close_app()
        subprocess.run([sys.executable, os.path.abspath(__file__), "tray", "--pages-tray", "quit"], env=dict(
            os.environ, APPDATA=os.path.join(self.scratch, "cfg")), timeout=40)
        time.sleep(3)
        try:
            self.live()
            off = False
        except OSError:
            off = True
        self.say("after Quit: pages off:", off, "| tray program:", self.trays())
        said = [a for a in self.alerts]
        awards = self.awards()
        ok = bool(len(said) == 1 and awards and len({a["who"] for a in awards}) == len(awards) and off and not self.trays() and not said[0]["app_open"]
              and not any("DID NOT ANSWER" in x for x in self.lines))
        with open(os.path.join(self.out, "result.json"), "w", encoding="utf-8") as f:
            json.dump({"ok": ok, "alerts": said, "awards": awards}, f, indent=1)
        self.say("RESULT", "PASS" if ok else "FAIL", "| alerts", len(said), "| trophies", len(awards))
        return 0 if ok else 1


def main():
    out = os.path.abspath(sys.argv[1])
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, HERE)
    proof = Proof(out)
    try:
        return proof.run("--game-only-fake" in sys.argv)
    finally:
        try:
            shutil.copy(os.path.join(proof.cfg, "tray.log"), out)
        except OSError:
            pass
        with open(os.path.join(out, "timeline.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(proof.lines) + "\n")
        if proof.open():
            proof.proc.kill()
        for pid in proof.trays():
            subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True)
        game = getattr(proof, "game", None)
        if isinstance(game, subprocess.Popen) and game.poll() is None:
            print("the rig's batch still runs: stop it with riglock/killgame", flush=True)
        time.sleep(1)
        shutil.rmtree(proof.scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    if sys.argv[1] == "tray":
        sys.exit(tray(sys.argv[2:]))
    sys.exit(app() if sys.argv[1] == "app" else main())
