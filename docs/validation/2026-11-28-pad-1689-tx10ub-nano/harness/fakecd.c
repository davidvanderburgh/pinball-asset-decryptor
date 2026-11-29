/*
 * PAD-1685 test: a fake Realtek "driver disc" (USB CD-ROM, Bulk-Only Transport) on FunctionFS.
 *   fakecd <ffs dir>
 * Answers INQUIRY as a CD-ROM (type 5), fails everything else with a CSW status 1, and reports
 * PAD1685-VERDICT lines for PREVENT ALLOW MEDIUM REMOVAL and an eject (START STOP UNIT with LoEj).
 */
#include <endian.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/usb/ch9.h>
#include <linux/usb/functionfs.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static const char *dir;
static int ep_in = -1, ep_out = -1;

static struct {
	struct usb_functionfs_descs_head h;
	struct {
		struct usb_interface_descriptor intf;
		struct usb_endpoint_descriptor_no_audio in, out;
	} __attribute__((packed)) fs, hs;
} __attribute__((packed)) descs;

static const struct {
	struct usb_functionfs_strings_head h;
	struct { uint16_t code; const char s[sizeof("Realtek driver disc (PAD-1685 fake)")]; } __attribute__((packed)) lang;
} __attribute__((packed)) strs = {
	.h = { .magic = FUNCTIONFS_STRINGS_MAGIC, .length = sizeof(strs), .str_count = 1, .lang_count = 1 },
	.lang = { 0x0409, "Realtek driver disc (PAD-1685 fake)" },
};

static void fill(int hs)
{
	typeof(descs.fs) *d = hs ? &descs.hs : &descs.fs;
	int mp = hs ? 512 : 64;
	d->intf = (struct usb_interface_descriptor){ .bLength = sizeof d->intf, .bDescriptorType = USB_DT_INTERFACE,
		.bNumEndpoints = 2, .bInterfaceClass = 8, .bInterfaceSubClass = 6, .bInterfaceProtocol = 0x50, .iInterface = 1 };
	d->in = (struct usb_endpoint_descriptor_no_audio){ .bLength = sizeof d->in, .bDescriptorType = USB_DT_ENDPOINT,
		.bEndpointAddress = 1 | USB_DIR_IN, .bmAttributes = USB_ENDPOINT_XFER_BULK, .wMaxPacketSize = htole16(mp) };
	d->out = (struct usb_endpoint_descriptor_no_audio){ .bLength = sizeof d->out, .bDescriptorType = USB_DT_ENDPOINT,
		.bEndpointAddress = 2 | USB_DIR_OUT, .bmAttributes = USB_ENDPOINT_XFER_BULK, .wMaxPacketSize = htole16(mp) };
}

static void *bot(void *arg)
{
	unsigned char cbw[64];
	(void)arg;
	for (;;) {
		int n = read(ep_out, cbw, sizeof cbw);
		if (n < 0) {
			usleep(100000);
			continue;
		}
		if (n != 31 || memcmp(cbw, "USBC", 4))
			continue;
		uint32_t len = cbw[8] | cbw[9] << 8 | cbw[10] << 16 | (uint32_t)cbw[11] << 24;
		unsigned char op = cbw[15], status = 1, csw[13] = { 'U', 'S', 'B', 'S' };
		if (op == 0x12) {				/* INQUIRY: a CD-ROM */
			unsigned char inq[36] = { 0x05, 0x80, 0x02, 0x02, 31 };
			memcpy(inq + 8, "Realtek DISK            1.00", 28);
			int k = len < sizeof inq ? (int)len : (int)sizeof inq;
			if (write(ep_in, inq, k) == k)
				status = 0;
			len -= k;
		} else if (op == 0x1e) {
			status = 0;
			printf("PAD1685-VERDICT disc: PREVENT ALLOW MEDIUM REMOVAL (allow=%d)\n", !(cbw[19] & 1));
		} else if (op == 0x1b) {
			status = 0;
			printf("PAD1685-VERDICT disc: START STOP UNIT %s\n",
			       (cbw[19] & 2) && !(cbw[19] & 1) ? "EJECT" : "(not an eject)");
		}
		memcpy(csw + 4, cbw + 4, 4);			/* tag */
		csw[8] = len & 0xff; csw[9] = len >> 8; csw[10] = len >> 16; csw[11] = len >> 24;
		csw[12] = status;
		if (write(ep_in, csw, sizeof csw) != sizeof csw)
			printf("PAD1685-FAKECD csw write: %s\n", strerror(errno));
	}
	return NULL;
}

int main(int argc, char **argv)
{
	char p[256];
	int ep0;
	(void)argc;
	setvbuf(stdout, NULL, _IONBF, 0);
	dir = argv[1];
	descs.h.magic = FUNCTIONFS_DESCRIPTORS_MAGIC;
	descs.h.length = sizeof descs;
	descs.h.fs_count = descs.h.hs_count = 3;
	fill(0);
	fill(1);
	snprintf(p, sizeof p, "%s/ep0", dir);
	ep0 = open(p, O_RDWR);
	if (ep0 < 0 || write(ep0, &descs, sizeof descs) < 0 || write(ep0, &strs, sizeof strs) < 0) {
		printf("PAD1685-FAKECD ep0: %s\n", strerror(errno));
		return 1;
	}
	printf("PAD1685-FAKECD ready as a Realtek driver disc\n");
	for (;;) {
		struct usb_functionfs_event e;
		if (read(ep0, &e, sizeof e) != sizeof e)
			continue;
		if (e.type == FUNCTIONFS_ENABLE && ep_in < 0) {
			pthread_t t;
			snprintf(p, sizeof p, "%s/ep1", dir);
			ep_in = open(p, O_RDWR);
			snprintf(p, sizeof p, "%s/ep2", dir);
			ep_out = open(p, O_RDWR);
			pthread_create(&t, NULL, bot, NULL);
			printf("PAD1685-FAKECD enabled by the host\n");
		} else if (e.type == FUNCTIONFS_SETUP) {
			unsigned char b[8];
			if (e.u.setup.bRequestType & USB_DIR_IN)
				read(ep0, b, 0);		/* stall: GET MAX LUN -> one LUN */
			else
				read(ep0, b, le16toh(e.u.setup.wLength) < 8 ? le16toh(e.u.setup.wLength) : 8);
		}
	}
}
