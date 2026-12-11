"""Public splits preserve fixed counterparts and audit semantic key ownership."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import digest,encode
from seraph_platform.entity_split_commands import EntitySplitCommands
from seraph_platform.assertion_interpretation import AssertionInterpretation
from seraph_platform.trust import EvidenceTrust
import test_entity_split_core as fixtures

class SplitFixedCounterpartTests(unittest.TestCase):
 def setUp(self):
  self.h=h=fixtures.SplitCoreTests();self.addCleanup(h.doCleanups);h.setUp()
  self.store=h.store;self.f=h.f;self.api=EntitySplitCommands(self.store);self.meanings=AssertionInterpretation(self.store)
  self.outside=[self.store.create_entity(self.f.admin,self.f.scope,namespace='split-counterpart',external_key=k,type_key='host',name=k,operation_id='split-outside:'+k)['entity_id'] for k in ('previous','fixed')]
  ref=h.h.evidence;self.ref=ref
  self.aid=self.store.create_assertion(self.f.admin,self.f.scope,body=dict(text='Synthetic split fixed counterpart',subject_id=self.outside[0],predicate='uses',object_entity_id=self.outside[1]),source_id=ref['source_id'],source_revision=1,operation_id='split-counterpart')['assertion_id']
  row=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
  with self.store.transaction():self.meanings._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=1,expected_body_fingerprint=digest(row['body']),basis_digest='synthetic-split-capture',operation_id='split-counterpart-capture')
  self.store.revise_assertion(self.f.admin,self.f.scope,self.aid,body={**row['body'],'subject_id':h.h.ids[0]},source_id=ref['source_id'],source_revision=1,expected_revision=1,reason='Synthetic explicit subject',operation_id='split-counterpart-v2')
  from seraph_platform.review import KnowledgeReview
  KnowledgeReview(self.store).assess(self.f.admin,self.f.scope,self.aid,assertion_revision=2,expected_review_revision=0,status='verified',confidence=.91,evidence=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['evidence'],reason='Synthetic prior verified version',operation_id='split-counterpart-assess')
  self.store.accept(self.f.admin,self.f.scope,self.aid,assertion_revision=2,expected_assertion_revision=2,expected_acceptance_revision=0,reason='Synthetic old L3 counterpart',operation_id='split-counterpart-accept')
  self.routes=h.routes+[dict(assertion_id=self.aid,expected_revision=2,field='subject_id',target_entity_id=h.h.ids[1])];self.reviews=[]
  h.drain()
 def args(self):return dict(source_entity_id=self.h.h.ids[0],expected_source_revision=1,targets=self.h.targets,routes=self.routes,support_reviews=self.reviews)
 def preview(self):return self.api.preview(self.f.admin,self.f.scope,**self.args())
 def review(self):
  self.reviews=[];plan=self.preview()
  for index,t in enumerate(plan['target_support_reviews']['review_templates']):
   src=self.store.record_source(self.f.admin,self.f.scope,system='manual.split',external_id='counterpart:'+str(index),content=encode(t),operation_id='split-proof:'+str(index))
   EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,src['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='manual',origin_ref='synthetic://counterpart/'+str(index),reason='Synthetic exact split proof',operation_id='split-proof-attest:'+str(index))
   self.reviews.append(dict(assertion_id=t['assertion_id'],decision_source_id=src['source_id'],decision_source_revision=1))
  self.h.drain();return self.preview()
 def apply(self,plan):return self.api.apply(self.f.admin,self.f.scope,**self.args(),plan_digest=plan['plan_digest'],reason='Synthetic counterpart split',operation_id='counterpart-public-split',confirm_split=True)
 def meaning(self,v):return self.meanings.read(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=v)
 def alias(self):
  from seraph_platform.entity_redirects import EntityRedirects
  with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,source_id=self.outside[1],target_id=self.outside[0],state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic independent alias',operation_id='split-outside-alias')
 def test_fixed_alias_counterpart_splits_and_compensates_without_resolving_again(self):
  self.alias();old=self.meaning(2);plan=self.review();self.assertTrue(plan['execution_available'],plan['blockers'])
  item=next(r for r in plan['current_assertions'] if r['assertion_id']==self.aid);self.assertTrue(item['retained_endpoints']['object_entity_id']['pinned'])
  self.apply(plan);self.assertEqual(self.meaning(3)['endpoints']['object_entity_id'],old['endpoints']['object_entity_id'])
  from seraph_platform.review import KnowledgeReview
  self.assertIsNone(KnowledgeReview(self.store).get(self.f.admin,self.f.scope,self.aid)['confidence'])
  self.assertEqual(KnowledgeReview(self.store).get(self.f.admin,self.f.scope,self.aid,assertion_revision=2)['confidence'],.91)
  self.assertEqual(self.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()[0],2)
  self.h.drain()
  undo=self.api.compensation_preview(self.f.admin,self.f.scope,original_operation_id='counterpart-public-split');self.assertTrue(undo['execution_available'],undo['blockers'])
  self.api.compensate(self.f.admin,self.f.scope,original_operation_id='counterpart-public-split',plan_digest=undo['plan_digest'],reason='Synthetic restore',operation_id='counterpart-public-undo',confirm_compensation=True)
  self.assertEqual(self.meaning(4)['endpoints'],old['endpoints']);self.assertEqual(self.meaning(2)['endpoints'],old['endpoints'])
 def test_current_fixed_source_cannot_be_silently_reinterpreted_by_split_support(self):
  row=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
  with self.store.transaction():self.meanings._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=2,expected_body_fingerprint=digest(row['body']),basis_digest='synthetic-fix-source',operation_id='split-fix-source')
  plan=self.review();self.assertFalse(plan['execution_available']);self.assertIn('SPLIT_FIXED_ENDPOINT_REVIEW_REQUIRED',plan['blockers'])
  before=self.h.snapshot()
  with self.assertRaises(PlatformError):self.apply(plan)
  self.assertEqual(before,self.h.snapshot())
 def test_support_template_binds_original_and_proposed_fixed_meaning(self):
  template=next(t for t in self.preview()['target_support_reviews']['review_templates'] if t['assertion_id']==self.aid)
  self.assertEqual(template['before_meaning_digest'],digest(self.meaning(2)))
  self.assertEqual(len(template['proposed_meaning_digest']),64)
 def test_semantic_counterpart_collision_is_reported_before_applying(self):
  self.store.create_assertion(self.f.admin,self.f.scope,body=dict(text='Synthetic split fixed counterpart',subject_id=self.h.h.ids[1],predicate='uses',object_entity_id=self.outside[1]),source_id=self.ref['source_id'],source_revision=1,operation_id='split-semantic-owner')
  self.alias();plan=self.review();self.assertIn('SPLIT_ASSERTION_IDENTITY_COLLISION',plan['blockers'])
 def test_late_public_failure_rolls_back_fixed_copies_and_receipts(self):
  plan=self.review();before=self.h.snapshot();anchors=[tuple(r) for r in self.store.db.execute('SELECT * FROM assertion_interpretations')];native=self.store._event
  def event(*args,**kw):
   if args[1]=='entity_split_command':raise RuntimeError('Synthetic post-copy public failure')
   return native(*args,**kw)
  with patch.object(self.store,'_event',side_effect=event),self.assertRaises(RuntimeError):self.apply(plan)
  self.assertEqual(self.h.snapshot(),before);self.assertEqual(anchors,[tuple(r) for r in self.store.db.execute('SELECT * FROM assertion_interpretations')])

 def test_alias_destination_key_does_not_falsely_own_the_fixed_counterpart(self):
  self.store.create_assertion(self.f.admin,self.f.scope,body=dict(text='Synthetic split fixed counterpart',subject_id=self.h.h.ids[1],predicate='uses',object_entity_id=self.outside[0]),source_id=self.ref['source_id'],source_revision=1,operation_id='split-unrelated-semantic-owner')
  self.alias();plan=self.review();self.assertTrue(plan['execution_available'],plan['blockers']);self.apply(plan)
  self.assertEqual(self.meaning(3)['endpoints']['object_entity_id']['interpreted_entity_id'],self.outside[1])
 def test_old_support_document_cannot_authorize_later_pinned_meaning(self):
  self.review();row=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
  with self.store.transaction():self.meanings._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=2,expected_body_fingerprint=digest(row['body']),basis_digest='synthetic-later-source-pin',operation_id='split-later-source-pin')
  with self.assertRaises(PlatformError) as error:self.preview()
  self.assertEqual(error.exception.code,'SPLIT_SUPPORT_REVIEW_REQUIRED')
 def test_native_carry_failure_rolls_back_the_entire_split(self):
  plan=self.review();before=self.h.snapshot();anchors=[tuple(r) for r in self.store.db.execute('SELECT * FROM assertion_interpretations')]
  with patch('seraph_platform.interpretation_revision.carry',side_effect=RuntimeError('Synthetic carry failure')),self.assertRaises(RuntimeError):self.apply(plan)
  self.assertEqual(before,self.h.snapshot());self.assertEqual(anchors,[tuple(r) for r in self.store.db.execute('SELECT * FROM assertion_interpretations')])
 def test_new_semantic_self_relation_is_blocked_even_with_exact_support(self):
  record=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
  self.store.revise_assertion(self.f.admin,self.f.scope,self.aid,body={**record['body'],'object_entity_id':self.h.h.ids[1]},source_id=self.ref['source_id'],source_revision=1,expected_revision=2,reason='Synthetic target counterpart',operation_id='split-new-counterpart')
  self.routes=[{**r,'expected_revision':3} if r['assertion_id']==self.aid else r for r in self.routes]
  plan=self.review();self.assertFalse(plan['execution_available']);self.assertIn('SPLIT_SELF_RELATION_REVIEW_REQUIRED',plan['blockers'])
  before=self.h.snapshot()
  with self.assertRaises(PlatformError):self.apply(plan)
  self.assertEqual(before,self.h.snapshot())

 def test_separated_literal_with_fixed_source_is_inventoried_and_cannot_be_omitted(self):
  literal=self.outside[0];source=self.h.h.ids[0]
  aid=self.store.create_assertion(self.f.admin,self.f.scope,body=dict(text='Synthetic separated fixed-source split',subject_id=literal,predicate='hosts',object_entity_id=self.outside[1]),source_id=self.ref['source_id'],source_revision=1,operation_id='split-separated-claim')['assertion_id']
  from seraph_platform.entity_redirects import EntityRedirects
  with self.store.transaction():
   resolver=EntityRedirects(self.store)
   resolver._append_in_transaction(self.f.admin,self.f.scope,source_id=literal,target_id=source,state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic earlier alias',operation_id='split-separated-alias')
   row=self.store.get_assertion(self.f.admin,self.f.scope,aid)
   self.meanings._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=1,expected_body_fingerprint=digest(row['body']),basis_digest='synthetic-separated-source',operation_id='split-capture-separated')
   resolver._append_in_transaction(self.f.admin,self.f.scope,source_id=literal,target_id=None,state='released',expected_redirect_revision=1,expected_source_revision=1,expected_target_revision=None,reason='Synthetic later separation',operation_id='split-release-separated')
  changes=self.store.db.total_changes;plan=self.api.preview(self.f.admin,self.f.scope,**{**self.args(),'routes':None});self.assertEqual(changes,self.store.db.total_changes)
  item=next(r for r in plan['retained_source_obligations']['items'] if r['assertion_id']==aid)
  self.assertEqual(item['retained_endpoints']['subject_id']['stored_entity_id'],literal)
  self.assertEqual(item['retained_endpoints']['subject_id']['interpreted_entity_id'],source)
  self.assertIn('SPLIT_ASSIGNMENT_REQUIRED',plan['blockers']);self.assertFalse(plan['coverage']['retained_source_assignment_complete'])
  self.assertIn(aid,[r['assertion_id'] for r in plan['current_assertions']])
  with self.assertRaises(PlatformError) as error:self.preview()
  self.assertEqual(error.exception.code,'SPLIT_ASSIGNMENT_REQUIRED')
