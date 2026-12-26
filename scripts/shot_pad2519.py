"""PAD-2519 screenshots: Service menu on Chicago Gaming and Pedretti.

    python scripts/shot_pad2519.py <repo> <out dir> [--prefix before|after]

The same scratch app and stand-in games as shot_pad2450.py. Before: the Play options tab, with no Service menu tab in the
left menu. After: the Service menu tab. Nothing is written to a card.
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2450 as base  # noqa: E402

GAMES = {"service-menu-cgc": ("cgc", "cgm"), "service-menu-pedretti": ("pedretti", "pgm")}


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    tab = "pagemenu" if prefix == "after" else "titleopts"
    with sync_playwright() as pw:
        for name, game in GAMES.items():
            base.SHOTS[name] = game + (tab,)
            tmp = tempfile.mkdtemp(prefix="pad2519-")
            base.shoot(repo, tmp, name, "after", pw)
            shutil.move(os.path.join(tmp, "after_%s.png" % name), os.path.join(out, "%s_%s.png" % (prefix, name)))


if __name__ == "__main__":
    main()
