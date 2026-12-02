"""The match check on Spike 2 (PAD-1669): the app's engine and the machine, frame for frame.

Two ways of getting the machine's frames, the same recording and chosen steps for both:

* :func:`desk_check` (every test run, no emulator): the video mode is built as Write and Try it build it
  (video_mode_build.refresh), its runtime (vm_runtime.h) compiled for this computer against the SDK's desk harness,
  and the recording replayed through it with a hold at each chosen step; the harness prints the ``pm_gfx_*`` calls
  of the list on the glass at each hold, :func:`..core.video_mode.match.render_machine` draws them by the machine
  backend's rules, and the engine's own list at that step (``vmrun --lists``) is drawn by the app player's rules.
  A backend change that moves, recolours, drops or reorders anything shows as a marked area.
* :class:`RigMatch` (the editor's Match check and the emulator proof): the same recording is put in the running
  game's ``/dump`` (``<slug>.inputs``, ``.replay``, ``.holds``) of a Try it run, the mode started, and at each hold
  the rig's frame is shot (glshot) - the real machine GL, compared with the frames the app's own WebGL player gave.

The engine's draw list hash is the same everywhere by construction (the native and WebAssembly builds are held to
it); a replay's END line from the machine must give the native hash, so a frame that differs is the backend's.
"""

import json
import os
import re
import shutil
import subprocess
import sys

from ...core import pad_temp
from ...core.video_mode import match as M

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SDK = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk")
END_RE = re.compile(r"END steps=(\d+) hash=(\w+) outcome=(-?\d+) score=(-?\d+)")


class MatchError(Exception):
    """Said to the person: the check could not be made (not: the frames differ)."""


def _cc():
    for c in ("gcc", "cc", "clang"):
        if shutil.which(c):
            return c
    return None


def native(pack_path, args, vmrun=None):
    """vmrun on a pack: its stdout. vmrun built from the current engine sources (harness.native_runner)."""
    from ...core.video_mode import harness as Hs
    runner = vmrun or Hs.native_runner()
    if not runner:
        raise MatchError("no C compiler here for the engine")
    r = subprocess.run(runner + [pack_path] + [str(a) for a in args], capture_output=True, text=True)
    if r.returncode:
        raise MatchError("the engine stopped (%d): %s" % (r.returncode, (r.stdout + r.stderr)[-400:]))
    return r.stdout


def engine_lists(pack_path, inputs_path, steps, vmrun=None):
    """``({step: words}, end)``: the engine's list after each chosen step of a replay, and its END."""
    out = native(pack_path, ["--inputs", inputs_path, "--lists", ",".join(str(s) for s in steps), "--quiet",
                             "--max", 200000], vmrun)
    lists = {}
    for ln in out.splitlines():
        if ln.startswith("L "):
            p = ln.split()
            lists[int(p[1])] = [int(x, 16) for x in p[2:]]
    m = END_RE.search(out)
    end = dict(zip(("steps", "hash", "outcome", "score"), m.groups())) if m else {}
    return lists, end


CLIP_STEPS = 120          # a clip with no file stands this long on the machine (vm_runtime.h) and in the player


def _events(out):
    return [tuple(int(x) for x in ln.split()[1:]) for ln in out.splitlines() if ln.startswith("E ")]


def record(pack_path, path, bot=True, vmrun=None, cap=40000):
    """A recording written to *path*: the engine's bot playing to its end, or nothing pressed (each clip ended
    CLIP_STEPS after it began, as a clip with no file stands on the machine). ``(end, events)`` of its replay."""
    if bot:
        native(pack_path, ["--bot", "--record", path, "--seed", 1, "--max", cap, "--quiet"], vmrun)
    else:
        data, seen = bytearray(cap), set()
        while True:
            with open(path, "wb") as f:
                f.write(data)
            out = native(pack_path, ["--inputs", path, "--max", cap], vmrun)
            starts = [e for e in _events(out) if e[1] == 1 and e[0] not in seen and e[0] + CLIP_STEPS < cap]
            if not starts:
                m = END_RE.search(out)
                with open(path, "wb") as f:
                    f.write(bytes(data[:int(m.group(1))]))
                break
            seen.add(starts[0][0])
            data[starts[0][0] + CLIP_STEPS] |= 8         # the host's "the clip ended" bit
    out = native(pack_path, ["--inputs", path, "--max", cap], vmrun)
    m = END_RE.search(out)
    return (dict(zip(("steps", "hash", "outcome", "score"), m.groups())) if m else {}), _events(out)


def chosen_steps(events, n=8, total=None):
    """Steps to compare frames at: well inside each phase's play (after its title card), never while a clip of the
    mode is up (the machine shows the clip, not the list); evenly spread when the play has fewer phases."""
    out, phase_at, clip = [], None, False
    for e in events:
        step, typ = e[0], e[1]
        if typ == 1:
            clip = True
        elif typ == 2:
            clip = False
        elif typ == 3:
            phase_at = step
        elif typ in (4, 5) and phase_at is not None and not clip:
            a, b = phase_at + 90 + 240, (phase_at + 90 + step) // 2
            out += [s for s in (a, b) if phase_at + 90 < s < step]
            phase_at = None
    out = sorted(set(out))
    if len(out) > n:
        out = [out[round(k * (len(out) - 1) / (n - 1))] for k in range(n)]
    return out or M.choose_steps(total or 600, min(n, 4))


# ---- the desk -------------------------------------------------------------------------------------------------
def build_desk(mode_dir, work, sdk=SDK):
    """The video mode in *mode_dir* built for the machine and its runtime compiled against the desk harness.
    ``{"exe", "pack", "padgfx", "slug", "dump", "work"}``. *sdk*: the SDK folder (a test points it at a copy it
    has broken on purpose)."""
    from . import video_mode_build as VMB
    from ...core.video_mode import document as D
    cc = _cc()
    # Linux only: the harness walks the modes by the ELF linker's __start_pm_modes / __stop_pm_modes, which macOS's
    # Mach-O has no equivalent of by that name (PM_REGISTER's section is refused there outright)
    if not cc or not sys.platform.startswith("linux"):
        raise MatchError("the desk harness builds with a Linux C compiler")
    slug = os.path.basename(os.path.normpath(mode_dir))
    proj = os.path.join(work, "proj")
    md = os.path.join(proj, "modes", slug)
    if os.path.isdir(md):
        shutil.rmtree(md)
    shutil.copytree(mode_dir, md, ignore=shutil.ignore_patterns("machine", "assets.json", slug + ".c"))
    VMB.refresh(proj)
    exe = os.path.join(work, "desk_" + slug)
    r = subprocess.run([cc, "-std=gnu17", "-O1", "-w", "-I", sdk, "-o", exe,
                        os.path.join(sdk, "examples", "desk_harness.c"), os.path.join(md, slug + ".c")],
                       capture_output=True, text=True)
    if r.returncode:
        raise MatchError("the runtime did not compile: " + r.stderr[-1500:])
    comp, _ = VMB.compile_for_machine(md, D.load(os.path.join(md, "video_mode.json")))
    pack = os.path.join(work, slug + ".pack")
    with open(pack, "wb") as f:
        f.write(comp.pack)
    dump = os.path.join(work, "dump_" + slug)
    os.makedirs(dump, exist_ok=True)
    return {"exe": exe, "pack": pack, "padgfx": os.path.join(md, "machine", slug + ".padgfx"), "slug": slug,
            "dump": dump, "work": work}


def desk_lists(desk, inputs_path, steps):
    """``({step: capture}, end)``: the runtime's drawing calls on the glass at each hold, and its END line."""
    slug, dump = desk["slug"], desk["dump"]
    shutil.copy(inputs_path, os.path.join(dump, slug + ".inputs"))
    with open(os.path.join(dump, slug + ".replay"), "w", newline="\n") as f:
        f.write("seed 1 level 0 offset 0\n")
    with open(os.path.join(dump, slug + ".holds"), "w", newline="\n") as f:
        f.write(" ".join(str(s) for s in steps) + "\n")
    total = os.path.getsize(inputs_path)
    # the ball waits in the shooter lane: a play begins only with its ball held (PAD-1785)
    script = ["new_game", "lane", "1", "secs", "1", "trigger", slug + ".start", "secs", 6]
    last = 0
    for s in steps:
        script += ["secs", (s - last) // 60 + 4, "trigger", slug + ".go"]
        last = s
    script += ["secs", (total - last) // 60 + 30]
    env = dict(os.environ, HARNESS_DUMP=dump, HARNESS_GFX_LISTS="1")
    try:
        out = subprocess.run([desk["exe"]] + [str(a) for a in script], capture_output=True, text=True, timeout=600,
                             env=env, cwd=desk["work"]).stdout
    finally:
        for ext in (".inputs", ".replay", ".holds"):
            try:
                os.unlink(os.path.join(dump, slug + ext))
            except OSError:
                pass
    caps, cur, at = {}, None, None
    for ln in out.splitlines():
        if ln.startswith("GFXLIST "):
            at, cur = int(ln.split()[1]), []
        elif ln.startswith("GFXEND ") and cur is not None:
            caps[at] = M.parse_machine(cur)
            cur = None
        elif cur is not None:
            cur.append(ln)
    m = END_RE.search(out)
    end = dict(zip(("steps", "hash", "outcome", "score"), m.groups())) if m else {}
    return caps, end, out


def desk_check(desk, inputs_path, steps, out_dir=None, vmrun=None, size=M.STAGE):
    """The desk match check of one recording: ``{"steps": {n: compare result}, "ok", "end", "native_end"}``. With
    *out_dir*, each step's pair is saved there (``pair_<n>.png``, app | machine | difference)."""
    with open(desk["padgfx"], "rb") as f:
        pics = M.pictures_from_padgfx(f.read())
    want, nend = engine_lists(desk["pack"], inputs_path, steps, vmrun)
    caps, end, log = desk_lists(desk, inputs_path, steps)
    res = {"steps": {}, "end": end, "native_end": nend}
    for s in steps:
        if s not in want or s not in caps:
            res["steps"][s] = {"ok": False, "missing": "engine" if s not in want else "machine", "mean": None,
                               "areas": []}
            continue
        a = M.render_engine(want[s], pics, size)
        b = M.render_machine(caps[s], pics, size)
        r = M.compare(a, b)
        if out_dir:
            r["pair"] = M.side_by_side(a, b, r, os.path.join(out_dir, "pair_%05d.png" % s), step=s,
                                       labels=("The app's player (reference)", "The machine's runtime (reference)"))
        res["steps"][s] = r
    res["same_end"] = bool(end) and end.get("hash") == nend.get("hash") and end.get("steps") == nend.get("steps")
    res["ok"] = res["same_end"] and all(r.get("ok") for r in res["steps"].values())
    if not res["steps"] or not caps:
        res["log_tail"] = log[-1500:]
    return res


def main(argv=None):
    """python -m pinball_decryptor.plugins.stern.video_mode_match desk <mode folder> [--out DIR] [--steps a,b,c]"""
    import argparse
    ap = argparse.ArgumentParser(prog="video_mode_match")
    ap.add_argument("what", choices=["desk"])
    ap.add_argument("mode")
    ap.add_argument("--out")
    ap.add_argument("--steps")
    ap.add_argument("--idle", action="store_true", help="nothing pressed instead of the engine's bot")
    a = ap.parse_args(argv)
    work = pad_temp.mkdtemp(prefix="vmmatch-")
    desk = build_desk(a.mode, work)
    rec = os.path.join(work, "run.inputs")
    end, ev = record(desk["pack"], rec, bot=not a.idle)
    steps = [int(x) for x in a.steps.split(",")] if a.steps else chosen_steps(ev, total=int(end["steps"]))
    res = desk_check(desk, rec, steps, a.out)
    print(json.dumps(res, indent=1, default=str))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
