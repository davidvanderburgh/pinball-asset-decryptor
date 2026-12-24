"""The Text tab on a Godot game's recovered project (PAD-2159).

Barrels of Fun's games and Spooky's Looney Tunes are Godot 4 programs, and
Extract recovers each one's scenes and scripts into ``godot_project/``
(:mod:`.spike3_godot_project`).  Their screen text is in two places there:

* **Scenes** (``.tscn``): a Label, RichTextLabel or Button's ``text = "..."``
  line.  Some are placeholders the code overwrites while the game runs
  (``WWWWWWWWWW``, ``12,345,678,900``); lines with no word in them are left
  out.
* **Scripts** (``.gd``): a string literal the code puts on the screen -
  ``set_text("...")``, ``x.text = "..."``, a value given to a variable or a
  call named for text, a title, a message, instructions or a status.  Other
  literals are left out: the code compares many of them (``"BOOL"``,
  ``"GREEN"``, ``"REMOVE"``), and a changed key would break the game.

A row is one text in one file (``path`` is the file, from the project's
folder).  A line is kept as the source writes it: ``\\n`` stays the two
characters the Text tab shows a line break as, a ``\\"`` reads as ``"``.

Write lays the edits over the project's own files: each file a row changes is
copied to a scratch folder with the new text in, and that copy goes to the
build in place of the file (:func:`overlay`, from
:func:`.spike3_godot_project.changed`).  The project itself keeps the text
Extract recovered, so Revert on the Text tab is all it takes to undo one.
Godot lays a label out at run time, so a line may grow (Max 256); a script
line keeps its ``%`` codes, or the game's ``"..." % value`` would fail.
"""

from __future__ import annotations

import os
import re

from ...core.translate import GameWords

#: the longest line the Text tab takes for a Godot row
BUDGET = 256

_TSCN_RE = re.compile(r'^(text = ")((?:[^"\\\n]|\\.)*)("\s*)$', re.M)
_LIT_RE = re.compile(r'"((?:[^"\\\n]|\\.)*)"')
_ASSIGN_RE = re.compile(r'(?:\.|\b)([A-Za-z_]\w*)\s*(?:\+=|:=|=)(?!=)\s*')
_SHOWN_NAME_RE = re.compile(
    r'text|title|message|msg|instruction|caption|header|heading|banner|'
    r'status|label|string|award|subtitle|notice|prompt|line\d*$', re.I)
_NOT_SHOWN_RE = re.compile(r'debug|print|log|assert|push_|error|warn|'
                           r'emit|signal|connect|has_|get_|find|load|'
                           r'begins_with|ends_with|contains|match|split|'
                           r'replace|play|anim|sound|track|node', re.I)
_FMT_RE = re.compile(r'%[-+ 0#]*\d*(?:\.\d+)?[sdifoxXcv%]')


def _shown(text):
    """True for a line a player could read: two letters or more in a row,
    not one letter over and over, not a path, key or resource name."""
    if not re.search(r"[A-Za-z]{2}", text):
        return False
    letters = re.sub(r"[^A-Za-z]", "", text)
    if len(set(letters.upper())) < 2:
        return False
    if "\\r" in text or "\r" in text:
        return False                     # a line sent to a board
    if "://" in text or text.startswith(("/", "res:", "user:", "uid:")):
        return False
    if " " not in text and re.fullmatch(r"[A-Za-z0-9_./:%-]+", text) and (
            "_" in text or "/" in text or "." in text
            or re.fullmatch(r"[a-z][a-z0-9]*", text)
            or re.search(r"[a-z][A-Z]", text)):
        return False                     # snake_case, a path, camelCase
    return True


def _display(body):
    return body.replace('\\"', '"')


def _source(text):
    """*text* (a Text-tab line) the way a string literal holds it."""
    return re.sub(r'(?<!\\)"', r'\\"', text.replace("\t", "\\t"))


def _script_spans(src):
    """``[(start, end, text)]``: the literals of GDScript *src* that go on
    the screen (``start``/``end`` bound the literal's body)."""
    out = []
    for line_m in re.finditer(r"[^\n]*", src):
        line = line_m.group()
        code = line.lstrip()
        if not code or code.startswith("#"):
            continue
        base = line_m.start()
        for m in _LIT_RE.finditer(line):
            before = line[:m.start()]
            if "#" in re.sub(r'"(?:[^"\\]|\\.)*"', "", before):
                break                                # in a comment
            body = m.group(1)
            text = _display(body)
            if not _shown(text):
                continue
            if _context_shows(before):
                out.append((base + m.start(1), base + m.end(1), text))
    return out


def _open_call(before):
    """``(name, start)`` of the innermost call whose ``(`` is still open at
    the end of *before* (strings skipped), or ``(None, None)``."""
    stack, i, n = [], 0, len(before)
    while i < n:
        c = before[i]
        if c == '"':
            m = _LIT_RE.match(before, i)
            i = m.end() if m else n
            continue
        if c in "([":
            stack.append(i)
        elif c in ")]" and stack:
            stack.pop()
        i += 1
    while stack:
        at = stack.pop()
        if before[at] != "(":
            continue
        m = re.search(r"([A-Za-z_][\w.]*)\s*$", before[:at])
        return (m.group(1), m.start()) if m else (None, None)
    return None, None


def _context_shows(before):
    """True when a literal after code *before* (the line up to its quote)
    is screen text by where it is: a ``set_text(`` argument, the value of
    ``.text =`` or a variable named for text, or an argument of a call
    named for it."""
    name, at = _open_call(before)
    if name:
        last = name.rsplit(".", 1)[-1]
        if _NOT_SHOWN_RE.search(name):
            return False
        if last in ("set_text", "append_text", "add_text") or \
                _SHOWN_NAME_RE.search(last):
            return True
        if last in ("str", "tr", "String"):       # str("...") in a value
            return _context_shows(before[:at])
        return False
    a = None
    for a in _ASSIGN_RE.finditer(before):
        pass
    if a is None or re.search(r"\b(?:if|elif|while|match|in|and|or|not)\b|"
                              r"[=!<>]=", before[a.end():]):
        return False
    return bool(_SHOWN_NAME_RE.search(a.group(1))) and \
        not _NOT_SHOWN_RE.search(a.group(1))


def file_lines(path, rel):
    """``[(start, end, text)]`` of the screen text in project file *path*
    (*rel* its name in the project)."""
    ext = os.path.splitext(rel)[1].lower()
    if ext not in (".tscn", ".gd"):
        return []
    try:
        with open(path, encoding="utf-8", newline="") as f:
            src = f.read()
    except (OSError, UnicodeDecodeError):
        return []
    if ext == ".gd":
        return _script_spans(src)
    return [(m.start(2), m.end(2), _display(m.group(2)))
            for m in _TSCN_RE.finditer(src) if _shown(_display(m.group(2)))]


def _walk(proj):
    from .spike3_godot_project import skipped
    for root, dirs, files in os.walk(proj):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for fn in sorted(files):
            path = os.path.join(root, fn)
            rel = os.path.relpath(path, proj).replace(os.sep, "/")
            if not skipped(rel):
                yield rel, path


def scan(assets_dir):
    """The Text tab's rows for the Extract's Godot projects: one per text
    per file, scenes before scripts."""
    from .spike3_godot_project import find_projects
    rows = []
    for proj, _card, _engine in find_projects(assets_dir):
        for want in (".tscn", ".gd"):
            for rel, path in _walk(proj):
                if not rel.lower().endswith(want):
                    continue
                key = os.path.relpath(path, assets_dir).replace(os.sep, "/")
                seen = set()
                for _s, _e, text in file_lines(path, rel):
                    if text in seen:
                        continue
                    seen.add(text)
                    rows.append({"path": key, "original": text,
                                 "budget": max(BUDGET, len(text)),
                                 "grow": True})
    return rows


def extract_text(assets_dir, log=None):
    """Write the projects' lines to ``text/strings.tsv``, keeping every
    replacement already typed for a line still there.  Returns the number
    of rows; never raises."""
    from ...core import text_manifest
    log = log or (lambda *a, **k: None)
    try:
        rows = scan(assets_dir)
    except Exception as e:                           # noqa: BLE001
        log("Couldn't read the Godot project's text (%s)." % e, "warning")
        return 0
    if not rows:
        return 0
    try:
        kept = {(r["path"], r["original"]): r["replacement"]
                for r in text_manifest.load(assets_dir) if r["replacement"]}
    except (OSError, ValueError):
        kept = {}
    for r in rows:
        r["replacement"] = kept.get((r["path"], r["original"]), "")
    try:
        text_manifest.save(assets_dir, rows)
    except OSError as e:
        log("Couldn't write text/strings.tsv (%s); text skipped." % e,
            "warning")
        return 0
    log("Display text: %d line(s) of the game's scenes and scripts in "
        "text/strings.tsv (edit them on the Text tab)." % len(rows), "info")
    return len(rows)


def ensure_manifest(assets_dir, log=None):
    """The manifest for a project extracted before its maker had a Text tab
    for Godot.  True when one is there afterwards."""
    from ...core import text_manifest
    if os.path.isfile(text_manifest.manifest_path(assets_dir)):
        return True
    return extract_text(assets_dir, log) > 0


def fill_codes(text):
    return sorted(_FMT_RE.findall(text))


def patched(src, spans, edits, script):
    """``(new source, [originals written], [(original, why)] refused)``:
    *src* with each span whose text *edits* changes set to its new text."""
    done, refused, out, last = [], [], [], 0
    for s, e, text in spans:
        new = edits.get(text)
        if new is None or new == text:
            continue
        if script and fill_codes(new) != fill_codes(text):
            if text not in [r for r, _w in refused]:
                refused.append((text, "has to keep its %%-codes (%s)"
                                % " ".join(fill_codes(text))))
            continue
        out.append(src[last:s])
        out.append(_source(new))
        last = e
        if text not in done:
            done.append(text)
    out.append(src[last:])
    return "".join(out), done, refused


def overlay(assets_dir, proj, items, log=None):
    """*items* (``[(rel, file)]`` of project *proj*, the files Write builds)
    with the Text tab's edits laid over: a file an edit changes is replaced
    by a patched copy (added when the project's own copy is unchanged)."""
    from ...core import text_manifest
    log = log or (lambda *a, **k: None)
    try:
        edits = text_manifest.changed(assets_dir)
    except (OSError, ValueError):
        return items
    prefix = os.path.relpath(proj, assets_dir).replace(os.sep, "/") + "/"
    mine = {k[len(prefix):]: dict(v) for k, v in edits.items()
            if k.startswith(prefix)}
    if not mine:
        return items
    from ...core import pad_temp
    work = None
    by_rel = dict(items)
    for rel in sorted(mine):
        path = by_rel.get(rel) or os.path.join(proj, *rel.split("/"))
        if not os.path.isfile(path):
            for orig in mine[rel]:
                log('  ! text "%s": %s is gone from the project - skipped'
                    % (orig, rel), "warning")
            continue
        with open(path, encoding="utf-8", newline="") as f:
            src = f.read()
        spans = file_lines(path, rel)
        new, done, refused = patched(src, spans, mine[rel],
                                     rel.lower().endswith(".gd"))
        for orig, why in refused:
            log('  ! text "%s" left as it was: the new text %s' % (orig, why),
                "warning")
        for orig in mine[rel]:
            if orig not in done and orig not in [r for r, _w in refused]:
                log('  ! text "%s": no such line in %s - skipped'
                    % (orig, rel), "warning")
        if not done:
            continue
        if work is None:
            work = pad_temp.mkdtemp(prefix="pad_godot_text_")
        dest = os.path.join(work, *rel.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8", newline="") as f:
            f.write(new)
        by_rel[rel] = dest
        for orig in done:
            log('  text "%s" -> "%s" (%s)' % (orig, mine[rel][orig], rel))
    return sorted(by_rel.items())


class ScriptWords(GameWords):
    """What Translate has to know of a Godot game's lines (PAD-2402): the words its scripts also compare, or find
    something by, are left alone, or the script would no longer know them again."""

    def __init__(self, project):
        from .spike3_godot_project import find_projects
        self.used = set()
        for rel, path in (x for proj, _card, _engine in find_projects(project) for x in _walk(proj)):
            if not rel.lower().endswith(".gd"):
                continue
            try:
                with open(path, encoding="utf-8", newline="") as f:
                    src = f.read()
            except (OSError, UnicodeDecodeError):
                continue
            shown = {a for a, _b, _t in _script_spans(src)}
            for line in re.finditer(r"[^\n]*", src):
                if re.match(r"\s*(?:#|print|push_)", line.group()):
                    continue
                self.used.update(_display(m.group(1)) for m in _LIT_RE.finditer(line.group())
                                 if line.start() + m.start(1) not in shown)

    def leaves(self, row):
        return row.get("original") in self.used
