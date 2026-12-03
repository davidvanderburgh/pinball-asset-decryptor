#!/usr/bin/env python3
"""vpxmerge.py - Patch again without losing what a player changed in the
(PAD) table by hand (PAD-1872).

Patch again re-runs the patcher on the ORIGINAL download and writes a new
(PAD) table, so anything the player did to the old one in Visual Pinball's
editor - Mike St P's wireform ramps, extra GI lights, models taken out,
images swapped - was thrown away with it. A patch only ever changes four
things (vpxfile.write_patched): the script, an object's fields, new objects
added at the end, and sound streams. So the three files say who changed
what, object by object, with nothing but their names:

    O  the original download
    E  the player's (PAD) table: some old patch of O, plus their own edits
    N  a fresh patch of O, made into a scratch folder

and the result starts from E (its images, materials, table settings,
collections, objects added and taken out all stay) with N's work put in:

    the script                      a three-way merge (merge_text): the
                                    player's changes to the script the
                                    patch wrote beside E, and N's to it;
                                    where both changed the same lines, N's;
                                    N's whole when E's script lacks PAD
                                    lines the script beside it has (E came
                                    from an older patch, PAD-1868)
    an object O has, N left as O    E's (the player's, edited or not)
    an object O has, N changed      E's with the fields N changed set to
                                    N's; if the patch changed its shape
                                    (drag points) or E's has other records,
                                    N's whole
    an object only N has            N's (PAD's own: a bulb, a trigger;
                                    an older patch's copy of it in E is
                                    replaced)
    an object only E has            E's (the player added it), unless an
                                    older patch added it (PAD-1868: the
                                    patch record lists it, or with no
                                    record its name starts with Pad):
                                    then it goes, the new patch no longer
                                    adding it (the TMNT LE glider)
    an object E has as PAD wrote it N's (the patch record's fingerprint of
                                    the last patch's copy says the player
                                    never touched it)
    an object E took out            stays out, unless N's script names it
                                    and E's script did not (then it is put
                                    back: the new script needs it)
    a sound N changed from O's      N's, matched by the sound's name

A table nobody touched merges to the fresh patch (`edits` empty), and the
caller then just uses the fresh patch, as before.

    vpxmerge.py <original.vpx> <edited (PAD).vpx> <fresh (PAD).vpx> [<out.vpx>]
                [--base <the edited table's (PAD).script.vbs>]
        says what the player changed, and with <out.vpx> writes the merge
"""
import difflib
import hashlib
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vpxfile     # noqa: E402


def _streams(table, prefix):
    out, i = [], 0
    while table.ole.exists("GameStg/%s%d" % (prefix, i)):
        out.append(table.ole.openstream("GameStg/%s%d" % (prefix, i)).read())
        i += 1
    return out


def sound_name(data):
    """A Sound stream's name: its first length-prefixed string."""
    try:
        n = struct.unpack_from("<i", data, 0)[0]
        return data[4:4 + n].decode("latin-1").lower() if 0 <= n <= len(data) - 4 else ""
    except struct.error:
        return ""


def _named(items):
    """{lower name: (index, stream)}; a second object of the same name (a
    sloppy table has some) is keyed `name#2` so neither is lost."""
    out = {}
    for i, data in enumerate(items):
        name = vpxfile.VpxTable.item_info(data)[1].lower()
        key, k = name, 1
        while key in out:
            k += 1
            key = "%s#%d" % (name, k)
        out[key] = (i, data)
    return out


def fingerprint(data):
    return hashlib.sha1(data).hexdigest()


def fingerprints(path):
    """{lower name: sha1} of a patch's objects as it wrote them: kept in the
    patch record, so the next Patch again knows which of the player's
    objects are still PAD's own, untouched (PAD-1868)."""
    t = vpxfile.VpxTable(path)
    try:
        return {k: fingerprint(d) for k, (_, d) in _named(t.items).items()}
    finally:
        t.ole.close()


def _pad_lines(script):
    """The marker comments a patch writes into the script ("' PAD: ...")."""
    return {ln.strip() for ln in script.splitlines() if ln.lstrip().startswith("' PAD")}


def _units(data):
    """An item's top-level records as {key: bytes}: (tag, n-th of that tag),
    a drag point with everything nested in it as one unit. None when the
    item does not read as records."""
    units, seen, depth, cur = {}, {}, 0, None
    try:
        for tag, payload, off in vpxfile.item_records(data, 4):
            rec = vpxfile.biff_record(tag, payload)
            if depth == 0:
                n = seen.get(tag, 0)
                seen[tag] = n + 1
                cur = (tag, n)
                units[cur] = rec
            else:
                units[cur] += rec
            if tag == "DPNT":
                depth += 1
            elif tag == "ENDB" and depth:
                depth -= 1
    except (struct.error, IndexError):
        return None
    return units


def merge_item(o, e, n):
    """E's object with the fields the patch changed (O -> N) set to N's.
    (merged bytes, how, kept): how is "theirs" (E's as it was), "ours" (N's),
    "fields" (E's with N's fields) or "replaced" (N's whole: the patch gave
    it records E's has not got, so E's edits to it are lost); kept, the
    fields both changed, where E's value stays: the player set it after the
    patch they had, so it is what they want (Mike's JAWS GI, moved and
    resized over the round outline PAD-1331 gave them)."""
    if o == n:
        return e, "theirs", []
    if e == o or e == n:
        return n, "ours", []
    uo, ue, un = _units(o), _units(e), _units(n)
    if None in (uo, ue, un) or set(uo) != set(un):
        return n, "replaced", []
    changed = [k for k in uo if uo[k] != un[k]]
    if any(k not in ue for k in changed):
        return n, "replaced", []
    kept = [k for k in changed if ue[k] not in (uo[k], un[k])]
    t = struct.unpack_from("<i", e, 0)[0]
    out = bytearray(struct.pack("<i", t))
    for k, rec in ue.items():
        out += un[k] if k in changed and k not in kept else rec
    return bytes(out), "fields", kept


def _hunks(a, b, side):
    """The changes from lines `a` to lines `b`: (start, end in a, b's lines, side)."""
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return [(i1, i2, b[j1:j2], side) for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal"]


def _touch(h, g):
    """Two changes to the same lines of the base (or inserted at one place)."""
    (s1, e1), (s2, e2) = h[:2], g[:2]
    return max(s1, s2) < min(e1, e2) or s1 == s2 or (s1 == e1 and s2 < s1 < e2) \
        or (s2 == e2 and s1 < s2 < e1)


def merge_text(base, theirs, ours):
    """A three-way merge of a script, line by line: the player's changes
    (base -> theirs) and the patch's (base -> ours) both made. Where both
    changed the same lines, ours (PAD's fix) is taken. (text, clashes): each
    clash's first line number in the base."""
    a = base.splitlines(True)
    hunks = sorted(_hunks(a, ours.splitlines(True), "ours")
                   + _hunks(a, theirs.splitlines(True), "theirs"), key=lambda h: (h[0], h[1]))
    regions = []
    for h in hunks:
        if regions and (h[0] < max(g[1] for g in regions[-1])
                        or any(_touch(h, g) for g in regions[-1])):
            regions[-1].append(h)
        else:
            regions.append([h])
    out, at, clashes = [], 0, []
    for reg in regions:
        s, e = min(h[0] for h in reg), max(h[1] for h in reg)
        out += a[at:s]

        def side(name):
            got, i = [], s
            for h in reg:
                if h[3] == name:
                    got += a[i:h[0]] + h[2]
                    i = h[1]
            return got + a[i:e]
        sides = {h[3] for h in reg}
        if sides == {"theirs"}:
            out += side("theirs")
        else:
            mine = side("ours")
            if "theirs" in sides and side("theirs") != mine:
                clashes.append(s + 1)
            out += mine
        at = e
    out += a[at:]
    return "".join(out), clashes


def _words(script):
    return set(re.findall(r"[a-z_][a-z0-9_]*", script.lower()))


def plan(original, edited, fresh, base_script=None, base_items=None):
    """What a merge does: {"items": [stream bytes, in order], "sounds":
    {index: bytes}, "script": N's, "edits": what the player changed (the
    lines the caller reports; empty when nothing), "notes": PAD changes that
    went over one of theirs}. `base_script`: the script the patch that
    made E wrote beside it (`<name> (PAD).script.vbs`): with it the player's
    own script changes are merged in (merge_text); without it they cannot be
    told from an older patch's, and N's script is taken whole. `base_items`:
    the fingerprints of the objects that patch wrote (fingerprints(), kept
    in the patch record), or None for a table patched before PAD-1868."""
    O, E, N = (vpxfile.VpxTable(p) for p in (original, edited, fresh))
    try:
        oi, ei, ni = _named(O.items), _named(E.items), _named(N.items)
        script_n, script_e = N.script(), E.script()
        script, clashes, script_edits = script_n, [], None
        # PAD-1868: a table from an older patch than the script beside it
        # (an old copy put back) lacks that script's PAD lines; merged against
        # it, those older lines would look like the player's and win over N's
        stale = base_script is not None and bool(_pad_lines(base_script) - _pad_lines(script_e))
        if stale:                       # and the patch record is that script's patch's
            base_script, base_items = None, None
        if base_script is not None and _norm(base_script) != _norm(script_e):
            script, clashes = merge_text(base_script, script_e, script_n)
            script_edits = len(_hunks(base_script.splitlines(True), script_e.splitlines(True), ""))
        words_n, words_e = _words(script_n), _words(script_e)
        items, notes, ours_kept = [], [], []
        added, changed, removed, back, dropped = [], [], [], [], []
        for key, (_, e) in ei.items():
            if base_items and base_items.get(key) == fingerprint(e) and key in ni:
                items.append(ni[key][1])    # PAD's as it wrote it: the new one
            elif key in ni and key in oi:
                o, n = oi[key][1], ni[key][1]
                if e != o and o == n:
                    changed.append(key)
                got, how, kept = merge_item(o, e, n)
                if how == "replaced":
                    notes.append(key)
                elif kept:
                    ours_kept.append(key)
                items.append(got)
            elif key in ni:                 # PAD's own object, from an older patch
                items.append(ni[key][1])
            elif key not in oi and (key in base_items if base_items is not None
                                    else key.startswith("pad")):
                dropped.append(key)         # an older patch's own; this one has none
            else:                           # theirs alone: added (or renamed)
                if key not in oi:
                    added.append(key)
                elif oi[key][1] != e:       # an object the new patch no longer has
                    changed.append(key)
                items.append(e)
        for key, (_, n) in ni.items():
            if key in ei:
                continue
            if key not in oi:               # new from this patch
                items.append(n)
            elif key.split("#")[0] in words_n and key.split("#")[0] not in words_e:
                back.append(key)
                items.append(n)
            else:
                removed.append(key)
        # sounds the patch quietened, matched by name
        so, se, sn = _streams(O, "Sound"), _streams(E, "Sound"), _streams(N, "Sound")
        e_at = {}
        for i, d in enumerate(se):
            e_at.setdefault(sound_name(d), i)
        sounds = {}
        for i, (o, n) in enumerate(zip(so, sn)):
            if o != n and sound_name(n) in e_at and se[e_at[sound_name(n)]] != n:
                sounds[e_at[sound_name(n)]] = n
        # the rest of the table: images, table settings, collections
        other = []
        n_img = len(_streams(E, "Image"))
        if n_img != len(_streams(O, "Image")) or _streams(E, "Image") != _streams(O, "Image"):
            other.append("images")
        skip = {"CODE", "SEDT", "SSND", "SIMG", "SFNT", "SCOL"}
        rec = lambda t: [(g, p) for g, p, _ in vpxfile.biff_records(t.gamedata) if g not in skip]  # noqa: E731
        if rec(E) != rec(O):
            other.append("table settings")
        if E.collections != O.collections:
            other.append("collections")
        edits = []
        if added:
            edits.append("%d object(s) added: %s" % (len(added), _few(added)))
        if changed:
            edits.append("%d object(s) changed: %s" % (len(changed), _few(changed)))
        if removed:
            edits.append("%d object(s) taken out: %s" % (len(removed), _few(removed)))
        if script_edits:
            edits.append("%d change(s) to the script" % script_edits)
        if other:
            edits.append("also kept: your " + ", ".join(other))
        if edits and back:
            notes_back = "put back %s: the new script uses %s" % (
                _few(back), "it" if len(back) == 1 else "them")
        else:
            notes_back = ""
        if edits and stale and _norm(script_e) != _norm(script_n):
            notes_script = ("your own script changes, if any, were not kept: the table came "
                            "from an older PAD patch than the script beside it")
        elif edits and base_script is None and _norm(script_e) != _norm(script_n):
            notes_script = ("your own script changes, if any, were not kept: there was no "
                            "script beside the table to tell them from PAD's")
        else:
            notes_script = ""
        return {"items": items, "sounds": sounds, "script": script, "edits": edits,
                "clashes": clashes, "ours_kept": ours_kept, "no_base": notes_script,
                "replaced": notes, "back": notes_back, "dropped": dropped,
                "item_count": len(items),
                "e_items": len(E.items)}
    finally:
        for t in (O, E, N):
            t.ole.close()


def _norm(script):
    return script.replace("\r\n", "\n")


def _few(names, n=6):
    names = [k.split("#")[0] for k in names]
    return ", ".join(names[:n]) + (" and %d more" % (len(names) - n) if len(names) > n else "")


def write(edited, out, p):
    """Write the merge `p` (plan()) of `edited` to `out`, re-signed."""
    table = vpxfile.VpxTable(edited)
    gd = vpxfile.with_item_count(vpxfile.with_script(table.gamedata, p["script"]), p["item_count"])
    n_e = len(table.items)
    table.ole.close()
    streams = {"GameItem%d" % i: d for i, d in enumerate(p["items"])}
    streams.update({"Sound%d" % i: d for i, d in p["sounds"].items()})
    # fewer objects than E's when an older patch's own were taken out (PAD-1868)
    drop = ["GameItem%d" % i for i in range(len(p["items"]), n_e)]
    vpxfile.write_patched(edited, out, gamedata=gd, streams=streams, drop=drop)
    return vpxfile.VpxTable(out)


def report(p):
    """The lines a Patch again says about a merge."""
    lines = ["kept your own changes to the table:"] + ["  " + e for e in p["edits"]]
    if p["replaced"]:
        lines.append("  PAD's fix replaced your version of %s" % _few(p["replaced"]))
    if p["ours_kept"]:
        lines.append("  kept your settings on %s where PAD's patch sets them too"
                     % _few(p["ours_kept"]))
    if p["clashes"]:
        lines.append("  %d of your script changes were on lines PAD's patch changes, so PAD's "
                     "lines were kept there (near line %s)" % (len(p["clashes"]), _few(
                         [str(c) for c in p["clashes"]], 4)))
    if p["no_base"]:
        lines.append("  " + p["no_base"])
    if p["back"]:
        lines.append("  " + p["back"])
    if p["dropped"]:
        lines.append("  took out %s: an older PAD patch added %s, and this one no longer does"
                     % (_few(p["dropped"]), "it" if len(p["dropped"]) == 1 else "them"))
    return lines


def main(argv):
    base = None
    if "--base" in argv:
        i = argv.index("--base")
        base = open(argv[i + 1], encoding="utf-8", errors="replace", newline="").read()
        argv = argv[:i] + argv[i + 2:]
    if len(argv) not in (4, 5):
        print(__doc__)
        return 2
    p = plan(*argv[1:4], base_script=base)
    if not p["edits"]:
        print("no changes of your own in %s: the fresh patch is the table" % argv[2])
    else:
        for ln in report(p):
            print(ln)
    if len(argv) == 5:
        t = write(argv[2], argv[4], p)
        ok = t.verify()
        t.ole.close()
        print("wrote %s  verify %s  %d objects" % (argv[4], "OK" if ok else "MISMATCH", p["item_count"]))
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
