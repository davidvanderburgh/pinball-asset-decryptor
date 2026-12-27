r"""PAD-2414: a maker's Emulate tab while a game boots, on a real hidden, muted rig.

    python scripts/shot_pad2414.py <app tree> <out dir> <prefix> <maker> <tab> <file> --rig N --at REGEX
        [--set key=value ...] [--settings key=value ...] [--runs 1] [--limit 600] [--hold 4] [--stop-early]

Serves <app tree> on scratch settings, puts <file> in the tab's own box and presses Start.  The still is taken a
second after the session log says REGEX.  With the boot steps in the tree it also writes a GIF of the steps at real
speed, and <prefix>_<tab>.txt: every change of the steps and every line of the log, on one clock.
"""
import argparse
import json
import os
import re
import shutil
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2348 import LAUNCHER, save_gif  # noqa: E402

#: the box each tab keeps its game in
BOX = {"emulate_ap": "pkg", "emulate_bof": "fun", "emulate_cgc": "file", "emulate_dp": "img", "emulate_jjp": "iso", "emulate_pb": "file", "emulate_pedretti": "file", "emulate_pinball2000": "file",
       "emulate_spike1": "card", "emulate_spooky": "file", "emulate": "card"}


def main():
    ap = argparse.ArgumentParser()
    for n in ("tree", "out", "prefix", "maker", "tab", "file"):
        ap.add_argument(n)
    ap.add_argument("--rig", required=True)
    ap.add_argument("--at", required=True)
    ap.add_argument("--name", default="", help="the shot's name, when a maker has several")
    ap.add_argument("--set", action="append", default=[])
    ap.add_argument("--settings", action="append", default=[])
    ap.add_argument("--limit", type=float, default=600)
    ap.add_argument("--hold", type=float, default=4)
    ap.add_argument("--stop-early", action="store_true", help="stop after the still: a before shot needs no more")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    name = a.name or a.tab
    base = os.path.join(out, "%s_%s" % (a.prefix, name))
    scratch = os.path.join(out, "scratch-%s-%s" % (a.prefix, name))
    shutil.rmtree(scratch, ignore_errors=True)
    cfg = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfg)
    launcher = os.path.join(scratch, "launcher.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % os.path.abspath(a.tree))
    settings = os.path.join(scratch, "settings.json")
    given = {"disclaimer_accepted": True, "last_manufacturer": a.maker}
    if a.tab == "emulate":
        given["emulate_card"] = a.file
    for kv in a.settings:
        k, _, v = kv.partition("=")
        given[k] = json.loads(v)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump(given, f)
    with open(os.path.join(cfg, "audio_ctl.json"), "w") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_UI_NO_RIG": "", "PAD_UI_CAPTURE": "", "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": a.rig, "PAD_TICKET": "",
           "PAD_LABEL": os.environ.get("PAD_LABEL") or "PAD-2414", "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    _proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    api = lambda m, *x: webui_shot.api(url, m, *x)                  # noqa: E731
    state = lambda: webui_shot.state(url).get(a.tab) or {}          # noqa: E731
    log_path = os.path.join(cfg, "logs", "session.log")

    def log():
        try:
            with open(log_path, encoding="utf-8", errors="replace") as f:
                return f.read().splitlines()
        except OSError:
            return []

    from playwright.sync_api import sync_playwright
    lines, frames = [], []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            ctx = browser.new_context(viewport={"width": 1400, "height": 950}, reduced_motion="no-preference")
            page = ctx.new_page()
            page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.select_tab", a.tab)
            if a.tab != "emulate":
                api("ui.set", a.tab, BOX[a.tab], a.file)
            for kv in a.set:
                k, _, v = kv.partition("=")
                api("ui.set", a.tab, k, v)
            page.wait_for_timeout(6000)
            cdp = ctx.new_cdp_session(page)

            def frame(ev):
                frames.append((ev["metadata"]["timestamp"], ev["data"]))
                cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]})
            cdp.on("Page.screencastFrame", frame)
            seen = len(log())
            cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 85, "everyNthFrame": 2})
            t0 = time.time()
            api(a.tab + ".toggle")
            last = box = shot = over = None
            while time.time() - t0 < a.limit:
                now = time.time() - t0
                new = log()[seen:]
                seen += len(new)
                lines += [(now, "LOG   " + ln) for ln in new]
                s = state()
                b = s.get("boot") or {}
                is_ = (b.get("key"), tuple(x["key"] for x in b.get("steps") or ()), b.get("words"), b.get("failed"),
                       b.get("done"), s.get("state_label") or (s.get("vals") or {}).get("state"))
                if is_ != last:
                    lines.append((now, "PAGE  %s" % (is_,)))
                    last = is_
                if shot is None and any(re.search(a.at, ln) for ln in new):
                    shot = time.time() + 1.0
                if shot and time.time() > shot:
                    shot = 0
                    page.screenshot(path=base + ".png")
                    card = page.locator(".boot-card")
                    box = card.first.bounding_box() if card.count() else None
                    if a.stop_early:
                        break
                if over is None and (b.get("done") or b.get("failed")):
                    over = time.time()
                    print("%s at %.1f s: %s" % ("failed" if b.get("failed") else "ready", now, b.get("words")), flush=True)
                if over and time.time() - over > a.hold:
                    break
                page.wait_for_timeout(100)
            cdp.send("Page.stopScreencast")
            page.screenshot(path=base + "-end.png")
            try:
                api(a.tab + ".toggle")
                page.wait_for_timeout(9000)
                lines += [(time.time() - t0, "LOG   " + ln) for ln in log()[seen:]]
            finally:
                browser.close()
            if frames and box:
                save_gif(frames, box, base + "-motion.gif")
    finally:
        with open(base + ".log", "w", encoding="utf-8") as f:
            f.write("".join("%7.2f %s\n" % x for x in lines))
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
