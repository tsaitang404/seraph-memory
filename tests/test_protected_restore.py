from contextlib import closing
import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import digest
from seraph_platform.forgetting_catalog import ForgettingCatalog
from seraph_platform.forgetting_requests import ForgettingRequests
from seraph_platform.forgetting_replay import ForgettingReplay
from seraph_platform.maintenance import ScopeMaintenance
from seraph_platform.frozen_export import DB,file_sha
from seraph_platform.protected_restore import ProtectedRestore,RECEIPT,PREPARING
import test_forgetting_catalog as fixtures


class ProtectedRestoreTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ForgettingCatalogTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.owner=self.f.f.owner;self.scope=self.f.f.scope;self.private=self.f.f.private
        self.bundle=Path(self.f.f.temp.name)/'old-export';self.target=Path(self.f.f.temp.name)/'protected'
        self.catalogs=[{k:self.f.exported[k] for k in ('catalog','catalog_digest')}]
        empty=self.f.original.export(self.owner,self.private)
        self.catalogs.append({k:empty[k] for k in ('catalog','catalog_digest')})
        self.api=ProtectedRestore()
    def restore(self,**kw):
        args=dict(bundle=self.bundle,output_dir=self.target,restore_id='fictional-protected',catalogs=self.catalogs,confirm_restore=True,confirm_read_barrier=True);args.update(kw)
        return self.api.restore(**args)
    def code(self,code,callback):
        with self.assertRaises(PlatformError) as exc:callback()
        self.assertEqual(exc.exception.code,code)
    def test_all_scopes_are_read_gated_before_canonical_database_is_published(self):
        source=file_sha(self.bundle/DB);original=self.api._publish
        def publish(target,database,receipt):
            self.assertFalse((target/DB).exists());self.assertFalse((target/RECEIPT).exists())
            import sqlite3
            with closing(sqlite3.connect(database.as_uri()+'?mode=ro&immutable=1',uri=True)) as reader:
                for scope in (self.scope,self.private):
                    state=reader.execute('SELECT r.state FROM forgetting_recovery_heads h JOIN forgetting_recovery_revisions r ON r.scope_id=h.scope_id AND r.revision=h.revision WHERE h.scope_id=?',(scope,)).fetchone()
                    self.assertEqual(state[0],'armed')
            original(target,database,receipt)
        with patch.object(self.api,'_publish',side_effect=publish):r=self.restore()
        self.assertTrue(r['all_exported_scopes_read_gated_at_publication']);self.assertFalse(r['ready_for_cutover'])
        self.assertFalse(r['journals_replayed']);self.assertEqual(file_sha(self.bundle/DB),source)
        self.assertFalse((self.target/PREPARING/'core'/DB).exists())
        self.assertTrue(self.restore()['reused'])
    def test_missing_logs_keep_unfreeze_blocked_then_explicit_replay_releases(self):
        self.restore();s=PlatformStore(self.target/DB)
        try:
            self.code('SCOPE_RECOVERY_REQUIRED',lambda:s.get_source(self.owner,self.scope,self.f.f.source['source_id'],1))
            self.code('RECOVERY_MANIFEST_INCOMPLETE',lambda:ScopeMaintenance(s).configure(self.owner,self.scope,frozen=False,expected_revision=1,reason='Fictional recovery',operation_id='resume'))
            api=ForgettingReplay(ForgettingRequests(s))
            for i,cap in enumerate(self.f.capsules):
                args=dict(journal=cap['journal'],expected_journal_digest=cap['journal_digest'])
                review=api.preview(self.owner,self.scope,**args)
                api.apply(self.owner,self.scope,**args,review=review,reason='Fictional replay',operation_id='replay-'+str(i),confirm_local_replay=True)
            ScopeMaintenance(s).configure(self.owner,self.scope,frozen=False,expected_revision=1,reason='Complete fictional recovery',operation_id='resume')
            self.assertEqual(ForgettingCatalog(s).status(self.owner,self.scope)['state'],'released')
            self.assertEqual(ForgettingCatalog(s).status(self.owner,self.private)['state'],'armed')
            self.code('SOURCE_USE_BLOCKED',lambda:s.get_source(self.owner,self.scope,self.f.f.source['source_id'],1))
        finally:s.close()
        self.code('RESTORE_TARGET_CHANGED',self.restore)
    def test_confirmation_coverage_digest_and_workspace_fail_before_creating_target(self):
        for changes,code in [({'confirm_restore':False},'RESTORE_CONFIRMATION_REQUIRED'),({'confirm_read_barrier':1},'RESTORE_CONFIRMATION_REQUIRED'),({'catalogs':[]},'RESTORE_CATALOG_COVERAGE'),({'catalogs':self.catalogs[:1]},'RESTORE_CATALOG_COVERAGE'),({'catalogs':self.catalogs+self.catalogs[:1]},'RESTORE_CATALOG_COVERAGE')]:
            self.code(code,lambda:self.restore(**changes));self.assertFalse(self.target.exists())
        bad=copy.deepcopy(self.catalogs);bad[0]['catalog_digest']='0'*64
        self.code('FORGETTING_CATALOG_INVALID',lambda:self.restore(catalogs=bad));self.assertFalse(self.target.exists())
        bad=copy.deepcopy(self.catalogs);bad[0]['catalog']['workspace_id']='11111111-1111-4111-8111-111111111111';bad[0]['catalog_digest']=digest(bad[0]['catalog'])
        self.code('RECOVERY_CATALOG_IDENTITY',lambda:self.restore(catalogs=bad));self.assertFalse(self.target.exists())
    def test_gate_failure_rolls_back_all_scopes_and_does_not_publish(self):
        original=ForgettingCatalog.arm;calls=[]
        def arm(api,*a,**kw):
            result=original(api,*a,**kw);calls.append(a[1])
            if len(calls)==2:raise RuntimeError('Fictional gate failure')
            return result
        with patch.object(ForgettingCatalog,'arm',new=arm):
            with self.assertRaises(RuntimeError):self.restore()
        self.assertFalse((self.target/DB).exists());self.assertFalse((self.target/RECEIPT).exists())
        s=PlatformStore(self.target/PREPARING/'core'/DB)
        try:self.assertEqual(s.db.execute('SELECT count(*) FROM forgetting_recovery_heads').fetchone()[0],0)
        finally:s.close()
        self.code('RESTORE_INCOMPLETE',self.restore)
    def test_interrupted_publication_preserves_gated_core_without_success_receipt(self):
        def interrupted(target,database,receipt):
            import os
            os.link(database,target/DB);raise RuntimeError('Fictional publication interruption')
        with patch.object(self.api,'_publish',side_effect=interrupted):
            with self.assertRaises(RuntimeError):self.restore()
        self.assertTrue((self.target/DB).exists());self.assertFalse((self.target/RECEIPT).exists())
        self.code('RESTORE_INCOMPLETE',self.restore)
        s=PlatformStore(self.target/DB)
        try:self.code('SCOPE_RECOVERY_REQUIRED',lambda:s.get_source(self.owner,self.scope,self.f.f.source['source_id'],1))
        finally:s.close()
    def test_existing_files_and_changed_retry_requirements_are_preserved(self):
        self.target.mkdir(mode=0o700);keep=self.target/'keep';keep.write_text('Fictional user file')
        self.code('RESTORE_INCOMPLETE',self.restore);self.assertEqual(keep.read_text(),'Fictional user file')
        keep.unlink();self.target.rmdir();self.restore();before=file_sha(self.target/DB)
        self.code('RESTORE_RECEIPT_MISMATCH',lambda:self.restore(restore_id='different'))
        self.assertEqual(file_sha(self.target/DB),before)
    def test_live_target_and_modified_receipt_refuse_reuse(self):
        self.restore();s=PlatformStore(self.target/DB)
        s.db.execute('SELECT value FROM platform_meta').fetchall()
        try:self.code('RESTORE_TARGET_ACTIVE',self.restore)
        finally:s.close()
        p=self.target/RECEIPT;p.chmod(0o600);p.write_bytes(p.read_bytes()+b' ')
        self.code('RESTORE_RECEIPT_MISMATCH',self.restore)
    def test_cli_uses_same_local_protected_restore_boundary(self):
        path=Path(self.f.f.temp.name)/'catalogs.json';path.write_text(json.dumps(self.catalogs))
        args=[sys.executable,'-B','-m','seraph_platform','export-restore-protected','--bundle',str(self.bundle),'--output-dir',str(self.target),'--restore-id','fictional-cli','--catalogs-json',str(path),'--confirm-restore','--confirm-read-barrier']
        r=subprocess.run(args,capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr);self.assertTrue(json.loads(r.stdout)['all_exported_scopes_read_gated_at_publication'])

    def test_source_change_before_publication_keeps_private_evidence_unpublished(self):
        from seraph_platform.frozen_export import verify
        count=[]
        def changed(path):
            result=verify(path);count.append(1)
            if len(count)==2:result['database_sha256']='0'*64
            return result
        with patch('seraph_platform.protected_restore.verify',side_effect=changed):
            self.code('RESTORE_SOURCE_CHANGED',self.restore)
        self.assertFalse((self.target/DB).exists());self.assertFalse((self.target/RECEIPT).exists())
        self.assertTrue((self.target/PREPARING/'core'/DB).exists())
    def test_concurrent_destination_file_is_never_overwritten(self):
        original=self.api._publish
        def collision(target,database,receipt):
            (target/DB).write_bytes(b'Fictional concurrent user file')
            original(target,database,receipt)
        with patch.object(self.api,'_publish',side_effect=collision):
            with self.assertRaises(FileExistsError):self.restore()
        self.assertEqual((self.target/DB).read_bytes(),b'Fictional concurrent user file')
        self.assertFalse((self.target/RECEIPT).exists())
        self.code('RESTORE_INCOMPLETE',self.restore)

    def test_empty_catalog_still_requires_explicit_release_and_does_not_release_other_scope(self):
        self.restore();s=PlatformStore(self.target/DB)
        try:
            self.code('SCOPE_RECOVERY_REQUIRED',lambda:s._authorize(self.owner,self.private,'read'))
            state=ScopeMaintenance(s).configure(self.owner,self.private,frozen=False,expected_revision=1,reason='Explicit empty-space recovery',operation_id='resume-empty')
            self.assertFalse(state['frozen']);s._authorize(self.owner,self.private,'read')
            self.assertEqual(ForgettingCatalog(s).status(self.owner,self.scope)['state'],'armed')
        finally:s.close()
