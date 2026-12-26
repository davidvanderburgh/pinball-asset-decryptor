# -*- coding: utf-8 -*-
"""padhold_proc.py - PAD-2487: the game's own modes and multiballs do not start while a mode of ours runs
(the P-ROC / SkeletonGame titles; Python 2 and 3).

``game_modes = hold`` (what a mode does when it says nothing)
    Ours does not start, or count toward a start, while one of the game's runs.  While ours runs the game's do not
    start; they start again when it ends.
``game_modes = end``     ours ends when one of the game's starts (and does not start over one)
``game_modes = ignore``  both run together
``hold_multiballs = no`` lets the game's multiballs through, ``allow_game_modes`` the modes it names.

Which of the game's modes count is title.cfg's ``held_modes`` and ``held_multiballs`` (game_holds.py): a name that is
not there is never touched.

HOW IT HOLDS ONE OFF.  Every one of these games asks itself "may this start now?" before it uses up what the player
earned: that is where GATES puts its foot in the door, so a lit mode stays lit, the lock keeps its ball count and a
ball in a scoop is kicked out by the game's own "nothing to start" path.  Refusing only at the mode queue would come
too late: the award would be gone, and a ball might wait for a mode that never comes.  The mode queue is looked at
as well (:meth:`Holds.refuse_add`), for a way in that no gate covers.
"""
import gc
import sys
import time

POLICIES = ("hold", "end", "ignore")
INTRO_SECONDS = 15.0            # how long a mode whose intro has begun counts as running before it is in the queue


def norm(name):
    return "_".join((name or "").lower().split())


def names_of(text):
    """Commas between names that may have spaces in them, else spaces."""
    text = text or ""
    return [" ".join(p.split()) for p in (text.split(",") if "," in text else text.split()) if p.strip()]


def class_name(x):
    return None if x is None else type(x).__name__


# ============================================================================ the games' doors
# (class, method, names, how).  names: the held names the method is about to start, or a function of (holds, the
# object, its arguments) that returns them.  With several names the door shuts when ANY of them is held.
#   "no"       answers False while held           "skip"   is not run while held
#   "intro"    not a door: from this call on the mode counts as running (its intro plays before it is queued)
#   a function (holds, the object, the method, args, kwargs, the name held off): does the game's own "not now"

def _grid(h, o, a):             # Barry O's BBQ Challenge: the mode the arrow is on
    return (class_name(o.MODE_GRID[o.mode_selected][0]),)


def _mission(h, o, a):          # Galactic Tank Force
    return (class_name(o.missions[o.next_mission]),)


def _battle(h, o, a):           # Hot Wheels
    return (class_name(o.battle_modes[o.next_battle]),)


def _side_dish(h, o, run, a, k, name):
    # one drop bank fewer: the next one asks again (drop_sets_for_sdm has not moved)
    o.game.adjPlayerState("drop_sets_completed", -1)


def _challenger(h, o, run, a, k, name):
    # Meat Coma is the only thing here that is held; the game's own "not ready, look again" for it
    if not o.is_meat_coma_qualified():
        return run(*a, **k)
    o.next_challenger_queued = True
    o.delay_or_reset(delay=0.1, handler=o.queue_next_challenger, name="queue_challenger")


def _abduct(h, o, run, a, k, name):
    o.countdown += 10           # as the game does during Mission Ice Cream


def _cow(h, o, run, a, k, name):
    o.game.adjPlayerState("cows_saved", -1)     # an abduction that was under way: the next cow earns it again


def _loops(h, o, run, a, k, name):
    # Loop Multiball is ready but held: loops stop counting, or the next one would start at once
    return False if o.loops_required_for_multiball() == 0 else run(*a, **k)


def _with(holds):
    """A door that runs the game's method with some of its values changed for the length of the call:
    holds(object, h) -> [(object, attribute, value)]."""
    def door(h, o, run, a, k, name):
        was = []
        try:
            for who, attr, value in list(holds(o, h)):
                was.append((who, attr, getattr(who, attr), value))
                setattr(who, attr, value)
            return run(*a, **k)
        finally:
            for who, attr, old, value in reversed(was):
                if getattr(who, attr, None) == value:       # the method did not move it on itself
                    setattr(who, attr, old)
    return door


_BBQ_MODES = ("BbqModeBumpers", "BbqModeCustom", "BbqModeLanes", "BbqModeOrbits", "BbqModeRamps", "BbqModeSaucers",
              "BbqModeShotSequence", "BbqModeStopNScore", "BbqModeTargets")
_TENTS = ("BumperCars", "Chugging", "DuckHunt", "FudFrenzy", "Looper", "RingToss", "RockinExpress", "Rotor",
          "SkySlide", "SteinRace", "TapIt", "TargetShooting", "Juggling", "FlipperMeister")


def _tent(h, o, a):             # Oktoberfest: the tent the player is choosing, else whichever could come
    try:
        n = o.current_candidate()
    except Exception:
        n = None
    return (n,) if n else _TENTS


# ---- Houdini: its parts sit in the mode queue all ball long and tell what they do by a status number
_ILLUSIONS = {"bullet": "BulletCatch", "cardking": "CardKing", "elephant": "Elephant", "handcuff": "Handcuff",
              "metamorph": "Metamorph", "milkcan": "MilkcanEscape", "needles": "Needles",
              "straitjacket": "StraitJacket", "walk_through_walls": "WalkThroughWalls",
              "water_torture": "WaterTorture"}


def _illusion(h, o, a):         # the poster the stage plays next; "status" lets the player choose: any of them
    due = o.illusions_to_perform[0] if o.players_choice == 0 and len(o.illusions_to_perform) else None
    return (_ILLUSIONS[due],) if due in _ILLUSIONS else tuple(sorted(_ILLUSIONS.values()))


def _stage(h, o, run, a, k, name):
    # a ball on the stage: down again as the game does with two balls in play (status 3 is only the stage bonus)
    if o.stage_status == 3 or not o.game.switches.stage.is_active():
        return run(*a, **k)
    o.cancel_delayed("delayed_check_of_stage")
    o.game.stage_mech.close_curtain()
    o.game.stage_mech.drop_ball()
    o.delay(delay=1, handler=o.check_stage_status)


def _scoop_names(h, o, a):
    st = o.game.secret_missions.mission_status
    return (("SecretMissions",) if st == 1 else ("SecretMissionWizard",) if st == 4 else ()) + (
        ("Seance",) if o.seance_status == 2 else ())


def _scoop(o, h):
    want = [n for n in _scoop_names(h, o, ()) if h.holder(n) is not None]
    if "SecretMissions" in want or "SecretMissionWizard" in want:
        yield o.game.secret_missions, "mission_status", 3       # as with a mission under way: the scoop kicks out
    if "Seance" in want:
        yield o, "seance_status", 0


def _adventure(h, o, a):        # Rick and Morty: the adventure that is due, by the class that plays it
    adv = o.game.adventure
    due = []
    if adv.adv_start:
        try:
            due.append(type(adv.adv_list[adv.adv_selected]).__name__)
        except (KeyError, TypeError):
            due += [n for n in h.by_norm.values() if n.startswith("Adventure") and n != "AdventureSelector"]
    return tuple(due)


def _rm_names(h, o, a):
    g = o.game
    due = list(_adventure(h, o, a))
    if o.mystery:
        due.append("Mystery")
    if g.getPlayerState("adv_player_select") and False not in g.adventure.adv_qualify:
        due.append("AdventureSelector")
    if g.ship.state == "RELEASE_READY":
        due.append("GromflomiteBattle")
    return tuple(due)


def _rm_scoop(o, h):            # what is due looks not due for this one shot, so the scoop just kicks the ball out
    want = [n for n in _rm_names(h, o, ()) if h.holder(n) is not None]
    if "Mystery" in want:
        yield o, "mystery", False
    if "AdventureSelector" in want:
        yield o.game.adventure, "adv_qualify", [False]
    if any(n.startswith("Adventure") and n != "AdventureSelector" for n in want):
        yield o.game.adventure, "adv_start", False


#: Alice Cooper: every mode sits in the queue all game long with a modeStarted of its own
_AC = {"ethylMode": "ethyl_mode", "igorMode": "igor_mode", "vampireMode": "vampire_mode", "wolfMode": "wolf_mode",
       "zombieMode": "zombie_mode", "pitcreatureMode": "pitcreature_mode", "aliceMode": "alice_mode",
       "insectMode": "insect_mode", "bdbMode": "bdb_mode", "FrankMode": "frank_mode", "cryptMode": "crypt_mode",
       "flyMode": "fly_mode", "hurryupmmode": "hurryup_mode", "SlingMode": "sling_mode"}


def _monster(h, o, a):
    return ("%sMode" % o.game.getPlayerState("currentmonster"),)


def _monster_from(room):
    """The orbit that goes from *room* into the monster's: held, the ball just runs round it."""
    def names(h, o, a):
        g = o.game
        return _monster(h, o, a) if g.getPlayerState("currentroom") == room or g.forceball3gimme == 1 else ()
    return names


def _monster_late(h, o, run, a, k, name):
    # past the orbits (a monster given at the plunge): back to the room before it, so the next orbit starts it
    g = o.game
    g.forceball3gimme = 0
    g.do_not_start_mode = g.mode_about_to_start = False
    g.setPlayerState("currentroom", "The Laboratory")
    g.currentRoom = "The Laboratory"


def _frank(h, o, run, a, k, name):
    # the second castle ball: both come out, counted as the game counts them when Frank starts
    g = o.game
    if g.switches.target3.is_closed() is False or g.isMonsterModeStarted() > 0:
        return run(*a, **k)
    g.base_game_mode.setServo(g.riserMax, "riser")
    g.trough.num_balls_in_play += 1
    g.frank_mode.resetServoState(force=True)


def _crypt(h, o, run, a, k, name):
    # the ball in the crypt is let out by the drop target; the game counts it so when it starts Ethyl
    g = o.game
    if not o.is_crypt_lock_ready() or g._tilting:
        return run(*a, **k)
    g.trough.num_balls_locked -= 1
    g.trough.num_balls_in_play += 1
    o.reset_crypt_mode()


def _ac_mystery(h, o, run, a, k, name):
    o.mysteryActive = True          # still lit, for the next ball in the scoop


def _ac_status(game):
    out = [n for n, at in _AC.items() if (getattr(getattr(game, at), "modeStarted", 0) or 0) > 0]
    if game.bdb_mode.about_to_start_bdb or game.bdb_mode.mode_state == 1:
        out.append("bdbMode")
    if game.rightLockedGLOBAL == 1:                 # Frank's intro
        out.append("FrankMode")
    if game.room_monster_mode.introPlaying:
        out.extend(_monster(None, game.room_monster_mode, ()))
    return out


def _films(h, o, a):
    return tuple(n for n in h.by_norm.values() if n.startswith("Film")) + ("MovieWizard",)


def _movie(h, o, run, a, k, name):
    g = o.game
    if not g.getPlayerState("movie_ready"):
        return run(*a, **k)
    g.setPlayerState("movie_ready", False)
    try:
        return run(*a, **k)
    finally:
        g.setPlayerState("movie_ready", True)


# ---- Legends of Valhalla: one class, ScoreDisplay, runs every mode; its flags and the player's state tell which
def _says(game, **said):
    """(the game, "getPlayerState", one that answers *said* for those names) for _with."""
    real = game.getPlayerState
    return game, "getPlayerState", lambda key, *a, **k: said[key] if key in said else real(key, *a, **k)


def _lov_status(game):
    o = game.score_display
    st, out = game.getPlayerState, []
    if o.menu_active or o.BattleRunning or st("BattleRunning"):
        out.append("Battle")
    for name, flag in (("Raid", o.RaidInProgress), ("BloodRage", o.RageInProgress), ("Rampage", o.RampageInProgress),
                       ("EscapeTheKraken", o.EscapeTheKrakenInProgress), ("VikingMultiball", o.viking_multiball),
                       ("WarAtSea", o.WarAtSea_multiball), ("VictoryLaps", o.victorylapsInProgress),
                       ("WarOnLand", o.HurryupRunning is not False), ("WarOfTheClans", st("WarOfTheClansIsRunning"))):
        if flag:
            out.append(name)
    if st("WizardMode") in ("Ragnarok", "Valhalla"):
        out.append(st("WizardMode"))
    return out


def _lov_wizard(h, o, a):
    st = o.game.getPlayerState
    return tuple(n for n in ("Ragnarok", "Valhalla") if st(n + "_Qualified") is True)


def _lov_eject(h, o, run, a, k, name):
    o.delay(delay=1.1, handler=o.delay_eject)       # the scoop leaves the ball to the battle menu


def _lov_later(name):
    """A wizard mode on its way: lit again, for the next ball in the scoop."""
    def door(h, o, run, a, k, held):
        o.game.setPlayerState(name + "_Qualified", True)
        if not o.BattleRunning:
            o.ModeInProgress = False
    return door


def _lov_raid_due(h, o, a):
    st = o.game.getPlayerState
    return ("Raid",) if (st("raidings") or 0) >= (o.Raid_Qualify or 10) and not st("VikingRaidSecondTime") else ()


def _lov_raid(h, o, run, a, k, name):
    o.game.setPlayerState("VikingRaidSecondTime", False)    # not used up: the next ball in the ship asks again
    o.letitpass()


def _lov_ship(h, o, a):         # the third ball: the sea multiball that is due
    st = o.game.getPlayerState
    if (st("balls_locked") or 0) < 2 or st("shiplocks_enabled") is not True:
        return ()
    return ("WarAtSea",) if st("Task5") == 0 else ("VikingMultiball",)


def _houdini_status(game):
    out = []
    if game.seance.seance_status in (3, 4):
        out.append("Seance")
    if game.trunk_multiball.trunkMB_status in (3, 4):
        out.append("TrunkMultiball")
    if game.straitjacket.straitJacket_status in (1, 2):
        out.append("StraitJacket")
    if game.jail_escape.jail_escape_status in (2, 3):
        out.append("JailEscape")
    if game.secret_missions.mission_status == 2:    # 3, its shots still to make, goes on over balls beside everything
        out.append("SecretMissions")
    if game.stage.stage_status == 2:
        out.append(class_name(game.stage.current_illusion) if game.stage.current_illusion_name else "BulletCatch")
    if game.movies.movie_status == 3:
        out.append(class_name(game.movies.current_movie) or "MovieWizard")
    return out


# ------------------------------------------------------------------------------------ The Big Lebowski
def _dp(*path):
    """The one *path* mode of the game (its modules keep it as <Class>.instance), None before it is made."""
    o = sys.modules.get("game")
    for n in ("modes",) + path:
        o = getattr(o, n, None)
    return getattr(o, "instance", None)


def _dp_on(*path):
    o = _dp(*path)
    return o is not None and bool(o.is_active)      # a property in the game's dp framework, not a call


def _tbl_status(game):
    out = []
    for name, paths in (("Multiball", (("Multiball",),)), ("NihilistShowdown", (("NihilistShowdown",),)),
                        ("DudeAbides", (("DudeAbides",),)), ("RugMode", (("rug", "RugMode"),)),
                        ("Bowling", (("bowling", "BowlingSelection"), ("bowling", "Bowling"))),
                        ("CarMode", (("car", "CarSelection"), ("car", "CarMode")))):
        if any(_dp_on(*q) for q in paths):
            out.append(name)
    c = _dp("character", "Characters")
    if c is not None and (c.running or c.characters_start_layer.enabled):
        out.append("Characters")
    return out


def _tbl_scoop(h, o, a):
    return tuple(n for n, due in (
        ("Mystery", _dp("Mystery").level and not o.scoop_mystery_awarded),
        ("DudeAbides", _dp_on("DudeAbidesGoals") and _dp("DudeAbidesGoals").is_dude_abides_lit()),
        ("NihilistShowdown", _dp("Nihilists").lit and not o.scoop_dont_start_nihilist_showdown)) if due)


def _tbl_scoop_off(o, h):
    if h.holder("Mystery") is not None:
        yield o, "scoop_mystery_awarded", True
    if h.holder("DudeAbides") is not None:
        yield _dp("DudeAbidesGoals"), "is_dude_abides_lit", lambda: False
    if h.holder("NihilistShowdown") is not None:
        yield o, "scoop_dont_start_nihilist_showdown", True


def _tbl_upper(h, o, a):
    return tuple(n for n, due in (("Bowling", _dp("bowling", "BowlingStartup").bowling_lit),
                                  ("CarMode", _dp("car", "CarStartup").lit)) if due)


def _tbl_upper_off(o, h):
    if h.holder("Bowling") is not None:
        yield _dp("bowling", "BowlingStartup"), "bowling_lit", False
    if h.holder("CarMode") is not None:
        yield o, "mpfScoop_dont_start_car_mode", True


def _tbl_saucer(h, o, a):
    return tuple(n for n, due in (("Bowling", _dp("bowling", "BowlingStartup").bowling_lit),
                                  ("Characters", len(_dp("character", "Characters").get_lit_characters()) > 0)) if due)


def _tbl_saucer_off(o, h):
    if h.holder("Bowling") is not None:
        yield _dp("bowling", "BowlingStartup"), "bowling_lit", False
    if h.holder("Characters") is not None:
        yield o, "saucer_started_characters", True


def _tbl_rug(h, o, a):          # the rug is all the way out and the ball went under it (lock): its mode starts
    return ("RugMode",) if o.is_active and o.position >= 1.0 and a[0].lock else ()


GATES = {
    "alice_cooper": (
        ("roomControlMode", "sw_righMagnet_active", _monster_from("The Laboratory"), "skip"),
        ("roomControlMode", "sw_leftMagnet_active", _monster_from("The Dungeon"), "skip"),
        ("roomMonsterMode", "playIntro", _monster, "skip"),
        ("roomMonsterMode", "startMonster", _monster, _monster_late),
        ("castleMode", "setRightLock", ("FrankMode",), _frank),
        ("LowerDropTargetsMode", "test_crypt", ("cryptMode",), _crypt),
        ("bdbMode", "check_for_start_condition", ("bdbMode",), "skip"),
        ("flyMode", "startMode", ("flyMode",), "skip"),
        ("SlingMode", "startMode", ("SlingMode",), "skip"),
        ("mysteryAwardMode", "selectaward", ("mysteryAwardMode",), _ac_mystery),
    ),
    "big_lebowski": (
        ("GeneralGameplay", "check_scoop", _tbl_scoop, _with(_tbl_scoop_off)),
        ("GeneralGameplay", "check_mpf_scoop", _tbl_upper, _with(_tbl_upper_off)),
        ("GeneralGameplay", "check_saucer", _tbl_saucer, _with(_tbl_saucer_off)),
        ("RugStartup", "rug_listener", _tbl_rug, "skip"),
        ("MultiballStartup", "start_multiball", ("Multiball",), "skip"),    # the locks stay made: the next one asks
        ("DudeAbidesGoals", "start_dude_abides", ("DudeAbides",), "skip"),
        ("Nihilists", "start_showdown", ("NihilistShowdown",), "skip"),
    ),
    "rick_and_morty": (
        ("Scoop", "process_scoop_shot", _rm_names, _with(_rm_scoop)),
        ("Portal", "sw_subway_active", _adventure, _with(lambda o, h: [(o.game.adventure, "adv_start", False)])),
        ("Ship", "start_multiball", ("GromflomiteBattle",), "skip"),        # the locks stay full; the scoop asks again
        ("MeeseeksBox", "check_mania_status", ("MeeseeksMania",), "no"),
    ),
    "houdini": (
        ("Stage", "stage_entered", _illusion, _stage),
        ("Seance", "sw_lowerVuk_active_for_1s", _scoop_names, _with(_scoop)),
        ("TrunkMultiball", "award_lock", ("TrunkMultiball",), _with(lambda o, h: [(o.game, "mb_disabled", True)])),
        ("Movies", "leftTroughEntered", _films, _movie),
        ("MagicShop", "process_mystery_hole", ("JailEscape", "JailEscapeWizard"), _with(
            lambda o, h: [(o.game.jail_escape, "jail_escape_status", 98)] if o.game.jail_escape.jail_escape_status == 1
            else [])),
        ("HoudiniLetters", "is_mastermag_startable", ("MasterMagician",), "no"),
        ("EscapeBeyond", "start_return", ("ReturnFromBeyond",), "skip"),
        ("EscapeBeyond", "start_escape", ("EscapeDeath",), "skip"),
    ),
    "bbq": (
        ("BbqModeQualifying", "is_mode_start_allowed", _grid, "no"),
        ("BbqWizardQualifying", "is_stage_start_qualified", ("BbqWizardBarryFinal",), "no"),
        ("MainMultiballQualifying", "is_multiball_start_allowed", ("MainMultiball",), "no"),
        ("Fireworks", "is_firework_frenzy_start_ready", ("FireworkFrenzy",), "no"),
        ("SideDish", "start_sidedish_multiball", ("SideDishMultiball",), _side_dish),
        ("Challengers", "queue_next_challenger", ("MeatComaMultiball",), _challenger),
    ),
    "galactic_tank_force": (
        ("MissionQualifying", "is_mission_start_allowed", _mission, "no"),
        ("MissionQualifying", "start_mission_intro", _mission, "intro"),
        ("Lab", "is_mystery_collectable", ("Lab",), "no"),
        ("TankZulu", "is_qualified", ("TankZulu",), "no"),
        ("AirStrikeQualifying", "is_qualifying_allowed", ("AirStrikeMultiball",), "no"),
        ("Pops", "is_meltdown_startable", ("Meltdown",), "no"),
        ("FlyingSaucer", "start_abduction", ("CowABongo",), _abduct),
        ("CowABongo", "start", ("CowABongo",), _cow),
    ),
    "hot_wheels": (
        ("Battles", "is_battle_startable", _battle, "no"),
        ("Battles", "start_battle_intro", _battle, "intro"),
        ("HeroCars", "is_legend_multiball_allowed", ("LegendMultiball",), "no"),
        ("CarChaos", "is_car_chaos_allowed", ("CarChaos",), "no"),
        ("MysteryAwards", "is_mystery_collectable", ("MysteryAwards",), "no"),
        ("TrackMultiballQualifying", "is_multiball_allowed", ("TrackMultiball",), "no"),
        ("LoopMultiballQualifying", "is_loop_multiball_ready", ("LoopMultiball",), "no"),
        ("LoopMultiballQualifying", "is_loop_multiball_qualifying_allowed", ("LoopMultiball",), _loops),
    ),
    "legends_of_valhalla": (
        ("ScoreDisplay", "sw_scoop_active_for_100ms", _lov_wizard,
         _with(lambda o, h: [_says(o.game, Ragnarok_Qualified=False, Valhalla_Qualified=False)])),
        ("ScoreDisplay", "start_battle_selector", ("Battle",), _lov_eject),
        ("ScoreDisplay", "Mystery", ("Battle",), "skip"),
        ("ScoreDisplay", "Ragnarok", ("Ragnarok",), _lov_later("Ragnarok")),
        ("ScoreDisplay", "Valhalla", ("Valhalla",), _lov_later("Valhalla")),
        ("ScoreDisplay", "ball_entered_ship", _lov_raid_due, _with(lambda o, h: [_says(o.game, raidings=0)])),
        ("ScoreDisplay", "start_raid", ("Raid",), _lov_raid),
        ("ScoreDisplay", "lockitup", _lov_ship, _with(lambda o, h: [_says(o.game, shiplocks_enabled=False)])),
        ("ScoreDisplay", "lockitupvirtually", _lov_ship, _with(lambda o, h: [_says(o.game, shiplocks_enabled=False)])),
        ("ScoreDisplay", "Rage", ("BloodRage",), "skip"),
        ("ScoreDisplay", "AddRampageLetter", ("Rampage",), _with(lambda o, h: [(o, "RaidInProgress", True)])),
        ("ScoreDisplay", "sw_bloodtarget_active", ("WarOfTheClans",),
         _with(lambda o, h: [_says(o.game, WarOfTheClansQualified=False)])),
        ("ScoreDisplay", "EscapeTheKraken", ("EscapeTheKraken",), "skip"),
        ("ScoreDisplay", "starthurryup", ("WarOnLand",), "skip"),
        ("ScoreDisplay", "victorylaps", ("VictoryLaps",), "skip"),
    ),
    "oktoberfest": (
        ("BeerBarrelMultiballLocks", "is_lock_allowed", ("BeerBarrelMultiball",), "no"),
        ("RollerCoasterMultiballLocks", "is_lock_allowed", ("RollerCoasterMultiball",), "no"),
        ("SteinSlinging", "is_stein_slinging_allowed", ("SteinSlinging",), "no"),
        ("DuckDerby", "is_duck_derby_allowed", ("DuckDerby",), "no"),
        ("OktoberfestMystery", "is_mystery_collectable", ("OktoberfestMystery",), "no"),
        ("TentServices", "is_tent_feature_startable", _tent, "no"),
        ("FoodStand", "is_food_stand_startable", ("CalorieComa", "Uber"), "no"),
    ),
}

#: a part of the game in its mode queue that is choosing a mode: it counts as running, and is never refused
CHOOSERS = {"oktoberfest": ("TentSelector",)}


def _bbq_starting(game):
    q = getattr(game, "mode_BbqModeQualifying", None)
    return _grid(None, q, ()) if getattr(q, "mode_starting", False) else ()


#: names that run now though the mode queue does not have them (yet)
STATUS = {"alice_cooper": _ac_status, "big_lebowski": _tbl_status, "bbq": _bbq_starting, "houdini": _houdini_status,
          "legends_of_valhalla": _lov_status}
#: held names that sit in the mode queue all ball long: only STATUS says whether they run, and the queue never refuses
RESIDENT = {"big_lebowski": ("Characters", "Mystery"),
            "alice_cooper": tuple(_AC) + ("mysteryAwardMode",),
            "houdini": ("Seance", "TrunkMultiball", "SecretMissions", "JailEscape")}


class Holds(object):
    """What the modes of ours that run now keep from starting, and whether one of the game's runs."""

    def __init__(self, rt, title, running, log):
        """rt: the runtime's mode (pad_modes, game); title: title.cfg (held_game: the port's game); running(game, rt): the
        class names in the game's mode queue."""
        self.rt, self.log, self.running = rt, log, running
        self.key = title.get("held_game") or ""
        self.modes = names_of(title.get("held_modes"))
        self.mbs = names_of(title.get("held_multiballs"))
        self.by_norm = dict((norm(n), n) for n in self.modes + self.mbs)
        self.mb_norm = set(norm(n) for n in self.mbs)
        self.on = bool(self.by_norm)
        self.begun = {}                 # norm(name) -> when its intro began
        self.in_door = 0
        self.missing = []
        for m in rt.pad_modes:
            self.rules(m)

    def rules(self, m):
        cfg = m.get("hold_cfg") or {}
        pol = (cfg.get("game_modes") or "hold").strip().lower()
        if pol not in POLICIES:
            self.log("%s: game_modes = %s: not hold, end or ignore; hold" % (m["name"], pol))
            pol = "hold"
        m["game_modes"] = pol if self.on else "ignore"
        m["hold_multiballs"] = (cfg.get("hold_multiballs") or "yes").strip().lower() not in ("no", "off", "0", "false")
        m["allow_game_modes"] = set(norm(n) for n in names_of(cfg.get("allow_game_modes")))
        m["held_told"] = set()

    # ------------------------------------------------------------------ what counts
    def minds(self, m, name):
        """Whether mode m keeps away from the game's *name*."""
        n = norm(name)
        return (n in self.by_norm and n not in m["allow_game_modes"]
                and (m["hold_multiballs"] or n not in self.mb_norm))

    def now(self):
        """The names of the game's modes that run, are being chosen or have begun their intro."""
        if not self.on:
            return []
        game = self.rt.game
        got = list(self.running(game, self.rt))
        out = [n for n in got if norm(n) in self.by_norm and n not in RESIDENT.get(self.key, ())]
        if any(c in got for c in CHOOSERS.get(self.key, ())):
            out.extend(n for n in _TENTS if n not in out)
        st = STATUS.get(self.key)
        if st is not None:
            try:
                out.extend(n for n in st(game) if n and n not in out)
            except Exception:
                pass
        for n, at in list(self.begun.items()):
            if self.by_norm[n] in out or time.time() - at > INTRO_SECONDS or time.time() < at:
                del self.begun[n]
            else:
                out.append(self.by_norm[n])
        return out

    def busy(self, m):
        """The game's mode m may not run beside now, or None."""
        if not self.on or m["game_modes"] == "ignore":
            return None
        for n in self.now():
            if self.minds(m, n):
                return n
        return None

    def any_multiball(self):
        """A multiball of the game's still runs."""
        return self.on and any(norm(n) in self.mb_norm for n in self.now())

    def holder(self, name):
        """The mode of ours that keeps the game's *name* from starting now, or None."""
        n = norm(name)
        if not self.on or n not in self.by_norm:
            return None
        got = None
        for m in self.rt.pad_modes:
            if m["running"] and m["game_modes"] == "hold" and self.minds(m, n):
                got = m
                break
        if got is None or self.rt.pad_takes_place(name):        # ours starts in its place: the game may go on to it
            return None
        return got

    def held(self, names):
        """(mode, name) for the first of *names* that is held off now, or None."""
        for n in names:
            m = self.holder(n) if n else None
            if m is not None:
                return m, self.by_norm[norm(n)]
        return None

    def tell(self, m, name):
        if name not in m["held_told"]:
            m["held_told"].add(name)
            self.log("%s: the game's %s held off" % (m["name"], name))

    def refuse_add(self, mode):
        """The game is putting *mode* in its queue: True when it must not.  The doors above should have been first."""
        got = self.held((class_name(mode),))
        if got is None or got[1] in RESIDENT.get(self.key, ()):
            return False
        self.tell(*got)
        self.log("%s: %s came to the mode queue past its door" % (got[0]["name"], got[1]))
        return True

    def begin(self, m):
        """Mode m starts: the lamps of what it holds off go out."""
        m["held_told"] = set()
        if self.on and m["game_modes"] == "hold":
            self.lamps()

    def over(self, m):
        """Mode m ended: what is ready to start is lit again."""
        if self.on and m["game_modes"] == "hold":
            self.lamps()

    def lamps(self):
        f = getattr(self.rt.game, "update_lamps", None)
        if f is not None:
            try:
                f()
            except Exception as e:
                self.log("hold: update_lamps: %s: %s" % (type(e).__name__, e))

    # ------------------------------------------------------------------ the doors
    def install(self):
        """Puts the doors on the game's classes.  Called again until every one is there (a module the game loads
        late)."""
        if not self.on:
            return
        self.missing = []
        done = 0
        for cls, meth, names, how in GATES.get(self.key, ()):
            found = classes(cls, meth)
            if not found:
                self.missing.append("%s.%s" % (cls, meth))
            for c in found:
                self.door(c, meth, names, how)
                done += 1
        self.log("hold: %d of the game's modes and multiballs, %d door(s)%s" % (
            len(self.by_norm), done, "; NOT FOUND " + " ".join(self.missing) if self.missing else ""))

    def door(self, cls, meth, names, how):
        orig = getattr(cls, meth)
        orig = getattr(orig, "__func__", orig)
        h = self
        orig = getattr(orig, "pad_door", orig)              # a second runtime (the game made its modes again)

        def gate(o, *a, **k):
            try:
                want = names(h, o, a) if callable(names) else names
                got = h.held(want) if how != "intro" else None
                if how == "intro":
                    for n in want:
                        if n and norm(n) in h.by_norm:
                            h.begun[norm(n)] = time.time()
            except Exception as e:
                h.log("hold: %s.%s: %s: %s" % (cls.__name__, meth, type(e).__name__, e))
                got = None
            if got is None:
                return orig(o, *a, **k)
            if how in ("no", "skip"):
                # is_..._allowed is asked for the lamps too: only a start that is due is worth a line, and that
                # cannot be told from here, so the first question of a run gets it
                h.tell(*got)
                return False if how == "no" else None
            h.tell(*got)
            return how(h, o, lambda *aa, **kk: orig(o, *aa, **kk), a, k, got[1])
        gate.__name__ = meth if sys.version_info[0] >= 3 else str(meth)
        gate.pad_door = orig
        setattr(cls, meth, gate)
        rebind(cls, meth, orig, gate)


def classes(name, meth):
    """Every loaded class called *name* that has *meth*."""
    out = []
    for mod in list(sys.modules.values()):
        c = None
        try:
            c = getattr(mod, "__dict__", {}).get(name)
        except Exception:
            pass
        if isinstance(c, type) and c.__name__ == name and callable(getattr(c, meth, None)) and c not in out:
            out.append(c)
    return out


def rebind(cls, meth, orig, gate):
    """SkeletonGame keeps a mode's switch methods as bound methods from when the mode was made: those of *meth*
    are pointed at the door.  Dutch Pinball's games keep a shot's listeners the same way."""
    if meth.endswith("_listener"):
        for o in gc.get_objects():
            if type(o).__name__ == "EventListener":
                f = getattr(o, "listener", None)
                if isinstance(getattr(f, "__self__", None), cls) and getattr(f, "__name__", "") == meth:
                    o.listener = getattr(f.__self__, meth)
        return
    if not meth.startswith("sw_"):
        return
    for o in gc.get_objects():
        try:
            if not isinstance(o, cls):
                continue
        except Exception:
            continue
        rows = getattr(o, "_Mode__accepted_switches", None)
        for i, r in enumerate(rows or ()):
            f = getattr(r, "handler", None)
            if getattr(f, "__self__", None) is o and getattr(getattr(f, "__func__", None), "__name__", "") == meth:
                try:
                    rows[i] = r._replace(handler=getattr(o, meth))
                except Exception:
                    try:
                        r.handler = getattr(o, meth)
                    except Exception:
                        pass
