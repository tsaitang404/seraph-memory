"""One assessed entity/knowledge batch commits completely or rolls back."""
import unittest
from unittest.mock import patch
import test_adjustment_knowledge_preparation as fixtures
from seraph_platform import PlatformError
from seraph_platform.adjustment_mixed import AdjustmentMixed
from seraph_platform.adjustment_composite_execution import AdjustmentCompositeExecution
from seraph_platform.adjustment_knowledge_execution import AdjustmentKnowledgeExecution
from seraph_platform.adjustment_policy import DEFAULTS,EXECUTION_DEFAULTS,HIGH_IMPACT_DEFAULTS
from seraph_platform.knowledge_views import KnowledgeViews
from seraph_platform.entity_aliases import EntityAliases
from seraph_platform.knowledge_locks import KnowledgeLocks
from seraph_platform.review import KnowledgeReview


class MixedAdjustmentTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgePreparationTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=AdjustmentMixed(self.f.store)
 def build(self,**kw):
  kw.setdefault('entity_patch',dict(description='This host runs a service.',add_tags=['production'],add_aliases=['Display host']))
  kw.setdefault('entity_meaning','equivalent');self.h.build(**kw);self.key=self.h.key;self.entity=self.h.h.entities[0];self.claim=self.h.h.assertions[0]
 def preview(self):return self.api.preview(self.f.agent,self.f.scope,assessment_job_id=self.key)
 def apply(self,p=None,session=None):
  p=p or self.preview();return self.api.apply(session or self.f.agent,self.f.scope,assessment_job_id=self.key,expected_digest=p['input_digest'],operation_id='native-mixed-batch')
 def dump(self):return list(self.f.store.db.iterdump())

 def test_original_proposal_prepared_read_only_without_relaxing_old_executors(self):
  self.build();before=self.dump();p=self.preview();self.assertEqual(p['state'],'ready');self.assertEqual({i['state'] for i in p['items']},{'ready'});self.assertFalse(p['automatic_write_authorized']);self.assertEqual(before,self.dump())
  for api in (AdjustmentCompositeExecution(self.f.store),AdjustmentKnowledgeExecution(self.f.store)):
   self.assertEqual(api.preview(self.f.agent,self.f.scope,assessment_job_id=self.key)['state'],'held')

 def test_native_entity_metadata_and_pending_candidate_commit_and_replay_once(self):
  self.build();p=self.preview();calls=self.h.transport.calls;old=self.f.store.get_assertion(self.f.agent,self.f.scope,self.claim)
  value=self.apply(p);self.assertEqual(value['state'],'completed');self.assertTrue(value['candidate_revisions_created']);self.assertTrue(value['entity_metadata_changed']);self.assertTrue(value['labels_changed']);self.assertTrue(value['aliases_changed']);self.assertFalse(value['acceptance_changed']);self.assertFalse(value['confidence_transferred'])
  self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.entity)['description'],'This host runs a service.')
  self.assertEqual(KnowledgeViews(self.f.store).tags_get(self.f.agent,self.f.scope,entity_id=self.entity)['tags'],['production'])
  self.assertEqual(EntityAliases(self.f.store).get(self.f.agent,self.f.scope,entity_id=self.entity)['aliases'][0]['display_alias'],'Display host')
  self.assertEqual(len(value['candidate_items']),1);candidate=value['candidate_items'][0];self.assertEqual(candidate['target']['id'],self.claim);self.assertEqual(candidate['revision'],2);self.assertIsNone(candidate['confidence'])
  self.assertEqual(KnowledgeReview(self.f.store).get(self.f.agent,self.f.scope,self.claim)['status'],'needs_review')
  self.assertEqual(self.f.store.get_assertion(self.f.agent,self.f.scope,self.claim,1)['body'],old['body'])
  before=self.dump();self.assertEqual(self.apply(p),value);self.assertEqual(before,self.dump());self.assertEqual(calls,self.h.transport.calls)

 def test_candidate_feedback_failure_rolls_back_entity_tags_aliases_and_all_receipts(self):
  self.build();p=self.preview();before=self.dump();native=KnowledgeReview.feedback
  def broken(api,*a,**kw):native(api,*a,**kw);raise RuntimeError('Synthetic mixed candidate failure')
  with patch.object(KnowledgeReview,'feedback',new=broken),self.assertRaises(RuntimeError):self.apply(p)
  self.assertEqual(before,self.dump())

 def test_entity_failure_prevents_candidate_creation_and_rolls_back_metadata(self):
  self.build();p=self.preview();before=self.dump();native=EntityAliases.append
  def broken(api,*a,**kw):native(api,*a,**kw);raise RuntimeError('Synthetic mixed metadata failure')
  with patch.object(EntityAliases,'append',new=broken),self.assertRaises(RuntimeError):self.apply(p)
  self.assertEqual(before,self.dump())

 def test_candidate_hold_prevents_all_entity_effects(self):
  self.build(enabled=False);p=self.preview();self.assertEqual(p['state'],'held');before=self.f.store.get_entity(self.f.agent,self.f.scope,self.entity)
  value=self.apply(p);self.assertEqual(value['state'],'held');self.assertEqual(value['entity_items'],[]);self.assertEqual(value['candidate_items'],[]);self.assertFalse(value['knowledge_changed']);self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.entity),before)

 def test_changed_entity_meaning_holds_entire_batch(self):
  self.build(entity_meaning='changed');self.assertEqual(self.preview()['state'],'held');self.assertFalse(self.apply()['knowledge_changed']);self.assertEqual(self.f.store.get_assertion(self.f.agent,self.f.scope,self.claim)['revision'],1)

 def test_disabled_entity_action_prevents_candidate_revision(self):
  self.build(policy_values=dict(DEFAULTS,execution=dict(EXECUTION_DEFAULTS,auto_aliases=False),high_impact=dict(HIGH_IMPACT_DEFAULTS,knowledge_revision=True)))
  self.assertEqual(self.preview()['state'],'held');self.assertFalse(self.apply()['knowledge_changed']);self.assertEqual(self.f.store.get_assertion(self.f.agent,self.f.scope,self.claim)['revision'],1)

 def test_manual_entity_lock_after_preview_rejects_unchanged_digest(self):
  self.build();p=self.preview();KnowledgeLocks(self.f.store).set(self.f.admin,self.f.scope,target_kind='entity',target_id=self.entity,locked=True,expected_revision=0,reason='Synthetic human hold',operation_id='mixed-lock');before=self.dump()
  with self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,self.dump())

 def test_permission_revoked_during_candidate_creation_rolls_back_both_stages(self):
  self.build();p=self.preview();before=self.dump();native=KnowledgeReview.feedback
  def revoke(api,*a,**kw):
   value=native(api,*a,**kw);self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);return value
  with patch.object(KnowledgeReview,'feedback',new=revoke),self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,self.dump())

 def test_candidate_callback_cannot_rewrite_already_committed_entity_stage(self):
  self.build();p=self.preview();before=self.dump();native=KnowledgeReview.feedback
  def rewrite(api,*a,**kw):
   value=native(api,*a,**kw);current=self.f.store.get_entity(self.f.admin,self.f.scope,self.entity)
   self.f.store.revise_entity(self.f.admin,self.f.scope,self.entity,name='Unexpected',description=current['description'],expected_revision=current['revision'],reason='Synthetic unexpected edit',operation_id='mixed-unexpected-entity');return value
  with patch.object(KnowledgeReview,'feedback',new=rewrite),self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,self.dump())

 def test_candidate_callback_cannot_add_an_unplanned_source(self):
  self.build();p=self.preview();before=self.dump();native=KnowledgeReview.feedback
  def rewrite(api,*a,**kw):
   value=native(api,*a,**kw);self.f.source(external_id='mixed-unexpected',content='Unplanned evidence',operation_id='mixed-unexpected-source');return value
  with patch.object(KnowledgeReview,'feedback',new=rewrite),self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,self.dump())

 def test_old_accepted_l3_requires_existing_entity_permission_then_stays_unchanged(self):
  self.build(accepted=True);p=self.preview();before=self.dump()
  with self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,self.dump());self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','write','work','accept'])
  accepted=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM acceptances')];self.assertTrue(self.apply()['candidate_revisions_created']);self.assertEqual(accepted,[tuple(r) for r in self.f.store.db.execute('SELECT * FROM acceptances')]);self.assertEqual(self.f.store.get_accepted(self.f.agent,self.f.scope,self.claim)['revision'],1)

 def test_supporting_name_fact_cannot_be_replaced_by_unverified_candidate_in_same_batch(self):
  from seraph_platform.promotion import Promotion,DEFAULTS as PROMOTION_DEFAULTS
  Promotion(self.f.store).policy_configure(self.f.admin,self.f.scope,values=dict(PROMOTION_DEFAULTS,min_independent_sources=1),expected_revision=0,reason='Synthetic native support policy',operation_id='mixed-support-policy')
  self.build(support_field='name',support_value='Renamed host',entity_patch=dict(name='Renamed host'),change=dict(text='Corrected metadata fact'),policy_values=dict(DEFAULTS,high_impact=dict(HIGH_IMPACT_DEFAULTS,knowledge_revision=True,rename=True)))
  p=self.preview();self.assertEqual(p['state'],'held');self.assertIn('METADATA_SUPPORT_REVISED',[i['reason'] for i in p['items']]);self.assertFalse(self.apply(p)['knowledge_changed']);self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.entity)['name'],'Host 0')

 def test_entity_only_effect_does_not_claim_a_candidate_or_transfer_a_score(self):
  from seraph_platform.promotion import Promotion,DEFAULTS as PROMOTION_DEFAULTS
  Promotion(self.f.store).policy_configure(self.f.admin,self.f.scope,values=dict(PROMOTION_DEFAULTS,min_independent_sources=1),expected_revision=0,reason='Synthetic native support policy',operation_id='mixed-support-policy')
  self.build(support_field='name',support_value='Renamed host',entity_patch=dict(name='Renamed host'),change={},policy_values=dict(DEFAULTS,high_impact=dict(HIGH_IMPACT_DEFAULTS,knowledge_revision=True,rename=True)))
  self.assertEqual(self.preview()['state'],'ready');value=self.apply();self.assertTrue(value['entity_metadata_changed']);self.assertFalse(value['candidate_revisions_created']);self.assertEqual(value['candidate_items'],[]);self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.entity)['name'],'Renamed host');self.assertEqual(self.f.store.get_assertion(self.f.agent,self.f.scope,self.claim)['revision'],1)

 def test_no_effects_means_no_candidate_and_no_knowledge_change(self):
  self.build(entity_patch={},change={});jobs=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM jobs ORDER BY id')]
  value=self.apply();self.assertFalse(value['knowledge_changed']);self.assertFalse(value['candidate_revisions_created']);self.assertFalse(value['entity_metadata_changed']);self.assertEqual(value['candidate_items'],[]);self.assertEqual(value['entity_items'],[]);self.assertEqual(jobs,[tuple(r) for r in self.f.store.db.execute('SELECT * FROM jobs ORDER BY id')])

 def test_metadata_and_fixed_endpoint_shape_conversion_commit_together(self):
  self.build(count=2,all_targets=True,pin_original=True,change=lambda ids:dict(object_entity_id=ids[-1],text='Synthetic mixed relation shape'))
  self.assertEqual(self.preview()['state'],'ready')
  value=self.apply();self.assertEqual(len(value['entity_items']),2);self.assertTrue(value['candidate_revisions_created']);body=self.f.store.get_assertion(self.f.agent,self.f.scope,self.claim)['body'];self.assertEqual(body['object_entity_id'],self.h.h.entities[-1]);self.assertNotIn('object_value',body)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM assertion_interpretations WHERE assertion_id=? AND assertion_revision=2',(self.claim,)).fetchone()[0],1)

 def test_failure_on_second_candidate_rolls_back_both_entities_and_first_candidate(self):
  self.build(count=2,all_targets=True);p=self.preview();before=self.dump();native=KnowledgeReview.feedback;calls=[]
  def broken(api,*a,**kw):
   value=native(api,*a,**kw);calls.append(value)
   if len(calls)==2:raise RuntimeError('Synthetic second mixed candidate failure')
   return value
  with patch.object(KnowledgeReview,'feedback',new=broken),self.assertRaises(RuntimeError):self.apply(p)
  self.assertEqual(len(calls),2);self.assertEqual(before,self.dump())

 def test_entity_stage_cannot_add_unplanned_evidence_before_candidate_baseline(self):
  self.build();p=self.preview();before=self.dump();native=EntityAliases.append
  def inject(api,*a,**kw):
   value=native(api,*a,**kw);self.f.source(external_id='mixed-stage-one-unexpected',content='Unplanned entity-stage evidence',operation_id='mixed-stage-one-source');return value
  with patch.object(EntityAliases,'append',new=inject),self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,self.dump())

 def test_expiry_during_candidate_request_rolls_back_the_metadata_stage_too(self):
  self.build(valid_until='1970-01-01T00:20:00+00:00');p=self.preview();before=self.dump();native=KnowledgeReview.feedback
  def expire(api,*a,**kw):
   value=native(api,*a,**kw);self.f.clock.now=1300;return value
  with patch.object(KnowledgeReview,'feedback',new=expire),self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,self.dump())

 def test_tag_only_entity_stage_reports_metadata_change_without_entity_revision(self):
  self.build(entity_patch=dict(add_tags=['production']));value=self.apply();self.assertTrue(value['entity_metadata_changed']);self.assertFalse(value['entity_revisions_changed']);self.assertTrue(value['labels_changed']);self.assertFalse(value['aliases_changed']);self.assertTrue(value['candidate_revisions_created']);self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.entity)['revision'],2)

 def test_alias_only_entity_stage_reports_metadata_change_without_entity_revision(self):
  self.build(entity_patch=dict(add_aliases=['Display host']));value=self.apply();self.assertTrue(value['entity_metadata_changed']);self.assertFalse(value['entity_revisions_changed']);self.assertTrue(value['aliases_changed']);self.assertFalse(value['labels_changed']);self.assertTrue(value['candidate_revisions_created']);self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.entity)['revision'],2)

 def test_read_without_write_and_other_scope_cannot_apply(self):
  self.build();p=self.preview();self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','work']);before=self.dump()
  with self.assertRaises(PlatformError):self.apply(p)
  with self.assertRaises(PlatformError):self.api.preview(self.f.agent,self.f.private,assessment_job_id=self.key)
  self.assertEqual(before,self.dump())
