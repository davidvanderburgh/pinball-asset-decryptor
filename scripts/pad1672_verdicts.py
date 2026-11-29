"""PAD-1672: the verdict table of the video mode sweep (tools/spike2_emu/modes/newbuild/vmjob.sh on every newest build).

    python scripts/pad1672_verdicts.py <keep dir> <app frames dir> [results.tsv ...] > table.md

<keep dir>/<key>/ is what each job kept (check.txt, vmcheck.json, rig_<run>_<step>.png); <app frames dir> holds the
app player's frames of the same steps (app_<run>_<step>.png, scripts/proof_pad1660_rig.py's). Each held frame of the
machine is compared with the app's: the app's frame laid on the machine's glass as the runtime lays the stage (uniform
scale, centred: never stretched), the mean difference of the three channels, out of 255. The verdict of a build is its
last results.tsv line (a rerun's overrides the first run's), its checks vmcheck.py's as it stands now, run again on
what the job kept (runs.json: --runs <file>, default C:/tmp/PAD-1672/runs/runs.json).
"""
import glob
import json
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
CHECK = os.path.join(REPO, "tools", "spike2_emu", "modes", "newbuild", "vmcheck.py")

from PIL import Image, ImageChops, ImageStat

SLUG_RUNS = ("win", "loss")


def frames(d, app_dir):
    out, sizes = [], set()
    for app in sorted(glob.glob(os.path.join(app_dir, "app_*.png"))):
        name = os.path.basename(app)[4:]
        rig = os.path.join(d, "rig_" + name)
        if not os.path.isfile(rig):
            continue
        a = Image.open(app).convert("RGB")
        r = Image.open(rig).convert("RGB")
        sizes.add(r.size)
        k = min(r.size[0] / a.size[0], r.size[1] / a.size[1])
        w, h = round(a.size[0] * k), round(a.size[1] * k)
        a = a.resize((w, h), Image.LANCZOS)
        x, y = (r.size[0] - w) // 2, (r.size[1] - h) // 2
        r = r.crop((x, y, x + w, y + h))
        out.append(sum(ImageStat.Stat(ImageChops.difference(a, r)).mean) / 3)
    return out, sizes


def label(key):
    from pinball_decryptor.plugins.stern import mode_project as MP
    game, ver = key.rsplit("-", 1)
    try:
        return MP.title_label(game, ver)
    except Exception:                                     # noqa: BLE001
        return key


RUNS = "C:/tmp/PAD-1672/runs/runs.json"


def v_of(verdict, key):
    return verdict.get(key, ("-",))[0]


def main():
    global RUNS, NO_ACTION
    from pinball_decryptor.plugins.stern import cabinet_buttons as CB
    NO_ACTION = CB.NO_ACTION
    args = sys.argv[1:]
    if "--runs" in args:
        RUNS = args.pop(args.index("--runs") + 1)
        args.remove("--runs")
    keep, app_dir = args[0], args[1]
    verdict = {}
    for tsv in args[2:]:
        for line in open(tsv, encoding="utf-8", errors="replace"):
            f = line.rstrip("\n").split("\t")
            if len(f) >= 5:
                verdict[f[0]] = (f[2], f[4])
    rows = []
    for key in sorted(set(verdict) | {k for k in os.listdir(keep) if os.path.isdir(os.path.join(keep, k))}):
        d = os.path.join(keep, key)
        if os.path.isfile(os.path.join(d, "mode.log")):
            r = subprocess.run([sys.executable, CHECK, d, RUNS] + (["--noaction"] if key.split("-")[0] in NO_ACTION else []),
                               capture_output=True, text=True)
            open(os.path.join(d, "check.txt"), "w", encoding="utf-8").write(r.stdout)
            # a job that reached the checker (its verdict is the checks' own): the checks as they stand now decide
            if v_of(verdict, key) in ("pass", "fail") and (" checks: " in verdict[key][1] or "s FAIL " in verdict[key][1]):
                verdict[key] = ("pass" if r.returncode == 0 else "fail", verdict[key][1])
        try:
            info = json.load(open(os.path.join(d, "vmcheck.json")))
        except (OSError, ValueError):
            info = {}
        try:
            checks = [x.rstrip("\n") for x in open(os.path.join(d, "check.txt"), errors="replace")]
        except OSError:
            checks = []
        passed = sum(1 for x in checks if x.startswith("PASS"))
        failed = [x[5:] for x in checks if x.startswith("FAIL")]
        diffs, sizes = frames(d, app_dir)
        v, why = verdict.get(key, ("-", ""))
        cab = ""
        try:
            cab = next((x for x in open(os.path.join(d, "rules.txt")) if x.startswith("cabinet ")), "")
        except OSError:
            pass
        absent = {"live": "tilt=0" in cab, "slam": "slam=0" in cab}
        ends = "/".join("-" if absent.get(n) else
                        "yes" if any(x.startswith("PASS %s: ended from outside" % n) for x in checks) else "no"
                        for n in ("door", "live", "slam"))
        rows.append({
            "key": key, "label": label(key), "verdict": v, "checks": "%d/%d" % (passed, passed + len(failed)),
            "bits": "0x%x" % info.get("bits", 0) if info else "-",
            "win": (info.get("win") or {}).get("hash", "-") if info else "-",
            "loss": (info.get("loss") or {}).get("hash", "-") if info else "-",
            "frames": ("%d, %.2f to %.2f" % (len(diffs), min(diffs), max(diffs))) if diffs else "-",
            "glass": ", ".join("%dx%d" % s for s in sorted(sizes)) or "-",
            "ends": ends, "start_action": any("Start plays Action" in x for x in checks),
            "why": "; ".join(failed)[:200] or ("" if v == "pass" else why.split(" ", 3)[-1][:200]),
        })
    print("| Build | Verdict | Checks | Screen game bits | Win END hash | Loss END hash | Frames vs the app (n, mean "
          "difference of 255) | Glass | Ended by Service Select / tilt / slam | Notes |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        notes = ("Start plays Action. " if r["start_action"] else "") + (
            "No tilt or slam switch (a home edition). " if r["ends"].endswith("-/-") else "") + r["why"]
        print("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            r["label"], r["verdict"], r["checks"], r["bits"], r["win"], r["loss"], r["frames"], r["glass"], r["ends"],
            notes.strip()))
    json.dump(rows, open(os.path.join(keep, "verdicts.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
