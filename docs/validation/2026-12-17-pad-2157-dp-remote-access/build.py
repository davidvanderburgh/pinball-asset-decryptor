"""PAD-2157 proof: the app's own Dutch Pinball Extract and Write on the real The Big Lebowski 1.15 update, headless.

python build.py extract     the project: the update unpacked by the Extract pipeline
python build.py on|off      the Write with Remote access on (this proof's throwaway key) or off; on also adds a
                            line to a text file of the game's, so the Send has a file to move
"""
import os, sys, time
WT = r'C:\Users\david\Documents\development\pad-triage\work\tickets\PAD-2157'
sys.path.insert(0, WT)
from pinball_decryptor.core import card_extras, remote_send_jjp  # noqa: E402
from pinball_decryptor.plugins.dp import pipeline  # noqa: E402

NAME = 'TBL-v1.15.zip'
SRC = os.path.join(r'D:\Pinball\images\Dutch Pinball', NAME)
PROJ = r'C:\tmp\PAD-2157\dp\proj-tbl'
MARKED = os.environ.get('PAD_MARK', '')     # the project file the proof changes, relative to the project
which = sys.argv[1]
t0 = time.time(); result = {}
log = lambda msg, level='info': print('[%5.0fs %s] %s' % (time.time() - t0, level, msg), flush=True)
nop = lambda *a, **k: None
if which == 'extract':
    pipeline.TblExtractPipeline(SRC, PROJ, log, nop, nop, lambda ok, s: result.update(ok=ok, s=s)).run()
    print('RESULT', result)
    sys.exit(0)
OUT = os.path.join(r'C:\tmp\PAD-2157\dp\out', which, NAME)
os.makedirs(os.path.dirname(OUT), exist_ok=True)
pub = open(r'C:\tmp\PAD-2157\client_key.pub', encoding='ascii').read().strip()
card_extras.save(PROJ, which == 'on', pub if which == 'on' else '')
if MARKED:
    path = os.path.join(PROJ, MARKED)
    mark = b'\n# PAD-2157 proof\n'
    with open(path, 'rb') as f:
        data = f.read()
    if which == 'on' and not data.endswith(mark):
        with open(path, 'ab') as f:
            f.write(mark)
    elif which == 'off' and data.endswith(mark):
        with open(path, 'wb') as f:
            f.write(data[:-len(mark)])
pipeline.TblWritePipeline(SRC, PROJ, OUT, log, nop, nop, lambda ok, s: result.update(ok=ok, s=s)).run()
print('RESULT', result)
rec = remote_send_jjp.read_set(OUT)
print('send record', None if rec is None else dict(maker=rec['maker'], game=rec['game'], identity=rec.get('identity'),
      files=[(f['path'], oct(f.get('mode') or 0), f.get('size')) for f in rec['files']],
      remote=rec['remote'].get('enabled')))
