"""Exercise complete synthetic inputs through the real adapter, no model network.

Reference responses are scripted: this validates the harness/guards, not semantics.
"""
import copy,json,unittest
from pathlib import Path
import test_verification_model as fixtures
from seraph_platform.client import ClientError
from seraph_platform.verification_quality import evaluate_fixture_agreement


class CorpusTests(unittest.TestCase):
    def test_archived_evidence_corpus_through_adapter_and_scorer(self):
        fixture=fixtures.VerificationModelTests();fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        context,evidence=fixture.context()
        corpus=json.loads((Path(__file__).parent/'fixtures/verification/archived-evidence.json').read_text())
        self.assertEqual(corpus['schema'],'seraph.verification-fixtures/1')
        self.assertTrue(corpus['synthetic'])
        outputs={};labels=[]
        for case in corpus['cases']:
            with self.subTest(case=case['case_id']):
                current=copy.deepcopy(context)
                current['assertion']['body']={'claim':case['claim']}
                current['counterpart_snapshot_complete']=case['counterpart_snapshot_complete']
                source=copy.deepcopy(evidence[0]);source['content']=case['sources'][0]['content']
                fixture.output=copy.deepcopy(case['reference_response'])
                # Remap fixture-local source identity to this isolated task's archived ref.
                fixture.output['citations'][0].update(fixture.f.ref)
                try:
                    outputs[case['case_id']]=fixture.adapter()(current,[source],lambda:None)
                    self.assertIsNone(case['expected_error'])
                except ClientError as error:
                    self.assertEqual(error.code,case['expected_error'])
                    outputs[case['case_id']]={'error':error.code}
                self.assertEqual(fixture.request['sources'][0]['content'],source['content'])
                self.assertIn(case['claim'],fixture.request['claim'])
                labels.append({k:case[k] for k in ('case_id','category','expected_outcome')})
        report=evaluate_fixture_agreement(labels,outputs)
        self.assertTrue(report['fixture_gate_passed'])
        self.assertFalse(report['production_quality_proven'])
        self.assertEqual(fixture.f.f.fixture.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
