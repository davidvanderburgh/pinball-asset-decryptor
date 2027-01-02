"""PAD-2836 screenshots: the Attract page of a JJP title with two clips, a photo and a text card.

    python scripts/shot_pad2836.py <repo to serve> <out dir> --prefix before|after --modes <folder proof_pad2836_media.py made>

Scratch settings and a scratch mode folder; the game file is an empty stand-in (the app tells the game by its name).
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

LABEL = "Godfather-v02.03"


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix, src = (sys.argv[sys.argv.index(k) + 1] for k in ("--prefix", "--modes"))
    scratch = tempfile.mkdtemp(prefix="pad2836-", dir=r"C:\tmp")
    modes, project = os.path.join(scratch, "modes"), os.path.join(scratch, LABEL)
    shutil.copytree(src, os.path.join(modes, LABEL))
    os.makedirs(project)
    with open(os.path.join(modes, LABEL, "title.cfg"), "w", encoding="utf-8", newline="\n") as f:
        f.write("game = The Godfather\nattract_item = party.mp4\nattract_item = photo.png 8\n"
                "attract_item = holiday.webm\nattract_item = text 6 WELCOME TO|THE ARCADE\nattract_every = 30\n")
    card = os.path.join(scratch, LABEL + ".iso")
    with open(card, "wb") as f:
        f.write(b"\0" * 4096)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp", "manufacturers": {"jjp": {
            "extract_input": card, "extract_output": project, "write_assets": project, "write_original": card}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles"), "PAD_JJP_MODES_DIR": modes,
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    from playwright.sync_api import sync_playwright
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "jjp")
        webui_shot.api(url, "ui.set", "extract", "input", card)
        webui_shot.api(url, "ui.select_tab", "attract")
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio", "--autoplay-policy=no-user-gesture-required"])
            page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="no-preference")
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            try:
                page.get_by_text("party.mp4").first.wait_for(timeout=30000)
            except Exception:
                page.screenshot(path=os.path.join(tempfile.gettempdir(), "pad2836-stuck.png"))
                print(webui_shot.api(url, "attract.refresh"), flush=True)
                raise
            if prefix == "after":
                webui_shot.api(url, "attract.mk_sound", 0, "own")       # the app cuts the clip's track itself
                page.get_by_text("Own sound").first.wait_for(timeout=30000)
                page.get_by_text("Silent", exact=True).nth(1).click()   # holiday.webm's menu, open
            time.sleep(1.5)
            path = os.path.join(out, prefix + "_attract_jjp.png")
            page.screenshot(path=path)
            print("shot", path, flush=True)
            if prefix == "after":                                   # the preview is heard: the clip's sound moves on
                page.keyboard.press("Escape")
                page.evaluate("window.__heard = []; document.addEventListener('timeupdate', e => { if (e.target.tagName"
                              " === 'AUDIO') window.__heard.push([e.target.currentTime, e.target.currentSrc.slice(-60)]); }, true)")
                page.get_by_role("button", name="Play", exact=True).first.click()
                for _ in range(45):
                    time.sleep(1)
                    if page.evaluate("window.__heard.some(h => h[0] > 1)"):
                        break
                print("preview sound:", page.evaluate("window.__heard.slice(-2)"), flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                   # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
