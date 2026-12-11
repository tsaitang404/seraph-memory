"""Durable exact coalescence inputs use existing native idempotency and guards."""
import sqlite3,unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import request_authority
from seraph_platform.assertion_coalescence import AssertionCoalescence
from seraph_platform.assertion_coalescence_preparation import AssertionCoalescencePreparation,SCHEMA
from seraph_platform.identity_fact_retention import checkpoint
from seraph_platform.knowledge_locks import KnowledgeLocks
import test_assertion_identity_links as fixtures

class CoalescencePreparationTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.AssertionIdentityLinkTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.f.link();self.api=AssertionCoalescencePreparation(self.f.store);self.plan=self.preview()
 def preview(self):
  f=self.f
  return AssertionCoalescence(f.store).evidence_plan(f.f.admin,f.f.scope,assertion_id=f.a)
 def prepare(self,**changes):
  f=self.f;args=dict(assertion_id=f.a,preview_digest=self.plan['plan_digest'],reason='Synthetic exact input preparation',operation_id='prepare-native-coalescence',confirm_prepare=True);args.update(changes)
  return self.api.prepare(f.f.admin,f.f.scope,**args)
 def inspect(self):
  f=self.f
  return self.api.inspect(f.f.admin,f.f.scope,operation_id='prepare-native-coalescence')
 def lock(self):
  f=self.f
  return KnowledgeLocks(f.store).set(f.f.admin,f.f.scope,target_kind='assertion',target_id=f.a,locked=True,expected_revision=0,reason='Synthetic later hold',operation_id='hold-prepared-coalescence')
 def test_native_journal_only_exact_retry_and_reopen(self):
  f=self.f
  with f.store.transaction(read_only=True):before=checkpoint(f.store,f.f.scope,[f.a,f.b])
  job_count=f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0];operation_count=f.store.db.execute('SELECT count(*) FROM operations').fetchone()[0]
  result=self.prepare();self.assertEqual(result['schema'],SCHEMA);self.assertFalse(result['executable']);self.assertEqual(result['plan'],self.plan);self.assertTrue(self.inspect()['inputs_current']);self.assertEqual(self.preview(),self.plan)
  snapshot=f.snapshot();self.assertEqual(result,self.prepare());self.assertEqual(snapshot,f.snapshot())
  self.assertEqual(f.store.db.execute('SELECT count(*) FROM operations').fetchone()[0],operation_count+1);self.assertEqual(f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],job_count)
  with f.store.transaction(read_only=True):self.assertEqual(before,checkpoint(f.store,f.f.scope,[f.a,f.b]))
  with closing(PlatformStore(f.store.path,clock=f.store.clock)) as store:self.assertEqual(AssertionCoalescencePreparation(store).inspect(f.f.admin,f.f.scope,operation_id='prepare-native-coalescence')['receipt'],result)
 def test_changed_operation_intent_refuses_without_new_record(self):
  self.prepare();before=self.f.snapshot()
  with self.assertRaises(PlatformError) as caught:self.prepare(reason='Synthetic different preparation intent')
  self.assertEqual(caught.exception.code,'OPERATION_REUSED');self.assertEqual(before,self.f.snapshot())
 def test_stale_preview_and_held_fresh_preview_do_not_prepare(self):
  self.lock();before=self.f.snapshot()
  with self.assertRaises(PlatformError) as caught:self.prepare()
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.f.snapshot())
  with self.assertRaises(PlatformError) as caught:self.prepare(preview_digest=self.preview()['plan_digest'])
  self.assertEqual(caught.exception.code,'ASSERTION_PREPARATION_HELD');self.assertEqual(before,self.f.snapshot())
 def test_later_hold_keeps_historical_receipt_but_marks_inputs_stale(self):
  result=self.prepare();self.lock();before=self.f.snapshot();state=self.inspect();self.assertEqual(state['receipt'],result);self.assertFalse(state['inputs_current']);self.assertEqual(state['reason_code'],'PREPARATION_INPUT_CHANGED');self.assertFalse(state['executable']);self.assertEqual(self.prepare(),result);self.assertEqual(before,self.f.snapshot())
 def test_permission_ceiling_rechecked_before_replay(self):
  f=self.f;self.prepare();before=f.snapshot()
  with request_authority([f.f.scope],['admin','read','write']),self.assertRaises(PlatformError) as caught:self.prepare()
  self.assertEqual(caught.exception.code,'INSUFFICIENT_SCOPE');self.assertEqual(before,f.snapshot())
 def test_confirmation_exact_ids_and_private_actor_scope(self):
  f=self.f;before=f.snapshot()
  for changes in (dict(confirm_prepare=False),dict(assertion_id=' '+f.a),dict(preview_digest='invalid')):
   with self.subTest(changes=changes),self.assertRaises(PlatformError):self.prepare(**changes)
  with self.assertRaises(PlatformError):self.api.prepare(f.f.agent,f.f.scope,assertion_id=f.a,preview_digest=self.plan['plan_digest'],reason='Synthetic denied',operation_id='denied-prepare',confirm_prepare=True)
  self.assertEqual(before,f.snapshot())
 def test_native_receipt_commit_failure_rolls_back_and_retry_succeeds(self):
  f=self.f;f.store.db.execute("CREATE TRIGGER deny_coalescence_receipt BEFORE INSERT ON operations WHEN json_valid(NEW.result_json) AND json_extract(NEW.result_json,'$.schema')='seraph.assertion-coalescence-preparation/2' BEGIN SELECT RAISE(ABORT,'Synthetic receipt commit failure'); END")
  before=f.snapshot()
  with self.assertRaises(sqlite3.IntegrityError):self.prepare()
  self.assertEqual(before,f.snapshot());f.store.db.execute('DROP TRIGGER deny_coalescence_receipt');self.assertEqual(self.prepare()['status'],'prepared_inputs')
 def test_receipt_byte_budget_is_checked_before_native_insert(self):
  before=self.f.snapshot()
  with patch('seraph_platform.assertion_coalescence_preparation.MAX_BYTES',1),self.assertRaises(PlatformError) as caught:self.prepare()
  self.assertEqual(caught.exception.code,'ASSERTION_COALESCENCE_LIMIT');self.assertEqual(before,self.f.snapshot())
 def test_other_native_command_is_not_a_preparation_receipt(self):
  f=self.f;before=f.snapshot()
  with self.assertRaises(PlatformError) as caught:self.api.inspect(f.f.admin,f.f.scope,operation_id='identity-decision')
  self.assertEqual(caught.exception.code,'ASSERTION_PREPARATION_INTEGRITY');self.assertEqual(before,f.snapshot())
 def test_missing_operation_history_guard_refuses_preparation(self):
  f=self.f;f.store.db.execute('DROP TRIGGER immutable_operations_update');before=f.snapshot()
  with self.assertRaises(PlatformError) as caught:self.prepare()
  self.assertEqual(caught.exception.code,'ASSERTION_PREPARATION_INTEGRITY');self.assertEqual(before,f.snapshot())
