"""PAD-2801 screenshots: the recommended health beside each round's health, on a Godzilla Pro 1.17 project.

    python scripts/shot_pad2801.py <repo> <out dir> [--prefix before|after] [--card <Spike 2 card image>]

Shoots The fight card with Variable health ticked: <prefix>_fight.png (Normal) and <prefix>_tournament.png.
Served on scratch settings and a scratch project that names the card; nothing is written to a card.
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2738 as base  # noqa: E402
import webui_shot  # noqa: E402

W, H = 1500, 950


def setup(api):
    """The rounds of the reporter's battle: one ball and a 2x shot at first, six balls and five bonus shots at last."""
    rows = {"": ([(1, 0, 0, 1, 0, 0), (1, 1, 30, 2, 0, 0), (2, 0, 0, 2, 1, 0), (2, 1, 30, 2, 1, 0), (3, 1, 30, 2, 1, 1),
                  (4, 2, 30, 2, 2, 1)], (16, 20, 28, 30, 43, 44)),
            "tour.": ([(2, 1, 30, 2, 0, 0), (2, 1, 30, 1, 1, 0), (2, 1, 20, 2, 1, 0), (2, 1, 30, 2, 0, 1),
                       (2, 1, 20, 1, 1, 1), (2, 1, 30, 2, 1, 1)], (23, 33, 33, 42, 44, 43))}
    api("playopts.battle_set", "tournament", True)
    for pre, (rounds, health) in rows.items():
        put = lambda k, v, pre=pre: api("playopts.battle_set", pre + k, v)      # noqa: E731
        put("n_rounds", 6)
        put("damage", 1)
        put("health_var", True)
        put("harm_var", True)
        put("power_fill", 12 if pre else 15)
        for i, (balls, add, at, x2, x3, x4) in enumerate(rounds):
            for k, v in (("seconds", 60), ("lit", "all"), ("balls", balls), ("add_balls", add), ("add_at", at),
                         ("bonus", x2), ("bonus3", x3), ("bonus4", x4)):
                put("rounds.%d.%s" % (i, k), v)
            put("round_health.%d" % i, health[i])


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = base.arg("--prefix", "after")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2801-")
    proc, url = base.serve(repo, scratch, base.arg("--card", base.CARD), {"battle": {"on": True}})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            base.open_battle(page, api, url)
            setup(api)
            for name, tab in (("fight", None), ("tournament", "tour")):
                if tab:
                    page.locator("select", has=page.locator("option[value=tour]")).first.select_option(tab)
                if prefix == "after":
                    time.sleep(1)
                    page.wait_for_function("!document.body.innerText.includes('Working out')", timeout=120000)
                time.sleep(1.5)
                card = page.locator(".po-opt", has=page.locator("text=Minimum number of rounds")).first
                card.evaluate("e => e.scrollIntoView({block: 'start'})")
                time.sleep(0.5)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
            print("page errors:", errors, flush=True)
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
