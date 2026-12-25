"""PAD-2465: the Network tab's Room lights page: which smart lights the machine tells what to do, and what each moment
of a game does to them. The rules, addresses and looks are ``core/room_lights.py``'s; the settings are kept in the project
by the maker's adapter (``plugins/<maker>/room_lights.py``).
"""

import importlib
import os
import threading

from .base import rpc
from ...core import room_lights as RL


class LightsPage:
    """Mixed into :class:`.network.NetworkTab`."""

    _lights_note = ('', '')                                 # what the last action said, and its kind
    _light_notes = None                                     # {address: (text, kind)}: Test's answers

    def _lights_mod(self):
        """The maker's adapter, or None where its games cannot drive lights."""
        if not RL.offered(self.mfr):
            return None
        return importlib.import_module('pinball_decryptor.plugins.%s.room_lights' % self.mfr.key)

    def _lights_missing(self, project, mod):
        """``(title profile, why the page cannot be used yet)``."""
        why = self._online_missing(project)
        if why:
            return None, (why.replace('the Score feed and Online co-op', 'the room lights')
                          .replace('Score feed and Online co-op', 'Room lights'))
        from ...plugins.stern import score_feed as SF       # parity: dispatch, only Stern has an adapter so far
        prof = SF.project_title(project)
        why = mod.refusal(prof)
        return prof, 'Room lights cannot be put on cards from this project: %s' % why if why else ''

    def _publish_lights(self, note=None, kind=''):
        mod = self._lights_mod()
        if mod is None:
            self.set(lights=None)
            return
        if note is not None:
            self._lights_note = (note, kind)
        project = self._project()
        if project != getattr(self, '_lights_for', None):   # another project: the last one's answers are not its own
            self._lights_for, self._light_notes = project, {}
            if note is None:
                self._lights_note = ('', '')
        prof, missing = self._lights_missing(project, mod)
        rec = mod.load(project) if project and os.path.isdir(project) else RL.default()
        notes = self._light_notes or {}
        jackpots = prof is None or mod.knows_jackpots(prof)
        moments = []
        for key, name, looks, _d in RL.MOMENTS:
            known = key != 'jackpot' or jackpots
            moments.append(dict(key=key, name=name, known=known, looks=[[x, RL.LOOK_NAMES[x]] for x in looks],
                                **rec['looks'][key]))
        self.set(lights=dict(
            missing=missing, on=rec['on'], max=RL.LIGHTS_MAX, moments=moments,
            lights=[dict(kind=l['kind'], title=RL.title(l), address=l['address'],
                         entities=', '.join(l.get('entities') or ()), note=notes.get(l['address'], ('', ''))[0],
                         note_kind=notes.get(l['address'], ('', ''))[1]) for l in rec['lights']],
            note=self._lights_note[0], note_kind=self._lights_note[1],
            busy=self.get('lights_busy') or ''))

    def _lights_change(self, change, note=''):
        """Load the settings, ``change(rec)`` them and keep them; a ValueError is said under the card."""
        mod, project = self._lights_mod(), self._project()
        if mod is None or not project or not os.path.isdir(project):
            return False
        rec = mod.load(project)
        try:
            change(rec)
        except ValueError as e:
            self._publish_lights(str(e), 'err')
            return False
        mod.save(project, rec)
        self._publish_lights(note, 'ok' if note else '')
        self.refresh_subs()
        return True

    @rpc
    def lights_on(self, on):
        """The machine drives the lights, or leaves them alone (they stay on the list)."""
        return self._lights_change(lambda rec: rec.update(on=bool(on)))

    @rpc
    def lights_look(self, moment, fields):
        """What one moment of a game does to the lights: its look, its brightness, its color."""
        def change(rec):
            rec['looks'][moment].update({k: v for k, v in (fields or {}).items() if k in ('look', 'level', 'color')})
        return moment in [m[0] for m in RL.MOMENTS] and self._lights_change(change)

    @rpc
    def lights_remove(self, index):
        """Take a light off the list."""
        def change(rec):
            if 0 <= int(index) < len(rec['lights']):
                del rec['lights'][int(index)]
        return self._lights_change(change)

    @rpc
    def lights_entities(self, index, text):
        """The Home Assistant lights that follow the game."""
        def change(rec):
            ids = RL.entity_list(text)
            if not ids:
                raise ValueError('Type at least one Home Assistant light, like light.living_room.')
            rec['lights'][int(index)]['entities'] = ids
        return self._lights_change(change, 'Copy the automation again and put it in Home Assistant in place of the old one.')

    @rpc
    def lights_add(self, kind, address, name='', entities=''):
        """Find a light at an address and put it on the list. Looks on the network, so it works on its own thread."""
        mod, project = self._lights_mod(), self._project()
        if mod is None or kind not in RL.KINDS or self.get('lights_busy') or not project or not os.path.isdir(project):
            return False
        try:
            if kind == 'ha' and not RL.entity_list(entities):
                raise ValueError('Type at least one Home Assistant light, like light.living_room.')
            RL.split_address(address, kind)
        except ValueError as e:
            self._publish_lights(str(e), 'err')
            return False
        self.set(lights_busy='add')
        self._publish_lights('Looking for it...', '')

        def work():
            light, said = None, ('', '')
            try:
                light = RL.new_light(kind, address, name, entities)
                if kind == 'wled':
                    info = RL.wled_info(light['address'])
                    light['name'] = light['name'] or info['name']
                said = (RL.check(light), 'ok')
            except ValueError as e:
                said = (str(e), 'err')
            except RL.LightError as e:                      # it may be off right now: kept, and said
                said = ('%s It is on the list all the same. Test it again when it is on.' % e, 'err')
            self.ctx.loop.post(self._light_added, project, light, said)
        threading.Thread(target=work, daemon=True, name='pad-room-light-add').start()
        return True

    def _light_added(self, project, light, said):
        self.set(lights_busy='')
        if project != self._project():                      # another project was picked meanwhile
            self._publish_lights()
            return
        if light is None:
            self._publish_lights(*said)
            return

        def change(rec):
            if any(l['address'] == light['address'] for l in rec['lights']):
                raise ValueError('%s is already on the list.' % light['address'])
            if len(rec['lights']) >= RL.LIGHTS_MAX:
                raise ValueError('The machine can drive %d lights. A Home Assistant one can stand for a whole room.'
                                 % RL.LIGHTS_MAX)
            rec['on'] = rec['on'] or not rec['lights']      # the first light switches it on
            rec['lights'].append(light)
        if self._lights_change(change):
            self._light_notes[light['address']] = said
            self._publish_lights()

    def _lights_run(self, busy, job, done):
        """*job* ``(lights, looks)`` on its own thread, then *done* ``(answer)`` back here."""
        mod, project = self._lights_mod(), self._project()
        if mod is None or self.get('lights_busy') or not project:
            return False
        rec = mod.load(project)
        if not rec['lights']:
            return False
        self.set(lights_busy=busy)
        self._publish_lights('')

        def work():
            answer = job(rec['lights'], rec['looks'])

            def back():
                self.set(lights_busy='')
                if project == self._project():
                    done(answer)
                self._publish_lights()
            self.ctx.loop.post(back)
        threading.Thread(target=work, daemon=True, name='pad-room-lights').start()
        return True

    @rpc
    def lights_test(self, index):
        """Ask one light whether it is there."""
        def job(lights, looks):
            if not 0 <= int(index) < len(lights):
                return None
            light = lights[int(index)]
            try:
                return light['address'], (RL.check(light), 'ok')
            except RL.LightError as e:
                return light['address'], (str(e), 'err')

        def done(answer):
            if answer:
                self._light_notes[answer[0]] = answer[1]
        return self._lights_run('test:%d' % int(index), job, done)

    @rpc
    def lights_try(self, moment):
        """Show a moment's look on every light for a few seconds."""
        def one(light, looks, wrong):
            try:
                RL.try_look(light, looks, moment)
            except RL.LightError as e:
                wrong.append((light['address'], '%s' % e))

        def job(lights, looks):
            wrong = []
            threads = [threading.Thread(target=one, args=(l, looks, wrong), daemon=True) for l in lights]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            return wrong

        def done(wrong):
            for address, text in wrong:
                self._light_notes[address] = (text, 'err')
        return self._lights_run('try:%s' % moment, job, done)

    @rpc
    def lights_automation(self, index):
        """The automation for Home Assistant, for the page to copy."""
        mod, project = self._lights_mod(), self._project()
        rec = mod.load(project) if mod is not None and project else RL.default()
        if not 0 <= int(index) < len(rec['lights']) or rec['lights'][int(index)]['kind'] != 'ha':
            return ''
        from ...plugins.stern import score_feed as SF       # parity: dispatch, only Stern has an adapter so far
        prof = SF.project_title(project)
        return RL.ha_automation(rec['lights'][int(index)], getattr(prof, 'label', '') or '')
