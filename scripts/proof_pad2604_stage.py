"""PAD-2604 rig proof overlay: three small modes that are challenges of their own, taking turns on a weekly board.

    python scripts/proof_pad2604_stage.py <port file> <server port> <out dir>

<out dir>/stage: what Try it installs. <out dir>/board.json and invites.json: the board, for proof_pad2604_server.py."""
import datetime
import io
import json
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor.plugins import mode_boards as MB  # noqa: E402
from pinball_decryptor.plugins.stern import captions  # noqa: E402

LAN = "http://192.168.1.60:%s/"                           # the app refuses the machine's own address; the rig needs it
FIRST_DAY = datetime.date(2026, 12, 28)                     # a Monday: that week has the first mode
port, web, out = sys.argv[1:4]
stage = os.path.join(out, "stage")
os.makedirs(stage, exist_ok=True)
shutil.copy(port, os.path.join(stage, "game.port"))
captions.write_font(os.path.join(stage, "captions.padgfx"))
key = re.sub(r"\.port$", "", os.path.basename(port))


def write(folder, name, text):
    with io.open(os.path.join(folder, name), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


names = ["KAIJU RUSH", "KING'S LAST RANSOM", "STORM SURGE"]
if os.environ.get("WK_SWAP"):        # the short name on the Monday: a start menu's line has room for the winner after it
    names[:2] = names[1::-1]
rows = [MB.mode(s, n, s * 16) for s, n in zip("abc", names)]
board = MB.new_weekly_board("Friday league", rows, LAN % web, FIRST_DAY)
invites = {n: MB.check_invite(MB.invite(board, n)) for n in ("Shop floor", "Mick's Basement Arcade")}
MB.save_board(os.path.join(out, "board.json"), board)
write(out, "invites.json", json.dumps(invites))
settings = MB.join(None, MB.entry(invites["Shop floor"]))
lines = MB.cfg_lines(settings, rows, weekly=True)
write(stage, "scorefeed.cfg", "title %s\n" % key + "".join(ln + "\n" for ln in lines).replace(LAN % web, "http://127.0.0.1:%s/" % web))
with io.open(port, encoding="utf-8") as f:                  # a menu that takes no new ones: in the place of the game's
    own = re.search(r"^site\s+challenge_menu", f.read(), re.M)
for i, m in enumerate(rows):
    write(stage, "mode%s.cfg" % (i or ""), "name %s\ntrigger 0x08000000 9\nseconds 20\nshots 0xffffffff\naward 250000\n"
          "challenge %s\n" % (m["name"], "new" if own else i))
print("ok: %d lines" % len(lines))
