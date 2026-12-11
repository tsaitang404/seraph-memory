"""Explicit failed-task budget control preserves native identity and audit."""
import unittest
from unittest.mock import patch
import test_adjudication_consumer as fixtures
from seraph_platform.verification_consumer import AdjudicationConsumer
from seraph_platform.verification_resume import VerificationResume
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate

class VerificationResumeTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjudicationConsumerTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.h.allow();self.f=self.h.f
  def uncertain(*args):
   value=self.h.evaluator(*args);value.update(outcome='uncertain',confidence=.2);return value
  consumer=AdjudicationConsumer(self.h.client,uncertain)
  for _ in range(3):self.result=consumer.run_once();self.f.now+=100
  self.assertEqual(self.result['job_state'],'failed');self.key=self.result['job_id'];self.api=VerificationResume(self.f.store)
  self.job=self.h.client.call('verification_get',dict(job_id=self.key))
 def args(self,**kw):
  return dict(job_id=self.key,expected_fencing_token=self.job['fencing_token'],expected_input_digest=self.job['input_digest'],reason='Synthetic deliberate extra budget',operation_id='resume-original',additional_attempts=3,confirm_resume=True,**kw)
 def resume(self,**kw):return self.api.apply(self.f.owner,self.f.scope,**self.args(**kw))
 def test_exact_id_budget_and_original_input_survive_resume_and_replay(self):
  before_jobs=self.f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0];before_calls=self.h.calls
  receipt=self.resume();validate('verification_resume',receipt,arguments=self.args())
  self.assertEqual(receipt['previous_error_code'],self.job['error_code']);self.assertEqual(receipt['previous_retry_digest'],self.job['retry_digest']);self.assertEqual(receipt['previous_updated_at'],self.job['updated_at'])
  current=self.h.client.call('verification_get',dict(job_id=self.key));self.assertEqual(current['state'],'queued');self.assertEqual(current['attempts'],3);self.assertEqual(current['max_attempts'],6)
  for key in ('id','input_digest','payload','input_versions'):self.assertEqual(current[key],self.job[key])
  self.assertGreater(current['fencing_token'],self.job['fencing_token']);self.assertIsNone(current['lease_owner'])
  self.assertEqual(self.h.calls,before_calls);self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],before_jobs)
  before=list(self.f.store.db.iterdump());self.assertEqual(self.resume(),receipt);self.assertEqual(list(self.f.store.db.iterdump()),before)
  outcome=AdjudicationConsumer(self.h.client,self.h.evaluator).run_once();self.assertTrue(outcome['assessment_applied'])
  current=self.h.client.call('verification_get',dict(job_id=self.key));self.assertEqual(current['id'],self.key);self.assertEqual(current['attempts'],4)
  args=self.args();args.update(operation_id='resume-after-success',expected_fencing_token=current['fencing_token'])
  before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:self.api.apply(self.f.owner,self.f.scope,**args)
  self.assertEqual(caught.exception.code,'VERIFICATION_RESUME_BLOCKED');self.assertEqual(list(self.f.store.db.iterdump()),before)
  before=list(self.f.store.db.iterdump());self.assertEqual(self.resume(),receipt);self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_missing_confirmation_or_ordinary_work_identity_cannot_extend_budget(self):
  args=self.args();args['confirm_resume']=False;before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.api.apply(self.f.owner,self.f.scope,**args)
  self.assertEqual(list(self.f.store.db.iterdump()),before)
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write','work']);before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.api.apply(self.f.agent,self.f.scope,**self.args())
  self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_stale_generation_digest_or_changed_review_is_not_resumable(self):
  for field,value in [('expected_fencing_token',self.job['fencing_token']+1),('expected_input_digest','0'*64)]:
   args=self.args();args[field]=value;before=list(self.f.store.db.iterdump())
   with self.assertRaises(PlatformError):self.api.apply(self.f.owner,self.f.scope,**args)
   self.assertEqual(list(self.f.store.db.iterdump()),before)
  from seraph_platform.review import KnowledgeReview
  KnowledgeReview(self.f.store).feedback(self.f.owner,self.f.scope,self.job['payload']['assertion_id'],assertion_revision=1,kind='uncertain',reason='Synthetic newer review',operation_id='resume-review-change')
  before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.resume()
  self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_paused_policy_rejects_old_initial_task_budget(self):
  from seraph_platform.automation import AutomationPolicy,DEFAULTS
  AutomationPolicy(self.f.store).configure(self.f.owner,self.f.scope,values=dict(DEFAULTS,auto_verify=False),expected_revision=0,reason='Synthetic policy pause',operation_id='resume-pause')
  before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.resume()
  self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_old_owner_retry_is_fenced_and_distinct_resume_cannot_overwrite_queued_work(self):
  self.resume();before=list(self.f.store.db.iterdump())
  from seraph_platform.verification import Verification
  with self.assertRaises(PlatformError):Verification(self.f.store).retry(self.f.agent,self.f.scope,self.key,self.job['fencing_token'],error_code='ADJUDICATION_UNCERTAIN')
  args=self.args();args.update(operation_id='resume-another',expected_fencing_token=self.job['fencing_token']+1)
  with self.assertRaises(PlatformError):self.api.apply(self.f.owner,self.f.scope,**args)
  self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_invalid_extension_or_secret_reason_is_rejected_without_writes(self):
  for change in [dict(additional_attempts=0),dict(additional_attempts=True),dict(additional_attempts=11),dict(reason='password=synthetic-never-store')]:
   args=self.args();args.update(change);before=list(self.f.store.db.iterdump())
   with self.assertRaises(PlatformError):self.api.apply(self.f.owner,self.f.scope,**args)
   self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_service_result_contract_rejection_rolls_back_task_receipt_and_event(self):
  token=self.f.token;credential=self.f.service.authenticate('Bearer '+token);native=self.f.service.tools['verification_resume'];before=list(self.f.store.db.iterdump())
  def bad(*args,**kw):
   value=self.api.apply(*args,**kw);return dict(value,max_attempts=value['max_attempts']+1)
  self.f.service.tools['verification_resume']=(bad,native[1])
  try:
   with self.assertRaises(PlatformError) as caught:self.f.service.call(credential,'verification_resume',dict(scope_id=self.f.scope,**self.args()))
   self.assertEqual(caught.exception.code,'OUTPUT_CONTRACT_INVALID')
  finally:self.f.service.tools['verification_resume']=native
  self.assertEqual(list(self.f.store.db.iterdump()),before)

 def test_cumulative_native_ceiling_cannot_be_extended(self):
  from seraph_platform.queue import JobQueue
  queue=JobQueue(self.f.store)
  with self.f.store.transaction():task=queue._enqueue(self.f.scope,kind='knowledge.adjudicate',dedupe_key='synthetic-budget-ceiling',payload=self.job['payload'],input_versions=self.job['input_versions'],max_attempts=100)
  leased=queue.claim(self.f.agent,self.f.scope,kinds=['knowledge.adjudicate'],job_id=task['id'])
  failed=queue.retry(self.f.agent,self.f.scope,task['id'],leased['fencing_token'],error_code='SYNTHETIC_STOP',retryable=False)
  args=self.args();args.update(job_id=failed['id'],expected_fencing_token=failed['fencing_token'],expected_input_digest=failed['input_digest'])
  before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:self.api.apply(self.f.owner,self.f.scope,**args)
  self.assertEqual(caught.exception.code,'VERIFICATION_BUDGET_LIMIT');self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_each_declared_permission_is_required_before_resumption(self):
  for missing in ('read','write','work','accept'):
   self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,[x for x in ('read','write','work','accept') if x!=missing])
   before=list(self.f.store.db.iterdump())
   with self.assertRaises(PlatformError):self.api.apply(self.f.agent,self.f.scope,**self.args())
   self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_material_evidence_change_cannot_be_overridden_by_resumption(self):
  record=self.f.store.get_assertion(self.f.owner,self.f.scope,self.job['payload']['assertion_id'])
  source=self.f.store.record_source(self.f.owner,self.f.scope,system='synthetic.resume',external_id='new-evidence',content='A further synthetic observation.',operation_id='resume-new-source')['source_id']
  self.f.store.create_assertion(self.f.owner,self.f.scope,body=record['body'],source_id=source,source_revision=1,operation_id='resume-new-evidence')
  before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:self.resume()
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_concurrent_confirmations_extend_budget_only_once(self):
  from concurrent.futures import ThreadPoolExecutor
  from seraph_platform import PlatformStore
  def apply(index):
   store=PlatformStore(self.f.store.path,clock=self.f.store.clock)
   try:
    args=self.args();args['operation_id']='resume-concurrent-'+str(index)
    try:return ('resumed',VerificationResume(store).apply(self.f.owner,self.f.scope,**args))
    except PlatformError as error:return ('blocked',error.code)
   finally:store.close()
  with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(apply,range(2)))
  self.assertEqual([r[0] for r in results].count('resumed'),1);self.assertEqual([r[0] for r in results].count('blocked'),1)
  current=self.h.client.call('verification_get',dict(job_id=self.key));self.assertEqual((current['attempts'],current['max_attempts'],current['fencing_token']),(3,6,self.job['fencing_token']+1))
 def test_same_operation_cannot_be_reused_for_a_different_budget(self):
  self.resume();args=self.args();args['additional_attempts']=4;before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.api.apply(self.f.owner,self.f.scope,**args)
  self.assertEqual(list(self.f.store.db.iterdump()),before)

 def test_legacy_unbound_failed_task_cannot_be_adopted_as_native_resumption(self):
  from seraph_platform.queue import JobQueue
  queue=JobQueue(self.f.store);payload={k:self.job['payload'][k] for k in ('assertion_id','assertion_revision','review_revision')}
  with self.f.store.transaction():legacy=queue._enqueue(self.f.scope,kind='knowledge.verify',dedupe_key='legacy-unbound-resume',payload=payload,input_versions=[])
  task=queue.claim(self.f.agent,self.f.scope,kinds=['knowledge.verify'],job_id=legacy['id'])
  failed=queue.retry(self.f.agent,self.f.scope,task['id'],task['fencing_token'],error_code='SYNTHETIC_LEGACY_FAILURE',retryable=False)
  args=self.args();args.update(job_id=failed['id'],expected_fencing_token=failed['fencing_token'],expected_input_digest=failed['input_digest'])
  before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:self.api.apply(self.f.owner,self.f.scope,**args)
  self.assertEqual(caught.exception.code,'VERIFICATION_RESUME_BLOCKED');self.assertEqual(list(self.f.store.db.iterdump()),before)
