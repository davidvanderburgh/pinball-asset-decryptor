"""PAD-2655: the runtime's files for a Spike 3 rig run, handicaps and the live score feed to a server on the rig itself.

    python scripts/proof_pad2655_s3stage.py <game program> <port file> <feed port> <out dir>"""
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor.plugins.stern import handicap as HC, mode_project as MP, score_feed as SF  # noqa: E402

elf_path, port_path, feed, out = sys.argv[1:5]
SF.url_problem = lambda url: ""                             # the app refuses the machine's own address; the rig needs it
os.makedirs(out, exist_ok=True)
elf, port = open(elf_path, "rb").read(), MP.read_port(port_path)
key = os.path.basename(port_path).split("-")[0]
player = SF.port_player(port) if hasattr(SF, "port_player") else 0
files = {"handicap.cfg": HC.cfg_text(elf, key, only=True, port=port),
         "scorefeed.cfg": SF.cfg_text("http://127.0.0.1:%s/scores" % feed, key, elf, True, live=True, player=player)}
for name, text in files.items():
    with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
shutil.copy(port_path, os.path.join(out, "game.port"))
with open(os.path.join(out, "..", key + ".ids.json"), "w", encoding="utf-8") as f:
    json.dump({str(c[1]): c[0] for k in HC.LEVELS for c in HC.levels(elf, key)[k]}, f, indent=1)
print(files["handicap.cfg"][:1500], "\n---\n", files["scorefeed.cfg"][:600])
