"""PAD-2145: the sound pane's sounds in turn (and at random) and the flipper buttons' sounds in attract on a
Spike 3 card.

A Spike 3 card's sounds are records of the game's ``image.bin``; the 64-bit runtime swaps the record the game's
lookup asks for (``LOOKUP_TAKE``, the 8-byte key in x1). So, as the music modes (:mod:`.spike3_music`) and the
spoken scores' words (:func:`.spike3_modes.spoken_words`):

* a sound's files in turn are records appended beside the slot's own, and a ``turn k <slot key> <file key>`` line
  each (the runtime's ``sndt_lookup`` takes file k's record on its turn; file 1 is the game's own). PAD-2587: a music
  bank's song (``music_catNN_NNNN``) the same, its records appended to its own ``image-scNN.bin``. A music mode's
  own files in turn are keyed on that mode's record (``msw_lookup`` swaps it in first, then hands it on);
* the flipper buttons' files in attract ride a request the game never plays (a measured carrier,
  :func:`.accessibility.carrier_calls`): an ``attract`` line with its record's key and the buttons' switch ids, an
  ``afile`` line per file appended beside that record, and an ``aquiet`` silence for the game's own sound at a
  press. The presses come off the port's switch edges (``site switch_edge``, PAD-1322).
"""

import os
import struct

from . import sound_modes as SMo


def _slot_files(project, folder):
    """``{idx: rel}`` of the project's idx files in *folder* (the game's own sounds' folder)."""
    out = {}
    try:
        names = os.listdir(os.path.join(project, *folder.split("/"))) if folder else []
    except OSError:
        names = []
    for name in sorted(names):
        i = SMo.slot_idx(name)
        if i is not None and name.lower().endswith(".wav"):
            out.setdefault(i, "%s/%s" % (folder, name))
    return out


def _gained(wav, db):
    from .spike3_music import _gain
    return _gain(wav, db) if db else wav


def turns(project, modes, reader, log=None, adds=None, mswaps=()):
    """``(turn_lines, randoms, used, news)`` for *modes*' sounds in turn on a Spike 3 card: *turn_lines*
    ``[(k, slot key, file k's key)]`` (:func:`.sound_modes.cfg_text` *turns*), *randoms* the slot keys that play
    at random, *used* the card record's entries, *news* ``{card path: [NewRecord]}`` after *adds*' records. *mswaps*
    ``[(mode, stock key, mode's key)]``: the music modes' records on the card (a mode's own files in turn are turned
    at its record; one with none on the slot is left out and said)."""
    from . import spike3_write as W
    from .spike3_music import BANK_KEEP
    log = log or (lambda *a, **k: None)
    if not modes.turns and not modes.mode_turns:
        return [], [], [], {}
    dirs = W.project_sound_dirs(reader)
    conts = {(folder, stem): (cp, node) for cp, node, folder, stem in dirs}
    out_lines, randoms, used, news = [], [], [], {}
    views, likes = {}, {}

    def view(cont):
        if cont not in views:
            cp, node = conts[cont]
            before = list((adds or {}).get(cp) or ()) + list(news.get(cp) or ())
            views[cont] = [cp, W.read_container(reader, node)[1], before]
        return views[cont]

    def bank_like(folder):
        """PAD-2587: every music bank's records of *folder*: the bits a bank song's new key may vary."""
        if folder not in likes:
            likes[folder] = [r for f, stem in sorted(c for c in conts if c[1]) if f == folder
                             for r in view((f, stem))[1].records]
        return likes[folder]
    p2s = []
    mine = {(int(m), bytes(s)): bytes(o) for m, s, o in mswaps}
    jobs = [(rel, None, files) for rel, files in sorted(modes.turns.items())]
    jobs += [(rel, m, files) for rel, by in sorted(modes.mode_turns.items()) for m, files in sorted(by.items())]
    for rel, m, files in jobs:
        idx, bank, stem = SMo.slot_idx(rel), None, None
        if idx is None and SMo.bank_slot(rel) is not None:      # PAD-2587: a music bank's song
            bank, idx = SMo.bank_slot(rel)
            stem = "music_cat%02d" % bank
        folder = rel.rsplit("/", 1)[0] if "/" in rel else ""
        pseudo = (lambda k: SMo.turn_mode(k)) if m is None else (lambda k, _m=m: SMo.mode_turn(_m, k))
        if idx is None or (folder, stem) not in conts:
            for k in range(2, len(files) + 2):
                log("Sounds in turn: %s is left out: %s" % (
                    SMo.what(rel, pseudo(k)), SMo.NOT_SOUND_TURN if idx is None else
                    "this card has no sound container for it." if bank is None else
                    "this card has no music bank image-sc%02d.bin." % bank), "warning")
            continue
        cp, img, before = view((folder, stem))
        if idx >= img.count:
            log("Sounds in turn: %s's files are left out: this card's %s has only %d sounds."
                % (rel, "sound container" if bank is None else "music bank image-sc%02d.bin" % bank, img.count),
                "warning")
            continue
        rec = img.records[idx]
        stock = struct.pack("<II", rec.flags_lo, rec.param)
        slot_key = stock
        if m is not None:
            slot_key = mine.get((int(m), stock))
            if slot_key is None:
                log("Sounds in turn: %s's own files in turn for music mode %d are left out: the mode has no file "
                    "of its own on this card for that sound." % (rel, m), "warning")
                continue
        landed = 0
        for k, src in enumerate(files, 2):
            mode = pseudo(k)
            try:
                wav = SMo.convert(project, rel, mode, src, log, eq=modes.eq(rel, mode))
            except SMo.SoundModeError as e:
                log("Sounds in turn: %s is left out: %s." % (SMo.what(rel, mode), str(e).rstrip(".")), "warning")
                continue
            db = float(modes.level(rel, mode) or 0.0)
            wav = _gained(wav, db)
            taken = [(r.flags_lo, r.param) for r in before]
            flags, param = (W.free_key(img.records, rec.flags_lo, rec.param, taken) if bank is None else
                            W.free_key(img.records, rec.flags_lo, rec.param, taken, like=bank_like(folder),
                                       keep=BANK_KEEP))
            p2 = W.free_param2(img.records, ("turn|%s|%s|%d|%s" % (rel, m, k, wav)).encode(),
                               p2s + [r.param2 for r in before])
            p2s.append(p2)
            nr = W.NewRecord(wav, rec.channels, flags, param, p2)
            host = img.count + len(before)
            before.append(nr)
            news.setdefault(cp, []).append(nr)
            out_lines.append((k, slot_key, nr.key))
            u = {"rel": rel, "slot": idx, "mode": mode, "host": host, "db": db, "lines": 1}
            if bank is not None:                        # the record line says ``<bank>:<record>``
                u.update(bank=bank, bank_idx=host)
            used.append(u)
            landed += 1
        if landed and (rel in modes.random if m is None else m in (modes.mode_random.get(rel) or ())):
            randoms.append(slot_key)
    return out_lines, randoms, used, news


def _carrier(project, modes, prof, reader, card_path, img, stock_record, taken_requests):
    """``(request, its record, its file's project rel, "")``: the first measured request the game never plays that
    nothing of this build rides (*taken_requests*) or changes and the project has a file of; ``(None, None, None,
    why)`` when there is none."""
    from . import accessibility as AC
    from . import spike3_write as W
    dirs = W.project_sound_dirs(reader)
    folder = next((f for cp, _n, f, stem in dirs if cp == card_path and stem is None), "")
    files = _slot_files(project, folder)
    busy = {SMo.slot_idx(r) for r in list(modes.slots) + list(modes.turns) + list(modes.mode_turns)}
    taken_r = {int(r) for r in taken_requests}
    why = "this title has no request the game never plays that the app has measured"
    for r in AC.carrier_calls(prof):
        if r in taken_r:
            why = "every request the game never plays is taken by another sound of this build"
            continue
        rc = stock_record(r)
        if rc is None:
            why = "carrier request %d names no recording of %s" % (r, card_path)
            continue
        i = img.records.index(rc)
        if i in busy:
            why = "the sound under carrier request %d (idx %d) is one this build changes" % (r, i)
            continue
        if i not in files:
            why = "this project has no file of sound idx %d (carrier request %d)" % (i, r)
            continue
        return r, rc, files[i], ""
    return None, None, None, why


def shots(project, modes, prof, reader, game_raw, log=None, taken_requests=(), adds=None):
    """PAD-2379: ``(shots, used, news)`` for *modes*' sounds on the shots of the game's modes on a Spike 3 card:
    *shots* the :func:`.sound_modes.cfg_text` *shots* entry (``request``, ``key``, ``files``), *used* the card
    record's entries, *news* ``{card path: [NewRecord]}``; or ``(None, [], {})`` with the reason in the log. The
    files are records beside a carrier's own, as :func:`attract`'s, on a request of their own."""
    from . import spike3_write as W
    from .spike3_modes import carrier_view, _wav_ms
    log = log or (lambda *a, **k: None)
    n = len(modes.shots)
    if not n:
        return None, [], {}

    def out(why):
        log("Sounds on shots: %d sound(s) on the shots of the game's modes are left out of this build: %s."
            % (n, why), "warning")
        return None, [], {}
    why = SMo.shot_refusal(prof)
    if why:
        return out(why[0].lower() + why[1:].rstrip("."))
    try:
        card_path, img, stock_record = carrier_view(reader, game_raw)
    except ValueError as e:
        return out(str(e))
    req, rec, rel, why = _carrier(project, modes, prof, reader, card_path, img, stock_record, taken_requests)
    if req is None:
        return out(why)
    slot = img.records.index(rec)
    modes.shot_rel = rel
    modes.shot_plan = {"request": req, "slot": slot}
    known = dict(SMo.game_modes(prof))
    before = list((adds or {}).get(card_path) or ())
    p2s = [r.param2 for r in before]
    news, used, files = [], [], []
    for k, row in enumerate(modes.shots, 1):
        mode = SMo.shot_mode(k)
        if int(row["mode"]) not in known:
            log("Sounds on shots: %s is left out: this game has no mode %d (%s)." % (
                SMo.what(rel, mode), int(row["mode"]), row.get("mode_name") or "no name"), "warning")
            continue
        try:
            wav = SMo.convert(project, rel, mode, row["file"], log, eq=modes.eq(rel, mode))
        except SMo.SoundModeError as e:
            log("Sounds on shots: %s is left out: %s." % (SMo.what(rel, mode), str(e).rstrip(".")), "warning")
            continue
        flags, param = W.free_key(img.records, rec.flags_lo, rec.param, [(r.flags_lo, r.param) for r in before])
        p2 = W.free_param2(img.records, ("shot|%d|%s" % (k, wav)).encode(), p2s)
        p2s.append(p2)
        nr = W.NewRecord(wav, rec.channels, flags, param, p2)
        used.append({"rel": rel, "slot": slot, "mode": mode, "host": img.count + len(before), "db": 0, "lines": 1})
        before.append(nr)
        news.append(nr)
        files.append((int(row["mode"]), int(row["switch"]), nr.key, int(_wav_ms(wav, rec.channels)) or 1,
                      row.get("lit") or ""))
    if not files:
        return out("none of its files could be made into a sound")
    log("Sounds on shots: %d sound(s) on the shots of the game's modes ride request %d (a sound the game never plays, "
        "record %d): %s." % (len(files), req, slot, "; ".join(
            "%s in %s" % (r.get("switch_name"), r.get("mode_name")) for r in modes.shots)), "info")
    return {"request": req, "key": struct.pack("<II", rec.flags_lo, rec.param), "files": files}, used, {card_path: news}


def attract(project, modes, prof, reader, game_raw, log=None, taken_requests=(), adds=None):
    """``(attract, used, news)`` for *modes*' flipper button sounds in attract on a Spike 3 card: *attract* the
    :func:`.sound_modes.cfg_text` *attract* entry (``request``, ``key``, ``switches``, ``files``, ``quiet``,
    ``gap_ms``), *used* the card record's entries, *news* ``{card path: [NewRecord]}``; or ``(None, [], {})``
    with the reason in the log. The carrier is a measured request the game never plays, not one *taken_requests*
    (the modes' own sounds, the spoken scores) already rides, whose slot file the project has."""
    from . import engine
    from . import spike3_write as W
    from .spike3_modes import carrier_view, _wav_ms
    log = log or (lambda *a, **k: None)
    n = len(modes.attract)
    if not n:
        return None, [], {}

    def out(why):
        log("Attract flipper sounds: %d file(s) for the flipper buttons in attract mode are left out of this build: "
            "%s." % (n, why), "warning")
        return None, [], {}
    why = SMo.attract_refusal(prof)
    if why:
        return out(why[0].lower() + why[1:].rstrip("."))
    switches = SMo.flipper_buttons(bytes(game_raw))
    if len(switches) != 2:
        return out("the game program does not name its left and right flipper buttons")
    try:
        card_path, img, stock_record = carrier_view(reader, game_raw)
    except ValueError as e:
        return out(str(e))
    req, rec, rel, why = _carrier(project, modes, prof, reader, card_path, img, stock_record, taken_requests)
    if req is None:
        return out(why)
    slot = img.records.index(rec)
    modes.attract_rel = rel
    before = list((adds or {}).get(card_path) or ())
    p2s = [r.param2 for r in before]
    news, used, afiles = [], [], []

    def add(wav, tag, mode):
        flags, param = W.free_key(img.records, rec.flags_lo, rec.param, [(r.flags_lo, r.param) for r in before])
        p2 = W.free_param2(img.records, ("attract|%s|%s" % (tag, wav)).encode(), p2s)
        p2s.append(p2)
        nr = W.NewRecord(wav, rec.channels, flags, param, p2)
        used.append({"rel": rel, "slot": slot, "mode": mode, "host": img.count + len(before), "db": 0,
                     "lines": 1})
        before.append(nr)
        news.append(nr)
        return nr
    for k, src in enumerate(modes.attract, 1):
        mode = SMo.attract_mode(k)
        try:
            wav = SMo.convert(project, rel, mode, src, log, eq=modes.eq(rel, mode))
        except SMo.SoundModeError as e:
            log("Attract flipper sounds: %s is left out: %s." % (SMo.what(rel, mode), str(e).rstrip(".")),
                "warning")
            continue
        nr = add(wav, k, mode)
        afiles.append((nr.key, int(_wav_ms(wav, rec.channels)) or 1))
    if not afiles:
        return out("none of its files could be made into a sound")
    plan = {"request": req, "key": struct.pack("<II", rec.flags_lo, rec.param), "switches": switches,
            "files": afiles}
    quiet = engine._attract_quiet_wav(log)
    if quiet:
        plan["quiet"] = add(quiet, "quiet", SMo.attract_mode(SMo.ATTRACT_QUIET)).key
    if modes.attract_gap:
        plan["gap_ms"] = int(modes.attract_gap) * 1000
    modes.attract_plan = {"request": req, "slot": slot, "switches": switches}
    log("Attract flipper sounds: %d file(s) ride request %d (a sound the game never plays, record %d); the flipper "
        "buttons are switches %d and %d." % (len(afiles), req, slot, switches[0], switches[1]), "info")
    return plan, used, {card_path: news}


def cfg_lines(modes, turn_lines, randoms, att, used, only, shots=None):
    """The ``sounds.cfg`` text of the sounds in turn, the attract sounds and the sounds on shots (with their card record lines, no
    mode names: the music modes' own file names them)."""
    rec = [l for l in SMo.card_record(modes, used) if not l.startswith(SMo.REC_MODE + "\t")]
    return SMo.cfg_text(0, 0, [], only, record=rec, turns=turn_lines, randoms=randoms, attract=att, shots=shots)
