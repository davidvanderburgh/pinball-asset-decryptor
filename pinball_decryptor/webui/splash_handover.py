"""The update window hands its animation over to the loading screen
(PAD-2753).

David: "The 'App updating window' should go away once the new app version
window is present and drawn on the screen and the animation can continue
there.  right now it is starting its own animation so it doesn't look well
choreographed".

One of these per run (Context.splash).  The page is given the update
window's room as it loads (:meth:`page`), draws its floor and says so
(:meth:`step`, "drawn"); the update window grows onto it and the answer is
where its ball is; once the page has the ball running it says "taken" and the
update window goes.  Without a room (a normal start, or an update from a
version before this) "drawn" is just the moment to close it.

The update window is asked to go once per run and no more: a second ask
means at once (core/update_splash).
"""

import json
import threading

from ..core import update_splash

MARKER = "<!--pad-room-->"

#: the page has asked for the app's state, so it is up; if its loading screen
#: has not said it is drawn this many seconds later it never will (no
#: worker, a script error), and the update window goes without it
FALLBACK_AFTER = 2.5

_SCRIPT = ("<script>window.padRoom = %s; "
           "document.documentElement.classList.add(\"pad-carry\");</script>")


class SplashHandover:
    def __init__(self):
        self._lock = threading.Lock()
        self._asked = False
        self._carried = False

    def _first(self):
        with self._lock:
            first, self._asked = not self._asked, True
            return first

    def page(self, html):
        """index.html with the update window's room in place of its marker,
        when there is one to carry on from."""
        room = None
        if not self._asked:
            try:
                room = update_splash.carry_room()
            except Exception:                           # noqa: BLE001
                room = None
        script = ""
        if room:
            data = json.dumps(room, separators=(",", ":"))
            # nothing in a value may close the script tag early
            script = _SCRIPT % data.replace("<", "\\u003c").replace(
                ">", "\\u003e")
        return html.replace(MARKER, script, 1)

    def step(self, payload):
        """The loading screen's two words, POST /api/splash: {"step":
        "drawn", "carry": true} answers {"ball": {...}} or {"ball": null},
        {"step": "taken"} closes the update window over the running ball."""
        step = payload.get("step") if isinstance(payload, dict) else None
        ball = None
        if step == "drawn" and self._first():
            if payload.get("carry"):
                ball = update_splash.hand_over()
                self._carried = ball is not None
            else:
                update_splash.dismiss()
        elif step == "taken" and self._carried:
            self._carried = False
            update_splash.let_go()
        return {"ok": True, "ball": ball}

    def page_seen(self):
        """The page asked for its state: from here on the update window goes
        even if the loading screen never says a word."""
        if self._asked or not update_splash.find_window():
            return
        timer = threading.Timer(FALLBACK_AFTER, self._fallback)
        timer.daemon = True
        timer.start()

    def _fallback(self):
        if self._first():
            update_splash.dismiss()
