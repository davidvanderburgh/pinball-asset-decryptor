"""PAD-2492's JJP proof card, from generated media only: a mode whose sounds follow the music mode with a clip after its end, a
mode that cuts the clip, a mode that lasts the ball with a full-screen clip after it.
proof_pad2492_jjp_stage.py <out dir> [gnr|wonka]"""
import os, shutil, sys
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools", "jjp_emu"))
sys.path.insert(0, os.path.join(REPO, "scripts"))
from proof_pad2492_stage import clip, tone
SW = {"wonka": ("Wonka", ["switch_target_bank_1", "switch_target_l_loop", "switch_target_bank_2", "switch_target_bank_3"]),
      "gnr": ("GunsNRoses", ["switch_target_jam", "switch_target_coma", "switch_target_bumpers", "switch_target_ramp_left_left"])}


def main(out, title="gnr"):
    game, (start, shot, cut, last) = SW[title]
    shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
    for n, fr, s in (("song1", (220, 277, 330, 277), 4), ("song2", (440, 554, 659, 554), 4), ("shot1", (880,), .3), ("shot2", (1320, 1760), .4),
                     ("go1", (330, 440), .6), ("go2", (660, 880), .6), ("done", (523, 659, 784), .8)):
        tone(os.path.join(out, n + ".wav"), fr, s)
    clip(os.path.join(out, "after.mp4"), "AFTER CLIP", (150, 20, 20))
    clip(os.path.join(out, "drained.mp4"), "DRAINED", (20, 30, 150))

    def put(name, text):
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    put("title.cfg", "game = %s\ningame_state = 5\n" % game)
    put("sounds.cfg", "modes\t2\tFIRST|SECOND\n")
    put("1_sounds.mode", "name = SOUNDS\ntitle = SOUNDS\nstart = %s\nshots = %s\npoints = 1000\nseconds = 12\nsound_start = go1.wav\n"
        "sound_shot = shot1.wav\nsound_end = done.wav\nmusic = song1.wav\nsound_by_mode = 2 sound_start go2.wav\n"
        "sound_by_mode = 2 sound_shot shot2.wav\nsound_by_mode = 2 music song2.wav\nvideo_end = after.mp4\nvideo_end_at = 20 15 60 60\n" % (start, shot))
    put("2_cut.mode", "name = CUTTER\ntitle = CUTTER\nstart = %s\nshots = %s\npoints = 1000\nseconds = 8\n" % (cut, shot))
    put("3_drain.mode", "name = DRAINER\ntitle = DRAINER\nstart = %s\nshots = %s\npoints = 1000\nseconds = 90\n"
        "video_end = drained.mp4\nvideo_end_at = 0 0 100 100\n" % (last, shot))
    import mkjjpmodes as JM
    bad = JM.check_modes(out)
    print(title, "check:", bad)


if __name__ == "__main__":
    main(*sys.argv[1:])
