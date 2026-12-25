"""PAD-1975: balls on the playfield page that travel a title's named shot routes.

ballpath.py is the shared model (JJP's jjpdrive/jjppf and Spike 2's balldrive/playfield); these
pin its timing, its presses, holds, the feeder it follows, the plan file a page reads, and the
Spike 2 driver's steps, all on a fake clock.
"""
import glob
import json
import math
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "spike2_emu")

pytestmark = pytest.mark.skipif(not os.path.isdir(RIG), reason="rig not present")

if RIG not in sys.path:
    sys.path.insert(0, RIG)

import ballpath  # noqa: E402
import balldrive  # noqa: E402

# Godzilla Pro's switches as its tables place them (name, id, x, y): enough for its route file.
GZ_SWITCHES = [
    ("SKILL SHOT", 46, 43, 288), ("LEFT SPINNER", 47, 50, 359), ("POP BUMPER", 49, 251, 413),
    ("UP LEFT FLIPPER EOS", 52, 72, 324), ("RIGHT SCOOP", 53, 250, 359),
    ("LEFT RETURN LANE", 56, 53, 505), ("RIGHT RETURN LANE", 57, 241, 505),
    ("RIGHT FLIPPER BUTTON", 59, 301, 656), ("LEFT FLIPPER BUTTON", 60, 12, 656),
    ("UP LEFT FLIP BUTTON", 61, 12, 656), ("SHOOTER LANE", 62, 283, 608), ("TROUGH 1", 71, 254, 612),
    ("L RAMP MADE OPTO", 73, 62, 82), ("BIG LOOP EXIT", 74, 90, 82), ("BUILDING EXIT", 75, 70, 162),
    ("GODZILLA TARGET", 76, 72, 215), ("BUILDING HIT OPTO", 77, 121, 178),
    ("R RAMP MADE OPTO", 81, 225, 32), ("BIG LOOP ENTER", 82, 268, 96), ("TOP SPINNER", 83, 181, 141),
    ("RIGHT SPINNER", 84, 227, 329),
]
GZ_COILS = [("RIGHT FLIPPER", 195, 581), ("LEFT FLIPPER", 99, 581), ("UP LEFT FLIP", 52, 315),
            ("RIGHT SCOOP", 250, 357), ("AUTO PLUNGER", 283, 638)]


def write_gz_tables(tmp_path):
    with open(tmp_path / "switch_xy.txt", "w") as f:
        f.write("# test\n")
        for name, sid, x, y in GZ_SWITCHES:
            f.write("%d 8 0 %s %d %d\n" % (sid, name, x, y))
    with open(tmp_path / "device_xy.txt", "w") as f:
        for name, x, y in GZ_COILS:
            f.write("coil %s %d %d 20 20 6 0 - playfield\n" % (name, x, y))
        f.write("led SCOOP BB-BATTLE 254 346 20 20 6 14 8b playfield\n")
    with open(tmp_path / "switch_list.txt", "w") as f:
        f.write("70 TROUGH 2\n")
    return str(tmp_path)


@pytest.fixture
def gz_tables(tmp_path):
    return write_gz_tables(tmp_path)


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += max(s, 0.001)


class Feed:
    """A trough and a shooter lane: what jjpball.Feeder / balldrive.Spike2Feed answer."""

    def __init__(self, trough=3):
        self.tr, self.lane, self.play = trough, False, 0

    def in_trough(self):
        return self.tr

    def lane_made(self):
        return self.lane

    def in_play(self):
        return self.play

    def plunge(self):
        if not self.lane:
            return False
        self.lane, self.play = False, self.play + 1
        return True

    def drain(self):
        self.play, self.tr = self.play - 1, self.tr + 1

    def eject(self):
        self.tr, self.lane = self.tr - 1, True


def gz_routes(tables):
    tb = ballpath.spike2_tables(tables)
    return ballpath.Routes.load(os.path.join(RIG, "routes", "godzilla_pro.json"), tb["switches"]), tb


def run(table, clock, secs, step=0.01):
    end = clock.t + secs
    while clock.t < end:
        clock.t += step
        table.poll()


# ---------------------------------------------------------------------------- the tables
def test_spike2_tables_read_places_ids_coils_and_buttons(gz_tables):
    tb = ballpath.spike2_tables(gz_tables)
    assert tb["switches"]["switch_l_ramp_made_opto"] == (62.0, 82.0)
    assert tb["ids"]["switch_l_ramp_made_opto"] == 73
    assert tb["ids"]["switch_trough_2"] == 70            # placed nowhere, but its id is known
    assert tb["coils"]["coil_up_left_flip"] == (52.0, 315.0)
    assert "coil_scoop_bb_battle" not in tb["coils"]      # lamps are not coils
    assert tb["buttons"] == {"left": "switch_left_flipper_button", "right": "switch_right_flipper_button",
                             "upper_left": "switch_up_left_flip_button"}
    assert tb["lane"] == "switch_shooter_lane" and tb["trough"] == "switch_trough_1"


def test_draft_finds_the_upper_flipper_and_the_made_optos(gz_tables):
    tb = ballpath.spike2_tables(gz_tables)
    data = ballpath.draft(tb["switches"], tb["coils"], (313, 710), 15.457, buttons=tb["buttons"],
                          lane=tb["lane"], trough=tb["trough"])
    assert set(data["flippers"]) == {"left", "right", "upper_left"}
    assert data["flippers"]["upper_left"]["pivot"] == [52.0, 315.0]
    assert data["flippers"]["left"]["pivot"][0] < data["flippers"]["right"]["pivot"][0]
    # the upper bat hangs well down toward the middle, not out like a lower one (PAD-1983)
    up = data["flippers"]["upper_left"]
    dx, dy = up["tip"][0] - up["pivot"][0], up["tip"][1] - up["pivot"][1]
    assert dx > 0 and 55 < math.degrees(math.atan2(dy, dx)) < 75
    assert up["up"][1] < up["tip"][1] and up["up"][0] > up["tip"][0]
    made = json.dumps(data["routes"])
    assert "switch_l_ramp_made_opto" in made and "switch_r_ramp_made_opto" in made
    assert ballpath._stem("switch_l_ramp_made_opto") == "l_ramp"


def test_every_godzilla_route_resolves(gz_tables):
    routes, _tb = gz_routes(gz_tables)
    assert {"left_ramp", "right_ramp", "big_loop", "left_orbit", "right_scoop"} <= set(routes.routes)
    for name in routes.routes:
        routes.path(routes.route(name)["path"])            # raises on a name not on the picture
    routes.path(routes.data["plunge"]["path"])
    for side, f in routes.flippers.items():
        assert f.get("button") in _tb["ids"], side


def test_a_bare_target_name_is_a_route(gz_tables):
    routes, _tb = gz_routes(gz_tables)
    for name in ("godzilla_target", "switch_godzilla_target"):
        r = routes.route(name)
        assert r["from"] == "any" and r["to"] == "back"
    with pytest.raises(KeyError):
        routes.route("no_such_shot")


# ---------------------------------------------------------------------------- motion and presses
def test_a_ramp_shot_presses_its_switches_in_order_at_a_pinballs_speed(gz_tables):
    routes, _tb = gz_routes(gz_tables)
    clock, presses = Clock(), []
    t = ballpath.Table(routes, press=lambda s, on: presses.append((clock.t, s, on)), now=clock)
    t.add("right")
    t0 = clock.t
    t.shoot("right_ramp")                                 # from the left flipper: a pass across first
    while t.busy():
        run(t, clock, 0.05)
    took = clock.t - t0
    assert 0.9 < took < 6.0, took
    run(t, clock, 0.4)                                    # the last switch's release
    ons = [s for _t, s, on in presses if on]
    assert ons.index("switch_left_flipper_button") < ons.index("switch_r_ramp_made_opto") \
        < ons.index("switch_right_return_lane")
    assert {s for _t, s, on in presses if not on} == set(ons)      # every press let go
    b = t.balls[0]
    assert b.state == "rest" and b.rest[0] == "right"


def test_the_scoop_holds_the_ball_then_lets_it_go(gz_tables):
    routes, _tb = gz_routes(gz_tables)
    clock, held = Clock(), {}
    t = ballpath.Table(routes, press=lambda s, on: held.__setitem__(s, on), now=clock)
    t.add("left")
    t.shoot("right_scoop")
    run(t, clock, 1.5)
    assert t.holding() and held.get("switch_right_scoop") is True
    run(t, clock, 3.0)                                    # max_s 3 with no coil to watch
    assert not t.holding() and held["switch_right_scoop"] is False
    while t.busy():
        run(t, clock, 0.05)
    assert t.balls[0].rest[0] == "left"


def test_the_held_ball_goes_when_its_coil_fires(gz_tables):
    routes, _tb = gz_routes(gz_tables)
    data = json.loads(json.dumps(routes.data))
    data["routes"]["right_scoop"]["path"][2]["hold"] = {"until": "coil_right_scoop", "max_s": 30}
    routes = ballpath.Routes(data, {k: v for k, v in routes.switches.items()})
    clock, fire = Clock(), {"coil_right_scoop": False}

    def fired(sym):
        v = fire.get(sym, False)
        fire[sym] = False
        return v
    t = ballpath.Table(routes, coil_fired=fired, now=clock)
    t.add("left")
    t.shoot("right_scoop")
    run(t, clock, 5.0)
    assert t.holding()
    fire["coil_right_scoop"] = True
    run(t, clock, 0.1)
    assert not t.holding()


def test_balls_follow_the_feeder_eject_plunge_and_drain(gz_tables):
    routes, _tb = gz_routes(gz_tables)
    clock, feed = Clock(), Feed(trough=3)
    t = ballpath.Table(routes, feed=feed, now=clock)
    run(t, clock, 0.1)
    assert t.balls == []
    feed.eject()                                          # the game served a ball
    run(t, clock, 2.0)
    assert [b.state for b in t.balls] == ["lane"]
    assert t.plunge() is True and feed.play == 1
    while t.busy():
        run(t, clock, 0.05)
    assert t.balls[0].state == "rest" and t.balls[0].rest[0] == "left"
    assert t.drain() is True
    while t.busy():
        run(t, clock, 0.05)
    assert t.balls == [] and feed.tr == 3 and feed.play == 0
    feed.eject()                                          # the game launches this one itself
    run(t, clock, 1.0)
    feed.plunge()
    run(t, clock, 0.1)
    assert t.balls and t.balls[0].state == "play"


# ---------------------------------------------------------------------------- the plan file
def test_the_plan_reader_draws_what_the_table_does_across_clocks(gz_tables, tmp_path):
    routes, _tb = gz_routes(gz_tables)
    wclock = Clock(5000.0)                                # the writer's clock (WSL)
    t = ballpath.Table(routes, now=wclock)
    t.add("left")
    t.shoot("big_loop")
    path = str(tmp_path / ballpath.SPIKE2_PLAN)
    ballpath.write_plan(path, t.plan())
    rclock = Clock(wclock.t - 7.0)                        # the reader's (Windows), 7 s behind
    r = ballpath.PlanReader(path, now=rclock)
    assert r.look() is not None and abs(r.skew - 7.0) < 1e-6
    for dt in (0.2, 0.6, 1.0):
        want = t.positions(wclock.t + dt)
        got = r.positions(rclock.t + dt)
        assert got[0][0] == want[0][0]
        assert abs(got[0][1] - want[0][1]) < 1.0 and abs(got[0][2] - want[0][2]) < 1.0
    assert r.spec() == routes.spec()


def test_the_plan_reader_looks_at_the_file_a_few_times_a_second(tmp_path, monkeypatch):
    path = str(tmp_path / "p.json")
    ballpath.write_plan(path, {"format": 1, "t": 10.0, "spec": {}, "balls": [], "flips": {}})
    clock, stats = Clock(10.0), []
    real = os.stat
    monkeypatch.setattr(ballpath.os, "stat", lambda p, *a, **k: (stats.append(p), real(p, *a, **k))[1])
    r = ballpath.PlanReader(path, now=clock)
    for _ in range(40):                                   # a second of a 40/s page
        r.look()
        clock.t += 0.025
    assert 5 <= len(stats) <= 10


def test_the_page_clears_the_balls_once_when_the_plan_goes(tmp_path):
    path = str(tmp_path / "p.json")
    ballpath.write_plan(path, {"format": 1, "t": 10.0, "spec": {"r": 8, "flippers": []},
                               "balls": [{"id": 1, "track": [[10.0, 5, 6]]}], "flips": {}})
    clock = Clock(10.0)
    pb = ballpath.PageBalls(ballpath.PlanReader(path, now=clock))
    f = pb.frame()
    assert f["b"] == [[1, 5, 6]] and f["spec"] == {"r": 8, "flippers": []}
    assert "spec" not in pb.frame()                       # the spec goes once
    os.remove(path)
    clock.t += 1.0
    assert pb.frame() == {"b": [], "f": []}
    assert pb.frame() is None


# ---------------------------------------------------------------------------- the Spike 2 driver
def test_balldrive_steps_play_a_ball_through(gz_tables):
    routes, tb = gz_routes(gz_tables)
    clock, feed, lines = Clock(), Feed(trough=6), []
    feed.eject()
    d = balldrive.Driver(routes, tb["ids"], feed=feed, log=lines.append, now=clock, sleep=clock.sleep)
    d.pump(0.5)
    rc = 0
    for step in ("plunge", "settle", "shoot left_ramp &", "settle", "shoot godzilla_target",
                 "shoot right_scoop", "drain", "flip right", "nothing_here"):
        rc = d.step(step)
        if step == "nothing_here":
            assert rc == 1
        else:
            assert rc == 0, (step, lines)
    assert feed.tr == 6 and feed.play == 0
    assert "unknown step: nothing_here" in lines
    assert d.step("shoot left_ramp") == 1                 # no ball left to shoot


@pytest.mark.skipif(os.name == "nt", reason="file modes are POSIX")
def test_plan_file_readable_by_others(tmp_path):
    # a rig job writes the plan as root; the page reads it as the user
    p = tmp_path / "padballs.json"
    ballpath.write_plan(str(p), {"t": 1, "balls": []})
    assert os.stat(p).st_mode & 0o044 == 0o044


# ---------------------------------------------------------------------------- every title's drafts

@pytest.mark.parametrize("sym,side", [
    ("coil_right_flipper", "right"), ("coil_left_flipper", "left"), ("UP LEFT FLIP", "upper_left"),
    ("coil_mid_r_flip", "middle_right"), ("coil_up_p/f_r_flip", "upper_right"),
    ("coil_flipper_right_hold", "right"), ("coil_lower_flipper", None)])
def test_flipper_side_reads_whole_words(sym, side):
    # Jaws LE: RIGHT FLIPPER, MID R FLIP and UP P/F R FLIP are three bats, not one averaged
    assert ballpath.flipper_side(sym) == side


def test_find_flippers_keeps_each_bat_apart():
    coils = {"coil_right_flipper": (194, 581), "coil_mid_r_flip": (258, 430),
             "coil_up_p_f_r_flip": (101, 180), "coil_left_flipper": (100, 581)}
    fl, _ = ballpath.find_flippers(coils, {})
    assert fl == {"right": [194, 581], "middle_right": [258, 430], "upper_right": [101, 180],
                  "left": [100, 581]}


def test_a_saved_jjp_dump_names_its_switches_and_gets_the_cabinet_buttons():
    # a title's saved devices.json says "name"; the live dump says "symbol"
    dev = {"switches": [{"name": "dswitch_left_ramp", "x": 10, "y": 20},
                        {"symbol": "dswitch_scoop", "x": 30, "y": 40},
                        {"name": "dswitch_unplaced"}]}
    places = ballpath.jjp_switch_places(dev)
    assert places == {"dswitch_left_ramp": (10, 20), "dswitch_scoop": (30, 40)}
    assert ballpath.jjp_buttons(places, dev) == {"left": "dswitch_l_flipper_lo",
                                                 "right": "dswitch_r_flipper_lo"}


def test_balldrive_names_a_route_switch_the_game_lacks(gz_tables):
    routes, tb = gz_routes(gz_tables)
    ids = dict(tb["ids"])
    del ids["switch_godzilla_target"]
    clock, feed, lines = Clock(), Feed(trough=6), []
    feed.eject()
    d = balldrive.Driver(routes, ids, feed=feed, log=lines.append, now=clock, sleep=clock.sleep)
    d.pump(0.5)
    for step in ("plunge", "settle", "shoot godzilla_target"):
        assert d.step(step) == 0, (step, lines)
    assert d.missing == {"switch_godzilla_target"} and d.presses > 0


@pytest.mark.parametrize("path", sorted(__import__("glob").glob(os.path.join(ROOT, "tools", "*", "routes", "*.json"))),
                         ids=os.path.basename)
def test_every_bat_is_a_bats_length_and_hangs_down(path):
    """A bat runs about 2.2 inches from its pivot to its tip's centre (Jaws and Iron Maiden have
    1.5 inch ones up the table), with its tip below the pivot at rest and higher when flipped."""
    with open(path) as f:
        data = json.load(f)
    ppi = data["px_per_inch"]
    for side, b in data["flippers"].items():
        assert 1.4 <= math.dist(b["pivot"], b["tip"]) / ppi <= 2.4, side
        assert b["tip"][1] > b["pivot"][1] and b["up"][1] < b["tip"][1], side


def test_the_page_draws_each_bat_wide_at_the_pivot_and_narrow_at_the_tip():
    r = ballpath.Routes({"format": 1, "px_per_inch": 16.0, "flippers": {
        "left": {"pivot": [90, 600], "tip": [126, 620], "up": [126, 580]},
        "upper_left": {"pivot": [80, 250], "tip": [84, 278], "up": [107, 262]}}}, {})
    for name, pv, tip, up, w, rb, rt in r.spec()["flippers"]:
        assert rb > rt > 0 and rb < 0.4 * 16.0
    pf = open(os.path.join(ROOT, "tools", "spike2_emu", "pfpage", "pf.js"), encoding="utf-8").read()
    assert "for (const [name, pv, tip, up, w, rb0, rt0] of sp.flippers" in pf


# ---------------------------------------------------------------------------- PAD-2474: the bats sit on the picture's
DRAWN = {"left": ((99.3, 180.6), (128.1, 200.4)), "right": ((194.4, 180.2), (165.7, 200.3)),
         "upper_left": ((51.4, 60.2), (63.2, 92.9))}
PPI = 15.457


def drawing(path=None, covered=()):
    """A service drawing of DRAWN's bats: each a dark outline and its rubber's round it."""
    from PIL import Image, ImageDraw
    k = 8
    im = Image.new("L", (300 * k, 260 * k), 255)
    d = ImageDraw.Draw(im)

    def cone(a, b, ra, rb, fill):
        h = math.dist(a, b)
        t, w = math.atan2(b[1] - a[1], b[0] - a[0]), math.acos((ra - rb) / h)
        pts = [(p[0] + q * math.cos(t + s * w), p[1] + q * math.sin(t + s * w))
               for p, q, s in ((a, ra, 1), (b, rb, 1), (b, rb, -1), (a, ra, -1))]
        d.polygon([(x * k + k / 2, y * k + k / 2) for x, y in pts], fill=fill)
        for p, q in ((a, ra), (b, rb)):
            x, y = p[0] * k + k / 2, p[1] * k + k / 2
            d.ellipse([x - q * k, y - q * k, x + q * k, y + q * k], fill=fill)
    for side, (a, b) in DRAWN.items():
        for grow, fill in ((4.0, 0), (2.6, 255), (1.4, 0), (0, 255)):
            cone(a, b, 0.22 * PPI + grow, 0.09 * PPI + grow, fill)
        if side in covered:                    # a ramp's rails printed over the pivot
            for o in (-3, 0, 3):
                d.line([((a[0] - 20) * k, (a[1] + o) * k), ((a[0] + 20) * k, (a[1] + o + 6) * k)], fill=0, width=8)
    im = im.resize((300, 260), Image.BOX)
    if path:
        im.save(path)
    return im


def test_a_bat_is_measured_from_the_picture_to_a_fraction_of_a_pixel():
    pytest.importorskip("PIL")
    import flipperfit
    im = drawing()
    for side, (pivot, tip) in DRAWN.items():
        got = flipperfit.measure(im, PPI, (pivot[0] + 5, pivot[1] - 4))     # the coil's place, a bit off
        assert math.dist(got["pivot"], pivot) < 0.4 and math.dist(got["tip"], tip) < 0.4, (side, got)
        assert got["base_r"] > got["tip_r"]
    assert flipperfit.measure(im, PPI, (250, 60)) is None                   # nothing drawn there


def test_a_tip_that_prints_grey_is_still_measured_to_its_end(monkeypatch):
    """In a small picture the last pixels of the narrow end are grey, not white."""
    pytest.importorskip("PIL")
    import flipperfit
    pivot, tip = DRAWN["right"]
    im = drawing()
    for x in range(int(tip[0]) - 6, int(tip[0]) + 7):
        for y in range(int(tip[1]) - 6, int(tip[1]) + 7):
            if math.dist((x, y), tip) < 5 and im.getpixel((x, y)) > 110:
                im.putpixel((x, y), 110)

    def off():
        got = flipperfit.measure(im, PPI, pivot)
        return abs(math.dist(got["pivot"], got["tip"]) - math.dist(pivot, tip)) if got else 99
    assert off() < 1.0
    monkeypatch.setattr(flipperfit, "LIGHTS", (128,))
    assert off() > 2.0


def test_every_games_two_lower_bats_are_the_same_length():
    for path in sorted(glob.glob(os.path.join(RIG, "routes", "*.json"))):
        with open(path, encoding="utf-8") as fh:
            bats = json.load(fh)["flippers"]
        a, b = (math.dist(bats[s]["pivot"], bats[s]["tip"]) for s in ("left", "right"))
        assert abs(a - b) < 0.04 * max(a, b), (os.path.basename(path), a, b)


def test_a_draft_puts_the_bats_where_the_picture_shows_them():
    pytest.importorskip("PIL")
    coils = {"coil_left_flipper": (104, 178), "coil_right_flipper": (190, 178), "coil_up_left_flip": (52, 60)}
    im = drawing(covered=("upper_left",))
    fl = ballpath.draft({}, coils, (300, 260), PPI, picture=im)["flippers"]
    for side in ("left", "right"):
        assert math.dist(fl[side]["pivot"], DRAWN[side][0]) < 0.4 and math.dist(fl[side]["tip"], DRAWN[side][1]) < 0.4
    assert fl["upper_left"]["pivot"] == [52, 60]          # hidden: its coil, which sits on the pivot


def test_remeasuring_moves_the_bats_and_keeps_swing_and_buttons(tmp_path):
    pytest.importorskip("PIL")
    data = {"px_per_inch": PPI, "flippers": {
        "left": {"pivot": [90.0, 170.0], "tip": [120.0, 170.0], "up": [90.0, 140.0], "button": "b1"},
        "upper_left": {"pivot": [50.0, 50.0], "tip": [50.0, 80.0], "up": [80.0, 50.0], "button": "b2"}}}
    coils = {"coil_left_flipper": (99, 181), "coil_right_flipper": (194, 181), "coil_up_left_flip": (52, 60)}
    done = ballpath.remeasure(data, coils, {"right": "b3"}, drawing(covered=("upper_left",)))
    fl = data["flippers"]
    assert done == {"left": True, "right": True, "upper_left": False}
    assert math.dist(fl["left"]["pivot"], DRAWN["left"][0]) < 0.4 and fl["left"]["button"] == "b1"
    a, b = ([fl["left"][k][i] - fl["left"]["pivot"][i] for i in (0, 1)] for k in ("tip", "up"))
    assert abs(a[0] * b[0] + a[1] * b[1]) < 0.02 * math.hypot(*a) * math.hypot(*b)      # still a 90 degree swing
    assert fl["right"]["button"] == "b3"                                               # one it lacked
    assert fl["upper_left"]["pivot"] == [52, 60] and fl["upper_left"]["tip"] == [52, 90]


@pytest.mark.parametrize("image, placed", [("playfield", True), ("Test/batman_playfield", True),
                                           ("TestMode/Rope_PRO-X7_TOP_rotated_cropped", True),
                                           ("backpanel", False), ("-", False)])
def test_coils_are_read_whatever_the_title_calls_its_picture(tmp_path, image, placed):
    (tmp_path / "device_xy.txt").write_text(
        "coil      LEFT FLIPPER       104   575   20   20    6     5  -      %s\n" % image)
    assert ballpath.spike2_tables(str(tmp_path))["coils"] == ({"coil_left_flipper": (104.0, 575.0)} if placed else {})


#: Godfather's switches on both ramps' ways, as its device tables place them on the picture.
GF_PLACES = {"switch_l_ramp_enter": (84, 107), "switch_l_ramp_made": (122, 21), "switch_l_ramp_return": (30, 331),
             "switch_r_ramp_enter": (231, 111), "switch_r_ramp_return": (196, 73), "switch_r_inlane": (251, 550),
             "switch_l_inlane_sensor": (42, 573)}


@pytest.mark.parametrize("route, start, first, then, gap, home", [
    ("right_ramp", "left", "switch_r_ramp_enter", "switch_l_ramp_made", (0.26, 0.97), "left"),
    ("left_ramp", "right", "switch_l_ramp_made", "switch_r_ramp_return", (0.05, 1.5), "right"),
])
def test_godfathers_ramps_cross_over(tmp_path, route, start, first, then, gap, home):
    """PAD-2518: each ramp comes home on the other side; the game counts a right ramp only when
    the ball makes the left ramp's top switch 0.26 to 0.97 s after the right ramp's entry."""
    with open(os.path.join(ROOT, "tools", "jjp_emu", "routes", "Godfather.json"), encoding="utf-8") as f:
        d = json.load(f)
    d["routes"] = {route: d["routes"][route]}
    d.pop("plunge", None)
    p = tmp_path / "Godfather.json"
    p.write_text(json.dumps(d), encoding="utf-8")
    clock, on = Clock(), {}
    t = ballpath.Table(ballpath.Routes.load(str(p), GF_PLACES),
                       press=lambda s, down: on.setdefault(s, clock.t) if down else None, now=clock)
    t.add(start)
    t.shoot(route)
    while t.busy():
        run(t, clock, 0.05)
    assert gap[0] <= on[then] - on[first] <= gap[1], on
    assert t.balls[0].state == "rest" and t.balls[0].rest[0] == home
