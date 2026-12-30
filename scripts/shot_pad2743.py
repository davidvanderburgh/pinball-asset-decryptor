"""PAD-2743 proof shots: the Ball blocks of the Blocks palette, and a mode with a full ball save.

    python scripts/shot_pad2743.py <repo to run> <out dir> --prefix before|after

As shot_pad2682.py (whose server and scratch project it uses), on Godzilla LE 1.17:
  <prefix>_ball-save-block.png  the palette on Ball save, beside the mode
  <prefix>_ball-save-mode.png   the mode full screen: a ball save, a stop, When a ball is saved (before: seconds alone)
PAD2743_ERA / _NAME / _VERSION / _CARD pick another Stern game.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _k, _d in (("CARD", r"C:\cards\godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw"), ("ERA", "spike2"),
               ("NAME", "Godzilla"), ("VERSION", "1.17.0")):
    os.environ["PAD2682_" + _k] = os.environ.get("PAD2743_" + _k, _d)
sys.path.insert(0, HERE)
import shot_pad2682 as S  # noqa: E402

FULL = {"op": "ball_save", "seconds": 20, "flash_ms": 3000, "grace_ms": 2000, "launch": "manual", "again": "restart",
        "max_saves": 2, "insert": ""}


def program(new):
    save = [FULL] if new else [{"op": "ball_save", "seconds": 20}]
    out = [{"hat": {"kind": "any_shot", "when": "idle"}, "do": [{"op": "start_mode"}]},
           {"hat": {"kind": "mode_start"}, "do": save}]
    if new:
        out += [{"hat": {"kind": "ball_saved"}, "do": [{"op": "score", "points": S.NUM(1000000)}]},
                {"hat": {"kind": "seconds_left", "seconds": 10}, "do": [
                    {"op": "if", "cond": {"k": "ball_save_on"}, "then": [{"op": "ball_save_stop"}], "else": []}]}]
    return {"name": "MONSTER RUSH", "seconds": 30, "scripts": out}


def main():
    hover = S._hover_palette
    S.program = program
    S._hover_palette = lambda page, _label: hover(page, os.environ.get("PAD2743_HOVER", "Ball save"))
    S.main()
    out = os.path.abspath(sys.argv[2])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    for a, b in (("mechanisms", "ball-save-block"), ("mode", "ball-save-mode")):
        os.replace(os.path.join(out, "%s_%s.png" % (prefix, a)), os.path.join(out, "%s_%s.png" % (prefix, b)))


if __name__ == "__main__":
    main()
