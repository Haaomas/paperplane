import importlib.util
import json
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('configure_release', Path(__file__).with_name('configure-release.py'))
config = importlib.util.module_from_spec(spec); spec.loader.exec_module(config)
class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.release = {'version':'0.2.0'}
        self.stock = config.make_update.public_key(bytes([1])*32).hex()
        self.fork = config.make_update.public_key(bytes([2])*32).hex()
        self.keys = {'keys':[{'name':'release-1','role':'release','public':self.stock}]}
    def test_isolated_channel(self):
        r,k=config.records(self.release,self.keys,'0.2.1',self.fork)
        self.assertIn('Haaomas/paperplane/',r['update_stable']); self.assertIn('Haaomas/paperplane/',r['update_beta'])
        self.assertEqual(len(k['keys']),1); self.assertEqual(k['keys'][0]['public'],self.fork)
        self.assertNotIn(self.stock,json.dumps(k))
    def test_no_downgrade(self):
        for v in ('0.2.0','0.1.9','0.0.5','0.2.01'):
            with self.assertRaises(ValueError): config.records(self.release,self.keys,v,self.fork)
    def test_no_upstream_key(self):
        with self.assertRaises(ValueError): config.records(self.release,self.keys,'0.2.1',self.stock)
    def test_no_key_rotation(self):
        r,k=config.records(self.release,self.keys,'0.2.1',self.fork)
        with self.assertRaises(ValueError): config.records(r,k,'0.2.2',self.stock)
    def test_invalid_key(self):
        with self.assertRaises(ValueError): config.records(self.release,self.keys,'0.2.1','not-a-key')
if __name__ == '__main__': unittest.main()
