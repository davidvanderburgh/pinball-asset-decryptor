"""PAD-1998: the Defaults tab's settings baked into a built Stern Spike 3 card.

Spike 2 patches the game program on the built card image in place
(``explorer.CardImage.write_adjustment_defaults``).  A Spike 3 card's games
partition is encrypted, so the same patch goes through the unlocked games
volume instead: the default (and range) of each setting and the high-score
board's initials / names, written over the program's own bytes.  Both patches
keep the file's size, so only the changed bytes are written; the program's
SD-validation (``.sidx``) record is refreshed from the new bytes and the build
record's ``send_ranges`` gain the changed ranges, so a Send to a machine
carries them.

On a card with modes the machine runs ``pad/padmode/game.pad`` (the program
with the modes' operator-menu rows), so that one is patched too.  The menu
widening, coin door, final wizard, topper and start-volume patches are Spike 2
(32-bit) only and are not offered on a Spike 3 card.
"""

import os
import tempfile

from .adjustments import AdjustmentTable, resolve_overrides


def programs(reader):
    """``[(card path, inode)]`` of the game programs a setting has to reach on the
    games volume *reader*: the title's own (``/games/game``'s link, or the one a
    modes card keeps in ``game.target``) and a modes card's ``game.pad``."""
    from . import spike3_modes as S3M, mode_write as MW
    state, target = S3M.card_state(reader)
    out = []
    node = S3M.game_program(reader, target) if target else None
    if node is not None:
        rel = target[len("/games/"):] if target.startswith("/games/") else target.lstrip("/")
        out.append((rel, node))
    if state == "modes":
        pad = MW.lookup(reader, S3M.MODE_DIR + "/game.pad")
        if pad is not None and (pad["mode"] & 0xF000) == 0x8000:
            out.append((S3M.MODE_DIR + "/game.pad", pad))
    return out


def patch_program(raw, vals, ranges=None, names=None):
    """``(new bytes, n settings, n score slots)`` of the game program *raw* with
    ``{AD_name: value}`` *vals*, ``{AD_name: (min, max)}`` *ranges* and
    ``{slot label: {initials, name}}`` *names* written in (each value pulled into
    its range; a setting or slot this build lacks is skipped).  Same size."""
    table = AdjustmentTable(raw, wide_ok=True)
    overrides, rng = resolve_overrides(
        lambda n: table.get(n) if n in table.by_name else None,
        dict(vals or {}), dict(ranges or {}))
    new = table.patched_bytes(overrides, rng) if (overrides or rng) else bytes(raw)
    n_names = 0
    if names:
        from .high_scores import HighScoreDefaults
        hs = HighScoreDefaults(bytes(new), table)
        have = hs.by_label()
        pick = {k: v for k, v in names.items() if k in have}
        if pick:
            new = hs.patched_bytes(pick)
            n_names = len(pick)
    new = bytes(new)
    if len(new) != len(raw):
        raise ValueError("the settings patch changed the program's size")
    return new, len(overrides) + len(set(rng) - set(overrides)), n_names


def changed_runs(a, b):
    """``[(offset, length)]`` where the equal-length *a* and *b* differ."""
    runs, i, n = [], 0, len(a)
    while i < n:
        if a[i] == b[i]:
            i += 1
            continue
        j = i
        while j < n and a[j] != b[j]:
            j += 1
        runs.append((i, j - i))
        i = j
    return runs


def _patch_in_place(card, patch, log=None, key_source=None):
    """Run ``patch(raw, rel, first) -> new bytes`` (same size) on each game program of the
    built Spike 3 card *card* (:func:`programs`; *first* is True for the title's own) and
    write what changed in place, through the encrypted games volume: the program's ``.sidx``
    record is refreshed and the build manifest's ``send_ranges`` get the changed runs."""
    from . import engine, spike3_card
    log = log or (lambda *a, **k: None)
    if key_source is None:
        from .spike3_keys import Spike3KeySource
        rec = engine.read_build_manifest(card) or {}
        src = rec.get("source_path") or card    # the original's key opens the build
        key_source = Spike3KeySource.discover(
            image_path=src, image_id=spike3_card.image_id(src))
    vol = spike3_card.open_games(card, writable=True, key_source=key_source)
    try:
        sent = _patch_programs(vol, patch, log)
    finally:
        vol.close()
    if sent:
        rec = engine.read_build_manifest(card)
        if rec is not None:
            ranges_now = dict(rec.get("send_ranges") or {})
            for path, rs in sent.items():
                ranges_now[path] = sorted((ranges_now.get(path) or []) + rs)
            rec["send_ranges"] = ranges_now
            try:
                engine._write_build_manifest(card, rec)
            except OSError:
                pass
    return sent


def _patch_programs(vol, patch, log, whole=None):
    """:func:`_patch_in_place`'s work on the open games volume *vol*. PAD-2115: *whole*
    ``{path in /games: host file}`` names programs that go on the card whole (a menu-grown
    program, the music modes' one): those are patched in their host file, whose ``.sidx``
    record the caller refreshes as it puts them on, and *vol* is left alone for them."""
    from . import spike3_write
    from .ext4 import Ext4Reader
    whole = {k.lstrip("/"): v for k, v in (whole or {}).items()}
    sent = {}
    reader = Ext4Reader(vol, 0, vol.size)
    found = programs(reader)
    if not found:
        raise ValueError("this card has no game program at /games/game")
    for i, (rel, node) in enumerate(found):
        host = whole.get(rel.lstrip("/"))
        if host:
            with open(host, "rb") as f:
                raw = f.read()
        else:
            raw = bytes(reader.read_file_bytes(node))
        new = bytes(patch(raw, rel, i == 0))
        if len(new) != len(raw):
            raise ValueError("a patch changed the game program's size")
        runs = changed_runs(raw, new)
        if not runs:
            continue
        if host:
            with open(host, "r+b") as f:
                for off, n in runs:
                    f.seek(off)
                    f.write(new[off:off + n])
            continue
        for off, n in runs:
            body = new[off:off + n]
            for d, k in reader.disk_ranges(node, off, n):
                vol.seek(d)
                vol.write(body[:k])
                body = body[k:]
        vol.flush()
        fd, staged = tempfile.mkstemp(prefix="pad_s3prog_")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(new)
            spike3_write._sidx_refresh(vol, reader, "/" + rel, node, staged, log)
        finally:
            try:
                os.remove(staged)
            except OSError:
                pass
        sent["/games/" + rel] = [[off, n] for off, n in runs]
    vol.flush()
    return sent


def colour(card, prof, log=None, key_source=None, vol=None, whole=None):
    """PAD-2149: the color profile *prof* applied to everything the game draws, written into
    the built Spike 3 card *card*'s game programs in place (shader_profile.patch64: the
    corrected drawing shaders in the program's own spare room).  *vol*/*whole* as
    :func:`stock_words`.  Returns the title's program's report (shader_profile.plan's shape)."""
    from . import shader_profile
    log = log or (lambda *a, **k: None)
    said = []

    def patch(raw, _rel, first):
        if not shader_profile.is_a64(raw):
            return raw
        new, report = shader_profile.patch64(raw, prof)
        if first:
            said.append(report)
        return new

    if vol is not None:
        _patch_programs(vol, patch, log, whole=whole)
    else:
        _patch_in_place(card, patch, log=log, key_source=key_source)
    report = said[0] if said else []
    if any(r[3] == "corrected" for r in report):
        log("Color profile (%s): %s." % (prof.label(), shader_profile.describe(report)), "info")
    else:
        log("Color profile: the app found no drawing shader it can correct in this game, so the "
            "colors are left as they are.", "warning")
    return report


def bake(card, vals, ranges=None, names=None, log=None, key_source=None):
    """Write the settings into the built Spike 3 card *card*, in place.  Returns
    the number of settings (plus score slots) the title's own program took."""
    took = []

    def patch(raw, _rel, first):
        new, n_set, n_names = patch_program(raw, vals, ranges, names)
        if first:
            took.append(n_set + n_names)
        return new

    _patch_in_place(card, patch, log=log, key_source=key_source)
    return took[0] if took else 0


def stock_words(card, assets_dir, log=None, key_source=None, vol=None, whole=None):
    """PAD-2001: the numbers the Modes tab staged in the game's own modes (their word rows:
    a title, a timer, a count) written into the built Spike 3 card *card*'s game programs,
    in place.  Operator-setting rows are left to :func:`bake`.  Returns how many numbers
    the title's own program took (0 when the project stages none)."""
    from . import stock_modes
    if not stock_modes.manages(assets_dir):
        return 0
    log = log or (lambda *a, **k: None)
    took = []

    def patch(raw, rel, first):
        # the title's program says what was written; a modes card's game.pad (a copy of it
        # that runs) takes the same words, quietly when it isn't the same build
        say = log if first else (lambda *a, **k: None)
        overlay, n, _build = stock_modes.plan_overlay(raw, assets_dir, say)
        if first:
            took.append(n)
        if not overlay:
            return raw
        buf = bytearray(raw)
        for off, body in overlay.items():
            buf[off:off + len(body)] = body
        return bytes(buf)

    if vol is not None:             # PAD-2115: the override set's copy-on-write volume
        _patch_programs(vol, patch, log, whole=whole)
    else:
        _patch_in_place(card, patch, log=log, key_source=key_source)
    return took[0] if took else 0
