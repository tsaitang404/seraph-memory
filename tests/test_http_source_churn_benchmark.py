"""A continuous-writer probe must verify actual snapshots, not claimed versions."""
from pathlib import Path
import json,os,subprocess,sys,tempfile,unittest
ROOT=Path(__file__).resolve().parents[1];SCRIPT=ROOT/'scripts/benchmark_http_source_churn.py'


class ChurnBenchmarkTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'artifacts/retrieval-capacity').mkdir(parents=True,exist_ok=True)

    def invoke(self,output,*args):
        return subprocess.run([sys.executable,'-B',str(SCRIPT),'--output',str(output),*args],cwd=ROOT,
            env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True,timeout=60)

    def test_native_oracle_validates_overlapping_commits_and_latest_settled_read(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'result.json'
            result=self.invoke(output,'--rows','300','--entities','30','--readers','2','--requests','6','--updates','2','--interval-ms','20')
            self.assertEqual(result.returncode,0,result.stderr);report=json.loads(output.read_text())
            self.assertTrue(report['all_responses_match_native_snapshots']);self.assertEqual(report['samples']['successful_samples'],12)
            self.assertEqual(report['samples']['failed_samples'],0);self.assertEqual(report['independent_server_snapshot_checks'],12)
            self.assertEqual(report['server_snapshot_errors'],0);self.assertGreaterEqual(report['commits_overlapping_active_read_snapshots'],1)
            self.assertEqual(len(report['writer_commits']),2);self.assertTrue(report['final_read_matches_latest'])
            self.assertEqual(report['reader_writes'],0);self.assertTrue(report['unrelated_tables_unchanged']);self.assertTrue(report['writer_tables_match_oracle'])
            self.assertEqual(report['snapshot_stage_counts'],report['server_snapshot_stage_counts'])
            self.assertGreaterEqual(int(report['snapshot_stage_counts'].get('0',0)),1)
            self.assertTrue(report['source_unchanged']);self.assertTrue(report['script_unchanged']);self.assertFalse(report['capacity_gate_passed'])
            timings=report['server_read_timings'];self.assertEqual(len(timings),12)
            self.assertEqual(sum(t['controlled_first_gate'] for t in timings),1)
            self.assertTrue(all(t['native_read_ms']>=0 and t['execution_wait_ms']>=0 for t in timings))
            self.assertTrue(report['server_timing_boundaries']['execution_wait_enabled'])
            self.assertFalse(report['server_timing_boundaries']['includes_prewarm_or_final_read'])
            self.assertFalse(report['server_timing_boundaries']['paired_with_client_requests'])

    def test_unlimited_execution_does_not_claim_a_measured_zero_wait(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'unlimited.json'
            result=self.invoke(output,'--rows','300','--entities','30','--readers','2','--requests','6','--updates','2','--interval-ms','20','--execution-slots','0')
            self.assertEqual(result.returncode,0,result.stderr);report=json.loads(output.read_text())
            self.assertTrue(report['all_responses_match_native_snapshots'])
            self.assertEqual(len(report['server_read_timings']),12)
            self.assertTrue(all(t['execution_wait_ms'] is None for t in report['server_read_timings']))
            self.assertFalse(report['server_timing_boundaries']['execution_wait_enabled'])

    def test_invalid_bounds_fail_before_creating_an_artifact(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'invalid.json'
            for args in (('--rows','99'),('--rows','100','--updates','2'),('--readers','11'),('--interval-ms','0'),('--updates','21'),('--execution-slots','3','--readers','2')):
                self.assertEqual(self.invoke(output,*args).returncode,2);self.assertFalse(output.exists())

    def test_ignoring_real_source_changes_cannot_pass_by_returning_old_watermark(self):
        code="""import importlib.util,json,sys,functools
spec=importlib.util.spec_from_file_location('churn_probe',sys.argv[1]);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
native=module.Retrieval.search;cached={}
@functools.wraps(native)
def stale(api,*args,**kwargs):
 if not getattr(api.store,'_reader',False):return native(api,*args,**kwargs)
 key=(args[0].principal_id,kwargs.get('scope_id',args[1] if len(args)>1 else None),kwargs.get('query'))
 if key not in cached:cached[key]=native(api,*args,**kwargs)
 return cached[key]
module.Retrieval.search=stale
sys.argv=[sys.argv[1],'--output',sys.argv[2],'--rows','300','--entities','30','--readers','2','--requests','6','--updates','2','--interval-ms','20']+sys.argv[3:]
raise SystemExit(module.main())
"""
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            for mode in ('related','unreferenced'):
                with self.subTest(mode=mode):
                    output=Path(folder)/(mode+'.json')
                    options=['--unreferenced-source-updates'] if mode=='unreferenced' else []
                    result=subprocess.run([sys.executable,'-B','-c',code,str(SCRIPT),str(output),*options],cwd=ROOT,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True,timeout=60)
                    self.assertEqual(result.returncode,1,result.stderr);self.assertTrue(output.exists(),result.stderr);report=json.loads(output.read_text())
                    self.assertFalse(report['all_responses_match_native_snapshots']);self.assertGreater(report['server_snapshot_errors'],0)
                    self.assertFalse(report['final_read_matches_latest'])

    def test_unreferenced_source_revisions_keep_full_result_digest_but_require_current_snapshots(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'unreferenced.json'
            result=self.invoke(output,'--rows','100','--entities','10','--readers','2','--requests','6','--updates','2','--interval-ms','20','--unreferenced-source-updates')
            self.assertEqual(result.returncode,0,result.stderr);report=json.loads(output.read_text())
            self.assertTrue(report['unreferenced_source_updates']);self.assertTrue(report['all_responses_match_native_snapshots'])
            self.assertEqual(report['oracle_result_totals'],{'0':100,'1':100,'2':100})
            self.assertEqual(len(set(report['oracle_result_digests'].values())),1)
            self.assertEqual(report['independent_server_snapshot_checks'],12);self.assertEqual(report['server_snapshot_errors'],0)
            self.assertTrue(report['final_read_matches_latest']);self.assertEqual(report['reader_writes'],0)
            self.assertTrue(report['writer_tables_match_oracle']);self.assertTrue(report['unrelated_tables_unchanged'])

    def test_two_execution_slots_are_prepared_before_measurement(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'parallel.json'
            result=self.invoke(output,'--rows','300','--entities','30','--readers','2','--execution-slots','2','--requests','6','--updates','2','--interval-ms','20')
            self.assertEqual(result.returncode,0,result.stderr);report=json.loads(output.read_text())
            self.assertTrue(report['all_responses_match_native_snapshots']);self.assertTrue(report['prewarm_all_canonical'])
            self.assertEqual(report['prewarmed_connections'],2);self.assertEqual(len(report['source_refresh_statistics']),2)
            self.assertEqual(report['independent_server_snapshot_checks'],12);self.assertEqual(report['server_snapshot_errors'],0)
            self.assertTrue(all(item['entries']==1 and item['accounted_bytes']<=item['max_bytes'] for item in report['source_refresh_statistics']))
