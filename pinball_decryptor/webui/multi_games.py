"""PAD-2483: the games on a multi-boot file of any maker, read once and shared.

Stern Spike 2 cards are read straight off their partitions (``plugins/stern/multiimage.py``).  Every other maker's
multi-boot (a JJP ISO, a BoF .fun, a Dutch Pinball .zip, a Spooky update, an American .pkg, a PB .upd, a Spike 3,
Spike 1 or Chicago Gaming card) is read by its own builder's ``inspect``, the step the Multi-boot tab's Load runs.
:func:`look` runs it and keeps the answer beside the card's cached pictures (:mod:`.card_preview`), "one game only"
included, so three places can ask about the same file for the price of one read:

* My machines: the games' names and pictures on the machine's row;
* Select card: the boot menu's picture;
* Multi-boot: a multi-boot file picked on Extract opens there.

``inspect`` needs the Linux side and can take seconds, so :func:`look` belongs on a worker; :func:`cached` only
reads the kept answer and can be asked anywhere.
"""

import json
import os
import re
import threading

from .. import __version__
from . import card_preview as CP
from .multiboot_backend import BACKENDS

#: The kept answer, in the card's folder of :func:`card_preview.cache_root`
KEPT = "multi.json"

#: A big ISO on a slow USB disk takes minutes to go through
READ_TIMEOUT_S = 900

#: How the builders say "an ordinary file": exit 2 with one of these.  Any other failure is a file that could not
#: be read (no Linux, no board key, a cut-off copy), which is not an answer and is not kept.
_ORDINARY = re.compile(r"no boot menu|not a multi-boot|carries no /jjp/padselect|not a zip"
                       r"|has not been read for a menu|not a Spooky update the menu takes", re.I)

_locks = {}
_locks_guard = threading.Lock()


def platform_of(mfr, path):
    """The Multi-boot platform *path* belongs to for the maker *mfr* (its key, or the manufacturer): "stern" for
    Spike 2, "s3" and "s1" by what is on the card; "" when that maker has no multi-boot.  Reads a few sectors of a
    Stern card."""
    key = mfr if isinstance(mfr, str) else getattr(mfr, "key", "")
    if key != "stern":          # parity: dispatch, one maker's three card layouts are told apart by the card
        return key if key in BACKENDS else ""
    try:
        from ..plugins.stern import formats, spike3
        if spike3.is_spike3_card(path):         # parity: dispatch, each era has its own card detection
            return "s3"
        if formats.detect_spike1_game(path) is not None:
            return "s1"
    except Exception:                                   # noqa: BLE001 - unreadable: Spike 2, as before
        pass
    return "stern"


def _folder(path):
    ck = CP.card_key(path)
    return os.path.join(CP.cache_root(), ck) if ck else None


def cached(path, platform):
    """The kept answer for *path*: ``{"titles", "art", "thumbs", "info", "media"}`` for a multi-boot, ``{}`` for an
    ordinary file, ``None`` when it has not been read."""
    out = _folder(path)
    if out is None:
        return None
    try:
        with open(os.path.join(out, KEPT), encoding="utf-8") as f:
            kept = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(kept, dict) or kept.get("platform") != platform:
        return None
    if not kept.get("titles"):
        # a newer app may know a menu this one does not
        return {} if kept.get("app") == __version__ else None

    def here(names, *under):
        return [os.path.join(out, *under, n) if n else "" for n in names]
    got = {"titles": kept["titles"], "art": here(kept["art"], "media"), "thumbs": here(kept["thumbs"]),
           "info": kept["info"], "media": os.path.join(out, "media")}
    if not all(os.path.isfile(p) for p in got["art"] + got["thumbs"] if p):
        return None                     # the temp folder was cleaned under it
    CP.touch(out)
    return got


def updatable(mfr, path):
    """Whether *path* was read as a multi-boot of a maker whose multi-boots My machines updates (PAD-2500)."""
    platform = platform_of(mfr, path)
    be = BACKENDS.get(platform)
    return bool(be is not None and be.machine_update and cached(path, platform))


def fixed(mfr, path):
    """Whether *path* was read as a multi-boot My machines can't swap a new version into (PAD-2578)."""
    platform = platform_of(mfr, path)
    be = BACKENDS.get(platform)
    # parity: dispatch, a Spike 2 and a Spike 3 card are updated by Stern's own steps, not by this flag
    return bool(be is not None and platform not in ("stern", "s3") and not be.machine_update and cached(path, platform))


def release(mfr, path, info):
    """*info* (the machine's ``release_info``) with the version of the games in the multi-boot *path* (PAD-2500).  The
    file's own version is no answer: it is the day the multi-boot was built, a number the menu's builder made up, or
    nothing.  The first game's counts where Update moves every copy of a game; where it moves one, the newest does,
    or a version kept on purpose would ask for an update for ever."""
    from ..core import lineage, machine_kinds, machines
    from .multiboot_core import repeats_allowed
    platform = platform_of(mfr, path)
    images = ((cached(path, platform) or {}).get("info") or {}).get("images") or []
    found = []
    for im in images:
        said = str(im.get("game_version") or "")
        version = machine_kinds.vtuple(said)
        # parity: only American Pinball letters a second build of one day
        if mfr == "ap" and len(version) == 3:
            version += (ord(said[-1].upper()) - 64 if said[-1].isalpha() else 0,)
        # parity: only Jersey Jack counts in decimals (0.95 is later than 0.926)
        if mfr == "jjp" and len(version) == 2:
            from ..plugins.jjp.machine_info import version_of
            version = version_of(*re.findall(r"\d+", said))
        if not version:
            source = im.get("source") or ""
            drive = re.match(r"/mnt/([a-z])/(.*)", source)
            if drive and os.name == "nt":
                source = "%s:/%s" % drive.groups()
            try:                    # a file named by its owner: what the app kept of it
                own = machines.release_info(lineage.card_print(source) or {}) or {}
            except Exception:                           # noqa: BLE001
                own = {}
            version = tuple(own.get("version") or ())
        if version:
            found.append(version)
    if not found:
        return info
    version = found[0] if repeats_allowed(BACKENDS[platform]) else max(found)
    return dict(info, version=list(version), build=machines.version_words(mfr, version))


def look(path, platform, runner=None):
    """:func:`cached`, reading the file first when it has to.  Raises ``RuntimeError`` when it could not be read
    and :class:`card_preview.Cancelled` when *runner* was told to stop."""
    out = _folder(path)
    if out is None:
        raise RuntimeError("only a file can be read for its games")
    with _locks_guard:
        lock = _locks.setdefault(out, threading.Lock())
    with lock:
        got = cached(path, platform)
        if got is not None:
            return got
        if CP.rig_off():
            raise RuntimeError("the emulator tools are off (PAD_UI_NO_RIG)")
        info = _inspect(path, platform, out, runner or CP.Runner())
        _keep(out, platform, info)
        return cached(path, platform) or {}


def _inspect(path, platform, out, runner):
    """The builder's report on *path*, its pictures put in ``<out>/media``; ``None`` for an ordinary file."""
    from . import multiboot_core as mt
    media = os.path.join(out, "media")
    os.makedirs(media, exist_ok=True)
    run = CP.tool_steps(path, out, runner)
    try:
        text = run("Reading the games", mt.wsl_command(
            mt.inspect_args(path, media, as_json=True, platform=platform)), READ_TIMEOUT_S)
    except CP.StepFailed as e:
        if e.code == 2 and _ORDINARY.search(e.text):
            return None
        raise
    info = mt.parse_inspect(text)
    if not isinstance(info, dict):
        raise RuntimeError("the file's games could not be read")
    return info if len(info.get("images") or []) >= 2 else None


def _keep(out, platform, info):
    kept = {"app": __version__, "platform": platform, "titles": [], "art": [], "thumbs": [], "info": None}
    if info is not None:
        media = os.path.join(out, "media")
        for i, im in enumerate(info["images"]):
            im = im or {}
            art = os.path.basename(im.get("art") or "")
            if not os.path.isfile(os.path.join(media, art)):
                art = ""
            kept["titles"].append((im.get("title") or im.get("name") or "").strip() or "Game %d" % (i + 1))
            kept["art"].append(art)
        kept["thumbs"] = [CP.save_thumb(os.path.join(media, a), out, i) if a else ""
                          for i, a in enumerate(kept["art"][:CP.THUMBS_MAX])]
        kept["info"] = info
    tmp = os.path.join(out, KEPT + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(kept, f)
    os.replace(tmp, os.path.join(out, KEPT))
