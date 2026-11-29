# PAD-1689: TP-Link Archer TX10UB Nano (RTL8851BU) on Stern Spike 2, proven on the card's own kernel (2026-11-28)

**Ask (DoomWalrus666, the day v1.658.0 shipped PAD-1685):** will the TP-Link Archer TX10UB Nano, a Wi-Fi 6 (AX900,
2.4 + 5 GHz) and Bluetooth 5.3 stick, work for the 5 GHz Wi-Fi and the Bluetooth headphones? David: "Let's see if we
can source the driver and support this specific model."

**Why v1.658.0 could not.** The stick is a Realtek **RTL8851BU** under TP-Link's own ID **3625:010b**
(Realtek's is 0bda:b851).

- Its Wi-Fi needs Realtek's 8851BU driver; the card had the RTL8188EU, RTL8192EU, RTL8822BU and (PAD-1685) RTL8821CU
  drivers.
- Its Bluetooth needs Linux 6.4's Realtek set-up: the 8851B's firmware is in Realtek's newer "RTBTCore" (v2) layout,
  and PAD-1685's btusb carried v5.10's loader, which reads only the "Realtech" (v1) layout.
- 3625:010b is in no 3.14 btusb table, so even the generic Bluetooth-interface match PAD-1685 added took it without
  any Realtek set-up (control case below).

**What PAD adds now** (same place and rules as PAD-1685: with the Bluetooth headphones plugin, Spike 2 only):

- `/usr/local/padbt/8851bu.ko`: Realtek's RTL8851BU driver v1.19.10 (fofajardo/rtl8851bu `9e37e7a1`), built for the
  card's kernel. Its firmware is inside the module.
- `/usr/local/padbt/btusb.ko`: rebuilt with **Linux v6.6's btrtl** (reads v1 and v2 firmware) and TP-Link's 3625:010b
  in the Realtek table. Version string `0.6-pad1689`.
- `/lib/firmware/rtl_bt/rtl8851bu_{fw,config}.bin` and `rtl8822cu_{fw,config}.bin` (linux-firmware; both configs are
  linux-firmware links to the 8761BU config). The 8822CU firmware PAD-1685 had to leave out is now readable, so it
  goes on too (Bluetooth half of RTL8822CU sticks; there is no 8822CU Wi-Fi driver on the card).
- `S30padbt` loads `8851bu.ko` beside `8821cu.ko`, before the plugin gate (Wi-Fi does not need the plugin's switch).

## Every module fits the card's kernel

`harness/crccheck.py` against the tree's `Module.symvers` (wandboard-org/linux `08f5291c`, the card's own config):

- 8851bu.ko: 210 symbols, 0 differ or missing; vermagic `3.14.28_1.0.0_ga-wandboard+g08f5291 SMP preempt mod_unload
  modversions ARMv7 p2v8`.
- btusb.ko: 65 symbols, 0 differ or missing.

## QEMU runs on the card's own zImage (Godzilla Pro 1.16, `sabrelite`), fake USB devices (`qemu_cases.txt`)

Expected downloads are worked out from the firmware files alone by `harness/expected2.py` (v2 layout) and
`harness/expected.py` (v1), independently of btrtl.c. The fake chip now also answers Realtek's 0xfc61 register reads
(chip subversion, revision, security key id), which v6.6 makes on every chip, and reports each chip's real HCI
version (v6.6 matches on it).

| Case | Driver | Fake | Result |
|---|---|---|---|
| TX10UB Bluetooth, key 0 | PAD btusb (v6.6) | 3625:010b, 8851B, ROM 0 | rtl8851bu_fw + config, **49,707 bytes in 198 fragments, MATCHES**; hci0 up |
| TX10UB Bluetooth, key 2 | PAD btusb | same, security key id 2 | **MATCHES** (the file has no security sections) |
| control | PAD-1685's btusb (v5.10) | same | hci0 appears as a generic device, **no firmware sent**: the old driver cannot start it |
| whole TX10UB stick | PAD btusb + 8851bu | Bluetooth 0, its audio 1, Wi-Fi 2 | Bluetooth **MATCHES**, btusb on 0 and 1 |
| 8822B (PAD-1685) | PAD btusb | 0bda:b82c | 20,270 bytes **MATCHES** (same as v5.10) |
| 8821C (PAD-1685) | PAD btusb | alone, and the whole T2UB stick with 8821cu | 34,926 bytes **MATCHES** both |
| 8761B (PAD-1685) | PAD btusb | | 30,210 bytes **MATCHES** |
| 8822C (new) | PAD btusb | 8822C, ROM 3 | 37,274 bytes **MATCHES** |
| driver disc | pad-usb-switch | 0bda:1a2b CD-ROM | PREVENT ALLOW MEDIUM REMOVAL, START STOP UNIT EJECT, exit 0 |

### The Wi-Fi half

The shipped 8851bu.ko has Realtek's logging off, so for this one case a **debug-logging build of the same source**
(`harness/build_8851bu_dbg.sh`, test only) was loaded, and the test copy of FunctionFS also hands vendor requests to
the fake (Realtek Wi-Fi register access is vendor request 5). The fake answers register 0xFC (`R_AX_SYS_CHIPINFO`)
with 0x54, the 8851B's id, and 0 elsewhere. Then:

- `rtw_dev_probe` took interface 2 of 3625:010b, read 1 bulk-in and 2 bulk-out endpoints, USB 2.0 high speed.
- It identified the chip: `[BTC] hal_btc_init(): Init 8851B`, `hal_hci_cfg_8851bu`, the 8851B's efuse sizes and
  MAC parameters, and set up its firmware download (`hal_cfg_fw_8851b`).
- It started the power-on sequence and stopped at `Power sequence polling timeout` (register 0x4 never shows the
  ready bit: the fake has no radio), then `rtw_hw_init Failed!`, freed everything and let the interface go.
  The one kernel trace is Realtek's debug-only `rtw_warn_on` on that error path, not an oops.

**A real stick joining a network is the one thing not proven** (as for the RTL8821CU in PAD-1685).

## End to end on a PAD-built card (`e2e_final.txt`, `harness/e2e.sh`)

PAD's own card-build step (`bluetooth_card.prepare_rootfs`) on a copy of Godzilla Pro 1.16's real system partition:
all 17 Realtek files written, `e2fsck` clean, about 170 MB still free (the partition is 336 MB). That whole rootfs
booted as the kernel's root with `/padtest/init`:

- The card's own `/bin/sh` ran `/etc/rc5.d/S30padbt start`, exit 0: `btusb`, `8851bu` and `8821cu` loaded.
- The fake TX10UB Nano plugged in: the kernel loaded `rtl_bt/rtl8851bu_fw.bin` + config **from the card's
  `/lib/firmware/rtl_bt`**, 49,707 bytes **MATCHES**; interfaces 0 and 1 btusb, **interface 2 rtl8851bu**.
- The plugin's own `radio-start.sh` found btusb `0.6-pad1689` loaded and kept its own off; `hciconfig hci0`:
  **"Type: BR/EDR Bus: USB … UP RUNNING"**, bluetoothd started.
- As in PAD-1685, "Bluetooth service did not become ready" is the test boot's D-Bus (no `/var/run` prepared by the
  hand-made PID 1), not PAD's.

## Harness (`harness/`)

This folder carries PAD-1685's harness too (its README named a `harness/` folder that was not committed). Order:
`setup_tree.sh`, `getconfig.sh`, `kbuild.sh` (tree, gcc 4.9.4, the card's config), then `build_bt.sh`,
`build_8851bu.sh fofajardo/rtl8851bu 9e37e7a1101316a05d5daede91549ea779b64539`, `build_8821cu.sh`,
`build_gadget.sh` (test FunctionFS: device-addressed class **and vendor** requests reach the fake; `ep0req_status`
set), then `run_case.sh <ours|old|stock> <chip> [0|1|cd] [key] [pad.dbg=1]`, `batch.sh` and `e2e.sh`.

Traps met here:

- The Bash tool's heredocs eat `\\`: write C and Python with an editor.
- `sabrelite` only halts at power-off; `run_case.sh` stops QEMU when the log says "System halted" (else 5 minutes
  each). Run QEMU with `< /dev/null` when backgrounded, or `-nographic` stops on the terminal.
- `/var/tmp/pad1685` is root's; user builds go in `$HOME`.
