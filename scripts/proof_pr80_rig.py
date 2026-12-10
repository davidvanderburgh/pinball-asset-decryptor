"""PR #80 emulator proof: a card whose only change of ours is its service menu gets the runtime, and keeps Insider
Connected; with Practice Mode (MODE SELECT) ticked too, Practice Mode still arms.

    python scripts/proof_pr80_rig.py <out> --slot N [--practice] [--runtime-from <git sha>]

A fresh Godzilla LE 1.16 project on the Service menu tab's Example layout (every stand-in row, nothing switched on;
--practice ticks MODE SELECT as well) is Written by the app's own code (engine.write_image) to <out>/card.raw, and
that card is booted on rig slot N, hidden and muted, so cardmodes.sh installs the card's OWN runtime. --runtime-from
puts that commit's prebuilt mode.so on the card instead of this tree's (the "before" of a runtime change).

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
    env = "export PAD_SLOT=%s PAD_LABEL=PAD-2024 PAD_HIDDEN=1 PAD_AUDIO=0; cd %s && " % (
        slot, wsl_path(os.path.join(REPO, "tools", "spike2_emu")))
    r = subprocess.run(["wsl.exe", "-d", DISTRO, "-u", "root", "-e", "bash", "-c", env + cmd],
                       capture_output=True, text=True, timeout=timeout)
    return r.stdout + r.stderr


def main():
    out = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1]
    practice = "--practice" in sys.argv
    sha = sys.argv[sys.argv.index("--runtime-from") + 1] if "--runtime-from" in sys.argv else ""
    os.makedirs(out, exist_ok=True)
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import engine, mode_runtime, service_menu as SM
    project = os.path.join(out, "proj")
    os.makedirs(project, exist_ok=True)
    write_extract_source(project, CARD)
    keys = [k for k in SM.TICK_KEYS if k in SM.STANDIN_OK]
    ex = SM.example_layout(keys, 2)
    SM.save(project, dict(ex, on=[SM.MSEL_KEY] if practice else []))
    result = {"practice": practice, "ticked": sorted(SM.on_keys(project)), "runtime_from": sha or "this tree"}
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
        "Service menu settings", "Insider", "Modes:", "mode runtime", "refused", "error", "MODE SELECT", "Practice"))]
    print("written", card, result["write_secs"], "s")
    try:
        print(rig(slot, "bash riglock.sh take --slot %s PAD-2024 'PR 80 proof' 2>&1 | tail -1; bash killgame.sh >/dev/null 2>&1;"
                  " export PAD_CARD=%s; setsid bash watch.sh 20 > /tmp/pr80_watch_%s.log 2>&1 < /dev/null &"
                  " sleep 2; echo started" % (slot, wsl_path(card), slot)))
        modelog = "f=$(ls -d /mnt/wsl/paddata/spike2/padslots/%s/root/dump/mode.log /home/*/padslots/%s/root/dump/mode.log " \
                  "2>/dev/null | head -1); [ -n \"$f\" ] && cat \"$f\"" % (slot, slot)
        want = "practice mode: (armed|off)" if practice else "armed: |insider"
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
            r"armed|insider|practice mode|settings|refused|not run|carries", x, re.I)][:40]
    finally:
        rig(slot, "bash killgame.sh >/dev/null 2>&1; bash riglock.sh release %s PAD-2024 >/dev/null 2>&1; echo" % slot)
        try:
            os.remove(card)
        except OSError:
            pass
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    sys.exit(main())
