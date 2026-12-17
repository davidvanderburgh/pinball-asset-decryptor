"""PAD-2142 emulator proof: a Spike 3 card's co-op character videos and awards ceremony video, streamed as film files
(coop.cfg `drawn_video`, the runtime's streamed films), played inside a real game on the rig.

    python scripts/proof_pad2142_rig.py stage <out dir> <card .raw>

`stage` makes a scratch project of the card with co-op play on, three characters (SAVER, GUARD, LOADER) with the pick
on, SAVER and LOADER given 40 s test videos (1280x720, a big frame counter drawn on) and a ceremony video the same
way; then the files Try it puts on the rig for that card (spike3_modes.plan with real_card=False, from the card's own
game program), every planned file but mode.so and the music program in <out>/files. The rig side is
C:/tmp/PAD-2142/rig/run.sh (as root in WSL): it boots the card with those files and the 64-bit runtime, and play.sh's
`teams` walk plays a two-player co-op game to its end.
"""

import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)

CHARS = [{"name": "SAVER", "ability": "longer_save"}, {"name": "GUARD", "ability": "action_save"},
         {"name": "LOADER", "ability": "addball"}]


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def test_video(path, ffmpeg, hue, label):
    """A 40 s 1280x720 test video: testsrc2 tinted by *hue*, a big frame counter and *label* drawn on."""
    font = "C\\:/Windows/Fonts/arialbd.ttf"
    vf = ("hue=h=%d,drawtext=fontfile='%s':text='%s %%{frame_num}':fontsize=120:fontcolor=white:box=1:"
          "boxcolor=black@0.7:x=(w-tw)/2:y=(h-th)/2" % (hue, font, label))
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25", "-t", "40",
                    "-vf", vf, "-pix_fmt", "yuv420p", "-c:v", "libx264", path], check=True)


def stage(out, card):
    from pinball_decryptor.plugins.stern import coop_play as CP
    from pinball_decryptor.plugins.stern import spike3_card, spike3_modes as S3M
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
    from pinball_decryptor.plugins.stern.spike3_music import PROGRAM_NAME
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("no ffmpeg")
    project = os.path.join(out, "proj")
    shutil.rmtree(project, ignore_errors=True)
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    vids = os.path.join(out, "vids")
    os.makedirs(vids, exist_ok=True)
    for name, hue, label in (("saver", 0, "SAVER"), ("loader", 120, "LOADER"), ("cer", 240, "CEREMONY")):
        p = os.path.join(vids, name + ".mp4")
        if not os.path.isfile(p):
            test_video(p, ffmpeg, hue, label)
    CP.save(project, True)
    CP.save_characters(project, {"pick": True, "bonus": True, "list": [dict(c) for c in CHARS]})
    CP.save_video(project, 0, os.path.join(vids, "saver.mp4"))
    CP.save_video(project, 2, os.path.join(vids, "loader.mp4"))
    CP.save_ceremony(project, os.path.join(vids, "cer.mp4"))
    work = os.path.join(out, "work")
    files = os.path.join(out, "files")
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(files, ignore_errors=True)
    vol = spike3_card.open_games(card)
    try:
        reader = Ext4Reader(vol, 0, vol.size)
        mplan = S3M.plan(project, reader, work, log=say, real_card=False, sound_ok=(True, ""))
        if mplan is None:
            raise SystemExit("the plan carried nothing")
        S3M.stage_try_it_sounds(reader, mplan, files)
        S3M.stage_try_it_scenes(mplan, files)
    finally:
        vol.close()
    os.makedirs(files, exist_ok=True)
    names = []
    for name, src, _mode in mplan.files():
        if name not in ("mode.so", PROGRAM_NAME):
            shutil.copyfile(src, os.path.join(files, name))
            names.append(name)
    for line in mplan.lines:
        say("plan:", line)
    say("files:", ", ".join("%s (%.1f MB)" % (n, os.path.getsize(os.path.join(files, n)) / 1e6) for n in sorted(names)))
    return 0


def main():
    if len(sys.argv) < 4 or sys.argv[1] != "stage":
        print(__doc__)
        return 2
    return stage(os.path.abspath(sys.argv[2]), sys.argv[3])


if __name__ == "__main__":
    sys.exit(main())
