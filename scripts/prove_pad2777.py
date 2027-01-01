"""PAD-2777: a tap on the real phone page switches a real game's own settings, on the emulator.

    python scripts/prove_pad2777.py s2 <out dir>     Godzilla LE 1.17 (Spike 2)
    python scripts/prove_pad2777.py s3 <out dir>     AC/DC remastered 0.87 (Spike 3)

scripts/rig_machine.py stands in for the machine: what the app runs there, and every file it puts there, goes to the
rig's own settings of that game.  The rig's game is ended before a switch and started after it, as a machine's own start
loop does.  The app is the real one on scratch settings; nothing goes outside this computer."""
import hashlib
import json
import os
import re
import site
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path[:0] = [HERE, REPO]
import rig_machine  # noqa: E402

ADDRESS = "192.0.2.71"


class Rig2:
    distro, user, game, title = "Ubuntu", "david", "godzilla_le", "Godzilla LE 1.17"
    script = "prove_pad2777_s2.sh"

    def __init__(self, out):
        self.out = out

    def sh(self, *args, wait=True):
        cmd = ["wsl", "-d", self.distro, "-u", self.user, "-e", "bash", rig_machine.wsl_path(os.path.join(HERE, self.script)),
               args[0], rig_machine.wsl_path(self.out), *args[1:]]
        with open(os.path.join(self.out, "rig.log"), "ab") as log:
            p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        return p.wait() if wait else p

    def take(self):
        if self.sh("take"):
            raise SystemExit("no rig: see rig.log")

    def _root(self):
        with open(os.path.join(self.out, "root")) as f:
            return f.read().strip()

    def spec(self):
        root = self._root()
        return dict(distro=self.distro, root=root, nv=root + "/data/nv/" + self.game, game=self.game, host=ADDRESS, repo=REPO)


class Rig3(Rig2):
    distro, user, game, title = "PAD-Runtime", "root", "ac_dc_remastered", "AC/DC 0.87"
    script = "prove_pad2777_s3.sh"

    def spec(self):
        card, nv = self._root().split()         # commands run with the card's own tools; the settings are the slot's
        return dict(distro=self.distro, root=card, nv=nv, game=self.game, host=ADDRESS, repo=REPO)


def main(which, out, pw):
    import webui_shot
    webui_shot.REPO = REPO
    os.makedirs(out, exist_ok=True)
    for f in os.listdir(out):
        if re.search(r"\.(inplay|go|png|pcm|fmt|volume|job)$", f):
            os.remove(os.path.join(out, f))
    scratch = tempfile.mkdtemp(prefix="pad2777_")
    cfg = os.path.join(scratch, "cfg")
    os.makedirs(os.path.join(cfg, "pinball_decryptor"))
    os.environ.update(APPDATA=cfg, XDG_CONFIG_HOME=cfg)
    from pinball_decryptor.core import house_rules, pad_ssh_key
    from pinball_decryptor.plugins.stern import house_rules as stern, saved_settings, score_store, settings_store
    rig, proc = {"s2": Rig2, "s3": Rig3}[which](out), None
    run = None
    rig.take()

    def say(*a):
        print(time.strftime("%H:%M:%S"), *a, flush=True)
    try:
        spec = rig.spec()

        def look():
            """The settings by their menu words, and hashes of everything else in the live settings file."""
            m = rig_machine.make(spec)
            try:
                s = saved_settings.Saved(m, rig.game, "none")
            finally:
                m.close()
            live = s.data["LKRAM"]
            one = settings_store.Settings(live, s.data["NVM"])
            rest = hashlib.sha1(b"".join(live[a:b] for i, a, b in score_store.blocks(live)
                                         if i not in settings_store.SETTINGS_IDS))
            return {"gen": s.gens["LKRAM"][0], "values": {k: one.get(c) for k, c in stern.CAPTIONS.items()},
                    "scores": hashlib.sha1(one.scores()).hexdigest()[:12], "rest": rest.hexdigest()[:12]}

        def trace(line):
            """The line PAD's mode runtime writes when a game starts and ends."""
            m = rig_machine.make(spec)
            m.sh("echo '[trace] 91234 ms game 1 %s' >> /dump/pad_input_trace" % line)
            m.close()

        m = rig_machine.make(spec)
        m.sh("rm -f /dump/pad_input_trace")
        m.close()
        pad_ssh_key.remember_machine(ADDRESS, host_key=("rig", "AAAA"), game=rig.game)
        pad_ssh_key.name_machine(ADDRESS, "Basement machine")
        first = look()
        say("as found", json.dumps(first))
        settings = os.path.join(scratch, "in.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False}, f)
        proc, url = webui_shot.start_server(
            settings, scratch, app_cmd=[sys.executable, os.path.join(HERE, "rig_machine.py")],
            extra_env={"PAD_RIG_MACHINE": json.dumps(spec), "PYTHONPATH": site.getusersitepackages(),
                       "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1", "APPDATA": cfg})
        sets = house_rules.starters({"volume": first["values"]["volume"]})
        sets[0]["values"]["volume"], sets[2]["values"]["volume"] = 30, 10
        say("sets", json.dumps(sets))
        say("saved", webui_shot.api(url, "shellx.rules_save", sets, False))
        webui_shot.api(url, "network.phone_set", True)
        phone = pw.chromium.launch(channel="msedge").new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        asked = []
        phone.on("dialog", lambda d: (asked.append(d.message), d.accept()))
        link = None
        while not link:
            link = (webui_shot.state(url)["network"]["phone"] or {}).get("link")
            time.sleep(0.3)
        phone.goto("http://127.0.0.1:%s/p#k=%s" % (re.search(r":(\d+)/", link).group(1), link.split("#k=")[1]))

        def tap(name, says):
            phone.wait_for_selector("#rules:not([hidden]) .sets button:enabled", timeout=90000)
            phone.get_by_role("button", name="Basement machine: " + name).click()
            t0 = time.time()
            phone.locator("#rules-note", has_text=says).wait_for(timeout=150000)
            say("phone: %s -> %s (%.0f s)%s" % (name, phone.locator("#rules-note").inner_text(), time.time() - t0,
                                                " after asking: " + asked.pop() if asked else ""))

        def check(ident, now, before):
            values = next(s["values"] for s in sets if s["id"] == ident)
            bad = {k: (v, now["values"][k]) for k, v in values.items() if now["values"][k] not in (None, v)}
            assert not bad, bad
            assert now["scores"] == before["scores"], "the scores moved"

        last = first
        for name, ident, other, balls in (("Family", "family", "Tournament", 6), ("Tournament", "tournament", "Family", 4)):
            tap(name, "plays by %s now" % name)
            now = look()
            say("on the card", json.dumps(now))
            check(ident, now, last)
            assert now["rest"] == last["rest"], "something other than the settings changed"
            phone.screenshot(path=os.path.join(out, "phone-%s.png" % ident), full_page=True)
            run = rig.sh("play", ident, str(balls), wait=False)
            while not os.path.exists(os.path.join(out, ident + ".inplay")):
                if run.poll() is not None:
                    raise SystemExit("the run ended early: see rig.log")
                time.sleep(1)
            trace("start at %d - %s" % (time.time(), rig.title))
            before = look()
            say("the game, in play", json.dumps(before))
            check(ident, before, now)
            loud = os.path.join(out, ident + ".volume")
            if os.path.exists(loud):
                say("the sound chip:", open(loud, encoding="utf-8", errors="replace").read().strip())
            tap(other, "A game is being played on Basement machine")
            assert look()["values"] == before["values"], "changed in a game"
            trace("over")
            open(os.path.join(out, ident + ".go"), "w").close()
            say("run over, exit", run.wait())
            last = look()
            say("after the games", json.dumps(last))
            check(ident, last, dict(last))
        say("PASS: both sets reached the game's own settings; refused in a game; scores and the rest unchanged by a switch")
    except Exception:
        if proc:
            say("the app:", json.dumps({k: webui_shot.state(url).get("shellx", {}).get(k) for k in ("rules", "machines")})[:3000])
            phone.screenshot(path=os.path.join(out, "phone-failed.png"), full_page=True)
        raise
    finally:
        if proc:
            proc.kill()
        say("rig given back, exit", rig.sh("give"))
        if run and run.poll() is None:
            run.kill()


if __name__ == "__main__":
    if os.environ.get("PAD_PWLIB"):
        sys.path.append(os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        main(sys.argv[1], os.path.abspath(sys.argv[2]), p)
