"""PAD-2529: a title's mode folder with room lights and no score feed, as the app writes it, for the emulator proofs.

    python scripts/proof_pad2529_stage.py <maker> <title label> <out dir> [port]     (prints the title's folder)

    python scripts/proof_pad2529_stage.py <maker> <title label> <out dir> <port> <JP switch> <MB switch>
also lays a rig overlay (<out>/modes, <out>/pad): JP plays one of the game's jackpot sounds, MB is a two-ball multiball.

Two lights: the stand-in (tests/wled_stand_in.py) at 127.0.0.1:<port>, and one that never answers."""
import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor.core import room_lights as RL  # noqa: E402


TOOLS = {"ap": ("proc_modes", "mkprocmodes"), "dp": ("proc_modes", "mkprocmodes"),
         "spooky": ("spooky_emu/modes", "mkspkmodes"), "bof": ("bof_emu/modes", "mkbofmodes")}


def overlay(maker, label, out, cfg, jp, mb):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    folder, module = TOOLS[maker]
    sys.path.insert(0, os.path.join(root, "tools", *folder.split("/")))
    mk = importlib.import_module(module)
    port, md, pad = mk.load_port(label), os.path.join(out, "modes"), os.path.join(out, "pad")
    text = open(cfg, encoding="utf-8").read()
    sound = [ln.split(None, 2)[2] for ln in text.splitlines() if ln.startswith("jackpot sound ")][:1]
    os.makedirs(md, exist_ok=True)
    for name, body in (("title.cfg", "game = %s\n" % port.get("game", label)),
                       ("1_jp.mode", "name = JP\nstart = %s\npoints = 1000\nseconds = 6\n%s" % (
                           jp, "sound_start = %s\n" % sound[0] if sound else "")),
                       ("2_mb.mode", "name = MB\nstart = %s\npoints = 1000\nseconds = 40\nmultiball = 2 5\n" % mb)):
        with open(os.path.join(md, name), "w", newline="\n") as f:
            f.write(body)
    problems = (mk.check if hasattr(mk, "check") else mk.check_modes)(md, port)[1]
    if problems:
        sys.exit("\n".join(problems))
    folders = [md]                  # before the stage: it ships the lights' engine only beside this file
    if maker != "dp":               # DP: run_game.sh takes the modes folder and lays the runtime beside it
        folders.append(os.path.join(pad, "modes"))
    for where in folders:
        if where != md:
            mk.stage(md, pad, port)
        with open(os.path.join(where, "scorefeed.cfg"), "w", newline="\n", encoding="utf-8") as f:
            f.write(text)
    print("overlay ok, the jackpot sound: %s" % (sound or "none"))


def main(maker, label, out, port="8529", jp="", mb=""):
    os.environ["PAD_%s_MODES_DIR" % maker.upper()] = out
    lights = importlib.import_module("pinball_decryptor.plugins.%s.room_lights" % maker)
    why = lights.refusal(label)
    if why:
        sys.exit("refused: " + why)
    rec = RL.default()
    rec["on"], rec["lights"] = True, [RL.new_light("wled", "127.0.0.1:" + port), RL.new_light("wled", "10.255.255.1")]
    lights.save(label, rec)
    for at, _d, names in os.walk(out):
        if "scorefeed.cfg" in names:
            print(at)
            if jp:
                return overlay(maker, label, out, os.path.join(at, "scorefeed.cfg"), jp, mb)


if __name__ == "__main__":
    main(*sys.argv[1:])
