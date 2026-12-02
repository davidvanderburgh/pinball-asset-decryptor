"""Video modes on Stern Spike 1 games, as dots on the 128 x 32 DMD (PAD-1677, epic PAD-1654).

A Spike 1 game program is a static ARMv5TE program, so the video mode goes INTO it: :func:`build` compiles
``tools/padvm/s1/padvm_s1.c`` (the runtime: its header says how it reads and keeps the buttons, turns the flippers
off, holds the ball in the shooter lane, draws the dots into the game's own frame and pays) with the engine and the
dots renderer (``vm_engine.c``, ``vm_dots.c``: the same C as the app's player and its dots preview) for the game's
CPU, links it against the game program's own symbols and grows the program by it (``tools/padvm/s1grow.py``).

The video mode is compiled in (``s1_data.h``): its pack (compiled as the app's player compiles it), its pictures at
1/8 for the dots (``core/video_mode/dots.py``), its bands, what it pays, and the title's own switches by name from
its switch map (``tools/spike1_emu/switchmaps``, read off the game): the flipper buttons, Start as Action (the
2015-2016 DMD titles have no Action button), the upper flipper buttons kept from the game too, the shooter lane the
ball waits in, the tilt and slam that end a play. The game's working folder takes ``padvm/`` beside the program for
the log and the proofs' files.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

MACHINE = "dots"
START_MS = 1000
MONO_RGB = 0xFF8C1A
_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
S1_DIR = os.path.join(_REPO, "tools", "padvm", "s1")
SWITCHMAPS = os.path.join(_REPO, "tools", "spike1_emu", "switchmaps")
ENGINE = os.path.join(_REPO, "pinball_decryptor", "core", "video_mode", "engine")
BASE = 0x500000
HOOKS = ("_ZL28display_pack_buffer_4_planesPhS_=pad_pack4",
         "_Z42sys_node_board_device_switch_update_inputshPKh=pad_update_inputs",
         "_Z33sys_game_do_game_start_processingv=pad_game_start", "_Z30sys_game_do_endgame_processingv=pad_game_end",
         "_Z26auto_plunger_event_handlerhhh=pad_auto_plunger")
#: every request to the node boards, for the health file's coil counts (PAD-1796); hooked where the game has it
TRANSFER = "_Z23NODEBUS_TransferMessagePKhPh"
CFLAGS = ["-target", "arm-freestanding-eabi", "-mcpu=arm926ej_s", "-marm", "-mfloat-abi=soft", "-ffreestanding",
          "-fno-builtin", "-fno-pic", "-fno-stack-protector", "-O2", "-std=gnu11"]
#: the switch map's names for what the play reads (first found wins)
NAMES = {"left": ("L. FLIPPER BUTTON", "LEFT FLIPPER BUTTON"), "right": ("R. FLIPPER BUTTON", "RIGHT FLIPPER BUTTON"),
         "action": ("START BUTTON",), "hide": (("UP L. FLIPPER BUTTON",), ("UP R. FLIPPER BUTTON",)),
         "hold": ("SHOOTER LANE", "SHOOTER"), "ends": (("TILT PENDULUM", "PLUMB BOB TILT", "TILT"), ("SLAM TILT",))}


class Spike1VideoModeError(Exception):
    """A video mode that cannot go into this Spike 1 game, in words for the person."""


def titles():
    return sorted(n[:-5] for n in os.listdir(SWITCHMAPS) if n.endswith(".json"))


def switches(title):
    """{name: (node, index)} of the title's switch map."""
    with open(os.path.join(SWITCHMAPS, title + ".json"), encoding="utf-8") as f:
        m = json.load(f)
    m = m.get("switches", m)
    out = {}
    for k, v in m.items():
        if isinstance(v, str) and "," in k:
            node, idx = (int(x) for x in k.split(","))
            out.setdefault(v.strip().upper(), (node, idx))
    return out


def _find(sw, names, need=True, what=""):
    for n in names:
        if n in sw:
            return sw[n]
    if need:
        raise Spike1VideoModeError("this game's switch map has no %s (%s)" % (what or names[0], ", ".join(names)))
    return None


def wiring(title):
    """The title's switches for a play: left, right, action, hide [...], hold, ends [...]."""
    sw = switches(title)
    w = {k: _find(sw, NAMES[k], what=k) for k in ("left", "right", "action", "hold")}
    w["hide"] = [x for x in (_find(sw, n, False) for n in NAMES["hide"]) if x]
    w["ends"] = [x for x in (_find(sw, n, False) for n in NAMES["ends"]) if x]
    return w


def _c_bytes(b):
    return "{" + ",".join(str(x) for x in b) + "}"


#: the game program's own names this runtime links against that differ between Spike 1 frameworks
PLUNGER = "_Z26auto_plunger_event_handlerhhh"
SCORE64, SCORE32 = "_Z29sys_score_add_player_up_scorey", "_Z29sys_score_add_player_up_scorem"
PACK4, SHOW_PDI, PACKED = ("_ZL28display_pack_buffer_4_planesPhS_", "_Z28sys_display_show_buffers_pdijj",
                           "_ZL16g_display_packed")


def variant(game_elf):
    """What the game program offers: {"score32": its score call takes 32 bits, "no_plunger": no auto-plunger event
    handler (the ball simply waits in the lane)}; raises when it has neither score call."""
    sys.path.insert(0, os.path.join(_REPO, "tools", "padvm"))
    import s1grow
    with open(game_elf, "rb") as f:
        names = set(s1grow.symbols(f.read()))
    if SCORE64 not in names and SCORE32 not in names:
        raise Spike1VideoModeError("this game program has no score call PAD knows (%s / %s)" % (SCORE64, SCORE32))
    pdi = PACK4 not in names                    # WWE LE: the packer inlined into show_buffers_pdi
    if pdi and not (SHOW_PDI in names and PACKED in names):
        raise Spike1VideoModeError("this game program has no DMD packer PAD knows (%s / %s)" % (PACK4, SHOW_PDI))
    return {"score32": SCORE64 not in names, "no_plunger": PLUNGER not in names, "pdi_pack": pdi,
            "transfer": TRANSFER in names}


def data_header(slug, title, pack, set_blob, band_top, bands, pay, wire, var=None):
    def pair(p):
        return "{%d,%d}" % p
    lines = ["/* s1_data.h - GENERATED by the app (plugins/stern/spike1_video_modes.py) from %s/video_mode.json */" % slug,
             '#define S1_SLUG "%s"' % slug, '#define S1_TITLE "%s"' % str(title).replace('"', "'")[:60],
             "#define S1_BAND_TOP %d" % band_top,
             "#define S1_BANDS {%s}" % (",".join("{%d,%d}" % (p, t) for p, t in bands) or "{-1,0}"),
             "#define S1_PAY_SCALE %d" % pay[0], "#define S1_PAY_FLOOR %d" % pay[1],
             "#define S1_LEFT %s" % pair(wire["left"]), "#define S1_RIGHT %s" % pair(wire["right"]),
             "#define S1_ACTION %s" % pair(wire["action"]), "#define S1_HOLD %s" % pair(wire["hold"]),
             "#define S1_HIDE {%s}" % (",".join(pair(p) for p in wire["hide"]) or "{-1,0}"),
             "#define S1_ENDS {%s}" % (",".join(pair(p) for p in wire["ends"]) or "{-1,0}"),
             "#define S1_START_MS %d" % START_MS, "#define S1_MONO_RGB 0x%06X" % MONO_RGB,
             "#define S1_SCORE32 %d" % int(bool((var or {}).get("score32"))),
             "#define S1_NO_PLUNGER %d" % int(bool((var or {}).get("no_plunger"))),
             "#define S1_PDI_PACK %d" % int(bool((var or {}).get("pdi_pack"))),
             "#define S1_TRANSFER %d" % int(bool((var or {}).get("transfer"))),
             "#define S1_PACK " + _c_bytes(pack), "#define S1_SET " + _c_bytes(set_blob)]
    return "\n".join(lines) + "\n"


def _zig(args):
    subprocess.run([sys.executable, "-m", "ziglang"] + args, check=True)


def build(folder, doc, out_dir, slug, title, game_elf=None, log=None):
    """Grow ``game_elf`` (the title's stock game program) by the video mode ``slug`` into ``out_dir/game``, with
    ``out_dir/padvm/`` for its files. Returns a summary (also the files ``host_files`` would name: none here)."""
    from ...core.video_mode import dots as DT
    from . import video_mode_build as VMB
    sys.path.insert(0, os.path.join(_REPO, "tools", "padvm"))
    import s1grow
    say = log or (lambda *a, **k: None)
    game_elf = game_elf or os.environ.get("PAD_S1_GAME")
    if not game_elf or not os.path.isfile(game_elf):
        raise Spike1VideoModeError("no Spike 1 game program to grow (%s)" % game_elf)
    wire = wiring(title)
    comp, font_files = VMB.compile_for_machine(folder, doc)
    if not comp.ok:
        raise Spike1VideoModeError("video mode %s cannot go on the machine: %s" % (slug, "; ".join(comp.problems[:6])))
    blob = DT.set_blob(DT.picture_set(VMB.pictures(folder, doc, comp, font_files)))
    band_top, bands = DT.band_top(doc), DT.phase_bands(doc, comp.names.get("phases"))
    pays = doc.get("pays") or {}
    pay = (int(pays.get("score_scale", 1) or 1), int(pays.get("floor", 0) or 0))
    work = os.path.join(out_dir, "build")
    os.makedirs(work, exist_ok=True)
    with open(os.path.join(work, "s1_data.h"), "w", encoding="utf-8", newline="\n") as f:
        var = variant(game_elf)
        f.write(data_header(slug, doc.get("title") or slug, comp.pack, blob, band_top, bands, pay, wire, var))
    objs = []
    for src in (os.path.join(S1_DIR, "padvm_s1.c"), os.path.join(ENGINE, "vm_engine.c"), os.path.join(ENGINE, "vm_dots.c")):
        o = os.path.join(work, os.path.splitext(os.path.basename(src))[0] + ".o")
        _zig(["cc"] + CFLAGS + ["-I", ENGINE, "-I", work, "-c", src, "-o", o])
        objs.append(o)
    blob_elf = os.path.join(work, "padvm_s1.elf")
    s1grow.link(objs, game_elf, s1grow.base_for(game_elf, BASE), blob_elf)
    os.makedirs(os.path.join(out_dir, "padvm"), exist_ok=True)
    hooks = [h for h in HOOKS if not (var["no_plunger"] and h.startswith(PLUNGER + "="))]
    if var.get("pdi_pack"):
        hooks = [SHOW_PDI + "=pad_show_pdi" if h.startswith(PACK4 + "=") else h for h in hooks]
    if var.get("transfer"):
        hooks.append(TRANSFER + "=pad_transfer")
    r = s1grow.grow(game_elf, blob_elf, hooks, os.path.join(out_dir, "game"))
    say("Video mode %s: grown into %s's game program at %#x (%d bytes, %d in memory); calls retargeted: %s" % (
        slug, title, r["base"], r["size"], r["memsz"], r["calls"]))
    r.update({"files": ["game"], "pack": comp.pack, "dots_set": blob, "band_top": band_top, "bands": bands,
              "wiring": wire, "pack_bytes": len(comp.pack),
              "pictures": len(DT.read_set(blob)) if hasattr(DT, "read_set") else 0})
    return r


def buttons(title):
    w = wiring(title)
    return w["left"], w["right"], w["action"], "START"


def write_card(card_path, grown_game, log=None):
    """Put a grown game program (:func:`build`'s ``game``) onto the Spike 1 card image ``card_path``, in place: the
    card's ``<TITLE>/game`` grown to its bytes (``core/ext4_grow``), then its ``.sidx`` record rewritten for them -
    digests and the new size - so the card's own check passes. Returns the program's new size."""
    import hashlib
    import hmac as hmac_mod
    from ...core import ext4_grow
    from . import sidx as sidx_mod
    from . import spike1 as S1C
    from .formats import spike1_linux_partitions
    say = log or (lambda *a, **k: None)
    parts = spike1_linux_partitions(card_path)
    if not parts:
        raise Spike1VideoModeError("no ext partitions found in the card image")
    with open(S1C._lp(card_path), "rb") as disk:
        reader, game_dir, _img, _sp, _sn = S1C.locate_assets(disk, parts)
        part = (reader.base, reader.size)
        rel = None
        for path, _ino, node in reader.iter_regular_files(max_depth=4, min_size=0x10000):
            if path.endswith("/" + game_dir + "/game") and reader.is_arm_elf(node):
                rel = path.lstrip("/")
                break
    if rel is None:
        raise Spike1VideoModeError("no game program found on the card")
    ext4_grow.grow_files(card_path, part[0], [(rel, grown_game)], log=say)
    with open(S1C._lp(card_path), "r+b") as disk:
        reader = S1C.Ext4Reader(disk, part[0], part[1])
        node = S1C._find_game_elf_node(reader, game_dir)
        emap = S1C._FileMap(reader, node)
        sidx_path, sidx_node = sidx_mod.find_sidx(reader)
        if sidx_node is None:
            say("no /spk/index/*.sidx manifest found: the card's own check may refuse the grown program", "warning")
            return emap.size
        recs, _crc, fmt = sidx_mod.parse_records(reader.read_file_bytes(sidx_node))
        key = "%s/game" % game_dir
        if key not in recs:
            raise Spike1VideoModeError("the card's .sidx has no record for %s" % key)
        # the digests of the bytes the card now holds: the grown file's own (the card's copy can be sparse, its zero
        # runs holes the file map does not read)
        with open(grown_game, "rb") as g:
            data = g.read()
        if len(data) != emap.size:
            raise Spike1VideoModeError("the card's game program is %d bytes, not the grown %d" % (emap.size, len(data)))
        h = hmac_mod.new(sidx_mod.SIDX_KEY, data, digestmod=hashlib.sha1)
        md5 = hashlib.md5(data)
        smap = S1C._FileMap(reader, sidx_node)
        for rel_off, payload in sidx_mod.record_field_writes(recs[key], h.digest(), md5.digest(), fmt, size=emap.size):
            for disk_off, n in smap.ranges(rel_off, len(payload)):
                disk.seek(disk_off)
                disk.write(payload[:n])
                payload = payload[n:]
        disk.flush()
    say("Video mode: %s grown to %d bytes on the card, its .sidx record rewritten" % (key, emap.size))
    return emap.size
