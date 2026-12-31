"""Host-side test harness: the script executes only against temporary text fixtures and mocked commands."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).with_name('bootstrap.sh').read_text()
PUB = 'a' * 64
OLD = 'b' * 64 + ' stock\n'

class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        r = self.root
        for folder in ('etc', 'proc', 'sys/class/block/mmcblk0p2', 'sys/class/block/mmcblk0p4', 'dev', 'usr/sbin', 'bin', 'tmp', 'mnt/games/Update'):
            (r / folder).mkdir(parents=True, exist_ok=True)
        self.mounts = r/'proc/mounts'
        self.mounts.write_text('/dev/root / ext4 ro,relatime 0 0\n')
        (r/'proc/cmdline').write_text('root=/dev/mmcblk0p2 ro\n')
        for p in (2,4):
            (r/f'sys/class/block/mmcblk0p{p}/size').write_text('2097152\n')
        for d in ('mmcblk0','mmcblk0p2','mmcblk0p4'):
            (r/'dev'/d).touch()
        (r/'etc/paperplane-release').write_text('VERSION=0.2.0\nSEQUENCE=2000\nDEVICE=rg28xx\nCHIP=h700\nLAYOUT=1\nLOADER=ppslot\nUPDATE_STABLE=https://github.com/PaperPlaneOS/paperplane/releases/latest/download/paperplane.index\nUPDATE_FILES=https://github.com/PaperPlaneOS/paperplane/releases/download/\n')
        self.keys = r/'etc/paperplane-update-keys'
        self.keys.write_text(OLD)
        self.backup = r/'etc/paperplane-update-keys.fork-original'
        self.pub = r/'tmp/fork.pub'; self.pub.write_text(PUB+'\n')
        self.update = r/'mnt/games/Update/paperplane-rg28xx-0.2.1.update'; self.update.touch()
        self.record = r/'record'; self.record.write_text('valid=1 copy=8 good=2 trial=0 tries=0 last=none seq=1\n')
        self.result = r/'result'; self.result.write_text(f'found 0.2.1 {self.update}\n')
        self.mock('bin/id', 'echo 0')
        self.mock('bin/sync', ':')
        self.mock('bin/mount', f'''case "$2" in remount,rw) printf '/dev/root / ext4 rw,relatime 0 0\\n' > '{self.mounts}' ;; remount,ro) printf '/dev/root / ext4 ro,relatime 0 0\\n' > '{self.mounts}' ;; *) exit 1 ;; esac''')
        self.mock('usr/sbin/ppbootctl', f"cat '{self.record}'")
        self.mock('usr/sbin/ppupdate', f"cat '{self.result}'; grep -q '^found ' '{self.result}'")
        # Substitute only I/O paths and block-device predicates, not the migration logic.
        text = SCRIPT.replace('PATH=/usr/sbin:/usr/bin:/sbin:/bin', f'PATH={r}/bin:/usr/bin:/bin')
        for path in ('/etc/', '/proc/', '/sys/class/block/', '/usr/sbin/pp', '/mnt/games', '/tmp/pp-fork-key.'):
            text = text.replace(path, str(r)+path)
        text = text.replace('[ -b "$disk" ] && [ -b "${disk}p2" ] && [ -b "${disk}p4" ]', f'[ -f "{r}$disk" ] && [ -f "{r}${{disk}}p2" ] && [ -f "{r}${{disk}}p4" ]')
        self.script = r/'bootstrap.sh'; self.script.write_text(text)

    def mock(self, name, body):
        p = self.root/name; p.write_text('#!/bin/sh\n'+body+'\n'); p.chmod(0o755)

    def run_script(self,*args,ok=True):
        p = subprocess.run(['sh',str(self.script),*map(str,args)], text=True, capture_output=True)
        self.assertEqual(p.returncode == 0, ok, p.stdout+p.stderr)
        self.assertIn(' ro,', self.mounts.read_text())
        return p.stdout+p.stderr

    def test_probe_is_read_only(self):
        self.assertIn('OK device=rg28xx', self.run_script('--probe'))
        self.assertEqual(self.keys.read_text(), OLD); self.assertFalse(self.backup.exists())

    def test_rg_sp_030_slot4_probe(self):
        release = self.root/'etc/paperplane-release'
        release.write_text(release.read_text().replace('0.2.0', '0.3.0').replace('SEQUENCE=2000', 'SEQUENCE=3000').replace('DEVICE=rg28xx', 'DEVICE=rg-sp'))
        (self.root/'proc/cmdline').write_text('root=/dev/mmcblk0p4 ro\n')
        self.record.write_text('valid=1 copy=8 good=4 trial=0 tries=0 last=passed seq=3\n')
        self.assertIn('OK device=rg-sp version=0.3.0 active=4', self.run_script('--probe'))
        self.assertEqual(self.keys.read_text(), OLD)
        self.assertFalse(self.backup.exists())

    def test_stage_and_restore(self):
        self.assertIn('STAGED:', self.run_script('--stage', self.pub, self.update))
        self.assertEqual(self.keys.read_text(), PUB+' haaomas-fork\n')
        self.assertEqual(self.backup.read_text(), OLD)
        self.run_script('--restore'); self.assertEqual(self.keys.read_text(), OLD)

    def test_invalid_signature_restores(self):
        self.result.write_text('invalid\n')
        self.run_script('--stage', self.pub, self.update, ok=False)
        self.assertEqual(self.keys.read_text(), OLD)

    def test_wrong_candidate_restores(self):
        self.result.write_text('found 0.2.2 /wrong.update\n')
        self.run_script('--stage', self.pub, self.update, ok=False)
        self.assertEqual(self.keys.read_text(), OLD)

    def test_pending_trial_refused(self):
        self.record.write_text('valid=1 good=2 trial=4 tries=1\n')
        self.run_script('--stage', self.pub, self.update, ok=False)
        self.assertFalse(self.backup.exists()); self.assertEqual(self.keys.read_text(), OLD)

    def test_old_version_refused(self):
        self.update = self.update.with_name('paperplane-rg28xx-0.2.0.update'); self.update.touch()
        self.run_script('--stage', self.pub, self.update, ok=False)
        self.assertFalse(self.backup.exists())

    def test_missing_slot_refused(self):
        (self.root/'dev/mmcblk0p4').unlink()
        self.run_script('--probe',ok=False)
        self.assertFalse(self.backup.exists())

if __name__ == '__main__': unittest.main()
