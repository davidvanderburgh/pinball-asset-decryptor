"""Transfer a user's pending mods from one extract folder to another — the
"I modded version N, now version N+1 shipped, move my work over" workflow.

Mods live as two artifacts inside an extract folder (see :mod:`staged_changes`
and :mod:`text_manifest`):

* ``.staged_changes.json`` — the Replace-Audio/Video/Image assignments
  (``rel_path -> external replacement file``) plus the per-slot audio Loop/Keep
  flags, the trim toggles, and the Defaults tab's staged settings / high-score
  slots.
* ``text/strings.tsv`` — the on-screen-text edits, keyed by the *original*
  string.

Transferring is not a blind copy, because a new firmware version can change the
asset layout.  Two hazards, handled differently:

* **Audio** slots are ``audio/idxNNNN.wav`` where ``NNNN`` is the master-
  directory index.  A new version can insert / remove / reorder sounds, so the
  same index can be a *different sound*.  We therefore match audio by the
  **content of the stock WAV** (a cheap size + head/tail digest), not by the raw
  index — so a replacement follows its sound even if it moved to a new index,
  and an index that now holds a *different* sound is flagged rather than
  silently mis-applied.  The stock bytes are NOT always the ones at
  ``audio/idxNNNN.wav``: building writes the replacement over the extracted
  file, so :func:`_stock_path` reads the ``.orig/`` snapshot for any slot that
  has one, and :func:`_plan_audio` falls back to the two folders' Extract
  baselines when even that is missing.
* **Image / Video / Text** are keyed by stable identities: loose images and
  videos by rel path / on-card path, scene textures by the manifest's asset
  card path, radium-embedded images by (radium card path, occurrence ordinal)
  — and because radium images are extracted content-deduplicated, ONE source
  image can own SEVERAL occurrence slots, each of which may be a distinct
  file on the target side; the remap fans a single source rel out to every
  target rel it identifies.  Font glyph slices key one level deeper, by
  (radium card path, atlas occurrence ordinal, char).  For text the key is
  the original string.  A rel_path / original that no longer exists in the
  target is dropped (a safe no-op), never re-pointed.  The user's renamed
  image groups (``image_group_tags``) ride along too — their group keys are
  container identities that transfer when the container still exists.
  A video slot's RANDOM CLIPS (``video_variants``, PAD-446: the slot's extra
  clips, one played at random each time) follow the slot exactly as its
  replacement does (:func:`_plan_video`), list and all.

Every one of those on-card identities begins with the card's **game folder**,
which Stern names after the MODEL of the title (``godzilla_pro`` on a Pro card,
``godzilla_le`` on the Premium/LE build of the same game).  A transfer between
the two models therefore shares no identity at all unless that one component is
swapped, which is what :func:`_model_remap` does — see its docstring for why the
rest of the path lines up exactly.

``plan_transfer`` computes a reconciliation report without touching anything;
``apply_transfer`` merges the resolved edits into the target folder — and
records what it wrote under the source folder's key, so transferring the same
old extract onto the same folder a second time replaces that result rather
than stacking a second one on top of it.  Nothing here re-encodes or writes
card data — the user still runs Write against the new extract afterwards,
which re-encodes each replacement for the new firmware.

There is also a second source of mods this module can recover: game code that
was modded *outside* this app (another tool wrote the replacements into the
firmware itself) and then extracted.  Such an extract has no sidecar — the mods
are baked into the decoded files.  :func:`diff_baked_mods` detects them by
diffing the modded extract against a **stock extract of the same version**,
producing the same ``saved``-shaped assignment maps (each detected slot's
replacement is the modded extract's own file), which then feed
``plan_transfer``/``apply_transfer`` via their ``saved``/``src_saved``
overrides — with the *stock* extract as the transfer source, so the content
matching still keys off stock sounds.

Both baked-mod routes (:func:`diff_baked_mods` and :func:`plan_direct_diff`)
diff by file bytes, but an image pair that decodes to identical pixels is NOT
a mod — vendor re-bakes and external-tool re-encodes change the compression /
metadata without touching a pixel — so those are skipped (and counted) rather
than staged.
"""

import bisect
import hashlib
import os
import re
import time

from . import (checksums, session_log, staged_changes, staged_originals,
               text_manifest)

# Slot categories that carry ``rel_path -> replacement`` assignment maps.
_ASSIGN_KEYS = ("audio", "video", "image")
# PAD-446: a video slot's random clips, ``rel_path -> [clip, ...]``; they pair
# with the slot exactly as a video replacement does.
_VARIANT_KEY = "video_variants"
# What a random clip is called in the game's video bank, and so what an extract
# of a card built with one names its file: ``<the slot's name>__PadVar<k>``
# (plugins/stern/clip_variants.NAME_FORMAT; k = 2 for the first extra clip).
_VARIANT_NAME_RE = re.compile(r"^(?P<base>.+)__PadVar(?P<k>\d+)$")
# PAD-494: a Stern project's music modes, ``staged_changes.sound_modes_of``: a
# sound's files for the other modes pair with the sound exactly as its
# replacement does (by the stock sound's content), their loudness with them.
_SOUND_MODES_KEY = staged_changes.SOUND_MODES_KEY
# Per-audio-slot flag maps that must follow a remapped audio key (the loudness
# offset is a number rather than a flag, but it is per-slot state that belongs
# to the replacement, so it travels with it).
#: PAD-1908: the Stern Audio tab's named profiles of loudness and EQ (audio_profiles.carry)
from ..plugins.stern import audio_profiles as _profiles  # noqa: E402
_PROFILES_KEY = _profiles.STAGED_KEY

_AUDIO_FLAG_KEYS = ("audio_loop", "audio_keep", "audio_levels", "audio_eq")
# Toggle values copied verbatim (not per-slot).
_TOGGLE_KEYS = ("audio_trim", "audio_cut", "video_trim", "video_no_conversion",
                "video_best_quality", "video_own_sound",
                "menu_expose_through",
                # PAD-755: a Home Edition's coin door; a target that has one
                # already, or can't be read, is left alone at build time
                "coin_door",
                # PAD-786: a final wizard that does not end the game; a target
                # whose final wizard the app doesn't know is left alone
                "final_wizard",
                # PAD-1010: topper-only features unlocked without the topper; a
                # target with no such feature the app can unlock is left alone
                "topper")
# Staged Defaults-tab edits.  These need no reconciliation at all: they are
# keyed by the firmware's own ``AD_`` names and high-score slot labels, which
# are the same words on a new version and on the other model of the same title
# (a tester building a Pro edition of his Prem/LE work), and the build-time
# apply already skips a name the target image doesn't carry and pulls every
# value into that image's own range.  Merged per key so an edit already made
# on the target wins.
# ``setting_ranges`` (PAD-750) is keyed the same way and pulled into the
# target the same way: a name it doesn't carry is skipped at build time.
_MERGE_KEYS = ("settings", "high_scores", "setting_ranges")

_HEAD = 256 * 1024
_TAIL = 64 * 1024


def content_signature(path):
    """A cheap, collision-safe signature of a file's *content*: its size plus a
    digest of the head and tail.  Two distinct extracted sounds never collide in
    practice (their WAV headers + leading samples differ), and it's fast even for
    a multi-hundred-MB music track.  Returns ``None`` if the file is unreadable.
    """
    try:
        size = os.path.getsize(path)
    except OSError:
        return None
    h = hashlib.md5()
    try:
        with open(path, "rb") as f:
            h.update(f.read(_HEAD))
            if size > _HEAD + _TAIL:
                f.seek(-_TAIL, os.SEEK_END)
                h.update(f.read(_TAIL))
    except OSError:
        return None
    return (size, h.hexdigest())


def wav_frame(data):
    """``(data_offset, bytes_per_frame)`` of a PCM WAV in memory, or ``None``.

    Minimal on purpose: enough to walk to the samples of the decoder's own
    output (canonical 44-byte header) without pulling in :mod:`wave`.

    Public because the head of a decoded sound is where the Spike 2 codec's
    artefacts live, and more than one comparison has to step over them: this
    one pairs a mod to its sound, :mod:`core.audio_compare` diffs two builds.
    """
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    pos = 12
    chan = bits = 0
    while pos + 8 <= len(data):
        cid = data[pos:pos + 4]
        size = int.from_bytes(data[pos + 4:pos + 8], "little")
        body = pos + 8
        if cid == b"fmt " and size >= 16:
            chan = int.from_bytes(data[body + 2:body + 4], "little")
            bits = int.from_bytes(data[body + 14:body + 16], "little")
        elif cid == b"data":
            fb = chan * (bits // 8)
            return (body, fb) if fb else None
        pos = body + size + (size & 1)
    return None


def _one_sample_apart(path_a, path_b):
    """True when two decoded WAVs are the SAME sound, one sample apart: same
    header, and one file's samples are the other's shifted a frame later behind
    a single stray sample.

    That is not a hypothetical.  Until the Spike 2 decode was made independent
    of how the catalog splits across worker processes (see
    ``plugins/stern/spike2/emulator.Spike2Emu._resolve_entry``), a card could
    decode a scale through the codec's alias entry, which emits the layout
    predecessor's body word as sample 0 and pushes everything else along one.
    Measured on Godzilla LE 1.13: 29 of 2523 sounds came out that way in one
    run and not the next.  Audibly it is a faint tick at the head; to a matcher
    keyed on content it is a different sound, so every mod on it silently
    failed to transfer -- across two extracts of the SAME card, never mind two
    models.  Extracts made before that fix are on people's disks, so pairing
    has to survive it rather than send them off to re-extract two cards.

    Only reached for a pick that found no exact-content match, and only against
    targets of the identical byte size, so it costs two reads of one sound.
    """
    try:
        with open(path_a, "rb") as f:
            a = f.read()
        with open(path_b, "rb") as f:
            b = f.read()
    except OSError:
        return False
    if len(a) != len(b) or a == b:
        return False
    head = wav_frame(a)
    if head is None or head != wav_frame(b) or a[:head[0]] != b[:head[0]]:
        return False
    off, fb = head
    if len(a) - off <= fb:
        return False
    return (a[off + fb:] == b[off:len(b) - fb]
            or b[off + fb:] == a[off:len(a) - fb])


def _lead_in_apart(path_a, path_b):
    """True when two decoded WAVs are the SAME sound whose FIRST FRAME holds
    a different value — same header, identical from the second frame on.

    The sibling of :func:`_one_sample_apart`, and just as real.  A Spike 2
    sound's first decoded frame is read from the word BELOW its body, i.e.
    out of whatever ``image.bin`` packs in front of it, so a build that
    repacks changes that one sample on every sound at once and nothing else:
    measured on Jaws LE 1.01 vs 1.02, all 1,733 sounds differ in exactly
    their first 2 (mono) or 4 (stereo) bytes.  To a matcher keyed on content
    that is a whole catalog of different sounds, so not one mod would carry
    to the new version -- and the Compare tab, which forgives the same frame
    (:mod:`core.audio_compare`), would be sitting there saying the audio is
    unchanged.

    Same guards as its sibling: only reached when nothing matched exactly,
    only against targets of the identical byte size."""
    try:
        with open(path_a, "rb") as f:
            a = f.read()
        with open(path_b, "rb") as f:
            b = f.read()
    except OSError:
        return False
    if len(a) != len(b) or a == b:
        return False
    head = wav_frame(a)
    if head is None or head != wav_frame(b) or a[:head[0]] != b[:head[0]]:
        return False
    off, fb = head
    return len(a) > off + fb and a[off + fb:] == b[off + fb:]


def _abs(root, rel):
    return os.path.join(root, rel.replace("/", os.sep))


def _stock_exists(root, rel):
    return os.path.isfile(_abs(root, rel))


def _stock_path(root, rel):
    """Path holding *rel*'s PRISTINE, as-extracted bytes.

    Not always ``root/rel``: the Replace tabs stage an edit by writing the
    converted replacement *over* the extracted file and parking the original in
    ``.orig/`` (:mod:`core.staged_originals`), so in any project the user has
    actually BUILT — which is how you get a card — every modded slot holds the
    replacement.  Audio pairs across versions and models by content, so reading
    the replacement there matches nothing in the target and the sounds the user
    modded (the only ones a transfer is about) all flag or drop.  Prefer the
    snapshot; fall back to the file itself for an un-built folder.
    """
    return staged_originals.snapshot_path(root, rel) or _abs(root, rel)


# Stable per-slot tokens in extracted WAV names, mirroring the Stern engine's
# ``_wav_idx`` / ``_MUSIC_WAV_RE`` (plugins/stern/engine.py): every naming
# option (duration prefix, Auto-transcribe rename) preserves the ``idxNNNN``
# token / ``music_catNN_MMMM`` prefix, so two extracts of the same version pair
# up slot-for-slot even if they were extracted with different naming settings.
_IDX_TOKEN_RE = re.compile(r"\bidx0*(\d+)", re.IGNORECASE)
_MUSIC_TOKEN_RE = re.compile(r"(music_cat\d+_\d+)", re.IGNORECASE)


def audio_slot_key(name):
    """A naming-setting-independent identity for an extracted audio file.

    Public because the Compare report's per-sound diff (:mod:`audio_compare`)
    has to pair the same two folders up the same way this does."""
    stem = os.path.splitext(name)[0]
    m = _MUSIC_TOKEN_RE.search(stem)
    if m:
        return ("music", m.group(1).lower())
    m = _IDX_TOKEN_RE.search(stem)
    if m:
        return ("idx", int(m.group(1)))
    return ("name", os.path.normcase(name))


def _audio_by_slot_key(root):
    """``{slot_key: rel}`` for every WAV under *root*/audio (flat, like the
    extract lays them out).  Sorted so a duplicate key deterministically keeps
    the first name."""
    d = os.path.join(root, "audio")
    out = {}
    if os.path.isdir(d):
        for name in sorted(os.listdir(d)):
            if name.startswith(".") or not name.lower().endswith(".wav"):
                continue
            out.setdefault(audio_slot_key(name), "audio/" + name)
    return out


# ---- sounds across versions: paired by the game's sound requests (PAD-2252) ----------------
#: Extract's sidecar of the game's sound requests (``plugins/stern/clip_sounds.REQUESTS_TSV``):
#: one row per request number, ``request idx sids name [also]``.
REQUESTS_TSV = "sound_requests.tsv"
#: below this share of request pairs being the same sound, two tables are not one game's
#: numbering (another program), and the pairing is not used
_REQUEST_AGREEMENT = 0.2


def _request_sounds(root):
    """``{request: [idx, ...]}`` from *root*'s :data:`REQUESTS_TSV`: the sounds each request
    plays, its first ones (``idx``) then its later parts (``also``).  ``{}`` when the extract
    has no table (not a Stern extract, or one that predates it)."""
    out = {}
    try:
        with open(os.path.join(root, REQUESTS_TSV), encoding="utf-8") as f:
            for line in f:
                cols = line.rstrip("\n").split("\t")
                if line.startswith("#") or not cols[0].isdigit():
                    continue
                idx = []
                for col in (cols[1:2] + cols[4:5]):
                    idx += [int(i) for i in col.split(",") if i.strip().isdigit()]
                if idx:
                    out[int(cols[0])] = idx
    except (OSError, UnicodeDecodeError):
        return {}
    return out


def _longest_rising(pairs):
    """The longest run of *pairs* (sorted by their first number) whose second numbers rise
    too: the anchors that agree on one order, with the stray ones that cross it dropped."""
    tails, tail_at, prev = [], [], [None] * len(pairs)
    for i, (_a, b) in enumerate(pairs):
        k = bisect.bisect_left(tails, b)
        if k:
            prev[i] = tail_at[k - 1]
        if k == len(tails):
            tails.append(b)
            tail_at.append(i)
        else:
            tails[k], tail_at[k] = b, i
    out, i = [], tail_at[-1] if tail_at else None
    while i is not None:
        out.append(pairs[i])
        i = prev[i]
    return out[::-1]


def _request_map(old, new, old_dir, new_dir):
    """``{old request: new request}``: the two builds' request numbers lined up.

    A new version keeps its requests in order but can add some, which moves every later number
    (Jurassic Park LE 1.15 to 1.16: five new near the start, the rest moved up by five).  So the
    numbers are lined up on anchors: requests whose sound is the same sound in both builds
    (:func:`_same_sound`) and the only one of its length in either build's requests.  A request
    between two anchors that moved it by the same amount moves by that amount too.  Between two that disagree (where the new requests went
    in) it is left out, never guessed.  With no anchors at all (every sound modded) the numbers
    are taken as they are, which is what a version that adds no requests does."""
    def first_sizes(table, root):
        paths, count = {}, {}
        for req, idx in table.items():
            path = os.path.join(root, "audio", _idx_name(root, idx[0]))
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            paths[req] = (size, path)
            count[size] = count.get(size, 0) + 1
        return {r: v for r, v in paths.items() if count[v[0]] == 1}
    so, sn = first_sizes(old, old_dir), first_sizes(new, new_dir)
    by_size = {v[0]: (r, v[1]) for r, v in sn.items()}
    anchors = []
    for r, (size, path) in so.items():          # the size finds it, the audio confirms it
        hit = by_size.get(size)
        if hit is not None and _same_sound(path, hit[1]):
            anchors.append((r, hit[0]))
    anchors = _longest_rising(sorted(anchors))
    if not anchors:
        return {r: r for r in old if r in new}
    at = [a for a, _b in anchors]
    out = {}
    for r in old:
        k = bisect.bisect_left(at, r)
        if k < len(at) and at[k] == r:
            out[r] = anchors[k][1]
            continue
        below = anchors[k - 1][1] - anchors[k - 1][0] if k else None
        above = anchors[k][1] - anchors[k][0] if k < len(at) else None
        shift = below if above is None else above if below is None else (
            below if below == above else None)
        if shift is not None and r + shift in new:
            out[r] = r + shift
    return out


def _idx_name(root, idx):
    """The file name of sound *idx* under *root*/audio (``idxNNNN.wav`` or, named by the
    Sound Test, ``idxNNNN - NAME.wav``), cached per folder."""
    names = _IDX_NAMES.get(root)
    if names is None:
        names = _IDX_NAMES[root] = {k[1]: rel[len("audio/"):] for k, rel in
                                    _audio_by_slot_key(root).items() if k[0] == "idx"}
    return names.get(idx, "idx%04d.wav" % idx)


_IDX_NAMES = {}


def request_sound_pairs(old_dir, new_dir):
    """``{old idx: new idx}``: each sound of one build paired with the same sound of another
    build of the game, through the request numbers the game's code plays them by.

    A new version reshuffles the sound numbers (Godzilla Pro 1.16 to 1.17: not one kept its
    number), but its requests keep their order, and a mod made with any tool swaps the audio and
    leaves the game code's table alone.  The request numbers are lined up first
    (:func:`_request_map`: a version can add requests, which moves the later numbers).  Measured on
    Godzilla Pro 1.16 vs 1.17 and Jurassic Park LE 1.15 vs 1.16: every pair the same sound.  Only
    one-to-one pairs are kept (a sound two requests send to different places is left out).
    ``None`` when either has no table."""
    old, new = _request_sounds(old_dir), _request_sounds(new_dir)
    if not old or not new:
        return None
    _IDX_NAMES.pop(old_dir, None)
    _IDX_NAMES.pop(new_dir, None)
    fwd, back = {}, {}
    for req, new_req in _request_map(old, new, old_dir, new_dir).items():
        old_idx, new_idx = old[req], new.get(new_req)
        if not new_idx or len(new_idx) != len(old_idx):
            continue
        for a, b in zip(old_idx, new_idx):
            fwd.setdefault(a, set()).add(b)
            back.setdefault(b, set()).add(a)
    return {a: next(iter(bs)) for a, bs in fwd.items()
            if len(bs) == 1 and len(back[next(iter(bs))]) == 1}


def _same_sound(path_a, path_b):
    """True when two extracted sounds are the same sound: identical, or apart only by the
    decoder's one-sample or first-frame wobble (:func:`_one_sample_apart`,
    :func:`_lead_in_apart`), which every sound of a rebuilt card shows."""
    if not _files_differ(path_a, path_b):
        try:
            return os.path.getsize(path_a) == os.path.getsize(path_b)
        except OSError:
            return False
    try:
        if os.path.getsize(path_a) != os.path.getsize(path_b):
            return False
    except OSError:
        return False
    return _one_sample_apart(path_a, path_b) or _lead_in_apart(path_a, path_b)


def _slot_group(rel):
    """The set a named sound belongs to: ``music_cat08_0001.wav`` is song 1 of category 8,
    and a new version can put a category's songs in another order."""
    return re.sub(r"_\d+$", "", os.path.splitext(os.path.basename(rel))[0]).lower()


def _named_slots_across_versions(modded_dir, stock_dir, mod_keys, stk_keys):
    """The named sounds (the licensed songs, ``music_catNN_MMMM``) of a modded extract lined
    up with a stock extract of another version, by their audio, not their names: a new version
    can reorder a category's songs (Foo Fighters LE 1.04 to 1.05: songs 1 and 2 of category 8
    swapped places).  Returns ``({"mods": {modded_rel: stock_rel}, "unpaired": [modded_rel]},
    unchanged count)``.

    A song that is the same sound as a stock one is unchanged, wherever it moved to (when two
    modded slots hold one stock song, the one under its own name keeps it and the other is a
    mod).  A changed song goes onto its own name's stock slot when no unchanged song took that
    slot, else onto the one slot of its category left over, else it is not placed."""
    mods = {k: r for k, r in mod_keys.items() if k[0] != "idx"}
    stks = {k: r for k, r in stk_keys.items() if k[0] != "idx"}
    by_size = {}
    for r in stks.values():
        try:
            by_size.setdefault(os.path.getsize(_abs(stock_dir, r)), []).append(r)
        except OSError:
            pass
    hits = {}
    for key, m in mods.items():
        mp = _abs(modded_dir, m)
        try:
            size = os.path.getsize(mp)
        except OSError:
            continue
        cands = sorted(by_size.get(size, ()), key=lambda r: r != stks.get(key))
        hit = next((r for r in cands if _same_sound(mp, _abs(stock_dir, r))), None)
        if hit is not None:
            hits[m] = hit
    owner = {}
    for key, m in mods.items():
        h = hits.get(m)
        if h is not None and (h not in owner or stks.get(key) == h):
            owner[h] = m
    unchanged = {m for h, m in owner.items()}
    taken = set(owner)
    out = {"mods": {}, "unpaired": []}
    for key, m in mods.items():
        if m in unchanged:
            continue
        own = stks.get(key)
        if own is not None and own not in taken:
            target = own
        else:
            left = [r for r in stks.values() if r not in taken and _slot_group(r) == _slot_group(m)]
            target = left[0] if len(left) == 1 else None
        if target is None:
            out["unpaired"].append(m)
        else:
            out["mods"][m] = target
            taken.add(target)
    return out, len(unchanged)


def audio_mods_across_versions(modded_dir, stock_dir, log_cb=None):
    """Find the sounds a modded extract changed, against a stock extract of ANOTHER version
    (or the other model) of the same game, with no stock twin of the modded one.

    Returns ``None`` when the two can't be lined up (no request table on either side, or the
    tables are not one game's numbering), else::

        {"mods": {stock_rel: modded_abs}, "paired": int,
         "unpaired": [modded_rel, ...],   # changed sounds no request reaches
         "moved": [(modded_rel, stock_rel), ...]}

    A modded sound that differs from the stock sound its request plays is staged onto that
    stock sound.  ``moved`` names the staged ones that are another stock sound swapped in (a
    common mod, but a factory that gives a request a different sound looks the same, so the
    caller lists them).  A changed sound no request reaches has no stock sound to go onto, so it
    is never guessed at: those are ``unpaired``, for the user to place by hand.  The factory's own
    re-recordings between the versions are found as mods as well; there is no telling them
    apart without a stock twin, so the caller says so."""
    log = log_cb or (lambda *_a, **_k: None)
    pairs = request_sound_pairs(modded_dir, stock_dir)
    if not pairs:
        return None
    mod_keys = _audio_by_slot_key(modded_dir)
    stk_keys = _audio_by_slot_key(stock_dir)
    rel_pair = {}
    for a, b in pairs.items():
        m, s = mod_keys.get(("idx", a)), stk_keys.get(("idx", b))
        if m and s:
            rel_pair[m] = s
    named, named_agree = _named_slots_across_versions(modded_dir, stock_dir, mod_keys, stk_keys)
    log("Lining up %d sound(s) by the game's sound requests (the stock extract is another "
        "version)..." % len(mod_keys))
    by_sig, by_size = {}, {}
    for rel in stk_keys.values():
        p = _abs(stock_dir, rel)
        sig = content_signature(p)
        if sig is not None:
            by_sig.setdefault(sig, rel)
            by_size.setdefault(sig[0], []).append(rel)
    out = {"mods": {s_: os.path.abspath(_abs(modded_dir, m_)) for m_, s_ in named["mods"].items()},
           "paired": named_agree + len(named["mods"]), "unpaired": list(named["unpaired"]),
           "moved": []}
    agree = named_agree
    for i, (key, m) in enumerate(mod_keys.items(), 1):
        if i % 250 == 0:
            log("  ...%d/%d sounds compared" % (i, len(mod_keys)))
        if key[0] != "idx":                   # songs: lined up by their audio above
            continue
        mp = _abs(modded_dir, m)
        s = rel_pair.get(m)
        if s is not None:
            out["paired"] += 1
            if _same_sound(mp, _abs(stock_dir, s)):
                agree += 1
                continue
        sig = content_signature(mp)
        if sig is None:
            continue
        hit = by_sig.get(sig)
        if hit is None:
            hit = next((r for r in by_size.get(sig[0], ())
                        if _same_sound(mp, _abs(stock_dir, r))), None)
        if hit is not None:
            if s is not None:               # another stock sound swapped in: carried as a mod
                out["moved"].append((m, hit))
                out["mods"][s] = os.path.abspath(mp)
            continue
        if s is None:
            out["unpaired"].append(m)
        else:
            out["mods"][s] = os.path.abspath(mp)
    if out["paired"] and agree < _REQUEST_AGREEMENT * out["paired"]:
        log("The two extracts' sound requests don't line up (%d of %d paired sounds match), so "
            "they aren't one game's numbering." % (agree, out["paired"]), "warning")
        return None
    log("Sounds: %d changed by your mods (%d of them another stock sound swapped in), %d the "
        "same as stock, %d changed but not reached by any request."
        % (len(out["mods"]), len(out["moved"]), agree, len(out["unpaired"])))
    _log_lines(log, [("warning", "  swapped in: %s holds the audio of stock %s" % (m_, h))
                     for m_, h in out["moved"][:20]])
    if out["unpaired"]:
        lines = [("warning", "  not carried (no stock sound to line it up with): %s" % m_)
                 for m_ in out["unpaired"][:40]]
        if len(out["unpaired"]) > 40:
            lines.append(("warning", "  ...and %d more" % (len(out["unpaired"]) - 40)))
        _log_lines(log, lines)
    return out


def _walk_rels(root, topdir):
    """Forward-slash rel paths of every file under *root*/*topdir*
    (recursive — images nest, e.g. ``images/scene_textures/``), skipping
    dot-entries and the extractor's own bookkeeping files
    (:data:`staged_changes.NON_SLOT_EXTS` — ``manifest.txt``,
    ``radium_images.txt``, ``scene_layout.json`` …: they list content-hashed
    names and per-version offsets, so they ALWAYS differ between two extracts,
    and they are never slots).  Empty when the folder doesn't exist."""
    rels = []
    for dirpath, dirnames, filenames in os.walk(os.path.join(root, topdir)):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fn in filenames:
            if (fn.startswith(".")
                    or fn.lower().endswith(staged_changes.NON_SLOT_EXTS)):
                continue
            rel = os.path.relpath(os.path.join(dirpath, fn), root)
            rels.append(rel.replace(os.sep, "/"))
    return rels


def _files_differ(path_a, path_b):
    """True when the two files' contents differ: a size compare short-circuits
    (no reads — matters for multi-hundred-MB videos), equal sizes fall back to
    :func:`content_signature`.  Unreadable on either side → False: we can't
    stage what we can't read, and a phantom diff is worse than a skip."""
    try:
        if os.path.getsize(path_a) != os.path.getsize(path_b):
            return True
    except OSError:
        return False
    sig_a, sig_b = content_signature(path_a), content_signature(path_b)
    return sig_a is not None and sig_b is not None and sig_a != sig_b


def _pixels_identical(path_a, path_b):
    """True when two image files decode to the SAME RGBA pixels even though
    their bytes differ — vendor re-bakes and external-tool re-encodes change
    the compression / metadata without touching a pixel, and staging those as
    "mods" writes stale old-version bytes over assets the new firmware
    re-baked.  Any failure (unreadable, not an image Pillow can decode, size
    mismatch) returns False: fail open and treat the pair as different —
    staging a vendor no-op is recoverable, silently dropping a real mod
    isn't."""
    try:
        from PIL import Image
        with Image.open(path_a) as im_a, Image.open(path_b) as im_b:
            if im_a.size != im_b.size:
                return False
            return (im_a.convert("RGBA").tobytes()
                    == im_b.convert("RGBA").tobytes())
    except Exception:
        return False


def _video_card_paths(root):
    """``{on_card_path: rel}`` parsed from the extractor's
    ``video/manifest.txt`` (columns: output filename, on-card path, bytes).

    The on-card path is a video's STABLE identity across versions.  The
    extractor derives output FILENAMES from scene titles — duplicate-title
    suffixes renumber and unnamed clips fall back to positional
    ``video_NNNN`` names, so a new version reshuffles most filenames and
    name-pairing misses the real matches (seen on TMNT 1.58→1.59: 822
    'old-only' files that were actually the same clips renamed).  Empty when
    the manifest is missing (older extracts) — callers fall back to
    filenames."""
    out = {}
    try:
        with open(os.path.join(root, "video", "manifest.txt"),
                  encoding="utf-8") as f:
            for line in f:
                line = line.rstrip("\r\n")
                if not line or line.startswith("#"):
                    continue
                cols = line.split("\t")
                if len(cols) >= 2 and cols[0] and cols[1]:
                    out.setdefault(cols[1], "video/" + cols[0])
    except OSError:
        return {}
    return out


def _manifest_rows(path):
    """Tab-split data rows of an extractor manifest (comment/blank lines
    skipped); ``[]`` when the file is missing."""
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.rstrip("\r\n")
                if not line or line.startswith("#"):
                    continue
                cols = line.split("\t")
                if len(cols) >= 2 and cols[0] and cols[1]:
                    rows.append(cols)
    except OSError:
        return []
    return rows


def _game_folder(root):
    """The extract's own game-folder name (``godzilla_pro``), or ``None``.

    Every on-card path starts with it, and a loose image's rel carries it one
    level down (``images/godzilla_pro/...``) because the extract preserves the
    card's directory structure.  Read from whichever extract manifest is
    present, and only accepted when every row of that manifest agrees on one
    leading component — so the answer can only ever be the game identifier
    itself, never half a path.
    """
    for parts in (("video", "manifest.txt"),
                  ("images", "scene_textures", "manifest.txt"),
                  ("images", "manifest.txt"),
                  ("images", "scene_textures", "radium_images.txt")):
        firsts = set()
        for cols in _manifest_rows(os.path.join(root, *parts)):
            head, sep, tail = cols[1].lstrip("/").partition("/")
            firsts.add(head if sep and tail else None)
        if len(firsts) == 1 and None not in firsts:
            return firsts.pop()
    return None


def _model_remap(source_dir, target_dir, log_cb=None):
    """A rewrite of SOURCE-side identities into their TARGET-side form when the
    two extracts are different MODELS of one title — a Pro extract's mods
    moving onto the Premium/LE build, which is how Stern ships the other half
    of a title and a very ordinary thing for a re-theme to want.

    Without it that transfer carries nothing but audio: the game folder
    (:func:`_game_folder`) is the first component of every video / scene
    texture / radium card path and of every loose image's rel, so none of them
    pair and the whole image+video half of the plan drops with "no ... in the
    new version".  What FOLLOWS that component is a content hash of the scene
    bundle, so the two models' asset trees line up exactly once it is swapped:
    on the ``godzilla_pro`` 1.15 / ``godzilla_le`` 1.13 vendor pair all 658
    videos pair this way and every pair is the same byte size (0 pair without
    it), and on ``led_zeppelin_pro`` / ``led_zeppelin_le`` 1.22 all 163 do.

    Only the first whole component equal to the source's game folder is
    swapped, so a path that repeats the name deeper down keeps it.  Returns the
    identity function when either side's folder is unknown or the two agree, so
    the ordinary same-model new-version transfer is untouched.
    """
    src, tgt = _game_folder(source_dir), _game_folder(target_dir)
    if not src or not tgt or src == tgt:
        return lambda s: s
    if log_cb:
        log_cb("These are two different models of the same title (%s -> %s) — "
               "pairing assets across the two builds." % (src, tgt))
    pat = re.compile(r"(?<![^/])" + re.escape(src) + r"(?=/)")
    return lambda s: pat.sub(tgt, s, count=1)


def _scene_texture_cards(root):
    """``{asset_card_path: rel}`` from ``images/scene_textures/manifest.txt``
    (columns: out_rel-under-images/, card path, bytes, w, h, fmt).  Scene
    texture FILENAMES are ``<scene8>_<ref>_<WxH>`` with dedup suffixes —
    version-unstable like video names — so the on-card asset path is the
    stable identity."""
    return {cols[1]: "images/" + cols[0]
            for cols in _manifest_rows(os.path.join(
                root, "images", "scene_textures", "manifest.txt"))}


def _radium_occurrences(root):
    """``{radium_card_path: [rel, rel, ...]}`` — one entry per on-card
    occurrence, in manifest (= data offset) order — from
    ``images/scene_textures/radium_images.txt``.

    Radium-embedded images are deduplicated by content and their FILENAME
    embeds a content hash, so a MODDED image can never pair by name (not even
    between same-version extracts).  The stable identity is (radium card
    path, occurrence ordinal): offsets shift across versions but the order of
    images inside a radium doesn't, as long as none were added/removed."""
    out = {}
    for cols in _manifest_rows(os.path.join(
            root, "images", "scene_textures", "radium_images.txt")):
        out.setdefault(cols[1], []).append("images/" + cols[0])
    return out


def _glyph_identities(root, radium_occ, radiums):
    """``{(radium_card_path, occurrence_ordinal, char): rel}`` for every font
    glyph slice, from ``images/scene_textures/glyph_images.txt``.

    A glyph PNG's path embeds its ATLAS's content hash (version-unstable —
    same trap as the atlases themselves), but a character has a stable
    identity: the (radium card path, occurrence ordinal) slots its atlas
    occupies plus its char code.  *radium_occ* is :func:`_radium_occurrences`
    for *root*; only radiums in *radiums* contribute keys (the caller
    restricts to radiums whose occurrence count matches on both sides, the
    same guard ordinal pairing itself uses)."""
    atlas_occ = {}
    for radium, rels in radium_occ.items():
        if radium not in radiums:
            continue
        for k, rel in enumerate(rels):
            atlas_occ.setdefault(rel, []).append((radium, k))
    out = {}
    for cols in _manifest_rows(os.path.join(
            root, "images", "scene_textures", "glyph_images.txt")):
        if len(cols) < 3:
            continue
        for radium, k in atlas_occ.get("images/" + cols[1], ()):
            out[(radium, k, cols[2])] = "images/" + cols[0]
    return out


def _image_rel_remap(src_dir, tgt_dir, to_target=None):
    """``(remap, identified)`` pairing *src_dir*'s manifest-identified images
    with *tgt_dir*'s.  *to_target* is :func:`_model_remap`'s rewrite, applied
    to every source-side card path before the target lookup (identity by
    default).

    *remap* maps ``src_rel -> [tgt_rel, ...]`` (ordered, deduped) for every
    pairable image.  It's a MULTImap because radium images are extracted
    content-deduplicated: one src file can occupy many occurrence slots — an
    animation whose frames were all baked identical is ONE src PNG — while
    the target side has a distinct file per slot; every one of those target
    rels is that src image's slot.  *identified* is the set of src rels a
    manifest claims — for those the manifest verdict is authoritative
    (``rel in identified`` but not in *remap* means the counterpart is really
    gone; do NOT fall back to name matching, the name may have been reused by
    a different image).  Loose images (their rel IS the card path) are never
    ``identified`` — plain rel pairing is correct for them.  A src store
    whose TARGET-side manifest is missing (older extract) stays unidentified
    so name pairing still gets a chance.

    Font glyph slices pair the same way as their atlases, one level deeper:
    by (radium card path, atlas occurrence ordinal, char) via
    :func:`_glyph_identities` — a glyph edit follows its character even when
    the atlas art (and thus every path under ``glyphs/``) changed."""
    to_target = to_target or (lambda s: s)
    remap, identified = {}, set()

    def _pair(s, t):
        tgts = remap.setdefault(s, [])
        if t not in tgts:
            tgts.append(t)

    src_st = _scene_texture_cards(src_dir)
    tgt_st = _scene_texture_cards(tgt_dir)
    if src_st and tgt_st:
        for card, rel in src_st.items():
            identified.add(rel)
            tgt_rel = tgt_st.get(to_target(card))
            if tgt_rel is not None:
                _pair(rel, tgt_rel)

    src_rad = _radium_occurrences(src_dir)
    tgt_rad = _radium_occurrences(tgt_dir)
    if src_rad and tgt_rad:
        for radium, rels in src_rad.items():
            identified.update(rels)
            tgt_rels = tgt_rad.get(to_target(radium))
            if tgt_rels is not None and len(tgt_rels) == len(rels):
                for s, t in zip(rels, tgt_rels):
                    _pair(s, t)
        stable = {r for r, rels in src_rad.items()
                  if len(tgt_rad.get(to_target(r)) or ()) == len(rels)}
        src_gl = _glyph_identities(src_dir, src_rad, stable)
        # The target's own radium keys are its own model's, so the same guard
        # has to be expressed in the target's names.
        tgt_gl = _glyph_identities(tgt_dir, tgt_rad,
                                   {to_target(r) for r in stable})
        if src_gl and tgt_gl:
            for (radium, k, char), rel in src_gl.items():
                identified.add(rel)
                tgt_rel = tgt_gl.get((to_target(radium), k, char))
                if tgt_rel is not None:
                    _pair(rel, tgt_rel)
    return remap, identified


def _longest_monotone(anchors):
    """The longest run of *anchors* (``[(i, j), ...]``, ``i`` ascending) whose
    ``j`` also ascends — an alignment can only use matches that keep both
    lists in order.

    Patience sorting, so the run it keeps is the one hugging the diagonal:
    among equally long candidates the smallest-tail rule prefers the anchor
    NEAR where it sits in the other list over one far away, which is what
    keeps a duplicate that moved to the end of the modded list from dragging
    the alignment with it."""
    tails, tails_at, parent = [], [], [-1] * len(anchors)
    for k, (_i, j) in enumerate(anchors):
        pos = bisect.bisect_left(tails, j)
        parent[k] = tails_at[pos - 1] if pos else -1
        if pos == len(tails):
            tails.append(j)
            tails_at.append(k)
        else:
            tails[pos] = j
            tails_at[pos] = k
    out = []
    k = tails_at[-1] if tails_at else -1
    while k != -1:
        out.append(anchors[k])
        k = parent[k]
    out.reverse()
    return out


def _pair_text_lists(stock, modded):
    """Pair one asset's stock strings with the modded extract's, returning
    ``([(stock_s, modded_s), ...], [(side, string), ...])`` where *side* is
    ``"stock"`` / ``"modded"``: which extract each unpaired string came from,
    so the caller can NAME them rather than only count them (a tester asked
    for exactly that: "showing part of the text not matched would be helpful
    in understanding if it was something important").

    A baked text mod is an IN-PLACE, same-length patch, so a modded string
    sits where in the asset's row list the stock string it replaced sat — but
    the two lists are not always the same LENGTH:

    * the extractor dedups each asset's rows by text (``engine`` for radium
      scenes, ``progtext.enumerate_program_strings`` for the game program), so
      patching ONE of two identical stock strings splits a single stock row
      into two modded ones;
    * the two folders can be extracts made by different app versions, and what
      counts as an editable string has changed more than once.

    Pairing by position under an all-or-nothing count guard threw the whole
    asset away when either happened — and the game program is ONE asset
    holding thousands of strings, so a single extra row silently dropped
    EVERY program-text mod on the card (PAD-108: a re-theme's mode titles all
    came across as "0 text").

    Instead, anchor on the strings that are unambiguous — present exactly once
    in each list, so there is only one thing they can be — and pair what lies
    between consecutive anchors by position.  Only an equal-length run is
    paired: same-length in place is what a text patch looks like, and a
    lopsided run is a genuine add/remove where guessing which new string
    replaced which old one would invent an edit the user never made.  BOTH
    sides of such a run are returned as unpaired — the old string nothing
    replaced, and the new string that replaced nothing.  Those
    are counted, not paired.  With no anchors at all (every string repeats)
    two equal-length lists still pair straight through, as they always did.
    """
    counts_s, counts_m = {}, {}
    for s in stock:
        counts_s[s] = counts_s.get(s, 0) + 1
    for k, s in enumerate(modded):
        counts_m[s] = counts_m.get(s, 0) + 1
    at_m = {s: k for k, s in enumerate(modded)}
    anchors = [(i, at_m[s]) for i, s in enumerate(stock)
               if counts_s[s] == 1 and counts_m.get(s) == 1]

    pairs, unpaired = [], []
    i = j = 0
    for a_i, a_j in _longest_monotone(anchors) + [(len(stock), len(modded))]:
        n_s, n_m = a_i - i, a_j - j
        if n_s == n_m:
            pairs.extend(zip(stock[i:a_i], modded[j:a_j]))
        else:
            unpaired.extend(("stock", s) for s in stock[i:a_i])
            unpaired.extend(("modded", s) for s in modded[j:a_j])
        i, j = a_i + 1, a_j + 1
    return pairs, unpaired


def _baked_variants(modded_dir):
    """``{base rel: [variant file, ...]}``: the random clips a card was built with
    (PAD-446), read out of an extract of that card.  The build added each one to
    the game's video bank as ``<the slot's name>__PadVar<k>``, so the extract
    names its file that way beside the slot's own clip; they come back in k
    order, as the slot's list was.  A variant whose slot's file is not in the
    extract is left out."""
    by_stem = {}
    found = {}
    for rel in _walk_rels(modded_dir, "video"):
        stem = os.path.splitext(_slot_name(rel))[0]
        by_stem.setdefault(stem, rel)
        m = _VARIANT_NAME_RE.match(stem)
        if m:
            found.setdefault(m.group("base"), []).append((int(m.group("k")), rel))
    out = {}
    for base, takes in found.items():
        base_rel = by_stem.get(base)
        if base_rel is None:
            continue
        out[base_rel] = [os.path.abspath(_abs(modded_dir, r)) for _k, r in sorted(takes)]
    return out


#: PAD-553: an extract's own random clips, for the extract's read-back (plugins.stern.media_share)
baked_variants = _baked_variants

#: a theme's own clip in the video bank (plugins/stern/clip_variants.THEME_FORMAT)
_THEME_NAME_RE = re.compile(r"^(?P<base>.+)__PadThm(?P<n>\d+)$")


def baked_theme_clips(modded_dir):
    """``{theme: {base rel: file}}``: the themes' own clips a card was built with, read out of an extract of that
    card (Simon, 2026-12-21: a Standard card lost them). The build added each to the game's video bank as
    ``<the slot's name>__PadThm<n>``, so the extract names its file that way beside the slot's own clip, as it does a
    random clip (:func:`_baked_variants`). One whose slot's file is not in the extract is left out."""
    by_stem = {}
    found = []
    for rel in _walk_rels(modded_dir, "video"):
        stem = os.path.splitext(_slot_name(rel))[0]
        by_stem.setdefault(stem, rel)
        m = _THEME_NAME_RE.match(stem)
        if m:
            found.append((int(m.group("n")), m.group("base"), rel))
    out = {}
    for n, base, rel in sorted(found):
        base_rel = by_stem.get(base)
        if base_rel is not None and n >= 2:
            out.setdefault(n, {})[base_rel] = os.path.abspath(_abs(modded_dir, rel))
    return out


def _variant_rels(variants, modded_dir):
    """The extract rels of every random clip in :func:`_baked_variants`' answer."""
    return {os.path.relpath(f, modded_dir).replace(os.sep, "/")
            for files in variants.values() for f in files}


def diff_baked_mods(modded_dir, stock_dir, log_cb=None, report_dir=None):
    """Detect mods that are BAKED INTO an extract (the game code itself was
    modded, e.g. with another tool, before extraction) by diffing it against a
    stock extract of the SAME code version.  Read-only (*report_dir*, when
    given, is the ONE folder written to — see
    :func:`write_unmatched_text_report`).  Returns::

        {"saved": {"audio": {stock_rel: modded_abs_path},
                   "video": {...}, "image": {...}},
         "text_rows": [{path, original, replacement}, ...],
         "notes": {"paired_audio": int, "unpaired_audio": int,
                   "skipped_text_assets": int, "unpaired_text": int,
                   "image_rebake_skipped": int,
                   "unpaired_audio_slots": [(side, rel), ...],
                   "skipped_text_paths": [asset_path, ...],
                   "unpaired_text_rows": [{path, side, text}, ...]}}

    The three lists say WHICH items the counts above them are about (*side* is
    ``"stock"`` / ``"modded"``); :func:`unmatched_text_lines` turns the text
    ones into log lines, and this function already streams them at *log_cb*.
    That block is capped, so when *report_dir* is given the COMPLETE text list
    also goes to a file under it and the log names the file.

    ``image_rebake_skipped`` counts image pairs whose bytes differ but whose
    pixels are identical (a re-encode, not a mod — see
    :func:`_pixels_identical`); those are not staged.

    ``saved`` is shaped like the staged-changes sidecar with the *stock*
    extract's rels as keys and the *modded* extract's files as the replacement
    sources — ready to feed ``plan_transfer(stock_dir, target_dir,
    saved=...)``.  ``text_rows`` pairs the two manifests per asset (original =
    stock string, replacement = modded string) — see :func:`_pair_text_lists`
    for how, and for what ``skipped_text_assets`` / ``unpaired_text`` count.
    *log_cb(text, level="info")* streams progress (see
    :func:`plan_direct_diff` — run off the UI thread).
    """
    log = log_cb or (lambda *_a, **_k: None)
    saved = {"audio": {}, "video": {}, "image": {}}
    notes = {"paired_audio": 0, "unpaired_audio": 0, "skipped_text_assets": 0,
             "unpaired_text": 0, "image_rebake_skipped": 0,
             "unpaired_audio_slots": [], "skipped_text_paths": [],
             "unpaired_text_rows": []}

    mod_keys = _audio_by_slot_key(modded_dir)
    stk_keys = _audio_by_slot_key(stock_dir)
    # A stock extract of ANOTHER version (or model): its sound numbers are not the modded
    # one's, so pair through the game's sound requests instead (PAD-2252).
    cross = None
    if _request_sounds(modded_dir) != _request_sounds(stock_dir):
        cross = audio_mods_across_versions(modded_dir, stock_dir, log_cb=log)
    if cross is not None:
        saved["audio"].update(cross["mods"])
        notes["paired_audio"] = cross["paired"]
        notes["unpaired_audio"] = len(cross["unpaired"])
        notes["unpaired_audio_slots"] = [("modded", r) for r in cross["unpaired"]]
        notes["audio_by_request"] = True
        notes["audio_moved"] = cross["moved"]
        stk_keys = {}
    log("Comparing %d sound slot(s)..." % len(stk_keys))
    for i, (key, stk_rel) in enumerate(stk_keys.items(), 1):
        if i % 250 == 0:
            log("  ...%d/%d sounds compared" % (i, len(stk_keys)))
        mod_rel = mod_keys.get(key)
        if mod_rel is None:
            notes["unpaired_audio"] += 1
            notes["unpaired_audio_slots"].append(("stock", stk_rel))
            continue
        notes["paired_audio"] += 1
        if _files_differ(_abs(stock_dir, stk_rel), _abs(modded_dir, mod_rel)):
            saved["audio"][stk_rel] = os.path.abspath(_abs(modded_dir, mod_rel))
    for k, mod_rel in mod_keys.items():
        if cross is None and k not in stk_keys:
            notes["unpaired_audio"] += 1
            notes["unpaired_audio_slots"].append(("modded", mod_rel))
    log("Sounds: %d differ (%d unpaired)."
        % (len(saved["audio"]), notes["unpaired_audio"]))
    _log_lines(log, _unpaired_audio_lines(notes["unpaired_audio_slots"]))

    # Videos pair by on-card path when both extracts carry a manifest (same
    # version, so filenames USUALLY agree — but the manifest is authoritative
    # and costs nothing).  Images pair via _image_rel_remap: even between
    # same-version extracts a MODDED radium image never name-matches (its
    # filename embeds a content hash).  Keys stay STOCK rels so the follow-up
    # plan_transfer(stock, target) can remap them onto the target.
    mod_cards = _video_card_paths(modded_dir)
    stk_rel_to_card = {r: c for c, r in _video_card_paths(stock_dir).items()}
    img_remap, img_identified = _image_rel_remap(stock_dir, modded_dir)
    for cat, top in (("video", "video"), ("image", "images")):
        rels = _walk_rels(stock_dir, top)
        log("Comparing %d %s file(s)..." % (len(rels), cat))
        for i, rel in enumerate(rels, 1):
            if i % 100 == 0:
                log("  ...%d/%d %ss compared" % (i, len(rels), cat))
            if cat == "video" and mod_cards and stk_rel_to_card:
                card = stk_rel_to_card.get(rel)
                mod_rel = mod_cards.get(card) if card else None
            elif cat == "image" and rel in img_identified:
                # First mapped element: the walk visits each STOCK file once
                # and ``saved`` can only hold one replacement per stock rel
                # anyway; occurrence order is preserved, so the first pairing
                # is the deterministic representative.
                mod_rels = img_remap.get(rel)
                mod_rel = mod_rels[0] if mod_rels else None
            else:
                mod_rel = rel
            mod_abs = _abs(modded_dir, mod_rel) if mod_rel else None
            if not mod_abs or not os.path.isfile(mod_abs):
                continue
            if _files_differ(mod_abs, _abs(stock_dir, rel)):
                if cat == "image" and _pixels_identical(
                        mod_abs, _abs(stock_dir, rel)):
                    notes["image_rebake_skipped"] += 1
                    continue
                saved[cat][rel] = os.path.abspath(mod_abs)
        extra = (" (%d pixel-identical re-encode(s) skipped)"
                 % notes["image_rebake_skipped"]
                 if cat == "image" and notes["image_rebake_skipped"] else "")
        log("%s: %d differ.%s"
            % (cat.capitalize(), len(saved[cat]), extra))

    # PAD-446: the random clips the card was built with come back as videos of
    # their own beside the slot's clip; each list goes to the STOCK rel of its
    # slot, as a replacement would.
    baked = _baked_variants(modded_dir)
    if baked:
        mod_rel_to_card = {r: c for c, r in mod_cards.items()}
        stk_cards = {c: r for r, c in stk_rel_to_card.items()}
        variants = {}
        for base_rel, files in baked.items():
            card = mod_rel_to_card.get(base_rel)
            stk_rel = stk_cards.get(card) if card else None
            if stk_rel is None and _stock_exists(stock_dir, base_rel):
                stk_rel = base_rel
            if stk_rel is not None:
                variants[stk_rel] = files
        if variants:
            saved[_VARIANT_KEY] = variants
        log("Random clips: %d slot(s) were built to play one of several clips "
            "(%d clip(s) of their own)."
            % (len(variants), sum(len(f) for f in variants.values())))

    # Text: pair the two manifests per asset (see _pair_text_lists).
    stk_by_path, mod_by_path = {}, {}
    for r in text_manifest.load(stock_dir):
        stk_by_path.setdefault(r["path"], []).append(r["original"])
    for r in text_manifest.load(modded_dir):
        mod_by_path.setdefault(r["path"], []).append(r["original"])
    text_rows = []
    for path, stk_originals in stk_by_path.items():
        mod_originals = mod_by_path.get(path)
        if mod_originals is None:
            notes["skipped_text_assets"] += 1
            notes["skipped_text_paths"].append(path)
            continue
        pairs, unpaired = _pair_text_lists(stk_originals, mod_originals)
        notes["unpaired_text"] += len(unpaired)
        notes["unpaired_text_rows"].extend(
            {"path": path, "side": side, "text": s} for side, s in unpaired)
        for stock_s, modded_s in pairs:
            if modded_s != stock_s:
                text_rows.append({"path": path, "original": stock_s,
                                  "replacement": modded_s})
    if stk_by_path:
        extra = []
        if notes["skipped_text_assets"]:
            extra.append("%d asset(s) the modded extract doesn't carry"
                         % notes["skipped_text_assets"])
        if notes["unpaired_text"]:
            extra.append("%d string(s) that couldn't be paired"
                         % notes["unpaired_text"])
        log("Text: %d string(s) differ.%s"
            % (len(text_rows),
               ("  Skipped " + " and ".join(extra) + ".") if extra else ""))
        _log_lines(log, unmatched_text_lines(notes))
        report = write_unmatched_text_report(notes, report_dir, modded_dir,
                                            stock_dir)
        if report:
            log("Text: every one of them, in full, is listed in %s" % report,
                "warning")

    return {"saved": saved, "text_rows": text_rows, "notes": notes}


def plan_direct_diff(modded_dir, target_dir, log_cb=None):
    """The no-baseline fallback of :func:`diff_baked_mods`: diff a modded
    OLD-version extract DIRECTLY against the new stock extract, for users who
    no longer have a stock extract of the old version.

    Videos pair by their on-card path (``video/manifest.txt``, filenames are
    version-unstable — see :func:`_video_card_paths`; name-pairing is the
    fallback for extracts without a manifest).  Loose images pair by rel path
    (the extractor preserves the card's directory structure); scene textures
    and radium-embedded images pair via the extract manifests (see
    :func:`_image_rel_remap`).  A paired file whose content differs is staged
    with the modded extract's file as the replacement, keyed by the TARGET's
    rel.  The caller must surface the
    result for review — without an old-version baseline a difference can also
    be the vendor's own between-version change.  Audio (indexes shift,
    content matching needs stock content) and text (originals change
    legitimately) can NOT be attributed this way; ``notes`` carries heads-up
    counts so the caller can warn that those need the baseline flow:

        notes = {"video_old_only": old videos with no counterpart in the new
                                   version (by card path, or name w/o manifest),
                 "image_old_only": old images with no same-named new file,
                 "audio_unmatched": old sounds with no identical sound in the
                                    new extract (vendor changes OR audio mods),
                 "text_unmatched":  old strings absent from the new manifest,
                 "image_rebake_skipped": image pairs whose bytes differ but
                                    whose pixels are identical (a vendor /
                                    tool re-encode, not a mod — not staged)}

    *log_cb(text, level="info")* streams progress — comparing thousands of
    files is minutes of I/O on big/cloud-synced extracts, so callers run this
    off the UI thread and surface the lines in the log.

    Returns the same plan shape as :func:`plan_transfer` (audio/text empty)
    plus the ``"notes"`` key — feed it to ``apply_transfer(...,
    src_saved={})``.
    """
    log = log_cb or (lambda *_a, **_k: None)
    plan = {"audio": {"matched": [], "remapped": [], "flagged": [],
                      "dropped": []},
            "video": {"matched": [], "dropped": []},
            _VARIANT_KEY: {"matched": [], "dropped": []},
            "image": {"matched": [], "dropped": []},
            "text": {"matched": [], "dropped": []},
            "toggles": {}}
    notes = {"video_old_only": 0, "image_old_only": 0,
             "audio_unmatched": 0, "text_unmatched": 0,
             "image_rebake_skipped": 0}

    to_target = _model_remap(modded_dir, target_dir, log_cb=log_cb)

    # ---- Videos: card-path pairing, filename fallback -------------------
    mod_cards = _video_card_paths(modded_dir)
    tgt_cards = _video_card_paths(target_dir)
    # PAD-446: a card built with random clips carries them as videos of their
    # own, which the new version never has: they go with their slot instead
    baked = _baked_variants(modded_dir)
    variant_rels = _variant_rels(baked, modded_dir)
    pairs = []          # (mod_rel, tgt_rel)
    pair_of = {}        # mod_rel -> tgt_rel
    manifest_paired = set()
    if mod_cards and tgt_cards:
        for card, mod_rel in mod_cards.items():
            manifest_paired.add(mod_rel)
            if mod_rel in variant_rels:
                continue
            tgt_rel = tgt_cards.get(to_target(card))
            if tgt_rel is None:
                notes["video_old_only"] += 1
            else:
                pairs.append((mod_rel, tgt_rel))
                pair_of[mod_rel] = tgt_rel
        log("Videos: %d paired by on-card path, %d only in the old version."
            % (len(pairs), notes["video_old_only"]))
    # Videos the manifests don't cover (older extract / hand-added files).  One
    # named like a slot that has its clip already is not that slot's (PAD-2395).
    paired_to = {t for _m, t in pairs}
    for rel in _walk_rels(modded_dir, "video"):
        if rel in manifest_paired or rel in variant_rels:
            continue
        cand = to_target(rel)
        if _stock_exists(target_dir, cand) and cand not in paired_to:
            pairs.append((rel, cand))
            pair_of[rel] = cand
        else:
            notes["video_old_only"] += 1
    for base_rel, files in sorted(baked.items()):
        tgt_rel = pair_of.get(base_rel)
        if tgt_rel is None:
            plan[_VARIANT_KEY]["dropped"].append(
                {"rel": base_rel, "repl": files,
                 "reason": "no %s in the new version" % base_rel})
        else:
            plan[_VARIANT_KEY]["matched"].append(
                {"rel": tgt_rel, "repl": files, "src_rel": base_rel})
    if baked:
        log("Random clips: %d slot(s) were built to play one of several clips; "
            "%d carried." % (len(baked), len(plan[_VARIANT_KEY]["matched"])))
    log("Comparing %d video pair(s)..." % len(pairs))
    for i, (mod_rel, tgt_rel) in enumerate(pairs, 1):
        if i % 100 == 0:
            log("  ...%d/%d videos compared" % (i, len(pairs)))
        mod_abs = _abs(modded_dir, mod_rel)
        if _files_differ(mod_abs, _abs(target_dir, tgt_rel)):
            plan["video"]["matched"].append(
                {"rel": tgt_rel, "repl": os.path.abspath(mod_abs),
                 "content_changed": True})
    log("Videos: %d differ." % len(plan["video"]["matched"]))

    # ---- Images ----------------------------------------------------------
    # Loose images pair by rel (their rel IS the card path); scene textures
    # and radium-embedded images pair via the extract manifests — their
    # filenames are version-unstable / content-hashed, so name pairing would
    # miss exactly the modded ones (see _image_rel_remap).
    rel_remap, identified = _image_rel_remap(modded_dir, target_dir,
                                             to_target)
    image_rels = _walk_rels(modded_dir, "images")
    log("Comparing %d image(s) (%d manifest-identified)..."
        % (len(image_rels), len(identified)))
    staged_img = set()
    for i, rel in enumerate(image_rels, 1):
        if i % 250 == 0:
            log("  ...%d/%d images compared" % (i, len(image_rels)))
        if rel in identified:
            tgt_rels = rel_remap.get(rel) or []
        else:
            cand = to_target(rel)
            tgt_rels = [cand] if _stock_exists(target_dir, cand) else []
        if not tgt_rels:
            notes["image_old_only"] += 1
            continue
        # A content-deduped source image can own several target slots (see
        # _image_rel_remap) — stage EVERY one, first assignment per target
        # slot wins.
        mod_abs = _abs(modded_dir, rel)
        for tgt_rel in tgt_rels:
            if tgt_rel in staged_img or not _files_differ(
                    mod_abs, _abs(target_dir, tgt_rel)):
                continue
            if _pixels_identical(mod_abs, _abs(target_dir, tgt_rel)):
                notes["image_rebake_skipped"] += 1
                continue
            staged_img.add(tgt_rel)
            plan["image"]["matched"].append(
                {"rel": tgt_rel, "repl": os.path.abspath(mod_abs),
                 "content_changed": True})
    log("Images: %d differ, %d only in the old version, %d pixel-identical "
        "re-encode(s) skipped."
        % (len(plan["image"]["matched"]), notes["image_old_only"],
           notes["image_rebake_skipped"]))

    # Heads-up counts only — differences we can't attribute without a stock
    # old-version extract.  Guarded so a category the target extract simply
    # doesn't have (not extracted) isn't miscounted as all-unmatched.
    # The game's sound requests line the two versions' sounds up, so the sounds the old extract
    # changed can be carried with no stock twin of it (PAD-2252).
    cross = audio_mods_across_versions(modded_dir, target_dir, log_cb=log)
    if cross is not None:
        for tgt_rel, repl in sorted(cross["mods"].items()):
            plan["audio"]["remapped"].append(
                {"src_rel": os.path.relpath(repl, os.path.abspath(modded_dir)).replace(
                    os.sep, "/"), "tgt_rel": tgt_rel, "repl": repl})
        notes["audio_unmatched"] = len(cross["unpaired"])
        notes["audio_by_request"] = True
        notes["audio_moved"] = cross["moved"]
        notes["audio_unpaired"] = cross["unpaired"]
    tgt_audio = _audio_by_slot_key(target_dir) if cross is None else {}
    if tgt_audio:
        log("Indexing %d new-version sound(s)..." % len(tgt_audio))
    tgt_sigs = set()
    for i, rel in enumerate(tgt_audio.values(), 1):
        if i % 250 == 0:
            log("  ...%d/%d sounds indexed" % (i, len(tgt_audio)))
        sig = content_signature(_abs(target_dir, rel))
        if sig is not None:
            tgt_sigs.add(sig)
    if tgt_sigs:
        mod_audio = _audio_by_slot_key(modded_dir)
        log("Checking %d old sound(s) against the index..." % len(mod_audio))
        for i, rel in enumerate(mod_audio.values(), 1):
            if i % 250 == 0:
                log("  ...%d/%d sounds checked" % (i, len(mod_audio)))
            sig = content_signature(_abs(modded_dir, rel))
            if sig is not None and sig not in tgt_sigs:
                notes["audio_unmatched"] += 1

    tgt_originals = {r["original"] for r in text_manifest.load(target_dir)}
    if tgt_originals:
        for r in text_manifest.load(modded_dir):
            if r["original"] not in tgt_originals:
                notes["text_unmatched"] += 1

    transfer = (len(plan["video"]["matched"]) + len(plan["image"]["matched"])
                + len(plan[_VARIANT_KEY]["matched"]) + len(plan["audio"]["remapped"]))
    plan["totals"] = {"transfer": transfer, "flagged": 0,
                      "dropped": len(plan[_VARIANT_KEY]["dropped"])}
    plan["notes"] = notes
    return plan


def _audio_index(target_dir, log):
    """``(sig_to_rels, size_to_rels)``: the target's stock WAVs by content
    signature (audio/ only), and by byte size for the one-sample fallback.
    Via _stock_path, so a target the user has already staged edits on - which
    apply_transfer explicitly supports - still indexes by its stock sounds.

    Only the sounds the target's own Extract made (its baseline) count, when it
    has one (PAD-2209): a file the project put in audio/ itself, such as an
    earlier transfer's copy of the old project's own files, is no sound of the
    new version.  Indexing it let a second Update onto the same folder pair
    every sound with that copy of itself and report nothing, where the first
    run on the fresh extract had reported 21 sounds."""
    tgt_audio_dir = os.path.join(target_dir, "audio")
    sig_to_rels = {}
    size_to_rels = {}
    if os.path.isdir(tgt_audio_dir):
        stock = _target_stock_names(target_dir)
        names = [n for n in os.listdir(tgt_audio_dir)
                 if n.lower().endswith(".wav") and (stock is None or n in stock)]
        log("Indexing %d new-version sound(s) by content..." % len(names))
        for i, name in enumerate(names, 1):
            if i % 250 == 0:
                log("  ...%d/%d sounds indexed" % (i, len(names)))
            rel = "audio/" + name
            sig = content_signature(_stock_path(target_dir, rel))
            if sig is not None:
                sig_to_rels.setdefault(sig, []).append(rel)
                size_to_rels.setdefault(sig[0], []).append(rel)
    return sig_to_rels, size_to_rels


def _target_stock_names(target_dir):
    """Names of the WAVs directly in *target_dir*/audio that its Extract
    baseline lists, or ``None`` when it has no baseline to say (a bare folder
    of sounds: every one counts)."""
    try:
        base = checksums.read_baseline_any(target_dir) or {}
    except Exception:                                   # noqa: BLE001 - unreadable: nothing to go by
        base = {}
    names = {rel[6:] for rel in base if rel.startswith("audio/") and "/" not in rel[6:]}
    return names or None


def _target_slot(target_dir, src_rel, cache):
    """The target's stock file for *src_rel*'s slot: the same file name, else the
    file with the same ``idxNNNN`` / ``music_catNN_MMMM`` token (one extract may
    have named its sounds and the other not: ``idx0165 - <name>.wav`` and
    ``idx0165.wav`` are one slot).  ``None`` when the target has no such slot."""
    if "stock" not in cache:
        cache["stock"] = _target_stock_names(target_dir)
        by_key = {}
        try:
            names = os.listdir(os.path.join(target_dir, "audio"))
        except OSError:
            names = []
        for n in sorted(names):
            if n.lower().endswith(".wav") and (cache["stock"] is None or n in cache["stock"]):
                by_key.setdefault(audio_slot_key(n), "audio/" + n)
        cache["by_key"] = by_key
    name = src_rel.rpartition("/")[2]
    stock = cache["stock"]
    if _stock_exists(target_dir, src_rel) and (stock is None or name in stock):
        return src_rel
    if src_rel.startswith("audio/") and "/" not in src_rel[6:]:
        return cache["by_key"].get(audio_slot_key(name))
    return None


def _natural(text):
    """Sort key reading the numbers in *text* as numbers (slot 10 after slot 2)."""
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", text)]


#: rank of a stock twin nothing was done to: any mod outranks it
_STOCK_RANK = 9


def _pair_twins(srcs, tgts, rank, steps):
    """PAD-2395: ``{src: tgt}`` pairing *srcs*, every slot of the old version holding one stock clip (or
    sound), with *tgts*, every slot of the new version holding it, one to one.

    The bytes can't tell twins apart, so their places do. *steps* say how, best evidence first. Each is
    ``(src_key, tgt_key, equal)``: a source and a target still free with the same key (``None``: no key)
    pair, in the order of the lists given; with *equal* only where both sides hold the same number of them.
    What is left pairs in order, the slots with a mod first.

    *rank* is ``{src: n}`` for the slots a mod sits on, lower first. The un-modded twins are paired too, so
    a mod doesn't land in the place of a twin it was never on; only when the new version has too few places
    does a mod take one an un-modded twin holds. A source left out of the answer has no place."""
    pairs, used = {}, set()

    def _rank(s):
        return rank.get(s, _STOCK_RANK)

    def _claim(src_key, tgt_key, equal):
        left, right = {}, {}
        for side, items, key, done in ((left, srcs, src_key, pairs), (right, tgts, tgt_key, used)):
            for it in items:
                k = None if it in done else key(it)
                if k is not None:
                    side.setdefault(k, []).append(it)
        for k, a in left.items():
            b = right.get(k) or ()
            if equal and len(a) != len(b):
                continue
            # too few places: the mods get them, still in order
            first = set(sorted(a, key=_rank)[:len(b)])
            for s, t in zip([s for s in a if s in first], b):
                pairs[s] = t
                used.add(t)

    for step in steps:
        _claim(*step)
    _claim(lambda _s: 0, lambda _t: 0, False)
    for s in sorted((s for s in srcs if s in rank and s not in pairs), key=_rank):
        holder = max(pairs, key=_rank, default=None)
        if holder is None or _rank(holder) <= _rank(s):
            break
        pairs[s] = pairs.pop(holder)
    return pairs


def _pair_audio(source_dir, target_dir, rank, log_cb=None):
    """Where each sound of *rank* (``{src_rel: n}``, the lower n first when the new version has too few
    places) goes: ``{src_rel: {"tgt_rel", "how", ...}}``, ``how`` being "matched", "remapped", "flagged" or
    "dropped" as :func:`_plan_audio` reports them. No two sounds get the same slot (PAD-2395)."""
    log = log_cb or (lambda *_a, **_k: None)
    out = {}
    if not rank:
        return out
    sig_to_rels, size_to_rels = _audio_index(target_dir, log)

    # Last-resort identity for a slot whose pristine bytes are gone entirely:
    # no ``.orig`` snapshot because it was edited before snapshots shipped, or
    # replaced by hand outside the Replace tabs (snapshot() refuses a file that
    # has already diverged).  Both folders' Extract baselines still record what
    # every file hashed to when it came off the card, so the pair can be made
    # from bookkeeping alone, with no file read at all.  Built lazily: a folder
    # whose sounds all match by content never touches it.
    _base = {}

    def _baseline_cands(src_rel):
        if not _base:
            _base["src"] = checksums.read_baseline_any(source_dir)
            by_md5 = {}
            for rel, md5 in checksums.read_baseline_any(target_dir).items():
                if rel.startswith("audio/"):
                    by_md5.setdefault(md5, []).append(rel)
            _base["tgt"] = by_md5
        md5 = _base["src"].get(src_rel)
        if not md5:
            return []
        return [r for r in _base["tgt"].get(md5, ())
                if _stock_exists(target_dir, r)]

    order = sorted(rank, key=lambda r: (rank[r], _natural(r)))
    slots = {}
    same = {r: _target_slot(target_dir, r, slots) for r in order}
    sigs = {r: content_signature(_stock_path(source_dir, r)) for r in order}
    taken = {}                                  # tgt_rel -> the src_rel that has it

    def _put(src_rel, tgt_rel):
        taken[tgt_rel] = src_rel
        out[src_rel] = {"tgt_rel": tgt_rel,
                        "how": "matched" if tgt_rel == same[src_rel] else "remapped"}

    def _lost(src_rel, tgt_rel):
        out[src_rel] = {"how": "dropped", "taken_by": taken[tgt_rel],
                        "reason": "%s has its place in the new version" % taken[tgt_rel]}

    # 1. The same bytes.
    groups = {}
    for r in order:
        if sigs[r] is not None and sigs[r] in sig_to_rels:
            groups.setdefault(sigs[r], []).append(r)
    src_sizes, requests = None, None
    for sig, srcs in groups.items():
        tgts = sorted(sig_to_rels[sig], key=_natural)
        if len(srcs) == 1 and len(tgts) == 1:
            _put(srcs[0], tgts[0])
            continue
        if src_sizes is None:
            src_sizes = _stock_by_size(source_dir, _stock_sounds(source_dir))
            requests = {("idx", a): ("idx", b)
                        for a, b in (request_sound_pairs(source_dir, target_dir) or {}).items()}
        twins = sorted(set(srcs) | {
            r for r in src_sizes.get(sig[0], ())
            if r not in rank and content_signature(_stock_path(source_dir, r)) == sig}, key=_natural)
        pairs = _pair_twins(twins, tgts, rank, (
            # the game's own requests say which is which, else the same slot
            (lambda s: requests.get(audio_slot_key(_slot_name(s))),
             lambda t: audio_slot_key(_slot_name(t)), False),
            (lambda s: _target_slot(target_dir, s, slots), lambda t: t, False)))
        for r in srcs:
            if r in pairs:
                _put(r, pairs[r])
        for r in srcs:
            if r not in pairs:
                _lost(r, next(t for t in tgts if t in taken))

    # 2. The same sound with a small difference a decode leaves.
    near, n_shifted, n_lead_in = {}, 0, 0
    for r in order:
        if r in out:
            continue
        sig, path, cands = sigs[r], _stock_path(source_dir, r), []
        if sig is not None:
            # Same sound, one sample apart: an older extract's decode wobble,
            # not a different sound (see _one_sample_apart).
            same_size = size_to_rels.get(sig[0], ())
            cands = [t for t in same_size
                     if _one_sample_apart(path, _stock_path(target_dir, t))]
            n_shifted += len(cands[:1])
            if not cands:
                # Same sound, one frame's VALUE apart: the new build repacked
                # image.bin, so the codec's lead-in reads a different
                # neighbour (see _lead_in_apart).  Tried second because the
                # shift is the older, narrower story of the two.
                cands = [t for t in same_size
                         if _lead_in_apart(path, _stock_path(target_dir, t))]
                n_lead_in += len(cands[:1])
        cands = cands or _baseline_cands(r)
        if cands:
            near[r] = sorted(cands, key=_natural)
    for r, cands in near.items():
        if same[r] in cands and same[r] not in taken:
            _put(r, same[r])
    for r, cands in near.items():
        if r not in out:
            free = [t for t in cands if t not in taken]
            if free:
                _put(r, free[0])
            else:
                _lost(r, cands[0])

    # 3. No such sound: its slot's number, whose sound is another one now.
    for r in order:
        if r in out:
            continue
        t = same[r]
        why = _why_no_match(sigs[r], size_to_rels)
        if t and t in taken:
            _lost(r, t)
        elif t:
            taken[t] = r
            out[r] = {"how": "flagged", "tgt_rel": t,
                      "reason": "the sound at %s differs in the new "
                                "version (index reused)" % t, **why}
        else:
            out[r] = {"how": "dropped", "reason": "no matching sound in the new version", **why}
    if n_shifted:
        log("%d sound(s) paired despite a one-sample difference at the head "
            "left by an older extract of one of the two folders." % n_shifted)
    if n_lead_in:
        log("%d sound(s) paired past the codec's lead-in frame: the new "
            "version repacked its audio, which changes the first sample of "
            "every sound and none of the rest." % n_lead_in)
    return out


def _stock_sounds(root):
    """The WAVs directly in *root*/audio that are the game's own (its baseline's, when it has one)."""
    stock = _target_stock_names(root)
    try:
        names = os.listdir(os.path.join(root, "audio"))
    except OSError:
        return []
    return ["audio/" + n for n in names
            if n.lower().endswith(".wav") and (stock is None or n in stock)]


def _stock_by_size(root, rels):
    """``{bytes: [rel, ...]}`` of the pristine files of *rels*."""
    out = {}
    for rel in rels:
        try:
            out.setdefault(os.path.getsize(_stock_path(root, rel)), []).append(rel)
        except OSError:
            continue
    return out


def _plan_audio(saved_audio, places):
    """Reconcile audio assignments by stock-WAV content.

    "Stock" means the bytes the Extract produced, which on a BUILT project is
    the ``.orig/`` snapshot rather than the slot file — see :func:`_stock_path`.

    *places* is :func:`_pair_audio`'s answer for every sound the project does
    something to, so a sound's replacement, its music mode files and its
    loudness all follow it to one slot.

    Returns ``(matched, remapped, flagged, dropped)`` where each entry is a dict
    the caller can render and :func:`apply_transfer` can consume:
      matched  {src_rel, tgt_rel, repl}          (same slot; tgt_rel the target's name for it)
      remapped {src_rel, tgt_rel, repl}          (sound moved to a new index)
      flagged  {src_rel, tgt_rel, repl, reason}  (index reused for another sound)
      dropped  {src_rel, repl, reason}           (sound no longer present; with
                "taken_by", another mod's sound has the only slot it could go to)
    """
    out = {"matched": [], "remapped": [], "flagged": [], "dropped": []}
    for src_rel, repl in (saved_audio or {}).items():
        place = dict(places[src_rel])
        out[place.pop("how")].append({"src_rel": src_rel, "repl": repl, **place})
    return out["matched"], out["remapped"], out["flagged"], out["dropped"]


# How many same-length near misses a failure line names before it summarises.
_NEAR_CAP = 3


def _why_no_match(src_sig, size_to_rels):
    """Evidence fields for an audio replacement that found no counterpart:
    ``size`` (the modded slot's stock byte length) and ``near`` (new-version
    slots of exactly that length, whose content nonetheless differs).

    A bare list of filenames says a mod was left behind but not why, which is
    the difference between "Stern re-recorded that callout" and "one of these
    two folders decoded wrong".  A tester hit the second and had no way to see
    it: all 11 of his uncarried sounds had a byte-identical-length twin in the
    new version, every one of them at an index inside the range PAD-108 was
    decoding to noise, while all 9 that did carry sat below it.  Length is the
    tell because a decoded WAV's byte count is the sound's length in samples --
    two unrelated sounds agreeing on it to the byte is not a coincidence.
    """
    if src_sig is None:
        return {"size": None, "near": []}
    return {"size": src_sig[0],
            "near": sorted(size_to_rels.get(src_sig[0], ()))}


def _plan_image(source_dir, target_dir, saved_map, to_target=None):
    """Reconcile an image assignment map.  Loose images pair by rel_path (the
    extractor preserves the card's directory structure); scene textures and
    radium-embedded images pair via the extract manifests (their filenames
    are version-unstable / content-hashed — see :func:`_image_rel_remap`).
    *to_target* is :func:`_model_remap`'s rewrite (identity by default) — a
    loose image's rel IS its card path, so it carries the game folder too.

    Returns ``(matched, dropped)`` — matched entries carry the TARGET's rel
    and note whether the stock asset's *content* changed (same slot, new art)
    so the caller can surface it.  A content-deduped source image can own
    several target slots (see :func:`_image_rel_remap`) — the assignment fans
    out to one matched entry per target rel."""
    matched, dropped = [], []
    if not saved_map:
        return matched, dropped
    to_target = to_target or (lambda s: s)
    rel_remap, identified = _image_rel_remap(source_dir, target_dir, to_target)
    slots_of, claims = {}, []
    for n, rel in enumerate(saved_map):
        if rel in identified:
            tgt_rels = rel_remap.get(rel) or []
        else:
            tgt_rels = [to_target(rel)]
        slots_of[rel] = tgt_rels = [t for t in tgt_rels if _stock_exists(target_dir, t)]
        src_sig = content_signature(_stock_path(source_dir, rel)) if tgt_rels else None
        for tgt_rel in tgt_rels:
            changed = src_sig != content_signature(_stock_path(target_dir, tgt_rel))
            claims.append((changed, len(tgt_rels), n, rel, tgt_rel))
    # PAD-2395: two old images can be one file in the new version.  It goes to
    # the one it still looks like, then to the one with the fewest others.
    taken = {}                                  # tgt_rel -> (src_rel, changed)
    for changed, _n_slots, _n, rel, tgt_rel in sorted(claims):
        taken.setdefault(tgt_rel, (rel, changed))
    for rel, repl in saved_map.items():
        won = [t for t in slots_of[rel] if taken[t][0] == rel]
        for tgt_rel in won:
            matched.append({"rel": tgt_rel, "repl": repl, "src_rel": rel,
                            "content_changed": taken[tgt_rel][1]})
        if not won and slots_of[rel]:
            by = taken[slots_of[rel][0]][0]
            dropped.append({"rel": rel, "repl": repl, "taken_by": by,
                            "reason": "%s has its place in the new version" % by})
        elif not won:
            dropped.append({"rel": rel, "repl": repl,
                            "reason": "no %s in the new version" % rel})
    return matched, dropped


def _pair_videos(source_dir, target_dir, wanted, to_target=None):
    """Where each clip of *wanted* (source rels) goes: ``{src_rel: {"rel", "how", "content_changed"}}``, or
    ``{"rel": None, "reason"}`` for one with no place, with ``"taken_by"`` (the source clip that has it)
    and ``"taken"`` (the slot) when another clip of *wanted* got there first.  *to_target* is
    :func:`_model_remap`'s rewrite (identity by default).

    A clip whose stock bytes are still in the new version pairs by CONTENT
    first, whatever its card path: a clip's path is its scene's hash folder
    plus its POSITION in that scene's asset list, so a scene that gained or
    lost a clip shifts every later clip's path onto a different clip.  That
    put a Star Wars 1.27 Game Over mod on 1.31's Extra Ball (PAD-231).  The
    card path (then the filename) is only the fallback for a clip the new
    version re-encoded.  ``how`` ("content", "card", "name") records the
    pairing so :func:`plan_detail_lines` can name the risky ones.

    PAD-2395: one stock clip can sit in several slots, each with a mod of its
    own.  Those pair one to one by their places (:func:`_pair_twins`), and no
    slot of the new version is given out twice."""
    to_target = to_target or (lambda s: s)
    out = {}
    wanted = list(dict.fromkeys(wanted))
    if not wanted:
        return out
    src_cards = {rel: card for card, rel in _video_card_paths(source_dir).items()}
    tgt_cards = _video_card_paths(target_dir)               # card -> rel
    tgt_card_of = {rel: card for card, rel in tgt_cards.items()}
    by_card = bool(src_cards and tgt_cards)

    def _stock_clips(root, cards):
        # a mode's own copy of a clip (PAD-2209) is PAD's file, no slot of the card
        own = {r["rel"] for r in _own_records(staged_changes.load(root))}
        return _stock_by_size(root, [r for r in _walk_rels(root, "video")
                                     if r not in own and (not cards or r in cards)])

    src_by_size = _stock_clips(source_dir, src_cards)
    # a clip the target's manifest doesn't list still counts (an older extract, a file added by hand)
    tgt_by_size = _stock_clips(target_dir, None)
    sig_cache = {}

    def _sig(root, rel):
        if (root, rel) not in sig_cache:
            sig_cache[root, rel] = content_signature(_stock_path(root, rel))
        return sig_cache[root, rel]

    # what tells twins apart: the card path (<scene>/scene.assets/<list>.asset/<slot>.asset), else the name
    def _src_place(rel):
        return to_target(src_cards.get(rel, "") if by_card else rel)

    def _tgt_place(rel):
        return tgt_card_of.get(rel, "") if by_card else rel

    def _scene(place):
        return place.partition("/scene.assets/")[0] if "/scene.assets/" in place else None

    def _scene_slot(place):
        return (_scene(place), place.rpartition("/")[2]) if _scene(place) else None

    def _both(key, equal):
        return (lambda s: key(_src_place(s)), lambda t: key(_tgt_place(t)), equal)

    steps = [(lambda s: _slot_name(to_target(s)), _slot_name, False)]
    if by_card:
        steps = [_both(lambda p: p.rpartition("/")[0] or None, True),   # the same list, in its order
                 _both(lambda p: p or None, False),                     # the same place
                 _both(_scene, True),                                   # the same scene, in its order
                 _both(_scene_slot, False)] + steps

    taken = {}                                              # tgt_rel -> src_rel

    def _put(rel, tgt_rel, how):
        taken[tgt_rel] = rel
        out[rel] = {"rel": tgt_rel, "how": how, "content_changed": how != "content"}

    def _lost(rel, tgt_rel):
        out[rel] = {"rel": None, "taken": tgt_rel, "taken_by": taken[tgt_rel],
                    "reason": "%s has its place in the new version" % taken[tgt_rel]}

    groups = {}
    for rel in wanted:
        sig = _sig(source_dir, rel)
        if sig is not None:
            groups.setdefault(sig, []).append(rel)
    rank = dict.fromkeys(wanted, 0)
    for sig, srcs in groups.items():
        same = [t for t in tgt_by_size.get(sig[0], ()) if _sig(target_dir, t) == sig]
        if by_card:
            same = [t for t in same if t in tgt_card_of] or same
        if not same:
            continue
        if len(srcs) > 1 or len(same) > 1:
            srcs = sorted(set(srcs) | {r for r in src_by_size.get(sig[0], ()) if _sig(source_dir, r) == sig},
                          key=lambda r: (_natural(_src_place(r)), r))
            same.sort(key=lambda t: (_natural(_tgt_place(t)), t))
        pairs = _pair_twins(srcs, same, rank, steps)
        for rel in srcs:
            if rel in rank and rel in pairs:
                _put(rel, pairs[rel], "content")
        for rel in srcs:
            if rel in rank and rel not in pairs:
                _lost(rel, next(t for t in same if t in taken))

    for rel in wanted:
        if rel in out:
            continue
        card = src_cards.get(rel)
        if card and tgt_cards:
            # Both manifests know this clip: the card path beats the name —
            # even a same-named target file could be a DIFFERENT clip (the
            # title-derived name was reused).
            by_pos, how = tgt_cards.get(to_target(card)), "card"
        else:
            by_pos, how = to_target(rel), "name"
        if not by_pos or not _stock_exists(target_dir, by_pos):
            out[rel] = {"rel": None, "reason": "no %s in the new version" % rel}
        elif by_pos in taken:
            _lost(rel, by_pos)
        else:
            _put(rel, by_pos, how)
    return out


def _plan_video(saved_map, places):
    """Reconcile a video assignment map with *places*, :func:`_pair_videos`'
    answer for every clip the project does something to (so a slot's
    replacement and its random clips go to one slot).

    Returns ``(matched, dropped)``.  Matched entries carry the TARGET's rel
    (the slot the assignment lands on), which may be another name, and
    ``src_rel`` / ``how``."""
    matched, dropped = [], []
    for rel, repl in saved_map.items():
        place = places[rel]
        if place["rel"]:
            matched.append({**place, "repl": repl, "src_rel": rel})
        else:
            dropped.append({**place, "rel": rel, "repl": repl})
    return matched, dropped


def _text_part(row):
    """PAD-470: the mode class of a game-program row that is one mode's own
    text for a line several modes show, else ``""``."""
    path = row.get("path") or ""
    if path.lower().endswith(".radium"):
        return ""
    return text_manifest.split_part(path)[1]


def _text_record_key(original, part):
    """The key a transfer's record keeps a text edit under: its original, and
    for a mode's own text the mode too (a tab never survives into a cell)."""
    return "%s\t%s" % (original, part) if part else original


def _plan_text(source_dir, target_dir, src_rows=None):
    """Reconcile text edits: a source edit transfers if its *original* string
    still exists somewhere in the target manifest.  Returns ``(matched,
    dropped)`` where matched entries carry the number of target rows they'll
    fill (edits apply to every scene sharing the original text).  *src_rows*
    overrides the source manifest (rows synthesized by
    :func:`diff_baked_mods`).  One mode's own text for a line (PAD-470)
    transfers to that mode's row of the line only (``part`` in the entry)."""
    if src_rows is None:
        src_rows = text_manifest.load(source_dir)
    tgt_rows = text_manifest.load(target_dir)
    tgt_originals = {}
    for r in tgt_rows:
        k = (r["original"], _text_part(r))
        tgt_originals[k] = tgt_originals.get(k, 0) + 1

    matched, dropped = [], []
    seen = set()
    for r in src_rows:
        rep = r["replacement"]
        if not rep or rep == r["original"]:
            continue
        part = _text_part(r)
        key = (r["original"], part, rep)
        if key in seen:
            continue
        seen.add(key)
        n = tgt_originals.get((r["original"], part), 0)
        entry = {"original": r["original"], "new": rep}
        if part:
            entry["part"] = part
        if n:
            matched.append(dict(entry, targets=n))
        else:
            dropped.append(dict(entry, reason=(
                "that original text isn't in the new version" if not part
                else "the new version has no row of that line for that "
                     "mode")))
    return matched, dropped


_GLYPH_DIR_RE = re.compile(r"^images/scene_textures/glyphs/([^/]+)$")


def _plan_group_tags(source_dir, target_dir, saved, to_target=None):
    """Reconcile the user's renamed image groups (the ``image_group_tags``
    sidecar map, written by the Replace Images tab's "Rename group…").

    Group keys are container identities and mostly version-stable already:
    ``rad::<radium card path>`` / ``scn::<scene dir>`` / ``dir::<card or
    extract folder>`` — a tag transfers when its container still exists in
    the target extract.  The exception is a glyph folder
    (``dir::images/scene_textures/glyphs/<atlas stem>``): the stem embeds the
    atlas's content hash, so it's remapped through the atlas identity like
    the glyph slices themselves.  *to_target* is :func:`_model_remap`'s
    rewrite (identity by default) — every one of those container identities
    starts with the game folder, and a matched entry carries the TARGET's key
    so :func:`apply_transfer` writes the name under the key the new extract's
    own scan will produce.  Returns ``(matched, dropped)``."""
    to_target = to_target or (lambda s: s)
    tags = {k: v for k, v in
            ((saved or {}).get("image_group_tags") or {}).items() if v}
    if not tags:
        return [], []
    tgt_rad = set(_radium_occurrences(target_dir))
    tgt_scenes = set()
    for card in _scene_texture_cards(target_dir):
        if "/scene.assets/" in card:
            tgt_scenes.add(card.rsplit("/scene.assets/", 1)[0])
        else:
            tgt_scenes.add(card.rsplit("/", 1)[0] or card)
    tgt_dirs = set()
    for cols in _manifest_rows(os.path.join(target_dir, "images",
                                            "manifest.txt")):
        card_dir = cols[1].rsplit("/", 1)[0] if "/" in cols[1] else ""
        tgt_dirs.add(card_dir or "(root)")

    rel_remap = None
    matched, dropped = [], []
    for key, name in sorted(tags.items()):
        tgt_keys = []
        if key.startswith("rad::"):
            card = to_target(key[5:])
            if card in tgt_rad:
                tgt_keys = ["rad::" + card]
        elif key.startswith("scn::"):
            scene = to_target(key[5:])
            if scene in tgt_scenes:
                tgt_keys = ["scn::" + scene]
        elif key.startswith("dir::"):
            folder = key[5:]
            gm = _GLYPH_DIR_RE.match(folder)
            if gm:
                if rel_remap is None:
                    rel_remap, _ident = _image_rel_remap(source_dir, target_dir,
                                                         to_target)
                src_atlas = "images/scene_textures/%s.png" % gm.group(1)
                for t in rel_remap.get(src_atlas) or ():
                    stem = os.path.splitext(os.path.basename(t))[0]
                    tk = "dir::images/scene_textures/glyphs/" + stem
                    if tk not in tgt_keys:
                        tgt_keys.append(tk)
            else:
                folder = to_target(folder)
                if folder in tgt_dirs or (
                        folder != "(root)" and os.path.isdir(
                            _abs(target_dir, folder))):
                    tgt_keys = ["dir::" + folder]
        for k in tgt_keys:
            matched.append({"key": k, "name": name})
        if not tgt_keys:
            dropped.append({"key": key, "name": name,
                            "reason": "that group isn't in the new version"})
    return matched, dropped


def _variant_map(raw):
    """A sidecar's ``video_variants`` as ``{rel: [clip, ...]}``, empty lists and
    anything not a list of paths left out."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for rel, files in raw.items():
        if isinstance(rel, str) and isinstance(files, (list, tuple)):
            keep = [f for f in files if isinstance(f, str) and f.strip()]
            if keep:
                out[rel] = keep
    return out


#: PAD-444 / PAD-2209: a mode's own copy of a clip it shares with another mode (the Video tab's extra row),
#: ``[{"name", "clip", "mode", "rel", "of", "state"}]`` (plugins/stern/clip_modes.KEY)
_OWN_KEY = "own_clips"


def _own_records(saved):
    """The sidecar's own-clip records a transfer re-makes: state "own", with a file and the clip it copies.
    (A "shared" record points a copy an earlier build put on the card back at its shared clip: a stock new
    card has no such copy, so there is nothing to carry.)"""
    out = []
    for r in (saved or {}).get(_OWN_KEY) or ():
        if isinstance(r, dict) and r.get("state", "own") == "own" and all(
                isinstance(r.get(k), str) and r.get(k) for k in ("name", "clip", "mode", "rel", "of")):
            out.append(dict(r))
    return out


def _plan_own_clips(source_dir, target_dir, saved, to_target=None):
    """PAD-2209: ``(matched, dropped)`` for the project's own clips (a clip two modes share, given a clip of its
    own in one of them). Each pairs by the clip it is a copy of, the way a replacement of that clip would
    (:func:`_plan_video`), and is made again on the new version: the same mode's copy of the paired clip,
    with the copy's replacement and random clips.

    matched ``{"src": old record, "rec": new record, "repl": its video or None, "variants": [...]}``;
    dropped ``{"rel", "of", "mode", "reason"}``: the clip it copies isn't in the new version. Whether the mode
    still plays that clip in the new code is the Write's check (it leaves a copy out and says why)."""
    recs = _own_records(saved)
    if not recs:
        return [], []
    from ..plugins.stern import clip_modes
    # two clips that are one in the new version can both be copied from it: a copy is a file of its own
    of_to = {src: place["rel"] or place.get("taken")
             for src, place in _pair_videos(source_dir, target_dir, [r["of"] for r in recs], to_target).items()}
    videos = saved.get("video") or {}
    variants = _variant_map(saved.get(_VARIANT_KEY))
    tgt_names = {os.path.splitext(n)[0] for n in os.listdir(os.path.join(target_dir, "video"))} \
        if os.path.isdir(os.path.join(target_dir, "video")) else set()
    matched, dropped, taken = [], [], set()
    for r in recs:
        of = of_to.get(r["of"])
        if not of:
            dropped.append({"rel": r["rel"], "of": r["of"], "mode": r["mode"],
                            "reason": "the clip it is a copy of (%s) is not in the new version" % r["of"]})
            continue
        clip, name = r["clip"], r["name"]
        old_stem, new_stem = (os.path.splitext(_slot_name(p))[0] for p in (r["of"], of))
        if old_stem == clip and new_stem != clip:
            # the new version names the clip differently: the copy's name follows it
            clip = new_stem
            name = clip_modes.own_name(clip, r["mode"], tgt_names | taken)
        taken.add(name)
        rel = "%s/%s%s" % (os.path.dirname(of) or "video", name, os.path.splitext(of)[1])
        matched.append({"src": r, "rec": dict(r, name=name, clip=clip, rel=rel, of=of, state="own"),
                        "repl": videos.get(r["rel"]), "variants": list(variants.get(r["rel"]) or ())})
    return matched, dropped


def _loose_sound_settings(saved, sm):
    """The sounds *saved* has a loudness, an EQ or a mark for, but neither a replacement nor
    music mode files (*sm*, its :func:`staged_changes.sound_modes_of`)."""
    rels = {r for k in ("audio_levels", "audio_eq") for r, v in (saved.get(k) or {}).items() if v}
    rels.update(r for r in saved.get("jukebox_music") or () if isinstance(r, str))
    rels.update(r for r in saved.get("audio_unused") or () if isinstance(r, str))
    prof = saved.get(_PROFILES_KEY)
    sets = prof.get("sets") if isinstance(prof, dict) else None
    for s in (sets.values() if isinstance(sets, dict) else ()):
        for part in (s.values() if isinstance(s, dict) else ()):
            rels.update(part if isinstance(part, dict) else ())
    return sorted(rels - set(saved.get("audio") or ()) - set((sm or {}).get("slots") or ()))


#: a file saved straight over in the project: which map its slot belongs to, by where Extract put it
_SAVED_OVER = {"audio": (".wav",), "video": (".mp4", ".mov", ".avi", ".webm"), "images": (".png", ".jpg", ".jpeg")}


def _with_saved_over(source_dir, saved, log_cb=None):
    """*saved* with the sounds, videos and pictures the user saved over in the project folder itself, in another
    program and with no pick for them (PAD-2553). A build includes those, so a transfer has to carry them or say
    that it can't. Each one stands as its own replacement. A changed file with a snapshot is one the app wrote."""
    out, n = dict(saved), 0
    variants = _variant_map(saved.get(_VARIANT_KEY))
    for rel in sorted(checksums.all_changed(source_dir)):
        top = rel.split("/", 1)[0]
        key = "image" if top == "images" else top
        if os.path.splitext(rel)[1].lower() not in _SAVED_OVER.get(top, ()) or rel in (saved.get(key) or {}) \
                or rel in variants or staged_originals.has_snapshot(source_dir, rel) or not _stock_exists(source_dir, rel):
            continue
        out[key] = dict(out.get(key) or {})
        out[key][rel] = _abs(source_dir, rel)
        n += 1
    if n and log_cb is not None:
        log_cb("%d file(s) were changed in the project folder itself: they are treated like your other replacements."
               % n, "info")
    return out


def plan_transfer(source_dir, target_dir, saved=None, src_text_rows=None,
                  log_cb=None, layout=None, edited=None):
    """Compute a reconciliation plan moving *source_dir*'s mods onto
    *target_dir*.  Read-only.  Returns a dict::

        {"audio": {matched, remapped, flagged, dropped},
         "video": {matched, dropped},
         "video_variants": {matched, dropped},   # a slot's random clips
         "image": {matched, dropped},
         "text":  {matched, dropped},
         "group_tags": {matched, dropped},
         "own_clips": {matched, dropped},        # a mode's own clip (PAD-2209)
         "toggles": {key: value, ...},
         "defaults": {key: {name: value, ...}, ...},
         "totals": {"transfer": int, "flagged": int, "dropped": int}}

    *saved* / *src_text_rows* override the source folder's sidecar / text
    manifest — used for baked-in mods recovered by :func:`diff_baked_mods`,
    where *source_dir* must be the STOCK same-version extract (the audio
    matching reads its WAVs as the stock content).  *log_cb* streams progress
    (the audio content index hashes every target sound).

    The two folders may be different MODELS of one title (Pro -> Premium/LE)
    as well as different versions; :func:`_model_remap` is what makes their
    on-card identities comparable.

    *layout* (``Manufacturer.version_layout``, None on Stern Spike 2 and 3) is how a maker's extract names its
    files: with one, the two folders pair by name and stock checksum instead (:mod:`core.version_pairing`), and
    the plan has an ``edited`` part. *edited*: the changed files a compare of two extracts found.
    """
    if layout is not None:
        from . import version_pairing
        return version_pairing.plan(source_dir, target_dir, layout, saved=saved, src_text_rows=src_text_rows,
                                    edited=edited, log_cb=log_cb)
    if saved is None:
        saved = _with_saved_over(source_dir, staged_changes.load(source_dir), log_cb)
    to_target = _model_remap(source_dir, target_dir, log_cb=log_cb)

    # PAD-494: a sound's music mode files follow it as its replacement does
    sm = staged_changes.sound_modes_of(saved)
    loose = _loose_sound_settings(saved, sm)
    # PAD-2395: one answer for all of them, so no two sounds share a slot (a replacement goes before a
    # sound that only has a setting)
    places = _pair_audio(source_dir, target_dir, {
        **dict.fromkeys(loose, 1), **dict.fromkeys((sm or {}).get("slots") or (), 0),
        **dict.fromkeys(saved.get("audio") or (), 0)}, log_cb)
    a_matched, a_remapped, a_flagged, a_dropped = _plan_audio(saved.get("audio"), places)
    m_matched, m_remapped, m_flagged, m_dropped = _plan_audio((sm or {}).get("slots"), places)
    # PAD-2260: and so do the loudness, EQ and marks of a sound with neither
    s_matched, s_remapped, _s_flagged, _s_dropped = _plan_audio(dict.fromkeys(loose), places)
    # PAD-2209: a mode's own clip is made again from the clip it copies, not looked up by its own name (the
    # new version has no file of that name: the old project made it)
    o_matched, o_dropped = _plan_own_clips(source_dir, target_dir, saved, to_target)
    own_rels = {r["rel"] for r in _own_records(saved)}
    videos = {r: v for r, v in (saved.get("video") or {}).items() if r not in own_rels}
    variants = {r: v for r, v in _variant_map(saved.get(_VARIANT_KEY)).items() if r not in own_rels}
    clip_places = _pair_videos(source_dir, target_dir, [*videos, *variants], to_target)
    v_matched, v_dropped = _plan_video(videos, clip_places)
    # PAD-446: a slot's random clips follow the slot as its replacement does
    vv_matched, vv_dropped = _plan_video(variants, clip_places)
    i_matched, i_dropped = _plan_image(
        source_dir, target_dir, saved.get("image"), to_target)
    t_matched, t_dropped = _plan_text(source_dir, target_dir,
                                      src_rows=src_text_rows)
    g_matched, g_dropped = _plan_group_tags(source_dir, target_dir, saved,
                                            to_target)

    plan = {
        "audio": {"matched": a_matched, "remapped": a_remapped,
                  "flagged": a_flagged, "dropped": a_dropped},
        "video": {"matched": v_matched, "dropped": v_dropped},
        _VARIANT_KEY: {"matched": vv_matched, "dropped": vv_dropped},
        "image": {"matched": i_matched, "dropped": i_dropped},
        "text": {"matched": t_matched, "dropped": t_dropped},
        "group_tags": {"matched": g_matched, "dropped": g_dropped},
        _OWN_KEY: {"matched": o_matched, "dropped": o_dropped},
        _SOUND_MODES_KEY: {"matched": m_matched, "remapped": m_remapped,
                           "flagged": m_flagged, "dropped": m_dropped,
                           "names": list((sm or {}).get("names") or []),
                           "levels": dict((sm or {}).get("levels") or {}),
                           "eqs": dict((sm or {}).get("eqs") or {}),     # PAD-1774
                           "random": list((sm or {}).get("random") or []),
                           "mode_random": dict((sm or {}).get("mode_random") or {}),
                           # PAD-641: the flipper buttons' sounds in attract (no slot: as they are)
                           "attract": list((sm or {}).get("attract") or []),
                           "attract_gap": (sm or {}).get("attract_gap") or 0,
                           "attract_eqs": dict((sm or {}).get("attract_eqs") or {}),    # PAD-1781
                           # PAD-945: the sounds on the shots of the game's modes (no slot either)
                           "shots": list((sm or {}).get("shots") or [])},
        "sound_settings": {"matched": s_matched + s_remapped},      # PAD-2260
        "toggles": {k: saved[k] for k in _TOGGLE_KEYS if k in saved},
        "defaults": {k: dict(saved[k]) for k in _MERGE_KEYS
                     if isinstance(saved.get(k), dict) and saved[k]},
    }
    # PAD-2174: everything else the project holds (co-op, split flipper, the Service menu rows, the themes, ...)
    # and its own files (core/project_carry)
    from . import project_carry
    plan["sections"] = project_carry.plan_sections(saved, staged_changes.load(target_dir))
    # (an own clip's old file is not one of them: the new one is made from the new version's clip)
    plan["files"] = [f for f in project_carry.plan_files(source_dir, target_dir) if f[0] not in own_rels]
    n_defaults = sum(len(v) for v in plan["defaults"].values())
    transfer = (len(a_matched) + len(a_remapped) + len(v_matched)
                + len(vv_matched) + len(i_matched) + len(t_matched)
                + len(g_matched) + n_defaults
                + len(m_matched) + len(m_remapped) + len(o_matched)
                + len(plan["sections"]["carried"]) + len(plan["files"]))
    flagged = len(a_flagged) + len(m_flagged)
    dropped = (len(a_dropped) + len(v_dropped) + len(vv_dropped)
               + len(i_dropped) + len(t_dropped) + len(g_dropped)
               + len(m_dropped) + len(o_dropped))
    plan["totals"] = {"transfer": transfer, "flagged": flagged,
                      "dropped": dropped}
    return plan


# How many slots each detail block names before it summarises the rest.  The
# log pane is a viewport (see MainWindow._trim_log_pane), so a folder-wide
# transfer must not push everything else out of it.
_DETAIL_CAP = 40


def _detail_block(out, level, header, entries, label, cap):
    """Append ``header`` + one indented *label* line per entry to *out*."""
    entries = list(entries or ())
    if not entries:
        return
    out.append((level, header % len(entries)))
    for e in entries[:cap]:
        out.append((level, "    " + label(e)))
    if len(entries) > cap:
        out.append((level, "    ...and %d more" % (len(entries) - cap)))


def _log_lines(log, lines):
    """Push ``[(level, text), ...]`` at a ``log_cb``."""
    for level, text in lines:
        log(text, level)


#: How much of an unmatched string a log line shows.  Long enough to recognise
#: a call-out or a mode title, short enough to keep one string on one line.
_SNIPPET_CAP = 70


def _text_snippet(s):
    """One quoted, single-line, length-capped rendering of a manifest string.

    Quoted because whitespace matters here (padding is what a lot of these
    strings are), and flattened because a game-program string can carry a real
    line break — which would otherwise break the one-line-per-item log."""
    s = (s or "").replace("\r", " ").replace("\n", "\\n").replace("\t", " ")
    if len(s) > _SNIPPET_CAP:
        s = s[:_SNIPPET_CAP] + "…"
    return '"%s"' % s


_TEXT_SIDE = {"stock": "only in the stock old-version extract",
              "modded": "only in your modded extract"}


def unmatched_text_lines(notes, cap=_DETAIL_CAP):
    """Name the text a :func:`diff_baked_mods` compare could NOT line up
    between the two old-version extracts.  Returns ``[(log_level, text), ...]``
    from that call's *notes*, empty when everything paired.

    The compare used to report those as a bare count, which tells the user
    nothing about whether the thing it skipped was one of his own mods or a
    line the vendor changed on its own.  A tester asked for the strings
    themselves: "showing part of the text not matched would be helpful in
    understanding if it was something important or just something Stern did
    that has no relevance to the update.\""""
    out = []
    _detail_block(
        out, "warning",
        "Text: %d string(s) couldn't be lined up between the two old-version "
        "extracts, so no edit to them can be carried.  Here they are — if "
        "none of them are yours, nothing of yours was skipped:",
        notes.get("unpaired_text_rows"),
        lambda e: "%s  —  %s: %s" % (e["path"],
                                     _TEXT_SIDE.get(e["side"], e["side"]),
                                     _text_snippet(e["text"])),
        cap)
    _detail_block(
        out, "warning",
        "Text: %d asset(s) hold text in the stock extract but aren't in the "
        "modded one, so their text couldn't be compared:",
        notes.get("skipped_text_paths"), lambda p: p, cap)
    return out


#: File that carries the COMPLETE unpaired-string list, written beside the
#: project's own log.  The log block above is capped because the pane is a
#: viewport, and on a real card the cap is what the user actually sees: 195
#: strings couldn't be paired, the log showed 40 and "...and 155 more", and the
#: tester mailed in "The text does look like Stern items but I can only see the
#: first section" (PAD-124).  So the whole list — every string, in full, not
#: snippet-capped — goes to a file he can open, and the log says where.
UNMATCHED_TEXT_REPORT = "unmatched-text.txt"


def _text_full(s):
    """Like :func:`_text_snippet` but for the report file: quoted and
    control-char-escaped (a game string can carry a real line break, and one
    row per line is what makes the file readable), never truncated."""
    s = (s or "").replace("\\", "\\\\").replace("\r", "\\r")
    s = s.replace("\n", "\\n").replace("\t", "\\t")
    return '"%s"' % s


def write_unmatched_text_report(notes, out_dir, modded_dir="", stock_dir=""):
    """Write every string a :func:`diff_baked_mods` compare could NOT pair to
    ``<out_dir>/logs/unmatched-text.txt`` and return that path.

    Returns None when there is nothing to write, when no folder was given, or
    when the write failed — like the session log, this is a convenience and
    must never take a transfer down with it (a read-only folder, a NAS that
    dropped, a full disk).

    Grouped by asset and side, because on a real card every row of a block
    repeats the same asset path and the same reason; the counts here match the
    ones in the log.
    """
    rows = list(notes.get("unpaired_text_rows") or ())
    paths = list(notes.get("skipped_text_paths") or ())
    if not out_dir or not (rows or paths):
        return None
    groups = {}
    for r in rows:
        groups.setdefault((r["path"], r["side"]), []).append(r["text"])
    out = ["Strings that could not be lined up between the two old-version "
           "extracts", "=" * 74, "",
           "Your modded extract: %s" % (modded_dir or "?"),
           "Stock extract of the same version: %s" % (stock_dir or "?"),
           "Written %s" % time.strftime("%Y-%m-%d %H:%M:%S"), "",
           "No edit to any of these can be carried across. If you don't "
           "recognize a line it is",
           "the factory's own; if you do, it is yours and worth a second "
           "look.", ""]
    for (path, side), texts in groups.items():
        out.append("%s  —  %d string(s) %s:"
                   % (path, len(texts), _TEXT_SIDE.get(side, side)))
        out.extend("    " + _text_full(t) for t in texts)
        out.append("")
    if paths:
        out.append("%d asset(s) hold text in the stock extract but aren't in "
                   "the modded one," % len(paths))
        out.append("so their text couldn't be compared at all:")
        out.extend("    " + p for p in paths)
        out.append("")
    dest = os.path.join(out_dir, session_log.PROJECT_LOG_DIR,
                        UNMATCHED_TEXT_REPORT)
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write("\n".join(out))
    except OSError:
        return None
    return dest


def _unpaired_audio_lines(slots, cap=_DETAIL_CAP):
    """Name the sound slots a :func:`diff_baked_mods` compare found on only
    one side, for the same reason :func:`unmatched_text_lines` names strings —
    the count alone doesn't say whether a mod was skipped."""
    out = []
    for side, header in (
            ("modded", "Audio: %d slot(s) are only in your modded extract, so "
                       "there's no stock sound to compare them against:"),
            ("stock", "Audio: %d slot(s) are only in the stock extract, so "
                      "any mod you made to them can't be seen:")):
        _detail_block(out, "warning", header,
                      [r for s, r in slots or () if s == side],
                      _slot_name, cap)
    return out


def _audio_fail_line(e):
    """One log line for an audio replacement that could not be placed: the slot,
    its stock byte length, and the new-version slots of that same length.

    A tester asked for exactly this after a run told him some of his sounds did
    not match and named nothing else: "there is no detail log or anything to see
    which ones actually failed with details of size, index etc."
    """
    parts = []
    size = e.get("size")
    if size:
        parts.append("%s bytes" % format(size, ","))
    near = e.get("near") or []
    if near:
        shown = ", ".join(_slot_name(r) for r in near[:_NEAR_CAP])
        if len(near) > _NEAR_CAP:
            shown += " and %d more" % (len(near) - _NEAR_CAP)
        parts.append("same length as %s in the new version, but the audio "
                     "differs" % shown)
    elif size:
        parts.append("nothing of that length in the new version")
    return e["src_rel"] + ("  (%s)" % "; ".join(parts) if parts else "")


def _slot_name(rel):
    """Just the filename of an ``audio/...`` rel — the leading folder is the
    same for every one of them and only costs line width."""
    return rel.rpartition("/")[2] or rel


_VIDEO_DUP_RE = re.compile(r"_\d+$")
_VIDEO_UNNAMED_RE = re.compile(r"^video_\d+$", re.IGNORECASE)


def _video_title(rel):
    """The scene title a video's filename was made from (extension and the
    extractor's ``_N`` duplicate suffix dropped, case folded), or ``None``
    for a positional ``video_NNNN`` name, which says nothing about the
    clip."""
    stem = os.path.splitext(_slot_name(rel))[0]
    if _VIDEO_UNNAMED_RE.match(stem):
        return None
    return _VIDEO_DUP_RE.sub("", stem).lower() or None


def _same_length_note(a):
    """The one line worth drawing from a whole block of failures: how many of
    them the new version *does* have at exactly the same length.

    Sounds that pair by length and not by content are the signature of a decode
    that went wrong on one side, not of a version that re-recorded them — and
    that is a thing the user can fix by re-extracting, unlike a genuinely
    re-recorded callout.  Silent when nothing lines up that way.
    """
    fails = list(a.get("dropped") or ()) + list(a.get("flagged") or ())
    n = sum(1 for e in fails if e.get("near"))
    if not n:
        return []
    return [("error",
             "Transfer: %d of those sound(s) DO exist in the new version at "
             "exactly the same length, only with different audio. That "
             "normally means one of the two folders was extracted by an older "
             "release rather than that the sound changed — re-extract both "
             "folders with this version and run the transfer again." % n)]


def _gone(sec):
    """*sec*'s dropped entries the new version has nothing for."""
    return [e for e in (sec or {}).get("dropped") or () if not e.get("taken_by")]


def _crowded_out(out, header, sec, cap):
    """PAD-2395: the block for *sec*'s dropped entries whose place another replacement has."""
    _detail_block(
        out, "error", header, [e for e in (sec or {}).get("dropped") or () if e.get("taken_by")],
        lambda e: "%s  (its place went to %s)" % (e.get("src_rel") or e["rel"], e["taken_by"]), cap)


def plan_detail_lines(plan, cap=_DETAIL_CAP):
    """Name, slot by slot, what a transfer plan can't carry — and where the
    sounds that moved index landed.  Returns ``[(log_level, text), ...]``,
    empty when everything transfers cleanly.

    :func:`plan_transfer` reconciles by content, so the mods it can't place
    are the interesting ones: a sound the new version re-recorded, a clip the
    other model doesn't have.  The confirm dialog only has room for COUNTS,
    which left the user to diff the two extracts by hand to find out WHICH of
    his mods didn't come across (DoomWalrus666, Pro -> Premium: "it missed a
    couple ... I guess I will need to run a compare to truly figure them all
    out").  These lines go in the log, which survives the dialog.
    """
    out = []
    from . import project_carry, version_pairing
    if plan.get("pairing") == version_pairing.MARK:
        return version_pairing.detail_lines(plan, cap)
    sec = plan.get("sections") or {}
    if sec.get("carried"):
        out.append(("info", "Transfer: carried as they are: %s."
                    % project_carry.section_words(sec["carried"])))
    if sec.get("kept"):
        out.append(("info", "Transfer: the new project already has its own %s, so those stay as they are there."
                    % project_carry.section_words(sec["kept"])))
    if plan.get("files"):
        out.append(("info", "Transfer: %d of the project's own files (random clips, music mode files, pictures, "
                    "notes) go into the new project." % len(plan["files"])))
    a = plan.get("audio") or {}
    _detail_block(
        out, "info",
        "Transfer: %d sound(s) moved to a new index in the new version — "
        "their replacements follow:",
        a.get("remapped"),
        lambda e: "%s  ->  %s" % (e["src_rel"], e["tgt_rel"]), cap)
    _detail_block(
        out, "error",
        "Transfer: %d audio replacement(s) can NOT be carried — no sound in "
        "the new version has identical audio (re-recorded, or only on the "
        "other model).  Re-pick these by hand on the Replace Audio tab:",
        _gone(a), _audio_fail_line, cap)
    _crowded_out(
        out,
        "Transfer: %d audio replacement(s) can NOT be carried — another "
        "of your replacements already has that place in the new version.  "
        "Choose which one to keep there on the Audio tab:",
        a, cap)
    _detail_block(
        out, "error",
        "Transfer: %d audio replacement(s) flagged — that index now holds a "
        "DIFFERENT sound, so applying them would replace the wrong sound:",
        a.get("flagged"), _audio_fail_line, cap)
    out.extend(_same_length_note(a))
    v_matched = (plan.get("video") or {}).get("matched") or ()
    _detail_block(
        out, "info",
        "Transfer: %d video(s) are the same clip under a different name in "
        "the new version — their replacements follow:",
        [e for e in v_matched
         if e.get("how") == "content" and e.get("src_rel")
         and _slot_name(e["src_rel"]) != _slot_name(e["rel"])],
        lambda e: "%s  ->  %s" % (e["src_rel"], e["rel"]), cap)
    _detail_block(
        out, "warning",
        "Transfer: %d video replacement(s) went to the clip in the same "
        "place, but the new version changed that clip and calls it something "
        "else.  Play these in Emulate before flashing:",
        [e for e in v_matched
         if e.get("how") in ("card", "name") and e.get("src_rel")
         and _video_title(e["src_rel"]) and _video_title(e["rel"])
         and _video_title(e["src_rel"]) != _video_title(e["rel"])],
        lambda e: "%s  ->  %s" % (e["src_rel"], e["rel"]), cap)
    _detail_block(
        out, "error",
        "Transfer: %d video replacement(s) can NOT be carried — the new "
        "version has no matching clip:",
        _gone(plan.get("video")), lambda e: e["rel"], cap)
    _crowded_out(
        out,
        "Transfer: %d video replacement(s) can NOT be carried — another "
        "of your replacements already has that place in the new version.  "
        "Choose which one to keep there on the Video tab:",
        plan.get("video"), cap)
    _detail_block(
        out, "error",
        "Transfer: %d slot(s) with random clips can NOT be carried — the new "
        "version has no matching clip:",
        _gone(plan.get(_VARIANT_KEY)), lambda e: e["rel"], cap)
    _crowded_out(
        out,
        "Transfer: %d slot(s) with random clips can NOT be carried — another "
        "of your replacements already has that place in the new version.  "
        "Choose which one to keep there on the Video tab:",
        plan.get(_VARIANT_KEY), cap)
    o = plan.get(_OWN_KEY) or {}
    _detail_block(
        out, "info",
        "Transfer: %d clip(s) of a mode's own (a clip two modes share, with a video of its own in one) are "
        "made again from the new version's clip, with their videos:",
        o.get("matched"), lambda e: ("%s  ->  %s" % (e["src"]["rel"], e["rec"]["rel"])
                                     if e["src"]["rel"] != e["rec"]["rel"] else e["rec"]["rel"]), cap)
    _detail_block(
        out, "error",
        "Transfer: %d clip(s) of a mode's own can NOT be carried — the new version doesn't have the clip "
        "they are a copy of:",
        o.get("dropped"), lambda e: e["rel"], cap)
    m = plan.get(_SOUND_MODES_KEY) or {}
    _detail_block(
        out, "info",
        "Transfer: %d sound(s) with music mode files moved to a new index in "
        "the new version — their mode files follow:",
        m.get("remapped"),
        lambda e: "%s  ->  %s" % (e["src_rel"], e["tgt_rel"]), cap)
    _detail_block(
        out, "error",
        "Transfer: %d sound(s)' music mode files can NOT be carried — no sound "
        "in the new version has identical audio.  Give these their mode files "
        "again on the Audio tab:",
        _gone(m), _audio_fail_line, cap)
    _crowded_out(
        out,
        "Transfer: %d sound(s)' music mode files can NOT be carried — another "
        "of your replacements already has that place in the new version.  "
        "Choose which one to keep there on the Audio tab:",
        m, cap)
    _detail_block(
        out, "error",
        "Transfer: %d sound(s)' music mode files flagged — that index now "
        "holds a DIFFERENT sound:",
        m.get("flagged"), _audio_fail_line, cap)
    out.extend(_same_length_note(m))
    _detail_block(
        out, "error",
        "Transfer: %d image replacement(s) can NOT be carried — the new "
        "version has no matching image:",
        _gone(plan.get("image")), lambda e: e["rel"], cap)
    _crowded_out(
        out,
        "Transfer: %d image replacement(s) can NOT be carried — another "
        "of your replacements already has that place in the new version.  "
        "Choose which one to keep there on the Images tab:",
        plan.get("image"), cap)
    _detail_block(
        out, "error",
        "Transfer: %d text edit(s) can NOT be carried — that original text "
        "isn't in the new version:",
        (plan.get("text") or {}).get("dropped"), lambda e: e["original"], cap)
    _detail_block(
        out, "error",
        "Transfer: %d renamed image group(s) can NOT be carried — that group "
        "isn't in the new version:",
        (plan.get("group_tags") or {}).get("dropped"), lambda e: e["key"], cap)
    return out


def _origin_key(path):
    """Sidecar key identifying the folder a transfer's mods came FROM."""
    return os.path.normcase(os.path.abspath(path)) if path else ""


def prior_transfer_size(target_dir, origin):
    """How many assignments *target_dir* still holds from an earlier transfer
    of *origin*'s mods (0 when there was none).

    Lets the caller say so before it applies another one — those entries are
    about to be replaced by the new run's result."""
    rec = (staged_changes.load(target_dir).get("transfers")
           or {}).get(_origin_key(origin)) or {}
    return sum(len(v) for v in rec.values() if isinstance(v, dict))


def apply_transfer(source_dir, target_dir, plan, include_flagged=False,
                   src_saved=None, origin=None, layout=None):
    """Merge *plan*'s transferable edits into *target_dir*'s sidecar + text
    manifest.  Existing target edits are preserved unless a transferred entry
    targets the same slot/string.  ``include_flagged`` also applies the audio
    entries whose index was reused (off by default — those are the risky ones).
    ``src_saved`` overrides the source sidecar (pairs with ``plan_transfer``'s
    ``saved``).  Returns ``{"audio", "video", "video_variants", "sound_modes",
    "image", "text", "group_tags", "defaults", "superseded"}`` counts actually
    written (``video_variants``: slots given their random clips, PAD-446;
    ``sound_modes``: sounds given their music mode files, PAD-494).

    *origin* is the folder the mods CAME FROM as the user named it — field 1
    of the Mod Pack tab, which for a baked-in-mods transfer is the modded
    extract rather than *source_dir* (the stock baseline the plan was keyed
    off).  What each transfer wrote is recorded under that folder's key in the
    target's sidecar, and re-transferring the SAME old extract onto the SAME
    folder now REPLACES that record instead of piling a second set of
    assignments on top of it: entries the earlier run staged and this one did
    not are removed (and their slot restored, if the earlier run had also been
    built into the folder), counted as ``superseded``.

    That is the difference between the two routes doing what the app tells the
    user they do and not.  Running the no-baseline compare first and then the
    accurate one with a stock old-version extract in field 3 — the app's own
    advice when the first run reports hundreds of images (PAD-108) — used to
    leave every one of those first-run assignments in place, so the folder
    still carried the vendor's between-version re-bakes that field 3 exists to
    filter out, with nothing on screen saying so.  An assignment the user has
    since re-pointed themselves is left alone: only an entry still holding
    exactly what that transfer wrote is superseded.
    """
    if src_saved is None:
        src_saved = staged_changes.load(source_dir)
    tgt = staged_changes.load(target_dir)
    key = _origin_key(origin or source_dir)
    transfers = dict(tgt.get("transfers") or {})
    prior = transfers.get(key) or {}
    # What THIS run writes, per category — the record that supersedes the
    # previous one.
    record = {"audio": {}, "video": {}, "image": {}, "text": {},
              _VARIANT_KEY: {}, _SOUND_MODES_KEY: {}}

    src_loop = src_saved.get("audio_loop") or {}
    src_keep = src_saved.get("audio_keep") or {}
    src_levels = src_saved.get("audio_levels") or {}
    src_eq = src_saved.get("audio_eq") or {}
    src_cut = set(src_saved.get("audio_cut_rels") or ())         # PAD-1741
    tgt_audio = dict(tgt.get("audio") or {})
    tgt_loop = dict(tgt.get("audio_loop") or {})
    tgt_keep = dict(tgt.get("audio_keep") or {})
    tgt_levels = dict(tgt.get("audio_levels") or {})
    tgt_eq = dict(tgt.get("audio_eq") or {})
    tgt_cut = list(tgt.get("audio_cut_rels") or ())
    carried = {}                                        # PAD-1908: src_rel -> [tgt_rel], for the audio profiles

    def _put_audio(src_rel, tgt_rel, repl):
        carried.setdefault(src_rel, [])
        if tgt_rel not in carried[src_rel]:
            carried[src_rel].append(tgt_rel)
        tgt_audio[tgt_rel] = repl
        record["audio"][tgt_rel] = repl
        if src_rel in src_loop:
            tgt_loop[tgt_rel] = src_loop[src_rel]
        if src_rel in src_keep:
            tgt_keep[tgt_rel] = src_keep[src_rel]
        # A hand-set loudness belongs to the replacement, not to the card: a
        # song lifted 4 dB on the Pro is the same 4 dB on the Premium.
        if src_rel in src_levels:
            tgt_levels[tgt_rel] = src_levels[src_rel]
        # so is its EQ (PAD-1774)
        if src_rel in src_eq:
            tgt_eq[tgt_rel] = src_eq[src_rel]
        # and its "Cut to the original's length" tick (PAD-1741)
        if src_rel in src_cut and tgt_rel not in tgt_cut:
            tgt_cut.append(tgt_rel)

    for e in plan["audio"]["matched"] + plan["audio"]["remapped"]:
        _put_audio(e["src_rel"], e["tgt_rel"], e["repl"])
    if include_flagged:
        for e in plan["audio"]["flagged"]:
            _put_audio(e["src_rel"], e.get("tgt_rel") or e["src_rel"], e["repl"])

    tgt_video = dict(tgt.get("video") or {})
    for e in plan["video"]["matched"]:
        tgt_video[e["rel"]] = e["repl"]
        record["video"][e["rel"]] = e["repl"]
    n_video = len(record["video"])              # the slots written, before the modes' own clips join them

    tgt_image = dict(tgt.get("image") or {})
    for e in plan["image"]["matched"]:
        tgt_image[e["rel"]] = e["repl"]
        record["image"][e["rel"]] = e["repl"]

    # PAD-446: a slot's random clips, the list as the old folder had it
    tgt_variants = _variant_map(tgt.get(_VARIANT_KEY))
    for e in (plan.get(_VARIANT_KEY) or {}).get("matched", ()):
        tgt_variants[e["rel"]] = list(e["repl"])
        record[_VARIANT_KEY][e["rel"]] = list(e["repl"])

    # PAD-2209: each mode's own clip made again on the new version (as the Video tab makes one: the clip it
    # copies under its own name, and the record the Write reads), with its replacement and random clips
    n_own = _apply_own_clips(target_dir, tgt, plan, record, tgt_video, tgt_variants)

    # Drop what the previous transfer of the same mods staged and this one
    # didn't — but only where the entry still holds that transfer's own
    # replacement, so an assignment the user re-pointed by hand survives.  A
    # slot the earlier run had already been built into carries a pristine
    # snapshot; putting it back is what makes the folder match the sidecar
    # again.
    n_superseded = 0
    for kind, current in (("audio", tgt_audio), ("video", tgt_video),
                          ("image", tgt_image)):
        for rel, repl in (prior.get(kind) or {}).items():
            if rel in record[kind] or current.get(rel) != repl:
                continue
            del current[rel]
            n_superseded += 1
            if kind == "audio":
                tgt_loop.pop(rel, None)
                tgt_keep.pop(rel, None)
                tgt_levels.pop(rel, None)
                if tgt.get(_PROFILES_KEY):
                    tgt[_PROFILES_KEY] = _profiles.drop_rel(tgt[_PROFILES_KEY], rel)
            staged_originals.revert(target_dir, rel)
    # random clips change no file in the folder, so nothing is put back for them
    for rel, files in (prior.get(_VARIANT_KEY) or {}).items():
        if rel in record[_VARIANT_KEY] or tgt_variants.get(rel) != list(files):
            continue
        del tgt_variants[rel]
        n_superseded += 1

    n_superseded += _apply_sound_modes(tgt, plan, record, prior,
                                       include_flagged)

    # PAD-2364: the files changed in the old folder itself, and where every other file of it went
    from . import version_pairing
    pairing, media, n_edited = None, None, 0
    if layout is not None:
        pairing = version_pairing.Pairing(source_dir, target_dir, layout)
        n_edited, back = version_pairing.apply_edited(target_dir, plan, record, prior)
        n_superseded += back

    # PAD-1908: each audio profile's loudness and EQ go with the sound they belong to, as profile 1's do
    sm_plan = plan.get(_SOUND_MODES_KEY) or {}
    for e in list(sm_plan.get("matched") or ()) + list(sm_plan.get("remapped") or ()):
        if e["tgt_rel"] not in carried.setdefault(e["src_rel"], []):
            carried[e["src_rel"]].append(e["tgt_rel"])
    if include_flagged:
        for e in sm_plan.get("flagged") or ():
            carried.setdefault(e["src_rel"], [e.get("tgt_rel") or e["src_rel"]])
    for e in (plan.get("sound_settings") or {}).get("matched") or ():
        carried.setdefault(e["src_rel"], [e["tgt_rel"]])
    # PAD-2260: a sound with no replacement of its own keeps its loudness, EQ and "Cut" tick too,
    # where the new version's has none yet
    for src_rel, rels in carried.items():
        for rel in rels:
            if rel in record["audio"]:
                continue
            for src, dst in ((src_levels, tgt_levels), (src_eq, tgt_eq)):
                if src.get(src_rel):
                    dst.setdefault(rel, src[src_rel])
            if src_rel in src_cut and rel not in tgt_cut:
                tgt_cut.append(rel)
    if src_saved.get(_PROFILES_KEY):
        prof = _profiles.carry(src_saved[_PROFILES_KEY], tgt.get(_PROFILES_KEY), carried)
        if prof:
            tgt[_PROFILES_KEY] = prof
        else:
            tgt.pop(_PROFILES_KEY, None)

    for kind, current in (("audio", tgt_audio), ("video", tgt_video),
                          ("image", tgt_image), ("audio_loop", tgt_loop),
                          ("audio_keep", tgt_keep),
                          ("audio_levels", tgt_levels),
                          ("audio_eq", tgt_eq),
                          ("audio_cut_rels", tgt_cut),
                          (_VARIANT_KEY, tgt_variants)):
        if current:
            tgt[kind] = current
        else:
            tgt.pop(kind, None)

    # Renamed image groups: a name the user already gave a group on the
    # TARGET extract wins over the transferred one (same rule as toggles).
    n_tags = 0
    tgt_tags = dict(tgt.get("image_group_tags") or {})
    for e in (plan.get("group_tags") or {}).get("matched", ()):
        if e["key"] not in tgt_tags:
            tgt_tags[e["key"]] = e["name"]
            n_tags += 1
    if tgt_tags:
        tgt["image_group_tags"] = tgt_tags

    # Toggles copy over only if the target doesn't already set them.
    for k, v in plan.get("toggles", {}).items():
        tgt.setdefault(k, v)

    # PAD-2174: every other section of the project (co-op, split flipper, practice, the Service menu rows, the
    # themes, the per-slot settings ...), the target's own winning, and the project folder's own files
    from . import project_carry
    carry_lines = []
    if pairing is not None:
        media = pairing.media({**{e["src_rel"]: [e["rel"]] for k in ("image", "video", _VARIANT_KEY)
                                  for e in plan[k]["matched"]}, **carried})
    sections = project_carry.apply_sections(src_saved, tgt, target_dir, carried, media)
    n_marks = project_carry.carry_marks(source_dir, target_dir, carried, media)
    if n_marks:
        carry_lines.append(("info", "Carried %d mark(s) (Checked, Needs work)." % n_marks))
    n_voices = project_carry.carry_voices(source_dir, target_dir, carried)
    if n_voices:
        carry_lines.append(("info", "Carried the voices of %d callout(s)." % n_voices))
    own_old = {r["rel"] for r in _own_records(src_saved)}      # PAD-2209: made again above, not carried
    moved = project_carry.carry_files(
        source_dir, target_dir,
        [f for f in project_carry.plan_files(source_dir, target_dir, pairing) if f[0] not in own_old],
        log=lambda t, level="info": carry_lines.append((level, t)),
        to_target=pairing.to_target if pairing is not None else None)
    if moved:
        for k in list(tgt):
            if k != "transfers":
                tgt[k] = project_carry.repoint(tgt[k], moved)

    # PAD-782: the attract items (photos, clips and text cards between the game's attract screens) are the project's
    # as a whole: carried when the target has none of its own. Their files stay where they were picked.
    n_attract = 0
    at = src_saved.get("attract_items")
    from ..plugins.stern.attract_items import asks as _attract_asks
    if _attract_asks(at) and not _attract_asks(tgt.get("attract_items")):
        tgt["attract_items"] = at
        n_attract = len(at.get("items") or []) or 1        # PAD-1407: a record of hidden screens alone counts

    # Staged Defaults-tab edits, merged per setting / per high-score slot so
    # anything already set on the target extract stays as the user left it.
    n_defaults = 0
    for k, vals in (plan.get("defaults") or {}).items():
        merged = dict(tgt.get(k) or {})
        for name, v in vals.items():
            if name not in merged:
                merged[name] = v
                n_defaults += 1
        if merged:
            tgt[k] = merged

    # Text: fill matching originals in the target manifest, and blank the ones
    # the previous transfer filled that this one no longer claims.
    n_text = 0
    # keyed by the original and, for one mode's own text (PAD-470), the mode
    # (PAD-2364: with a layout, by the original and its file)
    new_by_original = {_text_record_key(e["original"], e.get("path") or e.get("part") or ""):
                       e["new"] for e in plan["text"]["matched"]}
    stale_text = {o: v for o, v in (prior.get("text") or {}).items()
                  if o not in new_by_original}
    if new_by_original or stale_text:
        rows = text_manifest.load(target_dir)
        touched = False
        for r in rows:
            k = _text_record_key(r["original"], r["path"] if layout is not None else _text_part(r))
            if k in new_by_original:
                r["replacement"] = new_by_original[k]
                record["text"][k] = r["replacement"]
                n_text += 1
                touched = True
            elif r["replacement"] and r["replacement"] == stale_text.get(k):
                r["replacement"] = ""
                n_superseded += 1
                touched = True
        if touched:
            text_manifest.save(target_dir, rows)

    written = {k: v for k, v in record.items() if v}
    if written:
        transfers[key] = written
    else:
        transfers.pop(key, None)
    if transfers:
        tgt["transfers"] = transfers
    else:
        tgt.pop("transfers", None)
    staged_changes.save(target_dir, tgt)

    return {"audio": len(record["audio"]), "video": n_video,
            _VARIANT_KEY: len(record[_VARIANT_KEY]),
            _SOUND_MODES_KEY: len(record[_SOUND_MODES_KEY]),
            "image": len(record["image"]), "text": n_text,
            "group_tags": n_tags, "defaults": n_defaults,
            "attract_items": n_attract, _OWN_KEY: n_own,
            "sections": sections["sections"], "slot_sections": sections["slots"],
            "edited": n_edited, "slots_lost": sections["lost"], "files": len(moved), "carry_lines": carry_lines,
            "superseded": n_superseded}


def _apply_own_clips(target_dir, tgt, plan, record, tgt_video, tgt_variants):
    """PAD-2209: put *plan*'s own clips on *target_dir* (*tgt* its sidecar): each one's file, a copy of the new
    version's clip it copies (a file already there is kept), its record (replacing one for the same mode's copy
    of that clip), its replacement in *tgt_video* and its random clips in *tgt_variants*. Returns how many."""
    import shutil
    entries = (plan.get(_OWN_KEY) or {}).get("matched") or ()
    if not entries:
        return 0
    recs = [dict(r) for r in tgt.get(_OWN_KEY) or () if isinstance(r, dict)]
    n = 0
    for e in entries:
        rec = e["rec"]
        dst = _abs(target_dir, rec["rel"])
        if not os.path.isfile(dst):
            try:
                shutil.copy2(_stock_path(target_dir, rec["of"]), dst)
            except OSError:
                continue
        recs = [r for r in recs if not (r.get("mode") == rec["mode"] and
                                        (r.get("of") == rec["of"] or r.get("rel") == rec["rel"]))]
        recs.append(dict(rec))
        if e.get("repl"):
            tgt_video[rec["rel"]] = e["repl"]
            record["video"][rec["rel"]] = e["repl"]
        if e.get("variants"):
            tgt_variants[rec["rel"]] = list(e["variants"])
            record[_VARIANT_KEY][rec["rel"]] = list(e["variants"])
        n += 1
    tgt[_OWN_KEY] = recs
    return n


def carried_words(res):
    """ "; co-op and team play, split flipper and handicap carried; 1,746 of the project's own files" for an
    :func:`apply_transfer` result (PAD-2174), or "" when it carried none of those."""
    from . import project_carry
    parts = []
    if res.get(_OWN_KEY):
        parts.append("%d clip(s) of a mode's own carried" % res[_OWN_KEY])
    if res.get("sections"):
        parts.append("%s carried" % project_carry.section_words(res["sections"]))
    if res.get("edited"):
        parts.append("%s edited file(s) carried" % format(res["edited"], ","))
    if res.get("files"):
        parts.append("%s of the project's own files" % format(res["files"], ","))
    return "".join("; " + p for p in parts)


def _apply_sound_modes(tgt, plan, record, prior, include_flagged):
    """PAD-494: merge *plan*'s music mode files into *tgt* (a sidecar), each
    sound's files under the sound they paired with, their loudness with them
    (:func:`staged_changes.merge_sound_modes`), and record them in *record*.
    A file the previous transfer of the same mods gave a sound, which this one
    does not and which the sound still holds, is taken off.  Returns how many
    were taken off."""
    sm = plan.get(_SOUND_MODES_KEY) or {}
    entries = list(sm.get("matched") or ()) + list(sm.get("remapped") or ())
    if include_flagged:
        entries += [dict(e, tgt_rel=e.get("tgt_rel") or e["src_rel"]) for e in sm.get("flagged") or ()]
    levels = sm.get("levels") or {}
    eqs = sm.get("eqs") or {}                           # PAD-1774
    rec = {"names": list(sm.get("names") or []), "slots": {}, "levels": {},
           "eqs": {}, "random": []}
    if sm.get("attract"):
        rec["attract"] = list(sm["attract"])
        if sm.get("attract_gap"):
            rec["attract_gap"] = sm["attract_gap"]
        if sm.get("attract_eqs"):
            rec["attract_eqs"] = dict(sm["attract_eqs"])       # PAD-1781
    if sm.get("shots"):
        rec["shots"] = list(sm["shots"])
    for e in entries:
        rec["slots"][e["tgt_rel"]] = dict(e["repl"])
        if e["src_rel"] in (sm.get("random") or ()):
            rec["random"].append(e["tgt_rel"])        # PAD-638: its files at random
        if (sm.get("mode_random") or {}).get(e["src_rel"]):
            rec.setdefault("mode_random", {})[e["tgt_rel"]] = list(sm["mode_random"][e["src_rel"]])
        if levels.get(e["src_rel"]):
            rec["levels"][e["tgt_rel"]] = dict(levels[e["src_rel"]])
        if eqs.get(e["src_rel"]):
            rec["eqs"][e["tgt_rel"]] = dict(eqs[e["src_rel"]])
        record[_SOUND_MODES_KEY][e["tgt_rel"]] = dict(e["repl"])
    if rec["slots"] or any(rec["names"]) or rec.get("attract") or rec.get("shots"):
        staged_changes.merge_sound_modes(tgt, rec)
    n = 0
    stale = prior.get(_SOUND_MODES_KEY) or {}
    if stale and isinstance(tgt.get(_SOUND_MODES_KEY), dict):
        here = tgt[_SOUND_MODES_KEY]
        for rel, files in stale.items():
            for m, f in files.items():
                if (record[_SOUND_MODES_KEY].get(rel) or {}).get(m) == f:
                    continue
                if ((here.get("slots") or {}).get(rel) or {}).get(m) != f:
                    continue              # the user re-pointed it since
                del here["slots"][rel][m]
                ((here.get("levels") or {}).get(rel) or {}).pop(m, None)
                ((here.get("eqs") or {}).get(rel) or {}).pop(m, None)
                n += 1
        here["slots"] = {r: v for r, v in (here.get("slots") or {}).items() if v}
        here["levels"] = {r: v for r, v in (here.get("levels") or {}).items()
                          if v and r in here["slots"]}
        if "eqs" in here:
            here["eqs"] = {r: v for r, v in (here.get("eqs") or {}).items()
                           if v and r in here["slots"]}
        if not here["slots"] and not any(here.get("names") or []) \
                and not here.get("turns") and not here.get("attract") and not here.get("shots"):
            tgt.pop(_SOUND_MODES_KEY, None)
    return n
