# PAD-1685: Realtek Wi-Fi + Bluetooth sticks on Stern Spike 2, proven on the card's own kernel (2026-11-28)

**Ask (DoomWalrus666):** use one USB stick for both the 5 GHz Wi-Fi and the Bluetooth headphones plugin, so a USB
flash drive can stay in the other port.

**Why it could not work before.**

- spike-pinball-bluetooth's Spike 2 `btusb.ko` is the 3.14 kernel's own driver, built from the same tree as the
  card's kernel (all 60 symbol checksums match). It matches Bluetooth by device class only. A Wi-Fi + Bluetooth stick
  is one composite device whose Bluetooth is an interface, so the driver never takes it.
- It also has no Realtek set-up, so no Realtek chip gets its firmware.
- The card's Wi-Fi drivers are RTL8188EU, RTL8192EU and RTL8822BU. The Wi-Fi + Bluetooth sticks on sale, such as
  TP-Link's Archer T2UB Nano, use the RTL8821CU.

**What PAD adds.** It goes on with the plugin on a Spike 2 card: `pinball_decryptor/core/bluetooth_rtl.py`, with
files and sources in `resources/bluetooth_rtl/`.

## How it was proven

There is no real radio here. Everything runs on **the card's own zImage** (Godzilla Pro 1.16, kernel
`3.14.28_1.0.0_ga-wandboard+g08f5291`) in QEMU 8.2's `sabrelite` (i.MX6) board. Fake USB devices come from the
kernel's dummy USB controller and FunctionFS. Harness: `harness/`, recipe below.

### 1. Driver unit runs (`run_case.sh`, initramfs, fake chip as a 0bda:b82c composite device)

| Driver | Fake chip | Firmware download (checked byte for byte against `expected.py`, worked out independently from linux-firmware's files) | hci0 |
|---|---|---|---|
| PAD btusb | RTL8822B (RTL8822BU Wi-Fi + Bluetooth) | 20,270 bytes in 81 fragments, **MATCHES** | up, 15 standard HCI commands after |
| PAD btusb | RTL8821C | 34,926 bytes in 139 fragments, **MATCHES** | up |
| PAD btusb | RTL8761B (Bluetooth 5 dongle, UB500 kind) | 30,210 bytes in 120 fragments, **MATCHES** | up |
| plugin's stock btusb (control) | RTL8822B combo | never asked | **absent**: it cannot take a composite stick |

### 2. The RTL8821CU stick's whole shape (`run_case.sh ours 8821c 1`)

The fake device was 0bda:c820, laid out as the real stick: Bluetooth on interface 0, Bluetooth audio on 1, Wi-Fi on 2.

- Both drivers loaded.
- `btusb` took interfaces 0 and 1 and loaded the 8821C firmware byte-exact.
- `8821cu` probed interface 2. It read its endpoints and named the chip **"CHIP TYPE: RTL8821C"**, then stopped
  cleanly at "HALMAC initialize FAIL" (the fake has no Wi-Fi radio behind it). There was no oops.
- **A real stick joining a Wi-Fi network is the one thing not proven.**

### 3. Driver disc (`run_case.sh ours 8821c cd`)

The fake device was 0bda:1a2b, a USB CD-ROM answering INQUIRY as type 5.

- The kernel's built-in usb-storage took it first.
- `pad-usb-switch` detached usb-storage and claimed the interface.
- It sent PREVENT ALLOW MEDIUM REMOVAL (allow), then START STOP UNIT with LoEj set and Start clear (**EJECT**), as
  usb_modeswitch's StandardEject does. It exited 0.

### 4. End to end on a PAD-built card (`e2e.sh`)

**Setup**

- PAD's own card-build step (`bluetooth_card.prepare_rootfs`, plugin v0.4.4) ran on a copy of Godzilla Pro 1.16's
  real rootfs (p2). All 12 Realtek files were written, and `e2fsck` was clean.
- That whole rootfs (137 MB) was booted as the kernel's root, with `/padtest/init` as PID 1. QEMU's SD and USB-disk
  routes are not seen by this kernel.

**Results** (`e2e_final.txt` has the run's lines)

- The card's own `/bin/sh` ran `/etc/rc5.d/S30padbt start`, exit 0. The card's own busybox `insmod` loaded
  `/usr/local/padbt/8821cu.ko` and `/usr/local/padbt/btusb.ko`.
- With the fake Archer T2UB Nano plugged in, the kernel loaded `rtl_bt/rtl8821c_fw.bin` + config **from the card's
  `/lib/firmware/rtl_bt`**, byte-exact, and hci0 appeared.
- The plugin's own `radio-start.sh` found btusb loaded (`/sys/module/btusb/version` = `0.6-pad1685`), so it never
  loaded its own. It ran `hciconfig hci0 up`, giving **"hci0: Type: BR/EDR Bus: USB … UP RUNNING"**, and started
  `bluetoothd`.
- One message is from the test boot, not from PAD. It said "Bluetooth service did not become ready" because the
  card's D-Bus could not bind `/var/run/dbus/system_bus_socket`. The hand-made PID 1 does not prepare `/var/run` as
  the card's own start-up does, and BlueZ's service waits on D-Bus.

## Every module fits the card's kernel

`crccheck.py` compares each module's `__versions` with the tree's `Module.symvers`. The tree is wandboard-org/linux
`08f5291c` with the config `extract-ikconfig` reads out of the card's own zImage. Results:

- btusb.ko: 61 symbols, 0 differ.
- 8821cu.ko: 195 symbols, 0 differ.
- The test-only dummy_hcd, usb_f_fs and g_ffs also match.

The kernel loading them in runs 1-4 is the final check, since it refuses any symbol whose checksum differs.

## Recipe and traps (harness/)

**Build the tree and modules.** In this order:

1. `setup_tree.sh`: gcc 4.9.4 and the kernel tarball.
2. `getconfig.sh`: the card's own config.
3. `kbuild.sh`
4. `build_bt.sh`: `mkbtusb.py` output. The stock 3.14 btusb is built too, for the control.
5. `build_8821cu.sh <repo> <ref>`: run as a normal WSL user.
6. `build_gadget.sh`

**Make QEMU boot it.**

- `dtb.sh` switches off the GPU, VPU, IPU, HDMI and **busfreq** nodes. With them on, `gpu_init` hangs and
  `update_ddr_freq_imx6q` oopses.
- Use the card's own `configfs.ko` and `libcomposite.ko` from `/lib/modules`. The tree's configfs needs an
  `in_group_p` that has no checksum in Stern's kernel.

**Inside the guest.**

- A static glibc program's `init_module()` returns EFAULT on this kernel. Use `finit_module()`; the card's busybox
  insmod is fine.
- Request firmware from the root the kernel sees. Pass the whole card tree as the initramfs (`e2e.sh`), not a
  chroot.

**Test-only FunctionFS changes** (`build_gadget.sh`). 3.14's f_fs has two gaps on the fake-device side, so the test
copy carries two changes:

- It hands class requests addressed to the *device* to userspace. That is how btusb sends HCI commands; later
  kernels have `FUNCTIONFS_ALL_CTRL_RECIP`.
- It sets `ep0req_status` in the completion. Otherwise every ep0 data read returns 0.

Nothing on the card's side is changed by these.
