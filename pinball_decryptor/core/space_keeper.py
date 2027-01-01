"""Keeping the app's disk use in check on its own (PAD-613).

David, 2026-10-18: "Users shouldn't have to prune and maintain the cache in
WSL.  We need to be smarter about managing it automatically."

Settings ▸ Manage disk space (webui/shellx_disk.py over core/wsl_disk.py and
core/host_temp.py) already knew how to find and delete everything the app
leaves behind - but only when a person opened it and pressed Clean.  Nothing
else ever did, so on David's own PC the app's Linux sat at 83% with 17 GB
free, and the Windows temp folder held 39 GiB in 653 leftover folders from
cancelled Stern builds.  This module is the same clean-up, run by the app.

WHAT GOES, AND WHEN.  Only things the app can make again, and only once they
have clearly stopped being used:

  * LEFTOVERS from crashed or cancelled runs - WSL staging (``/tmp`` +
    ``/var/tmp``: ``jjp_*``, ``cgc_stage_*``, ``bof_*``, ``pad_aaiw_*``) and
    the Windows temp folder's PAD folders - once nothing inside has changed
    for :data:`STALE_SECS` (a day).  A run that is still going writes all
    the time; a day of silence is a run that ended without cleaning up.
    PAD-1596: the temp folder's names are core/pad_temp.py's (every one the
    app makes); a folder whose maker still runs is never taken, and one
    whose maker has ended goes after :data:`RECENT_SECS` (an hour).
  * A KEPT CACHE'S ENTRIES in the temp folder (Stern's card copies, clips
    and compiled objects; the card menu previews) not used for 30 days (7
    for the previews), and a half-written one whose writer has gone.
  * HALF-UNPACKED GAMES (``*.partial`` / ``*.part`` in an emulator's cache)
    on the same rule.
  * AN EMULATOR'S UNPACKED GAME not started for :data:`UNUSED_SECS` (30
    days).  Its next Start unpacks it again; nothing is lost - settings and
    high scores are not in the cache.
  * A SPIKE 2 CACHED CARD not booted for 30 days, through the rig's own
    ``cardmount.sh --cache-drop`` (which refuses a mounted or copying one);
    one whose image has changed since at once, and an unfinished copy after
    a day (PAD-739, :func:`plan_cards`).
  * A SPOOKY MULTI-BOOT PROOF'S INSTALL left in a slot's settings folder
    (PAD-1755: ``pad_spooky/nv<N>/<title>/game/pad`` holds the stock game
    whole, 17.8 GB in nv1 on David's PC) once untouched for an hour: only
    the install's own parts (wsl_disk.SPK_PROOF_PARTS), never the settings,
    audits and scores beside them.
  * And when the room left for the app's Linux falls under
    :data:`FLOOR_BYTES`, emulator games are removed least recently played
    first until it is back over - before an extract runs out halfway.

NEVER: anything of an emulator whose game is running, anything a process has
open or is working in, anything started in the last hour, settings and high
scores (``nv*``), save states, the emulators' own Python, a folder the rig
did not make (``Leftover:`` rows are offered in the window, never removed
here), and the app's deliberate caches in the temp folder as a whole.

ROOM LEFT IS NOT ``df``.  WSL's disk is a file that grows on the Windows
drive; its own ``df`` reports the virtual size (often 1 TB) and says nothing
about the drive behind it.  :func:`room_left` takes the smaller of what the
Linux sees and what the Windows drive can still give it - the room the next
extract will really have.

NEVER STARTS WSL.  The WSL half runs only when WSL is already up (the app
uses it for something, so it is about to be busy anyway); booting the VM to
tidy it would cost more than it saves.  The Windows temp half runs anyway.
"""

import json
import logging
import os
import shutil
import threading
import time

from . import host_temp, pad_temp, wsl_disk

log = logging.getLogger(__name__)

STALE_SECS = 24 * 3600
UNUSED_SECS = 30 * 24 * 3600
RECENT_SECS = 3600
#: PAD-1597: a rig's "Leftover:" folder (Manage disk space lists them under
#: each emulator) goes once nothing has touched it for this long and no game
#: of that emulator runs.  Longer than a staging leftover's day: these sit
#: beside the rig's own folders, and a session may come back to one.
RIG_LEFTOVER_SECS = 7 * 24 * 3600
#: The room an extract needs: the biggest titles want 20+ GB while they
#: stage, and a game unpacked for an emulator 4-8 GB.  15 GB keeps a normal
#: extract safe without clearing every game off a small disk.
FLOOR_BYTES = 15 * 1024 ** 3
#: PAD-1704: the most the unpacked emulator games of one Linux may hold
#: together.  Age and room alone let them grow without end while every game
#: was played this month and the virtual disk still had room - 74 GB of
#: them in PAD-Runtime on 2026-11-29, every GB of it on C: for good (a
#: distro's disk file never shrinks by itself).  Over the cap the least
#: recently played go first, as for room; a running game and one used in
#: the last hour never do.  ``PAD_EMU_CACHE_CAP_GB`` sets another cap
#: (0 = none).
CACHE_CAP_BYTES = 40 * 1024 ** 3


def cache_cap():
    """The cap on the emulator games' total, in bytes; None for none."""
    raw = os.environ.get("PAD_EMU_CACHE_CAP_GB", "").strip()
    if not raw:
        return CACHE_CAP_BYTES
    try:
        gb = float(raw)
    except ValueError:
        return CACHE_CAP_BYTES
    return int(gb * 1024 ** 3) if gb > 0 else None
#: The automatic run comes round this often while the app is open; a run
#: that is not due (see :func:`due`) returns at once.
CHECK_EVERY_SECS = 30 * 60
#: A full run at most this often - unless the room left is under the floor.
MIN_INTERVAL_SECS = 6 * 3600
#: PAD-1458: the app's WSL disks are compacted when one holds more than it
#: uses by its slack (:func:`giveback_slack`): this much, or
#: GIVEBACK_SLACK_SHARE of the file, whichever is larger.  PAD-1600: it was
#: 20 GB a disk and weekly, so with four disk files up to 80 GB sat trapped
#: on C: - the difference between working and "disk full" on a 256 GB laptop.
GIVEBACK_SLACK_BYTES = 5 * 1024 ** 3
GIVEBACK_SLACK_SHARE = 0.10
#: ...looked at this often; a clean-up that freed more than the slack makes
#: it due at once (``giveback_owed``, see :func:`owe_giveback`).
GIVEBACK_EVERY_SECS = 24 * 3600
#: Under this a leftover is noise, and the small ones in /var/tmp are often
#: a rig's live logs or settings (jjp_devices.json, jjp_ui.log).
_MIN_LEFTOVER = 1 << 20

#: Never removed whole from the temp folder: the app keeps these on purpose
#: (core/pad_temp.py ``kept``); a cache's own entries age out (``child_days``).
_HOST_KEEP = frozenset(getattr(host_temp, "_SPIKE2_KEPT", {}))

_lock = threading.Lock()


def disabled():
    """Captures and tests never delete anything (``PAD_UI_CAPTURE`` /
    ``PAD_UI_NO_RIG``), nor does a machine that says so (``PAD_SPACE_KEEPER=0``)."""
    return bool(os.environ.get("PAD_SPACE_KEEPER") == "0"
                or os.environ.get("PAD_UI_CAPTURE")
                or os.environ.get("PAD_UI_NO_RIG"))


# ---------------------------------------------------------------------------
# What the last run did (shown in the window, and the rate limit)
# ---------------------------------------------------------------------------

def state_path():
    override = os.environ.get("PAD_SPACE_STATE")
    if override:
        return override
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "pinball_decryptor", "space_keeper.json")


def load_state():
    try:
        with open(state_path(), encoding="utf-8") as f:
            st = json.load(f)
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(st):
    p = state_path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, indent=1)
        os.replace(tmp, p)
    except OSError:
        log.exception("saving %s", p)


def due(now=None, st=None):
    """A full run is due: never run, or the last one is old enough."""
    now = time.time() if now is None else now
    st = load_state() if st is None else st
    return now - float(st.get("checked") or 0) >= MIN_INTERVAL_SECS


def auto_enabled(st=None):
    """The window's "Clean up automatically" box: ON unless turned off.
    Off stops the scheduled runs only; "Clean up now" still works."""
    st = load_state() if st is None else st
    return st.get("auto", True) is not False


def set_auto(on):
    st = load_state()
    st["auto"] = bool(on)
    _save_state(st)


# ---------------------------------------------------------------------------
# The WSL side: one pass as root lists every candidate
# ---------------------------------------------------------------------------
# Lines, tab-separated (a name holding a tab or newline is skipped - nothing
# the app makes is named like that):
#   D <free> <used>                  df of /var/tmp
#   L <root>                         an emulator with a game running
#   H <path>                         something a process has open / works in,
#                                    or a loop device's backing file
#   S <bytes> <newest> <path>        a leftover (wsl_disk's staging names)
#   C <root> <bytes> <last> <path>   an emulator cache entry; <last> is the
#                                    newest of its own date and its markers
#   B <build> <entry>                a PB I/O-board build stacked on <entry>
#   W <path>                         a JJP builder's work folder a process
#                                    names or works in (wsl_disk.WORK_BUSY)
#   R <root> <bytes> <newest> <path> a top-level folder of an emulator's root
#                                    that may be a leftover (PAD-1597)
#   P <bytes> <newest> <game dir>    a Spooky multi-boot proof's install in a
#                                    slot's settings folder (PAD-1755)
#: The L and H lines alone: what runs and what is held.  PAD-1599 asks the
#: same of the user's previous Linux (core/old_distro.py).
SCAN_LIVE = r"""
for r in /var/tmp/pad_*/; do
  r=${r%/}; n=${r##*/}
  case $n in pad_aaiw_*) continue ;; esac
  live=0
  for f in "$r"/*.pid "$r"/rig*/*.pid; do
    [ -f "$f" ] || continue
    p=$(head -c 20 "$f" | tr -dc 0-9)
    [ -n "$p" ] && kill -0 "$p" 2>/dev/null && live=1
  done
  [ $live = 0 ] && grep -aqlE "[/]var/tmp/$n/" /proc/[0-9]*/cmdline 2>/dev/null && live=1
  [ $live = 1 ] && printf 'L\t%s\n' "$n"
done
for p in /proc/[0-9]*; do
  readlink "$p/cwd" "$p"/fd/* 2>/dev/null
done | grep -aE '^/(var/)?tmp/' | sort -u | sed 's/^/H\t/'
cat /sys/block/loop*/loop/backing_file 2>/dev/null | sed 's/^/H\t/'
awk '{print $5}' /proc/self/mountinfo | grep -aE '^/(var/)?tmp/' |
  sed 's/\\040/ /g; s/^/H\t/'
"""
_SCAN = r"""
df -B1 --output=avail,used /var/tmp | tail -1 | awk '{print "D\t" $1 "\t" $2}'
""" + SCAN_LIVE + r"""
# The newest change on the entry's own filesystem: -xdev still lists a mount
# point, whose date is the mounted thing's - a killed JJP build's ISO mount
# is not activity in its work folder (PAD-1597).
newest() {
  d=$(stat -c %d "$1" 2>/dev/null)
  find "$1" -xdev -printf '%D %T@\n' 2>/dev/null |
    awk -v d="$d" '$1 == d {print $2}' | sort -rn | head -1 | cut -d. -f1
}
find /tmp /var/tmp -maxdepth 1 \( @NAMES@ \) 2>/dev/null |
while IFS= read -r p; do
  s=$(du -sx -B1 "$p" 2>/dev/null | cut -f1)
  [ "${s:-0}" -ge @MIN@ ] || continue
  printf 'S\t%s\t%s\t%s\n' "$s" "$(newest "$p")" "$p"
done
for c in /var/tmp/pad_*/cache/*/ /var/tmp/@BOFMULTI@/*/; do
  [ -d "$c" ] || continue
  c=${c%/}; nm=${c##*/}
  n=${c#/var/tmp/}; n=${n%%/*}
  case $nm in *.media) continue ;; esac
  [ $n = pad_pbio ] && case $nm in build-*) continue ;; esac
  case $nm in
    *.partial|*.part) last=$(newest "$c") ;;
    *) last=$(stat -c %Y "$c" "$c/used" "$c/.used" "$c/.complete" "$c/.boot" \
              "$c/source" "$c/.pad_source" "$c/launcher" 2>/dev/null | sort -rn | head -1) ;;
  esac
  # a copy with a project's changes in it (PAD-2770) is links to its game: it counts with that one, and goes with it
  case $nm in *~project*) g=${c%~project*}
    [ -d "$g" ] && { printf 'B\t%s\t%s\n' "$c" "$g"; continue; } ;; esac
  s=$(du -scx -B1 "$c" "$c.media" "$c"~project* 2>/dev/null | tail -1 | cut -f1)
  printf 'C\t%s\t%s\t%s\t%s\n' "$n" "${s:-0}" "${last:-0}" "$c"
done
for c in /var/tmp/jjp_*/; do
  [ -d "${c}iso" ] || [ -e "${c}sda3.raw" ] || continue
  c=${c%/}
  last=$(stat -c %Y "$c" "$c/.used" 2>/dev/null | sort -rn | head -1)
  s=$(du -sx -B1 "$c" 2>/dev/null | cut -f1)
  printf 'C\tjjp\t%s\t%s\t%s\n' "${s:-0}" "${last:-0}" "$c"
done
for r in /var/tmp/pad_*/; do
  r=${r%/}; n=${r##*/}
  case $n in pad_aaiw_*|pad_jjpmulti_work*|pad_jjpmodes_work*|@BOFMULTI@) continue ;; esac
  for c in "$r"/*/; do
    [ -d "$c" ] || continue
    c=${c%/}; nm=${c##*/}
    case $nm in cache|rig[0-9]*|nv|nv[0-9]*|home|lower|loctmp|py27*|py3*|mamba*|env*|bin*|site*) continue ;; esac
    s=$(du -sx -B1 "$c" 2>/dev/null | cut -f1)
    [ "${s:-0}" -ge @MIN@ ] || continue
    printf 'R\t%s\t%s\t%s\t%s\n' "$n" "$s" "$(newest "$c")" "$c"
  done
done
for g in /var/tmp/pad_spooky/nv[0-9]*/*/game; do
  [ -d "$g/pad" ] || [ -e "$g/code/uptest/main.x86_64" ] ||
    [ -e "$g/code/uptest/.update_file" ] || continue
  parts=()
  for x in @SPKPARTS@; do [ -e "$g/$x" ] && parts+=("$g/$x"); done
  s=$(du -scx -B1 "${parts[@]}" 2>/dev/null | tail -1 | cut -f1)
  last=0
  for x in "${parts[@]}"; do
    t=$(newest "$x"); [ "${t:-0}" -gt "$last" ] && last=$t
  done
  printf 'P\t%s\t%s\t%s\n' "${s:-0}" "$last" "$g"
done
for b in /var/tmp/pad_pbio/cache/build-*/; do
  [ -f "$b/layers" ] || continue
  b=${b%/}
  sed -n 's|^\(/var/tmp/pad_pbio/cache/[^/]*\)/.*|\1|p' "$b/layers" | sort -u |
    while IFS= read -r e; do printf 'B\t%s\t%s\n' "$b" "$e"; done
done
true
""" + "{\n" + (wsl_disk.WORK_BUSY % " ".join(
    "/var/tmp/%s*" % n for n in wsl_disk.JJP_WORK)) + "} | sed 's/^/W\\t/'\n"
_SCAN = _SCAN.replace("@MIN@", str(_MIN_LEFTOVER)).replace(
    "@BOFMULTI@", wsl_disk.BOFMULTI_ROOT).replace(
    "@SPKPARTS@", " ".join(wsl_disk.SPK_PROOF_PARTS)).replace(
    "@NAMES@", " -o ".join("-name '%s'" % n for n in wsl_disk._SCAN_NAMES))


def parse_scan(text):
    """The scan's lines -> ``{free, used, live, held, staging, cache, deps,
    work_busy, rig_left, spk_proof}``."""
    out = {"free": None, "used": None, "live": set(), "held": set(),
           "staging": [], "cache": [], "deps": {}, "work_busy": set(),
           "rig_left": [], "spk_proof": []}
    for line in (text or "").splitlines():
        bits = line.rstrip("\r").split("\t")
        tag = bits[0]
        try:
            if tag == "D" and len(bits) == 3:
                out["free"], out["used"] = int(bits[1]), int(bits[2])
            elif tag == "L" and len(bits) == 2:
                out["live"].add(bits[1])
            elif tag == "H" and len(bits) == 2:
                out["held"].add(bits[1].rstrip("/"))
            elif tag == "S" and len(bits) == 4:
                out["staging"].append({"path": bits[3], "size": int(bits[1]),
                                       "last": int(bits[2] or 0)})
            elif tag == "C" and len(bits) == 5:
                out["cache"].append({"root": bits[1], "size": int(bits[2]),
                                     "last": int(bits[3] or 0),
                                     "path": bits[4]})
            elif tag == "B" and len(bits) == 3:
                out["deps"].setdefault(bits[2], []).append(bits[1])
            elif tag == "W" and len(bits) == 2:
                out["work_busy"].add(bits[1].rstrip("/"))
            elif tag == "P" and len(bits) == 4:
                out["spk_proof"].append({"size": int(bits[1]),
                                         "last": int(bits[2] or 0),
                                         "path": bits[3].rstrip("/")})
            elif tag == "R" and len(bits) == 5:
                out["rig_left"].append({"root": bits[1], "size": int(bits[2]),
                                        "last": int(bits[3] or 0),
                                        "path": bits[4]})
        except ValueError:
            continue
    return out


def is_leftover_name(path):
    """A staging path the app may remove as a leftover once it is stale."""
    base = path.rstrip("/").rsplit("/", 1)[-1]
    if base.startswith("jjp_"):
        return base.startswith(wsl_disk.JJP_SCRATCH)
    return True


is_jjp_image = wsl_disk.is_jjp_image


def _held(path, held):
    pre = path.rstrip("/") + "/"
    return any(h == path or h.startswith(pre) for h in held)


def _partial(path):
    return path.endswith((".partial", ".part"))


def plan_wsl(scan, now, room=None, floor=FLOOR_BYTES, cap=None, aged=True):
    """What to remove from WSL, in order: ``[{path, size, why, what,
    extra}]``.  Pure: the whole decision, testable without a WSL.

    *room* is the room the app's Linux really has (:func:`room_left`), None
    when unknown - then nothing is removed for room, only for age.  *cap*
    is the most the emulator games may hold together (:func:`cache_cap`),
    None for no cap.  *aged* False: a game's age alone removes nothing."""
    held, live = scan["held"], scan["live"]
    out = []

    def take(e, why, what, parts=None):
        item = {"path": e["path"], "size": e["size"], "why": why,
                "what": what, "extra": scan["deps"].get(e["path"], [])}
        if parts is not None:
            item["parts"] = parts
        out.append(item)

    for e in scan["staging"]:
        if not (wsl_disk._is_safe_staging_path(e["path"])
                and is_leftover_name(e["path"])):
            continue
        if wsl_disk.is_jjp_work(e["path"]):
            # A JJP builder's scratch: a killed build leaves its ISO mounts
            # in it, so "held" is judged by the processes alone - and with
            # nobody using it, it is no use to anybody after an hour.
            if (e["path"] in scan.get("work_busy", ())
                    or now - e["last"] < RECENT_SECS):
                continue
        elif _held(e["path"], held) or now - e["last"] < STALE_SECS:
            continue
        mfr, detail = wsl_disk._classify(e["path"])
        take(e, "leftover", "%s: %s" % (mfr, detail))

    for e in scan.get("rig_left", ()):
        m = wsl_disk._RIG_PATH_RE.match(e["path"])
        if (not m or m.group(2) or m.group(1) != e["root"]
                or not wsl_disk._is_rig_path(e["path"])
                or e["root"] in live or _held(e["path"], held)
                or now - e["last"] < RIG_LEFTOVER_SECS):
            continue
        detail, kind = wsl_disk._rig_detail(m.group(1), None, m.group(3))
        if kind != "leftover":
            continue
        if detail.startswith("Leftover: "):
            detail = detail[len("Leftover: "):]
        what = "%s: %s" % (wsl_disk.RIG_MAKERS.get(e["root"], "Emulator"),
                           detail)
        if e["root"] in wsl_disk.RIG_VARIANTS:
            what += " (%s)" % wsl_disk.RIG_VARIANTS[e["root"]]
        take(e, "leftover", what)

    # PAD-1755: a multi-boot proof's install in a Spooky settings folder -
    # only its own parts go; the settings, audits and scores stay
    for e in scan.get("spk_proof", ()):
        parts = ["%s/%s" % (e["path"], x) for x in wsl_disk.SPK_PROOF_PARTS]
        if ("pad_spooky" in live or _held(e["path"], held)
                or now - e["last"] < RECENT_SECS
                or not all(wsl_disk.is_spooky_proof_part(x) for x in parts)):
            continue
        bits = e["path"].split("/")     # /var/tmp/pad_spooky/nv<N>/<title>/game
        take(e, "leftover", "Spooky Pinball: a multi-boot test install kept "
             "in the %s settings of rig %s" % (bits[-2], bits[-3][2:] or "0"),
             parts)

    games = []
    for e in scan["cache"]:
        jjp = e["root"] == "jjp"
        if (e["root"] in live or _held(e["path"], held)
                or not (is_jjp_image(e["path"]) if jjp
                        else wsl_disk._is_rig_path(e["path"]))):
            continue
        idle = now - e["last"]
        name = e["path"].rsplit("/", 1)[-1]
        what = ("Jersey Jack Pinball: unpacked game %s" % name[4:] if jjp
                else "%s: %s" % (wsl_disk.RIG_MAKERS.get(e["root"],
                                                         "Emulator"), name))
        if _partial(e["path"]):
            if idle >= STALE_SECS:
                take(e, "leftover", what + " (half unpacked)")
        elif aged and idle >= UNUSED_SECS:
            take(e, "unused", what)
        elif idle >= RECENT_SECS:
            games.append((e, what))

    games.sort(key=lambda g: g[0]["last"])
    if room is not None:
        room += sum(x["size"] for x in out)
        while games and room < floor:
            e, what = games.pop(0)
            take(e, "room", what)
            room += e["size"]
    if cap is not None:
        # every game still on the disk counts toward the cap, the running
        # and the recently played too; only those can never go
        gone = {x["path"] for x in out}
        total = sum(e["size"] for e in scan["cache"]
                    if e["path"] not in gone and not _partial(e["path"]))
        while games and total > cap:
            e, what = games.pop(0)
            take(e, "cap", what)
            total -= e["size"]
    return out


def room_left(free_inside, used_inside, vhdx_size=None, host_free=None):
    """The room the app's Linux really has: what its own filesystem has
    free, but never more than the Windows drive can still give the growing
    disk file plus the slack already inside that file."""
    if free_inside is None:
        return None
    if vhdx_size is None or host_free is None or used_inside is None:
        return free_inside
    return min(free_inside, host_free + max(0, vhdx_size - used_inside))


def _wsl_room(scan):
    try:
        _name, vhdx = wsl_disk._default_distro_vhdx()
        size = os.path.getsize(vhdx) if vhdx else None
        host = shutil.disk_usage(os.path.dirname(vhdx)).free if vhdx else None
    except OSError:
        size = host = None
    return room_left(scan["free"], scan["used"], size, host)


def wsl_room():
    """The room the app's Linux really has, or None when that is not known
    (or there is no WSL here)."""
    try:
        if not wsl_disk.is_supported():
            return None
        u = wsl_disk.usage()
        return _wsl_room({"free": u["free"], "used": u["used"]})
    except Exception:                                       # noqa: BLE001
        return None


def trim_games(now=None):
    """The cap (:func:`cache_cap`) held right after a run kept one more
    unpacked game, with the automatic clean-up on or off (PAD-2328).
    Nothing else goes.  Returns what was removed."""
    cap = cache_cap()
    if cap is None or disabled():
        return []
    with _lock:
        scan = parse_scan(wsl_disk._wsl_script(_SCAN, timeout=600))
        plan = [p for p in plan_wsl(scan, time.time() if now is None else now,
                                    cap=cap, aged=False)
                if p["why"] == "cap"]
        done = _remove_wsl(plan) if plan else []
        for p in done:
            log.info("space keeper: removed %s (%s, %s)", p["path"],
                     p["what"], _WHY["cap"])
        owe_giveback(sum(p["size"] for p in done))
        return done


def trim_games_soon():
    """:func:`trim_games` in the background.  False where there is no WSL."""
    if not wsl_disk.is_supported():
        return False
    if disabled():
        return True

    def work():
        try:
            trim_games()
        except Exception as exc:                            # noqa: BLE001
            log.info("space keeper: the cap was not checked (%s)", exc)
    threading.Thread(target=work, daemon=True, name="trim-games").start()
    return True


def _remove_wsl(plan):
    """Delete the plan, one emulator at a time, so one that has just started
    a game (wsl_disk.delete checks again and refuses) keeps only its own
    entries.  Returns the plan items actually removed."""
    groups = {}
    for item in plan:
        m = wsl_disk._RIG_PATH_RE.match(item["path"])
        groups.setdefault(m.group(1) if m else "", []).append(item)
    def paths_of(root, items):
        paths = []
        for it in items:
            if "parts" in it:       # only these, never the folder they are in
                paths += it["parts"]
                continue
            paths.append(it["path"])
            if root == wsl_disk.BOFMULTI_ROOT:      # its own pictures
                paths.append(it["path"] + ".media")
            paths += [x for x in it["extra"] if wsl_disk._is_rig_path(x)]
        return sorted(set(paths))

    done = []
    for root, items in groups.items():
        try:
            wsl_disk.delete(paths_of(root, items))
            done += items
            continue
        except Exception as exc:                            # noqa: BLE001
            if len(items) == 1:
                log.info("space keeper: kept %s (%s)", items[0]["path"], exc)
                continue
        # one stuck entry must not keep the rest for ever: one at a time
        for it in items:
            try:
                wsl_disk.delete(paths_of(root, [it]))
                done.append(it)
            except Exception as exc:                        # noqa: BLE001
                log.info("space keeper: kept %s (%s)", it["path"], exc)
    return done


# ---------------------------------------------------------------------------
# The Windows temp folder
# ---------------------------------------------------------------------------

def _newest_mtime(path):
    try:
        newest = os.lstat(path).st_mtime
    except OSError:
        return None
    if os.path.isdir(path) and not os.path.islink(path):
        for root, dirs, files in os.walk(path):
            for n in dirs + files:
                try:
                    newest = max(newest, os.lstat(os.path.join(root, n)).st_mtime)
                except OSError:
                    pass
    return newest


def _plan_cache(path, reg, now):
    """A kept cache's entries nobody has used for ``child_days`` (a use
    touches the entry), and a half-written ``<key>.tmp<pid>`` whose writer
    has gone, after an hour, or any after a day (PAD-1596: Stern's card
    copies were capped by count but never aged out)."""
    out = []
    try:
        names = os.listdir(path)
    except OSError:
        return out
    for name in names:
        p = os.path.join(path, name)
        last = _newest_mtime(p)
        if last is None:
            continue
        idle = now - last
        writer = pad_temp.tmp_writer(name)
        if writer is not None:
            if idle < RECENT_SECS or (idle < STALE_SECS
                                      and pad_temp.pid_alive(writer)):
                continue
            why, what = "leftover", "unfinished copy"
        elif idle >= reg.child_days * 86400:
            why, what = "unused", "not used for %d days" % reg.child_days
        else:
            continue
        out.append({"path": p, "size": host_temp._entry_size(p), "why": why,
                    "what": "%s: %s, %s" % (reg.maker, reg.detail, what),
                    "extra": []})
    return out


def plan_host(entries, now):
    """What to remove from the temp folder.  A folder whose maker still
    runs is never taken (an open tab's, a build's); one whose maker has
    ended goes once nothing in it has changed for an hour; one nobody
    said the maker of after a day.  Empty leftovers go too: on David's PC
    427 ``spike2_grow_*`` under the 1 MB the window lists sat for ever."""
    out = []
    for e in entries:
        name = os.path.basename(e["path"])
        reg = pad_temp.lookup(name)
        if reg is None or name == pad_temp.OWNERS:
            continue
        if reg.kept or name in _HOST_KEEP:
            if reg.child_days:
                out += _plan_cache(e["path"], reg, now)
            continue
        owner = pad_temp.owner_state(name)
        if owner == "alive":
            continue
        last = _newest_mtime(e["path"])
        wait = RECENT_SECS if owner == "dead" else STALE_SECS
        if last is None or now - last < wait:
            continue
        out.append({"path": e["path"], "size": e["size"], "why": "leftover",
                    "what": "%s: %s" % (e["manufacturer"], e["detail"]),
                    "extra": []})
    return out


# ---------------------------------------------------------------------------
# Spike 2's cached cards (on the emulator's own disk)
# ---------------------------------------------------------------------------

def plan_cards(rows, now):
    """Cards not used for 30 days.  The library's newest builds (``pinned``,
    PAD-727) stay however long they go unbooted: they are the cache's reason
    for being.  Never one in use or being copied (``use``, PAD-739).

    PAD-739 (a user's ~/cardcache at 150 GB, 25 custom Godzilla builds):
      * a card whose image was rebuilt or replaced since (``source`` changed)
        goes at once - its copy can never be booted again, and the next boot
        of the new image copies that afresh;
      * a copy that never finished (``leftover``) goes after a day untouched;
      * a card never booted - copied ahead of time - is dated by the copy
        itself (``copied``) rather than staying for ever.  That is when it was
        copied, not used: but nothing has used it since either.
    An image deleted or on a drive not attached (gone / unreachable) is left
    to the 30-day rule: the cached copy may be the only one left.

    PAD-1453: an image deleted from a folder of the user's own (``lost``:
    not a ticket's or a staging folder) is never taken at all - the cached
    copy of a custom build was found to be the last one left."""
    out = []

    def take(r, why, what):
        out.append({"path": r["label"], "size": int(r["real_kb"]) * 1024,
                    "why": why, "what": "Stern Spike 2: " + what, "extra": []})

    for r in rows:
        if r.get("pinned") or r.get("use") or r.get("source") == "lost":
            continue
        if r.get("leftover"):
            last = int(r.get("copied") or 0)
            if last and now - last >= STALE_SECS:
                take(r, "leftover", "unfinished card copy " + r["label"])
            continue
        if r.get("source") == "changed":
            take(r, "dead", "cached card %s (its image was rebuilt or "
                 "replaced)" % r["label"])
            continue
        last = int(r.get("boot") or 0) or int(r.get("copied") or 0)
        if last and now - last >= UNUSED_SECS:
            take(r, "unused", "cached card " + r["label"])
    return out


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------

_WHY = {"leftover": "left behind by a run that ended without cleaning up",
        "unused": "not used for 30 days",
        "dead": "its image changed, so it can never be used again",
        "room": "the oldest-played, to keep room free",
        "cap": "the oldest-played, to keep the emulator games under their "
               "size cap"}


def tidy(force=False, cards=None, now=None, dry_run=False, wsl=None):
    """Run the automatic clean-up if it is due (or *force*).

    *cards* is ``(list_rows, drop_labels)`` for Spike 2's card cache (the
    web UI's emu_cache helpers), None to leave cards alone.  *wsl*: run the
    WSL half - None means "only if WSL is already running".  Returns the
    run's record (also saved, see :func:`load_state`), or None when nothing
    ran.  *dry_run* decides without deleting or saving."""
    if not dry_run and disabled():
        return None
    if not (force or dry_run or auto_enabled()):
        return None
    if not _lock.acquire(blocking=False):
        return None
    try:
        return _tidy(force, cards, time.time() if now is None else now,
                     dry_run, wsl)
    finally:
        _lock.release()


def _tidy(force, cards, now, dry_run, wsl):
    st = load_state()
    if wsl is None:
        wsl = wsl_disk.is_supported() and wsl_disk.is_running()
    if not (force or dry_run or due(now, st)):
        # Between full runs only the room is checked: one df, no du/find.
        if not wsl:
            return None
        try:
            u = wsl_disk.usage()
            room = _wsl_room({"free": u["free"], "used": u["used"]})
        except Exception:                                   # noqa: BLE001
            return None
        if room is None or room >= FLOOR_BYTES:
            return None
    scan, room = None, None
    if wsl:
        try:
            scan = parse_scan(wsl_disk._wsl_script(_SCAN, timeout=600))
            room = _wsl_room(scan)
        except Exception as exc:                            # noqa: BLE001
            log.info("space keeper: WSL scan failed (%s)", exc)

    plan = []
    if scan is not None:
        plan += [dict(p, where="wsl")
                 for p in plan_wsl(scan, now, room, cap=cache_cap())]
    try:
        plan += [dict(p, where="host")
                 for p in plan_host(host_temp.scan(include_empty=True), now)]
        pad_temp.prune_owners()
    except Exception as exc:                                # noqa: BLE001
        log.info("space keeper: temp folder scan failed (%s)", exc)
    if cards and scan is not None:      # listing cards runs wsl.exe
        try:
            plan += [dict(p, where="card")
                     for p in plan_cards(cards[0](), now)]
        except Exception as exc:                            # noqa: BLE001
            log.info("space keeper: card cache list failed (%s)", exc)

    if dry_run:
        return {"at": now, "room": room, "removed": plan,
                "freed": sum(p["size"] for p in plan), "dry_run": True}

    done = []
    wsl_items = [p for p in plan if p["where"] == "wsl"]
    if wsl_items:
        done += _remove_wsl(wsl_items)
    host_items = [p for p in plan if p["where"] == "host"]
    if host_items:
        try:
            host_temp.delete([p["path"] for p in host_items])
            done += [p for p in host_items if not os.path.exists(p["path"])]
        except Exception as exc:                            # noqa: BLE001
            log.info("space keeper: temp folder clean failed (%s)", exc)
    card_items = [p for p in plan if p["where"] == "card"]
    if card_items:
        try:
            cards[1]([p["path"] for p in card_items])
            left = {r["label"] for r in cards[0]()}
            done += [p for p in card_items if p["path"] not in left]
        except Exception as exc:                            # noqa: BLE001
            log.info("space keeper: card cache drop failed (%s)", exc)

    freed = sum(p["size"] for p in done)
    # PAD-1600: freed inside the app's Linux disks reaches Windows only by
    # a give-back; a big clean makes it due now, not at its next look
    owe = sum(p["size"] for p in done if p["where"] in ("wsl", "card"))
    for p in done:
        log.info("space keeper: removed %s (%s, %s)", p["path"], p["what"],
                 _WHY.get(p["why"], p["why"]))
    rec = {"at": now, "freed": freed, "count": len(done),
           "room": room, "wsl": scan is not None,
           "removed": [{k: p[k] for k in ("where", "what", "size", "why")}
                       for p in done][:200]}
    st["checked"] = now
    st["auto"] = auto_enabled()     # the box may have changed meanwhile
    if done:
        st["last"] = rec
        st["freed_total"] = int(st.get("freed_total") or 0) + freed
    if owe >= GIVEBACK_SLACK_BYTES:
        st["giveback_owed"] = now
    _save_state(st)
    return rec


def giveback_slack(size):
    """What a disk file of *size* bytes may hold above what it uses before
    it is given back: 5 GB, or 10% of the file, whichever is larger."""
    return max(GIVEBACK_SLACK_BYTES, int(GIVEBACK_SLACK_SHARE * (size or 0)))


def owe_giveback(freed, now=None):
    """A clean-up freed *freed* bytes inside the app's Linux disks: when that
    is more than the slack, the give-back is due at once instead of at its
    next daily look (PAD-1600).  True when it was marked."""
    if freed < GIVEBACK_SLACK_BYTES:
        return False
    st = load_state()
    st["giveback_owed"] = time.time() if now is None else now
    _save_state(st)
    return True


def record_giveback(rec=None, checked=None):
    """What the close-time give-back (core/disk_giveback.py, PAD-1458) did.
    *rec* ``{"at", "freed", "disks": [{"name", "before", "after"}]}`` when it
    compacted; *checked* alone when it looked and found nothing due, so the
    day starts again.  A run that found something busy saves neither (what
    a clean-up owed stays owed)."""
    st = load_state()
    if checked is not None:
        st["giveback_checked"] = checked
    # a look that started after the clean-up answered what it owed
    at = rec["at"] if rec is not None else checked
    if at is not None and float(st.get("giveback_owed") or 0) <= at:
        st.pop("giveback_owed", None)
    if rec is not None:
        st["giveback"] = rec
        st["giveback_checked"] = rec["at"]
        st["giveback_total"] = (int(st.get("giveback_total") or 0)
                                + int(rec.get("freed") or 0))
    _save_state(st)


def giveback_sentence(st=None, now=None):
    """'Gave back 23.4 GiB to Windows 2 hours ago.', or '' before the first."""
    st = load_state() if st is None else st
    now = time.time() if now is None else now
    g = st.get("giveback")
    if not g or not g.get("freed"):
        return ""
    s = "Gave back %s to Windows %s" % (_fmt(g["freed"]), _when(g["at"], now))
    total = int(st.get("giveback_total") or 0)
    if total > g["freed"]:
        s += " (%s in all)" % _fmt(total)
    return s + "."


def summary(st=None, now=None):
    """One sentence for the window: what the automatic clean-up last did,
    and what the last give-back to Windows returned (PAD-1458)."""
    st = load_state() if st is None else st
    now = time.time() if now is None else now
    g = giveback_sentence(st, now)
    if g and not st.get("checked"):
        # "It has not run on this PC yet." beside a give-back reads wrong
        return (g + ("" if auto_enabled(st) else
                     " It is turned off on this PC."))
    s = _summary(st, now)
    return (s + " " + g).strip() if g else s


def _summary(st, now):
    last = st.get("last")
    off = "" if auto_enabled(st) else " It is turned off on this PC."
    if not st.get("checked"):
        return off.strip() or "It has not run on this PC yet."
    if not last:
        return ("Last checked %s: nothing needed removing."
                % _when(st["checked"], now)) + off
    s = ("Last clean-up %s removed %d item%s and freed %s"
         % (_when(last["at"], now), last["count"],
            "" if last["count"] == 1 else "s", _fmt(last["freed"])))
    total = int(st.get("freed_total") or 0)
    if total > last["freed"]:
        s += " (%s in all)" % _fmt(total)
    s += "."
    if st["checked"] > last["at"] + 60:
        s += " Last checked %s." % _when(st["checked"], now)
    return s + off


def _fmt(n):
    n = float(n or 0)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return ("%d %s" % (n, unit)) if unit == "B" else (
                "%.1f %s" % (n, unit))
        n /= 1024.0


def _when(t, now):
    ago = max(0, now - float(t))
    if ago < 90:
        return "just now"
    if ago < 3600:
        return "%d minutes ago" % round(ago / 60)
    if ago < 36 * 3600:
        h = round(ago / 3600)
        return "%d hour%s ago" % (h, "" if h == 1 else "s")
    # PAD-1756: days, not "on 28 Nov 2026" (an English month the catalogs
    # could not translate)
    d = round(ago / 86400)
    return "%d day%s ago" % (d, "" if d == 1 else "s")


__all__ = ["tidy", "plan_wsl", "plan_host", "plan_cards", "parse_scan",
           "room_left", "summary", "load_state", "due", "disabled",
           "auto_enabled", "set_auto", "record_giveback", "giveback_sentence",
           "giveback_slack", "owe_giveback", "GIVEBACK_SLACK_SHARE",
           "GIVEBACK_SLACK_BYTES", "GIVEBACK_EVERY_SECS",
           "FLOOR_BYTES", "STALE_SECS", "UNUSED_SECS"]
