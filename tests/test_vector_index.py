"""Persistent vector correctness using an explicitly synthetic semantic fixture."""
import json
import unittest
from test_retrieval import RetrievalTests
from test_model_transport import configuration
from seraph_platform import PlatformStore, PlatformError
from seraph_platform.models import ModelConfiguration
from seraph_platform.vectors import VectorIndex
from seraph_platform.review import KnowledgeReview


class FixtureTransport:
    def __init__(self): self.calls=0;self.hook=None
    def embedding(self,values,*,texts):
        self.calls+=1
        if self.hook: self.hook()
        return [[1.,0.] if any(word in t for word in ('dog','puppy')) else [0.,1.] for t in texts]


class VectorTests(RetrievalTests):
    def setUp(self):
        super().setUp()
        self.model=ModelConfiguration(self.store)
        self.values=configuration()
        self.model.configure(self.admin,self.scope,values=self.values,expected_revision=0,reason='Synthetic fixture',operation_id='model')
        self.transport=FixtureTransport();self.index=VectorIndex(self.store,transport=self.transport)
        self.dog,self.source=self.add('dog companion')
        self.cat,_=self.add('cat companion')

    def build(self,fact=None,operation='vector',**kwargs):
        values=dict(expected_assertion_revision=1,expected_model_revision=1,operation_id=operation)
        values.update(kwargs)
        return self.index.build(self.admin,self.scope,(fact or self.dog)['assertion_id'],**values)

    def test_vectors_persist_and_retry_does_not_call_provider_again(self):
        result=self.build();self.assertEqual(result,self.build())
        self.assertEqual(self.transport.calls,1)
        self.build(operation='another-operation')
        self.assertEqual(self.transport.calls,1)
        other=PlatformStore(self.store.path)
        try:
            result=VectorIndex(other,transport=self.transport).search(self.agent,self.scope,query='puppy')
            self.assertEqual(result['items'][0]['assertion_id'],self.dog['assertion_id'])
            self.assertEqual(result['unindexed'],1)
        finally: other.close()

    def test_semantic_ranking_and_review_filter_share_lexical_guards(self):
        self.build();self.build(self.cat,operation='cat-vector')
        self.assertEqual(self.search('puppy')['total'],0)
        result=self.index.search(self.agent,self.scope,query='puppy')
        self.assertEqual(result['items'][0]['assertion_id'],self.dog['assertion_id'])
        KnowledgeReview(self.store).feedback(self.admin,self.scope,self.dog['assertion_id'],assertion_revision=1,kind='wrong',reason='Check',operation_id='wrong')
        result=self.index.search(self.agent,self.scope,query='puppy')
        self.assertEqual([r['assertion_id'] for r in result['items']],[self.cat['assertion_id']])

    def test_correction_and_model_generation_do_not_reuse_stale_vectors(self):
        self.build()
        self.store.revise_assertion(self.admin,self.scope,self.dog['assertion_id'],body={'text':'dog corrected'},source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Corrected',operation_id='correct')
        self.assertEqual(self.index.search(self.agent,self.scope,query='puppy')['total'],0)
        self.build(expected_assertion_revision=2,operation='new-vector')
        self.values['embedding']['model']='new-space'
        self.model.configure(self.admin,self.scope,values=self.values,expected_revision=1,reason='New space',operation_id='new-model')
        result=self.index.search(self.agent,self.scope,query='puppy')
        self.assertEqual(result['embedding_generation'],2)
        self.assertEqual(result['total'],0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertion_vectors').fetchone()[0],2)

    def test_model_change_during_network_call_rejects_commit(self):
        other=PlatformStore(self.store.path)
        self.addCleanup(other.close)
        def change():
            self.values['language']['model']='changed'
            ModelConfiguration(other).configure(self.admin,self.scope,values=self.values,expected_revision=1,reason='Changed',operation_id='change-during-call')
        self.transport.hook=change
        with self.assertRaises(PlatformError): self.build()
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertion_vectors').fetchone()[0],0)
        self.assertFalse(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id='vector'").fetchone())

    def test_revocation_during_call_and_unauthorized_query_do_not_leak(self):
        before=self.transport.calls
        private=self.store.create_scope(self.admin,'Other scope')
        with self.assertRaises(PlatformError): self.index.search(self.agent,private,query='private')
        self.assertEqual(self.transport.calls,before)
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write'])
        self.transport.hook=lambda:self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read'])
        with self.assertRaises(PlatformError): self.index.build(self.agent,self.scope,self.dog['assertion_id'],expected_assertion_revision=1,expected_model_revision=1,operation_id='revoked-build')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM assertion_vectors').fetchone()[0],0)

    def test_accepted_old_revision_can_be_indexed_without_current_candidate_leak(self):
        self.store.accept(self.admin,self.scope,self.dog['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Accepted',operation_id='accept')
        self.store.revise_assertion(self.admin,self.scope,self.dog['assertion_id'],body={'text':'cat proposed'},source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Candidate',operation_id='candidate')
        self.build(expected_assertion_revision=2,assertion_revision=1)
        result=self.index.search(self.agent,self.scope,query='puppy',layer='L3')
        self.assertEqual((result['items'][0]['revision'],result['items'][0]['current_revision']),(1,2))
        self.assertEqual(self.index.search(self.agent,self.scope,query='puppy')['total'],0)

    def test_old_l3_review_hold_survives_reviewing_a_new_candidate(self):
        self.store.accept(self.admin,self.scope,self.dog['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Accepted',operation_id='accept-old')
        self.build()
        review=KnowledgeReview(self.store)
        review.feedback(self.admin,self.scope,self.dog['assertion_id'],assertion_revision=1,kind='wrong',reason='Old error',operation_id='wrong-old')
        self.store.revise_assertion(self.admin,self.scope,self.dog['assertion_id'],body={'text':'dog corrected'},source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Corrected',operation_id='new-candidate')
        review.assess(self.admin,self.scope,self.dog['assertion_id'],assertion_revision=2,expected_review_revision=1,status='verified',confidence=.9,evidence=[{'source_id':self.source['source_id'],'source_revision':1}],reason='New evidence',operation_id='new-review')
        self.assertEqual(self.index.search(self.agent,self.scope,query='puppy',layer='L3')['total'],0)
        self.assertEqual(self.search('dog',layer='L3')['total'],0)
        with self.assertRaises(PlatformError) as exc:
            self.store.accept(self.admin,self.scope,self.dog['assertion_id'],assertion_revision=1,expected_assertion_revision=2,expected_acceptance_revision=1,reason='Old retry',operation_id='old-reaccept')
        self.assertEqual(exc.exception.code,'REVIEW_REQUIRED')

    def test_invalid_vectors_never_commit_and_stored_vectors_are_immutable(self):
        import sqlite3
        from seraph_platform.vectors import unit_vector
        for vector in ([0.,0.],[float('nan'),1.],[True,1.],[10**1000,1.]):
            with self.assertRaises(PlatformError): unit_vector(vector,2)
        self.build()
        with self.assertRaises(sqlite3.IntegrityError):
            with self.store.transaction(): self.store.db.execute('DELETE FROM assertion_vectors')

    def test_credential_marked_input_and_query_never_reach_provider(self):
        fact,_=self.add('password: synthetic-never-send')
        for action in (lambda:self.build(fact,operation='protected-vector'),lambda:self.index.search(self.agent,self.scope,query='token: synthetic-never-send')):
            with self.assertRaises(PlatformError) as caught:action()
            self.assertEqual(caught.exception.code,'CREDENTIAL_CONTENT')
        self.assertEqual(self.transport.calls,0)

    def test_withdrawn_or_stale_only_evidence_never_reaches_provider(self):
        from seraph_platform.trust import EvidenceTrust
        EvidenceTrust(self.store).source_attest(self.admin,self.scope,self.source['source_id'],source_revision=1,expected_attestation_revision=0,status='retracted',origin_family='fixture',origin_ref='fixture:source',reason='Withdraw',operation_id='withdraw-vector-source')
        with self.assertRaises(PlatformError) as caught:self.build()
        self.assertEqual(caught.exception.code,'SOURCE_REVIEW_REQUIRED');self.assertEqual(self.transport.calls,0)

    def test_withdrawal_during_provider_request_cannot_commit_vector(self):
        from seraph_platform.trust import EvidenceTrust
        self.transport.hook=lambda:EvidenceTrust(self.store).source_attest(self.admin,self.scope,self.source['source_id'],source_revision=1,expected_attestation_revision=0,status='retracted',origin_family='fixture',origin_ref='fixture:source',reason='Withdraw in flight',operation_id='withdraw-in-flight')
        with self.assertRaises(PlatformError) as caught:self.build()
        self.assertEqual(caught.exception.code,'SOURCE_REVIEW_REQUIRED')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertion_vectors').fetchone()[0],0)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(VectorTests(name) for name in (
        'test_credential_marked_input_and_query_never_reach_provider',
        'test_withdrawn_or_stale_only_evidence_never_reaches_provider',
        'test_withdrawal_during_provider_request_cannot_commit_vector',
        'test_vectors_persist_and_retry_does_not_call_provider_again',
        'test_semantic_ranking_and_review_filter_share_lexical_guards',
        'test_correction_and_model_generation_do_not_reuse_stale_vectors',
        'test_model_change_during_network_call_rejects_commit',
        'test_revocation_during_call_and_unauthorized_query_do_not_leak',
        'test_accepted_old_revision_can_be_indexed_without_current_candidate_leak',
        'test_old_l3_review_hold_survives_reviewing_a_new_candidate',
        'test_invalid_vectors_never_commit_and_stored_vectors_are_immutable'))
