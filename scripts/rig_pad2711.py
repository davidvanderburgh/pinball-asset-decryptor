"""PAD-2711: one block of the user's own ("Pay", one number input) used in two modes, in the emulator.

    python scripts/rig_pad2711.py serve <out dir> [--slot N]
    python scripts/rig_pad2711.py do <out dir> <step> [args] [-- <step> [args]] ...

The steps are rig_pad2704.py's (try, attract, game, start SLUG, hit NAME, log REGEX, said TEXT, tail N ...) and:
    pay SLUG TEXT          Pay itself changed in that mode, saved as the editor saves it: it writes TEXT in mode.log now
    slow N                 N status checks in a row get no answer; what Try it says then
    calls                  each mode's Pay as its file has it
    lit SLUG NAME PNG      the page on that mode, the shot made: the blocks that lit up, and a picture as they do
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rig_pad2704 as R  # noqa: E402

R.P.RIG_HELPER = R.P.RIG_HELPER.replace(R.WHO, "PAD-2711")
R.WHO = "PAD-2711"
_make = R.rig_scratch.make
R.rig_scratch.make = lambda name: _make("pad2711rig-")
# While <out>/slow is there, the app's status checks get no answer in time, as on a PC busy with other rigs.
R.P.LAUNCHER = R.P.LAUNCHER.replace("if __name__", """import os
import subprocess
_run = subprocess.run


def _slow(*a, **k):
    if k.get("timeout") == 20 and "status.sh" in str(a[0]) and os.path.exists(os.environ["PAD_PROOF_SLOW"]):
        with open(os.environ["PAD_PROOF_SLOW"], "a") as f:
            f.write("x")
        raise subprocess.TimeoutExpired(a[0], 20)
    return _run(*a, **k)


subprocess.run = _slow
if __name__""", 1)
os.environ["PAD_PROOF_SLOW"] = os.path.join(os.path.abspath(sys.argv[2]), "slow") if len(sys.argv) > 2 else ""


def pay(text="Pay paid"):
    return {"id": "pay_3f2a", "name": "Pay", "help": "Scores, and counts how often it paid.",
            "inputs": [{"n": 1, "name": "points", "kind": "num", "value": {"k": "num", "v": 1000}}],
            "do": [{"op": "score", "points": {"k": "input", "n": 1}},
                   {"op": "change", "var": "paid", "by": {"k": "num", "v": 1}},
                   {"op": "log", "text": text, "value": {"k": "input", "n": 1}}],
            "vars": [{"name": "paid", "reset": "mode"}], "timers": [], "shows": [], "menus": []}


def program(name, points):
    """The starter; its left ramp runs Pay with *points*, and its other shots score nothing."""
    from pinball_decryptor.plugins.stern import block_modes as BM
    p = BM.starter(name, [R.RIGHT, R.LEFT])
    p["scripts"][3]["do"][0] = {"op": "my", "block": "pay_3f2a", "in1": {"k": "num", "v": points}}
    del p["scripts"][2]
    p["my_blocks"] = [pay()]
    return BM.normalize(p)


R.program = program

SPY = """(() => { window.__glow = []; const was = Element.prototype.animate;
  Element.prototype.animate = function (k, o) { const p = this.getAttribute && this.getAttribute('data-bk-path');
    if (p && o && o.duration === 600) window.__glow.push([p, this.innerText.replace(/\\s+/g, ' ').slice(0, 60)]);
    return was.call(this, k, o); }; })()"""


class Steps(R.Steps):
    def try_(self):
        """Try it, pressed again while the app still sees the run that was stopped; an answer in five minutes or none."""
        end, was = R.time.time() + 300, None
        while R.time.time() < end:
            t = self.tab("modes")
            state, line = (t.get("tryit") or {}).get("state"), str(t.get("tryit_line"))
            if (state, line) != was:
                was = (state, line)
                R.say("   %6.1f %s %s" % (R.time.time() - self.t0, state, line[:90]))
            if state == "live":
                return "live"
            if state not in ("preflight", "building", "installing", "starting"):
                R.webui_shot.api(self.url, "modes.tryit")
            R.time.sleep(3)
        raise SystemExit("NOT live")

    def pay(self, slug, *text):
        p = self._load(slug)
        p["my_blocks"] = [pay(" ".join(text))]
        return R.webui_shot.api(self.url, "modes.blocks_save", slug, p)

    def slow(self, n):
        """That many status checks in a row get no answer; then what Try it says of the run."""
        path, end = os.path.join(self.out, "slow"), R.time.time() + 120
        open(path, "w").close()
        while os.path.getsize(path) < int(n) and R.time.time() < end:
            R.time.sleep(0.1)
        missed = os.path.getsize(path)
        os.remove(path)
        R.time.sleep(1)
        t = self.tab("modes")
        return "%d checks unanswered: Try it %s, watch %s" % (missed, t["tryit"]["state"], "on" if t.get("watch") else "gone")

    def calls(self):
        out = []
        for slug in self.live["slugs"]:
            p = self._load(slug)
            out.append((slug, [b for s in p["scripts"] for b in s["do"] if b.get("op") == "my"], p["my_blocks"][0]["do"][2]["text"]))
        return json.dumps(out)

    def lit(self, slug, name, png):
        from playwright.sync_api import sync_playwright
        self.open(slug)
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="msedge")
            page = b.new_page(viewport={"width": 1440, "height": 1300})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.add_init_script(SPY)
            page.goto(self.url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_selector(".bk-watch", timeout=30000)
            if page.locator("button:has-text('Got it')").count():
                page.locator("button:has-text('Got it')").first.click()
            page.evaluate("document.querySelector('[data-bk-path=\"scripts/2/do/0\"]').scrollIntoView({block: 'center'})")
            page.wait_for_timeout(1500)
            n = page.evaluate("window.__glow.length")
            said = self.hit(*name.split("_"))
            page.wait_for_function("window.__glow.slice(%d).some((g) => g[0] === 'scripts/2/do/0')" % n, timeout=15000)
            page.screenshot(path=os.path.join(self.out, png + ".png"))
            page.wait_for_timeout(1000)
            got = page.evaluate("window.__glow.slice(%d)" % n)
            b.close()
        return json.dumps({"hit": said, "lit": got, "errors": errors})


R.Steps = Steps

if __name__ == "__main__":
    folder = os.path.abspath(sys.argv[2])
    os.makedirs(folder, exist_ok=True)
    if sys.argv[1] == "serve":
        sys.exit(R.serve(folder))
    R.do(folder, sys.argv[3:])
