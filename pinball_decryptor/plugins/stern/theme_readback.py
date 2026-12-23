"""Themes taken back out of a card PAD wrote (plugins/stern/scene_variants.py), at an Extract that restores the card's
settings.

Simon (2026-12-05): "A user should be able to remove a theme, add a theme.. perhaps and pics of their own to a theme"
and "Standard - able to extract the card and reform ... this would include the ability to change themes properly". A
Write puts each theme (2 and up) on the card as whole scene files beside the mode runtime
(``/usr/local/padmode/scn_<id>_<n>.radium``, listed in ``scenes.cfg``); the card has no theme picture of its own
anywhere else. So without this, a project restored from the card would write every theme again as "same as theme 1".

:func:`restore_themes` compares each theme's scene file with the scene as the card has it (theme 1's), picture by
picture, decodes every picture the theme changes exactly as the Extract decodes theme 1's (core of
engine.extract_radium_images), saves it in the project under ``Themes/<n> <name>/`` and makes it the theme's own
picture (scene_variants.set_picture). The theme's colour profile is in those pixels already, as theme 1's is in the
extracted pictures, so no profile goes back with it.
"""
import hashlib
import os
import re

#: Where a theme's pictures go in the project
THEMES_DIR = "Themes"
#: the image partition (p2) and the games partition (p3) of a Spike 2 card, as explorer.CardImage numbers them
_P2, _P3 = 1, 2


def read_cfg(text):
    """``[(scene tail "<id>/scene.radium", theme n, file name)]`` of a card's ``scenes.cfg``; the name of a file in the
    game's own folder keeps its mark (scene_variants.GAME_FOLDER)."""
    out = []
    for line in (text or "").splitlines():
        cols = line.split("\t")
        if len(cols) == 4 and cols[0] == "scene":
            try:
                out.append((cols[1], int(cols[2]), os.path.basename(cols[3])))
            except ValueError:
                continue
    return out


def changed_pictures(base, variant):
    """``[(base data offset, raw block data, picture)]``: the pictures *variant* (a theme's scene file) holds that
    differ from *base* (the scene as theme 1 has it), each named by where its counterpart sits in *base* (the
    offset the Extract's table knows). The two hold their pictures in the same order; a picture a theme keeps at its
    own size moves everything after it (found on the first round trip: 17.2 MB against 17.5 MB), so they are paired
    by order, by place only when the counts differ."""
    from . import engine as E
    b_list = E.parse_radium_images(base)
    v_list = E.parse_radium_images(variant)
    if len(b_list) == len(v_list):
        pairs = list(zip(b_list, v_list))
    else:
        here = {im["data_off"]: im for im in b_list}
        pairs = [(here[im["data_off"]], im) for im in v_list if im["data_off"] in here]
    out = []
    for b, im in pairs:
        if b["fmt"] != im["fmt"]:
            continue
        a = variant[im["data_off"]:im["data_off"] + im["length"]]
        if a != base[b["data_off"]:b["data_off"] + b["length"]]:
            out.append((b["data_off"], a, im))
    return out


def _parse(data):
    from . import engine as E
    return E.parse_radium_images(data)


def _decode(raw, im):
    from PIL import Image
    from . import dds as _dds
    from . import engine as E
    decode = _dds.decode_bc1 if im["fmt"] == E._DXT1_FORMAT else _dds.decode_bc3
    pic = Image.fromarray(decode(raw, im["pad_w"], im["pad_h"]), "RGBA")
    # found on the round trip: a theme picture kept at its own size (347x248, its blocks 348x248) went back at the
    # blocks' size and was written again a pixel short - its own size it is
    w, h = int(im.get("tex_w") or im["pad_w"]), int(im.get("tex_h") or im["pad_h"])
    if (w, h) != pic.size and w <= pic.size[0] and h <= pic.size[1]:
        pic = pic.crop((0, 0, w, h))
    return pic


def _safe(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name)).strip(" .") or "theme"


def restore_theme_clips(project, log=None):
    """Simon (2026-12-21): each theme's own clips back in *project*, freshly extracted from a card written with them
    and its settings restored. The Write added each to the video bank as ``<clip>__PadThm<n>``, so the extract has
    it as a file of that name; it goes back as that theme's clip for the slot. Returns how many went back."""
    log = log or (lambda *a, **k: None)
    from ...core import mod_transfer
    from . import scene_variants as SV
    try:
        found = mod_transfer.baked_theme_clips(project)
    except Exception:                                   # noqa: BLE001 - none then
        return 0
    if not found:
        return 0
    names = SV.set_names(project)
    done, left = 0, 0
    for n, picks in sorted(found.items()):
        for rel, path in sorted(picks.items()):
            if n > len(names):
                left += 1
                continue
            try:
                SV.set_clip(project, n, rel, path)
                done += 1
            except Exception:                           # noqa: BLE001 - that one stays out
                left += 1
    if done:
        log("Themes: %d clip(s) of the card's themes are back, each in its theme." % done, "info")
    if left:
        log("Themes: %d theme clip(s) on the card belong to a theme the card's settings do not name; "
            "they are left out." % left, "warning")
    return done


def restore_themes(card_image, project, log=None):
    """Take each theme's pictures back out of *card_image* into *project* (freshly extracted from that card, its
    settings restored): returns how many pictures went back. Nothing happens on a card with no themes."""
    log = log or (lambda *a, **k: None)
    from . import scene_variants as SV
    from .explorer import CardImage
    rows = SV.picture_rows(project)
    if not rows:
        return 0
    try:
        with CardImage(card_image) as card:
            try:
                cfg = card.preview(_P2, "/usr/local/padmode/" + SV.CFG_NAME, cap=1 << 20).decode("utf-8", "replace")
            except Exception:                           # noqa: BLE001 - no themes on this card
                return 0
            lines = read_cfg(cfg)
            if not lines:
                return 0
            # the extract's own table: which picture rel sits at which offset of which scene
            by_scene = {}
            for rel, places in rows.items():
                if rel.startswith("images/"):
                    continue
                for card_path, off, _length, _pw, _ph, _fmt in places:
                    by_scene.setdefault(card_path, {})[off] = rel
            names = SV.set_names(project)
            # the Keep size ticks the settings carried name pictures by the author's extraction; each picture taken
            # back out gets its own below (kept where the card holds it at a size of its own)
            side, raw = SV._raw(project)
            if raw.pop("keep", None) is not None:
                SV._put(project, side, raw)
            done = 0
            for tail, n, fname in lines:
                scene_path = next((c for c in by_scene if c.endswith("/" + tail)), None)
                if scene_path is None:
                    log("Themes: theme %d's scene %s is not one the Extract found; its pictures are left out."
                        % (n, tail), "warning")
                    continue
                try:
                    base = card.preview(_P3, scene_path, cap=1 << 30)
                    if fname.startswith(SV.GAME_FOLDER):    # Simon (2026-12-22): beside image.bin
                        variant = card.preview(_P3, scene_path.rsplit("/assets/", 1)[0] + "/"
                                               + fname[len(SV.GAME_FOLDER):], cap=1 << 30)
                    else:
                        variant = card.preview(_P2, "/usr/local/padmode/" + fname, cap=1 << 30)
                except Exception as e:                  # noqa: BLE001
                    log("Themes: theme %d's scene file %s could not be read (%s); left out." % (n, fname, e),
                        "warning")
                    continue
                name = names[n - 1] if n - 1 < len(names) else "Theme %d" % n
                folder = os.path.join(project, THEMES_DIR, _safe("%d %s" % (n, name)))
                b_size = {im0["data_off"]: (im0["tex_w"], im0["tex_h"]) for im0 in _parse(base)}
                for off, raw, im in changed_pictures(base, variant):
                    rel = by_scene[scene_path].get(off)
                    if rel is None:
                        continue
                    os.makedirs(folder, exist_ok=True)
                    stem = os.path.splitext(os.path.basename(rel))[0]
                    dst = os.path.join(folder, "%s_%s.png" % (stem, hashlib.md5(raw).hexdigest()[:8]))
                    if not os.path.isfile(dst):
                        _decode(raw, im).save(dst)
                    SV.set_picture(project, n, "images/" + rel, dst)
                    if b_size.get(off) != (im["tex_w"], im["tex_h"]):
                        SV.set_keep_size(project, n, "images/" + rel, True)
                    done += 1
    except Exception as e:                              # noqa: BLE001 - the extract itself is good
        log("Themes: the card's theme pictures could not be taken back out (%s)." % e, "warning")
        return 0
    if done:
        log("Themes: %d picture(s) of the card's themes are back, each in its theme." % done, "info")
    return done
