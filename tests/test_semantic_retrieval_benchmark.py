"""Dense synthetic native ranking and benchmark exception cleanup."""
import math
import sqlite3
import unittest
from unittest.mock import patch
from scripts import benchmark_semantic_retrieval as probe


class SemanticRetrievalBenchmarkTests(unittest.TestCase):
    def test_cached_distinct_vectors_match_uncached_native_reference(self):
        result=probe.run(20,2,dimensions=768,numeric_facts=True,compare_numeric_facts=True)
        self.assertEqual(result['vector_population']['distinct_vector_digests'],20)
        self.assertEqual(result['numeric_facts']['entries'],20)
        self.assertGreater(result['numeric_facts']['hits'],0)
        self.assertLessEqual(result['numeric_facts']['peak_accounted_bytes'],16*1024*1024)
        for value in result['cases'].values():self.assertTrue(value['uncached_numeric_reference']['full_result_equal'])
        with self.assertRaises(ValueError):probe.run(20,1,compare_numeric_facts=True)

    def test_failed_normalization_reference_restores_native_function(self):
        original=probe.vector_module.unit_vector
        def fail(*args,**kwargs):raise RuntimeError('Synthetic normalization-reference failure')
        with patch.object(probe,'previous_unit_vector',fail):
            with self.assertRaisesRegex(RuntimeError,'Synthetic normalization-reference failure'):
                probe.run(20,1,dimensions=16,compare_normalization=True)
        self.assertIs(probe.vector_module.unit_vector,original)

    def test_normalization_reference_preserves_full_native_results(self):
        original=probe.vector_module.unit_vector
        result=probe.run(20,2,dimensions=768,compare_normalization=True)
        self.assertIs(probe.vector_module.unit_vector,original)
        for case in result['cases'].values():
            reference=case['previous_normalization_reference']
            self.assertTrue(reference['same_database']);self.assertTrue(reference['alternating_order'])
            self.assertTrue(reference['full_result_equal']);self.assertFalse(reference['historical_binary'])
            self.assertEqual(len(reference['samples_ms']),2)
        with self.assertRaises(ValueError):
            probe.run(20,1,compare_scope_presence=True,compare_normalization=True)

    def test_dense_fixture_has_expected_dimensions_and_orthogonal_classes(self):
        for dimensions in (2, 768, 1536):
            transport=probe.SyntheticTransport(dimensions)
            dog,cat=transport.embedding({'embedding':{'dimensions':dimensions}},texts=['dog','cat'])
            self.assertEqual((len(dog),len(cat)),(dimensions,dimensions))
            self.assertGreater(math.hypot(*dog),0.)
            self.assertEqual(math.fsum(a*b for a,b in zip(dog,cat)),0.)
            if dimensions>2:self.assertTrue(all(value!=0 for value in dog+cat))
        for dimensions in (True,0,3,4098):
            with self.assertRaises(ValueError):probe.SyntheticTransport(dimensions)

    def test_dense_rows_are_distinct_and_analytic_scores_order_them(self):
        transport=probe.SyntheticTransport(768)
        texts=[('dog' if number%2==0 else 'cat')+' synthetic '+str(number) for number in range(100)]
        vectors=transport.embedding({'embedding':{'dimensions':768}},texts=texts)
        self.assertEqual(len({tuple(vector) for vector in vectors}),100)
        query=transport.embedding({'embedding':{'dimensions':768}},texts=['dog'])[0]
        for number,vector in enumerate(vectors):
            actual=math.fsum(a*b for a,b in zip(query,vector))/(math.hypot(*query)*math.hypot(*vector))
            coefficient=(number+1)/131072
            expected=(1. if number%2==0 else coefficient)/math.sqrt(1.+coefficient**2)
            self.assertAlmostEqual(actual,expected,places=12)

    def test_native_dense_search_matches_oracle_and_uses_exact_index_plan(self):
        original=probe.EvidenceTrust._scope_has_rows
        result=probe.run(20,2,dimensions=1536,compare_scope_presence=True)
        self.assertIs(probe.EvidenceTrust._scope_has_rows,original)
        self.assertEqual(result['dimensions'],1536)
        self.assertEqual(result['vector_population']['distinct_vector_digests'],20)
        plan=' '.join(result['vector_lookup_plan'])
        self.assertIn('SEARCH v USING INDEX',plan)
        self.assertIn('scope_id=? AND assertion_id=? AND assertion_revision=? AND embedding_generation=?',plan)
        self.assertNotIn('SCAN v',plan)
        self.assertEqual(len(result['cases']),4)
        for case in result['cases'].values():
            self.assertTrue(case['independent_ranking_checked'])
            self.assertEqual(case['database_writes'],0)
            self.assertEqual(len(case['samples_ms']),2)
            self.assertEqual(case['sql']['vector_selects'],1)
            self.assertTrue(case['forced_exact_reference']['full_result_equal'])
            for total,provider,platform in zip(case['samples_ms'],case['synthetic_provider_ms'],case['platform_samples_ms']):
                self.assertGreaterEqual(platform,0)
                self.assertAlmostEqual(total-provider,platform)

    def test_failed_reference_read_restores_method_and_closes_database(self):
        original_presence=probe.EvidenceTrust._scope_has_rows
        native_search=probe.VectorIndex.search;native_store=probe.PlatformStore
        stores=[];calls=0
        def capture(*args,**kwargs):
            store=native_store(*args,**kwargs);stores.append(store);return store
        def fail_reference(index,*args,**kwargs):
            nonlocal calls
            calls+=1
            if calls==3:raise RuntimeError('Synthetic exact-reference failure')
            return native_search(index,*args,**kwargs)
        with patch.object(probe,'PlatformStore',capture),patch.object(probe.VectorIndex,'search',fail_reference):
            with self.assertRaisesRegex(RuntimeError,'Synthetic exact-reference failure'):
                probe.run(20,1,dimensions=16,compare_scope_presence=True)
        self.assertIs(probe.EvidenceTrust._scope_has_rows,original_presence)
        self.assertEqual(len(stores),1)
        self.assertFalse(stores[0].path.exists())
        with self.assertRaises(sqlite3.ProgrammingError):stores[0].db.execute('SELECT 1')
