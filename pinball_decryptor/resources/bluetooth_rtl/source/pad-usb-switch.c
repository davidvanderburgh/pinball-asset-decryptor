/*
 * pad-usb-switch (PAD-1685): turn a Realtek Wi-Fi + Bluetooth stick that arrived as its "driver disc" (a USB CD-ROM,
 * 0bda:1a2b) into the stick itself, as usb_modeswitch's StandardEject does, on a Stern Spike 2 machine that has no
 * usb_modeswitch.  Run by udev for each such device (and by hand: pad-usb-switch [BUS DEV]).
 *
 * Talks to the device through usbfs (/dev/bus/usb/BBB/DDD): detaches the kernel's usb-storage from the disc's
 * interface, claims it, and sends two SCSI commands over Bulk-Only Transport: PREVENT ALLOW MEDIUM REMOVAL (allow)
 * and START STOP UNIT with LoEj (eject).  The stick then leaves the bus and comes back as its Wi-Fi + Bluetooth self.
 *
 * Build (any armhf cross compiler, static): arm-linux-gnueabihf-gcc -static -O2 -o pad-usb-switch pad-usb-switch.c
 * Licence: GPL-2.0-or-later.
 */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/usbdevice_fs.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

#define VENDOR 0x0bda
#define DISC 0x1a2b

static int read_hex(const char *dir, const char *name)
{
	char p[300], b[32] = "";
	FILE *f;
	snprintf(p, sizeof p, "%s/%s", dir, name);
	if (!(f = fopen(p, "r")))
		return -1;
	if (!fgets(b, sizeof b, f))
		b[0] = 0;
	fclose(f);
	return (int)strtol(b, NULL, 16);
}

static int read_dec(const char *dir, const char *name)
{
	char p[300], b[32] = "";
	FILE *f;
	snprintf(p, sizeof p, "%s/%s", dir, name);
	if (!(f = fopen(p, "r")))
		return -1;
	if (!fgets(b, sizeof b, f))
		b[0] = 0;
	fclose(f);
	return atoi(b);
}

/* the mass-storage interface and its two bulk endpoints, from the raw descriptors usbfs gives */
static int find_msc(int fd, int *intf, int *ep_in, int *ep_out)
{
	unsigned char d[4096];
	int n = read(fd, d, sizeof d), i = 0, in_msc = 0;
	*intf = *ep_in = *ep_out = -1;
	while (n > 0 && i + 1 < n && d[i] >= 2) {
		if (d[i + 1] == 4 && i + 5 < n) {		/* interface */
			in_msc = d[i + 5] == 8;			/* mass storage */
			if (in_msc && *intf < 0)
				*intf = d[i + 2];
		} else if (d[i + 1] == 5 && in_msc && *intf >= 0 && i + 3 < n && (d[i + 3] & 3) == 2) {
			if (d[i + 2] & 0x80) {
				if (*ep_in < 0)
					*ep_in = d[i + 2];
			} else if (*ep_out < 0) {
				*ep_out = d[i + 2];
			}
		}
		i += d[i];
	}
	return *intf >= 0 && *ep_in >= 0 && *ep_out >= 0 ? 0 : -1;
}

static int bulk(int fd, int ep, void *data, int len)
{
	struct usbdevfs_bulktransfer t = { .ep = (unsigned)ep, .len = (unsigned)len, .timeout = 3000, .data = data };
	return ioctl(fd, USBDEVFS_BULK, &t);
}

/* one SCSI command with no data stage: CBW out, CSW in.  0 = sent (the eject may end the device before the CSW) */
static int scsi(int fd, int ep_in, int ep_out, uint32_t tag, const unsigned char *cdb, int cdb_len, const char *what)
{
	unsigned char cbw[31] = { 'U', 'S', 'B', 'C' }, csw[13];
	memcpy(cbw + 4, &tag, 4);
	cbw[14] = cdb_len;
	memcpy(cbw + 15, cdb, cdb_len);
	if (bulk(fd, ep_out, cbw, sizeof cbw) != (int)sizeof cbw) {
		fprintf(stderr, "pad-usb-switch: %s: send failed: %s\n", what, strerror(errno));
		return -1;
	}
	if (bulk(fd, ep_in, csw, sizeof csw) == (int)sizeof csw)
		printf("pad-usb-switch: %s: status %d\n", what, csw[12]);
	else
		printf("pad-usb-switch: %s: sent (no status back)\n", what);
	return 0;
}

static int switch_one(int bus, int dev)
{
	static const unsigned char allow[6] = { 0x1e, 0, 0, 0, 0, 0 };
	static const unsigned char eject[6] = { 0x1b, 0, 0, 0, 0x02, 0 };
	char path[64];
	int fd, intf, ep_in, ep_out;
	struct usbdevfs_ioctl disc;

	snprintf(path, sizeof path, "/dev/bus/usb/%03d/%03d", bus, dev);
	if ((fd = open(path, O_RDWR)) < 0) {
		fprintf(stderr, "pad-usb-switch: %s: %s\n", path, strerror(errno));
		return 1;
	}
	if (find_msc(fd, &intf, &ep_in, &ep_out)) {
		fprintf(stderr, "pad-usb-switch: %s: no mass-storage interface\n", path);
		close(fd);
		return 1;
	}
	disc = (struct usbdevfs_ioctl){ .ifno = intf, .ioctl_code = USBDEVFS_DISCONNECT, .data = NULL };
	ioctl(fd, USBDEVFS_IOCTL, &disc);			/* usb-storage lets go (fails harmlessly if unbound) */
	if (ioctl(fd, USBDEVFS_CLAIMINTERFACE, &intf)) {
		fprintf(stderr, "pad-usb-switch: %s: claim interface %d: %s\n", path, intf, strerror(errno));
		close(fd);
		return 1;
	}
	printf("pad-usb-switch: %s: Realtek driver disc, interface %d, endpoints %02x/%02x: ejecting\n",
	       path, intf, ep_in, ep_out);
	scsi(fd, ep_in, ep_out, 0x12345678, allow, sizeof allow, "allow medium removal");
	int r = scsi(fd, ep_in, ep_out, 0x12345679, eject, sizeof eject, "eject");
	ioctl(fd, USBDEVFS_RELEASEINTERFACE, &intf);
	close(fd);
	return r ? 1 : 0;
}

int main(int argc, char **argv)
{
	DIR *d;
	struct dirent *e;
	int done = 0, bad = 0;

	if (argc == 3)
		return switch_one(atoi(argv[1]), atoi(argv[2]));
	if (!(d = opendir("/sys/bus/usb/devices")))
		return 1;
	while ((e = readdir(d))) {
		char dir[300];
		if (e->d_name[0] == '.' || strchr(e->d_name, ':'))
			continue;
		snprintf(dir, sizeof dir, "/sys/bus/usb/devices/%s", e->d_name);
		if (read_hex(dir, "idVendor") != VENDOR || read_hex(dir, "idProduct") != DISC)
			continue;
		bad |= switch_one(read_dec(dir, "busnum"), read_dec(dir, "devnum"));
		done++;
	}
	closedir(d);
	if (!done)
		printf("pad-usb-switch: no Realtek driver disc (0bda:1a2b) on the bus\n");
	return bad;
}
