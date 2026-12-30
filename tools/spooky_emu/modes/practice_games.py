"""The game's own modes the practice menu offers on the Spooky, BoF, American Pinball and Dutch Pinball titles (PAD-2747).

Each title: ``(id, NAME)`` in the order the menu lists them.  The build writes them into the staged title.cfg as
``practice_game = <id> | <NAME>`` lines (mkspkmodes.py title_cfg_text), and the runtime has a starter for each id:
``proc/padown_proc.py``, ``godot/pad_own.gd`` and ``unity/glue_*.cs`` PadOwn.  Every one of them was started and seen to
end on the emulator (scripts/proof_pad2747.sh).  A name is upper case, at most 31 characters, with no ``#`` or ``|``.

Left out on purpose: awards, skill shots and phases of another mode; what the game itself never starts; and a mode
that needs balls really sitting in a lock."""

GAMES = {
    # ------------------------------------------------------------------ Spooky, P-ROC
    "alice_cooper": (
        ("ethyl", "ETHYL MODE"), ("igor", "IGOR MODE"), ("vampire", "VAMPIRE MODE"), ("wolf", "WOLF MODE"),
        ("zombie", "ZOMBIE MODE"), ("alice", "ALICE MODE"), ("pitcreature", "PIT CREATURE MODE"),
        ("insect", "INSECT MODE"), ("frank", "FRANK MODE"), ("crypt", "CRYPT MULTIBALL"),
        ("bdb", "BILLION DOLLAR BABY")),
    "rick_and_morty": (
        ("blood_dome", "THE BLOOD DOME"), ("moonmen", "GOODBYE MOONMEN"), ("potion", "RICK POTION NO.9"),
        ("pickle", "PICKLE RICK"), ("pirates", "PIRATES OF THE PANCREAS"), ("purging", "LOOK WHO'S PURGING NOW"),
        ("roy", "ROY: A LIFE WELL LIVED"), ("terry", "SCARY TERRY"), ("schwifty", "GET SCHWIFTY"),
        ("rickall", "TOTAL RICKALL"), ("whirly", "WHIRLY DIRLY"), ("gromflomite", "GROMFLOMITE BATTLE"),
        ("meeseeks", "MEESEEKS MANIA")),
    # ------------------------------------------------------------------ Dutch Pinball
    "big_lebowski": (
        ("rug1", "WHERE'S THE MONEY?"), ("rug2", "RANSOM NOTE"), ("rug3", "FEMALE FORM"), ("rug4", "THE RINGER"),
        ("rug5", "SEE WHAT HAPPENS!"), ("rug6", "GOOD NIGHT, SWEET PRINCE"), ("car1", "KILL THE DUDE'S CAR"),
        ("car2", "CAR CHASE"), ("car3", "CAR IMPOUND"), ("donny", "DONNY"), ("dude", "THE DUDE"), ("maude", "MAUDE"),
        ("jesus", "JESUS"), ("walter", "WALTER"), ("multiball", "MULTIBALL"), ("nihilists", "NIHILIST SHOWDOWN"),
        ("bowling", "BOWLING"), ("abides", "THE DUDE ABIDES")),
    # ------------------------------------------------------------------ American Pinball
    "galactic_tank_force": (
        ("udder", "MISSION UDDER MADNESS"), ("walnuts", "MISSION WALNUTS"), ("berries", "MISSION BERRIES"),
        ("fudge", "MISSION FUDGE"), ("sprinkles", "MISSION SPRINKLES"), ("ice_cream", "MISSION ICE CREAM"),
        ("cowabongo", "COW-A-BONGO"), ("meltdown", "MELTDOWN"), ("air_strike", "AIR STRIKE MULTIBALL"),
        ("zulu", "TANK ZULU")),
    "bbq": (
        ("ignition", "IGNITION!"), ("rally", "RALLY RAMPS"), ("cruise", "CRUISE NIGHT"), ("bike", "BIKE NIGHT"),
        ("custom", "CUSTOM UPGRADES"), ("hot_sauce", "HOT SAUCE STATION"), ("drag", "DRAG RACE"),
        ("lift_off", "LIFT OFF!"), ("delivery", "SPEEDY DELIVERY"), ("pitmaster", "PITMASTER MULTIBALL"),
        ("side_dish", "SIDE DISH MULTIBALL"), ("firework", "FIREWORK FRENZY"), ("meat_coma", "MEAT COMA MULTIBALL"),
        ("final", "BARRY O'S FINAL")),
    "hot_wheels": (
        ("triceratops", "TRICERATOPS"), ("cobra", "COBRA"), ("trex", "T-REX"), ("gorilla", "GORILLA"),
        ("draven", "DRAVEN"), ("car_chaos", "CAR CHAOS"), ("victory_lap", "VICTORY LAP MULTIBALL"),
        ("loop_crash", "LOOP CRASH MULTIBALL"), ("track", "TRACK MULTIBALL"), ("legend", "LEGEND MULTIBALL"),
        ("redline", "REDLINE MULTIBALL")),
    "houdini": (
        ("needles", "INDIAN NEEDLE TRICK"), ("elephant", "VANISHING ELEPHANT"), ("straitjacket", "STRAITJACKET ESCAPE"),
        ("bullet", "BULLET CATCH"), ("water_torture", "WATER TORTURE"), ("walls", "WALK THROUGH WALLS"),
        ("milkcan", "MILKCAN ESCAPE"), ("handcuff", "HANDCUFF KING"), ("cardking", "CARD KING"),
        ("metamorph", "METAMORPHOSIS"), ("seance", "SEANCE MULTIBALL"), ("trunk", "TRUNK MULTIBALL"),
        ("jail", "JAIL ESCAPE"), ("jail_wizard", "JAIL ESCAPE WIZARD"), ("grim", "THE GRIM GAME"),
        ("beyond", "THE MAN FROM BEYOND"), ("terror", "TERROR ISLAND"), ("haldane", "HALDANE OF THE SECRET SERVICE"),
        ("master", "THE MASTER MYSTERY"), ("movie_wizard", "MOVIE WIZARD"), ("secret", "SECRET MISSION"),
        ("secret_wizard", "SECRET MISSION WIZARD"), ("master_magician", "MASTER MAGICIAN")),
    "legends_of_valhalla": (
        ("banshee", "BANSHEE"), ("draugar", "DRAUGAR"), ("deargdue", "DEARGDUE"), ("fossegrimen", "FOSSEGRIMEN"),
        ("leanansidhe", "LEANAN SIDHE"), ("jormungandr", "JORMUNGANDR"), ("dullahan", "DULLAHAN"),
        ("kraken", "KRAKEN"), ("grendel", "GRENDEL"), ("hel", "HEL"), ("fenrir", "FENRIR"), ("gwyllgi", "GWYLLGI"),
        ("thor", "THOR"), ("tyr", "TYR"), ("loki", "LOKI"), ("balder", "BALDER"), ("raid", "VIKING RAID"),
        ("valhalla", "VALHALLA"), ("ragnarok", "RAGNAROK"), ("rage", "RAGE"), ("war_on_land", "WAR ON LAND"),
        ("war_at_sea", "WAR AT SEA"), ("viking", "VIKING MULTIBALL"), ("clans", "WAR OF THE CLANS"),
        ("escape_kraken", "ESCAPE THE KRAKEN"), ("rampage", "RAMPAGE"), ("victory", "VICTORY LAPS")),
    "oktoberfest": (
        ("bumper_cars", "BUMPER CARS"), ("chugging", "CHUGGING"), ("duck_hunt", "DUCK HUNT"),
        ("fud_frenzy", "FUD FRENZY"), ("ring_toss", "RING TOSS"), ("rockin", "ROCKIN EXPRESS"), ("rotor", "ROTOR"),
        ("sky_slide", "SKY SLIDE"), ("stein_race", "STEIN RACE"), ("tap_it", "TAP IT"),
        ("target_shooting", "TARGET SHOOTING"), ("juggling", "JUGGLING"), ("looper", "LOOPER"),
        ("flipper_meister", "FLIPPER MEISTER"), ("duck_derby", "DUCK DERBY"), ("stein_slinging", "STEIN SLINGING"),
        ("corkscrew", "CORKSCREW MULTIBALL"), ("uber", "UBER"), ("calorie_coma", "CALORIE COMA")),
    # ---- Godot (godot/pad_own.gd): an id is the game's own name for the mode
    "labyrinth": (
        ("knockers", "THE KNOCKERS"), ("four_guards", "THE FOUR GUARDS"), ("fireys", "THE FIREYS"), ("cleaners", "THE CLEANERS"),
        ("oubliette", "THE OUBLIETTE"), ("bog", "THE BOG OF ETERNAL STENCH"), ("peach", "POISONED PEACH"),
        ("goblin_city", "GOBLIN CITY"), ("battle_jareth", "BATTLE JARETH"), ("wiseman_multiball", "WISEMAN MULTIBALL"),
        ("friend_multiball", "FRIEND MULTIBALL"), ("tile_goblin_multiball", "BRICK KEEPER MULTIBALL"), ("tea_time", "TEA TIME"),
        ("friendzy", "FRIENDZY")),
    "dune": (
        ("arrakeen", "BATTLE OF ARRAKEEN"), ("sietch", "FALL OF SIETCH TABR"), ("arrakis", "LIBERATE ARRAKIS"),
        ("voice", "VOICE FROM THE OUTER WORLD"), ("train", "TRAIN"), ("survive", "SURVIVE"), ("ride", "RIDE"),
        ("rescue", "RESCUE"), ("fight", "FIGHT"), ("awaken", "AWAKEN"), ("harvester", "HARVESTER BATTLE"),
        ("desert_power_multiball", "DESERT POWER MULTIBALL"), ("fedaykin_multiball", "FEDAYKIN MULTIBALL"),
        ("arena", "ARENA FIGHT"), ("hunter", "HUNTER SEEKER"), ("sand_walk", "SANDWALK")),
    "winchester": (
        ("venetian", "FLICKER AND FLAME"), ("kitchen", "THE HUNGERING FLAME"), ("seance", "THE THIRTEENTH TOLL"),
        ("twin", "THE MIRROR BANQUET"), ("basement", "WHISPERS IN THE DARK"), ("daisy", "LULLABY OF THE HOLLOW EYES"),
        ("13th_webs", "SPIDER WEB FRENZY"), ("13th_halls", "NEVERENDING HALLS"), ("13th_summons", "SUMMON THE MORTALS"),
        ("13th_virtuoso", "VIRTUOSO"), ("13th_banished", "BANISHED"), ("13th_wizard", "THE 13TH WIZARD"),
        ("wheelbarrow_multiball", "WHEELBARROW MULTIBALL"), ("seance_multiball", "SEANCE MULTIBALL"),
        ("echoes", "ECHOES OF THE PAST"), ("reckoning", "SPIRIT RECKONING"), ("stair_madness", "STAIR MADNESS")),
    "bonjovi": (
        ("song_runaway", "RUNAWAY"), ("song_give", "YOU GIVE LOVE A BAD NAME"), ("song_life", "IT'S MY LIFE"),
        ("song_nice", "HAVE A NICE DAY"), ("song_medicine", "BAD MEDICINE"), ("song_baby", "BORN TO BE MY BABY"),
        ("song_faith", "KEEP THE FAITH"), ("song_wanted", "WANTED DEAD OR ALIVE"), ("song_prayer", "LIVIN' ON A PRAYER"),
        ("love_ramps", "LOVE RAMPS"), ("love_spinner", "LOVE SPINNER"), ("love_orbits", "LOVE ORBITS"),
        ("love_targets", "LOVE TARGETS"), ("love_frenzy", "LOVE FRENZY"), ("beach_ball", "BEACH BALL"),
        ("the_wave", "THE WAVE"), ("kiss", "KISS CAM"), ("excuse_me", "EXCUSE ME")),
    "legends_of_tera": (                                                # Looney Tunes
        ("toon_punch", "RABBIT PUNCH"), ("toon_earthquake", "EARTHQUAKE PILLS"), ("toon_aint", "AIN'T SHE TWEET"),
        ("toon_opera", "WHAT'S OPERA, DOC?"), ("toon_hood", "ROBIN HOOD DUCK"), ("toon_transit", "RABBIT TRANSIT"),
        ("toon_raising", "HAIR RAISING HARE"), ("toon_fire", "RABBIT FIRE"), ("toon_hyde", "HYDE & GO TWEET"),
        ("toon_figaro", "LONG HAIRED HARE"), ("toon_scared", "SCAREDY CAT"), ("toon_bull", "BULLY FOR BUGS"),
        ("toon_barber", "RABBIT OF SEVILLE"), ("toon_satan", "SATANS WAITIN'"), ("toon_baseball", "BASEBALL BUGS"),
        ("toon_amuck", "DUCK AMUCK"), ("toon_planetx", "PLANET X"), ("toon_martians", "INSTANT MARTIANS"),
        ("toon_modulator", "SPACE MODULATOR"), ("anvil_multiball", "ANVIL MULTIBALL"), ("tnt_add", "TNT ADD-A-BALL"),
        ("giant_rocket_mb", "GIANT ROCKET MULTIBALL"), ("rocket_skates_mb", "ROCKET SKATES MULTIBALL"),
        ("tazmania", "TAZMANIA"), ("factory_mayhem", "FACTORY MAYHEM")),
}

#: ids that only some versions of a title have: {title: {id: (versions)}}
ONLY = {}


def of(port):
    """``[(id, NAME)]`` the practice menu of title *port* offers of the game itself; [] when it has none."""
    port = port or {}
    only = ONLY.get(port.get("game"), {})
    return [(i, n) for i, n in GAMES.get(port.get("game"), ())
            if i not in only or port.get("version") in only[i]]


def cfg_lines(port):
    """The staged title.cfg's lines."""
    return ["practice_game = %s | %s" % x for x in of(port)]
