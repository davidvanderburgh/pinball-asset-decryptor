"""realwrite.py <short> <image> <on|off|stock> <out img> [update]: a real Write through the app's own pipeline, read back, and the
game partition dumped to <out img>.part"""
import hashlib, os, sys, time
sys.path.insert(0, os.getcwd())
from pathlib import Path
from pinball_decryptor.core import card_extras, checksums, ssh_cgc, remote_send_jjp
from pinball_decryptor.plugins.cgc import pipeline as P, score_feed
from pinball_decryptor.plugins.cgc.games import GAME_DB
from pinball_decryptor.plugins.stern import score_feed as SF
short, img, mode, out = sys.argv[1:5]
key = {v: k for k, v in score_feed.SHORT.items()}[short]
art = Path(__file__).resolve().parent.parent
proj = art / 'build' / ('proj_' + short + os.environ.get('PROJ', '')); data = proj / GAME_DB[key]['data_dir']
data.mkdir(parents=True, exist_ok=True)
(proj / checksums.CHECKSUMS_FILE).write_text('%s/none.bin\t%s\n' % (GAME_DB[key]['data_dir'], '0' * 32))
if mode != 'stock':
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization as S
    pub = Ed25519PrivateKey.generate().public_key().public_bytes(S.Encoding.OpenSSH, S.PublicFormat.OpenSSH).decode()
    card_extras.save(str(proj), mode == 'on', pub + ' throwaway-test-key')
    SF.save(str(proj), mode == 'on', 'http://10.0.2.2:18799/score')
print('title', score_feed.project_title(str(proj)), 'wanted', score_feed.wanted(str(proj)))
res = []; t = time.time()
P.WritePipeline(img, str(proj), out, lambda m, *a: print('  ', m), lambda *a: None, lambda *a: None,
                lambda ok, msg: res.append((ok, msg)), update=None if 'update' in sys.argv else False).run()
print('WRITE', res and res[0][0], '%.0f s' % (time.time() - t)); 
if not res or not res[0][0]:
    print(res); sys.exit(1)
info = ssh_cgc.read_image(out); info['public_keys'] = len((info['public_keys'] or '').splitlines()); print('READ BACK', info)
folder = remote_send_jjp.set_dir(out)
print('record', os.path.isdir(folder) and len(os.listdir(folder)))
with open(out, 'rb') as f:
    r, root = ssh_cgc._game_partition(f, out)
    print('root', root)
    src = next(v for v in vars(r).values() if hasattr(v, 'read'))
    base = getattr(r, 'base', None) or getattr(r, '_base', None) or getattr(r, 'offset', None) or 0
    print('reader', {k: (v if isinstance(v, int) else type(v).__name__) for k, v in vars(r).items()})
