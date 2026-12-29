"""PAD-2655 proof card: a stock card written by the app with Handicap per player and the live score feed to a server on the
rig itself. The HANDICAP row is left as the app writes it: Off.

    python scripts/build_pad2655_card.py <stock card> <out.raw> [feed port]

The card's Write log goes to <out>.log; <out>.cfg is the card's handicap.cfg; <out>.ids.json names the
adjustments the handicaps change."""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def main():
    card, out, port = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), (sys.argv[3:] + ["8867"])[0]
    from pinball_decryptor.plugins.stern import handicap as HC, score_feed as SF, title_reader as TR
    from pinball_decryptor.plugins.stern.pipeline import SternWritePipeline
    SF.url_problem = lambda url: ""                         # the app refuses the machine's own address; the rig needs it
    made = HC.cfg_text

    def cfg_text(*a, **k):
        text = made(*a, **k)
        with open(out + ".cfg", "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return text
    HC.cfg_text = cfg_text
    project = os.path.join(tempfile.mkdtemp(prefix="pad2655-card-"), "project")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"handicap": {"on": True}, "score_feed": {"on": True, "live": True, "url": "http://127.0.0.1:%s/scores" % port}}, f)
    logs, res = [], {}
    SternWritePipeline(card, project, out, lambda m, lvl="info": logs.append((lvl, m)), lambda *a, **k: None,
                       lambda *a, **k: None, lambda ok, msg="": res.update(ok=ok, msg=msg), update=False).run()
    with open(out + ".log", "w", encoding="utf-8") as f:
        f.write("\n".join("%s %s" % (lvl, m) for lvl, m in logs))
    elf = TR.game_program(card)[2]
    with open(out + ".ids.json", "w", encoding="utf-8") as f:
        json.dump({str(c[1]): c[0] for k in HC.LEVELS for c in HC.levels(elf)[k]}, f, indent=1)
    for lvl, m in logs:
        if any(w in m.lower() for w in ("handicap", "score feed", "error")) or lvl in ("warning", "error"):
            print(lvl, m[:260])
    print("RESULT", res)


if __name__ == "__main__":
    main()
