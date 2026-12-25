"""MUSIC MODES ON A SPIKE 3 CARD (PAD-1324).

Spike 2's music modes (:mod:`.sound_modes`, PAD-494) give a sound files for modes 2.. and put
MUSIC MODE in the operator menu; the runtime hands the game a mode's DESCRIPTOR at its resolver, the
sound's length declared there. A Spike 3 game plays a sound for as long as its own RECORD says (the
frames in ``image.bin``'s directory: a 20 s file under a 26 s carrier was heard looping past it,
PAD-1296), and its descriptors are 64-bit, so a Spike 3 card needs no descriptor of the game's:

1. each mode file is made into its slot's format (:func:`.sound_modes.convert`, its own loudness
   offset applied) and APPENDED to the game's ``image.bin`` as a record of its own, keyed beside
   the slot's record (:func:`.spike3_write.free_key`, the modes' own sounds' road, PAD-1296); one
   file in several modes of a slot at one loudness is one record. It plays at its own length, as
   a Spike 3 replacement does;
2. ``sounds.cfg`` beside the 64-bit runtime says where the setting's value lives (``setting``,
   the program's own address: the runtime adds the PIE's load address) and, for each slot and
   mode, ``mswap <m> <slot's key> <mode m's key>``: pad_mode_runtime.c swaps the key at the
   game's record lookup (``site sound_lookup``) while the setting says m;
3. MUSIC MODE goes on the operator menu's **Audio Content** page (Adjustments > Machine Settings),
   found by the page's NAME (:func:`.menu_settings.wide_category`), on a setting the game no
   longer uses: the descriptor, captions and help rewritten in place and the menu's page table
   grown (:func:`.menu_settings.grow_wide_program`, PAD-1321). The card's own program is never
   touched: the grown copy goes beside the runtime as ``game.pad``, and the modes' hook
   (:data:`.spike3_modes.HOOK_SCRIPT`) runs it in the stock one's place, so taking the modes off
   (or a Write without them) gives the card its own program back.

Emulator-proven on Star Wars ELG 1.10, Fallout LE 0.82, Transformers LE 0.96 and 1.00 and Pokemon LE and Pro 0.87 and 0.88 (the row on Audio Content, set in the menu;
mode 2's and mode 3's records played, mode 1 the game's own) - docs/plans/spike3_modes.md "Music modes
on Spike 3".

PAD-1358: a MUSIC BANK's song (``music_catNN_NNNN``, record NNNN of ``image-scNN.bin``; most of Fallout's
game music) takes mode files too. A bank has a descriptor table of its own naming its records by key, a
request plays its sound id ``NN << 16 | n``, and the game finds the record at the same lookup, so its mode
files are records appended to that bank, keyed beside the song with the bank's number (the params' low 12
bits, :data:`BANK_KEEP`) kept, and swapped by the same ``mswap`` lines - docs/plans/spike3_modes.md "Music
modes for bank songs".
"""
import dataclasses
import os
import posixpath
import struct

from . import sound_modes as SMo

#: the program the hook runs in the stock one's place (in pad/padmode)
PROGRAM_NAME = "game.pad"

#: ``<game>-<version>`` of the Spike 3 builds MUSIC MODE goes on: a shipped Spike 3 port naming
#: ``sound_lookup`` and a program whose menu takes the row (a DEPRECATED setting to take over and
#: a page table that grows). Each emulator-proven: the row read and set in the menu, mode 2's
#: record played (Transformers LE 0.96 by PAD-1359, once PAD-1293 gave it its port; Pokemon LE 0.87 by
#: PAD-1505, whose menu has the spare setting 0.82's lacks).
#: Pokemon Pro 0.87 by PAD-1553 (the LE 0.87's menu, the same spare setting); Pokemon LE and Pro 0.88 by PAD-2016
#: (0.87's menu, the same spare setting). Walking Dead Remastered LE 0.95 by PAD-2204 (0.92's menu had no spare
#: setting; 0.95's has one). Transformers LE 1.00 by PAD-2204 (0.96's menu). Star Wars LE 0.98 by PAD-2204
#: (0.96's menu had no spare setting; 0.98's has one). Star Wars Pro 0.98 by PAD-2204 (the LE 0.98's menu; Pro 0.84's
#: had no spare setting). AC/DC Remastered 0.87 by PAD-2378 (its menu has the spare setting).
PROVEN = frozenset({"star_wars_elg-1.10", "fallout_le-0.82", "transformers_mtmte_le-0.96", "pokemon_le-0.87",
                    "pokemon_pro-0.87", "pokemon_le-0.88", "pokemon_pro-0.88", "walking_dead_remastered_le-0.95",
                    "transformers_mtmte_le-1.00", "fallout_le-0.83",
                    "star_wars_2025_le-0.98", "star_wars_2025_pro-0.98", "ac_dc_remastered-0.87"})
#: the Spike 3 builds with a port whose menu has no setting the game stopped using
#: (:func:`.menu_settings.offered` refuses them: the siblings of ELG's DEPRECATED rows are live)
NO_ROW = frozenset({"pokemon_le-0.82", "star_wars_2025_le-0.96", "star_wars_2025_pro-0.84",
                    "walking_dead_remastered_le-0.92"})

#: PAD-1358: the param bits a music bank's new record keeps (the bank's number: ``0x82600008`` in image-sc02.bin)
BANK_KEEP = 0xFFF

NOT_PROVEN = "Music modes are not offered on %s yet: on Spike 3 they go on the games the app has proven them on."
NO_ROW_WORDS = ("Music modes are not offered on %s: its operator menu has no setting the game "
                "stopped using, so it cannot take MUSIC MODE.")
#: the parts of the Audio tab's sound pane that ride sounds.cfg and stay Spike 2's
#: PAD-2145: the part of the sound pane a Spike 3 card still leaves out (no Spike 3 port names the game's mode
#: objects, so the runtime cannot tell when one of them runs); sounds in turn, the attract flipper sounds and the
#: jukebox go by their own rules (:mod:`.spike3_sounds`, :func:`.jukebox.title_refusal`)
# parity: gap, not ported yet: sounds on the shots of a Spike 3 game's modes
LEFT_OUT = {
    "shots": "sounds on the shots of the game's modes",
}
TURNS_NO_LOOKUP = "Sounds in turn are not offered on %s: the app has not found where its game looks its sounds up."


class Spike3MusicError(ValueError):
    """The project's music modes cannot go on this card; the message says why."""


def is_spike3(prof):
    # parity: dispatch, Spike 3 has its own music-mode rules
    return prof is not None and getattr(prof, "arch", "arm") == "a64"


def other_refusal(prof, what):
    """Why *what* (:data:`LEFT_OUT`'s words) is not offered on Spike 3 title *prof*, or ``""`` on a Spike 2 one."""
    if not is_spike3(prof):  # parity: gap, not ported yet: sounds on the shots of a Spike 3 game's modes
        return ""
    return "%s %s not offered on %s yet: the app cannot tell when one of its modes runs." % (
        what[0].upper() + what[1:], "is" if what.startswith("the ") else "are", getattr(prof, "label", "this game"))


def title_refusal(prof, turns=False):
    """Why a Spike 3 title takes no music modes (*turns*: sounds in turn, Spike 2's only), or ``""``."""
    label = getattr(prof, "label", "this game")
    if turns:                                           # PAD-2145: the record lookup is all they need
        from . import mode_project as MP
        try:
            port = MP.read_port(MP.port_path(prof))
        except OSError:
            return TURNS_NO_LOOKUP % label
        return "" if "sound_lookup" in port["site"] else TURNS_NO_LOOKUP % label
    key = SMo.title_key(prof)
    if key in NO_ROW:
        return NO_ROW_WORDS % label
    if key not in PROVEN:
        return NOT_PROVEN % label
    from . import mode_project as MP
    try:
        port = MP.read_port(MP.port_path(prof))
    except OSError:
        return NOT_PROVEN % label
    if "sound_lookup" not in port["site"]:
        return NOT_PROVEN % label
    return ""


def wanted(project, real_card=True):
    """``(modes, prof)``: the project's music modes a Spike 3 build carries, or ``(None, None)``
    with no mode file. *modes* keeps the music modes only (the rest of the pane is said left out
    by :func:`left_out_lines`)."""
    modes = SMo.load(project)
    from . import service_menu as SvM                   # PAD-1393 round 2: unticked on the Service menu tab
    off = SvM.off_keys(project)
    if "music_mode" in off:
        modes.slots, modes.levels, modes.mode_turns = {}, {}, {}
    from . import audio_profiles as APr                 # PAD-1908: and the audio profiles, when ticked
    if "audio_profile" in off:
        modes.music_n = modes.count
    else:
        from ...core import staged_changes
        try:
            staged = staged_changes.load(project)
        except Exception:                               # noqa: BLE001 - an unreadable sidecar: no profiles
            staged = {}
        APr.expand(modes, staged if isinstance(staged, dict) else {}, project)
    if not (modes.swaps or modes.turns or modes.mode_turns or modes.attract):   # PAD-2145: or turns / attract alone
        return None, None
    if not SMo.enabled():
        return None, None
    prof = SMo.project_title(project, probe=True)
    return modes, prof


def left_out_lines(project):
    """The log's sentences for what the project's sound pane asked that a Spike 3 card leaves out (PAD-2145: the
    sounds on the shots of the game's modes; the jukebox's own refusal, every Spike 3 title having no song modes)."""
    modes = SMo.load(project)
    from . import jukebox as JB
    out = []
    if modes.shots:
        prof = SMo.project_title(project, probe=True)
        why = SMo.shot_refusal(prof) if prof is not None else SMo.NO_TITLE_SHOTS
        out.append("Sounds on shots: %d sound(s) on the shots of the game's modes are left out of this build: %s."
                   % (len(modes.shots), why.rstrip(".")))
    try:
        if JB.load(project).any:
            prof = JB.project_title(project, probe=True)
            why = JB.title_refusal(prof)
            if why:
                out.append("Jukebox: left out of this build: %s." % why.rstrip("."))
    except Exception:                                   # noqa: BLE001 - no jukebox record: nothing asked
        pass
    return out


def menu_program(game_raw, modes, extra=(), placed=None):
    """``(setting, program bytes)``: *game_raw* (the card's 64-bit program) with MUSIC MODE on its
    Audio Content page, values 1..``modes.count`` named by the modes. Raises
    :class:`Spike3MusicError` when the program cannot take it. PAD-1325: *extra* are the card's
    other rows of ours (:func:`.spike3_menu.rows_wanted`: EDITION), grown in the same pass, because
    this copy is the program the modes' hook runs (one that lacks a row the card's own program has
    would leave EDITION out of the running game). One of them refused never stops MUSIC MODE.
    *placed*: a list given every row that went in (PAD-1909: the loudness rows' live values)."""
    from . import menu_settings as MS
    from . import spike3_menu
    try:
        grown, settings, refused = spike3_menu.grow(
            game_raw, [(MS.MUSIC_MODE, modes.count, modes.menu_names())] + list(extra))
    except MS.MenuSettingError as e:
        raise Spike3MusicError("MUSIC MODE cannot be added to this game's operator menu: %s" % e) from None
    except ValueError as e:
        raise Spike3MusicError("this game's settings could not be read (%s)" % e) from None
    if placed is not None:
        placed.extend(settings)
    setting = next((s for s in settings if s.key == MS.MUSIC_MODE), None)
    if setting is None:
        raise Spike3MusicError("MUSIC MODE cannot be added to this game's operator menu: %s"
                               % refused.get(MS.MUSIC_MODE, "unknown"))
    return setting, grown


def gain_rows(project, modes):
    """PAD-1909: the MODE m LOUDNESS rows the Service menu tab ticks for *modes* (``[(key, values, names, opts)]``,
    for :func:`.spike3_menu.grow`), each starting at the value picked there."""
    from . import menu_settings as MS
    from . import music_gain as MG
    names = list(modes.menu_names())
    return [(MS.gain_key(m), MS.GAIN_VALUES, (),
             {"signed": True, "default": db + MG.ZERO,
              "help_text": MG.help_line(m, names[m - 1] if m - 1 < len(names) else "")})
            for m, db in MG.rows(project, modes.count)]


def _peak(wav):
    """*wav*'s (16-bit PCM) highest sample, 0..32768 (0 when it cannot be read)."""
    import wave
    import numpy as np
    try:
        with wave.open(wav, "rb") as r:
            if r.getsampwidth() != 2:
                return 0
            a = np.frombuffer(r.readframes(r.getnframes()), "<i2")
    except (OSError, EOFError, wave.Error):
        return 0
    return int(np.abs(a.astype(np.int32)).max()) if a.size else 0


#: where a Spike 3 mode file's peaks may reach once given its room (engine._MATCH_CEILING's)
ROOM_CEILING = 0.97


def room_of(wav, db, default):
    """PAD-1909: the room (1/3 dB steps, :func:`.music_gain.room_steps`) *wav* has once moved by *db* (its own boost
    and its row's default *default*): how much louder its peaks go before they would clip."""
    import math
    from . import music_gain as MG
    pk = _peak(wav) * 10 ** (float(db) / 20.0)
    if pk <= 0 or pk >= 32768 * ROOM_CEILING:
        return 0
    return MG.room_steps(20 * math.log10(32768 * ROOM_CEILING / pk), db, default)


def menu_rows(game_raw, modes, extra=(), placed=None):
    """PAD-1908: ``(MUSIC MODE's setting or None, AUDIO PROFILE's or None, program bytes)``: :func:`menu_program`
    for a project with audio profiles - MUSIC MODE when it has music modes, AUDIO PROFILE beside it. Raises
    :class:`Spike3MusicError` when neither can go on. *placed*: as :func:`menu_program`'s (PAD-1909)."""
    from . import menu_settings as MS
    from . import spike3_menu
    rows = [(MS.MUSIC_MODE, modes.count, modes.menu_names())] if modes.count else []
    rows.append((MS.AUDIO_PROFILE, modes.profile_n, list(modes.profile_names)))
    try:
        grown, settings, refused = spike3_menu.grow(game_raw, rows + list(extra))
    except MS.MenuSettingError as e:
        raise Spike3MusicError("MUSIC MODE and AUDIO PROFILE cannot be added to this game's operator menu: %s"
                               % e) from None
    except ValueError as e:
        raise Spike3MusicError("this game's settings could not be read (%s)" % e) from None
    if placed is not None:
        placed.extend(settings)
    got = {s.key: s for s in settings}
    music, prof = got.get(MS.MUSIC_MODE), got.get(MS.AUDIO_PROFILE)
    if modes.count and music is None:
        raise Spike3MusicError("MUSIC MODE cannot be added to this game's operator menu: %s"
                               % refused.get(MS.MUSIC_MODE, "unknown"))
    if prof is None and not modes.count:
        raise Spike3MusicError("AUDIO PROFILE cannot be added to this game's operator menu: %s"
                               % refused.get(MS.AUDIO_PROFILE, "unknown"))
    return music, prof, grown


def _gain(wav, db):
    """*wav* (16-bit PCM) moved by *db* decibels, as a copy beside it, kept while it is there."""
    import wave
    import numpy as np
    out = "%s.db%+.1f.wav" % (os.path.splitext(wav)[0], float(db))
    if os.path.isfile(out) and os.path.getsize(out) > 44:
        return out
    with wave.open(wav, "rb") as r:
        params = r.getparams()
        a = np.frombuffer(r.readframes(r.getnframes()), "<i2").astype(np.float64)
    if params.sampwidth != 2:
        return wav
    a = np.clip(np.round(a * 10 ** (float(db) / 20.0)), -32768, 32767).astype("<i2")
    tmp = out + ".part"
    with wave.open(tmp, "wb") as w:
        w.setparams(params)
        w.writeframes(a.tobytes())
    os.replace(tmp, out)
    return out


def records(project, modes, img, log=None, taken=(), first_idx=None, bank=None, like=None, gains=None, room=False):
    """``(mswaps, news, used)`` for *modes*' files over the container view *img*
    (:class:`.spike3_sound.ImageSound`): *mswaps* ``[(mode, slot key, record key)]``, *news* the
    :class:`.spike3_write.NewRecord` s to append (after *first_idx*, default the container's
    count), *used* the record lines' entries (:func:`.sound_modes.card_record`). *taken*: record
    keys other new records of the build already have. PAD-1358: *bank* NN when *img* is the music
    bank ``image-scNN.bin`` and the slots are its songs (``music_catNN_NNNN``); *like* the records
    of every bank, whose params say which bits a new key may vary (the bank's number stays). PAD-1909: *gains*
    ``{mode: dB}`` each loudness row's default, built into its mode's files; *room*: each such file built louder still
    by its room (``used``'s ``room``), which the runtime takes back off at the default."""
    from . import spike3_write as W
    log = log or (lambda *a, **k: None)
    taken = [tuple(t) for t in taken]
    first = img.count if first_idx is None else int(first_idx)
    mswaps, news, used, made, p2s = [], [], [], {}, []
    for rel in sorted(modes.slots):
        if bank is None:
            idx = SMo.slot_idx(rel)
        else:
            b = SMo.bank_slot(rel)
            idx = b[1] if b is not None and b[0] == int(bank) else None
        for m, src in sorted(modes.slots[rel].items()):
            if idx is None:
                log("Music modes: %s is left out: %s" % (SMo.what(rel, m), SMo.NOT_SOUND), "warning")
                continue
            if idx >= img.count:
                log("Music modes: %s is left out: this card's %s has only %d sounds."
                    % (SMo.what(rel, m), "sound container" if bank is None
                       else "music bank image-sc%02d.bin" % int(bank), img.count), "warning")
                continue
            rec = img.records[idx]
            try:
                wav = SMo.convert(project, rel, m, src, log, eq=modes.eq(rel, m))   # PAD-1774
            except SMo.SoundModeError as e:
                log("Music modes: %s is left out: %s." % (SMo.what(rel, m), str(e).rstrip(".")), "warning")
                continue
            db = float(modes.level(rel, m) or 0.0)
            steps = 0
            if gains and m in gains:                    # PAD-1909: the row's default, and the file's room
                total = db + gains[m]
                steps = room_of(wav, total, gains[m]) if room else 0
                total += steps / 3.0
            else:
                total = db
            if total:
                wav = _gain(wav, total)
            k = (idx, os.path.abspath(wav))
            if k not in made:
                if bank is None:
                    flags, param = W.free_key(img.records, rec.flags_lo, rec.param, taken)
                else:
                    flags, param = W.free_key(img.records, rec.flags_lo, rec.param, taken,
                                              like=like or img.records, keep=BANK_KEEP)
                taken.append((flags, param))
                p2 = W.free_param2(img.records, ("%s|%d|%s" % (rel, m, wav)).encode(), p2s)
                p2s.append(p2)
                nr = W.NewRecord(wav, rec.channels, flags, param, p2)
                made[k] = (nr, first + len(news))
                news.append(nr)
            nr, host = made[k]
            mswaps.append((m, struct.pack("<II", rec.flags_lo, rec.param), nr.key))
            u = {"rel": rel, "slot": idx, "mode": m, "host": host, "db": db, "lines": 1, "room": steps}
            if bank is not None:                        # the record line says ``<bank>:<record>``
                u.update(bank=int(bank), bank_idx=host)
            used.append(u)
    return mswaps, news, used


def cfg_text(setting, modes, mswaps, used, only, gains=(), reqs=None, profile=None):
    """``sounds.cfg`` for a Spike 3 card: the setting, an ``mswap`` line per slot and mode, and the
    record lines an extract of the card reads the modes back from. PAD-1908: *profile* AUDIO PROFILE's
    setting (a ``profile`` line), when the card carries the audio profiles. PAD-1909: an ``mgain`` line per
    loudness row of *gains* ``[(mode, live, default dB)]`` and an ``mreq`` line per request of *reqs*
    ``{(mode, request): room}`` (:func:`mode_requests`)."""
    from . import music_gain as MG
    pline = ((profile.live, modes.profile_n, max(modes.count, 1)) if profile is not None
             and any(modes.profile_of(m) for m, _s, _o in mswaps) else None)
    text = SMo.cfg_text(setting.live if setting is not None else 0, modes.count, [], only,
                        record=SMo.card_record(modes, used), profile=pline)
    lines = text.rstrip("\n").split("\n")
    at = next((i + 1 for i, l in enumerate(lines) if l.startswith("setting\t")), len(lines))
    lines[at:at] = ["mswap\t%d\t%s\t%s" % (int(m), bytes(s).hex(), bytes(o).hex()) for m, s, o in mswaps]
    lines += MG.cfg_lines(gains).rstrip("\n").split("\n") if gains else []
    lines += ["mreq\t%d\t%d\t%d" % (m, r, n) for (m, r), n in sorted((reqs or {}).items())]
    return "\n".join(lines) + "\n"


def mode_requests(reader, game_dir, game_raw, used, rows):
    """PAD-1909: ``{(mode, request): room}`` - every game request whose sound ids start one of *used*'s files of a
    mode with a loudness row (*rows*), with the smallest room of its files of that mode: what the runtime turns
    (a Spike 3 card swaps records at the lookup, so the runtime has no sound id of ours to go by). Read off the games
    volume *reader* (headers, descriptors and directories); ``{}`` when the game's request table cannot be read."""
    from . import spike3_requests as S3R
    from .info import container_counts
    from .spike3_modes import _NodeFile
    from . import mode_write as MW

    def node(name):
        return MW.lookup(reader, "%s/%s" % (game_dir, name) if game_dir else name)
    mine = [u for u in used if u["mode"] in rows]
    if not mine:
        return {}
    img = node("image.bin")
    if img is None:
        return {}
    banks = {}
    for u in mine:
        if u.get("bank") is not None and u["bank"] not in banks:
            bn = node("image-sc%02d.bin" % u["bank"])
            if bn is not None:
                banks[u["bank"]] = _NodeFile(reader, bn)
    plays = S3R.song_plays(_NodeFile(reader, img), banks)
    lists = S3R.request_table(S3R.Program(game_raw),
                              container_counts(_NodeFile(reader, img).read(0x100))[0]) or []
    starts = {}                                         # slot key -> the sound ids that start it
    for sid, parts in plays.items():
        if parts:
            starts.setdefault(parts[0], set()).add(sid)
    out = {}
    for u in mine:
        if u.get("bank") is not None:
            key = SMo.bank_slot_key(u["bank"], u["slot"])
        elif not u.get("game", True):
            continue                                    # the system's menu sounds: no game request plays them
        else:
            key = u["slot"]
        sids = starts.get(key, ())
        for r, ids in enumerate(lists):
            if r and sids and any(i in sids for i in ids):
                k = (u["mode"], r)
                out[k] = min(out.get(k, 255), int(u.get("room") or 0))
    return out


class Spike3Music:
    """What a Spike 3 Write puts on the card for the project's music modes."""

    def __init__(self, setting, program, cfg, news, count, n_files, profile=None):
        self.setting = setting          # menu_settings.MenuSetting (None: no music modes, PAD-1908's profiles only)
        self.profile = profile          # PAD-1908: AUDIO PROFILE's, or None
        self.program = program          # the grown game program (game.pad)
        self.cfg = cfg                  # sounds.cfg's text
        self.news = news                # [spike3_write.NewRecord] for the game's image.bin
        self.count = count              # modes offered
        self.n_files = n_files          # mode files that went on
        self.gains = []                 # PAD-1909: [(mode, MenuSetting)] of the loudness rows that went in
        self.own_db = {}                # PAD-1909: {own_key: dB} MODE 1 LOUDNESS adds to mode 1's files
        self.n_reqs = 0                 # requests the runtime turns for them
        self.mswaps = []                # PAD-2145: [(mode, stock key, mode's key)]


def plan(project, modes, prof, reader, game_raw, log=None, only=False, adds=None, _room=True):
    """The :class:`Spike3Music` of *modes* for the card behind the games volume *reader* (its
    program *game_raw*), or raises :class:`Spike3MusicError` with the reason they are left out.
    *adds*: the build's other new records (``{card path: [NewRecord]}``, the modes' own sounds),
    appended before these: their keys are not taken again. *only*: the card carries no modes."""
    from . import spike3_write as W
    log = log or (lambda *a, **k: None)
    why = SMo.NO_TITLE if prof is None else title_refusal(prof)
    if why:
        raise Spike3MusicError(why)
    # each slot's own container: the image.bin whose project folder holds its idx file (the game's own, ``audio``,
    # or the system's menu sounds, ``audio_spike_menu``), or PAD-1358 the music bank image-scNN.bin beside it whose
    # song it is (``music_catNN_NNNN``: Fallout's game music is mostly in its 137 bank songs)
    dirs = W.project_sound_dirs(reader)
    conts = {(folder, stem): (cp, node) for cp, node, folder, stem in dirs}
    main_folder = dirs[0][2] if dirs else None
    if not any(stem is None for _f, stem in conts):
        raise Spike3MusicError("this card has no sound container")
    from . import spike3_menu
    rows = gain_rows(project, modes)                    # PAD-1909: after the card's other rows, theirs unmoved
    placed = []
    extra = list(spike3_menu.rows_wanted(project, game_raw)) + rows
    psetting = None
    if modes.profile_n > 1:                             # PAD-1908: AUDIO PROFILE beside MUSIC MODE
        setting, psetting, program = (menu_rows(game_raw, modes, extra, placed) if rows
                                      else menu_rows(game_raw, modes, extra))
        if psetting is None:
            log("Audio profiles: AUDIO PROFILE could not be added to the operator menu, so this card carries "
                "profile 1 only.", "warning")
            modes = dataclasses.replace(modes, slots={r: {m: f for m, f in by.items() if not modes.profile_of(m)}
                                                      for r, by in modes.slots.items()})
            modes.slots = {r: by for r, by in modes.slots.items() if by}
    else:
        setting, program = (menu_program(game_raw, modes, extra, placed) if rows
                            else menu_program(game_raw, modes, extra))
    from . import menu_settings as MS
    from . import music_gain as MG
    keys = {MS.gain_key(m): m for m, _db in MG.rows(project, modes.count)}
    gset = sorted((keys[s.key], s) for s in placed if s.key in keys)
    for key, m in sorted(keys.items(), key=lambda kv: kv[1]):
        if not any(s.key == key for s in placed):
            log("Music modes: MODE %d LOUDNESS is not in the operator menu: the game's menu has no room for it." % m,
                "warning")
    gains = {m: db for m, db in MG.rows(project, modes.count) if any(gm == m for gm, _s in gset)}
    room = _room and bool(gains) and voices_turn(prof, game_raw)
    groups = {}
    for rel in modes.slots:
        folder = rel.rsplit("/", 1)[0] if "/" in rel else ""
        b = SMo.bank_slot(rel) if SMo.slot_idx(rel) is None else None
        groups.setdefault((folder, None if b is None else "music_cat%02d" % b[0]), []).append(rel)
    likes = {}

    def bank_like(folder):
        """Every music bank's records of *folder*: the bits their keys vary."""
        if folder not in likes:
            likes[folder] = [r for (f, stem), (_cp, nd) in conts.items() if f == folder and stem
                             for r in W.read_container(reader, nd)[1].records]
        return likes[folder]

    mswaps, news, used = [], {}, []
    for (folder, stem), rels in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        sub = dataclasses.replace(modes, slots={r: modes.slots[r] for r in rels})
        if (folder, stem) not in conts:
            where = ("music bank image-sc%s.bin" % stem[len("music_cat"):]) if stem else (folder or "it")
            for rel in rels:
                log("Music modes: %s is left out: this card has no sound container for %s."
                    % (SMo.what(rel, 2), where), "warning")
            continue
        card_path, node = conts[(folder, stem)]
        _hdr, img = W.read_container(reader, node)
        before = list((adds or {}).get(card_path) or ())
        bank = int(stem[len("music_cat"):]) if stem else None
        ms, nw, us = records(project, sub, img, log, taken=[(r.flags_lo, r.param) for r in before],
                             first_idx=img.count + len(before), bank=bank,
                             like=bank_like(folder) if stem else None, gains=gains, room=room)
        mswaps += ms
        for u in us:                                    # PAD-1909: the game's own sounds or a bank's, not the menu's
            u["game"] = bool(stem) or folder == main_folder
        used += us
        if nw:
            news[card_path] = nw
    if not mswaps:
        raise Spike3MusicError("none of the modes' files could be made into its sound")
    reqs = {}
    own, own_db = own_entries(project, modes, used, gains, room), {}
    if gains:
        try:
            game_dir = next((os.path.dirname(cp) for cp, _n, _f, stem in W.project_sound_dirs(reader) if stem is None),
                            "")
            reqs = mode_requests(reader, game_dir, game_raw, used + own, gains)
        except Exception as e:                          # noqa: BLE001 - the rows stay, unable to turn anything; said
            log("Music modes: the game's sound tables could not be read (%s): the loudness rows are in the menu but "
                "change nothing." % e, "warning")
        if not reqs:
            for u in used:                              # nothing turns the room back off: build without it
                u["room"] = 0
            if room:
                return plan(project, modes, prof, reader, game_raw, log, only, adds, _room=False)
        if any(k[0] == 1 for k in reqs):                # mode 1's files: built at the row's default and room
            own_db = {own_key(u): gains[1] + u["room"] / 3.0 for u in own}
            log("Music modes: MODE 1 LOUDNESS turns %d of mode 1's replacement file(s) up or down." % len(own_db),
                "info")
        elif 1 in gains:
            log("Music modes: MODE 1 LOUDNESS is in the operator menu, but mode 1 has no replacement files on the slots "
                "the other modes change, so it changes nothing." if not own else
                "Music modes: MODE 1 LOUDNESS is in the operator menu, but no game request plays mode 1's files, so "
                "it changes nothing.", "warning")
    gl = [(m, s.live, gains[m]) for m, s in gset if m in gains]
    cfg = cfg_text(setting, modes, mswaps, used, only, gl, reqs, profile=psetting)
    out = Spike3Music(setting, program, cfg, news, modes.count, len(mswaps),
                      profile=psetting if "\nprofile\t" in cfg else None)
    out.gains, out.n_reqs, out.own_db = gset, len(reqs), own_db
    out.mswaps = mswaps                                 # PAD-2145: a mode's own files in turn key on them
    for m, s in gset:
        log("Music modes: MODE %d LOUDNESS is in the operator menu: it turns that mode's music up or down, "
            "-12 to +12 dB, starting at %+d." % (m, gains[m]), "info")
    n_room = sum(1 for u in used if u.get("room"))
    if gains and reqs:
        log("Music modes: %d of %d file(s) with a loudness row can be turned up past their row's starting level%s."
            % (n_room, sum(1 for u in used if u["mode"] in gains),
               "" if not n_room else ", by up to %.1f dB" % (max(u["room"] for u in used) / 3.0)), "info")
    return out


def own_key(u):
    """PAD-1909: ``(project folder, stem, record)`` of mode 1's file *u* (:func:`own_entries`), as
    :func:`.spike3_write.plan_sounds` finds its container: *stem* None for the game's ``image.bin``, ``music_catNN``
    for bank NN."""
    stem = None if u.get("bank") is None else "music_cat%02d" % int(u["bank"])
    return posixpath.dirname(u["rel"]), stem, int(u["slot"])


def own_entries(project, modes, used, gains, room):
    """PAD-1909: MODE 1 LOUDNESS's files (``[used entry]``, under mode 1 with their room): the Audio tab's own
    replacement on each slot another mode gives a file to (*used*), when *gains* has the row. A slot whose file is
    still the game's own (no snapshot of the original, or the same bytes) has none: the row leaves it as it is."""
    import filecmp
    from ...core import staged_originals
    if not gains or 1 not in gains:
        return []
    out, seen = [], set()
    for u in used:
        rel = u["rel"]
        if rel in seen or not 2 <= int(u["mode"]) <= SMo.MAX_MODES:
            continue
        seen.add(rel)
        cur = os.path.join(project, *rel.split("/"))
        orig = staged_originals.snapshot_path(project, rel)
        try:
            if not orig or not os.path.isfile(cur) or filecmp.cmp(orig, cur, shallow=False):
                continue
        except OSError:
            continue
        steps = room_of(cur, gains[1], gains[1]) if room else 0
        out.append(dict(u, mode=1, room=steps, wav=cur))
    return out


def voices_turn(prof, game_raw):
    """PAD-1909: whether this card's port tells the runtime where a channel's voices and their volumes are (without
    them a file's room could not be taken back off)."""
    try:
        from .engine import _port_moves_voices
        return bool(_port_moves_voices(prof, game_raw))
    except Exception:                                   # noqa: BLE001 - no port read: no room
        return False
