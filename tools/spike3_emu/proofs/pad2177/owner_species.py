"""PAD-2177 rig proof, an owner's own species: the way an owner adds one in the Godot project an Extract made
(PAD-2090), then a Write puts it in the card's pack.

  python owner_species.py <main.pck> <assets dir> <out.pck>

Makes <assets dir>/godot_project/ as an Extract would leave it for this purpose (.pad/pack.json, the game's species
data with a new row, Shinx (403), and Shinx's three pictures, made from Bulbasaur's with the colours turned), then
runs the app's own Write planner (spike3_godot.plan_write, an empty baseline so every project file counts as changed
or new) over the copied pack and copies the rebuilt pack to <out.pck>. Only the card reading is stood in: the pack is
read from the file, not from the card's ext4.
Rig: PCK=<out.pck> bash launch3.sh TAG puts the pack in whole beside the program (run.sh's PCK).
Shinx is in neither the program nor the game's species data: the card's mode runtime adds its record, as for a new
species an owner makes."""
import json, os, shutil, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..")))
from pinball_decryptor.plugins.stern import godot_pck as G
from pinball_decryptor.plugins.stern import spike3_godot as SG
from pinball_decryptor.plugins.stern import spike3_extract as SE
from pinball_decryptor.plugins.stern import pokemon_dex as P

src, assets, out = sys.argv[1:4]
CARD = "/pokemon_le/assets/godot/main.pck"
f = open(src, "rb")


def read(off, n):
    f.seek(off)
    return f.read(n)


pack = G.parse(read)
proj = os.path.join(assets, "godot_project")
shutil.rmtree(assets, ignore_errors=True)
os.makedirs(os.path.join(proj, ".pad"))
json.dump({"pack": CARD, "engine": "4.4.1"}, open(os.path.join(proj, ".pad", "pack.json"), "w"))
data = read(pack.by_path[P.GODOT_DATA].offset, pack.by_path[P.GODOT_DATA].size).decode("utf-8")
rows = data.rstrip("\n").split("\n")
assert not any(r.startswith("403,") for r in rows)
rows.append('403,Shinx,Electric,,N/A,1,Small,45,Blank,blue,yellow,TRUE,Flash,'
            '"All of its fur dazzles if danger is sensed.",,TRUE,TRUE,1')
os.makedirs(os.path.join(proj, "data"))
open(os.path.join(proj, *P.GODOT_DATA.split("/")), "w", newline="").write("\n".join(rows))
srcs = G.texture_sources(pack, read)
by_src = {v: k for k, v in srcs.items()}
gfx = "scenes/shared_items/gfx/char_3_up/"
for sub, stock, new in (("left", "001_BULBASAUR_LEFT_3up.png", "403_SHINX_LEFT_3up.png"),
                        ("right", "001_BULBASAUR_right_3up.png", "403_SHINX_right_3up.png"),
                        ("pokedex_tiles", "001_BULBASAUR_LEFT_3up.png", "403_SHINX_LEFT_3up.png")):
    ctex = by_src[gfx + sub + "/" + stock]
    e = pack.by_path[ctex]
    im = G.decode_texture(read(e.offset, e.size)).convert("RGBA")
    r, g, b, a = im.split()
    from PIL import Image
    im = Image.merge("RGBA", (b, r, g, a))        # the colours turned, so it is plainly not Bulbasaur
    os.makedirs(os.path.join(proj, *(gfx + sub).split("/")), exist_ok=True)
    im.save(os.path.join(proj, *(gfx + sub + "/" + new).split("/")))
    print("picture", sub, new, im.size)

SE._node_at = lambda reader, path: path if path == CARD else None
SG.node_reader = lambda reader, node: read
plan = SG.plan_write(assets, None, {}, os.path.join(assets, ".work"),
                     lambda m, lvl="info": print("[%s] %s" % (lvl, m)), fast=True)
(card_path, staged), = plan.jobs
shutil.copyfile(staged, out)
print("rebuilt", card_path, os.path.getsize(out))
