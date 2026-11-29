"""PAD-1675: padvm_gd.so, libpadvm as a Godot 4.1 GDExtension (padgd.c + the engine and its drawing backend), for the
Godot mode runtime (pad_modes.gd). x86-64 Linux against glibc 2.17, with zig, as core/video_mode/engine/build.py host.

    python tools/spooky_emu/modes/godot/build.py [out]
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
sys.path.insert(0, REPO)
from pinball_decryptor.core.video_mode.engine import build as EB  # noqa: E402

OUT = os.path.join(HERE, "prebuilt", "padvm_gd.so")
GDEXT = """[configuration]
entry_symbol = "padvm_gd_init"
compatibility_minimum = 4.1

[libraries]
linux.x86_64 = "padvm_gd.so"
"""


def build(out=OUT):
    z = EB.zig()
    if not z:
        raise RuntimeError("padvm_gd.so needs zig (pip install ziglang)")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    EB.run(z + ["cc", "--target=x86_64-linux-gnu.2.17"] + EB.CFLAGS + ["-shared", "-fPIC", "-fvisibility=hidden",
           "-I", EB.HERE, "-o", out, os.path.join(EB.HERE, "vm_engine.c"), os.path.join(EB.HERE, "vm_host.c"),
           os.path.join(HERE, "padgd.c"), "-lm", "-lpthread"])
    with open(os.path.join(os.path.dirname(out), "padvm.gdextension"), "w", newline="\n") as f:
        f.write(GDEXT)
    return out


if __name__ == "__main__":
    print(build(sys.argv[1] if len(sys.argv) > 1 else OUT))
