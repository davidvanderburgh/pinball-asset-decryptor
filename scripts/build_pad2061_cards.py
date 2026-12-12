"""PAD-2061 proof cards: Godzilla LE 1.16 written with the game difficulty (and optionally the handicaps), the GAME
DIFFICULTY row starting on a chosen preset so a rig slot with fresh NVRAM boots on it (no menu walk).

    python scripts/build_pad2061_cards.py OUTDIR NAME PRESET [--hand]

PRESET 0..4 (0 Very Easy, 2 Medium, 4 Extra Hard). --hand also ticks the handicaps, the HANDICAP row starting On.
The card's Write log goes to OUTDIR/NAME.log."""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"


def main():
    out_dir, name, preset = os.path.abspath(sys.argv[1]), sys.argv[2], int(sys.argv[3])
    hand = "--hand" in sys.argv
    from pinball_decryptor.plugins.stern import engine as E, handicap as HC
    from pinball_decryptor.plugins.stern.pipeline import SternWritePipeline
    HC.DIFF_DEFAULT = preset + 1                        # the row's first value (from 1): the preset to boot on
    if hand:
        E._HandicapMenu.wanted = lambda self: (self.KEY, HC.MENU_VALUES, (), {"default": 2, "help_text": HC.MENU_HELP,
                                                                              "onoff": True})
    os.makedirs(out_dir, exist_ok=True)
    project = os.path.join(tempfile.mkdtemp(prefix="pad2061-card-"), "project")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD)}, f)
    staged = {"difficulty": {"on": True}}
    if hand:
        staged["handicap"] = {"on": True}
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(staged, f)
    out = os.path.join(out_dir, name + ".raw")
    logs, res = [], {}
    SternWritePipeline(CARD, project, out, lambda m, lvl="info": logs.append((lvl, m)), lambda *a, **k: None,
                       lambda *a, **k: None, lambda ok, msg="": res.update(ok=ok, msg=msg), update=False).run()
    with open(os.path.join(out_dir, name + ".log"), "w", encoding="utf-8") as f:
        f.write("\n".join("%s %s" % (lvl, m) for lvl, m in logs))
    for lvl, m in logs:
        if any(w in m.lower() for w in ("difficulty", "handicap", "error")) or lvl in ("warning", "error"):
            print(lvl, m[:300])
    print("RESULT", res)


if __name__ == "__main__":
    main()
