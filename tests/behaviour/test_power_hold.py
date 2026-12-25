#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tap to power's boot step (system/lib/paperplane/powerhold.sh, which boot.sh's services timer runs at the settled
record on an image with pphold), on the host.

The script runs under the host's sh with a scratch PAPERPLANE_ROOT holding the device facts, /proc/mounts, the menu's
first-frame marker, GAMES's settings.txt and a pphold stand-in that logs its argument. The saved setting (On when not
saved) reaches pphold once per boot, only after the menu has drawn, only with GAMES mounted and only on a device whose
facts give the factory hold; a failing or missing pphold changes nothing else. The saved forms are read the same way by
the image's BusyBox in Docker, when it is there.

Run with: python3 -I tests/behaviour/test_power_hold.py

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
sys.path.insert(0, os.path.join(ROOT, "tools"))
import locks  # noqa: E402  (tools/locks.py: a pins file with its lock)
sys.path.insert(0, ROOT)  # image/
from image import common  # noqa: E402

LIB = os.path.join(ROOT, "system", "lib", "paperplane")
DOCKER_IMAGE = "debian:trixie-slim"
# settings.txt as written or hand-edited, and the hold pphold gets with a factory hold of 1000 ms.
SAVED = [
    ("tap_to_power=on\n", "128"),
    ("tap_to_power=off\n", "1000"),
    ("tap_to_power=  off \t\r\n", "1000"),
    ("tap_to_power=off", "1000"),  # no newline at the end
    ("tap_to_power=off\ntap_to_power=on\n", "128"),  # the last line wins
    ("tap_to_power=off\ntap_to_power=maybe\n", "1000"),  # a bad value changes nothing
    ("tap_to_power=offf\n", "128"),
    (" tap_to_power=off\n", "128"),  # not the key
    ("tap_to_power =off\n", "128"),
]


class PowerHoldStep(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="pp-powerhold-")
        self.addCleanup(shutil.rmtree, self.root, True)
        for d in ("proc", "run/paperplane", "usr/sbin", "etc", "mnt/games/PaperPlane"):
            os.makedirs(os.path.join(self.root, d))
        self.calls = os.path.join(self.root, "pphold.calls")
        self.pphold(0)
        self.facts("1000")
        self.mounted(True)
        self.drawn(True)

    def write(self, rel, text):
        with open(os.path.join(self.root, rel), "w") as fh:
            fh.write(text)

    def pphold(self, rc, message=""):
        """The stand-in: logs its argument, prints message on stderr, exits rc; rc None removes it."""
        path = os.path.join(self.root, "usr/sbin/pphold")
        if rc is None:
            os.remove(path)
            return
        self.write("usr/sbin/pphold", f'#!/bin/sh\nprintf "%s\\n" "$*" >>"{self.calls}"\n'
                                      + (f'echo "{message}" >&2\n' if message else "") + f"exit {rc}\n")
        os.chmod(path, 0o755)

    def facts(self, hold):
        self.write("etc/paperplane-device", f"PP_DEVICE='test'\nPP_CAP_STICKS='2'\nPP_POWER_ON_HOLD_MS='{hold}'\n")

    def mounted(self, yes):
        games = os.path.join(self.root, "mnt/games")
        line = f"/dev/mmcblk0p3 {games} vfat rw 0 0\n" if yes else ""
        self.write("proc/mounts", "/dev/root / ext4 ro 0 0\n" + line)

    def drawn(self, yes):
        marker = os.path.join(self.root, "run/paperplane/menu_first_draw")
        if yes:
            self.write("run/paperplane/menu_first_draw", "1.234\n")
        elif os.path.exists(marker):
            os.unlink(marker)

    def settings(self, text):
        self.write("mnt/games/PaperPlane/settings.txt", text)

    def step(self) -> str:
        """powerhold.sh; returns the status file ("" if not written)."""
        env = {"PATH": "/usr/bin:/bin", "PAPERPLANE_ROOT": self.root, "PAPERPLANE_LIB": LIB}
        p = subprocess.run(["sh", os.path.join(LIB, "powerhold.sh")], env=env, capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))
        status = os.path.join(self.root, "run/paperplane/power_hold")
        if not os.path.exists(status):
            return ""
        with open(status) as fh:
            return fh.read()

    def again(self):
        """The status file gone, as on the next boot."""
        status = os.path.join(self.root, "run/paperplane/power_hold")
        if os.path.exists(status):
            os.remove(status)

    def written(self) -> list:
        if not os.path.exists(self.calls):
            return []
        with open(self.calls) as fh:
            return fh.read().splitlines()

    def test_waits_for_the_first_frame_then_writes_once(self):
        self.settings("volume=10\ntap_to_power=off\n")
        self.drawn(False)
        self.assertEqual(self.step(), "")
        self.assertEqual(self.written(), [])
        self.drawn(True)
        self.assertEqual(self.step(), "ms 1000 exit 0\n")
        self.assertEqual(self.written(), ["1000"])
        # Once per boot.
        self.settings("tap_to_power=on\n")
        self.assertEqual(self.step(), "ms 1000 exit 0\n")
        self.assertEqual(self.written(), ["1000"])

    def test_on_when_not_saved(self):
        self.assertEqual(self.step(), "ms 128 exit 0\n")
        self.again()
        self.settings("volume=10\nresume_game=on\n")  # a file from before the setting
        self.assertEqual(self.step(), "ms 128 exit 0\n")
        self.assertEqual(self.written(), ["128", "128"])

    def test_the_saved_choice_as_the_menu_reads_it(self):
        for text, ms in SAVED:
            with self.subTest(text=text):
                self.again()
                self.settings(text)
                self.assertEqual(self.step(), f"ms {ms} exit 0\n")
                self.assertEqual(self.written()[-1], ms)

    def test_off_is_the_devices_factory_hold(self):
        self.facts("2000")
        self.settings("tap_to_power=off\n")
        self.assertEqual(self.step(), "ms 2000 exit 0\n")
        self.assertEqual(self.written(), ["2000"])

    def test_nothing_on_a_device_without_the_hold(self):
        self.facts("")
        self.assertEqual(self.step(), "")
        os.remove(os.path.join(self.root, "etc/paperplane-device"))
        self.assertEqual(self.step(), "")
        self.assertEqual(self.written(), [])

    def test_not_without_games(self):
        self.settings("tap_to_power=off\n")
        self.mounted(False)
        self.assertEqual(self.step(), "")
        self.assertEqual(self.written(), [])

    def test_a_failing_or_missing_writer_changes_nothing_else(self):
        self.pphold(1, "pphold: no single x-powers,axp717 at 0x34 bound to axp20x-i2c")
        self.assertEqual(self.step(), "pphold: no single x-powers,axp717 at 0x34 bound to axp20x-i2c\nms 128 exit 1\n")
        self.assertEqual(self.written(), ["128"])
        self.assertEqual(self.step(), "pphold: no single x-powers,axp717 at 0x34 bound to axp20x-i2c\nms 128 exit 1\n",
                         "not tried again in the same boot")
        self.again()
        self.pphold(None)
        self.assertRegex(self.step(), r"(?s)pphold.*\nms 128 exit 127\n$")
        self.assertEqual(sorted(os.listdir(os.path.join(self.root, "run/paperplane"))),
                         ["menu_first_draw", "power_hold"])


class BootTimer(unittest.TestCase):
    def test_the_settled_step_runs_it_only_with_pphold(self):
        """The services timer's line at the settled record (boot.sh): the script only on an image with pphold."""
        with open(os.path.join(LIB, "boot.sh")) as fh:
            lines = [line.strip() for line in fh if "powerhold.sh" in line]
        self.assertEqual(len(lines), 1)
        for has in (False, True):
            with tempfile.TemporaryDirectory() as root:
                lib = os.path.join(root, "lib")
                os.makedirs(os.path.join(root, "usr/sbin"))
                os.makedirs(lib)
                if has:
                    with open(os.path.join(root, "usr/sbin/pphold"), "w") as fh:
                        fh.write("#!/bin/sh\nexit 0\n")
                    os.chmod(os.path.join(root, "usr/sbin/pphold"), 0o755)
                with open(os.path.join(lib, "powerhold.sh"), "w") as fh:
                    fh.write(f'#!/bin/sh\n: >"{root}/ran"\n')
                os.chmod(os.path.join(lib, "powerhold.sh"), 0o755)
                subprocess.run(["sh", "-c", lines[0] + "; exit 0"],
                               env={"PATH": "/usr/bin:/bin", "PAPERPLANE_ROOT": root, "LIB": lib}, check=True)
                self.assertEqual(os.path.exists(os.path.join(root, "ran")), has)


# Each saved form into GAMES's settings.txt, then the script; prints the status file, one case a line.
BUSYBOX_CASES = r"""
set -u
R=/x/root
mkdir -p $R/proc $R/run/paperplane $R/usr/sbin $R/etc $R/mnt/games/PaperPlane
printf '/dev/mmcblk0p3 %s/mnt/games vfat rw 0 0\n' "$R" >$R/proc/mounts
printf "PP_POWER_ON_HOLD_MS='1000'\n" >$R/etc/paperplane-device
printf '#!/bin/sh\nexit 0\n' >$R/usr/sbin/pphold
chmod 755 $R/usr/sbin/pphold
: >$R/run/paperplane/menu_first_draw
export PAPERPLANE_ROOT=$R PAPERPLANE_LIB=/in
for c in /in/case.*; do
    cat "$c" >$R/mnt/games/PaperPlane/settings.txt
    rm -f $R/run/paperplane/power_hold
    /in/busybox sh /in/powerhold.sh
    cat $R/run/paperplane/power_hold
done
"""


class UnderTheImagesBusyBox(unittest.TestCase):
    def test_saved_forms(self):
        if not shutil.which("docker") or subprocess.run(
                ["docker", "image", "inspect", DOCKER_IMAGE], capture_output=True).returncode:
            self.skipTest(f"no docker or {DOCKER_IMAGE}")
        bb = locks.read(ROOT, "chips/h700/chip.json")["busybox"]
        try:
            data = common.extract_deb_member(common.busybox_deb(ROOT, bb), bb["deb_member"])
        except common.BuildError as exc:
            self.skipTest(f"no BusyBox package in the download cache: {exc}")
        with tempfile.TemporaryDirectory() as tmp:
            inp = os.path.join(tmp, "in")
            os.makedirs(inp)
            with open(os.path.join(inp, "busybox"), "wb") as fh:
                fh.write(data)
            os.chmod(os.path.join(inp, "busybox"), 0o755)
            for name in ("common.sh", "powerhold.sh"):
                shutil.copy(os.path.join(LIB, name), inp)
            for i, (text, _ms) in enumerate(SAVED):
                with open(os.path.join(inp, f"case.{i:02d}"), "w") as fh:
                    fh.write(text)
            r = subprocess.run(["docker", "run", "--rm", "--pull=never", "--platform", "linux/arm64",
                                "--network", "none", "--tmpfs", "/x:exec", "--name", f"pp-power-hold-{os.getpid()}",
                                "-v", f"{inp}:/in:ro",
                                DOCKER_IMAGE, "/in/busybox", "sh", "-c", BUSYBOX_CASES],
                               capture_output=True, text=True, timeout=300)  # hang guard: a stuck container
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout, "".join(f"ms {ms} exit 0\n" for _t, ms in SAVED))


if __name__ == "__main__":
    unittest.main()
