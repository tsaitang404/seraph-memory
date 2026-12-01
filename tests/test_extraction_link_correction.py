"""Pause exact mistakenly linked knowledge; never erase evidence or rewrite decisions."""
import json,unittest
from unittest.mock import patch
import test_extraction as fixtures
from seraph_platform import PlatformError
from seraph_platform.retrieval import Retrieval

class LinkCorrectionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ExtractionTests();self.f.setUp();self.addCleanup(self.f.doCleanups);f=self.f
        f.store.create_assertion(f.admin,f.scope,body={'text':'Fictional service uses storage on the primary host.'},source_id=f.source['source_id'],source_revision=1,operation_id='near-old')
        quote='Fictional service uses storage on the primary hosts.'
        self.source=f.store.record_source(f.admin,f.scope,system='L1',external_id='linked-correction',content=quote,operation_id='linked-source')
        self.job=f.enqueue(self.source);f.process()
        self.target=f.store.create_assertion(f.admin,f.scope,body={'text':quote},source_id=f.source['source_id'],source_revision=1,operation_id='linked-target')
        plan=f.extraction.review_preview(f.admin,f.scope,job_id=self.job['id'],ordinal=0,action='link_existing',assertion_id=self.target['assertion_id'])
        self.assertEqual(plan['blockers'],[])
        f.extraction.review_resolve(f.admin,f.scope,job_id=self.job['id'],ordinal=0,action='link_existing',assertion_id=self.target['assertion_id'],preview_digest=plan['preview_digest'],reason='Synthetic initial link',operation_id='linked-resolve')
        f.store.accept(f.admin,f.scope,self.target['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic initial acceptance',operation_id='linked-accept')
    def plan(self):return self.f.extraction.review_link_correction_preview(self.f.admin,self.f.scope,job_id=self.job['id'],ordinal=0)
    def apply(self,plan=None,**changes):
        args=dict(job_id=self.job['id'],ordinal=0,preview_digest=(plan or self.plan())['preview_digest'],reason='Synthetic mistaken evidence association',operation_id='linked-correction',confirm_pause=True);args.update(changes)
        return self.f.extraction.review_link_correction(self.f.admin,self.f.scope,**args)
    def test_preview_is_read_only_and_discloses_ownership_and_exact_impact(self):
        f=self.f;before=f.store.db.total_changes;plan=self.plan()
        self.assertEqual(plan['blockers'],[]);self.assertEqual(plan['target']['assertion_id'],self.target['assertion_id']);self.assertEqual(plan['acceptance']['revision'],1)
        self.assertFalse(plan['evidence_ownership_proven']);self.assertFalse(plan['linked_evidence_removed']);self.assertEqual(f.store.db.total_changes,before)
    def test_pause_preserves_report_decision_body_evidence_and_ids_and_replay(self):
        f=self.f;original=f.extraction.get(f.admin,f.scope,self.job['id']);decisions=f.extraction.review_resolutions(f.admin,f.scope,job_id=self.job['id'])
        evidence=f.store.get_assertion(f.admin,f.scope,self.target['assertion_id'])['evidence'];plan=self.plan();result=self.apply(plan)
        self.assertTrue(result['knowledge_paused']);self.assertEqual(result['feedback_kind'],'uncertain');self.assertFalse(result['linked_evidence_removed']);self.assertFalse(result['proposal_reopened']);self.assertEqual(result['review']['status'],'needs_review');self.assertIsNone(result['review']['confidence'])
        self.assertEqual(result['acceptance_disputed']['status'],'disputed');self.assertEqual(result,self.apply(plan))
        self.assertEqual(f.extraction.get(f.admin,f.scope,self.job['id']),original);self.assertEqual(f.extraction.review_resolutions(f.admin,f.scope,job_id=self.job['id']),decisions)
        self.assertEqual(f.store.get_assertion(f.admin,f.scope,self.target['assertion_id'])['evidence'],evidence)
        self.assertEqual(Retrieval(f.store).search(f.agent,f.scope,query='Fictional',layer='L3')['total'],0)
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.verify'").fetchone()[0],1)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM knowledge_feedback').fetchone()[0],1)
    def test_permission_and_confirmation_are_required(self):
        f=self.f;plan=self.plan()
        with self.assertRaises(PlatformError):self.apply(plan,confirm_pause=False)
        with self.assertRaises(PlatformError):f.extraction.review_link_correction(f.agent,f.scope,job_id=self.job['id'],ordinal=0,preview_digest=plan['preview_digest'],reason='Synthetic correction',operation_id='no-authority',confirm_pause=True)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM knowledge_feedback').fetchone()[0],0)
    def test_changed_review_or_acceptance_rejects_old_preview(self):
        f=self.f;plan=self.plan()
        f.store.accept(f.admin,f.scope,self.target['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=1,reason='Synthetic refreshed acceptance',operation_id='linked-accept2')
        with self.assertRaises(PlatformError) as error:self.apply(plan)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertTrue(self.apply()['knowledge_paused'])
    def test_new_target_revision_blocks_pausing_the_new_content(self):
        f=self.f;plan=self.plan();f.store.revise_assertion(f.admin,f.scope,self.target['assertion_id'],body={'text':'Corrected independent content'},source_id=f.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic newer content',operation_id='linked-new-version')
        self.assertIn('TARGET_REVISION_CHANGED',self.plan()['blockers'])
        with self.assertRaises(PlatformError):self.apply(plan)
        with self.assertRaises(PlatformError):self.apply()
    def test_late_dispute_failure_rolls_back_feedback_job_review_and_receipts(self):
        f=self.f;plan=self.plan();original=f.store._event
        def fail(scope,kind,*args,**kwargs):
            if kind=='acceptance':raise RuntimeError('Synthetic final acceptance failure')
            return original(scope,kind,*args,**kwargs)
        with patch.object(f.store,'_event',side_effect=fail):
            with self.assertRaises(RuntimeError):self.apply(plan)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM knowledge_feedback').fetchone()[0],0)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM review_revisions').fetchone()[0],0)
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.verify'").fetchone()[0],0)
        self.assertFalse(f.store.db.execute("SELECT 1 FROM operations WHERE operation_id='linked-correction'").fetchall())
        self.assertEqual(f.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.target['assertion_id'],)).fetchone()[0],'accepted');self.assertTrue(self.apply(plan)['knowledge_paused'])
    def test_previously_disputed_target_is_held_without_another_acceptance_revision(self):
        f=self.f
        f.store.accept(f.admin,f.scope,self.target['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=1,status='disputed',reason='Synthetic prior dispute',operation_id='prior-dispute')
        result=self.apply();self.assertIsNone(result['acceptance_disputed']);self.assertEqual(result['review']['status'],'needs_review')
    def test_fixed_summary_is_invalidated_by_correction_without_erasing_history(self):
        from seraph_platform.context_pins import ContextPins
        from seraph_platform.resident_summary import ResidentSummary
        f=self.f;ContextPins(f.store).set(f.admin,f.scope,references=[{'assertion_id':self.target['assertion_id'],'assertion_revision':1,'acceptance_revision':1}],expected_revision=0,reason='Synthetic fixed target',operation_id='linked-pin')
        class Fake:
            def language(self,values,*,instructions,content):
                request=json.loads(content);return json.dumps({'schema':'seraph.compression/1','items':[{'text':'service','evidence':[{'segment_id':request['segments'][0]['id'],'quote':'service'}]}]})
        summary=ResidentSummary(f.store,transport=Fake());summary.enqueue(f.admin,f.scope,expected_pin_revision=1,expected_model_revision=1,operation_id='linked-summary',target_chars=64);self.assertEqual(summary.run_one(f.admin,f.scope)['state'],'succeeded')
        self.assertEqual(summary.get(f.admin,f.scope)['state'],'ready');self.apply()
        self.assertEqual(summary.get(f.admin,f.scope)['state'],'stale');self.assertIsNone(summary.get(f.admin,f.scope)['content']);self.assertEqual(f.store.db.execute('SELECT count(*) FROM resident_summaries').fetchone()[0],1)
    def test_target_without_acceptance_is_held_without_creating_acceptance(self):
        f=self.f;quote='Fictional service uses storage on the primary hosts again.'
        source=f.store.record_source(f.admin,f.scope,system='fixture',external_id='unaccepted-link',content=quote,operation_id='unaccepted-source')
        job=f.enqueue(source);f.process()
        target=f.store.create_assertion(f.admin,f.scope,body={'text':quote},source_id=f.source['source_id'],source_revision=1,operation_id='unaccepted-target')['assertion_id']
        plan=f.extraction.review_preview(f.admin,f.scope,job_id=job['id'],ordinal=0,action='link_existing',assertion_id=target)
        self.assertEqual(plan['blockers'],[])
        f.extraction.review_resolve(f.admin,f.scope,job_id=job['id'],ordinal=0,action='link_existing',assertion_id=target,preview_digest=plan['preview_digest'],reason='Synthetic unaccepted link',operation_id='unaccepted-link')
        plan=f.extraction.review_link_correction_preview(f.admin,f.scope,job_id=job['id'],ordinal=0)
        result=f.extraction.review_link_correction(f.admin,f.scope,job_id=job['id'],ordinal=0,preview_digest=plan['preview_digest'],reason='Synthetic unaccepted correction',operation_id='unaccepted-correction',confirm_pause=True)
        self.assertTrue(result['knowledge_paused']);self.assertIsNone(result['acceptance_disputed']);self.assertFalse(f.store.db.execute('SELECT 1 FROM acceptances WHERE assertion_id=?',(target,)).fetchall())
