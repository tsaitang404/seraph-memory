"""Atomic edit/completion, bounded retries and no repeated committed revisions."""
import unittest,json
from seraph_platform.core import digest
from unittest.mock import patch
import test_adjustment_execution as fixtures
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.adjustment_execution_tasks import AdjustmentExecutionTasks,KIND
from seraph_platform.knowledge_locks import KnowledgeLocks

class ExecutionTaskTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentExecutionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.h.build();self.f=self.h.f;self.api=AdjustmentExecutionTasks(self.f.store)
 def enqueue(self):return self.api.enqueue(self.f.agent,self.f.scope,assessment_job_id=self.h.key)
 def process(self):return self.api.run_one(self.f.agent,self.f.scope)
 def revision(self):return self.f.store.get_entity(self.f.admin,self.f.scope,self.h.entities[0])['current_revision']
 def test_reopen_deduplication_and_completion_commit_exactly_one_revision(self):
  job=self.enqueue();self.assertEqual(job,self.enqueue());self.assertEqual(self.revision(),2);f=self.f;f.store.close();f.store=PlatformStore(f.store.path,clock=f.clock);self.addCleanup(f.store.close);self.api=AdjustmentExecutionTasks(f.store)
  done=self.process();self.assertEqual(done['id'],job['id']);self.assertEqual(done['state'],'succeeded');self.assertTrue(done['result']['knowledge_changed']);self.assertEqual(self.revision(),3);self.assertEqual(self.process(),{'state':'idle'});self.assertEqual(self.api.get(f.agent,f.scope,job['id']),done);self.assertEqual(len(self.h.calls),2)
 def test_effect_failure_rolls_back_edit_before_retry_and_preserves_attempt(self):
  job=self.enqueue();f=self.f;native=self.api.execution.apply
  def fail_after_edit(*args,**kwargs):native(*args,**kwargs);raise RuntimeError('private internal error must not be recorded')
  before=[tuple(r) for r in f.store.db.execute('SELECT * FROM entity_revisions')]
  with patch.object(self.api.execution,'apply',side_effect=fail_after_edit):first=self.process()
  self.assertEqual((first['state'],first['attempts']),('retry_wait',1));self.assertEqual(first['error_code'],'ADJUSTMENT_EXECUTION_ERROR');self.assertIsNone(first['result']);self.assertEqual([tuple(r) for r in f.store.db.execute('SELECT * FROM entity_revisions')],before)
  self.assertIsNone(f.store.db.execute('SELECT 1 FROM operations WHERE operation_id=?',('adjustment-execution-job:'+job['id'],)).fetchone());f.clock.now+=6
  done=self.process();self.assertEqual((done['state'],done['attempts']),('succeeded',2));self.assertEqual(self.revision(),3);self.assertNotIn('private internal error',json.dumps(first))
 def test_ambiguous_error_after_commit_reads_existing_success_without_reexecution(self):
  self.enqueue();native=self.api.queue.complete
  def interrupted(*args,**kwargs):native(*args,**kwargs);raise RuntimeError('Synthetic reply interruption after commit')
  with patch.object(self.api.queue,'complete',side_effect=interrupted):done=self.process()
  self.assertEqual(done['state'],'succeeded');self.assertEqual(done['attempts'],1);self.assertEqual(self.revision(),3);self.assertEqual(self.process(),{'state':'idle'})
 def test_three_failed_effects_exhaust_budget_without_partial_revisions(self):
  job=self.enqueue();native=self.api.execution.apply
  def fail_after_edit(*args,**kwargs):native(*args,**kwargs);raise RuntimeError('Synthetic local interruption')
  with patch.object(self.api.execution,'apply',side_effect=fail_after_edit):
   for attempt in range(1,4):
    value=self.process();self.assertEqual(value['attempts'],attempt);self.assertEqual(value['state'],'failed' if attempt==3 else 'retry_wait');self.assertEqual(self.revision(),2);self.f.clock.now+=100
  self.assertEqual(self.enqueue()['id'],job['id']);self.assertEqual(self.process(),{'state':'idle'})
 def test_lock_change_before_claim_supersedes_without_edit(self):
  job=self.enqueue();f=self.f;KnowledgeLocks(f.store).set(f.admin,f.scope,target_kind='entity',target_id=self.h.entities[0],locked=True,expected_revision=0,reason='Manual hold after enqueue',operation_id='execution-task-lock')
  self.assertEqual(self.process(),{'state':'idle'});self.assertEqual(self.api.get(f.agent,f.scope,job['id'])['state'],'superseded');self.assertEqual(self.revision(),2)
 def test_verification_policy_change_before_claim_supersedes(self):
  from seraph_platform.automation import AutomationPolicy
  job=self.enqueue();f=self.f;AutomationPolicy(f.store).configure(f.admin,f.scope,values=dict(auto_verify=True,verify_below=.7),expected_revision=0,reason='Updated verification policy',operation_id='execution-task-policy')
  self.assertEqual(self.process(),{'state':'idle'});self.assertEqual(self.api.get(f.agent,f.scope,job['id'])['state'],'superseded');self.assertEqual(self.revision(),2)
 def test_reclaimed_lease_fences_old_worker_and_changes_once(self):
  job=self.enqueue();f=self.f;old=self.api.queue.claim(f.agent,f.scope,kinds=[KIND],lease_seconds=1);f.clock.now+=2;done=self.process()
  self.assertEqual((done['state'],done['attempts']),('succeeded',2));self.assertEqual(self.revision(),3)
  with self.assertRaises(PlatformError):self.api.queue.complete(f.agent,f.scope,job['id'],old['fencing_token'],result={})
 def test_expired_lease_during_effect_rolls_back_knowledge_and_root_receipt(self):
  job=self.enqueue();f=self.f;native=self.api.execution.apply
  def expiry(*args,**kwargs):result=native(*args,**kwargs);f.clock.now+=601;return result
  with patch.object(self.api.execution,'apply',side_effect=expiry),self.assertRaises(PlatformError) as error:self.process()
  self.assertEqual(error.exception.code,'STALE_LEASE');self.assertEqual(self.revision(),2);self.assertIsNone(self.api.get(f.agent,f.scope,job['id'])['result']);self.assertEqual(self.process()['state'],'succeeded');self.assertEqual(self.revision(),3)
 def test_unbound_payload_and_scope_permissions_do_not_execute(self):
  f=self.f;job=self.api.queue.enqueue(f.agent,f.scope,kind=KIND,dedupe_key='unbound-native-execution',payload={},input_versions=[]);self.assertEqual(job['state'],'superseded');self.assertEqual(self.process(),{'state':'idle'})
  with self.assertRaises(PlatformError):self.api.enqueue(f.agent,f.private,assessment_job_id=self.h.key)
  f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read','work']);before=list(f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.enqueue()
  with self.assertRaises(PlatformError):self.process()
  self.assertEqual(list(f.store.db.iterdump()),before)

 def test_held_disposition_has_receipt_but_does_not_edit_knowledge(self):
  f=self.f;KnowledgeLocks(f.store).set(f.admin,f.scope,target_kind='entity',target_id=self.h.entities[0],locked=True,expected_revision=0,reason='Preserve content',operation_id='execution-initial-hold')
  job=self.enqueue();done=self.process();self.assertEqual(done['state'],'succeeded');self.assertFalse(done['result']['knowledge_changed']);self.assertEqual(done['result']['items'][0]['reason'],'MANUAL_LOCK');self.assertEqual(self.revision(),2);self.assertEqual(self.api.get(f.agent,f.scope,job['id']),done)
 def test_unlock_creates_new_prerequisite_generation_without_resetting_old_job(self):
  first=self.enqueue();f=self.f;locks=KnowledgeLocks(f.store)
  locks.set(f.admin,f.scope,target_kind='entity',target_id=self.h.entities[0],locked=True,expected_revision=0,reason='Pause edits',operation_id='execution-generation-lock');self.process()
  locks.set(f.admin,f.scope,target_kind='entity',target_id=self.h.entities[0],locked=False,expected_revision=1,reason='Resume edits',operation_id='execution-generation-unlock')
  second=self.enqueue();self.assertNotEqual(first['id'],second['id']);self.assertEqual(self.api.get(f.agent,f.scope,first['id'])['state'],'superseded');self.assertEqual(self.process()['state'],'succeeded');self.assertEqual(self.revision(),3)
 def test_generic_success_without_native_execution_receipt_is_not_reported_as_verified(self):
  from seraph_platform.core import digest
  job=self.enqueue();f=self.f;lease=self.api.queue.claim(f.agent,f.scope,kinds=[KIND]);marker=dict(schema='seraph.adjustment-execution-completion/1',job_id=job['id'],payload_digest=digest(job['payload']))
  self.api.queue.complete(f.agent,f.scope,job['id'],lease['fencing_token'],result=marker)
  with self.assertRaises(PlatformError) as error:self.api.get(f.agent,f.scope,job['id'])
  self.assertEqual(error.exception.code,'IMPORT_INTEGRITY');self.assertEqual(self.revision(),2)
 def test_wrong_expected_preview_digest_is_terminal_without_a_partial_effect(self):
  job=self.enqueue();f=self.f;payload=dict(job['payload'],expected_digest='0'*64)
  wrong=self.api.queue.enqueue(f.agent,f.scope,kind=KIND,dedupe_key='adjust-execute:'+digest(payload),payload=payload,input_versions=job['input_versions'])
  self.api.queue.cancel(f.agent,f.scope,job['id']);done=self.process();self.assertEqual(done['id'],wrong['id']);self.assertEqual(done['state'],'failed');self.assertEqual(done['error_code'],'REVISION_CONFLICT');self.assertEqual(self.revision(),2)

 def test_invalid_effect_output_rolls_back_before_failure_is_recorded(self):
  self.enqueue();native=self.api.execution.apply
  def broken(*args,**kwargs):
   result=native(*args,**kwargs);result['knowledge_changed']=False;return result
  with patch.object(self.api.execution,'apply',side_effect=broken):done=self.process()
  self.assertEqual(done['state'],'failed');self.assertEqual(done['error_code'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.revision(),2);self.assertIsNone(done['result'])

 def test_generic_queue_cannot_expand_native_three_attempt_budget(self):
  original=self.enqueue();f=self.f;payload=dict(original['payload'],expected_digest='1'*64)
  invalid=self.api.queue.enqueue(f.agent,f.scope,kind=KIND,dedupe_key='adjust-execute:'+digest(payload),payload=payload,input_versions=original['input_versions'],max_attempts=100)
  self.api.queue.cancel(f.agent,f.scope,original['id']);done=self.process()
  self.assertEqual(done['id'],invalid['id']);self.assertEqual(done['state'],'failed');self.assertEqual(done['error_code'],'ADJUSTMENT_TASK_INVALID');self.assertEqual(done['attempts'],1);self.assertEqual(self.revision(),2)
