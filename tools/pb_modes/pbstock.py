"""Finds what each of a Pinball Brothers game's own modes scores and listens to (PAD-2368), and writes the port's
"stock" block:

    python pbstock.py ports/<port>.json <game program> [<sibling program with symbols> <its port>]

A mode is a source file of the game (the debug information names it) that awards points or handles shots; it goes by its
name in the port's game_modes when it has one there.  "points" lists the mode's own calls to the scoring functions.
"shots_off" lists the switches whose shots reach it: calls made from callset_sw_<switch>, and calls made while the game
hands a shot round (award_shot, callset_<shot>_shot).  "calls" holds what only the runtime needs (tools/padvm/pb_stock.h).
A stripped program's functions are named after its sibling's first.
"""
import collections
import difflib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "spooky_emu", "modes", "unity")]
import mkpbmodes as mk                                                        # noqa: E402

CORE = re.compile(r"^(score|ladder|callset|shot|service|test|coin|replay|game_menu|initials|high_scores?|hstd|event-audit|"
                  r"tilt|timedmode|timer|misc|mbmode|multiball|global|window|adj|audit|status|amode|abort|flipcode|"
                  r"plunger|bonus|match|autoplay|left_flipper|right_flipper|leffs?|deffs?|native|device|player)\w*$|"
                  r"test|menu|_leffs?$|_deffs?$|sound|effect|motor|^modes?$|magnets?$|music|lamp|"
                  r"speech|divert|_posts?$|^log$|animation|pause_timer|kickback")
AWARD = re.compile(r"^(score(_long|_int|_multiple|_long_multiple|_long_unmultiplied|_int_unmultiplied|_j|_mode_boosted|"
                   r"_no_multiplier|_stugan_jackpot|_award)?|(fixed|generic)_ladder_score\w*)$")


def sources(prog):
    """-> f(address): the stem of the source file it was built from."""
    dw = prog.elf.get_dwarf_info()
    ar, names = dw.get_aranges(), {}

    def of(va):
        cu = ar.cu_offset_at_addr(va)
        if cu is None:
            return ""
        if cu not in names:
            top = dw._parse_CU_at_offset(cu).get_top_DIE()
            n = top.attributes["DW_AT_name"].value.decode("latin-1")
            names[cu] = os.path.splitext(os.path.basename(n))[0]
        return names[cu]
    return of


def calls(prog):
    """-> [(site, function it is in, function it calls)] for every call and jump between two named functions."""
    import bisect
    text = range(prog.text_at, prog.text_at + len(prog.text))
    fn = sorted((va, n) for n, (va, _s) in prog.sym.items() if va in text)
    at, name = [va for va, _n in fn] + [text.stop], {}
    for va, n in fn:
        name.setdefault(va, n)
    out = []
    for m in re.finditer(rb"[\xe8\xe9]", prog.text):
        site = prog.text_at + m.start()
        to = site + 5 + int.from_bytes(prog.text[m.start() + 1:m.start() + 5], "little", signed=True)
        if to in name:
            va = at[bisect.bisect_right(at, site) - 1]
            if to != va:
                out.append((site, name[va], name[to]))
    real = {}                                       # a byte inside another instruction is not a call
    for s, f, t in out:
        real.setdefault(f, []).append(s)
    good = set()
    for f in real:
        va = prog.sym[f][0]
        good |= {i.address for i in mk._insns(prog, va, prog.sym[f][1] or at[bisect.bisect_right(at, va)] - va)}
    return [c for c in out if c[0] in good]


def _last_score(prog, va):
    """Where the scoring functions keep the amount score_award takes: what this one copies its own into."""
    stored = 0
    for i in mk._insns(prog, va, 64):
        last = i.op_str.split(", ")[-1]
        to = int(last, 16) if i.mnemonic == "mov" and last.startswith("0x") else mk._ref(i) if i.mnemonic == "lea" else 0
        if to and to > prog.text_at + len(prog.text):
            return to
        if i.op_str.startswith("dword ptr [rip"):
            stored = mk._ref(i)
        if i.mnemonic in ("ret", "jmp"):
            break
    return stored


def game_modes(prog, port, src):
    """{source file: the game modes the port knows in it}"""
    named = {}
    for g, (_kind, h) in port["game_mode_addr"].items():
        for o in range(0, 64, 8):
            f = src(prog.q(int(h, 16) + o)) if prog.off(int(h, 16) + o) is not None else ""
            if f and not CORE.search(f):
                named.setdefault(f, []).append(g)
                break
    return named


def scan(prog, port, src=None, named=None):
    src, all_calls = src or sources(prog), calls(prog)
    named = named or game_modes(prog, port, src)
    sws = {s.lower(): s for s in port["switches"] if s and not mk.ms().STOCK_NEVER.search(s)}
    va = {n: v for n, (v, _s) in prog.sym.items()}
    taken = {g for v in named.values() for g in v}

    def mode(fn):
        f = src(va[fn])
        if not f or CORE.search(f):
            return None
        gs = sorted(named.get(f, []), key=len, reverse=True)
        return next((g for g in gs if fn.startswith(re.sub(r"_(mb|mode)$", "", g))), gs[-1] if gs else
                    f if f not in taken else None)
    # who hands a shot round: award_shot and what it calls named callset_*
    ring = {f for _s, f, _t in all_calls if f == "award_shot" or re.match(r"callset_(?!sw_)\w+_shot$", f)}
    lead = {f for _s, f, t in all_calls if t in ring and f not in ring}       # these start it
    for _ in range(2):
        lead |= {f for _s, f, t in all_calls if t in lead and src(va[f]) == "shot" and not f.startswith("callset")}
    modes, sets, own_shot = {}, {}, {}
    for s, f, t in all_calls:
        if AWARD.match(t) and not AWARD.match(f):
            m = mode(f)
            if m:
                modes.setdefault(m, {}).setdefault("points", []).append("%x" % s)
        elif f.startswith("callset_sw_"):
            sw = sws.get(f[11:].lower())
            if t in lead and f[11:].lower() in {k.lower() for k in port["switch_ids"]}:
                real = next(k for k in port["switch_ids"] if k.lower() == f[11:].lower())
                sets.setdefault(real, []).append("%x" % s)
            m = mode(t)
            if m and sw:
                modes.setdefault(m, {}).setdefault("direct", {}).setdefault(sw, []).append("%x" % s)
        elif f in ring and t not in ring:
            m = mode(t)
            if m:
                own_shot.setdefault(m, []).append(("%x" % s, f))
    for m, sites in own_shot.items():
        e = modes.setdefault(m, {})
        e["gate"] = [s for s, _f in sites]
        reach = set()
        for _s, f in sites:
            words = None if f == "award_shot" else f[8:-5]
            reach |= {k for k in sets if k in sws.values() and (words is None or k.lower().startswith(words))}
        e["reach"] = reach
    out, hidden = {}, {"set": sets, "direct": {}, "gate": {}}
    for m in sorted(modes):
        e, row = modes[m], {}
        if e.get("points"):
            row["points"] = e["points"]
        off = set(e.get("direct", ())) | e.get("reach", set())
        if off:
            row["shots_off"] = [s for s in port["switches"] if s in off]
            if e.get("direct"):
                hidden["direct"][m] = e["direct"]
            if e.get("gate"):
                hidden["gate"][m] = e["gate"]
        if row:
            out[m] = row
    a = {"last": "%x" % _last_score(prog, va["score_long_unmultiplied"]),
         "award_calls": ["%x" % s for s, f, t in all_calls if t == "score_award" and AWARD.match(f)]}
    return {"modes": out, "calls": dict(a, **{k: v for k, v in hidden.items() if v})}


def _edges(prog, starts):
    """{function: [(is it a call, the function it names)]} in the order the code has them, and its other marks: the first
    bytes of each constant it points at and its bigger numbers."""
    is_fn, out, marks = set(starts), {}, {}
    ro = [(s["sh_addr"], s["sh_addr"] + s["sh_size"]) for s in prog.elf.iter_sections() if s.name.startswith(".rodata")]
    for i, v in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else prog.text_at + len(prog.text)
        row, mark = [], collections.Counter()
        for ins in mk._insns(prog, v, end - v):
            jump, last = ins.mnemonic == "call" or ins.mnemonic[0] == "j", ins.op_str.split(", ")[-1]
            to = int(last, 16) if re.fullmatch("0x[0-9a-f]+", last) else mk._ref(ins)
            if to in is_fn:
                if to != v:
                    row.append((jump, to))
            elif to is not None and not jump:
                if any(a <= to < b for a, b in ro):
                    mark[prog.read(to, 8)] += 1
                elif 255 < to < prog.text_at:
                    mark[to] += 1
        out[v], marks[v] = row, mark
    return out, marks


def _in_order(pairs):
    """The most (new address, place in the old order, old address) of *pairs* whose places only go up."""
    import bisect
    tail, last, before = [], [], []
    for i, (_b, p, _a) in enumerate(pairs):
        j = bisect.bisect_right(tail, p)
        tail[j:j + 1], last[j:j + 1] = [p], [i]
        before.append(last[j - 1] if j else -1)
    i, out = last[-1], []
    while i >= 0:
        out.append(pairs[i])
        i = before[i]
    return out[::-1]


def moved(ref, port, prog, new_port):
    """Names the functions of a stripped program after its sibling's, whatever the compiler did to them: the tables of
    functions both have, what matched functions call in turn, then what is left between two matched ones by the constants
    and calls in it. Sets prog.sym; -> f(address): the stem of its source file, "" when that is not sure."""
    import bisect
    rsrc = sources(ref)
    names = {}
    for n, (va, _s) in ref.sym.items():
        if ref.text_at <= va < ref.text_at + len(ref.text):
            names.setdefault(va, n)
    old, new = sorted(names), [v for v, _n in mk._funcs(prog)]
    (eo, mo), (en, mn) = _edges(ref, old), _edges(prog, new)
    votes = collections.defaultdict(collections.Counter)

    def tables(p, starts):
        is_fn, rows, at = set(starts), [], 0
        for s in p.elf.iter_sections():
            if s["sh_type"] == "SHT_PROGBITS" and s["sh_flags"] & 6 == 2:
                d, a = s.data(), s["sh_addr"]
                for i in range(-a % 8, len(d) - 7, 8):
                    x = int.from_bytes(d[i:i + 8], "little")
                    if x in is_fn:
                        rows.append((min(a + i - at, 4096), x))
                        at = a + i
        return rows
    to, tn = tables(ref, old), tables(prog, new)
    for i, j, n in difflib.SequenceMatcher(None, [g for g, _f in to], [g for g, _f in tn], False).get_matching_blocks():
        for k in range(n if n >= 6 else 0):
            votes[to[i + k][1]][tn[j + k][1]] += 1
    for k, a in port["addr"].items():
        a, b = int(a, 16), int(new_port["addr"].get(k, "0"), 16)
        if a in eo and b in en:
            votes[a][b] += 5
    # the source files stay in the order they were linked in
    files = []
    for va in old:
        f = rsrc(va)
        if f and (not files or files[-1] != f):
            files.append(f)
    place, done, shots = {f: i for i, f in enumerate(files)}, set(), ref.sym["award_shot"][0]

    def best():
        same, back = {}, {}
        for a, c in votes.items():
            if not c:
                continue
            (b, n), *rest = c.most_common(2)
            if (rest and rest[0][1] * 2 > n) or (b in back and back[b][1] >= n):
                continue
            if b in back:
                same.pop(back[b][0], None)
            same[a], back[b] = b, (a, n)
        return {a: b for b, _p, a in _in_order(sorted((b, place[rsrc(a)], a) for a, b in same.items() if rsrc(a)))}

    def spread():
        while True:
            same = best()
            todo = [a for a in same if (a, same[a]) not in done]
            if not todo:
                return same
            for a in todo:
                done.add((a, same[a]))
                x, y = eo[a], en[same[a]]
                xs, ys = [same.get(c, -c) for _k, c in x], [c for _k, c in y]
                if [k for k, _c in x] == [k for k, _c in y] or (
                        len(x) == len(y) and sum(u == v for u, v in zip(xs, ys)) * 2 >= len(x)):
                    runs = [(x, y)]
                else:
                    runs, pi, pj = [], 0, 0
                    for i, j, n in difflib.SequenceMatcher(None, xs, ys, False).get_matching_blocks():
                        if n and i - pi == j - pj:
                            runs.append((x[pi:i], y[pj:j]))
                        pi, pj = i + n, j + n
                for u, v in runs:
                    for (_k, c), (_l, d) in zip(u, v):
                        votes[c][d] += 1

    def pin(a, b):
        for c in votes.values():
            c.pop(b, None)
        votes[a] = collections.Counter({b: 9})

    def cases(p, va, is_callset):
        """{shot number: the callset award_shot calls for it}"""
        ins = mk._insns(p, va, 0x900)
        at, out = {i.address: k for k, i in enumerate(ins)}, {}
        for i, j in zip(ins, ins[1:]):
            m = re.fullmatch(r"di, (0x[0-9a-f]+|\d+)", i.op_str) if i.mnemonic == "cmp" else None
            if not m or j.mnemonic != "je" or int(j.op_str, 16) not in at:
                continue
            for k in ins[at[int(j.op_str, 16)]:][:60]:
                to = int(k.op_str, 16) if k.mnemonic == "call" and k.op_str.startswith("0x") else 0
                if is_callset(to):
                    out[int(m.group(1), 0)] = to
                    break
        return out

    def fill(same):
        """Between two matched functions: each left over there to the one most like it, when nothing comes near it."""
        ends, got = sorted((b, a) for a, b in same.items()), 0
        at, taken = [b for b, _a in ends], set(same.values())
        back = {b: a for a, b in same.items()}
        left = [a for a in old if a not in same and rsrc(a)]

        def stem(b):
            if b in back:
                return rsrc(back[b])
            j = bisect.bisect_right(at, b)
            f = {rsrc(ends[k][1]) for k in (j - 1, j) if 0 <= k < len(ends)}
            return f.pop() if len(f) == 1 else "?"
        # award_shot's own cases: the same shot number hands round the same shot
        for x, c in case_o.items():
            if x in case_n and same.get(c) != case_n[x]:
                pin(c, case_n[x])
                got += 1
        rest_o = {c for _k, c in eo[shots] if rsrc(c) == "callset" and c not in same}
        rest_n = {c for _k, c in en.get(same.get(shots), ()) if c not in back and known and min(known) <= c <= max(known)}
        if len(rest_o) == len(rest_n) == 1:
            pin(rest_o.pop(), rest_n.pop())
            got += 1
        # a callset is known by the source files of what it calls, when no other calls into the same ones
        for only_shots in (True, False):
            shot = {c for _k, c in eo.get(shots, ())}, {c for _k, c in en.get(same.get(shots), ())}
            sig = collections.defaultdict(lambda: ([], []))
            for k, (fs, edge, file) in enumerate(((old, eo, rsrc), (new, en, stem))):
                for v in fs:
                    if file(v) == "callset" and edge[v] and (v in shot[k] or not only_shots):
                        sig[tuple(sorted(file(c) for _k, c in edge[v]))][k].append(v)
            for x, y in sig.values():
                if len(x) == len(y) == 1 and same.get(x[0]) != y[0]:
                    pin(x[0], y[0])
                    got += 1

        def like(a, b):
            x = mo[a] + collections.Counter("f%x" % c if c in same else rsrc(c) for _k, c in eo[a])
            y = mn[b] + collections.Counter("f%x" % back[c] if c in back else stem(c) for _k, c in en[b])
            return sum((x & y).values()) / max(1, sum((x | y).values())), sum((x & y).values())
        for b in new:
            if b in taken:
                continue
            j = bisect.bisect_right(at, b)
            lo = place[rsrc(ends[j - 1][1])] if j else 0
            hi = place[rsrc(ends[j][1])] if j < len(ends) else len(files)
            row = sorted(((like(a, b), a) for a in left if lo <= place[rsrc(a)] <= hi), reverse=True)
            if row and row[0][0][0] >= .5 and (len(row) == 1 or row[1][0][0] < row[0][0][0] * .8):
                votes[row[0][1]][b] += 1
                got += 1
        return got
    same = spread()
    case_o = cases(ref, shots, lambda v: names.get(v, "").startswith("callset_"))
    known = {b for a, b in same.items() if rsrc(a) == "callset"}
    case_n = cases(prog, same[shots], lambda v: known and min(known) <= v <= max(known)) if shots in same else {}
    for _ in range(4):
        n = len(same)
        fill(same)
        same = spread()
        if len(same) == n:
            break
    ends = sorted((b, place[rsrc(a)]) for a, b in same.items())
    at, stem = [b for b, _p in ends], {b: rsrc(a) for a, b in same.items()}
    prog.sym = {names[a]: (b, 0) for a, b in same.items()}
    for b in new:
        if b not in stem:
            j = bisect.bisect_right(at, b)
            lo, hi = ends[j - 1][1] if j else -1, ends[j][1] if j < len(ends) else -2
            stem[b] = files[lo] if lo == hi else ""
            prog.sym["at_%x" % b] = (b, 0)
    return lambda va: stem.get(va, "")


def main(path, program, sib=None, sib_port=None):
    from stockscan import write
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    port = json.loads(text)
    prog = mk.Prog(open(program, "rb").read())
    if sib:
        ref = mk.Prog(open(sib, "rb").read())
        src = moved(ref, mk.load_port(sib_port), prog, port)
        print("%d of its %d functions have a name; %d a source file" % (
            sum(not n.startswith("at_") for n in prog.sym), len(prog.sym), sum(bool(src(v)) for v, _s in prog.sym.values())))
        print("no name for: %s" % " ".join(sorted(n for n in ref.sym if n not in prog.sym and (
            AWARD.match(n) or n in ("score_award", "score_add", "award_shot") or n.startswith("callset_")))))
        stock = scan(prog, port, src, game_modes(ref, mk.load_port(sib_port), sources(ref)))
    else:
        stock = scan(prog, port)
    write(path, text, stock)
    ms = stock["modes"]
    print("%s: %d modes, %d take points (%d calls), %d take shots_off" % (
        os.path.basename(path), len(ms), sum("points" in e for e in ms.values()),
        sum(len(e.get("points", ())) for e in ms.values()), sum("shots_off" in e for e in ms.values())))


if __name__ == "__main__":
    main(*sys.argv[1:])
