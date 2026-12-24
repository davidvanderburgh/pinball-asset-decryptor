"""PAD-2358 rig proof overlays, from generated media only: two music modes, sounds in turn, a shot sound, flipper sounds
in attract, attract items (picture, words, clip), random clips and light shows; and a second overlay with a jukebox.
proof_pad2358_stage.py <labyrinth|dune|winchester|houdini|tbl|rm> <out dir>   (the app's Python on Windows)"""
import io, math, os, shutil, struct, subprocess, sys, wave
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (("tools", "proc_modes"), ("tools", "bof_emu", "modes"), ("tools", "spooky_emu", "modes"), ()):
    sys.path.insert(0, os.path.join(REPO, *p))
M = "assets/sounds/music/"
TBL = ["remake_%s_%s" % (n, p) for n in ("oyecomova", "justdroppedin", "hotelcalifornia", "lookin", "runthrough")
       for p in ("intro", "loop")] + ["remake_oyecomova_skillshot"]    # the songs a ball plays, one after another
T = {   # port, songs swapped (song a light show follows first), sounds in turn, shot switch, clips swapped
    "labyrinth": ("bof", "labyrinth-2026.01.30", [M + "main_gameplay_dpp_remaster_01.wav"],
                  ["assets/sounds/sfx/spinner/spinner_fart_0%da.wav" % i for i in range(1, 6)], "inlane_left",
                  ["assets/videos/%s.ogv" % n for n in ("attract_background_front_walls", "attract_background_view_of_castle",
                                                        "attract_background_garden_view_of_castle",
                                                        "attract/bof_logo_v9_PR422_48khz", "shooter_lane_idle/goblins_waiting",
                                                        "ball_start/player_1_ball_start")]),
    "dune": ("bof", "dune-2026.11.10", [M + "Palms_of_Arrakis_5.22.25a.wav", M + "Palms_at_Night_6_3_25_LOOP.wav"],
             ["assets/sounds/sfx/inlanes/bof_dune_inlane resourceslit_01.wav"], "inlane_left",
             ["assets/videos/attract/%s.ogv" % n for n in ("attract_press_start_2", "attract_spice_1", "desert_wide_dolly",
                                                           "bof_logo_v9_PR422_48khz")]),
    "winchester": ("bof", "winchester-2026.04.29", [M + "BOF_G3_Music_%s.wav" % n for n in (      # audio.gd's Springfield_133BPM_04 is a name left over: no such file
        "Main Game_Springfield_06_133BPM_Start", "Main Game_Springfield_06_133BPM_Loop", "Springfield Intro_133BPM_02")],
                   [], "inlane_left", []),
    "houdini": ("ap", "houdini-21.10.25", [M + "MU_Gen_P%d.wav" % i for i in range(1, 5)] + [M + "Gen_P1.wav"],
                ["assets/sounds/fx/Gen_Spinner.wav", "assets/sounds/fx/spinner_tick.wav"], "leftInlane", []),
    "tbl": ("dp", "big_lebowski-1.15", ["assets/music/%s/%s.wav" % (n, n) for n in TBL],
            ["assets/sound/%s/%s.wav" % (n, n) for n in ("switch_spinner", "switch_inlane_left")], "leftInlane",
            ["assets/sequences/%s/%s.cdmd" % (n, n) for n in ("attract_freeplay", "attract_tbllogo", "attract_dplogo",
                                                              "attract_bowlingslomo", "general_ballsaved")]),
    "rm": ("spk", "rick_and_morty-2022.09.02", ["assets/sound/music/hhp_incidental_%s.wav" % n for n in (
               "main_loop1", "main_loop1_glitched", "main_loop1_intense", "shooter_loop1")], [], "leftInlane", []),
}


def write(path, text):
    with io.open(path, "w", newline="\n", encoding="utf-8") as f:
        f.write(text)


def tone(path, hz, secs):
    with wave.open(path, "wb") as w:
        w.setparams((2, 2, 44100, 0, "NONE", ""))
        w.writeframes(b"".join(struct.pack("<hh", *(2 * (int(9000 * math.sin(2 * math.pi * hz * i / 44100)),)))
                               for i in range(int(44100 * secs))))


def clip(path, secs, colour, words, ffmpeg="ffmpeg"):
    """A moving clip: a ball rolling across a coloured card."""
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype("arialbd.ttf", 64)
    fps, w, h = 30, 960, 540
    p = subprocess.Popen([ffmpeg, "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (w, h),
                          "-r", str(fps), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", path], stdin=subprocess.PIPE)
    n = int(secs * fps)
    for i in range(n):
        im = Image.new("RGB", (w, h), colour)
        d = ImageDraw.Draw(im)
        d.text((w // 2, 150), words, font=font, fill="white", anchor="mm")
        x = int(60 + (w - 120) * i / max(1, n - 1))
        d.ellipse((x - 45, 330, x + 45, 420), fill=(210, 210, 220), outline="white", width=4)
        d.rectangle((0, 425, w, 435), fill="white")
        p.stdin.write(im.tobytes())
    p.stdin.close()
    if p.wait():
        raise SystemExit("ffmpeg")


def main(title, out):
    from PIL import Image, ImageDraw, ImageFont
    from pinball_decryptor.core.video import theora_args
    from pinball_decryptor.plugins import maker_lights as ML
    from pinball_decryptor.plugins.dp import cdmd
    kind, label, songs, turns, sw, clips = T[title]
    mk = __import__({"bof": "mkbofmodes", "spk": "mkspkmodes"}.get(kind, "mkprocmodes"))
    port = mk.load_port(label)
    shutil.rmtree(out, ignore_errors=True)
    md = os.path.join(out, "modes")
    snd = os.path.join(md, "sounds")
    os.makedirs(snd)
    for n, hz, secs in (("song2", 220, 20), ("turn1", 660, .4), ("turn2", 880, .4), ("shot", 520, .6), ("flip1", 990, .5),
                        ("flip2", 1200, .5), ("juke1", 300, 8), ("juke2", 350, 8), ("juke3", 400, 8)):
        tone(os.path.join(snd, n + ".wav"), hz, secs)
    im = Image.new("RGB", (1280, 720), (20, 60, 120))
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype("arialbd.ttf", 90)
    d.rectangle((30, 30, 1250, 690), outline="gold", width=12)
    d.text((640, 300), "LEAGUE NIGHT", font=f, fill="white", anchor="mm")
    d.text((640, 440), "TUESDAY 7 PM", font=f, fill="gold", anchor="mm")
    im.save(os.path.join(md, "league.png"))
    src = os.path.join(out, "roll.mp4")
    clip(src, 6, (120, 30, 60), "MY ATTRACT CLIP")
    have = "clip"

    def convert(s, dst, frames=None):
        if kind == "dp":
            why = cdmd.attract_clip(s, dst)
        else:
            v = ["-c:v", "libtheora", "-q:v", "7", "-pix_fmt", "yuv420p"]
            why = subprocess.call(["ffmpeg", "-loglevel", "error", "-y", "-i", s] + v + theora_args("ffmpeg", v) + ["-an", dst])
        if why:
            raise SystemExit("clip: %s" % why)
    if kind in ("ap", "spk"):
        from pinball_decryptor.plugins.jjp import maker_attract as MA
        ex = mk.attract_exts(port) if hasattr(mk, "attract_exts") else {}
        have = "mp4"
        shutil.copy(src, os.path.join(md, "roll.mp4"))
        print("attract formats", ex, MA.__name__)
    else:
        have = "cdmd" if kind == "dp" else "ogv"
        convert(src, os.path.join(md, "roll." + have))
    write(os.path.join(md, "title.cfg"),
          "game = %s\nattract_every = 20\nattract_item = league.png 6\nattract_item = text 6 HIGH SCORE CONTEST|ASK AT THE BAR\n"
          "attract_item = roll.%s\n" % (port.get("game", label), have))
    rows = ["modes\t2\tStock Songs|My Songs"]
    rows += ["set\t2\t%s\tsong2.wav" % s for s in songs]
    rows += ["turn\t%s\tturn1.wav\tturn2.wav" % s for s in turns]
    rows += ["shot\t%s\tshot.wav\t" % sw, "attract\tflip1.wav", "attract\tflip2.wav", "agap\t2"]
    write(os.path.join(md, "sounds.cfg"), "\n".join(rows) + "\n")
    if clips:
        cd = os.path.join(md, "clips")
        os.makedirs(cd)
        e = "cdmd" if kind == "dp" else "ogv"
        for n, c in (("alt1", (20, 110, 40)), ("alt2", (150, 90, 0))):
            clip(os.path.join(out, n + ".mp4"), 4, c, "RANDOM CLIP " + n[-1])
            convert(os.path.join(out, n + ".mp4"), os.path.join(cd, "%s.%s" % (n, e)))
        write(os.path.join(md, "clips.cfg"), "".join("%s\talt1.%s\talt2.%s\n" % (c, e, e) for c in clips))
    if kind == "bof":
        lights = ML.layout(port.get("lamps"))
        st = lambda fx, a, b: dict(fx=fx, ms=2000, a=a, b=b, rate=0, blend=0)
        ML.save(md, lights, [{"name": "Red then blue", "loop": True, "song": ML.song_key(s), "blades": [],
                              "speakers": [st("solid", "#ff0000", "#000000"), st("sweep_up", "#0000ff", "#00ff00")]}
                             for s in songs])
        print("lights", len(lights))
    # the second overlay: a jukebox on the main song, the rest the same
    md2 = os.path.join(out, "juke", "modes")
    shutil.copytree(md, md2)
    rows2 = rows + ["jpool\t0\t" + "\t".join(songs)] + ["jsong\t0\t%d\tjuke%d.wav" % (w, i) for i, w in ((1, 3), (2, 2), (3, 1))]
    write(os.path.join(md2, "sounds.cfg"), "\n".join(rows2) + "\n")
    bad = 0
    for m in (md, md2):
        for p in (mk.check if hasattr(mk, "check") else mk.check_modes)(m, port)[1]:
            bad = 1
            print("PROBLEM", p)
        if not bad and kind != "dp":
            mk.stage(m, os.path.join(os.path.dirname(m), "pad"), port)
    print(title, "problems" if bad else "ok")
    return bad


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
