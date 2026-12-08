"""Packs: ready-made JJP modes the Modes tab adds to a person's own mode folder (PAD-1948).

A pack is a folder, ``<packs>/<title>/<pack>/``: a mode's files (its .mode, its C++, pictures of
ours) and ``pack.cfg``, which names the pack and lists the GAME'S OWN files it uses.  ``<packs>``
is ``tools/jjp_emu/modes/packs`` and every folder named in ``PAD_JJP_PACKS`` (a pack kept in a
project of its own; several folders are joined as PATH is).  Those are never shipped: adding a pack takes them from the person's own extract of their
game, so a pack only puts together what is already on their machine.

    name = Kiss the Ring
    about = One or two sentences for the Modes tab.
    from_game = <file in the mode folder> | <the game's file, under its extract folder> [| how]
    title.<key> = <value>          a title.cfg key, set where the folder's title.cfg has none

``how`` is ``last_frame`` (a clip's last frame as a PNG, its transparency kept) or
``frame <seconds> [over <picture of the pack>]`` (one frame as a PNG, a pack picture laid over it).
Both need FFmpeg, the one the app already uses for sound and video.
"""
import os
import shutil
import subprocess

from . import custom_modes as CM

#: a pack's own files that go to the mode folder (pack.cfg and its helper scripts stay home)
_OWN_EXTS = (".mode", ".stock", ".cpp", ".png", ".jpg", ".jpeg", ".webm", ".mkv", ".mp4", ".wav", ".ogg",
             ".flac", ".opus")
#: files a person may have changed: never written over by adding the pack again
_KEEP_EXTS = (".mode", ".stock", ".cpp")


def packs_dir():
    return os.path.join(CM.tools_dir(), "modes", "packs")


def packs_dirs():
    """Every folder packs are read from: the app's own, then PAD_JJP_PACKS's."""
    more = [d for d in os.environ.get("PAD_JJP_PACKS", "").split(os.pathsep) if d.strip()]
    return [packs_dir()] + more


def pack_dir(label, pack):
    """The pack's folder: the first packs folder that has it (the app's own when none does)."""
    name = os.path.basename(pack or "")
    for root in packs_dirs():
        d = os.path.join(root, label or "", name)
        if name and os.path.isfile(os.path.join(d, "pack.cfg")):
            return d
    return os.path.join(packs_dir(), label or "", name)


def read_pack(label, pack):
    """pack.cfg -> {"id", "name", "about", "from_game": [(dst, src, how)], "title": {key: value},
    "files": [its own files]} or None when there is no such pack."""
    d = pack_dir(label, pack)
    cfg = os.path.join(d, "pack.cfg")
    if not pack or not os.path.isfile(cfg):
        return None
    out = {"id": os.path.basename(d), "name": os.path.basename(d), "about": "", "from_game": [], "title": {}}
    with open(cfg, encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s or s[0] in "#;" or "=" not in s:
                continue
            k, v = (x.strip() for x in s.split("=", 1))
            if k == "from_game":
                parts = [p.strip() for p in v.split("|")]
                if len(parts) >= 2 and parts[0] and parts[1]:
                    out["from_game"].append((os.path.basename(parts[0]), parts[1].replace("\\", "/"),
                                             parts[2] if len(parts) > 2 else ""))
            elif k.startswith("title."):
                out["title"][k[6:]] = v
            elif k in ("name", "about"):
                out[k] = v
    out["files"] = sorted(fn for fn in os.listdir(d)
                          if fn.lower().endswith(_OWN_EXTS) and os.path.isfile(os.path.join(d, fn)))
    return out


def list_packs(label):
    """The packs of a title, each with whether its mode files are in the person's folder already."""
    if not label:
        return []
    ids = set()
    for root in packs_dirs():
        if os.path.isdir(os.path.join(root, label)):
            ids.update(os.listdir(os.path.join(root, label)))
    if not ids:
        return []
    folder = CM.title_dir(label, seed=False)
    out = []
    for pid in sorted(ids):
        p = read_pack(label, pid)
        if not p:
            continue
        modes = [fn for fn in p["files"] if fn.endswith(".mode")]
        out.append({"id": p["id"], "name": p["name"], "about": p["about"],
                    "added": bool(modes) and all(os.path.isfile(os.path.join(folder, fn)) for fn in modes)})
    return out


def find_game_file(extract, rel):
    """The game's file *rel* under an extract folder: at that path, else the one file of that name
    anywhere under it (an extract made with other boxes ticked keeps the same names)."""
    if not extract or not os.path.isdir(extract):
        return ""
    p = os.path.join(extract, *rel.split("/"))
    if os.path.isfile(p):
        return p
    want = os.path.basename(rel).lower()
    hits = []
    for dp, _dn, fns in os.walk(extract):
        hits.extend(os.path.join(dp, fn) for fn in fns if fn.lower() == want)
        if len(hits) > 1:
            return ""
    return hits[0] if hits else ""


def _ffmpeg():
    from ...core import audio
    return audio.find_ffmpeg()


def _run(argv):
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = 0x08000000        # CREATE_NO_WINDOW
    r = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **kw)
    return r.returncode, r.stdout.decode("utf-8", "replace").strip()


def _has_alpha(png):
    """True when a PNG's colour type carries transparency (its IHDR, read directly)."""
    try:
        with open(png, "rb") as f:
            head = f.read(26)
        return head[:8] == b"\x89PNG\r\n\x1a\n" and head[25] in (4, 6)
    except (OSError, IndexError):
        return False


def _cut_words(words):
    """The numbers of a ``cut <from> <seconds> [slow <times>] [top <percent>]`` recipe, or None."""
    try:
        if len(words) < 3 or len(words) % 2 == 0 or float(words[1]) < 0 or float(words[2]) <= 0:
            return None
        opts = {"slow": 1.0, "top": 100.0}
        for k, v in zip(words[3::2], words[4::2]):
            if k not in opts:
                return None
            opts[k] = float(v)
        if not (0.25 <= opts["slow"] <= 8 and 10 <= opts["top"] <= 100):
            return None
        return opts
    except ValueError:
        return None


def _clip_has_alpha(src):
    """True when a WebM clip carries transparency: its track header's AlphaMode element (0x53C0)
    set to 1, read directly from the head of the file."""
    if not src.lower().endswith(".webm"):
        return False
    try:
        with open(src, "rb") as f:
            return b"\x53\xc0\x81\x01" in f.read(8192)
    except OSError:
        return False


def _mask_words(words, pack_folder):
    """Takes ``mask <picture of the pack>`` off the end of a how.  -> (words, mask path or None,
    problem or "")."""
    if len(words) >= 2 and words[-2] == "mask":
        mask = os.path.join(pack_folder, os.path.basename(words[-1]))
        if not os.path.isfile(mask):
            return words, None, "the pack has no %s to mask it with" % words[-1]
        return words[:-2], mask, ""
    return words, None, ""


def make_from_game(src, dst, how, pack_folder, ffmpeg=None):
    """One from_game line: *src* (the game's file) -> *dst* in the mode folder.  Returns a problem
    line, or "" when it is there.

    Every how may end in ``mask <picture of the pack>``: where that picture is transparent, so is
    the result (PAD-1991: a clip's black box, or the rays round a plate, gone).  A clip with
    transparency keeps it through ``frame`` and ``cut`` (libvpx reads it; FFmpeg's own VP9 decoder
    drops it)."""
    words, mask, why = _mask_words(how.split(), pack_folder)
    if why:
        return why
    if not words and not mask:
        shutil.copyfile(src, dst)
        return ""
    ff = ffmpeg or _ffmpeg()
    if not ff:
        return "needs FFmpeg, which the app could not find"
    alpha = bool(mask) or _clip_has_alpha(src)
    dec = ["-c:v", "libvpx-vp9"] if alpha and src.lower().endswith(".webm") else []

    def graph(vf, over=None):
        """-vf, or a -filter_complex laying a picture over it and/or masking it; the inputs after src."""
        inputs, chain, n = [], "[0:v]" + (",".join(vf) + "," if vf else "") + "format=rgba[v0]", 1
        if over:
            inputs += ["-i", over]
            chain += ";[v0][1:v]overlay=format=auto[v1]"
            n = 2
        last = "[v%d]" % (n - 1)
        if mask:
            inputs += ["-loop", "1", "-i", mask]
            chain += (";%ssplit[c][s];[s]alphaextract[a];[%d:v]format=rgba,alphaextract[m0];[m0][a]scale2ref[m][a2];"
                      "[a2][m]blend=all_mode=multiply:shortest=1,lut=c0='clip((val-12)*255/243,0,255)'[am];"
                      "[c][am]alphamerge[out]") % (last, n)
            # the lut drops a haze under 5% opacity (a game clip's near-clear backdrop) on a smooth ramp
            last = "[out]"
        if not over and not mask:
            return inputs, (["-vf", ",".join(vf)] if vf else [])
        return inputs, ["-filter_complex", chain, "-map", last]

    tmp = dst + ".tmp.png"
    if not words:                               # the whole clip, masked
        tmp = dst + ".tmp" + os.path.splitext(dst)[1]
        inputs, fl = graph([])
        if dst.lower().endswith(".png"):
            rc, out = _run([ff, "-y", "-v", "error"] + dec + ["-i", src] + inputs + fl + ["-frames:v", "1", tmp])
        else:
            rc, out = _run([ff, "-y", "-v", "error"] + dec + ["-i", src] + inputs + fl + ["-an", "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "24", "-deadline", "good",
                                                                                         "-cpu-used", "4", "-row-mt", "1", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0", tmp])
    elif words[0] == "last_frame" and len(words) == 1:
        # libvpx reads a WebM's transparency (FFmpeg's own VP9 decoder drops it); every frame is
        # written over the one before, so what is left is the last
        inputs, fl = graph([])
        rc, out = _run([ff, "-y", "-v", "error", "-c:v", "libvpx-vp9", "-i", src] + inputs + fl + ["-update", "1",
                        "-pix_fmt", "rgba", tmp])
        if rc == 0 and os.path.isfile(tmp) and not _has_alpha(tmp):
            rc, out = 1, "its transparency was lost"
    elif words[0] == "frame" and len(words) in (2, 4) and (len(words) == 2 or words[2] == "over"):
        over = None
        if len(words) == 4:
            over = os.path.join(pack_folder, os.path.basename(words[3]))
            if not os.path.isfile(over):
                return "the pack has no %s to lay over it" % words[3]
        inputs, fl = graph([], over)
        rc, out = _run([ff, "-y", "-v", "error", "-ss", words[1]] + dec + ["-i", src] + inputs + fl
                       + ["-frames:v", "1"] + (["-pix_fmt", "rgba"] if alpha else []) + [tmp])
    elif words[0] == "cut" and _cut_words(words):
        # a piece of a clip, as a clip of its own: cut <from s> <seconds> [slow <times>] [top <percent>]
        opts = _cut_words(words)
        tmp = dst + ".tmp.webm"
        vf = []
        if opts["slow"] != 1:
            vf.append("setpts=%g*PTS" % opts["slow"])
        if opts["top"] < 100:                   # its top part only, back at the clip's own size
            vf.append("crop=iw:ih*%g:0:0,scale=iw:ih/%g" % (opts["top"] / 100.0, opts["top"] / 100.0))
        inputs, fl = graph(vf) if mask else ([], ["-vf", ",".join(vf)] if vf else [])
        argv = [ff, "-y", "-v", "error", "-ss", words[1], "-t", words[2]] + dec + ["-i", src] + inputs + ["-an"] + fl
        rc, out = _run(argv + ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "24", "-deadline", "good",
                               "-cpu-used", "4", "-row-mt", "1"]
                       + (["-pix_fmt", "yuva420p", "-auto-alt-ref", "0"] if alpha else ["-pix_fmt", "yuv420p"]) + [tmp])
    else:
        return ("pack.cfg: how \"%s\" is not last_frame, frame <seconds> [over <picture of the pack>] or "
                "cut <from> <seconds> [slow <times>] [top <percent>], each with an optional mask <picture of the pack>" % how)
    if rc != 0 or not os.path.isfile(tmp):
        if os.path.isfile(tmp):
            os.remove(tmp)
        return "FFmpeg could not make it%s" % ((": " + out.splitlines()[-1]) if out else "")
    os.replace(tmp, dst)
    return ""


def add_pack(label, pack, extract, ffmpeg=None):
    """Put a pack into the person's mode folder for *label*: its own files copied (a .mode or .cpp
    already there is the person's and is kept), the game's files taken from *extract*, its title
    keys set where title.cfg has none.

    -> {"ok", "name", "modes": [its .mode files], "copied": n, "kept": [files left as they were],
        "missing": ["<file>: <why>"], "full": bool}"""
    p = read_pack(label, pack)
    if not p:
        return {"ok": False, "name": pack or "", "modes": [], "copied": 0, "kept": [],
                "missing": ["there is no such pack for this game"], "full": False}
    src_dir = pack_dir(label, pack)
    folder = CM.title_dir(label)
    res = {"ok": False, "name": p["name"], "modes": [fn for fn in p["files"] if fn.endswith(".mode")],
           "copied": 0, "kept": [], "missing": [], "full": False}
    new_modes = [fn for fn in res["modes"] if not os.path.isfile(os.path.join(folder, fn))]
    if len(CM.mode_files(label)) + len(new_modes) > CM.MAX_MODES:
        res["full"] = True
        res["missing"].append("a game takes %d custom modes: delete one first" % CM.MAX_MODES)
        return res
    # the game's own files first: with one missing nothing of the pack is added
    todo = []
    for dst, rel, how in p["from_game"]:
        src = find_game_file(extract, rel)
        if not src:
            res["missing"].append("%s: the extract folder has no %s" % (dst, rel))
        else:
            todo.append((dst, src, how))
    if res["missing"]:
        return res
    for fn in p["files"]:                       # pictures of the pack before the frames laid under them
        dst = os.path.join(folder, fn)
        if fn.lower().endswith(_KEEP_EXTS) and os.path.isfile(dst):
            res["kept"].append(fn)
            continue
        shutil.copyfile(os.path.join(src_dir, fn), dst)
        res["copied"] += 1
    for dst, src, how in todo:
        why = make_from_game(src, os.path.join(folder, dst), how, src_dir, ffmpeg)
        if why:
            res["missing"].append("%s: %s" % (dst, why))
        else:
            res["copied"] += 1
    if p["title"]:
        have = dict(CM.read_title(label))
        add = {k: v for k, v in p["title"].items() if not (have.get(k) or "").strip()}
        if add:
            have.update(add)
            CM.write_title(label, have)
    res["ok"] = not res["missing"]
    return res
