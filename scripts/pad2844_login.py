"""PAD-2844: player 2 logs in to Insider Connected on the rig, as they do by phone before a game.

    python3 <this> <rig root> <player> <username> <seconds>   (in the slot's environment, as root)

Writes, through /proc/<pid>/mem of the slot's own game, what the game's login leaves: the account's id in both of the
player's login tables (saved.cfg's `users` line names them), and a record of the account (its name, its initials) in the
user manager's list. Kept up for <seconds>, as the game empties the tables between games. Spike 2 only.
"""
import os
import re
import struct
import subprocess
import sys
import time

ID = bytes(range(0x51, 0x61))


def slot_game(root):
    """The slot's own game: the one whose /dump is this slot's (each runs in a mount namespace of its own)."""
    for p in subprocess.run(["pgrep", "-x", "game"], capture_output=True, text=True).stdout.split():
        try:
            if os.path.samefile("/proc/%s/root/dump" % p, os.path.join(root, "dump")):
                return int(p)
        except OSError:
            pass


def game_base(pid):
    for ln in open("/proc/%s/maps" % pid):
        w = ln.split()
        if len(w) > 5 and w[2] == "00000000" and os.path.basename(w[5]) == "game":
            return int(w[0].split("-")[0], 16) - 0x8000   # the first segment's link address
    return 0


def main(root, player, username, secs):
    users = None
    for _ in range(60):
        cfg = subprocess.run(["find", root, "-xdev", "-name", "saved.cfg"], capture_output=True, text=True).stdout.split()
        for c in cfg:
            m = re.search(r"^users (\S+) (\S+) (\S+)", open(c).read(), re.M)
            users = users or (m and [int(x, 0) for x in m.groups()])
        pid = slot_game(root)
        if users and pid:
            break
        time.sleep(2)
    if not (users and pid):
        sys.exit("no game on this slot (%s), or its login tables are not in saved.cfg (%s)" % (pid, users))
    mgr, offs = users[0], users[1:]
    so = [ln.split() for ln in open("/proc/%s/maps" % pid) if "mode.so" in ln]
    base = min(int(x[0].split("-")[0], 16) for x in so)
    path = so[0][-1]
    lib = next(p for p in (["/proc/%s/root%s" % (pid, path), root.rstrip("/") + path] + subprocess.run(
        ["find", root, "-name", "mode.so"], capture_output=True, text=True).stdout.split()) if os.path.isfile(p))
    sym = subprocess.run("nm %s | grep -w cap_raw" % lib, shell=True, capture_output=True, text=True).stdout.split()
    up = game_base(pid)                                  # a game address is this much higher in the process
    spare = base - up + int(sym[0], 16) + 0x1F0000            # the last 64 KB of a 2 MB buffer nothing fills that far
    mem = os.open("/proc/%s/mem" % pid, os.O_RDWR)
    rd = lambda a, n: os.pread(mem, n, a + up)                                                              # noqa: E731
    wr = lambda a, b: os.pwrite(mem, b, a + up)                                                             # noqa: E731
    word = lambda a: struct.unpack("<I", rd(a, 4))[0]                                                  # noqa: E731

    def string(at, text):                                 # the old C++ string: length, room, owners, characters
        wr(at, struct.pack("<III", len(text), len(text), 1000) + text.encode() + b"\0")
        return at + 12
    empty, name, ini = string(spare, ""), string(spare + 0x40, username), string(spare + 0x80, username[:3])
    rec, vec = spare + 0x100, spare + 0x400
    body = bytearray(0x200)
    body[:16] = ID
    body[16] = 1
    for o in range(0x30, 0x50, 4):
        body[o:o + 4] = struct.pack("<I", empty)
    body[0x30:0x34] = struct.pack("<I", name)
    body[0x40:0x44] = struct.pack("<I", ini)
    wr(rec, bytes(body))
    print("manager %#x, tables %s, list %#x-%#x, spare %#x" % (mgr, [hex(word(mgr + o)) for o in offs], word(mgr),
                                                               word(mgr + 4), spare), flush=True)
    wr(vec, struct.pack("<I", rec))
    wr(mgr, struct.pack("<III", vec, vec + 4, vec + 4))
    end, n = time.time() + secs, 0
    while time.time() < end and os.path.exists("/proc/%s" % pid):
        for o in offs:
            t = word(mgr + o)
            if 0x10000 <= t < 0xBF000000 and rd(t + 20 * player + 4, 16) != ID:
                wr(t + 20 * player + 4, ID)
                n += 1
        time.sleep(0.25)
    print("planted %d times" % n)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), sys.argv[3], float(sys.argv[4]))
