"""Local-only I/O tests for generated cache commands; no server invocation."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('package_transfer',ROOT/'scripts/prepare_package_transfer.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class TransferTests(unittest.TestCase):
    def setUp(self):
        scratch=ROOT/'artifacts/transfer-tests';scratch.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=scratch);self.addCleanup(self.temp.cleanup)
        self.cache=Path(self.temp.name)/'cache';self.cache.mkdir(mode=0o700)
        self.data=b'Synthetic transfer data.'*2000
        self.plan=module.prepare(self.data)
        self.directory=self.cache/'seraph-memory/packages'
        self.final=self.directory/module.NAME;self.partial=self.directory/(module.NAME+'.part')

    def execute(self,command,success=True):
        run=subprocess.run(['/bin/sh','-c',command],env=dict(os.environ,XDG_CACHE_HOME=str(self.cache)),
            capture_output=True,text=True,timeout=10)
        self.assertEqual(run.returncode==0,success)
        return json.loads(run.stdout) if success else None

    def test_probe_has_no_writes_and_replayed_chunk_and_finalize_are_idempotent(self):
        self.assertFalse(self.execute(self.plan['probe'])['exists']);self.assertFalse(self.directory.exists())
        for part in self.plan['chunks']:
            first=self.execute(part['command']);second=self.execute(part['command'])
            self.assertFalse(second['changed']);self.assertEqual(first['bytes'],second['bytes'])
        self.assertTrue(self.execute(self.plan['finalize'])['complete'])
        self.assertFalse(self.execute(self.plan['finalize'])['changed'])
        self.assertEqual(self.final.read_bytes(),self.data);self.assertFalse(self.partial.exists())

    def test_wrong_offset_or_wrong_prefix_never_overwrites_existing_data(self):
        self.execute(self.plan['chunks'][1]['command'],False);self.assertFalse(self.partial.exists())
        self.execute(self.plan['chunks'][0]['command'])
        with self.partial.open('r+b') as f:f.write(b'!')
        before=self.partial.read_bytes()
        self.execute(self.plan['chunks'][1]['command'],False)
        self.assertEqual(self.partial.read_bytes(),before)

    def test_partial_chunk_resume_and_lost_publication_reply_cleanup(self):
        self.execute(self.plan['chunks'][0]['command'])
        with self.partial.open('r+b') as f:f.truncate(100)
        self.execute(self.plan['chunks'][0]['command'])
        for part in self.plan['chunks'][1:]:self.execute(part['command'])
        os.link(self.partial,self.final)  # Simulate interruption after publish, before unlink.
        self.assertTrue(self.execute(self.plan['finalize'])['changed'])
        self.assertFalse(self.partial.exists());self.assertEqual(self.final.read_bytes(),self.data)

    def test_symlinks_and_conflicting_final_archive_are_preserved(self):
        self.execute(self.plan['chunks'][0]['command'])
        victim=Path(self.temp.name)/'victim';victim.write_bytes(b'preserve')
        self.partial.unlink();self.partial.symlink_to(victim)
        self.execute(self.plan['chunks'][0]['command'],False)
        self.assertEqual(victim.read_bytes(),b'preserve')
        self.partial.unlink();victim.write_bytes(self.data[:100]);os.link(victim,self.partial)
        self.execute(self.plan['chunks'][0]['command'],False)
        self.assertEqual(victim.read_bytes(),self.data[:100])
        self.partial.unlink();self.final.write_bytes(b'not the candidate')
        self.execute(self.plan['chunks'][0]['command'],False)
        self.assertEqual(self.final.read_bytes(),b'not the candidate')
