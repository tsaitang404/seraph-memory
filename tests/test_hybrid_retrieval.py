"""Rank fusion shares exact lexical/semantic guards; synthetic embeddings only."""
import unittest
import test_vector_index as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.vectors import VectorIndex
from seraph_platform.models import ModelConfiguration
from seraph_platform.review import KnowledgeReview

class HybridTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.VectorTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def search(self,**changes):
        args=dict(query='dog',use_semantic=True);args.update(changes)
        return self.f.index.hybrid_search(self.f.agent,self.f.scope,**args)
    def build(self):self.f.build();self.f.build(self.f.cat,operation='cat-vector')
    def test_default_lexical_does_not_need_model_or_call_provider(self):
        f=self.f;before=f.store.db.total_changes;calls=f.transport.calls
        result=VectorIndex(f.store).hybrid_search(f.agent,f.scope,query='dog')
        self.assertEqual(result['method'],'lexical');self.assertFalse(result['model_called']);self.assertEqual(result['items'][0]['assertion_id'],f.dog['assertion_id'])
        self.assertEqual(result['pagination_tool'],'memory_search');self.assertEqual(f.transport.calls,calls);self.assertEqual(f.store.db.total_changes,before)
        self.assertEqual(VectorIndex(f.store).hybrid_search(f.agent,f.scope,query='dog',limit=100)['total'],1)
    def test_fusion_deduplicates_exact_versions_and_preserves_unknown_confidence(self):
        self.build();f=self.f;calls=f.transport.calls;before=f.store.db.total_changes;result=self.search()
        self.assertEqual(result['method'],'reciprocal_rank_fusion');self.assertEqual(f.transport.calls,calls+1)
        dog=result['items'][0];self.assertEqual(dog['assertion_id'],f.dog['assertion_id']);self.assertAlmostEqual(dog['score'],2/61)
        self.assertEqual(dog['retrieval']['lexical']['rank'],1);self.assertEqual(dog['retrieval']['semantic']['rank'],1)
        self.assertIsNone(dog['confidence']);self.assertFalse(result['score_is_confidence']);self.assertFalse(result['complete_recall'])
        self.assertEqual(len({(r['assertion_id'],r['revision']) for r in result['items']}),len(result['items']));self.assertEqual(f.store.db.total_changes,before)
    def test_semantic_only_synonym_and_unindexed_lexical_candidate_have_explicit_coverage(self):
        f=self.f;f.build();result=self.search(query='puppy')
        self.assertEqual(result['lexical_total'],0);self.assertEqual(result['items'][0]['assertion_id'],f.dog['assertion_id']);self.assertEqual(result['unindexed'],1)
        result=self.search(query='cat');self.assertIn(f.cat['assertion_id'],[r['assertion_id'] for r in result['items']]);self.assertEqual(result['lexical_total'],1);self.assertEqual(result['semantic_total'],1)
    def test_truncation_totals_do_not_claim_complete_scope_recall(self):
        self.build();result=self.search(query='companion',limit=1,candidate_limit=1)
        self.assertTrue(result['candidates_truncated']);self.assertEqual(result['lexical_total'],2);self.assertEqual(result['semantic_total'],2)
        self.assertEqual(result['total_kind'],'ranked_candidate_union');self.assertLessEqual(result['total'],2);self.assertEqual(len(result['items']),1)
    def test_disabled_model_does_not_silently_fall_back_to_lexical(self):
        f=self.f
        with self.assertRaises(PlatformError) as error:VectorIndex(f.store).hybrid_search(f.agent,f.scope,query='dog',use_semantic=True)
        self.assertEqual(error.exception.code,'MODEL_DISABLED')
        self.assertEqual(VectorIndex(f.store).hybrid_search(f.agent,f.scope,query='dog')['method'],'lexical')
    def test_review_hold_and_stale_source_filter_both_rankings(self):
        self.build();f=self.f;KnowledgeReview(f.store).feedback(f.admin,f.scope,f.dog['assertion_id'],assertion_revision=1,kind='uncertain',reason='Synthetic hold',operation_id='hybrid-hold')
        self.assertNotIn(f.dog['assertion_id'],[r['assertion_id'] for r in self.search()['items']])
        f.store.record_source(f.admin,f.scope,system='test',external_id='2',content='Changed cat source',expected_revision=1,operation_id='hybrid-source')
        self.assertEqual(self.search()['items'],[])
    def test_provider_call_is_outside_transaction_and_post_call_source_eligibility_is_current(self):
        self.build();f=self.f;other=PlatformStore(f.store.path,clock=f.store.clock);self.addCleanup(other.close)
        f.transport.hook=lambda:other.record_source(f.admin,f.scope,system='test',external_id='1',content='Changed dog source',expected_revision=1,operation_id='hybrid-concurrent-source')
        result=self.search();self.assertNotIn(f.dog['assertion_id'],[r['assertion_id'] for r in result['items']]);self.assertEqual(result['eligible'],1)
    def test_model_change_and_permission_revocation_during_provider_call_reject_result(self):
        f=self.f;self.build();values=f.values.copy();values={**values,'language':{**values['language'],'model':'changed-model'}}
        f.transport.hook=lambda:ModelConfiguration(f.store).configure(f.admin,f.scope,values=values,expected_revision=1,reason='Synthetic change',operation_id='hybrid-model-change')
        with self.assertRaises(PlatformError) as error:self.search()
        self.assertEqual(error.exception.code,'REVISION_CONFLICT')
        f.transport.hook=lambda:f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
        with self.assertRaises(PlatformError):self.search()
    def test_l3_accepted_old_version_and_current_l2_remain_separate(self):
        f=self.f;f.build();f.store.accept(f.admin,f.scope,f.dog['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic accepted original',operation_id='hybrid-accept')
        f.store.revise_assertion(f.admin,f.scope,f.dog['assertion_id'],body={'text':'dog revised candidate'},source_id=f.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic new draft',operation_id='hybrid-draft')
        f.build(expected_assertion_revision=2,operation='hybrid-new-vector')
        self.assertEqual(self.search(layer='L3')['items'][0]['revision'],1);self.assertEqual(self.search(layer='L2')['items'][0]['revision'],2)
    def test_strict_parameters_and_credentials_reject_before_provider(self):
        f=self.f;calls=f.transport.calls
        for changes in [{'use_semantic':'yes'},{'candidate_limit':True},{'candidate_limit':101},{'limit':2,'candidate_limit':1},{'limit':True},{'query':'password=synthetic-only'},{'min_confidence':float('nan')}]:
            with self.assertRaises(PlatformError):self.search(**changes)
        self.assertEqual(f.transport.calls,calls)
    def test_real_authenticated_api_exposes_opt_in_schema_and_preserves_read_only_behavior(self):
        import hashlib,secrets,threading
        from seraph_platform.service import ToolService,Credential,local_server
        from seraph_platform.client import PlatformClient
        self.build();f=self.f;token=secrets.token_urlsafe(32)
        service=ToolService(f.store,[Credential(hashlib.sha256(token.encode()).hexdigest(),f.agent.principal_id,frozenset({f.scope}),f.store.clock()+300)],model_transport=f.transport)
        server=local_server(service);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            client=PlatformClient('http://127.0.0.1:'+str(server.server_port),f.scope,'secret://hybrid-fixture',lambda _:token)
            descriptor=next(v for v in client.tools()['tools'] if v['name']=='memory_hybrid_search')
            self.assertEqual(descriptor['inputSchema']['properties']['use_semantic']['type'],'boolean')
            self.assertEqual(descriptor['inputSchema']['properties']['candidate_limit']['maximum'],100)
            calls=f.transport.calls;before=f.store.db.total_changes
            self.assertFalse(client.call('memory_hybrid_search',{'query':'dog'})['model_called']);self.assertEqual(f.transport.calls,calls)
            result=client.call('memory_hybrid_search',{'query':'dog','use_semantic':True})
            self.assertEqual(result['items'][0]['assertion_id'],f.dog['assertion_id']);self.assertTrue(result['model_called']);self.assertEqual(f.store.db.total_changes,before)
        finally:server.shutdown();thread.join();server.server_close()

    def test_provider_failure_and_other_scope_never_return_partial_fusion(self):
        f=self.f;self.build();calls=f.transport.calls;private=f.store.create_scope(f.admin,'Other synthetic scope')
        with self.assertRaises(PlatformError):f.index.hybrid_search(f.agent,private,query='private',use_semantic=True)
        self.assertEqual(f.transport.calls,calls)
        def fail():raise PlatformError('MODEL_UNAVAILABLE','Synthetic unavailable provider')
        f.transport.hook=fail
        with self.assertRaises(PlatformError) as error:self.search()
        self.assertEqual(error.exception.code,'MODEL_UNAVAILABLE')
        self.assertFalse(self.search(use_semantic=False)['model_called'])
    def test_confidence_threshold_is_shared_without_becoming_rank_score(self):
        f=self.f;self.build()
        KnowledgeReview(f.store).assess(f.admin,f.scope,f.dog['assertion_id'],assertion_revision=1,expected_review_revision=0,status='verified',confidence=.8,evidence=[{'source_id':f.source['source_id'],'source_revision':1}],reason='Synthetic explicit assessment',operation_id='hybrid-assess')
        result=self.search(min_confidence=.75);self.assertEqual(len(result['items']),1);self.assertEqual(result['items'][0]['confidence'],.8)
        self.assertNotEqual(result['items'][0]['score'],.8);self.assertEqual(self.search(min_confidence=.9)['items'],[])
    def test_authorized_unconfigured_scope_supports_default_lexical_only(self):
        f=self.f;scope=f.store.create_scope(f.admin,'Unconfigured synthetic scope');f.store.set_grants(f.admin,f.agent.principal_id,scope,['read'])
        source=f.store.record_source(f.admin,scope,system='fixture',external_id='unconfigured',content='dog without model configuration',operation_id='unconfigured-source')
        f.store.create_assertion(f.admin,scope,body={'text':'dog without model configuration'},source_id=source['source_id'],source_revision=1,operation_id='unconfigured-fact')
        calls=f.transport.calls;result=f.index.hybrid_search(f.agent,scope,query='dog');self.assertEqual(result['total'],1);self.assertFalse(result['model_called'])
        with self.assertRaises(PlatformError) as error:f.index.hybrid_search(f.agent,scope,query='dog',use_semantic=True)
        self.assertEqual(error.exception.code,'MODEL_UNCONFIGURED');self.assertEqual(f.transport.calls,calls)

    def test_enclosing_transaction_cannot_hold_the_database_lock_across_embedding(self):
        f=self.f;calls=f.transport.calls
        with f.store.transaction():
            with self.assertRaises(PlatformError) as error:self.search()
            self.assertEqual(error.exception.code,'MODEL_TRANSACTION')
            self.assertFalse(self.search(use_semantic=False)['model_called'])
        self.assertEqual(f.transport.calls,calls)
