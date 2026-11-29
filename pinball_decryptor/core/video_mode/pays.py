"""What a video mode pays into the pinball game, as the table engine/vm_pays.h reads (PAD-1668).

The document's ``pays`` (and ``levels.pay_step_pct``) become a few 32-bit words kept apart from the engine's pack, so
the pack, its hashes and every recording stay as they were. The machine's runtime and the app's player read the same
words with the same C (vm_pays.h), so the player's Pays panel is what the machine pays.

    compile_pays(doc) -> Pays(words, names, problems)

``names`` are the saved values the awards set, in their table order (a saved value's index in an award).
"""
import struct

MAGIC = 0x31595056          # "VPY1"
VERSION = 1
HEAD = 10
AWARD_WORDS = 10
MAX_AWARDS = 16
MAX_NAMES = 16
WHEN = ("won", "lost", "phase_won", "each_kill", "pickups_reach", "start", "flawless", "collected")
AWARD = ("score", "add_a_ball", "extra_ball", "light_jackpot", "multiplier", "saved_value")
PER = ("", "time_left_s", "health_left", "ammo_left")       # then VM_PER_VALUE + a value's index
PER_VALUE = 4
AMOUNT_MAX = 10 ** 12

#: the words the pinball side reads back from a play (vm_pays): also the blocks' video_result choices
RESULTS = ("won", "phases_won", "phases_lost", "score", "points", "kills", "pickups", "best_combo", "add_a_balls",
           "extra_balls", "jackpots", "multiplier", "played")


class Pays:
    def __init__(self, words, names, problems):
        self.words = list(words)
        self.names = list(names)
        self.problems = list(problems)

    def blob(self):
        """The words as bytes, little end first."""
        return struct.pack("<%di" % len(self.words), *self.words)


def _u64(v):
    v = max(0, min(AMOUNT_MAX, int(round(float(v or 0)))))
    return [v & 0xFFFFFFFF, v >> 32]


def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v >= 1 << 31 else v


def compile_pays(doc):
    """The pays table for a (checked) document; a document that pays nothing gives the header alone."""
    pays = doc.get("pays") or {}
    levels = doc.get("levels") or {}
    phase_ix = {p.get("id"): i for i, p in enumerate(doc.get("phases") or [])}
    kind_ix = {t.get("id"): i for i, t in enumerate(doc.get("things") or [])}
    value_ix = {v.get("id"): i for i, v in enumerate(doc.get("values") or [])}
    problems, names, rows = [], [], []
    for n, a in enumerate((pays.get("awards") or [])[:MAX_AWARDS]):
        where = ["pays", "awards", n]
        when, award = a.get("when"), a.get("award")
        if when not in WHEN or award not in AWARD:
            problems.append((where, "pays on something the machine does not know"))
            continue
        phase = phase_ix.get(a.get("phase"), -1)
        if when == "phase_won" and phase < 0:
            problems.append((where, "pays when a phase is won, but the phase %r is not there" % a.get("phase")))
            continue
        of = kind_ix.get(a.get("of"), -1)
        if when == "collected" and of < 0:
            problems.append((where, "pays when %r is collected, but there is no such thing" % a.get("of")))
            continue
        per = a.get("per") or ""
        if per in PER:
            per_c = PER.index(per)
        elif per in value_ix:
            per_c = PER_VALUE + value_ix[per]
        else:
            problems.append((where, "pays per %r, which is not a value of the mode" % per))
            continue
        name = 0
        if award == "saved_value":
            nm = str(a.get("name") or "").strip()
            if not nm:
                problems.append((where, "sets a saved value, but does not name it"))
                continue
            if nm not in names:
                if len(names) >= MAX_NAMES:
                    problems.append((where, "sets more than %d saved values" % MAX_NAMES))
                    continue
                names.append(nm)
            name = names.index(nm)
        amount = a.get("amount", 1 if award != "score" else 0)
        rows.append([WHEN.index(when), phase, int(a.get("at") or 0), AWARD.index(award)] + _u64(amount)
                    + [of, per_c, name, 0])
    scale = pays.get("score_scale", 1)
    words = [MAGIC, VERSION, 1 if pays.get("multiplier_in") else 0] + _u64(pays.get("start_score", 0)) \
        + _u64(pays.get("floor", 0)) + [int(round(float(scale) * 1000)), int(round(float(levels.get("pay_step_pct", 0)) * 100)),
                                        len(rows)]
    for r in rows:
        words += r
    return Pays([_s32(w) for w in words], names, problems)


def describe(doc):
    """The pays in plain words, one line an award (the rules sheet and the editor's summary)."""
    pays = doc.get("pays") or {}
    out = []
    if pays.get("start_score"):
        out.append("%s points for starting it" % "{:,}".format(int(pays["start_score"])))
    scale = pays.get("score_scale", 1)
    if scale and scale != 1:
        out.append("%s points for each point scored in it" % "{:,}".format(scale))
    if pays.get("multiplier_in"):
        out.append("a multiplier earned before it multiplies what it pays")
    titles = {ph.get("id"): ph.get("title") or ph.get("id") for ph in doc.get("phases") or []}
    for a in pays.get("awards") or []:
        out.append(award_words(a, titles))
    if pays.get("floor"):
        out.append("at least %s points once it is played" % "{:,}".format(int(pays["floor"])))
    return out


def award_words(a, titles=None):
    amount = a.get("amount", 1)
    award = a.get("award")
    what = {
        "score": "%s points" % "{:,}".format(int(amount or 0)),
        "add_a_ball": "%s add-a-ball%s" % (int(amount or 1), "" if int(amount or 1) == 1 else "s"),
        "extra_ball": "an extra ball" if int(amount or 1) == 1 else "%d extra balls" % int(amount),
        "light_jackpot": "a jackpot lit",
        "multiplier": "the multiplier up %s" % int(amount or 1),
        "saved_value": "the saved value %s set to %s" % (a.get("name") or "?", int(amount or 0)),
    }.get(award, award or "?")
    when = {
        "won": "when it is won", "lost": "when it is lost", "start": "for starting it",
        "flawless": "for no hit taken", "each_kill": "for each hit",
        "phase_won": "when the phase %s is won" % (titles or {}).get(a.get("phase"), a.get("phase")),
        "pickups_reach": "at %s pickups" % a.get("at"),
        "collected": "for each %s collected" % a.get("of"),
    }.get(a.get("when"), a.get("when") or "?")
    per = a.get("per")
    per_w = {"time_left_s": " a second left", "health_left": " a health point left", "ammo_left": " a shot left"}
    return "%s%s %s" % (what, per_w.get(per, (" for each %s" % per) if per else ""), when)
