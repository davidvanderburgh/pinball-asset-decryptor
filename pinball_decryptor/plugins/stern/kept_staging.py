"""What a Spike 2 Write works out from the card and its staged sound bank, kept between builds
(PAD-2275).

Every build of a project reads the card's program and sound bank out, stages the project's longer
sounds into a copy, and runs the firmware over it.  With the same card, the same sounds and the
same code in the app that gives the same answer, and it took a quarter of an unchanged build.
Two places hold the answers:

- :func:`shared`: answers about one game program or one sound bank, in the params cache folder
  (:func:`.engine._params_cache_dir`), the last :data:`SHARED_MAX` used;
- :func:`grown_path`: the derived table of a project's staged bank, one per project, in its
  ``.write_cache`` folder.

An entry's key is made of the whole content of every file the answer was read from
(:func:`file_digest`), never a path, a date or a file's first bytes, and of the code that worked it
out.  The bank's 1.6 GB is digested in about 0.3 s.

An entry is JSON and a list of offsets, with a digest of its own, and never a pickle: a project folder
is handed around, and reading an entry must not be able to run anything.  Anything wrong with one
(cut short, damaged, another key) reads as "not kept", and the work is done again.
``PAD_STERN_AUDIO_CACHE=0`` turns all of it off, as it does the encoded sounds' caches."""
from __future__ import annotations

import hashlib
import json
import os
import struct
import zlib

_MAGIC = b"PADKS1\n"
#: Raise when what an entry holds changes.
REV = 1
#: How many shared answers stay: a card has about ten, and each changed bank one more.
SHARED_MAX = 80
_CHUNK = 16 << 20


def enabled():
    return os.environ.get("PAD_STERN_AUDIO_CACHE") != "0"


def file_digest(path):
    """A digest of *path*'s whole content, its pieces read and hashed side by side."""
    from concurrent.futures import ThreadPoolExecutor
    from .engine import _lp
    size = os.path.getsize(_lp(path))

    def piece(at):
        with open(_lp(path), "rb", buffering=0) as f:
            f.seek(at)
            left, h = min(_CHUNK, size - at), hashlib.sha256()
            while left > 0:
                data = f.read(left)
                if not data:
                    raise OSError("%s got shorter while it was read" % path)
                h.update(data)
                left -= len(data)
            return h.digest()

    h = hashlib.sha256(b"%d " % size)
    starts = range(0, size, _CHUNK)
    if len(starts) < 2:
        for at in starts:
            h.update(piece(at))
        return h.hexdigest()
    with ThreadPoolExecutor(min(8, os.cpu_count() or 2)) as ex:
        for d in ex.map(piece, starts):
            h.update(d)
    return h.hexdigest()


def key_of(*parts):
    """The key of an entry: a digest over *parts* (strings, numbers, bytes)."""
    h = hashlib.sha256(b"kept-staging %d" % REV)
    for p in parts:
        b = p if isinstance(p, bytes) else str(p).encode()
        h.update(b"\0%d " % len(b) + b)
    return h.hexdigest()


def code_of(*what):
    """A digest of the code that works an answer out: ``(module, (function names))`` each, with all
    they reach in that module (:func:`.engine._code_closure_digest`)."""
    from .engine import _code_closure_digest
    return " ".join(_code_closure_digest(m, names) for m, names in what)


_REACHED = {}


def code_reached(module, roots):
    """PAD-2277: a digest of the functions *roots* of *module* and of all they reach in this plugin,
    followed through the modules their code imports: for an answer several modules work out
    together, where a list kept by hand would miss one.  Worked out once in a process."""
    import importlib
    import pkgutil
    import sys
    import types
    from .engine import _code_closure_digest
    asked = module.__name__, tuple(roots)
    if asked in _REACHED:
        return _REACHED[asked]
    pkg = __name__.rpartition(".")[0]
    here = {i.name for i in pkgutil.iter_modules(sys.modules[pkg].__path__)}     # the app's too, as a checkout's
    names = {module: set(roots)}
    seen = set(roots)
    prints = {}
    while True:
        before = {m: frozenset(n) for m, n in names.items()}
        for m, wanted in before.items():
            if prints.get(m, (None,))[0] == wanted:
                continue
            reached = set()
            prints[m] = wanted, _code_closure_digest(m, sorted(wanted), reached)
            seen |= reached
        for n in seen & here:                                     # imported inside a function
            names.setdefault(importlib.import_module("%s.%s" % (pkg, n)), set())
        for m in list(names):                                     # or at the top, perhaps by another name
            for n in seen:
                obj = vars(m).get(n)
                home = obj if isinstance(obj, types.ModuleType) else sys.modules.get(
                    getattr(obj, "__module__", None) or "")
                if home is not None and home is not m and home.__name__.startswith(pkg + "."):
                    names.setdefault(home, set())
        for m in names:
            names[m] |= {n for n in seen if n in vars(m) and not n.startswith("__")
                         and not isinstance(vars(m)[n], types.ModuleType)}
        if {m: frozenset(n) for m, n in names.items()} == before:
            break
    got = " ".join("%s=%s" % (m.__name__, prints[m][1]) for m in sorted(prints, key=lambda m: m.__name__))
    _REACHED[asked] = got = hashlib.sha256(got.encode()).hexdigest()
    return got


# ---- values as JSON ----------------------------------------------------------------------
def _plain(v):
    if isinstance(v, (bytes, bytearray)):
        return {"b": bytes(v).hex()}
    if isinstance(v, tuple):
        return {"t": [_plain(x) for x in v]}
    if isinstance(v, list):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {"d": [[_plain(k), _plain(x)] for k, x in v.items()]}
    if v is None or type(v) in (bool, int, float, str):
        return v
    raise TypeError("%s is not kept" % type(v).__name__)


def _back(v):
    if isinstance(v, list):
        return [_back(x) for x in v]
    if isinstance(v, dict):
        (kind, x), = v.items()
        if kind == "b":
            return bytes.fromhex(x)
        if kind == "t":
            return tuple(_back(y) for y in x)
        if kind == "d":
            return {_back(k): _back(y) for k, y in x}
        raise ValueError("unknown value %r" % kind)
    return v


def value_digest(value):
    """A digest of *value* itself, for a key."""
    return hashlib.sha256(json.dumps(_plain(value)).encode()).hexdigest()


# ---- one entry ---------------------------------------------------------------------------
def load(path, key):
    """``(value, offsets)`` kept in *path* under *key*, or ``None`` when there is none.  Raises
    ``ValueError`` when the entry for this very key is damaged, so the caller can say so."""
    from .engine import _lp
    try:
        with open(_lp(path), "rb") as f:
            if f.read(len(_MAGIC)) != _MAGIC or f.readline(200).strip() != key.encode():
                return None
            want = f.readline(200).strip()
            packed = f.read()
    except OSError:
        return None
    if hashlib.sha256(packed).hexdigest().encode() != want:
        raise ValueError("the entry is damaged")
    try:
        import numpy as np
        raw = zlib.decompress(packed)
        n, = struct.unpack_from("<Q", raw, 0)
        value = _back(json.loads(raw[8:8 + n].decode()))
        offs = np.cumsum(np.frombuffer(raw, "<i8", offset=8 + n)).tolist()
    except (ValueError, TypeError, struct.error, zlib.error, RecursionError) as e:
        raise ValueError("the entry has the wrong shape (%s)" % e) from None
    return value, offs


def store(path, key, value, offsets=()):
    """Keep *value* (plain Python values, bytes, tuples) and *offsets* (whole numbers) in *path*
    under *key*.  Best effort: a value that would not read back as it is, or a folder that cannot
    be written, keeps nothing."""
    from .engine import _lp
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        import numpy as np
        body = json.dumps(_plain(value)).encode()
        if _back(json.loads(body.decode())) != value:
            return False
        offs = np.sort(np.fromiter(offsets, np.int64, len(offsets)))
        raw = struct.pack("<Q", len(body)) + body + np.diff(offs, prepend=0).astype("<i8").tobytes()
        packed = zlib.compress(raw, 1)
        os.makedirs(_lp(os.path.dirname(path)), exist_ok=True)
        with open(_lp(tmp), "wb") as f:
            f.write(_MAGIC + key.encode() + b"\n" + hashlib.sha256(packed).hexdigest().encode() + b"\n")
            f.write(packed)
        os.replace(_lp(tmp), _lp(path))
        return True
    except (OSError, TypeError, ValueError, OverflowError):
        try:
            os.remove(_lp(tmp))
        except OSError:
            pass
        return False


# ---- answers about a card ----------------------------------------------------------------
def shared(make_key, work, keep=lambda value: value is not None):
    """``work()``, or what it gave the last time under the key ``make_key()`` returns.  *keep* says
    whether an answer is worth keeping.  Whatever goes wrong with the keeping, the work is done."""
    path = key = None
    if enabled():
        try:
            from . import engine as E
            key = make_key()
            path = os.path.join(E._params_cache_dir(), key[:32] + E._REV_TAG + ".kept1.bin")
            got = load(path, key)
            if got is not None:
                try:
                    os.utime(path)
                except OSError:
                    pass
                return got[0]
        except Exception:                                    # noqa: BLE001
            pass
    value = work()
    if path is not None and keep(value) and store(path, key, value):
        _prune(os.path.dirname(path))
    return value


def program_answer(what, game_elf, module, roots, work, *also):
    """PAD-2277: ``work()``, an answer read from the game program *game_elf* (bytes) by the functions
    *roots* of *module*, or the one kept from an earlier build.  *what* names the answer; *also* is
    the rest it depends on (plain values).  An answer that reads nothing is a good one too.  Only a
    real program's answers are kept, never those for the bytes a test or a tool stands in for one."""
    from ... import __version__
    if game_elf[:4] != b"\x7fELF":
        return work()
    return shared(lambda: key_of("program", what, __version__, hashlib.sha256(game_elf).digest(),
                                 code_reached(module, roots), value_digest(also)), lambda: (work(),))[0]


def _prune(folder):
    """Drop all but the :data:`SHARED_MAX` shared answers used last."""
    try:
        found = sorted(((e.stat().st_mtime, e.path) for e in os.scandir(folder)
                        if e.name.endswith(".kept1.bin")), reverse=True)
    except OSError:
        return
    for _t, p in found[SHARED_MAX:]:
        try:
            os.remove(p)
        except OSError:
            pass


# ---- a project's staged bank -------------------------------------------------------------
def grown_path(assets_dir):
    return os.path.join(assets_dir, ".write_cache", "grown_derive.bin")
