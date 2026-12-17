"""PAD-2177 rig program: the edited pools plus Ivysaur (the game can't catch it) heavy in the Forest; dex.cfg beside it.
Phase 3 (`mkdex.py new [pokemon_data.txt]`): Articuno instead, a species the program has no record of, from the game's
own Godot species data (data/pokemon_data.txt out of the card's main.pck; every row there is taken to have a picture,
as the six legendaries in stock 0.88 do).
`mkdex.py owner <assets dir>`: Shinx, from the Godot project owner_species.py made in <assets dir>.
`mkdex.py big <pools.csv>`: round 2, pools past the game's 242 rows (the program keeps its own; dex.cfg moves them)."""
import sys, os
H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, r"C:\Users\david\Documents\development\pad-triage\work\tickets\PAD-2177")
from pinball_decryptor.plugins.stern import pokemon_dex as P
from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
raw = open(r"C:/tmp/PAD-2177/progs/pokemon_le-0.88.game", "rb").read()
d = P.Dex(raw)
text = open(r"C:/tmp/PAD-2177/edit.csv", encoding="utf-8").read().rstrip("\n")
if sys.argv[1:2] == ["big"]:
    text = open(sys.argv[2], encoding="utf-8").read().rstrip("\n")
elif sys.argv[1:2] == ["new"]:
    gd = open(sys.argv[2] if len(sys.argv) > 2 else r"C:/tmp/PAD-2177/data_pokemon_data.txt", encoding="utf-8").read()
    import csv, io
    pics = {int(r["number"]) for r in csv.DictReader(io.StringIO(gd)) if r["number"].strip().isdigit()}
    d.add_species(P.godot_species(gd, pics, d.species))
    text += "\nForest,Articuno,2000\n"
elif sys.argv[1:2] == ["owner"]:
    # an owner's own species: the Godot project owner_species.py made (a new row and pictures: Shinx), read the app's way
    d.add_species(P.godot_species(*P.project_godot(sys.argv[2]), d.species))
    text += "\nForest,Shinx,2000\n"
else:
    text += "\nForest,Ivysaur,900\n"
pools = d.parse_pools(text)
d.check(pools)
print("made catchable:", d.made_catchable(pools), "added:", d.new_needed(pools))
cfg = d.dex_cfg(pools)
print(cfg)
os.makedirs(os.path.join(H, "dexfiles"), exist_ok=True)
open(os.path.join(H, "dexfiles", "dex.cfg"), "w", newline="\n").write(cfg)
out = AdjustmentTable(d.patched(pools), wide_ok=True).patched_bytes(
    {"AD_RULE_AREA_DISCOVER_NUM_SWITCHES_TO_QUALIFY": 3, "AD_FREE_PLAY": 1, "AD_RULE_AREA_DISCOVER_TIMER": 60,
     "AD_MODE_AREA_CATCH_TIMER": 30, "AD_POKEBALL_MECH_DISABLED": 1, "AD_POKEBALL_TRAP_DOOR_DISABLED": 1},
    {"AD_RULE_AREA_DISCOVER_NUM_SWITCHES_TO_QUALIFY": (1, 300)})
open(os.path.join(H, "game_dex"), "wb").write(out)
print("game_dex", len(out))
