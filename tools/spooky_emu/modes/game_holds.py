"""game_holds.py - PAD-2487: which of a game's own modes and multiballs a custom mode holds off while it runs.

One table for every maker whose games are not JJP or Stern (those have their own: jjpmodes.c, stern/mode_project.py).
A title in HOLDS has a runtime that keeps these from STARTING while one of our modes runs with ``game_modes = hold``
(what a mode does when it says nothing); a title that is not in it cannot, and :func:`why_not` says why.

The names are the ones the game's own code has (its port report's game_modes), because the runtime meets them there.
Left out on purpose: whatever runs all game long (base, bonus, skill shot, lane and ramp logic, the qualifying rules)
and the game's own plumbing: refusing one of those would break the game, not hold off a mode.

``hold_multiballs = no`` lets the "multiballs" through, ``allow_game_modes`` lets names of either list through.
mkspkmodes.title_cfg_text writes both lists into the staged title.cfg (held_game, held_modes, held_multiballs).
"""

#: the game's key (port["game"]) -> its lists, in the order the game's own files have them
HOLDS = {
    "bbq": {
        "multiballs": ("MainMultiball", "SideDishMultiball", "MeatComaMultiball", "FireworkFrenzy"),
        "modes": ("BbqModeBumpers", "BbqModeCustom", "BbqModeLanes", "BbqModeOrbits", "BbqModeRamps", "BbqModeSaucers",
                  "BbqModeShotSequence", "BbqModeStopNScore", "BbqModeTargets", "BbqWizardBarryFinal"),
    },
    # SecretMissions is only kept from starting: once open it goes on over balls beside everything else
    "houdini": {
        "multiballs": ("Seance", "TrunkMultiball", "StraitJacket"),
        "modes": ("BulletCatch", "CardKing", "Elephant", "Handcuff", "Metamorph", "MilkcanEscape", "Needles",
                  "WalkThroughWalls", "WaterTorture", "JailEscape", "JailEscapeWizard", "SecretMissions",
                  "SecretMissionWizard", "MasterMagician", "EscapeDeath", "ReturnFromBeyond", "MovieWizard",
                  "FilmBeyond", "FilmGrim", "FilmHaldane", "FilmMasterMystery", "FilmTerror"),
    },
    "alice_cooper": {
        "multiballs": ("FrankMode", "cryptMode", "ethylMode"),
        "modes": ("igorMode", "vampireMode", "wolfMode", "zombieMode", "pitcreatureMode", "aliceMode", "insectMode",
                  "bdbMode", "flyMode", "hurryupmmode", "SlingMode", "mysteryAwardMode"),
    },
    # RugMode and CarMode are the families: whichever of the rug or car modes is next.  Characters is the ball the
    # saucer adds for each character that is lit.
    "big_lebowski": {
        "multiballs": ("Multiball", "NihilistShowdown", "Characters"),
        "modes": ("Bowling", "CarMode", "RugMode", "DudeAbides", "Mystery"),
    },
    "rick_and_morty": {
        "multiballs": ("GromflomiteBattle", "MeeseeksMania"),
        "modes": ("AdventureBloodDome", "AdventureFart", "AdventureFlu", "AdventurePickleRick", "AdventurePinballRick",
                  "AdventurePirates", "AdventurePurge", "AdventureRoy", "AdventureScaryTerry", "AdventureSchwifty",
                  "AdventureTotalRickall", "AdventureWhirlyDirly", "AdventureSelector", "Mystery"),
    },
    # not TankBattles, NeutronBomb and MissileStrike: they run all game long beside everything else
    "galactic_tank_force": {
        "multiballs": ("AirStrikeMultiball", "CowABongo", "IceCreamSocial"),
        "modes": ("MissionBerries", "MissionFudge", "MissionIceCream", "MissionSprinkles", "MissionUdderMadness",
                  "MissionWalnuts", "Meltdown", "TankZulu", "Lab"),
    },
    "hot_wheels": {
        "multiballs": ("CarChaos", "LoopMultiball", "TrackMultiball", "LegendMultiball", "VictoryLapMultiball",
                       "Redline", "MultiballAddBall"),
        "modes": ("CobraBattle", "DravenBattle", "GorillaBattle", "Trex", "Triceratops", "MysteryAwards"),
    },
    "legends_of_valhalla": {
        "multiballs": ("VikingMultiball", "WarAtSea", "BloodRage"),
        "modes": ("Battle", "Raid", "Rampage", "WarOfTheClans", "EscapeTheKraken", "WarOnLand", "VictoryLaps",
                  "Ragnarok", "Valhalla"),
    },
    # not LastCall, ReEntry, TentSelector and SteinController: the end of a game, and the parts that pick a mode
    "oktoberfest": {
        "multiballs": ("BeerBarrelMultiball", "RollerCoasterMultiball", "SteinSlinging", "DuckDerby", "Juggling",
                       "FlipperMeister"),
        "modes": ("BumperCars", "CalorieComa", "Chugging", "DuckHunt", "FudFrenzy", "Looper", "RingToss",
                  "RockinExpress", "Rotor", "SkySlide", "SteinRace", "TapIt", "TargetShooting", "Uber",
                  "OktoberfestMystery"),
    },
    # Godot (godot/pad_hold.gd has the door each of these comes through).  The kitchen and Looney's Run Amuck and
    # Earthquake start where the ordinary modes do, so they are in "modes" though they put balls in play.
    "dune": {
        "multiballs": ("desert_power_multiball", "fedaykin_multiball"),
        "modes": ("harvester", "arrakeen", "sietch", "arrakis", "voice", "survive", "ride", "train", "fight", "awaken",
                  "rescue", "hunter", "arena", "pain_box_test"),
    },
    "winchester": {
        "multiballs": ("seance_multiball", "wheelbarrow_multiball", "13th_wizard"),
        "modes": ("venetian", "twin", "daisy", "eq_daisy", "seance", "basement", "hall", "sarah", "kitchen", "echoes",
                  "reckoning", "stair_madness", "13th_webs", "13th_halls", "13th_summons", "13th_virtuoso",
                  "13th_banished"),
    },
    # not shot_x: it is the pick of a shot for an orb the player has already collected
    "labyrinth": {
        "multiballs": ("friend_multiball", "tile_goblin_multiball", "wiseman_multiball", "tea_time", "fireys",
                       "goblin_city", "battle_jareth"),
        "modes": ("knockers", "bog", "cleaners", "four_guards", "oubliette", "peach", "friendzy"),
    },
    "legends_of_tera": {
        "multiballs": ("giant_rocket_mb", "rocket_skates_mb", "anvil_multiball", "tazmania", "tnt_add"),
        "modes": ("factory_mayhem", "toon_hyde", "toon_planetx", "toon_martians", "toon_modulator", "toon_aint",
                  "toon_opera", "toon_hood", "toon_transit", "toon_raising", "toon_fire", "toon_figaro", "toon_scared",
                  "toon_bull", "toon_barber", "toon_satan", "toon_baseball", "toon_punch", "toon_amuck",
                  "toon_earthquake"),
    },
    # pinHeck (pinheck/padheck.c): the game's one "a mode is running" mark, so all of them or none (WHOLE)
    "jetsons": {}, "dominos": {}, "rob_zombie": {},
    # Pinball Brothers: pbdoors.py has the door of each (skill shots, combos, songs, ball saves and eggs are base play)
    "abba": {
        "multiballs": ("disco_frenzy", "final_challenge_mb", "helicopter_mb", "stugan_mb", "super_trooper_mb",
                       "voyage_mb"),
        "modes": ("song_mode", "mc1", "mc2", "mc3", "mc4", "chance", "hurry_up_band_member"),
    },
    "alien": {
        "multiballs": ("all_out_war", "ambush", "hypersleep_mb", "newt", "sentry_mb"),
        "modes": ("mission", "rescue", "double_scoring", "mother"),
    },
    "predator": {
        "multiballs": ("camp_attack_mb", "choppa_mb", "fc_mb", "hunter_mb", "jb_mb", "jungle_mania_mb", "mc_mb",
                       "trophy_mb"),
        "modes": ("attack", "special_mission", "jungle_encounter", "ramp_frenzy", "mystery"),
    },
    "queen": {
        "multiballs": ("championmb", "encore", "hunter", "redmb", "roadie", "stage_set", "wembley"),
        "modes": ("frenzy", "super_pops", "super_spinner", "autograph_hunt", "instrument_jackpot", "magic"),
    },
    # Halloween's and Ultraman's night and first modes are the same places under names of their own
    "halloween_78": {
        "multiballs": ("houseMode", "hedgemode", "middleplayfieldmode", "captureball", "pumpkinMultiball", "wizardMode",
                       "TheNight"),
        "modes": ("stalkerMode", "incidentalSelect", "incidentalmode", "bloodStoreMode", "bloodMode",
                  "drivetheevilback", "firstkillMode"),
    },
    "ultraman": {
        "multiballs": ("houseMode", "hedgemode", "middleplayfieldmode", "captureball", "pumpkinMultiball", "wizardMode",
                       "UltraBrothers"),
        "modes": ("stalkerMode", "incidentalSelect", "incidentalmode", "bloodStoreMode", "bloodMode",
                  "drivetheevilback", "Neronga"),
    },
    "evil_dead": {
        "multiballs": ("Boomstick Multiball", "Cabin Multiball", "Cheryl Multiball", "Henrietta Multiball",
                       "Deadite Frenzy", "Double Deadites", "Destroy the Book", "Hail to the King",
                       "Hero from the Sky", "Kandarian Demon", "Midnight Madness"),
        "modes": ("Evil Awakens", "Hacked to Bits", "It Won't Let Us Leave", "Undying Love", "Chased By Evil",
                  "Hello Lover", "Give Me Back My Hand", "Evil Ash", "Sanity Laughing", "Mirror Mirror",
                  "Kitchen Fight", "Delta 88", "Video Mode"),
    },
    "texas_chainsaw": {
        "multiballs": ("hookLockMB", "dinnerMode", "kirkMode", "gasChaseMode", "sallyMode"),
        "modes": ("characterSelectMode", "cookMode", "familyMode", "franklinMode", "gasStationMode", "grandpaMode",
                  "graveMode", "hitchhikerMode", "jerryMode", "leatherfaceMode", "mystery", "pamMode", "storeMode",
                  "woodsChaseMode", "doorMode"),
    },
    "beetlejuice": {
        "multiballs": ("INFERNO ROOM", "IT'S SHOWTIME!", "SINGING IN THE STAIRWELL", "HEAD SHRINK", "DAY-O DINNER",
                       "NOW SERVING MULTIBALL", "GHOSTS IN SHEETS", "SANDWORM MULTIBALL", "HUNGRY HUNGRY SANDWORMS"),
        "modes": ("OTHO'S SEANCE", "AS SEEN ON TV", "CHARADES", "GRAVE DIG", "'TIL DEATH", "BEETLE SNAKE",
                  "MEDDLING REMODELING", "NoFeet", "FlySwat", "MYSTERY AWARD", "SHOOTING GALLERY", "SCARE THE DEETZ",
                  "GUT PUNCH", "WALK WITH RHYTHM", "SHARP SHOOTER"),
    },
    "scooby_doo": {
        "multiballs": ("CUTLER MULTIBALL", "GANGS ALL HERE", "MYSTERY MACHINE MULTIBALL", "SCOOBY SNACK MULTIBALL"),
        "modes": ("CHASING CHARLIE", "MINER", "CREEPER", "SPACE KOOK", "ZOMBIE", "CUTLER", "BLACK KNIGHT",
                  "WOULD HAVE GOTTEN AWAY", "WHERE ARE YOU", "VELMA", "FRED", "SHAGGY", "SCOOBY", "DAPHNE",
                  "MYSTERY AWARD", "TOPPER VIDEO", "SNOW GHOST", "REDBEARD HENCHMEN"),
    },
}
#: games that hold all of their modes and multiballs or none: their program names none of them
WHOLE = ("jetsons", "dominos", "rob_zombie")

#: the three settings (JJP's keys and words)
KEYS = ("game_modes", "hold_multiballs", "allow_game_modes")
POLICIES = ("hold", "end", "ignore")

#: why a title of an engine (or one title) is not in HOLDS
WHY_ENGINE = {}
WHY_GAME = {
    # PAD-2516: its song modes are how it plays a ball (mkbofmodes.PLACE_SONG_WHY)
    "bonjovi": "every ball is played inside one of its songs, so its own modes have to run",
}
WHY = "this version of the app does not know where its game starts its own modes"


def key(name):
    """A game mode's name, however its case and spaces were written."""
    return "_".join((name or "").lower().split())


def table(port):
    """{"multiballs": (...), "modes": (...)} of *port*'s game, or None when its runtime cannot hold them off."""
    return HOLDS.get((port or {}).get("game") or "")


def offered(port):
    return table(port) is not None


def not_here(port):
    """The settings of :data:`KEYS` that *port*'s game has not."""
    if not offered(port):
        return KEYS
    return KEYS[1:] if port["game"] in WHOLE else ()


def why_not(port, k="game_modes"):
    """Why *port*'s game cannot do *k*, or None when it can."""
    if k not in not_here(port):
        return None
    if offered(port):
        return "its program does not tell its modes and multiballs apart, so game_modes holds off all of them"
    p = port or {}
    return WHY_GAME.get(p.get("game")) or WHY_ENGINE.get(p.get("engine")) or WHY


def names(port):
    """Every name of the title, multiballs first."""
    t = table(port) or {}
    return tuple(t.get("multiballs", ())) + tuple(t.get("modes", ()))


def split(value, port):
    """allow_game_modes as names.  A comma goes between names that have spaces in them; plain names may have
    either, as on JJP."""
    v = value or ""
    if "," in v or any(" " in n for n in names(port)):
        parts = [" ".join(p.split()) for p in v.split(",")]
    else:
        parts = v.split()
    return [p for p in parts if p]


def problem(kind, value, port):
    """What is wrong with a game_modes (kind "hold_policy") or allow_game_modes ("held_names") value, or None."""
    v = (value or "").strip()
    title = (port or {}).get("title", "this game")
    if kind == "hold_policy":
        if v.lower() == "pause":
            return ("must be hold, end or ignore on %s: pause freezes a running game mode, and only Jersey Jack "
                    "games have a way to do that" % title)
        return None if v.lower() in POLICIES else "must be hold, end or ignore"
    got = split(v, port)
    if not got:
        return "must name the game's modes to let through"
    if port is None or not offered(port):
        return None
    known = set(key(n) for n in names(port))
    bad = [n for n in got if key(n) not in known]
    if bad:
        return "not a mode %s holds off: %s%s" % (
            title, ", ".join(bad), " (put a comma between two names)" if any(" " in n for n in names(port)) else "")
    return None


def cfg_lines(port):
    """The staged title.cfg's lines: the names, with commas between."""
    t = table(port)
    if not t:                                       # none, or all by the game's own mark (WHOLE)
        return []
    return ["held_game = %s" % port["game"],
            "held_modes = %s" % ", ".join(t.get("modes", ())),
            "held_multiballs = %s" % ", ".join(t.get("multiballs", ()))]
