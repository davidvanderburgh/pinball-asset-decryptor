"""Which kept sounds (:mod:`...core.sound_store`) a Stern card's or SAM game
file's are, for an extract to copy them out of an earlier one instead of
decoding (PAD-2326 Spike 2, PAD-2390 SAM).  Spike 3 holds plain samples:
nothing to decode, so nothing to keep.

A Spike 2 card has two sets, each kept under what its files are a function of:

* the card's own sounds (``image.bin``): the decoder's code, the game program,
  ``image.bin``, the sound board's program if one is needed, and the list of
  sounds the program gave.  Kept by sound number, so a changed name is no
  other set;
* the songs of one music bank (``image-scNN.bin``): the same of that bank, and
  of what names its songs.  Kept by file name.

The banks are the slow part to even look at (Deadpool Pro: a minute to copy
them off the card), so :meth:`Banks.from_card` knows them by the whole card
file's sha256.

A SAM game file has one (:class:`SamSounds`): its samples and the songs stitched
from them, under the decoder's code and the game file's bytes.

The decoder's code is read from its source files as the audio encoder's is
(``engine._source_code_digest``): an app update that does not touch it keeps
everything; one that does decodes afresh.
"""

import functools
import glob
import hashlib
import os
import platform
import re
import threading
import time

from ...core import sound_store as _store

#: What decodes a card's own sounds.  A module one of these starts to use goes
#: here (tests/test_pad2326_sound_store.py reads their imports).
_DECODER_MODULES = ("__init__", "batch", "codec", "elf", "emulator", "lanes", "locate",
                    "masterdir", "netbridge", "parallel", "rbtree", "window")
#: What decodes and names a music bank's songs, besides.
_BANK_MODULES = ("category", "sfx_names", "soundbank")

#: This few sounds left to decode are not worth starting a pool of processes.
FEW = 16
#: Files copied at once.
COPIERS = 4


@functools.lru_cache(maxsize=None)
def _code_digest(modules):
    """What the code of *modules* and the libraries under it do, as a string."""
    from . import engine as E
    from . import info
    h = hashlib.sha256()
    try:
        import numpy
        import unicorn
        h.update(("%s %s %s" % (platform.python_version(), numpy.__version__,
                                unicorn.__version__)).encode())
        here = os.path.dirname(E.__file__)
        for name in modules:
            with open(os.path.join(here, "spike2", name + ".py"), "rb") as f:
                h.update(E._source_code_digest(f.read()))
        h.update(str(E._code_closure_digest(E, ["_write_wav"])).encode())
        h.update(str(E._code_closure_digest(info, ["container_counts"])).encode())
        h.update(E._ILLEGAL_FN.pattern.encode())
    except Exception:                                       # noqa: BLE001
        from ... import __version__
        h.update(("app " + __version__).encode())           # no sources to read
    return h.hexdigest()


@functools.lru_cache(maxsize=None)
def _sam_code_digest():
    """The same of a SAM game file's sounds."""
    from . import engine as E
    from . import sam_audio
    h = hashlib.sha256()
    try:
        import numpy
        h.update(("%s %s" % (platform.python_version(), numpy.__version__)).encode())
        with open(sam_audio.sam_sound.__file__, "rb") as f:
            h.update(E._source_code_digest(f.read()))
        h.update(E._code_closure_digest(sam_audio, ["_parts", "_decode_parts", "_write_pcm"]).encode())
    except Exception:                                       # noqa: BLE001
        from ... import __version__
        h.update(("app " + __version__).encode())           # no sources to read
    return h.hexdigest()


def _canonical(v):
    """*v* spelled the same whenever it is equal: a pickle's bytes are not."""
    if isinstance(v, dict):
        return "{%s}" % ",".join(sorted("%s:%s" % (_canonical(k), _canonical(x))
                                        for k, x in v.items()))
    if isinstance(v, (list, tuple)):
        return "[%s]" % ",".join(map(_canonical, v))
    if isinstance(v, (bytes, bytearray)):
        return "b" + bytes(v).hex()
    if hasattr(v, "dtype"):                  # numpy's
        return v.dtype.str + _canonical(v.tolist())
    return repr(v)


class Inputs:
    """The hashes of what the decoder reads, each file read once."""

    def __init__(self, gr_path, img_path):
        self.gr_path, self.img_path = gr_path, img_path
        self._lock = threading.Lock()
        self._digest = None

    def digest(self):
        with self._lock:
            if self._digest is None:
                files = [self.gr_path, self.img_path] + sorted(glob.glob(
                    os.path.join(os.path.dirname(self.gr_path), "netbridge*.hex")))
                self._digest = _store.key_of(*[
                    os.path.basename(p) + _store.file_sha256(p) for p in files])
            return self._digest


class _Kept:
    """One set of kept sounds, over a whole extract."""

    _pack = _writer = None

    def _key(self):
        raise NotImplementedError

    def open(self, need):
        """Look them up (reads what the key is made of).  *need*: the bytes
        all the sounds take."""
        key = self._key()
        self._pack = _store.open_pack(key)
        self._writer = _store.Writer(key, need)

    def has(self, idx):
        return self._pack is not None and str(idx) in self._pack.files

    def restore(self, idx, path):
        return self._pack is not None and self._pack.restore(str(idx), path)

    def add(self, idx, path):
        if self._writer is not None:
            self._writer.add(str(idx), path)

    def close(self, keep):
        """The extract is through with them; *keep* what it decoded."""
        pack, writer = self._pack, self._writer
        self._pack = self._writer = None
        if pack is not None:
            pack.close()                     # (Windows replaces no open file)
        if writer is not None:
            if keep:
                writer.commit()
            else:
                writer.abort()


class Sounds(_Kept):
    """The kept copies of a card's own sounds, by sound number."""

    def __init__(self, inputs, params):
        self.inputs, self.params = inputs, params

    def _key(self):
        return _store.key_of("spike2 sounds", _code_digest(_DECODER_MODULES),
                             self.inputs.digest(), _canonical(self.params))


class SamSounds(_Kept):
    """The kept copies of a SAM game file's sounds, by ``s<sample>`` and
    ``song<number>``.  *data*: the game file's bytes, so one in a zip and the
    same one bare share a set."""

    def __init__(self, data):
        self.data = data

    def _key(self):
        return _store.key_of("sam sounds", _sam_code_digest(),
                             hashlib.sha256(self.data).hexdigest())

    def add(self, name, wav):
        """Keep *wav*, the file's bytes: thousands of small files are slow to
        open again."""
        if self._writer is not None:
            self._writer.add_bytes(name, wav)


def _bank_files(audio_dir, cat):
    """``{file name: record}`` of bank *cat*'s songs in *audio_dir*."""
    rx = re.compile(r"music_cat%02d_(\d+)(?: - .*)?\.wav\Z" % cat)
    return {fn: int(m.group(1)) for fn in os.listdir(audio_dir)
            for m in [rx.match(fn)] if m}


def _bank_count(path):
    from .spike2.masterdir import header_geometry
    with open(path, "rb") as f:
        return header_geometry(f.read(0x100))[1]


def _menu_cats(gr_path):
    """The banks the game's Sound Test names songs of."""
    from .spike2.sfx_names import bank_menu_sids
    with open(gr_path, "rb") as f:
        return {sid >> 16 for sid, *_ in bank_menu_sids(f.read()) or ()}


class Banks:
    """The kept copies of a card's music bank songs.  *card*: the card file, or
    None when the extract reads something else (an SD card in a reader)."""

    def __init__(self, inputs, card, names, cancel, progress=None):
        self.inputs, self.card, self.names = inputs, card, names
        self.cancel, self.progress = cancel, progress
        self._keys = {}                      # {bank file: key}
        self._kept = set()                   # keys that are in the store now
        self._menu = None
        self._since = time.time() - 2

    def _tag(self):
        return _store.key_of("spike2 banks",
                             _code_digest(_DECODER_MODULES + _BANK_MODULES),
                             self.inputs.digest(), "named" if self.names else "")

    def _card_sha(self):
        from ...core import card_hash

        def cb(done, total):
            if self.progress:
                self.progress("Checking the card: %d%%" % (done * 100 // max(total, 1)))
        return card_hash.card_sha256(self.card, progress=cb, cancel=self.cancel)

    def from_card(self, audio_dir, landed):
        """Every bank's songs, copied without looking at the banks.  Returns how
        many, or None when they are not all kept: the banks then go the
        ordinary way."""
        try:
            if not self.card or not _store.knows_card_size(os.path.getsize(self.card)):
                return None
            sha = self._card_sha()
            keys = _store.load_card(sha, self._tag()) if sha else None
            if not keys:
                return None
            n = 0
            for key in keys:
                got = self._restore(key, audio_dir, landed)
                if got is None:
                    return None
                n += got
            return n
        except Exception:                                   # noqa: BLE001
            return None

    def _restore(self, key, audio_dir, landed):
        """The songs of the bank kept under *key*; None when one is missing."""
        from concurrent.futures import ThreadPoolExecutor
        pack = _store.open_pack(key)
        if pack is None or self.cancel():
            if pack is not None:
                pack.close()
            return None

        def one(name):
            if (self.cancel() or os.path.basename(name) != name
                    or not pack.restore(name, os.path.join(audio_dir, name))):
                return False
            plain = name.split(" - ", 1)[0] + ".wav"
            if " - " in name:                # an earlier extract's, by number
                try:
                    os.remove(os.path.join(audio_dir, plain))
                except OSError:
                    pass
            landed(name)
            return True
        with pack, ThreadPoolExecutor(COPIERS) as pool:
            good = list(pool.map(one, pack.names()))
        return len(good) if all(good) else None

    def restore(self, paths, audio_dir, landed):
        """Copy what is kept of the banks *paths* (now files on this PC).
        Returns ``(how many songs, the banks left to decode)``."""
        n, left = 0, []
        for path in paths:
            got = None
            try:
                key = self._keys[path] = _store.key_of(self._tag(), _store.file_sha256(path))
                got = self._restore(key, audio_dir, landed)
            except Exception:                               # noqa: BLE001
                pass
            if got is None:
                left.append(path)
            else:
                self._kept.add(key)
                n += got
        return n, left

    def keep(self, cat, audio_dir):
        """Keep the songs just decoded of bank *cat*, when every one of its
        records gave one: a song that failed is tried again next time."""
        try:
            from .spike2.category import read_category_id
            paths = [p for p in self._keys if read_category_id(p) == cat]
            files = _bank_files(audio_dir, cat)
            files = {fn: r for fn, r in files.items()
                     if os.path.getmtime(os.path.join(audio_dir, fn)) >= self._since}
            if (len(paths) != 1 or len(files) != _bank_count(paths[0])
                    or len(set(files.values())) != len(files)):
                return
            if self.names:
                if self._menu is None:
                    self._menu = _menu_cats(self.inputs.gr_path)
                if cat in self._menu and not any(" - " in fn for fn in files):
                    return                   # their names could not be worked out
            key = self._keys[paths[0]]
            writer = _store.Writer(key, sum(
                os.path.getsize(os.path.join(audio_dir, fn)) for fn in files))
            for fn in sorted(files):
                writer.add(fn, os.path.join(audio_dir, fn))
            if writer.commit():
                self._kept.add(key)
        except Exception:                                   # noqa: BLE001
            pass

    def remember_card(self):
        """The whole card gave these banks: the next extract of it need not
        look at them.  Not while one of them is not kept."""
        try:
            keys = list(self._keys.values())
            if self.card and keys and set(keys) <= self._kept and not self.cancel():
                _store.save_card(self._card_sha(), os.path.getsize(self.card),
                                 self._tag(), keys)
        except Exception:                                   # noqa: BLE001
            pass
