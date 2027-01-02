"""PAD-2815: house rules on another maker's game, through the app's own code, on the emulator rig in <spec.json>
(rig_maker.py).  ``prove_pad2815.py <spec.json> show | family | tournament | put <setting=value>...``"""
import json
import os
import sys
import tempfile

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import rig_maker  # noqa: E402


def main(path, what, *extra):
    from pinball_decryptor.core import house_rules as H, machine_backups, machine_care
    machine_backups.folder = lambda mid: os.path.join(tempfile.gettempdir(), "PAD-2815-backups", mid)
    spec = rig_maker.load(path)
    machine = rig_maker.make(spec)
    if "house" in spec:             # Chicago Gaming: the rig's library talks in a folder of its own, not in /dev
        from pinball_decryptor.core import ssh_cgc
        for name in ("HOUSE_ASK", "HOUSE_STATE", "HOUSE_LOOK"):
            setattr(ssh_cgc, name, getattr(ssh_cgc, name).replace("/dev/", spec["house"] + "/"))
    try:
        name, now = os.path.basename(path)[:-5], H.current(machine)
        print("%s: a %s machine, game %s" % (name, machine_care.kind(machine), now["game"]))
        print("    now %s" % json.dumps(now["values"]))
        if what == "show":
            return 0
        if what == "put":
            values = {k: int(v) for k, v in (e.split("=") for e in extra)}
        else:
            values = next(s["values"] for s in H.starters(now["values"]) if s["id"] == what)
        module = H._module(machine_care.kind(machine))
        scores = module.Rules(machine, now["game"]).scores()
        asked = H.switch(machine, values, name=name)
        got = H.switch(machine, values, name=name, sure=True) if asked["status"] == "ask" else asked
        print("    asked first: %s. %s: %s%s" % (asked["status"] == "ask", what, got["status"],
                                                 ". Not on this game: " + ", ".join(got["lacks"]) if got["lacks"] else ""))
        after = H.current(machine)
        want = {k: now["fits"][k][v - H.SETTINGS[k][1]] for k, v in values.items() if k in now["values"]}
        bad = {k: (v, after["values"][k]) for k, v in want.items() if after["values"][k] != v}
        same = module.Rules(machine, now["game"]).scores() == scores
        print("    afterwards %s" % json.dumps(after["values"]))
        print("    %s | everything else as it was: %s | %s" % ("PASS" if not bad else "FAIL %s" % bad, same, ", ".join(machine.did) or "the game ran on"))
        return 1 if bad else 0
    finally:
        machine.close()


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
