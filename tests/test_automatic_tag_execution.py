"""Guarded automatic labels change metadata, never entity revisions or fact scores."""
import unittest,unicodedata
from unittest.mock import patch
import test_adjustment_execution as fixtures
from seraph_platform import PlatformError
from seraph_platform.knowledge_views import KnowledgeViews
from seraph_platform.knowledge_locks import KnowledgeLocks
from seraph_platform.worker import PipelineWorker
from seraph_platform.adjustment_execution_tasks import AdjustmentExecutionTasks
from seraph_platform.tool_outputs import validate

class AutomaticTagTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentExecutionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def preview(self):return self.h.preview()
 def apply(self,**kw):return self.h.apply(**kw)
 def tags(self):return KnowledgeViews(self.f.store).tags_get(self.f.agent,self.f.scope,entity_id=self.h.entities[0])
 def test_actual_tag_revision_preserves_entity_identity_facts_and_native_confidence(self):
  self.h.build(tag_additions=['host','production'],initial_tags=['production']);f=self.f;before={name:[tuple(r) for r in f.store.db.execute('SELECT * FROM '+name)] for name in ('entity_revisions','entity_keys','assertion_revisions','review_revisions','acceptances')}
  preview=self.preview();self.assertEqual(preview['schema'],'seraph.adjustment-execution-preview/4');self.assertEqual(preview['items'][0]['tag_change'],dict(previous_revision=1,revision=2,changed=True,added_count=1));self.assertEqual(preview['items'][0]['confidence'],.9)
  result=self.apply(preview=preview);self.assertFalse(result['knowledge_changed']);self.assertTrue(result['labels_changed']);self.assertNotIn('revision',result['items'][0]);self.assertEqual(self.tags()['tags'],['host','production']);self.assertEqual(self.tags()['revision'],2)
  for name,rows in before.items():self.assertEqual([tuple(r) for r in f.store.db.execute('SELECT * FROM '+name)],rows)
  snapshot=list(f.store.db.iterdump());self.assertEqual(self.apply(preview=preview),result);self.assertEqual(list(f.store.db.iterdump()),snapshot);self.assertEqual(len(self.h.calls),2)
 def test_first_label_has_its_own_zero_to_one_revision(self):
  self.h.build(tag_additions=['host']);self.assertEqual(self.tags()['revision'],0);result=self.apply();self.assertEqual(result['items'][0]['tag_change']['revision'],1);self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.h.entities[0])['current_revision'],2)
 def test_full_capacity_is_held_without_removal(self):
  self.h.build(tag_additions=['new'],initial_tags=['label'+str(i) for i in range(32)]);old=self.tags();value=self.preview();self.assertEqual(value['items'][0]['reason'],'TAG_CAPACITY_OR_FORMAT');result=self.apply(preview=value);self.assertFalse(result['labels_changed']);self.assertEqual(self.tags(),old)
 def test_disabled_tag_action_does_not_disable_description_switch_or_edit_tags(self):
  self.h.build(tag_additions=['host'],tags_enabled=False);self.assertEqual(self.preview()['items'][0]['reason'],'ACTION_DISABLED');self.assertFalse(self.apply()['labels_changed']);self.assertEqual(self.tags()['revision'],0)
 def test_semantic_change_and_low_score_are_not_tag_authority(self):
  self.h.build(tag_additions=['host'],meaning='changed',confidence=.99);self.assertEqual(self.preview()['items'][0]['reason'],'MEANING_EQUIVALENCE_REQUIRED');self.assertFalse(self.apply()['labels_changed'])
 def test_manual_lock_is_checked_for_tag_operations(self):
  self.h.build(tag_additions=['host']);f=self.f;old=self.preview();KnowledgeLocks(f.store).set(f.admin,f.scope,target_kind='entity',target_id=self.h.entities[0],locked=True,expected_revision=0,reason='Preserve manual labels',operation_id='automatic-tags-lock')
  with self.assertRaises(PlatformError):self.apply(preview=old)
  self.assertEqual(self.preview()['items'][0]['reason'],'MANUAL_LOCK');self.assertFalse(self.apply(operation='automatic-held-tags')['labels_changed'])
 def test_tag_change_without_entity_change_rejects_old_preview(self):
  self.h.build(tag_additions=['host']);old=self.preview();f=self.f;KnowledgeViews(f.store).tags_append(f.agent,f.scope,entity_id=self.h.entities[0],tags=['human'],expected_revision=0,reason='Concurrent human label',operation_id='automatic-tags-human')
  with self.assertRaises(PlatformError):self.apply(preview=old)
  self.assertEqual(self.tags()['tags'],['human'])
 def test_canonical_equivalent_addition_is_no_change_not_a_fake_revision(self):
  raw='\u03aa\u0315\u0300';stored=unicodedata.normalize('NFKC',raw).casefold();other=unicodedata.normalize('NFKC',stored).casefold();self.assertNotEqual(stored,other)
  self.h.build(tag_additions=[other],initial_tags=[raw]);value=self.preview();self.assertEqual(value['items'][0]['action'],'no_change');self.assertFalse(value['items'][0]['tag_change']['changed']);result=self.apply(preview=value);self.assertFalse(result['labels_changed']);self.assertFalse(result['knowledge_changed']);self.assertEqual(self.tags()['revision'],1);self.assertEqual(self.tags()['tags'],[stored])
 def test_native_tag_effect_failure_rolls_back_source_and_root_receipts(self):
  self.h.build(tag_additions=['host']);f=self.f;old=self.preview();before=list(f.store.db.iterdump());native=KnowledgeViews.tags_append
  def interrupted(*args,**kw):native(*args,**kw);raise RuntimeError('Synthetic label effect interruption')
  with patch.object(KnowledgeViews,'tags_append',side_effect=interrupted,autospec=True),self.assertRaises(RuntimeError):self.apply(preview=old)
  self.assertEqual(list(f.store.db.iterdump()),before)
 def test_l3_labels_do_not_edit_accepted_fact_or_require_new_accept_grant(self):
  self.h.build(tag_additions=['host'],accepted=True);before=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM acceptance_history')];result=self.apply();self.assertTrue(result['labels_changed']);self.assertFalse(result['knowledge_changed']);self.assertEqual([tuple(r) for r in self.f.store.db.execute('SELECT * FROM acceptance_history')],before)
 def test_default_worker_and_persistent_completion_do_not_repeat_label_addition(self):
  self.h.build(tag_additions=['host']);f=self.f
  class Transport:
   def language(self,*args,**kw):raise AssertionError('Reuse existing native proposal and assessment')
   def embedding(self,config,*,texts):return [[1.,0.] for _ in texts]
  worker=PipelineWorker(f.store,transport=Transport(),refresh_resident_summary=False);result=worker.step(f.agent,f.scope);self.assertTrue(result['execution']['labels_changed']);self.assertFalse(result['execution']['knowledge_changed']);self.assertEqual(self.tags()['revision'],1)
  self.assertFalse(worker.step(f.agent,f.scope)['execution'].get('labels_changed',False));self.assertEqual(self.tags()['revision'],1);self.assertEqual(len(self.h.calls),2)
  row=f.store.db.execute("SELECT id FROM jobs WHERE kind='knowledge.adjust-execute' AND state='succeeded'").fetchone();self.assertTrue(AdjustmentExecutionTasks(f.store).get(f.agent,f.scope,row[0])['result']['labels_changed'])
 def test_closed_output_distinguishes_entity_and_label_revisions(self):
  self.h.build(tag_additions=['host']);value=self.preview();validate('adjustment_execution_preview',value,arguments=dict(scope_id=self.f.scope,assessment_job_id=self.h.key))
  import copy
  for mutation in (lambda v:v['items'][0].update(revision=3),lambda v:v['items'][0]['tag_change'].update(revision=99),lambda v:v['items'][0]['tag_change'].update(added_count=0)):
   bad=copy.deepcopy(value);mutation(bad)
   with self.assertRaises(PlatformError):validate('adjustment_execution_preview',bad)
  result=self.apply(preview=value)
  for mutation in (lambda v:v.update(labels_changed=False),lambda v:v.update(knowledge_changed=True),lambda v:v.update(schema='seraph.adjustment-execution-result/1')):
   bad=copy.deepcopy(result);mutation(bad)
   with self.assertRaises(PlatformError):validate('adjustment_execution_apply',bad)

 def test_low_native_score_cannot_be_replaced_by_high_model_score_for_tags(self):
  self.h.build(tag_additions=['host'],confidence=.8);self.assertEqual(self.preview()['items'][0]['reason'],'CONFIDENCE_BELOW_THRESHOLD');self.assertFalse(self.apply()['labels_changed']);self.assertEqual(self.tags()['revision'],0)

 def test_fresh_default_model_pipeline_classifies_and_appends_labels_once(self):
  from seraph_platform.trust import EvidenceTrust
  self.h.build(tag_additions=['host'],initial_tags=['production']);f=self.f;entity=self.h.entities[0]
  f.store.revise_entity(f.admin,f.scope,entity,name='Host 0',description='A host runs a service.',expected_revision=2,reason='New current baseline',operation_id='automatic-tag-current-baseline')
  EvidenceTrust(f.store).identity_attest(f.admin,f.scope,entity,entity_revision=3,expected_attestation_revision=1,status='verified',namespace='execution-fixture',external_key='0',reason='Current native identity proof',operation_id='automatic-tag-current-identity')
  base=self.h.transport
  class Transport:
   def language(self,*args,**kwargs):return base.language(*args,**kwargs)
   def embedding(self,config,*,texts):return [[1.,0.] for _ in texts]
  worker=PipelineWorker(f.store,transport=Transport(),refresh_resident_summary=False);result=worker.step(f.agent,f.scope)
  self.assertEqual(result['adjustment']['state'],'succeeded');self.assertEqual(result['assessment']['state'],'succeeded');self.assertTrue(result['execution']['labels_changed']);self.assertFalse(result['execution']['knowledge_changed']);self.assertEqual(len(self.h.calls),4);self.assertEqual(self.tags()['tags'],['host','production']);self.assertEqual(self.tags()['revision'],2)
  self.assertEqual(f.store.get_entity(f.agent,f.scope,entity)['current_revision'],3);self.assertFalse(worker.step(f.agent,f.scope)['execution'].get('labels_changed',False));self.assertEqual(len(self.h.calls),4)
 def test_second_target_failure_rolls_back_all_tag_sources_and_receipts(self):
  self.h.build(tag_additions=['host'],count=2);f=self.f;old=self.preview();before=list(f.store.db.iterdump());native=KnowledgeViews.tags_append;calls=[]
  def interrupted(*args,**kw):
   result=native(*args,**kw);calls.append(1)
   if len(calls)==2:raise RuntimeError('Synthetic second label target interruption')
   return result
  with patch.object(KnowledgeViews,'tags_append',side_effect=interrupted,autospec=True),self.assertRaises(RuntimeError):self.apply(preview=old)
  self.assertEqual(list(f.store.db.iterdump()),before);self.assertTrue(self.apply(preview=old)['labels_changed'])
