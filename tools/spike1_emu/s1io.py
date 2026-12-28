"""s1io.py [folder] - hand the rig's files to a program that cannot open them (PAD-2592).

On Windows the app reads S1_WORK straight off the Linux disk (\\\\wsl.localhost).  On a Mac that folder is in a
container, and a `docker exec` a read would be far too slow for a dot-matrix picture, so the app keeps one of these
running (webui/emulate_spike1_core.py, _BoxDirIO) and asks it over stdin / stdout:

    in    one JSON line: {"op": ..., "name": ..., ...}
            read    offset (0), n (all): a piece of the file
            tail    frame: the last whole block of that many bytes
            size
            write / append    data (base64)
    out   one line with a number, then that many bytes.  -1: no such file, or it could not be done.
          "size" answers with the size alone, "write" and "append" with 0.

Names are inside the folder.  It ends when stdin does.
"""
import base64
import json
import os
import sys


def answer(folder, req):
    """(the number, the bytes) for one request."""
    name = req["name"]
    path = os.path.normpath(os.path.join(folder, name))
    if not path.startswith(os.path.normpath(folder) + os.sep):
        return -1, b""
    op = req["op"]
    if op in ("write", "append"):
        with open(path, "wb" if op == "write" else "ab") as f:
            f.write(base64.b64decode(req["data"]))
        return 0, b""
    size = os.path.getsize(path)
    if op == "size":
        return size, b""
    offset, n = int(req.get("offset") or 0), req.get("n")
    if op == "tail":
        n = int(req["frame"])
        if size < n:
            return -1, b""
        offset = (size // n - 1) * n
    with open(path, "rb") as f:
        f.seek(offset)
        data = f.read() if n is None else f.read(int(n))
    if op == "tail" and len(data) != n:
        return -1, b""
    return len(data), data


def serve(folder, lines, out):
    for line in lines:
        try:
            number, data = answer(folder, json.loads(line))
        except (OSError, ValueError, KeyError, TypeError):
            number, data = -1, b""
        out.write(b"%d\n" % number + data)
        out.flush()


if __name__ == "__main__":
    try:
        serve(sys.argv[1] if len(sys.argv) > 1 else os.environ["S1_WORK"], sys.stdin.buffer, sys.stdout.buffer)
    except (BrokenPipeError, KeyboardInterrupt):
        os._exit(0)
