"""PAD-2133 screenshots: saved progress on JJP (the same editor serves Spooky and Pinball Brothers).

    python scripts/shot_pad2133.py <repo> <out dir> [--prefix before|after]

Serves the app from <repo> on scratch settings with a scratch JJP mode folder (Godfather's settings demo modes),
makes a blocks mode over the app's own calls whose variables are "drains" (saved, each player's), "total" (saved,
for everyone) and "this run" (each time it starts), then shoots:

* <prefix>_blocks_reset_jjp.png - the blocks editor's Variables, the first one's reset list shown open;
* <prefix>_custom_code_jjp.png - the Service menu tab's CUSTOM CODE page (after: a SAVED PROGRESS row).

Nothing is written to a card.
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
IMAGE = r"D:\Pinball\images\JJP\Godfather-v02.03.iso"
LABEL = "Godfather-v02.03"
DEMO = os.path.join(HERE, "tools", "jjp_emu", "modes", "settings_examples", LABEL)
PROGRAM = {
    "format": 1,
    "vars": [{"name": "drains", "reset": "saved"}, {"name": "total", "reset": "saved_all"},
             {"name": "this run", "reset": "mode"}],
    "scripts": [{"hat": {"kind": "ball_end"}, "do": [
        {"op": "change", "var": "drains", "by": {"k": "num", "v": 1}},
        {"op": "change", "var": "total", "by": {"k": "num", "v": 1}},
        {"op": "change", "var": "this run", "by": {"k": "num", "v": 1}}]}],
}


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2133-")
    modes = os.path.join(scratch, "modes")
    os.makedirs(modes)
    shutil.copytree(DEMO, os.path.join(modes, LABEL))
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp"}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_JJP_MODES_DIR": modes, "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    try:
        api("ui.pick_manufacturer", "jjp")
        api("ui.set", "extract", "input", IMAGE)
        api("ui.select_tab", "modes")
        time.sleep(8)
        fn = api("modes.jjp_new", "Lifetime Drains", "blocks")
        print("new", fn, flush=True)
        time.sleep(2)
        api("modes.jjp_blocks_save", fn, PROGRAM)
        time.sleep(3)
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
            time.sleep(5)
            info = page.evaluate("""() => { const box = document.querySelector('.bk-vars');
                if (!box) return 'no variables box';
                box.scrollIntoView({block: 'center'});
                const sels = [...box.querySelectorAll('select')];
                const out = sels.map((s) => s.value + ' of [' + [...s.options].map((o) => o.text).join(' | ') + ']');
                if (sels[0]) { sels[0].size = sels[0].options.length; sels[0].style.height = 'auto';
                  sels[0].parentElement.style.height = 'auto'; sels[0].parentElement.style.overflow = 'visible'; }
                return out.join(' ;; '); }""")
            print("vars:", info, flush=True)
            time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_blocks_reset_jjp.png" % prefix))
            api("ui.select_tab", "jjpmenu")
            time.sleep(4)
            page.evaluate("""() => { const e = [...document.querySelectorAll('*')].find((x) =>
                x.children.length === 0 && /^(SAVED PROGRESS|STOCK GAME|CUSTOM CODE)$/.test((x.textContent || '').trim()));
                if (e) e.scrollIntoView({block: 'center'}); }""")
            time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_custom_code_jjp.png" % prefix))
            for line in page.locator("body").inner_text().splitlines():
                if any(w in line.lower() for w in ("saved", "stock game", "custom code", "rows")):
                    print("svc:", line[:200], flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
