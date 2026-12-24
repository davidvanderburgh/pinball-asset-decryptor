"""PAD-2364: move a project between two real versions of a game with the app's own Port + build, and check the build.

    python scripts/pad2364_real_pairs.py <maker> <old file> <new file> <work folder> [--era sam]

Extracts both, edits the old one (a sound, picture and clip that stayed, one that moved, one that is gone, a line of
text and a file edited in place), presses Port + build, extracts what was built and compares it with the stock new
version. What each edit should do is worked out here from the files' own checksums, not with the code under test.
"""
import argparse
import glob
import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import time
import wave
from pathlib import Path

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [REPO, os.path.join(REPO, "tests")]
KINDS = {"audio": (".wav", ".ogg", ".mp3"), "image": (".png", ".jpg", ".webp"), "video": (".mp4", ".ogv", ".webm")}


def tree(root):
    """{relative path: sha1} of every file of an extract."""
    out = {}
    for d, dirs, names in os.walk(root):
        dirs[:] = [x for x in dirs if x not in ("logs", ".pad", "__pycache__")]
        for n in names:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, root).replace("\\", "/")
            if "/" not in rel or n.startswith("."):
                continue                                # the app's own notes sit at the top
            with open(p, "rb") as f:
                out[rel] = hashlib.file_digest(f, "sha1").hexdigest()
    return out


def tone(path, hz):
    with wave.open(path, "wb") as w:
        w.setparams((2, 2, 44100, 0, "NONE", ""))
        w.writeframes(b"".join(struct.pack("<hh", *[int(9000 * math.sin(i * hz * 2 * math.pi / 44100))] * 2)
                               for i in range(44100)))
    return path


def pic(path, like, i):
    from PIL import Image
    try:
        with Image.open(like) as im:
            size = im.size
    except Exception:                                   # noqa: BLE001 - odd picture: any size
        size = (64, 64)
    Image.new("RGB", size, [(255, 0, 0), (0, 255, 0), (0, 0, 255)][i % 3]).save(path)
    return path


def pick(kind, old, new, only):
    """One file of *kind* per case: {case: (old path, new path or "")}."""
    by_sum, seen = {}, {}
    for rel, s in new.items():
        by_sum.setdefault(s, []).append(rel)
    for s in old.values():
        seen[s] = seen.get(s, 0) + 1
    got = {}
    for rel, s in sorted(old.items()):
        if not rel.lower().endswith(KINDS[kind]) or not only(rel) or seen[s] > 1:
            continue
        there = by_sum.get(s) or []
        if there == [rel]:
            got.setdefault("same", (rel, rel))
        elif len(there) == 1:
            got.setdefault("moved", (rel, there[0]))
        elif not there and rel in new:
            got.setdefault("changed", (rel, rel))
        elif not there:
            got.setdefault("gone", (rel, ""))
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("maker"), ap.add_argument("old"), ap.add_argument("new"), ap.add_argument("work")
    ap.add_argument("--era")
    ap.add_argument("--no-build", action="store_true", help="stop once the files are paired")
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    os.makedirs(work, exist_ok=True)
    os.environ["PAD_NO_AUDIO"] = "1"
    from webui_harness import web_app
    from pinball_decryptor.core import mod_port, staged_changes, text_manifest, version_file

    def say(*t):
        print(time.strftime("%H:%M:%S"), *t, flush=True)

    with web_app(Path(work) / "app", mfr=a.maker, era=a.era) as w:
        mfr = w.app._current_mfr
        extract = w.app._port_sub_runner()[2]
        src, out = os.path.join(work, "project"), os.path.join(work, "out")
        os.makedirs(out, exist_ok=True)
        say("old is", version_file.identify(mfr, a.old), "new is", version_file.identify(mfr, a.new))
        if not mod_port.has_baseline(src):
            extract(a.old, src)
            say("old extracted")
        job = version_file.port_jobs(mfr, src, [a.new], out)[0]
        if not mod_port.has_baseline(job["workspace"]):
            extract(a.new, job["workspace"])
            say("new extracted")
        stock_old, stock_new = tree(src), tree(job["workspace"])
        say("files old/new", len(stock_old), len(stock_new), "->", job["workspace"], "|", job["output"])

        expect, staged, lost = {}, {}, []
        media = os.path.join(work, "mine")
        os.makedirs(media, exist_ok=True)
        cats = {"audio": "replace_audio", "image": "replace_image", "video": "replace_video"}
        for kind, cap in cats.items():
            if not getattr(mfr.capabilities, cap, False):
                continue
            cases = pick(kind, stock_old, stock_new, lambda rel: not rel.startswith("_IMPORT"))
            for i, (case, (o, n)) in enumerate(sorted(cases.items())):
                mine = os.path.join(media, "%s_%s" % (kind, case))
                if kind == "audio":
                    mine = tone(mine + ".wav", 300 + 200 * i)
                elif kind == "image":
                    mine = pic(mine + ".png", os.path.join(src, o), i)
                else:
                    mine += ".mp4"
                    from pinball_decryptor.core.audio import find_ffmpeg
                    subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x240:d=1", mine], check=True)
                staged.setdefault(kind, {})[o] = mine
                say("%s %s: %s -> %s" % (kind, case, o, n or "(nowhere)"))
                # a numbered file whose content changed is listed, a named one is carried: read from the result
                (expect.__setitem__(n, (kind, case, mine)) if n else lost.append((kind, case, o)))
        staged_changes.save(src, staged)
        rows, new_rows = text_manifest.load(src), text_manifest.load(job["workspace"])
        there = {(r["path"], r["original"]) for r in new_rows}
        line = next((r for r in rows if (r["path"], r["original"]) in there and len(r["original"]) > 5
                     and r["original"].isascii() and r["original"].replace(" ", "").isalpha()), None)
        if line:
            line["replacement"] = "PAD" + line["original"][3:]
            text_manifest.save(src, rows)
            say("text %s: %r" % (line["path"], line["replacement"]))
        if a.no_build:
            return 0

        w.run(w.window.write_assets_var.set, src)
        w.call("ui.set", "modpack", "port_imgs", a.new)
        w.call("ui.set", "modpack", "port_out", out)
        w.answers.append("yes")
        n = len(w.asked)
        w.call("modpack.port")
        say("asked:", [(q.get("title"), q.get("message", "")[:300]) for q in w.asked[n:]])
        t = time.time()
        while w.app._port_active and time.time() - t < 5400:
            time.sleep(0.5)
        w.drain()
        say("said at the end:", w.asked[-1].get("title"), "|", w.asked[-1].get("message", ""))
        ws = job["workspace"]
        got = staged_changes.load(ws)
        bad = []
        for kind in cats:
            want = {p: m for p, (k, _c, m) in expect.items() if k == kind}
            for p, m in want.items():
                have = (got.get(kind) or {}).get(p)
                case = expect[p][1]
                if not have:
                    (bad if case != "changed" else lost).append((kind, case, p, "not carried"))
                elif os.path.normcase(os.path.basename(have)) != os.path.normcase(os.path.basename(m)):
                    bad.append((kind, case, p, "wrong replacement %s" % have))
            extra = set(got.get(kind) or ()) - set(want)
            if extra:
                bad.append((kind, "extra", sorted(extra)))
        if not os.path.isfile(job["output"]):
            say("NO BUILD", bad)
            return 1
        say("built", os.path.getsize(job["output"]), job["output"])
        logs = "\n".join(open(p, encoding="utf-8", errors="replace").read()
                         for p in glob.glob(os.path.join(work, "app", "logs", "**", "*.log"), recursive=True))
        for item in lost:
            say("listed" if item[2] in logs or os.path.basename(item[2]) in logs else "NOT LISTED", item)

        again = os.path.join(work, "again")
        shutil.rmtree(again, ignore_errors=True)
        extract(job["output"], again)
        built = tree(again)
        changed = {r for r in set(built) | set(stock_new) if built.get(r) != stock_new.get(r)}
        carried = {p for k in cats for p in (got.get(k) or ())}
        for p in sorted(carried - changed):
            bad.append(("in the build", p, "still stock"))
        say("changed in the build: %d, of them mine: %d" % (len(changed), len(changed & carried)))
        say("others:", sorted(changed - carried)[:15])
        if line:
            rows = text_manifest.load(again)
            ok = any(r["original"].startswith(line["replacement"][:8]) for r in rows if r["path"] == line["path"])
            say("text in the build:", ok)
            if not ok:
                bad.append(("text", line["path"]))
        say("RESULT", "OK" if not bad else "BAD", json.dumps(bad))
        return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
