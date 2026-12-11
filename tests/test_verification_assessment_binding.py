"""Exact applied assessment receipt is distinct from latest review and L3."""
import unittest
import test_adjudication_consumer as fixtures
from seraph_platform.verification_assessment_binding import inspect
from seraph_platform.verification_consumer import AdjudicationConsumer
from seraph_platform import PlatformError

class VerificationAssessmentBindingTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjudicationConsumerTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.h.allow()
  self.report=AdjudicationConsumer(self.h.client,self.h.evaluator).run_once();self.key=self.report['job_id']
 def proof(self,key=None):
  job=self.h.client.call('verification_get',dict(job_id=key or self.key))
  with self.f.store.transaction(read_only=True):return inspect(self.f.store,self.f.scope,job)
 def test_native_assessment_is_read_only_and_latest_without_claiming_truth(self):
  before=list(self.f.store.db.iterdump());v=self.proof();self.assertTrue(v['assessment_operation_verified']);self.assertTrue(v['assessment_is_latest']);self.assertEqual(v['assessment_status'],'verified');self.assertFalse(v['acceptance_proven']);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_advisory_report_has_no_applied_assessment_binding(self):
  self.assertIsNone(self.proof(self.h.proposal['job_id']))
 def test_manual_later_review_preserves_original_proof_but_is_not_latest(self):
  job=self.h.client.call('verification_get',dict(job_id=self.key));aid=job['payload']['assertion_id'];review=self.h.review()
  self.h.client.call('knowledge_assess',dict(assertion_id=aid,assertion_revision=1,expected_review_revision=review['review_revision'],status='rejected',confidence=.8,evidence=job['result']['submission']['evidence'],reason='Synthetic later manual correction',operation_id='later-manual-assessment'))
  v=self.proof();self.assertTrue(v['assessment_operation_verified']);self.assertFalse(v['assessment_is_latest']);self.assertEqual(v['assessment_status'],'verified');self.assertEqual(v['current_review_status'],'rejected')
 def test_review_row_tampering_cannot_adopt_original_receipt(self):
  job=self.h.client.call('verification_get',dict(job_id=self.key));operation=f"verification:{self.key}:{job['fencing_token']}"
  # Trigger protection is intentionally removed only on this disposable synthetic database.
  triggers=[r[0] for r in self.f.store.db.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='review_revisions'")]
  for name in triggers:self.f.store.db.execute('DROP TRIGGER "'+name.replace('"','""')+'"')
  self.f.store.db.execute('UPDATE review_revisions SET confidence=.1 WHERE operation_id=?',(operation,))
  with self.assertRaises(PlatformError):self.proof()

 def test_new_assertion_revision_without_review_does_not_inherit_old_assessment(self):
  job=self.h.client.call('verification_get',dict(job_id=self.key));aid=job['payload']['assertion_id'];record=self.f.store.get_assertion(self.f.owner,self.f.scope,aid);ref=record['evidence'][0]
  self.f.store.revise_assertion(self.f.owner,self.f.scope,aid,body={**record['body'],'text':'Synthetic later revised knowledge'},source_id=ref['source_id'],source_revision=ref['source_revision'],expected_revision=record['revision'],reason='Synthetic version change',operation_id='later-assertion-revision')
  v=self.proof();self.assertTrue(v['assessment_operation_verified']);self.assertFalse(v['assessment_is_latest']);self.assertEqual(v['current_assertion_revision'],2);self.assertEqual(v['current_selected_review_revision'],0);self.assertEqual(v['current_review_status'],'unassessed');self.assertIsNone(v['current_review_confidence'])
