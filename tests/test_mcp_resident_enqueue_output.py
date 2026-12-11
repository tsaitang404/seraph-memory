"""Queued summary receipts are atomic and historical, not model completion."""
import hashlib,secrets,threading,unittest
import test_resident_summary as fixtures
import test_mcp_knowledge_output as rpc_fixture
import test_mcp_record_output as wire
from seraph_platform.service import Credential,ToolService,local_server
from seraph_platform.models import ModelConfiguration
from seraph_platform.tool_outputs import validate,metadata
from seraph_platform import PlatformError
from test_model_transport import configuration


class ResidentEnqueueOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ResidentTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.token=secrets.token_urlsafe(32)
  credential=Credential(hashlib.sha256(self.token.encode()).hexdigest(),self.f.agent.principal_id,frozenset({self.f.scope}),self.f.store.clock()+300,frozenset({'read','write','work'}))
  self.service=ToolService(self.f.store,[credential]);self.server=local_server(self.service)
  thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
  def cleanup():self.server.shutdown();thread.join(timeout=5);self.server.server_close()
  self.addCleanup(cleanup)
 @property
 def scope(self):return self.f.scope
 def rpc(self,args,version='2025-11-25'):
  helper=rpc_fixture.KnowledgeOutputTests();helper.f=self
  return helper.rpc('resident_summary_enqueue',args,version=version)
 def args(self,**kw):
  args=dict(expected_pin_revision=1,expected_model_revision=1,target_chars=64,operation_id='resident-enqueue-output');args.update(kw);return args
 def snapshot(self):return list(self.f.store.db.iterdump())
 def raw(self,args):
  helper=wire.RecordOutputTests();helper.f=self
  return helper.raw('resident_summary_enqueue',args)
 def test_enqueue_creates_one_private_request_and_never_calls_model_or_creates_knowledge(self):
  counts=[self.f.store.db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('sources','assertions','entities')]
  result=self.rpc(self.args());self.assertEqual(result['state'],'queued');self.assertEqual(result['generation'],1)
  self.assertFalse(result['model_called']);self.assertFalse(result['host_files_changed']);self.assertEqual(self.h.model.calls,0)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM resident_summary_requests').fetchone()[0],1)
  self.assertEqual([self.f.store.db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('sources','assertions','entities')],counts)
  self.assertEqual(self.h.api.get(self.f.admin,self.scope)['state'],'missing')
  self.assertFalse(metadata('resident_summary_enqueue')['annotations']['readOnlyHint'])
 def test_completed_job_and_changed_configuration_do_not_rewrite_old_enqueue_receipt(self):
  args=self.args();original=self.rpc(args);self.assertEqual(self.h.process()['state'],'succeeded')
  ModelConfiguration(self.f.store).configure(self.f.admin,self.scope,values=configuration(),expected_revision=1,reason='Synthetic later configuration',operation_id='resident-output-later-model')
  before=self.snapshot();self.assertEqual(self.rpc(args,version='2025-03-26'),original);self.assertEqual(self.snapshot(),before)
  self.assertEqual(original['state'],'queued');self.assertEqual(self.h.get()['state'],'ready');self.assertEqual(self.h.model.calls,1)
 def test_failed_task_retry_reuses_original_request_without_automatic_new_attempt(self):
  original=self.rpc(self.args());self.h.model.mode='bad-json';self.assertEqual(self.h.process()['state'],'failed')
  before=self.snapshot();self.assertEqual(self.rpc(self.args()),original);self.assertEqual(self.snapshot(),before)
  self.assertEqual(self.h.get()['state'],'failed')
 def test_enqueue_without_work_or_accept_does_not_authorize_worker_execution(self):
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.scope,['read','write'])
  self.assertEqual(self.rpc(self.args())['state'],'queued')
  with self.assertRaises(PlatformError):self.h.process()
  self.assertEqual(self.h.model.calls,0)
 def rollback(self,corrupt):
  name='resident_summary_enqueue';original,description=self.service.tools[name]
  self.service.tools[name]=(lambda *a,**kw:corrupt(original(*a,**kw)),description);before=self.snapshot()
  try:
   result=self.raw(self.args());self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertNotIn('structuredContent',result);self.assertEqual(self.snapshot(),before)
  finally:self.service.tools[name]=(original,description)
  value=self.rpc(self.args());self.assertEqual(value['generation'],1);return value
 def test_invalid_model_called_flag_rolls_back_job_request_evidence_and_operation(self):
  self.rollback(lambda value:dict(value,model_called=True))
 def test_typed_wrong_job_identity_is_rejected_by_persisted_native_receipt(self):
  self.rollback(lambda value:dict(value,job_id='plausible-but-not-committed'))
 def test_wrong_generation_is_rejected_by_persisted_native_receipt(self):
  self.rollback(lambda value:dict(value,generation=2))
 def test_invalid_result_state_and_boolean_generation_are_not_task_completion(self):
  value=self.rpc(self.args())
  for change in (dict(state='succeeded'),dict(generation=True),dict(content='invented summary'),dict(host_files_changed=True)):
   with self.assertRaises(PlatformError) as error:validate('resident_summary_enqueue',dict(value,**change))
   self.assertEqual(error.exception.code,'OUTPUT_CONTRACT_INVALID')
