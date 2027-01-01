"""PAD-1786: a game played on the machine, played again on the emulator.

David, 2026-12-01: "I should be able to replay logs in the emulator from a game that was running on the machine".
The mode runtime on the card records every switch edge of each game (its input trace, MODE_SDK.md "The input
trace"); Grab logs on the Network tab brings that back with the machine's settings (nv.tar), its mode log and the
record of the card PAD wrote. This reads such a zip:

* :func:`read_logs` - the games in it (when, how long, the scores), the card it ran, the mode files, the settings;
* :func:`build_recording` - one game as a recording folder in runrec.py's form (run.json, nvram/, switches.log),
  which the rig's replayrun.sh boots on a rig of its own and hands swreplay.py ``--machine`` - or, for a game
  played on a Spike 3 machine (PAD-1804, :func:`platform_of`), tools/spike3_emu/s3replay.sh and s3replay.py;
* :func:`divergence` - where the replay's mode log and scores part from the machine's.

PAD-1805: a Jersey Jack machine's zip too. Its mode runtime (jjp_trace.c) writes the same trace lines to
/jjpe/temp/pad_input_trace.log, with a [swmap] line naming where each switch sits in the board's input frame; its
mode log is jjpmodes.log; its settings perm.tar. :func:`build_jjp_recording` writes the recording
tools/jjp_emu/jjpreplayrun.sh plays on the JJP rig.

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
#: PAD-1813: the flight recorder's two files, oldest first (core/flight_record.py reads them)
FLIGHT_NAMES = ("dump/pad_flight.1", "dump/pad_flight")
HISTORY_FILE = re.compile(r"^\d{10}-\d{3}\.(part|rec|crash|cut)$")
MODE_LOG = "dump/mode.log"
BUILD = "usr/local/codeselect/build.json"
PADMODE = "padmode.txt"
SETTINGS_TAR = "nv.tar"
#: PAD-1805: the same on a Jersey Jack machine (machine_care.grab_logs)
JJP_TRACE_NAMES = ("jjpe/temp/pad_input_trace.log.1", "jjpe/temp/pad_input_trace.log")
JJP_MODE_LOG = "jjpe/temp/jjpmodes.log"
JJP_BUILD = "jjpe/gen1/padmodes/build.json"
JJP_SETTINGS_TAR = "perm.tar"
#: PAD-1808: the runtime's copy of the NVRAM chip: 65536 chip bytes, then a bit per byte saying it is known
NVRAM_COPY = "dump/pad_nvram"
CHIP_SIZE = 65536

#: a game's start. Stern's runtime counts switches from 1; the other makers' (PAD-1806, PAD-2376) from 0, and those
#: say whose game it is and which runtime wrote it
START = re.compile(r"^\[trace\] (\d+) ms game (\d+) start at (-?\d+) - (\S+) (\S+), switches (\d+)\.\.(\d+)"
                   r"(?:, (spooky|ap|bof|dp|pb) (\w+))?")
#: a Spooky runtime's own mode line, in the game's trace on its clock (PAD-1806)
MODE_LINE = re.compile(r"^\[mode\] (\d+) ms (.*)$")
#: Spooky: what the runtime puts on the USB stick at a game's end, in pad_logs/ (PAD-1806)
SPOOKY_DIR = "pad_logs"
SPOOKY_TRACES = ("pad_input_trace.1", "pad_input_trace")
SPOOKY_MODE_LOGS = ("pad_modes.log", "padunity.log", "padmodes.log", "padvm.log")
#: the stick's settings/<name> and where it lives under the game's /game
SPOOKY_SETTINGS = {"config": "code/config", "audits": "audits", "game_settings": "game_settings",
                   "user": "@user",   # @user: a Godot game's user:// files, by its folder name (GDToons/...)
                   "game": ""}        # a P-ROC game's own files, by their path under /game (RickAndMorty/config/...)
#: PAD-2376: the makers whose games PAD's modes record on the machine's own disk, for Grab logs to fetch. *settings*:
#: the settings folders the recorder copies as a game begins (pad_game_settings/), under the names the rig's
#: replayrig.sh hands them over by; *tar*: Grab logs' own copy, for a zip without those.
LOGGED_MAKERS = {
    "ap": dict(name="American Pinball", settings=("local_config",), tar="local_config.tar"),
    "bof": dict(name="Barrels of Fun", settings=("app_userdata",), tar="app_userdata.tar"),
    # The Big Lebowski's settings are its database, Alice's Adventures in Wonderland's its eeprom folder. Alice's games
    # leave the machine on a USB stick (PAD-2543: Grab logs has no way in there), laid out as Spooky's are.
    "dp": dict(name="Dutch Pinball", settings=("database", "eeprom"), tar="database.tar"),
    "pb": dict(name="Pinball Brothers", settings=("nvram",), tar="nvram.tar"),
}
GAME_SETTINGS = "pad_game_settings/"
#: the most settings a replay takes from a stick
SPOOKY_SETTINGS_MAX = 64 << 20
OVER = re.compile(r"^\[trace\] (\d+) ms game (\d+) over(.*?) scores ([\d ]+)\s*$")
BALL = re.compile(r"^\[trace\] (\d+) ms ball_end (\d+) player (-?\d+) scores ([\d ]+)\s*$")
EDGE = re.compile(r"^\[sw\] (\d+) ms ")
#: the score as it changes, only in the trace of a replay made for a video (PAD-2469)
SCORE = re.compile(r"^\[score\] (\d+) ms player (\d+) (\d+)\s*$")
#: the P-ROC runtime seeds the game's random at its start (PAD-1806); a replay seeds it the same
SEED = re.compile(r"^\[rand\] \d+ ms seed (\d+)\s*$")
#: PAD-1804: where each switch comes in on the machine, board and bit - only Spike 3's runtime writes it
SWMAP = "[swmap] "
LOGLINE = re.compile(r"^\s*(\d+) \[([^\]]*)\] (.*)$")
#: a jjpmodes.log line: its clock is the trace's (CLOCK_MONOTONIC), in seconds
JJP_LOGLINE = re.compile(r"^\[jjpmodes (\d+)\.(\d{3})\] (.*)$")
#: a JJP trace's map of the input frame: idx=frame_byte.bit_mask[i].name
SWMAP_LINE = re.compile(r"^\[swmap\] \d+ ms (.*)$")
#: how long after a game's end its mode log is still its own
AFTER_MS = 5000
#: PAD-1829: all a JJP mode runtime from before v1.700.0 logs when it has no modes; from v1.700.0 (PAD-1816) the line
#: goes on "; logging the game's events only" and the game's events follow
OLD_NO_MODES = "no modes to run"
#: PAD-1829: what the Emulate JJP tab says about a game played on such a runtime
OLD_RUNTIME_NOTE = ("This game was played with a PAD mode stick from before v1.700.0. With no modes, that version "
                    "logs nothing about the game, so the replay can compare only the scores. Write the mode stick "
                    "again and the machine logs the game's events too.")


class ReplayError(Exception):
    """Why it cannot be done, in words for the user."""


class Game(collections.namedtuple("Game", "index title version started start_ms end_ms scores balls edges "
                                          "complete lines runtime source maker",
                                  defaults=("trace", "stern"))):
    """One game of a machine's input trace. *lines*: the trace's own lines of it, the lead before its start
    included; *scores*: each player's, at its end (or at the last ball's end when the trace stops first);
    *runtime*: which of PAD's runtimes of the other makers wrote it (unity, godot, proc, vm), '' for Stern;
    *maker*: whose game it is ("spooky", "ap", ...; PAD-2376), "stern" when the line doesn't say; *source*: ``"flight"`` when
    its lines were made from the flight record (PAD-1813), else ``"trace"``."""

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


#: PAD-2490: a start's lead is at most this old (the runtimes write 15 s of it). More is the rest of a game whose start is
#: gone: its file was emptied while it ran.
LEAD_MAX_MS = 20000
#: PAD-2490: a switch this far before the last one is the game program started again: its clock runs from 0
CLOCK_BACK_MS = 5000


def games_in(text, first_index=0):
    """The games of one trace file's text, in order."""
    out, cur, over = [], None, None

    def close(end_ms, scores, complete):
        out.append(cur["game"]._replace(end_ms=end_ms, scores=scores, complete=complete, lines=cur["lines"],
                                        balls=cur["balls"], edges=cur["edges"]))

    lead = []
    for raw in text.splitlines():
        line = raw.rstrip()
        mm = START.match(line)
        if mm:
            if cur:
                close(cur["last"], cur["scores"], False)
            ms = int(mm.group(1))
            lead = [ln for ln in lead if ms - LEAD_MAX_MS <= int(EDGE.match(ln).group(1)) <= ms]
            g = Game(first_index + len(out), mm.group(4), mm.group(5), int(mm.group(3)), ms, ms, (0, 0, 0, 0),
                     0, 0, False, [], mm.group(9) or "", maker=mm.group(8) or "stern")
            # PAD-2763: a game that ended within this one's lead: its presses are not this one's (swreplay.early_lead)
            before = ["[before] %d ms the game before ended" % over] if over and ms - LEAD_MAX_MS <= over <= ms else []
            over = None
            cur = dict(game=g, lines=before + list(lead) + [line], last=ms, scores=(0, 0, 0, 0), balls=0,
                       edges=len(lead), live=False)
            lead = []
            continue
        if cur is None:
            if EDGE.match(line):                 # a lead the start line comes after (the runtime writes it after)
                lead.append(line)
            continue
        m_edge = EDGE.match(line)
        at = int(m_edge.group(1)) if m_edge else None
        # the lead is written after the start line, so until a switch of the game itself comes, an earlier time is lead
        if at is not None and at < cur["last"] - CLOCK_BACK_MS and (
                cur["live"] or at < cur["game"].start_ms - LEAD_MAX_MS):
            close(cur["last"], cur["scores"], False)      # the power went: this is the next game's lead
            cur, lead = None, [line]
            continue
        cur["lines"].append(line)
        if m_edge:
            cur["live"] = cur["live"] or at >= cur["game"].start_ms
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
            cur["last"] = over = int(mo.group(1))
            close(int(mo.group(1)), tuple(int(x) for x in mo.group(4).split()[:4]), True)
            cur = None
    if cur:
        close(cur["last"], cur["scores"], False)
    return out


Logs = collections.namedtuple("Logs", "path games build padmode settings mode_log machine_title chip flight "
                              "maker", defaults=(None, "stern"))
#: a Spooky machine's logs (PAD-1806): *settings* is {path under /game: bytes}, from the stick's settings/
SpookyLogs = collections.namedtuple("SpookyLogs",
                                    "path games build padmode settings mode_log machine_title chip flight "
                                    "maker info")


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


def _logged_files(z, names, maker):
    """A Grab logs zip of one of LOGGED_MAKERS as the files a Spooky stick has (:func:`_spooky_files`), or None when
    the machine's modes recorded nothing (PAD-2376)."""
    base = next((n[:-len(t)] for t in reversed(SPOOKY_TRACES) for n in sorted(names)
                 if n == t or n.endswith("/" + t)), None)
    if base is None:
        return None
    out = {t: z.read(base + t) for t in SPOOKY_TRACES if base + t in names}
    for n in sorted(names):
        if n.rsplit("/", 1)[-1] in SPOOKY_MODE_LOGS:
            out.setdefault(n.rsplit("/", 1)[-1], z.read(n))
    spec, total = LOGGED_MAKERS[maker], 0
    # as the game began, else as the logs were taken
    for n in sorted(names):
        if n.startswith(base + GAME_SETTINGS) and not n.endswith("/") and ".." not in n.split("/"):
            total += z.getinfo(n).file_size
            if total > SPOOKY_SETTINGS_MAX:
                raise ReplayError("That zip is too big to be a machine's logs.")
            out["settings/" + n[len(base + GAME_SETTINGS):]] = z.read(n)
    if not total and spec["tar"] in names:
        with tarfile.open(fileobj=io.BytesIO(z.read(spec["tar"]))) as t:
            for m in t.getmembers():
                parts = m.name.split("/")
                if m.isfile() and parts[0] in spec["settings"] and ".." not in parts:
                    total += m.size
                    if total > SPOOKY_SETTINGS_MAX:
                        raise ReplayError("That zip is too big to be a machine's logs.")
                    out["settings/" + m.name] = t.extractfile(m).read()
    return out


def _read_spooky(path, files, maker=""):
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
    maker = maker or info.get("maker") or (games[-1].maker if games else "") or "spooky"
    settings = {}
    for rel, data in files.items():
        parts = rel.split("/")
        if maker in LOGGED_MAKERS:
            if len(parts) >= 3 and parts[0] == "settings" and parts[1] in LOGGED_MAKERS[maker]["settings"]:
                settings["/".join(parts[1:])] = data
        elif len(parts) >= 3 and parts[0] == "settings" and parts[1] in SPOOKY_SETTINGS:
            under = SPOOKY_SETTINGS[parts[1]]
            settings["/".join(([under] if under else []) + parts[2:])] = data
    mode_log = next((text(n) for n in SPOOKY_MODE_LOGS if n in files), "")
    title = info.get("title", "")
    return SpookyLogs(path, games, None, "", settings or None, mode_log, SPOOKY_PORT_KEYS.get(title, title),
                      None, None, maker, info)


def is_spooky(logs):
    return isinstance(logs, SpookyLogs)


def jjp_mode_log(text):
    """jjpmodes.log in mode.log's form (``ms [jjpmodes] text``), so :func:`mode_log_part` reads either."""
    out = []
    for line in text.splitlines():
        mm = JJP_LOGLINE.match(line.rstrip())
        if mm:
            out.append("%d [jjpmodes] %s" % (int(mm.group(1)) * 1000 + int(mm.group(2)), mm.group(3)))
    return "\n".join(out) + ("\n" if out else "")


def swmap_of(game):
    """``{idx: (frame_byte, bit_mask, inverted, name)}`` of a JJP game's [swmap] line ({} on Spike 2)."""
    for line in game.lines:
        mm = SWMAP_LINE.match(line)
        if mm:
            out = {}
            for part in mm.group(1).split(","):
                m2 = re.match(r"^(\d+)=(\d+)\.(\d+)(i?)\.(.*)$", part)
                if m2:
                    out[int(m2.group(1))] = (int(m2.group(2)), int(m2.group(3)), bool(m2.group(4)), m2.group(5))
            return out
    return {}


def read_logs(path):
    """What a Grab logs zip holds for a replay: :class:`Logs`. A Spooky machine's logs (the pad_logs folder PAD's
    runtime puts on a USB stick, or a zip of it; PAD-1806): :class:`SpookyLogs`."""
    files = _spooky_files(path)
    if files is not None:
        return _read_spooky(path, files)
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            # PAD-1805: a Jersey Jack machine's logs keep the game's own logs under jjpe/
            jjp = any(n.startswith("jjpe/") for n in names)
            # PAD-2157: a Pinball Brothers machine's logs keep its game folder's nvram and its log disk's files
            pb = not jjp and ("nvram.tar" in names or any(n.startswith("mnt/log/") for n in names))
            # PAD-2157: a Barrels of Fun machine's logs keep its game's user folder (app_userdata.tar)
            bof = not jjp and not pb and "app_userdata.tar" in names
            # PAD-2157: a Spooky machine's logs keep its settings from /game (game.tar); its games are in the
            # pad_logs PAD's modes put on the USB stick (read above when the zip has them)
            spooky = not jjp and not pb and not bof and "game.tar" in names
            # PAD-2157: an American Pinball machine's logs keep its settings folder (local_config.tar)
            ap = not jjp and not pb and not bof and not spooky and "local_config.tar" in names
            # PAD-2157: a Dutch Pinball machine's logs keep its settings folder (database.tar)
            dp = not jjp and not pb and not bof and not spooky and not ap and "database.tar" in names
            # PAD-2383: a Chicago Gaming machine's logs have no settings (they are in a chip); its report names it
            cgc = "report.txt" in names and b"maker cgc" in z.read("report.txt")

            maker = "ap" if ap else "bof" if bof else "dp" if dp else "pb" if pb else ""
            files = _logged_files(z, names, maker) if maker else None        # PAD-2376
            if files is not None:
                return _read_spooky(path, files, maker)

            def text(name):
                return z.read(name).decode("utf-8", "replace") if name in names else ""
            games = []
            for name in JJP_TRACE_NAMES if jjp else TRACE_NAMES:
                games += games_in(text(name), len(games))
            build_name = JJP_BUILD if jjp else BUILD
            try:
                build = json.loads(text(build_name)) if build_name in names else None
            except ValueError:
                build = None
            settings = None
            if "pad-machine-settings.json" in names and (JJP_SETTINGS_TAR if jjp else SETTINGS_TAR) in names:
                try:
                    settings = json.loads(text("pad-machine-settings.json"))
                except ValueError:
                    settings = None
            # PAD-1788: mode.log rotates at 4 MB into .1 to .3; the port line and older games can be there
            mode_log = (jjp_mode_log(text(JJP_MODE_LOG)) if jjp
                        else "".join(text(MODE_LOG + part) for part in (".3", ".2", ".1", "")))
            padmode = text(PADMODE)
            chip = chip_image(z.read(NVRAM_COPY)) if NVRAM_COPY in names else None
            flight_blobs = [z.read(n) for n in FLIGHT_NAMES if n in names]
            # PAD-1792: Grab logs packs the game history (PAD-1790) too; its files carry every game since
            flight_blobs += [z.read(n) for n in sorted(names) if n.startswith("dump/pad_history/")
                             and HISTORY_FILE.match(n[len("dump/pad_history/"):])]
    except (OSError, zipfile.BadZipFile):
        raise ReplayError("That is not a logs zip (Grab logs on the Network tab makes one) or the pad_logs folder "
                          "PAD puts on the USB stick of a Spooky machine or an Alice's Adventures in Wonderland.") from None
    build = build if isinstance(build, dict) else None
    flight = None
    if jjp:
        title = str((build or {}).get("title") or "")
    else:
        mm = re.search(r"\[pad\] port \S+: (\S+) (\S+),", mode_log)
        title, version = (mm.group(1), mm.group(2)) if mm else ("", "")
        games, flight = _with_flight_games(games, flight_blobs, title, version)
    return Logs(path, games, build, padmode, settings if isinstance(settings, dict) else None, mode_log, title,
                chip, flight=flight, maker=("jjp" if jjp else "pb" if pb else "bof" if bof else "spooky" if spooky else "ap" if ap
                     else "dp" if dp else "cgc" if cgc else "stern"))


def _with_flight_games(trace_games, blobs, title, version):
    """PAD-1813: the games of the flight record (every switch on the bus, named by the runtime's switch map), and the
    trace's for any game the record does not hold (rotated out, or a runtime that did not map the switches), in the
    order they were played: ``(games, info)``. *info*: None without a flight record, else how many games the record
    marks and how many it could map, for :func:`why_no_games`."""
    if not blobs:
        return trace_games, None
    from . import flight_record as FR
    try:
        sessions = FR.read_files(blobs)
    except FR.FormatError:
        return trace_games, dict(marked=0, mapped=0)
    flight_games = []
    marked = 0
    for s in sessions:
        marked += sum(1 for e in s.events if e.kind == FR.MARK and e.node == FR.MARK_GAME_START)
        flight_games += [g._replace(source="flight") for g in games_in(FR.trace_text(s, title, version))]
    seen = {g.started for g in flight_games}
    by_start = {g.started: g for g in trace_games}
    flight_games = [_with_start_state(g, by_start.get(g.started)) for g in flight_games]
    games = sorted(flight_games + [g for g in trace_games if g.started not in seen], key=lambda g: g.started)
    return [g._replace(index=i) for i, g in enumerate(games)], dict(marked=marked, mapped=len(flight_games))


#: PAD-1824: what a game's trace says of how the machine stood as it began - the random picks' seed and carry-over,
#: the saved progress store, whose each player's was. replayplan.py hands them to the rig.
START_STATE = re.compile(r"^\[(rand|picks|saved|owner)\] ")


def _with_start_state(flight_game, trace_game):
    """PAD-1824: a game rebuilt from the flight record, with the start state of the same game's trace (the record
    holds the picks' seed alone, by a mark): the trace's [rand], [picks], [saved] and [owner] lines in place of its
    own [picks] lines, after its start and [swstate] lines."""
    if trace_game is None:
        return flight_game
    state = [ln for ln in trace_game.lines if START_STATE.match(ln)]
    if not state:
        return flight_game
    lines = [ln for ln in flight_game.lines if not START_STATE.match(ln)]
    at = next((i + 1 for i, ln in enumerate(lines) if ln.startswith("[swstate] ")),
              next((i + 1 for i, ln in enumerate(lines) if START.match(ln)), 0))
    return flight_game._replace(lines=lines[:at] + state + lines[at:])


def has_start_state(game):
    """PAD-1824: the game's trace carries its seed (a mode runtime that records its random picks and saved progress)"""
    return any(ln.startswith("[picks] ") for ln in (game.lines if game else ()))


def chip_image(raw):
    """The NVRAM chip as the rig's file holds it (65536 bytes; 0xff where the machine's game never read or wrote a
    byte) from the runtime's copy, or None when *raw* is not one or holds nothing."""
    if len(raw) != CHIP_SIZE + CHIP_SIZE // 8:
        return None
    known = raw[CHIP_SIZE:]
    if not any(known):
        return None
    return bytes(raw[i] if known[i >> 3] >> (i & 7) & 1 else 0xff for i in range(CHIP_SIZE))


def why_no_games(logs):
    """A sentence for a zip without a game to replay ('' when it has one)."""
    if logs.games:
        return ""
    if is_spooky(logs) and logs.maker in LOGGED_MAKERS:
        return "The machine records its games, but none was played before these logs were taken."
    if is_spooky(logs):
        return ("These logs have no games in them. PAD's modes put a game on the USB stick when it ends, so leave the "
                "stick in the machine until the game is over.")
    if logs.flight and logs.flight["marked"] and not logs.flight["mapped"]:
        return ("The machine's flight record has games, but its modes are older than replays from the record. Put "
                "the modes on the card again, play a game, then grab the logs.")
    if "input trace: every switch edge" in logs.mode_log:
        return "The machine records its games, but none was played before these logs were taken."
    if "input trace: off" in logs.mode_log:
        return "The machine's modes do not record games on this card (the mode log says why)."
    if logs.mode_log:
        return ("The modes on this card are older than the game recorder. Put the modes on the card again, play "
                "a game, then grab the logs.")
    if logs.maker == "spooky":
        return ("These logs have no games in them. A Spooky game's games are recorded by PAD's modes on the "
                "machine's USB stick, and no stick was in when the logs were taken. Open the pad_logs folder "
                "on the stick instead.")
    if logs.maker in LOGGED_MAKERS:
        return ("These logs have no games in them. On %s machines PAD's modes record the games, and this one "
                "has no modes, or modes from before they did. Put the modes on the machine again, play a game, then grab "
                "the logs." % LOGGED_MAKERS[logs.maker]["name"])
    if logs.maker == "cgc":
        return ("These logs have no games in them. Chicago Gaming games don't record the games played where "
                "PAD can read them, so there is no game to replay.")
    if logs.maker == "jjp":
        return ("These logs have no games in them. The machine needs PAD's modes installed to record its games "
                "(the Modes tab's USB stick puts them on).")
    return "These logs have no games in them. The machine needs PAD's modes on its card to record its games."


def platform_of(game):
    """``"spike3"`` for a game played on a Spike 3 machine, else ``"spike2"``. Spike 3's runtime writes a
    ``[swmap]`` line at each game's start (its rig sets switches by board and bit, so the trace says where each one
    comes in); Spike 2's never does."""
    return "spike3" if any(line.startswith(SWMAP) for line in game.lines) else "spike2"


def _norm_version(v):
    return re.sub(r"[^0-9a-z]+", "_", str(v).lower()).strip("_")


#: PAD-2376: the names a title's updates go by, by its mode port's name (their files' names squashed to letters and
#: digits); a title not listed goes by its port's name
UPDATE_NAMES = {"galactic_tank_force": ("tank", "galactictank"), "legends_of_valhalla": ("lov", "valhalla"),
                "oktoberfest": ("okto",), "labyrinth": ("lab",), "big_lebowski": ("tbl", "lebowski"),
                "aaiw": ("alice",)}


#: Pinball Brothers' update files: Alien's and ABBA's are ``pbap`` and the version's digits (``pbap412.upd``), Queen's
#: ``pbq0210G.upd`` is 2.1G, Predator's names the game
PB_UPDATE_NAMES = {"alien": r"(?:pbap|alien\D*)", "abba": r"(?:pbap|abba\D*)", "queen": r"(?:pbq|queen\D*)",
                   "predator": r"predator\D*"}


def _is_pb_update(game, name):
    """Whether *name* is the update that put *game*'s version on a Pinball Brothers machine."""
    m = re.match(r"([0-9.]+)([a-z]?)$", str(game.version).lower())
    if game.title not in PB_UPDATE_NAMES or not m:
        return False
    digits = r"[_.]?".join(re.sub(r"[^0-9]", "", m.group(1)))
    return bool(re.search(PB_UPDATE_NAMES[game.title] + "0*" + digits + r"(?:[_.]?0)*" + m.group(2) +
                          r"(?=$|[^0-9a-z_.])", os.path.splitext(name.lower())[0]))


def logged_update_candidates(game, also=()):
    """The updates among *also* that are *game*'s title and version, for one of LOGGED_MAKERS (PAD-2376). Barrels of
    Fun's name no version (``dune.fun``): the title's is offered, one that names the version first."""
    def squash(s):
        return re.sub(r"[^0-9a-z]+", "", str(s).lower())
    want_v = squash(game.version)
    names = {squash(game.title)} | set(UPDATE_NAMES.get(game.title, ()))
    sure, maybe = [], []
    # one file named two ways ("D:/x/y.upd", "D:/x\\y.upd") is one update
    one = {}
    for p in also:
        if p and os.path.exists(p):
            one.setdefault(os.path.normcase(os.path.normpath(str(p))), p)
    for p in one.values():
        if game.maker == "pb":
            if _is_pb_update(game, os.path.basename(str(p))):
                sure.append(p)
            continue
        base = squash(os.path.basename(str(p)))
        if not any(base.startswith(n) for n in names):
            continue
        if want_v and want_v in base:
            sure.append(p)
        elif game.maker == "bof" and not re.search(r"20\d{6}", base):
            maybe.append(p)
    return sure + maybe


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
    if game.maker in LOGGED_MAKERS:
        return logged_update_candidates(game, also)
    if game.runtime:
        return spooky_update_candidates(game, also)
    want_t, want_v = game.title.lower(), _norm_version(game.version)
    seen, out = set(), []
    srcs = [r.get("source") for r in (logs.build or {}).get("images") or () if isinstance(r, dict)]
    for p in list(srcs) + list(also):
        key = os.path.normcase(os.path.normpath(str(p))) if p else None
        if not p or key in seen:        # the same image named two ways ("D:/x/y.raw", "D:/x\y.raw") is one card
            continue
        seen.add(key)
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


def old_jjp_runtime(mode_log, game):
    """PAD-1829: True when *game* was played on a JJP mode runtime from before v1.700.0 with no modes, which logs
    nothing about the game. *mode_log*: the machine's, in :func:`jjp_mode_log`'s form. Read off the boot the game
    was played in, whose "no modes to run" line stops there on such a runtime. The input trace logs each game's
    start, so that boot's clock covers it; failing that, the last boot that started before it."""
    if game.runtime:
        return False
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
        cur.append((ms, mm.group(3).strip()))
    boots.append(cur)
    lo = game.start_ms                           # the boot whose clock covers the start, as mode_log_part's
    boot = (next((b for b in reversed(boots) if b and b[0][0] <= lo <= b[-1][0] + 60000), None)
            or next((b for b in reversed(boots) if b and b[0][0] <= lo), []))
    return any(text == OLD_NO_MODES for _ms, text in boot)


def _sha1_tree(files):
    h = hashlib.sha1()
    for name in sorted(files):
        h.update(name.encode())
        h.update(files[name])
    return h.hexdigest()


def game_seed(game):
    """The seed *game*'s random draws were made from (its trace's ``[rand]`` line), or None: a P-ROC runtime's
    (PAD-1806) or, from PAD-1825, a Spike 2 runtime's."""
    return next((int(m.group(1)) for m in map(SEED.match, game.lines) if m), None)


def with_held_switches(lines):
    """*lines* with every switch that was closed as the game started in its [swstate] line. A game recorded on the
    emulator names none (its Start button and ball trough are on no bus the recorder reads), and a replay without Start
    held never leaves attract. A switch whose first change after that line is an opening was closed before it."""
    at = next((i for i, ln in enumerate(lines) if ln.startswith("[swstate] ")), None)
    m = re.match(r"(\[swstate\] (\d+) ms closed)\s*([\d,]*)", lines[at]) if at is not None else None
    if not m:
        return lines
    closed, seen = {int(x) for x in m.group(3).split(",") if x}, set()
    for ln in lines[at + 1:]:
        e = re.match(r"\[sw\] (\d+) ms ([+-])(\d+)h", ln)
        if not e or int(e.group(1)) < int(m.group(2)) or int(e.group(3)) in seen:
            continue
        seen.add(int(e.group(3)))
        if e.group(2) == "-":
            closed.add(int(e.group(3)))
    return lines[:at] + ["%s %s" % (m.group(1), ",".join(str(s) for s in sorted(closed)))] + lines[at + 1:]


def build_recording(logs, game, dest, card_wsl, card_size=None, modes_dir=None):
    """Write *game* of *logs* (:func:`read_logs`) to the folder *dest* as a recording replayrun.sh boots:
    run.json, nvram/nv/<title>/ (the machine's settings, from the zip's nv.tar), nvram/nvram-<title>.bin (its NVRAM
    chip, PAD-1808: the Guided Setup mark), switches.log (the game's trace) and machine_mode.log (the machine's mode log of it). *card_wsl*: the card image, as the rig's distro names it.
    *modes_dir*: a stage of modes to install (pad_mode.so, game.port); a card PAD wrote carries its own.
    run.json's ``platform`` says which rig replays it (:func:`platform_of`): Spike 3's s3replay.sh puts the
    settings in the slot's /data and loads the stage's .so itself, so its env names no PAD_MODE_SO.
    A Spooky game (PAD-1806): *card_wsl* is its update; the settings go to nvram/game/<path under /game>, and
    *modes_dir* is the Try it overlay (spkreplayrun.sh hands it over as SPK_PAD_OVERLAY)."""
    if game.runtime:
        return _build_spooky(logs, game, dest, card_wsl, modes_dir)
    title = game.title
    platform = platform_of(game)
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
        # parity: dispatch, Spike 3 needs its own settings tar
        if platform == "spike3":
            # PAD-1804: the machine's own tar as well - Spike 3's settings files carry modes (setuid, group read,
            # root's) the game reads as "this record is whole"; a copy through Windows loses them and the game boots
            # as a new machine, its first-boot GAME SETUP screen in the way. s3replay.sh unpacks this one as root.
            with open(os.path.join(dest, "nvram", SETTINGS_TAR), "wb") as f:
                f.write(raw)
    if logs.chip:
        # PAD-1808: the machine's chip, so the replay boots past Guided Setup as the machine did
        rel = "nvram-%s.bin" % title
        os.makedirs(os.path.join(dest, "nvram"), exist_ok=True)
        with open(os.path.join(dest, "nvram", rel), "wb") as fh:
            fh.write(logs.chip)
        nvram[rel] = hashlib.sha1(logs.chip).hexdigest()
    with open(os.path.join(dest, "switches.log"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(with_held_switches(game.lines)) + "\n")
    # PAD-1825: the game's random seed (written by the runtime from this change on): replayrun.sh hands it to the
    # rig, whose runtime then makes the machine's draws - the start film, the screen clips, the random awards
    seed = game_seed(game)
    if seed is not None:
        with open(os.path.join(dest, "replay_seed"), "w", encoding="utf-8", newline="\n") as f:
            f.write("%d\n" % seed)
    part = mode_log_part(logs.mode_log, game)
    with open(os.path.join(dest, "machine_mode.log"), "w", encoding="utf-8", newline="\n") as f:
        f.writelines("%8d [%s] %s\n" % e for e in part)
    info = collections.OrderedDict([
        ("version", 1), ("game", title), ("boot", "machine"), ("platform", platform), ("started", game.started),
        ("started_text", game.label()), ("host", None), ("slot", None), ("label", "machine"), ("root", None),
        ("card", dict(path=card_wsl, size=card_size, mtime=None)), ("nvram", nvram), ("logs", []),
        ("env", {"PAD_CARD": card_wsl}),
        ("machine", collections.OrderedDict([
            ("zip", os.path.abspath(logs.path)), ("game", game.index), ("title", title), ("version", game.version),
            ("start_ms", game.start_ms), ("end_ms", game.end_ms), ("scores", list(game.scores)),
            ("complete", game.complete), ("record", game.source), ("settings", bool(nv)), ("chip", bool(logs.chip)), ("padmode", logs.padmode.splitlines())])),
    ])
    if seed is not None:
        info["seed"] = seed
    if modes_dir:
        import shutil
        os.makedirs(os.path.join(dest, "modes"), exist_ok=True)
        names = []
        for n in sorted(os.listdir(modes_dir)):
            if os.path.isfile(os.path.join(modes_dir, n)):
                shutil.copy2(os.path.join(modes_dir, n), os.path.join(dest, "modes", n))
                names.append(n)
        info["modes"] = names
        # parity: dispatch, only Spike 2 loads the mode library
        if platform == "spike2":
            info["env"]["PAD_MODE_SO"] = "/lib/pad_mode.so"
    with open(os.path.join(dest, "run.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=1)
    return dest


# ------------------------------------------------------------------ PAD-1805: Jersey Jack
def jjp_iso_candidates(logs, game, folders=()):
    """The stock game ISOs for *game* in *folders*: ``<Title>-v<version>.iso``, the name the library keeps them
    under; the one the machine's mode card was built from (build.json's source_iso) first."""
    want_t, want_v = game.title.lower(), _norm_version(game.version)
    src = os.path.basename(str((logs.build or {}).get("source_iso") or "")).lower()
    out = []
    for d in folders:
        if not d or not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            low = fn.lower()
            if not low.endswith(".iso") or low.endswith(".modes.iso"):
                continue
            stem = low[:-4]
            t, _sep, v = stem.partition("-v")
            if (t == want_t and (want_v in ("", "_") or _norm_version(v) == want_v)) or (src and low == src):
                p = os.path.join(d, fn)
                if p not in out:
                    out.append(p)
    out.sort(key=lambda p: os.path.basename(p).lower() != src)
    return out


def build_jjp_recording(logs, game, dest, iso_wsl, modes=None):
    """Write *game* of a JJP machine's *logs* to *dest* as the recording jjpreplayrun.sh plays: run.json,
    perm/ (the machine's settings, from the zip's perm.tar), switches.log (the game's trace, its [swmap] in it) and
    machine_mode.log. *iso_wsl*: the stock game ISO as the rig's distro names it; *modes*: ``(runtime, folder)``,
    the mode runtime for that ISO and the title's mode folder, as Linux paths (the recorder is in the runtime:
    the replay records its own trace, for the check)."""
    if not swmap_of(game):
        raise ReplayError("This game's trace has no switch map; it was not recorded on a Jersey Jack machine.")
    perm = {}
    if logs.settings:
        with zipfile.ZipFile(logs.path) as z:
            raw = z.read(JJP_SETTINGS_TAR)
        with tarfile.open(fileobj=io.BytesIO(raw)) as t:
            for m in t.getmembers():
                parts = m.name.split("/")
                if m.isfile() and len(parts) >= 2 and parts[0] == "perm" and ".." not in parts:
                    perm["/".join(parts[1:])] = t.extractfile(m).read()
    os.makedirs(dest, exist_ok=True)
    for rel, data in perm.items():
        p = os.path.join(dest, "perm", *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
    with open(os.path.join(dest, "switches.log"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(game.lines) + "\n")
    part = mode_log_part(logs.mode_log, game)
    with open(os.path.join(dest, "machine_mode.log"), "w", encoding="utf-8", newline="\n") as f:
        f.writelines("%8d [%s] %s\n" % e for e in part)
    info = collections.OrderedDict([
        ("version", 1), ("maker", "jjp"), ("game", game.title), ("boot", "machine"), ("started", game.started),
        ("started_text", game.label()), ("iso", iso_wsl),
        ("modes", list(modes) if modes else None), ("perm", sorted(perm)),
        ("machine", collections.OrderedDict([
            ("zip", os.path.abspath(logs.path)), ("game", game.index), ("title", game.title),
            ("version", game.version), ("start_ms", game.start_ms), ("end_ms", game.end_ms),
            ("scores", list(game.scores)), ("complete", game.complete), ("settings", bool(perm)),
            ("padmode", logs.padmode.splitlines()),
            ("old_runtime", old_jjp_runtime(logs.mode_log, game))])),       # PAD-1829
    ])
    with open(os.path.join(dest, "run.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=1)
    return dest


def _build_spooky(logs, game, dest, update_wsl, modes_dir):
    """*update_wsl*: the update, or a list of what goes on in turn (Dutch Pinball: the disk image, then the zips)."""
    import shutil
    update_wsl, *more = [update_wsl] if isinstance(update_wsl, str) or not update_wsl else update_wsl
    os.makedirs(dest, exist_ok=True)
    nv = dict(logs.settings or {})
    for rel, data in nv.items():
        parts = rel.split("/")
        if ".." in parts or not all(parts):
            continue
        where = "game"
        if game.maker in LOGGED_MAKERS:         # by the settings folder's own name (../<maker>_emu/replayrig.sh)
            where, parts = parts[0], parts[1:]
        elif parts[0] == "@user":         # into the game's home on the rig (spkreplayrun.sh)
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
        ("version", 1), ("game", game.title), ("boot", "machine"), ("maker", game.maker), ("started", game.started),
        ("started_text", game.label()), ("update", update_wsl),
        ("nvram", {"game": _sha1_tree(nv)} if nv else {}),
        ("machine", collections.OrderedDict([
            ("path", os.path.abspath(logs.path)), ("game", game.index), ("title", game.title),
            ("version", game.version), ("runtime", game.runtime), ("start_ms", game.start_ms),
            ("end_ms", game.end_ms), ("scores", list(game.scores)), ("complete", game.complete),
            ("settings", bool(nv))])),
    ])
    if more:
        info["updates"] = more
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
#: the PC's, not the game's. The NVRAM chip's read and write counts are the run's own, and the flight recorder's
#: switch map line is there only where the recorder runs (the machine, not the replay; PAD-1813).
_NOISE = re.compile(r"input trace:|runs? on thread|\bus\b of|first seen|"
                    r"ticks? took|is wrapped|armed|hooked|ready on |start film\b|frames: |NVRAM chip: |"
                    r"flight recorder: |^callout \S+ (played on|never played)|"   # sound timing, not the play (PAD-1806)
                    # PAD-1803, the first replay of a game played on the machine: the network (Insider Connected is
                    # the machine's alone) and the runtime's random clip variants (a draw the machine keeps no record of)
                    r"not sent to Insider Connected|clip variants: |"
                    # PAD-1824: the replay's own word on the seed and saved progress it was handed
                    r"random picks come from the machine's seed|pad_replay_plan|this is a replay of a machine game|"
                    # PAD-1825: the seed line and the draw counts (the PC's frames draw at their own rate)
                    r"random draws: ", re.I)


#: PAD-1804: a game's first mode lines say how the machine stood before it - the last game's score still up or not.
#: The replay boots with the settings grabbed AFTER the game (its score still up), so that part is not compared.
_GAME_BEFORE = re.compile(r"^game: in_game 0 -> 1, player \d+ -> (\d+), player (\d+) score (?:not )?0 -> ")
_NEW_GAME_WHY = re.compile(r"^new game \([^)]*\)")


#: PAD-1803: the roster's tile counts at the game's start are saved progress, the same kind of "before" as the score:
#: the machine's first real game showed KUMONGA and MINILLA, the replay (booted on the settings grabbed after the game)
#: KING CAESAR too. Within this long of the start they are not compared; later counts are the game's and are.
_START_STATE = re.compile(r"^roster: .*'s tile counts ")
_START_MS = 1000

#: Picks the game or a mode makes at random, read from the whole mode log (noise too: the start film's lines are not
#: compared, but its pick is). A runtime from PAD-1825 on records each game's seed and the replay draws from it, so
#: these come out the same. PAD-1824: Mystery Video's award is no random draw - the mode plays its videos in turn
#: from a counter kept in saved progress, which the trace carries since then, as it does the runtime's own picks
#: (clip variants: the [picks] line), so those come out the same too. Where one still differs (an older card: no
#: seed; or a place that drew more often on the
#: PC) the replay cannot follow the machine any further, and the check says so by name instead of calling it a fault.
#: A clip is taken for a random pick only when the two names differ in their number alone (intro4 / intro6,
#: vs_saucer4 / vs_saucer2): another clip altogether is the game going another way, which the compare already says.
_RANDOM_PICKS = (
    (re.compile(r"a mystery award plays (\S+)"), "Mystery Video's award", False),
    (re.compile(r'start film: "([^"]+)" asked for'), "the game's start film", False),
    (re.compile(r'clip variants: "[^"]+" asked for \(\d+ time\(s\)\) - "([^"]+)" plays'), "a clip variant", False),
    (re.compile(r'clip census: "([^"]+)" asked for'), "a screen clip", True),
    (re.compile(r'clip log: the game sets "([^"]+)"'), "a screen clip", True),
    (re.compile(r'backdrop: the game\'s own looped clip "([^"]+)"'), "a screen clip", True),
)
_NUMBERED = re.compile(r"\d+$")


def _norm(text):
    text = _GAME_BEFORE.sub(r"game: in_game 0 -> 1, player \1, player \2 score -> ", text)
    text = _NEW_GAME_WHY.sub("new game", text)
    text = re.sub(r"0x[0-9a-fA-F]+", "0x_", text)
    text = re.sub(r"\b\d+ frame\(s\)", "N frame(s)", text)       # the PC's frame rate, not the game
    return re.sub(r"\b\d{6,}\b", "N", text)       # clocks and addresses; scores and counts stay


def _events(part, start_ms):
    return [((ms - start_ms), "[%s] %s" % (tag, text), "[%s] %s" % (tag, _norm(text)))
            for ms, tag, text in part if not _NOISE.search(text)
            and not (ms - start_ms < _START_MS and _START_STATE.search(text))]


def _picks(a, b):
    """The picks drawn at random, the machine's and the replay's side by side: ``[dict(what, at_ms, machine, replay,
    same)]`` in the machine's order. *a* / *b*: ``[(ms into the game, "[tag] text")]`` of each, every line (noise
    too), the picks of each kind paired in turn."""
    out = []
    for rx, what, numbered in _RANDOM_PICKS:
        ma = [(e[0], m.group(1)) for e in a for m in [rx.search(e[1])] if m]
        rb = [(e[0], m.group(1)) for e in b for m in [rx.search(e[1])] if m]
        for (at, x), (_at, y) in zip(ma, rb):
            if numbered and (x == _NUMBERED.sub("", x) or _NUMBERED.sub("", x) != _NUMBERED.sub("", y)):
                continue                       # not one of a numbered set, or another clip altogether
            out.append(dict(what=what, at_ms=at, machine=x, replay=y, same=x == y))
    out.sort(key=lambda p: p["at_ms"])
    return out


def _random_pick(a, b):
    """The first pick drawn at random that came out differently: ``dict(what, at_ms, machine, replay)``, or None.
    *a* / *b*: as :func:`_picks`."""
    bad = next((p for p in _picks(a, b) if not p["same"]), None)
    return {k: bad[k] for k in ("what", "at_ms", "machine", "replay")} if bad else None


def _all_lines(part, start_ms):
    return [((ms - start_ms), "[%s] %s" % (tag, text)) for ms, tag, text in part]


#: PAD-1846: two lines logged this close together can come out in either order on the two sides (a flipper release
#: and a mode's line in the same tick or two); the same line swapped past another within this long is not a parting
REORDER_MS = 250

#: PAD-1846: the same line this much later (or earlier) on one side is a parting, though its words match. A replay's
#: lines land within ~100 ms of the machine's; the PAD-1824 proof's first real difference was a hud line 3.1 s late
#: (the game's own display held the screen longer), which matching words alone counted as the same and so blamed a
#: flipper release 17 ms apart that the two sides had only logged in the other order.
LATE_MS = 1000


def _compare(a, b):
    """The two lists of :func:`_events` side by side: how many lines each, how many the same, and where they part.

    Lines are matched by their words; then the same line swapped past a neighbour within :data:`REORDER_MS` counts
    as matched, and a matched line more than :data:`LATE_MS` apart counts as where the two part (``late_ms`` in
    ``parted``: how much later the replay logged it, negative when earlier)."""
    sm = difflib.SequenceMatcher(None, [e[2] for e in a], [e[2] for e in b], autojunk=False)
    pairs, only_a, only_b = [], [], []           # (i, j); (i, j where it would be); (j, i where it would be)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            pairs.extend((i1 + k, j1 + k) for k in range(i2 - i1))
        else:
            only_a.extend((i, j1) for i in range(i1, i2))
            only_b.extend((j, i1) for j in range(j1, j2))
    # a line one side logged a moment before a neighbour and the other a moment after: the matcher keeps one of the
    # two in step and leaves the other on each side alone; pair those back up
    used = set()
    for i, _j in list(only_a):
        for j, _i in only_b:
            if j not in used and a[i][2] == b[j][2] and abs(a[i][0] - b[j][0]) <= REORDER_MS:
                used.add(j)
                pairs.append((i, j))
                only_a.remove((i, _j))
                break
    only_b = [x for x in only_b if x[0] not in used]
    out = dict(machine_lines=len(a), replay_lines=len(b), same_lines=len(pairs), parted=None,
               machine=[(t, s) for t, s, _ in a], replay=[(t, s) for t, s, _ in b])
    # every way the two part, each at its time; the first is the parting
    cand = [(a[i][0], i, j, None) for i, j in only_a]
    cand += [(b[j][0], i, j, None) for j, i in only_b]
    cand += [(min(a[i][0], b[j][0]), i, j, b[j][0] - a[i][0]) for i, j in pairs
             if abs(b[j][0] - a[i][0]) > LATE_MS]
    if cand:
        at, i1, j1, late = min(cand, key=lambda c: (c[0], c[1], c[2]))
        if late is None:
            # the lines of each side from there that the other does not have
            ma = [e[1] for k, e in enumerate(a[i1:i1 + 3], i1) if any(k == x[0] for x in only_a)]
            rb = [e[1] for k, e in enumerate(b[j1:j1 + 3], j1) if any(k == x[0] for x in only_b)]
        else:
            ma, rb = [a[i1][1]], [b[j1][1]]
        out["parted"] = dict(at_ms=at, machine=ma, replay=rb, machine_index=i1, replay_index=j1)
        if late is not None:
            out["parted"]["late_ms"] = late
    return out


def _late_words(parted):
    """PAD-1846: what a parting by time says after its sentence: which line came late, and by how much; else ""."""
    late = parted.get("late_ms")
    if late is None:
        return ""
    return " The replay logged \"%s\" %.1f s %s than the machine did." % (
        parted["machine"][0], abs(late) / 1000.0, "later" if late > 0 else "earlier")


#: while a replay plays, a difference newer than this is not called a parting yet: the replay's game logs a line a
#: tick or two after the machine's time, and the copy of its log lags by up to a second (PAD-1807)
LIVE_SETTLE_MS = 1500


def live(machine_part, machine_start_ms, replay_boot, replay_start_ms, upto_ms, settle_ms=LIVE_SETTLE_MS):
    """The two mode logs so far, while a replay plays (PAD-1807): a dict like :func:`divergence`'s, without scores.

    *machine_part*: the machine's mode log of the game (:func:`mode_log_part`), *machine_start_ms* its game's start.
    *replay_boot*: ``[(ms, tag, text)]`` of the replay rig's mode log, this boot's lines; *replay_start_ms*: the
    machine game's start on the rig's clock (its start plus swreplay's ``shift``). *upto_ms*: how far into the game
    the replay is. Both sides are shown up to there; a parting is only said once it is *settle_ms* old."""
    a = [e for e in _events(machine_part, machine_start_ms) if e[0] <= upto_ms]
    b = [e for e in _events([e for e in replay_boot if e[0] >= replay_start_ms], replay_start_ms) if e[0] <= upto_ms]
    out = _compare(a, b)
    p = out["parted"]
    if p and p["at_ms"] > upto_ms - settle_ms:
        out["parted"] = None
    if out["parted"] is None:
        n = out["same_lines"]
        out["text"] = ("So far the two mode logs match, %d line%s." % (n, "" if n == 1 else "s") if n
                       else "Nothing to compare yet.")
    elif not a:
        out["text"] = ("So far only the replay has logged, from %.1f s into the game."
                       % (out["parted"]["at_ms"] / 1000.0))
    elif out["parted"]["machine_index"] >= len(a):
        out["text"] = ("So far the replay has all %d of the machine's lines, and more from %.1f s into the game."
                       % (len(a), out["parted"]["at_ms"] / 1000.0))
    else:
        n = out["parted"]["machine_index"]
        out["text"] = ("The mode logs match for %d line%s, then part %.1f s into the game.%s"
                       % (n, "" if n == 1 else "s", out["parted"]["at_ms"] / 1000.0, _late_words(out["parted"])))
    return out


def divergence(machine_part, machine_game, replay_part, replay_game):
    """Where the replay parted from the machine: a dict the Emulate tab shows.

    *machine_part* / *replay_part*: :func:`mode_log_part` of each; *machine_game* / *replay_game*: each one's
    :class:`Game` (the replay rig records its own trace), *replay_game* None when the replay recorded none."""
    a = _events(machine_part, machine_game.start_ms)
    b = _events(replay_part, replay_game.start_ms) if replay_game else []
    out = _compare(a, b)
    out["scores"] = []
    # PAD-1825: the picks drawn at random, and the seed each game drew them from
    ra = _all_lines(machine_part, machine_game.start_ms)
    rb_ = _all_lines(replay_part, replay_game.start_ms) if replay_game else []
    out["picks"] = _picks(ra, rb_)
    out["random"] = _random_pick(ra, rb_)
    out["seed"] = dict(machine=game_seed(machine_game), replay=game_seed(replay_game) if replay_game else None)
    if out["random"]:
        out["random"]["recorded"] = has_start_state(machine_game)   # PAD-1824: its picks and saved progress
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
    if div.get("machine_old_runtime") and not div["machine_lines"]:
        # PAD-1829: the machine's mode stick is from before v1.700.0 and the title has no modes: say why it is empty
        said.append("The machine's PAD mode stick is from before v1.700.0. With no modes, that version logs nothing "
                    "about the game, so only the scores are compared. Write the mode stick again and the machine "
                    "logs the game's events too.")
    elif not div["machine_lines"] and not div["replay_lines"]:
        # PAD-1816: no game events on either side (no mode runtime on the machine, or an old one on both)
        said.append("Neither mode log has lines from the game, so only the scores are compared.")
    elif not div["replay_lines"] and div["machine_lines"]:
        # PAD-2376: a runtime with none of the modes can log nothing about the game (Pinball Brothers' does)
        said.append("The replay's mode log has no lines from the game, so only the scores are compared.")
    elif div["parted"] is not None and not div["machine_lines"]:
        said.append("The machine's mode log has no lines from the game; the replay's has %d, from %.1f s into it."
                    % (div["replay_lines"], div["parted"]["at_ms"] / 1000.0))
    elif div["parted"] is None:
        said.append("The replay's mode log matches the machine's, all %d lines." % div["machine_lines"])
    elif div["parted"]["machine_index"] >= div["machine_lines"]:
        said.append("The replay's mode log has all %d of the machine's lines, then %d more from %.1f s into the game."
                    % (div["machine_lines"], div["replay_lines"] - div["same_lines"], div["parted"]["at_ms"] / 1000.0))
    else:
        said.append("The mode logs match for %d of the machine's %d lines, then part %.1f s into the game.%s" % (
            div["parted"]["machine_index"], div["machine_lines"], div["parted"]["at_ms"] / 1000.0,
            _late_words(div["parted"])))
    if div["parted"] is not None and div["machine_lines"] and div["replay_lines"]:
        said.append("In all, %d of the machine's lines are in the replay." % div["same_lines"])
    pick = div.get("random")
    seed = div.get("seed") or {}
    seeded = seed.get("machine") is not None and seed.get("machine") == seed.get("replay")
    if pick:
        if pick["what"] == "Mystery Video's award":         # PAD-1824: saved progress, not a draw
            said.append("At %.1f s %s came out differently: %s on the machine, %s on the replay. %s" % (
                pick["at_ms"] / 1000.0, pick["what"], pick["machine"], pick["replay"],
                "The machine's trace carried its random picks and saved progress, so the game had already gone "
                "another way before it." if pick.get("recorded") else
                "The machine's mode runtime is older than the one that records its random picks and saved progress "
                "for a replay, so from there the two games differ."))
        else:
            if pick["what"] == "a clip variant":        # PAD-1824: the runtime's own picks, from the [picks] line
                why = ("The replay used the machine's picks, but one of them asked for clips more often before "
                       "this one." if pick.get("recorded") else
                       "The machine's card is too old to record its clip picks, so the replay could not use them.")
            else:
                why = ("The replay used the machine's seed, but one of them drew more random numbers before this "
                       "pick." if seeded else
                       "The machine's card is too old to record its random seed, so the replay could not use it."
                       if seed.get("machine") is None else
                       "The replay did not use the machine's seed.")
            said.append("At %.1f s %s was drawn at random: %s on the machine, %s on the replay. %s From there "
                        "the two games differ." % (pick["at_ms"] / 1000.0, pick["what"], pick["machine"],
                                                   pick["replay"], why))
    elif seeded and div.get("picks"):
        n = len(div["picks"])
        said.append("The replay used the machine's seed, so %s drawn at random came out the same%s." % (
            "the 1 pick" if n == 1 else "all %d picks" % n,
            " (%s)" % ", ".join("%s %s" % (p["what"], p["machine"]) for p in div["picks"][:3])))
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
