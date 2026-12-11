"""L1 originals/archives/compression lineage remain original across correction."""
import json,unittest
from unittest.mock import patch
from seraph_platform import PlatformError,JobQueue
from seraph_platform.cache import MemoryCache
from seraph_platform.processing import CacheProcessing
from seraph_platform.models import ModelConfiguration,ModelTransport
from seraph_platform.working_memory_retention import WORKING_TABLES,working_reference_contract
from test_model_transport import configuration
import test_entity_merge_core as fixtures

class WorkingRetentionTests(unittest.TestCase):
 def setUp(self):
  h=self.h=fixtures.CoreMergeTests();h.setUp();self.addCleanup(h.doCleanups)
  f=self.f=h.f;self.cache=MemoryCache(f.store)
  self.original='Synthetic original host '+h.ids[0]+' observation. '+('Transient original detail. '*8)
  self.key=self.cache.create(f.admin,f.scope,name='memory/WORKING.md',content=self.original,auto_compress=False,operation_id='working-cache')['cache_id']
  h.plan=h.preview()
 def snapshot(self):return {table:[tuple(r) for r in self.f.store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in sorted(WORKING_TABLES)}
 def undo(self):return self.h.api._compensate_local(self.f.admin,self.f.scope,original_operation_id='core-merge',reason='Synthetic preserve working memory',operation_id='working-undo')
 def summarize(self):
  f=self.f;ModelConfiguration(f.store).configure(f.admin,f.scope,values=configuration(),expected_revision=0,reason='Synthetic metadata only',operation_id='working-model')
  return CacheProcessing(f.store).manual_summary(f.admin,f.scope,cache_id=self.key,content='Synthetic retained summary.',expected_revision=1,expected_processing_revision=1,expected_model_revision=1,reason='Synthetic manual summary',operation_id='working-summary')
 def test_original_cache_and_archives_unchanged_by_merge_and_compensation(self):
  f=self.f;before=self.snapshot()
  with patch.object(MemoryCache,'get',side_effect=AssertionError('Correction must not read current cache')),patch.object(ModelTransport,'language',side_effect=AssertionError('No model calls')):
   gate=self.h.preview()['scope_reference_contract'];self.assertTrue(gate['supported']);self.assertFalse(gate['working_reference_contract']['cache_content_read'])
   self.h.apply();self.undo()
  self.assertEqual(self.snapshot(),before);self.assertEqual(self.cache.get(f.admin,f.scope,self.key)['content'],self.original)
 def test_later_cache_edit_is_not_rolled_back_by_compensation(self):
  f=self.f;self.h.apply()
  self.cache.write(f.admin,f.scope,self.key,content='Synthetic later working memory.',expected_revision=1,reason='Synthetic new work',operation_id='working-later-edit')
  after=self.snapshot();self.undo();self.assertEqual(self.snapshot(),after)
  self.assertEqual(self.cache.get(f.admin,f.scope,self.key)['revision'],2)
 def test_manual_summary_keeps_lineage_and_pending_extraction_blocks_until_cancelled(self):
  f=self.f
  with patch.object(ModelTransport,'language',side_effect=AssertionError('No model calls')):result=self.summarize()
  gate=self.h.preview()['scope_reference_contract'];self.assertFalse(gate['supported']);self.assertIn('RECOVERABLE_TASKS_REQUIRE_REVIEW',gate['reason_codes'])
  with self.assertRaises(PlatformError):self.h.apply()
  JobQueue(f.store).cancel(f.admin,f.scope,result['extraction_job_id'])
  self.assertFalse(self.h.preview()['scope_reference_contract']['supported'])
  JobQueue(f.store).cancel(f.admin,f.scope,result['job_id'])
  self.h.plan=self.h.preview();self.assertTrue(self.h.plan['scope_reference_contract']['supported']);before=self.snapshot()
  self.h.apply();self.undo();self.assertEqual(self.snapshot(),before)
  head=self.cache.get(f.admin,f.scope,self.key);self.assertEqual(head['content_origin'],'agent_cache');self.assertEqual(head['content'],self.original)
  self.assertEqual(f.store.db.execute('SELECT count(*) FROM cache_compressions WHERE cache_id=?',(self.key,)).fetchone()[0],0)
 def test_applied_manual_summary_keeps_lineage_across_merge_and_compensation(self):
  f=self.f;result=self.summarize()
  from seraph_platform.extraction import Extraction
  from test_extraction import FixtureLanguage
  self.assertEqual(Extraction(f.store,transport=FixtureLanguage()).run_one(f.admin,f.scope)['state'],'succeeded')
  self.assertEqual(self.cache.run_one(f.admin,f.scope)['state'],'succeeded')
  self.h.plan=self.h.preview();self.assertTrue(self.h.plan['scope_reference_contract']['supported']);before=self.snapshot()
  self.h.apply();self.undo();self.assertEqual(self.snapshot(),before)
  head=self.cache.get(f.admin,f.scope,self.key);self.assertEqual(head['content_origin'],'manual_summary')
  archive=f.store.db.execute('SELECT archived_source_id FROM cache_compressions WHERE cache_id=?',(self.key,)).fetchone()[0]
  self.assertEqual(f.store.get_source(f.admin,f.scope,archive,1)['content'],self.original)
 def test_archived_l1_evidence_keeps_original_source_identity_after_merge(self):
  f=self.f;archive=f.store.db.execute('SELECT archived_source_id FROM l1_archives WHERE scope_id=?',(f.scope,)).fetchone()[0]
  claim=f.store.get_assertion(f.admin,f.scope,self.h.claim['assertion_id'])
  f.store.create_assertion(f.admin,f.scope,body=claim['body'],source_id=archive,source_revision=1,operation_id='working-original-evidence')
  self.h.plan=self.h.preview();self.h.apply()
  current=f.store.get_assertion(f.admin,f.scope,self.h.claim['assertion_id'])
  self.assertTrue(any(x['source_id']==archive and x['source_revision']==1 for x in current['evidence']))
  self.assertEqual(f.store.get_source(f.admin,f.scope,archive,1)['content'],self.original)
 def test_later_model_configuration_is_preserved_without_enabling_calls(self):
  f=self.f;models=ModelConfiguration(f.store)
  models.configure(f.admin,f.scope,values=configuration(),expected_revision=0,reason='Synthetic model metadata',operation_id='working-model-before')
  self.h.plan=self.h.preview();self.h.apply()
  changed=configuration();changed['language']['max_output']=200
  models.configure(f.admin,f.scope,values=changed,expected_revision=1,reason='Synthetic later metadata',operation_id='working-model-after')
  after=self.snapshot()
  with patch.object(ModelTransport,'language',side_effect=AssertionError('No model calls')):self.undo()
  self.assertEqual(self.snapshot(),after);self.assertEqual(models.get(f.admin,f.scope)['revision'],2)
 def test_unknown_cache_columns_are_not_implicitly_retained(self):
  f=self.f;f.store.db.execute('ALTER TABLE cache_revisions ADD COLUMN unreviewed_entity_id TEXT')
  gate=self.h.preview()['scope_reference_contract'];self.assertFalse(gate['supported']);self.assertIn('WORKING_REFERENCE_REVIEW_REQUIRED',gate['reason_codes'])
  with self.assertRaises(PlatformError) as error:self.h.apply()
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED')
 def test_contract_is_schema_only_and_does_not_enable_public_execution(self):
  with self.assertRaises(PlatformError):working_reference_contract(self.f.store)
  value=self.h.preview();self.assertFalse(value['execution_available']);self.assertNotIn(self.original,json.dumps(value))
  self.assertNotIn(self.key,json.dumps(value['scope_reference_contract']))
