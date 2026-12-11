"""Actual loopback benchmark smoke and fail-before-work argument boundaries."""
import json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'scripts/benchmark_http_retrieval.py'

class HttpBenchmarkTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'artifacts/retrieval-capacity').mkdir(parents=True,exist_ok=True)
    def invoke(self,output,*options):
        return subprocess.run([sys.executable,'-B',str(SCRIPT),'--output',str(output),*options],cwd=ROOT,
            env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True,timeout=60)

    def test_synthetic_seed_batches_cross_boundary_without_losing_native_records(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'batched.json'
            result=self.invoke(output,'--rows','1001','--entities','1','--readers','1','--repeats','1','--cases','L2_broad,L3_broad')
            self.assertEqual(result.returncode,0,result.stderr);report=json.loads(output.read_text())
            seed=report['synthetic_seed'];self.assertEqual(seed['assertion_transaction_batches'],2)
            self.assertEqual(seed['assertion_batch_size'],1000);self.assertTrue(seed['native_commands_used']);self.assertGreater(seed['wall_ms'],0)
            self.assertTrue(report['all_responses_match_canonical']);self.assertTrue(report['inventory_unchanged'])
            self.assertTrue(all(case['result_total']==1001 for case in report['results'].values()))
            self.assertEqual(report['database_writes_during_reads'],0)

    def test_prepared_http_reads_measure_first_request_and_keep_inventory_unchanged(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'prepared.json'
            result=self.invoke(output,'--rows','10','--entities','10','--readers','2','--repeats','1','--cases','L2_broad,L3_selective','--execution-slots','1','--prepared-bodies')
            self.assertEqual(result.returncode,0,result.stderr);report=json.loads(output.read_text())
            self.assertTrue(report['prepared_bodies_enabled']);self.assertTrue(report['prepared_body_index_audit']['certified'])
            self.assertTrue(report['cold_latency_measured']);self.assertTrue(report['all_responses_match_canonical'])
            self.assertTrue(report['inventory_unchanged']);self.assertEqual(report['database_writes_during_reads'],0)
            self.assertTrue(all(case['cold_read']['matches_canonical'] for case in report['results'].values()))
            self.assertFalse(report['capacity_gate_passed'])

    def test_cold_diagnostics_separate_fact_scan_and_projection_without_warm_calls(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'cold-phases.json'
            result=self.invoke(output,'--rows','10','--entities','10','--readers','2','--repeats','2','--cases','L2_broad','--execution-slots','1','--prepared-bodies','--l2-result-projection','--candidate-index','--diagnostics')
            self.assertEqual(result.returncode,0,result.stderr);report=json.loads(output.read_text())
            cold=report['results']['L2_broad']['cold_read_diagnostics']
            for key in ('retrieval','eligible_facts','candidate_lookup','projection_build'):
                self.assertEqual(cold[key]['calls'],1)
                self.assertGreaterEqual(cold[key]['wall_total_ms'],0);self.assertGreaterEqual(cold[key]['thread_cpu_total_ms'],0)
            self.assertGreater(report['diagnostics']['phases']['retrieval']['calls'],cold['retrieval']['calls'])
            self.assertTrue(report['diagnostics']['nested_phases_not_additive'])
            self.assertTrue(report['all_responses_match_canonical']);self.assertTrue(report['inventory_unchanged'])

    def test_prepared_evidence_requires_body_mode_and_preserves_http_results(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'evidence.json'
            self.assertEqual(self.invoke(output,'--prepared-evidence').returncode,2);self.assertFalse(output.exists())
            result=self.invoke(output,'--rows','10','--entities','10','--readers','2','--repeats','1','--cases','L2_broad,L3_selective','--execution-slots','1','--prepared-bodies','--prepared-evidence','--l2-result-projection')
            self.assertEqual(result.returncode,0,result.stderr);report=json.loads(output.read_text())
            self.assertTrue(report['prepared_evidence_enabled']);self.assertTrue(report['prepared_evidence_index_audit']['certified'])
            self.assertTrue(report['all_responses_match_canonical']);self.assertTrue(report['inventory_unchanged'])
            self.assertEqual(report['database_writes_during_reads'],0);self.assertFalse(report['capacity_gate_passed'])

    def test_native_projection_cold_and_warm_requests_are_recorded_separately(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'projection.json'
            result=self.invoke(output,'--rows','10','--entities','10','--readers','2','--repeats','2','--cases','L2_broad','--execution-slots','1','--l2-result-projection')
            self.assertEqual(result.returncode,0,result.stderr);report=json.loads(output.read_text())
            self.assertTrue(report['cold_latency_measured']);self.assertTrue(report['all_responses_match_canonical'])
            self.assertTrue(report['results']['L2_broad']['cold_read']['matches_canonical'])
            self.assertEqual(report['results']['L2_broad']['cold_read']['status'],200)
            self.assertEqual(report['projection_statistics'][0]['misses'],1);self.assertEqual(report['projection_statistics'][0]['hits'],6)
            self.assertTrue(report['inventory_unchanged']);self.assertEqual(report['synthetic_mutations'],0)

    def test_source_updates_recompute_each_round_without_counting_intentional_writes_as_reads(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'churn.json'
            result=self.invoke(output,'--rows','10','--entities','10','--readers','2','--repeats','2','--cases','L2_broad','--execution-slots','1','--l2-result-projection','--source-updates-between-rounds')
            self.assertEqual(result.returncode,0,result.stderr);report=json.loads(output.read_text())
            self.assertTrue(report['all_responses_match_canonical']);self.assertEqual(report['synthetic_mutations'],2)
            self.assertFalse(report['inventory_unchanged']);self.assertTrue(report['inventory_unchanged_during_reads'])
            self.assertEqual(report['database_writes_during_reads'],0)
            rounds=report['results']['L2_broad']['rounds'];self.assertEqual(len(rounds),2)
            self.assertTrue(all(r['result_total']==0 and r['failed_samples']==0 for r in rounds))
            self.assertNotEqual(rounds[0]['response_sha256'],rounds[1]['response_sha256'])
            self.assertEqual(report['projection_statistics'][0]['version_invalidations'],2)

    def test_rotating_updates_change_the_result_set_each_round_and_keep_readers_readonly(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'distinct.json'
            result=self.invoke(output,'--rows','210','--entities','10','--readers','2','--repeats','3','--cases','L2_broad','--execution-slots','1','--l2-result-projection','--prepared-bodies','--prepared-evidence','--source-updates-between-rounds','--rotate-source-updates')
            self.assertEqual(result.returncode,0,result.stderr);report=json.loads(output.read_text())
            self.assertTrue(report['rotating_distinct_sources']);self.assertTrue(report['all_responses_match_canonical'])
            self.assertEqual([r['result_total'] for r in report['results']['L2_broad']['rounds']],[110,10,0])
            self.assertEqual(report['synthetic_mutations'],3);self.assertEqual(report['database_writes_during_reads'],0)
            self.assertTrue(report['inventory_unchanged_during_reads']);self.assertFalse(report['inventory_unchanged'])
            self.assertEqual(report['projection_statistics'][0]['version_invalidations'],3)

    def test_rotating_updates_reject_missing_enablement_or_exhausted_sources_before_work(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            for index,extra in enumerate(([],['--source-updates-between-rounds'])):
                output=Path(folder)/(str(index)+'.json')
                result=self.invoke(output,'--rows','10','--entities','1','--repeats','2','--cases','L2_broad','--rotate-source-updates',*extra)
                self.assertEqual(result.returncode,2);self.assertFalse(output.exists())

    def test_authenticated_concurrent_http_matches_canonical_and_leaves_inventory_unchanged(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'report.json'
            result=self.invoke(output,'--rows','10','--entities','10','--readers','2','--repeats','1','--cases','L2_broad,L3_selective')
            self.assertEqual(result.returncode,0,result.stderr)
            report=json.loads(output.read_text())
            self.assertTrue(report['unauthenticated_rejected']);self.assertTrue(report['all_responses_match_canonical'])
            self.assertTrue(report['inventory_unchanged']);self.assertEqual(report['database_writes_during_reads'],0)
            self.assertFalse(report['capacity_gate_passed']);self.assertFalse(report['production_changed'])
            self.assertEqual(report['results']['L2_broad']['result_total'],10)
            self.assertEqual(report['results']['L3_selective']['result_total'],1)
            self.assertTrue(all(len(case['samples_ms'])==2 for case in report['results'].values()))
            self.assertNotIn('Bearer ',output.read_text());self.assertNotIn('Authorization',output.read_text())

    def test_invalid_options_or_existing_output_do_not_create_or_overwrite_report(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'report.json'
            for options in (['--rows','9'],['--execution-slots','3'],['--retrieval-slots','3'],['--retrieval-slots','-1'],['--readers','11'],['--entities','10001'],['--cases','unknown'],['--cases','L2_broad,L2_broad']):
                with self.subTest(options=options):
                    self.assertEqual(self.invoke(output,*options).returncode,2)
                    self.assertFalse(output.exists())
            output.write_text('sealed')
            self.assertEqual(self.invoke(output).returncode,2);self.assertEqual(output.read_text(),'sealed')

    def test_explicit_index_and_phase_probes_keep_read_contract(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'indexed.json'
            result=self.invoke(output,'--rows','10','--entities','10','--readers','2','--repeats','1',
                '--cases','L2_selective','--candidate-index','--diagnostics')
            self.assertEqual(result.returncode,0,result.stderr)
            report=json.loads(output.read_text())
            self.assertTrue(report['candidate_index_enabled']);self.assertTrue(report['diagnostics']['enabled'])
            self.assertEqual(report['diagnostics']['phases']['retrieval']['calls'],4)
            self.assertTrue(report['diagnostics']['nested_phases_not_additive'])
            self.assertTrue(report['inventory_unchanged']);self.assertEqual(report['results']['L2_selective']['result_total'],1)

    def test_computation_gate_retains_all_http_requests_and_exact_read_results(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'gated.json'
            result=self.invoke(output,'--rows','10','--entities','10','--readers','2','--repeats','1',
                '--cases','L2_broad','--retrieval-slots','1','--diagnostics')
            self.assertEqual(result.returncode,0,result.stderr)
            report=json.loads(output.read_text())
            self.assertEqual(report['observed_retrieval_peak'],1)
            self.assertEqual(report['retrieval_slots_experiment'],1)
            self.assertEqual(report['diagnostics']['phases']['retrieval']['calls'],4)
            self.assertEqual(len(report['results']['L2_broad']['samples_ms']),2)
            self.assertTrue(report['all_responses_match_canonical']);self.assertTrue(report['inventory_unchanged'])

    def test_native_execution_limit_uses_real_pool_without_retrieval_patch(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'native.json'
            result=self.invoke(output,'--rows','10','--entities','10','--readers','2','--repeats','1',
                '--cases','L2_broad','--execution-slots','1')
            self.assertEqual(result.returncode,0,result.stderr)
            report=json.loads(output.read_text())
            self.assertEqual(report['read_execution_slots'],1)
            self.assertEqual(report['retrieval_slots_experiment'],0)
            self.assertIsNone(report['observed_retrieval_peak'])
            self.assertTrue(report['all_responses_match_canonical']);self.assertTrue(report['inventory_unchanged'])

class HttpBenchmarkFailureTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'artifacts/retrieval-capacity').mkdir(parents=True,exist_ok=True)
    @classmethod
    def setUpClass(cls):
        import importlib.util
        spec=importlib.util.spec_from_file_location('http_capacity',SCRIPT)
        cls.benchmark=importlib.util.module_from_spec(spec);spec.loader.exec_module(cls.benchmark)

    def test_cold_failure_cannot_be_hidden_by_successful_warm_requests(self):
        from unittest.mock import patch
        from seraph_platform import PlatformError
        original=self.benchmark.ToolService.call
        for options in ({'l2_result_projection':True},{'prepared_bodies':True}):
            with self.subTest(options=options):
                calls=[0]
                def first_fails(service,*args,**kwargs):
                    calls[0]+=1
                    if calls[0]==1:raise PlatformError('SERVER_BUSY','Synthetic cold failure')
                    return original(service,*args,**kwargs)
                with patch.object(self.benchmark.ToolService,'call',new=first_fails):
                    report=self.benchmark.run(10,10,1,1,['L2_broad'],**options)
                self.assertFalse(report['all_responses_match_canonical'])
                result=report['results']['L2_broad'];self.assertEqual(result['cold_read']['status'],503)
                self.assertEqual(result['failed_samples'],0);self.assertEqual(result['warmup_failed_samples'],0)

    def test_fast_failures_cannot_hide_slow_success_latency_or_failure_count(self):
        outcomes=[{'elapsed_ms':1,'status':503,'matches_canonical':False,'error_code':'SERVER_BUSY'} for _ in range(19)]
        outcomes.append({'elapsed_ms':100,'status':200,'matches_canonical':True,'error_code':None})
        result=self.benchmark.summarize(outcomes)
        self.assertEqual(result['failed_samples'],19);self.assertEqual(result['successful_samples'],1)
        self.assertEqual(result['sample_p95_ms'],1);self.assertEqual(result['successful_sample_p95_ms'],100)
        self.assertEqual(result['error_counts'],{'SERVER_BUSY':19})

    def test_actual_http_busy_responses_produce_failure_report_without_losing_inventory(self):
        from unittest.mock import patch
        from seraph_platform import PlatformError
        with patch.object(self.benchmark.ToolService,'call',side_effect=PlatformError('SERVER_BUSY','Synthetic saturation')):
            report=self.benchmark.run(10,10,2,1,['L2_broad'])
        self.assertFalse(report['all_responses_match_canonical']);self.assertTrue(report['inventory_unchanged'])
        result=report['results']['L2_broad']
        self.assertEqual(result['failed_samples'],2);self.assertEqual(result['successful_samples'],0)
        self.assertEqual(result['warmup_failed_samples'],2)
        self.assertEqual(result['status_counts'],{'503':2});self.assertEqual(result['error_counts'],{'SERVER_BUSY':2})
        self.assertIsNone(result['successful_sample_p95_ms']);self.assertFalse(report['capacity_gate_passed'])

    def test_cli_preserves_failed_report_and_returns_nonzero(self):
        code="""import importlib.util,sys
spec=importlib.util.spec_from_file_location('http_capacity_cli',sys.argv[1])
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
from seraph_platform import PlatformError
def busy(*args,**kwargs):raise PlatformError('SERVER_BUSY','Synthetic saturation')
module.ToolService.call=busy
sys.argv=[sys.argv[1],'--output',sys.argv[2],'--rows','10','--entities','10','--readers','2','--repeats','1','--cases','L2_broad']
raise SystemExit(module.main())
"""
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'failed.json'
            result=subprocess.run([sys.executable,'-B','-c',code,str(SCRIPT),str(output)],cwd=ROOT,
                env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True,timeout=60)
            self.assertEqual(result.returncode,1,result.stderr)
            self.assertEqual(json.loads(result.stdout)['responses_verified'],0)
            self.assertEqual(json.loads(output.read_text())['results']['L2_broad']['error_counts'],{'SERVER_BUSY':2})


class HttpSourceRefreshBenchmarkTests(unittest.TestCase):
    setUp=HttpBenchmarkTests.setUp
    invoke=HttpBenchmarkTests.invoke

    def test_source_refresh_http_rounds_report_budgets_and_exact_current_results(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'refresh.json'
            for conflict in ('--candidate-index','--l2-result-projection'):
                self.assertEqual(self.invoke(output,'--l2-source-refresh',conflict).returncode,2);self.assertFalse(output.exists())
            result=self.invoke(output,'--rows','300','--entities','30','--readers','2','--repeats','2','--cases','L2_broad',
                               '--execution-slots','1','--prepared-bodies','--prepared-evidence','--l2-source-refresh',
                               '--source-updates-between-rounds','--rotate-source-updates','--diagnostics')
            self.assertEqual(result.returncode,0,result.stderr);report=json.loads(output.read_text())
            cold=report['results']['L2_broad']['cold_read_diagnostics']
            for phase in ('source_dependencies','source_observation','encoded_facts_binding'):
                self.assertEqual(cold[phase]['calls'],1)
                self.assertGreater(cold[phase]['thread_cpu_total_ms'],0)
            self.assertEqual(cold['encoded_block_facts']['calls'],5)
            for item in report['results']['L2_broad']['rounds']:
                for phase in ('source_refresh','source_merge','state_accounting'):
                    self.assertEqual(item['diagnostics'][phase]['calls'],1)
                    self.assertGreater(item['diagnostics'][phase]['thread_cpu_total_ms'],0)
            self.assertTrue(report['l2_source_refresh_enabled']);self.assertTrue(report['all_responses_match_canonical'])
            self.assertEqual([item['result_total'] for item in report['results']['L2_broad']['rounds']],[200,100])
            self.assertTrue(report['inventory_unchanged_during_reads']);self.assertEqual(report['database_writes_during_reads'],0)
            self.assertTrue(report['unauthenticated_rejected']);self.assertFalse(report['capacity_gate_passed'])
            stats=report['source_refresh_statistics'];self.assertEqual(len(stats),1);self.assertEqual(stats[0]['refreshes'],2)
            self.assertEqual(stats[0]['entries'],1);self.assertLessEqual(stats[0]['accounted_bytes'],stats[0]['max_bytes'])

    def test_pending_sharing_probe_preserves_l3_and_independent_canonical_results(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'sharing.json'
            result=self.invoke(output,'--rows','110','--entities','10','--readers','4','--repeats','2',
                '--cases','L2_broad,L3_broad','--execution-slots','1','--prepared-bodies','--l2-source-refresh','--coalesce-pending-reads')
            self.assertEqual(result.returncode,0,result.stderr);report=json.loads(output.read_text())
            self.assertTrue(report['coalesce_pending_reads']);self.assertTrue(report['all_responses_match_canonical'])
            for case in report['results'].values():
                self.assertEqual(case['result_total'],110);self.assertEqual(case['successful_samples'],8)
                self.assertTrue(case['cold_read']['matches_canonical'])
            self.assertTrue(report['inventory_unchanged']);self.assertEqual(report['database_writes_during_reads'],0)
            self.assertFalse(report['capacity_gate_passed'])

    def test_pending_sharing_requires_native_refresh_and_positive_execution_slots(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            for index,options in enumerate(([],['--l2-source-refresh'],['--execution-slots','1'])):
                output=Path(folder)/(str(index)+'.json')
                result=self.invoke(output,'--coalesce-pending-reads',*options)
                self.assertEqual(result.returncode,2);self.assertFalse(output.exists())
