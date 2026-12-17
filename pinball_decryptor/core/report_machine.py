"""Report a problem with the machine's logs (PAD-1795).

A report from the app carried the app's side only: a mode maker's tester whose machine misbehaved had to find Grab
logs on another tab, save the zip and attach it by hand in a reply.  This is the machine's side in one tick:

* the machine: every machine this computer can log in to (:func:`machines`), the one Send to machine uses first.
  The window asks it whether it answers (:func:`answers`) and ticks the box when it does;
* the zip (:func:`gather`): what Grab logs collects (core/machine_care.py: the status report, the logs, the crash
  records, the installed modes, the settings), with the machine's game history (PAD-1790) cut down to the newest
  crash and the last few games.  A machine that does not answer gives what this computer already holds of it
  instead (:func:`gather_kept`): the games collected to the PC and the crash reports it sent on its own (PAD-1794);
* the cap (:func:`fit`): the zip goes as one file of an answer, which the service caps
  (``problem_report.REPLY_MAX_BYTES``).  Over it, fewer games, then no settings, then shorter logs, until it fits;
  every step is said in the list of what is in it, which the window shows before anything is sent;
* the wire: the service takes a report's files only once the developer's tracker has filed it (a follow-up,
  PAD-1254), a minute or two after it arrives.  So the zip waits beside the reports cache (:func:`queue`) and
  :func:`send_waiting` tries again until it goes, across restarts, and the tracker puts it on the report's ticket
  as its files (pad-triage's ``take_replies``), just as an emailed attachment.
"""
import base64
import io
import json
import logging
import os
import re
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

from . import flight_record, problem_report
from .net import urlopen

log = logging.getLogger(__name__)

#: the zip's name, in the report and on the ticket
NAME = "machine-logs.zip"
#: the zip goes as the one file of a follow-up: the service's cap, less a little for the JSON around it
CAP = problem_report.REPLY_MAX_BYTES - 8 * 1024
#: games of the history fetched at most (before :func:`fit` cuts them down), and their bytes together
GAMES = 5
FETCH_BYTES = 16 << 20
#: a log cut down to fit keeps this much of its end, then the second size
LOG_TAILS = (256 * 1024, 64 * 1024)
#: a zip waits this long for its report to be filed before it is given up
KEEP_DAYS = 7
#: the words the zip goes with on the ticket
MESSAGE = "The machine's logs for this report (sent with it: Include my machine's logs)."

_SETTINGS = ("nv.tar", "perm.tar")


def _kb(n):
    return problem_report._kb(n)


def game_name(game):
    """``deadpool_le`` -> ``Deadpool LE``, as My machines says it."""
    words = (game or "").replace("-", "_").split("_")
    return " ".join(w.upper() if w.lower() in ("le", "pro", "prem", "se", "ce") else w.capitalize()
                    for w in words if w)


def machines():
    """The machines this computer can log in to, the one Send to machine uses first:
    ``[{'address', 'label', 'id'}]``."""
    from . import machine_backups, pad_ssh_key
    try:
        known = machine_backups.known()
        current = pad_ssh_key.last_address()
    except Exception:                                   # noqa: BLE001 - no machines is the answer, never an error
        return []
    out = [{"address": m["address"], "id": m["id"],
            "label": "%s at %s" % (m.get("name") or game_name(m.get("game")) or "Your machine", m["address"])}
           for m in known]
    out.sort(key=lambda m: m["address"] != current)
    return out


def answers(address, connect=None):
    """True when the machine at *address* lets this computer log in now (a quick look, never a network search)."""
    from . import remote_send
    try:
        m = (connect or (lambda a: remote_send.connect(a, look=False)))(address)
    except Exception:                                   # noqa: BLE001 - off, moved or refusing: it does not answer
        return False
    try:
        m.close()
    except Exception:                                   # noqa: BLE001
        pass
    return True


def kept_summary(address):
    """What this computer holds of the machine at *address*: ``{'games', 'crashes', 'reports'}`` counts."""
    from . import machine_cloud, machine_history
    try:
        mid = machine_history.id_for_address(address)
        rows = machine_history.kept(mid)
        cloud = machine_cloud.kept(mid)
    except Exception:                                   # noqa: BLE001
        return {"games": 0, "crashes": 0, "reports": 0}
    return {"games": sum(1 for r in rows if r.get("what") == "game"),
            "crashes": sum(1 for r in rows if r.get("crash")),
            "reports": len(cloud)}


# ------------------------------------------------------------------ the history
def pick_history(names):
    """Of the machine's history file names, the ones worth sending, most wanted first: the newest crash, the game
    being played, then the newest finished games (:data:`GAMES` in all)."""
    names = sorted(n for n in names if flight_record.HISTORY_NAME.match(n))
    crashes = [n for n in names if n.endswith(".crash")]
    out = crashes[-1:]
    for n in reversed(names):
        if len(out) >= GAMES + len(crashes[-1:]):
            break
        if n not in out:
            out.append(n)
    return out


def _when(name):
    m = flight_record.HISTORY_NAME.match(name)
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(int(m.group(1)))) if m else name


# ------------------------------------------------------------------ the cap
def _zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            z.writestr(name, data)
    return buf.getvalue()


def _is_log(name):
    # PAD-1795: the card's NVRAM image (dump/pad_nvram) is binary and only whole is any use: never cut
    return not (name in ("README.txt", "report.txt", "padmode.txt", "about.txt") or name in _SETTINGS
                or name.startswith("dump/pad_history/") or name.endswith((".json", ".tar", ".bin"))
                or name.rsplit("/", 1)[-1] == "pad_nvram")


def _tail(data, keep):
    if len(data) <= keep:
        return data
    note = ("[Trimmed to fit the report: the last %s of %s.]\n" % (_kb(keep), _kb(len(data)))).encode()
    tail = data[-keep:]
    cut = tail.find(b"\n")
    return note + (tail[cut + 1:] if 0 <= cut < 4096 else tail)


def fit(files, history, cap=CAP):
    """The zip of *files* (``[(name, bytes)]``, the logs and the rest) and *history* (``[(name, bytes)]`` most
    wanted first, see :func:`pick_history`), cut down until it is at most *cap* bytes.  Returns ``(zip bytes,
    history kept, cuts)``: *cuts* are the steps it took, in words."""
    files, history = list(files), list(history)
    crash = [h for h in history[:1] if h[0].endswith(".crash")]
    rest = history[len(crash):]
    has_settings = any(name in _SETTINGS for name, _ in files)
    # what is given up, least missed first (PAD-1795: a machine's settings snapshot alone can be 12 MB, so it
    # goes before the games do): (the settings snapshot, games kept, each log's last bytes, any history at all)
    few = min(3, len(rest))
    ladder = [(True, len(rest), 0, True), (False, len(rest), 0, True), (False, few, 0, True)]
    ladder += [(False, few, keep, True) for keep in LOG_TAILS]
    ladder += [(False, n, LOG_TAILS[-1], True) for n in (1, 0) if n < few]
    ladder.append((False, 0, LOG_TAILS[-1], False))
    data, tried = b"", set()
    for settings, n, keep, any_history in ladder:
        settings = settings and has_settings
        keep = keep if any(_is_log(name) and len(d) > keep for name, d in files) else 0
        kept = (crash + rest[:n]) if any_history else []
        key = (settings, len(kept), keep)
        if key in tried:
            continue
        tried.add(key)
        sent = [(name, _tail(d, keep) if keep and _is_log(name) else d) for name, d in files
                if settings or name not in _SETTINGS]
        data = _zip(sent + [("dump/pad_history/" + h[0], h[1]) for h in kept])
        if len(data) <= cap:
            break
    else:
        raise ValueError("The machine's logs are %s even cut down, more than a report can carry. Use Grab logs on "
                         "the Network tab and send the zip another way." % _kb(len(data)))
    cuts = []
    if has_settings and not settings:
        cuts.append("no settings snapshot")
    if len(kept) < len(history):
        games = len(kept) - len(crash)
        words = (["the newest crash"] if crash and kept else []) + (
            ["the last game" if games == 1 else "the last %d games" % games] if games else [])
        cuts.append("of the game history only %s" % " and ".join(words) if words else "no game history")
    if keep:
        cuts.append("the last %s of each log" % _kb(keep))
    return data, [h[0] for h in kept], cuts


def _contents(files, history, cloud=0):
    """The zip in a few plain words a part, for the window."""
    names = [n for n, _ in files]
    out = []
    if "report.txt" in names:
        out.append("the machine's status (versions, card space, crash and health counts)")
    logs = [n for n in names if _is_log(n) and n != "README.txt"]
    if logs:
        out.append("%d log file%s" % (len(logs), "" if len(logs) == 1 else "s"))
    if history:
        games = [h for h in history if not h.endswith(".crash")]
        crash = len(history) - len(games)
        bits = (["the newest crash"] if crash else []) + (
            ["%d game%s" % (len(games), "" if len(games) == 1 else "s")] if games else [])
        out.append("game history: %s" % " and ".join(bits))
    if cloud:
        out.append("%d crash report%s the machine sent on its own" % (cloud, "" if cloud == 1 else "s"))
    if "padmode.txt" in names:
        out.append("the installed modes")
    if any(n in _SETTINGS for n in names):
        out.append("settings, audits and high scores")
    return out


def _bundle(files, history, source, label, cap, cloud=0):
    data, kept, cuts = fit(files, history, cap)
    with zipfile.ZipFile(io.BytesIO(data)) as z:        # what went, not what was read: a cut part is not named
        sent = [(name, b"") for name in z.namelist() if not name.startswith("dump/pad_history/")]
    return {"data": data, "size": len(data), "kb": (len(data) + 1023) // 1024, "source": source, "label": label,
            "contents": _contents(sent, kept, cloud), "history": kept, "cuts": cuts}


# ------------------------------------------------------------------ the zip
def gather(machine, label="", cap=CAP, progress=None):
    """The machine's logs, read now over *machine* (a connection), as a bundle: ``{'data', 'size', 'kb',
    'source': 'machine', 'label', 'contents', 'history', 'cuts'}``."""
    from . import machine_care, machine_history
    fd, tmp = tempfile.mkstemp(suffix=".zip", prefix="pad-report-machine-")
    os.close(fd)
    try:
        machine_care.grab_logs(machine, tmp, progress=progress, history="none")
        with zipfile.ZipFile(tmp) as z:
            files = [(i.filename, z.read(i.filename)) for i in z.infolist()]
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    history = []
    if machine_care.kind(machine) == "stern":   # parity: only Stern's game records its game history
        try:
            seen = machine_history.look(machine)
            sizes = seen.get("files") or {}
            names, total = [], 0
            for n in pick_history(sizes):
                if total + (sizes.get(n) or 0) > FETCH_BYTES and names:
                    continue
                names.append(n)
                total += sizes.get(n) or 0
            got = machine_history._fetch_whole(machine, names, sizes) if names else {}
            history = [(n, got[n]) for n in names if n in got]
        except Exception as e:                          # noqa: BLE001 - the logs go without the history
            log.info("report: the machine's game history was not read: %s", e)
            files.append(("history-missing.txt", ("The game history could not be read: %s\n" % e).encode()))
    return _bundle(files, history, "machine", label, cap)


def gather_kept(address, label="", cap=CAP):
    """What this computer already holds of the machine at *address* (it did not answer): the games collected to
    the PC and the crash reports the machine sent on its own, as a bundle (``'source': 'pc'``).  ``None`` when
    the PC holds nothing of it."""
    from . import machine_cloud, machine_history
    mid = machine_history.id_for_address(address)
    rows = machine_history.kept(mid)
    cloud = machine_cloud.kept(mid)
    names = pick_history([r["name"] for r in rows])
    history = []
    for n in names:
        data = machine_history._read(mid, n)
        if data:
            history.append((n, data))
    if not history and not cloud:
        return None
    about = ("The machine (%s) did not answer when this report was sent, so this is what the computer had already "
             "collected from it: its newest games (dump/pad_history) and the crash reports it sent on its own "
             "(cloud-reports.json).\nCollected up to %s.\n" % (label or address, _when(max(
                 [n for n, _ in history] or [""]))))
    files = [("about.txt", about.encode())]
    if cloud:
        files.append(("cloud-reports.json", json.dumps(cloud[:50], indent=1).encode()))
    return _bundle(files, history, "pc", label, cap, cloud=min(len(cloud), 50))


def describe(bundle):
    """One line for the record: what goes with the report."""
    words = "; ".join(bundle.get("contents") or ()) or "the machine's logs"
    cut = (" Cut down to fit: %s." % ", ".join(bundle["cuts"])) if bundle.get("cuts") else ""
    src = "read from the machine" if bundle.get("source") == "machine" else (
        "what this computer had collected (the machine did not answer)")
    return "%s, %s (%s), %s: %s.%s Sent as its own message right after this report." % (
        NAME, _kb(bundle["size"]), bundle.get("label") or "the machine", src, words, cut)


# ------------------------------------------------------------------ the wire
def _dir(cache_path):
    return os.path.join(os.path.dirname(cache_path), "report_machine")


def queue(cache, cache_path, rid, bundle, now=None):
    """Keep *bundle* for report *rid* until it goes (:func:`send_waiting`)."""
    os.makedirs(_dir(cache_path), exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9-]", "_", rid) + ".zip"
    with open(os.path.join(_dir(cache_path), name), "wb") as f:
        f.write(bundle["data"])
    waiting = cache.setdefault("machine_logs", {})
    waiting[rid] = {"file": name, "at": float(now or time.time()), "kb": bundle["kb"],
                    "label": bundle.get("label") or ""}


def waiting(cache):
    return dict(cache.get("machine_logs") or {})


def _drop(cache, cache_path, rid):
    w = (cache.get("machine_logs") or {}).pop(rid, None)
    if w:
        try:
            os.remove(os.path.join(_dir(cache_path), w["file"]))
        except OSError:
            pass


def post(url, key, rid, data, timeout=problem_report.TIMEOUT):
    """Send the zip onto report *rid*.  ``'sent'``; ``'wait'`` when the service cannot take it yet (the report is
    not filed, a follow-up of it is still waiting, the hour's allowance is used, the service is out of reach);
    ``'gone'`` when it never will (the report is no longer on record, or the service refuses it outright)."""
    body = {"message": MESSAGE, "follow_up": True,
            "files": [{"name": NAME, "type": "application/zip", "b64": base64.b64encode(data).decode("ascii")}]}
    req = urllib.request.Request(
        url.rstrip("/") + "/v1/report/%s/reply" % rid, data=json.dumps(body).encode("utf-8"), method="POST",
        headers=problem_report._headers(**{"Content-Type": "application/json", "X-PAD-Key": key or ""}))
    try:
        with urlopen(req, timeout) as resp:
            out = problem_report._read_json(resp)
    except urllib.error.HTTPError as e:
        if e.code in (409, 429) or e.code >= 500:
            return "wait"
        log.info("report %s: the machine's logs were refused (%s)", rid, e.code)
        return "gone"
    except (urllib.error.URLError, OSError, ValueError):
        return "wait"
    return "sent" if out.get("ok") else "gone"


def send_waiting(cache, cache_path, url, key, now=None, poster=None):
    """Try every zip still waiting; drop the ones that went or never will, and the ones older than
    :data:`KEEP_DAYS`.  ``[(rid, 'sent' | 'wait' | 'gone')]``."""
    now = float(now or time.time())
    out = []
    for rid, w in sorted(waiting(cache).items(), key=lambda kv: kv[1].get("at") or 0):
        if now - float(w.get("at") or 0) > KEEP_DAYS * 86400:
            _drop(cache, cache_path, rid)
            out.append((rid, "gone"))
            continue
        try:
            with open(os.path.join(_dir(cache_path), w["file"]), "rb") as f:
                data = f.read()
        except OSError:
            _drop(cache, cache_path, rid)
            out.append((rid, "gone"))
            continue
        said = (poster or post)(url, key, rid, data)
        if said != "wait":
            _drop(cache, cache_path, rid)
        out.append((rid, said))
    return out
