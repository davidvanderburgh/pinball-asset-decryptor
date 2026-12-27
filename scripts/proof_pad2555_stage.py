"""PAD-2555 rig proof overlay: two small modes and a live score feed. proof_pad2555_stage.py <port file> <feed port> <out dir>"""
import io, os, re, shutil, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor.plugins.stern import captions  # noqa: E402

port, feed, out = sys.argv[1:4]
os.makedirs(out, exist_ok=True)
shutil.copy(port, os.path.join(out, "game.port"))
captions.write_font(os.path.join(out, "captions.padgfx"))
title = re.sub(r"\.port$", "", os.path.basename(port))


def write(name, text):
    with io.open(os.path.join(out, name), "w", newline="\n") as f:
        f.write(text)


write("scorefeed.cfg", u"feed http://127.0.0.1:%s/scores\ntitle %s\nlive\n" % (feed, title))
for i, name in enumerate(("KAIJU RUSH", "STORM SURGE")):
    write("mode%s.cfg" % (i or ""), u"name %s\ntrigger 0x08000000 9\nseconds 8\nshots 0x70300000\naward 1000000\n"
          u"starts 1 ball\n" % name)
print("ok")
