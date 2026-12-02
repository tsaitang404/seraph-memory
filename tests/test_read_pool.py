"""Real bounded HTTP readers with WAL snapshots, no models or remote data."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event,Lock,Thread
from unittest.mock import patch
import sqlite3,unittest
import test_platform_service as fixtures
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.lexical_canonical import CanonicalLexicalIndex
from seraph_platform.retrieval import Retrieval
from seraph_platform.service import ToolService,local_server,GatewayHTTPServer
from seraph_platform.read_pool import eligible

class ReadPoolTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ServiceTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        h=self.h;h.stop();credentials=h.service.credentials
        h.service=ToolService(h.store,credentials,lexical_index_enabled=True,read_connections=2)
        h.server=local_server(h.service);h.thread=Thread(target=h.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);h.thread.start()
        self.reference=ToolService(h.store,credentials)
        self.source=h.store.record_source(h.owner,h.scope,system='synthetic',external_id='one',content='Synthetic observation',operation_id='source')
        self.fact=h.store.create_assertion(h.owner,h.scope,body={'text':'unique-needle observation'},source_id=self.source['source_id'],source_revision=1,operation_id='fact')
        h.store.accept(h.owner,h.scope,self.fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='accept')
        CanonicalLexicalIndex(h.store).rebuild()
    def test_ten_prepared_http_snapshots_survive_overlapping_source_commit_then_invalidate(self):
        from seraph_platform.read_payload_index import ReadPayloadIndex
        from seraph_platform.read_evidence_index import ReadEvidenceIndex
        h=self.h;h.stop();credentials=h.service.credentials
        ReadPayloadIndex(h.store).rebuild();identities=ReadEvidenceIndex(h.store);identities.rebuild()
        h.service=ToolService(h.store,credentials,read_connections=10,prepared_bodies=True,l2_result_projection=True)
        h.server=local_server(h.service);h.thread=Thread(target=h.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);h.thread.start()
        expected=self.reference.call(credentials[0],'memory_search',{'scope_id':h.scope,'query':'unique-needle'})
        reached=Event();release=Event();lock=Lock();seen=set();original=Retrieval._eligible
        def pinned(api,*args,**kwargs):
            result=original(api,*args,**kwargs)
            if getattr(api.store,'_reader',False):
                with lock:
                    seen.add(id(api.store))
                    if len(seen)==10:reached.set()
                if not release.wait(4):raise RuntimeError('Synthetic snapshot gate timed out')
            return result
        with patch.object(Retrieval,'_eligible',pinned),ThreadPoolExecutor(max_workers=10) as executor:
            pending=[executor.submit(self.read) for _ in range(10)]
            try:
                self.assertTrue(reached.wait(3),'Ten independent HTTP snapshots did not overlap')
                h.store.record_source(h.owner,h.scope,system='synthetic',external_id='one',content='Concurrent synthetic source revision',expected_revision=1,operation_id='ten-reader-source')
                self.assertTrue(identities.audit()['certified'])
            finally:release.set()
            for future in pending:
                status,body=future.result();self.assertEqual(status,200);self.assertEqual(body['result'],expected)
        # The old response is valid only for its pinned WAL snapshot. New HTTP
        # requests must not reuse the compressed result from before the commit.
        current=self.reference.call(credentials[0],'memory_search',{'scope_id':h.scope,'query':'unique-needle'})
        self.assertEqual(current['total'],0)
        with ThreadPoolExecutor(max_workers=10) as executor:
            for status,body in executor.map(lambda _:self.read(),range(10)):
                self.assertEqual(status,200);self.assertEqual(body['result'],current)
        idle=h.service.read_pool._idle
        self.assertEqual(len(idle),10)
        self.assertTrue(all(reader.db.total_changes==0 for reader,_ in idle))
        self.assertGreaterEqual(sum(api.retrieval._projection.statistics()['version_invalidations'] for _,api in idle),1)

    def test_native_projection_opt_in_reaches_bound_http_tool_and_rechecks_expiry(self):
        h=self.h;h.stop();credentials=h.service.credentials
        h.service=ToolService(h.store,credentials,read_connections=1,l2_result_projection=True)
        h.server=local_server(h.service);h.thread=Thread(target=h.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);h.thread.start()
        first=self.read();self.assertEqual(first[0],200)
        self.assertEqual(self.read(),first)
        reader,service=h.service.read_pool._idle[0];stats=service.retrieval._projection.statistics()
        self.assertEqual(stats['hits'],1);self.assertEqual(stats['misses'],1)
        h.store.record_source(h.owner,h.scope,system='synthetic',external_id='one',content='Updated synthetic source',expected_revision=1,operation_id='http-projection-source')
        self.assertEqual(self.read()[1]['result']['total'],0)
        self.assertEqual(service.retrieval._projection.statistics()['version_invalidations'],1)
        before=service.retrieval._projection.statistics();h.now+=4000
        self.assertEqual(self.read()[0],401);self.assertEqual(service.retrieval._projection.statistics(),before)
        self.assertEqual(reader.db.total_changes,0)

    def test_warm_http_projection_does_not_survive_revoked_or_restored_grants(self):
        h=self.h;h.stop();credentials=h.service.credentials
        h.service=ToolService(h.store,credentials,read_connections=1,l2_result_projection=True)
        h.server=local_server(h.service);h.thread=Thread(target=h.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);h.thread.start()
        first=self.read();self.assertEqual(self.read(),first)
        reader,service=h.service.read_pool._idle[0];projection=service.retrieval._projection
        before=projection.statistics();outbox=h.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0]
        h.store.set_grants(h.owner,h.agent.principal_id,h.scope,[])
        self.assertEqual(self.read()[0],404);self.assertEqual(projection.statistics(),before)
        h.store.set_grants(h.owner,h.agent.principal_id,h.scope,['read','write'])
        self.assertEqual(h.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0],outbox)
        self.assertEqual(self.read(),first)
        self.assertEqual(projection.statistics()['misses'],2);self.assertEqual(projection.statistics()['version_invalidations'],1)
        self.assertEqual(reader.db.total_changes,0)

    def test_prepared_body_host_option_reaches_http_reader_and_preserves_source_checks(self):
        from seraph_platform.read_payload_index import ReadPayloadIndex
        h=self.h;h.stop();credentials=h.service.credentials
        ReadPayloadIndex(h.store).rebuild()
        h.service=ToolService(h.store,credentials,read_connections=1,prepared_bodies=True)
        h.server=local_server(h.service);h.thread=Thread(target=h.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);h.thread.start()
        import seraph_platform.retrieval as module
        with patch.object(module,'_prepared_term_filter',wraps=module._prepared_term_filter) as filter_query:
            self.assertEqual(self.read()[1]['result']['total'],1);filter_query.assert_called_once()
        reader,service=h.service.read_pool._idle[0]
        self.assertTrue(service.retrieval.prepared_bodies);self.assertFalse(h.service.retrieval.prepared_bodies)
        h.store.record_source(h.owner,h.scope,system='synthetic',external_id='one',content='Updated synthetic source',expected_revision=1,operation_id='http-prepared-source')
        self.assertEqual(self.read()[1]['result']['total'],0)
        h.now+=4000;self.assertEqual(self.read()[0],401);self.assertEqual(reader.db.total_changes,0)

    def test_prepared_host_option_is_not_an_agent_argument_or_writer_mode(self):
        self.assertFalse(self.h.service.retrieval.prepared_bodies)
        self.assertEqual(self.h.call('memory_search',query='unique-needle',prepared_bodies=True)[0],400)
        for kwargs in ({'prepared_bodies':True},{'prepared_bodies':1,'read_connections':1}):
            with self.assertRaises(ValueError):ToolService(self.h.store,[],**kwargs)

    def test_projection_host_switch_is_explicit_and_requires_a_reader_runtime(self):
        self.assertIsNone(self.h.service.retrieval._projection)
        self.assertEqual(self.h.call('memory_search',query='unique-needle',result_projection=True)[0],400)
        for kwargs in [{'l2_result_projection':True},{'l2_result_projection':1,'read_connections':1}]:
            with self.assertRaises(ValueError):ToolService(self.h.store,[],**kwargs)

    def read(self):return self.h.call('memory_search',query='unique-needle')
    def gate(self):
        entered=Event();overlap=Event();release=Event();lock=Lock();state={'active':0,'peak':0,'stores':[]};original=Retrieval._eligible
        def gated(api,*args,**kwargs):
            with lock:
                state['active']+=1;state['peak']=max(state['peak'],state['active']);state['stores'].append(api.store);entered.set()
                if state['active']>=2:overlap.set()
            try:
                if not release.wait(4):raise RuntimeError('Synthetic reader gate timeout')
                return original(api,*args,**kwargs)
            finally:
                with lock:state['active']-=1
        return entered,overlap,release,state,gated
    def test_reader_factory_does_not_migrate_or_certify_and_sqlite_enforces_readonly(self):
        h=self.h;before=h.store.db.total_changes
        with patch.object(PlatformStore,'_migrate',side_effect=AssertionError('no migration')),patch.object(CanonicalLexicalIndex,'_certify',side_effect=AssertionError('no certification')):
            with closing(h.store.open_reader()) as reader:
                self.assertEqual(reader.lexical_startup_status['state'],'not_checked')
                with self.assertRaises(sqlite3.OperationalError):
                    with reader.transaction():reader.db.execute("UPDATE sources SET system='changed'")
                self.assertEqual(reader.db.total_changes,0);self.assertEqual(reader._depth,0)
                h.store.clock=lambda:123
                self.assertEqual(reader.clock(),123)
                reader.db.execute('PRAGMA query_only=OFF')
                with self.assertRaises(sqlite3.OperationalError):reader.db.execute("UPDATE sources SET system='changed'")
        self.assertEqual(h.store.db.total_changes,before)
    def test_pool_is_lazy_bounded_and_default_remains_disabled(self):
        h=self.h;self.assertEqual(h.service.read_pool._idle,[])
        self.assertIsNone(self.reference.read_pool);self.assertIsInstance(h.server,GatewayHTTPServer)
        for invalid in (True,-1,11,1.5):
            with self.assertRaises(ValueError):ToolService(h.store,[],read_connections=invalid)
        expected=self.reference.call(h.service.credentials[0],'memory_search',{'scope_id':h.scope,'query':'unique-needle'})
        before=h.store.db.total_changes;status,body=self.read()
        self.assertEqual(status,200);self.assertEqual(body['result'],expected)
        self.assertEqual(h.store.db.total_changes,before)
        self.assertEqual(len(h.service.read_pool._idle),1)
        self.assertEqual(h.service.read_pool._idle[0][0].db.total_changes,0)
    def test_two_http_reads_overlap_on_distinct_readonly_connections(self):
        h=self.h;entered,overlap,release,state,gated=self.gate()
        try:
            with patch.object(Retrieval,'_eligible',gated),ThreadPoolExecutor(max_workers=2) as executor:
                first=executor.submit(self.read);self.assertTrue(entered.wait(2))
                second=executor.submit(self.read)
                try:self.assertTrue(overlap.wait(2))
                finally:release.set()
                a=first.result(5);b=second.result(5)
            self.assertEqual(a,b);self.assertEqual(a[0],200);self.assertEqual(state['peak'],2)
            self.assertEqual(len({id(s.db) for s in state['stores']}),2)
            self.assertTrue(all(s._reader and s.db.total_changes==0 for s in state['stores']))
        finally:release.set()
    def test_writer_commits_while_reader_keeps_old_snapshot_and_next_read_rechecks(self):
        h=self.h;entered,_,release,_,gated=self.gate()
        try:
            with patch.object(Retrieval,'_eligible',gated),ThreadPoolExecutor(max_workers=2) as executor:
                first=executor.submit(self.read);self.assertTrue(entered.wait(2))
                writer=executor.submit(h.call,'source_record',system='synthetic',external_id='one',content='Changed evidence',expected_revision=1,operation_id='writer')
                try:self.assertEqual(writer.result(timeout=2)[0],200)
                finally:release.set()
                self.assertEqual(first.result(5)[1]['result']['total'],1)
            self.assertEqual(self.read()[1]['result']['total'],0)
        finally:release.set()
    def test_reused_reader_rechecks_grants_before_candidate_access(self):
        h=self.h;self.assertEqual(self.read()[0],200)
        h.store.set_grants(h.owner,h.agent.principal_id,h.scope,[])
        with patch.object(CanonicalLexicalIndex,'candidates',side_effect=AssertionError('unauthorized candidates')):
            self.assertEqual(self.read()[0],404)
    def test_busy_pool_rejects_without_exceeding_limit_then_recovers(self):
        pool=self.h.service.read_pool
        with pool.lease(),pool.lease():
            status,body=self.read();self.assertEqual(status,503);self.assertEqual(body['error'],'SERVER_BUSY')
        self.assertEqual(len(pool._idle),2);self.assertEqual(self.read()[0],200)
    def test_only_closed_list_of_pure_reads_is_routed(self):
        h=self.h;self.assertTrue(eligible('memory_hybrid_search',{}))
        self.assertFalse(eligible('memory_hybrid_search',{'use_semantic':True}))
        self.assertFalse(eligible('source_record',{}))
        with patch.object(h.service.read_pool,'call',side_effect=AssertionError('must use primary')):
            self.assertEqual(h.call('source_record',system='synthetic',external_id='new',content='Synthetic write',operation_id='primary')[0],200)
            status,body=h.call('memory_hybrid_search',query='unique-needle',use_semantic=True)
            self.assertEqual(status,400);self.assertEqual(body['error'],'MODEL_UNCONFIGURED')
    def test_schema_identity_drift_is_refused_before_serving_data(self):
        h=self.h;self.assertEqual(self.read()[0],200)
        with h.store.transaction():h.store.db.execute("UPDATE platform_meta SET value='999' WHERE key='schema_version'")
        status,body=self.read();self.assertEqual(status,400);self.assertEqual(body['error'],'READER_DATABASE_CHANGED')
    def test_failed_child_service_initialization_closes_reader_and_releases_slot(self):
        h=self.h;created=[];original=h.store.open_reader
        def capture():
            reader=original();created.append(reader);return reader
        with patch.object(h.store,'open_reader',side_effect=capture),patch('seraph_platform.service.ToolService',side_effect=RuntimeError('Synthetic failure')):
            self.assertEqual(self.read()[0],500)
        self.assertEqual(len(created),1)
        with self.assertRaises(sqlite3.ProgrammingError):created[0].db.execute('SELECT 1')
        self.assertEqual(self.read()[0],200)
    def test_server_close_drains_admitted_reader_then_closes_all_connections(self):
        h=self.h;entered,_,release,state,gated=self.gate();closed=Event()
        def stop():h.stop();closed.set()
        try:
            with patch.object(Retrieval,'_eligible',gated),ThreadPoolExecutor(max_workers=2) as executor:
                request=executor.submit(self.read);self.assertTrue(entered.wait(2));closing=executor.submit(stop)
                try:self.assertFalse(closed.wait(.15))
                finally:release.set()
                self.assertEqual(request.result(5)[0],200);closing.result(5)
            self.assertTrue(h.service.read_pool._closed);self.assertEqual(h.service.read_pool._idle,[])
            for store in state['stores']:
                with self.assertRaises(sqlite3.ProgrammingError):store.db.execute('SELECT 1')
        finally:release.set()
    def test_context_and_hybrid_read_results_match_primary_without_writes(self):
        h=self.h;before=h.store.db.total_changes
        for name,args in [('memory_hybrid_search',{'query':'unique-needle'}),('memory_context_build',{'task':'unique-needle'})]:
            expected=self.reference.call(h.service.credentials[0],name,{'scope_id':h.scope,**args})
            status,body=h.call(name,**args);self.assertEqual(status,200);self.assertEqual(body['result'],expected)
        self.assertEqual(h.store.db.total_changes,before)
    def test_reused_context_connection_keeps_each_principals_private_profile_separate(self):
        import hashlib,secrets
        from seraph_platform import Session
        from seraph_platform.profiles import Profiles
        from seraph_platform.service import Credential
        h=self.h;other=Session(h.store.provision_principal(h.owner,'Other agent'))
        h.store.set_grants(h.owner,other.principal_id,h.scope,['read','write'])
        profiles=Profiles(h.store)
        for actor,name in [(h.agent,'A'),(other,'B')]:
            preset=profiles.create(actor,h.scope,name='Profile '+name,description='',operation_id='preset-'+name)['preset_id']
            profiles.file_create(actor,h.scope,preset_id=preset,path='USER.md',category='user',visibility='private',content='Synthetic profile '+name,enabled=True,load_order=0,operation_id='file-'+name)
            profiles.select(actor,h.scope,preset_id=preset,expected_revision=0,expected_preset_revision=2,reason='Synthetic selection',operation_id='select-'+name)
        token=secrets.token_urlsafe(32)
        h.service.credentials+=(Credential(hashlib.sha256(token.encode()).hexdigest(),other.principal_id,frozenset({h.scope}),h.now+100),)
        payload={'name':'memory_context_build','arguments':{'scope_id':h.scope,'task':'absent'}}
        for credential,expected in [(None,'A'),(token,'B'),(None,'A')]:
            status,body=h.request(payload,token=credential);self.assertEqual(status,200)
            self.assertEqual(body['result']['items'][0]['content'],'Synthetic profile '+expected)
        self.assertEqual(len(h.service.read_pool._idle),1)

class ReadPoolCLI(unittest.TestCase):
    def test_actual_service_entry_point_accepts_bounded_reader_flag(self):
        import http.client,json,signal
        import test_service_shutdown as fixtures
        h=fixtures.ServiceShutdownTests();h.setUp();self.addCleanup(h.doCleanups)
        child=h.start(read_connections=2,read_execution_slots=1)
        for name,args in [('memory_capabilities',{}),('memory_search',{'query':'synthetic'})]:
            with closing(http.client.HTTPConnection('127.0.0.1',h.port,timeout=5)) as connection:
                connection.request('POST','/v1/tools/call',json.dumps({'name':name,'arguments':{'scope_id':h.f.scope,**args}}),
                    {'Content-Type':'application/json','Authorization':'Bearer '+h.token})
                response=connection.getresponse();body=json.loads(response.read());self.assertEqual(response.status,200)
                if name=='memory_capabilities':
                    self.assertEqual(body['result']['read_runtime']['connection_limit'],2)
                    self.assertEqual(body['result']['read_runtime']['execution_limit'],1)
                else:self.assertEqual(body['result']['items'],[])
        child.send_signal(signal.SIGTERM);h.stopped(child)
