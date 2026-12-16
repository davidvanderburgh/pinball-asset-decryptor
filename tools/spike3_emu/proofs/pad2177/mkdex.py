"""PAD-2177 phase 2 rig program: the edited pools plus Ivysaur (the game can't catch it) heavy in the Forest; dex.cfg beside it."""
import sys, os
H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, r"C:\Users\david\Documents\development\pad-triage\work\tickets\PAD-2177")
from pinball_decryptor.plugins.stern import pokemon_dex as P
from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
raw = open(r"C:/tmp/PAD-2177/progs/pokemon_le-0.88.game", "rb").read()
d = P.Dex(raw)
text = open(r"C:/tmp/PAD-2177/edit.csv", encoding="utf-8").read().rstrip("\n") + "\nForest,Ivysaur,900\n"
pools = d.parse_pools(text)
d.check(pools)
print("made catchable:", d.made_catchable(pools))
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
