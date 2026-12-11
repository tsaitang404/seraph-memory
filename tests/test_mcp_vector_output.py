"""Authenticated vector output contracts with synthetic embeddings only."""
import copy,hashlib,http.client,json,secrets,threading,unittest
import test_vector_index as fixtures
from seraph_platform import PlatformError
from seraph_platform.core import encode
from seraph_platform.service import ToolService,Credential,local_server
from seraph_platform.tool_outputs import validate,metadata


class VectorOutputTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.VectorTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        f=self.f;self.token=secrets.token_urlsafe(32)
        self.service=ToolService(f.store,[Credential(hashlib.sha256(self.token.encode()).hexdigest(),f.agent.principal_id,
            frozenset({f.scope}),f.store.clock()+300)],model_transport=f.transport)
        self.server=local_server(self.service);self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);self.thread.start()
        self.addCleanup(self.close)
    def close(self):self.server.shutdown();self.thread.join();self.server.server_close()
    def call(self,name,**args):
        version=args.pop('version','2025-11-25');raw=args.pop('_raw',False)
        request=dict(jsonrpc='2.0',id=1,method='tools/call',params=dict(name=name,arguments=dict(scope_id=self.f.scope,**args)))
        conn=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)
        try:
            conn.request('POST','/mcp',encode(request),{'Authorization':'Bearer '+self.token,'Content-Type':'application/json',
                'MCP-Protocol-Version':version,'Accept':'application/json, text/event-stream'})
            response=conn.getresponse();self.assertEqual(response.status,200);result=json.loads(response.read())['result']

            if raw:return result
            self.assertFalse(result['isError'],result);value=json.loads(result['content'][0]['text'])
            if version=='2025-03-26':self.assertNotIn('structuredContent',result)
            else:self.assertEqual(value,result['structuredContent'])
            return value
        finally:conn.close()
    def test_default_lexical_branch_is_structured_without_model_call(self):
        before=self.f.transport.calls;changes=self.f.store.db.total_changes
        value=self.call('memory_hybrid_search',query='companion',limit=1)
        self.assertEqual(value['method'],'lexical');self.assertIsNotNone(value['next_cursor'])
        self.assertFalse(value['model_called']);self.assertEqual(self.f.transport.calls,before)
        self.assertEqual(self.f.store.db.total_changes,changes)
        self.assertTrue(metadata('memory_hybrid_search')['annotations']['openWorldHint'])
        self.call('memory_hybrid_search',query='dog',version='2025-03-26')
    def test_semantic_coverage_and_scores_preserve_unknown_confidence(self):
        self.f.build();before=self.f.store.db.total_changes
        value=self.call('memory_semantic_search',query='puppy')
        self.assertEqual((value['eligible'],value['total'],value['unindexed']),(2,1,1))
        self.assertIsNone(value['items'][0]['confidence']);self.assertEqual(value['items'][0]['score'],1.)
        self.assertEqual(self.f.store.db.total_changes,before)
        for change in ({'unindexed':0},{'eligible':0}):
            bad=copy.deepcopy(value);bad.update(change)
            with self.assertRaises(PlatformError):validate('memory_semantic_search',bad)
    def test_fusion_components_and_truncation_have_exact_rank_totals(self):
        self.f.build();self.f.build(self.f.cat,operation='cat-vector')
        value=self.call('memory_hybrid_search',query='companion',use_semantic=True,limit=1,candidate_limit=1)
        self.assertTrue(value['candidates_truncated']);self.assertFalse(value['complete_recall'])
        for row in value['items']:
            self.assertEqual(row['score'],sum(1/(60+c['rank']) for c in row['retrieval'].values()))
        for change in ({'semantic_total':0},{'candidates_truncated':False},{'score_is_confidence':True}):
            bad=copy.deepcopy(value);bad.update(change)
            with self.assertRaises(PlatformError):validate('memory_hybrid_search',bad)
        bad=copy.deepcopy(value);bad['items'][0]['score']+=.001
        with self.assertRaises(PlatformError):validate('memory_hybrid_search',bad)
    def test_l3_vectors_keep_old_accepted_revision_separate_from_l2(self):
        f=self.f;f.build();f.store.accept(f.admin,f.scope,f.dog['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='accepted-output')
        f.store.revise_assertion(f.admin,f.scope,f.dog['assertion_id'],body={'text':'dog new candidate'},source_id=f.source['source_id'],
            source_revision=1,expected_revision=1,reason='Synthetic',operation_id='revise-output')
        value=self.call('memory_semantic_search',query='puppy',layer='L3');row=value['items'][0]
        self.assertEqual((row['revision'],row['current_revision']),(1,2));self.assertEqual(row['body']['text'],'dog companion')
        self.assertEqual(self.call('memory_semantic_search',query='puppy',layer='L2')['total'],0)
    def test_result_cannot_claim_different_scope_or_semantic_switch(self):
        value=self.call('memory_hybrid_search',query='dog')
        for arguments in (dict(scope_id='other',query='dog'),dict(scope_id=self.f.scope,query='dog',use_semantic=True)):
            with self.assertRaises(PlatformError):validate('memory_hybrid_search',value,arguments=arguments)

    def test_native_alias_warning_survives_semantic_and_fusion_wire_results(self):
        from seraph_platform.entity_redirects import EntityRedirects
        f=self.f;ids=[]
        for n in range(2):
            ids.append(f.store.create_entity(f.admin,f.scope,namespace='vector-output',external_key=str(n),
                type_key='host',name='Synthetic',operation_id='vector-output-'+str(n))['entity_id'])
        claim,_=f.add('dog endpoint memory',subject_id=ids[0],predicate='state',object_value={'type':'string','value':'on'})
        f.build(claim,operation='endpoint-vector')
        with f.store.transaction():
            EntityRedirects(f.store)._append_in_transaction(f.admin,f.scope,source_id=ids[0],target_id=ids[1],state='active',
                expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic',operation_id='endpoint-redirect')
        for name,args in [('memory_semantic_search',{}),('memory_hybrid_search',dict(use_semantic=True))]:
            value=self.call(name,query='dog',**args)
            row=next(r for r in value['items'] if r['assertion_id']==claim['assertion_id'])
            self.assertEqual(row['body']['subject_id'],ids[0]);self.assertTrue(row['requires_identity_review'])
            self.assertEqual(row['entity_resolution']['endpoints']['subject_id']['canonical_id'],ids[1])

    def test_provider_failure_and_contract_failure_never_return_partial_data(self):
        self.f.build()
        def fail():raise PlatformError('MODEL_UNAVAILABLE','Synthetic failure')
        self.f.transport.hook=fail
        result=self.call('memory_hybrid_search',query='dog',use_semantic=True,_raw=True)
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'MODEL_UNAVAILABLE');self.f.transport.hook=None
        method,description=self.service.tools['memory_semantic_search']
        def damaged(*args,**kwargs):
            value=method(*args,**kwargs);value['unindexed']=1000;return value
        self.service.tools['memory_semantic_search']=(damaged,description)
        result=self.call('memory_semantic_search',query='dog',_raw=True)
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')

    def test_descriptors_publish_closed_versioned_branches_and_independent_copies(self):
        descriptors={r['name']:r for r in self.service.descriptors()}
        for name in ('memory_semantic_search','memory_hybrid_search'):
            schema=descriptors[name]['outputSchema'];self.assertEqual(schema['type'],'object')
            for branch in schema.get('anyOf',[schema]):self.assertFalse(branch['additionalProperties'])
            self.assertTrue(descriptors[name]['annotations']['openWorldHint'])
            schema.clear();self.assertTrue(metadata(name)['outputSchema'])
