"""PAD-2293: the Mode boards card on the Network tab's Score feed page: joining the board another owner keeps for a
custom mode, and keeping one. Rules, files and keys are ``plugins/mode_boards.py``'s; a machine's key is never in what
this publishes.
"""

import datetime
import os

from .base import rpc
from .. import compat

TYPES = [('PAD mode board', '*.json'), ('All files', '*.*')]


class BoardsCard:
    """Mixed into :class:`.network.NetworkTab`."""

    def _boards_at(self):
        """``(load, save, modes)`` for where the shown game's boards are kept (its mode folder, else the Stern
        project), or None when there is neither. ``_boards_weekly`` says whether its machines know a challenge of the
        week (PAD-2604)."""
        self._boards_weekly = False
        modes = self.window.service('modes')
        try:
            tf = modes._title_feed() if modes is not None else None
        except Exception:                                   # noqa: BLE001 - no title: the project's
            tf = None
        if tf and not tf[1]:                                # no card picked, so no mode folder
            return None
        if tf:
            f, label = tf[0]._F, tf[1]
            return (lambda: f.boards_load(label)), (lambda s: f.boards_save(label, s)), (lambda: f.boards_modes(label))
        project = self._project()
        if not project or not os.path.isdir(project):
            return None
        from ...plugins.stern import mode_boards as SB
        self._boards_weekly = SB.weekly_here(project)       # parity: PAD-2604, the other runtimes have no weeks yet
        return (lambda: SB.load(project)), (lambda s: SB.save(project, s)), (lambda: SB.modes(project))

    def _publish_boards(self, note='', kind=''):
        from ...plugins import mode_boards as MB
        at = self._boards_at()
        if at is None:
            self.set(boards=None)
            return
        modes = at[2]()
        own, path = None, getattr(self, '_board_path', '')
        if path:
            try:
                b = MB.load_board(path)
                own = dict(path=path, title=b['title'], mode=b['mode'], url=b['url'],
                           machines=[m['name'] for m in b['machines']], server=MB.server_command(path),
                           others=MB.other_copies(b, modes))
                if b.get('weekly'):
                    turns = b['weekly']['modes']
                    own.update(weeks=MB.turns(b['weekly'], n=len(turns)), names=[t['mode'] for t in turns])
            except MB.BoardError as e:
                self._board_path = ''
                note, kind = note or MB.said(e), kind or 'err'
        self.set(boards=dict(
            joined=MB.public(at[0](), modes, self._boards_weekly), own=own, weekly=self._weekly_form(modes), note=note, kind=kind, max=MB.BOARDS_MAX, name_max=MB.NAME_MAX,
            modes=[m['name'] for m in modes if m['rules'] and not m['why']],
            left_out=[dict(name=m['name'], why=m['why']) for m in modes if m['why']]))

    def _weekly_form(self, modes):
        """What the form for a board with a different mode each week needs, or None where the machines know no weeks."""
        from ...core import weekly as W
        from ...plugins import mode_boards as MB
        if not self._boards_weekly:
            return None
        rows = [m for m in modes if m['rules'] and not m['why']]
        return dict(modes=[m['name'] for m in rows if not m['week_why']],
                    left_out=[dict(name=m['name'], why=m['week_why']) for m in rows if m['week_why']],
                    min=MB.WEEK_MODES_MIN, max=MB.WEEK_MODES_MAX,
                    monday=W.monday(W.week_of(datetime.date.today())).isoformat())

    def _boards_do(self, work):
        """Run *work* ``(load, save, modes)``: what it returns is said under the card, and so is why it could not."""
        from ...plugins import mode_boards as MB
        at = self._boards_at()
        if at is None:
            return False
        try:
            note = work(*at)
        except (MB.BoardError, OSError) as e:
            self._publish_boards(MB.said(e), 'err')
            return False
        if note is None:                                    # a file dialog was closed
            return False
        self._publish_boards(note, 'ok')
        self._publish_feed()
        self.refresh_subs()
        return True

    @staticmethod
    def _board_mode(modes, name):
        from ...plugins import mode_boards as MB
        m = next((m for m in modes() if m['name'] == name), None)
        if m is None:
            raise MB.BoardError('Pick a mode first.')
        return m

    def _save_as(self, title, name):
        path = self.window.ask_save('mode_board', title, initialfile=name, filetypes=TYPES[:1],
                                    defaultextension='.json')
        return path or ''

    @rpc
    def boards_join(self, path=None):
        """Join a board from the invite its owner sent."""
        from ...plugins import mode_boards as MB
        path = path or self.window.ask_open('mode_board', 'Open an invite to a mode board', filetypes=TYPES)
        if not path:
            return False

        def work(load, save, modes):
            e = MB.read_invite(path)
            if e.get('weekly') and not self._boards_weekly:
                raise MB.BoardError(MB.WEEKLY_WHY)
            save(MB.join(load(), e))
            why = next((b['why'] for b in MB.public(load(), modes(), self._boards_weekly) if b['id'] == e['id']), '')
            if why:
                return 'Joined the %s board, but no scores go to it yet. %s' % (e['title'], why)
            return 'Joined the %s board as %s.' % (e['title'], e['machine'])
        return self._boards_do(work)

    @rpc
    def boards_leave(self, board_id):
        """Stop posting to a board."""
        from ...plugins import mode_boards as MB

        def work(load, save, modes):
            save(MB.leave(load(), board_id))
            return "Left the board. This machine's score stays on it until the board's owner removes it."
        return self._boards_do(work)

    @rpc
    def boards_start(self, mode, url, path=None):
        """Make a board for one of the game's modes: the file its server runs."""
        from ...plugins import mode_boards as MB

        def work(load, save, modes):
            b = MB.new_board(self._board_mode(modes, mode), url)
            to = path or self._save_as('Save the board file', MB.default_file_name('board', b['title']))
            if not to:
                return None
            MB.save_board(to, b)
            self._board_path = to
            return 'Board made. Invite each machine, then run the server.'
        return self._boards_do(work)

    @rpc
    def boards_start_week(self, title, names, url, path=None):
        """Make a board whose modes take turns, a week each, in the order of *names*."""
        from ...plugins import mode_boards as MB

        def work(load, save, modes):
            if not self._boards_weekly:
                raise MB.BoardError(MB.WEEKLY_WHY)
            b = MB.new_weekly_board(title, [self._board_mode(modes, n) for n in names or ()], url)
            to = path or self._save_as('Save the board file', MB.default_file_name('board', b['title']))
            if not to:
                return None
            MB.save_board(to, b)
            self._board_path = to
            return 'Board made. Invite each machine, then run the server.'
        return self._boards_do(work)

    @rpc
    def boards_open(self, path=None):
        """Open a board kept on this computer, to invite or remove machines."""
        from ...plugins import mode_boards as MB
        path = path or self.window.ask_open('mode_board', 'Open a board file', filetypes=TYPES)
        if not path:
            return False

        def work(load, save, modes):
            MB.load_board(path)
            self._board_path = path
            return ''
        return self._boards_do(work)

    @rpc
    def boards_close(self):
        self._board_path = ''
        self._publish_boards()
        return True

    @rpc
    def boards_invite(self, machine, path=None):
        """Put a machine on the open board and save the invite its owner opens to join."""
        from ...plugins import mode_boards as MB

        def work(load, save, modes):
            b = MB.load_board(self._board_path)
            content = MB.invite(b, machine)
            to = path or self._save_as('Save the invite', MB.default_file_name(
                'invite', '%s %s' % (b['title'], content['machine'])))
            if not to:
                return None
            if os.path.normcase(os.path.abspath(to)) == os.path.normcase(os.path.abspath(self._board_path)):
                raise MB.BoardError('That is the board file. Save the invite under another name.')
            MB.write_invite(to, content)
            MB.save_board(self._board_path, b)
            return ('Invite saved to %s. Send it only to the owner of %s: whoever has it can post as that machine.'
                    % (to, content['machine']))
        return self._boards_do(work)

    @rpc
    def boards_join_own(self, machine):
        """Put this machine on the open board, with no invite file in between."""
        from ...plugins import mode_boards as MB

        def work(load, save, modes):
            b = MB.load_board(self._board_path)
            e = MB.check_invite(MB.invite(b, machine))
            new = MB.join(load(), e)
            MB.save_board(self._board_path, b)
            save(new)
            return 'Joined the %s board as %s.' % (e['title'], e['machine'])
        return self._boards_do(work)

    @rpc
    def boards_remove(self, machine):
        """Take a machine off the open board, its score with it."""
        from ...plugins import mode_boards as MB
        if not compat.messagebox.askyesno('Mode boards', 'Remove %s from this board? Its score goes, and its invite '
                                                         'stops working.' % machine):
            return False

        def work(load, save, modes):
            b = MB.load_board(self._board_path)
            MB.uninvite(b, machine)
            MB.save_board(self._board_path, b)
            return '%s is off the board.' % machine
        return self._boards_do(work)

    @rpc
    def boards_allow(self, mode):
        """Let another copy of the mode (the same mode on the game's other model) post to the open board."""
        from ...plugins import mode_boards as MB

        def work(load, save, modes):
            b = MB.load_board(self._board_path)
            MB.add_rules(b, self._board_mode(modes, mode))
            MB.save_board(self._board_path, b)
            return 'Scores from this copy of %s count on the board now.' % mode
        return self._boards_do(work)
