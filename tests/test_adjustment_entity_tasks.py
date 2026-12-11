"""Durable entity corrections preserve fencing, native proof and worker identity."""
import unittest
from unittest.mock import patch
import test_adjustment_entity_execution as fixtures
from seraph_platform.adjustment_entity_tasks import EntityChangeTasks,KIND
from seraph_platform import PlatformStore,PlatformError

class EntityTaskTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.EntityExecutionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.h.h.build();self.f=self.h.f;self.api=EntityChangeTasks(self.f.store)
 def enqueue(self):return self.api.enqueue(self.f.agent,self.f.scope,assessment_job_id=self.h.h.h.key)
 def test_deduplication_worker_execution_proof_and_no_repeat(self):
  job=self.enqueue();self.assertEqual(self.enqueue()['id'],job['id']);value=self.api.run_one(self.f.worker,self.f.scope);self.assertEqual(value['state'],'succeeded');self.assertTrue(value['result']['knowledge_changed']);self.assertEqual(value['attempts'],1);self.assertEqual(self.api.run_one(self.f.worker,self.f.scope),dict(state='idle'));self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['result'],value['result'])
 def test_reopen_and_different_authorized_worker_preserve_native_identity(self):
  job=self.enqueue();store=PlatformStore(self.f.store.path,clock=self.f.clock)
  try:
   api=EntityChangeTasks(store);value=api.run_one(self.f.other_worker,self.f.scope);self.assertEqual(value['state'],'succeeded');self.assertEqual(value['id'],job['id'])
  finally:store.close()
 def test_new_conflict_supersedes_original_task_without_edit(self):
  job=self.enqueue();f=self.f;source=f.source(external_id='queued-conflict',operation_id='queued-conflict-source',content='Other name');f.store.create_assertion(f.admin,f.scope,body=dict(text='Other name',subject_id=self.h.h.h.entities[0],predicate='seraph.entity.name',object_value={'type':'string','value':'Other'}),source_id=source['source_id'],source_revision=1,operation_id='queued-conflict');self.assertEqual(self.api.run_one(f.worker,f.scope),dict(state='idle'));self.assertEqual(self.api.get(f.agent,f.scope,job['id'])['state'],'superseded')
 def test_failure_after_native_write_rolls_back_then_retries_same_task(self):
  job=self.enqueue();f=self.f;native=self.api.execution.apply
  def broken(*a,**kw):native(*a,**kw);raise RuntimeError('synthetic transient interruption')
  with patch.object(self.api.execution,'apply',side_effect=broken):value=self.api.run_one(f.worker,f.scope)
  self.assertEqual(value['state'],'retry_wait');self.assertEqual(value['attempts'],1);self.assertEqual(f.store.get_entity(f.agent,f.scope,self.h.h.h.entities[0])['current_revision'],2);f.clock.now+=10;done=self.api.run_one(f.worker,f.scope);self.assertEqual(done['id'],job['id']);self.assertEqual(done['attempts'],2);self.assertEqual(done['state'],'succeeded')
 def test_forged_queue_success_cannot_be_read_as_native_effect(self):
  job=self.enqueue();self.f.store.db.execute("UPDATE jobs SET state='succeeded',result_json='{}' WHERE id=?",(job['id'],))
  with self.assertRaises(PlatformError):self.api.get(self.f.agent,self.f.scope,job['id'])

 def test_expired_worker_lease_is_fenced_and_new_worker_edits_once(self):
  job=self.enqueue();f=self.f
  lease=self.api.queue.claim(f.worker,f.scope,kinds=[KIND],lease_seconds=5);f.clock.now+=6
  done=self.api.run_one(f.other_worker,f.scope);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['attempts'],2);self.assertEqual(done['fencing_token'],lease['fencing_token']+1)
  with self.assertRaises(PlatformError):self.api.queue.complete(f.worker,f.scope,job['id'],lease['fencing_token'],result={})
  self.assertEqual(f.store.get_entity(f.agent,f.scope,self.h.h.h.entities[0])['current_revision'],3)
 def test_post_commit_interruption_observes_success_instead_of_reexecuting(self):
  job=self.enqueue();native=self.api.queue.complete;calls=[]
  def interrupted(*a,**kw):
   result=native(*a,**kw);calls.append(1);raise RuntimeError('synthetic lost delivery')
  with patch.object(self.api.queue,'complete',side_effect=interrupted):done=self.api.run_one(self.f.worker,self.f.scope)
  self.assertEqual(done['state'],'succeeded');self.assertEqual(len(calls),1);self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['attempts'],1)
 def test_three_failure_budget_is_not_reset_by_enqueue(self):
  job=self.enqueue();f=self.f
  with patch.object(self.api.execution,'apply',side_effect=RuntimeError('synthetic transient failure')):
   for n in range(3):
    value=self.api.run_one(f.worker,f.scope);self.assertEqual(value['attempts'],n+1);f.clock.now+=100
  self.assertEqual(value['state'],'failed');self.assertEqual(self.enqueue()['id'],job['id']);self.assertEqual(self.enqueue()['attempts'],3);self.assertEqual(self.api.run_one(f.worker,f.scope),dict(state='idle'))
 def test_cancelled_task_does_not_modify_or_reappear(self):
  job=self.enqueue();f=self.f;self.api.queue.cancel(f.agent,f.scope,job['id']);self.assertEqual(self.api.run_one(f.worker,f.scope),dict(state='idle'));self.assertEqual(self.api.get(f.agent,f.scope,job['id'])['state'],'cancelled');self.assertEqual(f.store.get_entity(f.agent,f.scope,self.h.h.h.entities[0])['current_revision'],2)
 def test_parent_binding_tampering_supersedes_before_claim(self):
  job=self.enqueue();f=self.f;f.store.db.execute('UPDATE jobs SET dedupe_key=? WHERE id=?',('wrong-assessment',self.h.h.h.key));self.assertEqual(self.api.run_one(f.worker,f.scope),dict(state='idle'));self.assertEqual(self.api.get(f.agent,f.scope,job['id'])['state'],'superseded')

 def test_old_pending_recipe_is_superseded_without_adoption(self):
  import seraph_platform.adjustment_entity_tasks as tasks
  with patch.object(tasks,'SCHEMA','seraph.adjustment-entity-task/1'):job=self.enqueue()
  self.assertEqual(self.api.run_one(self.f.worker,self.f.scope),dict(state='idle'));self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['state'],'superseded');self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.h.h.h.entities[0])['current_revision'],2)

 def test_completed_v1_receipt_remains_readable_under_v2(self):
  import seraph_platform.adjustment_entity_tasks as tasks
  from seraph_platform.adjustment_entity_views import EntityChangeViews
  native=self.f.store._command
  def legacy(session,scope_id,permission,operation_id,kind,payload,action):
   def old_result():
    value=action();return dict(value,schema='seraph.entity-change-result/1')
   return native(session,scope_id,permission,operation_id,kind,payload,old_result if kind=='adjustment.entity-change' else action)
  with patch.object(tasks,'SCHEMA','seraph.adjustment-entity-task/1'),patch.object(self.f.store,'_command',side_effect=legacy):
   job=self.enqueue();done=self.api.run_one(self.f.worker,self.f.scope)
  self.assertEqual(done['state'],'succeeded');self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['result']['schema'],'seraph.entity-change-result/1')
  value=EntityChangeViews(self.f.store).get(self.f.agent,self.f.scope,job['id']);self.assertTrue(value['parent_reference_verified'])
