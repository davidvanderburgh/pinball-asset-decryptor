"""PAD-2852: a multi-boot card is never the open project's build, so the flash does not ask for one; and "Keep my
network settings on this card" works with "Only the boot menu" on a Spike 2 card."""
import contextlib
import importlib
import json
import shutil
import subprocess

import pytest

from pinball_decryptor.core import card_extras as E
from pinball_decryptor.core import elevated_flash as EF
from pinball_decryptor.core import (network_apply, network_keep, rawdevice as RD, remote_buttons, remote_setup,
                                    ssh_card, ssh_spike3, wifi_card)
from pinball_decryptor.core.card_extras import ExtrasError
from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
from tests.test_flash_keep_data import _open
from tests.test_remote_buttons import STOCK
from tests.test_wifi_card import build
from tests.webui_harness import web_app

PIPE = importlib.import_module('pinball_decryptor.plugins.stern.pipeline')
RECORD = 'usr/local/codeselect/build.json'
MENU = 'usr/local/codeselect/images.conf'


def _record(count):
    return json.dumps({'tool': 'mkmulticard', 'images': [{'title': 'Game %d' % i} for i in range(count)]}).encode()


def _image(folder, count=2):
    folder.mkdir()
    return build(folder, extra={RECORD: _record(count), MENU: b'heading=OLD MENU\n',
                                'etc/init.d/game_monitor': STOCK.encode(),
                                'etc/passwd': b'root:x:0:0:root:/home/root:/bin/sh\n',
                                'etc/fstab': b'/dev/mmcblk0p5 /data ext4 defaults 0 2\n',
                                'etc/inittab': b'id:5:initdefault:\nl5:5:wait:/etc/init.d/rc 5\n'})


def _project(tmp_path, wifi=True, buttons=False):
    folder = tmp_path / 'project'
    folder.mkdir()
    E.save_wifi(str(folder), wifi)
    if buttons:
        E.save_buttons(str(folder), True)
    return str(folder)


def _p2(path):
    with open(path, 'rb') as f:
        part = next(p for p in ssh_card._partitions(f) if p[0] == 2)
        f.seek(part[2])
        return f.read(part[3])


# --------------------------------------------------------------- the check before a flash
def test_a_multiboot_card_is_not_measured_against_the_open_project(tmp_path):
    multi, project = _image(tmp_path / 'multi'), _project(tmp_path)
    with pytest.raises(ExtrasError, match='Build the complete image first'):
        wifi_card.guard_flash(project, str(multi))      # what the user was told, whatever the card was made from
    ssh_card.guard_flash(project, str(multi))
    E.save_buttons(project, True)
    ssh_card.guard_flash(project, str(multi))


def test_wifi_off_in_the_project_does_not_refuse_a_multiboot_card_that_has_it(tmp_path):
    multi, out = _image(tmp_path / 'multi'), tmp_path / 'on.raw'
    shutil.copyfile(multi, out)
    wifi_card.apply_to_build(str(multi), str(out), {'enabled': True})
    ssh_card.guard_flash(_project(tmp_path, wifi=False), str(out))


@pytest.mark.parametrize('extra', [{RECORD: _record(1)}, {RECORD: _record(0)}, {RECORD: b'not json'}, {}])
def test_any_other_image_still_needs_the_projects_build(tmp_path, extra):
    plain = build(tmp_path, extra=extra)
    assert not ssh_card.is_multiboot(str(plain))
    with pytest.raises(ExtrasError, match='Build the complete image first'):
        ssh_card.guard_flash(_project(tmp_path), str(plain))


def test_an_unfinished_multiboot_image_is_still_refused(tmp_path):
    multi = _image(tmp_path / 'multi')
    ssh_card.pending_marker(str(multi)).write_text('')
    with pytest.raises(ExtrasError, match='incomplete SSH preparation'):
        ssh_card.guard_flash('', str(multi))


def test_a_spike3_multiboot_card_is_known_by_the_record_in_its_games(tmp_path, monkeypatch):
    fs = tmp_path / 'root.img'
    build(tmp_path, extra={'pad/build.json': _record(3)})
    monkeypatch.setattr(ssh_card, 'system_partition', lambda f, size: ((2, 0x83, 0, 0), True))
    opened = []

    class Volume:
        size = fs.stat().st_size

        def __init__(self, f):
            self.seek, self.read = f.seek, f.read

    @contextlib.contextmanager
    def games(path, role, **_k):
        opened.append(role)
        with open(fs, 'rb') as f:
            yield Volume(f)
    monkeypatch.setattr(ssh_spike3, 'open_volume', games)
    assert ssh_card.is_multiboot(str(fs)) and opened == ['games']

    def locked(*_a, **_k):
        raise ExtrasError('no key')
    monkeypatch.setattr(ssh_spike3, 'open_volume', locked)
    assert not ssh_card.is_multiboot(str(fs))


# --------------------------------------------------------------- only the boot menu, with the network settings
def _change_menu(image, text, tmp_path):
    """The Multi-boot tab's Update: another menu in the image's system partition."""
    part, new = tmp_path / 'p2.img', tmp_path / 'images.conf'
    part.write_bytes(_p2(image))
    new.write_bytes(text)
    for command in ('rm /' + MENU, 'write %s /%s' % (new, MENU)):
        subprocess.run(['debugfs', '-w', '-R', command, str(part)], check=True, capture_output=True)
    with open(image, 'r+b') as f:
        f.seek(1 << 20)
        f.write(part.read_bytes())


def _on(card, tmp_path):
    """``(menu, wifi on, buttons on)`` of the card, its filesystem checked."""
    part = tmp_path / 'check.img'
    part.write_bytes(_p2(card))
    subprocess.run(['e2fsck', '-fn', str(part)], check=True, capture_output=True)
    with open(part, 'rb') as f:
        r = Ext4Reader(f, 0, part.stat().st_size)
        return (ssh_card._read(r, '/' + MENU), wifi_card.inspect_root(r)['enabled'],
                remote_buttons.inspect_root(r)['enabled'])


@pytest.fixture
def card(tmp_path, monkeypatch):
    """A file every part of the flash takes for the SD card in the reader."""
    path = str(tmp_path / 'sdcard')

    def is_card(p):
        return str(p) == path
    for mod in (RD, EF, PIPE, remote_setup):
        monkeypatch.setattr(mod, 'is_device_path', is_card)
    monkeypatch.setattr(EF, 'is_admin', lambda: True)
    monkeypatch.setattr(RD, 'system_disk_refusal', lambda p: '')
    monkeypatch.setattr(RD, '_FLASH_CHUNK', 1 << 20)
    monkeypatch.setenv('PAD_CARD_RECORD', str(tmp_path / 'records.json'))
    return path


def _flash(image, card, project, **kwargs):
    logs, done = [], []
    PIPE.SternFlashImagePipeline(str(image), card, lambda t, level='info': logs.append(t), lambda i: None,
                                 lambda *a: None, lambda ok, s: done.append((ok, s)), network_from=project,
                                 **kwargs).run()
    return logs, done[-1]


@pytest.mark.skipif(not (shutil.which('debugfs') and shutil.which('e2fsck')),
                    reason='real filesystem tools required')
def test_a_menu_write_puts_the_settings_back_on_every_time(tmp_path, card):
    image, project = _image(tmp_path / 'multi'), _project(tmp_path, buttons=True)
    shutil.copyfile(image, card)
    for text in (b'heading=SECOND MENU\n', b'heading=THIRD MENU\n', b'heading=THIRD MENU\n'):
        _change_menu(image, text, tmp_path)
        before = image.read_bytes()
        logs, done = _flash(image, card, project, menu_only=True)
        assert done[0] is True, done
        assert _on(card, tmp_path) == (text, True, True)
        assert image.read_bytes() == before, 'the image file is only read'
        assert 'The boot menu is on the card. Putting your network settings on it...' in logs
    # and the record of what the card holds was not fooled: without the tick it is the image again, byte for byte
    assert _flash(image, card, None, menu_only=True)[1][0] is True
    assert _p2(card) == _p2(image)


def test_a_menu_write_makes_no_copy_and_hands_the_options_on(tmp_path, monkeypatch):
    calls, seen = [], []
    monkeypatch.setattr(network_apply, 'to_card', lambda path, **k: calls.append(k) or 'ready')
    monkeypatch.setattr(ssh_spike3, 'key_for', lambda *a, **k: pytest.fail('a Spike 2 card has no key'))
    monkeypatch.setattr(PIPE, 'is_device_path', lambda p: True)
    monkeypatch.setattr(PIPE, 'flash_image_with_privileges', lambda img, dev, **k: seen.append((img, k)) or 7)
    image = tmp_path / 'multi.raw'
    image.write_bytes(b'\0' * 2048)
    _logs, done = _flash(image, '/dev/fake', _project(tmp_path), menu_only=True)
    assert done[0] is True and calls[0]['check_only'] is True
    assert seen[0][0] == str(image) and seen[0][1]['menu_only'] is True
    job = seen[0][1]['network']
    assert job == {'ssh': None, 'wifi': {'enabled': True, 'band5': False}, 'buttons': None}
    json.dumps(job)                         # it goes to the elevated helper as a file
    network_apply.after_flash('/dev/fake', job)
    assert calls[1]['wifi'] == job['wifi'] and calls[1]['key_source'] is None


@pytest.mark.parametrize('newer', [True, False])
def test_an_image_with_the_newer_wifi_driver_keeps_it(tmp_path, monkeypatch, newer):
    """A multi-boot image made with the 5 GHz tick on, flashed from a project without it: refused for want of
    Stern's own driver, on both ways the options go on (found on a real multi-boot image)."""
    monkeypatch.setattr(wifi_card, 'inspect_image', lambda image: {'band5_supported': True, 'stern_module': not newer})
    monkeypatch.setattr(network_apply, 'to_card', lambda path, **k: 'ready')
    project, folder = _project(tmp_path), tmp_path / 'staged'
    folder.mkdir()
    want = {'enabled': True, 'band5': newer}
    assert network_keep.flash_job(project, 'multi.raw', platform='stern-spike2')['wifi'] == want
    network_keep.stage_project(project, str(folder), image='multi.raw')
    assert E.load_wifi(str(folder)) == want
    assert E.load_wifi(project) == {'enabled': True, 'band5': False}, 'the project itself is left alone'


def test_what_cannot_go_on_says_how_to_write_without_it(tmp_path, monkeypatch):
    def refuse(*_a, **_k):
        raise ExtrasError('No room.')
    monkeypatch.setattr(network_keep, 'flash_job', refuse)
    monkeypatch.setattr(PIPE, 'is_device_path', lambda p: True)
    monkeypatch.setattr(PIPE, 'flash_image_with_privileges', lambda *a, **k: pytest.fail('the card was written'))
    image = tmp_path / 'multi.raw'
    image.write_bytes(b'\0' * 2048)
    _logs, done = _flash(image, '/dev/fake', _project(tmp_path), menu_only=True)
    assert done[0] is False and 'The card was not changed.' in done[1] and 'untick Keep my network' in done[1]


@pytest.mark.parametrize('admin', [True, False])
def test_the_helper_does_it_under_one_prompt_and_never_ejects(tmp_path, monkeypatch, admin):
    order, job, prompts = [], {'ssh': None, 'wifi': {'enabled': True, 'band5': False}, 'buttons': None}, []

    def menu(img, dev, *, log=None, progress=None, cancel=None, verify=True, on_verify_start=None, on_card=None,
             full_check=False):                                 # the real one's arguments: it takes no eject
        order.append('menu')
        return 7
    monkeypatch.setattr(EF, 'flash_menu_to_device', menu)
    monkeypatch.setattr(network_apply, 'after_flash', lambda dev, network, **_k: order.append(network))
    monkeypatch.setattr(RD, '_eject_device', lambda *a, **k: order.append('eject'))
    monkeypatch.setattr(EF, 'is_admin', lambda: admin)
    monkeypatch.setattr(EF, 'is_device_path', lambda p: True)
    monkeypatch.setattr(RD, 'system_disk_refusal', lambda p: '')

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
    assert EF.flash_image_with_privileges('card.raw', '/dev/fake', menu_only=True, network=job) == 7
    assert order == ['menu', job] and len(prompts) == (0 if admin else 1)


# --------------------------------------------------------------- the dialog
def test_the_tick_stays_live_with_only_the_boot_menu(tmp_path, monkeypatch):
    monkeypatch.setattr(network_keep, 'options', lambda project, *platform: {'wifi': {'enabled': True}})
    monkeypatch.setattr(RD, 'menu_write_plan', lambda image: {'write': [], 'prove': [], 'sector': 512})
    image = tmp_path / 'multi.raw'
    image.write_bytes(b'\0' * 2048)
    with web_app(tmp_path, mfr='stern') as w:
        _open(w, tmp_path, monkeypatch, changed=False)
        w.call('write.flash_set', 'build', False)
        w.call('write.flash_set', 'image_path', str(image))
        w.call('write.flash_set', 'menu', True)
        f = w.state('write')['flash_dlg']
        assert f['menu'] is True and f['net_enabled'] is True and f['net_keep'] is True
        assert 'once the boot menu is written' in f['net_note'] and 'copy' not in f['net_note']
        w.call('write.flash_set', 'keep_network', False)
        f = w.state('write')['flash_dlg']
        assert f['net_keep'] is False and f['net_note'] == ''
        w.call('write.flash_set', 'menu', False)
        assert w.state('write')['flash_dlg']['net_keep'] is False
        w.call('write.flash_close')
