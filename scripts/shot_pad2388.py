r"""PAD-2388 proof shot: the Showcase's Share on Discord window.

    python scripts/shot_pad2388.py <out_dir> <before|after>

The game in the picture is made up.
"""

import os
import shutil
import site
import sys
import json
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import webui_shot  # noqa: E402


def main():
    out, when = os.path.abspath(sys.argv[1]), sys.argv[2]
    scratch = tempfile.mkdtemp(prefix="pad2388_")
    try:
        image = os.path.join(scratch, "night-shift.img")
        with open(image, "wb") as f:
            f.write(b"\0" * (1 << 20))
        settings = os.path.join(scratch, "settings.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False,
                       "last_manufacturer": "stern"}, f)
        env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
               "PAD_UI_NO_UPDATE_CHECK": "1", "PAD_LIBRARY_URL": "http://127.0.0.1:9/index.json"}
        url = webui_shot.start_server(settings, scratch, extra_env=env)[1]
        form = webui_shot.api(url, "shellx.games_form", "")
        form = form.get("result", form)
        form.update(title="Night Shift", version="1.0", creator="Example Creator", base="TMNT Pro",
                    maker="stern", era="spike2", image=image, about="A made-up game for this picture.")
        print("save:", webui_shot.api(url, "shellx.games_save", form))
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            page = b.new_page(viewport={"width": 1300, "height": 860})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.click(".sx-cg-open")
            page.click("text=Share on Discord…")
            page.wait_for_selector(".cg-share .cg-file")
            page.hover(".cg-share .btn:has-text('Open Discord')")
            time.sleep(1.5)
            page.screenshot(path=os.path.join(out, when + "_showcase_share.png"))
            b.close()
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
    os._exit(0)
