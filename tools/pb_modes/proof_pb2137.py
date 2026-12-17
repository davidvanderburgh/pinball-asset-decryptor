"""proof_pb2137.py <out> <label> <url> - PAD-2137 proof, step 1 (Windows or Linux): a scratch modes folder <out>/modes
for <label> (the examples, as the Modes tab seeds them) with co-op play on (title.cfg ``coop = coop``), Ramp Frenzy
started by two left ramps and adding 1 to the online count "starts", and the score feed with online co-op on (campaign
"PAD Proof") posting to <url>; then the update's mode folder staged from it (custom_modes.stage) into <out>/<label>/vm.
proof_pb2137.sh plays a two-player game with it. The test server is proof_pb2120.py's sink."""
import os
import sys


def prep(out, label, url):
    os.environ["PAD_PB_MODES_DIR"] = os.path.abspath(os.path.join(out, "modes"))
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
    from pinball_decryptor.plugins.pb import custom_modes as CM, score_feed as PF
    d = CM.title_dir(label)
    with open(os.path.join(d, "title.cfg"), "a", encoding="utf-8", newline="\n") as f:
        f.write("coop = coop\n")
    rf = os.path.join(d, "1_ramp_frenzy.mode")
    with open(rf, "a", encoding="utf-8", newline="\n") as f:
        f.write("online = start starts 1\n")
    PF.save(label, True, url)
    PF.online_save(label, url=url, campaign="PAD Proof", machine="Rig Queen", key="proofkey", on=True)
    vm = os.path.abspath(os.path.join(out, label, "vm"))
    os.makedirs(vm, exist_ok=True)
    print(CM.stage(label, vm))
    for n in ("padmodes.cfg", "scorefeed.cfg"):
        print("--- %s\n%s" % (n, open(os.path.join(vm, n), encoding="utf-8").read().rstrip()))


if __name__ == "__main__":
    prep(*sys.argv[1:4])
