#!/usr/bin/env python3
"""lampbase_map.py - the `data lamp_base` lines of the ports (PAD-2609).

    lampbase_map.py <elf dir> [port ...]    rewrite each port's lines from its own program (<elf dir>/<port name>.elf);
                                            every port with a `data lamp_layers` line when none are named

What they are and how they are found: pinball_decryptor/plugins/stern/lampbase.py.
"""
import os
import re
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
if os.path.isdir(os.path.join(_ROOT, "pinball_decryptor")) and _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from pinball_decryptor.plugins.stern import lampbase, portgen  # noqa: E402

PORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ports")
OURS = re.compile(r"^(#   lamp_base: |data lamp_base|# data lamp_base )")


def rewrite(text, block):
    """*text* with *block* after its `data light_count` line (else its `data lamp_layers` line)"""
    out = [line for line in text.split("\n") if not OURS.match(line)]
    at = max(i for i, line in enumerate(out) if re.match(r"data (light_count|lamp_layers)\s", line)) + 1
    return "\n".join(out[:at] + block + out[at:])


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    names = argv[1:] or sorted(f[:-5] for f in os.listdir(PORTS) if f.endswith(".port"))
    bad = 0
    for name in names:
        path, elf = os.path.join(PORTS, name + ".port"), os.path.join(argv[0], name + ".elf")
        with open(path, encoding="utf-8", newline="") as f:
            text = f.read()
        heads, count = (re.search(r"^data %s\s+(0x[0-9a-fA-F]+)" % n, text, re.M) for n in ("lamp_layers", "light_count"))
        if not heads or not count:
            print("%-30s no lamp layers" % name)
            continue
        if not os.path.exists(elf):
            print("%-30s no program in %s" % (name, argv[0]))
            bad += 1
            continue
        block = lampbase.lines(portgen.Elf(elf), int(heads.group(1), 16), int(count.group(1), 16))
        new = rewrite(text, block)
        if new != text:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(new)
        print("%-30s %s" % (name, " ".join(x.split()[-1] for x in block if x.startswith("data")) or block[0]))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
