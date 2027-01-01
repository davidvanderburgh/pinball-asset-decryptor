"""PAD-2725 emulator proof, first part: a card in a duel that posts its scores, written by the app's own code.

    python scripts/proof_pad2725_card.py <out> <card image> <machine name> <score feed address>

As proof_pad2600_card.py (the Duel row ticked and On, this machine's name), with the score feed on and "Also during the
game" ticked. Writes <out>/pad2725_<out name>.raw and <out>/write.log. The card is 8 GB: delete it afterwards."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    out, source, name, url = os.path.abspath(sys.argv[1]), *sys.argv[2:5]
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import duel, engine, score_feed, service_menu as SM
    project = os.path.join(out, "proj")
    os.makedirs(project, exist_ok=True)
    write_extract_source(project, source)
    SM.save(project, {"home": [], "machine": [SM.DUEL_KEY], "pages": [], "on": [SM.DUEL_KEY], "values": {SM.DUEL_KEY: 2}})
    duel.save_name(project, name)
    score_feed.save(project, True, url)
    score_feed.save_live(project, True)
    with open(os.path.join(out, "write.log"), "w", encoding="utf-8") as f:
        def log(msg, *a, **k):
            f.write(str(msg) + "\n")
            f.flush()
        engine.write_image(source, project, os.path.join(out, "pad2725_%s.raw" % os.path.basename(out)), log=log,
                           update=False)
    print("written")


if __name__ == "__main__":
    sys.exit(main())
