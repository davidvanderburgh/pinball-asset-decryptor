"""PAD-2476: the Transfer card after a real transfer, as stills and looping GIFs.

    python scripts/shot_pad2476.py <out-dir> <prefix> [stills films narrow still] [--repo DIR]

A stand-in Wonka project (sounds, pictures, texts, an edited file, modes) goes onto a stand-in newer version through the
app's own What's new, Port + build and Transfer mods, on scratch settings. The page's clock is stepped by hand
(shot_pad2294_motion.py), so a GIF runs at the app's real speed. --repo films other code, older code included.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import site
import sys
import tempfile
import time

import shot_pad2294 as S
import shot_pad2294_motion as M
import webui_shot

OLD, NEW = "Wonka-v03.02", "Wonka-v03.03"
HOST = os.path.join(S.REPO, "scripts", "shot_pad2476_host.py")


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data.encode("utf-8") if isinstance(data, str) else data)


def extract(folder, files):
    for rel, data in files.items():
        put(os.path.join(folder, *rel.split("/")), data)
    put(os.path.join(folder, ".checksums.md5"),
        "".join("%s  %s\n" % (hashlib.md5(d).hexdigest(), r) for r, d in sorted(files.items())))


class World:
    """The files, and the app's server on them."""

    def __init__(self, repo):
        self.work = w = tempfile.mkdtemp(prefix="pad2476_")
        self.hold = os.path.join(w, "hold")
        self.project, self.out = os.path.join(w, "Wonka project"), os.path.join(w, "Builds")
        self.new = os.path.join(w, NEW + ".iso")
        self.ws = os.path.join(self.out, NEW + " extract")
        card, modes = os.path.join(w, OLD + ".iso"), os.path.join(w, "jjp_modes")
        put(card, b"old")
        put(self.new, b"new")
        stock = {"sounds/callout_%02d.wav" % i: b"RIFF callout %d" % i for i in range(24)}
        stock.update({"graphics/%s.png" % n: n.encode() for n in ("logo", "title", "factory", "river", "old_topper", "attract_1",
                                                                   "attract_2")})
        stock.update({"video/%s.webm" % n: n.encode() for n in ("intro", "golden_ticket", "jackpot")})
        stock.update({"scripts/lights.cfg": b"lights", "scripts/text.py": b"text"})
        extract(self.project, stock)
        put(os.path.join(w, "mine.bin"), b"mine")
        sys.path.insert(0, repo)
        from pinball_decryptor.core import extract_source, staged_changes, text_manifest
        mine = os.path.join(w, "mine.bin")
        staged_changes.save(self.project, {
            "audio": {"sounds/callout_%02d.wav" % i: mine for i in range(14)},
            "image": {"graphics/%s.png" % n: mine for n in ("logo", "title", "factory", "river", "old_topper")},
            "video": {"video/%s.webm" % n: mine for n in ("intro", "golden_ticket")}})
        words = ["GOLDEN TICKET", "FACTORY OPEN", "EVERLASTING GOBSTOPPER", "WONKAVATOR"]
        text_manifest.save(self.project, [{"path": "scripts/text.py", "original": t, "replacement": "MY " + t} for t in words])
        put(os.path.join(self.project, "scripts", "lights.cfg"), b"my lights")
        extract_source.write_extract_source(self.project, card)
        fresh = dict(stock)
        for gone in ("graphics/old_topper.png", "sounds/callout_05.wav", "sounds/callout_09.wav"):
            del fresh[gone]
        fresh["sounds/v3/callout_01.wav"] = fresh.pop("sounds/callout_01.wav")
        fresh["sounds/callout_20.wav"] = b"RIFF another take"
        fresh.update({"sounds/oompa_%02d.wav" % i: b"RIFF oompa %d" % i for i in range(6)})
        fresh.update({"graphics/great_glass.png": b"glass", "video/finale.webm": b"finale"})
        extract(self.ws, fresh)
        text_manifest.save(self.ws, [{"path": "scripts/text.py", "original": t, "replacement": ""} for t in words[:3]])
        extract_source.write_extract_source(self.ws, self.new)
        folder = os.path.join(modes, OLD)
        shutil.copytree(os.path.join(S.REPO, "tools", "jjp_emu", "modes", "examples", NEW), folder)
        first = sorted(f for f in os.listdir(folder) if f.endswith(".mode"))[0]
        with open(os.path.join(folder, first), encoding="utf-8") as f:
            text = f.read()
        put(os.path.join(folder, "3_rush.mode"), re.sub(r"(?m)^name\s*=.*$", "name = Chocolate Rush", text, count=1))
        spec, settings = os.path.join(w, "spec.json"), os.path.join(w, "settings_in.json")
        put(spec, json.dumps({"repo": repo, "hold": self.hold}))
        s = {"disclaimer_accepted": True, "getting_started_at_launch": False, "last_manufacturer": "jjp", "manufacturers": {
            "jjp": {"extract_output": self.project, "write_assets": self.project, "write_original": card, "extract_input": card}}}
        if os.environ.get("PAD_SHOT_THEME"):
            s["theme"] = os.environ["PAD_SHOT_THEME"]
        put(settings, json.dumps(s))
        self.proc, self.url = webui_shot.start_server(settings, w, app_cmd=[sys.executable, HOST, spec], extra_env={
            "PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
            "PAD_TITLE_CACHE": os.path.join(w, "titles"), "PAD_JJP_MODES_DIR": modes,
            "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})

    def api(self, *a):
        return webui_shot.api(self.url, *a)

    def close(self):
        self.proc.kill()
        self.proc.wait()
        shutil.rmtree(self.work, ignore_errors=True)


def page_on(p, w, motion="1", **kw):
    page = S.open_page(p, w.url, motion, **kw)
    w.api("ui.pick_manufacturer", "jjp")
    time.sleep(2)
    for _ in range(3):
        got = page.get_by_role("button", name="Got it")
        if got.count() and got.first.is_visible():
            got.first.click()
            time.sleep(0.4)
    w.api("ui.select_tab", "modpack")
    page.wait_for_selector(".mp-route")
    w.api("ui.shot_fill", "port_imgs_var", w.new)
    w.api("ui.shot_fill", "port_out_var", w.out)
    time.sleep(1)
    return page


def idle(page, w, done=None):
    """The run is over: its last log line is there, or *done* (a selector) shows."""
    page.wait_for_function("() => ![...document.querySelectorAll('.mp-arow button')].some((b) => b.disabled)", timeout=60000)
    if done:
        try:
            page.wait_for_selector(done, timeout=4000)
        except Exception:                                # noqa: BLE001 - older code has none
            print("not there:", done, flush=True)
    time.sleep(2.5)


def look(page, sel):
    page.evaluate("(s) => { const e = document.querySelector(s); if (e) e.scrollIntoView({ block: 'start' }); }", sel)
    time.sleep(0.4)


def open_advanced(page, w):
    page.evaluate("document.querySelector('details.mp-adv').open = true")
    w.api("ui.shot_fill", "transfer_src_var", w.project)
    w.api("ui.shot_fill", "transfer_dst_var", w.ws)
    w.api("ui.shot_fill", "transfer_newimg_var", w.new)
    time.sleep(0.8)


def stills(p, w, out, prefix, tag="", **kw):
    size = kw.pop("size", (1280, 900))
    page = page_on(p, w, "1", **kw)
    page.set_viewport_size({"width": size[0], "height": size[1]})
    time.sleep(0.5)

    def shot(name):
        page.mouse.move(3, 3)
        page.screenshot(path=os.path.join(out, "%s_%s%s.png" % (prefix, name, tag)))
        wide = page.evaluate("(() => { const m = document.querySelector('main.main') || document.body; "
                             "return m.scrollWidth - m.clientWidth; })()")
        print("shot", name + tag, "sideways", wide, flush=True)
    w.api("modpack.whats_new")
    time.sleep(1)
    idle(page, w, ".mp-news")
    look(page, ".mp-route .mp-arow")
    shot("whats-new")
    w.api("modpack.port")
    time.sleep(1.5)
    idle(page, w, ".mp-trip")
    look(page, ".mp-route .mp-arow")
    shot("transfer-port")
    open_advanced(page, w)
    w.api("modpack.transfer")
    time.sleep(1.5)
    idle(page, w, ".mp-adv .mp-trip")
    look(page, ".mp-adv")
    shot("transfer-advanced")
    page.close()


def region(page, sel, height):
    b = page.locator(sel).first.bounding_box()
    y = max(0, b["y"] - 12)
    return {"x": max(0, b["x"] - 12), "y": y, "width": min(1280 - b["x"], b["width"]) + 12, "height": min(height, 1240 - y)}


def no_log(page):
    page.get_by_role("button", name="Hide log").first.click()
    time.sleep(0.6)


def film_port(page, w):
    no_log(page)
    look(page, ".mp-route .mp-arow")
    f = M.Film(page, region(page, ".mp-route .mp-arow", 440), 0.85)
    f.start()
    put(w.hold, b"")
    button = page.get_by_role("button", name="Port + build")
    f.move(*f.over(button))
    f.still(500)
    f.click(*f.mouse)
    f.until("!!document.querySelector('.mp-trip')")
    f.run(300)
    f.still(900)
    os.remove(w.hold)
    f.until("!!document.querySelector('.mp-trip.done')")
    f.run(1700)
    f.still(2600)
    return f


def film_news(page, w):
    no_log(page)
    look(page, ".mp-route .mp-arow")
    f = M.Film(page, region(page, ".mp-route .mp-arow", 620), 0.85)
    f.start()
    button = page.get_by_role("button", name="What's new in this version?")
    f.move(*f.over(button))
    f.still(500)
    f.click(*f.mouse)
    f.until("!!document.querySelector('.mp-news')")
    f.run(800)
    f.still(1200)
    row = page.locator(".mp-news .mp-nrow > summary").first
    for _ in range(2):
        f.click(*f.over(row))
        f.run(320)
        f.still(900)
    return f


FILMS = {"whats-new": film_news, "transfer-port": film_port}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("what", nargs="*", default=["stills"])
    ap.add_argument("--repo", default=S.REPO)
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        for what in a.what:
            for name in FILMS if what == "films" else [""]:
                w = World(os.path.abspath(a.repo))
                try:
                    if name:
                        page = page_on(p, w)
                        page.set_viewport_size({"width": 1280, "height": 1240})
                        FILMS[name](page, w).save(os.path.join(a.out, "%s_%s-motion.gif" % (a.prefix, name)), False)
                        page.close()
                    elif what == "narrow":
                        stills(p, w, a.out, a.prefix, "-narrow", size=(720, 900))
                    elif what == "still":
                        stills(p, w, a.out, a.prefix, "-reduced", reduced_motion="reduce")
                    else:
                        stills(p, w, a.out, a.prefix)
                finally:
                    w.close()


if __name__ == "__main__":
    main()
