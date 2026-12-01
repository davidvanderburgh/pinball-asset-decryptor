"""PAD-1734 rig proof, step 1: a Queen update carrying Text-tab edits in BOTH programs.

    python scripts/proof_pad1734_patch.py <stock .upd> <out .upd>

Patches the update's pinprog and vidprog with ``plugins.pb.text.plan`` (the code the Write tab
runs for a Pinball Brothers build) and writes a new .upd with every other member unchanged.
The edits:

* pinprog: ``TILT WARNING`` -> ``PAD1734 WARN``, ``TILT`` -> ``OOPS``,
  ``PLEASE WAIT...`` -> ``PAD1734 WAIT..``, ``SERVICE MENU`` -> ``PAD1734 MENU``,
  ``ADJUSTMENTS`` -> ``PAD1734 ADJ``, ``TESTS`` -> ``PROBE`` (the service menu is pinprog's
  own text; the tilt screens are video art, so a tilt shows only in the game's log)
* vidprog: ``STARTING GAME, PLEASE WAIT...`` -> ``PAD-1734 GAME START, WAIT...`` (the splash
  while the game programs start up)

Then boot the result on the PB I/O-board rig (tools/pbio_emu, ``scripts/proof_pad1734_rig.sh``).
"""
import io
import os
import sys
import tarfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor.plugins.pb import text  # noqa: E402

EDITS = {
    "pinprog": {"TILT WARNING": "PAD1734 WARN", "TILT": "OOPS",
                "PLEASE WAIT...": "PAD1734 WAIT..", "SERVICE MENU": "PAD1734 MENU",
                "ADJUSTMENTS": "PAD1734 ADJ", "TESTS": "PROBE"},
    "vidprog": {"STARTING GAME, PLEASE WAIT...": "PAD-1734 GAME START, WAIT...",
                "ADJUSTMENTS": "PAD1734 ADJ", "TESTS": "PROBE"},
}


def main():
    src, dst = sys.argv[1], sys.argv[2]
    with tarfile.open(src, "r:gz") as tin, tarfile.open(dst, "w:gz") as tout:
        for m in tin.getmembers():
            data = tin.extractfile(m).read() if m.isfile() else None
            name = os.path.basename(m.name)
            if data is not None and name in EDITS:
                new, n, skipped = text.plan(data, EDITS[name],
                                            log=lambda s, *a: print(s))
                print("%s: %d line(s) edited, skipped %s, same size %s"
                      % (m.name, n, skipped, len(new) == len(data)))
                if skipped or n != len(EDITS[name]):
                    sys.exit("edit refused")
                data = new
            tout.addfile(m, io.BytesIO(data) if data is not None else None)


if __name__ == "__main__":
    main()
