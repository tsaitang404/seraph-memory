"""Exact numeric reuse cannot stand in for canonical/live knowledge gates."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import fields,replace
import hashlib
import json
import math
import random
import sys
import unittest
from unittest.mock import patch
from test_vector_index import VectorTests
from seraph_platform import PlatformError
from seraph_platform.models import ModelConfiguration
from seraph_platform.service import Credential,ToolService
from seraph_platform.vectors import VectorIndex,unit_vector
from seraph_platform.vector_numeric_facts import VectorNumericFacts,_Fact


class NumericFactsTests(unittest.TestCase):
    key=('scope','assertion',1,1)

    def test_hit_view_is_readonly_bit_exact_and_survives_cache_release(self):
        cache=VectorNumericFacts();raw='[-0.0, 1e-300, -1e300]'
        expected=cache.vector(self.key,raw,3,unit_vector)
        actual=cache.vector(self.key,raw,3,unit_vector)
        self.assertEqual([v.hex() for v in actual],[v.hex() for v in expected])
        if sys.byteorder=='little':
            self.assertIsInstance(actual,memoryview)
            self.assertTrue(actual.readonly)
            self.assertIs(type(actual.obj),bytes)
            self.assertEqual(actual.nbytes,24)
            with self.assertRaises(TypeError):actual[0]=1.
        cache.clear()
        self.assertEqual([v.hex() for v in actual],[v.hex() for v in expected])

    def test_nonlittle_host_uses_explicit_little_endian_decode(self):
        cache=VectorNumericFacts();cache.vector(self.key,'[-0.0,1]',2,unit_vector)
        with patch('seraph_platform.vector_numeric_facts.sys.byteorder','big'):
            actual=cache.vector(self.key,'[-0.0,1]',2,unit_vector)
        self.assertIsInstance(actual,tuple)
        self.assertEqual([v.hex() for v in actual],['-0x0.0p+0','0x1.0000000000000p+0'])

    def test_view_and_original_normalization_have_identical_cosine_bits(self):
        rng=random.Random(9472)
        cache=VectorNumericFacts()
        for number in range(80):
            dimensions=(2,17,128,1536)[number%4]
            values=[math.ldexp(rng.uniform(-1,1),rng.randrange(-900,900)) for _ in range(dimensions)]
            values[0]=-0.0
            query=unit_vector([rng.uniform(-1,1) for _ in range(dimensions)],dimensions)
            raw=json.dumps(values);key=('scope',str(number),1,1)
            expected=unit_vector(values,dimensions)
            cache.vector(key,raw,dimensions,unit_vector)
            actual=cache.vector(key,raw,dimensions,unit_vector)
            self.assertEqual([v.hex() for v in actual],[v.hex() for v in expected])
            self.assertEqual(math.fsum(a*b for a,b in zip(query,actual)).hex(),
                             math.fsum(a*b for a,b in zip(query,expected)).hex())
        self.assertGreater(cache.statistics()['hits'],0)

    def test_hit_is_bit_exact_and_does_not_decode_json(self):
        cache=VectorNumericFacts();raw='[-0.0, 1e-300, -1e300]'
        expected=unit_vector(json.loads(raw),3)
        self.assertEqual(cache.vector(self.key,raw,3,unit_vector),expected)
        with patch('seraph_platform.vector_numeric_facts.json.loads',side_effect=AssertionError('Cache hit decoded JSON')):
            actual=cache.vector(self.key,raw,3,unit_vector)
        self.assertEqual([value.hex() for value in actual],[value.hex() for value in expected])
        self.assertEqual(cache.statistics()['hits'],1)

    def test_changed_raw_dimensions_and_corrupt_payload_fall_back(self):
        cache=VectorNumericFacts()
        cache.vector(self.key,'[1,0]',2,unit_vector)
        self.assertEqual(cache.vector(self.key,'[0,1]',2,unit_vector),[0.,1.])
        entry=cache._entries[self.key]
        cache._entries[self.key]=replace(entry,payload=entry.payload[:-1]+bytes([entry.payload[-1]^1]))
        self.assertEqual(cache.vector(self.key,'[0,1]',2,unit_vector),[0.,1.])
        self.assertEqual(cache.vector(self.key,'[1,0,0]',3,unit_vector),[1.,0.,0.])
        with self.assertRaises(PlatformError):cache.vector(self.key,'[true,0]',2,unit_vector)
        self.assertGreaterEqual(cache.statistics()['invalidations'],4)
        self.assertNotIn(self.key,cache._entries)

    def test_budget_is_bounded_by_independent_owned_object_walk(self):
        cache=VectorNumericFacts(budget=16384);raw=json.dumps([1.]*128)
        for number in range(100):cache.vector(('scope',str(number),1,1),raw,128,unit_vector)
        seen=set()
        def size(value):
            if id(value) in seen:return 0
            seen.add(id(value));total=sys.getsizeof(value)
            if isinstance(value,dict):total+=sum(size(k)+size(v) for k,v in value.items())
            elif isinstance(value,tuple):total+=sum(size(item) for item in value)
            elif isinstance(value,_Fact):total+=sum(size(getattr(value,field.name)) for field in fields(value))
            return total
        owned=size(cache._entries)+sys.getsizeof(cache)+sys.getsizeof(vars(cache))+sys.getsizeof(cache._lock)
        stats=cache.statistics()
        self.assertLessEqual(owned,stats['accounted_bytes'])
        self.assertLessEqual(stats['peak_accounted_bytes'],stats['budget_bytes'])
        self.assertGreater(stats['rejected_admissions'],0)
        cache.clear();self.assertEqual(cache.statistics()['entries'],0)

    def test_normalizer_and_revision_generation_keys_are_separate(self):
        cache=VectorNumericFacts();raw='[1,0]'
        for key in (self.key,('scope','assertion',2,1),('scope','assertion',1,2)):
            cache.vector(key,raw,2,unit_vector)
        self.assertEqual(cache.statistics()['entries'],3)
        other=lambda values,d:unit_vector(values,d)
        cache.vector(self.key,raw,2,other)
        self.assertEqual(cache.statistics()['entries'],1)
        for invalid in (True,1,VectorNumericFacts.MAX_BYTES+1):
            with self.assertRaises(ValueError):VectorNumericFacts(budget=invalid)

    def test_concurrent_hits_are_exact_and_within_budget(self):
        cache=VectorNumericFacts();raw='[1,2,3]';expected=unit_vector([1,2,3],3)
        for number in range(20):cache.vector(('scope',str(number),1,1),raw,3,unit_vector)
        def read(number):return cache.vector(('scope',str(number%20),1,1),raw,3,unit_vector)
        with ThreadPoolExecutor(max_workers=8) as executor:
            for result in executor.map(read,range(200)):self.assertEqual(list(result),expected)
        self.assertEqual(cache.statistics()['hits'],200)
        self.assertLessEqual(cache.statistics()['accounted_bytes'],cache.budget)


class NativeNumericFactsTests(unittest.TestCase):
    def test_shared_reader_facts_still_recheck_source_grants_and_model(self):
        f=VectorTests();f.setUp();self.addCleanup(f.doCleanups)
        f.build();f.build(f.cat,operation='cat-vector')
        cache=VectorNumericFacts()
        credential=Credential(hashlib.sha256(b'synthetic-numeric-facts').hexdigest(),f.agent.principal_id,
                              frozenset({f.scope}),f.store.clock()+300,frozenset({'read'}))
        service=ToolService(f.store,[credential],model_transport=f.transport,read_connections=2,
                            staged_semantic_reads=True,vector_numeric_facts=cache)
        self.addCleanup(service.read_pool.close)
        args={'scope_id':f.scope,'query':'dog','use_semantic':True}
        before=f.store.db.total_changes
        for _ in range(2):
            expected=f.index.hybrid_search(f.agent,f.scope,query='dog',use_semantic=True)
            self.assertEqual(service.call(credential,'memory_hybrid_search',args),expected)
        self.assertGreater(cache.statistics()['hits'],0)
        self.assertEqual(f.store.db.total_changes,before)
        reader,child=service.read_pool._idle[0]
        self.assertIs(child.vectors.numeric_facts,cache);self.assertEqual(reader.db.total_changes,0)
        f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='Synthetic changed source',
                              expected_revision=1,operation_id='changed')
        value=service.call(credential,'memory_hybrid_search',args)
        self.assertEqual([item['assertion_id'] for item in value['items']],[f.cat['assertion_id']])
        f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[]);hits=cache.statistics()['hits']
        with self.assertRaises(PlatformError):service.call(credential,'memory_hybrid_search',args)
        self.assertEqual(cache.statistics()['hits'],hits)
        f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read'])
        f.values['embedding']['model']='new-space'
        ModelConfiguration(f.store).configure(f.admin,f.scope,values=f.values,expected_revision=1,
                                             reason='Synthetic new space',operation_id='new-model')
        self.assertEqual(service.call(credential,'memory_hybrid_search',args)['semantic_total'],0)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite((loader.loadTestsFromTestCase(NumericFactsTests),loader.loadTestsFromTestCase(NativeNumericFactsTests)))
