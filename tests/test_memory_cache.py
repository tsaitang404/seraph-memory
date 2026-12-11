"""Logical L1 cache persistence/compression. No Agent files or real model service."""
import json
import sqlite3
import unittest
from test_retrieval import RetrievalTests
from test_model_transport import configuration
from seraph_platform.models import ModelConfiguration
from seraph_platform.cache import MemoryCache
from seraph_platform.worker import PipelineWorker
from seraph_platform import PlatformError,PlatformStore


class CompressionFixture:
    def __init__(self):self.calls=0;self.hook=None;self.mode='valid';self.last_instructions=None
    def language(self,values,*,instructions,content):
        self.calls+=1;self.last_instructions=instructions
        request=json.loads(content);source=request['source']
        if self.hook:self.hook()
        quote='Keep this decision.';start=source.index(quote)
        text=quote if request['mode']=='extractive' else 'Keep decision.'
        if self.mode=='oversized':text='x'*(request['target_chars']+1)
        evidence={'start':start,'end':start+len(quote),'quote':quote}
        if self.mode=='bad-span':evidence['end']-=1
        return json.dumps({'schema':'seraph.compression/1','items':[{'text':text,'evidence':[evidence]}]})


class CacheTests(RetrievalTests):
    def setUp(self):
        super().setUp()
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write','work'])
        ModelConfiguration(self.store).configure(self.admin,self.scope,values=configuration(),expected_revision=0,reason='Fixture',operation_id='cache-model')
        self.transport=CompressionFixture();self.cache=MemoryCache(self.store,transport=self.transport)
        self.original='Keep this decision. '+('Transient detail. '*12)

    def create(self,**kwargs):
        values=dict(name='memory/WORKING.md',content=self.original,capacity_chars=100,operation_id='create-cache')
        values.update(kwargs)
        return self.cache.create(self.agent,self.scope,**values)

    def extract_pending(self,*,scope_id=None):
        """Run native extraction with a synthetic model, never forge job completion."""
        from seraph_platform.extraction import Extraction
        from test_extraction import FixtureLanguage
        scope=self.scope if scope_id is None else scope_id
        extraction=Extraction(self.store,transport=FixtureLanguage())
        for _ in range(100):
            result=extraction.run_one(self.agent,scope)
            if result['state']=='idle':break
            self.assertIn(result['state'],('succeeded','superseded'))
        else:self.fail('Synthetic extraction did not drain its bounded fixture queue.')

    def compress(self,*,scope_id=None):
        self.extract_pending(scope_id=scope_id)
        return self.cache.run_one(self.agent,self.scope if scope_id is None else scope_id)

    def test_full_content_archive_and_automatic_task_persist(self):
        created=self.create();self.assertEqual(created,self.create())
        self.assertEqual(created['compression']['state'],'queued')
        key=created['cache_id']
        self.assertEqual(self.cache.get(self.agent,self.scope,key)['content'],self.original)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM l1_archives').fetchone()[0],1)
        other=PlatformStore(self.store.path)
        try:self.assertEqual(MemoryCache(other).get(self.agent,self.scope,key)['characters'],len(self.original))
        finally:other.close()

    def test_abstractive_compression_keeps_original_and_marks_summary_candidate(self):
        created=self.create();key=created['cache_id']
        completed=self.compress()
        self.assertEqual(completed['state'],'succeeded')
        current=self.cache.get(self.agent,self.scope,key)
        self.assertEqual(current['content'],'Keep decision.')
        self.assertEqual(current['content_origin'],'model_candidate')
        self.assertFalse(current['needs_compression'])
        self.assertEqual(self.cache.get(self.agent,self.scope,key,cache_revision=1)['content'],self.original)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)

    def test_extractive_mode_requires_exact_supported_text(self):
        self.create(compression_mode='extractive')
        completed=self.compress()
        self.assertEqual(completed['state'],'succeeded')
        self.assertEqual(self.cache.get(self.agent,self.scope,completed['result']['cache_id'])['content'],'Keep this decision.')

    def test_bad_span_or_oversized_summary_never_changes_original(self):
        created=self.create();self.transport.mode='bad-span'
        self.assertEqual(self.compress()['state'],'failed')
        self.assertEqual(self.cache.get(self.agent,self.scope,created['cache_id'])['content'],self.original)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM cache_compressions').fetchone()[0],0)

    def test_manual_update_during_call_supersedes_summary(self):
        key=self.create()['cache_id']
        self.transport.hook=lambda:self.cache.write(self.agent,self.scope,key,content='Manual correction.',expected_revision=1,reason='Manual',operation_id='manual-write')
        self.assertEqual(self.compress()['state'],'superseded')
        self.assertEqual(self.cache.get(self.agent,self.scope,key)['content'],'Manual correction.')

    def test_completed_task_failure_rolls_back_cache_source_and_receipt(self):
        key=self.create()['cache_id']
        before=self.store.db.execute('SELECT COUNT(*) FROM source_revisions').fetchone()[0]
        self.store.db.execute("CREATE TRIGGER fail_compression BEFORE UPDATE OF state ON jobs WHEN NEW.kind='memory.compress' AND NEW.state='succeeded' BEGIN SELECT RAISE(ABORT,'synthetic compression failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.compress()
        self.assertEqual(self.cache.get(self.agent,self.scope,key)['revision'],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM source_revisions').fetchone()[0],before)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM cache_compressions').fetchone()[0],0)

    def test_restore_appends_new_revision_and_stale_write_is_rejected(self):
        key=self.create()['cache_id'];self.compress()
        restored=self.cache.restore(self.agent,self.scope,key,target_revision=1,expected_revision=2,reason='Restore original',operation_id='restore')
        self.assertEqual(restored['revision'],3)
        self.assertEqual(self.cache.get(self.agent,self.scope,key)['content'],self.original)
        with self.assertRaises(PlatformError):self.cache.write(self.agent,self.scope,key,content='Stale edit',expected_revision=2,reason='Stale',operation_id='stale')

    def test_generated_summary_is_not_auto_extracted_as_independent_evidence(self):
        key=self.create()['cache_id'];self.compress()
        worker=PipelineWorker(self.store,transport=self.transport)
        worker.dispatch(self.agent,self.scope)
        jobs=[json.loads(r[0]) for r in self.store.db.execute("SELECT payload_json FROM jobs WHERE kind='knowledge.extract'")]
        self.assertEqual(len(jobs),1)
        self.assertEqual(jobs[0]['source_id'],self.store.db.execute('SELECT archived_source_id FROM l1_archives WHERE source_revision=1').fetchone()[0])

    def test_configuration_and_scope_rules(self):
        key=self.create(auto_compress=False)['cache_id']
        self.assertIsNone(self.store.db.execute("SELECT 1 FROM jobs WHERE kind='memory.compress'").fetchone())
        configured=self.cache.configure(self.agent,self.scope,key,capacity_chars=200,auto_compress=True,compress_at=.9,compression_mode='abstractive',expected_revision=1,reason='Enable',operation_id='configure')
        self.assertIn('job_id',configured['compression'])
        private=self.store.create_scope(self.admin,'Private cache')
        with self.assertRaises(PlatformError):self.cache.get(self.agent,private,key)

    def test_worker_compresses_automatically_and_never_reextracts_its_summary(self):
        from test_extraction import FixtureLanguage
        from test_vector_index import FixtureTransport
        class Transport(CompressionFixture):
            def language(self,values,*,instructions,content):
                if 'seraph.compression/1' in instructions:return super().language(values,instructions=instructions,content=content)
                return FixtureLanguage.language(self,values,instructions=instructions,content=content)
            def embedding(self,values,*,texts):return FixtureTransport.embedding(self,values,texts=texts)
        key=self.create()['cache_id'];worker=PipelineWorker(self.store,transport=Transport())
        for _ in range(5):worker.step(self.agent,self.scope)
        current=self.cache.get(self.agent,self.scope,key)
        self.assertEqual(current['content'],'Keep decision.')
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM jobs WHERE kind='knowledge.extract'").fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertion_vectors').fetchone()[0],1)

    def test_manual_compression_below_threshold_and_capacity_failure(self):
        key=self.create(content='Keep this decision.')['cache_id']
        self.assertFalse(self.cache.get(self.agent,self.scope,key)['needs_compression'])
        self.assertEqual(self.cache.enqueue_compression(self.agent,self.scope,key)['state'],'not_needed')
        self.cache.enqueue_compression(self.agent,self.scope,key,force=True)
        self.transport.mode='oversized'
        self.assertEqual(self.compress()['state'],'failed')
        self.assertEqual(self.cache.get(self.agent,self.scope,key)['content'],'Keep this decision.')

    def test_expired_lease_cannot_compress_and_existing_name_is_not_overwritten(self):
        key=self.create()['cache_id']
        with self.assertRaises(PlatformError):self.create(operation_id='duplicate-create')
        self.transport.hook=lambda:setattr(self.store,'clock',lambda:1800000700)
        with self.assertRaises(PlatformError) as exc:self.compress()
        self.assertEqual(exc.exception.code,'STALE_LEASE')
        self.assertEqual(self.cache.get(self.agent,self.scope,key)['content'],self.original)

    def test_logical_cache_names_and_listing(self):
        for name in ('../MEMORY.md','/etc/cache','memory//WORK.md','.'):
            with self.assertRaises(PlatformError):self.create(name=name,operation_id='invalid-'+name)
        first=self.create(auto_compress=False)
        second=self.create(name='memory/SECOND.md',operation_id='second-create',auto_compress=False)
        page=self.cache.list(self.agent,self.scope,limit=1)
        next_page=self.cache.list(self.agent,self.scope,after=page['next_after'],limit=1)
        self.assertEqual({r['id'] for r in page['items']+next_page['items']},{first['cache_id'],second['cache_id']})

    def test_compression_pins_builtin_or_published_skill_when_queued(self):
        from seraph_platform.skills import SkillRegistry
        first=self.create()['cache_id'];skills=SkillRegistry(self.store)
        skills.save_draft(self.agent,self.scope,'memory.compress',purpose='compress',instructions='Custom compression guidance.',expected_revision=0,reason='Guidance',operation_id='compression-draft')
        skills.publish(self.admin,self.scope,'memory.compress',expected_revision=1,release_version='1.0.0',reason='Publish',operation_id='compression-publish')
        old=self.compress()
        self.assertEqual(old['result']['skill']['revision'],0)
        self.assertNotIn('Custom compression guidance.',self.transport.last_instructions)
        self.create(name='memory/SECOND.md',operation_id='second-cache')
        new=self.compress()
        self.assertEqual(new['result']['skill']['revision'],2)
        self.assertIn('Custom compression guidance.',self.transport.last_instructions)

    def test_model_configuration_later_resumes_capacity_compression(self):
        scope=self.store.create_scope(self.admin,'Initially unconfigured cache')
        self.store.set_grants(self.admin,self.agent.principal_id,scope,['read','write','work'])
        created=self.cache.create(self.agent,scope,name='memory/WORK.md',content=self.original,capacity_chars=100,operation_id='unconfigured-cache')
        self.assertEqual(created['compression'],{'state':'blocked','reason':'MODEL_UNCONFIGURED'})
        ModelConfiguration(self.store).configure(self.admin,scope,values=configuration(),expected_revision=0,reason='Configured later',operation_id='later-model')
        PipelineWorker(self.store,transport=self.transport).dispatch(self.agent,scope)
        completed=self.compress(scope_id=scope)
        self.assertEqual(completed['state'],'succeeded')
        self.assertEqual(self.cache.get(self.agent,scope,created['cache_id'])['content'],'Keep decision.')

    def test_summary_cannot_quote_only_the_value_from_a_masked_credential_line(self):
        original='password=synthetic'+chr(10)+'Keep this decision.'
        start=original.index('synthetic')
        output=json.dumps({'schema':'seraph.compression/1','items':[{'text':'synthetic','evidence':[{'start':start,'end':start+9,'quote':'synthetic'}]}]})
        with self.assertRaises(PlatformError):self.cache._summary(output,original,30,'abstractive')


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(CacheTests(name) for name in (
        'test_full_content_archive_and_automatic_task_persist',
        'test_abstractive_compression_keeps_original_and_marks_summary_candidate',
        'test_extractive_mode_requires_exact_supported_text',
        'test_bad_span_or_oversized_summary_never_changes_original',
        'test_manual_update_during_call_supersedes_summary',
        'test_completed_task_failure_rolls_back_cache_source_and_receipt',
        'test_restore_appends_new_revision_and_stale_write_is_rejected',
        'test_generated_summary_is_not_auto_extracted_as_independent_evidence',
        'test_configuration_and_scope_rules',
        'test_worker_compresses_automatically_and_never_reextracts_its_summary',
        'test_manual_compression_below_threshold_and_capacity_failure',
        'test_expired_lease_cannot_compress_and_existing_name_is_not_overwritten',
        'test_logical_cache_names_and_listing',
        'test_compression_pins_builtin_or_published_skill_when_queued',
        'test_model_configuration_later_resumes_capacity_compression',
        'test_summary_cannot_quote_only_the_value_from_a_masked_credential_line'))
