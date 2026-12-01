"""Actual offline CLI boundary; synthetic stdin only, no provider or core store."""
import json,os,subprocess,sys,unittest
from test_verification_quality import CASES,correct_outputs


class QualityCliTests(unittest.TestCase):
    def invoke(self,raw,*options):
        return subprocess.run([sys.executable,'-B','-m','seraph_platform.verification_quality',*options],
            input=raw,capture_output=True,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},timeout=10)

    def bundle(self,outputs=None):
        return json.dumps({'schema':'seraph.verification-quality-input/1','cases':CASES,
            'predictions':correct_outputs() if outputs is None else outputs}).encode()

    def test_success_and_failed_gate_have_distinct_exit_codes(self):
        good=self.invoke(self.bundle());self.assertEqual(good.returncode,0,good.stderr)
        report=json.loads(good.stdout);self.assertTrue(report['fixture_gate_passed'])
        self.assertFalse(report['production_quality_proven']);self.assertFalse(report['assessment_applied'])
        bad=self.invoke(self.bundle({}));self.assertEqual(bad.returncode,3)
        self.assertEqual(json.loads(bad.stdout)['missing'],len(CASES))

    def test_invalid_duplicate_nonfinite_and_oversized_input_does_not_echo_content(self):
        for raw in (b'{"private-marker":',b'{"schema":1,"schema":2}',b'{"x":NaN}',b'x'*1048577):
            with self.subTest(size=len(raw)):
                result=self.invoke(raw);self.assertEqual(result.returncode,2)
                self.assertEqual(json.loads(result.stdout),{'error':'QUALITY_INPUT_INVALID'})
                self.assertEqual(result.stderr,b'')

    def test_bad_threshold_and_huge_confidence_are_bounded_failures(self):
        result=self.invoke(self.bundle(),'--min-agreement','nan')
        self.assertEqual(result.returncode,2)
        outputs=correct_outputs();outputs['supported-quote']['confidence']=10**1000
        result=self.invoke(self.bundle(outputs));self.assertEqual(result.returncode,3)
        self.assertEqual(json.loads(result.stdout)['failed'],1)

    def test_raw_model_reason_is_not_echoed_in_score(self):
        outputs=correct_outputs();outputs['supported-quote']['reason']='private-marker'
        result=self.invoke(self.bundle(outputs));self.assertEqual(result.returncode,0)
        self.assertNotIn(b'private-marker',result.stdout)
