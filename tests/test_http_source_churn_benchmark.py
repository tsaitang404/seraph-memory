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

    def test_coalescing_requires_a_bounded_execution_queue(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'invalid.json'
            result=self.invoke(output,'--coalesce-pending-reads','--execution-slots','0')
            self.assertEqual(result.returncode,2);self.assertFalse(output.exists())

    def test_actual_group_provenance_accepts_safe_and_rejects_late_shared_members(self):
        code='''import importlib.util,sys,inspect,textwrap
from threading import Event,Lock
from contextlib import contextmanager
spec=importlib.util.spec_from_file_location('churn_probe',sys.argv[1]);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
from seraph_platform.read_request_batches import PendingReadBatches
if sys.argv[3]=='unsafe':
 source=textwrap.dedent(inspect.getsource(PendingReadBatches._seal)).replace('self._drop_pending(group);','')
 namespace=dict(PendingReadBatches._seal.__globals__);exec(compile(source,'<negative-control>','exec'),namespace)
 PendingReadBatches._seal=namespace['_seal']
observer=module.CoalescingReadObserver
snapshot=observer.snapshot;joined=observer._joined
reached=Event();arrived=Event();arrival_lock=Lock();arrivals=[0];entrants=[0];armed=[False]
join_native=PendingReadBatches.join
def join_gate(self,*args,**kwargs):
 if not armed[0]:return join_native(self,*args,**kwargs)
 with arrival_lock:
  entrants[0]+=1;first=entrants[0]==1
 if not first and not reached.wait(5):raise AssertionError('first snapshot never arrived')
 return join_native(self,*args,**kwargs)
PendingReadBatches.join=join_gate
observe_native=observer.observe
@contextmanager
def observe_gate(self):
 with observe_native(self):
  armed[0]=True
  try:yield self
  finally:armed[0]=False
observer.observe=observe_gate
def snapshot_gate(self,*args,**kwargs):
 snapshot(self,*args,**kwargs)
 if not reached.is_set():
  reached.set()
  if not arrived.wait(5):raise AssertionError('late participant never arrived')
def joined_gate(self,ticket):
 joined(self,ticket)
 with arrival_lock:
  arrivals[0]+=1
  if reached.is_set() and arrivals[0]>=4:arrived.set()
observer.snapshot=snapshot_gate;observer._joined=joined_gate
sys.argv=[sys.argv[1],'--output',sys.argv[2],'--rows','300','--entities','30','--readers','4','--requests','6','--updates','2','--interval-ms','20','--execution-slots','1','--coalesce-pending-reads']
raise SystemExit(module.main())
'''
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/retrieval-capacity') as folder:
            for mode in ('safe','unsafe'):
                with self.subTest(mode=mode):
                    output=Path(folder)/(mode+'.json')
                    result=subprocess.run([sys.executable,'-B','-c',code,str(SCRIPT),str(output),mode],cwd=ROOT,
                        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True,timeout=60)
                    self.assertEqual(result.returncode,0 if mode=='safe' else 1,result.stderr)
                    report=json.loads(output.read_text());proof=report['coalescing_provenance']
                    self.assertEqual(proof['requests_observed'],24);self.assertEqual(proof['response_checks'],24)
                    self.assertEqual(proof['native_executions'],report['independent_server_snapshot_checks'])
                    self.assertTrue(report['observer_unchanged']);self.assertEqual(report['reader_writes'],0)
                    if mode=='safe':
                        self.assertTrue(report['all_responses_match_native_snapshots']);self.assertEqual(proof['validation_errors'],0)
                        self.assertGreaterEqual(proof['shared_recipients'],2)
                        self.assertEqual(proof['response_stage_counts'],report['snapshot_stage_counts'])
                    else:
                        self.assertFalse(report['all_responses_match_native_snapshots'])
                        self.assertGreater(proof['server_error_counts'].get('LATE_ADMISSION',0),0)
