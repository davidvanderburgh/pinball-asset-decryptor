"""Accessibility on every maker that runs our modes (PAD-1589 Stern Spike 2, PAD-1607 Spike 3, PAD-2138 JJP, Spooky,
Pinball Brothers, PAD-2357 Barrels of Fun, American Pinball, Dutch Pinball): colour-blind insert colours and spoken scores.

The maker-free parts live here: the colour-blind presets and their integer hue remap (:func:`remap`, copied
byte-for-byte into every runtime: tests/test_pad1589_accessibility.py and tests/test_pad2138_accessibility.py hold the
copies together), the number words a score is said in (:func:`say_score`) and the Write-time clips made with the
computer's own voice (:func:`make_words`). Each maker's rows and files are drawn by its own code:

* Stern Spike 2 and Spike 3: ``plugins/stern/accessibility.py`` (access.cfg, the runtime's COLOR BLIND and SPOKEN
  SCORES rows);
* the other makers: title.cfg ``colour_blind`` / ``spoken_scores`` in the shared mode-file format
  (``tools/jjp_emu/MODES.md`` "Accessibility"), the words shipped as ``sounds/speak_NN_<word>.wav``.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

# ---- colour-blind presets -------------------------------------------------------------------------------------------

#: each preset: its menu value (0 is Off), its name, and its hue map - (game hue, shown hue) in degrees at the game's
#: colours, linear between them round the wheel (the shorter way). Found by search (C:/tmp/PAD-1589/cvd_lab2.py):
#: order kept, the smallest distance between any two of :data:`GAME_COLOURS` as the player sees them made largest.
PRESETS = {
    "red_green": (1, "Red-green", ((0, -5), (25, 105), (50, 155), (120, 190), (180, 210), (240, 260), (275, 335),
                                   (300, 340))),
    "blue_yellow": (2, "Blue-yellow", ((0, 0), (25, 25), (50, 40), (120, 135), (180, 200), (240, 230), (275, 290),
                                       (300, 305))),
}
PRESET_ORDER = ("red_green", "blue_yellow")
DEFAULT_PRESET = "red_green"
#: the colours Stern's games light shots in (Venom's Grendel orange is c02000, PAD-945)
GAME_COLOURS = {"red": 0xff0000, "orange": 0xff6000, "yellow": 0xffd000, "green": 0x00ff00, "cyan": 0x00ffff,
                "blue": 0x0000ff, "purple": 0x8000ff, "magenta": 0xff00ff, "white": 0xffffff}
#: the service menu's COLOUR BLIND row: 0 Off, then the presets (values shown from 0)
CVD_MENU_VALUES = 1 + len(PRESET_ORDER)
CVD_MENU_HELP = "0 Off, 1 red-green, 2 blue-yellow: inserts in colors kept apart"
SPOKEN_MENU_HELP = "On: says the player and score at each ball's end"
#: PAD-2337: the service menu's CAPTIONS row
CAPTIONS_MENU_HELP = "On: shows each callout's words on the screen"

#: PAD-2410: how the captions look, one list for the service menu's rows, the Play options tab (its choices and its
#: picture) and the build: each setting's name on the tab, its row's caption and help line (63 characters), the choice
#: it starts on and its choices in the order of the row's values from 0. The runtime's own copy (pad_mode_runtime.c
#: cap_size, cap_tint, cap_look_def) is held to this one by tests/test_pad2410_caption_look.py.
#: A size is (letter height, line height) and a color (red, green, blue), on the game's 1360 x 768 screen.
CAPTION_LOOK = {
    "words": {"key": "caption_words", "name": "Word by word", "caption": "CAPTION WORD BY WORD", "default": 1,   # PAD-2565
              "onoff": True, "help": "Off: the whole line at once. On: each word as it is said.",
              "choices": (("Off", False), ("On", True))},
    "size": {"key": "caption_size", "name": "Size", "caption": "CAPTION SIZE", "default": 1,
             "help": "0 small, 1 medium, 2 large, 3 extra large",
             "choices": (("Small", (36, 43)), ("Medium", (44, 52)), ("Large", (60, 71)), ("Extra large", (76, 90)))},
    "place": {"key": "caption_place", "name": "Place", "caption": "CAPTION PLACE", "default": 0,
              "help": "0 bottom of the screen, 1 top of the screen",
              "choices": (("Bottom", "bottom"), ("Top", "top"))},
    "color": {"key": "caption_color", "name": "Color", "caption": "CAPTION COLOR", "default": 0,
              "help": "0 white, 1 yellow, 2 cyan, 3 green",
              "choices": (("White", (0xff, 0xff, 0xff)), ("Yellow", (0xff, 0xe6, 0x2e)),
                          ("Cyan", (0x4d, 0xe8, 0xff)), ("Green", (0x66, 0xf2, 0x66)))},
    "back": {"key": "caption_back", "name": "Background", "caption": "CAPTION BACKGROUND", "default": 1,
             "help": "0 none, 1 see-through box, 2 solid black box",
             "choices": (("None", 0.0), ("See-through box", 0.72), ("Solid box", 1.0))},
}
#: the rows' setting keys, in the order the rows are listed
CAPTION_LOOK_KEYS = tuple(v["key"] for v in CAPTION_LOOK.values())
CAPTION_LOOK_OF = {v["key"]: k for k, v in CAPTION_LOOK.items()}


def caption_look_row(look, value):
    """The operator menu's row for one part of the look, starting on choice *value*: ``(key, values, names, options)``.
    It gives way to every other setting when the menu is full."""
    v = CAPTION_LOOK[look]
    return v["key"], len(v["choices"]), (), {"default": int(value) + 1, "help_text": v["help"],
                                             "onoff" if v.get("onoff") else "from_zero": True, "yields": True}


def clean_caption_look(raw):
    """``{"words", "size", "place", "color", "back"}``, each a choice's number: *raw*'s where it names one, else the default."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for k, v in CAPTION_LOOK.items():
        n = raw.get(k)
        out[k] = n if type(n) is int and 0 <= n < len(v["choices"]) else v["default"]
    return out


def _tdiv(a, b):
    """C's integer division (towards zero), so the copies in C and JavaScript give the same bytes."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def _anchors(preset):
    """The preset's hue map in tenths of a degree, closed round the wheel."""
    pts = [(a * 10, o * 10) for a, o in PRESETS[preset][2]]
    return pts + [(pts[0][0] + 3600, pts[0][1] + 3600)]


def remap(rgb, preset):
    """``rgb`` (0xRRGGBB) as the colour-blind *preset* shows it: its hue moved, its brightest and dimmest parts kept
    (so the level the game gives it stays). Grey and white stay as they are; an unknown preset changes nothing."""
    if preset not in PRESETS:
        return rgb & 0xffffff
    r, g, b = (rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    if not d:
        return rgb & 0xffffff
    if mx == r:
        h = _tdiv(600 * (g - b), d)
    elif mx == g:
        h = _tdiv(600 * (b - r), d) + 1200
    else:
        h = _tdiv(600 * (r - g), d) + 2400
    h %= 3600
    pts = _anchors(preset)
    o = h
    for (a, oa), (bb, ob) in zip(pts, pts[1:]):
        if a <= h < bb:
            dd = (ob - oa) % 3600
            if dd > 1800:
                dd -= 3600
            o = oa + _tdiv(dd * (h - a), bb - a)
            break
    o %= 3600
    sector, f = o // 600, o % 600
    rise, fall = mn + d * f // 600, mx - d * f // 600
    r, g, b = ((mx, rise, mn), (fall, mx, mn), (mn, mx, rise), (mn, fall, mx), (rise, mn, mx), (mx, mn, fall))[sector]
    return (r << 16) | (g << 8) | b


def preset_value(preset):
    """The menu value of *preset* (1, 2), 0 for none."""
    return PRESETS[preset][0] if preset in PRESETS else 0


# ---- spoken scores --------------------------------------------------------------------------------------------------

#: the words the card carries, by their number in sounds.cfg's ``sword`` lines (the runtime's ACC_W_* in the same order)
WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
         "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty", "forty",
         "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "million", "billion", "player",
         "points")
W = {w: i for i, w in enumerate(WORDS)}


def _below_thousand(n):
    out = []
    if n >= 100:
        out += [W[WORDS[n // 100]], W["hundred"]]
        n %= 100
    if n >= 20:
        out.append(W[WORDS[20 + n // 10 - 2]])
        n %= 10
        if n:
            out.append(n)
    elif n:
        out.append(n)
    return out


def number_words(n):
    """The word numbers (indices into :data:`WORDS`) that say *n*: 1234567 -> one million two hundred thirty four
    thousand five hundred sixty seven. The runtime's acc_say_number does the same."""
    n = int(n)
    if n <= 0:
        return [W["zero"]]
    out = []
    for scale, word in ((10 ** 9, "billion"), (10 ** 6, "million"), (10 ** 3, "thousand")):
        if n >= scale:
            out += _below_thousand(n // scale % 1000) if n // scale < 1000 else number_words(n // scale)
            out.append(W[word])
            n %= scale
    return out + _below_thousand(n)


def say_score(player, score):
    """The words said at a ball's end: player N, then the score."""
    return [W["player"], int(player)] + number_words(score)


def spoken(indices):
    """The words, as text (for logs and tests)."""
    return " ".join(WORDS[i] for i in indices)


#: why the computer cannot make the words (no voice to make them with)
NO_VOICE = ("This computer has no text-to-speech voice the app can use to make the spoken numbers (Windows: its own "
            "voices; macOS: say; Linux: install espeak-ng).")


def voice():
    """``(kind, how)`` of the computer's voice the words are made with, or ``("", why)``."""
    if sys.platform.startswith("win"):
        return "sapi", "the Windows voice"
    if sys.platform == "darwin" and shutil.which("say"):
        return "say", "the macOS voice"
    for exe in ("espeak-ng", "espeak"):
        if shutil.which(exe):
            return exe, exe
    return "", NO_VOICE


#: the words' making: 2 = the voice's silence cut off each end (:func:`trim_silence`)
WORDS_REV = 2

_SAPI = r'''
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.Rate = 1
foreach ($line in Get-Content -Encoding UTF8 -LiteralPath $args[0]) {
  $p = $line.Split("`t")
  $s.SetOutputToWaveFile($p[1])
  $s.Speak($p[0])
}
$s.SetOutputToNull()
'''


def say_texts(todo, timeout=300):
    """Speak each ``(text, wav path)`` of *todo* with the computer's own voice (there must be one: :func:`voice`). The
    texts may be anybody's (a player's name): they go in by file, never as an argument a program could read as an
    option, and a text is one line."""
    kind = voice()[0]
    todo = [(" ".join(text.split()), path) for text, path in todo]
    with tempfile.TemporaryDirectory(prefix="pad_speak_") as tmp:
        lst = os.path.join(tmp, "words.txt")
        if kind == "sapi":
            ps1 = os.path.join(tmp, "say.ps1")
            with open(lst, "w", encoding="utf-8") as f:
                f.write("".join("%s\t%s\n" % one for one in todo))
            with open(ps1, "w", encoding="utf-8") as f:
                f.write(_SAPI)
            subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1, lst],
                           check=True, capture_output=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return
        for text, path in todo:
            with open(lst, "w", encoding="utf-8") as f:
                f.write(text + "\n")
            cmd = (["say", "-o", path, "--data-format=LEI16@22050", "-f", lst] if kind == "say"
                   else [kind, "-w", path, "-f", lst])
            subprocess.run(cmd, check=True, capture_output=True, timeout=60)


def make_words(cache_dir, log=None, timeout=300):
    """``[(word number, wav path)]``: each of :data:`WORDS` spoken by the computer's own voice into *cache_dir* (kept:
    the same voice makes the same files, so a second Write makes none). Raises RuntimeError when there is no voice or
    it failed."""
    kind, how = voice()
    if not kind:
        raise RuntimeError(how)
    os.makedirs(cache_dir, exist_ok=True)
    tag = hashlib.md5(("%s|%d|%s" % (kind, WORDS_REV, "|".join(WORDS))).encode()).hexdigest()[:10]
    paths = [os.path.join(cache_dir, "speak_%02d_%s_%s.wav" % (i, w, tag)) for i, w in enumerate(WORDS)]
    for f in os.listdir(cache_dir):                      # another voice's, or made before this revision
        if f.startswith("speak_") and f.endswith(".wav") and os.path.join(cache_dir, f) not in paths:
            try:
                os.remove(os.path.join(cache_dir, f))
            except OSError:
                pass
    todo = [(i, p) for i, p in enumerate(paths) if not (os.path.isfile(p) and os.path.getsize(p) > 1000)]
    if todo:
        if log:
            log("Spoken scores: making %d spoken number(s) with %s." % (len(todo), how), "info")
        say_texts([(WORDS[i], p) for i, p in todo], timeout)
        bad = [WORDS[i] for i, p in todo if not (os.path.isfile(p) and os.path.getsize(p) > 1000)]
        if bad:
            raise RuntimeError("%s made no sound for: %s" % (how, ", ".join(bad)))
        for _i, p in todo:
            trim_silence(p)
    return list(enumerate(paths))


def trim_silence(path, floor=0.02, keep_ms=20):
    """Cut the silence a voice leaves before and after a word (Windows' runs 0.3-0.5 s each side: a score of nine
    words would outrun the 10 s the end of a ball can be held), keeping *keep_ms* each side. 16-bit PCM WAVs only;
    anything else is left as it is."""
    import array
    import wave
    try:
        with wave.open(path, "rb") as w:
            ch, sw, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            if sw != 2:
                return False
            data = array.array("h", w.readframes(n))
    except (OSError, EOFError, wave.Error):
        return False
    if sys.byteorder != "little":
        data.byteswap()
    lim = int(32767 * floor)
    frames = len(data) // ch
    loud = [i for i in range(frames) if max(abs(data[i * ch + c]) for c in range(ch)) > lim]
    if not loud:
        return False
    pad = rate * keep_ms // 1000
    a, b = max(0, loud[0] - pad), min(frames, loud[-1] + 1 + pad)
    if a == 0 and b == frames:
        return False
    out = data[a * ch:b * ch]
    if sys.byteorder != "little":
        out.byteswap()
    with wave.open(path, "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(out.tobytes())
    return True


# ---- the mode-file makers (PAD-2138) --------------------------------------------------------------------------------

#: makers whose mode runtime reads title.cfg's ``colour_blind`` / ``spoken_scores`` (the mode-file format).
#: PAD-2513: Pedretti and Stern Spike 1 take ``colour_blind`` only (no sound files of ours play there)
# parity: Chicago Gaming's inserts are one color each and its games play only their own sounds
MODE_FILE_MAKERS = ("jjp", "spooky", "pb", "bof", "ap", "dp", "pedretti")
#: title.cfg's values for ``colour_blind`` (index = the row's value)
CVD_CHOICES = ("off",) + PRESET_ORDER
#: the file name each word ships under in a card's sounds/ folder
WORD_FILE = "speak_%02d_%s.wav"


def offered(mfr):
    """Whether *mfr*'s current platform can recolour inserts (and, but for Spike 1 and Pedretti, say scores)."""
    key = getattr(mfr, "key", "") if mfr is not None else ""
    if key == "stern":      # parity: each Stern era has its own mode runtime
        # parity: Stern's access.cfg rides its mode runtimes; Spike 1's title.cfg rides padrules.h
        return getattr(mfr, "_era", "") in ("spike2", "spike3", "spike1")
    return key in MODE_FILE_MAKERS


def word_files():
    """[(index, file name)] of the 34 words as a mode folder's speak/ carries them."""
    return [(i, WORD_FILE % (i, w)) for i, w in enumerate(WORDS)]


def cvd_value(text):
    """title.cfg's ``colour_blind`` value -> the row's 0..2 (unknown = 0, off)."""
    t = (text or "").strip().lower().replace("-", "_")
    return CVD_CHOICES.index(t) if t in CVD_CHOICES else 0
