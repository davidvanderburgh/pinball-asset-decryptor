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


def bake(card, vals, ranges=None, names=None, log=None, key_source=None):
    """Write the settings into the built Spike 3 card *card*, in place.  Returns
    the number of settings (plus score slots) the title's own program took."""
    from . import engine, spike3_card, spike3_write
    from .ext4 import Ext4Reader
    log = log or (lambda *a, **k: None)
    if key_source is None:
        from .spike3_keys import Spike3KeySource
        rec = engine.read_build_manifest(card) or {}
        src = rec.get("source_path") or card    # the original's key opens the build
        key_source = Spike3KeySource.discover(
            image_path=src, image_id=spike3_card.image_id(src))
    vol = spike3_card.open_games(card, writable=True, key_source=key_source)
    sent, n_first = {}, None
    try:
        reader = Ext4Reader(vol, 0, vol.size)
        found = programs(reader)
        if not found:
            raise ValueError("this card has no game program at /games/game")
        for rel, node in found:
            raw = bytes(reader.read_file_bytes(node))
            new, n_set, n_names = patch_program(raw, vals, ranges, names)
            if n_first is None:
                n_first = n_set + n_names
            runs = changed_runs(raw, new)
            if not runs:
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
    return n_first or 0
