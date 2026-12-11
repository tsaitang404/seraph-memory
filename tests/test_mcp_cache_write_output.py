"""L1 writes atomically retain archives, processing recipes and queue decisions."""
import unittest
from unittest.mock import patch
import test_mcp_write_output as fixtures
from seraph_platform import PlatformError
from seraph_platform.models import ModelConfiguration
from seraph_platform.tool_outputs import validate
from test_model_transport import configuration

class CacheWriteOutputTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.WriteOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
    def rpc(self,name,args,**kw):return self.h.h.rpc(name,args,**kw)
    def args(self,**kw):
        values=dict(name='memory/WORKING.md',content='原始 L1 内容',capacity_chars=64,auto_compress=False,operation_id='cache-write-output-create')
        values.update(kw);return values
    def create(self,**kw):return self.rpc('memory_cache_create',self.args(**kw))
    def model(self):ModelConfiguration(self.f.store).configure(self.f.owner,self.f.scope,values=configuration(),expected_revision=0,
        reason='Synthetic configuration',operation_id='cache-write-output-model')
    def test_create_write_configure_restore_keep_cache_and_source_versions_distinct(self):
        first=self.create();key=first['cache_id'];self.assertEqual(first['compression'],{'state':'not_needed'})
        same=self.rpc('memory_cache_write',dict(cache_id=key,content='原始 L1 内容',expected_revision=1,reason='Synthetic',operation_id='cache-write-output-same'))
        self.assertEqual((same['revision'],same['source_revision']),(2,1))
        configured=self.rpc('memory_cache_configure',dict(cache_id=key,capacity_chars=128,auto_compress=False,compress_at=.5,
            compression_mode='extractive',expected_revision=2,reason='Synthetic',operation_id='cache-write-output-config'))
        self.assertEqual((configured['revision'],configured['source_revision']),(3,1))
        self.rpc('memory_cache_write',dict(cache_id=key,content='Different current cache',expected_revision=3,reason='Synthetic',operation_id='cache-write-output-next'))
        restored=self.rpc('memory_cache_restore',dict(cache_id=key,target_revision=1,expected_revision=4,reason='Synthetic',operation_id='cache-write-output-restore'))
        self.assertEqual((restored['revision'],restored['source_revision']),(5,3))
        self.assertEqual(self.rpc('memory_cache_get',dict(cache_id=key))['content'],'原始 L1 内容')
        self.assertEqual(self.rpc('memory_cache_get',dict(cache_id=key,cache_revision=1))['content'],'原始 L1 内容')
        before=self.h.snapshot();self.assertEqual(self.rpc('memory_cache_create',self.args(),version='2025-03-26'),first)
        self.assertEqual(self.h.snapshot(),before)
    def test_missing_model_blocks_compression_but_not_cache_creation(self):
        value=self.create(content='x'*80,auto_compress=True)
        self.assertEqual(value['compression'],dict(state='blocked',reason='MODEL_UNCONFIGURED'))
        self.assertEqual(self.rpc('memory_cache_get',dict(cache_id=value['cache_id']))['characters'],80)
    def test_configured_compression_is_only_queued_without_model_generation(self):
        self.model()
        with patch.object(self.f.service.caches.transport,'language',side_effect=AssertionError('No generation on write')) as language:
            value=self.create(content='x'*80,auto_compress=True);language.assert_not_called()
        self.assertEqual(value['compression']['state'],'queued')
        job=self.f.service.caches.queue.get(self.f.agent,self.f.scope,value['compression']['job_id'])
        self.assertEqual(job['payload']['cache_revision'],1)
    def test_invalid_create_rolls_back_archives_processing_receipts_and_queued_job(self):
        self.model();observed=[]
        self.h.rollback_and_retry('memory_cache_create',self.args(content='x'*80,auto_compress=True),
            probe=lambda:observed.append([row[0] for row in self.f.store.db.execute('SELECT kind FROM jobs ORDER BY kind')]))
        self.assertEqual(observed,[['knowledge.extract','memory.compress']])
    def test_invalid_write_rolls_back_new_cache_and_source_revisions(self):
        key=self.create()['cache_id']
        self.h.rollback_and_retry('memory_cache_write',dict(cache_id=key,content='New cache body',expected_revision=1,
            reason='Synthetic',operation_id='cache-write-output-bad-write'),expected_revision=2)
    def test_invalid_configuration_rolls_back_policy_and_scheduled_compression(self):
        self.model();key=self.create(content='x'*80)['cache_id'];observed=[]
        self.h.rollback_and_retry('memory_cache_configure',dict(cache_id=key,capacity_chars=64,auto_compress=True,compress_at=.8,
            compression_mode='abstractive',expected_revision=1,reason='Synthetic',operation_id='cache-write-output-bad-config'),
            expected_revision=2,probe=lambda:observed.append([row[0] for row in self.f.store.db.execute('SELECT kind FROM jobs ORDER BY kind')]))
        self.assertEqual(observed,[['knowledge.extract','memory.compress']])
    def test_invalid_restore_rolls_back_new_lineage_source_and_archive(self):
        key=self.create()['cache_id']
        self.rpc('memory_cache_write',dict(cache_id=key,content='Newer cache body',expected_revision=1,reason='Synthetic',operation_id='cache-write-output-before-restore'))
        self.h.rollback_and_retry('memory_cache_restore',dict(cache_id=key,target_revision=1,expected_revision=2,
            reason='Synthetic',operation_id='cache-write-output-bad-restore'),expected_revision=3)
    def test_inconsistent_result_and_compression_shapes_are_rejected(self):
        value=self.create();key=value['cache_id']
        for update in ({'revision':2},{'source_revision':2},{'compression':{'state':'ready'}},
                {'compression':{'state':'blocked','reason':'unknown'}},{'compression':{'state':'queued'}}):
            bad=dict(value,**update)
            with self.assertRaises(PlatformError):validate('memory_cache_create',bad)
        with self.assertRaises(PlatformError):validate('memory_cache_write',value,arguments=dict(cache_id='other',expected_revision=0))
    def test_stale_and_unauthorized_writes_create_no_partial_versions(self):
        key=self.create()['cache_id'];before=self.h.snapshot()
        result=self.h.raw('memory_cache_write',dict(cache_id=key,content='Stale cache',expected_revision=2,reason='Synthetic',operation_id='cache-write-output-stale'))
        self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'REVISION_CONFLICT');self.assertEqual(self.h.snapshot(),before)
        self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read']);before=self.h.snapshot()
        result=self.h.raw('memory_cache_restore',dict(cache_id=key,target_revision=1,expected_revision=1,reason='Synthetic',operation_id='cache-write-output-denied'))
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result);self.assertEqual(self.h.snapshot(),before)

    def test_well_typed_wrong_compression_decision_cannot_commit_against_native_receipt(self):
        def corrupt(value):
            bad=dict(value,compression=dict(state='blocked',reason='MODEL_UNCONFIGURED'))
            validate('memory_cache_create',bad);return bad
        self.h.rollback_and_retry('memory_cache_create',self.args(),corrupt=corrupt)
    def test_competing_cache_writes_leave_one_revision_and_no_orphan_archive(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        key=self.create()['cache_id'];barrier=threading.Barrier(2)
        def request(index):
            barrier.wait(timeout=10)
            return self.h.raw('memory_cache_write',dict(cache_id=key,content='Synthetic contender '+str(index),expected_revision=1,
                reason='Synthetic',operation_id='cache-write-output-cas-'+str(index)))
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(request,range(2)))
        self.assertEqual(sum(not r['isError'] for r in results),1)
        self.assertEqual(next(r for r in results if r['isError'])['content'][0]['text'],'REVISION_CONFLICT')
        current=self.rpc('memory_cache_get',dict(cache_id=key));self.assertEqual((current['revision'],current['source_revision']),(2,2))
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM l1_archives WHERE source_id=?',(current['source_id'],)).fetchone()[0],2)
