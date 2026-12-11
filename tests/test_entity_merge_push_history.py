"""Full core migration with real loopback fake-CAS push histories, no online IO."""
import unittest
from seraph_platform import PlatformError
from seraph_platform.entity_merge_core import CoreEntityMerge
from seraph_platform.entity_merge_preview import EntityMergePreview
from seraph_platform.entity_merge_imports import IMPORT_TABLES
from seraph_platform.trust import EvidenceTrust
import test_sync_identity_interlock as fixtures

class PushHistoryMergeTests(unittest.TestCase):
 def setUp(self):
  fixture=self.fixture=fixtures.SyncIdentityInterlockTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
  self.h=h=fixture.h;self.store=h.store;self.scope=h.scope;self.session=h.session
  self.source=fixture.entity;self.target=fixture.target;self.source_revision=fixture.source_revision
  trust=EvidenceTrust(self.store)
  for entity,version in ((self.source,self.source_revision),(self.target,1)):
   key=self.store.db.execute('SELECT namespace,external_key FROM entity_keys WHERE entity_id=?',(entity,)).fetchone()
   trust.identity_attest(self.session,self.scope,entity,entity_revision=version,expected_attestation_revision=0,status='verified',namespace=key[0],external_key=key[1],reason='Synthetic manual identity',operation_id='verify-'+entity)
  self.proof=self.store.record_source(self.session,self.scope,system='manual.identity',external_id='push-merge',content='Synthetic same-entity evidence',operation_id='push-merge-proof')
  trust.source_attest(self.session,self.scope,self.proof['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='manual-review',origin_ref='synthetic://identity',reason='Synthetic proof',operation_id='verify-push-merge-proof')
  from seraph_platform.promotion import Promotion
  worker=Promotion(self.store)
  for _ in range(50):
   if worker.run_one(self.session,self.scope)['state']=='idle':break
  else:self.fail('Synthetic revalidation did not drain')
  f=h.base.f
  plan=f.sync.prepare_html(self.session,self.scope,mapping_id=f.mapping,expected_revision=1,raw_content=h.base.raw,remote_revision='blob1',operation_id='push-merge-plan')['plan_id']
  h.intent=h.base.stage(plan_id=plan,operation_id='push-merge-stage')['intent_id']
  self.api=CoreEntityMerge(self.store)
 def preview(self):return EntityMergePreview(self.store).preview(self.session,self.scope,source_entity_id=self.source,target_entity_id=self.target,expected_source_revision=self.source_revision,expected_target_revision=1)
 def apply(self,plan):return self.api._apply_local(self.session,self.scope,source_id=self.source,target_id=self.target,expected_source_revision=self.source_revision,expected_target_revision=1,plan_digest=plan['plan_digest'],decision_source_id=self.proof['source_id'],decision_source_revision=1,decision='same_real_entity',reason='Synthetic identity correction',operation_id='merge-push-history')
 def snapshot(self):return {table:[tuple(row) for row in self.store.db.execute('SELECT * FROM '+table)] for table in IMPORT_TABLES}
 def test_staged_unattempted_intent_is_retained_and_fenced_without_network(self):
  plan=self.preview();before=self.snapshot();calls=len(self.h.remote.calls);self.apply(plan)
  self.assertEqual(before,self.snapshot());self.assertEqual(len(self.h.remote.calls),calls)
  with self.assertRaises(PlatformError) as error:self.h.send()
  self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_REQUIRED');self.assertEqual(len(self.h.remote.calls),calls)
  self.api._compensate_local(self.session,self.scope,original_operation_id='merge-push-history',reason='Synthetic undo',operation_id='undo-push-history')
  self.assertEqual(before,self.snapshot());self.assertEqual(len(self.h.remote.calls),calls)
  with self.assertRaises(PlatformError) as error:self.h.send()
  self.assertEqual(error.exception.code,'TRILIUM_INTENT_STALE');self.assertEqual(len(self.h.remote.calls),calls)
 def test_unconfirmed_attempt_blocks_full_merge_even_after_negative_observation(self):
  h=self.h;native=h.remote.respond
  h.remote.respond=lambda payload:(503,{'error':'SYNTHETIC'}) if payload['action']=='compare_replace' else native(payload)
  h.send();plan=self.preview();self.assertTrue(plan['sync_interlock']['blocked']);before=self.snapshot();calls=len(h.remote.calls)
  with self.assertRaises(PlatformError) as error:self.apply(plan)
  self.assertEqual(error.exception.code,'SYNC_IDENTITY_IN_FLIGHT');self.assertEqual(before,self.snapshot());self.assertEqual(len(h.remote.calls),calls)
  from seraph_platform.entity_redirects import EntityRedirects
  self.assertFalse(EntityRedirects(self.store).resolve(self.session,self.scope,entity_id=self.source)['redirected'])
 def test_confirmed_push_history_and_baseline_survive_merge_and_undo(self):
  h=self.h;delivered=h.send();plan=self.preview();self.assertFalse(plan['sync_interlock']['blocked'])
  before=self.snapshot();calls=len(h.remote.calls);self.apply(plan);self.assertEqual(before,self.snapshot());self.assertEqual(len(h.remote.calls),calls)
  self.assertEqual(delivered,h.send());self.assertEqual(len(h.remote.calls),calls)
  self.api._compensate_local(self.session,self.scope,original_operation_id='merge-push-history',reason='Synthetic undo',operation_id='undo-push-history')
  self.assertEqual(before,self.snapshot());self.assertEqual(len(h.remote.calls),calls)
