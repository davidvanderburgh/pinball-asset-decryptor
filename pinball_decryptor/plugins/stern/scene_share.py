"""Scenes saved with everything they show (PAD-369, DragonRR).

A file of scene edits (:func:`scene_edit.export_edits`, PAD-281) carries the moves, resizes,
tints, hidden layers and added pictures and text.  Saved "with pictures and color profiles" it
also carries, for the pictures those scenes draw:

* each picture replaced on the Images tab: the replacement file itself, its Keep size tick, its
  color switch and the color profile baked into it (its own, else the project's individual
  files profile, so it looks the same in a project with another one);
* the color switch and profile of each picture added in Scenes;
* each of the game's own pictures switched on behind the unlock box (PAD-502, DragonRR: a
  project colored without replacing a picture saved none of it): its own profile, or none when
  it follows the individual files profile, which the file then carries too;
* the project's whole screen overlay;
* the Text tab's edits of those scenes' words (PAD-387).

Every scene saved this way also carries every other picture replaced on the Images tab (the
boot screen, the game's splash, any picture no scene draws) and every Text tab edit, the game
program's words too: the project's whole look in one file, sounds, videos and modes aside.

The machine screen is not carried: it describes the screen of the PC or machine it was set on.

Loading never deletes or overwrites a file: the pictures are copied into
``<project>/Shared pictures/<file name>/`` (a name already there with other bytes gets a new
one), and each replaced picture's pick points at its copy.  What it changes in the project
(a pick made here, the overlay, a game picture's other profile here, another individual files
profile) is listed by :func:`clashes` so the page can ask first.  A file bringing the game's own
pictures or lines switched on ticks the unlock box, without which they would not count.

The extras sit beside ``scenes`` in the same manifest, so a PAD from before reads the edits
of such a file as it always did and leaves the rest.

A scene picture's extracted name ends in a hash of its bytes on the card it came from, so a
project extracted from a card built with changes names a replaced picture differently from a
project extracted from the stock card.  Each saved picture therefore also says which nodes of
its scenes draw it (``drawn``, PAD-385), and :func:`localise` finds the picture those nodes draw
in the project it is loaded into.  A text edit is keyed by its scene and original words, as the
Text tab's own file of edits is (PAD-300); it also says which Text nodes show those words
(``nodes``, a scene's) and the words of the lines either side of it (``near``), so
:func:`match_text` finds the line on a card whose words were built differently.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import zipfile

from . import scene_edit
from ...core.checksums import SHARED_PICTURES_DIR
from ...core.hidden_data import tidy as _tidy

#: where the pictures of a loaded file are copied, inside the project folder (never
#: scanned as slots: core.checksums.NON_ASSET_DIRS)
SHARED_DIR = SHARED_PICTURES_DIR


def manifest_drawers(man):
    """``{picture: [[node], [node, frame], ...]}``: every picture (rel under ``images/``) the
    stock scene *man* (a preview manifest) can draw, and the nodes drawing it - a bitmap or a
    shape fill's bitmap by its id, a flipbook frame by the flipbook's id and the frame's index.
    Node ids are the same on every copy of a scene, whatever pictures the card was built with."""
    objs = (man or {}).get("objects") or {}
    out = {}

    def note(img, where):
        if isinstance(img, str) and img and where not in out.setdefault(img, []):
            out[img].append(where)
    for key, o in objs.items():
        if not isinstance(o, dict):
            continue
        k = o.get("kind")
        if k == "Bitmap":
            note(o.get("image"), [str(key)])
        elif k == "Shape" and o.get("fill") is not None:
            note((objs.get(str(o["fill"])) or {}).get("image"), [str(o["fill"])])
        elif k == "StreamingFlipbook":
            for i, fr in enumerate(o.get("seq") or ()):
                if isinstance(fr, dict):
                    note(fr.get("image"), [str(key), i])
    return out


def manifest_pictures(man):
    """Every picture (rel under ``images/``) the stock scene *man* can draw: its bitmaps,
    shape fills and flipbook frames."""
    return set(manifest_drawers(man))


def _drawn_image(man, node, frame=None):
    """The picture node *node* (a flipbook's: its frame *frame*) of scene *man* draws, or None."""
    o = ((man or {}).get("objects") or {}).get(str(node))
    if not isinstance(o, dict):
        return None
    if frame is not None:
        seq = o.get("seq") or ()
        o = seq[frame] if isinstance(frame, int) and 0 <= frame < len(seq) else None
        if not isinstance(o, dict):
            return None
    img = o.get("image")
    return img if isinstance(img, str) and img else None


def _profile_raw(data, rel, kind="images"):
    """What a switched-on picture *rel* (a sidecar key; *kind* "text": a line of text's
    :func:`colour_profile.text_rel`, PAD-438) has baked in, as stored: its own profile, else
    the project's individual files profile, else the Recommended one (which follows the
    screen of the project it is loaded into, as it does here)."""
    from ...core import colour_profile as cp
    own = cp._own_dicts(data, kind).get(rel)
    if isinstance(own, dict):
        return dict(own)
    shared = data.get(cp.ASSET_KEY)
    return dict(shared) if isinstance(shared, dict) else {"recommended": True}


def _source(assets_dir, data, rel, built):
    """The file replacing picture *rel* (``images/...``), or None: the pick, or for a picture
    an earlier build put in the project, that picture (its uncorrected copy when kept)."""
    from ...core import colour_profile as cp
    src = (data.get("image") or {}).get(rel)
    if isinstance(src, str) and src and os.path.isfile(src):
        return src
    if rel in built:
        for p in (cp.uncorrected_path(assets_dir, rel),
                  os.path.join(assets_dir, *rel.split("/"))):
            if p and os.path.isfile(p):
                return p
    return None


def gather(assets_dir, cards, trees):
    """``(edits, extras)`` to save for *cards* (None: every scene of *trees*, ``{card: stock
    manifest}``, and then every replaced picture and text edit of the project): their edits,
    and the pictures, profiles, overlay and text described above."""
    from ...core import colour_profile as cp, staged_changes
    if isinstance(assets_dir, scene_edit.ThemeDir):
        return _gather_theme(assets_dir, cards, trees)
    edits = scene_edit.load(assets_dir)
    want = list(trees) if cards is None else [c for c in cards if c in trees]
    edits = {c: edits[c] for c in want if edits.get(c)}
    data = staged_changes.load(assets_dir) or {}
    built = cp.built_image_rels(assets_dir, data)
    settings = cp.asset_settings(assets_dir)
    keep = set(data.get("image_keep_size") or ())
    placed = set(data.get(scene_edit.PLACE_KEY) or ())
    drawn = {}
    for c in want:
        for pic, nodes in manifest_drawers(trees[c]).items():
            drawn.setdefault(pic, []).extend([c] + n for n in nodes)
    rels = {"images/" + pic for pic in drawn}
    if cards is None:
        # the whole project: the pictures no scene draws too (PAD-387)
        rels.update(r for r in set(data.get("image") or ()) | built
                    if isinstance(r, str) and r.startswith("images/") and scene_edit._safe_rel(r))
    pictures = {}
    for rel in sorted(rels):
        src = _source(assets_dir, data, rel, built)
        if src is None:
            continue
        on = cp.asset_applies(settings, "images", rel)
        pictures[rel] = {"src": src, "name": os.path.basename(src), "keep": rel in keep,
                         "color": on, "profile": _profile_raw(data, rel) if on else None,
                         # Simon (2026-12-21): placed pixel for pixel or fitted into the
                         # original's box - without it a load drew it 4x smaller
                         "place_own": rel in placed}
        if drawn.get(rel[len("images/"):]):
            pictures[rel]["drawn"] = drawn[rel[len("images/"):]]
    colored, files_profile = _game_pictures_on(data, settings, built, drawn,
                                               None if cards is None else rels)
    added = {}
    for ops in edits.values():
        for img, own in scene_edit.picture_rels(ops):     # PAD-1278: a loop's pictures too
            if not img or img in added:
                continue
            on = cp.asset_applies(settings, "images", img, own=own)
            added[img] = {"color": on, "profile": _profile_raw(data, img) if on else None}
    # PAD-438: the lines of text with the colour profile on, per scene, by node: the game's
    # own (switched on behind the unlock) and the added ones (their switch rides in their
    # edit; the profile is what the file carries)
    lines = {}
    on_lines = cp.text_lines_on(assets_dir, data)
    for c in want:
        per = {}
        for rel in on_lines:
            card, _h, node = rel.rpartition("#")
            if card == c and node.isdigit():
                per[node] = {"color": True, "profile": _profile_raw(data, rel, "text")}
        for op in edits.get(c) or ():
            if op.get("op") == "add_text" and isinstance(op.get("id"), int):
                on = bool(op.get("color"))
                per[str(op["id"])] = {
                    "color": on,
                    "profile": _profile_raw(data, cp.text_rel(c, op["id"]), "text") if on
                    else None}
        if per:
            lines[c] = per
    overlay = data.get(cp.KEY)
    extras = {"pictures": pictures, "added": added, "lines": lines,
              "colored": colored, "files_profile": files_profile,
              "overlay": dict(overlay) if isinstance(overlay, dict) else None,
              "text": text_to_save(assets_dir, cards, trees),
              "themes": themes_to_save(assets_dir, data, settings,
                                       None if cards is None else {r for r in rels if drawn.get(r[7:])},
                                       drawn, want, trees)}
    return edits, extras


def _gather_theme(theme, cards, trees):
    """:func:`gather` of one theme (PAD-2256, ``scene_edit.ThemeDir``): its own scene edits, and the pictures and
    colors of its own. Theme 1's, the overlay, the text and the other themes are not in it."""
    from . import scene_variants as SV
    from ...core import colour_profile as cp, staged_changes
    project, n = theme.project, theme.theme
    want = list(trees) if cards is None else [c for c in cards if c in trees]
    edits = scene_edit.load(theme)
    edits = {c: edits[c] for c in want if edits.get(c)}
    side = staged_changes.load(project) or {}
    drawn = {}
    for c in want:
        for pic, nodes in manifest_drawers(trees[c]).items():
            drawn.setdefault(pic, []).extend([c] + d for d in nodes)
    picks, placed = SV.set_pictures(project, n), scene_edit.placed_rels(theme)
    settings, owns = cp.asset_settings(project), cp._own_dicts(side, "images")

    def profile(rel):
        """The profile theme *n* bakes into *rel*, as stored."""
        own = owns.get(SV.theme_key(n, rel))
        if isinstance(own, dict):
            return dict(own)
        return _profile_raw(side, rel if SV.theme_falls_back(project, n, rel, picks) else "")
    pictures, colored = {}, {}
    for rel in sorted(set(picks) | set(SV.theme_colour_rels(side).get(n) or ())):
        where = drawn.get(rel[len("images/"):])
        if not (rel.startswith("images/") and scene_edit._safe_rel(rel)) or (cards is not None and not where):
            continue
        on = SV.theme_colour(project, n, rel, side, settings, picks)[0]
        src = picks.get(rel)
        if src and os.path.isfile(src):
            pictures[rel] = p = {"src": src, "name": os.path.basename(src), "keep": SV.keeps_size(project, n, rel, picks),
                                 "color": on, "profile": profile(rel) if on else None, "place_own": rel in placed}
        elif not src and on:
            colored[rel] = p = {"profile": profile(rel)}
        else:
            continue
        if where:
            p["drawn"] = where
    looks, mine = SV.scene_looks(project, n), cp.asset_settings(theme)

    def look(rel, on):
        prof = (looks.get(rel) or {}).get("profile")
        return {"color": on, "profile": (prof or _profile_raw(side, rel, "text" if cp.is_text_rel(rel) else "images"))
                if on else None}
    added = {}
    for ops in edits.values():
        for img, own in scene_edit.picture_rels(ops):
            if img and img not in added:
                added[img] = look(img, cp.asset_applies(mine, "images", img, own=own))
    lines, on_lines = {}, cp.text_lines_on(theme, side)
    for c in edits:
        per = {rel.rpartition("#")[2]: look(rel, True) for rel in on_lines if rel.rpartition("#")[0] == c}
        for op in edits[c]:
            if op.get("op") == "add_text" and isinstance(op.get("id"), int):
                per[str(op["id"])] = look(cp.text_rel(c, op["id"]), bool(op.get("color")))
        if per:
            lines[c] = per
    return edits, {"pictures": pictures, "added": added, "lines": lines, "colored": colored, "files_profile": None,
                   "overlay": None, "text": [], "themes": None}


# ---------------------------------------------------------------------------------------------
# the themes (Simon, 2026-11-20: "if a scene has multiple theme use then any graphics that go with the scene should be
# saved including if they are in other themes ... we would need to save Themes too without asking the user")
# ---------------------------------------------------------------------------------------------
def themes_to_save(assets_dir, data, settings, scope, drawn, cards=(), trees=None):
    """``{"names": [theme names, theme 1 first], "pictures": {rel: {"drawn"?, "themes": {"<n>": {"src"?, "name"?,
    "keep", "color", "profile"}}}}}`` - each theme's own picture for a picture (its file and Keep size tick) and its own
    color switch and profile, as stored (theme keys "@<n>:<rel>", :mod:`.scene_variants`) - for the pictures in
    *scope* (None: every one); None when the project has no theme of its own for any of them. PAD-2256: and
    ``"scenes"`` ``{"<n>": {"edits": {card: ops}, "looks", "states"}}``, the scenes of *cards* a theme has edits of its
    own for."""
    from . import scene_variants as SV
    from ...core import colour_profile as cp
    names = SV.set_names(assets_dir)
    if len(names) < 2:
        return None
    raw = data.get(SV.STAGED_KEY) if isinstance(data.get(SV.STAGED_KEY), dict) else {}
    keeps = raw.get("keep") if isinstance(raw.get("keep"), dict) else {}
    owns = cp._own_dicts(data, "images")
    colour = SV.theme_colour_rels(data)
    out = {}
    for n in range(2, len(names) + 1):
        picks = SV.set_pictures(assets_dir, n)
        kept, placed = set(keeps.get(str(n)) or ()), scene_edit.placed_rels(scene_edit.theme_dir(assets_dir, n))
        for rel in sorted(set(picks) | set(colour.get(n) or ())):
            if not (rel.startswith("images/") and scene_edit._safe_rel(rel)) or (scope is not None and rel not in scope):
                continue
            key = SV.theme_key(n, rel)
            src = picks.get(rel)
            entry = {"keep": rel in kept if src else False,
                     "color": settings["images"].get(key),
                     "profile": dict(owns[key]) if isinstance(owns.get(key), dict) else None}
            if src:
                if not os.path.isfile(src):
                    continue                # a pick whose file is gone: nothing to carry
                entry.update(src=src, name=os.path.basename(src), place=rel in placed, fit=rel not in placed)
            p = out.setdefault(rel, {"themes": {}})
            p["themes"][str(n)] = entry
            if drawn.get(rel[len("images/"):]):
                p["drawn"] = drawn[rel[len("images/"):]]
    scenes = {}
    for n in range(2, len(names) + 1):
        have = SV.scene_edits(assets_dir, n)
        edits = {c: copy.deepcopy(have[c]["edits"]) for c in cards if c in have}
        if not edits:
            continue
        adds = {rel for ops in edits.values() for rel, _c in scene_edit.picture_rels(ops)}
        looks = {rel: e for rel, e in SV.scene_looks(assets_dir, n).items()
                 if rel in adds or (cp.is_text_rel(rel) and rel.rpartition("#")[0] in edits)}
        scenes[str(n)] = {"edits": edits, "looks": looks, "states": scene_edit.states_to_save(
            scene_edit.theme_dir(assets_dir, n), edits, trees)}
    if not (out or scenes):
        return None
    got = {"names": names, "pictures": out, "scenes": scenes}
    dates = {str(n): d for n, d in SV.theme_dates(raw).items() if n <= len(names)}
    return dict(got, dates=dates) if dates else got     # PAD-2550


def _theme_entries(themes):
    return sum(len(p["themes"]) for p in ((themes or {}).get("pictures") or {}).values())


def _theme_scenes_n(themes):
    return sum(len(s["edits"]) for s in ((themes or {}).get("scenes") or {}).values())


def _keep_copy(folder, name, blob):
    """Put picture *blob* into *folder* as *name*: the same bytes there already are taken as they are, other bytes
    under that name stay and it gets a new one. Returns its path."""
    name = re.sub(r"[\\/:*?\"<>|]+", "_", os.path.basename(name or "")).strip(" .") \
        or "picture.png"                                # (never "..": the name is the file's, not ours)
    base, ext = os.path.splitext(name)
    dest, n = os.path.join(folder, name), 2
    while os.path.exists(dest):
        with open(dest, "rb") as f:
            if _digest(f.read()) == _digest(blob):
                return dest
        dest, n = os.path.join(folder, "%s_%d%s" % (base, n, ext)), n + 1
    os.makedirs(folder, exist_ok=True)
    with open(dest, "wb") as f:
        f.write(blob)
    _tidy(dest)  # Simon (2026-12-04): no hidden personal data
    return dest


def _stem(zip_path):
    stem = os.path.splitext(os.path.basename(zip_path))[0]
    return re.sub(r"[\\/:*?\"<>|]+", "_", stem).strip(" .") or "scenes"


def read_themes(doc, members):
    """The ``themes`` of a file's manifest *doc*, checked (a file it does not name is dropped), or None."""
    from . import scene_variants as SV
    t = doc.get("themes") if isinstance(doc, dict) else None
    if not isinstance(t, dict):
        return None
    names = [" ".join(str(x).split())[:24] for x in (t.get("names") or ()) if str(x).strip()][:SV.MAX_SETS]
    pictures = {}
    for rel, p in (t.get("pictures") or {}).items() if isinstance(t.get("pictures"), dict) else ():
        if not (isinstance(rel, str) and rel.startswith("images/") and scene_edit._safe_rel(rel)
                and isinstance(p, dict) and isinstance(p.get("themes"), dict)):
            continue
        good = {}
        for k, e in p["themes"].items():
            if not (str(k).isdigit() and 2 <= int(k) <= len(names) and isinstance(e, dict)):
                continue
            f = e.get("file")
            good[str(int(k))] = {"file": f if isinstance(f, str) and f in members else None,
                                 "name": str(e.get("name") or ""), "keep": bool(e.get("keep")),
                                 # neither: a file from before 2026-12-22, which did not say (as theme 1's is)
                                 "place": True if e.get("place") else False if e.get("fit") else None,
                                 "color": e.get("color") if isinstance(e.get("color"), bool) else None,
                                 "profile": dict(e["profile"]) if isinstance(e.get("profile"), dict) else None}
        if good:
            pictures[rel] = {"themes": good}
            if isinstance(p.get("drawn"), list):
                pictures[rel]["drawn"] = p["drawn"]
    scenes = {}
    for k, s in (t.get("scenes") or {}).items() if isinstance(t.get("scenes"), dict) else ():
        if not (str(k).isdigit() and 2 <= int(k) <= len(names) and isinstance(s, dict)):
            continue
        dicts = {x: s[x] if isinstance(s.get(x), dict) else {} for x in ("edits", "looks", "states")}
        edits = {c: [op for op in ops if isinstance(op, dict) and op.get("op")]
                 for c, ops in dicts["edits"].items() if isinstance(ops, list)}
        if edits:
            scenes[str(int(k))] = {
                "edits": edits, "states": {c: v for c, v in dicts["states"].items() if isinstance(v, dict)},
                "looks": {r: {"on": bool(e.get("on")), "profile": e["profile"] if isinstance(e.get("profile"), dict)
                              else None} for r, e in dicts["looks"].items() if isinstance(e, dict)}}
    if not (pictures or scenes) or len(names) < 2:
        return None
    got = {"names": names, "pictures": pictures, "scenes": scenes}
    dates = {str(n): d for n, d in SV.theme_dates(t).items() if n <= len(names)}
    return dict(got, dates=dates) if dates else got     # PAD-2550


def _theme_here(names_here, name):
    """The number here of the theme called *name* (any case), or None."""
    for i, have in enumerate(names_here):
        if have.lower() == name.lower():
            return i + 1
    return None


def theme_clashes(assets_dir, themes):
    """``[(theme name, rel)]``: a picture a theme here of the same name already gives its own picture or color for,
    that the file would change; ``(theme name, "scene:" + card)`` for a scene it has other edits of its own for."""
    from . import scene_variants as SV
    from ...core import staged_changes
    if not themes:
        return []
    names = SV.set_names(assets_dir)
    side = staged_changes.load(assets_dir) or {}
    colour = SV.theme_colour_rels(side)
    out = []
    for rel, p in sorted(themes["pictures"].items()):
        for k in sorted(p["themes"], key=int):
            name = themes["names"][int(k) - 1]
            n = _theme_here(names, name)
            if n is None or n < 2:
                continue
            mine = SV.set_pictures(assets_dir, n).get(rel)
            if mine or rel in (colour.get(n) or ()):
                out.append((name, rel))
    for k, s in sorted((themes.get("scenes") or {}).items()):
        name = themes["names"][int(k) - 1]
        n = _theme_here(names, name)
        have = SV.scene_edits(assets_dir, n) if n else {}
        out += [(name, "scene:" + c) for c, ops in sorted(s["edits"].items()) if c in have and have[c]["edits"] != ops]
    return out


def import_themes(assets_dir, zip_path, themes, skip=(), report=None, trees=None):
    """Put the file's *themes* (:func:`read_themes`, localised) into the project: a theme is found here by its name,
    else added at the end (8 at most); the themes are switched on; each theme's own picture is copied into
    :data:`SHARED_DIR` (as the file's replaced pictures are) and picked, with its Keep size tick, and its own color
    switch and profile set. *skip*: ``(theme name, rel)`` the user kept their own of. A picture this project does not
    have is left out. Returns the number of theme pictures and colors loaded; *report*, a dict, is filled with
    ``"added"`` (theme names made), ``"full"`` (names with no room), ``"missing"`` (rels not here), ``"switched_on"``,
    ``"scenes"`` (how many scenes with a theme's own edits were loaded, PAD-2256; *trees*: this project's scenes)."""
    from . import scene_variants as SV
    from ...core import colour_profile as cp
    report = {} if report is None else report
    report.update(added=[], full=[], missing=[], switched_on=False, scenes=0)
    if not themes:
        return 0
    skip = set(skip)
    if not SV.themes_on(assets_dir):
        SV.set_themes_on(assets_dir, True)
        report["switched_on"] = True
    # a project with no theme of its own takes the file's name for theme 1 too (Simon's project calls it DARK); one
    # with themes keeps its own
    first = themes["names"][0] if themes["names"] else ""
    if len(SV.set_names(assets_dir)) < 2 and first and _theme_here(SV.set_names(assets_dir), first) is None:
        try:
            SV.rename_set(assets_dir, 1, first)
            report["renamed"] = first
        except SV.SceneVariantError:
            pass
    here = {}
    for i, name in enumerate(themes["names"][1:], start=2):
        if not any(str(i) in p["themes"] for p in themes["pictures"].values()) \
                and str(i) not in (themes.get("scenes") or {}):
            continue
        n = _theme_here(SV.set_names(assets_dir), name)
        if n is None:
            try:
                n = SV.add_set(assets_dir, name)
                report["added"].append(name)
            except SV.SceneVariantError:
                report["full"].append(name)
                continue
        if n >= 2:
            here[i] = n
            dates = (themes.get("dates") or {}).get(str(i))         # PAD-2550: a theme here keeps dates of its own
            if dates and not SV.dates_of(assets_dir, n):
                SV.set_dates(assets_dir, n, dates)
    stem = _stem(zip_path)
    puts, colours = {}, {}
    loaded = 0
    with zipfile.ZipFile(zip_path) as z:
        for rel, p in sorted(themes["pictures"].items()):
            if not _here(assets_dir, rel):
                report["missing"].append(rel)
                continue
            for k, e in sorted(p["themes"].items(), key=lambda kv: int(kv[0])):
                n = here.get(int(k))
                name = themes["names"][int(k) - 1]
                if n is None or (name, rel) in skip:
                    continue
                if e["file"]:
                    folder = os.path.join(assets_dir, SHARED_DIR, stem, "theme " + re.sub(r"[\\/:*?\"<>|]+", "_", name))
                    puts.setdefault(n, {})[rel] = (_keep_copy(folder, e["name"] or e["file"], z.read(e["file"])),
                                                   e["keep"], e["place"])
                colours.setdefault(n, {})[rel] = e
                loaded += 1
        for k, s in sorted((themes.get("scenes") or {}).items()):
            n, name = here.get(int(k)), themes["names"][int(k) - 1]
            got = {c: copy.deepcopy(ops) for c, ops in s["edits"].items() if (name, "scene:" + c) not in skip}
            if n is None or not got:
                continue
            theme, renamed = scene_edit.theme_dir(assets_dir, n), {}
            scene_edit.copy_added(assets_dir, z, got, renamed, "themes/%s/" % k)
            scene_edit.save(theme, dict(scene_edit.load(theme), **got))
            settle_edits(theme, trees or {}, got, s["states"])
            adds = {rel for ops in got.values() for rel, _c in scene_edit.picture_rels(ops)}
            looks = {renamed.get(rel, rel): e for rel, e in s["looks"].items()}
            SV.put_scene_looks(assets_dir, n, {
                rel: e for rel, e in looks.items()
                if rel in adds or (cp.is_text_rel(rel) and rel.rpartition("#")[0] in got)})
            report["scenes"] += len(got)
    for n in sorted(set(puts) | set(colours)):
        SV.load_pictures(assets_dir, n, puts.get(n) or {}, colours.get(n))
    return loaded


def settle_edits(where, trees, got, states, ontop=()):
    """After the edits *got* (``{card here: ops}``) of a file are loaded into *where* (the project, or a theme's
    ``scene_edit.ThemeDir``): each set right for a scene here that starts out otherwise than it did where the file was
    saved (*states*, ``{card there: states}``), and the ones the card already shows noted. Returns ``(cards set right,
    {card: what starts out otherwise}, {card: how many edits it already shows})``."""
    find = scene_edit.card_finder(states.keys())
    # PAD-552: a scene here that starts out otherwise than where the file was saved, and what of it does (the load
    # report). PAD-1320 (DragonRR, round 2): unless it already shows a version of the file's edits (a card built with
    # the file before it was changed): then it gets only what it lacks
    fixed, differs, edits = {}, {}, None
    for c in got:
        if (c in trees and c not in ontop and find(c) in states
                and scene_edit.starts_elsewhere(trees[c], got[c], states[find(c)])):
            ops = scene_edit.rebased(trees[c], got[c], states[find(c)])
            if ops:
                edits = scene_edit.load(where) if edits is None else edits
                edits[c] = ops
                fixed[c] = scene_edit.states_of(trees[c], ops)
                continue
            differs[c] = scene_edit.start_differences(trees[c], got[c], states[find(c)])
    if fixed:
        scene_edit.save(where, edits)
    shown = scene_edit.note_shown(
        where, {c: trees[c] for c in got if c in trees},
        states=dict({c: states[find(c)] for c in got if find(c) in states and c not in ontop}, **fixed))
    return fixed, differs, shown


def _game_pictures_on(data, settings, built, drawn, scope=None):
    """``({rel: {"profile", "drawn"?}}, files profile or None)``: the game's own pictures (no
    pick, not built) switched on while the unlock box is ticked, the only time their switch
    counts, among *scope* (None: every one).  *profile* is the picture's own, or None when it
    follows the project's individual files profile, which is then returned as stored (the
    Recommended one when none is)."""
    from ...core import colour_profile as cp
    if not data.get(cp.STOCK_IMAGES_KEY):
        return {}, None
    picks = data.get("image") or {}
    owns = cp._own_dicts(data, "images")
    out = {}
    for rel, on in sorted(settings["images"].items()):
        if (not on or picks.get(rel) or rel in built or not rel.startswith("images/")
                or not scene_edit._safe_rel(rel) or (scope is not None and rel not in scope)):
            continue
        own = owns.get(rel)
        out[rel] = {"profile": dict(own) if isinstance(own, dict) else None}
        if drawn.get(rel[len("images/"):]):
            out[rel]["drawn"] = drawn[rel[len("images/"):]]
    if not any(p["profile"] is None for p in out.values()):
        return out, None
    shared = data.get(cp.ASSET_KEY)
    return out, dict(shared) if isinstance(shared, dict) else {"recommended": True}


def export_all(assets_dir, zip_path, cards, trees, counts=None):
    """Save *cards* (None: every scene, and the whole project's look) with their pictures,
    color profiles and text to *zip_path*.  Returns ``(scenes with edits, pictures, text
    edits)`` written (*counts*, a dict, is filled with the ``"colored"`` game pictures and the
    ``"lines"`` of text whose color profiles it holds); raises
    :class:`scene_edit.SceneEditError` when there is nothing to save."""
    edits, extras = gather(assets_dir, cards, trees)
    if counts is not None:
        counts.update(colored=len(extras["colored"]),
                      lines=sum(len(per) for per in extras["lines"].values()))
        if extras.get("themes"):
            counts["themes"] = _theme_entries(extras["themes"])
            counts["theme_scenes"] = _theme_scenes_n(extras["themes"])
    if not (edits or extras["pictures"] or extras["text"] or extras["colored"]
            or extras["lines"] or extras.get("themes")):
        raise scene_edit.SceneEditError(
            "there are no scene edits, replaced pictures, color profiles or text edits to save")
    added_files = sorted({rel for ops in edits.values()
                          for rel, _c in scene_edit.picture_rels(ops)
                          if scene_edit._safe_rel(rel)})
    pictures = {}
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for i, (rel, p) in enumerate(sorted(extras["pictures"].items())):
            member = "replaced/%d/%s" % (i, re.sub(r"[\\/:*?\"<>|]+", "_", p["name"]) or "picture")
            z.write(p["src"], member)
            pictures[rel] = {k: v for k, v in p.items() if k != "src"}
            pictures[rel]["file"] = member
        for rel in added_files:
            src = os.path.join(assets_dir, "images", *rel.split("/"))
            if os.path.isfile(src):
                z.write(src, "images/" + rel)
        doc = {"format": 1, "kind": scene_edit.SHARE_KIND, "scenes": edits,
               "pictures": pictures, "added": extras["added"]}
        if extras["overlay"] is not None:
            doc["overlay"] = extras["overlay"]
        if extras["text"]:
            doc["text"] = extras["text"]
        if extras.get("lines"):
            doc["lines"] = extras["lines"]       # PAD-438
        if extras["colored"]:
            doc["colored"] = extras["colored"]       # PAD-502
            if extras["files_profile"] is not None:
                doc["files_profile"] = extras["files_profile"]
        states = scene_edit.states_to_save(assets_dir, edits, trees)
        if states:
            doc["states"] = states                   # PAD-403
        # Simon (2026-12-21): the scenes as they look, every part and its picture, so a load on
        # another card's project looks the same (scene_edit.look_plan)
        looks = scene_edit.scene_looks(assets_dir, edits, trees)
        if looks:
            scene_edit.write_looks(z, assets_dir, looks, replaced=pictures)
            doc["looks"] = looks
        if extras.get("themes"):
            # Simon (2026-11-20): the themes' own pictures and colors go with the scenes, without asking
            tpics = {}
            for i, (rel, p) in enumerate(sorted(extras["themes"]["pictures"].items())):
                tp = {"themes": {}}
                if p.get("drawn"):
                    tp["drawn"] = p["drawn"]
                for k, e in sorted(p["themes"].items(), key=lambda kv: int(kv[0])):
                    out = {x: e[x] for x in ("keep", "color", "profile")}
                    for x in ("place", "fit"):
                        if e.get(x):
                            out[x] = True
                    if e.get("src"):
                        member = "themes/%s/%d/%s" % (k, i, re.sub(r"[\\/:*?\"<>|]+", "_", e["name"]) or "picture")
                        z.write(e["src"], member)
                        out.update(file=member, name=e["name"])
                    tp["themes"][k] = out
                tpics[rel] = tp
            doc["themes"] = {"names": extras["themes"]["names"], "pictures": tpics}
            if extras["themes"].get("dates"):                   # PAD-2550
                doc["themes"]["dates"] = extras["themes"]["dates"]
            for k, s in sorted((extras["themes"].get("scenes") or {}).items()):     # PAD-2256
                doc["themes"].setdefault("scenes", {})[k] = s
                for rel in sorted({rel for ops in s["edits"].values() for rel, _c in scene_edit.picture_rels(ops)
                                   if scene_edit._safe_rel(rel)}):
                    src = os.path.join(assets_dir, "images", *rel.split("/"))
                    if os.path.isfile(src):
                        z.write(src, "themes/%s/images/%s" % (k, rel))
        z.writestr(scene_edit.SHARE_MANIFEST, json.dumps(doc, indent=1, sort_keys=True))
    return len(edits), len(pictures), len(extras["text"])


def read_extras(zip_path):
    """``{"pictures", "added", "overlay", "text"}`` of a file :func:`export_all` wrote (empty
    for a file of edits alone)."""
    try:
        with zipfile.ZipFile(zip_path) as z:
            doc = json.loads(z.read(scene_edit.SHARE_MANIFEST).decode("utf-8"))
            members = set(z.namelist())
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        raise scene_edit.SceneEditError("%s is not a file of scene edits saved by PAD"
                                        % os.path.basename(zip_path)) from None
    if not isinstance(doc, dict):
        doc = {}
    pictures = {}
    for rel, p in (doc.get("pictures") or {}).items() if isinstance(
            doc.get("pictures"), dict) else ():
        if (isinstance(rel, str) and rel.startswith("images/") and scene_edit._safe_rel(rel)
                and isinstance(p, dict) and p.get("file") in members):
            pictures[rel] = p
    added = {r: a for r, a in (doc.get("added") or {}).items()
             if isinstance(r, str) and isinstance(a, dict)} if isinstance(
                 doc.get("added"), dict) else {}
    overlay = doc.get("overlay") if isinstance(doc.get("overlay"), dict) else None
    text = []
    for e in doc.get("text") if isinstance(doc.get("text"), list) else ():
        if (isinstance(e, dict) and all(isinstance(e.get(k), str) for k in
                                        ("path", "original", "new")) and e["new"]):
            nodes = e.get("nodes") if isinstance(e.get("nodes"), list) else []
            near = e.get("near")
            near = ([w if isinstance(w, str) else None for w in near]
                    if isinstance(near, list) and len(near) == 2 else None)
            text.append({"path": e["path"], "original": e["original"], "new": e["new"],
                         "nodes": [str(n) for n in nodes if isinstance(n, (str, int))],
                         "near": near})
    # PAD-438: the lines of text with the colour profile on, ``{card: {node: {"color",
    # "profile"}}}``
    lines = {}
    for card, per in (doc.get("lines") or {}).items() if isinstance(
            doc.get("lines"), dict) else ():
        if not (isinstance(card, str) and isinstance(per, dict)):
            continue
        good = {str(n): {"color": bool(a.get("color")),
                         "profile": dict(a["profile"]) if isinstance(a.get("profile"), dict)
                         else None}
                for n, a in per.items() if isinstance(a, dict) and str(n).isdigit()}
        if good:
            lines[card] = good
    # PAD-502: the game's own pictures switched on, ``{rel: {"profile", "drawn"?}}``, and the
    # individual files profile the ones with no profile of their own follow
    colored = {}
    for rel, p in (doc.get("colored") or {}).items() if isinstance(
            doc.get("colored"), dict) else ():
        if (isinstance(rel, str) and rel.startswith("images/") and scene_edit._safe_rel(rel)
                and isinstance(p, dict)):
            colored[rel] = {"profile": dict(p["profile"]) if isinstance(p.get("profile"), dict)
                            else None}
            if isinstance(p.get("drawn"), list):
                colored[rel]["drawn"] = p["drawn"]
    files_profile = (dict(doc["files_profile"]) if isinstance(doc.get("files_profile"), dict)
                     else None)
    return {"pictures": pictures, "added": added, "overlay": overlay, "text": text,
            "lines": lines, "colored": colored, "files_profile": files_profile,
            "themes": read_themes(doc, members),
            # a file saved with its pictures: one it does not name was the game's own there
            "with_pictures": isinstance(doc.get("pictures"), dict)}


def has_extras(extras):
    return bool(extras["pictures"] or extras["added"] or extras["overlay"]
                or extras.get("lines") or extras.get("colored") or extras.get("themes"))


def _followers(extras):
    """The file's game pictures that follow its individual files profile (PAD-502)."""
    return [r for r, p in (extras.get("colored") or {}).items() if p.get("profile") is None]


def _files_profile(extras):
    """The individual files profile the file's game pictures with none of their own follow."""
    return dict(extras.get("files_profile") or {"recommended": True})


def _here(assets_dir, rel):
    """Does this project have picture *rel* (``images/...``)?"""
    return os.path.isfile(os.path.join(assets_dir, *rel.split("/")))


def _other_game_folder(assets_dir, rel):
    """The one picture here of *rel*'s path in another game folder (``images/godzilla_pro/x``
    of the file is ``images/godzilla_le/x`` here, PAD-401), or None."""
    parts = rel.split("/")
    if len(parts) < 3 or parts[0] != "images" or parts[1] == "scene_textures":
        return None
    try:
        dirs = os.listdir(os.path.join(assets_dir, "images"))
    except OSError:
        return None
    same = ["/".join(["images", d] + parts[2:]) for d in sorted(dirs)
            if d != parts[1] and d != "scene_textures"]
    same = [h for h in same if _here(assets_dir, h)]
    return same[0] if len(same) == 1 else None


def localise(assets_dir, extras, trees, moved=None):
    """*extras* (:func:`read_extras`) with its replaced pictures named as this project names
    them (PAD-385).  A picture this project has under the file's name keeps it.  One it does
    not is looked up by the nodes that draw it in the file's scenes (*trees*: this project's
    ``{card: stock manifest}``) and takes the name of what they draw here - every such picture,
    when they draw more than one.  A picture here that two of the file's pictures lead to, or
    that the file names itself, goes to neither by lookup.  A picture with nothing found (a
    file saved before PAD-385, a scene this card does not have) keeps the file's name and is
    left out at load, as before.  A picture no scene draws (a boot screen, a backglass logo) is
    found in the other game folder here (le/pro folders matched, PAD-401).  The game's own
    pictures with a color profile (``colored``, PAD-502) are named the same way.  *moved*, a
    dict, is filled with ``{rel in the file: [rel here, ...]}`` of each named otherwise here
    (PAD-552: the load report)."""
    if not (extras.get("pictures") or extras.get("colored") or extras.get("themes")):
        return extras
    find = scene_edit.card_finder((trees or {}).keys())
    shown = set()
    for man in (trees or {}).values():
        shown.update("images/" + pic for pic in manifest_drawers(man))
    themes = extras.get("themes")
    if themes:
        # (the themes' pictures named as this project names them too, Simon 2026-11-20)
        themes = dict(themes, pictures=_localised(assets_dir, themes["pictures"], find, trees, shown, moved))
        # PAD-2256: and their scenes by the paths they have here; one not on this card is left out
        lost, scenes = set(), {}
        for k, s in (themes.get("scenes") or {}).items():
            at = {c: find(c) for c in set(s["edits"]) | set(s["states"])}
            lost.update(c for c in s["edits"] if at[c] is None)
            looks = {}
            for rel, e in s["looks"].items():
                card, _h, node = rel.rpartition("#")
                if card in at:
                    rel = "%s#%s" % (at[card], node) if at[card] else None
                if rel:
                    looks[rel] = e
            s = {"edits": {at[c]: ops for c, ops in s["edits"].items() if at[c]}, "looks": looks,
                 "states": {at[c]: v for c, v in s["states"].items() if at[c]}}
            if s["edits"]:
                scenes[k] = s
        themes.update(scenes=scenes, scenes_missing=sorted(lost))
    return dict(extras, pictures=_localised(assets_dir, extras.get("pictures") or {}, find,
                                            trees, shown, moved),
                colored=_localised(assets_dir, extras.get("colored") or {}, find, trees, shown,
                                   moved), themes=themes)


def _localised(assets_dir, pics, find, trees, shown=None, moved=None):
    """:func:`localise` of one ``{rel: {"drawn"?, ...}}`` of the file.  A picture here under the
    file's name that no scene here draws (*shown*), while the file's scenes draw it, is a
    leftover of an earlier extraction into the same folder (PAD-552, DragonRR: every color
    profile went to another card's pictures, and his scenes showed none): it is looked up by
    its nodes too."""
    found = {}
    for rel, p in pics.items():
        if _here(assets_dir, rel) and (shown is None or not p.get("drawn") or rel in shown):
            continue
        other = _other_game_folder(assets_dir, rel)
        if other:
            found[rel] = {other}
            continue
        heres = set()
        for d in p.get("drawn") or ():
            if not (isinstance(d, list) and len(d) in (2, 3) and isinstance(d[0], str)):
                continue
            card = find(d[0])
            img = _drawn_image((trees or {}).get(card), *d[1:]) if card else None
            here = scene_edit._safe_rel("images/" + img) if img else None
            if here and _here(assets_dir, here):
                heres.add(here)
        if not heres:
            heres = _added_here(assets_dir, rel, p, find)
        if heres:
            found[rel] = heres
    claims = {}
    for rel, heres in found.items():
        for here in heres:
            claims.setdefault(here, []).append(rel)
    out = {}
    for rel, p in sorted(pics.items()):
        mine = [h for h in sorted(found.get(rel, ())) if claims[h] == [rel] and h not in pics]
        for here in mine or [rel]:
            out[here] = p
        if mine and moved is not None and mine != [rel]:
            moved[rel] = mine
    return out


#: the name extraction gives a picture a Write put on the card for a picture added in Scenes:
#: ``radimg_<the added node's name>_<w>x<h>_<hash>.png`` (the added names start ``PAD_``)
_ADDED_ON_CARD = re.compile(r"^radimg_(PAD_.+)_\d+x\d+_[0-9a-f]{8}\.png$")


def _added_here(assets_dir, rel, p, find):
    """PAD-552 (DragonRR, computer B): a picture of the file that a Write put on its card for a
    picture added in Scenes (``radimg_PAD_<name>_...``), here still the picture an edit of the
    same scene adds under that name: ``{its rel here}``, or an empty set."""
    m = _ADDED_ON_CARD.match(rel.rsplit("/", 1)[-1])
    if not m:
        return set()
    edits = scene_edit.load(assets_dir)
    out = set()
    for d in p.get("drawn") or ():
        card = find(d[0]) if isinstance(d, list) and d and isinstance(d[0], str) else None
        for op in edits.get(card) or () if card else ():
            img = op.get("image") if op.get("op") == "add_picture" else None
            here = scene_edit._safe_rel("images/" + img) if isinstance(img, str) else None
            if op.get("name") == m.group(1) and here and _here(assets_dir, here):
                out.add(here)
    return out


def clashes(assets_dir, extras):
    """What loading *extras* would change of the user's own here: ``{"pictures": [rel, ...]
    with another replacement here], "overlay": True when the overlay here differs,
    "colored": [game picture switched on here with another profile], "files_profile": True
    when the file's game pictures follow another individual files profile than this project's,
    one the user set or that something here is attached to}`` (PAD-502)."""
    from ...core import colour_profile as cp, staged_changes
    data = staged_changes.load(assets_dir) or {}
    if isinstance(assets_dir, scene_edit.ThemeDir):
        # PAD-2256: what of the theme's own it would change; theme 1's things are not touched by it
        from . import scene_variants as SV
        n = assets_dir.theme
        picks, colour = SV.set_pictures(assets_dir.project, n), SV.theme_colour_rels(data).get(n) or ()
        return {"pictures": [r for r in sorted(extras["pictures"]) if r in picks and _here(assets_dir, r)],
                "overlay": False, "files_profile": False,
                "colored": [r for r, p in sorted((extras.get("colored") or {}).items())
                            if r in colour and r not in picks and _here(assets_dir, r)
                            and _profile_raw(data, SV.theme_key(n, r)) != (p.get("profile") or _files_profile(extras))]}
    picks = data.get("image") or {}
    built = cp.built_image_rels(assets_dir, data)
    pics = []
    for rel in sorted(extras["pictures"]):
        if not _here(assets_dir, rel):
            continue
        mine = picks.get(rel)
        if mine or rel in built:
            pics.append(rel)
    mine = data.get(cp.KEY)
    overlay = bool(extras["overlay"] is not None and extras["overlay"] != mine)
    # a game picture switched on here with another look; one following the individual files
    # profile both here and in the file goes with that profile's own question
    colored = []
    owns = cp._own_dicts(data, "images")
    for rel, p in sorted((extras.get("colored") or {}).items()):
        if (_game_on_here(data, picks, built, rel) and _here(assets_dir, rel)
                and (p.get("profile") is not None or isinstance(owns.get(rel), dict))
                and _profile_raw(data, rel) != (p.get("profile") or _files_profile(extras))):
            colored.append(rel)
    shared = data.get(cp.ASSET_KEY)
    files = bool(_followers(extras) and (shared if isinstance(shared, dict) else {
        "recommended": True}) != _files_profile(extras) and (
            isinstance(shared, dict) or _any_attached(data, built)))
    out = {"pictures": pics, "overlay": overlay, "colored": colored, "files_profile": files}
    themes = theme_clashes(assets_dir, extras.get("themes"))
    if themes:
        out["themes"] = themes                       # Simon (2026-11-20): a theme here with its own
    return out


def _game_on_here(data, picks, built, rel):
    """Is *rel* a game picture of the project's sidecar *data* switched on (unlock box ticked,
    no pick, not built)?"""
    from ...core import colour_profile as cp
    slots = data.get(cp.IMAGE_SLOTS_KEY)
    return bool(data.get(cp.STOCK_IMAGES_KEY) and isinstance(slots, dict) and slots.get(rel)
                and not picks.get(rel) and rel not in built)


def _any_attached(data, built):
    """Is anything of the project's sidecar *data* attached to a color profile: a box ticked,
    or a switch on that counts (a game picture's, clip's or line's only with its unlock box)?"""
    from ...core import colour_profile as cp
    if data.get(cp.ALL_IMAGES_KEY) or data.get(cp.ALL_VIDEOS_KEY):
        return True

    def on(key):
        m = data.get(key)
        return [r for r, v in m.items() if v] if isinstance(m, dict) else []
    picks, clips = data.get("image") or {}, data.get("video") or {}
    if any(picks.get(r) or r in built or not str(r).startswith("images/")
           or data.get(cp.STOCK_IMAGES_KEY) for r in on(cp.IMAGE_SLOTS_KEY)):
        return True
    if any(clips.get(r) or data.get(cp.STOCK_VIDEOS_KEY) for r in on(cp.VIDEO_SLOTS_KEY)):
        return True
    return bool(cp.text_unlocked(data) and on(cp.TEXT_SLOTS_KEY))


def _ops_words(ops):
    """A scene's edits in a few words: ``2 edits: moved +25,+0, 50 %``."""
    words = [scene_edit.describe(op) for op in ops[:3]]
    more = len(ops) - len(words)
    return "%d edit%s: %s%s" % (len(ops), "" if len(ops) == 1 else "s", ", ".join(words),
                                " and %d more" % more if more else "")


def conflict_items(assets_dir, over, extras, clash, tclash, label_of=None):
    """PAD-402 (DragonRR): one row per thing of the user's own here a load would change, for
    the page to ask about each: ``[{"id", "what", "mine", "theirs"}]``.  *over* ``{card here:
    (my ops, the file's ops)}``; *clash* :func:`clashes`; *tclash* ``[(Text tab row, the
    file's words)]``; *label_of* names a scene of a card path.  Ids: ``scene:<card>``,
    ``picture:<rel>``, ``overlay``, ``text:<n>`` (n-th of *tclash*)."""
    from ...core import colour_profile as cp, staged_changes
    label_of = label_of or (lambda card: card.rstrip("/").split("/")[-2][:8])
    items = []
    for card, (mine, theirs) in over.items():
        items.append({"id": "scene:" + card, "what": "Scene " + label_of(card),
                      "mine": _ops_words(mine), "theirs": _ops_words(theirs)})
    data = staged_changes.load(assets_dir) or {}
    picks, key = data.get("image") or {}, (lambda rel: rel)
    if isinstance(assets_dir, scene_edit.ThemeDir):     # PAD-2256: the theme's own
        from . import scene_variants as SV
        picks = SV.set_pictures(assets_dir.project, assets_dir.theme)
        key = lambda rel: SV.theme_key(assets_dir.theme, rel)       # noqa: E731
    for rel in clash["pictures"]:
        mine = picks.get(rel)
        items.append({"id": "picture:" + rel, "what": "Picture " + os.path.basename(rel),
                      "mine": ("replaced by " + os.path.basename(mine)) if mine
                      else "changed on the card you built",
                      "theirs": "replaced by " + os.path.basename(
                          extras["pictures"][rel].get("name") or "a picture")})
    if clash["overlay"]:
        mine = data.get(cp.KEY)
        items.append({"id": "overlay", "what": "Whole screen overlay",
                      "mine": ((mine or {}).get("name") or "your own") if mine else "none",
                      "theirs": (extras["overlay"] or {}).get("name") or "the file's own"})
    # PAD-502: the game's own pictures' color profiles, one row for them all
    if clash.get("files_profile"):
        items.append({"id": "files_profile", "what": "Individual files color profile",
                      "mine": _profile_name(data.get(cp.ASSET_KEY)),
                      "theirs": _profile_name(_files_profile(extras))})
    if clash.get("colored"):
        n = len(clash["colored"])
        theirs = extras["colored"]
        items.append({"id": "colored", "what": "Color profile of %d game picture%s" % (
            n, "" if n == 1 else "s"),
            "mine": _names([_profile_raw(data, key(r)) for r in clash["colored"]]),
            "theirs": _names([theirs[r].get("profile") or _files_profile(extras)
                              for r in clash["colored"]])})
    # Simon (2026-11-20): a theme here of the same name with its own picture or color for one the file brings - one row
    if clash.get("themes"):
        s = sum(1 for _name, rel in clash["themes"] if rel.startswith("scene:"))
        n = len(clash["themes"]) - s
        names = sorted({name for name, _rel in clash["themes"]})
        what = " and ".join("%d %s%s" % (x, w, "" if x == 1 else "s") for x, w in ((n, "picture"), (s, "scene")) if x)
        items.append({"id": "themes", "what": "%s of theme%s %s" % (
            what, "" if len(names) == 1 else "s", ", ".join(names)),
            "mine": "your theme's own", "theirs": "the file's"})
    for i, (r, new) in enumerate(tclash):
        items.append({"id": "text:%d" % i, "what": 'Text "%s"' % r["original"],
                      "mine": '"%s"' % r["replacement"], "theirs": '"%s"' % new})
    return items


def _profile_name(stored):
    """A stored profile's name (none stored, or the Recommended one: "Recommended")."""
    from ...core import colour_profile as cp
    if not isinstance(stored, dict) or stored.get("recommended"):
        return cp.RECOMMENDED
    return stored.get("name") or "your own"


def _names(stored):
    """The names of the stored profiles *stored*, each once: ``A, B and 2 more``."""
    names = sorted({_profile_name(s) for s in stored})
    more = len(names) - 3
    return ", ".join(names[:3]) + (" and %d more" % more if more > 0 else "")


#: where :func:`write_load_report` puts its reports, inside the project folder (never scanned
#: as slots: core.checksums.NON_ASSET_DIRS)
REPORT_DIR = "logs"


def write_load_report(assets_dir, zip_path, report):
    """PAD-552 (DragonRR: "is there a log of exact locations and filenames of incorrect
    files?"): write what a load of *zip_path* could not put in place as it was, to a text file
    in the project's :data:`REPORT_DIR`, and return its path (None when it cannot be written).

    *report*: ``{"scenes": [{"label", "card", "ops", "status", "shown", "differs"}],
    "pictures_missing", "colored_missing", "moved": {rel: [rel here]}, "text_missing":
    [edit], "text_long": [(row, new)], "text_have": [edit]}`` (any may be left out); a scene's
    *differs* is :func:`scene_edit.start_differences`."""
    import time
    from ... import __version__
    stem = re.sub(r"[\\/:*?\"<>|]+", "_",
                  os.path.splitext(os.path.basename(zip_path))[0]).strip(" .") or "scenes"
    lines = ["Load scene edits: %s" % os.path.basename(zip_path),
             "Project: %s" % assets_dir,
             "PAD %s, %s" % (__version__, time.strftime("%Y-%m-%d %H:%M:%S")), ""]
    scenes = report.get("scenes") or []
    elsewhere = [s for s in scenes if s.get("differs")]
    lines.append("SCENES (%d in the file, %d starting out otherwise here)" % (
        len(scenes), len(elsewhere)))
    for s in scenes:
        lines.append("  %s  %s  (%d edit%s): %s" % (
            s["label"], s["card"], s["ops"], "" if s["ops"] == 1 else "s", s["status"]))
        if s.get("shown"):
            lines.append("      the first %d edit%s already on this card, not applied again"
                         % (s["shown"], "" if s["shown"] == 1 else "s"))
        if s.get("differs"):
            lines.append("      parts it edits that look otherwise here than in the project "
                         "the file was saved from:")
        for d in s.get("differs") or ():
            lines.append("        node %d %s: %s" % (d["node"], d["name"] or "(no name)",
                                                    d["what"]))
        look = s.get("look")
        if look:
            # Simon (2026-12-21): made to look as the file saved it
            lines.append("      made to look as it did where the file was saved: %d part%s "
                         "placed, %d added, %d hidden, %d picture%s swapped" % (
                             look["placed"], "" if look["placed"] == 1 else "s",
                             len(look["added"]), len(look.get("hidden") or ()),
                             len(look["pictures"]),
                             "" if len(look["pictures"]) == 1 else "s"))
            for name in look["added"]:
                lines.append("        added: %s" % name)
            for name in look.get("hidden") or ():            # PAD-2237
                lines.append("        hidden, as the saved scene does not have it: %s" % name)
            for name, why in look["left"]:
                lines.append("        could not add %s: %s" % (name, why))
    if elsewhere:
        lines += ["", "  A scene starting out otherwise is of another card, or of a card built "
                  "with other changes: its edits move and resize from there, so they land in "
                  "other places. The file was saved by an older PAD, so it does not carry the "
                  "whole scene. Save it again from the project it was made in, then load that "
                  "file here: it will look the same."]

    def section(title, items):
        if items:
            lines.extend(["", "%s (%d)" % (title, len(items))] + ["  " + i for i in items])
    section("PICTURES IN THE FILE NOT IN THIS PROJECT, LEFT OUT",
            sorted(report.get("pictures_missing") or ()))
    section("GAME PICTURES WHOSE COLOR PROFILE WAS LEFT OUT (NOT IN THIS PROJECT)",
            sorted(report.get("colored_missing") or ()))
    section("PICTURES REPLACED HERE GIVEN THE FILE'S COLOR PROFILE (THE CARD IT WAS SAVED FROM "
            "WAS BUILT FROM THIS PROJECT, SO ITS PICTURE IS YOUR REPLACEMENT)",
            sorted(report.get("replaced_given") or ()))
    section("PICTURES REPLACED HERE, LEFT WITH THEIR OWN COLOR PROFILE (THE FILE'S WAS FOR THE "
            "GAME'S PICTURE)", sorted(report.get("replaced_kept") or ()))
    section("PICTURES NAMED OTHERWISE HERE, FOUND BY THE SCENE PARTS THAT DRAW THEM",
            ["%s -> %s" % (r, ", ".join(h)) for r, h in sorted(
                (report.get("moved") or {}).items())])
    section("TEXT EDITS FOR WORDS NOT ON THIS CARD, LEFT OUT",
            ['%s: "%s" -> "%s"' % (e["path"], e["original"], e["new"])
             for e in report.get("text_missing") or ()])
    section("TEXT EDITS TOO LONG FOR THIS CARD'S LINE, LEFT OUT",
            ['%s: "%s" -> "%s"' % (r["path"], r["original"], new)
             for r, new in report.get("text_long") or ()])
    section("TEXT EDITS ALREADY ON THIS CARD",
            ['%s: "%s"' % (e["path"], e["new"]) for e in report.get("text_have") or ()])
    folder = os.path.join(assets_dir, REPORT_DIR)
    base = "Load %s %s" % (stem, time.strftime("%Y-%m-%d %H.%M.%S"))
    path, n = os.path.join(folder, base + ".txt"), 2
    try:
        os.makedirs(folder, exist_ok=True)
        while os.path.exists(path):
            path, n = os.path.join(folder, "%s (%d).txt" % (base, n)), n + 1
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        return None
    return path


def backup(assets_dir, loading, trees, keep=None):
    """PAD-402: save every scene's edits, replaced picture, color profile and text edit of the
    project, as Save every scene... does, to a new file in its Backups folder before *loading*
    is loaded: loading that file puts them back.  Returns its path, or None when there is
    nothing to save.  PAD-1602: when the newest backup there holds the same, that one's path
    is returned and no new file kept; only the newest *keep* (default
    :data:`~pinball_decryptor.core.project_backups.KEEP_DEFAULT`) backups stay."""
    from ...core import project_backups
    from .mode_project import backup_path
    path = backup_path(assets_dir, loading)
    try:
        export_all(assets_dir, path, None, trees)
    except scene_edit.SceneEditError:
        try:
            os.remove(path)
        except OSError:
            pass
        return None
    return project_backups.settle(
        path, project_backups.KEEP_DEFAULT if keep is None else keep)["path"]


def _digest(data):
    return hashlib.sha1(data).hexdigest()


#: where a picture added in Scenes is kept (``images/`` + an add_picture's ``image``)
ADDED_PREFIX = "images/scene_textures/added/"


def _swap_added(assets_dir, rel, blob, keep):
    """PAD-1301: picture *blob* in place of my added picture *rel* (``images/scene_textures/
    added/...``): kept beside it under a new name (nothing is overwritten; the same bytes
    there already are taken as they are), at the added picture's size, and every add of mine
    showing *rel* shows it.  My moves and resizes of the add were made over a picture of that
    size, so it stays the add's box: a picture kept at its own size (*keep*) is fitted and
    centred in it, shape kept, as the card it came from fits it into that picture's place
    (DoomWalrus666: DragonRR's 4211x602 title kept its size and drew twice as wide); else it
    is stretched to it, as a replaced picture is.  Returns its rel, or None when no add shows
    *rel* or *blob* is no picture."""
    import io
    from PIL import Image
    edits = scene_edit.load(assets_dir)
    img_rel = rel[len("images/"):]
    users = [(c, i) for c, ops in edits.items() for i, op in enumerate(ops or ())
             if op.get("op") == "add_picture" and op.get("image") == img_rel]
    if not users:
        return None
    try:
        pic = Image.open(io.BytesIO(blob)).convert("RGBA")
        with Image.open(os.path.join(assets_dir, *rel.split("/"))) as old:
            size = old.size
    except Exception:                                # noqa: BLE001 - not a picture: a pick
        return None
    if pic.size != size and not keep:
        pic = pic.resize(size, Image.LANCZOS)
    elif pic.size != size:
        from . import radium_grow
        s, _b, _c, _d, tx, ty = radium_grow.fit_box(pic.size[0], pic.size[1], *size)
        fitted = pic.convert("RGBa").resize(
            (max(1, int(round(pic.size[0] * s))), max(1, int(round(pic.size[1] * s)))),
            Image.LANCZOS).convert("RGBA")
        pic = Image.new("RGBA", size, (0, 0, 0, 0))
        pic.paste(fitted, (int(round(tx)), int(round(ty))))
    buf = io.BytesIO()
    pic.save(buf, "PNG")
    data = buf.getvalue()
    folder = os.path.dirname(os.path.join(assets_dir, *rel.split("/")))
    stem = re.sub(r"_\d+$", "", os.path.splitext(os.path.basename(rel))[0]) or "picture"
    n = 1
    while True:
        dest = os.path.join(folder, "%s_%d.png" % (stem, n))
        if not os.path.exists(dest):
            with open(dest, "wb") as f:
                f.write(data)
            break
        with open(dest, "rb") as f:
            if f.read() == data:
                break
        n += 1
    new = img_rel.rsplit("/", 1)[0] + "/" + os.path.basename(dest)
    for c, i in users:
        op = dict(edits[c][i], image=new)
        op["w"], op["h"] = pic.size
        edits[c] = list(edits[c])
        edits[c][i] = op
    scene_edit.save(assets_dir, edits)
    return "images/" + new


def pin_own_boxes(assets_dir, rels, picks, keep):
    """PAD-1301: before the game pictures *rels* (``images/...``) are replaced, each node laid
    out over one of them at its own size (PAD-981, :func:`scene_edit.own_size_nodes`) keeps
    the size of the picture it draws now (*picks*, ``{rel: file}``, and *keep*, the rels kept
    at their own size, as they are now) as its box (:func:`scene_edit.own_boxes`), so the new
    picture is fitted into it instead of drawn at its own size."""
    own_of = scene_edit._own_of(scene_edit._raw(assets_dir))
    if not own_of or not rels:
        return
    from .scene_render import own_size, picture_sizes
    want = {r[len("images/"):] if r.startswith("images/") else r for r in rels}
    try:
        with open(os.path.join(assets_dir, "images", "scene_textures", "scene_tree.json"),
                  encoding="utf-8") as f:
            trees = json.load(f)
    except (OSError, ValueError):
        return
    sizes = picture_sizes(assets_dir)

    def size_of(path):
        from PIL import Image
        try:
            with Image.open(path) as im:
                return im.size
        except Exception:                            # noqa: BLE001 - gone or no picture
            return None

    def drawn(rel, o):
        key = "images/" + rel
        got = size_of(picks[key]) if picks.get(key) and key in keep else None
        if got is None and (not picks.get(key) or key in keep):
            # no pick, or its file gone: the project's own file, which a Write made that size
            got = size_of(os.path.join(assets_dir, "images", *rel.split("/")))
            if got is not None and not own_size(got, sizes.get(rel)):
                got = None
        return got or (o.get("w"), o.get("h"))
    out = {}
    for card in own_of:
        man = trees.get(card) if isinstance(trees, dict) else None
        own = scene_edit.own_size_nodes(assets_dir, card) if man else ()
        for nid in own:
            got = scene_edit._man_index(man).get(nid)
            if got is None:
                continue
            for _s, oid in got[0]["comps"]:
                o = man["objects"].get(str(oid)) or {}
                if o.get("kind") == "Bitmap" and o.get("image") in want:
                    w, h = drawn(o["image"], o)
                    if w and h:
                        out.setdefault(card, {})[nid] = (w, h)
    scene_edit.pin_own_boxes(assets_dir, out)


def import_extras(assets_dir, zip_path, extras, renamed=None, overlay=True, cards_here=None,
                  files_profile=True, counts=None, missing_colored=None, replaced_too=False,
                  replaced_out=None, stock=()):
    """Put *extras* (:func:`read_extras` of *zip_path*) into the project: each replaced
    picture copied into :data:`SHARED_DIR` and picked, with its Keep size tick, color switch
    and profile; each added picture's switch and profile (*renamed*: ``{its rel in the file:
    its rel here}`` from :func:`scene_edit.import_edits`); the overlay when *overlay*; each
    line of text's switch and profile (PAD-438), on the scenes here (*cards_here*, matched as
    :func:`scene_edit.match_cards` matches them; None: by path alone); each game picture's
    switch and profile (PAD-502), those following the file's individual files profile
    following it here when *files_profile* (it becomes this project's), else each given a copy
    of it (a picture following this project's own here keeps it).  Game pictures or lines
    switched on tick the unlock box, a game switch left from before it was ticked dropped.
    A picture this project does not have, or has replaced, is left out.  Nothing is deleted or
    overwritten.  Returns ``(pictures loaded, [picture of the file not here])``; *counts*, a
    dict, is filled with the ``"colored"`` game pictures and ``"lines"`` loaded and the
    game pictures not here (``"colored_missing"``); *missing_colored*, a list, with those
    pictures.  A game picture of the file that this project has replaced is left as it is,
    unless *replaced_too* (PAD-552: the file was saved from a card built from this project, so
    its game picture is my replacement): then it takes the file's switch and profile.
    *replaced_out*, a dict, is filled with ``{"given": [those], "kept": [the ones left]}``.
    *stock*: the pictures a theme was just given the game's own of (:func:`game_pictures`)."""
    from ...core import colour_profile as cp, staged_changes
    renamed = renamed or {}
    if isinstance(assets_dir, scene_edit.ThemeDir):
        return _import_extras_theme(assets_dir, zip_path, extras, renamed, cards_here, counts, missing_colored,
                                    replaced_too, replaced_out, stock)
    folder = os.path.join(assets_dir, SHARED_DIR, _stem(zip_path))
    data = staged_changes.load(assets_dir) or {}
    picks = dict(data.get("image") or {})
    keep = set(data.get("image_keep_size") or ())
    placed = set(data.get(scene_edit.PLACE_KEY) or ())
    slots_on = dict(data.get(cp.IMAGE_SLOTS_KEY) or {})
    owns = dict(cp._own_dicts(data, "images"))
    loaded, missing = [], []
    # PAD-1301: a node laid out over a picture at its own size keeps that picture's box
    try:
        pin_own_boxes(assets_dir, [r for r in extras["pictures"]
                                   if not r.startswith(ADDED_PREFIX) and _here(assets_dir, r)],
                      picks, keep)
    except Exception:                                # noqa: BLE001 - the load goes on
        pass

    def _own(rel, a):
        if a.get("color") is None:
            return
        slots_on[rel] = bool(a["color"])
        if a.get("color") and isinstance(a.get("profile"), dict):
            owns[rel] = dict(a["profile"])
        else:
            owns.pop(rel, None)

    with zipfile.ZipFile(zip_path) as z:
        for rel, p in sorted(extras["pictures"].items()):
            if not _here(assets_dir, rel):
                missing.append(rel)
                continue
            blob = z.read(p["file"])
            if rel.startswith(ADDED_PREFIX):
                # PAD-1301: one of my added pictures (the card the file was saved from has it
                # as a game picture, which they replaced): the Images tab has no slot for it,
                # so its edits show the replacement instead
                new = _swap_added(assets_dir, rel, blob, bool(p.get("keep")))
                if new is not None:
                    picks.pop(rel, None)
                    keep.discard(rel)
                    _own(new, p)
                    loaded.append(new)
                    continue
                # PAD-1439 (DoomWalrus666): no add of mine shows it any more (the file's
                # edits replaced mine): a pick of it would never come back ("its slot isn't
                # in this folder" at every open) and show nothing, so it is left out, as said
                missing.append(rel)
                continue
            picks[rel] = _keep_copy(folder, p.get("name") or p["file"], blob)
            if p.get("keep"):
                keep.add(rel)
            else:
                keep.discard(rel)
            if "place_own" in p:                     # a file saved since 2026-12-21
                (placed.add if p["place_own"] else placed.discard)(rel)
            _own(rel, p)
            loaded.append(rel)
    for rel, a in extras["added"].items():
        _own(renamed.get(rel, rel), a)
    # PAD-502: the game's own pictures switched on, each with the file's look
    unlocked = bool(data.get(cp.STOCK_IMAGES_KEY))
    built = cp.built_image_rels(assets_dir, data)
    theirs = _files_profile(extras)
    colored, colored_missing = set(), []
    replaced, replaced_skipped = set(), []
    for rel, p in sorted((extras.get("colored") or {}).items()):
        if picks.get(rel) or rel in built:
            if not replaced_too:
                replaced_skipped.append(rel)
                continue                    # replaced here: the file's color was for the game's
            # PAD-552 (DragonRR's computer B): the file was saved from a card built from this
            # project, so its game picture is my replacement as that card has it
            replaced.add(rel)
        elif not _here(assets_dir, rel):
            colored_missing.append(rel)
            continue
        own = p.get("profile")
        if (own is None and not files_profile and unlocked and slots_on.get(rel)
                and not isinstance(owns.get(rel), dict)):
            continue                        # it follows this project's own, which is kept
        slots_on[rel] = True
        if own is not None:
            owns[rel] = dict(own)
        elif files_profile:
            owns.pop(rel, None)
        else:
            owns[rel] = dict(theirs)
        if rel not in replaced:
            colored.add(rel)
    if files_profile and any(extras["colored"][r].get("profile") is None
                             for r in colored | replaced):
        if theirs.get("recommended"):
            data.pop(cp.ASSET_KEY, None)
        else:
            data[cp.ASSET_KEY] = dict(theirs)
    # PAD-438: the lines of text: a game line's switch (it counts once the unlock box is
    # ticked here, as a game picture's does) and each line's own profile; an added line's
    # switch rides in its edit, so only its profile is put here
    tslots = dict(data.get(cp.TEXT_SLOTS_KEY) or {}) if isinstance(
        data.get(cp.TEXT_SLOTS_KEY), dict) else {}
    towns = dict(cp._own_dicts(data, "text"))
    find = (scene_edit.card_finder(cards_here) if cards_here is not None
            else (lambda card: card))
    lines_on, lines_n = set(), 0
    for card, per in (extras.get("lines") or {}).items():
        here = find(card)
        if here is None:
            continue
        for node, a in per.items():
            rel = cp.text_rel(here, int(node))
            stock = int(node) < scene_edit.FIRST_ADDED_ID
            if a.get("color"):
                lines_n += 1
                if stock:
                    tslots[rel] = True
                    lines_on.add(rel)
                if isinstance(a.get("profile"), dict):
                    towns[rel] = dict(a["profile"])
                else:
                    towns.pop(rel, None)
            else:
                tslots.pop(rel, None)
                towns.pop(rel, None)
    if (colored or lines_on) and not unlocked:
        # PAD-502: without the unlock box ticked the game's own pictures and lines the file
        # switched on would not count, and nothing of it would show.  Ticked here, it wakes no
        # switch left from before (as ticking it on the Images tab does not)
        for r in list(slots_on):
            if r.startswith("images/") and not picks.get(r) and r not in built \
                    and r not in colored:
                del slots_on[r]
        tslots = {r: v for r, v in tslots.items() if r in lines_on}
        data[cp.STOCK_IMAGES_KEY] = True
        if tslots and cp.text_unlock_separate(data):
            data[cp.STOCK_TEXT_KEY] = True           # the lines brought in count too (their own box, Simon)
    if counts is not None:
        counts.update(colored=len(colored) + len(replaced), lines=lines_n,
                      colored_missing=len(colored_missing))
    if replaced_out is not None:
        replaced_out.update(given=sorted(replaced), kept=replaced_skipped)
    if missing_colored is not None:
        missing_colored.extend(colored_missing)              # PAD-552: the load report
    data["image"] = picks
    data["image_keep_size"] = sorted(r for r in keep if r in picks)
    if placed:
        data[scene_edit.PLACE_KEY] = sorted(placed)
    else:
        data.pop(scene_edit.PLACE_KEY, None)
    for key, val in ((cp.IMAGE_SLOTS_KEY, slots_on), (cp.FILE_PROFILES_KEY["images"], owns),
                     (cp.TEXT_SLOTS_KEY, tslots), (cp.FILE_PROFILES_KEY["text"], towns)):
        if val:
            data[key] = val
        else:
            data.pop(key, None)
    if overlay and extras["overlay"] is not None:
        data[cp.KEY] = dict(extras["overlay"])
    staged_changes.save(assets_dir, data)
    return loaded, missing


def game_pictures(theme, zip_path, extras, cards, trees):
    """Simon (2026-12-22): a file loaded into a theme leaves a picture of its scenes *cards* as the game's own, and
    theme 1 has replaced it here: the theme showed theme 1's in the file's scene. Each such picture (one the theme has
    no picture of its own for) is given to the theme as the game has it. Returns ``(rels given, rels whose original
    is not kept in the project)``; nothing for a file saved without its pictures, which does not say."""
    from . import scene_variants as SV
    from ...core import colour_profile as cp, staged_changes, staged_originals as SO
    if not isinstance(theme, scene_edit.ThemeDir) or not extras.get("with_pictures"):
        return [], []
    project, n = theme.project, theme.theme
    data = staged_changes.peek(project) or {}
    first, own, built = data.get("image") or {}, SV.set_pictures(project, n), cp.built_image_rels(project, data)
    drawn = {"images/" + pic for c in cards for pic in manifest_drawers((trees or {}).get(c))}
    folder = os.path.join(project, SHARED_DIR, _stem(zip_path), "theme %d" % n)
    put, lost = {}, []
    for rel in sorted(drawn - set(own) - set(extras["pictures"])):
        if not (first.get(rel) or rel in built) or not scene_edit._safe_rel(rel):
            continue
        src = SO.snapshot_path(project, rel)
        if src is None and rel not in built:
            src = os.path.join(project, *rel.split("/"))     # not written over yet: still the game's
        if src is None or not os.path.isfile(src):
            lost.append(rel)
            continue
        with open(src, "rb") as f:
            put[rel] = (_keep_copy(folder, os.path.basename(rel), f.read()), False, False)
    if put:
        SV.load_pictures(project, n, put)
    return sorted(put), lost


def _import_extras_theme(theme, zip_path, extras, renamed, cards_here, counts, missing_colored, replaced_too,
                         replaced_out, stock=()):
    """:func:`import_extras` into one theme (PAD-2256, DoomWalrus666: "load scene assets into a specific theme"): the
    pictures become the theme's own, each with its Keep size, placing, color switch and profile; the colors of the
    game's own pictures, the added ones and the lines of text become the theme's. Theme 1 and the other themes, the
    overlay and the individual files profile stay as they are."""
    from . import scene_variants as SV
    from ...core import colour_profile as cp, staged_changes
    project, n = theme.project, theme.theme
    folder = os.path.join(project, SHARED_DIR, _stem(zip_path), "theme %d" % n)
    data = staged_changes.load(project) or {}
    first, own = data.get("image") or {}, SV.set_pictures(project, n)
    shown = dict(first, **own)
    pics = [r for r in extras["pictures"] if not r.startswith(ADDED_PREFIX) and _here(project, r)]
    try:
        pin_own_boxes(theme, pics, shown, {r for r in shown if SV.keeps_size(project, n, r, own)})
    except Exception:                                # noqa: BLE001 - the load goes on
        pass
    theirs = _files_profile(extras)

    def entry(p):
        on = p.get("color")
        return {"color": on, "profile": p["profile"] if on and isinstance(p.get("profile"), dict) else None}
    put, colours, looks, loaded, missing = {}, {}, {}, [], []
    with zipfile.ZipFile(zip_path) as z:
        for rel, p in sorted(extras["pictures"].items()):
            new = rel if _here(project, rel) else None
            if new and rel.startswith(ADDED_PREFIX):
                new = _swap_added(theme, rel, z.read(p["file"]), bool(p.get("keep")))      # PAD-1301
                if new is not None:
                    looks[new[len("images/"):]] = {"on": bool(p.get("color")), "profile": entry(p)["profile"]}
            elif new:
                put[rel] = (_keep_copy(folder, p.get("name") or p["file"], z.read(p["file"])), bool(p.get("keep")),
                            bool(p.get("place_own")))
                colours[rel] = entry(p)
            (loaded if new else missing).append(new or rel)
    for rel, a in extras["added"].items():
        looks.setdefault(renamed.get(rel, rel), {"on": bool(a.get("color")), "profile": entry(a)["profile"]})
    built = cp.built_image_rels(project, data)
    colored, gone, given, kept = 0, [], [], []
    for rel, p in sorted((extras.get("colored") or {}).items()):
        if rel in put:
            continue
        if rel not in stock and (shown.get(rel) or rel in built):
            if not replaced_too:
                kept.append(rel)            # replaced here: the file's color was for the game's
                continue
            given.append(rel)
        elif not _here(project, rel):
            gone.append(rel)
            continue
        colours[rel] = {"color": True, "profile": p.get("profile") or theirs}
        colored += 1
    find = scene_edit.card_finder(cards_here) if cards_here is not None else (lambda card: card)
    lines_n, mine, copies = 0, SV.scene_edits(project, n), {}
    for card, per in (extras.get("lines") or {}).items():
        here = find(card)
        if here is None:
            continue
        for node, a in per.items():
            rel = cp.text_rel(here, int(node))
            if a.get("color"):
                looks[rel] = {"on": True, "profile": a.get("profile")}
                lines_n += 1
            elif rel in SV.scene_looks(project, n):
                looks[rel] = None
        if here not in mine and any(a.get("color") for a in per.values()):
            copies[here] = True             # its lines are the theme's own from now on: so is the scene
    for card in copies:
        scene_edit.own_copy(theme, card)
    SV.load_pictures(project, n, put, colours)
    SV.put_scene_looks(project, n, looks)
    if counts is not None:
        counts.update(colored=colored, lines=lines_n, colored_missing=len(gone))
    if replaced_out is not None:
        replaced_out.update(given=given, kept=kept)
    if missing_colored is not None:
        missing_colored.extend(gone)
    return loaded, missing


# ---------------------------------------------------------------------------------------------
# the Text tab's edits (PAD-387)
# ---------------------------------------------------------------------------------------------
def _text_nodes(man, original):
    """Ids of the Text nodes of scene *man* showing *original* (in the manifest's flattened
    form of a line with breaks)."""
    from ...core import text_manifest
    objs = (man or {}).get("objects") or {}
    return sorted((str(k) for k, o in objs.items()
                   if isinstance(o, dict) and o.get("kind") == "Text"
                   and text_manifest.escape_cell(o.get("text") or "") == original),
                  key=lambda k: (len(k), k))


def _neighbours(rows):
    """``{id(row): [original of the row before it, of the row after it]}`` among the rows of
    its own scene or program, in manifest order (None past either end)."""
    by_path = {}
    for r in rows:
        by_path.setdefault(r["path"], []).append(r)
    out = {}
    for same in by_path.values():
        for i, r in enumerate(same):
            out[id(r)] = [same[i - 1]["original"] if i else None,
                          same[i + 1]["original"] if i + 1 < len(same) else None]
    return out


def text_to_save(assets_dir, cards, trees):
    """The Text tab's edits to save for *cards* (None: every edit of the project, the game
    program's words too), ``[{"path", "original", "new", "near", "nodes"?}]``: *near* the
    original words of the rows on either side of it, *nodes* the Text nodes showing it."""
    from ...core import text_manifest
    want = None if cards is None else set(cards)
    rows = text_manifest.load(assets_dir)
    near = _neighbours(rows)
    out = []
    for r in rows:
        new = r.get("replacement") or ""
        if not new or new == r["original"] or (want is not None and r["path"] not in want):
            continue
        e = {"path": r["path"], "original": r["original"], "new": new, "near": near[id(r)]}
        nodes = _text_nodes((trees or {}).get(r["path"]), r["original"])
        if nodes:
            e["nodes"] = nodes
        out.append(e)
    return out


def match_text(saved, rows, trees, already=None):
    """Pair each saved text edit with a row of this project's manifest *rows*
    (:func:`text_manifest.load`) of the same scene or program (le/pro folders matched):

    1. the row with the same original words, the n-th copy for the n-th edit;
    2. else, for a scene line, the row of the words the same Text nodes show here;
    3. else the one row here between rows of the same words as the saved one's neighbours.

    2 and 3 find a line on a card that was built with other words there (the file saved from
    a project extracted from a card built with changes).  Returns ``(pairs, missing)``:
    ``[(row, new)]`` and the saved edits with no row here.

    An edit whose new words a line of its scene or program already shows here, when no line
    here has its original words or only one the game no longer reads (``unused``: the build
    moved the line's longer words elsewhere), is already on this card (PAD-401: a modder's
    own file loaded into the project of the card built from it): it goes to the *already*
    list when one is given, and is neither paired nor missing."""
    from ...core import text_manifest
    find = scene_edit.card_finder({r["path"] for r in rows})
    near = _neighbours(rows)
    free, between = {}, {}
    for r in rows:
        free.setdefault((r["path"], r["original"]), []).append(r)
        between.setdefault((r["path"],) + tuple(near[id(r)]), []).append(r)
    shows = {}
    for r in rows:
        if not r.get("unused"):
            shows.setdefault((r["path"], (r.get("replacement") or r["original"]).rstrip()), r)
    taken = set()

    def first(cands):
        left = [r for r in cands or () if id(r) not in taken]
        return left[0] if left else None
    pairs, missing = [], []
    for e in saved:
        path = find(e["path"])
        if (already is not None and path and (path, e["new"].rstrip()) in shows
                and not [r for r in free.get((path, e["original"])) or ()
                         if not r.get("unused")]):
            already.append(e)
            continue
        got = first(free.get((path, e["original"]))) if path else None
        if got is None and path and e.get("nodes"):
            man = (trees or {}).get(path)
            words = {text_manifest.escape_cell(_text_of(man, n)) for n in e["nodes"]} - {""}
            if len(words) == 1:
                got = first(free.get((path, words.pop())))
        nb = e.get("near")
        if (got is None and path and isinstance(nb, list) and len(nb) == 2
                and any(isinstance(w, str) for w in nb)):
            cands = [r for r in between.get((path,) + tuple(nb)) or () if id(r) not in taken]
            got = cands[0] if len(cands) == 1 else None
        if got is not None:
            taken.add(id(got))
            pairs.append((got, e["new"]))
        else:
            missing.append(e)
    return pairs, missing


def _text_of(man, node):
    o = ((man or {}).get("objects") or {}).get(str(node))
    return (o.get("text") or "") if isinstance(o, dict) and o.get("kind") == "Text" else ""


def import_text(assets_dir, rows, pairs):
    """Put *pairs* (:func:`match_text`) into this project's manifest *rows* and write it."""
    from ...core import text_manifest
    for r, new in pairs:
        r["replacement"] = "" if new == r["original"] else new
    if pairs:
        text_manifest.save(assets_dir, rows)
