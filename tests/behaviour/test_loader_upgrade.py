#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The loader upgrade at a power-off or restart (system/lib/paperplane/shutdown.sh upgrade_loader), on the host.

Run with: python3 -I tests/behaviour/test_loader_upgrade.py

shutdown.sh runs in test_diag_shell's fixture tree with ppbootctl and pploader built by the host's C compiler, on a disk
image file with a made-up loader and a boot control record. A script in pploader's place logs each run among the other
commands. The program's own cases are in tests/unit/test_pploader.py.

Host only; writes only its fixture folders (removed afterwards); no bytecode.
"""

import hashlib
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_diag_shell as ds  # noqa: E402  (its Fixture, stand-ins and helpers)

ROOT = ds.ROOT
PACKAGES = os.path.join(ROOT, "packages")
SECTOR = 512
AT = 16 * SECTOR
STAGE = 40960
PLAIN = "root=/dev/mmcblk0p2 rootwait ro init=/init\n"
NEW, OLD, REST = (random.Random(name).randbytes(size) for name, size in
                  (("new", STAGE), ("old", STAGE), ("rest", 20 * SECTOR)))


def record(good=2, trial=0, tries=0, last=0) -> bytes:
    """One copy of the boot control record (packages/ppbootctl/ppbc.h)."""
    head = struct.pack("<IBBBBB", 0x43425050, 1, good, trial, tries, last) + b"\0\0\0" + struct.pack("<I", 1)
    return (head + struct.pack("<I", zlib.crc32(head))).ljust(SECTOR, b"\0")


@unittest.skipUnless(shutil.which("cc"), "no C compiler")
class LoaderUpgrade(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="pp-loader-upgrade-")
        for name, extra in (("ppbootctl", []), ("pploader", ["-DPPLOADER_TEST"])):
            subprocess.run(["cc", "-std=gnu11", "-O2", "-I", os.path.join(PACKAGES, "ppupdate")] + extra
                           + ["-o", os.path.join(cls.tmp, name), os.path.join(PACKAGES, name, f"{name}.c")], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def fixture(self, shell=ds.DASH, cmdline=PLAIN, bootctl=b"", loader=OLD + REST):
        fx = ds.Fixture(shell)
        self.addCleanup(fx.cleanup)
        fx.prepare_run_dir()
        fx.write("proc/cmdline", cmdline)
        fx.write("run/paperplane/sdtune.done", "")
        self.logs = ds.games_mounted(fx)
        for folder in ("usr/sbin", "usr/share/paperplane/loader"):
            os.makedirs(os.path.join(fx.root, folder))
        shutil.copy(os.path.join(self.tmp, "ppbootctl"), os.path.join(fx.root, "usr/sbin/ppbootctl"))
        self.pploader(fx, f'exec "{self.tmp}/pploader" "$@"')
        with open(os.path.join(fx.root, "usr/share/paperplane/loader/first-stage.bin"), "wb") as fh:
            fh.write(NEW)
        sha = lambda data: hashlib.sha256(data).hexdigest()
        fx.write("usr/share/paperplane/loader/upgrade.conf",
                 f"bytes={len(NEW + REST)}\nto={sha(NEW + REST)}\nfrom={sha(OLD + REST)}\n")
        self.before = bytearray(random.Random("card").randbytes(AT + len(loader) + 8 * SECTOR))
        self.before[8 * SECTOR:10 * SECTOR] = bootctl.ljust(2 * SECTOR, b"\0")
        self.before[AT:AT + len(loader)] = loader
        with open(os.path.join(fx.root, "dev/mmcblk0"), "wb") as fh:
            fh.write(self.before)
        return fx

    def pploader(self, fx, body):
        fx.write_exec(os.path.join(fx.root, "usr/sbin/pploader"),
                      f'#!{ds.DASH}\necho "pploader $*" >>"$PAPERPLANE_TEST_LOG"\n{body}\n')

    def shutdown(self, fx, action="poweroff", **env):
        env.setdefault("PAPERPLANE_SHUTDOWN_WATCHDOG", "60")
        r = fx.call([os.path.join(fx.lib, "shutdown.sh"), action], env=fx.env(**env), stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"busybox {action} -f", fx.commands())

    def card(self, fx) -> bytes:
        with open(os.path.join(fx.root, "dev/mmcblk0"), "rb") as fh:
            return fh.read()

    def upgraded(self) -> bytes:
        return bytes(self.before[:AT]) + NEW + bytes(self.before[AT + STAGE:])

    def result(self, fx) -> str:
        return fx.read("run/paperplane/loader_upgrade") if fx.exists("run/paperplane/loader_upgrade") else ""

    def ran(self, fx) -> bool:
        return any(c.startswith("pploader ") for c in fx.commands())

    def record_text(self) -> str:
        path = os.path.join(self.logs, "system-00001.txt")
        return ds.read_text(path) if os.path.exists(path) else ""

    def test_a_power_off_and_a_restart_upgrade_the_loader_and_record_it(self):
        for shell in ds.SHELLS:
            for action in ("poweroff", "reboot"):
                with self.subTest(shell=shell, action=action):
                    fx = self.fixture(shell)
                    fx.write("run/paperplane/loader", "loader=sha256:old\n")
                    self.shutdown(fx, action)
                    self.assertEqual(self.card(fx), self.upgraded())
                    self.assertEqual(self.result(fx), "result=upgraded attempts=1\n")
                    self.assertIn("pp_shutdown: loader upgrade: result=upgraded attempts=1\n", fx.read("dev/kmsg"))
                    text = self.record_text()
                    self.assertIn("record_why=failure (loader-upgrade)\n", text)
                    self.assertIn("\n== loader upgrade ==\nresult=upgraded attempts=1\n", text)
                    self.assertNotIn("loader=sha256:old", text)
                    self.assertNotIn("oader", fx.read("dev/tty1"))

    def test_after_games_is_unmounted_and_before_the_record(self):
        fx = self.fixture()
        self.shutdown(fx)
        commands = fx.commands()
        at = commands.index(f"pploader {fx.root}/usr/share/paperplane/loader {fx.root}/dev/mmcblk0")
        self.assertLess(commands.index(f"umount {fx.root}/mnt/games"), at)
        self.assertLess(at, commands.index("busybox sync"))
        self.assertLess(at, commands.index("busybox poweroff -f"))
        self.assertIn("record=system-00001", fx.read("dev/kmsg"))

    def test_a_current_loader_leaves_a_plain_power_off_as_it_was(self):
        fx = self.fixture(loader=NEW + REST)
        self.shutdown(fx)
        self.assertEqual(self.result(fx), "result=current\n")
        self.assertEqual(self.card(fx), self.before)
        self.assertNotIn("loader upgrade", fx.read("dev/kmsg"))
        self.assertFalse(fx.exists("run/paperplane/failure"))
        self.assertEqual(self.record_text(), "")

    def test_a_current_loader_is_in_a_test_boot_s_record(self):
        fx = self.fixture(cmdline=PLAIN.replace("\n", " pp_testlog=1\n"), loader=NEW + REST)
        self.shutdown(fx)
        self.assertIn("\n== loader upgrade ==\nresult=current\n", self.record_text())

    def test_nothing_without_the_upgrade_files(self):
        fx = self.fixture()
        shutil.rmtree(os.path.join(fx.root, "usr/share/paperplane/loader"))
        self.shutdown(fx)
        self.assertEqual((self.ran(fx), self.result(fx)), (False, ""))
        self.assertEqual(self.card(fx), self.before)

    def test_only_the_good_system_with_no_trial_pending(self):
        a, b = PLAIN, PLAIN.replace("p2", "p4")
        for cmdline, bootctl, runs in ((a, b"", True), (b, b"", False),
                                       (a, record(good=2, last=2), True), (b, record(good=4, last=1), True),
                                       (b, record(good=2), False), (a, record(good=4), False),
                                       (a, record(good=2, trial=4, tries=1), False),
                                       (b, record(good=2, trial=4), False), (a, record(good=2, trial=4), False),
                                       ("rootwait ro\n", b"", False)):
            with self.subTest(cmdline=cmdline, bootctl=bootctl[:9].hex()):
                fx = self.fixture(cmdline=cmdline, bootctl=bootctl)
                self.shutdown(fx)
                self.assertEqual(self.ran(fx), runs)
                self.assertEqual(self.card(fx), self.upgraded() if runs else self.before)
                if not runs:
                    self.assertEqual(self.result(fx), "result=skipped: system not confirmed\n")
                    self.assertFalse(fx.exists("run/paperplane/failure"))
        fx = self.fixture()
        os.unlink(os.path.join(fx.root, "usr/sbin/ppbootctl"))
        self.shutdown(fx)
        self.assertFalse(self.ran(fx), "no record to ask")

    def test_only_with_10_percent_or_a_charger(self):
        battery, charger = "sys/class/power_supply/battery/", "sys/class/power_supply/rk817-charger/"
        for capacity, status, online, runs in (("10", "Discharging", "0", True), ("9", "Discharging", "0", False),
                                               ("5", "Discharging", "1", True), ("5", "Charging", "0", True),
                                               ("5", "Full", "0", True), ("5", "Not charging", "0", True),
                                               ("5", "Unknown", "0", False), ("", "Discharging", "0", False)):
            with self.subTest(capacity=capacity, status=status, online=online):
                fx = self.fixture()
                fx.write(battery + "capacity", capacity + "\n")
                fx.write(battery + "status", status + "\n")
                fx.write(charger + "online", online + "\n")
                self.shutdown(fx)
                self.assertEqual(self.ran(fx), runs)
                self.assertEqual(self.card(fx), self.upgraded() if runs else self.before)
                if not runs:
                    self.assertEqual(self.result(fx), "result=skipped: battery\n")
        # Skipped once, it is done at the next power-off that can.
        fx.write(charger + "online", "1\n")
        self.shutdown(fx)
        self.assertEqual(self.card(fx), self.upgraded())

    def test_a_failed_write_and_an_unknown_loader_still_power_off(self):
        fx = self.fixture()
        self.shutdown(fx, PPLOADER_TEST_WRITES="fff")
        self.assertEqual(self.result(fx), "result=failed attempts=3: Input/output error\n")
        self.assertIn("\n== loader upgrade ==\nresult=failed attempts=3: Input/output error\n", self.record_text())
        fx = self.fixture(loader=NEW[::-1] + REST)
        self.shutdown(fx)
        self.assertIn("pp_shutdown: loader upgrade: result=unknown sha256=", fx.read("dev/kmsg"))
        self.assertEqual(self.card(fx), self.before)
        self.assertEqual(self.record_text(), "", "nothing was written: no record")

    def test_a_program_that_never_ends_does_not_hold_the_power_off(self):
        fx = self.fixture()
        os.mkfifo(os.path.join(fx.root, "never"))
        self.pploader(fx, 'read -r _ <"$PAPERPLANE_ROOT/never"')
        self.shutdown(fx, PAPERPLANE_LOADER_STEPS="2")
        self.assertEqual(self.result(fx), "result=timeout\n")
        self.assertIn("pp_shutdown: loader upgrade: result=timeout\n", fx.read("dev/kmsg"))
        self.assertIn("\n== loader upgrade ==\nresult=timeout\n", self.record_text())

    def test_not_started_too_close_to_the_watchdog(self):
        """The fixture's uptime stands still, so a watchdog of 4 s leaves no time before GAMES_BY_MS."""
        fx = self.fixture()
        self.shutdown(fx, PAPERPLANE_SHUTDOWN_WATCHDOG="4")
        self.assertEqual((self.ran(fx), self.result(fx)), (False, "result=skipped: no time left\n"))
        self.assertEqual(self.card(fx), self.before)


if __name__ == "__main__":
    unittest.main()
