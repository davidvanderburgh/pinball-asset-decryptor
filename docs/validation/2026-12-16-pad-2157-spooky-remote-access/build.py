"""PAD-2157 proof: the app's own Spooky Extract and Write on the real Scooby-Doo update, headless.

python build.py extract        the project: the update unpacked by the Extract pipeline (its Unity asset export, which
                               takes long and changes nothing a Send moves, left out)
python build.py on|off         the Write with Remote access on (this proof's throwaway key) or off; on also changes
                               one lightshow, so the Send has a file to move
"""
import os, sys, time
WT = r'C:\Users\david\Documents\development\pad-triage\work\tickets\PAD-2157'
sys.path.insert(0, WT)
from pinball_decryptor.core import card_extras, remote_send_jjp  # noqa: E402
from pinball_decryptor.plugins.spooky import pipeline  # noqa: E402

SRC = r'D:\Pinball\images\Spooky\v2025.12.01.09.scooby'
PROJ = r'C:\tmp\PAD-2157\spk\proj-scooby'
SHOW = os.environ.get('PAD_SHOW', '')            # the lightshow the on build changes (rel. to the project)
which = sys.argv[1]
t0 = time.time(); result = {}
log = lambda msg, level='info': print('[%5.0fs %s] %s' % (time.time() - t0, level, msg), flush=True)
nop = lambda *a, **k: None
if which == 'extract':
    pipeline.ExtractPipeline._extract_unity_assets_from_output = lambda self, *a, **k: None
    pipeline.ExtractPipeline(SRC, PROJ, log, nop, nop, lambda ok, s: result.update(ok=ok, s=s)).run()
    print('RESULT', result)
    sys.exit(0)
OUT = r'C:\tmp\PAD-2157\spk\out\%s\v2025.12.01.09.scooby' % which
os.makedirs(os.path.dirname(OUT), exist_ok=True)
pub = open(r'C:\tmp\PAD-2157\client_key.pub', encoding='ascii').read().strip()
card_extras.save(PROJ, which == 'on', pub if which == 'on' else '')
if SHOW:
    path = os.path.join(PROJ, SHOW)
    with open(path, 'rb') as f:
        data = f.read()
    mark = b'\n'
    if which == 'on' and not data.endswith(mark + mark):
        with open(path, 'ab') as f:
            f.write(mark)
pipeline.WritePipeline(SRC, PROJ, OUT, log, nop, nop, lambda ok, s: result.update(ok=ok, s=s)).run()
print('RESULT', result)
rec = remote_send_jjp.read_set(OUT)
print('send record', None if rec is None else dict(maker=rec['maker'], game=rec['game'], identity=rec.get('identity'),
      files=[(f['path'], f.get('owner'), oct(f.get('mode') or 0), f.get('size')) for f in rec['files']],
      remote=rec['remote'].get('enabled')))
