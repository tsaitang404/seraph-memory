"""Synthetic child protocol checks; no database, providers or real endpoints."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('retrieval_benchmark',Path(__file__).resolve().parents[1]/'scripts/benchmark_lexical_retrieval.py')
benchmark=importlib.util.module_from_spec(spec);spec.loader.exec_module(benchmark)

class BenchmarkProtocolTests(unittest.TestCase):
    def child(self, code):
        process=subprocess.Popen([sys.executable,'-I','-B','-c',code],stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        def cleanup():
            if process.poll() is None:process.kill()
            process.wait()
            for stream in (process.stdin,process.stdout,process.stderr):stream.close()
        self.addCleanup(cleanup)
        return process

    def test_phase_retains_reader_order(self):
        children=[self.child("print('GATE:'+str("+str(i)+"),flush=True);input()") for i in range(3)]
        self.assertEqual(benchmark.read_phase(children,timeout=5),['GATE:0','GATE:1','GATE:2'])

    def test_failed_peer_is_observed_while_another_waits_at_gate(self):
        waiting=self.child("input()")
        failed=self.child("raise SystemExit(1)")
        with self.assertRaisesRegex(RuntimeError,'exited'):
            benchmark.read_phase([waiting,failed],timeout=5)

    def test_silent_peer_has_bounded_wait(self):
        with self.assertRaises(TimeoutError):
            benchmark.read_phase([self.child("input()")],timeout=.05)

    def test_invalid_corpus_and_case_options_fail_before_creating_output(self):
        root=Path(__file__).resolve().parents[1]
        scratch=root/'artifacts/retrieval-capacity';scratch.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as folder:
            output=Path(folder)/'result.json'
            for options in (['--entities','10001'],['--cases','unknown'],
                    ['--cases','L2_selective,L2_selective'],['--cases','L2_entity']):
                with self.subTest(options=options):
                    result=subprocess.run([sys.executable,'-I','-B',str(root/'scripts/benchmark_lexical_retrieval.py'),
                        '--baseline','HEAD','--output',str(output),*options],capture_output=True,text=True)
                    self.assertEqual(result.returncode,2)
                    self.assertFalse(output.exists())

    def test_actual_active_evidence_view_counts_batches_and_selective_fetches(self):
        import json,os
        root=Path(__file__).resolve().parents[1]
        (root/'artifacts/retrieval-capacity').mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root/'artifacts/retrieval-capacity') as folder:
            output=Path(folder)/'report.json'
            result=subprocess.run([sys.executable,'-B',str(root/'scripts/benchmark_lexical_retrieval.py'),
                '--baseline','current-source','--rows','256','--entities','256','--facts-per-source','100','--repeats','1',
                '--cases','L2_broad,L2_selective','--output',str(output)],cwd=root,
                env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True,timeout=60)
            self.assertEqual(result.returncode,0,result.stderr)
            report=json.loads(output.read_text());self.assertTrue(report['comparable_result_digests_equal'])
            self.assertEqual(report['baseline_mode'],'current-source');self.assertIsNone(report['baseline_commit']);self.assertIsNone(report['current_base_commit']);self.assertIsNone(report['working_tree_modified']);self.assertTrue(report['same_source_sha256'])
            for label in ('before','after'):
                self.assertEqual(report[label]['cases']['L2_broad']['sql']['evidence_queries'],2)
                self.assertEqual(report[label]['cases']['L2_selective']['sql']['evidence_queries'],1)
                self.assertEqual(report[label]['cases']['L2_broad']['result_total'],256)
