"""PAD-2157 proof: the app's own Barrels of Fun Write on a real .fun, headless.  python build.py lab|dune on|off"""
import os, sys, time
WT = r'C:\Users\david\Documents\development\pad-triage\work\tickets\PAD-2157'
sys.path.insert(0, WT)
from pinball_decryptor.core import card_extras, remote_send_jjp, runtime  # noqa: E402
print("runtime", runtime.status(refresh=True), runtime.wsl_distro())
from pinball_decryptor.plugins.bof.manufacturer import _WriteWrapper  # noqa: E402
game, which = sys.argv[1], sys.argv[2]
FUN = r'D:\Pinball\images\BoF\%s.fun' % game
PROJ = r'C:\tmp\PAD-2157\bof\proj-%s' % game
OUT = r'C:\tmp\PAD-2157\bof\out\%s\%s.fun' % (which, game)
os.makedirs(PROJ, exist_ok=True); os.makedirs(os.path.dirname(OUT), exist_ok=True)
t0 = time.time(); result = {}
log = lambda msg, level='info': print('[%5.0fs %s] %s' % (time.time() - t0, level, msg), flush=True)
pub = open(r'C:\tmp\PAD-2157\client_key.pub', encoding='ascii').read().strip()
card_extras.save(PROJ, which == 'on', pub if which == 'on' else '')
_WriteWrapper(FUN, PROJ, OUT, log, lambda *a: None, lambda *a: None, lambda ok, s: result.update(ok=ok, s=s)).run()
print('RESULT', result)
rec = remote_send_jjp.read_set(OUT)
print('send record', None if rec is None else dict(maker=rec['maker'], game=rec['game'],
      files=[(f['path'], f.get('owner'), f.get('mode')) for f in rec['files']], remote=rec['remote'].get('enabled')))
