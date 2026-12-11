"""Actual authenticated read-only applied review attribution and selection."""
import unittest,copy
import test_verification_assessment_binding as fixtures
from seraph_platform.client import ClientError
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate

class VerificationAssessmentViewTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.VerificationAssessmentBindingTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.key=self.h.key
 def get(self,key=None):return self.h.h.client.call('verification_assessment_get',dict(job_id=key or self.key))
 def test_exact_review_attribution_is_read_only_and_latest_is_not_truth(self):
  before=list(self.f.store.db.iterdump());v=self.get();self.assertEqual(before,list(self.f.store.db.iterdump()));self.assertEqual(v['proof_state'],'verified');self.assertTrue(v['snapshot']['assessment_is_latest']);self.assertFalse(v['acceptance_proven']);self.assertNotIn('reason',v['snapshot'])
 def test_advisory_parent_is_not_an_applied_assessment(self):
  v=self.get(self.h.h.proposal['job_id']);self.assertEqual(v['proof_state'],'not_applied');self.assertIsNone(v['snapshot'])
 def test_later_manual_correction_changes_current_selection_without_erasing_proof(self):
  self.h.test_manual_later_review_preserves_original_proof_but_is_not_latest();v=self.get();self.assertEqual(v['proof_state'],'verified');self.assertFalse(v['snapshot']['assessment_is_latest']);self.assertEqual(v['snapshot']['current_review_status'],'rejected')
 def test_new_unassessed_revision_never_inherits_old_score(self):
  self.h.test_new_assertion_revision_without_review_does_not_inherit_old_assessment();s=self.get()['snapshot'];self.assertEqual(s['current_review_status'],'unassessed');self.assertIsNone(s['current_review_confidence']);self.assertFalse(s['assessment_is_latest'])
 def test_tampered_review_is_unavailable_without_leaking_snapshot(self):
  self.h.test_review_row_tampering_cannot_adopt_original_receipt();v=self.get();self.assertEqual(v['proof_state'],'unavailable');self.assertIsNone(v['snapshot'])
 def test_live_read_revocation_and_unknown_task(self):
  with self.assertRaises(ClientError):self.get('unknown')
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,[])
  with self.assertRaises(ClientError):self.get()
 def test_closed_output_rejects_truth_and_latest_inconsistency(self):
  v=self.get();args=dict(scope_id=self.f.scope,job_id=self.key)
  for patch in (dict(acceptance_proven=True),dict(factual_truth_proven=True),dict(job_id='wrong')):
   with self.assertRaises(PlatformError):validate('verification_assessment_get',{**v,**patch},arguments=args)
  forged=copy.deepcopy(v);forged['snapshot']['assessment_is_latest']=False
  with self.assertRaises(PlatformError):validate('verification_assessment_get',forged,arguments=args)
 def test_legacy_generation_is_not_backfilled(self):
  self.f.store.db.execute('UPDATE jobs SET fencing_token=fencing_token+1 WHERE id=?',(self.key,));before=list(self.f.store.db.iterdump());v=self.get();self.assertEqual(v['proof_state'],'unbound');self.assertIsNone(v['snapshot']);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_oversized_report_does_not_expose_partial_review(self):
  self.f.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',('x'*270000,self.key));v=self.get();self.assertEqual(v['proof_state'],'unavailable');self.assertEqual(v['reason'],'RECORD_BUDGET');self.assertIsNone(v['snapshot'])
