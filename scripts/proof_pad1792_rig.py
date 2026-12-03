"""PAD-1792 emulator proof: record the maser game on a rig, then keep it as the machine would hand it over.

    python scripts/proof_pad1792_rig.py <out dir> --slot N

Runs PAD-1785's proof (scripts/proof_pad1785_rig.py: Godzilla LE 1.16, the Titan Clash video mode started from the
Maser target with the ball rolling, then the ball drained) on rig slot N, hidden and muted, with the flight recorder
on (a rig game with PAD's mode library always has it). The slot's game history is cleared first, so what is left is
this run's game. Afterwards the slot's /dump is packed as Grab logs packs a machine's:

  <out>/logs.zip        dump/pad_history/*, dump/mode.log*, dump/pad_health*, dump/pad_crashes/*,
                        dump/pad_input_trace*: the zip a mode maker's tester sends
  <out>/history/<mid>/  the history files alone: the folder this PC collects a machine's games into
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad1785_rig as R  # noqa: E402

MID = "id-pad1792rig"
ZIP_PY = r'''
import os, sys, zipfile
root, dest = sys.argv[1], sys.argv[2]
keep = ("dump/mode.log", "dump/pad_health", "dump/pad_input_trace", "dump/pad_crashes/", "dump/pad_history/")
n = 0
with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
    for base, dirs, files in os.walk(os.path.join(root, "dump")):
        for f in files:
            p = os.path.join(base, f)
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            if rel.startswith(keep):
                z.write(p, rel)
                n += 1
print("zipped", n, "files")
'''

R.P.RIG_HELPER = R.P.RIG_HELPER.replace("PAD-1785", "PAD-1792").replace("PAD-1668", "PAD-1792").replace(
    "    rm)      rm -f",
    "    histclear) rm -rf \"$ROOT/dump/pad_history\"/* ;;\n"
    "    zipdump) python3 -c \"$2\" \"$ROOT\" \"$3\" ;;\n"
    "    rm)      rm -f")
_start = R.P.webui_shot.start_server


def _start_server(settings, scratch, extra_env=None, app_cmd=None):
    env = dict(extra_env or {})
    if env.get("PAD_LABEL"):
        env["PAD_LABEL"] = "PAD-1792"
    return _start(settings, scratch, extra_env=env, app_cmd=app_cmd)


R.P.webui_shot.start_server = _start_server


def main():
    out = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1]
    os.makedirs(out, exist_ok=True)
    rig = R.P.Rig(slot, out)
    print("cleared the slot's history:", rig("histclear").strip() or "ok", flush=True)
    rc = R.main()
    wsl_out = "/mnt/c/" + out[3:].replace("\\", "/") + "/logs.zip"
    print(rig("zipdump", ZIP_PY, wsl_out).strip(), flush=True)
    import zipfile
    hist = os.path.join(out, "history", MID)
    os.makedirs(hist, exist_ok=True)
    with zipfile.ZipFile(os.path.join(out, "logs.zip")) as z:
        for n in z.namelist():
            if n.startswith("dump/pad_history/"):
                with open(os.path.join(hist, n.rsplit("/", 1)[1]), "wb") as f:
                    f.write(z.read(n))
        print("history files:", sorted(os.listdir(hist)), flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main() or 0)
