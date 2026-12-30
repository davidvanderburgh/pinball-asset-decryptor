#!/usr/bin/env python3
"""mkpbmodes.py - custom rule modes for Pinball Brothers games (PAD-2032; docs/plans/pb_custom_modes.md).

The mode files are the JJP / Spooky ones (tools/jjp_emu/MODES.md), checked by Spooky's checker
(tools/spooky_emu/modes/mkspkmodes.py) against a port report of the game's own program, engine
``freewpc``. The runtime is the PB video-mode preload (tools/padvm/padvm_pbio.c with pbmodes.h): a mode folder
becomes one plain-number file, ``padmodes.cfg``, beside it in the update's ``pad/vm``.

  port <pinprog> <label> <title> <game> <version> [<update name>] [--ref <pinprog with symbols>] [--fast]
       [--vid <vidprog>]
        read the program's own tables (switch, lamp and coil names, its sounds by file name, its own timed modes and
        multiballs) and where its calls and values are: from its symbols, or, for a stripped program (Alien 4.1.2),
        from the same code in a build that kept them; the fonts from its video program -> ports/<label>.json
  places <pinprog> <label> [--ref <pinprog with symbols>]
        PAD-2036: add the lamps' places and the game's own light shows to a port made before them
  check <mode dir> <label>     what is wrong with a mode folder
  cfg <mode dir> <label> <out dir>   write <out dir>/padmodes.cfg
"""
import importlib.util
import json
import os
import re
import shutil
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
PORTS = os.path.join(HERE, "ports")
EXAMPLES = os.path.join(HERE, "examples")
ENGINE = "freewpc"
CFG = "padmodes.cfg"
#: the Network tab's Score feed (PAD-2120, pinball_decryptor/plugins/pb/score_feed.py): the runtime posts each game's
#: scores to the owner's server
FEED_CFG = "scorefeed.cfg"
BUTTONS_CFG = "buttons.cfg"        # PAD-2373: the remote buttons' switches, read by padvm/pb_buttons.h
LIGHTS_FILE = "lights.show"                    # PAD-2139: the light shows (pinball_decryptor/plugins/maker_lights.py)

_MS = []


def ms():
    """Spooky's checker (mkspkmodes), loaded once."""
    if not _MS:
        spec = importlib.util.spec_from_file_location("pad_mkspkmodes", os.path.join(TOOLS, "spooky_emu", "modes",
                                                                                     "mkspkmodes.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _MS.append(mod)
    return _MS[0]


#: the keys the PB runtime does not run (pbmodes.h); the checker adds penalty (a mode here can only add points), and
#: video_mode, in_place_of and start_hold where a title has no place for them, itself
KEYS_NOT_HERE = []
START_EVENTS = ["ball_start", "first_ball", "valid_playfield", "last_ball", "ball_saved", "extra_ball",
                "multiball_end"]                          # PAD-2366: the last four
EV_BITS = {"ball_start": 1, "first_ball": 2, "valid_playfield": 4, "last_ball": 8, "ball_saved": 16,
           "extra_ball": 32, "multiball_end": 64}
#: what the runtime calls and reads (pbmodes.h's `addr` names -> the game's own symbols)
FUNCS = {"score": "score_long_unmultiplied", "sound": "sound_send", "sol": "sol_request_async",
         "lamp_set": "lamp_set_mode"}
VARS = {"in_game": "in_game", "in_tilt": "in_tilt", "in_bonus": "in_bonus", "player_up": "player_up",
        "ball_up": "ball_up", "valid_playfield": "valid_playfield", "scores": "scores"}
#: PAD-2034: the balls, ball save, coil holds, music and lamp colours (pbmodes.h's names -> the game's symbols)
MORE = {"ball_set": "set_ball_count", "save_add": "ballsave_add_time", "tm_running": "timed_mode_running_p",
        "ball_save_mode": "ball_save_mode", "live_balls": "live_balls", "sol_general": "pinio_sol_start_general",
        "sol_stop": "pinio_sol_stop", "music_off": "music_disable", "music_on": "music_enable",
        "lamp_colors": "lamp_color_data", "leff_modes": "leff_modes", "leff_colors": "leff_color_data"}


class Refused(Exception):
    pass


def fnv64(b):
    h = 14695981039346656037
    for c in b:
        h ^= c
        h = (h * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return h


def _sections(data):
    """{name: bytes} of an ELF64 program's sections ({} when it is not one)."""
    import struct
    if data[:4] != b"\x7fELF" or data[4] != 2:
        return {}
    shoff, = struct.unpack_from("<Q", data, 0x28)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", data, 0x3A)
    if not shoff or shstrndx >= shnum:
        return {}
    sh = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * shentsize) for i in range(shnum)]
    strs = sh[shstrndx][4]
    got = {}
    for name, _t, _f, _a, off, size, *_ in sh:
        got.setdefault(data[strs + name:data.index(b"\0", strs + name)], data[off:off + size])
    return got


def section(data, name):
    """One section's bytes, or None."""
    return _sections(data).get(name)


def text_id(data):
    """(size, fnv) of the program's code, strings and tables (its .text, .rodata and .data, in that order), or None.
    The emulator gives the program another loader path (patchelf), which changes the file but none of these, so the
    runtime also knows its program by them."""
    got = _sections(data)
    if any(n not in got for n in TEXT_ID_SECTIONS):
        return None
    body = b"".join(got[n] for n in TEXT_ID_SECTIONS)
    return len(body), fnv64(body)


TEXT_ID_SECTIONS = (b".text", b".rodata", b".data")


# ============================================================================ reading a program
class Prog:
    def __init__(self, data):
        from elftools.elf.elffile import ELFFile
        import io
        self.data = data
        self.elf = ELFFile(io.BytesIO(data))
        self.pie = self.elf["e_type"] == "ET_DYN"
        self.sym = {}
        st = self.elf.get_section_by_name(".symtab")
        if st is not None:
            for s in st.iter_symbols():
                if s.name and s["st_value"]:
                    self.sym[s.name] = (s["st_value"], s["st_size"])
        self.segs = [(seg["p_vaddr"], seg["p_offset"], seg["p_filesz"]) for seg in self.elf.iter_segments()
                     if seg["p_type"] == "PT_LOAD"]
        tx = self.elf.get_section_by_name(".text")
        self.text, self.text_at = tx.data(), tx["sh_addr"]

    def off(self, va):
        for v, o, n in self.segs:
            if v <= va < v + n:
                return o + va - v
        return None

    def read(self, va, n):
        o = self.off(va)
        return None if o is None else self.data[o:o + n]

    def q(self, va):
        b = self.read(va, 8)
        return struct.unpack("<Q", b)[0] if b and len(b) == 8 else 0

    def cstr(self, va):
        o = self.off(va) if va else None
        if o is None:
            return ""
        e = self.data.find(b"\0", o)
        return self.data[o:e].decode("latin-1")

    def code(self, va, n):
        return self.text[va - self.text_at:va - self.text_at + n]


def _insns(prog, va, n):
    from capstone import Cs, CS_ARCH_X86, CS_MODE_64
    md = Cs(CS_ARCH_X86, CS_MODE_64)
    md.detail = True
    return list(md.disasm(prog.code(va, n), va))


def _ref(i):
    """The address an instruction's memory operand names: RIP-relative in a position-independent program."""
    from capstone.x86 import X86_OP_MEM, X86_REG_RIP
    for op in i.operands:
        if op.type == X86_OP_MEM:
            if op.mem.base == X86_REG_RIP:
                return i.address + i.size + op.mem.disp
            return op.mem.disp & 0xFFFFFFFF
    return None


# ---------------------------------------------------------------------------- a stripped program, by a reference build
# A stripped program (Alien 4.1.2) is built by a newer compiler than the build that kept its symbols (4.1.1), so its
# code bytes differ: nothing is found by byte patterns. Each address is found instead by a fact both builds share -
# a table of the same strings, the same free-timer number, the same shape of a tiny function, the same data layout -
# and each finder refuses unless exactly one place fits.
def _funcs(prog):
    """[(address, size)] of the program's functions, from its .eh_frame (kept when the symbols are stripped)."""
    if not hasattr(prog, "_funcs"):
        out = set()
        if prog.elf.get_section_by_name(".eh_frame") is not None:
            for e in prog.elf.get_dwarf_info().EH_CFI_entries():
                if hasattr(e, "cie") and "initial_location" in e.header:
                    va, n = e.header["initial_location"], e.header["address_range"]
                    if prog.text_at <= va < prog.text_at + len(prog.text):
                        out.add((va, n))
        prog._funcs = sorted(out)
    return prog._funcs


def _xrefs(prog):
    """({callee: [caller function]}, {address: [(function, instruction)]}) of every function's code."""
    if not hasattr(prog, "_xrefs"):
        from capstone import Cs, CS_ARCH_X86, CS_MODE_64
        from capstone.x86 import X86_OP_IMM
        md = Cs(CS_ARCH_X86, CS_MODE_64)
        md.detail = True
        calls, refs = {}, {}
        for va, n in _funcs(prog):
            for i in md.disasm(prog.code(va, n), va):
                x = _ref(i)
                if x:
                    refs.setdefault(x, []).append((va, i.address))
                for op in i.operands:
                    if op.type == X86_OP_IMM:
                        v = op.imm & 0xFFFFFFFFFFFFFFFF
                        if i.mnemonic in ("call", "jmp"):
                            calls.setdefault(v, []).append(va)
                        elif v >= 0x400000:
                            refs.setdefault(v, []).append((va, i.address))
        prog._xrefs = (calls, refs)
    return prog._xrefs


def _size(prog, va):
    for v, n in _funcs(prog):
        if v == va:
            return n
    raise Refused("0x%x is not the start of a function" % va)


def _va(prog, off):
    for v, o, n in prog.segs:
        if o <= off < o + n:
            return v + off - o
    return None


def _string_vas(prog, s):
    out = []
    if s:
        for m in re.finditer(re.escape(b"\0" + s.encode("latin-1") + b"\0"), prog.data):
            v = _va(prog, m.start() + 1)
            if v:
                out.append(v)
    return out


def _pointers_to(prog, va):
    return [x for x in (_va(prog, m.start()) for m in re.finditer(re.escape(struct.pack("<Q", va)), prog.data)) if x]


def _table_by_strings(ref, tgt, ref_va, count, stride, what):
    """The address in *tgt* of a table of string pointers (every *stride* bytes) like *ref*'s at *ref_va*: each name
    *tgt* holds once, pointed to once, votes for where entry 0 is; most of them must agree."""
    votes, asked = {}, 0
    for k in range(count):
        nm = ref.cstr(ref.q(ref_va + stride * k))
        vs = _string_vas(tgt, nm)
        if len(vs) != 1:
            continue
        ps = _pointers_to(tgt, vs[0])
        if len(ps) != 1:
            continue
        asked += 1
        votes[ps[0] - stride * k] = votes.get(ps[0] - stride * k, 0) + 1
    if not votes:
        raise Refused("%s: none of its names is in the stripped program" % what)
    best = max(votes, key=votes.get)
    if votes[best] * 4 < asked * 3:
        raise Refused("%s: its names in the stripped program do not agree where the table is" % what)
    if not _xrefs(tgt)[1].get(best):
        raise Refused("%s: no code of the stripped program uses the table at 0x%x" % (what, best))
    return best


def _audio_lookup(ref, tgt):
    """(audio_lookup, entry size) of *tgt*: the one function using the sound table (found by its file names) that
    starts by comparing the sound number with the last one (cmp edi, <last>), as the reference's does."""
    rl = ref.sym["audio_lookup"][0]
    rt, rc = _sound_table(ref, rl)
    entry = ref.sym["audio_object_table"][1] // rc
    table = _table_by_strings(ref, tgt, rt, rc, entry, "audio_object_table")
    hits = set()
    for f, _ in _xrefs(tgt)[1].get(table, []):
        ins = _insns(tgt, f, 16)
        if ins and ins[0].mnemonic == "cmp" and ins[0].op_str.startswith("edi,"):
            hits.add(f)
    if len(hits) != 1:
        raise Refused("audio_lookup: %d functions of the stripped program look like it" % len(hits))
    lookup = hits.pop()
    if _sound_table(tgt, lookup)[0] != table:
        raise Refused("audio_lookup: it does not index the sound table")
    return lookup, entry


def _after_call(prog, va, n, callee):
    """The instruction after *va*'s call of *callee*."""
    ins = _insns(prog, va, n)
    for k, i in enumerate(ins[:-1]):
        if i.mnemonic == "call" and i.operands[0].imm == callee:
            return ins[k + 1]
    return None


def _sound_send(ref, tgt, lookup):
    """sound_send of *tgt*: the one caller of audio_lookup that tests the found entry's type as the reference's does
    (cmp dword [rax + 0x1c], 1: music)."""
    want = _after_call(ref, *ref.sym["sound_send"], ref.sym["audio_lookup"][0])
    if want is None or want.mnemonic != "cmp":
        raise Refused("sound_send: the reference's does not test the sound it looks up")
    hits = set()
    for f in set(_xrefs(tgt)[0].get(lookup, [])):
        i = _after_call(tgt, f, _size(tgt, f), lookup)
        if i is not None and i.mnemonic == want.mnemonic and i.op_str == want.op_str:
            hits.add(f)
    if len(hits) != 1:
        raise Refused("sound_send: %d callers of audio_lookup test the sound as it does" % len(hits))
    return hits.pop()


def _by_own_number(ref, tgt, name, sections=(".freetimer", ".flag", ".globalflag")):
    """*name* of *tgt*: the one function using the same free timer (or flag) number that only *name* uses in the
    reference; the numbers are addresses in sections both builds lay out the same."""
    secs = {}
    for p in (ref, tgt):
        for sn in sections:
            sec = p.elf.get_section_by_name(sn)
            if sec is not None:
                secs.setdefault(sn, []).append((sec["sh_addr"], sec["sh_size"]))
    va = ref.sym[name][0]
    rrefs = _xrefs(ref)[1]
    for sn, both in secs.items():
        if len(both) != 2 or both[0] != both[1]:
            continue
        lo, size = both[0]
        for x, uses in sorted(rrefs.items()):
            if lo <= x < lo + size and set(f for f, _ in uses) == {va}:
                hits = set(f for f, _ in _xrefs(tgt)[1].get(x, []))
                if len(hits) == 1:
                    return hits.pop()
    raise Refused("%s: no number of its own is used by one function of the stripped program" % name)


def _shape(prog, va, n):
    """A function's instructions with every address left out."""
    return tuple(re.sub(r"0x[0-9a-f]{5,}", "X", "%s %s" % (i.mnemonic, i.op_str)) for i in _insns(prog, va, n))


def _by_shape(ref, tgt, name):
    """*name* of *tgt*, a tiny function (lamp_set_mode: store a lamp's mode in its table): of the functions of the
    same shape in both programs, the one whose table is in the same place in the order of their tables."""
    va, n = ref.sym[name]
    want = _shape(ref, va, n)

    def same(p):
        out = []
        for v, size in _funcs(p):
            if size <= 2 * n and _shape(p, v, size) == want:
                data = [x for x in (_ref(i) for i in _insns(p, v, size)) if x]
                out.append((data[0] if data else 0, v))
        return sorted(out)
    r, t = same(ref), same(tgt)
    if len(r) != len(t) or len(set(d for d, _ in t)) != len(t):
        raise Refused("%s: %d functions of its shape in the reference, %d in the stripped program" % (
            name, len(r), len(t)))
    return t[[v for _, v in r].index(va)][1]


def _uses(prog, va):
    """(functions using the byte at *va*, instructions writing it, the values written)."""
    uses = _xrefs(prog)[1].get(va, [])
    writes, values = 0, set()
    for _, a in uses:
        i = _insns(prog, a, 16)[0]
        if i.mnemonic == "mov" and i.op_str.startswith(("byte ptr", "word ptr", "dword ptr", "qword ptr")):
            writes += 1
            values.add(i.op_str.split(",")[-1].strip())
    return len(set(f for f, _ in uses)), writes, values


def _beside(ref, tgt, name, anchor, anchor_va, regs=True):
    """A variable of *tgt* where the reference keeps it beside *anchor* (in_tilt: in_game - 2), checked: about as
    many functions use it and write it, with the same values, as in the reference (the newer compiler inlines
    some, so not exactly as many). Without *regs* only the numbers written have to match."""
    d = ref.sym[name][0] - ref.sym[anchor][0]
    if abs(d) > 16:
        raise Refused("%s is not beside %s in the reference" % (name, anchor))
    va = anchor_va + d
    (rf, rw, rv), (tf, tw, tv) = _uses(ref, ref.sym[name][0]), _uses(tgt, va)
    if not regs:
        rv, tv = [{x for x in s if x.isdigit()} for s in (rv, tv)]
    if rv != tv or abs(tw - rw) > max(1, rw // 4) or not (0.7 * rf <= tf <= 1.4 * rf):
        raise Refused("%s: at 0x%x the stripped program uses it in %d functions, %d writes of %s; the reference "
                      "%d, %d of %s" % (name, va, tf, tw, sorted(tv), rf, rw, sorted(rv)))
    return va


# ---------------------------------------------------------------------------- PAD-2034: balls, coil holds, music
# These are found the same way in every build, by what the call does (a build that kept its symbols checks the
# finder: make_port refuses when the two disagree).
def _outside_calls(ins, va, n):
    """The functions *ins* (a function at *va*, *n* bytes) calls or jumps to."""
    from capstone.x86 import X86_OP_IMM
    return [i.operands[0].imm for i in ins if i.mnemonic in ("call", "jmp") and i.operands
            and i.operands[0].type == X86_OP_IMM and not va <= i.operands[0].imm < va + n]


def _arg1(i):
    """The address an instruction puts in the first argument: mov edi, <imm>, or lea rdi, [rip + x]."""
    from capstone.x86 import X86_OP_REG, X86_OP_IMM
    if len(i.operands) == 2 and i.operands[0].type == X86_OP_REG and i.reg_name(i.operands[0].reg) in ("edi", "rdi"):
        if i.mnemonic == "mov" and i.operands[1].type == X86_OP_IMM and i.operands[1].imm >= 0x1000:
            return i.operands[1].imm
        if i.mnemonic == "lea":
            return _ref(i)
    return None


def _one(hits, what):
    if len(hits) != 1:
        raise Refused("%s: %d places in the program fit" % (what, len(hits)))
    return next(iter(hits))


def _ballsave(prog, in_tilt):
    """ballsave_add_time: returns in a tilt (cmp byte [in_tilt], 0 first), then reads live_balls and hands the ball
    save's timed mode to timed_mode_running_p, then to the call adding the time -> (ballsave_add_time,
    ball_save_mode, live_balls, timed_mode_running_p)."""
    hits = set()
    for f in set(f for f, _ in _xrefs(prog)[1].get(in_tilt, [])):
        n = _size(prog, f)
        if n > 160:
            continue
        ins = _insns(prog, f, n)
        if not any(i.mnemonic == "cmp" and _ref(i) == in_tilt for i in ins[:3]):
            continue
        loads = [(k, _arg1(i)) for k, i in enumerate(ins) if _arg1(i)]
        if len(loads) < 2 or len(set(x for _, x in loads)) != 1:
            continue
        reads = [_ref(i) for i in ins if i.mnemonic == "movzx" and "byte ptr" in i.op_str and _ref(i)
                 and _ref(i) != in_tilt]
        after = _outside_calls(ins[loads[0][0]:], f, n)
        if reads and after:
            hits.add((f, loads[0][1], reads[0], after[0], tuple(_outside_calls(ins, f, n))))
    # ballsave_start fits too: ballsave_add_time is the one calling it
    callers = set(h for h in hits if any(o[0] in h[4] for o in hits if o is not h))
    return _one(callers or hits, "ballsave_add_time")[:4]


def _ball_set(prog, live):
    """set_ball_count: the function logging "need to unlock %d more balls" (Queen, ABBA, Predator); else (Alien) the
    one that tiny functions adding to live_balls hand on to (add_ball_count) and that reads live_balls first."""
    if _string_vas(prog, "need to unlock %d more balls\n"):
        return _by_log(prog, "need to unlock %d more balls\n", "set_ball_count")
    hits = set()
    for f in set(f for f, _ in _xrefs(prog)[1].get(live, [])):
        n = _size(prog, f)
        if n > 48:
            continue
        ins = _insns(prog, f, n)
        out = _outside_calls(ins, f, n)
        if len(out) != 1 or not any(i.mnemonic == "add" for i in ins):
            continue
        try:
            first = _insns(prog, out[0], min(_size(prog, out[0]), 32))
        except Refused:
            continue
        if any(_ref(i) == live for i in first[:4]):
            hits.add(out[0])
    return _one(hits, "set_ball_count")


def _music_switch(prog):
    """(music_disable, music_enable): the tiny pair that set and clear bit 1 of the music flags (or byte [x], 2 after
    stopping the music; and byte [x], 0xfd before starting it again)."""
    off, on = {}, {}
    for f, n in _funcs(prog):
        if n > 48:
            continue
        ins = _insns(prog, f, n)
        calls = len(_outside_calls(ins, f, n))
        for i in ins:
            if i.op_str.startswith("byte ptr") and _ref(i):
                if i.mnemonic == "or" and i.op_str.endswith(", 2") and calls == 2:
                    off.setdefault(_ref(i), set()).add(f)
                if i.mnemonic == "and" and i.op_str.endswith(", 0xfd") and calls == 1:
                    on.setdefault(_ref(i), set()).add(f)
    pairs = set((min(off[x]), min(on[x])) for x in off if x in on and len(off[x]) == 1 and len(on[x]) == 1)
    return _one(pairs, "music_disable and music_enable")


def _sol_general(prog):
    """pinio_sol_start_general: what pinio_sol_start_duty hands on to. That is a tiny function giving its coil, power
    and time on with no hold (ecx = r8d = 0) to one call. Predator has a second such pair (pinio_sol_temp_config, called
    from one place only); pinio_sol_start_general is the one the game calls from many places."""
    hits = set()
    for c, cn in _funcs(prog):
        if cn > 48:
            continue
        ins = _insns(prog, c, cn)
        zero = set(i.op_str.split(",")[0] for i in ins if (i.mnemonic == "mov" and i.op_str.endswith(", 0"))
                   or (i.mnemonic == "xor" and i.op_str.split(", ")[0] == i.op_str.split(", ")[-1]))
        out = _outside_calls(ins, c, cn)
        if {"ecx", "r8d"} <= zero and len(out) == 1:
            hits.add(out[0])
    calls = _xrefs(prog)[0]
    used = {h: len(set(calls.get(h, []))) for h in hits}
    hits = {h for h in hits if used[h] >= 3} or hits
    return _one(hits, "pinio_sol_start_general")


def _by_log(prog, text, what):
    """The one function using the log line *text* (pinio_sol_stop's "pinio_sol_stop: Coil:%d")."""
    hits = set()
    for va in _string_vas(prog, text):
        hits.update(f for f, _ in _xrefs(prog)[1].get(va, []))
    return _one(hits, what)


def _lamp_colors(prog, ref):
    """lamp_color_data: the table lamp_color stores a lamp's colour in (mov dword [table + rdi*4], esi)."""
    if "lamp_color_data" in prog.sym:
        return prog.sym["lamp_color_data"][0]
    lc = _by_shape(ref, prog, "lamp_color")
    t = [x for x in (_ref(i) for i in _insns(prog, lc, _size(prog, lc))) if x]
    if not t:
        raise Refused("lamp_color writes no table")
    return t[0]


def _leff_tables(prog, lamp_modes, lamp_colors):
    """leff_modes, leff_color_data: where a lamp one of the game's shows holds takes its mode and colour from. The
    lamps' LED update reads both pairs, each by lamp (mov r32, [table + lamp*4]); the show's colour goes into the
    register the lamp's own colour does, and the one table left is the show's modes."""
    from capstone.x86 import X86_OP_MEM, X86_REG_RIP
    xr = _xrefs(prog)[1]
    found = []
    for f in sorted(set(f for f, _ in xr.get(lamp_modes, [])) & set(f for f, _ in xr.get(lamp_colors, []))):
        regs, loads = {}, []
        for i in _insns(prog, f, _size(prog, f)):
            ops = i.operands
            if i.mnemonic == "lea" and ops[1].type == X86_OP_MEM and ops[1].mem.base == X86_REG_RIP:
                regs[ops[0].reg] = _ref(i)
            elif i.mnemonic == "mov" and len(ops) == 2 and ops[1].type == X86_OP_MEM and ops[1].mem.scale == 4:
                m = ops[1].mem
                t = m.disp & 0xFFFFFFFF if not m.base else regs.get(m.base) if not m.disp else None
                if t:
                    loads.append((ops[0].reg, t))
        others = set(t for _, t in loads) - {lamp_modes, lamp_colors}
        colour_regs = set(r for r, t in loads if t == lamp_colors)
        colour = set(t for r, t in loads if t in others and r in colour_regs)
        if len(others) == 2 and len(colour) == 1:
            found.append(((others - colour).pop(), colour.pop()))
    if len(found) != 1:
        raise Refused("the lamps' LED update: %d candidates" % len(found))
    return found[0]


#: the game's own modes a mode may start after: FreeWPC's timed modes (struct timed_mode_ops) and multiballs
#: (struct mb_mode_ops), by kind -> (bytes of the object in a build of that size, where its pointers are, where
#: its numbers are)
GAME_MODE_KINDS = {
    "timed": {144: ((0, 8, 16, 24, 32, 40, 48, 56, 64, 72), ((80, 8), (96, 12), (112, 2), (128, 1)), (136,)),
              152: ((0, 8, 16, 24, 32, 40, 48, 56, 64, 72), ((80, 8), (96, 16), (112, 2), (128, 1)), (136,))},
    "mb": {56: ((0, 24), ((8, 12), (32, 12)), (48,)), 64: ((0, 24), ((8, 12), (32, 16)), (48,))},
}


def _mode_name(sym):
    return re.sub(r"_mode$", "", sym)


def _game_modes_syms(prog):
    """{name: (kind, address)} of a build that kept its symbols: the objects the size of its ball save's timed mode,
    and of its multiballs' (56 bytes; 64 where the timed ones are 152, Predator)."""
    tsize = prog.sym["ball_save_mode"][1]
    msize = 64 if tsize == 152 else 56
    out = {}
    for s, (va, n) in sorted(prog.sym.items()):
        if s == "ball_save_mode" or not s.endswith(("_mode", "_mb")) or "leff" in s or s.startswith("lamplist"):
            continue                    # Predator's lamplist_apply_leff_mode is a lamp effect's, not a game mode
        kind = "timed" if n == tsize else "mb" if n == msize else None
        if kind:
            out[_mode_name(s)] = (kind, va)
    return out


def _game_mode_shape_ok(prog, va, kind, size):
    """True when the object at *va* has code pointers where a mode's callbacks are and a data pointer to its timer
    or state (a build that does not move its objects: not PIE)."""
    ptrs, _nums, data = GAME_MODE_KINDS[kind][size]
    lo, hi = prog.text_at, prog.text_at + len(prog.text)
    code = [prog.q(va + o) for o in ptrs]
    if not code[0] or not all(c == 0 or lo <= c < hi for c in code):
        return False
    return all(prog.q(va + o) >= 0x1000 and not lo <= prog.q(va + o) < hi for o in data)


def _game_modes_by_ref(ref, prog):
    """{name: (kind, address)} of a stripped build: every object the code uses that is laid out as one of the
    reference's modes, each matched to the reference's mode whose numbers (show numbers, music, priority, task ids,
    timers) it shares most."""
    want = _game_modes_syms(ref)
    tsize = ref.sym["ball_save_mode"][1]
    sizes = {"timed": tsize, "mb": 64 if tsize == 152 else 56}

    def nums(p, va, kind):
        return [p.read(va + o, n) for o, n in GAME_MODE_KINDS[kind][sizes[kind]][1]]
    cands = {"timed": [], "mb": []}
    for x in sorted(_xrefs(prog)[1]):
        if prog.off(x) is None or prog.text_at <= x < prog.text_at + len(prog.text):
            continue
        for kind in cands:
            if _game_mode_shape_ok(prog, x, kind, sizes[kind]):
                cands[kind].append(x)
    out, taken = {}, set()
    for name, (kind, rva) in sorted(want.items()):
        rn = nums(ref, rva, kind)
        scored = sorted(((sum(a == b for a, b in zip(rn, nums(prog, c, kind))), c) for c in cands[kind]
                         if c not in taken), reverse=True)
        if not scored or scored[0][0] < len(rn) - 1 or (len(scored) > 1 and scored[1][0] == scored[0][0]):
            continue                                    # not found for sure: left out, never guessed
        out[name] = (kind, scored[0][1])
        taken.add(scored[0][1])
    return out


#: PAD-2038: the game's two mode starts (pbmodes.h's addr names -> the game's own symbols, checked where it kept them)
START_FUNCS = {"tm_begin": "timed_mode_begin", "mb_start": "mb_mode_start"}


def _passed_to(prog, objs):
    """{callee: {object}}: the calls and tail jumps whose first argument (edi/rdi) is one of *objs*, loaded by the
    instruction just before or a few before it, past ones that neither touch rdi nor branch (Alien 4.1.2 puts a store
    or a stack fix-up in between)."""
    out = {}
    for va, n in _funcs(prog):
        ins = _insns(prog, va, n)
        for k, b in enumerate(ins):
            if b.mnemonic not in ("call", "jmp"):
                continue
            a = None
            for j in range(k - 1, max(k - 4, -1), -1):
                c = ins[j]
                if re.search(r"\b[er]?di[l]?\b", c.op_str) or c.mnemonic.startswith(("j", "call", "ret")):
                    a = c
                    break
            if a is None or a.mnemonic not in ("mov", "lea") or not re.match(r"[er]di, ", a.op_str):
                continue
            x = _ref(a) if a.mnemonic == "lea" else None
            if x is None:
                try:
                    x = int(a.op_str.split(", ")[1], 16)
                except ValueError:
                    continue
            if x in objs:
                try:
                    out.setdefault(int(b.op_str, 16), set()).add(x)
                except ValueError:
                    pass
    return out


def _is_tm_begin(prog, va):
    """timed_mode_begin: it calls the mode's init through the object (call qword ptr [reg])."""
    return any(i.mnemonic == "call" and re.fullmatch(r"qword ptr \[r[a-z0-9]+\]", i.op_str)
               for i in _insns(prog, va, _size(prog, va)))


def _is_mb_start(prog, va):
    """mb_mode_start: it reads the state (mov rax, [rdi+0x30]), goes on only when it is 0 (cmp [rax], 0; Alien
    4.1.2: mov eax, [rax]; test eax, eax) and starts the mode's task with its id (mov rsi, [reg+0x18])."""
    s = ["%s %s" % (i.mnemonic, i.op_str) for i in _insns(prog, va, _size(prog, va))]
    return (any(x == "mov rax, qword ptr [rdi + 0x30]" for x in s)
            and any(x == "cmp dword ptr [rax], 0" or re.fullmatch(r"mov e[a-z]+, dword ptr \[rax\]", x) for x in s)
            and any(re.fullmatch(r"mov rsi, qword ptr \[r[a-z0-9]+ \+ 0x18\]", x) for x in s))


def _mode_starts(prog, gm, ball_save_mode):
    """PAD-2038: where the game starts its own timed modes and multiballs, so a mode can start in the place of one:
    -> ({tm_begin, mb_start}: address, [every 5-byte call or tail jump to them], [the game's modes they start]).
    Each start is the one routine its modes' objects are passed to that does what it does; one that is not found
    for sure is left out (its modes cannot be replaced), never guessed."""
    found, sites, place = {}, [], set()
    for k, kind, test, extra in (("tm_begin", "timed", _is_tm_begin, {ball_save_mode}),
                                 ("mb_start", "mb", _is_mb_start, set())):
        objs = {va: n for n, (kd, va) in gm.items() if kd == kind}
        callees = _passed_to(prog, set(objs) | extra)
        got = [c for c in callees if test(prog, c)]
        if len(got) != 1:
            continue
        s = START_FUNCS[k]
        if s in prog.sym and prog.sym[s][0] != got[0]:
            raise Refused("%s: found at 0x%x, its symbol says 0x%x" % (s, got[0], prog.sym[s][0]))
        at = []
        for va, n in _funcs(prog):
            at += [i.address for i in _insns(prog, va, n)
                   if i.mnemonic in ("call", "jmp") and i.size == 5 and i.op_str == hex(got[0])]
        if not at:
            continue
        found[k] = got[0]
        sites += at
        place.update(objs[x] for x in callees[got[0]] if x in objs)
    return found, sorted(set(sites)), sorted(place)


#: coils a mode may hold on (coil_hold), by a whole word of their name: magnets, posts, diverters, gates, the shaker
#: and the topper; never a flipper, sling, pop bumper, kicker, trough, eject or drop-target reset, which burn when held
HOLD_COILS = re.compile(r"(^|_)(MAGNET|POST|DIVERTOR|DIVERTER|GATE|SHAKER_MOTOR|TOPPER)(_|$)")


def _more(prog, ref, addr):
    """PAD-2034: the places of the balls, ball save, coil holds, music and lamp colours (into *addr*); each found by
    what it does, checked against the symbols where the build kept them."""
    save, bsm, live, running = _ballsave(prog, addr["in_tilt"])
    off, on = _music_switch(prog)
    got = {"save_add": save, "ball_save_mode": bsm, "live_balls": live, "tm_running": running,
           "ball_set": _ball_set(prog, live), "music_off": off, "music_on": on,
           "sol_stop": _by_log(prog, "pinio_sol_stop: Coil:%d\n", "pinio_sol_stop"),
           "sol_general": _sol_general(prog),
           "lamp_colors": _lamp_colors(prog, ref)}
    got["leff_modes"], got["leff_colors"] = _leff_tables(prog, addr["lamp_modes"], got["lamp_colors"])
    for k, s in MORE.items():
        if s in prog.sym and prog.sym[s][0] != got[k]:
            raise Refused("%s: found at 0x%x, its symbol says 0x%x" % (s, got[k], prog.sym[s][0]))
    addr.update(got)


def _rip(prog, o, n):
    """The address a rip-relative operand at text offset *o* names, its instruction *n* bytes long from *o*'s start."""
    return prog.text_at + o + n + struct.unpack("<i", prog.text[o + n - 4:o + n])[0]


def _practice_places(prog, addr):
    """PAD-2132: what a practice game needs, found by what end_ball does with ball_up (stripped builds too):
    ``game_balls`` the balls-per-game adjustment it checks ball_up against (``mov [ball_up], al; cmp al, [x]``, or ``cmp [x], al``),
    ``extra_balls`` the count its decrement_extra_balls reads (``call f; test al, al; jne; movzx eax, [ball_up]``),
    ``flip_off`` callset_disable_flippers where the symbols are kept (a callset: no shape of its own). Each left out
    when it is not found once; pbmodes.h then plays the practice ball on to its drain."""
    t, bu, out = prog.text, addr["ball_up"], {}
    hits = set()
    for m in re.finditer(rb"\x88\x05.{4}[\x38\x3a]\x05.{4}", t, re.S):    # the store, then the compare
        if _rip(prog, m.start(), 6) == bu:
            hits.add(_rip(prog, m.start() + 6, 6))
    for m in re.finditer(rb"[\x38\x3a]\x05.{4}\x88\x05.{4}", t, re.S):    # a newer compiler's (Alien 4.1.2)
        if _rip(prog, m.start() + 6, 6) == bu:
            hits.add(_rip(prog, m.start(), 6))
    if len(hits) == 1:
        out["game_balls"] = hits.pop()
    hits = set()
    for m in re.finditer(rb"\xe8.{4}\x84\xc0(?:\x75.|\x0f\x85.{4})\x0f\xb6\x05.{4}", t, re.S):
        if _rip(prog, m.end() - 7, 7) == bu:
            f = _rip(prog, m.start(), 5) - prog.text_at
            if 0 <= f < len(t) - 7 and t[f:f + 3] == b"\x0f\xb6\x05":
                hits.add(_rip(prog, f, 7))
    if len(hits) == 1:
        out["extra_balls"] = hits.pop()
    for k, s in (("game_balls", None), ("extra_balls", "extra_balls")):
        if s and s in prog.sym and k in out and prog.sym[s][0] != out[k]:
            raise Refused("%s: found at 0x%x, its symbol says 0x%x" % (s, out[k], prog.sym[s][0]))
    if "callset_disable_flippers" in prog.sym:
        out["flip_off"] = prog.sym["callset_disable_flippers"][0]
    addr.update(out)


#: PAD-2036: lamps the coordinate tables place off the playfield (the backbox's, a beacon, the buttons)
OFF_FIELD = re.compile(r"BACKBOX|BACKBOARD|BEACON|TOPPER|SPEAKER|CABINET|_BUTTON|COIN_")
PLACE_W, PLACE_H, PLACE_EDGE = 300, 600, 12      # the light-show editor's picture (Spike 2's): x across, y down


def _coords(prog, ref):
    """(xs, ys): every lamp's place as the game draws it (lamp_xcoord_table, lamp_ycoord_table, 16 bits a lamp); a
    stripped program's found by the reference's first lamps (a build moves a lamp or two, not the first)."""
    def tab(p, n):
        va, size = p.sym[n]
        return p.read(va, size)
    if "lamp_xcoord_table" in prog.sym:
        raw = tab(prog, "lamp_xcoord_table"), tab(prog, "lamp_ycoord_table")
    elif ref is not None and "lamp_xcoord_table" in ref.sym:
        raw = []
        for n in ("lamp_xcoord_table", "lamp_ycoord_table"):
            t = tab(ref, n)
            if prog.data.count(t[:64]) != 1:
                return [], []
            o = prog.data.find(t[:64])
            raw.append(prog.data[o:o + len(t)])
    else:
        return [], []
    return [list(struct.unpack("<%dH" % (len(t) // 2), t)) for t in raw]


def lamp_places(prog, ref, lamp_ids):
    """PAD-2036: {lamp: [x, y]}: the playfield's lamps on the light-show editor's 300 x 600 picture (one scale, centred),
    for the drawn light shows; lamps placed at 0 or off the playfield left out."""
    xs, ys = _coords(prog, ref)
    pts = {}
    for name, i in lamp_ids.items():
        if i < len(xs) and i < len(ys) and xs[i] and ys[i] and not OFF_FIELD.search(name):
            pts[name] = (xs[i], ys[i])
    if len(pts) < 4:
        return {}
    x0, x1 = min(x for x, _ in pts.values()), max(x for x, _ in pts.values())
    y0, y1 = min(y for _, y in pts.values()), max(y for _, y in pts.values())
    k = min((PLACE_W - 2 * PLACE_EDGE) / max(1, x1 - x0), (PLACE_H - 2 * PLACE_EDGE) / max(1, y1 - y0))
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return {n: [int(round(PLACE_W / 2 + (x - cx) * k)), int(round(PLACE_H / 2 + (y - cy) * k))]
            for n, (x, y) in sorted(pts.items())}


def _leff_ok(prog, e):
    """A leff_table entry: a small lamp-list word, a function in the code, its flag and priority bytes, and nothing
    or a second lamp list's address."""
    if len(e) < 32:
        return False
    head, fn, _flags, extra = struct.unpack("<QQQQ", e)
    return (head < 0x10000 and prog.text_at <= fn < prog.text_at + len(prog.text) and e[18:24] == bytes(6)
            and (extra == 0 or 0x400000 <= extra < 0x10000000))


def _leff_entries(prog, ref):
    """{id: name} of the game's own light shows, and (the leff_table address, its entries) in *prog*: FreeWPC's
    leff_table, 32 bytes an entry (its lamp list, its function, its flags and priority), named by its function (amode_leff
    -> amode). A stripped program's table is found by the reference's first entries with their function pointers left
    open, and its entries named where they line up with the reference's (a build adds or drops a few)."""
    def names(p, va, n):
        by_va = {}
        for name, (sva, _size) in p.sym.items():
            by_va.setdefault(sva, name)
        out = {}
        for k in range(1, n):
            fn = by_va.get(p.q(va + 32 * k + 8), "")
            if fn.endswith("_leff"):
                out[k] = fn[:-5]
        return out
    if "leff_table" in prog.sym:
        va, size = prog.sym["leff_table"]
        return names(prog, va, size // 32), va, size // 32
    if ref is None or "leff_table" not in ref.sym:
        raise Refused("no leff_table, and no reference build that names one")
    rva, size = ref.sym["leff_table"]
    rn = size // 32
    want = ref.read(rva, size)
    key = lambda e: e[0:8] + e[16:24]                                      # noqa: E731 - an entry without its addresses
    pat = b"".join(re.escape(want[32 * k:32 * k + 8]) + b"(?s:.{8})" + re.escape(want[32 * k + 16:32 * k + 24]) + b"(?s:.{8})"
                   for k in range(min(rn, 8)))
    hits = [m.start() for m in re.finditer(pat, prog.data)]
    if len(hits) != 1:
        raise Refused("the reference's leff_table is %s in this program" % ("not" if not hits else "more than once"))
    tva = _va(prog, hits[0])
    tn = 0
    while tn < 1024 and _leff_ok(prog, prog.read(tva + 32 * tn, 32) or b""):
        tn += 1
    import difflib
    rk = [key(want[32 * k:32 * k + 32]) for k in range(rn)]
    tk = [key(prog.read(tva + 32 * k, 32)) for k in range(tn)]
    rnames = names(ref, rva, rn)
    out = {}
    for blk in difflib.SequenceMatcher(None, rk, tk, autojunk=False).get_matching_blocks():
        for j in range(blk.size):
            if blk.a + j in rnames:
                out[blk.b + j] = rnames[blk.a + j]
    return out, tva, tn


def game_shows(prog, ref):
    """PAD-2036: {name: leff id}: the game's own light shows (its leffs) by name; leff 0 (no show) left out."""
    out = {}
    for k, name in sorted(_leff_entries(prog, ref)[0].items()):
        out.setdefault(name, k)
    return out


def _leff_calls(prog, ref, addr):
    """PAD-2036: leff_start and leff_stop (a show by its id), checked against the symbols where the build kept them."""
    if all(k in prog.sym for k in ("leff_start", "leff_stop")):
        for k in ("leff_start", "leff_stop"):
            addr[k] = prog.sym[k][0]
        return
    # a stripped program: the functions that read leff_table come in the same order as the reference's
    _n, tva, tn = _leff_entries(prog, ref)
    rva, rn = ref.sym["leff_table"][0], ref.sym["leff_table"][1] // 32

    def users(p, va, n):
        refs = _xrefs(p)[1]
        return sorted(set(f for x, fs in refs.items() if va <= x < va + 32 * n for f, _ in fs))
    r, t = users(ref, rva, rn), users(prog, tva, tn)
    if len(r) != len(t):
        raise Refused("leff_table: %d functions read it in the reference, %d in the stripped program" % (len(r), len(t)))
    for k in ("leff_start", "leff_stop"):
        addr[k] = t[r.index(ref.sym[k][0])]
    if addr["leff_start"] not in _xrefs(prog)[0].get(addr["leff_stop"], []):    # leff_start stops the one it replaces
        raise Refused("leff_start: the function in its place does not call leff_stop's")


def _score_sigs():
    path = os.path.join(os.path.dirname(TOOLS), "pinball_decryptor", "plugins", "pb", "score_sigs.py")
    spec = importlib.util.spec_from_file_location("pad_pb_score_sigs", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _names(prog, table_va, count):
    out = []
    for k in range(count):
        out.append(prog.cstr(prog.q(table_va + 8 * k)).strip())
    return out


def _sound_table(prog, lookup_va):
    """(table address, entries, entry size) from audio_lookup's own code: cmp edi, <last>; ... [rdx + table]."""
    ins = _insns(prog, lookup_va, 80)
    last = next(i.operands[1].imm for i in ins if i.mnemonic == "cmp" and len(i.operands) == 2
                and i.operands[1].type == 2)
    table = next(_ref(i) for i in ins if i.mnemonic in ("lea", "mov") and i.disp_size == 4
                 and _ref(i) and _ref(i) > 0x1000)
    return table, last + 1


def _sounds(prog, table, count, entry):
    out, seen = {}, {}
    for k in range(count):
        p = prog.cstr(prog.q(table + entry * k))
        if not p:
            continue
        stem = os.path.splitext(os.path.basename(p))[0]
        stem = re.sub(r"[^A-Za-z0-9_\-]+", "_", stem).strip("_") or "sound"
        seen[stem] = seen.get(stem, 0) + 1
        name = stem if seen[stem] == 1 else "%s_%d" % (stem, seen[stem])
        out[name] = k
    return out


def token(name):
    return "_".join((name or "").split())


def _table(names, lower=False):
    """[(token, id)] of a name table, empty and placeholder names left out, repeats numbered."""
    out, seen = [], {}
    for k, nm in enumerate(names):
        if not nm or nm.upper() in ("NOT USED", "UNUSED", "SPARE") or nm.startswith("#"):
            continue
        t = re.sub(r"[^A-Za-z0-9_]+", "_", token(nm)).strip("_") or "x%d" % k
        t = t.lower() if lower else t.upper()
        seen[t] = seen.get(t, 0) + 1
        out.append((t if seen[t] == 1 else "%s_%d" % (t, seen[t]), k))
    return out


def _vid_fonts(vid):
    """The fonts the video program loads by name ("fonts/<file>.ttf", some with spaces in them)."""
    return sorted(set(m.decode() for m in re.findall(rb"fonts/([^/\0\n\"]{1,60}?\.ttf)", vid or b"")))


def make_port(data, label, title, game, version, ref=None, fast=False, update_name=None, vid=None):
    prog = Prog(data)
    have = prog.sym if "score_long_unmultiplied" in prog.sym else None
    r = Prog(ref) if ref is not None else None
    if have is None and (r is None or "score_long_unmultiplied" not in r.sym):
        raise Refused("%s is stripped: give --ref, a build of the same game that kept its symbols" % label)
    addr = {}
    if have:
        for k, s in list(FUNCS.items()) + list(VARS.items()):
            if s not in have:
                raise Refused("%s: no %s in its symbols" % (label, s))
            addr[k] = have[s][0]
        addr["players"] = have["num_players"][0]            # PAD-2496
        lookup = have["audio_lookup"][0]
        bps = have["scores"][1] // 4
        tabs = {n: (have[n][0], have[n][1] // 8) for n in ("names_of_switches", "names_of_lamps", "names_of_drives")}
        set_mode = have["lamp_set_mode"]
        src = prog
    else:
        # score call, in_game, player_up, scores: PAD's score signatures (plugins/pb/score_sigs.py, PAD-1677)
        got = _score_sigs().find(data)
        if not got:
            raise Refused("%s: the score signatures do not find the score call in it" % label)
        addr["score"] = got["score_long_unmultiplied"]
        for k in ("in_game", "player_up", "scores"):
            addr[k] = got[k]
        bps = got["bps"]
        if bps != r.sym["scores"][1] // 4:
            raise Refused("%s: %d bytes a score, the reference %d" % (label, bps, r.sym["scores"][1] // 4))
        lookup, entry = _audio_lookup(r, prog)
        addr["sound"] = _sound_send(r, prog, lookup)
        addr["sol"] = _by_own_number(r, prog, "sol_request_async")
        addr["lamp_set"] = _by_shape(r, prog, "lamp_set_mode")
        for k, anchor in (("in_tilt", "in_game"), ("in_bonus", "in_game"), ("ball_up", "player_up"),
                          ("valid_playfield", "player_up")):
            addr[k] = _beside(r, prog, VARS[k], VARS[anchor], addr[anchor])
        addr["players"] = _beside(r, prog, "num_players", "scores", addr["scores"], regs=False)       # PAD-2496
        tabs = {n: (_table_by_strings(r, prog, r.sym[n][0], r.sym[n][1] // 8, 8, n), r.sym[n][1] // 8)
                for n in ("names_of_switches", "names_of_lamps", "names_of_drives")}
        set_mode = (addr["lamp_set"], _size(prog, addr["lamp_set"]))
        src = prog
    # the lamps' modes: lamp_set_mode stores into them (mov dword [lamp_modes + rdi*4], esi; PIE: lea first)
    lm = [x for x in (_ref(i) for i in _insns(src, *set_mode)) if x]
    if not lm:
        raise Refused("%s: lamp_set_mode writes no lamp table" % label)
    addr["lamp_modes"] = lm[0]
    table, count = _sound_table(src, lookup)
    if have:
        entry = have["audio_object_table"][1] // count
    sounds = _sounds(src, table, count, entry)
    sw = _table(_names(src, *tabs["names_of_switches"]), lower=True)
    lamps = _table(_names(src, *tabs["names_of_lamps"]))
    coils = _table(_names(src, *tabs["names_of_drives"]))
    _more(prog, r, addr)
    _practice_places(prog, addr)                    # PAD-2132
    _idle_places(prog, addr)                        # PAD-2164
    gm = _game_modes_syms(prog) if have else _game_modes_by_ref(r, prog)
    _leff_calls(prog, r, addr)
    places = lamp_places(prog, r, dict(lamps))
    shows = game_shows(prog, r)
    starts, place_calls, place_modes = _mode_starts(prog, gm, addr["ball_save_mode"])
    addr.update(starts)
    fonts = _vid_fonts(vid) or sorted(set(m.decode() for m in re.findall(rb"fonts/([A-Za-z0-9_\-]+\.ttf)", data)))
    port = {
        "title": title, "game": game, "version": version, "engine": ENGINE, "proto": "fast" if fast else "io",
        "made_by": "read from the game program's own tables and symbols by tools/pb_modes/mkpbmodes.py (PAD-2032)"
                   + ("; a stripped program: its calls and values found by what it shares with a build that kept its "
                      "symbols, and by PAD's score signatures" if not have else ""),
        "update_ext": ".upd", "update_name": update_name or "",
        "prog_size": len(data), "prog_fnv": "%016x" % fnv64(data), "bps": bps,
        "text_id": "%d %016x" % text_id(data) if text_id(data) else "",
        "addr": {k: "%x" % v for k, v in sorted(addr.items())},
        "points_scale": 1, "points_round": 0,
        "points_note": "score_long_unmultiplied adds the points to the player up as they are (no multiplier), with "
                       "the game's own award effects",
        "switches": [t for t, _ in sw], "switch_ids": dict(sw),
        "lamps": [t for t, _ in lamps], "lamp_ids": dict(lamps),
        "coils": [t for t, _ in coils], "coil_ids": dict(coils),
        "coil_holds": [t for t, _ in coils if HOLD_COILS.search(t)],
        "sounds": sorted(sounds), "sound_ids": sounds,
        "fonts": fonts, "start_events": START_EVENTS,
        "game_modes": sorted(gm), "game_mode_addr": {n: [k, "%x" % va] for n, (k, va) in sorted(gm.items())},
        "place_calls": ["%x" % x for x in place_calls], "place_modes": place_modes,
        "keys_not_here": KEYS_NOT_HERE,
        "lamp_xy": places, "game_shows": shows,
    }
    port["volume"] = _volume_facts(prog, game)      # PAD-2488
    return port


# ============================================================================ checking and building
def ports():
    out = {}
    for fn in sorted(os.listdir(PORTS)) if os.path.isdir(PORTS) else ():
        if fn.endswith(".json"):
            with open(os.path.join(PORTS, fn), encoding="utf-8") as f:
                out[fn[:-5]] = json.load(f)
    return out


def load_port(path_or_label):
    p = path_or_label if os.path.isfile(path_or_label) else os.path.join(PORTS, path_or_label + ".json")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def check(mode_dir, port):
    """-> (modes, problems): Spooky's checker, then what is PB's own."""
    M = ms()
    try:
        modes, problems = M.check_modes(mode_dir, port, blocks=False)   # its blocks are PB's, checked below
    except M.Refused as e:
        raise Refused(str(e))
    place = set(port.get("place_modes") or ()) if port.get("place_calls") else set()
    for m in modes:
        blocks_check(mode_dir, port, m, problems)
        problems.extend(M.ball_problems(m["file"], m, port))              # PAD-2367: once its blocks are read
        for w in re.split(r"[ ,\t]+", m.get("in_place_of") or ""):       # PAD-2038
            if w and w not in place:
                problems.append("%s: in_place_of %s: %s does not start %s through the calls a mode can take over"
                                % (m["file"], w, port.get("title", "this game"), w))
        for k in ("coil_start", "coil_shot", "coil_complete"):
            w = (m.get(k) or "").split()
            if len(w) > 1:
                problems.append("%s: %s %s: %s fires a coil as the game built it, so a time cannot be given; "
                                "write the coil's name alone" % (m["file"], k, m[k], port.get("title", "this game")))
    for m in modes:                                                      # PAD-2495: the files its code names
        if m.get("_code"):
            here = [f for f in sorted(os.listdir(mode_dir)) if media_kind(f)]
            m["_code_files"] = M.CM.files_named(m["_code"], M.CM.lang(ENGINE), here)
    M.asked_by_others(modes, problems, port)                                   # PAD-2240
    return modes, problems


_PB = []
HERE_PB = os.path.dirname(os.path.abspath(__file__))


def pb():
    """PAD-2035: the blocks program of a mode (pbblocks.py), loaded once."""
    if not _PB:
        spec = importlib.util.spec_from_file_location("pad_pbblocks", os.path.join(HERE_PB, "pbblocks.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _PB.append(mod)
    return _PB[0]


def blocks_path(mode_dir, fn):
    """PAD-2035: the blocks program beside a .mode file (``1_spin.mode`` -> ``1_spin.blocks.json``)."""
    return os.path.join(mode_dir, os.path.splitext(fn)[0] + pb().SUFFIX)


def blocks_check(mode_dir, port, m, problems):
    """PAD-2035: a mode made of blocks gets its program (``m["_blocks"]``) and its checks; one that starts itself
    needs no start rule of its settings."""
    p = blocks_path(mode_dir, m.get("file") or "")
    if not m.get("file") or not os.path.isfile(p):
        return
    B = pb()
    J = B.jb()
    try:
        prog = J.load(p)
    except (OSError, ValueError) as e:
        problems.append("%s: its blocks cannot be read (%s)" % (os.path.basename(p), e))
        return
    m["_blocks"] = prog
    if B.starts_itself(prog):
        problems[:] = [x for x in problems if not x.startswith("%s: no start rule" % m["file"])]
    names = {"switches": sorted(port.get("switch_ids") or ()), "lamps": sorted(port.get("lamp_ids") or ()),
             "sound": sorted(port.get("sound_ids") or ()), "coil_pulse": sorted(port.get("coil_ids") or ()),
             "files": sorted(f for f in os.listdir(mode_dir) if os.path.isfile(os.path.join(mode_dir, f)))}
    names["modes"] = sorted(f[:-5] for f in names["files"] if f.endswith(".mode"))     # PAD-2240
    problems += ["%s: %s" % (m["file"], x) for x in B.problems(prog, names, port)]
    problems += ms().blocks_settings_problems(m)                         # PAD-2367


def _ids(v, table, lower):
    out = []
    for w in re.split(r"[ ,\t]+", v or ""):
        if w:
            k = w.lower() if lower else w.upper()
            got = {(n.lower() if lower else n.upper()): i for n, i in table.items()}
            if k in got:
                out.append(str(got[k]))
    return out


def _kick_coil(name, coils):
    """The coil that kicks a ball out of the hole switch *name* (its own name, or it with KICKER / EJECT ...), or
    None: Queen left_vuk -> LEFT_VUK, Alien scoop -> SCOOP_KICKER."""
    up = name.upper()
    if up in coils:
        return coils[up]
    for c in sorted(coils):
        if c.startswith(up + "_") and not any(w in c for w in ("DIVERT", "POST", "LOCK", "GATE")):
            return coils[c]
    return None


def _kicks(start, port):
    """PAD-2037: ``(switch id, coil id)`` for each start switch of a video mode that is a hole with a kick coil."""
    names = {n.lower(): i for n, i in port["switch_ids"].items()}
    out = []
    for w in re.split(r"[ ,\t]+", start or ""):
        w = w.lower()
        c = _kick_coil(w, port.get("coil_ids") or {}) if w in names else None
        if c is not None:
            out.append((names[w], c))
    return out


def _whole(v, default):
    v = (v or "").replace(",", "").replace("_", "").strip()
    return int(v) if re.match(r"^-?\d+$", v) else default


#: sound_channel -> pbmodes.h's: whose volume a mode's own sound file plays at (the game's fanfare, effects, speech
#: or music)
SOUND_CHANNELS = {"fanfare": 0, "fx": 1, "speech": 2, "music": 3}
#: a mode's media files go into the update's pad/vm beside padmodes.cfg under this prefix
MEDIA_PREFIX = "modes_"


def media_kind(v):
    """sound_file / picture_file / video_file for a file name of a mode's own, else None."""
    ext = v.rsplit(".", 1)[1].lower() if "." in v and "/" not in v and "\\" not in v else ""
    for kind, exts in ms().MEDIA[ENGINE].items():
        if ext in exts:
            return kind
    return None


def media_name(v):
    return MEDIA_PREFIX + v


#: PAD-2495: the title's names beside padmodes.cfg, for the modes' code (pbcode.h pc_names)
CODE_NAMES = "padcode.names"


def code_lines(m, port):
    """PAD-2495: a mode with code of its own: what it is, the files it plays and the buttons its flippers call needs."""
    if not m.get("code") or m.get("_blocks"):
        return []
    return (["bcode %s" % m["code"],
             "bbuttons %s" % " ".join("%d" % (-1 if v is None else v) for v in pb().menu_buttons(port))]
            + ["bfile %s" % media_name(v) for v in m.get("_code_files") or ()])


def code_names(port):
    """PAD-2495: ``<kind> <number> <name>`` for everything a mode's code may name."""
    out = []
    for kind, key in (("s", "switch_ids"), ("l", "lamp_ids"), ("c", "coil_ids"), ("g", "sound_ids"), ("h", "game_shows")):
        out += ["%s %d %s" % (kind, n, name) for name, n in (port.get(key) or {}).items()]
    out += ["m %s:%s %s" % (v[0][0], v[1], name) for name, v in (port.get("game_mode_addr") or {}).items()]
    return "".join(x + "\n" for x in out)


def media_files(modes):
    """[file name in the mode folder] of every sound, music, picture and video file the modes play."""
    out = []
    for m in modes:
        for k in ms().MEDIA_KEYS:
            v = (m.get(k) or "").strip()
            if v and media_kind(v) and v not in out:
                out.append(v)
        for v in m.get("_code_files") or ():           # PAD-2495
            if v not in out:
                out.append(v)
        for v in ms().board_pictures(m):               # PAD-2367: the progress board's
            if v not in out:
                out.append(v)
        for x in _lines(m, "sound_by_mode"):           # PAD-2492
            w = x.split(None, 2)
            if len(w) == 3 and media_kind(w[2]) and w[2] not in out:
                out.append(w[2])
        for _secs, v in sound_marks(m):                # PAD-2366
            if media_kind(v) and v not in out:
                out.append(v)
        for v in pb().files_used(m["_blocks"]) if m.get("_blocks") else ():
            if v not in out:
                out.append(v)
    return out


def blink_mode(per_second):
    """lamp_blink (flashes a second, 0 = lit solid) -> the game's own lamp mode (lamp_set_mode: 1 on, 2 slow,
    3 medium, 4 fast, 5 faster)."""
    return 1 if per_second <= 0 else 2 if per_second == 1 else 3 if per_second == 2 else 4 if per_second <= 5 else 5


def lamp_rgb(h):
    """rrggbb -> the game's own lamp colour (lamp_color_data: 0x00RRGGBB, each 0-15)."""
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return sum(((v * 15 + 127) // 255) << sh for v, sh in ((r, 16), (g, 8), (b, 0)))


def _lines(m, key):
    """A key written on several lines (shot_points, start_also, sound_at) -> its lines."""
    return [x.strip() for x in (m.get(key) or "").split("\n") if x.strip()]


BY_MODE_WHICH = ("sound_start", "sound_shot", "sound_complete", "sound_end", "music")   # pbmodes.h PM_SND_*, PM_BY_MUSIC


def sound_marks(m):
    """PAD-2366: ``[(seconds left, sound or file)]`` of a mode's sound_at lines."""
    return [(int(w[0]), w[1].strip()) for w in (x.split(None, 1) for x in _lines(m, "sound_at"))
            if len(w) == 2 and w[0].isdigit()]


def rule_lines(m, modes, port):
    """PAD-2366: the lines of Spike 2's newer rules (tools/padvm/pbrules.h reads them) for mode *m*."""
    sw, snd = port["switch_ids"], port.get("sound_ids") or {}
    out = []
    for x in _lines(m, "shot_points"):
        w = x.split()
        ids = _ids(" ".join(w[:-1]), sw, True)
        if ids:
            out.append("shot_points %d %s" % (_whole(w[-1], 0), " ".join(ids)))
    if (m.get("points_ladder") or "").strip().lower() == "rising":
        out.append("ladder rising")
    ends = _ids(m.get("end_shots"), sw, True)
    if ends:
        out.append("end_shots %s" % " ".join(ends))
    for k in ("start_max", "cooldown"):
        if _whole(m.get(k), 0) > 0:
            out.append("%s %d" % (k, _whole(m[k], 0)))
    for x in _lines(m, "start_also"):
        w = re.split(r"[ ,\t]+", x)
        n = int(w.pop()) if len(w) > 1 and w[-1].isdigit() else 1
        ids = _ids(" ".join(w), sw, True)
        if ids:
            out.append("also %d %s" % (n, " ".join(ids)))
    need = (m.get("start_needs") or "").strip()
    if need:
        per = "game"
        w = need.rsplit(None, 1)
        if len(w) == 2 and w[1].lower() in ("ball", "game"):
            need, per = w[0], w[1].lower()
        at = [k for k, o in enumerate(modes) if (o.get("name") or "").strip().lower() == need.strip().lower()]
        out.append("needs %d %s" % (at[0] if at else -1, per))
    for secs, v in sound_marks(m):
        if v in snd:
            out.append("sound_at %d %d" % (secs, snd[v]))
        elif media_kind(v) == "sound_file":
            out.append("sound_at_file %d %s" % (secs, media_name(v)))
    if _whole(m.get("sound_shot_every"), 1) > 1:
        out.append("shot_every %d" % _whole(m["sound_shot_every"], 1))
    pat = (m.get("lamp_pattern") or "").strip().lower()
    if pat and _ids(m.get("lamps"), port["lamp_ids"], False):
        out.append("lamp_pattern %s %d" % (pat, _whole(m.get("lamp_blink"), 4) or 4))
    return out


def lamp_mode(m):
    """The game's own lamp mode for a mode's lamps: lamp_blink's, or lamp_pattern's."""
    pat, rate = (m.get("lamp_pattern") or "").strip().lower(), _whole(m.get("lamp_blink"), 4)
    return 1 if pat == "solid" else blink_mode(rate or 4) if pat == "blink" else blink_mode(rate)


def carrier(modes, title):
    """The keys of title.cfg an option is read from: every mode carries them; with no mode, title.cfg itself (PAD-2745)."""
    return modes[0] if modes else title or {}


def level_lines(modes, port, title=None):
    """PAD-2130: title.cfg's handicap and difficulty (every mode carries the title's keys) and the flipper buttons
    that drive the operator's page (pbmodes.h pl_tick)."""
    MJ = ms().MJ
    t = carrier(modes, title)
    _p, (hc_on, hc) = MJ.parse_handicap(t.get("handicap", ""))
    _p, (df_on, df) = MJ.parse_difficulty(t.get("difficulty", ""))
    _p, (co_on, _co) = MJ.parse_coop(t.get("coop", ""))      # PAD-2137: the page's co-op row needs the buttons too
    sv_on = bool(saved_lines(modes))                            # PAD-2133: so does Saved Progress
    cp_on = bool(comp_lines(modes, title))                             # PAD-2131: so does Prolonged Competition
    pr_on = bool(practice_lines(modes, {}, title))                     # PAD-2132: and practice, its menu and rows
    ip_on = bool(idle_lines(modes, title))                             # PAD-2164: and Inactivity Pauses Timers
    ac_on = bool(access_lines(modes, {}, title))                       # PAD-2138: and accessibility, its rows and hold
    qh_on = bool(quiet_lines(modes, title))                            # PAD-2488: and Quiet Hours
    cc_on = bool(caption_lines(modes, title))                    # PAD-2489: and Captions
    # PAD-2367: the modes' own rows, game types; PAD-2491: a table's initials
    st_on = any(m.get("setting") or m.get("game_type") or table_places(m) for m in modes)
    if not (hc_on or df_on or co_on or sv_on or cp_on or pr_on or ip_on or ac_on or qh_on or cc_on or st_on):
        return []
    ids = port.get("switch_ids") or {}
    out = ["levels %d %s %d %d" % (int(hc_on), " ".join("%d" % x for x in hc), int(df_on), df)] if hc_on or df_on else []
    if hc_on and t.get("handicap_levels"):                       # PAD-2496
        out.append("shares " + " ".join("%d" % x for x in MJ.level_shares(t)))
    if hc_on and any(MJ.level_saves(t)):
        out.append("saves " + " ".join("%d" % x for x in MJ.level_saves(t)))
    if ids.get("left_button") is not None and ids.get("right_button") is not None:
        out.append("pbuttons %d %d" % (ids["left_button"], ids["right_button"]))
    return out


def coop_lines(modes, title=None):
    """PAD-2137: title.cfg's coop (every mode carries the title's keys): ``coop 1`` the Co-op Play row with Co-op by
    default, ``coop 2`` with Teams; nothing when it is off (pbmodes.h has no row then)."""
    t = carrier(modes, title)
    _p, (on, style) = ms().MJ.parse_coop(t.get("coop", ""))
    if not on:
        return []
    out = ["coop %d" % style]
    if str(t.get("awards") or "").strip():                      # PAD-2496: padcards.h reads the words as written
        out.append("awards " + " ".join(str(t["awards"]).split()))
    chars = ms().MJ.characters_of(t)
    if chars:
        out.append("characters on")
        out += ["character " + " | ".join(c) for c in chars]
    return out


def comp_lines(modes, title=None):
    """PAD-2131: ``competition 1`` (the Prolonged Competition row, Off by default) when title.cfg asks for it."""
    t = dict(modes[0]) if modes else {}
    t.update({k: v for k, v in (title or {}).items() if k == "competition"})
    return ["competition 1"] if ms().MJ.comp_on(t) else []


def idle_lines(modes, title=None, port=None):
    """PAD-2164: ``idle_pause 1 <switch>...`` (the Inactivity Pauses Timers row, On by default) when title.cfg asks for
    it: the switches after it are the ones that are not play (the trough, the shooter lane, the buttons, the coin
    door), which never start the timers again."""
    t = dict(modes[0]) if modes else {}
    t.update({k: v for k, v in (title or {}).items() if k == "idle_pause"})
    if not ms().MJ.idle_on(t):
        return []
    ids = (port or {}).get("switch_ids") or {}
    return [" ".join(["idle_pause 1"] + ["%d" % ids[n] for n in sorted(ids, key=lambda n: ids[n])
                                         if not is_playfield(n)])]


#: PAD-2164: words of a switch's name that say it is not the playfield (padmodes_proc.py NOT_PLAYFIELD), and whole
#: names that are the cabinet's (the service buttons, the coin door, the lockdown bar). A toy's own position switches
#: (Alien's tongue_micro, Predator's toy_left..toy_center) move with its motor, which the game runs with no ball near.
NOT_PLAYFIELD = ("trough", "shooter", "plunge", "launch", "flipper", "eos", "start", "coin", "door", "tilt", "slam",
                 "outhole", "drain", "button", "service", "volume", "menu", "buyin", "always", "test",
                 "toy", "micro", "motor", "position")
NOT_PLAYFIELD_NAMES = ("enter", "exit", "escape", "up", "down", "interlock", "lock_down_bar", "lockdown_bar")


def is_playfield(name):
    n = (name or "").lower()
    words = [w for w in re.split(r"[^a-z0-9]+", n) if w]
    return bool(words) and n not in NOT_PLAYFIELD_NAMES and not any(
        w == x or (len(x) > 3 and w.startswith(x)) for w in words for x in NOT_PLAYFIELD)


def _idle_places(prog, addr):
    """PAD-2164: ``timer_lock`` the game's timer_lock_count, while above 0 its timers wait: system_timer_pause tests it
    straight after valid_playfield (``cmp byte [valid_playfield], 0; je; cmp byte [x], 0``), stripped builds too. Left
    out when it is not found once; pbmodes.h then holds only our own mode clocks."""
    t, vp, hits = prog.text, addr.get("valid_playfield"), set()
    if not vp:
        return
    rip = lambda o: prog.text_at + o + 7 + struct.unpack("<i", t[o + 2:o + 6])[0]      # cmp byte [rip+d], 0
    for m in re.finditer(rb"(?=\x80\x3d.{4}\x00(\x74.|\x0f\x84.{4})\x80\x3d.{4}\x00)", t, re.S):
        if rip(m.start()) == vp:
            hits.add(rip(m.start() + 7 + len(m.group(1))))
    if len(hits) == 1:
        got = hits.pop()
        if "timer_lock_count" in prog.sym and prog.sym["timer_lock_count"][0] != got:
            raise Refused("timer_lock_count: found at 0x%x, its symbol says 0x%x" % (got, prog.sym["timer_lock_count"][0]))
        addr["timer_lock"] = got


#: PAD-2488: a game's shaker as a motor of an expansion board: its number among the game's motors (Predator's
#: SHAKERMOTOR; the others drive theirs as a coil, or have none)
SHAKER_MOTORS = {"predator": 6}


def _volume_facts(prog, game):
    """PAD-2488: the port's ``volume``: ``at`` where the game keeps its volume (a byte, live), its menu's ``max`` and
    ``stock``, the byte's steps in one of the menu's (``unit``) and whether the mixer level follows it straight or on
    the decibel curve (``curve``). Read out of volume_set, which clamps the new value and stores it, and of volume_reset
    just after it, which calls volume_set with the stock value; stripped builds too."""
    t = prog.text
    hits = [(m, 31, 1, "db") for m in re.finditer(
        rb"\x80\xfb\x1f\x76\x05\xbb\x1f\0\0\0\x0f\xb6\xfb\xe8.{4}\x88\x1d(.{4})", t, re.S)]
    hits += [(m, 62, 2, "straight") for m in re.finditer(
        rb"(?:\x80\xfb|\x40\x80\xff)\x7c.{8,70}?\xe8.{4}\x88\x1d(.{4})", t, re.S)]
    if len(hits) != 1:
        raise Refused("the game's volume: found %d times" % len(hits))
    m, top, unit, curve = hits[0]
    at = prog.text_at + m.end() + struct.unpack("<i", m.group(1))[0]
    if "current_volume" in prog.sym and prog.sym["current_volume"][0] != at:
        raise Refused("current_volume: found at 0x%x, its symbol says 0x%x" % (at, prog.sym["current_volume"][0]))
    stock = {j.group(1)[0] for j in re.finditer(rb"\xbf(.)\0\0\0([\xe8\xe9].{4}|\xeb.)", t, re.S)
             if 0 < m.start() - (j.end() + struct.unpack("<i" if len(j.group(2)) == 5 else "<b", j.group(2)[1:])[0]) < 64
             and 0 < j.group(1)[0] <= top * unit}
    if len(stock) != 1:
        raise Refused("the game's stock volume: found %s" % sorted(stock))
    out = {"at": "0x%x" % at, "max": top, "stock": stock.pop() // unit, "unit": unit, "curve": curve}
    if game in SHAKER_MOTORS:
        out["motors"], out["shaker_motor"] = "0x%x" % prog.sym["motor_pinouts"][0], SHAKER_MOTORS[game]
    return out


def quiet_lines(modes, title=None, port=None):
    """PAD-2488: ``quiet_hours <start> <end> <volume> <at> <unit> <straight> <knocker> <shaker> <motors> <motor>``
    (tools/padvm/pbquiet.h) when title.cfg asks for the Quiet Hours row, Off by default."""
    MJ = ms().MJ
    t = dict(modes[0]) if modes else {}
    t.update({k: v for k, v in (title or {}).items() if k == "quiet_hours"})
    if not MJ.quiet_on(t):
        return []
    _p, (start, end, vol) = MJ.parse_quiet(t["quiet_hours"])
    v, ids = (port or {}).get("volume") or {}, (port or {}).get("coil_ids") or {}
    return ["quiet_hours %d %d %d %s %d %d %d %d %s %d" % (
        start, end, -1 if vol is None else vol, v.get("at", "0")[2:] or "0", v.get("unit", 1), v.get("curve") == "straight",
        ids.get("KNOCKER", -1), ids.get("SHAKER_MOTOR", -1), v.get("motors", "0x0")[2:], v.get("shaker_motor", -1))]


def caption_lines(modes, title=None):
    """PAD-2489: the Captions row (Off by default) and its look's, as rows of the settings page, when title.cfg asks for
    captions (tools/padvm/pbcaptions.h). The words are captions.cfg's, beside this file."""
    MJ = ms().MJ
    t = dict(modes[0]) if modes else {}
    t.update({k: v for k, v in (title or {}).items() if k == "captions"})
    return ["setrow %s|%d|0|%s|%s|%s" % (r["key"], r["values"].index(r["default"]), ",".join(r["values"]), r["label"],
                                         r["help"]) for r in MJ.caption_rows(t)]


def saved_lines(modes):
    """PAD-2133: ``saved 1`` (the Saved Progress row, Keep / Clear) when a mode keeps a variable on the machine."""
    CM = ms().CM
    return ["saved 1"] if any(m.get("_blocks") and pb().jb().uses_saved(m["_blocks"])
                              or m.get("_code") and CM.uses_saved(m["_code"], CM.lang(ENGINE)) for m in modes) else []


def access_lines(modes, port, title=None):
    """PAD-2138: title.cfg's colour_blind and spoken_scores (every mode carries the title's keys): ``access <cvd>
    <spoken> <lamps>``, and its lamp_colours (PAD-2635) as written: ``lampcolors red ff8800``. cvd is the Color Blind row's starting preset (1 Red-Green, 2 Blue-Yellow, 0 no row), spoken 1
    the Spoken Scores row, lamps how many of the game's lamp colours to remap. Nothing when both are off."""
    MJ = ms().MJ
    t = dict(modes[0]) if modes else {}
    t.update({k: v for k, v in (title or {}).items() if k in ("colour_blind", "spoken_scores", "lamp_colours")})
    bad, cvd = MJ.parse_colour_blind(t.get("colour_blind", ""))
    bad2, spk = MJ.parse_spoken(t.get("spoken_scores", ""))
    cvd = 0 if bad else cvd
    spk = 0 if bad2 else int(bool(spk))
    own = MJ.lamp_colours_on(t)
    if not (cvd or spk or own):
        return []
    ids = [int(v) for v in (port.get("lamp_ids") or {}).values() if str(v).lstrip("-").isdigit()]
    return ["access %d %d %d" % (cvd, spk, min(max(ids) + 1, 256) if ids else 0)] + (
        ["lampcolors %s" % t["lamp_colours"].strip()] if own else [])


def practice_lines(modes, port, title=None):
    """PAD-2132: title.cfg's practice (every mode carries the title's keys): ``practice 1``, then a ``prgame`` line for
    each of the game's own modes the practice menu offers: ``prgame t|m <hex> <NAME>``. PAD-2372: *title*'s
    ``practice_row`` lines (``prow``), countdown (``pcount``) and words (``ptitle``, ``pnormal``), when it has them."""
    t = carrier(modes, title)
    _p, on = ms().MJ.parse_practice(t.get("practice", ""))
    if not on:
        return []
    out = ["practice 1"]
    for name, (kind, va) in sorted((port.get("game_mode_addr") or {}).items()):
        out.append("prgame %s %s %s" % ("t" if kind == "timed" else "m", va, name.replace("_", " ").upper()[:31]))
    MJ, title = ms().MJ, title or {}
    for ln in (title.get("practice_row") or "").splitlines()[:MJ.PRACTICE_ROWS_MAX]:
        bad, r = MJ.parse_practice_row(ln)
        if not bad:
            out.append("prow %d %s%s%s%s" % (r["depth"], "hide " if r["hide"] else "", r["kind"],
                                             " " + r["id"][:47] if r["id"] else "",    # a slug's length (pbmodes.h)
                                             " | " + r["name"] if r["name"] else ""))
    if (title.get("practice_count") or "").strip():
        out.append("pcount %d" % MJ.practice_count(title["practice_count"]))
    for k, word in (("practice_title", "ptitle"), ("practice_normal", "pnormal")):
        bad, name = MJ.parse_practice_text(title.get(k))
        if name and not bad:
            out.append("%s %s" % (word, name))
    return out


def mode_slug(m):
    """PAD-2133: a mode's slug, for its saved variables' keys: its file's name (``1_spin.mode`` -> ``1_spin``)."""
    f = os.path.basename(m.get("file") or m.get("name") or "mode")
    return f[:-5] if f.endswith(".mode") else f


def online_lines(m, port):
    """PAD-2137: a mode's ``online`` lines as pbmodes.h reads them: ``online <when 0-3> <count> <n> <switch id|-1>``."""
    MJ, out = ms().MJ, []
    for ln in (m.get("online") or "").split("\n"):
        if not ln.strip():
            continue
        why, got = MJ.parse_online(ln)
        if why:
            continue
        when, count, n, sw = got
        ids = _ids(sw, port["switch_ids"], True) if sw else []
        if sw and not ids:
            continue                                # a switch the game has not: the checker says so
        out.append("online %d %s %d %s" % (MJ.ONLINE_WHEN.index(when), count, n, ids[0] if ids else "-1"))
    return out[:8]


#: PAD-2136: the buttons whose press takes an attract item down, and the coin-door ones that keep them away a while
ATTRACT_SERVICE = ("enter", "escape", "up", "down")


def read_title(mode_dir):
    """title.cfg as {key: value}, a repeated key's lines newline-joined."""
    out = {}
    p = os.path.join(mode_dir, "title.cfg")
    if os.path.isfile(p):
        with open(p, encoding="utf-8", errors="replace") as f:
            for _n, k, v in ms().MJ.parse_cfg(f.read()):
                out[k] = out[k] + "\n" + v if k in out and k in ms().TITLE_REPEATABLE else v
    return out


def attract_items(title, port):
    """PAD-2136: [{kind, file, seconds, lines}] of title.cfg's attract_item lines this game shows, in order."""
    MJ = ms().MJ
    exts = {k: ms().media_exts(port, k) for k in ("picture_file", "video_file")}
    out = []
    for v in (title.get("attract_item") or "").splitlines():
        p, it = MJ.parse_attract_item(v.strip(), exts)
        if p is None and len(out) < MJ.ATTRACT_MAX_ITEMS:
            out.append(it)
    return out


def attract_lines(title, port, week=False):
    """PAD-2136: padmodes.cfg's attract lines (pbmodes.h pa_cfg): the items, their round, look and buttons."""
    items = attract_items(title, port)
    if not items and not week:                  # PAD-2629: a challenge of the week shows a card of its own
        return []
    MJ = ms().MJ
    every = (title.get("attract_every") or "").strip()
    every = min(max(int(every), MJ.ATTRACT_EVERY[0]), MJ.ATTRACT_EVERY[1]) if every.isdigit() else MJ.ATTRACT_EVERY[2]
    out = ["attract_every %d" % every]
    for it in items:
        secs = it["seconds"] if it["kind"] != "clip" else it["seconds"] or 0
        if it["kind"] == "text":
            out.append("attract_item text %d %s" % (secs, "|".join(it["lines"])))
        else:
            out.append("attract_item %s %d %s" % ("pic" if it["kind"] == "picture" else "clip", secs,
                                                    media_name(it["file"])))
    if (title.get("font_title") or "").strip():
        out.append("attract_font %s" % title["font_title"].strip())
    h = (title.get("title_color") or "").strip().lstrip("#")
    if re.match(r"^([0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$", h):
        out.append("attract_rgb %s" % (h if len(h) == 8 else h + "ff"))
    ids = port.get("switch_ids") or {}
    btn = [ids[k] for k in sorted(ids) if (k.endswith("_button") or re.match(r"^(left|right)_button_\d$", k)
                                          or re.match(r"^coin_\d$", k) or k in ATTRACT_SERVICE)]
    if btn:
        out.append("abuttons %s" % " ".join("%d" % x for x in btn))
    svc = [ids[k] for k in ATTRACT_SERVICE if k in ids]
    if svc:
        out.append("aservice %s" % " ".join("%d" % x for x in svc))
    return out


def setting_rows(modes, title):
    """PAD-2367: ``([row line], {(mode file, key): the row's place})``: each mode's setting lines as rows of the
    settings page (pbmodes.h ms_*). A line of title.cfg is one row that every mode shares."""
    M = ms()
    shared = [x for x in ((title or {}).get("setting") or "").split("\n") if x.strip()]
    lines, at, ids = [], {}, {}
    for m in modes:
        for ln in (m.get("setting") or "").split("\n"):
            r = M.MJ.parse_setting(ln)[1] if ln.strip() else None
            if not r:
                continue
            rid = "%s.%s" % ("title" if ln in shared else mode_slug(m), r["key"])
            if rid not in ids:
                ids[rid] = len(lines)
                lines.append("setrow %s|%d|%d|%s|%s|%s" % (rid, r["default"], 1 if r["numeric"] else 0,
                                                             ",".join(r["values"]), r["label"], r["help"]))
            at[(m["file"], r["key"])] = ids[rid]
    return lines, at


def list_buttons(modes, port, title=None):
    """PAD-2493: the buttons the list of modes is driven with, when a mode is picked from one."""
    btn = pb().menu_buttons(port)
    chars = bool(coop_lines(modes, title)) and bool(ms().MJ.characters_of(carrier(modes, title)))    # PAD-2496: the list players pick from too
    if None in btn or not (chars or any(ms().MJ.TIES.is_select(m) for m in modes)):
        return []
    return ["select_buttons %s" % " ".join(str(b) for b in btn)]


#: PAD-2493: ends_on's events, as pbmodes.h's PM_EV_* / pbrules.h's PMR_EV_*
EV_BITS = {"ball_start": 1, "first_ball": 2, "valid_playfield": 4, "last_ball": 8, "ball_saved": 16, "extra_ball": 32,
           "multiball_end": 64}


def big_rule_lines(m, port):
    """PAD-2493: one mode's ends_on, light_shots and starts_on = select, as pbmodes.h reads them."""
    T, out = ms().MJ.TIES, []
    kind, ev = (T.parse_ends_on(m.get("ends_on")) + ("",))[1:3]
    if kind in ("clock", "event"):
        out.append("ends_on %d %d" % (1 if kind == "clock" else 2, EV_BITS.get(ev, 0)))
    _p, rgb, pat = T.parse_light_shots(m.get("light_shots"))
    lamps = _ids(" ".join(T.lit(m, port)[0]), port["lamp_ids"], False) if rgb else []
    if lamps:
        out += ["shot_lamps %s" % " ".join(lamps[:24]), "shot_lamp_mode %d" % (1 if pat == "solid" else blink_mode(4)),
                "shot_lamp_rgb %x" % lamp_rgb(rgb.lstrip("#"))]
        if pat in ("pulse", "chase"):
            out.append("shot_lamp_pattern %s 4" % pat)
    if T.is_select(m):
        out.append("select 1")
        if (m.get("select_title") or "").strip():
            out.append("select_title %s" % m["select_title"].strip()[:39])
        hold = _ids(" ".join(s for s in (m.get("start") or "").split() if T.rests(s)), port["switch_ids"], True)
        if hold:
            out.append("select_hold %s" % " ".join(hold[:16]))
    return out


def hold_lines(port):
    """PAD-2487: the doors the game's own modes start through, as pb_hold.h reads them.  A name's number is its place in
    game_holds' list, multiballs first."""
    GH = ms().GH
    if not GH.offered(port):
        return []
    names, many = GH.names(port), len(GH.table(port)["multiballs"])
    at = {n: i for i, n in enumerate(names)}
    out = ["holdname %d %s" % (i < many, n) for i, n in enumerate(names)]
    for name, kind, va, n, fix, code in port["hold_doors"]:
        out.append("door %s %d %s %d %d %s" % ({"ask": "a", "may": "m", "start": "s", "again": "r", "busy": "b", "no": "n"}[kind],
                                               at.get(name, -1), va, n, fix, code))
    out += ["holdrun %d %s %s" % (at[n], fn, arg) for n, fn, arg in port["hold_running"]]
    out += ["holdops %d %s" % (at[n], va) for n, (kind, va) in sorted((port.get("game_mode_addr") or {}).items())
            if n in at and kind != "timed"]
    return out + ["holdlamps %s" % port["hold_lamps"]]


def hold_of(m, port):
    """PAD-2487: which of them mode *m* minds, and what it does about them."""
    GH = ms().GH
    how = (m.get("game_modes") or "hold").strip().lower()
    if not GH.offered(port) or how == "ignore":
        return []
    names, many = GH.names(port), len(GH.table(port)["multiballs"])
    free = {GH.key(n) for n in GH.split(m.get("allow_game_modes"), port)}
    if (m.get("hold_multiballs") or "yes").strip().lower() == "no":
        free |= {GH.key(n) for n in names[:many]}
    mask = sum(1 << i for i, n in enumerate(names) if GH.key(n) not in free)
    if not mask:
        return []
    return ["minds %x" % mask, "yields 1" if how == "end" else "holds %x" % mask]


def wizard_lines(m, port):
    """PAD-2367: start_all and its progress board as pbmodes.h reads them."""
    M, out = ms(), []
    gm = port.get("game_mode_addr") or {}
    names = [w for w in M.all_names(m.get("start_all") or "", port) if w in gm]
    for w in names:
        out.append("all %s %s %s" % ("t" if gm[w][0] == "timed" else "m", gm[w][1], w))
    if not names:
        return out
    n = _whole(m.get("start_all_count"), 0)
    out.append("all_need %d" % (min(n, len(names)) if n > 0 else len(names)))
    at = lambda v: " ".join("%d" % round(float(x.rstrip("%"))) for x in re.split(r"[ ,\t]+", v.strip()))
    whole = at(m.get("progress_at") or "0 0 100 100")
    if m.get("progress_picture"):
        out.append("board_pic %s %s" % (whole, media_name(m["progress_picture"])))
    if m.get("progress"):
        out.append("board_ms %d" % (1000 * _whole(m.get("progress_seconds"), 5)))
    for ln in (m.get("progress") or "").split("\n"):
        w, box = M.MJ.progress_box(ln.split())
        if len(w) >= 2 and w[0] in names:
            out.append("board %d %s %s %s" % (names.index(w[0]), at(box) if box else whole, media_name(w[1]),
                                              media_name(w[2]) if len(w) > 2 else "-"))
    return out


#: PAD-2367: coils a held ball does not rest on, by a word of their name: hold_ball leaves them to the game
NOT_HELD = ("FLIPPER", "SLING", "POP", "BUMPER", "JET", "SHAKER", "KNOCKER", "MOTOR", "TOPPER", "LED", "COIN", "BUTTON",
            "BACKBOX", "CARD", "TOY", "TILT")


def ball_lines(port):
    """PAD-2367: the coils hold_ball holds, the launch's coil, lane and button (the flippers where there
    is none), and where the game keeps its score."""
    coils, sw = port.get("coil_ids") or {}, port.get("switch_ids") or {}
    held = sorted(n for c, n in coils.items() if c != "LAUNCH" and not any(w in NOT_HELD for w in re.split(r"[^A-Z]+", c)))
    out = ["gate %s" % " ".join(str(n) for n in held)] if held else []
    button = sw.get("launch_button", -1)
    flip = "" if button >= 0 else " %d %d" % (sw.get("left_button", -1), sw.get("right_button", -1))   # PAD-2743
    out.append("launch %d %d %d%s" % (coils.get("AUTO_LAUNCH", -1), sw.get("shooter_lane", sw.get("shooter", -1)),
                                      button, flip))
    at = ms().hud_at(port)
    return out + (["hud_at %s" % at] if at else [])


def heard_bits(v):
    """game_sounds -> pbmix.h's bits: 1 effects, 2 speech, 4 fanfares (one channel with the effects)."""
    w = v.lower().split()
    return 7 if "all" in w else sum({"fx": 1, "speech": 2, "fanfare": 4}.get(x, 0) for x in w)


def duck_share(v):
    """music_duck -> the percent of the music kept under a callout, -1 the game's own."""
    v = v.strip().lower()
    return {"game": -1, "light": 71, "none": 100}.get(v, _whole(v, -1))


#: PAD-2367: title.cfg's game type menu -> pbtypes.h's lines; the colours and fonts are numbered as its arrays are
_MENU_TEXT = (("game_type_normal", "tm_normal", 31), ("game_type_title", "tm_title", 35), ("game_type_hint", "tm_hint", 63))
_MENU_AT = (("game_type_at", "tm_at"), ("game_type_title_at", "tm_title_at"), ("game_type_lines_at", "tm_lines_at"),
            ("game_type_hint_at", "tm_hint_at"), ("game_type_picture_at", "tm_pic_at"))
_MENU_RGB = ("panel", "bar", "title", "item", "pick", "pick_bar", "hint")
_MENU_FONT = ("title", "item", "hint")


def _rgba(*values):
    """The first of *values* that is given, as rrggbbaa."""
    h = next(v for v in ((x or "").strip().lstrip("#") for x in values) if v)
    return h if len(h) == 8 else h + "ff"


def _at(key, v):
    w = [_whole(x, -1) for x in (v or "").split()]
    return ["%s %s" % (key, " ".join(str(x) for x in w))] if len(w) == 4 and all(0 <= x <= 100 for x in w) else []


def menu_lines(modes, title=None):
    """PAD-2367: how the game type menu looks, when a mode has a game_type (pbtypes.h reads them before the modes)."""
    t = dict(modes[0]) if modes else {}
    t.update(title or {})
    quiet = ["tm_quiet 1"] if (t.get("attract_champions") or "").strip().lower() in ("off", "no") else []
    if not any(m.get("game_type") for m in modes):
        return quiet if any(table_places(m) for m in modes) else []             # PAD-2491: tables alone
    out = ["%s %s" % (c, t[k].strip()[:n]) for k, c, n in _MENU_TEXT if (t.get(k) or "").strip()]
    for k, c in _MENU_AT:
        out += _at(c, t.get(k))
    out += ["tm_rgb%d %s" % (i, _rgba(t["game_type_%s_color" % k])) for i, k in enumerate(_MENU_RGB)
            if (t.get("game_type_%s_color" % k) or "").strip()]
    out += ["tm_font%d %s" % (i, t["game_type_font_%s" % k].strip()) for i, k in enumerate(_MENU_FONT)
            if (t.get("game_type_font_%s" % k) or "").strip()]
    if (t.get("game_type_picture") or "").strip():
        out.append("tm_pic %s" % media_name(t["game_type_picture"]))
    return out + quiet


def table_places(m):
    """How many places a mode's score table has, 0 none."""
    return max(0, min(10, _whole(m.get("score_table"), 0) or 0))


def type_lines(m):
    """PAD-2367: a mode's game_type, game_over and score_table; the table's colours and fonts are the mode's unless
    it has its own. PAD-2491: ``scores`` is a table with no game type, of the mode's best runs in any game."""
    name, places = (m.get("game_type") or "").strip(), table_places(m)
    if not name and not places:
        return []
    out = ["scores %s" % (m.get("name") or "MODE").strip()[:31]] if not name else ["type %s" % name[:31]] + (["type_over 1"] if (m.get("game_over") or "").strip().lower() == "yes" else [])
    if places < 1:
        return out
    out.append("table %d %d %d %s" % (places, max(5, _whole(m.get("score_table_every"), 45) or 45),
                                      max(2, _whole(m.get("score_table_seconds"), 8) or 8),
                                      re.sub(r"[^A-Za-z0-9_.\-]", "_", mode_slug(m))[:63]))
    out.append("table_title %s" % ((m.get("score_table_title") or "").strip()
                                   or (m.get("name") or "MODE").upper() + " HIGH SCORES")[:63])
    out.append("table_rgb %s %s %s" % (_rgba(m.get("score_table_panel_color"), "000000c8"),
                                       _rgba(m.get("score_table_title_color"), m.get("title_color"), "ffffff"),
                                       _rgba(m.get("score_table_line_color"), m.get("value_color"), "ffdc00")))
    out += _at("table_at", m.get("score_table_at")) + _at("table_pic_at", m.get("score_table_picture_at"))
    for i, (k, own) in enumerate((("score_table_font_title", "font_title"), ("score_table_font_line", "font_value"))):
        f = (m.get(k) or "").strip() or (m.get(own) or "").strip()
        out += ["table_font%d %s" % (i, f)] if f else []
    if (m.get("score_table_picture") or "").strip():
        out.append("table_pic %s" % media_name(m["score_table_picture"]))
    return out


def cfg_text(modes, port, font=None, title=None, watch=None):
    """padmodes.cfg (pbmodes.h reads it) for checked *modes*; *title*: title.cfg's keys (PAD-2136's attract items);
    *watch*: Try it's core.block_watch.Watched, for blocks that say when they run (PAD-2392)."""
    a = port["addr"]
    out = ["# PAD custom modes (PAD-2032): %s %s, %d mode%s" % (port["title"], port["version"], len(modes),
                                                                 "" if len(modes) == 1 else "s"),
           "prog %d %s" % (port["prog_size"], port["prog_fnv"]),
           *(["text %s" % port["text_id"]] if port.get("text_id") else []),
           "proto %s" % port.get("proto", "io"), "bps %d" % port["bps"],
           "tracegame %s %s" % (port["game"], port["version"])]     # PAD-2376: the input trace names the game
    out += ["addr %s %s" % (k, a[k]) for k in sorted(a)]
    if port.get("place_calls"):                     # PAD-2038: the game's calls to its mode starts
        out.append("calls %s" % " ".join(port["place_calls"]))
    out += ball_lines(port)                              # PAD-2367
    if font:
        out.append("font fonts/%s" % font)
    snd = port.get("sound_ids") or {}
    gm = port.get("game_mode_addr") or {}
    index = {m.get("name"): k for k, m in enumerate(modes)}
    out += level_lines(modes, port, title)          # PAD-2130
    out += coop_lines(modes, title)                        # PAD-2137
    out += saved_lines(modes)                       # PAD-2133
    out += comp_lines(modes, title)                 # PAD-2131
    out += idle_lines(modes, title, port)           # PAD-2164
    out += quiet_lines(modes, title, port)          # PAD-2488
    out += practice_lines(modes, port, title)       # PAD-2132, PAD-2372
    out += access_lines(modes, port, title)         # PAD-2138
    out += attract_lines(title or {}, port)         # PAD-2136
    rows, row_at = setting_rows(modes, title)       # PAD-2367
    out += rows
    out += caption_lines(modes, title)              # PAD-2489: after them, whose places the modes keep
    out += menu_lines(modes, title)                 # PAD-2367
    out += hold_lines(port)                         # PAD-2487
    out += list_buttons(modes, port, title)                # PAD-2493
    for m in modes:
        out.append("mode")
        out.append("title %s" % (m.get("title") or m.get("name") or "MODE")[:47])
        out.append("name %s" % (m.get("name") or "")[:63])         # PAD-2293: a mode board names it so
        out.append("file %s" % mode_slug(m)[:47])                    # PAD-2240: startn / endn find it by this
        if (m.get("use_handicap") or "yes").strip().lower() == "no":
            out.append("hc_off 1")
        out += type_lines(m)                        # PAD-2367
        out += hold_of(m, port)                     # PAD-2487
        out += online_lines(m, port)                # PAD-2137
        parent = (m.get("inside") or "").strip()
        if parent in index and parent != m.get("name"):
            out.append("inside %d" % index[parent])
        start = _ids(m.get("start"), port["switch_ids"], True)
        if start:
            out.append("start %s" % " ".join(start))
        out.append("start_count %d" % max(1, _whole(m.get("start_count"), 1)))
        out.append("start_reset %s" % (m.get("start_count_reset") or "game"))
        out.append("start_once %s" % (m.get("start_once") or "no"))
        ev = sum(EV_BITS.get(w, 0) for w in re.split(r"[ ,\t]+", m.get("start_on") or "") if w)
        if ev:
            out.append("start_on %d" % ev)
        after = [w for w in re.split(r"[ ,\t]+", m.get("start_after") or "") if w]
        for w in (sorted(gm) if "any" in after else after):
            if w in gm:
                out.append("after %s %s" % ("t" if gm[w][0] == "timed" else "m", gm[w][1]))
        place = set(port.get("place_modes") or ())      # PAD-2038: in_place_of
        for w in re.split(r"[ ,\t]+", m.get("in_place_of") or ""):
            if w in gm and w in place:
                out.append("place %s %s" % ("t" if gm[w][0] == "timed" else "m", gm[w][1]))
        out += wizard_lines(m, port)                    # PAD-2367
        out += ["myset %d %s" % (i, k) for (fn, k), i in sorted(row_at.items()) if fn == m["file"]]
        if _whole(m.get("start_score"), 0) > 0:
            out.append("start_score %d" % _whole(m.get("start_score"), 0))
        combo = _ids(m.get("start_combo"), port["switch_ids"], True)
        if len(combo) >= 2:
            out.append("combo %s" % " ".join(combo))
            out.append("combo_ms %d" % (1000 * _whole(m.get("combo_seconds"), 5)))
        shots = _ids(m.get("shots"), port["switch_ids"], True) or start
        if shots:
            out.append("shots %s" % " ".join(shots))
        out.append("points %d" % _whole(m.get("points"), 1000000))
        out.append("seconds %d" % _whole(m.get("seconds"), 20))
        out.append("complete %d" % _whole(m.get("complete"), 0))
        out.append("complete_points %d" % _whole(m.get("complete_points"), 0))
        for k, c in (("sound_start", "snd_start"), ("sound_shot", "snd_shot"), ("sound_complete", "snd_complete"),
                     ("sound_end", "snd_end")):
            v = (m.get(k) or "").strip()
            if v in snd:
                out.append("%s %d" % (c, snd[v]))
            elif media_kind(v) == "sound_file":
                out.append("%s_file %s" % (c, media_name(v)))
        if (m.get("sound_channel") or "fanfare") != "fanfare":
            out.append("sound_channel %d" % SOUND_CHANNELS.get(m["sound_channel"], 0))
        out += rule_lines(m, modes, port)           # PAD-2366
        for x in _lines(m, "sound_by_mode"):        # PAD-2492: pbmodes.h's by_mode
            w = x.split(None, 2)
            if len(w) == 3 and w[1] in BY_MODE_WHICH:
                which = BY_MODE_WHICH.index(w[1])
                if w[2] in snd and w[1] != "music":
                    out.append("by_mode %d %d %d" % (_whole(w[0], 0), which, snd[w[2]]))
                elif media_kind(w[2]) == "sound_file":
                    out.append("by_mode %d %d -1 %s" % (_whole(w[0], 0), which, media_name(w[2])))
        for k in ("music", "picture", "video", "video_end"):
            v = (m.get(k) or "").strip()
            if v:
                out.append("%s %s" % (k, media_name(v)))
        for k in ("picture_at", "video_at", "video_end_at", "panel_at", "title_at", "value_at", "timer_at"):    # PAD-2367: the last four
            w = [_whole(x, -1) for x in (m.get(k) or "").split()]
            if len(w) == 4 and all(0 <= x <= 100 for x in w):
                out.append("%s %s" % (k, " ".join(str(x) for x in w)))
        if m.get("video") and (m.get("video_loop") or "yes") == "no":
            out.append("video_loop 0")
        for k in ("font_title", "font_value", "font_timer"):
            if (m.get(k) or "").strip():
                out.append("%s %s" % (k, m[k].strip()))
        lamps = _ids(m.get("lamps"), port["lamp_ids"], False)
        if lamps:
            out.append("lamps %s" % " ".join(lamps[:24]))
            out.append("lamp_mode %d" % lamp_mode(m))
            rgb = (m.get("lamp_color") or "").strip().lstrip("#")
            if re.match(r"^[0-9A-Fa-f]{6}$", rgb):
                out.append("lamp_rgb %x" % lamp_rgb(rgb))
        out += big_rule_lines(m, port)              # PAD-2493
        mb = (m.get("multiball") or "").split()
        if mb:
            out.append("multiball %d %d" % (_whole(mb[0], 2), _whole(mb[1], 10) if len(mb) > 1 else 10))
            on = _ids(m.get("multiball_on"), port["switch_ids"], True)
            if on:
                out.append("multiball_on %s" % " ".join(on))
            if (m.get("multiball_until") or "").strip() == "last_ball":     # PAD-2367
                out.append("multiball_last 1")
            if (m.get("auto_launch") or "").strip().lower() == "no":
                out.append("by_hand 1")
        if (m.get("hold_ball") or "").strip().lower() == "yes":             # PAD-2367
            out.append("hold_ball 1")
        if (m.get("game_sounds") or "").strip():
            out.append("heard %d" % heard_bits(m["game_sounds"]))
        if (m.get("music_duck") or "").strip().lower() not in ("", "game"):
            out.append("duck %d" % duck_share(m["music_duck"]))
        if (m.get("hud") or "").strip().lower() == "yes":
            out.append("hud 1")
        at = _ids(m.get("start_at"), port["switch_ids"], True)
        if at:
            out.append("start_at %s" % " ".join(at))
        ab = (m.get("add_ball") or "").split()
        if ab:
            times = _whole(ab[-1], 0) if re.match(r"^\d+$", ab[-1]) else 1
            sw = _ids(" ".join(ab[:-1] if re.match(r"^\d+$", ab[-1]) else ab), port["switch_ids"], True)
            if sw:
                out.append("add_ball %d %s" % (times, " ".join(sw)))
        if _whole(m.get("ball_save"), 0) > 0:
            out.append("ball_save %d" % _whole(m.get("ball_save"), 0))
        hw = (m.get("coil_hold") or "").split()
        hold = _ids(hw[0], {c: port["coil_ids"][c] for c in port.get("coil_holds") or ()}, False) if hw else []
        if hold and len(hw) >= 2:
            out.append("hold %s %d %d" % (hold[0], _whole(hw[1], 1000), _whole(hw[2], 8) if len(hw) > 2 else 8))
            on = (m.get("coil_hold_on") or "shots").strip()
            if on == "start":
                out.append("hold_on 1")
            elif on != "shots":
                out.append("hold_on 2 %s" % " ".join(_ids(on, port["switch_ids"], True)))
        for k in ("coil_start", "coil_shot", "coil_complete"):
            c = _ids((m.get(k) or "").split()[0] if m.get(k) else "", port["coil_ids"], False)
            if c:
                out.append("%s %s" % (k, c[0]))
        out.append("panel %d" % {"middle": 0, "bottom": 1, "top": 2, "none": 3}.get(m.get("panel") or "middle", 0))
        if m.get("video_mode"):                          # PAD-2037: its video mode plays as it starts
            out.append("vmode %s" % m["video_mode"])
            for sw, coil in _kicks(m.get("start"), port):    # the hole a play held the ball in, kicked out after
                out.append("vkick %s %s" % (sw, coil))
        for k, c in (("title_color", "color_title"), ("value_color", "color_value"), ("timer_color", "color_timer"),
                     ("panel_color", "color_panel")):
            h = (m.get(k) or "").strip().lstrip("#")
            if h:
                out.append("%s %s" % (c, h if len(h) == 8 else h + "ff"))
        if m.get("_blocks"):
            prog = m["_blocks"]
            key = None
            if watch is not None and pb().watch_fits(prog, port):
                key = watch.add(m["file"], pb().watch_names(prog))
            elif watch is not None:
                watch.left_out.append(m.get("name") or m["file"])
            out += pb().cfg_lines(prog, port, pb().files_used(prog), mode_slug(m), key)
        out += code_lines(m, port)                  # PAD-2495
    return "\n".join(out) + "\n"


def build_cfg(mode_dir, port, out_dir, watch=None):
    """Check *mode_dir* and write <out_dir>/padmodes.cfg; Refused with the problems when it is not right."""
    modes, problems = check(mode_dir, port)
    if problems:
        raise Refused("\n".join(problems))
    os.makedirs(out_dir, exist_ok=True)
    title = read_title(mode_dir)
    for v in media_files(modes) + [it["file"] for it in attract_items(title, port) if it["file"]]:   # PAD-2136
        shutil.copyfile(os.path.join(mode_dir, v), os.path.join(out_dir, media_name(v)))
    codes = sorted({m["code"] for m in modes if m.get("code") and not m.get("_blocks")})   # PAD-2495
    for n in codes:
        shutil.copyfile(os.path.join(mode_dir, n + ".so"), os.path.join(out_dir, n + ".so"))
    if codes:
        with open(os.path.join(out_dir, CODE_NAMES), "w", encoding="utf-8", newline="\n") as f:
            f.write(code_names(port))
    for slug in sorted({m["video_mode"] for m in modes if m.get("video_mode")}):   # PAD-2037: its built files
        for n in ms().video_files(mode_dir, slug):
            shutil.copyfile(os.path.join(mode_dir, n), os.path.join(out_dir, n))
    feed = os.path.join(mode_dir, FEED_CFG)
    if os.path.isfile(feed):                        # PAD-2120: the score feed, read beside padmodes.cfg (pb_feed.h)
        shutil.copyfile(feed, os.path.join(out_dir, FEED_CFG))
    buttons = os.path.join(mode_dir, BUTTONS_CFG)
    if os.path.isfile(buttons):
        shutil.copyfile(buttons, os.path.join(out_dir, BUTTONS_CFG))
    said = os.path.join(mode_dir, ms().MJ.CAPTIONS_CFG)
    if os.path.isfile(said):                        # PAD-2489: the callouts' words, read beside padmodes.cfg
        shutil.copyfile(said, os.path.join(out_dir, ms().MJ.CAPTIONS_CFG))
    shows = os.path.join(mode_dir, LIGHTS_FILE)
    if os.path.isfile(shows):                       # PAD-2139: the title's light shows, read beside padmodes.cfg
        shutil.copyfile(shows, os.path.join(out_dir, LIGHTS_FILE))
    # PAD-2135: random clips, PAD-2134: music modes and sounds, read beside padmodes.cfg
    # PAD-2138: and the spoken scores' words
    for n, src in ms().clip_files(mode_dir) + ms().theme_files(mode_dir) + ms().sound_files(mode_dir) + ms().MJ.speak_files(mode_dir) \
            + ms().MJ.light_files(mode_dir):           # PAD-2688: the light shows' patterns
        os.makedirs(os.path.dirname(os.path.join(out_dir, n)), exist_ok=True)
        shutil.copyfile(src, os.path.join(out_dir, n))
    p = os.path.join(out_dir, CFG)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(cfg_text(modes, port, title=title, watch=watch))
        if os.path.isfile(shows):                   # PAD-2139: each show light's lamp number (pb_lights.h)
            f.write("".join("lampid %d %s\n" % (n, name) for n, name in light_ids(shows, port)))
        f.write("".join(ln + "\n" for ln in sound_lines(mode_dir, port, modes, title)))   # PAD-2134
        f.write("".join(ln + "\n" for ln in stock_lines(mode_dir, port)))                 # PAD-2368
        f.write("".join(ln + "\n" for ln in vote_lines(mode_dir, port, modes, title)))           # PAD-2580
        if weekly(mode_dir) and not attract_items(title or {}, port):                     # PAD-2629
            f.write("".join(ln + "\n" for ln in attract_lines(title or {}, port, True)))
    return p, modes


def weekly(mode_dir):
    """PAD-2629: whether the folder's score feed has a challenge of the week, which shows a card in attract."""
    feed = os.path.join(mode_dir, FEED_CFG)
    if not os.path.isfile(feed):
        return False
    with open(feed, encoding="utf-8") as f:
        return any(ln.startswith("weekly ") for ln in f)


def vote_lines(mode_dir, port, modes, title=None):
    """PAD-2580: what tools/padvm/pb_chat.h needs for a chat's votes, with a live score feed in the folder: how many lamps
    the game has, and its own modes (practice's ``prgame`` lines, when the menu has not written them)."""
    feed = os.path.join(mode_dir, FEED_CFG)
    if not os.path.isfile(feed):
        return []
    with open(feed, encoding="utf-8") as f:
        if "live" not in f.read().split("\n"):
            return []
    ids = [int(v) for v in dict(port.get("lamp_ids") or {}).values()]
    games = [] if practice_lines(modes, {}, title) else practice_lines([{"practice": "on"}], port)[1:]
    return (["votelamps %d" % (max(ids) + 1)] if ids else []) + [ln for ln in games if ln.startswith("prgame ")]


def stock_lines(mode_dir, port):
    """PAD-2368: what tools/padvm/pb_stock.h needs for the folder's .stock files: the modes they change, and the game's
    calls to go through PAD for it (the port's "stock" block, made by pbstock.py). Nothing without .stock files."""
    out, tail, sets = [], [], {}
    stock = port.get("stock") or {}
    can, calls, ids = stock.get("modes") or {}, stock.get("calls") or {}, port.get("switch_ids") or {}
    award = False
    for fn in ms().stock_files(mode_dir, port):
        with open(os.path.join(mode_dir, fn), encoding="utf-8", errors="replace") as f:
            row = {k: v.strip() for _n, k, v in ms().MJ.parse_cfg(f.read())}
        name = row.get("mode")
        if name not in can:
            continue
        i = len(out)
        pts = int(re.sub(r"[,_]", "", row["points"])) if "points" in row else -1
        out.append("own %d %d %d %s" % (i, pts, round(float(row.get("points_x", 0)) * 1000), name))
        if ("points" in row or "points_x" in row) and can[name].get("points"):
            tail.append("own_call %d %s" % (i, " ".join(can[name]["points"])))
            award = True
        off = [w for w in row.get("shots_off", "").replace(",", " ").split() if w in (can[name].get("shots_off") or ())]
        direct, gate = calls.get("direct", {}).get(name, {}), calls.get("gate", {}).get(name)
        for w in off:
            tail.append("own_off %d %d %s" % (i, ids[w], w))
            if w in direct:
                tail.append("own_gate %d %d %s" % (i, ids[w], " ".join(direct[w])))
            if gate and w in calls.get("set", {}):
                sets[w] = calls["set"][w]
        if gate and sets.keys() & set(off):
            tail.append("own_gate %d -1 %s" % (i, " ".join(gate)))
    if award:
        tail.append("own_award %s %s" % (calls["last"], " ".join(calls["award_calls"])))
    return out + tail + ["own_set %d %s" % (ids[w], " ".join(s)) for w, s in sorted(sets.items())]


def sound_lines(mode_dir, port, modes=(), title=None):
    """PAD-2134: what pbsounds.h needs from sounds.cfg that only the port knows: the flipper buttons for the settings
    page's Music Mode rows (when level_lines did not write them), and each shot line as ``sndshot <switch number>
    <t|m|-> <game mode address> <file> [<game mode name>]``. The swaps themselves pbsounds.h reads from sounds.cfg."""
    cfg = os.path.join(mode_dir, ms().SOUNDS_CFG)
    themes = bool(ms().theme_files(mode_dir))       # PAD-2497: the Theme row needs the page too
    rows = []
    if os.path.isfile(cfg):
        with open(cfg, encoding="utf-8") as f:
            rows = [ln.rstrip("\r\n").split("\t") for ln in f if ln.strip() and not ln.startswith("#")]
    nmodes = max([len(r[2].split("|")) for r in rows if r[0] == "modes" and len(r) > 2] or [0])
    out = []
    ids = port.get("switch_ids") or {}
    if (themes or nmodes >= 2 or any(r[0] == "attract" for r in rows)) and not level_lines(modes, port, title) \
            and ids.get("left_button") is not None and ids.get("right_button") is not None:
        out.append("pbuttons %d %d" % (ids["left_button"], ids["right_button"]))
    names = {" ".join(n.replace("_", " ").split()).lower(): i for n, i in ids.items()}
    gm = port.get("game_mode_addr") or {}
    for r in rows:
        if r[0] != "shot" or len(r) < 3:
            continue
        sw = names.get(" ".join(r[1].replace("_", " ").split()).lower())
        if sw is None:
            continue
        mode = r[3].strip() if len(r) > 3 else ""
        kind, addr = gm.get(mode, ["", ""]) if mode else ["", ""]
        if mode and not addr:
            continue                                # a game mode this version does not have: the shot never plays
        out.append(" ".join(["sndshot", "%d" % sw, {"timed": "t", "mb": "m"}.get(kind, "-"), addr or "0", r[2]]
                            + ([mode] if mode else [])))
    return out


def light_ids(shows, port):
    """(lamp number, name) of each light lights.show names that the port's game has."""
    ids = dict(port.get("lamp_ids") or [])
    out = []
    with open(shows, encoding="utf-8") as f:
        for ln in f:
            w = ln.split(None, 4)
            if len(w) == 5 and w[0] == "light" and w[4].strip() in ids:
                out.append((int(ids[w[4].strip()]), w[4].strip()))
    return out


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a:
        print(__doc__)
        return 2
    cmd = a.pop(0)
    try:
        if cmd == "port":
            ref = None
            if "--ref" in a:
                i = a.index("--ref")
                with open(a[i + 1], "rb") as f:
                    ref = f.read()
                del a[i:i + 2]
            vid = None
            if "--vid" in a:
                i = a.index("--vid")
                with open(a[i + 1], "rb") as f:
                    vid = f.read()
                del a[i:i + 2]
            fast = "--fast" in a
            a = [x for x in a if x != "--fast"]
            prog, label, title, game, version = a[:5]
            with open(prog, "rb") as f:
                data = f.read()
            port = make_port(data, label, title, game, version, ref=ref, fast=fast,
                             update_name=a[5] if len(a) > 5 else None, vid=vid)
            os.makedirs(PORTS, exist_ok=True)
            with open(os.path.join(PORTS, label + ".json"), "w", encoding="utf-8", newline="\n") as f:
                json.dump(port, f, indent=1)
                f.write("\n")
            print("%s: %d switches, %d lamps, %d coils, %d sounds, fonts %s" % (
                label, len(port["switches"]), len(port["lamps"]), len(port["coils"]), len(port["sounds"]),
                ", ".join(port["fonts"]) or "-"))
        elif cmd == "places":                          # PAD-2036: a port made before it, its shows and places added
            ref = None
            if "--ref" in a:
                i = a.index("--ref")
                with open(a[i + 1], "rb") as f:
                    ref = Prog(f.read())
                del a[i:i + 2]
            with open(a[0], "rb") as f:
                data = f.read()
            port = load_port(a[1])
            if port.get("prog_fnv") != "%016x" % fnv64(data):
                raise Refused("%s is not the program %s was made from" % (a[0], a[1]))
            prog = Prog(data)
            addr = {}
            _leff_calls(prog, ref, addr)
            port["addr"] = dict(sorted(dict(port["addr"], **{k: "%x" % v for k, v in addr.items()}).items()))
            port["lamp_xy"] = lamp_places(prog, ref, port["lamp_ids"])
            port["game_shows"] = game_shows(prog, ref)
            with open(os.path.join(PORTS, a[1] + ".json"), "w", encoding="utf-8", newline="\n") as f:
                json.dump(port, f, indent=1)
                f.write("\n")
            print("%s: %d lamps placed, %d of the game's light shows, leff_start %s" % (
                a[1], len(port["lamp_xy"]), len(port["game_shows"]), port["addr"]["leff_start"]))
        elif cmd == "check":
            modes, problems = check(a[0], load_port(a[1]))
            for p in problems:
                print(p)
            print("%d mode%s, %d problem%s" % (len(modes), "" if len(modes) == 1 else "s", len(problems),
                                               "" if len(problems) == 1 else "s"))
            return 1 if problems else 0
        elif cmd == "cfg":
            p, modes = build_cfg(a[0], load_port(a[1]), a[2])
            print("wrote %s (%d modes)" % (p, len(modes)))
        else:
            print(__doc__)
            return 2
    except Refused as e:
        print(str(e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
