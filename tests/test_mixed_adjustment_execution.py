"""Combined low-impact patches commit two independent revisions atomically."""
import unittest,copy,unicodedata
from unittest.mock import patch
import test_adjustment_execution as fixtures
from seraph_platform import PlatformError
from seraph_platform.knowledge_views import KnowledgeViews
from seraph_platform.worker import PipelineWorker
from seraph_platform.tool_outputs import validate

class MixedAdjustmentTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentExecutionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def build(self,**kw):self.h.build(tag_additions=['host'],initial_tags=['production'],mixed=True,**kw)
 def tags(self):return KnowledgeViews(self.f.store).tags_get(self.f.agent,self.f.scope,entity_id=self.h.entities[0])
 def test_combined_patch_reports_both_independent_native_revisions_and_replays(self):
  self.build();value=self.h.preview();item=value['items'][0];self.assertTrue(item['description_change']);self.assertTrue(item['tag_change']['changed']);self.assertEqual(item['target']['revision'],2)
  result=self.h.apply(preview=value);self.assertTrue(result['knowledge_changed']);self.assertTrue(result['labels_changed']);self.assertEqual(result['schema'],'seraph.adjustment-execution-result/4');self.assertEqual(result['items'][0]['revision'],3);self.assertEqual(result['items'][0]['tag_change']['revision'],2);self.assertEqual(self.tags()['tags'],['host','production'])
  before=list(self.f.store.db.iterdump());self.assertEqual(self.h.apply(preview=value),result);self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_description_failure_after_tags_rolls_back_both_and_all_receipts(self):
  self.build();value=self.h.preview();f=self.f;before=list(f.store.db.iterdump());native=f.store.revise_entity
  def interrupted(*args,**kw):native(*args,**kw);raise RuntimeError('Synthetic description interruption after tag append')
  with patch.object(f.store,'revise_entity',side_effect=interrupted),self.assertRaises(RuntimeError):self.h.apply(preview=value)
  self.assertEqual(list(f.store.db.iterdump()),before);self.assertTrue(self.h.apply(preview=value)['labels_changed'])
 def test_tags_failure_never_leaves_a_description_only_change(self):
  self.build();value=self.h.preview();f=self.f;before=list(f.store.db.iterdump());native=KnowledgeViews.tags_append
  def interrupted(*args,**kw):native(*args,**kw);raise RuntimeError('Synthetic tag interruption')
  with patch.object(KnowledgeViews,'tags_append',side_effect=interrupted,autospec=True),self.assertRaises(RuntimeError):self.h.apply(preview=value)
  self.assertEqual(list(f.store.db.iterdump()),before)
 def test_either_disabled_action_holds_the_entire_patch(self):
  self.build(description_enabled=False);value=self.h.preview();self.assertEqual(value['items'][0]['reason'],'ACTION_DISABLED');result=self.h.apply(preview=value);self.assertFalse(result['knowledge_changed']);self.assertFalse(result['labels_changed']);self.assertEqual(self.tags()['revision'],1)
 def test_tag_capacity_failure_holds_description_as_well(self):
  self.h.build(tag_additions=['new'],initial_tags=['label'+str(i) for i in range(32)],mixed=True);value=self.h.preview();self.assertEqual(value['items'][0]['reason'],'TAG_CAPACITY_OR_FORMAT');result=self.h.apply(preview=value);self.assertFalse(result['knowledge_changed']);self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.h.entities[0])['current_revision'],2)
 def test_canonical_noop_tag_part_allows_only_actual_description_revision(self):
  raw='\u03aa\u0315\u0300';stored=unicodedata.normalize('NFKC',raw).casefold();other=unicodedata.normalize('NFKC',stored).casefold()
  self.h.build(tag_additions=[other],initial_tags=[raw],mixed=True);value=self.h.preview();self.assertTrue(value['items'][0]['description_change']);self.assertFalse(value['items'][0]['tag_change']['changed']);self.assertEqual(value['items'][0]['action'],'apply')
  result=self.h.apply(preview=value);self.assertTrue(result['knowledge_changed']);self.assertFalse(result['labels_changed']);self.assertEqual(self.tags()['revision'],1);self.assertEqual(self.tags()['tags'],[stored])
 def test_l3_accept_permission_failure_rolls_back_preceding_tag_effect(self):
  self.build(accepted=True);f=self.f;value=self.h.preview();before=list(f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.h.apply(preview=value)
  self.assertEqual(list(f.store.db.iterdump()),before)
 def test_interleaved_tag_rewrite_during_description_prevents_commit(self):
  self.build();value=self.h.preview();f=self.f;before=list(f.store.db.iterdump());native=f.store.revise_entity
  def unexpected(*args,**kw):
   result=native(*args,**kw);KnowledgeViews(f.store).tags_set(f.agent,f.scope,entity_id=self.h.entities[0],tags=['different'],expected_revision=2,reason='Synthetic unexpected effect',operation_id='mixed-unexpected-tags');return result
  with patch.object(f.store,'revise_entity',side_effect=unexpected),self.assertRaises(PlatformError):self.h.apply(preview=value)
  self.assertEqual(list(f.store.db.iterdump()),before)
 def test_default_worker_commits_combined_patch_once(self):
  self.build();f=self.f
  class Transport:
   def language(self,*args,**kw):raise AssertionError('Reuse saved native model outcomes')
   def embedding(self,config,*,texts):return [[1.,0.] for _ in texts]
  worker=PipelineWorker(f.store,transport=Transport(),refresh_resident_summary=False);result=worker.step(f.agent,f.scope)
  self.assertTrue(result['execution']['knowledge_changed']);self.assertTrue(result['execution']['labels_changed']);self.assertEqual(self.tags()['revision'],2);self.assertEqual(f.store.get_entity(f.agent,f.scope,self.h.entities[0])['current_revision'],3)
  second=worker.step(f.agent,f.scope);self.assertFalse(second['execution']['knowledge_changed']);self.assertFalse(second['execution'].get('labels_changed',False));self.assertEqual(len(self.h.calls),2)
 def test_schema_cannot_mislabel_combined_changes_or_suppress_entity_revision(self):
  self.build();value=self.h.preview();result=self.h.apply(preview=value)
  for mutate in (lambda v:v.update(knowledge_changed=False),lambda v:v.update(labels_changed=False),lambda v:v['items'][0].pop('revision'),lambda v:v['items'][0].update(description_change=False),lambda v:v.update(schema='seraph.adjustment-execution-result/2')):
   bad=copy.deepcopy(result);mutate(bad)
   with self.assertRaises(PlatformError):validate('adjustment_execution_apply',bad)

 def test_disabled_tags_also_prevents_description_only_execution(self):
  self.build(tags_enabled=False);value=self.h.preview();self.assertEqual(value['items'][0]['reason'],'ACTION_DISABLED');result=self.h.apply(preview=value);self.assertFalse(result['knowledge_changed']);self.assertFalse(result['labels_changed'])
 def test_explicit_native_accept_permission_allows_the_whole_l3_combination(self):
  self.build(accepted=True);f=self.f;value=self.h.preview();f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read','write','work','accept'])
  result=self.h.apply(preview=value);self.assertTrue(result['knowledge_changed']);self.assertTrue(result['labels_changed']);self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM acceptance_history').fetchone()[0],1)

 def test_fresh_default_models_and_combined_native_effect_finish_in_one_step(self):
  from seraph_platform.trust import EvidenceTrust
  self.build();f=self.f;entity=self.h.entities[0]
  f.store.revise_entity(f.admin,f.scope,entity,name='Host 0',description='A host runs a service.',expected_revision=2,reason='Current independently reviewed baseline',operation_id='mixed-current-baseline')
  EvidenceTrust(f.store).identity_attest(f.admin,f.scope,entity,entity_revision=3,expected_attestation_revision=1,status='verified',namespace='execution-fixture',external_key='0',reason='Current baseline identity',operation_id='mixed-current-identity')
  base=self.h.transport
  class Transport:
   def language(self,*args,**kw):return base.language(*args,**kw)
   def embedding(self,config,*,texts):return [[1.,0.] for _ in texts]
  worker=PipelineWorker(f.store,transport=Transport(),refresh_resident_summary=False);result=worker.step(f.agent,f.scope)
  self.assertEqual(result['adjustment']['state'],'succeeded');self.assertEqual(result['assessment']['state'],'succeeded');self.assertTrue(result['execution']['knowledge_changed']);self.assertTrue(result['execution']['labels_changed']);self.assertEqual(len(self.h.calls),4)
  self.assertEqual(self.tags()['revision'],2);self.assertEqual(f.store.get_entity(f.agent,f.scope,entity)['current_revision'],4);self.assertFalse(worker.step(f.agent,f.scope)['execution']['knowledge_changed']);self.assertEqual(len(self.h.calls),4)
 def test_old_execution_task2_is_not_silently_adopted_for_new_combined_actions(self):
  from seraph_platform.adjustment_execution_tasks import AdjustmentExecutionTasks,KIND
  from seraph_platform.core import digest
  self.build();f=self.f;tasks=AdjustmentExecutionTasks(f.store);current=tasks.enqueue(f.agent,f.scope,assessment_job_id=self.h.key);payload=dict(current['payload'],schema='seraph.adjustment-execution-task/2')
  payload['recipe_digest']=digest(dict(schema=payload['schema'],recipe='native-equivalent-description-and-label-execution-v2'))
  old=tasks.queue.enqueue(f.agent,f.scope,kind=KIND,dedupe_key='adjust-execute:'+digest(payload),payload=payload,input_versions=current['input_versions'])
  self.assertEqual(old['state'],'superseded');done=tasks.run_one(f.agent,f.scope);self.assertEqual(done['id'],current['id']);self.assertTrue(done['result']['knowledge_changed']);self.assertTrue(done['result']['labels_changed'])
