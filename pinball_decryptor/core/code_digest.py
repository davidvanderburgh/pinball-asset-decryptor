"""The code of a Python source file, for the caches keyed on the code that makes
what they keep (the audio encoder fingerprint, sound staging, picture staging
and the card's picture cache), and of the part of several files a set of
names reaches (the song-encoding caches' key).

PAD-1939: those keys hashed the files' raw bytes, so a reworded docstring or a
comment threw away every kept result after an update.  A Godzilla project with
music modes encoded its 46 sound banks again, 47 minutes, for a release whose
only change to the encoder was one docstring line.
"""

import ast


def source_code_digest(data):
    """*data* (a source file's bytes) as bytes that only its code shapes: its
    syntax tree with every docstring left out and no line numbers, so a
    comment or a reworded docstring leaves it alone.  The raw bytes stand in
    for a file that does not parse."""
    try:
        tree = ast.parse(data)
    except (SyntaxError, ValueError):
        return data
    return _tree_digest(tree)


def _tree_digest(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            body = node.body
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                node.body = body[1:] or [ast.Pass()]
    return ast.dump(tree, include_attributes=False).encode("utf-8")


def file_code_digest(path):
    """:func:`source_code_digest` of the file at *path* (``OSError`` when it
    cannot be read)."""
    with open(path, "rb") as f:
        return source_code_digest(f.read())


def _is_function(node):
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))


def _names_in(node):
    """Every name *node* could reach code by: its names, attributes, imported
    names, and strings that could be one (a ``getattr`` by name)."""
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            out.add(n.id)
        elif isinstance(n, ast.Attribute):
            out.add(n.attr)
        elif isinstance(n, ast.alias):
            out.add(n.name.rsplit(".", 1)[-1])
            if n.asname:
                out.add(n.asname)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.isidentifier():
            out.add(n.value)
    return out


def reached_code_digests(sources, names):
    """``{rel: digest}`` of the modules *sources* (``{rel: bytes}``), each with
    only the code that *names* reach: every class, import and other top-level
    statement, and the top-level functions that *names*, or any code kept,
    name, followed across all the modules until nothing more is named.

    PAD-1939: the song-encoding caches digested the codec modules whole, so an
    Extract-only edit to spike2/category.py (v1.736.1) encoded all of a
    Godzilla project's 50 music-mode banks again, 56 minutes, for code the
    encoder never runs.  A function that nothing kept names is left out, so
    editing it moves nothing; one that becomes named counts from then on.  A
    module that does not parse is digested by its bytes."""
    trees = {}
    for rel, data in sources.items():
        try:
            trees[rel] = ast.parse(data)
        except (SyntaxError, ValueError):
            trees[rel] = None
    reached = set(names)
    seen = set()
    while True:
        grew = False
        for rel, tree in trees.items():
            if tree is None:
                continue
            for i, node in enumerate(tree.body):
                if (rel, i) in seen or (_is_function(node) and node.name not in reached):
                    continue
                seen.add((rel, i))
                reached |= _names_in(node)
                grew = True
        if not grew:
            break
    out = {}
    for rel, data in sources.items():
        tree = trees[rel]
        if tree is None:
            out[rel] = data
            continue
        tree.body = [n for n in tree.body if not (_is_function(n) and n.name not in reached)]
        out[rel] = _tree_digest(tree)
    return out
