"""Model egress precedes independent authorized WAL read snapshots."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import hashlib
from threading import Event,Lock
import unittest
from unittest.mock import patch
from test_vector_index import VectorTests
from seraph_platform import PlatformError
from seraph_platform.models import ModelConfiguration
from seraph_platform.read_pool import ReadServicePool
from seraph_platform.service import Credential,ToolService
from seraph_platform.vectors import VectorIndex


class SemanticReadPoolTests(unittest.TestCase):
    def setUp(self):
        self.f=VectorTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        f=self.f;f.build();f.build(f.cat,operation='cat-vector')
        for number,fact in enumerate((f.dog,f.cat)):
            f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,
                           expected_assertion_revision=1,expected_acceptance_revision=0,
                           reason='Synthetic fixture',operation_id='accept-'+str(number))
        self.credential=Credential(hashlib.sha256(b'synthetic-local-read').hexdigest(),f.agent.principal_id,
                                   frozenset({f.scope}),f.store.clock()+300,frozenset({'read'}))
        self.service=ToolService(f.store,[self.credential],model_transport=f.transport,read_connections=2,staged_semantic_reads=True)
        self.addCleanup(lambda:self.service.read_pool.close())
        self.writer=ThreadPoolExecutor(max_workers=1)
        self.addCleanup(self.writer.shutdown)

    def external(self,action):
        # A real independent host write, not an admin action under the
        # requesting Agent's read-only delegation ceiling.
        return lambda:self.writer.submit(action).result(timeout=3)

    def read(self,*,hybrid=True,layer='L2',**changes):
        args={'scope_id':self.f.scope,'query':'dog','layer':layer}
        if hybrid:args.update(use_semantic=True,candidate_limit=50)
        args.update(changes)
        return self.service.call(self.credential,'memory_hybrid_search' if hybrid else 'memory_semantic_search',args)

    def test_default_remains_primary_and_gate_requires_connections(self):
        f=self.f
        reference=ToolService(f.store,[self.credential],model_transport=f.transport,read_connections=1)
        try:
            self.assertFalse(reference.staged_semantic_reads)
            with patch.object(reference.read_pool,'call_semantic',side_effect=AssertionError('Default must not stage reads')):
                value=reference.call(self.credential,'memory_semantic_search',{'scope_id':f.scope,'query':'dog'})
            self.assertEqual(value,f.index.search(f.agent,f.scope,query='dog'))
            self.assertEqual(reference.read_pool._idle,[])
        finally:reference.read_pool.close()
        with self.assertRaises(ValueError):ToolService(f.store,[],staged_semantic_reads=True)

    def error(self,code,action):
        with self.assertRaises(PlatformError) as result:action()
        self.assertEqual(result.exception.code,code)

    def test_provider_has_no_transaction_or_reader_and_results_equal_primary(self):
        f=self.f;pool=self.service.read_pool;before=f.store.db.total_changes
        def hook():
            self.assertFalse(f.store.db.in_transaction)
            self.assertEqual(pool._idle,[])
        f.transport.hook=hook
        value=self.read();f.transport.hook=None
        self.assertEqual(value,f.index.hybrid_search(f.agent,f.scope,query='dog',use_semantic=True))
        self.assertEqual(len(pool._idle),1)
        reader,service=pool._idle[0]
        self.assertIsNot(reader,f.store);self.assertIsNot(service.vectors,f.index)
        self.assertEqual(reader.db.total_changes,0);self.assertEqual(f.store.db.total_changes,before)
        for layer in ('L2','L3'):
            self.assertEqual(self.read(hybrid=False,layer=layer),f.index.search(f.agent,f.scope,query='dog',layer=layer))
            self.assertEqual(self.read(layer=layer),f.index.hybrid_search(f.agent,f.scope,query='dog',layer=layer,use_semantic=True))

    def test_full_admission_rejects_before_model_and_recovers(self):
        f=self.f;pool=self.service.read_pool;calls=f.transport.calls
        with pool.lease(),pool.lease():self.error('SERVER_BUSY',self.read)
        self.assertEqual(f.transport.calls,calls)
        self.assertEqual(self.read()['eligible'],2)

    def test_provider_failure_releases_admission_without_retry(self):
        f=self.f;calls=f.transport.calls
        def fail():raise PlatformError('MODEL_UNAVAILABLE','Synthetic unavailable provider')
        f.transport.hook=fail;self.error('MODEL_UNAVAILABLE',self.read)
        self.assertEqual(f.transport.calls,calls+1);self.assertEqual(self.service.read_pool._idle,[])
        f.transport.hook=None;self.assertEqual(self.read()['eligible'],2)

    def test_revocation_and_credential_expiry_after_model_are_rechecked(self):
        f=self.f
        f.transport.hook=self.external(lambda:f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[]))
        self.error('NOT_FOUND',self.read)
        f.transport.hook=None;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read'])
        self.assertEqual(self.read()['eligible'],2)
        f.transport.hook=lambda:setattr(f.store,'clock',lambda:1800001000)
        self.error('UNAUTHENTICATED',self.read)
        f.transport.hook=None;f.store.clock=lambda:1800000000
        self.assertEqual(self.read()['eligible'],2)

    def test_model_and_source_changes_during_provider_are_not_cached(self):
        f=self.f
        def change_model():
            f.values['language']['model']='changed'
            ModelConfiguration(f.store).configure(f.admin,f.scope,values=f.values,expected_revision=1,
                reason='Synthetic concurrent change',operation_id='change-model')
        f.transport.hook=self.external(change_model);self.error('REVISION_CONFLICT',self.read)
        f.transport.hook=self.external(lambda:f.store.record_source(f.admin,f.scope,system='test',external_id='1',
            content='Synthetic changed evidence',expected_revision=1,operation_id='change-source'))
        value=self.read();f.transport.hook=None
        self.assertEqual([item['assertion_id'] for item in value['items']],[f.cat['assertion_id']])

    def test_waiting_execution_slot_rechecks_live_grants(self):
        f=self.f;self.service.read_pool.close()
        pool=self.service.read_pool=ReadServicePool(self.service,2,execution_slots=1)
        ready=Event();f.transport.hook=ready.set
        with ThreadPoolExecutor(max_workers=1) as executor:
            with pool.lease():
                pending=executor.submit(self.read)
                self.assertTrue(ready.wait(3))
                f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
            self.error('NOT_FOUND',pending.result)
        f.transport.hook=None;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read'])
        self.assertEqual(self.read()['eligible'],2)

    def test_two_snapshots_overlap_writer_then_new_reads_see_source_change(self):
        f=self.f;ready=Event();release=Event();guard=Lock();readers=set()
        native=VectorIndex._finish_search
        def hold(index,*args,**kwargs):
            result=native(index,*args,**kwargs)
            if index.store._reader:
                with guard:
                    readers.add(id(index.store))
                    if len(readers)==2:ready.set()
                if not release.wait(4):raise RuntimeError('Synthetic read gate timed out')
            return result
        expected={layer:self.read(layer=layer) for layer in ('L2','L3')}
        with patch.object(VectorIndex,'_finish_search',hold),ThreadPoolExecutor(max_workers=2) as executor:
            futures={layer:executor.submit(self.read,layer=layer) for layer in ('L2','L3')}
            try:
                self.assertTrue(ready.wait(3),'Independent semantic read snapshots did not overlap')
                f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='Concurrent source update',
                                      expected_revision=1,operation_id='concurrent-source')
            finally:release.set()
            for layer,pending in futures.items():self.assertEqual(pending.result(),expected[layer])
        self.assertEqual(len(readers),2)
        for layer in ('L2','L3'):
            self.assertEqual([item['assertion_id'] for item in self.read(layer=layer)['items']],[f.cat['assertion_id']])
        self.assertTrue(all(reader.db.total_changes==0 for reader,_ in self.service.read_pool._idle))

    def test_prepared_input_conveys_no_identity_or_model_authority(self):
        f=self.f;prepared=f.index._prepare_search(f.agent,f.scope,query='dog')
        self.error('INPUT_INVALID',lambda:f.index._finish_search(f.admin,prepared))
        self.error('REVISION_CONFLICT',lambda:f.index._finish_search(f.agent,replace(prepared,embedding_generation=2)))
        private=f.store.create_scope(f.admin,'Other synthetic scope')
        self.error('NOT_FOUND',lambda:f.index._finish_search(f.agent,replace(prepared,scope_id=private)))


def load_tests(loader,tests,pattern):
    return loader.loadTestsFromTestCase(SemanticReadPoolTests)
