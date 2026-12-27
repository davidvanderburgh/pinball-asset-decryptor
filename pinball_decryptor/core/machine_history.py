"""The machine's own game history, collected to the PC (PAD-1790).

David: "(we should think about how to handle this when PAD is not running on the computer)".  So the machine is
the recorder, not the PC: pad-rec.so (PAD-1787's flight recorder, ``resources/remote/pad-rec.c``) writes one file a
game into ``/dump/pad_history`` on the card, within a budget (64 MB, an eighth of the partition at most) and above a
free-space floor, oldest games first out and crash games last.  A file is named ``<unix>-<nnn>.<ending>`` and reads
on its own (core/flight_record.py), so nothing on the card can tear in a power cut: a file the power cut short is
renamed ``.cut`` at the next start and still reads.

This side copies what is new to ``machine_history/<machine>/`` beside the app's settings, by itself whenever the
app finds a machine of My machines on the network (the settings backups' pass, PAD-1588) and when the owner presses
Collect now in Machine care.  Files that grew (the game being played now) are fetched from where the copy ends.
The PC keeps its own cap (:data:`CAP_DEFAULT_MB` a machine): once a file is collected the machine may drop it, the
PC still holds it.  ``index.json`` beside the files is one line a file (:func:`.flight_record.summary`), so
Machine care lists the games without reading them again.

Recording can be turned off (a file ``off`` in the history folder: the recorder writes nothing more, crash records
go on) and the history wiped, on the machine and on the PC, from Machine care and from the service menu's Game
history row.

PAD-2490: a machine of another maker keeps its games in one text file, the input trace. core/trace_history.py reads what
is new in it and makes the same files of it, one a game, so all of this holds for those machines too.
"""
import json
import io
import os
import tarfile
import threading
import time

from . import config, flight_record, machine_backups, trace_history
from .atomic_file import write_json_atomic

AUTO_KEY = "machine_history_auto"
CAP_KEY = "machine_history_cap_mb"
CAP_DEFAULT_MB = 256
CAP_MIN_MB, CAP_MAX_MB = 16, 4096
INDEX = "index.json"
STATE = "state.json"
#: what core/play_stats.py counted in each game, beside the index (PAD-2341)
PLAY_STATS = "play_stats.json"
#: PAD-2341: the names given to its players on this computer
PLAYERS = "players.json"
#: what the games added up to whose recordings went when the copy was full (:func:`play_stats.keep_past`)
PAST = "play_past.json"
REMOTE = flight_record.HISTORY_DIR
NAME = flight_record.HISTORY_NAME
#: the files a pass fetches in one tar (a long command line is cut short by nothing on the card, but keep it sane)
TAR_BATCH = 40
TAR_BYTES = 32 << 20

#: what the machine holds: the recorder there or not, recording off, its budget, its clock, then ``size name`` a file
LOOK = ('d=%s; [ -f /usr/local/bin/pad-rec.so ] && echo REC; echo "NOW $(date +%%s)"; '
        '[ -d $d ] || exit 0; echo DIR; [ -e $d/off ] && echo OFF; [ -f $d/budget ] && echo "BUDGET $(cat $d/budget)"; '
        'grep -E "^history" /run/pad-rec.now 2>/dev/null; '
        'cd $d && for f in [0-9]*-[0-9]*.*; do [ -f "$f" ] && echo "$(wc -c < "$f") $f"; done; true' % REMOTE)

_locks, _locks_lock = {}, threading.Lock()


class HistoryError(Exception):
    pass


def root():
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "machine_history")


def folder(mid):
    return os.path.join(root(), mid)


def auto_on(settings):
    return bool((settings or {}).get(AUTO_KEY, True))


def cap_of(settings):
    try:
        n = int((settings or {}).get(CAP_KEY, CAP_DEFAULT_MB))
    except (TypeError, ValueError):
        n = CAP_DEFAULT_MB
    return max(CAP_MIN_MB, min(CAP_MAX_MB, n))


def _lock_of(mid):
    with _locks_lock:
        return _locks.setdefault(mid, threading.Lock())


def _json(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def state(mid):
    return _json(os.path.join(folder(mid), STATE))


def _note(mid, **fields):
    os.makedirs(folder(mid), exist_ok=True)
    st = state(mid)
    st.update(fields)
    write_json_atomic(os.path.join(folder(mid), STATE), st)


def id_of(machine):
    """The folder name of a connected machine (its host key, as the settings backups name it)."""
    from . import pad_ssh_key
    hk = getattr(machine, "identity", None)
    if not hk:
        try:
            hk = pad_ssh_key.host_key(machine.host, machine.port)
        except Exception:                           # noqa: BLE001 - a machine without a stored key: its address
            hk = None
    return machine_backups.machine_id(hk, _address(machine))


def _address(machine):
    port = int(getattr(machine, "port", 22) or 22)
    host = getattr(machine, "host", "") or ""
    return host if port == 22 else "%s:%d" % (host, port)


def id_for_address(address):
    """The folder of the machine at *address*, without logging in: My machines' record, else the address."""
    for m in machine_backups.known():
        if m["address"] == address:
            return m["id"]
    return machine_backups.machine_id(None, address)


# ------------------------------------------------------------------ the machine
def parse_look(text):
    """:data:`LOOK`'s answer: ``{'recorder', 'folder', 'off', 'budget_kb', 'now', 'state', 'files': {name: size}}``."""
    out = {"recorder": False, "folder": False, "off": False, "budget_kb": None, "now": None, "state": "",
           "skipped": 0, "files": {}}
    for line in (text or "").splitlines():
        line = line.strip()
        if line == "REC":
            out["recorder"] = True
        elif line == "DIR":
            out["folder"] = True
        elif line == "OFF":
            out["off"] = True
        elif line.startswith("NOW "):
            out["now"] = _int(line[4:])
        elif line.startswith("BUDGET "):
            out["budget_kb"] = _int(line[7:])
        elif line.startswith("history_skipped"):
            out["skipped"] = _int(line.split()[-1]) or 0
        elif line.startswith("history "):
            out["state"] = line[8:].strip()
        else:
            parts = line.split(None, 1)
            if len(parts) == 2 and parts[0].isdigit() and NAME.match(parts[1]):
                out["files"][parts[1]] = int(parts[0])
    return out


def _int(s):
    try:
        return int(str(s).strip())
    except ValueError:
        return None


def look(machine):
    from . import machine_care
    if trace_history.has(machine_kind(machine)):        # parity: dispatch, each maker's own recorder
        return trace_history.look(machine, machine_kind(machine))
    return parse_look(machine_care._sh(machine, LOOK, 30))


def _flush(machine):
    from . import machine_care
    try:
        machine_care._sh(machine, machine_care.FLIGHT_FLUSH, 20)
    except Exception:                               # noqa: BLE001 - an older card: what is written is collected
        pass


def _batches(names, sizes):
    """*names* in runs of at most :data:`TAR_BATCH` files and :data:`TAR_BYTES` bytes (a read stops at 64 MB)."""
    run, total = [], 0
    for n in names:
        size = (sizes or {}).get(n, 0)
        if run and (len(run) >= TAR_BATCH or total + size > TAR_BYTES):
            yield run
            run, total = [], 0
        run.append(n)
        total += size
    if run:
        yield run


def _fetch_whole(machine, names, sizes=None):
    """``{name: bytes}`` of whole files, a tar at a time."""
    from . import machine_screen
    got = {}
    for part in _batches(names, sizes):
        raw = machine_screen._bytes_of(machine, "cd %s && tar cf - %s 2>/dev/null" % (REMOTE, " ".join(part)), 300)
        try:
            with tarfile.open(fileobj=io.BytesIO(raw)) as t:
                for m in t.getmembers():
                    if m.isfile() and m.name in part:
                        got[m.name] = t.extractfile(m).read()
        except tarfile.TarError:
            continue                                # a file renamed under the tar: the next pass takes it
    return got


def _fetch_tail(machine, name, offset):
    from . import machine_screen
    return machine_screen._bytes_of(machine, "tail -c +%d %s/%s 2>/dev/null" % (offset + 1, REMOTE, name), 300)


# ------------------------------------------------------------------ the PC's copy
def _local(mid):
    """``{stem: (name, size)}`` of the files the PC holds."""
    out = {}
    try:
        names = os.listdir(folder(mid))
    except OSError:
        return out
    for n in names:
        if NAME.match(n):
            out[n.rsplit(".", 1)[0]] = (n, os.path.getsize(os.path.join(folder(mid), n)))
    return out


def _index(mid):
    return _json(os.path.join(folder(mid), INDEX))


def _summarise(mid, names, idx):
    for n in names:
        try:
            with open(os.path.join(folder(mid), n), "rb") as f:
                idx[n] = flight_record.summary(f.read(), n)
        except OSError:
            idx.pop(n, None)
        except Exception as e:                 # noqa: BLE001 - one file the reader trips on never stops the collect
            idx[n] = {"name": n, "what": "unreadable", "error": str(e)}


def kept(mid):
    """The PC's copy, newest first: one :func:`.flight_record.summary` a file (the index, brought up to date)."""
    with _lock_of(mid):
        local = _local(mid)
        names = {n for n, _ in local.values()}
        idx = _index(mid)
        stale = [n for n in names if n not in idx or idx[n].get("size") != local[n.rsplit(".", 1)[0]][1]
                 or idx[n].get("v") != flight_record.SUMMARY_VERSION]
        gone = [n for n in idx if n not in names]
        if stale or gone:
            for n in gone:
                idx.pop(n)
            _summarise(mid, stale, idx)
            if os.path.isdir(folder(mid)):
                write_json_atomic(os.path.join(folder(mid), INDEX), idx)
    return sorted(idx.values(), key=lambda e: (e.get("start") or 0, e["name"]), reverse=True)


def _write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def prune(mid, cap_mb):
    """Keep the PC's copy under *cap_mb*: the oldest games go first, crash games last.  The names dropped are
    remembered so the next pass does not fetch them again.  Returns how many went."""
    local = sorted(_local(mid).values())
    total = sum(s for _, s in local)
    cap = cap_mb << 20
    gone = []
    for crash_pass in (False, True):
        for n, s in local:
            if total <= cap:
                break
            if n.endswith(".part") or (n.endswith(".crash") != crash_pass) or n in gone:
                continue
            total -= s
            gone.append(n)
    if gone:
        from . import play_stats
        play_stats.keep_past(mid, gone)                 # their games still count in the year (PAD-2548)
        gone = [n for n in gone if _remove(mid, n)]
    if gone:
        st = state(mid)
        names = sorted(set(st.get("dropped", [])) | {n.rsplit(".", 1)[0] for n in gone})
        _note(mid, dropped=names[-trace_history.DROPPED_KEPT:])
    return len(gone)


def collect(machine, mid=None, cap_mb=CAP_DEFAULT_MB, game="", now=None, progress=None):
    """Copy what is new in the machine's history to the PC.  ``{'new': [names], 'games', 'crashes', 'look',
    'pruned', 'held'}``: *games* and *crashes* count the finished games among the new files."""
    mid = mid or id_of(machine)
    now = now or time.time()
    if trace_history.has(machine_kind(machine)):        # parity: dispatch, each maker's own recorder
        return _collect_trace(machine, mid, cap_mb, game, now, progress)
    with _lock_of(mid):
        _flush(machine)
        seen = look(machine)
        os.makedirs(folder(mid), exist_ok=True)
        local = _local(mid)
        dropped = set(state(mid).get("dropped", []))
        whole, grown = [], []
        for name, size in sorted(seen["files"].items()):
            stem = name.rsplit(".", 1)[0]
            if stem in dropped:
                continue
            have = local.get(stem)
            if have and have[0] == name and have[1] >= size - size % 16:
                continue
            if have and 0 < have[1] <= size:
                grown.append((name, have))
            else:
                whole.append(name)
        steps = len(whole) + len(grown)
        got = _fetch_whole(machine, whole, seen["files"]) if whole else {}
        new = []
        for i, name in enumerate(whole):
            if progress:
                progress(i, steps, name)
            data = got.get(name)
            if data is None:
                continue
            if name.endswith(".part"):
                data = data[:len(data) - len(data) % 16]
            old = local.get(name.rsplit(".", 1)[0])
            _write(os.path.join(folder(mid), name), data)
            if old and old[0] != name:
                _remove(mid, old[0])
            new.append(name)
        for i, (name, (old_name, old_size)) in enumerate(grown):
            if progress:
                progress(len(whole) + i, steps, name)
            more = _fetch_tail(machine, name, old_size)
            data = _read(mid, old_name) + more
            if name.endswith(".part"):
                data = data[:len(data) - len(data) % 16]
            if len(data) < old_size:
                continue
            _write(os.path.join(folder(mid), name), data)
            if old_name != name:
                _remove(mid, old_name)
            new.append(name)
        # the names the machine dropped are not wanted again only while the machine still holds them
        on_machine = {n.rsplit(".", 1)[0] for n in seen["files"]}
        pruned = prune(mid, cap_mb)
        _note(mid, dropped=sorted(set(state(mid).get("dropped", [])) & on_machine), collected=now,
              address=_address(machine), game=game or state(mid).get("game", ""), recording=not seen["off"],
              clock_shift=(round(now - seen["now"]) if seen["now"] else 0),
              recorder=seen["recorder"], machine_state=seen["state"], machine_files=len(seen["files"]),
              machine_bytes=sum(seen["files"].values()))
    return _collected(mid, new, seen, pruned)


def _collected(mid, new, seen, pruned):
    """:func:`collect`'s answer, the index and Play statistics brought up to date first."""
    rows = {e["name"]: e for e in kept(mid)}
    if new:
        try:
            from . import play_stats
            play_stats.recordings(mid)              # counted now, so the Play statistics page opens at once
        except Exception:                           # noqa: BLE001 - the games are collected whatever it says
            pass
    done = [rows[n] for n in new if n in rows and not n.endswith(".part")]
    return {"new": new, "games": sum(1 for e in done if e["what"] == "game"),
            "crashes": sum(1 for e in done if e.get("crash")), "look": seen, "pruned": pruned, "held": len(rows),
            "id": mid}


def _collect_trace(machine, mid, cap_mb, game, now, progress):
    """:func:`collect` from a machine whose games are in an input trace (core/trace_history.py)."""
    kind = machine_kind(machine)
    with _lock_of(mid):
        seen = look(machine)
        st = state(mid)
        os.makedirs(folder(mid), exist_ok=True)
        if progress:
            progress(0, 1, "")
        games, known = trace_history.fetch(machine, seen, st.get("traces") or [])
        local, dropped, new = _local(mid), set(st.get("dropped", [])), []
        for name, blob in games:
            stem, ending = name.rsplit(".", 1)
            have = local.get(stem)
            # a machine whose clock is not set starts at 1970 each time: two games of one name are two games
            while have and have[0].endswith(".rec") and ending == "rec" and _read(mid, have[0]) != blob \
                    and int(stem.split("-")[0]) < 1000000000:
                unix, n = stem.split("-")
                stem = "%s-%03d" % (unix, int(n) + 1)
                have = local.get(stem)
            name = "%s.%s" % (stem, ending)
            if stem in dropped or (have and have[0].endswith(".rec") and ending != "rec") \
                    or (have and have[0] == name and _read(mid, name) == blob):
                continue
            _write(os.path.join(folder(mid), name), blob)
            if have and have[0] != name:
                _remove(mid, have[0])
            local[stem] = (name, len(blob))
            if name not in new:
                new.append(name)
        pruned = prune(mid, cap_mb)
        _note(mid, traces=known, maker=kind, collected=now, address=_address(machine), game=game or st.get("game", ""),
              recording=not seen["off"], recorder=seen["recorder"], machine_state=seen["state"],
              clock_shift=(round(now - seen["now"]) if seen["now"] else 0),
              machine_files=sum(t["games"] for t in seen["traces"]), machine_bytes=sum(t["size"] for t in seen["traces"]))
    return _collected(mid, new, seen, pruned)


def _read(mid, name):
    try:
        with open(os.path.join(folder(mid), name), "rb") as f:
            return f.read()
    except OSError:
        return b""


def _remove(mid, name):
    """Whether it went."""
    try:
        os.remove(os.path.join(folder(mid), name))
    except OSError:
        return False
    return True


def said(res, who="the machine"):
    """Collect's line for the session log; '' when nothing finished came."""
    n, c = res["games"], res["crashes"]
    if not n and not c:
        return ""
    text = "Collected %d new game%s from %s" % (n, "" if n == 1 else "s", who)
    if c:
        text += " (%d with a crash)" % c
    return text + "."


def set_recording(machine, on, mid=None):
    """Turn the machine's recording on or off (crash records go on either way)."""
    from . import machine_care
    if trace_history.has(machine_kind(machine)):        # parity: dispatch, each maker's own recorder
        trace_history.set_recording(machine, machine_kind(machine), on)
    elif on:
        machine_care._sh(machine, "rm -f %s/off" % REMOTE, 20)
    else:
        machine_care._sh(machine, "mkdir -p %s && touch %s/off" % (REMOTE, REMOTE), 20)
    _note(mid or id_of(machine), recording=bool(on))
    return bool(on)


def wipe(machine=None, mid=None, on_machine=True, on_pc=True):
    """Delete the history: the machine's files (the game goes on; its game in play starts a fresh file) and the
    PC's copy.  ``(files on the machine, files on the PC)``."""
    from . import machine_care
    mid = mid or id_of(machine)
    n_machine = n_pc = 0
    if on_machine and machine is not None and trace_history.has(machine_kind(machine)):    # parity: dispatch
        n_machine = trace_history.wipe(machine, machine_kind(machine))
        _note(mid, traces=[])
    elif on_machine and machine is not None:
        out = machine_care._sh(machine, "cd %s 2>/dev/null && n=$(ls [0-9]*-[0-9]*.* 2>/dev/null | wc -l) && "
                                        "rm -f [0-9]*-[0-9]*.* && echo $n" % REMOTE, 30)
        n_machine = _int(out.strip().splitlines()[-1]) if out.strip() else 0
    if on_pc:
        with _lock_of(mid):
            for n, _ in _local(mid).values():
                _remove(mid, n)
                n_pc += 1
            _remove(mid, INDEX)
            _remove(mid, PLAY_STATS)
            _remove(mid, PLAYERS)
            _remove(mid, PAST)
            _note(mid, dropped=[], traces=[], wiped=time.time())
    return n_machine or 0, n_pc


def held(mid):
    """``(files, bytes, oldest start, newest start)`` of the PC's copy."""
    local = _local(mid)
    rows = kept(mid)
    starts = [e["start"] for e in rows if e.get("start", 0) > 1000000000]
    return len(local), sum(s for _, s in local.values()), min(starts, default=0), max(starts, default=0)


# ------------------------------------------------------------------ by itself
def auto_pass(games, cap_mb, connect=None, now=None, log=None, addresses=(), then=None):
    """Every machine of My machines (*games*: their game keys; *addresses*: where they answer, for a machine whose
    own name for its game is not the key) this computer can log in to and that answers: its
    new games are collected.  ``[(machine record, result or None, error text)]``.  *then(machine, record, result)* is
    called while the machine is still connected; what goes wrong in it is its own to say."""
    connect = connect or machine_backups._connect
    out = []
    for m in machine_backups.known():
        if m["game"] not in games and m["address"] not in addresses:
            continue
        try:
            machine = connect(m["address"])
        except Exception as e:                      # noqa: BLE001 - not on the network now: looked at again later
            out.append((m, None, str(e) or e.__class__.__name__))
            continue
        try:
            if not records(machine):
                out.append((m, None, "no game recorder"))
                continue
            res = collect(machine, m["id"], cap_mb, game=m["game"], now=now)
            out.append((m, res, ""))
            line = said(res, "%s at %s" % (m["game"] or "the machine", m["address"]))
            if log and line:
                log(line, "info")
            if then:
                then(machine, m, res)
        except Exception as e:                      # noqa: BLE001 - said in the app's log; the next pass tries again
            out.append((m, None, str(e) or e.__class__.__name__))
        finally:
            try:
                machine.close()
            except Exception:                       # noqa: BLE001
                pass
    return out


def files_of(machine, choose):
    """``{file name: bytes}`` of the games on *machine* that *choose* (``(sizes by name, the machine's clock) ->
    names``) picks: what Grab logs and a problem report send.  Another maker's games are made from its trace here."""
    seen = look(machine)
    if trace_history.has(machine_kind(machine)):        # parity: dispatch, each maker's own recorder
        got = trace_history.games(machine, seen)
        return {n: got[n] for n in choose({n: len(d) for n, d in got.items()}, seen["now"]) if n in got}
    names = choose(seen["files"], seen["now"])
    return _fetch_whole(machine, names, seen["files"]) if names else {}


def no_recorder(machine):
    """What to do about a machine that could record its games and doesn't."""
    if trace_history.has(machine_kind(machine)):        # parity: dispatch, each maker's own recorder
        return ("This machine has no game recorder yet. It comes with PAD's modes: patch in a mode with this version "
                "of the app and send it to the machine.")
    return ("This card has no game recorder yet. Write the card again, or Send to the machine, with this version of "
            "the app.")


def records(machine):
    """Whether *machine* is of a make whose games PAD can record."""
    # parity: PAD's modes on a Chicago Gaming or Pedretti machine write nothing down about a game
    return machine_kind(machine) == "stern" or trace_history.has(machine_kind(machine))


def machine_kind(machine):
    from . import machine_care
    return machine_care.kind(machine)


def since(names, now, span):
    """The names of *names* a Grab logs span keeps: ``'all'``, ``'week'``, ``'day'`` or ``'last'`` (the newest
    finished game and the one being played)."""
    names = sorted(n for n in names if NAME.match(n))
    if span in ("week", "day"):
        edge = (now or time.time()) - (7 * 86400 if span == "week" else 86400)
        # a file starts at its game: the one before the edge may run past it, so it is kept too
        keep = [n for n in names if int(NAME.match(n).group(1)) >= edge]
        before = [n for n in names if int(NAME.match(n).group(1)) < edge]
        return before[-1:] + keep
    if span == "last":
        done = [n for n in names if not n.endswith(".part")]
        return done[-1:] + [n for n in names if n.endswith(".part")]
    return names


SPANS = ("all", "week", "day", "last", "none")
