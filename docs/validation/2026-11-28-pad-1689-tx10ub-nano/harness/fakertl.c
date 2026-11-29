/*
 * PAD-1685 test: a fake Realtek USB Bluetooth controller on FunctionFS (dummy_hcd), for the Spike 2 kernel in QEMU.
 *
 *   fakertl <ffs dir> <chip: 8822b|8821c|8761b> <rom version> <expected download file>
 *
 * Answers HCI commands the way the chip's ROM does (Read Local Version with the chip's LMP subversion and HCI
 * revision, Realtek's Read ROM Version 0xfc6d, the firmware download 0xfc20 fragments), collects the download and
 * compares it byte for byte with the file worked out from linux-firmware's files.  Any other command gets status 0
 * and zeroed parameters of the right size.  Prints PAD1685-VERDICT lines on stdout.
 */
#include <endian.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/usb/ch9.h>
#include <linux/usb/functionfs.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int ep0, ep_evt = -1, ep_in = -1, ep_out = -1;
static const char *dir, *dir_chip = "";
static uint16_t lmp_subver, hci_rev;
static uint8_t hci_ver, key_id;	/* PAD-1689: v6.6 matches the HCI version too; v2 firmware asks the key id */
static uint8_t rom;
static uint8_t *expect, got[200000];
static long expect_len, got_len;
static int patched, frags;

struct {
	struct usb_functionfs_descs_head h;
	struct {
		struct usb_interface_descriptor intf;
		struct usb_endpoint_descriptor_no_audio evt, in, out;
	} __attribute__((packed)) fs, hs;
} __attribute__((packed)) descs;

static const struct {
	struct usb_functionfs_strings_head h;
	struct { uint16_t code; const char str1[sizeof("Realtek Bluetooth (PAD-1685 fake)")]; } __attribute__((packed)) lang;
} __attribute__((packed)) strs = {
	.h = { .magic = FUNCTIONFS_STRINGS_MAGIC, .length = sizeof(strs), .str_count = 1, .lang_count = 1 },
	.lang = { 0x0409, "Realtek Bluetooth (PAD-1685 fake)" },
};

static void fill(int hs)
{
	typeof(descs.fs) *d = hs ? &descs.hs : &descs.fs;
	d->intf = (struct usb_interface_descriptor){ .bLength = sizeof d->intf, .bDescriptorType = USB_DT_INTERFACE,
		.bNumEndpoints = 3, .bInterfaceClass = 0xe0, .bInterfaceSubClass = 1, .bInterfaceProtocol = 1, .iInterface = 1 };
	d->evt = (struct usb_endpoint_descriptor_no_audio){ .bLength = sizeof d->evt, .bDescriptorType = USB_DT_ENDPOINT,
		.bEndpointAddress = 1 | USB_DIR_IN, .bmAttributes = USB_ENDPOINT_XFER_INT, .wMaxPacketSize = htole16(16),
		.bInterval = hs ? 4 : 1 };
	d->in = (struct usb_endpoint_descriptor_no_audio){ .bLength = sizeof d->in, .bDescriptorType = USB_DT_ENDPOINT,
		.bEndpointAddress = 2 | USB_DIR_IN, .bmAttributes = USB_ENDPOINT_XFER_BULK, .wMaxPacketSize = htole16(hs ? 512 : 64) };
	d->out = (struct usb_endpoint_descriptor_no_audio){ .bLength = sizeof d->out, .bDescriptorType = USB_DT_ENDPOINT,
		.bEndpointAddress = 3 | USB_DIR_OUT, .bmAttributes = USB_ENDPOINT_XFER_BULK, .wMaxPacketSize = htole16(hs ? 512 : 64) };
}

/* "combo": the RTL8821CU stick's layout - Bluetooth (0), its audio interface (1, no endpoints at alt 0), Wi-Fi (2) */
struct {
	struct usb_functionfs_descs_head h;
	struct {
		struct usb_interface_descriptor intf;
		struct usb_endpoint_descriptor_no_audio evt, in, out;
		struct usb_interface_descriptor isoc, wifi;
		struct usb_endpoint_descriptor_no_audio win, wout1, wout2;
	} __attribute__((packed)) fs, hs;
} __attribute__((packed)) combo;

static void fill_combo(int hs)
{
	typeof(combo.fs) *d = hs ? &combo.hs : &combo.fs;
	typeof(descs.fs) *b = hs ? &descs.hs : &descs.fs;
	int mp = hs ? 512 : 64;
	d->intf = b->intf;
	d->evt = b->evt;
	d->in = b->in;
	d->out = b->out;
	d->isoc = (struct usb_interface_descriptor){ .bLength = sizeof d->isoc, .bDescriptorType = USB_DT_INTERFACE,
		.bInterfaceNumber = 1, .bNumEndpoints = 0, .bInterfaceClass = 0xe0, .bInterfaceSubClass = 1, .bInterfaceProtocol = 1 };
	d->wifi = (struct usb_interface_descriptor){ .bLength = sizeof d->wifi, .bDescriptorType = USB_DT_INTERFACE,
		.bInterfaceNumber = 2, .bNumEndpoints = 3, .bInterfaceClass = 0xff, .bInterfaceSubClass = 0xff, .bInterfaceProtocol = 0xff };
	d->win = (struct usb_endpoint_descriptor_no_audio){ .bLength = sizeof d->win, .bDescriptorType = USB_DT_ENDPOINT,
		.bEndpointAddress = 4 | USB_DIR_IN, .bmAttributes = USB_ENDPOINT_XFER_BULK, .wMaxPacketSize = htole16(mp) };
	d->wout1 = (struct usb_endpoint_descriptor_no_audio){ .bLength = sizeof d->wout1, .bDescriptorType = USB_DT_ENDPOINT,
		.bEndpointAddress = 5 | USB_DIR_OUT, .bmAttributes = USB_ENDPOINT_XFER_BULK, .wMaxPacketSize = htole16(mp) };
	d->wout2 = (struct usb_endpoint_descriptor_no_audio){ .bLength = sizeof d->wout2, .bDescriptorType = USB_DT_ENDPOINT,
		.bEndpointAddress = 6 | USB_DIR_OUT, .bmAttributes = USB_ENDPOINT_XFER_BULK, .wMaxPacketSize = htole16(mp) };
}

static void event_cc(uint16_t op, const uint8_t *params, int plen)
{
	uint8_t ev[300];
	ev[0] = 0x0e;
	ev[1] = 3 + plen;
	ev[2] = 1;
	ev[3] = op & 0xff;
	ev[4] = op >> 8;
	memcpy(ev + 5, params, plen);
	if (write(ep_evt, ev, 5 + plen) != 5 + plen)
		printf("PAD1685-FAKE event write failed: %s\n", strerror(errno));
}

static int ret_len(uint16_t op)
{
	switch (op) {
	case 0x1002: return 65;		/* supported commands */
	case 0x1003: return 9;		/* local features */
	case 0x1004: return 11;		/* extended features */
	case 0x1005: return 8;		/* buffer size */
	case 0x1009: return 7;		/* BD_ADDR */
	case 0x0c23: return 4;		/* class of device */
	case 0x0c14: return 249;	/* local name */
	case 0x0c25: return 3;		/* voice setting */
	case 0x0c38: return 2;		/* num supported IAC */
	case 0x0c58: return 2;		/* inquiry response tx power */
	case 0x0c1b: return 5;		/* page scan activity */
	case 0x0c46: return 2;		/* page scan type */
	default: return 1;
	}
}

static void command(const uint8_t *c, int len)
{
	uint16_t op = c[0] | c[1] << 8;
	uint8_t r[260] = { 0 };

	if (op == 0x1001) {		/* Read Local Version */
		r[1] = hci_ver;
		r[2] = hci_rev & 0xff; r[3] = hci_rev >> 8;
		r[4] = hci_ver;
		r[5] = 0x5d; r[6] = 0x00;	/* Realtek */
		uint16_t sv = patched ? 0x7b7b : lmp_subver;
		r[7] = sv & 0xff; r[8] = sv >> 8;
		printf("PAD1685-FAKE read local version -> lmp_subver %04x\n", sv);
		event_cc(op, r, 9);
		return;
	}
	if (op == 0xfc61 && len == 8) {	/* PAD-1689: Realtek vendor register read (5-byte address) */
		static const uint8_t subver[5] = { 0x10, 0x38, 0x04, 0x28, 0x80 }, rev[5] = { 0x10, 0x3a, 0x04, 0x28, 0x80 },
			sec[5] = { 0x10, 0xa4, 0x0d, 0x00, 0xb0 };
		const char *what = "other";
		if (!memcmp(c + 3, subver, 5)) { r[1] = lmp_subver & 0xff; r[2] = lmp_subver >> 8; what = "chip subver"; }
		else if (!memcmp(c + 3, rev, 5)) { r[1] = hci_rev & 0xff; r[2] = hci_rev >> 8; what = "chip rev"; }
		else if (!memcmp(c + 3, sec, 5)) { r[1] = key_id; what = "security key id"; }
		printf("PAD1685-FAKE vendor read %s -> %02x %02x\n", what, r[1], r[2]);
		event_cc(op, r, 3);
		return;
	}
	if (op == 0xfc6d) {		/* Realtek: Read ROM Version */
		r[1] = rom;
		printf("PAD1685-FAKE read ROM version -> %d\n", rom);
		event_cc(op, r, 2);
		return;
	}
	if (op == 0xfc20) {		/* Realtek: download a firmware fragment */
		int n = len - 4;
		memcpy(got + got_len, c + 4, n);
		got_len += n;
		frags++;
		r[1] = c[3];
		event_cc(op, r, 2);
		if (c[3] & 0x80) {
			patched = 1;
			int same = got_len == expect_len && !memcmp(got, expect, expect_len);
			printf("PAD1685-VERDICT download %s: %ld bytes in %d fragments, expected %ld\n",
			       same ? "MATCHES" : "DIFFERS", got_len, frags, expect_len);
		}
		return;
	}
	if (op == 0x1009) {
		r[1] = 0x56; r[2] = 0x34; r[3] = 0x12; r[4] = 0x4c; r[5] = 0xe0; r[6] = 0x00;
	}
	printf("PAD1685-FAKE command %04x (%d bytes)\n", op, len);
	event_cc(op, r, ret_len(op));
}

static void *drain(void *arg)
{
	uint8_t buf[1024];
	(void)arg;
	while (read(ep_out, buf, sizeof buf) >= 0)
		;
	return NULL;
}

static int ep(const char *name, int flags)
{
	char p[256];
	snprintf(p, sizeof p, "%s/%s", dir, name);
	return open(p, flags);
}

int main(int argc, char **argv)
{
	const char *chip = argv[2];
	dir_chip = chip;
	FILE *f;

	setvbuf(stdout, NULL, _IONBF, 0);
	dir = argv[1];
	rom = atoi(argv[3]);
	key_id = argc > 6 ? atoi(argv[6]) : 0;
	if (!strcmp(chip, "8822b")) { lmp_subver = 0x8822; hci_rev = 0x000b; hci_ver = 0x07; }
	else if (!strcmp(chip, "8821c")) { lmp_subver = 0x8821; hci_rev = 0x000c; hci_ver = 0x08; }
	else if (!strcmp(chip, "8761b")) { lmp_subver = 0x8761; hci_rev = 0x000b; hci_ver = 0x0a; }
	else if (!strcmp(chip, "8851b")) { lmp_subver = 0x8851; hci_rev = 0x000b; hci_ver = 0x0c; }
	else if (!strcmp(chip, "8822c")) { lmp_subver = 0x8822; hci_rev = 0x000c; hci_ver = 0x0a; }
	else return 2;
	f = fopen(argv[4], "rb");
	expect = malloc(200000);
	expect_len = fread(expect, 1, 200000, f);
	fclose(f);

	descs.h.magic = FUNCTIONFS_DESCRIPTORS_MAGIC;
	descs.h.length = sizeof descs;
	descs.h.fs_count = 4;
	descs.h.hs_count = 4;
	fill(0);
	fill(1);
	void *dp = &descs;
	size_t dn = sizeof descs;
	if (argc > 5 && !strcmp(argv[5], "combo")) {
		fill_combo(0);
		fill_combo(1);
		combo.h = descs.h;
		combo.h.length = sizeof combo;
		combo.h.fs_count = combo.h.hs_count = 9;
		dp = &combo;
		dn = sizeof combo;
		printf("PAD1685-FAKE combo layout: Bluetooth 0, its audio 1, Wi-Fi 2\n");
	}
	ep0 = ep("ep0", O_RDWR);
	if (ep0 < 0 || write(ep0, dp, dn) < 0 || write(ep0, &strs, sizeof strs) < 0) {
		printf("PAD1685-FAKE ep0 set-up failed: %s\n", strerror(errno));
		return 1;
	}
	printf("PAD1685-FAKE %s ready (lmp_subver %04x, hci_rev %04x, rom %d, expecting %ld bytes)\n",
	       chip, lmp_subver, hci_rev, rom, expect_len);
	for (;;) {
		struct usb_functionfs_event e;
		int rn = read(ep0, &e, sizeof e);
		if (rn != sizeof e) {
			printf("PAD1685-FAKE ep0 read %d: %s\n", rn, strerror(errno));
			sleep(1);
			continue;
		}
		printf("PAD1685-FAKE event %d", e.type);
		if (e.type == FUNCTIONFS_SETUP)
			printf(" setup %02x %02x len %d", e.u.setup.bRequestType, e.u.setup.bRequest, le16toh(e.u.setup.wLength));
		printf("\n");
		if (e.type == FUNCTIONFS_ENABLE && ep_evt < 0) {
			pthread_t t;
			ep_evt = ep("ep1", O_RDWR);
			ep_in = ep("ep2", O_RDWR);
			ep_out = ep("ep3", O_RDWR);
			pthread_create(&t, NULL, drain, NULL);
			printf("PAD1685-FAKE enabled by the host\n");
		} else if (e.type == FUNCTIONFS_SETUP) {
			int n = le16toh(e.u.setup.wLength);
			uint8_t buf[300];
			if ((e.u.setup.bRequestType & USB_TYPE_MASK) == USB_TYPE_VENDOR && e.u.setup.bRequest == 0x05) {
				/* PAD-1689: Realtek Wi-Fi register access (vendor request 5, wValue = address).  Reads give
				 * the 8851B's chip id at R_AX_SYS_CHIPINFO (0xfc) and 0 elsewhere; writes are taken and dropped. */
				unsigned addr = le16toh(e.u.setup.wValue);
				static int reads, writes;
				if (e.u.setup.bRequestType & USB_DIR_IN) {
					memset(buf, 0, sizeof buf);
					if (addr == 0xfc && !strcmp(dir_chip, "8851b"))
						buf[0] = 0x54;
					if (n > (int)sizeof buf)
						n = sizeof buf;
					if (write(ep0, buf, n) != n)
						printf("PAD1685-FAKE wifi reg read reply failed: %s\n", strerror(errno));
					if (++reads <= 8 || addr == 0xfc)
						printf("PAD1689-FAKE wifi reg read %04x (%d bytes) -> %02x\n", addr, n, buf[0]);
				} else {
					if (read(ep0, buf, n > (int)sizeof buf ? (int)sizeof buf : n) < 0)	/* 0 bytes = ack */
						printf("PAD1685-FAKE wifi reg write read failed: %s\n", strerror(errno));
					if (++writes <= 8)
						printf("PAD1689-FAKE wifi reg write %04x (%d bytes)\n", addr, n);
				}
			} else if (!(e.u.setup.bRequestType & USB_DIR_IN) && n > 0) {
				int got = read(ep0, buf, n);
				if (got == n)
					command(buf, n);
				else
					printf("PAD1685-FAKE data read %d of %d: %s\n", got, n, strerror(errno));
			} else {
				read(ep0, buf, 0);	/* stall anything else */
			}
		}
	}
}
