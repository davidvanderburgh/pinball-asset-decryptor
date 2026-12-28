"""Chosen differences of a comparison brought from project (B) into project (A), the open one.

Simon (2026-12-22): "Most important: We want to be able to selectively merge one file into
another."  What goes in are PAD's own edits, as if made by hand on the Images, Scenes and Text
tabs, so each can be changed or cleared there and a Write builds them; (B) is only read.

* A picture becomes a pick of (A)'s Images tab: (B)'s file, copied into the project.  One read off
  a card has its colours in it already, so its colour switch goes in OFF; one (B) still has a
  profile on brings the file and the profile.
* A scene is made to look as in (B): its parts placed, shown and tinted by the Scenes tab's own
  load (:func:`..plugins.stern.scene_edit.look_plan`), then its lines' colours, layout and words.
  The pictures its parts draw come with it, an animation's frame by frame.
* The themes (B) shows a ticked scene in otherwise go into themes of (A), those the user says
  (Simon, 2026-12-23: "it should ask if we want to do the theme for that scene here too"): the same
  merge, with both projects read as the theme shows them (``scene_edit.ThemeDir``).  A row of a
  theme itself brings that thing alone: a scene, a font, its video look, a video or its music mode.

A scene is then compared again, and what is still different is said rather than assumed.  A backup
is made first, a merge that fails or is cancelled is taken back, and :meth:`Undo.put_back` takes
back a finished one.
"""
import json
import os
import re
import tempfile
import zipfile

from . import mod_transfer as MT
from . import project_compare as PC

#: the files of a project a merge can change
STATE = (".staged_changes.json", "images/scene_textures/scene_edits.json",
         "images/scene_textures/scene_edits_carried.json", "text/strings.tsv", "text/colors.tsv",
         "text/layout.tsv", ".card_sounds.json", ".card_music.json")


def why_not(row):
    """Why *row* of a comparison cannot be brought in, or ``""``."""
    if not row.get("b"):
        return "Only in A: there is nothing in B to bring in."
    if not row.get("a") and not row.get("no"):
        return ("Only in B: this project has no place for it. It comes in with a scene that draws it."
                if row["id"].startswith("p") else "Only in B: this project has no such scene.")
    return row.get("no") or ""


# ------------------------------------------------------------------ taking it back
_NONE = object()


def _put_back(now, was, after):
    """``(value, touched)``: *now* with what went from *was* to *after* taken back, entry by entry, and
    whether any of those entries was changed again since.  Everything else in *now* stays."""
    if was == after:
        return now, False
    if now == after:
        return was, False
    if all(isinstance(v, dict) for v in (now, was, after)):
        out, touched = dict(now), False
        for k in set(was) | set(after):
            v, t = _put_back(now.get(k, _NONE), was.get(k, _NONE), after.get(k, _NONE))
            touched |= t
            if v is _NONE:
                out.pop(k, None)
            else:
                out[k] = v
        return out, touched
    if all(v is _NONE or isinstance(v, list) and all(isinstance(x, str) for x in v) for v in (now, was, after)):
        n, w, a = ([] if v is _NONE else v for v in (now, was, after))     # a list of names: a set
        came, went = set(a) - set(w), set(w) - set(a)
        out = [x for x in n if x not in came] + [x for x in w if x in went and x not in n]
        return (out if out or was is not _NONE else _NONE), bool(came - set(n) or went & set(n))
    if all(v is _NONE or isinstance(v, dict) for v in (now, was, after)):
        v, touched = _put_back(*({} if v is _NONE else v for v in (now, was, after)))
        return (v if v or was is not _NONE else _NONE), touched
    return was, now != after


def _forget_names(out, was, after):
    """The Images tab names each picked file as it saves. Such a name left without its pick reads as the user's
    own picture built into the project (``colour_profile.built_image_rels``), so a picture whose pick is as before
    the merge gets the name it had then, or none."""
    names, had = out.get("replacement_names"), was.get("replacement_names") or {}
    if isinstance(names, dict):
        picks, old = out.get("image") or {}, was.get("image") or {}
        back = {r for r in after.get("image") or {} if picks.get(r) == old.get(r)}
        out["replacement_names"] = {r: had.get(r) if r in back else n for r, n in names.items()
                                    if r not in back or r in had}
        if not out["replacement_names"] and "replacement_names" not in was:
            del out["replacement_names"]


class Undo:
    """The project's edits as they were before a merge, and the files the merge added."""

    def __init__(self, folder):
        self.folder = folder
        self.was = {rel: self._read(rel) for rel in STATE}
        self._files = self._listing()
        self.added, self.after = (), None
        self.kept, self.came, self.stamps = {}, set(), {}

    def keep(self, path):
        """*path* is about to be written over or taken away."""
        if path not in self.kept:
            with open(path, "rb") as f:
                self.kept[path] = f.read()

    def new(self, path):
        """*path* is about to be made, outside the folders :meth:`_listing` knows."""
        self.came.add(path)

    def keep_tree(self, top, names):
        """The folders *names* of *top*, and the files beside them, are about to change."""
        for d, dirs, files in os.walk(top):
            if os.path.samefile(d, top):
                dirs[:] = [x for x in dirs if x in names]
            for f in files:
                self.keep(os.path.join(d, f))

    def _stamp(self, path):
        try:
            st = os.stat(path)
            return st.st_mtime_ns, st.st_size
        except OSError:
            return None

    def _read(self, rel):
        try:
            with open(os.path.join(self.folder, *rel.split("/")), "rb") as f:
                return f.read()
        except OSError:
            return None

    def _listing(self):
        from ..plugins.stern.scene_share import SHARED_DIR
        from ..plugins.stern.theme_file import FILES_DIR
        from . import project_parts
        return {os.path.join(d, f) for top in ("images", SHARED_DIR, FILES_DIR, project_parts.FILES_DIR, "modes")
                for d, _dirs, files in os.walk(os.path.join(self.folder, top)) for f in files}

    def done(self):
        self.added = sorted(self._listing() - self._files | self.came)
        self.stamps = {p: self._stamp(p) for p in self.kept}
        self._files, self.after = None, {rel: self._read(rel) for rel in STATE}

    def _back(self, rel):
        """``(bytes or None, touched)`` for the file *rel* as it should be again."""
        now, was = self._read(rel), self.was[rel]
        after = now if self.after is None else self.after[rel]
        if now == after or was == after:
            return (was if now == after else now), False
        if rel.endswith(".json"):                        # a tab saves these files whole: go by what is in them
            try:
                data = [json.loads(v.decode("utf-8")) if v else {} for v in (now, was, after)]
            except ValueError:
                return was, True
            out, touched = _put_back(*data)
            if rel == STATE[0]:
                _forget_names(out, *data[1:])
            if out == data[1]:
                return was, touched
            return json.dumps(out, indent=2, ensure_ascii=False).encode("utf-8"), touched
        return was, True

    def changed_since(self):
        """Whether something the merge put in was edited after it (putting back loses that too)."""
        return any(self._back(rel)[1] for rel in STATE) or any(self._stamp(p) != s for p, s in self.stamps.items())

    def put_back(self):
        added = self.added if self._files is None else sorted(self._listing() - self._files | self.came)
        for rel in STATE:
            data = self._back(rel)[0]
            path = os.path.join(self.folder, *rel.split("/"))
            if data is None:
                if os.path.exists(path):
                    os.remove(path)
            elif self._read(rel) != data:
                tmp = path + ".part"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, path)
        for path in added:                               # nothing names them any more
            try:
                os.remove(path)
                top = os.path.dirname(path)
                while os.path.normcase(top) != os.path.normcase(self.folder) and not os.listdir(top):
                    os.rmdir(top)
                    top = os.path.dirname(top)
            except OSError:
                pass
        for path, data in self.kept.items():
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)


# ------------------------------------------------------------------ pictures
class _Pictures:
    """(B)'s pictures on their way in: each once in the zip *z*, with how (A) picks it."""

    def __init__(self, sa, sb, z):
        from . import staged_changes
        from ..plugins.stern import scene_edit
        self.sa, self.sb, self.z = sa, sb, z
        self.data = staged_changes.load(sb.folder) or {}
        self.placed = set(scene_edit.placed_rels(sb.folder))
        self.members, self.take, self.colored = {}, {}, {}

    def color(self, rel_b):
        """The colour switch and profile (B) has on its picture."""
        from . import colour_profile as cp
        from ..plugins.stern import scene_share
        prof = (self.sb.picks.get(rel_b) or {}).get("colour")
        if prof is None:
            return {"color": False, "profile": None}
        if getattr(self.sb.folder, "theme", 1) > 1:      # the theme's own, else the one it shares
            return {"color": True, "profile": cp._profile_dict(prof)}
        return {"color": True, "profile": scene_share._profile_raw(self.data, self.sb.layout.key(rel_b))}

    def sharp(self, rel_b):
        """Whether (B) sharpens its picture with AI (a tick of its Images tab, which counts for a pick)."""
        pick = self.sb.picks.get(rel_b) or {}
        return bool(pick.get("path") and not pick.get("stock")
                    and self.sb.layout.key(rel_b) in (self.data.get("image_sharpen") or ()))

    def add(self, rel_a, rel_b):
        """(A)'s picture *rel_a* is to be (B)'s *rel_b*."""
        key = self.sa.layout.key(rel_a)
        if key in self.take:
            return
        src = self.sb.file(rel_b)
        pick = self.sb.picks.get(rel_b) or {}
        if src not in self.members:
            self.members[src] = "pictures/%d/%s" % (len(self.members), os.path.basename(src))
            self.z.write(src, self.members[src])
        mine = pick.get("path") and not pick.get("stock")
        keep = bool(pick.get("keep")) if mine else self.sb.size(rel_b) != self.sa.place_size(rel_a)
        if PC._font_of(rel_a):                           # a letter goes into its cell of the font's sheet
            keep = False
        self.take[key] = dict(self.color(rel_b), file=self.members[src], name=os.path.basename(src), keep=keep,
                              sharpen=self.sharp(rel_b))
        if mine:
            self.take[key]["place_own"] = self.sb.layout.key(rel_b) in self.placed

    def drawn(self, a, b, by_look):
        """What scene *a* of (A) draws otherwise than *b* of (B) and :func:`scene_edit.look_plan` does
        not bring: the pictures of an animation or a filled shape, and one whose file (A) has too but
        shows in other colours.  *by_look*: the pictures it does bring are left to it."""
        pa, pb = PC.both_parts(self.sa, a, self.sb, b) or (({}, {}), ({}, {}))
        for i, p in pa[0].items():
            q = pb[0].get(i)
            if q is None or q["name"] != p["name"]:
                continue
            pairs = [(x, y, False) for x, y in zip(p["frames"], q["frames"])
                     if x and y] if len(p["frames"]) == len(q["frames"]) else []
            if p["rel"] and q["rel"]:
                pairs.append((p["rel"], q["rel"], by_look))
            for x, y, look in pairs:
                if "images/" + x in self.take or "images/" + x in self.colored:
                    continue
                theirs, project = _bytes(self.sb.file(y)), os.path.join(self.sa.folder, "images", *x.split("/"))
                pick = self.sb.picks.get(y) or {}
                if theirs is None or look and theirs != _bytes(project) and (
                        pick.get("path") or os.path.basename(x) != os.path.basename(y)):
                    continue
                off = PC._apart(self.sa, x, self.sb, y)
                if off is not None and not off[0]:
                    continue
                c = self.color(y)
                if getattr(self.sa.folder, "theme", 1) > 1 and c["color"] and theirs == _bytes(self.sa.file(x)):
                    self.colored["images/" + x] = c      # the same file: the theme only colors it
                else:
                    self.add(x, y)


def _bytes(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


# ------------------------------------------------------------------ animations
def _pulse(loop):
    """The ``pulse`` and ``period`` of an ``anim`` edit that gives *loop* its fades, or {}."""
    import math
    from ..plugins.stern import scene_edit as SE
    alpha, frames = loop["alpha"], loop["frames"]
    if not alpha:
        return {}
    for period in range(2, frames + 1):
        if period < frames and abs(alpha[period] - 1.0) > 0.002:
            continue
        c = min(0.5 + 0.5 * math.cos(2 * math.pi * f / period) for f in range(period))
        low = max(0.0, min(1.0, (min(alpha) - c) / (1.0 - c)))
        op = {"pulse": round(low, 4), "period": period}
        got = SE.anim_loop(dict(op, images=loop["images"][1:], every=loop["every"]))
        if got["frames"] == frames and all(abs(x - y) < 0.004 for x, y in zip(got["alpha"], alpha)):
            return op
    return {}


def _as_pictures(man, mine):
    """*man* with each group that is a loop of pictures (an animated picture of a card PAD built)
    read as that picture, but for the ones scene *mine* has as well; and ``{node id: loop}`` of the
    animated pictures among its parts."""
    import copy
    from ..plugins.stern import scene_edit as SE
    man = copy.deepcopy(man)
    here = {n["id"]: n.get("name") for n, _p, _i in SE._look_walk(mine)}
    loops = {}
    for n, _parent, _i in SE._look_walk(man):
        loop = PC.loop_of(man, n)
        if loop is None or not n.get("loop") and here.get(n["id"], _NONE) == n.get("name"):
            continue
        if not n.get("loop"):
            kid = (man["objects"][str(n["comps"][0][1])]["kids"])[0]
            n["comps"] = [list(c) for c in kid["comps"]]
        n["loop"] = loop
        loops[int(n["id"])] = loop
    return man, loops


def _anim_op(add, loop, pics, added):
    """The ``anim`` edit that plays *loop* on the picture the edit *add* brings, which keeps when it
    shows and fades: that goes from *add* into the edit's own timeline."""
    from ..plugins.stern import scene_edit as SE

    def at(steps, frame, default):
        got = [s for s in steps if s[0] <= frame]        # each key holds until the next
        return got[-1][1] if got else default
    kf, col = add.get("kf") or [[1, 1]], add.get("col") or []
    alphas = [[f, float(m[3])] for f, m, _a in col]
    op = {"op": "anim", "node": add["id"],
          "track": [[f, int(at(kf, f, 0)), at(alphas, f, 1.0)] for f in sorted({k[0] for k in kf + alphas})]}
    if col:
        add["col"] = [[1, [float(v) for v in col[0][1][:3]] + [1.0], list(col[0][2])]]
    if len(loop["images"]) > 1:
        op.update(images=[], every=loop["every"])
        for im in loop["images"][1:]:
            blob = _bytes(pics.sb.file(im["image"]))
            if blob is None:
                continue
            rel = SE._copy_in(pics.sa.folder, blob, im["image"])
            w, h = pics.sb.size(im["image"]) or (int(im["w"]), int(im["h"]))
            op["images"].append({"image": rel, "w": w, "h": h})
            added[rel] = pics.color(im["image"])
    op.update(_pulse(loop))
    return op


# ------------------------------------------------------------------ scenes
def _texts(man):
    """``{node id: (object id, Text)}`` of the lines of a scene."""
    from ..plugins.stern import scene_edit
    out = {}
    for n, _parent, _i in scene_edit._look_walk(man):
        for _s, oid in n["comps"]:
            o = man["objects"].get(str(oid)) or {}
            if o.get("kind") == "Text":
                out[int(n["id"])] = (str(oid), o, n)
                break
    return out


def _font_name(o):
    return re.sub(r"_[0-9a-f]{8}$", "", str(o.get("font") or "")), o.get("font_px")


def _text_ops(here, there, man):
    """The edits that give the lines *here* the font, spacing and layout they have *there*."""
    from ..plugins.stern import scene_edit
    ops, seen = [], set()
    fonts = {}
    for fid, f in scene_edit.font_table(man).items():
        fonts.setdefault(_font_name(f), fid)
    for nid, (oid, o, _n) in here.items():
        if nid not in there or oid in seen:
            continue
        seen.add(oid)
        w = there[nid][1]
        if _font_name(o) != _font_name(w) and _font_name(w) in fonts:
            ops.append({"op": "text_font", "node": nid, "font": fonts[_font_name(w)], "s": 1.0})
        if (o.get("align"), o.get("valign")) != (w.get("align"), w.get("valign")) \
                and None not in (w.get("align"), w.get("valign")):
            ops.append({"op": "text_align", "node": nid, "align": w["align"], "valign": w["valign"]})
        sp = [float(v) for v in (list(w.get("spacing") or ()) + [0.0, 0.0])[:2]]
        if not PC._near(sp, [float(v) for v in (list(o.get("spacing") or ()) + [0.0, 0.0])[:2]], 0.05):
            ops.append({"op": "text_spacing", "node": nid, "line": sp[0], "letter": sp[1]})
        flags, had = ([int(bool(v)) for v in (list(x.get("flags") or ()) + [0, 0])[:2]] for x in (w, o))
        if flags != had or bool(w.get("fit")) != bool(o.get("fit")):
            ops.append({"op": "text_flow", "node": nid, "multiline": bool(flags[0]), "wrap": bool(flags[1]),
                        "fit": bool(w.get("fit"))})
    return ops


def _white(node):
    """Whether *node*'s timeline leaves its line's colour alone (it may still fade it in and out)."""
    return all(abs(v - 1.0) < 0.005 for step in node.get("col") or () for v in step[1][:3])


def _theme_lines(sb, card, here, there, shown):
    """What the lines *here* need to look as a theme of (B) shows them: ``({node id: {"color",
    "profile"}}, [Font bar edits])``.  The Text tab's colours are every theme's, so a line takes the
    theme's colour profile, or where its colour before the profile is another one too, the colour
    itself.  *there*: (B)'s lines before their profiles, *shown* after."""
    from . import colour_profile as cp, staged_changes
    from ..plugins.stern import text_colour, text_colors
    folder, looks, ops = sb.folder, {}, []
    data, man, edits = staged_changes.load(folder) or {}, sb.scene(card, False), sb.edits.get(card) or ()
    fonts, resolve = text_colour.fonts_by_key(folder), cp.asset_resolver(folder, data, identity=True)
    own = text_colour.own_colours(edits)

    def rgb(o, tint=(1.0, 1.0, 1.0)):
        return tuple(max(0, min(255, round(float(v) * t * 255)))
                     for v, t in zip((o.get("rgba") or (1, 1, 1))[:3], tint))
    for nid, (_oid, o, _n) in here.items():
        if nid not in there or nid in own:
            continue
        _o, w, n = there[nid]
        sw = text_colour.line_switch(folder, card, man, n, edits, data, fonts) or {}
        prof = resolve("text", sw["rel"]) if sw.get("on") else None
        if prof is None and sw.get("art") and text_colour.font_on(sw, data, folder):
            got = text_colour.font_looks(sw, data, resolve, folder, identity=True)
            prof = got[0] if got and all(p == got[0] for p in got) else None
        if o.get("styled") or rgb(o) == rgb(w):
            if prof is not None:
                looks[nid] = {"color": True, "profile": cp._profile_dict(prof)}
            continue
        _t, t, tn = shown.get(nid) or there[nid]
        tints = {tuple(round(float(v), 4) for v in step[1][:3]) for step in tn.get("col") or ()} or {(1.0, 1.0, 1.0)}
        if len(tints) == 1:                              # one that fades through colors is left, and said
            to = rgb(t, next(iter(tints)))
            ops.append({"op": "text_colour", "node": nid, "rgb": [v / 255.0 for v in to],
                        "pick": text_colors.to_hex(to), "bright": 100})
    return looks, ops


def _line_colors(here, there):
    """``(Text tab colours {line: (from, to)}, Font bar edits)`` that give the lines *here* the
    colour they have *there*.  The Text tab's changes a line's own colour and leaves its fades
    alone, but it goes by the words: where two lines of the same words are to differ, each gets a
    colour of its own instead."""
    from ..plugins.stern import text_colors
    want, plain = {}, {}

    def rgb(o):
        return tuple(max(0, min(255, round(float(v) * 255))) for v in (o.get("rgba") or (1, 1, 1))[:3])
    for nid, (_oid, o, _n) in here.items():
        if o.get("styled"):                              # its font ignores its colour
            continue
        to = rgb(there[nid][1]) if nid in there and not there[nid][1].get("styled") else rgb(o)
        plain.setdefault(o.get("text") or "", []).append((nid, rgb(o), to))
    ops = []
    for words, lines in plain.items():
        if all(a == b for _nid, a, b in lines):
            continue
        # a line that fades through a colour of its own keeps its fade only on the Text tab
        tinted = {(a, b) for nid, a, b in lines if nid in there and not _white(there[nid][2])}
        same = {(a, b) for _nid, a, b in lines}
        first = tinted if len(tinted) == 1 else same if len(same) == 1 else ()
        a0 = next(iter(first), None) if words else None
        if a0 and a0[0] != a0[1]:
            want[words] = a0
        else:
            a0 = None
        for nid, a, b in lines:
            if (a, b) != a0 and (a != b or a0) and nid in there and _white(there[nid][2]):
                ops.append({"op": "text_colour", "node": nid, "rgb": [v / 255.0 for v in b],
                            "pick": text_colors.to_hex(b), "bright": 100})
    return want, ops


def _own_colors(sb, card):
    """(B)'s Font bar colours of the lines whose letters are drawn in their own copy of the font."""
    from ..plugins.stern import text_colour
    return {nid: op for nid, op in text_colour.own_colours(sb.edits.get(card)).items()}


def _clean_lines(folder, cards):
    """The colours (A) gave these scenes' lines go: the look coming in has its own."""
    from . import colour_profile as cp, staged_changes
    from ..plugins.stern import scene_edit, text_colors
    edits = scene_edit.load(folder)
    for card in cards:
        if edits.get(card):
            # the pictures added here go as well: the ones coming in are added as (B) has them
            gone = {op.get("id") for op in edits[card] if op.get("op") == "add_picture"}
            edits[card] = [op for op in edits[card] if op.get("op") not in ("text_colour", "add_picture")
                           and op.get("node") not in gone]
    scene_edit.save(folder, edits)
    if getattr(folder, "theme", 1) > 1:                  # the Text tab is every theme's
        from ..plugins.stern import scene_variants as SV
        mine = SV.scene_looks(folder.project, folder.theme)
        SV.put_scene_looks(folder.project, folder.theme,
                           {rel: None for rel in mine if rel.rpartition("#")[0] in cards})
        return
    colors = text_colors.load(folder)
    if any(colors.pop(card, None) for card in cards):
        text_colors.save(folder, colors)
    data = staged_changes.load(folder) or {}
    lines = data.get(cp.TEXT_SLOTS_KEY)
    if isinstance(lines, dict):
        kept = {rel: v for rel, v in lines.items() if rel.rpartition("#")[0] not in cards}
        # off, not dropped: a project can have every line switched on
        off = {rel: False for rel in lines if rel not in kept}
        if off:
            data[cp.TEXT_SLOTS_KEY] = dict(kept, **off)
            staged_changes.save(folder, data)


def _words(sa, rows, card, here, sb, other, there, fits):
    """``([(Text tab row, new words)], [words left])`` for the lines that say something else."""
    mine, theirs = sa.words(card), sb.words(other)
    want = {}
    for nid, (_oid, o, _n) in here.items():
        if nid in there:
            old = o.get("text") or ""
            new = there[nid][1].get("text") or ""
            want.setdefault(old, set()).add(theirs.get(new, new))
    pairs, left = [], []
    by_words = {r["original"]: r for r in rows if r.get("path") == card}
    for old, news in want.items():
        now = mine.get(old, old)
        if news == {now}:
            continue
        r = by_words.get(old)
        new = next(iter(news))
        if len(news) == 1 and r is not None and fits(r, new):
            pairs.append((r, new))
        else:
            left.append(old)
    return pairs, left


def _plan_scenes(sa, sb, cards, z, path, pics, fits, meter):
    """The edits of *cards* (``[(card in A, card in B), ...]``), saved into (A) or the theme of it
    *sa* is; returns ``{card: [(part, why it was left)]}``, the pictures added with them, and a
    theme's ``{card: {line: its colour switch and profile}}``."""
    from . import text_manifest
    from ..plugins.stern import scene_edit as SE, scene_share, text_colors, text_layout
    folder = sa.folder
    _clean_lines(folder, {a for a, _b in cards})
    theme = getattr(folder, "theme", 1) > 1
    looks, loops = {}, {}
    for i, (a, b) in enumerate(cards):
        meter.step(i, len(cards), "Reading the scenes of B: %d of %d" % (i, len(cards)))
        pics.drawn(a, b, True)
        man, loops[a] = _as_pictures(sb.scene(b, not theme), sa.trees[a])
        looks[a] = SE.look_of(man, sb.folder)
    SE.write_looks(z, sb.folder, looks)
    z.close()                                            # look_plan reads it
    source = {pic["file"]: pic["rel"] for look in looks.values() for rec in look["nodes"]
              for pic in [rec.get("pic")] if pic and pic.get("file")}
    edits = SE.load(folder)
    left, added, lines, colors_all, layout_all = {}, {}, {}, text_colors.load(folder), text_layout.load(folder)
    rows = text_manifest.load(folder)
    text_pairs = []
    for i, (a, b) in enumerate(cards):
        meter.step(i, len(cards), "Merging scenes: %d of %d" % (i, len(cards)))
        look, tree = looks[a], sa.trees[a]
        plan = SE.look_plan(folder, path, sa.trees, a, look, pics.take)
        for rel, p in plan["pictures"].items():
            theirs = source.get(p["file"])
            # saved again on another card is not another picture: only what shows comes in
            if theirs and sa.size(rel[7:]) == sb.size(theirs):
                off = PC._apart(sa, rel[7:], sb, theirs)
                if off is not None and not off[0]:
                    continue
            pics.take[rel] = dict(p, **(pics.color(theirs) if theirs else {"color": False, "profile": None}))
            pics.take[rel].setdefault("place_own", "images/" + str(theirs) in pics.placed)
            pics.take[rel]["sharpen"] = bool(theirs) and pics.sharp(theirs)
        by_id = {rec["id"]: rec for rec in look["nodes"]}
        fresh = [by_id[i] for i in plan["fresh"]]
        for rec, op in zip(fresh, [op for op in plan["ops"] if op["op"] == "add_picture"]):
            c = pics.color(rec["pic"]["rel"])
            op["color"] = c["color"]
            added[op["image"]] = c
        gone = set(plan["fresh"])
        ops = [op for op in edits.get(a) or () if not (op.get("node") in gone and op.get("op") not in SE._MAKES)]
        ops += plan["ops"]
        for rec, op in zip(fresh, [op for op in plan["ops"] if op["op"] == "add_picture"]):
            if rec["id"] in loops[a]:
                ops.append(_anim_op(op, loops[a][rec["id"]], pics, added))
        man = SE.apply_manifest(tree, SE.to_apply(folder, a, tree, ops))[0]
        here, there = _texts(man), _texts(sb.scene(b, not theme))
        there = {nid: v for nid, v in there.items() if nid in here and (v[2].get("name") or "") == (here[nid][2].get("name") or "")}
        ops += _text_ops(here, there, man)
        if theme:
            for _oid, o, _n in here.values():            # the Text tab's colours, which every theme shows
                pick = colors_all.get(a) and text_colors.colors_for(folder, a).get(o.get("text"))
                if pick and not o.get("styled"):
                    o["rgba"] = [c / 255.0 for c in pick[:3]] + list(o.get("rgba") or (1, 1, 1, 1))[3:]
            lines[a], own = _theme_lines(sb, b, here, there, _texts(sb.scene(b)))
            ops += own + [dict(op) for nid, op in _own_colors(sb, b).items() if nid in there]
            left[a], edits[a] = list(plan["left"]), ops
            continue
        art = {nid for nid, (_oid, o, _n) in there.items() if o.get("art")}
        ops += [dict(op) for nid, op in _own_colors(sb, b).items() if nid in art]
        want, own = _line_colors({n: v for n, v in here.items() if n not in art}, there)
        ops += own
        if want:
            colors_all[a] = want
        theirs = text_layout.layout_for(sb.folder, b)
        if theirs or a in layout_all:
            layout_all[a] = dict(theirs)
        pairs, words_left = _words(sa, rows, a, here, sb, b, there, fits)
        text_pairs += pairs
        left[a] = list(plan["left"]) + [("Text \"%s\"" % w, "its words do not fit this project's line") for w in words_left]
        edits[a] = ops
    SE.save(folder, edits)
    SE.note_shown(folder, {a: sa.trees[a] for a, _b in cards}, edits=edits)
    if theme:                                            # its words and their places are theme 1's
        return left, added, lines
    text_colors.save(folder, colors_all)
    text_layout.save(folder, layout_all)
    scene_share.import_text(folder, rows, text_pairs)
    return left, added, lines


# ------------------------------------------------------------------ the themes of a scene
def themes_of(cmp, ids):
    """The themes of (B) that show a ticked scene otherwise than its theme 1 does, or have a ticked row
    of their own (*ticked*: how many): ``[{"n", "name", "into": (A)'s theme of that name or 0, "cards":
    [(card in A, card in B), ...], "ticked", "fonts", "clips", "look", "music", "dates"}, ...]``."""
    from ..plugins.stern import scene_variants as SV
    folder = str(cmp.b.folder)
    rows = [r for r in (cmp.row(i) for i in ids) if r is not None and not why_not(r)]
    cards = [(r["a"], r["b"]) for r in rows if r["id"].startswith("s")]
    picked = [r for r in rows if r["id"].startswith("t")]
    names, out = SV.set_names(folder) if cards or picked else (), []
    for n in range(1, len(names) + 1):
        own = PC.own_cards(cmp.b, n) if cards and n > 1 else ()
        mine = [r for r in picked if r["n"] == n]
        scenes = [c for c in cards if c[1] in own]
        scenes += [c for c in ((r["a"], r["b"]) for r in mine if r["kind"] == "scene") if c not in scenes]
        if scenes or mine:
            out.append({"n": n, "name": names[n - 1], "cards": scenes, "ticked": len(mine),
                        "into": mine[0]["m"] if mine else (cmp.themes or {}).get("twins", {}).get(n, 0),
                        "fonts": [(x, r["b"]) for r in mine if r["kind"] == "font" for x in r["sheets"]],
                        "clips": [r["b"] for r in mine if r["kind"] == "clip"],
                        "look": any(r["kind"] == "look" for r in mine),
                        "music": any(r["kind"] == "music" for r in mine),
                        "dates": any(r["kind"] == "dates" for r in mine)})
    return out


def _free_theme(folder, name):
    from ..plugins.stern import scene_variants as SV
    names = SV.set_names(folder)
    try:
        return SV._clean_name(name, names)
    except SV.SceneVariantError:
        return next(x for x in ("Theme %d" % i for i in range(len(names) + 1, 99))
                    if x.lower() not in {n.lower() for n in names})


def _merge_theme(sa1, sb1, entry, into, stem, tmp, fits, meter):
    """What *entry* (:func:`themes_of`) has, as (B)'s theme shows it, into theme *into* of (A) (0: a
    new one).  A scene of it leaves theme 1 of (A) alone."""
    from ..plugins.stern import scene_edit as SE, scene_share, scene_variants as SV
    folder = str(sa1.folder)
    if not into:
        SV.set_themes_on(folder, True)
        try:
            into = SV.add_set(folder, _free_theme(folder, entry["name"]))
        except SV.SceneVariantError as e:
            raise PC.CompareError("Project A has no room for the theme %s: %s." % (entry["name"], e))
    names = SV.set_names(folder)
    if not (into == entry["n"] == 1 or 2 <= into <= len(names) and entry["n"] > 1):
        raise PC.CompareError("There is no theme %d in this project." % into)
    out = {"n": into, "name": names[into - 1], "b": entry["n"], "from": entry["name"], "scenes": len(entry["cards"]),
           "fonts": len({y for _x, y in entry["fonts"]}), "clips": len(entry["clips"]), "look": entry["look"], "music": entry["music"],
           "dates": entry["dates"], "left": {}}
    if entry["cards"] or entry["fonts"]:
        beside = _in_fonts(sa1, sb1, entry, into)        # scenes that look right now and use a font that changes
        out["left"] = _merge_shown(sa1, sb1, entry, into, stem, tmp, fits, meter)
        moved = _still_alike(sa1, sb1, entry["n"], into, beside, False)
        if moved:
            _merge_shown(sa1, sb1, dict(entry, cards=moved, fonts=[]), into, stem + " (2)", tmp, fits, meter)
    _merge_media(folder, str(sb1.folder), entry, into, names[into - 1], meter)
    return out


def _in_fonts(sa1, sb1, entry, into):
    """The scenes (B)'s theme shows in its own way that are not ticked, look the same in theme *into* already and
    have a line in a font of *entry*.  A line can look as in (B) only because the font here had other colors
    (letters red already, against yellow ones (B) turns red): once the font is as (B)'s, it needs (B)'s own look."""
    from ..plugins.stern import text_colour
    sheets = {x[len("scene_textures/"):-4] for x, _y in entry["fonts"]}
    if not sheets:
        return []
    fonts = text_colour.fonts_by_key(sa1.folder)
    keys = {k for k in fonts if k in sheets or sheets & {
        os.path.basename(p)[:-4] for p in text_colour.font_pictures(sa1.folder, fonts[k])}}
    ticked, own, there = {b for _a, b in entry["cards"]}, PC.own_cards(sb1, entry["n"]), MT._model_remap(
        str(sa1.folder), str(sb1.folder))
    cards = [(a, there(a)) for a, man in sa1.trees.items() if isinstance(man, dict) and man.get("root") and any(
        o and o.get("kind") == "Text" and o.get("font") in keys for o in man["objects"].values())]
    return _still_alike(sa1, sb1, entry["n"], into, [c for c in cards if c[1] in own and c[1] not in ticked], True)


def _still_alike(sa1, sb1, n, into, cards, alike):
    """Those of *cards* that look the same (*alike*) or not in theme *into* of (A) and theme *n* of (B)."""
    from ..plugins.stern import scene_edit as SE
    if not cards:
        return []
    sa, sb = PC.Side(SE.theme_dir(sa1.folder, into), trees=sa1.trees), PC.Side(SE.theme_dir(sb1.folder, n), trees=sb1.trees)
    out = []
    for a, b in cards:
        off = PC.scene_apart(sa, a, sb, b, inks=True)
        if off is not None and (not [d for d in off.values() if d["key"] != "words"]) == alike:
            out.append((a, b))
    return out


def _merge_media(folder, there, entry, into, name, meter):
    """The theme's own videos, video look, music mode and dates."""
    import shutil
    from . import colour_profile as cp, staged_changes
    from ..plugins.stern import scene_variants as SV, theme_file
    n = entry["n"]
    clips = SV.set_clips(there, n) if entry["clips"] else {}
    for i, rel in enumerate(entry["clips"]):
        meter.step(i, len(entry["clips"]), "Copying the videos of %s" % entry["name"])
        src = clips.get(rel)
        if src:                                          # a copy: (B) may be moved or changed later
            home = os.path.join(folder, theme_file.FILES_DIR, theme_file._safe(name))
            os.makedirs(home, exist_ok=True)
            stem, ext = os.path.splitext(os.path.basename(src))
            dst, k = os.path.join(home, stem + ext), 2
            while os.path.exists(dst) and not PC._same_file(src, dst):
                dst, k = os.path.join(home, "%s (%d)%s" % (stem, k, ext)), k + 1
            if not os.path.exists(dst):
                shutil.copyfile(src, dst + ".part")
                os.replace(dst + ".part", dst)
            src = dst
        SV.set_clip(folder, into, rel, src)
    if entry["dates"] and into > 1:                      # PAD-2550
        SV.set_dates(folder, into, SV.dates_of(there, n))
    if entry["look"] or entry["music"]:
        SV.set_themes_on(folder, True)
    if entry["look"]:
        prof = SV.video_look(there, n)
        if prof is not None:
            data = staged_changes.load(folder) or {}
            key = SV.video_key(into)
            data["video_color_profiles"] = dict(data.get("video_color_profiles") or {}, **{key: cp._profile_dict(prof)})
            staged_changes.save(folder, data)
        SV.set_video_on(folder, into, prof is not None)
    if entry["music"]:
        want = PC._music(there, n).lower()
        SV.set_music(folder, into, [x.strip().lower() for x in SV.music_modes(folder)].index(want) + 1 if want else 0)


def _merge_shown(sa1, sb1, entry, into, stem, tmp, fits, meter):
    """The scenes and fonts of *entry* into theme *into*; returns ``{card: [what is still different]}``."""
    from ..plugins.stern import scene_edit as SE, scene_share
    folder = str(sa1.folder)
    where, cards = SE.theme_dir(folder, into), entry["cards"]
    for a, _b in cards:
        SE.own_copy(where, a)
    sa, sb = PC.Side(where, trees=sa1.trees), PC.Side(SE.theme_dir(sb1.folder, entry["n"]), trees=sb1.trees)
    path = os.path.join(tmp, "theme %d" % entry["n"], stem + ".zip")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        pics = _Pictures(sa, sb, z)
        for x, y in entry["fonts"]:
            c = pics.color(y)
            if c["color"] and _bytes(sb.file(y)) == _bytes(sa.file(x)):
                pics.colored["images/" + x] = c
            else:
                pics.add(x, y)
        left, added, lines = _plan_scenes(sa, sb, cards, z, path, pics, fits, meter) if cards else ({}, {}, {})
    _loaded, missing = scene_share.import_extras(where, path, {
        "pictures": pics.take, "added": added, "lines": lines, "colored": pics.colored, "overlay": None,
        "files_profile": None}, overlay=False, files_profile=False, replaced_too=True)
    now, still = PC.Side(where, trees=sa1.trees), {}
    for i, (a, b) in enumerate(cards):
        meter.step(i, len(cards), "Checking theme %d" % into)
        off = PC.scene_apart(now, a, sb, b, inks=True)
        if off:
            still[a] = _said(off.values(), left.get(a, ()))
    for x, y in entry["fonts"]:
        off = PC._apart(now, x, sb, y)
        if off is None or off[0]:
            still[x] = ["%s: still looks different" % PC._font_name(os.path.basename(x)[:-4])]
    return still


def _said(details, left):
    why = {part: reason for part, reason in left}
    return list(dict.fromkeys("%s: %s%s" % (d["part"], d["text"], " (%s)" % why[d["part"]] if d["part"] in why else "")
                              for d in details))


def _sharpen(folder, took):
    """The Images tab's Sharpen with AI for the pictures *took* as (B) has it."""
    from . import staged_changes
    data = staged_changes.load(folder) or {}
    picks, was = data.get("image") or {}, set(data.get("image_sharpen") or ())
    now = {r for r in was if r not in took} | {r for r, p in took.items() if p.get("sharpen") and r in picks}
    if now != was:
        data["image_sharpen"] = sorted(now)
        if not now:
            del data["image_sharpen"]
        staged_changes.save(folder, data)


# ------------------------------------------------------------------ the merge
def merge(cmp, ids, fits=None, progress=None, cancel=None, themes=None):
    """Bring the rows *ids* of the comparison *cmp* from its (B) into its (A).

    Returns ``{"undo": :class:`Undo`, "pictures": n, "scenes": n, "with_scenes": pictures that came
    with a scene, "left": {row id: [what is still different]}, "cmp": the comparison as it is now}``.
    *fits* ``(Text tab row, new words) -> bool``: whether the words fit the line.  *themes* ``{theme
    of B: theme of A, or 0 for a new one}``: the ticked scenes as those themes show them go in too
    (:func:`themes_of`); ``"themes"`` says ``[{"n", "name", "from", "scenes", "left": {card: [...]}}]``."""
    meter = PC._Meter(progress, cancel)
    rows = [r for r in (cmp.row(i) for i in ids) if r is not None and not why_not(r)]
    if not rows:
        raise PC.CompareError("Nothing that can be merged is ticked.")
    PC.check(cmp.a.folder, cmp.b.folder)
    meter.step(0, 1, "Reading the projects")
    sa, sb = (PC.Side(s.folder, maker=s.layout.maker) for s in (cmp.a, cmp.b))
    undo = Undo(sa.folder)
    try:
        report = _merge(cmp, sa, sb, rows, fits or (lambda _r, _new: True), meter, dict(themes or {}), undo)
        undo.done()
    except BaseException:
        undo.put_back()
        raise
    return dict(report, undo=undo)


def _merge(cmp, sa, sb, rows, fits, meter, themes, undo):
    from . import project_parts
    others = [r for r in rows if project_parts.part_of(r["id"])]
    looks = [r for r in rows if r not in others]
    out = {"pictures": 0, "scenes": 0, "with_scenes": 0, "themes": [], "left": {}, "missing": (), "took": {}}
    if looks:
        out.update(_merge_looks(cmp, sa, sb, looks, fits, meter, themes))
    said = project_parts.merge(sa.folder, sb.folder, others, undo, meter, sa.layout.maker) if others else {}
    after = _after(cmp, sb, rows, out.pop("took"), out.pop("left"), out.pop("missing"), meter,
                   {t["b"]: t["n"] for t in out["themes"]}, said)
    return dict(out, **after, others=len(others))


def _merge_looks(cmp, sa, sb, rows, fits, meter, themes):
    """Pictures, scenes and themes."""
    from ..plugins.stern import scene_share
    ticked = [r for r in rows if r["id"].startswith("p")]
    scenes = [(r["a"], r["b"]) for r in rows if r["id"].startswith("s")]
    name = re.sub(r'[\\/:*?"<>|]+', "_", os.path.basename(os.path.dirname(sb.folder)) or sb.name).strip(" .")[:60]
    with tempfile.TemporaryDirectory(prefix="pad_merge_") as tmp:
        path = os.path.join(tmp, "Merged from %s.zip" % (name or "another project"))
        z = zipfile.ZipFile(path, "w", zipfile.ZIP_STORED)
        try:
            pics = _Pictures(sa, sb, z)
            for i, r in enumerate(ticked):
                if i % 20 == 0:
                    meter.step(i, len(ticked), "Reading the pictures of B: %d of %d" % (i, len(ticked)))
                for a, b in r.get("letters") or [(r["a"], r["b"])]:
                    pics.add(a, b)
            n_ticked = len(pics.take)
            left, added = (_plan_scenes(sa, sb, scenes, z, path, pics, fits, meter)[:2] if scenes else ({}, {}))
        finally:
            z.close()
        meter.step(1, 1, "Putting the pictures in")
        _loaded, missing = scene_share.import_extras(sa.folder, path, {
            "pictures": pics.take, "added": added, "lines": {}, "colored": {}, "overlay": None,
            "files_profile": None}, overlay=False, files_profile=False)
        _sharpen(str(sa.folder), pics.take)
        went = []
        for e in themes_of(cmp, [r["id"] for r in rows]):
            if e["ticked"] or e["n"] in themes:
                into = 1 if e["n"] == 1 else themes.get(e["n"], e["into"])
                went.append(_merge_theme(sa, sb, e, into, os.path.basename(path)[:-4], tmp, fits, meter))
    return {"took": pics.take, "left": left, "missing": missing, "pictures": n_ticked, "scenes": len(scenes),
            "with_scenes": len(pics.take) - n_ticked, "name": name, "themes": went}


def _after(cmp, sb, rows, took, left, missing, meter, into, said):
    """The comparison as it is now: every row the merge can have changed looked at again."""
    import copy
    new = copy.copy(cmp)
    new.a, new.b, new._sides = PC.Side(cmp.a.folder, maker=cmp.a.layout.maker), sb, {}
    merged = {r["id"] for r in rows}
    still = {}
    if cmp.pictures:
        rels = {new.a.layout.rel(k) for k in took}
        out, same = [], cmp.pictures["same"]
        for i, r in enumerate(cmp.pictures["rows"]):
            if i % 50 == 0:
                meter.step(i, len(cmp.pictures["rows"]), "Checking the pictures")
            pairs = r.get("letters") or [(r["a"], r["b"])]
            if not (r["a"] and r["b"] and any(a in rels for a, _b in pairs)):
                out.append(r)
                continue
            off = [(a, b, x) for a, b in pairs for x in [PC._apart(new.a, a, new.b, b)] if x is None or x[0]]
            if not off and r["what"] == "ticks":
                r = dict(r, ticks=PC.picture_ticks(new.a, r["a"], new.b, r["b"]))
                if r["ticks"]:
                    if r["id"] in merged:
                        still[r["id"]] = ["It is still ticked another way."]
                    out.append(r)
                    continue
            if not off:
                same += len(pairs)
                continue
            r = dict(r, size_a=None if r.get("letters") else new.a.size(r["a"]))
            if r.get("letters"):
                same += len(pairs) - len(off)
                r["letters"] = [(a, b) for a, b, _x in off]
            if r["id"] in merged:
                still[r["id"]] = ["It could not be put in this project's place for it."
                                  if any(new.a.layout.key(a) in missing for a, _b, _x in off) else "It still looks different."]
            out.append(r)
        new.pictures = dict(cmp.pictures, rows=out, same=same)
    if cmp.scenes:
        out, same = [], cmp.scenes["same"]
        for i, r in enumerate(cmp.scenes["rows"]):
            meter.step(i, len(cmp.scenes["rows"]), "Checking the scenes")
            if r["id"] not in merged:
                out.append(r)
                continue
            was = {(d["part"], d["key"]): d["who"] for d in r["details"]}
            off = PC.scene_apart(new.a, r["a"], new.b, r["b"])
            if new.a.text_looks(r["a"])[1] != new.b.text_looks(r["b"])[1]:
                off[(-1, "text_tab")] = {"part": "The Text tab", "key": "text_tab",
                                         "text": "Other place or size edits on this scene's lines"}
            if not off:
                same += 1
                continue
            details = []
            for d in off.values():
                twin = next((x for x in details if (x["part"], x["text"]) == (d["part"], d["text"])), None)
                if twin:
                    twin["n"] += 1
                else:
                    details.append(dict(d, who=was.get((d["part"], d["key"]), ""), n=1))
            still[r["id"]] = _said(details, left.get(r["a"], ()))
            out.append(dict(r, details=details))
        new.scenes = dict(cmp.scenes, rows=out, same=same)
    if cmp.themes:                                       # a theme shows theme 1 where it has nothing of its own
        new.themes = PC.compare_themes(new.a, new.b, new.side_of, cmp.label_of, meter,
                                       {n: m for n, m in {**cmp.themes["twins"], **into}.items() if m}, cmp.only_in("themes"))
    if cmp.more:
        from . import project_parts
        # a scene brings words, an option can name a mode: what a merge did not touch is quick to look at again
        new.more = new.other_parts(list(cmp.more), meter)
        here = {project_parts.key_of(r) for _k, _t, p in new.results() for r in p["rows"] if project_parts.part_of(r["id"])}
        for r in rows:
            if project_parts.part_of(r["id"]) and (project_parts.key_of(r) in here or r["id"] in said):
                still[r["id"]] = said.get(r["id"]) or ["It is still different."]
    return {"cmp": new, "left": still}


def fonts_left(cmp, ids):
    """The names of the changed fonts the ticked scenes' lines are drawn in that are not ticked
    themselves: a font's letters are shared by many scenes, so a scene does not bring them."""
    ids = set(ids)
    themed = _theme_fonts_left(cmp, ids)
    used = {o.get("font") for r in (cmp.row(i) for i in ids) if r and r["id"].startswith("s") and r.get("a")
            for o in (cmp.a.trees.get(r["a"]) or {}).get("objects", {}).values() if o and o.get("kind") == "Text"}
    if not used:
        return themed
    font_of = {rel: font for font, per in PC._font_letters(cmp.a.folder).items() for rel in per.values()}
    return sorted({r["name"] for r in (cmp.pictures or {}).get("rows", ())
                   if r["what"] == "font" and r["id"] not in ids
                   and used & {font_of.get(a) for a, _b in r["letters"]}}) + themed


def _theme_fonts_left(cmp, ids):
    """:func:`fonts_left` of the ticked scenes of a theme."""
    rows = [r for r in (cmp.themes or {}).get("rows", ()) if r["kind"] == "font" and r["id"] not in ids and not r["no"]]
    if not rows:
        return []
    sheet = {font: {"scene_textures/%s.png" % PC._font_of(rel) for rel in per.values()}
             for font, per in PC._font_letters(cmp.a.folder).items()}
    out = set()
    for e in themes_of(cmp, ids):
        used = {s for a, _b in e["cards"] for o in (cmp.a.trees.get(a) or {}).get("objects", {}).values()
                if o and o.get("kind") == "Text" for s in sheet.get(o.get("font"), ())}
        out |= {"%s in theme %s" % (r["name"], e["name"]) for r in rows if r["n"] == e["n"] and used & set(r["sheets"])}
    return sorted(out)


def shared_with(cmp, ids):
    """How many scenes other than the ticked ones draw a picture that would change (each picture of
    the project is one file, whichever scenes draw it)."""
    ticked = [r for r in (cmp.row(i) for i in ids) if r is not None and not why_not(r)]
    mine = {r["a"] for r in ticked if r["id"].startswith("s")}
    rels = {r["a"] for r in ticked if r["id"].startswith("p")}
    _at, used = PC._drawers(cmp.a)
    for rel, cards in used.items():
        if mine & set(cards):
            row = next((r for r in (cmp.pictures or {}).get("rows", ()) if r["a"] == rel and r["b"]), None)
            if row is not None:
                rels.add(rel)
    return len({c for rel in rels for c in used.get(rel, ())} - mine)
