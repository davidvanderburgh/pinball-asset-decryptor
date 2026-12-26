"""proof_pb2495.py write|cfg <port label> <out dir> - PAD-2495's rig proof: modes with their own code in C. "write" makes
the title's mode folder (<out>/home), codemodes.py builds it in the emulator's Linux, "cfg" checks and stages it into
<out>/vm (PADVM_DIR). proof_pb2495.sh does all three and plays it.

  CODE   on the start switch: the starter's rules, plus a lamp, a light show, a coil, a kept number and the game's own skill
         shot passing through place(). Ten hits add time and pay an award.
  CRASH  writes to address 0 at every switch while it does not run.   ZERO divides by 0.   STUCK never returns.
"""
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
what, label, out = sys.argv[1], sys.argv[2], os.path.abspath(sys.argv[3])
os.environ["PAD_PB_MODES_DIR"] = os.path.join(out, "home")
sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
from pinball_decryptor.plugins.pb import custom_modes as PM  # noqa: E402

port = PM.load_port(label)
queen = port["proto"] != "fast"
start, hit, spare, coil, skill = (("left_standup" if "left_standup" in port["switch_ids"] else "right_standup", "captive_ball",
                                   "guitar_exit", "BEACON_TOPPER", "skill_shot") if queen
                                  else ("lower_right_standup", "village_target_1", "left_bank_1", "KNOCKER", "skillshot"))
if hit == start:
    hit = "center_drop_target"
lamps = [n for n in port["lamp_ids"] if not any(w in n for w in ("BACKBOX", "GI", "FLASH"))][:3]
d = PM.title_dir(label)

CODE = """#include "pad_mode.h"
static int n;
const char *const place_of[] = {"%(skill)s", NULL};
void place(pad_mode *m, const char *name) { m->log(m->text("place %%s", name)); m->place_pass(); }
void ball(pad_mode *m, const char *what) { m->log(m->text("ball %%s, player %%d", what, m->player())); }
void start(pad_mode *m)
{
    static const char *const some[] = {"%(l0)s", "%(l1)s", NULL};
    n = 0;
    m->saved_put("runs", m->saved_get("runs", 0, 0) + 1, 0);
    m->log(m->text("lamp %%d, no lamp %%d, run %%lld, div %%lld", m->lamp("%(l2)s", 0x00FF00, 2), m->lamp(m->text("no%%s", "thing"), 0xFF, 0),
                   m->saved_get("runs", 0, 0), m->div(7, 0)));
    m->lights(1, some, "chase", 0xFF0000, 0, 600, 1);
    m->coil("%(coil)s", 0);
    m->hud("WRITTEN IN C");
}
int shot(pad_mode *m, const char *sw)
{
    n++;
    m->score(1000 * n);
    m->hud(m->text("%%d HITS", n));
    m->log(m->text("hit %%d %%s total %%lld left %%d", n, sw, m->total(), m->seconds_left()));
    if (n == 10) { m->award("TEN HITS", "MORE TIME", 4000); m->add_seconds(10); }
    return is(sw, "%(start)s");
}
void end(pad_mode *m, const char *why) { m->log(m->text("over: %%s, %%d hits, %%lld", why, n, m->total())); }
"""
BAD = {"crash": "*(volatile int *)0 = 1;", "zero": "volatile int z = 0; m->score(5 / z);",
       "stuck": "volatile int on = 1; while (on) {}"}


def put(name, text):
    with open(os.path.join(d, name), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


if what == "write":
    shutil.rmtree(os.path.join(out, "home"), ignore_errors=True)
    os.makedirs(d)
    put("1_code.mode", "name = code\ntitle = CODE\nstart = %s\nseconds = 25\ncode = c_code\n" % start)
    put("c_code.c", CODE % dict(skill=skill, coil=coil, start=start, l0=lamps[0], l1=lamps[1], l2=lamps[2]))
    for i, (k, body) in enumerate(BAD.items(), 2):
        put("%d_%s.mode" % (i, k), "name = %s\ntitle = %s\nstart = %s\nseconds = 5\ncode = c_%s\n" % (k, k.upper(), spare, k))
        put("c_%s.c" % k, '#include "pad_mode.h"\nvoid idle(pad_mode *m, const char *sw) { %s }\n' % body)
    print(d.replace("\\", "/"))
else:
    modes, problems = PM.check(label)
    if problems:
        sys.exit("\n".join(problems))
    vm = os.path.join(out, "vm")
    shutil.rmtree(vm, ignore_errors=True)
    os.makedirs(vm)
    cfg, _ = PM.mk().build_cfg(PM.title_dir(label), port, vm)
    PM.stage(label, vm)
    ids = port["switch_ids"]
    print("SW=%d HIT=%d" % (ids[start], ids[hit]))
