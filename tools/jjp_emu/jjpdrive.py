#!/usr/bin/env python3
"""Headless JJP proof driver (PAD-1508): the switch matrix's ball feeder without its window, plus
a scripted list of steps.  Run as root in WSL beside a hidden JJP run (PAD_HIDDEN=1 watch.sh).
    jjpdrive.py <steps file>
A game needs credits (Wonka is not on free play) and the game in attract first: wait for
"game state 2 -> 4", give it a while, then coin up and press Start, holding each press 0.3 s.
Steps, one a line:  press <switch>  |  sleep <s>  |  wait <regex> [timeout s]  |  plunge  |  autoplunge <s>  |  drain  |  note <text>
  |  autodrain <s> (PAD-2164: an untouched ball drains after s seconds; 0 = never)
  |  touch <file>  |  copy <from> <to> (PAD-1674: a video mode's replay and hold files)
  |  ballin <switch>  |  ballout <switch> (PAD-1674: a ball resting in a VUK or scoop: its switch closed, no idle drain)
  |  mark  |  waitnew <regex> [timeout s] (PAD-1674: as wait, matching only what is logged after the last mark,
     else after the step began)
  |  absent <regex> <s> (PAD-2028: fails if a line matching is logged after the last mark, else after the step
     began, within s seconds: something that must NOT happen)
  |  hold <switch>[,<switch>...] <s> (PAD-1512: held together, e.g. both flipper buttons)
  |  shot <png> (the game's screen, grab.sh)
  |  shoot <route>[ &] (PAD-1975: a ball resting on a flipper flies a named shot from the title's route
     file, tools/jjp_emu/routes/<title>.json or JJP_ROUTES, and makes each switch as it gets there; the
     step ends when the ball has come to rest, or at once with " &" so several balls fly together)
  |  make <route> <regex> (PAD-2518: shoots the route again, 5 times at most, until a line matching is
     logged after the last mark, else after the step began)
  |  settle [timeout s] (PAD-1975: until no ball is on its way)
  |  auto [game | <n> shots | <s>s] (PAD-1978: the auto-player picks the shots, spike2_emu/autoplay.py: until the
     game is over, the default, n shots or s seconds)
With a route file `plunge` and `drain` move a ball too: up the shooter lane and onto a flipper, down
between the flippers into the trough.  The balls' plan goes to PAD_BALL_PLAN (/var/tmp/jjp_balls.json)
for the playfield page to draw.
`wait` reads the runtime log (/var/tmp/jjp_run/jjpe/temp/jjpmodes.log by default)."""
import glob, heapq, json, os, re, sys, time  # noqa: E401
import jjpslot  # noqa: E402  this rig slot's own files (PAD-2071)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jjpsw, jjpball, seed_rest  # noqa: E402
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "spike2_emu"))
import ballpath  # noqa: E402
import autoplay  # noqa: E402

LOG = os.environ.get("JJP_MODS_LOGFILE", jjpslot.jail() + "/jjpe/temp/jjpmodes.log")
devices = json.load(open(jjpslot.devices_json()))
running = [os.path.basename(os.path.dirname(p)) for p in glob.glob(jjpslot.jail() + "/jjpe/gen1/*/game")]
if running and devices.get("elf") and not any(seed_rest.dump_is_title(devices, t) for t in running):
    sys.exit("jjpdrive.py: the switch map in %s is not %s's, so every press would land on the wrong switch. "
             "Read it again first: jjpsw_launch.sh --dump-only" % (jjpslot.devices_json(), running[0]))
if not jjpsw.rig_use("drive"):       # the rig lock (PAD-1814): another ticket's game
    sys.exit(75)
shm = jjpsw.SwitchShm(jjpsw.DEFAULT_SHM)
switches = {}
for s in devices.get("switches", []):
    fb, mask = s.get("frame_byte"), s.get("frame_bit")
    if fb is None or not mask or fb >= jjpsw.FRAME_LEN:
        continue
    switches.setdefault((fb, mask), s)
shm.inverted = {k for k, s in switches.items() if s.get("inverted") and not jjpsw.direct_byte(k[0])}
q = []
seq = [0]


def after(ms, fn):
    seq[0] += 1
    heapq.heappush(q, (time.monotonic() + ms / 1000.0, seq[0], fn))


def out(msg):
    print("%8.2f %s" % (time.monotonic() - T0, msg), flush=True)


T0 = time.monotonic()
feeder = jjpball.Feeder(shm, switches, devices.get("coils") or [], after=after,
                        log=lambda m: out("ball: " + m), now=time.monotonic, board=jjpsw.BOARD_IO)
for line in feeder.describe():
    out("ball: " + line)
# The machine at rest (PAD-2518): every beam clear, so the first shot over one is a change the
# game sees.  A dump too old to say which beams are inverted only gets its trough filled.
if shm.inverted:
    stuck = seed_rest.active_names(shm, switches)
    seed_rest.lay(shm, seed_rest.rest_frame(switches, shm.inverted)[0])
    if stuck:
        out("rest: cleared %s" % ", ".join(stuck))
else:
    feeder.seat_trough()
out("ball: trough seated")
table = ballpath.jjp_table(devices, shm, feeder, jjpsw.BOARD_IO, log=lambda m: out("ball: " + m))
PLAN = ballpath.JJP_PLAN
if table is not None:
    out("ball: routes %s (%s)" % (table.path, ", ".join(sorted(table.r.routes))))
    import atexit
    atexit.register(lambda: os.path.exists(PLAN) and os.remove(PLAN))


def pump(secs):
    end = time.monotonic() + secs
    while True:
        now = time.monotonic()
        while q and q[0][0] <= now:
            heapq.heappop(q)[2]()
        feeder.poll()
        if table is not None:
            table.poll()
            if table.holding():            # a ball sitting in a scoop is a ball in play, not a lost one
                feeder._touched = now
            if table.changed:
                table.changed = False
                ballpath.write_plan(PLAN, table.plan())
        if now >= end:
            return
        time.sleep(0.01)


def settle(bid=None, secs=30.0):
    end = time.monotonic() + secs
    while table.busy(bid) and time.monotonic() < end:
        pump(0.05)
    return not table.busy(bid)


def by_name(n):
    for k, s in switches.items():
        if s.get("symbol", "").lower() == n.lower():
            return k
    raise SystemExit("no switch %s" % n)


def log_text():
    try:
        return open(LOG, errors="replace").read()
    except OSError:
        return ""


MAKE_TRIES = 5
rc = 0
mark = None
for raw in open(sys.argv[1]):
    line = raw.strip()
    if not line or line.startswith("#"):
        continue
    w = line.split(None, 1)
    op, arg = w[0], (w[1] if len(w) > 1 else "")
    if op == "press":
        k = by_name(arg)
        shm.set_switch(k[0], k[1], True); pump(0.3); shm.set_switch(k[0], k[1], False); pump(0.7)
        out("pressed " + arg)
    elif op == "hold":                 # PAD-1512: switches held down together for a while
        names, secs = arg.rsplit(None, 1)
        ks = [by_name(n) for n in names.split(",")]
        for k in ks:
            shm.set_switch(k[0], k[1], True)
        pump(float(secs))
        for k in ks:
            shm.set_switch(k[0], k[1], False)
        pump(0.5)
        out("held %s for %s s" % (names, secs))
    elif op == "mark":                 # PAD-1674: the next waitnew looks from here (arm it before the action)
        mark = len(log_text())
        out("mark")
    elif op in ("ballin", "ballout"):  # PAD-1674: a ball resting in a holder (a VUK, a scoop) keeps its switch closed
        k = by_name(arg)               # and is not lost: the feeder's idle drain waits while it sits there
        shm.set_switch(k[0], k[1], op == "ballin")
        if op == "ballin":
            feeder._saved_drain_s = feeder.auto_drain_s
            feeder.auto_drain_s = 0
        else:
            feeder.auto_drain_s = getattr(feeder, "_saved_drain_s", feeder.auto_drain_s)
            feeder._touched = None     # the ball just came out: the idle clock starts again
        pump(0.5)
        out("%s %s" % ("ball in" if op == "ballin" else "ball out of", arg))
    elif op == "touch":                # PAD-1674: a file the runtime waits on (a video mode's <slug>.go, .start, .stop)
        open(arg, "a").close()
        pump(0.2)
        out("touched " + arg)
    elif op == "copy":                 # PAD-1674: copy <from> <to> (a video mode's replay files, put in place mid-run)
        import shutil
        src, dst = arg.split(None, 1)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
        out("copied %s -> %s" % (src, dst))
    elif op == "shot":                 # PAD-1512: the game's screen now (grab.sh)
        import subprocess
        r = subprocess.run(["bash", os.path.join(os.path.dirname(os.path.abspath(__file__)), "grab.sh"), arg],
                           capture_output=True, text=True)
        out("shot %s: %s" % (arg, "ok" if r.returncode == 0 else (r.stderr or r.stdout).strip()[-200:]))
    elif op == "census":               # PAD-1515: the game's own frame and the parts it drew, named
        label, _, dest = arg.partition(" ")
        d = os.path.join(jjpslot.jail(), "tmp/padmodes/layout")
        os.makedirs(d, exist_ok=True)
        js = os.path.join(d, label + ".json")
        if os.path.exists(js):
            os.unlink(js)
        with open(os.path.join(d, "request"), "w") as f:
            f.write(label + "\n")
        end = time.monotonic() + 15
        while time.monotonic() < end and not os.path.exists(js):
            pump(0.2)
        if not os.path.exists(js):
            out("census %s: no answer in 15 s" % label)
        else:
            pump(0.5)
            parts = json.load(open(js)).get("parts", [])
            if dest.strip():
                import shutil
                os.makedirs(dest.strip(), exist_ok=True)
                for ext in (".json", ".png"):
                    if os.path.exists(os.path.join(d, label + ext)):
                        shutil.copy(os.path.join(d, label + ext), dest.strip())
            out("census %s: %d part(s), %d named" % (label, len(parts), sum(1 for x in parts if x.get("kind") != "unnamed")))
    elif op == "sleep":
        pump(float(arg))
    elif op == "autoplunge":           # PAD-2070: autoplunge <s>: the feeder plunges a ball left in the lane after <s> s; 0 = nobody does
        feeder.plunge_delay_s = float(arg or 0)
        out("auto-plunge %s" % ("after %.1f s" % feeder.plunge_delay_s if feeder.plunge_delay_s else "off: a ball stays in the lane till the game launches it"))
    elif op == "autodrain":            # PAD-2164: autodrain <s>: a ball nobody touches drains after <s> s; 0 = it stays out
        feeder.auto_drain_s = float(arg or 0)
        out("auto-drain %s" % ("after %.1f s" % feeder.auto_drain_s if feeder.auto_drain_s else "off: an untouched ball stays in play"))
    elif op == "plunge":
        out("plunge: %s" % (table.plunge() if table is not None else feeder.plunge())); pump(0.5)
    elif op == "drain":
        if table is not None:
            out("drain: %s" % table.drain()); settle()
        else:
            out("drain: %s" % feeder.drain())
        pump(0.5)
    elif op == "auto":                 # PAD-1978: the auto-player picks the shots
        if table is None:
            out("auto: no route file for this title (%s)" % ballpath.jjp_routes_path(devices))
            rc = 1
            break
        ap = autoplay.AutoPlayer(table, log=lambda m: out(m))
        got = autoplay.run(ap, pump, autoplay.parse_until(arg))
        settle(secs=10)
        out("auto: %s%s" % (ap.summary(), "" if got else " (stopped at the time cap)"))
        if not ap.shots:
            rc = 1
            break
    elif op in ("shoot", "settle"):      # PAD-1975: a shot flown by a ball (not "shot", the screenshot)
        if table is None:
            out("%s: no route file for this title (%s)" % (op, ballpath.jjp_routes_path(devices)))
            rc = 1
            break
        if op == "settle":
            ok = settle(secs=float(arg or 30))
            out("settle: %s" % ("ok" if ok else "still moving"))
            continue
        name, bg = arg.rstrip(" &"), arg.endswith("&")
        try:
            bid = table.shoot(name)
        except (KeyError, LookupError) as e:
            pump(0.5)                  # one more look: a ball may be just coming to rest
            try:
                bid = table.shoot(name)
            except (KeyError, LookupError) as e2:
                out("shoot %s: %s" % (name, e2 or e))
                rc = 1
                break
        pump(0.05)
        if not bg:
            settle(bid)
        out("shoot %s: ball %d%s" % (name, bid, " (flying)" if bg else ""))
    elif op == "make":                 # PAD-2518: shoot again until the log has it
        name, _, pat = arg.partition(" ")
        pat = pat.strip()
        if table is None:
            out("make: no route file for this title (%s)" % ballpath.jjp_routes_path(devices))
            rc = 1
            break
        if not pat:
            out("make: needs a route and a pattern")
            rc = 1
            break
        start_len = mark if mark is not None else len(log_text())
        mark = None
        for n in range(1, MAKE_TRIES + 1):
            settle(secs=12)
            try:
                bid = table.shoot(name)
            except (KeyError, LookupError) as e:
                out("make %s: %s" % (name, e))
                pump(1.0)              # a ball may be just coming to rest on the flipper
                continue
            pump(0.05)
            settle(bid)
            end = time.monotonic() + 2.0
            while time.monotonic() < end and not re.search(pat, log_text()[start_len:]):
                pump(0.2)
            if re.search(pat, log_text()[start_len:]):
                break
            out("make %s: try %d missed" % (name, n))
        ok = bool(re.search(pat, log_text()[start_len:]))
        out("make %s %r: %s" % (name, pat, "ok, try %d" % n if ok else "MISSED"))
        if not ok:
            rc = 1
            break
    elif op == "note":
        out("== " + arg)
    elif op in ("wait", "waitnew"):    # waitnew (PAD-1674): only a line written after this step began
        parts = arg.rsplit(None, 1)
        pat, tmo = (parts[0], float(parts[1])) if len(parts) == 2 and re.match(r"^\d+(\.\d+)?$", parts[1]) else (arg, 60.0)
        start_len = (mark if mark is not None else len(log_text())) if op == "waitnew" else 0
        mark = None
        end = time.monotonic() + tmo
        while time.monotonic() < end and not re.search(pat, log_text()[start_len:]):
            pump(0.25)
        ok = bool(re.search(pat, log_text()[start_len:]))
        out("wait %r: %s" % (pat, "ok" if ok else "TIMED OUT"))
        if not ok:
            rc = 1
            break
    elif op == "absent":
        parts = arg.rsplit(None, 1)
        pat, tmo = (parts[0], float(parts[1])) if len(parts) == 2 and re.match(r"^\d+(\.\d+)?$", parts[1]) else (arg, 10.0)
        start_len = mark if mark is not None else len(log_text())
        mark = None
        end = time.monotonic() + tmo
        while time.monotonic() < end and not re.search(pat, log_text()[start_len:]):
            pump(0.25)
        hit = re.search(pat, log_text()[start_len:])
        out("absent %r for %gs: %s" % (pat, tmo, "ok (none)" if not hit else "FAILED: " + hit.group(0)))
        if hit:
            rc = 1
            break
print("driver done rc=%d" % rc)
sys.exit(rc)
