"""partsproof.py - a mode's own sounds, its lights and its wait for a multiball, all in one Spike 3 run (PAD-2505).

    python3 partsproof.py stage <store card> <out> [--calls 1,2,..] [--music 1,..]   # the Try it set of one mode
    python3 partsproof.py watch <slot> <out.npz>      # beside the run: the lamps, the PCM's size and mode.log, 10 a second
    python3 partsproof.py check <out.npz> <pcm> <port> [--rate 44100] [--all]        # the verdict lines

The mode is built through the app's own code (mode_project.new_mode, spike3_modes.plan), with the three "seen in the
emulator" lists opened for this build in this process only: a build goes in the lists once its run has passed.
partsproof.sh runs the three steps; play.sh's PROOF=parts plays the game.
"""
import glob
import json
import os
import re
import shlex
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "..")]

MODE_NAME = "PARTS TEST"
SECONDS = 30
#: file name, tone, seconds: the four sounds, each a tone no callout holds for this long
TONES = (("own_start.wav", 500, 1.5), ("own_shot.wav", 620, 1.0), ("own_music.wav", 770, 6.0),
         ("own_end.wav", 1000, 1.5))
MUSIC_HZ = TONES[2][1]
SHOT_RGB, ALL_RGB = "#ff00ff", "#00ff00"      # the shots that score blink the first, every other insert pulses the second
VAL, HI, NODES, IDX = 20, 7356, 16, 96        # s3leds.py's block (padled.h)
LAMP = re.compile(r"^lamp\s+(\d+)\s+(\S+)\s+(.*?)\s+# lamp \d+, I/O group (\d+) index (\d+)")


def lamps(text):
    """``[(name, shot mask, node, index)]`` of a port's lamp lines."""
    return [(m.group(3), int(m.group(2), 0), int(m.group(4)), int(m.group(5)))
            for m in map(LAMP.match, text.splitlines()) if m]


def boards(game):
    """[the board of I/O group 1, 2, ..]: a group is a place in the game's own list of its boards, and the list skips
    numbers (Fallout's tenth board is number 12)."""
    sys.path.insert(0, os.path.dirname(HERE))
    import s3nodes
    e = s3nodes.Elf(game)
    return [n for n, _code, _flags in s3nodes.directory(e, s3nodes.catalog(e)[1])]


def program(card):
    """The game program of a store card folder, "" when there is none."""
    found = [f for f in glob.glob(os.path.join(card, "games", "*", "game")) if card and os.path.isfile(f)]
    return found[0] if len(found) == 1 else ""


def lit_shots(prof, text, start, n=3):
    """The first *n* shots of the port, other than *start*, that a lamp line is tied to."""
    masks = [m for _n, m, _b, _i in lamps(text) if m]
    return [s for s, bits in prof.shots if s != start and any(m & bits for m in masks)][:n]


def stage(card, out, calls=(), music=(), shots=""):
    import clipproof
    import edmus
    from pinball_decryptor.core import preview
    from pinball_decryptor.plugins.stern import mode_project as MP
    from pinball_decryptor.plugins.stern import mode_sounds as MS
    from pinball_decryptor.plugins.stern import spike3_modes as S3M
    from pinball_decryptor.plugins.stern.spike3_music import PROGRAM_NAME
    real = preview.enabled
    preview.enabled = lambda feature: feature == "modes" or real(feature)
    shutil.rmtree(out, ignore_errors=True)
    project, work = os.path.join(out, "proj"), os.path.join(out, "work")
    files = os.path.join(work, "files")
    os.makedirs(project)
    reader, image, close = edmus._store_reader(card)
    game, version = MP.card_from_name(image)
    card_version, prof = version, MP.profile_for_card(game, version, arch="a64")
    if prof is None:
        print("REFUSED: no Spike 3 port for %s %s" % (game, version))
        return 2
    game, version = prof.game_dir, prof.version           # 0.88, as the tables have it, not the card's 0.88.0
    if calls:
        MS.TITLES_A64[(game, version)] = MS.Carriers(key_mask=0, calls=tuple(calls), music=tuple(music),
                                                     status="census", swap=True)
    key = MP.table_key(game, version, "a64")
    MP.LAMPS_PROVEN = frozenset(MP.LAMPS_PROVEN) | {key}
    MP.STACK_BALLS_PROVEN = frozenset(MP.STACK_BALLS_PROVEN) | {key}
    MP._PROFILES_CACHE.clear()
    prof = MP.profile_for_card(game, version, arch="a64")
    try:
        for part in ("own_sound", "lights", "stack"):
            if not prof.can(part):
                print("REFUSED: %s: %s" % (part, prof.why_not(part)))
                return 2
        with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"input_path": image, "input_name": os.path.basename(image), "size": 1, "mtime": 1,
                       "card_version": card_version}, f)
        port = os.path.normpath(os.path.join(HERE, "..", "..", "spike2_emu", "modes", "sdk", "ports", "spike3",
                                             "%s-%s.port" % (game, version)))
        with open(port, encoding="utf-8") as f:
            text = f.read()
        start = prof.example_start_shot
        scoring = [s for s in shots.split("|") if s] or lit_shots(prof, text, start)
        spec = MP.ModeSpec(name=MODE_NAME, title=prof.key, start_shot=start, start_count=3, seconds=SECONDS,
                           scoring_shots=scoring, screen=False, countdown=False, stack=False, lights=True,
                           light_color=ALL_RGB, light_shots=SHOT_RGB, light_shots_pattern="blink")
        spec.sound_start, spec.sound_shot, spec.music, spec.end_sound = (t[0] for t in TONES)
        folder = MP.mode_folder(project, MP.new_mode(project, MODE_NAME, spec)[0])
        for name, hz, secs in TONES:
            edmus.wav(os.path.join(folder, name), hz, secs, 2)

        def say(m, *_a, **_k):
            print("[stage] " + str(m), file=sys.stderr)

        mplan = S3M.plan(project, reader, work, log=say, real_card=False, sound_ok=(True, ""))
        if mplan is None or MODE_NAME not in (mplan.names or ()):
            print("REFUSED: the Try it set has no %s (the lines above say why)" % MODE_NAME)
            return 2
        os.makedirs(files, exist_ok=True)
        S3M.stage_try_it_sounds(reader, mplan, files)
        S3M.stage_try_it_scenes(mplan, files)
    finally:
        close()
    for name, src, _mode in mplan.files():
        if name not in ("mode.so", PROGRAM_NAME):         # the program goes in games.patch (PAD-1324)
            shutil.copyfile(src, os.path.join(files, name))
    for k, v in (("SO", mplan.payload["so"]), ("FILES", files), ("PORT", port),
                 ("TRIGGER_SW", clipproof.switch_name(start)),
                 ("SHOT_SWS", "|".join(clipproof.switch_name(s) for s in scoring))):
        print("%s=%s" % (k, shlex.quote(str(v))))
    return 0


# ---- watch -----------------------------------------------------------------------------------------------------
def _forget(path):
    try:
        os.remove(path)
    except OSError:
        pass


def watch(slot, out, secs=1500):
    """Samples until ``<out>.stop`` appears; the last run's own files on the slot are taken away first."""
    import numpy as np
    d = "/var/tmp/pad-s3/slot%d/connectivity.up/dump/" % int(slot)
    led = "/var/tmp/pad-s3/slot%d/dump/padled" % int(slot)          # the bridge's (PAD_S3_LAMPS=1)
    for p in (out, out + ".stop", d + "mode.log", d + "pcm.default", led):
        _forget(p)
    times, blocks, sizes, log, seen, t0 = [], [], [], [], 0, time.time()
    while time.time() - t0 < secs and not os.path.exists(out + ".stop"):
        time.sleep(0.1)
        try:
            with open(led, "rb") as f:
                b = f.read(HI + NODES * 4 * IDX)
            with open(d + "mode.log", "rb") as f:
                f.seek(seen)
                new = f.read()
        except OSError:
            continue
        cut = new.rfind(b"\n") + 1
        seen += cut
        log += [(time.time() - t0, x.decode("utf-8", "replace")) for x in new[:cut].splitlines()]
        if len(b) < HI + NODES * 4 * IDX:
            continue
        try:
            sizes.append(os.path.getsize(d + "pcm.default"))
        except OSError:
            sizes.append(0)
        times.append(time.time() - t0)
        blocks.append(np.frombuffer(b[VAL:VAL + NODES * IDX] + b[HI:], "u1"))
    np.savez_compressed(out, t=np.array(times), b=np.array(blocks), pcm=np.array(sizes),
                        log=np.array(json.dumps(log)))
    print("[watch] %d samples, %d log lines" % (len(times), len(log)))
    return 0


# ---- check -----------------------------------------------------------------------------------------------------
def tones(pcm, rate, chans=2):
    """``{hz: [(from s, to s, share)]}`` of the four tones in a raw PCM file."""
    import numpy as np
    a = np.memmap(pcm, "<i2", "r")
    n = rate // 4
    fr = np.fft.rfftfreq(n, 1.0 / rate)
    win, found = np.hanning(n), {t[1]: [] for t in TONES}
    for k in range(len(a) // (n * chans)):
        x = np.asarray(a[k * n * chans:(k + 1) * n * chans], float).reshape(-1, chans).mean(1)
        p = abs(np.fft.rfft(x * win)) ** 2
        tot = p[fr > 60].sum() + 1e6
        for hz, runs in found.items():
            s = p[(fr > hz - 9) & (fr < hz + 9)].sum() / tot
            if s > .12:
                if runs and k - runs[-1][1] <= 2:
                    runs[-1][1:] = [k, max(runs[-1][2], s)]
                else:
                    runs.append([k, k, s])
    return {hz: [(a_ / 4.0, (b_ + 1) / 4.0, round(float(s), 2)) for a_, b_, s in runs if b_ > a_ or s > .4]
            for hz, runs in found.items()}


def log_times(log, pattern):
    return [(t, line) for t, line in log if re.search(pattern, line)]


def music_runs(log):
    """``[(from, to)]``: the seconds the runtime played a mode's music from its start to its fade at the end."""
    out, at = [], None
    for when, line in log_times(log, r"own sound: music \d+ (started|fades out at the end)"):
        if " started" in line:
            at = when
        elif at is not None:
            out.append((at, when))
            at = None
    return out


def music_kept(runs, spans, slack=1.0):
    """``(seconds, heard)`` of the longest of *runs*: how long it was, and how much of it the music's tone (*spans*,
    :func:`tones`'s) was heard, both on the recording's clock."""
    if not runs:
        return 0.0, 0.0
    a, e = max(runs, key=lambda r: r[1] - r[0])
    return e - a, sum(max(0.0, min(s[1], e + slack) - max(s[0], a - slack)) for s in spans)


def lit_mask(log):
    """The shots the mode's own inserts were held for, off the runtime's line ("lamps: 3 insert(s) held (shots HI_LO)")."""
    for _when, line in log_times(log, r"held \(shots [0-9a-f]+_[0-9a-f]+\)"):
        return int(re.search(r"shots ([0-9a-f]+_[0-9a-f]+)", line).group(1).replace("_", ""), 16)
    return 0


def lamp_does(levels):
    """"blink", "pulse" or "still": what an insert's wires (columns, up to three) did in the mode (rows, in time)."""
    import numpy as np
    how = "still"
    for x in levels.T:
        seen, turns = set(np.unique(x).tolist()), int((np.diff(x) != 0).sum())
        if seen == {0, 255} and turns > 20:
            return "blink"
        if len(seen) > 10 and turns > 50:
            how = "pulse"
    return how


def check(npz, pcm, port, rate=44100, every=False, game=""):
    import numpy as np
    z = np.load(npz)
    t, b, log = z["t"], z["b"], json.loads(str(z["log"]))
    starts = log_times(log, re.escape(MODE_NAME) + r" START \(")
    ends = log_times(log, re.escape(MODE_NAME) + r" (END|OVER)")
    for when, line in log_times(log, r"PARTS TEST|start a mode:|multiball|lamps: .*(held|handed)|in_game . -> ."):
        print("  %7.1f  %s" % (when, line[:170]))
    ok, heard = {}, tones(pcm, rate)
    for name, hz, _s in TONES:
        print("%s %d Hz: %s" % (name, hz, heard[hz][:10]))
    # the recording's clock: how long its file was at each of the log's times
    runs = [tuple(np.interp(r, t, z["pcm"] / (4.0 * rate))) for r in music_runs(log)]
    secs, kept = music_kept(runs, heard[MUSIC_HZ])
    print("its longest run's music: %.1f s of %.1f s heard" % (kept, secs))
    ok["sounds"] = all(heard[hz] for _n, hz, _s in TONES) and secs >= 0.8 * SECONDS and kept >= 0.85 * secs
    with open(port, encoding="utf-8") as f:
        rows = lamps(f.read())
    board = boards(game) if game else [g + 2 for g in range(NODES)]     # with no game to read: the first nine groups' rule
    rows = [(name, mask, board[group - 1], idx) for name, mask, group, idx in rows if 0 < group <= len(board)]
    if starts:
        # its longest run: a multiball of the game's own can cut a run short
        a, e = max(((x[0], min([y[0] for y in ends if y[0] > x[0]] or [x[0] + SECONDS])) for x in starts),
                   key=lambda r: r[1] - r[0])
        during = (t > a + 1) & (t < e - 1)
        v = b[:, :NODES * IDX].reshape(-1, NODES, IDX)

        # the lit shots' inserts blink (0 and full, nothing between), the rest pulse
        lit = lit_mask(log)
        got = {"blink": [], "pulse": [], "still": []}
        for name, mask, node, idx in rows:
            c = v[during, node, idx:idx + 3].astype(int)
            how = lamp_does(c[:, :1])
            if how == "still":                          # a colour insert's green and blue: the wires after it
                how = lamp_does(c)
            got[how].append(name)
            if how != ("blink" if mask & lit else "pulse") and (mask or every):
                print("  %-30s %#14x board %d wire %-3d %s" % (name[:30], mask, node, idx, how))
        want = sorted(name for name, mask, _g, _i in rows if mask & lit)
        print("during the mode, %d samples: %d inserts blink (%s), %d pulse, %d neither; lit shots' inserts: %s" % (
            during.sum(), len(got["blink"]), ", ".join(got["blink"]), len(got["pulse"]), len(got["still"]),
            ", ".join(want)))
        ok["lights"] = bool(want) and set(want) <= set(got["blink"]) and len(got["pulse"]) >= 0.8 * (len(rows) - len(want))
    held = log_times(log, re.escape(MODE_NAME) + r" not started \(.*multiball")
    ok["wait"] = bool(held) and any(s[0] > held[0][0] for s in starts)
    print("sounds %s, lights %s, wait %s (held back %d times, started %d times)" % (
        *("PASS" if ok.get(k) else "FAIL" for k in ("sounds", "lights", "wait")), len(held), len(starts)))
    return 0 if len(ok) == 3 and all(ok.values()) else 1


def main(argv):
    every, argv = "--all" in argv, [a for a in argv if a != "--all"]
    opts, rest, i = {}, [], 0
    while i < len(argv):
        if argv[i] in ("--calls", "--music", "--shots", "--rate", "--game"):
            opts[argv[i][2:]] = argv[i + 1]
            i += 2
        else:
            rest.append(argv[i])
            i += 1

    def ids(k):
        return [int(x) for x in opts.get(k, "").split(",") if x]

    if rest[:1] == ["stage"] and len(rest) == 3:
        return stage(rest[1], rest[2], ids("calls"), ids("music"), opts.get("shots", ""))
    if rest[:1] == ["watch"] and len(rest) == 3:
        return watch(rest[1], rest[2])
    if rest[:1] == ["check"] and len(rest) == 4:
        return check(rest[1], rest[2], rest[3], int(opts.get("rate", 44100)), every,
                     opts.get("game") or program(os.environ.get("CARD", "")))
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
