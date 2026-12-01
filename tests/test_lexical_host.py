"""Host opt-in across real tool HTTP search and scoped context, no providers."""
import threading,unittest
from unittest.mock import patch
import test_platform_service as fixtures
from seraph_platform import PlatformError
from seraph_platform.service import ToolService,Credential,local_server
from seraph_platform.lexical_canonical import CanonicalLexicalIndex

class LexicalHostTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ServiceTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        h=self.h;h.stop();credentials=h.service.credentials
        h.service=ToolService(h.store,credentials,lexical_index_enabled=True)
        h.server=local_server(h.service);h.thread=threading.Thread(target=h.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);h.thread.start()
        self.reference=ToolService(h.store,credentials);self.counter=0
        self.fact,self.source=self.add('unique-needle original')
        for _ in range(20):self.add('unrelated observation')
        self.add('private-only-observation',scope=h.private)
        h.store.accept(h.owner,h.scope,self.fact['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic accepted original',operation_id='accept')
        self.index=CanonicalLexicalIndex(h.store);self.index.rebuild()
    def add(self,text,*,scope=None):
        h=self.h;scope=h.scope if scope is None else scope;self.counter+=1
        source=h.store.record_source(h.owner,scope,system='synthetic',external_id=str(self.counter),content=text,operation_id='source-'+str(self.counter))
        return h.store.create_assertion(h.owner,scope,body={'text':text},source_id=source['source_id'],source_revision=1,operation_id='fact-'+str(self.counter)),source
    def compare(self,tool,**args):
        h=self.h;before=h.store.db.total_changes
        expected=self.reference.call(h.service.credentials[0],tool,{'scope_id':h.scope,**args})
        status,body=h.call(tool,**args);self.assertEqual(status,200);self.assertEqual(body['result'],expected)
        self.assertEqual(h.store.db.total_changes,before);return body['result']
    def test_default_and_invalid_switches_do_not_enable_or_mutate_index(self):
        h=self.h;before=h.store.db.total_changes
        default=ToolService(h.store,h.service.credentials)
        self.assertIsNone(default.lexical_index);self.assertIsNone(default.retrieval.candidate_index)
        for value in (1,'true',None):
            with self.assertRaises(ValueError):ToolService(h.store,h.service.credentials,lexical_index_enabled=value)
        enabled=ToolService(h.store,h.service.credentials,lexical_index_enabled=True)
        self.assertIs(enabled.vectors.retrieval.candidate_index,enabled.lexical_index)
        self.assertIs(enabled.memory_context.retrieval.candidate_index,enabled.lexical_index)
        self.assertEqual(h.store.db.total_changes,before)
    def test_real_http_search_hybrid_and_context_use_candidates_and_match_full_scan(self):
        h=self.h;api=h.service.lexical_index;original=api.candidates;seen=[]
        def narrowed(scope,query):
            result=original(scope,query);seen.append(result);return result
        with patch.object(api,'candidates',side_effect=narrowed) as candidates:
            self.assertEqual(self.compare('memory_search',query='unique-needle')['total'],1)
            self.assertEqual(self.compare('memory_hybrid_search',query='unique-needle')['total'],1)
            context=self.compare('memory_context_build',task='unique-needle')
            self.assertEqual(context['items'][0]['ref']['assertion_id'],self.fact['assertion_id'])
            self.assertEqual(candidates.call_count,3)
        self.assertEqual(seen,[{(self.fact['assertion_id'],1)}]*3)
    def test_accepted_old_l3_and_current_l2_stay_exact_after_rebuild(self):
        h=self.h;h.store.revise_assertion(h.owner,h.scope,self.fact['assertion_id'],body={'text':'replacement-needle candidate'},
            source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic current draft',operation_id='revise')
        self.index.rebuild()
        self.assertEqual(self.compare('memory_search',query='unique-needle',layer='L3')['items'][0]['revision'],1)
        self.assertEqual(self.compare('memory_search',query='replacement-needle',layer='L2')['items'][0]['revision'],2)
        self.assertEqual(self.compare('memory_search',query='unique-needle',layer='L2')['total'],0)
        self.compare('memory_hybrid_search',query='unique-needle',layer='L3')
        self.compare('memory_context_build',task='unique-needle',include_l2=True)
    def test_dirty_short_and_oversized_candidate_sets_fall_back_without_writes(self):
        h=self.h;self.add('new-needle observation')
        self.assertEqual(self.compare('memory_search',query='new-needle')['total'],1)
        self.add('commonword one');self.add('commonword two');self.index.rebuild()
        h.service.lexical_index.candidate_budget=1
        self.assertEqual(self.compare('memory_search',query='commonword')['total'],2)
        self.compare('memory_hybrid_search',query='un')
    def test_sqlite_fts_unavailable_falls_back_to_canonical_results(self):
        h=self.h
        with h.store.transaction():h.store.db.execute('DROP TABLE lexical_fts')
        self.assertEqual(self.compare('memory_search',query='unique-needle')['total'],1)
        self.compare('memory_context_build',task='unique-needle')
    def test_scopes_and_live_revocation_are_checked_before_index_access(self):
        h=self.h;self.assertEqual(self.compare('memory_search',query='private-only')['total'],0)
        with patch.object(h.service.lexical_index,'candidates',side_effect=AssertionError('Unauthorized index access')):
            self.assertEqual(h.call('memory_search',query='private-only',scope_id=h.private)[0],404)
            h.store.set_grants(h.owner,h.agent.principal_id,h.scope,[])
            self.assertEqual(h.call('memory_search',query='unique-needle')[0],404)
    def test_ready_candidates_do_not_bypass_changed_source(self):
        h=self.h;h.store.record_source(h.owner,h.scope,system='synthetic',external_id='1',content='Synthetic changed source',expected_revision=1,operation_id='changed-source')
        self.assertTrue(self.index.audit()['checkpoint_current'])
        self.assertEqual(self.compare('memory_search',query='unique-needle')['total'],0)
        self.assertEqual(self.compare('memory_hybrid_search',query='unique-needle')['total'],0)
    def test_runtime_status_does_not_claim_current_index_use_or_grant_authority(self):
        h=self.h;info=h.call('memory_capabilities')[1]['result']['retrieval_runtime']
        self.assertEqual(info,{'lexical_candidates_enabled':True,'fallback':'canonical_scan','does_not_grant_authority':True})
        owner=Credential('0'*64,h.owner.principal_id,frozenset({h.scope,h.private}),h.now+100)
        snapshot=h.service.call(owner,'lexical_maintenance_inspect',{'scope_id':h.private})
        self.assertTrue(snapshot['retrieval_enabled']);self.assertFalse(snapshot['worker_observed'])

class IndexedFusionTests(unittest.TestCase):
    def test_semantic_only_synonym_survives_indexed_lexical_zero_hits(self):
        import test_vector_index as fixtures
        from seraph_platform.vectors import VectorIndex
        f=fixtures.VectorTests();f.setUp();self.addCleanup(f.doCleanups)
        f.build();index=CanonicalLexicalIndex(f.store);index.rebuild()
        fast=VectorIndex(f.store,transport=f.transport,candidate_index=index)
        before=f.store.db.total_changes
        with patch.object(index,'candidates',wraps=index.candidates) as candidates:
            expected=f.index.hybrid_search(f.agent,f.scope,query='puppy',use_semantic=True)
            actual=fast.hybrid_search(f.agent,f.scope,query='puppy',use_semantic=True)
        self.assertEqual(actual,expected);self.assertEqual(actual['lexical_total'],0)
        self.assertIn(f.dog['assertion_id'],[row['assertion_id'] for row in actual['items']])
        self.assertEqual(candidates.call_count,1);self.assertEqual(f.store.db.total_changes,before)

class LexicalCLIOptInTests(unittest.TestCase):
    def test_real_service_cli_reports_flag_and_does_not_build_or_schedule(self):
        import http.client,json,signal,sqlite3
        from contextlib import closing
        import test_service_shutdown as fixtures
        h=fixtures.ServiceShutdownTests();h.setUp();self.addCleanup(h.doCleanups)
        for enabled in (False,True):
            child=h.start(lexical_index=enabled)
            with closing(http.client.HTTPConnection('127.0.0.1',h.port,timeout=5)) as connection:
                connection.request('POST','/v1/tools/call',json.dumps({'name':'memory_capabilities','arguments':{'scope_id':h.f.scope}}),
                    {'Content-Type':'application/json','Authorization':'Bearer '+h.token})
                response=connection.getresponse();value=json.loads(response.read());self.assertEqual(response.status,200)
                self.assertEqual(value['result']['retrieval_runtime']['lexical_candidates_enabled'],enabled)
            child.send_signal(signal.SIGTERM);h.stopped(child)
            with closing(sqlite3.connect(h.f.path)) as db:
                self.assertEqual(tuple(db.execute('SELECT state,normalization FROM lexical_index_meta').fetchone()),('building',''))
                self.assertEqual(db.execute('SELECT count(*) FROM lexical_documents').fetchone()[0],0)
                self.assertEqual(db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)

class LexicalWebEntryTests(unittest.TestCase):
    def test_web_serve_flag_reaches_authenticated_session_calls_without_building(self):
        import http.client,json
        from contextlib import closing
        import test_web_server as fixtures
        from seraph_platform import web_server
        h=fixtures.WebsiteTests();h.setUp();self.addCleanup(h.tearDown)
        def serve(server):
            thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
            def request(path,body=None,cookie=None,csrf=None):
                headers={'Host':'seraph.example','Content-Type':'application/json','Origin':'https://seraph.example'}
                if cookie:headers['Cookie']=cookie
                if csrf:headers['X-CSRF-Token']=csrf
                with closing(http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)) as connection:
                    connection.request('GET' if body is None else 'POST',path,body=None if body is None else json.dumps(body),headers=headers)
                    response=connection.getresponse();value=json.loads(response.read())
                    self.assertEqual(response.status,200)
                    return value,response.getheader('Set-Cookie')
            try:
                _,cookie=request('/auth/login',{'username':'admin','password':h.password});cookie=cookie.split(';')[0]
                session,_=request('/api/session',cookie=cookie)
                body,_=request('/api/call',{'name':'memory_capabilities','arguments':{'scope_id':h.scope}},cookie,session['csrf'])
                self.assertTrue(body['result']['retrieval_runtime']['lexical_candidates_enabled'])
                self.assertEqual(body['result']['read_runtime']['connection_limit'],2)
                result,_=request('/api/call',{'name':'memory_search','arguments':{'scope_id':h.scope,'query':'synthetic'}},cookie,session['csrf'])
                self.assertEqual(result['result']['items'],[])
            finally:server.shutdown();thread.join(timeout=5)
        with patch.object(web_server,'_serve_until_signal',side_effect=serve):
            result=web_server.main(['serve','--database',str(h.root/'knowledge.db'),'--accounts',str(h.root/'accounts.db'),
                '--origin','https://seraph.example','--port','0','--enable-lexical-index','--read-connections','2'])
        self.assertEqual(result,0)
        self.assertEqual(tuple(h.store.db.execute('SELECT state,normalization FROM lexical_index_meta').fetchone()),('building',''))
        self.assertEqual(h.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
