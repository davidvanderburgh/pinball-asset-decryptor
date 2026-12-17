"""PAD-2157 proof: the app's own Pinball Brothers Extract and Write on Queen 2.1G (pbq0210G.upd), headless.

    python build.py on|off

Extracts the update into C:\\tmp\\PAD-2157\\proj (once), changes one sound (Service_Down.ogg: a few bytes appended,
so its sha1 differs), sets the project's remote access (on: the stand-in client's throwaway key; off) and builds
C:\\tmp\\PAD-2157\\out\\<on|off>\\pbq0210G_pad2157.upd with its Send record beside it.
"""
import hashlib
import os
import sys
import time

WT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, WT)
from pinball_decryptor.core import card_extras, remote_send_jjp  # noqa: E402
from pinball_decryptor.plugins.pb.pipeline import ExtractPipeline, WritePipeline  # noqa: E402

UPD = r'D:\Pinball\images\Pinball Brothers\pbq0210G.upd'
PROJ = r'C:\tmp\PAD-2157\proj'
REL = 'game/queen/audio/Audio_Master_Files/Service_Down.ogg'
which = sys.argv[1]
OUT = r'C:\tmp\PAD-2157\out\%s\pbq0210G_pad2157.upd' % which
t0 = time.time()
result = {}


def log(msg, level='info'):
    print('[%5.0fs %s] %s' % (time.time() - t0, level, msg), flush=True)


def done(ok, summary):
    result.update(ok=ok, summary=summary)


def run(p):
    p.run()
    print('RESULT', result, flush=True)
    assert result.get('ok'), result


if not os.path.isfile(os.path.join(PROJ, REL)):
    run(ExtractPipeline(UPD, PROJ, log, lambda *a: None, lambda *a: None, done))
    path = os.path.join(PROJ, *REL.split('/'))
    with open(path, 'rb') as f:
        stock = f.read()
    with open(path, 'ab') as f:
        f.write(b'PAD-2157 SENT OVER THE NETWORK')
    print('stock sha1', hashlib.sha1(stock).hexdigest())
client_pub = open(r'C:\tmp\PAD-2157\client_key.pub', encoding='ascii').read().strip()
card_extras.save(PROJ, which == 'on', client_pub if which == 'on' else '')
print('config', card_extras.configuration(PROJ)['enabled'])
with open(os.path.join(PROJ, *REL.split('/')), 'rb') as f:
    print('changed sha1', hashlib.sha1(f.read()).hexdigest())
os.makedirs(os.path.dirname(OUT), exist_ok=True)
result.clear()
run(WritePipeline(UPD, PROJ, OUT, log, lambda *a: None, lambda *a: None, done))
import tarfile  # noqa: E402
with tarfile.open(OUT, 'r:gz') as t:
    for m in t.getmembers():
        if not m.name.startswith('./game/queen/') or m.name.endswith('Service_Down.ogg'):
            print('member %-60s %o %d/%d %d' % (m.name, m.mode, m.uid, m.gid, m.size))
rec = remote_send_jjp.read_set(OUT)
print('send record', None if rec is None else
      dict(maker=rec['maker'], game=rec['game'], files=[f['path'] for f in rec['files']], identity=rec['identity'],
           remote=rec['remote'].get('enabled')))
