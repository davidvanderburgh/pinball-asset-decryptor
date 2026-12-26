#!/usr/bin/env python3
"""bofnet.py - the four network boards of a Bon Jovi machine, for bofhw.py (PAD-2516).

Bon Jovi has no FAST boards.  Barrels of Fun's own controllers (BICS) sit on the cabinet's
private network and speak plain text in UDP packets, one message each, no line end:

    board      address     commands  lamps   what it sends (the game listens there)
    backbox    10.0.11.2   53000     53001   53002
    playfield  10.0.11.3   53100     53101   53102
    cabinet    10.0.11.4   53200     53201   53202
    motion     10.0.11.5   53300     53301   53302

The rig has no such network, and two rigs may run at once.  bofhwshim.so turns 10.0.11.N into
$BOFHW_NET + N and the game's own listening address into $BOFHW_NET + 1, where BOFHW_NET is this
rig's own loopback prefix (127.77.<slot>.), so nothing leaves the computer and slots never meet.

Every message is shaped by the reader in the game's scripts (bics_main_stem.gd, switches_stem.gd,
motors_stem.gd), which is the only one that matters:

    *IDN?                    -> "*IDN? Barrel_of_Interactive_Control_Systems_X,PAD,EMULATED,<fw>"
    SWITCH?                  -> "SWITCH? 0110..." one digit per channel, 0 = contact closed
    SYSTEM:WDT:ACK           -> the same back
    MOTOR:HOME? c            -> "MOTOR:HOME? c,HOMED"
    FIRE:COIL c,profile,ms      ARM:COIL c,profile,switch,level,ms,times (the board fires it)
    LED:FRAME c,first,last,<hex>  GRB on the backbox, GRBW on the others
    -S n / /S n              <- a contact closed / opened

A switch is numbered board * 1000 + 1000 + channel, as the game's tables do.  A coil's number
does not hold its channel: the profile's net_coils says which coil "<board>.<channel>" is.
"""
import os
import socket

NAMES = ("backbox", "playfield", "cabinet", "motion")
#: What the boards say their firmware is.  The game starts a firmware update on a board that is
#: older than the file it carries, by comparing the texts, and there is no board here to update.
FIRMWARE = "9.9.9"


def number(board, channel):
    return (board + 1) * 1000 + channel


def lamp_rgb(board, text):
    """One lamp's hex of an LED:FRAME as (r, g, b)."""
    if board == 0:
        g, r, b = (int(text[i:i + 2], 16) for i in (0, 2, 4))
        return r, g, b
    g, r, b, w = (int(text[i:i + 2], 16) for i in (0, 2, 4, 6))
    return min(255, r + w), min(255, g + w), min(255, b + w)


class NetBoards:
    def __init__(self, emu, prefix=None):
        self.emu = emu
        self.prefix = prefix or os.environ.get("BOFHW_NET") or "127.77.0."
        self.opto = {s["n"] for s in emu.profile.get("switches", []) if s.get("opto")}
        self.count = [0] * len(NAMES)
        for s in emu.profile.get("switches", []):
            b = s["n"] // 1000 - 1
            if 0 <= b < len(NAMES):
                self.count[b] = max(self.count[b], s["n"] % 1000 + 1)
        self.armed = {}         # (coil, switch, level) -> [delay ms, times left (-1 = always)]
        self.homed = set()
        self.socks = {}         # socket -> (board, "commands" | "lamps")
        self.out = []

    def build(self):
        for b in range(len(NAMES)):
            for i, kind in enumerate(("commands", "lamps")):
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.bind((self.prefix + str(2 + b), 53000 + 100 * b + i))
                s.setblocking(False)
                self.socks[s] = (b, kind)
                if kind == "commands":
                    self.out.append(s)
        self.emu.log("network boards on %s2-%d" % (self.prefix, len(NAMES) + 1))

    def say(self, board, text):
        try:
            self.out[board].sendto(text.encode("ascii"),
                                   (self.prefix + "1", 53002 + 100 * board))
        except OSError as e:        # the game is not listening yet, or has gone
            self.emu.log("NET -> %s not sent: %s" % (NAMES[board], e))

    def coil(self, board, channel):
        """The game's own number of the coil on a board's channel (the channel's place when it names none)."""
        return self.emu.profile.get("net_coils", {}).get("%d.%d" % (board, int(channel)),
                                                         number(board, int(channel)))

    # ------------------------------------------------------------- switches
    def level(self, n):
        """The contact as the board reads it: 0 closed.  An opto is closed while clear."""
        active = 1 if self.emu.switches.get(n) else 0
        return active if n in self.opto else 1 - active

    def levels(self, board):
        return "".join(str(self.level(number(board, c))) for c in range(self.count[board]))

    def switch_changed(self, n):
        board = n // 1000 - 1
        if not 0 <= board < len(NAMES):
            return
        level = self.level(n)
        self.say(board, "%s %d" % ("/S" if level else "-S", n % 1000))
        for key, rule in list(self.armed.items()):
            coil, switch, on = key
            if switch != n or on != level:
                continue
            if rule[1] > 0:
                rule[1] -= 1
                if not rule[1]:
                    del self.armed[key]
            self.emu.after(rule[0] / 1000.0, self.fired, coil, 0, "armed")

    # ---------------------------------------------------------------- lines
    def on_readable(self, sock):
        board, kind = self.socks[sock]
        for _ in range(256):        # a burst at a time: the loop has other work
            try:
                data = sock.recv(65536)
            except (BlockingIOError, InterruptedError):
                return
            text = data.decode("latin-1").strip(" \r\n\0")
            if kind == "lamps":
                self.on_lamps(board, text)
            else:
                self.on_command(board, text)

    def on_command(self, board, text):
        emu = self.emu
        cmd, _, arg = text.partition(" ")
        f = arg.split(",")
        reply = None
        if cmd == "*IDN?":
            emu.status["net_id"] = True
            reply = "*IDN? Barrel_of_Interactive_Control_Systems_%s,PAD,EMULATED,%s" % (
                NAMES[board], FIRMWARE)
        elif cmd == "SWITCH?":
            if arg:
                reply = "SWITCH? %s,%d" % (arg, self.level(number(board, int(arg))))
            else:
                reply = "SWITCH? " + self.levels(board)
        elif cmd == "SYSTEM:WDT:ACK":
            reply = cmd
        elif cmd == "SYSTEM:WDT":
            emu.status["watchdog"] += 1
            return
        elif cmd == "MOTOR:HOME?":
            self.homed.add((board, f[0]))
            reply = "MOTOR:HOME? %s,HOMED" % f[0]
        elif cmd == "MOTOR:ENABLE":
            emu.status["configured"] = True
        elif cmd == "ARM:CLEAR":
            self.armed = {k: v for k, v in self.armed.items() if k[0] // 1000 - 1 != board}
        elif cmd == "ARM:COIL" and len(f) == 6:
            key = (self.coil(board, f[0]), number(board, int(f[2])), int(f[3]))
            if int(f[5]):
                self.armed[key] = [int(f[4]), int(f[5])]
            else:
                self.armed.pop(key, None)
        elif cmd == "FIRE:COIL":
            self.emu.after((int(f[2]) if len(f) > 2 else 0) / 1000.0, self.fired,
                           self.coil(board, f[0]), int(f[1]) if len(f) > 1 else 0, "fired")
        elif cmd == "SET:COIL":
            emu.drivers[str(self.coil(board, f[0]))] = f[1:]
        emu.log("%s <- %s%s" % (NAMES[board], text, " -> " + reply[:60] if reply else ""))
        if reply:
            self.say(board, reply)
        # The motors are home seconds before the opening film ends, and a Start in between begins a game
        # with no settings read. As its attract screens take over the game lets its magnets go: that is up.
        homes = emu.profile.get("net_motors", [])
        if (homes and all(tuple([b, str(c)]) in self.homed for b, c in homes)
                and text.startswith(emu.profile.get("net_ready", ""))):
            emu.status["hardware_connected"] = True
        emu.notify("on_bics", "%s %s" % (NAMES[board], text), reply or "")

    def fired(self, coil, profile, why):
        emu = self.emu
        emu.driver_log.append("%d,%d %s" % (coil, profile, why))
        del emu.driver_log[:-200]
        emu.log("COIL %d (%s)" % (coil, why))
        if emu.numbers.get(coil) == "eject":
            emu.trough_eject()
        elif emu.numbers.get(coil) == "launch":
            emu.after(0.1, emu.plunge)

    def on_lamps(self, board, text):
        if not text.startswith("LED:FRAME "):
            return
        channel, first, last, colours = text[10:].split(",", 3)
        first, last = int(first), int(last)
        width = 6 if board == 0 else 8
        name = "%d.%s" % (board, channel)
        changes = []
        for i in range(last - first + 1):
            part = colours[i * width:(i + 1) * width]
            if len(part) < width:
                break
            rgb = lamp_rgb(board, part)
            if self.emu.leds.get((name, first + i)) != rgb:
                self.emu.leds[(name, first + i)] = rgb
                changes.append((first + i,) + rgb)
        if changes:
            self.emu.notify("on_leds", name, changes, "FRAME")
