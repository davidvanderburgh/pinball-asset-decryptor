"""The machine as a speaker (PAD-2714): a phone plays its music through the cabinet while no game is on.

Shared by every maker's Network tab and card writer: the project's setting, the name the phone lists, and the two
receivers the card carries (resources/speaker, built by build-binaries.sh there): Shairport Sync for AirPlay, and
dlna-speaker for Android phones, which have no AirPlay (PAD-2802). Over the
machine's Bluetooth (a USB adapter, or the machine's own where it has one) bt-speaker takes any phone's, which needs no
network. How the music reaches the game's own sound is each platform's (Stern Spike 2 and Spike 3:
plugins/stern/machine_speaker.py and the mode runtime; Jersey Jack: plugins/jjp/machine_speaker.py and jjp_speaker.c)."""
import hashlib
import os

#: the project sidecar's key: ``{"on": true, "name": "Godzilla", "bluetooth": true, "screen": false}``
STAGED_KEY = "speaker"
#: the files beside the runtime on the card
CFG_NAME, SCRIPT_NAME = "speaker.cfg", "speaker.sh"
RECEIVER_NAMES = ("shairport-sync", "dlna-speaker")
#: what Bluetooth adds to the card (:func:`bt_payload`): its receiver, and on Spike 2, whose system has none, the driver and firmware of the USB adapters
#: (core/bluetooth_rtl.py's, which the headphones plugin's card carries elsewhere)
BT_RECEIVER, BT_DRIVER = "bt-speaker", "btusb.ko"
BT_FIRMWARE = tuple("rtl%s_%s.bin" % (chip, part) for chip in ("8761bu", "8821c", "8822b", "8822cu", "8851bu")
                    for part in ("fw", "config"))
BT_NAMES = (BT_RECEIVER, BT_DRIVER) + BT_FIRMWARE
#: the receivers for each CPU the app can put it on, pinned
HASHES = {"armv7/shairport-sync": "352b67c26aa78bd465f3e1db7c09a966dc1f019dd0b364a2fe9d94b074cdad19",
          "armv7/dlna-speaker": "e9f71a999c7de03e13baa7f3d5716a2f055ee6c1b410e2457517af589c25ddc1",
          "armv7/bt-speaker": "1358e3ac74d635b3164d30ded69b998146ae7140a0ac4191f6e0d70574df158b",
          "aarch64/shairport-sync": "95520e9c4cc50036e9da29abd5a95c2e1345dc687afd92a840126ad4c03833af",
          "aarch64/dlna-speaker": "1fc98512036b800c71fbfdcde500db765037c6e71f6185b01cd0262c61deb1ce",
          "aarch64/bt-speaker": "6aaed3410e11824af1f719220479f02062390efc37b2696e0d1892736150ba64",
          "x86_64/shairport-sync": "4561b6a0e7a6a45bf650a039d88eec3eb7b190ca64f4e25fc6bb7dc836fd7ff2",
          "x86_64/dlna-speaker": "dfcb46bd0b7194feb91a688c3f1dd4d86ab0271bc6139963c2188f6ecb26d83b",
          "x86_64/bt-speaker": "4eee45dcb726f624d0f8503044c661018105c966ce8c7f6e551915700cae160f"}

LABEL = "Speaker"
#: the other ticks of the page and how they stand in a project that says nothing: Bluetooth needs an adapter and lets
#: anyone in range pair; the screen is the light show while the music plays
OPTIONS = {"bluetooth": False, "screen": True}
#: the longest name a phone is told, in bytes: mDNS allows 63 for the "<12 digits>@<name>" it goes out as
NAME_MAX = 50
DEFAULT_NAME = "Pinball"


def offered(mfr):
    """Whether *mfr*'s current platform can be a speaker."""
    key = getattr(mfr, "key", "")
    # parity: another platform needs the mixing in its own runtime and a receiver for its CPU (Spike 2: PAD-2714; the
    # other two: PAD-2799)
    return key == "jjp" or key == "stern" and getattr(mfr, "_era", "") in ("spike2", "spike3")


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
    _put(data, bool(on), new, options(project))
    staged_changes.save(project, data)
    return was


def _put(data, on, name, opts):
    extra = {k: v for k, v in opts.items() if v != OPTIONS[k]}
    if on or name or extra:
        data[STAGED_KEY] = {"on": on, "name": name, **extra}
    else:
        data.pop(STAGED_KEY, None)


def options(project):
    """``{"bluetooth": bool, "screen": bool}`` of the project, :data:`OPTIONS` where it says nothing."""
    from . import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY) if project else None
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar
        raw = None
    raw = raw if isinstance(raw, dict) else {}
    return {k: raw[k] if isinstance(raw.get(k), bool) else v for k, v in OPTIONS.items()}


def set_option(project, key, on):
    """Turn *key* of :data:`OPTIONS` on or off; returns what it was."""
    from . import staged_changes
    opts = options(project)
    was, opts[key] = opts[key], bool(on)
    data = staged_changes.load(project)
    _put(data, *load(project), opts)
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


def bt_payload(cpu="armv7"):
    """``{name on the card: bytes}`` of what Bluetooth adds, checked as :func:`payload`'s."""
    from . import bluetooth_rtl as RTL
    want = HASHES.get("%s/%s" % (cpu, BT_RECEIVER))
    if want is None:
        raise SpeakerError("this machine's computer has no Bluetooth speaker program in the app yet")
    try:
        with open(os.path.join(_resources(), cpu, BT_RECEIVER), "rb") as f:
            out = {BT_RECEIVER: f.read()}
        # parity: the newer machines' own systems have the adapters' driver and firmware
        names = BT_NAMES[1:] if cpu == "armv7" else ()
        files = {path.rsplit("/", 1)[1]: body for path, (body, _mode) in RTL.files().items()} if names else {}
    except (OSError, RTL.MissingFile) as e:
        raise SpeakerError("the app's Bluetooth speaker files are missing (%s)" % e) from None
    if hashlib.sha256(out[BT_RECEIVER]).hexdigest() != want:
        raise SpeakerError("the app's Bluetooth speaker program is not the one it shipped with: install the app again")
    out.update((n, files[n]) for n in names)
    return out
