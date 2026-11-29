"""PAD-1711: one short film of all four Godzilla showcase video modes, cut from scripts/pad1711_capture.py's films.

    python scripts/pad1711_trailer.py <films dir> [--each 4.5]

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


def main():
    films = os.path.abspath(sys.argv[1])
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
