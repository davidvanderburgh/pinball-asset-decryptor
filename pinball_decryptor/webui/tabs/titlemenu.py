"""Start menu for the makers whose modes are kept with a title.cfg (PAD-2372): the practice menu both flipper buttons
open in attract, its lines put in order, in folders, renamed or left off, and how long it waits. Jersey Jack, Spooky,
Pinball Brothers, Barrels of Fun, American Pinball and Dutch Pinball.

The menu itself is core/practice_layout.py; what a title can put on it is plugins/title_store.practice_menu. Stern's
tab of the same name is attractmenu.py, over that game's own menu."""

from .base import rpc
from ..title_tab import TitleTab, NEED_MODE
from ...core import practice_layout as PL
from ...plugins import title_store

INTRO = "The menu a player opens before a game to practice one mode. Put its lines in order, in folders, or leave some off."
#: seconds both flipper buttons are held to open it
HOLD = {"jjp": "1 second"}                                  # parity: its runtime took GNR's own hold, before the others
#: these draw the lines as a list, the rest one line at a time (their boards' screens are small, or one text line)
LISTS = {"jjp": 12, "pb": 12}
WORDS = {"practice_count": "The countdown", "practice_title": "The heading", "practice_normal": "The first line"}


class StartMenuTitleTab(TitleTab):
    ns = "titlemenu"
    key = "Start Menu Title"
    label = "Start menu"
    group = "Make"
    icon = "list"

    def __init__(self, window):
        super().__init__(window)
        self.set(intro=INTRO, label="", rows=[], unused=[], items=[], why="", error="")

    # -- what the page shows
    def _open(self):
        """``(MJ, cfg, candidates, group, rows)`` of the title that is open."""
        maker, SM, label, _card = self.need()
        MJ, cfg = title_store.checker(), SM.read_title(label)
        why, cands, group = title_store.practice_menu(maker, label, cfg)
        if why:
            raise ValueError(why)
        return MJ, cfg, cands, group, PL.editable(PL.rows(MJ, cfg.get("practice_row")), cands, group)

    def extra(self, maker, SM, label, cfg, engine):
        why, cands, group = title_store.practice_menu(maker, label, cfg)
        if why:
            return {"why": why, "rows": [], "unused": [], "items": []}
        MJ = title_store.checker()
        got = PL.rows(MJ, cfg.get("practice_row"))
        rows = PL.editable(got, cands, group)
        shown = PL.shown(rows)
        for r in rows:
            above = None if r["hide"] else PL.folder_above(rows, r["key"])
            r["above"] = above["label"] if above else ""
        for n, r in enumerate(shown):
            r["empty"] = r["kind"] == "folder" and (n + 1 == len(shown) or shown[n + 1]["depth"] <= r["depth"])
        items = PL.preview(rows, cands, group)
        # parity: JJP's menu began as its game types' own, and keeps their words; the rest take them with a game type on it
        types = maker == "jjp" or any(c[0] == "type" for c in cands)
        title, normal = "GAME TYPE" if types else MJ.PRACTICE_HEADING, "NORMAL GAME"
        if types:
            title, normal = cfg.get("game_type_title") or title, cfg.get("game_type_normal") or normal
        folders = any(i["kind"] == "folder" for i in items)
        hint = (cfg.get("game_type_hint") or "").strip() if types else ""
        hint = "" if hint.lower() == "none" else hint or (PL.HINT_FOLDERS if folders else PL.HINT)
        return {"why": "", "rows": shown, "unused": [r for r in rows if r["hide"]], "items": items,
                "on": (cfg.get("practice") or "").strip().lower() in ("on", "yes", "1", "true"),
                "title": cfg.get("practice_title") or title, "title_own": cfg.get("practice_title") or "",
                "normal": cfg.get("practice_normal") or normal, "normal_own": cfg.get("practice_normal") or "",
                "title_default": title, "normal_default": normal,
                "count": MJ.practice_count(cfg.get("practice_count") or ""), "count_range": list(MJ.PRACTICE_COUNT),
                "hint": hint,
                "back": PL.BACK, "group": group, "list": LISTS.get(maker, 0), "maker": maker, "name_max": MJ.PRACTICE_NAME,
                "hold": HOLD.get(maker, "1.5 seconds"), "edited": any((cfg.get(k) or "").strip() for k in PL.KEYS),
                "own": sum(c[0] != "game" for c in cands)}

    # -- saving
    def _put(self, **values):
        """title.cfg's practice_* keys set, each checked as the Write checks it."""
        maker, SM, label, _card = self.need()
        MJ, cfg = title_store.checker(), SM.read_title(label)
        for k, v in values.items():
            v = "%s" % (v if v is not None else "")
            for line in v.splitlines() if k == "practice_row" else ():
                bad = MJ.parse_practice_row(line)[0]
                if bad:
                    raise ValueError(bad)
            if k == "practice_row" and len(v.splitlines()) > MJ.PRACTICE_ROWS_MAX:
                raise ValueError("the menu holds %d lines at most" % MJ.PRACTICE_ROWS_MAX)
            bad = MJ.check_value({"practice_count": "practice_count"}.get(k, "practice_text"), v) \
                if k in WORDS else None
            if bad:
                raise ValueError("%s %s" % (WORDS[k], bad))
            cfg[k] = v.strip()
        SM.write_title(label, cfg)
        self.publish()
        self._modes().title_changed(label)
        return True

    def _try(self, fn):
        try:
            return fn()
        except ValueError as e:
            text = str(e)
            self.publish(text[:1].upper() + text[1:] + ("" if text.endswith(".") else "."))
            return False

    def _edit(self, change):
        """The rows as they are, through *change*, back to title.cfg."""
        def go():
            rows = self._open()[4]
            new = change(rows)
            return True if new == rows else self._put(practice_row=PL.text(new))
        return self._try(go)

    # -- the page's calls
    @rpc
    def set_practice(self, on):
        return self.put_option("practice", "on" if on else "")

    @rpc
    def set_rows(self, text):
        """The whole menu at once, as title.cfg's lines."""
        return self._try(lambda: self._put(practice_row=text))

    @rpc
    def set_count(self, seconds):
        return self._try(lambda: self._put(practice_count=str(seconds).strip()))

    @rpc
    def set_title(self, text=""):
        return self._try(lambda: self._put(practice_title=(text or "").strip()))

    @rpc
    def set_normal(self, text=""):
        return self._try(lambda: self._put(practice_normal=(text or "").strip()))

    @rpc
    def reset(self):
        return self._try(lambda: self._put(**{k: "" for k in PL.KEYS}))

    @rpc
    def move(self, key, by, after):
        """Dropped beside *by*. On itself, or among its own rows: back where it was, with nothing to say."""
        if not by or key == by:
            return False
        rows = self._open()[4]
        n = next((i for i, r in enumerate(rows) if r["key"] == key), None)
        if n is not None and any(r["key"] == by for r in rows[n:PL._end(rows, n)]):
            return False
        return self._edit(lambda r: PL.move(r, key, by, bool(after)))

    @rpc
    def step(self, key, way):
        return self._edit(lambda r: PL.step(r, key, -1 if int(way) < 0 else 1))

    @rpc
    def into(self, key):
        return self._edit(lambda r: PL.into(r, key))

    @rpc
    def out(self, key):
        return self._edit(lambda r: PL.out_of(r, key))

    @rpc
    def leave_off(self, key):
        return self._edit(lambda r: PL.leave_off(r, key))

    @rpc
    def put_back(self, key):
        return self._edit(lambda r: PL.put_back(r, key))

    @rpc
    def rename(self, key, name=""):
        """A line's own name; blank is the mode's own again."""
        name = (name or "").strip()

        def change(rows):
            out = [dict(r) for r in rows]
            r = out[PL._at(out, key)]
            if r["kind"] == "folder" and not name:
                raise ValueError("a folder needs a name")
            r["name"] = "" if r["kind"] != "folder" and name == r["label"] else name
            return out
        return self._edit(change)

    @rpc
    def add_folder(self, name="FOLDER"):
        def change(rows):
            used, want, n = {r["name"].upper() for r in rows if r["kind"] == "folder"}, (name or "FOLDER").strip(), 1
            while (want if n == 1 else "%s %d" % (want, n)).upper() in used:
                n += 1
            return PL.add_folder(rows, want if n == 1 else "%s %d" % (want, n))
        return self._edit(change)

    @rpc
    def add_game(self, name):
        name = (name or "").strip().upper()
        name = name[len("PRACTICE:"):].strip() if name.startswith("PRACTICE:") else name

        def change(rows):
            if not name:
                raise ValueError("type the mode's name first")
            if any(r["kind"] == "game" and r["id"].upper() == name for r in rows):
                raise ValueError("%s is on the list already" % name)
            return PL.add_game(rows, name)
        return self._edit(change)

    @rpc
    def refresh(self):
        self.publish()
        return True


TAB = StartMenuTitleTab
