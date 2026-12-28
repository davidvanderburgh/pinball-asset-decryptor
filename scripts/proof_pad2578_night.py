"""PAD-2578 proof: a real overnight run on real files, for one maker.

    python scripts/proof_pad2578_night.py KEY OLD NEW WORK [--edit GLOB] [--era spike3]

Extracts OLD as the user would, makes one real edit in its project (a sound gets a tone), runs one night with the
download answered by a hard link or copy of NEW (nothing is fetched), then extracts the build it left ready and says
whether the edit is in it.  Every question asked on the way is a failure.
"""
import argparse
import datetime
import glob
import hashlib
import json
import math
import os
import shutil
import struct
import sys
import threading
import time
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
AUDIO = (".ogg", ".wav", ".mp3", ".adpcm")


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def md5(p):
    h = hashlib.md5()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def tone(path, secs=2.0, hz=660):
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        for i in range(int(44100 * secs)):
            v = int(9000 * math.sin(2 * math.pi * hz * i / 44100))
            w.writeframesraw(struct.pack("<hh", v, v))


def extract(mfr, src, ws):
    os.makedirs(ws, exist_ok=True)
    end = []
    last = [0]

    def prog(cur, total=0, desc=""):
        if time.time() - last[0] > 60:
            last[0] = time.time()
            say("   ", cur, total, str(desc)[:80])
    pipe = mfr.make_extract_pipeline(src, ws, lambda t, *a: say("   |", str(t)[:200]), lambda *a: None, prog,
                                     lambda ok, msg="": end.append((ok, msg)))
    t = threading.Thread(target=pipe.run)               # as the app: never on the main thread
    t.start()
    t.join()
    say("extract", end and end[-1])
    assert end and end[-1][0], end


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("key"), ap.add_argument("old"), ap.add_argument("new"), ap.add_argument("work")
    ap.add_argument("--edit", default="")
    ap.add_argument("--era", default="")
    ap.add_argument("--sidx", default="")               # a Stern card: the name of its index, as My machines reads it
    ap.add_argument("--multi", action="store_true")     # OLD is a multi-boot, and has no project
    ap.add_argument("--keep-project", action="store_true")
    a = ap.parse_args()
    from pathlib import Path
    from pinball_decryptor.core import code_watch, registry, staged_changes, version_file as VF
    from pinball_decryptor.webui import shellx_get, shellx_machines
    from tests.webui_harness import web_app
    from pinball_decryptor.core import runtime
    say("runtime", runtime.status(refresh=True))        # the app has asked by the time a night starts
    registry.load_plugins()
    mfr = registry.get_manufacturer(a.key)
    if a.era:
        mfr.set_era(a.era) if hasattr(mfr, "set_era") else setattr(mfr, "current_era", a.era)
    work = os.path.abspath(a.work)
    proj, down = os.path.join(work, "project"), os.path.join(work, "down")
    os.makedirs(down, exist_ok=True)
    os.makedirs(os.path.join(work, "app"), exist_ok=True)
    say("old", VF.identify(mfr, a.old), "new", VF.identify(mfr, a.new))
    if not a.multi:
        if not (a.keep_project and os.path.exists(os.path.join(proj, ".checksums.md5"))):
            extract(mfr, a.old, proj)
        sounds = sorted((os.path.relpath(p, proj).replace("\\", "/") for p in glob.glob(
            os.path.join(proj, a.edit or "**/*"), recursive=True) if p.lower().endswith(AUDIO)))
        assert sounds, "no sounds in the project"
        pick = sounds[len(sounds) // 2]
        mine = os.path.join(work, "mine.wav")
        tone(mine)
        staged_changes.save(proj, {"audio": {pick: mine}})
        say("edit:", pick, "of", len(sounds), "sounds")

    code_watch.allowed = lambda: True
    real = shellx_machines.MachinesMixin._machine_row
    ver = VF.identify(mfr, a.new) or {}
    shellx_machines.MachinesMixin._machine_row = lambda self, m, f: dict(
        real(self, m, f), newer=ver.get("version") or "new", can_get=True, transfer=True)
    entry = {"id": "m1", "name": "Proof", "manufacturer": a.key, "added": "", "card": os.path.abspath(a.old),
             "size": os.path.getsize(a.old), "print": "p", "sidx": a.sidx, "label": "Proof", "official": True,
             "address": "", "project": "" if a.multi else proj}
    before = (os.path.getsize(a.old), os.path.getmtime(a.old))
    with web_app(Path(work) / "app", mfr=a.key, settings={
            "machines": [entry], "overnight_updates": True, "machine_code_watch": True,
            shellx_get.DIR_KEY: down}) as w:
        svc = w.window.service("shellx")

        def download(mid, target, kind, folder, then, ended=None):
            out = os.path.join(down, os.path.basename(a.new))
            if not os.path.exists(out):
                try:
                    os.link(a.new, out)
                except OSError:
                    shutil.copyfile(a.new, out)
            say("downloaded", out)
            ended("done", "", out, False)
        svc._sg_target = lambda mid: {"mfr": a.key}
        svc._sg_start = download
        svc._machines_check = lambda force=False: False
        o = w.app.overnight
        night = datetime.datetime.now().replace(hour=2, minute=0, second=0, microsecond=0)
        two = night.timestamp()
        o.now = lambda: two
        o.last_used = two - 2 * 3600
        if a.multi:                     # the page reads which games a multi-boot holds while it is open
            os.environ["PAD_UI_NO_RIG"] = "0"           # the harness switches it off; reading a multi-boot needs it
            w.run(svc.machines_open)
        end = time.time() + 60
        while time.time() < end + 240 * a.multi and not (o.free() and w.state("shellx")["machines"]["rows"]
                                        and (not a.multi or w.state("shellx")["machines"]["rows"][0].get("multi"))):
            time.sleep(0.2)
        row = w.state("shellx")["machines"]["rows"][0]
        say("row", {k: row.get(k) for k in ("era", "newer", "multi", "patches", "update_why", "noun", "shared_move")})
        w.run(o.tick)
        say("night started:", o.active)
        t0, seen = time.time(), 0
        while o.active and time.time() - t0 < 4 * 3600:
            w.drain(600)
            time.sleep(2)
            if time.time() - seen > 60:
                seen = time.time()
                say("  ", str(w.state("shellx")["machines"]["rows"][0].get("overnight") or "")[:150])
        say("asked:", w.asked)
        say("tried:", json.dumps(o.state.get("tried"), default=str)[:1500])
        ready = w.app._settings["machines"][0].get("ready")
        say("ready:", json.dumps(ready, default=str)[:3000])
        assert ready and not w.asked, "NIGHT FAILED"
    assert before == (os.path.getsize(a.old), os.path.getmtime(a.old)), "the machine's own file changed"
    build = ready["build"]
    if a.multi:
        say("build is", build, os.path.getsize(build), "NIGHT PASSED")
        return 0
    ws = ready["workspaces"][0]
    say("build is", VF.identify(mfr, build), os.path.getsize(build))
    back = os.path.join(work, "back")
    if a.era:                                       # the night ended on the board the app was on
        mfr.set_era(a.era)
    extract(mfr, build, back)
    def found(top):                                     # Dutch Pinball's top folder is the version: 1.00/ -> 1.02/
        for rel in (pick, "*/" + pick.split("/", 1)[-1]):
            got = glob.glob(os.path.join(top, rel.replace("[", "[[]")))
            if got:
                return got[0]
        raise AssertionError("%s is not under %s" % (pick, top))
    # the new version's own copy of the sound: in the moved project, before Write encoded ours into the build
    b, stock = md5(found(back)), md5(found(ws))
    old = md5(os.path.join(proj, pick))
    say("sound in the build", b, "moved project's file", stock, "old project's file", old)
    say("NIGHT PASSED" if b != old else "EDIT NOT IN THE BUILD")
    return 0 if b != old else 1


if __name__ == "__main__":
    sys.exit(main())
