"""PAD-2688 rig proof: a mode folder whose light shows play light by light patterns, and the check of a run's log.

    proof_pad2688_stage.py <title> <out dir>          stage it (the app's Python)
    proof_pad2688_stage.py check <out dir> <log>      every color the runtime says it painted, against the pattern

Each song of the title gets one show: 1.5 s of a pattern made for this cabinet, over and over, then a pattern made for
another one. Every light has its own color in every frame, so a wrong light or a wrong moment shows."""
import json, os, re, shutil, sys
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
from proof_pad2639_stage import T  # noqa: E402 - the titles, their ports and songs; it sets the paths up
OWN_MS, GUEST_MS, PER, N = 1500, 600000, 25, 40
GUEST = [{"name": "G%d" % i, "lane": i // 12, "side": -1 if i % 12 < 6 else 1, "u": i % 6 * 199} for i in range(24)]


def own(f, k):
    return (f * 6 + 5) << 16 | (k * 37 + 11) % 256 << 8 | (k // 7 * 50 + 40) % 256


def guest(f, k):
    return (k * 10 + 9) << 16 | (200 - f * 4) << 8 | 77


def pattern(CR, folder, name, places, colour):
    frames = [b"".join(colour(f, k).to_bytes(3, "big") for k in range(len(places))) for f in range(N)]
    CR.save(folder, name, "", places, CR.pack(PER, len(places), frames), CR.PATTERN)


def stage(title, out):
    from pinball_decryptor.plugins import maker_lights as ML
    from pinball_decryptor.plugins.stern import cab_rec as CR
    maker, label, songs = T[title]
    mk = __import__(maker) if maker else None
    port = mk.load_port(label) if mk else ML.maker_module("jjp").load_port(label)
    if title == "gnr":                 # which song is on depends on the pick at song select: a show for each of them
        songs = sorted({n[3:] + ".ogg" for n in re.findall(r"\bse_BG_GnR_\w+", json.dumps(port["sounds"]))})
    shutil.rmtree(out, ignore_errors=True)
    folder = os.path.join(out, "modes")
    os.makedirs(folder)
    lights = ML.layout(port["lamps"])
    pattern(CR, folder, "Own pattern", lights, own)
    pattern(CR, folder, "Guest pattern", GUEST, guest)
    pattern(CR, folder, "Not played", GUEST, guest)
    step = lambda name, ms: {"fx": "rec", "ms": ms, "rec": name, "from": 0, "again": True, "blend": 0}   # noqa: E731
    steps = [step("Own pattern", OWN_MS), step("Guest pattern", GUEST_MS)]
    ML.save(folder, lights, [dict(name="pattern_%d" % (i + 1), loop=False, song=ML.song_key(r), slot=ML.song_slot(ML.song_key(r)),
                                  blades=steps, speakers=steps) for i, r in enumerate(songs)])
    if maker == "mkpbmodes":
        os.makedirs(os.path.join(out, "vm"))
        mk.build_cfg(folder, port, os.path.join(out, "vm"))
    elif mk:
        mk.stage(folder, os.path.join(out, "pad"), port)
    with open(os.path.join(out, "expect.json"), "w") as f:
        json.dump({"names": [x["name"] for x in lights], "map": CR.source_map(CR.listing(folder)[0]["places"], lights)}, f)
    for d, _s, names in os.walk(out):
        for n in names:
            if n.endswith(".bin"):
                print(os.path.relpath(os.path.join(d, n), out), os.path.getsize(os.path.join(d, n)))


def check(out, log):
    with open(os.path.join(out, "expect.json")) as f:
        e = json.load(f)
    at = {n: k for k, n in enumerate(e["names"])}
    good = bad = 0
    seen = {"own": 0, "guest": 0}
    with open(log, encoding="utf-8", errors="replace") as f:
        for ln in f:
            m = re.search(r'light show "pattern_\d+" (\d+) ms in: (.*)', ln)
            for name, got in re.findall(r"([^,]+?) #?([0-9a-f]{6})\b", m.group(2)) if m else ():
                name = name.strip()
                if name not in at:
                    continue
                t, k = int(m.group(1)), at[name]
                src = e["map"][k]
                want = own(t // PER % N, k) if t < OWN_MS else guest((t - OWN_MS) // PER % N, src) if src >= 0 else 0
                ok = int(got, 16) == want
                good, bad = good + ok, bad + (not ok)
                seen["own" if t < OWN_MS else "guest"] += 1
                print("%s %5d ms %-24s painted %s pattern %06x" % ("ok " if ok else "BAD", t, name, got, want))
    print("CHECK %d right, %d wrong; own cabinet's %d, other cabinet's %d" % (good, bad, seen["own"], seen["guest"]))
    return 0 if good and not bad and all(seen.values()) else 1


if __name__ == "__main__":
    sys.exit(check(*sys.argv[2:]) if sys.argv[1] == "check" else stage(*sys.argv[1:]))
