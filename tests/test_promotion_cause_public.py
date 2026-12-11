"""Authenticated native transaction linkage stays separate from current truth."""
import unittest
from unittest.mock import patch
import test_promotion_review_binding as fixtures
from seraph_platform import PlatformError
from seraph_platform.client import ClientError
from seraph_platform.tool_outputs import validate

class PromotionCausePublicTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.PromotionReviewBindingTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.h.complete();self.key=self.h.result['job_id']
 def get(self,key=None):return self.h.h.client.call('promotion_cause_get',dict(job_id=key or self.key))
 def test_exact_cause_is_read_only_and_not_eligibility_or_complete_graph(self):
  before=list(self.f.store.db.iterdump());v=self.get();self.assertEqual(v['proof_state'],'verified');self.assertTrue(v['link']['causal_binding_verified']);self.assertEqual(v['link']['assertion_revision'],2);self.assertFalse(v['current_eligibility_checked']);self.assertFalse(v['complete_graph_proven']);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_advisory_parent_does_not_claim_causal_assessment(self):
  key=self.h.h.candidate['items'][0]['verification_job_id'];v=self.get(key);self.assertEqual(v['proof_state'],'not_applied');self.assertIsNone(v['link'])
 def test_later_manual_decision_is_not_relabelled_as_this_reports_cause(self):
  v=self.get();self.f.store.accept(self.f.admin,self.f.scope,self.h.aid,assertion_revision=2,expected_assertion_revision=2,expected_acceptance_revision=v['link']['acceptance_revision'],reason='Synthetic later manual choice',operation_id='public-later-manual-choice')
  value=self.get();self.assertEqual(value['proof_state'],'not_proven');self.assertIsNone(value['link'])
 def test_tampered_promotion_record_returns_unavailable_without_partial_link(self):
  self.h.corrupt_promotion_report()
  self.key=self.h.result['job_id'];v=self.get();self.assertEqual(v['proof_state'],'unavailable');self.assertIsNone(v['link'])
 def test_read_only_grant_is_sufficient_and_revocation_is_live(self):
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);self.assertEqual(self.get()['proof_state'],'verified')
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
  with self.assertRaises(ClientError):self.get()
 def test_scope_and_unknown_identity_do_not_expose_link(self):
  with self.assertRaises(ClientError):self.get('unknown')
  with self.assertRaises(ClientError):self.h.h.client.call('promotion_cause_get',dict(scope_id=self.f.private,job_id=self.key))
 def test_output_cannot_claim_truth_current_eligibility_or_other_task(self):
  v=self.get();args=dict(scope_id=self.f.scope,job_id=self.key)
  for patch in (dict(current_eligibility_checked=True),dict(complete_graph_proven=True),dict(factual_truth_proven=True),dict(job_id='wrong'),dict(link=None)):
   with self.assertRaises(PlatformError):validate('promotion_cause_get',{**v,**patch},arguments=args)

 def test_legacy_automatic_decision_is_not_a_new_causal_proof(self):
  h=fixtures.PromotionReviewBindingTests();h.setUp();self.addCleanup(h.doCleanups)
  with patch('seraph_platform.promotion_review_binding.bind',return_value=None):h.complete()
  before=list(h.f.store.db.iterdump());v=h.h.client.call('promotion_cause_get',dict(job_id=h.result['job_id']));self.assertEqual(v['proof_state'],'not_proven');self.assertIsNone(v['link']);self.assertEqual(before,list(h.f.store.db.iterdump()))
 def test_unsaved_initial_report_is_distinct_from_unavailable_proof(self):
  import test_initial_verification_consumer as initial
  h=initial.InitialVerificationConsumerTests();h.setUp();self.addCleanup(h.doCleanups)
  v=h.client.call('promotion_cause_get',dict(job_id=h.task['id']));self.assertEqual(v['proof_state'],'not_saved');self.assertIsNone(v['link'])
