"""PAD-2157 proof: does PAD's key get into the stand-in now?  The app's own probe and login, netns padc.

    ip netns exec padc env PYTHONPATH=/var/tmp/pad2157-py python3 check.py
"""
import os
import sys

WT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, WT)
from pinball_decryptor.core import pad_ssh_key  # noqa: E402

pad_ssh_key.KEY_DIR = '/var/tmp/pad2157-client/remote_access'      # the throwaway key, never this PC's own
from pinball_decryptor.core import machine_scan, remote_send  # noqa: E402

addr = '192.168.78.50'
hit = machine_scan.probe(addr)
print('probe:', {k: v for k, v in (hit or {}).items() if k != 'host_key'})
try:
    m = remote_send.connect(addr)
    print('login: in as %s, it says %r' % (m.user, m.sh('id -un; cat ~/game/version', check=False, timeout=30)[1].strip()))
    m.close()
except Exception as e:                      # noqa: BLE001 - what PAD gets is the answer
    print('login: refused (%s: %s)' % (type(e).__name__, str(e)[:160]))
