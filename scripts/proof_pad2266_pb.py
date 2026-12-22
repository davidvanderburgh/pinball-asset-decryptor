"""PAD-2266 rig proof on Pinball Brothers (Queen 2.1G, the pbio rig): variables start and reset to their numbers.

python scripts/proof_pad2266_pb.py <out> --slot N

One blocks mode with "kept" (each game, starts at 5) and "run" (each time the mode starts, starts at 8). A switch
starts the mode, 5 seconds long. Each ball's end logs kept and adds 1; each start logs run and adds 1. Two one-player
games: kept must count up from 5 in each game and run read 8 every time. Hidden and muted.
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)


def wsl_path(p):
    p = os.path.abspath(p).replace("\\", "/")
    return "/mnt/%s%s" % (p[0].lower(), p[2:])


def main():
    out, slot = os.path.abspath(sys.argv[1]), sys.argv[sys.argv.index("--slot") + 1]
    assert slot in "12345"
    os.makedirs(out, exist_ok=True)
    os.environ["PAD_PB_MODES_DIR"] = tempfile.mkdtemp(prefix="pad2266pb-")
    from pinball_decryptor.plugins.pb import custom_modes as PM
    num = lambda n: {"k": "num", "v": n}                                                      # noqa: E731

    def tell(v):
        return [{"op": "if", "cond": {"k": "cmp", "op": "=", "a": {"k": "var", "name": v}, "b": num(n)},
                 "then": [{"op": "log", "text": "%s is %d" % (v, n)}], "else": []} for n in range(12)] + [
                     {"op": "change", "var": v, "by": num(1)}]

    fn = PM.new_mode("queen-2.1G", "Starts", how="blocks")
    fn = fn[0] if isinstance(fn, tuple) else fn
    PM.save_blocks("queen-2.1G", fn, {
        "vars": [{"name": "kept", "reset": "kept", "start": 5}, {"name": "run", "reset": "mode", "start": 8}],
        "seconds": 5,
        "scripts": [{"hat": {"kind": "shot", "shot": sw, "when": "idle"}, "do": [{"op": "start_mode"}]}
                    for sw in ("top_lane_1", "right_pop_bumper", "left_pop_bumper")] + [
                    {"hat": {"kind": "mode_start"}, "do": tell("run")},
                    {"hat": {"kind": "ball_end", "when": "any"}, "do": tell("kept")}]})
    vm = os.path.join(out, "vm")
    PM.stage("queen-2.1G", vm)
    with open(os.path.join(vm, "padmodes.cfg"), encoding="utf-8") as f:
        print("".join(x for x in f if re.match(r"\s*(bvars|bstart)", x)), flush=True)
    # PAD-2133's rig script, its boot() and game() only
    with open(os.path.join(HERE, "proof_pad2133_pb.sh"), encoding="utf-8") as f:
        src = f.read()
    sh = src[:src.index('boot "$VMD" first')].replace('$(dirname "$0")', wsl_path(HERE)) + '''
boot "$VMD" first
game 1 one
game 1 two
cp "$R/vm/padvm.log" "$OUT/padvm.log"
bash "$T/stop.sh" > /dev/null 2>&1
say "PROOF DONE"
'''
    path = os.path.join(out, "run.sh")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(sh)
    subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "env", "PAD_SLOT=" + slot, "PAD_LABEL=PAD-2266",
                    "PAD_AUDIO=0", "bash", wsl_path(path), wsl_path(vm), wsl_path(out)],
                   env=dict(os.environ, MSYS_NO_PATHCONV="1"))
    with open(os.path.join(out, "padvm.log"), encoding="utf-8", errors="replace") as f:
        log = f.read()
    for v in ("kept", "run"):
        print(v, re.findall(r"\b%s is (\d+)" % v, log), flush=True)
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
