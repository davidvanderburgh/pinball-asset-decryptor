#!/usr/bin/env python3
"""cgcpf.py - the switch window of a running Chicago Gaming game: every
switch, the lamps the game lights, the coin door, the balls.

It is tools/ap_emu/appf.py's window (the Stern one's page) on these rigs'
ctl.sh; tools/pb_emu/pbpf.py does the same for Pinball Brothers.  --rig says
which rig: cgc (tools/cgc_emu, the WPC remakes), cgcpf (tools/cgcpf_emu,
Pulp Fiction) or pedretti (tools/pedretti_emu, Tales of the Arabian Nights).
"""
import argparse
import json
import os
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(TOOLS, "ap_emu"))
import appf  # noqa: E402  (the AP window this one is)

GEOM_FILE = os.path.join(os.path.expanduser("~"), ".pad_cgc_switches.json")
RIGS = {"cgc": HERE, "cgcpf": os.path.join(TOOLS, "cgcpf_emu"),
        "pedretti": os.path.join(TOOLS, "pedretti_emu")}


class Rig(appf.Rig):
    """appf's pipe, into this rig's ctl.sh."""

    def __init__(self, distro, slot, rig="cgc"):
        super().__init__(distro, slot)
        ctl = os.path.join(RIGS[rig], "ctl.sh")
        self.cmd = [(appf.wsl_path(ctl) if sys.platform == "win32" else ctl)
                    if c.endswith("ctl.sh") else c for c in self.cmd]


def serve(table, distro="", slot="0", audio_ctl="", title="", rig_name="cgc"):
    """The window's page, served and polling: (app, rig, host)."""
    title = title or table.get("title") or "Chicago Gaming"
    rig = Rig(distro, slot, rig_name)
    app = appf.App(table, rig, "", title, slot=slot, audio_ctl=audio_ctl)
    if rig_name == "cgc":
        app.lamp_default = "bulb"       # the games these remake came with bulbs (Pulp Fiction is a new game)
    # the lamps the game has, before the page asks (it lays its grid out once)
    st = rig.ask("state")
    if st and st.get("up"):
        app.update(st)
    host = appf.pfweb.WebHost(appf.PAGE_DIR, app, title="%s - virtual playfield" % title)
    app.host = host
    host.start()
    threading.Thread(target=app.poll, daemon=True, name="cgc-poll").start()
    return app, rig, host


def load_geom():
    try:
        with open(GEOM_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Chicago Gaming virtual playfield")
    ap.add_argument("--table", required=True, help="the rig's switches.json")
    ap.add_argument("--distro", default="")
    ap.add_argument("--slot", default=os.environ.get("PAD_SLOT", "0"))
    ap.add_argument("--audio-ctl", default="", help="the app's audio_ctl.json (Volume / Mute)")
    ap.add_argument("--parent-pipe", action="store_true",
                    help="close the window when stdin closes (the app's Stop)")
    ap.add_argument("--rig", default="cgc", choices=sorted(RIGS))
    args = ap.parse_args(argv)
    with open(args.table, encoding="utf-8") as f:
        table = json.load(f)
    app, rig, host = serve(table, args.distro, args.slot, args.audio_ctl, rig_name=args.rig)
    if args.parent_pipe:
        threading.Thread(target=appf.watch_parent, args=(app, host), daemon=True,
                         name="cgc-parent").start()
    g = load_geom()
    main_spec = {"page": "main", "width": 1000, "height": 980,
                 "title": "%s - virtual playfield" % app.title,
                 "x": g.get("x"), "y": g.get("y"), "min_size": (720, 560)}

    def on_close():
        app.stopping = True
        pos = host.geometry("main")
        if pos:
            try:
                with open(GEOM_FILE, "w", encoding="utf-8") as f:
                    json.dump({"x": int(pos[0]), "y": int(pos[1])}, f)
            except (OSError, TypeError, ValueError):
                pass
        rig.close()
        host.stop()
    host.run(main_spec, on_close)
    return 0


if __name__ == "__main__":
    sys.exit(main())
