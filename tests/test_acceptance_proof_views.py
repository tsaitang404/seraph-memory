"""Real authenticated bounded L3 record proof is distinct from effective eligibility."""
import unittest
from unittest.mock import patch
import test_acceptance_operation_proof as fixtures
from seraph_platform import PlatformError
from seraph_platform.client import ClientError
from seraph_platform.tool_outputs import validate

class AcceptanceProofViewTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AcceptanceOperationProofTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.aid=self.h.aid
 def get(self,aid=None):return self.h.h.client.call('acceptance_proof_get',dict(assertion_id=aid or self.aid))
 def test_old_accepted_version_proof_is_read_only_and_not_effective_eligibility(self):
  before=list(self.f.store.db.iterdump());v=self.get();self.assertEqual(v['proof_state'],'verified');self.assertEqual(v['accepted_assertion_revision'],1);self.assertEqual(v['current_assertion_revision'],2);self.assertFalse(v['accepted_version_is_current']);self.assertFalse(v['effective_acceptance_checked']);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_new_independent_promotion_has_new_proof(self):
  self.h.test_independent_review_auto_promotion_has_exact_new_native_acceptance();v=self.get();self.assertEqual(v['accepted_assertion_revision'],2);self.assertTrue(v['accepted_version_is_current']);self.assertFalse(v['factual_truth_proven'])
 def test_retraction_is_proven_without_claiming_active_acceptance(self):
  self.h.test_explicit_retraction_has_native_receipt_but_is_not_active_acceptance();v=self.get();self.assertTrue(v['acceptance_operation_verified']);self.assertEqual(v['status'],'retracted')
 def test_absent_decision_remains_distinct_from_lookup_failure(self):
  v=self.get(self.h.unaccepted());self.assertEqual(v['proof_state'],'not_recorded');self.assertIsNone(v['status'])
 def test_corrupt_head_returns_no_partial_decision(self):
  self.f.store.db.execute("UPDATE acceptances SET status='disputed' WHERE assertion_id=?",(self.aid,));v=self.get();self.assertEqual(v['proof_state'],'unavailable');self.assertIsNone(v['status']);self.assertFalse(v['acceptance_operation_verified'])
 def test_over_budget_is_not_reported_as_absent_or_legacy(self):
  with patch('seraph_platform.acceptance_operation_proof.MAX_REVISION_CANDIDATES',1):v=self.get()
  self.assertEqual(v['proof_state'],'unavailable');self.assertEqual(v['reason'],'RECORD_BUDGET')
 def test_live_permission_and_unknown_identity(self):
  with self.assertRaises(ClientError):self.get('unknown')
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
  with self.assertRaises(ClientError):self.get()
 def test_output_cannot_claim_eligibility_or_mismatch_versions(self):
  v=self.get();args=dict(scope_id=self.f.scope,assertion_id=self.aid)
  for patch in (dict(effective_acceptance_checked=True),dict(factual_truth_proven=True),dict(accepted_version_is_current=True),dict(acceptance_operation_verified=False),dict(assertion_id='wrong')):
   with self.assertRaises(PlatformError):validate('acceptance_proof_get',{**v,**patch},arguments=args)
 def test_legacy_import_stays_unbound_over_http_without_backfill(self):
  self.h.test_legacy_history_without_command_receipt_is_not_backfilled()
  aid=self.f.store.db.execute("SELECT assertion_id FROM acceptance_history WHERE operation_id='legacy-imported-acceptance'").fetchone()[0]
  before=list(self.f.store.db.iterdump());v=self.get(aid);self.assertEqual(v['proof_state'],'unbound');self.assertIsNone(v['status']);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_another_scope_cannot_reuse_known_assertion_identity(self):
  with self.assertRaises(ClientError):self.h.h.client.call('acceptance_proof_get',dict(scope_id=self.f.private,assertion_id=self.aid))
