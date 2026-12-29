/* SPDX-License-Identifier: GPL-3.0-or-later */
/* pploader: replaces the first stage (SPL) of the card's boot loader in place, when the loader is a listed release and
 * the result is exactly the loader the running system was built with. Written here; no code taken from elsewhere.
 *
 *   pploader DIR [DEV]    DIR: first-stage.bin, the new first stage, and upgrade.conf: the loader's length (bytes=), the
 *                         SHA-256 it must have after the write (to=) and those of the loaders it may replace (from=, one
 *                         a line); DEV: the card's whole-disk device, default /dev/mmcblk0
 *
 * One line on stdout. Exit codes; the card is written only for "upgraded" and "failed":
 *   0 result=current, result=upgraded    1 usage    2 result=unknown: not a listed loader
 *   3 result=mismatch: the new first stage before the card's other bytes is not the to= loader
 *   4 result=error: the files or the card cannot be read, or the card cannot be opened for writing
 *   5 result=failed: written, but the card does not read back as the to= loader
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "sha256.h"

#define DEFAULT_DEV "/dev/mmcblk0"
#define SECTOR 512u
#define LOADER_AT ((off_t)16 * SECTOR)	/* where the H700's boot ROM looks */
#define LOADER_MAX ((32768u - 16u) * SECTOR)	/* up to the first partition */
#define ALIGN 4096u
#define ATTEMPTS 3
#define FROM_MAX 16

struct upgrade {
	size_t bytes;
	char to[65];
	char from[FROM_MAX][65];
	int froms;
};

static int error(const char *what)
{
	printf("result=error %s: %s\n", what, errno ? strerror(errno) : "not valid");
	return 4;
}

/* Past the page cache, so that a read shows what the card holds. */
static int open_uncached(const char *path, int flags)
{
#ifdef O_DIRECT
	return open(path, flags | O_DIRECT | O_CLOEXEC);
#else
	int fd = open(path, flags | O_CLOEXEC);

#ifdef F_NOCACHE
	if (fd >= 0)
		fcntl(fd, F_NOCACHE, 1);
#endif
	return fd;
#endif
}

static int read_all(int fd, uint8_t *buf, size_t len, off_t off)
{
	while (len) {
		ssize_t n = pread(fd, buf, len, off);

		if (n < 0 && errno == EINTR)
			continue;
		if (n <= 0) {
			if (!n)
				errno = EIO;
			return -1;
		}
		buf += n;
		off += n;
		len -= (size_t)n;
	}
	return 0;
}

#ifdef PPLOADER_TEST
/* Host tests only (tests/unit/test_pploader.py): PPLOADER_TEST_WRITES has a letter per write: b writes a wrong byte,
 * s stops half way, f fails, anything else writes. */
static ssize_t card_write(int fd, const uint8_t *buf, size_t len, off_t off)
{
	static const char *plan;
	uint8_t *bad;
	ssize_t n;

	if (!plan)
		plan = getenv("PPLOADER_TEST_WRITES") ? getenv("PPLOADER_TEST_WRITES") : "";
	switch (*plan ? *plan++ : 0) {
	case 'f':
		errno = EIO;
		return -1;
	case 's':
		return pwrite(fd, buf, len / 2, off);
	case 'b':
		bad = aligned_alloc(ALIGN, (len + ALIGN - 1) / ALIGN * ALIGN);
		if (!bad)
			return -1;
		memcpy(bad, buf, len);
		bad[len / 2] ^= 1;
		n = pwrite(fd, bad, len, off);
		free(bad);
		return n;
	}
	return pwrite(fd, buf, len, off);
}
#else
#define card_write pwrite
#endif

static void hex_digest(struct sha256 *s, char out[65])
{
	uint8_t digest[32];
	int i;

	sha256_final(s, digest);
	for (i = 0; i < 32; i++)
		snprintf(out + 2 * i, 3, "%02x", digest[i]);
}

/* The SHA-256 of the loader made of head and what follows it in loader. */
static void hash_loader(const uint8_t *head, size_t head_len, const uint8_t *loader, size_t bytes, char out[65])
{
	struct sha256 s;

	sha256_init(&s);
	sha256_update(&s, head, head_len);
	sha256_update(&s, loader + head_len, bytes - head_len);
	hex_digest(&s, out);
}

static uint8_t *read_first_stage(const char *path, size_t *len)
{
	struct stat st;
	uint8_t *buf = NULL;
	int fd = open(path, O_RDONLY | O_CLOEXEC);

	if (fd < 0)
		return NULL;
	errno = 0;
	if (!fstat(fd, &st) && st.st_size > 0 && st.st_size <= (off_t)LOADER_MAX && !(st.st_size % SECTOR)) {
		*len = (size_t)st.st_size;
		buf = aligned_alloc(ALIGN, (*len + ALIGN - 1) / ALIGN * ALIGN);
		if (buf && read_all(fd, buf, *len, 0)) {
			free(buf);
			buf = NULL;
		}
	}
	close(fd);
	return buf;
}

static int is_sha256(const char *s)
{
	return strlen(s) == 64 && strspn(s, "0123456789abcdef") == 64;
}

static int read_upgrade(const char *path, struct upgrade *u)
{
	char line[160], *value;
	int ok = 1;
	FILE *f = fopen(path, "re");

	if (!f)
		return -1;
	errno = 0;
	memset(u, 0, sizeof *u);
	while (ok && fgets(line, sizeof line, f)) {
		line[strcspn(line, "\n")] = 0;
		value = strchr(line, '=');
		if (line[0] == '#' || !value)
			continue;
		*value++ = 0;
		if (!strcmp(line, "bytes")) {
			u->bytes = strtoul(value, NULL, 10);
		} else if (!strcmp(line, "to")) {
			ok = is_sha256(value);
			snprintf(u->to, sizeof u->to, "%s", value);
		} else if (!strcmp(line, "from")) {
			ok = is_sha256(value) && u->froms < FROM_MAX;
			if (ok)
				memcpy(u->from[u->froms++], value, 65);
		}
	}
	fclose(f);
	return ok && u->bytes && u->bytes <= LOADER_MAX && u->to[0] && u->froms ? 0 : -1;
}

static int is_listed(const struct upgrade *u, const char *sha)
{
	int i;

	for (i = 0; i < u->froms; i++)
		if (!strcmp(u->from[i], sha))
			return 1;
	return 0;
}

static int write_first_stage(const char *dev, const uint8_t *stage, size_t stage_len, uint8_t *loader, size_t span,
			     const struct upgrade *u)
{
	const char *why = "";
	char sha[65];
	int attempt, fd = open_uncached(dev, O_RDWR);

	if (fd < 0)
		return error(dev);
	for (attempt = 1; attempt <= ATTEMPTS; attempt++) {
		errno = 0;
		if (card_write(fd, stage, stage_len, LOADER_AT) != (ssize_t)stage_len || fsync(fd)) {
			why = errno ? strerror(errno) : "short write";
			continue;
		}
		if (read_all(fd, loader, span, LOADER_AT)) {
			why = strerror(errno);
			continue;
		}
		hash_loader(loader, stage_len, loader, u->bytes, sha);
		if (!strcmp(sha, u->to)) {
			close(fd);
			printf("result=upgraded attempts=%d\n", attempt);
			return 0;
		}
		why = "read back differs";
	}
	close(fd);
	printf("result=failed attempts=%d: %s\n", ATTEMPTS, why);
	return 5;
}

int main(int argc, char **argv)
{
	const char *dev = argc == 3 ? argv[2] : DEFAULT_DEV;
	char path[512], sha[65];
	uint8_t *stage, *loader;
	size_t stage_len = 0, span;
	struct upgrade u;
	int fd, r;

	if (argc != 2 && argc != 3) {
		fprintf(stderr, "usage: pploader DIR [DEV]\n");
		return 1;
	}
	snprintf(path, sizeof path, "%s/first-stage.bin", argv[1]);
	stage = read_first_stage(path, &stage_len);
	if (!stage)
		return error(path);
	snprintf(path, sizeof path, "%s/upgrade.conf", argv[1]);
	if (read_upgrade(path, &u) || u.bytes <= stage_len)
		return error(path);
	span = (u.bytes + SECTOR - 1) / SECTOR * SECTOR;
	loader = aligned_alloc(ALIGN, (span + ALIGN - 1) / ALIGN * ALIGN);
	if (!loader)
		return error("memory");

	fd = open_uncached(dev, O_RDONLY);
	if (fd < 0)
		return error(dev);
	r = read_all(fd, loader, stage_len, LOADER_AT);
	if (!r && !memcmp(loader, stage, stage_len)) {
		close(fd);
		printf("result=current\n");
		return 0;
	}
	if (!r)
		r = read_all(fd, loader, span, LOADER_AT);
	if (r) {
		r = error(dev);
		close(fd);
		return r;
	}
	close(fd);

	hash_loader(loader, stage_len, loader, u.bytes, sha);
	if (!is_listed(&u, sha)) {
		printf("result=unknown sha256=%s\n", sha);
		return 2;
	}
	hash_loader(stage, stage_len, loader, u.bytes, sha);
	if (strcmp(sha, u.to)) {
		printf("result=mismatch sha256=%s\n", sha);
		return 3;
	}
	return write_first_stage(dev, stage, stage_len, loader, span, &u);
}
