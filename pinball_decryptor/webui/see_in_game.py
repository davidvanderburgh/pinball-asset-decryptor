"""PAD-2289: "See it in the game" - from a sound, clip or picture row to the running game playing it.

One entry in the right-click menu of the Audio, Video and Images tabs (:func:`menu_entry`,
:func:`go`), and the run behind it, mixed into the
Stern Emulate tab (:class:`SeeInGameMixin`; the other makers' is see_over_game.py): work out what plays the asset
(``plugins/stern/see_in_game.py``), start the emulator with the project's edits unless it is up,
put a game in play, start the mode that plays it, and watch the game's own log for the asset. A
mode that has not played it in :data:`MODE_SEEN_S` seconds (it waits for a shot, or picks another
clip) is followed by the game being asked for that one sound or clip, so a click ends with the
asset playing either way.

A click while one is waiting takes its place. Nothing here stops or restarts a run: an emulator
that is up on the project's card is used as it is, and the text says when it lacks the last edits.
"""
import dataclasses
import os
import re
import threading
import time

from ..core import see_in_game as SIG
from .emulate_modestart import BUSY
from .tabs.base import rpc

#: how long a started mode has to play the asset by itself, and the direct request to be seen
MODE_SEEN_S = 15.0
DIRECT_SEEN_S = 15.0
#: how long one request waits for the runtime's answer, and all the tries together (a cold boot
#: answers when the game program is up; an attract clip can hold Start back)
ANSWER_S = 8.0
IN_PLAY_S = 25.0
COIN_POLL_S = 1.0
TRIES_S = 420.0

#: the runtime's words when nobody started a game in time (sdk/pad_mode_runtime.c)
NO_GAME = "no game was put in play"

TEXT_FINDING = "Finding what plays %s…"
TEXT_STARTING = "Starting the emulator with your edits. %s plays when the game is up."
TEXT_BOOTING = "Waiting for the game to start up…"
TEXT_COIN = "Starting a game first…"
TEXT_ASKING = "Starting %s…"
TEXT_EXTRACTING = "The Extract is still running. Try again when it is done."
TEXT_OTHER_CARD = ("The emulator is running another card. Stop it, then click See it in the game again.")
TEXT_STOPPING = "The emulator is still stopping. Try again in a moment."
TEXT_NO_START = "The emulator did not start. The log below says why."
TEXT_ENDED = "The emulator stopped before %s played."
TEXT_NO_ANSWER = "The game did not answer. Restart the emulator and try again."
TEXT_STALE = "The emulator started before your last edits. Stop it and click again to include them."


def offered(mfr):
    """Whether *mfr* (its picked era included) can bring its running game to one asset."""
    return service_of(mfr) != ""


def service_of(mfr):
    """The Emulate tab that shows one of *mfr*'s assets in the game, or ""."""
    # parity: dispatch, each maker's games are asked in their own way (see_over_game.py has the others)
    if getattr(mfr, "key", "") == "stern" and (getattr(mfr, "_era", "") or "") == "spike2":
        return "emulate"
    from . import see_over_game
    maker = see_over_game.adapter(mfr)
    return maker.service if maker is not None else ""


def _tab(window):
    """``(name, service)`` of the Emulate tab for the picked maker, the service None without one."""
    name = service_of(window.current_mfr)
    return name, (window.service(name) if name else None)


def menu_entry(window):
    """The menu row for a single asset, or None where the platform has none. It is always live:
    what plays the asset is worked out at the click, and the Emulate tab says so if nothing does."""
    name, emu = _tab(window)
    if emu is None:
        return None
    from . import see_over_game
    over = see_over_game.adapter(window.current_mfr) is not None
    return {"label": SIG.MENU_LABEL, "tip": SIG.MENU_TIP_OVER if over else SIG.MENU_TIP}


def go(window, kind, rel, project, edited=False):
    """The menu entry's click (on the UI loop)."""
    name, emu = _tab(window)
    if emu is None or not project:
        return False
    window.select_tab(name)
    from ..core.extract_feed import active_feed
    if active_feed(project) is not None:        # PAD-2280: the tabs list files the Extract has yet to write
        return emu._see_begin(os.path.splitext(os.path.basename(rel))[0], run=lambda alive, say: TEXT_EXTRACTING)
    return emu.see_asset(kind, rel, project, edited)


class SeeCard:
    """The "See it in the game" card of any Emulate tab: one wait at a time, its text and its Cancel."""

    def _see_init(self):
        self._see_token = 0
        self.set(see=None)

    def _see_picks(self):
        """``{(kind, rel): replacement path}``: what is assigned on the Replace tabs now. A pick is
        written to the project by a Start, so the project alone does not show a newer one."""
        out = {}
        for kind, attr in ((SIG.AUDIO, "_assign"), (SIG.VIDEO, "_assign"), (SIG.IMAGE, "_assignments")):
            svc = self.window.service({SIG.IMAGE: "images"}.get(kind, kind))
            picks = {r: p for r, p in (getattr(svc, attr, None) or {}).items() if p}
            out.update({(kind, r): p for r, p in picks.items()})
            # PAD-2290: the same file with "Sharpen with AI" ticked is another edit
            out.update({(kind, r, "sharpen"): True for r in getattr(svc, "_sharp", None) or () if r in picks})
        return out

    @rpc
    def see_dismiss(self):
        """The strip's Cancel / Close: the wait ends, the emulator is left as it is."""
        self._see_token += 1
        self.set(see=None)
        return True

    def _see_show(self, token, text, busy):
        if token == self._see_token:
            self.set(see={"text": text, "busy": busy})

    def _see_call(self, fn, *args):
        """*fn* run on the UI loop, its answer waited for."""
        done, got = threading.Event(), []

        def run():
            try:
                got.append(fn(*args))
            finally:
                done.set()
        self._post(run)
        done.wait(60)
        return got[0] if got else None

    def _see_begin(self, name, *args, run=None):
        """A click on *name*: a wait already going on is dropped for it, and ``_see_run`` (or *run*) gets *args*."""
        self._see_token += 1
        self._see_show(self._see_token, TEXT_FINDING % name, True)
        threading.Thread(target=self._see_work, args=(self._see_token, run or self._see_run) + args, daemon=True,
                         name="emulate-see-in-game").start()
        return True

    def _see_work(self, token, run, *args):
        def alive():
            return token == self._see_token

        def say(text, busy=True):
            self._post(self._see_show, token, text, busy)

        try:
            text = run(alive, say, *args)
        except Exception as exc:                         # noqa: BLE001 - said on the strip
            self._log("[emulate] See it in the game: %s" % exc)
            text = "This could not be shown in the game: %s" % exc
        if alive() and text:
            self._log("[emulate] See it in the game: %s" % text)
            say(text, False)


class SeeInGameMixin(SeeCard):
    """Mixed into the Emulate tab service (tabs/emulate.py), beside EmulateModeStartMixin."""

    def _see_init(self):
        super()._see_init()
        self._see_spike3 = None
        self._see_clips_from = 0
        self._see_ran = {}                   # the picks this run was started with

    def _see_started(self):
        """A run is starting (tabs/emulate.py): remember the picks it gets."""
        self._see_ran = self._see_picks()
        if self._see_spike3 is not None:
            self._see_spike3._see_rig_starting()

    def see_asset(self, kind, rel, project, edited=False):
        """Bring the game to *rel*; a wait already going on is dropped for it."""
        # parity: dispatch, a Spike 3 card gets the asset as a small mode of its own (see_over_game.py)
        if (getattr(self.window.current_mfr, "_era", "") or "") == "spike3":
            from . import see_over_game
            if self._see_spike3 is None:
                self._see_spike3 = see_over_game.Spike3Run(self)
            return self._see_spike3.see_asset(kind, rel, project, edited)
        picks = self._see_picks()
        repicked = any(picks.get(k) != self._see_ran.get(k) for k in ((kind, rel), (kind, rel, "sharpen")))
        return self._see_begin(os.path.splitext(os.path.basename(rel))[0], kind, rel, project, bool(edited), repicked)

    # -- on the loop ---------------------------------------------------
    def _see_launch(self, card, project):
        """``(why not, reused)``: the emulator up, or on its way, on the project's card with its edits."""
        if self._stopping:
            return TEXT_STOPPING, False
        if self._last_up or self._starting or self._launched():
            same = os.path.normcase(os.path.abspath(self._card() or ".")) == os.path.normcase(os.path.abspath(card))
            return ("", True) if same else (TEXT_OTHER_CARD, True)
        self.emulate_card_var.set(card)
        if not self.emulate_overrides_var.get():
            self.emulate_overrides_var.set(True)
        self._last_refusal = ""
        self.start()
        return "", False

    # -- on the worker -------------------------------------------------
    def _see_resolve(self, project, kind, rel, cancel):
        from ..plugins.stern import see_in_game as SSG
        return SSG.resolve(project, kind, rel, cancel=cancel)

    def _see_run(self, alive, say, kind, rel, project, edited, repicked=False):
        card, plan = self._see_resolve(project, kind, rel, lambda: not alive())
        if not alive():
            return ""
        if not plan.targets:
            return plan.why
        why, reused = self._see_call(self._see_launch, card, project) or (TEXT_NO_START, False)
        if why:
            return why
        if not reused:
            say(TEXT_STARTING % plan.name)
        why = self._see_wait_up(alive)
        if why:
            return why
        stale = reused and edited and (repicked or self._see_stale(project))
        text = self._see_play(alive, say, plan, project)
        return "%s %s" % (text, TEXT_STALE) if text and stale else text

    def _see_game_up(self):
        """Whether the game itself runs. ``_last_up`` is True as soon as any part of the rig does,
        and copying a card onto the rig is a part of it that can take half an hour."""
        return bool(self._last_up) and (self._last_info or {}).get("running") == "1"

    def _see_wait_up(self, alive):
        """Until the run is up: "" then, else why it never will be. A first start copies the card
        and converts the edits, so there is no time limit while the tab is busy with it."""
        idle = 0
        while alive():
            if self._see_game_up():
                return ""
            busy = self._last_up or self._starting or self._stopping or self._launched() or self._preparing is not None
            idle = 0 if busy else idle + 1
            if idle >= 4:
                return self._start_error or getattr(self, "_last_refusal", "") or TEXT_NO_START
            time.sleep(1.0)
        return ""

    def _see_stale(self, project):
        """Whether the run that is up lacks edits of *project*."""
        from ..plugins.stern import engine
        from . import emulate_rig as rig
        ran = self._live_set
        if not ran or os.path.normcase(os.path.abspath(ran["assets"])) != os.path.normcase(os.path.abspath(project)):
            return True
        had = str((engine.read_override_manifest(ran["out"]) or {}).get("assets_fingerprint") or "")
        return had != rig.assets_fingerprint(project)

    def _see_play(self, alive, say, plan, project):
        why = ""
        from ..plugins.stern import see_in_game as SSG
        moved = SSG.run_moved(self._live_set)       # PAD-2710
        seen = None if plan.kind == SIG.IMAGE else SSG.heard_reader(project, plan.kind, plan.rel, moved)
        for target in plan.targets:
            state, line, since = self._see_request(
                alive, say, dataclasses.replace(target, args=SSG.moved_args(target.args, moved)) if moved else target)
            if not alive():
                return ""
            if state == "ended":
                return TEXT_ENDED % plan.name
            if state != "started":
                why = line or TEXT_NO_ANSWER
                if not line:                             # no runtime to ask for the next one either
                    return why
                self._log("[emulate] See it in the game: %s" % line)
                continue
            self._log("[emulate] %s" % line)
            if plan.kind == SIG.IMAGE:
                return SIG.started_text(plan, target)
            say(SIG.started_text(plan, target))
            if self._see_seen(alive, seen, since, target):
                return SIG.seen_text(plan, target)
            why = SIG.missed_text(plan)
        return why if why.startswith("The game") else "%s did not come up: %s." % (
            plan.name, why.split(" not started - ", 1)[-1].rstrip("."))

    def _see_request(self, alive, say, target):
        """Ask the runtime for *target* until it says yes or no: ``(state, line, since)``, *since*
        where its answers begin in mode.log; ``("ended", "", 0)`` when the run went down."""
        end, busy = time.monotonic() + TRIES_S, False
        while alive() and time.monotonic() < end:
            if not (self._last_up or self._launched()):
                return "ended", "", 0
            say(TEXT_BOOTING if busy else TEXT_ASKING % target.label)
            self._see_clips_from = self._see_clip_end()
            ok, out = self._gms_tryit("startmode", *target.args)
            m = re.search(r"@@modelog (\d+)", out) if ok else None
            busy = BUSY in out                   # the rig saves its boot, or loads a saved one: not now
            if m is None:
                time.sleep(3.0)
                continue
            since = int(m.group(1))
            state, line = self._gms_answer(since, ANSWER_S)
            if state == "waiting":
                # a game still booting takes no coin yet, so the start is tried again until one is in play
                state = ""
                while not state and alive() and self._last_up and time.monotonic() < end:
                    say(TEXT_COIN)
                    self._see_clips_from = self._see_clip_end()   # not a clip of the attract show
                    state, line = self._see_coin(since)
                if state == "refused" and NO_GAME in line:
                    continue                        # the runtime's own wait ran out: ask again
            elif not state:
                say(TEXT_BOOTING)
            if state:
                return state, line, since
        return "", "", 0

    def _see_coin(self, since):
        """Start a game and give the runtime's answer. The mode starts with the ball, while the command
        that plunges it can go on for a minute more, so the log is watched in the meantime."""
        want, done = ("started", "refused"), threading.Event()

        def coin():
            try:
                self._gms_tryit("game", timeout=120)
            finally:
                done.set()

        threading.Thread(target=coin, daemon=True).start()
        while not done.wait(COIN_POLL_S):
            state, line = self._gms_answer(since, 0.0, want=want)
            if state == "started":
                return state, line
        return self._gms_answer(since, IN_PLAY_S, want=want)

    def _see_clip_end(self):
        """Where the video host's log ends now, so only clips asked for after this count."""
        ok, out = self._gms_tryit("heard", "end", "end", timeout=30)
        m = re.search(r"@@cliplog (\d+)", out) if ok else None
        return int(m.group(1)) if m else 0

    def _see_seen(self, alive, seen, since, target):
        """Whether the asset came up: in the run's logs, or in the runtime's word on a direct request."""
        end = time.monotonic() + (MODE_SEEN_S if target.how == SIG.MODE else DIRECT_SEEN_S)
        while alive() and self._last_up:
            ok, out = self._gms_tryit("heard", str(since), str(self._see_clips_from), timeout=30)
            if target.how == SIG.MODE:
                if ok and seen(out):
                    return True
            else:
                if ok and re.search(r"start a mode: .*(plays the recording asked for|is on the screen)", out):
                    return True
                if ok and re.search(r"start a mode: .*(was not played by the game|did not come up on the screen)", out):
                    return False
            if time.monotonic() >= end:
                return False
            time.sleep(0.7)
        return False
