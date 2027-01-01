"""PAD-2717 emulator proof, first half: a card with DUEL on, a duel code and a relay, written by the app's own code.

    python scripts/proof_pad2717_card.py <out> <card image> <machine name> <code> <relay host:port>

proof_pad2600_card.py with the code and the relay saved first. Saved in <out>: write.log and an 8 GB card, which is to be
deleted afterwards. scripts/proof_pad2717_net.sh gives each emulated machine a network of its own."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import proof_pad2600_card as card  # noqa: E402
from pinball_decryptor.plugins.stern import duel  # noqa: E402


if __name__ == "__main__":
    out, source, name, code, relay = sys.argv[1:6]
    project = os.path.join(os.path.abspath(out), "proj")
    os.makedirs(project, exist_ok=True)
    duel.save(project, code=code, relay=relay)
    sys.argv = [sys.argv[0], out, source, name]
    sys.exit(card.main())
