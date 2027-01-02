"""The mode board server: one score board per shared custom mode, for a group of machines (PAD-2293;
docs/plans/mode_boards.md, plugins/mode_boards.py).

Each PAD-built machine that joined a board posts here at the end of every game in which that mode was played. One
person of the group runs this, with the board file the app's Network tab made (Mode boards, Start a board). What keeps
the board honest:

* every machine has a key of its own, made with its invite. The key signs each post (HMAC-SHA256 over the exact bytes,
  header ``X-PAD-Sign``) and never travels, so nobody on the way can post, change or learn anything with it.
* the post names the RULES its copy of the mode was built with (a fingerprint); a copy with other rules is refused.
* co-op and team games, points over the player's own final score and points over the board's ``max_points`` are refused.
* a post heard again (the machine heard no answer, or somebody recorded it) counts once.
* the board's owner removes a machine, or clears its score, in the board file. A running server picks that up.

What it cannot know: whether the owner of an invited machine changed that machine to post made-up points. The board is
for people who invited each other.

The board lists every machine once, with its best run. ``POST /`` (any path) answers 200 when the run is the
machine's new best, 202 when it is good but changes nothing, 400 for one it cannot read, 403 for a machine or a
signature it does not know, 409 for other rules, 422 for points it does not believe, 429 for too many posts. ``GET /``
is the page, ``GET /board/<id>.json`` one board's entries.

    python -m pinball_decryptor.mode_board_server --board board.json [--board other.json] [--port 8091]
        [--state boards.state.json] [--webhook https://discord.com/api/webhooks/...]
    python -m pinball_decryptor.mode_board_server --board board.json --remove "Machine name"

The board file::

    {"source": "PAD mode board", "id": "9f2c4e6a8b0d1f35", "title": "Kaiju Rush", "mode": "KAIJU RUSH",
     "rules": ["4b1d..."], "url": "http://192.168.1.60:8091/", "max_points": null,
     "machines": [{"name": "Shop Godzilla", "key": "<64 hex digits>"}]}

A CHALLENGE OF THE WEEK (PAD-2604) is a board with a ``weekly`` part: ``{"from": <the week it began, core/weekly.py's
number>, "modes": [{"mode": "KAIJU RUSH", "rules": ["4b1d..."]}, ...]}``. Its modes take turns, a week each, and every week
has scores of its own. A post to it says its ``week``; one for a week that is not on is refused (422), and so is one with
the rules of another week's mode (409). ``GET /board/<id>/week.txt`` is what its machines read: the week and the time here,
and the best run of the weeks around this one::

    PADWEEK1 <week number>|<seconds since 1970>
    top <week number>|<points>|<machine>|<mode>
"""
import argparse
import datetime
import hashlib
import hmac
import html
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .core import weekly
from .online_coop_server import POINTS_MAX, _n, discord_post

SOURCE = "PAD mode board"
VERSION = 1
BODY_MAX = 4096                             # a machine's post is well under 2 KB
SEEN_MAX = 2000                             # runs remembered per machine, so a recorded post cannot come back
RATE_MAX, RATE_SECONDS = 60, 60.0           # posts one address may send in that many seconds
ADDRESSES_MAX = 4096
PLAYERS_MAX = 8
NAME_MAX = 31
WEEK_MODES_MIN, WEEK_MODES_MAX = 2, 12      # the modes of a challenge of the week (mode_board.h's MB_WEEK_MODES)
WEEKS_KEPT = 104                            # the weeks whose scores are kept
WEEK_SLACK = 86400.0                        # a post counts for its week this long either side of it: time zones, late posts
#: one answer for an unknown board, an unknown machine and a wrong signature: it must not say which it was
NOT_KNOWN = "this board does not know that machine, or its key is wrong"
#: compared against for a machine that is not on the board, so the answer takes as long
_NO_KEY = b"\0" * 32

_HEX16 = re.compile(r"[0-9a-f]{16}\Z")
_HEX64 = re.compile(r"[0-9a-f]{64}\Z")


class BoardError(ValueError):
    """A board file that cannot be used, in the words its owner reads."""


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def check_weekly(raw, where="the board file"):
    """The ``weekly`` part of a board or an invite as a clean one, or :class:`BoardError`. None is None: no such part."""
    if raw is None:
        return None
    rows = raw.get("modes") if isinstance(raw, dict) else None
    first = raw.get("from") if isinstance(raw, dict) else None
    if not _is_int(first) or not 0 < first < 100000 or not isinstance(rows, list):
        raise BoardError("%s does not say which modes take turns" % where)
    if not WEEK_MODES_MIN <= len(rows) <= WEEK_MODES_MAX:
        raise BoardError("%s: a challenge of the week has %d to %d modes" % (where, WEEK_MODES_MIN, WEEK_MODES_MAX))
    out, names = [], set()
    for m in rows:
        name = m.get("mode") if isinstance(m, dict) else None
        rules = m.get("rules") if isinstance(m, dict) else None
        if (not isinstance(name, str) or not name.strip() or len(name.encode("utf-8", "replace")) > 63 or "|" in name
                or any(ord(c) < 32 for c in name) or not isinstance(rules, list) or not rules
                or not all(isinstance(r, str) and _HEX16.match(r) for r in rules)):
            raise BoardError("%s has a weekly mode with no name or no rules" % where)
        if name.lower() in names:
            raise BoardError("%s has the mode %s twice" % (where, name))
        names.add(name.lower())
        out.append({"mode": name, "rules": list(rules)})
    return {"from": first, "modes": out}


def week_mode(board, week):
    """The ``{"mode", "rules"}`` a weekly *board* has on in week number *week*."""
    w = board["weekly"]
    return w["modes"][weekly.turn(week, w["from"], len(w["modes"]))]


def check_board(raw, where="the board file"):
    """*raw* as a clean board, or :class:`BoardError`."""
    if not isinstance(raw, dict) or raw.get("source") != SOURCE:
        raise BoardError("%s is not a mode board file" % where)
    if raw.get("key") or "machine" in raw:
        raise BoardError("%s is an invite for one machine, not the board file" % where)
    if not _HEX16.match(str(raw.get("id") or "")):
        raise BoardError("%s has no board id" % where)
    rules = raw.get("rules")
    if not isinstance(rules, list) or not rules or not all(isinstance(r, str) and _HEX16.match(r) for r in rules):
        raise BoardError("%s does not say which mode rules it is for" % where)
    top = raw.get("max_points")
    if top is not None and not (_is_int(top) and 0 < top <= POINTS_MAX):
        raise BoardError("%s: max_points must be a whole number, or null for no limit" % where)
    machines, names = [], set()
    for m in raw.get("machines") or []:
        name = m.get("name").strip() if isinstance(m, dict) and isinstance(m.get("name"), str) else ""
        key = m.get("key") if isinstance(m, dict) else None
        if not name or len(name) > NAME_MAX or not isinstance(key, str) or not _HEX64.match(key):
            raise BoardError("%s has a machine with no name or no key" % where)
        if name.lower() in names:
            raise BoardError("%s has two machines called %s" % (where, name))
        names.add(name.lower())
        machines.append({"name": name, "key": key})
    cleared = {}
    for name, at in (raw.get("cleared") or {}).items() if isinstance(raw.get("cleared"), dict) else ():
        if isinstance(at, (int, float)) and not isinstance(at, bool):
            cleared[str(name)] = at
    out = {"source": SOURCE, "id": raw["id"], "title": str(raw.get("title") or raw.get("mode") or "Mode board")[:63],
           "mode": str(raw.get("mode") or "")[:63], "rules": list(rules), "url": str(raw.get("url") or ""),
           "max_points": top, "machines": machines, "cleared": cleared}
    turns = check_weekly(raw.get("weekly"), where)
    if turns:
        out["weekly"] = turns
    return out


def load_board(path):
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except OSError as e:
        raise BoardError("the board file could not be read: %s" % (e.strerror or e))
    except ValueError:
        raise BoardError("%s is not a mode board file" % os.path.basename(path))
    return check_board(raw, os.path.basename(path))


def save_board(path, board):
    """Write the board file whole or not at all (a running server reads it as it changes)."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(board, f, indent=2)
        f.write("\n")
    if os.name == "posix":
        os.chmod(tmp, 0o600)                # it holds every machine's key
    os.replace(tmp, path)


def clear_machine(path, name, now=None):
    """Drop *name*'s score from the board in *path*; the machine stays on it. Returns the machine's name as listed."""
    board = load_board(path)
    m = next((m for m in board["machines"] if m["name"].lower() == name.strip().lower()), None)
    if m is None:
        raise BoardError("%s has no machine called %s" % (os.path.basename(path), name))
    board["cleared"][m["name"]] = time.time() if now is None else now
    save_board(path, board)
    return m["name"]


def sign(key_hex, body):
    """The signature a machine sends with *body* (bytes)."""
    return hmac.new(bytes.fromhex(key_hex), body, hashlib.sha256).hexdigest()


class Boards:
    """Every board this server keeps. *clock* returns the time in seconds."""

    def __init__(self, paths, state_path=None, clock=time.time):
        self.paths, self.path, self.clock = list(paths), state_path, clock
        self.lock = threading.RLock()
        self.boards, self._mtimes, self._addresses = {}, {}, {}
        self.s = {"boards": {}}
        for p in self.paths:
            self._load(p)
        if state_path and os.path.isfile(state_path):
            try:
                with open(state_path, encoding="utf-8") as f:
                    s = json.load(f)
                if not isinstance(s, dict) or not isinstance(s.get("boards"), dict):
                    raise ValueError
            except (OSError, ValueError):
                raise BoardError("the scores in %s could not be read; move that file away to start again"
                                 % os.path.basename(state_path))
            self.s = s
        self._settle()

    # ---- the board files ---------------------------------------------------------------------------------------
    def _load(self, path):
        st = os.stat(path) if os.path.isfile(path) else None
        board = load_board(path)
        if any(b["id"] == board["id"] for p, b in self.boards.items() if p != path):
            raise BoardError("%s is the same board as another file" % os.path.basename(path))
        self.boards[path] = board
        self._mtimes[path] = (st.st_mtime_ns, st.st_size) if st else None

    def refresh(self):
        """Read again each board file that changed (a machine invited, removed or cleared). One that cannot be read
        leaves the board as it was."""
        with self.lock:
            changed = False
            for p in self.paths:
                try:
                    st = os.stat(p)
                    if (st.st_mtime_ns, st.st_size) == self._mtimes.get(p):
                        continue
                    self._load(p)
                    changed = True
                    print("mode board: read %s again (%d machine(s))" % (
                        os.path.basename(p), len(self.boards[p]["machines"])), flush=True)
                except (OSError, BoardError) as e:
                    try:
                        st = os.stat(p)
                        self._mtimes[p] = (st.st_mtime_ns, st.st_size)      # said once per change
                    except OSError:
                        continue
                    print("mode board: kept the board as it was - %s" % e, flush=True)
            if changed:
                self._settle()

    def _settle(self):
        """Drop the entries of machines no longer on their board, and the cleared ones."""
        dirty = False
        for b in self.boards.values():
            kept = self.s["boards"].setdefault(b["id"], {"entries": {}, "seen": {}})
            names = {m["name"] for m in b["machines"]}
            for entries in [kept["entries"]] + [w["entries"] for w in kept.get("weeks", {}).values()]:
                for name in list(entries):
                    if name not in names or entries[name]["when"] <= b["cleared"].get(name, 0):
                        del entries[name]
                        dirty = True
        if dirty:
            self._save()

    def _save(self):
        if not self.path:
            return
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.s, f, indent=1)
        os.replace(tmp, self.path)

    # ---- a post --------------------------------------------------------------------------------------------------
    def allowed(self, address):
        """False when *address* has sent too many posts just now."""
        now = self.clock()
        with self.lock:
            if len(self._addresses) > ADDRESSES_MAX:
                self._addresses = {a: t for a, t in self._addresses.items() if t and now - t[-1] < RATE_SECONDS}
                if len(self._addresses) > ADDRESSES_MAX:
                    return False
            times = [t for t in self._addresses.get(address, ()) if 0 <= now - t < RATE_SECONDS]
            ok = len(times) < RATE_MAX
            self._addresses[address] = times + [now] if ok else times
            return ok

    def take(self, body, signature):
        """One post, as received: ``(status, words, news)``; *news* is a line worth telling, or ""."""
        if not 0 < len(body) <= BODY_MAX:
            return 400, "a post has a body of up to 4 KB", ""
        try:
            r = json.loads(body.decode("utf-8"))
        except (ValueError, RecursionError):
            return 400, "not JSON", ""
        if not isinstance(r, dict) or r.get("source") != SOURCE:
            return 400, "not a mode board post", ""
        self.refresh()
        with self.lock:
            board = next((b for b in self.boards.values() if b["id"] == r.get("board")), None)
            machine = next((m for m in board["machines"] if m["name"] == r.get("machine")), None) if board else None
            key = bytes.fromhex(machine["key"]) if machine else _NO_KEY
            good = hmac.compare_digest(hmac.new(key, body, hashlib.sha256).hexdigest().encode("ascii"),
                                       str(signature or "").strip().lower().encode("utf-8", "replace"))
            if not machine or not good:
                return 403, NOT_KNOWN, ""
            return self._count(board, machine["name"], r)

    def _count(self, board, machine, r):
        if r.get("v") != VERSION:
            return 400, "this server is older than the machine's modes: update the app that runs it", ""
        week, rules, now = None, board["rules"], self.clock()
        if board.get("weekly"):
            week = r.get("week")
            if not _is_int(week):
                return 400, "this board has a different mode each week, and the post does not say its week", ""
            if week not in {weekly.week_at(now + d) for d in (-WEEK_SLACK, 0, WEEK_SLACK)}:
                return 422, "the week it was played in is not on now", ""
            rules = week_mode(board, week)["rules"]
        if r.get("rules") not in rules:
            return 409, ("this copy of the mode has different rules from the board's" if week is None else
                         "it is not that week's mode, or its rules are different"), ""
        kind = str(r.get("game_type") or "")
        if kind in ("cooperation", "team"):
            return 422, "co-op and team games do not count", ""
        if kind == "timed":                             # PAD-2778: each player's ball comes back until the time is up
            return 422, "timed games do not count", ""
        run, scores, results = r.get("run"), r.get("scores"), r.get("results")
        if not isinstance(run, str) or not 8 <= len(run) <= 64:
            return 400, "the post does not name its game", ""
        if (not isinstance(scores, list) or not 0 < len(scores) <= PLAYERS_MAX
                or not all(_is_int(s) for s in scores)
                or not isinstance(results, list) or not 0 < len(results) <= PLAYERS_MAX):
            return 400, "the post has no scores", ""
        best = None
        for one in results:
            if not isinstance(one, dict):
                return 400, "a result could not be read", ""
            player, pts, secs = one.get("player"), one.get("points"), one.get("seconds", 0)
            if not _is_int(player) or not 1 <= player <= len(scores) or not _is_int(secs) or not 0 <= secs <= 86400:
                return 400, "a result could not be read", ""
            if not _is_int(pts) or not 0 <= pts <= POINTS_MAX:
                return 422, "the points are not a number a game can make", ""
            if pts > scores[player - 1]:
                return 422, "the mode's points are more than the player's whole score", ""
            if board["max_points"] is not None and pts > board["max_points"]:
                return 422, "the points are over this board's limit of %s" % _n(board["max_points"]), ""
            if best is None or pts > best["points"]:
                best = {"player": player, "points": pts, "won": one.get("won") is True, "seconds": secs}
        kept = self.s["boards"][board["id"]]
        seen = kept["seen"].setdefault(machine, [])
        if run in seen:
            return 202, "game already counted (a resend)", ""
        kept["seen"][machine] = (seen + [run])[-SEEN_MAX:]
        if week is not None:
            weeks = kept.setdefault("weeks", {})
            kept = weeks.setdefault(str(week), {"entries": {}})
            for gone in sorted(weeks, key=int)[:-WEEKS_KEPT]:
                del weeks[gone]
        old = kept["entries"].get(machine)
        if old and old["points"] >= best["points"]:
            self._save()
            return 202, "%s: not over its best of %s" % (_n(best["points"]), _n(old["points"])), ""
        leader = self._ranked(kept)[:1]
        kept["entries"][machine] = dict(best, game=str(r.get("game") or "")[:63], when=now)
        self._save()
        rank = [m for m, _e in self._ranked(kept)].index(machine) + 1
        news = ""
        if rank == 1 and not (leader and leader[0][0] == machine):
            news = "%s leads %s with %s" % (machine, board["title"], _n(best["points"]))
            if week is not None:
                news = "%s leads this week's %s, %s, with %s" % (machine, board["title"], week_mode(board, week)["mode"],
                                                                 _n(best["points"]))
                if week < weekly.week_at(now):          # last week's, in late: nobody leads that any more
                    news = ""
                elif not leader:
                    last = self._winner(board, week - 1)
                    if last:
                        news = "%s won last week's, %s, with %s. %s" % (last["machine"], last["mode"],
                                                                        _n(last["points"]), news)
        return 200, "%s is number %d with %s" % (machine, rank, _n(best["points"])), news

    @staticmethod
    def _ranked(kept):
        """The most points first; the same points, who had them first."""
        return sorted(kept["entries"].items(), key=lambda kv: (-kv[1]["points"], kv[1]["when"], kv[0]))

    def _winner(self, board, week):
        """The best run of week number *week* on a weekly board, or None."""
        kept = self.s["boards"][board["id"]].get("weeks", {}).get(str(week))
        best = self._ranked(kept)[:1] if kept else None
        return {"week": week, "from": weekly.monday(week).isoformat(), "mode": week_mode(board, week)["mode"],
                "machine": best[0][0], "player": best[0][1]["player"], "points": best[0][1]["points"]} if best else None

    # ---- what is shown -------------------------------------------------------------------------------------------
    def public(self, board_id=None):
        """The boards as anybody may see them (no key, no run), or the one of *board_id*, or None."""
        self.refresh()
        with self.lock:
            out = []
            for p in self.paths:
                b = self.boards[p]
                if board_id is not None and b["id"] != board_id:
                    continue
                kept = self.s["boards"][b["id"]]
                more, mode = {}, b["mode"]
                if b.get("weekly"):
                    week = weekly.week_at(self.clock())
                    mode = week_mode(b, week)["mode"]
                    past = [self._winner(b, w) for w in sorted(map(int, kept.get("weeks", {})), reverse=True) if w < week]
                    more = {"week": {
                        "number": week, "from": weekly.monday(week).isoformat(),
                        "to": (weekly.monday(week + 1) - datetime.timedelta(days=1)).isoformat(),
                        "next": week_mode(b, week + 1)["mode"], "last": self._winner(b, week - 1),
                        "winners": [w for w in past if w]}}
                    kept = kept.get("weeks", {}).get(str(week), {"entries": {}})
                out.append({"id": b["id"], "title": b["title"], "mode": mode, "machines": len(b["machines"]), **more,
                            "entries": [{"rank": i, "machine": m, "player": e["player"], "points": e["points"],
                                         "won": e["won"], "seconds": e["seconds"], "game": e["game"],
                                         "when": int(e["when"])}
                                        for i, (m, e) in enumerate(self._ranked(kept), 1)]})
            return out if board_id is None else (out[0] if out else None)

    def week_text(self, board_id):
        """What a weekly board's machines read (the module's docstring), or None."""
        self.refresh()
        with self.lock:
            b = next((b for b in self.boards.values() if b["id"] == board_id and b.get("weekly")), None)
            if b is None:
                return None
            now = self.clock()
            week = weekly.week_at(now)
            tops = [self._winner(b, w) for w in range(week - 2, week + 2)]      # a machine's week may be a day off
            return "PADWEEK1 %d|%d\n" % (week, now) + "".join(
                "top %d|%d|%s|%s\n" % (t["week"], t["points"], " ".join(t["machine"].split()).replace("|", "/"),
                                       t["mode"]) for t in tops if t)


# ---- the page --------------------------------------------------------------------------------------------------------
_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>%(title)s</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="60"><style>
body{margin:0;background:#14161a;color:#e8eaed;font:16px/1.45 system-ui,"Segoe UI",sans-serif}
main{max-width:980px;margin:0 auto;padding:24px 18px}section{margin:0 0 36px}h1{font-size:28px;margin:0 0 2px}
p{margin:0 0 14px;color:#9aa0a6}.w{overflow-x:auto}table{border-collapse:collapse;width:100%%}
th{color:#9aa0a6;font-weight:600;font-size:13px;text-align:left}th,td{padding:10px 12px;border-bottom:1px solid #2a2e35}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}tr.top td{color:#ffd166;font-weight:700}
td.s{color:#9aa0a6;white-space:nowrap}h2{font-size:20px;margin:14px 0 2px}.won{color:#e8eaed}.won b{color:#ffd166}
.w+h2{margin-top:28px}</style></head><body><main>%(boards)s</main></body></html>
"""


def _day(iso):
    d = datetime.date.fromisoformat(iso)
    return "%s %d" % (d.strftime("%B"), d.day)


def _week_page(b):
    """What a weekly board's section has above its table, and below it."""
    e, w = html.escape, b["week"]
    head = '<h2>This week: %s</h2><p>%s to %s. Next week: %s.</p>' % (
        e(b["mode"]), _day(w["from"]), _day(w["to"]), e(w["next"]))
    if w["last"]:
        head += '<p class="won">Last week\'s winner: <b>%s</b> with %s on %s</p>' % (
            e(w["last"]["machine"]), _n(w["last"]["points"]), e(w["last"]["mode"]))
    if not w["winners"]:
        return head, ""
    return head, ('<h2>Past winners</h2><div class="w"><table><thead><tr><th>Week of</th><th>Mode</th><th>Machine</th>'
                  '<th class="n">Player</th><th class="n">Points</th></tr></thead><tbody>%s</tbody></table></div>' % "".join(
                      '<tr><td class="s">%s</td><td>%s</td><td>%s</td><td class="n">%d</td><td class="n">%s</td></tr>' % (
                          x["from"], e(x["mode"]), e(x["machine"]), x["player"], _n(x["points"])) for x in w["winners"]))


def page(boards):
    e = html.escape
    out = []
    for b in boards:
        rows = "".join(
            '<tr%s><td class="n">%d</td><td>%s</td><td class="n">%d</td><td class="n">%s</td><td>%s</td><td>%s</td>'
            '<td class="s">%s</td></tr>' % (
                ' class="top"' if x["rank"] == 1 else "", x["rank"], e(x["machine"]), x["player"], _n(x["points"]),
                "Yes" if x["won"] else "No", e(x["game"]),
                time.strftime("%Y-%m-%d %H:%M", time.localtime(x["when"]))) for x in b["entries"])
        if rows:
            body = ('<div class="w"><table><thead><tr><th class="n">#</th><th>Machine</th><th class="n">Player</th>'
                    '<th class="n">Points</th><th>Won</th><th>Game</th><th>When</th></tr></thead><tbody>%s</tbody>'
                    "</table></div>" % rows)
        else:
            body = "<p>No scores yet. Play the mode on a machine that joined this board.</p>"
        head, tail = _week_page(b) if b.get("week") else ("", "")
        out.append("<section><h1>%s</h1>%s<p>%s</p>%s</section>" % (
            e(b["title"]), head, "The best run of each machine. %d of %d machines have a score." % (
                len(b["entries"]), b["machines"]), body + tail))
    return _PAGE % {"title": e(boards[0]["title"] if len(boards) == 1 else "Mode boards"), "boards": "".join(out)}


def make_handler(boards, notify=lambda news: None):
    class Handler(BaseHTTPRequestHandler):
        server_version = "PAD-mode-board"
        timeout = 10                                    # a caller that sends nothing is dropped

        def log_message(self, fmt, *args):              # the server's own lines, not one per request
            pass

        def _send(self, status, body=b"", ctype="text/plain; charset=utf-8"):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if not boards.allowed(self.client_address[0]):
                return self._send(429, b"too many posts, try again in a minute\n")
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if not 0 < n <= BODY_MAX:
                return self._send(400, b"a post has a body of up to 4 KB\n")
            try:
                body = self.rfile.read(n)
            except OSError:                             # it stopped halfway: nobody to answer
                self.close_connection = True
                return None
            status, words, news = boards.take(body, self.headers.get("X-PAD-Sign"))
            print("%s %s %d: %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), self.client_address[0], status, words),
                  flush=True)
            self._send(status, (words + "\n").encode("utf-8"))
            if news:
                notify(news)
            return None

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                return self._send(200, page(boards.public()).encode("utf-8"), "text/html; charset=utf-8")
            m = re.match(r"/board/([0-9a-f]{16})\.json\Z", path)
            b = boards.public(m.group(1)) if m else None
            if b:
                return self._send(200, json.dumps(b, indent=1).encode(), "application/json")
            m = re.match(r"/board/([0-9a-f]{16})/week\.txt\Z", path)
            text = boards.week_text(m.group(1)) if m else None
            if text:
                return self._send(200, text.encode("utf-8"))
            return self._send(404, b"not here\n")
    return Handler


class Notifier:
    """Tells Discord about a new leader, off the request's thread."""

    def __init__(self, webhook=None, post=discord_post):
        self.webhook, self.post = webhook, post

    def __call__(self, news):
        if not self.webhook or not news:
            return None
        t = threading.Thread(target=self._send, args=(news,), daemon=True)
        t.start()
        return t

    def _send(self, text):
        ok, why = self.post(self.webhook, text, None)
        print("discord: %s" % ("posted" if ok else "not posted - %s" % why), flush=True)


def serve(paths, port=8091, state_path=None, webhook=None, host="0.0.0.0"):
    boards = Boards(paths, state_path)
    httpd = ThreadingHTTPServer((host, port), make_handler(boards, Notifier(webhook)))
    for b in boards.boards.values():
        print("mode board: %s, %d machine(s)" % (b["title"], len(b["machines"])), flush=True)
    print("mode board: listening on %s:%d%s" % (host, httpd.server_address[1],
                                               ", telling Discord" if webhook else ""), flush=True)
    return httpd, boards


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m pinball_decryptor.mode_board_server",
                                 description="The mode board server: the best run of each machine on a shared mode.")
    ap.add_argument("--board", action="append", required=True,
                    help="the board file (the app's Network tab, Start a board); give it again for another board")
    ap.add_argument("--port", type=int, default=8091)
    ap.add_argument("--host", default="0.0.0.0", help="the address to listen on (every one by default)")
    ap.add_argument("--state", help="where the scores are kept between runs (default: beside the first board file)")
    ap.add_argument("--webhook", help="a Discord channel's webhook address, to tell it about a new leader")
    ap.add_argument("--remove", metavar="MACHINE", help="clear this machine's score from the board, then stop")
    a = ap.parse_args(argv)
    try:
        if a.remove:
            for p in a.board:
                print("mode board: cleared %s from %s" % (clear_machine(p, a.remove), os.path.basename(p)))
            return 0
        httpd, _boards = serve(a.board, a.port, a.state or os.path.splitext(a.board[0])[0] + ".state.json",
                               a.webhook, a.host)
    except BoardError as e:
        ap.exit(2, "mode board: %s\n" % e)
    except OSError as e:
        ap.exit(2, "mode board: could not listen on port %d: %s\n" % (a.port, e.strerror or e))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
