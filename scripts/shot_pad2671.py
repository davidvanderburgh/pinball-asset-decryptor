"""PAD-2671 proof: what an agent changes is shown on the tab it is on.

    python scripts/shot_pad2671.py <repo> <out_dir> before
    python scripts/shot_pad2671.py <repo> <out_dir> after

Serves <repo> on a scratch project (sounds copied from PAD2632_SOURCE, a new blocks mode, the settings read from
PAD2671_CARD, which is only read). A stand-in agent (tests/agent_standin.py) makes the three changes through PAD's own
agent server. Needs Playwright, the installed Edge, and ffmpeg for the GIFs.
"""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import shot_pad2632 as S  # noqa: E402
import webui_shot  # noqa: E402

CARD = os.environ.get("PAD2671_CARD") or (r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike2"
                                          r"\godzilla_pro-1_17_0_spike2.Release.8G.sdcard.raw")
WORK = r"C:\tmp\PAD-2671"
ASK = "Give the double tank shot my new roar, change the balls per game, and pay a million at the end of Ramp Frenzy."
MANY = "Use my new sound for all the short roars."
PAGES = "localStorage.setItem('pad.modes.page', '\"mode\"'); localStorage.setItem('pad.modes.blockspage', '\"blocks\"');"
MILLION = """[...document.querySelectorAll("input")].map((i) => i.value).concat(document.body.innerText).join(" ")
  .replace(/[,.]/g, "").includes("1000000")"""
BLOCK = {"op": "score", "points": {"k": "num", "v": 1000000}}


def project(scratch):
    from pinball_decryptor.plugins.stern import block_modes as BM
    dst = S.make_project(scratch, count=60)
    with open(os.path.join(dst, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD)}, f)
    sums = os.path.join(dst, ".checksums.md5")          # the borrowed sounds are this project's originals
    names = ["audio/" + n for n in sorted(os.listdir(os.path.join(dst, "audio")))]
    with open(sums, "w", encoding="utf-8", newline="\n") as f:
        for name in names:
            with open(os.path.join(dst, *name.split("/")), "rb") as w:
                f.write("%s\t%s\n" % (name, hashlib.md5(w.read()).hexdigest()))
    slug, _ = BM.new_blocks_mode(dst, "RAMP FRENZY", example="ramps")
    return dst, slug


def start(repo, scratch, dst, slug):
    plan = os.path.join(scratch, "steps.json")
    agent = os.path.join(scratch, "agent_standin.py")
    shutil.copy2(os.path.join(os.path.dirname(HERE), "tests", "agent_standin.py"), agent)
    proc, url = S.serve(repo, scratch, dst, agent_access=True, agent_panel=True, agent_panel_open=True,
                        agent_panel_agent="other", manufacturers={"stern": {"extract_input": CARD, "extract_output": dst, "write_assets": dst}},
                        agent_panel_command='"%s" "%s" "%s"' % (sys.executable, agent, plan))
    return proc, url, plan


def ready(url, slug):
    """Open the tabs once, so the sounds, the settings and the mode are read. Returns (sounds, a setting's row)."""
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    state = lambda ns, *k: api("agent.state", ns, list(k) or None)  # noqa: E731
    api("ui.select_tab", "defaults")
    end = time.time() + 60
    while time.time() < end and not state("defaults", "form").get("form"):
        time.sleep(1)
    form = state("defaults", "form").get("form") or []
    api("ui.select_tab", "modes")
    time.sleep(3)
    api("modes.select", slug, "code")
    time.sleep(3)
    api("ui.select_tab", "audio")
    time.sleep(3)
    return state("audio", "rows")["rows"], form


def main():
    repo, out, which = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(WORK, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="shot-", dir=WORK)
    dst, slug = project(scratch)
    proc, url, plan = start(repo, scratch, dst, slug)
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser, page = S.open_page(p, url, (1600, 900))
            page.add_init_script(PAGES)
            page.evaluate(PAGES)
            try:
                globals()[which](page, url, out, scratch, dst, slug, plan)
            except Exception:
                page.screenshot(path=os.path.join(WORK, "failed.png"))
                raise
            print("page errors:", page.errors)
            browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


def write_steps(plan, scratch, rows, slug, setting="AD_BALLS_PER_GAME", value=5):
    """The three changes for ASK and the run of many for MANY."""
    sounds = [r["k"] for r in rows if "k" in r]
    tank = next((k for k in sounds if "TANK FIRE DOUBLE" in k.upper()), sounds[len(sounds) // 2])
    mine = os.path.join(scratch, "my new roar.wav")
    shutil.copy2(os.path.join(scratch, "Godzilla", *sounds[0].split("/")), mine)
    use = {"tool": "pad_use_files", "args": {"paths": [mine]}, "quiet": True}
    choose = lambda k: [use, {"tool": "pad_call", "args": {"method": "audio.choose", "args": [k]}}]    # noqa: E731
    many = [x for k in sounds[5:29] for x in choose(k)]
    steps = {ASK: [{"say": "I'll put your sound in first."}, *choose(tank), {"wait": 3},
                   {"tool": "pad_call", "args": {"method": "defaults.set_value", "args": [setting, value]}}, {"wait": 3},
                   {"add_block": slug, "block": BLOCK,
                    "file": os.path.join(scratch, "Godzilla", "modes", slug, "blocks.json")}, {"wait": 2.5},
                   {"say": "Done. The tank shot has your roar, the balls per game are changed, and Ramp Frenzy pays a million at its end."}],
             MANY: many + [{"wait": 1}, {"say": "Done: 24 sounds use your roar now."}]}
    with open(plan, "w", encoding="utf-8") as f:
        json.dump(steps, f)
    return tank


def calls(plan):
    with open(plan + ".log", encoding="utf-8") as f:
        return [json.loads(ln) for ln in f]


def before(page, url, out, scratch, dst, slug, plan):
    """The chat after the three changes, and whether an open block editor takes a program saved from outside."""
    rows, form = ready(url, slug)
    print("settings:", [(f["name"], f.get("label")) for f in form if f.get("name")][:12])
    write_steps(plan, scratch, rows, slug)
    webui_shot.api(url, "ui.select_tab", "modes")
    page.wait_for_selector("[data-bk-path]", timeout=15000)
    seen = page.evaluate(MILLION)
    S.say(page, ASK)
    S.settle(page, until=lambda s: s["status"] != "idle", limit=15)
    S.settle(page)
    time.sleep(1)
    for c in calls(plan):
        print(c["tool"], str(c["args"])[:90], "ERROR" if c["error"] else "ok", c["text"][:160].replace("\n", " "))
    print([i.get("text") for i in S.panel(page)["items"] if i["k"] == "text"][-1])
    saved = open(os.path.join(dst, "modes", slug, "blocks.json"), encoding="utf-8").read()
    print("trap 1: million on the page before %s, after %s; in the saved mode %s" % (
        seen, page.evaluate(MILLION), "1000000" in saved))
    page.screenshot(path=os.path.join(out, "before_agent-changes.png"))


#: notes down, by the clock, the tab that is open and what is marked, each time either changes
WATCHER = """() => { window.__seen = []; let was = ""; setInterval(() => {
  const tab = (document.querySelector('.rail .item.on, .rail .item.has-child') || {dataset: {}}).dataset.ns;
  const on = [...document.querySelectorAll('[data-undone]')].map((e) => (e.dataset.ak || e.dataset.setting || e.dataset.bkPath || e.className) + '');
  const flip = [...document.querySelectorAll('.am-flip > span')].map((e) => e.textContent).join(' > ');
  const n = [...document.querySelectorAll('.rail .am-n')].map((e) => e.textContent).join() + (document.querySelector('.am-new') ? '*' : '');
  const x = JSON.stringify([tab, on, flip, n]);
  if (x !== was) { was = x; window.__seen.push([Date.now() / 1000, tab, on, flip, n]); } }, 16); }"""


def through(page, limit=60):
    """Waits until the agent has answered, with the page's frames let through meanwhile."""
    page.evaluate("""(ms) => new Promise((done) => { const end = Date.now() + ms; let on = false;
      import('/static/js/core/store.js').then((m) => { const t = setInterval(() => {
        const s = m.state.agentpanel.status;
        if (s !== 'idle') on = true;
        if ((on && s === 'idle') || Date.now() > end) { clearInterval(t); done(); } }, 30); }); })""", limit * 1000)


class Cast:
    """The page as Chrome draws it, every frame, played back at the speed it was drawn."""

    def __init__(self, page, folder):
        os.makedirs(folder)
        self.folder, self.at, self.page = folder, [], page
        self.cdp = page.context.new_cdp_session(page)
        self.cdp.on("Page.screencastFrame", self._frame)

    def _frame(self, e):
        with open(os.path.join(self.folder, "%05d.jpg" % len(self.at)), "wb") as f:
            f.write(base64.b64decode(e["data"]))
        self.at.append(e["metadata"]["timestamp"])
        self.cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})

    def start(self):
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 88, "everyNthFrame": 1})

    def stop(self):
        self.cdp.send("Page.stopScreencast")

    def gif(self, path, tail=1.5, fps=20, width=1100, colors=128):
        lst = os.path.join(self.folder, "list.txt")
        with open(lst, "w") as f:
            for n, t in enumerate(self.at):
                end = self.at[n + 1] if n + 1 < len(self.at) else t + tail
                f.write("file %05d.jpg\nduration %.4f\n" % (n, max(end - t, .001)))
            f.write("file %05d.jpg\n" % (len(self.at) - 1))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-i", lst, "-vf",
                        "fps=%d,scale=%d:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=%d:stats_mode=diff[p];"
                        "[b][p]paletteuse=dither=none:diff_mode=rectangle" % (fps, width, colors), "-loop", "0", path], check=True)
        print("%s: %d frames drawn, %.1f MB" % (os.path.basename(path), len(self.at), os.path.getsize(path) / 1e6))


def seen(page, since=0.0):
    return [x for x in page.evaluate("window.__seen") if x[0] >= since]


def times(page, plan, since):
    """For each call that changed something: how long after its answer its row was marked."""
    marks = [x for x in seen(page, since) if x[2]]
    for c in calls(plan):
        if c["at"] < since or c["tool"] != "pad_call":
            continue
        hit = next((x for x in marks if x[0] >= c["at"]), None)
        print("%-24s row marked %s s after the answer: %s" % (str(c["args"].get("method")), "%.2f" % (hit[0] - c["back"]) if hit else "NEVER",
                                                             hit and hit[1:4]))


def opened(page, url, out, slug):
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    rows, form = ready(url, slug)
    page.goto(page.url + "&motion=1")
    page.wait_for_selector(".ap")
    page.evaluate(WATCHER)
    hide = page.get_by_role("button", name="Dismiss")
    if hide.count():
        hide.first.click()
    tab = lambda: page.evaluate("import('/static/js/core/store.js').then((m) => m.state.shell.tab)")    # noqa: E731
    shot = lambda name: page.screenshot(path=os.path.join(out, name))    # noqa: E731
    api("ui.select_tab", "write")
    time.sleep(1)
    return rows, tab, shot, api


def after(page, url, out, scratch, dst, slug, plan):
    rows, tab, shot, api = opened(page, url, out, slug)
    write_steps(plan, scratch, rows, slug)
    # 1. the three changes, and how long each took to be seen
    t0 = time.time()
    cast = Cast(page, os.path.join(scratch, "cast"))
    cast.start()
    S.say(page, ASK)
    through(page)
    page.wait_for_timeout(1500)
    cast.stop()
    cast.gif(os.path.join(out, "after_agent-changes-motion.gif"))
    times(page, plan, t0)
    print("million on the page:", page.evaluate(MILLION))
    # 2. each line of the chat leads back to its row
    api("ui.select_tab", "write")
    page.wait_for_timeout(300)
    lines = page.locator(".ap-tool.ap-go")
    for n in range(lines.count()):
        at = time.time()
        words = lines.nth(n).inner_text().replace("\n", " ")
        lines.nth(n).click()
        page.wait_for_timeout(600)
        if n == lines.count() - 1:
            shot("after_agent-changes.png")         # the block, lit
        page.wait_for_timeout(900)
        print("clicked [%s] -> %s, marked %s" % (words, tab(), [x[2] for x in seen(page, at) if x[2]][:1]))


def busy(page, url, out, scratch, dst, slug, plan):
    """The user types in another tab meanwhile; then a run of 24 changes."""
    rows, tab, shot, api = opened(page, url, out, slug)
    # 3. the user types in another tab while the agent changes things: nothing moves, the tabs light up
    api("ui.select_tab", "text")
    page.wait_for_timeout(5000)
    write_steps(plan, scratch, rows, slug, value=4)
    S.say(page, ASK)
    box = page.locator(".page input[type=text], .page input[type=search], .page .field input").first
    box.click()
    typed, at = "", time.time()
    while time.time() - at < 12:
        page.keyboard.type("abc "[len(typed) % 4])
        typed += "abc "[len(typed) % 4]
        page.wait_for_timeout(150)
    print("typed %d letters, the box has %d of them, tab %s, tabs seen %s" % (
        len(typed), len(box.input_value()), tab(), sorted({x[1] for x in seen(page, at + .5)}, key=str)))
    shot("after_busy.png")
    page.keyboard.press("Control+a")
    page.keyboard.press("Delete")
    S.settle(page)
    at = time.time()
    page.locator('.rail button[data-ns="defaults"]').click()
    page.wait_for_timeout(1500)
    print("went to the lit tab:", [x[1:] for x in seen(page, at)][-4:])
    # 4. a run of 24
    api("ui.select_tab", "write")
    page.wait_for_timeout(4500)
    cast = Cast(page, os.path.join(scratch, "cast2"))
    t0 = time.time()
    cast.start()
    S.say(page, MANY)
    page.wait_for_function("() => { const n = document.querySelector('.rail .am-n'); return n && +n.textContent.slice(1) >= 12; }")
    shot("after_agent-run.png")                     # the count, while it fills
    through(page)
    page.wait_for_timeout(2500)
    cast.stop()
    cast.gif(os.path.join(out, "after_agent-run-motion.gif"))
    print("run: count said", [x[4] for x in seen(page, t0) if x[4]][-6:], "tabs", {x[1] for x in seen(page, t0)})


if __name__ == "__main__":
    main()
