"""The Play statistics tab (PAD-2341): what a machine's recorded games add up to, for everyone or for one player.

David: "this feature is cool enough that it shouldn't be buried in machine health."  The counting is
:mod:`pinball_decryptor.core.play_stats`; this tab picks the machine, the game, the time and the player, counts off
the UI thread and draws page after page while older recordings are still being counted.  A game's timeline opens over
the page (the Network tab's service reads it, :meth:`.network.NetworkService.timeline_open`).
"""
import logging
import os
import threading
import time

from ...core import machine_backups, machine_history as MH, play_stats as P, year_recap
from .. import compat
from ..shellx_common import open_in_default_app_or_warn
from .base import TabService, rpc

log = logging.getLogger(__name__)
YEAR_TITLE = 'Your year in pinball'


def machines(extra=()):
    """The machines there is something to say about: every one this computer knows, then any other whose games it
    still holds.  *extra*: ``(id, address)`` of one not in My machines.  ``[{'id', 'label', 'address'}]``."""
    out = [{'id': m['id'], 'address': m['address'],
            'label': '%s at %s' % (P.title_name(m['game']) if m['game'] else 'A machine', m['address'])}
           for m in machine_backups.known()]
    out += [{'id': i, 'address': a, 'label': 'A machine at %s' % a} for i, a in extra if i not in {m['id'] for m in out}]
    seen = {m['id'] for m in out}
    try:
        others = sorted(os.listdir(MH.root()))
    except OSError:
        others = []
    for mid in others:
        if mid not in seen and MH._local(mid):
            game = MH.state(mid).get('game') or ''
            out.append({'id': mid, 'address': '', 'label': '%s, not in My machines' % (
                P.title_name(game) if game else 'A machine')})
    return out


class PlayStatsService(TabService):
    ns = 'playstats'
    key = 'Play Statistics'
    label = 'Play statistics'

    def __init__(self, window):
        super().__init__(window)
        self._extra = {}                         # a machine the Network tab sent here that My machines doesn't hold
        self._asked = None                       # the count under way; a newer one, or leaving the tab, drops it
        self.set(machines=[], machine='', page=None, pic=None, busy=False, collecting=False, why='', bad=False)
        self._year = None                        # what the recap was made from, once everything is counted
        self._year_asked = None                  # as _asked, for the recap
        self.set(year=0, recap=None, recap_busy=False, recap_why='')

    # -- the machine -------------------------------------------------------------------------------------------------
    def on_show(self):
        self._machines()
        self._load()

    def on_hide(self):
        self._asked = None
        self._drop_recap()
        net = self.window.service('network')
        if net is not None and (net.get('tl') or {}).get('open'):
            net.timeline_close()

    def _machines(self, want=''):
        ms = machines(self._extra.items())
        ids = [m['id'] for m in ms]
        cur = want or self.get('machine')
        if cur not in ids:                       # the one with the newest game, else the first
            cur = max(ids, key=lambda i: max(MH._local(i), default=''), default='')
        if cur != self.get('machine'):
            self.set(page=None, pic=None)
        self.set(machines=ms, machine=cur, year=year_recap.first_year(year_recap.seen_years(ids)))

    @rpc
    def pick_machine(self, mid):
        self._machines(mid)
        return self._load()

    @rpc
    def open_machine(self, mid, address=''):
        """Show machine *mid* here, from another tab."""
        if address:
            self._extra[mid] = address
        self._drop_recap()
        self._machines(mid)
        if self.shown():
            return self._load()
        self.window.select_tab(self.ns)          # on_show counts
        return True

    # -- the numbers -------------------------------------------------------------------------------------------------
    def _load(self, title=None, span=None, player=None):
        mid, old = self.get('machine'), dict(self.get('page') or {})
        self._asked = asked = object()
        if not mid:
            self.set(page=None, pic=None, busy=False)
            return False
        title = old.get('title', '') if title is None else title
        span = old.get('span', 'all') if span is None else span
        player = old.get('player', '') if player is None else player
        self.set(busy=True, why='', bad=False)

        def run():
            def say(**kw):
                self.ctx.loop.post(lambda: self._asked is asked and self.set(**kw))

            def pic_of(page):
                return P.picture(page['title']) if page['title'] and not page['own'] else None

            def another(page):
                """Another game's picture comes with its numbers: its dots never stand on the game's before."""
                if not old or page['title'] == old.get('title'):
                    return {}
                old['title'] = page['title']
                return {'pic': pic_of(page)}
            try:
                while self._asked is asked:
                    page = P.page_state(mid, title, span, within=1.0, player=player)
                    say(page=page, busy=bool(page['left']), **another(page))
                    if not page['left']:
                        break
                if self._asked is asked:
                    say(pic=pic_of(page))
            except Exception as e:               # noqa: BLE001 - said, never raised into the UI
                log.warning('play statistics', exc_info=True)
                say(busy=False, bad=True, why="Couldn't count the games: %s" % e)
        threading.Thread(target=run, daemon=True, name='pad-play-stats').start()
        return True

    @rpc
    def pick(self, title, span, player=''):
        return self._load(title or '', span or 'all', player or '')

    @rpc
    def open_game(self, name):
        """A game's timeline, over this page."""
        net = self.window.service('network')
        return bool(net and name and self.get('machine')) and net.timeline_open(self.get('machine'), name)

    # -- the year in pinball (PAD-2548) ------------------------------------------------------------------------------
    def _drop_recap(self):
        self._year_asked = self._year = None
        self.set(recap=None, recap_busy=False, recap_why='')

    @rpc
    def recap_open(self, year=0, player=''):
        """Show *year* over every machine, for everyone or for one player; pressed again, another year or player."""
        ids = [(m['id'], m['label']) for m in (self.get('machines') or machines(self._extra.items()))]
        self._asked = None                       # the page behind it counts again when it comes back
        self._year_asked = asked = object()
        self.set(recap_busy=True, recap_why='')

        def run():
            def say(**kw):
                self.ctx.loop.post(lambda: self._year_asked is asked and self.set(**kw))
            try:
                data, left = self._year, 0
                while self._year_asked is asked:
                    if self._year is None:
                        data, left = year_recap.collect(ids, within=1.0)
                    r = year_recap.recap(data, int(year or 0), player or '')
                    if not left:
                        if self._year_asked is asked:
                            self._year = data
                        say(recap=dict(r, left=0), recap_busy=False)
                        break
                    say(recap=dict(r, left=left))
            except Exception as e:               # noqa: BLE001 - said, never raised into the UI
                log.warning('year recap', exc_info=True)
                say(recap_busy=False, recap_why="Couldn't count the games: %s" % e)
        threading.Thread(target=run, daemon=True, name='pad-year-recap').start()
        return True

    @rpc
    def recap_close(self):
        self._drop_recap()
        return self._load() if self.shown() else True

    @rpc
    def recap_save(self):
        """Save as video: ask where to, then draw it behind the job window."""
        r, jobs = self.get('recap'), self.window.service('shellx')
        if not r or not r['games'] or r['left'] or self.get('recap_busy') or jobs is None or jobs.get('job'):
            return False
        home = os.path.expanduser('~')
        path = compat.filedialog.asksaveasfilename(
            title='Save the video', defaultextension='.mp4', initialfile='My year in pinball %d.mp4' % r['year'],
            initialdir=next((d for d in (os.path.join(home, n) for n in ('Videos', 'Movies')) if os.path.isdir(d)), home),
            filetypes=[('MP4 video', '*.mp4')])
        if not path:
            return False

        def work(progress, cancel):
            from ...core import year_video      # draws with numpy, which the tabs start without
            try:
                return year_video.render(r, path, cancel, lambda f, text: progress(f, 1, text)) or True
            except year_video.Cancelled:
                return None

        def done(made, error):
            if error is not None:
                compat.messagebox.showerror(YEAR_TITLE, 'The video could not be made:\n%s' % error)
            elif made:
                self.window.append_log('Saved your year in pinball: %s' % path, 'success')
                if compat.messagebox.askyesno(YEAR_TITLE, 'The video is saved:\n%s\n\nOpen it now?' % path):
                    open_in_default_app_or_warn(path)
        jobs._start_job(YEAR_TITLE, 'Making the video...', work, done)
        return True

    # -- the players' names ------------------------------------------------------------------------------------------
    @rpc
    def rename(self, player, name):
        """Call one of the page's players *name* in every game."""
        mid = self.get('machine')
        return bool(mid and player) and self._load(player=P.rename(mid, player, name))

    @rpc
    def name_seat(self, game, player, name):
        """Say who player 1 to 4 of one game was; '' goes back to what the machine recorded."""
        mid = self.get('machine')
        if not mid:
            return False
        P.seat(mid, game, player, name)
        return self._load()

    # -- the machine's new games -------------------------------------------------------------------------------------
    @rpc
    def collect(self):
        """Copy the picked machine's new games to this computer, then count them."""
        m = next((m for m in self.get('machines') if m['id'] == self.get('machine')), None)
        if not m or not m['address'] or self.get('collecting'):
            return False
        self.set(collecting=True, why='', bad=False)
        cap = MH.cap_of(getattr(self.app, '_settings', None))

        def run():
            bad = False
            try:
                machine = machine_backups._connect(m['address'])
                try:
                    if not MH.records(machine):
                        why = "This machine's games can't be recorded."
                    else:
                        res = MH.collect(machine, m['id'], cap, now=time.time())
                        why = (MH.said(res, 'the machine') or 'No new games since the last collect.'
                               if res['look']['recorder'] else
                               MH.no_recorder(machine))
                finally:
                    machine.close()
            except Exception as e:               # noqa: BLE001 - said, never raised into the UI
                bad, why = True, "Couldn't reach the machine: %s" % (e or e.__class__.__name__)

            def done():
                self.set(collecting=False)
                if self.shown() and self.get('machine') == m['id'] and not self._year_asked:
                    self._machines()
                    self._load()
                    self.set(why=why, bad=bad)
            self.ctx.loop.post(done)
        threading.Thread(target=run, daemon=True, name='pad-play-stats-collect').start()
        return True


TAB = PlayStatsService
