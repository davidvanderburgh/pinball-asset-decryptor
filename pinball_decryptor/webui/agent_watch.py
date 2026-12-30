"""What an AI agent's call changed, so the window can show it where it lives (PAD-2671).

An agent's call comes in marked (``by: "agent"``, mcp.py). :class:`Watch` looks at the state of the tab the call is for,
before and after it, and makes a "deed" of what differs:

  {seq, ns, kind: "change" | "read", keys, n, label, was, now, field, sub, sel, digest, panel}

``ns`` is the tab it shows on, ``keys`` what the page finds the rows by (``static/js/core/agentmark.js``), ``n`` how many
there are in all, ``was`` / ``now`` the value in words when it is one row's. The agent panel ties a deed to its chat line
by ``digest`` and tells the page (``tabs/agent_panel.py``).

Only what a person sets counts: a scan, a filter, a sort or a pick changes what is listed and not what is chosen. So a
value has to differ on a row that was there before and still is; a row that came or went counts only in lists the user
makes (``made``). A page's own call goes by without a look.
"""

import logging
import re
import threading
import time

from ..core.agent_drivers import call_digest
from .modes_blockwatch import OTHER_PAGES

log = logging.getLogger(__name__)

#: keys a deed carries; the rest are only counted
MOST_KEYS = 60
#: how long, and how often (seconds), a change is waited for that a worker makes after the call has returned
LATE_S = 1.0
LATE_STEP_S = 0.1
#: letters of a value or a name
MOST_WORDS = 80

#: calls that only look or move the view (the part after the dot)
_LOOKS = re.compile(r"(scan|rescan|refresh|reload|select|sort|filter|search|find|open|reveal|show|play|stop|pause|preview|"
                    r"check|read|load|list|get|peaks|probe|close|cancel|export|save_as|copy_text)(_|$)")


class Rows:
    """A list of rows in a tab's state. *id*, *label*: the fields that name a row. *show*: the field a change is said by,
    *also*: others the user sets. *made*: the user makes the list, so a row more or less is a change. *none*: the word the
    list has for "nothing chosen". *placed*: a row is known by its place only, so one taken out moves the rest up."""

    def __init__(self, key, id, label="", show="", also=(), made=False, placed=False, none="", nothing=""):
        self.key, self.id, self.label = key, id, label or id
        self.fields = ((show,) if show else ()) + tuple(also)
        self.made, self.placed, self.none, self.nothing = made, placed, none, nothing

    def lists(self, state):
        if not self.key.endswith("*"):
            yield state.get(self.key)
            return
        for i in range(int(state.get("nchunks") or 0)):         # Images publishes its rows in pieces
            yield state.get(self.key[:-1] + str(i))

    def read(self, state, out):
        for rows in self.lists(state):
            if isinstance(rows, dict):                          # one level down: {"rows": [...]}
                rows = rows.get("rows")
            for i, r in enumerate(rows or ()):
                if not isinstance(r, dict):
                    continue
                rid = i if self.id is None else r.get(self.id)
                if rid is None:
                    continue
                out[rid] = (self, r.get(self.label), tuple(r.get(f) for f in self.fields))


class Flat:
    """Single values in a tab's state. *keys*: their names; one that holds a dict counts value by value ("cap_look.size").
    *names*: {key: (tab, its page)} for those that show on another tab. *within*: read only while this function of the
    state gives the same (the open mode, say)."""
    made = placed = False
    none = nothing = ""

    def __init__(self, *keys, names=None, prefix="", within=None):
        self.keys, self.names, self.prefix, self.within = keys, names or {}, prefix, within
        self.fields = ("",)

    def read(self, state, out):
        for key in self.keys:
            value = state.get(key)
            if value is None:
                continue
            place = (self.within(state),) if self.within else ()
            if isinstance(value, dict):
                for k, v in value.items():
                    if _SAID.search(str(k)):
                        continue
                    out[self.prefix + (k if self.prefix else key + "." + str(k))] = (self, "", (v,), *place)
            else:
                out[self.prefix + key] = (self, "", (value,), *place)


class Settings:
    """The Defaults tab: a setting is in the form, in the list of all of them, or in both."""
    made = placed = False
    none = nothing = ""
    fields = ("new", "value")

    def read(self, state, out):
        names = {r["name"]: r.get("label") for r in state.get("form") or () if isinstance(r, dict) and r.get("name")}
        values = state.get("values") or {}
        for name, value in values.items():
            out[name] = (self, names.get(name) or name, (value, value))
        for r in state.get("all") or ():
            name = r.get("name")
            out[name] = (self, names.get(name) or str(r.get("caption") or name).split("  (0x")[0],
                         (r.get("new") or r.get("value"), values.get(name)))


def _open_mode(state):
    sel = state.get("sel") or {}
    return (sel.get("slug"), sel.get("kind"))


#: the Modes tab's own switches that are shown on another tab: key -> (that tab, its page)
SWITCHES = {
    "coop_on": ("playopts", "coop"), "hand_on": ("playopts", "handicap"), "diff_on": ("playopts", "handicap"),
    "comp_on": ("playopts", ""), "idle_on": ("playopts", ""), "wqr_on": ("playopts", ""), "lampc_on": ("playopts", ""),
    "lampc_map": ("playopts", ""), "cvd_on": ("playopts", ""), "cvd_preset": ("playopts", ""), "spk_on": ("playopts", ""),
    "cap_on": ("playopts", ""), "cap_look": ("playopts", ""), "feed_on": ("network", "feed"),
}
_CHOOSE = dict(none="Choose…", nothing="Original")

#: tab -> what is the user's in its state. A tab that is not here lights its button only.
TABS = {
    "audio": [Rows("rows", "k", show="rep", also=("lvl", "loop", "keep", "md", "tn"), **_CHOOSE)],
    "video": [Rows("rows", "rel", "name", "rep", ("col", "k", "ff", "var_paths", "modes"), **_CHOOSE),
              Flat("trim", "no_conversion", "best_quality")],
    "images": [Rows("rows_*", "r", show="p", also=("k", "c"), **_CHOOSE), Flat("keep_size")],
    "text": [Rows("rows", None, "o", "n")],
    "color": [Flat("gamma", "gain", "lift", "saturation", "brightness", "contrast", "ranges", "curves", "screen_follow",
                   "screen_look", within=lambda s: (s.get("mode"), str((s.get("file") or {}).get("rel")), s.get("theme_look")))],
    "modes": [Rows("rows", "slug", "name", also=("name",), made=True),
              Flat("form", prefix="f:", within=_open_mode),
              Flat("awards", prefix="award:", within=_open_mode), Flat("shots_on", within=_open_mode), Flat(*SWITCHES, names=SWITCHES)],
    "vmodes": [Rows("modes", "slug", "title", "title", made=True), Rows("sounds", "id", "file", "file", ("volume", "loop", "fade_s")),
               Rows("pictures", "id", "file", "file")],
    "defaults": [Settings()],
    "svcmenu": [Rows("settings", "key", "name", "on", ("value",))],
    "titleopts": [Rows("options", "key", "name", "on", ("value", "map", "cap_look"))],
    "pagemenu": [Rows("options", "key", "name", "on", ("value",))],
    "titlemenu": [Rows("rows", "key", "name", "name", ("label", "depth"), made=True), Flat("on")],
    "themes": [Rows("themes", "n", "name", "name", ("video_on", "video_name", "music", "dates", "enabled"), made=True, placed=True)],
    "attract": [Rows("seq", None, "label", "text", ("label", "seconds", "file", "hidden"), made=True, placed=True)],
    "lights": [Rows("shows", None, "name", "name", ("slot", "loop", "steps", "tracks"), made=True, placed=True)],
    "multiboot": [Rows("rows", "i", "title", "title", ("sub", "media", "music", "sound", "code", "scores", "modes"), made=True, placed=True)],
    "attractmenu": [Flat("startmenu", "game_text")],
    "playopts": [Flat("insider", "battle", "encounters", "flipper")],
    "network": [Flat("enabled", "public_keys", "share", "wifi_enabled", "wifi_band5", "buttons_enabled")],
}
#: the other makers' modes, one dict each in the Modes tab's state (Look._modes)
MAKERS = OTHER_PAGES

#: words in a playopts dict that say how something is and not what was picked
_SAID = re.compile(r"(_note|_kind|_tip|_shown|_locked|_ok|_why|^why|^note|^tip|^error|^rows|^busy|^state|^text)$")


def words(value):
    """A value as a person reads it, or "" when it has no short words."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "On" if value else "Off"
    if isinstance(value, float):
        return "%g" % value
    if isinstance(value, (int, str)):
        text = " ".join(str(value).split())
        return text if len(text) <= MOST_WORDS else text[:MOST_WORDS - 1] + "…"
    return ""


def changed_paths(before, after):
    """The paths in *after* that differ from *before*: undomark.js ``changedPaths`` in short. A block's own setting names
    the block, a new block names itself, one taken out names what stands where it was."""
    out = []

    def walk(a, b, path):
        if a == b:
            return
        if isinstance(a, list) and isinstance(b, list):
            if not any(isinstance(x, (dict, list)) for x in a + b):
                out.append(path)
                return
            head, tail = _ends(a, b)
            if head == len(b) - tail:
                out.append(path + [min(head, len(b) - 1)] if b else path)
                return
            for j in range(head, len(b) - tail):
                old = a[j] if len(a) == len(b) else None
                if isinstance(old, dict) and isinstance(b[j], dict) and \
                        (old.get("kind"), old.get("op")) == (b[j].get("kind"), b[j].get("op")):
                    walk(old, b[j], path + [j])
                else:
                    out.append(path + [j])
            return
        if isinstance(a, dict) and isinstance(b, dict):
            keys = [k for k in list(b) + [k for k in a if k not in b] if a.get(k) != b.get(k)]
            deep = [k for k in keys if isinstance(a.get(k), (dict, list)) and isinstance(b.get(k), (dict, list))]
            if path and len(deep) < len(keys):
                out.append(path)
            for k in keys:
                if k in deep:
                    walk(a[k], b[k], path + [k])
                elif not path:
                    out.append([k])
            return
        out.append(path)

    walk(before or {}, after or {}, [])
    return [p for p in out if p]


class Look:
    """What a tab held at one moment: the values only, not a copy of its rows."""

    def __init__(self, store, ns):
        self.rows, self.programs, self.place = {}, {}, {}
        with store._lock:                   # references, taken while nobody writes; store.namespace() would copy it all
            state = store._ns.get(ns) or {}
            for spec in TABS.get(ns, ()):
                spec.read(state, self.rows)
            if ns == "modes":
                self._modes(state)

    def _modes(self, state):
        code = state.get("code") or {}
        program = (code.get("blocks") or {}).get("program") if isinstance(code.get("blocks"), dict) else None
        if program is not None:
            self.programs[("modes", code.get("slug"))] = program
            self.place[("modes", code.get("slug"))] = {"slug": code.get("slug"), "kind": "code"}
        for maker in MAKERS:
            m = state.get(maker)
            if not isinstance(m, dict) or not m.get("on"):
                continue
            Rows("modes", "file", "name", also=("name",), made=True).read(m, self.rows)
            here = m.get("open")
            Flat("form", prefix="k:", within=lambda _s, h=here: h).read(m, self.rows)
            blocks = m.get("blocks")
            if isinstance(blocks, dict) and blocks.get("program") is not None:
                self.programs[(maker, here)] = blocks["program"]
                self.place[(maker, here)] = {"maker": maker, "file": here}


def _ends(a, b):
    """How many entries two lists share at their start, and at their end."""
    head = tail = 0
    while head < min(len(a), len(b)) and a[head] == b[head]:
        head += 1
    while tail < min(len(a), len(b)) - head and a[-1 - tail] == b[-1 - tail]:
        tail += 1
    return head, tail


def differs(ns, before, after):
    """The deed's fields for what is different between two looks at tab *ns*, or None."""
    for key, program in after.programs.items():
        if key in before.programs and before.programs[key] != program:
            paths = changed_paths(before.programs[key], program)
            if paths:
                return _deed("modes", paths, sel=after.place[key], label=words(program.get("name")), blocks=True)
    moved, gone = [], []
    placed = [rid for rid in after.rows if after.rows[rid][0].placed]
    if placed or any(r[0].placed for r in before.rows.values()):
        old = [rid for rid in before.rows if before.rows[rid][0].placed]
        head, tail = _ends([before.rows[r][1:] for r in old], [after.rows[r][1:] for r in placed])
        same_length = len(old) == len(placed)
        moved = [(rid, before.rows[old[i]] if same_length else None, after.rows[rid])
                 for i, rid in enumerate(placed) if head <= i < len(placed) - tail]
        gone = [before.rows[r] for r in old[head:len(old) - tail]] if len(placed) < len(old) and not moved else []
    for rid, now in after.rows.items():
        was = before.rows.get(rid)
        if now[0].placed:
            continue
        if was is None:
            if now[0].made:
                moved.append((rid, None, now))
        elif now[2] != was[2] and now[3:] == was[3:]:
            moved.append((rid, was, now))
    if not moved:
        gone = gone or [was for rid, was in before.rows.items() if was[0].made and not was[0].placed and rid not in after.rows]
        return _deed(ns, [], n=len(gone), label=words(gone[0][1])) if gone else None
    rid, was, now = moved[0]
    spec, label = now[0], words(now[1])
    deed = _deed(ns, [m[0] for m in moved], label=label)
    place = getattr(spec, "names", {}).get(str(rid).split(".")[0])
    if place:
        deed["ns"], deed["sub"] = place
    if len(moved) == 1 and was is not None:
        for i, field in enumerate(spec.fields):
            if now[2][i] != was[2][i]:
                said = [spec.nothing if v in (None, "", spec.none) else words(v) for v in (was[2][i], now[2][i])]
                if said[0] != said[1]:
                    deed.update(was=said[0], now=said[1], field=field)
                break
    if ns == "modes" and str(rid).startswith(("f:", "award:", "shots_on")) and now[3:]:
        deed["sel"] = {"slug": now[3][0], "kind": now[3][1]}
    return deed


def _deed(ns, keys, n=0, label="", sel=None, blocks=False):
    return {"ns": ns, "kind": "change", "keys": keys[:MOST_KEYS], "n": n or len(keys), "label": label, "was": "", "now": "",
            "field": "", "sub": None, "sel": sel, "blocks": blocks}


def _seen(ns, keys=(), label=""):
    return dict(_deed(ns, list(keys), n=1, label=label), kind="read")


class Watch:
    """Stands between the agents' calls and the registry. *tell(deed)* hears of each deed, on any thread."""

    def __init__(self, store, tell, tabs, later, refused=lambda method, args: ""):
        self.store, self.tell, self.refused = store, tell, refused      # refused(method, args): why it may not, or ""
        self.tabs = tabs                    # () -> the tabs in the window
        self.later = later                  # (seconds, fn): run it then, on the app's loop
        self._lock = threading.Lock()
        self._open = []                     # the calls whose change may still come
        self._told = []                     # (when, ns, key, value) of late, so two calls at once don't both claim it

    # -- one call -------------------------------------------------------------------
    @staticmethod
    def tab_of(method, args):
        """The tab a call is for, "" for none."""
        ns, _dot, name = method.partition(".")
        if ns == "ui":
            return str(args[0]) if name == "set" and args else ""
        return ns

    def run(self, payload, dispatch):
        """*dispatch(payload)*'s answer. Nothing that goes wrong here may cost the agent its call."""
        method, args = str(payload.get("m") or ""), list(payload.get("a") or [])
        kwargs = payload.get("k") or {}
        try:
            if method == "agent.hello":
                return dispatch(payload)
            why = self.refused(method, args)
            if why:
                return {"ok": False, "error": why}
            self._settle()
            if method in ("agent.state", "agent.search"):
                return self._reading(payload, dispatch, method, args)
            ns = "" if method.startswith("agent.") else self.tab_of(method, args)
            if not ns or ns not in self.tabs():
                return dispatch(payload)
            digest = call_digest(method, args, kwargs)
            about = [ns] + (["modes"] if ns == "playopts" else ["playopts"] if ns == "modes" else [])
            before = {n: Look(self.store, n) for n in about}
        except Exception:                               # noqa: BLE001
            log.exception("watching %s", method)
            return dispatch(payload)
        entry = {"ns": ns, "before": before, "start": time.monotonic(), "digest": digest, "panel": bool(payload.get("panel")),
                 "late": not _LOOKS.match(method.partition(".")[2]), "mine": False}
        answer = dispatch(payload)
        try:
            if not answer.get("ok"):
                return answer
            if not entry["late"]:
                self._say(entry, _seen(ns))
            elif not self._find(entry):
                entry["until"] = time.monotonic() + LATE_S
                with self._lock:
                    self._open.append(entry)
                self.later(LATE_STEP_S, lambda: self._again(entry))
        except Exception:                               # noqa: BLE001
            log.exception("watching %s", method)
        return answer

    def _reading(self, payload, dispatch, method, args):
        answer = dispatch(payload)
        try:
            ns = str(args[0]) if args else ""
            if answer.get("ok") and ns in self.tabs():
                entry = {"digest": call_digest(method, args, payload.get("k") or {}), "panel": bool(payload.get("panel"))}
                keys, label = self._hit(ns, answer.get("r")) if method == "agent.search" else ([], "")
                self._say(entry, _seen(ns, keys, label))
        except Exception:                               # noqa: BLE001
            log.exception("watching %s", method)
        return answer

    @staticmethod
    def _hit(ns, result):
        """The row a search found, when it is one."""
        rows = result.get("rows") if isinstance(result, dict) else result
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            return [], ""
        row = rows[0].get("row") if isinstance(rows[0].get("row"), dict) else rows[0]
        for spec in TABS.get(ns, ()):
            if isinstance(spec, Rows) and spec.id and row.get(spec.id) is not None:
                return [row[spec.id]], words(row.get(spec.label))
        return [], ""

    # -- what it changed --------------------------------------------------------------
    def _find(self, entry):
        for ns, was in entry["before"].items():
            now = Look(self.store, ns)
            deed = differs(ns, was, now)
            if deed is None:
                continue
            deed = self._not_told(entry, ns, deed, now)
            if deed is not None:
                self._say(entry, deed)
                return True
        return False

    def _not_told(self, entry, ns, deed, now):
        """*deed* without what another call made at the same time has been given already."""
        value = lambda k: repr(now.rows[k][2]) if not isinstance(k, list) and k in now.rows else repr(deed["keys"])    # noqa: E731
        with self._lock:
            self._told = [t for t in self._told if time.monotonic() - t[0] < 60]
            told = {(n, k, v) for at, n, k, v in self._told if at >= entry["start"]}
            keys = [k for k in deed["keys"] if (ns, str(k), value(k)) not in told]
            if deed["keys"] and not keys:
                return None
            at = time.monotonic()
            self._told += [(at, ns, str(k), value(k)) for k in keys]
        if len(keys) < len(deed["keys"]):
            deed = dict(deed, keys=keys, n=deed["n"] - (len(deed["keys"]) - len(keys)), was="", now="")
        return deed

    def _say(self, entry, deed):
        self.tell(dict(deed, digest=entry["digest"], panel=entry["panel"]))

    def _again(self, entry):
        with self._lock:
            if entry not in self._open:
                return
        try:
            if self._find(entry):
                self._close(entry)
            elif time.monotonic() >= entry["until"]:
                if self._close(entry):
                    self._say(entry, _seen(entry["ns"]))
            else:
                self.later(LATE_STEP_S, lambda: self._again(entry))
        except Exception:                               # noqa: BLE001
            self._close(entry)
            log.exception("watching a call")

    def _close(self, entry):
        with self._lock:
            if entry not in self._open:
                return False
            self._open.remove(entry)
        return True

    def _settle(self):
        """Another call begins: what the earlier ones changed is looked for now, or it would pass for this one's."""
        for entry in list(self._open):
            if self._close(entry) and not self._find(entry):
                self._say(entry, _seen(entry["ns"]))

    def page_call(self, method, args):
        """The person at the window did something: a change on that tab from here on is theirs."""
        ns = self.tab_of(str(method or ""), list(args or []))
        for entry in [e for e in list(self._open) if ns in e["before"]]:
            if self._close(entry) and not self._find(entry):
                self._say(entry, _seen(entry["ns"]))

    @property
    def waiting(self):
        return bool(self._open)
