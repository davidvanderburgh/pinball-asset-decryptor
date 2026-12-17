"""The Text tab on American Pinball games (PAD-2159).

An AP code update unpacks to plain files, and Write zips the folder back as
it finds it, so the text is edited in the game's own files and any line may
grow.  Two places hold it:

* the screens' definitions, ``<game>/assets/defs/*.json``: one object per
  line (``#`` lines are comments), the words in a ``"text"`` value.  Every
  title has these.
* the game's Python, where a line reaches the screen through ``set_text``
  or a class field such as ``display_name`` / ``mode_instructions_text``.
  Titles that ship their ``.py`` sources (Barry-O's BBQ, Tank...) are
  read from those: the machine runs a ``.py`` over its ``.pyc``.  Hot
  Wheels, Houdini, Legends of Valhalla and Oktoberfest ship only Python 2.7
  ``.pyc`` files; the same calls and fields are found in their bytecode
  (core.py27_text), and an edit there may grow too.

Write puts each edited file back from its kept original first
(core.text_files), so taking an edit back restores the shipped file.
"""

import ast
import json
import os
import re

from ..stern.godot_text import _shown

BUDGET = 256

_TEXT_KEY = re.compile(r'"text"\s*:\s*"((?:[^"\\]|\\.)*)"')

#: class fields and names whose string goes on screen
_FIELD = re.compile(r"(^|_)(text|title|message|caption|label|instructions?|"
                    r"description|banner|prompt)$"
                    r"|^(display|award|mode|shot|feature)_name$", re.I)
_SHOW_CALLS = {"set_text", "show_message", "display_text", "show_text"}
#: the A/V player's globals: (name, value), the value drawn by a template
#: ("INSERT CREDITS" in attract); the name is code
_VALUE_CALLS = {"set_global"}

#: folders of the shared engine, never the game's words
_SKIP_DIRS = {"procgame", "apiav", "__pycache__", "config", "text"}


def shown_form(text):
    return text.replace("\r\n", "\n").replace("\n", "\\n")


def game_form(text):
    return text.replace("\\n", "\n")


def _defs_files(project):
    for root, dirs, files in os.walk(project):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".")
                         and d not in ("build", "text"))
        if os.path.basename(root) == "defs" and \
                os.path.basename(os.path.dirname(root)) == "assets":
            for f in sorted(files):
                if f.endswith(".json"):
                    yield os.path.join(root, f)


def _py_files(project):
    for root, dirs, files in os.walk(project):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".")
                         and d not in _SKIP_DIRS and d != "build")
        for f in sorted(files):
            if f.endswith(".py") and f != "launcher.py":
                yield os.path.join(root, f)
            # PAD-2159: the Python 2.7 titles ship bytecode with no source
            elif f.endswith(".pyc") and f[:-1] not in files \
                    and f != "launcher.pyc":
                yield os.path.join(root, f)


def _json_texts(src):
    """``[(start, end, text)]`` of the ``"text"`` values (the quoted part)."""
    out, pos = [], 0
    for line in src.splitlines(True):
        if not line.lstrip().startswith("#"):
            for m in _TEXT_KEY.finditer(line):
                try:
                    text = json.loads('"%s"' % m.group(1))
                except ValueError:
                    continue
                out.append((pos + m.start(1) - 1, pos + m.end(1) + 1, text))
        pos += len(line)
    return out


def _py_texts(src):
    """``[(start, end, text)]`` of the string literals that go on screen."""
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(src)
    lines = src.splitlines(True)
    starts = [0]
    for ln in lines:
        starts.append(starts[-1] + len(ln))

    def span(n):
        # ast offsets are UTF-8 byte columns
        a = lines[n.lineno - 1].encode("utf-8")[:n.col_offset]
        b = lines[n.end_lineno - 1].encode("utf-8")[:n.end_col_offset]
        return (starts[n.lineno - 1] + len(a.decode("utf-8")),
                starts[n.end_lineno - 1] + len(b.decode("utf-8")))

    found = []

    def strings(node):
        if isinstance(node, ast.JoinedStr):
            return                       # f-strings: their parts are code
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.lineno == node.end_lineno:
                found.append(node)
            return
        if isinstance(node, (ast.BinOp, ast.IfExp, ast.Tuple, ast.List)):
            for c in ast.iter_child_nodes(node):
                strings(c)
        elif isinstance(node, ast.Call) and isinstance(node.func,
                                                       ast.Attribute) \
                and node.func.attr in ("upper", "lower", "title", "strip",
                                       "format"):
            strings(node.func.value)

    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            f = n.func
            name = f.attr if isinstance(f, ast.Attribute) else \
                getattr(f, "id", "")
            if name in _SHOW_CALLS:
                for a in n.args:
                    strings(a)
            elif name in _VALUE_CALLS:
                for a in n.args[1:]:
                    strings(a)
            for k in n.keywords:
                if k.arg and _FIELD.search(k.arg):
                    strings(k.value)
        elif isinstance(n, (ast.Assign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            for t in targets:
                tn = t.attr if isinstance(t, ast.Attribute) else \
                    getattr(t, "id", "")
                if tn and _FIELD.search(tn):
                    strings(n.value)
    out = []
    for node in found:
        a, b = span(node)
        lit = src[a:b]
        # plain one-line literals only: no prefixes, no implicit joins
        if len(lit) < 2 or lit[0] not in "'\"" or lit[-1] != lit[0] \
                or lit[:3] in ("'''", '"""'):
            continue
        try:
            if ast.literal_eval(lit) != node.value:
                continue
        except (ValueError, SyntaxError):
            continue
        out.append((a, b, node.value))
    return out


def _texts(path):
    if path.endswith(".pyc"):
        from ...core import py27_text
        with open(path, "rb") as f:
            data = f.read()
        return data, py27_text.spans(data, _SHOW_CALLS, _VALUE_CALLS, _FIELD)
    with open(path, encoding="utf-8", newline="") as f:
        src = f.read()
    if path.endswith(".json"):
        return src, _json_texts(src)
    return src, _py_texts(src)


def scan(project):
    from ...core import staged_originals
    rows = []
    for path in list(_defs_files(project)) + list(_py_files(project)):
        rel = os.path.relpath(path, project).replace(os.sep, "/")
        # a file a Write edited is read from the copy of the original kept
        src = staged_originals.snapshot_path(project, rel) or path
        try:
            _src, texts = _texts(src)
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
            continue
        seen = set()
        for _a, _b, text in texts:
            if text in seen or not _shown(text):
                continue
            seen.add(text)
            shown = shown_form(text)
            rows.append({"path": rel, "original": shown,
                         "budget": max(BUDGET, len(shown)), "grow": True})
    return rows


def extract_text(project, log=None):
    """Write the game's lines to ``text/strings.tsv``, keeping replacements
    already typed.  Returns the number of rows; never raises."""
    from ...core import text_manifest
    log = log or (lambda *a, **k: None)
    try:
        rows = scan(project)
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


def _quote(text, like, json_file):
    if json_file:
        return json.dumps(text, ensure_ascii=False)
    q = like[0]
    body = (text.replace("\\", "\\\\").replace(q, "\\" + q)
            .replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t"))
    return q + body + q


def _edit(rel, live, want):
    src, texts = _texts(live)
    if live.endswith(".pyc"):
        from ...core import py27_text
        done = set()
        for a, b, text in sorted(texts, reverse=True):
            if text in want:
                src = src[:a] + py27_text.encode(src[a:b], want[text]) + src[b:]
                done.add(text)
        if done:
            with open(live, "wb") as f:
                f.write(src)
        return done, []
    json_file = live.endswith(".json")
    done = set()
    for a, b, text in sorted(texts, reverse=True):
        if text in want:
            src = src[:a] + _quote(want[text], src[a:b], json_file) + src[b:]
            done.add(text)
    if done:
        with open(live, "w", encoding="utf-8", newline="") as f:
            f.write(src)
    return done, []


def apply_text_edits(project, log_cb=None):
    """Write the Text tab's edits into the game's files.  Returns the number
    of lines written."""
    from ...core import text_files, text_manifest
    try:
        edits = text_manifest.changed(project)
    except (OSError, ValueError):
        edits = {}
    mine = {k: {game_form(o): game_form(n) for o, n in v}
            for k, v in edits.items()}
    ours = {os.path.relpath(p, project).replace(os.sep, "/")
            for p in list(_defs_files(project)) + list(_py_files(project))}
    rels = (set(mine) & ours) | text_files.pending(project, ours)
    return text_files.rebuild(project, rels, mine, _edit, log_cb=log_cb,
                              shown=shown_form)
