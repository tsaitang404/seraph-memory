"""Real authenticated current policy snapshots keep unknown and blocked distinct."""
import unittest
from unittest.mock import patch
import test_acceptance_eligibility as fixtures
from seraph_platform import PlatformError
from seraph_platform.client import ClientError
from seraph_platform.tool_outputs import validate

class AcceptanceEligibilityPublicTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AcceptanceEligibilityTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.aid=self.h.h.aid
 def get(self,aid=None):return self.h.h.h.client.call('acceptance_eligibility_get',dict(assertion_id=aid or self.aid))
 def test_current_read_of_old_stored_version_is_read_only_and_blocked_by_policy(self):
  before=list(self.f.store.db.iterdump());v=self.get();self.assertEqual(v['state'],'blocked');self.assertEqual(v['accepted_assertion_revision'],1);self.assertIn('CONFIDENCE_BELOW_THRESHOLD',v['reasons']);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_independently_promoted_version_qualifies_without_causal_claim(self):
  self.h.test_new_independent_promotion_passes_same_native_policy_without_writing();v=self.get();self.assertEqual(v['state'],'qualified');self.assertTrue(v['eligibility_checked']);self.assertFalse(v['promotion_cause_proven']);self.assertFalse(v['retrieval_acceptance_verified'])
 def test_paused_automation_and_native_readiness_are_separate(self):
  self.h.test_paused_automatic_promotion_is_separate_from_native_policy_readiness();v=self.get();self.assertEqual(v['state'],'blocked');self.assertTrue(v['guarded_policy_ready']);self.assertFalse(v['automatic_promotion_enabled'])
 def test_retracted_source_does_not_qualify(self):
  self.h.test_source_review_retraction_invalidates_current_policy_readiness();v=self.get();self.assertEqual(v['state'],'blocked');self.assertIn('INDEPENDENT_EVIDENCE_REQUIRED',v['reasons'])
 def test_absent_decision_and_unavailable_check_never_become_qualified(self):
  v=self.get(self.h.h.unaccepted());self.assertEqual(v['state'],'not_checked');self.assertFalse(v['eligibility_checked'])
  with patch('seraph_platform.acceptance_eligibility.Promotion.check',side_effect=PlatformError('SYNTHETIC_UNAVAILABLE','Synthetic unavailable')):v=self.get()
  self.assertEqual(v['state'],'unavailable');self.assertIsNone(v['guarded_policy_ready']);self.assertFalse(v['eligibility_checked'])
 def test_live_permission_scope_and_unknown_identity(self):
  with self.assertRaises(ClientError):self.get('unknown')
  with self.assertRaises(ClientError):self.h.h.h.client.call('acceptance_eligibility_get',dict(scope_id=self.f.private,assertion_id=self.aid))
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
  with self.assertRaises(ClientError):self.get()
 def test_closed_output_rejects_qualified_label_with_blockers(self):
  v=self.get();args=dict(scope_id=self.f.scope,assertion_id=self.aid)
  for patch in (dict(state='qualified'),dict(eligibility_checked=False),dict(guarded_policy_ready=True),dict(factual_truth_proven=True),dict(assertion_id='wrong')):
   with self.assertRaises(PlatformError):validate('acceptance_eligibility_get',{**v,**patch},arguments=args)
 def test_read_only_grant_can_check_without_work_or_accept(self):
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);before=list(self.f.store.db.iterdump());v=self.get();self.assertTrue(v['eligibility_checked']);self.assertEqual(before,list(self.f.store.db.iterdump()))
