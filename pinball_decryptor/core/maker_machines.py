"""What PAD knows of each maker's machine once it is reached over remote access (PAD-2157).

David (2026-12-14): "we should strive for parity for all of the major manufacturers and architectures".  Remote
access began on Stern (Spike 2, Spike 3) and came to Jersey Jack Pinball (PAD-1587); every part of it that runs ON
the machine (Send's hold of the game, Machine care's status, logs and settings backup, a restart) needs a few facts
that differ by maker: how to tell the machine is one of theirs, which program is the game and which loop restarts
it, what the game is called, and where it keeps its settings.  They are said once here, for every maker.

Stern needs no entry: it is what a machine is when it is none of these.

Where each maker stands (the reasons for the ones that cannot take remote access are in :data:`CANNOT`):

- ``jjp``: PAD-1587, an install ISO (docs/validation/2026-11-25-pad-1587-jjp-remote-access.md).
- ``pb``: Pinball Brothers' Alien, Queen and ABBA, through the machine's own game update (core/ssh_pb.py,
  docs/validation/2026-12-16-pad-2157-pb-remote-access.md).  Such a machine can't announce itself by name
  (network_apply.announce_to_machine says ``'none'``): its Buildroot system has neither avahi nor python3 for the
  start script's answerer.  The app's network scan still finds it, by logging in with this computer's key.
- ``bof``: Barrels of Fun's Labyrinth, Dune and Winchester, through the machine's own game update (core/ssh_bof.py,
  docs/validation/2026-12-16-pad-2157-bof-remote-access.md).  Its game's loop is the console login's profile, not
  a process a Send can freeze, so a Send holds the game with a file the profile waits on (:data:`HOLD`), and
  makes the read-only system disk writable while it changes files (:data:`READ_ONLY`).
- ``spooky``: Spooky Pinball's Linux titles (Scooby-Doo, Beetlejuice, Evil Dead, Texas Chainsaw Massacre,
  Halloween, Ultraman, Legends of Tera), through the machine's own game update (core/ssh_spooky.py,
  docs/validation/2026-12-16-pad-2157-spooky-remote-access.md).  The game is the program the console login's
  window manager starts; the update's launcher in its place starts the server and holds the game like Barrels of
  Fun's profile does.  On the P-ROC titles (Alice Cooper, Rick and Morty) a start-up service the update installs
  starts the server and holds the game by stopping the console login (:data:`VARIANTS`;
  docs/validation/2026-12-16-pad-2157-spooky-proc-remote-access.md).
- ``ap``: American Pinball's games, through the machine's own game update (core/ssh_ap.py,
  docs/validation/2026-12-17-pad-2157-ap-remote-access.md).  The update's updater runs nothing of the update's, so
  PAD's start line in the game's launcher runs its installer as root at each game start; it notes the game's
  folder on the machine, which a Send reads (each title has its own).  Then the machine works as Spooky's P-ROC
  titles do: a start-up service starts the server and holds the game by stopping the console login.
- ``dp``: Dutch Pinball's The Big Lebowski, through the machine's own game update (core/ssh_dp.py,
  docs/validation/2026-12-17-pad-2157-dp-remote-access.md).  Nothing an update brings runs as root, so PAD logs in
  as the console user dp with the machine's own server, and keeps its system folders in dp's (:data:`USER_PATHS`).
  The version's program is a wrapper that puts PAD's keys in, runs the game and holds it for a Send.  Under the
  multi-boot menu (tools/dp_emu/mkdpmulti.py) the running version is the menu, so the gate keeps PAD out there.
  Alice's Adventures in Wonderland can't take it (:data:`CANNOT`).
- ``cgc``: PAD-2383, Chicago Gaming's Medieval Madness, Attack from Mars, Monster Bash, Cactus Canyon and Pulp
  Fiction, on the installer the app's Write builds (core/ssh_cgc.py,
  docs/validation/2026-12-24-pad-2383-cgc-remote-access.md).  The games never use their network socket and nothing
  starts a game again when it ends, so PAD's start-up script does both.  Cactus Canyon 1.1.7 can't take it
  (:data:`CANNOT`).
"""

#: The shell test that is true on a machine of the maker (run over the connection, any shell: busybox ash too)
#: and the line that prints its game's name.  The game is named as the maker's own update names it.
DETECT = {
    'jjp': '[ -d /jjpe/gen1 ] && [ -f /jjpe/gen1/setenv.sh ]',
    # Pinball Brothers (Alien, Queen, ABBA): Buildroot, the game started by /etc/init.d/S02pinprog from /game/<title>
    'pb': '[ -f /etc/init.d/S02pinprog ] && [ -d /game ]',
    # Barrels of Fun: the game program in ~pinball/craze, started by pinball's login profile
    'bof': '[ -d /home/pinball/craze ] && [ -f /home/pinball/.bash_profile ]',
    # Spooky: the game folder the console login's window manager runs main.x86_64 from; Rick and Morty (P-ROC) has
    # none: its game is RMGame.pyc in /game/RickAndMorty
    'spooky': ('{ [ -d /game/code/uptest ] && [ -f /game/code/uptest/main.x86_64 ]; } '
               '|| [ -f /game/RickAndMorty/RMGame.pyc ]'),
    # American Pinball: the machine's updater (pkgprocess) and the login's game loop (gamelauncher), or the game
    # folder PAD's update noted (core/ssh_ap.py)
    'ap': ('[ -f /usr/bin/pkgprocess ] && { [ -f /usr/local/lib/pad/src ] || [ -f /usr/bin/gamelauncher ]; }'),
    # Dutch Pinball (The Big Lebowski): Arch Linux, the game in ~dp/game/<version>, run by the login's run.sh
    'dp': '[ -f /home/dp/game/run.sh ] && [ -f /home/dp/game/version ]',
    # Chicago Gaming: the game's name and start script, which only PAD's own Write puts there (core/ssh_cgc.py)
    'cgc': '[ -f /usr/local/lib/pad/cgc ]',
}

#: Pinball Brothers: sets ``G`` to the installed game's folder (``/game/alien``), S02pinprog's own default, then
#: /etc/pinball.conf (which the game update may carry), as S02pinprog reads them.  Its name is the game's
PB_GAMEHOME = ('G=$(sed -n "s/^gamedir=//p" /etc/init.d/S02pinprog /etc/pinball.conf 2>/dev/null | tail -n 1 '
              '| tr -d "\\"\'"); G=${G:-/game/unknown}')
#: PAD-2374: ... and to the folder of the version that plays, on a machine with PAD's boot menu
#: (tools/pbio_emu/MULTIBOOT.md): each version keeps its own nvram
PB_GAMEDIR = (PB_GAMEHOME + '; if grep -qs padboot /etc/pinball.conf && [ -d /game/padboot/current/ ]; then '
              'G=$(readlink /game/padboot/current); fi')
#: PAD-2374: American Pinball: sets ``C`` to the folder that holds the ``local_config`` of the version that plays:
#: /game, or the version's own on a machine with PAD's boot menu (tools/ap_emu/MULTIBOOT.md)
AP_CONFIG = ('C=/game; v=$(cat /game/*/pad/boot/start 2>/dev/null | head -n 1); '
             'if [ -n "$v" ] && [ -d "/game/pad_boot/$v/local_config" ]; then C=/game/pad_boot/$v; fi')

#: the game's name, as the maker's builds name it (JJP: setenv.sh's GAMENAME; PB: the game folder, ``alien``)
GAME_SH = {
    'jjp': '. /jjpe/gen1/setenv.sh >/dev/null 2>&1; echo "$GAMENAME"',
    # S02pinprog's own default, then /etc/pinball.conf (which the game update may carry), as S02pinprog reads them
    'pb': PB_GAMEHOME + '; basename "$G"',
    # the update file the machine's updater looks for (lab.fun, dune.fun): ``lab``, ``dune``
    'bof': ("sed -n 's#.*/\\([A-Za-z0-9_-]*\\)\\.fun.*#\\1#p' /home/pinball/updatecode.sh "
            "/home/pinball/updatecode.py 2>/dev/null | head -n 1"),
    # the title PAD's update named (core/ssh_spooky.py GAME_SH): ``scooby_doo``; PAD's own copy on a P-ROC title
    'spooky': 'cat /game/code/uptest/padssh/game /usr/local/lib/pad/game 2>/dev/null | head -n 1',
    # the title PAD's update named (core/ssh_ap.py GAME_SH): ``legends_of_valhalla``
    'ap': 'cat /usr/local/lib/pad/game 2>/dev/null | head -n 1',
    # The Big Lebowski is Dutch Pinball's only title with a game update
    'dp': 'echo tbl',
    # the game's key in plugins/cgc/games.py: ``mm_remake``
    'cgc': 'head -n 1 /usr/local/lib/pad/cgc 2>/dev/null',
}

#: in words, for messages
NAMES = {'stern': 'Stern', 'jjp': 'Jersey Jack Pinball', 'pb': 'Pinball Brothers', 'bof': 'Barrels of Fun',
         'spooky': 'Spooky Pinball', 'ap': 'American Pinball', 'dp': 'Dutch Pinball',
         'cgc': 'Chicago Gaming'}

#: How the machine's game runs, by the KERNEL's names of the processes (``/proc/<pid>/stat``): the loop that starts
#: the game again when it ends (frozen while a Send holds the game), and the game's own programs (ended, then
#: started again by the loop).  On a Stern the loop is ``game_monitor``; on a JJP ``rungame.sh``; on a Pinball
#: Brothers machine two loops (``S02pinprog fork_program`` runs pinprog, ``S11vidprog fork_program`` vidprog: the
#: init scripts run themselves as the loop).
#: A Barrels of Fun machine has no such loop process (the console login's profile is the loop): :data:`HOLD`.
LOOPS = {'stern': 'game_monitor', 'jjp': 'rungame.sh', 'pb': 'S02pinprog S11vidprog', 'bof': '',
         'spooky': '', 'ap': '', 'dp': '', 'cgc': ''}
GAMES = {'stern': 'game', 'jjp': 'game', 'pb': 'pinprog vidprog', 'bof': 'GDCraze.x86_64 game.x86_64',
         'spooky': 'main.x86_64', 'ap': 'python python2 python2.7 python3 python3.14',
         'dp': 'start.game', 'cgc': 'emumm pin'}
#: The file whose being there holds the game (its loop waits instead of starting it), for a maker whose loop a Send
#: can't freeze (core/ssh_bof.py puts the wait in the profile)
HOLD = {'bof': '/run/pad-hold', 'spooky': '/run/pad-hold', 'ap': '/run/pad-hold', 'dp': '/run/pad-hold',
        'cgc': '/run/pad-hold'}
#: The makers whose system disk is mounted read-only: a Send makes it writable while it changes files
READ_ONLY = {'bof': '/', 'spooky': '/', 'ap': '/'}

#: PAD-2157: titles of a maker whose game runs otherwise, tested before the maker's own line: ``(maker, test,
#: loops, games, hold)``.  Spooky's P-ROC titles (Alice Cooper, Rick and Morty) run a Python game (with, on Alice
#: Cooper, its Unity display), started by the console login, which getty starts again when the game ends; PAD's
#: start-up service stops that login while the hold file is there (core/ssh_spooky.py PAD_WATCH).
VARIANTS = (
    ('spooky', '{ [ -f /game/code/ACGame.py ] || [ -f /game/code/ACGame.pyc ] || [ -f /game/RickAndMorty/RMGame.pyc ]; }',
     '', 'python python2 python2.7 main.x86_64', '/run/pad-hold'),
)

#: PAD-2157: the users a connection logs in as, in turn.  Every maker's machine lets root in, but for The Big
#: Lebowski: its game runs as the console user ``dp``, and nothing an update brings runs as root, so PAD's key goes
#: in dp's own keys (core/ssh_dp.py).
LOGINS = ('root', 'dp')
#: Where a login that isn't root keeps what root keeps in system folders (it can't write them): in the order to
#: change them in (``/var/run/pad`` holds ``/run/pad``).  ``/run/pad-hold`` is ``/tmp/pad-hold`` for dp.
USER_PATHS = {'dp': (('/var/lib/pad', '/home/dp/.pad/lib'), ('/var/run/pad', '/tmp/pad'), ('/run/pad', '/tmp/pad'))}


def user_path(text, user):
    """*text* (a path, or a whole script) with root's folders swapped for *user*'s own (:data:`USER_PATHS`)."""
    for old, new in USER_PATHS.get(user, ()):
        text = text.replace(old, new)
    return text


def kind_script():
    """One shell line that prints the machine's kind: a key of :data:`DETECT`, else ``stern``."""
    tests = ''.join('if %s; then echo %s; el' % (test, key) for key, test in DETECT.items())
    return tests + 'se echo stern; fi'


def names_script():
    """Shell that sets ``PAD_LOOPS`` and ``PAD_GAMES`` (the loop and game process names) and ``PAD_HOLD`` (the
    hold file, or empty) for the machine it runs on, for the hold, restart and resume scripts (core/remote_send.py)."""
    lines = ['if %s; then PAD_LOOPS="%s"; PAD_GAMES="%s"; PAD_HOLD="%s"; el' % v[1:] for v in VARIANTS]
    for key, test in DETECT.items():
        lines.append('if %s; then PAD_LOOPS="%s"; PAD_GAMES="%s"; PAD_HOLD="%s"; el'
                     % (test, LOOPS[key], GAMES[key], HOLD.get(key, '')))
    # a Stern, and a JJP: both names, as before PAD-2157 (game_monitor is never on a JJP, rungame.sh never on a Stern)
    return (''.join(lines) + 'se PAD_LOOPS="game_monitor rungame.sh"; PAD_GAMES="game"; PAD_HOLD=""; fi\n')


#: PAD-2157: the makers and titles remote access cannot go on, and why, so the gap is not taken for an oversight.
CANNOT = {
    # Predator runs on Pinball Brothers' newer system (pb-os, built with Yocto), and no image PAD has carries it.
    # Its updates (pbpp_predator_game_1_0*.upd) hold only opt/game, and the script that installs them
    # (/opt/utils/game_update.sh) is on the machine, not in the update, so nothing shows an update may put files
    # anywhere else.  Remote access needs a start-up script and a server outside the game folder.
    'pb-predator': ("Remote access can't go on Predator. Its updates only change the game folder, so they can't "
                    "add the server and start-up script remote access needs. Predator runs on Pinball Brothers' "
                    "newer system, and PAD has no copy of it to look further."),
    # Bon Jovi's update is a systemd disk image signed by Barrels of Fun (plugins/bof/ddi_container.py), checked
    # on the machine against their key: PAD can read it but can't build one the machine would take, so nothing of
    # PAD's can go on with it.
    # Winchester's updates carry only the game program, its board firmware and an md5: no login profile, and the
    # machine's updater (updatecode.py) only copies the program into ~/craze.  So nothing an update brings runs
    # outside the game, and remote access needs a start-up step that runs as root.
    'bof-winchester': ("Remote access can't go on Winchester Mystery House. Its updates only bring the game "
                       "program, so they can't add the start-up step remote access needs."),
    'bof-bonjovi': ("Remote access can't go on Bon Jovi. Its updates are signed by Barrels of Fun, and the "
                    "machine only installs one carrying their signature, so PAD can't build an update for it."),
    # pinHeck's titles (America's Most Haunted, Rob Zombie, Domino's, The Jetsons) have no Linux computer: the
    # game runs from an SD card on the pinHeck board, so there is nothing for a server to run on.
    'spooky-pinheck': ("Remote access can't go on %(game)s. The game runs on its own pinball board, not on a "
                       "computer, so there is nothing that could run the server."),
    # Total Nuclear Annihilation's updates are locked with a key PAD doesn't have, so PAD can't build one.
    'spooky-tna': ("Remote access can't go on %(game)s. Its updates are locked with a key PAD doesn't have, so "
                   "PAD can't build an update for it."),
    # Alice's Adventures in Wonderland comes only as a whole-disk installer (a Clonezilla image), with no game
    # update that could carry PAD's files onto a machine already set up.
    'dp-aaiw': ("Remote access can't go on Alice's Adventures in Wonderland. It has no game update, only an "
                "installer that wipes the machine's disk, so there is nothing PAD could add it to."),
    # Lyman Sheats' Cactus Canyon 1.1.7 is a small buildroot system booted straight from its card: neither the
    # init.sh of CGC's Debian games nor Pulp Fiction's upstart (core/ssh_cgc.py system_of).
    'cgc-cc117': ("Remote access can't go on Cactus Canyon 1.1.7. It runs on a different system than CGC's own "
                  "games. Cactus Canyon 1.13 can take it."),
}
