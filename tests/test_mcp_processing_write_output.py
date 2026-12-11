"""L1 workflow receipts atomically retain original extraction and derived summary lineage."""
import unittest
from unittest.mock import patch
import test_mcp_write_output as fixtures
from seraph_platform import PlatformError
from seraph_platform.models import ModelConfiguration
from seraph_platform.tool_outputs import validate
from test_model_transport import configuration

class ProcessingWriteOutputTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.WriteOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
        self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write','work'])
        self.original='Keep this decision. '+('Transient detail. '*8)
        self.key=self.rpc('memory_cache_create',dict(name='memory/PROCESSING.md',content=self.original,capacity_chars=64,
            auto_compress=False,operation_id='processing-output-create'))['cache_id']
    def rpc(self,name,args,**kw):return self.h.h.rpc(name,args,**kw)
    def model(self):ModelConfiguration(self.f.store).configure(self.f.owner,self.f.scope,values=configuration(),expected_revision=0,
        reason='Synthetic configuration',operation_id='processing-output-model')
    def process_args(self,**kw):
        value=dict(cache_id=self.key,action='extract',expected_revision=1,expected_processing_revision=1,expected_model_revision=1,
            operation_id='processing-output-extract');value.update(kw);return value
    def manual_args(self,**kw):
        value=dict(cache_id=self.key,content='Keep decision.',expected_revision=1,expected_processing_revision=1,
            expected_model_revision=1,reason='Synthetic human summary',operation_id='processing-output-manual');value.update(kw);return value
    def test_workbench_content_and_policy_edit_is_one_versioned_result(self):
        args=dict(cache_id=self.key,content='Edited 原文',capacity_chars=128,auto_compress=False,compress_at=.9,
            compression_mode='extractive',expected_revision=1,reason='Synthetic',operation_id='processing-output-edit')
        value=self.rpc('cache_workbench_edit',args);self.assertEqual(value['revision'],2)
        current=self.rpc('memory_cache_get',dict(cache_id=self.key));self.assertEqual(current['content'],'Edited 原文')
        self.assertEqual(current['capacity_chars'],128)
        before=self.h.snapshot();self.assertEqual(self.rpc('cache_workbench_edit',args,version='2025-03-26'),value)
        self.assertEqual(self.h.snapshot(),before)
    def test_extraction_request_queues_original_archive_without_generating_knowledge(self):
        self.model();before=self.f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0]
        with patch.object(self.f.service.processing.extraction.transport,'language',side_effect=AssertionError('No extraction on queue')) as language:
            value=self.rpc('cache_workbench_process',self.process_args());language.assert_not_called()
        self.assertEqual(value['state'],'queued');job=self.f.service.processing.queue.get(self.f.agent,self.f.scope,value['job_id'])
        self.assertEqual(job['kind'],'knowledge.extract');source=self.f.store.get_source(self.f.owner,self.f.scope,job['payload']['source_id'],1)
        self.assertEqual(source['content'],self.original);self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],before)
        self.assertEqual(self.rpc('memory_cache_get',dict(cache_id=self.key))['revision'],1)
    def test_unconfigured_request_is_persisted_blocked_receipt_and_not_live_status(self):
        args=self.process_args(expected_model_revision=0);first=self.rpc('cache_workbench_process',args)
        self.assertEqual(first,dict(state='blocked',reason='MODEL_UNCONFIGURED'))
        self.model();before=self.h.snapshot();self.assertEqual(self.rpc('cache_workbench_process',args),first)
        self.assertEqual(self.h.snapshot(),before)
    def test_manual_summary_commits_shorter_l1_and_original_extraction_separately(self):
        self.model();result=self.rpc('cache_manual_summary',self.manual_args());self.assertEqual(result['state'],'queued')
        self.assertEqual(result['cache_revision'],2)
        self.assertEqual(self.rpc('memory_cache_get',dict(cache_id=self.key))['revision'],1)
        from test_extraction import FixtureLanguage
        self.f.service.extraction.transport=FixtureLanguage()
        self.assertEqual(self.f.service.extraction.run_one(self.f.agent,self.f.scope)['state'],'succeeded')
        self.assertEqual(self.f.service.caches.run_one(self.f.agent,self.f.scope)['state'],'succeeded')
        current=self.rpc('memory_cache_get',dict(cache_id=self.key));self.assertEqual(current['content'],'Keep decision.')
        self.assertEqual(current['content_origin'],'manual_summary')
        old=self.rpc('memory_cache_get',dict(cache_id=self.key,cache_revision=1));self.assertEqual(old['content'],self.original)
        extraction=self.f.service.processing.queue.get(self.f.agent,self.f.scope,result['extraction_job_id'])
        source=self.f.store.get_source(self.f.owner,self.f.scope,extraction['payload']['source_id'],1)
        self.assertEqual(source['content'],self.original)
        before=self.h.snapshot();self.assertEqual(self.rpc('cache_manual_summary',self.manual_args()),result);self.assertEqual(self.h.snapshot(),before)
    def test_bad_workbench_edit_rolls_back_content_policy_archives_and_receipt(self):
        self.h.rollback_and_retry('cache_workbench_edit',dict(cache_id=self.key,content='Edited body',capacity_chars=128,
            auto_compress=False,compress_at=.9,compression_mode='extractive',expected_revision=1,reason='Synthetic',operation_id='processing-output-bad-edit'),expected_revision=2)
    def test_bad_processing_result_rolls_back_queued_extraction_and_receipt(self):
        self.model();self.rollback('cache_workbench_process',self.process_args(),lambda value:dict(value,job_id='synthetic-wrong-job'))
    def test_bad_manual_result_rolls_back_jobs_completed_summary_and_ancestry(self):
        self.model();self.rollback('cache_manual_summary',self.manual_args(),lambda value:dict(value,cache_revision=3))
    def rollback(self,name,args,corrupt):
        original,description=self.f.service.tools[name]
        def broken(*pos,**kw):return corrupt(original(*pos,**kw))
        self.f.service.tools[name]=(broken,description);before=self.h.snapshot()
        try:
            result=self.h.raw(name,args);self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
            self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.h.snapshot(),before)
        finally:self.f.service.tools[name]=(original,description)
        value=self.rpc(name,args);self.assertIn('job_id',value)
    def test_missing_work_permission_and_changed_processing_versions_fail_without_writes(self):
        self.model();before=self.h.snapshot();result=self.h.raw('cache_workbench_process',self.process_args(expected_processing_revision=0))
        self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'REVISION_CONFLICT');self.assertEqual(self.h.snapshot(),before)
        self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write']);before=self.h.snapshot()
        result=self.h.raw('cache_manual_summary',self.manual_args());self.assertTrue(result['isError']);self.assertEqual(self.h.snapshot(),before)
        value=dict(state='succeeded',job_id='same',extraction_job_id='same',cache_revision=2)
        with self.assertRaises(PlatformError):validate('cache_manual_summary',value,arguments=self.manual_args())

    def test_superseded_manual_task_reports_target_without_creating_summary_revision(self):
        self.model();extraction=self.rpc('cache_workbench_process',self.process_args())
        from test_extraction import FixtureLanguage
        self.f.service.extraction.transport=FixtureLanguage();self.f.service.extraction.run_one(self.f.agent,self.f.scope)
        queue=self.f.service.processing.queue;original=queue._input_current;checks=[]
        def current(scope,kind,payload,versions):
            if kind=='memory.manual_summary':
                checks.append(1)
                running=queue.store.db.execute("SELECT 1 FROM jobs WHERE scope_id=? AND kind='memory.manual_summary' AND state='running'",(scope,)).fetchone()
                if running:return False
            return original(scope,kind,payload,versions)
        with patch.object(queue,'_input_current',side_effect=current):value=self.rpc('cache_manual_summary',self.manual_args())
        self.assertEqual(value['state'],'superseded');self.assertEqual(value['cache_revision'],2)
        self.assertEqual(value['extraction_job_id'],extraction['job_id'])
        cache=self.rpc('memory_cache_get',dict(cache_id=self.key));self.assertEqual(cache['revision'],1)
        self.assertEqual(cache['content'],self.original)
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM cache_compressions WHERE cache_id=?',(self.key,)).fetchone()[0],0)
    def test_empty_cache_force_compression_reports_not_needed_without_job(self):
        self.model();self.rpc('memory_cache_write',dict(cache_id=self.key,content='',expected_revision=1,reason='Synthetic',operation_id='processing-output-empty'))
        value=self.rpc('cache_workbench_process',self.process_args(action='compress',expected_revision=2,operation_id='processing-output-empty-compress'))
        self.assertEqual(value,dict(state='not_needed'))
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
