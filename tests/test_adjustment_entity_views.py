"""Native history survives stale input but never claims a current write permit."""
import unittest
import test_adjustment_entity_tasks as fixtures
from seraph_platform.adjustment_entity_views import EntityChangeViews
from seraph_platform.tool_outputs import validate
from seraph_platform import PlatformError

class EntityViewTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.EntityTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.job=self.h.enqueue();self.api=EntityChangeViews(self.f.store)
 def get(self):
  v=self.api.get(self.f.agent,self.f.scope,self.job['id']);validate('adjustment_entity_get',v,arguments=dict(scope_id=self.f.scope,job_id=self.job['id']));return v
 def test_pending_then_real_history_is_read_only_and_stale_after_own_edit(self):
  self.assertEqual(self.get()['result_state'],'not_saved');self.h.api.run_one(self.f.worker,self.f.scope);self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);before=list(self.f.store.db.iterdump());v=self.get();self.assertEqual(v['result_state'],'available');self.assertEqual(v['input_status'],'stale');self.assertTrue(v['recorded_knowledge_changed']);self.assertFalse(v['knowledge_changed']);self.assertTrue(v['parent_reference_verified']);self.assertNotIn('Renamed host',str(v));self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_forged_success_and_corrupt_result_hide_effects(self):
  self.f.store.db.execute("UPDATE jobs SET state='succeeded',result_json='{}' WHERE id=?",(self.job['id'],));v=self.get();self.assertEqual(v['result_state'],'unavailable');self.assertIsNone(v['recorded_knowledge_changed']);self.assertIsNone(v['parent_assessment_job_id'])
 def test_oversized_and_unknown_formats_preserve_metadata(self):
  f=self.f
  for raw,state in [('x'*270000,'unavailable'),('{"schema":"old"}','unsupported')]:
   f.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',(raw,self.job['id']));v=self.get();self.assertEqual(v['result_state'],state);self.assertEqual(v['task']['id'],self.job['id']);self.assertEqual(v['items'],[])
 def test_wrong_scope_and_revoked_read_fail(self):
  with self.assertRaises(PlatformError):self.api.get(self.f.agent,self.f.private,self.job['id'])
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
  with self.assertRaises(PlatformError):self.get()
