"""PAD-2836: a mode folder of attract items with sounds, made by the app's own code, for proof_pad2836_jjp.sh.

    python scripts/proof_pad2836_media.py <scratch dir> [title label]

Test clips (a flash and a tune of its own each) are drawn by ffmpeg, then brought in and given sounds the way the
Attract tab does it: own track, own track cut short, a picked sound as FLAC (a Mac's ffmpeg with no Vorbis), a silent
clip, and a .mov the app converts.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor.core import audio  # noqa: E402

scratch = os.path.abspath(sys.argv[1])
label = sys.argv[2] if len(sys.argv) > 2 else "Godfather-v02.03"
os.environ["PAD_JJP_MODES_DIR"] = os.path.join(scratch, "modes")
src = os.path.join(scratch, "src")
os.makedirs(src, exist_ok=True)
FF = audio.find_ffmpeg()


def clip(name, seconds, tune, color):
    """Moving test picture, and a tune no other clip has: a note a quarter second, off a fixed list."""
    out = os.path.join(src, name)
    expr = "0.5*sin(2*PI*t*(%d+%d*mod(floor(t*4)*%d\\,11)))" % tune
    subprocess.run([FF, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=%d,drawbox=c=%s@0.6:t=40" % (seconds, color),
                    "-f", "lavfi", "-i", "aevalsrc='%s|%s':s=48000:d=%d" % (expr, expr, seconds),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", out], check=True)
    return out


from pinball_decryptor.plugins.jjp import custom_modes as CM, maker_attract as MA  # noqa: E402

folder = CM.title_dir(label, seed=False)
os.makedirs(folder, exist_ok=True)
for n in os.listdir(folder):
    os.remove(os.path.join(folder, n))
files = [clip("party.mp4", 20, (300, 47, 3), "red"), clip("long.mp4", 60, (420, 61, 5), "green"),
         clip("quiet.mp4", 5, (900, 90, 7), "blue"), clip("holiday.mov", 9, (250, 33, 4), "yellow")]
subprocess.run([FF, "-hide_banner", "-loglevel", "error", "-y", "-i", files[0], "-frames:v", "1",
                os.path.join(src, "photo.png")], check=True)
items = []
for f in (files[0], files[1], os.path.join(src, "photo.png"), files[2], files[3]):
    it, why = MA.bring_in(CM, label, f)
    assert it, why
    items.append(it)
items[1]["seconds"] = 8
for n in (0, 1, 4):
    items[n]["sound_file"], why = MA.make_own(CM, label, items[n]["file"], MA.own_seconds(CM, items, items[n]["file"]))
    assert items[n]["sound_file"], why
real, audio._writes_ogg = audio._writes_ogg, lambda _x: False
items[2]["sound_file"], why = MA.make_picked(CM, label, files[3])
audio._writes_ogg = real
assert items[2]["sound_file"], why
MA.write(CM, label, items, every=12)
print(open(os.path.join(folder, "title.cfg"), encoding="utf-8").read())
print(MA.read(CM, label)["items"])
print(CM.mk().check_modes(folder)[1])
for n in sorted(os.listdir(folder)):
    print(n, os.path.getsize(os.path.join(folder, n)))
