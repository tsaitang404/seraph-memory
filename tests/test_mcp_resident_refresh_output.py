"""Derived local scheduler receipts are validated before the enclosing commit."""
import unittest
import test_mcp_resident_enqueue_output as fixtures
import test_mcp_knowledge_output as rpc_fixture
import test_mcp_record_output as wire
from seraph_platform.models import ModelConfiguration
from seraph_platform.tool_outputs import metadata,validate
from seraph_platform import PlatformError
from test_model_transport import configuration


class ResidentRefreshOutputTests(unittest.TestCase):
 def setUp(self):
  self.p=fixtures.ResidentEnqueueOutputTests();self.p.setUp();self.addCleanup(self.p.doCleanups);self.f=self.p.f
 def rpc(self,version='2025-11-25'):
  helper=rpc_fixture.KnowledgeOutputTests();helper.f=self.p
  return helper.rpc('resident_summary_refresh',version=version)
 def raw(self):
  helper=wire.RecordOutputTests();helper.f=self.p
  return helper.raw('resident_summary_refresh',{})
 def change(self):
  ModelConfiguration(self.f.store).configure(self.f.admin,self.f.scope,values=configuration(),expected_revision=1,reason='Synthetic refresh model',operation_id='refresh-output-model')
 def snapshot(self):return list(self.f.store.db.iterdump())
 def prepare(self):self.p.rpc(self.p.args());self.change()
 def test_no_recipe_is_idle_and_readonly_but_requires_scheduling_permissions(self):
  before=self.snapshot();self.assertEqual(self.rpc(),dict(state='idle',reason='NO_PREVIOUS_RECIPE',model_called=False));self.assertEqual(self.snapshot(),before)
  self.assertFalse(metadata('resident_summary_refresh')['annotations']['readOnlyHint'])
 def test_queued_completed_and_failed_same_inputs_reuse_request_without_model_call(self):
  receipt=self.p.rpc(self.p.args());expected=dict(state='unchanged',job_id=receipt['job_id'],generation=1,model_called=False)
  before=self.snapshot();self.assertEqual(self.rpc(),expected);self.assertEqual(self.snapshot(),before)
  self.assertEqual(self.p.h.process()['state'],'succeeded');before=self.snapshot()
  self.assertEqual(self.rpc(version='2025-03-26'),expected);self.assertEqual(self.snapshot(),before);self.assertEqual(self.p.h.model.calls,1)
 def test_failed_same_inputs_do_not_create_a_new_attempt(self):
  receipt=self.p.rpc(self.p.args());self.p.h.model.mode='bad-json';self.assertEqual(self.p.h.process()['state'],'failed')
  before=self.snapshot();result=self.rpc();self.assertEqual(result['state'],'unchanged');self.assertEqual(result['job_id'],receipt['job_id']);self.assertEqual(self.snapshot(),before)
 def test_changed_model_schedules_one_derived_request_with_exact_recipe(self):
  self.prepare();old=self.f.store.db.execute('SELECT * FROM resident_summary_requests').fetchone();result=self.rpc()
  self.assertEqual(result['state'],'scheduled');self.assertEqual(result['request']['generation'],2);self.assertFalse(result['model_called']);self.assertFalse(result['host_files_changed'])
  current=self.f.store.db.execute('SELECT * FROM resident_summary_requests WHERE generation=2').fetchone()
  self.assertEqual(current['model_revision'],2)
  for key in ('skill_json','target_chars','mode'):self.assertEqual(old[key],current[key])
  before=self.snapshot();self.assertEqual(self.rpc()['state'],'unchanged');self.assertEqual(self.snapshot(),before);self.assertEqual(self.p.h.model.calls,0)
 def rollback(self,corrupt):
  original,description=self.p.service.tools['resident_summary_refresh']
  self.p.service.tools['resident_summary_refresh']=(lambda *a,**kw:corrupt(original(*a,**kw)),description);before=self.snapshot()
  try:
   result=self.raw();self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertNotIn('structuredContent',result);self.assertEqual(self.snapshot(),before)
  finally:self.p.service.tools['resident_summary_refresh']=(original,description)
 def test_new_job_and_nested_operation_roll_back_when_output_hides_scheduling(self):
  self.prepare();self.rollback(lambda value:dict(state='idle',reason='NO_PREVIOUS_RECIPE',model_called=False))
  self.assertEqual(self.rpc()['request']['generation'],2)
 def test_typed_wrong_nested_request_is_not_a_valid_derived_receipt(self):
  self.prepare();self.rollback(lambda value:dict(value,request=dict(value['request'],job_id='invented-task')))
  self.assertEqual(self.rpc()['request']['generation'],2)
 def test_wrong_unchanged_identity_never_succeeds(self):
  self.p.rpc(self.p.args());self.rollback(lambda value:dict(value,job_id='invented-task'))
  self.assertEqual(self.rpc()['state'],'unchanged')
 def test_stale_source_blocks_without_repairing_selection_or_writing(self):
  self.p.rpc(self.p.args());self.f.store.record_source(self.f.admin,self.f.scope,system='test',external_id='1',content='Changed source',expected_revision=1,operation_id='refresh-output-source')
  before=self.snapshot();self.assertEqual(self.rpc(),dict(state='blocked',reason='RESIDENT_PIN_UNAVAILABLE',model_called=False));self.assertEqual(self.snapshot(),before)
 def test_permissions_and_internal_automatic_states_are_not_public_refresh_results(self):
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','write']);before=self.snapshot();self.assertTrue(self.raw()['isError']);self.assertEqual(self.snapshot(),before)
  for value in (dict(state='disabled',policy_revision=0,model_called=False),dict(state='deferred',reason='MINIMUM_INTERVAL',policy_revision=1,retry_after_seconds=5,model_called=False)):
   with self.assertRaises(PlatformError):validate('resident_summary_refresh',value)
