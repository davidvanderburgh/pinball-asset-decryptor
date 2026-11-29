"""The Video modes tab on the machine (PAD-1669): Try on the machine, a recording replayed there, the match check.

**Try on the machine** (beside Play) takes the Modes tab's own Try it route: the project's modes, this video mode
among them, built into the card and the emulator started (or the run already up, when it carries this mode), a game
put in play when there is none, and the video mode started at once. Given a recording made in the app's player, the
machine plays those buttons (``tryit.sh replay``: ``/dump/<slug>.inputs``, ``.replay``); its END line must give the
hash the app's run gave.

**Match check**: the same recording played in the app's player and on the machine, a frame taken from both at chosen
steps (the player's canvas; the machine's screen by glshot at each hold, ``/dump/<slug>.holds``), compared within a
small tolerance (core/video_mode/match.py) and shown side by side with the differing areas marked.

What the machine reports on the way (the runtime's own lines: steps a second, steps dropped by stalls, the largest
draw list, frames that went to the glass) is kept as ``vm_machine.stats`` for the budget meter.

Everything that talks to the rig runs on a worker thread through the Modes tab's Try it commands (``_rig_cmd``,
``_run``); the Modes tab's state is read on the UI loop.
"""
import base64
import json
import os
import re
import shutil
import threading
import time

from ..core.video_mode import match as M
from .rpc import rpc

#: how long Try it may take to build and boot before the editor gives up waiting (a first build of a card)
TRY_WAIT_S = 45 * 60
STATS_RES = {
    "play": re.compile(r"the play: (\d+) steps, (\d+) dropped by stalls, the largest draw list (\d+) entries"),
    "minute": re.compile(r"in the last (\d+) ms (\d+) steps \(60 a second is (\d+)\), (\d+) dropped by stalls so far, "
                         r"the largest draw list (\d+) entries"),
    "gfx": re.compile(r"gfx: in the last (\d+) s (\d+) frame\(s\) went to the glass \((\d+)\.(\d) a second\), (\d+) with "
                      r"our pictures \((\d+) quads a frame on average, (\d+) at most; (\d+) draw calls on average, (\d+) at "
                      r"most\); our part of a frame (\d+) us on average, (\d+) at most"),
}
END_RE = re.compile(r"END steps=(\d+) hash=(\w+) outcome=(-?\d+) score=(-?\d+) \((.*)\)")


def log_since(out, offset):
    """``(lines, offset)`` from ``tryit.sh modelog OFFSET``'s output: the lines after its "@@modelog SIZE" marker and
    the size as the next offset (whatever else came back, WSL's own words, is not counted)."""
    lines = (out or "").splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith("@@modelog "):
            try:
                return lines[i + 1:], int(ln.split()[1])
            except (IndexError, ValueError):
                break
    return [], offset


class MachineError(Exception):
    """Said on the page as it is."""


def stats_of(lines, stats=None):
    """The runtime's cost lines folded into ``stats`` (the newest of each)."""
    st = dict(stats or {})
    for ln in lines:
        m = STATS_RES["play"].search(ln)
        if m:
            st.update(steps=int(m.group(1)), dropped=int(m.group(2)), largest_list=int(m.group(3)))
            continue
        m = STATS_RES["minute"].search(ln)
        if m:
            ms, n = int(m.group(1)), int(m.group(2))
            st.update(steps_per_s=round(n * 1000.0 / ms, 1) if ms else 0, dropped=int(m.group(4)),
                      largest_list=max(st.get("largest_list", 0), int(m.group(5))))
            continue
        m = STATS_RES["gfx"].search(ln)
        if m:
            st.update(fps=float("%s.%s" % (m.group(3), m.group(4))), quads_avg=int(m.group(6)),
                      quads_max=int(m.group(7)), calls_max=int(m.group(9)), frame_us=int(m.group(10)),
                      frame_us_max=int(m.group(11)))
    return st


class VmMachineMixin:
    """Mixed into VideoModesTab: ``vm_machine`` (a try or a replay) and ``vm_match`` (a match check) state."""

    def _init_machine(self):
        self._mjob = 0
        self._mbusy = False
        self._match_dir = ""
        self.set(vm_machine={"state": "", "text": "", "stats": None}, vm_match=None)

    # ---- the UI loop from a worker ------------------------------------------------------------------------------
    def _ui(self, fn, wait=30):
        box, ev = [], threading.Event()

        def run():
            try:
                box.append(fn())
            except Exception as e:                       # noqa: BLE001 - handed back
                box.append(e)
            ev.set()
        self.ctx.loop.post(run)
        if not ev.wait(wait):
            raise MachineError("the app did not answer")
        if isinstance(box[0], Exception):
            raise box[0]
        return box[0]

    def _msay(self, state, text, **more):
        cur = dict(self.get("vm_machine") or {})
        cur.update(state=state, text=text, **more)
        mt = None
        if getattr(self, "_mkind", "") == "match" and state not in ("ended", "failed"):
            mt = {"state": "machine", "text": "On the machine: " + text, "steps": []}

        def post():
            self.set(vm_machine=cur)
            if mt is not None and (self.get("vm_match") or {}).get("state") in ("app", "machine"):
                self.set(vm_match=mt)
        self.ctx.loop.post(post)

    def _modes(self):
        svc = self.window.service("modes")
        if svc is None or not callable(getattr(svc, "on_try", None)):
            raise MachineError("Try it is not in this app (the Modes tab is missing).")
        return svc

    # ---- the calls ----------------------------------------------------------------------------------------------
    @rpc
    def machine_try(self, recording=None):
        """Try on the machine: the video mode started in a game on the emulator, at once. *recording*: one made in
        the player (``{"data": base64, "seed", "level", "card", "hash", "steps"}``) for the machine to play."""
        return self._machine_start("try", recording)

    @rpc
    def machine_match(self, recording, steps):
        """The match check: *recording* played on the machine, held at each of *steps* for a shot of its screen,
        compared with the frames the player sent (:meth:`match_frame`)."""
        steps = sorted({int(s) for s in (steps or []) if 0 < int(s) < 65536})[:32]
        if not steps:
            self.set(vm_match={"state": "failed", "text": "Pick at least one step to compare."})
            return False
        if not self._match_dir or not all(os.path.isfile(os.path.join(self._match_dir, "app_%05d.png" % s))
                                          for s in steps):
            self.set(vm_match={"state": "failed", "text": "The player's frames are not all here: run the check again."})
            return False
        return self._machine_start("match", recording, steps)

    @rpc
    def match_begin(self):
        """A new match check: a fresh folder for its frames. Returns its id."""
        d = os.path.join(self._tmpdir(), "match", time.strftime("%Y%m%d-%H%M%S"))
        if os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d, exist_ok=True)
        self._match_dir = d
        self.set(vm_match={"state": "app", "text": "Taking the player's frames...", "steps": []})
        return os.path.basename(d)

    @rpc
    def match_frame(self, step, png_b64):
        """One of the player's frames for the open check (a PNG of its stage canvas)."""
        if not self._match_dir:
            return False
        data = base64.b64decode(png_b64.split(",", 1)[-1] if png_b64 else "")
        if not data.startswith(b"\x89PNG"):
            return False
        with open(os.path.join(self._match_dir, "app_%05d.png" % int(step)), "wb") as f:
            f.write(data)
        return True

    @rpc
    def match_open(self, folder=None):
        """Show a finished check again (its result.json): the newest of this session's, or *folder*'s."""
        d = folder or self._match_dir
        try:
            with open(os.path.join(d, "result.json"), encoding="utf-8") as f:
                res = json.load(f)
        except (OSError, ValueError, TypeError):
            return False
        self._match_dir = d
        self.set(vm_match=res)
        return True

    @rpc
    def machine_stop(self):
        """End the video mode on the machine (its stop trigger)."""
        self._mjob += 1
        slug = self._code_slug()
        try:
            modes = self._modes()
        except MachineError:
            return False
        cmd = modes._rig_cmd("modes/tryit.sh", "stop", slug)
        threading.Thread(target=lambda: modes._run(cmd, timeout=60), daemon=True, name="vmodes-stop").start()
        self._msay("ended", "Stopped on the machine.")
        self._mbusy = False
        return True

    # ---- the job ------------------------------------------------------------------------------------------------
    def _code_slug(self):
        return self._slug

    def _machine_start(self, kind, recording, steps=()):
        if self._doc is None or not self._slug:
            return False
        if self._mbusy:
            self._msay((self.get("vm_machine") or {}).get("state") or "", "The machine is busy with the last one.")
            return False
        try:
            modes = self._modes()
        except MachineError as e:
            self.set(vm_machine={"state": "failed", "text": str(e), "stats": None})
            return False
        rec = None
        if recording:
            if int(recording.get("card", -1) or -1) >= 0:
                text = ("That recording starts part way, at a phase of its own; the machine plays a video mode from "
                        "its start. Record a play from the start (press Restart) to send it.")
                self.set(vm_machine={"state": "failed", "text": text, "stats": None})
                if kind == "match":
                    self.set(vm_match={"state": "failed", "text": text})
                return False
            rec = dict(recording)
            rec["bytes"] = base64.b64decode(rec.get("data") or "")
            if not rec["bytes"]:
                return False
        self._mjob += 1
        job = self._mjob
        self._mbusy = True
        self._mkind = kind
        self.set(vm_machine={"state": "building", "text": "Building the card with this video mode in it...",
                             "stats": None, "kind": kind, "app_hash": (rec or {}).get("hash") or ""})
        threading.Thread(target=self._machine_job, args=(job, modes, kind, rec, list(steps)), daemon=True,
                         name="vmodes-machine").start()
        return True

    def _machine_job(self, job, modes, kind, rec, steps):
        try:
            self._machine_run(job, modes, kind, rec, steps)
        except Exception as e:                           # noqa: BLE001 - said on the page
            # the words are taken NOW: Python unbinds `e` when this block ends, so a lambda posted with it raised a
            # NameError on the UI loop, and a match check whose card build failed sat "On the machine" for ever
            text = str(e) if isinstance(e, MachineError) else "Something went wrong: %s" % e
            self._msay("failed", text)
            if kind == "match":
                self.ctx.loop.post(lambda: self.set(vm_match={"state": "failed", "text": text}))
        finally:
            if job == self._mjob:
                self._mbusy = False

    def _ready_run(self, job, modes, slug):
        """A Try it run that carries this video mode: the one up, or a new one (built and booted)."""
        live = self._ui(modes._tryit_live_now)
        if live and slug in (live.get("codes") or []) and not self._built_since(live):
            return live
        if self._ui(lambda: bool(modes._running_fn())):
            self._msay("building", "The game on the emulator has %s: stopping it to build this one in..." % (
                "an older build of this video mode" if live and slug in (live.get("codes") or []) else
                "no copy of this video mode"))
            self._stop_emulator(job)
        if not self._ui(lambda: modes._tryit_working):
            self._modes_know_the_game(modes)
            self._ui(modes.on_try)
        t0, last = time.time(), None
        while time.time() - t0 < TRY_WAIT_S:
            if job != self._mjob:
                raise MachineError("Stopped.")
            st = self._ui(lambda: dict(modes._tryit))
            now = (st.get("state"), st.get("reason") or "")
            if now != last:
                last = now
                words = (st.get("reason") or "").strip() or {"starting": "Starting the emulator..."}.get(
                    st.get("state"), "Building the card...")
                self._msay("booting" if st.get("state") == "starting" else "building",
                           "Try it: " + (words or st.get("state") or ""))
            if st.get("state") == "live" and self._ui(modes._tryit_live_now):
                break
            if st.get("state") == "failed":
                raise MachineError("Try it did not start: %s" % (st.get("reason") or st.get("state")))
            time.sleep(1.0)
        else:
            raise MachineError("Try it took too long to start.")
        live = self._ui(modes._tryit_live_now)
        if not live or slug not in (live.get("codes") or []):
            raise MachineError("The game that started does not carry %s: is it on this project's card?" % slug)
        return live

    def _stop_emulator(self, job, seconds=180):
        emu = self.window.service("emulate")
        if emu is None or not callable(getattr(emu, "stop", None)):
            raise MachineError("The emulator is running and this app cannot stop it: stop it on the Emulate tab.")
        self._ui(emu.stop)
        modes = self._modes()
        t0 = time.time()
        while time.time() - t0 < seconds:
            if job != self._mjob:
                raise MachineError("Stopped.")
            if not self._ui(lambda: bool(modes._running_fn())):
                time.sleep(2)
                return
            time.sleep(1)
        raise MachineError("The emulator did not stop: stop it on the Emulate tab, then try again.")

    def _modes_know_the_game(self, modes):
        """The Modes tab reads its project's game when it is shown; the editor's button may come first (the tab
        never opened this session): read it now and wait for the answer (the card's title is read off the loop)."""
        same = lambda a, b: os.path.normcase(os.path.normpath(a or "")) == os.path.normcase(os.path.normpath(b or ""))  # noqa: E731
        if not same(self._ui(lambda: modes.project()), self._project):
            raise MachineError("The Modes tab has another project open; open this one there first.")
        self._ui(modes.refresh)
        t0 = time.time()
        while time.time() - t0 < 60:
            prof, why = self._ui(lambda: (getattr(modes, "_profile", None), getattr(modes, "_no_port", "") or ""))
            if prof is not None:
                return
            if why and time.time() - t0 > 10:
                raise MachineError(why)
            time.sleep(0.5)

    def _built_since(self, live):
        """The video mode changed since it was last built for the machine (its build stamp's digest, written when
        Try it built it, is not what the mode is now): the run up has the old one, so Try it builds it again."""
        from ..plugins.stern import video_mode_build as VMB
        folder, slug = self._mode_dir(), self._code_slug()
        try:
            with open(os.path.join(folder, VMB.GEN_DIR, VMB.STAMP), encoding="utf-8") as f:
                old = json.load(f).get("digest")
        except (OSError, ValueError):
            return True
        return old not in (VMB.digest(folder, slug, True), VMB.digest(folder, slug, False))

    def _machine_run(self, job, modes, kind, rec, steps):
        slug = self._code_slug()
        self._ready_run(job, modes, slug)

        def tryit(*a, timeout=120):
            ok, out = modes._run(modes._rig_cmd("modes/tryit.sh", *[str(x) for x in a]), timeout=timeout)
            return ok, out or ""

        # the recording (or none: the cabinet's buttons)
        if rec:
            path = os.path.join(self._tmpdir(), "machine_%s.inputs" % slug)
            with open(path, "wb") as f:
                f.write(rec["bytes"])
            ok, out = tryit("replay", slug, modes._linux_path(path), int(rec.get("seed") or 1),
                            int(rec.get("level") or 0), int(rec.get("audio_offset") or 0), *steps)
        else:
            ok, out = tryit("noreplay", slug)
        if not ok:
            raise MachineError("Could not hand the machine the recording: %s" % out.strip()[-300:])
        ok, log0 = tryit("modelog", 0)
        _lines, offset = log_since(log0, 0)
        # start it: a game first when there is none
        self._msay("starting", "Starting %s in the game..." % (self._doc or {}).get("title", slug))
        began = None
        for attempt in range(4):
            if job != self._mjob:
                raise MachineError("Stopped.")
            tryit("start-code", slug)
            began, offset, lines = self._wait_log(tryit, offset, slug, r"vm %s: (begins|not started)" % re.escape(slug), 40)
            if began and "begins" in began:
                break
            self._msay("starting", "No game in play: starting one (a coin, Start, the ball plunged)...")
            tryit("game", timeout=180)
            time.sleep(20)
        if not began or "begins" not in began:
            raise MachineError("The game would not start the video mode: %s" % ((began or "no answer")[-200:]))
        text = "Playing on the machine: %s." % ("the recording" if rec else "press the flipper buttons and Action")
        self._msay("playing", text)
        # its play: holds (the match check's shots), its cost lines, its end
        stats, end, shots = {}, None, {}
        cap = (len(rec["bytes"]) / 60.0 if rec else 600) + 180 + 20 * len(steps)
        t0 = time.time()
        while time.time() - t0 < cap and end is None:
            if job != self._mjob:
                raise MachineError("Stopped.")
            ok, out = tryit("modelog", offset)
            lines, offset = log_since(out, offset)
            if kind != "match":                           # a match's holds stall its clock: not the mode's cost
                stats = stats_of(lines, stats)
            for ln in lines:
                m = re.search(r"vm %s: held at step (\d+)" % re.escape(slug), ln)
                if m and self._match_dir:
                    n = int(m.group(1))
                    self._msay("playing", "Held at step %d: taking the machine's frame..." % n, stats=stats)
                    time.sleep(1.5)                       # two of the machine's frames at least
                    png = os.path.join(self._match_dir, "rig_%05d.png" % n)
                    tryit("shot", modes._linux_path(png), timeout=60)
                    shots[n] = os.path.isfile(png)
                    tryit("go", slug)
                m = END_RE.search(ln)
                if m and ("vm %s:" % slug) in ln:
                    end = {"steps": int(m.group(1)), "hash": m.group(2), "outcome": int(m.group(3)),
                           "score": int(m.group(4)), "why": m.group(5)}
            if end is None:
                time.sleep(1.0)
        time.sleep(2)
        ok, out = tryit("modelog", offset)          # the summary line comes just after END
        if kind != "match":
            stats = stats_of(log_since(out, offset)[0], stats)
        if rec:
            tryit("noreplay", slug)
        if end is None:
            raise MachineError("The machine did not finish the play in time.")
        same = bool(rec and rec.get("hash")) and end["hash"] == rec.get("hash") and \
            (not rec.get("steps") or end["steps"] == int(rec["steps"]))
        words = {1: "won", 0: "lost"}.get(end["outcome"], end["why"])
        if rec and rec.get("hash"):
            text = ("The machine played the recording to the same end as the app: %s, %d steps, score %s." %
                    (words, end["steps"], "{:,}".format(end["score"])) if same else
                    "The machine's play ended differently from the app's: %s at %d steps (hash %s, the app's %s)." %
                    (words, end["steps"], end["hash"], rec.get("hash")))
        else:
            text = "The play on the machine ended: %s, %d steps, score %s." % (words, end["steps"],
                                                                           "{:,}".format(end["score"]))
        self._msay("ended", text, stats=stats, end=end, same=same)
        if kind == "match":
            self._match_finish(steps, shots, end, rec, same, stats)

    def _wait_log(self, tryit, offset, slug, pat, seconds):
        t0 = time.time()
        while time.time() - t0 < seconds:
            ok, out = tryit("modelog", offset)
            lines, offset = log_since(out, offset)
            for ln in lines:
                if re.search(pat, ln):
                    return ln, offset, lines
            time.sleep(1.0)
        return None, offset, []

    def _match_finish(self, steps, shots, end, rec, same, stats):
        d = self._match_dir
        rows, ok_all = [], same
        for s in steps:
            a = os.path.join(d, "app_%05d.png" % s)
            b = os.path.join(d, "rig_%05d.png" % s)
            if not os.path.isfile(b):
                rows.append({"step": s, "ok": False, "text": "The machine's frame was not taken."})
                ok_all = False
                continue
            r = M.compare(a, b)
            pair = M.side_by_side(a, b, r, os.path.join(d, "pair_%05d.png" % s), step=s)
            rows.append({"step": s, "ok": r["ok"], "mean": r["mean"], "areas": r["areas"], "pair": pair,
                         "text": "same within tolerance" if r["ok"] else "%d area(s) differ" % len(r["areas"])})
            ok_all = ok_all and r["ok"]
        n_bad = sum(1 for r in rows if not r["ok"])
        if ok_all:
            text = "The machine matches the app: %d frame(s) the same within tolerance, and the same end." % len(rows)
        elif not same:
            text = "The machine's play ended differently from the app's, so its frames cannot match."
        else:
            text = "%d of %d frame(s) differ on the machine: the marked areas are what it draws differently." % (
                n_bad, len(rows))
        res = {"state": "done", "ok": ok_all, "text": text, "steps": rows, "end": end, "same_end": same,
               "app_hash": (rec or {}).get("hash") or "", "stats": stats, "folder": d,
               "made": time.strftime("%Y-%m-%d %H:%M:%S")}
        with open(os.path.join(d, "result.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(res, f, indent=1)
        self.ctx.loop.post(lambda: self.set(vm_match=res))
