"""Actual authenticated concurrent semantic reads and failure cleanup."""
import sqlite3
import unittest
from unittest.mock import patch
from scripts import benchmark_http_semantic as probe


class HttpSemanticBenchmarkTests(unittest.TestCase):
    def test_real_loopback_responses_match_native_without_writes(self):
        result=probe.run(20,768,3,2,tuple(probe.CASES),staged_reads=True,execution_slots=1,numeric_facts=True)
        self.assertTrue(result['all_responses_match_native'])
        self.assertTrue(result['unauthenticated_rejected_before_model'])
        self.assertTrue(result['inventory_unchanged'])
        self.assertEqual(result['database_writes_during_reads'],0)
        self.assertTrue(result['listener_closed']);self.assertTrue(result['read_pool_closed'])
        self.assertFalse(result['capacity_gate_passed']);self.assertFalse(result['real_model_called'])
        self.assertTrue(result['staged_semantic_reads']);self.assertGreaterEqual(result['reader_connection_count'],1)
        self.assertEqual(result['reader_writes'],0)
        self.assertEqual(result['vector_population']['distinct_vector_digests'],20)
        self.assertGreater(result['numeric_facts']['hits'],0)
        self.assertLessEqual(result['numeric_facts']['peak_accounted_bytes'],16*1024*1024)
        self.assertEqual(result['provider_calls'],4*(1+3+6))
        for case in result['results'].values():
            self.assertEqual(len(case['samples_ms']),6)
            self.assertEqual(case['failed_samples'],0);self.assertEqual(case['warmup_failed_samples'],0)
            self.assertEqual(case['model_calls'],6)
            self.assertEqual(case['native_snapshot']['calls'],6)
            self.assertGreater(case['native_snapshot']['thread_cpu_median_ms'],0)
            self.assertTrue(case['cold_read']['matches_canonical'])
            entry=case['transaction_entry']
            self.assertGreater(entry['calls'],0)
            self.assertTrue(entry['includes_lock_wait_and_sqlite_entry']);self.assertFalse(entry['pure_lock_wait'])

    def test_failure_closes_listener_pool_and_fixture_database(self):
        stores=[];servers=[]
        native_store=probe.fixture.PlatformStore;native_server=probe.local_server
        def capture_store(*args,**kwargs):
            store=native_store(*args,**kwargs);stores.append(store);return store
        def capture_server(*args,**kwargs):
            server=native_server(*args,**kwargs);servers.append(server);return server
        def fail(*args,**kwargs):raise RuntimeError('Synthetic executor failure')
        with patch.object(probe.fixture,'PlatformStore',capture_store),patch.object(probe,'local_server',capture_server),patch.object(probe,'ThreadPoolExecutor',fail):
            with self.assertRaisesRegex(RuntimeError,'Synthetic executor failure'):probe.run(20,16,2,1)
        self.assertEqual(len(stores),1);self.assertEqual(len(servers),1)
        self.assertEqual(servers[0].fileno(),-1);self.assertTrue(servers[0].read_pool._closed)
        self.assertFalse(stores[0].path.exists())
        with self.assertRaises(sqlite3.ProgrammingError):stores[0].db.execute('SELECT 1')
        self.assertNotIn('transaction',vars(stores[0]))

    def test_invalid_workload_is_rejected_before_creating_fixture(self):
        for values in ((19,16,2,1),(20,16,11,1),(20,16,2,0)):
            with self.assertRaises(ValueError):probe.run(*values)
        with self.assertRaises(ValueError):probe.run(20,16,2,1,('unknown',))
