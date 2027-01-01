"""Which project file a sound or clip the game played is, for the Emulate tab's Sound and video log (PAD-2754).

A clip is extracted at its own ``res://`` path. A sound is not: the Audio tab lists the editable copies, one flat
folder of ``<name>-<hash6>.wav``, so the path the game names is looked up the way Write finds it
(:meth:`.manufacturer.BOFManufacturer.game_paths`)."""
from ...core import play_log


class Names(play_log.Files):
    def __init__(self, project, mfr=None):
        super().__init__(project, mfr)
        self._res = {}
        if project and mfr is not None:
            self._res = {res.lower(): rel for rel, res in mfr.game_paths(project).items()}

    def find(self, kind, path):
        if kind == "sound" and str(path).startswith("res://"):
            return self._res.get(path[6:].lower(), ""), False
        return super().find(kind, path)

    def resolve(self, kind, ev):
        out = super().resolve(kind, ev)
        name = str(ev.get("f") or "").rsplit("/", 1)[-1]
        out["name"] = name.rsplit(".", 1)[0] or out["name"]        # the game's own name, without the copy's hash
        return out
