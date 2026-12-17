"""PAD-2157 proof: the app's own Spooky Extract and Write on the real Alice Cooper and Rick and Morty updates, headless.

python build.py rm|ac extract     the project: the update decrypted and unpacked by the Extract pipeline (its Unity
                                  asset export, which takes long and changes nothing a Send moves, left out)
python build.py rm|ac on|off      the Write with Remote access on (this proof's throwaway key) or off; on also
                                  adds a line to one text file of the game, so the Send has a file to move
"""
import os, sys, time
WT = r'C:\Users\david\Documents\development\pad-triage\work\tickets\PAD-2157'
sys.path.insert(0, WT)
from pinball_decryptor.core import card_extras, remote_send_jjp  # noqa: E402
from pinball_decryptor.plugins.spooky import pipeline  # noqa: E402

TITLES = {'rm': ('rm-gamecode-20220902.pkg', 'new_events.txt'),
          'ac': ('ac-gamecode.pkg', 'WHATSNEW.txt')}
title, which = sys.argv[1], sys.argv[2]
name, text = TITLES[title]
SRC = os.path.join(r'D:\Pinball\images\Spooky', name)
PROJ = r'C:\tmp\PAD-2157\proc\proj-' + title
t0 = time.time(); result = {}
log = lambda msg, level='info': print('[%5.0fs %s] %s' % (time.time() - t0, level, msg), flush=True)
nop = lambda *a, **k: None
if which == 'extract':
    pipeline.ExtractPipeline._extract_unity_assets_from_output = lambda self, *a, **k: None
    pipeline.ExtractPipeline(SRC, PROJ, log, nop, nop, lambda ok, s: result.update(ok=ok, s=s)).run()
    print('RESULT', result)
    sys.exit(0)
OUT = os.path.join(r'C:\tmp\PAD-2157\proc\out', which, name)
os.makedirs(os.path.dirname(OUT), exist_ok=True)
pub = open(r'C:\tmp\PAD-2157\client_key.pub', encoding='ascii').read().strip()
card_extras.save(PROJ, which == 'on', pub if which == 'on' else '')
assets = os.path.join(PROJ, 'assets') if os.path.isdir(os.path.join(PROJ, 'assets', 'config')) else PROJ
path = None
for root, _dirs, files in os.walk(PROJ):
    if text in files:
        path = os.path.join(root, text)
        break
mark = b'\nPAD-2157 proof\n'
with open(path, 'rb') as f:
    data = f.read()
if which == 'on' and not data.endswith(mark):
    with open(path, 'ab') as f:
        f.write(mark)
elif which == 'off' and data.endswith(mark):
    with open(path, 'wb') as f:
        f.write(data[:-len(mark)])
pipeline.WritePipeline(SRC, PROJ, OUT, log, nop, nop, lambda ok, s: result.update(ok=ok, s=s)).run()
print('RESULT', result)
rec = remote_send_jjp.read_set(OUT)
print('send record', None if rec is None else dict(maker=rec['maker'], game=rec['game'], identity=rec.get('identity'),
      files=[(f['path'], oct(f.get('mode') or 0), f.get('size')) for f in rec['files']],
      remote=rec['remote'].get('enabled')))
