"""PAD-2465: the Network tab's Room lights page: which smart lights the machine tells what to do, and what each moment
of a game does to them. The rules, addresses and looks are ``core/room_lights.py``'s; the settings are kept by the maker's
adapter (``plugins/<maker>/room_lights.py``): in the project, or with the title's modes (PAD-2529).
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
        # parity: Spike 1's kernel has no networking, so its game cannot reach a light (PAD-2575)
        # and a SAM machine has no networking at all (PAD-2756)
        caps = getattr(self.mfr, 'capabilities', None)
        if getattr(caps, 'spike1_modes', False) or getattr(caps, 'sam_feed', False) \
                or getattr(caps, 'whitestar_feed', False):
            return None
        return importlib.import_module('pinball_decryptor.plugins.%s.room_lights' % self.mfr.key)

    def _lights_at(self, mod):
        """``(where the settings are kept, the game)`` as *mod* takes them: the project and its title, or the picked
        card's title label for both; ``""`` when there is nowhere to keep them yet."""
        if mod.BY_TITLE:
            modes = self.window.service('modes')
            try:
                label = modes._title_feed()[1] or ''
            except Exception:                               # noqa: BLE001 - no card picked, or no Modes tab
                label = ''
            return label, label
        project = self._project()
        return (project, mod.game(project)) if project and os.path.isdir(project) else ('', None)

    def _lights_missing(self, project, mod, game):
        """Why the page cannot be used yet, or ''."""
        if mod.BY_TITLE:
            return mod.refusal(game)
        why = self._online_missing(project)
        if why:
            return (why.replace('the Score feed and Online co-op', 'the room lights')
                    .replace('Score feed and Online co-op', 'Room lights'))
        why = mod.refusal(game)
        return 'Room lights cannot be put on cards from this project: %s' % why if why else ''

    def _publish_lights(self, note=None, kind=''):
        mod = self._lights_mod()
        if mod is None:
            self.set(lights=None)
            return
        if note is not None:
            self._lights_note = (note, kind)
        where, game = self._lights_at(mod)
        if where != getattr(self, '_lights_for', None):     # another project: the last one's answers are not its own
            self._lights_for, self._light_notes = where, {}
            if note is None:
                self._lights_note = ('', '')
        missing = self._lights_missing(self._project(), mod, game)
        rec = mod.load(where) if where else RL.default()
        notes = self._light_notes or {}
        known = mod.moments(game)
        moments = []
        for key, name, looks, _d in RL.MOMENTS:
            moments.append(dict(key=key, name=name, known=key in known, looks=[[x, RL.LOOK_NAMES[x]] for x in looks],
                                **rec['looks'][key]))
        self.set(lights=dict(
            missing=missing, goes='' if missing else mod.goes(game), on=rec['on'], max=RL.LIGHTS_MAX, moments=moments,
            lights=[dict(kind=l['kind'], title=RL.title(l), address=l['address'],
                         entities=', '.join(l.get('entities') or ()), note=notes.get(l['address'], ('', ''))[0],
                         note_kind=notes.get(l['address'], ('', ''))[1]) for l in rec['lights']],
            note=self._lights_note[0], note_kind=self._lights_note[1],
            busy=self.get('lights_busy') or ''))

    def _lights_change(self, change, note=''):
        """Load the settings, ``change(rec)`` them and keep them; a ValueError is said under the card."""
        mod = self._lights_mod()
        where = self._lights_at(mod)[0] if mod is not None else ''
        if not where:
            return False
        rec = mod.load(where)
        try:
            change(rec)
        except ValueError as e:
            self._publish_lights(str(e), 'err')
            return False
        mod.save(where, rec)
        if mod.BY_TITLE:                                    # its file is one of the title's: the Write list reads it again
            self.window.service('modes').title_changed(where)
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
        mod = self._lights_mod()
        where = self._lights_at(mod)[0] if mod is not None else ''
        if not where or kind not in RL.KINDS or self.get('lights_busy'):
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
            self.ctx.loop.post(self._light_added, where, light, said)
        threading.Thread(target=work, daemon=True, name='pad-room-light-add').start()
        return True

    def _light_added(self, where, light, said):
        self.set(lights_busy='')
        if where != self._lights_at(self._lights_mod())[0]:     # another project was picked meanwhile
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
        mod = self._lights_mod()
        where = self._lights_at(mod)[0] if mod is not None else ''
        if not where or self.get('lights_busy'):
            return False
        rec = mod.load(where)
        if not rec['lights']:
            return False
        self.set(lights_busy=busy)
        self._publish_lights('')

        def work():
            answer = job(rec['lights'], rec['looks'])

            def back():
                self.set(lights_busy='')
                if where == self._lights_at(self._lights_mod())[0]:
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
        mod = self._lights_mod()
        where, game = self._lights_at(mod) if mod is not None else ('', None)
        rec = mod.load(where) if where else RL.default()
        if not 0 <= int(index) < len(rec['lights']) or rec['lights'][int(index)]['kind'] != 'ha':
            return ''
        return RL.ha_automation(rec['lights'][int(index)], mod.name(game))
