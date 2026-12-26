"""menuproof.py - the staged set of a Spike 3 start menu proof (PAD-2371), as root in WSL:

  python3 -I menuproof.py <card> <out dir> [--count SECONDS] [--rows KEY,KEY] [--map] [--list] [--menus-off]

Builds a project with the Start Menu tab's settings and stages what a Write puts on the card: the operator menu's rows
(spike3_menu.plan), then spike3_modes.plan's files. <card> is a Spike 3 card image or a card of the shared store
(clipproof.py's open_card). --map lays the menu out: the game's COMPETITION first, STANDARD renamed REGULAR GAME, and
the rest in a folder GYM TRAINING. --list shows it as a list. --rows: Service menu keys (mode_select, menu_countdown,
custom_menus, race_best). Prints SO=, FILES= and LIVE_<key>= (each row's live value) for s3proof.sh (FILES, PROOF=practice)."""
import argparse
import json
import os
import shlex
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "..", ".."), HERE]


def lay_out(project, PM, as_list):
    """The menu --map asks for, saved in *project*."""
    tree = PM.load(project)
    comp = [n for n in tree if n.get("orig") == "COMPETITION" or n["name"] == "COMPETITION"]
    own = [n for n in tree if n["name"] == "STANDARD"]
    rest = [n for n in tree if n not in comp and n not in own]
    for n in own:
        n["name"] = "REGULAR GAME"
    tree = comp + own + [{"name": "GYM TRAINING", "kind": "folder", "items": rest}]
    PM.save(project, tree, [], from_map=True)
    if as_list:
        PM.save_options(project, style="list")
    return tree


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("card")
    ap.add_argument("out")
    ap.add_argument("--count", type=int)
    ap.add_argument("--rows", default="")
    for flag in ("--map", "--list", "--menus-off"):
        ap.add_argument(flag, action="store_true")
    a = ap.parse_args(argv)
    import clipproof
    from pinball_decryptor.core import preview
    from pinball_decryptor.plugins.stern import menu_settings as MS
    from pinball_decryptor.plugins.stern import mode_project as MP
    from pinball_decryptor.plugins.stern import practice_menu as PM
    from pinball_decryptor.plugins.stern import service_menu as SvM
    from pinball_decryptor.plugins.stern import spike3_menu, spike3_modes as S3M
    from pinball_decryptor.plugins.stern import start_menu as SM
    from pinball_decryptor.plugins.stern.spike3_music import PROGRAM_NAME
    real = preview.enabled
    preview.enabled = lambda feature: feature == "modes" or real(feature)
    shutil.rmtree(a.out, ignore_errors=True)
    project, work = os.path.join(a.out, "proj"), os.path.join(a.out, "work")
    files = os.path.join(a.out, "files")
    os.makedirs(project)
    os.makedirs(files)
    reader, image, close = clipproof.open_card(a.card)
    say = lambda m, level="info", *_a, **_k: print("[stage] %s: %s" % (level, m), file=sys.stderr)
    try:
        game, version = MP.card_from_name(image)
        with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"input_path": image, "input_name": os.path.basename(image), "size": 1, "mtime": 1,
                       "card_version": version}, f)
        if a.rows:
            SvM.save(project, {"on": a.rows.split(","), "values": {}})
        if a.count:
            SM.save(project, a.count)
        if a.map:
            print("[stage] map: %s" % [n["name"] for n in lay_out(project, PM, a.list)], file=sys.stderr)
        if a.menus_off:
            SM.save_menus(project, False)
        menu = spike3_menu.plan(project, reader, os.path.join(work, "menu"), say)
        live = {s.key: s.live for s in menu.settings} if menu else {}
        practice = {k: live[k] for k in (MS.MODE_SELECT, MS.PRACTICE_SAVE, MS.PRACTICE_IDLE) if live.get(k)}
        mplan = S3M.plan(project, reader, work, log=say, real_card=False, sound_ok=(True, ""), practice=practice,
                         start_rows={k: live[k] for k in SM.ROW_KEYS if live.get(k)},
                         race_setting=live.get(MS.RACE_BEST, 0))
        if mplan is None:
            print("REFUSED: nothing to write (the lines above say why)")
            return 2
        if menu and not getattr(mplan, "program", ""):
            mplan.program, mplan.target = menu.staged, menu.rel
        S3M.stage_try_it_sounds(reader, mplan, files)
        S3M.stage_try_it_scenes(mplan, files)
    finally:
        close()
    for name, src, _mode in mplan.files():
        if name not in ("mode.so", PROGRAM_NAME):
            shutil.copyfile(src, os.path.join(files, name))
    print("SO=%s" % shlex.quote(mplan.payload["so"]))
    print("FILES=%s" % shlex.quote(files))
    for k, v in sorted(live.items()):
        print("LIVE_%s=0x%x" % (k, v))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
