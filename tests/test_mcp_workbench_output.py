"""Workbench packets keep L1 text, fixed recipe identity and original-source task state."""
import copy,unittest
from unittest.mock import patch
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError
from seraph_platform.models import ModelConfiguration
from seraph_platform.skills import SkillRegistry
from seraph_platform.tool_outputs import validate,metadata
from test_model_transport import configuration

class WorkbenchOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write','work'])
  self.content='完整原文🙂\n  保留空格\n'+('Transient detail. '*8)
  self.key=self.h.rpc('memory_cache_create',dict(name='memory/WORKBENCH.md',content=self.content,auto_compress=False,operation_id='workbench-create'))['cache_id']
 def rpc(self,name,args=None,**kw):return self.h.rpc(name,dict(cache_id=self.key,**(args or {})),**kw)
 def invalid(self,name,value,args=None):
  with self.assertRaises(PlatformError) as error:validate(name,value,arguments=args)
  self.assertEqual(error.exception.code,'OUTPUT_CONTRACT_INVALID')
 def test_full_workbench_is_readonly_and_both_protocol_forms_keep_exact_content(self):
  before=self.f.store.db.total_changes
  for version in ('2025-11-25','2025-03-26'):
   value=self.rpc('cache_workbench_get',version=version)
   self.assertEqual(value['cache']['content'],self.content);self.assertEqual(value['bindings']['revision'],1)
   self.assertTrue(value['bindings']['fixed']);self.assertFalse(value['model_configured']);self.assertEqual(value['jobs'],[])
  self.assertEqual(self.f.store.db.total_changes,before)
  for name in ('cache_workbench_get','cache_workbench_history','cache_processing_get'):
   self.assertTrue(metadata(name)['annotations']['readOnlyHint'])
 def test_absent_binding_is_effective_defaults_without_persisting(self):
  # Native caches created before processing bindings existed have no recipe source.
  with patch('seraph_platform.processing.CacheProcessing.ensure',return_value=None):
   self.key=self.h.rpc('memory_cache_create',dict(name='memory/LEGACY.md',content='Legacy original',auto_compress=False,operation_id='workbench-legacy'))['cache_id']
  before=self.f.store.db.total_changes
  value=self.rpc('cache_processing_get');self.assertEqual(value['revision'],0);self.assertFalse(value['fixed'])
  self.assertEqual(value['skills']['extract']['revision'],0);self.assertEqual(self.f.store.db.total_changes,before)
 def test_published_new_release_does_not_rewrite_existing_fixed_recipe(self):
  skills=SkillRegistry(self.f.store)
  skills.save_draft(self.f.owner,self.f.scope,'memory.extract',purpose='extract',instructions='New extraction guidance',expected_revision=0,reason='Synthetic',operation_id='workbench-draft')
  skills.publish(self.f.owner,self.f.scope,'memory.extract',expected_revision=1,release_version='1.0.0',reason='Synthetic',operation_id='workbench-publish')
  old=self.rpc('cache_processing_get');self.assertEqual(old['skills']['extract']['revision'],0)
  doc={p:{'skill_id':r['skill_id'],'revision':r['revision']} for p,r in old['skills'].items()};doc['extract']['revision']=2
  self.f.service.processing.bindings_set(self.f.owner,self.f.scope,cache_id=self.key,document=doc,expected_revision=1,reason='Explicit',operation_id='workbench-rebind')
  new=self.rpc('cache_processing_get');self.assertEqual(new['skills']['extract']['revision'],2)
  self.assertEqual(new['skills']['extract']['manifest']['instructions'],'New extraction guidance')
 def test_history_pagination_is_descending_and_reading_old_content_does_not_change_head(self):
  for rev in (1,2):self.h.rpc('memory_cache_write',dict(cache_id=self.key,content=self.content+str(rev),expected_revision=rev,reason='Synthetic',operation_id='workbench-edit-'+str(rev)))
  before=self.f.store.db.total_changes
  first=self.rpc('cache_workbench_history',dict(limit=2));self.assertEqual([r['revision'] for r in first['items']],[3,2]);self.assertEqual(first['next_before'],2)
  last=self.rpc('cache_workbench_history',dict(limit=2,before_revision=2));self.assertEqual([r['revision'] for r in last['items']],[1]);self.assertIsNone(last['next_before'])
  self.assertEqual(self.h.rpc('memory_cache_get',dict(cache_id=self.key,cache_revision=1))['content'],self.content)
  self.assertEqual(self.rpc('cache_workbench_get')['cache']['revision'],3);self.assertEqual(self.f.store.db.total_changes,before)
 def test_original_extraction_task_is_separate_and_read_never_calls_model(self):
  ModelConfiguration(self.f.store).configure(self.f.owner,self.f.scope,values=configuration(),expected_revision=0,reason='Synthetic',operation_id='workbench-model')
  result=self.rpc('cache_workbench_process',dict(action='extract',expected_revision=1,expected_processing_revision=1,expected_model_revision=1,operation_id='workbench-extract'))
  before=self.f.store.db.total_changes
  with patch('seraph_platform.models.ModelTransport.language',side_effect=AssertionError('Read must not generate')):
   value=self.rpc('cache_workbench_get')
  self.assertEqual(value['jobs'][0]['id'],result['job_id']);self.assertEqual(value['jobs'][0]['kind'],'knowledge.extract')
  self.assertIsNone(value['jobs'][0]['cache_revision']);self.assertIsNone(value['jobs'][0]['summary'])
  self.assertTrue(value['model_configured']);self.assertEqual(self.f.store.db.total_changes,before)
 def test_corrupt_binding_hash_purpose_and_fixed_status_are_rejected(self):
  value=self.rpc('cache_processing_get')
  bad=copy.deepcopy(value);bad['skills']['extract']['content_digest']='0'*64;self.invalid('cache_processing_get',bad)
  bad=copy.deepcopy(value);bad['skills']['extract']=bad['skills']['compress'];self.invalid('cache_processing_get',bad)
  bad=copy.deepcopy(value);bad['fixed']=False;self.invalid('cache_processing_get',bad)
  self.invalid('cache_processing_get',value,dict(cache_id='different'))
 def test_invalid_nested_cache_jobs_and_history_fail_closed(self):
  value=self.rpc('cache_workbench_get');bad=copy.deepcopy(value);bad['cache']['characters']+=1;self.invalid('cache_workbench_get',bad)
  history=self.rpc('cache_workbench_history');bad=copy.deepcopy(history);bad['items']*=2;self.invalid('cache_workbench_history',bad)
  bad=copy.deepcopy(history);bad['next_before']=99;self.invalid('cache_workbench_history',bad)
  original,description=self.f.service.tools['cache_workbench_get']
  def broken(*a,**kw):
   packet=original(*a,**kw);packet['bindings']['cache_id']='wrong';return packet
  self.f.service.tools['cache_workbench_get']=(broken,description)
  try:
   result=wire.RecordOutputTests.raw(self,'cache_workbench_get',dict(cache_id=self.key));self.assertTrue(result['isError'])
   self.assertNotIn('structuredContent',result);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
  finally:self.f.service.tools['cache_workbench_get']=(original,description)
 def test_missing_read_scope_and_stale_history_parameters_preserve_database(self):
  before=self.f.store.db.total_changes
  with patch.object(self.f,'scope',self.f.private):
   result=wire.RecordOutputTests.raw(self,'cache_workbench_get',dict(cache_id=self.key))
  self.assertTrue(result['isError'])
  self.assertEqual(self.f.store.db.total_changes,before)
  value=self.rpc('cache_workbench_history')
  self.invalid('cache_workbench_history',value,dict(before_revision=1,limit=25))
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,[])
  before=self.f.store.db.total_changes
  self.assertTrue(wire.RecordOutputTests.raw(self,'cache_processing_get',dict(cache_id=self.key))['isError'])
  self.assertEqual(self.f.store.db.total_changes,before)
 def test_successful_job_keeps_typed_json_but_pending_job_cannot_claim_a_summary(self):
  queue=self.f.service.processing.queue
  with self.f.store.transaction():
   job=queue._enqueue(self.f.scope,kind='synthetic.workbench',dedupe_key='typed-workbench-result',payload={'cache_id':self.key},input_versions=[])
  lease=queue.claim(self.f.agent,self.f.scope,kinds=['synthetic.workbench'],job_id=job['id'])
  result={'$ref':'https://untrusted.invalid/data-only','nested':[None,False,{'值':3.25}]}
  queue.complete(self.f.agent,self.f.scope,job['id'],lease['fencing_token'],result=result)
  value=self.rpc('cache_workbench_get');self.assertEqual(value['jobs'][0]['summary'],result)
  bad=copy.deepcopy(value);bad['jobs'][0]['state']='queued';self.invalid('cache_workbench_get',bad)
  bad=copy.deepcopy(value);bad['jobs']*=2;self.invalid('cache_workbench_get',bad)
  bad=copy.deepcopy(value);bad['model_configured']=True;self.invalid('cache_workbench_get',bad)
