"""PAD-2396 proof shots: "Use my files as-is" with files named for another container.

    python scripts/shot_pad2396.py <repo to run> <out dir> --prefix before|after [--work <dir>] [--source <project>]

A scratch copy of an extracted project (--source) cut to six .mov clips, "Use my files
as-is" on, each clip with a made test file: three H.264 MP4s that suit their slot, an MKV misnamed .mov, a WebM and a
ProRes .mp4.  Shoots the Video tab with the first MP4 selected (<prefix>_asis_video.png) and with the misnamed MKV
selected (<prefix>_asis_misnamed.png), and prints the Convert column.
"""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pr97 import OWN, session, wait_rows  # noqa: E402

H264 = ["-c:v", "libx264", "-profile:v", "baseline", "-pix_fmt", "yuv420p"]
KINDS = (("mp4", H264, ".mp4", "mp4"), ("mp4", H264, ".mp4", "mp4"), ("mp4", H264, ".mp4", "mp4"),
         ("misnamed", H264, ".mov", "matroska"),
         ("webm", ["-c:v", "libvpx", "-pix_fmt", "yuv420p"], ".webm", "webm"),
         ("prores", ["-c:v", "prores_ks"], ".mp4", "mov"))


def make_clip(path, info, vargs, fmt):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc=size=%dx%d:rate=%s:duration=2" % (info.width, info.height, info.fps or 30),
                    *vargs, "-an", "-f", fmt, path], check=True)


def build(source, where, mine):
    from pinball_decryptor.core.video import detect_video_info
    for d in (where, mine):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    for name in OWN:
        if os.path.isfile(os.path.join(source, name)):
            shutil.copy2(os.path.join(source, name), os.path.join(where, name))
    os.makedirs(os.path.join(where, "video"))
    assigned, names = {}, {}
    for f in sorted(os.listdir(os.path.join(source, "video"))):
        if len(assigned) == len(KINDS):
            break
        info = detect_video_info(os.path.join(source, "video", f)) if f.endswith(".mov") else None
        if info is None or info.vcodec != "h264":
            continue
        shutil.copy2(os.path.join(source, "video", f), os.path.join(where, "video", f))
        kind, vargs, ext, fmt = KINDS[len(assigned)]
        rep = os.path.join(mine, "%s_%s%s" % (os.path.splitext(f)[0], kind, ext))
        make_clip(rep, info, vargs, fmt)
        assigned["video/" + f] = rep
        names.setdefault(kind, "video/" + f)
    man = os.path.join(source, "video", "manifest.txt")
    if os.path.isfile(man):
        shutil.copy2(man, os.path.join(where, "video", "manifest.txt"))
    with open(os.path.join(where, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"video": assigned, "video_no_conversion": True}, f)
    return names


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    arg = lambda k, d: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d  # noqa: E731
    prefix, work = arg("--prefix", "after"), os.path.abspath(arg("--work", out))
    source = arg("--source", os.path.expandvars(r"%USERPROFILE%\OneDrive\Desktop\acdc"))
    sys.path.insert(0, repo)
    webui_shot.REPO = repo
    project = os.path.join(work, "scratch_" + prefix, "acdc")
    names = build(source, project, os.path.join(work, "my clips"))

    def shoot(page, url):
        page.set_viewport_size({"width": 2300, "height": 1500})     # the Convert column and the note both in view
        webui_shot.api(url, "ui.select_tab", "video")
        wait_rows(url, "video")
        page.wait_for_timeout(6000)
        for r in (webui_shot.state(url).get("video") or {}).get("rows") or ():
            if isinstance(r, dict) and r.get("rel"):
                print(r.get("rel"), "|", r.get("conv"), flush=True)
        for kind, shot in (("mp4", "asis_video"), ("misnamed", "asis_misnamed")):
            page.get_by_text(os.path.basename(names[kind]), exact=False).first.click()
            page.wait_for_timeout(4000)
            page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, shot)))
            note = ((webui_shot.state(url).get("video") or {}).get("preview") or {}).get("note")
            print(kind, "note:", note, flush=True)
    session(repo, project, work, shoot)


if __name__ == "__main__":
    main()
