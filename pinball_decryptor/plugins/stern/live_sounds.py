"""A mode's changed sound handed to the game Try it is running (PAD-2597).

A sound that changed used to need the whole set built again and the game started again: half a
minute of building, then the game's own boot. The running game needs neither. Its table of sounds
is fixed when it boots, but the packed audio is read from ``image.bin`` as it plays, so new audio of
the same length can be written over the old.

Try it's build keeps, beside its set, what each of the modes' sounds was encoded with
(:func:`keep`): its row of the game's sound table, the sound its loudness matches, and where its
bytes went. :func:`encode` packs a changed WAV (one whose :func:`stamp` is another) into the record
it already has, and ``tools/spike2_emu/livesound.sh`` writes it into the game.

The record's length cannot change in a running game. A shorter call ends in silence; a longer one
raises :class:`TooLong`, and Try it makes it room. Music is cut to the loop the game has."""
from __future__ import annotations

import contextlib
import hashlib
import os
import tempfile
import threading

from . import kept_staging as KS

#: Raise when what the record holds changes.
REV = 1
#: Beside the set: ``<set_dir>.sounds``.
SUFFIX = ".sounds"
_KEY = "live sounds"
_HERE = threading.local()


class LiveSoundError(ValueError):
    """Why a sound cannot go into the running game, in words for the person."""


class TooLong(LiveSoundError):
    """The new WAV is longer than the room its record has."""


def path_for(set_dir):
    return (set_dir or "").rstrip("\\/") + SUFFIX


@contextlib.contextmanager
def recording(set_dir):
    """The build inside keeps its modes' sounds for :func:`encode`. Only Try it's builds do."""
    before = getattr(_HERE, "path", None)
    _HERE.path = path_for(set_dir)
    try:
        yield
    finally:
        _HERE.path = before


def wanted():
    return getattr(_HERE, "path", None) is not None


def stamp(path):
    """What says a WAV changed: its content (a few MB at most, and exact)."""
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _warm_rows(params, keys):
    """The game's own sounds :meth:`.Spike2Emu.warm_slots_for_grown` learns *keys*' codec from."""
    from .spike2.emulator import Spike2Emu
    out, seen = [], {k: 0 for k in keys}
    for q in params:
        k = (q["scale"], q["chan"])
        if (seen.get(k, Spike2Emu.WARM_TRIES) < Spike2Emu.WARM_TRIES and not q.get("grown")
                and q.get("length", 0) > 8000):
            seen[k] += 1
            out.append(q)
    return out


def keep(params, stock_params, used, level_refs, gains, loops, bodies, log=None):
    """Keep the build's own sounds: *used* are the modes' (``slug``, ``key``, ``wav``, ``idx``),
    *params* the finished bank's rows, *stock_params* the rows before it grew, *level_refs*,
    *gains* and *loops* what each was encoded with, *bodies* ``{offset: bytes}`` as written.
    Best effort: with nothing kept, a changed sound waits for the next Try it."""
    path = getattr(_HERE, "path", None)
    if path is None:
        return False
    try:
        by, stock = {p["idx"]: p for p in params}, {p["idx"]: p for p in stock_params or ()}
        sounds, rows = [], []
        for u in used:
            if not u.get("slug") or not u.get("wav"):
                continue
            records = []
            # a sound in a bank of its own (PAD-595) keeps no records: noticed, but not handed over
            for idx in () if u.get("bank") is not None else u.get("idxs") or [u.get("idx")]:
                p = by.get(idx)
                off = p["body_off"] if p is not None and p.get("grown") else None
                if off is not None:              # some codecs are written from a sample or two before the start
                    off = next((off - d for d in range(0, 9, 2) if off - d in bodies), off)
                body = bodies.get(off)
                ref = level_refs.get(idx)
                if body is None or isinstance(ref, str):
                    records = []
                    break
                q = (stock.get(ref) or by.get(ref)) if ref is not None else stock.get(idx)
                if q is not None and q.get("shadows") is not None and ref is None:
                    q = None
                records.append({"row": p, "off": off, "ref": q, "gain": gains.get(idx), "loop": idx in loops,
                                "size": len(body), "digest": hashlib.sha256(body).hexdigest()})
            rows += [r["row"] for r in records]
            sounds.append({"slug": u["slug"], "key": u.get("key") or "sound_end",
                           "name": u.get("name") or u["slug"], "music": bool(u.get("music")), "wav": u["wav"],
                           "ms": int(u.get("ms") or 0),
                           "stamp": stamp(u["wav"]), "records": records})
        value = {"sounds": sounds,
                 "warm": _warm_rows(params, {(r["scale"], r["chan"]) for r in rows})}
        return KS.store(path, KS.key_of(_KEY, REV), value)
    except (OSError, KeyError, TypeError, ValueError) as e:
        if log is not None:
            log("The modes' sounds could not be kept for the running game (%s): a changed one "
                "waits for the next Try it." % e, "info")
        return False


def load(set_dir):
    """What :func:`keep` kept beside *set_dir*, or ``None``: nothing kept, or kept for another
    bank than the set has now."""
    try:
        got = KS.load(path_for(set_dir), KS.key_of(_KEY, REV))
        rec = got[0] if got else None
        files = game_files(set_dir) if rec else None
        if files is None or not all(_bank_holds(files[1], s) for s in rec["sounds"]):
            return None
    except (OSError, KeyError, TypeError, ValueError):
        return None
    return rec


def _bank_holds(bank, sound):
    """Whether the set's *bank* has the sound where the build put it."""
    from .engine import _lp
    with open(_lp(bank), "rb") as f:
        for r in sound["records"]:
            f.seek(r["off"])
            if hashlib.sha256(f.read(r["size"])).hexdigest() != r["digest"]:
                return False
    return True


def game_files(set_dir):
    """``(game program, image.bin, the bank's card path)`` of the set, or ``None``. The program is
    in the set because a build that adds a sound changes it."""
    from .engine import _lp
    for name in sorted(os.listdir(_lp(set_dir))):
        program, bank = (os.path.join(set_dir, name, f) for f in ("game", "image.bin"))
        if os.path.isfile(_lp(program)) and os.path.isfile(_lp(bank)):
            return program, bank, "/%s/image.bin" % name
    return None


def _seconds(frames):
    return "%.1f s" % (frames / 44100.0)


def _samples(path, np):
    """*path* at 44.1 kHz as ``frames x channels`` floats, 16-bit scale."""
    from . import engine as E
    a, ch, rate = E._read_wav_any(path, np)
    a = np.asarray(a[:len(a) // ch * ch], np.float64).reshape(-1, ch)[:, :2]
    if len(a) and rate != 44100:
        t = np.arange(int(len(a) * 44100 / rate)) * (rate / 44100.0)
        a = np.stack([np.interp(t, np.arange(len(a)), a[:, c]) for c in range(a.shape[1])], 1)
    return a


def _music(a, room, np):
    """*a* as a loop of exactly *room* frames: repeated, and its end run into its start."""
    x = min(1764, len(a) // 4)                              # 40 ms
    a = np.tile(a, (-(-(room + x) // len(a)), 1))
    out = a[:room].copy()
    up = np.sin(np.linspace(0, np.pi / 2, x))[:, None]
    out[:x] = out[:x] * up + a[room:room + x] * up[::-1]
    return out


def _fitted(sound, path, room, dst, np):
    """The WAV to encode for a sound with room for *room* frames: *path* itself for a call (the
    encoder ends it in silence), a loop of exactly the room for music, written to *dst*."""
    import wave
    a = _samples(path, np)
    if len(a) < 64:
        raise LiveSoundError("%s holds no audio" % os.path.basename(path))
    if not sound["music"]:
        if len(a) > room:
            raise TooLong("%s is longer than the sound in the running game (%s, the game has room "
                          "for %s)" % (os.path.basename(path), _seconds(len(a)), _seconds(room)))
        return path
    if len(a) < 22050:
        raise LiveSoundError("%s is too short to loop (0.5 s at least)" % os.path.basename(path))
    a = _music(a, room, np)
    with wave.open(dst, "wb") as w:
        w.setnchannels(a.shape[1])
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(np.clip(np.round(a), -32768, 32767).astype("<i2").tobytes())
    return dst


def encode(rec, sound, path, set_dir, log=None, most_ms=0):
    """``(card path of the bank, [(offset, skip, played, bytes)])``, what ``livesound.sh`` takes:
    *path* packed into *sound*'s own records of the set's bank. *most_ms* is where the running game stops a call whatever its record holds
    (0 = nowhere). Raises :class:`LiveSoundError` in words for the person."""
    import numpy as np

    from . import engine as E
    from .spike2.emulator import Spike2Emu, emitted_length
    files = game_files(set_dir)
    if files is None:
        raise LiveSoundError("the running game's sound bank is not there any more")
    program, bank, card_path = files
    if not sound["records"]:
        raise LiveSoundError("it plays from a sound bank of its own")
    if not _bank_holds(bank, sound):
        raise LiveSoundError("the sound bank was built again since the game started")
    out = []
    with tempfile.TemporaryDirectory(prefix="pad_livesound_") as tmp:
        jobs = []
        for n, r in enumerate(sound["records"]):
            wav = os.path.join(tmp, "%d.wav" % n)
            room = emitted_length(r["row"]["length"])
            if most_ms and not sound["music"]:
                room = min(room, -(-most_ms * 441 // 10))
            jobs.append((r, _fitted(sound, path, room, wav, np)))
        # In this process, not the build's block workers: a call packs quicker without them, and a
        # worker that never starts would hold up every sound after it.
        emu = Spike2Emu(program, bank)
        try:
            emu.boot()
            emu.warm_slots_for_grown(rec["warm"] + [r["row"] for r, _w in jobs])
            for r, wav in jobs:
                p, kw = r["row"], dict(log=log, gain_db=r["gain"], loop=r["loop"])
                if r["ref"] is not None:
                    kw["orig"] = E._stock_render(emu, r["ref"], np, stereo=p["chan"] == 2)
                off, body = E._encode_appended(emu, {}, p, wav, np, kw)
                skip, played = p["body_off"] - off, 2 * p["chan"] * p["length"]
                if off != r["off"] or len(body) != r["size"] or skip + played > r["size"]:
                    raise LiveSoundError("the new sound does not fit its place in the bank")
                out.append((off, skip, played, bytes(body)))
        except RuntimeError as e:
            raise LiveSoundError(str(e)) from None
        finally:
            emu.close()
    return card_path, out
