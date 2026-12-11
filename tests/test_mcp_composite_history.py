"""Actual HTTP history packets never claim new writes or lease processing work."""
import unittest
from dataclasses import replace
import test_mcp_adjustment_composite as fixtures
from seraph_platform.adjustment_composite_tasks import AdjustmentCompositeTasks
from seraph_platform.adjustment_policy import EXECUTION_DEFAULTS

class CompositeHistoryWireTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CompositeWireTests();self.h.prepare_options=getattr(self,'prepare_options',{});self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=AdjustmentCompositeTasks(self.f.store);self.key=self.api.enqueue(self.f.agent,self.f.scope,assessment_job_id=self.h.c.key)['id']
 def get(self,version='2025-11-25'):return self.h.h.rpc('adjustment_composite_get',dict(job_id=self.key),version=version)
 def case(self,options):
  case=CompositeHistoryWireTests();case.prepare_options=options;case.setUp();self.addCleanup(case.doCleanups);return case
 def test_three_protocols_read_original_effect_with_read_only_credential(self):
  self.api.run_one(self.f.worker,self.f.scope);self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);self.h.h.service.credentials=tuple(replace(c,permissions=frozenset({'read'})) for c in self.h.h.service.credentials);before=self.h.h.snapshot();values=[self.get(v) for v in ('2025-11-25','2025-06-18','2025-03-26')];self.assertEqual(values,[values[0]]*3);v=values[0];self.assertEqual(v['recorded_state'],'completed');self.assertTrue(all(v['recorded_effects'].values()));self.assertEqual(v['input_status'],'stale');self.assertTrue(v['parent_reference_verified']);self.assertFalse(v['knowledge_changed']);self.assertNotIn('Renamed host',str(v));self.assertNotIn('Display host',str(v));self.assertEqual(before,self.h.h.snapshot())
 def test_pending_task_does_not_claim_native_completion(self):
  before=self.h.h.snapshot();v=self.get();self.assertEqual(v['result_state'],'not_saved');self.assertIsNone(v['recorded_state']);self.assertIsNone(v['recorded_effects']);self.assertFalse(v['parent_reference_verified']);self.assertEqual(before,self.h.h.snapshot())
 def test_output_cannot_claim_new_writes_wrong_job_or_unproven_effect(self):
  name='adjustment_composite_get';original,description=self.h.h.service.tools[name];before=self.h.h.snapshot()
  for mutate in (lambda v:v.update(knowledge_changed=True),lambda v:v.update(parent_reference_verified=True),lambda v:v.update(result_state='available'),lambda v:v['task'].update(id='wrong-job'),lambda v:v.update(recorded_effects=dict(knowledge_changed=True,labels_changed=True,aliases_changed=True))):
   def forged(*a,**kw):v=original(*a,**kw);mutate(v);return v
   self.h.h.service.tools[name]=(forged,description)
   try:
    v=self.h.h.raw(name,dict(job_id=self.key));self.assertTrue(v['isError']);self.assertEqual(v['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
   finally:self.h.h.service.tools[name]=(original,description)
  self.assertEqual(before,self.h.h.snapshot())
 def test_read_only_catalog_includes_history_without_execution_controls(self):
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);credential=self.h.h.service.authenticate('Bearer '+self.h.h.token);rows={r['name']:r for r in self.h.h.service.native_descriptors(credential,scope_id=self.f.scope)};self.assertTrue(rows['adjustment_composite_get']['annotations']['readOnlyHint']);self.assertNotIn('adjustment_composite_apply',rows);self.assertNotIn('adjustment_composite_preview',rows);caps=self.h.h.rpc('memory_capabilities')
  for group in ('L2','L3'):self.assertIn('adjustment_composite_get',{r['name'] for r in caps['groups'][group]})
 def test_native_held_result_is_distinct_from_completed_without_changes(self):
  held=self.case(dict(execution_rules=dict(EXECUTION_DEFAULTS,auto_aliases=False)));held.api.run_one(held.f.worker,held.f.scope);value=held.get();self.assertEqual(value['result_state'],'available');self.assertEqual(value['recorded_state'],'held');self.assertFalse(any(value['recorded_effects'].values()));self.assertEqual(value['items'],[])
  unchanged=self.case(dict(metadata_patch={}));unchanged.api.run_one(unchanged.f.worker,unchanged.f.scope);value=unchanged.get();self.assertEqual(value['recorded_state'],'completed');self.assertEqual(value['input_status'],'current');self.assertFalse(any(value['recorded_effects'].values()));self.assertEqual(value['items'],[])
 def test_metadata_only_effect_does_not_claim_entity_change(self):
  labels=self.case(dict(metadata_patch=dict(add_tags=['production'],add_aliases=['Display host'])));labels.api.run_one(labels.f.worker,labels.f.scope);value=labels.get();self.assertEqual(value['recorded_effects'],dict(knowledge_changed=False,labels_changed=True,aliases_changed=True));self.assertFalse(value['items'][0]['changed']);self.assertEqual(value['items'][0]['revision'],2)

 def test_parent_candidates_page_identically_without_proving_effects(self):
  args=dict(parent_assessment_job_id=self.h.c.key);before=self.h.h.snapshot();values=[self.h.h.rpc('adjustment_composite_children_list',args,version=v) for v in ('2025-11-25','2025-06-18','2025-03-26')];self.assertEqual(values,[values[0]]*3);self.assertEqual([r['id'] for r in values[0]['items']],[self.key]);self.assertFalse(values[0]['relation_verified']);self.assertFalse(values[0]['complete_graph_proven']);self.assertEqual(before,self.h.h.snapshot())
 def test_candidate_page_cannot_claim_verified_parent_link(self):
  name='adjustment_composite_children_list';original,description=self.h.h.service.tools[name]
  self.h.h.service.tools[name]=(lambda *a,**kw:{**original(*a,**kw),'relation_verified':True},description)
  try:
   result=self.h.h.raw(name,dict(parent_assessment_job_id=self.h.c.key));self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
  finally:self.h.h.service.tools[name]=(original,description)
