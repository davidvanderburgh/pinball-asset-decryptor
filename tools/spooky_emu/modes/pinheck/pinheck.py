"""The pinHeck mode build: a stock ``<GAME>_Vnnn.PRG`` with the runtime and the modes in its
free flash (PAD-1422; hooks.py, padheck.c, docs/plans/spooky_modes.md).

  prebuilt/padheck_<STEM>.bin   the runtime linked for that build (build.sh), starting with
                                its header: magic "PADH", version, entry, data, run (5 words)
  data                          struct pad_data (padheck.c) right after the runtime: the modes
                                as the runtime reads them, packed here from the .mode files
  the one patch                 the jal at the hook table's tick_site now calls the entry

The PRG has no header or checksum; the machine flashes the card's PRG into the PIC (Service ->
UPDATE CODE), and the stock PRG on the card takes the modes out again the same way.
"""
import importlib.util
import os
import re
import struct
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name):
    return _load_path("pad_pinheck_" + name, os.path.join(HERE, name + ".py"))


def _load_path(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


H = _load("hooks")
S = _load("phstock")
PREBUILT = os.path.join(HERE, "prebuilt")
MAX_MODES = 24
TITLE_MAX = 16
NAME_MAX = 20
DATA_MAGIC = 0x344D4850         # "PHM4" (PAD-2493: 384-byte modes; PHM3 was 352, PHM2 128, PHM1 64)
HEAD_MAGIC = 0x48444150         # "PADH"
PANELS = {"none": 0, "middle": 1, "bottom": 2, "top": 3}
SOUND_KEYS = ("sound_start", "sound_shot", "sound_complete", "sound_end")
MODE_SIZE = 384
#: PAD-2039: modes made of blocks, their .blk texts after struct pad_data (padblocks.c's struct phb)
BLOCKS_MAGIC = 0x31424850       # "PHB1"
BLK_FILE = 24
BLOCKS_MAX = 32768
#: PAD-2130: each mode's values for players 1..4 at title.cfg's handicap and difficulty, after struct pad_data
#: (padheck.c's struct pad_levels); the blocks section comes after it
LEVELS_MAGIC = 0x314C4850       # "PHL1"
LEVEL_PLAYERS = 4
#: PAD-2496: the co-op awards, the characters and the ball save changes (padheck.c's struct pad_cards), after the levels
CARDS_MAGIC = 0x31524850       # "PHR1"
CARDS_SIZE = 528
#: PAD-2495: the modes' own code (padcode.c's struct pc_sec), after the sounds section and before the blocks; its
#: variables live in the RAM between struct run and the blocks' memory
CODE_MAGIC = 0x31434850         # "PHC1"
CODE_FILE = 24
CODE_ENTRY = 9 * 4 + 4 * 4 + CODE_FILE
CODE_RAM = (0xA0010900, 0xA0012000)
CODE_CALLS = ("start", "shot", "scored", "tick", "end", "idle", "always", "ball", "game_mode")
#: what padcode.c has for the compiler and for a mode's own use
CODE_HAS = ("__sanitizer_cov_trace_pc", "__ubsan_handle_type_mismatch_v1_abort", "__ubsan_handle_divrem_overflow_abort",
            "__ubsan_handle_out_of_bounds_abort", "__divdi3", "__moddi3", "__udivdi3", "__umoddi3", "__ashldi3",
            "__lshrdi3", "__ashrdi3", "memset", "memcpy", "memmove", "memcmp", "strlen", "strcmp")
LEVELS_SIZE = 4 + 4 + 4 + MAX_MODES + MAX_MODES * LEVEL_PLAYERS * 8
#: start_on words -> padheck.c's EV_ bits (every one the runtime reads off the game, PAD-1469)
EVENTS = {"ball_start": 1, "first_ball": 2, "last_ball": 4, "valid_playfield": 8, "ball_saved": 16,
          "extra_ball": 32, "multiball_end": 64}
#: the JJP keys a pinHeck title cannot do: its panel is the game's own DMD text (no fonts, no
#: colours), it has no mode engine to watch (start_after), and its sounds are the card's own
#: (no file of a mode's own: sound, music, picture, video)
KEYS_NOT_HERE = ["font_title", "font_value", "font_timer", "title_color", "value_color", "timer_color",
                 "panel_color", "start_after", "sound_channel", "music", "picture", "picture_at", "video",
                 "video_at", "video_loop"]
#: PAD-2367: Domino's and Rob Zombie's display board centres its two lines by itself
PLACE_KEYS = ["panel_at", "title_at", "value_at", "timer_at"]


class Refused(Exception):
    pass


def runtime_path(stem):
    return os.path.join(PREBUILT, "padheck_%s.bin" % stem)


def runtime(stem):
    """(bytes, head dict) of the prebuilt runtime for a build, or Refused."""
    p = runtime_path(stem)
    if not os.path.isfile(p):
        raise Refused("no mode runtime built for %s (%s)" % (stem, p))
    with open(p, "rb") as f:
        b = f.read()
    magic, ver, entry, data, run = struct.unpack_from("<5I", b)
    link = struct.unpack_from("<I", b, 20)[0] if ver >= 2 else 0      # PAD-2134: pad_link_send
    gate, read = struct.unpack_from("<2I", b, 24) if ver >= 3 else (0, 0)       # PAD-2487
    t = H.HOOKS[stem]
    if magic != HEAD_MAGIC or entry < t["free_flash"] or data != t["free_flash"] + _align(len(b)):
        raise Refused("%s is not a padheck runtime for %s" % (p, stem))
    return b, dict(version=ver, entry=entry, data=data, run=run, link_send=link, gate=gate, mode_read=read)


def _align(n, a=256):
    return (n + a - 1) // a * a


def screen_text(s):
    """What the DMD's text layer can show of ``s``: upper case, ASCII 32..95."""
    return "".join(c if 32 <= ord(c) <= 95 else "?" for c in (s or "").upper())


def title_max(stem):
    """How many characters of a mode's title the build's DMD panel shows (Jetsons 16; AMH's
    text lines on Domino's and Rob Zombie, 13)."""
    t = H.HOOKS.get(stem) or {}
    return min(TITLE_MAX, t.get("text_columns") or TITLE_MAX)


def title_problem(s, stem=None):
    t = (s or "").upper()
    limit = title_max(stem) if stem else TITLE_MAX
    if len(t) > limit:
        return "is %d characters: the DMD panel shows %d" % (len(t), limit)
    bad = sorted({c for c in t if not 32 <= ord(c) <= 95})
    if bad:
        return "has %s, which the DMD's text cannot show (letters, digits and !\"#$%%&'()*+,-./:;<=>?@[]^_)" % " ".join(bad)
    return None


def _bits(words, port, what, fn):
    ids = (port or {}).get("switch_ids") or {}
    out = bytearray(8)
    for w in words:
        n = ids.get(w)
        if n is None:
            for k, label in ((port or {}).get("switch_labels") or {}).items():
                if label.lower() == w.lower():
                    n = ids.get(k)
        if n is None or not 0 <= n < 64:
            raise Refused("%s: %s %s is not one of the game's switches" % (fn, what, w))
        out[n >> 3] |= 1 << (n & 7)
    return bytes(out)


def _int(v, default=0):
    v = (v or "").replace(",", "").replace("_", "").strip()
    return int(v) if v else default


def _words(v):
    return (v or "").replace(",", " ").split()


def _switch_list(words, port, what, fn):
    """Switch numbers in order (start_combo)."""
    bits = []
    for w in words:
        b = _bits([w], port, what, fn)
        bits.append(next(k * 8 + j for k in range(8) for j in range(8) if b[k] & (1 << j)))
    return bits


def _lamp_bits(words, fn):
    out = bytearray(8)
    for w in words:
        n = w.lower().rsplit("_", 1)[-1]
        if not w.lower().startswith("lamp_") or not n.isdigit() or not 0 <= int(n) < 64:
            raise Refused("%s: lamps %s is not one of the game's lamps (lamp_0..lamp_63, its lamp test's numbers)" % (fn, w))
        out[int(n) >> 3] |= 1 << (int(n) & 7)
    return bytes(out)


def coil_of(port, name, fn="?"):
    """(number, own pulse ms, may hold) of a coil by its name in the port report."""
    t = H.HOOKS.get((port or {}).get("prg") or "") or {}
    for k, v in (t.get("coils") or {}).items():
        if k.lower() == (name or "").replace(" ", "_").lower():
            return v
    raise Refused("%s: %s is not one of the coils a mode may use on this game" % (fn, name))


def _scale(port):
    return (H.HOOKS.get((port or {}).get("prg") or "") or {}).get("coil_scale", 1)


def _coil_pulse(v, port, fn):
    """(coil, fireCoil time) of '<coil> [ms]'; time 0 = the coil's own pulse."""
    w = _words(v)
    if not w:
        return 0xFF, 0
    c = coil_of(port, w[0], fn)
    if len(w) < 2:
        return c[0], 0
    sc = _scale(port)
    ms = min(_int(w[1]), c[1])
    return c[0], max(1, -(-ms // sc))


def lamp_level(rgb, port=None):
    """A lamp_color as the game's lamp brightness (0..lamp_max): its brightest channel."""
    mx = (H.HOOKS.get((port or {}).get("prg") or "") or {}).get("lamp_max", 8)
    h = (rgb or "ffffff").strip().lstrip("#")[:6] or "ffffff"
    v = max(int(h[k:k + 2], 16) for k in (0, 2, 4))
    return 0 if not v else max(1, round(v * mx / 255))


def bases(m):
    """A mode's values as written, as pack_mode packs them: seconds, complete, start_count, ball_save, mb_save."""
    mb = _words(m.get("multiball"))
    return dict(seconds=min(_int(m.get("seconds"), 20), 0xFFFF), complete=min(_int(m.get("complete")), 0xFFFF),
                start_count=min(_int(m.get("start_count"), 1), 0xFFFF), ball_save=min(_int(m.get("ball_save")), 120),
                mb_save=min(int(mb[1]), 120) if len(mb) > 1 else 10)


def pack_mode(m, port):
    """One struct pad_mode (384 bytes) from a checked mode dict."""
    fn = m.get("file", "?")
    title = screen_text(m.get("title") or m.get("name") or fn[:-5])[:title_max((port or {}).get("prg") or "")]
    start = _bits(_words(m.get("start")), port, "start", fn)
    shots = _bits(_words(m.get("shots") or m.get("start")), port, "shots", fn)
    sounds = b""
    for k in SOUND_KEYS:
        s = (m.get(k) or "").strip().upper()
        if s and (len(s) != 3 or not s.isalnum()):
            raise Refused("%s: %s %s is not a sound of this game (three letters/digits, SFX/_F?/xxx.wav)" % (fn, k, s))
        sounds += s.encode("ascii").ljust(4, b"\0")
    panel = PANELS.get((m.get("panel") or "middle").strip(), 1)
    b = bases(m)
    flags = ((1 if (m.get("start_count_reset") or "game").strip() == "ball" else 0) |
             {"ball": 2, "game": 4}.get((m.get("start_once") or "no").strip(), 0))
    body = struct.pack("<16s8s8sHHHBBII", title.encode("ascii"), start, shots,
                       b["start_count"], b["seconds"],   # PAD-1508: empty seconds = the documented 20 s
                       b["complete"], panel, flags,
                       _int(m.get("points"), 1000000), _int(m.get("complete_points"))) + sounds
    # PAD-1469: start rules, lamps, balls, coils
    ev = 0
    for w in _words(m.get("start_on")):
        if w not in EVENTS:
            raise Refused("%s: start_on %s is not an event this game's runtime sees" % (fn, w))
        ev |= EVENTS[w]
    combo = _switch_list(_words(m.get("start_combo")), port, "start_combo", fn)
    if len(combo) > 6:
        raise Refused("%s: start_combo takes up to 6 switches here" % fn)
    mb = _words(m.get("multiball"))
    ab = _words(m.get("add_ball"))
    times = 1
    if ab and ab[-1].isdigit():
        times = int(ab[-1])
        ab = ab[:-1]
    hold_on = (m.get("coil_hold_on") or "shots").strip()
    hold_mode = {"shots": 0, "start": 1}.get(hold_on, 2)
    coils = [_coil_pulse(m.get(k), port, fn) for k in ("coil_start", "coil_shot", "coil_complete")]
    hw = _words(m.get("coil_hold"))
    if hw:
        hc = coil_of(port, hw[0], fn)
        if not hc[2]:
            raise Refused("%s: coil_hold %s is a coil a mode may pulse, not hold" % (fn, hw[0]))
        hold = (hc[0], min(_int(hw[2]), 16) if len(hw) > 2 else 8, _int(hw[1]))
    else:
        hold = (0xFF, 0, 0)
    blink = _int(m.get("lamp_blink"), 4) if (m.get("lamp_blink") or "").strip() else 4
    body += _lamp_bits(_words(m.get("lamps")), fn)
    body += _bits(_words(m.get("multiball_on")), port, "multiball_on", fn)
    body += _bits(ab, port, "add_ball", fn)
    body += _bits(_words(hold_on) if hold_mode == 2 else [], port, "coil_hold_on", fn)
    body += struct.pack("<IBBBB", _int(m.get("start_score")), ev, lamp_level(m.get("lamp_color"), port),
                        min(blink, 10), len(combo))
    body += bytes(combo).ljust(6, b"\0")
    cs = _int(m.get("combo_seconds"), 5) if (m.get("combo_seconds") or "").strip() else 5   # 0: no limit (PAD-1508)
    body += struct.pack("<BB", min(cs, 255), int(mb[0]) if mb else 0)
    body += struct.pack("<BBBB", b["mb_save"], min(times, 6), b["ball_save"], hold_mode)
    body += bytes(c for c, _t in coils) + bytes(min(t, 255) for _c, t in coils)
    body += struct.pack("<BBH", hold[0], hold[1], min(hold[2], 5000))
    place = places(m)                                   # PAD-2367
    body += bytes(place[:2])
    body += spike2_rules(m, port, fn, place)
    body += big_rules(m, port, fn)
    assert len(body) == MODE_SIZE, len(body)
    return body


def _rule_lines(m, key):
    return [ln.strip() for ln in (m.get(key) or "").split("\n") if ln.strip()]


def big_rules(m, port, fn):
    """PAD-2493: the 32 bytes after those: what ends the mode, the lamps of the shots that score, the mode list."""
    T = _mj().TIES
    kind, event = T.parse_ends_on(m.get("ends_on"))[1:3]
    if kind == "event" and event not in EVENTS:
        raise Refused("%s: ends_on = event %s is not an event this game's runtime sees" % (fn, event))
    out = struct.pack("<BB", {"clock": 1, "event": 2}.get(kind, 0), EVENTS[event] if kind == "event" else 0)
    _p, color, pattern = T.parse_light_shots(m.get("light_shots"))
    lamps = T.lit(m, port)[0] if color else []
    out += struct.pack("<BB", lamp_level(color, port) if lamps else 0, PATTERNS.get(pattern, 0) if lamps else 0)
    out += _lamp_bits(lamps, fn) + struct.pack("<B", 1 if T.is_select(m) else 0) + b"\0\0\0"
    title = screen_text((m.get("select_title") or "").strip())      # none: the runtime's CHOOSE A MODE
    return out + title[:title_max((port or {}).get("prg"))].encode("ascii").ljust(TITLE_MAX, b"\0")


PATTERNS = {"": 0, "solid": 1, "blink": 2, "pulse": 3, "chase": 4}


def places(m):
    """PAD-2367: panel_at / title_at / value_at / timer_at in the display's 32 x 8 character cells (Jetsons): the
    title, the total and the timer as line << 5 | middle column, and struct pad_mode's PLACED_ bits."""
    def box(k):
        w = [_int(x, -1) for x in _words(m.get(k))]
        return w if len(w) == 4 and min(w) >= 0 and w[2] and w[3] else None

    def cell(x, y):
        return min(7, max(0, int(y * 8 / 100.0))) << 5 | min(31, max(0, int(x * 32 / 100.0)))
    panel, texts = box("panel_at"), [box(k) for k in ("title_at", "value_at", "timer_at")]
    if not panel and not any(texts):
        return (0, 0, 0, 0)
    # the panel's own place: two lines the width of the display
    px, py, pw, ph = panel or (0, {"top": 0, "bottom": 75}.get((m.get("panel") or "").strip(), 37.5), 100, 25)
    top = min(6, max(0, int(round((py + ph / 2.0) * 8 / 100.0 - 1))))
    own = [(px + pw / 2.0, (top + n + 0.5) * 12.5) for n in (0, 1)]
    at = [(px + pw * (t[0] + t[2] / 2.0) / 100.0, py + ph * (t[1] + t[3] / 2.0) / 100.0) if t else None for t in texts]
    out = [cell(*(at[n] or own[n])) for n in (0, 1)]
    return (out[0], out[1], cell(*at[2]) if at[2] else 0, 1 | (2 if at[2] else 0))


def spike2_rules(m, port, fn, place=(0, 0, 0, 0)):
    """PAD-1508: the 224 bytes after the PAD-1469 ones (struct pad_mode in padheck.c)."""
    sp = []
    for ln in _rule_lines(m, "shot_points")[:8]:
        w = ln.split()
        sp.append(_bits(w[:-1], port, "shot_points", fn) + struct.pack("<I", _int(w[-1])))
    also = []
    for ln in _rule_lines(m, "start_also")[:3]:
        w = ln.split()
        count = 1
        if len(w) > 1 and w[-1].isdigit():
            count, w = min(int(w[-1]), 99), w[:-1]
        also.append(_bits(w, port, "start_also", fn) + struct.pack("<B", max(1, count)) + b"\0\0\0")
    at = []
    for ln in _rule_lines(m, "sound_at")[:8]:
        secs, _sp, snd = ln.partition(" ")
        snd = snd.strip().upper()
        if len(snd) != 3 or not snd.isalnum():
            raise Refused("%s: sound_at %s is not a sound of this game (three letters/digits, SFX/_F?/xxx.wav)" % (fn, snd))
        at.append(struct.pack("<H", min(_int(secs), 0xFFFF)) + snd.encode("ascii").ljust(4, b"\0") + b"\0\0")
    pat = (m.get("lamp_pattern") or "").strip().lower()
    rules = {"end": 32, "ignore": 64}.get((m.get("game_modes") or "").strip().lower(), 0) | \
            (1 if (m.get("points_ladder") or "").strip() == "rising" else 0) | \
        (2 if (m.get("start_needs") or "").split()[-1:] == ["ball"] else 0) | \
        (4 if (m.get("multiball_until") or "").strip() == "last_ball" else 0) | \
        (8 if _words(m.get("multiball")) and (m.get("auto_launch") or "yes").strip().lower() != "no" else 0) | \
        (16 if (m.get("game_sounds") or "").strip().lower() == "none" else 0)      # PAD-2367
    out = _bits(_words(m.get("end_shots")), port, "end_shots", fn)
    out += struct.pack("<BBBB", rules, min(_int(m.get("sound_shot_every")), 255), min(_int(m.get("start_max")), 255),
                       min(_int(m.get("cooldown")), 255))
    out += struct.pack("<BBBB", PATTERNS.get(pat, 0), m.get("_needs", 0), len(sp), len(also))
    out += struct.pack("<BB", len(at), m.get("_inside", 0)) + bytes(place[2:])
    out += b"".join(sp).ljust(8 * 12, b"\0") + b"".join(also).ljust(3 * 12, b"\0") + b"".join(at).ljust(8 * 8, b"\0")
    return out + _bits(_words(m.get("start_at")), port, "start_at", fn)      # PAD-2367


def title_head(port):
    """What the runtime knows of the title, before the modes: the lane, the coil time unit, the
    trough, each coil's pulse/hold permission and own pulse, the lamps' full brightness."""
    t = H.HOOKS.get((port or {}).get("prg") or "") or {}
    trough = bytearray(8)
    for n in t.get("trough") or ():
        trough[n >> 3] |= 1 << (n & 7)
    ok, own = bytearray(24), bytearray(24)
    sc = t.get("coil_scale", 1)
    for _name, (c, ms, hold) in (t.get("coils") or {}).items():
        ok[c] = 1 | (2 if hold else 0)
        own[c] = max(1, min(255, ms // sc))
    plunge = t.get("plunge")                 # PAD-2367: the launch coil (no coil a mode may name) and its pulse
    if plunge:
        own[plunge[0]] = plunge[1]
    return struct.pack("<BB", t.get("lane", 0xFF) if t.get("lane") is not None else 0xFF, sc) + bytes(trough) + \
        bytes(ok) + bytes(own) + struct.pack("<BBBB", t.get("lamp_max", 8), t.get("balls") or 0, 0,
                                              plunge[0] if plunge else 0xFF)


def pack_data(modes, port, off=False):
    """struct pad_data: magic, count, off, the title, the names, the modes (padheck.c)."""
    if len(modes) > MAX_MODES:
        raise Refused("%d modes: the runtime takes %d" % (len(modes), MAX_MODES))
    # a blocks mode's log lines carry its name, as on the other Spooky runtimes (PAD-2039)
    reads = [screen_text(m.get("title") or m.get("name") or "").strip() for m in modes]      # PAD-2493: the mode
    twice = [_mj().TIES.is_select(m) and reads.count(r) > 1 for m, r in zip(modes, reads)]  # list tells them apart
    names = b"".join(((m.get("name") or "").strip() if (m.get("_blk") or two) and (m.get("name") or "").strip() else
                      os.path.splitext(m.get("file", "mode"))[0]).encode("ascii", "replace")[:NAME_MAX - 1].ljust(NAME_MAX, b"\0")
                     for m, two in zip(modes, twice))
    names = names.ljust(MAX_MODES * NAME_MAX, b"\0")
    names_of = [(m.get("name") or os.path.splitext(m.get("file", ""))[0]).strip().lower() for m in modes]
    for i, m in enumerate(modes):            # start_needs (PAD-1508): 1 + the other mode's place
        w = (m.get("start_needs") or "").split()
        if w and w[-1] in ("ball", "game"):
            w = w[:-1]
        need = " ".join(w).lower()
        m["_needs"] = (names_of.index(need) + 1) if need and need in names_of and names_of.index(need) != i else 0
        if need and not m["_needs"]:
            raise Refused("%s: start_needs %s: no other mode of ours has that name" % (m.get("file", "?"), need))
        inside = (m.get("inside") or "").strip().lower()
        m["_inside"] = (names_of.index(inside) + 1) if inside and inside in names_of and names_of.index(inside) != i else 0
        if inside and not m["_inside"]:
            raise Refused("%s: inside %s: no other mode of ours has that name" % (m.get("file", "?"), inside))
    body = b"".join(pack_mode(m, port) for m in modes).ljust(MAX_MODES * MODE_SIZE, b"\0")
    return struct.pack("<IBB", DATA_MAGIC, len(modes), 1 if off else 0) + title_head(port) + names + body


_MJ = []


def _mj():
    """tools/jjp_emu/mkjjpmodes.py: the handicap and difficulty parsing and sums every runtime shares."""
    if not _MJ:
        _MJ.append(_load_path("pad_pinheck_mkjjpmodes", os.path.join(HERE, "..", "..", "..", "jjp_emu", "mkjjpmodes.py")))
    return _MJ[0]


def levels_of(title):
    """(handicap on, [four levels], difficulty on, difficulty index) of title.cfg's keys (a dict); a value
    that cannot be read is off (the check refuses it before a build)."""
    J = _mj()
    bad, hc = J.parse_handicap((title or {}).get("handicap", ""))
    if bad:
        hc = (False, [0] * LEVEL_PLAYERS)
    bad, df = J.parse_difficulty((title or {}).get("difficulty", ""))
    if bad:
        df = (False, J.DIFFICULTY_MEDIUM)
    return hc[0], list(hc[1]), df[0], df[1]


#: where struct pad_data keeps the co-op style (its pad1 byte, after lamp_max and balls)
COOP_AT = 66


def coop_style(title):
    """title.cfg's coop (PAD-2137) as the runtime plays it: 0 off, 1 co-op, 2 teams.  A pinHeck game has no
    operator menu, so the game plays what title.cfg asks for."""
    bad, got = _mj().parse_coop((title or {}).get("coop", ""))
    return got[1] if not bad and got[0] else 0


def with_coop(data, title):
    """The packed data with title.cfg's co-op style in struct pad_data's pad1 byte."""
    out = bytearray(data)
    out[COOP_AT] = coop_style(title)
    return bytes(out)


def level_rows(m, title):
    """[four dicts]: mode m's values for players 1..4 (bases' keys), as P-ROC's pad_levels works them out."""
    J = _mj()
    hc_on, hc, df_on, df = levels_of(title)
    b = bases(m)
    if not (hc_on or df_on) or (m.get("use_handicap") or "yes").strip().lower() == "no":
        return [dict(b) for _p in range(LEVEL_PLAYERS)]
    rows, sh = [], J.level_shares(title)               # PAD-2496
    for p in range(LEVEL_PLAYERS):
        h, d = (hc[p] if hc_on else 0), (df if df_on else J.DIFFICULTY_MEDIUM)
        rows.append(dict(seconds=min(J.level_scale(b["seconds"], h, d, False, sh), 0xFFFF),
                         complete=min(J.level_scale(b["complete"], h, d, True, sh), 0xFFFF),
                         start_count=b["start_count"] if b["start_count"] <= 1 else
                         min(J.level_scale(b["start_count"], h, d, True, sh), 0xFFFF),
                         ball_save=min(120, J.level_scale(b["ball_save"], h, d, False, sh)),
                         mb_save=min(120, J.level_scale(b["mb_save"], h, d, False, sh))))
    return rows


def pack_cards(modes, title):
    """struct pad_cards (padheck.c), after the levels: empty when title.cfg asks for none of the co-op awards, the
    characters and a change to the game's own ball save."""
    J = _mj()
    awards, chars = J.awards_of(title), J.characters_of(title)
    hc_on, hc, _on, _df = levels_of(title)
    saves = [J.level_saves(title)[h + 3] if hc_on else 0 for h in hc]
    if not (awards or chars or any(saves)):
        return b""
    text = lambda s, n: str(s).upper().encode("ascii", "replace")[:n - 1].ljust(n, b"\0")  # noqa: E731
    plain = sum(1 << i for i, m in enumerate(modes) if (m.get("use_handicap") or "yes").strip().lower() == "no")
    out = struct.pack("<IIBB2x4b", CARDS_MAGIC, plain, len(awards), len(chars), *saves)
    out += b"".join(struct.pack("<28sB3x", text(a[1], 28), J.AWARD_KEYS.index(a[0])) for a in awards).ljust(5 * 32, b"\0")
    out += b"".join(struct.pack("<17s23sB3x", text(n, 17), text(line, 23), J.ABILITY_KEYS.index(ab))
                    for n, ab, line in chars).ljust(8 * 44, b"\0")
    assert len(out) == CARDS_SIZE
    return out


def pack_levels(modes, title):
    """struct pad_levels (padheck.c), after struct pad_data: empty when title.cfg has neither handicap nor
    difficulty on (the runtime then runs every mode as written)."""
    hc_on, hc, df_on, df = levels_of(title)
    if not (hc_on or df_on):
        return b""
    J = _mj()
    out = struct.pack("<I4bB3x", LEVELS_MAGIC, *[(h if hc_on else 0) for h in hc], df if df_on else J.DIFFICULTY_MEDIUM)
    out += bytes(0 if (m.get("use_handicap") or "yes").strip().lower() == "no" else 1 for m in modes).ljust(MAX_MODES, b"\0")
    rows = b""
    for i in range(MAX_MODES):
        for r in (level_rows(modes[i], title) if i < len(modes) else [dict.fromkeys(bases({}), 0)] * LEVEL_PLAYERS):
            rows += struct.pack("<HHHBB", r["seconds"], r["complete"], r["start_count"], r["ball_save"], r["mb_save"])
    out += rows
    assert len(out) == LEVELS_SIZE, len(out)
    return out


def _untext(tok):
    """A .blk text word ('<text>, %XX one byte) -> the text."""
    s, out, i = tok[1:], bytearray(), 0
    while i < len(s):
        if s[i] == "%" and i + 3 <= len(s):
            try:
                out.append(int(s[i + 1:i + 3], 16))
                i += 3
                continue
            except ValueError:
                pass
        out += s[i].encode("utf-8")
        i += 1
    return out.decode("utf-8", "replace")


def _lamp_number(name):
    n = name.lower().rsplit("_", 1)[-1]
    return int(n) if name.lower().startswith("lamp_") and n.isdigit() and int(n) < 64 else -1


def _coil_number(port, name):
    try:
        return coil_of(port, name)[0]
    except Refused:
        return -1


def watch_places(stem):
    """PAD-2392: where a build's runtime has what tools/pinheck_emu/blockwatch.py watches a run by."""
    with open(os.path.join(PREBUILT, "padheck_%s.map" % stem), encoding="utf-8", errors="replace") as f:
        text = f.read()
    out = {}
    for key, name in (("at", "pad_blk_at"), ("layout", "pad_blk_layout"), ("entry", "pad_entry")):
        m = re.search(r"^\s+(0x[0-9a-f]+)\s+%s\s*$" % name, text, re.M)
        if not m:
            raise Refused("the runtime of %s cannot be watched" % stem)
        out[key] = int(m.group(1), 16)
    return out


def blk_numbers(text, port):
    """A mode's .blk text with the game's numbers for the names it uses (bswn, blampn, bcoiln: padblocks.c reads
    them in the order of bsw, blamp, bcoil; -1 a name that is not the game's)."""
    ids = (port or {}).get("switch_ids") or {}
    look = {"bsw": ("bswn", lambda n: ids.get(n, -1)), "blamp": ("blampn", _lamp_number),
            "bcoil": ("bcoiln", lambda n: _coil_number(port, n))}
    extra = []
    for line in text.splitlines():
        w = line.split()
        if w and w[0] in look:
            word, fn = look[w[0]]
            extra.append("%s %s" % (word, " ".join(str(fn(_untext(x))) for x in w[1:])))
    return text + "".join(x + "\n" for x in extra)


def pack_blocks(modes, port):
    """The section after struct pad_data (struct phb, padblocks.c): magic, each mode's .blk text's place, its
    .mode file name, then the texts. Empty when no mode is made of blocks."""
    if not any(m.get("_blk") for m in modes):
        return b""
    head = 4 + 4 * MAX_MODES + BLK_FILE * MAX_MODES
    offs, files, texts = [], b"", b""
    for i in range(MAX_MODES):
        m = modes[i] if i < len(modes) else {}
        if m.get("_blk"):
            offs.append(head + len(texts))
            blk = "".join(x for x in m["_blk"].splitlines(True) if not x.startswith("bwatch "))     # PAD-2392
            texts += blk_numbers(blk, port).encode("ascii", "replace") + b"\0"
        else:
            offs.append(0)
        files += (m.get("file") or "").encode("ascii", "replace")[:BLK_FILE - 1].ljust(BLK_FILE, b"\0")
    if len(texts) > BLOCKS_MAX:
        raise Refused("the modes' blocks take %d bytes: the game's runtime takes up to %d" % (len(texts), BLOCKS_MAX))
    out = struct.pack("<I%dI" % MAX_MODES, BLOCKS_MAGIC, *offs) + files + texts
    return out + b"\0" * (-len(out) % 4)


def map_symbols(stem, names):
    """{name: address} of the runtime's functions *names*, from its build's map."""
    with open(os.path.join(PREBUILT, "padheck_%s.map" % stem), encoding="utf-8", errors="replace") as f:
        have = {n: int(a, 16) for a, n in re.findall(r"(?m)^\s+(0x[0-9a-f]+)\s+([A-Za-z_]\w*)\s*$", f.read())}
    return {n: have[n] for n in names if n in have}


def _elf(obj, fn):
    """(sections, symbols) of a compiled mode: a 32-bit little-endian MIPS object file, or Refused."""
    bad = Refused("%s is not a mode built for this game: build it again" % fn)
    try:
        if obj[:6] != b"\x7fELF\x01\x01" or struct.unpack_from("<2H", obj, 16) != (1, 8):
            raise bad
        shoff, = struct.unpack_from("<I", obj, 32)
        size, count, names = struct.unpack_from("<3H", obj, 46)
        secs = [dict(zip(("name", "type", "flags", "addr", "off", "size", "link", "info", "align", "ent"),
                         struct.unpack_from("<10I", obj, shoff + k * size))) for k in range(count)]

        def text(base, at):
            return obj[base + at:obj.index(b"\0", base + at)].decode("ascii", "replace")
        syms = []
        for s in secs:
            s["name"] = text(secs[names]["off"], s["name"])
            if s["type"] == 2:                      # SHT_SYMTAB
                for at in range(s["off"], s["off"] + s["size"], 16):
                    n, value, _size, info, _other, shn = struct.unpack_from("<3I2BH", obj, at)
                    syms.append((text(secs[s["link"]]["off"], n), value, shn, info >> 4))
        return secs, syms
    except (struct.error, IndexError, ValueError):
        raise bad


def link_code(obj, at, ram, has, fn):
    """PAD-2495: a mode's object file linked to flash address *at*, its variables to RAM address *ram* ->
    (flash bytes, {function: address}, (its variables' first values' address, their size), bytes of cleared RAM)."""
    secs, syms = _elf(obj, fn)
    flash, where, data, bss = bytearray(), {}, [], []
    for k, s in enumerate(secs):
        if not s["flags"] & 2 or not s["size"] or s["name"].startswith((".reginfo", ".MIPS", ".eh_frame", ".pdr", ".gnu")):
            continue
        if s["type"] == 8:
            bss.append(k)
        elif s["flags"] & 1 and not s["name"].startswith((".data.$Lubsan", ".data.rel.ro")):
            data.append(k)
        else:
            flash += b"\0" * (-(at + len(flash)) % max(4, s["align"]))
            where[k] = at + len(flash)
            flash += obj[s["off"]:s["off"] + s["size"]]
    flash += b"\0" * (-(at + len(flash)) % 8)
    first, r = at + len(flash), ram
    for k in data:
        r += -r % max(4, secs[k]["align"])
        where[k] = r
        flash += b"\0" * (r - ram - (at + len(flash) - first)) + obj[secs[k]["off"]:secs[k]["off"] + secs[k]["size"]]
        r += secs[k]["size"]
    r += -r % 4
    ndata = r - ram
    flash += b"\0" * (first + ndata - at - len(flash))
    for k in bss:
        r += -r % max(4, secs[k]["align"])
        where[k] = r
        r += secs[k]["size"]

    def addr(n):
        name, value, shn, _bind = syms[n]
        if shn == 0:
            if name not in has:
                if re.match(r"__\w*[sd]f\w*$", name):
                    raise Refused("%s works with a number with a point (float or double): this game's chip has none. Use "
                                  "whole numbers" % fn)
                raise Refused("%s uses %s, which this game does not have" % (fn, name))
            return has[name]
        if shn not in where and shn != 0xFFF1:
            raise Refused("%s cannot be put on this game (%s)" % (fn, name or "a part of it"))
        return value + (where[shn] if shn != 0xFFF1 else 0)

    def spot(k, off):                               # a section's byte in *flash* (a variable's: its first value)
        return (where[k] - at if k not in data else first - at + where[k] - ram) + off
    for s in secs:
        if s["type"] not in (4, 9) or s["info"] not in where:
            continue
        if s["type"] == 4:
            raise Refused("%s is not a mode built for this game: build it again" % fn)
        k, rels = s["info"], []
        for p in range(s["off"], s["off"] + s["size"], 8):
            off, info = struct.unpack_from("<2I", obj, p)
            rels.append((spot(k, off), where[k] + off, info & 255, info >> 8))
        first_words = [struct.unpack_from("<I", flash, p)[0] for p, _a, _t, _n in rels]
        for j, (p, a, t, n) in enumerate(rels):
            w = first_words[j]
            if t == 2:                              # R_MIPS_32
                w = (w + addr(n)) & 0xFFFFFFFF
            elif t == 4:                            # R_MIPS_26
                # a jump inside the file has its place in the instruction; one to a name has 0 there
                to = addr(n) + ((w & 0x3FFFFFF) << 2)
                if (to ^ a) >> 28:
                    raise Refused("%s cannot be put on this game (a jump too far)" % fn)
                w = w & 0xFC000000 | to >> 2 & 0x3FFFFFF
            elif t in (5, 6):                       # R_MIPS_HI16, with the next LO16 of the same name; R_MIPS_LO16
                low = w & 0xFFFF
                if t == 5:
                    pair = next((x for x in list(range(j + 1, len(rels))) + list(range(j - 1, -1, -1))
                                 if rels[x][2] == 6 and rels[x][3] == n), None)
                    if pair is None:
                        raise Refused("%s cannot be put on this game (half an address)" % fn)
                    low = first_words[pair] & 0xFFFF
                low -= (low & 0x8000) << 1
                to = addr(n) + low + ((w & 0xFFFF) << 16 if t == 5 else 0)
                w = w & 0xFFFF0000 | ((to + 0x8000) >> 16 if t == 5 else to) & 0xFFFF
            elif t not in (0, 37):                  # R_MIPS_NONE, R_MIPS_JALR (a hint)
                raise Refused("%s cannot be put on this game (relocation %d)" % (fn, t))
            struct.pack_into("<I", flash, p, w)
    calls = {name: value + where[shn] for name, value, shn, bind in syms if bind and shn in where and name in CODE_CALLS}
    return bytes(flash), calls, (first, ndata), r - ram - ndata


def pack_code(modes, stem, at):
    """PAD-2495: the modes' own code (``m["_obj"]``, compiled by codemodes.py) for flash address *at*; empty when no
    mode has any."""
    if not any(m.get("_obj") for m in modes):
        return b""
    has = map_symbols(stem, CODE_HAS)
    if len(has) != len(CODE_HAS):
        raise Refused("the mode runtime for %s is too old for a mode's own code: build it again (build.sh)" % stem)
    ents, out = b"", b""
    body, ram = at + 8 + MAX_MODES * CODE_ENTRY, CODE_RAM[0]
    for i in range(MAX_MODES):
        m = modes[i] if i < len(modes) else {}
        if not m.get("_obj"):
            ents += b"\0" * CODE_ENTRY
            continue
        fn = "%s.c" % m["code"]
        out += b"\0" * (-(body + len(out)) % 16)
        got, calls, (first, ndata), nbss = link_code(m["_obj"], body + len(out), ram, has, fn)
        out += got
        ents += struct.pack("<%dI" % (len(CODE_CALLS) + 4), *([calls.get(c, 0) for c in CODE_CALLS] + [first, ram, ndata, nbss]))
        ents += m["code"].encode("ascii", "replace")[:CODE_FILE - 1].ljust(CODE_FILE, b"\0")
        ram += _align(ndata + nbss, 16)
        if ram > CODE_RAM[1]:
            raise Refused("%s: the modes' code keeps more in its variables than the %d bytes this game has free: make its "
                          "arrays smaller" % (fn, CODE_RAM[1] - CODE_RAM[0]))
    out += b"\0" * (-len(out) % 4)
    return struct.pack("<2I", CODE_MAGIC, 8 + len(ents) + len(out)) + ents + out


def code_blk(port):
    """The empty blocks program a mode with code has: every name of the game, which its calls look theirs up in."""
    names = (("bsw", port.get("switches")), ("blamp", port.get("lamps")), ("bcoil", port.get("coils")))
    return "".join("%s %s\n" % (k, " ".join("'" + re.sub(r"[^\w.-]", lambda c: "%%%02X" % ord(c.group()), str(n), flags=re.A)
                                            for n in v)) for k, v in names if v)


def silences(m):
    """The mode can switch the game's sounds off: game_sounds = none, or a block that does (PAD-2367)."""
    return (m.get("game_sounds") or "").strip().lower() == "none" or bool(
        re.search(r"\bhear\b", m.get("_blk") or "") or m.get("_hears"))


def build_prg(stock, modes, port, off=False, title=None, sounds=None, own=(), captions=None):
    """The stock PRG with the runtime, the modes and the tick patch: bytes, or Refused.  *title*: title.cfg's keys
    (the handicap and difficulty, PAD-2130); None takes the ones mkspkmodes.check_modes left on the modes.
    *sounds*: sounds.cfg's text (PAD-2134): then every call of the game's link_send goes through the runtime's
    pad_link_send, which plays the person's sounds in place of the game's. A mode that silences the game's sounds
    needs those calls too (PAD-2367).
    *captions*: captions.cfg's text (PAD-2489): the callouts' words, shown while they play; the same calls.
    *own*: [(mode, points or None, points_x or None)], the game's own modes a .stock file changes (PAD-2368)."""
    stem = port.get("prg") or ""
    try:
        t = H.check(stock, stem)
    except H.Refused as e:
        raise Refused(str(e))
    rt, head = runtime(stem)
    if title is None:
        title = next((m["_title"] for m in modes if m.get("_title") is not None), {})
    snd = pack_sounds(sounds, port, title) if sounds else b""
    modes = in_music_mode(modes, music_mode(parse_sounds(sounds), title) if sounds else 1)
    data = pack_data(modes, port, off) + pack_levels(modes, title) + pack_cards(modes, title) + snd
    data += b"\0" * (-len(data) % 4)
    words = pack_captions(captions, stem) if captions and not off else b""
    data += words
    data += pack_code(modes, stem, head["data"] + len(data)) if not off else b""
    data += pack_blocks(modes, port)
    data = with_coop(data, title)
    gates, patches = hold_gates(stock, stem, t, head, head["data"] + len(data)) if modes and not off else (b"", [])
    data += gates
    base = t["free_flash"] - H.FLASH
    end = head["data"] - H.FLASH + len(data)
    if words and end > H.FLASH_SIZE >= end - len(words):
        raise Refused("the words of the callouts are %d KB more than this game has room for: take the words off some "
                      "callouts, or switch Captions off" % -(-(end - H.FLASH_SIZE) // 1024))
    if base < len(stock) or end > H.FLASH_SIZE:
        raise Refused("the runtime does not fit in %s's free flash" % stem)
    out = bytearray(stock) + b"\xFF" * (base - len(stock))
    out += rt + b"\xFF" * (head["data"] - t["free_flash"] - len(rt)) + data
    if H.word(stock, t["tick_site"]) != H.jal(t["tick_target"]):
        raise Refused("%s: the tick site %08X is not jal %08X" % (stem, t["tick_site"], t["tick_target"]))
    struct.pack_into("<I", out, t["tick_site"] - H.FLASH, H.jal(head["entry"]))
    if snd or words or any(silences(m) for m in modes):
        if not head.get("link_send"):
            raise Refused("the mode runtime for %s is too old for sounds and captions: build it again (build.sh)" % stem)
        sites = link_sites(stock, t)
        if not sites:
            raise Refused("%s: no call of the game's link_send found" % stem)
        for a, op in sites:
            struct.pack_into("<I", out, a - H.FLASH, _jump(op, head["link_send"]))
    for a, w in patches:
        struct.pack_into("<I", out, a - H.FLASH, w)
    try:
        S.apply(out, own, stem, t["add_score"])
    except ValueError as e:
        raise Refused(str(e))
    if len(out) > H.FLASH_SIZE:
        raise Refused("the runtime does not fit in %s's free flash" % stem)
    return bytes(out)


# ---------------------------------------------------------------------------- PAD-2489: the callouts' words
CAP_MAGIC = 0x31544850          # "PHT1" (padcaptions.c)
CAP_TAIL = 150                  # ms the words stay after the callout
CAP_KEY = re.compile(r"(?:^|/)_f([0-9a-z])/(\1[0-9a-z]{2})\.wav$", re.I)
TEXT_COLUMNS = 32               # letters a text line holds (AMH's text on Domino's and Rob Zombie: text_columns)


def _letters(text):
    """*text* as the display's words."""
    text = unicodedata.normalize("NFKD", (text or "").translate({0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"',
                                                               0x2013: "-", 0x2014: "-", 0x2026: "..."}))
    return screen_text("".join(c for c in text if not unicodedata.combining(c))).split()


def _timed_lines(words, width):
    """[(display word, when it is said)] as [(line, [(its letters by then, when)])], lines of up to *width*, a longer
    word cut."""
    lines = [["", []]]
    for w, t in words:
        while w:
            line = lines[-1]
            if len(w) <= width - len(line[0]) - bool(line[0]):
                line[0] += (" " if line[0] else "") + w
                line[1].append((len(line[0]), t))
                break
            if not line[0]:
                line[0], w = w[:width - 1] + "-", w[width - 1:]
                line[1].append((width, t))
            lines.append(["", []])
    return [(x, at) for x, at in lines if x]


def caption_lines(text, width):
    """*text* as the display's letters in lines of up to *width*, a longer word cut."""
    return [x for x, _at in _timed_lines([(w, 0) for w in _letters(text)], width)]


def _said(field, words):
    """(ms, [(display word, when it is said)]) of captions.cfg's "<ms>[,<when>...]" (PAD-2578), or None for the ms when
    it is no number, and for the whens when they are not known."""
    f, words = [x.strip() for x in field.split(",")], words.split()
    if not f[0].isdigit():
        return None, []
    due = [int(x) for x in f[1:] if x.isdigit()]
    if len(due) != len(f) - 1 or len(due) != len(words) or due != sorted(due) or (due and due[-1] > 0xFFFF):
        due = [None] * len(words)
    return int(f[0]), [(x, t) for w, t in zip(words, due) for x in _letters(w)]


def pack_captions(text, stem):
    """The section of the callouts' words (padcaptions.c) for captions.cfg's *text*, two lines a page and each page up
    till the next one's first word is said, or for its share of the callout; empty when no line is one of this game's sounds."""
    width = (H.HOOKS.get(stem) or {}).get("text_columns") or TEXT_COLUMNS
    got = {}
    for row in (text or "").splitlines():
        path, _t, rest = row.partition("\t")
        ms, _t, words = rest.partition("\t")
        m = CAP_KEY.search(path.replace("\\", "/"))
        ms, said = _said(ms, words) if m else (None, [])
        lines = _timed_lines(said, width) if ms is not None else []
        if not lines:
            continue
        pages = [(lines[k:k + 2] + [("", [])])[:2] for k in range(0, len(lines), 2)][:255]
        total, seen, out = sum(len(a[0]) + len(b[0]) for a, b in pages), 0, b""
        for k, ((a, at_a), (b, at_b)) in enumerate(pages):
            seen += len(a) + len(b)
            steps = [(t, n) for n, t in at_a + [(len(a) + n, t) for n, t in at_b] if t is not None]
            end = ms + CAP_TAIL if k == len(pages) - 1 else pages[k + 1][0][1][0][1] if steps else ms * seen // total
            out += struct.pack("<HB", min(0xFFFF, end), len(steps)) + b"".join(struct.pack("<HB", *s) for s in steps)
            out += (a + "\0" + b + "\0").encode("ascii")
        got[m.group(2).upper()] = (len(pages), out)
    if not got:
        return b""
    ents, body, at = b"", b"", 12 + 8 * len(got)
    for key in sorted(got):
        n, out = got[key]
        ents += key.encode("ascii") + struct.pack("<BI", n, at + len(body))
        body += out
    body += b"\0" * (-len(body) % 4)
    return struct.pack("<3I", CAP_MAGIC, 12 + len(ents) + len(body), len(got)) + ents + body


# ---------------------------------------------------------------------------- PAD-2134: music modes and sounds
SND_MAGIC = 0x31534850          # "PHS1" (padsounds.c)
SND_PLAYS = 24                  # files one game sound turns through
SND_ENTS = 48                   # game sounds with a sound of the person's
SND_SHOTS = 32
SND_TURN, SND_RANDOM, SND_JUKEBOX = 0, 1, 2
NAME_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def hold_gates(stock, stem, t, head, at):
    """PAD-2487: (code, [(address, word)]): the game's own mode starts sent through the runtime, which holds them off
    while a mode of ours runs.  *at* is where the code goes (word aligned: the packed data is)."""
    if not (t["hold_calls"] or t["hold_reads"]):
        return b"", []
    if not head.get("gate"):
        raise Refused("the mode runtime for %s is too old to hold the game's modes off: build it again (build.sh)" % stem)
    patches, code, names = [], b"", b""
    where = at + 32 * len(t["hold_calls"])              # the names follow the stubs, 8 words each
    for site, start, refuse, name in t["hold_calls"]:
        if H.word(stock, site) != H.jal(start):
            raise Refused("%s: %08X does not call %08X" % (stem, site, start))
        patches.append((site, H.jal(at + len(code))))
        n = where + len(names)
        lui = lambda reg, v: 0x3C000000 | (reg << 16) | (v >> 16)               # noqa: E731
        ori = lambda reg, v: 0x34000000 | (reg << 21) | (reg << 16) | (v & 0xFFFF)     # noqa: E731
        code += struct.pack("<8I", lui(24, start), ori(24, start), lui(25, n), ori(25, n), lui(3, refuse),
                            ori(3, refuse), _jump(2, head["gate"]), 0)
        names += name.encode("ascii") + b"\0"
    for site in t["hold_reads"]:
        if H.word(stock, site) != _status_read(t):
            raise Refused("%s: %08X does not read the running mode" % (stem, site))
        patches.append((site, H.jal(head["mode_read"])))
    return code + names + b"\0" * (-len(names) % 4), patches


def _status_read(t):
    """The word a hold_reads site has in the stock program: lbu $v1, hold_status($gp)."""
    return 0x93830000 | ((t["hold_status"] - t["gp"]) & 0xFFFF)


def _jump(op, target):
    """A j (op 2) or jal (op 3) to *target*."""
    return (op << 26) | ((target >> 2) & 0x03FFFFFF)


def _jumps_to(prg, size, target):
    """[(address, op)]: every j and jal to *target* in the first *size* bytes of *prg*."""
    out = []
    for op in (2, 3):
        w = struct.pack("<I", _jump(op, target))
        at = prg.find(w, 0, size)
        while at >= 0:
            if at % 4 == 0:
                out.append((H.FLASH + at, op))
            at = prg.find(w, at + 1, size)
    return sorted(out)


def link_sites(stock, t):
    """The game's calls of its link_send (jal, and j for a tail call), which a sounds build points at
    pad_link_send."""
    return _jumps_to(stock, min(len(stock), t["size"]), t["link_send"])


def parse_sounds(text):
    """sounds.cfg (tools/jjp_emu/MODES.md; the lines pinball_decryptor/plugins/mode_sounds.py writes)."""
    out = {"names": [], "set": {}, "turn": {}, "random": set(), "mturn": {}, "mrandom": set(), "shot": [],
           "attract": [], "agap": 0, "jpool": {}, "jsong": []}
    for line in (text or "").splitlines():
        a = line.rstrip("\r").split("\t")
        if not a or not a[0] or a[0].startswith("#"):
            continue
        k, a = a[0], a[1:]
        try:
            if k == "modes":
                out["names"] = a[1].split("|") if len(a) > 1 else []
            elif k == "set":
                out["set"][(int(a[0]), a[1])] = a[2]
            elif k == "turn":
                out["turn"][a[0]] = a[1:]
            elif k == "random":
                out["random"].add(a[0])
            elif k == "mturn":
                out["mturn"][(int(a[0]), a[1])] = a[2:]
            elif k == "mrandom":
                out["mrandom"].add((int(a[0]), a[1]))
            elif k == "shot":
                out["shot"].append((a[0], a[1], a[2] if len(a) > 2 else ""))
            elif k == "attract":
                out["attract"].append(a[0])
            elif k == "agap":
                out["agap"] = int(a[0])
            elif k == "jpool":
                out["jpool"][a[0]] = a[1:]
            elif k == "jsong":
                out["jsong"].append((a[0], int(a[1]), a[2]))
        except (IndexError, ValueError):
            continue
    return out


def sound_key(key):
    """A game sound's key (its path in the project, SFX/_FC/C01.wav) -> its name on the card (b"C01"), or None."""
    stem = key.replace(chr(92), "/").rsplit("/", 1)[-1].rsplit(".", 1)[0].upper()
    if len(stem) != 3 or not all(c in NAME_CHARS for c in stem):
        return None
    return stem.encode("ascii")


def sound_files_of(cfg):
    """The person's files sounds.cfg plays (sounds/sNNN.wav), each once, in the order of the file."""
    seen = []
    for f in (list(cfg["set"].values()) + [x for v in cfg["turn"].values() for x in v] +
              [x for v in cfg["mturn"].values() for x in v] + [s[1] for s in cfg["shot"]] +
              [s[2] for s in cfg["jsong"]]):
        if f and f not in seen:
            seen.append(f)
    return seen


def free_names(files, port):
    """{file: card name (b"AZZ")}: the person's files under names no game sound has, in the folder of the game's
    first sound, from ZZ down, so the game's own names (which count up) are left alone."""
    taken = {n.upper() for n in port.get("sounds") or ()}
    folder = (sorted(taken) or ["P00"])[0][0]
    names = (folder + a + b for a in reversed(NAME_CHARS) for b in reversed(NAME_CHARS))
    out = {}
    for f in files:
        for n in names:
            if n not in taken:
                out[f] = n.encode("ascii")
                break
        else:
            raise Refused("no free sound names left on %s's card" % port.get("title", "the game"))
    return out


def music_mode(cfg, title):
    """The music mode the build bakes in (a pinHeck game has no operator menu of PAD's): title.cfg's musicmode,
    else the person's first music mode (2) when they made one, else the game's own (1)."""
    n = max(1, len(cfg["names"]))
    try:
        m = int(str((title or {}).get("musicmode", "")).strip())
    except ValueError:
        m = 2
    return min(max(m, 1), n)


def in_music_mode(modes, mode):
    """*modes* with the sounds their sound_by_mode lines name for music mode *mode*, which the build bakes in
    (PAD-2492)."""
    out = []
    for m in modes:
        own = {k: v for n, k, v in _mj().by_mode_lines(m) if n == mode}
        out.append(dict(m, **own) if own else m)
    return out


def sound_plays(cfg, mode, names):
    """[(name, kind, [(name, weight)])]: what each game sound plays in music mode *mode* (the turn rules of
    MODES.md: mode 1 the game sound, then its turn files; a mode with a set or mturn for it, the set file (else the
    game sound), then its mturn files; a jukebox song in place of a sound marked as a song)."""
    keys = []
    for k in (list(cfg["turn"]) + [k for (m, k) in cfg["set"]] + [k for (m, k) in cfg["mturn"]] +
              [k for ks in cfg["jpool"].values() for k in ks]):
        if k not in keys:
            keys.append(k)
    pools = {}
    for pool, ks in cfg["jpool"].items():
        for k in ks:
            pools.setdefault(k, pool)
    out = []
    for k in keys:
        own = sound_key(k)
        if own is None:
            continue
        if k in pools:
            songs = [(names[f], max(1, min(w, 3))) for p, w, f in cfg["jsong"] if p == pools[k] and f in names]
            if songs:
                out.append((own, SND_JUKEBOX, songs))
                continue
        if mode >= 2 and ((mode, k) in cfg["set"] or (mode, k) in cfg["mturn"]):
            first = cfg["set"].get((mode, k))
            files = (([names[first]] if first in names else [own]) +
                     [names[f] for f in cfg["mturn"].get((mode, k), []) if f in names])
            kind = SND_RANDOM if (mode, k) in cfg["mrandom"] else SND_TURN
        elif k in cfg["turn"]:
            files = [own] + [names[f] for f in cfg["turn"][k] if f in names]
            kind = SND_RANDOM if k in cfg["random"] else SND_TURN
        else:
            continue
        if len(files) > 1 or files[0] != own:
            out.append((own, kind, [(n, 1) for n in files]))
    return out


def sound_shots(cfg, port, names):
    """[(switch number, name)]: the shots that play a file.  A shot for one game mode only is left out: the
    runtime cannot see a pinHeck game's own modes."""
    ids = port.get("switch_ids") or {}
    return [(int(ids[sw]), names[f]) for sw, f, mode in cfg["shot"]
            if not mode and sw in ids and f in names and 0 <= int(ids[sw]) < 64]


def pack_sounds(text, port, title):
    """The section after the levels (struct snd_sec, padsounds.c) for sounds.cfg's *text*; Refused when it holds
    more than the runtime takes."""
    cfg = parse_sounds(text)
    names = free_names(sound_files_of(cfg), port)
    mode = music_mode(cfg, title)
    plays, shots = sound_plays(cfg, mode, names), sound_shots(cfg, port, names)
    if len(plays) > SND_ENTS:
        raise Refused("%d game sounds play sounds of yours: the game's runtime takes %d" % (len(plays), SND_ENTS))
    if len(shots) > SND_SHOTS:
        raise Refused("%d shots play sounds: the game's runtime takes %d" % (len(shots), SND_SHOTS))
    body = b""
    for own, kind, files in plays:
        if len(files) > SND_PLAYS:
            raise Refused("%s plays %d files: the game's runtime takes %d" % (own.decode(), len(files), SND_PLAYS))
        body += (own + bytes([kind, len(files), 0]) + bytes(x[1] for x in files).ljust(SND_PLAYS, b"\0") +
                 b"".join(x[0] for x in files).ljust(3 * SND_PLAYS, b"\0"))
    body += b"".join(bytes([sw]) + n for sw, n in shots)
    size = 12 + len(body)
    size += -size % 4
    return (struct.pack("<II4B", SND_MAGIC, size, len(plays), len(shots), mode, 0) + body).ljust(size, b"\0")


def card_files(text, sounds_dir, port):
    """[(path on the card, file)]: the person's files a sounds build plays, as SFX/_F<f>/<name>.wav (the sound
    board finds a sound by its name); sounds.cfg names them sounds/sNNN.wav, *sounds_dir* holds them."""
    out = []
    for f, n in free_names(sound_files_of(parse_sounds(text)), port).items():
        n = n.decode()
        out.append(("SFX/_F%s/%s.wav" % (n[0], n), os.path.join(sounds_dir, f.replace("/", os.sep).split(os.sep)[-1])))
    return out


def is_modes_build(prg):
    """True for a PRG this module wrote (the tick site calls a padheck entry)."""
    for stem, t in H.HOOKS.items():
        off = t["free_flash"] - H.FLASH
        if len(prg) > off + 20 and struct.unpack_from("<I", prg, off)[0] == HEAD_MAGIC:
            return True
    return False


def stock_of(prg):
    """The stock PRG a modes build was made from (the runtime cut off, the tick site put back),
    so a rebuilt modes update starts from stock again; a stock PRG comes back as it is."""
    for stem, t in H.HOOKS.items():
        off = t["free_flash"] - H.FLASH
        if len(prg) > off + 20 and struct.unpack_from("<I", prg, off)[0] == HEAD_MAGIC:
            s = bytearray(prg[:t["size"]])
            struct.pack_into("<I", s, t["tick_site"] - H.FLASH, H.jal(t["tick_target"]))
            ver, link = struct.unpack_from("<I", prg, off + 4)[0], struct.unpack_from("<I", prg, off + 20)[0]
            if ver >= 2 and link:                       # PAD-2134: the link_send calls put back
                for a, op in _jumps_to(s, t["size"], link):
                    struct.pack_into("<I", s, a - H.FLASH, _jump(op, t["link_send"]))
            for a, w in [(c[0], H.jal(c[1])) for c in t["hold_calls"]] + \
                    [(a, _status_read(t)) for a in t["hold_reads"]]:            # PAD-2487
                struct.pack_into("<I", s, a - H.FLASH, w)
            return bytes(S.restore(s, stem, t["add_score"]))
    return prg


#: switches the emulator and the game's own ball handling name (tools/pinheck_emu/games.py);
#: the games' switch tests show numbers only, so the rest are switch_<n>
KNOWN_SWITCHES = {"JET_V004": {32: ("shooter_lane", "SHOOTER LANE"), 34: ("trough_2", "TROUGH 2"),
                               35: ("trough_1", "TROUGH 1")},
                  "DOM_V006": {0: ("shooter_lane", "SHOOTER LANE"), 1: ("trough_1", "TROUGH 1"),
                               2: ("trough_2", "TROUGH 2"), 3: ("trough_3", "TROUGH 3")},
                  # Rob Zombie wants all of 1..7 closed for "no missing balls"; which of them
                  # are the trough and which hold balls elsewhere is not known
                  "RZO_V026": dict([(0, ("shooter_lane", "SHOOTER LANE"))] +
                                   [(n, ("ball_%d" % n, "BALL SWITCH %d" % n)) for n in range(1, 8)])}


def card_sounds(card):
    """The sounds on a pinHeck card: every SFX/_F?/xxx.wav, by its three-letter name."""
    out = []
    sfx = next((os.path.join(card, d) for d in os.listdir(card) if d.upper() == "SFX"), None)
    for d in sorted(os.listdir(sfx)) if sfx else ():
        p = os.path.join(sfx, d)
        if os.path.isdir(p) and len(d) == 3 and d.upper().startswith("_F"):
            for f in sorted(os.listdir(p)):
                stem, ext = os.path.splitext(f)
                if ext.lower() == ".wav" and len(stem) == 3 and stem[0].upper() == d[2].upper():
                    out.append(stem.upper())
    return out


def make_port(stem, card, game, version, defaults=None):
    """A pinHeck title's port report: its switches (numbers), its card's sounds, the hooks."""
    t = H.HOOKS[stem]
    known = KNOWN_SWITCHES.get(stem, {})
    syms = [known.get(n, ("switch_%d" % n,))[0] for n in range(64)]
    labels = {s: known.get(n, (None, "SWITCH %d" % n))[1] for n, s in enumerate(syms)}
    return dict(
        title=t["title"], game=game, version=version, update_ext=".zip", engine="pinheck", prg=stem,
        made_by="the game's code read and proven in tools/pinheck_emu (PAD-1422, PAD-1423): hooks.py; "
                "sounds from the card's SFX folders",
        runtime="1", points_scale=1, points_round=t.get("points_round", 0),
        points_note=("AddScore adds the points to the player's score rounded down to a multiple of "
                     "%d (no multiplier); the runtime calls it as the game's own switch handlers do"
                     % t["points_round"]) if t.get("points_round") else
                    "AddScore adds the points to the player's score as they are (no multiplier, no "
                    "rounding); the runtime calls it as the game's own switch handlers do",
        switches=syms, switch_ids={s: n for n, s in enumerate(syms)}, switch_labels=labels,
        # PAD-1469: the lamps by the number the game's lamp test shows, the coils a mode may use
        lamps=["lamp_%d" % n for n in range(64)],
        coils=sorted(t.get("coils") or ()), coil_holds=sorted(k for k, v in (t.get("coils") or {}).items() if v[2]),
        start_events=list(EVENTS), balls=t.get("balls"),
        sounds=card_sounds(card), voice_lines=0, game_modes=[], fonts=[],
        dmd=list(t["dmd"]), defaults=defaults or {},
        stock=S.block(stem),
        keys_not_here=KEYS_NOT_HERE + (PLACE_KEYS if t.get("text_abi") == "amh" else []),
    )
