"""PAD-2683: expression light patterns made light by light.

silentcorp_co (Discord): "Convert factory shows into editable lighting timelines. Expose individual LED colors and
positions ... Provide individual pixel control for AI-generated shows."

A pattern is a :mod:`.cab_rec` file with ``kind`` "pattern": a color for every light in every frame. Here are the
cabinet's strips by name (:func:`strips`: what the editor's rows are and what an AI calls them), and the form an AI writes
such a pattern in and reads it back (:func:`from_words`, :func:`to_words`): frames that name only the lights that are lit,
by ranges, because a chat AI loses count in a string of 48 colors.
"""
import json
import re

from . import cab_rec as CR
from . import cab_shows as CS

PERIOD = CR.PERIOD
#: an AI's pattern is at most this long, and one of the show's own goes into the text when it is no longer than this
MS_MAX = CS.STEP_MS_MAX
WORDS_FRAMES = 40
WORDS_CHARS = 12000
#: faults told of one pattern: an AI's loop writes the same one a hundred times
FAULTS = 5

_SIDES = {-1: "left", 1: "right", 0: ""}
_TIERS = {1: "top", -1: "bottom", 0: ""}
_STRIPS = {"IN": "inner", "OUT": "outer", "": ""}


def strips(lights):
    """The cabinet's strips and rings: ``[{key, label, lane, idx}]``, ``idx`` their lights (indices into *lights*,
    :func:`.cab_shows.layout`'s) from a blade's bottom up and clockwise round a speaker from its top."""
    from . import lampmap as LM
    if lights and "strip" in lights[0]:                 # PAD-2688: another maker's, its rows named by its lamps
        by = {}
        for i, x in enumerate(lights):
            by.setdefault(x["strip"], []).append(i)
        return [{"key": k, "label": lights[idx[0]]["strip_name"], "lane": lights[idx[0]]["lane"],
                 "idx": sorted(idx, key=lambda i: (lights[i].get("u", 0), i))} for k, idx in by.items()]
    groups = {}
    for i, x in enumerate(lights or ()):
        lane = x.get("lane") or 0
        at = (lane, x.get("side") or 0, -(x.get("tier") or 0), LM.cabinet_strip(x.get("name")) if not lane else "")
        groups.setdefault(at, []).append(i)
    out = []
    for lane, side, tier, strip in sorted(groups):
        idx = sorted(groups[(lane, side, tier, strip)], key=lambda i: (lights[i].get("u", 0), i))
        where = [w for w in (_SIDES[side], _TIERS[-tier]) if w]
        if lane:
            label = " ".join([*where, "speaker"]) if where else "speaker lights"
        else:
            label = " ".join([*where, "blade" if where else "blades"]) + (", %s strip" % _STRIPS[strip] if strip else "")
        out.append({"key": "_".join([CS.LANES[lane], *where, *([_STRIPS[strip]] if strip else [])]),
                    "label": label[0].upper() + label[1:], "lane": lane, "idx": idx})
    return out


def _matching(key, rows):
    """The strips a key of an AI's frame names: "speakers_left", "blades_right_outer", "blades" (all of them)."""
    if rows and rows[0]["key"].split("_")[0] in ("cabinet", "backbox"):       # "cabinet_left" is all of its rows
        flat = [(r["key"].replace("_", ""), r) for r in rows]
        return [r for k, r in flat if k == key] or [r for k, r in flat if key == "all" or k.startswith(key)]
    rest, parts = key, set()
    for _again in range(3):
        for w in ("left", "right", "top", "bottom", "inner", "outer"):
            if rest.startswith(w) and rest != w:
                rest = rest[len(w):]
                parts.add(w)
            elif rest.endswith(w) and rest != w:
                rest = rest[:-len(w)]
                parts.add(w)
    lane = {"blades": 0, "blade": 0, "speakers": 1, "speaker": 1, "speakerlights": 1}.get(rest)
    if rest == "all" and not parts:
        return rows
    if lane is None:
        return []
    return [r for r in rows if r["lane"] == lane and parts <= set(r["key"].split("_"))]


def _numbers(v, most):
    """The light numbers in "1-4", "9" or "1, 3, 5-7" as a list, or None when it is none or one is past *most*."""
    if str(v).strip().lower() == "all":
        return list(range(1, most + 1))
    out = []
    for part in str(v).split(","):
        m = re.match(r"^\s*(\d{1,4})\s*(?:(?:-|\u2013|to|\.\.)\s*(\d{1,4})\s*)?$", part)
        if not m:
            return None
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if a > b:
            a, b = b, a
        if a < 1 or b > most:
            return None
        out += range(a, b + 1)
    return out


def from_words(name, raw, lights):
    """An AI's pattern *raw* (``{"frames": [{"ms", "<row>": {"1-4": "#rrggbb"} or "#rrggbb"}]}``) on this cabinet's
    *lights*: ``(the file's bytes or None, [every fault, in words])``."""
    from .cab_words import _color, _key, _number
    who = 'Pattern "%s"' % str(name)[:48]
    if not CR.valid_name(name):
        return None, ['%s: a name has letters, numbers, spaces and _ . ( ) - in it, 48 at most, and starts with a letter '
                      "or a number." % who]
    frames = raw.get("frames") if isinstance(raw, dict) else raw
    if not isinstance(frames, list) or not frames:
        return None, ['%s has no "frames".' % who]
    rows, probs, out, total = strips(lights), [], [], 0
    most = min(MS_MAX // PERIOD, (CR.BYTES_MAX - CR.HEAD) // (len(lights) * 3))
    for i, fr in enumerate(frames):
        where = "%s, frame %d" % (who, i + 1)
        if len(probs) >= FAULTS:
            break
        if not isinstance(fr, dict):
            probs.append("%s is not a frame." % where)
            continue
        px, ms = bytearray(len(lights) * 3), None
        for k, v in fr.items():
            key = _key(k)
            if key == "ms":
                ms = _number(v)
                continue
            if v is None:
                continue
            mine = _matching(key, rows)
            if not mine:
                probs.append('%s: there are no lights called "%s". The rows are %s.' % (
                    where, str(k)[:40], ", ".join(r["key"] for r in rows)))
                continue
            long = max(len(r["idx"]) for r in mine)
            for nums, col in (v if isinstance(v, dict) else {"all": v}).items():
                c, at = _color(col), _numbers(nums, long)
                if c is None:
                    probs.append('%s: "%s" is not a color. Write it as #rrggbb.' % (where, str(col)[:40]))
                elif at is None:
                    probs.append('%s: "%s" has lights 1 to %d, not "%s".' % (where, str(k)[:40], long, str(nums)[:40]))
                else:
                    rgb = bytes.fromhex(c[1:])
                    for r in mine:
                        for n in at:
                            if n <= len(r["idx"]):
                                px[3 * r["idx"][n - 1]:3 * r["idx"][n - 1] + 3] = rgb
        if ms is None or ms < 1:
            probs.append('%s needs an "ms": how long it lasts, in milliseconds.' % where)
            continue
        n = max(1, int(round(ms / PERIOD)))
        total += n
        if total > most:
            probs.append("%s is too long: a pattern lasts %d seconds at most." % (who, most * PERIOD // 1000))
            break
        out += [bytes(px)] * n
    if probs:
        return None, probs[:FAULTS]
    return CR.pack(PERIOD, len(lights), out), []


def fit(data, src_map):
    """A pattern's or recording's frames as this cabinet's lights show them (*src_map*: :func:`.cab_rec.source_map`): a
    bytes object a frame."""
    _per, n, li = CR.unpack_head(data)
    body, size, row = data[CR.HEAD:], li * 3, len(src_map) * 3
    out = bytearray(n * row)
    for k, src in enumerate(src_map):
        if 0 <= src < li:
            for c in range(3):
                out[k * 3 + c::row] = body[src * 3 + c::size]
    return [bytes(out[f * row:(f + 1) * row]) for f in range(n)]


def to_words(period, frames, lights):
    """Frames of this cabinet's *lights* in :func:`from_words`'s form, or None when there are too many different ones for a
    text (a whole show of the game's)."""
    if period % PERIOD:
        return None
    runs = []
    for fr in frames:
        if runs and runs[-1][0] == fr:
            runs[-1][1] += 1
        elif len(runs) >= WORDS_FRAMES:
            return None
        else:
            runs.append([fr, 1])
    rows, out = strips(lights), []
    for fr, n in runs:
        one = {"ms": n * period}
        for r in rows:
            cols = ["#" + fr[3 * i:3 * i + 3].hex() for i in r["idx"]]
            if set(cols) == {"#000000"}:
                continue
            if len(set(cols)) == 1:
                one[r["key"]] = cols[0]
                continue
            got, a = {}, 0
            for b in range(1, len(cols) + 1):
                if b == len(cols) or cols[b] != cols[a]:
                    if cols[a] != "#000000":
                        got[str(b) if b == a + 1 else "%d-%d" % (a + 1, b)] = cols[a]
                    a = b
            one[r["key"]] = got
        out.append(one)
    return {"frames": out} if len(json.dumps(out)) <= WORDS_CHARS else None
