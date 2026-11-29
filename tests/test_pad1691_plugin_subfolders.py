"""PAD-1691: spike-pinball-bluetooth v0.5.0 keeps one of its files a folder down (``adapters/rtl8761bu-init.sh``,
which its ``radio-start.sh`` runs from that path).  The Plugins tab refused the release ("... holds
'adapters/rtl8761bu-init.sh', which is not a plain file at its top level"); now a release's files may sit one
folder down, and a card build and "Put it on the machine now" place them there and take them away again."""
import hashlib
import shutil
import subprocess
import sys
import tarfile

import pytest

from pinball_decryptor.core import bluetooth_card as BT, card_plugins as P
from pinball_decryptor.core.card_plugins import PluginError
from tests.test_pad1554_bluetooth_plugin import (ARM64, ARMV7, STOCK, Live, Web, _card, archive, plugin,  # noqa: F401
                                                 store)
from tests.test_wifi_card import node

ADAPTER = 'adapters/rtl8761bu-init.sh'


def v050(mark=b'five', adapter=True):
    """A release laid out as v0.5.0's is: the armv7 archive has btusb-init.sh and adapters/rtl8761bu-init.sh."""
    common = {'menu.so': b'\x7fELF menu ' + mark, 'spikebt': b'\x7fELF helper ' + mark * 4000,
              'run-live.sh': b'#!/bin/sh\n# launcher ' + mark + b'\n', 'rollback.sh': b'#!/bin/sh\n',
              'LICENSE': b'GPL 2\n', 'NOTICE.md': b'notice\n'}
    s2 = dict(common, **{'radio-start.sh': b'#!/bin/sh\nsh "$base/adapters/rtl8761bu-init.sh"\n',
                         'btusb.ko': b'ko ' + mark, 'btusb-init.sh': b'#!/bin/sh\n# btusb\n'})
    if adapter:
        s2[ADAPTER] = b'#!/bin/sh\n# RTL8761BU ' + mark + b'\n'
    blobs = {ARMV7: archive(s2), ARM64: archive(common)}
    sums = ''.join('%s  %s\n' % (hashlib.sha256(d).hexdigest(), n) for n, d in blobs.items()).encode()
    return blobs, sums


def _install(plugin, tag, rel):
    fake = plugin[0]
    P.install(fake, tag, opener=Web({tag: rel}))
    return P.files(fake, 'armv7')[1]


def test_a_release_may_keep_files_one_folder_down_and_nothing_further():
    p = BT.PLUGIN
    good = {'menu.so': b'm', 'spikebt': b's', 'run-live.sh': b'r', ADAPTER: b'#!/bin/sh\n'}
    got = P.unpack(p, 'arm64', archive(good))
    assert set(got) == set(good) | {'SHA256SUMS'} and got[ADAPTER] == (b'#!/bin/sh\n', 0o755)
    folder = tarfile.TarInfo('adapters')                    # a tar that lists the folder itself is the same
    folder.type = tarfile.DIRTYPE
    assert set(P.unpack(p, 'arm64', archive(good, extra=[folder]))) == set(got)
    assert P.parse_sums('%s  %s\n' % ('0' * 64, ADAPTER)) == {ADAPTER: '0' * 64}
    for bad in ('a/b/c.sh', 'adapters/../x', '../up', '/etc/x', 'adapters/.hidden', 'adapters//x'):
        with pytest.raises(PluginError, match='not a plain file this app can place'):
            P.unpack(p, 'arm64', archive(dict(good, **{bad: b'x'}), sums=False))
    with pytest.raises(PluginError, match='as a file and as a folder'):
        P.unpack(p, 'arm64', archive(dict(good, adapters=b'x')))
    for bad in ('a/b/c', '../x'):
        with pytest.raises(PluginError, match='does not read'):
            P.parse_sums('%s  %s\n' % ('0' * 64, bad))


def test_the_card_gets_the_folder_and_loses_it_when_a_release_or_off_says(tmp_path, store, plugin):
    image = _card(tmp_path)
    out = tmp_path / 'out.raw'
    shutil.copyfile(image, out)
    members = _install(plugin, 'v0.5.0', v050())
    assert P.installed(plugin[0])['tag'] == 'v0.5.0'
    assert 'v0.5.0' in BT.apply_to_build(str(image), str(out), {'enabled': True})
    got = node(out, BT.DIR + '/' + ADAPTER)
    assert got['data'] == members[ADAPTER][0] and got['mode'] & 0o7777 == 0o755 and got['uid'] == 0
    assert node(out, BT.DIR + '/adapters')['mode'] & 0o170000 == 0o040000
    info = BT.inspect_image(str(out))
    assert info['enabled'] and info['release'] == 'v0.5.0'
    text = BT.apply_to_build(str(image), str(out), {'enabled': True})          # already so: nothing rewritten
    assert 'v0.5.0' in text and BT.inspect_image(str(out))['enabled']
    # a release with no such folder: its files go and the folder with them
    _install(plugin, 'v0.5.1', v050(b'six', adapter=False))
    BT.apply_to_build(str(image), str(out), {'enabled': True})
    assert node(out, BT.DIR + '/adapters') is None and BT.inspect_image(str(out))['release'] == 'v0.5.1'
    _install(plugin, 'v0.5.0', v050())
    BT.apply_to_build(str(image), str(out), {'enabled': True})
    assert node(out, BT.DIR + '/' + ADAPTER) is not None
    BT.apply_to_build(str(image), str(out), {'enabled': False})
    assert node(out, BT.DIR) is None and node(out, BT.MONITOR)['data'].decode() == STOCK


def test_the_machine_gets_the_folder_and_loses_it_when_a_release_or_off_says(store, plugin):
    members = _install(plugin, 'v0.5.0', v050())
    m = Live({BT.MONITOR: STOCK.encode()})
    assert BT.to_machine(m, True)['result'] == 'done'
    assert m.files[BT.DIR + '/' + ADAPTER] == [members[ADAPTER][0], 0o755]
    made = next(s for s in m.ran if s.startswith('mkdir -p') and BT.DIR in s)
    assert BT.DIR + '/adapters' in made
    assert BT.to_machine(m, True)['result'] == 'already'
    _install(plugin, 'v0.5.1', v050(b'six', adapter=False))
    assert BT.to_machine(m, True)['result'] == 'done' and BT.DIR + '/' + ADAPTER not in m.files
    put = [s for s in m.ran if 'PAD_PUT' in s][-1]
    assert put.index("rm -f '%s/%s'" % (BT.DIR, ADAPTER)) < put.index("rmdir '%s/adapters'" % BT.DIR)
    _install(plugin, 'v0.5.0', v050())
    BT.to_machine(m, True)
    assert BT.to_machine(m, False)['result'] == 'done'
    off = [s for s in m.ran if 'PAD_PUT' in s][-1]
    assert off.index("rmdir '%s/adapters'" % BT.DIR) < off.index("rmdir '%s'" % BT.DIR)
    assert not [p for p in m.files if p.startswith(BT.DIR + '/')]


def test_the_machines_probe_lists_one_folder_down_in_a_real_shell(tmp_path):
    sh = shutil.which('sh')
    if not sh or sys.platform == 'win32':
        pytest.skip('a POSIX sh is required')
    d = tmp_path / 'spikebt'
    (d / 'adapters').mkdir(parents=True)
    (d / 'menu.so').write_bytes(b'm')
    (d / ADAPTER).write_bytes(b'a')
    out = subprocess.run([sh, '-c', BT.PROBE.replace(BT.DIR, str(d))], capture_output=True, text=True).stdout
    lines = out.splitlines()
    assert 'sub adapters' in lines and 'file ' + ADAPTER in lines and 'file menu.so' in lines
    assert not [l for l in lines if l.startswith('odd ')]
    (d / 'adapters' / 'deeper').mkdir()
    out = subprocess.run([sh, '-c', BT.PROBE.replace(BT.DIR, str(d))], capture_output=True, text=True).stdout
    assert 'odd adapters/deeper' in out.splitlines()
