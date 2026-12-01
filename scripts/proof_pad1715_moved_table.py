"""PAD-1715 desk proof: the game's own resolver (get_asset_descriptor, run in the emulator)
resolves every cat-0 sound id to the same descriptor with image.bin's fragment table moved."""
import os, sys, struct
WT = r"C:\Users\david\Documents\development\pad-triage\work\tickets\PAD-1715"
sys.path.insert(0, WT)
from pinball_decryptor.plugins.stern import bank_build as BB
from pinball_decryptor.plugins.stern.spike2 import soundbank as SB
from pinball_decryptor.plugins.stern.spike2.emulator import Spike2Emu
from pinball_decryptor.plugins.stern.spike2 import sfx_names as SN
D = r"C:\tmp\PAD-1715\gzres"
GAME, STOCK, MOVED = (os.path.join(D, n) for n in ("game", "image.bin", "moved.bin"))

def table(path):
    emu = Spike2Emu(GAME, path); emu.boot()
    try:
        res, out = SN._find_resolver(emu)
        nfrag = struct.unpack_from("<I", open(path, "rb").read(0x100), SB.HDR_FRAGMENTS)[0]
        got = {}
        for sid in range(nfrag):
            r = SN.resolve_descriptor(emu, res, out, sid)
            got[sid] = None if r is None else (r[0], r[2])
        return got
    finally:
        emu.close()

if __name__ == "__main__":
    w = BB.image_header_writes(MOVED, list(range(1, 46)))
    with open(MOVED, "r+b") as f:
        for o, d in sorted(w.items()):
            f.seek(o); f.write(d)
    h = open(MOVED, "rb").read(0x200)
    print("moved:", SB.table_moved(h), "table at", hex(struct.unpack_from("<I", h, 0x28)[0]),
          "names", SB.category_slots(h)[0])
    a, b = table(STOCK), table(MOVED)
    ok = sum(1 for s in a if a[s] is not None)
    same = sum(1 for s in a if a[s] == b[s])
    print("sids", len(a), "resolved stock", ok, "same with moved table", same,
          "differ", [s for s in a if a[s] != b[s]][:10])
