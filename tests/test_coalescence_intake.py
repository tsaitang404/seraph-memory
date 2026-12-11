"""Public default intake queues new support without pretending it is ingested."""
import json,unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.tool_outputs import validate
import test_coalescence_extension_assessment as fixtures

class IntakeTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ExtensionAssessmentTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.source=self.store.record_source(self.admin,self.scope,system='synthetic.default-intake',external_id='new',content='The host state is ready.',operation_id='intake-source')['source_id'];self.body=self.h.h.body;self.args=dict(body=self.body,source_id=self.source,source_revision=1,operation_id='default-intake')
 def create(self,**changes):return self.store.create_assertion(self.agent,self.scope,**(self.args|changes))
 def snapshot(self):return list(self.store.db.iterdump())
 def test_default_intake_returns_existing_id_and_pending_source_without_evidence_or_scores(self):
  tables=('assertions','assertion_revisions','assertion_keys','assertion_evidence','evidence_contributions','review_heads','acceptances');before={t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t)] for t in tables};value=self.create();validate('assertion_create',value,arguments=self.args);self.assertEqual(value['assertion_id'],self.h.h.target);self.assertEqual(value['coalescence']['mode'],'pending_evidence');self.assertFalse(value['coalescence']['evidence_appended'])
  for t,rows in before.items():self.assertEqual(rows,[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t)])
  self.assertEqual(self.store.db.execute('SELECT count(*) FROM coalescence_evidence_extensions WHERE source_id=?',(self.source,)).fetchone()[0],1)
 def test_same_or_distinct_operation_retry_and_another_agent_reuse_same_pending_entry(self):
  first=self.create();before=self.snapshot();self.assertEqual(first,self.create());self.assertEqual(before,self.snapshot());self.assertEqual(first,self.create(operation_id='another-intake-operation'));self.assertEqual(first,self.store.create_assertion(self.admin,self.scope,**(self.args|dict(operation_id='another-agent-intake'))))
 def test_existing_canonical_source_support_does_not_create_another_contribution(self):
  target=self.store.get_assertion(self.agent,self.scope,self.h.h.target);source=target['evidence'][0];before=self.store.db.execute('SELECT count(*) FROM evidence_contributions').fetchone()[0];value=self.create(source_id=source['source_id'],source_revision=source['source_revision']);self.assertEqual(value['coalescence']['mode'],'existing_support');self.assertNotIn('extension_id',value['coalescence']);self.assertEqual(before,self.store.db.execute('SELECT count(*) FROM evidence_contributions').fetchone()[0])
 def test_unknown_body_and_paused_adoption_remain_ambiguous_without_side_effects(self):
  from seraph_platform.coalescence_adoption_states import CoalescenceAdoptionStates
  before=self.snapshot()
  with self.assertRaises(PlatformError) as error:self.create(body=self.body|dict(text='Unreviewed new meaning'))
  self.assertEqual(error.exception.code,'IDENTITY_AMBIGUOUS');self.assertEqual(before,self.snapshot());CoalescenceAdoptionStates(self.store).set(self.admin,self.scope,adoption_id=self.h.entry['adoption_id'],expected_revision=0,state='paused',reason='Synthetic intake hold',operation_id='intake-adoption-pause',confirm_state=True)
  with self.assertRaises(PlatformError):self.create()
 def test_scope_ceiling_and_late_output_failure_leave_no_pending_receipts(self):
  before=self.snapshot()
  with request_authority([self.scope],['write']),self.assertRaises(PlatformError):self.create()
  self.assertEqual(before,self.snapshot())
  try:
   with self.store.transaction():self.create();raise RuntimeError('synthetic output failure')
  except RuntimeError:pass
  self.assertEqual(before,self.snapshot())
 def test_output_contract_refuses_fake_approval_and_wrong_source_binding(self):
  value=self.create()
  for fields in (dict(evidence_appended=True),dict(review_required=False),dict(source_id='unrelated')):
   bad={**value,'coalescence':value['coalescence']|fields}
   with self.assertRaises(PlatformError):validate('assertion_create',bad,arguments=self.args)
 def test_extraction_routes_without_claim_or_producer_binding_and_saves_exact_span_digest(self):
  from seraph_platform.extraction import Extraction
  outer=self
  class Model:
   def language(self,config,*,instructions,content):
    raw=json.loads(content);quote=outer.body['text'];return json.dumps(dict(schema='seraph.extraction/1',facts=[dict(body=outer.body,evidence=dict(start=0,end=len(quote),quote=quote))]))
  # The core accepts only a verbatim already-reviewed body; use it as the source.
  source=self.store.record_source(self.admin,self.scope,system='synthetic.extraction-intake',external_id='quote',content=self.body['text'],operation_id='intake-extraction-source')['source_id'];api=Extraction(self.store,transport=Model());entities=[self.body[k] for k in ('subject_id','object_entity_id') if k in self.body];job=api.enqueue(self.agent,self.scope,source_id=source,source_revision=1,model_revision=1,entity_ids=entities);before=self.store.db.execute('SELECT count(*) FROM extraction_claims').fetchone()[0];result=api.run_one(self.agent,self.scope);self.assertEqual(result['state'],'succeeded',result.get('error_code'));report=api.get(self.agent,self.scope,job['id'])['result'];self.assertEqual(report['ingested'],[]);self.assertEqual(len(report['coalescence_routes']),1);self.assertEqual(report['coalescence_routes'][0]['coalescence']['mode'],'pending_evidence');self.assertEqual(before,self.store.db.execute('SELECT count(*) FROM extraction_claims').fetchone()[0]);self.assertEqual(self.store.db.execute('SELECT count(*) FROM evidence_producer_bindings WHERE job_id=?',(job['id'],)).fetchone()[0],0)
 def wire(self):
  from contextlib import contextmanager
  import hashlib,http.client,secrets,threading
  from seraph_platform.service import Credential,ToolService,local_server
  @contextmanager
  def running():
   token=secrets.token_urlsafe(32);credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.agent.principal_id,frozenset({self.scope}),self.store.clock()+60,permissions=frozenset({'read','write'}));service=ToolService(self.store,[credential]);server=local_server(service);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
   def call(version,args):
    connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)
    try:
     connection.request('POST','/mcp',json.dumps(dict(jsonrpc='2.0',id='intake',method='tools/call',params=dict(name='assertion_create',arguments=dict(scope_id=self.scope,**args)))),{'Authorization':'Bearer '+token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':version});response=connection.getresponse();value=json.loads(response.read());self.assertEqual(response.status,200);return value['result']
    finally:connection.close()
   try:yield call
   finally:server.shutdown();server.server_close();thread.join(2)
  return running()
 def test_actual_mcp_write_with_read_write_only_returns_pending_for_every_protocol(self):
  from seraph_platform.mcp import VERSIONS
  self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write']);before=self.store.db.execute('SELECT count(*) FROM evidence_contributions').fetchone()[0];ids=[]
  with self.wire() as call:
   for version in VERSIONS:
    result=call(version,self.args|dict(operation_id='wire-intake-'+version));self.assertFalse(result['isError'],result.get('content'));value=json.loads(result['content'][0]['text']);validate('assertion_create',value,arguments=self.args);self.assertEqual(value['coalescence']['mode'],'pending_evidence');ids.append(value['coalescence']['extension_id'])
  self.assertEqual(len(set(ids)),1);self.assertEqual(before,self.store.db.execute('SELECT count(*) FROM evidence_contributions').fetchone()[0])
 def test_wire_output_rejection_rolls_back_pending_entry_task_and_all_receipts(self):
  from seraph_platform.core import fail
  original=validate
  def reject(name,value,**kwargs):
   original(name,value,**kwargs)
   if name=='assertion_create':fail('OUTPUT_CONTRACT_INVALID','Synthetic routed output rejection')
  with self.wire() as call:
   before=self.snapshot()
   with patch('seraph_platform.tool_outputs.validate',side_effect=reject):self.assertTrue(call('2025-11-25',self.args)['isError'])
   self.assertEqual(before,self.snapshot());self.assertFalse(call('2025-11-25',self.args)['isError'])
 def test_stopped_source_prevents_new_intake_without_replaying_raw_body(self):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  value=self.create();requests=ForgettingRequests(self.store);review=requests.plans.preview(self.admin,self.scope,source_id=self.source);request=requests.record(self.admin,self.scope,review=review,reason='Synthetic intake source stop',operation_id='intake-stop-request',confirm_record_only=True);ForgettingStop(requests).apply(self.admin,self.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic intake local source stop',operation_id='intake-source-stop',confirm_local_stop=True)
  before=self.snapshot();self.assertEqual(value,self.create());self.assertTrue(value['coalescence']['current_recheck_required'])
  with self.assertRaises(PlatformError):self.create(operation_id='intake-after-stop')
  self.assertEqual(before,self.snapshot());self.assertNotIn(self.body['text'],str(value))
 def test_tool_publishes_object_output_schema_with_both_closed_native_branches(self):
  from seraph_platform.tool_outputs import metadata
  schema=metadata('assertion_create')['outputSchema'];self.assertEqual(schema['type'],'object');self.assertEqual(len(schema['anyOf']),2)
  value=self.create()
  with self.assertRaises(PlatformError):validate('assertion_create',value|dict(approved=True),arguments=self.args)
 def test_default_intake_to_assessment_approval_apply_and_subsequent_existing_support(self):
  from seraph_platform.coalescence_extension_tasks import ExtensionAssessmentTasks
  from seraph_platform.coalescence_extension_preparation import ExtensionPreparation
  from seraph_platform.coalescence_extension_decisions import ExtensionDecisions
  from seraph_platform.coalescence_extension_apply import ExtensionApply
  first=self.create();key=first['coalescence']['extension_id'];before=self.store.db.execute('SELECT count(*) FROM evidence_contributions').fetchone()[0];tasks=ExtensionAssessmentTasks(self.store,transport=self.h.transport);job=tasks.enqueue(self.agent,self.scope,extension_id=key);self.assertEqual(tasks.run_one(self.admin,self.scope,job_id=job['id'])['state'],'succeeded');prepared=ExtensionPreparation(self.store).preview(self.agent,self.scope,extension_id=key,job_id=job['id']);ExtensionDecisions(self.store).approve(self.admin,self.scope,extension_id=key,job_id=job['id'],preparation_digest=prepared['preparation_digest'],reason='Synthetic default intake support approval',operation_id='intake-cycle-approve',confirm_approve=True);applied=ExtensionApply(self.store).apply(self.admin,self.scope,approval_principal_id=self.admin.principal_id,approval_operation_id='intake-cycle-approve',reason='Synthetic default intake evidence append',operation_id='intake-cycle-apply',confirm_apply=True);next_value=self.create(operation_id='intake-after-applied');self.assertEqual(next_value['coalescence']['mode'],'existing_support');self.assertEqual(applied['assertion_id'],first['assertion_id']);self.assertEqual(next_value['assertion_id'],first['assertion_id']);self.assertEqual(before+1,self.store.db.execute('SELECT count(*) FROM evidence_contributions').fetchone()[0]);self.assertEqual(first,self.create())
