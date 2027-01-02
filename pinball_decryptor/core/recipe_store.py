"""How a file the user put together in the app was made, kept in the project beside the file, so that it can be opened and
changed again: the Cutting room's clips (PAD-2667) and the Mix desk's sounds (PAD-2780).

A *recipe* is ``{"v": 1, <lane>: [part, ...], ...}``, and every part names the file it is from in ``source``.  The index in
the folder holds the recipe of each file made there, and for each slot the work that was not used yet (its *draft*).
"""

import json
import os
import threading

from .atomic_file import write_json_atomic


class RecipeStore:
    def __init__(self, folder, index, made, lanes=("parts",)):
        """*folder*: the project's folder for these files.  *index*: the index's file name in it, and *made* the key in it
        that holds the finished files' recipes.  *lanes*: the recipe's lists of parts."""
        self.name, self.index_name, self.made, self.lanes = folder, index, made, tuple(lanes)
        self._lock = threading.Lock()

    def folder(self, project):
        return os.path.join(project, self.name)

    def _index(self, project):
        try:
            with open(os.path.join(self.folder(project), self.index_name), encoding="utf-8") as f:
                got = json.load(f)
        except (OSError, ValueError):
            got = {}
        got = got if isinstance(got, dict) else {}
        return {k: dict(got[k]) if isinstance(got.get(k), dict) else {} for k in (self.made, "drafts")}

    def _put(self, project, change):
        folder = self.folder(project)
        with self._lock:
            index = self._index(project)
            change(index)
            os.makedirs(folder, exist_ok=True)
            index[self.made] = {k: v for k, v in index[self.made].items() if os.path.isfile(os.path.join(folder, k))}
            write_json_atomic(os.path.join(folder, self.index_name), dict(index, v=1), ensure_ascii=False)

    def has_parts(self, recipe):
        return bool(recipe) and any(recipe.get(lane) for lane in self.lanes)

    def _kept(self, project, recipe):
        """*recipe* as it is stored: a source inside the project moves along with it."""
        def one(source):
            try:
                inside = os.path.relpath(source, os.path.abspath(project))
            except ValueError:                              # on another drive
                return source
            return source if inside.split(os.sep)[0] == os.pardir else inside.replace(os.sep, "/")
        return {"v": 1, **{lane: [dict(p, source=one(os.path.abspath(p["source"]))) for p in recipe.get(lane) or ()]
                           for lane in self.lanes}}

    def _back(self, project, recipe):
        try:
            out = {lane: [dict(p, source=os.path.normpath(os.path.join(project, p["source"]))) for p in recipe.get(lane) or ()]
                   for lane in self.lanes}
        except (AttributeError, TypeError, KeyError, ValueError):
            return None
        return {"v": 1, **out} if self.has_parts(out) else None

    def find(self, project, path):
        """The recipe of the file *path* when it was made here for *project*, or None.  Its sources may be gone."""
        here = os.path.normcase(os.path.abspath(path))
        if os.path.dirname(here) != os.path.normcase(os.path.abspath(self.folder(project))):
            return None
        return self._back(project, self._index(project)[self.made].get(os.path.basename(path)))

    def remember(self, project, path, recipe):
        """Note that the file *path* was made from *recipe*."""
        self._put(project, lambda index: index[self.made].__setitem__(os.path.basename(path), self._kept(project, recipe)))

    def draft(self, project, rel):
        """The work on the slot *rel* that was not used yet, or None."""
        return self._back(project, self._index(project)["drafts"].get(rel))

    def save_draft(self, project, rel, recipe):
        """Keep the work on the slot *rel*; None, or a recipe with no parts, forgets it."""
        there = self.has_parts(recipe)

        def change(index):
            if there:
                index["drafts"][rel] = self._kept(project, recipe)
            else:
                index["drafts"].pop(rel, None)
        if there or os.path.isfile(os.path.join(self.folder(project), self.index_name)):
            self._put(project, change)

    def claim(self, project, name, ext):
        """A new, empty file for the slot called *name*: its path.  No file that is there already is touched: a slot may be
        using it."""
        folder, n = self.folder(project), 1
        os.makedirs(folder, exist_ok=True)
        while True:
            path = os.path.join(folder, "%s%s%s" % (name, "" if n == 1 else " %d" % n, ext))
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return path
            except FileExistsError:
                n += 1
