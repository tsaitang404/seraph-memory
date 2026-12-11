"""Read-only historical metadata authenticates effects independently of freshness."""
import json,unittest
import test_adjustment_composite_tasks as fixtures
from seraph_platform.adjustment_composite_views import AdjustmentCompositeViews
from seraph_platform.adjustment_policy import EXECUTION_DEFAULTS
from seraph_platform.tool_outputs import validate
from seraph_platform import PlatformError

class CompositeViewTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CompositeTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.job=self.h.enqueue();self.api=AdjustmentCompositeViews(self.f.store)
 def get(self):
  value=self.api.get(self.f.agent,self.f.scope,self.job['id']);validate('adjustment_composite_get',value,arguments=dict(scope_id=self.f.scope,job_id=self.job['id']));return value
 def test_pending_is_unverified_and_real_history_is_read_only_after_own_edit(self):
  v=self.get();self.assertEqual(v['result_state'],'not_saved');self.assertIsNone(v['recorded_effects']);self.assertIsNone(v['recorded_state']);self.assertFalse(v['parent_reference_verified']);self.h.api.run_one(self.f.worker,self.f.scope);self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);before=list(self.f.store.db.iterdump());v=self.get();self.assertEqual(v['result_state'],'available');self.assertEqual(v['input_status'],'stale');self.assertEqual(v['recorded_state'],'completed');self.assertTrue(all(v['recorded_effects'].values()));self.assertTrue(v['parent_reference_verified']);self.assertFalse(v['knowledge_changed']);self.assertNotIn('Renamed host',str(v));self.assertNotIn('Display host',str(v));self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_forged_queue_success_is_not_an_original_effect(self):
  self.f.store.db.execute("UPDATE jobs SET state='succeeded',result_json='{}' WHERE id=?",(self.job['id'],));v=self.get();self.assertEqual(v['result_state'],'unavailable');self.assertIsNone(v['recorded_effects']);self.assertIsNone(v['parent_assessment_job_id']);self.assertFalse(v['parent_reference_verified'])
 def test_oversized_unknown_and_malformed_payloads_preserve_metadata(self):
  for raw,state in [('x'*270000,'unavailable'),('{"schema":"future"}','unsupported'),('{','unavailable'),('{"schema":[]}','unavailable')]:
   self.f.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',(raw,self.job['id']));v=self.get();self.assertEqual(v['result_state'],state);self.assertEqual(v['task']['id'],self.job['id']);self.assertEqual(v['items'],[])
 def test_known_recipe_corruption_is_unavailable_not_unsupported(self):
  p=dict(self.job['payload'],recipe_digest='0'*64);self.f.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',(json.dumps(p),self.job['id']));v=self.get();self.assertEqual(v['result_state'],'unavailable');self.assertEqual(v['reason'],'STAGE_INTEGRITY')
 def test_unknown_error_text_is_never_returned(self):
  self.f.store.db.execute('UPDATE jobs SET error_code=? WHERE id=?',('Synthetic private diagnostic',self.job['id']));v=self.get();self.assertEqual(v['task']['error_code'],'UNKNOWN_TASK_ERROR');self.assertNotIn('Synthetic private diagnostic',str(v))
 def test_wrong_scope_kind_or_revoked_read_never_returns_history(self):
  with self.assertRaises(PlatformError):self.api.get(self.f.agent,self.f.private,self.job['id'])
  with self.assertRaises(PlatformError):self.api.get(self.f.agent,self.f.scope,self.h.h.key)
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
  with self.assertRaises(PlatformError):self.get()

 def test_structurally_valid_replaced_job_result_cannot_override_immutable_receipt(self):
  self.h.api.run_one(self.f.worker,self.f.scope);saved=self.h.api.get(self.f.agent,self.f.scope,self.job['id'])['result'];forged={**saved,'items':[],'knowledge_changed':False,'labels_changed':False,'aliases_changed':False};self.f.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',(json.dumps(forged),self.job['id']));v=self.get();self.assertEqual(v['result_state'],'unavailable');self.assertIsNone(v['recorded_effects'])
 def test_reassigned_lease_owner_cannot_claim_someone_elses_native_receipt(self):
  self.h.api.run_one(self.f.worker,self.f.scope);self.f.store.db.execute('UPDATE jobs SET lease_owner=? WHERE id=?',(self.f.other_worker.principal_id,self.job['id']));v=self.get();self.assertEqual(v['result_state'],'unavailable');self.assertFalse(v['parent_reference_verified'])
