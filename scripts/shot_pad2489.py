"""PAD-2489 screenshots: Captions in Play options on a Spooky, a Jersey Jack and a Stern Spike 1 game.

    python scripts/shot_pad2489.py <repo> <out dir> --prefix before|after [--only NAME]

scripts/shot_pad2370.py's rig: scratch settings and scratch mode folders, nothing written to a card."""
import os
import sys
import tempfile
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2370 as S  # noqa: E402

JJP = os.environ.get("PAD_SHOT_JJP") or os.path.join(S.IMAGES, "JJP", "Wonka-v03.03.iso")
#: name -> (maker, card, tab)
SHOTS = {
    "play-options-spooky": ("spooky", S.CARDS["spooky"][1], "titleopts"),
    "play-options-jjp": ("jjp", JJP, "titleopts"),
    "caption-words": ("spooky", S.CARDS["spooky"][1], "titleopts"),       # the Check the words window
}
#: made up callouts for the words window
WORDS = ("Shoot the left ramp to light the lock!", "Ball one is locked.", "Two more shots to go.", "Watch out behind you!",
         "Extra ball is lit.", "Jackpot!", "That was close. Try the center lane.", "Welcome back. Press start to play.")


def project():
    """A stand-in project: silent callouts and their words."""
    root = tempfile.mkdtemp(prefix="pad2489-")
    os.makedirs(os.path.join(root, "audio", "Voice"))
    lines = ["folder,file,seconds,classification,text"]
    for n, words in enumerate(WORDS, 1):
        with wave.open(os.path.join(root, "audio", "Voice", "callout_%02d.wav" % n), "wb") as w:
            w.setparams((1, 2, 8000, 0, "NONE", ""))
            w.writeframes(bytes(2 * 8000 * 2))
        lines.append('audio/Voice,callout_%02d.wav,2.0,speech,"%s"' % (n, words))
    with open(os.path.join(root, "callouts.csv"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return root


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
        for name, (maker, card, tab) in SHOTS.items():
            if only not in ("", name):
                continue
            opts = (("captions", "on"),) if prefix == "after" else ()
            S.shoot(repo, out, name, "after", maker, card, tab, pw, opts=opts, bottom=True,
                    project=project() if prefix == "after" else "", click="Check the words" if name == "caption-words" else "")
            if prefix != "after":
                os.replace(os.path.join(out, "after_%s.png" % name), os.path.join(out, "%s_%s.png" % (prefix, name)))


if __name__ == "__main__":
    main()
