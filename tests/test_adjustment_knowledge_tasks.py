"""Durable candidate tasks preserve native receipts, leases and fresh-review work."""
import unittest
from unittest.mock import patch
import test_adjustment_knowledge_preparation as fixtures
from seraph_platform.adjustment_knowledge_tasks import AdjustmentKnowledgeTasks,KIND
from seraph_platform import PlatformStore,PlatformError

class KnowledgeTaskTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgePreparationTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.h.build();self.f=self.h.f;self.api=AdjustmentKnowledgeTasks(self.f.store)
 def enqueue(self):return self.api.enqueue(self.f.agent,self.f.scope,assessment_job_id=self.h.key)
 def test_deduplicate_create_one_candidate_and_one_fresh_verification_request(self):
  job=self.enqueue();self.assertEqual(job['id'],self.enqueue()['id']);done=self.api.run_one(self.f.worker,self.f.scope);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['attempts'],1);self.assertEqual(done['result']['state'],'candidates_created');self.assertIsNone(done['result']['items'][0]['confidence']);self.assertFalse(done['result']['acceptance_changed']);self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['result'],done['result']);before=list(self.f.store.db.iterdump());self.assertEqual(self.api.run_one(self.f.worker,self.f.scope),dict(state='idle'));self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_reopen_allows_different_authorized_worker_to_resume(self):
  job=self.enqueue();store=PlatformStore(self.f.store.path,clock=self.f.clock)
  try:
   done=AdjustmentKnowledgeTasks(store).run_one(self.f.other_worker,self.f.scope);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['id'],job['id'])
  finally:store.close()
 def test_effect_failure_rolls_back_candidate_and_review_work_before_retry(self):
  job=self.enqueue();native=self.api.execution.apply
  def fail_after(*a,**kw):native(*a,**kw);raise RuntimeError('Synthetic interrupted candidate commit')
  with patch.object(self.api.execution,'apply',side_effect=fail_after):done=self.api.run_one(self.f.worker,self.f.scope)
  self.assertEqual(done['state'],'retry_wait');self.assertEqual(done['attempts'],1);self.assertEqual(self.f.store.get_assertion(self.f.agent,self.f.scope,self.h.h.assertions[0])['current_revision'],1);self.f.clock.now+=10;done=self.api.run_one(self.f.worker,self.f.scope);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['attempts'],2);self.assertEqual(done['id'],job['id'])
 def test_expired_lease_cannot_repeat_the_new_workers_candidate(self):
  job=self.enqueue();lease=self.api.queue.claim(self.f.worker,self.f.scope,kinds=[KIND],lease_seconds=5);self.f.clock.now+=6;done=self.api.run_one(self.f.other_worker,self.f.scope);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['fencing_token'],lease['fencing_token']+1)
  with self.assertRaises(PlatformError):self.api.queue.complete(self.f.worker,self.f.scope,job['id'],lease['fencing_token'],result={})
  self.assertEqual(self.f.store.get_assertion(self.f.agent,self.f.scope,self.h.h.assertions[0])['current_revision'],2)
 def test_postcommit_lost_reply_recovers_original_candidate_receipt(self):
  job=self.enqueue();native=self.api.queue.complete
  def lost(*a,**kw):native(*a,**kw);raise RuntimeError('Synthetic lost reply')
  with patch.object(self.api.queue,'complete',side_effect=lost):done=self.api.run_one(self.f.worker,self.f.scope)
  self.assertEqual(done['id'],job['id']);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['attempts'],1)
 def test_new_source_invalidates_pending_candidate_generation(self):
  job=self.enqueue();self.f.source(external_id='new-native-source',content='Synthetic changed source inventory',operation_id='new-native-source');self.assertEqual(self.api.run_one(self.f.worker,self.f.scope),dict(state='idle'));self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['state'],'superseded')
 def test_three_failures_keep_original_budget_after_reenqueue(self):
  job=self.enqueue()
  with patch.object(self.api.execution,'apply',side_effect=RuntimeError('Synthetic failure')):
   for i in range(3):
    done=self.api.run_one(self.f.worker,self.f.scope);self.assertEqual(done['attempts'],i+1);self.f.clock.now+=100
  self.assertEqual(done['state'],'failed');self.assertEqual(self.enqueue()['id'],job['id']);self.assertEqual(self.enqueue()['attempts'],3)
 def test_forged_success_is_not_native_candidate_creation(self):
  job=self.enqueue();self.f.store.db.execute("UPDATE jobs SET state='succeeded',result_json='{}' WHERE id=?",(job['id'],))
  with self.assertRaises(PlatformError):self.api.get(self.f.agent,self.f.scope,job['id'])
 def test_forged_fresh_review_request_rolls_back_all_effects(self):
  self.enqueue();native=self.api.execution.apply
  def forged(*a,**kw):value=native(*a,**kw);value['items'][0]['verification_job_id']='wrong-request';return value
  with patch.object(self.api.execution,'apply',side_effect=forged):done=self.api.run_one(self.f.worker,self.f.scope)
  self.assertEqual(done['state'],'failed');self.assertEqual(done['error_code'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.f.store.get_assertion(self.f.agent,self.f.scope,self.h.h.assertions[0])['current_revision'],1)
 def test_cancelled_task_stays_cancelled_after_reenqueue(self):
  job=self.enqueue();self.api.queue.cancel(self.f.agent,self.f.scope,job['id']);self.assertEqual(self.api.run_one(self.f.worker,self.f.scope),dict(state='idle'));self.assertEqual(self.enqueue()['id'],job['id']);self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['state'],'cancelled')
 def test_later_review_does_not_rewrite_candidate_creation_history(self):
  from seraph_platform.review import KnowledgeReview
  job=self.enqueue();done=self.api.run_one(self.f.worker,self.f.scope);item=done['result']['items'][0];record=self.f.store.get_assertion(self.f.agent,self.f.scope,item['target']['id']);KnowledgeReview(self.f.store).assess(self.f.admin,self.f.scope,item['target']['id'],assertion_revision=2,expected_review_revision=item['review_revision'],status='verified',confidence=.9,evidence=record['evidence'],reason='Synthetic later independent review',operation_id='later-candidate-review');saved=self.api.get(self.f.agent,self.f.scope,job['id']);self.assertEqual(saved['result'],done['result']);self.assertIsNone(saved['result']['items'][0]['confidence']);self.assertEqual(KnowledgeReview(self.f.store).get(self.f.agent,self.f.scope,item['target']['id'])['confidence'],.9)
 def test_new_identity_owner_supersedes_candidate_before_claim(self):
  job=self.enqueue();aid=self.h.h.assertions[0];old=self.f.store.get_assertion(self.f.admin,self.f.scope,aid);self.f.store.create_assertion(self.f.admin,self.f.scope,body={**old['body'],'text':'Other reviewed candidate','object_value':{'type':'string','value':'corrected'}},source_id=self.h.h.source['source_id'],source_revision=1,operation_id='new-candidate-key-owner');self.assertEqual(self.api.run_one(self.f.worker,self.f.scope),dict(state='idle'));self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['state'],'superseded')
