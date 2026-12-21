"""The pinHeck board's switch inputs, seen from the game CPU's pins (PAD-320).

Cabinet ("dedicated") switches: a 16-bit parallel-in shift register. Every
houseKeeping() pass (twice a millisecond in Jetsons) the PIC pulses the coil
enable (RG15), then 16 times: puts a GI bit on RG7, pulses the clock RE0 and
reads RF0, building ``cabinet`` MSB first from the inverted reads; then the
latch RG8 low-high loads the next snapshot. So the read after the k-th clock
(k = 1..16) is bit 16-k of ``cabinet``, low = closed. Bit numbers are AMH's
(github.com/benheck/AMH gs_pins.h): Door 1, RFlip 3, LFlip 4, Menu 5, Enter 6,
Coin 7, Tilt 8, Start 12. The Door switch is closed when the coin door is
shut, so it starts closed here.

Playfield matrix: 8 x 8, scanned in the Timer3 handler. LATD's high byte
drives one row low (RD8 = row 0), PORTD's low byte reads the columns, low =
closed; switch n = row * 8 + column (AMH's ``switches[]`` layout).
"""
CAB = {"door": 1, "rflip": 3, "lflip": 4, "menu": 5, "enter": 6, "coin": 7,
       "tilt": 8, "start": 12}
CLOCK, LATCH, DATA = ("E", 1 << 0), ("G", 1 << 8), ("F", 1 << 0)


class Board:
    def __init__(self, pic):
        self.pic = pic
        self.names = dict(CAB)            # cabinet names -> bits (+ the game's launch)
        self.cabinet = {CAB["door"]}      # closed cabinet switches (bit numbers)
        self.matrix = set()               # closed playfield switches (0..63)
        self._snapshot = 0
        self._k = 0
        pic.watch("DEG", self._lat)
        self._latch()
        self._rows(pic.lat["D"])

    # --- cabinet shift register ---------------------------------------------
    def _latch(self):
        self._snapshot = sum(1 << b for b in self.cabinet)
        self._k = 0
        self._data()

    def _data(self):
        bit = 16 - self._k
        closed = 0 <= bit < 16 and (self._snapshot >> bit) & 1
        port, mask = DATA
        if closed:
            self.pic.pins_in[port] &= ~mask
        else:
            self.pic.pins_in[port] |= mask

    def _lat(self, port, old, new):
        if port == CLOCK[0] and new & CLOCK[1] and not old & CLOCK[1]:
            self._k += 1
            self._data()
        elif port == LATCH[0] and not new & LATCH[1] and old & LATCH[1]:
            self._latch()
        elif port == "D":
            self._rows(new)

    # --- playfield matrix -----------------------------------------------------
    def _rows(self, latd):
        cols = 0
        for row in range(8):
            if not latd >> (8 + row) & 1:
                for col in range(8):
                    if row * 8 + col in self.matrix:
                        cols |= 1 << col
        self.pic.pins_in["D"] = (self.pic.pins_in["D"] & ~0xFF) | (~cols & 0xFF)

    # --- pressing things ------------------------------------------------------
    def set(self, switch, closed=True):
        """``switch``: a cabinet name (``start``, ``coin`` ...) or a matrix
        number 0..63."""
        target, key = (self.cabinet, self.names[switch]) if isinstance(switch, str) \
            else (self.matrix, int(switch))
        if closed:
            target.add(key)
        else:
            target.discard(key)
        self._rows(self.pic.lat["D"])


class Balls:
    """The balls, for a game in ``games.GAMES``: a trough that fills from its
    eject end, the shooter lane, and the balls in play.

    The game's LOAD coil moves a ball from the trough into the shooter lane
    (its switch closes 300 ms later); its PLUNGER coil launches it (the lane
    opens and the ball is in play). ``drain()`` sends a ball in play back
    to the trough: it comes in at the far end (the last switch) and rolls
    down to the first free place, closing each switch it rolls over for
    ``OVER_MS`` - Jetsons counts a drain by its far switch closing, even
    when the ball comes to rest at the eject end (PAD-1472). Everything
    else on the playfield is the player's: press its switches.
    """
    ROLL_MS = 300
    OVER_MS = 40

    def __init__(self, board, game, count=None):
        from tools.pinheck_emu.games import coil_pins
        self.board = board
        self.trough = list(game["trough"])
        self.shooter_sw = game["shooter"]
        self.in_trough = len(self.trough) if count is None else count
        self.in_shooter = False
        self.in_play = 0
        self._rolling = False           # a ball on its way to the shooter lane
        self._over = set()              # trough switches a draining ball is rolling over
        self._due = []                  # (millis, fn)
        pins = coil_pins(game)
        self._load = pins[game["load"]]
        self._plunge = pins[game["plunge"]]
        self.ready_bit = game.get("ready")
        if game.get("launch") is not None:
            board.names["launch"] = game["launch"]
        board.pic.watch({self._load[0], self._plunge[0]}, self._lat)
        board.pic.on_ms.append(self._tick)
        self._now = 0
        self._show()

    def _show(self):
        for i, sw in enumerate(self.trough):
            self.board.set(sw, i < self.in_trough or sw in self._over)
        self.board.set(self.shooter_sw, self.in_shooter)
        if self.ready_bit is not None:
            if self.in_trough:
                self.board.cabinet.add(self.ready_bit)
            else:
                self.board.cabinet.discard(self.ready_bit)

    def _later(self, ms, fn):
        self._due.append((self._now + ms, fn))

    def _tick(self, millis):
        self._now = millis
        due = [e for e in self._due if e[0] <= millis]
        if due:
            self._due = [e for e in self._due if e[0] > millis]
            for _, fn in due:
                fn()
            self._show()

    def _lat(self, port, old, new):
        rose = lambda pin: port == pin[0] and new & pin[1] and not old & pin[1]
        if rose(self._load) and self.in_trough and not self.in_shooter                 and not self._rolling:
            # one firing may be several pulses (Domino's PWMs its LOAD BALL):
            # one ball per firing
            self.in_trough -= 1
            self._rolling = True
            self._show()

            def arrive():
                self.in_shooter = True
                self._rolling = False
            self._later(self.ROLL_MS, arrive)
        elif rose(self._plunge) and self.in_shooter:
            self.in_shooter = False
            self.in_play += 1
            self._show()

    def plunge(self):
        """The player's hand plunger: the ball in the shooter lane goes."""
        if not self.in_shooter:
            return False
        self.in_shooter = False
        self.in_play += 1
        self._show()
        return True

    def drain(self):
        """A ball in play falls to the trough."""
        if not self.in_play:
            return False
        self.in_play -= 1

        def arrive():
            # over the switches above its resting place, from the far end down
            above = self.trough[self.in_trough + 1:]
            self._over.update(above)
            if above:
                self._show()
                self._later(self.OVER_MS, land)
            else:
                land()

        def land():
            self._over.clear()
            self.in_trough = min(self.in_trough + 1, len(self.trough))
        self._later(self.ROLL_MS, arrive)
        return True


class Lamps:
    """The 8 x 8 lamp matrix, as the lamp driver (Timer2) multiplexes it on
    port B - AMH's LightDriver: the low byte is the column being lit (one
    bit), the high byte the rows lit in it, cycling columns and PWM steps.
    ``levels()`` is each lamp's share of 'on' over its recent visits, 0..1;
    lamp n = column * 8 + row (AMH's lamp numbering)."""
    DECAY = 0.85

    def __init__(self, pic):
        self.level = [0.0] * 64
        pic.watch("B", self._lat)

    def _lat(self, port, old, new):
        col = new & 0xFF
        if not col or col & (col - 1):
            return                          # blanking, or not one column
        c = col.bit_length() - 1
        rows = new >> 8
        d = self.DECAY
        for r in range(8):
            n = c * 8 + r
            self.level[n] = self.level[n] * d + (1 - d) * ((rows >> r) & 1)

    def levels(self):
        return [round(v, 2) for v in self.level]


class Outputs:
    """The board's outputs besides the coils and the lamp matrix (PAD-2244),
    all bit-banged on GPIO pins (PinMAME src/wpc/pinheck/board.c, AMH's
    gs_pins.h):

    - GI: a 16-bit 595 chain on the cabinet switches' clock. Each RE0 rise
      shifts RG7 in; RG8 falling latches it, bit k = GI string k (PinMAME's
      solenoids 25-32 and 37-44). ``gi`` is each string's share of 'on'.
    - The start button lamp: RA3, high = lit.
    - Cabinet RGB: the board's own WS2801 chain, clock RE2 / data RE1, and an
      external one, clock RC1 / data RG6. Data is read on each clock rise, MSB
      first, three bytes (R, G, B) per LED; a frame ends once the clock rests.
      Cabinet LED 0 is the left side, LED 1 the right (AMH's doRGB).
    - Servos 0-4: RF1, RA10, RF4, RE3, RE4. The pulse width (rise to fall) is
      the position; with no pulse a servo holds where it was.

    Only pins the program has made outputs (TRIS clear) count as driven."""
    DECAY = 0.85
    GI_CLOCK, GI_DATA, GI_LATCH = ("E", 1 << 0), ("G", 1 << 7), ("G", 1 << 8)
    START = ("A", 1 << 3)
    CHAINS = {"cabinet": (("E", 1 << 2), ("E", 1 << 1)),
              "external": (("C", 1 << 1), ("G", 1 << 6))}
    SERVOS = (("F", 1 << 1), ("A", 1 << 10), ("F", 1 << 4), ("E", 1 << 3), ("E", 1 << 4))
    REST = 40_000           # clocks (0.5 ms) of a resting WS2801 clock: the frame is done
    PER_US = 80             # clocks per microsecond

    def __init__(self, pic, game=None):
        self.pic = pic
        self.servo_range = (game or {}).get("servo_us", (1000, 2000))
        self.gi_word = 0
        self.gi = [0.0] * 16
        self.start = 0.0
        self.rgb = {name: [] for name in self.CHAINS}
        self.servo_us = [None] * len(self.SERVOS)
        self._sr = 0
        self._ws = {name: dict(bits=0, n=0, data=bytearray(), last=0, edges=0) for name in self.CHAINS}
        self._rise = [None] * len(self.SERVOS)
        self._chain_pins = {}
        for name, (clk, _) in self.CHAINS.items():
            self._chain_pins.setdefault(clk[0], []).append((name, clk[1]))
        self._servo_pins = {}
        for i, (port, mask) in enumerate(self.SERVOS):
            self._servo_pins.setdefault(port, []).append((i, mask))
        # bits on each port this class reads; the chain clock RE0 runs ~50k
        # times a second, so everything else returns early
        self._mask = {}
        for port, mask in ([self.GI_CLOCK, self.GI_LATCH, self.START] + list(self.SERVOS)
                           + [clk for clk, _ in self.CHAINS.values()]):
            self._mask[port] = self._mask.get(port, 0) | mask
        pic.watch("".join(self._mask), self._lat)
        pic.on_ms.append(self._tick)

    def _driven(self, port, value):
        from tools.pinheck_emu.pic32 import PORT_BASE, PORTS
        return value & ~self.pic.sfr[PORT_BASE + PORTS.index(port) * 0x40]

    def _lat(self, port, old, new):
        ch = (old ^ new) & self._mask[port]
        if not ch:
            return
        rose = ch & new
        if port == "E" and rose & 1:                            # GI chain clock
            self._sr = ((self._sr << 1) | bool(self.pic.lat["G"] & self.GI_DATA[1])) & 0xFFFF
            ch &= ~1
            if not ch:
                return
        if port == "G" and ch & self.GI_LATCH[1] and not new & self.GI_LATCH[1]:
            self.gi_word = self._sr
            d = self.DECAY
            for k in range(16):
                self.gi[k] = self.gi[k] * d + (1 - d) * ((self._sr >> k) & 1)
        for name, mask in self._chain_pins.get(port, ()):
            if rose & mask:
                self._ws_bit(name)
        for i, mask in self._servo_pins.get(port, ()):
            if not ch & mask or not self._driven(port, mask):
                continue
            if new & mask:
                self._rise[i] = self.pic.clock
            elif self._rise[i] is not None:
                us = (self.pic.clock - self._rise[i]) / self.PER_US
                self._rise[i] = None
                if 200 <= us <= 3000:                           # a servo pulse, not a pin set once
                    self.servo_us[i] = round(us)

    def _ws_bit(self, name):
        ws = self._ws[name]
        clock = self.pic.clock
        if ws["data"] or ws["n"]:
            if clock - ws["last"] > self.REST:
                self._ws_frame(name)
        ws["last"] = clock
        ws["edges"] += 1
        (_, data_pin) = self.CHAINS[name]
        ws["bits"] = (ws["bits"] << 1) | bool(self.pic.lat[data_pin[0]] & data_pin[1])
        ws["n"] += 1
        if ws["n"] == 8:
            if len(ws["data"]) < 48:                            # 16 LEDs at most
                ws["data"].append(ws["bits"])
            ws["bits"] = ws["n"] = 0

    def _ws_frame(self, name):
        ws = self._ws[name]
        d = ws["data"]
        if len(d) >= 3:
            self.rgb[name] = [tuple(d[i:i + 3]) for i in range(0, len(d) - 2, 3)]
        ws["data"] = bytearray()
        ws["bits"] = ws["n"] = 0

    def _tick(self, millis):
        d = self.DECAY
        on = bool(self._driven("A", self.pic.lat["A"] & self.START[1]))
        self.start = self.start * d + (1 - d) * on
        for name, ws in self._ws.items():
            if not ws["edges"] and (ws["data"] or ws["n"]):
                self._ws_frame(name)                            # a whole millisecond at rest
            ws["edges"] = 0

    def servo(self, i):
        """Servo ``i``'s position, 0..1 across the game's pulse range (None:
        no pulse yet)."""
        us = self.servo_us[i]
        if us is None:
            return None
        lo, hi = self.servo_range
        return round(min(1.0, max(0.0, (us - lo) / (hi - lo))), 3)

    def levels(self):
        return {
            "gi": [round(v, 2) for v in self.gi],
            "start_lamp": round(self.start, 2),
            "rgb": {name: [list(c) for c in leds] for name, leds in self.rgb.items()},
            "servos": [None if us is None else {"us": us, "pos": self.servo(i)}
                       for i, us in enumerate(self.servo_us)],
        }
