"""PAD-2784 proof, the cards: three Godzilla LE 1.17 builds from one stock image, each the one before it and a bit more.

    python scripts/proof_pad2784_build.py <work> <stock.raw> <full extract of it> <n>

1: one sound and one clip replaced (the machine as an earlier Send left it).  2: one more clip and one more sound of the
same size (the Send that goes in beside the game).  3: one line of a scene's text as well (the Send that restarts it).
Saved in <work>: b<n>.raw with its build record, b<n>.log, new_sound.wav, new_clip.mp4."""
import math
import os
import shutil
import struct
import subprocess
import sys
import time
import wave

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
CLIPS = ("monster_zero_lock1.mp4", "fighter_award2.mp4")
SOUNDS = (1079, 1038)
LINE = "JACKPOT MULTIPLIER INCREASED!"


def tune(like, out, notes):
    """A tune as long as the sound *like*: nothing in the game sounds like it, so it can be found in a recording."""
    with wave.open(like) as w:
        par, n = w.getparams(), w.getnframes()
    step, data = par.framerate // 5, bytearray()
    for i in range(n):
        f = notes[(i // step) % len(notes)]
        edge = min(1.0, (i % step) / 400.0, (step - i % step) / 400.0)
        data += struct.pack("<h", int(15000 * edge * math.sin(2 * math.pi * f * i / par.framerate))) * par.nchannels
    with wave.open(out, "wb") as w:
        w.setnchannels(par.nchannels)
        w.setsampwidth(2)
        w.setframerate(par.framerate)
        w.writeframes(bytes(data))


def clip(like, out, words, colour):
    size = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                           "-of", "csv=p=0:s=x", like], capture_output=True, text=True).stdout.strip().split("\n")[0]
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", like, "-vf",
                    "drawbox=c=%s@0.85:t=fill,drawtext=fontfile='C\\:/Windows/Fonts/arialbd.ttf':text='%s':fontsize=h/5:fontcolor=white:x=(w-tw)/2:y=(h-th)/2,"
                    "drawtext=fontfile='C\\:/Windows/Fonts/arialbd.ttf':text='%%{n}':fontsize=h/12:fontcolor=white:x=40:y=40" % (colour, words),
                    "-an", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", out], check=True)
    print(like, size)


def main():
    work, stock, ext, n = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import engine
    proj = os.path.join(work, "proj%d" % n)
    os.makedirs(os.path.join(proj, "audio"))
    os.makedirs(os.path.join(proj, "video"))
    write_extract_source(proj, stock)
    k = min(n, 2)
    for i in range(k):
        name = [f for f in os.listdir(os.path.join(ext, "audio")) if f.startswith("idx%04d" % SOUNDS[i])][0]
        tune(os.path.join(ext, "audio", name), os.path.join(proj, "audio", "idx%04d.wav" % SOUNDS[i]),
             [(523, 659, 784), (880, 1175, 988, 1319, 740)][i])
        clip(os.path.join(ext, "video", CLIPS[i]), os.path.join(proj, "video", CLIPS[i]),
             ("EARLIER SEND", "NEW CLIP")[i], ("darkblue", "darkred")[i])
    with open(os.path.join(ext, "video", "manifest.txt"), encoding="utf-8") as f:
        rows = [line for line in f if line.split("\t")[0] in CLIPS[:k]]
    with open(os.path.join(proj, "video", "manifest.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.writelines(rows)
    if n == 2:
        shutil.copy(os.path.join(proj, "audio", "idx%04d.wav" % SOUNDS[1]), os.path.join(work, "new_sound.wav"))
        shutil.copy(os.path.join(proj, "video", CLIPS[1]), os.path.join(work, "new_clip.mp4"))
    if n == 3:
        os.makedirs(os.path.join(proj, "text"))
        src = os.path.join(os.path.dirname(ext), "txt", "text", "strings.tsv")
        with open(src, encoding="utf-8") as f, \
                open(os.path.join(proj, "text", "strings.tsv"), "w", encoding="utf-8", newline="\n") as g:
            for line in f:
                c = line.rstrip("\n").split("\t")
                if line.startswith("#"):
                    g.write(line)
                elif len(c) > 1 and c[1] == LINE and "scene.radium" in c[0]:
                    g.write("\t".join([c[0], c[1], "PAD-2784 JACKPOT"] + c[3:]) + "\n")
    out, t = os.path.join(work, "b%d.raw" % n), time.time()
    with open(os.path.join(work, "b%d.log" % n), "w", encoding="utf-8") as lf:
        def log(text, *_a, **_k):
            lf.write("%5.0f %s\n" % (time.time() - t, text))
            lf.flush()
        log("DONE %r" % (engine.write_image(stock, proj, out, log=log, update=False),))


if __name__ == "__main__":
    main()
