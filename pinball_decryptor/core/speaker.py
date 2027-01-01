"""The machine as a speaker (PAD-2714): a phone plays its music through the cabinet while no game is on.

Shared by every maker's Network tab and card writer: the project's setting, the name the phone lists, and the two
receivers the card carries (resources/speaker, built by build-binaries.sh there): Shairport Sync for AirPlay, and
dlna-speaker for Android phones, which have no AirPlay (PAD-2802). How the music reaches
the game's own sound cards is each platform's (Stern Spike 2: plugins/stern/machine_speaker.py)."""
import hashlib
import os

#: the project sidecar's key: ``{"on": true, "name": "Godzilla"}``
STAGED_KEY = "speaker"
#: the files beside the runtime on the card
CFG_NAME, SCRIPT_NAME = "speaker.cfg", "speaker.sh"
RECEIVER_NAMES = ("shairport-sync", "dlna-speaker")
#: the receivers for each CPU the app can put it on, pinned
HASHES = {"armv7/shairport-sync": "352b67c26aa78bd465f3e1db7c09a966dc1f019dd0b364a2fe9d94b074cdad19",
          "armv7/dlna-speaker": "e9f71a999c7de03e13baa7f3d5716a2f055ee6c1b410e2457517af589c25ddc1"}

LABEL = "Speaker"
#: the longest name a phone is told, in bytes: mDNS allows 63 for the "<12 digits>@<name>" it goes out as
NAME_MAX = 50
DEFAULT_NAME = "Pinball"


def offered(mfr):
    """Whether *mfr*'s current platform can be a speaker."""
    # parity: Spike 2 first (PAD-2714). Another platform needs the mixing in its own runtime and a receiver for its CPU
    return getattr(mfr, "key", "") == "stern" and getattr(mfr, "_era", "") == "spike2"


class SpeakerError(ValueError):
    """The speaker cannot go on the card."""


def name_problem(name):
    """Why a phone cannot be told *name*, or ``""`` (an empty name is fine: the game's own is used)."""
    name = (name or "").strip()
    if any(ord(c) < 0x20 or ord(c) == 0x7f for c in name):
        return "The name has a character in it that cannot be shown."
    if "%" in name:
        return "The name cannot have a % in it."
    if len(name.encode("utf-8", "replace")) > NAME_MAX:
        return "The name is too long: use up to %d letters." % NAME_MAX
    return ""


def load(project):
    """``(on, name)`` from the project's sidecar; the name as typed (``""``: the game's own)."""
    if not project:
        return False, ""
    from . import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: off
        return False, ""
    if not isinstance(raw, dict):
        return False, ""
    return bool(raw.get("on")), raw.get("name") if isinstance(raw.get("name"), str) else ""


def save(project, on, name=None):
    """Ask (or stop asking) for it; *name* None keeps the one there was. Returns ``(on, name)`` as it was. The name
    stays when the tick goes off."""
    from . import staged_changes
    was = load(project)
    data = staged_changes.load(project)
    new = was[1] if name is None else (name or "").strip()
    if on or new:
        data[STAGED_KEY] = {"on": bool(on), "name": new}
    else:
        data.pop(STAGED_KEY, None)
    staged_changes.save(project, data)
    return was


def shown_name(name, title=""):
    """The name the phone lists: the owner's, else the game's title, cut to what fits."""
    for n in (name, title):
        n = " ".join((n or "").replace("%", "").split())
        if n:
            return n.encode("utf-8", "ignore")[:NAME_MAX].decode("utf-8", "ignore").strip()
    return DEFAULT_NAME


def _resources():
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources", "speaker")


def payload(cpu="armv7"):
    """``{name on the card: bytes}`` of the receivers and their script, checked against the pinned hashes."""
    want = {n: HASHES.get("%s/%s" % (cpu, n)) for n in RECEIVER_NAMES}
    if None in want.values():
        raise SpeakerError("this machine's computer has no speaker program in the app yet")
    out = {}
    try:
        for n in RECEIVER_NAMES:
            with open(os.path.join(_resources(), cpu, n), "rb") as f:
                out[n] = f.read()
        with open(os.path.join(_resources(), SCRIPT_NAME), "rb") as f:
            out[SCRIPT_NAME] = f.read().replace(b"\r\n", b"\n")
    except OSError as e:
        raise SpeakerError("the app's speaker files are missing (%s)" % e) from None
    if any(hashlib.sha256(out[n]).hexdigest() != want[n] for n in RECEIVER_NAMES):
        raise SpeakerError("the app's speaker program is not the one it shipped with: install the app again")
    return out
