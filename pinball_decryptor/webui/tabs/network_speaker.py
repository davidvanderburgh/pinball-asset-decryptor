"""PAD-2714: the Network tab's Speaker page: a phone plays its music through the machine while no game is on. The setting
is ``core/speaker.py``'s, kept in the project; the maker's ``plugins/<maker>/machine_speaker.py`` says which games can."""

import importlib
import os

from .base import rpc
from ...core import speaker as SPK


#: what Bluetooth needs: a Spike 2 machine has none of its own (its system has no driver either: the card brings it)
BT_ADAPTER = "The machine needs a USB Bluetooth adapter, such as a TP-Link UB500."
BT_OWN = "The machine needs Bluetooth: its own, or a USB Bluetooth adapter."
NO_PROJECT = "Extract the game or open its project folder first: the speaker is set up for that project."


class SpeakerPage:
    """Mixed into :class:`.network.NetworkTab`."""

    _speaker_note = ('', '')                                # what the last action said, and its kind
    _speaker_for = None                                     # the project it was said about

    def _speaker_missing(self, project):
        """``(why the page cannot be used yet or '', the game)``."""
        if self.mfr.key == "jjp":                           # parity: dispatch, its settings go on with the title's modes
            from ...plugins.jjp import machine_speaker as JS
            if not project or not os.path.isdir(project):
                return NO_PROJECT, ""
            label = self._speaker_label()
            return JS.title_refusal(label), label
        from ...plugins.stern import machine_speaker as MS, score_feed as SF
        prof = None
        if project and os.path.isdir(project):
            try:
                prof = SF.project_title(project)
            except Exception:                               # noqa: BLE001 - a project the reader cannot place
                prof = None
        if prof is not None:
            why = MS.title_refusal(prof)
            return ('The speaker cannot be put on cards from this project: %s' % why if why else ''), prof
        why = self._online_missing(project)
        return (why.replace('Score feed and Online co-op are', 'The speaker is')
                .replace('the Score feed and Online co-op', 'the speaker')
                .replace('Score feed and Online co-op', 'The speaker').replace('set them up', 'set it up')), None

    def _speaker_label(self):
        """The title of the card picked now, for a maker whose games keep their settings with their modes."""
        try:
            return self.window.service('modes')._title_feed()[1] or ''
        except Exception:                                   # noqa: BLE001 - no card picked, or no Modes tab
            return ''

    def _speaker_changed(self, project):
        """A Jersey Jack title's mode folder takes the setting at once: its modes stick is made
        from that folder. What went wrong, or ''."""
        if self.mfr.key != "jjp":                           # parity: dispatch, Stern's card writer reads the project itself
            return ''
        from ...plugins.jjp import machine_speaker as JS
        label, said = self._speaker_label(), ''
        try:
            JS.sync(label, project)
        except (OSError, ValueError) as e:
            said = "The speaker could not be set up: %s" % e
        self.window.service('modes').title_changed(label)
        return said

    def _publish_speaker(self, note=None, kind=''):
        """The page: ``{missing, on, name, shown, max, bluetooth, screen, note, note_kind}``; None where the platform has none."""
        if not SPK.offered(self.mfr):
            self.set(speaker=None)
            return
        MS = importlib.import_module('pinball_decryptor.plugins.%s.machine_speaker' % self.mfr.key)
        # parity: dispatch, the others' systems run Bluetooth themselves
        bt_needs = BT_ADAPTER if getattr(self.mfr, '_era', '') == 'spike2' else BT_OWN
        project = self._project()
        if project != self._speaker_for:                    # another project: the last one's answer is not its own
            self._speaker_for, self._speaker_note = project, ('', '')
        if note is not None:
            self._speaker_note = (note, kind)
        missing, prof = self._speaker_missing(project)
        on, name = SPK.load(project) if not missing else (False, '')
        self.set(speaker=dict(missing=missing, on=on, name=name, shown=SPK.shown_name('', MS.title_name(prof)),
                              max=SPK.NAME_MAX, bt_needs=bt_needs,
                              **SPK.options(project), note=self._speaker_note[0], note_kind=self._speaker_note[1]))

    def _speaker_save(self, on, name=None):
        from ...core import history_log
        project = self._project()
        if not SPK.offered(self.mfr) or self._speaker_missing(project)[0]:
            return False
        was = SPK.save(project, on, name)
        now = SPK.load(project)
        hist = [x for x in (history_log.diff_scalar('speaker', 'on' if was[0] else 'off', 'on' if now[0] else 'off')
                            if was[0] != now[0] else None,
                            history_log.diff_scalar("speaker: the machine's name", was[1], now[1])
                            if was[1] != now[1] else None) if x]
        if hist:
            history_log.record(project, hist)
        self._publish_speaker(self._speaker_changed(project), 'err')
        self.refresh_subs()
        return True

    @rpc
    def speaker_on(self, on):
        """Cards from this project make the machine a speaker while no game is on, or not."""
        return self._speaker_save(bool(on))

    @rpc
    def speaker_option(self, key, on):
        """``bluetooth``: a phone can play over Bluetooth too; ``screen``: the light show while the music plays."""
        from ...core import history_log
        project = self._project()
        if key not in SPK.OPTIONS or not SPK.offered(self.mfr) or self._speaker_missing(project)[0]:
            return False
        was = SPK.set_option(project, key, on)
        if was != bool(on):
            history_log.record(project, [history_log.diff_scalar(
                {"bluetooth": "speaker: Bluetooth", "screen": "speaker: music screen"}[key],
                "on" if was else "off", "on" if on else "off")])
        self._publish_speaker(self._speaker_changed(project), 'err')
        return True

    @rpc
    def speaker_name(self, name):
        """The name phones list; '' for the game's own."""
        why = SPK.name_problem(name)
        if why:
            self._publish_speaker(why, 'err')
            return False
        return self._speaker_save(SPK.load(self._project())[0], name or '')
