"""proof_pbmodes_keys.py <port label> <out dir> - the mode folder and padmodes.cfg of PAD-2034's rig proof: three modes
on one PB title using all 20 keys the runtime learned, read off the title's port (its switches, lamps, hold coils,
fonts and game modes). proof_pbmodes_keys.sh plays them in the emulator.

  AFTER  starts when the game's own skill shot ends (start_after), runs 6 s.
  BALLS  starts on switch A: lamps green and solid, a coil held 2.5 s from the start, its own music and start sound
         (on the speech channel), a picture and a looping video, its own fonts, a 15 s ball save; switch B serves a
         3-ball multiball with an 6 s save (multiball_on), switch C adds one ball (add_ball). It ends with one ball left.
  INNER  inside BALLS, on switch D: red lamps flashing 4 a second; ends when BALLS ends.
  SAVE   on switch B once BALLS is over: a 20 s ball save that ends with the mode, 5 s on.

<out dir>/modes holds the mode files and media (made with ffmpeg: a tone, a click, a test card and a test video),
<out dir>/vm the padmodes.cfg and media the emulator reads (PADVM_DIR). Prints the switch numbers the script taps.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mkpbmodes as M  # noqa: E402

SKIP = re.compile(r"trough|shooter|drain|outlane|jam|tilt|coin|start|launch|button|flipper|eos|door|slam|enter|escape|"
                  r"up$|down$|vuk|scoop|eject|lock|opto|micro|tongue|tilt", re.I)
LIKE = re.compile(r"target|lane|orbit|ramp|spinner|standup|bumper|pop|captive", re.I)


def picks(port):
    sw = [n for n in port["switches"] if LIKE.search(n) and not SKIP.search(n)]
    lamps = [n for n in port["lamps"] if not re.search(r"gi|flash|start|shoot_again|backbox|backboard|cabinet|coin", n, re.I)]
    skill = next((g for g in sorted(port["game_modes"]) if re.match(r"skill_?shot$|skill$", g)), None)
    return sw[:4], lamps[2:5], skill


def media(d):
    ff = ["wsl", "-d", "Ubuntu", "--", "ffmpeg", "-loglevel", "error", "-y"]
    w = "/mnt/" + d[0].lower() + d[2:].replace("\\", "/")
    jobs = [["-f", "lavfi", "-i", "sine=frequency=330:duration=6", "-c:a", "libvorbis", w + "/tune.ogg"],
            ["-f", "lavfi", "-i", "sine=frequency=1200:duration=0.4", w + "/hit.wav"],
            ["-f", "lavfi", "-i", "testsrc=size=320x240:rate=1", "-frames:v", "1", w + "/pic.png"],
            ["-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=4", "-pix_fmt", "yuv420p", "-c:v", "libx264",
             w + "/clip.mp4"]]
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    for j in jobs:
        subprocess.run(ff + j, check=True, env=env)


def main(label, out):
    port = M.ms() and __import__("json").load(open(os.path.join(HERE, "ports", label + ".json"), encoding="utf-8"))
    (a, b, c, dsw), lamps, skill = picks(port)
    md = os.path.join(out, "modes")
    os.makedirs(md, exist_ok=True)
    for f in os.listdir(md):
        os.remove(os.path.join(md, f))
    media(md)
    font = port["fonts"][0]
    hold = port["coil_holds"][0]
    with open(os.path.join(md, "title.cfg"), "w", encoding="utf-8", newline="\n") as f:
        f.write("game = %s\ncoil_holds = on\n" % port["game"])
    with open(os.path.join(md, "1_after.mode"), "w", encoding="utf-8", newline="\n") as f:
        f.write("name = after\ntitle = AFTER\nstart_after = %s\nseconds = 6\npoints = 1000\n" % (skill or "any"))
    with open(os.path.join(md, "2_balls.mode"), "w", encoding="utf-8", newline="\n") as f:
        f.write("name = balls\ntitle = BALLS\nstart = %s\nshots = %s\nseconds = 60\npoints = 5000\n"
                "multiball = 3 6\nmultiball_on = %s\nadd_ball = %s 1\nball_save = 15\n"
                "coil_hold = %s 2500 10\ncoil_hold_on = start\nlamps = %s\nlamp_color = 00ff00\nlamp_blink = 0\n"
                "music = tune.ogg\nsound_start = hit.wav\nsound_channel = speech\n"
                "picture = pic.png\npicture_at = 2 2 22 22\nvideo = clip.mp4\nvideo_at = 76 2 22 22\nvideo_loop = yes\n"
                "font_title = %s\nfont_value = %s\nfont_timer = %s\n"
                % (a, a, b, c, hold, " ".join(lamps[:2]), font, font, font))
    with open(os.path.join(md, "3_inner.mode"), "w", encoding="utf-8", newline="\n") as f:
        f.write("name = inner\ntitle = INNER\ninside = balls\nstart = %s\nseconds = 0\npoints = 100\n"
                "lamps = %s\nlamp_color = ff0000\nlamp_blink = 4\n" % (dsw, lamps[2]))
    with open(os.path.join(md, "4_save.mode"), "w", encoding="utf-8", newline="\n") as f:
        f.write("name = save\ntitle = SAVE\nstart = %s\nseconds = 5\npoints = 100\nball_save = 20\n" % b)
    modes, problems = M.check(md, port)
    if problems:
        print("\n".join(problems))
        return 1
    vm = os.path.join(out, "vm")
    if os.path.isdir(vm):
        for f in os.listdir(vm):
            os.remove(os.path.join(vm, f))
    M.build_cfg(md, port, vm)
    ids = port["switch_ids"]
    print("SW_A=%d SW_B=%d SW_C=%d SW_D=%d HOLD=%d SKILL=%s LAMPS='%s'" % (
        ids[a], ids[b], ids[c], ids[dsw], port["coil_ids"][hold], skill or "-",
        " ".join(str(port["lamp_ids"][n]) for n in lamps)))
    print("# %s=%s %s=%s %s=%s %s=%s hold %s lamps %s font %s" % ("A", a, "B", b, "C", c, "D", dsw, hold, lamps, font))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
