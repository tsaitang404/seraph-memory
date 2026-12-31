from test_schema_fixture import assert_current_schema
from test_schema_fixture import without_context_pins_schema,pre_v101_extraction_fixture
from contextlib import nullcontext
"""Explicit reviewed decisions, original reports intact, no automatic trust."""
import sqlite3,unittest
from unittest.mock import patch
import test_extraction as fixture
from seraph_platform import PlatformError

class ExtractionResolutionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ExtractionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        historical=self._testMethodName=='test_schema49_failure_rolls_back_then_reopens_original48_fixture'
        with pre_v101_extraction_fixture() if historical else nullcontext():
            f=self.f;f.transport.mode='unknown-entity';self.job=f.enqueue();f.process()
    def plan(self,**kw):
        f=self.f;return f.extraction.review_preview(f.admin,f.scope,job_id=self.job['id'],ordinal=0,**kw)
    def resolve(self,plan,op='resolve'):
        f=self.f;return f.extraction.review_resolve(f.admin,f.scope,job_id=self.job['id'],ordinal=0,action=plan['action'],
            assertion_id=None if plan['target'] is None else plan['target']['assertion_id'],preview_digest=plan['preview_digest'],reason='Explicit synthetic decision',operation_id=op)
    def test_dismiss_is_immutable_idempotent_and_preserves_original_report(self):
        f=self.f;original=f.extraction.get(f.admin,f.scope,self.job['id']);plan=self.plan(action='dismiss')
        result=self.resolve(plan);self.assertEqual(result,self.resolve(plan))
        self.assertFalse(result['assessment_applied']);self.assertFalse(result['promoted']);self.assertEqual(result['created_assertions'],0)
        records=f.extraction.review_resolutions(f.agent,f.scope,job_id=self.job['id'])['items'];self.assertEqual(len(records),1)
        self.assertEqual(records[0]['principal_id'],f.admin.principal_id)
        self.assertEqual(f.extraction.list(f.agent,f.scope,pending_review=True)['items'],[])
        saved=f.extraction.list(f.agent,f.scope,needs_review=True)['items'][0]
        self.assertEqual(saved['review_count'],1);self.assertEqual(saved['resolved_count'],1);self.assertEqual(saved['pending_review_count'],0)
        self.assertEqual(f.extraction.get(f.admin,f.scope,self.job['id']),original)
        self.assertIn('PROPOSAL_ALREADY_RESOLVED',self.plan(action='dismiss')['blockers'])
        with self.assertRaises(PlatformError):self.resolve(plan,'another-operation')
        for sql in ('UPDATE extraction_review_resolutions SET reason=\'changed\'','DELETE FROM extraction_review_resolutions'):
            with self.assertRaises(sqlite3.IntegrityError):f.store.db.execute(sql)
    def test_ordinary_agent_cannot_resolve_or_replay_admin_decision(self):
        f=self.f;plan=self.plan(action='dismiss');self.resolve(plan)
        with self.assertRaises(PlatformError):f.extraction.review_resolve(f.agent,f.scope,job_id=self.job['id'],ordinal=0,action='dismiss',preview_digest=plan['preview_digest'],reason='Explicit synthetic decision',operation_id='resolve')
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM extraction_review_resolutions').fetchone()[0],1)
    def test_record_event_and_receipt_rollback_together(self):
        f=self.f;plan=self.plan(action='dismiss')
        with patch.object(f.store,'_event',side_effect=RuntimeError('Synthetic rollback')):
            with self.assertRaises(RuntimeError):self.resolve(plan)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM extraction_review_resolutions').fetchone()[0],0)
        self.assertFalse(f.store.db.execute("SELECT 1 FROM operations WHERE operation_id='resolve'").fetchone())
        self.assertTrue(self.resolve(plan)['resolution_applied'])
    def test_stale_target_plan_and_fresh_blocked_plan_cannot_write(self):
        f=self.f;target=f.store.create_assertion(f.admin,f.scope,body={'text':'Existing target'},source_id=f.source['source_id'],source_revision=1,operation_id='stale-target')
        plan=self.plan(action='link_existing',assertion_id=target['assertion_id'])
        f.store.revise_assertion(f.admin,f.scope,target['assertion_id'],body={'text':'Corrected target'},source_id=f.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic correction',operation_id='stale-change')
        with self.assertRaises(PlatformError) as error:self.resolve(plan)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT')
        with self.assertRaises(PlatformError) as error:self.resolve(self.plan(action='link_existing',assertion_id=target['assertion_id']))
        self.assertEqual(error.exception.code,'REVIEW_REQUIRED')
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM extraction_review_resolutions').fetchone()[0],0)

    def test_exact_existing_target_link_and_evidence_rollback(self):
        f=self.f
        old='Fictional service uses storage on the primary host.'
        quote='Fictional service uses storage on the primary hosts.'
        f.store.create_assertion(f.admin,f.scope,body={'text':old},source_id=f.source['source_id'],source_revision=1,operation_id='near-old')
        source=f.store.record_source(f.admin,f.scope,system='L1',external_id='near-new',content=quote,operation_id='near-source')
        f.transport.mode='valid';self.job=f.enqueue(source);done=f.process()
        self.assertEqual(done['result']['review'][0]['reason'],'NEAR_DUPLICATE')
        target=f.store.create_assertion(f.admin,f.scope,body={'text':quote},source_id=f.source['source_id'],source_revision=1,operation_id='human-existing')
        plan=self.plan(action='link_existing',assertion_id=target['assertion_id']);self.assertEqual(plan['blockers'],[])
        count=f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0]
        with patch.object(f.store,'_event',side_effect=RuntimeError('Synthetic evidence rollback')):
            with self.assertRaises(RuntimeError):self.resolve(plan)
        self.assertEqual(len(f.store.get_assertion(f.admin,f.scope,target['assertion_id'])['evidence']),1)
        result=self.resolve(plan)
        self.assertEqual(result['linked_assertion'],target)
        self.assertEqual(len(f.store.get_assertion(f.admin,f.scope,target['assertion_id'])['evidence']),2)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],count)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)

    def test_schema49_failure_rolls_back_then_reopens_original48_fixture(self):
        from pathlib import Path
        from seraph_platform import PlatformStore
        f=self.f;path=f.store.path.parent/'schema48-review.db'
        db=sqlite3.connect(path);f.store.db.backup(db)
        without_context_pins_schema(db)
        db.execute('DROP TABLE extraction_review_events')
        db.execute("DELETE FROM platform_meta WHERE key='migration_50_digest'")
        db.execute('DROP TABLE extraction_review_resolutions')
        db.execute("DELETE FROM platform_meta WHERE key='migration_49_digest'")
        db.execute("UPDATE platform_meta SET value='48' WHERE key='schema_version'");db.commit();db.close()
        original=Path.read_text
        def broken(p,*a,**kw):
            if p.name=='migration_v49.sql':return 'CREATE TABLE migration_failure_probe(id TEXT);\nCREATE TABLE broken('
            return original(p,*a,**kw)
        with patch.object(Path,'read_text',broken):
            with self.assertRaises(PlatformError):PlatformStore(path)
        db=sqlite3.connect(path)
        try:
            self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'48')
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name IN ('migration_failure_probe','extraction_review_resolutions')").fetchall())
        finally:db.close()
        upgraded=PlatformStore(path)
        try:
            assert_current_schema(self,upgraded)
            self.assertEqual(upgraded.db.execute('SELECT count(*) FROM extraction_review_resolutions').fetchone()[0],0)
            self.assertTrue(upgraded.db.execute('SELECT 1 FROM jobs WHERE id=?',(self.job['id'],)).fetchone())
        finally:upgraded.close()
