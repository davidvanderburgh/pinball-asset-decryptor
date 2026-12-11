# PAD-2055: AX900 (TP-Link Archer TX10UB Nano) and AC600 sticks get 5 GHz from the Network tab's 5 GHz box alone

A user asked for 5 GHz on the TX10UB (AX900, RTL8851BU). The 5 GHz helper (`pad-wifi-band`, `wpa_cli roam`) never
cared which adapter it drives, but the panel said "For AC1200 (RTL8822BU) adapters only", and the AX900 / AC600
drivers reached a card only with the Bluetooth headphones plugin. Now the 5 GHz box puts its own copies in
`/usr/local/padwifi` (8821cu.ko, 8851bu.ko, pad-usb-switch; the plugin's bundled files, same hashes) and
`/etc/init.d/padwifi start` (S31, before the game at S95) switches a driver-disc stick and loads them unless the
plugin's S30padbt already has.

## QEMU on Godzilla Pro 1.16's own kernel (`run.sh`, `card.py`, `padtest.c`; log `run.log`)

PAD-1689's rootfs tree with the plugin's Realtek files taken off (no `/usr/local/padbt`, no S30padbt), then PAD's
real card step `wifi_card.prepare_rootfs(..., {'enabled': True, 'band5': True})` on an ext4 image of it,
`e2fsck` clean, booted with `/padtest/init`:

- on the card: S31padwifi, `/usr/local/padwifi/{8851bu.ko,8821cu.ko,pad-usb-switch}`; no S30padbt, no padbt
- the card's `/bin/sh` ran `/etc/rc5.d/S31padwifi start`, exit 0: **8851bu and 8821cu loaded**, helper running
- the fake TX10UB Nano (3625:010b, PAD-1689's `fakertl`) plugged in: `usb_probe_interface` -> **`rtw_dev_probe
  [8851bu]`** -> `rtw_hw_init` -> efuse read. As in PAD-1689 the fake has no radio, so hardware init fails and the
  driver lets the interface go; that is where an emulator stops. Joining and roaming to 5 GHz is the same
  wpa_supplicant path the AC1200 was measured on.
