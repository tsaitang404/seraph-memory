"""Split current fixed meaning after its original literal entity has separated."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.trust import EvidenceTrust
from seraph_platform.interpretation_decision import inspect
import test_split_reviewed_endpoints as fixtures

class SeparatedSplitEndpointTests(unittest.TestCase):
 def setUp(self):
  self.r=r=fixtures.ReviewedSplitEndpointTests();self.addCleanup(r.doCleanups);r.setUp()
  self.store=r.store;self.f=r.f;self.h=r.h;self.literal=self.h.outside[0];self.source=self.h.h.h.ids[0]
  self.aid=self.store.create_assertion(self.f.admin,self.f.scope,body=dict(text='Synthetic separated split subject',subject_id=self.literal,predicate='hosts',object_entity_id=self.h.outside[1]),source_id=self.h.ref['source_id'],source_revision=1,operation_id='separated-split-claim')['assertion_id']
  with self.store.transaction():
   resolver=EntityRedirects(self.store)
   resolver._append_in_transaction(self.f.admin,self.f.scope,source_id=self.literal,target_id=self.source,state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic earlier alias',operation_id='separated-split-alias')
   row=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
   self.h.meanings._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=1,expected_body_fingerprint=digest(row['body']),basis_digest='synthetic-separated-split',operation_id='separated-split-capture')
   resolver._append_in_transaction(self.f.admin,self.f.scope,source_id=self.literal,target_id=None,state='released',expected_redirect_revision=1,expected_source_revision=1,expected_target_revision=None,reason='Synthetic later separation',operation_id='separated-split-release')
  self.route=dict(assertion_id=self.aid,expected_revision=1,field='subject_id',target_entity_id=self.h.h.h.ids[1]);self.h.routes.append(self.route)
  self.h.h.drain()
 def meaning(self,v):return self.h.meanings.read(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=v)
 def same_literal(self):
  EvidenceTrust(self.store).identity_attest(self.f.admin,self.f.scope,self.literal,entity_revision=1,expected_attestation_revision=0,status='verified',namespace='split-counterpart',external_key='previous',reason='Synthetic independent destination identity',operation_id='separated-target-identity')
  self.h.h.targets.append(dict(entity_id=self.literal,expected_revision=1));self.route.update(target_entity_id=self.literal,reinterpret_fixed=True);self.h.h.drain()
 def test_separated_source_can_be_explicitly_moved_and_restored(self):
  old=self.meaning(1);plan=self.r.prepare();self.assertTrue(plan['execution_available'],plan['blockers'])
  item=next(r for r in plan['current_assertions'] if r['assertion_id']==self.aid);self.assertEqual(item['original_endpoint_ids']['subject_id'],self.literal);self.assertTrue(plan['retained_source_obligations']['assignment_complete'])
  self.r.apply(plan);self.assertEqual(self.meaning(2)['endpoints']['subject_id']['interpreted_entity_id'],self.route['target_entity_id']);self.assertTrue(inspect(self.store,self.f.admin,self.f.scope,self.aid,2)['native_binding_verified'])
  self.h.h.drain();undo=self.r.undo_plan();self.assertTrue(undo['execution_available'],undo['blockers']);self.r.undo(undo);self.assertEqual(self.meaning(3)['endpoints'],old['endpoints']);self.assertEqual(self.meaning(1),old)
 def test_retaining_separated_literal_preserves_fixed_source_without_new_version(self):
  self.route['target_entity_id']=self.literal;old=self.meaning(1);plan=self.r.prepare();self.assertTrue(plan['execution_available'],plan['blockers'])
  self.assertNotIn(self.aid,[r['assertion_id'] for r in self.r.refs]);self.r.apply(plan);self.assertEqual(self.meaning(1),old);self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['revision'],1)
 def test_same_literal_explicit_reinterpretation_creates_candidate_and_restores_fixed_meaning(self):
  self.same_literal();old=self.meaning(1);body=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['body'];plan=self.r.prepare();self.assertTrue(plan['execution_available'],plan['blockers'])
  result=self.r.apply(plan);self.assertEqual(result,self.r.apply(plan));self.assertEqual(result['assertions_revised'],3);self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['body'],body)
  self.assertEqual(self.meaning(2)['endpoints']['subject_id'],dict(stored_entity_id=self.literal,interpreted_entity_id=self.literal,pinned=False));self.assertEqual(self.meaning(1),old)
  self.h.h.drain();undo=self.r.undo_plan();self.assertTrue(undo['execution_available'],undo['blockers']);self.r.undo(undo);self.assertEqual(self.meaning(3)['endpoints'],old['endpoints'])
 def test_same_literal_retention_does_not_count_as_assigning_the_destination(self):
  self.same_literal();self.route.pop('reinterpret_fixed')
  before=self.r.snapshot()
  with self.assertRaises(PlatformError) as error:self.r.preview()
  self.assertEqual(error.exception.code,'SPLIT_ASSIGNMENT_REQUIRED');self.assertEqual(before,self.r.snapshot())
 def test_all_separated_source_choices_are_required(self):
  self.h.routes.remove(self.route)
  with self.assertRaises(PlatformError) as error:self.r.preview()
  self.assertEqual(error.exception.code,'SPLIT_ASSIGNMENT_REQUIRED')
 def test_spoofed_reinterpretation_on_unrelated_literal_is_rejected(self):
  self.h.routes[0]['reinterpret_fixed']=True
  with self.assertRaises(PlatformError) as error:self.r.preview()
  self.assertEqual(error.exception.code,'INPUT_INVALID')
 def test_semantic_key_collision_cannot_take_existing_ownership(self):
  self.store.create_assertion(self.f.admin,self.f.scope,body=dict(text='Synthetic other owner',subject_id=self.route['target_entity_id'],predicate='hosts',object_entity_id=self.h.outside[1]),source_id=self.h.ref['source_id'],source_revision=1,operation_id='separated-split-owner')
  plan=self.r.prepare();self.assertIn('SPLIT_ASSERTION_IDENTITY_COLLISION',plan['blockers']);before=self.r.snapshot()
  with self.assertRaises(PlatformError):self.r.apply(plan)
  self.assertEqual(before,self.r.snapshot())
 def test_late_failure_rolls_back_same_literal_candidate_and_binding(self):
  self.same_literal();plan=self.r.prepare();before=self.r.snapshot();native=self.store._event
  def event(*args,**kw):
   if args[1]=='entity_split_command':raise RuntimeError('Synthetic post-write separated failure')
   return native(*args,**kw)
  with patch.object(self.store,'_event',side_effect=event),self.assertRaises(RuntimeError):self.r.apply(plan)
  self.assertEqual(before,self.r.snapshot())
 def test_read_preview_copy_cannot_be_used_for_writes(self):
  from seraph_platform.interpretation_revision import prepare_for_preview,carry
  self.same_literal();self.r.prepare();ref=next(r for r in self.r.refs if r['assertion_id']==self.aid);reference={k:ref[k] for k in ('source_id','source_revision','fields')};body=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['body']
  with self.store.transaction(read_only=True):
   preview=prepare_for_preview(self.store,self.f.admin,self.f.scope,self.aid,1,body,endpoint_review=reference);self.assertTrue(preview.preview_only)
   with self.assertRaises(PlatformError):carry(self.store,self.f.admin,self.f.scope,preview,2,'forbidden-preview-write')
  with self.store.transaction():
   with self.assertRaises(PlatformError):prepare_for_preview(self.store,self.f.admin,self.f.scope,self.aid,1,body,endpoint_review=reference)

 def test_same_literal_new_semantic_self_relation_stays_blocked(self):
  self.same_literal();row=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
  self.store.revise_assertion(self.f.admin,self.f.scope,self.aid,body={**row['body'],'object_entity_id':self.literal},source_id=self.h.ref['source_id'],source_revision=1,expected_revision=1,reason='Synthetic literal self relation with distinct meanings',operation_id='separated-split-self-counterpart')
  self.route['expected_revision']=2
  plan=self.r.prepare();self.assertIn('SPLIT_SELF_RELATION_REVIEW_REQUIRED',plan['blockers']);before=self.r.snapshot()
  with self.assertRaises(PlatformError):self.r.apply(plan)
  self.assertEqual(before,self.r.snapshot())
 def test_later_separated_knowledge_edit_prevents_compensation(self):
  plan=self.r.prepare();self.r.apply(plan);self.h.h.drain();undo=self.r.undo_plan();self.assertTrue(undo['execution_available'])
  row=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
  self.store.revise_assertion(self.f.admin,self.f.scope,self.aid,body={**row['body'],'text':'Synthetic later separated correction'},source_id=self.h.ref['source_id'],source_revision=1,expected_revision=2,reason='Synthetic later correction',operation_id='separated-split-later-correction')
  self.assertFalse(self.r.undo_plan()['execution_available']);before=self.r.snapshot()
  with self.assertRaises(PlatformError):self.r.undo(undo)
  self.assertEqual(before,self.r.snapshot())
