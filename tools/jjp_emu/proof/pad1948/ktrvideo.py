#!/usr/bin/env python3
"""ktrvideo.py - record.sh's last step (PAD-1948): the screen, the sound and a strip of the
lamps and coils, cut to the mode and put together as one MP4.

    ktrvideo.py --rec <record.sh's folder> [--map <preview name map>] --out kiss_the_ring.mp4

The folder holds screen.mkv (ffmpeg's take of the hidden screen) and video_start (when it
began), sound.txt and sound.<n>.wav (jjpaudiocap.py --wav: a line per 100 ms piece),
jjpmodes.log (the runtime's log, JJP_MODS_TRACE_LAMPS=1) and clock_offset (the log's clock
to the time of day).  The strip shows what the mode's CODE asked for: `lamp <name> <rrggbb>`
and `lamp <name> off` lines, and the coil pulses the runtime really fired (`PULSE <coil>`).
With --map the names are the game's the mode was written for (the preview swaps them).
"""
import argparse
import os
import re
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1360, 132, 20
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
# the strip: (heading, [(label, lamp or coil name)])
GROUPS = [
    ("THE ROOM", [("GI", "ls_gi"), ("RAIL L", "ls_hotrail_l"), ("RAIL R", "ls_hotrail_r"), ("FLASH L", "ls_l_flasher_rgb"),
                  ("FLASH R", "ls_r_flasher_rgb"), ("BACK", "ls_backpanel"), ("FOUNT 1", "ls_fountain_ring_1"),
                  ("FOUNT 2", "ls_fountain_ring_2"), ("FOUNT 3", "ls_fountain_ring_3"), ("WINDOW", "ls_window")]),
    ("THE SHOTS", [("L RAMP", "ls_l_ramp_arrows"), ("LOOP", "lp_upper_loop_arrow_1_1"), ("L ORBIT", "ls_l_orbit_arrows"),
                   ("R ORBIT", "ls_r_orbit_arrows"), ("SCOOP", "lp_scoop_arrow_1_1"), ("THE DON", "ls_bad_guy_shoot_me"),
                   ("THE RING", "ls_scoop_shoot_me")]),
    ("THE FAMILIES", [("TATTAGLIA", "ls_tattaglia_shield_bad_guys"), ("CUNEO", "ls_cuneo_shield_bad_guys"),
                      ("STRACCI", "ls_stracci_shield_bad_guys"), ("BARZINI", "ls_barzini_shield_bad_guys")]),
    ("COILS", [("SHAKER", "coil_motor_shaker"), ("KNOCKER", "coil_knocker_1"), ("TOPPER", "coil_flash_bulb_topper")]),
]
COIL_SHOWN_MS = 280          # a pulse is tens of ms: shown long enough to see
LINE = re.compile(r"^\[jjpmodes\s+([0-9.]+)\]\s+(.*)$")


def read_map(path):
    """the game's name -> the stand-in's, from a preview map (`name = name  # note`)."""
    out = {}
    if path and os.path.isfile(path):
        for line in open(path, encoding="utf-8", errors="replace"):
            line = line.split("#", 1)[0]
            if "=" in line and not line.lstrip().startswith("mode:"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def read_log(path):
    """[(seconds, text)] of the runtime's log."""
    out = []
    for line in open(path, encoding="utf-8", errors="replace"):
        m = LINE.match(line.rstrip("\n"))
        if m:
            out.append((float(m.group(1)), m.group(2)))
    return out


def events(log, names):
    """(lamp events [(t, name, rgb or None)], coil events [(t, name)]) for the names of the strip."""
    lamps, coils = [], []
    for t, text in log:
        m = re.search(r"code: lamp (\S+) (off|[0-9a-f]{6})$", text)
        if m and m.group(1) in names:
            lamps.append((t, m.group(1), None if m.group(2) == "off" else int(m.group(2), 16)))
            continue
        m = re.search(r"PULSE (\S+) \d+ ms", text)
        if m and m.group(1) in names:
            coils.append((t, m.group(1)))
    return lamps, coils


def window(log):
    """The piece worth showing: from a moment before the attract menu to the mode's stage gone."""
    t0 = next((t for t, x in log if "game type menu OPEN" in x), None)
    if t0 is None:
        t0 = next((t for t, x in log if "STARTED" in x), log[0][0])
    t1 = next((t for t, x in reversed(log) if "its stage is off the screen" in x), log[-1][0])
    return t0 - 2.5, t1 + 1.5


def sound_at(rec, when):
    """(wav, seconds into it) for the time of day `when`, from sound.txt; (None, 0) without sound."""
    path, wav, k, best = os.path.join(rec, "sound.txt"), None, 0, (None, 0.0)
    if not os.path.isfile(path):
        return best
    for line in open(path):
        if line.startswith("# wav "):
            wav, k = line[6:].strip(), 0
        elif line.startswith("# stream"):
            wav, k = None, 0
        elif wav and not line.startswith("#"):
            if float(line.split()[0]) >= when:
                return wav, k / 10.0
            k += 1
    return best


def gain(wav, ss, secs):
    """dB to add so the piece's loudest moment sits just under full scale: the rig's game plays
    quietly (its volume setting), and one gain for the whole piece keeps its louds and softs."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-ss", "%.3f" % ss, "-t", "%.3f" % secs, "-i", wav,
                        "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True)
    m = re.search(r"max_volume: (-?[0-9.]+) dB", r.stderr)
    return max(0.0, min(40.0, -1.5 - float(m.group(1)))) if m else 0.0


def draw_strip(layout, fonts):
    """The strip with every lamp dark: (image, {name: box})."""
    img = Image.new("RGB", (W, H), (14, 12, 10))
    d = ImageDraw.Draw(img)
    gap, pad = 14, 10
    # a cell is as wide as its group's longest label needs, the rest shared out evenly
    need = [max(d.textlength(label, font=fonts[1]) for label, _n in items) + 10 for _h, items in layout]
    spare = (W - 2 * pad - gap * (len(layout) - 1) - sum(n * len(g[1]) for n, g in zip(need, layout))) / sum(len(g[1]) for g in layout)
    x, boxes = pad, {}
    for (head, items), cell in zip(layout, need):
        cell += spare
        d.text((x + 2, 6), head, font=fonts[0], fill=(214, 180, 110))
        d.line((x, 26, x + cell * len(items) - 6, 26), fill=(90, 74, 44), width=1)
        for label, name in items:
            boxes[name] = (int(x + 3), 34, int(x + cell - 5), 96)
            d.rounded_rectangle(boxes[name], 7, fill=(26, 24, 22), outline=(70, 64, 56))
            tw = d.textlength(label, font=fonts[1])
            d.text((x + (cell - 2 - tw) / 2, 104), label, font=fonts[1], fill=(170, 162, 150))
            x += cell
        x += gap
    return img, boxes


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rec", required=True)
    ap.add_argument("--map")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    log = read_log(os.path.join(a.rec, "jjpmodes.log"))
    if not log:
        print("ktrvideo: no runtime log in %s" % a.rec, file=sys.stderr)
        return 2
    swap = read_map(a.map)
    ran_as = {swap.get(name, name): name for _h, items in GROUPS for _l, name in items}   # the run's name -> ours
    lamps, coils = events(log, ran_as)
    t0, t1 = window(log)
    offset = float(open(os.path.join(a.rec, "clock_offset")).read())
    vstart = float(open(os.path.join(a.rec, "video_start")).read())
    wav, wav_ss = sound_at(a.rec, t0 + offset)
    fonts = (ImageFont.truetype(FONT, 15), ImageFont.truetype(FONT, 10))
    base, boxes = draw_strip(GROUPS, fonts)
    cmd = ["ffmpeg", "-loglevel", "error", "-y", "-ss", "%.3f" % max(0.0, t0 + offset - vstart), "-t", "%.3f" % (t1 - t0),
           "-i", os.path.join(a.rec, "screen.mkv"),
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (W, H), "-r", str(FPS), "-i", "pipe:0"]
    if wav:
        cmd += ["-ss", "%.3f" % wav_ss, "-t", "%.3f" % (t1 - t0), "-i", wav]
    cmd += ["-filter_complex", "[0:v]fps=30,scale=%d:-2[a];[1:v]fps=30[b];[a][b]vstack[v]" % W, "-map", "[v]"]
    if wav:
        cmd += ["-map", "2:a", "-af", "volume=%.1fdB" % gain(wav, wav_ss, t1 - t0), "-c:a", "aac", "-b:a", "160k"]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p", "-movflags", "+faststart", a.out]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    state, fired, li, ci = {}, {}, 0, 0
    for f in range(int((t1 - t0) * FPS)):
        t = t0 + f / FPS
        while li < len(lamps) and lamps[li][0] <= t:
            state[ran_as[lamps[li][1]]] = lamps[li][2]
            li += 1
        while ci < len(coils) and coils[ci][0] <= t:
            fired[ran_as[coils[ci][1]]] = coils[ci][0]
            ci += 1
        img = base.copy()
        d = ImageDraw.Draw(img)
        for name, box in boxes.items():
            rgb = state.get(name)
            if name.startswith("coil_"):
                rgb = 0xffffff if name in fired and (t - fired[name]) * 1000 < COIL_SHOWN_MS else None
            if rgb:
                d.rounded_rectangle(box, 7, fill=((rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255), outline=(240, 236, 226))
        ff.stdin.write(img.tobytes())
    ff.stdin.close()
    rc = ff.wait()
    print("ktrvideo: %s, %.1f s, %d lamp change(s), %d coil pulse(s), sound %s" % (
        a.out, t1 - t0, len(lamps), len(coils), "from %s at %.1f s" % (os.path.basename(wav), wav_ss) if wav else "NONE"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
