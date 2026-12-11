"""High-impact evidence preparation cannot use model scores or aliases as proof."""
import unittest
import test_adjustment_execution as fixtures
from seraph_platform.adjustment_entity_support import EntityChangeSupport
from seraph_platform.adjustment_policy import AdjustmentPolicy,DEFAULTS,HIGH_IMPACT_DEFAULTS
from seraph_platform.promotion import Promotion,DEFAULTS as PROMOTION_DEFAULTS
from seraph_platform.knowledge_locks import KnowledgeLocks
from seraph_platform import PlatformError

class EntitySupportTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentExecutionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=EntityChangeSupport(self.f.store)
 def build(self,field='name',enabled=True,independent=1,**kw):
  f=self.f;AdjustmentPolicy(f.store).configure(f.admin,f.scope,values=dict(DEFAULTS,high_impact=dict(HIGH_IMPACT_DEFAULTS,**{'rename' if field=='name' else 'retype':enabled})),expected_revision=0,reason='Synthetic high action intent',operation_id='high-policy')
  Promotion(f.store).policy_configure(f.admin,f.scope,values=dict(PROMOTION_DEFAULTS,min_independent_sources=independent),expected_revision=0,reason='Synthetic evidence policy',operation_id='high-evidence-policy')
  self.h.build(support_field=field,support_value='Renamed host' if field=='name' else 'server',**kw)
 def get(self):return self.api.preview(self.f.agent,self.f.scope,assessment_job_id=self.h.key)
 def test_rename_and_retype_exact_native_facts_are_supported_without_writes(self):
  self.build();before=list(self.f.store.db.iterdump());calls=list(self.h.calls);value=self.get();self.assertEqual(value['items'][0]['state'],'supported');self.assertEqual(value['items'][0]['supports'][0]['field'],'name');self.assertFalse(value['automatic_write_authorized']);self.assertFalse(value['knowledge_changed']);self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertEqual(self.h.calls,calls)
 def test_retype_has_its_own_exact_fact_and_switch(self):
  self.build(field='type_key');value=self.get();self.assertEqual(value['items'][0]['state'],'supported');self.assertEqual(value['items'][0]['supports'][0]['field'],'type_key')
 def test_disabled_high_action_never_uses_model_confidence(self):
  self.build(enabled=False);self.assertEqual(self.get()['items'][0]['reason'],'ACTION_DISABLED')
 def test_missing_original_identity_review_is_held(self):
  self.build(identity=False);self.assertEqual(self.get()['items'][0]['reason'],'IDENTITY_REVIEW_REQUIRED')
 def test_native_independent_source_policy_cannot_be_bypassed(self):
  self.build(independent=2);self.assertEqual(self.get()['items'][0]['reason'],'VERIFIED_ORIGINAL_FACT_REQUIRED')
 def test_low_native_confidence_and_changed_meaning_are_held(self):
  self.build(confidence=.2);self.assertEqual(self.get()['items'][0]['reason'],'VERIFIED_ORIGINAL_FACT_REQUIRED')
 def test_changed_meaning_is_not_a_supported_metadata_change(self):
  self.build(meaning='changed');self.assertEqual(self.get()['items'][0]['reason'],'SEMANTIC_REVIEW_REQUIRED')
 def test_manual_lock_and_cross_scope_fail_closed(self):
  self.build();f=self.f;KnowledgeLocks(f.store).set(f.admin,f.scope,target_kind='entity',target_id=self.h.entities[0],locked=True,expected_revision=0,reason='Synthetic hold',operation_id='high-hold');self.assertEqual(self.get()['items'][0]['reason'],'MANUAL_LOCK')
  with self.assertRaises(PlatformError):self.api.preview(f.agent,f.private,assessment_job_id=self.h.key)
 def test_unrelated_native_fact_does_not_authorize_a_rename(self):
  f=self.f;AdjustmentPolicy(f.store).configure(f.admin,f.scope,values=dict(DEFAULTS,high_impact=dict(HIGH_IMPACT_DEFAULTS,rename=True)),expected_revision=0,reason='Synthetic intent',operation_id='high-policy');self.h.build(rename=True);self.assertEqual(self.get()['items'][0]['reason'],'EXACT_NATIVE_FACT_REQUIRED')

 def test_assertion_lock_blocks_exact_fact_without_changing_any_data(self):
  self.build();f=self.f;KnowledgeLocks(f.store).set(f.admin,f.scope,target_kind='assertion',target_id=self.h.assertions[0],locked=True,expected_revision=0,reason='Synthetic support hold',operation_id='high-support-hold');before=list(f.store.db.iterdump());self.assertEqual(self.get()['items'][0]['reason'],'VERIFIED_ORIGINAL_FACT_REQUIRED');self.assertEqual(list(f.store.db.iterdump()),before)
 def test_later_entity_revision_makes_original_assessment_unusable(self):
  self.build();f=self.f;f.store.revise_entity(f.admin,f.scope,self.h.entities[0],name='Concurrent name',description='Concurrent edit',expected_revision=2,reason='Synthetic edit',operation_id='high-concurrent-edit')
  with self.assertRaises(PlatformError):self.get()
 def test_revoked_work_permission_does_not_allow_preparation(self):
  self.build();f=self.f;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read'])
  with self.assertRaises(PlatformError):self.get()
