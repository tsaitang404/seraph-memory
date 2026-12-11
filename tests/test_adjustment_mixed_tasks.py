"""Mixed native batches retain durable budgets, receipts and legacy semantics."""
import unittest
from unittest.mock import patch
import test_adjustment_mixed as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.core import digest
from seraph_platform.adjustment_knowledge_tasks import AdjustmentKnowledgeTasks,KIND,SCHEMA,MIXED_SCHEMA,SUPPORTED_RECIPES,protection_digest
from seraph_platform.adjustment_execution_scheduler import AdjustmentExecutionScheduler
from seraph_platform.adjustment_knowledge_views import AdjustmentKnowledgeViews
from seraph_platform.tool_outputs import validate


class MixedTaskTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.MixedAdjustmentTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.h.build();self.f=self.h.f;self.api=AdjustmentKnowledgeTasks(self.f.store)
 def enqueue(self):return self.api.enqueue(self.f.agent,self.f.scope,assessment_job_id=self.h.key)
 def claim_revision(self):return self.f.store.get_assertion(self.f.agent,self.f.scope,self.h.claim)['revision']
 def entity_revision(self):return self.f.store.get_entity(self.f.agent,self.f.scope,self.h.entity)['revision']
 def legacy(self):
  with self.f.store.transaction():
   binding=self.api.execution._prepare(self.f.agent,self.f.scope,self.h.key);parent=self.api.queue.get(self.f.agent,self.f.scope,self.h.key)
   payload=dict(schema=SCHEMA,recipe_digest=SUPPORTED_RECIPES[SCHEMA],assessment_job_id=self.h.key,assessment_digest=parent['completion_digest'],expected_digest=digest(binding),protection_digest=protection_digest(self.f.store,self.f.scope,self.h.key))
   return self.api.queue._enqueue(self.f.scope,kind=KIND,dedupe_key='adjust-knowledge:'+digest(payload),payload=payload,input_versions=parent['input_versions'])

 def test_exact_enqueue_and_worker_commit_once_without_model(self):
  calls=self.h.h.transport.calls;job=self.enqueue();self.assertEqual(job['payload']['schema'],MIXED_SCHEMA);self.assertEqual(self.enqueue()['id'],job['id'])
  done=self.api.run_one(self.f.worker,self.f.scope);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['attempts'],1);self.assertTrue(done['result']['entity_metadata_changed']);self.assertTrue(done['result']['candidate_revisions_created']);self.assertEqual(self.entity_revision(),3);self.assertEqual(self.claim_revision(),2)
  self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['result'],done['result']);before=list(self.f.store.db.iterdump());self.assertEqual(self.api.run_one(self.f.worker,self.f.scope),dict(state='idle'));self.assertEqual(before,list(self.f.store.db.iterdump()));self.assertEqual(calls,self.h.h.transport.calls)

 def test_legacy_mixed_task_retains_hold_and_new_version_has_distinct_identity(self):
  old=self.legacy();new=self.enqueue();self.assertNotEqual(old['id'],new['id']);self.assertEqual(old['payload']['schema'],SCHEMA)
  # Claim order uses IDs for equal timestamps: explicitly complete the legacy
  # generation before proving its immutable old semantics below.
  self.api.queue.cancel(self.f.agent,self.f.scope,new['id'])
  done=self.api.run_one(self.f.worker,self.f.scope);self.assertEqual(done['id'],old['id']);self.assertEqual(done['result']['state'],'held');self.assertEqual(self.claim_revision(),1);self.assertEqual(self.entity_revision(),2)
  historical=AdjustmentKnowledgeViews(self.f.store).get(self.f.agent,self.f.scope,old['id']);self.assertEqual(historical['result_state'],'available');self.assertEqual(historical['recorded_state'],'held')
  validate('adjustment_knowledge_get',historical,arguments=dict(scope_id=self.f.scope,job_id=old['id']))

 def test_failed_effect_rolls_back_every_change_then_retries_same_job(self):
  job=self.enqueue();native=self.api.mixed.apply
  def fail_after(*a,**kw):native(*a,**kw);raise RuntimeError('Synthetic mixed response interruption')
  with patch.object(self.api.mixed,'apply',side_effect=fail_after):done=self.api.run_one(self.f.worker,self.f.scope)
  self.assertEqual(done['state'],'retry_wait');self.assertEqual(self.claim_revision(),1);self.assertEqual(self.entity_revision(),2);self.f.clock.now+=10
  done=self.api.run_one(self.f.worker,self.f.scope);self.assertEqual(done['id'],job['id']);self.assertEqual(done['attempts'],2);self.assertEqual(done['state'],'succeeded')

 def test_lost_completion_reply_recovers_original_native_result(self):
  job=self.enqueue();native=self.api.queue.complete
  def lost(*a,**kw):native(*a,**kw);raise RuntimeError('Synthetic lost mixed commit reply')
  with patch.object(self.api.queue,'complete',side_effect=lost):done=self.api.run_one(self.f.worker,self.f.scope)
  self.assertEqual(done['state'],'succeeded');self.assertEqual(done['id'],job['id']);self.assertEqual(done['attempts'],1);self.assertEqual(self.entity_revision(),3)

 def test_expired_worker_cannot_complete_after_other_worker_commits(self):
  job=self.enqueue();lease=self.api.queue.claim(self.f.worker,self.f.scope,kinds=[KIND],lease_seconds=5);self.f.clock.now+=6;done=self.api.run_one(self.f.other_worker,self.f.scope)
  self.assertEqual(done['state'],'succeeded');self.assertEqual(done['fencing_token'],lease['fencing_token']+1)
  with self.assertRaises(PlatformError):self.api.queue.complete(self.f.worker,self.f.scope,job['id'],lease['fencing_token'],result={})
  self.assertEqual(self.claim_revision(),2);self.assertEqual(self.entity_revision(),3)

 def test_three_failures_never_gain_a_new_budget(self):
  job=self.enqueue()
  with patch.object(self.api.mixed,'apply',side_effect=RuntimeError('Synthetic mixed attempt failure')):
   for attempt in range(3):
    done=self.api.run_one(self.f.worker,self.f.scope);self.assertEqual(done['attempts'],attempt+1);self.f.clock.now+=100
  self.assertEqual(done['state'],'failed');again=self.enqueue();self.assertEqual(again['id'],job['id']);self.assertEqual(again['attempts'],3)

 def test_fake_effect_summary_rejected_and_rolls_back_both_stages(self):
  self.enqueue();native=self.api.mixed.apply
  def forged(*a,**kw):value=native(*a,**kw);value['entity_metadata_changed']=False;return value
  with patch.object(self.api.mixed,'apply',side_effect=forged):done=self.api.run_one(self.f.worker,self.f.scope)
  self.assertEqual(done['state'],'failed');self.assertEqual(done['error_code'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.claim_revision(),1);self.assertEqual(self.entity_revision(),2)

 def test_invalid_candidate_request_rejected_even_with_valid_outer_flags(self):
  self.enqueue();native=self.api.mixed.apply
  def forged(*a,**kw):value=native(*a,**kw);value['candidate_items'][0]['verification_job_id']='wrong-request';return value
  with patch.object(self.api.mixed,'apply',side_effect=forged):done=self.api.run_one(self.f.worker,self.f.scope)
  self.assertEqual(done['state'],'failed');self.assertEqual(done['error_code'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.claim_revision(),1);self.assertEqual(self.entity_revision(),2)

 def test_completed_history_requires_exact_original_root_receipt(self):
  job=self.enqueue();done=self.api.run_one(self.f.worker,self.f.scope);self.assertEqual(done['state'],'succeeded')
  self.f.store.db.execute("UPDATE jobs SET result_json=json_set(result_json,'$.entity_items[0].revision',100) WHERE id=?",(job['id'],))
  with self.assertRaises(PlatformError):self.api.get(self.f.agent,self.f.scope,job['id'])

 def test_reopen_different_worker_uses_same_durable_job(self):
  job=self.enqueue();store=PlatformStore(self.f.path,clock=self.f.clock)
  try:
   done=AdjustmentKnowledgeTasks(store).run_one(self.f.other_worker,self.f.scope);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['id'],job['id'])
  finally:store.close()

 def test_public_versioned_history_exposes_exact_mixed_native_parts(self):
  job=self.enqueue();self.api.run_one(self.f.worker,self.f.scope);views=AdjustmentKnowledgeViews(self.f.store)
  value=views.get(self.f.agent,self.f.scope,job['id']);self.assertEqual(value['result_state'],'available');self.assertEqual(value['schema'],'seraph.adjustment-knowledge-detail/2');self.assertEqual(value['task']['format'],MIXED_SCHEMA);self.assertEqual(len(value['items']),1);self.assertEqual(len(value['entity_items']),1);self.assertFalse(value['recorded_effects']['candidate_creation_only'])
  validate('adjustment_knowledge_get',value,arguments=dict(scope_id=self.f.scope,job_id=job['id']))
  children=views.children(self.f.agent,self.f.scope,parent_assessment_job_id=self.h.key);self.assertEqual(children['items'][0]['id'],job['id']);self.assertEqual(children['items'][0]['format'],MIXED_SCHEMA)
  validate('adjustment_knowledge_children_list',children,arguments=dict(scope_id=self.f.scope,parent_assessment_job_id=self.h.key))

 def test_scheduler_dispatch_and_status_do_not_call_mixed_effect_candidate_only(self):
  scheduler=AdjustmentExecutionScheduler(self.f.store);scheduler.dispatch(self.f.agent,self.f.scope);scheduler.scan_one(self.f.agent,self.f.scope)
  done=scheduler.run_one(self.f.worker,self.f.scope);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['schema'],'seraph.adjustment-mixed-worker-status/1');self.assertFalse(done['candidate_creation_only']);self.assertTrue(done['candidate_revisions_created']);self.assertTrue(done['entity_metadata_changed']);self.assertTrue(done['labels_changed']);self.assertTrue(done['aliases_changed']);self.assertFalse(done['verification_completion_proven']);self.assertFalse(done['acceptance_changed'])

 def test_default_pipeline_step_commits_prepared_mixed_batch(self):
  from seraph_platform.worker import PipelineWorker
  class Transport:
   def language(self,*a,**kw):raise AssertionError('Prepared mixed assessment must not call another model')
   def embedding(self,config,*,texts):return [[1.,0.] for _ in texts]
  calls=self.h.h.transport.calls;done=PipelineWorker(self.f.store,transport=Transport()).step(self.f.worker,self.f.scope)
  self.assertEqual(done['execution']['state'],'succeeded');self.assertFalse(done['execution']['candidate_creation_only']);self.assertTrue(done['execution']['candidate_revisions_created']);self.assertTrue(done['execution']['entity_revisions_changed']);self.assertFalse(done['execution']['acceptance_changed']);self.assertEqual(self.h.h.transport.calls,calls)

 def test_new_protected_input_supersedes_pending_mixed_task(self):
  job=self.enqueue();self.f.source(external_id='mixed-later-source',content='New protected inventory',operation_id='mixed-later-source')
  self.assertEqual(self.api.run_one(self.f.worker,self.f.scope),dict(state='idle'));self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['state'],'superseded');self.assertEqual(self.claim_revision(),1);self.assertEqual(self.entity_revision(),2)

 def test_lease_expiring_inside_effect_rolls_back_both_native_stages(self):
  self.enqueue();native=self.api.mixed.apply
  def expire(*a,**kw):
   value=native(*a,**kw);self.f.clock.now+=11;return value
  with patch.object(self.api.mixed,'apply',side_effect=expire),self.assertRaises(PlatformError) as caught:self.api.run_one(self.f.worker,self.f.scope,lease_seconds=10)
  self.assertEqual(caught.exception.code,'STALE_LEASE');self.assertEqual(self.claim_revision(),1);self.assertEqual(self.entity_revision(),2)

 def test_cancelled_mixed_task_does_not_gain_a_new_generation(self):
  job=self.enqueue();self.api.queue.cancel(self.f.agent,self.f.scope,job['id']);self.assertEqual(self.api.run_one(self.f.worker,self.f.scope),dict(state='idle'));self.assertEqual(self.enqueue()['id'],job['id']);self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['state'],'cancelled')
