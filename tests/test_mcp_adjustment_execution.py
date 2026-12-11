"""Actual local MCP execution packets preserve native transactions and role ceilings."""
import copy,hashlib,http.client,json,threading,unittest
from unittest.mock import patch
from dataclasses import replace
import test_adjustment_execution as fixtures
from seraph_platform import PlatformError
from seraph_platform.core import encode
from seraph_platform.service import ToolService,Credential,local_server
from seraph_platform.tool_outputs import validate

class AdjustmentExecutionWireTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentExecutionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.prepare();self.f=self.h.f;self.token='t'*43
  credential=Credential(hashlib.sha256(self.token.encode()).hexdigest(),self.f.agent.principal_id,frozenset({self.f.scope}),self.f.clock.now+3600)
  self.service=ToolService(self.f.store,credentials=(credential,));self.server=local_server(self.service);thread=threading.Thread(target=self.server.serve_forever,daemon=True);thread.start()
  def close():self.server.shutdown();thread.join(3);self.server.server_close()
  self.addCleanup(close)
 def prepare(self):self.h.build()
 def raw(self,name,args=None,version='2025-11-25',expected_status=200):
  connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)
  try:
   body=dict(jsonrpc='2.0',id='execution-wire',method='tools/call',params=dict(name=name,arguments={'scope_id':self.f.scope,**(args or {})}))
   connection.request('POST','/mcp',encode(body).encode(),{'Authorization':'Bearer '+self.token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':version})
   response=connection.getresponse();self.assertEqual(response.status,expected_status);packet=json.loads(response.read());return packet['result'] if expected_status==200 else packet
  finally:connection.close()
 def rpc(self,name,args=None,version='2025-11-25'):
  result=self.raw(name,args,version);self.assertFalse(result['isError'],result['content']);value=json.loads(result['content'][0]['text'])
  if version=='2025-03-26':self.assertNotIn('structuredContent',result)
  else:self.assertEqual(result['structuredContent'],value)
  return value
 def preview(self):return self.rpc('adjustment_execution_preview',dict(assessment_job_id=self.h.key))
 def args(self,preview):return dict(assessment_job_id=self.h.key,expected_digest=preview['input_digest'],operation_id='execution-wire-apply')
 def snapshot(self):return list(self.f.store.db.iterdump())
 def test_both_protocols_preview_read_only_and_apply_exact_native_revision(self):
  before=self.snapshot();modern=self.preview();legacy=self.rpc('adjustment_execution_preview',dict(assessment_job_id=self.h.key),version='2025-03-26')
  self.assertEqual(modern,legacy);self.assertFalse(modern['automatic_write_authorized']);self.assertNotIn('This host runs',json.dumps(modern));self.assertEqual(self.snapshot(),before)
  result=self.rpc('adjustment_execution_apply',self.args(modern));self.assertTrue(result['knowledge_changed']);self.assertEqual(result['items'][0]['revision'],3)
  before=self.snapshot();self.assertEqual(self.rpc('adjustment_execution_apply',self.args(modern),version='2025-03-26'),result);self.assertEqual(self.snapshot(),before);self.assertEqual(len(self.h.calls),2)
 def test_invalid_output_rolls_back_actual_revisions_receipts_and_events(self):
  preview=self.preview();name='adjustment_execution_apply';original,description=self.service.tools[name]
  def broken(*args,**kwargs):
   value=original(*args,**kwargs);value['items'][0]['target']['id']='different-native-target';return value
  self.service.tools[name]=(broken,description);before=self.snapshot()
  try:
   result=self.raw(name,self.args(preview));self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.snapshot(),before)
  finally:self.service.tools[name]=(original,description)
  self.assertTrue(self.rpc(name,self.args(preview))['knowledge_changed'])
 def test_scope_credentials_and_current_grants_are_not_inferred_or_expanded(self):
  preview=self.preview();before=self.snapshot()
  for changes in (dict(scope_id=self.f.private),dict(expected_digest='0'*64),dict(expected_digest='invalid')):
   self.assertTrue(self.raw('adjustment_execution_apply',dict(self.args(preview),**changes))['isError']);self.assertEqual(self.snapshot(),before)
  self.service.credentials=tuple(replace(c,permissions=frozenset({'read','work'})) for c in self.service.credentials)
  self.assertIn('error',self.raw('adjustment_execution_apply',self.args(preview),expected_status=400));self.assertEqual(self.snapshot(),before)
  self.assertEqual(self.preview()['input_digest'],preview['input_digest'])
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);before=self.snapshot()
  self.assertTrue(self.raw('adjustment_execution_preview',dict(assessment_job_id=self.h.key))['isError']);self.assertEqual(self.snapshot(),before)
 def test_manual_lock_after_preview_prevents_wire_apply(self):
  from seraph_platform.knowledge_locks import KnowledgeLocks
  preview=self.preview();f=self.f;KnowledgeLocks(f.store).set(f.admin,f.scope,target_kind='entity',target_id=self.h.entities[0],locked=True,expected_revision=0,reason='Preserve manual entity',operation_id='wire-execution-lock');before=self.snapshot()
  self.assertTrue(self.raw('adjustment_execution_apply',self.args(preview))['isError']);self.assertEqual(self.snapshot(),before);current=self.preview();self.assertEqual(current['items'][0]['reason'],'MANUAL_LOCK');self.assertFalse(self.rpc('adjustment_execution_apply',self.args(current))['knowledge_changed'])
 def test_catalog_and_closed_execution_shapes(self):
  credential=self.service.authenticate('Bearer '+self.token);catalog={t['name']:t for t in self.service.native_descriptors(credential,scope_id=self.f.scope)}
  self.assertTrue(catalog['adjustment_execution_preview']['annotations']['readOnlyHint']);self.assertFalse(catalog['adjustment_execution_apply']['annotations']['readOnlyHint']);self.assertEqual(catalog['adjustment_execution_apply']['inputSchema']['properties']['expected_digest']['pattern'],'^[0-9a-f]{64}$')
  capability=self.rpc('memory_capabilities')
  for group in ('L2','L3'):self.assertIn('adjustment_execution_apply',{t['name'] for t in capability['groups'][group]})
  value=self.preview()
  for mutate in (lambda v:v.update(automatic_write_authorized=True),lambda v:v['items'][0].update(action='applied',revision=3),lambda v:v['items'][0].update(reason='invented'),lambda v:v['items'][0].update(confidence=None),lambda v:v['items'][0].update(change_index=2)):
   bad=copy.deepcopy(value);mutate(bad)
   with self.assertRaises(PlatformError):validate('adjustment_execution_preview',bad,arguments=dict(scope_id=self.f.scope,assessment_job_id=self.h.key))
  result=self.rpc('adjustment_execution_apply',self.args(value))
  for mutate in (lambda v:v.update(knowledge_changed=False),lambda v:v.update(model_called=True),lambda v:v['items'][0].update(revision=99),lambda v:v['items'][0].update(reason='MANUAL_LOCK')):
   bad=copy.deepcopy(result);mutate(bad)
   with self.assertRaises(PlatformError):validate('adjustment_execution_apply',bad,arguments=dict(scope_id=self.f.scope,**self.args(value)))

 def test_legacy_description_execution_receipt_remains_readable_on_exact_retry(self):
  # Represent an older producer through native commands, without rewriting rows
  # or disabling immutable triggers; current preview proves the fixture inputs.
  from seraph_platform.core import digest
  preview=self.preview();f=self.f;args=self.args(preview);target=preview['items'][0]['target'];operation=args['operation_id']
  def old_effect():
   outcome=f.store.revise_entity(f.agent,f.scope,target['id'],name='Host 0',description='This host runs a service.',expected_revision=target['revision'],reason='Native reviewed equivalent-description adjustment',operation_id='adjustment-native-revision:'+digest(dict(operation_id=operation,target=target)))
   item=dict(preview['items'][0],action='applied',revision=outcome['revision']);item.pop('description_change',None)
   return dict(schema='seraph.adjustment-execution-result/1',scope_id=f.scope,assessment_job_id=self.h.key,input_digest=preview['input_digest'],items=[item],knowledge_changed=True,model_called=False)
  result=f.store._command(f.agent,f.scope,'write',operation,'adjustment.execute',dict(assessment_job_id=self.h.key,expected_digest=preview['input_digest']),old_effect);before=self.snapshot()
  self.assertEqual(self.rpc('adjustment_execution_apply',args),result);self.assertEqual(self.snapshot(),before)
