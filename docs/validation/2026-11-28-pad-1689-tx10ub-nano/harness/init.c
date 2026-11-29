/*
 * PAD-1685 test /init for the Spike 2 kernel in QEMU: load the virtual USB pieces and a btusb, start the fake
 * Realtek chip as a 0bda:b82c (RTL8822BU Wi-Fi + Bluetooth) composite device, report what happened, power off.
 * Kernel command line: pad.drv=ours|stock pad.chip=8822b|8821c|8761b
 */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/klog.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

static char drv[16] = "ours", chip[16] = "8822b";
static int combo;
static char key[8] = "0";	/* PAD-1689: pad.key= the security key id the fake chip reports */
static int dbg;	/* PAD-1689: pad.dbg=1 loads the debug-logging 8851bu build (test only) */

static int insmod(const char *path, const char *params)
{
	int fd = open(path, O_RDONLY);
	struct stat st;
	char *buf;
	int r;
	if (fd < 0 || fstat(fd, &st))
		return -1;
	buf = malloc(st.st_size);
	read(fd, buf, st.st_size);
	close(fd);
	r = -1; errno = EFAULT;	/* always by file: init_module copies fail on this kernel */
	if (r && errno == EFAULT) {	/* then by file */
		fd = open(path, O_RDONLY);
		r = syscall(SYS_finit_module, fd, params, 0);
		close(fd);
		printf("PAD1685-INIT (by file) ");
	}
	printf("PAD1685-INIT insmod %s %s -> %s\n", path, params, r ? strerror(errno) : "ok");
	free(buf);
	return r;
}

static void cmdline(void)
{
	char b[1024] = { 0 }, *p;
	int fd = open("/proc/cmdline", O_RDONLY);
	read(fd, b, sizeof b - 1);
	close(fd);
	if ((p = strstr(b, "pad.drv=")))
		sscanf(p + 8, "%15s", drv);
	if ((p = strstr(b, "pad.chip=")))
		sscanf(p + 9, "%15s", chip);
	if ((p = strstr(b, "pad.key=")))
		sscanf(p + 8, "%7s", key);
	if (strstr(b, "pad.dbg=1"))
		dbg = 1;
	if (strstr(b, "pad.combo=1"))
		combo = 1;
	if (strstr(b, "pad.combo=cd"))
		combo = 2;
}

static void klog(void)
{
	static char b[1 << 17];
	int n = klogctl(3, b, sizeof b), i = 0;
	char *line = b;
	for (; i < n; i++)
		if (b[i] == '\n') {
			b[i] = 0;
			if (strstr(line, "Bluetooth") || strstr(line, "RTL") || strstr(line, "btusb") || strstr(line, "hci")
			    || strstr(line, "firmware") || strstr(line, "usb 3-") || strstr(line, "dummy") || strstr(line, "8821") || strstr(line, "8851") || strstr(line, "rtl") || strstr(line, "RTW") || strstr(line, "rtw") || strstr(line, "wlan") || strstr(line, "Oops") || strstr(line, "BUG"))
				printf("PAD1685-KLOG %s\n", line);
			line = b + i + 1;
		}
}

int main(void)
{
	char rom[16] = "0", path[64];
	int i;
	pid_t fake;

	setvbuf(stdout, NULL, _IONBF, 0);
	mount("devtmpfs", "/dev", "devtmpfs", 0, NULL);
	mount("proc", "/proc", "proc", 0, NULL);
	mount("sysfs", "/sys", "sysfs", 0, NULL);
	cmdline();
	printf("\nPAD1685-INIT driver=%s chip=%s\n", drv, chip);
	snprintf(path, sizeof path, "/exp/%s.rom", chip);
	FILE *f = fopen(path, "r");
	fgets(rom, sizeof rom, f);
	fclose(f);
	rom[strcspn(rom, "\n")] = 0;

	int tx10 = !strcmp(chip, "8851b");	/* PAD-1689: the TP-Link Archer TX10UB Nano, 3625:010b */
	insmod(!strcmp(drv, "stock") ? "/mod/btusb_stock.ko" : !strcmp(drv, "old") ? "/mod/btusb_1685.ko" : "/mod/btusb.ko", "");
	insmod("/mod/configfs.ko", "");
	insmod("/mod/libcomposite.ko", "");
	insmod("/mod/dummy_hcd.ko", "");
	insmod("/mod/usb_f_fs.ko", "");
	if (combo)
		insmod(tx10 ? (dbg ? "/mod/dbg_8851bu.ko" : "/mod/8851bu.ko") : "/mod/8821cu.ko", tx10 && !dbg ? "" : "rtw_drv_log_level=6");
	if (combo == 2) {		/* pad.combo=cd: the stick as its driver disc, then pad-usb-switch */
		insmod("/mod/g_ffs.ko", "idVendor=0x0bda idProduct=0x1a2b iSerialNumber=PAD1685");
		mkdir("/dev/ffs", 0755);
		mount("cd", "/dev/ffs", "functionfs", 0, NULL);
		fake = fork();
		if (!fake) {
			execl("/fakecd", "fakecd", "/dev/ffs", (char *)NULL);
			_exit(127);
		}
		sleep(12);		/* enumeration, usb-storage's scan */
		printf("PAD1685-VERDICT before: interface 0 driver %s\n",
		       access("/sys/bus/usb/devices/3-1:1.0/driver", F_OK) == 0 ? "bound" : "(none)");
		pid_t sw = fork();
		if (!sw) {
			execl("/pad-usb-switch", "pad-usb-switch", (char *)NULL);
			_exit(127);
		}
		int st = 0;
		waitpid(sw, &st, 0);
		printf("PAD1685-VERDICT pad-usb-switch exit %d\n", WEXITSTATUS(st));
		sleep(2);
		klog();
		printf("PAD1685-INIT done\n");
		kill(fake, 9);
		sync();
		reboot(RB_POWER_OFF);
	}
	insmod("/mod/g_ffs.ko", tx10 ? "idVendor=0x3625 idProduct=0x010b iSerialNumber=PAD1689"
				    : combo ? "idVendor=0x0bda idProduct=0xc820 iSerialNumber=PAD1685"
				    : "idVendor=0x0bda idProduct=0xb82c iSerialNumber=PAD1685");
	mkdir("/dev/ffs", 0755);
	if (mount("bt", "/dev/ffs", "functionfs", 0, NULL))
		printf("PAD1685-INIT mount functionfs: %s\n", strerror(errno));
	fake = fork();
	if (!fake) {
		snprintf(path, sizeof path, "/exp/%s.bin", chip);
		execl("/fakertl", "fakertl", "/dev/ffs", chip, rom, path, combo ? "combo" : "bt", key, (char *)NULL);
		_exit(127);
	}
	for (i = 0; i < 45; i++) {
		sleep(1);
		if (i == 30 || access("/sys/class/bluetooth/hci0", F_OK) == 0) {
			sleep(8);		/* let set-up and init finish */
			break;
		}
	}
	printf("PAD1685-VERDICT hci0 %s after %d s\n",
	       access("/sys/class/bluetooth/hci0", F_OK) == 0 ? "PRESENT" : "ABSENT", i + 1);
	for (int n = 0; n < 3; n++) {
		char link[160], to[160] = "";
		snprintf(link, sizeof link, "/sys/bus/usb/devices/3-1:1.%d/driver", n);
		ssize_t k = readlink(link, to, sizeof to - 1);
		if (k > 0)
			to[k] = 0;
		printf("PAD1685-VERDICT interface %d driver %s\n", n, k > 0 ? strrchr(to, '/') + 1 : "(none)");
	}
	if (access("/sys/class/net/wlan0", F_OK) == 0)
		printf("PAD1685-VERDICT wlan0 PRESENT\n");
	klog();
	printf("PAD1685-INIT done\n");
	kill(fake, 9);
	sync();
	reboot(RB_POWER_OFF);
	return 0;
}
