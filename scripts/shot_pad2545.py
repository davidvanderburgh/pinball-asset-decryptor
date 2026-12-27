"""PAD-2545 screenshots: Quiet hours in Play options on Stern Spike 1, Chicago Gaming, Pedretti and
Alice's Adventures in Wonderland.

    python scripts/shot_pad2545.py <repo> <out dir> [--prefix before|after] [--only <name>]

The same scratch app and stand-in games as shot_pad2450.py, scrolled to the page's last cards. After: Quiet hours is
ticked first. Nothing is written to a card.
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2450 as base  # noqa: E402

GAMES = {"quiet-spike1": ("stern", "s1m", "titleopts"), "quiet-cgc": ("cgc", "cgm", "titleopts"),
         "quiet-pedretti": ("pedretti", "pgm", "titleopts"), "quiet-page-spike1": ("stern", "s1m", "pagemenu"),
         "quiet-alice": ("dp", "dpm", "titleopts")}
QUIET = {"s1m": "22:00 08:00 20", "cgm": "22:00 08:00 40", "pgm": "22:00 08:00 40", "dpm": "22:00 08:00 40"}


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    os.makedirs(out, exist_ok=True)
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    plain = base.SET
    with sync_playwright() as pw:
        for name, game in GAMES.items():
            if only not in ("", name):
                continue
            base.SHOTS[name] = game
            base.SET = plain + ((("quiet_hours", QUIET[game[1]]),) if prefix == "after" else ())
            tmp = tempfile.mkdtemp(prefix="pad2545-")
            base.shoot(repo, tmp, name, "after", pw, size=(1440, 1500))
            shutil.move(os.path.join(tmp, "after_%s.png" % name), os.path.join(out, "%s_%s.png" % (prefix, name)))


if __name__ == "__main__":
    main()
