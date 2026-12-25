"""PAD-2358 rig proof: a video mode in a Barrels of Fun .mode, on Labyrinth, started by the village scoop.
proof_pad2358_video.py <out dir>   (the app's Python on Windows); then proof_pad2358_video.sh in WSL."""
import os, re, shutil, sys, tempfile
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
LABEL = "labyrinth-2026.01.30"


def main(out):
    tmp = tempfile.mkdtemp(prefix="pad2358-vm-")
    os.environ["PAD_BOF_MODES_DIR"] = tmp
    from pinball_decryptor.plugins.bof import custom_modes as BM
    from pinball_decryptor.plugins.spooky import video_modes as SV
    port = BM.load_port(LABEL)
    print("can play", SV.can_play(LABEL), "buttons", SV.buttons(LABEL), "holders", SV.holder_switches(LABEL))
    slug, fn = SV.new_video_mode(LABEL, "Goblin Dash", "chase")
    SV.build(LABEL, slug)
    d = os.path.join(tmp, LABEL)
    p = os.path.join(d, fn)
    s = open(p, encoding="utf-8").read()
    s = re.sub(r"(?m)^start *=.*$", "start = scoop_village", s)
    open(p, "w", encoding="utf-8", newline="\n").write(s)
    print(s)
    mk = BM.mk()
    problems = mk.check(d, port)[1]
    for x in problems:
        print("PROBLEM", x)
    if not problems:
        shutil.rmtree(out, ignore_errors=True)
        mk.stage(d, os.path.join(out, "pad"), port)
        print("staged", sorted(os.listdir(os.path.join(out, "pad"))))
    shutil.rmtree(tmp, ignore_errors=True)
    return bool(problems)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
