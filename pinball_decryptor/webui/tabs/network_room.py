"""PAD-2616: the drawn room on the Network tab's Room lights page. A game that runs PAD's code in the emulator says each
moment in its log (tools/spike2_emu/rig_room.sh); the emulator's own ``roomwatch.sh`` reads them out while the page is on
screen, :class:`..core.room_lights.RoomRun` keeps what they come to, and the page (static/js/tabs/room_scene.js) draws it.

Its Start is each maker's own Try it: a plain Start of the emulator plays the stock game, whose code says nothing.
"""

import subprocess
import sys
import threading

from .base import rpc
from ...core import room_lights as RL

#: how often the page looks whether the emulator is running, and how long before a follower that ended is started again
LOOK_MS, AGAIN_LOOKS = 1000, 4
#: a start asked for here has this many looks with nothing going on to come up
GIVE_UP_LOOKS = 6

#: the maker's Emulate tab and Try it: the tab's service, the emulator's module (None: the tab's own commands), the Modes
#: tab's Try it, and what that is given for the room's sake
TRY = {
    'stern': ('emulate', None, 'on_try', {'room': True}),
    'jjp': ('emulate_jjp', 'emulate_jjp_core', '_jjp_try_start', {'room': True}),
    'spooky': ('emulate_spooky', 'emulate_spooky_core', 'spk_try', {}),
    'bof': ('emulate_bof', 'emulate_bof_core', 'bof_try', {}),
    'pb': ('emulate_pb', 'emulate_pb_core', 'pb_try', {}),
    'ap': ('emulate_ap', 'emulate_ap_core', 'apm_try', {}),
    'dp': ('emulate_dp', 'emulate_dp_core', 'dpm_try', {}),
    'cgc': ('emulate_cgc', 'emulate_cgc_core', None, {}),
}


class RoomPage:
    """Mixed into :class:`.network.NetworkTab`."""

    _room_open = False                                      # the page is on screen
    _room_job = None
    _room_proc = None
    _room_gen = 0
    _room_wait = 0
    _room_popen = None                                      # a test's stand-in for subprocess.Popen
    _room_note = ''
    _room_later = False                                     # a start waits for the card's title to be read
    _room_asked = 0                                         # looks a start asked for here still has to come up in

    # ---- what the page shows ----------------------------------------------------------------------------------
    def _room_emu(self):
        """The maker's Emulate tab, or None."""
        t = TRY.get(getattr(self.mfr, 'key', ''))
        svc = self.window.service(t[0]) if t else None
        return None if svc is None or getattr(svc, 'placeholder', None) else svc

    def _room_up(self, emu):
        return bool(getattr(emu, '_last_up', False))

    def _publish_room(self):
        emu = self._room_emu()
        run = self._room_run = getattr(self, '_room_run', None) or RL.RoomRun()
        up = emu is not None and self._room_up(emu)
        busy = emu is not None and bool(getattr(emu, '_busy', False))
        self.set(room=dict(run.state(), emu=emu is not None, up=up, busy=busy, note=self._room_note))

    # ---- open and closed --------------------------------------------------------------------------------------
    def _room_sync(self, on_screen=True):
        """The tab or its page changed: the room is looked after while it is on screen."""
        on = bool(on_screen and self.shown() and self.get('sub') == 'lights' and self._lights_mod() is not None)
        if on and not self._room_open:
            self._room_open = True
            self._room_look()
        elif self._room_open and not on:
            self._room_close()

    def _room_close(self):
        self._room_open = False
        if self._room_job is not None:
            self.ctx.loop.after_cancel(self._room_job)
            self._room_job = None
        self._room_stop()
        self._room_note, self._room_asked, self._room_later = '', 0, False
        self._publish_room()

    def _room_look(self):
        """Once a second while the page is open: a follower for as long as a game is up."""
        self._room_job = None
        if not self._room_open:
            return
        emu = self._room_emu()
        if self._room_later and not getattr(self.window.service('modes'), '_probing', None):
            self._room_later = False
            self.room_start()
        if emu is None or not self._room_up(emu):
            if self._room_proc is not None or getattr(self, '_room_run', None) is None or self._room_run.known:
                self._room_stop()
            self._room_did_not_start(emu)
        else:
            self._room_note, self._room_asked = '', 0       # it came up: what the start said is over
            self._room_wait -= 1
            if self._room_proc is None and self._room_wait <= 0:
                self._room_wait = AGAIN_LOOKS
                self._room_start_follower(emu)
        self._publish_room()
        self._room_job = self.ctx.loop.after(LOOK_MS, self._room_look)

    # ---- the follower -----------------------------------------------------------------------------------------
    def _room_cmd(self, emu):
        """The command that reads out this maker's rig."""
        module = TRY[self.mfr.key][1]
        if module is None:
            slot = getattr(emu, '_s3_slot', None)
            if slot is not None:                            # parity: dispatch, each era has its own rig
                from ..emulate_rig import spike3_room_cmd
                return spike3_room_cmd(slot)
            return emu._cmd_root('roomwatch.sh', 'follow')
        import importlib
        from ..modes_blockwatch import rig_helper
        kind = getattr(emu, '_kind', None)
        return rig_helper(importlib.import_module('pinball_decryptor.webui.' + module), 'follow', 'roomwatch.sh',
                          **({'kind': kind} if kind else {}))

    def _room_start_follower(self, emu):
        from ..modes_tryit import no_rig
        if self._room_popen is None and no_rig():
            return
        cmd = self._room_cmd(emu)
        if not cmd:
            return
        self._room_gen += 1
        self._room_run = RL.RoomRun()
        self._room_proc = 'starting'
        threading.Thread(target=self._room_read, args=(self._room_gen, cmd), daemon=True, name='pad-room-follow').start()

    def _room_read(self, gen, cmd):
        proc = None
        try:
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
            proc = (self._room_popen or subprocess.Popen)(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8',
                errors='replace', creationflags=flags)
            self.ctx.loop.post(self._room_began, gen, proc)
            for line in proc.stdout:
                self.ctx.loop.post(self._room_heard, gen, line)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        self.ctx.loop.post(self._room_ended, gen, proc)

    def _room_began(self, gen, proc):
        if gen == self._room_gen:
            self._room_proc = proc
        else:                                               # the page was left while it started
            self._room_end(proc)

    def _room_heard(self, gen, line):
        if gen == self._room_gen and self._room_run.hear(line):
            self._publish_room()

    def _room_ended(self, gen, proc):
        self._room_end(proc)
        if gen == self._room_gen:
            self._room_proc, self._room_run = None, RL.RoomRun()
            self._publish_room()

    def _room_stop(self):
        proc, self._room_proc, self._room_run = self._room_proc, None, RL.RoomRun()
        self._room_gen += 1
        self._room_wait = 0
        self._room_end(proc)

    @staticmethod
    def _room_end(proc):
        """Its input shut is its word to end; one that does not is ended."""
        if proc is None or proc == 'starting':
            return

        def end():
            try:
                proc.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        threading.Thread(target=end, daemon=True, name='pad-room-end').start()

    # ---- its Start --------------------------------------------------------------------------------------------
    @rpc
    def room_start(self):
        """Start the game in the emulator with PAD's code in it, so that the room follows it."""
        mod, emu = self._lights_mod(), self._room_emu()
        if mod is None or emu is None or self._room_up(emu) or getattr(emu, '_busy', False):
            return False
        _service, _module, start, more = TRY[self.mfr.key]
        modes, ok, why = self.window.service('modes'), False, ''
        try:
            if start is None:                               # parity: CGC's feed library is the emulator's own, no Try it
                path = emu.file_path()
                if not path:
                    raise ValueError("Pick the game's file on the Emulate tab first")
                ok = bool(emu.launch_file(path, room=True))
            else:
                modes.on_show()                             # it reads the project when it comes forward, and may never have
                if getattr(modes, '_probing', None):        # which game a renamed card is, is being read off the card
                    self._room_later = True
                    self._room_note = 'Reading which game the card is.'
                    self._publish_room()
                    return True
                ok = bool(getattr(modes, start)(**more))
                why = self._room_why(modes)
        except ValueError as e:
            why = str(e)
        waits = ok or self._room_making(modes)
        self.open_sub('lights')                             # Try it goes to the Emulate tab; the room is here
        self._room_note = ('The game is starting. The room follows it once it is up.' if ok else
                           self._room_says(why or 'The emulator did not start. The Emulate tab says why'))
        self._room_asked = GIVE_UP_LOOKS if waits else 0
        self._publish_room()
        return ok

    @staticmethod
    def _room_says(text):
        text = text.strip()
        return text if text.endswith('.') else text[:1].upper() + text[1:] + '.'

    def _room_making(self, modes):
        """Whether the maker's Try it is still making something the start waits for."""
        return bool(getattr(modes, '_tryit_working', False) or getattr(modes, '_jjp_proc', None))

    def _room_did_not_start(self, emu):
        """A start asked for here that ended with no game up says so."""
        if not self._room_asked:
            return
        modes = self.window.service('modes')
        if emu is not None and (getattr(emu, '_busy', False) or self._room_making(modes)):
            self._room_asked = GIVE_UP_LOOKS
            return
        self._room_asked -= 1
        if not self._room_asked:
            self._room_note = self._room_says(self._room_why(modes) or 'The game did not start. The Emulate tab says why')

    def _room_why(self, modes):
        """What the maker's Try it said last, when it did not start."""
        if self.mfr.key == 'stern':                         # parity: dispatch, each maker's Try it keeps its own note
            return str(self.store.get('modes', 'tryit_line') or '')
        if self.mfr.key == 'jjp':                           # parity: dispatch, as above
            return str((getattr(modes, '_jjp_try', None) or {}).get('msg') or '')
        return ''
