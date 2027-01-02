"""PAD-2625: an expression light show written with an AI chat.

silentcorp_co (Discord): "export my light shows in a format that I can use common language AI prompts to help craft a
specific show for a specific song ... "at the chorus please use red/pink lights and rotate the speaker lights in a
circular pattern"."

:func:`brief` is the text to paste into any AI chat: the owner's words, this cabinet's lights, the song's timing, what
each pattern does, the show as it is now and the form the answer must take. :func:`read` takes the answer (with or
without the chat around it) back into a show. An answer the app cannot use is refused with every fault in words that can
be pasted back to the AI; nothing is guessed. Steps carry the time they START, not how long they last: a chat AI places
a step at a time it was given well and adds up a hundred lengths badly. No service is called and no key is needed.
"""
import json
import re

from . import cab_shows as CS

#: how close two steps of a row may start (a step's shortest)
GAP_MIN = CS.STEP_MS_MIN

#: what each pattern does, for the AI. The page's arithmetic (cabfx.js) is the source: tests/test_pad2625_show_words.py
FX_WORDS = {
    "solid": "every light in color. Black (#000000) keeps the lights dark.",
    "fade_in": "from dark up to color over the whole step.",
    "fade_out": "from color down to dark over the whole step.",
    "crossfade": "from color to color2 over the whole step.",
    "pulse": "breathes from color2 up to color and back. One breath takes 2 x pace.",
    "strobe": "flashes: color and color2 swap every pace.",
    "sweep_up": "one band of color with a tail travels the row once, forward, during the step, over color2. It "
                "does not repeat: for lights that keep turning use a chase.",
    "sweep_down": "the same band, backward.",
    "fill_up": "color fills the row over color2, forward, finishing at the end of the step.",
    "fill_down": "the same fill, backward.",
    "chase_up": "8 evenly spaced groups of color keep moving forward over color2. A group goes the whole way round or "
                "along in 8 x pace. This is the pattern for lights that rotate or run without stopping.",
    "chase_down": "the same chase, backward.",
    "bounce": "one band of color goes to the far end and back once during the step, over color2.",
    "center_out": "two bands of color run from the middle of the row out to its ends once during the step, over color2.",
    "center_in": "two bands of color run from the ends of the row in to its middle once during the step, over color2.",
    "alternate": "the right side shows color and the left side color2, then they swap every pace.",
    "rainbow": "all the hues along the row, moving. One full cycle takes 10 x pace. It uses no color.",
    "sparkle": "random dots of color on color2, changing all the time.",
    "fire": "flickering flames of color2 at the start of the row and color further along.",
    "meter": "jumps like a sound level meter: color up to a random level with a tip of color2, a new level every pace.",
}

LANE_WORDS = ("Blades", "Speaker lights")
#: the answer's names for the two rows: Stern's, then the other makers' (their cabinet and their backbox)
STERN_KEYS = ("blades", "speakers")
MAKER_KEYS = ("cabinet", "backbox")
_LANE_NAMES = {"blades": 0, "blade": 0, "cabinet": 0, "speakers": 1, "speaker": 1, "speakerlights": 1, "backbox": 1}


def _row(k):
    """What a key of the answer (:func:`_key`'s) says of a row: ``(lane, side, tier)``, side -1 left, 1 right, 0 neither
    said ("speakers_right", PAD-2675), tier 1 the top speakers, -1 the bottom ones, 0 neither said
    ("speakers_left_bottom", its words in any order, PAD-2677); None for a key that is no row."""
    side = tier = 0
    for _again in range(2):
        for w, s, t in (("left", -1, 0), ("right", 1, 0), ("top", 0, 1), ("bottom", 0, -1)):
            rest = k[len(w):] if k.startswith(w) else k[:-len(w)] if k.endswith(w) else None
            if rest and not (side and s) and not (tier and t):
                k, side, tier = rest, side or s, tier or t
    lane = _LANE_NAMES.get(k)
    return None if lane is None or (tier and lane != 1) else (lane, side, tier)


def _fields(lane):
    """The keys a show can keep lane *lane*'s steps under: its own (left, top), the right side's, the bottom's, the right
    bottom's."""
    right = CS.RIGHT[lane]
    return (lane, right, *(CS.BOTTOM[k] for k in (lane, right))) if lane in CS.BOTTOM else (lane, right)


def rows_of(show, lane, key):
    """*show*'s lists of steps in lane *lane* (0 / 1) as ``[(field, the answer's name for it)]``."""
    f = _fields(CS.LANES[lane])
    has = CS.lanes_of(show)
    if len(f) < 4 or f[2] not in has:
        words = ("", "_right")
    elif f[1] in has:
        words = ("_left_top", "_right_top", "_left_bottom", "_right_bottom")
    else:
        words = ("_top", "", "_bottom")
    return [(k, key + w) for k, w in zip(f, words) if k in has]


def two_sided(lights):
    """The lanes of *lights* (cab_shows.layout's) with lights on the left and on the right."""
    sides = {(x.get("lane"), x.get("side")) for x in lights or ()}
    return tuple(lane for lane in (0, 1) if (lane, -1) in sides and (lane, 1) in sides)


class WordsError(Exception):
    """An answer the app cannot use: ``problems``, one plain sentence each."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__(" ".join(self.problems))


# ---- times ---------------------------------------------------------------------------------------------------------
def clock(ms):
    """``m:ss.mmm``"""
    ms = max(0, int(round(ms)))
    return "%d:%02d.%03d" % (ms // 60000, ms % 60000 // 1000, ms % 1000)


_CLOCK_RE = re.compile(r"^(?:(?:(\d+):)?(\d+):)?(\d+(?:[.,]\d+)?)$")


def parse_clock(v):
    """The ms of ``m:ss.mmm``, ``h:mm:ss`` or seconds; None when it is no time."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(round(v * 1000)) if 0 <= v < 1e6 else None
    m = _CLOCK_RE.match(re.sub(r"\s*(s|sec|secs|seconds)$", "", str(v or "").strip().lower()))
    if not m:
        return None
    ms = int(round((int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + float(m.group(3).replace(",", "."))) * 1000))
    return ms if ms < 10 ** 9 else None


# ---- the show, out ---------------------------------------------------------------------------------------------------
def _step_json(st, at):
    out = {"at": clock(at), "pattern": st["fx"]}
    if st["fx"] == CS.GAME:
        out.update({"show": st.get("req", 0), "set": st.get("set", "original"), "from": clock(st.get("from", 0))})
    elif st["fx"] == CS.REC:
        out.update({"recording": st.get("rec", ""), "from": clock(st.get("from", 0))})
        if st.get("again"):
            out["repeat"] = True
    else:
        uses = CS.FX[st["fx"]][2]
        if "a" in uses:
            out["color"] = st["a"]
        if "b" in uses:
            out["color2"] = st["b"]
        if "r" in uses:
            out["pace"] = st["rate"] or 100               # 0 is the pattern's usual, 100
    if st.get("blend"):
        out["blend"] = st["blend"]
    return out


def show_json(show, lanes=(0, 1), keys=STERN_KEYS, patterns=None):
    """*show* in the answer's form, as text: a step a line. PAD-2683 *patterns*: ``{name: {"frames": [...]}}``, the light
    by light patterns to write out with it, a frame a line."""
    rows = ['  "name": %s' % json.dumps(show.get("name") or "Show", ensure_ascii=False),
            '  "loop": %s' % json.dumps(bool(show.get("loop")))]
    for lane in lanes:
        for field, key in rows_of(show, lane, keys[lane]):
            at, steps = 0, []
            for st in show.get(field) or []:
                steps.append("    " + json.dumps(_step_json(st, at), ensure_ascii=False))
                at += st["ms"]
            rows.append('  "%s": [%s]' % (key, "\n" + ",\n".join(steps) + "\n  " if steps else ""))
            rows.append('  "%s_end": "%s"' % (key, clock(at)))
    if patterns:
        rows.append('  "patterns": {\n%s\n  }' % ",\n".join('    %s: {"frames": [\n%s\n    ]}' % (
            json.dumps(n, ensure_ascii=False), ",\n".join("      " + json.dumps(f) for f in p["frames"]))
            for n, p in patterns.items()))
    return "{\n" + ",\n".join(rows) + "\n}"


# ---- the text for the AI ---------------------------------------------------------------------------------------------
def _lights_words(lights, lanes, keys, maker):
    out = []
    for lane in lanes:
        mine = [x for x in lights if x.get("lane") == lane]
        left, right = (sum(1 for x in mine if x.get("side") == s) for s in (-1, 1))
        sides = "%d on the left, %d on the right" % (left, right) if left and right else "%d lights" % len(mine)
        if maker:
            out.append('- "%s": %s. %s' % (keys[lane], (
                "the lights down the cabinet's sides and rails" if lane == 0 else "the lights on the backbox and topper"),
                "%s. Forward is %s." % (sides, "from the front of the cabinet up" if lane == 0 else "from left to right")))
        elif lane == 0:
            out.append('- "blades": a strip of lights down each side of the cabinet: %s. Forward is from the bottom up.'
                       % sides)
        else:
            out.append('- "speakers": the lights round the backbox speakers: %s. They are in circles, so a pattern that '
                       "moves forward turns clockwise and backward turns counterclockwise." % sides)
            if CS.has_tiers(mine):                            # PAD-2677
                top, bottom = (sum(1 for x in mine if x.get("side") == -1 and x.get("tier") == t) for t in (1, -1))
                out.append("  Each side has two speakers: a small one on top with a circle of %d lights and a big one below "
                           "it with a circle of %d." % (top, bottom))
    return out


def _side_words(lights, lanes, keys):
    """PAD-2675: how the two sides of a row get steps of their own."""
    out = []
    for lane in lanes:
        if lane in two_sided(lights):
            k = keys[lane]
            out.append('- To give the left and right of "%s" different steps, add a row "%s_right" with its '
                       '"%s_right_end". "%s" then lights only the left side and "%s_right" only the right. Without that '
                       "row both sides play the same steps." % (k, k, k, k, k))
    if out:
        out.append("- To make the two sides move opposite ways, use the same pattern forward in one row and backward in "
                   "the other, such as chase_up and chase_down, with the same times and pace.")
    out = ["", "# Left and right apart", *out] if out else []
    if 1 in lanes and CS.has_tiers(lights):                   # PAD-2677
        k = keys[1]
        out += ["", "# Top and bottom speakers apart",
                '- To give the top and bottom speakers different steps, use the rows "%s_top" and "%s_bottom" in place of '
                '"%s", each with its "_end".' % (k, k, k),
                '- To give all four speakers steps of their own, use "%s_left_top", "%s_left_bottom", "%s_right_top" and '
                '"%s_right_bottom", each with its "_end".' % (k, k, k, k),
                "- Each of these speakers is a ring of its own, and forward is clockwise on all of them. A chase has 2 "
                "groups of color on a ring here, not 8, and a group still goes the whole way round in 8 x pace."]
    return out


def _pattern_words(lights, maker=False):
    """PAD-2683: how a pattern sets lights one by one."""
    from . import cab_patterns as CP
    rows = CP.strips(lights)
    if not rows:
        return []
    k = next((r for r in rows if r["lane"] == 1), rows[0])["key"]
    out = ["", "# Setting lights one by one",
           'A step paints a whole row. To choose the color of each light, add "patterns" beside the rows, with a name for '
           "each pattern and its frames in order:",
           '  "patterns": {"My spin": {"frames": [{"ms": 100, "%s": {"1-3": "#ff0000", "4": "#ff8000"}}, '
           '{"ms": 100, "%s": {"2-4": "#ff0000", "5": "#ff8000"}}]}}' % (k, k),
           'Then play it with a step: {"at": "0:12.000", "pattern": "rec", "recording": "My spin", "from": "0:00.000", '
           '"repeat": true}.',
           '- "ms" is how long a frame shows, in steps of 25. Lights a frame does not name are dark.',
           '- Lights go by number, one ("4") or a range ("1-3"). "%s": "#ff0000" colors the whole row.' % k,
           "- A pattern can light the %s and the %s. A step" % (("cabinet", "backbox") if maker else ("blades", "speakers")) +
           "  plays only its own row's part, so give each row a step "
           "that plays it.",
           '- "repeat" true starts the pattern again until the step ends. Without it the lights are dark after its last '
           "frame. Keep patterns short and repeat them.",
           "- The rows and their lights. A cabinet row's light 1 is at the front, a backbox row's at the left. Rows with a "
           "number are counted from the outside in on the cabinet and from the top down on the backbox:" if maker else
           "- The rows and their lights. Blade light 1 is at the bottom. Speaker light 1 is at the top of its circle, and the "
           "numbers go clockwise:"]
    return out + ['  "%s": 1 to %d' % (r["key"], len(r["idx"])) for r in rows]


def _song_words(song, info):
    if not song:
        return ["No song is picked for this show, so its times are unknown. Use the times in my request."]
    out = ['Title, from its file name: "%s".' % song["title"]]
    length = (info or {}).get("length_ms") or song.get("ms") or 0
    if length:
        out.append("Length: %s." % clock(length))
    if not info:
        return out + ["The app could not measure this song's beat. Use the times in my request."]
    out.append("Tempo: about %g BPM, %d ms a beat, measured from the recording. It may be twice or half "
               "the tempo you know." % (info["bpm"], info["beat_ms"]))
    out += ["", "Loud and quiet parts, measured (a drop is a loud part that hits right after a quieter one):"]
    for x in info["sections"]:
        out.append("- %s to %s: %s%s" % (clock(x["start"]), clock(x["end"]),
                                         {"build": "medium"}.get(x["kind"], x["kind"]), ", a drop" if x.get("drop") else ""))
    out += ["", "Where each bar of 4 beats starts:"]
    bars = info["bars"]
    for i in range(0, len(bars), 8):
        out.append("bar %d: %s" % (i + 1, " ".join(clock(b) for b in bars[i:i + 8])))
    return out


def song_title(song):
    """The song's name for the AI: its replacement's file name, or the slot's own. Never a folder."""
    name = str(song.get("file") or song.get("name") or "")
    name = re.split(r"[\\/]", name)[-1]
    if song.get("file"):
        name = re.sub(r"\.[A-Za-z0-9]{2,4}$", "", name)
    # the app's own numbering of the game's sounds says nothing to an AI
    return re.sub(r"^(?:idx\d+|music_cat\d+_\d+)(?: - (?:music - )?|(?= *$))", "", name).strip() or "unknown"


#: PAD-2835: a show with no song: when it plays, what to make when the owner says nothing, and what the AI needs to know
WHEN_WORDS = {
    "attract": ("in attract mode, while nobody is playing,", "Make a show that draws people to the machine.",
                "It plays in attract mode, over and over, with no song. Make it 20 to 60 seconds long unless I ask for "
                "another length, and let its end run into its start."),
    "game": ("while a game is played", "Make a show that suits a game in progress without distracting the player.",
             "It plays all through a game, over and over, with no song. Make it 20 to 60 seconds long unless I ask for "
             "another length, and let its end run into its start."),
}


def brief(show, lights, wish="", song=None, info=None, lanes=(0, 1), maker=False, fx_keys=None, recs=(), patterns=None):
    """The text for the AI. *song*: the page's song (``name``, ``file``, ``seconds``); *info*: cab_auto.analyse's. PAD-2683
    *recs*: the names of the project's patterns and recordings; *patterns*: :func:`show_json`'s."""
    keys = MAKER_KEYS if maker else STERN_KEYS
    lanes = tuple(lanes)
    fx = [k for k in FX_WORDS if fx_keys is None or k in fx_keys]
    if song:
        song = {"title": song_title(song), "ms": int(round((song.get("seconds") or 0) * 1000))}
    used = {st["fx"] for lane in lanes for k, _n in rows_of(show, lane, "") for st in show.get(k) or []}
    wish = str(wish or "").strip()
    state = WHEN_WORDS.get(show.get("when"))            # PAD-2835: no song: what the machine is doing
    out = ["Write a light show for a pinball machine. The show plays %s and lights the machine's cabinet."
           % (state[0] if state else "with a song"), "",
           "# What I want", wish or (state[1] if state else "Make a show that fits the song."), "",
           "# The lights", *_lights_words(lights, lanes, keys, maker),
           "A step paints every light of its row. A row with no steps is left to the game.",
           *_side_words(lights, lanes, keys), "",
           *(("# When it plays", state[2]) if state else
             ("# The song", *_song_words(song, info), "", "# Finding the parts of the song"))]
    if state:
        pass
    elif song:
        out += ["The app does not know which part is the chorus, the verse or a solo. If my request gives times, use them. "
                "Otherwise, if you know this song, work out where its parts are and match them to the loud and quiet parts "
                "above. If you don't know it, take the loud parts that come back as the chorus. After the JSON, say in one "
                "line which times you used for each part I named, so I can correct them."]
    else:
        out += ["If my request names a part of the song without a time, ask me for the time."]
    out += ["", "# The patterns", "\"Forward\" is explained under The lights. Times are in milliseconds."]
    out += ["- %s: %s" % (k, FX_WORDS[k]) for k in fx]
    if CS.GAME in used:
        out.append("- game: the game's own show. Copy these steps from my show, with their \"show\", \"set\" and \"from\".")
    if fx_keys is None or CS.REC in fx_keys:
        out.append('- rec: plays a pattern of your own, light by light (explained under Setting lights one by one), or one '
                   'that I have. "recording" is its name and "from" where in it the step starts.'
                   + (" I have: %s." % ", ".join('"%s"' % n for n in recs) if recs else ""))
        out += _pattern_words(lights, maker)
    ends = " and ".join('"%s_end"' % n for lane in lanes for _k, n in rows_of(show, lane, keys[lane])
                        if CS.has_tiers(lights) or n == keys[lane])
    out += ["", "# The answer",
            "Answer with one JSON code block in the form of my show below, whole, not only what changed. Rules:",
            '- "at" is when a step starts, as m:ss.mmm. It plays until the next step in its row starts.',
            "- The first step of a row is at 0:00.000. Put steps in order of time, never two at the same time in a row.",
            "- %s: when the row's last step stops%s." % (ends, ", the song's length unless I ask for less" if song else ""),
            "- Use moving patterns for most of the show. Keep solid for darkness and short accents.",
            '- "color" and "color2" are #rrggbb. Use strong colors: pale ones look white on these lights.',
            '- "pace" is only for the patterns that mention it: 1 to %d. A pace that divides the beat looks best.' % CS.RATE_MAX,
            '- "blend" is optional: the step melts in from the one before over that many milliseconds.',
            "- At most %d steps in a row. For a long show, use longer steps: a chase, pulse or strobe keeps moving for as "
            "long as its step lasts." % CS.STEPS_MAX,
            "- Start steps on the bar times above where you can." if info else
            "- Keep steps at least a second long unless I ask for something faster.",
            '- "loop" true starts the show again when its steps are over.',
            "- No comments inside the JSON.", "",
            "# My show now", "```json", show_json(show, lanes, keys, patterns), "```", ""]
    return "\n".join(out)


# ---- the answer, in ----------------------------------------------------------------------------------------------------
def _loads(s):
    """JSON as chat AIs write it: also with curly quotes, a comma too many or // notes."""
    try:
        return json.loads(s)
    except ValueError:
        pass
    # a string is kept whole, so a // or a comma inside one stays
    s = s.translate({0x201c: '"', 0x201d: '"', 0x201e: '"', 0xa0: " "})
    s = re.sub(r'("(?:[^"\\\n]|\\.)*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or "", s, flags=re.S)
    s = re.sub(r'("(?:[^"\\\n]|\\.)*")|,(?=\s*[}\]])', lambda m: m.group(1) or "", s)
    try:
        return json.loads(s)
    except ValueError:
        return None


def _objects(text):
    """The outermost ``{...}`` of *text*, in order."""
    out, depth, start, quote, i = [], 0, 0, False, 0
    while i < len(text):
        c = text[i]
        if depth and c == "\\" and quote:
            i += 1
        elif depth and c in '"\u201c\u201d':
            quote = not quote
        elif c == "\n":
            quote = False                                     # no JSON string runs over a line: prose's stray quote
        elif not quote and c == "{":
            if not depth:
                start = i
            depth += 1
        elif not quote and c == "}" and depth:
            depth -= 1
            if not depth:
                out.append(text[start:i + 1])
        i += 1
    return out, depth > 0


def _key(k):
    return re.sub(r"[^a-z0-9]", "", str(k).lower().replace("centre", "center").replace("colour", "color"))


def _as_show(o):
    """The show in a parsed answer: itself, or the only one of its ``shows``; None when it is no show."""
    if not isinstance(o, dict):
        return None
    if any(_row(_key(k)) for k in o):
        return o
    inner = o.get("shows", o.get("show"))
    if isinstance(inner, list) and len(inner) == 1:
        inner = inner[0]
    return _as_show(inner) if isinstance(inner, dict) else None


def _patterns(fx_keys):
    out = {}
    for k in fx_keys:
        out[_key(CS.FX[k][0])] = k
    for k in fx_keys:                                       # a key wins over a label
        out[_key(k)] = k
    return out


def _color(v):
    m = re.match(r"^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$", str(v).strip())
    if not m:
        return None
    h = m.group(1).lower()
    return "#" + (h if len(h) == 6 else "".join(c * 2 for c in h))


def _number(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(round(v)) if abs(v) < 1e9 else None
    m = re.match(r"^(-?\d{1,9}(?:\.\d+)?)\s*(?:ms)?$", str(v).strip().lower())
    return int(round(float(m.group(1)))) if m else None


NOTHING = "There is no light show in this text. Paste the AI's whole answer, with its JSON."
CUT_OFF = "The AI's answer stops before its end. Ask it to send the whole JSON again."


def read(text, base, song_ms=0, lanes=(0, 1), lane_words=LANE_WORDS, fx_keys=None, requests=None, recs=None,
         sides=(0, 1), tiers=True, lights=None, made=None):
    """The show in an AI's answer, as ``(show, notes)``, or :class:`WordsError`. *base*: the show the answer is about: it
    keeps its song, and a row the answer leaves out keeps its steps. *requests* / *recs*: the game's own shows and the
    recordings this project has (None: not known). *sides*: the rows whose left and right can have steps of their own. *tiers*:
    whether the cabinet has a top and a bottom speaker on each side (PAD-2677). PAD-2683 *lights*: the cabinet's, for the
    answer's own light by light patterns; those its steps play go into *made*, ``{name: the file's bytes}``."""
    fx_keys = tuple(CS.FX) if fx_keys is None else tuple(fx_keys)
    text = str(text or "")
    objs, open_end = _objects(text)
    parsed = [_loads(o) for o in objs]
    shows = [s for s in map(_as_show, parsed) if s is not None]
    if not shows:
        if open_end and re.search(r"blades|speakers|cabinet|backbox", text, re.I):
            raise WordsError([CUT_OFF])
        if any(p is None and re.search(r"blades|speakers|cabinet|backbox", o, re.I) for p, o in zip(parsed, objs)):
            raise WordsError(["The JSON in this answer is broken. Ask the AI to send it again as valid JSON."])
        raise WordsError([NOTHING])
    src = {_key(k): v for k, v in shows[-1].items()}            # a corrected answer comes last
    pats, probs, notes = _patterns(fx_keys), [], []
    out = {"name": str(src.get("name") or base.get("name") or "Show"), "slot": base.get("slot"),
           "loop": src["loop"] if isinstance(src.get("loop"), bool) else bool(base.get("loop"))}
    # PAD-2637: which added file it is for; PAD-2835: attract mode, or a game
    out.update({k: base[k] for k in ("ver", "file", "when") if base.get(k)})
    if "song" in base:
        out["song"] = base["song"]
    given, own = 0, {}
    if made is not None and lights:
        outer = next((p for p in reversed(parsed) if _as_show(p) is shows[-1]), {})
        own = _own_patterns(src.get("patterns") or next((v for k, v in outer.items() if _key(k) == "patterns"), None),
                            lights, probs)
        recs = set(recs or ()) | set(own)
    for lane, field in enumerate(CS.LANES):
        word = lane_words[lane]
        names = {k: _row(k)[1:] for k in src if _row(k) and _row(k)[0] == lane}
        if lane not in lanes:
            out[field] = []
            if any(src[k] for k in names):
                notes.append("%s: left out, as this game has no such lights." % word)
            continue
        # null for a part of a row is no row; for the row itself it is no steps
        rows = {at: k for k, at in names.items() if src[k] is not None or at in ((0, 0), (-1, 0))}
        if any(t for _s, t in rows) and not (tiers and lane == 1):
            top = any(t >= 0 for _s, t in rows)
            if top and any(t < 0 for _s, t in rows):
                notes.append("%s: the bottom speakers' steps were left out, as this game has one speaker on each side."
                             % word)
            rows = {(side, 0): k for (side, t), k in sorted(rows.items(), reverse=True) if t >= 0 or not top}
        if any(side > 0 for side, _t in rows) and lane not in sides:
            rows = {at: k for at, k in rows.items() if at[0] <= 0}
            notes.append("%s: the right side's steps were left out, as this game has no left and right there." % word)
        if not rows:                                        # a row left out stays as it was
            out.update({k: [dict(st) for st in base.get(k) or []] for k in CS.lanes_of(base) if k in _fields(field)})
            notes.append("%s: not in the answer, so these steps stay as they were." % word)
            continue
        # PAD-2675: a row in the answer without a right side's plays on both sides; PAD-2677: without a top or bottom
        # speaker's, on both of those. Each list of steps the show gets, and the answer's row it comes from
        apart, tier = any(side > 0 for side, _t in rows), any(t for _s, t in rows)
        cells = {}
        for side in (-1, 1) if apart else (-1,):
            for t in (1, -1) if tier else (0,):
                cells[(side, t)] = next((rows[at] for at in ((side, t), (0, t), (side, 0), (0, 0)) if at in rows), None)
        got = {}
        for (side, t), k in cells.items():
            f = _fields(field)[(side > 0) + 2 * (t < 0)]
            mine = [at for at, x in cells.items() if x == k]
            w = " ".join([{-1: "left", 1: "right"}[side]] * (apart and all(m[0] == side for m in mine))
                         + [{1: "top", -1: "bottom", 0: ""}[t]] * (tier and all(m[1] == t for m in mine)))
            w = word + (", " + w if w else "")
            if k is None:
                kept = [x for x in (f, f.replace("_rb", "_r"), f.replace("_rb", "_b"), field) if x in CS.lanes_of(base)]
                out[f] = [dict(st) for st in base.get(kept[0]) or []] if kept else []
                notes.append("%s: not in the answer, so these steps stay as they were." % w)
                continue
            if k not in got:
                raw = [] if src[k] is None else src[k]
                if not isinstance(raw, list):
                    probs.append("%s: this must be a list of steps." % w)
                    got[k] = []
                else:
                    given += 1
                    got[k] = _lane(raw, src.get(k + "end"), src.get("length"), w, song_ms, pats, requests, recs, probs,
                                   notes)
            out[f] = [dict(st) for st in got[k]]
    if not probs and given and not any(out[k] for k in CS.lanes_of(out)):
        probs.append("The show has no steps.")
    if not probs and not given:
        probs.append("The answer has no steps for lights this game has.")
    if probs:
        raise WordsError(probs)
    played = set(CS.recs_of(out))
    for name, data in own.items():
        if name in played:
            made[name] = data
        else:
            notes.append('The pattern "%s" was left out, as no step plays it.' % name)
    return out, notes


def _own_patterns(raw, lights, probs):
    """PAD-2683: the answer's light by light patterns, ``{name: bytes}``; a faulty one is there with None."""
    from . import cab_patterns as CP
    if raw is None:
        return {}
    if isinstance(raw, list):                               # [{"name": ..., "frames": ...}]
        raw = {x.get("name"): x for x in raw if isinstance(x, dict)}
    if not isinstance(raw, dict):
        probs.append('"patterns" must be an object with a name for each pattern.')
        return {}
    out = {}
    for name, x in raw.items():
        out[str(name)], bad = CP.from_words(str(name), x, lights)
        probs += bad
    return out


def _step(raw, where, pats, requests, recs, probs, tame):
    """One step of the answer, without its time; its faults go in *probs*."""
    s = {_key(k): v for k, v in raw.items()}
    name = s.get("pattern", s.get("fx"))
    if name is None:
        probs.append('%s has no "pattern".' % where)
        return None
    fx = pats.get(_key(name))
    if fx is None and recs and str(name) in recs and CS.REC in pats.values():       # PAD-2683: called by its own name
        fx = CS.REC
        s["recording"] = name
    if fx is None:
        probs.append('%s: there is no pattern "%s". The patterns are %s.' % (
            where, str(name)[:40], ", ".join(k for k in dict.fromkeys(pats.values()) if k not in (CS.GAME, CS.REC))))
        return None
    st = CS.step(fx)
    uses = CS.FX[fx][2]
    for letter, field in (("a", "color"), ("b", "color2")):
        v = s.get(field, s.get("color1") if letter == "a" else None)
        if letter not in uses:
            continue
        if v is None:
            if letter == "a":
                probs.append('%s: %s needs a "color".' % (where, fx))
            continue
        c = _color(v)
        if c is None:
            probs.append('%s: "%s" is not a color. Write it as #rrggbb.' % (where, str(v)[:40]))
        else:
            st[letter] = c
    for field, k, hi in (("pace", "rate", CS.RATE_MAX), ("blend", "blend", CS.STEP_MS_MAX)):
        if s.get(field) is None or (k == "rate" and "r" not in uses):
            continue
        n = _number(s[field])
        if n is None:
            probs.append('%s: "%s" is not a %s. Write it in milliseconds.' % (where, str(s[field])[:40], field))
            continue
        st[k] = max(0, min(hi, n))
        if st[k] != n:
            tame.add(field)
    if fx in (CS.GAME, CS.REC):
        at = parse_clock(s.get("from", 0))
        if at is None or at > CS.FROM_MAX:
            probs.append('%s: "%s" is not a time in the show it plays.' % (where, str(s.get("from"))[:40]))
            at = 0
        st["from"] = at
    if fx == CS.GAME:
        req = _number(s.get("show", ""))
        if req is None or (requests is not None and req not in requests):
            probs.append("%s: this game has no show %s of its own. Copy the game's steps from my show unchanged." % (
                where, str(s.get("show"))[:20]))
            return None
        st.update(req=req, set="remix" if str(s.get("set")).lower() == "remix" else "original")
    if fx == CS.REC:
        name = str(s.get("recording") or "")
        if not name or (recs is not None and name not in recs):
            probs.append('%s: this project has no recording or pattern "%s".' % (where, name[:48]))
            return None
        st["rec"] = name
        st["again"] = s.get("repeat") is True
    return st


def one_set(show):
    """PAD-2643: *show* for a game with one set of shows: no step asks for a Remix it does not have."""
    for lane in CS.lanes_of(show):
        for st in show.get(lane) or ():
            if st.get("fx") == CS.GAME:
                st["set"] = "original"
    return show


def _lane(raw, end, length, word, song_ms, pats, requests, recs, probs, notes):
    n0, tame, got = len(probs), set(), []
    for i, x in enumerate(raw):
        where = "%s, step %d" % (word, i + 1)
        if not isinstance(x, dict):
            probs.append("%s is not a step." % where)
            continue
        t = next((v for k, v in x.items() if _key(k) in ("at", "start", "time")), None)
        at = parse_clock(t)
        if at is None:
            probs.append('%s has no start time. Write "at" as m:ss.mmm.' % where if t is None else
                         '%s: "%s" is not a time. Write it as m:ss.mmm.' % (where, str(t)[:40]))
        else:
            where = "%s, the step at %s" % (word, clock(at))
        st = _step(x, where, pats, requests, recs, probs, tame)
        if st is not None and at is not None:
            got.append((at, st))
    if len(probs) > n0 or not got:
        return []
    got.sort(key=lambda g: g[0])
    for (a, _s), (b, _t) in zip(got, got[1:]):
        if b - a < GAP_MIN:
            probs.append("%s: %s. Steps in a row need different start times." % (
                word, "two steps start at %s" % clock(a) if a == b else
                "the steps at %s and %s are too close" % (clock(a), clock(b))))
    if len(probs) > n0:
        return []
    if song_ms:
        late = [g for g in got if g[0] > song_ms - GAP_MIN]
        if late:
            got = got[:len(got) - len(late)]
            notes.append("%s: %d step%s after the end of the song left out." % (word, len(late), "s" * (len(late) > 1)))
        if not got:
            probs.append("%s: every step starts after the song is over (%s)." % (word, clock(song_ms)))
            return []
    if got[0][0] < GAP_MIN:
        got[0] = (0, got[0][1])
    else:
        got.insert(0, (0, CS.step("solid", a="#000000")))
        notes.append("%s: dark until the first step at %s." % (word, clock(got[1][0])))
    last = got[-1][0]
    stop = next((t for t in (parse_clock(v) for v in (end, length) if v is not None) if t is not None and t >= last + GAP_MIN),
                None)
    if stop is None:
        stop = song_ms or last + 4000
        notes.append("%s: the answer has no usable end time, so the last step stops at %s." % (word, clock(stop)))
    if song_ms and stop > song_ms:
        stop = song_ms
    out = []
    for (at, st), nxt in zip(got, [g[0] for g in got[1:]] + [stop]):
        left = nxt - at
        if left > CS.STEP_MS_MAX:
            tame.add("long")
        while left > 0:
            ms = min(left, CS.STEP_MS_MAX)
            if 0 < left - ms < GAP_MIN:                        # never a rest shorter than a step may be
                ms -= GAP_MIN
            piece = dict(st, ms=ms, blend=min(st["blend"], ms))
            out.append(piece)
            left -= ms
            st = dict(st, blend=0)
            if "from" in st:
                st["from"] = min(CS.FROM_MAX, st["from"] + ms)
    if len(out) > CS.STEPS_MAX:
        probs.append("%s: %d steps, and a row holds %d at most. Use fewer, longer steps." % (word, len(out), CS.STEPS_MAX))
        return []
    for k, words in (("pace", "a pace outside 0 to %d ms was brought back into it" % CS.RATE_MAX),
                     ("blend", "a blend outside what a step can hold was brought back into it"),
                     ("long", "a step of more than 10 minutes was cut in two")):
        if k in tame:
            notes.append("%s: %s." % (word, words))
    return out
