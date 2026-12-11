"""Synthetic leased semantic work persists observations without adopting knowledge."""
import json,unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import digest,encode,request_authority
from seraph_platform.assertion_coalescence_assessment_tasks import CoalescenceAssessmentTasks
from seraph_platform.identity_fact_retention import checkpoint
import test_assertion_coalescence_assessment as fixtures

class SemanticCoalescenceTaskTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoalescenceAssessmentTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.store=self.h.store;self.transport=self.h.api.transport;self.tasks=CoalescenceAssessmentTasks(self.store,transport=self.transport)
 def enqueue(self):return self.tasks.enqueue(self.f.f.admin,self.f.f.scope,preparation_operation_id=self.h.receipt['operation_id'],confirm_enqueue=True)
 def process(self,**changes):return self.tasks.run_one(self.f.f.admin,self.f.f.scope,**changes)
 def get(self,key):return self.tasks.get(self.f.f.admin,self.f.f.scope,job_id=key)
 def test_model_observation_persists_once_without_knowledge_or_l3_effect(self):
  with self.store.transaction(read_only=True):before=checkpoint(self.store,self.f.f.scope,[self.f.a,self.f.b])
  job=self.enqueue();self.assertEqual(job,self.enqueue());done=self.process(job_id=job['id']);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['completion_digest'],digest(done['result']));self.assertTrue(done['result']['all_equivalent']);self.assertFalse(done['result']['coalescence_authorized']);self.assertEqual(self.get(job['id'])['assessment'],done['result']);self.assertEqual(self.enqueue()['id'],job['id']);self.assertEqual(len(self.h.calls),1)
  with self.store.transaction(read_only=True):self.assertEqual(before,checkpoint(self.store,self.f.f.scope,[self.f.a,self.f.b]))
 def test_restart_keeps_current_saved_observation_readable_without_model_call(self):
  job=self.enqueue();done=self.process(job_id=job['id'])
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as other:
   value=CoalescenceAssessmentTasks(other).get(self.f.f.admin,self.f.f.scope,job_id=job['id']);self.assertEqual(value['assessment'],done['result']);self.assertTrue(value['inputs_current'])
 def test_disabled_transport_does_not_claim_or_retire_queued_semantic_work(self):
  job=self.enqueue();before=self.f.snapshot()
  with self.assertRaises(PlatformError) as caught:CoalescenceAssessmentTasks(self.store).run_one(self.f.f.admin,self.f.f.scope,job_id=job['id'])
  self.assertEqual(caught.exception.code,'MODEL_DISABLED');self.assertEqual(before,self.f.snapshot())
 def test_transient_timeout_retries_with_frozen_inputs_and_safe_error_only(self):
  job=self.enqueue()
  class Timeout:
   def language(self,*args,**kwargs):raise PlatformError('MODEL_TIMEOUT','Synthetic timeout')
  self.tasks.assessment.transport=Timeout();retry=self.process(job_id=job['id']);self.assertEqual(retry['state'],'retry_wait');self.assertEqual(retry['error_code'],'MODEL_TIMEOUT');self.assertIsNone(retry['result']);now=self.store.clock();self.store.clock=lambda:now+6;self.tasks.assessment.transport=self.transport;done=self.process(job_id=job['id']);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['attempts'],2)
 def test_invalid_response_fails_without_persisting_provider_body(self):
  job=self.enqueue()
  class Invalid:
   def language(self,*args,**kwargs):return 'password=synthetic-private-provider-body'
  self.tasks.assessment.transport=Invalid();failed=self.process(job_id=job['id']);self.assertEqual(failed['state'],'failed');self.assertEqual(failed['error_code'],'COALESCENCE_ASSESSMENT_INVALID');self.assertIsNone(failed['result']);self.assertNotIn('synthetic-private-provider-body',str(self.get(job['id'])))
 def test_mid_model_hold_discards_verdict_and_supersedes_task(self):
  job=self.enqueue();self.h.hook=self.h.h.lock;done=self.process(job_id=job['id']);self.assertEqual(done['state'],'superseded');self.assertIsNone(done['result']);self.assertEqual(len(self.h.calls),1)
 def test_completion_failure_leaves_recoverable_lease_and_recovery_is_fenced(self):
  job=self.enqueue()
  with patch.object(self.tasks.queue,'complete',side_effect=RuntimeError('Synthetic completion loss')),self.assertRaises(RuntimeError):self.process(job_id=job['id'])
  running=self.tasks.queue.get(self.f.f.admin,self.f.f.scope,job['id']);self.assertEqual(running['state'],'running');self.assertIsNone(running['result']);now=self.store.clock();self.store.clock=lambda:now+601;done=self.process(job_id=job['id']);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['attempts'],2);self.assertEqual(len(self.h.calls),2)
  with self.assertRaises(PlatformError) as caught:self.tasks.queue.complete(self.f.f.admin,self.f.f.scope,job['id'],running['fencing_token'],result=done['result'])
  self.assertEqual(caught.exception.code,'STALE_LEASE')
 def test_stale_history_hides_model_text_but_retains_raw_result(self):
  job=self.enqueue();done=self.process(job_id=job['id']);self.h.h.lock();value=self.get(job['id']);self.assertTrue(value['stored_result_present']);self.assertFalse(value['inputs_current']);self.assertIsNone(value['assessment']);self.assertEqual(value['assessment_status'],'stale_or_held');self.assertEqual(json.loads(self.store.db.execute('SELECT result_json FROM jobs WHERE id=?',(job['id'],)).fetchone()[0]),done['result'])
 def test_saved_result_digest_mismatch_cannot_be_presented_as_current(self):
  job=self.enqueue();done=self.process(job_id=job['id']);value=dict(done['result'],all_equivalent=False)
  with self.store.transaction():self.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',(encode(value),job['id']))
  with self.assertRaises(PlatformError) as caught:self.get(job['id'])
  self.assertEqual(caught.exception.code,'COALESCENCE_ASSESSMENT_HISTORY_INVALID')
 def test_read_only_delegation_sees_metadata_without_model_reason(self):
  job=self.enqueue();self.process(job_id=job['id'])
  with request_authority([self.f.f.scope],['admin','read']):value=self.get(job['id'])
  self.assertTrue(value['stored_result_present']);self.assertIsNone(value['assessment']);self.assertFalse(value['coalescence_authorized']);self.assertIsNone(value['inputs_current']);self.assertFalse(value['current_inputs_checked']);self.assertEqual(value['assessment_status'],'unchecked')
 def test_default_worker_runs_semantic_task_and_disabled_default_preserves_it(self):
  from seraph_platform.worker import PipelineWorker
  job=self.enqueue();blocked=PipelineWorker(self.store).step(self.f.f.admin,self.f.f.scope);self.assertEqual(blocked['state'],'blocked');self.assertEqual(blocked['coalescence_assessment']['reason'],'MODEL_DISABLED');self.assertEqual(self.tasks.queue.get(self.f.f.admin,self.f.f.scope,job['id'])['state'],'queued');self.assertEqual(self.h.calls,[])
  done=PipelineWorker(self.store,transport=self.transport).step(self.f.f.admin,self.f.f.scope);self.assertEqual(done['coalescence_assessment']['state'],'succeeded');self.assertEqual(len(self.h.calls),1)
 def test_confirmation_and_current_work_authority_required_before_enqueue(self):
  before=self.f.snapshot()
  with self.assertRaises(PlatformError):self.tasks.enqueue(self.f.f.admin,self.f.f.scope,preparation_operation_id=self.h.receipt['operation_id'])
  with request_authority([self.f.f.scope],['admin','read','write','accept']),self.assertRaises(PlatformError):self.enqueue()
  self.assertEqual(before,self.f.snapshot())

 def test_default_pipeline_consumes_input_then_semantic_phase_with_same_preparation(self):
  from seraph_platform.worker import PipelineWorker
  from seraph_platform.assertion_coalescence_tasks import CoalescenceInputTasks
  check=CoalescenceInputTasks(self.store).enqueue(self.f.f.admin,self.f.f.scope,preparation_operation_id=self.h.receipt['operation_id'],confirm_enqueue=True);semantic=self.enqueue();worker=PipelineWorker(self.store,transport=self.transport)
  first=worker.step(self.f.f.admin,self.f.f.scope);self.assertEqual(first['coalescence_input_review']['id'],check['id']);self.assertEqual(first['coalescence_input_review']['state'],'succeeded');self.assertEqual(self.h.calls,[])
  second=worker.step(self.f.f.admin,self.f.f.scope);self.assertEqual(second['coalescence_assessment']['id'],semantic['id']);self.assertEqual(second['coalescence_assessment']['state'],'succeeded');self.assertEqual(len(self.h.calls),1)
 def test_actual_source_stop_hides_saved_model_text_without_deleting_history(self):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  job=self.enqueue();done=self.process(job_id=job['id']);requests=ForgettingRequests(self.store);review=requests.plans.preview(self.f.f.admin,self.f.f.scope,source_id=self.f.h.proof['source_id']);request=requests.record(self.f.f.admin,self.f.f.scope,review=review,reason='Synthetic source stop intent',operation_id='semantic-history-stop-request',confirm_record_only=True)
  ForgettingStop(requests).apply(self.f.f.admin,self.f.f.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic stop of model support',operation_id='semantic-history-local-stop',confirm_local_stop=True)
  history=self.get(job['id']);self.assertIsNone(history['assessment']);self.assertTrue(history['stored_result_present']);self.assertEqual(json.loads(self.store.db.execute('SELECT result_json FROM jobs WHERE id=?',(job['id'],)).fetchone()[0]),done['result'])
 def test_oversize_history_is_rejected_before_decoding_result(self):
  job=self.enqueue();self.process(job_id=job['id'])
  with self.store.transaction():self.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',(json.dumps({'untrusted':'x'*262145}),job['id']))
  with patch.object(self.tasks.queue,'_read',side_effect=AssertionError('Oversized history must not be decoded')),self.assertRaises(PlatformError) as caught:self.get(job['id'])
  self.assertEqual(caught.exception.code,'COALESCENCE_ASSESSMENT_HISTORY_INVALID')

 def test_three_authenticated_mcp_versions_consume_saved_semantic_tasks(self):
  import hashlib,secrets,threading,http.client
  from seraph_platform.service import Credential,ToolService,local_server
  from seraph_platform.mcp import VERSIONS
  token=secrets.token_urlsafe(32);credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.f.f.admin.principal_id,frozenset({self.f.f.scope}),self.store.clock()+60,permissions=frozenset({'admin','read','write','accept','work'}));service=ToolService(self.store,[credential]);service.pipeline.transport=self.transport;server=local_server(service);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
  try:
   for version in VERSIONS:
    self.h.receipt=self.h.h.prepare(preview_digest=self.h.h.preview()['plan_digest'],operation_id='semantic-mcp-preparation-'+version);job=self.enqueue();connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
    try:
     connection.request('POST','/mcp',json.dumps({'jsonrpc':'2.0','id':'semantic-cycle','method':'tools/call','params':{'name':'pipeline_run_once','arguments':{'scope_id':self.f.f.scope}}}),{'Authorization':'Bearer '+token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':version});response=connection.getresponse();message=json.loads(response.read());self.assertEqual(response.status,200);self.assertFalse(message['result']['isError']);value=json.loads(message['result']['content'][0]['text']);self.assertEqual(value['coalescence_assessment']['id'],job['id']);self.assertEqual(value['coalescence_assessment']['state'],'succeeded');self.assertFalse(value['coalescence_assessment']['result']['coalescence_authorized']);self.assertTrue(self.get(job['id'])['inputs_current'])
    finally:connection.close()
  finally:server.shutdown();server.server_close();thread.join(2)
  self.assertEqual(len(self.h.calls),len(VERSIONS))
