"""PAD-1786: a game played on the machine, played again on the emulator.

David, 2026-12-01: "I should be able to replay logs in the emulator from a game that was running on the machine".
The mode runtime on the card records every switch edge of each game (its input trace, MODE_SDK.md "The input
trace"); Grab logs on the Network tab brings that back with the machine's settings (nv.tar), its mode log and the
record of the card PAD wrote. This reads such a zip:

* :func:`read_logs` - the games in it (when, how long, the scores), the card it ran, the mode files, the settings;
* :func:`build_recording` - one game as a recording folder in runrec.py's form (run.json, nvram/, switches.log),
  which the rig's replayrun.sh boots on a rig of its own and hands swreplay.py ``--machine``;
* :func:`divergence` - where the replay's mode log and scores part from the machine's.

The machine's own random numbers are not in the trace: a replay feeds the same switches at the same game times, and
where the game picks something at random the two part. The divergence check says where and how far they went the same.
"""
import collections
import difflib
import hashlib
import io
import json
import os
import re
import tarfile
import time
import zipfile

#: the two trace files, oldest first (the runtime moves the full one to .1)
TRACE_NAMES = ("dump/pad_input_trace.1", "dump/pad_input_trace")
MODE_LOG = "dump/mode.log"
BUILD = "usr/local/codeselect/build.json"
PADMODE = "padmode.txt"
SETTINGS_TAR = "nv.tar"

#: a game's start. Stern's runtime counts switches from 1; Spooky's (PAD-1806) from 0 and says which runtime wrote it
START = re.compile(r"^\[trace\] (\d+) ms game (\d+) start at (-?\d+) - (\S+) (\S+), switches (\d+)\.\.(\d+)"
                   r"(?:, spooky (\w+))?")
#: a Spooky runtime's own mode line, in the game's trace on its clock (PAD-1806)
MODE_LINE = re.compile(r"^\[mode\] (\d+) ms (.*)$")
#: Spooky: what the runtime puts on the USB stick at a game's end, in pad_logs/ (PAD-1806)
SPOOKY_DIR = "pad_logs"
SPOOKY_TRACES = ("pad_input_trace.1", "pad_input_trace")
SPOOKY_MODE_LOGS = ("pad_modes.log", "padunity.log", "padmodes.log")
#: the stick's settings/<name> and where it lives under the game's /game
SPOOKY_SETTINGS = {"config": "code/config", "audits": "audits", "game_settings": "game_settings",
                   "user": "@user",   # @user: a Godot game's user:// files, by its folder name (GDToons/...)
                   "game": ""}        # a P-ROC game's own files, by their path under /game (RickAndMorty/config/...)
#: the most settings a replay takes from a stick
SPOOKY_SETTINGS_MAX = 64 << 20
OVER = re.compile(r"^\[trace\] (\d+) ms game (\d+) over(.*?) scores ([\d ]+)\s*$")
BALL = re.compile(r"^\[trace\] (\d+) ms ball_end (\d+) player (-?\d+) scores ([\d ]+)\s*$")
EDGE = re.compile(r"^\[sw\] (\d+) ms ")
#: the P-ROC runtime seeds the game's random at its start (PAD-1806); a replay seeds it the same
SEED = re.compile(r"^\[rand\] \d+ ms seed (\d+)\s*$")
LOGLINE = re.compile(r"^\s*(\d+) \[([^\]]*)\] (.*)$")
#: how long after a game's end its mode log is still its own
AFTER_MS = 5000


class ReplayError(Exception):
    """Why it cannot be done, in words for the user."""


class Game(collections.namedtuple("Game", "index title version started start_ms end_ms scores balls edges "
                                          "complete lines runtime")):
    """One game of a machine's input trace. *lines*: the trace's own lines of it, the lead before its start
    included; *scores*: each player's, at its end (or at the last ball's end when the trace stops first);
    *runtime*: the Spooky runtime that wrote it (unity, godot, proc), '' for Stern."""

    @property
    def seconds(self):
        return max(0, (self.end_ms - self.start_ms) // 1000)

    @property
    def players(self):
        return max(1, sum(1 for s in self.scores if s))

    def label(self):
        when = time.strftime("%d %b %H:%M", time.localtime(self.started)) if self.started > 0 else "time not known"
        length = "%d min %02d s" % divmod(self.seconds, 60)
        scores = ", ".join("{:,}".format(s) for s in self.scores[:self.players])
        return "%s, %s, %d player%s, %s%s" % (when, length, self.players, "" if self.players == 1 else "s",
                                               scores, "" if self.complete else " (cut short)")


def games_in(text, first_index=0):
    """The games of one trace file's text, in order."""
    out, cur = [], None

    def close(end_ms, scores, complete):
        out.append(cur["game"]._replace(end_ms=end_ms, scores=scores, complete=complete, lines=cur["lines"],
                                        balls=cur["balls"], edges=cur["edges"]))

    lead = collections.deque()
    for raw in text.splitlines():
        line = raw.rstrip()
        mm = START.match(line)
        if mm:
            if cur:
                close(cur["last"], cur["scores"], False)
            ms = int(mm.group(1))
            g = Game(first_index + len(out), mm.group(4), mm.group(5), int(mm.group(3)), ms, ms, (0, 0, 0, 0),
                     0, 0, False, [], mm.group(8) or "")
            cur = dict(game=g, lines=list(lead) + [line], last=ms, scores=(0, 0, 0, 0), balls=0,
                       edges=len(lead))
            lead.clear()
            continue
        if cur is None:
            if EDGE.match(line):                 # a lead the start line comes after (the runtime writes it after)
                lead.append(line)
            continue
        cur["lines"].append(line)
        m_edge = EDGE.match(line)
        if m_edge:
            cur["edges"] += 1
            cur["last"] = max(cur["last"], int(m_edge.group(1)))
            continue
        mb = BALL.match(line)
        if mb:
            cur["balls"] += 1
            cur["last"] = max(cur["last"], int(mb.group(1)))
            cur["scores"] = tuple(int(x) for x in mb.group(4).split()[:4])
            continue
        mo = OVER.match(line)
        if mo:
            cur["last"] = int(mo.group(1))
            close(int(mo.group(1)), tuple(int(x) for x in mo.group(4).split()[:4]), True)
            cur = None
    if cur:
        close(cur["last"], cur["scores"], False)
    return out


Logs = collections.namedtuple("Logs", "path games build padmode settings mode_log machine_title")
#: a Spooky machine's logs (PAD-1806): *settings* is {path under /game: bytes}, from the stick's settings/
SpookyLogs = collections.namedtuple("SpookyLogs", "path games build padmode settings mode_log machine_title info")


def _spooky_files(path):
    """{name under pad_logs/: bytes} of a Spooky stick's pad_logs (the folder, any file in it, the stick, or a zip
    of any of those), or None when *path* is none of them."""
    out, total = {}, 0
    if os.path.isfile(path) and not zipfile.is_zipfile(path):
        path = os.path.dirname(path)
    if os.path.isdir(path):
        if os.path.isdir(os.path.join(path, SPOOKY_DIR)):
            path = os.path.join(path, SPOOKY_DIR)
        if not any(os.path.isfile(os.path.join(path, n)) for n in SPOOKY_TRACES + ("info.txt",)):
            return None
        for top, _dirs, files in os.walk(path):
            for n in files:
                full = os.path.join(top, n)
                rel = os.path.relpath(full, path).replace(os.sep, "/")
                total += os.path.getsize(full)
                if total > SPOOKY_SETTINGS_MAX:
                    raise ReplayError("That folder is too big to be the logs PAD puts on a USB stick.")
                with open(full, "rb") as f:
                    out[rel] = f.read()
        return out
    try:
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            base = None
            for n in names:
                parts = n.split("/")
                if parts[-1] in SPOOKY_TRACES + ("info.txt",) and (len(parts) == 1 or parts[-2] == SPOOKY_DIR):
                    base = "/".join(parts[:-1])
                    break
            if base is None:
                return None
            pre = base + "/" if base else ""
            for n in names:
                if n.startswith(pre) and ".." not in n.split("/"):
                    total += z.getinfo(n).file_size
                    if total > SPOOKY_SETTINGS_MAX:
                        raise ReplayError("That zip is too big to be the logs PAD puts on a USB stick.")
                    out[n[len(pre):]] = z.read(n)
    except (OSError, zipfile.BadZipFile):
        return None
    return out


def _read_spooky(path, files):
    def text(name):
        return files[name].decode("utf-8", "replace") if name in files else ""
    games = []
    for name in SPOOKY_TRACES:
        games += games_in(text(name), len(games))
    # the P-ROC and Unity runtimes name the title as its port does (rick_and_morty); a replay needs the rig's key
    games = [g._replace(title=SPOOKY_PORT_KEYS.get(g.title, g.title)) for g in games]
    info = {}
    for line in text("info.txt").splitlines():
        k, _, v = line.partition(" ")
        if k:
            info[k] = v.strip()
    settings = {}
    for rel, data in files.items():
        parts = rel.split("/")
        if len(parts) >= 3 and parts[0] == "settings" and parts[1] in SPOOKY_SETTINGS:
            under = SPOOKY_SETTINGS[parts[1]]
            settings["/".join(([under] if under else []) + parts[2:])] = data
    mode_log = next((text(n) for n in SPOOKY_MODE_LOGS if n in files), "")
    title = info.get("title", "")
    return SpookyLogs(path, games, None, "", settings or None, mode_log, SPOOKY_PORT_KEYS.get(title, title), info)


def is_spooky(logs):
    return isinstance(logs, SpookyLogs)


def read_logs(path):
    """What a Grab logs zip holds for a replay: :class:`Logs`. A Spooky machine's logs (the pad_logs folder PAD's
    runtime puts on a USB stick, or a zip of it; PAD-1806): :class:`SpookyLogs`."""
    files = _spooky_files(path)
    if files is not None:
        return _read_spooky(path, files)
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())

            def text(name):
                return z.read(name).decode("utf-8", "replace") if name in names else ""
            games = []
            for name in TRACE_NAMES:
                games += games_in(text(name), len(games))
            try:
                build = json.loads(text(BUILD)) if BUILD in names else None
            except ValueError:
                build = None
            settings = None
            if "pad-machine-settings.json" in names and SETTINGS_TAR in names:
                try:
                    settings = json.loads(text("pad-machine-settings.json"))
                except ValueError:
                    settings = None
            mode_log = text(MODE_LOG)
            padmode = text(PADMODE)
    except (OSError, zipfile.BadZipFile):
        raise ReplayError("That is not a logs zip (Grab logs on the Network tab makes one) or the pad_logs folder "
                          "PAD puts on a Spooky machine's USB stick.") from None
    mm = re.search(r"\[pad\] port \S+: (\S+) (\S+),", mode_log)
    return Logs(path, games, build if isinstance(build, dict) else None, padmode,
                settings if isinstance(settings, dict) else None, mode_log, mm.group(1) if mm else "")


def why_no_games(logs):
    """A sentence for a zip without a game to replay ('' when it has one)."""
    if logs.games:
        return ""
    if is_spooky(logs):
        return ("These logs have no games in them. PAD's modes put a game on the USB stick when it ends, so leave the "
                "stick in the machine until the game is over.")
    if "input trace: every switch edge" in logs.mode_log:
        return "The machine records its games, but none was played before these logs were taken."
    if "input trace: off" in logs.mode_log:
        return "The machine's modes do not record games on this card (the mode log says why)."
    if logs.mode_log:
        return ("The modes on this card are older than the game recorder. Put the modes on the card again, play "
                "a game, then grab the logs.")
    return "These logs have no games in them. The machine needs PAD's modes on its card to record its games."


def _norm_version(v):
    return re.sub(r"[^0-9a-z]+", "_", str(v).lower()).strip("_")


def spooky_update_candidates(game, also=()):
    """Spooky updates among *also* that are this game's title and version (PAD-1806): the file's name holds the
    version's digits, and the title's rig key or one of its names (``2025.10.08.looney``, ``code_H78.pkg``)."""
    want_v = re.sub(r"[^0-9]+", "", str(game.version))
    names = {game.title.lower()} | {n.lower() for n in SPOOKY_TITLE_NAMES.get(game.title, ())}
    out, seen = [], set()
    for p in also:
        if not p or p in seen or not os.path.isfile(p):
            continue
        seen.add(p)
        base = os.path.basename(str(p)).lower()
        flat = re.sub(r"[^0-9a-z]+", "_", base)
        if any(n in flat for n in names) and (not want_v or want_v in re.sub(r"[^0-9]+", "", base)):
            out.append(p)
    return out


#: a port report's game name (tools/spooky_emu/modes/ports) -> the rig's key for the title (spktitles.py)
SPOOKY_PORT_KEYS = {"legends_of_tera": "looney", "halloween_78": "h78", "ultraman": "um", "evil_dead": "ed",
                    "texas_chainsaw": "tcm", "beetlejuice": "bj", "scooby_doo": "scooby", "rick_and_morty": "rm",
                    "alice_cooper": "ac"}

#: the names a Spooky title's updates go by, beside its rig key (spktitles.py)
SPOOKY_TITLE_NAMES = {"looney": ("looney", "legends_of_tera", "lt"), "h78": ("h78", "halloween"),
                      "um": ("um", "ultraman"), "ed": ("ed", "evil_dead"), "tcm": ("tcm", "chainsaw"),
                      "bj": ("bj", "beetlejuice"), "scooby": ("scooby",), "rm": ("rm", "rick"),
                      "ac": ("ac", "alice", "acnc")}


def card_candidates(logs, game, also=()):
    """Card images that are this game's title and version: the ones PAD wrote on the machine's card (build.json's
    sources), then *also* (the library's), that exist here. A Spooky game's: its updates (spooky_update_candidates)."""
    if game.runtime:
        return spooky_update_candidates(game, also)
    want_t, want_v = game.title.lower(), _norm_version(game.version)
    seen, out = set(), []
    srcs = [r.get("source") for r in (logs.build or {}).get("images") or () if isinstance(r, dict)]
    for p in list(srcs) + list(also):
        if not p or p in seen:
            continue
        seen.add(p)
        base = os.path.basename(str(p)).lower()
        if base.startswith(want_t) and want_v in _norm_version(base) and os.path.isfile(p):
            out.append(p)
    return out


def mode_log_part(mode_log, game, after_ms=AFTER_MS):
    """``[(ms, tag, text)]`` of the mode log in the game's time: the lines of the latest boot whose clock covers
    the game's start, from the start to *after_ms* past its end. A Spooky game's are in its own trace (PAD-1806)."""
    if game.runtime:
        out = []
        for line in game.lines:
            mm = MODE_LINE.match(line)
            if mm:
                out.append((int(mm.group(1)), "pad", mm.group(2)))
        return out
    boots, cur, last = [], [], -1
    for line in mode_log.splitlines():
        mm = LOGLINE.match(line)
        if not mm:
            continue
        ms = int(mm.group(1))
        if ms < last:                            # the clock went back: a new boot
            boots.append(cur)
            cur = []
        last = ms
        cur.append((ms, mm.group(2), mm.group(3)))
    boots.append(cur)
    lo, hi = game.start_ms, game.end_ms + after_ms
    for boot in reversed(boots):
        if boot and boot[0][0] <= lo <= boot[-1][0] + 60000:
            return [e for e in boot if lo <= e[0] <= hi]
    return []


def _sha1_tree(files):
    h = hashlib.sha1()
    for name in sorted(files):
        h.update(name.encode())
        h.update(files[name])
    return h.hexdigest()


def build_recording(logs, game, dest, card_wsl, card_size=None, modes_dir=None):
    """Write *game* of *logs* (:func:`read_logs`) to the folder *dest* as a recording replayrun.sh boots:
    run.json, nvram/nv/<title>/ (the machine's settings, from the zip's nv.tar), switches.log (the game's trace)
    and machine_mode.log (the machine's mode log of it). *card_wsl*: the card image, as the rig's distro names it.
    *modes_dir*: a stage of modes to install (pad_mode.so, game.port); a card PAD wrote carries its own.
    A Spooky game (PAD-1806): *card_wsl* is its update; the settings go to nvram/game/<path under /game>, and
    *modes_dir* is the Try it overlay (spkreplayrun.sh hands it over as SPK_PAD_OVERLAY)."""
    if game.runtime:
        return _build_spooky(logs, game, dest, card_wsl, modes_dir)
    title = game.title
    nv = {}
    if logs.settings:
        with zipfile.ZipFile(logs.path) as z:
            raw = z.read(SETTINGS_TAR)
        with tarfile.open(fileobj=io.BytesIO(raw)) as t:
            for m in t.getmembers():
                parts = m.name.split("/")
                if m.isfile() and len(parts) >= 3 and parts[0] == "nv" and parts[1] == title and ".." not in parts:
                    nv["/".join(parts[2:])] = t.extractfile(m).read()
    os.makedirs(dest, exist_ok=True)
    nvram = {}
    if nv:
        for rel, data in nv.items():
            p = os.path.join(dest, "nvram", "nv", title, *rel.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(data)
        nvram["nv/" + title] = _sha1_tree(nv)
    with open(os.path.join(dest, "switches.log"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(game.lines) + "\n")
    part = mode_log_part(logs.mode_log, game)
    with open(os.path.join(dest, "machine_mode.log"), "w", encoding="utf-8", newline="\n") as f:
        f.writelines("%8d [%s] %s\n" % e for e in part)
    info = collections.OrderedDict([
        ("version", 1), ("game", title), ("boot", "machine"), ("started", game.started),
        ("started_text", game.label()), ("host", None), ("slot", None), ("label", "machine"), ("root", None),
        ("card", dict(path=card_wsl, size=card_size, mtime=None)), ("nvram", nvram), ("logs", []),
        ("env", {"PAD_CARD": card_wsl}),
        ("machine", collections.OrderedDict([
            ("zip", os.path.abspath(logs.path)), ("game", game.index), ("title", title), ("version", game.version),
            ("start_ms", game.start_ms), ("end_ms", game.end_ms), ("scores", list(game.scores)),
            ("complete", game.complete), ("settings", bool(nv)), ("padmode", logs.padmode.splitlines())])),
    ])
    if modes_dir:
        import shutil
        os.makedirs(os.path.join(dest, "modes"), exist_ok=True)
        names = []
        for n in sorted(os.listdir(modes_dir)):
            if os.path.isfile(os.path.join(modes_dir, n)):
                shutil.copy2(os.path.join(modes_dir, n), os.path.join(dest, "modes", n))
                names.append(n)
        info["modes"] = names
        info["env"]["PAD_MODE_SO"] = "/lib/pad_mode.so"
    with open(os.path.join(dest, "run.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=1)
    return dest


def _build_spooky(logs, game, dest, update_wsl, modes_dir):
    import shutil
    os.makedirs(dest, exist_ok=True)
    nv = dict(logs.settings or {})
    for rel, data in nv.items():
        parts = rel.split("/")
        if ".." in parts or not all(parts):
            continue
        where = "game"
        if parts[0] == "@user":         # into the game's home on the rig (spkreplayrun.sh)
            where, parts = "user", parts[1:]
            if not parts:
                continue
        p = os.path.join(dest, "nvram", where, *parts)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
    with open(os.path.join(dest, "switches.log"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(game.lines) + "\n")
    with open(os.path.join(dest, "machine_mode.log"), "w", encoding="utf-8", newline="\n") as f:
        f.writelines("%8d [%s] %s\n" % e for e in mode_log_part(logs.mode_log, game))
    info = collections.OrderedDict([
        ("version", 1), ("game", game.title), ("boot", "machine"), ("maker", "spooky"), ("started", game.started),
        ("started_text", game.label()), ("update", update_wsl),
        ("nvram", {"game": _sha1_tree(nv)} if nv else {}),
        ("machine", collections.OrderedDict([
            ("path", os.path.abspath(logs.path)), ("game", game.index), ("title", game.title),
            ("version", game.version), ("runtime", game.runtime), ("start_ms", game.start_ms),
            ("end_ms", game.end_ms), ("scores", list(game.scores)), ("complete", game.complete),
            ("settings", bool(nv))])),
    ])
    if modes_dir and os.path.isdir(modes_dir):
        shutil.copytree(modes_dir, os.path.join(dest, "pad"), dirs_exist_ok=True)
        info["modes"] = sorted(os.listdir(modes_dir))
        # the P-ROC games draw their random awards from Python's random: the runtime seeds it with the
        # record's number, so they come out as on the machine
        seed = next((m.group(1) for m in map(SEED.match, game.lines) if m), None)
        if seed is not None and os.path.isdir(os.path.join(dest, "pad", "modes")):
            with open(os.path.join(dest, "pad", "modes", "replay_seed"), "w", encoding="utf-8", newline="\n") as f:
                f.write(seed + "\n")
            info["seed"] = int(seed)
    with open(os.path.join(dest, "run.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=1)
    return dest


# ------------------------------------------------------------------ the divergence check
#: mode log lines that say how the run is, not what the game did: never compared. The start film is one the game
#: picks at random (PAD-1786's first full replay: intro4 on the machine, intro6 on the rig), and the frame rate is
#: the PC's, not the game's.
_NOISE = re.compile(r"input trace:|runs? on thread|\bus\b of|first seen|"
                    r"ticks? took|is wrapped|armed|hooked|ready on |start film:|frames: |"
                    r"^callout \S+ (played on|never played)", re.I)   # sound timing, not the play (PAD-1806)


def _norm(text):
    text = re.sub(r"0x[0-9a-fA-F]+", "0x_", text)
    return re.sub(r"\b\d{6,}\b", "N", text)       # clocks and addresses; scores and counts stay


def _events(part, start_ms):
    return [((ms - start_ms), "[%s] %s" % (tag, text), "[%s] %s" % (tag, _norm(text)))
            for ms, tag, text in part if not _NOISE.search(text)]


def divergence(machine_part, machine_game, replay_part, replay_game):
    """Where the replay parted from the machine: a dict the Emulate tab shows.

    *machine_part* / *replay_part*: :func:`mode_log_part` of each; *machine_game* / *replay_game*: each one's
    :class:`Game` (the replay rig records its own trace), *replay_game* None when the replay recorded none."""
    a = _events(machine_part, machine_game.start_ms)
    b = _events(replay_part, replay_game.start_ms) if replay_game else []
    sm = difflib.SequenceMatcher(None, [e[2] for e in a], [e[2] for e in b], autojunk=False)
    same = sum(blk.size for blk in sm.get_matching_blocks())
    first = next((op for op in sm.get_opcodes() if op[0] != "equal"), None)
    out = dict(machine_lines=len(a), replay_lines=len(b), same_lines=same, parted=None, scores=[],
               machine=[(t, s) for t, s, _ in a], replay=[(t, s) for t, s, _ in b])
    if first:
        _tag, i1, i2, j1, j2 = first
        at = a[i1][0] if i1 < len(a) else b[j1][0] if j1 < len(b) else 0
        out["parted"] = dict(at_ms=at, machine=[e[1] for e in a[i1:min(i2, i1 + 3)]],
                             replay=[e[1] for e in b[j1:min(j2, j1 + 3)]], machine_index=i1, replay_index=j1)
    # the scores at each ball's end, side by side, then at the game's end. The rig can log one ball end more than
    # the machine (its last ball's end and game over come apart): that is said, and the game over still compared.
    def steps(game):
        lines = game.lines if game else []
        return ([ln for ln in lines if BALL.match(ln)], [ln for ln in lines if OVER.match(ln)][-1:])
    (ma, mo), (rb, ro) = steps(machine_game), steps(replay_game)
    for k in range(min(len(ma), len(rb))):
        sa, sb = _scores_of(ma[k]), _scores_of(rb[k])
        out["scores"].append(dict(step=k + 1, what="ball %d" % (k + 1), machine=sa, replay=sb, same=sa == sb))
    out["balls"] = dict(machine=len(ma), replay=len(rb))
    if mo or ro:
        sa, sb = (_scores_of(mo[0]) if mo else None), (_scores_of(ro[0]) if ro else None)
        out["scores"].append(dict(step=len(out["scores"]) + 1, what="game over", machine=sa, replay=sb,
                                  same=sa == sb))
    return out


def _scores_of(line):
    mm = BALL.match(line) or OVER.match(line)
    return [int(x) for x in mm.group(4).split()[:4]] if mm else None


def summary(div):
    """The check in a few plain sentences."""
    said = []
    if div["parted"] is None:
        said.append("The replay's mode log matches the machine's, all %d lines." % div["machine_lines"])
    elif div["parted"]["machine_index"] >= div["machine_lines"]:
        said.append("The replay's mode log has all %d of the machine's lines, then %d more from %.1f s into the game."
                    % (div["machine_lines"], div["replay_lines"] - div["same_lines"], div["parted"]["at_ms"] / 1000.0))
    else:
        said.append("The mode logs match for %d of the machine's %d lines, then part %.1f s into the game." % (
            div["parted"]["machine_index"], div["machine_lines"], div["parted"]["at_ms"] / 1000.0))
    bad = next((s for s in div["scores"] if not s["same"]), None)
    if div["scores"] and bad is None:
        said.append("The scores match at every ball's end.")
    elif bad:
        said.append("The scores first differ at %s: machine %s, replay %s." % (
            bad["what"], _fmt(bad["machine"]), _fmt(bad["replay"])))
    balls = div.get("balls") or {}
    if balls and balls["machine"] != balls["replay"]:
        said.append("The machine logged %d ball ends, the replay %d." % (balls["machine"], balls["replay"]))
    return " ".join(said)


def _fmt(scores):
    if not scores:
        return "none"
    shown = [s for s in scores if s] or scores[:1]
    return " / ".join("{:,}".format(s) for s in shown)
