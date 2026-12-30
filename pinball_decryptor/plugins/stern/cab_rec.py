"""Recordings of a game's own cabinet lights (PAD-1516), for the Expression lights tab.

Jim-Beam (Bond Pro 1.06): "In my Bond 1.06 Pro Project I opened the speaker light tab and saw no stock light
animations ... Would it be possible to store/copy those animations to take it to other titles like Iron Maiden?"

Most games keep no frames of their cabinet shows: Bond's light-show engine DRAWS its speaker animation (in attract a
colour gradient travelling round the rings, then whole-ring colour flashes; in a game one background colour), so
there is nothing in its program to read as Led Zeppelin's frames are (:mod:`.cab_stock`). What it shows can be
RECORDED: while the project's card runs in the emulator, the rig samples the cabinet lights' LED channels
(``tools/spike2_emu/cabrec.py``, every :data:`PERIOD` ms) into a file of the project's. A show's ``rec`` step plays a
recording on the card (``cabshow.cfg`` ``rec`` / ``recmap``, pad_mode_runtime.c ``cab_rec_colour``) and in the
tab's preview, on any cabinet: each of its lights takes the recorded light nearest its own place (:func:`source_map`),
so Bond's 23 speaker lights play on Iron Maiden's added ring. The recording is made from the owner's own card on
their own PC and stays in their project; the app ships none.

A recording is ``<project>/cab_rec/<name>.bin`` (``PADCREC1``, u32 period ms, u32 frames, u32 lights, then frames x
lights x R,G,B) and ``<name>.json`` (its source game, and each recorded light's name, lane, side and place u).

PAD-2683: a PATTERN is the same file with ``"kind": "pattern"`` in its .json: frames the owner made or changed light by
light, or a part of a game's own show or of a recording kept to use again.
"""
import json
import os
import re
import struct

MAGIC = b"PADCREC1"
HEAD = 20
#: the sampling period: the game refreshes its LED boards about every 33 ms (tools/spike2_emu/ledframes.py)
PERIOD = 25
SECONDS_MAX = 300
DIR = "cab_rec"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.()-]{0,47}$")
#: the runtime's limit on one recording's bytes (pad_mode_runtime.c CAB_REC_MAX), and what a card carries of them all
BYTES_MAX = 16 << 20
CARD_BYTES_MAX = 64 << 20
#: PAD-2683: the kind of a file the owner made or changed ("" is a recording)
PATTERN = "pattern"
#: names Windows keeps for devices
_DEVICE_RE = re.compile(r"^(?:con|prn|aux|nul|com\d|lpt\d) *(?:\.|$)", re.I)


class RecError(ValueError):
    """A recording that cannot be made or read, in words for the page."""


# ---- the file ----------------------------------------------------------------------------------------------------
def pack(period, lights, frames):
    """The file's bytes: *frames*, a list of bytes objects of ``lights * 3`` each."""
    body = b"".join(frames)
    return MAGIC + struct.pack("<III", int(period), len(frames), int(lights)) + body


def unpack_head(b):
    """``(period, frames, lights)`` of a recording's bytes, or None when they are not one (or are cut short)."""
    if len(b) < HEAD or b[:8] != MAGIC:
        return None
    per, n, li = struct.unpack_from("<III", b, 8)
    if not per or not n or not li or len(b) != HEAD + n * li * 3:
        return None
    return per, n, li


def cut(data, first, end):
    """PAD-2683: frames *first* up to (not with) *end* of a recording's bytes, as a recording's bytes."""
    head = unpack_head(data)
    if head is None:
        raise RecError("the file is damaged")
    per, n, li = head
    first, end = max(0, int(first)), min(n, int(end))
    if end <= first:
        raise RecError("that part has no frames in it")
    return pack(per, li, [data[HEAD + f * li * 3:HEAD + (f + 1) * li * 3] for f in range(first, end)])


def valid_name(name):
    return isinstance(name, str) and bool(NAME_RE.match(name)) and not _DEVICE_RE.match(name)


# ---- a project's recordings --------------------------------------------------------------------------------------
def folder(project):
    return os.path.join(project, DIR)


def paths(project, name):
    base = os.path.join(folder(project), name)
    return base + ".bin", base + ".json"


def listing(project):
    """The project's recordings: ``[{name, kind, source, period, frames, lights, seconds, file, places}]`` (``places``:
    each recorded light's {name, lane, side, u}; ``kind``: :data:`PATTERN` or ""), by name; a broken pair is left out."""
    out = []
    d = folder(project) if project else ""
    if not d or not os.path.isdir(d):
        return out
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".json"):
            continue
        name = fn[:-5]
        b, j = paths(project, name)
        try:
            with open(j, encoding="utf-8") as f:
                meta = json.load(f)
            with open(b, "rb") as f:
                raw = f.read(HEAD)
            head = struct.unpack_from("<III", raw, 8) if len(raw) == HEAD and raw[:8] == MAGIC else None
        except (OSError, ValueError):
            continue
        if head is None or not all(head):
            continue
        per, n, li = head
        if os.path.getsize(b) != HEAD + n * li * 3 or len(meta.get("places") or []) != li:
            continue
        out.append({"name": name, "kind": PATTERN if meta.get("kind") == PATTERN else "",
                    "source": str(meta.get("source") or ""), "period": per, "frames": n, "lights": li,
                    "seconds": round(per * n / 1000.0, 1), "file": b, "places": meta["places"]})
    return out


def find(project, name):
    return next((r for r in listing(project) if r["name"] == name), None)


def free_name(project, base):
    """*base* (made a valid name), or with a number after it, not yet among the project's recordings."""
    base = re.sub(r"[^A-Za-z0-9 _.()-]", " ", str(base or "")).strip()[:40] or "Recording"
    if not base[0].isalnum():
        base = "Recording " + base
    have = {r["name"] for r in listing(project)}
    name, n = base, 2
    while name in have or os.path.exists(paths(project, name)[0]):
        name = "%s %d" % (base, n)
        n += 1
    return name


def place(p):
    """What a file keeps of light *p*: its name, lane, side and place u, and its row's height v on a backbox with rows of
    lights (PAD-2688, plugins/maker_lights.py)."""
    return {k: p[k] for k in ("name", "lane", "side", "u", "v") if k != "v" or k in p}


def save(project, name, source, places, data, kind=""):
    """The recording *data* (:func:`pack`'s bytes) as *name* in *project*, with its source game and its lights'
    *places* ([{name, lane, side, u}], one a recorded light); *kind* :data:`PATTERN` for one the owner made. Each file is
    replaced whole or not at all."""
    head = unpack_head(data)
    if head is None or head[2] != len(places):
        raise RecError("the recording came back cut short or for other lights")
    if not valid_name(name):
        raise RecError("%r is not a name a recording can have" % name)
    os.makedirs(folder(project), exist_ok=True)
    b, j = paths(project, name)
    meta = {"source": source, "places": [place(p) for p in places]}
    if kind:
        meta["kind"] = kind
    _replace(b, data)
    _replace(j, json.dumps(meta, indent=1).encode("utf-8"))
    return find(project, name)


def _replace(path, data):
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def rename(project, name, new):
    """PAD-2683: recording *name* called *new* from now on. The shows that play it are the caller's to change."""
    if find(project, name) is None:
        raise RecError("\"%s\" is not in this project any more" % name)
    if not valid_name(new):
        raise RecError("a name has letters, numbers, spaces and _ . ( ) - in it, 48 at most, and starts with a "
                       "letter or a number")
    if new == name:
        return
    if new.lower() != name.lower() and any(os.path.exists(p) for p in paths(project, new)):
        raise RecError("\"%s\" is taken: pick another name" % new)
    (b, j), (b2, j2) = paths(project, name), paths(project, new)
    os.rename(b, b2)
    try:
        os.rename(j, j2)
    except OSError:
        os.rename(b2, b)
        raise


def remove(project, name):
    for p in paths(project, name):
        try:
            os.remove(p)
        except OSError:
            pass


def copy_into(src_project, dst_project, name):
    """PAD-1516: recording *name* of *src_project* in *dst_project* too; its name there (the same unless the other
    project has another recording of that name), or "" when *src_project* has none."""
    r = find(src_project, name)
    if r is None:
        return ""
    with open(r["file"], "rb") as f:
        return bring(dst_project, name, r["source"], r["places"], f.read(), r["kind"])


def bring(project, name, source, places, data, kind=""):
    """PAD-2676: a recording from outside *project* put into it, as *name* or, when that is another recording's, a name
    beside it; one the project already has is not added twice. Returns its name there."""
    head = unpack_head(data)
    for r in sorted(listing(project), key=lambda r: r["name"] != name):
        if (r["period"], r["frames"], r["lights"]) == head and r["places"] == places:
            with open(r["file"], "rb") as f:
                if f.read() == data:
                    return r["name"]
    if os.path.exists(paths(project, name)[0]):
        name = free_name(project, name)
    save(project, name, source, places, data, kind)
    return name


# ---- where its lights go on a cabinet ----------------------------------------------------------------------------
def _dist(a, b, ring):
    d = abs(int(a) - int(b))
    return min(d, 1000 - d) if ring else d


def source_map(places, lights):
    """Each of *lights* (the cabinet's, in the runtime's order: {lane, side, u}) -> the recorded light it plays (an
    index into *places*), -1 for none. A light takes the recorded light of its own lane nearest its place u (round
    the ring for a speaker), on its own side when the recording has that side, else on either. PAD-2677: a light of a
    side's top or bottom ring takes the recorded one of the same ring; a cabinet with one ring a side takes the bottom
    ring's, the big speaker. A recorded light's place on such a ring is by its name (recordings made before the two were
    told apart have it along both). PAD-2688: on the cabinet it was made for each light plays its own; a light in one of
    several rows (``v`` its row's height) takes the nearest row's."""
    from . import lampmap as LM
    if [p.get("name") for p in places] == [L.get("name") for L in lights]:
        return list(range(len(places)))
    tiers = [LM.speaker_tier(p.get("name")) for p in places]
    us = [LM.tier_u(p.get("name")) if t else p.get("u", 0) for p, t in zip(places, tiers)]
    out = []
    for L in lights:
        lane = L.get("lane")
        cand = [i for i, p in enumerate(places) if p.get("lane") == lane]
        side = L.get("side") or 0
        same = [i for i in cand if (places[i].get("side") or 0) == side]
        pool = same or cand
        want = {1: "T", -1: "B"}.get(L.get("tier") or 0, "B")
        pool = [i for i in pool if tiers[i] == want] or pool
        if not pool:
            out.append(-1)
            continue
        if "v" in L:                                    # a straight row, not a ring
            rows = {places[i].get("v", 0) for i in pool}
            at = min(rows, key=lambda v: (abs(v - L["v"]), v))
            pool = [i for i in pool if places[i].get("v", 0) == at]
        out.append(min(pool, key=lambda i: (_dist(us[i], L.get("u", 0), lane == 1 and "v" not in L), i)))
    return out


# ---- what the rig samples ----------------------------------------------------------------------------------------
#: PAD-2643: the board a Spike 3 cabinet's I/O group is on (padled's node): every Spike 3 port has the strips in group
#: 1 and the speakers in group 3, and AC/DC Remastered's and Fallout's rig runs light nodes 2 and 7 for them
SPIKE3_NODES = {1: 2, 3: 7}
_PORT_LAMP = re.compile(r"^cablamp\s+\S+\s+\d+\s+([^#]*?)\s*#.*?I/O group (\d+) index (\d+)")


def channels_from_port(path, places):
    """PAD-2643: :func:`channels` for a Spike 3 title, off its port's ``cablamp`` lines (each names its light's red
    channel; the wires run G, R, B), in the order of *places* (:func:`.cab_shows.layout_from_port`)."""
    at = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = _PORT_LAMP.match(line)
            if m and int(m.group(2)) in SPIKE3_NODES:
                node, red = SPIKE3_NODES[int(m.group(2))], int(m.group(3))
                at[m.group(1)] = [(node, red), (node, red - 1), (node, red + 1)]
    if any(p["name"] not in at for p in places):
        raise RecError("this title's light list does not say where every light is wired")
    return [at[p["name"]] for p in places]


def channels(elf):
    """For each cabinet light of the game program *elf* (:func:`.lampmap.cabinet`'s order, the runtime's), its LED
    channels as ``[(node, channel), ...]`` (R, G, B, or the one): the light's board is padled node group + 1, its
    channel the device index (the strips are wired G, R, B: Bond Pro 1.06 SPEAKER 1-G index 0, 1-R index 1, 1-B
    index 2, on node 7)."""
    from . import lampmap as LM
    t = LM.find_tables(elf)
    out = []
    for c in LM.cabinet(elf, t):
        out.append([(t["lights"][i]["group"] + 1, t["lights"][i]["index"]) for i in c["lights"]])
    return out


def map_arg(chans):
    """``cabrec.py --map``: one light a ``;``, its channels ``node:channel`` by ``,``."""
    return ";".join(",".join("%d:%d" % nc for nc in light) for light in chans)
