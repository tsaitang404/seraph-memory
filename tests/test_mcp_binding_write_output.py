"""Recipe rebinding is an atomic local receipt, not a rewrite of queued jobs."""
import copy,json,unittest
from unittest.mock import patch
import test_mcp_workbench_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError
from seraph_platform.models import ModelConfiguration
from seraph_platform.skills import SkillRegistry
from seraph_platform.tool_outputs import validate,metadata
from test_model_transport import configuration

class BindingWriteOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.WorkbenchOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.key=self.h.key
  self.original=self.h.rpc('cache_processing_get')
  self.document={p:{'skill_id':r['skill_id'],'revision':r['revision']} for p,r in self.original['skills'].items()}
 def rpc(self,args,**kw):return self.h.rpc('cache_processing_set',args,**kw)
 def args(self,**kw):return dict(document=copy.deepcopy(self.document),expected_revision=1,reason='Synthetic rebinding',operation_id='binding-output-set',**kw)
 def snapshot(self):return list(self.f.store.db.iterdump())
 def published(self):
  skills=SkillRegistry(self.f.store)
  skills.save_draft(self.f.owner,self.f.scope,'memory.extract',purpose='extract',instructions='Revised extraction guidance',expected_revision=0,reason='Synthetic',operation_id='binding-draft')
  skills.publish(self.f.owner,self.f.scope,'memory.extract',expected_revision=1,release_version='1.0.0',reason='Synthetic',operation_id='binding-publish')
  self.document['extract']['revision']=2
 def test_same_selection_preserves_revision_and_replays_without_extra_writes(self):
  args=self.args();value=self.rpc(args);self.assertEqual(value,self.original);self.assertEqual(value['revision'],1)
  before=self.snapshot();self.assertEqual(self.rpc(args,version='2025-03-26'),value);self.assertEqual(self.snapshot(),before)
  self.assertFalse(metadata('cache_processing_set')['annotations']['readOnlyHint']);self.assertTrue(metadata('cache_processing_set')['annotations']['idempotentHint'])
 def test_legacy_cache_can_fix_effective_defaults_as_first_binding(self):
  with patch('seraph_platform.processing.CacheProcessing.ensure',return_value=None):
   self.key=self.h.h.rpc('memory_cache_create',dict(name='memory/UNBOUND.md',content='Synthetic old cache',auto_compress=False,operation_id='binding-legacy-create'))['cache_id']
  args=dict(self.args(),expected_revision=0,cache_id=self.key)
  result=self.h.h.rpc('cache_processing_set',args);self.assertEqual(result['revision'],1);self.assertTrue(result['fixed'])
  before=self.snapshot();self.assertEqual(self.h.h.rpc('cache_processing_set',args),result);self.assertEqual(self.snapshot(),before)
 def test_changed_selection_advances_binding_but_keeps_existing_task_recipe(self):
  ModelConfiguration(self.f.store).configure(self.f.owner,self.f.scope,values=configuration(),expected_revision=0,reason='Synthetic',operation_id='binding-model')
  queued=self.h.rpc('cache_workbench_process',dict(action='extract',expected_revision=1,expected_processing_revision=1,expected_model_revision=1,operation_id='binding-extraction'))
  before=self.f.store.db.execute('SELECT payload_json FROM jobs WHERE id=?',(queued['job_id'],)).fetchone()[0]
  self.published();value=self.rpc(self.args());self.assertEqual(value['revision'],2);self.assertEqual(value['skills']['extract']['revision'],2)
  after=self.f.store.db.execute('SELECT payload_json FROM jobs WHERE id=?',(queued['job_id'],)).fetchone()[0]
  self.assertEqual(before,after);self.assertEqual(json.loads(after)['skill']['revision'],0)
  self.assertEqual(self.h.rpc('memory_cache_get')['revision'],1)
 def test_historical_receipt_is_not_replaced_by_current_binding(self):
  args=self.args();old=self.rpc(args);self.published()
  new=self.rpc(dict(self.args(),operation_id='binding-next'));self.assertEqual(new['revision'],2)
  before=self.snapshot();self.assertEqual(self.rpc(args),old);self.assertEqual(self.snapshot(),before)
 def test_typed_wrong_receipt_rolls_back_binding_nested_source_and_outbox(self):
  self.published();args=self.args();original,description=self.f.service.tools['cache_processing_set']
  def broken(*a,**kw):
   value=original(*a,**kw);value['revision']=1;return value
  self.f.service.tools['cache_processing_set']=(broken,description);before=self.snapshot()
  try:
   result=wire.RecordOutputTests.raw(self,'cache_processing_set',dict(cache_id=self.key,**args))
   self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertNotIn('structuredContent',result)
   self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools['cache_processing_set']=(original,description)
  self.assertEqual(self.rpc(args)['revision'],2)
 def test_wrong_selection_and_corrupt_manifest_fail_before_commit(self):
  args=dict(scope_id=self.f.scope,cache_id=self.key,**self.args())
  for mutate in ('selection','manifest','fixed'):
   value=copy.deepcopy(self.original)
   if mutate=='selection':value['skills']['extract']['skill_id']='different.extract'
   elif mutate=='manifest':value['skills']['extract']['manifest']['instructions']='Corrupt'
   else:value['fixed']=False
   with self.assertRaises(PlatformError) as error:validate('cache_processing_set',value,arguments=args)
   self.assertEqual(error.exception.code,'OUTPUT_CONTRACT_INVALID')
 def test_stale_revision_draft_and_missing_write_never_change_configuration(self):
  self.published();before=self.snapshot()
  stale=dict(self.args(),expected_revision=0)
  self.assertTrue(wire.RecordOutputTests.raw(self,'cache_processing_set',dict(cache_id=self.key,**stale))['isError']);self.assertEqual(self.snapshot(),before)
  draft=dict(self.args());draft['document']['extract']['revision']=1
  self.assertTrue(wire.RecordOutputTests.raw(self,'cache_processing_set',dict(cache_id=self.key,**draft))['isError']);self.assertEqual(self.snapshot(),before)
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read'])
  before=self.snapshot();self.assertTrue(wire.RecordOutputTests.raw(self,'cache_processing_set',dict(cache_id=self.key,**self.args()))['isError']);self.assertEqual(self.snapshot(),before)
