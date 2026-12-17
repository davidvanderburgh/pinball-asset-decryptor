"""PAD-2157 proof, run by WSL's python: the stand-in client's own throwaway key (never this PC's real one)."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
from pinball_decryptor.core import pad_ssh_key  # noqa: E402
pad_ssh_key.KEY_DIR = '/tmp/pad2157-client/remote_access'
_priv, line = pad_ssh_key.ensure()
os.makedirs('/mnt/c/tmp/PAD-2157', exist_ok=True)
open('/mnt/c/tmp/PAD-2157/client_key.pub', 'w').write(line)
print(line.strip()[:60])
