# Realtek Wi-Fi + Bluetooth adapter files PAD puts on a Stern Spike 2 card (PAD-1685)

Used by `pinball_decryptor/core/bluetooth_rtl.py`: they go on with the Bluetooth headphones plugin
(spike-pinball-bluetooth) on a Spike 2 card, so a Realtek stick that is Wi-Fi and Bluetooth in one does both.

| File | Goes on the card as | What it is |
|---|---|---|
| `btusb.ko` | `/usr/local/padbt/btusb.ko` | Linux's Bluetooth USB driver from the card's own kernel tree, with Linux's later Realtek set-up added (source in `source/`) |
| `8821cu.ko` | `/usr/local/padbt/8821cu.ko` | Realtek's Wi-Fi driver for RTL8821CU adapters, v5.12.0.4 |
| `pad-usb-switch` | `/usr/local/padbt/pad-usb-switch` | PAD's own: switches a stick that arrived as its "driver disc" (0bda:1a2b) to the stick (source in `source/`) |
| `90-pad-usb-switch.rules` | `/etc/udev/rules.d/90-pad-usb-switch.rules` | PAD's own: runs the above when such a disc appears |
| `S30padbt` | `/etc/rc5.d/S30padbt` | PAD's own start-up script: loads the two drivers before the game |
| `rtl_bt/*.bin` | `/lib/firmware/rtl_bt/` | Realtek's Bluetooth firmware for the 8822B, 8821C and 8761B, from linux-firmware, unchanged |
| `rtl_bt/LICENCE.rtlwifi_firmware.txt` | `/lib/firmware/rtl_bt/` | Realtek's licence for the firmware (the same text Stern's card carries in `/lib/firmware`) |

## Licences and sources

`btusb.ko`, `8821cu.ko` and `pad-usb-switch` are under the **GNU General Public License, version 2**
(`LICENSE.GPL-2.0` here). Anyone who received them may have the corresponding source from the places below; if any is
ever gone, ask the PAD project and it will be supplied.

- **btusb.ko**: `source/btusb_main.c` is `drivers/bluetooth/btusb.c` of <https://github.com/wandboard-org/linux>
  commit `08f5291c18379a90cd1706e89cdb16288a4cdfe2` (the card's kernel) with PAD's changes, made by
  `source/mkbtusb.py`: the generic Bluetooth-interface match (Linux 4.x), the Realtek ID entries (Linux v5.4) and
  `btrtl_setup_realtek` as the set-up hook. `source/btrtl.c` and `btrtl.h` are Linux v5.10's
  `drivers/bluetooth/btrtl.[ch]` with three changes (see `mkbtusb.py`'s docstring); `btrtl_compat.h` maps the
  calls 3.14 spells differently. The 8761B loads `rtl8761bu_*` (the USB files), as Linux 5.12 and later do.
- **8821cu.ko**: <https://github.com/morrownr/8821cu-20210916> commit `bda65aac150d2cde0df9603206eec23a6f3b77c4`,
  unmodified, built with `source/w8821cu_compat.h` force-included (radiotap names 3.14's headers lack, with
  Linux's own values) and `CONFIG_PLATFORM_I386_PC = n`.
- **pad-usb-switch**: `source/pad-usb-switch.c`, PAD's own.
- **Firmware**: <https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git>, `rtl_bt/`
  (WHENCE: "Licence: Redistributable. See LICENCE.rtlwifi_firmware.txt for details."). 8822CU is left out: today's
  `rtl8822cu_fw.bin` is Realtek's newer format, which v5.10's loader does not read.

## How they were built

1. Kernel tree, compiler and check exactly as `resources/wifi/README.md` (steps 1-3): wandboard-org/linux
   `08f5291c`, the card's own config (`scripts/extract-ikconfig` on the card's `zImage` gives it), kernel.org's
   `x86_64-gcc-4.9.4-nolibc-arm-linux-gnueabi`.
2. btusb: `python source/mkbtusb.py <tree>/drivers/bluetooth/btusb.c btrtl.c btrtl.h <dir>` (v5.10's btrtl), then
   `make -C <tree> ARCH=arm CROSS_COMPILE=<...> M=<dir> modules`.
3. 8821cu: in the driver source, `make KCFLAGS="-include <path>/w8821cu_compat.h" ARCH=arm CROSS_COMPILE=<...>
   KSRC=<tree> KVER=3.14.28_1.0.0_ga-wandboard+g08f5291 modules`.
4. pad-usb-switch: `arm-linux-gnueabihf-gcc -static -O2 -o pad-usb-switch pad-usb-switch.c` (Ubuntu 24.04's
   gcc 13.3), stripped.
5. Every symbol version in both modules equals the tree's `Module.symvers` (61 in btusb.ko, 195 in 8821cu.ko); the
   kernel has `CONFIG_MODVERSIONS=y`, so a module from any other tree is refused when it loads.

The proof on the card's own kernel (QEMU, fake devices) is `docs/validation/2026-11-28-pad-1685-realtek-adapters/README.md`.
