"""L1 atomic workflows, fixed releases and evidence ancestry; synthetic data only."""
import json
import sqlite3
from test_memory_cache import CacheTests
from seraph_platform.processing import CacheProcessing
from seraph_platform.skills import SkillRegistry
from seraph_platform.trust import EvidenceTrust
from seraph_platform import PlatformError
from seraph_platform.extraction import evidence_segments

class ProcessingTests(CacheTests):
    def setUp(self):
        super().setUp();self.processing=CacheProcessing(self.store)

    def make(self):return self.create(auto_compress=False)['cache_id']

    def summary(self,key,**overrides):
        args=dict(cache_id=key,content='Keep decision.',expected_revision=1,expected_processing_revision=1,expected_model_revision=1,reason='Human summary',operation_id='manual-summary')
        args.update(overrides)
        if self.cache.get(self.agent,self.scope,key)['revision']==args['expected_revision']:
            self.processing.enqueue(self.agent,self.scope,cache_id=key,action='extract',expected_revision=args['expected_revision'],expected_processing_revision=args['expected_processing_revision'],expected_model_revision=args['expected_model_revision'],operation_id='prepare-'+args['operation_id'])
            self.extract_pending()
        return self.processing.manual_summary(self.agent,self.scope,**args)

    def test_manual_summary_atomic_history_and_derived_restore(self):
        key=self.make();result=self.summary(key)
        self.assertEqual(result['state'],'succeeded')
        self.assertEqual(self.summary(key),result)
        head=self.cache.get(self.agent,self.scope,key)
        self.assertEqual(head['content_origin'],'manual_summary')
        self.assertTrue(EvidenceTrust(self.store).lineage(self.scope,head['source_id'],head['source_revision'])['derived'])
        self.assertEqual(self.cache.get(self.agent,self.scope,key,cache_revision=1)['content'],self.original)
        self.cache.write(self.agent,self.scope,key,content='New raw memory.',expected_revision=2,reason='Raw',operation_id='raw')
        self.cache.restore(self.agent,self.scope,key,target_revision=2,expected_revision=3,reason='Restore',operation_id='restore')
        restored=self.cache.get(self.agent,self.scope,key)
        self.assertEqual(restored['content_origin'],'restored_summary')
        self.assertTrue(EvidenceTrust(self.store).lineage(self.scope,restored['source_id'],restored['source_revision'])['derived'])
        self.assertEqual(len(self.processing.history(self.agent,self.scope,cache_id=key)['items']),4)
        self.assertTrue(self.processing.get(self.agent,self.scope,cache_id=key)['jobs'])

    def test_policy_only_edit_keeps_source_and_derivation(self):
        key=self.make();self.summary(key);before=self.cache.get(self.agent,self.scope,key)
        self.processing.edit(self.agent,self.scope,cache_id=key,content=before['content'],capacity_chars=120,auto_compress=False,compress_at=.9,compression_mode='extractive',expected_revision=2,reason='Policy',operation_id='policy')
        after=self.cache.get(self.agent,self.scope,key)
        self.assertEqual(after['source_revision'],before['source_revision'])
        self.assertEqual(after['content_origin'],'manual_summary')

    def test_summary_failure_rolls_back_archive_jobs_and_content(self):
        key=self.make()
        self.processing.enqueue(self.agent,self.scope,cache_id=key,action='extract',expected_revision=1,expected_processing_revision=1,expected_model_revision=1,operation_id='prepare-manual-summary')
        self.extract_pending();before=self.store.db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]
        self.store.db.execute("CREATE TRIGGER fail_manual BEFORE UPDATE OF state ON jobs WHEN NEW.kind='memory.manual_summary' AND NEW.state='succeeded' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.summary(key)
        self.assertEqual(self.cache.get(self.agent,self.scope,key)['revision'],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0],before)

    def test_file_fixed_release_and_explicit_rebinding(self):
        key=self.make();registry=SkillRegistry(self.store)
        registry.save_draft(self.agent,self.scope,'memory.extract',purpose='extract',instructions='New guidance',expected_revision=0,reason='Draft',operation_id='draft')
        registry.publish(self.admin,self.scope,'memory.extract',expected_revision=1,release_version='1.0.0',reason='Reviewed',operation_id='publish')
        old=self.processing.bindings_get(self.agent,self.scope,cache_id=key)
        self.assertEqual(old['skills']['extract']['revision'],0)
        new=self.create(name='memory/NEW.md',operation_id='new',auto_compress=False)['cache_id']
        self.assertEqual(self.processing.bindings_get(self.agent,self.scope,cache_id=new)['skills']['extract']['revision'],2)
        document={p:{'skill_id':v['skill_id'],'revision':v['revision']} for p,v in old['skills'].items()};document['extract']['revision']=2
        self.processing.bindings_set(self.agent,self.scope,cache_id=key,document=document,expected_revision=1,reason='Switch explicitly',operation_id='bind')
        self.assertEqual(self.processing.bindings_get(self.agent,self.scope,cache_id=key)['skills']['extract']['revision'],2)
        with self.assertRaises(PlatformError):registry.get(self.agent,self.scope,'memory.compress',skill_revision=999)
        document['extract']['revision']=1
        with self.assertRaises(PlatformError):self.processing.bindings_set(self.agent,self.scope,cache_id=key,document=document,expected_revision=2,reason='Draft prohibited',operation_id='bad-bind')

    def test_segment_compression_unicode_and_repeated_quote_rejected(self):
        original='前置🙂\n保留决定。\n'+'临时内容。'*40
        segments=evidence_segments(original)
        value={'schema':'seraph.compression/1','items':[{'text':'保留决定。','evidence':[{'segment_id':segments[1]['id'],'quote':'保留决定。'}]}]}
        summary,report=self.cache._summary(json.dumps(value),original,64,'extractive',segments)
        self.assertEqual(summary,'保留决定。');self.assertEqual(report['items'][0]['evidence'][0]['start'],4)
        value['items'][0]['evidence']=[{'segment_id':segments[2]['id'],'quote':'临时内容。'}]
        with self.assertRaises(PlatformError):self.cache._summary(json.dumps(value),original,64,'abstractive',segments)

    def test_specific_job_claim_does_not_steal_other_task(self):
        key=self.make();queue=self.processing.queue
        first=queue._enqueue(self.scope,kind='manual',dedupe_key='first',payload={},input_versions=[])
        second=queue._enqueue(self.scope,kind='manual',dedupe_key='second',payload={},input_versions=[])
        claimed=queue.claim(self.agent,self.scope,kinds=['manual'],job_id=second['id'])
        self.assertEqual(claimed['id'],second['id'])
        self.assertEqual(queue.claim(self.agent,self.scope,kinds=['manual'])['id'],first['id'])

    def test_metadata_cannot_be_generic_evidence_or_forged(self):
        from seraph_platform.service import ToolService
        key=self.make();binding=self.store.db.execute("SELECT id FROM sources WHERE scope_id=? AND system='platform.cache-processing/1'",(self.scope,)).fetchone()[0]
        self.assertTrue(EvidenceTrust(self.store).lineage(self.scope,binding,1)['invalid_ancestor'])
        service=ToolService(self.store,[])
        for system in ('platform.cache-processing/1','platform.cache-lineage/1'):
            with self.assertRaises(PlatformError):service._record_source(self.agent,self.scope,system=system,external_id='forged',content='{}',operation_id='forge-'+system)

    def test_stale_versions_and_work_permission_stop_summary_without_writes(self):
        key=self.make()
        with self.assertRaises(PlatformError):self.summary(key,expected_processing_revision=0)
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write'])
        with self.assertRaises(PlatformError):self.summary(key)
        self.assertEqual(self.cache.get(self.admin,self.scope,key)['revision'],1)

    def test_restored_summary_dispatch_never_extracts_summary(self):
        key=self.make();self.summary(key)
        self.cache.write(self.agent,self.scope,key,content='Other input.',expected_revision=2,reason='New',operation_id='raw')
        self.cache.restore(self.agent,self.scope,key,target_revision=2,expected_revision=3,reason='Restore',operation_id='restore')
        head=self.cache.get(self.agent,self.scope,key)
        self.processing.cache.archives.ensure(self.agent,self.scope,head['source_id'],head['source_revision'])
        from seraph_platform.worker import PipelineWorker
        PipelineWorker(self.store).dispatch(self.agent,self.scope,limit=1000)
        rows=self.store.db.execute("SELECT payload_json FROM jobs WHERE scope_id=? AND kind='memory.extract'",(self.scope,)).fetchall()
        archive=self.store.db.execute('SELECT archived_source_id FROM l1_archives WHERE scope_id=? AND source_id=? AND source_revision=?',(self.scope,head['source_id'],head['source_revision'])).fetchone()[0]
        self.assertFalse(any(json.loads(r[0])['source_id']==archive for r in rows))
