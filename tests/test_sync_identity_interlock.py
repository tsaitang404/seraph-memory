"""Private identity transitions serialize with real local fake-CAS attempts."""
import threading,unittest
from concurrent.futures import ThreadPoolExecutor
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.sync_identity_interlock import inspect_sync_interlock
import test_trilium_delivery as fixtures

class SyncIdentityInterlockTests(unittest.TestCase):
 def setUp(self):
  h=self.h=fixtures.DeliveryTests();h.setUp();self.addCleanup(h.doCleanups);self.entity=h.base.f.entity
  entity=h.store.get_entity(h.session,h.scope,self.entity);self.source_revision=entity['current_revision']
  self.target=h.store.create_entity(h.session,h.scope,namespace='interlock',external_key='target',type_key=entity['type_key'],name='Canonical',operation_id='interlock-target')['entity_id']
  f=h.base.f
  plan=f.sync.prepare_html(h.session,h.scope,mapping_id=f.mapping,expected_revision=1,raw_content=h.base.raw,remote_revision='blob1',operation_id='interlock-observe')['plan_id']
  h.intent=h.base.stage(plan_id=plan,operation_id='interlock-stage')['intent_id']
 def inspect(self):
  with self.h.store.transaction(read_only=True):return inspect_sync_interlock(self.h.store,self.h.scope,[self.entity,self.target])
 def transition(self,store=None,**changes):
  h=self.h;store=store or h.store
  args=dict(source_id=self.entity,target_id=self.target,state='active',expected_redirect_revision=0,expected_source_revision=self.source_revision,expected_target_revision=1,reason='Synthetic',operation_id='private-identity')
  args.update(changes)
  with store.transaction():return EntityRedirects(store)._append_in_transaction(h.session,h.scope,**args)
 def rejected(self,code,call):
  with self.assertRaises(PlatformError) as error:call()
  self.assertEqual(error.exception.code,code)
 def test_staged_intent_is_not_an_attempt_and_private_transition_emits_event(self):
  self.assertFalse(self.inspect()['blocked']);result=self.transition();self.assertFalse(result['merge_complete'])
  self.assertEqual(EntityRedirects(self.h.store).resolve(self.h.session,self.h.scope,entity_id=self.entity)['canonical_id'],self.target)
  self.assertEqual(self.h.store.db.execute("SELECT COUNT(*) FROM outbox WHERE event_type='entity.identity_changed'").fetchone()[0],1)
 def test_managed_write_context_and_revision_checks(self):
  h=self.h;api=EntityRedirects(h.store)
  args=dict(source_id=self.entity,target_id=self.target,state='active',expected_redirect_revision=0,expected_source_revision=self.source_revision,expected_target_revision=1,reason='Synthetic',operation_id='invalid-context')
  self.rejected('ENTITY_REDIRECT_CONTEXT',lambda:api._append_in_transaction(h.session,h.scope,**args))
  with h.store.transaction(read_only=True):self.rejected('ENTITY_REDIRECT_CONTEXT',lambda:api._append_in_transaction(h.session,h.scope,**args))
  self.rejected('REVISION_CONFLICT',lambda:self.transition(expected_source_revision=self.source_revision+1))
  self.rejected('REVISION_CONFLICT',lambda:self.transition(expected_target_revision=2))
 def test_negative_remote_observation_does_not_retire_attempt(self):
  h=self.h;native=h.remote.respond
  h.remote.respond=lambda payload:(503,{'error':'SYNTHETIC'}) if payload['action']=='compare_replace' else native(payload)
  result=h.send();self.assertEqual(result['state'],'expected_present');report=self.inspect();self.assertTrue(report['blocked']);self.assertFalse(report['negative_observation_proves_settlement'])
  self.rejected('SYNC_IDENTITY_IN_FLIGHT',self.transition)
 def test_merge_preview_exposes_hold_without_enabling_private_transition(self):
  from seraph_platform.entity_merge_preview import EntityMergePreview
  from seraph_platform.service import ToolService
  h=self.h;native=h.remote.respond
  h.remote.respond=lambda payload:(503,{'error':'SYNTHETIC'}) if payload['action']=='compare_replace' else native(payload)
  h.send();before=h.store.db.total_changes
  result=EntityMergePreview(h.store).preview(h.session,h.scope,source_entity_id=self.entity,target_entity_id=self.target,expected_source_revision=self.source_revision,expected_target_revision=1)
  self.assertIn('SYNCHRONIZATION_IN_FLIGHT',result['blockers']);self.assertTrue(result['sync_interlock']['blocked']);self.assertFalse(result['execution_available']);self.assertEqual(before,h.store.db.total_changes)
  self.assertTrue(all(method.__name__!='_append_in_transaction' for method,_ in ToolService(h.store,[]).tools.values()))
 def test_confirmed_push_is_retired_by_exact_durable_receipt_and_baseline(self):
  h=self.h;h.send();self.assertFalse(self.inspect()['blocked']);self.transition()
 def test_identity_first_prevents_sender_before_any_remote_call(self):
  h=self.h;self.transition();calls=len(h.remote.calls)
  self.rejected('TRILIUM_IDENTITY_REVIEW_REQUIRED',h.send);self.assertEqual(calls,len(h.remote.calls));self.assertEqual(h.store.db.execute('SELECT COUNT(*) FROM trilium_push_attempts').fetchone()[0],0)
 def test_attempt_first_blocks_identity_on_independent_connection(self):
  h=self.h;entered=threading.Event();resume=threading.Event();native=h.remote.respond
  def respond(payload):
   if payload['action']=='capabilities':
    entered.set()
    if not resume.wait(5):raise AssertionError('Local interlock test did not resume')
   return native(payload)
  h.remote.respond=respond
  with ThreadPoolExecutor(max_workers=1) as executor:
   future=executor.submit(h.send)
   try:
    self.assertTrue(entered.wait(5))
    store=PlatformStore(h.store.path)
    try:self.rejected('SYNC_IDENTITY_IN_FLIGHT',lambda:self.transition(store))
    finally:store.close()
   finally:resume.set()
   self.assertEqual(future.result(timeout=5)['state'],'confirmed')
  self.transition();self.assertFalse(self.inspect()['blocked'])
 def test_release_is_guarded_and_preserves_original_history(self):
  self.transition();result=self.transition(target_id=None,state='released',expected_redirect_revision=1,expected_target_revision=None,operation_id='private-release')
  self.assertEqual(result['redirect_revision'],2);self.assertEqual(EntityRedirects(self.h.store).resolve(self.h.session,self.h.scope,entity_id=self.entity)['canonical_id'],self.entity)

class AdoptionIdentityInterlockTests(unittest.TestCase):
 def setUp(self):
  import test_trilium_adoption as adoption_fixtures
  h=self.h=adoption_fixtures.AdoptionTests();h.setUp();self.addCleanup(h.doCleanups)
 def inspect(self):
  h=self.h
  with h.store.transaction(read_only=True):return inspect_sync_interlock(h.store,h.scope,[h.entity])
 def test_attempted_unconfirmed_adoption_stays_held_after_negative_observation(self):
  h=self.h;staged=h.stage();self.assertFalse(self.inspect()['blocked']);native=h.remote.respond
  h.remote.respond=lambda payload:(503,{'error':'SYNTHETIC'}) if payload['action']=='compare_replace' else native(payload)
  result=h.send(staged['adoption_id']);self.assertEqual(result['state'],'expected_present');report=self.inspect()
  self.assertTrue(report['blocked']);self.assertEqual(len(report['unresolved_adoption_attempt_ids']),1)
 def test_confirmed_adoption_is_historical_completion_not_an_inflight_hold(self):
  h=self.h;staged=h.stage();self.assertEqual(h.send(staged['adoption_id'])['state'],'confirmed');self.assertFalse(self.inspect()['blocked'])
