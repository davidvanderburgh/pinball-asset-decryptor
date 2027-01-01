"""Which project file a sound a Stern SAM game played is, for the Emulate tab's Sound and video log (PAD-2754).

Extract names a recording by its place in the game file, ``idx0021``, with words or a length beside it: the number is
what counts. A song the game keeps in pieces is ``song03 - sound0012``, by its sound number."""
import os

from ...core import play_log
from .sam_audio import parse_song_stem, parse_wav_stem


class Names(play_log.Files):
    def __init__(self, project, mfr=None):
        super().__init__(project, mfr)
        self._numbers, self._songs = {}, {}
        for (kind, stem), rels in self._stem.items():
            if kind == "sound":
                song = parse_song_stem(stem)
                n = parse_wav_stem(stem) if song is None else song
                if n is not None:
                    (self._numbers if song is None else self._songs).setdefault(n, []).extend(rels)

    def resolve(self, kind, ev):
        n, name = ev.get("id"), str(ev.get("f") or "")
        if isinstance(n, int):
            rels, name = self._numbers.get(n) or [], "idx%04d" % n
        else:
            rels = self._songs.get(parse_song_stem(name)) or []
        if len(rels) == 1:
            return {"name": os.path.splitext(rels[0].rsplit("/", 1)[-1])[0], "rel": rels[0]}
        return {"name": name, "rel": ""}
