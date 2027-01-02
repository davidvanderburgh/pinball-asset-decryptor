"""The operator settings a game keeps in files, read and changed over remote access (PAD-2815).

House rules (:mod:`.house_rules`) speak one language for every maker: 3 balls, 15 seconds, volume 20 of 63.  A
:class:`Knob` is one setting in the game's own terms: every value its menu offers, and what each means in those words.
A game without the exact value gets the nearest one it has.

A maker's ``Rules`` (:class:`FileRules`) says which files hold the settings and how one value is put in them.  The rest
is here: reading them, and writing them so that either all the new ones are in place or the old ones still are.
"""
import hashlib
import io
import tarfile

from . import machine_screen, maker_machines

#: the shared scale of a volume: 0 to this
VOLUME = 63
#: what "extra balls on" counts as on a game that only has them on or off
MANY = 10
NONE_YET = "The machine has no saved settings yet. Play a game on it, then try again."
UNREAD = "This machine's settings can't be read: %s."
FAILED = "The settings could not be changed. They are as they were."


def error(text):
    from .machine_care import CareError
    return CareError(text)


# ------------------------------------------------------------------------------------------------ one setting
class Knob:
    """*steps* is ``[(shared value, the game's own value, in words)]``, lowest first; *at* the game's own value now."""

    def __init__(self, steps, at):
        self.steps = sorted(steps, key=lambda s: s[0])
        self.at = self.was = at

    def _step(self, value):
        """The step nearest to *value*.  A volume or a count above 0 is never taken down to none."""
        some = [s for s in self.steps if s[0] > 0] if value > 0 else []
        return min(some or self.steps, key=lambda s: (abs(s[0] - value), s[0]))

    def get(self):
        for shared, own, _word in self.steps:
            if own == self.at:
                return shared
        try:                                    # a value between the steps, or past them
            return min(self.steps, key=lambda s: abs(s[1] - self.at))[0]
        except TypeError:
            return self.steps[0][0]

    def fit(self, value):
        return self._step(value)[0]

    def word(self, value):
        return self._step(value)[2]

    def put(self, value):
        if self.fit(value) != self.get():
            self.at = self._step(value)[1]
        return self.get()

    def limits(self):
        return self.steps[0][0], self.steps[-1][0]


def numbers(low, high, step=1):
    return [(n, n, str(n)) for n in range(low, high + 1, max(1, step))]


def volumes(low, high, step=1):
    """Every volume from *low* to *high* on the shared scale."""
    own = []
    while low + len(own) * step <= high + 1e-9:
        own.append(round(low + len(own) * step, 4))
    own = [int(v) if float(v).is_integer() and not isinstance(low, float) else v for v in own]
    return [(int((v - low) * VOLUME / (high - low) + 0.5), v, "%g" % v) for v in own]


def flag(off, on):
    return [(0, off, "Off"), (1, on, "On")]


def any_or_none(off, on):
    """Extra balls on a game that only has them on or off."""
    return [(0, off, "Off"), (MANY, on, "On")]


# ------------------------------------------------------------------------------------------------ the files
_SWAP = r"""
set -e
n() { cp -p "$2" "$2.pad-new"; cat "$1" > "$2.pad-new"; }
o() { cp -p "$1" "$1.pad-tmp"; mv -f "$1.pad-tmp" "$1.pad-old"; }
@NEW@
sync
@OLD@
@MOVE@
sync
sha1sum @FILES@
"""


class LiveFiles:
    """The files *find* (shell that prints their paths, one a line) names on *machine*, read now: ``data`` is
    ``{path: bytes}``."""

    def __init__(self, machine, find):
        from .machine_care import _quote, _sh
        self._kind = None
        # the file itself, not a link to it: the new one takes its place
        out = _sh(machine, "{ %s\n} 2>/dev/null | while read -r f; do [ -f \"$f\" ] && readlink -f \"$f\"; done; true" % find, 30)
        self.paths = list(dict.fromkeys(l.strip() for l in out.splitlines() if l.startswith("/")))
        self.data = {}
        if self.paths:
            raw = machine_screen._bytes_of(machine, "cd / && tar cf - %s 2>/dev/null"
                                           % " ".join(_quote(p.lstrip("/")) for p in self.paths), 60)
            try:
                with tarfile.open(fileobj=io.BytesIO(raw)) as t:
                    for m in t.getmembers():
                        if m.isfile():
                            self.data["/" + m.name.lstrip("/")] = t.extractfile(m).read()
            except tarfile.TarError:
                raise error(UNREAD % "they changed while PAD read them") from None
        self.paths = [p for p in self.paths if p in self.data]

    def write(self, machine, new, gone=()):
        """Put *new* (``{path: bytes}``) in the place of the files and take away *gone*.  Each new file is written beside
        the old one, with its owner and mode, and read back; when anything is wrong the old ones go back.  The game must
        be held."""
        from . import machine_care
        from .machine_care import _quote, _sh
        kind = machine_care.kind(machine)
        folder = maker_machines.user_path("/var/lib/pad", getattr(machine, "user", "root"))
        names = sorted(new)
        ups = {p: "/var/lib/pad/rules-%d" % i for i, p in enumerate(names)}
        _sh(machine, "mkdir -p " + folder, 20)
        readonly = maker_machines.READ_ONLY.get(kind)
        if readonly:
            machine.remount(readonly, True)
        ok = False
        every = names + list(gone)
        try:
            for p in names:
                with machine.sftp.open(ups[p], "wb") as f:
                    f.write(new[p])
            local = {p: maker_machines.user_path(u, getattr(machine, "user", "root")) for p, u in ups.items()}
            script = (_SWAP.replace("@NEW@", "\n".join("n %s %s" % (local[p], _quote(p)) for p in names))
                      .replace("@OLD@", "\n".join("o %s" % _quote(p) for p in every))
                      .replace("@MOVE@", "\n".join(["rm -f %s" % _quote(p) for p in gone]
                                                   + ["mv -f %s %s" % (_quote(p + ".pad-new"), _quote(p)) for p in names]))
                      .replace("@FILES@", " ".join(_quote(p) for p in names)))
            got = _sh(machine, script, 60).splitlines()
            ok = [l.split(None, 1)[0] for l in got if l.strip()] == [hashlib.sha1(new[p]).hexdigest() for p in names]
        finally:
            try:
                back = "" if ok else "".join("[ -f %s ] && mv -f %s %s\n" % ((_quote(p + ".pad-old"),) * 2 + (_quote(p),))
                                             for p in every)
                _sh(machine, back + "rm -f %s %s\nsync" % (
                    " ".join(_quote(p + t) for p in every for t in (".pad-new", ".pad-tmp", ".pad-old")),
                    " ".join(maker_machines.user_path(u, getattr(machine, "user", "root")) for u in ups.values())), 30)
            finally:
                if readonly:
                    try:
                        machine.remount(readonly, False)
                    except Exception:                       # noqa: BLE001 - its next start-up mounts it read-only
                        pass
        if not ok:
            raise error(FAILED)


# ------------------------------------------------------------------------------------------------ a game's settings
class FileRules:
    """The base of a maker's ``Rules``.  A maker says: ``FIND`` (the shell that names the files), :meth:`read` (``{setting:
    Knob}`` from ``self.files.data``) and :meth:`edit` (the files with one setting's own value in them)."""
    FIND = ""

    def __init__(self, machine, game, files=None):
        self.machine, self.title = machine, game
        self.files = files or LiveFiles(machine, self.FIND)
        if not self.files.data:
            raise error(NONE_YET)
        try:
            self.knobs = self.read(self.files.data)
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise error(UNREAD % (str(e) or "they are not as PAD knows them")) from None
        if not self.knobs:
            raise error(UNREAD % "PAD doesn't know them")

    def read(self, data):
        raise NotImplementedError

    def edit(self, data, setting, own):
        """*data* (``{path: bytes}``) with *own* as the value of *setting*, a new dict."""
        raise NotImplementedError

    def get(self, setting):
        return self.knobs[setting].get() if setting in self.knobs else None

    def limits(self, setting):
        return self.knobs[setting].limits()

    def fit(self, setting, value):
        return self.knobs[setting].fit(value)

    def word(self, setting, value):
        return self.knobs[setting].word(value)

    def put(self, setting, value):
        return self.knobs[setting].put(value) if setting in self.knobs else None

    def _new(self):
        data = dict(self.files.data)
        for setting, knob in self.knobs.items():
            if knob.at != knob.was:
                data = self.edit(data, setting, knob.at)
        return data

    def scores(self):
        """All the files hold, but for the seven settings themselves."""
        data = self._new()
        for setting, knob in self.knobs.items():
            data = self.edit(data, setting, knob.steps[0][1])
        return b"".join(p.encode() + b"\0" + data[p] for p in sorted(data))

    def write(self, machine):
        new = {p: d for p, d in self._new().items() if d != self.files.data.get(p)}
        for p, d in new.items():
            self.check(p, d)
        if new:
            self.files.write(machine, new)

    def check(self, path, data):
        """Raise when the game would not take *data*."""
