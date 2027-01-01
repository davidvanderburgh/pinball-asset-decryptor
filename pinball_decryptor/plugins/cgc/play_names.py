"""Which project file a sound the game played is, for the Emulate tab's Sound and video log (PAD-2754).

Medieval Madness, Monster Bash and Attack from Mars name their recordings as the project does. Two do not:

* Cactus Canyon's recordings are in one library, and the project has each as ``new_audio/<number>_<name>.wav``: the
  log has the number.
* Pulp Fiction reads each out of a sound bank. The log has the place in the bank, and the manifest Extract writes
  beside a bank's sounds says where each of them is."""
import glob
import json
import os

from ...core import play_log


class Names(play_log.Files):
    NUMBERED = "new_audio"      #: the folder whose files are named by their number in the library

    def __init__(self, project, mfr=None):
        super().__init__(project, mfr)
        self._banks = {}
        self._numbers = {}
        for (kind, _stem), rels in self._stem.items():
            for rel in rels:
                folder, _s, name = rel.replace("\\", "/").rpartition("/")
                if kind == "sound" and folder.rsplit("/", 1)[-1] == self.NUMBERED and name[:4].isdigit():
                    self._numbers[int(name[:4])] = rel

    def _bank(self, path):
        """``[(first byte, last byte, file name)]`` of the sounds in the bank *path*, by the project's manifest."""
        stem = os.path.splitext(os.path.basename(path))[0]
        if stem not in self._banks:
            out = []
            for p in glob.glob(os.path.join(glob.escape(self.project or "."), "**", glob.escape(stem) + ".manifest.json"),
                               recursive=True)[:1]:
                try:
                    with open(p, encoding="utf-8") as f:
                        for b in json.load(f).get("buffers") or ():
                            at = int(b["bnk_offset_hex"], 16)
                            out.append((at, at + int(b["compressed_size_bytes"]), b["wav_filename"] or ""))
                except (OSError, ValueError, KeyError, TypeError):
                    out = []
            self._banks[stem] = out
        return self._banks[stem]

    def resolve(self, kind, ev):
        path, at = str(ev.get("f") or ""), ev.get("at")
        if path.endswith(".bnk") and isinstance(at, int):
            name = next((n for a, b, n in self._bank(path) if a <= at < b), "")
            return super().resolve(kind, dict(ev, f="%s/%s" % (path[:-4], name) if name else path))
        rel = self._numbers.get(ev.get("id")) if kind == "sound" and path and "/" not in path else None
        if rel:
            return {"name": os.path.splitext(path)[0], "rel": rel}
        return super().resolve(kind, ev)
