"""PAD-2573: Machine health on another maker's machine: the Machine care page and My machines' slide-out.

    python scripts/shot_pad2573.py <out-dir> <prefix> <maker> care|slideout

They write <prefix>_machine-health-care-<maker>.png and <prefix>_machine-health-slideout-<maker>.png.  Every machine in them is
made up (192.0.2.x) and nothing is asked over the network.  The same script shoots older code.
"""
import os
import shutil
import sys
import tempfile
import time

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import shot_pad2294 as S  # noqa: E402
import shot_pad2475_motion as N  # noqa: E402
import webui_shot  # noqa: E402

S.HOST = os.path.join(S.REPO, "scripts", "shot_pad2559_host.py")
AT = "192.0.2.34"
MACHINES = {"jjp": ("Jersey Jack", "Willy Wonka", "3.01"), "pb": ("Pinball Brothers", "Queen", "1.0.9"),
            "spooky": ("Spooky", "Scooby-Doo", "1.30"), "cgc": ("Chicago Gaming", "Medieval Madness", "2.0"),
            "bof": ("Barrels of Fun", "Labyrinth", "1.0"), "ap": ("American Pinball", "Houdini", "20.4"),
            "dp": ("Dutch Pinball", "The Big Lebowski", "1.50")}


def care(page, url, maker, path):
    webui_shot.api(url, "ui.select_tab", "network")
    time.sleep(1)
    webui_shot.api(url, "network.open_sub", "care")
    page.wait_for_selector(".net-cards")
    time.sleep(1.5)
    page.screenshot(path=path)


def slideout(page, url, maker, path):
    who, title, build = MACHINES[maker]
    rows = [N.row(1, maker, who, title.split()[-1], title, build, AT)]
    N.opened(page, url, N.page_state(rows=rows, online={AT: True}, remote=AT, remote_view="details"))
    page.wait_for_selector(".md-slide.open")
    time.sleep(1.5)
    page.evaluate("() => { const e = [...document.querySelectorAll('.md-slide .mach-h')].find((x) => /Machine (health|check)/.test(x.textContent)); if (e) e.scrollIntoView({block: 'center'}); }")
    time.sleep(0.5)
    page.screenshot(path=path)


def main():
    out_dir, prefix, maker, what = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2573-")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        proc, url = S.serve(tempfile.mkdtemp(dir=scratch))
        try:
            webui_shot.api(url, "ui.pick_manufacturer", maker)
            page = S.open_page(p, url, "1")
            page.set_default_timeout(8000)
            {"care": care, "slideout": slideout}[what](
                page, url, maker, os.path.join(out_dir, "%s_machine-health-%s-%s.png" % (prefix, what, maker)))
            page.context.browser.close()
        finally:
            proc.terminate()
            time.sleep(1)
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
