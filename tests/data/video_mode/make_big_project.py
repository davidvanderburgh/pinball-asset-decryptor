"""The finish pass's big project (PAD-1671): 100 phases and 2000 placed things, for "a 100-phase, 2000-thing project
still opens in under two seconds and edits at 60 fps". Built from the 300-thing desk's pictures and things (which
draw as placeholders, so no art files are needed): every phase is a custom phase with 20 things on its stage, and
the storyboard runs them one after another. Deterministic.

    from tests.data.video_mode.make_big_project import big_doc
    doc = big_doc()                 # phases=100, per_phase=20
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
KINDS = ["drone", "mine", "crate", "gold_crate", "sight", "shell", "swarm_orbit", "swarm_path"]


def big_doc(phases=100, per_phase=20, slug="big-project", title="Big project"):
    with open(os.path.join(HERE, "desk_300.json"), encoding="utf-8") as f:
        doc = json.load(f)
    doc["id"] = slug
    doc["title"] = title
    doc["notes"] = "%d phases, %d placed things (PAD-1671). Made by make_big_project.py." % (phases, phases * per_phase)
    out, cards = [], []
    for n in range(phases):
        place = []
        for i in range(per_phase):
            k = n * per_phase + i
            p = {"thing": KINDS[k % len(KINDS)], "x": 80 + (i % 5) * 300 + (n % 7) * 4, "y": 80 + (i // 5) * 160 + (n % 5) * 6}
            if k % 3 == 1:
                p["scale"] = 0.6
            if k % 5 == 2:
                p["turn"] = (k * 37) % 360 - 180
            place.append(p)
        pid = "p%03d" % (n + 1)
        out.append({"id": pid, "kind": "custom", "title": "Phase %d" % (n + 1), "settings": {}, "place": place,
                    "win": [{"when": "survive_s", "value": 5}], "lose": [{"when": "time_up"}]})
        cards.append({"id": "c_" + pid, "card": "phase", "phase": pid,
                      "won": "c_p%03d" % (n + 2) if n + 1 < phases else "e_won", "lost": "e_lost"})
    doc["phases"] = out
    doc["flow"] = {"start": cards[0]["id"], "cards": cards + [{"id": "e_won", "card": "end", "outcome": "won"},
                                                             {"id": "e_lost", "card": "end", "outcome": "lost"}]}
    for k in ("hud", "cues"):
        doc.pop(k, None)
    return doc


if __name__ == "__main__":
    d = big_doc()
    print(len(d["phases"]), "phases,", sum(len(p["place"]) for p in d["phases"]), "placed things")
