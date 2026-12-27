"""PAD-2489: captions - each callout's words on the game's screen while it plays, for every maker whose games run our
modes (Stern Spike 2 and Spike 3 have their own list, :mod:`..plugins.stern.captions`, PAD-2337).

The words are the project's transcripts (``callouts.csv``, Transcribe on the Audio tab). Each of these games plays its
sounds from named files, so a recording is known by its path in the project. When the title's title.cfg says
``captions = on``, a build puts ``captions.cfg`` in the title's mode folder: a line
``<path in the project, lower case>\\t<ms>\\t<words>`` for each callout, UTF-8, sorted. The runtime shows the words of
the line whose path is the end of the played file's own path, until the sound is over. ``<ms>,<t0>,<t1>...`` also says
when each word is said, and the words come up one by one (PAD-2578, :mod:`.word_times`).

A replaced sound keeps its caption only when its words are known to be the new recording's
(:mod:`.caption_words`). Anything else would put the old words under a new voice."""
import os
import unicodedata

from . import caption_words

CFG_NAME = "captions.cfg"
#: makers whose mode runtime draws the words from a title's mode folder (Stern goes by its era)
MODE_FILE_MAKERS = ("jjp", "spooky", "pb", "bof", "ap", "dp")
#: the runtime's limits (pad_mode_runtime.c CAP_WORDS, CAP_MAX and its file buffer; the last byte is the end mark)
WORDS_MAX = 639
LINES_MAX = 16384
BYTES_MAX = 2 * 1024 * 1024 - 1
#: what a caption can be written with: ASCII, and the Latin letters other languages' callouts use
CHARS = "".join(chr(c) for c in list(range(32, 127)) + list(range(0xA1, 0x180)) if c != 0xAD)
_CHARSET = frozenset(CHARS)
_PLAIN = {"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u201c": '"', "\u201d": '"', "\u201e": '"',
          "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2015": "-", "\u2212": "-",
          "\u2026": "...", "\u00a0": " ", "\u2032": "'", "\u2033": '"'}

NO_WORDS = "Transcribe the callouts on the Audio tab first: no callout of this project has words yet."


def offered(mfr):
    """Whether *mfr*'s current platform can show a callout's words while it plays (PAD-2489)."""
    key = getattr(mfr, "key", "") if mfr is not None else ""
    if key == "stern":      # parity: dispatch, Stern goes by its era
        # parity: SAM and Whitestar run from a ROM, there is no file to add a runtime to
        return getattr(mfr, "current_era", "") in ("spike1", "spike2", "spike3")
    # parity: Chicago Gaming's and Pedretti's mode runtime (tools/padvm/padrules.h) draws nothing on the display
    return key in MODE_FILE_MAKERS


def clean(text):
    """*text* as one line the caption font can write: curly quotes and long dashes made plain, a letter the font lacks
    without its accent or left out, at most :data:`WORDS_MAX` bytes (cut at a word)."""
    out = []
    for ch in str(text or ""):
        ch = _PLAIN.get(ch, ch)
        if ch.isspace():
            out.append(" ")
        elif all(c in _CHARSET for c in ch):
            out.append(ch)
        else:
            out.append("".join(c for c in unicodedata.normalize("NFKD", ch) if c in _CHARSET))
    s = " ".join("".join(out).split())
    if not any(c.isalnum() for c in s):
        return ""
    if len(s.encode("utf-8")) > WORDS_MAX:
        s = s.encode("utf-8")[:WORDS_MAX - 3].decode("utf-8", "ignore")
        s = (s.rsplit(" ", 1)[0] if " " in s else s).rstrip(" ,;:-") + "..."
    return s


def _rel(f, row):
    folder = f.get(row, "folder").replace("\\", "/").strip("/")
    return "/".join(p for p in ("" if folder == "." else folder, f.get(row, "file")) if p)


# ---- the project's words -----------------------------------------------------------------------------------------
def rows(project):
    """``{rel: {"text", "ms"}}`` of the project's callouts that have words: its ``callouts.csv`` rows of speech (or with
    no type), by path in the project. ``{}`` without the file, or when it cannot be read."""
    from .transcribe import CALLOUTS_CSV, CalloutsFile
    path = os.path.join(project or "", CALLOUTS_CSV)
    if not project or not os.path.isfile(path):
        return {}
    try:
        f = CalloutsFile(path)
    except (OSError, ValueError):
        return {}
    out = {}
    for row in f.rows:
        text = " ".join(f.get(row, "text").split())
        rel = _rel(f, row)
        if not rel or not text or f.get(row, "classification").lower() not in ("speech", ""):
            continue
        try:
            ms = max(0, int(float(f.get(row, "seconds").replace(",", ".")) * 1000))
        except ValueError:
            ms = 0
        out[rel] = {"text": text, "ms": ms}
    return out


def replaced(project, words=None):
    """``{rel: file}`` of the captioned sounds the user replaced."""
    from .checksums import changed_rels, read_baseline_any
    words = rows(project) if words is None else words
    try:
        base = read_baseline_any(project)
        if not base:                                    # no baseline: nothing is known to be replaced
            return {}
        here = [r for r in words if r in base and os.path.isfile(os.path.join(project, *r.split("/")))]
        return {r: os.path.join(project, *r.split("/")) for r in changed_rels(project, here, base)}
    except Exception:                                   # noqa: BLE001 - as with no baseline
        return {}


def _old(project, words, edits):
    """The replaced sounds of *edits* whose words are the old recording's."""
    keys = {rel: caption_words.key_of(project, wav) for rel, wav in edits.items()}
    stale = caption_words.stale(project, {keys[r]: w for r, w in edits.items()})
    return {r for r in edits if keys[r] in stale}


def refusal(project):
    """Why the project has no captions to put on a machine, or ``""``."""
    return "" if rows(project) else NO_WORDS


def word_list(project):
    """The app's list of the callouts' words, the ones that need a look first: ``[{"rel", "text", "sec", "why"}]``.
    *why* is ``"old"`` for a replaced sound with the words of the old recording, which gets no caption, else ``""``."""
    words = rows(project)
    old = _old(project, words, replaced(project, words))
    out = [{"rel": r, "text": w["text"], "sec": round(w["ms"] / 1000.0, 1), "why": "old" if r in old else ""}
           for r, w in words.items()]
    return sorted(out, key=lambda r: (r["why"] != "old", r["rel"].lower()))


def save_words(project, rel, text):
    """Give the sound at *rel* the words *text* in ``callouts.csv`` and mark them checked. ``False`` when the sound has
    no row there."""
    from .transcribe import CALLOUTS_CSV, CalloutsFile
    f = CalloutsFile(os.path.join(project, CALLOUTS_CSV))
    hits = [r for r in f.rows if _rel(f, r) == rel]
    if not hits:
        return False
    for row in hits:
        row[f.key("text")] = " ".join(str(text or "").split())
    f.save()
    path = os.path.join(project, *rel.split("/"))
    if os.path.isfile(path):
        caption_words.mark(project, [path])
    return True


# ---- the machine -------------------------------------------------------------------------------------------------
def impossible(ms, text):
    """Whether *text* is more than anyone can say in *ms*: a transcriber making words up over a noise or a short shout
    (327 letters for one second on a King Kong LE 1.00 card). Real callouts stay well under 20 letters a second."""
    return len(text) > 40 + ms * 0.04


def _wav_ms(path):
    from .transcribe import _wav_seconds
    return int((_wav_seconds(path) or 0) * 1000)


def cfg_text(rows):
    """``captions.cfg`` for *rows* (:func:`collect`), with the times of the words that have them (PAD-2565,
    Stern's ``timed``). When the times would not all fit, none go in: every caption matters more than words one by one."""
    text = _cfg_lines(rows, True)
    return text if text.count("\n") == min(len(rows), LINES_MAX) else _cfg_lines(rows, False)


def _cfg_lines(rows, times):
    out, size = [], 0
    for key in sorted(rows)[:LINES_MAX]:
        ms, words, at = (tuple(rows[key]) + ([],))[:3]
        if not times or len(at) != len(words.split(" ")):
            at = []
        line = "%s\t%s\t%s\n" % (key, ",".join(str(int(n)) for n in [ms] + list(at)), words)
        size += len(line.encode("utf-8"))
        if size > BYTES_MAX:
            break
        out.append(line)
    return "".join(out)


def collect(project, at=None, files=None):
    """``(lines, left_out)`` for a build. *lines* is ``{path: (ms, words)}`` by the end of the game's own path (*at*:
    rel -> that path, for a project that keeps it another way); *left_out* the replaced sounds with words of the old
    recording. *files*, a dict, gets the sound of each line."""
    words = rows(project)
    edits = replaced(project, words)
    old = _old(project, words, edits)
    out, clash = {}, set()
    for rel, w in sorted(words.items()):
        text = "" if rel in old else clean(w["text"])
        if not text:
            continue
        ms = (_wav_ms(edits[rel]) or w["ms"]) if rel in edits else w["ms"]
        if impossible(ms, text):
            continue
        key = (at(rel) if at else rel).replace("\\", "/").strip("/").lower()
        if key in out and out[key][1] != text:
            clash.add(key)                              # two recordings the game's path cannot tell apart
        if key not in out:
            out[key] = (ms, text)
            if files is not None:
                files[key] = edits.get(rel) or os.path.join(project, *rel.split("/"))
    return {k: v for k, v in out.items() if k and k not in clash}, sorted(old)


def timed(rows, wavs, log, progress=None, cancel=None, now=False):
    """*rows* (:func:`collect`) with when each word is said: ``(ms, words, times)``, the times ``[]`` where they are not
    known. Never fails a build: without the word timer the captions show whole, and a line says so (PAD-2565).
    *now*: only the times that are kept already, for the interface's own thread."""
    from . import word_times as WT
    keys = [k for k in rows if wavs.get(k)]
    items = [(wavs[k], rows[k][1]) for k in keys]
    if now:
        return dict(rows, **{k: rows[k][:2] + (WT.known(*it) or [],) for k, it in zip(keys, items)})
    try:
        new = sum(1 for it in dict.fromkeys(items) if WT.known(*it) is None)
        if new:
            size = WT.download_size()
            log("Captions: finding when each word is said in %s callout%s%s. They are kept for the next Write."
                % ("{:,}".format(new), "" if new == 1 else "s",
                   ", after a download of %d MB" % round(size / 1e6) if size else ""), "info")
        got = WT.time_all(items, progress=progress, cancel=cancel, log=log)
    except WT.Cancelled:
        return rows
    except Exception as e:                              # noqa: BLE001 - never fails a build
        log("Captions: each comes up whole, not word by word, because the words could not be timed: %s" % e, "warning")
        return rows
    out = dict(rows)
    for k, t in zip(keys, got):
        out[k] = rows[k][:2] + (t,)
    return out


def on(title_cfg):
    """Whether a title.cfg (a dict) asks for captions."""
    w = str((title_cfg or {}).get("captions") or "").split()
    return bool(w) and w[0].lower() in ("on", "yes")


def on_folder(mode_dir):
    """:func:`on` for the title.cfg in *mode_dir*."""
    try:
        with open(os.path.join(mode_dir, "title.cfg"), encoding="utf-8", errors="replace") as f:
            got = [ln.split("=", 1) for ln in f if "=" in ln and not ln.lstrip().startswith("#")]
    except OSError:
        return False
    return on({k.strip(): v.strip() for k, v in got})


def drop(mode_dir):
    """Take ``captions.cfg`` out of *mode_dir*; whether there was one."""
    try:
        os.remove(os.path.join(mode_dir, CFG_NAME))
        return True
    except OSError:
        return False


def sync(project, mode_dir, title_cfg, log=None, at=None, times=True, progress=None, cancel=None):
    """Make *mode_dir*'s ``captions.cfg`` match its title.cfg (*title_cfg*, a dict) and *project*'s words: the callouts'
    words when it asks for captions, no file when it does not. *project* "" (none is open, or it is another title's):
    the words of the last build stay. *times*: with when each word is said (PAD-2578), for a game that shows them one by
    one. Returns how many callouts have a caption."""
    log = log or (lambda *a, **k: None)
    path = os.path.join(mode_dir, CFG_NAME)
    if not on(title_cfg):
        if drop(mode_dir):
            log("Captions: off for this game now; its words were taken out of the mode folder.", "info")
        return 0
    if not project:
        if not os.path.isfile(path):
            log("Captions: left out. Open this game's project and build again, so the app can read its callouts' words.",
                "warning")
            return 0
        with open(path, encoding="utf-8") as f:
            return sum(1 for _ in f)
    files = {}
    lines, old = collect(project, at, files)
    if not lines:
        drop(mode_dir)
        log("Captions: left out of this build. " + NO_WORDS, "warning")
        return 0
    if times:
        from . import runtime
        lines = timed(lines, files, log, progress, cancel, now=runtime._on_ui_thread())
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(cfg_text(lines))
    log("Captions: %d callouts have their words." % min(len(lines), LINES_MAX), "info")
    if old:
        log("Captions: %d replaced sound%s left out, as the words are the old recording's. Transcribe again, or check "
            "the words under Play options." % (len(old), " is" if len(old) == 1 else "s are"), "warning")
    return min(len(lines), LINES_MAX)
