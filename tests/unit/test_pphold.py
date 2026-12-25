#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Host tests for pphold (packages/pphold/pphold.c), the power chip's power-on hold.

Run with: python3 -I tests/unit/test_pphold.py

Builds pphold with -DPPHOLD_TEST and the host's C compiler: sysfs and /dev under a scratch PPHOLD_ROOT, the i2c bus a
file whose byte 0x26 is the register. Checks that the chip is found by name on any bus and refused otherwise, that only
bits 1:0 change, that a value already in place is not written, the read-back and the read-only form. Skipped without a
C compiler.

Host only, standard library only. Writes only its scratch folder (removed afterwards); no bytecode.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(ROOT, "packages", "pphold", "pphold.c")
REG = 0x26


@unittest.skipUnless(shutil.which("cc"), "no C compiler")
class PowerHold(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="pp-pphold-")
        cls.tool = os.path.join(cls.tmp, "pphold")
        subprocess.run(["cc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-DPPHOLD_TEST", "-o", cls.tool, SRC],
                       check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.root = os.path.join(self.tmp, self._testMethodName)
        os.makedirs(os.path.join(self.root, "sys/bus/i2c/devices"))
        os.makedirs(os.path.join(self.root, "dev"))

    def chip(self, bus=0, addr="0034", compatible=b"x-powers,axp717\0", driver="axp20x-i2c", reg=0x16):
        """An i2c device in sysfs (compatible: the of_node file's bytes, None for no of_node; driver: None for none)
        and its bus with the register's value."""
        dev = os.path.join(self.root, "sys/bus/i2c/devices", f"{bus}-{addr}")
        os.makedirs(dev)
        if compatible is not None:
            os.makedirs(os.path.join(dev, "of_node"))
            with open(os.path.join(dev, "of_node/compatible"), "wb") as fh:
                fh.write(compatible)
        if driver is not None:
            os.symlink(f"../../../../bus/i2c/drivers/{driver}", os.path.join(dev, "driver"))
        bus_file = os.path.join(self.root, "dev", f"i2c-{bus}")
        if not os.path.exists(bus_file):
            with open(bus_file, "wb") as fh:
                fh.write(bytes(REG) + bytes([reg]) + bytes(16))
        return bus_file

    def reg(self, bus_file):
        with open(bus_file, "rb") as fh:
            fh.seek(REG)
            return fh.read(1)[0]

    def run_tool(self, *args, stuck=False):
        env = {"PPHOLD_ROOT": self.root}
        if stuck:
            env["PPHOLD_TEST_STUCK"] = "1"
        return subprocess.run([self.tool, *args], env=env, capture_output=True, text=True)

    def test_reads_without_writing(self):
        bus = self.chip(reg=0x16)
        before = os.stat(bus).st_mtime_ns
        p = self.run_tool()
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "hold_ms=1000\n", ""))
        self.assertEqual(self.reg(bus), 0x16)
        self.assertEqual(os.stat(bus).st_mtime_ns, before)

    def test_sets_each_time_keeping_the_other_bits(self):
        bus = self.chip(reg=0x16)
        for ms, value in (("128", 0x14), ("512", 0x15), ("2000", 0x17), ("1000", 0x16)):
            p = self.run_tool(ms)
            self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""), ms)
            self.assertEqual(self.reg(bus), value, ms)
            self.assertEqual(self.run_tool().stdout, f"hold_ms={ms}\n")
        self.chip(bus=1, reg=0xff)
        os.remove(os.path.join(self.root, "sys/bus/i2c/devices/0-0034", "driver"))
        p = self.run_tool("128")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.reg(os.path.join(self.root, "dev/i2c-1")), 0xfc)

    def test_a_value_in_place_is_not_written(self):
        bus = self.chip(reg=0x14)
        # A write the chip would ignore fails only when a write is made.
        p = self.run_tool("128", stuck=True)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(self.reg(bus), 0x14)

    def test_a_write_that_does_not_read_back_fails(self):
        bus = self.chip(reg=0x16)
        p = self.run_tool("128", stuck=True)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(p.stderr, "pphold: read back 0x16, expected 0x14\n")
        self.assertEqual(self.reg(bus), 0x16)

    def test_found_by_name_on_any_bus(self):
        self.chip(bus=0, addr="0036", reg=0x16)  # another address
        self.chip(bus=2, compatible=b"x-powers,axp803\0", reg=0x16)  # another chip
        bus = self.chip(bus=5, compatible=b"x-powers,axp717\0x-powers,axp20x\0", reg=0x16)
        p = self.run_tool("512")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.reg(bus), 0x15)
        self.assertEqual(self.reg(os.path.join(self.root, "dev/i2c-0")), 0x16)
        self.assertEqual(self.reg(os.path.join(self.root, "dev/i2c-2")), 0x16)

    def test_refusals(self):
        cases = {
            "no device": {},
            "not an axp717": {"compatible": b"x-powers,axp803\0"},
            "no of_node": {"compatible": None},
            "no driver": {"driver": None},
            "another driver": {"driver": "axp20x-rsb"},
        }
        for name, kw in cases.items():
            with self.subTest(name):
                shutil.rmtree(self.root)
                os.makedirs(os.path.join(self.root, "sys/bus/i2c/devices"))
                os.makedirs(os.path.join(self.root, "dev"))
                bus = self.chip(**kw) if kw else None
                p = self.run_tool("128")
                self.assertEqual(p.returncode, 1)
                self.assertEqual(p.stderr, "pphold: no single x-powers,axp717 at 0x34 bound to axp20x-i2c\n")
                if bus:
                    self.assertEqual(self.reg(bus), 0x16)

    def test_two_chips_are_refused(self):
        first, second = self.chip(bus=0), self.chip(bus=3)
        p = self.run_tool("128")
        self.assertEqual(p.returncode, 1)
        self.assertEqual((self.reg(first), self.reg(second)), (0x16, 0x16))

    def test_no_bus_node(self):
        os.remove(self.chip(bus=4))
        p = self.run_tool("128")
        self.assertEqual(p.returncode, 1)
        self.assertRegex(p.stderr, r"^pphold: .*/dev/i2c-4: No such file or directory\n$")

    def test_usage(self):
        self.chip()
        for args in (("100",), ("128", "512"), ("0128",), ("",)):
            p = self.run_tool(*args)
            self.assertEqual(p.returncode, 2, args)
            self.assertEqual(p.stderr, "usage: pphold [128|512|1000|2000]\n")


if __name__ == "__main__":
    unittest.main()
