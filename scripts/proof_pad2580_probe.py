
# ---- PAD-2580's rig proof (scripts/proof_pad2580_proc.sh puts this at the end of a COPY of padmodes_proc.py): what the
# game itself has, read four times a second and written when it changes. It changes nothing.
def _probe(rt, game, log=log):
    import threading
    ops, lit, was = rt.pad_chat.ops, {}, [None]
    host = getattr(game, "main", None) or game
    proc = getattr(host, "proc", None) or getattr(game, "proc", None)
    black = PROBE_BLACK        # what the game writes to put a channel out: 255 on the boards wired the other way round
    log("PROBE board %s: %s" % (type(proc), " ".join(n for n in dir(proc) if "led" in n or "rule" in n)))

    def led(f):
        def go(*a):
            lit[a[:2]] = a[2]
            return f(*a)
        return go
    for n in ("led_color", "led_fade", "led_fade_color"):
        if hasattr(proc, n):
            setattr(proc, n, led(getattr(proc, n)))
    if hasattr(proc, "switch_update_rule"):
        rule = proc.switch_update_rule

        def ruled(number, kind, r, drivers=None, *a):
            try:
                names = [getattr(d, "driverNum", None) if not isinstance(d, dict) else d.get("driverNum") for d in drivers or []]
            except Exception:
                names = "?"
            both = [ops.game.switches[n].number for n in ("flipperLwL", "flipperLwR")] if hasattr(ops.game, "switches") else []
            if number in both or number in ruled.known:
                ruled.known.add(number)
                log("PROBE rule: button %s %s fires %s" % (number, kind, names))
            return rule(number, kind, r, drivers, *a)
        ruled.known = set()
        proc.switch_update_rule = ruled

    def look():
        while True:
            time.sleep(0.25)
            try:
                p = game.current_player()
                left = ops.save_left()
                now = "score %s, balls %s, ball save %s, extra balls %s" % (
                    getattr(p, "score", None), ops.balls(), left if left is None else int(left + 0.99),
                    getattr(p, "extra_balls", None))
                at = list(lit.values())
                dark = sum(1 for v in at if v == black) >= len(at) - 2
                if (now, dark) != was[0]:                   # not each blink
                    was[0] = now, dark
                    log("PROBE %s, the board has %d of %d LED channels dark" % (now, sum(1 for v in at if v == black), len(at)))
            except Exception as e:
                if was[0] != repr(e):
                    was[0] = repr(e)
                    log("PROBE %r" % e)
    t = threading.Thread(target=look)
    t.daemon = True
    t.start()


_join_chat = join_chat


def join_chat(rt, game, *a, **k):
    # The Big Lebowski writes no flipper rules with its simulated board: here it writes them, as on the machine
    main = getattr(game, "main", None)
    if getattr(main, "fakepinproc", False) and hasattr(main, "enable_flippers"):
        def real(f):
            def go(*a, **k):
                main.fakepinproc = False
                try:
                    return f(*a, **k)
                finally:
                    main.fakepinproc = True
            return go
        for n in ("enable_flippers", "update_flippers"):
            setattr(main, n, real(getattr(main, n)))
    _join_chat(rt, game, *a, **k)
    if rt.pad_chat is not None:
        _probe(rt, game)
