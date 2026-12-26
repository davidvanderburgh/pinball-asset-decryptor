"""PAD-2529: a title's mode folder with room lights and no score feed, as the app writes it, for the emulator proofs.

    python scripts/proof_pad2529_stage.py <maker> <title label> <out dir> [port]     (prints the title's folder)

Two lights: the stand-in (tests/wled_stand_in.py) at 127.0.0.1:<port>, and one that never answers."""
import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor.core import room_lights as RL  # noqa: E402


def main(maker, label, out, port="8529"):
    os.environ["PAD_%s_MODES_DIR" % maker.upper()] = out
    lights = importlib.import_module("pinball_decryptor.plugins.%s.room_lights" % maker)
    why = lights.refusal(label)
    if why:
        sys.exit("refused: " + why)
    rec = RL.default()
    rec["on"], rec["lights"] = True, [RL.new_light("wled", "127.0.0.1:" + port), RL.new_light("wled", "10.255.255.1")]
    lights.save(label, rec)
    for at, _d, names in os.walk(out):
        if "scorefeed.cfg" in names:
            print(at)


if __name__ == "__main__":
    main(*sys.argv[1:])
