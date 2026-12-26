"""PAD-2470 emulator proof, first half: a card with PLAY TIMES ticked, written by the app's own code.

    python scripts/proof_pad2470_card.py <out> <card image> <open> <close>

A fresh project of the card with the Play Times row ticked (<open> to <close>, PIN 2580) and nothing else changed, Written
by engine.write_image to <out>/card.raw. Boot that card on a rig (PAD_CARD, without PAD_MODE_SO) to walk the operator
menu. Saved in <out>: write.log. The card is 8 GB: delete it afterwards."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    out, source = os.path.abspath(sys.argv[1]), sys.argv[2]
    from pinball_decryptor.core import play_times as PT
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import engine, service_menu as SM
    project = os.path.join(out, "proj")
    os.makedirs(project, exist_ok=True)
    write_extract_source(project, source)
    SM.save(project, {"home": [], "machine": [SM.PLAY_KEY], "pages": [], "on": [SM.PLAY_KEY]})
    PT.save(project, sys.argv[3], sys.argv[4], "2580", 0)
    with open(os.path.join(out, "write.log"), "w", encoding="utf-8") as f:
        def log(msg, *a, **k):
            f.write(str(msg) + "\n")
        engine.write_image(source, project, os.path.join(out, "card.raw"), log=log, update=False)
    print("written")


if __name__ == "__main__":
    sys.exit(main())
