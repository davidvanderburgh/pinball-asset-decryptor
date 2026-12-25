"""PAD-2474: the drawn flippers over the playfield pictures' own, at rest and flipping, several games in one sheet.

    python scripts/shot_pad2474_flippers.py <out-dir> <prefix> <pictures-dir> <routes-dir> game [game ...]

<pictures-dir> holds <game>.png as the title's tables have it (never committed: it is the maker's art).  The page is
PAD's own, with the demo's lamps taken off; <routes-dir> may hold older route files, for a "before".
"""
import io
import json
import os
import sys

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

import shot_pad2474_motion as Q

sys.path.insert(0, os.path.join(Q.S.REPO, "tools", "spike2_emu"))
import ballpath  # noqa: E402

CELL, STEP = (460, 250), 40


def film(pw, url, picture, spec, base, box):
    """The page's frames round `box` (picture pixels): at rest, all flippers up, down again."""
    b = pw.chromium.launch(channel="chrome")
    page = b.new_page(viewport={"width": 1280, "height": 1000}, device_scale_factor=3)
    page.add_init_script(Q.TAP % "false")

    def state(route):
        r = route.fetch()
        st = r.json()
        if "view" in st:
            st["view"].update(fixtures=[], coils=[], switches=[], base=base, look="real")
        route.fulfill(response=r, body=json.dumps(st))
    page.route("**/state?*", state)
    page.route("**/file/art*", lambda route: route.fulfill(body=open(picture, "rb").read(), content_type="image/png"))
    page.clock.install()
    page.goto(url)
    page.wait_for_selector("canvas")
    for _ in range(10):
        page.wait_for_timeout(100)
        page.clock.run_for(100)
    names = [f[0] for f in spec["flippers"]]
    x, y, w, h = page.evaluate("(() => { const b = [...document.querySelectorAll('canvas')].map((c) => c.getBoundingClientRect())"
                               ".sort((p, q) => q.width * q.height - p.width * p.height)[0]; return [b.x, b.y, b.width, b.height]; })()")
    z = min(w / base[0], h / base[1])
    ox, oy = x + (w - base[0] * z) / 2, y + (h - base[1] * z) / 2
    clip = {"x": ox + box[0] * z, "y": oy + box[1] * z, "width": (box[2] - box[0]) * z, "height": (box[3] - box[1]) * z}
    out = []
    for up, n in ((False, 6), (True, 8), (False, 12)):
        Q.send(page, balls={"spec": spec, "b": [], "f": names if up else []})
        for _ in range(n):
            page.clock.run_for(STEP)
            out.append(Image.open(io.BytesIO(page.screenshot(clip=clip))).convert("RGB").resize(CELL, Image.LANCZOS))
    b.close()
    return out


def main(out, prefix, pics, routes, *games):
    proc, url = Q.demo(600)
    films = []
    try:
        with sync_playwright() as pw:
            for g in games:
                name, _, side = g.partition(":")
                with open(os.path.join(routes, name + ".json"), encoding="utf-8") as f:
                    data = json.load(f)
                r = ballpath.Routes(data, {})
                ppi = data["px_per_inch"]
                spec = r.spec()
                if prefix == "before":                       # the bat this page drew then: shorter ones thinner
                    for s in spec["flippers"]:
                        k = min(1.0, max(0.7, ballpath.math.dist(s[1], s[2]) / (2.5 * ppi)))
                        s[5:] = [0.33 * ppi * k, 0.2 * ppi * k]
                with Image.open(os.path.join(pics, name + ".png")) as im:
                    base = list(im.size)
                wide = 4.6 * ppi
                with open(os.path.join(Q.S.REPO, "tools", "spike2_emu", "routes", name + ".json"), encoding="utf-8") as f:
                    now = json.load(f)["flippers"]           # the same view, whichever files are drawn
                cx, cy = (now["left"]["pivot"][0] + now["right"]["pivot"][0]) / 2, now["left"]["pivot"][1] + 0.7 * ppi
                if side:
                    cx, cy = now[side]["pivot"][0], now[side]["pivot"][1] + ppi
                tall = wide * CELL[1] / CELL[0]
                films.append((g, film(pw, url, os.path.join(pics, name + ".png"), spec, base,
                                      (cx - wide, cy - tall, cx + wide, cy + tall))))
                print(g, flush=True)
    finally:
        proc.kill()
    frames = []
    for i in range(len(films[0][1])):
        sh = Image.new("RGB", (CELL[0] * 2, (CELL[1] + 26) * ((len(films) + 1) // 2)), (18, 20, 24))
        d = ImageDraw.Draw(sh)
        for k, (g, fr) in enumerate(films):
            x, y = (k % 2) * CELL[0], (k // 2) * (CELL[1] + 26)
            d.text((x + 8, y + 7), g.replace("_", " ").replace(":", ", "), fill=(230, 230, 230))
            sh.paste(fr[i], (x, y + 26))
        frames.append(sh)
    frames[4].save(os.path.join(out, prefix + "_flippers.png"))
    frames[0].save(os.path.join(out, prefix + "_flippers-motion.gif"), save_all=True, append_images=frames[1:],
                   duration=[STEP] * (len(frames) - 1) + [500], loop=0)


if __name__ == "__main__":
    main(*sys.argv[1:])
