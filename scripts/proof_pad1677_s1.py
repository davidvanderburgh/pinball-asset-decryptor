"""PAD-1677 Spike 1 match check: what reached the DMD against the native dots, shade for shade.

    python scripts/proof_pad1677_s1.py <runs dir>       (after tools/padvm/proof_s1.sh has run each vm_<run>)

For each run and chosen step: the runtime's own DOTS hash (its padvm.log) against the native runner's (runs.json,
vmrun --dots ... --mono with the document's bands), and the DMD frame the game sent at the held step (<run>_<step>.dmd,
from the /dev/spi0 capture: 4 bit-planes of 128 x 32, tools/spike1_emu/s1dmd.py) against the native dots' shades
(a mono dot of level L is L x the panel colour / 15, so L = red / 17). Writes rig/result.json and a side-by-side PNG
per step (native | DMD), and prints a line per step.
"""
import json
import os
import re
import sys


def dmd_levels(frame):
    """128 x 32 grey levels (0-15) of one 2048-byte DMD frame."""
    out = []
    for y in range(32):
        for x in range(128):
            i = y * 128 + x
            v = 0
            for p in range(4):
                if frame[p * 512 + i // 8] >> (7 - (i & 7)) & 1:
                    v |= 1 << p
            out.append(v)
    return out


def native_levels(rgb):
    return [rgb[i * 3] // 17 for i in range(128 * 32)]


def picture(a, b, path):
    from PIL import Image
    s = 5
    im = Image.new("RGB", (128 * s * 2 + 12, 32 * s), (20, 22, 26))
    for k, lv in enumerate((a, b)):
        for i, v in enumerate(lv):
            x, y = i % 128, i // 128
            c = (255 * v // 15, 140 * v // 15, 26 * v // 15)
            im.paste(c, (k * (128 * s + 12) + x * s, y * s, k * (128 * s + 12) + x * s + s - 1, y * s + s - 1))
    im.save(path)


def main():
    out = os.path.abspath(sys.argv[1])
    runs = json.load(open(os.path.join(out, "runs.json"), encoding="utf-8"))["runs"]
    rig = os.path.join(out, "rig")
    result = {}
    for k, r in runs.items():
        log = os.path.join(rig, "%s_padvm.log" % k)
        mach = dict(re.findall(r"^DOTS (\d+) ([0-9a-f]+)", open(log).read(), re.M)) if os.path.isfile(log) else {}
        end = re.findall(r"END (steps=\S+ hash=\S+ outcome=\S+ score=\S+)", open(log).read()) if os.path.isfile(log) else []
        res = {"native_end": r["end"], "machine_end": end[-1] if end else None, "steps": {}}
        nat_end = "steps=%s hash=%s outcome=%s score=%s" % (r["end"]["steps"], r["end"]["hash"], r["end"]["outcome"],
                                                            r["end"]["score"])
        res["end_same"] = res["machine_end"] == nat_end
        for n in r["steps_chosen"]:
            st = {"native_dots": r["dots"].get(str(n)), "machine_dots": mach.get(str(n))}
            st["dots_same"] = st["native_dots"] is not None and st["native_dots"] == st["machine_dots"]
            dmd = os.path.join(rig, "%s_%05d.dmd" % (k, n))
            rgb = os.path.join(out, "dots_%s_%d.rgb" % (k, n))
            if os.path.isfile(dmd) and os.path.isfile(rgb):
                a, b = native_levels(open(rgb, "rb").read()), dmd_levels(open(dmd, "rb").read())
                st["dmd_dots_differing"] = sum(1 for x, y in zip(a, b) if x != y)
                picture(a, b, os.path.join(rig, "pair_%s_%05d.png" % (k, n)))
            res["steps"][str(n)] = st
            print(k, n, st)
        print(k, "END", res["machine_end"], "SAME" if res["end_same"] else "DIFFERENT from " + nat_end)
        result[k] = res
    with open(os.path.join(rig, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)


if __name__ == "__main__":
    main()
