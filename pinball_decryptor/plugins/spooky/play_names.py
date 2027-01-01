"""Which project file a sound or clip the game played is, for the Emulate tab's Sound and video log (PAD-2754).

Most titles play files the project has under the same name. Two do not:

* Looney Tunes (Godot): a sound is extracted under the name of the engine's own copy,
  ``<name>-<md5 of the res:// path>``, so that is what the path becomes.
* Beetlejuice puts the sort of sound in front of each name as it loads it: ``sfx_pop_3`` is the project's ``pop_3``."""
import hashlib
import re

from ...core import play_log


class Names(play_log.Files):
    def find(self, kind, path):
        path = str(path or "")
        if path.startswith("res://"):
            copy = "%s-%s" % (path.rsplit("/", 1)[-1].lower(), hashlib.md5(path.encode("utf-8")).hexdigest())
            for rel in self._stem.get((kind, copy), ()):
                return rel, False
        rel, several = super().find(kind, path)
        if kind == "sound" and not rel and not several:
            return super().find(kind, re.sub(r"(^|/)(sfx|voice|music)_(?=[^/]*$)", r"\1", path))
        return rel, several

    def resolve(self, kind, ev):
        out = super().resolve(kind, ev)
        path = str(ev.get("f") or "")
        if path.startswith("res://"):
            name = path.rsplit("/", 1)[-1]
            out["name"] = name.rsplit(".", 1)[0] or out["name"]        # without the engine copy's hash
        return out
