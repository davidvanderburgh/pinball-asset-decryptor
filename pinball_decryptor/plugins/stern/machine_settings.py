"""Which of a card's new setting defaults a machine will keep its own value for (PAD-1690).

A Build bakes Default Settings into the game program's compiled defaults (:mod:`.adjustments`).  A machine that
already has settings does not take them all.  Proven in the emulator on Iron Maiden LE 1.18 (a stock store, then a
card with 12 new defaults booted on it):

- a setting whose stored value is still the stored default FOLLOWS the new default (10 of 10: free play, free game
  limit, flipper and sling powers, shaker, backbox brightness, ...);
- a setting changed on the machine (the menu, Guided Setup) KEEPS its value (BALL SAVE TIME stayed 8);
- the record's stored default becomes the new one either way, so the next card's new defaults are measured from it;
- MASTER VOLUME never follows: its stored default is Stern's 64, which the game ignores, and the live level comes
  from the factory byte (:mod:`.factory_volume`), so live never equals the stored default;
- on a fresh store every new default comes up as built.

Writing a value into THIS store while the game is stopped does not change it: it is a copy.  The game plays from
``LKRAM``, and a value written there is taken (PAD-2777, :mod:`.settings_store`).  For the rest it is the machine's own
menu, or UTILITIES > RESETS > RESET FACTORY SETTINGS.

The store is the machine's ``/data/nv/<title>/NVM/<generation>`` (a ring of three; the greatest hex name is the
newest), the same file ``tools/spike2_emu/codeselect/nvm.c`` reads: 'MAP0', u16 counts at 0x3c (audits) and 0x3e
(adjustments), then 44-byte adjustment records ``SHA1(menu caption)[20] | default | min | max | id | live | check``.
This module only reads it.
"""
import hashlib
import re
import struct

STORE_DIR = "/data/nv/%s/NVM"
#: where an operator takes every default at once (the game program's MenuPageResetFactoryReset: "Reset all the
#: settings to the factory defaults. This will not clear any audits or network settings.")
RESET_PATH = "UTILITIES > RESETS > RESET FACTORY SETTINGS"

_AUDITS_AT, _AUDIT_LEN, _ADJ_LEN = 208, 40, 44
_S2_TABLE, _S3_TABLE = 0x7C, 0xA8
_GEN = re.compile(r"^[0-9a-fA-F]+$")


def sections(d, n_audits, n_adj):
    """``(where the audit records start, where the adjustment records start, Spike 3's layout?)`` (nvm.c
    adjustments_at): Spike 2's section table, Spike 3's, else the fixed layout."""
    fixed = _AUDITS_AT + n_audits * _AUDIT_LEN
    need = n_adj * _ADJ_LEN
    if len(d) >= _S2_TABLE + 8 and struct.unpack_from("<I", d, _S2_TABLE)[0] == _AUDITS_AT:
        a = struct.unpack_from("<I", d, _S2_TABLE + 4)[0]
        if a >= fixed and a + need <= len(d):
            return _AUDITS_AT, a, False
    if len(d) >= _S3_TABLE + 16:
        au, ad = struct.unpack_from("<QQ", d, _S3_TABLE)
        if _S3_TABLE + 16 <= au < len(d) and ad >= au + n_audits * _AUDIT_LEN and ad + need <= len(d):
            return au, ad, True
    return _AUDITS_AT, fixed, False


def parse_store(data):
    """``{sha1 digest: {"default", "min", "max", "id", "live"}}`` of one generation's adjustment records.  A record
    that fails its check is left out.  Raises ValueError for a file that is not a settings store."""
    d = bytes(data or b"")
    if len(d) < 0x40 or d[:4] != b"MAP0":
        raise ValueError("not a settings store")
    n_audits, n_adj = struct.unpack_from("<HH", d, 0x3C)
    off = sections(d, n_audits, n_adj)[1]
    out = {}
    for i in range(n_adj):
        at = off + i * _ADJ_LEN
        if at + _ADJ_LEN > len(d):
            break
        dflt, lo, hi, rid, live, check = struct.unpack_from("<6I", d, at + 20)
        if check & 0xFF != ~sum(d[at + 36:at + 40]) & 0xFF:     # PAD-2715: all four bytes, so a score passes too
            continue
        out[d[at:at + 20]] = {"default": dflt, "min": lo, "max": hi, "id": rid, "live": live}
    return out


def newest_generation(names):
    """The newest store of a directory listing (zero-padded hex names; ``<gen>.crc32`` sidecars and anything else
    are not stores), or None."""
    gens = [n for n in names if _GEN.match(n or "")]
    return max(gens) if gens else None


def caption_key(caption):
    return hashlib.sha1(caption.encode("latin-1")).digest()


def compare(table, store, stock=None):
    """What a machine with *store* (:func:`parse_store`) does with the defaults of the card whose adjustment table
    is *table*: ``{"kept": [row], "taken": [row]}``, a row ``{"name", "label", "card", "machine", "was_default"}``
    (values in the game's own units).  "taken": the machine moves to the card's default (its value is still the
    default it has stored); "kept": it keeps its own value (changed on it).

    The settings looked at are the ones this card changes: with *stock* (the adjustment table of the card it was
    built from) every setting whose default differs from that card's, so a machine that has booted this build
    once (its stored default is the card's now) still has the ones it kept named; without it, the ones whose
    default differs from the default the machine has stored.  A setting the store has no record for (new in this
    build, or a caption Stern renamed) starts at the card's default and is not listed."""
    from .adjustments import menu_label
    kept, taken = [], []
    for name, idx in sorted(table.by_name.items(), key=lambda kv: kv[1]):
        if not name or not name.startswith("AD_"):
            continue
        label = menu_label(table, idx)
        rec = store.get(caption_key(label)) if label else None
        if rec is None:
            continue
        card = table.entry(idx)["default"] & 0xFFFFFFFF
        if card == rec["live"]:
            continue
        if stock is not None and name in stock.by_name:
            changed = card != stock.get(name)["default"] & 0xFFFFFFFF
        else:
            changed = card != rec["default"]
        if not changed:
            continue
        row = {"name": name, "label": label, "card": _signed(card), "machine": _signed(rec["live"]),
               "was_default": _signed(rec["default"])}
        (taken if card != rec["default"] and rec["live"] == rec["default"] else kept).append(row)
    return {"kept": kept, "taken": taken}


def _signed(v):
    return v - (1 << 32) if v & 0x80000000 else v


def read_machine_store(machine, title):
    """The newest settings store of *title* on *machine* (a ``remote_send`` connection) as :func:`parse_store`
    gives it, or None when it has none (a fresh card) or it can't be read."""
    from ...core import machine_screen
    if not re.match(r"^[A-Za-z0-9_.-]+$", title or ""):
        return None
    where = STORE_DIR % title
    names = machine_screen._bytes_of(machine, "ls %s 2>/dev/null" % where, 30).decode("latin-1").split()
    gen = newest_generation(names)
    if gen is None:
        return None
    raw = machine_screen._bytes_of(machine, "cat %s/%s" % (where, gen), 60)
    try:
        return parse_store(raw)
    except ValueError:
        return None


def card_table(image):
    """``(AdjustmentTable, title)`` of a card image's game, or None when it has none this reads."""
    from .explorer import CardImage
    try:
        with CardImage(image) as c:
            table, _part, path = c.adjustment_table()
    except Exception:                                       # noqa: BLE001 - not a Stern card, or not one this reads
        return None
    title = path.strip("/").split("/")[0]
    return table, title


def describe(result, limit=12):
    """The Send's log lines for :func:`compare`'s *result*: ``[(text, level)]``, empty when nothing differs."""
    lines = []
    kept, taken = result.get("kept") or [], result.get("taken") or []
    if taken:
        lines.append(("The machine takes this card's new default for %d setting(s) it still had at the old one."
                      % len(taken), "info"))
    if kept:
        shown = ", ".join("%s stays %s (card: %s)" % (r["label"], r["machine"], r["card"]) for r in kept[:limit])
        more = " and %d more" % (len(kept) - limit) if len(kept) > limit else ""
        lines.append((
            "The machine keeps its own value for %d setting(s) this card changes: a machine only takes a new "
            "default for a setting it still has at the old one, and keeps one changed on it (and its master "
            "volume): %s%s. To use the "
            "card's values, set them in the machine's menu, or use %s, which puts every setting to this card's "
            "defaults (audits and high scores stay)." % (len(kept), shown, more, RESET_PATH), "warning"))
    return lines
