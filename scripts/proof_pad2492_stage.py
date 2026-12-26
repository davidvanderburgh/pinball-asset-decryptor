"""PAD-2492 rig proof overlays, from generated media only: a mode whose sounds follow the music mode and whose clip plays after
its end, a mode that cuts that clip short, a mode played to the ball's end, a start_all wizard; on American Pinball and Dutch
Pinball also a video mode a mode starts, and on The Big Lebowski a mode with a picture and a clip.
proof_pad2492_stage.py <title> <out dir>   writes <out>/<title>/{modes,pad,names.sh} (PAD-2367's names for the switches)"""
import math, os, re, shutil, struct, subprocess, sys, tempfile, wave
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "scripts"))
import proof_pad2367_stage as P                                               # its title table and small helpers
T = dict(P.T)
T.update({"bbq": ("mkprocmodes", "bbq-24.07.04", ("", "")), "hw": ("mkprocmodes", "hot_wheels-21.10.24", ("", ""))})


def tone(path, freqs, secs):
    n, rate = int(secs * 44100), 44100
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<hh", *([int(9000 * math.sin(2 * math.pi * freqs[i * len(freqs) // n] * i / rate))] * 2))
                               for i in range(n)))


def clip(path, words, colour, secs=6, size=(640, 360), fps=30):
    """A clip whose motion shows: a ball crossing, a bar filling, the words."""
    from PIL import Image, ImageDraw, ImageFont
    from pinball_decryptor.core.video_mode import sound as SND
    tmp = path + ".src.mp4"
    p = subprocess.Popen([SND._ffmpeg(), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % size, "-r", str(fps),
                          "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", tmp], stdin=subprocess.PIPE)
    f, n = ImageFont.truetype("arialbd.ttf", size[1] // 4), secs * fps
    for i in range(n):
        im = Image.new("RGB", size, colour); d = ImageDraw.Draw(im)
        d.rectangle((4, 4, size[0] - 5, size[1] - 5), outline="white", width=6)
        d.text((size[0] // 2, size[1] // 3), words, font=f, fill="white", anchor="mm")
        d.rectangle((30, size[1] - 60, 30 + (size[0] - 60) * i // n, size[1] - 34), fill="yellow")
        x = 40 + (size[0] - 80) * abs((i % 60) - 30) // 30
        d.ellipse((x - 26, size[1] - 150, x + 26, size[1] - 98), fill="white")
        p.stdin.write(im.tobytes())
    p.stdin.close(); p.wait()
    ext = os.path.splitext(path)[1]
    from pinball_decryptor.plugins.spooky import video_modes as SV
    if ext == ".mp4":
        os.replace(tmp, path); return
    ok = SV._cdmd(tmp, path, print) if ext == ".cdmd" else SV._webm(tmp, path, print, SV.CLIP_FORMATS["godot" if ext == ".ogv" else "unity"][1])
    os.remove(tmp)
    if not ok:
        raise SystemExit("no clip")


def main(title, out):
    maker, label, (one, two) = T[title]
    for d in (("tools", "proc_modes"), ("tools", "bof_emu", "modes"), ("tools", "pb_modes"), ("tools", "spooky_emu", "modes")):
        sys.path.insert(0, os.path.join(REPO, *d))
    out = os.path.join(out, title)
    shutil.rmtree(out, ignore_errors=True)
    md = os.path.join(out, "modes"); os.makedirs(md)
    root = tempfile.mkdtemp(prefix="pad2492-")
    mk = __import__(maker)
    port = mk.load_port(label)
    names = [s if isinstance(s, str) else s["name"] for s in port["switches"]]
    taken = []
    for word in ("inlane", "spinner", "sling", "target", "standup", "orbit", "lane", "ramp"):
        taken += [n for n in names if word in n.lower() and n not in taken and "shooter" not in n.lower()
                  and "opto" not in n.lower() and "passive" not in n.lower()]
    if title == "predator":
        taken = ["left_inlane", "village_target_1", "raven_1", "raven_2", "raven_3"]
    shot, start, at, quiet, wiz = taken[:5]
    vid, hold = "", ""
    if title in ("houdini", "bbq", "hw", "tbl"):                              # the app's own new video mode, as the editor makes it
        from pinball_decryptor.plugins import proc_modes as PM
        from pinball_decryptor.plugins.spooky import video_modes as SV
        os.environ[PM.MAKERS["dp" if title == "tbl" else "ap"]["env"]] = root
        slug, fn = SV.new_video_mode(label, "Dash Proof", "chase")
        SV.build(label, slug, log=print)
        d = SV._cm(label).title_dir(label)
        for n in os.listdir(d):
            if os.path.isfile(os.path.join(d, n)) and (n.startswith(slug + ".") or n == fn):
                shutil.copyfile(os.path.join(d, n), os.path.join(md, "5_video.mode" if n == fn else n))
        vid, hold = slug, re.search(r"(?m)^start *= *(\S+)", open(os.path.join(md, "5_video.mode"), encoding="utf-8").read()).group(1)
    ext = {"mkbofmodes": "ogv", "mkpbmodes": "mp4", "mkprocmodes": "cdmd" if title == "tbl" else "mp4"}.get(maker) or \
        {"looney": "ogv", "rm": "mp4", "ac": "mp4"}.get(title, "webm")
    for n, fr, s in (("song1", (220, 277, 330, 277), 4), ("song2", (440, 554, 659, 554), 4), ("shot1", (880,), .3), ("shot2", (1320, 1760), .4),
                     ("go1", (330, 440), .6), ("go2", (660, 880), .6), ("done", (523, 659, 784), .8)):
        tone(os.path.join(md, n + ".wav"), fr, s)
    clip(os.path.join(md, "after." + ext), "AFTER CLIP", (150, 20, 20))
    clip(os.path.join(md, "drained." + ext), "DRAINED", (20, 30, 150))
    P.card(os.path.join(md, "pic.png"), (480, 270), (20, 120, 40), "PICTURE")
    out_keys = mk.ms().keys_not_here(port) if hasattr(mk, "ms") else mk.keys_not_here(port)

    def mode(name, lines):
        P.write(os.path.join(md, name), "".join(x + "\n" for x in lines if x.split(" = ")[0] not in out_keys))
    P.write(os.path.join(md, "title.cfg"), "game = %s\n" % port.get("game", label))
    P.write(os.path.join(md, "sounds.cfg"), "modes\t2\tFIRST|SECOND\n")
    by = ["sound_by_mode = 2 sound_start go2.wav", "sound_by_mode = 2 sound_shot shot2.wav", "sound_by_mode = 2 music song2.wav"]
    mode("1_sounds.mode", ["name = SOUNDS", "start = " + start, "shots = " + shot, "points = 1000", "seconds = 9", "sound_start = go1.wav",
                           "sound_shot = shot1.wav", "sound_end = done.wav", "music = song1.wav"] + by +
         ["video_end = after." + ext, "video_end_at = 20 15 60 60"])
    mode("2_cut.mode", ["name = CUTTER", "start = " + at, "shots = " + shot, "points = 1000", "seconds = 7"])
    mode("3_drain.mode", ["name = DRAINER", "start = " + quiet, "shots = " + shot, "points = 1000", "seconds = 0",
                          "video_end = drained." + ext, "video_end_at = 0 0 100 100"])
    if title == "tbl":
        mode("4_pic.mode", ["name = PICTURED", "start = " + wiz, "shots = " + shot, "points = 1000", "seconds = 12", "picture = pic.png",
                            "picture_at = 5 10 40 60", "video = after.cdmd", "video_at = 50 10 45 60", "video_loop = yes"])
    elif one:
        mode("4_wizard.mode", ["name = WIZARD", ("start_all = %s %s" if port.get("engine") == "proc" else "start_all = %s,%s") % (one, two),
                               "start_at = " + wiz, "start_once = game", "seconds = 10", "shots = " + shot, "points = 1000"])
    bad = (mk.check if hasattr(mk, "check") else mk.check_modes)(md, port)[1]
    for p in bad:
        print("PROBLEM", p)
    if not bad and title == "predator":
        os.environ["PAD_PB_MODES_DIR"] = os.path.join(out, "all")
        from pinball_decryptor.plugins.pb import custom_modes
        os.makedirs(custom_modes.title_dir(label), exist_ok=True)
        custom_modes.stage(label, os.path.join(out, "pad"), folder=md)
    elif not bad and title != "tbl":
        mk.stage(md, os.path.join(out, "pad"), port)
    ids = port.get("switch_ids") or {}
    P.write(os.path.join(out, "names.sh"), "VID=%s EXT=%s\n" % (vid, ext) + "".join("N_%s=%s I_%s=%s\n" % (k, v, k, ids.get(v, v)) for k, v in
            (("SHOT", shot), ("START", start), ("AT", at), ("QUIET", quiet), ("WIZ", wiz), ("HOLD", hold))))
    shutil.rmtree(root, ignore_errors=True)
    print(title, "problems" if bad else "ok", taken[:5], "hold", hold, "left out:", [k for k in ("video_end", "video_end_at", "sound_by_mode", "start_all") if k in out_keys])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
