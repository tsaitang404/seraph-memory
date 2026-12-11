"""Guarded policy eligibility of proven stored L3 is independent of its existence."""
import unittest
from unittest.mock import patch
import test_acceptance_operation_proof as fixtures
from seraph_platform.acceptance_eligibility import AcceptanceEligibility
from seraph_platform import PlatformError

class AcceptanceEligibilityTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AcceptanceOperationProofTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=AcceptanceEligibility(self.f.store)
 def get(self,aid=None):return self.api.get(self.f.agent,self.f.scope,aid or self.h.aid)
 def test_manual_old_l3_can_exist_without_meeting_current_automatic_policy(self):
  before=list(self.f.store.db.iterdump());v=self.get();self.assertEqual(v['acceptance_proof_state'],'verified');self.assertEqual(v['accepted_assertion_revision'],1);self.assertEqual(v['current_assertion_revision'],2);self.assertEqual(v['state'],'blocked');self.assertTrue(v['eligibility_checked']);self.assertFalse(v['guarded_policy_ready']);self.assertIn('CONFIDENCE_BELOW_THRESHOLD',v['reasons']);self.assertFalse(v['retrieval_acceptance_verified']);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_new_independent_promotion_passes_same_native_policy_without_writing(self):
  self.h.test_independent_review_auto_promotion_has_exact_new_native_acceptance();before=list(self.f.store.db.iterdump());v=self.get();self.assertEqual(v['state'],'qualified');self.assertEqual(v['accepted_assertion_revision'],2);self.assertTrue(v['guarded_policy_ready']);self.assertEqual(v['reasons'],[]);self.assertFalse(v['promotion_cause_proven']);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_withdrawn_decision_is_not_qualified_by_its_native_receipt(self):
  self.h.test_explicit_retraction_has_native_receipt_but_is_not_active_acceptance();v=self.get();self.assertEqual(v['state'],'blocked');self.assertIn('STORED_DECISION_NOT_ACCEPTED',v['reasons'])
 def test_absent_decision_does_not_invoke_policy_check(self):
  aid=self.h.unaccepted()
  with patch('seraph_platform.acceptance_eligibility.Promotion.check',side_effect=AssertionError('Must not check unproven target')):v=self.get(aid)
  self.assertEqual(v['state'],'not_checked');self.assertFalse(v['eligibility_checked']);self.assertIsNone(v['guarded_policy_ready']);self.assertEqual(v['reasons'],[])
 def test_policy_check_failure_is_unavailable_not_qualified_or_empty_success(self):
  with patch('seraph_platform.acceptance_eligibility.Promotion.check',side_effect=PlatformError('SYNTHETIC_UNAVAILABLE','Synthetic check failure')):v=self.get()
  self.assertEqual(v['state'],'unavailable');self.assertFalse(v['eligibility_checked']);self.assertIsNone(v['guarded_policy_ready'])
 def test_corrupt_acceptance_is_not_checked(self):
  self.f.store.db.execute("UPDATE acceptances SET status='disputed' WHERE assertion_id=?",(self.h.aid,));v=self.get();self.assertEqual(v['acceptance_proof_state'],'unavailable');self.assertEqual(v['state'],'not_checked');self.assertFalse(v['eligibility_checked'])
 def test_paused_automatic_promotion_is_separate_from_native_policy_readiness(self):
  from seraph_platform.promotion import Promotion
  self.h.test_independent_review_auto_promotion_has_exact_new_native_acceptance();api=Promotion(self.f.store);policy=api.policy_get(self.f.admin,self.f.scope)
  api.policy_configure(self.f.admin,self.f.scope,values={**policy['values'],'enabled':False},expected_revision=policy['revision'],reason='Synthetic automation pause',operation_id='eligibility-policy-pause')
  v=self.get();self.assertEqual(v['state'],'blocked');self.assertTrue(v['guarded_policy_ready']);self.assertFalse(v['automatic_promotion_enabled']);self.assertEqual(v['reasons'],['AUTOMATIC_PROMOTION_DISABLED'])
 def test_source_review_retraction_invalidates_current_policy_readiness(self):
  from seraph_platform.trust import EvidenceTrust
  self.h.test_independent_review_auto_promotion_has_exact_new_native_acceptance();trust=EvidenceTrust(self.f.store);ref=self.f.store.get_assertion(self.f.admin,self.f.scope,self.h.aid)['evidence'][0];source=trust.source_get(self.f.admin,self.f.scope,ref['source_id'])
  trust.source_attest(self.f.admin,self.f.scope,ref['source_id'],source_revision=ref['source_revision'],expected_attestation_revision=source['attestation_revision'],status='retracted',origin_family=source['origin_family'],origin_ref=source['origin_ref'],reason='Synthetic source retraction',operation_id='eligibility-source-retraction')
  before=list(self.f.store.db.iterdump());v=self.get();self.assertEqual(v['state'],'blocked');self.assertIn('INDEPENDENT_EVIDENCE_REQUIRED',v['reasons']);self.assertFalse(v['guarded_policy_ready']);self.assertEqual(before,list(self.f.store.db.iterdump()))
