"""PAD-2055: PAD's own card-build step for the 5 GHz box (wifi_card.prepare_rootfs, start-up + 5 GHz on) on an
ext4 image of a Godzilla Pro 1.16 rootfs that has no Bluetooth plugin Realtek files.  Run in WSL from the worktree:

    python3 card.py <worktree> <image> <work dir>
"""
import os
import sys

sys.path.insert(0, sys.argv[1])
from pinball_decryptor.core import wifi_card as W  # noqa: E402

part, work = sys.argv[2], sys.argv[3]
os.makedirs(work, exist_ok=True)
W.prepare_rootfs(part, work, {'enabled': True, 'band5': True})
with open(part, 'rb') as f:
    info = W.inspect_root(W.Ext4Reader(f, 0, os.path.getsize(part)))
print('PAD card build step done:', info)
