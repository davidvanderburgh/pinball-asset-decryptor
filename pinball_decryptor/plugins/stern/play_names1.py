"""Which project file a sound a Spike 1 game played is, for the Emulate tab's Sound and video log (PAD-2754).

Extract names a recording by its number in the game's list, ``idx0021`` (``idx0021-t2`` for its second track), with words
or a length beside it: the number is what counts. The log's line has the recording's own name, which the rig looked up by
its place in image.bin, or on the 2012 home models the number itself."""
import os

from ...core import play_log
from .spike1 import parse_wav_stem


class Names(play_log.Files):
    def __init__(self, project, mfr=None):
        super().__init__(project, mfr)
        self._numbers = {}
        for (kind, stem), rels in self._stem.items():
            got = parse_wav_stem(stem) if kind == "sound" else None
            if got:
                self._numbers.setdefault(got, []).extend(rels)

    def resolve(self, kind, ev):
        stem = os.path.splitext(os.path.basename(str(ev.get("f") or "")))[0]
        want = (ev["id"], 0) if isinstance(ev.get("id"), int) else parse_wav_stem(stem)
        rels = self._numbers.get(want) or []
        if kind == "sound" and len(rels) == 1:
            return {"name": os.path.splitext(rels[0].rsplit("/", 1)[-1])[0], "rel": rels[0]}
        if isinstance(ev.get("id"), int):
            return {"name": "idx%04d" % ev["id"], "rel": ""}
        return super().resolve(kind, ev)
