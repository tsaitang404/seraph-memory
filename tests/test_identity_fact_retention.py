"""Registration equivalence stays literal, reviewed ordinary relations still gate."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.identity_fact_retention import PREDICATE,checkpoint
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.promotion import Promotion
from seraph_platform.review import KnowledgeReview
import test_entity_merge_core as fixtures


class IdentityFactRetentionTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoreMergeTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def add(self,*,reverse=False,**fields):
  a,b=reversed(self.h.ids) if reverse else self.h.ids
  body=dict(kind='fact',text='Synthetic registration equivalence',subject_id=a,predicate=PREDICATE,object_entity_id=b);body.update(fields)
  return self.f.store.create_assertion(self.f.admin,self.f.scope,body=body,source_id=self.h.proof['source_id'],source_revision=1,operation_id='identity-fact-'+str(self.f.store.db.total_changes))['assertion_id']
 def snapshot(self,ids):
  with self.f.store.transaction(read_only=True):return checkpoint(self.f.store,self.f.scope,ids)
 def refresh(self):self.h.plan=self.h.preview();return self.h.plan
 def drain(self):
  for _ in range(30):
   if Promotion(self.f.store).run_one(self.f.admin,self.f.scope)['state']=='idle':return
  self.fail('Synthetic promotion tasks did not drain')
 def test_literal_fact_is_preserved_and_not_copied_to_a_self_relation(self):
  aid=self.add();before=self.snapshot([aid]);plan=self.refresh();self.assertNotIn('SELF_RELATION_REVIEW_REQUIRED',plan['blockers']);self.assertEqual(plan['identity_fact_retention']['items'],[dict(assertion_id=aid,current_revision=1,versions_retained=1)])
  result=self.h.apply();self.assertEqual(before,self.snapshot([aid]));record=self.f.store.get_assertion(self.f.admin,self.f.scope,aid);self.assertEqual(record['revision'],1);self.assertEqual(record['body']['subject_id'],self.h.ids[0]);self.assertEqual(record['body']['object_entity_id'],self.h.ids[1]);self.assertNotIn(aid,[v['assertion_id'] for v in result['migrated_assertions']]);self.assertFalse(result['identity_fact_retention']['merge_authorized'])
 def test_reverse_facts_keep_distinct_original_keys_and_evidence(self):
  ids=[self.add(),self.add(reverse=True)];before=self.snapshot(ids);plan=self.refresh();self.assertFalse(plan['identity_collisions']);self.h.apply();self.assertEqual(before,self.snapshot(ids))
 def test_conditional_temporal_negative_hypothesis_and_generic_relations_still_hold(self):
  variants=[dict(qualifiers={'region':'one'}),dict(valid_from='2026-01-01T00:00:00Z'),dict(polarity='negative'),dict(kind='hypothesis'),dict(predicate='same_as')]
  for fields in variants:
   with self.subTest(fields=fields):
    # Independent fixture: previously added reverse facts must not hide holds.
    h=fixtures.CoreMergeTests();h.setUp()
    try:
     f=h.f;f.store.create_assertion(f.admin,f.scope,body=dict(text='Synthetic non-equivalence',subject_id=h.ids[0],predicate=PREDICATE,object_entity_id=h.ids[1],**fields) if 'predicate' not in fields else dict(text='Synthetic generic relation',subject_id=h.ids[0],object_entity_id=h.ids[1],**fields),source_id=h.proof['source_id'],source_revision=1,operation_id='not-equivalence');h.plan=h.preview();self.assertIn('SELF_RELATION_REVIEW_REQUIRED',h.plan['blockers']);before=list(f.store.db.iterdump())
     with self.assertRaises(PlatformError):h.apply()
     self.assertEqual(before,list(f.store.db.iterdump()))
    finally:h.doCleanups()
 def test_later_review_is_preserved_by_compensation_without_rewriting_fact(self):
  aid=self.add();self.refresh();self.h.apply();KnowledgeReview(self.f.store).assess(self.f.admin,self.f.scope,aid,assertion_revision=1,expected_review_revision=0,status='rejected',confidence=.2,evidence=[dict(source_id=self.h.proof['source_id'],source_revision=1)],reason='Synthetic later correction',operation_id='later-identity-review');self.drain();before=self.snapshot([aid])
  self.h.api._compensate_local(self.f.admin,self.f.scope,original_operation_id='core-merge',reason='Synthetic corrected identity decision',operation_id='identity-retention-compensate');self.assertEqual(before,self.snapshot([aid]));self.assertEqual(self.f.store.get_assertion(self.f.admin,self.f.scope,aid)['revision'],1)
 def test_unexpected_fact_review_during_migration_rolls_back_everything(self):
  aid=self.add();self.refresh();before=list(self.f.store.db.iterdump());original=EntityRedirects._append_in_transaction
  def injected(resolver,*args,**kwargs):
   value=original(resolver,*args,**kwargs);KnowledgeReview(self.f.store).assess(self.f.admin,self.f.scope,aid,assertion_revision=1,expected_review_revision=0,status='rejected',confidence=.2,evidence=[dict(source_id=self.h.proof['source_id'],source_revision=1)],reason='Synthetic injected review',operation_id='injected-review');return value
  with patch.object(EntityRedirects,'_append_in_transaction',injected),self.assertRaises(PlatformError) as caught:self.h.apply()
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(before,list(self.f.store.db.iterdump()))

 def test_multiple_versions_are_kept_and_do_not_get_a_migration_revision(self):
  aid=self.add();record=self.f.store.get_assertion(self.f.admin,self.f.scope,aid);body=dict(record['body'],text='Synthetic revised equivalence explanation')
  self.f.store.revise_assertion(self.f.admin,self.f.scope,aid,body=body,source_id=self.h.proof['source_id'],source_revision=1,expected_revision=1,reason='Synthetic explanation refinement',operation_id='identity-explanation');before=self.snapshot([aid]);plan=self.refresh();self.assertEqual(plan['identity_fact_retention']['items'][0]['versions_retained'],2);self.h.apply();self.assertEqual(before,self.snapshot([aid]))
 def test_earlier_conditional_version_does_not_inherit_retention(self):
  aid=self.add(valid_until='2026-01-01T00:00:00Z');record=self.f.store.get_assertion(self.f.admin,self.f.scope,aid);body=dict(record['body'],valid_until=None)
  self.f.store.revise_assertion(self.f.admin,self.f.scope,aid,body=body,source_id=self.h.proof['source_id'],source_revision=1,expected_revision=1,reason='Synthetic current unconditional claim',operation_id='identity-time-refinement');plan=self.refresh();self.assertNotIn('identity_fact_retention',plan);self.assertIn('SELF_RELATION_REVIEW_REQUIRED',plan['blockers'])
 def test_compensation_detects_unexpected_writes_to_retained_fact(self):
  aid=self.add();self.refresh();self.h.apply();before=list(self.f.store.db.iterdump());original=EntityRedirects._append_in_transaction
  def injected(resolver,*args,**kwargs):
   value=original(resolver,*args,**kwargs);KnowledgeReview(self.f.store).assess(self.f.admin,self.f.scope,aid,assertion_revision=1,expected_review_revision=0,status='rejected',confidence=.2,evidence=[dict(source_id=self.h.proof['source_id'],source_revision=1)],reason='Synthetic compensation side effect',operation_id='compensation-injected-review');return value
  with patch.object(EntityRedirects,'_append_in_transaction',injected),self.assertRaises(PlatformError) as caught:self.h.api._compensate_local(self.f.admin,self.f.scope,original_operation_id='core-merge',reason='Synthetic correction',operation_id='identity-injected-compensation')
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(before,list(self.f.store.db.iterdump()))

 def test_pinned_identity_fact_keeps_explicit_endpoint_review_requirement(self):
  from seraph_platform.assertion_interpretation import AssertionInterpretation
  from seraph_platform.core import digest
  aid=self.add();body=self.f.store.get_assertion(self.f.admin,self.f.scope,aid)['body']
  with self.f.store.transaction():AssertionInterpretation(self.f.store)._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=1,expected_body_fingerprint=digest(body),basis_digest='synthetic-identity-pin',operation_id='identity-pin')
  plan=self.refresh();self.assertNotIn('identity_fact_retention',plan);self.assertIn('CURRENT_INTERPRETATION_COPY_REVIEW_REQUIRED',plan['blockers'])
 def test_native_task_completion_uses_same_passive_preservation(self):
  from seraph_platform.identity_task_census import IdentityTaskCensus
  from seraph_platform.queue import JobQueue
  aid=self.add();before=self.snapshot([aid]);queue=JobQueue(self.f.store);api=IdentityTaskCensus(self.f.store)
  job=queue.enqueue(self.f.admin,self.f.scope,kind='synthetic.equivalence-merge',dedupe_key='equivalence-merge',payload={'source':self.h.ids[0],'target':self.h.ids[1]});lease=queue.claim(self.f.admin,self.f.scope,kinds=['synthetic.equivalence-merge']);plan=self.refresh();census=api.inspect(self.f.admin,self.f.scope,entity_ids=list(self.h.ids))
  merge=dict(source_id=self.h.ids[0],target_id=self.h.ids[1],expected_source_revision=1,expected_target_revision=1,plan_digest=plan['plan_digest'],decision_source_id=self.h.proof['source_id'],decision_source_revision=1,decision='same_real_entity',reason='Synthetic registration equivalence decision',operation_id='equivalence-task-merge')
  done=api.complete_merge(self.f.admin,self.f.scope,entity_ids=list(self.h.ids),expected_digest=census['input_digest'],job_id=job['id'],fencing_token=lease['fencing_token'],merge=merge,confirm_merge=True);self.assertEqual(done['state'],'succeeded');self.assertEqual(before,self.snapshot([aid]))
 def test_unknown_or_oversized_ids_cannot_become_an_empty_preservation_proof(self):
  for ids in [['missing'],['x'*201]]:
   with self.subTest(ids_length=len(ids[0])):
    with self.f.store.transaction(read_only=True),self.assertRaises(PlatformError):checkpoint(self.f.store,self.f.scope,ids)
 def test_oversized_key_is_rejected_before_loading_its_body(self):
  aid=self.add();self.f.store.db.execute('INSERT INTO assertion_keys VALUES (?,?,?)',(self.f.scope,'x'*(8*1024*1024+1),aid));queries=[];self.f.store.db.set_trace_callback(queries.append)
  try:
   with self.assertRaises(PlatformError) as caught:self.snapshot([aid])
  finally:self.f.store.db.set_trace_callback(None)
  self.assertEqual(caught.exception.code,'MERGE_PREVIEW_LIMIT');self.assertFalse(any(q.startswith('SELECT * FROM assertion_keys') for q in queries))
 def test_complete_row_budget_rejects_before_loading_excess_keys(self):
  aid=self.add()
  with self.f.store.transaction():self.f.store.db.executemany('INSERT INTO assertion_keys VALUES (?,?,?)',[(self.f.scope,'synthetic-extra-key-'+str(n),aid) for n in range(10000)])
  with self.assertRaises(PlatformError) as caught:self.snapshot([aid])
  self.assertEqual(caught.exception.code,'MERGE_PREVIEW_LIMIT')

 def test_existing_identity_fact_review_and_l3_version_are_not_transferred(self):
  aid=self.add();KnowledgeReview(self.f.store).assess(self.f.admin,self.f.scope,aid,assertion_revision=1,expected_review_revision=0,status='verified',confidence=.99,evidence=[dict(source_id=self.h.proof['source_id'],source_revision=1)],reason='Synthetic original identity review',operation_id='original-identity-review')
  self.f.store.accept(self.f.admin,self.f.scope,aid,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic existing identity acceptance',operation_id='original-identity-accept');self.drain();before=self.snapshot([aid]);self.refresh();self.h.apply();self.assertEqual(before,self.snapshot([aid]))
  self.assertEqual(self.f.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?',(aid,)).fetchone()[0],1);self.assertEqual(KnowledgeReview(self.f.store).get(self.f.admin,self.f.scope,aid)['confidence'],.99)

 def test_same_bytes_in_a_different_sqlite_storage_type_change_the_checkpoint(self):
  aid=self.add();self.f.store.db.execute('DROP TRIGGER immutable_assertion_keys_update');before=self.snapshot([aid])
  self.f.store.db.execute('UPDATE assertion_keys SET identity_key=CAST(identity_key AS BLOB) WHERE scope_id=? AND assertion_id=?',(self.f.scope,aid));self.assertNotEqual(before,self.snapshot([aid]))
