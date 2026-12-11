"""Native candidate revision and fresh verification commit or roll back together."""
import unittest
from unittest.mock import patch
import test_adjustment_knowledge_preparation as fixtures
from seraph_platform.adjustment_knowledge_execution import AdjustmentKnowledgeExecution
from seraph_platform.review import KnowledgeReview
from seraph_platform import PlatformError

class KnowledgeExecutionTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgePreparationTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.h.build();self.f=self.h.f;self.api=AdjustmentKnowledgeExecution(self.f.store)
 def apply(self,p=None):
  p=p or self.h.preview();return self.api.apply(self.f.agent,self.f.scope,assessment_job_id=self.h.key,expected_digest=p['input_digest'],operation_id='native-knowledge-candidates')
 def replace(self,**kw):
  self.h=fixtures.KnowledgePreparationTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.h.build(**kw);self.f=self.h.f;self.api=AdjustmentKnowledgeExecution(self.f.store)
 def test_real_candidate_gets_no_old_score_and_exact_fresh_verification(self):
  p=self.h.preview();old=KnowledgeReview(self.f.store).get(self.f.agent,self.f.scope,self.h.h.assertions[0]);value=self.apply(p);self.assertEqual(value['state'],'candidates_created');item=value['items'][0];self.assertEqual(item['revision'],2);self.assertIsNone(item['confidence']);self.assertFalse(value['confidence_transferred']);self.assertFalse(value['acceptance_changed']);self.assertEqual(KnowledgeReview(self.f.store).get(self.f.agent,self.f.scope,item['target']['id'])['status'],'needs_review');self.assertEqual(KnowledgeReview(self.f.store).get(self.f.agent,self.f.scope,item['target']['id'],assertion_revision=1)['confidence'],old['confidence']);self.assertEqual(self.f.store.get_assertion(self.f.agent,self.f.scope,item['target']['id'])['body']['object_value']['value'],'corrected');before=list(self.f.store.db.iterdump());self.assertEqual(self.apply(p),value);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_feedback_failure_rolls_back_revision_key_feedback_jobs_and_receipts(self):
  p=self.h.preview();before=list(self.f.store.db.iterdump());native=KnowledgeReview.feedback
  def broken(api,*a,**kw):native(api,*a,**kw);raise RuntimeError('Synthetic final request failure')
  with patch.object(KnowledgeReview,'feedback',new=broken),self.assertRaises(RuntimeError):self.apply(p)
  self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_old_l3_acceptance_and_old_revision_are_preserved(self):
  self.replace(accepted=True);before=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM acceptances')];old=self.f.store.get_assertion(self.f.agent,self.f.scope,self.h.h.assertions[0]);value=self.apply();self.assertFalse(value['acceptance_changed']);self.assertEqual(before,[tuple(r) for r in self.f.store.db.execute('SELECT * FROM acceptances')]);saved=self.f.store.get_assertion(self.f.agent,self.f.scope,self.h.h.assertions[0],1);self.assertEqual(saved['body'],old['body']);self.assertEqual(saved['evidence'],old['evidence'])
 def test_any_held_candidate_prevents_all_effects(self):
  self.replace(enabled=False);p=self.h.preview();before=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM assertion_revisions')];value=self.apply(p);self.assertEqual(value['state'],'held');self.assertFalse(value['knowledge_changed']);self.assertEqual(value['items'],[]);self.assertEqual(before,[tuple(r) for r in self.f.store.db.execute('SELECT * FROM assertion_revisions')])
 def test_read_without_write_cannot_commit_candidates(self):
  p=self.h.preview();self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','work']);before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,list(self.f.store.db.iterdump()))

 def test_multiple_explicit_cites_attach_to_exact_new_revision(self):
  self.replace(extra_source='verified');value=self.apply();item=value['items'][0];record=self.f.store.get_assertion(self.f.agent,self.f.scope,item['target']['id']);self.assertEqual(len(record['evidence']),2);self.assertEqual(item['evidence_count'],2);self.assertEqual(len(self.f.store.get_assertion(self.f.agent,self.f.scope,item['target']['id'],1)['evidence']),1)
 def test_failure_on_second_candidate_rolls_back_first_and_its_verification_request(self):
  self.replace(count=2,all_targets=True);p=self.h.preview();before=list(self.f.store.db.iterdump());native=KnowledgeReview.feedback;calls=[]
  def broken(api,*a,**kw):
   value=native(api,*a,**kw);calls.append(1)
   if len(calls)==2:raise RuntimeError('Synthetic second candidate failure')
   return value
  with patch.object(KnowledgeReview,'feedback',new=broken),self.assertRaises(RuntimeError):self.apply(p)
  self.assertEqual(len(calls),2);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_original_l3_remains_readable_and_new_l2_is_not_confident_knowledge(self):
  from seraph_platform.retrieval import Retrieval
  self.replace(accepted=True);retrieval=Retrieval(self.f.store);before=retrieval.search(self.f.agent,self.f.scope,query='host',layer='L3')['items'];self.assertTrue(before);self.apply();after=retrieval.search(self.f.agent,self.f.scope,query='host',layer='L3')['items'];self.assertEqual([i['body'] for i in before],[i['body'] for i in after]);self.assertEqual(self.f.store.get_accepted(self.f.agent,self.f.scope,self.h.h.assertions[0])['revision'],1);self.assertEqual(retrieval.search(self.f.agent,self.f.scope,query='corrected',layer='L2',min_confidence=.1)['items'],[])
 def test_permission_change_during_final_request_rolls_back_everything(self):
  p=self.h.preview();before=list(self.f.store.db.iterdump());native=KnowledgeReview.feedback
  def revoke(api,*a,**kw):
   value=native(api,*a,**kw);self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);return value
  with patch.object(KnowledgeReview,'feedback',new=revoke),self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_original_source_mutation_during_request_is_not_accepted(self):
  p=self.h.preview();before=list(self.f.store.db.iterdump());native=KnowledgeReview.feedback
  def inject(api,*a,**kw):
   value=native(api,*a,**kw);self.f.source(external_id='unexpected-candidate-source',content='Unexpected',operation_id='unexpected-candidate-source');return value
  with patch.object(KnowledgeReview,'feedback',new=inject),self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_new_confidence_injected_by_request_cannot_be_committed(self):
  p=self.h.preview();before=list(self.f.store.db.iterdump());native=KnowledgeReview.feedback
  def approve(api,session,scope,aid,**kw):
   value=native(api,session,scope,aid,**kw);record=self.f.store.get_assertion(session,scope,aid);KnowledgeReview(self.f.store).assess(self.f.admin,scope,aid,assertion_revision=record['revision'],expected_review_revision=value['review']['review_revision'],status='verified',confidence=.99,evidence=record['evidence'],reason='Synthetic unwanted approval',operation_id='unexpected-candidate-approval');return value
  with patch.object(KnowledgeReview,'feedback',new=approve),self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,list(self.f.store.db.iterdump()))

 def test_uncited_old_evidence_is_not_automatically_inherited(self):
  self.replace(uncited_original_source=True);aid=self.h.h.assertions[0];self.assertEqual(len(self.f.store.get_assertion(self.f.agent,self.f.scope,aid)['evidence']),2);self.apply();self.assertEqual(len(self.f.store.get_assertion(self.f.agent,self.f.scope,aid)['evidence']),1);self.assertEqual(len(self.f.store.get_assertion(self.f.agent,self.f.scope,aid,1)['evidence']),2)
 def test_native_fixed_endpoint_carry_and_multiple_cites_remain_exact(self):
  from seraph_platform.assertion_interpretation import AssertionInterpretation
  self.replace(pin_original=True,extra_source='verified');aid=self.h.h.assertions[0];api=AssertionInterpretation(self.f.store)
  with self.f.store.transaction(read_only=True):old=api._interpret_in_snapshot(self.f.scope,aid,1)['endpoints']
  self.apply()
  with self.f.store.transaction(read_only=True):new=api._interpret_in_snapshot(self.f.scope,aid,2)['endpoints']
  self.assertEqual(new,old);self.assertEqual(len(self.f.store.get_assertion(self.f.agent,self.f.scope,aid)['evidence']),2)
 def test_expiry_inside_verification_request_aborts_the_whole_batch(self):
  self.replace(valid_until='1970-01-01T00:20:00+00:00');p=self.h.preview();before=list(self.f.store.db.iterdump());native=KnowledgeReview.feedback
  def expire(api,*a,**kw):
   value=native(api,*a,**kw);self.f.clock.now=1300;return value
  with patch.object(KnowledgeReview,'feedback',new=expire),self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,list(self.f.store.db.iterdump()))

 def test_later_callback_cannot_replace_an_earlier_verification_task_kind(self):
  self.replace(count=2,all_targets=True);p=self.h.preview();before=list(self.f.store.db.iterdump());native=KnowledgeReview.feedback;jobs=[]
  def tamper(api,*a,**kw):
   value=native(api,*a,**kw);jobs.append(value['verification_job_id'])
   if len(jobs)==2:self.f.store.db.execute('UPDATE jobs SET kind=? WHERE id=?',('synthetic.not-verification',jobs[0]))
   return value
  with patch.object(KnowledgeReview,'feedback',new=tamper),self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(len(jobs),2);self.assertEqual(before,list(self.f.store.db.iterdump()))

 def test_all_no_change_does_not_claim_candidate_creation_or_add_verification_work(self):
  self.replace(change={});p=self.h.preview();before=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM jobs ORDER BY id')];value=self.apply(p);self.assertEqual(value['state'],'no_change');self.assertFalse(value['knowledge_changed']);self.assertEqual(value['items'],[]);self.assertEqual(before,[tuple(r) for r in self.f.store.db.execute('SELECT * FROM jobs ORDER BY id')]);self.assertEqual(self.f.store.get_assertion(self.f.agent,self.f.scope,self.h.h.assertions[0])['current_revision'],1)
