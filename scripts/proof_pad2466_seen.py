"""proof_pad2466_seen.py <shot.png> yes|no - is the drawn face of shot_pad2466.drawing really on this shot of a screen?
A log line that says so is not enough (PAD-2466: two games said it and showed something else). Exit 0 when it is as asked.
The picture's wall and its skin are two colours no game's attract has this much of at once."""
import subprocess
import sys


def share(path):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-vf", "scale=160:90", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, check=True).stdout
    px = [tuple(c // 24 for c in raw[i:i + 3]) for i in range(0, len(raw) - 2, 3)]
    return [px.count(c) / float(len(px)) for c in ((3, 4, 5), (9, 7, 6))]


if __name__ == "__main__":
    wall, skin = share(sys.argv[1])
    here = wall > 0.05 and skin > 0.015
    print("%s: wall %.1f%% skin %.1f%%: the photo is %son it" % (sys.argv[1], wall * 100, skin * 100, "" if here else "NOT "))
    sys.exit(0 if here == (sys.argv[2] == "yes") else 1)
