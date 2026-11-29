/* PAD-1685/PAD-1689: what Linux v6.6's btrtl.c needs that the 3.14 kernel spells differently or lacks. */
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
