"""PAD-2137 screenshots: co-op and teams on JJP, Spooky and Pinball Brothers.

    python scripts/shot_pad2137.py <repo> <out dir> <maker jjp|spk|pb> [--prefix before|after]

Serves the app from <repo> on scratch settings with a scratch mode folder (JJP: Godfather's settings demo modes),
then shoots:

* <prefix>_<maker>_title_settings.png - the Modes tab's Every mode of this game, at the difficulty row;
* <prefix>_<maker>_network.png - the Network tab (Score feed, and Online co-op once it is offered);
* <prefix>_jjp_service_menu.png - JJP only: the Service menu tab's CUSTOM CODE page.

After: title.cfg gets ``coop = teams`` through the editor's own set call, so the title settings show the co-op
picker and the Service menu tab the CO-OP row. Nothing is written to a card.
"""
import json
import os
import shutil
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAKERS = {
    "jjp": ("jjp", r"D:\Pinball\images\JJP\Godfather-v02.03.iso", "PAD_JJP_MODES_DIR"),
    "spk": ("spooky", r"D:\Pinball\images\Spooky\code_H78.pkg", "PAD_SPOOKY_MODES_DIR"),
    "pb": ("pb", r"D:\Pinball\images\Pinball Brothers\pbq0210G.upd", "PAD_PB_MODES_DIR"),
}
JJP_LABEL = "Godfather-v02.03"
JJP_DEMO = os.path.join(HERE, "tools", "jjp_emu", "modes", "settings_examples", JJP_LABEL)


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    ns = sys.argv[3]
    maker, image, env = MAKERS[ns]
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2137-")
    modes = os.path.join(scratch, "modes")
    os.makedirs(modes)
    if ns == "jjp":
        shutil.copytree(JJP_DEMO, os.path.join(modes, JJP_LABEL))
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   env: modes, "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    try:
        api("ui.pick_manufacturer", maker)
        api("ui.set", "extract", "input", image)
        api("ui.select_tab", "modes")
        time.sleep(8)
        if prefix == "after":
            print("set coop", bool(api("modes.%s_set" % ns, "title:coop", "teams")), flush=True)
            time.sleep(1)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); localStorage.setItem('pad.hint.mymachines', '1');"
                                 " } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(4)
            page.locator("span.h2", has_text="Every mode of this game").first.click()
            time.sleep(2)
            page.evaluate("""() => { const e = document.querySelector('.jjpm-row[data-key="coop"]')
                || document.querySelector('.jjpm-row[data-key="difficulty"]');
                if (e) e.scrollIntoView({block: 'center'}); }""")
            time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_%s_title_settings.png" % (prefix, ns)))
            for k in ("handicap", "difficulty", "coop"):
                row = page.locator('.jjpm-row[data-key="%s"]' % k)
                print("row", k, row.count() and row.first.inner_text().replace("\n", " | ")[:200], flush=True)
            api("ui.select_tab", "network")
            time.sleep(3)
            page.screenshot(path=os.path.join(out, "%s_%s_network.png" % (prefix, ns)))
            for line in page.locator("body").inner_text().splitlines():
                if any(w in line.lower() for w in ("online", "score feed")):
                    print("net:", line[:200], flush=True)
            if ns == "jjp":
                api("ui.select_tab", "jjpmenu")
                time.sleep(4)
                page.evaluate("""() => { const e = [...document.querySelectorAll('*')].find((x) =>
                    x.children.length === 0 && /^(CO-OP|HANDICAP)$/.test((x.textContent || '').trim()));
                    if (e) e.scrollIntoView({block: 'center'}); }""")
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "%s_jjp_service_menu.png" % prefix))
                for line in page.locator("body").inner_text().splitlines():
                    if any(w in line.lower() for w in ("co-op", "handicap", "stock game", "rows")):
                        print("svc:", line[:200], flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
