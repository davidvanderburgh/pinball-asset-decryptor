"""A game mode from a sentence, on this PC (PAD-2607).

"a 30 second hurry-up on the left ramp worth 5 million" becomes a few lines of rules, written by a small language
model (Qwen3-4B, Apache-2.0) that runs on the processor through CTranslate2, the engine the app has for reading
speech. The model's files are fetched once; after that nothing goes over the network, and the sentence never does.

The model only proposes. :mod:`.mode_words` reads the sentence by itself and holds the lines against it: a mode is
only made when every word and number of the sentence is in it and nothing else is. When it is not, the model gets one
more go with the complaints, and after that the person is told what is missing.

Nothing here knows a maker. A maker hands in its card's shot names and what its modes can do, and
turns the plan (:mod:`.mode_words` has its shape) into its own program."""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import threading

from . import mode_words as W
from . import payloads

FOLDER = "mode_writer"
FILES = ("config", "vocabulary", "tokenizer", "model")
#: Bytes of memory below which the PC cannot hold the model.
LEAST = 7.5e9
#: The model is let go when nobody asked for a mode for this long, seconds.
IDLE = 300
#: The makers whose modes live in the title's own folder (plugins/mode_from_words.Card writes them).
MODE_CAPS = ("jjp_modes", "spooky_modes", "pb_modes", "bof_modes", "ap_modes", "dp_modes", "spike1_modes", "cgc_modes",
             "pedretti_modes")
LONGEST = 260                   # tokens; the longest sensible answer is about half
SENTENCE_MAX = 400
#: What a mode can be asked to do beyond scoring, adding time and ending.
EXTRAS = ("multiball", "save", "say", "shake", "show")

_lock = threading.Lock()        # one sentence at a time: two starve each other
_held = {"model": None, "tokens": None, "timer": None}


class WriteError(RuntimeError):
    """It cannot run here; the message is for the person."""


class Cancelled(Exception):
    pass


def offered(mfr):
    """Whether *mfr*'s modes can be written from a sentence."""
    # parity: dispatch, Stern's Spike 2 and 3 modes live in the card project. A game with no modes of its own has nothing
    # to write (the ROM machines, older Sterns)
    if getattr(mfr, "key", "") == "stern" and getattr(mfr, "_era", "") in ("spike2", "spike3"):
        return True
    caps = getattr(mfr, "capabilities", None)
    return any(getattr(caps, c, False) is True for c in MODE_CAPS)


def _engine():
    import ctranslate2
    import tokenizers
    return ctranslate2, tokenizers


def problem():
    """Why this PC cannot do it, or ""."""
    import importlib.util
    if not all(importlib.util.find_spec(m) for m in ("ctranslate2", "tokenizers")):
        return ("Writing a mode from a sentence needs faster-whisper, which is not on this PC. "
                "Install Prerequisites adds it.")
    from .picture_maker import _memory
    total = _memory()[0]
    if total and total < LEAST:
        return ("Writing a mode from a sentence needs a computer with 8 GB of memory or more. This one has %.0f GB."
                % (total / 1024 ** 3))
    return ""


# ---- the files -----------------------------------------------------------------------------------------------------
def _pin(name):
    return payloads.HOST_PAYLOADS["mode-writer-" + name]


def folder():
    return os.path.join(payloads.cache_root(), FOLDER)


def _place(p):
    return os.path.join(folder(), p.filename[len("mode_writer_"):])


def _stamp(path):
    st = os.stat(path)
    return [st.st_size, st.st_mtime_ns]


def _checked():
    """The files that passed the full check: ``{name: [sha, stamp]}``. Reading 4 GB again each time takes too long."""
    try:
        with open(os.path.join(folder(), "checked.json"), encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _good(p, checked):
    try:
        return checked.get(os.path.basename(_place(p))) == [p.sha256, _stamp(_place(p))]
    except OSError:
        return False


def download_size():
    """Bytes still to come before the first mode."""
    checked = _checked()
    return sum(max(0, p.size - payloads.part_size(p)) for p in map(_pin, FILES)
               if not _good(p, checked) and not os.path.isfile(payloads.cache_path(p)))


def ensure(progress=None, cancel=None, log=None):
    """The model's folder, exactly the pinned files, downloading what is missing. *progress* gets ``(done, total)``
    bytes."""
    need, root = download_size(), payloads.cache_root()
    try:
        os.makedirs(folder(), exist_ok=True)
        free = shutil.disk_usage(root).free
        if need and free < need + 1e9:
            raise WriteError("The mode writer needs %.1f GB of free space for its download, and the drive with %s has "
                             "%.1f GB free." % ((need + 1e9) / 1e9, root, free / 1e9))
        if need and os.environ.get("PAD_NO_TOOL_DOWNLOAD"):
            raise WriteError("The mode writer is not on this PC, and downloads are switched off "
                             "(PAD_NO_TOOL_DOWNLOAD).")
        come, checked = 0, _checked()
        for p in map(_pin, FILES):
            if _good(p, checked):
                continue
            held, mine = payloads.part_size(p), 0

            def _step(done, _size):
                nonlocal mine
                mine = max(0, done - held)              # what was left counts as here
                if progress and need:
                    progress(min(need, come + mine), need)
            got = payloads.ensure_cached(p, log=log, progress=_step, cancel=cancel)
            come += mine
            os.replace(got, _place(p))                  # the engine wants a folder with these very names
            checked[os.path.basename(_place(p))] = [p.sha256, _stamp(_place(p))]
            tmp = os.path.join(folder(), "checked.json.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(checked, f)
            os.replace(tmp, os.path.join(folder(), "checked.json"))
    except payloads.DownloadCancelled:
        raise Cancelled() from None
    except WriteError:
        raise
    except OSError as e:
        raise WriteError("The mode writer could not be saved: %s" % e) from e
    except RuntimeError as e:
        raise WriteError("The mode writer could not be downloaded: %s" % e) from e
    return folder()


# ---- what the model is told ----------------------------------------------------------------------------------------
_SYSTEM = """You turn a pinball player's description of a game mode into short lines. Reply with the lines only.
Shots on this game: %(shots)s
%(groups)s
NAME a short title
TIME seconds the mode lasts (0 = no clock)
START shot xN            N hits on ONE shot start the mode. Exactly one START line.
ON when: action, action  a rule while the mode runs. As many lines as needed. Add 'after N seconds left' or 'before N \
seconds left' behind a shot for only the end or only the beginning.
CANNOT words             only for something asked for that no line above can say. Usually there is none.
when is: start | end | any shot | a shot name | %(group)sa shot name #N (only its Nth hit) | all of shot + shot + ... or all of every shot \
(each made once, any order) | in order shot > shot > ... | N seconds left
action is:
 score N          points, written out in full: 5 million is 5000000
 score N falling  a hurry-up: worth N at first, less as the clock runs down
 score N falling to N
 score N growing  worth N the first time, N more each time after
 score N growing by N
 add N seconds | end mode%(extras)s
Rules: use shot names exactly as listed. A shot not on the list goes in CANNOT. If the start is not said, START is the \
shot the mode is about, x1. Hits that start the mode go only in START. Do what was asked and add nothing else."""

_SAY = {"multiball": "multiball N", "save": "ball save N", "say": 'say "words on the screen"', "shake": "shake",
        "show": "light show"}


def _examples(shots, can):
    """Six answered sentences about shots this card has: a small model copies what it sees."""
    aimed = [n for n in shots.aimed() if not re.search(r"\d", n)] or shots.aimed()
    aimed = (aimed * 4)[:4]
    a, b, c, d = aimed
    lo = [n.lower() for n in aimed]
    group = max(shots.groups, key=lambda h: (h in ("spinner", "ramp"), len(shots.groups[h])), default="")
    out = [("A 20 second hurry-up on the %s worth 3 million" % lo[0],
            "NAME HURRY-UP\nTIME 20\nSTART %s x1\nON %s: score 3000000 falling, end mode" % (a, a))]
    if "multiball" in can:
        where = ("where the %ss are" % group, "every " + group) if group else ("where the %s is" % lo[2], c)
        out.append(("hit the %s twice to start a 2 ball multiball %s worth 400k, no timer" % (lo[1], where[0]),
                    "NAME MULTIBALL\nTIME 0\nSTART %s x2\nON start: multiball 2\nON %s: score 400000" % (b, where[1])))
    if group:
        out.append(("no timer, make all the %ss once to get 7 million, and show NICE when it starts" % group,
                    "NAME ALL THE %sS\nTIME 0\nSTART %s x1\n%sON all of every %s: score 7000000, end mode"
                    % (group.upper(), shots.groups[group][0], 'ON start: say "NICE"\n' if "say" in can else "", group)))
    out += [("%s then the %s then the %s for 6 million, 50 seconds" % (lo[2], lo[0], lo[1]),
             "NAME THREE IN A ROW\nTIME 50\nSTART %s x1\nON in order %s > %s > %s: score 6000000, end mode" % (c, c, a, b)),
            ("%s is 1 million but 4 million in the last 5 seconds, 25 seconds" % lo[0],
             "NAME LAST CHANCE\nTIME 25\nSTART %s x1\nON %s before 5 seconds left: score 1000000\n"
             "ON %s after 5 seconds left: score 4000000" % (a, a, a)),
            ("text my friends when the %s is hit" % lo[1],
             "NAME %s\nTIME 30\nSTART %s x1\nCANNOT text my friends" % (b.upper(), b)),
            ("35 seconds, every shot is 250k, hitting the subway wins, and a robot arm waves",
             "NAME SHOT FRENZY\nTIME 35\nSTART %s x1\nON any shot: score 250000\nCANNOT hitting the subway\n"
             "CANNOT a robot arm waves" % d)]
    return out


def _turn(who, text):
    return "<|im_start|>%s\n%s<|im_end|>\n" % (who, text)


def prompt(shots, can):
    """The part that is the same for every sentence about this card: the model reads it once."""
    system = _SYSTEM % {
        "shots": ", ".join(shots.labels),
        "groups": "".join("every %s means %s\n" % (h, " + ".join(ls)) for h, ls in shots.groups.items()),
        "group": "every ... | " if shots.groups else "",
        "extras": "".join(" | " + _SAY[x] for x in EXTRAS if x in can)}
    out = _turn("system", system)
    for said, lines in _examples(shots, can):
        out += _turn("user", said) + _turn("assistant", lines)
    return out


# ---- reading its lines -------------------------------------------------------------------------------------------
def _int(text):
    n = float(text.replace(",", ""))
    return int(n) if n == int(n) else n


_N = r"(\d[\d,]*(?:\.\d+)?)"


def _shot_list(text, shots, bad):
    """The shots *text* names: one, "a or b", "a + b", "every ramp"."""
    out = []
    for piece in re.split(r"\s*(?:\+|>|\bor\b|,)\s*", text.strip()):
        known = shots.find(piece)
        m = re.match(r"(?i)(?:every|any|all|each)(?: of)?(?: the)?\s+(.+)", piece)
        head = W._one(m[1].lower()) if m else ""
        if known:
            out.append(known)
        elif head in shots.groups:
            out += shots.groups[head]
        elif m and shots.find(m[1]):                            # "every spinner" on a game with one
            out.append(shots.find(m[1]))
        elif piece:
            bad.append("%s is not a shot on the list" % piece)
    return out


def _read_when(text, shots, bad):
    t = " ".join(text.split())
    when = {}
    while True:
        m = re.search(r"(?i)[ ,]*\b(after|before|with|in the last)(?: the last)? %s seconds?(?: (?:are )?left)?$" % _N, t)
        if not m:
            break
        when["before" if m[1].lower() == "before" else "after"] = _int(m[2])
        t = t[:m.start()].strip()
    low = t.lower()
    m = re.fullmatch(r"(?i)(?:at )?%s seconds? left" % _N, t)
    if m:
        when.update(on="left", seconds=_int(m[1]))
    elif low in ("start", "mode start"):
        when["on"] = "start"
    elif low in ("end", "mode end", "end mode", "the end", "mode ends"):
        when["on"] = "end"
    elif low in ("any shot", "every shot", "all shots"):
        when["on"] = "any"
    elif low.startswith("all of"):
        rest = t[6:].strip()
        every = re.fullmatch(r"(?i)(?:any|every|all|the)?\s*shots?", rest)
        when.update(on="all", shots=list(shots.labels) if every else _shot_list(rest, shots, bad))
    elif low.startswith("in order"):
        when.update(on="order", shots=_shot_list(t[8:], shots, bad))
    elif not t and when.get("after"):
        when = {"on": "left", "seconds": when["after"]}
    else:
        m = re.fullmatch(r"(.+?)\s*#\s*(\d+)", t)
        if m:
            t, when["nth"] = m[1], int(m[2])
        m = re.fullmatch(r"(?i)(?:the )?([a-z]+)(?: hit (?:on|of))?(?: the)? (.+)", t)
        if m and m[1].lower() in W._NTH and not shots.find(t):  # "ON third Left ramp"
            t, when["nth"] = m[2], W._NTH[m[1].lower()]
        when.update(on="shots", shots=_shot_list(t, shots, bad))
    if "shots" in when:
        when["shots"] = when["shots"] if when["on"] == "order" else list(dict.fromkeys(when["shots"]))
        if not when["shots"]:
            bad.append("no shot in: %s" % text)
        elif when["on"] in ("all", "order") and len(when["shots"]) < 2:
            when["on"] = "shots"
    return when


def _read_action(text, bad):
    t = text.strip().rstrip(".")
    m = re.fullmatch(r"(?i)score %s(?: points)?(?:\s+(falling|growing)(?:\s+(to|by)\s+%s)?)?" % (_N, _N), t)
    if m:
        a = {"do": "score", "points": _int(m[1]), "how": (m[2] or "").lower()}
        if m[4]:
            a["to" if m[3].lower() == "to" else "step"] = _int(m[4])
        if (m[2] or "").lower() == "growing" and m[4] and m[3].lower() == "to":
            bad.append("growing goes by a number, not to one")
        return a
    for rx, kind, key in ((r"add %s seconds?", "add", "seconds"), (r"multiball %s(?: balls?)?", "multiball", "balls"),
                          (r"ball save %s(?: seconds?)?", "save", "seconds")):
        m = re.fullmatch("(?i)" + rx % _N, t)
        if m:
            return {"do": kind, key: _int(m[1])}
    m = re.fullmatch(r"(?i)say\s+[\"'](.+)[\"']", t)
    if m:
        return {"do": "say", "text": m[1].strip()}
    kind = {"end mode": "end", "shake": "shake", "light show": "show", "multiball": "multiball",
            "ball save": "save"}.get(t.lower())
    if kind == "multiball":
        return {"do": kind, "balls": 2}
    if kind == "save":
        return {"do": kind, "seconds": 10}
    if kind:
        return {"do": kind}
    if not re.match(r"(?i)(?:un)?light ", t):               # lights are the builder's: it lights what scores
        bad.append("no such action: %s" % t)
    return None


def parse(text, shots):
    """The model's lines as ``(plan, what it said it cannot do, what makes no sense)``."""
    plan = {"name": "", "seconds": W.SECONDS, "start": {"shots": [], "hits": 1}, "color": W.COLOR, "rules": []}
    cannot, bad = [], []
    for line in text.splitlines():
        line = line.strip().strip("`")
        word, _, rest = line.partition(" ")
        word, rest = word.upper().rstrip(":"), rest.strip()
        if not line:
            if plan["rules"] or cannot:
                break                                           # what comes after a gap is chatter
            continue
        if word == "NAME":
            plan["name"] = rest
        elif word == "TIME":
            m = re.match(_N, rest)
            if m:
                plan["seconds"] = _int(m[1])
            else:
                bad.append("no time in: %s" % line)
        elif word == "START":
            m = re.fullmatch(r"(?i)(?:after )?(?:(\d+) (?:hits? (?:on|of) )?)?(.+?)(?:\s+x\s*(\d+))?", rest)
            got = _shot_list(m[2], shots, []) if m else []       # mode_words puts right a start it got wrong
            if got and not plan["start"]["shots"]:
                plan["start"] = {"shots": got, "hits": max(1, int(m[3] or m[1] or 1))}
        elif word == "ON":
            m = re.match(r"(?i)(multiball \d+)\s*:\s*([^:\"]+:.*)", rest)
            if m:                                               # "ON multiball 2: any shot: score 1": two rules in one
                plan["rules"].append({"when": {"on": "start"}, "do": [_read_action(m[1], bad)]})
                rest = m[2]
            when, colon, do = rest.partition(":")
            if not colon and _read_action(rest, []):            # "ON multiball 2": at the start
                when, do = "start", rest
            when = _read_when(when, shots, bad)
            acts = [_read_action(a, bad) for a in re.split(r",\s*(?=(?:[^\"]*\"[^\"]*\")*[^\"]*$)", do) if a.strip()]
            acts = [a for a in acts if a]
            same = next((r for r in plan["rules"] if r["when"] == when), None)
            if same:
                same["do"] += [a for a in acts if a not in same["do"]]
            elif acts:
                plan["rules"].append({"when": when, "do": acts})
        elif word == "CANNOT":
            cannot.append(rest.strip(" .\"'"))
        else:
            bad.append("not a line: %s" % line)
    _join(plan["rules"])
    return plan, cannot, bad


def _join(rules):
    """The same rule written out once a shot is one rule for several."""
    for r in list(rules):
        for o in rules:
            if o is r:
                break
            a, b = o["when"], r["when"]
            if a["on"] == b["on"] == "shots" and o["do"] == r["do"] and not a.get("nth") and not b.get("nth") \
                    and {k: v for k, v in a.items() if k != "shots"} == {k: v for k, v in b.items() if k != "shots"}:
                a["shots"] += [x for x in b["shots"] if x not in a["shots"]]
                rules[:] = [x for x in rules if x is not r]
                break


# ---- one sentence --------------------------------------------------------------------------------------------------
def _release():
    if _lock.acquire(blocking=False):
        try:
            _held.update(model=None, tokens=None, timer=None)
        finally:
            _lock.release()


def release():
    """Let the model's memory go now, unless a sentence is being written."""
    _release()


def _load():
    if _held["timer"]:
        _held["timer"].cancel()
    if _held["model"] is None:
        threads = max(1, min(8, (os.cpu_count() or 2) // 2))
        try:
            ct2, tok = _engine()
            _held["tokens"] = tok.Tokenizer.from_file(os.path.join(folder(), "tokenizer.json"))
            _held["model"] = ct2.Generator(folder(), device="cpu", compute_type="int8", inter_threads=1,
                                           intra_threads=threads)
        except (ImportError, RuntimeError, MemoryError, ValueError, OSError) as e:
            raise WriteError("The mode writer could not start: %s" % e) from e
    return _held["model"], _held["tokens"]


def _run(static, asked, on_text, cancel):
    model, tok = _load()

    def cut(text):
        return tok.encode(text, add_special_tokens=False).tokens
    out, said = [], ""
    try:
        for step in model.generate_tokens(cut(asked), max_length=LONGEST, sampling_topk=1, end_token="<|im_end|>",
                                          static_prompt=cut(static), cache_static_prompt=True):
            if cancel and cancel():
                raise Cancelled()
            out.append(step.token_id)
            said = tok.decode(out)
            if on_text:
                on_text(said)
            if re.search(r"(?m)^(?:ON|CANNOT) .*\n\s*\n", said):
                break
    except (RuntimeError, MemoryError) as e:
        raise WriteError("The mode writer stopped: %s" % e) from e
    return said.strip()


def judge(said, sentence, default_start, can):
    """The :class:`mode_words.Result` of the model's answer *said*, what makes no sense in it first."""
    plan, cannot, bad = parse(said, sentence.shots)
    result = W.check(sentence, plan, default_start, cannot, can)
    if bad and not result.missing:
        result.miss(UNSURE + "all of it.")
    sure = [m for m in result.missing if not m.startswith(UNSURE)]
    result.missing = sure or result.missing                     # a part it can't do, then no guesses at the rest
    return result, bad


UNSURE = "It could not work out "


@contextlib.contextmanager
def held(run=None):
    """The model for one sentence, as ``ask(static, asked, on_text, cancel)``: nobody else has it meanwhile, and it is
    let go :data:`IDLE` seconds after. *run* stands in for it in tests."""
    with _lock:
        try:
            yield run or _run
        finally:
            if _held["model"] is not None:
                _held["timer"] = threading.Timer(IDLE, _release)
                _held["timer"].daemon = True
                _held["timer"].start()


def write(text, names, default_start, can, on_text=None, cancel=None, run=None):
    """The mode *text* asks for, as a :class:`mode_words.Result`. *names*: the card's playfield shots, as the port has
    them; the plan's shots come back under those names. *default_start*: a shot no other mode starts on. *can*: which
    of :data:`EXTRAS` its modes can do. *on_text* gets the lines as they are written. *run* stands in for the model in
    tests."""
    shots = W.Shots(names)
    text = " ".join(str(text or "").split())
    sentence = W.Sentence(text, shots)
    can = set(can) & set(EXTRAS)
    if not sentence.tokens or len(text) > SENTENCE_MAX or not shots.labels:
        result = W.Result({"rules": []})
        result.miss("Say what the mode should do." if not sentence.tokens else
                    "Say it in %d letters or fewer." % SENTENCE_MAX if shots.labels else
                    "This game has no named shots a mode can use.")
        return result
    default_start = next((k for k, v in shots.real.items() if v == default_start), shots.aimed()[:1] or shots.labels[:1])
    if isinstance(default_start, list):
        default_start = default_start[0]
    static = prompt(shots, can)
    with held(run) as ask:
        asked = _turn("user", text) + "<|im_start|>assistant\n"
        said = ask(static, asked, on_text, cancel)
        result, bad = judge(said, sentence, default_start, can)
        unsure = [m for m in result.missing if m.startswith(UNSURE)]
        if unsure and len(unsure) == len(result.missing):           # the sentence is fine, its lines are not
            again = "Those lines are wrong. %s Write all the lines again for: %s" % (" ".join(unsure + bad), text)
            said = ask(static, _turn("user", text) + _turn("assistant", said) + _turn("user", again)
                       + "<|im_start|>assistant\n", on_text, cancel)
            second, _bad = judge(said, sentence, default_start, can)
            if len(second.missing) <= len(result.missing):
                result = second
    result.said = said
    result.mark(sentence)
    plan = result.plan
    if not result.missing:
        W.trace(sentence, plan)
    for w in [plan["start"]] + [r["when"] for r in plan["rules"]]:
        if w.get("shots"):
            w["shots"] = [shots.real[x] for x in w["shots"]]
    return result
