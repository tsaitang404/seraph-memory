"""Native submission requires one current preparation, observation and manual review."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import encode,request_authority
from seraph_platform.trust import EvidenceTrust
from seraph_platform.assertion_coalescence_decision import CoalescenceDecision,FAMILY
from seraph_platform.assertion_coalescence_submission import CoalescenceSubmission
import test_assertion_coalescence_assessment_tasks as fixtures

class CoalescenceSubmissionTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.SemanticCoalescenceTaskTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.f=self.h.f;self.store=self.h.store;self.admin=self.f.f.admin;self.scope=self.f.f.scope;self.api=CoalescenceSubmission(self.store)
  document=CoalescenceDecision(self.store).template(self.admin,self.scope,assertion_id=self.f.a)
  self.source=self.store.record_source(self.admin,self.scope,system='manual.knowledge-review',external_id='submission-review',content=encode(document),operation_id='submission-review-source')['source_id']
  EvidenceTrust(self.store).source_attest(self.admin,self.scope,self.source,source_revision=1,expected_attestation_revision=0,status='verified',origin_family=FAMILY,origin_ref='review://submission',reason='Synthetic independent submission review',operation_id='submission-review-attest')
  self.h.h.receipt=self.h.h.h.prepare(preview_digest=self.h.h.h.preview()['plan_digest'],operation_id='submission-preparation');self.job=self.h.enqueue()
 def args(self):return dict(assertion_id=self.f.a,preparation_operation_id=self.h.h.receipt['operation_id'],assessment_job_id=self.job['id'],decision_source_id=self.source,decision_source_revision=1)
 def preview(self,**changes):return self.api.preview(self.admin,self.scope,**(self.args()|changes))
 def process(self):return self.h.process(job_id=self.job['id'])
 def test_current_complete_inputs_recheck_without_writes_or_another_model_call(self):
  self.process();before=self.f.snapshot();value=self.preview();self.assertTrue(value['independent_review_checked']);self.assertTrue(value['semantic_observation_checked']);self.assertFalse(value['coalescence_authorized']);self.assertFalse(value['executable']);self.assertEqual(before,self.f.snapshot())
  with self.store.transaction():self.assertEqual(value,self.api.recheck(self.admin,self.scope,**self.args(),expected_digest=value['input_digest']))
  self.assertEqual(before,self.f.snapshot());self.assertEqual(len(self.h.h.calls),1)
 def test_queued_observation_is_not_a_submission(self):
  before=self.f.snapshot()
  with self.assertRaises(PlatformError) as caught:self.preview()
  self.assertEqual(caught.exception.code,'COALESCENCE_SUBMISSION_ASSESSMENT_REQUIRED');self.assertEqual(before,self.f.snapshot());self.assertEqual(self.h.h.calls,[])
 def test_conflicting_model_observation_cannot_be_overridden_by_manual_review(self):
  original=self.h.h.response
  def response(context):
   value=original(context);value['assessments'][0]['verdict']='conflicting';return value
  self.h.h.response=response;self.process();before=self.f.snapshot()
  with self.assertRaises(PlatformError) as caught:self.preview()
  self.assertEqual(caught.exception.code,'COALESCENCE_SUBMISSION_NOT_EQUIVALENT');self.assertEqual(before,self.f.snapshot())
 def test_other_preparation_cannot_borrow_a_completed_observation(self):
  self.process();other=self.h.h.h.prepare(preview_digest=self.h.h.h.preview()['plan_digest'],operation_id='submission-other-preparation');before=self.f.snapshot()
  with self.assertRaises(PlatformError) as caught:self.preview(preparation_operation_id=other['operation_id'])
  self.assertEqual(caught.exception.code,'COALESCENCE_SUBMISSION_ASSESSMENT_REQUIRED');self.assertEqual(before,self.f.snapshot())
 def test_knowledge_hold_rejects_saved_results_without_writes(self):
  self.process();self.h.h.h.lock();before=self.f.snapshot()
  with self.assertRaises(PlatformError):self.preview()
  self.assertEqual(before,self.f.snapshot())
 def test_commit_requires_current_work_write_accept_and_owning_writer(self):
  self.process();value=self.preview();args=self.args()|dict(expected_digest=value['input_digest']);before=self.f.snapshot()
  with self.assertRaises(PlatformError):self.api.recheck(self.admin,self.scope,**args)
  with self.store.transaction(read_only=True),self.assertRaises(PlatformError):self.api.recheck(self.admin,self.scope,**args)
  for missing in ('work','write','accept'):
   with self.store.transaction(),request_authority([self.scope],set(('admin','read','work','write','accept'))-{missing}),self.assertRaises(PlatformError):self.api.recheck(self.admin,self.scope,**args)
  self.assertEqual(before,self.f.snapshot())
 def test_complete_size_budget_does_not_return_partial_submission(self):
  self.process();before=self.f.snapshot()
  with patch('seraph_platform.assertion_coalescence_submission.MAX_BYTES',1),self.assertRaises(PlatformError) as caught:self.preview()
  self.assertEqual(caught.exception.code,'COALESCENCE_SUBMISSION_LIMIT');self.assertEqual(before,self.f.snapshot())
 def test_exact_refs_and_preview_snapshot_are_required(self):
  self.process();before=self.f.snapshot()
  for changes in (dict(assertion_id=' '+self.f.a),dict(decision_source_revision=True),dict(decision_source_revision=2**63),dict(assessment_job_id=' '+self.job['id'])):
   with self.assertRaises(PlatformError):self.preview(**changes)
  with self.store.transaction(),self.assertRaises(PlatformError):self.preview()
  self.assertEqual(before,self.f.snapshot())

 def test_retracted_manual_review_cannot_use_previous_submission_digest(self):
  self.process();value=self.preview()
  EvidenceTrust(self.store).source_attest(self.admin,self.scope,self.source,source_revision=1,expected_attestation_revision=1,status='retracted',origin_family=FAMILY,origin_ref='review://submission',reason='Synthetic withdrawn submission review',operation_id='submission-review-retract')
  before=self.f.snapshot()
  with self.store.transaction(),self.assertRaises(PlatformError):self.api.recheck(self.admin,self.scope,**self.args(),expected_digest=value['input_digest'])
  self.assertEqual(before,self.f.snapshot())
 def test_saved_observation_corruption_never_supplies_submission_inputs(self):
  self.process()
  with self.store.transaction():self.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',(encode(dict(untrusted='synthetic corruption')),self.job['id']))
  before=self.f.snapshot()
  with self.assertRaises(PlatformError) as caught:self.preview()
  self.assertEqual(caught.exception.code,'COALESCENCE_ASSESSMENT_HISTORY_INVALID');self.assertEqual(before,self.f.snapshot())
 def test_wrong_submission_digest_rejects_even_current_prerequisites(self):
  self.process();before=self.f.snapshot()
  with self.store.transaction(),self.assertRaises(PlatformError) as caught:self.api.recheck(self.admin,self.scope,**self.args(),expected_digest='0'*64)
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.f.snapshot())
