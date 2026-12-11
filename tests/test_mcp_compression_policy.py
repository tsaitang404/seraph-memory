"""Budget configuration is available to Agents without executing model work."""
import copy,unittest
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError
from seraph_platform.compression_policy import DEFAULTS
from seraph_platform.tool_outputs import metadata,validate


class CompressionPolicyMCPTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.key=self.h.rpc('memory_cache_create',dict(name='memory/BUDGET.md',content='Synthetic working memory',auto_compress=False,operation_id='budget-mcp-cache'))['cache_id']
 def rpc(self,name,args=None,**kw):return self.h.rpc(name,{'cache_id':self.key,**(args or {})},**kw)
 def args(self,**kw):
  args=dict(cache_id=self.key,values=dict(DEFAULTS),expected_revision=0,reason='Synthetic Agent budget',operation_id='budget-mcp-policy');args.update(kw);return args
 def snapshot(self):return list(self.f.store.db.iterdump())
 def raw(self,args):return wire.RecordOutputTests.raw(self,'cache_compression_policy_configure',args)
 def test_defaults_modern_and_legacy_are_readonly_without_cache_text(self):
  before=self.snapshot()
  for version in ('2025-11-25','2025-03-26'):
   value=self.rpc('cache_compression_policy_get',version=version);self.assertEqual(value['revision'],0);self.assertEqual(value['values'],dict(DEFAULTS));self.assertTrue(value['read_only']);self.assertNotIn('content',value)
  self.assertEqual(self.snapshot(),before)
 def test_save_without_work_or_accept_is_metadata_only_and_retry_is_historical(self):
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write'])
  first=self.rpc('cache_compression_policy_configure',self.args());self.assertEqual(first['revision'],1);self.assertTrue(first['policy_recorded']);self.assertFalse(first['cache_content_changed']);self.assertFalse(first['model_called'])
  noop=self.rpc('cache_compression_policy_configure',self.args(expected_revision=1,operation_id='budget-mcp-noop'));self.assertEqual(noop,first)
  changed=self.rpc('cache_compression_policy_configure',self.args(values=dict(DEFAULTS,target_ratio=.25),expected_revision=1,operation_id='budget-mcp-new'));self.assertEqual(changed['revision'],2)
  before=self.snapshot();self.assertEqual(self.rpc('cache_compression_policy_configure',self.args(),version='2025-03-26'),first);self.assertEqual(self.snapshot(),before)
  self.assertEqual(self.rpc('cache_compression_policy_get')['revision'],2);self.assertEqual(self.rpc('cache_compression_policy_get',dict(policy_revision=1))['values'],dict(DEFAULTS))
  self.assertEqual(self.h.rpc('memory_cache_get',dict(cache_id=self.key))['revision'],1);self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
 def test_catalog_and_input_contract_follow_live_read_write_grants(self):
  credential=self.f.service.authenticate('Bearer '+self.f.token)
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read'])
  rows={row['name']:row for row in self.f.service.native_descriptors(credential,scope_id=self.f.scope)}
  self.assertIn('cache_compression_policy_get',rows);self.assertNotIn('cache_compression_policy_configure',rows)
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write'])
  rows={row['name']:row for row in self.f.service.native_descriptors(credential,scope_id=self.f.scope)};descriptor=rows['cache_compression_policy_configure']
  self.assertEqual(descriptor['inputSchema']['properties']['expected_revision']['minimum'],0)
  values=descriptor['inputSchema']['properties']['values'];self.assertFalse(values['additionalProperties']);self.assertEqual(set(values['required']),set(DEFAULTS));self.assertEqual(values['properties']['cooldown_seconds']['maximum'],86400)
  self.assertTrue(metadata('cache_compression_policy_get')['annotations']['readOnlyHint']);self.assertFalse(descriptor['annotations']['readOnlyHint'])
 def test_invalid_values_or_readonly_grant_cannot_write(self):
  for args in (self.args(values=dict(DEFAULTS,cooldown_seconds=True)),self.args(values=dict(DEFAULTS,unexpected=True))):
   before=self.snapshot();result=self.raw(args);self.assertTrue(result['isError']);self.assertEqual(self.snapshot(),before)
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read']);before=self.snapshot();result=self.raw(self.args())
  self.assertTrue(result['isError']);self.assertEqual(self.snapshot(),before)
 def rollback(self,corrupt):
  original,description=self.f.service.tools['cache_compression_policy_configure'];self.f.service.tools['cache_compression_policy_configure']=(lambda *a,**kw:corrupt(original(*a,**kw)),description)
  before=self.snapshot()
  try:
   result=self.raw(self.args());self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertNotIn('structuredContent',result);self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools['cache_compression_policy_configure']=(original,description)
  self.assertEqual(self.rpc('cache_compression_policy_configure',self.args())['revision'],1)
 def test_wrong_output_flags_roll_back_configuration_and_native_receipts(self):
  self.rollback(lambda value:dict(value,model_called=True))
 def test_typed_wrong_cache_identity_is_rejected_before_commit(self):
  self.rollback(lambda value:dict(value,cache_id='unrelated-cache'))
 def test_default_historical_and_write_relations_are_checked(self):
  value=self.rpc('cache_compression_policy_get')
  for changes in (dict(reason='invented'),dict(values=dict(DEFAULTS,cooldown_seconds=0)),dict(revision=True)):
   bad=copy.deepcopy(value);bad.update(changes)
   with self.assertRaises(PlatformError):validate('cache_compression_policy_get',bad)
  with self.assertRaises(PlatformError):validate('cache_compression_policy_get',value,arguments=dict(cache_id=self.key,policy_revision=1))
 def test_plausible_new_revision_on_noop_is_rejected_by_persisted_receipt(self):
  self.rpc('cache_compression_policy_configure',self.args());args=self.args(expected_revision=1,operation_id='budget-mcp-noop-receipt')
  original,description=self.f.service.tools['cache_compression_policy_configure']
  self.f.service.tools['cache_compression_policy_configure']=(lambda *a,**kw:dict(original(*a,**kw),revision=2),description);before=self.snapshot()
  try:
   result=self.raw(args);self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools['cache_compression_policy_configure']=(original,description)
  self.assertEqual(self.rpc('cache_compression_policy_configure',args)['revision'],1)
