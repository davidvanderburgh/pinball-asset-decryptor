"""PAD-2461 emulator proof, first half: a card with RACE YOUR BEST ticked, written by the app's own code.

    python scripts/proof_pad2461_card.py <out> <card image> [off] [mode=<title key>]

A fresh project of the card with the Race Your Best row ticked and On and nothing else changed, Written
by engine.write_image to <out>/pad2461_<out name>.raw (its own name: the rig keeps its copy under it). Boot that card on a rig (PAD_CARD, without PAD_MODE_SO) to play the games and walk the operator
menu. Saved in <out>: write.log. `off` leaves the row Off, as it is when it is first ticked;
mode= puts a small mode of our own (two slingshots start it, 20 s) on the card beside it. The card is 8 to 16 GB: delete it afterwards."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


CARD_NAME = "pad2461_%s.raw"


def main():
    out, source = os.path.abspath(sys.argv[1]), sys.argv[2]
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import engine, mode_project as MP, service_menu as SM
    project = os.path.join(out, "proj")
    os.makedirs(project, exist_ok=True)
    write_extract_source(project, source)
    SM.save(project, {"home": [], "machine": [SM.RACE_KEY], "pages": [], "on": [SM.RACE_KEY],
                      "values": {SM.RACE_KEY: 1 if "off" in sys.argv[3:] else 2}})   # from 1: 2 is On
    title = next((a[5:] for a in sys.argv[3:] if a.startswith("mode=")), "")
    if title:
        MP.new_mode(project, "KAIJU RUSH", MP.ModeSpec(name="KAIJU RUSH", title=title, start_shot="Slingshot",
                                                       start_count=2, seconds=20, clip="none"))
    with open(os.path.join(out, "write.log"), "w", encoding="utf-8") as f:
        def log(msg, *a, **k):
            f.write(str(msg) + "\n")
        engine.write_image(source, project, os.path.join(out, CARD_NAME % os.path.basename(out)), log=log, update=False)
    print("written")


if __name__ == "__main__":
    sys.exit(main())
