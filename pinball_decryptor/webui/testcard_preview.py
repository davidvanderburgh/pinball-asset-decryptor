"""PAD-2726: the live preview on the Test card tab - the test card's own menu program, run on this PC over the
list's files (tools/spike2_emu/testcard_preview.sh), worked with the machine's buttons.

Nothing here draws the menu.  The program sends each part of its screen that changed; this keeps the whole screen
and hands it to the page as pictures (``frame``, the /testcard route), passes key presses on, and plays the sounds
the program says it starts.
"""
import hashlib
import io
import json
import os
import queue
import shutil
import subprocess
import threading
import time

from . import testcard_core as tc

SIZES = {"s2": (1360, 768), "s3": (1920, 1080)}
#: the page's names for the buttons -> input_pipe.c's letters
KEYS = {"left": "L", "right": "R", "start": "S", "action": "A", "select": "E", "next": "P", "prev": "M", "back": "B"}
#: the least time between two changes of the buttons: the menu wants two samples 16 ms apart to agree
KEY_GAP = 0.05
#: the list is still changing (files being ticked one after another): started again once it has been still this long
RESTART_AFTER = 0.6
#: more than one picture within this many seconds is a clip playing: sent as JPEG, and as a PNG once it rests
MOVING = 0.25


class Preview:
    """One running preview.  Every method may be called from any thread; *changed* is called when ``state`` does."""

    def __init__(self, changed, home, argv, audio=None, log=None, path=lambda p: p):
        """*home()* makes the folder the files go in; *argv(look, sounds, specs)* is the command line, and may
        raise with a sentence for the user; *audio()* makes the player; *path()* is a path as the command reads it."""
        self._changed, self._home_fn, self._argv, self._audio_fn = changed, home, argv, audio
        self._path = path
        self._log = log or (lambda _m: None)
        self._cv = threading.Condition()
        self._run = 0                   # the run that counts; a thread of an older one stops by itself
        self._proc = None
        self._img = None
        self._seq = 0
        self._at = (0.0, 0.0)           # when the last two pictures came
        self._home = None
        self._staged = {}
        self._stage_lock = threading.Lock()
        self._keys = None
        self._sounds = queue.Queue()
        self._player = None
        self._gain = (50, False)
        self.state = {"on": False, "ready": False, "step": "", "error": "", "notes": [], "look": "s2", "id": 0}

    # ---- starting and stopping ----------------------------------------------------------------------------
    def start(self, items, look):
        """Show *items* (the list, in the card's order); a preview already up is replaced, its picture kept until
        the new one draws."""
        proc, run = self._end()
        with self._cv:
            if self.state["look"] != look:
                self._img = None
            if not self.state["on"]:
                self._img = None
                self.state["id"] += 1
            self.state.update(on=True, ready=False, step="Getting the files ready", error="", notes=[], look=look)
        self._changed()
        threading.Thread(target=self._work, args=(run, list(items), look, proc), daemon=True,
                         name="testcard-preview").start()

    def stop(self):
        proc, _run = self._end()
        with self._cv:
            was = self.state["on"]
            self.state.update(on=False, ready=False, step="", error="", notes=[])
            self._img = None
            self._cv.notify_all()
        if proc is not None:
            threading.Thread(target=self._reap, args=(proc,), daemon=True).start()
        if was:
            self._changed()

    def close(self):
        """The app goes: nothing stays running and no file stays behind."""
        proc, _run = self._end()
        with self._cv:
            self.state.update(on=False, ready=False)
            self._cv.notify_all()
        if proc is not None:
            self._reap(proc)
        if self._player is not None:
            self._sounds.put(("end", None))
        if self._home:
            shutil.rmtree(self._home, ignore_errors=True)
            self._home = None
            self._staged = {}

    def _end(self):
        with self._cv:
            self._run += 1
            proc, self._proc = self._proc, None
            keys, self._keys = self._keys, None
            run = self._run
        if keys is not None:
            keys.put(None)
        self._sounds.put(("play", None))
        return proc, run

    @staticmethod
    def _reap(proc):
        """The end of its standard input ends the menu; one that does not take it is killed."""
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    def _say(self, run, **kw):
        with self._cv:
            if run != self._run:
                return False
            self.state.update(kw)
            self._cv.notify_all()
        self._changed()
        return True

    def _work(self, run, items, look, old):
        try:
            if old is not None:
                self._reap(old)
            live = lambda: run == self._run                                         # noqa: E731
            specs, notes = self._stage(items, look, live)
            if not live():
                return
            sounds = os.path.join(self._home, "sounds%d" % run)
            os.makedirs(sounds, exist_ok=True)
            self._say(run, notes=notes, step="Starting the menu")
            argv, flags = self._argv(look, sounds, specs)
            self._log("$ " + str(argv[-1]))
            proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    creationflags=flags)
        except Exception as exc:                                                    # noqa: BLE001
            self._say(run, step="", error=str(exc) or type(exc).__name__)
            return
        keys = queue.Queue()
        with self._cv:
            ours = run == self._run
            if ours:
                self._proc, self._keys = proc, keys
        if not ours:
            self._reap(proc)
            return
        said = []
        err = threading.Thread(target=self._read_log, args=(run, proc, said), daemon=True)
        err.start()
        threading.Thread(target=self._send_keys, args=(proc, keys), daemon=True).start()
        self._read_screen(run, proc, look, sounds)
        rc = proc.wait()
        err.join(2)
        for f in (proc.stdout, proc.stderr):
            f.close()
        shutil.rmtree(sounds, ignore_errors=True)
        if run == self._run:                                    # it ended by itself
            why = next((t for t in reversed(said) if t.startswith("error: ")), "")[7:]
            self._say(run, ready=False, step="", error=why or "The menu program stopped (exit %s)." % rc)
            self._sounds.put(("play", None))

    # ---- the files ----------------------------------------------------------------------------------------
    def _stage(self, items, look, live):
        """The items as the card builder gets them (testcard_core.stage), each made once while the app runs."""
        staged, notes = [], []
        with self._stage_lock:
            if self._home is None:
                self._home = self._home_fn()
            for it in items:
                if not live():
                    break
                key = self._item_key(it, look)
                got = self._staged.get(key)
                if got is None or not all(os.path.isfile(p) for p in (got[1],) + got[3:] if p):
                    said = []
                    made = tc.stage([it], os.path.join(self._home, key), None, log=said.append,
                                    cancel=lambda: not live(),
                                    clips=look != "s3")  # parity: Spike 3 test card has no clips
                    if not made:
                        if live():
                            notes.append(next((m[len("test card: "):] for m in said if "left out" in m),
                                              "%s left out" % it.label))
                        continue
                    got = self._staged[key] = tuple(made[0])
                staged.append((got[0], got[1], it.label) + got[3:])
        return tc.test_specs(staged, self._path), notes

    @staticmethod
    def _item_key(it, look):
        d = it.to_json()
        d.pop("label", None)                                    # a new name makes no new file
        of = [tc._stamp(it.path)] + ([tc._stamp(os.path.join(it.project, n)) for n in (
            ".staged_changes.json", os.path.join("images", "scene_textures", "scene_tree.json"))]
            if it.project else [])
        return hashlib.sha1(json.dumps([look, d, of], sort_keys=True, default=str).encode("utf-8")).hexdigest()[:20]

    # ---- what the program says ----------------------------------------------------------------------------
    def _read_log(self, run, proc, said):
        for raw in proc.stderr:
            line = raw.decode("utf-8", "replace").rstrip()
            if line.startswith("[tcpreview] "):
                line = line[len("[tcpreview] "):]
                said.append(line)
                if line.startswith("step "):
                    self._say(run, step=line[5:])
                elif line.startswith("left out "):
                    self._say(run, notes=self.state["notes"] + [line[9:] + " (left out)"])
            self._log(line)

    def _read_screen(self, run, proc, look, sounds):
        from PIL import Image
        size = SIZES[look]
        canvas = Image.new("RGB", size)
        first = True
        out = proc.stdout
        while True:
            line = out.readline()
            if not line:
                return
            what, _, rest = line.decode("utf-8", "replace").rstrip("\n").partition(" ")
            if what == "F":
                x, y, w, h = (int(v) for v in rest.split())
                data = out.read(w * h * 4)
                if len(data) != w * h * 4:
                    return
                part = Image.frombuffer("RGB", (w, h), data, "raw", "RGBX", 0, 1)
                with self._cv:
                    if run != self._run:
                        return
                    canvas.paste(part, (x, y))
                    self._img = canvas
                    self._seq += 1
                    self._at = (self._at[1], time.monotonic())
                    self._cv.notify_all()
                if first:
                    first = False
                    self._say(run, ready=True, step="")
            elif what in ("P", "Q") and run == self._run:
                self._sounds.put(("play", os.path.join(sounds, os.path.basename(rest)) if what == "P" else None))
                self._ensure_player()

    # ---- the buttons --------------------------------------------------------------------------------------
    def key(self, name, down):
        """A button goes down or comes up."""
        letter = KEYS.get(name)
        keys = self._keys
        if letter is None or keys is None:
            return False
        keys.put((letter, 1 if down else 0))
        return True

    @staticmethod
    def _send_keys(proc, keys):
        """In the order they came, KEY_GAP apart: a press let go of at once is still a press."""
        while True:
            got = keys.get()
            if got is None:
                return
            try:
                proc.stdin.write(b"sw %s %d\n" % (got[0].encode(), got[1]))
                proc.stdin.flush()
            except (OSError, ValueError):
                return
            time.sleep(KEY_GAP)

    # ---- the sounds ---------------------------------------------------------------------------------------
    def volume(self, level, muted):
        """*level* 0-100 and whether it is muted."""
        self._gain = (level, bool(muted))
        self._sounds.put(("volume", None))

    def _ensure_player(self):
        if self._player is None and self._audio_fn is not None:
            self._player = threading.Thread(target=self._play, daemon=True, name="testcard-preview-sound")
            self._player.start()

    def _play(self):
        """One sound at a time, on a thread of its own: closing a sound device can take a moment, and the picture
        must not wait for it."""
        audio = self._audio_fn()
        playing = False
        while True:
            what, path = self._sounds.get()
            level, muted = self._gain
            if what == "volume":
                audio.set_volume(0 if muted else level)
                continue
            if playing:
                audio.stop()
                playing = False
            if what == "end":
                return
            # a newer one is already waiting: this one would only be cut off
            if path and self._sounds.empty() and os.path.isfile(path):
                audio.set_volume(0 if muted else level)
                audio.play(path)
                playing = True

    # ---- the pictures -------------------------------------------------------------------------------------
    def frame(self, last, timeout):
        """The next picture after number *last* -> (number, PNG or JPEG bytes); (last, None) when nothing changed in
        *timeout* seconds; None when the preview is off.  A clip goes as JPEG, which is quick; the picture it (or a
        menu) comes to rest on as a PNG, which is exact."""
        end = time.monotonic() + timeout
        with self._cv:
            while True:
                if not self.state["on"]:
                    return None
                now = time.monotonic()
                resting = self._at[1] + MOVING - now
                if self._img is not None and self._seq:
                    exact = resting <= 0 or self._at[1] - self._at[0] > MOVING
                    number = self._seq * 2 + (1 if exact else 0)
                    if number > last:
                        img = self._img.copy()
                        break
                wait = end - now
                if wait <= 0:
                    return last, None
                self._cv.wait(min(wait, resting) if resting > 0 else wait)
        buf = io.BytesIO()
        if exact:
            img.save(buf, "PNG", compress_level=1)
        else:
            img.save(buf, "JPEG", quality=90, subsampling=0)
        return number, buf.getvalue()
