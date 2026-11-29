from contextlib import closing
import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.maintenance import ScopeMaintenance
from seraph_platform.frozen_export import DB,MANIFEST,file_sha,verify
from seraph_platform.frozen_restore import FrozenRestore,RECEIPT,PENDING
import test_frozen_export as fixtures


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.FrozenExportTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.f.create();self.source=self.f.folder;self.target=Path(self.f.f.temp.name)/'restored'
        self.restore=FrozenRestore()
    def run_restore(self,**changes):
        args=dict(bundle=self.source,output_dir=self.target,restore_id='restore-fixture',confirm_restore=True)
        args.update(changes);return self.restore.restore(**args)
    def code(self,code,callback):
        with self.assertRaises(PlatformError) as exc:callback()
        self.assertEqual(exc.exception.code,code)

    def test_explicit_authorization_required(self):
        self.code('RESTORE_CONFIRMATION_REQUIRED',lambda:self.run_restore(confirm_restore=False))
        self.code('RESTORE_CONFIRMATION_REQUIRED',lambda:self.run_restore(confirm_restore=1))
        self.assertFalse(self.target.exists())

    def test_restore_preserves_ids_grants_and_frozen_state_without_activation(self):
        source_sha=file_sha(self.source/DB);first=self.run_restore()
        self.assertTrue(first['restored']);self.assertFalse(first['service_activation_performed'])
        self.assertFalse(first['ready_for_cutover']);self.assertTrue(self.run_restore()['reused'])
        self.assertEqual((self.target/DB).stat().st_mode&0o777,0o600)
        store=PlatformStore(self.target/DB)
        try:
            self.assertEqual(store.get_source(self.f.f.agent,self.f.f.scope,self.f.source['source_id'],1)['content'],'Example source')
            self.assertTrue(ScopeMaintenance(store).get(self.f.f.agent,self.f.f.scope)['frozen'])
            self.code('SCOPE_FROZEN',lambda:store.record_source(self.f.session,self.f.f.scope,system='fixture',external_id='bad',content='No',operation_id='bad'))
        finally:store.close()
        self.assertEqual(file_sha(self.source/DB),source_sha);self.assertTrue(verify(self.source)['sealed'])

    def test_changed_target_and_live_wal_are_never_overwritten(self):
        self.run_restore();store=PlatformStore(self.target/DB)
        try:
            ScopeMaintenance(store).configure(self.f.session,self.f.f.scope,frozen=False,expected_revision=1,reason='Explicit simulated cutover',operation_id='resume')
            added=store.record_source(self.f.session,self.f.f.scope,system='fixture',external_id='new-write',content='Post-cutover data',operation_id='new-write')
            self.code('RESTORE_TARGET_ACTIVE',self.run_restore)
            self.assertEqual(store.get_source(self.f.session,self.f.f.scope,added['source_id'],1)['content'],'Post-cutover data')
        finally:store.close()
        self.code('RESTORE_TARGET_CHANGED',self.run_restore)
        reopened=PlatformStore(self.target/DB)
        try:self.assertEqual(reopened.get_source(self.f.session,self.f.f.scope,added['source_id'],1)['content'],'Post-cutover data')
        finally:reopened.close()

    def test_existing_unrelated_files_and_changed_request_are_preserved(self):
        self.target.mkdir(mode=0o700);keep=self.target/'user-file';keep.write_text('Retain')
        self.code('RESTORE_INCOMPLETE',self.run_restore);self.assertEqual(keep.read_text(),'Retain')
        keep.unlink();self.target.rmdir();self.run_restore()
        self.code('RESTORE_RECEIPT_MISMATCH',lambda:self.run_restore(restore_id='different-request'))

    def test_interrupted_restore_remains_incomplete_without_blind_retry(self):
        original=self.restore._copy
        def interrupt(*args):original(*args);raise RuntimeError('Synthetic restore interruption')
        with patch.object(self.restore,'_copy',side_effect=interrupt):
            with self.assertRaises(RuntimeError):self.run_restore()
        self.assertTrue((self.target/DB).exists());self.assertFalse((self.target/RECEIPT).exists())
        self.code('RESTORE_INCOMPLETE',self.run_restore)

    def test_tampered_source_fails_before_destination_creation(self):
        database=self.source/DB;database.chmod(0o600)
        with closing(sqlite3.connect(database)) as connection:
            connection.execute("UPDATE principals SET name='Tampered source'");connection.commit()
        self.code('EXPORT_DATABASE_CHANGED',self.run_restore);self.assertFalse(self.target.exists())

    def test_source_changes_during_copy_cannot_publish_success(self):
        original=self.restore._copy
        def change(*args):
            original(*args);database=self.source/DB;database.chmod(0o600)
            with closing(sqlite3.connect(database)) as connection:
                connection.execute("UPDATE principals SET name='Changed during copy'");connection.commit()
        with patch.object(self.restore,'_copy',side_effect=change):self.code('EXPORT_DATABASE_CHANGED',self.run_restore)
        self.assertFalse((self.target/RECEIPT).exists())

    def test_pending_publication_is_recovered_only_when_it_is_the_same_receipt_inode(self):
        self.run_restore();(self.target/PENDING).hardlink_to(self.target/RECEIPT)
        self.assertTrue(self.run_restore()['reused']);self.assertFalse((self.target/PENDING).exists())

    def test_cli_requires_confirmation_and_preserves_frozen_identity(self):
        import subprocess,sys
        args=[sys.executable,'-m','seraph_platform','export-restore','--bundle',str(self.source),
            '--output-dir',str(self.target),'--restore-id','cli-restore']
        denied=subprocess.run(args,capture_output=True,text=True)
        self.assertEqual(denied.returncode,2);self.assertEqual(json.loads(denied.stderr)['code'],'RESTORE_CONFIRMATION_REQUIRED')
        created=subprocess.run(args+['--confirm-restore'],capture_output=True,text=True)
        self.assertEqual(created.returncode,0,created.stderr);self.assertTrue(json.loads(created.stdout)['frozen_at_restore'])
        replay=subprocess.run(args+['--confirm-restore'],capture_output=True,text=True)
        self.assertEqual(replay.returncode,0,replay.stderr);self.assertTrue(json.loads(replay.stdout)['reused'])

    def test_schema_mismatch_is_not_migrated_implicitly(self):
        with patch.object(PlatformStore,'SCHEMA_VERSION','unsupported'):
            self.code('RESTORE_SCHEMA_UNSUPPORTED',self.run_restore)
        self.assertFalse(self.target.exists())

    def test_target_change_before_publication_is_retained_without_success_receipt(self):
        original=self.restore._copy
        def change(source,target):
            original(source,target)
            with closing(sqlite3.connect(target)) as connection:
                connection.execute("UPDATE principals SET name='Concurrent administration'");connection.commit()
        with patch.object(self.restore,'_copy',side_effect=change):self.code('RESTORE_TARGET_CHANGED',self.run_restore)
        self.assertFalse((self.target/RECEIPT).exists())
        self.code('RESTORE_INCOMPLETE',self.run_restore)

    def test_duplicate_receipt_fields_are_not_accepted(self):
        self.run_restore();path=self.target/RECEIPT;raw=path.read_text()
        path.chmod(0o600);path.write_text(raw[:-1]+',"restore_id":"restore-fixture"}')
        self.code('RESTORE_INCOMPLETE',self.run_restore)
