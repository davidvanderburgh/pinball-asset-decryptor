"""PAD-1685: make the source of a btusb.ko for the Spike 2 kernel (3.14.28) that can start Realtek Bluetooth chips.

    python mkbtusb.py <btusb.c of the 3.14 tree> <btrtl.c v5.10> <btrtl.h v5.10> <out dir>

The 3.14 btusb as Stern's kernel tree has it (mattlqx's plugin ships this same driver, built from the same tree),
plus what mainline added for Realtek: the generic Bluetooth-interface match (a Wi-Fi + Bluetooth stick is one
composite device whose Bluetooth is an interface of class e0), the Realtek ID table entries (v5.4) and
btrtl_setup_realtek as the set-up hook. btrtl.c is Linux v5.10's, with three changes for 3.14: kvmalloc/kvfree
become kmalloc/kfree, bt_dev_* logging becomes BT_ERR/BT_INFO, and the one quirk 3.14 lacks is left out. On USB
the 8761B (TP-Link UB500 and the like) loads the rtl8761bu files, as kernels from 5.12 do.
"""
import os
import sys


def sub(text, old, new, count=1):
    assert text.count(old) == count, (old[:60], text.count(old))
    return text.replace(old, new)


REALTEK_IDS = '''
	/* PAD-1685: Realtek Bluetooth devices (from Linux v5.4 btusb) */
	{ USB_VENDOR_AND_INTERFACE_INFO(0x0bda, 0xe0, 0x01, 0x01),
	  .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x0930, 0x021d), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x13d3, 0x3394), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x0489, 0xe085), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x0489, 0xe08b), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x13d3, 0x3410), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x13d3, 0x3416), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x13d3, 0x3459), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x13d3, 0x3494), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x7392, 0xa611), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x0bda, 0xb009), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x2ff8, 0xb011), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x0b05, 0x17dc), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x13d3, 0x3414), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x13d3, 0x3458), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x13d3, 0x3461), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x13d3, 0x3462), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x13d3, 0x3526), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x0b05, 0x185c), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x04ca, 0x4005), .driver_info = BTUSB_REALTEK },
	/* Realtek 8761B dongles sold under their own maker's ID (Linux 5.10-5.12) */
	{ USB_DEVICE(0x2357, 0x0604), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x0b05, 0x190e), .driver_info = BTUSB_REALTEK },
	{ USB_DEVICE(0x2550, 0x8761), .driver_info = BTUSB_REALTEK },
'''

COMPAT = '''/* PAD-1685: what Linux v5.10's btrtl.c needs that the 3.14 kernel spells differently. */
#ifndef PAD_BTRTL_COMPAT_H
#define PAD_BTRTL_COMPAT_H
#include <linux/slab.h>
#define kvmalloc(size, flags) kmalloc(size, flags)
#define kvzalloc(size, flags) kzalloc(size, flags)
#define kvfree(p) kfree(p)
#define bt_dev_err(hdev, fmt, ...) BT_ERR("%s: " fmt, (hdev)->name, ##__VA_ARGS__)
#define bt_dev_warn(hdev, fmt, ...) BT_ERR("%s: " fmt, (hdev)->name, ##__VA_ARGS__)
#define bt_dev_info(hdev, fmt, ...) BT_INFO("%s: " fmt, (hdev)->name, ##__VA_ARGS__)
#define bt_dev_dbg(hdev, fmt, ...) BT_DBG("%s: " fmt, (hdev)->name, ##__VA_ARGS__)
#endif
'''

MAKEFILE = '''# PAD-1685: btusb with Realtek set-up, for the Spike 2 kernel 3.14.28_1.0.0_ga-wandboard+g08f5291.
obj-m := btusb.o
btusb-objs := btusb_main.o btrtl.o
ccflags-y := -DCONFIG_BT_RTL=1 -include $(src)/btrtl_compat.h
'''


def main():
    btusb, rtl_c, rtl_h, out = sys.argv[1:5]
    os.makedirs(out, exist_ok=True)
    t = open(btusb, encoding='utf-8').read()
    t = sub(t, '#define BTUSB_INTEL\t\t0x100\n',
            '#define BTUSB_INTEL\t\t0x100\n#define BTUSB_REALTEK\t\t0x200\t/* PAD-1685 */\n')
    t = sub(t, '#include <net/bluetooth/hci_core.h>\n',
            '#include <net/bluetooth/hci_core.h>\n\n#include "btrtl.h"\n')
    t = sub(t, '\t/* Generic Bluetooth USB device */\n\t{ USB_DEVICE_INFO(0xe0, 0x01, 0x01) },\n',
            '\t/* Generic Bluetooth USB device */\n\t{ USB_DEVICE_INFO(0xe0, 0x01, 0x01) },\n\n'
            '\t/* PAD-1685: generic Bluetooth USB interface (Linux 4.x), so the Bluetooth half of a\n'
            '\t * Wi-Fi + Bluetooth stick (one composite device) is taken */\n'
            '\t{ USB_INTERFACE_INFO(0xe0, 0x01, 0x01) },\n')
    t = sub(t, 'static const struct usb_device_id blacklist_table[] = {\n',
            'static const struct usb_device_id blacklist_table[] = {\n' + REALTEK_IDS)
    t = sub(t, '\tif (id->driver_info & BTUSB_INTEL)\n\t\thdev->setup = btusb_setup_intel;\n',
            '\tif (id->driver_info & BTUSB_INTEL)\n\t\thdev->setup = btusb_setup_intel;\n\n'
            '\tif (id->driver_info & BTUSB_REALTEK)\t/* PAD-1685 */\n\t\thdev->setup = btrtl_setup_realtek;\n')
    t = sub(t, 'MODULE_VERSION(VERSION);', 'MODULE_VERSION(VERSION "-pad1685");')
    open(os.path.join(out, 'btusb_main.c'), 'w', encoding='utf-8', newline='\n').write(t)

    r = open(rtl_c, encoding='utf-8').read()
    r = sub(r, '\tset_bit(HCI_QUIRK_SIMULTANEOUS_DISCOVERY, &hdev->quirks);\n',
            '\t/* PAD-1685: HCI_QUIRK_SIMULTANEOUS_DISCOVERY is not in 3.14 */\n')
    r = sub(r, '\t  .fw_name  = "rtl_bt/rtl8761b_fw.bin",\n\t  .cfg_name = "rtl_bt/rtl8761b_config" },',
            '\t  .fw_name  = "rtl_bt/rtl8761bu_fw.bin",\t/* PAD-1685: USB only here (as 5.12+) */\n'
            '\t  .cfg_name = "rtl_bt/rtl8761bu_config" },')
    r = sub(r, 'MODULE_LICENSE("GPL");', '/* MODULE_LICENSE is btusb_main.c\'s: one module */')
    for line in ('MODULE_AUTHOR(', 'MODULE_DESCRIPTION(', 'MODULE_VERSION(', 'MODULE_FIRMWARE('):
        r = '\n'.join(('// ' + x) if x.startswith(line) else x for x in r.split('\n'))
    open(os.path.join(out, 'btrtl.c'), 'w', encoding='utf-8', newline='\n').write(r)
    open(os.path.join(out, 'btrtl.h'), 'w', encoding='utf-8', newline='\n').write(open(rtl_h, encoding='utf-8').read())
    open(os.path.join(out, 'btrtl_compat.h'), 'w', encoding='utf-8', newline='\n').write(COMPAT)
    open(os.path.join(out, 'Makefile'), 'w', encoding='utf-8', newline='\n').write(MAKEFILE)
    print('written', out)


main()
