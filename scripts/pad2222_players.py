"""PAD-2222 rig helper: set a Spike 2 game's count of players, as a second Insider login does (a Start adds nobody
once a mode has the game, PAD-2200, so the proof cannot add player 2 with the button).

python3 pad2222_players.py <slot> <addr> [<value>]   (as root on the rig; prints the byte before and after)

The game runs under qemu-user: a guest address is the host's guest_base + address. guest_base is read from the game
program's own mapping in /proc/<pid>/maps (its first PT_LOAD, the one at file offset 0)."""
import os
import re
import struct
import subprocess
import sys


def game_pid(slot):
    """The slot's game: a qemu-user process whose root (it runs chrooted) or command line is in padslots/<slot>."""
    want = "padslots/%s/" % slot
    found, seen, others = [], [], []
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            exe = os.readlink("/proc/%s/exe" % d)
            root = os.readlink("/proc/%s/root" % d) + "/"
            cmd = open("/proc/%s/cmdline" % d, "rb").read().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        try:
            comm = open("/proc/%s/comm" % d).read().strip()
        except OSError:
            comm = ""
        # The rig's own patterns (guestmem.py, padpath.sh): WSL's binfmt interpreter is arm-binfmt-P, a container's
        # is qemu-arm, and the kernel names the process after the game program.
        if comm == "game" or re.search(r"arm-binfmt|qemu-arm", os.path.basename(exe) + " " + cmd.split(" ")[0]):
            seen.append("%s root=%s %s" % (d, root, cmd[:120]))
            try:                                         # a game in its own root says its slot only in its environment
                mine = b"PAD_SLOT=%s" % slot.encode() in open("/proc/%s/environ" % d, "rb").read().split(b"\0")
            except OSError:
                mine = False
            if want in root or want in cmd or mine:
                found.append((int(d), cmd))
            elif root == "//" or "padslots" not in root:
                others.append((int(d), cmd))
    for pid, cmd in found:                               # the game program, not a side process qemu runs
        if "/game" in cmd or "spike" in cmd.lower():
            return pid
    if found:
        return found[0][0]
    if len(others) == 1:                                 # a slot whose game runs unchrooted: the only game up
        return others[0][0]
    raise SystemExit("no game running on slot %s; qemu processes: %s" % (slot, " | ".join(seen) or "none"))


def first_load_vaddr(path):
    with open(path, "rb") as f:
        h = f.read(52)
        if h[:4] != b"\x7fELF" or h[4] != 1:
            return None
        phoff, = struct.unpack_from("<I", h, 28)
        phentsize, phnum = struct.unpack_from("<HH", h, 42)
        etype, = struct.unpack_from("<H", h, 16)
        if etype != 2:                                   # ET_EXEC: the game program, not a library
            return None
        for i in range(phnum):
            f.seek(phoff + i * phentsize)
            ptype, poff, pvaddr = struct.unpack("<III", f.read(12))
            if ptype == 1 and poff == 0:
                return pvaddr
    return None


def guest_base(pid):
    root = "/proc/%d/root" % pid
    for ln in open("/proc/%d/maps" % pid):
        parts = ln.split()
        if len(parts) < 6 or int(parts[2], 16) != 0 or ".so" in parts[5]:
            continue
        path = parts[5]
        for cand in (root + path, path):
            try:
                v = first_load_vaddr(cand)
            except OSError:
                continue
            if v is not None:
                return int(parts[0].split("-")[0], 16) - (v & ~0xfff), path
    raise SystemExit("the game program's mapping was not found")


def main():
    slot, addr = sys.argv[1], int(sys.argv[2], 0)
    pid = game_pid(slot)
    base, path = guest_base(pid)
    with open("/proc/%d/mem" % pid, "r+b", buffering=0) as m:
        m.seek(base + addr)
        before = m.read(1)[0]
        if len(sys.argv) > 3:
            m.seek(base + addr)
            m.write(bytes([int(sys.argv[3], 0)]))
        m.seek(base + addr)
        after = m.read(1)[0]
    print("players: pid %d %s base 0x%x: 0x%x was %d, now %d" % (pid, path, base, addr, before, after))


if __name__ == "__main__":
    main()
