"""PAD-2380: a Spike 3 build carries the remote-buttons choice, and "Keep my network settings on this card" works on
a Spike 3 card: tried on the image first, put on the card after the flash, under the flash's one prompt."""
import base64
import json
import os

import pytest

from pinball_decryptor.core import card_extras as E
from pinball_decryptor.core import elevated_flash as EF
from pinball_decryptor.core import network_apply, network_keep, rawdevice, remote_buttons, ssh_card, ssh_spike3
from pinball_decryptor.plugins.stern import pipeline as PIPE
from pinball_decryptor.plugins.stern import spike3
from pinball_decryptor.plugins.stern import spike3_write as W
from pinball_decryptor.plugins.stern.manufacturer import SternManufacturer

KEY = 'ssh-ed25519 ' + base64.b64encode(b'\0\0\0\x0bssh-ed25519\0\0\0 ' + b'\x58' + b'\x66' * 31).decode() + ' me@pc'


def _build(tmp_path, monkeypatch, apply):
    source, out, project = tmp_path / 'source.raw', tmp_path / 'built.raw', tmp_path / 'project'
    source.write_bytes(b'original')
    project.mkdir()
    E.save_buttons(str(project), True)
    monkeypatch.setattr(spike3, 'is_spike3_card', lambda *a: True)
    monkeypatch.setattr(remote_buttons, 'inspect_image', lambda *a, **k: {'supported': True, 'reason': '',
                                                                          'enabled': False})
    monkeypatch.setattr(remote_buttons, 'apply_to_build', apply)
    seen = {}

    def write(*_a, **kw):
        seen.update(kw)
        out.write_bytes(b'copied')
        return (0, 0, 0, 0)
    monkeypatch.setattr(W, 'write_card', write)
    done = []
    W.Spike3WritePipeline(str(source), str(project), str(out), lambda *a: None, lambda *a: None, lambda *a: None,
                          lambda ok, msg: done.append((ok, msg))).run()
    return out, seen, done


def test_a_project_with_only_remote_buttons_builds_and_carries_them(tmp_path, monkeypatch):
    put = []
    out, seen, done = _build(tmp_path, monkeypatch,
                             lambda o, b, config, **k: put.append((str(b), config['enabled'])) or 'Remote buttons on.')
    assert seen.get('allow_empty') is True
    assert put == [(str(out), True)]
    assert done[-1][0] is True and 'Remote buttons on.' in done[-1][1]
    assert not ssh_card.pending_marker(out).exists()


def test_buttons_that_fail_leave_no_card_to_flash(tmp_path, monkeypatch):
    def fail(*_a, **_k):
        raise OSError('no debugfs')
    out, _seen, done = _build(tmp_path, monkeypatch, fail)
    assert done[-1][0] is False and 'no debugfs' in done[-1][1] and not out.exists()


# --------------------------------------------------------------- the flash: network settings after the image
def _project(tmp_path, ssh=True, buttons=True, wifi=False):
    project = tmp_path / 'net-project'
    project.mkdir()
    if ssh:
        E.save(str(project), True, KEY)
    if buttons:
        E.save_buttons(str(project), True)
    if wifi:
        E.save_wifi(str(project), True, False)
    return str(project)


class Keys:
    path, _image_id = 'C:/me/.pad/keys.json', 'an-image'


def test_a_flash_job_is_tried_on_the_image_and_holds_no_secret(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(ssh_spike3, 'key_for', lambda p, key_source=None: Keys())
    monkeypatch.setattr(network_apply, 'to_card', lambda path, **k: calls.append((path, k)) or 'ready')
    job = network_keep.flash_job(_project(tmp_path, wifi=True), 'card.raw')
    assert [c[0] for c in calls] == ['card.raw'] and calls[0][1]['check_only'] is True
    assert calls[0][1].get('wifi') is None, 'Spike 3 has no Wi-Fi start-up option'
    assert set(job) == {'ssh', 'buttons', 'key_file', 'key_image_id'} and job['key_file'] == Keys.path
    assert job['ssh']['enabled'] and KEY.split()[1] in str(job['ssh']['public_keys']) and job['buttons'] == {
        'enabled': True}
    json.dumps(job)                         # it goes to the elevated helper as a file


def test_nothing_to_put_on_makes_no_job(tmp_path, monkeypatch):
    monkeypatch.setattr(ssh_spike3, 'key_for', lambda p, key_source=None: Keys())
    monkeypatch.setattr(network_apply, 'to_card', lambda path, **k: 'already')
    project = _project(tmp_path)
    assert network_keep.flash_job(project, 'card.raw') is None
    empty = tmp_path / 'empty'
    empty.mkdir()
    monkeypatch.setattr(network_apply, 'to_card', lambda *a, **k: pytest.fail('nothing is on'))
    assert network_keep.flash_job(str(empty), 'card.raw') is None


def _flash(tmp_path, monkeypatch, flash, project):
    image = tmp_path / 'card.raw'
    image.write_bytes(b'\0' * 2048)
    monkeypatch.setattr(PIPE, 'is_device_path', lambda p: True)
    monkeypatch.setattr(PIPE, 'flash_image_with_privileges', flash)
    logs, done = [], []
    PIPE.SternFlashImagePipeline(str(image), '/dev/fake', lambda t, level='info': logs.append(t), lambda i: None,
                                 lambda *a: None, lambda ok, s: done.append((ok, s)), network_from=project,
                                 spike3=True).run()
    return image, logs, done


def test_the_image_itself_is_flashed_and_the_settings_follow_it(tmp_path, monkeypatch):
    job = {'ssh': {'enabled': True}, 'buttons': None, 'key_file': 'k', 'key_image_id': None}
    monkeypatch.setattr(network_keep, 'flash_job', lambda *a, **k: job)
    seen = []
    image, logs, done = _flash(tmp_path, monkeypatch,
                               lambda img, dev, **k: seen.append((img, k.get('network'))) or 2048,
                               _project(tmp_path))
    assert seen == [(str(image), job)], 'the image goes on as it is, no 62 GB copy'
    assert done[-1][0] is True and PIPE.FORGETS_WIFI_S3 in logs and PIPE.FORGETS_WIFI not in logs
    assert sorted(p.name for p in tmp_path.iterdir()) == ['card.raw', 'net-project']


def test_what_cannot_go_on_is_refused_before_the_card_is_touched(tmp_path, monkeypatch):
    def refuse(*_a, **_k):
        raise E.ExtrasError('Unlock this card first.')
    monkeypatch.setattr(network_keep, 'flash_job', refuse)
    _i, _l, done = _flash(tmp_path, monkeypatch, lambda *a, **k: pytest.fail('the card was written'),
                          _project(tmp_path))
    assert done[-1][0] is False and 'Unlock this card first.' in done[-1][1]
    assert 'The card was not changed.' in done[-1][1]


def test_settings_that_fail_after_the_flash_say_the_image_is_on_the_card(tmp_path, monkeypatch):
    monkeypatch.setattr(network_keep, 'flash_job', lambda *a, **k: {'ssh': None, 'buttons': {'enabled': True}})

    def flash(*_a, **_k):
        raise EF.NetworkNotKept('the card was pulled out.')
    _i, _l, done = _flash(tmp_path, monkeypatch, flash, _project(tmp_path))
    assert done[-1][0] is False
    assert 'The image is on the card, but your network settings are not: the card was pulled out.' in done[-1][1]


# --------------------------------------------------------------- the elevated helper's side of it
@pytest.mark.parametrize('fails', [False, True])
def test_the_helper_puts_them_on_after_the_image_under_one_prompt(tmp_path, monkeypatch, fails):
    order, job = [], {'ssh': None, 'buttons': {'enabled': True}, 'key_file': 'k', 'key_image_id': None}

    def after(device, network, **_k):
        order.append(('network', device, network))
        if fails:
            raise E.ExtrasError('no room')
    monkeypatch.setattr(network_apply, 'after_flash', after)
    monkeypatch.setattr(EF, 'flash_image_to_device', lambda img, dev, **k: order.append(('image', dev, k.get('eject'))) or 7)
    monkeypatch.setattr(rawdevice, '_eject_device', lambda dev, log=None: order.append(('eject', dev)))
    monkeypatch.setattr(EF, 'is_admin', lambda: False)
    monkeypatch.setattr(EF, 'is_device_path', lambda p: True)
    monkeypatch.setattr(rawdevice, 'system_disk_refusal', lambda p: '')
    prompts = []

    class Run:
        returncode = 0

        def poll(self):
            return 0

        def __getattr__(self, name):
            return lambda *a, **k: None

    def spawn(ipc):
        prompts.append(ipc)
        EF.run_helper_main(['--flash-helper', ipc])
        return Run()
    monkeypatch.setattr(EF, '_spawn_elevated_helper', spawn)
    if fails:
        with pytest.raises(EF.NetworkNotKept, match='no room'):
            EF.flash_image_with_privileges('card.raw', '/dev/fake', network=job)
    else:
        assert EF.flash_image_with_privileges('card.raw', '/dev/fake', network=job) == 7
    # the card stays in the reader for the settings, and is ejected once they are on
    want = [('image', '/dev/fake', False), ('network', '/dev/fake', job)]
    assert order == want + ([] if fails else [('eject', '/dev/fake')]) and len(prompts) == 1


def test_the_key_is_read_again_from_its_file(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern.spike3_keys import Spike3KeySource
    path = tmp_path / 'keys.json'
    path.write_text('{}', encoding='utf-8')
    assert Spike3KeySource.from_keyfile(str(path)).path == os.path.abspath(str(path))
    seen = {}
    monkeypatch.setattr(network_apply, 'to_card', lambda dev, **k: seen.update(k, dev=dev) or 'done')
    network_apply.after_flash('/dev/fake', {'ssh': None, 'buttons': {'enabled': True}, 'key_file': str(path),
                                            'key_image_id': 'an-image'})
    assert seen['dev'] == '/dev/fake' and seen['key_source'].path == str(path) and 'check_only' not in seen


# --------------------------------------------------------------- the dialog
def test_spike3_offers_it_and_spike1_does_not(tmp_path):
    m = SternManufacturer()
    got = {}
    for era in ('spike1', 'spike2', 'spike3'):
        m.set_era(era)
        got[era] = (m.flash_keep_network, m.flash_network_platform)
    assert got['spike3'] == (True, 'stern-spike3') and got['spike2'] == (True, 'stern-spike2')
    assert got['spike1'][0] is False
    project = _project(tmp_path, ssh=False, buttons=False, wifi=True)
    assert network_keep.said(project) and not network_keep.said(project, network_keep.SPIKE3)


def test_the_dialogs_note_says_what_a_spike3_flash_does():
    from pinball_decryptor.webui.write_dialogs import FlashDialog
    note = FlashDialog.NET_NOTE_S3 % 'remote access'
    assert 'once the image is written' in note and 'forgets its Wi-Fi network' in note
