"""PAD-1689: TP-Link's Archer TX10UB Nano (Realtek RTL8851BU, Wi-Fi 6 + Bluetooth 5.3) on a Stern Spike 2 machine.

With the Bluetooth headphones plugin on a Spike 2 card PAD now also adds Realtek's RTL8851BU Wi-Fi driver, and its
btusb.ko carries Linux v6.6's Realtek loader, which reads the newer "RTBTCore" firmware layout the 8851B (and the
8822C) use.  Proven on the card's own kernel in QEMU with a fake 3625:010b stick
(docs/validation/2026-11-28-pad-1689-tx10ub-nano/README.md); these tests hold the bundle, the card and the words.
"""
import json
import struct

from pinball_decryptor.core import bluetooth_card as BT, bluetooth_rtl as RTL, wifi_card
from pinball_decryptor.webui import help_content
from pinball_decryptor.webui.tabs import plugins
from tests.test_pad1554_bluetooth_plugin import _card, _installed, plugin, store  # noqa: F401 - fixtures
from tests.test_wifi_card import node

KERNEL = b'vermagic=3.14.28_1.0.0_ga-wandboard+g08f5291 SMP preempt mod_unload modversions ARMv7 p2v8 '


def v2_download(fw, cfg, rom, key=0):
    """What a chip with this ROM version and key id is sent, from a v2 ("RTBTCore") file alone: the sub-sections of
    sections 1 (patch), 2 (dummy header) and 3 (security header, only with a key, only that key's) whose eco is the
    ROM version + 1, in ascending priority, then the config.  Also the project id from the trailer."""
    assert fw[:8] == b'RTBTCore' and fw[-4:] == bytes((0x51, 0x04, 0xfd, 0x77))
    p, project = len(fw) - 4, None
    while p >= 23:
        op, ln, data = fw[p - 1], fw[p - 2], fw[p - 3]
        p -= 3
        if op == 0xff:
            break
        if op == 0 and ln == 1:
            project = data
            break
        p -= ln
    nsec, = struct.unpack_from('<I', fw, 16)
    pos, take = 20, []
    for _ in range(nsec):
        opcode, slen = struct.unpack_from('<II', fw, pos)
        body = fw[pos + 8:pos + 8 + slen]
        pos += 8 + slen
        if opcode not in (1, 2, 3) or len(body) < 4:
            continue
        q = 4
        for _ in range(struct.unpack_from('<H', body, 0)[0]):
            eco, prio, kid, _r, ln = struct.unpack_from('<BBBBI', body, q)
            if eco == rom + 1 and (opcode != 3 or (key and kid == key)):
                take.append((prio, body[q + 8:q + 8 + ln]))
            q += 8 + ln
    take.sort(key=lambda x: x[0])
    return project, b''.join(d for _, d in take) + cfg


# ------------------------------------------------------------------ the bundle
def test_the_wifi6_driver_is_for_the_card_kernel_and_takes_the_tx10ub_nano():
    files = RTL.files()
    ko = files[RTL.WIFI6_MODULE][0]
    assert RTL.WIFI6_MODULE == '/usr/local/padbt/8851bu.ko' and files[RTL.WIFI6_MODULE][1] == 0o644
    assert KERNEL in ko and ko[:4] == b'\x7fELF' and ko[18] == 40
    assert b'alias=usb:v3625p010Bd*dc*dsc*dp*icFFiscFFipFFin*' in ko    # TP-Link Archer TX10UB Nano
    assert b'alias=usb:v0BDApB851' in ko                                 # the chip under Realtek's own id


def test_btusb_has_the_v2_loader_and_tplinks_id():
    bt = RTL.files()[RTL.MODULE][0]
    assert KERNEL in bt and b'0.6-pad1689' in bt
    assert b'RTBTCore' in bt and b'rtl_bt/rtl8851bu_fw' in bt and b'rtl_bt/rtl8822cu_fw' in bt
    # PAD-1685's chips are still there, the 8761B on its USB files
    assert b'rtl_bt/rtl8822b_fw' in bt and b'rtl_bt/rtl8821c_fw' in bt and b'rtl_bt/rtl8761bu_fw' in bt
    # 3625:010b in the Realtek match table (USB_DEVICE: match flags 3, vendor, product)
    assert struct.pack('<HHH', 3, 0x3625, 0x010b) in bt
    assert b'alias=usb:v*p*d*dc*dsc*dp*icE0isc01ip01in*' in bt          # a composite stick's Bluetooth interface


def test_the_8851b_and_8822c_firmware_are_the_v2_files_and_what_the_chip_gets():
    files = RTL.files()
    fw = files[RTL.FW_DIR + '/rtl8851bu_fw.bin'][0]
    cfg = files[RTL.FW_DIR + '/rtl8851bu_config.bin'][0]
    # linux-firmware's 8851BU and 8822CU configs are links to the 8761BU one
    assert cfg == files[RTL.FW_DIR + '/rtl8761bu_config.bin'][0] == files[RTL.FW_DIR + '/rtl8822cu_config.bin'][0]
    project, sent = v2_download(fw, cfg, rom=0)
    assert project == 36 and len(sent) == 49707                          # what the fake 8851B got, byte-exact
    assert v2_download(fw, cfg, rom=0, key=2)[1] == sent                 # no security sections in this file
    project, sent = v2_download(files[RTL.FW_DIR + '/rtl8822cu_fw.bin'][0], cfg, rom=3)
    assert project == 13 and len(sent) == 37274


def test_the_start_up_script_loads_the_wifi6_driver_with_the_others():
    text = RTL.files()[RTL.START][0].decode()
    w5, w6, gate = (text.index('insmod $D/8821cu.ko'), text.index('insmod $D/8851bu.ko'),
                    text.index('[ -f /usr/local/spikebt/enabled ] || exit 0'))
    assert w5 < w6 < gate                                                # Wi-Fi whatever the plugin's switch says
    assert '[ -d /sys/module/8851bu ] ||' in text


# ------------------------------------------------------------------ the card (real filesystem tools)
def test_a_card_build_puts_the_wifi6_driver_and_firmware_on_and_takes_them_off(tmp_path, store, plugin):  # noqa: F811
    image = _card(tmp_path)
    out = tmp_path / 'out.raw'
    out.write_bytes(image.read_bytes())
    _installed(plugin)
    BT.apply_to_build(str(image), str(out), {'enabled': True})
    files = RTL.files()
    for p in (RTL.WIFI6_MODULE, RTL.MODULE, RTL.FW_DIR + '/rtl8851bu_fw.bin', RTL.FW_DIR + '/rtl8851bu_config.bin'):
        assert node(out, p)['data'] == files[p][0], p
    BT.apply_to_build(str(image), str(out), {'enabled': False})
    assert all(node(out, p) is None for p in RTL.FILES) and node(out, RTL.DIR) is None


# ------------------------------------------------------------------ the words
def test_every_place_that_names_a_combo_stick_names_the_tx10ub_nano():
    row = next(r for r in wifi_card.ADAPTERS if 'RTL8851BU' in r[0])
    assert row[1] == '2.4 GHz and 5 GHz' and 'Bluetooth headphones plugin' in row[0] and '8851bu.ko' in row[0]
    assert 'Archer TX10UB Nano' in wifi_card.ADAPTER_NOTE and 'AX900 (RTL8851BU)' in wifi_card.ADAPTER_NOTE
    s2 = dict((r[0], r[1]) for r in BT.details(BT.SPIKE2))
    assert 'Archer TX10UB Nano' in s2['What it needs'] and '8851bu.ko' in RTL.DETAIL and '8851B' in RTL.DETAIL
    for text in (json.dumps(plugins.BLUETOOTH_GUIDE, default=str), json.dumps(help_content.HELP_CONTENT, default=str)):
        assert 'Archer TX10UB Nano' in text and 'Archer T2UB Nano' in text
    rows = dict((r[0], r[1]) for r in BT.details(BT.SPIKE3))
    assert 'RTL8851BU' not in json.dumps(rows)                            # Spike 3 uses its own radio
