"""PAD-2618 proof: an undo and a redo scroll to what they changed and mark it, on every tab, driven in the real page.

    python scripts/shot_pad2618.py <repo> <out dir> --part lists|blocks [--prefix before|after]

lists: Audio, Images, Video, Text and Color on a made-up project (shot_pad2546.make_project). blocks: the Modes tab's Blocks
(a Godzilla LE card image, PAD2195_CARD, only read). Each tab: a change far down, the page scrolled away, Undo, Redo; then a
row its search hides, and the same with reduced motion. Writes <prefix>_<tab>.png and <prefix>_<tab>-motion.gif, and exits 1
when a check fails (--prefix after). Nothing real is touched. Needs Playwright and Edge.
"""
import base64
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

W, H = 1440, 900
BAD = []
# the real app with the file picker answered from a file, and every question answered with its yes
LAUNCHER = r'''
import sys
sys.path.insert(0, %(repo)r)
from pinball_decryptor.webui import dialogs, host
def _file(self, mode, *a, **k):
    with open(%(answer)r, encoding="utf-8") as f:
        p = f.read().strip()
    return (p,) if k.get("multiple") else p
def _message(self, icon, title, message, buttons, default=None, **k):
    return default if default is not None else "ok"
for c in vars(dialogs).values():
    if isinstance(c, type) and "file" in vars(c) and "message" in vars(c):
        c.file, c.message = _file, _message
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''
TOP = """() => { for (const el of document.querySelectorAll('*'))
  if (el.scrollTop > 0 && el.offsetParent !== null && !el.closest('.log')) el.scrollTop = 0; }"""
# the marked things: how many, whether the first is where it can be seen, and how it moves
MARKED = """(want) => { const all = [...document.querySelectorAll('[data-undone]')].filter((e) => e.offsetParent !== null);
  if (!all.length) return { n: 0 };
  const keyOf = (e) => e.dataset.rk || e.dataset.cp || (e.closest('[data-bk-path]') || { dataset: {} }).dataset.bkPath || e.className;
  const e = all.find((x) => want && keyOf(x).includes(want)) || all[0], r = e.getBoundingClientRect(), x = r.left + Math.min(r.width / 2, 120), y = (Math.max(r.top, 0) + Math.min(r.bottom, innerHeight)) / 2;
  const hit = document.elementFromPoint(x, y), cs = getComputedStyle(e);
  return { n: all.length, key: keyOf(e), seen: !!hit && (e.contains(hit) || hit.contains(e)),
    anim: cs.animationName, line: cs.outlineStyle, y: Math.round(r.top) }; }"""


def ok(what, good, more=""):
    print(("ok   " if good else "BAD  ") + what + (("  " + str(more)) if more else ""), flush=True)
    if not good:
        BAD.append(what)


class Film:
    """The page as it moves, for a GIF at real speed."""

    def __init__(self, page):
        self.cdp, self.got = page.context.new_cdp_session(page), []
        self.cdp.on("Page.screencastFrame", self._frame)
        self.cdp.send("Page.startScreencast", {"format": "png", "maxWidth": 960, "maxHeight": 600})

    def _frame(self, f):
        self.got.append((f["metadata"]["timestamp"], f["data"]))
        self.cdp.send("Page.screencastFrameAck", {"sessionId": f["sessionId"]})

    def save(self, path):
        from PIL import Image
        self.cdp.send("Page.stopScreencast")
        keep = [self.got[0]]
        for g in self.got[1:]:
            if g[0] - keep[-1][0] >= 0.045:
                keep.append(g)
        if keep[-1] is not self.got[-1]:
            keep.append(self.got[-1])
        pics = [Image.open(io.BytesIO(base64.b64decode(d))).convert("RGB").quantize(128, dither=0) for _t, d in keep]
        lasts = [max(20, round(1000 * (b[0] - a[0]))) for a, b in zip(keep, keep[1:])] + [1200]
        pics[0].save(path, save_all=True, append_images=pics[1:], duration=lasts, loop=0)


def press(page, word):
    """The tab's own button, or its keys on a tab without one; whether there was a button."""
    b = page.locator("button:visible", has_text=re.compile("^%s$" % word))
    if b.count() and b.first.is_enabled():
        b.first.click()
        return True
    page.keyboard.press("Control+z" if word == "Undo" else "Control+y")
    return False


def go(page, name, word, key, want_anim=True):
    """Scrolled away, then *word* pressed: what is marked half a second on."""
    page.wait_for_function("!document.querySelector('[data-undone]')", timeout=6000)     # the mark before is gone
    page.evaluate(TOP)
    page.wait_for_timeout(500)
    press(page, word)
    got = {"n": 0}
    end = time.time() + 6
    while time.time() < end and not got.get("n"):
        page.wait_for_timeout(60)
        got = page.evaluate(MARKED, key)
    page.wait_for_timeout(150)
    got = page.evaluate(MARKED, key)
    if not got["n"]:
        page.screenshot(path=os.path.join(tempfile.gettempdir(), "pad2618_bad.png"))
    ok("%s: %s marks it in view" % (name, word), bool(got["n"] and got["seen"] and got["line"] == "solid"
                                                    and (not key or key in str(got.get("key")))), got)
    ok("%s: %s %s" % (name, word, "flashes" if want_anim else "stays still"), (got.get("anim") == "undone") is want_anim, got.get("anim"))
    return got


def hurry(page, name, key):
    """Undo, and Redo pressed while the undo's mark still shows: the redo gets a mark of its own, for its full time."""
    page.wait_for_function("!document.querySelector('[data-undone]')", timeout=6000)
    press(page, "Undo")
    page.wait_for_function("document.querySelector('[data-undone]')", timeout=6000)
    page.wait_for_timeout(300)
    press(page, "Redo")
    page.wait_for_timeout(1250)                          # the undo's own mark would be over
    got = page.evaluate(MARKED, key)
    ok(name + ": a quick redo gets its own mark", bool(got["n"] and got["seen"]), got)


def tour(page, name, out, prefix, key, wait=2300):
    """Undo and redo filmed, each from the top of the page, and a still of the undo."""
    page.evaluate(TOP)
    page.wait_for_timeout(700)
    film = Film(page)
    page.wait_for_timeout(900)
    press(page, "Undo")
    if prefix == "after":
        page.wait_for_function("document.querySelector('[data-undone]')", timeout=6000)
    page.wait_for_timeout(250)
    page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
    page.wait_for_timeout(wait - 700)
    page.evaluate(TOP)
    page.wait_for_timeout(900)
    press(page, "Redo")
    page.wait_for_timeout(wait)
    film.save(os.path.join(out, "%s_%s-motion.gif" % (prefix, name)))


def serve_lists(repo, scratch):
    import site
    import shot_pad2546 as F
    project = os.path.join(scratch, "Dragon Castle Extract")
    F.make_project(project, audio=400, video=120, images=600, text=300)
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    checksums.generate_checksums(project)                    # as an extract leaves it: nothing changed yet
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": "", "input_name": "dragon_castle-1_00_0.raw", "card_version": "1.00.0"}, f)
    answer = os.path.join(scratch, "answer.txt")
    launch = os.path.join(scratch, "launch.py")
    with open(launch, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"repo": repo, "answer": answer})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "manufacturers": {
            "stern": {"extract_output": project, "write_assets": project}}}, f)
    _p, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launch], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
        "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    webui_shot.api(url, "ui.pick_manufacturer", "stern")
    return url, project, answer


def replacements(scratch):
    """One file of ours for each kind."""
    import shutil
    from PIL import Image, ImageDraw
    mine = os.path.join(scratch, "mine")
    os.makedirs(mine)
    pic = Image.new("RGB", (64, 36), (240, 200, 40))
    ImageDraw.Draw(pic).ellipse((18, 4, 46, 32), fill=(200, 30, 60))
    out = {"images": os.path.join(mine, "my_dragon.png"), "audio": os.path.join(mine, "my_roar.wav"),
           "video": os.path.join(mine, "my_clip.mp4")}
    pic.save(out["images"])
    ff = shutil.which("ffmpeg")
    quiet = {"check": True, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    subprocess.run([ff, "-y", "-f", "lavfi", "-i", "sine=440:duration=0.4", out["audio"]], **quiet)
    subprocess.run([ff, "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=15:duration=1", "-pix_fmt", "yuv420p", out["video"]], **quiet)
    return out


def lists(repo, out, prefix, page_of, only):
    scratch = tempfile.mkdtemp(prefix="pad2618-")
    url, project, answer = serve_lists(repo, scratch)
    mine = replacements(scratch)
    call = lambda m, *a: webui_shot.api(url, m, *a)          # noqa: E731
    st = lambda ns: webui_shot.state(url)[ns]                # noqa: E731
    page = page_of(url)
    after = prefix == "after"

    def until(pred, secs=40):
        end = time.time() + secs
        while time.time() < end:
            if pred():
                return
            time.sleep(0.2)
        raise SystemExit("never ready")

    def undoable(ns):
        return (st(ns).get("undo") or {}).get("undo")

    def pick(ns, rel):
        with open(answer, "w", encoding="utf-8") as f:
            f.write(mine[ns])
        call(ns + ".choose", rel)
        page.wait_for_timeout(1200)

    def rows(ns):
        s = st(ns)
        return s.get("rows") or s.get("view") or []

    def seen_again(name, ns, field, key):
        """A row the search hides comes back with the undo."""
        box = page.locator(".page:visible input[type=search], .page:visible input[placeholder*='earch'], .page:visible input[placeholder*='ilter']")
        box.first.fill("zzzz")
        page.wait_for_timeout(1200)
        shut = page.locator('[data-rk]:visible').count()
        page.mouse.click(5, H - 5)
        go(page, name + " (its row hidden by the search, %d shown)" % shut, "Undo", key)
        ok(name + ": the search is cleared", box.first.input_value() == "", box.first.input_value())
        press(page, "Redo")
        page.wait_for_timeout(1600)

    def quiet(name, tab, key):
        q = page_of(url, True)
        call("ui.select_tab", tab)
        q.wait_for_timeout(1500)
        go(q, name + " (reduced motion)", "Undo", key, False)
        go(q, name + " (reduced motion)", "Redo", key, False)
        q.close()

    for ns in ("audio", "images", "video"):
        if only and ns not in only:
            continue
        call("ui.select_tab", ns)
        until(lambda: rows(ns) and not st(ns).get("scanning"))
        page.wait_for_timeout(2500)
        folder = "images/scene_textures" if ns == "images" else ns
        files = sorted(os.listdir(os.path.join(project, *folder.split("/"))))
        key = folder + "/" + files[int(len(files) * 0.8)]
        pick(ns, key)
        ok(ns + ": the pick is there", (not after) or bool(undoable(ns)), undoable(ns) or st(ns).get("status"))
        tour(page, ns, out, prefix, key)
        if after:
            go(page, ns, "Undo", key)
            go(page, ns, "Redo", key)
            hurry(page, ns, key)
            seen_again(ns, ns, "search", key)
            quiet(ns, ns, key)
    if not only or "text" in only:
        call("ui.select_tab", "text")
        until(lambda: st("text").get("total") and not st("text").get("scanning"))
        page.wait_for_timeout(1500)
        call("text.select", 240)
        call("text.apply", "THE DRAGON IS AWAKE")
        page.wait_for_timeout(700)
        tour(page, "text", out, prefix, "")
        if after:
            go(page, "text", "Undo", "")
            go(page, "text", "Redo", "")
            hurry(page, "text", "")
            seen_again("text", "text", "search", "")
            quiet("text", "text", "")
    if not only or "colour" in only:
        call("ui.select_tab", "color")
        page.wait_for_timeout(1500)
        call("color.panel_open")
        call("color.set_mode", "display")
        page.wait_for_timeout(1200)
        call("color.set_params", {"gamma": [1.0, 1.0, 0.7]})
        page.wait_for_timeout(1500)
        page.set_viewport_size({"width": W, "height": 600})
        page.wait_for_timeout(600)
        tour(page, "colour", out, prefix, "gamma.2")
        if after:
            go(page, "colour", "Undo", "gamma.2")
            go(page, "colour", "Redo", "gamma.2")
            hurry(page, "colour", "gamma.2")
            quiet("colour", "color", "gamma.2")


def blocks(repo, out, prefix, page_of, _only):
    import shot_pad2268 as S
    num = S._num
    scripts = [{"hat": {"kind": "any_shot", "when": "running"},
                "do": [{"op": "score", "points": num(1000 * (i + 1))}, {"op": "log", "text": "shot script %d" % (i + 1)}]} for i in range(12)]
    api, url, project, _settings = S.serve(repo)
    page = page_of(None)
    S.open_blocks(page, api, url + ("&" if "?" in url else "?") + "motion=1", dict(S.PROGRAM, scripts=scripts))
    box = page.locator('[data-bk-path="scripts/10/do/0"] input').first if page.locator('[data-bk-path="scripts/10/do/0"]').count() else None
    if box is None:
        print("paths:", page.evaluate("() => [...document.querySelectorAll('[data-bk-path]')].slice(-6).map((e) => e.dataset.bkPath)"))
        raise SystemExit("no such block")
    box.scroll_into_view_if_needed()
    box.fill("5000000")
    page.keyboard.press("Tab")
    page.wait_for_timeout(1400)
    tour(page, "blocks", out, prefix, "")
    if prefix == "after":
        go(page, "blocks", "Undo", "scripts/10/do/0")
        go(page, "blocks", "Redo", "scripts/10/do/0")
        hurry(page, "blocks", "scripts/10/do/0")
        page.emulate_media(reduced_motion="reduce")
        go(page, "blocks (reduced motion)", "Undo", "scripts/10/do/0", False)
        go(page, "blocks (reduced motion)", "Redo", "scripts/10/do/0", False)


def main():
    repo, out = (os.path.abspath(x) for x in sys.argv[1:3])
    arg = lambda n, d="": sys.argv[sys.argv.index(n) + 1] if n in sys.argv else d       # noqa: E731
    prefix, part, only = arg("--prefix", "after"), arg("--part", "lists"), [x for x in arg("--only").split(",") if x]
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            edge = p.chromium.launch(channel="msedge")

            def page_of(url, reduced=False):
                page = edge.new_context(viewport={"width": W, "height": H},
                                        reduced_motion="reduce" if reduced else "no-preference").new_page()
                page.set_default_timeout(15000)
                page.on("pageerror", lambda e: ok("no page error", False, str(e)[:300]))
                page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                     " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
                if url:
                    import shot_pad2546 as F
                    F.ready(page, url, "motion=1")
                    got_it = page.locator("button:visible", has_text="Got it")
                    page.wait_for_timeout(1200)
                    if got_it.count():
                        got_it.first.click()
                return page
            {"lists": lists, "blocks": blocks}[part](repo, out, prefix, page_of, only)
    finally:
        webui_shot.stop_all()
    print("BAD %d" % len(BAD) if BAD else "all good", flush=True)
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
