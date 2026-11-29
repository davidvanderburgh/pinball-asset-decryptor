"""Realtek Wi-Fi + Bluetooth adapters on Stern Spike 2 (PAD-1685): what goes on the card beside spike-pinball-bluetooth.

A DoomWalrus666 ask: one USB stick for both the 5 GHz Wi-Fi and the Bluetooth headphones.  The plugin's Spike 2
``btusb.ko`` is the 3.14 kernel's own driver: it matches a Bluetooth device only by its device class (a Wi-Fi +
Bluetooth stick is one composite device whose Bluetooth is an *interface*) and has no Realtek set-up, so a Realtek
chip never gets its firmware.  And the card has Wi-Fi drivers for RTL8188EU, RTL8192EU and RTL8822BU only, while
the Wi-Fi + Bluetooth sticks on sale (TP-Link Archer T2UB Nano) are RTL8821CU.

On the card, with the plugin on (Spike 2 only; Spike 3 uses its own radio), all built for the card's kernel
(every symbol checksum the kernel's own):

* ``/usr/local/padbt/btusb.ko``: the 3.14 driver with what Linux added later for Realtek (the generic
  Bluetooth-interface match, the Realtek ID entries, v5.10's ``btrtl`` firmware loader).  It takes everything the
  plugin's own driver takes.
* ``/lib/firmware/rtl_bt/``: Realtek's Bluetooth firmware for the chips proven (8822B, 8821C, 8761B), unchanged
  from linux-firmware, with Realtek's licence.
* ``/usr/local/padbt/8821cu.ko``: Realtek's RTL8821CU Wi-Fi driver (morrownr/8821cu-20210916, v5.12.0.4).
* ``/usr/local/padbt/pad-usb-switch`` + ``/etc/udev/rules.d/90-pad-usb-switch.rules``: a stick that arrives as its
  "driver disc" (0bda:1a2b) is switched to the stick itself, as usb_modeswitch would.
* ``/etc/rc5.d/S30padbt``: loads both drivers at start-up, before the game (S95).  The plugin's ``radio-start.sh``
  loads its own driver only when no ``btusb`` is loaded, so its own stays off the machine.

Proof (docs/validation/2026-11-28-pad-1685-realtek-adapters/README.md): the card's own kernel in QEMU's i.MX6 board with
fake devices on a virtual USB port.  Source and build: resources/bluetooth_rtl/README.md.
"""
import hashlib
from pathlib import Path

RESOURCES = Path(__file__).resolve().parents[1] / 'resources' / 'bluetooth_rtl'
DIR = '/usr/local/padbt'
MODULE = DIR + '/btusb.ko'
WIFI_MODULE = DIR + '/8821cu.ko'
SWITCH = DIR + '/pad-usb-switch'
FW_DIR = '/lib/firmware/rtl_bt'
RULE = '/etc/udev/rules.d/90-pad-usb-switch.rules'
START = '/etc/rc5.d/S30padbt'
#: folders the files need, parents first (made when missing; only OWN_DIRS are ever taken away)
DIRS = (DIR, '/lib', '/lib/firmware', FW_DIR, '/etc', '/etc/rc5.d', '/etc/udev', '/etc/udev/rules.d')
OWN_DIRS = (DIR, FW_DIR)
#: card path -> (resource name, mode, sha256 as committed; None = text, LF line ends)
FILES = {
    MODULE: ('btusb.ko', 0o644, 'e90d3786698e86eacbd898fc54b6daef0fb92ef2cb1a52db22eb73704db2a32b'),
    WIFI_MODULE: ('8821cu.ko', 0o644, '552a41eb00bca3d8b75fd9eab2fabb721da4b93c200dec1a1ba36dd9a72c6d32'),
    SWITCH: ('pad-usb-switch', 0o755, 'd2e511b893cee7c741b7634dc3b61ba4c8c02f09f272d4b66ad9c0a58b9d0fcb'),
    FW_DIR + '/rtl8822b_fw.bin': ('rtl_bt/rtl8822b_fw.bin', 0o644,
                                  'eecef2c3b2ff03c3a41292a93a25eca6f4ec38eb4a7491a3651b530be89a04fc'),
    FW_DIR + '/rtl8822b_config.bin': ('rtl_bt/rtl8822b_config.bin', 0o644,
                                      'ea082136d5285655372e3805cd50d961bd7d42085c6fc1058a115a7e844df9c1'),
    FW_DIR + '/rtl8821c_fw.bin': ('rtl_bt/rtl8821c_fw.bin', 0o644,
                                  'dfe7ef772d078ec09490c02190a32fcd40b3eaf3b040049d8930eb80e6d5743c'),
    FW_DIR + '/rtl8821c_config.bin': ('rtl_bt/rtl8821c_config.bin', 0o644,
                                      '292717b0610ce920f66b734c299d349ea59a4c4400044078d8fc65625f17e382'),
    FW_DIR + '/rtl8761bu_fw.bin': ('rtl_bt/rtl8761bu_fw.bin', 0o644,
                                   '1d7a9597349ad89344fa16c1913d3e39e9a12e966e417ca16871bc79bbe59edb'),
    FW_DIR + '/rtl8761bu_config.bin': ('rtl_bt/rtl8761bu_config.bin', 0o644,
                                       '6c28a3f07c6a30ed208c4b64862a23f02b7d93543ea980edd24df16bab45095f'),
    FW_DIR + '/LICENCE.rtlwifi_firmware.txt': ('rtl_bt/LICENCE.rtlwifi_firmware.txt', 0o644, None),
    RULE: ('90-pad-usb-switch.rules', 0o644, None),
    START: ('S30padbt', 0o755, None),
}

DETAIL = ("Spike 2, in /usr/local/padbt: a Bluetooth driver (btusb.ko, the kernel's own with Linux's later Realtek "
          "set-up added; the plugin's own driver is then not loaded), Realtek's Wi-Fi driver for RTL8821CU sticks "
          "(8821cu.ko) and pad-usb-switch, which turns a stick that arrived as its driver disc into the stick (run "
          "by /etc/udev/rules.d/90-pad-usb-switch.rules). /etc/rc5.d/S30padbt loads the drivers at start-up. "
          "Realtek's Bluetooth firmware (8822B, 8821C, 8761B) goes in /lib/firmware/rtl_bt, unchanged from "
          "linux-firmware.")


class MissingFile(Exception):
    pass


def files():
    """``{card path: (bytes, mode)}``.  Text goes on with LF line ends whatever the host (a Windows checkout gives
    them CRLF, which the card's /bin/sh cannot run)."""
    out = {}
    for dest, (name, mode, digest) in FILES.items():
        try:
            data = (RESOURCES / name).read_bytes()
        except OSError:
            raise MissingFile('The bundled Realtek adapter file %s is missing from this copy of the app.'
                              % name) from None
        if digest is None:
            data = data.replace(b'\r\n', b'\n')
        elif hashlib.sha256(data).hexdigest() != digest:
            raise MissingFile('The bundled Realtek adapter file %s has an unexpected hash.' % name)
        out[dest] = (data, mode)
    return out
