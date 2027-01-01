"""PAD-2801: put the recommended health (core/battle_health.py) through the machine's own rules (battle_desk.c).

    python scripts/check_pad2801.py [case ...] [--matches 4000]

Each case is a battle's settings. Its recommended healths go into them, the desk plays it, and a line says in how many
of the matches (the tournament: of each round's plays) somebody reached 0 next to what the calculator said, and how much health was left on the mean.
"""
import collections
import concurrent.futures
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import battle_desk as D  # noqa: E402

D.sys.path.insert(0, D.REPO)
from pinball_decryptor.core import battle_health as BH  # noqa: E402

EXE = "/tmp/PAD-2801/desk"
SB, PORT, MASKS = D.shot_masks()
#: the reporter's rounds: balls, balls added, at second, 2x, 3x, 4x
HIS = [(1, 0, 0, 1, 0, 0), (1, 1, 30, 2, 0, 0), (2, 0, 0, 2, 1, 0), (2, 1, 30, 2, 1, 0), (3, 1, 30, 2, 1, 1), (4, 2, 30, 2, 2, 1)]
HIS_T = [(2, 1, 30, 2, 0, 0), (2, 1, 30, 1, 1, 0), (2, 1, 20, 2, 1, 0), (2, 1, 30, 2, 0, 1), (2, 1, 20, 1, 1, 1), (2, 1, 30, 2, 1, 1)]
OWN = {"Building": 1.5, "Big loop": 1.5, "Pop bumper": 0.5, "Left spinner": 0.2, "Top spinner": 0.1, "Right spinner": 0.1}


def his(rows=HIS, **more):
    rounds = [dict(seconds=60, lit="all", balls=b, add_balls=a, add_at=at, bonus=x2, bonus3=x3, bonus4=x4)
              for b, a, at, x2, x3, x4 in rows]
    c = dict(SB.defaults("godzilla_pro", PORT), rounds=rounds, n_rounds=6, min_rounds=3, damage=1, harm_var=True,
             shot_harm=OWN, power_fill=15)
    c.update(more)
    return SB.clean(c)


def rounds_as(**kw):
    """His rounds with every one's *kw* changed."""
    c = his()
    return SB.clean(dict(c, rounds=[dict(r, **kw) for r in c["rounds"]]))


def one_ability(kind):
    c = his(n_rounds=3)
    return SB.clean(dict(c, fighters=[[dict(f, ability={"kind": kind, "name": "X"}) for f in side[:2]]
                                      for side in c["fighters"]]))


def one_ally(trigger):
    c = his(n_rounds=4)
    return SB.clean(dict(c, allies_on=True, allies=[[{"name": "A", "kind": k, "trigger": trigger, "uses": 2}]
                                                    for k in ("heal", "blast")]))


CASES = {
    "his": his, "his tour": lambda: his(HIS_T, power_fill=12),
    "defaults": lambda: SB.defaults("godzilla_pro", PORT), "defaults tour": lambda: SB.defaults("godzilla_pro", PORT),
    "rotate": lambda: rounds_as(lit="rotate", count=3, every=8, bonus_move="both", bonus_every=5),
    "random": lambda: rounds_as(lit="random", count=2),
    "swap": lambda: rounds_as(swap=["Building", "Big loop"], swap_every=10),
    "4x": lambda: rounds_as(bonus=0, bonus3=0, bonus4=4, bonus4_move="stay"),
    "no combo, 9 rounds": lambda: his(HIS + HIS[3:], n_rounds=9, min_rounds=1, combo={"on": False}),
    **{"ability " + k: (lambda k=k: one_ability(k)) for k in SB.ABILITIES},
    **{"ally " + k: (lambda k=k: one_ally(k)) for k in SB.TRIGGERS},
    "ally ko tour": lambda: one_ally("ko"),
}


def check(name, matches):
    """[(what, the desk's share at 0, the port's health left, the desk's)], the healths, seconds it took."""
    tour = "tour" in name
    cfg = CASES[name]()
    t = time.time()
    rec = BH.recommend(SB.health_fight(cfg, PORT, tour), matches=6000)       # the rules are compared, not the luck
    took = time.time() - t
    cfg = SB.clean(dict(cfg, health_var=True, round_health=rec["rounds"]))
    text = D.cfg_of(cfg, SB, MASKS)
    rows = []
    for n in [cfg["n_rounds"]] if tour else range(cfg["min_rounds"], cfg["n_rounds"] + 1):
        rs, ms = D.play(EXE, text, matches, tour, n, seed=7)
        by = collections.defaultdict(list)
        for r in rs:
            by[r.round].append(r)
        if tour:
            rows += [("round %d" % k, sum(min(r.h1, r.h2) <= 0 for r in v) / len(v), 0,
                      sum(r.h1 + r.h2 for r in v) / 2 / len(v) / v[0].full) for k, v in sorted(by.items())]
        else:
            out = [r for r in rs if min(r.h1, r.h2) <= 0]
            last = by[n]
            rows.append(("%d rounds" % n, len(out) / len(ms), sum(r.round < n for r in out) / len(ms),
                         sum(r.h1 + r.h2 for r in last) / 2 / len(last) / last[0].full))
    return name, rec, took, rows


def main():
    sys.stdout.reconfigure(errors="replace")
    args = sys.argv[1:]
    matches = int(args.pop(args.index("--matches") + 1)) if "--matches" in args else 4000
    want = [a for a in args if a != "--matches"] or list(CASES)
    D.build(EXE)
    bad = 0
    with concurrent.futures.ProcessPoolExecutor(max(2, min(14, (os.cpu_count() or 4) * 2 // 3))) as pool:
        for name, rec, took, rows in pool.map(check, want, [matches] * len(want)):
            print("%-20s %s  one: %d%s  (%.1f s)" % (name, rec["rounds"], rec["single"], "  CAPPED" if rec["capped"] else "", took))
            for (what, share, early, left), said in zip(rows, rec["ko"]):
                off = abs(share - said) > 0.03
                bad += off
                print("   %-10s somebody at 0: %4.1f%%, said %4.1f%% (before the last round %4.1f%%)  left %3.0f%% %s" % (
                    what, share * 100, said * 100, early * 100, left * 100, "<-- OFF" if off else ""))
    print("%d more than 3 points from what was said" % bad)
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
