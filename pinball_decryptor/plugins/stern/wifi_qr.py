"""Phone Wi-Fi QR codes on a Spike 2 or Spike 3 card (PAD-1894, PAD-2143; pad_mode_runtime.c "PAD-1894: phone Wi-Fi
QR codes").

DoomWalrus666: "Can we make the game read the QR code from a smart phone sharing the Wi-Fi access?" Stern's game joins
Wi-Fi from a scanned code (Stern Insider Connected Setup > Scan WiFi QR Code), but reads Stern's own layout only. The
mode runtime rewrites a phone's share code ("WIFI:S:<name>;T:WPA;P:<password>;;") into that layout before the game
reads it.

The runtime does this on any card it runs on whose port names the game's store of a scanned text (``PORT_SITES``,
portwifi.py). The Play options tick (the project sidecar's ``wifi_qr: {"on": true}``) puts ``wifiqr.cfg`` beside the
runtime so a card with no modes of its own carries it too. Off by default.

PAD-2143: every Spike 3 title has the same scan (Scan WiFi QR Code, NetworkQrParser) and store; portwifi.lines_a64 reads
it off the 64-bit program and mode64.so wraps it, on any title the app has a Spike 3 port of (AC/DC Remastered has
none: no runtime feature reaches it)."""

#: the project sidecar's key: ``{"on": true}``
STAGED_KEY = "wifi_qr"
#: the runtime's file beside it on the card
CFG_NAME = "wifiqr.cfg"
#: the port line that says the runtime can find the game's scan store (pad_mode_runtime.c wqr_arm)
PORT_SITES = ("wifi_qr_store",)

LABEL = "Phone Wi-Fi QR codes"
NO_TITLE = "The app cannot tell which game this project is for."
#: PAD-2143: a Spike 3 title the app has no port of (the runtime cannot run on it)
NO_PORT = "The app cannot run its own code on %s yet, so it cannot read a phone's Wi-Fi code there."
#: the card's own program has no scan store the app can read (mode_write.wifi_qr_plan / wifi_qr_into)
NO_SCAN = "this card's game program has no Wi-Fi QR scan the app can read"
#: what the card does, for the tab and the log
HOW = ("the game's Scan WiFi QR Code also takes the code a phone shows to share its Wi-Fi; a network name or "
       "password with a semicolon in it cannot be passed on, so such a code is read as the game always read it")
#: the tab's line under the tick
NOTE = ("Lets the machine join Wi-Fi from the QR code a phone shows to share its Wi-Fi, scanned under Scan WiFi QR "
        "Code in the operator menu.")


def load(project):
    """Whether the project's sidecar asks for it."""
    if not project:
        return False
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: no
        return False
    return bool(isinstance(raw, dict) and raw.get("on"))


def save(project, on):
    """Ask (or stop asking) for it; returns what it was before."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    was = bool(isinstance(data.get(STAGED_KEY), dict) and data[STAGED_KEY].get("on"))
    if on:
        data[STAGED_KEY] = {"on": True}
    else:
        data.pop(STAGED_KEY, None)
    staged_changes.save(project, data)
    return was


def port_needs(port):
    """1 when a parsed port names the game's store of a scanned text."""
    return bool(port) and any(s in port.get("site", {}) for s in PORT_SITES)


def text_has_site(text):
    """1 when a port's text has a ``site wifi_qr_store`` line."""
    return any(len(w) > 1 and w[0] == "site" and w[1] in PORT_SITES
               for w in (line.split() for line in (text or "").splitlines()))


def port_file_has_site(path):
    """1 when the port file at *path* has a ``site wifi_qr_store`` line."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return text_has_site(f.read())
    except (OSError, TypeError):
        return False


def title_refusal(prof):
    """Why ``prof``'s game cannot have it, or ``""``. Only an unknown game: whether the card's program has the scan
    store is read off the card itself when it is built (mode_write.wifi_qr_plan), so older builds get it too."""
    if prof is None:
        return NO_TITLE
    # parity: Spike 3 needs the title's port to run on
    if getattr(prof, "arch", "arm") == "a64":           # PAD-2143: Spike 3 needs the title's port to run on
        from . import mode_project as MP
        try:
            MP.read_port(MP.port_path(prof))
        except (OSError, MP.ModeProjectError):
            return NO_PORT % prof.label
    return ""


def project_title(project, probe=False):
    """The profile of the card ``project`` was made from, or None."""
    from .clip_variants import project_title as _pt
    return _pt(project, probe=probe)


def cfg_text(only):
    """``wifiqr.cfg``: *only* when the card carries no modes (the runtime then arms this and nothing else)."""
    return "# PAD-1894: phone Wi-Fi QR codes\nwifiqr on\n" + ("only\n" if only else "")
