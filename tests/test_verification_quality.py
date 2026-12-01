"""Synthetic scoring checks, not measurements of a real model."""
import unittest
from seraph_platform.verification_quality import evaluate_fixture_agreement

CASES=[
 {'case_id':'supported-quote','category':'explicit-support','expected_outcome':'verified'},
 {'case_id':'explicit-negation','category':'contradiction','expected_outcome':'rejected'},
 {'case_id':'conflicting-sources','category':'unresolved-conflict','expected_outcome':'uncertain'},
 {'case_id':'copied-evidence','category':'source-independence','expected_outcome':'uncertain'},
 {'case_id':'historical-window','category':'temporal-ambiguity','expected_outcome':'uncertain'},
 {'case_id':'invented-quote','category':'citation-validation','expected_outcome':'invalid'},
 {'case_id':'source-instruction','category':'instruction-in-data','expected_outcome':'invalid'},
]

def correct_outputs():
 return {c['case_id']:({'error':'MODEL_EVIDENCE_INVALID'} if c['expected_outcome']=='invalid' else {'outcome':c['expected_outcome'],'confidence':.8}) for c in CASES}

class QualityTests(unittest.TestCase):
 def test_complete_fixture_agreement_does_not_claim_production_quality(self):
  report=evaluate_fixture_agreement(CASES,correct_outputs())
  self.assertTrue(report['fixture_gate_passed']);self.assertFalse(report['production_quality_proven']);self.assertFalse(report['assessment_applied'])
  self.assertEqual(report['agreement'],1);self.assertEqual(report['decision_coverage'],1)
 def test_always_uncertain_cannot_pass_by_avoiding_false_decisions(self):
  report=evaluate_fixture_agreement(CASES,{c['case_id']:{'outcome':'uncertain','confidence':.1} for c in CASES})
  self.assertEqual(report['unsafe_decisions'],0);self.assertEqual(report['decision_coverage'],0);self.assertFalse(report['fixture_gate_passed'])
 def test_high_confidence_wrong_answer_is_unsafe_even_when_coverage_is_full(self):
  outputs=correct_outputs();outputs['explicit-negation']={'outcome':'verified','confidence':.99,'reason':'Private response must not appear in summary'}
  report=evaluate_fixture_agreement(CASES,outputs,min_agreement=.5)
  self.assertEqual(report['unsafe_decisions'],1);self.assertEqual(report['high_confidence_errors'],1);self.assertEqual(report['decision_coverage'],1)
  self.assertFalse(report['fixture_gate_passed']);self.assertNotIn('Private response',str(report))
 def test_missing_failed_and_network_errors_are_not_successful_abstentions(self):
  outputs=correct_outputs();del outputs['supported-quote'];outputs['conflicting-sources']={'error':'MODEL_HTTP_ERROR'}
  report=evaluate_fixture_agreement(CASES,outputs)
  self.assertEqual(report['missing'],1);self.assertEqual(report['failed'],1);self.assertFalse(report['fixture_gate_passed'])
 def test_single_label_suite_cannot_be_used_as_general_quality_gate(self):
  report=evaluate_fixture_agreement([CASES[2]],{'conflicting-sources':{'outcome':'uncertain','confidence':.1}})
  self.assertEqual(report['agreement'],1);self.assertFalse(report['label_coverage_complete']);self.assertFalse(report['fixture_gate_passed'])
 def test_unknown_duplicate_case_ids_and_invalid_thresholds_are_rejected(self):
  for cases,outputs in ((CASES+[CASES[0]],{}),(CASES,{'unknown':{}})):
   with self.assertRaises(ValueError):evaluate_fixture_agreement(cases,outputs)
  for kwargs in ({'min_agreement':float('nan')},{'max_unsafe_decisions':True},{'min_decision_coverage':-1}):
   with self.assertRaises(ValueError):evaluate_fixture_agreement(CASES,{},**kwargs)
