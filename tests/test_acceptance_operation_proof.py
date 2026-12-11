"""Current stored L3 operation proof does not turn acceptance into factual truth."""
import unittest
from unittest.mock import patch
import test_adjustment_knowledge_verification_flow as fixtures
from seraph_platform.acceptance_operation_proof import inspect
from seraph_platform.verification_consumer import AdjudicationConsumer
from seraph_platform import PlatformError

class AcceptanceOperationProofTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeCandidateVerificationFlowTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.aid=self.h.aid
 def proof(self):
  with self.f.store.transaction(read_only=True):return inspect(self.f.store,self.f.scope,self.aid)
 def test_old_l3_native_receipt_remains_proven_while_new_candidate_waits(self):
  before=list(self.f.store.db.iterdump());v=self.proof();self.assertEqual(v['proof_state'],'verified');self.assertEqual(v['accepted_assertion_revision'],1);self.assertEqual(v['current_assertion_revision'],2);self.assertFalse(v['accepted_version_is_current']);self.assertFalse(v['effective_acceptance_checked']);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_independent_review_auto_promotion_has_exact_new_native_acceptance(self):
  self.h.proposal();self.h.allow_adjudication();AdjudicationConsumer(self.h.client,self.h.evaluator()).run_once()
  v=self.proof();self.assertTrue(v['acceptance_operation_verified']);self.assertEqual(v['accepted_assertion_revision'],2);self.assertTrue(v['accepted_version_is_current']);self.assertFalse(v['factual_truth_proven'])
 def test_explicit_retraction_has_native_receipt_but_is_not_active_acceptance(self):
  old=self.proof();self.f.store.accept(self.f.admin,self.f.scope,self.aid,assertion_revision=1,expected_assertion_revision=2,expected_acceptance_revision=old['acceptance_revision'],status='retracted',reason='Synthetic explicit withdrawal',operation_id='proof-retract')
  v=self.proof();self.assertEqual(v['status'],'retracted');self.assertTrue(v['acceptance_operation_verified']);self.assertFalse(v['accepted_version_is_current'])
 def test_head_status_tampering_is_not_proven(self):
  self.f.store.db.execute("UPDATE acceptances SET status='disputed' WHERE assertion_id=?",(self.aid,))
  with self.assertRaises(PlatformError):self.proof()
 def test_proof_window_is_explicitly_bounded_not_silently_unbound(self):
  with patch('seraph_platform.acceptance_operation_proof.MAX_REVISION_CANDIDATES',1):
   with self.assertRaises(PlatformError) as error:self.proof()
  self.assertEqual(error.exception.code,'ACCEPTANCE_INPUT_LIMIT')
 def unaccepted(self):
  ref=self.f.store.get_assertion(self.f.admin,self.f.scope,self.aid)['evidence'][0]
  return self.f.store.create_assertion(self.f.admin,self.f.scope,body={'text':'Synthetic assertion without L3 decision'},source_id=ref['source_id'],source_revision=ref['source_revision'],operation_id='proof-unaccepted-assertion')['assertion_id']
 def test_no_recorded_acceptance_is_not_missing_or_failed_proof(self):
  aid=self.unaccepted();before=list(self.f.store.db.iterdump())
  with self.f.store.transaction(read_only=True):v=inspect(self.f.store,self.f.scope,aid)
  self.assertEqual(v['proof_state'],'not_recorded');self.assertFalse(v['acceptance_operation_verified']);self.assertIsNone(v['status']);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_legacy_history_without_command_receipt_is_not_backfilled(self):
  aid=self.unaccepted()
  self.f.store.db.execute('INSERT INTO acceptance_history VALUES (?,?,?,?,?,?,?,?,?)',(aid,self.f.scope,1,1,'accepted','Synthetic legacy import',self.f.admin.principal_id,'legacy-imported-acceptance',self.f.clock.now))
  self.f.store.db.execute('INSERT INTO acceptances VALUES (?,?,?,?,?)',(aid,self.f.scope,1,1,'accepted'))
  before=list(self.f.store.db.iterdump())
  with self.f.store.transaction(read_only=True):v=inspect(self.f.store,self.f.scope,aid)
  self.assertEqual(v['proof_state'],'unbound');self.assertFalse(v['acceptance_operation_verified']);self.assertIsNone(v['status']);self.assertEqual(before,list(self.f.store.db.iterdump()))
