"""Agent read interfaces distinguish pending, advisory observations and active support."""
import unittest
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.evidence_review_inbox import EvidenceReviewInbox
from seraph_platform.tool_outputs import validate,metadata
import test_coalescence_intake as fixtures

class InboxTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.IntakeTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.entry=self.h.create();self.key=self.entry['coalescence']['extension_id'];self.api=EvidenceReviewInbox(self.store)
 def get(self):return self.api.get(self.agent,self.scope,extension_id=self.key)
 def test_read_only_pending_state_and_scoped_pagination_do_not_change_rows(self):
  before=self.h.snapshot()
  with request_authority([self.scope],['read']):value=self.get();page=self.api.list(self.agent,self.scope,limit=1)
  self.assertEqual(value['state'],'pending_evidence');self.assertEqual(value['assessment']['state'],'queued');self.assertFalse(value['source_support_active']);validate('evidence_review_get',value,arguments=dict(extension_id=self.key));validate('evidence_review_list',page);self.assertEqual(before,self.h.snapshot())
 def test_current_success_observation_is_advisory_and_exact_task_readable(self):
  from seraph_platform.coalescence_extension_tasks import ExtensionAssessmentTasks
  value=self.get();job=value['assessment']['job_id'];ExtensionAssessmentTasks(self.store,transport=self.h.h.transport).run_one(self.admin,self.scope,job_id=job);before=self.h.snapshot();value=self.get();self.assertEqual(value['state'],'pending_evidence');self.assertEqual(value['assessment']['observation']['verdict'],'supports');self.assertFalse(value['assessment']['evidence_approved']);validate('evidence_review_get',value);task=self.api.assessment_get(self.agent,self.scope,job_id=job);validate('evidence_review_assessment_get',task,arguments=dict(job_id=job));self.assertEqual(before,self.h.snapshot())
 def test_scope_ceiling_and_exact_identity_output_are_enforced(self):
  with request_authority([],['read']),self.assertRaises(PlatformError):self.get()
  value=self.get()
  with self.assertRaises(PlatformError):validate('evidence_review_get',value,arguments=dict(extension_id='unrelated'))
  with self.assertRaises(PlatformError):validate('evidence_review_get',value|dict(source_support_active=True))
  for name in ('evidence_review_list','evidence_review_get','evidence_review_assessment_get'):self.assertTrue(metadata(name)['annotations']['readOnlyHint'])
 def test_actual_apply_is_reported_as_active_support_not_pending_or_l3_acceptance(self):
  from seraph_platform.coalescence_extension_tasks import ExtensionAssessmentTasks
  from seraph_platform.coalescence_extension_preparation import ExtensionPreparation
  from seraph_platform.coalescence_extension_decisions import ExtensionDecisions
  from seraph_platform.coalescence_extension_apply import ExtensionApply
  job=self.get()['assessment']['job_id'];ExtensionAssessmentTasks(self.store,transport=self.h.h.transport).run_one(self.admin,self.scope,job_id=job);prepared=ExtensionPreparation(self.store).preview(self.agent,self.scope,extension_id=self.key,job_id=job);ExtensionDecisions(self.store).approve(self.admin,self.scope,extension_id=self.key,job_id=job,preparation_digest=prepared['preparation_digest'],reason='Synthetic inbox approval',operation_id='inbox-approve',confirm_approve=True);ExtensionApply(self.store).apply(self.admin,self.scope,approval_principal_id=self.admin.principal_id,approval_operation_id='inbox-approve',reason='Synthetic inbox apply',operation_id='inbox-apply',confirm_apply=True);value=self.get();self.assertEqual(value['state'],'active_support');self.assertFalse(value['knowledge_accepted']);self.assertIsNone(value['assessment']);validate('evidence_review_get',value)
 def test_stopped_source_hides_saved_observation_in_both_read_interfaces(self):
  from seraph_platform.coalescence_extension_tasks import ExtensionAssessmentTasks
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  job=self.get()['assessment']['job_id'];ExtensionAssessmentTasks(self.store,transport=self.h.h.transport).run_one(self.admin,self.scope,job_id=job);requests=ForgettingRequests(self.store);review=requests.plans.preview(self.admin,self.scope,source_id=self.h.source);request=requests.record(self.admin,self.scope,review=review,reason='Synthetic inbox stop',operation_id='inbox-stop-request',confirm_record_only=True);ForgettingStop(requests).apply(self.admin,self.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic inbox local stop',operation_id='inbox-source-stop',confirm_local_stop=True);before=self.h.snapshot();value=self.get();self.assertEqual(value['state'],'held');self.assertIsNone(value['assessment']);history=self.api.assessment_get(self.agent,self.scope,job_id=job);self.assertIsNone(history['observation']);self.assertFalse(history['inputs_current']);validate('evidence_review_get',value);validate('evidence_review_assessment_get',history);self.assertEqual(before,self.h.snapshot())
 def test_actual_read_only_mcp_get_and_list_across_all_protocols(self):
  import hashlib,http.client,json,secrets,threading
  from seraph_platform.service import Credential,ToolService,local_server
  from seraph_platform.mcp import VERSIONS
  token=secrets.token_urlsafe(32);credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.agent.principal_id,frozenset({self.scope}),self.store.clock()+60,permissions=frozenset({'read'}));server=local_server(ToolService(self.store,[credential]));thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start();before=self.h.snapshot()
  try:
   for version in VERSIONS:
    for name,args in [('evidence_review_list',dict(limit=1)),('evidence_review_get',dict(extension_id=self.key)),('evidence_review_assessment_get',dict(job_id=self.get()['assessment']['job_id']))]:
     connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)
     try:
      connection.request('POST','/mcp',json.dumps(dict(jsonrpc='2.0',id='review-read',method='tools/call',params=dict(name=name,arguments=dict(scope_id=self.scope,**args)))),{'Authorization':'Bearer '+token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':version});response=connection.getresponse();value=json.loads(response.read());self.assertEqual(response.status,200);self.assertFalse(value['result']['isError'],value['result'].get('content'));validate(name,json.loads(value['result']['content'][0]['text']),arguments=args)
     finally:connection.close()
  finally:server.shutdown();server.server_close();thread.join(2)
  self.assertEqual(before,self.h.snapshot())
