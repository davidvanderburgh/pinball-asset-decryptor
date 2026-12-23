"""See it in the game (PAD-2289): from a sound, clip or picture to the moment it plays.

The shared half: what a maker's adapter answers (:class:`Plan`) and the words the app says. An
adapter turns one project file into the ways the running game can be brought to it, best first:

* :data:`MODE`       the game's own mode that plays it is started, so it comes up where it belongs
* :data:`DIRECT`     the game is asked to play that one sound or clip by itself, over a game
* :data:`OVER_GAME`  the app plays the project's file over a game, on a maker whose games have no
  way to be asked for one of their own assets

The Stern adapter is ``plugins/stern/see_in_game.py``; the run is driven by
``webui/see_in_game.py``.
"""
from dataclasses import dataclass, field

MODE, DIRECT, OVER_GAME = "mode", "direct", "over_game"

#: the kinds of asset, by the tab they are on, and what the app calls one
AUDIO, VIDEO, IMAGE = "audio", "video", "image"
NOUN = {AUDIO: "sound", VIDEO: "clip", IMAGE: "picture"}

#: the menu entry, on every tab
MENU_LABEL = "See it in the game"
MENU_TIP = ("Starts the emulator with your edits and plays this in a running game, in the mode that "
            "uses it when the app knows which one.")
#: the same on a maker whose games play the app's copy of the file over a game (OVER_GAME)
MENU_TIP_OVER = "Starts the game in the emulator, starts a ball and plays this over it."


@dataclass(frozen=True)
class Target:
    """One way to bring the running game to the asset. *args* is the maker's own request."""
    how: str
    label: str
    args: tuple = ()


@dataclass
class Plan:
    """What the app can do for one asset: *targets* best first, or *why* there are none."""
    kind: str
    rel: str
    name: str
    targets: list = field(default_factory=list)
    why: str = ""
    scene: str = ""          # a picture: the screen it is on

    @property
    def noun(self):
        return NOUN.get(self.kind, "asset")


def verb(kind):
    return "hear" if kind == AUDIO else "see"


def started_text(plan, target):
    """What the app says while it waits for the asset after *target* started."""
    if target.how == MODE:
        if plan.kind == IMAGE:
            return "%s started. The picture is on one of this mode's screens%s." % (
                target.label, " (%s)" % plan.scene if plan.scene else "")
        return "%s started. Waiting for the %s to play…" % (target.label, plan.noun)
    return "Playing the %s in the game…" % plan.noun


def seen_text(plan, target):
    if target.how == MODE:
        return "%s is playing now, in %s." % (plan.name, target.label)
    return "%s is playing now, over the game." % plan.name


def missed_text(plan):
    return "The game did not play %s. Click See it in the game again to retry." % plan.name
