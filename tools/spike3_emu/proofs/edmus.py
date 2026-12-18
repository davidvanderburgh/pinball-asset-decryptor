"""edmus.py - the Spike 3 Editions and Music Mode walk's pieces (PAD-2204; edmusproof.sh runs them, as root in WSL):

  python3 -I edmus.py stage <store card> <out dir> [--port <a .port>]
  python3 -I edmus.py walk <slot> <rank> <row> <from> <to> [<frames dir> <tag>]
  python3 -I edmus.py mark <dump dir> <marks file> <label>
  python3 -I edmus.py check <out dir>

`stage` builds the Modes tab's Try it set of a project with three music modes (Standard, Tone 700, Tone 1100) and two
editions (Standard, Dark Side) from a card in the shared store (/mnt/wsl/cards/spike3/cards/<id>). The slot is one
request's own recording (s3carriers.candidates: mono, 1.5-2.6 s, its sound named by no other request): mode 1 keeps
it, mode 2 plays a 700 Hz tone in its place, mode 3 a 1100 Hz one. The proof comes before the proven flag, so for this
build only, in this process, the music modes and EDITION are taken as offered (PAD_STERN_MODES_ANY=1 and the music's
title check passed by). MUSIC MODE's and EDITION's rows are found on the grown menu by name. Prints shell lines for
edmusproof.sh.

`walk` sets one row: from attract, the coin door open, into Adjustments > Machine Settings, page RANK of its list, row
ROW, Set new value from FROM to TO, then back out to attract. Frames of each step go to <frames dir>/<tag>_<n>.png.

`mark` appends the sizes of the slot's PCM files and mode.log's line count, under LABEL, to the marks file.

`check` reads the run's marks, PCM files, mode.log and NVM read-backs (nv.txt) and writes verdict.txt: VERDICT PASS
or FAIL, then one line per check."""
import hashlib
import json
import os
import re
import shlex
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)
try:                                        # -I leaves the user site out: numpy lives there on some hosts
    import site
    _u = site.getusersitepackages()
    if os.path.isdir(_u) and _u not in sys.path:
        sys.path.append(_u)
except Exception:                           # noqa: BLE001
    pass

MUSIC_NAMES = ["Standard", "Tone 700", "Tone 1100"]
EDITION_NAMES = ["Standard", "Dark Side"]
TONES = {2: 700.0, 3: 1100.0}
MUSIC_WALK = (3, 1, 2)                      # each value set in turn, then a sound fired
EDITION_TO = 2
TONE_PASS = 50.0                            # % of the window's energy at the mode's tone
STOCK_MAX = 20.0                            # mode 1: neither tone above this
SILENT_RMS = 30.0                           # int16 units: below this the window is silence
BAND_HZ = 15.0
MAX_CANDS = 8

# the service buttons (s3press.py): SPI bits 0..3; 15 the coin door interlock
SELECT, NEXT, PREV, BACK = 0, 1, 2, 3
DOOR = 15
ADJUSTMENTS_AT = 4                          # Main Menu: the 5th item
MACHINE_AT = 2                              # Adjustments: the 3rd item
BACKS_OUT = 6


# ---- pure parts (tests/test_pad2204_edmusproof.py) -------------------------------------------------------------
def parse_args(argv):
    """``(command, positional, options)`` or raise ValueError saying what is wrong."""
    if not argv:
        raise ValueError("no command")
    cmd, rest = argv[0], list(argv[1:])
    opts, pos, i = {}, [], 0
    while i < len(rest):
        a = rest[i]
        if a.startswith("--"):
            if a not in ("--port",) or i + 1 >= len(rest):
                raise ValueError("unknown option %s" % a)
            opts[a[2:]] = rest[i + 1]
            i += 2
            continue
        pos.append(a)
        i += 1
    need = {"stage": (2, 2), "walk": (5, 7), "mark": (3, 3), "check": (1, 1)}
    if cmd not in need:
        raise ValueError("unknown command %s" % cmd)
    lo, hi = need[cmd]
    if not lo <= len(pos) <= hi or (cmd == "walk" and len(pos) == 6):
        raise ValueError("%s takes %s arguments" % (cmd, lo if lo == hi else "%d or %d" % (lo, hi)))
    if cmd == "walk":
        try:
            nums = [int(x) for x in pos[1:5]]
        except ValueError:
            raise ValueError("walk: rank, row, from and to are numbers")
        if min(nums) < 0:
            raise ValueError("walk: rank, row, from and to are 0 or more")
    if opts and cmd != "stage":
        raise ValueError("--port is for stage")
    return cmd, pos, opts


def page_name(page):
    return page.get("name") or (page.get("path") or "").split(">")[-1].strip()


def find_row(menu, key=None, caption=None):
    """``(rank, row, page path, row dict)`` of the row named *key* (ours) or captioned *caption* (any row) in
    service_menu.pages' *menu*: rank its page's place in Machine Settings' list, row its place on the page. None when
    no page has it or its page is not in the list."""
    machine = list(menu.get("machine_list") or ())
    want = (caption or "").strip().lower()
    for page in menu.get("pages") or ():
        for i, r in enumerate(page.get("rows") or ()):
            hit = (key and r.get("key") == key) or (want and (r.get("caption") or "").strip().lower().rstrip(
                " (*)") == want.rstrip(" (*)"))
            if not hit:
                continue
            name = page_name(page)
            if name not in machine:
                return None
            return machine.index(name), i, page.get("path") or name, r
    return None


#: Machine Settings pages the machine lists with no adjustment row of their own (device pages), so the menu reader's
#: machine_list leaves them out: they follow Machine Operation on screen (WD Remastered LE 0.95's frames)
SCREEN_ONLY = ("Device Enables", "Coil Settings")


def screen_rank(machine_list, name):
    """*name*'s place on the Machine Settings screen: its place in *machine_list* plus the device pages listed before
    it. None when it is not in the list."""
    names = list(machine_list)
    if name not in names:
        return None
    shown = []
    for n in names:
        shown.append(n)
        if n == "Machine Operation":
            shown.extend(x for x in SCREEN_ONLY if x not in names)
    return shown.index(name)


def walk_steps(rank, row, frm, to):
    """The presses of one walk: ``[(button, times, wait s, what)]``. No wrap is assumed: the value goes up by NEXT and
    down by PREV."""
    d = to - frm
    steps = [(DOOR, 1, 1.0, "door open"),
             (SELECT, 1, 2.0, "into the menu"), (SELECT, 1, 2.0, "Main Menu"),
             (NEXT, ADJUSTMENTS_AT, 0.4, None), (SELECT, 1, 1.5, "Adjustments"),
             (NEXT, MACHINE_AT, 0.4, None), (SELECT, 1, 1.5, "Machine Settings"),
             (NEXT, rank, 0.4, None), (SELECT, 1, 2.0, "the page"),
             (NEXT, row, 0.4, None), (SELECT, 1, 1.5, "Set new value"),
             (NEXT if d > 0 else PREV, abs(d), 0.4, None), (SELECT, 1, 2.0, "value set"),
             (BACK, BACKS_OUT, 1.0, None), (DOOR, 1, 1.0, "door shut")]
    return [s for s in steps if s[1]]


def tone_share(samples, rate, hz, band=BAND_HZ):
    """% of *samples*' energy (DC left out) within *band* Hz of *hz*."""
    import numpy as np
    x = np.asarray(samples, dtype=np.float64)
    if len(x) < 16:
        return 0.0
    x = x - x.mean()
    p = np.abs(np.fft.rfft(x)) ** 2
    f = np.fft.rfftfreq(len(x), 1.0 / rate)
    total = float(p[1:].sum())
    if total <= 0:
        return 0.0
    return 100.0 * float(p[(f >= hz - band) & (f <= hz + band)].sum()) / total


def verdict_lines(checks):
    """verdict.txt's text from ``[(ok, line)]``."""
    ok = bool(checks) and all(c[0] for c in checks)
    return "VERDICT %s\n" % ("PASS" if ok else "FAIL") + "".join(
        "%s %s\n" % ("PASS" if c else "FAIL", line) for c, line in checks)


def parse_verdict(text):
    """``(ok, [(ok, line)])`` of verdict.txt's text; ok False when it has no VERDICT line."""
    lines = [l.rstrip("\r") for l in text.splitlines() if l.strip()]
    if not lines or not lines[0].startswith("VERDICT "):
        return False, []
    ok = lines[0].split()[1] == "PASS"
    checks = []
    for l in lines[1:]:
        word, _sp, rest = l.partition(" ")
        if word in ("PASS", "FAIL"):
            checks.append((word == "PASS", rest))
    return ok and all(c for c, _l in checks), checks


MODE_LINE = re.compile(r"music modes: mode (\d+) from here on")


def modes_logged(lines):
    """The music modes the runtime said it took, in order (a repeat of the last one dropped)."""
    out = []
    for l in lines:
        m = MODE_LINE.search(l)
        if m and (not out or out[-1] != int(m.group(1))):
            out.append(int(m.group(1)))
    return out


def in_order(seen, want):
    it = iter(seen)
    return all(any(s == w for s in it) for w in want)


FMT_LINE = re.compile(r"\[s3alsa\] '([^']+)': (\d+) Hz, (\d+) ch, format (\d+)")


def pcm_formats(text):
    """``{card name: (rate, channels, format)}`` from s3run's output (s3alsa's lines; the last one wins)."""
    return {m.group(1): (int(m.group(2)), int(m.group(3)), int(m.group(4))) for m in FMT_LINE.finditer(text)}


RATES = (22050, 32000, 44100, 48000)


def rate_from_marks(marks, name, ch=2, width=2):
    """The PCM's rate guessed from how fast pcm.<name> grew between the first and last marks (the nearest common
    rate), or None. For when s3alsa's format line is missing."""
    pts = [(m["t"], m["pcm"][name]) for m in marks if name in (m.get("pcm") or {})]
    if len(pts) < 2 or pts[-1][0] <= pts[0][0]:
        return None
    fps = (pts[-1][1] - pts[0][1]) / float(pts[-1][0] - pts[0][0]) / (ch * width)
    return min(RATES, key=lambda r: abs(r - fps)) if fps > 0 else None


# ---- stage -----------------------------------------------------------------------------------------------------
def wav(path, hz, secs, chans=1, rate=44100):
    import wave
    import numpy as np
    t = np.arange(int(rate * secs)) / float(rate)
    a = (0.5 * np.sin(2 * np.pi * hz * t)) if hz else np.zeros_like(t)
    s = (a * 32767).astype("<i2")
    if chans == 2:
        s = np.repeat(s, 2)
    with wave.open(path, "wb") as w:
        w.setnchannels(chans)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(s.tobytes())


def _project(proj, image, version, rel, secs):
    from pinball_decryptor.core import staged_changes as SC
    shutil.rmtree(proj, ignore_errors=True)
    slot = os.path.join(proj, *rel.split("/"))
    os.makedirs(os.path.dirname(slot))
    wav(slot, 0, secs)                                   # the "extract": the slot unchanged, so mode 1 is stock
    with open(slot, "rb") as f:
        md5 = hashlib.md5(f.read()).hexdigest()
    with open(os.path.join(proj, ".checksums.md5"), "w", newline="\n") as f:
        f.write("%s\t%s\n" % (rel, md5))
    with open(os.path.join(proj, ".extract_source.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"input_path": image, "input_name": os.path.basename(image), "size": 1, "mtime": 1,
                   "card_version": version}, f)
    tones = {}
    for m, hz in TONES.items():
        tones[str(m)] = os.path.join(proj, "tone%d.wav" % int(hz))
        wav(tones[str(m)], hz, secs)
    SC.save(proj, {"sound_modes": {"names": MUSIC_NAMES, "slots": {rel: tones}},
                   "editions": {"names": EDITION_NAMES},
                   "service_menu": {"on": ["music_mode", "edition"]}})


def _offer_unproven():
    """The proof comes before the proven flag: this build's music modes and EDITION offered, in this process only."""
    from pinball_decryptor.plugins.stern import sound_modes as SMo
    from pinball_decryptor.plugins.stern import spike3_music as S3MU
    os.environ[SMo.MODES_ANY_ENV] = "1"
    real = S3MU.title_refusal

    def refusal(prof, turns=False):
        why = real(prof, turns)
        if why and not turns and prof is not None:
            from pinball_decryptor.plugins.stern import mode_project as MP
            try:
                port = MP.read_port(MP.port_path(prof))
            except OSError:
                return why
            return "" if "sound_lookup" in port["site"] else why
        return why
    S3MU.title_refusal = refusal


def _keep_exec(patch_dir):
    """The game program staged whole (``<path>|whole|wN|`` whose path ends in /game) runs: shutil.copyfile leaves it
    without the exec bit on a Linux disk (a Windows folder shows every file as executable, so the app never meets
    this), and s3run.sh's cp keeps that mode."""
    try:
        with open(os.path.join(patch_dir, "patches"), encoding="utf-8") as f:
            for line in f:
                p = line.strip().split("|")
                if len(p) >= 3 and p[1] == "whole" and (p[0] == "game" or p[0].endswith("/game")):
                    os.chmod(os.path.join(patch_dir, p[2]), 0o755)
    except OSError:
        pass


def _store_reader(card):
    """``(reader, image path, closer)`` of a store card, with the two calls spike3_write makes
    beyond what clipproof's reader has: the game's own image.bin, and every regular file."""
    import clipproof
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader

    class Reader(clipproof.TreeReader):
        iter_regular_files = Ext4Reader.iter_regular_files

        def find_spike_assets(self, max_depth=6, root_ino=2):
            queue, seen = [(root_ino, 0)], set()
            while queue:                                  # breadth first, as on a card: the game's own first
                ino, depth = queue.pop(0)
                path = self._paths[ino]
                if path in seen or depth > max_depth or not os.path.isdir(path) or os.path.islink(path):
                    continue
                seen.add(path)
                img = os.path.join(path, "image.bin")
                if os.path.isfile(img) and not os.path.islink(img):
                    return self._ino(img), None
                node = self.read_inode(ino)
                queue.extend((c, depth + 1) for _n, c, t in self._iter_dir(node) if t == 2)
            return None, None

    reader, image, close = clipproof.open_card(card)
    r = Reader(os.path.join(card, "games"))
    return r, image, close


def stage(card, out, port=None):
    import s3carriers
    from pinball_decryptor.plugins.stern import mode_project as MP
    from pinball_decryptor.plugins.stern import menu_settings as MS
    from pinball_decryptor.plugins.stern import service_menu as SM
    from pinball_decryptor.plugins.stern import spike3_modes as S3M
    from pinball_decryptor.plugins.stern import spike3_write as W
    from pinball_decryptor.plugins.stern.spike3_music import PROGRAM_NAME
    if not os.path.isdir(card):
        print("REFUSED: %s is not a card in the shared store (s3store.py path names it)" % card)
        return 2
    _offer_unproven()
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    say = lambda m, *_a, **_k: print("[stage] " + str(m), file=sys.stderr)
    prog_path, image_path = s3carriers._paths(card)
    reader, image, close = _store_reader(card)
    try:
        game, version = MP.card_from_name(image)
        if not game:
            print("REFUSED: %s is not named as a Stern card" % image)
            return 2
        prof = MP.profile_for_card(game, version, ports_dir=os.path.dirname(port) if port else None, arch="a64")
        if prof is None:
            print("REFUSED: no Spike 3 port for %s %s" % (game, version))
            return 2
        dirs = W.project_sound_dirs(reader)
        main = next((f for _p, _n, f, stem in dirs if stem is None), None)
        if not main:
            print("REFUSED: the card has no sound container")
            return 2
        with open(prog_path, "rb") as f:
            stock = f.read()
        cands = s3carriers.candidates(prog_path, image_path)
        say("%d candidate slot(s)" % len(cands))
        got = None
        for req, sid, idx, secs in cands[:MAX_CANDS]:
            rel = "%s/idx%04d.wav" % (main, idx)
            proj, work = os.path.join(out, "proj"), os.path.join(out, "work")
            shutil.rmtree(work, ignore_errors=True)
            _project(proj, image, version, rel, secs)
            lines = []
            log = lambda m, *_a, **_k: (lines.append(str(m)), say(m))
            mplan = S3M.plan(proj, reader, work, log=log, real_card=False, sound_ok=(True, ""))
            names = [n for n, _s, _m in mplan.files()] if mplan is not None else []
            if mplan is not None and mplan.program and "sounds.cfg" in names:
                got = (req, sid, idx, secs, rel, mplan, work)
                break
            say("request %d (record %d) not taken: %s" % (req, idx, "; ".join(
                l for l in lines if "left out" in l) or "no music in the set"))
        if got is None:
            print("REFUSED: no candidate slot took the music modes (the lines above say why)")
            return 2
        req, sid, idx, secs, rel, mplan, work = got
        files = os.path.join(work, "files")
        S3M.stage_try_it_sounds(reader, mplan, files)
        S3M.stage_try_it_scenes(mplan, files)
        _keep_exec(os.path.join(files, S3M.GAMES_PATCH))
    finally:
        close()
    os.makedirs(files, exist_ok=True)
    for name, src, _mode in mplan.files():
        if name not in ("mode.so", PROGRAM_NAME):         # the program goes in games.patch (PAD-1324)
            shutil.copyfile(src, os.path.join(files, name))
    with open(mplan.program, "rb") as f:
        grown = f.read()
    rows = [(MS.MUSIC_MODE, len(MUSIC_NAMES), MUSIC_NAMES), (MS.EDITION, len(EDITION_NAMES), EDITION_NAMES)]
    plan_menu = SM.pages(stock, rows)                     # where a Write puts them
    run_menu = SM.pages(grown, [])                        # the program the slot runs, its rows by caption
    found = {}
    for key, cap in ((MS.MUSIC_MODE, MS.SETTINGS[MS.MUSIC_MODE][2]), (MS.EDITION, MS.SETTINGS[MS.EDITION][2])):
        want = find_row(plan_menu, key=key)
        seen = find_row(run_menu, caption=cap)
        if want is None:
            print("REFUSED: the menu has no place for %s (%s)" % (cap, plan_menu.get("refused") or "no page"))
            return 2
        if seen is not None and seen[:2] != want[:2]:
            print("REFUSED: the grown program shows %s at page %d row %d, the plan at page %d row %d"
                  % ((cap,) + seen[:2] + want[:2]))
            return 2
        say("%s: %s, page %d of Machine Settings, row %d%s" % (cap, want[2], want[0], want[1],
                                                                 "" if seen else " (the grown program not read)"))
        rank = screen_rank(plan_menu.get("machine_list") or (), page_name({"path": want[2]}))
        say("%s: the page is item %d of Machine Settings on screen" % (cap, rank))
        found[key] = (rank,) + tuple(want[1:])
    mr, ed = found[MS.MUSIC_MODE], found[MS.EDITION]
    lines = (("SO", mplan.payload["so"]), ("FILES", files), ("GAME_DIR", prof.game_dir),
             ("REQ", req), ("SID", sid), ("IDX", idx), ("SECS", "%.2f" % secs), ("SLOT_REL", rel),
             ("MUSIC_RANK", mr[0]), ("MUSIC_ROW", mr[1]), ("MUSIC_PAGE", mr[2]),
             ("MUSIC_DEFAULT", mr[3].get("default") or 1),
             ("ED_RANK", ed[0]), ("ED_ROW", ed[1]), ("ED_PAGE", ed[2]), ("ED_DEFAULT", ed[3].get("default") or 1),
             ("MUSIC_KEY", hashlib.sha1(MS.SETTINGS[MS.MUSIC_MODE][1].encode("ascii")).hexdigest()),
             ("ED_KEY", hashlib.sha1(MS.SETTINGS[MS.EDITION][1].encode("ascii")).hexdigest()))
    for k, v in lines:
        print("%s=%s" % (k, shlex.quote(str(v))))
    return 0


# ---- walk / mark -----------------------------------------------------------------------------------------------
def walk(slot, rank, row, frm, to, frames=None, tag="walk"):
    import time
    sys.path.insert(0, os.path.join(HERE, ".."))
    import s3press as P
    n = 0

    def grab(what):
        nonlocal n
        if not frames:
            return
        fs = P.frames(slot)
        if len(fs) >= 2:
            os.makedirs(frames, exist_ok=True)
            n += 1
            shutil.copyfile(fs[-2], os.path.join(frames, "%s_%02d_%s.png" % (tag, n, what.replace(" ", "_"))))
    for button, times, wait, what in walk_steps(rank, row, frm, to):
        for _k in range(times):
            if button == DOOR:
                P.setbit(slot, DOOR, what == "door shut")   # active low: released = open
            else:
                P.press(slot, button)
            time.sleep(wait)
        print("[walk] %s x%d%s" % ({SELECT: "SELECT", NEXT: "NEXT", PREV: "PREV", BACK: "BACK", DOOR: "DOOR"}[button],
                                   times, " (%s)" % what if what else ""), flush=True)
        if what:
            grab(what)
    return 0


def mark(dump, marks, label):
    import glob
    import time
    pcm = {os.path.basename(p)[4:]: os.path.getsize(p) for p in sorted(glob.glob(os.path.join(dump, "pcm.*")))}
    try:
        with open(os.path.join(dump, "mode.log"), "rb") as f:
            nlog = f.read().count(b"\n")
    except OSError:
        nlog = 0
    with open(marks, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"label": label, "t": time.time(), "pcm": pcm, "log": nlog}) + "\n")
    return 0


# ---- check -----------------------------------------------------------------------------------------------------
def _window(path, fmt, a, b):
    """The window's samples (the channels mixed down) between byte offsets *a* and *b*."""
    import numpy as np
    rate, ch, form = fmt
    if form != 2:
        raise ValueError("format %d (S16_LE only)" % form)
    step = 2 * ch
    a, b = a - a % step, b - b % step
    with open(path, "rb") as f:
        f.seek(a)
        raw = f.read(max(0, b - a))
    x = np.frombuffer(raw, dtype="<i2").astype(np.float64)
    return x.reshape(-1, ch).mean(axis=1) if ch > 1 and len(x) else x


def check(out):
    import numpy as np
    checks = []
    marks = []
    try:
        with open(os.path.join(out, "marks.jsonl"), encoding="utf-8") as f:
            marks = [json.loads(l) for l in f if l.strip()]
    except OSError:
        pass
    by = {m["label"]: m for m in marks}
    fmts = {}
    for name in ("run.out", "alsa.txt"):                 # alsa.txt: s3alsa's lines from the game's stderr
        try:
            with open(os.path.join(out, name), encoding="utf-8", errors="replace") as f:
                fmts.update(pcm_formats(f.read()))
        except OSError:
            pass
    try:
        with open(os.path.join(out, "mode.log"), encoding="utf-8", errors="replace") as f:
            log = f.read().splitlines()
    except OSError:
        log = []
    nv = {}
    try:
        with open(os.path.join(out, "nv.txt"), encoding="utf-8") as f:
            for l in f:
                p = l.split()
                if len(p) >= 2:
                    nv[p[0]] = " ".join(p[1:])
    except OSError:
        pass
    for m in MUSIC_WALK:
        got = nv.get("music_%d" % m, "none")
        checks.append((got == str(m), "Music Mode set to %d in the menu, the store reads %s" % (m, got)))
        a, b = by.get("fire_%d" % m), by.get("end_%d" % m)
        if not a or not b:
            checks.append((False, "Music Mode %d: the sound's marks are missing" % m))
            continue
        best = None
        for name, size in a["pcm"].items():
            fmt = fmts.get(name) or (rate_from_marks(marks, name) or 48000, 2, 2)
            path = os.path.join(out, "pcm." + name)
            if not os.path.isfile(path):
                continue
            try:
                x = _window(path, fmt, size, b["pcm"].get(name, size))
            except ValueError as e:
                checks.append((False, "pcm.%s: %s" % (name, e)))
                continue
            rms = float(np.sqrt(np.mean(x * x))) if len(x) else 0.0
            if best is None or rms > best[0]:
                best = (rms, name, x, fmt[0])
        if best is None or best[0] < SILENT_RMS:
            checks.append((False, "Music Mode %d: the request played nothing (level %.0f)"
                           % (m, best[0] if best else 0.0)))
            continue
        rms, name, x, rate = best
        shares = {hz: tone_share(x, rate, hz) for hz in TONES.values()}
        if m in TONES:
            s = shares[TONES[m]]
            checks.append((s >= TONE_PASS, "Music Mode %d: the request played the %d Hz tone, %.0f%% of the sound "
                           "(%.0f%% needed; pcm.%s)" % (m, TONES[m], s, TONE_PASS, name)))
        else:
            worst = max(shares.values())
            checks.append((worst < STOCK_MAX, "Music Mode %d: the request played the game's own sound (level %.0f, "
                           "tones %s; under %.0f%% needed; pcm.%s)" % (
                               m, rms, ", ".join("%d Hz %.0f%%" % (hz, s) for hz, s in sorted(shares.items())),
                               STOCK_MAX, name)))
    seen = modes_logged(log)
    checks.append((in_order(seen, MUSIC_WALK), "the runtime took modes %s (%s wanted, in order)"
                   % (", ".join(map(str, seen)) or "none", ", ".join(map(str, MUSIC_WALK)))))
    got = nv.get("edition", "none")
    checks.append((got == str(EDITION_TO), "Edition set to %d in the menu, the store reads %s" % (EDITION_TO, got)))
    text = verdict_lines(checks)
    with open(os.path.join(out, "verdict.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(text, end="")
    return 0 if text.startswith("VERDICT PASS") else 1


def main(argv):
    try:
        cmd, pos, opts = parse_args(argv)
    except ValueError as e:
        print("edmus: %s\n\n%s" % (e, __doc__), file=sys.stderr)
        return 2
    if cmd == "stage":
        return stage(pos[0], pos[1], port=opts.get("port"))
    if cmd == "walk":
        return walk(int(pos[0]), *[int(x) for x in pos[1:5]], *(pos[5:7] or [None, "walk"]))
    if cmd == "mark":
        return mark(*pos)
    return check(pos[0])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
