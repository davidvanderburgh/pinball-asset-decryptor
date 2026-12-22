"""PAD-2481 screenshots: the step lamps over a real run, and their flash when it finishes.

    python scripts/shot_pad2481.py <build|extract|flash> <tag> <out folder> [--repo <another copy of the code>]

build    the Write tab's own Build of a Service-menu-only Godzilla LE 1.17 project (a planned run)
extract  an Extract of a SAM ROM (step chips, no plan)
flash    CGC's flash pipeline onto a scratch FILE that stands in for the SD card (no drive is opened)

Two pages watch the same run: one as usual, one with reduced motion.  Every new step's strip is saved, a whole window
in the middle, twelve strips from the flash on, and the finished window.  Scratch: C:/tmp/PAD-2481/<tag>; the built
card is deleted at the end.
"""
import argparse
import json
import os
import shutil
import site
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CARD = "E:/PAD-2443-cards/godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw"
ROM = "E:/D-drive backup 2026-12-23/Pinball/images/Stern/sam/MTL170.BIN"
LAUNCHER = r'''
import os, sys, threading, time
sys.path.insert(0, %(repo)r)
if __name__ == "__main__":          # a build's worker pool spawns this file again: no second server there
    from pinball_decryptor.webui import host
    if %(flash)r:
        import pinball_decryptor.plugins.cgc.pipeline as cgc
        from pinball_decryptor import app as A
        from pinball_decryptor.core.messages import UiCallMsg
        cgc.is_device_path = lambda p: True
        first = A.App.__init__
        def init(self, *a, **k):
            first(self, *a, **k)
            def wait():
                while not os.path.exists(%(scratch)r + "/go"):
                    time.sleep(.2)
                self.msg_queue.put(UiCallMsg(lambda: self._start_flash_image(%(scratch)r + "/image.img",
                                                                             %(scratch)r + "/card.dev")))
            threading.Thread(target=wait, daemon=True).start()
        A.App.__init__ = init
    sys.argv = ["host"] + sys.argv[1:]
    sys.exit(host.main())
'''
LOOK = """() => {
  const q = (s) => document.querySelector(s), all = [...document.querySelectorAll('.bsteps.mini i')];
  return {step: (q('.lstep-no') || {}).textContent || '', name: (q('.lstep-name') || {}).textContent || '',
    chip: (q('.statusbar .phase.now') || {}).textContent || '', n: all.length,
    lit: document.querySelectorAll('.bsteps.mini li.past').length, now: document.querySelectorAll('.bsteps.mini li.now').length,
    size: all.length ? all[0].getBoundingClientRect().width : 0,
    jackpot: !!q('.bsteps.mini.jackpot'), anim: [...new Set(all.map((e) => getComputedStyle(e).animationName))]};
}"""


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def reply(url, mid, v):
    token = url.split("t=")[1].split("&")[0]
    req = urllib.request.Request(url.split("/?")[0] + "/api/reply", data=json.dumps({"id": mid, "v": v}).encode(),
                                 headers={"Content-Type": "application/json", "X-PAD-Token": token})
    urllib.request.urlopen(req, timeout=30).read()


def record(page, a, out, frames, say):
    """Wait for the flash, then save <tag>_start.gif (the first 8 s with lamps) and <tag>_finish.gif (the last 4 s of
    the run, the flash and 4 s after), 25 pictures a second, as fast as it really went."""
    import base64
    import io
    from PIL import Image
    t0, lit = time.time(), None
    while time.time() - t0 < 900:
        look = page.evaluate(LOOK)
        if look["n"] and lit is None:
            lit = time.time()
        if look["jackpot"]:
            break
        page.wait_for_timeout(60)
    else:
        say("no flash seen")
        return False
    end = time.time()
    box = page.locator(".statusbar").bounding_box()
    lamps = page.locator(".bsteps.mini").bounding_box()
    page.wait_for_timeout(4000)
    say("%d frames in %d s; %d in the flash's second" % (len(frames), end - t0,
                                                      sum(end - .2 <= t <= end + .9 for t, _d in frames)))
    clip = (int(box["x"]), int(box["y"]) - 90, int(box["x"]) + 1000, int(box["y"]) + 110)
    for name, begin, stop in (("start", lit - .3, min(lit + 8, end)), ("finish", max(lit - .3, end - 4), end + 4)):
        pics, i, n = [], 0, int((stop - begin) * 25)
        for k in range(n):
            while i + 1 < len(frames) and frames[i + 1][0] <= begin + k / 25:
                i += 1
            if pics and pics[-1][0] == i:
                pics[-1][1] += 40
            else:
                pics.append([i, 40])
        ims = [Image.open(io.BytesIO(base64.b64decode(frames[i][1]))).convert("RGB").crop(clip) for i, _ms in pics]
        # one palette for the whole GIF (no flicker), made from the pictures with their lamps counted many times over
        row = (int(lamps["x"]) - clip[0] - 12, int(lamps["y"]) - clip[1] - 8)
        row += (row[0] + int(lamps["width"]) + 24, row[1] + int(lamps["height"]) + 16)
        some = ims[::max(1, len(ims) // 24)]
        mix = Image.new("RGB", (1000, 500 * len(some)))
        for k, im in enumerate(some):
            mix.paste(im, (0, 500 * k))
            for y in range(200, 500, row[3] - row[1]):
                for x in range(0, 1000, row[2] - row[0]):
                    mix.paste(im.crop(row), (x, 500 * k + y))
        pal = mix.quantize(256)
        ims = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in ims]
        path = "%s/%s_%s.gif" % (out, a.tag, name)
        ims[0].save(path, save_all=True, append_images=ims[1:], duration=[ms for _i, ms in pics], loop=0)
        say(path, "%d pictures, %.1f s, %d KB" % (len(ims), n / 25, os.path.getsize(path) // 1024))
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=("build", "extract", "flash"))
    ap.add_argument("tag")
    ap.add_argument("out")
    ap.add_argument("--repo", default=os.path.dirname(HERE))
    ap.add_argument("--gif", action="store_true", help="record the run as GIFs at its real speed instead of the stills")
    ap.add_argument("--cancel", action="store_true", help="cancel the run at its third step: nothing may flash")
    a = ap.parse_args()
    need = {"build": CARD, "extract": ROM}.get(a.kind)
    if need and not os.path.isfile(need):
        say("no such file:", need)
        return 2
    repo, out = os.path.abspath(a.repo), os.path.abspath(a.out)
    sys.path[:0] = [repo, os.path.join(repo, "scripts")]
    import webui_shot
    scratch = "C:/tmp/PAD-2481/" + a.tag
    shutil.rmtree(scratch, ignore_errors=True)
    for d in ("project", "build", "tmp"):
        os.makedirs(scratch + "/" + d)
    os.makedirs(out, exist_ok=True)
    proj, mfr = scratch + "/project", "cgc" if a.kind == "flash" else "stern"
    if a.kind == "build":
        from pinball_decryptor.core.extract_source import write_extract_source
        from pinball_decryptor.plugins.stern import service_menu as SM
        write_extract_source(proj, CARD)
        SM.save(proj, dict(SM.example_layout([k for k in SM.TICK_KEYS if k in SM.STANDIN_OK], 2), on=[]))
    if a.kind == "flash":
        with open(scratch + "/image.img", "wb") as f:
            for _ in range(600):
                f.write(os.urandom(1 << 20))
        with open(scratch + "/card.dev", "wb") as f:
            f.truncate(700 << 20)
    with open(os.path.expandvars("%APPDATA%/pinball_decryptor/settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    with open(scratch + "/launch.py", "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"repo": repo, "scratch": scratch, "flash": a.kind == "flash"})
    paths = {"extract_input": ROM if a.kind == "extract" else CARD, "extract_output": proj,
             "write_assets": proj, "write_output": scratch + "/build"}
    with open(scratch + "/settings.json", "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mfr, "preview_codes": codes,
                   "donations": {"prompted": True}, "manufacturers": {mfr: paths if mfr == "stern" else {}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": scratch + "/tmp", "TMP": scratch + "/tmp",
           "PAD_AUDIO": "0", "PAD_PROGRESS_TIMES": scratch + "/times.json"}
    proc, url = webui_shot.start_server(scratch + "/settings.json", scratch,
                                        app_cmd=[sys.executable, scratch + "/launch.py"], extra_env=env)
    api, state, seen = webui_shot.api, webui_shot.state, set()
    pause = [time.sleep]                    # while recording: a wait that keeps taking the page's frames

    def modals():
        for m in (state(url).get("modals") or {}).get("open") or []:
            if m["id"] in seen:
                continue
            seen.add(m["id"])
            ids = [b["id"] for b in m.get("buttons") or []]
            v = "yes" if "yes" in ids else "ok" if "ok" in ids else (ids or [None])[0]
            say("modal %r: %r -> %s" % (m.get("title"), (m.get("message") or "")[:140], v))
            reply(url, m["id"], v)

    def go(name, *args):
        def run():
            try:
                api(url, name, *args)
            except Exception as e:                              # noqa: BLE001
                say(name, "ERR", e)
        t = threading.Thread(target=run, daemon=True)
        t.start()
        while t.is_alive():
            modals()
            pause[0](.2)

    ok = False
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            size = {"width": 1440, "height": 900}
            page = browser.new_page(viewport=size)
            still = browser.new_context(viewport=size, reduced_motion="reduce").new_page()
            for pg in (page, still):
                # a page a script drives has its animations cut to nothing unless it asks for them
                pg.goto(url + ("&" if "?" in url else "?") + "motion=1")
                pg.wait_for_function("window.__padReady === true", timeout=60000)
            api(url, "ui.pick_manufacturer", mfr)
            api(url, "ui.select_tab", "extract" if a.kind == "extract" else "write")
            time.sleep(6)

            def strip(pg, name):
                s, h = pg.locator(".statusbar").bounding_box(), pg.locator(".loghead").bounding_box()
                top, end = min(s["y"], h["y"]), max(s["y"] + s["height"], h["y"] + h["height"])
                pg.screenshot(path="%s/%s_%s.png" % (out, a.tag, name),
                              clip={"x": s["x"], "y": top, "width": s["width"], "height": end - top})

            if a.gif:
                frames, cdp = [], page.context.new_cdp_session(page)

                def took(e):
                    frames.append((e["metadata"]["timestamp"], e["data"]))
                    cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
                cdp.on("Page.screencastFrame", took)
                cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 95})
                pause[0] = lambda t: page.wait_for_timeout(t * 1000)
            if a.kind == "build":
                go("write.primary")
                go("write.flash_set", "write", False)
                go("write.flash_set", "build", True)
                path = (state(url)["write"].get("flash_dlg") or {}).get("build_path") or ""
                say("build to", path)
                if not path.replace("\\", "/").lower().startswith(scratch.lower()):
                    say("refused: the build path is not in the scratch folder")
                    return 2
                go("write.flash_start")
            elif a.kind == "extract":
                go("extract.start")
            else:
                open(scratch + "/go", "w").close()
            if a.gif:
                ok = record(page, a, out, frames, say)
                cdp.remove_listener("Page.screencastFrame", took)
                cdp.send("Page.stopScreencast")
                modals()
                browser.close()
                return 0 if ok else 1
            t0, was, last, k, mid = time.time(), False, None, 0, False
            while time.time() - t0 < 1200:
                look = page.evaluate(LOOK)
                running = bool(state(url)["shell"].get("running"))
                was = was or running
                key = (look["step"], look["chip"], look["lit"], look["now"], look["jackpot"])
                if a.cancel and k == 3:
                    k += 1
                    page.wait_for_timeout(400)
                    strip(page, "before_cancel")
                    go("ui.cancel")
                if look["jackpot"]:
                    page.screenshot(path="%s/%s_jackpot.png" % (out, a.tag))
                    for i in range(12):
                        strip(page, "flash%02d" % i)
                    say("flash:", json.dumps(look))
                    say("reduced motion, finished:", json.dumps(still.evaluate(LOOK)))
                    strip(still, "still_done")
                    break
                if running and key != last:
                    last, k = key, k + 1
                    strip(page, "step%02d" % k)
                    say(json.dumps(look))
                    if k == 5:
                        strip(still, "still_step")
                        say("reduced motion, running:", json.dumps(still.evaluate(LOOK)))
                        still.evaluate("document.documentElement.classList.add('light')")
                        for w in (1440, 760):
                            still.set_viewport_size({"width": w, "height": 900})
                            still.wait_for_timeout(200)
                            strip(still, "light%d" % w)
                        still.set_viewport_size(size)
                if running and not mid and (look["step"].startswith("Step 1") and len(look["step"].split()[1]) == 2
                                            or a.kind != "build" and k >= 3):
                    mid = True
                    page.screenshot(path="%s/%s_mid.png" % (out, a.tag))
                if was and not running and (state(url).get("modals") or {}).get("open"):
                    break
                if not was and time.time() - t0 > 60:
                    say("the run never started")
                    break
                if was and not running and not look["n"]:
                    break
                modals()
                time.sleep(.05)
            time.sleep(1.5)
            modals()
            time.sleep(1.5)
            page.screenshot(path="%s/%s_done.png" % (out, a.tag))
            strip(page, "end")
            f = state(url)["shell"].get("footer") or {}
            say("ran", was, "in %d s;" % (time.time() - t0), "end:", json.dumps(page.evaluate(LOOK)), f.get("status"))
            ok = was and ("Completed" in str(f.get("status")) or a.cancel and not look["jackpot"])
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(15)
        except Exception:                                       # noqa: BLE001
            proc.kill()
        for n in ("image.img", "card.dev"):
            if os.path.exists(scratch + "/" + n):
                os.remove(scratch + "/" + n)
        for root, _d, files in os.walk(scratch + "/build"):
            for n in files:
                if n.lower().endswith(".raw"):
                    os.remove(os.path.join(root, n))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
