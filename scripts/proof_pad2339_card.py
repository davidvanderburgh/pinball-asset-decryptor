"""PAD-2339 emulator proof, first half: a card with QUIET HOURS ticked, written by the app's own code.

    python scripts/proof_pad2339_card.py <out> <card image>

A fresh project of the card with the Quiet Hours row ticked (22:00 to 08:00, volume 10) and nothing else changed, Written
by engine.write_image to <out>/card.raw. Boot that card on a rig (PAD_CARD, without PAD_MODE_SO) to walk the operator
menu. Saved in <out>: write.log. The card is 8 GB: delete it afterwards."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    out, source = os.path.abspath(sys.argv[1]), sys.argv[2]
    from pinball_decryptor.core import quiet_hours as QH
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import engine, service_menu as SM
    project = os.path.join(out, "proj")
    os.makedirs(project, exist_ok=True)
    write_extract_source(project, source)
    SM.save(project, {"home": [], "machine": [SM.QUIET_KEY], "pages": [], "on": [SM.QUIET_KEY]})
    QH.save(project, "22:00", "08:00", 10)
    with open(os.path.join(out, "write.log"), "w", encoding="utf-8") as f:
        def log(msg, *a, **k):
            f.write(str(msg) + "\n")
        engine.write_image(source, project, os.path.join(out, "card.raw"), log=log, update=False)
    print("written")


if __name__ == "__main__":
    sys.exit(main())
