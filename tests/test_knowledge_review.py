import unittest
from test_retrieval import RetrievalTests
from seraph_platform.review import KnowledgeReview
from seraph_platform.queue import JobQueue
from seraph_platform import PlatformError


class ReviewTests(RetrievalTests):
    def test_review_metadata_read_never_reconstructs_or_returns_evidence(self):
        from unittest.mock import patch
        before=self.store.db.total_changes
        with patch.object(self.store,'get_assertion',side_effect=AssertionError('Metadata reads must not load evidence')):
            result=self.review.get(self.agent,self.scope,self.id,assertion_revision=1)
        self.assertEqual(result['assertion_revision'],1)
        self.assertNotIn('body',result)
        self.assertNotIn('evidence',result)
        self.assertEqual(self.store.db.total_changes,before)
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,[])
        with self.assertRaises(PlatformError):self.review.get(self.agent,self.scope,self.id)

    def setUp(self):
        super().setUp()
        self.review=KnowledgeReview(self.store)
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write','work'])
        self.fact,self.source=self.add('memory reviewed')
        self.id=self.fact['assertion_id']

    def feedback(self,kind='wrong',operation='feedback'):
        return self.review.feedback(self.agent,self.scope,self.id,assertion_revision=1,kind=kind,reason='Check this',operation_id=operation)

    def assess(self,expected=1,**kwargs):
        values=dict(assertion_revision=1,expected_review_revision=expected,status='verified',confidence=.9,
            evidence=[{'source_id':self.source['source_id'],'source_revision':1}],reason='Evidence checked',operation_id='assess')
        values.update(kwargs)
        return self.review.assess(self.admin,self.scope,self.id,**values)

    def test_negative_feedback_holds_retrieval_and_deduplicates_verification(self):
        first=self.feedback(); self.assertEqual(first,self.feedback())
        again=self.feedback(operation='second')
        self.assertEqual(first['verification_job_id'],again['verification_job_id'])
        self.assertEqual(first['review']['review_revision'],again['review']['review_revision'])
        self.assertEqual(self.search()['total'],0)
        self.feedback('helpful','positive')
        self.assertEqual(self.search()['total'],0)
        self.assertIsNone(self.review.get(self.agent,self.scope,self.id)['confidence'])

    def test_privileged_assessment_restores_recall_and_supersedes_job(self):
        pending=self.feedback()
        self.assess()
        self.assertEqual(self.search(min_confidence=.8)['total'],1)
        self.assertEqual(self.search(min_confidence=.95)['total'],0)
        self.assertIsNone(JobQueue(self.store).claim(self.agent,self.scope))
        job=JobQueue(self.store).get(self.agent,self.scope,pending['verification_job_id'])
        self.assertEqual(job['state'],'superseded')
        self.assertEqual(self.review.get(self.agent,self.scope,self.id)['confidence'],.9)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)

    def test_stale_feedback_and_assessment_cannot_change_correction(self):
        self.feedback()
        self.store.revise_assertion(self.admin,self.scope,self.id,body={'text':'memory corrected'},source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Corrected',operation_id='correct')
        with self.assertRaises(PlatformError): self.feedback(operation='late')
        with self.assertRaises(PlatformError): self.assess()
        self.assertEqual(self.review.get(self.agent,self.scope,self.id)['status'],'unassessed')
        self.assertEqual(self.search()['total'],1)
        self.assertEqual(self.search(min_confidence=0)['total'],0)

    def test_agent_cannot_self_assess_or_reuse_old_review_version(self):
        self.feedback()
        with self.assertRaises(PlatformError):
            self.review.assess(self.agent,self.scope,self.id,assertion_revision=1,expected_review_revision=1,status='verified',confidence=1,evidence=[{'source_id':self.source['source_id'],'source_revision':1}],reason='Self',operation_id='self')
        self.assess()
        with self.assertRaises(PlatformError): self.assess(operation_id='late')

    def test_foreign_stale_evidence_and_nan_are_rejected_atomically(self):
        self.feedback()
        for values in ({'evidence':[{'source_id':'not-attached','source_revision':1}]},{'confidence':float('nan')},{'confidence':True},{'evidence':[]}):
            with self.assertRaises(PlatformError): self.assess(**values)
        self.assertEqual(self.review.get(self.agent,self.scope,self.id)['status'],'needs_review')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM review_revisions').fetchone()[0],1)

    def test_positive_feedback_does_not_invent_confidence(self):
        self.feedback('helpful')
        self.assertEqual(self.review.get(self.agent,self.scope,self.id)['status'],'unassessed')
        self.assertEqual(self.search()['items'][0]['review_status'],'unassessed')
        self.assertIsNone(self.search()['items'][0]['confidence'])

    def test_review_hold_blocks_l3_acceptance_until_resolved(self):
        self.feedback()
        values=dict(assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Accept',operation_id='accept')
        with self.assertRaises(PlatformError) as exc: self.store.accept(self.admin,self.scope,self.id,**values)
        self.assertEqual(exc.exception.code,'REVIEW_REQUIRED')
        self.assess()
        self.store.accept(self.admin,self.scope,self.id,**values)
        self.assertEqual(self.search(layer='L3')['total'],1)

    def test_queue_failure_rolls_back_feedback_review_and_receipt(self):
        from unittest.mock import patch
        before=self.store.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0]
        with patch('seraph_platform.queue.JobQueue._enqueue',side_effect=RuntimeError('synthetic queue failure')):
            with self.assertRaises(RuntimeError): self.feedback()
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM knowledge_feedback').fetchone()[0],0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM review_revisions').fetchone()[0],0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0],before)
        self.assertFalse(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id='feedback'").fetchone())

    def test_feedback_and_review_history_cannot_be_overwritten(self):
        import sqlite3
        self.feedback(); self.assess()
        for table in ('knowledge_feedback','review_revisions'):
            with self.assertRaises(sqlite3.IntegrityError):
                with self.store.transaction(): self.store.db.execute('DELETE FROM '+table)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(ReviewTests(name) for name in (
        'test_negative_feedback_holds_retrieval_and_deduplicates_verification',
        'test_privileged_assessment_restores_recall_and_supersedes_job',
        'test_stale_feedback_and_assessment_cannot_change_correction',
        'test_agent_cannot_self_assess_or_reuse_old_review_version',
        'test_foreign_stale_evidence_and_nan_are_rejected_atomically',
        'test_positive_feedback_does_not_invent_confidence',
        'test_review_hold_blocks_l3_acceptance_until_resolved',
        'test_queue_failure_rolls_back_feedback_review_and_receipt',
        'test_feedback_and_review_history_cannot_be_overwritten'))
