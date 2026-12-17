"""PAD-2184 emulator proof: a Service menu map with more than 24 settings goes on the card whole.

    python scripts/proof_pad2184_rig.py <out> --slot N [--runtime-from <git sha>]

A fresh Godzilla LE 1.16 project whose map has 33 folders (Folder A..H under Special Settings, three in each), 32
settings on their rows and 2 parked in the Settings panel (DoomWalrus666's case: 24 on rows and 2 parked lost two) is
Written by the app's own code (engine.write_image) to <out>/card.raw, and that card is booted on rig slot N, hidden and
muted, so cardmodes.sh installs the card's OWN runtime. --runtime-from puts that commit's prebuilt mode.so on the card
instead of this tree's (the "before": the runtime that kept 24 and read 4 KB of settings.cfg).

Saved in <out>: write.log, mode.log, result.json. The card is deleted at the end (8 GB)."""
import json
import os
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
DISTRO = os.environ.get("PAD_RIG_DISTRO", "PAD-Runtime")


def wsl_path(p):
    p = os.path.abspath(p).replace("\\", "/")
    return "/mnt/%s%s" % (p[0].lower(), p[2:])


def rig(slot, cmd, timeout=120):
    env = "export PAD_SLOT=%s PAD_LABEL=PAD-2184 PAD_HIDDEN=1 PAD_AUDIO=0; cd %s && " % (
        slot, wsl_path(os.path.join(REPO, "tools", "spike2_emu")))
    r = subprocess.run(["wsl.exe", "-d", DISTRO, "-u", "root", "-e", "bash", "-c", env + cmd],
                       capture_output=True, text=True, timeout=timeout)
    return r.stdout + r.stderr


def main():
    out = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1]
    sha = sys.argv[sys.argv.index("--runtime-from") + 1] if "--runtime-from" in sys.argv else ""
    os.makedirs(out, exist_ok=True)
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import engine, mode_runtime, service_menu as SM
    project = os.path.join(out, "proj")
    os.makedirs(project, exist_ok=True)
    write_extract_source(project, CARD)
    from pinball_decryptor.plugins.stern import menu_settings as MS
    ok = [k for k in SM.STANDIN_OK if k != "edition" and k not in MS.SLOT_KEYS]
    keys = list(dict.fromkeys([k for k in SM.TICK_KEYS if k in ok] + sorted(ok)))
    parked = [k for k in keys if k in MS.FIXED_OK][-2:]
    keys = [k for k in keys if k not in parked][:32]
    pages = []
    for i, name in enumerate("ABCDEFGH"):
        pages.append({"id": name, "name": "Folder %s" % name, "keys": [], "under": "custom"})
        for j in range(3):
            n = 3 * i + j
            pages.append({"id": "%s%d" % (name, j + 1), "name": "Folder %s%d" % (name, j + 1),
                          "keys": [keys[n]] + ([keys[n + 24]] if n + 24 < len(keys) else []), "in": name})
    data = SM.load(project)
    data.update(pages=pages, home=[], machine=[])
    SM.save(project, data)
    result = {"placed": len(keys), "parked": parked, "folders": len(pages), "runtime_from": sha or "this tree"}
    if sha:
        so = os.path.join(out, "mode_%s.so" % sha[:9])
        with open(so, "wb") as f:
            f.write(subprocess.run(["git", "-C", REPO, "show", "%s:tools/spike2_emu/modes/sdk/prebuilt/mode.so" % sha],
                                   capture_output=True, check=True).stdout)
        real = mode_runtime.prebuilt_object
        mode_runtime.prebuilt_object = lambda arch="arm": so if arch == "arm" else real(arch)
        mode_runtime.prebuilt_is_current = lambda arch="arm": True
        mode_runtime.stale_reasons = lambda arch="arm": []
    card = os.path.join(out, "card.raw")
    lines = []
    t0 = time.time()

    def log(msg, *a, **k):
        lines.append(str(msg))
    try:
        engine.write_image(CARD, project, card, log=log, update=False)
    finally:
        with open(os.path.join(out, "write.log"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    result["write_secs"] = round(time.time() - t0)
    result["write_lines"] = [x for x in lines if any(w in x for w in (
        "Service menu", "left off", "full", "mode runtime", "refused", "error"))]
    print("written", card, result["write_secs"], "s")
    try:
        print(rig(slot, "bash riglock.sh take --slot %s PAD-2184 'PAD-2184 proof' 2>&1 | tail -1; bash killgame.sh >/dev/null 2>&1;"
                  " export PAD_CARD=%s; setsid bash watch.sh 20 > /tmp/pad2184_watch_%s.log 2>&1 < /dev/null &"
                  " sleep 2; echo started" % (slot, wsl_path(card), slot)))
        modelog = "f=$(ls -d /mnt/wsl/paddata/spike2/padslots/%s/root/dump/mode.log /home/*/padslots/%s/root/dump/mode.log " \
                  "2>/dev/null | head -1); [ -n \"$f\" ] && cat \"$f\"" % (slot, slot)
        want = "sub-pages: (armed|off)"
        import re
        text = ""
        t1 = time.time()
        while time.time() - t1 < 420:
            text = rig(slot, modelog)
            if re.search(want, text) and time.time() - t1 > 60:
                break
            time.sleep(15)
        time.sleep(20)
        text = rig(slot, modelog)
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(text)
        result["mode_log"] = [x for x in text.splitlines() if re.search(
            r"sub-pages|more settings", x, re.I)][:80]
    finally:
        rig(slot, "bash killgame.sh >/dev/null 2>&1; bash riglock.sh release %s PAD-2184 >/dev/null 2>&1; echo" % slot)
        try:
            os.remove(card)
        except OSError:
            pass
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    sys.exit(main())
