"""PAD-1738: the screen texts each version of the code sends, for the glass shots."""
import importlib, os, sys
out = r'C:\tmp\PAD-1738\screens'
GB, MB = 1 << 30, 1 << 20

def load(root):
    for k in [k for k in sys.modules if k.startswith('pinball_decryptor')]:
        del sys.modules[k]
    sys.path.insert(0, root)
    m = importlib.import_module('pinball_decryptor.core.remote_send')
    sys.path.pop(0)
    return m

class Fake:
    pass

# before: main
R = load(r'C:\tmp\PAD-1738\main')
f = Fake()
for name, what, pct in (('receiving', 'RECEIVING', 18), ('receiving_page2', 'RECEIVING', 18), ('checking', 'CHECKING', 0)):
    f._screen = {"pct": pct, "what": what, "tick": 0, "last": 0.0}
    open(os.path.join(out, 'before_%s.txt' % name), 'w').write(R.SshMachine._screen_line(f))
# after: this branch, a 23 GB Send 18 minutes in at ~4 MB/s over 5 GHz Wi-Fi (David's Godzilla multiboot Send)
R = load(r'C:\Users\david\Documents\development\pad-triage\work\tickets\PAD-1738')
t = [0.0]
pace = R.SendPace(clock=lambda: t[0])
done = 0
for s in range(18 * 60):
    pace.add(done, 23 * GB, 'RECEIVING'); t[0] += 1; done += 4 * MB
pace.add(done, 23 * GB, 'RECEIVING')
link = R.parse_link(open(r'C:\tmp\PAD-1738\probe_proof.txt').read().split('== wired')[0])
st = {"pct": int(done * 100 / (23 * GB)), "what": "RECEIVING", "tick": 0, "done": done, "total": 23 * GB,
      "pace": pace, "t0": 0.0, "link": link}
open(os.path.join(out, 'after_receiving.txt'), 'w').write(R.send_screen(st, now=t[0]))
st["tick"] = 2
open(os.path.join(out, 'after_receiving_page2.txt'), 'w').write(R.send_screen(st, now=t[0]))
st = {"pct": 0, "what": "CHECKING", "tick": 0, "t0": 0.0, "link": link}
open(os.path.join(out, 'after_checking.txt'), 'w').write(R.send_screen(st, now=250.0))
for n in sorted(os.listdir(out)):
    s = open(os.path.join(out, n)).read()
    print(n, ' | '.join(s[i:i + 16] for i in range(0, 64, 16)))
