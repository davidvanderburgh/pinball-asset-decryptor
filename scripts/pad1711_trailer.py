"""PAD-1711: one short film of all four Godzilla showcase video modes, cut from scripts/pad1711_capture.py's films.

    python scripts/pad1711_trailer.py <films dir> [--each 4.5]
    python scripts/pad1711_trailer.py <films dir> --short <modes dir>     a ten-second cut, small enough to post

Takes a stretch from the middle of every phase of every mode (<films dir>/<mode>.mp4 and <mode>.run.json), look A's
two modes then look B's, and joins them with short fades into <films dir>/godzilla_video_modes.mp4.
"""
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pad1711_capture as CAP  # noqa: E402

ORDER = ["gz_tokyo_twilight", "gz_titan_clash", "gz_block_city", "gz_bay_run"]


# the ten-second cut: two phases a mode, the ones with the most going on
SHORT = [("gz_tokyo_twilight", "raid"), ("gz_tokyo_twilight", "breath"), ("gz_titan_clash", "titan"), ("gz_titan_clash", "beams"),
         ("gz_block_city", "feed"), ("gz_block_city", "stomp"), ("gz_bay_run", "bay"), ("gz_bay_run", "ashore")]
BEAT = 60.0 / 150                                      # the bed is the 150 bpm tune: a cut is three beats


def short(films, modes_dir):
    """godzilla_video_modes_10s.mp4: eight hard cuts of three beats over one tune (Tokyo Twilight's fast one, from the
    mode's own folder), each cut's own sound effects under it, the last held a beat longer and faded out. Ten seconds.

    A cut's sound is its effects ALONE, mixed again from the run's cues with the beds left out: the film's own track
    carries that mode's music, and laying it under the tune played two songs at once (PAD-1743)."""
    ins, parts = [], []
    used = sorted({m for m, _ in SHORT})
    for m in used:
        ins += ["-i", os.path.join(films, m + ".mp4")]
    for m in used:
        with open(os.path.join(films, m + ".run.json"), encoding="utf-8") as f:
            run = json.load(f)
        ins += ["-i", CAP.mix(os.path.join(modes_dir, m), run, os.path.join(films, m + ".fx.wav"), music_on=False)]
    bed = 2 * len(used)
    # the tune is shorter than the cut: looped (an input that ends early left the mix waiting on it for ever)
    ins += ["-stream_loop", "-1", "-i", os.path.join(modes_dir, "gz_tokyo_twilight", "sound", "push.ogg")]
    total = 0.0
    for n, (mode, pid) in enumerate(SHORT):
        with open(os.path.join(films, mode + ".run.json"), encoding="utf-8") as f:
            run = json.load(f)
        a, b = next((x, y) for q, x, y in CAP.spans(run)[0] if q == pid)
        ln = 3 * BEAT + (BEAT if n == len(SHORT) - 1 else 0)
        mid = (a + 75 + b) / 120.0
        t0 = max((a + 75) / 60.0, min(mid - ln / 2, b / 60.0 - ln))
        i = used.index(mode)
        tail = ",fade=t=out:st=%.3f:d=0.35" % (ln - 0.35) if n == len(SHORT) - 1 else ""
        parts.append("[%d:v]trim=start=%.3f:duration=%.3f,setpts=PTS-STARTPTS%s[v%d];"
                     "[%d:a]atrim=start=%.3f:duration=%.3f,asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.04,afade=t=out:st=%.3f:d=0.04[a%d]"
                     % (i, t0, ln, tail, n, len(used) + i, t0, ln, ln - 0.04, n))
        total += ln
    k = len(SHORT)
    graph = (";".join(parts) + ";" + "".join("[v%d][a%d]" % (j, j) for j in range(k)) + "concat=n=%d:v=1:a=1[v][fx];" % k
             + "[%d:a]atrim=start=%.3f:duration=%.3f,asetpts=PTS-STARTPTS,volume=0.8,afade=t=out:st=%.3f:d=0.5[bed];"
             % (bed, 0.0, total, total - 0.5)
             + "[fx]volume=0.7[fxq];[bed][fxq]amix=inputs=2:duration=first:normalize=0[a]")
    out = os.path.join(films, "godzilla_video_modes_10s.mp4")
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-y"] + ins + ["-filter_complex", graph, "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "slow", "-crf", "21", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                    "-t", "%.3f" % total, "-movflags", "+faststart", out], check=True, timeout=300)
    print("short trailer", out, "%d cuts, %.1f s, %.2f MB" % (k, total, os.path.getsize(out) / 1e6))


def main():
    films = os.path.abspath(sys.argv[1])
    if "--short" in sys.argv:
        return short(films, os.path.abspath(sys.argv[sys.argv.index("--short") + 1]))
    each = float(sys.argv[sys.argv.index("--each") + 1]) if "--each" in sys.argv else 4.5
    cuts = []
    for i, mode in enumerate(m for m in ORDER if os.path.isfile(os.path.join(films, m + ".mp4"))):
        with open(os.path.join(films, mode + ".run.json"), encoding="utf-8") as f:
            run = json.load(f)
        ph, _clips = CAP.spans(run)
        for _pid, a, b in ph:
            a2 = a + 75                                   # past the title card
            ln = min(each, max(1.5, (b - a2) / 60.0))
            mid = (a2 + b) / 120.0
            cuts.append((i, max(a2 / 60.0, mid - ln / 2), ln))
    ins, parts, n = [], [], 0
    modes = [m for m in ORDER if os.path.isfile(os.path.join(films, m + ".mp4"))]
    for m in modes:
        ins += ["-i", os.path.join(films, m + ".mp4")]
    for i, t0, ln in cuts:
        fade = "fade=t=in:st=0:d=0.15,fade=t=out:st=%.3f:d=0.15" % (ln - 0.15)
        afade = "afade=t=in:st=0:d=0.15,afade=t=out:st=%.3f:d=0.15" % (ln - 0.15)
        parts.append("[%d:v]trim=start=%.3f:duration=%.3f,setpts=PTS-STARTPTS,%s[v%d];"
                     "[%d:a]atrim=start=%.3f:duration=%.3f,asetpts=PTS-STARTPTS,%s[a%d]" % (i, t0, ln, fade, n, i, t0, ln, afade, n))
        n += 1
    graph = ";".join(parts) + ";" + "".join("[v%d][a%d]" % (k, k) for k in range(n)) + "concat=n=%d:v=1:a=1[v][a]" % n
    out = os.path.join(films, "godzilla_video_modes.mp4")
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-y"] + ins + ["-filter_complex", graph, "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "slow", "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
                    "-movflags", "+faststart", out], check=True)
    print("trailer", out, "%d cuts, %.1f s, %.1f MB" % (n, sum(c[2] for c in cuts), os.path.getsize(out) / 1e6))


if __name__ == "__main__":
    main()
