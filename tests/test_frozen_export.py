"""Private sealed snapshots, exact barriers, replay and retained failed output."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import Session
from seraph_platform.maintenance import ScopeMaintenance
from seraph_platform.frozen_export import FrozenExport,verify,file_sha,DB,MANIFEST,PENDING
import test_platform_core as fixtures


class FrozenExportTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.session=self.f.store,self.f.admin
        self.folder=Path(self.f.temp.name)/'sealed';self.export=FrozenExport(self.store)
        self.maintenance=ScopeMaintenance(self.store)
        self.source=self.f.source()
        self.expected={}
        for scope in (self.f.scope,self.f.private):
            self.maintenance.configure(self.session,scope,frozen=True,expected_revision=0,reason='Local export fixture',operation_id='freeze-'+scope)
            self.expected[scope]=1
    def create(self,**changes):
        args=dict(output_dir=self.folder,expected_maintenance_revisions=self.expected,export_id='migration-fixture')
        args.update(changes);return self.export.create(self.session,**args)
    def code(self,code,callback):
        with self.assertRaises(PlatformError) as exc:callback()
        self.assertEqual(exc.exception.code,code)

    def test_seal_is_standalone_complete_private_and_reusable_without_source_writes(self):
        before=self.f.counts();first=self.create()
        self.assertTrue(first['sealed']);self.assertFalse(first['reused']);self.assertFalse(first['ready_for_cutover'])
        self.assertTrue(first['requires_source_revalidation']);self.assertEqual(before,self.f.counts())
        self.assertEqual({path.name for path in self.folder.iterdir()},{DB,MANIFEST})
        self.assertEqual((self.folder/DB).stat().st_mode&0o777,0o400)
        self.assertEqual(self.folder.stat().st_mode&0o777,0o700)
        self.assertTrue(self.create()['reused'])
        self.assertEqual(verify(self.folder)['database_sha256'],first['database_sha256'])
        self.assertTrue(FrozenExport(self.store).plan(self.session)['all_active_scopes_frozen'])
        self.assertNotIn('Example source',(self.folder/MANIFEST).read_text())

    def test_all_scopes_and_exact_committed_epochs_are_required(self):
        self.code('EXPORT_SCOPE_COVERAGE',lambda:self.create(expected_maintenance_revisions={self.f.scope:1}))
        self.maintenance.configure(self.session,self.f.private,frozen=False,expected_revision=1,reason='Not frozen',operation_id='resume-private')
        self.code('SCOPE_FROZEN_REQUIRED',self.create)
        self.maintenance.configure(self.session,self.f.private,frozen=True,expected_revision=2,reason='New epoch',operation_id='refreeze-private')
        self.code('REVISION_CONFLICT',self.create)
        self.assertFalse(self.folder.exists())
        with self.store.transaction():self.code('EXPORT_TRANSACTION_ACTIVE',self.create)

    def test_old_snapshot_stays_valid_but_resume_invalidates_source_barrier(self):
        first=self.create()
        self.maintenance.configure(self.session,self.f.scope,frozen=False,expected_revision=1,reason='Resumed source',operation_id='resume')
        self.assertEqual(verify(self.folder)['database_sha256'],first['database_sha256'])
        self.code('SCOPE_FROZEN_REQUIRED',self.create)

    def test_other_admin_changes_during_freeze_do_not_reuse_stale_source_snapshot(self):
        first=self.create();self.store.provision_principal(self.session,'Later administrative change')
        self.code('EXPORT_SOURCE_CHANGED',self.create)
        self.assertEqual(verify(self.folder)['database_sha256'],first['database_sha256'])

    def test_different_export_identity_never_overwrites(self):
        self.create();before=file_sha(self.folder/MANIFEST)
        self.code('EXPORT_EXISTS_DIFFERENT',lambda:self.create(export_id='different-export'))
        self.assertEqual(file_sha(self.folder/MANIFEST),before)

    def test_unpublished_failure_is_retained_and_cannot_be_blindly_recreated(self):
        original=self.export._copy
        def interrupted(path):original(path);raise RuntimeError('Synthetic export interruption')
        with patch.object(self.export,'_copy',side_effect=interrupted):
            with self.assertRaises(RuntimeError):self.create()
        self.assertTrue((self.folder/DB).exists());self.assertFalse((self.folder/MANIFEST).exists())
        self.code('EXPORT_INCOMPLETE',self.create)
        self.assertTrue(self.maintenance.get(self.session,self.f.scope)['frozen'])

    def test_database_tampering_and_symlink_are_rejected(self):
        self.create();database=self.folder/DB;database.chmod(0o600)
        with closing(sqlite3.connect(database)) as db:
            db.execute("UPDATE principals SET name='Tampered'");db.commit()
        self.code('EXPORT_DATABASE_CHANGED',lambda:verify(self.folder))
        database.unlink();database.symlink_to(self.f.path)
        self.code('EXPORT_PRIVATE_PATH',lambda:verify(self.folder))

    def test_non_admin_cannot_export_or_plan(self):
        self.code('FORBIDDEN',lambda:FrozenExport(self.store).create(self.f.agent,output_dir=self.folder,expected_maintenance_revisions=self.expected,export_id='no'))
        self.code('FORBIDDEN',lambda:self.export.plan(self.f.agent))
        self.assertFalse(self.folder.exists())

    def test_source_epoch_change_during_copy_cannot_publish(self):
        original=self.export._copy
        def change(path):
            original(path)
            self.maintenance.configure(self.session,self.f.scope,frozen=False,expected_revision=1,reason='Simulated in-process change',operation_id='resume-during-copy')
        with patch.object(self.export,'_copy',side_effect=change):self.code('SCOPE_FROZEN_REQUIRED',self.create)
        self.assertFalse((self.folder/MANIFEST).exists())
        self.assertTrue(self.maintenance.get(self.session,self.f.scope)['frozen']) # Source transaction rolled back.

    def test_published_pending_hardlink_is_verified_without_mutation_and_finalized_on_retry(self):
        self.create();(self.folder/PENDING).hardlink_to(self.folder/MANIFEST)
        self.assertTrue(verify(self.folder)['pending_publication_cleanup'])
        self.assertTrue((self.folder/PENDING).exists())
        self.assertTrue(self.create()['reused']);self.assertFalse((self.folder/PENDING).exists())

    def test_multi_workspace_database_cannot_leak_other_workspace_content(self):
        self.store.db.execute("INSERT INTO workspaces VALUES ('foreign-workspace','Other owner')")
        self.code('EXPORT_WORKSPACE_COVERAGE',self.create)
        self.assertFalse(self.folder.exists())

    def test_manifest_workspace_and_pending_symlink_are_not_trusted(self):
        self.create();manifest=self.folder/MANIFEST
        original=manifest.read_bytes();data=json.loads(original);data['workspace_id']='incorrect'
        manifest.chmod(0o600);manifest.write_text(json.dumps(data))
        self.code('EXPORT_INTEGRITY',lambda:verify(self.folder))
        manifest.write_bytes(original)
        (self.folder/PENDING).symlink_to(self.folder/'nonexistent')
        self.code('EXPORT_PRIVATE_PATH',lambda:verify(self.folder))

    def test_concurrent_resume_waits_for_export_and_does_not_relabel_the_sealed_snapshot(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        from seraph_platform import PlatformStore
        other=PlatformStore(self.f.path,clock=self.store.clock);self.addCleanup(other.close)
        copied=threading.Event();release=threading.Event();resuming=threading.Event()
        original=self.export._copy
        def copy_and_wait(path):
            original(path);copied.set()
            if not release.wait(3):raise RuntimeError('Export fixture not released')
        def resume():
            resuming.set()
            return ScopeMaintenance(other).configure(self.session,self.f.scope,frozen=False,expected_revision=1,
                reason='Concurrent resume after export',operation_id='concurrent-resume')
        with patch.object(self.export,'_copy',side_effect=copy_and_wait),ThreadPoolExecutor(max_workers=2) as pool:
            exporting=pool.submit(self.create);self.assertTrue(copied.wait(2))
            resumed=pool.submit(resume);self.assertTrue(resuming.wait(2));release.set()
            result=exporting.result(timeout=5);self.assertFalse(resumed.result(timeout=5)['frozen'])
        self.assertTrue(result['sealed']);self.assertEqual(verify(self.folder)['maintenance_revisions'],self.expected)
        self.assertFalse(self.maintenance.get(self.session,self.f.scope)['frozen'])
        self.code('SCOPE_FROZEN_REQUIRED',self.create)

    def test_cli_creates_and_verifies_without_reopening_export_as_a_live_store(self):
        import subprocess,sys
        expected=Path(self.f.temp.name)/'expected.json';expected.write_text(json.dumps(self.expected))
        prefix=[sys.executable,'-m','seraph_platform']
        plan=subprocess.run(prefix+['export-plan','--database',str(self.f.path),'--principal',self.session.principal_id],capture_output=True,text=True)
        self.assertEqual(plan.returncode,0,plan.stderr);self.assertTrue(json.loads(plan.stdout)['all_active_scopes_frozen'])
        create=subprocess.run(prefix+['export-create','--database',str(self.f.path),'--principal',self.session.principal_id,
            '--expected-revisions',str(expected),'--output-dir',str(self.folder),'--export-id','cli-fixture'],capture_output=True,text=True)
        self.assertEqual(create.returncode,0,create.stderr)
        before=file_sha(self.folder/DB)
        verified=subprocess.run(prefix+['export-verify','--bundle',str(self.folder)],capture_output=True,text=True)
        self.assertEqual(verified.returncode,0,verified.stderr);self.assertTrue(json.loads(verified.stdout)['sealed'])
        self.assertEqual(file_sha(self.folder/DB),before)
        self.assertEqual({path.name for path in self.folder.iterdir()},{DB,MANIFEST})
