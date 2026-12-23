"""Work out what the app ships for Stern's official releases (PAD-2331).

    python scripts/make_shipped_reads.py D:\\Pinball\\images\\Stern\\spike2 D:\\Pinball\\images\\Stern\\spike3
    python scripts/make_shipped_reads.py <folder> ... --check          # work every answer out again and compare
    python scripts/make_shipped_reads.py --drop-stale                  # no cards here: leave out what is out of date

Reads the newest official card of each game in the folders (Stern's own file names) and writes
``pinball_decryptor/plugins/stern/data/shipped_reads.json.xz``: for each game program the table of its own
modes, the operator menu's words for them and, when no shipped port fits it, the port this app derives. A card the
app opens then needs none of that work (``plugins/stern/shipped_reads.py``).

Run it when a new build is added to the library, BEFORE its proven port is made, and again after any change to a
shipped port, a recipe, ``portgen.REVISION`` or ``stock_reader.READER_REV``. Answers that are still current are kept
without opening their card (``--all`` works them all out again).

A card with a ``.pad-build.json`` beside it, or whose game program is not the one its own manifest names, is refused.
Nothing of Stern's is written: numbers, names and menu words the app read, as its own tables already hold.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinball_decryptor.plugins.stern import port_derive, portgen, shipped_reads, stock_reader  # noqa: E402

_NAME = re.compile(r"^(?P<game>[a-z0-9_]+?)-(?P<ver>\d+(?:_\d+)+)(?:_spike[23])?"
                   r"\.Release\.\d+G\.sdcard(?:-secure)?\.raw$")
#: cards read side by side (a derivation uses four processes of its own, so those go one at a time)
READERS = 6


def official_cards(folders):
    """The newest official card of each game in *folders*."""
    best = {}
    for folder in folders:
        for name in sorted(os.listdir(folder)):
            m = _NAME.match(name)
            if m:
                ver = tuple(int(x) for x in m.group("ver").split("_"))
                if m.group("game") not in best or ver > best[m.group("game")][0]:
                    best[m.group("game")] = (ver, os.path.join(folder, name))
    return [p for _v, p in sorted(best.values(), key=lambda t: t[1])]


def _manifest(card):
    """The card's own list of its files: ``{path: (size, md5)}``."""
    from pinball_decryptor.plugins.stern import sidx, spike3, spike3_card
    from pinball_decryptor.plugins.stern.explorer import CardImage
    from pinball_decryptor.plugins.stern.info import _walk_partition
    # parity: dispatch, a Spike 3 card's games partition is opened with its key
    if spike3.is_spike3_card(card):
        from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
        vol = spike3_card.open_games(card)
        try:
            reader = Ext4Reader(vol, 0, vol.size)
            node = _walk_partition(reader, sniff=False)["sidx_node"]
            return dict(sidx.manifest_files(reader.read_file_bytes(node)) or {}) if node else {}
        finally:
            vol.close()
    with CardImage(card) as img:
        for part in sorted((p for p in img.partitions() if p.browsable), key=lambda p: -p.size):
            reader = img.reader(part.index)
            node = _walk_partition(reader, sniff=False)["sidx_node"]
            if node is not None:
                return dict(sidx.manifest_files(reader.read_file_bytes(node)) or {})
    return {}


def stock_program(card):
    """``(game, version, elf)`` of an official card; ValueError when it is not as Stern shipped it."""
    from pinball_decryptor.plugins.stern import title_reader
    from pinball_decryptor.plugins.stern.engine import BUILD_MANIFEST_SUFFIX
    if os.path.exists(card + BUILD_MANIFEST_SUFFIX):
        raise ValueError("a card PAD built, not an official one")
    game, version, elf = title_reader.game_program(card)
    want = (len(elf), hashlib.md5(elf).hexdigest())
    if not any(tuple(v) == want for v in _manifest(card).values()):
        raise ValueError("its game program is not the one its own manifest names")
    return game, version, elf


def worked_out(elf, game, version, derive=True, workers=None):
    """The entry of the game program *elf* (without ``card``), made by the app's own readers in an empty cache with
    the shipped answers off. With *derive* False a program that needs a derivation gives None."""
    sha1 = hashlib.sha1(elf).hexdigest()
    old = {k: os.environ.get(k) for k in ("PAD_TITLE_CACHE", shipped_reads.OFF_ENV)}
    cache = tempfile.mkdtemp(prefix="pad_reads_")
    os.environ.update({"PAD_TITLE_CACHE": cache, shipped_reads.OFF_ENV: "1"})
    try:
        entry = {"game": game, "version": version, "rev": stock_reader.READER_REV}
        spike3 = elf[4:5] == b"\x02"
        # parity: Spike 3 ports are never derived, each one ships
        if not spike3 and port_derive.shipped_port(portgen.Elf(elf, game), game, version) is None:
            if not derive:
                return None
            got = port_derive.ensure_port(elf, game, version, workers=workers)
            port_path, side_path, _draft = port_derive._paths(game, version)
            if os.path.isfile(side_path):         # none: a reference failed, which is not remembered
                with open(side_path, encoding="utf-8") as f:
                    entry["side"] = shipped_reads.without_timings(json.load(f))
                entry["port"] = port_derive._read(port_path) if got.path else ""
        tr = stock_reader.ensure_table(elf, game, version)
        if os.path.isfile(stock_reader.table_path(sha1)):
            with open(stock_reader.table_path(sha1), encoding="utf-8") as f:
                entry["table"] = f.read()
        stock_reader.captions_for(elf, tr.build, sha1)
        words = os.path.join(stock_reader.user_tables_dir(), "%s.captions.json" % sha1)
        if os.path.isfile(words):
            with open(words, encoding="utf-8") as f:
                entry["captions"] = json.load(f)
        return entry
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(cache, ignore_errors=True)


def out_of_date(sha1, entry):
    """Why a shipped entry is not what the app would work out now, as words; "" when it is current."""
    if entry.get("rev") != stock_reader.READER_REV:
        return "its table was made by reader %s, this is %d" % (entry.get("rev"), stock_reader.READER_REV)
    side = entry.get("side")
    if side is None:
        return ""
    ver = port_derive.port_version(entry["version"])
    if any(g == entry["game"] and port_derive.port_version(v) == ver for g, v in port_derive._shipped_list()):
        return "a port for it ships now"
    usable, _notes = port_derive.usable_references(side.get("generation"))
    if side.get("key") != port_derive.derive_key(sha1, usable):
        return "a shipped port, a recipe, an event map or portgen.REVISION changed since it was derived"
    return ""


def _job(card):
    """One card, up to a derivation: ``(card, sha1, entry or None, error)``."""
    try:
        game, version, elf = stock_program(card)
        return card, hashlib.sha1(elf).hexdigest(), worked_out(elf, game, version, derive=False), ""
    except Exception as e:                       # noqa: BLE001 - said for this card, the others go on
        return card, "", None, "%s: %s" % (type(e).__name__, e)


def _derive_job(card):
    """One card whose port must be derived: ``(card, sha1, entry, error, seconds)``."""
    t = time.time()
    try:
        game, version, elf = stock_program(card)
        return card, hashlib.sha1(elf).hexdigest(), worked_out(elf, game, version), "", time.time() - t
    except Exception as e:                       # noqa: BLE001 - as _job
        return card, "", None, "%s: %s" % (type(e).__name__, e), time.time() - t


def read_cards(cards, say=lambda s: print(s, flush=True)):
    """``({sha1: entry}, [failure words])`` of *cards*: read side by side, while the derivations go one by one."""
    got, failed, derive = {}, [], []
    with ProcessPoolExecutor(max_workers=READERS) as pool, ProcessPoolExecutor(max_workers=1) as deriver:
        # a card that needed a derivation last time goes first: its derivation is the longest job there is
        slow = {e.get("card") for e in shipped_reads.builds().values() if e.get("side")}
        cards = sorted(cards, key=lambda c: os.path.basename(c) not in slow)
        jobs = [pool.submit(_job, c) for c in cards]
        for i, j in enumerate(as_completed(jobs)):
            card, sha1, entry, err = j.result()
            name = os.path.basename(card)
            if err:
                failed.append("%s: %s" % (name, err))
            elif entry is None:
                derive.append(deriver.submit(_derive_job, card))
            else:
                got[sha1] = dict(entry, card=name)
            say("[%d/%d] %s: %s" % (i + 1, len(cards), name,
                                    "REFUSED - " + err if err else "needs a port" if entry is None else "read"))
        for j in as_completed(derive):
            card, sha1, entry, err, seconds = j.result()
            name = os.path.basename(card)
            if err:
                failed.append("%s: %s" % (name, err))
            else:
                got[sha1] = dict(entry, card=name)
            say("%s: %s (%.0f s)" % (name, "FAILED - " + err if err else "port derived" if entry.get("port")
                                     else "no port could be derived", seconds))
    return got, failed


def differences(shipped, worked):
    """The names of the parts in which two entries differ."""
    return sorted(k for k in set(shipped) | set(worked) if shipped.get(k) != worked.get(k))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folders", nargs="*")
    ap.add_argument("--check", action="store_true", help="work every answer out again and compare")
    ap.add_argument("--all", action="store_true", help="work out the current ones again too")
    ap.add_argument("--drop-stale", action="store_true", help="leave out the out of date ones, reading no card")
    ap.add_argument("--only", default="", help="only the cards whose name matches this pattern")
    ap.add_argument("--out", default=shipped_reads.DATA_PATH)
    a = ap.parse_args()
    have = dict(shipped_reads.builds(a.out))
    stale = {k: why for k, e in have.items() for why in [out_of_date(k, e)] if why}
    for k, why in sorted(stale.items()):
        print("out of date: %s %s: %s" % (have[k]["game"], have[k]["version"], why))
    if a.drop_stale:
        shipped_reads.save({k: e for k, e in have.items() if k not in stale}, a.out)
        return 0
    if not a.folders:
        ap.error("name the card folders")
    cards = [c for c in official_cards(a.folders) if re.search(a.only, os.path.basename(c))]
    t0 = time.time()
    if a.check:
        got, failed = read_cards(cards)
        names = {os.path.basename(c) for c in cards}
        ours = {k: e for k, e in have.items() if e.get("card") in names}
        for k in sorted(set(got) | set(ours)):
            diff = ["not shipped"] if k not in ours else ["not worked out"] if k not in got \
                else differences(ours[k], got[k])
            if diff:
                failed.append("%s: %s" % ((got.get(k) or ours[k])["card"], ", ".join(diff)))
        print("%d answers compared, %d wrong (%.0f s)" % (len(got), len(failed), time.time() - t0))
    else:
        current = {k: e for k, e in have.items() if k not in stale}
        done = set() if a.all else {e.get("card") for e in current.values()}
        got, failed = read_cards([c for c in cards if os.path.basename(c) not in done])
        names = {_NAME.match(os.path.basename(c)).group("game"): os.path.basename(c) for c in official_cards(a.folders)}
        # one build of each game: a replaced one goes, a game the folders do not hold stays
        keep = {k: e for k, e in current.items() if names.get(e["game"], e.get("card")) == e.get("card")}
        shipped_reads.save({**keep, **got}, a.out)
        print("%s: %d programs, %d bytes (%.0f s)"
              % (a.out, len(shipped_reads.builds(a.out)), os.path.getsize(a.out), time.time() - t0))
    for f in failed:
        print("FAILED " + f)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
