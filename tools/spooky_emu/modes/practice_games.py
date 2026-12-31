"""The game's own modes the practice menu offers on the Spooky, BoF, American Pinball and Dutch Pinball titles (PAD-2747).

Each title: ``(id, NAME)`` in the order the menu lists them.  The build writes them into the staged title.cfg as
``practice_game = <id> | <NAME>`` lines (mkspkmodes.py title_cfg_text), and the runtime has a starter for each id:
``proc/padown_proc.py``, ``godot/pad_own.gd`` and ``unity/own_*.cs``.  Every one of them was started and seen to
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
        ("master_magician", "MASTER MAGICIAN")),        # it brings its own second half, the last secret missions, along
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
    # ------------------------------------------------------------------ Spooky, Unity
    "halloween_78": (
        ("incidental0", "DEATH IN THE DRIVER'S SEAT"), ("incidental1", "BOB AND LYNDA'S DEMISE"),
        ("incidental2", "COUNTING BODIES"), ("incidental3", "ESCAPE THE KITCHEN"), ("incidental4", "LET ME IN"),
        ("incidental5", "LAURIE SLASHES BACK"), ("stalker", "STALKER"), ("firstkill", "FIRST KILL"),
        ("house", "HOUSE MULTIBALL"), ("hedge", "HEDGE MULTIBALL"), ("sanitarium", "SANITARIUM MULTIBALL"),
        ("tombstone", "TOMBSTONE MULTIBALL"), ("pumpkin", "JACK O'LANTERN MULTIBALL"), ("wizard", "BOOGEYMAN"),
        ("thenight", "THE NIGHT HE CAME HOME")),
    "ultraman": (
        ("incidental0", "RAGON"), ("incidental1", "GOMORA"), ("incidental2", "RED KING"), ("incidental3", "ALIEN ZARAB"),
        ("incidental4", "ALIEN ZUMBOLAR"), ("incidental5", "ALIEN PESTAR"), ("stalker", "DADA"),
        ("firstkill", "NERONGA"), ("house", "JIRAHS MULTIBALL"), ("hedge", "BALTAN MULTIBALL"),
        ("sanitarium", "BEMULAR MULTIBALL"), ("tombstone", "SCIENCE PATROL MULTIBALL"), ("pumpkin", "PIGMON MULTIBALL"),
        ("wizard", "ZETTON"), ("thenight", "ULTRA BROTHERS")),
    "texas_chainsaw": (
        ("subA_grave", "GRAVE ROBBING"), ("subB_hitch", "HITCHHIKER"), ("subC_woods", "WOODS CHASE"),
        ("subD_leatherface", "LEATHERFACE"), ("subE_cook", "THE COOK"), ("subF_family", "THE FAMILY"),
        ("subI_dinner", "DINNER"), ("subJ_dummydoor", "DOOR FRENZY"), ("subS_kirk", "KIRK"), ("subT_pam", "PAM"),
        ("subU_jerry", "JERRY SEARCH"), ("subV_franklin", "FRANKLIN"), ("subY_sally", "SALLY'S ESCAPE"),
        ("gasStation", "GAS STATION"), ("gasChase", "NIGHT CHASE"), ("grandpa", "GRANDPA")),
    # not here: 46 and 58, two of Juno's cases the game holds but never offers; starting one crashes the game
    "beetlejuice": (
        ("mode35", "AS SEEN ON TV"), ("mode29", "OTHO'S SEANCE"), ("mode37", "CHARADES"), ("mode38", "GRAVE DIG"),
        ("mode39", "SINGING IN THE STAIRWELL"), ("mode40", "'TIL DEATH"), ("mode41", "HEAD SHRINK"),
        ("mode42", "BEETLE SNAKE"), ("mode43", "DAY-O DINNER"), ("mode32", "INFERNO ROOM"),
        ("mode36", "IT'S SHOWTIME"), ("mode56", "NOW SERVING MULTIBALL"), ("mode68", "GHOSTS IN SHEETS"),
        ("mode72", "SANDWORM MULTIBALL"), ("mode73", "HUNGRY HUNGRY SANDWORMS"),
        ("mode67", "SCARE THE DEETZ"), ("mode45", "NO FEET"), ("mode69", "GUT PUNCH"), ("mode70", "WALK WITH RHYTHM"),
        ("mode71", "SHARP SHOOTER"), ("mode59", "CHARRED CHARLIE"),
        ("mode60", "SID SLITHER"), ("mode61", "HARRY THE HUNTER"), ("mode62", "REVEREND RIGHTEOUS"),
        ("mode63", "FINN SNACKERS"), ("mode64", "STITCHY STEVE")),
    "evil_dead": (
        ("evilAwakens", "EVIL AWAKENS"), ("hackedToBits", "HACKED TO BITS"), ("wontLetLeave", "IT WON'T LET US LEAVE"),
        ("undyingLove", "UNDYING LOVE"), ("chasedByEvil", "CHASED BY EVIL"), ("helloLover", "HELLO LOVER"),
        ("giveBackHand", "GIVE ME BACK MY HAND"), ("evilAsh", "EVIL ASH"), ("destroyBook", "DESTROY THE BOOK"),
        ("heroFromSky", "HERO FROM THE SKY"), ("kandarianDemon", "KANDARIAN DEMON"), ("hailToTheKing", "HAIL TO THE KING"),
        ("sanity", "SANITY LAUGHING"), ("mirror", "MIRROR MIRROR"), ("henrietta", "HENRIETTA MULTIBALL"),
        ("cheryl", "CHERYL MULTIBALL"), ("kitchen", "KITCHEN FIGHT"), ("delta88", "DELTA 88"),
        ("midnight", "MIDNIGHT MADNESS"), ("cabin", "CABIN MULTIBALL"), ("boomstick", "BOOMSTICK MULTIBALL"),
        ("frenzy", "DEADITE FRENZY"), ("double", "DOUBLE DEADITES")),
    "scooby_doo": (
        ("case24", "CHASING CHARLIE"), ("case26", "MINER"), ("case27", "CREEPER"), ("case28", "SPACE KOOK"),
        ("case29", "ZOMBIE"), ("case30", "CUTLER"), ("case31", "BLACK KNIGHT"), ("case52", "VELMA"), ("case53", "FRED"),
        ("case54", "SHAGGY"), ("case55", "SCOOBY"), ("case56", "DAPHNE"), ("case66", "GANG'S ALL HERE"),
        ("case67", "WHERE ARE YOU"), ("case65", "WOULD HAVE GOTTEN AWAY"), ("case69", "SNOW GHOST"),
        ("case16", "CUTLER MULTIBALL"), ("case61", "REDBEARD HENCHMEN")),
}

#: ids that only some versions of a title have: {title: {id: (versions)}}
ONLY = {"legends_of_tera": {"toon_earthquake": ("2025.10.08",), "factory_mayhem": ("2025.10.08",)}}


def of(port):
    """``[(id, NAME)]`` the practice menu of title *port* offers of the game itself; [] when it has none."""
    port = port or {}
    only = ONLY.get(port.get("game"), {})
    return [(i, n) for i, n in GAMES.get(port.get("game"), ())
            if i not in only or port.get("version") in only[i]]


def cfg_lines(port):
    """The staged title.cfg's lines."""
    return ["practice_game = %s | %s" % x for x in of(port)]
