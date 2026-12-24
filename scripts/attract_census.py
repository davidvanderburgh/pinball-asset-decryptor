"""PAD-2350: one emulator run of a game's attract mode made into its row of ``plugins/stern/data/attract_times.json``
(what the Attract tab's Play goes by).

    python scripts/attract_census.py <mode.log> <card.raw> [--speed 4] [--films films.json] [--write]

The log is a run with ``census on`` in ``/dump/attract.cfg`` and three rounds or more in attract. ``--films`` adds what
the log cannot tell: ``{"films": {entry: [[clip, ...], ...]}, "backs": [clip, ...], "back_turns": entry}``, and
``"words": {entry: {box: word}}`` for a screen whose boxes are not in the order the words came, and ``"loads":
[entry]`` for a screen that read long only because a fast run waits for the next one to load. Only facts go in the
file: numbers, the words of a machine nobody has played yet, clip names."""

import argparse
import json
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor.plugins.stern import attract_items as AI, attract_preview as PV, title_reader as TR  # noqa: E402
from pinball_decryptor.plugins.stern import mode_project as MP  # noqa: E402

LINE = re.compile(r'^\s*(\d+) \[pad\] attract census: entry (\d+) (?:up|text 0x[0-9a-f]+ "(.*?)")\s*$', re.S | re.M)
CORNER = re.compile(r"^(CREDITS [\d /]+|FREE PLAY|\d+/[\d.]+ .*)\s*$")
#: how long a screen reads at 4x speed over its real time (Godzilla LE 1.16 run at both)
FAST_LAG = 0.27


def read(log, speed=1):
    """``(order, {entry: seconds}, {entry: [words]})`` of the log's rounds."""
    with open(log, encoding="latin1") as f:
        text = f.read()
    ups, words = [], {}
    for m in LINE.finditer(text):
        if m[3] is None:
            ups.append((int(m[1]) / 1000.0, int(m[2])))
        elif ups and ups[-1][1] == int(m[2]) and not CORNER.match(m[3]):
            got = words.setdefault(int(m[2]), [])
            if m[3] not in got:
                got.append(m[3])
    # a round begins where the entries start over; the first and the last are cut short
    rounds, now = [], []
    for t, e in ups:
        if now and e <= now[-1][1]:
            rounds.append(now)
            now = []
        now.append((t, e))
    if len(rounds) < 3:
        raise SystemExit("only %d whole rounds in the log: let it run longer" % len(rounds))
    seen = [e for r in rounds[1:] for _t, e in r]
    order = sorted({e for e in seen if seen.count(e) * 2 > len(rounds) - 1})
    stays = {}
    for (t, e), (t2, _e2) in zip(ups[1:], ups[2:]):
        stays.setdefault(e, []).append(t2 - t - (FAST_LAG if speed > 1 else 0))
    return order, {e: round(statistics.median(v), 2) for e, v in stays.items() if e in order}, words


def row(log, card, speed=1, films=None):
    game, version, elf = TR.game_program(card)
    prof = MP.profile_for_card(game, version)
    pages = AI.read_pages(elf, prof, ())
    order, stays, words = read(log, speed)
    films = films or {}
    out = {"game": prof.game_dir, "version": version, "sig": PV.signature(pages), "shape": PV.shape(pages),
           "order": order,
           "seconds": {str(e): s for e, s in stays.items() if str(e) not in (films.get("films") or {})
                       and e not in (films.get("loads") or [])
                       and abs(s - pages[e].seconds - 0.067) > 0.5},
           "words": {str(e): w for e, w in sorted(words.items()) if e in order}}
    out["words"].update(films.get("words") or {})
    out.update({k: v for k, v in films.items() if k != "words"})
    return out


def dump(data):
    """One line a fact: the diffs stay readable."""
    games = []
    for g in data["games"]:
        lines = []
        for k, v in g.items():
            if k == "words":
                inner = ",\n    ".join("%s: %s" % (json.dumps(e), json.dumps(w)) for e, w in v.items())
                lines.append('"words": {\n    %s}' % inner)
            else:
                lines.append("%s: %s" % (json.dumps(k), json.dumps(v)))
        games.append("  {" + ",\n   ".join(lines) + "}")
    return '{"games": [\n%s\n]}\n' % ",\n".join(games)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("log")
    ap.add_argument("card")
    ap.add_argument("--speed", type=int, default=1)
    ap.add_argument("--films")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    films = {}
    if a.films:
        with open(a.films, encoding="utf-8") as f:
            films = json.load(f)
    got = row(a.log, a.card, a.speed, films)
    if not a.write:
        print(dump({"games": [got]}))
        return 0
    data = {"games": []}
    if os.path.isfile(PV.TIMES):
        with open(PV.TIMES, encoding="utf-8") as f:
            data = json.load(f)
    data["games"] = sorted([g for g in data["games"] if g["sig"] != got["sig"]] + [got],
                           key=lambda g: (g["game"], g["version"]))
    with open(PV.TIMES, "w", encoding="utf-8", newline="\n") as f:
        f.write(dump(data))
    print("%s %s: %d screens" % (got["game"], got["version"], len(got["order"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
