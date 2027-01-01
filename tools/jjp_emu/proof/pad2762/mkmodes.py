"""PAD-2762 proof: the modes the layout editor's Play and the emulator both run (Guns N' Roses 3.03).

    python mkmodes.py <folder>

Writes title.cfg and three modes with pictures and clips drawn here: ENCORE (a looping clip with its own seconds on it, a
picture, a panel, 12 seconds, 750,000 a shot, a clip at its end), a wizard with a board of four panes over a picture, and
a third game type, so the menu has four lines.  Needs Pillow, NumPy and ffmpeg.
"""
import math
import os
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 960, 540, 24
#: four of the game's own modes, and what the board calls them
PANES = (("PATIENCE", "SongMode_Patience"), ("CIVIL WAR", "SongMode_CivilWar"), ("DON'T CRY", "SongMode_DontCry"),
         ("NIGHTRAIN", "SongMode_Nightrain"))


def font(px):
    for f in ("arialbd.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(f, px)
        except OSError:
            pass
    return ImageFont.load_default(px)


def words(d, x, y, text, px, fill):
    d.text((x, y), text, font=font(px), fill=fill, anchor="mm")


def clip(path, seconds, frame):
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (W, H),
                          "-r", str(FPS), "-i", "-", "-c:v", "libvpx", "-b:v", "3M", "-pix_fmt", "yuv420p", path],
                         stdin=subprocess.PIPE)
    for i in range(int(seconds * FPS)):
        im = Image.new("RGB", (W, H), (10, 8, 24))
        frame(ImageDraw.Draw(im), i / FPS)
        p.stdin.write(im.tobytes())
    p.stdin.close()
    if p.wait():
        raise SystemExit("ffmpeg failed: " + path)


def bars(d, t):
    for i in range(24):                                      # an equaliser, and the clip's own seconds
        h = 60 + 150 * (0.5 + 0.5 * math.sin(t * 2 * math.pi * (1 + i % 3) / 5 + i * 0.7))
        d.rectangle([20 + i * 39, H - h, 50 + i * 39, H], fill=(200, 60 + i * 6, 40))
    words(d, W / 2, 70, "CLIP %.1f" % t, 60, (120, 200, 255))


def bow(d, t):
    r = 40 + t * 120
    d.ellipse([W / 2 - r, H / 2 - r, W / 2 + r, H / 2 + r], outline=(255, 210, 60), width=14)
    words(d, W / 2, H / 2, "GOOD NIGHT %.1f" % t, 70, (255, 255, 255))


def tile(path, text, fill, ink, size=(300, 300)):
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([6, 6, size[0] - 7, size[1] - 7], 30, fill=fill, outline=ink, width=8)
    words(d, size[0] / 2, size[1] / 2, text, 46, ink)
    im.save(path)


def main(out):
    os.makedirs(out, exist_ok=True)
    at = lambda n: os.path.join(out, n)    # noqa: E731
    clip(at("encore.webm"), 5, bars)
    clip(at("goodnight.webm"), 3, bow)
    tile(at("badge.png"), "x1", (40, 20, 60, 235), (255, 210, 60))
    board = Image.new("RGB", (W, H), (16, 20, 44))
    words(ImageDraw.Draw(board), W / 2, 90, "ROAD TO THE ENCORE", 56, (255, 210, 60))
    board.save(at("board.png"))
    lines = []
    for i, (name, mode) in enumerate(PANES):
        tile(at("pane%d.png" % i), name, (30, 130, 60, 255), (255, 255, 255))
        tile(at("pane%d_off.png" % i), name, (40, 40, 48, 255), (110, 110, 120))
        lines.append("progress = %s pane%d.png pane%d_off.png %d 38 20 36" % (mode, i, i, 6 + i * 23))
    put = lambda n, s: open(at(n), "w", encoding="utf-8", newline="\n").write(s)    # noqa: E731
    put("title.cfg", "game = GunsNRoses\ningame_state = 5\n")
    put("1_encore.mode", "name = ENCORE\ntitle = ENCORE\ngame_type = ENCORE NIGHT\nstart = switch_target_jam\n"
        "shots = switch_orbit_right_hi\npoints = 750000\nseconds = 12\npanel = bottom\nvideo = encore.webm\n"
        "picture = badge.png\npicture_at = 78 6 16 28\nvideo_end = goodnight.webm\n")
    put("2_tour.mode", "name = WORLD TOUR\ntitle = WORLD TOUR\ngame_type = WORLD TOUR\nstart_all = %s\n" % " ".join(m for _n, m in PANES)
        + "\n".join(lines) + "\nprogress_picture = board.png\nprogress_seconds = 5\nshots = switch_orbit_right_hi\n"
        "points = 1000000\nseconds = 20\n")
    put("3_riff.mode", "name = RIFF OFF\ntitle = RIFF OFF\ngame_type = RIFF OFF\nshots = switch_orbit_right_hi\npoints = 5000\n"
        "seconds = 15\n")

if __name__ == "__main__":
    main(sys.argv[1])
