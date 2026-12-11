import unittest
from unittest.mock import patch
import test_knowledge_views as fixtures
from seraph_platform import PlatformError
from seraph_platform.forgetting_requests import ForgettingRequests
from seraph_platform.forgetting_stop import ForgettingStop
from seraph_platform.retrieval import Retrieval
from seraph_platform.queue import JobQueue
from seraph_platform.trilium_mapping import TriliumMapping


class ForgettingStopTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.KnowledgeViewsTests();self.f.setUp();self.addCleanup(self.f.tearDown)
        self.requests=ForgettingRequests(self.f.store);self.api=ForgettingStop(self.requests)
    def prepare(self):
        f=self.f;review=self.requests.plans.preview(f.owner,f.scope,source_id=f.source['source_id'])
        request=self.requests.record(f.owner,f.scope,review=review,reason='Fictional intent only',operation_id='record',confirm_record_only=True)
        return request['receipt']['request_id'],review
    def apply(self,key,review,**kw):
        args=dict(request_id=key,expected_revision=1,review=review,reason='Stop local fictional evidence use',operation_id='stop',confirm_local_stop=True);args.update(kw)
        return self.api.apply(self.f.owner,self.f.scope,**args)
    def test_local_reads_recall_graph_and_sync_stop_without_erasing_original(self):
        f=self.f;f.accept();key,review=self.prepare();result=self.apply(key,review)
        self.assertTrue(result['current']['local_source_use_blocked']);self.assertFalse(result['receipt']['physical_deletion_performed'])
        for layer in ('L2','L3'):self.assertEqual(Retrieval(f.store).search(f.owner,f.scope,query='Host',layer=layer)['total'],0)
        with self.assertRaises(PlatformError) as e:f.store.get_source(f.owner,f.scope,f.source['source_id'],1)
        self.assertEqual(e.exception.code,'SOURCE_USE_BLOCKED')
        record=f.store.get_assertion(f.owner,f.scope,f.claim);self.assertTrue(record['content_suppressed']);self.assertNotIn(f.body['text'],str(record))
        self.assertNotIn(f.body['text'],str(f.views.list(f.owner,f.scope)))
        self.assertNotIn(f.body['text'],str(f.views.detail(f.owner,f.scope,assertion_id=f.claim)))
        self.assertEqual(f.views.graph(f.owner,f.scope,include_candidates=True)['edges'],[])
        with self.assertRaises(PlatformError):TriliumMapping(f.store).snapshot(f.owner,f.scope,f.a)
        self.assertEqual(f.store.db.execute('SELECT content FROM source_revisions WHERE source_id=?',(f.source['source_id'],)).fetchone()[0],'Original independently supplied evidence')
        self.assertEqual(self.apply(key,review),result)
    def test_independent_unblocked_source_preserves_shared_fact(self):
        f=self.f;extra=f.store.record_source(f.owner,f.scope,system='fixture',external_id='independent',content='Independent evidence',operation_id='extra')
        f.store.create_assertion(f.owner,f.scope,body=f.body,source_id=extra['source_id'],source_revision=1,operation_id='extra-evidence');f.accept()
        key,review=self.prepare();self.apply(key,review)
        for layer in ('L2','L3'):self.assertEqual(Retrieval(f.store).search(f.owner,f.scope,query='Host',layer=layer)['total'],1)
        self.assertEqual(f.store.get_assertion(f.owner,f.scope,f.claim)['body']['text'],f.body['text'])
        self.assertEqual(len(f.views.graph(f.owner,f.scope)['edges']),1)
    def test_queued_and_running_jobs_are_fenced_and_new_jobs_cannot_run(self):
        f=self.f;q=JobQueue(f.store)
        job=q.enqueue(f.owner,f.scope,kind='knowledge.verify',dedupe_key='verify',payload={'assertion_id':f.claim})
        lease=q.claim(f.owner,f.scope,job_id=job['id']);key,review=self.prepare();result=self.apply(key,review)
        self.assertEqual(result['receipt']['jobs_superseded'],1)
        with self.assertRaises(PlatformError):q.complete(f.owner,f.scope,job['id'],lease['fencing_token'],result={})
        late=q.enqueue(f.owner,f.scope,kind='knowledge.extract',dedupe_key='late',payload={'source_id':f.source['source_id'],'source_revision':1})
        self.assertEqual(late['state'],'superseded')
        self.assertIsNone(q.claim(f.owner,f.scope,kinds=['knowledge.extract']))
    def test_failed_effect_rolls_back_blocks_fencing_and_approval(self):
        f=self.f;q=JobQueue(f.store);job=q.enqueue(f.owner,f.scope,kind='knowledge.verify',dedupe_key='verify',payload={'assertion_id':f.claim})
        key,review=self.prepare()
        with patch('seraph_platform.forgetting_stop.fence_jobs',side_effect=RuntimeError('Synthetic failure')):
            with self.assertRaises(RuntimeError):self.apply(key,review)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM forgetting_source_blocks').fetchone()[0],0)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM forgetting_local_stops').fetchone()[0],0)
        self.assertEqual(q.get(f.owner,f.scope,job['id'])['state'],'queued')
        self.assertEqual(f.store.get_source(f.owner,f.scope,f.source['source_id'],1)['content'],'Original independently supplied evidence')
    def test_confirmation_revision_freshness_and_cancel_do_not_reverse_stop(self):
        key,review=self.prepare()
        for change in ({'confirm_local_stop':False},{'expected_revision':2}):
            with self.assertRaises(PlatformError):self.apply(key,review,**change)
        self.apply(key,review)
        with self.assertRaises(PlatformError) as e:self.requests.cancel(self.f.owner,self.f.scope,request_id=key,expected_revision=1,reason='Cannot undo stop',operation_id='cancel')
        self.assertEqual(e.exception.code,'FORGETTING_LOCAL_STOP_APPLIED')
        with self.assertRaises(PlatformError):self.apply(key,review,operation_id='new-stop')
    def test_placeholder_cannot_be_accepted_or_saved_as_a_manual_correction(self):
        key,review=self.prepare();self.apply(key,review);f=self.f
        with self.assertRaises(PlatformError):f.accept()
        with self.assertRaises(PlatformError):f.edit()

    def test_blocked_new_candidate_does_not_hide_unaffected_old_l3(self):
        f=self.f;f.accept();f.edit();candidate=f.store.get_assertion(f.owner,f.scope,f.claim)
        review=self.requests.plans.preview(f.owner,f.scope,source_id=candidate['source_id'])
        result=self.requests.record(f.owner,f.scope,review=review,reason='Only new candidate source',operation_id='record',confirm_record_only=True)
        self.apply(result['receipt']['request_id'],review)
        self.assertEqual(Retrieval(f.store).search(f.owner,f.scope,query='Host',layer='L2')['total'],0)
        self.assertEqual(Retrieval(f.store).search(f.owner,f.scope,query='Host',layer='L3')['total'],1)
        edges=f.views.graph(f.owner,f.scope,include_candidates=True)['edges']
        self.assertEqual([(edge['revision'],edge['layer']) for edge in edges],[(1,'L3')])

    def test_metadata_changed_after_intent_cannot_be_stopped_with_old_scope(self):
        key,review=self.prepare();self.f.accept()
        with self.assertRaises(PlatformError) as error:self.apply(key,review)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT')
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM forgetting_source_blocks').fetchone()[0],0)
    def test_original_stop_receipt_replays_after_service_restart(self):
        from seraph_platform import PlatformStore
        key,review=self.prepare();first=self.apply(key,review)
        reopened=PlatformStore(self.f.store.path);self.addCleanup(reopened.close)
        api=ForgettingStop(ForgettingRequests(reopened))
        again=api.apply(self.f.owner,self.f.scope,request_id=key,expected_revision=1,review=review,reason='Stop local fictional evidence use',operation_id='stop',confirm_local_stop=True)
        self.assertEqual(again,first)
    def test_agent_schema_and_read_only_credential_ceiling(self):
        from seraph_platform.service import ToolService,Credential
        f=self.f;service=ToolService(f.store,[]);self.requests=service.forgetting_requests;self.api=service.forgetting_stop
        key,review=self.prepare()
        schema=next(t for t in service.descriptors() if t['name']=='forgetting_local_stop_apply')['inputSchema']
        self.assertEqual(schema['properties']['confirm_local_stop']['type'],'boolean');self.assertEqual(schema['properties']['review']['type'],'object')
        read=Credential('0'*64,f.owner.principal_id,frozenset([f.scope]),9999999999,permissions=frozenset(['read']))
        with self.assertRaises(PlatformError):service.call(read,'forgetting_local_stop_apply',dict(scope_id=f.scope,request_id=key,expected_revision=1,review=review,reason='Fixture local stop',operation_id='stop',confirm_local_stop=True))

    def test_viewing_unblocked_history_does_not_leak_blocked_revision_reason(self):
        f=self.f;f.accept()
        source=f.store.record_source(f.owner,f.scope,system='fixture',external_id='new-private',content='Fictional new evidence',operation_id='new-private')
        f.store.revise_assertion(f.owner,f.scope,f.claim,body=dict(f.body,text='Fictional private candidate'),source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Fictional sensitive revision reason',operation_id='new-candidate')
        review=self.requests.plans.preview(f.owner,f.scope,source_id=source['source_id'])
        request=self.requests.record(f.owner,f.scope,review=review,reason='Fictional intent',operation_id='record',confirm_record_only=True)
        self.apply(request['receipt']['request_id'],review)
        old=f.views.detail(f.owner,f.scope,assertion_id=f.claim,assertion_revision=1)
        self.assertEqual(old['record']['body']['text'],f.body['text'])
        self.assertNotIn('Fictional sensitive revision reason',str(old))


class ForgettingStopModelTests(unittest.TestCase):
    def test_embedding_in_flight_cannot_commit_after_source_stop(self):
        import test_vector_index as fixtures
        f=fixtures.VectorTests();f.setUp();self.addCleanup(f.doCleanups)
        requests=ForgettingRequests(f.store);stop=ForgettingStop(requests)
        review=requests.plans.preview(f.admin,f.scope,source_id=f.source['source_id'])
        request=requests.record(f.admin,f.scope,review=review,reason='Fixture intent',operation_id='record',confirm_record_only=True)
        def block():stop.apply(f.admin,f.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,reason='Fixture local stop',operation_id='stop',confirm_local_stop=True)
        f.transport.hook=block
        with self.assertRaises(PlatformError):f.build()
        self.assertEqual(f.transport.calls,1)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM assertion_vectors').fetchone()[0],0)
        f.transport.hook=None
        with self.assertRaises(PlatformError):f.build(operation='after-stop')
        self.assertEqual(f.transport.calls,1)
    def test_memory_compression_is_fenced_and_dispatch_skips_blocked_cache(self):
        import test_memory_cache as fixtures
        from seraph_platform.worker import PipelineWorker
        f=fixtures.CacheTests();f.setUp();self.addCleanup(f.doCleanups)
        cache=f.create();source=f.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(cache['cache_id'],)).fetchone()[0]
        requests=ForgettingRequests(f.store);stop=ForgettingStop(requests)
        review=requests.plans.preview(f.admin,f.scope,source_id=source)
        request=requests.record(f.admin,f.scope,review=review,reason='Fixture intent',operation_id='record',confirm_record_only=True)
        result=stop.apply(f.admin,f.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,reason='Fixture local stop',operation_id='stop',confirm_local_stop=True)
        self.assertGreaterEqual(result['receipt']['jobs_superseded'],1)
        self.assertEqual(f.cache.run_one(f.agent,f.scope)['state'],'idle');self.assertEqual(f.transport.calls,0)
        with self.assertRaises(PlatformError):f.cache.get(f.agent,f.scope,cache['cache_id'])
        worker=PipelineWorker(f.store,transport=f.transport)
        self.assertEqual(worker.dispatch(f.agent,f.scope)['state'],'dispatched')
        while True:
            rebuilt=worker.rebuild_one(f.agent,f.scope)
            if rebuilt is None or rebuilt.get('state')=='idle':break
        self.assertEqual(f.transport.calls,0)

    def test_compression_in_flight_cannot_commit_after_local_stop(self):
        import test_memory_cache as fixtures
        f=fixtures.CacheTests();f.setUp();self.addCleanup(f.doCleanups)
        cache=f.create();source=f.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(cache['cache_id'],)).fetchone()[0]
        f.extract_pending()
        requests=ForgettingRequests(f.store);stop=ForgettingStop(requests)
        review=requests.plans.preview(f.admin,f.scope,source_id=source)
        request=requests.record(f.admin,f.scope,review=review,reason='Fixture intent',operation_id='record',confirm_record_only=True)
        f.transport.hook=lambda:stop.apply(f.admin,f.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,reason='Fixture local stop',operation_id='stop',confirm_local_stop=True)
        with self.assertRaises(PlatformError):f.cache.run_one(f.agent,f.scope)
        self.assertEqual(f.transport.calls,1)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM cache_compressions').fetchone()[0],0)
        self.assertEqual(f.store.db.execute('SELECT current_revision FROM memory_caches WHERE id=?',(cache['cache_id'],)).fetchone()[0],1)


class ForgettingStopDurabilityTests(unittest.TestCase):
    setUp=ForgettingStopTests.setUp
    prepare=ForgettingStopTests.prepare
    apply=ForgettingStopTests.apply
    def test_stop_survives_frozen_export_restore_without_purging_retained_content(self):
        from pathlib import Path
        from seraph_platform import PlatformStore
        from seraph_platform.maintenance import ScopeMaintenance
        from seraph_platform.frozen_export import FrozenExport,DB
        from seraph_platform.frozen_restore import FrozenRestore
        f=self.f;key,review=self.prepare();self.apply(key,review);epochs={}
        for scope in (f.scope,f.private):
            ScopeMaintenance(f.store).configure(f.owner,scope,frozen=True,expected_revision=0,reason='Fictional export',operation_id='freeze-'+scope);epochs[scope]=1
        folder=Path(f.temp.name)/'export';target=Path(f.temp.name)/'restore'
        FrozenExport(f.store).create(f.owner,output_dir=folder,expected_maintenance_revisions=epochs,export_id='stopped-fixture')
        FrozenRestore().restore(bundle=folder,output_dir=target,restore_id='stopped-fixture',confirm_restore=True)
        restored=PlatformStore(target/DB);self.addCleanup(restored.close)
        with self.assertRaises(PlatformError):restored.get_source(f.owner,f.scope,f.source['source_id'],1)
        self.assertTrue(ForgettingRequests(restored).get(f.owner,f.scope,request_id=key)['local_source_use_blocked'])
        self.assertEqual(restored.db.execute('SELECT content FROM source_revisions WHERE source_id=?',(f.source['source_id'],)).fetchone()[0],'Original independently supplied evidence')
