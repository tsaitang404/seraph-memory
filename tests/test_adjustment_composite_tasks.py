"""Persistent composite leases bind effects, retries and historical native proof."""
import unittest
from unittest.mock import patch
import test_adjustment_composite_preparation as fixtures
from seraph_platform.adjustment_composite_tasks import AdjustmentCompositeTasks,KIND
from seraph_platform import PlatformStore,PlatformError

class CompositeTaskTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CompositePreparationTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.h.build();self.f=self.h.f;self.api=AdjustmentCompositeTasks(self.f.store)
 def enqueue(self):return self.api.enqueue(self.f.agent,self.f.scope,assessment_job_id=self.h.key)
 def test_deduplicate_and_commit_all_five_fields_only_once(self):
  job=self.enqueue();self.assertEqual(self.enqueue()['id'],job['id']);done=self.api.run_one(self.f.worker,self.f.scope);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['attempts'],1);self.assertTrue(all(done['result'][k] for k in ('knowledge_changed','labels_changed','aliases_changed')));self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['result'],done['result']);self.assertEqual(self.api.run_one(self.f.worker,self.f.scope),dict(state='idle'));self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.h.entity)['current_revision'],4)
 def test_reopen_recovers_persistent_task_with_another_worker(self):
  job=self.enqueue();store=PlatformStore(self.f.store.path,clock=self.f.clock)
  try:
   done=AdjustmentCompositeTasks(store).run_one(self.f.other_worker,self.f.scope);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['id'],job['id'])
  finally:store.close()
 def test_effect_error_rolls_back_before_retrying_same_task(self):
  job=self.enqueue();native=self.api.execution.apply
  def interrupted(*a,**kw):native(*a,**kw);raise RuntimeError('Synthetic post-effect failure')
  with patch.object(self.api.execution,'apply',side_effect=interrupted):value=self.api.run_one(self.f.worker,self.f.scope)
  self.assertEqual(value['state'],'retry_wait');self.assertEqual(value['attempts'],1);self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.h.entity)['current_revision'],2);self.f.clock.now+=10;done=self.api.run_one(self.f.worker,self.f.scope);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['attempts'],2);self.assertEqual(done['id'],job['id'])
 def test_stale_lease_cannot_repeat_new_workers_committed_batch(self):
  job=self.enqueue();lease=self.api.queue.claim(self.f.worker,self.f.scope,kinds=[KIND],lease_seconds=5);self.f.clock.now+=6;done=self.api.run_one(self.f.other_worker,self.f.scope);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['fencing_token'],lease['fencing_token']+1)
  with self.assertRaises(PlatformError):self.api.queue.complete(self.f.worker,self.f.scope,job['id'],lease['fencing_token'],result={})
  self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.h.entity)['current_revision'],4)
 def test_post_commit_lost_reply_observes_proven_success(self):
  job=self.enqueue();native=self.api.queue.complete
  def lost(*a,**kw):native(*a,**kw);raise RuntimeError('Synthetic lost reply')
  with patch.object(self.api.queue,'complete',side_effect=lost):done=self.api.run_one(self.f.worker,self.f.scope)
  self.assertEqual(done['state'],'succeeded');self.assertEqual(done['id'],job['id']);self.assertEqual(done['attempts'],1)
 def test_native_metadata_change_supersedes_queued_task(self):
  from seraph_platform.knowledge_views import KnowledgeViews
  job=self.enqueue();KnowledgeViews(self.f.store).tags_set(self.f.admin,self.f.scope,entity_id=self.h.entity,tags=['manual'],expected_revision=0,reason='Human edit',operation_id='queued-composite-human-tag');self.assertEqual(self.api.run_one(self.f.worker,self.f.scope),dict(state='idle'));self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['state'],'superseded');self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.h.entity)['current_revision'],2)
 def test_three_failures_do_not_gain_a_new_budget_from_enqueue(self):
  job=self.enqueue()
  with patch.object(self.api.execution,'apply',side_effect=RuntimeError('Synthetic temporary failure')):
   for attempt in range(3):
    done=self.api.run_one(self.f.worker,self.f.scope);self.assertEqual(done['attempts'],attempt+1);self.f.clock.now+=100
  self.assertEqual(done['state'],'failed');self.assertEqual(self.enqueue()['id'],job['id']);self.assertEqual(self.enqueue()['attempts'],3);self.assertEqual(self.api.run_one(self.f.worker,self.f.scope),dict(state='idle'))
 def test_queue_success_without_native_receipt_is_not_an_effect(self):
  job=self.enqueue();self.f.store.db.execute("UPDATE jobs SET state='succeeded',result_json='{}' WHERE id=?",(job['id'],))
  with self.assertRaises(PlatformError):self.api.get(self.f.agent,self.f.scope,job['id'])
 def test_modified_typed_result_rolls_back_before_task_completion(self):
  job=self.enqueue();native=self.api.execution.apply
  def forged(*a,**kw):value=native(*a,**kw);value['labels_changed']=False;return value
  with patch.object(self.api.execution,'apply',side_effect=forged):done=self.api.run_one(self.f.worker,self.f.scope)
  self.assertEqual(done['state'],'failed');self.assertEqual(done['error_code'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.h.entity)['current_revision'],2)
 def test_cancelled_task_stays_cancelled_without_writes(self):
  job=self.enqueue();self.api.queue.cancel(self.f.agent,self.f.scope,job['id']);self.assertEqual(self.api.run_one(self.f.worker,self.f.scope),dict(state='idle'));self.assertEqual(self.enqueue()['id'],job['id']);self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['state'],'cancelled')

 def test_structurally_valid_forged_target_fails_native_receipt_check(self):
  job=self.enqueue();native=self.api.execution.apply
  def forged(*a,**kw):value=native(*a,**kw);value['items'][0]['target']['id']='different-target';return value
  with patch.object(self.api.execution,'apply',side_effect=forged):done=self.api.run_one(self.f.worker,self.f.scope)
  self.assertEqual(done['state'],'failed');self.assertEqual(done['error_code'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.h.entity)['current_revision'],2)
 def test_parent_binding_tampering_supersedes_before_effect(self):
  job=self.enqueue();self.f.store.db.execute('UPDATE jobs SET dedupe_key=? WHERE id=?',('incorrect-parent',self.h.key));self.assertEqual(self.api.run_one(self.f.worker,self.f.scope),dict(state='idle'));self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['state'],'superseded')
