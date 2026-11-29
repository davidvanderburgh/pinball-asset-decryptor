"""PAD-1685: one USB stick that is Wi-Fi and Bluetooth in one, on a Stern Spike 2 machine.

With the Bluetooth headphones plugin on a Spike 2 card PAD adds, beside the plugin: a btusb.ko that can start
Realtek chips (the plugin's own cannot, and cannot take a composite stick's Bluetooth interface at all), Realtek's
Bluetooth firmware, Realtek's RTL8821CU Wi-Fi driver, a switch for sticks that arrive as their driver disc, and the
start-up script that loads the drivers before the game.  Proven on the card's own kernel in QEMU with fake devices
(docs/validation/2026-11-28-pad-1685-realtek-adapters/README.md); these tests hold the bundle, the card and the words.
"""
import hashlib
import json
import re
import shutil

import pytest

from pinball_decryptor.core import bluetooth_card as BT, bluetooth_rtl as RTL, wifi_card
from pinball_decryptor.core.card_extras import ExtrasError
from pinball_decryptor.webui import help_content
from pinball_decryptor.webui.tabs import plugins
from tests.test_pad1554_bluetooth_plugin import _card, _installed, plugin, store  # noqa: F401 - fixtures
from tests.test_wifi_card import node

KERNEL = b'vermagic=3.14.28_1.0.0_ga-wandboard+g08f5291 SMP preempt mod_unload modversions ARMv7 p2v8 '
DOES_BOTH = 'Wi-Fi and Bluetooth in one'


# ------------------------------------------------------------------ the bundle
def test_the_bundle_is_whole_and_each_file_is_the_one_committed():
    files = RTL.files()
    assert sorted(files) == sorted(RTL.FILES)
    for p, (name, mode, digest) in RTL.FILES.items():
        data = (RTL.RESOURCES / name).read_bytes()
        assert digest is None or hashlib.sha256(data).hexdigest() == digest, name
        assert files[p][1] == mode and (digest is not None or b'\r' not in files[p][0]), p
    # the two drivers are for the card's kernel and say what they take
    for ko in (RTL.MODULE, RTL.WIFI_MODULE, RTL.WIFI6_MODULE):
        assert KERNEL in files[ko][0], ko
    bt = files[RTL.MODULE][0]
    assert b'alias=usb:v*p*d*dc*dsc*dp*icE0isc01ip01in*' in bt          # a composite stick's Bluetooth interface
    # (PAD-1689: v6.6's loader keeps the names without .bin and adds it when loading)
    assert b'btrtl_setup_realtek' in bt and b'rtl_bt/rtl8822b_fw' in bt and b'rtl_bt/rtl8761bu_fw' in bt
    assert b'alias=usb:v0BDApC820' in files[RTL.WIFI_MODULE][0]          # TP-Link Archer T2UB Nano
    sw = files[RTL.SWITCH][0]
    assert sw[:4] == b'\x7fELF' and sw[18] == 40 and files[RTL.SWITCH][1] == 0o755   # 32-bit ARM, runnable
    # every chip whose firmware is bundled has its file pair, and the licence travels with them
    names = {p.rsplit('/', 1)[1] for p in files if p.startswith(RTL.FW_DIR + '/')}
    assert names == {'rtl8822b_fw.bin', 'rtl8822b_config.bin', 'rtl8821c_fw.bin', 'rtl8821c_config.bin',
                     'rtl8761bu_fw.bin', 'rtl8761bu_config.bin', 'rtl8851bu_fw.bin', 'rtl8851bu_config.bin',
                     'rtl8822cu_fw.bin', 'rtl8822cu_config.bin', 'LICENCE.rtlwifi_firmware.txt'}   # PAD-1689 added 2
    assert files[RTL.FW_DIR + '/rtl8822b_fw.bin'][0][:8] == b'Realtech'


def test_the_start_up_script_loads_wifi_always_and_bluetooth_only_with_the_plugin_on():
    text = RTL.files()[RTL.START][0].decode()
    assert text.startswith('#!/bin/sh\n') and RTL.START.startswith('/etc/rc5.d/S30')   # before the game (S95)
    assert '[ "$(uname -r)" = 3.14.28_1.0.0_ga-wandboard+g08f5291 ] || exit 0' in text
    wifi, gate, bt = (text.index('insmod $D/8821cu.ko'), text.index('[ -f /usr/local/spikebt/enabled ] || exit 0'),
                      text.index('insmod $D/btusb.ko'))
    assert text.index('pad-usb-switch') < wifi < gate < bt
    assert '[ -d /sys/module/btusb ] ||' in text                     # never a second btusb
    rule = RTL.files()[RTL.RULE][0].decode()
    assert 'ATTR{idVendor}=="0bda", ATTR{idProduct}=="1a2b"' in rule and RTL.SWITCH in rule


def test_a_damaged_bundle_stops_the_build(tmp_path, monkeypatch):
    shutil.copytree(RTL.RESOURCES, tmp_path / 'rtl')
    (tmp_path / 'rtl' / '8821cu.ko').write_bytes(b'not it')
    monkeypatch.setattr(RTL, 'RESOURCES', tmp_path / 'rtl')
    with pytest.raises(ExtrasError, match='8821cu.ko has an unexpected hash'):
        BT.realtek_files()
    (tmp_path / 'rtl' / '8821cu.ko').unlink()
    with pytest.raises(ExtrasError, match='8821cu.ko is missing'):
        BT.realtek_files()


# ------------------------------------------------------------------ the card (real filesystem tools)
def test_a_firmware_file_that_is_not_ours_keeps_its_folder(tmp_path, store, plugin):  # noqa: F811
    other = 'lib/firmware/rtl_bt/rtl8723b_fw.bin'
    image = _card(tmp_path, extra={other: b'someone else\'s'})
    out = tmp_path / 'out.raw'
    shutil.copyfile(image, out)
    _installed(plugin)
    BT.apply_to_build(str(image), str(out), {'enabled': True})
    assert node(out, RTL.WIFI_MODULE)['data'] == RTL.files()[RTL.WIFI_MODULE][0]
    BT.apply_to_build(str(image), str(out), {'enabled': False})
    assert all(node(out, p) is None for p in RTL.FILES) and node(out, RTL.DIR) is None
    assert node(out, '/' + other)['data'] == b'someone else\'s'       # its folder stays with it


def test_a_spike3_card_gets_none_of_it():
    rows = dict((r[0], r[1]) for r in BT.details(BT.SPIKE3))
    assert 'Added by this app for Realtek adapters' not in rows and 'RTL8821CU' not in json.dumps(rows)


# ------------------------------------------------------------------ the words
def test_every_place_that_says_which_adapter_says_a_combo_stick_does_both():
    assert DOES_BOTH + ' does both' in wifi_card.ADAPTER_NOTE and 'Archer T2UB Nano' in wifi_card.ADAPTER_NOTE
    assert 'cannot do both' not in wifi_card.ADAPTER_NOTE
    row = next(r for r in wifi_card.ADAPTERS if 'RTL8821CU' in r[0])
    assert row[1] == '2.4 GHz and 5 GHz' and 'Bluetooth headphones plugin' in row[0]
    s2 = dict((r[0], r[1]) for r in BT.details(BT.SPIKE2))
    assert 'does both' in s2['What it needs'] and 'StarTech' in s2['What it needs']
    assert s2['Added by this app for Realtek adapters'] == RTL.DETAIL
    guide = json.dumps(plugins.BLUETOOTH_GUIDE, default=str)
    help_text = json.dumps(help_content.HELP_CONTENT, default=str)
    for text in (guide, help_text):
        assert 'Archer T2UB Nano' in text and 'cannot do both' not in text
    assert re.search(r'does both', guide) and re.search(r'does both', help_text)
