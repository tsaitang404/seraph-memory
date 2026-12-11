"""Actual loopback results and exception cleanup for the cold-read observer."""
import unittest
from unittest.mock import patch
from scripts import benchmark_paired_cold_reads as probe


class PairedColdReadsBenchmarkTests(unittest.TestCase):
    def originals(self):
        targets=((probe.ReadServicePool,'_new'),(probe.PlatformStore,'verify_reader_identity'),
                 (probe.SourceEvidenceDependencies,'capture'),(probe.refresh_module.L2SourceRefresh,'capture'),
                 (probe.Retrieval,'_eligible'),(probe.EncodedBlockFacts,'encode_and_observe'),
                 (probe.ToolService,'call'),(probe.Retrieval,'_candidate_evidence'))
        return tuple(vars(owner)[name] for owner,name in targets)+(probe.refresh_module.EncodedBlockFacts,)

    def test_actual_equal_responses_bounded_facts_and_stage_observations(self):
        original=self.originals();result=probe.run(200,10,2)
        self.assertEqual(self.originals(),original)
        self.assertEqual(result['responses_verified'],4)
        self.assertTrue(result['all_responses_equal_full_native_answer'])
        self.assertTrue(result['database_tables_unchanged']);self.assertTrue(result['source_unchanged'])
        self.assertEqual(result['reader_writes'],0);self.assertFalse(result['capacity_gate_passed'])
        for samples in result['samples'].values():
            self.assertEqual(len(samples),2)
            for sample in samples:
                self.assertLessEqual(sample['proof_accounted_bytes'],4*1024*1024)
                self.assertLessEqual(sample['slot_accounted_bytes'],16*1024*1024)
                self.assertEqual(set(sample['stages']),{'reader_open','reader_identity','dependency_capture',
                                                      'refresh_capture','eligibility','record_encoding'})
                for value in sample['stages'].values():
                    self.assertGreater(value['calls'],0)
                    self.assertGreaterEqual(value['wall_ms'],0);self.assertGreaterEqual(value['thread_cpu_ms'],0)

    def test_failure_restores_descriptors_and_closes_server_and_pool(self):
        original=self.originals();servers=[];native=probe.local_server
        def capture(*args,**kwargs):
            server=native(*args,**kwargs);servers.append(server);return server
        with patch.object(probe,'local_server',capture),patch.object(probe,'encode_result_batch',side_effect=ValueError('Synthetic failure')):
            with self.assertRaises(AssertionError):probe.run(100,5,1)
        self.assertEqual(self.originals(),original);self.assertEqual(len(servers),1)
        self.assertEqual(servers[0].fileno(),-1)
        self.assertTrue(servers[0].read_pool._closed);self.assertEqual(servers[0].read_pool._idle,[])

    def test_scope_index_comparison_has_actual_plans_and_preserves_all_data(self):
        original=self.originals();result=probe.run(200,10,1,True)
        self.assertEqual(self.originals(),original);self.assertEqual(result['comparison'],'scope_index')
        self.assertTrue(result['schema_index_definitions_restored']);self.assertTrue(result['database_tables_unchanged'])
        self.assertEqual(result['responses_verified'],2)
        for name,rows in result['samples'].items():
            self.assertEqual(len(rows[0]['query_plans']),1)
            plan=rows[0]['query_plans'][0]['operations']
            self.assertEqual(any('COVERING INDEX assertions_scope_current' in step for step in plan),name=='scope_covering_index')
