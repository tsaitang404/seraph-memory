"""Actual read-only protocol history never leases work or repeats edits."""
import unittest
import test_mcp_entity_changes as fixtures
from seraph_platform.adjustment_entity_tasks import EntityChangeTasks

class EntityHistoryWireTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.EntityChangeWireTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=EntityChangeTasks(self.f.store);self.key=self.api.enqueue(self.f.agent,self.f.scope,assessment_job_id=self.h.h.h.key)['id']
 def args(self):return dict(job_id=self.key)
 def test_three_protocols_read_exact_native_effect_with_read_permission_only(self):
  f=self.f;self.api.run_one(f.worker,f.scope);f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read']);before=self.h.h.snapshot();values=[self.h.h.rpc('adjustment_entity_get',self.args(),version=v) for v in ('2025-11-25','2025-06-18','2025-03-26')];self.assertEqual(values,[values[0]]*3);self.assertTrue(values[0]['recorded_knowledge_changed']);self.assertFalse(values[0]['knowledge_changed']);self.assertEqual(values[0]['input_status'],'stale');self.assertNotIn('Renamed host',str(values));self.assertEqual(self.h.h.snapshot(),before)
 def test_pending_is_not_an_execution_success(self):
  value=self.h.h.rpc('adjustment_entity_get',self.args());self.assertEqual(value['result_state'],'not_saved');self.assertIsNone(value['recorded_knowledge_changed']);self.assertFalse(value['parent_reference_verified'])
 def test_output_cannot_claim_new_writes_or_wrong_task(self):
  name='adjustment_entity_get';original,description=self.h.h.service.tools[name];before=self.h.h.snapshot()
  for extra in ({'knowledge_changed':True},{'parent_reference_verified':True},{'result_state':'available'}):
   self.h.h.service.tools[name]=(lambda *a,**kw:{**original(*a,**kw),**extra},description)
   try:
    value=self.h.h.raw(name,self.args());self.assertTrue(value['isError']);self.assertEqual(value['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
   finally:self.h.h.service.tools[name]=(original,description)
  self.assertEqual(self.h.h.snapshot(),before)
 def test_catalog_declares_read_only_and_no_work_requirement(self):
  f=self.f;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read']);credential=self.h.h.service.authenticate('Bearer '+self.h.h.token);rows={r['name']:r for r in self.h.h.service.native_descriptors(credential,scope_id=f.scope)};self.assertTrue(rows['adjustment_entity_get']['annotations']['readOnlyHint']);self.assertNotIn('adjustment_entity_apply',rows)
 def test_parent_candidate_pages_match_across_protocols_without_verified_links(self):
  args=dict(parent_assessment_job_id=self.h.h.h.key);before=self.h.h.snapshot();values=[self.h.h.rpc('adjustment_entity_children_list',args,version=v) for v in ('2025-11-25','2025-06-18','2025-03-26')];self.assertEqual(values,[values[0]]*3);self.assertEqual([r['id'] for r in values[0]['items']],[self.key]);self.assertFalse(values[0]['relation_verified']);self.assertEqual(self.h.h.snapshot(),before)
 def test_forged_candidate_link_proof_is_rejected(self):
  name='adjustment_entity_children_list';original,description=self.h.h.service.tools[name]
  self.h.h.service.tools[name]=(lambda *a,**kw:{**original(*a,**kw),'relation_verified':True},description)
  try:
   value=self.h.h.raw(name,dict(parent_assessment_job_id=self.h.h.h.key));self.assertTrue(value['isError']);self.assertEqual(value['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
  finally:self.h.h.service.tools[name]=(original,description)
