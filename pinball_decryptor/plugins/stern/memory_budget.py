"""How much of the machine's memory a card's sounds will take, known before a Write (PAD-1005).

An owner putting three to six songs at random on each of Godzilla's seven multiball tracks only
found out at Write time that a song was too long ("this sound's bank can be at most 0 MB here"),
and asked what the limit was; David: "for limits like this we need to visualize it to the user
somehow. Knowing ahead of time is very meaningful."

The machine holds ``image.bin`` in memory for good and, beside it, every sound bank it is playing a
sound from, up to one for each of its sound channels; together they must stay within
:data:`.spike2.soundbank.MAPPED_MAX` (the build's own rule, ``engine._plan_sound_banks``). This
estimates the same sum off the project alone, no card needed:

* ``image.bin`` as shipped is the game's sounds' PCM, one record each: the project's own extracted
  sounds add up to it (Godzilla Pro 1.16: 1,647.7 MB of WAV data, 1,650 MB ``image.bin``);
* a build with music modes' files puts every sound a bank can hold into banks (PAD-749/995): the
  music modes' files, the files in turn and the user's longer replacements; the game's own
  recordings of the replaced ones come out of ``image.bin`` (PAD-880). A jukebox song stays in
  ``image.bin`` (PAD-685);
* a sound past a :data:`.spike2.soundbank.BANK_SLICE` bank (or the eighth of the room beside
  ``image.bin``) gets a bank of its own; the rest share banks of that size, the biggest first;
* the :data:`.spike2.soundbank.SOUND_CHANNELS` biggest banks are what can be held at once;
* a game that ships sound banks of its own (Deadpool, Metallica, D&D: ``music_catNN_*`` in its
  extract, one bank each, :func:`...core.card_paths.audio_container`) plays from them beside the
  app's, and its biggest takes one of those places (:func:`.spike2.soundbank.room_beside`).

It is an estimate: the build's own plan (sounds that cannot go into a bank, a song in parts) can
differ a little, and the Write still checks the real numbers.
"""
from __future__ import annotations

from .spike2 import soundbank as SB

#: Card samples a second (every Spike 2 sound plays at 44.1 kHz).
RATE = 44100
#: Bytes of a minute of stereo sound in a bank or in image.bin (16-bit PCM).
STEREO_BYTES_PER_MIN = 4 * RATE * 60


def pcm_bytes(seconds, channels):
    """A sound's bytes on the card: 16-bit samples at 44.1 kHz, *channels* of them."""
    return int(round(max(0.0, float(seconds or 0.0)) * RATE)) * max(1, int(channels or 1)) * 2


def estimate(stock, banked=(), credit=0, grow=0, vendor=(), names=None, attract=(),
             moved=None):
    """The memory the game will hold at most: *stock* ``image.bin``'s bytes as shipped, *banked*
    ``[(name, bytes)]`` the sounds that go into the app's sound banks, *credit* the bytes of the
    game's own recordings those replace (they come out of ``image.bin``), *grow* what ``image.bin``
    gains (the sounds that stay there longer than the game's), *vendor* the sizes of the game's own
    sound banks. Returns a dict: ``image`` (``image.bin`` held), ``banks`` (the app's banks'
    bytes, biggest first), ``chans`` (the places they share), ``live`` (the biggest *chans* of
    them together), ``game`` (the game's own biggest bank, 0 for none), ``game_n`` (how many it
    ships), ``total`` (``image + live + game``), ``cap`` (:data:`.spike2.soundbank.MAPPED_MAX`),
    ``left`` (``cap - total``, below 0 when over), ``longest`` (``(name, bytes)`` of the biggest
    sound in one of the app's banks, or None).

    PAD-1744: *names* is how many sound banks ``image.bin``'s header can name for this card
    (:func:`bank_names`; None when the card cannot be read). The memory was not the only limit:
    an owner kept inside it twice and Write still refused "need 37 sound banks, image.bin can
    name only 35 more". Over *names*, the banks are made bigger, 1 MB at a time up to each
    channel's share of the room, as the build does (``engine._plan_sound_banks``, PAD-1089), and
    ``names`` / ``bank_n`` say how many it names and how many the sounds still need.

    PAD-1797: *attract* ``[(name, bytes)]`` are the attract items' sounds: they share banks only
    with each other, and the game stops them when a game begins, so a game holds none of their
    banks and attract one at a time. *moved* is how many banks the header can name with its
    fragment table moved (:func:`bank_names`): when banks made bigger to share *names* would hold
    more memory, the Write keeps them their own size and moves the table instead."""
    image = max(0, int(stock) - int(credit) + int(grow))
    game, room, chans = SB.room_beside(vendor)

    def _units(xs):
        return sorted(((str(n), int(b)) for n, b in xs if int(b) > 0), key=lambda u: -u[1])
    units, acl = _units(banked), _units(attract)
    limit = min(SB.BANK_SLICE, max(0, room - image) // chans)

    def _pack1(us, at):
        alone, shared = [], []
        for _n, b in us:
            if b > at:
                alone.append(b)
                continue
            for i, used in enumerate(shared):      # the biggest first, into the first with room
                if used + b <= at:
                    shared[i] += b
                    break
            else:
                shared.append(b)
        return sorted(alone + shared, reverse=True)

    def _pack(at):
        return _pack1(units, at), _pack1(acl, at)

    def _live(packed):
        g, a = packed
        return max(sum(g[:chans]), sum(g[:chans - 1]) + (a[0] if a else 0))

    def _n(packed):
        return len(packed[0]) + len(packed[1])
    packed = _pack(limit)
    if names is not None and _n(packed) > names:
        base = packed
        share = min(SB.MAX_BANK_BYTES, max(0, room - image) // chans)
        at = limit
        while at < share and _n(packed) > names:
            at = min(share, at + 1_000_000)
            packed = _pack(at)
        if (moved is not None and _n(base) <= moved and _n(packed) <= names
                and image + _live(packed) + game > SB.MAPPED_MAX):
            packed, names = base, moved
    banks = sorted(packed[0] + packed[1], reverse=True)
    live = _live(packed)
    total = image + live + game
    units = sorted(units + acl, key=lambda u: -u[1])
    return {"image": image, "banks": banks, "chans": chans, "live": live, "game": game,
            "game_n": len([b for b in vendor or () if int(b) > 0]), "total": total,
            "cap": SB.MAPPED_MAX, "left": SB.MAPPED_MAX - total,
            "longest": units[0] if units else None,
            "names": None if names is None else int(names), "bank_n": len(banks)}


def bank_names(card_image):
    """PAD-1744: how many sound banks ``image.bin``'s header can name for a build made from
    *card_image* (a card file): the ids it has room for (:func:`.spike2.soundbank.
    category_slots`: 35 on most Spike 2 builds, 34 on Bond, D&D and Rush, 275 on the newest
    framework's) plus the ones an earlier Write of this app named, which a Write with music modes
    takes again (PAD-1235). None when the card cannot be read. Kept per file, size and time."""
    import os
    try:
        st = os.stat(card_image)
    except (OSError, TypeError, ValueError):
        return None
    key = (os.path.abspath(card_image), st.st_size, st.st_mtime_ns)
    if key in _NAMES:
        return _NAMES[key]
    got = None
    try:
        from . import engine
        parts = engine._linux_partitions(card_image)
        with open(engine._lp(card_image), "rb") as f:
            reader, _fw, img = engine._locate(f, parts)
            if img is not None:
                head = reader.read_range(img, 0, 0x200)
                _c, ids, room = SB.category_slots(head)
                more = SB.moved_table_room(head) - room
                named = {int(i) for i in ids}
                ours = 0
                for path, _i, node in reader.iter_regular_files(min_size=1):
                    base = path.rsplit("/", 1)[-1]
                    if not (base.startswith("image-sc") and base.endswith(".bin")):
                        continue
                    cat = SB.category_of(base)
                    if cat is None or int(cat) not in named:
                        continue
                    if SB.is_pad_bank_at(lambda off, k, _n=node: reader.read_range(_n, off, k),
                                         int(node["size"])):
                        ours += 1
                got = room + ours
                _MOVED[key] = got + max(0, more)
    except Exception:                                   # noqa: BLE001 - the meter leaves it out
        got = None
    _NAMES[key] = got
    return got


def bank_names_moved(card_image):
    """PAD-1797: :func:`bank_names` with ``image.bin``'s fragment table moved to its end
    (:func:`.spike2.soundbank.moved_table_room`, PAD-1715), or None."""
    import os
    bank_names(card_image)
    try:
        st = os.stat(card_image)
    except (OSError, TypeError, ValueError):
        return None
    return _MOVED.get((os.path.abspath(card_image), st.st_size, st.st_mtime_ns))


#: bank_names' answers by (card, size, mtime)
_NAMES = {}
#: bank_names_moved's answers by (card, size, mtime)
_MOVED = {}


def minutes(nbytes, channels=2):
    """*nbytes* of sound as minutes (stereo unless *channels* says otherwise)."""
    return float(nbytes) / (STEREO_BYTES_PER_MIN * max(1, int(channels)) / 2.0)


def _mb(n):
    return "{:,}".format(int(round(n / 1e6)))


def limit_lines():
    """PAD-1092: the tooltip's "Limits" lines. An owner adding lots of songs asked how long one can
    be, how many music modes and how many files in turn or at random a sound takes; David: "we
    should show this ... somewhere that shows this helpful information". Off the build's own
    numbers (:data:`.spike2.soundbank.BANK_MAX_SEEN`, :data:`.sound_modes.MAX_MODES`,
    :data:`.sound_modes.TURN_MAX`), so they move with them."""
    from . import sound_modes as SMo
    return [{"sec": "Limits"},
            {"li": "One sound: up to about %d minutes of stereo." % int(minutes(SB.BANK_MAX_SEEN))},
            {"li": "Music modes: up to %d, the card's own sounds as mode 1." % SMo.MAX_MODES},
            {"li": "In turn or at random: up to %d files a sound, its own included, and %d more "
                   "for each music mode's file." % (SMo.TURN_MAX, SMo.TURN_MAX - 1)},
            {"li": "Files in turn are cut to the length of the sound they stand in for: the "
                   "game's own, or in a music mode, that mode's first file. Put the longest "
                   "first."}]


def words(est):
    """``(chip text, kind, tooltip head, tooltip lines)`` for the Audio tab (kind ``""``,
    ``"warn"`` from 90 % of the room, ``"err"`` past it). The lines are the rich tooltip's
    (``tip({head, lines})``): a bar of what each part takes, ``[key, value]`` rows,
    ``{"sec"}`` headings and ``{"li"}`` bullets."""
    total, cap = est["total"], est["cap"]
    kind = "err" if total > cap else "warn" if total >= 0.9 * cap else ""
    text = "Machine memory: about %s of %s MB" % (_mb(total), _mb(cap))
    over = max(0, total - cap)
    # PAD-1744: the banks image.bin can name, the other limit a Write refuses at
    names = est.get("names")
    bank_n = int(est.get("bank_n", len(est["banks"])))
    too_many = names is not None and bank_n > names
    full = names is not None and bool(bank_n) and bank_n == names
    # an upper bound: the Write also shares a bank between files the game plays in parts
    # (PAD-791), which takes descriptors off the card, so over the names is amber, never red
    if too_many:
        kind = kind or "warn"
        text = "Sound banks may not fit: %d of %d" % (bank_n, names)
    elif full and not kind:
        kind = "warn"
    parts = [{"v": est["image"], "label": "Main sound file", "kind": "img"},
             {"v": est["live"], "label": "This card's sound banks", "kind": "ours"}]
    if est["game"]:
        parts.append({"v": est["game"], "label": "The game's own bank", "kind": "game"})
    if not over:
        parts.append({"v": cap - total, "label": "Room left", "kind": "free"})
    n, chans = len(est["banks"]), est["chans"]
    lines = [
        {"bar": parts, "of": cap},
        ["In use", "about %s of %s MB%s" % (_mb(total), _mb(cap), " (over by %s MB)" % _mb(over)
                                            if over else "")],
        {"sec": "What counts"},
        ["Main sound file", "%s MB, held all the time (image.bin)" % _mb(est["image"])],
        ["This card's banks", ("%s MB: the %d biggest that play at once, of %d"
                               % (_mb(est["live"]), chans, n)
                               if n > chans else "%s MB: %d bank%s" % (_mb(est["live"]), n,
                                                                       "" if n == 1 else "s"))
         if n else "none"],
    ]
    if names is not None:
        lines.append(["Sound banks", "%d of the %d this card can name%s" % (
            bank_n, names, " (up to %d too many)" % (bank_n - names) if too_many else "")])
    if est["game"]:
        lines.append(["The game's own banks", "%s MB: the biggest of its %d" % (
            _mb(est["game"]), est["game_n"])])
    if est["longest"]:
        name, b = est["longest"]
        lines.append(["Longest song", "%s, %s MB (%.1f min)" % (name, _mb(b), minutes(b))])
    if est.get("unplayed"):
        # (the Audio tab's: a slot no sound request plays keeps its files in image.bin)
        lines.append({"sec": "Never played by the game"})
        for name, k in est["unplayed"]:
            lines.append({"li": "%s: no sound request plays it, so its %d song%s stay in the "
                                "main sound file and are never heard." % (
                                    name, k, "" if k == 1 else "s")})
    if too_many:
        lines += [{"sec": "Sound banks may not fit"},
                  {"li": "The sounds look like they need %d sound banks and this card's main "
                         "sound file can name only %d." % (bank_n, names)},
                  {"li": "Write can share a bank between songs the game plays in parts, so "
                         "it may still fit; if not, Write refuses the card."},
                  {"li": "To be sure, use fewer files at random or in turn, or shorter ones."}]
    elif full:
        lines += [{"sec": "Sound banks"},
                  {"li": "Every sound bank this card can name is in use: another long song "
                         "may need one more, and then Write refuses the card."}]
    lines.append({"sec": "Over the limit" if over else "Room left"})
    if over:
        lines += [{"li": "About %s MB too much, about %.1f minutes of stereo." % (
                      _mb(over), minutes(over))},
                  {"li": "Shorten the longest songs: they count the most."},
                  {"li": "Write refuses the card until it fits."}]
    else:
        lines += [{"li": "About %s MB, about %.1f minutes of stereo, for the longest songs "
                         "to share." % (_mb(cap - total), minutes(cap - total))},
                  {"li": "Only the %d biggest banks count: a shorter song costs nothing more "
                         "until it is one of them." % chans}]
    lines += limit_lines()
    lines += [{"sec": "How it works"},
              {"li": "The machine holds the main sound file in memory all the time."},
              {"li": "Beside it, every sound bank it is playing a sound from, up to %d at once "
                     "(one for each sound channel)." % SB.SOUND_CHANNELS},
              {"li": "Attract songs stop when a game starts, so they never count beside a "
                     "game's songs."}]
    if est["game"]:
        lines.append({"li": "This game ships sound banks of its own: its biggest takes one of "
                            "those places."})
    lines.append({"li": "Each sound bank needs a name in the main sound file, which has room "
                        "for only so many: a long song takes a bank of its own, shorter sounds "
                        "share one."})
    lines += [{"li": "This is the machine's memory, not the card's space: removing videos "
                     "does not change it."},
              {"li": "An estimate from this project: Write checks the real numbers."}]
    return text, kind, "Machine memory", lines
