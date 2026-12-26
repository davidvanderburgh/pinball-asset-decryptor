"""Read-only technical probe of a Spike 2 card for the Image Info tab.

Everything here is derived from sources the app already understands, without
extracting anything: the on-card ``.sidx`` name (which carries the firmware
version, and outranks the vendor filename — see :func:`resolve_version`), the
MBR partition table, the ``.sidx`` validation
manifest (game folder, indexed-file count, record format, ``image.bin`` size),
the plaintext count words in the ``image.bin`` container header (sounds +
sound fragments), the game ELF's objective namespace (the title's three-letter
code, e.g. ``VEN``) and its adjustment table (how many operator settings and
high-score places the game has), plus on-card asset counts (videos by the
same 12-byte ``ftyp`` sniff the extract uses - or, for a file still as the
official release shipped it, the release table's record of it - and
images/scenes by name).  Apart
from one pass over the game ELF, the probe walks directory metadata and never
reads more than a magic-sniff of any file, so it stays quick even on a
multi-GB image.
"""

import os
import re
import struct
from collections import Counter

from ...core.image_info import human_size
from . import sidx as sidx_mod
from .explorer import CardImage

# ``<title>_<edition>-<version>.Release.<size>.sdcard.raw`` — Stern's own card
# naming (see formats._title_from_filename).  The version is digits joined by
# underscores ("1_27_0"); anything else after the dash is not a version.  The
# same convention names the on-card ``/spk/index/<...>.sidx``, which is where
# a renamed card still carries its version.
_VERSION_RE = re.compile(r"^(\d+(?:_\d+)*)$")
_EDITIONS = {"le": "LE", "pro": "Pro", "prem": "Premium",
             "premium": "Premium", "se": "SE"}


def version_from_filename(path):
    """``(version, edition)`` parsed from a vendor-named card or sidx, else
    ``(None, None)``.  ``munsters_le-1_27_0.Release.8G.sdcard.raw`` ->
    ``("1.27.0", "LE")``."""
    stem = os.path.basename(path).split(".", 1)[0]
    title, _, ver = stem.partition("-")
    version = edition = None
    if ver:
        # PAD-2173: Stern's newer builds tag the platform after the version
        # (``foo_fighters_le-1_05_0_spike2``); it is not part of the version
        ver = re.sub(r"_spike\d$", "", ver)
        m = _VERSION_RE.match(ver)
        if m:
            version = m.group(1).replace("_", ".")
    words = title.lower().split("_")
    if words and words[-1] in _EDITIONS:
        edition = _EDITIONS[words[-1]]
    return version, edition


def edition_from_folder(folder):
    """The edition named by the card's own game folder (``"turtles_le"`` ->
    ``"LE"``), or ``None``.  Every Spike 2 card keeps its assets under a
    folder named for the model, so this survives any renaming of the file."""
    words = (folder or "").lower().split("_")
    return _EDITIONS.get(words[-1]) if words else None


def resolve_version(path, sidx_name="", game_folder=""):
    """``(version, edition, source, name_version)`` — which build this card
    actually is.

    The card's own ``/spk/index/<title>_<edition>-<version>.sidx`` is the
    authority, NOT the user's filename.  A tester pointed out that the version
    lives inside the image and so survives a rename, and he is right: across
    the 40 vendor cards on hand the two agree 38 times, and both exceptions
    are cases where trusting the name is wrong —
    ``godzilla_pro-1_15_0_spike2...`` had no parsable version in its name
    until PAD-2173 (the trailing ``_spike2`` broke the pattern), and
    ``turtles_le-1_58_1.1987`` is a MODDED card whose name claims 1.58.1 while
    the card is really Stern's 1.58.0.  The filename is now only the fallback
    for a card whose index can't be read.

    *name_version* is the filename's own claim, returned only when it parsed
    AND disagrees with the card, so the caller can show both instead of
    silently overruling what the user sees in Explorer.
    """
    f_version, f_edition = version_from_filename(path)
    c_version, c_edition = ((None, None) if not sidx_name
                            else version_from_filename(sidx_name))
    version = c_version or f_version
    if not version:
        source = ""
    else:
        source = "the card's update index" if c_version else "the filename"
    name_version = (f_version if c_version and f_version
                    and f_version != c_version else None)
    edition = c_edition or edition_from_folder(game_folder) or f_edition
    return version, edition, source, name_version


def card_version_probe(path):
    """``(version_label, exact)`` — the version this card image actually is.

    The full Image-Info probe reads the game ELF and walks every asset
    directory; a version chip needs none of that.  This looks straight at
    ``/spk/index`` on the (largest-first) browsable partitions for the
    ``.sidx`` whose name carries the build — the same authority
    :func:`resolve_version` documents — plus one root listing for the game
    folder (the edition).  Sub-second on a multi-GB image, but it still
    opens the image, so call it off the UI thread and cache the answer.

    *exact* is True when the version came from the card's own index (it
    survives any renaming); False means the filename parse was the only
    signal, and callers should mark it as a guess.  ``(None, False)`` when
    neither says anything."""
    sidx_name = game_folder = ""
    try:
        with CardImage(path) as card:
            parts = [p for p in card.partitions() if p.browsable]
            parts.sort(key=lambda p: p.size, reverse=True)
            for p in parts:
                try:
                    entries = card.list_dir(p.index, "/spk/index")
                except Exception:
                    continue
                sidx_name = index_entries_name(entries)
                if not sidx_name:
                    continue
                try:
                    dirs = [e.name for e in card.list_dir(p.index, "/")
                            if e.is_dir and e.name not in ("spk",
                                                           "lost+found")
                            and not other_image_path(e.name)]
                    if len(dirs) == 1:
                        game_folder = dirs[0]
                except Exception:
                    pass
                break
    except Exception:
        pass
    version, _edition, source, _namev = resolve_version(path, sidx_name,
                                                        game_folder)
    if not version:
        return None, False
    return version, source == "the card's update index"


# The most sound records a bank can carry: ``spike2.masterdir.MAX_RECORDS``,
# repeated here so Image Info doesn't import the emulator to read two words.
_MAX_SOUND_RECORDS = 1 << 16


def container_counts(head):
    """``(sound_fragments, sounds)`` from the ``image.bin`` header, else
    ``(None, None)``.

    The container header is NOT obfuscated: it opens with its own size
    (0xb0 on most titles, 0x4d0 on the multi-category Metallica remaster)
    and carries two plaintext count words —

      * ``u32 @ 0x5c`` — the sound fragments: every audio piece the booted
        firmware's ``get_asset_descriptor`` resolver can hand out.  On Led
        Zeppelin 1.22 the resolver accepts exactly sids ``0..w5c-1`` (578),
        each landing on a master-directory record, i.e. a physical recording
        (see sfx_names for the chain).  This is NOT the game-code *sound
        request* count — requests sit a level above and chain/share
        fragments, so a tester comparing counts on Venom caught the old
        "Sound requests" label as wrong.  The request tally is not a header
        word at all; it is mined out of the game ELF's own request table by
        :mod:`spike2.sound_requests`, which takes the fragment count from
        here as its sid ceiling.
      * ``u32 @ 0x60`` — the packed cat-0 sounds.  Equals
        ``len(derive_params())`` (the Extract decode count) on every card
        with a cached derive (LZ 1.22 both editions = 549, Elvira 3 = 5597).
        On a card whose sound bank has been GROWN to hold a replacement
        longer than its slot it reads HIGHER, by one per grown sound: the
        bank carries the retired record as well as the appended one, while
        Extract reports only the sounds the game will actually play (see
        ``spike2.emulator.collapse_shadowed``).

    Verified across all 33 vendor images on hand (word @ 0x58 is always 0,
    fragments >= sounds always holds); anything off-pattern returns
    ``(None, None)`` so the caller degrades to the honest "run Extract" row.

    A grown bank may read MORE sounds than fragments (PAD-445): a grow only
    appends master-directory records and rewrites the sounds word, never the
    fragment word, so 11 code modes' 69 own sounds take Godzilla 1.16's 2534
    to 2603 past its 2599 fragments.  The fragment word is still the card's
    own then, and refusing the pair hid it from the request-table locator
    every mode sound is looked up through.  So the sounds word only has to be
    a record count the bank could hold (:data:`_MAX_SOUND_RECORDS`).
    """
    if len(head) < 0x68:
        return None, None
    hdr_size, = struct.unpack_from("<Q", head, 0)
    zero, fragments, sounds = struct.unpack_from("<III", head, 0x58)
    if not (0x68 <= hdr_size <= 0x10000) or hdr_size % 8 or zero != 0:
        return None, None
    if not (0 < fragments < 500_000 and 0 < sounds <= _MAX_SOUND_RECORDS):
        return None, None
    return fragments, sounds


# The game firmware names its objectives/flags ``OB_<CODE>_*`` / ``FG_<CODE>_*``
# with the title's own short code (OB_VEN_*, FG_STR_*, ...) — the same code
# Stern uses in its short version id ("VEN106LE").  A census of those
# prefixes recovers the code from the ELF alone: on all 33 vendor images on
# hand the true code dominates by >=3x over incidental words (VEN 102 vs
# BEAT 20, STR 56 vs CANT 7, ...).  SYS is the shared system namespace.
_TITLE_CODE_RE = re.compile(rb"(?:OB|FG)_([A-Z0-9]{2,4})_")
_TITLE_CODE_STOP = {b"SYS"}


def title_code_from_firmware(fw):
    """The title's short code ("VEN", "STR", "RUSH", ...) mined from the game
    ELF's objective namespace, or ``None`` when no prefix clearly dominates."""
    census = Counter(m.group(1) for m in _TITLE_CODE_RE.finditer(fw))
    for stop in _TITLE_CODE_STOP:
        census.pop(stop, None)
    top = census.most_common(2)
    if not top or top[0][1] < 24:
        return None
    if len(top) > 1 and top[0][1] < 3 * top[1][1]:
        return None
    return top[0][0].decode("ascii")


_VERSION_ID_EDITIONS = {"LE": "LE", "Pro": "PRO", "Premium": "PREM",
                        "SE": "SE"}


def version_id(code, version, edition):
    """Stern's short version id — ``("VEN", "1.06.0", "LE") -> "VEN106LE"``
    (title code + major/minor digits + edition), or ``None`` if the pieces
    don't assemble."""
    if not code or not version:
        return None
    parts = version.split(".")
    if len(parts) < 2:
        return None
    try:
        digits = "%d%02d" % (int(parts[0]), int(parts[1]))
    except ValueError:
        return None
    return code + digits + _VERSION_ID_EDITIONS.get(edition or "", "")


# Loose LCD UI images on the card (same list engine.extract_images uses).
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tga", ".webp")


#: PAD-1100: a compact multi-boot card (``mkmulticard.py --layout store``)
#: keeps every extra game as a whole tree INSIDE the primary's partition -
#: ``img1/``, ``img2/`` ... each with its own ``spk/index/*.sidx`` - beside a
#: shared ``.blobs`` pool.  Everything this app reads and writes is the
#: primary's tree at the partition root (see :mod:`.multiimage`), so these are
#: never part of the answer: Brombomb's GZ 1.16 + Heisei card was recorded as
#: the other image's 1.13, and Load modes then asked for a 1.13 port.
_OTHER_IMAGE = re.compile(r"^/?(?:img\d+|\.blobs)(?:/|$)")


def other_image_path(path):
    """Is *path* (``/img1/spk/index/x.sidx``) inside another image's tree on a
    compact multi-boot card (:data:`_OTHER_IMAGE`)?"""
    return bool(_OTHER_IMAGE.match(path or ""))


def _version_tuple(name):
    m = re.search(r"-(\d+)_(\d+)_(\d+)", name or "")
    return tuple(int(x) for x in m.groups()) if m else ()


def index_name(names, links=None):
    """The card's live release index among ``.sidx`` file *names* (PAD-1100).

    Stern's card keeps ``godzilla_pro-1_16_0.sidx`` and a bare
    ``godzilla_pro.sidx`` SYMLINK to it, so the link's target (*links*:
    ``{name: target}``, from a directory listing) is the answer when it names
    one of *names*.  Else the newest versioned name (an update adds a newer
    index; a card can keep the one it replaced), else the first by name - so
    the order a directory happens to list them in never decides.  ``""``
    when *names* has none."""
    names = sorted(n for n in names if n and n.lower().endswith(".sidx"))
    for n in names:
        target = ((links or {}).get(n) or "").rsplit("/", 1)[-1]
        if target and target in names and version_from_filename(target)[0]:
            return target
    versioned = [n for n in names if version_from_filename(n)[0]]
    if versioned:
        return max(versioned, key=lambda n: (_version_tuple(n), n))
    return names[0] if names else ""


def index_entries_name(entries):
    """:func:`index_name` over a ``/spk/index`` listing's entries (their
    symlinks followed)."""
    entries = [e for e in entries if not e.is_dir]
    return index_name([e.name for e in entries],
                      {e.name: e.link_target for e in entries
                       if getattr(e, "is_symlink", False) and e.link_target})


def _walk_partition(reader, sniff=True):
    """One metadata walk of a partition: the ``.sidx`` manifest, ``image.bin``,
    per-category music banks, and on-card asset counts.  Videos are the same
    12-byte ``ftyp`` sniff the extract's video scan does (Spike 2 stores them
    as extensionless ``.asset`` files); nothing larger is ever read.

    With *sniff* False the videos are left uncounted (``videos`` is None) and
    the files to sniff wait in ``found["to_sniff"]`` for
    :func:`_sniff_videos`: the sniff is the one slow part on a spinning disk
    (PAD-626), so Card details shows the rest first."""
    found = {"sidx_path": "", "sidx_node": None, "image_bin": None,
             "image_bin_path": "", "videos": None, "images": 0, "scenes": 0,
             "music_banks": 0, "game_elves": {}, "video_paths": [],
             "to_sniff": []}
    indexes = {}
    for fpath, _ino, node in reader.iter_regular_files(min_size=1,
                                                       max_depth=20):
        if other_image_path(fpath):
            continue                  # another image of a multi-boot card
        base = fpath.rsplit("/", 1)[-1]
        if fpath.endswith(".sidx") and "/spk/index/" in fpath:
            if fpath.startswith("/spk/index/") or not indexes:
                indexes[base] = (fpath, node)   # the root's, else one lower down
        elif fpath.endswith("/image.bin"):
            found["image_bin"], found["image_bin_path"] = node, fpath
        elif base.startswith("image-sc") and base.endswith(".bin"):
            found["music_banks"] += 1
        elif base == "game":
            found["game_elves"][fpath] = node
        elif fpath.endswith("/scene.radium"):
            found["scenes"] += 1
        elif fpath.lower().endswith(_IMAGE_EXTS):
            found["images"] += 1
        elif node["size"] >= 0x1000:
            found["to_sniff"].append((fpath, node))
    root = {k: v for k, v in indexes.items() if v[0].startswith("/spk/index/")}
    if root or indexes:
        found["sidx_path"], found["sidx_node"] = (root or indexes)[
            index_name(root or indexes)]
    if sniff:
        _sniff_videos(reader, found)
    return found


def _sniff_videos(reader, found, stock=True):
    """Count the videos among ``found["to_sniff"]`` into *found*.

    With *stock*, a file the official-release table vouches for (see
    :func:`_stock_known`) is not opened at all; the rest are sniffed."""
    todo = found.pop("to_sniff", None) or []
    known = _stock_known(reader, found, todo) if stock else {}
    hits = {i for i, (fpath, _n) in enumerate(todo) if known.get(fpath)}
    # The sniffs are read in the order the files sit on the card, not the
    # order the directories list them (PAD-626): in directory order each one
    # is a seek across the image.
    order = sorted((i for i, (fpath, _n) in enumerate(todo)
                    if fpath not in known),
                   key=lambda i: _first_block(reader, todo[i][1]))
    for i in order:
        try:
            b = reader.peek(todo[i][1], 12)
        except Exception:
            b = b""
        if len(b) >= 12 and b[4:8] == b"ftyp":
            hits.add(i)
    found["videos"], found["video_paths"] = 0, []
    for i, (fpath, _node) in enumerate(todo):
        if i in hits:
            found["videos"] += 1
            # The paths too, not just the count — the Compare tab
            # classifies changed files by them.
            found["video_paths"].append(fpath)
    return found


def _stock_known(reader, found, todo):
    """``{path: is_video}`` for the files in *todo* the official-release
    table can answer for (PAD-626): the card names a release the table
    records videos for, and the file's record in the card's own manifest
    and its size on the card are still the release's.  That is the trust
    the official-release check puts in a card (see stock_prints), and every
    PAD build rewrites the records of the files it changes.

    Sniffing a cold Stranger Things card on a spinning disk took 93 s, each
    of its 8,500 files a seek; an official card now opens none of them, a
    built one only the files it changed."""
    node = found.get("sidx_node")
    if node is None or not todo:
        return {}
    try:
        from . import stock_prints as sp
        name = found.get("sidx_path") or ""
        if not sp.releases_named(name):
            return {}
        manifest = sidx_mod.manifest_files(reader.read_file_bytes(node))
        release = sp.release_for(name, paths=manifest)
        vids = sp.video_set(release)
        if vids is None:
            return {}
    except Exception:                                   # noqa: BLE001
        return {}
    files = release.get("files") or {}
    known = {}
    for fpath, nd in todo:
        rel = sp._image0_path(fpath)
        rec, want = manifest.get(rel), files.get(rel)
        if (rec and want and rec[0] == want[0] == nd["size"]
                and rec[1][:sp.FILE_DIGITS] == want[1]):
            known[fpath] = rel in vids
    return known


def _first_block(reader, node):
    """Where *node*'s first byte sits on the partition (its first run's
    physical block), for reading many files in disk order; 0 when it can't
    be told, which only puts that file first."""
    try:
        runs = reader._runs(node)
    except Exception:
        return 0
    return runs[0][1] if runs else 0


def _game_elf_bytes(reader, found):
    """The game firmware ELF next to ``image.bin`` (the top-level ``game``
    symlink elsewhere on the card doesn't match the sibling path), or ``b""``.
    One bounded read — the ELF is a few tens of MB at most."""
    img_path = found["image_bin_path"]
    if not img_path:
        return b""
    here = img_path.rsplit("/", 1)[0]
    # PAD-1998: on a Spike 3 card image.bin sits in <title>/spike3/spike_menu,
    # whose "game" is the 4 MB menu program; the title's own is <title>/game.
    if here.endswith("/spike3/spike_menu"):
        here = here[:-len("/spike3/spike_menu")]
    node = found["game_elves"].get(here + "/game")
    if node is None or not (0 < node["size"] <= 256 << 20):
        return b""
    try:
        if reader.peek(node, 4) != b"\x7fELF":
            return b""
        return reader.read_file_bytes(node)
    except Exception:
        return b""


def _adjustment_rows(fw):
    """``[("Adjustments", …), ("High scores", …)]`` from the game ELF's own
    adjustment table, or ``[]`` when this build's table can't be located.

    Both numbers are firmware facts, not card contents: the operator's *chosen*
    settings and the scores actually on the board live in the machine's i2c
    NVRAM, which a card reader never sees.  What the card carries is the table
    the game seeds a fresh machine from, and that table is also the definitive
    list of what the menu offers (a tester asked for both counts).
    """
    try:
        from .adjustments import AdjustmentTable, high_score_names
        table = AdjustmentTable(fw)
    except Exception:
        return []
    # Id 0 is the AD_INVALID placeholder, never an operator-visible setting.
    total = table.count - (1 if table.names[:1] == ["AD_INVALID"] else 0)
    # Count the PLACES off the game's own high-score board (the record table
    # the Defaults tab edits), not the adjustment names that look like score
    # slots.  Counting names undercounts badly wherever a place has no score
    # adjustment of its own: TMNT keeps separate boards for co-op and for
    # 2- and 3-player team play, and only 14 of its 57 places carry an
    # adjustment, so the name census reported 27 against the 57 the Defaults
    # tab lists.  Falling back to the census keeps a build whose board table
    # can't be located reporting something rather than nothing.
    try:
        from .high_scores import HighScoreDefaults
        slots = HighScoreDefaults(fw, table).rows
    except Exception:
        slots = high_score_names(table.names)
    rows = [("Adjustments",
             "%s — operator settings in the machine's menu; the Defaults tab "
             "edits the values a fresh machine starts from"
             % format(total, ","))]
    if slots:
        rows.append(
            ("High scores",
             "%s — high-score and champion places the game keeps (the scores "
             "themselves are stored in the machine, not on the card)"
             % format(len(slots), ",")))
    return rows


#: The Videos row while the sniff is still running (PAD-626).
VIDEOS_COUNTING = "counting…"


def _data_partition_probe(card, early=None):
    """``(firmware_rows, asset_rows, sidx_name, title_code, game_folder)``
    from the card's data partition.

    Walks browsable partitions largest-first (the data partition carrying the
    sidx + assets is the largest ext partition) and stops at the first one
    with a ``.sidx``; falls back to the largest if none has one.

    *early*, when given, is called with the same five values before the
    videos are counted (the Videos row reads :data:`VIDEOS_COUNTING`, and the
    official-release row, which needs the videos, is not there yet): on a
    card on a spinning disk the count is most of the read (PAD-626)."""
    parts = [p for p in card.partitions() if p.browsable]
    parts.sort(key=lambda p: p.size, reverse=True)
    best = None
    for p in parts:
        reader = card.reader(p.index)
        found = _walk_partition(reader, sniff=False)
        if best is None:
            best = (reader, found)
        if found["sidx_node"] is not None:  # the sidx lives here — this is it
            best = (reader, found)
            break
    if best is None:
        return [], [], "", None, ""
    reader, found = best
    sidx_path, sidx_node = found["sidx_path"], found["sidx_node"]
    image_bin = found["image_bin"]

    rows = []
    recs, fmt = {}, None
    if sidx_node is not None:
        try:
            recs, _crc, fmt = sidx_mod.parse_records(
                reader.read_file_bytes(sidx_node))
        except Exception:
            recs, fmt = {}, None
    # Record paths are card-relative ("led_zeppelin_pro/image.bin") — the
    # leading folder is the firmware's own game identifier, reliable even
    # on a renamed card.
    folders = {r.split("/", 1)[0] for r in recs if "/" in r}
    game_folder = next(iter(folders)) if len(folders) == 1 else ""
    if game_folder:
        rows.append(("Game folder", game_folder))
    if recs:
        rows.append(("Validated files", "%s (%s manifest)"
                     % (format(len(recs), ","), fmt)))
    elif sidx_path:
        rows.append(("Validation manifest",
                     os.path.basename(sidx_path) + " (unreadable)"))
    if image_bin is not None:
        rows.append(("Asset container", "image.bin — %s (%s bytes)"
                     % (human_size(image_bin["size"]),
                        format(image_bin["size"], ","))))

    # Counted from the card itself, no Extract needed (David).  The sound and
    # sound-fragment counts are the container header's own plaintext words
    # (see container_counts) — a tester: the old row could only say "run
    # Extract", and asked for the second count separately.
    fragments = sounds = None
    if image_bin is not None:
        try:
            fragments, sounds = container_counts(reader.peek(image_bin, 0x68))
        except Exception:
            fragments = sounds = None

    # One ELF read serves the title code, the adjustment/high-score counts and
    # the sound-request tally, so the extra rows cost a parse rather than
    # another pass over the card.  Read before the asset rows are assembled:
    # the request count belongs beside the other two sound tallies.
    try:
        fw = _game_elf_bytes(reader, found)
    except Exception:
        fw = b""
    requests = None
    if fw and fragments:
        try:
            from .spike2.sound_requests import count_sound_requests
            requests = count_sound_requests(fw, fragments)
        except Exception:
            requests = None

    asset_rows = [
        ("Videos", VIDEOS_COUNTING),
        ("Images", format(found["images"], ",")),
        ("Scenes", format(found["scenes"], ",")),
    ]
    if sounds is not None:
        asset_rows.append(
            ("Sounds", "%s — packed in image.bin; Extract decodes them "
                       "to WAVs" % format(sounds, ",")))
        asset_rows.append(
            ("Sound fragments", "%s — audio pieces the firmware can "
                                "resolve and play (the game's sound "
                                "requests chain and share them)"
             % format(fragments, ",")))
        if requests is not None:
            asset_rows.append(
                ("Sound requests", "%s — the calls the game code can make to "
                                   "play audio; each one chains one or more "
                                   "fragments (from the game's own request "
                                   "table, not a header count)"
                 % format(requests, ",")))
    else:
        asset_rows.append(
            ("Sounds", "packed inside image.bin — run Extract to decode "
                       "and count them"))
    if found["music_banks"]:
        asset_rows.append(
            ("Music banks", "%d (per-category image-scNN.bin song banks)"
             % found["music_banks"]))

    title_code = None
    try:
        if fw:
            title_code = title_code_from_firmware(fw)
            rows.extend(_adjustment_rows(fw))
    except Exception:
        title_code = None
    sidx_name = os.path.basename(sidx_path)
    if early is not None:
        early(list(rows), list(asset_rows), sidx_name, title_code,
              game_folder)

    _sniff_videos(reader, found)
    asset_rows[0] = ("Videos", format(found["videos"], ","))
    # Is this the card Stern released, or one built from it (PAD-426)?  The
    # version above comes from the update index, which a built card keeps,
    # so a custom card read as the stock build until this row.
    try:
        from .stock_prints import check_walked
        stock = check_walked(reader, found)
    except Exception:                                   # noqa: BLE001
        stock = None
    if stock and stock["status"] != "unreadable":
        rows.insert(0, ("Official release", stock["text"]))
    return rows, asset_rows, sidx_name, title_code, game_folder


def _multi_image_section(path):
    """``[("Games on this Card", rows)]`` for a multi-boot card, else ``[]``.

    A card with one game says nothing here — the Firmware section above
    already names it.  A card with several is the case the report exists for
    (PAD-122): the version, the asset counts and every other row above
    describe the FIRST image only, because that is the one the app reads.
    """
    from .multiimage import images_for_path, pretty
    try:
        images = images_for_path(path)
    except Exception:
        return []
    if len(images) < 2:
        return []
    rows = [("Boot menu", "%d games — this card boots into a menu that picks "
                          "one" % len(images))]
    for i, img in enumerate(images):
        rows.append(
            ("Game %d" % (i + 1),
             "%s  (p%d%s)%s"
             % (pretty(img), img.part,
                "/" + img.subdir if img.subdir else "",
                "  — the one this app extracts and writes; everything above "
                "describes it" if i == 0 else "")))
    return [("Games on this Card", rows)]


def card_info(path, partial=None):
    """Image-Info sections for a Spike 2 card image.

    *partial*, when given, is called once with the report as it stands
    before the videos are counted (see :func:`_data_partition_probe`), so
    the page can show it while the slow part runs (PAD-626)."""
    multi = _multi_image_section(path)
    partitions = []
    try:
        with CardImage(path) as card:
            for p in card.partitions():
                partitions.append(
                    ("Partition %d" % p.index,
                     "%s — %s" % (p.label, human_size(p.size))))
            early = None
            if partial is not None:
                def early(*probe):
                    partial(_card_sections(path, probe, multi, partitions))
            probe = _data_partition_probe(card, early=early)
    except Exception as e:
        probe = ([("Card read", "Could not open: %s" % e)], [], "", None, "")
    return _card_sections(path, probe, multi, partitions)


def _card_sections(path, probe, multi, partitions):
    """:func:`card_info`'s sections from :func:`_data_partition_probe`'s
    five values (*probe*), the multi-boot section and the partition rows."""
    fw_rows, asset_rows, sidx_name, title_code, game_folder = probe
    firmware = [("System", "Stern Spike 2")]
    # The card's own update index outranks the filename entirely — the build
    # is a fact about the image, not about what the file happens to be called
    # (a tester).  The name is only the fallback, and a name that disagrees
    # gets said out loud rather than silently dropped.
    version, edition, version_src, name_version =         resolve_version(path, sidx_name, game_folder)
    if version:
        firmware.append(("Version", "%s  (from %s)" % (version, version_src)))
    if name_version:
        firmware.append(
            ("Filename version",
             "%s — the file name disagrees with the card; this image was "
             "renamed or relabelled, and the version above is the one the "
             "machine reports" % name_version))
    if edition:
        firmware.append(("Edition", edition))
    vid = version_id(title_code, version, edition)
    if vid:
        firmware.append(("Version ID", vid))
    firmware.extend(fw_rows)
    sections = [("Firmware", firmware)]
    sections.extend(multi)
    if asset_rows:
        sections.append(("Assets on Card", asset_rows))
    if partitions:
        sections.append(("Partitions", partitions))
    # The Spike 2 audio engine is fixed-rate: every decoded sound is 44.1 kHz
    # (see engine.py's WAV writer) — there is no per-card rate to parse.
    sections.append(("Sound System", [("Sample rate", "44,100 Hz")]))
    return sections
