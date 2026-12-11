"""Shared source-review leases retain observations without approving evidence."""
import unittest
from seraph_platform import PlatformError
from seraph_platform.coalescence_extension_tasks import ExtensionAssessmentTasks,KIND
from seraph_platform.coalescence_adoption_states import CoalescenceAdoptionStates
from seraph_platform.worker import PipelineWorker
import test_coalescence_extension_assessment as fixtures

class ExtensionTasksTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ExtensionAssessmentTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.scope=self.h.scope;self.agent=self.h.agent;self.admin=self.h.admin;self.api=ExtensionAssessmentTasks(self.store,transport=self.h.transport)
  self.job=self.store.db.execute('SELECT id FROM jobs WHERE scope_id=? AND kind=?',(self.scope,KIND)).fetchone()['id']
 def get(self):return self.api.get(self.agent,self.scope,job_id=self.job)
 def test_record_queues_once_and_another_authorized_worker_completes_without_knowledge_mutation(self):
  self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write'])
  self.assertEqual(self.api.enqueue(self.agent,self.scope,extension_id=self.h.entry['extension_id'])['id'],self.job)
  tables=('assertions','assertion_revisions','assertion_evidence','evidence_contributions','acceptances','review_heads')
  before={t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t)] for t in tables}
  value=self.api.run_one(self.admin,self.scope,job_id=self.job);self.assertEqual(value['state'],'succeeded');self.assertEqual(self.get()['assessment']['observation']['verdict'],'supports');self.assertFalse(self.get()['evidence_approved'])
  for t,rows in before.items():self.assertEqual(rows,[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t)])
  self.assertEqual(len(self.h.calls),1)
 def test_disabled_worker_preserves_queue_then_injected_worker_consumes(self):
  result=PipelineWorker(self.store)._coalescence_extension_step(self.admin,self.scope);self.assertEqual(result['state'],'blocked');self.assertEqual(self.get()['attempts'],0)
  result=PipelineWorker(self.store,transport=self.h.transport)._coalescence_extension_step(self.admin,self.scope);self.assertEqual(result['state'],'succeeded')
 def test_invalid_model_output_fails_without_storing_raw_text(self):
  self.h.raw='private invalid model output';result=self.api.run_one(self.admin,self.scope,job_id=self.job);self.assertEqual(result['state'],'failed');self.assertIsNone(self.get()['assessment']);self.assertNotIn(self.h.raw,str(result))
 def test_adoption_change_during_call_supersedes_without_observation(self):
  self.h.hook=lambda:CoalescenceAdoptionStates(self.store).set(self.admin,self.scope,adoption_id=self.h.entry['adoption_id'],expected_revision=0,state='paused',reason='Synthetic review pause',operation_id='queued-extension-pause',confirm_state=True)
  result=self.api.run_one(self.admin,self.scope,job_id=self.job);self.assertEqual(result['state'],'superseded');self.assertIsNone(self.get()['assessment']);self.assertFalse(self.get()['inputs_current'])
 def test_native_stop_hides_completed_quotes_and_raw_queue_history_is_rejected(self):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  self.api.run_one(self.admin,self.scope,job_id=self.job);self.assertIsNotNone(self.get()['assessment']);requests=ForgettingRequests(self.store);review=requests.plans.preview(self.admin,self.scope,source_id=self.h.source);request=requests.record(self.admin,self.scope,review=review,reason='Synthetic review source stop',operation_id='review-source-stop-request',confirm_record_only=True);ForgettingStop(requests).apply(self.admin,self.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic local review source stop',operation_id='review-source-stop',confirm_local_stop=True)
  value=self.get();self.assertIsNone(value['assessment']);self.assertFalse(value['inputs_current']);self.assertNotIn('The host state is ready.',str(value))
  with self.assertRaises(PlatformError):self.api.queue.get(self.admin,self.scope,self.job)
  with self.assertRaises(PlatformError):self.api.queue.cancel(self.admin,self.scope,self.job)
