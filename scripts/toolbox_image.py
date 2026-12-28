"""The ready-made container images a Mac downloads (PAD-2460): what each is
called and what it is built from.

    python scripts/toolbox_image.py names
    python scripts/toolbox_image.py ref pad-toolbox          # where it is published
    python scripts/toolbox_image.py context pad-toolbox DIR  # its build context

The names come from the code that downloads them (multiboot_docker.py,
padbox.sh, spkbox.sh, rigbox.sh), so .github/workflows/toolbox.yml never repeats one.
scripts/publish_toolbox.sh does the building.
"""
import os
import shutil
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from pinball_decryptor.webui import multiboot_docker as D  # noqa: E402

#: the emulator containers: image name -> its docker folder.  Each script tags
#: its image by a checksum of these two files, then its EXTRA ones in this order.
BOXES = {
    "pad-spike2-emu": "tools/spike2_emu/docker",
    "pad-spooky-emu": "tools/spooky_emu/docker",
    "pad-rigs-emu": "tools/rigbox",
}
BOX_FILES = ("Dockerfile", "entrypoint.sh")
#: what an image is built from beyond those (rigbox.sh's BOX_SRC)
EXTRA = {
    "pad-rigs-emu": tuple("tools/spike1_emu/" + f for f in (
        "prereqs.sh", "build_qemu.sh", "patch_qemu.py", "patch_qemu_exec.py", "s1hwshim.c")),
}
NAMES = (D.REMOTE_NAME,) + tuple(BOXES)


def cksum(data):
    """POSIX ``cksum``'s CRC, which padbox.sh and spkbox.sh tag with."""
    crc, n = 0, len(data)
    while n:
        data += bytes([n & 0xFF])
        n >>= 8
    for byte in data:
        crc ^= byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ (0x04C11DB7 if crc & 0x80000000 else 0)) & 0xFFFFFFFF
    return crc ^ 0xFFFFFFFF


def sources(name):
    """Every file the emulator container *name* is built from, in order."""
    return ([os.path.join(REPO, BOXES[name], f) for f in BOX_FILES]
            + [os.path.join(REPO, f) for f in EXTRA.get(name, ())])


def ref(name):
    if name == D.REMOTE_NAME:
        return D.remote_image()
    data = b""
    for path in sources(name):
        with open(path, "rb") as fh:
            data += fh.read()
    registry = os.environ.get("PAD_TOOLBOX_REGISTRY") or D.REGISTRY
    return "%s/%s:c%d" % (registry, name, cksum(data))


def context(name, out):
    os.makedirs(out, exist_ok=True)
    if name == D.REMOTE_NAME:
        with open(os.path.join(out, "Dockerfile"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(D.DOCKERFILE)
        return
    for path in sources(name):
        shutil.copyfile(path, os.path.join(out, os.path.basename(path)))


def main(argv):
    if argv == ["names"]:
        print("\n".join(NAMES))
    elif len(argv) == 2 and argv[0] == "ref" and argv[1] in NAMES:
        print(ref(argv[1]))
    elif len(argv) == 3 and argv[0] == "context" and argv[1] in NAMES:
        context(argv[1], argv[2])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
