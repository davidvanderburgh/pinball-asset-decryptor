"""PAD-2488 screenshots: Quiet hours in Play options (a Spooky and a Jersey Jack game) and on the Service menu page.

    python scripts/shot_pad2488.py <repo> <out dir> --prefix before|after [--only NAME]

scripts/shot_pad2370.py's rig: scratch settings and scratch mode folders, nothing written to a card."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2370 as S  # noqa: E402

JJP = os.environ.get("PAD_SHOT_JJP") or os.path.join(S.IMAGES, "JJP", "Wonka-v03.03.iso")
#: name -> (maker, card, tab, options)
SHOTS = {
    "play-options-spooky": ("spooky", S.CARDS["spooky"][1], "titleopts", ()),
    "play-options-jjp": ("jjp", JJP, "titleopts", ()),
    "service-menu-pb": ("pb", S.CARDS["pb"][1], "pagemenu", ()),
}
QUIET = {"play-options-spooky": "22:00 08:00 2", "play-options-jjp": "on", "service-menu-pb": "22:30 07:30 6"}


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    os.makedirs(out, exist_ok=True)
    with sync_playwright() as pw:
        for name, (maker, card, tab, opts) in SHOTS.items():
            if only not in ("", name):
                continue
            opts = tuple(opts) + ((("quiet_hours", QUIET[name]),) if prefix == "after" else ())
            S.shoot(repo, out, name, "after", maker, card, tab, pw, opts=opts, bottom=tab == "titleopts")
            if prefix != "after":
                os.replace(os.path.join(out, "after_%s.png" % name), os.path.join(out, "%s_%s.png" % (prefix, name)))


if __name__ == "__main__":
    main()
