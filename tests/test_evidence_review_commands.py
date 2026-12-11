"""Public approval/append output boundaries preserve exact core transactions."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.evidence_review_commands import EvidenceReviewCommands
from seraph_platform.coalescence_extension_tasks import ExtensionAssessmentTasks
from seraph_platform.coalescence_extension_apply import ExtensionApply
from seraph_platform.tool_outputs import validate,metadata
import test_evidence_review_inbox as fixtures

class ReviewCommandsTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.InboxTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.key=self.h.key;self.job=self.h.get()['assessment']['job_id'];ExtensionAssessmentTasks(self.store,transport=self.h.h.h.transport).run_one(self.admin,self.scope,job_id=self.job);self.api=EvidenceReviewCommands(self.store);self.prepared=self.api.prepare(self.agent,self.scope,extension_id=self.key,job_id=self.job);self.args=dict(extension_id=self.key,job_id=self.job,preparation_digest=self.prepared['preparation_digest'],reason='Synthetic public approval',operation_id='public-review-approve',confirm_approve=True)
 def approve(self,**changes):return self.api.approve(self.admin,self.scope,**(self.args|changes))
 def test_read_preview_approval_and_native_apply_preserve_exact_identity(self):
  validate('evidence_review_prepare',self.prepared,arguments=dict(scope_id=self.scope,extension_id=self.key,job_id=self.job));approved=self.approve();validate('evidence_review_approve',approved,arguments=dict(scope_id=self.scope,**self.args));self.assertFalse(approved['evidence_appended']);applied=ExtensionApply(self.store).apply(self.admin,self.scope,approval_principal_id=approved['approval_principal_id'],approval_operation_id=approved['approval_operation_id'],reason='Synthetic public append',operation_id='public-review-apply',confirm_apply=True);validate('evidence_review_apply',applied,arguments=dict(scope_id=self.scope,confirm_apply=True));self.assertEqual(self.h.get()['state'],'active_support')
 def test_confirmation_permissions_and_digest_required_without_side_effects(self):
  before=self.h.h.snapshot()
  with self.assertRaises(PlatformError):self.approve(confirm_approve=False)
  with self.assertRaises(PlatformError):self.approve(preparation_digest='0'*64)
  with request_authority([self.scope],['read','write']),self.assertRaises(PlatformError):self.approve()
  self.assertEqual(before,self.h.h.snapshot())
 def test_public_approval_retry_is_exact_and_not_a_new_native_statement(self):
  value=self.approve();before=self.h.h.snapshot();self.assertEqual(self.approve(),value);self.assertEqual(before,self.h.h.snapshot())
  with self.assertRaises(PlatformError):self.approve(reason='Different review')
  self.assertTrue(metadata('evidence_review_prepare')['annotations']['readOnlyHint']);self.assertFalse(metadata('evidence_review_approve')['annotations']['readOnlyHint']);self.assertFalse(metadata('evidence_review_apply')['annotations']['readOnlyHint'])
 def wire(self):
  from contextlib import contextmanager
  import hashlib,http.client,json,secrets,threading
  from seraph_platform.service import Credential,ToolService,local_server
  @contextmanager
  def running():
   tokens=[secrets.token_urlsafe(32),secrets.token_urlsafe(32)];credentials=[Credential(hashlib.sha256(tokens[i].encode()).hexdigest(),actor.principal_id,frozenset({self.scope}),self.store.clock()+60,permissions=permissions) for i,(actor,permissions) in enumerate([(self.admin,frozenset({'read','write','accept','work','admin'})),(self.agent,getattr(self,'agent_permissions',frozenset({'read','write','accept'})))])];server=local_server(ToolService(self.store,credentials));thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
   def call(name,args,*,agent=False,version='2025-11-25'):
    connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)
    try:
     connection.request('POST','/mcp',json.dumps(dict(jsonrpc='2.0',id='evidence-write',method='tools/call',params=dict(name=name,arguments=dict(scope_id=self.scope,**args)))),{'Authorization':'Bearer '+tokens[int(agent)],'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':version});response=connection.getresponse();value=json.loads(response.read());
     if response.status!=200:
      self.assertEqual(response.status,400,value);self.assertEqual(value,{'error':'INSUFFICIENT_SCOPE'});return dict(isError=True,http_status=response.status,error=value['error'])
     self.assertIn('result',value,value);result=value['result'];return result if result['isError'] else json.loads(result['content'][0]['text'])
    finally:connection.close()
   try:yield call
   finally:server.shutdown();server.server_close();thread.join(2)
  return running()
 def test_actual_cross_actor_public_cycle_and_retries_across_protocols(self):
  from seraph_platform.mcp import VERSIONS
  self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write','accept'])
  with self.wire() as call:
   prepared=call('evidence_review_prepare',dict(extension_id=self.key,job_id=self.job),agent=True,version=VERSIONS[0]);args=self.args|dict(preparation_digest=prepared['preparation_digest']);approved=call('evidence_review_approve',args,agent=True,version=VERSIONS[1]);self.assertEqual(approved['approval_principal_id'],self.agent.principal_id);apply_args=dict(approval_principal_id=approved['approval_principal_id'],approval_operation_id=approved['approval_operation_id'],reason='Synthetic wire append',operation_id='wire-evidence-apply',confirm_apply=True);before=self.h.h.snapshot();denied=call('evidence_review_apply',apply_args,agent=True);self.assertTrue(denied['isError']);self.assertEqual(before,self.h.h.snapshot());applied=call('evidence_review_apply',apply_args,version=VERSIONS[-1]);self.assertTrue(applied['routing_revalidated']);self.assertEqual(call('evidence_review_get',dict(extension_id=self.key))['state'],'active_support');before=self.h.h.snapshot()
   for version in VERSIONS:self.assertEqual(call('evidence_review_apply',apply_args,version=version),applied)
   self.assertEqual(before,self.h.h.snapshot())
 def test_wire_output_rejection_rolls_back_approval_then_apply_including_nested_receipts(self):
  from seraph_platform.core import fail
  native=validate
  def reject(target):
   def checked(name,value,**kwargs):
    native(name,value,**kwargs)
    if name==target:fail('OUTPUT_CONTRACT_INVALID','Synthetic evidence write output failure')
   return checked
  with self.wire() as call:
   before=self.h.h.snapshot()
   with patch('seraph_platform.tool_outputs.validate',side_effect=reject('evidence_review_approve')):self.assertTrue(call('evidence_review_approve',self.args)['isError'])
   self.assertEqual(before,self.h.h.snapshot());approved=call('evidence_review_approve',self.args);args=dict(approval_principal_id=approved['approval_principal_id'],approval_operation_id=approved['approval_operation_id'],reason='Synthetic output-boundary append',operation_id='output-evidence-apply',confirm_apply=True);before=self.h.h.snapshot()
   with patch('seraph_platform.tool_outputs.validate',side_effect=reject('evidence_review_apply')):self.assertTrue(call('evidence_review_apply',args)['isError'])
   self.assertEqual(before,self.h.h.snapshot());self.assertTrue(call('evidence_review_apply',args)['routing_revalidated'])
