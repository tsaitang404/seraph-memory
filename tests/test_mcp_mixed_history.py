"""Versioned mixed history over real local MCP is read-only and receipt-bound."""
import copy,unittest
from dataclasses import replace
import test_mcp_adjustment_knowledge as fixtures
from seraph_platform.adjustment_knowledge_tasks import AdjustmentKnowledgeTasks,MIXED_SCHEMA


class MixedHistoryWireTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeCandidateWireTests();self.h.prepare_options=dict(entity_patch=dict(description='This host runs a service.',add_tags=['production'],add_aliases=['Display host']),entity_meaning='equivalent',**getattr(self,'options',{}));self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.wire=self.h.h;self.api=AdjustmentKnowledgeTasks(self.f.store);self.job=self.api.enqueue(self.f.agent,self.f.scope,assessment_job_id=self.h.c.key)
 def get(self,version='2025-11-25'):return self.wire.rpc('adjustment_knowledge_get',dict(job_id=self.job['id']),version=version)
 def complete(self):return self.api.run_one(self.f.worker,self.f.scope)

 def test_three_protocols_show_exact_parts_with_read_only_credential(self):
  self.assertEqual(self.complete()['state'],'succeeded');self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);self.wire.service.credentials=tuple(replace(c,permissions=frozenset({'read'})) for c in self.wire.service.credentials)
  before=self.wire.snapshot();values=[self.get(v) for v in ('2025-11-25','2025-06-18','2025-03-26')];self.assertEqual(values,[values[0]]*3);v=values[0]
  self.assertEqual(v['schema'],'seraph.adjustment-knowledge-detail/2');self.assertEqual(v['task']['format'],MIXED_SCHEMA);self.assertEqual(v['recorded_state'],'completed');self.assertTrue(v['parent_reference_verified']);self.assertEqual(v['input_status'],'stale');self.assertFalse(v['recorded_effects']['candidate_creation_only']);self.assertTrue(v['recorded_effects']['entity_revisions_changed']);self.assertTrue(v['recorded_effects']['labels_changed']);self.assertTrue(v['recorded_effects']['aliases_changed']);self.assertEqual(v['items'][0]['confidence'],None);self.assertEqual(len(v['entity_items']),1)
  self.assertFalse(v['knowledge_changed']);self.assertFalse(v['model_called']);self.assertFalse(v['verification_completion_proven']);self.assertFalse(v['acceptance_changed']);self.assertNotIn('Display host',str(v));self.assertNotIn('This host runs a service.',str(v));self.assertEqual(before,self.wire.snapshot())

 def test_pending_does_not_claim_effects_and_children_identify_the_new_format(self):
  before=self.wire.snapshot();v=self.get();self.assertEqual(v['result_state'],'not_saved');self.assertFalse(v['parent_reference_verified']);self.assertEqual(v['entity_items'],[]);self.assertEqual(v['items'],[]);self.assertIsNone(v['recorded_effects'])
  children=self.wire.rpc('adjustment_knowledge_children_list',dict(parent_assessment_job_id=self.h.c.key));self.assertEqual(children['items'][0]['format'],MIXED_SCHEMA);self.assertFalse(children['relation_verified']);self.assertEqual(before,self.wire.snapshot())

 def test_held_native_transaction_is_not_reported_as_a_partial_metadata_write(self):
  case=MixedHistoryWireTests();case.options=dict(enabled=False);case.setUp();self.addCleanup(case.doCleanups);self.assertEqual(case.complete()['result']['state'],'held');before=case.wire.snapshot();v=case.get();self.assertEqual(v['recorded_state'],'held');self.assertEqual(v['entity_items'],[]);self.assertEqual(v['items'],[]);self.assertFalse(v['recorded_effects']['knowledge_changed']);self.assertFalse(v['recorded_effects']['entity_metadata_changed']);self.assertEqual(before,case.wire.snapshot())

 def test_wrong_original_worker_hides_both_effect_partitions(self):
  self.complete();self.f.store.db.execute('UPDATE jobs SET lease_owner=? WHERE id=?',(self.f.other_worker.principal_id,self.job['id']));before=self.wire.snapshot();v=self.get();self.assertEqual(v['result_state'],'unavailable');self.assertEqual(v['entity_items'],[]);self.assertEqual(v['items'],[]);self.assertIsNone(v['recorded_effects']);self.assertFalse(v['parent_reference_verified']);self.assertEqual(before,self.wire.snapshot())

 def test_returned_effect_forgery_is_rejected_without_changing_native_history(self):
  self.complete();name='adjustment_knowledge_get';original,description=self.wire.service.tools[name]
  for mutate in (lambda v:v.update(knowledge_changed=True),lambda v:v['recorded_effects'].update(candidate_creation_only=True),lambda v:v['recorded_effects'].update(labels_changed=False),lambda v:v['entity_items'][0].update(revision=100),lambda v:v['recorded_effects'].update(acceptance_changed=True)):
   before=self.wire.snapshot()
   def forged(*a,**kw):
    v=copy.deepcopy(original(*a,**kw));mutate(v);return v
   self.wire.service.tools[name]=(forged,description)
   try:
    result=self.wire.raw(name,dict(job_id=self.job['id']));self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(before,self.wire.snapshot())
   finally:self.wire.service.tools[name]=(original,description)

 def test_live_read_grants_and_scope_are_checked_before_history_access(self):
  self.complete();before=self.wire.snapshot();self.assertTrue(self.wire.raw('adjustment_knowledge_get',dict(job_id=self.job['id'],scope_id=self.f.private))['isError']);self.assertEqual(before,self.wire.snapshot())
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[]);before=self.wire.snapshot();self.assertTrue(self.wire.raw('adjustment_knowledge_get',dict(job_id=self.job['id']))['isError']);self.assertEqual(before,self.wire.snapshot())

 def test_known_corrupt_mixed_recipe_hides_results_without_private_diagnostics(self):
  self.complete();self.f.store.db.execute("UPDATE jobs SET payload_json=json_set(payload_json,'$.recipe_digest',?),error_code=? WHERE id=?",('0'*64,'Synthetic private diagnostic',self.job['id']))
  v=self.get();self.assertEqual(v['schema'],'seraph.adjustment-knowledge-detail/2');self.assertEqual(v['result_state'],'unavailable');self.assertEqual(v['entity_items'],[]);self.assertEqual(v['items'],[]);self.assertEqual(v['task']['error_code'],'UNKNOWN_TASK_ERROR');self.assertNotIn('Synthetic private diagnostic',str(v))

 def test_published_history_schema_retains_both_versions_and_read_ceiling(self):
  self.wire.service.credentials=tuple(replace(c,permissions=frozenset({'read'})) for c in self.wire.service.credentials);credential=self.wire.service.authenticate('Bearer '+self.wire.token);catalog={v['name']:v for v in self.wire.service.native_descriptors(credential,scope_id=self.f.scope)}
  self.assertIn('adjustment_knowledge_get',catalog);self.assertIn('adjustment_knowledge_children_list',catalog);self.assertNotIn('adjustment_knowledge_apply',catalog)
  variants=catalog['adjustment_knowledge_get']['outputSchema']['anyOf'];self.assertEqual([v['properties']['schema']['enum'][0] for v in variants],['seraph.adjustment-knowledge-detail/1','seraph.adjustment-knowledge-detail/2'])
