"""PAD-2078: the split flipper battle on the card - the project's battle (:mod:`.split_battle`) built into a code mode.

The battle's machine half is one C file, ``tools/spike2_emu/modes/sdk/battle_mode.c``. When the battle is ticked on
the Play options page, :func:`refresh` writes it as the project's code mode ``modes/kaiju_battle/`` (GENERATED, every
file, made again whenever what it is made from changes; taken away again when the battle is unticked):

    kaiju_battle.c               the battle's settings (``BATTLE_CFG``, :func:`.split_battle.cfg_text`) and battle_mode.c
    assets.json                  its music: the first slot with a file is the mode's own bed, each other a bed by the
                                 slot's name (the mode switches beds as the fight goes on)
    music_<slot>.wav             those files, copied from the project's ``battle`` folder
    machine/kaiju_battle.padgfx  its pictures: each fighter's portrait (the owner's picture, or a panel drawn here in
                                 the fighter's colour with its name), each place's picture, and a font for its words
    battle.json                  what it was made from: nothing is written again while that is the same

From there it is a code mode like any other: Write, Try it and the Modes tab's routes compile it into the card's
mode.so, put its music on beds and its picture set beside mode.so (:func:`.video_mode_build.set_files` reads the
same ``machine`` folder).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil

from . import code_modes as CM
from . import mode_project as MP
from . import battle_end as BE
from . import split_battle as SB

SLUG = "kaiju_battle"
MARK = "battle.json"
GEN_DIR = "machine"                 # video_mode_build.GEN_DIR: set_files takes the set from there
PORTRAIT = (280, 340)
PLACE = (680, 384)
FONT_PX = 48
#: PAD-2078 round 16: each part's font is baked again this small (as "<part>_s"): words under 30 px drawn from the
#: 48 px bake were shrunk to a third and heavy faces filled in; battle_mode.c draws them from this one
FONT_SMALL_PX = 20
SPRITE_BOX = (600, 380)             # a fighter's animation frames fit in this (the fight screen scales them by the
                                    # fighter size, PAD-2078 round 10: 600 x 760 frames ran Try it past its start time)
SPRITE_FRAMES = 24                  # at most this many frames of one animation (more are thinned, the speed kept)
SPRITE_CLIP_S = 3.0                 # a video clip: its first seconds
SPRITE_BUDGET_PX = 16_000_000       # all the animation frames together (RGBA: 64 MB); over it they are all shrunk
                                    # (and further when the whole set would pass the runtime's 96 MB: set_fits)
FONT_NAME = "battle"


def source_file():
    """battle_mode.c, in the SDK the app ships."""
    from . import mode_runtime as MR
    return os.path.join(MR.sdk_dir(), "battle_mode.c")


def folder(project):
    return MP.mode_folder(project, SLUG)


def is_ours(project):
    """True when ``modes/kaiju_battle`` is the battle's generated folder (it carries :data:`MARK`)."""
    return bool(project) and os.path.isfile(os.path.join(folder(project), MARK))


def row_wanted(project):
    """PAD-2078 round 6: whether the card gets BATTLE AUTO QUIT: the battle is ticked and the card's game has one."""
    try:
        return bool(project) and SB.is_on(project) and bool(game_and_port(project)[0])
    except Exception:                                       # noqa: BLE001 - no card: no row
        return False


def idle_row_secs(project):
    """PAD-2078 round 6: where BATTLE AUTO QUIT starts: the owner's idle seconds."""
    return SB.idle_of(project)


def game_and_port(project):
    """(the card's game folder, its port's text) when the game has a battle preset, else ("", "")."""
    from . import coop_play as CP
    try:
        prof = CP.project_title(project)
    except Exception:                                       # noqa: BLE001 - no card: no battle
        return "", ""
    game = getattr(prof, "game_dir", "") or ""
    if not prof or not SB.offered(game):
        return "", ""
    path = MP.port_path(prof)
    text = ""
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            text = f.read()
    return game, text


def shot_masks(port_text):
    """``{shot name: mask}``, the shots a battle player can have (:func:`.split_battle.port_shots`: the port's
    ``shot`` lines, else its playfield switches)."""
    return dict(SB.port_shots(port_text))


def music_plan(project, cfg):
    """``[(key, bed name, source path)]`` for the music with a WAV that is there, music mode 1's slots first and then
    PAD-2078 round 6's other music modes' (key ``<slot>@<mode>``, bed ``<slot>_m<mode>``): the first is the mode's own
    bed (``music``), each other a bed named after its key."""
    out = []
    played = SB.music_slots_of(cfg) if "n_rounds" in cfg else SB.MUSIC_SLOTS      # round 23: a round not played: no bed
    for key in SB.MUSIC_KEYS:
        if key.split("@")[0] not in played:
            continue
        src = SB.asset_path(project, (cfg.get("music") or {}).get(key, ""))
        if src and src.lower().endswith(".wav"):
            out.append((key, "music" if not out else key.replace("@", "_m"), src))
    return out


#: the most intro videos that bring their sound: every fighter's (a code mode carries at most code_modes.MAX_CALLS calls)
INTRO_SOUNDS_MAX = 2 * SB.MAX_FIGHTERS


def intro_plan(project, cfg):
    """``[(side, index, cue, source path)]`` for the fighters whose intro video file is there."""
    out = []
    for k, side in enumerate(cfg["fighters"]):
        for i, f in enumerate(side):
            src = SB.asset_path(project, f.get("intro", ""))
            if src and os.path.isfile(src) and os.path.splitext(src)[1].lower() in SB.VIDEO_EXTS:
                out.append((k, i, SB.intro_cue(k, i), src))
    return out


def intro_files(out, intros, say):
    """Copy each intro video into the mode folder as its clip and cut its sound (the first
    :data:`INTRO_SOUNDS_MAX`, up to :data:`.split_battle.INTRO_MAX_S` each) to a call of the same cue. Returns
    ``(clips, calls)`` for ``assets.json``. A video without sound, or a sound that cannot be cut, plays silent."""
    from . import film_cut
    clips, calls = {}, {}
    for name in os.listdir(out):                            # the intros of an earlier build
        if name.startswith("intro_f"):
            os.remove(os.path.join(out, name))
    for n, (k, i, cue, src) in enumerate(intros):
        dst = "intro_%s%s" % (cue, os.path.splitext(src)[1].lower())
        shutil.copyfile(src, os.path.join(out, dst))
        clips[cue] = dst
        if n >= INTRO_SOUNDS_MAX:
            say("Split Flipper Battle: player %d's fighter %d's intro video plays silent: only %d intros bring "
                "their sound." % (k + 1, i + 1, INTRO_SOUNDS_MAX))
            continue
        wav = "intro_%s.wav" % cue
        try:
            film_cut.cut_sound(src, 0, SB.INTRO_MAX_S, os.path.join(out, wav))
            calls[cue] = {"wav": wav, "duck": False}             # round 10: the music stays up under it
        except Exception as e:                              # noqa: BLE001 - no sound track, or no ffmpeg: silent
            say("Split Flipper Battle: player %d's fighter %d's intro video plays silent: %s" % (k + 1, i + 1, e))
    return clips, calls


#: round 16: every call the battle's code mode carries - the intro videos' sounds, then the fighters' special move
#: sounds, their victory sounds and (round 17) their pick sounds (code_modes.MAX_CALLS)
CALLS_MAX = CM.MAX_CALLS
_SOUND_KINDS = (("sound_special", "special", "s", "special move"), ("sound_win", "win", "w", "victory"),
                ("sound_pick", "pick", "p", "pick"))                # round 17: when picked on the select screen


def sound_plan(project, cfg):
    """Round 16: ``[(side, index, "special"|"win", cue, source path)]`` for the fighters whose own sound file is
    there, the special moves first. Two fighters with the same file share its cue."""
    out = []
    for key, which, letter, _what in _SOUND_KINDS:
        for k, side in enumerate(cfg["fighters"]):
            for i, f in enumerate(side):
                src = SB.asset_path(project, f.get(key, ""))
                if src and os.path.isfile(src) and src.lower().endswith(".wav"):
                    out.append((k, i, which, "%s%d_%d" % (letter, k + 1, i + 1), src))
    return out


def ally_sound_plan(project, cfg):
    """Round 18: ``[(side, index, "ally", cue, source path)]`` for the allies whose own sound file is there (none with
    the allies off), after the fighters' sounds in the call pool."""
    if not cfg.get("allies_on"):
        return []
    out = []
    for k, side in enumerate(cfg.get("allies") or ()):
        for i, a in enumerate(side):
            src = SB.asset_path(project, a.get("sound", ""))
            if src and os.path.isfile(src) and src.lower().endswith(".wav"):
                out.append((k, i, "ally", SB.ally_cue(k, i), src))
    return out


def sound_files(out, sounds, room, say):
    """Copy the fighters' sounds into the mode folder as calls, at most *room* of them (what the intro videos left
    of :data:`CALLS_MAX`). Returns ``(calls, lines)``: the calls for ``assets.json`` and the ``(side, index, which,
    cue)`` for :func:`.split_battle.cfg_text`. A sound past the room plays nothing, and the log says so."""
    for name in os.listdir(out):                            # the sounds of an earlier build
        if name.startswith("snd_") and name.endswith(".wav"):
            os.remove(os.path.join(out, name))
    calls, lines, by_src = {}, [], {}
    for k, i, which, cue, src in sounds:
        with open(src, "rb") as f:                          # the same sound picked for several fighters is kept
            key = hashlib.sha1(f.read()).hexdigest()        # once per fighter, but plays from one call
        if key not in by_src:
            if len(calls) >= room:
                what = dict((w, t) for _k, w, _l, t in _SOUND_KINDS).get(which)
                say("Split Flipper Battle: player %d's %s sound is left out: the battle carries %d sounds in all, "
                    "the intro videos' first." % (k + 1, "fighter %d's %s" % (i + 1, what) if what else
                                                  "ally %d's" % (i + 1), CALLS_MAX))
                continue
            wav = "snd_%s.wav" % cue
            shutil.copyfile(src, os.path.join(out, wav))
            calls[cue] = {"wav": wav, "duck": False}        # the music stays up under it, as under the intros
            by_src[key] = cue
        lines.append((k, i, which, by_src[key]))
    return calls, lines


def _stamp(path):
    try:
        st = os.stat(path)
        return [os.path.basename(path), st.st_size, int(st.st_mtime)]
    except OSError:
        return None


def _hex(rgb):
    s = str(rgb or "").lstrip("#")
    try:
        return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return (200, 200, 200)


def _font(size, first="", name=FONT_NAME):
    """(the face's file, a set font of it at *size* named *name*): *first* when it loads, else the standard face."""
    from . import gfx_set
    from . import video_mode_build as VMB
    firsts = [first] if first and os.path.isfile(first) else []
    for path in firsts + [p for p in VMB.PROMPT_FACES if os.path.isfile(p)] + [None]:
        try:
            return path, gfx_set.ttf_font(path, size, name=name)
        except Exception:                                   # noqa: BLE001 - a face that does not load: the next
            continue
    return None, None


def font_files(project, cfg):
    """PAD-2078 round 15: {part: the font file the owner chose for it, "" for the standard face} (split_battle
    FONT_PARTS: "title", "name", "text"; the set's fonts are named after them, battle_mode.c finds them so)."""
    fonts = SB.clean_fonts((cfg or {}).get("fonts"))
    return {part: SB.font_file(project, fonts[part]) for part, _label in SB.FONT_PARTS}


def name_face(project, cfg):
    """The file of the face the fighters' names are drawn in (drawn cards and previews), or None."""
    return _font(FONT_PX, font_files(project, cfg)["name"])[0]


def _cover(im, size):
    """*im* scaled to fill *size* and cut to it (the middle kept)."""
    from PIL import Image
    w, h = size
    im = im.convert("RGBA")
    k = max(w / im.width, h / im.height)
    im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
    x, y = (im.width - w) // 2, (im.height - h) // 2
    return im.crop((x, y, x + w, y + h))


def framed(im, size, frame=None):
    """Round 10 (DoomWalrus666: "portraits are badly framed"): *im* cut to *size* as the owner framed it - *frame*
    ``{"zoom": %, "x": %, "y": %}``, the zoom past filling *size* and the picture's point at the middle (the
    default: filled, the middle kept, as :func:`_cover`)."""
    from PIL import Image
    fr = SB.clean_frame(frame)
    w, h = size
    im = im.convert("RGBA")
    k = max(w / im.width, h / im.height) * fr["zoom"] / 100.0
    cw, ch = min(im.width, w / k), min(im.height, h / k)
    cx = min(max(im.width * fr["x"] / 100.0, cw / 2), im.width - cw / 2)
    cy = min(max(im.height * fr["y"] / 100.0, ch / 2), im.height - ch / 2)
    box = (cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2)
    return im.resize((w, h), Image.LANCZOS, box=box)


def placeholder(fighter, face):
    """A portrait for a fighter with no picture: a panel in its colour, its name on it. PAD-2169: not its ability -
    the battle writes that on the card itself (``drawn`` lines of battle.cfg), and only while the operator's BATTLE
    ABILITIES row is On."""
    from PIL import Image, ImageDraw, ImageFont
    w, h = PORTRAIT
    r, g, b = _hex(fighter.get("color"))
    im = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    d = ImageDraw.Draw(im)
    for y in range(h):                                      # the colour, darker toward the bottom
        k = 1.0 - 0.65 * y / h
        d.line([(0, y), (w, y)], fill=(int(r * k), int(g * k), int(b * k), 255))
    d.rectangle([0, 0, w - 1, h - 1], outline=(255, 255, 255, 255), width=4)

    def face_at(px):
        try:
            return ImageFont.truetype(face, px) if face else ImageFont.load_default(px)
        except Exception:                                   # noqa: BLE001
            return ImageFont.load_default()
    name = str(fighter.get("name") or "")
    px = 44
    f = face_at(px)
    while px > 18 and d.textlength(name, font=f) > w - 24:
        px -= 2
        f = face_at(px)
    d.text((w / 2, h * 0.42), name, font=f, fill=(255, 255, 255, 255), anchor="mm")
    sub = str(fighter.get("sub") or "")
    if sub:                                                 # on one line, or two at the spaces, never cut
        for px in (22, 20, 18, 16):
            fs = face_at(px)
            lines, cur = [], ""
            for word in sub.split():
                if cur and d.textlength(cur + " " + word, font=fs) > w - 24:
                    lines.append(cur)
                    cur = word
                else:
                    cur = (cur + " " + word).strip()
            lines.append(cur)
            if len(lines) <= 2 and all(d.textlength(x, font=fs) <= w - 24 for x in lines):
                break
        for k, line in enumerate(lines[:2]):
            d.text((w / 2, h * 0.42 + 36 + k * (px + 4)), line, font=fs, fill=(235, 235, 235, 255), anchor="mm")
    return im


def place_placeholder(place, index):
    """A backdrop for a place with no picture: a city skyline at night under a sky of the place's own tint, with a
    mountain for a mountain, the sea for an island."""
    import random
    from PIL import Image, ImageDraw
    w, h = PLACE
    name = str(place.get("name") or "").upper()
    rnd = random.Random(2078 + index * 7919 + sum(map(ord, name)))
    skies = [((18, 22, 60), (120, 50, 90)), ((10, 30, 55), (40, 110, 140)), ((30, 12, 40), (170, 70, 40)),
             ((8, 8, 30), (60, 60, 120)), ((20, 40, 30), (110, 130, 60)), ((25, 15, 50), (150, 90, 140))]
    top, low = skies[index % len(skies)]
    im = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    d = ImageDraw.Draw(im)
    for y in range(h):
        k = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(top[c] + (low[c] - top[c]) * k) for c in range(3)) + (255,))
    for _ in range(60):                                     # stars
        x, y = rnd.randrange(w), rnd.randrange(h // 2)
        d.point((x, y), fill=(255, 255, 255, rnd.randrange(90, 255)))
    d.ellipse([w - 120, 30, w - 70, 80], fill=(250, 240, 210, 255))   # the moon
    ground = h - 40
    if "FUJI" in name or "MOUNT" in name:                   # a snow-capped cone behind the town
        d.polygon([(w * 0.12, ground), (w * 0.5, h * 0.18), (w * 0.88, ground)], fill=(60, 70, 110, 255))
        d.polygon([(w * 0.41, h * 0.32), (w * 0.5, h * 0.18), (w * 0.59, h * 0.32), (w * 0.53, h * 0.30),
                   (w * 0.5, h * 0.34), (w * 0.46, h * 0.30)], fill=(240, 245, 255, 255))
    if "ISLAND" in name:                                    # the sea, a smoking volcano, no tall town
        d.rectangle([0, ground - 30, w, h], fill=(20, 50, 90, 255))
        d.polygon([(w * 0.25, ground - 30), (w * 0.45, h * 0.35), (w * 0.55, h * 0.35), (w * 0.75, ground - 30)],
                  fill=(50, 45, 40, 255))
        for k in range(5):
            r = 14 + k * 6
            cx, cy = w * 0.5 + k * 9, h * 0.32 - k * 22
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(90, 90, 95, 200))
        tall = 0.35
    else:
        tall = 1.0
    for layer, (shade, lit) in enumerate((((40, 40, 70), 0.10), ((22, 22, 40), 0.35))):
        x = -rnd.randrange(30)
        while x < w:
            bw = rnd.randrange(34, 80)
            bh = int(rnd.randrange(60, 170 if layer else 210) * tall)
            d.rectangle([x, ground - bh, x + bw - 3, h], fill=shade + (255,))
            for wy in range(ground - bh + 8, ground - 6, 14):
                for wx in range(x + 6, x + bw - 10, 12):
                    if rnd.random() < lit:
                        d.rectangle([wx, wy, wx + 5, wy + 7], fill=(255, 215, 120, 255))
            x += bw + rnd.randrange(0, 12)
    d.rectangle([0, ground, w, h], fill=(14, 14, 22, 255))
    return im


def _fit(frames, box):
    """*frames* (one size) scaled to fit *box*, the aspect kept."""
    from PIL import Image
    fw, fh = frames[0].size
    k = min(box[0] / fw, box[1] / fh)
    size = (max(1, round(fw * k)), max(1, round(fh * k)))
    return frames if size == (fw, fh) else [f.resize(size, Image.LANCZOS) for f in frames]


def sprite_frames(path, fps=0, flip=False):
    """``(frames, fps)`` of one animation file: its frames trimmed to what they show, fitted to :data:`SPRITE_BOX`,
    thinned to :data:`SPRITE_FRAMES` (the speed kept), mirrored when *flip*. *fps* 0: the file's own speed. Raises
    the importer's ``ArtError`` (or OSError) for a file it cannot read."""
    from PIL import ImageOps
    from ...core.video_mode import art as A
    kind = A.guess_kind(path)
    sp = A.import_art("video", path, length=SPRITE_CLIP_S) if kind == "video" else A.import_art(
        "gif" if kind == "gif" else "picture", path)
    frames = [f.convert("RGBA") for f in sp.frames]
    if not frames:
        raise A.ArtError("%s has no frames." % os.path.basename(path))
    x, y, bw, bh = A.content_box(frames)
    frames = [f.crop((x, y, x + bw, y + bh)) for f in frames]
    speed = float(fps or sp.fps or A.DEFAULT_FPS)
    if len(frames) > SPRITE_FRAMES:
        step = len(frames) / float(SPRITE_FRAMES)
        speed = speed / step
        frames = [frames[int(k * step)] for k in range(SPRITE_FRAMES)]
    frames = _fit(frames, SPRITE_BOX)
    if flip:
        frames = [ImageOps.mirror(f) for f in frames]
    return frames, max(1.0, min(60.0, speed))


def _sheet(frames):
    """``(sheet, frames)``: the frames on one sheet no side of which passes the set's limit (shrunk till it fits)."""
    from . import gfx_set
    while True:
        fw, fh = frames[0].size
        cols = max(1, min(len(frames), gfx_set.MAX_SIDE // fw))
        rows = -(-len(frames) // cols)
        if rows * fh <= gfx_set.MAX_SIDE and cols * fw <= gfx_set.MAX_SIDE:
            break
        frames = _fit(frames, (int(fw * 0.85), int(fh * 0.85)))
    from PIL import Image
    sheet = Image.new("RGBA", (cols * fw, rows * fh), (0, 0, 0, 0))
    for i, f in enumerate(frames):
        sheet.paste(f, ((i % cols) * fw, (i // cols) * fh))
    return sheet, cols, frames


def sprite_sheets(project, cfg, log=None, budget_px=SPRITE_BUDGET_PX):
    """``(pictures, anims, ally anims)``: each fighter's (and ally's) own animations as sheets for the set
    (``[(name, PIL)]``) and the ``anim`` / ``aanim`` lines of battle.cfg (:func:`.split_battle.cfg_text`). A file that does not read is left out (the fight
    screen then moves the fighter's portrait), and said in *log*. All the frames together are shrunk to at most
    *budget_px* pixels."""
    say = log or (lambda _m: None)
    got = []
    for k, side in enumerate(cfg["fighters"]):
        for i, f in enumerate(side):
            sp = f.get("sprite") or {}
            for state in SB.SPRITE_STATES:
                src = SB.asset_path(project, sp.get(state, ""))
                if not src:
                    continue
                try:
                    frames, fps = sprite_frames(src, sp.get("fps", 0), sp.get("flip", False))
                except Exception as e:                      # noqa: BLE001 - one bad file: that animation left out
                    say("Split Flipper Battle: %s's %s animation (%s) was left out: %s"
                        % (f.get("name"), state, os.path.basename(src), e))
                    continue
                got.append((k, i, state, frames, fps, None))
    if cfg.get("allies_on"):                                # round 22: the allies' own pictures, the same way
        for k, side in enumerate(cfg.get("allies") or ()):
            for i, a in enumerate(side):
                for key, state in SB.ALLY_STATES:
                    src = SB.asset_path(project, a.get(key, ""))
                    if not src:
                        continue
                    try:
                        frames, fps = sprite_frames(src, 0, a.get("flip", False))
                    except Exception as e:                  # noqa: BLE001 - one bad file: that picture left out
                        say("Split Flipper Battle: the ally %s's picture (%s) was left out: %s"
                            % (a.get("name"), os.path.basename(src), e))
                        continue
                    got.append((k, i, state, frames, fps, SB.ally_sprite_name(k, i, state)))
    total = sum(len(fr) * fr[0].size[0] * fr[0].size[1] for _k, _i, _s, fr, _f, _n in got)
    shrink = (budget_px / total) ** 0.5 if total > budget_px else 1.0
    pics, anims, ally_anims = [], [], []
    for k, i, state, frames, fps, ally in got:
        if shrink < 1.0:
            fw, fh = frames[0].size
            frames = _fit(frames, (max(8, int(fw * shrink)), max(8, int(fh * shrink))))
        sheet, cols, frames = _sheet(frames)
        name = ally or SB.sprite_picture_name(k, i, state)
        pics.append((name, sheet))
        fw, fh = frames[0].size
        (ally_anims if ally else anims).append((k, i, state, name, fw, fh, cols, len(frames), fps, state == "idle"))
    return pics, anims, ally_anims


#: PAD-2200: the loading picture's size, the whole screen
SCREEN = (1360, 768)


def loading_picture(project, cfg):
    """``[("loading", PIL image)]``: the owner's loading picture filling the screen, or ``[]`` with none (or one
    that does not open). It goes first in the set, so it is the first picture on the screen's memory."""
    from PIL import Image
    src = SB.asset_path(project, cfg.get("loading", ""))
    if not src:
        return []
    try:
        with Image.open(src) as raw:
            return [("loading", _cover(raw, SCREEN))]
    except Exception:                                       # noqa: BLE001 - a picture that does not open: none
        return []


#: PAD-2078 round 17 (DoomWalrus666: "a more realistic building for the victory scene ... the opponent to fall through a
#: realistic building and lay in the rubble on fire"): the ending's pictures. The building the loser is knocked
#: through (the owner's picture, else one the app draws: brick, ledges, lit and dark windows, a shop front, a water
#: tower), a strip of flame frames and a smoke puff. The mode cuts the building into pieces that burst out and heap up.
BUILDING = (260, 520)
FLAME = (96, 160)
FLAME_FRAMES = 6
SMOKE = (128, 128)


def _noise(size, sigma, seed):
    """A grey noise picture ("L") of *size*, the same for the same *seed*."""
    from PIL import Image
    import random
    rnd = random.Random(seed)
    w, h = size
    return Image.frombytes("L", size, bytes(max(0, min(255, int(rnd.gauss(128, sigma)))) for _ in range(w * h)))


def building_picture():
    """The app's own building (RGBA, :data:`BUILDING`): a brick block at dusk, seen from the street."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter
    import random
    rnd = random.Random(2078)
    w, h = BUILDING
    roof, shop = 70, 64                                  # the water tower above the roof line; the shop floor
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    # the water tower and the roof's bits, above the roof line
    d.rectangle((168, 52, 172, roof), fill=(40, 34, 32, 255))
    d.rectangle((206, 52, 210, roof), fill=(40, 34, 32, 255))
    d.line((170, 60, 208, 70), fill=(40, 34, 32, 255), width=2)
    d.line((170, 70, 208, 60), fill=(40, 34, 32, 255), width=2)
    d.rectangle((160, 14, 218, 54), fill=(92, 64, 44, 255))
    for x in range(162, 218, 5):
        d.line((x, 16, x, 52), fill=(74, 50, 34, 255))
    for y in (24, 44):
        d.line((160, y, 218, y), fill=(50, 42, 40, 255), width=2)
    d.polygon(((156, 16), (189, 0), (222, 16)), fill=(60, 50, 46, 255))
    d.line((40, 30, 40, roof), fill=(70, 70, 76, 255), width=2)                 # an aerial
    d.line((30, 40, 50, 40), fill=(70, 70, 76, 255), width=1)
    d.rectangle((70, roof - 16, 110, roof), fill=(84, 80, 78, 255))              # the stair hut
    d.rectangle((66, roof - 19, 114, roof - 16), fill=(60, 56, 54, 255))
    # the brick face
    body = Image.new("RGB", (w, h - roof), (118, 62, 46))
    bd = ImageDraw.Draw(body)
    for row, y in enumerate(range(0, h - roof, 6)):
        bd.line((0, y, w, y), fill=(92, 86, 80))                                 # mortar courses
        for x in range((row % 2) * 6, w, 12):
            bd.line((x, y, x, y + 5), fill=(98, 88, 82))
            tone = rnd.randint(-14, 14)
            bd.rectangle((x + 1, y + 1, x + 10, y + 5), fill=(118 + tone, 62 + tone // 2, 46 + tone // 3))
    grain = _noise(body.size, 14, 1).convert("RGB")
    body = ImageChops.overlay(body, grain)
    im.paste(body, (0, roof))
    d = ImageDraw.Draw(im)
    # the cornice at the top, a ledge under every floor, the stone corners
    d.rectangle((0, roof, w, roof + 12), fill=(150, 142, 130, 255))
    d.rectangle((0, roof + 12, w, roof + 15), fill=(70, 60, 56, 255))
    for x in range(4, w, 14):
        d.rectangle((x, roof + 15, x + 6, roof + 21), fill=(140, 132, 120, 255))
    floors = 10
    fh = (h - roof - 24 - shop) / floors
    cols = 4
    wins, ledges = [], []                                 # PAD-2222: for the light and wear pass
    for i in range(floors):
        top = roof + 24 + i * fh
        d.rectangle((0, top + fh - 4, w, top + fh - 1), fill=(146, 138, 126, 255))
        d.line((0, top + fh, w, top + fh), fill=(58, 46, 42, 255), width=2)
        ledges.append(top + fh)
        for j in range(cols):
            x0 = 20 + j * 60
            wx0, wy0, wx1, wy1 = x0 + 4, top + 7, x0 + 40, top + fh - 9
            lit = rnd.random() < 0.38
            wins.append((wx0, wy0, wx1, wy1, lit))
            d.rectangle((wx0 - 4, wy0 - 5, wx1 + 4, wy0 - 1), fill=(160, 150, 136, 255))      # the lintel
            d.rectangle((wx0 - 5, wy1 + 1, wx1 + 5, wy1 + 4), fill=(170, 160, 146, 255))      # the sill
            d.rectangle((wx0 - 2, wy0 - 1, wx1 + 2, wy1 + 1), fill=(46, 40, 38, 255))        # the frame
            if lit:
                warm = rnd.choice(((255, 214, 130), (255, 190, 100), (240, 230, 190)))
                for y in range(int(wy0), int(wy1) + 1):
                    k = (y - wy0) / max(1, wy1 - wy0)
                    d.line((wx0, y, wx1, y), fill=(int(warm[0] * (0.75 + 0.25 * k)), int(warm[1] * (0.7 + 0.3 * k)),
                                                    int(warm[2] * (0.6 + 0.4 * k)), 255))
                if rnd.random() < 0.5:                                                         # a curtain
                    d.rectangle((wx0, wy0, wx0 + 10, wy1), fill=(150, 70, 60, 255))
                if rnd.random() < 0.3:                                                         # someone in
                    cx = rnd.randint(int(wx0) + 14, int(wx1) - 8)
                    d.ellipse((cx - 4, wy1 - 18, cx + 4, wy1 - 10), fill=(70, 50, 40, 255))
                    d.rectangle((cx - 6, wy1 - 10, cx + 6, wy1), fill=(70, 50, 40, 255))
            else:
                for y in range(int(wy0), int(wy1) + 1):
                    k = (y - wy0) / max(1, wy1 - wy0)
                    d.line((wx0, y, wx1, y), fill=(int(22 + 30 * (1 - k)), int(30 + 36 * (1 - k)), int(48 + 50 * (1 - k)), 255))
                d.line((wx0 + 4, wy1 - 4, wx0 + 16, wy0 + 4), fill=(120, 140, 170, 255))      # a glint
            d.line(((wx0 + wx1) / 2, wy0, (wx0 + wx1) / 2, wy1), fill=(46, 40, 38, 255), width=2)
            d.line((wx0, (wy0 + wy1) / 2, wx1, (wy0 + wy1) / 2), fill=(46, 40, 38, 255), width=2)
    # the shop floor: a sign, an awning, two windows and a door
    top = h - shop
    d.rectangle((0, top, w, h), fill=(64, 58, 56, 255))
    d.rectangle((6, top + 4, w - 6, top + 18), fill=(30, 60, 48, 255))
    for x in range(30, w - 30, 16):
        d.rectangle((x, top + 7, x + 9, top + 15), fill=(230, 200, 120, 255))
    for x in range(6, w - 6, 16):
        d.polygon(((x, top + 20), (x + 16, top + 20), (x + 16, top + 30), (x + 8, top + 34), (x, top + 30)),
                  fill=(170, 40, 40, 255) if (x // 16) % 2 else (230, 220, 210, 255))
    for x0, x1 in ((10, 96), (164, 250)):
        d.rectangle((x0, top + 36, x1, h - 6), fill=(255, 226, 160, 255))
        d.rectangle((x0, top + 36, x1, h - 6), outline=(36, 30, 28, 255), width=3)
        d.line(((x0 + x1) / 2, top + 36, (x0 + x1) / 2, h - 6), fill=(36, 30, 28, 255), width=2)
    d.rectangle((112, top + 34, 148, h), fill=(48, 34, 28, 255))
    d.rectangle((116, top + 38, 144, h - 20), fill=(250, 210, 140, 255))
    d.rectangle((0, h - 4, w, h), fill=(50, 48, 46, 255))
    return _weathered(im, wins, ledges, roof, h - shop, rnd)


def _weathered(im, wins, ledges, roof, shop_top, rnd):
    """PAD-2222 (DoomWalrus666: the building "looks clip art"): the light and wear that make the drawn block read as
    a photo - a fire escape, broken and burnt-out windows with soot above them, shadow under every ledge and inside
    every window, grime run down from the sills, cracks, the dusk sky's cool light at the top and the street fire's
    warm light at the foot, the lit windows' glow on the brick, and a photo's grain."""
    import math
    from PIL import Image, ImageChops, ImageDraw, ImageFilter
    w, h = im.size
    a = im.getchannel("A")
    d = ImageDraw.Draw(im)
    dark = [x for x in wins if not x[4]]
    rnd.shuffle(dark)
    broken, burnt = dark[:4], dark[4:7]
    for wx0, wy0, wx1, wy1, _ in broken:                  # broken glass: a jagged hole into the dark room
        cx, cy = (wx0 + wx1) / 2 + rnd.uniform(-6, 6), (wy0 + wy1) / 2 + rnd.uniform(-5, 5)
        pts = []
        for k in range(11):
            ang = 6.2832 * k / 11
            r = rnd.uniform(0.35, 1.0)
            pts.append((max(wx0, min(wx1, cx + r * (wx1 - wx0) / 2 * math.cos(ang))),
                        max(wy0, min(wy1, cy + r * (wy1 - wy0) / 2 * math.sin(ang)))))
        d.polygon(pts, fill=(8, 7, 8, 255), outline=(150, 165, 185, 255))
    for wx0, wy0, wx1, wy1, _ in burnt:                   # burnt out: black inside, an ember's glow at the foot
        d.rectangle((wx0, wy0, wx1, wy1), fill=(12, 9, 8, 255))
        for y in range(int(wy1) - 8, int(wy1) + 1):
            k = (y - (wy1 - 8)) / 8
            d.line((wx0, y, wx1, y), fill=(int(40 + 160 * k), int(12 + 50 * k), 6, 255))
    # the fire escape down the left bay: a landing at each floor, a stair between, its shadow on the brick
    iron = Image.new("L", (w, h), 0)
    fd = ImageDraw.Draw(iron)
    x0, x1 = 12, 72
    for n, y in enumerate(ledges[:-1]):
        fd.rectangle((x0, y - 3, x1, y), fill=255)                               # the landing
        fd.line((x0, y - 16, x1, y - 16), fill=255, width=2)                     # its rail
        for x in range(x0, x1 + 1, 6):
            fd.line((x, y - 16, x, y - 3), fill=255)
        nxt = ledges[n + 1]
        sx = (x0 + 6, x1 - 8) if n % 2 else (x1 - 8, x0 + 6)
        fd.line((sx[0], y, sx[1], nxt - 3), fill=255, width=3)                   # the stair to the floor below
        for k in range(1, 8):
            t = k / 8
            px, py = sx[0] + (sx[1] - sx[0]) * t, y + (nxt - 3 - y) * t
            fd.line((px - 3, py, px + 3, py), fill=255, width=2)
    fd.line((x0 + 2, ledges[0] - 16, x0 + 2, ledges[-2]), fill=255, width=2)
    fd.line((x1 - 2, ledges[0] - 16, x1 - 2, ledges[-2]), fill=255, width=2)
    shadow = ImageChops.offset(iron, 4, 5).filter(ImageFilter.GaussianBlur(2))
    # the shade: ledges and window heads throw shadow down, windows are set into the wall, soot and grime
    sh = Image.new("L", (w, h), 255)
    sd = ImageDraw.Draw(sh)
    for y in [roof + 15] + ledges:
        for k in range(8):
            sd.line((0, y + 1 + k, w, y + 1 + k), fill=int(150 + 105 * k / 8))
    for wx0, wy0, wx1, wy1, lit in wins:
        for k in range(5):
            v = int(120 + 135 * k / 5) if not lit else int(185 + 70 * k / 5)
            sd.line((wx0, wy0 + k, wx1, wy0 + k), fill=v)                         # the head's shadow in the recess
            sd.line((wx0 + k, wy0, wx0 + k, wy1), fill=v)
        for k in range(rnd.randint(2, 4)):                                       # grime run down from the sill
            gx = rnd.uniform(wx0 - 2, wx1 + 2)
            ln = rnd.uniform(10, 34)
            sd.line((gx, wy1 + 4, gx, wy1 + 4 + ln), fill=rnd.randint(150, 200), width=rnd.choice((1, 2, 3)))
    sh = sh.filter(ImageFilter.GaussianBlur(1.6))
    soot = Image.new("L", (w, h), 255)                                            # soot climbing the wall
    so = ImageDraw.Draw(soot)
    for wx0, wy0, wx1, wy1, _ in broken + burnt:
        for k in range(16):
            cx = (wx0 + wx1) / 2 + rnd.uniform(-6, 6) + k * rnd.uniform(-0.6, 0.6)
            cy = wy0 - 2 - k * 3.4
            r = 8 + k * 1.4
            so.ellipse((cx - r, cy - r * 0.7, cx + r, cy + r * 0.7), fill=int(70 + 10 * k))
    sh = ImageChops.multiply(sh, soot.filter(ImageFilter.GaussianBlur(7)))
    sh = ImageChops.multiply(sh, ImageChops.invert(shadow).point(lambda v: 110 + int(145 * v / 255)))
    # the light: cool dusk from the sky at the top, warm fire from the street at the foot, from the left as before
    light_r, light_g, light_b = (Image.new("L", (w, h)) for _ in range(3))
    for img, top_v, foot_v in ((light_r, 150, 255), (light_g, 160, 200), (light_b, 200, 150)):
        ld = ImageDraw.Draw(img)
        for y in range(h):
            t = y / h
            ld.line((0, y, w, y), fill=int(top_v + (foot_v - top_v) * t ** 1.8))
    side = Image.new("L", (w, h))
    sdd = ImageDraw.Draw(side)
    for x in range(w):
        sdd.line((x, 0, x, h), fill=int(255 - 100 * (x / w) ** 1.4))
    grime = _noise((w // 8, h // 8), 30, 2).resize((w, h), Image.BICUBIC).filter(ImageFilter.GaussianBlur(3))
    grime = grime.point(lambda v: 190 + int(65 * v / 255))
    r, g, b = im.convert("RGB").split()
    base = [ImageChops.multiply(ImageChops.multiply(ImageChops.multiply(ch, side), grime), sh) for ch in (r, g, b)]
    base = [ImageChops.multiply(ch, lt) for ch, lt in zip(base, (light_r, light_g, light_b))]
    rgb = Image.merge("RGB", base)
    # the fire escape's iron over its own shadow, catching the street fire's light on its underside
    rgb.paste(Image.new("RGB", (w, h), (34, 30, 30)), (0, 0), iron)
    rim = ImageChops.subtract(iron, ImageChops.offset(iron, 0, -1))               # the edge the fire below lights
    rgb.paste(Image.new("RGB", (w, h), (150, 84, 40)), (0, 0), rim)
    # the lit windows' glow on the brick round them, and a ruddy haze from the fire low on the face
    glow = Image.new("RGB", (w, h), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for wx0, wy0, wx1, wy1, lit in wins:
        if lit:
            gd.rectangle((wx0, wy0, wx1, wy1), fill=(150, 100, 40))
    for wx0, wy0, wx1, wy1, _ in burnt:
        gd.rectangle((wx0, wy1 - 10, wx1, wy1), fill=(200, 80, 20))
    gd.rectangle((0, shop_top - 10, w, h), fill=(90, 34, 8))
    glow = glow.filter(ImageFilter.GaussianBlur(9))
    rgb = ImageChops.screen(rgb, glow)
    # cracks out from the broken windows' corners
    cd = ImageDraw.Draw(rgb)
    for wx0, wy0, wx1, wy1, _ in broken:
        x, y = rnd.choice(((wx0 - 4, wy0 - 4), (wx1 + 4, wy0 - 4), (wx1 + 4, wy1 + 4)))
        for _ in range(7):
            nx, ny = x + rnd.uniform(-7, 7), y + rnd.uniform(-9, 9)
            cd.line((x, y, nx, ny), fill=(28, 20, 18), width=1)
            cd.line((x + 1, y + 1, nx + 1, ny + 1), fill=(150, 110, 90), width=1)
            x, y = nx, ny
    # a photo's softness and grain over the face (never over the clear sky: its edges stay clean)
    body = rgb.crop((0, roof, w, h)).filter(ImageFilter.GaussianBlur(0.55))
    body = ImageChops.overlay(body, _noise(body.size, 10, 3).convert("RGB"))
    rgb.paste(body, (0, roof))
    out = rgb.convert("RGBA")
    out.putalpha(a)
    return out


def flame_strip():
    """:data:`FLAME_FRAMES` flame frames side by side (RGBA, each :data:`FLAME`): tongues of fire, white-yellow at the
    root to red at the tips, each frame a flicker on from the last."""
    from PIL import Image, ImageDraw, ImageFilter
    import math
    import random
    fw, fh = FLAME
    strip = Image.new("RGBA", (fw * FLAME_FRAMES, fh), (0, 0, 0, 0))
    layers = ((1.0, (200, 30, 10)), (0.78, (255, 110, 20)), (0.55, (255, 190, 50)), (0.32, (255, 245, 190)))
    for n in range(FLAME_FRAMES):
        rnd = random.Random(500 + n)
        fr = Image.new("RGBA", (fw, fh), (0, 0, 0, 0))
        d = ImageDraw.Draw(fr)
        tongues = [(rnd.uniform(-0.3, 0.3), rnd.uniform(0.55, 1.0), rnd.uniform(0, 6.3)) for _ in range(4)]
        for size, rgb in layers:
            for off, tall, ph in tongues:
                pts = []
                base_w = fw * 0.36 * size
                top = fh - 12 - (fh - 20) * tall * size
                for s in range(21):
                    k = s / 20                               # 0 the root, 1 the tip
                    half = base_w * (1 - k) ** 0.8 * (0.6 + 0.4 * math.sin(k * 3.1))
                    sway = math.sin(k * 5 + ph + n * 1.05) * 8 * k
                    pts.append((fw / 2 + off * fw * 0.5 * (1 - k * 0.3) + sway - half, fh - 12 - (fh - 12 - top) * k))
                for s in range(20, -1, -1):
                    k = s / 20
                    half = base_w * (1 - k) ** 0.8 * (0.6 + 0.4 * math.sin(k * 3.1))
                    sway = math.sin(k * 5 + ph + n * 1.05) * 8 * k
                    pts.append((fw / 2 + off * fw * 0.5 * (1 - k * 0.3) + sway + half, fh - 12 - (fh - 12 - top) * k))
                d.polygon(pts, fill=rgb + (235,))
            d.ellipse((fw / 2 - base_w, fh - 22 - 10 * size, fw / 2 + base_w, fh - 4), fill=rgb + (235,))
        fr = fr.filter(ImageFilter.GaussianBlur(2.2))
        strip.paste(fr, (n * fw, 0))
    return strip


def smoke_picture():
    """A soft grey puff (RGBA, :data:`SMOKE`), clear at its edge: the mode tints it for dust, smoke and the fire's glow."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps
    import random
    rnd = random.Random(17)
    w, h = SMOKE
    a = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(a)
    for _ in range(14):
        r = rnd.uniform(16, 30)
        x, y = rnd.gauss(w / 2, 14), rnd.gauss(h / 2, 12)
        d.ellipse((x - r, y - r, x + r, y + r), fill=rnd.randint(110, 190))
    a = a.filter(ImageFilter.GaussianBlur(10))
    edge = ImageOps.invert(Image.radial_gradient("L").resize((w, h))).point(lambda v: min(255, max(0, (v - 70) * 2)))
    a = ImageChops.multiply(a, edge)                    # clear well inside its square
    lum = _noise((w // 4, h // 4), 40, 3).resize((w, h), Image.BICUBIC).filter(ImageFilter.GaussianBlur(2))
    lum = lum.point(lambda v: 170 + int(85 * v / 255))
    return Image.merge("RGBA", (lum, lum, lum, a))


def ending_pictures(project, cfg):
    """``[(name, PIL image)]``: the victory screen's building (the owner's picture fitted to :data:`BUILDING`, else
    :func:`building_picture`), ``flame`` (:func:`flame_strip`) and ``smoke``."""
    from PIL import Image
    bld = None
    src = SB.asset_path(project, cfg.get("building", ""))
    if src:
        try:
            with Image.open(src) as raw:
                bld = _cover(raw, BUILDING)
        except Exception:                                   # noqa: BLE001 - a picture that does not open: the app's
            bld = None
    return [("building", bld if bld is not None else building_picture()), ("flame", flame_strip()),
            ("smoke", smoke_picture())]


def pictures(project, cfg, face):
    """``[(name, PIL image)]`` of the set: every fighter's portrait and every place's backdrop (its picture, or a
    skyline the app draws)."""
    from PIL import Image
    out = []
    for k, side in enumerate(cfg["fighters"]):
        for i, f in enumerate(side):
            src = SB.asset_path(project, f.get("picture", ""))
            im = None
            if src:
                try:
                    with Image.open(src) as raw:
                        im = framed(raw, PORTRAIT, f.get("frame"))
                except Exception:                           # noqa: BLE001 - a picture that does not open: drawn
                    im = None
            out.append((SB.picture_name(k, i), im if im is not None else placeholder(f, face)))
            if cfg.get("simple_on") and not f.get("picture"):   # round 20: its card in the player's simplified colour
                out.append((SB.simple_picture_name(k, i), placeholder(dict(f, color=cfg["simple_colors"][k]), face)))
    for i, p in enumerate(cfg["locations"]):
        src = SB.asset_path(project, p.get("picture", ""))
        im = None
        if src:
            try:
                with Image.open(src) as raw:
                    im = _cover(raw, PLACE)
            except Exception:                               # noqa: BLE001 - a picture that does not open: drawn
                im = None
        out.append((SB.place_picture_name(i), im if im is not None else place_placeholder(p, i)))
    return out + ally_pictures(project, cfg)


def helper_dot():
    """Round 20: ``[("dot", PIL image)]``: the white disc the battle tints with the player's colour beside the helper
    text."""
    from PIL import Image, ImageDraw
    n = 48
    im = Image.new("L", (n * 4, n * 4), 0)
    ImageDraw.Draw(im).ellipse([4, 4, n * 4 - 5, n * 4 - 5], fill=255)
    a = im.resize((n, n), Image.LANCZOS)
    out = Image.new("RGBA", (n, n), (255, 255, 255, 0))
    out.putalpha(a)
    return [("dot", out)]


#: round 18: an ally's picture in the set (the ally card fits it in its box)
ALLY_PIC = (200, 200)


def ally_pictures(project, cfg):
    """Round 18: ``[(name, PIL image)]`` of the allies' own pictures (none with the allies off). An ally with no
    picture, or one that does not open, is drawn in its colour with its name."""
    from PIL import Image
    out = []
    if not cfg.get("allies_on"):
        return out
    for k, side in enumerate(cfg.get("allies") or ()):
        for i, a in enumerate(side):
            src = SB.asset_path(project, a.get("picture", ""))
            if not src:
                continue
            try:
                with Image.open(src) as raw:
                    out.append((SB.ally_picture_name(k, i), _cover(raw.convert("RGBA"), ALLY_PIC)))
            except Exception:                               # noqa: BLE001 - a picture that does not open: drawn
                pass
    return out


#: PAD-2078 round 14 (DoomWalrus666: "On the Characters Vs screen ... can a diagram of the playfield be shown with each
#: player's shots highlighted in their color, the shots that switch should show both colors"): the diagram's pictures,
#: drawn by the app from the port's lamp places (x 0-300, y 0-600: no art of the game's). MAP_NAMES[0] is the
#: playfield; the others are white marks the mode tints: player 1's shots, player 2's, and a swap shot's two halves
#: (the left half player 1's colour, the right half player 2's)
MAP_NAMES = ("pfmap", "pfmap1", "pfmap2", "pfmapw1", "pfmapw2")
MAP_SIZE = (220, 440)


def shot_spots(port_text):
    """``{shot name: (x, y)}``, the middle of each shot's inserts on the 300 x 600 playfield (shots with none left
    out; :func:`.split_battle.shot_points`)."""
    return SB.shot_points(port_text)


def playfield_maps(port_text, cfg):
    """``[(name, PIL image)]``: the VS screen's playfield diagram (MAP_NAMES), [] when no shot has a place."""
    from PIL import Image, ImageDraw
    spots = shot_spots(port_text)
    swap = {s for r in (cfg.get("rounds") or [])[:cfg.get("n_rounds", 3)] for s in r.get("swap") or []}
    side = [[s for s in (cfg["sides"][k].get("shots") or []) if s in spots and s not in swap] for k in range(2)]
    swap = [s for s in swap if s in spots]
    if not (side[0] or side[1] or swap):
        return []
    W, H = MAP_SIZE
    k = W / 300.0

    def pt(x, y):
        return x * k, y * k
    base = Image.new("RGBA", MAP_SIZE, (0, 0, 0, 0))
    d = ImageDraw.Draw(base)
    d.rounded_rectangle([3, 3, W - 4, H - 4], radius=round(60 * k), fill=(14, 14, 30, 225),
                        outline=(235, 235, 245, 255), width=3)
    for a, b2 in (((70, 470), (112, 540)), ((230, 470), (188, 540))):        # the slingshots' walls, the flippers
        d.line([pt(*a), pt(*b2)], fill=(150, 150, 170, 255), width=3)
    d.line([pt(112, 540), pt(140, 562)], fill=(235, 235, 245, 255), width=6)
    d.line([pt(188, 540), pt(160, 562)], fill=(235, 235, 245, 255), width=6)
    r = 11
    for name, (x, y) in spots.items():                                     # every shot: a dim spot of its own
        cx, cy = pt(x, y)
        d.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=(90, 90, 110, 255))
    out = [(MAP_NAMES[0], base)]

    def marks(names, start=0, end=360):
        im = Image.new("RGBA", MAP_SIZE, (0, 0, 0, 0))
        dm = ImageDraw.Draw(im)
        for name in names:                                  # a dark rim that stays dark when tinted, under them all;
            cx, cy = pt(*spots[name])                       # a half mark's rim is only its own half, so the other
            dm.pieslice([cx - r - 2, cy - r - 2, cx + r + 2, cy + r + 2], start, end, fill=(0, 0, 0, 255))   # half shows
        for name in names:
            cx, cy = pt(*spots[name])
            dm.pieslice([cx - r, cy - r, cx + r, cy + r], start, end, fill=(255, 255, 255, 255))
        return im
    out += [(MAP_NAMES[1], marks(side[0])), (MAP_NAMES[2], marks(side[1])),
            (MAP_NAMES[3], marks(swap, 90, 270)), (MAP_NAMES[4], marks(swap, 270, 450))]
    return out


def c_text(cfg_text):
    """The generated C: the settings as BATTLE_CFG, then battle_mode.c."""
    lines = ['"%s\\n"' % line.replace("\\", "\\\\").replace('"', '\\"')
             for line in cfg_text.splitlines() if line and not line.startswith("#")]
    with open(source_file(), encoding="utf-8") as f:
        body = f.read()
    return ("/* GENERATED by the app (PAD-2078, battle_build.py) from the battle on the Play options page: changes "
            "here are\n * written over. */\n#define BATTLE_SLUG \"%s\"\n#define BATTLE_CFG \\\n    %s\n\n%s"
            % (SLUG, " \\\n    ".join(lines), body))


def refresh(project, log=None):
    """Bring ``modes/kaiju_battle`` up to date with the project's battle: written when ticked (and changed), taken
    away when not. Returns True when anything was written or removed. Raises :class:`.split_battle.BattleError` when
    the battle cannot be built (the sentence says why), or when ``modes/kaiju_battle`` is a mode of the owner's."""
    say = log or (lambda _m: None)
    if not project:
        return False
    out = folder(project)
    game, port_text = game_and_port(project) if SB.is_on(project) else ("", "")
    cfg = SB.load(project, game, port_text) if game else None
    if cfg is None:
        if is_ours(project):
            shutil.rmtree(out, ignore_errors=True)
            say("Split Flipper Battle: off - its code mode is taken off the project.")
            return True
        return False
    if os.path.isdir(out) and not is_ours(project):
        raise SB.BattleError("The Split Flipper Battle needs the mode folder %s, and a mode of your own has it. "
                             "Rename that mode to put the battle on the card." % SLUG)
    plan = music_plan(project, cfg)
    intros = intro_plan(project, cfg)
    sounds = sound_plan(project, cfg) + ally_sound_plan(project, cfg)     # round 18: the allies' sounds last
    text = SB.cfg_text(cfg, shot_masks(port_text), inserts=SB.shot_inserts(port_text), music={slot: bed for slot, bed, _s in plan},
                       gfx=SLUG + ".padgfx", flippers=(SB.preset(game) or {}).get("flippers"),
                       intros=[(k, i) for k, i, _c, _s in intros])
    pics_src = [SB.asset_path(project, f.get("picture", "")) for side in cfg["fighters"] for f in side]
    pics_src += [SB.asset_path(project, p.get("picture", "")) for p in cfg["locations"]]
    pics_src += [SB.asset_path(project, f.get("sprite", {}).get(st, "")) for side in cfg["fighters"] for f in side
                 for st in SB.SPRITE_STATES]
    pics_src.append(SB.asset_path(project, cfg.get("loading", "")))        # PAD-2200
    pics_src.append(SB.asset_path(project, cfg.get("building", "")))       # round 17
    pics_src += [SB.asset_path(project, a.get(k, "")) for side in cfg.get("allies") or () for a in side
                 for k in ("picture", "stand", "special")]
    with open(source_file(), "rb") as f:
        src_digest = hashlib.sha1(f.read()).hexdigest()
    made_from = {"cfg": text, "source": src_digest, "pictures": [_stamp(p) if p else None for p in pics_src],
                 "music": [[slot, bed, _stamp(s)] for slot, bed, s in plan], "version": 9, "end": BE.made_from(project, cfg),
                 "ally_flip": [bool(a.get("flip")) for side in cfg.get("allies") or () for a in side],
                 "frames": [SB.clean_frame(f.get("frame")) for side in cfg["fighters"] for f in side],
                 "intros": [[cue, _stamp(s)] for _k, _i, cue, s in intros],
                 "sounds": [[cue, _stamp(s)] for _k, _i, _w, cue, s in sounds],
                 "sprites": [f.get("sprite") for side in cfg["fighters"] for f in side],
                 "fonts": {k: [v, _stamp(v) if v else None] for k, v in font_files(project, cfg).items()}}
    digest = hashlib.sha1(json.dumps(made_from, sort_keys=True).encode()).hexdigest()
    mark = os.path.join(out, MARK)
    try:
        with open(mark, encoding="utf-8") as f:
            if json.load(f).get("digest") == digest and os.path.isfile(os.path.join(out, GEN_DIR, SLUG + ".padgfx")):
                return False
    except (OSError, ValueError):
        pass
    from . import gfx_set
    os.makedirs(os.path.join(out, GEN_DIR), exist_ok=True)
    parts = font_files(project, cfg)                        # round 15: a font for each part of the screen
    set_fonts = [_font(FONT_PX, parts[part], name=part) for part, _label in SB.FONT_PARTS]
    small_fonts = [_font(FONT_SMALL_PX, parts[part], name=part + "_s") for part, _label in SB.FONT_PARTS]
    face = set_fonts[[k for k, _l in SB.FONT_PARTS].index("name")][0]
    pics = loading_picture(project, cfg) + pictures(project, cfg, face) + playfield_maps(port_text, cfg)      # round 14: the VS screen's diagram
    pics += ending_pictures(project, cfg)                  # round 17: the building, its fire and smoke
    pics += BE.tie_pictures(project, cfg)                  # round 26: the tiebreaker's texts and its ruined city
    if cfg["helper_on"]:
        pics += helper_dot()                               # round 20
    from . import coop_play as CP
    gfx = os.path.join(out, GEN_DIR, SLUG + ".padgfx")
    cap = CP.DRAWN_SET_MAX - CP.DRAWN_SET_ROOM              # the runtime loads no set over 96 MB: no pictures at all
    budget, first_px = SPRITE_BUDGET_PX, 0
    for attempt in range(6):                                # the animations shrink until the whole set fits
        sheets, anims, ally_anims = sprite_sheets(project, cfg, say if attempt == 0 else None, budget)
        if sheets:                                          # the cfg with the sheets' frame sizes
            text = SB.cfg_text(cfg, shot_masks(port_text), inserts=SB.shot_inserts(port_text), music={slot: bed for slot, bed, _s in plan},
                               gfx=SLUG + ".padgfx", flippers=(SB.preset(game) or {}).get("flippers"), anims=anims, ally_anims=ally_anims,
                               intros=[(k, i) for k, i, _c, _s in intros])
        gfx_set.write(gfx, pics + sheets, [f for _p, f in set_fonts + small_fonts if f], premultiplied=True, fonts_first=True)
        size = os.path.getsize(gfx)
        frame_px = sum(a[4] * a[5] * a[7] for a in anims + ally_anims)
        first_px = first_px or frame_px
        sheet_bytes = sum(im.size[0] * im.size[1] * 4 for _n, im in sheets)
        if size <= cap or not sheet_bytes:
            break
        keep = max(0.02, (sheet_bytes - (size - cap)) / sheet_bytes) * 0.97
        budget = max(1, int(frame_px * keep))
    if first_px and frame_px < first_px:
        say("Split Flipper Battle: the fighters' and allies' animations were stored at %d%% of their size so all the pictures "
            "fit in the %d MB the machine loads." % (max(1, round(100 * (frame_px / first_px) ** 0.5)),
                                                    CP.DRAWN_SET_MAX >> 20))
    if size > cap:
        say("Split Flipper Battle: the pictures come to %d MB, over the %d MB the machine loads, so the battle "
            "would show none. Use fewer or smaller pictures." % (size >> 20, CP.DRAWN_SET_MAX >> 20))
    for name in os.listdir(out):                            # music of an earlier build
        if name.startswith("music_") and name.endswith(".wav"):
            os.remove(os.path.join(out, name))
    assets = {"format": 1, "name": SB._words(cfg["title"]).upper()[:SB.TITLE_MAX] or "BATTLE", "seconds": 150,
              "screen": False, "music": "", "beds": {}, "game_modes": "block"}
    for slot, bed, src in plan:
        dst = "music_%s.wav" % slot.replace("@", "_m")
        shutil.copyfile(src, os.path.join(out, dst))
        if bed == "music":
            assets["music"] = dst
        else:
            assets["beds"][bed] = dst
    clips, calls = intro_files(out, intros, say)
    ends = BE.sound_plan(cfg)                              # round 26: the countdown and time-up sounds come first
    more, lines = sound_files(out, sounds, CALLS_MAX - len(calls) - len(ends), say)   # round 16: the fighters' own sounds
    calls.update(more)
    for key, cue in ends:
        with open(os.path.join(out, "snd_%s.wav" % cue), "wb") as f:
            f.write(BE.sound_bytes(project, cfg, key))
        calls[cue] = {"wav": "snd_%s.wav" % cue, "duck": False}
        if cfg[key]["boost"]:                               # PAD-2844: louder than the sound it is matched to
            calls[cue]["boost"] = cfg[key]["boost"]
    if lines or ends:
        text = SB.cfg_text(cfg, shot_masks(port_text), inserts=SB.shot_inserts(port_text), music={slot: bed for slot, bed, _s in plan},
                           gfx=SLUG + ".padgfx", flippers=(SB.preset(game) or {}).get("flippers"), anims=anims, ally_anims=ally_anims,
                           intros=[(k, i) for k, i, _c, _s in intros],
                           sounds=[ln for ln in lines if ln[2] != "ally"],
                           ally_sounds=[(k, i, cue) for k, i, w, cue in lines if w == "ally"],
                           end_sounds=[cue for _k, cue in ends])
    if clips:
        assets["clips"] = clips
    if calls:
        assets["calls"] = calls
    with open(os.path.join(out, SLUG + ".c"), "w", encoding="utf-8", newline="\n") as f:
        f.write(c_text(text))
    with open(os.path.join(out, "assets.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(assets, f, indent=2)
        f.write("\n")
    with open(mark, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"digest": digest, "made_from": made_from}, f, indent=1)
        f.write("\n")
    say("Split Flipper Battle: built into the code mode %s (%d pictures, %d music beds, %d intro videos, %d fighter "
        "sounds)." % (SLUG, len(pics), len(plan), len(clips), len(more)))
    return True


# ---- round 10 (DoomWalrus666: "a PREVIEW button next to each fighter"): the fight screen as the battle draws it ----

SCREEN = (1360, 768)                # the battle's screen (battle_mode.c SW x SH)
_FEET = SCREEN[1] - 14              # its ground line (FEET)
_FIGHTER_H, _FIGHTER_WMAX = 380.0, 600.0


def fighter_scale(cfg, side, index):
    """The fight screen's scale of fighter *index* of *side* (battle_mode.c ``big``): the battle's Fighter size times
    its own, the tallest fighter of the battle kept to the screen and every other shrunk with it."""
    k = max(1.0, (cfg.get("size") or SB.SIZE_DEFAULT) / 100.0)
    hi = max([f.get("size") or 100 for s in cfg["fighters"] for f in s] or [100])
    top = (_FEET - 6) / _FIGHTER_H
    most = k * hi / 100.0
    if most > top:
        k *= top / most
    k *= (cfg["fighters"][side][index].get("size") or 100) / 100.0
    return max(0.3, k)


def _standing(project, cfg, side, index, face):
    """``(image, is_sprite)``: the fighter's first standing frame at scale 1 (its height 380), else its portrait."""
    f = cfg["fighters"][side][index]
    sp = f.get("sprite") or {}
    src = SB.asset_path(project, sp.get("idle", ""))
    if src:
        try:
            frames, _fps = sprite_frames(src, 0, sp.get("flip", False))
            im = frames[0]
            k = min(_FIGHTER_WMAX / im.width, _FIGHTER_H / im.height)
            return im.resize((max(1, round(im.width * k)), max(1, round(im.height * k)))), True
        except Exception:                                   # noqa: BLE001 - unreadable: the portrait stands there
            pass
    src = SB.asset_path(project, f.get("picture", ""))
    im = None
    if src:
        try:
            from PIL import Image
            with Image.open(src) as raw:
                im = framed(raw, PORTRAIT, f.get("frame"))
        except Exception:                                   # noqa: BLE001
            im = None
    return (im if im is not None else placeholder(f, face)), False


def preview(project, cfg, side, index, rival=0, place=0):
    """PNG bytes of the fight screen with fighter *index* of *side* against the other side's fighter *rival*, in front
    of place *place*: their sizes as the battle shows them (the owner sets a fighter's Size by it)."""
    import io
    from PIL import Image, ImageDraw, ImageFont
    W, H = SCREEN
    face = name_face(project, cfg)
    try:
        font = ImageFont.truetype(face, 40) if face else ImageFont.load_default(40)
    except Exception:                                       # noqa: BLE001 - an old Pillow: its small one
        font = ImageFont.load_default()
    canvas = Image.new("RGBA", SCREEN, (10, 10, 24, 255))
    locs = cfg.get("locations") or []
    if locs:
        p = locs[min(max(0, place), len(locs) - 1)]
        src = SB.asset_path(project, p.get("picture", ""))
        bg = None
        if src:
            try:
                with Image.open(src) as raw:
                    bg = _cover(raw, SCREEN)
            except Exception:                               # noqa: BLE001
                bg = None
        if bg is None:
            bg = place_placeholder(p, place).resize(SCREEN)
        canvas.alpha_composite(bg.convert("RGBA"))
    d = ImageDraw.Draw(canvas)
    other = 1 - side
    rival = min(max(0, rival), len(cfg["fighters"][other]) - 1)
    for s, i in ((side, index), (other, rival)):
        f = cfg["fighters"][s][i]
        z = fighter_scale(cfg, s, i)
        x = W - 330 if s else 330
        im, sprite = _standing(project, cfg, s, i, face)
        if sprite:
            im = im.resize((max(1, round(im.width * z)), max(1, round(im.height * z))), Image.LANCZOS)
        else:
            im = _cover(im, (max(1, round(300 * z)), max(1, round(364 * z))))
        r, g, b = _hex(f.get("color"))
        d.ellipse([x - 120 * z, _FEET - 6, x + 120 * z, _FEET + 8], fill=(0, 0, 0, 128))
        d.rectangle([x - 110 * z, _FEET + 8, x + 110 * z, _FEET + 13], fill=(r, g, b, 242))
        top = _FEET - im.height
        if not sprite:
            d.rectangle([x - im.width / 2 - 5, top - 5, x + im.width / 2 + 5, _FEET + 5], outline=(r, g, b, 255),
                        width=5)
        canvas.alpha_composite(im, (round(x - im.width / 2), round(top)))
        d = ImageDraw.Draw(canvas)
        d.text((x, 20), "%s  %d%%" % (f.get("name") or "", f.get("size") or 100), fill=(r, g, b, 255),
               font=font, anchor="ma")
    out = io.BytesIO()
    canvas.convert("RGB").save(out, "PNG")
    return out.getvalue()


#: the select screen's grid (battle_mode.c SEL_X, SEL_Y, SEL_W, SEL_H, SEL_ASPECT) and the chosen fighter's big card
_SEL = (40.0, 124.0, 800.0, 570.0)
_SEL_ASPECT = 144.0 / 184.0
_SEL_BIG = (1090, 300, 260, 300)        # its middle and size


def select_grid(n):
    """battle_mode.c draw_select's grid for *n* fighters: ``(cols, rows, card width, card height, x0, y0)``, the
    columns that give the biggest cards, centred in the grid's part of the screen."""
    sx, sy, sw, sh = _SEL
    n, gx, gy = max(1, n), 20.0, 34.0
    cols, cw = 1, 0.0
    for c in range(1, n + 1):
        r = (n + c - 1) // c
        w, h = sw / c - gx, (sh / r - gy) * _SEL_ASPECT
        if min(w, h) > cw + 0.5:
            cw, cols = min(w, h), c
    rows = (n + cols - 1) // cols
    chh = cw / _SEL_ASPECT
    return cols, rows, cw, chh, sx + (sw - cols * (cw + gx) + gx) / 2, sy + (sh - rows * (chh + gy) + gy) / 2


def _portrait_of(project, f, face):
    """The fighter's portrait as the set carries it: its picture cut as the owner framed it, else the drawn panel."""
    src = SB.asset_path(project, f.get("picture", ""))
    if src:
        try:
            from PIL import Image
            with Image.open(src) as raw:
                return framed(raw, PORTRAIT, f.get("frame"))
        except Exception:                                   # noqa: BLE001 - a picture that does not open: drawn
            pass
    return placeholder(f, face)


def bio_lines(text, width, w=420, h=128, size=22):
    """PAD-2078 round 14: *text* wrapped as battle_mode.c text_box wraps a bio - lines no wider than *w* at the
    spaces, the size coming down 2 px at a time (to 12) till they all fit in *h*. [(line, size)]; *width(t, px)*
    measures."""
    words = text.split()

    def wrap(px):
        out, cur = [], ""
        for wd in words:
            t = (cur + " " + wd) if cur else wd
            if cur and width(t, px) > w:
                out.append(cur)
                cur = wd
            else:
                cur = t
        return out + ([cur] if cur else [])
    px = size
    while px >= 12:
        lines = wrap(px)
        if len(lines) <= int(h / (px * 1.2)):
            return [(ln, px) for ln in lines]
        px -= 2
    return [(ln, 12) for ln in wrap(12)[:6]]


def outline_rgb(cfg):
    """Round 16: the rim the battle draws round its words (split_battle OUTLINES)."""
    hexes = dict((k, h) for k, _l, h in SB.OUTLINES)
    return _hex(hexes.get((cfg or {}).get("outline"), hexes[SB.OUTLINE_DEFAULT]))


def word_rgb(cfg, color):
    """Round 23: how the battle draws words picked in *color* (split_battle word_colour)."""
    return _hex(SB.word_colour(cfg, color if str(color or "").startswith("#") else "#%02x%02x%02x" % tuple(_hex(color))))


def small_px(cfg, px):
    """Round 23: battle_mode.c sm(): words under 30 px in the owner's Small words size."""
    return px if px >= 30 or (cfg or {}).get("text_small") != "large" else min(30, px * 1.25)


def rim_of(cfg, px, player=False):
    """The PIL stroke battle_mode.c gives words at *px*, 1.5 to 4 px wide: the owner's outline round a *player*'s
    words, black round every other word (round 23: those are white)."""
    rim = outline_rgb(cfg) if player else (0, 0, 0)
    return {"stroke_width": round(min(4, max(1.5, px / 18))), "stroke_fill": rim + (255,)}


def font_preview(project, cfg):
    """Round 16 (DoomWalrus666: "Add a preview of the fonts"): PNG bytes of a sample line in each part's font, in the
    battle's colours and with its outline, over the fight screen's dark ground."""
    import io
    from PIL import Image, ImageDraw, ImageFont
    files = font_files(project, cfg)
    sides = [(s or [{}])[0] for s in (cfg.get("fighters") or [])] + [{}, {}]
    vs = "  VS  ".join((f.get("name") or n).upper() for f, n in zip(sides[:2], ("PLAYER 1", "PLAYER 2")))
    samples = {"title": ("ROUND 1  -  FIGHT!", 64, (255, 255, 255)),
               "name": (vs, 52, word_rgb(cfg, sides[0].get("color") or "#ff3030")),
               "text": ("Hit your lit shots to land a blow. Fill the power bar for your special move.",
                        round(small_px(cfg, 26)), (255, 255, 255))}
    rows = [(part, label) + samples[part] for part, label in SB.FONT_PARTS]
    W, H = 1000, 70 + sum(px + 58 for *_x, px, _c in rows)
    canvas = Image.new("RGB", (W, H), (8, 8, 20))
    d = ImageDraw.Draw(canvas)
    y = 18
    for part, label, sample, px, fill in rows:
        face = _font(FONT_PX, files[part])[0]
        try:
            f = ImageFont.truetype(face, px) if face else ImageFont.load_default(px)
            small = ImageFont.truetype(_font(FONT_PX, files["text"])[0] or face, 18) if face else f
        except Exception:                                   # noqa: BLE001 - an old Pillow: its small one
            f = small = ImageFont.load_default()
        d.text((24, y), "%s: %s" % (label, os.path.basename(face) if face and files[part] else "Standard"),
               font=small, fill=(150, 150, 170))
        y += 28
        while d.textlength(sample, font=f) > W - 48 and px > 12:
            px -= 2
            f = ImageFont.truetype(face, px) if face else f
        d.text((24, y), sample, font=f, fill=fill, **rim_of(cfg, px, player=part == "name"))
        y += px + 30
    out = io.BytesIO()
    canvas.save(out, "PNG")
    return out.getvalue()


def select_preview(project, cfg, side, index):
    """PNG bytes of the fighter select screen of *side* with fighter *index* chosen, as battle_mode.c draw_select lays
    it out: the grid of cards and the chosen fighter's big card (the owner frames a portrait by it)."""
    import io
    from PIL import Image, ImageDraw, ImageFont
    W, H = SCREEN
    face = name_face(project, cfg)

    def font(px):
        try:
            return ImageFont.truetype(face, max(8, round(px))) if face else ImageFont.load_default(max(8, round(px)))
        except Exception:                                   # noqa: BLE001 - an old Pillow: its small one
            return ImageFont.load_default()
    fighters = cfg["fighters"][side]
    index = min(max(0, index), len(fighters) - 1)
    pics = [_portrait_of(project, f, face) for f in fighters]
    canvas = Image.new("RGBA", SCREEN, (8, 8, 20, 255))

    def card(i, cx, cy, w, h, alpha):
        im = _cover(pics[i], (max(1, round(w)), max(1, round(h))))
        if alpha < 1:
            im.putalpha(im.getchannel("A").point(lambda v: round(v * alpha)))
        canvas.alpha_composite(im, (round(cx - im.width / 2), round(cy - im.height / 2)))

    cur = fighters[index]
    col, word = _hex(cur.get("color")), word_rgb(cfg, cur.get("color"))
    white = (255, 255, 255)

    def sm(px):
        return small_px(cfg, px)
    d = ImageDraw.Draw(canvas)
    d.text((40, 24), "PLAYER %d - CHOOSE YOUR FIGHTER" % (side + 1), font=font(44), fill=word + (255,),
           **rim_of(cfg, 44, player=True))
    d.text((40, 78), str((cfg.get("sides") or [{}, {}])[side].get("title") or ""), font=font(sm(26)),
           fill=white + (255,), **rim_of(cfg, 26))
    cols, _rows, cw, chh, x0, y0 = select_grid(len(fighters))
    ts = min(max(cw / 8.0, 18), 28)
    for i, f in enumerate(fighters):
        x, y = x0 + (i % cols) * (cw + 20), y0 + (i // cols) * (chh + 34)
        on = i == index
        card(i, x + cw / 2, y + chh / 2, cw - 4, chh - 4, 1.0 if on else 0.55)
        d = ImageDraw.Draw(canvas)
        d.rectangle([x, y, x + cw, y + chh], outline=_hex(f.get("color")) + (255,), width=6 if on else 3)
        d.text((x + cw / 2, y + chh + 4), str(f.get("name") or ""), font=font(ts), anchor="ma",
               fill=(255, 255, 255, 255 if on else 180), **rim_of(cfg, ts))
    over = Image.new("RGBA", SCREEN, (0, 0, 0, 0))
    ImageDraw.Draw(over).rectangle([860, 130, 1320, 730], fill=col + (46,))
    canvas.alpha_composite(over)
    d = ImageDraw.Draw(canvas)
    d.rectangle([860, 130, 1320, 730], outline=col + (255,), width=4)
    bx, by, bw, bh = _SEL_BIG
    card(index, bx, by, bw, bh, 1.0)
    d = ImageDraw.Draw(canvas)

    def fit(text, px, w, least):
        tw = d.textlength(text, font=font(px)) if text else 0
        return max(least, px * w / tw) if tw > w else px
    name, sub = str(cur.get("name") or ""), str(cur.get("sub") or "")
    px = fit(name, 40, 430, 20)
    d.text((bx, 460), name, font=font(px), anchor="ma", fill=word + (255,), **rim_of(cfg, px, player=True))
    spx = fit(sub, sm(22), 430, 14)
    d.text((bx, 506), sub, font=font(spx), anchor="ma", fill=white + (255,), **rim_of(cfg, spx))
    ab = cur.get("ability") or {}
    ability = str(ab.get("name") or "")
    width = (lambda t, q: d.textlength(t, font=font(q)))
    if ab.get("kind"):                  # round 16: the ability's name, what it does under it, then the bio
        apx = fit(ability, sm(26), 430, 16)
        d.text((bx, 540), ability, font=font(apx), anchor="ma", fill=white + (255,), **rim_of(cfg, apx))
        for k, (line, lpx) in enumerate(bio_lines(SB.does_text(ab["kind"], ab.get("value", 0)), width, 420, 50, sm(19))):
            d.text((bx, 572 + k * lpx * 1.2), line, font=font(lpx), anchor="ma", fill=white + (255,),
                   **rim_of(cfg, lpx))
        bio_top, bio_h, bio_px = 628, 96, sm(20)
    else:
        apx = fit(ability, sm(28), 430, 16)
        d.text((bx, 548), ability, font=font(apx), anchor="ma", fill=white + (255,), **rim_of(cfg, apx))
        bio_top, bio_h, bio_px = 594, 128, sm(22)
    for k, (line, lpx) in enumerate(bio_lines(str(cur.get("bio") or ""), width, 420, bio_h, bio_px)):
        d.text((bx, bio_top + k * lpx * 1.2), line, font=font(lpx), anchor="ma", fill=white + (255,),
               **rim_of(cfg, lpx))
    out = io.BytesIO()
    canvas.convert("RGB").save(out, "PNG")
    return out.getvalue()
