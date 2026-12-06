"""The code of a Python source file, for the caches keyed on the code that makes
what they keep (the audio encoder fingerprint, sound staging, picture staging
and the card's picture cache).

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
