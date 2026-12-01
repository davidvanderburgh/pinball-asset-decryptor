"""What is inside the app's Linux: every byte of it, accounted for (PAD-1753).

Manage disk space listed what it RECOGNISED - staging folders by name, the
emulators' ``/var/tmp/pad_<rig>`` folders - and nothing else, so a Linux disk
with 94 GiB in use could show 70 GiB of items and say nothing of the rest:
a "settings" folder that had grown to 17 GiB, 2 GiB overrides and old job
folders in the Spike 2 slots, a thousand files in ``/tmp``.  David: "I don't
want any hidden files taking up space."

This module measures the whole disk in one pass (:func:`scan`: one ``du`` of
``/``, which agrees with ``df`` to the megabyte) and sorts it into five
groups whose sizes add up to what is in use (:func:`build`):

``games``    the emulators' unpacked games and Pythons   remade when needed
``staging``  leftovers of extracts and builds            safe to delete
``scratch``  working files: /tmp, build folders, jobs    remade when needed
``keep``     settings, high scores, saves, overrides     NOT remade
``system``   the Linux itself and the app's tools        needed

The first three can go in one click (Shrink to smallest); ``keep`` items can
be ticked one by one and the confirm says what is lost; ``system`` is shown
and cannot be ticked.  Whatever nothing above claims lands in ``system`` as
"Everything else", so the list always adds up.

In a Linux that is the user's own (no PAD-Runtime, or PAD_RUNTIME=0) only
what the app made is offered: ``/tmp`` there is his, shown and left alone.
"""

import posixpath
import re

from . import runtime, wsl_disk

MIN_BYTES = 1 << 20

#: tree locations (beside shellx_disk's): removable and remade / not remade
LOC_IN = "in"
LOC_KEEP = "keep"

#: "everything smaller in /tmp": one row, one token instead of 1,500 paths
SMALL = "/tmp/*"

_NAME = r"[A-Za-z0-9_.+\- ]+"
_SLOT_RE = re.compile(r"^/home/[a-z_][a-z0-9_-]*/padslots/(\d+)/(%s)$" % _NAME)
_TMP_RE = re.compile(r"^/tmp/(%s)$" % _NAME)
_VAR_RE = re.compile(r"^/var/tmp/(%s)$" % _NAME)
_RIG_ROOT_RE = re.compile(r"^pad_[a-z0-9_]+$")
_KEPT_RE = re.compile(
    r"^/var/tmp/(pad_[a-z0-9_]+)/(nv\d*|home)(?:/(%s))?$" % _NAME)
_S3_RE = re.compile(r"^/var/tmp/pad-s3/(%s)$" % _NAME)
_ROOT_CACHE = "/root/.cache"

#: /var/tmp names the app builds again by itself (the multi-boot menus and
#: their build trees, the custom-modes work folder): scratch.  Any other
#: name there is not known to be remade, so it is offered as ``keep``.
_VAR_SCRATCH_RE = re.compile(
    r"^((spk|s3|bof|dp|jjp)select(_[A-Za-z0-9_.]+)?(\.\d+)?"
    r"|pad_grow_.*|mkmulticard_mnt_.*|criubuild|pad-criu|pad-s3proof)$")
#: a slot's own plumbing: the overlay's work folder and its mount point
_SLOT_PLUMBING = ("work", "root")

# One du of the whole disk (-x: this filesystem only, so a mounted card or
# image is not counted here), printed down to the depth each area is drawn
# at; then every path a process or a mount is using - a working folder, a
# command line, a mount point, an overlay's layers, a loop device's file.
_SCAN = r"""
du -xa -B1 -d 5 / 2>/dev/null | awk -F'\t' '
{ p=$2; n=split(p, a, "/"); d=(p=="/")?0:n-1
  if (d<=1) { print; next }
  if (p ~ /^\/(tmp|root|home|var|opt|usr)\/[^\/]+$/) { print; next }
  if (p ~ /^\/(var\/tmp|home\/[^\/]+)\/[^\/]+$/) { print; next }
  if (p ~ /^\/(var\/tmp\/pad[_-][a-z0-9_]+|home\/[^\/]+\/padslots)\/[^\/]+$/) { print; next }
  if (p ~ /^\/var\/tmp\/pad[_-][a-z0-9_]+\/[^\/]+\/[^\/]+$/) { print; next }
  if (p ~ /^\/home\/[^\/]+\/padslots\/[^\/]+\/[^\/]+$/) { print; next }
}'
echo "#busy"
""" + r"""
{ for p in /proc/[0-9]*; do
    readlink "$p/cwd" 2>/dev/null
    tr '\0' '\n' < "$p/cmdline" 2>/dev/null; echo
  done
  cat /proc/self/mountinfo 2>/dev/null
  cat /sys/block/loop*/loop/backing_file 2>/dev/null
} | grep -aoE '/(tmp|var/tmp|home|root)/[A-Za-z0-9_.+/-]+' | sort -u
true
"""

# The small things in /tmp, removed where they are found: a plain file or a
# folder under 1 MiB that nothing uses - never a mount point, a socket, a
# pipe or a dot-name (/tmp/.X11-unix is the display).  Prints what it freed.
_SWEEP_SMALL = r"""
busy=$(mktemp)
{ for p in /proc/[0-9]*; do
    readlink "$p/cwd" 2>/dev/null
    tr '\0' '\n' < "$p/cmdline" 2>/dev/null; echo
  done
  cat /proc/self/mountinfo 2>/dev/null
  cat /sys/block/loop*/loop/backing_file 2>/dev/null
} | grep -aoE '/tmp/[A-Za-z0-9_.+-]+' | sort -u > "$busy"
freed=0
for f in /tmp/*; do
  [ "$f" = "$busy" ] && continue
  [ -L "$f" ] || [ -f "$f" ] || [ -d "$f" ] || continue
  if [ -d "$f" ] && [ ! -L "$f" ]; then mountpoint -q "$f" && continue; fi
  grep -qxF "$f" "$busy" && continue
  s=$(du -sx -B1 "$f" 2>/dev/null | cut -f1)
  [ -n "$s" ] || continue
  [ "$s" -lt %d ] || continue
  rm -rf --one-file-system "$f" 2>/dev/null && freed=$((freed + s))
done
rm -f "$busy"
echo "$freed"
"""


def own():
    """Whether the Linux the app uses is its own (PAD-Runtime)."""
    try:
        return runtime.wsl_distro() == runtime.DISTRO
    except Exception:                                   # noqa: BLE001
        return False


def parse(out):
    """The scan's output -> ``{"sizes": {path: bytes}, "busy": [path]}``."""
    sizes, busy, part = {}, [], 0
    for line in out.splitlines():
        line = line.rstrip("\r")
        if line == "#busy":
            part = 1
        elif part:
            if line.startswith("/"):
                busy.append(line)
        else:
            size, tab, path = line.partition("\t")
            if tab and path.startswith("/"):
                try:
                    sizes[path] = int(size)
                except ValueError:
                    pass
    return {"sizes": sizes, "busy": busy}


def scan():
    """Measure the app's Linux: see :func:`parse`, plus ``own``."""
    data = parse(wsl_disk._wsl_script(_SCAN, timeout=900))
    data["own"] = own()
    return data


def _is_busy(path, busy):
    return any(b == path or b.startswith(path + "/") for b in busy)


def deletable(path, is_own=True):
    """The class a path may be deleted as (LOC_IN: remade when needed,
    LOC_KEEP: not remade), or None when this module never deletes it.  The
    page's ticks are checked against this again before anything is removed."""
    if path == SMALL:
        return LOC_IN if is_own else None
    if ".." in path.split("/") or path.endswith("/."):
        return None
    m = _SLOT_RE.match(path)
    if m:
        name = m.group(2)
        if name in _SLOT_PLUMBING:
            return None
        if name == "runs" or name.startswith("rigjob."):
            return LOC_IN
        return LOC_KEEP
    m = _KEPT_RE.match(path)
    if m:
        return LOC_KEEP
    if _S3_RE.match(path):
        return LOC_KEEP
    if not is_own:
        return None
    if path == _ROOT_CACHE:
        return LOC_IN
    m = _TMP_RE.match(path)
    if m:
        return None if m.group(1).startswith(".") else LOC_IN
    m = _VAR_RE.match(path)
    if m:
        name = m.group(1)
        if name.startswith(".") or _RIG_ROOT_RE.match(name) or name == "pad-s3":
            return None             # an emulator's root: its items, not it
        return LOC_IN if _VAR_SCRATCH_RE.match(name) else LOC_KEEP
    return None


def _item(path, name, size, busy, is_own, why=""):
    loc = deletable(path, is_own)
    return {"path": path, "name": name, "size": size, "loc": loc or "",
            "live": bool(loc) and _is_busy(path, busy),
            "why": "" if loc else (why or "Needed by the app.")}


def _group(groups, name):
    return groups.setdefault(name, [])


def build(data, known=()):
    """The five groups, largest first inside each: ``[{key, name, hint,
    size, groups: [{name, size, items: [{path, name, size, loc, live,
    why}]}]}]``.  *known*: the entries the staging and emulator scans
    already list (``location`` wsl / rig), drawn here under their own keys
    so a tick here is the same tick as on the Clean up tab.  The sizes add
    up to the ``du`` total: what nothing claims is "Everything else"."""
    sizes, busy = data.get("sizes") or {}, data.get("busy") or []
    is_own = bool(data.get("own"))
    total = sizes.get("/", 0)
    kids = {}
    for p in sizes:
        if p != "/":
            kids.setdefault(posixpath.dirname(p), []).append(p)

    def big(parent):
        return sorted((p for p in kids.get(parent, [])
                       if sizes[p] >= MIN_BYTES),
                      key=lambda p: sizes[p], reverse=True)

    games, staging, scratch, keep, system = {}, {}, {}, {}, {}
    claimed = set()                 # paths a known entry already covers
    for e in known:
        if e.get("location") not in ("wsl", "rig"):
            continue
        claimed.add(e["path"])
        # this scan's own figure where it has one: the emulator scan
        # measures each game by itself, so what two games share (hard
        # links) is in both and the rows passed what is in use by 16 GiB
        _group(games if e["location"] == "rig" else staging,
               e.get("manufacturer") or "Other").append({
                   "path": e["path"], "name": e.get("detail") or e["path"],
                   "size": sizes.get(e["path"], e["size"]),
                   "loc": e["location"],
                   "live": bool(e.get("live")), "why": ""})

    # /var/tmp: the emulators' saved data, then whatever else is there
    for root in big("/var/tmp"):
        name = posixpath.basename(root)
        if root in claimed:
            continue
        if _RIG_ROOT_RE.match(name):
            maker = wsl_disk.RIG_MAKERS.get(name, "Emulator")
            for sub in kids.get(root, []):
                if not _KEPT_RE.match(sub):
                    # what the emulator scan does not list (a mount folder,
                    # a run's small files) is still shown
                    if sizes[sub] >= MIN_BYTES and not any(
                            c == sub or c.startswith(sub + "/")
                            for c in claimed):
                        _group(system, maker).append(_item(
                            sub, "%s/%s" % (name, posixpath.basename(sub)),
                            sizes[sub], busy, False,
                            "The emulator's own working folder."))
                    continue
                inner = big(sub)
                if inner:
                    for p in inner:
                        _group(keep, maker).append(_item(
                            p, "%s (%s/%s)" % (posixpath.basename(p), name,
                                               posixpath.basename(sub)),
                            sizes[p], busy, is_own))
                elif sizes[sub] >= MIN_BYTES:
                    _group(keep, maker).append(_item(
                        sub, "%s/%s" % (name, posixpath.basename(sub)),
                        sizes[sub], busy, is_own))
            continue
        if name == "pad-s3":
            for p in big(root):
                _group(keep, "Spike 3 emulator").append(_item(
                    p, posixpath.basename(p), sizes[p], busy, is_own))
            continue
        loc = deletable(root, is_own)
        where = keep if loc == LOC_KEEP else scratch if loc else system
        _group(where, "/var/tmp").append(_item(
            root, name, sizes[root], busy, is_own,
            "This Linux is your own: the app only removes what it made."))

    # /tmp: everything of a size by name, the rest as one row
    small = 0
    for p in kids.get("/tmp", []):
        if p in claimed:
            continue
        name = posixpath.basename(p)
        if sizes[p] >= MIN_BYTES:
            where = scratch if deletable(p, is_own) else system
            _group(where, "/tmp").append(_item(
                p, name, sizes[p], busy, is_own,
                "This Linux is your own: the app only removes what it made."))
        elif not name.startswith("."):
            small += sizes[p]
    if small >= MIN_BYTES and is_own:
        n = sum(1 for p in kids.get("/tmp", [])
                if sizes[p] < MIN_BYTES and p not in claimed
                and not posixpath.basename(p).startswith("."))
        _group(scratch, "/tmp").append({
            "path": SMALL, "name": "%d smaller files and folders" % n,
            "size": small, "loc": LOC_IN, "live": False, "why": ""})
    cache = sizes.get(_ROOT_CACHE, 0)
    if cache < MIN_BYTES:
        cache = 0
    if cache:
        _group(scratch if deletable(_ROOT_CACHE, is_own) else system,
               "Download caches").append(_item(
            _ROOT_CACHE, "/root/.cache", sizes[_ROOT_CACHE], busy, is_own,
            "This Linux is your own: the app only removes what it made."))

    # /home: the Spike 2 emulator's slots, its Linux files, anything else
    for home in kids.get("/home", []):
        for p in big(home):
            name = posixpath.basename(p)
            if name == "padslots":
                for slot in sorted(kids.get(p, [])):
                    n = posixpath.basename(slot)
                    for c in big(slot):
                        cn = posixpath.basename(c)
                        loc = deletable(c, is_own)
                        label = ("Slot %s: settings, high scores and saves"
                                 % n if cn == "upper" else
                                 "Slot %s: %s" % (n, cn))
                        where = (scratch if loc == LOC_IN else
                                 keep if loc == LOC_KEEP else system)
                        _group(where, "Spike 2 emulator").append(_item(
                            c, label, sizes[c], busy, is_own))
            elif name == "spike2root":
                _group(system, "Spike 2 emulator").append(_item(
                    p, "The emulator's own Linux files", sizes[p], busy,
                    is_own, "Every Spike 2 slot runs on top of these."))
            elif name == "cardcache":
                _group(system, "Spike 2 emulator").append(_item(
                    p, "Cached cards", sizes[p], busy, False,
                    "Remove cached cards under Spike 2 card disk."))
            else:
                _group(system, home).append(_item(
                    p, name, sizes[p], busy, False))

    # the Linux itself
    for p in big("/"):
        if p in ("/tmp", "/home", "/var"):
            continue
        size = sizes[p] - (cache if p == "/root" else 0)
        if size >= MIN_BYTES:
            _group(system, "Linux").append(_item(
                p, p, size, busy, False, "Part of the Linux system."))
    var_rest = sizes.get("/var", 0) - sizes.get("/var/tmp", 0)
    if var_rest >= MIN_BYTES:
        _group(system, "Linux").append(_item(
            "/var", "/var (without /var/tmp)", var_rest, busy, False,
            "Part of the Linux system."))

    spec = (
        ("games", "Emulators' unpacked games", wsl_hint("games"), games),
        ("staging", "Leftovers of extracts and builds", wsl_hint("staging"),
         staging),
        ("scratch", "Working files", wsl_hint("scratch"), scratch),
        ("keep", "Settings, high scores and saves", wsl_hint("keep"), keep),
        ("system", "Linux and the app's tools", wsl_hint("system"), system),
    )
    out, listed = [], 0
    for key, name, hint, groups in spec:
        gl = []
        for gname, items in groups.items():
            items.sort(key=lambda i: i["size"], reverse=True)
            gl.append({"name": gname, "items": items,
                       "size": sum(i["size"] for i in items)})
        gl.sort(key=lambda g: g["size"], reverse=True)
        size = sum(g["size"] for g in gl)
        listed += size
        out.append({"key": key, "name": name, "hint": hint, "size": size,
                    "groups": gl})
    rest = total - listed
    if rest >= MIN_BYTES:
        out[-1]["groups"].append({"name": "Everything else", "size": rest,
                                  "items": [{
                                      "path": "/", "name": "Small files, and "
                                      "what is shared between the rows above",
                                      "size": rest, "loc": "", "live": False,
                                      "why": "Not one thing that can be "
                                             "removed."}]})
        out[-1]["size"] += rest
    return [c for c in out if c["groups"]]


_HINTS = {
    "games": "Unpacked again on a game's next Start, so deleting one only "
             "makes that Start slower.",
    "staging": "Left by crashed or canceled runs. Safe to delete.",
    "scratch": "Build folders, job leftovers and temporary files. The app "
               "makes them again when it needs them.",
    "keep": "Never made again: deleting one loses those settings, scores "
            "or saves for good. Tick these one by one.",
    "system": "The Linux itself. Shown so that everything adds up; it "
              "cannot be removed here.",
}


def wsl_hint(key):
    return _HINTS[key]


def delete(paths):
    """Remove *paths* (each one :func:`deletable`, none in use); returns the
    bytes freed.  Raises :class:`wsl_disk.WslDiskError` before anything is
    deleted when a path is not one of ours or something is using it."""
    paths = [p.strip() for p in paths if p and p.strip()]
    if not paths:
        return 0
    is_own = own()
    for p in paths:
        if not deletable(p, is_own):
            raise wsl_disk.WslDiskError(
                "Refusing to delete %r: not something the app removes." % p)
    sweep = SMALL in paths
    paths = [p for p in paths if p != SMALL]
    freed = 0
    if paths:
        busy = parse(wsl_disk._wsl_script(
            'echo "#busy"\n' + _SCAN.split('echo "#busy"\n', 1)[1],
            timeout=120))["busy"]
        used = [p for p in paths if _is_busy(p, busy)]
        if used:
            raise wsl_disk.WslDiskError(
                "Still in use: %s. Stop the game or the job that is using "
                "it first; nothing was deleted." % ", ".join(used))
        # a slot's saves go with the overlay's work folder (slot.sh reset)
        extra = [posixpath.dirname(p) + "/work" for p in paths
                 if _SLOT_RE.match(p) and posixpath.basename(p) == "upper"]
        quoted = " ".join("'%s'" % p for p in paths + extra)
        out = wsl_disk._wsl_bash(
            "du -scx -B1 %s 2>/dev/null | tail -1 | cut -f1" % quoted,
            timeout=300)
        try:
            freed = int(out.strip())
        except ValueError:
            freed = 0
        left = wsl_disk._wsl_script(
            'paths=(%s)\nrm -rf --one-file-system "${paths[@]}" 2>/dev/null\n'
            'for p in "${paths[@]}"; do [ -e "$p" ] && echo "$p"; done\ntrue\n'
            % quoted, timeout=600)
        left = [p for p in (s.strip() for s in left.split("\n")) if p]
        if left:
            raise wsl_disk.WslDiskError(
                "Could not delete %s - something in it is still in use."
                % ", ".join(left))
    if sweep:
        out = wsl_disk._wsl_script(_SWEEP_SMALL % MIN_BYTES, timeout=600)
        try:
            freed += int(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            pass
    return freed
