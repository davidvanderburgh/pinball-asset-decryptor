"""PAD-1855: a mode lit at the scoop (or begun and waiting for a ball held) takes the ball that settles there BEFORE the
game's own scoop handling runs. The game's award lives inside its handler's settled event, so the wrapper holds the
ball for ours first and calls the game's handler once the play is over. Plain-C titles (no shot handler to filter,
PAD-1844) and James Bond needed it; it holds on every title with a scoop hold. Proven on the rig (docs/plans/
video_mode_maker.md, PAD-1855); these pin the pieces."""

from tests.test_spike2_mode_display import SDK


def _body(src, head):
    i = src.index(head)
    return src[i:src.index("\n}\n", i)]


SRC = (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")


def test_ours_first_only_when_a_mode_of_ours_waits_for_this_one_ball():
    first = _body(SRC, "static int scoop_ours_first(void)")
    for want in ("pm_in_game()", "!sg_owner", "pm_balls_in_play() < 2", "lit_waits() || sg_waits()",
                 "!(scoop.hold_ms && any_ours())", "!(!running && finish_on())"):
        assert want in first, want


def test_the_game_handler_runs_after_the_hold_when_ours_is_first():
    wrap = _body(SRC, "static unsigned scoop_wrap(unsigned ev, unsigned a1, unsigned a2, unsigned a3)")
    # the settled event is read from the arguments BEFORE the game's handler, which is skipped then
    assert wrap.index("first = e == scoop.event && scoop_ours_first();") < wrap.index("r = scoop.orig(")
    assert "if (!first) {" in wrap
    # the hold loop comes before the deferred call, and lit_held is cleared before the game's handler runs
    loop = wrap.index("while (!scoop.release && pm_in_game()")
    late = wrap.index("if (first) {")
    assert loop < late
    assert wrap.index("lit_held = 0;") < late
    assert "r = scoop.orig(ev, a1, a2, a3);" in wrap[late:]
    # a path that holds nothing after all still gives the event to the game
    assert "return first ? scoop.orig(ev, a1, a2, a3) : r;" in wrap


def test_every_return_after_ours_first_hands_the_event_to_the_game():
    wrap = _body(SRC, "static unsigned scoop_wrap(unsigned ev, unsigned a1, unsigned a2, unsigned a3)")
    after = wrap[wrap.index("first = e == scoop.event"):]
    # the only early returns: not the settled event / no game (first is 0 then), the PAD-707 pick (set inside the
    # game's handler, so 0 when it did not run), the no-hold path (calls the game's), and the end
    assert "if (e != scoop.event || !pm_in_game()) return r;" in after
    assert after.count("return ") == 4
