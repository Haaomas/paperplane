/* SPDX-License-Identifier: GPL-3.0-or-later */
/* pphold: reads or sets how long Power must be held to start the device from off, the AXP717's power-on hold
 * (register 0x26 bits 1:0, ONLEVEL). Written here; no code taken from elsewhere.
 *
 *   pphold        prints hold_ms=N
 *   pphold MS     sets 128, 512, 1000 or 2000 ms, the register's other bits kept; silent when done
 *
 * Exit 0 done, 1 failed or refused (one line on stderr), 2 usage. The chip keeps the value until its battery is
 * drained or disconnected. Linux's axp20x driver never touches this register, so it is written over i2c-dev, on the
 * bus of the one i2c device at 0x34 that is an x-powers,axp717 bound to axp20x-i2c. */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

/* From <linux/i2c.h> and <linux/i2c-dev.h> (kernel ABI): the SDK has no kernel headers. */
#define I2C_M_RD 0x0001
#define I2C_RDWR 0x0707
struct i2c_msg { uint16_t addr, flags, len; uint8_t *buf; };
struct i2c_rdwr_ioctl_data { struct i2c_msg *msgs; uint32_t nmsgs; };

#define ADDR 0x34
#define REG  0x26
#define MASK 0x03

static const int times_ms[] = { 128, 512, 1000, 2000 };

#ifdef PPHOLD_TEST
/* Host tests only (tests/unit/test_pphold.py): sysfs and /dev under $PPHOLD_ROOT, and the bus a file whose byte at
 * REG is the register. */
static char g_root[512];
static const char *root(void)
{
	if (!g_root[0]) snprintf(g_root, sizeof g_root, "%s", getenv("PPHOLD_ROOT") ? getenv("PPHOLD_ROOT") : "");
	return g_root;
}
#else
static const char *root(void) { return ""; }
#endif

static int fail(const char *what)
{
	fprintf(stderr, "pphold: %s\n", what);
	return 1;
}

static int has_compatible(const char *dir, const char *want)
{
	char path[1024], buf[256];
	snprintf(path, sizeof path, "%s/of_node/compatible", dir);
	FILE *f = fopen(path, "r");
	if (!f) return 0;
	size_t n = fread(buf, 1, sizeof buf - 1, f);
	fclose(f);
	buf[n] = 0;
	for (size_t i = 0; i < n; i += strlen(buf + i) + 1) /* NUL-separated strings */
		if (!strcmp(buf + i, want)) return 1;
	return 0;
}

static int bound_to(const char *dir, const char *driver)
{
	char path[1024], link[300];
	snprintf(path, sizeof path, "%s/driver", dir);
	ssize_t l = readlink(path, link, sizeof link - 1);
	if (l <= 0) return 0;
	link[l] = 0;
	const char *base = strrchr(link, '/');
	return !strcmp(base ? base + 1 : link, driver);
}

/* The bus number of the AXP717, or -1 (none, or more than one). */
static int find_bus(void)
{
	char dir[600];
	snprintf(dir, sizeof dir, "%s/sys/bus/i2c/devices", root());
	DIR *d = opendir(dir);
	if (!d) return -1;
	int bus = -1, found = 0;
	struct dirent *e;
	while ((e = readdir(d))) {
		char *end;
		long n = strtol(e->d_name, &end, 10);
		if (end == e->d_name || n < 0 || n > 255 || strcmp(end, "-0034")) continue;
		char dev[900];
		snprintf(dev, sizeof dev, "%s/%s", dir, e->d_name);
		if (has_compatible(dev, "x-powers,axp717") && bound_to(dev, "axp20x-i2c")) {
			bus = (int)n;
			found++;
		}
	}
	closedir(d);
	return found == 1 ? bus : -1;
}

#ifdef PPHOLD_TEST
static int rd(int fd, unsigned char *val) { return pread(fd, val, 1, REG) == 1 ? 0 : -1; }
static int wr(int fd, unsigned char val)
{
	if (getenv("PPHOLD_TEST_STUCK")) return 0; /* a write the chip ignores */
	return pwrite(fd, &val, 1, REG) == 1 ? 0 : -1;
}
#else
static int rd(int fd, unsigned char *val)
{
	unsigned char reg = REG;
	struct i2c_msg msgs[2] = {
		{ .addr = ADDR, .flags = 0, .len = 1, .buf = &reg },
		{ .addr = ADDR, .flags = I2C_M_RD, .len = 1, .buf = val },
	};
	struct i2c_rdwr_ioctl_data x = { .msgs = msgs, .nmsgs = 2 };
	return ioctl(fd, I2C_RDWR, &x) == 2 ? 0 : -1;
}

static int wr(int fd, unsigned char val)
{
	unsigned char buf[2] = { REG, val };
	struct i2c_msg msg = { .addr = ADDR, .flags = 0, .len = 2, .buf = buf };
	struct i2c_rdwr_ioctl_data x = { .msgs = &msg, .nmsgs = 1 };
	return ioctl(fd, I2C_RDWR, &x) == 1 ? 0 : -1;
}
#endif

int main(int argc, char **argv)
{
	int want = -1;
	if (argc > 2) {
		fprintf(stderr, "usage: pphold [128|512|1000|2000]\n");
		return 2;
	}
	if (argc == 2) {
		for (int i = 0; i < 4; i++) {
			char word[8];
			snprintf(word, sizeof word, "%d", times_ms[i]);
			if (!strcmp(argv[1], word)) want = i;
		}
		if (want < 0) {
			fprintf(stderr, "usage: pphold [128|512|1000|2000]\n");
			return 2;
		}
	}
	int bus = find_bus();
	if (bus < 0) return fail("no single x-powers,axp717 at 0x34 bound to axp20x-i2c");
	char path[600], msg[700];
	snprintf(path, sizeof path, "%s/dev/i2c-%d", root(), bus);
	int fd = open(path, O_RDWR | O_CLOEXEC);
	if (fd < 0) {
		snprintf(msg, sizeof msg, "%s: %s", path, strerror(errno));
		return fail(msg);
	}
	unsigned char cur, now;
	if (rd(fd, &cur)) {
		snprintf(msg, sizeof msg, "read 0x%02x: %s", REG, strerror(errno));
		close(fd);
		return fail(msg);
	}
	if (want < 0) {
		printf("hold_ms=%d\n", times_ms[cur & MASK]);
		close(fd);
		return 0;
	}
	unsigned char target = (unsigned char)((cur & ~MASK) | want);
	int rc = 0;
	if (target != cur) {
		if (wr(fd, target)) {
			snprintf(msg, sizeof msg, "write 0x%02x: %s", REG, strerror(errno));
			rc = fail(msg);
		} else if (rd(fd, &now)) {
			snprintf(msg, sizeof msg, "read back 0x%02x: %s", REG, strerror(errno));
			rc = fail(msg);
		} else if (now != target) {
			snprintf(msg, sizeof msg, "read back 0x%02x, expected 0x%02x", now, target);
			rc = fail(msg);
		}
	}
	close(fd);
	return rc;
}
