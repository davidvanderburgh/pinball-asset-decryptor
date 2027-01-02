"""PAD-2829, Spike 3: the files of a card whose players are asked about saved progress, for menuproof.sh. As root in WSL:

  python3 -I scripts/proof_pad2829_s3.py <card> <out dir>

The project has the tick on and one mode that puts chapter 5 for players 1 and 2 in the attract (35 s after the boot, past
the first boot's clear), logs each game and ball start and adds one at a ball's end. Prints SO= and FILES=."""
import json
import os
import shlex
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROOFS = os.path.join(HERE, "..", "tools", "spike3_emu", "proofs")
sys.path[:0] = [os.path.join(HERE, ".."), PROOFS]
STORY = r'''#include "pad_mode.h"
#define MODE_NAME "STORY"
static int gs = -1, bs = -1, planted;
static unsigned long up;
static void on_init(void) { gs = pm_event("game_start"); bs = pm_event("ball_start"); }
static void on_tick(void)
{
    if (!up) up = pm_ms() | 1ul;
    /* (the first boot clears the store once, so looked at until a game) */
    if (!planted && pm_ms() > up + 20000ul && !pm_in_game() && !pm_saved_get("chapter", 1, 0)) {
        pm_saved_put("chapter", 1, 5);
        pm_saved_put("chapter", 2, 5);
        pm_log("STORY planted");
    }
}
static void on_event(unsigned id)
{
    unsigned p = pm_player();
    if ((int)id == gs) planted = 1;
    if ((int)id == gs) pm_log("STORY game_start, player %u", p);
    if ((int)id == bs) pm_log("STORY ball_start, player %u chapter %d using %d", p, (int)pm_saved_get("chapter", p, 0),
                              pm_saved_using(p));
}
static void on_ball_end(void)
{
    unsigned p = pm_player();
    int c = (int)pm_saved_get("chapter", p, 0) + 1;
    pm_saved_put("chapter", p, c);
    pm_log("STORY ball_end, player %u chapter %d", p, c);
}
static const struct pm_mode story = { .name = MODE_NAME, .init = on_init, .tick = on_tick, .event = on_event, .ball_end = on_ball_end };
PM_REGISTER(story);
'''


def main(argv):
    card, out = argv
    import clipproof
    from pinball_decryptor.core import preview
    from pinball_decryptor.plugins.stern import menu_settings as MS, mode_project as MP, saved_question as SQ
    from pinball_decryptor.plugins.stern import spike3_menu, spike3_modes as S3M
    from pinball_decryptor.plugins.stern.spike3_music import PROGRAM_NAME
    real = preview.enabled
    preview.enabled = lambda feature: feature == "modes" or real(feature)
    shutil.rmtree(out, ignore_errors=True)
    project, work, files = (os.path.join(out, n) for n in ("proj", "work", "files"))
    os.makedirs(os.path.join(project, "modes", "story"))
    os.makedirs(files)
    with open(os.path.join(project, "modes", "story", "story.c"), "w", encoding="utf-8", newline="\n") as f:
        f.write(STORY)
    reader, image, close = clipproof.open_card(card)
    say = lambda m, level="info", *_a, **_k: print("[stage] %s: %s" % (level, m), file=sys.stderr)
    try:
        with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
            json.dump({"input_path": image, "input_name": os.path.basename(image), "size": 1, "mtime": 1,
                       "card_version": MP.card_from_name(image)[1]}, f)
        SQ.save(project, True)
        menu = spike3_menu.plan(project, reader, os.path.join(work, "menu"), say)
        live = {s.key: s.live for s in menu.settings} if menu else {}
        plan = S3M.plan(project, reader, work, log=say, real_card=False, saved_setting=live.get(MS.SAVED_PROGRESS, 0))
        if plan is None:
            print("REFUSED: nothing to write (the lines above say why)")
            return 2
        if menu and not getattr(plan, "program", ""):
            plan.program, plan.target = menu.staged, menu.rel
        S3M.stage_try_it_sounds(reader, plan, files)
        S3M.stage_try_it_scenes(plan, files)
    finally:
        close()
    for name, src, _mode in plan.files():
        if name not in ("mode.so", PROGRAM_NAME):
            shutil.copyfile(src, os.path.join(files, name))
    print("SO=%s" % shlex.quote(plan.payload["so"]))
    print("FILES=%s" % shlex.quote(files))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
