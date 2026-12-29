"""PAD-2629 rig proof: two modes that take turns on a weekly board, laid as a maker's rig overlay.

    python scripts/proof_pad2629_stage.py <ap|dp|spooky|bof|jjp|pb> <title label> <out dir> <server port> <switch 1> <switch 2>

<out>/pad (DP: <out>/modes) is what the rig installs. <out>/board.json and invites.json: the board, for
proof_pad2604_server.py. A server whose clock is a week ahead turns the machine's week by the server's time."""
import datetime
import importlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from pinball_decryptor.core import weekly as W                          # noqa: E402
from pinball_decryptor.plugins import mode_boards as MB                 # noqa: E402

TOOLS = {"ap": ("proc_modes", "mkprocmodes"), "dp": ("proc_modes", "mkprocmodes"),
         "spooky": ("spooky_emu/modes", "mkspkmodes"), "bof": ("bof_emu/modes", "mkbofmodes")}
LAN = "http://192.168.1.60:%s/"                           # the app refuses the machine's own address; the rig needs it
MODES = ("KAIJU RUSH", "KING'S LAST RANSOM")


def board(out, web, names=MODES):
    """The board of this week on, saved in *out*; its lines for the cfg of the machine named Shop floor."""
    rows = [MB.mode(s, n, s * 16) for s, n in zip("ab", names)]
    today = datetime.date.today()
    b = MB.new_weekly_board("Friday league", rows, LAN % web, W.monday(W.week_of(today)))
    inv = {n: MB.check_invite(MB.invite(b, n)) for n in ("Shop floor", "Mick's Basement Arcade")}
    MB.save_board(os.path.join(out, "board.json"), b)
    with open(os.path.join(out, "invites.json"), "w", encoding="utf-8") as f:
        json.dump(inv, f)
    lines = MB.cfg_lines(MB.join(None, MB.entry(inv["Shop floor"])), rows, True)
    return "".join(ln + "\n" for ln in lines).replace(LAN % web, "http://127.0.0.1:%s/" % web)


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def c_runtimes(maker, label, out, web, one, two):
    """JJP: <out>/modes, which its rig reads as it is. PB: <out>/vm, staged as Write does."""
    if maker == "pb":
        os.environ["PAD_PB_MODES_DIR"] = os.path.abspath(os.path.join(out, "modes"))
        from pinball_decryptor.plugins.pb import custom_modes as CM
        md = CM.title_dir(label)
    else:
        md = os.path.join(out, "modes")
    os.makedirs(md, exist_ok=True)
    if maker == "jjp":
        write(os.path.join(md, "title.cfg"), "game = %s\n" % label)
    for i, (name, sw) in enumerate(zip(MODES, (one, two))):
        write(os.path.join(md, "%d_m.mode" % (i + 1)),
              "name = %s\nstart = %s\npoints = 150000\nseconds = 15\n" % (name, sw))
    write(os.path.join(md, "scorefeed.cfg"), "off\ntitle %s\n" % label + board(out, web))
    if maker == "pb":
        vm = os.path.abspath(os.path.join(out, "vm"))
        os.makedirs(vm, exist_ok=True)
        CM.stage(label, vm)
        print(sorted(os.listdir(vm)))
    print("ok: this week %s, next week %s" % MODES)


def main(maker, label, out, web, one, two):
    if maker in ("jjp", "pb"):
        return c_runtimes(maker, label, out, web, one, two)
    folder, module = TOOLS[maker]
    sys.path.insert(0, os.path.join(ROOT, "tools", *folder.split("/")))
    mk = importlib.import_module(module)
    port, md, pad = mk.load_port(label), os.path.join(out, "modes"), os.path.join(out, "pad")
    os.makedirs(md, exist_ok=True)
    write(os.path.join(md, "title.cfg"), "game = %s\n" % port.get("game", label))
    for i, (name, sw) in enumerate(zip(MODES, (one, two))):
        write(os.path.join(md, "%d_m.mode" % (i + 1)),
              "name = %s\nstart = %s\npoints = 150000\nseconds = 15\n" % (name, sw))
    problems = (mk.check if hasattr(mk, "check") else mk.check_modes)(md, port)[1]
    if problems:
        sys.exit("\n".join(problems))
    cfg = "off\ntitle %s\n" % label + board(out, web)
    write(os.path.join(md, "scorefeed.cfg"), cfg)
    if maker != "dp":                                     # DP: run_game.sh lays the runtime beside the modes folder
        mk.stage(md, pad, port)
        write(os.path.join(pad, "modes", "scorefeed.cfg"), cfg)
    ids = port.get("switch_ids") or port["switches"]
    write(os.path.join(out, "switches.json"), json.dumps(
        ids if isinstance(ids, dict) else dict(zip(port["switches"], ids))))
    print("ok: this week %s, next week %s" % MODES)


if __name__ == "__main__":
    main(*sys.argv[1:])
