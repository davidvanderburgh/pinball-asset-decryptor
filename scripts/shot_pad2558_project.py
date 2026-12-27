"""A made-up Stern project with themes that look clearly different, for scripts/shot_pad2558_motion.py: a picture, a
clip, a scene that shows the picture, and a video look for each theme.  Everything in it is drawn here."""
import json
import os
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
W, H = 640, 360
PIC, CLIP = "images/scene_textures/pic_20.png", "video/attract.mp4"
LOOKS = {"day": ((250, 196, 92), (226, 92, 70), (255, 244, 214), (70, 60, 110), "DAY"),
         "night": ((14, 20, 66), (54, 40, 128), (214, 228, 255), (8, 10, 30), "NIGHT"),
         "forest": ((20, 92, 70), (150, 190, 90), (250, 240, 150), (12, 46, 34), "FOREST")}


def draw(look, step=0):
    """A skyline under a sun or a moon; *step* moves the light, for the clip."""
    top, low, light, land, word = LOOKS[look]
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    for y in range(H):
        d.line([(0, y), (W, y)], fill=tuple(round(a + (b - a) * y / H) for a, b in zip(top, low)))
    x = 440 + step
    d.ellipse([x, 50, x + 100, 150], fill=light)
    for i, h in enumerate((90, 150, 70, 190, 120, 80, 160, 100, 60, 130)):
        d.rectangle([i * 64, H - h, i * 64 + 56, H], fill=land)
        for wy in range(H - h + 14, H - 8, 24):
            d.rectangle([i * 64 + 12, wy, i * 64 + 22, wy + 10], fill=light)
            d.rectangle([i * 64 + 34, wy, i * 64 + 44, wy + 10], fill=top)
    d.text((32, 30), word, fill=light, font=ImageFont.truetype("arialbd.ttf", 76))
    return im


def clip(look, path):
    work = Path(str(path) + ".frames")
    work.mkdir(parents=True)
    for i in range(60):
        draw(look, step=i - 30).save(work / ("%03d.png" % i))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", "20", "-i", str(work / "%03d.png"), "-pix_fmt", "yuv420p",
                    "-c:v", "libx264", "-crf", "16", str(path)], check=True)
    for f in work.iterdir():
        f.unlink()
    work.rmdir()


def scene():
    from tests import test_stern_scene_tree as T
    lib = [T.u32(3) + T.cls(1, "Bitmap") + T.u32(T.FLAG | 10) + T.bitmap(3, W, H, T.texture(20, W, H, bytes(W * H)))]
    kids = [T.node(50, "Skyline", [T.u32(1) + T.cls(1) + T.u32(10)], tracks=((1, T.mat(2.0, 40, 24)),))]
    root = T.sprite(2, "", 20, kids, labels=[("Start", 1), ("End", 20)])
    return (T.u8(1) + T.u64(1) + lib[0] + T.u64(0) + T.u32(1360) + T.u32(768) + T.fs(30.0) + T.fs(0.2, 0.2, 0.2, 1.0) + root)


def make(scratch):
    """The project's folder and the settings file that opens it."""
    from pinball_decryptor.core import checksums, colour_profile as cp
    from pinball_decryptor.plugins.stern import scene_variants as SV
    from tests.test_gui_scene_editor import _seed
    proj, other = Path(scratch) / "Skyline", Path(scratch) / "themes"
    proj.mkdir()
    other.mkdir()
    _seed(proj, scene())
    draw("day").convert("RGBA").save(proj / PIC)
    (proj / "video").mkdir()
    clip("day", proj / CLIP)
    checksums.generate_checksums(str(proj))
    p = str(proj)
    SV.set_themes_on(p, True)
    for n, look, prof in ((1, "day", cp.Profile(name="Warm", brightness=1.15, saturation=1.3, gain=(1.1, 1.0, 0.8))),
                          (2, "night", cp.Profile(name="Moonlight", brightness=0.75, saturation=0.5, gain=(0.7, 0.85, 1.2))),
                          (3, "forest", cp.Profile(name="Leaves", brightness=1.1, saturation=1.6, gain=(0.8, 1.2, 0.7)))):
        if n > 1:
            draw(look).convert("RGBA").save(other / (look + ".png"))
            clip(look, other / (look + ".mp4"))
            SV.add_set(p, look.capitalize())
            SV.set_picture(p, n, PIC, str(other / (look + ".png")))
            SV.set_clip(p, n, CLIP, str(other / (look + ".mp4")))
        cp.store_own_profile(p, "videos", SV.video_key(n), prof)
        SV.set_video_on(p, n, True)
    settings = {"disclaimer_accepted": True, "getting_started_at_launch": False, "last_manufacturer": "stern",
                "manufacturers": {"stern": {"extract_output": p, "write_assets": p}}}
    if os.environ.get("PAD_SHOT_THEME"):
        settings["theme"] = os.environ["PAD_SHOT_THEME"]
    path = os.path.join(scratch, "settings_in.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(settings, f)
    return path
