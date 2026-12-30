"""The modes of its own each Stern Spike 1 game can be asked to play in Practice mode (PAD-2745).

``GAMES[game]`` is a list of ``(name, how)``.  ``how`` is one of

* ``("mode", object)`` / ``("multiball", object)``: a mode object of the game's (Game of Thrones, Ghostbusters);
  ``CALLS`` says where its start, its "running or grace" and its "is it lit" sit in the object's table of calls;
* ``(start, running[, may])``: plain functions of the game's (KISS, WWE). ``may`` is the check at the top of ``start``.

Every name is one of the game program's own symbols. :func:`rows` leaves out a mode whose names a program lacks, so a
different version is given what it has and nothing is guessed. The rows go into the port (``ports/*.json`` "practice"),
and :func:`table_c` writes them for s1_practice.h.

Whoa Nellie, Can Crusher and Primus score like the old reel games and have no modes to start: practice there holds the
person's own custom modes. Transformers The Pin has no display to pick a mode on.
"""

#: game -> kind -> (start, running or grace, is it lit), bytes into the object's table of calls (0: it has none). A mode
#: whose own class keeps the last elsewhere says so in its line of GAMES (Battle for the Wall).
CALLS = {
    "GOT_LE": {"mode": (104, 40, 44), "multiball": (12, 24, 0)},
    "ghostbusters_le": {"mode": (20, 48, 52), "multiball": (28, 40, 0)},
}


def _kiss_song(name):
    return "_Z%dmode_%s_startbb" % (len(name) + 11, name), "_Z%dmode_%s_is_active_or_gracev" % (len(name) + 24, name)


def _plain(name):
    return "_Z%d%sv" % (len(name), name)


GAMES = {
    "GOT_LE": [
        ("House Stark", ("mode", "stark")), ("House Lannister", ("mode", "lannister")),
        ("House Baratheon", ("mode", "baratheon")), ("House Greyjoy", ("mode", "greyjoy")),
        ("House Tyrell", ("mode", "tyrell")), ("House Martell", ("mode", "martell")),
        ("House Targaryen", ("mode", "targaryen")), ("Winter Is Coming", ("mode", "winter")),
        ("Blackwater", ("multiball", "blackwater")), ("Battle for the Wall", ("multiball", "wall", 72)),
        ("Castle Multiball", ("multiball", "castle_mball")), ("Hand of the King", ("multiball", "hand")),
        ("Winter Has Come", ("multiball", "winter_mball")), ("Iron Throne", ("multiball", "iron_throne")),
        ("Midnight Madness", ("multiball", "madness")),
    ],
    "ghostbusters_le": [
        ("Spooked Librarian", ("mode", "spooked_librarian")), ("Back Off Man", ("mode", "back_off_man")),
        ("We Got One", ("mode", "we_got_one")), ("He Slimed Me", ("mode", "he_slimed_me")),
        ("The Ballroom", ("mode", "the_ballroom")), ("Who Brought the Dog", ("mode", "who_brought")),
        ("Spook Central", ("mode", "spook_central")), ("Gozer the Gozerian", ("mode", "gozer_gozerian")),
        ("Stay Puft", ("mode", "stay_puft")), ("PKE Frenzy", ("mode", "pke_frenzy")),
        ("Storage Facility", ("multiball", "storage_facility")), ("Mass Hysteria", ("multiball", "mass_hysteria")),
        ("We Came We Saw", ("multiball", "we_came_we_saw")),
        ("We Are Ready to Believe You", ("multiball", "we_are_ready_to")),
        ("We Are Ready 2", ("multiball", "we_are_ready_2")),
        ("Are You a God", ("multiball", "are_you_a_god")), ("Midnight Madness", ("multiball", "madness")),
    ],
    "KISS_LE": [
        ("Detroit Rock City", _kiss_song("detroit_rc")), ("Deuce", _kiss_song("deuce")),
        ("Black Diamond", _kiss_song("diamond")), ("Hotter Than Hell", _kiss_song("hotter_hell")),
        ("Lick It Up", _kiss_song("lick_up")), ("Love It Loud", _kiss_song("love_loud")),
        ("Rock and Roll All Nite", _kiss_song("rnr_all_nite")), ("Shout It Out Loud", _kiss_song("shout_it")),
        ("Demon Multiball", (_plain("demon_multiball_start_multiball"),
                             _plain("demon_multiball_is_multiball_active_or_grace"))),
        ("Love Gun Multiball", (_plain("love_gun_multiball_start_multiball_if_necessary"),
                                _plain("love_gun_multiball_is_multiball_active_or_grace"),
                                _plain("love_gun_multiball_ok_for_start"))),
        ("Grid Multiball", (_plain("grid_multiball_start_if_lit"), _plain("grid_multiball_is_active_or_grace"),
                            _plain("grid_multiball_is_lit_for_start"))),
        ("Mini Wizard Mode", (_plain("mini_wizard_mode_multiball_start_mini_wizard_mode_multiball_if_necessary"),
                              _plain("mini_wizard_mode_multiball_is_multiball_active_or_grace"),
                              _plain("mini_wizard_mode_multiball_ok_for_start"))),
        ("Wizard Mode", (_plain("wizard_mode_multiball_start_multiball_if_necessary"),
                         _plain("wizard_mode_multiball_is_active_or_grace"),
                         _plain("wizard_mode_multiball_ok_for_start"))),
        ("Double Scoring", (_plain("double_scoring_start_double_scoring"),
                            _plain("double_scoring_is_active_or_grace"))),
        ("Super Scoring", (_plain("super_scoring_start_mode"), _plain("super_scoring_is_active_or_grace"))),
    ],
    "WWE_LE": [
        ("Wrestling Match", (_plain("wrestling_match_start"), _plain("wrestling_match_is_active_or_grace"))),
        ("Referee Multiball", (_plain("referee_multiball_start"), _plain("referee_multiball_is_active_or_grace"))),
        ("Tag Team Multiball", (_plain("tag_team_multiball_start_multiball_if_necessary"),
                                _plain("tag_team_multiball_is_multiball_active_or_grace"),
                                _plain("tag_team_multiball_ok_for_start"))),
        ("Royal Rumble", (_plain("royal_rumble_start_multiball_if_necessary"),
                          _plain("royal_rumble_multiball_is_active_or_grace"),
                          _plain("royal_rumble_multiball_ok_for_start"))),
        ("Tag Team Champion", (
            _plain("tag_team_champion_multiball_start_tag_team_champion_multiball_if_necessary"),
            _plain("tag_team_champion_multiball_is_multiball_active_or_grace"),
            _plain("tag_team_champion_multiball_ok_for_multiball_start"))),
        ("World Heavyweight Champion", (
            _plain("world_heavyweight_champion_start_world_heavyweight_champion_if_necessary"),
            _plain("world_heavyweight_champion_is_active_or_grace"),
            _plain("world_heavyweight_champion_ok_for_start"))),
    ],
}


def rows(game, symbols):
    """The port's "practice" list for *game*, of a program whose symbol names are *symbols*."""
    out = []
    for name, how in GAMES.get(game, ()):
        if how[0] in ("mode", "multiball"):
            start, running, lit = CALLS[game][how[0]]
            if how[1] in symbols:
                out.append({"name": name, "object": how[1], "start": start, "running": running, "lit": how[2] if len(how) > 2 else lit})
        elif all(s in symbols for s in how):
            out.append(dict(zip(("name", "go", "run", "may"), (name,) + tuple(how))))
    return out


def table_c(port):
    """The C text s1_practice.h reads: the modes, and the checks at the top of their starts. A ``S1P_GATE`` line is a
    call for the build to turn (plugins/stern/spike1_video_modes.py practice_gates)."""
    decl, table, gates, lines = [], [], [], []
    for i, r in enumerate(port.get("practice") or ()):
        name = '"%s"' % r["name"].upper()
        if r.get("object"):
            decl.append('extern unsigned s1p_obj_%d[] __asm__("%s");' % (i, r["object"]))
            table.append("    {%s, s1p_obj_%d, %d, %d, %d, 0, 0}," % (name, i, r["start"], r["running"], r["lit"]))
            continue
        decl.append('extern void s1p_go_%d(int, int) __asm__("%s");' % (i, r["go"]))
        decl.append('extern int s1p_run_%d(void) __asm__("%s");' % (i, r["run"]))
        table.append("    {%s, 0, 0, 0, 0, s1p_go_%d, s1p_run_%d}," % (name, i, i))
        if r.get("may"):
            decl.append('extern int s1p_may_%d(void) __asm__("%s");' % (i, r["may"]))
            gates.append("int pad_may_%d(void) { return s1p_may(s1p_may_%d); }" % (i, i))
            lines.append("/* S1P_GATE %s:%s=pad_may_%d */" % (r["go"], r["may"], i))
    return "\n".join(
        ["/* the game's own modes practice can start (PAD-2745) */", "#define S1_PRACTICE 1",
         "#define S1P_COUNT %d" % len(table)] + decl +
        ["static const struct s1p_mode S1P_MODES[] = {"] + (table or ["    {0}"]) + ["};",
         "#define S1P_GATES " + " ".join(gates)] + lines) + "\n"
