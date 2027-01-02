"""High score tables in a SkeletonGame data file, ``game_user_data.yaml`` (PAD-2798): American Pinball's games, Spooky's
Rick and Morty and Alice Cooper.

Each table is a top-level key with a list of ``{inits, score}``, best first, sometimes with a date or an avatar.  Older
games write a line as ``- {inits: ABC, score: 5}``, newer ones a field on each line.  The same file holds the audits and
a Wi-Fi password, so it is never written out anew and never logged: only the lines of a table that changes are replaced,
and every other byte stays.  A table must keep its number of lines, the game draws them by place.

The game's own lines are in ``game_default_data.yaml`` beside its program.
"""
import re

from . import machine_scores, score_files

_KEY = re.compile(r"^([^\s\-#'\"\[{][^:\r\n]*|'[^'\r\n]*'|\"[^\"\r\n]*\"):[ \t]*(?:#.*)?(?:\r?\n)?$")
_VALUE = r"""('(?:[^']|'')*'|"(?:[^"\\]|\\.)*"|[^,}\r\n]*)"""
_INITS, _MORE = re.compile(r"(\binits: *)" + _VALUE), re.compile(r"(\bmorty: *)" + _VALUE)
_SCORE = re.compile(r"\bscore: *(?:!!python/long +)?'?(-?\d+(?:\.\d+)?)")
_RECENT = "RecentInits"


def parse(text):
    """``[(None, [lines]) or (key, [item, ..])]``: every character of *text* in exactly one piece."""
    out, cur = [], None
    for line in text.splitlines(True):
        m, body = _KEY.match(line), line.lstrip(" ")
        if m:
            cur = []
            out += [(None, [line]), (m[1].strip("'\""), cur)]
        elif cur is not None and body.startswith("- ") and (
                not cur or len(line) - len(body) == len(cur[0]) - len(cur[0].lstrip(" "))):
            cur.append(line)
        elif cur and line.startswith(" ") and body.strip():
            cur[-1] += line
        else:
            cur = None
            out.append((None, [line]))
    return out


def emit(parts):
    return "".join("".join(p) for _key, p in parts)


def _plain(value):
    if value[:1] == "'":
        return value[1:-1].replace("''", "'")
    return re.sub(r"\\(.)", r"\1", value[1:-1]) if value[:1] == '"' else value.strip()


def _quoted(text):
    return "'%s'" % text.replace("'", "''")             # NO, ON and 007 would be something else without


def line_of(item):
    """``(initials, score)`` of an item, or None when it is not a score."""
    who, score = _INITS.search(item), _SCORE.search(item)
    if not who or not score:
        return None
    return _plain(who[2]), float(score[1]) if "." in score[1] else int(score[1])


def renamed(item, name):
    return _INITS.sub(lambda m: m[1] + _quoted(name), item, count=1)


def made(like, own, score):
    """An item written the way *like* is, with the initials of the game's own item *own* and *score*."""
    lead = like[:len(like) - len(like.lstrip(" "))]
    end = "\r\n" if like.endswith("\r\n") else "\n"
    fields = ["inits: " + _quoted(line_of(own)[0])]
    more = _MORE.search(own)
    if more:
        fields.append("morty: " + _quoted(_plain(more[2])))
    fields.append("score: %s" % score)
    if like.lstrip(" -").startswith("{"):
        return lead + "- {" + ", ".join(fields) + "}" + end
    return lead + "- " + (end + lead + "  ").join(fields) + end


def defaults(text):
    """``{key: [item, ..]}`` of a ``game_default_data.yaml``, whose lines may have remarks between and behind them."""
    lines = [re.sub(r"\s#.*$", "", line) for line in text.splitlines() if line.strip() and line.strip()[:1] != "#"]
    return {key: items for key, items in parse("\n".join(lines) + "\n") if key and items and all(map(line_of, items))}


class YamlScores(machine_scores.Tables):
    """The tables of ``files[0]`` in *folder* (shell that goes there); the other *files* are copies of it.  *own*: the
    text of the game's ``game_default_data.yaml``."""

    def __init__(self, machine, title, folder, files, own):
        super().__init__()
        self.title, self.folder, self.files = title, folder, files
        self.was = score_files.fetch(machine, folder, " ".join(files))
        if not self.was.get(files[0]):
            raise score_files.error("This machine has no saved scores yet. Let the game start once, then try again.")
        self.parts = parse(self.was[files[0]].decode("latin-1"))
        self.own = defaults(own.decode("utf-8", "replace"))
        self.keys = {key: n for n, (key, items) in enumerate(self.parts)
                     if key and items and not key.startswith("Last") and all(map(line_of, items))}
        if "ClassicHighScores" not in self.keys:
            raise score_files.error("This app can't read this machine's score tables (the score file is not whole).")
        self.shown = [(self.name_of(key), key) for key in
                      sorted(self.keys, key=lambda k: (k != "ClassicHighScores", *self.order(k))) if self.wanted(key)]

    # ---- a maker's own part
    def name_of(self, key):
        raise NotImplementedError

    def order(self, key):
        """As the game's own file has them: a saved one is sorted by key."""
        return (list(self.own).index(key) if key in self.own else len(self.own), key)

    def wanted(self, key):
        return True

    def words(self, key, score):
        """A score that is not points, in words, or None."""

    def padded(self, key, text):
        """Initials as the game itself writes them in table *key*."""
        return text

    # ---- what every one does
    def _lines(self, key):
        return self.parts[self.keys[key]][1]

    def at_factory(self, key):
        return [line_of(i) for i in self._lines(key)] == [line_of(i) for i in self.own.get(key, ())]

    def tables(self):
        out = []
        for name, key in self.shown:
            own = [line_of(i) for i in self.own.get(key, ())]
            lines = []
            for who, score in map(line_of, self._lines(key)):
                words = self.words(key, score)
                lines.append(([who.strip()], score, (who, score) in own, *([{"shown": words}] if words else [])))
            out.append((name, lines))
        return out

    def _recent(self, old, new):
        """The machine offers the last names typed as quick picks: one that is in no table any more goes from there too."""
        old = old.strip()
        if any(line_of(i)[0].strip() == old for key in self.keys for i in self._lines(key)):
            return
        for key, items in self.parts:
            if key == _RECENT:
                for n, item in enumerate(items):
                    m = re.match(r"( *- +)(.*?)(\r?\n)?$", item, re.S)
                    if m and _plain(m[2]).strip() == old:
                        items[n] = m[1] + _quoted(new.strip()) + (m[3] or "")

    def rename(self, table, line, initials):
        key = self.shown[table][1]
        items = self._lines(key)
        old = line_of(items[line])[0]
        items[line] = renamed(items[line], self.padded(key, initials[0]))
        self._recent(old, initials[0])

    def remove(self, table, line):
        key = self.shown[table][1]
        items, own = self._lines(key), self.own.get(key)
        if not own:
            raise score_files.error("This app doesn't know what the game puts in that place. Change its initials instead.")
        gone = items.pop(line)
        last = line_of(own[min(len(items), len(own) - 1)])
        items.append(made(gone, own[min(len(items), len(own) - 1)],
                          score_files.last_line(last[1], [line_of(i)[1] for i in items])))
        self._recent(line_of(gone)[0], last[0])

    def write(self, machine):
        new = emit(self.parts).encode("latin-1")
        score_files.write(machine, self.folder, {f: new for f in self.files if f in self.was}, self.was)
