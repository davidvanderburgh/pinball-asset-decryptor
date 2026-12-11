/*
 * PAD-1685 end-to-end /padtest: PID 1 on a PAD-built Godzilla card rootfs in QEMU.  Runs the card's own start-up
 * script for the Realtek adapters with the card's own shell, plugs in a fake RTL8851BU Wi-Fi 6 + Bluetooth stick (PAD-1689: TP-Link Archer TX10UB Nano, 3625:010b),
 * then runs spike-pinball-bluetooth's own radio-start.sh, and reports.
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

static int run(const char *what, char *const argv[])
{
	int st = 0;
	pid_t p = fork();
	if (!p) {
		execv(argv[0], argv);
		_exit(127);
	}
	waitpid(p, &st, 0);
	printf("PAD2055-E2E %s -> exit %d\n", what, WEXITSTATUS(st));
	return WEXITSTATUS(st);
}

static void finsmod(const char *path, const char *params)
{
	int fd = open(path, O_RDONLY);
	int r = syscall(SYS_finit_module, fd, params, 0);
	close(fd);
	if (r)
		printf("PAD2055-E2E test module %s: %s\n", path, strerror(errno));
}

static void klog(void)
{
	static char b[1 << 17];
	int n = klogctl(3, b, sizeof b), i;
	char *line = b;
	for (i = 0; i < n; i++)
		if (b[i] == '\n') {
			b[i] = 0;
			if (strstr(line, "RTL:") || strstr(line, "btusb") || strstr(line, "rtl8851bu") || strstr(line, "8851") || strstr(line, "Oops")
			    || strstr(line, "hci0") || strstr(line, "firmware") || strstr(line, "8821cu"))
				printf("PAD2055-KLOG %s\n", line);
			line = b + i + 1;
		}
}

static void mods(void)
{
	FILE *f = fopen("/proc/modules", "r");
	char l[256];
	while (f && fgets(l, sizeof l, f))
		printf("PAD2055-E2E module loaded: %s", l);
	if (f)
		fclose(f);
}

int main(void)
{
	setvbuf(stdout, NULL, _IONBF, 0);
	mount("proc", "/proc", "proc", 0, NULL);
	mount("sysfs", "/sys", "sysfs", 0, NULL);
	mount("devtmpfs", "/dev", "devtmpfs", 0, NULL);
	mount("tmpfs", "/tmp", "tmpfs", 0, NULL);
	mount("tmpfs", "/var/volatile", "tmpfs", 0, NULL);
	mkdir("/var/volatile/run", 0755);
	mkdir("/var/volatile/tmp", 0755);
	printf("\nPAD2055 on a PAD-built card rootfs: 5 GHz box on, no Bluetooth plugin\n");
	char *ls[] = { "/bin/sh", "-c", "for f in /etc/rc5.d/S30padbt /usr/local/padbt /etc/rc5.d/S31padwifi "
		       "/usr/local/padwifi/8851bu.ko /usr/local/padwifi/8821cu.ko /usr/local/padwifi/pad-usb-switch; do "
		       "[ -e $f ] && echo PAD2055-SH has $f || echo PAD2055-SH no $f; done", NULL };
	run("what is on the card", ls);
	char *s31[] = { "/bin/sh", "-c", "/etc/rc5.d/S31padwifi start; echo PAD2055-SH S31padwifi exit $?", NULL };
	run("the card's /bin/sh runs /etc/rc5.d/S31padwifi start", s31);
	mods();

	/* test bits: the virtual USB port and the fake TX10UB Nano (3625:010b) */
	finsmod("/padtest/mod/configfs.ko", "");
	finsmod("/padtest/mod/libcomposite.ko", "");
	finsmod("/padtest/mod/dummy_hcd.ko", "");
	finsmod("/padtest/mod/usb_f_fs.ko", "");
	finsmod("/padtest/mod/g_ffs.ko", "idVendor=0x3625 idProduct=0x010b iSerialNumber=PAD2055");
	mkdir("/dev/ffs", 0755);
	mount("bt", "/dev/ffs", "functionfs", 0, NULL);
	pid_t fake = fork();
	if (!fake) {
		execl("/padtest/fakertl", "fakertl", "/dev/ffs", "8851b", "0", "/padtest/exp/8851b.bin", "combo",
		      (char *)NULL);
		_exit(127);
	}
	sleep(20);
	for (int n = 0; n < 3; n++) {
		char link[160], to[160] = "";
		snprintf(link, sizeof link, "/sys/bus/usb/devices/3-1:1.%d/driver", n);
		ssize_t k = readlink(link, to, sizeof to - 1);
		if (k > 0)
			to[k] = 0;
		printf("PAD2055-VERDICT interface %d driver %s\n", n, k > 0 ? strrchr(to, '/') + 1 : "(none)");
	}
	char *helper[] = { "/bin/sh", "-c", "pidof pad-wifi-band >/dev/null || ps | grep -q '[p]ad-wifi-band' "
			   "&& echo PAD2055-SH helper running || echo PAD2055-SH helper NOT running", NULL };
	run("the 5 GHz helper", helper);
	mods();
	klog();
	printf("PAD2055 done\n");
	kill(fake, 9);
	sync();
	reboot(RB_POWER_OFF);
	return 0;
}
