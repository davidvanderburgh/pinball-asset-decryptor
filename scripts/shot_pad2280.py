"""PAD-2280 proof shots: the Replace tabs while Extract is still running.

    python scripts/shot_pad2280.py <repo to run> <out dir> <card image> --prefix before|after [--at 60]
                                   [--tabs audio,video,images,text] [--gif 12] [--maker stern] [--era spike2]

Serves <repo> on scratch settings, starts a real Extract of <card image> into a scratch folder, and <--at> seconds in
shoots <prefix>_<tab>-extracting.png of each tab.  --gif N also films N seconds of the first tab
(<prefix>_<tab>-extracting-motion.gif).  The run is cancelled and the scratch folder deleted at the end.
"""
import base64
import io
import json
import os
import shutil
import site
import sys
import tempfile
import time

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = """
import sys
sys.path.insert(0, %r)
if __name__ == "__main__":
    from pinball_decryptor.webui import host
    sys.argv = ["host"] + sys.argv[1:]
    sys.exit(host.main())
"""
INIT = """(() => { try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {} })()"""


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def film(pg, seconds, path, nth=6):
    """<seconds> of the page as it plays, at its own speed."""
    cdp = pg.context.new_cdp_session(pg)
    frames = []

    def got(e):
        cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
        frames.append((e["metadata"]["timestamp"], e["data"]))
    cdp.on("Page.screencastFrame", got)
    cdp.send("Page.startScreencast", {"format": "png", "everyNthFrame": nth})
    pg.wait_for_timeout(int(seconds * 1000))
    cdp.send("Page.stopScreencast")
    ims = []
    for _t, d in frames:
        im = Image.open(io.BytesIO(base64.b64decode(d))).convert("RGB")
        ims.append(im.resize((1000, im.height * 1000 // im.width)).quantize(96))
    gaps = [max(20, int((b[0] - a[0]) * 1000)) for a, b in zip(frames, frames[1:])] + [900]
    ims[0].save(path, save_all=True, append_images=ims[1:], duration=gaps, loop=0)
    print(os.path.basename(path), len(ims), "frames", sum(gaps), "ms", os.path.getsize(path) >> 10, "KB", flush=True)


def main():
    from playwright.sync_api import sync_playwright
    repo, out, card = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix, at = _arg("--prefix", "after"), float(_arg("--at", "60"))
    tabs, maker, era = _arg("--tabs", "audio").split(","), _arg("--maker", "stern"), _arg("--era", "spike2")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2280-")
    project = os.path.join(scratch, "My card")
    os.makedirs(project)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker, "theme": "dark", "manufacturers": {
            maker: {"extract_input": card, "extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    try:
        webui_shot.api(url, "ui.pick_manufacturer", maker)
        time.sleep(1)
        if era:
            webui_shot.api(url, "ui.set_era", era)
            time.sleep(1)
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            pg = b.new_page(viewport={"width": 1400, "height": 900})
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.add_init_script(INIT)
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.select_tab", "extract")
            time.sleep(2)
            t0 = time.time()
            webui_shot.api(url, "extract.start")
            time.sleep(max(0, at - (time.time() - t0)))
            for tab in tabs:
                webui_shot.api(url, "ui.select_tab", tab)
                time.sleep(3)
                tour = pg.get_by_role("button", name="Got it")
                if tour.count():
                    tour.first.click()
                    time.sleep(0.5)
                pg.screenshot(path=os.path.join(out, "%s_%s-extracting.png" % (prefix, tab)))
                print(tab, "%.0f s in" % (time.time() - t0), flush=True)
                if "--gif" in sys.argv and tab == tabs[0]:
                    film(pg, float(_arg("--gif", "12")), os.path.join(out, "%s_%s-extracting-motion.gif" % (prefix, tab)))
            print("page errors", errors, flush=True)
            b.close()
        webui_shot.api(url, "extract.cancel")
        time.sleep(3)
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
