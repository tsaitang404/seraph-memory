"""Native candidate history is distinct from current routing permission."""
import unittest
from unittest.mock import patch
from contextlib import closing
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.coalescence_candidate_inspection import CoalescenceCandidateInspection
import test_assertion_coalescence_candidates as fixtures

class CandidateInspectionTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoalescenceCandidateTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.scope=self.h.scope;self.result=self.h.create();self.api=CoalescenceCandidateInspection(self.store)
 def inspect(self,**changes):return self.api.inspect(self.admin,self.scope,**(dict(operation_id='native-coalescence-candidate')|changes))
 def test_verified_history_current_support_and_reopen_are_read_only_not_authorization(self):
  before=self.h.h.f.snapshot();value=self.inspect();self.assertTrue(value['native_candidate_verified']);self.assertTrue(value['all_original_support_active']);self.assertEqual(value['current_blockers'],[]);self.assertFalse(value['canonical_routing_authorized']);self.assertTrue(value['review_revalidation_required']);self.assertEqual(before,self.h.h.f.snapshot())
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as other:self.assertEqual(value,CoalescenceCandidateInspection(other).inspect(self.admin,self.scope,operation_id='native-coalescence-candidate'))
 def test_wrong_actor_scope_and_exact_operation_are_not_disclosed(self):
  before=self.h.h.f.snapshot()
  with self.assertRaises(PlatformError):self.api.inspect(self.h.h.f.f.agent,self.scope,operation_id='native-coalescence-candidate')
  with self.assertRaises(PlatformError):self.inspect(operation_id=' native-coalescence-candidate')
  with self.assertRaises(PlatformError):self.inspect(operation_id='missing-candidate')
  self.assertEqual(before,self.h.h.f.snapshot())
 def test_complete_receipt_budget_preflight_refuses_before_decode(self):
  before=self.h.h.f.snapshot()
  with patch('seraph_platform.coalescence_candidate_inspection.MAX_BYTES',1),self.assertRaises(PlatformError) as caught:self.inspect()
  self.assertEqual(caught.exception.code,'COALESCENCE_CANDIDATE_LIMIT');self.assertEqual(before,self.h.h.f.snapshot())
 def test_ordinary_preparation_receipt_is_not_a_native_candidate(self):
  before=self.h.h.f.snapshot()
  with self.assertRaises(PlatformError) as caught:self.inspect(operation_id=self.h.h.h.h.receipt['operation_id'])
  self.assertEqual(caught.exception.code,'COALESCENCE_CANDIDATE_UNPROVEN');self.assertEqual(before,self.h.h.f.snapshot())
 def test_dropped_native_receipt_guard_prevents_history_verification(self):
  self.store.db.execute('DROP TRIGGER immutable_operations_update');before=self.h.h.f.snapshot()
  with self.assertRaises(PlatformError):self.inspect()
  self.assertEqual(before,self.h.h.f.snapshot())
 def test_writer_snapshot_cannot_be_used_as_independent_audit(self):
  before=self.h.h.f.snapshot()
  with self.store.transaction(),self.assertRaises(PlatformError) as caught:self.inspect()
  self.assertEqual(caught.exception.code,'COALESCENCE_CANDIDATE_CONTEXT');self.assertEqual(before,self.h.h.f.snapshot())

 def test_original_root_withdrawal_changes_current_support_without_erasing_history(self):
  root=self.result['submission_inputs']['registration_plan']['registrations'][0]['root_ids'][0];workspace=self.store._admin(self.admin)['workspace_id'];operation='inspection-synthetic-root-stop'
  def effect():
   self.store.db.execute('INSERT INTO evidence_contribution_withdrawals VALUES (?,?,?,?,?,?,?,?)',(root,workspace,self.scope,self.admin.principal_id,operation,'0'*64,'Synthetic audit root withdrawal',float(self.store.clock())))
   return dict(fixture_only=True)
  self.store._command(self.admin,self.scope,'accept',operation,'synthetic.inspection-root-stop',{},effect);before=self.h.h.f.snapshot();value=self.inspect();self.assertTrue(value['native_candidate_verified']);self.assertFalse(value['all_original_support_active']);self.assertIn('CANDIDATE_ORIGINAL_SUPPORT_CHANGED',value['current_blockers']);self.assertFalse(value['canonical_routing_authorized']);self.assertEqual(before,self.h.h.f.snapshot())
 def test_corrupted_candidate_result_is_not_authenticated_by_request_digest(self):
  import json
  from seraph_platform.core import encode
  trigger=self.store.db.execute("SELECT sql FROM sqlite_master WHERE name='immutable_operations_update'").fetchone()[0];row=self.store.db.execute("SELECT result_json FROM operations WHERE operation_id='native-coalescence-candidate'").fetchone();value=json.loads(row[0]);value['revision']=3
  with self.store.transaction():
   self.store.db.execute('DROP TRIGGER immutable_operations_update');self.store.db.execute("UPDATE operations SET result_json=? WHERE operation_id='native-coalescence-candidate'",(encode(value),));self.store.db.execute(trigger)
  before=self.h.h.f.snapshot()
  with self.assertRaises(PlatformError) as caught:self.inspect()
  self.assertEqual(caught.exception.code,'COALESCENCE_CANDIDATE_UNPROVEN');self.assertEqual(before,self.h.h.f.snapshot())
 def test_new_contribution_after_candidate_requires_fresh_adoption_review(self):
  from seraph_platform.evidence_contributions import EvidenceContributions
  group=self.result['submission_inputs']['registration_plan']['registrations'][0];target=self.result['assertion_id'];version=self.result['revision'];operation='inspection-extra-contribution'
  def effect():
   EvidenceContributions(self.store)._record(self.admin,self.scope,target,version,group['source_id'],group['source_revision'],operation_id=operation,kind='assertion.revise',edge_added=False)
   return dict(assertion_id=target,revision=version)
  self.store._command(self.admin,self.scope,'write',operation,'assertion.revise',{},effect);before=self.h.h.f.snapshot();value=self.inspect();self.assertTrue(value['native_candidate_verified']);self.assertIn('CANDIDATE_SUPPORT_INVENTORY_CHANGED',value['current_blockers']);self.assertFalse(value['canonical_routing_authorized']);self.assertEqual(before,self.h.h.f.snapshot())
