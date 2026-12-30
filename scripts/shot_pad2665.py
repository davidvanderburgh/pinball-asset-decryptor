"""PAD-2665 proof shots, and a check that the buttons work: Balance in the bot's window, pressed in a real browser.

    python scripts/shot_pad2665.py <repo> <out dir> --runs <dir> [--prefix before|after] [--lang de]

<dir> is what scripts/rig_pad2554.py --balance h:50 wrote. Serves <repo> on scratch settings with a scratch Godzilla
project that has the balanced mode, gives the app the saved outcome of the run, and then really clicks: untick a row,
Accept, Undo, Leave it as it is. "before" shoots only the report, as an app without Balance shows it. The emulator is not
started and nothing real is touched.
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad232 as S  # noqa: E402

#: a call that puts a saved outcome on the open mode as if the bot had just been at it
PUT = r'''
import sys
sys.path.insert(0, %r)
import pinball_decryptor.webui.modes_bot as B
from pinball_decryptor.webui.modes_bot_pages import page_of


@B.rpc
def shot_put(self, saved):
    page = page_of(self)
    slug, program, project = page.open()
    job = self._bot_job(page, slug, program, project, saved["plays"], saved["skill"], False)
    job.update({k: saved[k] for k in ("state", "text", "n", "report")})
    if saved.get("balance"):
        job["balance"] = dict(saved["balance"], values={r["key"]: r["now"] for r in saved["balance"]["rows"]})
    self._bot_kept[(project, slug)] = job
    self._bot_show()


B.BotMixin.shot_put = shot_put
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])

    def opt(name, default=""):
        return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
    prefix, runs, lang = opt("--prefix", "after"), opt("--runs"), opt("--lang")
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM
    import rig_pad2554
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2665-")
    project = S._project(scratch, "GZ 1.15 Pro Extract")
    program = rig_pad2554.programs("Maser cannon")["h"]
    slug = BM.new_blocks_mode(project, program["name"], example="ramps")[0]
    BM.save(project, slug, program)
    S.LAUNCHER = PUT
    proc, url = S._serve(repo, scratch, project)

    def saved(name):
        with open(os.path.join(runs, name), encoding="utf-8") as f:
            return json.load(f)

    def api(method, *args):
        return webui_shot.api(url, method, *args)
    bad = []

    def check(what, ok):
        print("ok  " if ok else "BAD ", what, flush=True)
        if not ok:
            bad.append(what)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": int(opt("--width", "1440")), "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            api("ui.select_tab", "modes")
            time.sleep(2)
            api("modes.select", slug, "code")
            time.sleep(1)
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_selector(".bk-vars", timeout=60000)
            if lang:
                page.evaluate("""async (l) => { const m = await import('/static/js/core/i18n.js');
                    await m.setLanguage(l); }""", lang)
            tip = page.get_by_role("button", name="Got it")
            if tip.count():
                tip.first.click()
            time.sleep(1)

            def shoot(name):
                time.sleep(0.6)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))

            def dialog():
                page.evaluate("async () => { (await import('/static/js/tabs/modes_bot.js')).openBot(); }")
                time.sleep(0.6)

            def numbers():
                return page.evaluate("""async () => { const p = (await import('/static/js/tabs/modes_blocks.js')).openProgram.pg.prog;
                    return [p.seconds, JSON.stringify(p).match(/"op":">=".*?"b":.*?"v":(\\d+)/)[1] * 1]; }""")
            offer = saved("h-balance.json")
            if prefix == "before":                    # that app has no hook to hang shot_put on: the report goes on the page itself
                page.evaluate("""async (bot) => { (await import('/static/js/core/store.js')).state.modes.bot = bot; }""",
                              dict(offer, balance=None, open=slug, slug=slug))
            else:
                api("modes.shot_put", dict(offer, balance=None))
            dialog()
            shoot("balance-report")
            if prefix == "before":
                print("page errors:", errors, flush=True)
                return len(errors)
            was = numbers()
            page.keyboard.press("Escape")
            page.evaluate("""async (bot) => { const st = await import('/static/js/core/store.js');
                st.state.modes.bot = bot; }""", dict(saved("h-balance-running.json"), open=slug, slug=slug))
            dialog()
            shoot("balance-running")
            page.keyboard.press("Escape")
            api("modes.shot_put", offer)
            dialog()
            shoot("balance-offer")
            text = page.inner_text(".bot-offer")
            print(text, flush=True)
            if not lang:
                values = {r["key"]: r["now"] for r in offer["balance"]["rows"]}
                now = [values.get("seconds", was[0]), next((v for k, v in values.items() if k.startswith("var:")), was[1])]
                boxes = page.locator(".bot-values input[type=checkbox]")
                check("every row is ticked", all(boxes.nth(i).is_checked() for i in range(boxes.count())))
                page.locator(".bot-values label").first.click()
                shoot("balance-offer-some")
                page.get_by_role("button", name="Accept 1 of 2").click()
                time.sleep(0.8)
                check("only the ticked value went in: %s" % numbers(), numbers() == [was[0], now[1]])
                shoot("balance-accepted-one")
                page.keyboard.press("Escape")
                page.locator(".bk-vars").first.click()
                page.keyboard.press("Control+z")
                time.sleep(0.8)
                check("one Undo takes it back: %s" % numbers(), numbers() == was)
                api("modes.shot_put", offer)
                dialog()
                page.get_by_role("button", name="Accept", exact=True).click()
                time.sleep(0.8)
                check("all values went in: %s" % numbers(), numbers() == now)
                shoot("balance-accepted")
                page.keyboard.press("Escape")
                shoot("balance-mode-after")
                page.locator(".bk-vars").first.click()
                page.keyboard.press("Control+z")
                time.sleep(1.5)
                check("and back again: %s" % numbers(), numbers() == was)
                api("modes.shot_put", offer)
                dialog()
                page.get_by_role("button", name="Leave it as it is").click()
                time.sleep(0.8)
                check("left alone, Balance can be pressed again", page.locator(".bot-setup").count() >= 1 and numbers() == was)
                if os.path.exists(os.path.join(runs, "h-again.json")):
                    close = page.get_by_text("Close", exact=True)
                    api("modes.shot_put", offer)
                    page.get_by_role("button", name="Accept", exact=True).click()       # the run was of the changed mode
                    time.sleep(2)
                    close.click()
                    api("modes.shot_put", saved("h-again.json"))
                    dialog()
                    shoot("balance-nothing")
                    check("nothing to change is said", "Nothing to change" in page.inner_text(".bot-balance"))
            print("page errors:", errors, flush=True)
            browser.close()
            return len(errors) + len(bad)
    finally:
        proc.terminate()
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
