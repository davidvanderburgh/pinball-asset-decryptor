"""The score feed's initials (PAD-2645) proven in a grown Spike 1 game program on the emulator rig, hidden and muted.

    python3 proof_initials.py <card.iso> <grown dir: game + padvm/> <out dir> <prefix> <step>...      (root, in WSL)

A grown dir without padvm/ is run as a real card is: the log is then the recorder's, in /dump/padvm/.

A pty stands in for the USB serial adapter; what comes out of it is what the relay beside the machine reads. The steps, in
the order given, all in one boot:

  yes N    a game of N players, Yes, each one's initials typed (JIM, BEA, A 1, Z)
  no       a game answered No
  quiet    a game nobody answers
  idle     a game answered Yes, and nobody types: sent with no initials after 30 s
  off / on the operator menu's SCORE FEED INITIALS row set (the feature adjustments' last)
  high     the stored high scores lowered to 1,000 in the game's memory, then a game answered Yes whose player signs the
           game's own table: nobody types twice
  plain    a game with the row off: sent without asking
  reboot   the game program ended and started again
  hold     wait until <out dir>/<prefix>_go exists (to look around by hand)

PROOF_SOUND=1 (PAD-2695) keeps all the game plays in <prefix>_sound.raw (16 bit stereo, 44100) and, in _sound.json, where in
it each line of the report was said. Nothing is heard.

PROOF_LAMPS=1 (PAD-2700) keeps the node bus's traffic in <prefix>_bus.raw and, in _bus.json, how much of it there was at each
moment and when the page went up and down. proof_lamps.py reads what every lamp did from them.

stop.sh ends every Spike 1 run in this WSL, so nothing else may be using the rig."""
import fcntl
import json
import os
import re
import subprocess
import sys
import threading
import time
import tty

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
EMU = os.path.join(REPO, "tools", "spike1_emu")
sys.path.insert(0, EMU)
import s1dmd                                                                          # noqa: E402

CARD, GROWN, OUT, PFX = sys.argv[1:5]
STEPS = sys.argv[5:]
WORK = os.environ.setdefault("S1_WORK", "/home/david/s1emu_pad2645")
LOG = os.path.join(WORK, "game", "padvm", "padvm.log")
if not os.path.isdir(os.path.join(GROWN, "padvm")):                # as on a real card (PAD-2689): s1_rec.h
    LOG = os.path.join(WORK, "rootfs", "dump", "padvm", "padvm.log")
CAP = os.path.join(WORK, "spi0.cap")
ROW_FILE = "pad_scorefeed.cfg"
INITIALS = ["JIM", "BEA", "A 1", "Z"]
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 "
FPS = 60
T0 = time.time()
os.makedirs(OUT, exist_ok=True)
report = open(os.path.join(OUT, PFX + "_run.txt"), "w", buffering=1)


SOUND = os.environ.get("PROOF_SOUND")
pcm, marks = os.path.join(OUT, PFX + "_sound.raw"), []


LAMPS, bus_marks = os.environ.get("PROOF_LAMPS"), []


def bus_size():
    try:
        return os.path.getsize(os.path.join(WORK, "ttyS4.cap"))
    except OSError:
        return 0


def bus_watch():
    """Where in the bus's traffic each moment is: [seconds, bytes so far, what the log says of the page then]."""
    seen = 0
    while True:
        words = re.findall(r"asking whether|the lamps are the game's again|a game starts|the game is over", log())
        for w in words[seen:] or [""]:
            bus_marks.append([time.time() - T0, bus_size(), w])
        seen = len(words)
        time.sleep(0.04)


def say(text):
    if SOUND:
        marks.append([os.path.getsize(pcm) // 4, text])
        with open(os.path.join(OUT, PFX + "_sound.json"), "w") as f:
            json.dump(marks, f)
    print("[%4d] %s" % (time.time() - T0, text), flush=True)
    report.write("[%4d] %s\n" % (time.time() - T0, text))


def check(ok, what):
    say(("ok    " if ok else "WRONG ") + what)
    if not ok:
        raise SystemExit("PROOF: " + what)


def log():
    try:
        with open(LOG, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def until(test, secs, step=0.15):
    end = time.time() + secs
    while time.time() < end:
        got = test()
        if got:
            return got
        time.sleep(step)
    return None


def ball(*args):
    subprocess.run([sys.executable, os.path.join(EMU, "s1ball.py"), *args, "--work", WORK], stdout=subprocess.DEVNULL)


def keeper():
    for _ in range(20):
        try:
            return json.load(open(os.path.join(WORK, "s1ball.state")))
        except (OSError, ValueError):
            time.sleep(0.1)
    raise SystemExit("no ball keeper")


# ---- the adapter -----------------------------------------------------------------------------------------------------
usb_m, usb_s = os.openpty()
tty.setraw(usb_s)
os.chmod(os.ttyname(usb_s), 0o666)
raw = bytearray()


def adapter():
    while True:
        try:
            raw.extend(os.read(usb_m, 4096))
        except OSError:
            return


threading.Thread(target=adapter, daemon=True).start()


def reports():
    return [json.loads(x) for x in bytes(raw).split(b"\n")[:-1] if x.strip()]


# ---- the sound -------------------------------------------------------------------------------------------------------
def listen():
    pipe = os.path.join(WORK, "audio.fifo")
    os.makedirs(WORK, exist_ok=True)
    if not os.path.exists(pipe):
        os.mkfifo(pipe)
    os.chmod(pipe, 0o666)
    fd = os.open(pipe, os.O_RDWR)
    fcntl.fcntl(fd, 1031, 1 << 20)                                    # F_SETPIPE_SZ: a busy computer loses none
    with open(pcm, "ab", buffering=0) as f:
        while True:
            f.write(os.read(fd, 65536))


if SOUND:
    open(pcm, "wb").close()
    threading.Thread(target=listen, daemon=True).start()


# ---- the display -----------------------------------------------------------------------------------------------------
def mark():
    return os.path.getsize(CAP) // 2048 * 2048


def frames(at, end=None):
    with open(CAP, "rb") as f:
        f.seek(at)
        data = f.read((end - at) if end else -1)
    return [data[i:i + 2048] for i in range(0, len(data) // 2048 * 2048, 2048)]


def picture(name, at, end=None, every=20, most=40):
    out, last = [], None
    for fr in frames(at, end)[::every]:
        if fr != last and not s1dmd.frame_is_blank(fr):
            out.append(fr)
        last = fr
    s1dmd.render_capture_montage(b"".join(out[-most:]), os.path.join(OUT, "%s_%s.png" % (PFX, name)), max_frames=most,
                                 scale=2, gap=6)


# ---- the buttons and a game ------------------------------------------------------------------------------------------
def shots():
    """Playfield switches worth points, as node:index, from the rig's map of this title."""
    try:
        with open(os.path.join(WORK, "s1switches.json")) as f:
            m = json.load(f)
    except (OSError, ValueError):
        return []
    found = []

    def walk(x):
        if isinstance(x, dict):
            n, i = x.get("node"), x.get("idx", x.get("index", x.get("num")))
            if n is not None and i is not None:
                found.append((str(x.get("name") or x.get("label") or ""), "%s:%s" % (n, i)))
            for k, v in x.items():
                if isinstance(v, str) and re.fullmatch(r"\d+[:,]\d+", str(k)):
                    found.append((v, k.replace(",", ":")))
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(m)
    return [w for n, w in found if re.search(r"spinner|target|bumper|\bpop|sling|lane|orbit|ramp", n, re.I)
            and not re.search(r"shooter|trough|outlane|drain", n, re.I)][:10]


def balls():
    """How many balls the game believes it holds. WWE LE's trough has six switches for its four balls, and with six
    in it the game kicks one after another out and never sees a ball end."""
    n = keeper()["nballs"]
    try:
        import s1swmap
        from s1elf import _Elf
        game = os.path.join(WORK, "game")
        exe = os.path.join(game, ".game_exe")
        exe = os.path.join(game, open(exe).read().strip() if os.path.exists(exe) else "game")
        with open(exe, "rb") as f:
            at = _Elf(f.read()).syms["_ZL13balls_in_game"]
        return min(n, s1swmap.Guest(s1swmap.game_pid(WORK)).u8(at) or n)
    except Exception as e:                                            # an older game: every ball the trough can hold
        say("ball count not read (%r)" % e)
        return n


def buttons():
    m = re.findall(r"left flipper (\S+), right flipper (\S+), start (\S+)", log())
    return m[-1] if m else None


def press(sw, secs="0.1"):
    ball("tap", sw, secs)
    time.sleep(0.2)


def play(players):
    """A game to its end; where the picture was then."""
    full = balls()
    starts, overs = log().count("a game starts"), log().count("the game is over")
    for _ in range(3):
        ball("coin", str(4 * players + 2))
        time.sleep(7 * players)
        ball("trough", str(full))                                    # GOT's coin counter coil reads as a ball kick
        time.sleep(3)
        ball("start")
        if until(lambda: log().count("a game starts") > starts, 25):
            break
    else:
        raise SystemExit("no game started")
    time.sleep(3)
    for _ in range(players - 1):
        ball("start")
        time.sleep(3)
    hit, end, turn = shots(), time.time() + 420 * players, 0
    while log().count("the game is over") == overs:
        if time.time() > end:
            raise SystemExit("the game did not end")
        until(lambda: keeper()["balls"] < full, 12)
        if keeper()["in_shooter"]:
            ball("plunge")
        time.sleep(2)
        for w in hit[turn % 3:][:5 + turn % 4 if turn < 4 else 2]:     # then only enough to count
            ball("press", w, "0.15")
            time.sleep(0.3)
        time.sleep(1)
        for _ in range(full):
            if keeper()["balls"] >= full:
                break
            ball("drain")
            time.sleep(0.5)
        turn += 1
        until(lambda: log().count("the game is over") > overs, 6)
    say("a game of %d over" % players)
    return mark()


def asked(before):
    """The question is up. A high score's own initials come first: Start is pressed through them."""
    end = time.time() + 150
    while log().count("asking whether") == before:
        if time.time() > end:
            raise SystemExit("PROOF: nobody was asked")
        time.sleep(4)
        if log().count("asking whether") == before and until(lambda: log().count("asking whether") > before, 6) is None:
            ball("start")
    time.sleep(1)


def type_in(text):
    left, right, start = buttons()
    at = 0
    for i, c in enumerate(text):
        n = len(LETTERS) + (1 if i else 0)                            # the arrow back is there from the second letter
        d = (LETTERS.index(c) - at) % n
        for _ in range(min(d, n - d)):
            press(right if d <= n - d else left)
        press(start)
        at = LETTERS.index(c)


def table(score):
    """Every stored high score set to *score*: {24 bytes, u64 score, u16 the inverse of the sum of those 32}."""
    sys.path.insert(0, os.path.dirname(HERE))
    import s1grow
    import s1swmap
    with open(os.path.join(GROWN, "game"), "rb") as f:
        at = s1grow.symbols(f.read()).get("hstd_entry_table_data")
    if not at:
        return
    done = set()
    guest = s1swmap.Guest(s1swmap.game_pid(WORK))
    with open(guest.f.name, "r+b", buffering=0) as mem:
        for i in range(600):
            p = guest.u32(at + 4 * i)
            if p in done or not 0x308000 <= p < 0x700000:
                continue
            b = guest.read(p, 34)
            if any(b[:32]) and int.from_bytes(b[32:], "little") == ~sum(b[:32]) & 0xffff and int.from_bytes(b[24:32], "little"):
                b = b[:24] + score.to_bytes(8, "little")
                mem.seek(p + s1swmap.GUEST_BASE)
                mem.write(b + (~sum(b) & 0xffff).to_bytes(2, "little"))
                done.add(p)
    say("%d stored high scores set to %d" % (len(done), score))


def game(kind, players=1):
    table(1000 if kind == "high" else 900000000)                      # else nobody signs the game's own table
    sent, before, starts = len(reports()), log().count("asking whether"), None
    names = log().count(" is \"")
    at = play(players)
    starts = log().count("a game starts")
    if kind == "plain":
        check(until(lambda: len(reports()) > sent, 20), "the row Off: the report goes out by itself")
        time.sleep(10)
        check(log().count("asking whether") == before, "and nobody is asked")
        got = reports()[sent:]
        check(len(got) == 1 and "names" not in got[0] and "event" not in got[0], "one report, as without the feature")
        return
    asked(before)
    ask_at = mark()
    left, right, start = buttons()
    if kind == "no":
        press(left)
        time.sleep(0.6)
        press(start)
    elif kind in ("yes", "idle", "high"):
        press(start)
        time.sleep(0.5)
        for p in range(players):
            if kind == "high":                                        # typed at the game's own high score already
                continue
            if kind == "yes":
                type_in(INITIALS[p])
            check(until(lambda: log().count(" is \"") - names > p, 45), "player %d is done" % (p + 1))
            time.sleep(0.3)
    if kind == "quiet":
        check(until(lambda: "nobody answered" in log(), 30), "nobody answered: closed by itself")
    time.sleep(6)
    picture("%s%d" % (kind, players), ask_at)
    with open(os.path.join(OUT, "%s_%s%d.frames" % (PFX, kind, players)), "wb") as f:
        f.write(b"".join(frames(ask_at)))
    picture("%s%d_whole" % (kind, players), max(0, at - 2048 * FPS * 2), every=45)
    got = reports()[sent:]
    for r in got:
        say("sent: " + json.dumps(r))
    if kind in ("no", "quiet"):
        check(not got, "nothing was sent")
    else:
        check(len(got) == players + 1, "%d reports, one a player and the game's" % (players + 1))
        for p, r in enumerate(got[:-1], 1):
            check(r["event"] == "player_score" and r["player"] == p and r["score"] == r["scores"][p - 1]
                  and r["players"] == players, "player %d's own report: %s \"%s\"" % (p, r["score"], r["initials"]))
        check("event" not in got[-1] and got[-1]["scores"] == got[0]["scores"], "the game's report last")
        typed = [r["initials"] for r in got[:-1]]
        check(got[-1].get("names") == (typed if any(typed) else None), "with everyone's initials: %s" % got[-1].get("names"))
        if kind == "high":
            check(bool(typed[0]), "the initials of the game's own table, and nobody typed again")   # no key was pressed
        if kind == "idle":
            check(typed == [""] * players, "no initials typed")
    check(log().count("a game starts") == starts, "the last press started no new game")


# ---- the operator menu -----------------------------------------------------------------------------------------------
MENU = "select select plus plus select plus select"          # service menu, adjustments, feature adjustments


def svc(what, wait=0.9):
    ball("svc", what)
    time.sleep(wait)


def row(value, tries=3):
    """The menu walked to the feature adjustments' last row, which is one step back from the first."""
    at = mark()
    ball("door", "open")
    time.sleep(1)
    for step in os.environ.get("PROOF_MENU", MENU).split():
        svc(step)
    svc("minus", 1.5)
    svc("select")
    svc("minus" if value == "off" else "plus")
    svc("select", 1.5)
    picture("row_" + value, at, every=15)
    for _ in range(6):
        svc("back")
    ball("door", "closed")
    time.sleep(3)
    said = re.findall(r"SCORE FEED INITIALS (ON|OFF)", log())
    if tries > 1 and not (said and said[-1] == value.upper()):           # a busy computer: the game missed a press
        say("the walk missed a press, again")
        return row(value, tries - 1)
    check(said and said[-1] == value.upper(), "the operator menu's row says %s" % value)


def up():
    with open(os.path.join(OUT, PFX + "_start.log"), "w") as f:
        subprocess.run(["bash", "start.sh", CARD], cwd=EMU, env=env, stdout=f, stderr=subprocess.STDOUT,
                       stdin=subprocess.DEVNULL)
    def dead():
        with open(os.path.join(WORK, "emu.log"), errors="replace") as f:
            return f.read().count("exited (code 1)") > 5
    if not until(lambda: "score feed ready" in log() or dead(), 300) or "score feed ready" not in log():
        raise SystemExit("the feed never said it was ready:\n" + log()[-600:])
    until(shots, 240)
    time.sleep(12)
    say("rig up, the feed is ready; switches %s" % shots())


env = dict(os.environ, S1_PAD_OVERLAY=GROWN, S1_TTYUSB0=os.ttyname(usb_s), S1_PIVOT="1", PAD_HIDDEN="1", PAD_AUDIO="0",
           PAD_LABEL=os.environ.get("PAD_LABEL", "PAD-2645"))
ok = False
if LAMPS:
    threading.Thread(target=bus_watch, daemon=True).start()
try:
    if os.path.exists(os.path.join(WORK, "rootfs", "data", ROW_FILE)):               # an earlier run's Off
        os.unlink(os.path.join(WORK, "rootfs", "data", ROW_FILE))
    up()
    todo = list(STEPS)
    while todo:
        step = todo.pop(0)
        say("---- " + step)
        if step == "yes":
            game("yes", int(todo.pop(0)))
        elif step in ("no", "quiet", "idle", "high", "plain"):
            game(step)
        elif step in ("on", "off"):
            row(step)
        elif step == "reboot":
            subprocess.run(["bash", "stop.sh"], cwd=EMU, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            up()
        elif step == "hold":
            until(lambda: os.path.exists(os.path.join(OUT, PFX + "_go")), 3000)
        else:
            raise SystemExit("no step " + step)
    if LAMPS:
        time.sleep(60)                                   # the game's own light shows, back again
    ok = True
finally:
    if not ok and os.path.exists(CAP):
        picture("failed", max(0, mark() - 2048 * FPS * 60), every=60)
    with open(os.path.join(OUT, PFX + "_padvm.log"), "w") as f:
        f.write(log())
    if LAMPS:
        import shutil
        with open(os.path.join(OUT, PFX + "_bus.json"), "w") as f:
            json.dump(bus_marks, f)
        shutil.copyfile(os.path.join(WORK, "ttyS4.cap"), os.path.join(OUT, PFX + "_bus.raw"))
    say("the game's log:\n" + "\n".join(x for x in log().splitlines() if "score feed" in x)[-3000:])
    if not os.environ.get("PROOF_LEAVE_UP"):
        subprocess.run(["bash", "stop.sh"], cwd=EMU, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    say("PROOF DONE" if ok else "PROOF FAILED")
