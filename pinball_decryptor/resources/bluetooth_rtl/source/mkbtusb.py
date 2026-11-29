"""PAD-1685/PAD-1689: make the source of a btusb.ko for the Spike 2 kernel (3.14.28) that can start Realtek Bluetooth chips.

    python mkbtusb.py <btusb.c of the 3.14 tree> <btrtl.c v6.6> <btrtl.h v6.6> <out dir>

The 3.14 btusb as Stern's kernel tree has it (mattlqx's plugin ships this same driver, built from the same tree),
plus what mainline added for Realtek: the generic Bluetooth-interface match (a Wi-Fi + Bluetooth stick is one
composite device whose Bluetooth is an interface of class e0), the Realtek ID table entries (v5.4, plus later
makers' IDs such as TP-Link's Archer TX10UB Nano) and btrtl_setup_realtek as the set-up hook.

btrtl.c is Linux v6.6's (PAD-1689: the first PAD-1685 build carried v5.10's, which cannot read Realtek's newer
"RTBTCore" firmware format that the RTL8851BU and RTL8822CU use). Changes for 3.14, all in btrtl_compat.h or below:
kvmalloc/kvfree become kmalloc/kfree; bt_dev_* logging becomes BT_ERR/BT_INFO; skb_put_data/skb_pull_data and
hci_skb_pkt_type are spelled out; the quirk bits 3.14 does not have are left out; the Microsoft/AOSP extension
calls and the firmware coredump registration become no-ops (3.14's Bluetooth core has neither); and the per-device
private area v6.6 keeps its Realtek flags in (hci_get_priv, absent in 3.14) is one static area, which only the
coredump and an RTL8852C audio flag ever read.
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
	/* PAD-1689: Realtek 8851BU (Wi-Fi 6 + Bluetooth) under its maker's ID: TP-Link Archer TX10UB Nano
	 * (Linux 6.16's btusb).  Sticks under Realtek's own ID are taken by the 0x0bda entry above. */
	{ USB_DEVICE(0x3625, 0x010b), .driver_info = BTUSB_REALTEK },
'''

COMPAT = '''/* PAD-1685/PAD-1689: what Linux v6.6's btrtl.c needs that the 3.14 kernel spells differently or lacks. */
#ifndef PAD_BTRTL_COMPAT_H
#define PAD_BTRTL_COMPAT_H
#include <linux/slab.h>
#include <linux/skbuff.h>
#include <linux/string.h>
#define kvmalloc(size, flags) kmalloc(size, flags)
#define kvzalloc(size, flags) kzalloc(size, flags)
#define kvfree(p) kfree(p)
#define bt_dev_err(hdev, fmt, ...) BT_ERR("%s: " fmt, (hdev)->name, ##__VA_ARGS__)
#define bt_dev_warn(hdev, fmt, ...) BT_ERR("%s: " fmt, (hdev)->name, ##__VA_ARGS__)
#define bt_dev_info(hdev, fmt, ...) BT_INFO("%s: " fmt, (hdev)->name, ##__VA_ARGS__)
#define bt_dev_dbg(hdev, fmt, ...) BT_DBG("%s: " fmt, (hdev)->name, ##__VA_ARGS__)
/* skb helpers from Linux 4.13 and 5.15, as Linux defines them */
static inline void *pad_skb_put_data(struct sk_buff *skb, const void *data, unsigned int len)
{
	void *tmp = skb_put(skb, len);
	memcpy(tmp, data, len);
	return tmp;
}
#define skb_put_data pad_skb_put_data
static inline void *pad_skb_pull_data(struct sk_buff *skb, size_t len)
{
	void *data = skb->data;
	if (skb->len < len)
		return NULL;
	skb_pull(skb, len);
	return data;
}
#define skb_pull_data pad_skb_pull_data
#define hci_skb_pkt_type(skb) bt_cb(skb)->pkt_type
/* 3.14's Bluetooth core has no Microsoft/AOSP extensions and no firmware coredump */
#define hci_set_msft_opcode(hdev, op) do { } while (0)
#define hci_set_aosp_capable(hdev) do { } while (0)
#define hci_devcd_register(hdev, a, b, c) 0
#define __hci_cmd_send(hdev, op, len, p) 0
/* no per-device private area in 3.14: one static area (btrtl.c defines it) */
#define hci_get_priv(hdev) ((void *)&pad_btrtl_priv)
#endif
'''

MAKEFILE = '''# PAD-1685/PAD-1689: btusb with Realtek set-up, for the Spike 2 kernel 3.14.28_1.0.0_ga-wandboard+g08f5291.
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
    t = sub(t, 'MODULE_VERSION(VERSION);', 'MODULE_VERSION(VERSION "-pad1689");')
    open(os.path.join(out, 'btusb_main.c'), 'w', encoding='utf-8', newline='\n').write(t)

    r = open(rtl_c, encoding='utf-8').read()
    r = sub(r, '#include "btrtl.h"\n',
            '#include "btrtl.h"\n\n/* PAD-1689: the Realtek flags v6.6 keeps in the device\'s private area (see btrtl_compat.h) */\n'
            'static struct btrealtek_data pad_btrtl_priv;\n')
    # quirk bits the 3.14 core does not have (it never reads them)
    for q in ('SIMULTANEOUS_DISCOVERY', 'VALID_LE_STATES', 'WIDEBAND_SPEECH_SUPPORTED',
              'USE_MSFT_EXT_ADDRESS_FILTER'):
        r = sub(r, 'set_bit(HCI_QUIRK_%s, &hdev->quirks);' % q, '/* PAD-1689: HCI_QUIRK_%s is not in 3.14 */' % q)
    r = sub(r, 'set_bit(HCI_QUIRK_BROKEN_LOCAL_EXT_FEATURES_PAGE_2,\n\t\t\t&hdev->quirks);',
            '/* PAD-1689: HCI_QUIRK_BROKEN_LOCAL_EXT_FEATURES_PAGE_2 is not in 3.14 */')
    r = sub(r, 'MODULE_LICENSE("GPL");', '/* MODULE_LICENSE is btusb_main.c\'s: one module */')
    for line in ('MODULE_AUTHOR(', 'MODULE_DESCRIPTION(', 'MODULE_VERSION(', 'MODULE_FIRMWARE('):
        r = '\n'.join(('// ' + x) if x.startswith(line) else x for x in r.split('\n'))
    open(os.path.join(out, 'btrtl.c'), 'w', encoding='utf-8', newline='\n').write(r)
    open(os.path.join(out, 'btrtl.h'), 'w', encoding='utf-8', newline='\n').write(open(rtl_h, encoding='utf-8').read())
    open(os.path.join(out, 'btrtl_compat.h'), 'w', encoding='utf-8', newline='\n').write(COMPAT)
    open(os.path.join(out, 'Makefile'), 'w', encoding='utf-8', newline='\n').write(MAKEFILE)
    print('written', out)


main()
