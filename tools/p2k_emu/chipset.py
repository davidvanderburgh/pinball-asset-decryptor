#!/usr/bin/env python3
"""chipset.py CHIPS DEST - lay a Pinball 2000 machine's chips (a zip or a
folder) out in DEST/<game>/ the way the emulator wants them, with the app's
own reader.  Prints game=<rfm|swe1>; exit 4 when they are not a whole machine.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from pinball_decryptor.plugins.pinball2000 import chips, machine  # noqa: E402


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        print("game=" + machine.lay_out(*argv))
    except chips.ChipError as e:
        print("chipset.py: %s" % e, file=sys.stderr)
        return 4
    except OSError as e:
        print("chipset.py: %s" % e, file=sys.stderr)
        return 5
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
