"""Canonical association cannot bypass native holds or temporal validity."""
import unittest
from datetime import datetime,timezone
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.assertion_coalescence import AssertionCoalescence
from seraph_platform.knowledge_locks import KnowledgeLocks
from seraph_platform.review import KnowledgeReview
import test_assertion_identity_links as fixtures

class AssertionKnowledgeGateTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.AssertionIdentityLinkTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
 def plan(self,aid=None):
  f=self.f
  return AssertionCoalescence(f.store).evidence_plan(f.f.admin,f.f.scope,assertion_id=aid or f.a)
 def lock(self,kind,key,**changes):
  f=self.f;args=dict(target_kind=kind,target_id=key,locked=True,expected_revision=0,reason='Synthetic manual preservation',operation_id='hold-'+key);args.update(changes)
  return KnowledgeLocks(f.store).set(f.f.admin,f.f.scope,**args)
 def test_unheld_inspection_preserves_l3_and_does_not_transfer_review(self):
  f=self.f;f.link();before=f.snapshot();value=self.plan();gate=value['knowledge_evaluation'];self.assertFalse(gate['held']);self.assertTrue(gate['independent_review_required']);self.assertEqual({r['review_status'] for r in gate['items']},{'verified','unassessed'});self.assertFalse(value['acceptance_transferred']);self.assertEqual(before,f.snapshot());self.assertEqual(value,self.plan(f.b))
 def test_assertion_lock_blocks_new_association_and_release_allows_it(self):
  f=self.f;self.lock('assertion',f.b);before=f.snapshot()
  with self.assertRaises(PlatformError) as caught:f.link()
  self.assertEqual(caught.exception.code,'ASSERTION_KNOWLEDGE_HELD');self.assertEqual(before,f.snapshot())
  self.lock('assertion',f.b,locked=False,expected_revision=1,operation_id='release-knowledge-hold');self.assertEqual(f.link()['link_revision'],1)
 def test_lock_on_redirected_alias_blocks_all_endpoint_spellings(self):
  f=self.f;self.lock('entity',f.h.ids[0]);before=f.snapshot()
  with self.assertRaises(PlatformError) as caught:f.link()
  self.assertEqual(caught.exception.code,'ASSERTION_KNOWLEDGE_HELD');self.assertEqual(before,f.snapshot())
  value=self.plan(f.b);self.assertIn('MANUAL_ENDPOINT_LOCK',value['knowledge_evaluation']['items'][0]['reason_codes'])
 def test_later_manual_lock_blocks_plan_without_rewriting_association_or_l3(self):
  f=self.f;f.link();old=self.plan();self.lock('assertion',f.a);before=f.snapshot();new=self.plan();self.assertNotEqual(old['plan_digest'],new['plan_digest']);self.assertIn('KNOWLEDGE_STATE_HELD',new['blockers']);self.assertEqual(before,f.snapshot());self.assertEqual(f.resolve()['canonical_id'],f.b)
 def test_native_retraction_blocks_activation_without_restoring_acceptance(self):
  f=self.f;f.store.accept(f.f.admin,f.f.scope,f.a,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=1,status='retracted',reason='Synthetic withdrawn knowledge',operation_id='retract-association-source');before=f.snapshot()
  with self.assertRaises(PlatformError) as caught:f.link()
  self.assertEqual(caught.exception.code,'ASSERTION_KNOWLEDGE_HELD');self.assertEqual(before,f.snapshot());self.assertIn('KNOWLEDGE_ACCEPTANCE_HOLD',self.plan()['knowledge_evaluation']['items'][0]['reason_codes'])
 def test_uncertain_feedback_is_not_bypassed_by_semantic_identity(self):
  f=self.f;KnowledgeReview(f.store).feedback(f.f.admin,f.f.scope,f.b,assertion_revision=1,kind='uncertain',reason='Synthetic unresolved fact',operation_id='association-uncertain');before=f.snapshot()
  with self.assertRaises(PlatformError) as caught:f.link()
  self.assertEqual(caught.exception.code,'ASSERTION_KNOWLEDGE_HELD');self.assertEqual(before,f.snapshot());self.assertIn('KNOWLEDGE_REVIEW_HOLD',self.plan(f.b)['knowledge_evaluation']['items'][0]['reason_codes'])
 def test_time_boundary_invalidates_plan_without_database_mutation(self):
  f=self.f;now=float(f.store.clock());deadline=datetime.fromtimestamp(now+10,timezone.utc).isoformat();body=dict(f.store.get_assertion(f.f.admin,f.f.scope,f.a)['body'],object_value={'type':'string','value':'temporal-distinct'},valid_until=deadline)
  aid=f.store.create_assertion(f.f.admin,f.f.scope,body=body,source_id=f.h.proof['source_id'],source_revision=1,operation_id='temporal-association-member')['assertion_id'];old=self.plan(aid);before=f.snapshot();f.store.clock=lambda:now+10;new=self.plan(aid)
  self.assertNotEqual(old['plan_digest'],new['plan_digest']);self.assertFalse(old['knowledge_evaluation']['held']);self.assertIn('KNOWLEDGE_OUTSIDE_VALIDITY',new['knowledge_evaluation']['items'][0]['reason_codes']);self.assertEqual(before,f.snapshot())
 def test_endpoint_budget_failure_rolls_back_association(self):
  f=self.f;before=f.snapshot()
  with patch('seraph_platform.assertion_knowledge_gate.MAX_ENTITIES',0),self.assertRaises(PlatformError) as caught:f.link()
  self.assertEqual(caught.exception.code,'ASSERTION_COALESCENCE_LIMIT');self.assertEqual(before,f.snapshot())
 def test_revoked_native_endpoint_approval_is_a_separate_knowledge_hold(self):
  import test_endpoint_review_dependencies as dependencies
  h=dependencies.EndpointReviewDependencyTests();h.setUp();self.addCleanup(h.doCleanups);api=AssertionCoalescence(h.store);old=api.evidence_plan(h.f.admin,h.f.scope,assertion_id=h.aid);h.revoke();new=api.evidence_plan(h.f.admin,h.f.scope,assertion_id=h.aid)
  self.assertNotEqual(old['plan_digest'],new['plan_digest']);self.assertIn('ENDPOINT_REVIEW_INACTIVE',new['knowledge_evaluation']['items'][0]['reason_codes']);self.assertIn('KNOWLEDGE_STATE_HELD',new['blockers'])

 def test_pinned_endpoint_lock_inventory_does_not_reinterpret_retained_id(self):
  f=self.f
  from seraph_platform.assertion_interpretation import AssertionInterpretation
  from seraph_platform.entity_redirects import EntityRedirects
  from seraph_platform.core import digest
  body=f.store.get_assertion(f.f.admin,f.f.scope,f.a)['body']
  with f.store.transaction():AssertionInterpretation(f.store)._capture_in_transaction(f.f.admin,f.f.scope,assertion_id=f.a,assertion_revision=1,expected_body_fingerprint=digest(body),basis_digest='synthetic-retained-endpoint',operation_id='capture-gate-endpoint')
  third=f.store.create_entity(f.f.admin,f.f.scope,namespace='knowledge-gate',external_key='third',type_key='host',name='Synthetic later redirect',operation_id='gate-third-entity')['entity_id']
  with f.store.transaction():EntityRedirects(f.store)._append_in_transaction(f.f.admin,f.f.scope,source_id=f.h.ids[1],target_id=third,state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic later entity redirect',operation_id='gate-later-redirect')
  self.lock('entity',third);value=self.plan();item=value['knowledge_evaluation']['items'][0];self.assertNotIn(third,item['endpoint_ids']);self.assertEqual(set(item['endpoint_ids']),set(f.h.ids));self.assertNotIn('MANUAL_ENDPOINT_LOCK',item['reason_codes'])
