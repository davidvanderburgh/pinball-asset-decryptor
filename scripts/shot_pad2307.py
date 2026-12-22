r"""PAD-2307 proof: the redesigned Animal shelters window, before/after.

    python scripts/shot_pad2307.py --out <dir> --tag before|after
    python scripts/shot_pad2307.py --out <dir> --tag after --total 4320 --only window
    python scripts/shot_pad2307.py --out <dir> --tag after --motion

Serves THIS tree's app against the stand-in donations service of
scripts/shot_pad754.py, scaled to ``--total`` (default 512: $500 was reached
two days ago and $1,000 is next, which is where the real tally stood when
the window was redesigned).  Shoots the window as it opens (``milestone``,
or ``window`` with ``--only window``), the confirm step, the moment an entry
lands, the Yours list with an entry held for review, the light theme, a
1280x800 screen and a narrow one.

``--motion`` opens the page with ``?motion=1`` (a scripted page holds still
without it) and records two looping GIFs at real speed: the window opening
on a fresh milestone, and an entry being added.
"""

import argparse
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad754 as base  # noqa: E402
import webui_shot  # noqa: E402

NOW = base.NOW
LADDER = (100, 200, 500, 1000, 2500, 5000, 10000)


class Fake(base.Fake):
    """The PAD-754 stand-in with its total, places and milestones scaled."""

    def __init__(self, total):
        super().__init__()
        self.total = float(total)
        self.k = self.total / 4320.0

    def summary(self):
        out = super().summary()
        extra = sum(r["usd"] for r in self.rows) - sum(r["usd"] for r in base.ROWS)
        out["total_usd"] = round(self.total + extra, 2)
        out["count"] = max(len(self.rows), int(round(56 * self.k)) + len(self.rows))
        for p in out["places"]:
            p["usd"] = round(p["usd"] * self.k, 2)
            p["count"] = max(1, int(round(p["count"] * self.k)))
        fell = [m for m in LADDER if m <= out["total_usd"]]
        # the newest one fell two days ago, the ones before it long ago
        out["milestones"] = [
            {"usd": m, "at": NOW - 86400 * (2 if i == len(fell) - 1 else 60 * (len(fell) - i))}
            for i, m in enumerate(fell)]
        return out


def record(page, seconds, clip, fps=10, acts=()):
    """Frames of ``clip`` for ``seconds`` at real speed: [(png bytes, ms)].
    ``acts``: (second, callable) pairs, each run once its second has come."""
    frames, t0, last = [], time.time(), time.time()
    step = 1.0 / fps
    acts = sorted(acts, key=lambda a: a[0])
    while time.time() - t0 < seconds:
        while acts and time.time() - t0 >= acts[0][0]:
            acts.pop(0)[1]()
        png = page.screenshot(clip=clip, type="png")
        now = time.time()
        frames.append([png, 0])
        if len(frames) > 1:
            frames[-2][1] = int(round((now - last) * 1000))
        last = now
        wait = step - (time.time() - now)
        if wait > 0:
            time.sleep(wait)
    frames[-1][1] = int(step * 1000)
    return frames


def write_gif(frames, path, width=820, hold_ms=1500, colors=64):
    import io
    from PIL import Image
    ims, durs = [], []
    for png, ms in frames:
        im = Image.open(io.BytesIO(png)).convert("RGB")
        if im.width > width:
            im = im.resize((width, int(round(im.height * width / im.width))), Image.LANCZOS)
        ims.append(im.quantize(colors=colors, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE))
        durs.append(max(20, ms))
    durs[-1] += hold_ms
    ims[0].save(path, save_all=True, append_images=ims[1:], duration=durs, loop=0, optimize=False, disposal=1)
    print("gif", path, "%d frames, %.1f s, %.1f MB" % (len(ims), sum(durs) / 1000.0, os.path.getsize(path) / 1e6), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--total", type=float, default=512)
    ap.add_argument("--only", default="", help="shoot just the open window, under this name")
    ap.add_argument("--motion", action="store_true")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    service = Fake(args.total).start().url
    scratch = tempfile.mkdtemp(prefix="pad2307-")
    proc, url = webui_shot.start_server("", scratch, extra_env={"PAD_DONATIONS_URL": service})
    errors = []
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1100})
            page.on("pageerror", lambda e: errors.append("pageerror: %s" % e))
            page.on("console", lambda m: errors.append("console.error: %s" % m.text)
                    if m.type == "error" else None)
            page.goto(url + ((("&" if "?" in url else "?") + "motion=1") if args.motion else ""))
            page.wait_for_function("window.__padReady === true", timeout=60000)
            keys = [m["key"] for m in webui_shot.state(url)["shell"]["mfrs"]]
            pick = [k for k in keys if "stern" in k.lower()] or keys
            webui_shot.api(url, "ui.pick_manufacturer", pick[0])
            for _ in range(60):
                d = webui_shot.state(url).get("shellx", {}).get("donations")
                if d and d.get("known"):
                    break
                time.sleep(0.25)
            time.sleep(1.5)

            def shoot(name, **kw):
                path = os.path.join(args.out, "%s_%s.png" % (args.tag, name))
                page.screenshot(path=path, **kw)
                print("shot", path, flush=True)

            def box():
                b = page.query_selector(".modal.sx-don").bounding_box()
                return {"x": max(0, b["x"] - 8), "y": max(0, b["y"] - 8),
                        "width": b["width"] + 16, "height": b["height"] + 16}

            def dmd_box():
                b = page.query_selector(".sx-dmd").bounding_box()
                return {"x": b["x"], "y": b["y"], "width": b["width"], "height": b["height"]}

            def fill(amount, shelter="", region="", name=""):
                page.fill(".sx-don-form input[placeholder='25']", amount)
                if shelter:
                    page.fill(".sx-don-form input[placeholder='Shelter (optional)']", shelter)
                    page.select_option(".sx-don-form .sx-don-country select", "US")
                    page.fill(".sx-don-form input[placeholder='State or province (optional)']", region)
                    page.fill(".sx-don-form input[placeholder='Your name (optional)']", name)
                page.click(".sx-don-form button:has-text('Add to the tally')")
                page.wait_for_selector(".sx-don-confirm", timeout=15000)

            def wait_added(name):
                for _ in range(40):
                    d = webui_shot.state(url)["shellx"]["donations"]
                    if d["recent"] and d["recent"][0]["name"] == name:
                        return
                    time.sleep(0.25)

            webui_shot.api(url, "ui.settings_action", "donations")
            page.wait_for_selector(".sx-don", timeout=15000)
            if args.motion:
                time.sleep(0.15)
                write_gif(record(page, 14.0, dmd_box()), os.path.join(args.out, "%s_milestone-motion.gif" % args.tag),
                          width=640, colors=12)
                # one whole turn of the attract show, from its first screen
                page.click(".sx-dmd-pip >> nth=0")
                write_gif(record(page, 50.0, dmd_box()), os.path.join(args.out, "%s_attract-motion.gif" % args.tag),
                          width=640, colors=12)
                # the looks: a few screens each of colour dots and LCD, then the switch itself
                for look, label in (("color", "Color"), ("lcd", "LCD")):
                    page.click(".sx-dmd-pick:has-text('%s')" % label)
                    page.click(".sx-dmd-pip >> nth=0")
                    write_gif(record(page, 30.0, dmd_box()), os.path.join(args.out, "%s_%s-motion.gif" % (args.tag, look)),
                              width=560, colors=40)
                page.click(".sx-dmd-pip >> nth=4")
                pick = lambda label: (lambda: page.click(".sx-dmd-pick:has-text('%s')" % label))
                write_gif(record(page, 9.0, dmd_box(), acts=[(2.0, pick("Amber")), (4.0, pick("Color")), (6.0, pick("LCD")),
                                                             (7.5, pick("Amber"))]),
                          os.path.join(args.out, "%s_looks-motion.gif" % args.tag), width=560, colors=48)
                # the controls: on, on, back, the seventh pip, pause, on while paused, play
                page.click(".sx-dmd-pip >> nth=0")
                nxt = lambda: page.click(".sx-dmd-btn[aria-label='Next screen']")
                write_gif(record(page, 15.0, dmd_box(), acts=[
                    (2.0, nxt), (4.0, nxt),
                    (6.0, lambda: page.click(".sx-dmd-btn[aria-label='Previous screen']")),
                    (8.0, lambda: page.click(".sx-dmd-pip >> nth=6")),
                    (10.0, lambda: page.click(".sx-dmd-btn[aria-label='Pause the display']")),
                    (11.5, nxt),
                    (13.0, lambda: page.click(".sx-dmd-btn[aria-label='Play the display']")),
                ]), os.path.join(args.out, "%s_controls-motion.gif" % args.tag), width=640, colors=12)
                fill("30", "Lollypop Farm", "New York", "David")
                time.sleep(0.8)
                page.click(".sx-don-form button:has-text('Yes, add it')")
                write_gif(record(page, 9.0, box()), os.path.join(args.out, "%s_added-motion.gif" % args.tag))
            elif args.only:
                time.sleep(2.5)
                shoot(args.only)
            else:
                time.sleep(2.5)
                shoot("milestone")
                fill("30", "Lollypop Farm", "New York", "David")
                time.sleep(0.6)
                shoot("confirm")
                page.click(".sx-don-form button:has-text('Yes, add it')")
                wait_added("David")
                time.sleep(0.5)
                shoot("added")
                page.wait_for_selector(".sx-don-mine-row", timeout=15000)
                time.sleep(6.0)                       # the thank-you has gone
                # a big one: held for review, so Yours shows both kinds
                fill("500")
                time.sleep(0.6)
                shoot("confirm_big")
                page.click(".sx-don-form button:has-text('Yes, add it')")
                for _ in range(40):
                    d = webui_shot.state(url)["shellx"]["donations"]
                    if d["mine"] and d["mine"][0]["held"]:
                        break
                    time.sleep(0.25)
                time.sleep(7.0)
                shoot("yours")
                from PIL import Image
                import io as _io
                # every attract screen, held still, on one sheet, in each look
                page.wait_for_selector('.sx-dmd-pip', timeout=20000)   # the held milestone frame has made way
                for look, label in (("amber", "Amber"), ("color", "Color"), ("lcd", "LCD")):
                    page.click(".sx-dmd-pick:has-text('%s')" % label)
                    time.sleep(1.0)
                    tiles = []
                    for k in range(len(page.query_selector_all(".sx-dmd-pip"))):
                        page.click(".sx-dmd-pip >> nth=%d" % k)
                        time.sleep(0.3)
                        tiles.append(Image.open(_io.BytesIO(page.screenshot(clip=dmd_box(), type="png"))).convert("RGB"))
                    sheet = Image.new("RGB", (tiles[0].width * 2 + 8, (tiles[0].height + 8) * ((len(tiles) + 1) // 2)), "#222")
                    for k, im in enumerate(tiles):
                        sheet.paste(im, ((k % 2) * (im.width + 8), (k // 2) * (im.height + 8)))
                    sheet.save(os.path.join(args.out, "%s_screens_%s.png" % (args.tag, look)))
                    page.click(".sx-dmd-pip >> nth=0")
                    time.sleep(0.3)
                    if look != "amber":
                        shoot("look_" + look)
                page.click(".sx-dmd-pick:has-text('Amber')")
                time.sleep(0.5)
                webui_shot.api(url, "ui.set_theme", "light")
                time.sleep(1.5)
                shoot("light")
                webui_shot.api(url, "ui.set_theme", "dark")
                page.set_viewport_size({"width": 1280, "height": 800})
                time.sleep(1.2)
                shoot("small")
                page.set_viewport_size({"width": 720, "height": 1100})
                time.sleep(1.2)
                shoot("narrow")
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                               # noqa: BLE001
            proc.kill()
    for e in errors:
        print("ERROR", e)
    print("%d errors; server log %s" % (len(errors), os.path.join(scratch, "server.log")))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
