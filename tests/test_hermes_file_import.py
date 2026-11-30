"""L1 import completeness, atomicity, identity binding and unchanged Agent files."""
import contextlib
import io
import json
import hashlib
from pathlib import Path
import tempfile
import sqlite3
import unittest
from unittest.mock import patch

from seraph_platform import PlatformStore, PlatformError, Session
from seraph_platform.cache import MemoryCache
from seraph_platform.cli import main
from seraph_platform.hermes_file_import import HermesFileImport, read_files


class FileImportTests(unittest.TestCase):
    def setUp(self):
        scratch=Path(__file__).resolve().parents[1]/'artifacts/hermes-file-import-tests'
        scratch.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=scratch);self.addCleanup(self.temp.cleanup)
        self.directory=Path(self.temp.name).resolve();self.memories=self.directory/'memories'
        self.memories.mkdir(mode=0o700)
        self.contents={'memory':'完整工作记忆\r\n' + 'detail '*1500,'user':'# User\nA preference.\n'}
        for target,name in [('memory','MEMORY.md'),('user','USER.md')]:
            p=self.memories/name;p.write_bytes(self.contents[target].encode());p.chmod(0o600)
        self.store=PlatformStore(self.directory/'db');self.addCleanup(self.store.close)
        self.owner=Session(self.store.bootstrap('Fixture','Owner')['principal_id'])
        self.scope=self.store.create_scope(self.owner,'Memory')
        self.importer=HermesFileImport(self.store)
        self.values=dict(instance='soul-default',contents=self.contents)

    def preview(self,**values):
        return self.importer.preview(self.owner,self.scope,**{**self.values,**values})

    def apply(self,plan,**values):
        return self.importer.apply(self.owner,self.scope,expected_plan_digest=plan['plan_digest'],
            operation_id='l1-import',**{**self.values,**values})

    def test_full_originals_atomic_import_replay_and_reopen(self):
        self.assertEqual(read_files(self.memories),self.contents)
        before=self.store.db.total_changes;plan=self.preview()
        self.assertEqual(self.store.db.total_changes,before)
        self.assertNotIn('A preference.',json.dumps(plan))
        result=self.apply(plan);changes=self.store.db.total_changes
        self.assertEqual(self.apply(plan),result);self.assertEqual(changes,self.store.db.total_changes)
        other=PlatformStore(self.store.path)
        try:
            for target,binding in result['file_bindings'].items():
                row=MemoryCache(other).get(self.owner,self.scope,binding['cache_id'])
                self.assertEqual(row['content'],self.contents[target]);self.assertFalse(row['auto_compress'])
                self.assertGreaterEqual(row['capacity_chars'],len(row['content']))
            self.assertEqual(other.db.execute('SELECT count(*) FROM l1_archives').fetchone()[0],2)
            self.assertEqual(other.db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
        finally:other.close()
        self.assertEqual(read_files(self.memories),self.contents)
        with self.assertRaises(PlatformError):self.apply(plan,contents={**self.contents,'user':'Different input'})

    def test_second_file_failure_rolls_back_first_file_and_receipts(self):
        plan=self.preview();original=self.importer.cache.create;calls=[]
        def create(*args,**kwargs):
            calls.append(kwargs['name'])
            if len(calls)==2:raise RuntimeError('Synthetic second-file failure')
            return original(*args,**kwargs)
        with patch.object(self.importer.cache,'create',side_effect=create):
            with self.assertRaises(RuntimeError):self.apply(plan)
        for table in ('memory_caches','cache_revisions','sources','l1_archives','operations'):
            self.assertEqual(self.store.db.execute('SELECT count(*) FROM '+table).fetchone()[0],0,table)
        self.apply(plan)

    def test_name_collision_needs_explicit_identity_and_revision_change_is_stale(self):
        original=self.preview();result=self.apply(original)
        with self.assertRaises(PlatformError) as error:self.preview()
        self.assertEqual(error.exception.code,'CACHE_ADOPTION_REQUIRED')
        bindings={key:row['cache_id'] for key,row in result['file_bindings'].items()}
        plan=self.preview(bindings=bindings)
        self.assertTrue(all(row['action']=='reuse' for row in plan['files'].values()))
        cache=MemoryCache(self.store);key=bindings['user'];row=cache.get(self.owner,self.scope,key)
        cache.configure(self.owner,self.scope,key,capacity_chars=9000,auto_compress=False,compress_at=.8,
            compression_mode='abstractive',expected_revision=row['revision'],reason='Synthetic change',operation_id='policy')
        with self.assertRaises(PlatformError) as error:
            self.importer.apply(self.owner,self.scope,**self.values,bindings=bindings,
                expected_plan_digest=plan['plan_digest'],operation_id='reuse')
        self.assertEqual(error.exception.code,'FILE_IMPORT_STALE')
        # Replaying a committed import returns a receipt, never rolls a later revision back.
        self.assertEqual(self.apply(original),result)
        self.assertEqual(cache.get(self.owner,self.scope,key)['revision'],2)

    def test_conflict_credential_and_scope_denial_do_not_write(self):
        for bad in ({'memory':'Only one file'}, {**self.contents,'user':'token: synthetic-sensitive-value'}):
            with self.assertRaises(PlatformError):self.preview(contents=bad)
        stranger=Session(self.store.provision_principal(self.owner,'No access'))
        with self.assertRaises(PlatformError):self.importer.preview(stranger,self.scope,**self.values)
        plan=self.preview();result=self.apply(plan)
        bindings={key:row['cache_id'] for key,row in result['file_bindings'].items()}
        with self.assertRaises(PlatformError) as error:self.preview(bindings=bindings,contents={**self.contents,'user':'Changed'})
        self.assertEqual(error.exception.code,'FILE_CONFLICT')

    def test_reader_rejects_links_public_parents_invalid_utf8_and_preserves_bytes(self):
        file=self.memories/'USER.md';file.unlink();file.symlink_to(self.memories/'MEMORY.md')
        with self.assertRaises(OSError):read_files(self.memories)
        file.unlink();file.write_bytes(b'\xff');file.chmod(0o600)
        with self.assertRaises(PlatformError):read_files(self.memories)
        self.memories.chmod(0o755)
        with self.assertRaises(PlatformError):read_files(self.memories)

    def test_cli_preview_and_apply_emit_metadata_without_original_text(self):
        arguments=['--database',str(self.store.path),'--principal',self.owner.principal_id,
            '--scope',self.scope,'--instance','soul-default','--memories-dir',str(self.memories)]
        out=io.StringIO()
        with contextlib.redirect_stdout(out):self.assertEqual(main(['hermes-files-plan',*arguments]),0)
        plan=json.loads(out.getvalue());self.assertNotIn('A preference.',out.getvalue())
        out=io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(['hermes-files-import',*arguments,'--expected-plan-digest',plan['plan_digest'],
                '--operation-id','cli-import']),0)
        self.assertNotIn('A preference.',out.getvalue());self.assertEqual(read_files(self.memories),self.contents)

    def test_cli_never_initializes_missing_target_or_upgrades_old_target(self):
        missing=self.directory/'missing.db'
        arguments=['--principal',self.owner.principal_id,'--scope',self.scope,
            '--instance','soul-default','--memories-dir',str(self.memories)]
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(['hermes-files-plan','--database',str(missing),*arguments]),2)
        self.assertFalse(missing.exists())
        old=self.directory/'old.db'
        connection=sqlite3.connect(old)
        try:
            connection.execute('CREATE TABLE platform_meta(key TEXT,value TEXT)')
            connection.execute("INSERT INTO platform_meta VALUES ('schema_version','1')");connection.commit()
        finally:connection.close()
        before=hashlib.sha256(old.read_bytes()).digest()
        errors=io.StringIO()
        with contextlib.redirect_stderr(errors):
            self.assertEqual(main(['hermes-files-plan','--database',str(old),*arguments]),2)
        self.assertEqual(json.loads(errors.getvalue())['code'],'SCHEMA_VERSION')
        self.assertEqual(hashlib.sha256(old.read_bytes()).digest(),before)
