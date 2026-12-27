"""PAD-2489: captions on a pinHeck game in tools/pinheck_emu, muted and hidden:
    python scripts/proof_pad2489_pinheck.py <port> <stock update.zip> <out dir> [on|off] [--modes DIR] [--at 27:sw20 ...]
Words for every sound of the card (its name in them, so what is shown can be checked against what is played), written
into the update by the app's own builder with no custom mode (or DIR's); then a game, its text packets and frames."""
import argparse
import io
import os
import re
import shutil
import sys
import wave
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools", "spooky_emu", "modes"), os.path.join(ROOT, "tools", "spooky_emu", "modes", "pinheck")]
import mkspkmodes as M      # noqa: E402
import prove                # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("port")
ap.add_argument("stock")
ap.add_argument("out")
ap.add_argument("state", nargs="?", default="on")
ap.add_argument("--modes")
ap.add_argument("--at", action="append", default=[])
ap.add_argument("--timed", action="store_true")    # PAD-2578: a time for each word, and frames enough for a film
ap.add_argument("--seconds", type=float, default=60)
a = ap.parse_args()
d = os.path.join(a.out, a.state, "modes")
shutil.rmtree(os.path.dirname(d), ignore_errors=True)
shutil.copytree(a.modes, d) if a.modes else os.makedirs(d)
port = M.load_port(a.port)
rows = []
with zipfile.ZipFile(a.stock) as z:
    for n in z.namelist():
        m = re.search(r"_f(.)/(\1..)\.wav$", n, re.I)
        if not m:
            continue
        try:
            with wave.open(io.BytesIO(z.read(n))) as w:
                ms = 1000 * w.getnframes() // w.getframerate()
        except Exception:
            ms = 3000
        words = "These are the words of callout %s" % m.group(2).upper()
        words += ", and a long one has a second page to read" if ms > 2500 else ""
        due = "".join(",%d" % (ms * (0.05 + 0.8 * i / len(words.split()))) for i in range(len(words.split()))) if a.timed else ""
        rows.append("%s\t%d%s\t%s" % (n.lower(), ms, due, words))
with open(os.path.join(d, "title.cfg"), "a", encoding="utf-8", newline="\n") as f:
    f.write("captions = %s\n" % a.state)
with open(os.path.join(d, "captions.cfg"), "w", encoding="utf-8", newline="\n") as f:
    f.write("\n".join(sorted(rows)) + "\n")
update = os.path.join(a.out, a.state, os.path.basename(a.stock))
M.build_prg_zip(a.stock, d, update, port, log=lambda *_: None)
from tools.pinheck_emu.machine import unpack        # noqa: E402
prg, card = unpack(update, os.path.join(a.out, a.state, "card"))
at = [(float(x.split(":")[0]), x.split(":")[1]) for x in a.at]
nv = os.path.join(a.out, a.state, "nvram")
os.makedirs(nv)
prove.run(open(prg, "rb").read(), card, 14, [], None, (), nv, os.path.basename(prg))     # the first boot asks for a restart
r = prove.run(open(prg, "rb").read(), card, a.seconds, at, os.path.join(a.out, a.state, "frames"),
              [x / 10 for x in range(200, int(a.seconds * 10))] if a.timed else [x / 2 for x in range(20, int(a.seconds * 2))], nv, os.path.basename(prg))
for t, k, w in sorted([(t, "     ", w) for t, w in r["events"]] + [(t, "[pad]", w) for t, w in r["log"]] +
                      [(t, " pkt ", w) for t, w in r["packets"]], key=lambda e: e[0]):
    print("%8.3f %s %s" % (t, k, w))
shown = [w[8:] for _t, w in r["log"] if w.startswith("caption ") and w != "caption over"]
played = {w[6:9] for _t, w in r["packets"] if w.startswith("sound ")}
lines = " ".join(re.sub(r"^.*? '|'$", "", w) for _t, w in r["packets"] if w.startswith("text ") and "'" in w)
log = [w for _t, w in r["log"] if w.startswith("caption ")]
over = [w[8:] for w, then in zip(log, log[1:]) if w != "caption over" and then == "caption over"]    # played to the end
bad = [n for n in over if n not in played or n not in lines.replace(" ", "")]
print("%d modes, %d captions (%d callouts), %d played to the end, %d of them not on the display: %s" % (
    len([f for f in os.listdir(d) if f.endswith(".mode")]), len(shown), len(set(shown)), len(over), len(bad), bad[:6]))
ok = not shown and "CALLOUT" not in lines if a.state == "off" else len(set(shown)) >= 3 and not bad
shutil.rmtree(os.path.join(a.out, a.state, "card"), ignore_errors=True)
os.remove(update)
print("PROOF %s" % ("PASS" if ok else "FAIL"))
