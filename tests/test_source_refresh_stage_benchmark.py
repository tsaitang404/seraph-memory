"""Real small HTTP provenance and cleanup for the development-only observer."""
import unittest
from unittest.mock import patch
from scripts import benchmark_source_refresh_stages as probe


class RefreshStageBenchmarkTests(unittest.TestCase):
    def test_experimental_storage_is_bounded_and_does_not_change_http_results(self):
        original=probe.refresh_module.EncodedBlockFacts
        result=probe.run(400,10,2,3,2,1,1,True,True)
        self.assertIs(probe.refresh_module.EncodedBlockFacts,original)
        self.assertTrue(result['experimental_record_facts'])
        self.assertTrue(result['workload']['all_responses_match_native_snapshots'])
        self.assertEqual(result['workload']['reader_writes'],0)
        admissions=[row['record_fact_admission'] for row in result['observations']]
        self.assertTrue(any(value and value['encoded_blocks'] for value in admissions))
        for value in admissions:
            if value is not None:
                self.assertLessEqual(value['proof_accounted_bytes'],4*1024*1024)
                self.assertLessEqual(value['slot_accounted_bytes'],value['slot_budget_bytes'])
        self.assertTrue(result['capture_stage_summary']['record_encode_and_facts']['samples'])
        refreshes=[row for row in result['observations'] if row['kind']=='refreshes']
        self.assertTrue(refreshes)
        for row in refreshes:
            merge=row['stages']['result_merge']
            self.assertGreater(merge['selected_ids'],0);self.assertEqual(merge['replacement_records'],0)
            self.assertGreater(row['stages']['block_atoms_build']['calls'],0)
            self.assertGreater(row['stages']['record_atoms_scan']['calls'],0)

    def test_native_responses_stay_correct_and_wrappers_restore(self):
        original = probe.slot_module.SourceRefreshSlot.get
        result = probe.run(200, 10, 2, 3, 2, 1, 1, True)
        self.assertIs(probe.slot_module.SourceRefreshSlot.get, original)
        workload = result['workload']
        self.assertTrue(workload['all_responses_match_native_snapshots'])
        self.assertEqual(workload['reader_writes'], 0)
        self.assertEqual(workload['coalescing_provenance']['response_checks'], 6)
        self.assertTrue(result['observations'])
        observed = {name for row in result['observations'] for name in row['stages']}
        self.assertTrue({'source_observation_capture', 'mutation_checkpoint', 'fts_snapshot', 'source_heads'} <= observed)
        self.assertTrue({'raw_block_decode', 'merge_digest_update'} <= observed)
        for row in result['observations']:
            self.assertTrue(row['completed'])
            self.assertGreaterEqual(row['elapsed_ms'], 0)
            self.assertEqual(set(row), {'stages', 'completed', 'elapsed_ms', 'kind'})
            for stage in row['stages'].values():
                self.assertGreater(stage['calls'], 0)
                self.assertGreaterEqual(stage['elapsed_ms'], 0)
        self.assertFalse(result['capacity_gate_passed'])

    def test_failure_restores_every_patched_entry(self):
        originals = (probe.slot_module.SourceRefreshSlot.get,
                     probe.SourceEvidenceDependencies.advance,
                     probe.SourceEvidenceDependencies.affected_since,
                     probe.Retrieval._eligible,
                     probe.refresh_module.L2SourceRefresh.refresh,
                     probe.refresh_module.merge_revalidated,
                     probe.slot_module.retained_bytes, probe.merge_module.hashlib,
                     probe.merge_module.json, probe._Projection.raw_block,
                     probe.ResultBlockProofs.matches,probe.refresh_module.EncodedBlockFacts,
                     probe.EncodedBlockFacts.encode_and_observe)
        classes = (probe.SourceRevisionObservation, probe.OrdinaryMutationCheckpoint,
                   probe.FtsShadowSnapshot, probe.SourceHeads,probe.PackedRecordSlices)
        descriptors = [vars(cls)['capture'] for cls in classes]
        static_descriptors = (vars(probe.ResultBlockProofs)['_from_records'],
                              vars(probe.ResultBlockProofs)['_from_verified_atoms'],
                              vars(probe.ResultBlockProofs)['_record_atoms'],
                              vars(probe.L2ResultProjections)['_compress'])
        with patch.object(probe, 'churn_run', side_effect=RuntimeError('Synthetic failure')):
            with self.assertRaisesRegex(RuntimeError, 'Synthetic failure'):
                probe.run(200, 10, 2, 3, 2, 1, 1, True, True)
        self.assertEqual(originals, (probe.slot_module.SourceRefreshSlot.get,
                                    probe.SourceEvidenceDependencies.advance,
                                    probe.SourceEvidenceDependencies.affected_since,
                                    probe.Retrieval._eligible,
                                    probe.refresh_module.L2SourceRefresh.refresh,
                                    probe.refresh_module.merge_revalidated,
                                    probe.slot_module.retained_bytes, probe.merge_module.hashlib,
                                    probe.merge_module.json, probe._Projection.raw_block,
                                    probe.ResultBlockProofs.matches,probe.refresh_module.EncodedBlockFacts,
                                    probe.EncodedBlockFacts.encode_and_observe))
        self.assertEqual(descriptors, [vars(cls)['capture'] for cls in classes])
        self.assertEqual(static_descriptors, (vars(probe.ResultBlockProofs)['_from_records'],
                                             vars(probe.ResultBlockProofs)['_from_verified_atoms'],
                                             vars(probe.ResultBlockProofs)['_record_atoms'],
                                             vars(probe.L2ResultProjections)['_compress']))
