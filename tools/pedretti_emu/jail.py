#!/usr/bin/env python3
"""jail.py <root folder> <uid> <gid> <rig folder> <sound file or nothing> [<sound log>] - become the game: its own root folder, an
ordinary account, and a clean environment.  run_game.sh's namespace starts it (chroot(1) cannot choose the folder to
start in, and the program opens its files relative to it)."""
import os
import sys

root, uid, gid, rig, sound = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], sys.argv[5]
os.chroot(root)
os.chdir("/home/pi/pp")
os.setgroups([])
os.setgid(gid)
os.setuid(uid)
env = {"HOME": "/home/pi", "PATH": "/usr/bin", "LANG": "C", "PED_MARK": rig, "PED_CTL": "/pad/ctl",
       "PED_STATE": "/pad/state", "PED_EVENTS": "/pad/events", "PED_LOG": "/pad/shim.log", "PED_AUDIO": sound, "PAD_SPEED": "/pad/padspeed"}
if len(sys.argv) > 6 and sys.argv[6]:
    env["PED_PLAYLOG"] = sys.argv[6]        # the Sound and video log (PAD-2754)
os.execve("/usr/bin/qemu-aarch64-static",
          ["qemu-aarch64-static", "-E", "LD_LIBRARY_PATH=/lib", "-E", "LD_PRELOAD=/lib/padspeed.so", "./pp"], env)
