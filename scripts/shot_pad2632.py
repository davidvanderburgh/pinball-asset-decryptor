"""PAD-2632 proof shots: the agent panel.
    python scripts/shot_pad2632.py <repo> <out_dir> before
    python scripts/shot_pad2632.py <repo> <out_dir> after        (a real, signed-in Claude Code answers)
    python scripts/shot_pad2632.py <repo> <out_dir> after-more   (signed out, and a narrow window)
    python scripts/shot_pad2632.py <repo> <out_dir> after-help   (the help search, Ask why, Take this to Discord)
    python scripts/shot_pad2632.py <repo> <out_dir> after-paste  (a pasted screenshot, answered by a real Claude Code)
    python scripts/shot_pad2632.py <repo> <out_dir> after-lights (a light show from its dialog; needs PAD2625_CARD)
Serves <repo> on a scratch project of a few sounds borrowed from PAD2632_SOURCE (copied, never written).
Needs Playwright (the user site-packages one), the installed Edge, and ffmpeg for the GIF.
"""
import base64
import json
import os
import shutil
import site
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

SOURCE = os.environ.get("PAD2632_SOURCE") or r"C:\Users\david\OneDrive\Desktop\HEISEI v1.99D + daveyvandy modes"
WORK = r"C:\tmp\PAD-2632"
LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


LIGHTS_CARD = os.environ.get("PAD2625_CARD") or (r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike2"
                                                 r"\led_zeppelin_le-1_22_0.Release.8G.sdcard.raw")


def make_project(scratch, count=40):
    dst = os.path.join(scratch, "Godzilla")
    os.makedirs(os.path.join(dst, "audio"))
    n = 0
    for name in sorted(os.listdir(os.path.join(SOURCE, "audio"))):
        src = os.path.join(SOURCE, "audio", name)
        if " - " in name and os.path.getsize(src) < 400000 and n < count:
            shutil.copy2(src, os.path.join(dst, "audio", name))
            n += 1
    names = set(os.listdir(os.path.join(dst, "audio")))
    with open(os.path.join(SOURCE, ".checksums.md5"), encoding="utf-8") as f, \
            open(os.path.join(dst, ".checksums.md5"), "w", encoding="utf-8", newline="\n") as out:
        out.writelines(ln for ln in f if any(ln.rstrip().endswith(x) for x in names))
    return dst


def serve(repo, scratch, project, **more):
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump(dict({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "dark", "manufacturers": {
            "stern": {"extract_output": project, "write_assets": project}}}, **more), f)
    # the settings and the project are scratch ones: let the app save as it does for a user
    return webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                   extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_CAPTURE": ""})


def open_page(p, url, size=(1500, 900)):
    browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
    page = browser.new_context(viewport={"width": size[0], "height": size[1]}).new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1'); }"
                         " catch (e) {}")
    page.goto(url)
    page.wait_for_function("window.__padReady === true", timeout=60000)
    webui_shot.api(url, "ui.pick_manufacturer", "stern")
    time.sleep(2)
    webui_shot.api(url, "ui.select_tab", "audio")
    time.sleep(4)
    got = page.get_by_role("button", name="Got it")
    if got.count():
        got.first.click()
    return browser, page


def open_menu(page):
    page.get_by_role("button", name="Settings", exact=True).click()
    time.sleep(.5)
    page.get_by_text("AI agents", exact=True).first.hover()
    time.sleep(.7)


class Film:
    """Pictures of the page while something happens, played back at the speed it happened."""

    def __init__(self, page, folder):
        self.page, self.folder, self.at = page, folder, []
        os.makedirs(folder)

    def take(self):
        self.page.screenshot(path=os.path.join(self.folder, "%04d.png" % len(self.at)))
        self.at.append(time.time())

    def gif(self, path):
        lst = os.path.join(self.folder, "list.txt")
        with open(lst, "w") as f:
            for n, t in enumerate(self.at):
                end = self.at[n + 1] if n + 1 < len(self.at) else t + 2.5
                f.write("file %04d.png\nduration %.3f\n" % (n, end - t))
            f.write("file %04d.png\n" % (len(self.at) - 1))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-i", lst, "-vf",
                        "fps=8,scale=1100:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=none",
                        "-loop", "0", path], check=True)


def panel(page):
    return page.evaluate("import('/static/js/core/store.js').then((m) => m.state.agentpanel)")


def say(page, text, slowly=None):
    box = page.get_by_label("Message to the agent")
    for part in ([text] if slowly is None else [text[i:i + 6] for i in range(0, len(text), 6)]):
        box.press_sequentially(part)
        if slowly:
            slowly.take()
    box.press("Enter")


def settle(page, film=None, until=lambda s: s["status"] in ("idle", "error", "signin"), limit=60):
    end = time.time() + limit
    while time.time() < end:
        if film:
            film.take()
        else:
            time.sleep(.2)
        s = panel(page)
        if until(s):
            return s
    raise SystemExit("the agent did not finish: %s" % s["status"])


def before_help(p, repo, out, scratch, project):
    proc, url = serve(repo, scratch, project)
    try:
        browser, page = open_page(p, url)
        page.get_by_role("button", name="Tips for this tab").click()
        time.sleep(1)
        page.screenshot(path=os.path.join(out, "before_help-search.png"))
        page.keyboard.press("Escape")
        page.keyboard.press("Control+k")
        page.get_by_role("combobox", name="Find anything").press_sequentially("replace a song")
        time.sleep(1.5)
        page.screenshot(path=os.path.join(out, "before_find-help.png"))
        browser.close()
    finally:
        proc.terminate()


def after_help(p, repo, out, scratch, project):
    """The help search, the Ask buttons, a how-to question answered by a real agent, and the post for Discord."""
    def shot(page, name):
        page.screenshot(path=os.path.join(out, "after_%s.png" % name))

    global LAUNCHER
    flag = os.path.join(scratch, "error.txt")
    # an error box to press Ask why on, shown when the flag file appears
    LAUNCHER = LAUNCHER.replace("sys.exit(", """import os, threading, time
from pinball_decryptor.webui import compat
def _box():
    while not os.path.exists(%r):
        time.sleep(.2)
    compat.messagebox.showerror("Write failed", "The new card image could not be written: there is not enough free space on the drive.")
threading.Thread(target=_box, daemon=True).start()
sys.exit(""" % flag.replace("%", "%%"))
    proc, url = serve(repo, scratch, project)
    try:
        browser, page = open_page(p, url)
        page.set_default_timeout(8000)
        page.keyboard.press("Control+k")
        page.get_by_role("combobox", name="Find anything").press_sequentially("replace a song")
        time.sleep(1.5)
        shot(page, "find-help")
        page.keyboard.press("Escape")
        page.get_by_role("button", name="Tips for this tab").click()
        time.sleep(1)
        page.get_by_label("Search the help", exact=True).press_sequentially("ubuntu failed to install")
        time.sleep(1.5)
        shot(page, "help-search")
        page.locator(".sx-tips-hit").filter(has_text="Common problems").first.click()
        time.sleep(1)
        shot(page, "help-page")
        page.get_by_label("Search the help", exact=True).fill("How do I put my own song in a game?")
        time.sleep(.6)
        page.locator(".sx-tips").get_by_role("button", name="Ask your agent").click()
        time.sleep(2)
        shot(page, "question-kept")
        page.get_by_role("button", name="Start chatting").click()
        settle(page, until=lambda s: s["status"] != "idle", limit=15)
        settle(page, limit=120)
        time.sleep(.5)
        shot(page, "agent-answers-from-help")
        for i in panel(page)["items"]:
            print(i["k"], i.get("tool", ""), i.get("arg", ""), i.get("text", "").encode("ascii", "replace").decode())
        open(flag, "w").close()
        page.get_by_role("button", name="Ask why").wait_for()
        time.sleep(.6)
        shot(page, "ask-why")
        page.get_by_role("button", name="Ask why").click()
        settle(page, until=lambda s: s["status"] != "idle", limit=15)
        settle(page, limit=120)
        print("---", panel(page)["items"][-1].get("text", "").encode("ascii", "replace").decode())
        page.get_by_role("button", name="Take this to Discord").click()
        time.sleep(1.2)
        shot(page, "take-to-discord")
        print(page.get_by_label("Your post").input_value().encode("ascii", "replace").decode())
        print("page errors:", page.errors)
        browser.close()
    finally:
        proc.terminate()


def after(p, repo, out, scratch, project):
    def shot(page, name):
        page.screenshot(path=os.path.join(out, "after_%s.png" % name))

    proc, url = serve(repo, scratch, project)
    try:
        browser, page = open_page(p, url)
        page.set_default_timeout(8000)
        open_menu(page)
        shot(page, "agent-menu")
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        page.get_by_role("button", name="Agent panel").hover()
        time.sleep(1)
        shot(page, "agent-button")
        page.get_by_role("button", name="Agent panel").click()
        time.sleep(2)
        page.mouse.move(600, 20)
        shot(page, "agent-first-use")
        page.get_by_role("button", name="Start chatting").click()
        time.sleep(1.5)
        film = Film(page, os.path.join(scratch, "film"))
        say(page, "Make the first three sounds in the list 3 dB louder.", film)
        s = settle(page, film, lambda s: s["status"] != "idle")
        s = settle(page, film)
        for _ in range(3):
            film.take()
        film.gif(os.path.join(out, "after_agent-panel-motion.gif"))
        shot(page, "agent-panel")
        say(page, "Use your shell tool to run exactly: ffmpeg -version > version.txt")
        settle(page, until=lambda s: s["status"] == "idle" or any(i["k"] == "ask" and i["state"] == "open" for i in s["items"]))
        time.sleep(.5)
        shot(page, "agent-asks")
        if page.get_by_role("button", name="Don't allow").count():
            page.get_by_role("button", name="Don't allow").click()
        s = settle(page)
        print("said:", [(i["k"], i.get("text") or i.get("arg"), i.get("state")) for i in s["items"]], page.errors, flush=True)
        browser.close()
    finally:
        stop(proc)
    # PAD again, on the settings it kept: the chat is there, and goes on
    kept = shutil.copy2(os.path.join(scratch, "cfg", "pinball_decryptor", "settings.json"), os.path.join(scratch, "kept.json"))
    proc, url = webui_shot.start_server(kept, scratch, app_cmd=[
        sys.executable, os.path.join(scratch, "launch.py")], extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_CAPTURE": ""})
    try:
        browser, page = open_page(p, url)
        page.set_default_timeout(8000)
        s = panel(page)
        print("after a restart:", s["enabled"], s["open"], s["agent"], len(s["items"]), flush=True)
        if not page.get_by_label("Message to the agent").count():
            page.get_by_role("button", name="Agent panel").click()
        say(page, "What was the first thing I asked you here? One short sentence.")
        settle(page, until=lambda s: s["status"] != "idle")
        print("it says:", settle(page)["items"][-1].get("text"), page.errors, flush=True)
        browser.close()
    finally:
        stop(proc)


def after_more(p, repo, out, scratch, project):
    os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(scratch, "signed-out")
    proc, url = serve(repo, scratch, project, agent_panel=True, agent_panel_open=True)
    try:
        browser, page = open_page(p, url)
        page.set_default_timeout(8000)
        page.get_by_role("button", name="Start chatting").click()
        time.sleep(1)
        page.set_viewport_size({"width": 900, "height": 620})
        time.sleep(1)
        page.screenshot(path=os.path.join(out, "after_agent-narrow.png"))
        page.set_viewport_size({"width": 1500, "height": 900})
        say(page, "What is open in PAD?")
        settle(page, until=lambda s: s["status"] != "idle")
        print("signed out:", settle(page)["status"], flush=True)
        time.sleep(.5)
        page.screenshot(path=os.path.join(out, "after_agent-sign-in.png"))
        browser.close()
    finally:
        stop(proc)


def after_lights(p, repo, out, scratch, project):
    """A one-song Led Zeppelin project whose card is read in place; the request goes from the dialog to the panel."""
    project = os.path.join(scratch, "Led Zeppelin")
    os.makedirs(os.path.join(project, "audio"))
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=220:d=240", "-ar", "44100",
                    os.path.join(project, "audio", "idx0415 - Ramble On.wav")], check=True)
    sys.path.insert(0, repo)
    from pinball_decryptor.core import staged_changes
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import cab_shows as CS
    write_extract_source(project, LIGHTS_CARD)
    staged_changes.save(project, {CS.STAGED_KEY: {"shows": [CS.norm_show(dict(CS.preset("rock"), name="Ramble On", slot=415))]}})
    proc, url = serve(repo, scratch, project, agent_access=True, agent_panel=True, agent_panel_agent="claude_code")
    shows = lambda: json.dumps((staged_changes.load(project) or {}).get(CS.STAGED_KEY), sort_keys=True)  # noqa: E731
    try:
        browser, page = open_page(p, url)
        page.set_default_timeout(10000)
        webui_shot.api(url, "ui.select_tab", "lights")
        try:
            page.get_by_role("button", name="Write with AI").click(timeout=60000)
        except Exception:
            page.screenshot(path=os.path.join(scratch, "..", "out", "lights.png"))
            raise
        page.locator("#xl-ai-wish").fill("Slow blue on the cabinet all the way, and red speakers from 1:12 to 1:26.")
        time.sleep(1)
        page.screenshot(path=os.path.join(out, "after_agent-light-show.png"))
        was = shows()
        page.get_by_role("button", name="Ask in the agent panel").click()
        settle(page, until=lambda s: s["status"] != "idle")
        s = settle(page, limit=100)
        time.sleep(1)
        page.keyboard.press("Escape")
        time.sleep(1)
        page.screenshot(path=os.path.join(out, "after_agent-light-show-made.png"))
        print("lights:", s["status"], "show changed:", shows() != was, "|", s["items"][-1].get("text"), page.errors, flush=True)
        # Allow, then Stop, with the real agent
        say(page, "Use your shell tool to run exactly: ffmpeg -version > version.txt")
        settle(page, until=lambda s: any(i["k"] == "ask" and i["state"] == "open" for i in s["items"]))
        page.get_by_role("button", name="Allow", exact=True).click()
        s = settle(page)
        print("allowed:", [i["state"] for i in s["items"] if i["k"] == "ask"], s["items"][-1].get("text"), flush=True)
        say(page, "Count from 1 to 400 in words, one per line.")
        settle(page, until=lambda s: s["items"][-1]["k"] not in ("you", "user") and len(s["items"][-1].get("text") or "") > 40)
        page.get_by_role("button", name="Stop").last.click()
        t = time.time()
        s = settle(page)
        print("stopped in %.1f s:" % (time.time() - t), s["status"], page.errors, flush=True)
        say(page, "Say only: still here")
        settle(page, until=lambda s: s["status"] != "idle")
        print("then:", settle(page)["items"][-1].get("text"), flush=True)
        browser.close()
    finally:
        stop(proc)


def stop(proc):
    proc.terminate()
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()


PASTE = """async (url) => {
  const blob = await (await fetch(url)).blob(), dt = new DataTransfer();
  dt.items.add(new File([blob], "image.png", { type: "image/png" }));
  document.querySelector(".ap-box textarea").dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
}"""


def after_paste(p, repo, out, scratch, project):
    """A screenshot pasted in the chat, and what a real Claude Code says about it. The page is handed the picture as a
    paste would hand it, so that nobody's clipboard is touched."""
    proc, url = serve(repo, scratch, project)
    try:
        browser, page = open_page(p, url)
        shot = "data:image/png;base64," + base64.b64encode(page.screenshot()).decode()
        page.evaluate("import('/static/js/core/rpc.js').then(async (m) => { for (const c of [['agentpanel.show', true], ['agentpanel.choose', 'claude_code'], ['agentpanel.let_in']]) await m.call(...c); })")
        page.locator(".ap-box textarea:enabled").wait_for(timeout=15000)
        page.evaluate(PASTE, shot)
        page.locator(".ap-pic img").wait_for(timeout=10000)
        page.locator(".ap-box textarea").fill("Which program is this a screenshot of, and which game is open in it?")
        time.sleep(.5)
        page.screenshot(path=os.path.join(out, "after_picture-pasted.png"))
        page.keyboard.press("Enter")
        time.sleep(1)
        settle(page)
        time.sleep(.5)
        page.screenshot(path=os.path.join(out, "after_picture-answered.png"))
        print(json.dumps([{k: str(v)[:400] for k, v in i.items() if k in ("k", "text", "tool")} for i in panel(page)["items"]]), page.errors)
        browser.close()
    finally:
        stop(proc)


PHASES = {"after-paste": after_paste, "after": after, "after-more": after_more, "after-lights": after_lights, "after-help": after_help, "before-help": before_help}


def main():
    repo, out, what = sys.argv[1:4]
    scratch = tempfile.mkdtemp(prefix="shot-", dir=WORK)
    project = make_project(scratch)
    if what != "before":
        from playwright.sync_api import sync_playwright
        try:
            with sync_playwright() as p:
                PHASES[what](p, repo, out, scratch, project)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        return
    proc, url = serve(repo, scratch, project)
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser, page = open_page(p, url)
            page.screenshot(path=os.path.join(out, what + "_agent-panel.png"))
            open_menu(page)
            page.screenshot(path=os.path.join(out, what + "_agent-menu.png"))
            print("page errors:", page.errors, flush=True)
            browser.close()
    finally:
        stop(proc)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
