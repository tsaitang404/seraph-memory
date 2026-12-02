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
sys.argv=[sys.argv[1],'--output',sys.argv[2],'--rows','300','--entities','30','--readers','2','--requests','6','--updates','2','--interval-ms','20']
raise SystemExit(module.main())
"""
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'stale.json'
            result=subprocess.run([sys.executable,'-B','-c',code,str(SCRIPT),str(output)],cwd=ROOT,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True,timeout=60)
            self.assertEqual(result.returncode,1,result.stderr);self.assertTrue(output.exists(),result.stderr);report=json.loads(output.read_text())
            self.assertFalse(report['all_responses_match_native_snapshots']);self.assertGreater(report['server_snapshot_errors'],0)
            self.assertFalse(report['final_read_matches_latest'])

    def test_two_execution_slots_are_prepared_before_measurement(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'parallel.json'
            result=self.invoke(output,'--rows','300','--entities','30','--readers','2','--execution-slots','2','--requests','6','--updates','2','--interval-ms','20')
            self.assertEqual(result.returncode,0,result.stderr);report=json.loads(output.read_text())
            self.assertTrue(report['all_responses_match_native_snapshots']);self.assertTrue(report['prewarm_all_canonical'])
            self.assertEqual(report['prewarmed_connections'],2);self.assertEqual(len(report['source_refresh_statistics']),2)
            self.assertEqual(report['independent_server_snapshot_checks'],12);self.assertEqual(report['server_snapshot_errors'],0)
            self.assertTrue(all(item['entries']==1 and item['accounted_bytes']<=item['max_bytes'] for item in report['source_refresh_statistics']))
