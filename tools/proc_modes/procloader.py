"""procloader.py - the loader PAD puts at the top of an American Pinball game's launcher (PAD-1677, PAD-2155).

AP's machines run their game with the machine's own Python (``python launcher.py`` from the game folder), from a
game-code package PAD rebuilds; the machine's config.yaml is not in the package, so the loader is how PAD's runtimes
get in. Once the game's own import of procgame.game has finished (before the game is built), it starts what the
package carries beside the launcher:

  pad/vm/padvm_proc.py     a video mode (tools/padvm/padvm_proc.py, the video mode editor's build)
  pad/padmodes_proc.py     custom modes (tools/spooky_emu/modes/proc, the Modes tab's build): ``attach()``

Either, both or neither: one loader, so the two builds go in one package without undoing each other. No folder =
the game as it shipped. Pure Python, Python 2 and 3, no imports at the app's side but ``ast``.
"""
import ast

MARK = "# PAD video mode (PAD-1677)"
MARK_END = "# end of the PAD video mode loader"

LOADER = MARK + '''
def _pad_video_mode():
    import os, sys
    top = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), __PAD_REL__))
    d = os.path.join(top, "vm")
    p = os.path.join(d, "padvm_proc.py")
    m = os.path.join(top, "padmodes_proc.py")
    if not (os.path.isfile(p) or os.path.isfile(m)):
        return
    try:
        import builtins as b
    except ImportError:
        import __builtin__ as b
    imp0, depth = b.__import__, [0]
    def imp(*a, **k):
        depth[0] += 1
        try:
            r = imp0(*a, **k)
        finally:
            depth[0] -= 1
        g = sys.modules.get("procgame.game")
        if depth[0] == 0 and g is not None and hasattr(g, "GameController") and b.__import__ is imp:
            b.__import__ = imp0
            if os.path.isfile(p):
                os.environ["PADVM_DIR"] = d
                try:
                    exec(compile(open(p).read(), p, "exec"), {"__name__": "padvm_proc", "__file__": p})
                except Exception:
                    import traceback
                    traceback.print_exc()
            if os.path.isfile(m):
                try:
                    up = os.path.dirname(top)
                    if up not in sys.path:
                        sys.path.insert(0, up)
                    name = os.path.basename(top) + ".padmodes_proc"
                    __import__(name)
                    sys.modules[name].attach()
                except Exception:
                    import traceback
                    traceback.print_exc()
        return r
    b.__import__ = imp
_pad_video_mode()
''' + MARK_END + "\n"


def loader(rel="pad"):
    """The loader text, for PAD's folder at ``rel`` from the launcher's folder."""
    return LOADER.replace("__PAD_REL__", ", ".join('"%s"' % x for x in rel.split("/")))


def add_loader(src, rel="pad"):
    """The launcher's source with the loader at its top (after a shebang, coding line, docstring and any
    ``from __future__`` lines, which must stay first); a loader already there is replaced."""
    lines = src.splitlines(True)
    if MARK + "\n" in lines and MARK_END + "\n" in lines:
        i, j = lines.index(MARK + "\n"), lines.index(MARK_END + "\n")
        lines[i:j + 1] = []
    at = 0
    try:
        body = ast.parse("".join(lines)).body
    except SyntaxError:
        body = []
    for k, node in enumerate(body):
        doc = k == 0 and isinstance(node, ast.Expr) and isinstance(getattr(node, "value", None), ast.Constant) \
            and isinstance(node.value.value, str)
        if doc or (isinstance(node, ast.ImportFrom) and node.module == "__future__"):
            at = getattr(node, "end_lineno", node.lineno)
        else:
            break
    if at == 0:
        while at < len(lines) and (lines[at].startswith("#!") or "coding" in lines[at][:40] and lines[at].startswith("#")):
            at += 1
    return "".join(lines[:at]) + loader(rel) + "".join(lines[at:])


def remove_loader(src):
    """The launcher's source with PAD's loader taken out (the game as it shipped)."""
    lines = src.splitlines(True)
    if MARK + "\n" in lines and MARK_END + "\n" in lines:
        i, j = lines.index(MARK + "\n"), lines.index(MARK_END + "\n")
        lines[i:j + 1] = []
    return "".join(lines)


if __name__ == "__main__":         # the rig: procloader.py <launcher> [rel] rewrites the launcher in place
    import os
    import sys
    path = sys.argv[1]
    with open(path) as f:
        text = f.read()
    out = add_loader(text, sys.argv[2] if len(sys.argv) > 2 else "pad")
    os.unlink(path)                # a hard link into the rig's build cache: never written through
    with open(path, "w") as f:
        f.write(out)
