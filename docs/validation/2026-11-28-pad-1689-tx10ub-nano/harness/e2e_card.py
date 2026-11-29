"""PAD-1685 end-to-end: PAD's own card-build step on a copy of Godzilla Pro 1.16's real rootfs (p2), then test
bits added for the QEMU boot.  Run in WSL (e2fsprogs) from the worktree:

    PAD_PLUGIN_DIR=<store> python3 e2e_card.py <p2 copy> <work dir>
"""
import os
import subprocess
import sys

sys.path.insert(0, '/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-1689')
from pinball_decryptor.core import bluetooth_card as BT, bluetooth_rtl as RTL, card_plugins  # noqa: E402

part, work = sys.argv[1], sys.argv[2]
os.makedirs(work, exist_ok=True)
tag, members = card_plugins.files(BT.PLUGIN, 'armv7')
print('plugin', tag, len(members), 'files')
BT.prepare_rootfs(part, work, True, members, tag)
print('PAD card build step done; Realtek files:', len(RTL.FILES))
for p in sorted(RTL.FILES):
    out = subprocess.run(['debugfs', '-R', 'stat ' + p, part], capture_output=True, text=True).stdout
    mode = next((l.split()[3] for l in out.splitlines() if 'Mode:' in l), '?')
    print('  on card:', p, mode)
