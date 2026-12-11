"""Queue lifecycle may preserve inputs; native business mutations never do."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformStore
from seraph_platform.queue import JobQueue
import test_assertion_coalescence_preparation as fixtures

class PreparationQueueJournalTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoalescencePreparationTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.store=self.f.store;self.receipt=self.h.prepare();self.queue=JobQueue(self.store)
 def enqueue(self,key='coalescence-validation'):
  return self.queue.enqueue(self.f.f.admin,self.f.f.scope,kind='synthetic.coalescence-input-check',dedupe_key=key,payload={'preparation_operation_id':self.receipt['operation_id']})
 def current(self):return self.h.inspect()['inputs_current']
 def test_enqueue_claim_heartbeat_complete_remain_fresh_without_adoption(self):
  job=self.enqueue();self.assertTrue(self.current());lease=self.queue.claim(self.f.f.admin,self.f.f.scope,job_id=job['id']);self.assertIsNotNone(lease);self.assertTrue(self.current());self.queue.heartbeat(self.f.f.admin,self.f.f.scope,job['id'],lease['fencing_token']);self.assertTrue(self.current());self.queue.complete(self.f.f.admin,self.f.f.scope,job['id'],lease['fencing_token'],result={'checked_only':True});state=self.h.inspect();self.assertTrue(state['inputs_current']);self.assertFalse(state['executable']);self.assertFalse(state['evidence_adopted'])
 def test_retry_reclaim_and_reopen_keep_original_inputs(self):
  job=self.enqueue();lease=self.queue.claim(self.f.f.admin,self.f.f.scope,job_id=job['id']);self.queue.retry(self.f.f.admin,self.f.f.scope,job['id'],lease['fencing_token'],error_code='SYNTHETIC_RETRY');self.assertTrue(self.current());now=self.store.clock();self.store.clock=lambda:now+10;second=self.queue.claim(self.f.f.admin,self.f.f.scope,job_id=job['id']);self.assertGreater(second['fencing_token'],lease['fencing_token']);self.assertTrue(self.current())
  other=PlatformStore(self.store.path,clock=self.store.clock)
  try:
   from seraph_platform.assertion_coalescence_preparation import AssertionCoalescencePreparation
   self.assertTrue(AssertionCoalescencePreparation(other).inspect(self.f.f.admin,self.f.f.scope,operation_id=self.receipt['operation_id'])['inputs_current'])
  finally:other.close()
 def test_business_change_then_queue_updates_cannot_hide_stale_inputs(self):
  job=self.enqueue();self.h.lock();lease=self.queue.claim(self.f.f.admin,self.f.f.scope,job_id=job['id']);self.queue.heartbeat(self.f.f.admin,self.f.f.scope,job['id'],lease['fencing_token']);self.assertFalse(self.current())
 def test_other_native_command_invalidates_even_if_plan_semantics_equal(self):
  # A native command receipt is outside the narrow housekeeping contract,
  # including a second preparation with the same visible semantic inputs.
  self.h.prepare(operation_id='second-native-preparation');self.enqueue();self.assertFalse(self.current())
 def test_unknown_journal_event_is_not_treated_as_queue_housekeeping(self):
  self.enqueue()
  # Simulate an independently tracked metadata write outside the queue.
  with self.store.transaction():self.store.db.execute("UPDATE platform_meta SET value=value WHERE key='schema_version'")
  self.assertFalse(self.current())
 def test_missing_prefix_and_event_budget_refuse_without_repair(self):
  self.enqueue()
  with patch('seraph_platform.assertion_preparation_journal.MAX_EVENTS',0):self.assertFalse(self.current())
  # Actual native retention is legal, but a missing prior anchor cannot prove
  # that the intervening business history was empty.
  from seraph_platform.assertion_preparation_journal import queue_only
  observation=dict(self.receipt['queue_observation']);observation['high_water']-=1
  with self.store.transaction(read_only=True):self.assertFalse(queue_only(self.store,observation,workspace=self.receipt['workspace_id'],principal=self.receipt['principal_id'],operation=self.receipt['operation_id']))
 def test_schema_change_refuses_unchanged_visible_knowledge(self):
  self.enqueue();self.store.db.execute('CREATE INDEX synthetic_preparation_schema_change ON jobs(state)');self.assertFalse(self.current())
 def test_other_queue_activity_is_not_executor_exclusivity(self):
  self.enqueue();other=self.enqueue('another-independent-queue-item');self.queue.claim(self.f.f.admin,self.f.f.scope,job_id=other['id']);self.assertTrue(self.current());self.assertFalse(self.h.inspect()['executable'])

 def test_schema_byte_budget_refuses_without_partial_receipt(self):
  from seraph_platform import PlatformError
  before=self.f.snapshot()
  with patch('seraph_platform.assertion_preparation_journal.MAX_SCHEMA_BYTES',1),self.assertRaises(PlatformError) as caught:self.h.prepare(operation_id='oversize-schema-observation')
  self.assertEqual(caught.exception.code,'ASSERTION_COALESCENCE_LIMIT');self.assertEqual(before,self.f.snapshot())
 def test_v1_native_preparation_stays_readable_but_has_no_queue_waiver(self):
  from seraph_platform.assertion_coalescence_preparation import KIND
  legacy=dict(self.receipt);legacy.pop('queue_observation');legacy['schema']='seraph.assertion-coalescence-preparation/1';legacy['operation_id']='legacy-native-preparation'
  self.store._command(self.f.f.admin,self.f.f.scope,'admin',legacy['operation_id'],KIND,legacy['request'],lambda:legacy)
  api=self.h.api;before=api.inspect(self.f.f.admin,self.f.f.scope,operation_id=legacy['operation_id']);self.assertTrue(before['inputs_current']);self.enqueue();after=api.inspect(self.f.f.admin,self.f.f.scope,operation_id=legacy['operation_id']);self.assertEqual(after['receipt'],legacy);self.assertFalse(after['inputs_current'])
