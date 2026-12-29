"""PAD-2600 emulator proof, first half: a card with DUEL ticked, written by the app's own code.

    python scripts/proof_pad2600_card.py <out> <card image> <machine name> [off] [race]

A fresh project of the card with the Duel row ticked and On, this machine's name, and nothing else changed, Written by
engine.write_image to <out>/pad2600_<out name>.raw (its own name: the rig keeps its copy under it). `off` leaves the row
Off, as it is when it is first ticked; `race` puts Race Your Best On beside it. Saved in <out>: write.log. The card is
8 GB: delete it afterwards."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    out, source, name = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import duel, engine, service_menu as SM
    project = os.path.join(out, "proj")
    os.makedirs(project, exist_ok=True)
    write_extract_source(project, source)
    keys = [SM.DUEL_KEY] + ([SM.RACE_KEY] if "race" in sys.argv[4:] else [])
    values = {k: 2 for k in keys}                                           # from 1: 2 is On
    if "off" in sys.argv[4:]:
        values[SM.DUEL_KEY] = 1
    SM.save(project, {"home": [], "machine": keys, "pages": [], "on": keys, "values": values})
    duel.save_name(project, name)
    with open(os.path.join(out, "write.log"), "w", encoding="utf-8") as f:
        def log(msg, *a, **k):
            f.write(str(msg) + "\n")
        engine.write_image(source, project, os.path.join(out, "pad2600_%s.raw" % os.path.basename(out)), log=log,
                           update=False)
    print("written")


if __name__ == "__main__":
    sys.exit(main())
