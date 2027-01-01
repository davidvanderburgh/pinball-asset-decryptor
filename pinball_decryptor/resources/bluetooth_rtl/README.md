# Realtek Wi-Fi + Bluetooth adapter files PAD puts on a Stern Spike 2 card (PAD-1685, PAD-1689)

Used by `pinball_decryptor/core/bluetooth_rtl.py`: they go on with the Bluetooth headphones plugin
(spike-pinball-bluetooth) on a Spike 2 card, so a Realtek stick that is Wi-Fi and Bluetooth in one does both. The machine as a Bluetooth speaker (PAD-2802,
`../speaker`) takes `btusb.ko` and `rtl_bt` from here too.

| File | Goes on the card as | What it is |
|---|---|---|
| `btusb.ko` | `/usr/local/padbt/btusb.ko` | Linux's Bluetooth USB driver from the card's own kernel tree, with Linux's later Realtek set-up added (source in `source/`) |
| `8821cu.ko` | `/usr/local/padbt/8821cu.ko` | Realtek's Wi-Fi driver for RTL8821CU adapters, v5.12.0.4 |
| `8851bu.ko` | `/usr/local/padbt/8851bu.ko` | Realtek's Wi-Fi 6 driver for RTL8851BU adapters (TP-Link Archer TX10UB Nano), v1.19.10 |
| `pad-usb-switch` | `/usr/local/padbt/pad-usb-switch` | PAD's own: switches a stick that arrived as its "driver disc" (0bda:1a2b) to the stick (source in `source/`) |
| `90-pad-usb-switch.rules` | `/etc/udev/rules.d/90-pad-usb-switch.rules` | PAD's own: runs the above when such a disc appears |
| `S30padbt` | `/etc/rc5.d/S30padbt` | PAD's own start-up script: loads the two drivers before the game |
| `rtl_bt/*.bin` | `/lib/firmware/rtl_bt/` | Realtek's Bluetooth firmware for the 8822B, 8821C, 8761B, 8851B and 8822C, from linux-firmware, unchanged (linux-firmware's `rtl8851bu_config.bin` and `rtl8822cu_config.bin` are links to `rtl8761bu_config.bin`; here they are copies) |
| `rtl_bt/LICENCE.rtlwifi_firmware.txt` | `/lib/firmware/rtl_bt/` | Realtek's licence for the firmware (the same text Stern's card carries in `/lib/firmware`) |

## Licences and sources

`btusb.ko`, `8821cu.ko`, `8851bu.ko` and `pad-usb-switch` are under the **GNU General Public License, version 2**
(`LICENSE.GPL-2.0` here). Anyone who received them may have the corresponding source from the places below; if any is
ever gone, ask the PAD project and it will be supplied.

- **btusb.ko**: `source/btusb_main.c` is `drivers/bluetooth/btusb.c` of <https://github.com/wandboard-org/linux>
  commit `08f5291c18379a90cd1706e89cdb16288a4cdfe2` (the card's kernel) with PAD's changes, made by
  `source/mkbtusb.py`: the generic Bluetooth-interface match (Linux 4.x), the Realtek ID entries (Linux v5.4) and
  `btrtl_setup_realtek` as the set-up hook, plus TP-Link's 3625:010b (Archer TX10UB Nano, Linux 6.16). `source/btrtl.c`
  and `btrtl.h` are Linux v6.6's `drivers/bluetooth/btrtl.[ch]` (PAD-1689; PAD-1685 used v5.10's, which cannot read
  the "RTBTCore" firmware the 8851B and 8822C use) with the changes listed in `mkbtusb.py`'s docstring;
  `btrtl_compat.h` maps or stubs what 3.14 lacks.
- **8821cu.ko**: <https://github.com/morrownr/8821cu-20210916> commit `bda65aac150d2cde0df9603206eec23a6f3b77c4`,
  unmodified, built with `source/w8821cu_compat.h` force-included (radiotap names 3.14's headers lack, with
  Linux's own values) and `CONFIG_PLATFORM_I386_PC = n`.
- **8851bu.ko**: <https://github.com/fofajardo/rtl8851bu> commit `9e37e7a1101316a05d5daede91549ea779b64539`
  (Realtek v1.19.10-78), unmodified, built with `source/w8851bu_compat.h` force-included (the radiotap names as for
  8821cu, and `strscpy`, which 3.14 lacks, with Linux's contract) and the Makefile's own PC platform settings
  (`CONFIG_PLATFORM_I386_PC = y`, overridden by `ARCH`/`CROSS_COMPILE`/`KSRC`/`KVER` on the command line).
- **pad-usb-switch**: `source/pad-usb-switch.c`, PAD's own.
- **Firmware**: <https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git>, `rtl_bt/`
  (WHENCE: "Licence: Redistributable. See LICENCE.rtlwifi_firmware.txt for details.").

## How they were built

1. Kernel tree, compiler and check exactly as `resources/wifi/README.md` (steps 1-3): wandboard-org/linux
   `08f5291c`, the card's own config (`scripts/extract-ikconfig` on the card's `zImage` gives it), kernel.org's
   `x86_64-gcc-4.9.4-nolibc-arm-linux-gnueabi`.
2. btusb: `python source/mkbtusb.py <tree>/drivers/bluetooth/btusb.c btrtl.c btrtl.h <dir>` (v6.6's btrtl), then
   `make -C <tree> ARCH=arm CROSS_COMPILE=<...> M=<dir> modules`.
3. 8821cu: in the driver source, `make KCFLAGS="-include <path>/w8821cu_compat.h" ARCH=arm CROSS_COMPILE=<...>
   KSRC=<tree> KVER=3.14.28_1.0.0_ga-wandboard+g08f5291 modules`.
3b. 8851bu: in the driver source, set `CONFIG_PLATFORM_I386_PC = y` and run `make KCFLAGS="-include
   <path>/w8851bu_compat.h" ARCH=arm CROSS_COMPILE=<...> KSRC=<tree> KVER=3.14.28_1.0.0_ga-wandboard+g08f5291
   modules`.
4. pad-usb-switch: `arm-linux-gnueabihf-gcc -static -O2 -o pad-usb-switch pad-usb-switch.c` (Ubuntu 24.04's
   gcc 13.3), stripped.
5. Every symbol version in the modules equals the tree's `Module.symvers` (65 in btusb.ko, 195 in 8821cu.ko, 210 in
   8851bu.ko); the kernel has `CONFIG_MODVERSIONS=y`, so a module from any other tree is refused when it loads.

The proof on the card's own kernel (QEMU, fake devices) is `docs/validation/2026-11-28-pad-1685-realtek-adapters/README.md`
and, for the RTL8851BU and the v6.6 loader, `docs/validation/2026-11-28-pad-1689-tx10ub-nano/README.md`.
