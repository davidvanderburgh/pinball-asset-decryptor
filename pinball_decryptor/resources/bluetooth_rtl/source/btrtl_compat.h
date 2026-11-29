/* PAD-1685: what Linux v5.10's btrtl.c needs that the 3.14 kernel spells differently. */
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
