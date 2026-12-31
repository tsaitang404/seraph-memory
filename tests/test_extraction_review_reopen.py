from test_schema_fixture import assert_current_schema
from test_schema_fixture import without_context_pins_schema,pre_v101_extraction_fixture
from contextlib import nullcontext
"""Audited correction of dismissals, without silently undoing evidence links."""
import sqlite3,unittest
from unittest.mock import patch
import test_extraction_review_resolution as fixtures
from seraph_platform import PlatformError

class ExtractionReopenTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ExtractionResolutionTests();self.addCleanup(self.h.doCleanups)
        historical=self._testMethodName=='test_failed50_migration_preserves_nonempty49_decision_ledger'
        with pre_v101_extraction_fixture() if historical else nullcontext():self.h.setUp()
        self.f=self.h.f
    def plan(self):
        f=self.f;return f.extraction.review_reopen_preview(f.admin,f.scope,job_id=self.h.job['id'],ordinal=0)
    def reopen(self,plan,op='reopen',actor=None,confirm=True):
        f=self.f;return f.extraction.review_reopen(actor or f.admin,f.scope,job_id=self.h.job['id'],ordinal=0,
            preview_digest=plan['preview_digest'],reason='Correct mistaken dismissal',operation_id=op,confirm_reopen=confirm)
    def test_dismiss_reopen_new_decision_preserves_generations_and_old_receipts(self):
        f=self.f;original=f.extraction.get(f.admin,f.scope,self.h.job['id']);self.h.resolve(self.h.plan(action='dismiss'))
        plan=self.plan();self.assertEqual(plan['decision_revision'],1);self.assertEqual(plan['blockers'],[])
        receipt=self.reopen(plan);self.assertEqual(receipt,self.reopen(plan))
        self.assertTrue(receipt['resolution_reopened']);self.assertFalse(receipt['linked_evidence_removed'])
        pending=f.extraction.list(f.agent,f.scope,pending_review=True)['items'];self.assertEqual(pending[0]['pending_review_count'],1)
        state=f.extraction.review_resolutions(f.agent,f.scope,job_id=self.h.job['id'])
        self.assertEqual(state['items'],[]);self.assertEqual(state['reopened_ordinals'],[0])
        self.h.resolve(self.h.plan(action='dismiss'),'second-decision')
        state=f.extraction.review_resolutions(f.agent,f.scope,job_id=self.h.job['id'])
        self.assertEqual([r['action'] for r in state['history']],['dismiss','reopen','dismiss'])
        self.assertEqual([r['revision'] for r in state['history']],[1,2,3])
        self.assertEqual(state['items'][0]['revision'],3)
        first=f.extraction.review_resolutions(f.agent,f.scope,job_id=self.h.job['id'],history_limit=1)
        second=f.extraction.review_resolutions(f.agent,f.scope,job_id=self.h.job['id'],history_limit=1,history_after=first['history_next_after'])
        self.assertEqual([first['history'][0]['revision'],second['history'][0]['revision']],[1,2])
        self.assertEqual(second['items'][0]['revision'],3)  # Current state is not limited by history page.
        self.assertEqual(self.reopen(plan),receipt)  # Historical receipt, no new reopening.
        self.assertEqual(f.extraction.list(f.agent,f.scope,pending_review=True)['items'],[])
        with self.assertRaises(PlatformError) as error:self.reopen(plan,'stale-new-operation')
        self.assertEqual(error.exception.code,'REVISION_CONFLICT')
        self.assertEqual(f.extraction.get(f.admin,f.scope,self.h.job['id']),original)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
    def test_explicit_confirmation_permission_and_atomic_event_failure(self):
        f=self.f;self.h.resolve(self.h.plan(action='dismiss'));plan=self.plan()
        for kwargs in ({'confirm':False},{'actor':f.agent}):
            with self.assertRaises(PlatformError):self.reopen(plan,**kwargs)
        with patch.object(f.store,'_event',side_effect=RuntimeError('Synthetic event failure')):
            with self.assertRaises(RuntimeError):self.reopen(plan)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM extraction_review_events').fetchone()[0],0)
        self.assertEqual(f.extraction.list(f.agent,f.scope,pending_review=True)['items'],[])
        self.assertTrue(self.reopen(plan)['resolution_reopened'])
        invalid=list(f.store.db.execute('SELECT * FROM extraction_review_events').fetchone());invalid[3]=3
        with self.assertRaises(sqlite3.IntegrityError):
            f.store.db.execute('INSERT INTO extraction_review_events VALUES ('+','.join('?' for _ in invalid)+')',invalid)
        for sql in ('UPDATE extraction_review_events SET reason=\'overwritten\'','DELETE FROM extraction_review_events'):
            with self.assertRaises(sqlite3.IntegrityError):f.store.db.execute(sql)
    def test_unresolved_or_linked_decisions_cannot_be_reopened(self):
        self.assertEqual(self.plan()['blockers'],['PROPOSAL_NOT_RESOLVED'])
        with self.assertRaises(PlatformError):self.reopen(self.plan())
        f=self.f;old='Fictional service uses storage on the primary host.';quote='Fictional service uses storage on the primary hosts.'
        f.store.create_assertion(f.admin,f.scope,body={'text':old},source_id=f.source['source_id'],source_revision=1,operation_id='near-old')
        source=f.store.record_source(f.admin,f.scope,system='L1',external_id='near-new',content=quote,operation_id='near-source')
        f.transport.mode='valid';self.h.job=f.enqueue(source);f.process()
        target=f.store.create_assertion(f.admin,f.scope,body={'text':quote},source_id=f.source['source_id'],source_revision=1,operation_id='existing-target')
        self.h.resolve(self.h.plan(action='link_existing',assertion_id=target['assertion_id']))
        plan=self.plan();self.assertEqual(plan['blockers'],['LINKED_EVIDENCE_REQUIRES_SEPARATE_REVIEW'])
        with self.assertRaises(PlatformError):self.reopen(plan)
        self.assertEqual(len(f.store.get_assertion(f.admin,f.scope,target['assertion_id'])['evidence']),2)

    def test_failed50_migration_preserves_nonempty49_decision_ledger(self):
        from pathlib import Path
        from seraph_platform import PlatformStore
        f=self.f;self.h.resolve(self.h.plan(action='dismiss'));path=f.store.path.parent/'review49.db'
        db=sqlite3.connect(path);f.store.db.backup(db)
        without_context_pins_schema(db)
        db.execute('DROP TABLE extraction_review_events');db.execute("DELETE FROM platform_meta WHERE key='migration_50_digest'")
        db.execute("UPDATE platform_meta SET value='49' WHERE key='schema_version'");db.commit();db.close()
        original=Path.read_text
        def broken(p,*a,**kw):
            return 'CREATE TABLE failed50_probe(id TEXT);\nCREATE TABLE unfinished(' if p.name=='migration_v50.sql' else original(p,*a,**kw)
        with patch.object(Path,'read_text',broken):
            with self.assertRaises(PlatformError):PlatformStore(path)
        db=sqlite3.connect(path)
        try:
            self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'49')
            self.assertEqual(db.execute('SELECT count(*) FROM extraction_review_resolutions').fetchone()[0],1)
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name IN ('failed50_probe','extraction_review_events')").fetchall())
        finally:db.close()
        upgraded=PlatformStore(path)
        try:
            assert_current_schema(self,upgraded)
            self.assertEqual(upgraded.db.execute('SELECT count(*) FROM extraction_review_resolutions').fetchone()[0],1)
            self.assertEqual(upgraded.db.execute('SELECT count(*) FROM extraction_review_events').fetchone()[0],0)
        finally:upgraded.close()
