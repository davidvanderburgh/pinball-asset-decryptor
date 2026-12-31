# -*- coding: utf-8 -*-
"""padown_proc.py - PAD-2747: starts the game's own modes for a practice game (the P-ROC titles; Python 2 and 3).

The staged title.cfg names them (``practice_game = <id> | <NAME>``, from practice_games.py).  A starter is
``(start, running)``: *start(game)* does what the game does when a player earns the mode, *running(game)* says whether
it is on.  Both use the game's own calls, so its scoring, shows and endings are its own.  The mode starts when the ball
reaches the playfield, so no clock runs down in the shooter lane; an id in AT_BALL starts with the ball instead."""

import sys

PRACTICE_WAIT = 25.0        # many modes play an intro first (Tank Force: 15 s): this long until "did not start"
AT_BALL = {"houdini": ("master_magician",)}     # it begins on the plunge


def _let_go(name):
    """Ends one of the three modes (two of Hot Wheels', one of Oktoberfest's) that keep every drained ball for themselves,
    so that a practice game's last ball can end.  Hot Wheels' two serve a new ball as they stop, to go on with the game:
    not here, where it would lie in the lane after the game is over."""
    def stop(g):
        t = g.trough
        told = t.drain_callback
        t.serve = lambda *a, **k: None
        try:
            g.registered_modes[name].stop()
        finally:
            del t.serve
            if t.drain_callback is None:        # Redline, stopped early, puts back one it never kept: no ball would end
                t.drain_callback = told
    return stop


STOPS = {"hot_wheels": {"legend": _let_go("LegendMultiball"), "redline": _let_go("Redline")},
         "oktoberfest": {"duck_derby": _let_go("DuckDerby")}}    # as the flippers go off


def lines(title):
    """``[(id, NAME)]`` of title.cfg's practice_game lines."""
    out = []
    for s in (title.get("practice_game") or "").split("\n"):
        i, bar, name = s.partition("|")
        if bar and i.strip() and name.strip():
            out.append((i.strip(), name.strip()[:31]))
    return out


# ---------------------------------------------------------------- American Pinball's ApiLib games
def _reg(name):
    """A registered mode started with its own start()."""
    return (lambda g: g.registered_modes[name].start(), lambda g: g.registered_modes[name].is_started())


def _scene(name, scene="intro"):
    """One whose intro scene starts it."""
    return (lambda g: g.registered_modes["SceneController"].request_scene(g.registered_modes[name].get_scene(scene)),
            lambda g: g.registered_modes[name].is_started())


class _Done(object):
    """Stands in for the saucer that starts a mission in a game: it is told when the intro is over."""
    def process_task_list(self, arg=None):
        pass


def _only_while_on(g, name, what):
    """The mode, whose intro's end sends balls out even when the mode was stopped during the intro: now only while it
    runs."""
    r = g.registered_modes[name]
    if what not in vars(r):
        do = getattr(r, what)
        setattr(r, what, lambda *a, **k: do(*a, **k) if r.is_started() else None)
    return r


def _redline(g):
    r = _only_while_on(g, "Redline", "start_multiball")
    g.registered_modes["SceneController"].request_scene(r.get_scene("intro"))


def _mission(i):
    def start(g):
        skill = g.registered_modes["SkillShot"]
        if skill.is_started():
            skill.end_skill_shot()          # else its end brings the tank battle's intro on top of the mission's
        q = g.registered_modes["MissionQualifying"]
        q.next_mission = i
        q.mission_start_delegator = _Done()
        q.start_mission_intro()             # it picks the mission's character, and starts the mission as it ends
    return start, lambda g: g.registered_modes["MissionQualifying"].missions[i].is_started()


def _bbq(name):
    return (lambda g: g.registered_modes["BbqModeQualifying"].start_mode(g.registered_modes[name]),
            lambda g: g.registered_modes[name].is_started())


def _pitmaster(g):                          # the lock counts are the balls its intro sends out
    g.setPlayerState("left_saucer_locks_collected", 1)
    g.setPlayerState("right_saucer_locks_collected", 1)
    g.registered_modes["MainMultiball"].start()


def _battle(i):
    def start(g):
        b = g.registered_modes["Battles"]
        b.next_battle = i
        g.registered_modes["BattleTargets"].target_bank.reset()
        b.start_battle(b.battle_modes[i])
    return start, lambda g: g.registered_modes["Battles"].battle_modes[i].is_started()


def _tent(name):
    return (lambda g: g.registered_modes["TentSelector"].start_tent_feature(g.registered_modes[name]),
            lambda g: g.registered_modes[name].is_started())


# ---------------------------------------------------------------- Houdini
def _in(attr):
    return lambda g: getattr(g, attr) in g.modes


def _illusion(name, attr=None):
    def start(g):
        s = g.stage
        left = list(s.illusions_to_perform)
        if name in left:
            left.remove(name)
        s.illusions_to_perform = [name] + left
        s.players_choice = 0
        g.stage_mech.close_curtain()
        s.stage_status, s.multiplier = 2, 1
        s.start_illusion()
    return start, _in(attr or name)


def _movie(name):
    def start(g):
        m = g.movies
        if name in m.movies:
            m.movies.remove(name)
        m.movies.insert(0, name)
        m.start_movie()

    def running(g):
        return getattr(g.movies, "current_movie", None) in g.modes
    return start, running


def _jail_wizard(g):
    g.jail_escape.jail_escape_status = 9
    g.modes.add(g.jail_escape_wizard)


def _master_magician(g):
    g.houdini_letters.houdini_letter_status = 2
    g.houdini_letters.start_master_mag()


# ---------------------------------------------------------------- Legends of Valhalla: flags on its score display
def _legend(name):
    def start(g):
        s = g.score_display
        s.cancelskillshot()
        if s.selector_layer is None:        # the battle menu makes it, and nobody opened that menu here
            from procgame import dmd
            s.selector_layer = dmd.GroupedLayer(1366, 768, [])
            s.selector_layer.enabled = False
        g.battle_index = list(g.battle_data).index(name)
        s.start_battle(name)
        s.activate_music()
    return start, lambda g: g.score_display.BattleRunning == name


def _sd(method, flag):
    def start(g):
        g.score_display.cancelskillshot()
        getattr(g.score_display, method)()
    return start, lambda g: bool(getattr(g.score_display, flag))


def _wizard(name):
    def start(g):
        g.score_display.cancelskillshot()
        getattr(g.score_display, name)()
    return start, lambda g: g.getPlayerState("WizardMode") == name or g.score_display.BattleRunning == name


def _at_sea(method, flag):                  # the ship's locked balls feed it: they come from the trough instead
    start, running = _sd(method, flag)

    def go(g):
        start(g)
        g.trough.launch_and_autoplunge_balls(2)
    return go, running


# ---------------------------------------------------------------- Alice Cooper's Nightmare Castle
def _monster(key):
    def start(g):
        g.setPlayerState("currentmonster", key)
        g.setPlayerState("currentroom", "The Monster")
        g.room_control_mode.delayupdatedisplay()
    return start, lambda g: getattr(g, key + "_mode").modeStarted == 1


def _frank(g):                              # its two balls are the castle's locked ones: one more comes from the trough
    g.leftLockedGLOBAL = g.rightLockedGLOBAL = 1
    g.frank_mode.startMode()
    g.leftLockedGLOBAL = g.rightLockedGLOBAL = 0
    g.utilities_mode.launchBallIntoPlay(1, False)      # not addABall(): it reads a setting that 1.1.0.5 has not got


def _crypt(g):                              # startMode counts a locked ball back into play
    g.trough.num_balls_locked += 1
    g.trough.num_balls_in_play -= 1
    g.crypt_mode.startMode()
    g.utilities_mode.launchBallIntoPlay(1, False)


# ---------------------------------------------------------------- Rick and Morty
def _adventure(name):
    def start(g):
        g.adventure.adv_selected = name
        g.adventure.start()
    return start, lambda g: bool(g.adventure.adv_running)


def _gromflomite(g):
    """Its two balls are the ship's locked ones; the call that counts them into play sends two from the trough."""
    t = g.trough
    was = t.increase_num_in_play

    def count(n, *a, **k):
        if a and "GROMFLOMITE" in str(a[0]):
            del t.increase_num_in_play
            return t.add_balls(n)
        return was(n, *a, **k)
    t.increase_num_in_play = count
    g.ship.start_multiball()


# ---------------------------------------------------------------- The Big Lebowski: every mode is a class with an instance
def _dp(path):
    def module(name):                       # its Python is 2.6: no importlib
        __import__(name)
        return sys.modules[name]
    mod, cls = ("game.modes." + path).rsplit(".", 1)
    try:
        return getattr(module(mod), cls)
    except (ImportError, AttributeError):
        x = module("game.modes")
        for w in path.split("."):
            x = getattr(x, w)
        return x


def _dp_ready():
    """The skill shot goes, as when the game starts one of these itself."""
    s = _dp("Skillshot").instance
    if s is not None and s.is_active:
        s.remove_self()


def _dp_on(path):
    def running(_g):
        i = _dp(path).instance
        return bool(i is not None and (i.is_active or getattr(i, "stashed", False)))
    return running


def _rug(n):
    def start(_g):
        _dp_ready()
        R = _dp("rug.RugMode")
        R.instance = r = R.instances[n - 1]
        # the game holds the ball through the intro and makes the icon after it; here the ball rolls, and a multiball
        # started before the icon is there would stop the game
        r.icon = _dp("icons.RunningIcon")(13505306, r.seq_icon.animation.copy(), timer_support=True)
        R.instance.add_self()
        R.instance.start_mode()
        _dp("rug.RugStartup").instance.remove_self()
    return start, _dp_on("rug.RugMode%d" % n)


def _car(n):
    def start(_g):
        _dp_ready()
        for c in _dp("car.CarMode").instances:      # as in _rug: the icon is there before a multiball can want it
            if getattr(c, "icon", None) is None:
                c.icon = _dp("icons.RunningIcon")(9070671, c.seq_car_icon.animation.copy())
        s = _dp("car.CarSelection").instance
        s.add_self()
        s.mode_index = n - 1
        s.select()
    return start, _dp_on("car.CarMode%d" % n)


def _character(cls):
    def start(_g):
        _dp_ready()
        _dp("character." + cls).instance.lit = True
        _dp("character.Characters").instance.start(False)
    return start, lambda _g: bool(_dp("character.Characters").instance.running)


def _call(path, method, on):
    def start(_g):
        _dp_ready()
        getattr(_dp(path).instance, method)()
    return start, _dp_on(on)


def _bowling(_g):
    _dp_ready()
    _dp("bowling.BowlingStartup").instance.start(lambda *a, **k: None)


STARTERS = {
    "galactic_tank_force": {
        "udder": _mission(0), "walnuts": _mission(1), "berries": _mission(2), "fudge": _mission(3),
        "sprinkles": _mission(4), "ice_cream": _mission(5), "cowabongo": _reg("CowABongo"), "meltdown": _reg("Meltdown"),
        "air_strike": _reg("AirStrikeMultiball"), "zulu": _reg("TankZulu")},
    "bbq": {
        "ignition": _bbq("BbqModeTargets"), "rally": _bbq("BbqModeRamps"), "cruise": _bbq("BbqModeBumpers"),
        "bike": _bbq("BbqModeOrbits"), "custom": _bbq("BbqModeCustom"), "hot_sauce": _bbq("BbqModeSaucers"),
        "drag": _bbq("BbqModeLanes"), "lift_off": _bbq("BbqModeStopNScore"), "delivery": _bbq("BbqModeShotSequence"),
        "pitmaster": (_pitmaster, _reg("MainMultiball")[1]), "side_dish": _reg("SideDishMultiball"),
        "firework": _reg("FireworkFrenzy"), "meat_coma": _reg("MeatComaMultiball"), "final": _reg("BbqWizardBarryFinal")},
    "hot_wheels": {
        "triceratops": _battle(0), "cobra": _battle(1), "trex": _battle(2), "gorilla": _battle(3), "draven": _battle(4),
        "car_chaos": _scene("CarChaos"), "victory_lap": _scene("VictoryLapMultiball"),
        "loop_crash": (lambda g: g.registered_modes["LoopMultiballQualifying"].start_loop_multiball(),
                       _reg("LoopMultiball")[1]),
        "track": _scene("TrackMultiball", "start_multiball"),
        "legend": _reg("LegendMultiball"),
        "redline": (_redline, _reg("Redline")[1])},
    "oktoberfest": {
        "bumper_cars": _tent("BumperCars"), "chugging": _tent("Chugging"), "duck_hunt": _tent("DuckHunt"),
        "fud_frenzy": _tent("FudFrenzy"), "ring_toss": _tent("RingToss"), "rockin": _tent("RockinExpress"),
        "rotor": _tent("Rotor"), "sky_slide": _tent("SkySlide"), "stein_race": _tent("SteinRace"),
        "tap_it": _tent("TapIt"), "target_shooting": _tent("TargetShooting"), "juggling": _tent("Juggling"),
        "looper": _tent("Looper"), "flipper_meister": _tent("FlipperMeister"),
        "duck_derby": (lambda g: _only_while_on(g, "DuckDerby", "add_ball").start(), _reg("DuckDerby")[1]),
        "stein_slinging": _reg("SteinSlinging"), "corkscrew": _scene("RollerCoasterMultiball"),
        "uber": (lambda g: g.registered_modes["FoodStand"].start_uber_feature(), _reg("Uber")[1]),
        "calorie_coma": _scene("CalorieComa")},
    "houdini": {
        "needles": _illusion("needles"), "elephant": _illusion("elephant"), "straitjacket": _illusion("straitjacket"),
        "bullet": _illusion("bullet"), "water_torture": _illusion("water_torture"),
        "walls": _illusion("walk_through_walls"), "milkcan": _illusion("milkcan", "milkcan_escape"),
        "handcuff": _illusion("handcuff"), "cardking": _illusion("cardking"), "metamorph": _illusion("metamorph"),
        "seance": (lambda g: g.seance.start_multiball(), lambda g: g.seance.seance_status in (3, 4)),
        "trunk": (lambda g: g.trunk_multiball.start_multiball("subway"),
                  lambda g: g.trunk_multiball.trunkMB_status in (3, 4)),
        "jail": (lambda g: g.jail_escape.start_jail_escape(), lambda g: g.jail_escape.jail_escape_status == 3),
        "jail_wizard": (_jail_wizard, _in("jail_escape_wizard")),
        "grim": _movie("grim"), "beyond": _movie("beyond"), "terror": _movie("terror"), "haldane": _movie("haldane"),
        "master": _movie("master"),
        "movie_wizard": (lambda g: g.modes.add(g.movie_wizard), _in("movie_wizard")),
        "secret": (lambda g: g.secret_missions.start_mission(eject=False),
                   lambda g: g.secret_missions.mission_status == 3),
        "master_magician": (_master_magician, _in("mastermag"))},
    "legends_of_valhalla": {
        "banshee": _legend("Banshee"), "draugar": _legend("Draugar"), "deargdue": _legend("Deargdue"),
        "fossegrimen": _legend("Fossegrimen"), "leanansidhe": _legend("LeananSidhe"),
        "jormungandr": _legend("Jormungandr"), "dullahan": _legend("Dullahan"), "kraken": _legend("Kraken"),
        "grendel": _legend("Grendel"), "hel": _legend("Hel"), "fenrir": _legend("Fenrir"), "gwyllgi": _legend("Gwyllgi"),
        "thor": _legend("Thor"), "tyr": _legend("Tyr"), "loki": _legend("Loki"), "balder": _legend("Balder"),
        "raid": _sd("start_raid", "RaidInProgress"), "valhalla": _wizard("Valhalla"), "ragnarok": _wizard("Ragnarok"),
        "rage": _sd("Rage", "RageInProgress"), "war_on_land": _sd("starthurryup", "HurryupRunning"),
        "war_at_sea": _at_sea("WarAtSea_MB", "WarAtSea_multiball"), "viking": _at_sea("viking_MB", "viking_multiball"),
        "clans": (_sd("bloodrageclanwar_directions", "stop")[0], lambda g: bool(g.getPlayerState("WarOfTheClansIsRunning"))),
        "escape_kraken": _sd("EscapeTheKraken", "EscapeTheKrakenInProgress"),
        "rampage": _sd("StartRampage", "RampageInProgress"), "victory": _sd("victorylaps", "victorylapsInProgress")},
    "alice_cooper": dict(
        [(k, _monster(k)) for k in ("ethyl", "igor", "vampire", "wolf", "zombie", "alice", "pitcreature", "insect")],
        frank=(_frank, lambda g: g.frank_mode.modeStarted == 1), crypt=(_crypt, lambda g: g.crypt_mode.modeStarted == 1),
        # lit first: the left scoop starts it, as in a game that earned it
        bdb=(lambda g: g.bdb_mode.startMode(), lambda g: bool(g.bdb_mode.modeStarted or g.bdb_mode.mode_state))),
    "rick_and_morty": {
        "blood_dome": _adventure("THE BLOOD DOME"), "moonmen": _adventure("GOODBYE MOONMEN"),
        "potion": _adventure("RICK POTION No.9"), "pickle": _adventure("PICKLE RICK"),
        "pirates": _adventure("PIRATES OF THE PANCREAS"), "purging": _adventure("LOOK WHO'S PURGING NOW"),
        "roy": _adventure("ROY: A LIFE WELL LIVED"), "terry": _adventure("SCARY TERRY"),
        "schwifty": _adventure("GET SCHWIFTY"), "rickall": _adventure("TOTAL RICKALL"),
        "whirly": _adventure("WHIRLY DIRLY"),
        "gromflomite": (_gromflomite, lambda g: g.gromflomite_multiball in g.modes),
        "meeseeks": (lambda g: g.meeseeks_box.initiate_mania(), lambda g: g.meeseeks_mania in g.modes)},
    "big_lebowski": {
        "rug1": _rug(1), "rug2": _rug(2), "rug3": _rug(3), "rug4": _rug(4), "rug5": _rug(5), "rug6": _rug(6),
        "car1": _car(1), "car2": _car(2), "car3": _car(3), "donny": _character("Donny"), "dude": _character("TheDude"),
        "maude": _character("Maude"), "jesus": _character("Jesus"), "walter": _character("Walter"),
        "multiball": _call("MultiballStartup", "start_multiball", "Multiball"),
        "nihilists": _call("Nihilists", "start_showdown", "NihilistShowdown"),
        "bowling": (_bowling, lambda g: any(_dp_on("bowling." + c)(g) for c in ("BowlingSelection", "BowlingIntro",
                                                                                "Bowling"))),
        "abides": _call("DudeAbidesGoals", "start_dude_abides", "DudeAbides")},
}


def load(title):
    """The practice menu's lines for the game's own modes: what the runtime plays in a practice game, shaped like one of
    our modes but with no file and nothing for the mode engine to run."""
    game = (title.get("trace_game") or "").strip()
    have = STARTERS.get(game, {})
    stops = STOPS.get(game, {})
    return [{"own": i, "name": name, "title": name, "file": "", "cfg": {}, "running": False, "go": have[i][0],
             "on": have[i][1], "at_ball": i in AT_BALL.get(game, ()), "stop": stops.get(i)} for i, name in lines(title) if i in have]
