"""Port line for phone Wi-Fi QR codes on a Spike 2 or Spike 3 build, read from the game's own code (PAD-1894;
PAD-2143 for Spike 3: :func:`lines_a64`; MODE_SDK.md "Phone Wi-Fi QR codes").

DoomWalrus666: "Can we make the game read the QR code from a smart phone sharing the Wi-Fi access?" Stern's game
already joins Wi-Fi from a scanned code (Stern Insider Connected Setup > Scan WiFi QR Code), but it reads only Stern's
own layout: fields split on ';', the network name in an "S:" field and the password in a "P:" one. A phone's share
code is "WIFI:S:<name>;T:WPA;P:<password>;H:false;;" (Android puts S: first; other phones T: first), with \\ ; , : and
" escaped by a backslash. Android's code loses the network name ("WIFI:S:<name>" is the first field, which does not
start with "S:"), and an escaped character reaches the network as typed in the code.

The scanner's text reaches the game as a node message whose bytes the framework's store routine keeps, with a "T"
(scanned in the operator menu) or "X" in front, for the Wi-Fi screen's parser (NetworkQrParser) to read when it opens:

    the store (Godzilla Pro 1.16 0x3d6a28):   cmp r2, #0 ; movw/movt ip, "T" ; push {..., lr} ; movw/movt r3, "X" ;
                                              ... string(<bytes>, <length>) ; insert(0, prefix) ;
                                              ldr r0, =<the kept text> ; assign
    the parser's caller (0x3de954):           movw/movt rG, <globals> ; ... add r1, rG, #<kept text> ; bl <parser>
    the parser (0x3d6d5c):                    ... movw/movt r1, "REG:T:WPA" ...

  site  wifi_qr_store   the store, (bytes, length, in the menu) (wrapped: the runtime rewrites a phone's code into
                        Stern's layout before the game keeps it)

Read-only (bytes in, lines out).
"""
from .portchallenge import Elf, bl_target

PUSH_LR_MASK, PUSH_LR = 0xFFFF4000, 0xE92D4000
CMP_R2_0 = 0xE3520000
SITE = "wifi_qr_store"


def _movw(w):
    """(rd, imm16) of a `movw rd, #imm`, or None."""
    if w & 0xFFF00000 != 0xE3000000:
        return None
    return w >> 12 & 0xF, (w >> 4 & 0xF000) | (w & 0xFFF)


def _movt(w):
    if w & 0xFFF00000 != 0xE3400000:
        return None
    return w >> 12 & 0xF, (w >> 4 & 0xF000) | (w & 0xFFF)


def _loads(e, i, back=8, ahead=8):
    """{rd: address} of the movw/movt pairs around word ``i`` of the text."""
    out, lo = {}, {}
    w = e.words
    for k in range(max(0, i - back), min(len(w), i + ahead)):
        m = _movw(w[k])
        if m:
            lo[m[0]] = m[1]
        t = _movt(w[k])
        if t and t[0] in lo:
            out[t[0]] = t[1] << 16 | lo[t[0]]
    return out


def _string_va(e, text):
    o = e.d.find(text.encode() + b"\0")
    while o > 0 and e.d[o - 1] != 0:      # a tail of a longer string is not it
        o = e.d.find(text.encode() + b"\0", o + 1)
    return e.va(o) if o > 0 else None


def _refs(e, va):
    """Word indexes of the text where a movw/movt pair ends in ``va``."""
    lo16, hi16 = va & 0xFFFF, va >> 16
    out = []
    w = e.words
    for k, word in enumerate(w):
        t = _movt(word)
        if t and t[1] == hi16:
            for j in range(k - 1, max(-1, k - 8), -1):
                m = _movw(w[j])
                if m and m[0] == t[0]:
                    if m[1] == lo16:
                        out.append(k)
                    break
    return out


def _start(e, k, back=1200):
    """The word index of the push {..., lr} that opens the function holding word ``k``."""
    for j in range(k, max(-1, k - back), -1):
        if e.words[j] & PUSH_LR_MASK == PUSH_LR:
            return j
    return None


def _add_imm(w):
    """(rd, rn, imm) of an `add rd, rn, #imm` (rotated immediates), or None."""
    if w & 0xFFF00000 != 0xE2800000:
        return None
    rot, imm = (w >> 8 & 0xF) * 2, w & 0xFF
    return w >> 12 & 0xF, w >> 16 & 0xF, ((imm >> rot) | (imm << (32 - rot))) & 0xFFFFFFFF if rot else imm


def find(e):
    """(address of the store, why-not) on a parsed build."""
    reg = _string_va(e, "REG:T:WPA")
    if reg is None:
        return None, "no Wi-Fi QR parser (REG:T:WPA) in this build"
    refs = _refs(e, reg)
    parsers = {_start(e, k) for k in refs} - {None}
    if len(parsers) != 1:
        return None, "the Wi-Fi QR parser is not one function (%d)" % len(parsers)
    pi = parsers.pop()
    parser = e.text_va + 4 * pi
    callers = [k for k, w in enumerate(e.words) if bl_target(e.text_va + 4 * k, w) == parser]
    kept = set()
    for k in callers:
        regs = _loads(e, k, back=10, ahead=0)
        for j in range(k - 1, max(-1, k - 6), -1):
            a = _add_imm(e.words[j])
            if a and a[0] == 1 and a[1] in regs:
                kept.add((regs[a[1]] + a[2]) & 0xFFFFFFFF)
                break
    if len(kept) != 1:
        return None, "the parser's text is not one place (%d)" % len(kept)
    kept = kept.pop()
    t_va, x_va = _string_va(e, "T"), None
    stores = []
    for k, w in enumerate(e.words):
        # ldr rN, [pc, #imm] (up) loading the kept text's address
        if w & 0xFFFF0000 not in (0xE59F0000,) or w & 0xF000 != 0:
            continue
        lit = e.text_va + 4 * k + 8 + (w & 0xFFF)
        o = e.off(lit)
        if o is None or e.word(lit) != kept:
            continue
        for j in range(k - 1, max(-1, k - 40), -1):
            if e.words[j] == CMP_R2_0:
                regs = _loads(e, j, back=0, ahead=8)
                strs = {e.cstr(v) for v in regs.values()}
                if {"T", "X"} <= strs:
                    stores.append(j)
                break
    stores = sorted(set(stores))
    if len(stores) != 1:
        return None, "the scan's store is not one function (%d)" % len(stores)
    return e.text_va + 4 * stores[0], ""


# ---- PAD-2143: the same store in a Spike 3 (64-bit ARM) program -----------------------------------------------------
# Every Spike 3 title has Stern's Scan WiFi QR Code and the same parser (NetworkQrParser, "REG:T:WPA"). The store is the
# same function, (bytes x0, length w1 & 0xffff, in the menu bit 0 of w2), built by GCC for AArch64 (Pokemon LE 0.88
# 0x7ed130, AC/DC Remastered 0.87 its own):
#     the store:          ... tbz w2, #0, <X> ; mov wN, #'T' ; ...          <X>: mov wN, #'X' ; ... ; b back
#                         ... adrp xG, <globals> ; add xK, xG, #<off> ; ... the kept text (a std::string) assigned
#     the parser's caller ... adrp xG, <globals> ; add xG, xG, #<off> ; add xK, xG, #<off2> ; mov x1, xK ; bl <parser>
#     the parser          ... adrp x0, <"REG:T:WPA"> ; add x0, x0, #<lo> ...
TBZ_W2_0_MASK, TBZ_W2_0 = 0xFFF8001F, 0x36000002       # tbz w2, #0, <label>
MOVZ_W_MASK = 0xFFFFFFE0                                # movz wN, #imm16 (no shift): the rd bits left out
MOVZ_W_T, MOVZ_W_X = 0x52800000 | ord("T") << 5, 0x52800000 | ord("X") << 5


def _a64_values(words, va0):
    """{register: value} of the adrp / add-immediate / mov-register chains in *words* read straight through (branches
    not followed): a ``bl`` forgets the registers a call may change (x0-x18, x30), a ``movz`` its own."""
    from .screen_time import _a64_adrp
    regs = {}
    for k, w in enumerate(words):
        w = int(w)
        if (w & 0x9F000000) == 0x90000000:                  # adrp
            regs[w & 31] = _a64_adrp(va0 + 4 * k, w)
        elif (w & 0xFF800000) == 0x91000000:                 # add xd, xn, #imm{, lsl 12}
            rd, rn, imm = w & 31, (w >> 5) & 31, (w >> 10) & 0xFFF
            if w & 0x00400000:
                imm <<= 12
            if rn in regs and rn != 31:
                regs[rd] = regs[rn] + imm
            else:
                regs.pop(rd, None)
        elif (w & 0xFFE0FFE0) == 0xAA0003E0:                 # mov xd, xm (orr xd, xzr, xm)
            rd, rm = w & 31, (w >> 16) & 31
            if rm in regs:
                regs[rd] = regs[rm]
            else:
                regs.pop(rd, None)
        elif (w & 0xFC000000) == 0x94000000:                 # bl: the caller-saved registers are the callee's
            for r in list(regs):
                if r <= 18 or r == 30:
                    del regs[r]
        elif (w & 0x7F800000) == 0x52800000:                 # movz
            regs.pop(w & 31, None)
    return regs


def _cstr_va64(p, text):
    o = p.b.find(b"\0" + text.encode() + b"\0")
    return p.off2va(o + 1) if o >= 0 else None


def find_a64(p):
    """(address of the store, why-not) on a Spike 3 program (a :class:`.stock_scan64.Program64`)."""
    import numpy as np
    from .screen_time import _a64_adrp
    reg = _cstr_va64(p, "REG:T:WPA")
    if reg is None:
        return None, "no Wi-Fi QR parser (REG:T:WPA) in this build"
    parsers = {p.func_start(u) for _a, u, _k in p.address_sites(reg)}
    if len(parsers) != 1:
        return None, "the Wi-Fi QR parser is not one function (%d)" % len(parsers)
    parser = parsers.pop()
    kept = set()
    for c in p.callers(parser):
        f = p.func_start(c)
        lo = max(f, c - 4 * 24)
        i0 = (lo - p.tlo) // 4
        v = _a64_values(p.tw[i0:(c - p.tlo) // 4], lo).get(1)
        if v is not None:
            kept.add(v)
    if len(kept) != 1:
        return None, "the parser's text is not one place (%d)" % len(kept)
    kept = kept.pop()
    tw = p.tw
    stores = set()
    for i in np.nonzero((tw & TBZ_W2_0_MASK) == TBZ_W2_0)[0].tolist():
        va = p.tlo + 4 * i
        f = p.func_start(va)
        if va - f > 4 * 24:                                 # the choice is made as the function opens
            continue
        imm14 = (int(tw[i]) >> 5) & 0x3FFF
        if imm14 & 0x2000:
            imm14 -= 0x4000
        j = i + imm14
        if not 0 <= j < len(tw) or (int(tw[j]) & MOVZ_W_MASK) != MOVZ_W_X:
            continue
        rd = int(tw[j]) & 31
        if not any(int(tw[k]) == MOVZ_W_T | rd for k in range(i + 1, min(len(tw), i + 4))):
            continue
        n = (p.next_start(f) - f) // 4
        fi = (f - p.tlo) // 4
        words = tw[fi:fi + min(n, 1024)]
        # the kept text's address made anywhere in the function (an adrp / add chain)
        vals, cur = set(), {}
        for k, w in enumerate(words.tolist()):
            if (w & 0x9F000000) == 0x90000000:
                cur[w & 31] = _a64_adrp(f + 4 * k, w)
            elif (w & 0xFF800000) == 0x91000000 and ((w >> 5) & 31) in cur and (w >> 5) & 31 != 31:
                cur[w & 31] = cur[(w >> 5) & 31] + (((w >> 10) & 0xFFF) << (12 if w & 0x00400000 else 0))
                vals.add(cur[w & 31])
        if kept in vals:
            stores.add(f)
    if len(stores) != 1:
        return None, "the scan's store is not one function (%d)" % len(stores)
    return stores.pop(), ""


def lines_a64(data):
    """([port lines], why-not) for a Spike 3 program's bytes (or a parsed Program64)."""
    from .stock_scan64 import Program64, ScanError
    try:
        p = data if isinstance(data, Program64) else Program64(data)
        at, why = find_a64(p)
    except (ScanError, IndexError, ValueError, TypeError) as exc:
        return [], "could not read this build (%s)" % exc
    if at is None:
        return [], why
    return ["site %s  0x%08x 0x%08x 0x%08x" % (SITE, at, p.word(at), p.word(at + 4))], ""


def _is_a64(data):
    if isinstance(data, Elf):
        return False
    head = bytes(data[:5]) if not hasattr(data, "tw") else b"\x7fELF\x02"
    return head[:4] == b"\x7fELF" and head[4:5] == b"\x02"


def lines(data):
    """([port lines], why-not) for a build's bytes (or a parsed :class:`Elf`). PAD-2143: a Spike 3 program's too."""
    if _is_a64(data):
        return lines_a64(data)
    e = data if isinstance(data, Elf) else Elf(data)
    try:
        at, why = find(e)
    except (IndexError, ValueError, TypeError) as exc:       # a build of another shape: no line, and why
        return [], "could not read this build (%s)" % exc
    if at is None:
        return [], why
    return ["site %s  0x%08x 0x%08x 0x%08x" % (SITE, at, e.word(at), e.word(at + 4))], ""
