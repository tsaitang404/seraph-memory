"""Resident preferences remain private scheduling metadata across MCP versions."""
import copy,unittest
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.resident_policy import ResidentPolicy
from seraph_platform.tool_outputs import validate,metadata


class ResidentPolicyOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def args(self,**kw):
  args=dict(values=dict(enabled=True,min_interval_seconds=0),expected_revision=0,reason='Synthetic scheduling preference',operation_id='resident-output-policy');args.update(kw);return args
 def snapshot(self):return list(self.f.store.db.iterdump())
 def reject(self,args,code):
  before=self.snapshot();value=wire.RecordOutputTests.raw(self,'resident_policy_configure',args)
  self.assertTrue(value['isError']);self.assertEqual(value['content'][0]['text'],code);self.assertNotIn('structuredContent',value);self.assertEqual(self.snapshot(),before)
 def test_defaults_do_not_create_rows_and_are_not_worker_readiness(self):
  before=self.snapshot()
  for version in ('2025-11-25','2025-03-26'):
   value=self.h.rpc('resident_policy_get',version=version)
   self.assertEqual(value['revision'],0);self.assertEqual(value['values'],dict(enabled=False,min_interval_seconds=300))
   self.assertIsNone(value['reason']);self.assertIsNone(value['created_at']);self.assertTrue(value['read_only']);self.assertFalse(value['host_files_changed'])
  self.assertEqual(self.snapshot(),before)
  self.assertTrue(metadata('resident_policy_get')['annotations']['readOnlyHint'])
  self.assertFalse(metadata('resident_policy_configure')['annotations']['readOnlyHint'])
 def test_exact_history_and_retry_survive_reopen_without_reenabling_current_policy(self):
  args=self.args();original=self.h.rpc('resident_policy_configure',args)
  self.assertEqual(original,dict(revision=1,values=args['values'],policy_recorded=True,model_called=False,host_files_changed=False))
  self.h.rpc('resident_policy_configure',self.args(values=dict(enabled=False,min_interval_seconds=86400),expected_revision=1,operation_id='resident-output-disable'))
  before=self.snapshot();self.assertEqual(self.h.rpc('resident_policy_configure',args,version='2025-03-26'),original);self.assertEqual(self.snapshot(),before)
  old=self.h.rpc('resident_policy_get',dict(policy_revision=1));current=self.h.rpc('resident_policy_get')
  self.assertEqual(old['values'],args['values']);self.assertFalse(current['values']['enabled']);self.assertEqual(current['revision'],2)
  other=PlatformStore(self.f.store.path)
  try:self.assertEqual(ResidentPolicy(other).get(self.f.agent,self.f.scope),current)
  finally:other.close()
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],0)
 def test_read_write_without_work_or_accept_records_only_own_preferences(self):
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write'])
  self.h.rpc('resident_policy_configure',self.args())
  self.assertEqual(self.f.service.resident_policy.get(self.f.owner,self.f.scope)['revision'],0)
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read'])
  self.reject(self.args(expected_revision=1,operation_id='resident-output-forbidden'),'NOT_FOUND')
 def test_boolean_interval_and_conflicting_revision_do_not_write(self):
  self.reject(self.args(values=dict(enabled=True,min_interval_seconds=False)),'INPUT_INVALID')
  self.h.rpc('resident_policy_configure',self.args())
  self.reject(self.args(operation_id='resident-output-conflict'),'REVISION_CONFLICT')
 def rollback(self,corrupt):
  name='resident_policy_configure';original,description=self.f.service.tools[name]
  self.f.service.tools[name]=(lambda *a,**kw:corrupt(original(*a,**kw)),description)
  try:self.reject(self.args(),'OUTPUT_CONTRACT_INVALID')
  finally:self.f.service.tools[name]=(original,description)
  self.assertEqual(self.h.rpc(name,self.args())['revision'],1)
 def test_wrong_model_called_flag_rolls_back_history_head_event_and_receipt(self):
  self.rollback(lambda value:dict(value,model_called=True))
 def test_plausible_but_wrong_preferences_are_rejected_before_commit(self):
  self.rollback(lambda value:dict(value,values=dict(enabled=False,min_interval_seconds=0)))
 def test_default_metadata_scope_and_historical_version_are_checked(self):
  value=self.h.rpc('resident_policy_get')
  for changes in (dict(reason='Invented default'),dict(created_at=1),dict(values=dict(enabled=True,min_interval_seconds=300)),dict(revision=True)):
   bad=copy.deepcopy(value);bad.update(changes)
   with self.assertRaises(PlatformError) as error:validate('resident_policy_get',bad)
   self.assertEqual(error.exception.code,'OUTPUT_CONTRACT_INVALID')
  for args in (dict(scope_id='wrong'),dict(scope_id=self.f.scope,policy_revision=1)):
   with self.assertRaises(PlatformError):validate('resident_policy_get',value,arguments=args)
