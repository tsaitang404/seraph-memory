"""Candidate creation history is receipt-proven, never current verification proof."""
import json,unittest
import test_adjustment_knowledge_tasks as fixtures
from seraph_platform.adjustment_knowledge_views import AdjustmentKnowledgeViews
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate

class KnowledgeViewTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
  self.f=self.h.f;self.job=self.h.enqueue();self.api=AdjustmentKnowledgeViews(self.f.store)
 def get(self):
  value=self.api.get(self.f.agent,self.f.scope,self.job['id'])
  validate('adjustment_knowledge_get',value,arguments=dict(scope_id=self.f.scope,job_id=self.job['id']))
  return value
 def test_pending_and_completed_remain_read_only_and_do_not_prove_verification(self):
  pending=self.get();self.assertEqual(pending['result_state'],'not_saved');self.assertIsNone(pending['recorded_effects']);self.assertFalse(pending['parent_reference_verified'])
  self.h.api.run_one(self.f.worker,self.f.scope)
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read'])
  before=list(self.f.store.db.iterdump());value=self.get();self.assertEqual(before,list(self.f.store.db.iterdump()))
  self.assertEqual(value['result_state'],'available');self.assertEqual(value['recorded_state'],'candidates_created');self.assertEqual(value['input_status'],'stale');self.assertTrue(value['parent_reference_verified'])
  self.assertTrue(value['recorded_effects']['knowledge_changed']);self.assertTrue(value['recorded_effects']['independent_review_required']);self.assertFalse(value['recorded_effects']['confidence_transferred']);self.assertFalse(value['recorded_effects']['acceptance_changed'])
  self.assertFalse(value['knowledge_changed']);self.assertFalse(value['verification_completion_proven']);self.assertFalse(value['acceptance_changed'])
  self.assertEqual(value['items'][0]['review_status'],'needs_review');self.assertIsNone(value['items'][0]['confidence']);self.assertNotIn('corrected service',str(value))
 def test_forged_success_and_wrong_original_worker_hide_unproven_results(self):
  self.f.store.db.execute("UPDATE jobs SET state='succeeded',result_json='{}' WHERE id=?",(self.job['id'],))
  value=self.get();self.assertEqual(value['result_state'],'unavailable');self.assertFalse(value['parent_reference_verified']);self.assertEqual(value['items'],[])
 def test_reassigned_worker_cannot_adopt_original_receipt(self):
  self.h.api.run_one(self.f.worker,self.f.scope)
  self.f.store.db.execute('UPDATE jobs SET lease_owner=? WHERE id=?',(self.f.other_worker.principal_id,self.job['id']))
  self.assertEqual(self.get()['result_state'],'unavailable')
 def test_corrupted_payloads_are_bounded_and_do_not_leak_diagnostics(self):
  for raw,expected in [('x'*270000,'unavailable'),('{"schema":"future"}','unsupported'),('{','unavailable'),('{"schema":[]}','unavailable')]:
   self.f.store.db.execute('UPDATE jobs SET payload_json=?,error_code=? WHERE id=?',(raw,'Synthetic private diagnostic',self.job['id']))
   value=self.get();self.assertEqual(value['result_state'],expected);self.assertEqual(value['items'],[]);self.assertIsNone(value['recorded_effects']);self.assertEqual(value['task']['error_code'],'UNKNOWN_TASK_ERROR');self.assertNotIn('Synthetic private diagnostic',str(value))
 def test_known_recipe_mutation_is_integrity_failure(self):
  payload={**self.job['payload'],'recipe_digest':'0'*64}
  self.f.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',(json.dumps(payload),self.job['id']))
  value=self.get();self.assertEqual(value['reason'],'STAGE_INTEGRITY');self.assertFalse(value['parent_reference_verified'])
 def test_scope_kind_and_live_read_permission_checked(self):
  with self.assertRaises(PlatformError):self.api.get(self.f.agent,self.f.private,self.job['id'])
  with self.assertRaises(PlatformError):self.api.get(self.f.agent,self.f.scope,self.h.h.key)
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
  with self.assertRaises(PlatformError):self.get()
