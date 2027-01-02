"""PAD-2829 emulator proof: "use saved progress?" at each player's first ball.

    python scripts/proof_pad2829_rig.py <out> --slot N --title xmen_le|godzilla_le|iron_maiden_le|... [--coop] [--short] [--reuse]

The app Writes a card with "Ask about saved progress" ticked and a mode that keeps a chapter for each player (one more at
each ball end), and the Emulate tab starts it. Then the games, each ended by tilts:
  1 nothing saved: nobody is asked    2 YES picked    3 NO picked: starts over, the store's bytes do not change
  4 no answer: YES after 15 s, game 2's chapters are there    5 two players, the plunge takes the one shown
  6 two players: 1 picks NO, 2 picks YES, each asked at their own first ball
--short: games 1 to 4. --coop: co-op play on the card, the normal game started. Saved in <out>: result.json, mode.log, frames.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad2004_rig as M  # noqa: E402

P, say = M.P, M.say
REPO = P.REPO
IMAGES = r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike2"
CARDS = {"xmen_le": ("uncanny_xmen_le-0_98_0", "0.98.0"), "godzilla_le": ("godzilla_le-1_17_0", "1.17.0"),
         "iron_maiden_le": ("iron_maiden_le-1_18_0", "1.18.0"), "jaws_le": ("jaws_le-1_02_0", "1.02.0"),
         "venom_le": ("venom_le-1_07_0", "1.07.0"), "turtles_le": ("turtles_le-1_59_0", "1.59.0")}


def arg(name, default=""):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


TITLE, SLOT = arg("--title", "xmen_le"), arg("--slot")
STEM, VER = CARDS[TITLE]
CARDS_DIR = r"C:\tmp\PAD-2829\cards"
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-2004", "PAD-2829").replace("PAD-1668", "PAD-2829").replace(
    "    modelog)", "    ids)     python3 modes/newbuild/vmdrive.py ids \"$CFG\" ;;\n"
    "    store)   cat \"$ROOT/dump/pad_saved_progress\" 2>/dev/null ;;\n"
    "    wipe)    rm -f \"$ROOT/dump/pad_saved_progress\" ;;\n"
    "    film)    for i in $(seq -w 1 $3); do bash glshot.sh \"$2/film_$i.png\" >/dev/null; date +%%s.%%N; done ;;\n"
    "    modelog)", 1)
STORY = r'''#include "pad_mode.h"
#define MODE_NAME "STORY"
static int gs = -1, bs = -1;
static void on_init(void) { gs = pm_event("game_start"); bs = pm_event("ball_start"); }
static void on_event(unsigned id)
{
    unsigned p = pm_player();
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
static const struct pm_mode story = { .name = MODE_NAME, .init = on_init, .event = on_event, .ball_end = on_ball_end };
PM_REGISTER(story);
'''
OPEN = r"menu PadMode_saved_question_Menu1: (open|the game's start film is over)"
USED, FRESH = "plays on from what is saved", "starts over this game"


def project_of(scratch, card):
    from pinball_decryptor.plugins.stern import coop_play as CP, saved_question as SQ
    project = os.path.join(scratch, "ask Extract")
    os.makedirs(os.path.join(project, "modes", "story"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": VER}, f)
    with open(os.path.join(project, "modes", "story", "story.c"), "w", encoding="utf-8", newline="\n") as f:
        f.write(STORY)
    SQ.save(project, True)
    if "--coop" in sys.argv:
        CP.save(project, True)
    assert SQ.wanted(project)
    return project


class Drive:
    def __init__(self, rig, result):
        self.rig, self.result, self.lines, self.n, self.k = rig, result, [], 0, {}

    def read(self):
        for ln in self.rig.new_lines():
            self.lines.append(ln)
            if re.search(r"saved progress|STORY|saved_question|SAVED PROGRESS|in_game", ln):
                say("   |", ln.strip()[-190:])

    def wait(self, pat, secs, since=None):
        i, t0 = len(self.lines) if since is None else since, time.time()
        while True:
            self.read()
            while i < len(self.lines):
                if re.search(pat, self.lines[i]):
                    return self.lines[i]
                i += 1
            if time.time() - t0 > secs:
                say("   (not seen in %d s: %s)" % (secs, pat))
                return None
            time.sleep(0.5)

    def index(self, pat, since):
        return next((i for i in range(since, len(self.lines)) if re.search(pat, self.lines[i])), None)

    def check(self, name, ok, more=""):
        self.result["checks"][name] = bool(ok)
        say("%s %s %s" % ("PASS" if ok else "FAIL", name, more))
        return bool(ok)

    def shot(self, name):
        self.n += 1
        self.rig.shot("%02d_%s.png" % (self.n, name))

    def press(self, key, ms=150):
        self.rig("press", self.k[key], ms)

    def start(self, players=1):
        """A game begun; the line number it began at."""
        at = len(self.lines)
        for _ in range(8):
            self.rig("coin")
            self.press("start", 200)
            if self.wait(r"in_game 0 -> 1", 12, at):
                break
        for _ in range(players - 1):
            time.sleep(1)
            self.press("start", 200)
        return at

    def asked(self, at):
        """The question's line once it is on the glass: under the game's start film the buttons are the game's."""
        ln = self.wait(OPEN, 60, at)
        if self.wait(r"start film is playing", 1, at):
            self.wait(r"start film is over - up now", 40, at)
        return ln

    def answer(self, how):
        """The question on the glass answered: yes, no, or None (left alone)."""
        if how == "no":
            self.press("right")
            time.sleep(1)
        if how:
            self.press("action") if "action" in self.k else self.rig("plunge")

    def ball_over(self):
        """The ball in play launched, then ended by tilting."""
        at = len(self.lines)
        self.rig("plunge")
        time.sleep(4)
        for _ in range(4):
            self.rig("tilt")
            time.sleep(2)
            self.rig("drain")
            if self.wait(r"STORY ball_end", 25, at):
                return True
        return False

    def finish(self):
        """The rest of the game's balls: over when no next ball starts (in_game is 0 for some seconds after every tilt)."""
        for _ in range(10):
            time.sleep(2)
            n = len(self.lines)
            if self.ball_over() and not self.wait(r"STORY ball_start", 14, n):
                break
        for _ in range(4):
            self.press("left")
        time.sleep(12)
        self.read()


def chapter(ln):
    m = re.search(r"chapter (\d+)", ln or "")
    return int(m.group(1)) if m else None


def run(rig, result):
    d = Drive(rig, result)
    ln = d.wait(r"saved progress: a player with something saved is asked", 1200, 0)
    if not d.check("question_armed", ln, ln):
        return
    time.sleep(45)
    k = {n: int(v) for n, v in re.findall(r"(\w+)=(\d+)", rig("ids"))}
    k.setdefault("start", 36)
    names = dict((int(a), b) for a, b in re.findall(r"^(\d+) (.+)$", rig("names"), re.M))
    for side in ("left", "right"):
        named = [i for i, n in names.items() if re.search(side + r" flipper( button)?$", n, re.I)]
        k.setdefault(side, named[0] if named else {"left": 60, "right": 59}[side])
    d.k = k
    say("switches", k)

    at = d.start()                                           # 1: nothing saved
    ln = d.wait(r"STORY ball_start, player 1", 60, at)
    d.check("g1_nobody_is_asked", ln and d.index(OPEN, at) is None and chapter(ln) == 0, ln)
    d.finish()
    store1 = rig("store")
    d.check("g1_saved", re.search(r"p1 chapter [1-9]", store1), store1.strip())
    had = int((re.search(r"p1 chapter (\d+)", store1) or [0, 0])[1])

    if "--two" in sys.argv:                                  # the two-player games only
        return two_players(d, rig, result)

    at = d.start()                                           # 2: yes
    ln = d.asked(at)
    d.check("g2_asked", ln, ln)
    d.check("g2_modes_wait_for_the_answer", d.index(r"STORY (game|ball)_start", at) is None)
    time.sleep(2)
    d.shot("g2_question")
    d.answer("yes")
    ln = d.wait(r"STORY ball_start, player 1", 20, at)
    d.check("g2_yes_has_the_saved_chapter", chapter(ln) == had, ln)
    d.check("g2_one_game_start_after_it", sum("STORY game_start" in x for x in d.lines[at:]) == 1)
    time.sleep(1)
    d.shot("g2_answered")
    d.finish()
    d.check("g2_asked_once", sum(bool(re.search(r"saved_question_Menu1: open", x)) for x in d.lines[at:]) == 1)
    store2 = rig("store")
    had2 = int((re.search(r"p1 chapter (\d+)", store2) or [0, 0])[1])
    d.check("g2_goes_on_saving", had2 > had, "%d -> %d" % (had, had2))

    at = d.start()                                           # 3: no
    d.asked(at)
    got = {}
    th = threading.Thread(target=lambda: got.__setitem__("film", rig("film", P.win_to_wsl(rig.out), 24, timeout=400)))
    th.start()
    time.sleep(3)
    for key in ("right", "left"):
        d.press(key)
        time.sleep(2)
    d.answer("no")
    th.join()
    ln = d.wait(r"STORY ball_start, player 1", 20, at)
    d.check("g3_no_starts_over", chapter(ln) == 0 and any(FRESH in x for x in d.lines[at:]), ln)
    d.finish()
    ends = [chapter(x) for x in d.lines[at:] if "STORY ball_end" in x]
    d.check("g3_this_game_counts_by_itself", ends and ends[0] == 1 and ends[-1] == len(ends), ends)
    store3 = rig("store")
    d.check("g3_the_store_is_untouched", store3 == store2, store3.strip())

    at = d.start()                                           # 4: no answer
    d.asked(at)
    t0 = time.time()
    ln = d.wait(USED, 30, at)
    d.check("g4_no_answer_is_yes", ln and 10 < time.time() - t0 < 25, "%.0f s" % (time.time() - t0))
    ln = d.wait(r"STORY ball_start, player 1", 20, at)
    d.check("g4_the_saved_chapter_is_still_there", chapter(ln) == had2, ln)
    d.finish()
    if "--short" in sys.argv:
        result["done"] = True
        return
    two_players(d, rig, result)


def two_players(d, rig, result):
    at = d.start(2)                                          # 5: two players, the plunge answers
    d.asked(at)
    time.sleep(4)
    d.check("g5_the_second_start_does_not_answer", d.index(USED, at) is None)
    d.shot("g5_question")
    rig("plunge")
    ln = d.wait(USED, 15, at)
    how = next((x for x in d.lines[at:] if "the ball moved on" in x or "was launched" in x), "")
    d.check("g5_the_plunge_takes_the_one_shown", ln and how, how)
    d.finish()
    p2 = [x for x in d.lines[at:] if "STORY ball_start, player 2" in x]
    d.check("g5_player_2_has_nothing_saved_and_is_not_asked", p2 and chapter(p2[0]) == 0 and
            sum(bool(re.search(r"saved_question_Menu1: open", x)) for x in d.lines[at:]) == 1, p2[:1])
    store5 = rig("store")
    p = {n: int(v) for n, v in re.findall(r"p(\d) chapter (\d+)", store5)}
    d.check("g5_both_saved", len(p) == 2, p)

    at = d.start(2)                                          # 6: 1 NO, 2 YES
    d.asked(at)
    time.sleep(4)
    d.answer("no")
    ln = d.wait(r"STORY ball_start, player 1", 20, at)
    d.check("g6_player_1_no", chapter(ln) == 0, ln)
    mid = len(d.lines)
    d.ball_over()
    ln = d.asked(mid)
    d.check("g6_player_2_asked", ln and "PLAYER 2" in ln, ln)
    time.sleep(2)
    d.shot("g6_player_2_question")
    d.answer("yes")
    ln = d.wait(r"STORY ball_start, player 2", 20, mid)
    d.check("g6_player_2_yes", chapter(ln) == p.get("2"), ln)
    d.finish()
    ones = [chapter(x) for x in d.lines[mid:] if "STORY ball_start, player 1" in x]
    d.check("g6_player_1_keeps_their_own_game", ones and ones[0] in (1, 2), ones)   # (Godzilla: a tilt ends a ball twice)
    q = {n: int(v) for n, v in re.findall(r"p(\d) chapter (\d+)", rig("store"))}
    d.check("g6_only_player_2_saved", q.get("1") == p.get("1") and q.get("2", 0) > p.get("2", 99), q)
    result["done"] = True


def main():
    out = os.path.abspath(sys.argv[1])
    if SLOT not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot taken for PAD-2829, not %r" % SLOT)
        return 2
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, REPO)
    card = next(os.path.join(IMAGES, n) for n in os.listdir(IMAGES) if n.startswith(STEM) and n.endswith(".raw"))
    result = {"card": os.path.basename(card), "checks": {}}
    rig = P.Rig(SLOT, out)
    scratch = P.rig_scratch.make("PAD-2829rig-")
    project = project_of(scratch, card)
    from pinball_decryptor.plugins.stern import engine
    made = os.path.join(CARDS_DIR, "pad2829_%s.raw" % TITLE)
    os.makedirs(CARDS_DIR, exist_ok=True)
    if "--reuse" not in sys.argv:
        with open(os.path.join(out, "write.log"), "w", encoding="utf-8") as f:
            engine.write_image(card, project, made, log=lambda m, *a, **k: f.write(str(m) + "\n"), update=False)
    say("card written")
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch2829.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes, "emulate_card": made,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "1",
           "PAD_SLOT": SLOT, "PAD_TICKET": "", "PAD_LABEL": "PAD-2829", "PAD_HIDDEN": "1", "PAD_AUDIO": "0",
           "PAD_GL_WIN_EVERY": "1"}
    rig("wipe")                                              # what an earlier run saved (the game reads it as it boots)
    proc, url = P.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    api, state = P.webui_shot.api, P.webui_shot.state
    old = rig("modelog")
    try:
        api(url, "ui.pick_manufacturer", "stern")
        api(url, "ui.select_tab", "emulate")
        for _ in range(20):                                  # a leftover on the rig makes the one button a Stop: press until it runs
            time.sleep(4)
            mode = ((state(url).get("emulate", {}) or {}).get("run_btn") or {}).get("mode")
            if mode in ("start", "stop"):
                api(url, "emulate.toggle")
            if mode == "start":
                break
        t0, last, live = time.time(), None, False
        while time.time() - t0 < 1500 and not live:
            em = state(url).get("emulate", {}) or {}
            now = str(em.get("status") or em.get("note") or "")[:160]
            if now != last:
                say("%5ds %s" % (time.time() - t0, now))
                last = now
            with open(os.path.join(out, "app_state.json"), "w", encoding="utf-8") as f:
                json.dump(state(url), f, indent=1, default=str)
            log = rig("modelog")
            live = bool(em.get("up")) and log != old and "saved progress: " in log
            time.sleep(4)
        if live:
            run(rig, result)
    finally:
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))
        ok = bool(result.get("done")) and all(result["checks"].values())
        result["ok"] = ok
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1, default=str)
        try:
            st = state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                api(url, "emulate.toggle")
                time.sleep(15)
        except Exception as e:                               # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        say("rig after:", rig("ps").strip() or "(nothing running)")
        say("RESULT", TITLE, "OK" if ok else "NOT OK", [n for n, v in result["checks"].items() if not v])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
