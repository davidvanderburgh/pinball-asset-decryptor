"""PAD-2177 round 5: the Emulate tab's override set (spike3_write.write_overrides) for a project that adds a species.

  python override_set.py <assets dir made by owner_species.py> <out dir>

Records the real LE 0.88 card as the project's source, puts Shinx (403) in the Lake through the Encounters
page's save, and stages the set. Rig: run.sh with PCK=<out>/files/games.patch/w0 DEXFILES=<out>/files
MODESO=<out>/mode.so NAMES=1: picklog logs dex 403 -> 'Shinx' from the program's own species map."""
WT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, WT)
CARD = r"D:/Pinball/images/Stern/spike3/pokemon_le-0_88_0_spike3.Release.64G.sdcard-secure.raw"
assets = os.path.abspath(sys.argv[1]); out = os.path.abspath(sys.argv[2])
from pinball_decryptor.core import extract_source
from pinball_decryptor.plugins.stern import pokemon_dex as P, spike3_write as W
extract_source.write_extract_source(assets, CARD)
d = P.card_dex(CARD, assets)
print("new species from godot:", {x: d.name(x) for x in d.new})
pools = P.current(assets, d)
pools[0] = [(403, 200)] + list(pools[0])
P.save(assets, pools, d)
print("staged new:", [s.name for s in P.load_new(assets)])
def log(m, lvl="info"): print("[%s] %s" % (lvl, m), flush=True)
r = W.write_overrides(CARD, assets, out, log=log)
print("RESULT", json.dumps({k: (v if not isinstance(v, tuple) else list(v)) for k, v in r.items()}, default=str))
