"""PAD-2496 screenshots: the Handicap levels, the co-op awards and the co-op characters on Play options.

    python scripts/shot_pad2496.py <repo> <out dir> --prefix before|after [--only NAME]

scripts/shot_pad2370.py's rig: scratch settings and scratch mode folders, nothing written to a card."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2370 as S  # noqa: E402

OLD = (("handicap", "1 0 -1 0"), ("coop", "on"))
NEW = OLD + (("awards", "on"), ("characters", "on"))
#: name -> the button that opens the window ("" = the tab itself)
SHOTS = {"co-op-options": "", "handicap-levels": "Levels...", "co-op-awards": "Awards...", "co-op-characters": "Characters..."}


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    os.makedirs(out, exist_ok=True)
    tmp = os.path.join(out, "_" + prefix)               # the rig names its picture after_*
    os.makedirs(tmp, exist_ok=True)
    with sync_playwright() as pw:
        for name, click in SHOTS.items():
            if only not in ("", name) or (prefix == "before" and click):
                continue
            S.shoot(repo, tmp, name, "after", "spooky", S.CARDS["spooky"][1], "titleopts", pw,
                    opts=NEW if prefix == "after" else OLD, click=click)
            os.replace(os.path.join(tmp, "after_%s.png" % name), os.path.join(out, "%s_%s.png" % (prefix, name)))
    os.rmdir(tmp)


if __name__ == "__main__":
    main()
