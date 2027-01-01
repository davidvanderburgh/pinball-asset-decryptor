"""tools/bof_emu/splice.py for the Write (PAD-2730): changing the game program where it lies.

The tool is a file of its own because on Windows, and wherever the program belongs to root, it runs beside the
program in Linux.  Elsewhere the app calls it directly."""

import importlib.util
import json
import os

from . import custom_modes

#: what the tool prints before its first write (splice.STARTED)
STARTED = "Changing the program"


def path():
    return os.path.join(os.path.dirname(custom_modes.tools_dir()), "splice.py")


def write_plan(pieces, old_size, folder):
    """*pieces* (``pck_directory.plan_rewrite``) as the tool's two files in *folder*: ``(plan, blob)``."""
    plan, blob = os.path.join(folder, "plan.json"), os.path.join(folder, "new.bin")
    rows, at = [], 0
    with open(blob, "wb") as out:
        for piece in pieces:
            if piece[0] == "data":
                out.write(piece[1])
                rows.append(["data", at, len(piece[1])])
                at += len(piece[1])
            else:
                rows.append(list(piece))
    with open(plan, "w", encoding="utf-8") as f:
        json.dump({"old_size": old_size, "pieces": rows}, f)
    return plan, blob


def tool():
    spec = importlib.util.spec_from_file_location("pad_bof_splice", path())
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def apply(program, plan, blob, say, cancelled):
    """The tool's work in this process."""
    with open(plan, encoding="utf-8") as f:
        todo = json.load(f)
    return tool().apply(program, todo["pieces"], blob, todo["old_size"], say=say, cancelled=cancelled)
