"""Durable mapping suspension restricts existing writers without changing notes."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.trilium_sync_pause import TriliumSyncPause
import test_entity_merge_imports as fixtures

class TriliumSyncPauseTests(unittest.TestCase):
 def setUp(self):
  self.h=h=fixtures.ImportedMergeTests();self.addCleanup(h.doCleanups);h.setUp()
  self.store=h.store;self.f=h.f;self.sync,self.document,self.mapping=h.bind_sync_note(0);self.api=TriliumSyncPause(self.store)
 def get(self):return self.api.get(self.f.admin,self.f.scope,mapping_id=self.mapping)
 def set(self,paused=True,expected_pause_revision=0,operation_id='pause-note',**kw):
  args=dict(mapping_id=self.mapping,expected_mapping_revision=1,expected_pause_revision=expected_pause_revision,paused=paused,reason='Synthetic note suspension',operation_id=operation_id,confirm_change=True);args.update(kw)
  return self.api.set(self.f.admin,self.f.scope,**args)
 def snapshot(self):
  return {t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t)] for t in ('trilium_sync_maps','trilium_sync_baselines','migration_decision_events','operations','outbox','assertion_revisions')}
 def test_pause_and_release_are_durable_exact_and_preserve_baselines_and_binding(self):
  before=self.snapshot();self.assertFalse(self.get()['paused']);record=self.set();self.assertTrue(record['paused']);self.assertEqual(record,self.set())
  self.assertTrue(self.sync.get(self.f.admin,self.f.scope,mapping_id=self.mapping)['sync_write_blocked']);self.assertTrue(self.get()['paused'])
  reader=self.store.open_reader()
  try:self.assertTrue(TriliumSyncPause(reader).get(self.f.admin,self.f.scope,mapping_id=self.mapping)['paused'])
  finally:reader.close()
  released=self.set(False,1,'resume-note');self.assertFalse(released['paused']);self.assertFalse(released['synchronization_enabled']);self.assertFalse(self.get()['paused'])
  self.assertNotIn('sync_write_blocked',self.sync.get(self.f.admin,self.f.scope,mapping_id=self.mapping))
  after=self.snapshot()
  for table in ('trilium_sync_maps','trilium_sync_baselines','migration_decision_events','assertion_revisions'):self.assertEqual(before[table],after[table])
 def test_old_pause_replay_does_not_override_a_later_release(self):
  record=self.set();self.set(False,1,'resume-note');before=self.snapshot();self.assertEqual(self.set(),record);self.assertFalse(self.get()['paused']);self.assertEqual(before,self.snapshot())
 def test_prepare_and_prepared_acknowledgement_cannot_bypass_pause(self):
  plan=self.sync.prepare(self.f.admin,self.f.scope,mapping_id=self.mapping,expected_revision=1,note_document=self.document,manual_html='<p>Synthetic manual</p>',remote_revision='synthetic-v1',operation_id='before-pause-plan')
  self.set();before=self.snapshot()
  for action in (lambda:self.sync.prepare(self.f.admin,self.f.scope,mapping_id=self.mapping,expected_revision=1,note_document=self.document,manual_html='<p>Synthetic manual</p>',remote_revision='synthetic-v1',operation_id='after-pause-plan'),lambda:self.sync.acknowledge(self.f.admin,self.f.scope,plan_id=plan['plan_id'],expected_revision=1,operation_id='paused-ack')):
   with self.assertRaises(PlatformError) as error:action()
   self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_REQUIRED')
  self.assertEqual(before,self.snapshot())
 def test_release_invalidates_old_plans_instead_of_reusing_them(self):
  plan=self.sync.prepare(self.f.admin,self.f.scope,mapping_id=self.mapping,expected_revision=1,note_document=self.document,manual_html='<p>Synthetic manual</p>',remote_revision='synthetic-v1',operation_id='before-pause-plan')
  self.set();self.set(False,1,'resume-note')
  with self.assertRaises(PlatformError) as error:self.sync.acknowledge(self.f.admin,self.f.scope,plan_id=plan['plan_id'],expected_revision=1,operation_id='stale-after-resume')
  self.assertEqual(error.exception.code,'TRILIUM_PLAN_STALE')
 def test_read_admin_cannot_change_suspension(self):
  with request_authority([self.f.scope],{'admin','read'}):
   self.assertFalse(self.get()['paused'])
   with self.assertRaises(PlatformError):self.set()
 def test_stale_versions_missing_confirmation_and_changed_retries_are_rejected(self):
  self.set();before=self.snapshot()
  for args in ({'operation_id':'stale-new'}, {'operation_id':'bad-baseline','expected_pause_revision':1,'expected_mapping_revision':2,'paused':False},{'confirm_change':False},{'reason':'Different reason'}):
   with self.assertRaises(PlatformError):self.set(**args)
  self.assertEqual(before,self.snapshot())
 def test_unchanged_state_is_not_recorded_as_another_transition(self):
  before=self.snapshot()
  with self.assertRaises(PlatformError):self.set(False,0,'already-active')
  self.assertEqual(before,self.snapshot());self.set();before=self.snapshot()
  with self.assertRaises(PlatformError):self.set(True,1,'already-paused')
  self.assertEqual(before,self.snapshot())
 def test_late_event_failure_rolls_back_suspension(self):
  before=self.snapshot();native=self.store._event
  def event(*args,**kw):
   result=native(*args,**kw)
   if args[1]=='trilium_sync_pause':raise RuntimeError('Synthetic late pause failure')
   return result
  with patch.object(self.store,'_event',side_effect=event),self.assertRaises(RuntimeError):self.set()
  self.assertEqual(before,self.snapshot());self.assertFalse(self.get()['paused'])
 def test_corrupt_or_mutable_receipt_ledger_never_reports_a_safe_release(self):
  self.set();self.store.db.execute('DROP TRIGGER immutable_operations_update')
  self.store.db.execute("UPDATE operations SET result_json='{}' WHERE operation_id='pause-note'")
  with self.assertRaises(PlatformError):self.get()
  with self.assertRaises(PlatformError):self.sync.get(self.f.admin,self.f.scope,mapping_id=self.mapping)
 def test_releasing_pause_does_not_release_a_separate_identity_fence(self):
  self.set();self.h.plan=self.h.preview();self.h.apply();self.set(False,1,'resume-after-merge')
  self.assertTrue(self.sync.get(self.f.admin,self.f.scope,mapping_id=self.mapping)['sync_write_blocked']);self.assertFalse(self.get()['paused'])
 def test_boolean_and_version_schemas_match_server_contract(self):
  from seraph_platform.service import ToolService
  schemas={d['name']:d['inputSchema'] for d in ToolService(self.store,[]).descriptors()};p=schemas['trilium_sync_pause_set']['properties']
  for key in ('paused','confirm_change'):self.assertEqual(p[key]['type'],'boolean')
  self.assertEqual(p['expected_mapping_revision'],{'type':'integer','minimum':1});self.assertEqual(p['expected_pause_revision'],{'type':'integer','minimum':0})

 def test_existing_remote_intent_is_blocked_before_network_access(self):
  import test_trilium_delivery as delivery_fixture
  h=delivery_fixture.DeliveryTests();self.addCleanup(h.doCleanups);h.setUp()
  mapping=h.base.f.mapping;api=TriliumSyncPause(h.store)
  api.set(h.session,h.scope,mapping_id=mapping,expected_mapping_revision=1,expected_pause_revision=0,paused=True,reason='Synthetic pause before send',operation_id='pause-queued-note',confirm_change=True)
  before=len(h.remote.calls)
  with self.assertRaises(PlatformError) as error:h.send()
  self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_REQUIRED');self.assertEqual(len(h.remote.calls),before);self.assertEqual(h.writes(),0)
 def test_pause_and_release_never_retire_uncertain_remote_attempts(self):
  import test_trilium_delivery as delivery_fixture
  from seraph_platform.trilium_connector import TriliumConnector
  from seraph_platform.sync_identity_interlock import inspect_sync_interlock
  h=delivery_fixture.DeliveryTests();self.addCleanup(h.doCleanups);h.setUp()
  with patch.object(TriliumConnector,'compare_replace',side_effect=RuntimeError('Synthetic interrupted remote attempt')),self.assertRaises(RuntimeError):h.send()
  mapping=h.base.f.mapping;api=TriliumSyncPause(h.store);entity=h.store.db.execute('SELECT entity_id FROM trilium_sync_maps WHERE id=?',(mapping,)).fetchone()[0]
  with h.store.transaction(read_only=True):before=inspect_sync_interlock(h.store,h.scope,[entity])
  self.assertTrue(before['blocked']);calls=len(h.remote.calls)
  for state,version,operation in ((True,0,'pause-uncertain-note'),(False,1,'release-local-pause')):
   value=api.set(h.session,h.scope,mapping_id=mapping,expected_mapping_revision=1,expected_pause_revision=version,paused=state,reason='Synthetic local suspension only',operation_id=operation,confirm_change=True)
   self.assertFalse(value['remote_attempts_cancelled']);self.assertFalse(value['synchronization_enabled'])
  with h.store.transaction(read_only=True):after=inspect_sync_interlock(h.store,h.scope,[entity])
  self.assertEqual(before,after);self.assertEqual(len(h.remote.calls),calls)
 def test_identity_review_delivery_cannot_bypass_explicit_pause(self):
  import test_trilium_identity_delivery as delivery_fixture
  h=delivery_fixture.IdentityDeliveryTests();self.addCleanup(h.doCleanups);h.setUp();api=TriliumSyncPause(h.store)
  api.set(h.session,h.scope,mapping_id=h.mapping,expected_mapping_revision=1,expected_pause_revision=0,paused=True,reason='Synthetic identity delivery pause',operation_id='pause-identity-delivery',confirm_change=True)
  calls=len(h.remote.calls)
  with self.assertRaises(PlatformError):h.send()
  self.assertEqual(len(h.remote.calls),calls);self.assertEqual(h.changed,0)
 def test_suspending_one_existing_note_does_not_suspend_an_independent_note(self):
  _,_,other=self.h.bind_sync_note(1);self.set()
  self.assertNotIn('sync_write_blocked',self.sync.get(self.f.admin,self.f.scope,mapping_id=other))
  self.assertFalse(self.api.get(self.f.admin,self.f.scope,mapping_id=other)['paused'])
  self.assertTrue(self.sync.get(self.f.admin,self.f.scope,mapping_id=self.mapping)['sync_write_blocked'])
