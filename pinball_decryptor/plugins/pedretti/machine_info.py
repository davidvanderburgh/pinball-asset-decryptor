"""What a Pedretti update is, and the newest TOTAN code on Pedretti's help
desk (PAD-2128, My machines).

* Tales of the Arabian Nights Remake: a ``.zip`` holding
  ``update/version.json`` (read from the zip, never its name).
* Funhouse 2.0: a ``pinball-fh2-<build>.code`` kit update, its build in its
  name only.

Pedretti publishes code as help-desk articles.  TOTAN's "Software Updates"
folder titles each step ("How to update game code from 0.982 -> 0.992")
and its article bodies say "The latest game code version is: 0.982"; the
highest version named is the newest.  Funhouse's articles ship the original
remake code (``pinball-fhr-1037.code``), never the 2.0 kit PAD opens, so a
Funhouse 2.0 machine is listed with no check.  Nothing is downloaded.
"""

import json
import os
import re
import zipfile

#: TOTAN's "Software Updates" folder (measured 2026-12-14).
PAGE = ("https://pedrettigaming.freshdesk.com/support/solutions/folders/"
        "101000449430")

_STEP = re.compile(r"(?:-&gt;|->|→|\bto\b|version is:)\s*(?:&nbsp;|\s)*v?(\d+)\.(\d+)",
                   re.I)
_FH2 = re.compile(r"^pinball-fh2-(\d+)(?:_(\d+))?\.code$", re.I)


def titles():
    from .formats import GAME_DISPLAY, GAME_KEY, TOTAN_DISPLAY, TOTAN_KEY
    return {GAME_KEY: GAME_DISPLAY, TOTAN_KEY: TOTAN_DISPLAY}


def totan_version(text):
    """``"0.992"`` / ``"0.9.92"`` -> ``(0, 9920)``: Pedretti writes TOTAN's
    builds as one decimal (0.97, 0.982, 0.992), so the digits after the
    first dot are its fraction, padded to four places to compare."""
    m = re.match(r"\s*v?(\d+)\.([\d.]+)", text or "")
    if not m:
        return ()
    frac = m.group(2).replace(".", "")[:4]
    return (int(m.group(1)), int(frac.ljust(4, "0")))


def version_words(v):
    v = tuple(v or ())
    if len(v) == 2 and v[1] >= 1000 or len(v) == 2 and v[0] == 0:
        frac = ("%04d" % v[1]).rstrip("0") or "0"
        return "%d.%s" % (v[0], frac.ljust(2, "0"))
    return ".".join(str(x) for x in v)


def _zip_version(path):
    from .formats import totan_root
    root = totan_root(path)
    if root is None:
        return ()
    try:
        with zipfile.ZipFile(path) as z:
            data = json.loads(z.read(root + "update/version.json")[:4096])
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return ()
    got = data.get("version") if isinstance(data, dict) else None
    return totan_version(str(got)) if got else ()


def identify(path):
    from .formats import GAME_KEY, TOTAN_KEY
    from .manufacturer import PedrettiManufacturer
    game = PedrettiManufacturer().detect(path)
    if game is None:
        return None
    if game.key == TOTAN_KEY:
        return TOTAN_KEY, _zip_version(path)
    m = _FH2.match(os.path.basename(path))
    return GAME_KEY, (tuple(int(x) for x in m.groups() if x) if m else ())


def parse_code_page(text):
    from .formats import TOTAN_KEY
    best = ()
    for m in _STEP.finditer(text or ""):
        v = totan_version("%s.%s" % m.groups())
        if v > best:
            best = v
    return {TOTAN_KEY: best} if best else {}
