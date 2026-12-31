"""PAD-2711: "My blocks" on the Modes tab's Blocks page, for every maker whose modes are made of blocks. The rules are
core/my_blocks.py's; here are the project's folder of modes, the saves and the files.

*page* is the page's own name, as in modes_bot_pages.py ("stern" for Spike 2 and Spike 3)."""
import copy
import os

from ..core import my_blocks as MY
from ..plugins.stern import block_modes as BM
from ..plugins.stern import mode_project as MP
from .modes_bot_pages import PORTS_OF, modes_of
from .modes_share import _safe_name
from .tabs.base import rpc

FILE_TYPES = [("My blocks", "*" + MY.FILE_SUFFIX), ("All files", "*.*")]


class _SternHome:
    """The modes of a Stern project."""

    def __init__(self, tab):
        self.project = tab.project()
        self.modes = tab._blocks_modes() if self.project else []
        self.folder = MP.modes_dir(self.project) if self.project else ""

    def read(self, key):
        return BM.load(self.project, key)

    def write(self, key, program):
        BM.save(self.project, key, program)


class _MakerHome:
    """The modes of one game of another maker."""

    def __init__(self, tab, page):
        self.mod = modes_of(page)
        self.label = getattr(tab, "_%s_label" % page, None)
        self.folder = self.mod.title_dir(self.label) if self.label else ""
        self.modes = [(m["file"], m["name"]) for m in self.mod.list_modes(self.label)
                      if self.mod.mode_kind(self.label, m["file"]) == "blocks"] if self.label else []

    def read(self, key):
        return self.mod.read_blocks(self.label, key)

    def write(self, key, program):
        self.mod.save_blocks(self.label, key, program)


class MyBlocksMixin:
    _mine_others = ()

    def _mine_home(self, page):
        if page != "stern" and page not in PORTS_OF:     # parity: CGC, Pedretti and Spike 1 modes are forms, not blocks
            return None
        # parity: dispatch, a Stern project keeps its modes in the project, the others by game
        home = _SternHome(self) if page == "stern" else _MakerHome(self, page)
        return home if home.folder and os.path.isdir(home.folder) else None

    @staticmethod
    def _mine_programs(home, but=None):
        out = {}
        for key, _name in home.modes:
            if key != but:
                try:
                    out[key] = home.read(key)
                except (OSError, ValueError):
                    continue                    # its own row says it does not read
        return out

    def _mine_failed(self, what, e):
        self.toast("%s could not be saved: %s" % (what, e), "err")

    def _mine_keep(self, home, old, library):
        """The library written when it is not what it was."""
        if library != old:
            try:
                MY.save(home.folder, library)
            except OSError as e:
                self._mine_failed("Your blocks", e)

    def _mine_open(self, page, key, program):
        """The mode *key* is shown: ``(program, what the page offers of the user's blocks)``. The project's modes and
        its list of blocks are made to agree first (a mode may have come from elsewhere with blocks of its own). None
        where the maker's modes cannot use them."""
        home = self._mine_home(page)
        if home is None:
            return program, None
        programs = dict(self._mine_programs(home, but=key), **{key: program})
        programs = {k: programs[k] for k in dict([*home.modes, (key, "")]) if k in programs}      # as the page lists them
        old = MY.load(home.folder)
        library, changed = MY.settle(old, programs)
        self._mine_keep(home, old, library)
        names = dict(home.modes)
        for k, p in changed.items():
            programs[k] = p
            try:
                home.write(k, p)
            except (OSError, ValueError) as e:
                self._mine_failed(names.get(k, k), e)
        uses = {i: [names.get(k, k) for k in keys] for i, keys in MY.uses(programs, library).items()}
        return programs[key], {"page": page, "blocks": library, "uses": uses}

    def _mine_saved(self, page, key, program):
        """The page's *program* of the mode *key*, as it must be written. The blocks it carries go into the project's
        list, and into every other mode that uses one that changed (``_mine_others``, their keys)."""
        self._mine_others = []
        if not isinstance(program, dict) or not program.get(MY.KEY):
            return program
        home = self._mine_home(page)
        if home is None:
            return program
        program = MY.capture(copy.deepcopy(program))
        old = MY.load(home.folder)
        library = MY.merged(old, program[MY.KEY]) if program.get(MY.KEY) else old
        self._mine_keep(home, old, library)
        if library != old:
            for k, p in self._mine_programs(home, but=key).items():
                p, changed = MY.refreshed(p, library)
                if changed:
                    try:
                        home.write(k, p)
                        self._mine_others.append(k)
                    except (OSError, ValueError) as e:
                        self._mine_failed(dict(home.modes).get(k, k), e)
        return MY.embed(program, library)

    def _mine_show(self, page):
        """The open mode's page drawn again, with the list as it is now."""
        if page == "stern":     # parity: dispatch, each maker's page draws itself its own way
            self._refresh_list()
            return
        port = modes_of(page).load_port(getattr(self, "_%s_label" % page)) or {}
        getattr(self, "_%s_publish" % page)(blocks=getattr(self, "_%s_blocks_state" % page)(port))

    @rpc
    def my_block_delete(self, page, ident):
        """Take a block of the user's own out of the project; True when it is gone. One a mode uses stays."""
        home = self._mine_home(page)
        if home is None:
            return False
        library = MY.load(home.folder)
        block = next((d for d in library if d["id"] == ident), None)
        if block is None:
            return True
        names = dict(home.modes)
        used = [names[k] for k in MY.uses(self._mine_programs(home), library).get(ident, ())]
        used += ["your block " + d["name"] for d in library if d["id"] != ident and any(
            b.get("block") == ident for b in MY._calls(d["do"]))]
        if used:
            self.toast("%s is used in %s. Take it out there first." % (block["name"], ", ".join(used)), "warn")
            return False
        self._mine_keep(home, library, [d for d in library if d["id"] != ident])
        self._mine_show(page)
        return True

    @rpc
    def my_blocks_save_file(self, page, idents):
        """Blocks of the user's own into a file, for another project; its path."""
        home = self._mine_home(page)
        library = MY.load(home.folder) if home else []
        mine = [d for d in library if d["id"] in (idents or ())]
        if not mine:
            return None
        name = mine[0]["name"] if len(mine) == 1 else "my blocks"
        path = self.window.ask_save("my_blocks", "Save your blocks to a file", initialfile=_safe_name(name) + MY.FILE_SUFFIX,
                                    filetypes=FILE_TYPES, defaultextension=MY.FILE_SUFFIX)
        if not path:
            return None
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(MY.export_text(library, [d["id"] for d in mine]))
        except OSError as e:
            self._mine_failed(os.path.basename(path), e)
            return None
        self.toast("Saved %s" % os.path.basename(path), "ok")
        return path

    @rpc
    def my_blocks_load_file(self, page):
        """Blocks from a file into this project; how many."""
        home = self._mine_home(page)
        if home is None:
            return 0
        path = self.window.ask_open("my_blocks", "Load blocks from a file", FILE_TYPES)
        if not path:
            return 0
        try:
            with open(path, encoding="utf-8-sig") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError) as e:
            self.toast("That file could not be read: %s" % e, "err")
            return 0
        old = MY.load(home.folder)
        library, names, error = MY.import_text(old, text)
        if error:
            self.toast(error, "warn")
            return 0
        self._mine_keep(home, old, library)
        self._mine_show(page)
        self.toast("Loaded %s" % ", ".join(names), "ok")
        return len(names)
