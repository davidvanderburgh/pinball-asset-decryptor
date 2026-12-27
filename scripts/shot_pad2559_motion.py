"""PAD-2559: Machine health's gauges as they move: the needles sweep to their values and a node board that stopped answering
pulses until the pointer rests on it.

    python scripts/shot_pad2559_motion.py <out-dir> <prefix> [page|slideout|film]      (each on a server of its own; run them side by side)

They write <prefix>_machine-health.png, <prefix>_machine-health-slideout.png and <prefix>_machine-health-motion.gif.  The page's clock is stepped by hand, so the GIF runs at real speed; the same script shoots
older code.  PAD_SHOT_STILL=1 films with reduced motion.  PAD_SHOT_THEME=dark|light.
"""
import os
import shutil
import sys
import tempfile
import time

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import shot_pad2294 as S  # noqa: E402
import shot_pad2294_motion as M  # noqa: E402
import shot_pad2474_motion as H  # noqa: E402
import shot_pad2475_motion as N  # noqa: E402
import webui_shot  # noqa: E402

S.HOST = os.path.join(S.REPO, "scripts", "shot_pad2559_host.py")
STILL = bool(os.environ.get("PAD_SHOT_STILL"))
BOARD9 = "[...document.querySelectorAll('.mh-board')].find((b) => b.textContent.includes('Board 9'))"


def health(n, bump=0):
    """A made-up Godzilla LE with one fault: node board 9 has stopped answering."""
    h = H.health(n)
    now = h["now"]
    line = lambda v, w, k: [[now - 400 + i * 5, round(v + w * ((i * k) % 7 - 3) / 3, 2)] for i in range(80)] + [[now, v]]  # noqa: E731
    h["series"] = {"cpu": line(41 + bump, 6, 3), "mem": line(56, 1, 2), "temp": line(63 + bump / 4, 2, 5),
                   "tick": line(1.32, .2, 3), "load": line(1.4, .3, 2)}
    h["boards"] = [{"node": b, "answering": b != 9, "faults": 3 if b == 9 else 0} for b in (1, 8, 9, 10, 11, 12)]
    h["events"].append({"n": n, "t": now, "k": "board", "name": "board 9", "what": "no answer"})
    h["modes"] = [{"name": "Tokyo Rampage", "series": line(2.1, .6, 3), "max_ms": 1.9}]
    h["has_runtime"] = True
    return h


def put(url, h, **more):
    webui_shot.api(url, "ui.shot_state", "network", dict({"health": h}, **more))


PAGE = dict(health_open=True, health_inline=False, health_pf=None, health_note="",
            health_choices=[{"id": "machine", "label": "Godzilla LE at 192.0.2.50"}], health_target="machine")


def film(page, url):
    put(url, None, **PAGE)
    page.wait_for_selector(".mh-wrap .mh-grid")
    time.sleep(1)
    f = M.Film(page, {"x": 0, "y": 0, "width": 1280, "height": 620}, 0.72)
    f.start()
    f.still(500)
    put(url, health(20))
    f.until("document.querySelectorAll('.mh-board').length === 6")
    f.run(2000)
    put(url, health(20, 14))
    time.sleep(0.4)
    f.run(1600)
    x, y = f.over(page.locator(".mh-board", has_text="Board 9"))
    for k in range(1, 9):
        f.move(x + (8 - k) * 26, y + (8 - k) * 22)
        f.run(20)
    f.run(1300)
    if page.evaluate(BOARD9 + ".classList.contains('asks')"):
        raise SystemExit("board 9 still pulses after the pointer rested on it")
    f.still(1200)
    return f


def still_page(page, url, path):
    webui_shot.api(url, "ui.select_tab", "network")
    time.sleep(1)
    put(url, health(20), **PAGE)
    page.wait_for_selector(".mh-board")
    time.sleep(2.2)
    page.screenshot(path=path)


def still_slideout(page, url, path):
    N.opened(page, url, N.page_state(rows=N.ROWS[:1], online={N.GZ: True}, remote=N.GZ, remote_view="health"))
    page.wait_for_selector(".md-slide.open .mh-inline")
    put(url, health(20), **dict(PAGE, health_inline=True))
    page.wait_for_selector(".mh-board")
    time.sleep(2.2)
    page.screenshot(path=path)


def main():
    out_dir, prefix, what = os.path.abspath(sys.argv[1]), sys.argv[2], (sys.argv[3:] or ["film"])[0]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2559-")
    name = os.path.join(out_dir, prefix + "_machine-health")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        proc, url = S.serve(tempfile.mkdtemp(dir=scratch))
        try:
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            page = S.open_page(p, url, "" if STILL else "1", **({"reduced_motion": "reduce"} if STILL else {}))
            page.set_default_timeout(8000)
            if os.environ.get("PAD_SHOT_THEME"):
                page.evaluate("(t) => { document.documentElement.dataset.theme = t; }", os.environ["PAD_SHOT_THEME"])
            if what == "film":
                webui_shot.api(url, "ui.select_tab", "network")
                time.sleep(1)
                film(page, url).save(name + "-motion.gif", False)
            elif what == "slideout":
                still_slideout(page, url, name + "-slideout.png")
            else:
                still_page(page, url, name + ".png")
            page.context.browser.close()
        finally:
            proc.terminate()
            time.sleep(1)
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
