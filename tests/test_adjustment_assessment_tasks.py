"""Native assessment leases bind saved plans and never change business knowledge."""
import unittest,json
from unittest.mock import patch
import test_adjustment_assessment as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.adjustment_assessment_tasks import AdjustmentAssessmentTasks,KIND

class AssessmentTaskTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentAssessmentTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.api=AdjustmentAssessmentTasks(self.f.store,transport=self.h.api.transport)
 def enqueue(self):return self.api.enqueue(self.f.agent,self.f.scope,plan_job_id=self.h.key)
 def process(self):return self.api.run_one(self.f.agent,self.f.scope)
 def test_deduplicated_assessment_persists_after_reopen_without_knowledge_changes(self):
  f=self.f;job=self.enqueue();self.assertEqual(job,self.enqueue());self.assertEqual(self.h.calls,[])
  before={t:[tuple(r) for r in f.store.db.execute('SELECT * FROM '+t)] for t in ('entity_revisions','assertion_revisions','operations','outbox')}
  transport=self.h.api.transport;f.store.close();f.store=PlatformStore(f.store.path,clock=f.clock);self.addCleanup(f.store.close);self.api=AdjustmentAssessmentTasks(f.store,transport=transport)
  done=self.process();self.assertEqual(done['state'],'succeeded');self.assertFalse(done['result']['knowledge_changed']);self.assertFalse(done['result']['automatic_write_authorized'])
  self.assertEqual(done['result']['job_id'],self.h.key);self.assertEqual(len(self.h.calls),1);self.assertEqual(self.process(),{'state':'idle'});self.assertEqual(self.enqueue()['id'],job['id'])
  for table,rows in before.items():self.assertEqual([tuple(r) for r in f.store.db.execute('SELECT * FROM '+table+(" WHERE event_type!='knowledge.adjustment_assessed'" if table=='outbox' else ''))],rows)
 def test_stale_before_claim_is_superseded_without_model(self):
  job=self.enqueue();f=self.f;f.store.revise_entity(f.admin,f.scope,self.h.h.h.h.entity,name='Changed',description='',expected_revision=1,reason='Concurrent edit',operation_id='assessment-queue-stale')
  self.assertEqual(self.process(),{'state':'idle'});self.assertEqual(self.api.get(f.agent,f.scope,job['id'])['state'],'superseded');self.assertEqual(self.h.calls,[])
 def test_source_stop_during_model_supersedes_without_result(self):
  job=self.enqueue();self.h.hook=lambda:self.h.h.stop(self.h.h.h.h.source['source_id'])
  with self.assertRaises(PlatformError) as error:self.process()
  self.assertEqual(error.exception.code,'STALE_LEASE');done=self.api.get(self.f.agent,self.f.scope,job['id']);self.assertEqual(done['state'],'superseded');self.assertIsNone(done['result']);self.assertEqual(len(self.h.calls),1)
 def test_change_after_model_check_before_completion_cannot_save_result(self):
  job=self.enqueue();native=self.api.queue.complete;f=self.f
  def race(*args,**kwargs):
   f.store.revise_entity(f.admin,f.scope,self.h.h.h.h.entity,name='Changed after model',description='',expected_revision=1,reason='Commit race',operation_id='assessment-complete-race')
   return native(*args,**kwargs)
  with patch.object(self.api.queue,'complete',side_effect=race):done=self.process()
  self.assertEqual(done['state'],'superseded');self.assertIsNone(done['result']);self.assertEqual(len(self.h.calls),1)
 def test_transient_failure_has_three_attempt_budget_and_safe_error(self):
  calls=[]
  class Broken:
   def language(self,*args,**kwargs):calls.append(1);raise RuntimeError('private provider response')
  self.api=AdjustmentAssessmentTasks(self.f.store,transport=Broken());job=self.enqueue()
  for attempt in range(1,4):
   done=self.process();self.assertEqual(done['attempts'],attempt);self.assertEqual(done['error_code'],'ADJUSTMENT_ASSESSMENT_ERROR');self.assertEqual(done['state'],'failed' if attempt==3 else 'retry_wait');self.f.clock.now+=100
  self.assertEqual(len(calls),3);self.assertEqual(self.enqueue()['id'],job['id']);self.assertEqual(self.process(),{'state':'idle'});self.assertNotIn('private provider',json.dumps(done))
 def test_malformed_response_is_terminal_and_default_model_disabled(self):
  class Broken:
   def language(self,*args,**kwargs):return '{invalid'
  self.api=AdjustmentAssessmentTasks(self.f.store,transport=Broken());self.enqueue();done=self.process()
  self.assertEqual(done['state'],'failed');self.assertEqual(done['error_code'],'ADJUSTMENT_ASSESSMENT_INVALID');self.assertEqual(done['attempts'],1)
 def test_disabled_transport_is_terminal(self):
  self.api=AdjustmentAssessmentTasks(self.f.store);self.enqueue();done=self.process()
  self.assertEqual(done['state'],'failed');self.assertEqual(done['error_code'],'MODEL_DISABLED');self.assertEqual(self.h.calls,[])
 def test_expired_lease_reclaims_and_fences_old_generation(self):
  job=self.enqueue();f=self.f;old=self.api.queue.claim(f.agent,f.scope,kinds=[KIND],lease_seconds=1);f.clock.now+=2
  done=self.process();self.assertEqual(done['state'],'succeeded');self.assertEqual(done['attempts'],2)
  with self.assertRaises(PlatformError):self.api.queue.complete(f.agent,f.scope,job['id'],old['fencing_token'],result=done['result'])
 def test_cancel_during_model_prevents_completion(self):
  job=self.enqueue();f=self.f;self.h.hook=lambda:self.api.queue.cancel(f.agent,f.scope,job['id'])
  with self.assertRaises(PlatformError) as error:self.process()
  self.assertEqual(error.exception.code,'STALE_LEASE');self.assertIsNone(self.api.get(f.agent,f.scope,job['id'])['result'])
 def test_read_only_and_cross_scope_and_outer_transaction_refused(self):
  f=self.f
  with self.assertRaises(PlatformError):self.api.enqueue(f.agent,f.private,plan_job_id=self.h.key)
  f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read'])
  with self.assertRaises(PlatformError):self.enqueue()
  with self.assertRaises(PlatformError):self.process()
  with f.store.transaction(),self.assertRaises(PlatformError):self.process()
  self.assertEqual(self.h.calls,[])
 def test_unbound_generic_queue_job_never_adopted(self):
  f=self.f;job=self.api.queue.enqueue(f.agent,f.scope,kind=KIND,dedupe_key='unbound-assessment',payload={},input_versions=[])
  self.assertEqual(job['state'],'superseded');self.assertEqual(self.process(),{'state':'idle'});self.assertEqual(self.h.calls,[])
 def test_enqueue_binding_mismatch_does_not_reach_provider(self):
  job=self.enqueue();wrong=dict(job['payload']['binding']);wrong['request_digest']='0'*64
  with self.assertRaises(PlatformError):self.h.api.assess(self.f.agent,self.f.scope,self.h.key,_expected_binding=wrong)
  self.assertEqual(self.h.calls,[])

 def test_policy_revision_change_after_snapshot_is_checked_at_commit(self):
  from seraph_platform.adjustment_policy import AdjustmentPolicy
  self.enqueue();native=self.api.queue.complete;f=self.f
  def race(*args,**kwargs):
   AdjustmentPolicy(f.store).configure(f.admin,f.scope,values=dict(enabled=False,skill_id='memory.adjust'),expected_revision=0,reason='Suspend current tasks',operation_id='assessment-queue-policy')
   return native(*args,**kwargs)
  with patch.object(self.api.queue,'complete',side_effect=race):done=self.process()
  self.assertEqual(done['state'],'superseded');self.assertIsNone(done['result'])
 def test_expiration_during_model_does_not_store_observation(self):
  job=self.enqueue();f=self.f;self.h.hook=lambda:setattr(f.clock,'now',f.clock.now+601)
  with self.assertRaises(PlatformError) as error:self.process()
  self.assertEqual(error.exception.code,'STALE_LEASE');self.assertIsNone(self.api.get(f.agent,f.scope,job['id'])['result'])
 def test_permission_revocation_during_model_leaves_result_uncommitted(self):
  job=self.enqueue();f=self.f;self.h.hook=lambda:f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read'])
  with self.assertRaises(PlatformError):self.process()
  self.assertIsNone(self.api.get(f.admin,f.scope,job['id'])['result'])

 def test_old_task_contract_is_not_adopted_under_new_meaning_rules(self):
  from seraph_platform.adjustment_assessment_tasks import SCHEMA
  f=self.f;current=self.enqueue();payload=dict(current['payload'],schema='seraph.adjustment-assessment-task/1')
  old=self.api.queue.enqueue(f.agent,f.scope,kind=KIND,dedupe_key='historical-meaningless-assessment',payload=payload,input_versions=current['input_versions'])
  self.assertEqual(old['state'],'superseded');self.assertEqual(current['payload']['schema'],SCHEMA)
  done=self.process();self.assertEqual(done['id'],current['id']);self.assertEqual(done['result']['schema'],'seraph.adjustment-assessment/2');self.assertEqual(done['result']['assessments'][0]['meaning'],'changed');self.assertFalse(done['result']['automatic_write_authorized'])
