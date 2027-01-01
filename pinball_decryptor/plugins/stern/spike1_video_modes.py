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
#: PAD-2162: the game's ball start, end ball and tilt, turned into calls of ours when the card carries custom modes
RULES_HOOKS = ("_Z33sys_game_do_ball_start_processingv=pad_ball_start",
               "_Z30sys_game_do_endball_processingv=pad_endball", "_Z27sys_tilt_do_tilt_processingv=pad_tilt",
               # PAD-2450: the display thread's own write to the panel, for the settings page
               "_ZL23sys_display_exec_threadPv:__libc_write=pad_panel_write")
#: PAD-2489: a sound script starting a recording, by where it is in image.bin, for the captions (s1_captions.h)
#: PAD-2745: with practice on: one ball for each player, no extra ball, no high scores (pad_hstd does that one when
#: the players are asked for their initials)
PRACTICE_HOOKS = ("_Z29sys_player_get_balls_per_gameh=pad_balls_for",
                  "_Z30sys_extra_ball_take_extra_ballv=pad_extra_ball",
                  "_Z27sys_hstd_do_hstd_processingv=pad_hstd_all",
                  "_Z44sys_tournament_do_tournament_hstd_processingv=pad_hstd_tour")
CAPTIONS_HOOK = "_ZL20sscr_execute_op_playP12sscr_state_s:_Z36sys_flash_memory_decode_location_pdiyRhRy=pad_decode_pdi"
#: Ghostbusters LE's LED layer call takes a render callback of 3 arguments and no 5th (padrules_s1.h's S1_LED4)
LED4 = "_Z19sys_led_layer_allocthjPFvP17led_render_data_sPK11led_layer_sxE"
#: the game's own ball save with its seconds (WWE LE has only the no-argument one: no ball_save key there)
BALL_SAVE = "_Z29sys_ball_save_start_ball_savettjj"
#: PAD-2513: the game's "my timers wait this long" call (KISS, WWE, Ghostbusters)
PAUSE = "_Z36game_pause_timers_from_ball_locationj"
#: PAD-2513: what each LED is to show, as the node bus's sender (its one reader) asks for it: insert colors
LED_SENDER, LED_DATA = "_Z43node_board_device_led_send_changed_led_datav", "_Z23get_led_render_data_ptrt"
#: PAD-2545, quiet hours: the calls that set the amplifiers (the player's volume, 0 to 63), the knocker, and the shaker
#: under the two names it has (WWE WrestleMania Pro, Can Crusher and Primus have none)
QUIET_HOOKS = ("_Z33sys_sound_set_main_hdw_volume_pdih=pad_vol_main",
               "_Z35sys_sound_set_center_hdw_volume_pdih=pad_vol_center",
               "_Z35sys_sound_set_master_hdw_volume_pdih=pad_vol_master",
               "_Z24sys_knocker_fire_knocker17knocker_request_thj=pad_knocker")
SHAKERS = ("_Z29shaker_request_per_adjustmentj", "_Z56shaker_motor_shake_if_adjustment_value_is_higher_or_sameji")
#: PAD-2575, the score feed (tools/padvm/s1/s1_scorefeed.h): what it reads the scores with and sends them through
FEED_NAMES = ("_Z28sys_player_get_total_playersv", "_Z26sys_score_get_player_scoreh", "time", "open", "write", "close",
              "tcsetattr", "ioctl", "__errno_location")
#: PAD-2645, the players' initials asked for after a game (s1_initials.h): what it calls beside the hooks
ASK_NAMES = ("_Z14sys_proc_sleepj", "_Z24sys_sound_effect_requestt", "hook_hstd_enter_initials_cursor_left_sound",
             "hook_hstd_enter_initials_cursor_right_sound", "hook_hstd_enter_initials_enter_sound", "rename", "read",
             "adjustment_table", "ADJUSTMENT_TABLE_DATA_ENTRY_COUNT", "switch_table_data", "switch_dedicated_table_data",
             "_Z30adj_menu_de_child_proc_featurev")
PANEL_HOOK = "_ZL23sys_display_exec_threadPv:__libc_write=pad_panel_write"
#: the end-of-game step it waits in, a high score going in, and the operator menu's feature adjustments with one more row
_ADJ_MENU = "_Z39sys_test_adj_menu_de_child_proc_genericPtttttt"
#: PAD-2689: what the recorder on a real card is linked to (s1_rec.h)
REC_NAMES = ("mkdir", "lseek", "rename", "nanosleep", "read", "getpid", "pthread_mutex_lock", "pthread_mutex_trylock",
             "pthread_mutex_unlock", "pthread_attr_init", "pthread_attr_setinheritsched", "pthread_attr_setschedpolicy",
             "pthread_attr_setschedparam", "pthread_create", "_Z46sys_line_status_get_power_loss_in_progress_pdiv")
#: the operator's menu opening (by the program's age) and closing, marked in that record
TEST_START = ("_Z24sys_test_start_test_modev", "_Z24sys_test_start_test_modet")
TEST_FINISH = "_Z25sys_test_finish_test_modev"
ASK_HOOKS = ("_Z27sys_hstd_do_hstd_processingv=pad_hstd",
             "_Z26sys_hstd_insert_high_scorePK10hs_table_sjPK11hse_table_shPKc=pad_hstd_insert",
             "_Z30adj_menu_de_child_proc_featurev:%s=pad_adj_menu" % _ADJ_MENU,
             _ADJ_MENU + ":_Z29sys_table_get_table_entry_ptrPK7table_sj=pad_adj_entry",
             _ADJ_MENU + ":_Z24sys_adjustment_get_valuet=pad_adj_get",
             _ADJ_MENU + ":_Z32sys_adjustment_get_default_valuet=pad_adj_default",
             _ADJ_MENU + ":_Z24sys_adjustment_set_valueti=pad_adj_set")
#: a program that opens the USB serial port itself (KISS, for its topper) can't share it
FEED_PORT_TAKEN = b"/dev/ttyUSB"
PADVM = os.path.join(_REPO, "tools", "padvm")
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
        raw = f.read()
    names = set(s1grow.symbols(raw))
    if SCORE64 not in names and SCORE32 not in names:
        raise Spike1VideoModeError("this game program has no score call PAD knows (%s / %s)" % (SCORE64, SCORE32))
    pdi = PACK4 not in names                    # WWE LE: the packer inlined into show_buffers_pdi
    if pdi and not (SHOW_PDI in names and PACKED in names):
        raise Spike1VideoModeError("this game program has no DMD packer PAD knows (%s / %s)" % (PACK4, SHOW_PDI))
    return {"score32": SCORE64 not in names, "no_plunger": PLUNGER not in names, "pdi_pack": pdi,
            "transfer": TRANSFER in names, "led4": LED4 in names, "ball_save": BALL_SAVE in names,
            "pause": PAUSE in names, "colour": LED_SENDER in names and LED_DATA in names,
            "quiet": all(h.split("=")[0] in names for h in QUIET_HOOKS),
            "feed": all(n in names for n in FEED_NAMES) and FEED_PORT_TAKEN not in raw,
            "ask": _ask_row_type(raw, s1grow),
            "rec": all(n in names for n in REC_NAMES),
            "panel": all(n in names for n in PANEL_HOOK.split("=")[0].split(":")),
            "test_menu": next((i for i, n in enumerate(TEST_START, 1) if n in names and TEST_FINISH in names), 0),
            "shaker": next((i for i, n in enumerate(SHAKERS, 1) if n in names), 0)}


def _ask_row_type(raw, s1grow):
    """PAD-2645: the type number this program gives a plain ON / OFF row of its operator menu, read from its ALLOW HIGH
    SCORES row, or 0 when the program can't ask the players for their initials."""
    names = s1grow.symbols(raw)
    need = ASK_NAMES + tuple(n for h in ASK_HOOKS + (PANEL_HOOK,) for n in h.split("=")[0].split(":") if n != "__libc_write")
    if any(n not in names for n in need):
        return 0
    segs = [p for p in s1grow.phdrs(raw) if p[1] == 1]

    def at(addr, n):
        for _at, _t, off, va, filesz in (p[:5] for p in segs):
            if va <= addr and addr + n <= va + filesz:
                return raw[off + addr - va:off + addr - va + n]
        return b""

    def word(addr):
        b = at(addr, 4)
        return int.from_bytes(b, "little") if len(b) == 4 else 0
    rows, count = word(names["adjustment_table"]), word(names["ADJUSTMENT_TABLE_DATA_ENTRY_COUNT"])
    if "adjustment_table_data" in names:
        rows = names["adjustment_table_data"]
    for i in range(min(count, 1000)):
        text = word(word(rows + i * 32 + 24))               # each language's name, English first
        if text and at(text, 18) == b"ALLOW HIGH SCORES\0":
            return int.from_bytes(at(rows + i * 32 + 28, 2), "little")
    return 0


def data_header(slug, title, pack, set_blob, band_top, bands, pay, wire, var=None, rules=False, feed=None):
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
             "#define S1_VIDEO %d" % int(bool(pack)), "#define S1_RULES %d" % int(bool(rules)),
             "#define S1_LED4 %d" % int(bool((var or {}).get("led4"))),
             "#define S1_BALL_SAVE %d" % int(bool((var or {}).get("ball_save"))),
             "#define S1_PAUSE %d" % int(bool((var or {}).get("pause"))),
             "#define S1_COLOUR %d" % int(bool((var or {}).get("colour"))),
             "#define S1_QUIET %d" % int(bool((var or {}).get("quiet"))),
             "#define S1_SHAKER %d" % int((var or {}).get("shaker") or 0),
             "#define S1_SCOREFEED %d" % int(bool(feed)),
             "#define S1_REC %d" % int(bool((var or {}).get("rec"))),
             "#define S1_TEST_MENU %d" % int((var or {}).get("test_menu") or 0),
             "#define S1_FEED_INITIALS %d" % int(bool((feed or {}).get("initials"))),
             "#define S1_FEED_LIVE %d" % int(bool((feed or {}).get("live"))),     # PAD-2669
             # PAD-2736: the names and handicaps come back with the live feed, where the panel's own write is ours too
             "#define S1_NAMES %d" % int(bool((feed or {}).get("live") and (var or {}).get("panel"))),
             "#define S1_FEED_ROW_TYPE %d" % int((var or {}).get("ask") or 0),
             *((feed or {}).get("sounds") or "").splitlines(),      # PAD-2695: what the initials page plays
             *((feed or {}).get("lights") or "").splitlines(),      # PAD-2700: and what its lamps do
             '#define S1_FEED_GAME "%s"' % _c_json((feed or {}).get("game")),
             '#define S1_FEED_PORT "%s"' % _c_json((feed or {}).get("port")),
             "#define S1_PACK " + (_c_bytes(pack) if pack else "{0}"),
             "#define S1_SET " + (_c_bytes(set_blob) if set_blob else "{0}")]
    return "\n".join(lines) + "\n"


def _c_json(text):
    """*text* as the inside of a C string that is itself the inside of a JSON string: plain printable ASCII."""
    return "".join(c for c in str(text or "") if " " <= c <= "~" and c not in '"\\%?')[:60]


#: PAD-2119: the toolchain with no zig here - PAD-Runtime's (and the Mac/Linux toolbox's) ARM gcc and GNU ld, which
#: every install has for the Chicago Gaming mod build (plugins/cgc/mods.py), run through the executor
GCC, GNU_LD = "arm-linux-gnueabihf-gcc", "arm-linux-gnueabihf-ld"
GCC_FLAGS = ["-mcpu=arm926ej-s", "-marm", "-mfloat-abi=soft", "-ffreestanding", "-fno-builtin", "-fno-pic", "-fno-pie",
             "-fno-stack-protector", "-fno-asynchronous-unwind-tables", "-fno-unwind-tables", "-O2", "-std=gnu11"]


def toolchain():
    """"zig" when zig is here (the wheel, $VM_ZIG or PATH: the toolchain PAD-1677 proved), else "gcc" (the
    executor's). $PAD_S1_CC picks one."""
    want = os.environ.get("PAD_S1_CC", "")
    if want in ("zig", "gcc"):
        return want
    from ...core.video_mode.engine import build as EB
    return "zig" if EB.zig() else "gcc"


class _Chain:
    """Compiles and links the runtime for the game's CPU with :func:`toolchain`'s compiler."""

    def __init__(self, kind=None, executor=None):
        self.kind = kind or toolchain()
        if self.kind == "zig":
            from ...core.video_mode.engine import build as EB
            self.zig = EB.zig()
            if not self.zig:
                raise Spike1VideoModeError("zig is not here to build the video mode with")
        else:
            from ...core.executor import create_executor
            self.ex = executor or create_executor()

    def x(self, path):
        return path if self.kind == "zig" else self.ex.to_exec_path(path)

    def cc(self, src, obj, incs):
        inc = [a for i in incs for a in ("-I", self.x(i))]
        if self.kind == "zig":
            self._host(self.zig + ["cc"] + CFLAGS + inc + ["-c", src, "-o", obj])
        else:
            self._exec([GCC] + GCC_FLAGS + inc + ["-c", self.x(src), "-o", self.x(obj)])

    def ld(self, args):
        if self.kind == "zig":
            self._host(self.zig + ["ld.lld"] + args)
        else:
            self._exec([GNU_LD] + args)

    @staticmethod
    def _host(argv):
        kw = {"creationflags": 0x08000000} if os.name == "nt" else {}       # CREATE_NO_WINDOW
        r = subprocess.run(argv, capture_output=True, text=True, **kw)
        if r.returncode:
            raise Spike1VideoModeError("the video mode did not build: %s" % (r.stderr or r.stdout).strip()[-600:])

    def _exec(self, argv):
        import shlex
        from ...core.executor import CommandError
        try:
            self.ex.run(" ".join(shlex.quote(a) for a in argv), timeout=300)
        except CommandError as e:
            raise Spike1VideoModeError("the video mode did not build: %s" % str(e).strip()[-600:]) from None


def practice_gates(rules):
    """The calls of the game's own modes' starts *rules* asks to be turned (tools/padvm/s1/practice_modes.py)."""
    return [ln[len("/* S1P_GATE "):-3].strip() for ln in rules.splitlines() if ln.startswith("/* S1P_GATE ")]


def build(folder, doc, out_dir, slug, title, game_elf=None, log=None, chain=None, rules=None,
          feed=None):
    """Grow ``game_elf`` (the title's stock game program) by the video mode ``slug`` into ``out_dir/game``, with
    ``out_dir/padvm/`` for its files. Returns a summary (also the files ``host_files`` would name: none here).

    PAD-2162: ``rules`` (core/padrules.py's ``data_h`` text) adds the custom modes; ``doc`` None leaves the video mode
    out, for a card with custom modes alone. PAD-2575: ``feed`` (``{"game", "port"}``, :func:`feed_names`) adds the
    score feed, which needs neither, nor a switch map; its ``"initials"`` (PAD-2645) asks the players first, with
    ``"sounds"`` and ``"swaps"`` from :func:`.spike1_initials_sounds.defines` (PAD-2695)
    and ``"lights"`` from :func:`.spike1_initials_lights.defines` (PAD-2700)."""
    from ...core.video_mode import dots as DT
    from . import video_mode_build as VMB
    sys.path.insert(0, os.path.join(_REPO, "tools", "padvm"))
    import s1grow
    say = log or (lambda *a, **k: None)
    game_elf = game_elf or os.environ.get("PAD_S1_GAME")
    if not game_elf or not os.path.isfile(game_elf):
        raise Spike1VideoModeError("no Spike 1 game program to grow (%s)" % game_elf)
    if doc is None and not rules and not feed:
        raise Spike1VideoModeError("nothing to grow: no video mode, no custom modes and no score feed")
    from . import spike1_early
    if title == spike1_early.KEY:
        if doc is not None:
            raise Spike1VideoModeError(NO_DISPLAY)
        return spike1_early.build(out_dir, title, game_elf, rules, chain, log)
    wire = wiring(title) if doc is not None or rules else NO_WIRING
    if doc is not None:
        comp, font_files = VMB.compile_for_machine(folder, doc)
        if not comp.ok:
            raise Spike1VideoModeError("video mode %s cannot go on the machine: %s" % (slug, "; ".join(comp.problems[:6])))
        blob = DT.set_blob(DT.picture_set(VMB.pictures(folder, doc, comp, font_files)))
        band_top, bands = DT.band_top(doc), DT.phase_bands(doc, comp.names.get("phases"))
        pays = doc.get("pays") or {}
        pay = (int(pays.get("score_scale", 1) or 1), int(pays.get("floor", 0) or 0))
        pack, name = comp.pack, doc.get("title") or slug
    else:
        blob, band_top, bands, pay, pack, name = b"", 0, [], (1, 0), b"", slug
    work = os.path.join(out_dir, "build")
    os.makedirs(work, exist_ok=True)
    var = variant(game_elf)
    if feed and not var["feed"]:
        raise Spike1VideoModeError(NO_FEED)
    asks = bool((feed or {}).get("initials"))
    if asks and not var.get("ask"):
        raise Spike1VideoModeError(NO_INITIALS)
    with open(os.path.join(work, "s1_data.h"), "w", encoding="utf-8", newline="\n") as f:
        f.write(data_header(slug, name, pack, blob, band_top, bands, pay, wire, var, rules=bool(rules), feed=feed))
    if rules:
        with open(os.path.join(work, "padrules_data.h"), "w", encoding="utf-8", newline="\n") as f:
            f.write(rules)
    chain = chain or _Chain()
    objs = []
    for src in (os.path.join(S1_DIR, "padvm_s1.c"), os.path.join(ENGINE, "vm_engine.c"), os.path.join(ENGINE, "vm_dots.c")):
        o = os.path.join(work, os.path.splitext(os.path.basename(src))[0] + ".o")
        chain.cc(src, o, [ENGINE, work, PADVM])
        objs.append(o)
    blob_elf = os.path.join(work, "padvm_s1.elf")
    os.makedirs(os.path.join(out_dir, "padvm"), exist_ok=True)
    hooks = [h for h in HOOKS if not (var["no_plunger"] and h.startswith(PLUNGER + "="))]
    if var.get("pdi_pack"):
        hooks = [SHOW_PDI + "=pad_show_pdi" if h.startswith(PACK4 + "=") else h for h in hooks]
    if var.get("transfer"):
        hooks.append(TRANSFER + "=pad_transfer")
    if rules:
        hooks.extend(RULES_HOOKS)
        if "#define S1_CAPTIONS " in rules:
            hooks.append(CAPTIONS_HOOK)
        if var.get("colour"):
            hooks.append("%s:%s=pad_led_data" % (LED_SENDER, LED_DATA))
        if var.get("quiet"):
            hooks.extend(QUIET_HOOKS)
            if var.get("shaker"):
                hooks.append(SHAKERS[var["shaker"] - 1] + "=pad_shaker")
    if rules and "#define S1_PRACTICE 1" in rules:            # PAD-2745
        hooks.extend(h for h in PRACTICE_HOOKS if not (asks and h.startswith("_Z27sys_hstd_do")))
        hooks.extend(practice_gates(rules))
    if asks:
        hooks.extend(ASK_HOOKS)
        if feed.get("swaps") and CAPTIONS_HOOK not in hooks:   # PAD-2695
            hooks.append(CAPTIONS_HOOK)
    if (asks or (var["panel"] and (var["rec"] or (feed or {}).get("live")))) and PANEL_HOOK not in hooks:
        hooks.append(PANEL_HOOK)
    if var["rec"] and var["test_menu"]:
        hooks += [TEST_START[var["test_menu"] - 1] + "=pad_test_start", TEST_FINISH + "=pad_test_finish"]
    try:                                                    # s1grow says what it cannot do by SystemExit
        s1grow.link(objs, game_elf, s1grow.base_for(game_elf, BASE), blob_elf, run=chain.ld,
                    gnu=chain.kind == "gcc", x=chain.x)
        r = s1grow.grow(game_elf, blob_elf, hooks, os.path.join(out_dir, "game"))
    except SystemExit as e:
        raise Spike1VideoModeError(str(e).replace("s1grow: ", "")) from None
    say((("Video mode %s" if pack else "Custom modes (%s)" if rules else "Score feed (%s)") + ": grown into %s's game program at %#x (%d bytes, %d in "
         "memory, built with %s); calls retargeted: %s") % (slug, title, r["base"], r["size"], r["memsz"], chain.kind, r["calls"]))
    r.update({"files": ["game"], "pack": pack, "rules": bool(rules), "feed": bool(feed), "dots_set": blob, "band_top": band_top, "bands": bands,
              "wiring": wire, "pack_bytes": len(pack),
              "pictures": len(DT.read_set(blob)) if blob and hasattr(DT, "read_set") else 0})
    return r


#: PAD-2575: a card with the score feed alone reads no switch
NO_WIRING = {"left": (-1, 0), "right": (-1, 0), "action": (-1, 0), "hold": (-1, 0), "hide": [], "ends": []}
#: a game the score feed can't go on
NO_FEED = ("The score feed can't go on this game: KISS uses the USB serial port for its topper, and Transformers The Pin "
           "has no such port. Untick Score feed on the Network tab to write the card.")
#: a game program without the parts the players' initials need
NO_INITIALS = ("This game can't ask the players for their initials. Untick \"Ask players for their initials\" on the "
               "Network tab to write the card. The scores are still sent.")


def feed_names(card_path):
    """PAD-2575: ``{"game", "port"}``, the names the score feed's reports carry, from the card's own index: "Ghostbusters
    LE/Premium 1.17" and "ghostbusters_le 1.17". A card with no index of its own goes by its file name."""
    from . import machine_info as MI
    index = _index_name(card_path)
    info = MI.release_info(index)
    if not info:
        key = os.path.splitext(os.path.basename(card_path or ""))[0]
        return {"game": key, "port": key.lower()}
    name = " ".join(w for w in (info["title"], info["edition"].replace(" / ", "/")) if w)
    return {"game": "%s %s" % (name, info["build"]), "port": "%s %s" % (info["key"], info["build"])}


def card_build(card_path):
    """PAD-2578: ``(game, version)`` of a Spike 1 card image by its own index ("primus", "1.03.0"), or by its file name
    on Stern's first Spike 1 card, which has none; None for any other card."""
    from . import formats
    from . import machine_info as MI
    parts = formats.parse_mbr_partitions(card_path)
    # parity: dispatch, only a Spike 1 card is read here
    if not (formats.is_spike1_card_parts(parts) or formats.is_spike1_early_parts(parts)):
        return None
    got = (MI.parse_sidx(_index_name(card_path))
           or MI.parse_sidx(os.path.splitext(os.path.basename(card_path))[0].replace(".", "_") + ".sidx"))
    return (got[0], ".".join(["%d" % got[1][0], "%02d" % got[1][1]] + ["%d" % n for n in got[1][2:]])) if got else None


def _index_name(card_path):
    """The file name of the card's own ``/spk/index`` record, or ``""``."""
    from . import sidx as sidx_mod
    from . import spike1 as S1C
    from .formats import spike1_linux_partitions
    try:
        with open(S1C._lp(card_path), "rb") as disk:
            reader = S1C.locate_assets(disk, spike1_linux_partitions(card_path))[0]
            return (sidx_mod.find_sidx(reader)[0] or "").rsplit("/", 1)[-1]
    except Exception:                                   # noqa: BLE001 - only the report's name for the game
        return ""


def _feed_on(assets_dir):
    from . import spike1_score_feed
    return spike1_score_feed.wanted(assets_dir)


def _asks(assets_dir):
    from . import spike1_score_feed
    return spike1_score_feed.initials_on(assets_dir)


def _live(assets_dir):
    """PAD-2669: the "Also during the game" tick."""
    from . import spike1_score_feed
    return spike1_score_feed.live_on(assets_dir)


#: a video mode on Transformers The Pin
NO_DISPLAY = "Transformers The Pin has no dot display, so it can't play a video mode."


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
    from . import spike1_early
    if spike1_early.on_early(parts):
        return spike1_early.write_program(card_path, grown_game, say)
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


# -- the Spike 1 Write (PAD-2119) ------------------------------------------------------------------------------------
#: where a project keeps its video modes: ``<project>/modes/<slug>/video_mode.json``, as the Video Modes tab saves them
MODES_DIR = "modes"


def project_mode(assets_dir):
    """``(slug, folder)`` of the video mode a Write puts on the card: the first by name, as on Chicago Gaming's (one
    plays on a card); None when the project has none."""
    from ...core.video_mode import document as D
    root = os.path.join(assets_dir or "", MODES_DIR)
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return None
    for slug in names:
        md = os.path.join(root, slug)
        if not slug.startswith(".") and os.path.isfile(os.path.join(md, D.FILE_NAME)):
            return slug, md
    return None


def title_for(card_name, game_dir=""):
    """The title's switch map (``titles()``) for a card: by its file name, as the emulator picks one
    (``GOT_LE-1_37.iso`` -> GOT_LE), else by its game folder; "" when PAD has none."""
    have = {t.lower(): t for t in titles()}
    stem = os.path.basename(card_name or "")
    for cand in (stem.rsplit("-", 1)[0] if "-" in stem else os.path.splitext(stem)[0], game_dir or ""):
        if cand.lower() in have:
            return have[cand.lower()]
    return ""


def _card_game(card_path):
    """``(game program bytes, its folder on the card)``."""
    from . import spike1 as S1C
    from .formats import spike1_linux_partitions
    parts = spike1_linux_partitions(card_path)
    if not parts:
        raise Spike1VideoModeError("no ext partitions found in the card image")
    from . import spike1_early
    if spike1_early.on_early(parts):
        return spike1_early.card_program(card_path)
    with open(S1C._lp(card_path), "rb") as disk:
        reader, game_dir, _img, _sp, _sn = S1C.locate_assets(disk, parts)
        node = S1C._find_game_elf_node(reader, game_dir)
        if node is None:
            raise Spike1VideoModeError("no game program found on the card")
        return reader.read_file_bytes(node), game_dir


GROWN_ALREADY = ("This card already has modes in its game program, and this PAD can't take them out again. Pick the "
                 "original card, without modes, to build from.")


class _Spike1:                                          # what the carrier asks of a maker, without the app's
    key, current_era = "stern", "spike1"


def _stock_of(card_path, raw):
    """The SHA-256 of the maker's program the card's *raw* (its modes taken out) comes from: *raw*'s own, unless the
    project on the card says which one its text was changed in (PAD-2533)."""
    import hashlib
    from ...core import project_carrier as PC
    now = hashlib.sha256(raw).hexdigest()
    man = PC.peek(_Spike1, card_path)
    rec = man.get("program") if isinstance(man, dict) else None
    if isinstance(rec, dict) and rec.get("now") == now and isinstance(rec.get("stock"), str):
        return rec["stock"]
    return now


def card_program(card_path):
    """``(program without PAD's modes, its folder, SHA-256 of the maker's program it comes from, whether it had
    modes)`` of a card, which may be one PAD wrote modes on (:mod:`.spike1_undo`)."""
    from . import spike1_undo
    raw, folder = _card_game(card_path)
    game, stock = spike1_undo.undone(raw)
    return game, folder, stock or _stock_of(card_path, raw), bool(stock)


def _is_grown(game):
    """Is there no program header left to put modes in? True for a card an older PAD put modes on."""
    if PADVM not in sys.path:
        sys.path.insert(0, PADVM)
    import s1grow
    try:
        heads = s1grow.phdrs(game)
    except Exception:                                   # noqa: BLE001 - not a program: the build says so
        return False
    return bool(heads) and not any(h[1] == s1grow.PT_GNU_STACK for h in heads)


def take_modes_off(card_path, assets_dir, log=None):
    """A project restored from a card with modes, and with none now: the written card *card_path* gets its game program
    back without them. Returns whether it did. A project that never had the card's modes leaves them on."""
    from ...core import pad_temp, project_carrier as PC, staged_changes
    from . import spike1_undo
    say = log or (lambda *a, **k: None)
    try:
        raw, _folder = _card_game(card_path)
    except Spike1VideoModeError:                        # no program PAD knows: nothing of PAD's in it either
        return False
    game, stock = spike1_undo.undone(raw)
    if not stock:
        return False
    if not staged_changes.load(assets_dir).get(PC.CAME_WITH_MODES):
        say("The card's own modes stay on it.")
        return False
    import shutil
    work = pad_temp.mkdtemp(prefix="pad_s1_vmode_")
    try:
        out = os.path.join(work, "game")
        with open(out, "wb") as f:
            f.write(game)
        write_card(card_path, out)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    say("The project has no modes any more, so the ones on the card came off.")
    return True


def _custom_modes(card_path, game=None, stock=""):
    """PAD-2162: the person's custom modes for the title this card is, checked: ``{"label", "folder", "port",
    "rules", "title"}``, or None when there are none for it.  Raises :class:`Spike1VideoModeError`, in words for the
    person, when the modes do not pass the check or the card's program is not the one they were made for."""
    from .. import padrules_modes as RM
    found = RM.project_modes("s1m", card_path)
    if not found:
        return None
    label, folder = found
    mk = RM.maker("s1m").mk()
    port = mk.load_port(label)
    try:
        if game is not None and not (stock and stock in (port.get("card_sha256"), port.get("program_sha256"))):
            mk._same_program(game, port)
        rules = mk.rules_h(folder, port)
    except mk.Refused as e:
        raise Spike1VideoModeError("The custom modes of %s: %s" % (label, e)) from None
    return {"label": label, "folder": folder, "port": port, "rules": rules, "title": port.get("game", "")}


def _what(cm):
    """What the title's mode folder puts in the game program, for the log."""
    modes = cm and any(fn.endswith(".mode") for fn in os.listdir(cm["folder"]))
    return "Custom modes" if modes else "Play options"


def sync_words(card_path, assets_dir, log=None, progress=None, cancel=None):
    """PAD-2489: the project's words for the captions, put in the title's mode folder when its title.cfg asks for them."""
    from .. import mode_access, padrules_modes as RM
    found = RM.project_modes("s1m", card_path)
    if found:
        mode_access.sync(found[1], log=log, project=assets_dir, title=(RM.maker("s1m"), found[0]), progress=progress,
                         cancel=cancel)


def plan(card_path, assets_dir):
    """What a Write of ``card_path`` with the project ``assets_dir`` does about video modes, (PAD-2162) the person's
    custom modes and (PAD-2575) the score feed, checked before anything is copied: None when the project has none, else
    ``{"slug", "folder", "title", "modes", "what", "feed"}`` (``modes``: the custom modes' label, or "").  Raises
    :class:`Spike1VideoModeError`, in words for the person, when this game cannot take them."""
    pm = project_mode(assets_dir)
    from .. import padrules_modes as RM
    feed = _feed_on(assets_dir)
    if pm is None and not feed and not RM.project_modes("s1m", card_path):
        return None                                    # nothing to grow: the card is not even read
    game, game_dir, stock, _had = card_program(card_path)
    if _is_grown(game):
        raise Spike1VideoModeError(GROWN_ALREADY)
    cm = _custom_modes(card_path, game, stock)
    slug, md = pm if pm is not None else ("", "")
    from . import spike1_early
    if spike1_early.is_early(card_path):
        if pm is not None:
            raise Spike1VideoModeError("%s Move the video mode (%s) out of the project's modes folder to write the card "
                                       "without it." % (NO_DISPLAY, slug))
        if feed:
            raise Spike1VideoModeError(NO_FEED)
        return {"slug": "", "folder": "", "title": spike1_early.KEY, "modes": cm["label"], "what": _what(cm),
                "feed": False}
    title = title_for(card_path, game_dir) or (cm or {}).get("title", "")
    if not title and pm is not None:
        raise Spike1VideoModeError(
            "The project has a video mode (%s), and video modes play on %s, not on this game (%s). Move the mode out "
            "of the project's modes folder to write the card without it." % (slug, ", ".join(titles()), game_dir))
    import tempfile
    fd, tmp = tempfile.mkstemp(prefix="pad_s1_vmode_", suffix=".elf")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(game)
        var = variant(tmp)
    finally:
        os.remove(tmp)
    if feed and not var["feed"]:
        raise Spike1VideoModeError(NO_FEED)
    if feed and not var.get("ask") and _asks(assets_dir):
        raise Spike1VideoModeError(NO_INITIALS)
    return {"slug": slug, "folder": md, "title": title, "modes": cm["label"] if cm else "", "what": _what(cm), "feed": feed}


def write_project_mode(card_path, assets_dir, title=None, log=None, chain=None, source=None):
    """The Write's last step: the project's video mode (:func:`project_mode`) and the person's custom modes (PAD-2162)
    grown into the game program on the written card ``card_path`` (the copy, so with the Text tab's edits in it) and
    the card's ``.sidx`` record rewritten.  *source* is the card the Write started from (the custom modes are the title that card is; the copy
    has its own name and the Text tab's edits).  Returns the slug written (``"modes"`` for custom modes alone,
    ``"scorefeed"`` for the score feed alone, PAD-2575), or None when the project has none of them."""
    from ...core import pad_temp
    from ...core.video_mode import document as D
    pm = project_mode(assets_dir)
    cm = _custom_modes(source or card_path)           # plan() checked the program against the stock card
    feed_on = _feed_on(assets_dir)
    if pm is None and cm is None and not feed_on:
        return None
    from . import spike1_undo
    game, game_dir, stock, _had = card_program(card_path)
    if source:
        stock = card_program(source)[2]                # the copy has the Text tab's edits in it
    doc, slug, md = None, "modes" if cm else "scorefeed", ""
    feed = dict(feed_names(source or card_path), initials=_asks(assets_dir), live=_live(assets_dir)) if feed_on else None
    if pm is not None:
        slug, md = pm
        try:
            doc = D.load(os.path.join(md, D.FILE_NAME))
        except (OSError, ValueError) as e:
            raise Spike1VideoModeError("video mode %s does not load: %s" % (slug, e)) from None
    title = title or title_for(card_path, game_dir) or (cm or {}).get("title", "")
    if not title and (pm or cm):
        raise Spike1VideoModeError("no switch map for this game (%s): video modes play on %s"
                                   % (game_dir, ", ".join(titles())))
    import shutil
    work = pad_temp.mkdtemp(prefix="pad_s1_vmode_")
    try:
        elf = os.path.join(work, "game.stock")
        with open(elf, "wb") as f:
            f.write(game)
        out = os.path.join(work, "vm")
        rules = cm["rules"] if cm else None
        from . import spike1_early
        if cm and title != spike1_early.KEY:            # PAD-2489: this copy's own sounds, a grown image.bin moved some
            from . import spike1_captions
            rules += spike1_captions.table_c(cm["folder"], card_path, log)
        if feed and feed["initials"]:
            from . import spike1_initials_lights, spike1_initials_sounds
            feed["sounds"], feed["swaps"] = spike1_initials_sounds.on_card(assets_dir, card_path, game, log)
            feed["lights"] = spike1_initials_lights.defines(assets_dir, game, log)
        build(md, doc, out, slug, title or game_dir, game_elf=elf, log=log, chain=chain, rules=rules, feed=feed)
        grown = os.path.join(out, "game")
        spike1_undo.attach(grown, game, stock)         # so this card can be written again (PAD-2533)
        write_card(card_path, grown, log=log)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return slug
