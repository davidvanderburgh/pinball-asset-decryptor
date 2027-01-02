"""PAD-2837 screenshots: a JJP install stick that fails a write partway through the copy.

    python scripts/shot_pad2837.py <tag> <outdir> [tree]

Runs shot_pad2694's stand-in stick (a folder; no drive is touched) with one file the stick refuses."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2694 as base  # noqa: E402

FAULT = r'''
import builtins, errno
_open = builtins.open
class Bad:
    def __init__(self, f): self.f, self.n = f, 0
    def write(self, b):
        self.n += 1
        if self.n > 40:
            raise OSError(errno.EIO, "Input/output error")
        return self.f.write(b)
    def __enter__(self): return self
    def __exit__(self, *a): self.f.close()
def bad_open(path, mode="r", *a, **k):
    f = _open(path, mode, *a, **k)
    return Bad(f) if mode == "wb" and str(path).endswith("sda3.aa") else f
builtins.open = bad_open
from pinball_decryptor.webui import host
'''


def main():
    tag, out = sys.argv[1], os.path.abspath(sys.argv[2])
    tree = os.path.abspath(sys.argv[3]) if len(sys.argv) > 3 else os.path.dirname(base.HERE)
    base.WORK = r"C:\tmp\PAD-2837\shots"
    base.LAUNCHER = base.LAUNCHER.replace("%(answered)r", "%(answered)r or True").replace(
        "from pinball_decryptor.webui import host\n", FAULT, 1)
    free = [c for c in "QRSTUVW" if not os.path.exists(c + ":\\")]
    base.shoot(tag, out, tree, "stick-write-fault", False, free[-1] if tag == "before" else free[0])


if __name__ == "__main__":
    main()
