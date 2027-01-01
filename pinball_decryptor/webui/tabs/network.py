"""Network: what a card does with the owner's home network (PR #38 review, David's call).

Two things only matter once the machine is plugged into the owner's network (the connection Insider Connected
uses), and are set once and built onto the card: the **score feed** (PAD-1204: each game's final scores posted to a
server of the owner's own; moved here from Play options, whose other options change how the game plays) and
**remote access** (SSH, PR #38 by mattlqx: a computer on that network logs in to the machine and copies files to and
from it, no SD card pulled; emulator-qualified Stern Spike 2 and Spike 3 cards only).

The score feed's state and actions stay the Modes service's (``modes.set_score_feed``; this tab asks it to publish
for the project, as Play options does for its options). Remote access is this tab's own: the project's
``.staged_changes.json`` ``extras.ssh`` record (core/card_extras.py; the key stays as the PR wrote it).

PAD-1467 adds the **Wi-Fi start-up** choice (``extras.wifi``, core/wifi_card.py): a Spike 2 card whose Wi-Fi program
talks to the adapter the current way, so the machine joins the network at the first attempt."""

import os
import subprocess
import threading
import time

from ...core.one_look import one_look
from .base import TabService, rpc
from .network_boards import BoardsCard
from .network_lights import LightsPage
from .network_speaker import SpeakerPage
from .network_room import RoomPage
from .. import compat
from ..phone_host import PhoneHost
from ...core import card_extras, live_pages, machine_check, machine_health, machine_scores, machine_screen, pad_ssh_key, phone_page, remote_buttons, ssh_card, trophies, twitch_votes, wifi_card

#: PAD-1397: Send to machine, said for someone who has never heard of it
SEND_INTRO = ("Changes go to the machine over your network instead of writing the SD card: only the files that "
              "differ are copied. While it updates, the machine's screen says PAD is updating it and how far "
              "along (a game being played ends), then the game restarts. Use Send to machine on the Write tab "
              "after you change "
              "something, or send a whole card image here (a new code version, a custom code card or a "
              "multi-boot card). Set up the machine's card for remote access first, from this computer.")

#: the page's lead: what the tab is for, said to someone who has never heard of either
#: PAD-2715: said before a score is changed
SCORES_RESTART = 'The game restarts, which takes a minute or two. The machine is backed up first, so you can undo this.'
INTRO = "For a machine connected to your home network, by the same cable or Wi-Fi Insider Connected uses."
#: PAD-2383: a Chicago Gaming machine has a network socket on its computer board and no Wi-Fi
CGC_INTRO = "For a machine connected to your home network, by a cable from its computer board to your router."
#: PAD-2575: a Stern Spike 1 machine's kernel has no networking
SPIKE1_INTRO = ("This machine has no networking. After each game it can send the scores through a USB serial adapter to "
                "a server of yours.")
WHITESTAR_INTRO = ("This machine has no networking. After each game it can send the scores through an unused pin of its "
                   "driver board to a server of yours.")
SAM_INTRO = ("This machine has no networking. After each game it can send the scores through the serial plug on its CPU "
             "board to a server of yours.")
PED_INTRO = ("What the machine sends over your network while it is played. Join your Wi-Fi in the machine's own 2026 Remake "
             "menu first, or plug in a network cable.")
#: PAD-1587: a JJP machine's Send: the build's changed files go over, no USB stick
#: PAD-2513: under the remote-buttons tick with no project open (these buttons go on with a build or a Send only)
BUTTONS_HINT = 'No project is open. Open one to save this for the installs you build.'
JJP_SEND_INTRO = ("Changes go to the machine over your network instead of installing from a USB stick: only the "
                  "files your build changed are copied, and the game restarts on them (a game being played ends). "
                  "Use Send to machine on the Write tab after you change something. Install a build with Remote "
                  "access on from a USB stick once first; the machine's settings, audits and high scores stay as "
                  "they are.")
#: PAD-2157: a Pinball Brothers machine's Send: the update's files go over, no USB stick
PB_SEND_INTRO = ("Changes go to the machine over your network instead of installing from a USB stick: only the "
                 "files your update changed are copied, and the game restarts on them (a game being played ends). "
                 "Use Send to machine on the Write tab after you change something. Install an update with Remote "
                 "access on once first, from a USB stick with GAME UPDATE in the service menu. The machine's "
                 "settings, audits and high scores stay as they are.")
#: PAD-2157: a Barrels of Fun machine's Send: the update's game program goes over, no USB stick
BOF_SEND_INTRO = ("Changes go to the machine over your network instead of installing from a USB stick: your "
                  "update's game program is copied over, and the game restarts on it (a game being played ends). "
                  "Use Send to machine on the Write tab after you change something. Install an update with Remote "
                  "access on once first, from a USB stick. The machine's settings, audits and high scores stay as "
                  "they are.")
#: PAD-2157: a Spooky machine's Send: the update's changed files go over, no USB stick
SPOOKY_SEND_INTRO = ("Changes go to the machine over your network instead of installing from a USB stick: only the "
                     "files your update changed are copied, and the game restarts on them (a game being played "
                     "ends). Use Send to machine on the Write tab after you change something. Install an update "
                     "with Remote access on once first, from a USB stick. The machine's settings, audits and high "
                     "scores stay as they are.")
#: PAD-2383: a Chicago Gaming machine's Send: the game's changed files go over, no installer card
CGC_SEND_INTRO = ("Changes go to the machine over your network instead of with an installer card: only the files you "
                  "changed are copied, and the game restarts on them (a game being played ends). Use Send to machine "
                  "on the Write tab after you change something. Install a build with Remote access on once first, "
                  "from the installer card. The machine's settings, audits and high scores stay as they are.")
SEND_INTROS = {'jjp': JJP_SEND_INTRO, 'pb': PB_SEND_INTRO, 'bof': BOF_SEND_INTRO, 'spooky': SPOOKY_SEND_INTRO,
               'ap': SPOOKY_SEND_INTRO, 'dp': SPOOKY_SEND_INTRO, 'cgc': CGC_SEND_INTRO}
#: the makers remote access works on, for the note where it does not
NOT_OFFERED = ('Remote access works on Stern Spike 2 and Spike 3 cards, Jersey Jack Pinball installs, '
               'Pinball Brothers Alien, Queen and ABBA updates, Barrels of Fun Labyrinth and Dune updates, '
               'the updates of Spooky\'s Linux games, American Pinball updates, The Big Lebowski updates '
               'and Chicago Gaming installer cards.')


#: PAD-2273: the tab's pages, listed under it in the left menu as Play options' are: key, label, icon. Which of them
#: a maker has is :meth:`NetworkTab._subs`; static/js/tabs/network.js draws them.
SUBS = (('feed', 'Score feed', 'upload'), ('lights', 'Room lights', 'bulb'), ('speaker', 'Speaker', 'music'),
        ('wifi', 'Wi-Fi', 'online'), ('remote', 'Remote access', 'key'),
        ('screen', 'Machine screen', 'eye'), ('phone', 'Phone page', 'phone'),
        ('league', 'League night', 'trophy'), ('live', 'TV and topper', 'tv'), ('trophies', 'Trophies', 'medal'), ('twitch', 'Twitch chat', 'chat'), ('care', 'Machine care', 'wave'))
#: the makers whose remote access goes on with an install or an update, not on a card (network.js byInstall)
BY_INSTALL = ('jjp', 'pb', 'bof', 'spooky', 'ap', 'dp', 'cgc')
#: PAD-2443: what a Send of Stern's own card image does to a machine with changes on it
STOCK_REPLACES = ("This is Stern's own card: pictures, sounds and other changes PAD put on the machine are replaced. To "
                  'keep them, use Update to on the machine\'s project in My machines instead.')


def _maker(mfr):
    return getattr(mfr, 'key', '') or ''


def _spike1(mfr):
    # parity: Spike 1's kernel has no networking, so its tab has what the score feed over USB serial carries
    return bool(getattr(getattr(mfr, 'capabilities', None), 'spike1_modes', False))


def _sam(mfr):
    # parity: a SAM machine has no networking, so the score feed over its serial plug is all its tab has (PAD-2756)
    return bool(getattr(getattr(mfr, 'capabilities', None), 'sam_feed', False))


def _pedretti(mfr):
    # parity: dispatch. Pedretti's game sends its scores by the machine's own network, with no remote access (PAD-2736)
    return bool(getattr(getattr(mfr, 'capabilities', None), 'ped_feed', False))


def _whitestar(mfr):
    # parity: a Whitestar machine has no networking, so the score feed over its driver board is all its tab has (PAD-2756)
    return bool(getattr(getattr(mfr, 'capabilities', None), 'whitestar_feed', False))


def _game_name(game):
    """``deadpool_le`` -> ``Deadpool LE`` (PAD-1427: the card's game folder, said as a title)."""
    if not game:
        return ''
    words = game.replace('-', '_').split('_')
    return ' '.join(w.upper() if w.lower() in ('le', 'pro', 'prem', 'se', 'ce') else w.capitalize()
                    for w in words if w)


#: PAD-2566: why the project's own remote access setting is greyed when its card is the one in the reader
FROM_THE_CARD = ('This project writes straight to the SD card, which leaves remote access on the card as it is. To '
                 'turn it on, press Set up remote access on this card.')
FROM_THE_DRIVE = {
    'jjp': "This project writes straight to the game's drive, which cannot add remote access. Pick the game's install "
           'file on the Select card tab to build an install with it.',
    'cgc': 'This project writes straight to the card, which cannot add remote access. Pick a card image file on the '
           'Select card tab to build an installer with it.'}

#: the newest games Machine care lists (the folder holds them all)
HISTORY_ROWS = 60


def _game_length(seconds):
    m, s = divmod(int(seconds), 60)
    return '' if not seconds else '%d min %d s' % (m, s) if m else '%d s' % s


def _history_view(address):
    """Machine care's History section for the machine at *address*, from the PC's copy:
    ``{'summary', 'rows': [[when, length, players, scores, note, crash]], 'recording', 'collected'}``."""
    from ...core import machine_care, machine_history
    mid = machine_history.id_for_address(address)
    st = machine_history.state(mid)
    rows = machine_history.kept(mid)
    files = len(rows)
    size = sum(e.get('size', 0) for e in rows)
    # the names and starts are the machine's clock; shown on this computer's, by how far apart they were
    shift = st.get('clock_shift') or 0
    games = [e for e in rows if e.get('what') == 'game']
    out = []
    for e in rows[:HISTORY_ROWS]:
        start = e.get('start') or 0
        when = time.strftime('%Y-%m-%d %H:%M', time.localtime(start + shift)) if start > 1000000000 else 'unknown'
        note = []
        if e.get('crash'):
            note.append('crashed')
        if e.get('ending') == 'cut':
            note.append('power cut')
        if e.get('ending') == 'part':
            note.append('on now')
        if e.get('what') == 'session':
            note.append('no game')
        if e.get('what') == 'unreadable':
            note.append("doesn't read")
        elif e.get('what') == 'game' and not e.get('finished') and e.get('ending') not in ('part', 'cut')                 and not e.get('crash'):
            note.append('no game over')
        players = e.get('players') or 0
        out.append([when, _game_length(e.get('seconds') or 0),
                    ('%d player%s' % (players, '' if players == 1 else 's')) if players else '',
                    '  '.join('{:,}'.format(v) for v in e.get('scores') or []), ', '.join(note),
                    bool(e.get('crash')), e.get('name') or '',
                    # PAD-1792: a game, or a crash without one, opens as a timeline
                    e.get('what') == 'game' or (e.get('what') == 'session' and bool(e.get('crash')))])
    if not files:
        summary = ('This computer holds no games from this machine yet. Collect now copies the ones the machine '
                   'recorded.')
    else:
        crashes = sum(1 for e in rows if e.get('crash'))
        summary = 'This computer holds %d game%s from this machine (%s)' % (
            len(games), '' if len(games) == 1 else 's', machine_care._human(size))
        summary += ', %d with a crash.' % crashes if crashes else '.'
        if files > HISTORY_ROWS:
            summary += ' The newest %d are listed.' % HISTORY_ROWS
    collected = ''
    if st.get('collected'):
        collected = 'Last collected %s.' % time.strftime('%Y-%m-%d %H:%M', time.localtime(st['collected']))
    return {'summary': summary, 'rows': out, 'recording': st.get('recording'), 'collected': collected,
            'recorder': st.get('recorder'), 'maker': st.get('maker') or '', 'cloud': _cloud_view(mid, st)}


#: PAD-1794: the words for a report the machine sent
CLOUD_KINDS = {'crash': 'Crash', 'hang': 'Stopped responding', 'health': 'Daily health'}


def _cloud_view(mid, st):
    """PAD-1794: what the machine sent PAD's server by itself (core/machine_cloud.py), from this PC's copy:
    ``{'on', 'share', 'rows': [[when, what, game, mode, body, crash, shared]], 'summary', 'last'}``."""
    from ...core import machine_cloud
    rows = machine_cloud.kept(mid)
    out = []
    for r in rows[:HISTORY_ROWS]:
        at = r.get('at') or 0
        when = time.strftime('%Y-%m-%d %H:%M', time.localtime(at)) if at > 1000000000 else 'unknown'
        mode = (r.get('mode') or '').split(' (')[0]
        if mode == 'none':                          # the recorder's "mode: none (no PAD mode in this game)"
            mode = ''
        out.append([when, CLOUD_KINDS.get(r.get('kind'), r.get('kind') or ''), _game_name(r.get('game') or '')
                    or r.get('game') or '', mode, r.get('body') or '',
                    r.get('kind') in ('crash', 'hang'), bool(r.get('shared'))])
    on = bool(st.get('cloud_on'))
    crashes = sum(1 for r in rows if r.get('kind') in ('crash', 'hang'))
    if rows:
        summary = 'This computer holds %d report%s from the machine: %d crash%s or hang%s.' % (
            len(rows), '' if len(rows) == 1 else 's', crashes, '' if crashes == 1 else 'es',
            '' if crashes == 1 else 's')
    elif on:
        summary = 'No reports from the machine yet. New ones show here when the app starts and when you open this.'
    else:
        summary = ''
    if st.get('cloud_fetched'):
        summary += ' Last checked %s.' % time.strftime('%Y-%m-%d %H:%M', time.localtime(st['cloud_fetched']))
    last = machine_cloud.parse_last(st.get('cloud_last') or '')
    return {'on': on, 'share': bool(st.get('cloud_share')), 'rows': out, 'summary': summary.strip(),
            'last': machine_cloud.last_words(last) if on and st.get('cloud_last') else '',
            'available': bool(machine_cloud.url())}


def _machines_state():
    """The machines this computer knows, for the picker: ``[{'address', 'label'}]`` (PAD-1427: David has many)."""
    return [{'address': m['address'],
             'label': '%s at %s' % (_game_name(m['game']) or 'A machine', m['address'])}
            for m in pad_ssh_key.machines()]


def _found_line(rec):
    """One machine a scan found, said plainly; one that doesn't let this computer in says what it is
    (PAD-1430: its server's own name, so a PC or a Raspberry Pi is told apart from a pinball machine's card)."""
    if rec.get('lets_in'):
        return '%s at %s' % (_game_name(rec.get('game')) or 'A machine', rec['address'])
    banner = (rec.get('banner') or '').replace('SSH-2.0-', '').strip()
    note = rec.get('note') or "doesn't let this computer in"
    if 'dropbear' in banner.lower():
        what = 'looks like a pinball machine card (%s) but %s: was its card set up from another computer?' % (
            banner, note)
    elif banner:
        what = 'runs %s, so it is a computer or other device, not a pinball machine; %s' % (banner, note)
    else:
        what = note
    return '%s %s' % (rec['address'], what)


def _scan_scope(report):
    """``'1022 addresses on 192.168.4.0/22, the 57 devices this computer knew of first'``: what a scan looked at
    (PAD-1430)."""
    if not report or not report.get('addresses'):
        return ''
    known = report.get('known') or 0
    careful = report.get('careful') or 0
    return '%d addresses on %s%s%s' % (report['addresses'], ', '.join(report.get('networks') or []),
                                       ', the %d devices this computer knew of first, unhurried' % known
                                       if known else '',
                                       # PAD-1456
                                       ', then the %d that didn\'t answer once more, slowly' % careful
                                       if careful else '')


def _careful_note(count):
    """What the scan says while it asks again, slowly (PAD-1456)."""
    from ...core import machine_scan
    secs = machine_scan.careful_seconds(count)
    when = 'up to about %d minutes' % round(secs / 60.0) if secs >= 90 else 'up to a minute'
    return ("No machine on the quick look; a machine just switched on is easily missed by one. Looking again, "
            "more slowly, at the %d addresses that didn't answer (%s)..." % (count, when))


class NetworkTab(BoardsCard, LightsPage, SpeakerPage, RoomPage, TabService):
    ns = 'network'
    key = 'Network'
    label = 'Network'
    group = 'Make'
    icon = 'globe'

    def __init__(self, window):
        super().__init__(window)
        self.set(sub='', subs=[], intro=INTRO, project='', source='', supported=False,
                 reason='Select a card image and project first.',
                 enabled=False, public_keys='', error='', running=False, send_intro=SEND_INTRO,
                 pad_key='', key_note='', key_kind='',                  # PAD-2173: another computer of yours
                 address=pad_ssh_key.last_address(), check='', check_kind='', checking=False, known=False,
                 # PAD-1427: remote access on a card with one button, and the machine found by a scan
                 cards=[], cards_state='', card='', setup_busy=False, setup_note='', setup_kind='', setup_pct=0,
                 scanning=False, scan_pct=0, scan_note='', scan_kind='', found=[],
                 machine_game=_game_name(pad_ssh_key.machine()['game']), machines=_machines_state())
        self.set(lights=None, lights_busy='', room=None)        # PAD-2465, PAD-2616
        self.set(duel=None, duel_race=None)                                     # PAD-2600
        self.set(scores=None, scores_undo=False, scores_makers=list(machine_scores.MAKERS))     # PAD-2715
        self._scores_back = {}                                  # address: [what undoes each change, newest last]
        self._card_seq = 0
        self._scan_cancel = False
        self._found = {}
        self.phone = PhoneHost(self)                            # PAD-2292
        self.phone.refresh()
        self.phone.publish(menu=False)      # the menu reads the project, whose tab is not built yet

    def rail_needs(self):
        # PAD-1427: setting up a card and finding the machine need no project (only its builds' setting does)
        return 'none'

    def _project(self):
        return self.window.write_assets_var.get().strip()

    def _source(self):
        return self.window.write_upd_var.get().strip()

    def _inspect(self):
        mfr = self.mfr
        if not ssh_card.offered(mfr):
            return dict(supported=False, reason=NOT_OFFERED, enabled=False, public_keys='')
        if not self._source():
            # PAD-1399: no card picked yet read as "needs a regular card image file, not a device"
            return dict(supported=False, reason='Select the card image first (Select card tab).',
                        enabled=False, public_keys='')
        if _maker(mfr) == 'pb':
            # PAD-2157: the choice rides each update built from the project (core/ssh_pb.py)
            from ...core import ssh_pb
            return ssh_pb.inspect_source(self._source(), self._project())
        if _maker(mfr) == 'bof':
            from ...core import ssh_bof
            return ssh_bof.inspect_source(self._source(), self._project())
        if _maker(mfr) == 'spooky':
            from ...core import ssh_spooky
            return ssh_spooky.inspect_source(self._source(), self._project())
        if _maker(mfr) == 'ap':
            from ...core import ssh_ap
            return ssh_ap.inspect_source(self._source(), self._project())
        if _maker(mfr) == 'dp':
            from ...core import ssh_dp
            return ssh_dp.inspect_source(self._source(), self._project())
        from ...core.rawdevice import is_device_path
        if is_device_path(self._source()):
            # PAD-2566: a write straight to the card or drive refuses a project with a saved remote access choice
            return dict(supported=False, reason=FROM_THE_DRIVE.get(_maker(mfr), FROM_THE_CARD), enabled=False,
                        public_keys='')
        return ssh_card.inspect_image(self._source())

    def _inspect_wifi(self):
        """PAD-1467: whether the picked card can take the Wi-Fi start-up choice, and what it has now."""
        if not wifi_card.offered(self.mfr):
            return dict(supported=False, reason=wifi_card.NOT_SPIKE2, enabled=False, band5=False,
                        band5_supported=False, band5_reason=wifi_card.NOT_SPIKE2)
        if not self._source():
            # David: "the checkboxes are grayed out because you need to select a card first? Why?"  No card image
            # is needed to choose: a build checks the card it builds from, and the two direct routes check the
            # attached card or the machine when the option goes on.  Only a card that WAS picked and cannot take
            # it greys the box.
            return dict(supported=True, reason='', enabled=False, band5=False, band5_supported=True,
                        band5_reason='', stern_module=True, unpicked=True)
        return wifi_card.inspect_image(self._source())

    def _inspect_buttons(self):
        if not remote_buttons.offered(self.mfr):
            return dict(supported=False, reason=remote_buttons.NOT_SPIKE2, enabled=False)
        if not self._source():
            return dict(supported=True, reason='', enabled=False, unpicked=True)     # as the Wi-Fi boxes
        from ...core.rawdevice import is_device_path
        if is_device_path(self._source()):
            # PAD-1634 (David: "i can't check the 'put remote buttons ...'"): the project's card is the card in
            # the reader, which read as "needs a regular card image file, not a device" and greyed the box.  The
            # tick is a choice, not a change: a build, or the two direct routes, check the card they change.
            return dict(supported=True, reason='', enabled=False, unpicked=True, device=True)
        if remote_buttons.platform_of(self.mfr) == remote_buttons.RUNTIME:
            return remote_buttons.inspect_source(_maker(self.mfr), self._source(), self._project())
        return remote_buttons.inspect_image(self._source())

    #: PAD-1467: the Wi-Fi and remote-buttons ticks with no project open: kept for this session, for the two
    #: direct routes (a build needs a project, and saves them there)
    _unsaved = {}

    @staticmethod
    def _choice_hint(info, project):
        """What to know about a tick made without a project or a card image picked ('' when both are)."""
        if not os.path.isdir(project or ''):
            return ('No project is open: these ticks are for the two buttons below. Open a project to save them '
                    'for the cards you build.')
        if info.get('device'):
            return ("The project's card is the one in this computer's reader: it, or the machine, is checked "
                    'when the option is put on it.')
        if info.get('unpicked'):
            return ('No card image is picked yet: the card, or the machine, is checked when the option is put '
                    'on it.')
        return ''

    def _publish_buttons(self, project):
        """PAD-1467: the remote-buttons choice and the four buttons (core/remote_buttons.py)."""
        info = self._inspect_buttons()
        platform = remote_buttons.platform_of(self.mfr)
        built = remote_buttons.by_install(platform)
        runtime = platform == remote_buttons.RUNTIME
        on, error = info.get('enabled', False), ''
        try:
            rec = card_extras.load_buttons(project) if os.path.isdir(project) else self._unsaved.get('buttons')
            if rec is not None:
                on = rec['enabled']
        except card_extras.ExtrasError as e:
            error = str(e)
        self.set(buttons_offered=remote_buttons.offered(self.mfr), buttons_enabled=bool(on), buttons_error=error,
                 buttons_supported=bool(info['supported']), buttons_reason=info['reason'],
                 buttons_hint=BUTTONS_HINT if built and not os.path.isdir(project or '') else
                 '' if built else self._choice_hint(info, project),
                 buttons_details=[list(row) for row in remote_buttons.details(platform, _maker(self.mfr))],
                 buttons_now='' if info.get('unpicked') or runtime else remote_buttons.describe(info),
                 buttons_labels=[list(pair) for pair in remote_buttons.labels(platform)],
                 buttons_runtime=runtime, buttons_door=remote_buttons.DOOR_WORDS.get(_maker(self.mfr), ''))

    # ---- PAD-2273: the pages under the tab
    def _subs(self):
        """The pages the left menu lists under Network for this maker and project: ``{key, label, icon, note}``, with
        ``on`` where the page has something to switch on (its dot) and ``what`` that is when it is not the page's own name. *note* is what
        the menu's tip adds when it is on."""
        def st(key):
            return self.store.get('modes', key)
        maker, project = _maker(self.mfr), self._project()
        by_modes = bool(st('feed_modes'))                   # PAD-2101: a JJP game's feed goes with its modes
        feed = bool(st('feed_shown')) and bool(project or by_modes)
        card = maker not in BY_INSTALL and os.path.isdir(project or '')
        note = 'Write puts it on the card' if card else ''
        online = self.get('online') or {}
        out = []
        for key, label, icon in SUBS:
            row = dict(key=key, label=label, icon=icon, note=note)
            if key == 'feed':
                if not feed and not self.get('online_missing'):
                    continue
                co_op = online.get('on') and (online.get('title') or not by_modes)
                row['on'] = feed and bool(st('feed_on') or co_op or (self.get('boards') or {}).get('joined')
                                         or (self.get('duel') or {}).get('on'))
                if by_modes:
                    row['note'] = ''
            elif key == 'lights':                           # PAD-2465
                lights = self.get('lights')
                if not lights:
                    continue
                row['on'] = bool(lights['on'] and lights['lights'] and not lights['missing'])
                if by_modes:
                    row['note'] = ''
            elif key == 'speaker':                          # PAD-2714
                speaker = self.get('speaker')
                if not speaker:
                    continue
                row['on'] = bool(speaker['on'] and not speaker['missing'])
            elif key == 'wifi':
                if not wifi_card.offered(self.mfr):
                    continue
                row['on'] = bool(self.get('wifi_enabled'))
            elif key == 'live':                             # PAD-2608: Spike 1 has it too, its relay posts the scores
                if not live_pages.offered(self.mfr):
                    continue
                row.update(on=bool((self.get('live') or {}).get('on')), note='')
            elif key == 'trophies':                         # PAD-2718
                if not trophies.offered(self.mfr):
                    continue
                row.update(on=bool((self.get('trophies') or {}).get('items')), note='')
            elif not (phone_page if key in ('phone', 'league') else twitch_votes if key == 'twitch' else ssh_card).offered(self.mfr):
                continue
            elif key == 'remote':
                # PAD-1531: Build for sharing leaves remote access off, whatever this project's own tick says
                row['on'] = bool(self.get('enabled')) and not self.get('share')
            elif key == 'screen':
                buttons = remote_buttons.offered(self.mfr)
                if not machine_screen.offered(self.mfr):
                    if not buttons:
                        continue
                    row.update(label='Remote buttons', icon='pad')      # PAD-2513: a page with the buttons alone
                if buttons:
                    row.update(on=bool(self.get('buttons_enabled')), what='Remote buttons')
            elif key == 'phone':
                row.update(on=any(bool((self.get(k) or {}).get('on')) for k in ('phone', 'alerts')), note='')
            elif key == 'league':
                row.update(on=bool((self.get('league') or {}).get('on')), note='')
            elif key == 'twitch':                           # PAD-2555
                row.update(on=bool((self.get('twitch') or {}).get('on')), note='')
            out.append(row)
        return out

    def refresh_subs(self):
        """The left menu's pages and dots again (the Modes service calls this: the Score feed's tick is kept there)."""
        self.set(subs=self._subs())

    def _publish_subs(self):
        """The pages, and back to the tab's own page when the open one is not offered any more. Only while the tab is
        shown: behind another tab the Score feed's state may still be the last project's."""
        self.refresh_subs()
        if self.shown() and self.get('sub') and self.get('sub') not in [x['key'] for x in self.get('subs')]:
            self._leave_sub()
            self.set(sub='')

    def _leave_sub(self):
        """Another page opens: a live view or a page over the window that belongs to the last one closes."""
        self.stop_live()
        self.close_health()
        self.close_check()
        self.timeline_close()

    @rpc
    def open_sub(self, key):
        """Open one of the tab's pages ('' the tab's own), from the left menu or a link elsewhere in the app. A page
        this maker or project does not have opens the tab's own."""
        self.window.select_tab(self.ns)
        key = key if key in [x['key'] for x in self._subs()] else ''
        if key != self.get('sub'):
            self._leave_sub()
            self.set(sub=key)
            if key in ('phone', 'league', 'live', 'trophies', 'twitch'):
                self.phone.shown()
        self._room_sync()               # PAD-2616
        return True

    def _publish_feed(self):
        modes = self.window.service('modes')
        if modes is None:
            return
        try:
            modes._publish_feed(modes.project())
        except Exception:                                   # noqa: BLE001 - the card just stays as it was
            pass

    @one_look()                                             # PAD-2581: the project's card and ports found once
    def publish(self, every=False):
        """*every*: the boxes that otherwise wait for the tab to be shown too (Find anything lists their pages, PAD-2546)."""
        project = self._project()
        if every or self.shown():
            # PAD-1546: the Score feed and online co-op boxes read the project's port files (0.3 s the first
            # time); behind another tab they wait for on_show, which publishes again.  The rest is cheap, and
            # Build reads its error.
            self._publish_feed()
            self._publish_online(project)                   # PAD-1479
            self._publish_boards()                          # PAD-2293
            self._publish_lights()                          # PAD-2465
            self._publish_duel()                            # PAD-2600
            self._publish_speaker()                         # PAD-2714
        info = self._inspect()
        # PAD-1531: the key box starts empty for a project that never saved one, never with the card's own keys:
        # those may be another person's computer (an image they built with remote access on), and the first tick
        # of the box would save their key into this project and so onto every card written from it
        enabled, keys, error, rec = info.get('enabled', False), '', '', None
        share = False
        try:
            rec = card_extras.load(project)
            if rec is not None:
                enabled, keys = rec['enabled'], rec['public_keys']
                card_extras.configuration(project)
            share = card_extras.load_share(project)
        except card_extras.ExtrasError as e:
            error = str(e)
        # PAD-1531: the computers other than this one the card lets in, kept by a build from a project that never
        # set remote access (one that did writes its own keys in their place)
        others = ([card_extras.key_name(k) for k in card_extras.others(info.get('public_keys', ''))]
                  if rec is None and info.get('enabled') and not share else [])
        self.set(share=share, others=others)
        wifi = self._inspect_wifi()
        wifi_on, wifi_band, wifi_error = wifi.get('enabled', False), wifi.get('band5', False), ''
        try:
            rec = card_extras.load_wifi(project) if os.path.isdir(project) else self._unsaved.get('wifi')
            if rec is not None:
                wifi_on, wifi_band = rec['enabled'], rec['band5']
        except card_extras.ExtrasError as e:
            wifi_error = str(e)
        unpicked = bool(wifi.get('unpicked'))
        self.set(wifi_details=[list(row) for row in wifi_card.DETAILS],
                 wifi_now='' if unpicked else wifi_card.describe(wifi),
                 wifi_band5=bool(wifi_on and wifi_band),
                 wifi_band5_supported=bool(wifi['supported'] and wifi.get('band5_supported')),
                 wifi_band5_reason=wifi.get('band5_reason', '') if wifi['supported'] else '',
                 wifi_band_details=[list(row) for row in wifi_card.BAND_DETAILS],
                 wifi_band_now='' if unpicked else wifi_card.describe_band(wifi),
                 wifi_hint=self._choice_hint(wifi, project),
                 wifi_compare=dict(head=list(wifi_card.COMPARE_HEAD), rows=[list(r) for r in wifi_card.COMPARE],
                                   note=wifi_card.COMPARE_NOTE),
                 wifi_adapters=dict(head=list(wifi_card.ADAPTER_HEAD), rows=[list(r) for r in wifi_card.ADAPTERS],
                                    note=wifi_card.ADAPTER_NOTE))
        self._publish_buttons(project)
        from ...core import network_apply
        ways = {k: network_apply.ways(k) for k in network_apply.WAYS}
        if remote_buttons.by_install(remote_buttons.platform_of(self.mfr)):
            ways['buttons'] = network_apply.ways('buttons_built')
        self.set(ways=ways, way_notes=dict(network_apply.WAY_NOTES))
        self.set(wifi_offered=wifi_card.offered(self.mfr), wifi_enabled=wifi_on, wifi_error=wifi_error,
                 wifi_supported=bool(wifi['supported']), wifi_reason=wifi['reason'])
        self.set(project=project, source=self._source(), supported=bool(info['supported'] and os.path.isdir(project)),
                 reason=info['reason'] if project else 'Select a project folder on the Extract tab first.',
                 enabled=enabled, public_keys=keys, error=error, offered=ssh_card.offered(self.mfr),
                 known=self._known(), maker=_maker(self.mfr), check_offered=machine_check.offered(_maker(self.mfr)),
                 health_offered=machine_health.offered(_maker(self.mfr)),
                 screen_small=machine_screen.small_live(self.mfr), pad_key=pad_ssh_key.public_line(),
                 spike1=_spike1(self.mfr), sam=_sam(self.mfr), whitestar=_whitestar(self.mfr),
                 relay=_spike1(self.mfr) or _sam(self.mfr) or _whitestar(self.mfr),
                 # no remote access: the scores only
                 alone=_spike1(self.mfr) or _sam(self.mfr) or _whitestar(self.mfr) or _pedretti(self.mfr),
                 intro=CGC_INTRO if _maker(self.mfr) == 'cgc' else SPIKE1_INTRO if _spike1(self.mfr) else
                 SAM_INTRO if _sam(self.mfr) else WHITESTAR_INTRO if _whitestar(self.mfr) else
                 PED_INTRO if _pedretti(self.mfr) else INTRO,
                 send_intro=SEND_INTROS.get(_maker(self.mfr), SEND_INTRO))
        self._publish_subs()

    # ---- PAD-1479: online co-op - machines in different places, one shared goal (plugins/stern/online_coop.py)
    #: PAD-1486: in place of the Score feed and Online co-op boxes when they cannot show yet, so they do not just
    #: vanish (a reporter with a Godzilla card picked but its project not extracted yet: "co op mode not showing")
    MISSING_NO_PROJECT = ('Score feed and Online co-op are saved with a project. Extract this card on the Extract '
                          'tab to make one, then set them up here.')
    MISSING_NOT_MADE = ('Score feed and Online co-op are saved with a project, and this one is not made yet: '
                        'extract the card into it on the Extract tab, then set them up here.')
    MISSING_SPIKE1 = ('The score feed is saved with a project. Extract this card on the Extract tab to make one, then '
                      'set it up here.')
    MISSING_SAM = ('The score feed is saved with a project. Extract this game file on the Extract tab to make one, then '
                   'set it up here.')
    MISSING_PED = ('The score feed is saved with a project. Extract this update on the Extract tab to make one, then '
                   'set it up here.')
    MISSING_WHITESTAR = ('The score feed is saved with a project. Extract this ROM zip on the Extract tab to make one, then '
                         'set it up here.')
    MISSING_TITLE = 'Score feed and Online co-op cannot be put on cards from this project: %s'
    #: PAD-2185: a game build the app has no port for yet (sandro's Godzilla 1.17, new from Stern): the card is read
    #: here and a port worked out, as the Modes tab does, so the boxes show once it is done
    MISSING_READING = ('Working out how %s plays, so the Score feed and Online co-op can go on its cards. The first '
                       'time takes a few minutes. They show here when it is done.')
    MISSING_NO_IMAGE = ("the app does not know %s yet, and its card is not on this computer to work it out from. "
                        "Put the card back where it was, or pick it again on the Extract tab.")
    MISSING_READ_FAILED = "the app could not read the card of %s to work out how it plays: %s"
    MISSING_NO_PORT = "the app could not work out how %s plays, so it cannot see when a game ends."

    def _online_missing(self, project):
        """PAD-1486: why the Score feed and Online co-op boxes are not shown, or '' when they are (or do not apply).
        PAD-2185: a build the app has no port for starts the card's read (:meth:`_read_new_build`)."""
        self._feed_reading = False
        if _spike1(self.mfr):                               # PAD-2575
            from ...plugins.stern import spike1_score_feed as S1F
            if not project or not os.path.isdir(project):
                return self.MISSING_SPIKE1
            return S1F.title_refusal(S1F.project_title(project))
        if _sam(self.mfr):                                  # PAD-2756
            from ...plugins.stern import sam_score_feed as SMF
            if not project or not os.path.isdir(project):
                return self.MISSING_SAM
            return SMF.title_refusal(SMF.project_title(project))
        if _pedretti(self.mfr):                             # PAD-2736
            from ...plugins.pedretti import score_feed as PF
            if not project or not os.path.isdir(project):
                return self.MISSING_PED
            return PF.title_refusal(PF.project_title(project))
        if _whitestar(self.mfr):                            # PAD-2756
            from ...plugins.stern import whitestar_score_feed as WSF
            if not project or not os.path.isdir(project):
                return self.MISSING_WHITESTAR
            return WSF.title_refusal(WSF.project_title(project))
        if not wifi_card.offered(self.mfr):
            return ''
        if not project:
            return self.MISSING_NO_PROJECT
        if not os.path.isdir(project):
            return self.MISSING_NOT_MADE
        from ...plugins.stern import score_feed as SF
        try:
            prof = SF.project_title(project)
            why = SF.title_refusal(prof)
        except Exception:                                   # noqa: BLE001 - a project the reader cannot place
            prof, why = None, SF.NO_TITLE
        if prof is None:
            return self._read_new_build(project) or self.MISSING_TITLE % why
        return self.MISSING_TITLE % why if why else ''

    def _read_new_build(self, project):
        """PAD-2185: for a project whose card names a Spike 2 build the app has no port for, start (or follow) the
        Modes tab's read of the card, which works one out, and say so; '' when the card names no build."""
        from ...plugins.stern import mode_project as MP
        try:
            card = MP.project_card(project)
        except Exception:                                   # noqa: BLE001 - a record the reader cannot read
            card = None
        modes = self.window.service('modes')
        if card is None or not card.game_dir or modes is None or not hasattr(modes, 'title_read_now'):
            return ''
        label = MP.title_label(card.game_dir, card.version)
        kind, got = modes.title_read_now(card)
        if kind == 'reading':
            self._feed_reading = True
            return self.MISSING_READING % label
        if kind == 'none':
            return self.MISSING_TITLE % (self.MISSING_NO_IMAGE % label)
        if kind == 'failed':
            return self.MISSING_TITLE % (self.MISSING_READ_FAILED % (label, str(got or '').rstrip('.') + '.'))
        if kind == 'done' and not getattr(got, 'port_path', ''):
            return self.MISSING_TITLE % (self.MISSING_NO_PORT % label)
        return ''

    @one_look()
    def title_read_over(self):
        """PAD-2185: the Modes tab's read of the project's card landed: the Score feed box again, shown or why not."""
        if self.shown():
            project = self._project()
            self._publish_feed()
            self._publish_online(project)
            self._publish_boards()
            self._publish_lights()
            self._publish_subs()

    def _title_online(self):
        """PAD-2137: ``(score_feed module, title label)`` when the selected card is a Jersey Jack, Spooky or Pinball
        Brothers game's, whose online co-op is kept in its mode folder; else None (Stern's is kept in the project)."""
        modes = self.window.service('modes')
        try:
            tf = modes._title_feed() if modes is not None else None
        except Exception:                                   # noqa: BLE001 - no title: the project's
            tf = None
        return tf if tf and tf[1] and hasattr(tf[0], 'online_load') else None

    def _online_state(self, project):
        """The online co-op settings the box shows (the title's, else the project's), or None when there are none."""
        from ...plugins.stern import online_coop as OC
        tf = self._title_online()
        if tf:
            return tf[0].online_load(tf[1])
        if not project or not os.path.isdir(project):
            return None
        return OC.load(project)

    def _publish_online(self, project, note='', kind=''):
        from ...plugins.stern import online_coop as OC
        tf = self._title_online()
        self.set(online_missing='' if tf else self._online_missing(project),
                 online_reading=False if tf else self._feed_reading)
        st = self._online_state(project)
        if st is None:
            self.set(online=None)
            return
        why = OC.problems(st) if st['on'] else []
        if st['on'] and not why and not note:
            note = 'Every game played on this machine is posted to %s for %s in campaign %s.' % (
                st['url'], st['team'], st['campaign'])
        d = st['design']
        unit = 'points' if d.get('goal', {}).get('kind') == 'score' else (d.get('goal', {}).get('count') or '')
        self.set(online=dict(title=bool(tf),
            on=st['on'], url=st['url'], campaign=st['campaign'], team=st['team'], machine=st['machine'],
            key=st['key'], design=d, teams=[t['name'] for t in d.get('teams', [])], unit=unit,
            problems=why, note=note or (why[0] if why else ''), kind=kind or ('err' if why else 'ok' if st['on'] else ''),
            examples=[[k, v['title']] for k, v in OC.EXAMPLES.items()],
            counts=tf[0].online_counts(tf[1]) if tf else OC.counts_in_modes(project),
            colours=list(OC.COLOURS), placeholder=OC.PLACEHOLDER, tip=OC.NOTE,
            limits=dict(teams=OC.TEAMS_MAX, regions=OC.REGIONS_MAX, word=OC.WORD_MAX, key=OC.KEY_MAX,
                        count=OC.COUNT_NAME_MAX),
            server='python -m pinball_decryptor.online_coop_server --campaign "<the campaign file>" --port 8090 '
                   '--webhook "<your Discord channel\'s webhook>"'))

    def _online_save(self, **changes):
        from ...plugins.stern import online_coop as OC
        project = self._project()
        tf = self._title_online()
        if not tf and (not project or not os.path.isdir(project)):
            return False
        try:
            if tf:                                          # PAD-2137: the title's, in its mode folder
                tf[0].online_save(tf[1], **changes)
            else:
                OC.save(project, **changes)
        except OC.OnlineCoopError as e:
            self._publish_online(project, str(e), 'err')
            return False
        self._publish_online(project)
        self._publish_feed()
        self.refresh_subs()
        return True

    # ---- PAD-2600: Duel, two machines of one game racing each other over the network ------------------------------
    def _publish_duel(self, note=''):
        """The Duel card: ``{on, name, max, code, relay, note}``; None where the platform or the page has none."""
        from ...plugins.stern import duel, service_menu
        project = self._project()
        if not (project and os.path.isdir(project) and duel.offered(self.mfr)):
            self.set(duel=None)
            return
        self.set(duel=dict(duel.load(project), on=duel.KEY in service_menu.load(project)['on'], max=duel.NAME_MAX,
                           note=note))

    @rpc
    def duel_on(self, on):
        """PAD-2600: the DUEL row on the card or not, the Service menu tab's own tick."""
        from ...plugins.stern import duel
        svc = self.window.service('svcmenu')
        ok = bool(svc is not None and svc.set_row(duel.KEY, bool(on)))
        self.publish()
        return ok

    def _duel_save(self, key, value, what, said):
        from ...core import history_log
        from ...plugins.stern import duel
        project = self._project()
        if not (project and os.path.isdir(project) and duel.offered(self.mfr)):
            return False
        try:
            was = duel.save(project, **{key: value})[key]
        except ValueError as exc:
            self._publish_duel(str(exc))
            return False
        now = duel.load(project)[key]
        if was != now:
            hist = history_log.diff_scalar(what, was, now)
            history_log.record(project, [hist] if hist else [])
            self.log('[duel] %s - the card gets it at the next Write' % said(now))
        self.publish()
        return True

    @rpc
    def duel_name(self, name):
        """PAD-2600: what the other machine calls this one."""
        return self._duel_save('name', name, "duel: this machine's name",
                               lambda now: 'this machine is called %s' % (now or 'by its title'))

    @rpc
    def duel_code(self, code):
        """PAD-2717: the code this machine shares with one on another network, "" none."""
        return self._duel_save('code', code, 'duel: the code', lambda now: 'the duel code is %s' % now if now
                               else 'no duel code: this machine duels on its own network only')

    @rpc
    def duel_new_code(self):
        """PAD-2717: a fresh code, in place of the one there is."""
        from ...plugins.stern import duel
        return self.duel_code(duel.new_code())

    @rpc
    def duel_relay(self, relay):
        """PAD-2717: a relay of the owner's own in place of PAD's, "" PAD's."""
        return self._duel_save('relay', relay, 'duel: the relay', lambda now: 'machines with the code meet on %s'
                               % (now or "PAD's relay"))

    @rpc
    def online_on(self, on):
        """PAD-1479: switch online co-op on or off for cards written from this project."""
        return self._online_save(on=bool(on))

    @rpc
    def online_set(self, fields):
        """PAD-1479: change the server's address, the campaign's name, the machine's team or name, the join key."""
        keep = ('url', 'campaign', 'team', 'machine', 'key')
        return self._online_save(**{k: v for k, v in (fields or {}).items() if k in keep})

    @rpc
    def online_design(self, design):
        """PAD-1479: the campaign's design as the editor has it (teams, what counts, regions)."""
        return self._online_save(design=design)

    @rpc
    def online_example(self, name):
        """PAD-1479: start the design from one of the examples (the campaign's name too, when it has none)."""
        from ...plugins.stern import online_coop as OC
        if name not in OC.EXAMPLES:
            return False
        project = self._project()
        changes = dict(design=OC.EXAMPLES[name])
        st = self._online_state(project)
        if st is not None and not st['campaign']:
            changes['campaign'] = OC.EXAMPLES[name]['title']
        return self._online_save(**changes)

    @rpc
    def online_save_campaign(self, path=None):
        """PAD-1479: the campaign file - what the server runs, and what the other machines' owners load to join."""
        import json as _json
        from ...plugins.stern import online_coop as OC
        project = self._project()
        st = self._online_state(project)
        if st is None:
            return None
        why = OC.design_problems(st['design']) + ([OC.word_problem('campaign', st['campaign'])]
                                                  if OC.word_problem('campaign', st['campaign']) else [])
        if why:
            self._publish_online(project, why[0], 'err')
            return None
        if not path:
            stem = ''.join(c if c.isalnum() or c in ' -_' else '_' for c in st['campaign']).strip() or 'campaign'
            path = self.window.ask_save('online_campaign', 'Save the campaign file', initialfile=stem + '.json',
                                        filetypes=[('PAD online co-op campaign', '*.json')], defaultextension='.json')
        if not path:
            return None
        with open(path, 'w', encoding='utf-8') as f:
            _json.dump(OC.campaign_file(st), f, indent=2)
        self._publish_online(project, 'Campaign file saved to %s: run the server with it, and give it to the other '
                                      "machines' owners to load." % path, 'ok')
        return path

    @rpc
    def online_load_campaign(self, path=None):
        """PAD-1479: join a campaign - its design, name and join key from the campaign file its server runs."""
        import json as _json
        from ...plugins.stern import online_coop as OC
        project = self._project()
        if self._online_state(project) is None:
            return False
        if not path:
            path = self.window.ask_open('online_campaign', 'Load a campaign file',
                                        filetypes=[('PAD online co-op campaign', '*.json'), ('All files', '*.*')])
        if not path:
            return False
        try:
            with open(path, encoding='utf-8') as f:
                c = _json.load(f)
        except (OSError, ValueError) as e:
            self._publish_online(project, 'That file cannot be read as a campaign file: %s' % e, 'err')
            return False
        if not isinstance(c, dict) or c.get('source') != 'PAD online co-op campaign':
            self._publish_online(project, 'That is not a PAD online co-op campaign file.', 'err')
            return False
        design = {k: c.get(k) for k in ('title', 'teams', 'goal', 'regions')}
        return self._online_save(design=design, campaign=c.get('campaign') or '', key=c.get('key') or '')

    # ---- PAD-1427: remote access on a card with one button
    @rpc
    def refresh_cards(self):
        """List the cards plugged into this computer (an SD card reader), the likeliest picked."""
        self._card_seq += 1
        seq = self._card_seq
        self.set(cards_state='detecting')

        def work():
            try:
                from ...core.drives import list_physical_drives, pick_best_game_ssd, visible_drives
                drives = list_physical_drives()
                best = pick_best_game_ssd(drives, prefer='sd_card')[0]
                shown = visible_drives(drives, prefer='sd_card', keep=(best,) if best is not None else ())
            except Exception:                                   # noqa: BLE001 - said as "no cards"
                shown, best = [], None
            self.ctx.loop.post(self._cards_found, seq, shown, best)
        threading.Thread(target=work, daemon=True, name='pad-network-cards').start()
        return True

    def _cards_found(self, seq, shown, best):
        if seq != self._card_seq:
            return
        cards = [{'display': d.display, 'device': d.device_path} for d in shown]
        keep = self.get('card') if any(c['device'] == self.get('card') for c in cards) else ''
        pick = keep or (best.device_path if best is not None else (cards[0]['device'] if len(cards) == 1 else ''))
        self.set(cards=cards, cards_state='ok' if cards else 'none', card=pick)

    @rpc
    def pick_card(self, device):
        self.set(card=device or '', setup_note='', setup_kind='')
        return True

    @rpc
    def set_up_card(self):
        """Put remote access on the plugged-in card picked (asked first)."""
        device = self.get('card')
        if not device or self.get('setup_busy') or self.get('running'):
            return False
        shown = next((c['display'] for c in self.get('cards') or [] if c['device'] == device), device)
        if not compat.messagebox.askyesno(
                'Set up remote access',
                "Put remote access on the card in %s?\n\nPAD adds a small program to the card's system files "
                "that lets this computer in over your network, so Send to machine can reach the machine. The game, "
                "its settings and high scores stay as they are. If the card already lets another computer in, PAD "
                "asks you whether it stays.\n\nYour computer may ask for administrator "
                "access to change the card." % shown, icon='warning'):
            return False
        return self._set_up(device)

    @rpc
    def set_up_image(self):
        """Put remote access on a card image file, in place (asked first)."""
        if self.get('setup_busy') or self.get('running'):
            return False
        path = self.window.ask_open('remote_access_image', 'Select the card image to set up remote access on',
                                    filetypes=[('SD card images', '*.raw *.img'), ('All files', '*.*')])
        if not path:
            return False
        if not compat.messagebox.askyesno(
                'Set up remote access',
                "Put remote access on %s?\n\nThe image file itself is changed: write it to the machine's card "
                "afterwards as usual." % os.path.basename(path)):
            return False
        return self._set_up(path)

    def _own_keys(self):
        """The project's saved keys of the user's own SSH programs: one-button setup keeps them on the card."""
        try:
            rec = card_extras.load(self._project())
        except card_extras.ExtrasError:
            rec = None
        return (rec or {}).get('public_keys') or ''

    def _ask_others(self, path, lines):
        """PAD-1531: the card trusts other computers than this one.  They may be someone else's (an image they
        built with remote access on) or the user's own other computer with PAD (every PAD key looks alike), so the
        user says: Yes takes them off, No keeps them (and saves them with the project, so builds keep them too)."""
        names = [card_extras.key_name(k) for k in lines]
        many = len(names) > 1
        what = os.path.basename(path) if os.path.isfile(path) else 'The card'
        ans = compat.messagebox.askyesnocancel(
            'Set up remote access',
            "%s already lets %s in over the network:\n\n%s\n\nIf %s your own (another computer of yours with PAD, "
            "or your own SSH program), keep %s. If not, take %s off: whoever has %s could get into the machine.\n\n"
            "Yes: take %s off, so only this computer can get in.\nNo: keep %s, mine." % (
                what, '%d other computers' % len(names) if many else 'another computer',
                '\n'.join('  ' + n for n in names), 'they are' if many else 'it is', 'them' if many else 'it',
                'them' if many else 'it', 'them' if many else 'that computer', 'them' if many else 'it',
                'them, they are' if many else 'it, it is'),
            icon='warning')
        if ans is None:
            self.set(setup_busy=False, setup_pct=0, setup_kind='', setup_note='Canceled. The card was not changed.')
            return False
        return self._set_up(path, keep_others=not ans, kept=() if ans else tuple(lines))

    def _set_up(self, path, keep_others=None, kept=()):
        from ...core import remote_setup
        self.set(setup_busy=True, setup_pct=0, setup_note='Starting...', setup_kind='')
        project = self._project()
        own = self._own_keys()
        loop = self.ctx.loop
        taken = []

        def log(text, level='info'):
            if level == 'warning':
                taken.append(text)                      # PAD-1531: whose access came off stays in the last word
            loop.post(self.log, text, level)
            loop.post(lambda: self.set(setup_note=text))

        last = [-1]

        def progress(done, total, msg=''):
            pct = int(done * 100 / total) if total else 0
            if pct != last[0]:
                last[0] = pct
                loop.post(lambda: self.set(setup_pct=pct))

        def work():
            try:
                res = remote_setup.set_up_with_privileges(path, log=log, progress=progress, own=own,
                                                          keep_others=keep_others)
                lines = remote_setup.asked(res)
                if lines is not None:
                    # nothing changed yet: the user says whether the other computers stay, then it runs again
                    loop.post(self._ask_others, path, lines)
                    return
                image = os.path.isfile(path)
                where = os.path.basename(path) if image else 'The card'
                text = ('%s already had remote access, and it lets this computer in.' % where if res == 'already'
                        else '%s has remote access now.' % where)
                text += (" Write it to the machine's card, then use Find my machine." if image else
                         ' Put the card back in the machine, switch it on, then use Find my machine.')
                if taken:
                    text = taken[-1].replace('Taking', 'Took', 1) + ' ' + text
                kind = 'ok'
            except Exception as e:                              # noqa: BLE001 - said, never raised into the UI
                text, kind = str(e) or e.__class__.__name__, 'err'
            loop.post(self._set_up_done, text, kind, project, kept)
        threading.Thread(target=work, daemon=True, name='pad-remote-setup').start()
        return True

    def _set_up_done(self, text, kind, project, kept=()):
        if kind == 'ok' and project and project == self._project() and self._inspect().get('supported'):
            # a card written later from this project keeps remote access, or the machine would lose it again;
            # PAD-1531: and keeps the other computers the user said were theirs
            try:
                rec = card_extras.load(project)
                keys = rec['public_keys'] if rec else ''
                if kept:
                    keys = (keys.rstrip('\n') + '\n' if keys.strip() else '') + '\n'.join(kept)
                if rec is None or not rec['enabled'] or kept:
                    card_extras.save(project, True, keys)
                    self.publish()
            except card_extras.ExtrasError:
                pass
        # last: the project's setting is saved before the page reads the setup as done
        self.set(setup_busy=False, setup_note=text, setup_kind=kind, setup_pct=100 if kind == 'ok' else 0)

    # ---- PAD-1427: find the machine on the network
    @rpc
    def scan(self):
        if self.get('scanning'):
            return False
        self._scan_cancel = False
        self.set(scanning=True, scan_pct=0, scan_note='Looking over your network...', scan_kind='', found=[])
        loop = self.ctx.loop

        def progress(done, total):
            pct = int(done * 100 / total) if total else 0
            loop.post(lambda: self.set(scan_pct=pct))

        def note(count):
            text = _careful_note(count)
            loop.post(lambda: self.set(scan_note=text))

        def work():
            from ...core import machine_scan
            report = {}
            try:
                found, err = machine_scan.scan(progress=progress, cancel=lambda: self._scan_cancel,
                                               report=report, note=note), ''
            except Exception as e:                              # noqa: BLE001
                found, err = [], str(e) or e.__class__.__name__
            loop.post(self._scanned, found, err, report)
        threading.Thread(target=work, daemon=True, name='pad-network-scan').start()
        return True

    @rpc
    def scan_state(self):
        return bool(self.get('scanning'))

    def _scanned(self, found, err, report=None):
        from ...core import machine_scan
        scope = _scan_scope(report)
        looked = (' Looked at %s.' % scope) if scope else ''
        rows = [dict(address=r['address'], lets_in=False, game='', line=_found_line(r))
                for r in found if not r['lets_in']]
        # every machine that lets this computer in is remembered (David: "I can have MANY machines on my
        # network"), each by its identity: one found at a new address is the same machine, moved
        known = {m['address'] for m in pad_ssh_key.machines()}
        ours, _moved = machine_scan.remember(found)
        self.set(scanning=False, scan_pct=100, found=rows if not ours else [])
        self._show_machine()
        new = [r for r in ours if r['address'] not in known]
        if err:
            self.set(scan_note="Couldn't look over the network: %s" % err, scan_kind='err')
        elif len(ours) == 1:
            self.set(scan_note='Found %s at %s, and remembered it.' % (
                _game_name(ours[0].get('game')) or 'a machine', ours[0]['address']), scan_kind='ok')
        elif ours:
            self.set(scan_note='Found %d machines (%s), and remembered them%s. Pick the one to send to.' % (
                len(ours), ', '.join(_game_name(r.get('game')) or r['address'] for r in ours),
                '' if len(new) == len(ours) else ', %d of them new' % len(new)), scan_kind='ok')
        elif found:
            self.set(scan_note=("Found no machine that lets this computer in, only the %d other device%s with "
                                "remote login listed below.%s Is the machine switched on and finished starting "
                                "up, on the same network as this computer (not a guest network), and was its card "
                                "set up for remote access from this computer?"
                                % (len(found), '' if len(found) == 1 else 's', looked)),
                     scan_kind='err')
        else:
            self.set(scan_note=("Found no device with remote login at all.%s Is the machine switched on and finished "
                                "starting up, on the same network as this computer (not a guest network), and was "
                                "its card set up for remote access? A machine on Wi-Fi whose card was just "
                                "written whole, without keeping the card's settings, has forgotten your Wi-Fi "
                                "network: join it again from the machine's own menu, then switch the machine off and "
                                "on." % looked), scan_kind='err')

    @rpc
    def use_machine(self, address):
        """Make the known machine at *address* the one Send to machine (and Check connection) uses."""
        if not pad_ssh_key.select_machine(address):
            return False
        self.set(check='', check_kind='')
        self._show_machine()
        return True

    def _show_machine(self):
        rec = pad_ssh_key.machine()
        if rec['address'] != self.get('address'):
            self.set(buttons_press=None, scores=None)   # it was another machine's
        self.set(address=rec['address'], machine_game=_game_name(rec['game']), machines=_machines_state())
        self.set(known=self._known(), scores_undo=bool(self._scores_back.get(rec['address'])))
        self.phone.refresh()

    # ---- PAD-1397: Send to machine
    def _known(self):
        from ...core import remote_send
        try:
            host, port = remote_send.parse_address(self.get('address'))
        except remote_send.SendError:
            return False
        return pad_ssh_key.host_key(host, port) is not None

    @rpc
    def set_address(self, address):
        address = (address or '').strip()
        pad_ssh_key.remember_address(address)
        self.set(check='', check_kind='')
        self._show_machine()
        return True

    @rpc
    def check_connection(self):
        """Log in and say what the machine runs, on a worker (a machine that isn't there takes seconds)."""
        if self.get('checking'):
            return False
        address = self.get('address')
        self.set(checking=True, check='Connecting...', check_kind='')

        def work():
            from ...core import remote_send
            try:
                from ...core import machine_scan
                host, port = remote_send.parse_address(address)
                m = remote_send.connect(address)
                try:
                    out = m.describe()
                    host, port = getattr(m, 'host', host), getattr(m, 'port', port)
                finally:
                    m.close()
                where = machine_scan.address_of({'address': host}, port)
                game = machine_scan.game_of(out)
                pad_ssh_key.remember_machine(where, pad_ssh_key.host_key(host, port), game,
                                             make_current=where == address or pad_ssh_key.last_address() == address)
                text, kind = ('Connected: the machine runs %s, and lets this computer in.'
                              % (_game_name(game) or 'a game'), 'ok')
                if where != address:
                    text += ' It is at %s now.' % where
            except remote_send.Unreachable as e:
                # PAD-1430: a typed address (no identity to look for) or one the router moved: look over the
                # network for any machine that lets this computer in, and say what was found
                # PAD-1456: the text taken now (``e`` is gone by the time the loop runs a lambda), and the
                # careful pass said too when the quick look finds nothing
                reason, loop = str(e), self.ctx.loop
                loop.post(lambda: self.set(check='%s Looking over your network for it...' % reason))

                def note(count):
                    text = '%s %s' % (reason, _careful_note(count))
                    loop.post(lambda: self.set(check=text))
                loop.post(self._check_by_scan, reason, *self._scan_for_check(note))
                return
            except remote_send.SendError as e:
                text, kind = str(e), 'err'
            except Exception as e:                      # noqa: BLE001 - said, never raised into the UI
                text, kind = 'Could not connect: %s' % e, 'err'
            self.ctx.loop.post(self._checked, text, kind)
        threading.Thread(target=work, daemon=True, name='pad-send-check').start()
        return True

    def _checked(self, text, kind):
        self.set(checking=False, check=text, check_kind=kind)
        self._show_machine()

    @staticmethod
    def _scan_for_check(note=None):
        """``(found, err, report)``: a whole scan, on the Check connection worker."""
        from ...core import machine_scan
        report = {}
        try:
            return machine_scan.scan(report=report, note=note), '', report
        except Exception as e:                          # noqa: BLE001 - said, never raised into the UI
            return [], str(e) or e.__class__.__name__, report

    def _check_by_scan(self, reason, found, err, report):
        """The machine didn't answer at its address: what a scan found instead (PAD-1430)."""
        ours = [r for r in found if r['lets_in']]
        self._scanned(found, err, report)
        if len(ours) == 1:
            pad_ssh_key.select_machine(ours[0]['address'])
            text, kind = ('%s Found %s at %s instead, which lets this computer in, and switched to it.' % (
                reason, _game_name(ours[0].get('game')) or 'your machine', ours[0]['address']), 'ok')
        elif ours:
            text, kind = ('%s Found %d machines that let this computer in (%s): pick the one to use above.' % (
                reason, len(ours), ', '.join(_found_line(r) for r in ours)), 'err')
        else:
            text, kind = '%s %s' % (reason, self.get('scan_note') or ''), 'err'
        self._checked(text.strip(), kind)

    @rpc
    def forget_machine(self):
        from ...core import remote_send
        try:
            host, port = remote_send.parse_address(self.get('address'))
        except remote_send.SendError:
            return False
        pad_ssh_key.forget_host(host, port)
        pad_ssh_key.forget_machine(self.get('address'))
        self.set(check="Forgotten. Find my machine finds it again, with its identity taken afresh.",
                 check_kind='')
        self._show_machine()
        return True

    @rpc
    def send_image(self):
        """Pick any card image and send it to the machine (the full Send when it isn't a build of the card the
        machine runs)."""
        if self.get('running'):
            return False
        fn = self.window.cb.get('on_send_image')
        address = self.get('address')
        if fn is None:
            return False
        if not address:
            compat.messagebox.showinfo('Send to machine', "Enter the machine's network address first.")
            return False
        if _maker(self.mfr) == 'jjp':
            # PAD-1587: a JJP build (an install ISO with its Send record beside it)
            path = self.window.ask_open('send_image', 'Select the JJP build to send to the machine',
                                        filetypes=[('JJP install builds', '*.iso'), ('All files', '*.*')])
        elif _maker(self.mfr) == 'pb':
            # PAD-2157: a Pinball Brothers game update (its Send record beside it)
            path = self.window.ask_open('send_image', 'Select the game update to send to the machine',
                                        filetypes=[('Game updates', '*.upd'), ('All files', '*.*')])
        elif _maker(self.mfr) == 'bof':
            # PAD-2157: a Barrels of Fun game update (its Send record beside it)
            path = self.window.ask_open('send_image', 'Select the game update to send to the machine',
                                        filetypes=[('Game updates', '*.fun'), ('All files', '*.*')])
        elif _maker(self.mfr) == 'spooky':
            # PAD-2157: a Spooky game update (its Send record beside it)
            path = self.window.ask_open('send_image', 'Select the game update to send to the machine',
                                        filetypes=[('Game updates', '*.scooby *.beetlejuice *.ed *.looney *.pkg'),
                                                   ('All files', '*.*')])
        elif _maker(self.mfr) == 'ap':
            # PAD-2157: an American Pinball game update (its Send record beside it)
            path = self.window.ask_open('send_image', 'Select the game update to send to the machine',
                                        filetypes=[('Game updates', '*.pkg'), ('All files', '*.*')])
        elif _maker(self.mfr) == 'dp':
            # PAD-2157: a Dutch Pinball game update (its Send record beside it)
            path = self.window.ask_open('send_image', 'Select the game update to send to the machine',
                                        filetypes=[('Game updates', '*.zip'), ('All files', '*.*')])
        else:
            path = self.window.ask_open('send_image', 'Select the card image to send to the machine',
                                        filetypes=[('SD card images', '*.raw *.img'), ('All files', '*.*')])
        if not path:
            return False
        return self._send_picked(path, address, fn)

    def send_card(self, path, address):
        """PAD-2443: send the card image at *path*, downloaded from Stern on My machines, to the machine at
        *address*: the same questions as a picked one, and that Stern's files take the place of changed ones."""
        fn = self.window.cb.get('on_send_image')
        if fn is None or self.get('running'):
            return False
        return self._send_picked(path, address, fn, stock=True)

    def _send_picked(self, path, address, fn, stock=False):
        game = self.get('machine_game')
        which = ('%s (at %s)' % (game, address)) if game else ('the machine at %s' % address)
        # Simon (2026-11-27): "whatever they write it must be possible to change it to anything else" - a Send that
        # changes what kind of card the machine runs (deleting its games, or laying the card out for a multi-boot
        # image) asks that instead
        if _maker(self.mfr) not in BY_INSTALL:
            from ...core import remote_send
            try:
                machine = remote_send.connect(address)
                try:
                    ask = remote_send.replace_question(path, machine)
                finally:
                    machine.close()
            except remote_send.SendError as e:
                compat.messagebox.showerror('Send to machine', str(e))
                return False
            if ask:
                if stock:
                    ask += '\n\n' + STOCK_REPLACES
                if not compat.messagebox.askyesno('Send to machine', ask, icon='warning'):
                    return False
                fn(path, address, replace_menu_card=True)
                return True
        if not compat.messagebox.askyesno(
                'Send to machine',
                "Make %s run %s?\n\nA game being played on it ends: its screen shows PAD updating it until "
                "it is done. Only the files that differ are copied. The machine's own "
                'settings, audits and high scores stay as they are. If the image is another version or card, '
                'the machine restarts when it is done; leave it switched on until then.%s'
                % (which, os.path.basename(path), '\n\n' + STOCK_REPLACES if stock else ''), icon='warning'):
            return False
        fn(path, address)
        return True

    # ------------------------------------------------------------------ PAD-1467: the machine's own screen
    # David: "the remote screenshot feature is actually really useful. can we build that into the network tab
    # too?" and "or even if we can do a 'screen share' live feed that would be killer" (core/machine_screen.py)
    def _screen_file(self):
        import tempfile
        folder = os.path.join(tempfile.gettempdir(), 'pad-webui-screen')
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, 'machine-screen.png')

    def _screen_shown(self, png, width, height, note):
        """A picture to show and to save: written where the page can load it, and said."""
        self._screen_png = png
        path = self._screen_file()
        try:
            with open(path, 'wb') as f:
                f.write(png)
        except OSError as e:
            self.set(screen_busy=False, screen_note='The picture could not be shown: %s' % e, screen_kind='err')
            return
        self.set(screen_busy=False, screen_path=path, screen_seq=int(self.get('screen_seq') or 0) + 1,
                 screen_note='%s (%d x %d).' % (note, width, height), screen_kind='ok')

    @rpc
    def capture_screen(self):
        """One picture of what the machine's screen shows now, on a worker."""
        if self.get('screen_busy') or self.get('screen_live') or not self.get('address'):
            return False
        address = self.get('address')
        self.set(screen_busy=True, screen_note='Reading the machine\'s screen...', screen_kind='')

        def work():
            import time as _time
            from ...core import remote_send
            try:
                m = remote_send.connect(address)
                try:
                    png, w, h = machine_screen.capture(m)
                finally:
                    m.close()
            except (machine_screen.ScreenError, remote_send.SendError) as e:
                text = str(e)
                self.ctx.loop.post(lambda: self.set(screen_busy=False, screen_note=text, screen_kind='err'))
                return
            except Exception as e:                      # noqa: BLE001 - said, never raised into the UI
                text = "Could not read the machine's screen: %s" % e
                self.ctx.loop.post(lambda: self.set(screen_busy=False, screen_note=text, screen_kind='err'))
                return
            self.ctx.loop.post(self._screen_shown, png, w, h, 'Captured at %s' % _time.strftime('%H:%M:%S'))
        threading.Thread(target=work, daemon=True, name='pad-screen-capture').start()
        return True

    @rpc
    def save_screen(self):
        """Save the picture on show (during a live view, the frame of that moment) as a PNG."""
        png = getattr(self, '_screen_png', None)
        live = getattr(self, '_live', None)
        if self.get('screen_live') and live and live.get('raw'):
            png = self._live_png(live) or png           # else the last captured picture is kept
        if not png:
            return False
        import time as _time
        path = self.window.ask_save('machine_screen', "Save the picture of the machine's screen",
                                    initialfile='machine-screen-%s.png' % _time.strftime('%Y%m%d-%H%M%S'),
                                    defaultextension='.png', filetypes=[('PNG picture', '*.png')])
        if not path:
            return False
        try:
            with open(path, 'wb') as f:
                f.write(png)
        except OSError as e:
            self.set(screen_note='The picture could not be saved: %s' % e, screen_kind='err')
            return False
        self.set(screen_note='Saved to %s.' % path, screen_kind='ok')
        return True

    def live_frame(self, seq, timeout):
        """For the page server's ``/screen``: ``(seq, jpeg)`` of a frame newer than *seq*, ``(seq, None)`` when
        none came within *timeout*, ``None`` once the live view has ended."""
        live = getattr(self, '_live', None)
        if not live or 'app' not in live['users']:
            return None
        with live['cond']:
            if live['seq'] == seq and not live['done']:
                live['cond'].wait(timeout)
            if live['done']:
                return None
            if live['seq'] == seq:
                return seq, None
            return live['seq'], live['jpeg']

    @rpc
    def start_live(self):
        """The machine's screen, live, until Stop (or this tab is left, or the machine's side ends)."""
        if self.get('screen_busy') or self.get('screen_live') or not self.get('address') or self.get('running'):
            return False
        self.set(screen_live=True, screen_live_id=int(self.get('screen_live_id') or 0) + 1,
                 screen_note='Connecting...', screen_kind='', screen_rate='')
        self._live_for('app')
        return True

    # PAD-2292: the app's own page and the phone page watch the same live view: the machine sends its screen once
    def _live_for(self, user):
        """The live view of the machine's screen with *user* ('app' or 'phone') watching it too: the one that is
        running, else a new one."""
        live, address = getattr(self, '_live', None), self.get('address')
        if live and not live['stop'] and not live['done'] and live['address'] == address:
            live['users'].add(user)
            return live
        live = self._live = dict(cond=threading.Condition(), seq=0, jpeg=None, raw=None, geo=None, done=False,
                                 stop=False, machine=None, address=address, users={user}, why='')
        self._live_run(live)
        return live

    def _live_png(self, live):
        """The live view's picture of this moment as a PNG, or None. PAD-2503: where the machine sends small pictures,
        the live view's own thread reads a whole one between two of them."""
        with live['cond']:
            if live.get('small') and not live['done'] and not live['stop']:
                live['whole'], live['want'] = None, True
                live['cond'].wait_for(lambda: not live['want'] or live['done'], 4.0)
            got = live.get('whole') or (live['raw'], live['geo'])
        try:
            return machine_screen.encode(*got)
        except Exception:                               # noqa: BLE001 - no picture to keep
            return None

    def _live_drop(self, live, user):
        """*user* stopped watching; with nobody left the live view ends."""
        live['users'].discard(user)
        if not live['users']:
            live['stop'] = True

    def _live_note(self, live, note):
        if self.get('screen_live') and 'app' in live['users']:
            self.set(screen_note=note)

    def _live_run(self, live):
        address = live['address']

        def work():
            import time as _time
            from ...core import remote_send
            text, kind, last = 'Live view stopped.', 'ok', None
            m = view = None
            try:
                m = remote_send.connect(address)
                live['machine'] = m          # a button pressed during the live view uses its connection
                view = machine_screen.LiveView(m)
                live['small'] = view.small
                how = ('plain connection' if view.plain else
                       'encrypted connection' if view.small else 'encrypted connection, slower')
                stamps, said = [], 0.0
                for raw in view.frames():
                    if live['stop'] or live.get('want'):
                        try:
                            live['whole'] = view.full()
                        except machine_screen.ScreenError:
                            live['whole'] = None        # the small one is kept
                        with live['cond']:
                            live['want'] = False
                            live['cond'].notify_all()
                    if live['stop']:
                        break
                    jpeg = machine_screen.encode(raw, view.geo, 'JPEG')
                    rec = live.get('rec')
                    if rec is not None and len(rec) < 1800 and _time.monotonic() - live.get('rec_t', 0) < 300:
                        rec.append((_time.monotonic(), jpeg))
                    with live['cond']:
                        live['jpeg'], live['raw'], live['geo'] = jpeg, raw, view.geo
                        live['seq'] += 1
                        live['cond'].notify_all()
                    last = raw
                    now = _time.monotonic()
                    stamps = [t for t in stamps if now - t <= 4.0] + [now]
                    if now - said > 2.0:
                        said = now
                        note = 'Live: %.1f frames a second (%s).' % (machine_screen.frame_rate(stamps, now), how)
                        self.ctx.loop.post(self._live_note, live, note)
                else:
                    text = "Live view ended: the machine stopped sending its screen."
            except (machine_screen.ScreenError, remote_send.SendError) as e:
                text, kind = str(e), 'err'
            except Exception as e:                      # noqa: BLE001 - said, never raised into the UI
                text, kind = 'Live view stopped: %s' % e, 'err'
            finally:
                live['machine'] = None
                for thing in (view, m):
                    try:
                        if thing is not None:
                            thing.close()
                    except Exception:                   # noqa: BLE001
                        pass
                with live['cond']:
                    live['why'] = '' if live['stop'] else text      # what a phone is told
                    live['done'] = True
                    live['cond'].notify_all()
            png = None
            if last is not None:
                try:
                    if live['stop'] and live.get('whole'):
                        last, live['geo'] = live['whole']
                    png = machine_screen.encode(last, live['geo'])
                except Exception:                       # noqa: BLE001
                    png = None
            self.ctx.loop.post(self._live_ended, live, text, kind, png)
        threading.Thread(target=work, daemon=True, name='pad-screen-live').start()

    def _live_ended(self, live, text, kind, png):
        if getattr(self, '_live', None) is live:
            self._live = None
        if 'app' in live['users']:
            self._live_ended_here(live, text, kind, png)

    def _live_ended_here(self, live, text, kind, png):
        """The app's own live view is over (a phone may still be watching the same one)."""
        live['users'].discard('app')
        if live.get('rec'):
            self._last_rec = live.pop('rec')     # a recording outlives its live view until it is saved
        self.set(screen_live=False)
        if png and live.get('geo'):
            self._screen_shown(png, live['geo']['width'], live['geo']['height'],
                               text.rstrip('.') + '; the last frame is kept')
            if kind == 'err':
                self.set(screen_kind='err')
        else:
            self.set(screen_note=text, screen_kind=kind)

    @rpc
    def stop_live(self):
        live = getattr(self, '_live', None)
        if not live:
            return False
        if 'phone' not in live.get('users', ()):
            live['stop'] = True
        elif 'app' in live['users']:
            png = self._live_png(live) if live['raw'] else None
            self._live_ended_here(live, 'Live view stopped.', 'ok', png)
        return True

    # ------------------------------------------------------------------ PAD-1791: the Machine health page
    # David: "Machine health page: live switches, coils, boards and numbers" (core/machine_health.py). The machine
    # (or an emulator rig's game) streams its flight recorder and a few numbers only while the page is open.
    def _health_choices(self):
        from ...core import machine_health
        out = []
        address = self.get('address')
        if address:
            out.append({'id': 'machine', 'label': '%s at %s' % (self.get('machine_game') or 'Your machine', address)})
        # parity: only a Stern rig's game writes down what the page follows on the emulator
        if _maker(self.mfr) not in ('', 'stern'):
            return out, []
        try:
            runs = machine_health.rig_runs()
        except Exception:                               # noqa: BLE001 - no rigs, the machine only
            runs = []
        for r in runs:
            # parity: dispatch, Spike 3 rigs number their slots on their own
            if r.get('emu') == 'spike3':                # PAD-2147: Spike 3 rigs number their slots on their own
                out.append({'id': 'rig:spike3:%d' % r['slot'],
                            'label': 'Spike 3 emulator rig %d (%s)' % (r['slot'], r['game'])})
            else:
                out.append({'id': 'rig:%d' % r['slot'], 'label': 'Emulator rig %d (%s)' % (r['slot'], r['game'])})
        return out, runs

    @rpc
    def open_health(self, target=None, inline=False):
        """Open the Machine health page, following *target*: ``'machine'`` (the picked machine) or ``'rig:N'``
        (the emulator's game on rig N); none given, the first there is.  *inline*: shown in My machines'
        slide-out (Simon, 2026-12-13), so this tab does not draw its own page over it."""
        choices, runs = self._health_choices()
        ids = [c['id'] for c in choices]
        if target not in ids:
            target = ids[0] if ids else ''
        rigs = _maker(self.mfr) in ('', 'stern')             # parity: dispatch, the rigs listed are Stern's
        self.set(health_open=True, health_inline=bool(inline), health_choices=choices, health_target=target,
                 health_pf=None, health=None,
                 health_note='' if target else 'There is nothing to follow yet. Pick a machine on this tab%s.'
                 % (', or start a game on the emulator' if rigs else ''))
        self._health_start(target, runs)
        return True

    @rpc
    def health_refresh_choices(self):
        choices, _ = self._health_choices()
        self.set(health_choices=choices)
        return True

    @rpc
    def close_health(self):
        """Close the page: the stream stops and the machine is left as it was."""
        self._health_stop()
        if self.get('health_open'):
            self.set(health_open=False)
        return True

    def _health_stop(self):
        run = getattr(self, '_health', None)
        self._health = None
        if run:
            run['stop'] = True
            src = run.get('src')
            if src is not None:
                th = threading.Thread(target=src.stop, daemon=True, name='pad-health-stop')
                th.start()
                # 2026-12-13 (My machines' Machine health tab): the old view's stop kills whatever the machine's pid
                # file names - a new view started before it ran was killed with it ("The stream ended"). The next
                # start waits for it (_health_start).
                self._health_stopping = th

    def _health_start(self, target, runs):
        from ...core import machine_health
        self._health_stop()
        if not target:
            return
        state = machine_health.HealthState(names_for=lambda title: machine_health.names_for_title(title, runs))
        from ...core import maker_health
        if _maker(self.mfr) in maker_health.LOGS:       # so the page has its maker's cards while it still connects
            state.follow_maker(_maker(self.mfr))
        run = {'stop': False, 'src': None, 'state': state, 'target': target}
        self._health = run
        address = self.get('address')
        log = getattr(self.ctx, 'log', None)

        def say(text, kind='info'):
            if log is not None:
                try:
                    log(text, kind)
                except Exception:                       # noqa: BLE001 - a log line is never worth a crash
                    pass

        stopping = getattr(self, '_health_stopping', None)

        def work():
            if stopping is not None:
                stopping.join(25)       # the old view's stop first: it kills what the pid file names
            try:
                if target.startswith('rig:spike3:'):
                    slot = int(target[len('rig:spike3:'):])
                    # parity: dispatch, Spike 3 rigs number their slots on their own
                    s3run = next((r for r in runs if r.get('emu') == 'spike3' and r['slot'] == slot), {})
                    src = machine_health.RigSource(slot, state, log=say, distro=s3run.get('distro') or None,
                                                   emu='spike3', record=s3run.get('record', ''),
                                                   top=s3run.get('pid', 0))
                elif target.startswith('rig:'):
                    slot = int(target[4:])
                    distro = next((r.get('distro') for r in runs if r['slot'] == slot and r.get('emu', 'spike2') ==
                                   'spike2'), None) or None
                    src = machine_health.RigSource(slot, state, log=say, distro=distro)
                else:
                    src = machine_health.RemoteSource(address, state, log=say)
            except Exception as e:                      # noqa: BLE001 - said on the page
                with state._lock:
                    state.state, state.note = 'failed', "Couldn't reach it: %s" % (str(e) or type(e).__name__)
                src = None
            if src is not None:
                run['src'] = src
                if run['stop']:
                    src.stop()
                    return
                try:
                    src.start()
                except Exception as e:                  # noqa: BLE001
                    with state._lock:
                        state.state, state.note = 'failed', "Couldn't start following it: %s" % e
            title_done = None
            while not run['stop']:
                snap = state.snapshot(events=250)
                if snap['title'] and snap['title'] != title_done:
                    title_done = snap['title']
                    pf = machine_health.playfield(machine_health.tables_dir(title_done, runs), width=300)
                    self.ctx.loop.post(lambda pf=pf: getattr(self, '_health', None) is run and self.set(health_pf=pf))
                self.ctx.loop.post(lambda snap=snap: getattr(self, '_health', None) is run and self.set(health=snap))
                time.sleep(0.25)
        threading.Thread(target=work, daemon=True, name='pad-health').start()

    # ------------------------------------------------------------------ PAD-1793: Check this machine
    # David: "be able to diagnose effortlessly if there is an issue with any custom software mod or otherwise"
    # (core/machine_check.py): rules over the recorded games, crash records and health numbers, each finding saying
    # whose it most likely is (PAD's, the game's or the machine's).
    def _check_choices(self):
        """What can be checked: ``(choices, emulator runs, the maker whose machine it is, '' for a Stern)``."""
        from ...core import machine_history
        address = self.get('address')
        maker = _maker(self.mfr)
        if address:
            maker = machine_history.state(machine_history.id_for_address(address)).get('maker') or maker
        if maker == 'stern' or not machine_check.offered(maker):    # parity: dispatch, the rigs listed are Stern's
            choices, runs = self._health_choices()
            maker = ''
        else:
            choices, runs = [], []
            if address:
                choices.append({'id': 'machine', 'label': '%s at %s' % (self.get('machine_game') or 'Your machine',
                                                                        address)})
        if address:
            choices.append({'id': 'history', 'label': 'The games this computer collected'})
        return choices, runs, maker

    @rpc
    def open_check(self, target=None):
        """Check *target*: ``'machine'`` (the picked machine: its new games collected first), ``'rig:N'`` (the
        emulator's game on rig N) or ``'history'`` (only what this computer collected); none given, the first."""
        choices, runs, maker = self._check_choices()
        ids = [c['id'] for c in choices]
        if target not in ids:
            target = ids[0] if ids else ''
        self.set(check_open=True, check_choices=choices, check_target=target, check_maker=maker,
                 check={'busy': '', 'error': '' if target else
                        'There is nothing to check yet. Pick a machine on this tab%s.' % (
                            '' if maker else ', or start a game on the emulator')})
        if target:
            self._check_run(target, runs, maker)
        return True

    @rpc
    def check_zip(self, path=None):
        """Check a logs zip (Save the logs makes one): *path*, or one picked here."""
        if not path:
            path = self.window.ask_open('machine_logs', 'Check a logs zip', filetypes=[('Zip file', '*.zip')])
        if not path:
            return False
        choices, runs, maker = self._check_choices()
        choices.append({'id': 'zip', 'label': os.path.basename(path)})
        self.set(check_open=True, check_choices=choices, check_target='zip', check_maker=maker,
                 check={'busy': '', 'error': ''})
        self._check_run('zip', runs, maker, zip_path=path)
        return True

    @rpc
    def close_check(self):
        self._check_job = None
        if self.get('check_open'):
            self.set(check_open=False)
        return True

    def _check_run(self, target, runs, maker='', zip_path=None):
        from ...core import machine_check, machine_health
        job = object()
        self._check_job = job
        address = self.get('address')
        # PAD-2560: each check's row, dark until it has run; a new run number starts the page's lamps over
        self._check_runs = getattr(self, '_check_runs', 0) + 1
        run_no, rows = self._check_runs, machine_check.waiting(maker)

        def busy(text):
            return {'busy': text, 'error': '', 'run': run_no, 'checks': [dict(r) for r in rows]}

        def finished(row):
            rows[next(i for i, r in enumerate(rows) if r['id'] == row['id'])] = row
            now = busy('Checking…')
            self.ctx.loop.post(lambda: getattr(self, '_check_job', None) is job and self.set(check=now))
        self.set(check=busy('Reading the recorded games…'))

        def names_for(title):
            return machine_health.names_for_title(title, runs)

        def progress(done, steps, name=''):
            text = "Copying the machine's new games: %d of %d" % (min(done + 1, steps), steps)
            self.ctx.loop.post(lambda: getattr(self, '_check_job', None) is job and self.set(check=busy(text)))

        def work():
            mid = None
            try:
                if target == 'zip':
                    ev = machine_check.evidence_from_zip(zip_path, names_for)
                elif target.startswith('rig:'):
                    # PAD-2147: a Spike 3 rig ('rig:spike3:N') keeps its game's /dump in connectivity.up
                    s3 = target.startswith('rig:spike3:')
                    slot = int(target.rsplit(':', 1)[1])
                    # parity: dispatch, Spike 3 rigs number their slots on their own
                    r = next((r for r in runs if r['slot'] == slot and (r.get('emu') == 'spike3') == s3), None)
                    if not r or not r.get('root') or not r.get('distro'):
                        raise machine_check.CheckError('That emulator rig has stopped.')
                    # parity: dispatch, Spike 3 rigs write their own connectivity file
                    root = r['root'].rstrip('/') + ('/connectivity.up' if s3 else '')
                    ev = machine_check.evidence_from_dir(machine_health._win_path(r['distro'], root),
                                                         source='emulator rig %d' % slot, names_for=names_for,
                                                         emulated=True)
                else:
                    from ...core import machine_history, remote_send
                    mid = machine_history.id_for_address(address)
                    if target == 'history':
                        ev = machine_check.evidence_from_history(mid, names_for)
                    else:
                        try:
                            m = remote_send.connect(address)
                        except Exception as e:          # noqa: BLE001 - checks what the PC holds instead
                            ev = machine_check.evidence_from_history(mid, names_for)
                            ev.note = ("Couldn't reach the machine (%s), so the check uses the games this computer "
                                       "collected before." % (str(e) or type(e).__name__))
                        else:
                            try:
                                ev = machine_check.evidence_from_machine(m, mid, names_for, progress=progress)
                            finally:
                                m.close()
                nothing = not ev.games and not ev.crashes and not ev.health
                out = machine_check.run(ev, None if nothing else finished)
                out['run'] = run_no
                if mid and not nothing:
                    self.phone.alerts.seen(mid, out['findings'])            # PAD-2552
                if nothing:
                    out.update(error='There are no recorded games to check yet.', checks=[])
            except machine_check.CheckError as e:
                out = {'error': str(e)}
            except Exception as e:                      # noqa: BLE001 - said on the page
                out = {'error': 'The check did not finish: %s' % (str(e) or type(e).__name__)}
            out['busy'] = ''
            out['when'] = time.strftime('%H:%M')
            self.ctx.loop.post(lambda: getattr(self, '_check_job', None) is job and self.set(check=out))
        threading.Thread(target=work, daemon=True, name='pad-check').start()

    # ------------------------------------------------------------------ PAD-1467: looking after the machine
    # David: "grabbing logs from the machine would be very useful. what else?" ... "make all of these"
    # (core/machine_care.py): status, logs, settings and scores, restart, the mode log
    def _care(self, what, work, ok_text=None):
        """Run ``work(machine)`` on a worker with a connection of its own; its answer (a line to show, or None) or
        the error is said under the Machine care buttons.  One at a time."""
        if self.get('care_busy') or not self.get('address') or self.get('running'):
            return False
        address = self.get('address')
        self.set(care_busy=what, care_note='', care_kind='', care_pct=None)

        def run():
            from ...core import machine_care, remote_send
            text, kind = ok_text or '', 'ok'
            try:
                m = remote_send.connect(address)
                try:
                    said = work(m)
                finally:
                    m.close()
                if said:
                    text = said
            except (machine_care.CareError, remote_send.SendError) as e:
                text, kind = str(e), 'err'
            except Exception as e:                      # noqa: BLE001 - said, never raised into the UI
                text, kind = '%s did not finish: %s' % (what, e), 'err'
            self.ctx.loop.post(lambda: self.set(care_busy='', care_note=text, care_kind=kind, care_pct=None))
        threading.Thread(target=run, daemon=True, name='pad-machine-care').start()
        return True

    def _care_name(self, what):
        from ...core import machine_care
        return machine_care.file_stem(self.get('machine_game_key') or self.get('machine_game') or 'machine', what)

    @rpc
    def machine_status(self):
        def work(m):
            from ...core import machine_care
            rows = machine_care.status(m)
            self.ctx.loop.post(lambda: self.set(care_status=[list(r) for r in rows]))
            self._buttons_look(m)
            return 'Read from the machine at %s.' % time.strftime('%H:%M:%S')
        return self._care('Reading the status', work)

    @rpc
    def grab_logs(self):
        if self.get('care_busy') or not self.get('address'):
            return False
        path = self.window.ask_save('machine_logs', "Save the machine's logs", initialfile=self._care_name('logs') + '.zip',
                                    defaultextension='.zip', filetypes=[('Zip file', '*.zip')])
        if not path:
            return False

        span = self.get('hist_span') or 'all'
        self._grab_now = False

        def work(m):
            from ...core import machine_care

            def said(game, seconds):                    # PAD-1827: a game in play is waited for, so all of it is in
                self.ctx.loop.post(lambda: self.set(care_busy='Waiting for the game to end',
                                                    care_wait='A game is being played (for %d min). The logs are '
                                                              'grabbed when it ends, so the whole game is in '
                                                              'them.' % (seconds // 60)))
            try:
                ended = machine_care.wait_for_game_over(m, said, lambda: self._grab_now)
            finally:
                self.ctx.loop.post(lambda: self.set(care_wait=''))
            if ended != 'none':
                self.ctx.loop.post(lambda: self.set(care_busy='Collecting the logs'))
            files, size = machine_care.grab_logs(m, path, history=span)
            done = 'Saved %d files (%s) to %s.' % (files, machine_care._human(size), path)
            if ended == 'over':
                return 'The game ended. ' + done
            if ended in ('skipped', 'timeout'):
                return done + ' The game was still being played, so its ball in play is not in the logs.'
            return done
        return self._care('Collecting the logs', work)

    @rpc
    def grab_now(self):
        """PAD-1827: stop waiting for the game to end and grab the logs now."""
        if not self.get('care_wait'):
            return False
        self._grab_now = True
        return True

    # ------------------------------------------------------------------ PAD-1790: the machine's game history
    # the machine records every game itself (/dump/pad_history); the app collects it (core/machine_history.py)
    @rpc
    def history_load(self):
        """Show what this computer holds of the machine at the address (no login: read from the PC's copy)."""
        address = self.get('address')
        if not address:
            self.set(hist=None)
            return False

        def run():
            try:
                from ...core import machine_cloud, machine_history
                mid = machine_history.id_for_address(address)
                if machine_history.state(mid).get('cloud_on'):
                    try:
                        machine_cloud.fetch(mid)                # PAD-1794: what it sent since the last look
                    except Exception:                           # noqa: BLE001 - the PC's copy shows anyway
                        pass
                hist = _history_view(address)
            except Exception as e:                      # noqa: BLE001 - said, never raised into the UI
                hist = {'summary': "Couldn't read this computer's copy: %s" % e, 'rows': []}
            self.ctx.loop.post(lambda: self.set(hist=hist))
        threading.Thread(target=run, daemon=True, name='pad-machine-history').start()
        return True

    @rpc
    def history_span(self, span):
        from ...core import machine_history
        if span in machine_history.SPANS:
            self.set(hist_span=span)
            return True
        return False

    @rpc
    def history_collect(self):
        from ...core import machine_history
        address = self.get('address')
        game = self.get('machine_game_key') or ''
        cap = machine_history.cap_of(getattr(self.app, '_settings', None))

        def work(m):
            if not machine_history.records(m):
                return "This machine's games can't be recorded."
            res = machine_history.collect(m, cap_mb=cap, game=game,
                                          progress=self._care_progress)
            self.ctx.loop.post(lambda: self.set(hist=_history_view(address)))
            if not res['look']['recorder']:
                return machine_history.no_recorder(m)
            got = machine_history.said(res, 'the machine') or 'No new games since the last collect.'
            if res['look']['off']:
                got += ' Recording is off on the machine.'
            return got
        return self._care('Collecting the game history', work)

    @rpc
    def history_recording(self, on):
        address = self.get('address')

        def work(m):
            from ...core import machine_history
            machine_history.set_recording(m, bool(on))
            self.ctx.loop.post(lambda: self.set(hist=_history_view(address)))
            if machine_history.machine_kind(m) != 'stern':    # parity: dispatch, each recorder's own words
                return ('The machine records its games again from the next time the game starts up.' if on else
                        'The machine stops recording its games from the next time the game starts up. Restart the '
                        'game to stop now.')
            return ('The machine records its games again.' if on else
                    'The machine stops recording its games. It still keeps its crash records.')
        return self._care('Turning recording %s' % ('on' if on else 'off'), work)

    @rpc
    def history_wipe(self):
        if self.get('care_busy') or not self.get('address'):
            return False
        from ...core import machine_history
        address = self.get('address')
        maker = machine_history.state(machine_history.id_for_address(address)).get('maker') or 'stern'
        # parity: dispatch, only Stern's recorder starts a new file in the middle of a game
        playing = 'is recorded again from now' if maker == 'stern' else 'is not recorded; the next one is'
        if not compat.messagebox.askyesno(
                'Wipe the game history',
                "Delete every recorded game, on the machine and on this computer?\n\nThe game goes on; a game "
                "being played %s. This can't be undone." % playing, icon='warning'):
            return False

        def work(m):
            on_machine, on_pc = machine_history.wipe(m)
            self.ctx.loop.post(lambda: self.set(hist=_history_view(address)))
            if maker != 'stern':    # parity: dispatch, one trace file holds many of the other makers' games
                return 'Deleted the game history: %d games on the machine, %d on this computer.' % (on_machine, on_pc)
            return 'Deleted the game history: %d files on the machine, %d on this computer.' % (on_machine, on_pc)
        return self._care('Wiping the game history', work)

    # PAD-1794: the machine sends its own crash reports (core/machine_cloud.py)
    @rpc
    def cloud_set(self, on, share=False):
        """Turn the machine's own reports on (after the notice of what it sends) or off (its reports deleted)."""
        if self.get('care_busy') or not self.get('address'):
            return False
        if on and not compat.messagebox.askyesno(
                'Let the machine send its crash reports',
                "The machine will send PAD's server a report when the game crashes or stops responding, and one "
                "health line a day (how long it has been on, how busy it is). Only this computer can read them, "
                "and the server deletes them after 30 days.\n\nNothing else is sent: no recorded games, no Wi-Fi "
                "names, no addresses, no initials. The machine sends at the lowest priority, so the game never "
                "waits for it.\n\nTurn it on?"):
            return False
        if not on and not compat.messagebox.askyesno(
                'Stop the machine sending reports',
                'The machine stops sending reports, and the ones it sent are deleted from the server and from this '
                'computer.\n\nStop sending?'):
            return False
        address = self.get('address')

        def work(m):
            from ...core import machine_cloud
            if on:
                mid = machine_cloud.turn_on(m, share=bool(share))
                self._cloud_note(mid, m)
                said = ('The machine now sends its crash reports to PAD\'s server, even when this app is closed. '
                        'They show here.')
            else:
                machine_cloud.turn_off(m)
                said = 'The machine no longer sends reports. The ones it sent are deleted.'
            self.ctx.loop.post(lambda: self.set(hist=_history_view(address)))
            return said
        return self._care('Turning the machine\'s own reports %s' % ('on' if on else 'off'), work)

    @rpc
    def cloud_share(self, share):
        """Share crashes with the maker of the mode that crashed (the machine stays anonymous), or stop."""
        address = self.get('address')

        def work(m):
            from ...core import machine_cloud
            mid = machine_cloud.turn_on(m, share=bool(share))
            self._cloud_note(mid, m)
            self.ctx.loop.post(lambda: self.set(hist=_history_view(address)))
            return ("Crashes in a shared mode now also go to the mode's maker, with no sign of which machine."
                    if share else "Crashes are no longer shared with the modes' makers.")
        return self._care('Changing who sees the crashes', work)

    @rpc
    def cloud_send(self):
        """Send now: one pass on the machine, then this computer reads what arrived."""
        address = self.get('address')

        def work(m):
            from ...core import machine_cloud
            last = machine_cloud.send_now(m)
            mid = self._cloud_note(m=m)
            try:
                machine_cloud.fetch(mid)
            except (machine_cloud.CloudError, OSError, ValueError):
                pass
            self.ctx.loop.post(lambda: self.set(hist=_history_view(address)))
            if last and last['ok'] and not last['count']:
                return 'The machine had nothing new to send.'
            return machine_cloud.last_words(last)
        return self._care('Sending the reports now', work)

    @rpc
    def cloud_fetch(self):
        """Read what the machine sent from PAD's server (no login to the machine)."""
        address = self.get('address')
        if not address or self.get('cloud_busy'):
            return False
        self.set(cloud_busy=True)

        def run():
            from ...core import machine_cloud, machine_history
            note, kind = '', 'ok'
            try:
                new = machine_cloud.fetch(machine_history.id_for_address(address))
                note = ('%d new report%s from the machine.' % (new, '' if new == 1 else 's') if new
                        else 'Nothing new from the machine.')
            except Exception as e:                      # noqa: BLE001 - said, never raised into the UI
                note, kind = "Couldn't read the machine's reports: %s" % e, 'err'
            hist = _history_view(address)
            self.ctx.loop.post(lambda: self.set(hist=hist, cloud_busy=False, care_note=note, care_kind=kind))
        threading.Thread(target=run, daemon=True, name='pad-machine-cloud').start()
        return True

    @staticmethod
    def _cloud_note(mid=None, m=None):
        """Keep the card's last try in the machine's state, for History (read with the machine connected)."""
        from ...core import machine_cloud, machine_history
        mid = mid or machine_history.id_of(m)
        st = machine_cloud.card_state(m)
        last = st.get('last')
        machine_history._note(mid, cloud_on=st['on'], cloud_share=st['share'],
                              cloud_last=('%d %s %d %s' % (last['at'], 'sent' if last['ok'] else 'failed',
                                                           last['count'], last['why']) if last else ''))
        return mid

    @rpc
    def history_open(self):
        from ...core import machine_history
        from ..shellx_common import reveal
        address = self.get('address')
        if not address:
            return False
        path = machine_history.folder(machine_history.id_for_address(address))
        os.makedirs(path, exist_ok=True)
        reveal(path)
        return True

    # ------------------------------------------------------------------ PAD-1792: a recorded game as a timeline
    # core/game_timeline.py reads a game from this computer's copy of the history or from a logs zip; the page
    # (static/js/tabs/game_timeline.js) draws it. ``tl``: {open, games, sel, page, busy, why, focus}
    _tl_asked = None

    def _tl_set(self, **kw):
        tl = dict(self.get('tl') or {})
        tl.update(kw)
        self.set(tl=tl)

    def _tl_load(self, read, focus=None, want=None):
        """Open the page and read the source in a thread: *read* returns a game_timeline.Bundle. *want*: the
        history file whose game is shown first; else the latest game."""
        from ...core import game_timeline as T
        self._tl_bundle = None
        self._tl = None
        self._tl_asked = asked = object()                # a page closed, or another opened, while this reads
        self._tl_set(open=True, games=[], sel='', page=None, busy=True, why='Reading the game…', focus=focus or '')

        def run():
            try:
                b = read()
                gl = T.games(b)
                why = '' if gl else 'These logs hold no recorded game.'
            except T.TimelineError as e:
                b, gl, why = None, [], str(e)
            except Exception as e:                      # noqa: BLE001 - said, never raised into the UI
                b, gl, why = None, [], "Couldn't read the game: %s" % e
            self.ctx.loop.post(lambda: self._tl_asked is asked and self._tl_read(b, gl, why, want))
        threading.Thread(target=run, daemon=True, name='pad-game-timeline').start()
        return True

    def _tl_read(self, bundle, gl, why, want):
        self._tl_bundle = bundle
        self._tl_set(games=[{'key': g['key'], 'label': g['label']} for g in gl], why=why, busy=False)
        if gl:
            key = gl[-1]['key']
            if want and bundle is not None and want in bundle.history:
                from ...core import game_timeline as T
                key = T.key_of_file(gl, want) or key
            self.timeline_pick(key)

    @rpc
    def timeline_open_history(self, name):
        """Open the game in history file *name* of the picked machine."""
        from ...core import machine_history
        address = self.get('address')
        if not address or not name:
            return False
        return self.timeline_open(machine_history.id_for_address(address), name)

    @rpc
    def timeline_open(self, mid, name, focus=None):
        """Open the game in history file *name* of machine *mid* (this computer's copy). *focus*: a mode name the
        page finds first (a mode's page in the mode maker opens it so)."""
        from ...core import game_timeline as T, machine_history
        return self._tl_load(lambda: T.from_history(mid, name, machine_history.folder(mid)), focus, want=name)

    @rpc
    def timeline_open_zip(self, path=None):
        """Open a logs zip (Grab logs makes one, on any computer)."""
        from ...core import game_timeline as T
        path = path or self.window.ask_open('timeline_zip', 'Open a logs zip',
                                            [('Logs zip', '*.zip'), ('All files', '*.*')])
        if not path:
            return False
        path = os.path.normpath(path)
        return self._tl_load(lambda: T.from_zip(path))

    @rpc
    def timeline_open_emulator(self):
        """Open the games the emulator recorded on this computer, every rig's (PAD-2353), the newest first shown."""
        from ...core import game_timeline as T
        return self._tl_load(lambda: T.from_rigs(self._rig_games()))

    @staticmethod
    def _rig_games():
        """The zip tools/spike2_emu/rec_games.sh makes of what the rigs recorded, b"" when there is no emulator."""
        from .. import emulate_core as E
        if not E.rig_available():
            return b''
        try:
            return subprocess.run(E.rig_cmd('rec_games.sh'), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, timeout=90, creationflags=E._CREATE_FLAGS).stdout
        except (OSError, subprocess.TimeoutExpired):
            return b''

    @rpc
    def timeline_pick(self, key):
        from ...core import game_timeline as T
        b = getattr(self, '_tl_bundle', None)
        if b is None:
            return False
        self._tl_set(sel=key, busy=True, why='')

        def run():
            try:
                tl, why = T.build(b, key, T.names_of(b, key)), ''
            except T.TimelineError as e:
                tl, why = None, str(e)
            except Exception as e:                      # noqa: BLE001 - said, never raised into the UI
                tl, why = None, "Couldn't make the timeline: %s" % e

            def done():
                if (self.get('tl') or {}).get('sel') != key:
                    return
                self._tl = tl
                self._tl_set(page=T.page_state(tl) if tl else None, why=why, busy=False)
            self.ctx.loop.post(done)
        threading.Thread(target=run, daemon=True, name='pad-game-timeline').start()
        return True

    @rpc
    def timeline_detail(self, index):
        """The longer text of event *index*: a crash record's lines, every number of a health sample."""
        tl = getattr(self, '_tl', None)
        return (tl or {}).get('details', {}).get(int(index), '')

    @rpc
    def timeline_copy(self, lo, hi, lanes=None, find=''):
        """Copy what is shown, as text, for a ticket or a message."""
        from ...core import game_timeline as T
        tl = getattr(self, '_tl', None)
        if not tl:
            return ''
        text = T.export_text(tl, int(lo), int(hi), lanes, find or '')
        self.ctx.bus.publish('clipboard', text=text)
        return text

    @rpc
    def timeline_replay(self):
        """Hand the game to the Emulate tab's replay (PAD-1786): the zip it came from, or a zip of this computer's
        copy of its history files."""
        import tempfile
        from ...core import game_timeline as T
        b, tl = getattr(self, '_tl_bundle', None), getattr(self, '_tl', None)
        emu = self.window.service('emulate')
        if b is None or tl is None or emu is None:
            return False
        path = b.path
        if not path:
            fd, path = tempfile.mkstemp(prefix='pad-game-', suffix='.zip')
            with os.fdopen(fd, 'wb') as f:
                f.write(T.history_zip(T.part_of(b, tl['key'])[0]))
        self.timeline_close()
        self.window.select_tab('emulate')
        emu.mreplay_pick(path, started=tl.get('started'))
        return True

    @rpc
    def timeline_close(self):
        self._tl_bundle = None
        self._tl = None
        self._tl_asked = None
        self.set(tl=None)
        return True

    @rpc
    def stats_open(self):
        """Open the Play statistics tab on the picked machine (PAD-2341)."""
        from ...core import machine_history
        address = self.get('address')
        return bool(address) and self.window.service('playstats').open_machine(
            machine_history.id_for_address(address), address)

    def _care_progress(self, i, n, what):
        pct = int(100 * i / max(1, n))
        self.ctx.loop.post(lambda: self.set(care_pct=pct))

    @rpc
    def backup_settings(self):
        if self.get('care_busy') or not self.get('address'):
            return False
        path = self.window.ask_save('machine_settings', "Save the machine's settings, audits and high scores",
                                    initialfile=self._care_name('settings') + '.zip', defaultextension='.zip',
                                    filetypes=[('Settings backup', '*.zip')])
        if not path:
            return False

        def work(m):
            from ...core import machine_care
            res = machine_care.backup_settings(m, path)
            return 'Saved the settings, audits and high scores of %s (%d files) to %s.' % (
                _game_name(res['game']) or res['game'] or 'the machine', res['files'], path)
        return self._care('Backing up the settings', work)

    @rpc
    def restore_settings(self):
        if self.get('care_busy') or not self.get('address'):
            return False
        path = self.window.ask_open('machine_settings', 'Pick a settings backup to put back on the machine',
                                    filetypes=[('Settings backup', '*.zip'), ('All files', '*.*')])
        if not path:
            return False
        from ...core import machine_backups, machine_care
        try:
            manifest, _raw = machine_care.read_backup(path)
        except machine_care.CareError as e:
            self.set(care_note=str(e), care_kind='err')
            return False
        if not compat.messagebox.askyesno(
                'Restore settings',
                "Put the settings, audits and high scores saved on %s back on the machine?\n\nA game being "
                "played ends: the machine's game is held for a few seconds and starts again. What the machine has "
                'now is replaced; it is kept on the machine once, beside the restored ones.'
                % manifest.get('taken', 'an unknown date'), icon='warning'):
            return False

        def work(m):
            res = machine_care.restore_settings(m, path)
            machine_backups.restored(m, path)
            return 'Put back %d settings files; the game has started again.' % res['files']
        return self._care('Restoring the settings', work)

    # ---- PAD-2715: the machine's high score tables (core/machine_scores.py)
    def _scores_job(self, what, work, done):
        """Run ``work(machine, address)``; the tables it returns are shown, unless another machine is picked by then."""
        address = self.get('address')

        def run(m):
            view = work(m, address)
            view = dict(view, game=_game_name(view['game']) or view['game'])

            def show():
                if self.get('address') == address:
                    self.set(scores=view, scores_undo=bool(self._scores_back.get(address)))
            self.ctx.loop.post(show)
            return done
        return self._care(what, run)

    def _score_line(self, stamp, table, line):
        """The table's name and the line the user pressed, or None when other scores are shown by now."""
        view = self.get('scores')
        if self.get('care_busy') or not view or view['stamp'] != stamp:
            return None
        got = view['tables'][table]
        return got['name'], got['lines'][line]

    def _change_score(self, stamp, table, line, initials, done):
        def work(m, address):
            from ...core import machine_backups
            view, back = machine_scores.change(m, stamp, table, line, initials,
                                               keep=machine_backups.keep_of(
                                                   getattr(getattr(self.window, 'app', None), '_settings', None) or {}))
            self._scores_back.setdefault(address, []).append(back)
            return view
        return self._scores_job('Changing the scores', work, done)

    @rpc
    def scores_read(self):
        """List the machine's high score tables."""
        return self._scores_job('Reading the scores', lambda m, _a: machine_scores.read(m), 'Read the high scores.')

    @rpc
    def score_rename(self, stamp, table, line):
        """Ask for other initials for a line and write them on the machine."""
        got = self._score_line(stamp, table, line)
        if not got:
            return False
        name, row = got
        now, team = '/'.join(row['initials']), len(row['initials']) > 1
        ask = '%s, %s, %s.\n\n%s\n\n%s' % (
            name, now, format(row['score'], ','),
            'Type the %d players with / between them, 1 to 3 letters or digits each.' % len(row['initials']) if team
            else 'Type 1 to 3 letters or digits.', SCORES_RESTART)
        text = now
        while True:
            text = compat.simpledialog.askstring('Change the initials', ask, initialvalue=text)
            if text is None:
                return False
            initials = machine_scores.typed(text, len(row['initials']))
            if initials:
                break
        if initials == row['initials']:
            return False
        return self._change_score(stamp, table, line, initials, 'Changed %s to %s. The game has started again.'
                                  % (now, '/'.join(initials)))

    @rpc
    def score_remove(self, stamp, table, line):
        """Take a line out of its table on the machine."""
        got = self._score_line(stamp, table, line)
        if not got:
            return False
        name, row = got
        who, more = '/'.join(row['initials']), len(self.get('scores')['tables'][table]['lines']) > 1
        if not compat.messagebox.askyesno(
                'Remove the score', '%s, %s, %s.\n\nRemove it from the machine? %s\n\n%s' % (
                    name, who, format(row['score'], ','),
                    "The scores below it move up and the game's own score fills the last place." if more
                    else "The game's own score takes its place.", SCORES_RESTART), icon='warning'):
            return False
        return self._change_score(stamp, table, line, None, 'Removed %s, %s. The game has started again.'
                                  % (who, format(row['score'], ',')))

    @rpc
    def scores_undo(self):
        """Put back the backup taken before the last change of the scores."""
        backs = self._scores_back.get(self.get('address'))
        if self.get('care_busy') or not backs:
            return False
        if not compat.messagebox.askyesno(
                'Undo the change', "Put back the machine's scores, settings and audits from before the last change?\n\n"
                'Scores and settings made on the machine since then are lost. The game restarts.', icon='warning'):
            return False

        def work(m, _address):
            view = machine_scores.undo(m, backs[-1])
            backs.pop()
            return view
        return self._scores_job('Undoing the change', work, 'The scores are as they were before the change.')

    @rpc
    def play_stock_once(self):
        """PAD-1793: restart the game once with PAD's modes off (core/machine_care.play_stock_once)."""
        if self.get('care_busy') or not self.get('address'):
            return False
        if not compat.messagebox.askyesno("Play one game with PAD's modes off",
                                          "Restart the game without PAD's modes? A game being played ends. The modes "
                                          "are back the next time the game or the machine restarts."):
            return False

        def work(m):
            from ...core import machine_care
            line = machine_care.play_stock_once(m)
            return ("The game restarted without PAD's modes. Play a game, then restart it to have them back."
                    if 'RESTARTED' in line else "The game had not started again after 40 s.")
        return self._care("Restarting the game without PAD's modes", work)

    @rpc
    def restart_game(self):
        if self.get('care_busy') or not self.get('address'):
            return False
        if not compat.messagebox.askyesno('Restart the game', 'Restart the game on the machine? A game being played '
                                          'ends.', icon='warning'):
            return False

        def work(m):
            from ...core import machine_care
            line = machine_care.restart_game(m)
            return ('The game restarted.' if 'RESTARTED' in line
                    else "The game wasn't running." if 'NOT_RUNNING' in line else 'The game was stopped; it had not '
                    'started again after 40 s.')
        return self._care('Restarting the game', work)

    @rpc
    def restart_machine(self):
        if self.get('care_busy') or not self.get('address'):
            return False
        if not compat.messagebox.askyesno('Restart the machine', 'Restart the whole machine, as switching it off and '
                                          'on does? A game being played ends. It is back in about a minute.',
                                          icon='warning'):
            return False

        def work(m):
            from ...core import machine_care
            machine_care.restart_machine(m)
            return 'The machine is restarting; it is back on your network in about a minute.'
        return self._care('Restarting the machine', work)

    @rpc
    def follow_log(self, on):
        """Follow PAD's mode log on the machine: its last lines, read every two seconds until told to stop."""
        if not on:
            self._follow = None
            self.set(care_following=False)
            return True
        if self.get('care_following') or not self.get('address'):
            return False
        token = object()
        self._follow = token
        address = self.get('address')
        self.set(care_following=True, care_log='Connecting...')

        def run():
            from ...core import machine_care, remote_send
            text = ''
            try:
                m = remote_send.connect(address)
                try:
                    while self._follow is token:
                        tail = machine_care.mode_log_tail(m, 120) or "(the machine's card has no mode log yet)"
                        self.ctx.loop.post(lambda tail=tail: self._follow is token and self.set(care_log=tail))
                        for _ in range(20):
                            if self._follow is not token:
                                break
                            time.sleep(0.1)
                finally:
                    m.close()
            except Exception as e:                      # noqa: BLE001
                text = 'The mode log could not be followed: %s' % e
            if text:
                self.ctx.loop.post(lambda: self.set(care_following=False, care_note=text, care_kind='err'))
        threading.Thread(target=run, daemon=True, name='pad-follow-log').start()
        return True

    # ---- recording the live view (PAD-1467)
    @rpc
    def record_live(self, on):
        """Keep the live view's frames from now (up to five minutes), or stop and save them as a video."""
        live = getattr(self, '_live', None)
        if on:
            if not live or live.get('done') or not self.get('screen_live'):
                return False
            live['rec'] = []
            live['rec_t'] = time.monotonic()
            self.set(screen_recording=True)
            return True
        frames = (live or {}).pop('rec', None) if live else None
        if frames is None:
            frames = getattr(self, '_last_rec', None)
        self._last_rec = None
        self.set(screen_recording=False)
        if not frames:
            return False
        seconds = max(frames[-1][0] - frames[0][0], 0.2)
        fps = max(1.0, min(15.0, (len(frames) - 1) / seconds)) if len(frames) > 1 else 5.0
        path = self.window.ask_save('machine_screen', "Save the recording of the machine's screen",
                                    initialfile=self._care_name('screen') + '.mp4', defaultextension='.mp4',
                                    filetypes=[('Video', '*.mp4'), ('Animated GIF', '*.gif')])
        if not path:
            return False
        try:
            kind = machine_screen.save_recording([f for _t, f in frames], fps, path)
        except Exception as e:                          # noqa: BLE001
            self.set(screen_note='The recording could not be saved: %s' % e, screen_kind='err')
            return False
        self.set(screen_note='Saved %d frames (%.0f s, %s) to %s.' % (len(frames), seconds, kind, path), screen_kind='ok')
        return True

    # ------------------------------------------------------------------ PAD-1467: straight onto a card or the machine
    # David: 'Add "Put on the attached card" and "Put on my machine now" to the Wi-Fi and Remote buttons panels'
    def _direct_options(self, kind):
        """``(wifi, buttons)`` for the panel *kind*: what its boxes say now (ticked goes on, unticked comes off)."""
        if kind == 'wifi':
            return {'enabled': bool(self.get('wifi_enabled')), 'band5': bool(self.get('wifi_band5'))}, None
        if kind == 'buttons':
            return None, {'enabled': bool(self.get('buttons_enabled'))}
        return None, None

    def _direct_start(self, kind, what, work):
        if self.get('direct_busy') or self.get('running'):
            return False
        power = getattr(self.window.service('shellx'), 'power', None)
        if power is not None and power.going_off(self.get('address')):      # PAD-2601
            return False
        rules = getattr(self.window.service('shellx'), 'rules', None)
        if rules is not None and rules.switching(self.get('address')):      # PAD-2777
            return False
        loop = self.ctx.loop
        self.set(direct_busy=what, direct_for=kind, direct_note='Starting...', direct_kind='', direct_pct=None)

        def log(text, level='info'):
            loop.post(self.log, text, level)
            loop.post(lambda: self.get('direct_busy') and self.set(direct_note=text))

        last = [-1]

        def progress(done, total, msg=''):
            pct = int(done * 100 / total) if total else 0
            if pct != last[0]:
                last[0] = pct
                loop.post(lambda: self.get('direct_busy') and self.set(direct_pct=pct))

        def run():
            try:
                text, kind_ = work(log, progress), 'ok'
            except Exception as e:                      # noqa: BLE001 - said, never raised into the UI
                text, kind_ = str(e) or e.__class__.__name__, 'err'
            loop.post(lambda: self.set(direct_busy='', direct_note=text, direct_kind=kind_, direct_pct=None))
        threading.Thread(target=run, daemon=True, name='pad-network-direct').start()
        return True

    @rpc
    def put_on_card(self, kind):
        """Put this panel's options straight on the plugged-in card picked under Remote access (asked first)."""
        from ...core import network_apply
        wifi, buttons = self._direct_options(kind)
        device = self.get('card')
        if (wifi is None and buttons is None) or not device:
            return False
        shown = next((c['display'] for c in self.get('cards') or [] if c['device'] == device), device)
        if not compat.messagebox.askyesno(
                'Put on the attached card',
                "Put %s on the card in %s?\n\nOnly the card's system files change: the game, its settings and "
                "high scores stay as they are. Your computer may ask for administrator access."
                % (network_apply._said(wifi, buttons), shown), icon='warning'):
            return False
        source = self._source() or None

        def work(log, progress):
            res = network_apply.to_card_with_privileges(device, wifi=wifi, buttons=buttons, stern_from=source,
                                                        log=log, progress=progress)
            said = network_apply._said(wifi, buttons)
            return ('The card already had %s.' % said if res == 'already'
                    else 'The card has %s now. Put it back in the machine and switch it on.' % said)
        return self._direct_start(kind, 'Changing the card', work)

    @rpc
    def put_on_machine(self, kind):
        """Put this panel's options straight on the machine over remote access; it restarts (asked first)."""
        from ...core import network_apply
        wifi, buttons = self._direct_options(kind)
        address = self.get('address')
        if (wifi is None and buttons is None) or not address:
            return False
        if not compat.messagebox.askyesno(
                'Put on my machine now',
                "Put %s on the machine at %s now?\n\nThe machine restarts when it is done (about a minute), so a "
                "game being played ends. Its settings and high scores stay as they are."
                % (network_apply._said(wifi, buttons), address), icon='warning'):
            return False
        source = self._source() or None

        def work(log, progress):
            from ...core import remote_send
            stern = None
            if wifi is not None and not wifi.get('band5') and source:
                try:
                    stern = wifi_card._stern_module(source)
                except Exception:                       # noqa: BLE001 - asked for only if the machine needs it
                    stern = None
            m = remote_send.connect(address)
            try:
                res = network_apply.to_machine(m, wifi=wifi, buttons=buttons, stern_module=stern, log=log)
            finally:
                m.close()
            said = network_apply._said(wifi, buttons)
            return ('The machine already had %s; nothing was changed.' % said if res == 'already'
                    else 'The machine has %s now and is restarting; it is back in about a minute.' % said)
        return self._direct_start(kind, 'Changing the machine', work)

    def on_show(self):
        self.publish()
        self._room_sync()               # PAD-2616
        self._show_machine()
        if not self.get('cards_state') and _maker(self.mfr) not in BY_INSTALL:   # no SD card there
            self.refresh_cards()

    def on_hide(self):
        self._room_sync(False)      # PAD-2616
        self.stop_live()            # PAD-1467: a live view nobody is looking at stops loading the machine
        self.close_health()         # PAD-1791: and so does the Machine health page
        self._follow = None
        self.set(care_following=False)

    def on_project(self, folder):
        self.publish()

    def on_manufacturer(self, mfr):
        self.publish()
        self.phone.refresh()
        self.phone.publish()

    def refresh_after_revert(self):
        self.publish()

    def on_running(self, running, mode):
        self.set(running=bool(running))
        self.phone.refresh()

    def on_close(self):
        self.phone.close()

    # ------------------------------------------------------------------ PAD-2292: the phone page (webui/phone_host.py)
    @rpc
    def phone_set(self, on):
        """Turn the page for phones on or off; it stays as it is left when the app starts again."""
        self.phone.turn(on)
        if on:
            self.phone.shown()
        return True

    @rpc
    def phone_copy(self):
        link = self.phone.link()
        if link:
            self.ctx.bus.publish('clipboard', text=link)
        return bool(link)

    @rpc
    def phone_new_code(self):
        """A new link: phones with the old one are out."""
        self.phone.new_code()
        return True

    @rpc
    def phone_address(self, address):
        self.phone.pick_address(address)
        return True

    @rpc
    def phone_firewall(self):
        return self.phone.let_phones_in()

    @rpc
    def phone_scores(self):
        return self.phone.send_scores_here()

    @rpc
    def champion_remove(self, one):
        """Delete a high score's photo; the machine stops showing it at its next look."""
        if not compat.messagebox.askyesno("Remove the photo", "Delete this photo? It can't be brought back.", icon="warning"):
            return False
        gone = self.phone.remove_photo(one)
        if not gone and self.phone.photos.all():
            self.log("The photo could not be removed. Try again.", "error")
        return gone

    # ------------------------------------------------------------------ PAD-2655: the Players list (core/players.py)
    @rpc
    def player_add(self, name):
        """'' when the name is in the list now, else why not."""
        return self.phone.add_player(name)

    @rpc
    def player_level(self, one, level):
        return self.phone.change_player(one, "level", level)

    @rpc
    def player_rename(self, one, name):
        return self.phone.change_player(one, "name", name)

    @rpc
    def player_remove(self, one):
        """Take a player off the list. Their photo and their games in Play statistics stay."""
        who = next((e["name"] for e in self.phone.players.all() if e["id"] == one), "")
        if not who or not compat.messagebox.askyesno(
                "Remove the player", "Remove %s from the Players list? Their handicap is forgotten. Their photo and their games "
                "in Play statistics stay." % who, icon="warning"):
            return False
        self.phone.change_player(one, "remove")
        return True

    # ------------------------------------------------------------------ PAD-2552: phone alerts (webui/alerts_host.py)
    @rpc
    def alerts_do(self, what, *args):
        return self.phone.alerts.do(what, *args)

    # ------------------------------------------------------------------ PAD-2555: Twitch chat votes (webui/twitch_host.py)
    @rpc
    def twitch_do(self, what, *args):
        """One of twitch_host.DOES: a change to the votes, or to the page that shows them."""
        return self.phone.twitch.do(what, *args)

    # ------------------------------------------------------------------ PAD-2340: league night (webui/league_host.py)
    @rpc
    def league_do(self, what, *args):
        """One of league_host.DOES: a change to the night, or to the page that shows it."""
        return self.phone.league.do(what, *args)

    # ------------------------------------------------------------------ PAD-2608: TV, stream and topper (webui/live_host.py)
    @rpc
    def live_do(self, what, *args):
        """One of live_host.DOES."""
        return self.phone.live.do(what, *args)

    # ------------------------------------------------------------------ PAD-2718: trophies (webui/trophies_host.py)
    @rpc
    def trophies_do(self, what, *args):
        """One of trophies_host.DOES: a change to the trophies, or to who has them."""
        return self.phone.trophies.do(what, *args)

    @rpc
    def configure(self, enabled, public_keys, project):
        if project != self._project() or self.get('running') or not self._inspect()['supported']:
            return False
        try:
            card_extras.save(project, enabled, public_keys)
        except card_extras.ExtrasError as e:
            error = str(e)
            try:
                card_extras.stage_draft(project, enabled, public_keys)
            except card_extras.ExtrasError:
                # Never persist private keys, even as a disabled draft.
                pass
            self.publish()
            self.set(error=error)
            return False
        self.publish()
        write = self.window.service('write')
        if write is not None:
            write.reload_assets_tabs()
        return True

    @rpc
    def copy_pad_key(self):
        """PAD-2173: this computer's own key on the clipboard, to paste into the box on another computer of yours."""
        line = pad_ssh_key.public_line()
        if line:
            self.ctx.bus.publish("clipboard", text=line)
            self.set(key_note='Copied. Paste it into this box on the computer that already reaches the machine.',
                     key_kind='ok')
        return bool(line)

    @rpc
    def keys_on_machine(self, public_keys):
        """PAD-2173 (a reporter with two computers: "if PAD will do it, I'll save myself the hassle"): the keys in
        the box, and this computer's, added to the ones the machine trusts now, over remote access. Nothing is
        taken off and the machine does not restart (asked first)."""
        from ...core import network_apply
        address = self.get('address')
        if not address or self.get('running'):
            return False
        try:
            keys = card_extras.validate_keys(public_keys or '')
        except card_extras.ExtrasError as e:
            self.set(key_note=str(e), key_kind='err')
            return False
        if not compat.messagebox.askyesno(
                'Let them in now',
                "Add the keys in the box to the ones the machine at %s trusts?\n\nThe computers they belong to "
                "can then reach it over your network. None of the keys it has now is taken off, and it does not "
                "restart." % address, icon='warning'):
            return False

        def work(log, progress):
            from ...core import remote_send
            m = remote_send.connect(address)
            try:
                res = network_apply.keys_to_machine(m, keys, log=log)
            finally:
                m.close()
            return ('The machine already lets these computers in; nothing was changed.' if res == 'already'
                    else 'Done: the machine lets these computers in now.')
        return self._direct_start('keys', 'Changing the machine', work)

    @rpc
    def configure_share(self, on, project):
        """PAD-1531: Build for sharing: cards and images built from this project carry no remote access and none of
        the machine's own data (core/share_build.py)."""
        if project != self._project() or self.get('running') or not os.path.isdir(project or ''):
            return False
        try:
            card_extras.save_share(project, bool(on))
        except card_extras.ExtrasError as e:
            self.set(error=str(e))
            return False
        self._saved_extras()
        return True

    @rpc
    def take_others_off(self, project):
        """PAD-1531: the project saves its own remote access setting, so a card written from it no longer keeps the
        other computers' keys the original trusts: on for this computer alone when the card let it in, else off."""
        if project != self._project() or self.get('running') or not self._inspect()['supported']:
            return False
        try:
            if card_extras.load(project) is None:
                from ...core import remote_setup
                lets_in = bool(remote_setup.look(self._source()).get('lets_pad_in'))
                card_extras.save(project, lets_in, '')
        except card_extras.ExtrasError as e:
            self.set(error=str(e))
            return False
        self._saved_extras()
        return True

    @rpc
    def keep_others(self, project):
        """PAD-1531: the other computers the original lets in are the user's own: the project saves them as its own
        keys, so cards written from it keep letting them in (with this computer's added)."""
        if project != self._project() or self.get('running') or not self._inspect()['supported']:
            return False
        try:
            if card_extras.load(project) is None:
                lines = card_extras.others(self._inspect().get('public_keys', ''))
                card_extras.save(project, True, '\n'.join(lines))
        except card_extras.ExtrasError as e:
            self.set(error=str(e))
            return False
        self._saved_extras()
        return True

    def _saved_extras(self):
        self.publish()
        write = self.window.service('write')
        if write is not None:
            write.reload_assets_tabs()

    @rpc
    def configure_buttons(self, enabled, project):
        """PAD-1467: save the project's remote-buttons choice; the next card written from it carries it."""
        info = self._inspect_buttons()
        if project != self._project() or self.get('running') or not info['supported']:
            return False
        if not os.path.isdir(project or ''):
            self._unsaved = dict(self._unsaved, buttons={'enabled': bool(enabled)})
            self.publish()
            return True
        try:
            card_extras.save_buttons(project, bool(enabled))
        except card_extras.ExtrasError as e:
            self.publish()
            self.set(buttons_error=str(e))
            return False
        self.publish()
        write = self.window.service('write')
        if write is not None:
            write.reload_assets_tabs()
        return True

    @rpc
    def press_button(self, name):
        """Press one of the machine's coin-door service buttons from here, on a worker: over the live view's
        connection when one is running (a press is then immediate), else over one of its own."""
        go = self._press_begin(name)
        if go is None:
            return False

        sure = self._is_sure(go[0])

        def work():
            text, kind, need = self._press_run(name, *go, sure=sure)

            def show():
                self.set(buttons_note=text, buttons_kind=kind, buttons_need=need)
                self._press_done(not text)
            self.ctx.loop.post(show)
        threading.Thread(target=work, daemon=True, name='pad-button-press').start()
        return True

    def _press_begin(self, name):
        """``(address, live)`` for :meth:`_press_run`, or None when nothing can be pressed now. One press at a time,
        from here or from a phone (PAD-2292)."""
        if name not in remote_buttons.ALL_NAMES or not self.get('address') or self.get('running'):
            return None
        if self.get('buttons_busy'):
            return None
        self._press_seq += 1
        self.set(buttons_busy=True, buttons_press={'name': name, 'state': 'sent', 'seq': self._press_seq})
        return self.get('address'), getattr(self, '_live', None)

    #: PAD-2617: presses so far. ``buttons_press`` is the last one, for the drawn cabinet: its button, its number and
    #: ``sent``, then ``ok`` (the machine took it) or ``no``
    _press_seq = 0

    def _press_done(self, ok=False):
        last = self.get('buttons_press')
        self.set(buttons_busy=False, buttons_press=last and dict(last, state='ok' if ok else 'no'))

    #: PAD-2373: (machine, when) someone said it is safe to press the buttons of a game that can't tell if its coin door
    #: is open. For this machine only, and until its buttons have been left alone for :data:`SURE_FOR` seconds
    _sure = ('', 0.0)
    SURE_FOR = 600

    def _is_sure(self, address):
        who, when = self._sure
        if not address or who != address or time.monotonic() - when > self.SURE_FOR:
            return False
        self._sure = (address, time.monotonic())
        return True

    @rpc
    def buttons_sure(self):
        """The question under the buttons was answered: yes, someone is there and nobody's hand is in the machine."""
        if not self.get('address') or self.get('buttons_need') != 'sure':
            return False
        self._sure = (self.get('address'), time.monotonic())
        self.set(buttons_note='', buttons_kind='', buttons_need='')
        return True

    def _press_run(self, name, address, live, sure=False):
        """The press itself, on a worker: ``(what is in the way or '', kind, need)``."""
        from ...core import remote_send
        try:
            shared = (live.get('machine') if live and not live.get('done') and live.get('address') == address
                      else None)
            m = shared or remote_send.connect(address)
            try:
                res = remote_buttons.press(m, name, sure=sure)
            finally:
                if shared is None:
                    m.close()
            if not res['ok']:
                # PAD-1634: not an error of the user's: what is in the way, and (need) the step that fits
                return res['reason'], '', res.get('need') or ''
        except remote_send.SendError as e:
            return str(e), 'err', ''
        except Exception as e:                          # noqa: BLE001 - said, never raised into the UI
            return 'The button could not be pressed: %s' % e, 'err', ''
        return '', '', ''

    def _buttons_look(self, m):
        """PAD-1634: whether the machine's buttons can be pressed, read beside its status (one more line of
        shell), so the panel says what is in the way before a press finds out."""
        try:
            st = remote_buttons.status(m)
        except Exception:                               # noqa: BLE001 - the status read is what was asked for
            return

        def show():
            if self.get('buttons_busy'):
                return
            if st.get('need') == 'sure' and self._sure[0] == self.get('address') and self._is_sure(self._sure[0]):
                st.update(reason='', need='')
            self.set(buttons_note=st['reason'], buttons_kind='', buttons_need=st.get('need') or '')
        self.ctx.loop.post(show)

    @rpc
    def buttons_turn_on(self):
        """PAD-1634: put remote buttons on the machine this panel shows, from right under its buttons: over
        remote access, the machine restarts (asked first).  The open project's choice is ticked too, so the next
        card or Send built from it keeps them."""
        from ...core import network_apply
        address = self.get('address')
        if not address or self.get('running') or self.get('buttons_busy') or self.get('direct_busy'):
            return False
        if not compat.messagebox.askyesno(
                'Turn on remote buttons',
                "Put remote buttons on the machine at %s now?\n\nThey let you press its coin-door service buttons "
                "(Back, Minus, Plus, Enter) from this computer, while its coin door is open.\n\nThe machine "
                "restarts when it is done (about a minute), so a game being played ends. Its settings and high "
                "scores stay as they are." % address, icon='warning'):
            return False
        self.set(buttons_busy=True, buttons_note='Putting remote buttons on the machine...', buttons_kind='',
                 buttons_need='')
        project = self._project()
        loop = self.ctx.loop

        def work():
            from ...core import remote_send
            need = ''
            try:
                m = remote_send.connect(address)
                try:
                    res = network_apply.to_machine(m, buttons={'enabled': True},
                                                   log=lambda text, level='info': loop.post(self.log, text, level))
                finally:
                    m.close()
                if res == 'already':
                    text, kind, need = remote_buttons.NOT_ANSWERING, '', 'wait'
                else:
                    text, kind = ('Remote buttons are on the machine now. It is restarting; the buttons work in '
                                  'about a minute, with the coin door open.'), 'ok'
            except Exception as e:                      # noqa: BLE001 - said, never raised into the UI
                text, kind, need = "Couldn't put remote buttons on the machine: %s" % (e or e.__class__.__name__), \
                    'err', 'install'
            loop.post(self._buttons_turned_on, text, kind, need, project)
        threading.Thread(target=work, daemon=True, name='pad-buttons-on').start()
        return True

    def _buttons_turned_on(self, text, kind, need, project):
        self.set(buttons_busy=False, buttons_note=text, buttons_kind=kind, buttons_need=need)
        if kind == 'err' or project != self._project():
            return
        # the next card or Send built from here must not take them off again
        if os.path.isdir(project or ''):
            try:
                card_extras.save_buttons(project, True)
            except card_extras.ExtrasError as e:
                self.publish()
                self.set(buttons_error=str(e))
                return
        else:
            self._unsaved = dict(self._unsaved, buttons={'enabled': True})
        self.publish()

    @rpc
    def configure_wifi(self, enabled, project, band5=None):
        """PAD-1467: save the project's Wi-Fi choices; the next card written from it carries them.  *band5* None
        keeps the 5 GHz choice as it is (it goes off with the start-up choice, which it needs)."""
        info = self._inspect_wifi()
        if project != self._project() or self.get('running') or not info['supported']:
            return False
        try:
            if band5 is None:
                rec = (card_extras.load_wifi(project) if os.path.isdir(project or '')
                       else self._unsaved.get('wifi'))
                band5 = bool(rec and rec['band5'])
            if band5 and not info.get('band5_supported'):
                return False
            if not os.path.isdir(project or ''):
                self._unsaved = dict(self._unsaved, wifi={'enabled': bool(enabled),
                                                          'band5': bool(enabled and band5)})
                self.publish()
                return True
            card_extras.save_wifi(project, enabled, bool(enabled and band5))
        except card_extras.ExtrasError as e:
            self.publish()
            self.set(wifi_error=str(e))
            return False
        self.publish()
        write = self.window.service('write')
        if write is not None:
            write.reload_assets_tabs()
        return True


TAB = NetworkTab
