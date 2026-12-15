"""PAD-2111 stand-in kit: from the real stock card's game_monitor (argv[2]) make, with the app's own code, the
script a card build writes now (new) and the one it wrote before PAD-2111 (old); and the app's restart script."""
import sys
sys.path.insert(0, sys.argv[1])
from pinball_decryptor.core import remote_buttons as B, remote_send as RS
stock = open(sys.argv[2], encoding='utf-8').read()
out = sys.argv[3]
new = B.monitor_text(stock, False, bluetooth=True)
old = new.replace('\n'.join(B.BT_HOOK_LINES), '\n'.join(B.PRE2111_BT_HOOK_LINES))
assert new != old and B.has_block(old, B.BT_HOOK_LINES) and B.monitor_text(old, False, bluetooth=True) == new
open(out + '/gm_new', 'w', newline='').write(new)
open(out + '/gm_old', 'w', newline='').write(old)
open(out + '/restart.sh', 'w', newline='').write(RS.RESTART_SCRIPT)
print('prep ok: block lines old %d new %d' % (len(B.PRE2111_BT_HOOK_LINES), len(B.BT_HOOK_LINES)))
