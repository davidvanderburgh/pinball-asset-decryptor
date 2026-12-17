"""PAD-2159: the Text tab on Spooky's Unity games (Scooby-Doo, Beetlejuice,
Texas Chainsaw Massacre, Halloween, Ultraman, Evil Dead).

A Unity game's words come from two places, and the tab offers both:

* TEXT COMPONENTS in its scenes and assets (``level0``, ``*.assets``):
  TextMeshPro and Unity UI ``Text`` boxes whose words were typed in the
  editor - character names, perk and mode cards, "Flipper Buttons Change
  Character".  The build carries no type trees, so the words are found at
  their fixed place in the component's bytes (after the Graphic fields; UI
  Text also after its FontData) and written back the same way with
  UnityPy.  These may GROW: the component is re-serialized at its new size.
* LINES THE CODE PUTS UP (``Managed/Assembly-CSharp*.dll``): mode
  instructions, award pop-ups, service screens.  Only literals every use of
  which goes to the screen are offered, and they are edited in place, no
  longer than they were (see il_strings).

Write puts the edits into the game tree's own files from their pristine
copies (core/staged_originals, ``.orig/``), the way the Images tab's
pictures go back (unity.apply_texture_edits, which runs first and already
restores every snapshotted ``.assets``).  A file whose edits are all
undone goes back to its original.
"""

from __future__ import annotations

import os
import shutil
import struct

BUDGET = 256

#: The text component classes and the place of their words in their bytes,
#: past the MonoBehaviour head and the Graphic fields (material 12, colour
#: 16, raycast target 4, raycast padding 16, maskable 4, and an empty
#: m_OnCullStateChanged call list 4).  UI Text then has its FontData (font
#: 12, then eleven 4-byte fields) before m_Text.
_AFTER_GRAPHIC = 12 + 16 + 4 + 16 + 4
_FONT_DATA = 12 + 4 * 11
TEXT_CLASSES = {"TextMeshProUGUI": 0, "TextMeshPro": 0, "Text": _FONT_DATA}

#: Unity's own defaults for a new box: never typed by the game's makers.
_PLACEHOLDERS = {"New Text", "Panel Title", "Message text", "Button"}

DLL_PREFIX = "Assembly-CSharp"


def _is_serialized(name):
    return (name.endswith(".assets") or name == "globalgamemanagers"
            or (name.startswith("level") and name[5:].isdigit()))


def _text_at(raw, extra):
    """``(start, end, text)`` of a component's words in its bytes (end
    includes the 4-byte alignment), or None when they are not where the
    layout says."""
    if len(raw) < 32:
        return None
    nlen = struct.unpack_from("<I", raw, 28)[0]
    p = 32 + nlen
    p += (4 - p % 4) % 4
    p += _AFTER_GRAPHIC
    if p + 4 > len(raw) or struct.unpack_from("<I", raw, p)[0] != 0:
        return None                     # a cull-state callback: layout unsure
    p += 4 + extra
    if p + 4 > len(raw):
        return None
    n = struct.unpack_from("<I", raw, p)[0]
    if n > 1 << 20 or p + 4 + n > len(raw):
        return None
    try:
        text = raw[p + 4:p + 4 + n].decode("utf-8")
    except UnicodeDecodeError:
        return None
    end = p + 4 + n
    end += (4 - end % 4) % 4
    return p, end, text


def _components(path):
    """``(env, [(object, start, end, text)])`` of a serialized file's text
    components."""
    import UnityPy
    env = UnityPy.load(path)
    texts, spaces, father = [], {}, {}
    for obj in env.objects:
        kind = obj.type.name
        if kind in ("Transform", "RectTransform"):
            try:
                t = obj.read()
                father[t.m_GameObject.path_id] = t.m_Father.path_id
            except Exception:                           # noqa: BLE001
                pass
            continue
        if kind != "MonoBehaviour":
            continue
        try:
            head = obj.parse_monobehaviour_head()
            script = head.m_Script.deref_parse_as_object()
            cls, ns = script.m_ClassName, script.m_Namespace or ""
            go = head.m_GameObject.path_id
        except Exception:                               # noqa: BLE001
            continue
        spaces.setdefault(go, set()).add(ns)
        if cls in TEXT_CLASSES:
            texts.append((obj, cls, go))
    owner = {}                          # transform id -> its object
    for obj in env.objects:
        if obj.type.name in ("Transform", "RectTransform"):
            try:
                owner[obj.path_id] = obj.read().m_GameObject.path_id
            except Exception:                           # noqa: BLE001
                pass
    out = []
    for obj, cls, go in texts:
        if _engine_ui(go, spaces, father, owner):
            continue
        raw = bytes(obj.get_raw_data())
        at = _text_at(raw, TEXT_CLASSES[cls])
        if at is not None:
            out.append((obj, at[0], at[1], at[2]))
    return env, out


def _engine_ui(go, spaces, father, owner):
    """True when the box belongs to one of Unity's own panels (the render
    pipeline's debug menu): it or a parent carries a UnityEngine.Rendering
    script.  Nobody playing ever sees those."""
    for _ in range(64):
        if any(ns.startswith("UnityEngine.Rendering")
               for ns in spaces.get(go, ())):
            return True
        go = owner.get(father.get(go, 0))
        if not go:
            return False
    return False


def shown_form(text):
    """A line as the manifest holds it: one row, its line breaks as the two
    characters ``\\n`` (the Text tab keeps them; a cell cannot hold a real
    one)."""
    return text.replace("\r\n", "\n").replace("\n", "\\n")


def game_form(text):
    """The manifest's text as the game holds it."""
    return text.replace("\\n", "\n")


def _offered(text):
    from ..stern.godot_text import _shown
    return text not in _PLACEHOLDERS and _shown(text)


def _files(data_dir):
    serial, dlls = [], []
    for name in sorted(os.listdir(data_dir)):
        if _is_serialized(name) and os.path.isfile(
                os.path.join(data_dir, name)):
            serial.append(name)
    managed = os.path.join(data_dir, "Managed")
    if os.path.isdir(managed):
        dlls = ["Managed/" + n for n in sorted(os.listdir(managed))
                if n.startswith(DLL_PREFIX) and n.endswith(".dll")]
    return serial, dlls


def scan(project, data_dir):
    """The Text tab's rows: one per text per file, the scenes' boxes first,
    then the code's lines."""
    from . import il_strings
    rel_dir = os.path.relpath(data_dir, project).replace(os.sep, "/")
    serial, dlls = _files(data_dir)
    rows = []
    for name in serial:
        seen = set()
        _env, comps = _components(os.path.join(data_dir, name))
        for _o, _s, _e, text in comps:
            if text in seen or not _offered(text):
                continue
            seen.add(text)
            shown = shown_form(text)
            rows.append({"path": "%s/%s" % (rel_dir, name), "original": shown,
                         "budget": max(BUDGET, len(shown)), "grow": True})
    for name in dlls:
        with open(os.path.join(data_dir, *name.split("/")), "rb") as f:
            data = f.read()
        try:
            shown = il_strings.display_strings(data)
        except (ValueError, IndexError, struct.error):
            continue
        seen = set()
        for _us, text in sorted(shown.items()):
            if text in seen or not _offered(text):
                continue
            seen.add(text)
            shown = shown_form(text)
            rows.append({"path": "%s/%s" % (rel_dir, name), "original": shown,
                         "budget": len(shown), "fixed": True})
    return rows


def find_data_dir(project):
    from .formats import GENERATED_DIRS
    for root, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if not d.startswith(".")
                   and d not in GENERATED_DIRS]
        if (os.path.basename(root) == "main_Data"
                and any(f.endswith(".assets") for f in files)):
            return root
    return None


def extract_text(project, log=None):
    """Write the game's lines to ``text/strings.tsv``, keeping every
    replacement already typed for a line still there.  Returns the number
    of rows; never raises."""
    from ...core import text_manifest
    log = log or (lambda *a, **k: None)
    data_dir = find_data_dir(project)
    if data_dir is None:
        return 0
    try:
        rows = scan(project, data_dir)
    except Exception as e:                              # noqa: BLE001
        log("Couldn't read the game's text (%s)." % e, "warning")
        return 0
    if not rows:
        return 0
    try:
        kept = {(r["path"], r["original"]): r["replacement"]
                for r in text_manifest.load(project) if r["replacement"]}
    except (OSError, ValueError):
        kept = {}
    for r in rows:
        r["replacement"] = kept.get((r["path"], r["original"]), "")
    try:
        text_manifest.save(project, rows)
    except OSError as e:
        log("Couldn't write text/strings.tsv (%s); text skipped." % e,
            "warning")
        return 0
    log("Display text: %d line(s) of the game's screens and code in "
        "text/strings.tsv (edit them on the Text tab)." % len(rows), "info")
    return len(rows)


def ensure_manifest(project, log=None):
    from ...core import text_manifest
    if os.path.isfile(text_manifest.manifest_path(project)):
        return True
    return extract_text(project, log) > 0


def _edit_serialized(path, edits, log):
    """Put *edits* (``{original: new}``) into the text components of the
    serialized file at *path*.  Returns the originals written."""
    env, comps = _components(path)
    done, sf = [], None
    for obj, start, end, text in comps:
        new = edits.get(text)
        if new is None or new == text:
            continue
        raw = bytes(obj.get_raw_data())
        body = new.encode("utf-8")
        tail = 4 + len(body)
        pad = (4 - (start + tail) % 4) % 4
        obj.set_raw_data(raw[:start] + struct.pack("<I", len(body)) + body
                         + b"\0" * pad + raw[end:])
        sf = obj.assets_file
        if text not in done:
            done.append(text)
    if sf is not None:
        data = sf.save()
        with open(path, "wb") as f:
            f.write(data)
    return done


def apply_text_edits(project, data_dir, rebuilt=(), log_cb=None):
    """Write the Text tab's edits into the game tree's files.  Runs after
    unity.apply_texture_edits; *rebuilt* names the files (``main_Data/..``)
    that step has just rebuilt from their originals, pictures and all - the
    text goes on top of those.  Every other file with text is rebuilt here
    from its original.  Returns the number of lines written."""
    from ...core import staged_originals, text_manifest
    from ...core.checksums import read_checksums
    from . import il_strings

    def log(msg, level="info"):
        if log_cb:
            log_cb(msg, level)

    try:
        edits = text_manifest.changed(project)
    except (OSError, ValueError):
        edits = {}
    rel_dir = os.path.relpath(data_dir, project).replace(os.sep, "/")
    mine = {k: {game_form(o): game_form(n) for o, n in v}
            for k, v in edits.items() if k.startswith(rel_dir + "/")}
    serial, dlls = _files(data_dir)
    ours = {"%s/%s" % (rel_dir, n) for n in serial + dlls}
    snapped = {r for r in staged_originals.snapshot_rels(project)
               if r in ours}
    baseline = read_checksums(project)
    written = 0
    for rel in sorted((set(mine) & ours) | snapped):
        live = os.path.join(project, *rel.split("/"))
        pristine = staged_originals.snapshot_path(project, rel)
        if rel in rebuilt:
            pass        # the pictures' step has just put it back (+ pictures)
        elif pristine is not None:
            shutil.copy2(pristine, live)
        else:
            if rel not in mine:
                continue
            staged_originals.snapshot(project, rel, baseline.get(rel))
            if staged_originals.snapshot_path(project, rel) is None:
                raise ValueError("%s has changed since the extract and no "
                                 "copy of the original is kept" % rel)
        want = mine.get(rel)
        if not want:
            log("  %s: text back to the original" % rel.rsplit("/", 1)[-1])
            continue
        refused = []
        if rel.endswith(".dll"):
            with open(live, "rb") as f:
                data = f.read()
            new, done, refused = il_strings.patch(data, want)
            for orig, why in refused:
                log('  ! text "%s" left as it was: the new text %s'
                    % (shown_form(orig), why), "warning")
            if done:
                with open(live, "wb") as f:
                    f.write(new)
        else:
            done = _edit_serialized(live, want, log)
        no = {o for o, _w in refused}
        for orig in want:
            if orig in done:
                log('  text "%s" -> "%s"' % (shown_form(orig),
                                            shown_form(want[orig])))
            elif orig not in no:
                log('  ! text "%s": not found in %s - skipped'
                    % (shown_form(orig), rel.rsplit("/", 1)[-1]), "warning")
        written += len(done)
    return written
