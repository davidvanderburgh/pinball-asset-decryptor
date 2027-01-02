"""PAD-2840 screenshots: a JJP install stick that macOS never lets go of.

    python scripts/shot_pad2840.py <tag> <outdir> [tree]

Runs shot_pad2694's stand-in stick (a folder; no drive is touched) with the Mac's format step and a diskutil that
always answers as the reporter's did."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2694 as base  # noqa: E402

FAULT = r'''
HELD = ("Started erase on disk5\nUnmounting disk\nThe volume on disk5 couldn't be unmounted because it is in use by "
        "process 424 (loginwindow)\nError: -69888: Couldn't unmount disk")
usbstick._run_cmd = lambda args, **k: (1, HELD)
usbstick.macos_force_unmount = lambda dev: (False, "Forced unmount of disk5 failed")
usbstick.format_stick_windows = lambda dev, log, tool=None: usbstick.format_stick_macos("/dev/disk5", log)
from pinball_decryptor.webui import host
'''


def main():
    tag, out = sys.argv[1], os.path.abspath(sys.argv[2])
    tree = os.path.abspath(sys.argv[3]) if len(sys.argv) > 3 else os.path.dirname(base.HERE)
    base.WORK = r"C:\tmp\PAD-2840\shots"
    base.LAUNCHER = base.LAUNCHER.replace("from pinball_decryptor.webui import host\n", FAULT, 1)
    free = [c for c in "QRSTUVW" if not os.path.exists(c + ":\\")]
    base.shoot(tag, out, tree, "stick-in-use", False, free[-1] if tag == "before" else free[0])


if __name__ == "__main__":
    main()
