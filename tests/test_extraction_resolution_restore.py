"""Actual sealed export/protected restore with nonempty Core49 decision ledger."""
import unittest
from pathlib import Path
import test_extraction_review_resolution as fixtures
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.extraction import Extraction
from seraph_platform.maintenance import ScopeMaintenance
from seraph_platform.frozen_export import FrozenExport,DB,file_sha
from seraph_platform.protected_restore import ProtectedRestore
from seraph_platform.forgetting_catalog import ForgettingCatalog

class ExtractionResolutionRestoreTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ExtractionResolutionTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.f=self.h.f
    def roundtrip(self,plan,after_decision=None):
        f=self.f;receipt=self.h.resolve(plan);key=self.h.job['id']
        if after_decision is not None:after_decision()
        original=f.extraction.get(f.admin,f.scope,key)
        decisions=f.extraction.review_resolutions(f.admin,f.scope,job_id=key)
        pending=f.extraction.list(f.admin,f.scope,pending_review=True)
        source_rows=[tuple(r) for r in f.store.db.execute('SELECT * FROM assertion_evidence ORDER BY assertion_id,assertion_revision,source_id,source_revision')]
        event_rows=[tuple(r) for r in f.store.db.execute('SELECT * FROM extraction_review_events ORDER BY job_id,ordinal,revision')]
        scopes=[r[0] for r in f.store.db.execute('SELECT id FROM scopes ORDER BY id')]
        expected={};catalogs=[]
        for scope in scopes:
            ScopeMaintenance(f.store).configure(f.admin,scope,frozen=True,expected_revision=0,reason='Synthetic recovery test',operation_id='freeze-'+scope)
            expected[scope]=1;record=ForgettingCatalog(f.store).export(f.admin,scope)
            catalogs.append({k:record[k] for k in ('catalog','catalog_digest')})
        root=f.store.path.parent;bundle=root/'decision-export';target=root/'decision-restored'
        FrozenExport(f.store).create(f.admin,output_dir=bundle,expected_maintenance_revisions=expected,export_id='decision-export')
        fingerprint=file_sha(bundle/DB)
        report=ProtectedRestore().restore(bundle=bundle,output_dir=target,restore_id='decision-restore',catalogs=catalogs,confirm_restore=True,confirm_read_barrier=True)
        self.assertTrue(report['all_exported_scopes_read_gated_at_publication'])
        restored=PlatformStore(target/DB)
        try:
            api=Extraction(restored)
            with self.assertRaises(PlatformError) as error:api.review_resolutions(f.admin,f.scope,job_id=key)
            self.assertEqual(error.exception.code,'SCOPE_RECOVERY_REQUIRED')
            for scope in scopes:
                ScopeMaintenance(restored).configure(f.admin,scope,frozen=False,expected_revision=1,reason='Synthetic empty catalog recovery complete',operation_id='resume-'+scope)
            self.assertEqual(api.get(f.admin,f.scope,key),original)
            self.assertEqual(api.review_resolutions(f.admin,f.scope,job_id=key),decisions)
            self.assertEqual(api.list(f.admin,f.scope,pending_review=True),pending)
            self.assertEqual([tuple(r) for r in restored.db.execute('SELECT * FROM assertion_evidence ORDER BY assertion_id,assertion_revision,source_id,source_revision')],source_rows)
            self.assertEqual([tuple(r) for r in restored.db.execute('SELECT * FROM extraction_review_events ORDER BY job_id,ordinal,revision')],event_rows)
            replay=api.review_resolve(f.admin,f.scope,job_id=key,ordinal=0,action=plan['action'],assertion_id=None if plan['target'] is None else plan['target']['assertion_id'],preview_digest=plan['preview_digest'],reason='Explicit synthetic decision',operation_id='resolve')
            self.assertEqual(replay,receipt)
            self.assertEqual(restored.db.execute('SELECT count(*) FROM extraction_review_resolutions').fetchone()[0],1)
            self.assertEqual(restored.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
            self.assertEqual(restored.db.execute('PRAGMA foreign_key_check').fetchall(),[])
            self.assertEqual(restored.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
        finally:restored.close()
        self.assertEqual(file_sha(bundle/DB),fingerprint)
    def test_dismissed_proposal_does_not_reappear_after_protected_restore(self):
        self.roundtrip(self.h.plan(action='dismiss'))
    def test_reopened_history_and_pending_status_survive_protected_restore(self):
        f=self.f
        def reopen():
            plan=f.extraction.review_reopen_preview(f.admin,f.scope,job_id=self.h.job['id'],ordinal=0)
            f.extraction.review_reopen(f.admin,f.scope,job_id=self.h.job['id'],ordinal=0,preview_digest=plan['preview_digest'],reason='Synthetic restoration audit',operation_id='reopen-before-export',confirm_reopen=True)
        self.roundtrip(self.h.plan(action='dismiss'),reopen)
    def test_linked_evidence_and_original_receipt_survive_protected_restore(self):
        f=self.f;old='Fictional service uses storage on the primary host.';quote='Fictional service uses storage on the primary hosts.'
        f.store.create_assertion(f.admin,f.scope,body={'text':old},source_id=f.source['source_id'],source_revision=1,operation_id='near-old')
        source=f.store.record_source(f.admin,f.scope,system='L1',external_id='near-new',content=quote,operation_id='near-source')
        f.transport.mode='valid';self.h.job=f.enqueue(source);f.process()
        target=f.store.create_assertion(f.admin,f.scope,body={'text':quote},source_id=f.source['source_id'],source_revision=1,operation_id='existing-target')
        self.roundtrip(self.h.plan(action='link_existing',assertion_id=target['assertion_id']))
