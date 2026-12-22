"""Topper-gated features without the topper (PAD-1010).

Some Stern Spike 2 titles gate an extra software feature on the topper
accessory being fitted.  Venom's Ghost Rider host on the character-select
screen is the headline example (the ticket): buy the $1999 topper and an eighth
host appears; without it the game offers seven.  The game decides the topper is
present with a tiny predicate - ``device_usable(<topper device>)`` - and only
then offers the feature.

HOW THE GATE LOOKS.  Every title carries a ``device_usable(index)`` accessor of
one shape (Venom LE 0x444800)::

    subs r2, r0, #0            ; the device index
    beq  <absent>
    movw/movt r3, <count var>
    ldr  r3, [r3]
    cmp  r2, r3
    blo  <check>
    mov  r0, #0 ; bx lr        ; out of range -> absent
    b    <board status>        ; present iff that board answered on the bus

and, per topper-gated feature, a thin wrapper that asks it about the topper
(Venom's Ghost Rider check, 0x1acc44)::

    mov r0, #<topper index> ; mov r1, #0 ; b/bl device_usable

The topper device is the one whose device-table record names it ``...TOPPER...``
(Venom: device 9 -> node 12 "TOPPER").  The device table is found from the
``get_board`` tail the accessor itself reaches::

    movw/movt r3, <table ptr> ; ldr r3, [r3] ; add r0, r3, r0, lsl #4

each 16-byte record carrying its node at +0xe and a name cell at +8.

The predicate reaches the topper two ways, and they are patched differently:

* a thin standalone wrapper that TAIL-calls it (``...; b device_usable``, Venom's
  Ghost Rider check): rewritten to ``mov r0, #1 ; bx lr`` so it returns
  "present";
* an INLINE call (``...; bl device_usable ; cmp r0, #0 ; ...``, Jaws' challenge
  gate): only the ``bl`` becomes ``mov r0, #1``, so the code that follows reads
  the topper as present.  Writing ``bx lr`` here would return from the middle of
  the feature's own function, so the two forms are never patched alike.

THE PATCH.  :func:`patched_bytes` makes the feature's gate always see the topper,
so the extra character/mode is available on a cabinet that has none.  Only the
gameplay predicate changes: the node-board health layer still reads the real
bus, so a cabinet without the topper drives nothing and raises no node-board
error (the topper boards are optional, flags bit 2 - see PAD-498).  Size
neutral; every site is checked against its expected words.

The gate is found generically (no per-title addresses), but the box is OFFERED
only on the games below, each proven on the emulator that flipping this gate
frees the feature named.  The reason is that the same topper-present predicate
is used two ways across the library: on Venom it gates whether the Ghost Rider
host is offered (flipping it unlocks the host), but on Jaws the matching call
only gates the topper's own DISPLAY while the challenge itself is unlocked by
in-play progress - so flipping it there frees nothing and the box must not
pretend otherwise.  A title joins :data:`FEATURES` once it has been checked,
and never before.
"""
import struct

from .coin_door import _Elf

_MOV_R0_1 = 0xE3A00001          # mov r0, #1
_BX_LR = 0xE12FFF1E             # bx lr

#: ``game program directory -> (what the topper adds that this frees, patch strategy)``.  Only games confirmed on
#: the emulator to unlock, keyed by the game program's own directory name (``venom_le``...), which the caller takes
#: from its firmware path.  The strategy differs because the topper-present check is wired differently per game:
#:
#: * ``"wrapper"`` (Venom): the check is a thin ``device_usable(topper)`` tail-call wrapper the host-select reads
#:   directly - rewrite the wrapper to report present (:func:`_find`).
#: * ``"validity_fn"`` (Jaws): the check is a small "is a valid topper present" predicate (it holds the inline
#:   ``device_usable(topper)`` call) that the mode-of-play menu consults to show the exclusive challenge - force the
#:   whole predicate to return present (:func:`_validity_fn_sites`), which is what the rig proved unlocks it.
#:
#: * ``"board_call"`` (John Wick): the mode-of-play menu asks whether the topper's own node board answers
#:   (``board_usable(<Topper Stepper Motor Board>)``, inline) - make that one call yield present
#:   (:func:`_board_call_sites`).
#:
#: * ``"fitted_fn"`` (Godzilla): the start menu lists KING OF THE MONSTERS TIME ATTACK only when the game's own
#:   "is the topper fitted" function says so.  That function holds the inline ``device_usable(topper)`` call and then
#:   checks the topper board's Stern part number (or a node board's serial against a short list), so a topper board
#:   that merely answers on the bus is not enough.  Force that one function to report fitted
#:   (:func:`_fitted_fn_sites`); the game's other topper checks (its lights) are left alone.
#:
#: Games whose topper content is gated another way (the topper-mode titles' checks only drive the topper display;
#: the many light/motor toppers) are deliberately absent.
FEATURES = {
    "venom_le": ("the Ghost Rider host on the character-select screen", "wrapper"),
    "venom_pro": ("the Ghost Rider host on the character-select screen", "wrapper"),
    "jaws_le": ('the "The Shark Is Broken" challenge in the mode-of-play menu', "validity_fn"),
    "jaws_pro": ('the "The Shark Is Broken" challenge in the mode-of-play menu', "validity_fn"),
    "john_wick_le": ('the "Tick Tock Mr. Wick" challenge in the mode-of-play menu', "board_call"),
    "john_wick_pro": ('the "Tick Tock Mr. Wick" challenge in the mode-of-play menu', "board_call"),
    # PAD-2104: Premium runs the LE program
    "godzilla_le": ('the "King of the Monsters Time Attack" challenge in the mode-of-play menu', "fitted_fn"),
    "godzilla_pro": ('the "King of the Monsters Time Attack" challenge in the mode-of-play menu', "fitted_fn"),
}


def challenge_of(game_dir):
    """The name of the start menu challenge the game lists only with a topper fitted (:data:`FEATURES`), "" when none."""
    words = (FEATURES.get(game_dir) or ("",))[0]
    return words.split('"')[1] if '" challenge' in words else ""


def _imm16(x):
    return ((x >> 4) & 0xF000) | (x & 0xFFF)


def _words(elf):
    off, va, fsz = elf.text
    n = fsz // 4
    return va, struct.unpack_from("<%dI" % n, elf.b, off), n


def _bl_target(va, w):
    """The target of a ``b``/``bl`` (cond AL) at *va*, else None."""
    if (w & 0x0E000000) != 0x0A000000 or (w >> 28) != 0xE:
        return None
    off = w & 0xFFFFFF
    if off & 0x800000:
        off -= 1 << 24
    return va + 8 + off * 4


def _find_device_usable(w, base, n):
    """Every ``device_usable`` accessor address by its shape (see the module doc)."""
    out = []
    for i in range(n - 9):
        if (w[i] == 0xE2502000                                   # subs r2, r0, #0
                and (w[i + 1] & 0xFF000000) == 0x0A000000        # beq
                and (w[i + 2] & 0xFFF0F000) == 0xE3003000        # movw r3, count
                and (w[i + 3] & 0xFFF0F000) == 0xE3403000        # movt r3, count
                and w[i + 4] == 0xE5933000                       # ldr r3, [r3]
                and w[i + 5] == 0xE1520003                       # cmp r2, r3
                and (w[i + 6] & 0xFF000000) == 0x3A000000        # blo
                and w[i + 7] == 0xE3A00000                       # mov r0, #0
                and w[i + 8] == 0xE12FFF1E                       # bx lr
                and (w[i + 9] & 0xFF000000) == 0xEA000000):      # b <board status>
            out.append((base + 4 * i, _bl_target(base + 4 * i + 36, w[i + 9])))
    return out


def _at(w, base, n, va):
    i = (va - base) // 4
    return w[i] if 0 <= i < n else None


def _device_table(elf, w, base, n, board_check):
    """The device table's base address, reached from *board_check* (the accessor's tail): its first ``bl`` is
    ``get_board``, whose ``movw/movt r3, <tbl ptr> ; ldr r3, [r3] ; add r0, r3, r0, lsl #4`` names the pointer."""
    get_board = None
    for k in range(0, 12):
        x = _at(w, base, n, board_check + 4 * k)
        if x is None:
            break
        if (x & 0x0F000000) == 0x0B000000 and (x >> 28) == 0xE:
            get_board = _bl_target(board_check + 4 * k, x)
            break
    if get_board is None:
        return None
    for k in range(0, 24):
        a = get_board + 4 * k
        x0, x1, x2, x3 = (_at(w, base, n, a + 4 * j) for j in range(4))
        if (x0 is not None and (x0 & 0xFFF0F000) == 0xE3003000 and x1 is not None
                and (x1 & 0xFFF0F000) == 0xE3403000 and x2 == 0xE5933000 and x3 == 0xE0830200):
            ptr = _imm16(x0) | (_imm16(x1) << 16)
            o = elf.off(ptr)
            if o is None:
                return None
            tbl = struct.unpack_from("<I", elf.b, o)[0]
            return tbl if elf.off(tbl) is not None else None
    return None


def _device_name(elf, table, idx):
    """The English name of device *idx* (record +8 -> name cell -> first language string)."""
    rec = elf.off(table + 16 * idx)
    if rec is None:
        return None
    cell = struct.unpack_from("<I", elf.b, rec + 8)[0]
    o = elf.off(cell)
    if o is None:
        return None
    return elf.cstr(struct.unpack_from("<I", elf.b, o)[0])


#: Topper SUB-devices whose presence check drives hardware, not a feature: a cabinet without the topper must never
#: be told these are fitted (a motor would home against a switch that never comes; see King Kong's "Cannot detect
#: Topper Kong Mechanism").  The feature gate is always the MAIN topper board ("TOPPER", "Topper 1", "R2-D2 Topper").
_SUBDEVICE = ("MOTOR", "STEPPER", "MECH", "WHEEL", "OPTO", "LIGHT", " EYE", " GI")


def _is_main_topper(name):
    u = (name or "").upper()
    return "TOPPER" in u and not any(s in u for s in _SUBDEVICE)


def _gates(w, base, n, usables):
    """``[(va, idx, link)]`` for every ``mov r0, #idx ; mov r1, #k ; b/bl device_usable`` gate: *va* is the first
    word, *link* True for an inline ``bl`` call, False for a tail-call ``b`` wrapper."""
    tgts = {u for u, _b in usables}
    out = []
    for i in range(n - 2):
        if (w[i] & 0xFFFFF000) == 0xE3A00000 and ((w[i] >> 12) & 0xF) == 0 \
                and (w[i + 1] & 0xFFFFF000) == 0xE3A01000:
            x = w[i + 2]
            if (x & 0x0E000000) != 0x0A000000 or (x >> 28) != 0xE:
                continue
            if _bl_target(base + 4 * (i + 2), x) in tgts:
                out.append((base + 4 * i, w[i] & 0xFF, bool((x >> 24) & 1)))
    return out


def _find(elf_bytes):
    """``{"sites": [(va, old word, new word)], "devices": [names]}`` for a build whose game code asks whether the
    topper is present through the device_usable shape, else None.  Title-agnostic: finding the gate does not mean
    flipping it frees a feature - see :data:`FEATURES` and :func:`plan`."""
    try:
        elf = _Elf(elf_bytes)
    except (ValueError, struct.error):
        return None
    base, w, n = _words(elf)
    usables = _find_device_usable(w, base, n)
    if not usables:
        return None
    board_of = {u: b for u, b in usables}
    # the device table each accessor reaches (they share get_board; take the first that resolves)
    table = None
    for u, b in usables:
        if b is not None:
            table = _device_table(elf, w, base, n, b)
            if table:
                break
    if table is None:
        return None
    sites, devices = [], []
    for va, idx, link in _gates(w, base, n, usables):
        name = _device_name(elf, table, idx)
        if not _is_main_topper(name):
            continue
        if link:
            # inline `bl device_usable`: make the call itself yield "present", leaving the function's flow intact
            sites.append((va + 8, _at(w, base, n, va + 8), _MOV_R0_1))
        else:
            # tail-call wrapper `b device_usable`: it IS the predicate - return "present"
            sites.append((va, _at(w, base, n, va), _MOV_R0_1))
            sites.append((va + 4, _at(w, base, n, va + 4), _BX_LR))
        devices.append(name)
    if not sites:
        return None
    return {"sites": sites, "devices": devices}


def _validity_fn_sites(elf_bytes):
    """Jaws-style: the two words at the entry of the "is a valid topper present" predicate - the function that holds
    the inline ``device_usable(topper)`` call - rewritten to ``mov r0, #1 ; bx lr`` so it always reports present.
    Proven on the emulator to put THE SHARK IS BROKEN back in the mode-of-play menu without the topper.  ``None`` if
    no such predicate is found."""
    try:
        elf = _Elf(elf_bytes)
    except (ValueError, struct.error):
        return None
    base, w, n = _words(elf)
    usables = _find_device_usable(w, base, n)
    if not usables:
        return None
    table = None
    for u, b in usables:
        if b is not None:
            table = _device_table(elf, w, base, n, b)
            if table:
                break
    out = []
    for va, idx, link in _gates(w, base, n, usables):
        if not link:                                    # only the inline-call form sits inside such a predicate
            continue
        name = _device_name(elf, table, idx) if table else None
        if not _is_main_topper(name):
            continue
        i = (va - base) // 4                            # the function start: the push {..., lr} above the call
        start = next((k for k in range(i, max(0, i - 600), -1)
                      if (w[k] & 0xFFFF4000) == 0xE92D4000), None)
        if start is None:
            continue
        entry = base + 4 * start
        out.append((entry, w[start], _MOV_R0_1))
        out.append((entry + 4, w[start + 1], _BX_LR))
    return out or None


def _fitted_fn_sites(elf_bytes):
    """Godzilla: the entry of the "is the topper fitted" function rewritten to ``mov r0, #1 ; bx lr``.  It is the
    function that holds the inline ``device_usable(topper)`` call AND, after it, divides a board value by 100
    (``movw/movt rX, #0x51eb851f``) to compare the topper board's part number.  The game's other inline topper checks
    (the ones that only drive the topper's lights) have no such test and are left alone.  Proven on the emulator:
    no topper, KING OF THE MONSTERS TIME ATTACK is listed, picked and played.  ``None`` if absent."""
    try:
        elf = _Elf(elf_bytes)
    except (ValueError, struct.error):
        return None
    base, w, n = _words(elf)
    usables = _find_device_usable(w, base, n)
    if not usables:
        return None
    table = None
    for u, b in usables:
        if b is not None:
            table = _device_table(elf, w, base, n, b)
            if table:
                break
    out = []
    for va, idx, link in _gates(w, base, n, usables):
        if not link or not table or not _is_main_topper(_device_name(elf, table, idx)):
            continue
        i = (va - base) // 4
        div100 = any((w[k] & 0xFFF00000) == 0xE3000000 and (w[k] & 0xF0FFF) == 0x8051F
                     and (w[k + 1] & 0xFFF00000) == 0xE3400000 and (w[k + 1] & 0xF0FFF) == 0x501EB
                     for k in range(i + 3, min(n - 1, i + 40)))
        if not div100:
            continue
        # walk back to the function's push; a return on the way means the entry is not there (already patched to
        # `mov r0, #1 ; bx lr`), and walking on would land in the function before it
        start = None
        for k in range(i, max(0, i - 600), -1):
            if (w[k] & 0xFFFF4000) == 0xE92D4000:
                start = k
                break
            if w[k] == _BX_LR or (w[k] & 0xFFFF8000) == 0xE8BD8000:
                break
        if start is None:
            continue
        entry = base + 4 * start
        if (entry, w[start], _MOV_R0_1) not in out:
            out += [(entry, w[start], _MOV_R0_1), (entry + 4, w[start + 1], _BX_LR)]
    # one fitted check per program; two would mean the shape matched something it should not
    return out if len(out) == 2 else None


def _name_group(elf, name):
    """The address of the five-language name cell for board *name* (five copies of one string pointer, then 0)."""
    i = elf.b.find(name.encode() + b"\0")
    if i < 0 or elf.va(i) is None:
        return None
    j = elf.b.find(struct.pack("<I", elf.va(i)) * 5)
    return elf.va(j) if j >= 0 and j % 4 == 0 else None


def _is_name_group(elf, g):
    w = [elf.word(g + 4 * k) for k in range(6)]
    return None not in w and w[0] != 0 and len(set(w[:5])) == 1 and w[5] == 0


def _board_index(elf, name):
    """Index of the board called *name* in the node-board table: 16-byte records whose +8 is a name cell.  The
    table is walked back from the board's own record to its first, so nothing here is an address."""
    g = _name_group(elf, name)
    if g is None:
        return None
    k = elf.b.find(struct.pack("<I", g))
    while k >= 0 and (k % 4 or elf.va(k) is None):
        k = elf.b.find(struct.pack("<I", g), k + 1)
    if k < 0:
        return None
    rec = elf.va(k) - 8
    first = rec
    while _is_name_group(elf, elf.word(first - 16 + 8) or 0):
        first -= 16
    return (rec - first) // 16


def _board_call_sites(elf_bytes, board="Topper Stepper Motor Board"):
    """John Wick: the mode-of-play menu offers TICK TOCK MR. WICK only when the topper's own board answers - an
    inline ``mov r0, #<board> ; mov r1, #0 ; bl board_usable`` (board_usable resolves the board's node and reads its
    present bit in the node census).  Rewrite each such inline ``bl`` to ``mov r0, #1``.  The tail-call ``b`` forms
    of the same question (the topper-light/motor drivers) are left alone, so nothing drives a board that is not
    there.  Proven on the emulator: topper off, the challenge is listed, selected and played.  ``None`` if absent."""
    try:
        elf = _Elf(elf_bytes)
    except (ValueError, struct.error):
        return None
    k = _board_index(elf, board)
    if not k or k > 0xFF:
        return None
    base, w, n = _words(elf)
    mov_k, mov_0 = 0xE3A00000 | k, 0xE3A01000
    calls = []
    for i in range(3, n):
        x = w[i]
        if (x & 0x0E000000) != 0x0A000000 or (x >> 28) != 0xE:
            continue
        before = w[i - 3:i]                             # the call's arguments, set up just above it
        if mov_k in before and mov_0 in before:
            calls.append((base + 4 * i, bool((x >> 24) & 1), _bl_target(base + 4 * i, x)))
    if not calls:
        return None
    # the board-usable function is the one every such call goes to
    tgts = [t for _va, _l, t in calls]
    usable = max(set(tgts), key=tgts.count)
    sites = [(va, _at(w, base, n, va), _MOV_R0_1) for va, link, t in calls if t == usable and link]
    return sites or None


def plan(elf_bytes, title=None):
    """The unlock for *title* (its game program directory name), or None.  Offered only on the games in
    :data:`FEATURES`, each confirmed on the emulator; the result carries the ``feature`` text for the box.  The
    patch is found by the game's strategy (see :data:`FEATURES`).  A game not in the table is offered nothing even
    when :func:`_find` locates a topper gate in it."""
    entry = FEATURES.get(title)
    if entry is None:
        return None
    feature, strategy = entry
    if strategy == "wrapper":
        p = _find(elf_bytes)
    elif strategy == "validity_fn":
        sites = _validity_fn_sites(elf_bytes)
        p = {"sites": sites, "devices": []} if sites else None
    elif strategy == "fitted_fn":
        sites = _fitted_fn_sites(elf_bytes)
        p = {"sites": sites, "devices": []} if sites else None
    elif strategy == "board_call":
        sites = _board_call_sites(elf_bytes)
        p = {"sites": sites, "devices": []} if sites else None
    else:
        return None
    if not p:
        return None
    p["feature"] = feature
    return p


def patched_bytes(elf_bytes, p=None):
    """*elf_bytes* with every topper-present predicate rewritten to report the topper present (see the module
    doc).  Same size; every site must hold its expected word."""
    p = p or _find(elf_bytes)
    if not p:
        raise ValueError("this build has no topper-gated feature this app can unlock")
    elf = _Elf(elf_bytes)
    out = bytearray(elf_bytes)
    for va, old, new in p["sites"]:
        o = elf.off(va)
        if o is None or struct.unpack_from("<I", out, o)[0] != old:
            raise ValueError("the topper patch site at 0x%x is not what was planned" % va)
        struct.pack_into("<I", out, o, new)
    return bytes(out)
