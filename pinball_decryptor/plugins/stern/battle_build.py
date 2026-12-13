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

from . import mode_project as MP
from . import split_battle as SB

SLUG = "kaiju_battle"
MARK = "battle.json"
GEN_DIR = "machine"                 # video_mode_build.GEN_DIR: set_files takes the set from there
PORTRAIT = (280, 340)
PLACE = (680, 384)
FONT_PX = 48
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
    """``{shot name: mask}`` from the port's ``shot 0x... Name`` lines."""
    out = {}
    for line in (port_text or "").splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0] == "shot" and parts[1].lower().startswith("0x"):
            try:
                out[parts[2].strip()] = int(parts[1], 16)
            except ValueError:
                continue
    return out


def music_plan(project, cfg):
    """``[(slot, bed name, source path)]`` for the slots with a WAV that is there: the first is the mode's own bed
    (``music``), each other a bed named after its slot."""
    out = []
    for slot in SB.MUSIC_SLOTS:
        src = SB.asset_path(project, (cfg.get("music") or {}).get(slot, ""))
        if src and src.lower().endswith(".wav"):
            out.append((slot, "music" if not out else slot, src))
    return out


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


def _font(size):
    from . import gfx_set
    from . import video_mode_build as VMB
    for path in [p for p in VMB.PROMPT_FACES if os.path.isfile(p)] + [None]:
        try:
            return path, gfx_set.ttf_font(path, size, name=FONT_NAME)
        except Exception:                                   # noqa: BLE001 - a face that does not load: the next
            continue
    return None, None


def _cover(im, size):
    """*im* scaled to fill *size* and cut to it (the middle kept)."""
    from PIL import Image
    w, h = size
    im = im.convert("RGBA")
    k = max(w / im.width, h / im.height)
    im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
    x, y = (im.width - w) // 2, (im.height - h) // 2
    return im.crop((x, y, x + w, y + h))


def placeholder(fighter, face):
    """A portrait for a fighter with no picture: a panel in its colour, its name and ability on it."""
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
    ab = str((fighter.get("ability") or {}).get("name") or "")
    if ab:
        fa = face_at(24)
        d.text((w / 2, h - 34), ab, font=fa, fill=(255, 230, 90, 255), anchor="mm")
    return im


def pictures(project, cfg, face):
    """``[(name, PIL image)]`` of the set: every fighter's portrait and every place's picture that has a file."""
    from PIL import Image
    out = []
    for k, side in enumerate(cfg["fighters"]):
        for i, f in enumerate(side):
            src = SB.asset_path(project, f.get("picture", ""))
            im = None
            if src:
                try:
                    with Image.open(src) as raw:
                        im = _cover(raw, PORTRAIT)
                except Exception:                           # noqa: BLE001 - a picture that does not open: drawn
                    im = None
            out.append((SB.picture_name(k, i), im if im is not None else placeholder(f, face)))
    for i, p in enumerate(cfg["locations"]):
        src = SB.asset_path(project, p.get("picture", ""))
        if not src:
            continue
        try:
            with Image.open(src) as raw:
                out.append((SB.place_picture_name(i), _cover(raw, PLACE)))
        except Exception:                                   # noqa: BLE001 - left out: the place is drawn plain
            continue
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
    text = SB.cfg_text(cfg, shot_masks(port_text), music={slot: bed for slot, bed, _s in plan},
                       gfx=SLUG + ".padgfx", flippers=(SB.preset(game) or {}).get("flippers"))
    pics_src = [SB.asset_path(project, f.get("picture", "")) for side in cfg["fighters"] for f in side]
    pics_src += [SB.asset_path(project, p.get("picture", "")) for p in cfg["locations"]]
    with open(source_file(), "rb") as f:
        src_digest = hashlib.sha1(f.read()).hexdigest()
    made_from = {"cfg": text, "source": src_digest, "pictures": [_stamp(p) if p else None for p in pics_src],
                 "music": [[slot, bed, _stamp(s)] for slot, bed, s in plan], "version": 1}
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
    face, font = _font(FONT_PX)
    pics = pictures(project, cfg, face)
    gfx_set.write(os.path.join(out, GEN_DIR, SLUG + ".padgfx"), pics, [font] if font else [], premultiplied=True,
                  fonts_first=True)
    for name in os.listdir(out):                            # music of an earlier build
        if name.startswith("music_") and name.endswith(".wav"):
            os.remove(os.path.join(out, name))
    assets = {"format": 1, "name": SB._words(cfg["title"]).upper()[:SB.TITLE_MAX] or "BATTLE", "seconds": 150,
              "screen": False, "music": "", "beds": {}, "game_modes": "block"}
    for slot, bed, src in plan:
        dst = "music_%s.wav" % slot
        shutil.copyfile(src, os.path.join(out, dst))
        if bed == "music":
            assets["music"] = dst
        else:
            assets["beds"][bed] = dst
    with open(os.path.join(out, SLUG + ".c"), "w", encoding="utf-8", newline="\n") as f:
        f.write(c_text(text))
    with open(os.path.join(out, "assets.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(assets, f, indent=2)
        f.write("\n")
    with open(mark, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"digest": digest, "made_from": made_from}, f, indent=1)
        f.write("\n")
    say("Split Flipper Battle: built into the code mode %s (%d pictures, %d music beds)." % (SLUG, len(pics),
                                                                                              len(plan)))
    return True
