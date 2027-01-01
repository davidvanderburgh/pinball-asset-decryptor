"""PAD-2714: the Network tab's Speaker page: a phone plays its music through the machine while no game is on. The setting
is ``core/speaker.py``'s, kept in the project; ``plugins/stern/machine_speaker.py`` says which games can."""

import os

from .base import rpc
from ...core import speaker as SPK


class SpeakerPage:
    """Mixed into :class:`.network.NetworkTab`."""

    _speaker_note = ('', '')                                # what the last action said, and its kind
    _speaker_for = None                                     # the project it was said about

    def _speaker_missing(self, project):
        """``(why the page cannot be used yet or '', the game)``."""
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

    def _publish_speaker(self, note=None, kind=''):
        """The page: ``{missing, on, name, shown, max, bluetooth, screen, note, note_kind}``; None where the platform has none."""
        if not SPK.offered(self.mfr):
            self.set(speaker=None)
            return
        from ...plugins.stern import machine_speaker as MS
        project = self._project()
        if project != self._speaker_for:                    # another project: the last one's answer is not its own
            self._speaker_for, self._speaker_note = project, ('', '')
        if note is not None:
            self._speaker_note = (note, kind)
        missing, prof = self._speaker_missing(project)
        on, name = SPK.load(project) if not missing else (False, '')
        self.set(speaker=dict(missing=missing, on=on, name=name, shown=SPK.shown_name('', MS.title_name(prof)),
                              max=SPK.NAME_MAX, **SPK.options(project), note=self._speaker_note[0], note_kind=self._speaker_note[1]))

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
        self._publish_speaker('')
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
        self._publish_speaker('')
        return True

    @rpc
    def speaker_name(self, name):
        """The name phones list; '' for the game's own."""
        why = SPK.name_problem(name)
        if why:
            self._publish_speaker(why, 'err')
            return False
        return self._speaker_save(SPK.load(self._project())[0], name or '')
