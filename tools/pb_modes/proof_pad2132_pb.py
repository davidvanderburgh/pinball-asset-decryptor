"""proof_pad2132_pb.py <out> <label> <url> - PAD-2132 proof, step 1 (Windows or Linux): a scratch modes folder
<out>/modes for <label> (the examples, as the Modes tab seeds them) with practice mode on (title.cfg
``practice = on``) and the score feed posting to <url>; then the update's mode folder staged from it
(custom_modes.stage) into <out>/<label>/vm. proof_pad2132_pb.sh plays two practice games with it.

proof_pad2132_pb.py sink <port> <file> - the test server (proof_pb2137.py's): every POST body to <file>."""
import os
import sys


def prep(out, label, url):
    os.environ["PAD_PB_MODES_DIR"] = os.path.abspath(os.path.join(out, "modes"))
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
    from pinball_decryptor.plugins.pb import custom_modes as CM, score_feed as PF
    d = CM.title_dir(label)
    with open(os.path.join(d, "title.cfg"), "a", encoding="utf-8", newline="\n") as f:
        f.write("practice = on\n")
    PF.save(label, True, url)
    vm = os.path.abspath(os.path.join(out, label, "vm"))
    os.makedirs(vm, exist_ok=True)
    print(CM.stage(label, vm))
    cfg = open(os.path.join(vm, "padmodes.cfg"), encoding="utf-8").read()
    print("--- padmodes.cfg, practice's lines")
    print("\n".join(ln for ln in cfg.splitlines()
                    if ln.startswith(("practice", "prgame", "pbuttons", "addr game_balls", "addr extra_balls",
                                      "addr flip_off"))))


if __name__ == "__main__":
    if sys.argv[1] == "sink":
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import proof_pb2137 as P
        P.sink(*sys.argv[2:4])
    else:
        prep(*sys.argv[1:4])
