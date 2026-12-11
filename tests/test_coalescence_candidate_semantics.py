"""Retained model observations must remain exactly bound after candidate creation."""
import unittest,json
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import encode,request_authority
from seraph_platform.models import ModelConfiguration
from seraph_platform.coalescence_candidate_semantics import CoalescenceCandidateSemantics
from test_model_transport import configuration
import test_coalescence_candidate_review as fixtures

class CandidateSemanticsTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CandidateReviewTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.scope=self.h.scope;self.api=CoalescenceCandidateSemantics(self.store);self.inputs=self.h.h.result['submission_inputs']
 def preview(self):return self.api.preview(self.admin,self.scope,operation_id='native-coalescence-candidate')
 def snapshot(self):return list(self.store.db.iterdump())
 def change_result(self,change,*,repair_digest=False):
  from seraph_platform.core import digest
  key=self.inputs['assessment_job_id'];row=self.store.db.execute('SELECT result_json FROM jobs WHERE id=?',(key,)).fetchone();value=json.loads(row[0]);change(value)
  with self.store.transaction():
   self.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',(encode(value),key))
   if repair_digest:self.store.db.execute('UPDATE jobs SET completion_digest=? WHERE id=?',(digest(value),key))
 def test_semantics_reconstructed_without_provider_call_or_writes(self):
  before=self.snapshot()
  with patch('seraph_platform.models.ModelTransport.language',side_effect=AssertionError('Revalidation must not call provider')):value=self.preview()
  self.assertTrue(value['semantic_observation_revalidated']);self.assertTrue(value['original_review_revalidated']);self.assertFalse(value['model_called_now']);self.assertFalse(value['canonical_routing_authorized']);self.assertFalse(value['provider_execution_proven']);self.assertEqual(before,self.snapshot())
  with self.store.transaction():self.assertEqual(value,self.api.recheck(self.admin,self.scope,operation_id='native-coalescence-candidate',expected_digest=value['semantic_digest']))
  self.assertEqual(before,self.snapshot())
 def test_model_configuration_revision_change_rejects_saved_observation(self):
  ModelConfiguration(self.store).configure(self.admin,self.scope,values=configuration(),expected_revision=1,reason='Synthetic changed candidate model configuration',operation_id='candidate-semantics-model-change');before=self.snapshot()
  with self.assertRaises(PlatformError) as caught:self.preview()
  self.assertEqual(caught.exception.code,'COALESCENCE_CANDIDATE_SEMANTICS_CHANGED');self.assertEqual(before,self.snapshot())
 def test_corrupted_result_digest_is_rejected(self):
  self.change_result(lambda value:value.update(all_equivalent=False));before=self.snapshot()
  with self.assertRaises(PlatformError) as caught:self.preview()
  self.assertEqual(caught.exception.code,'COALESCENCE_ASSESSMENT_HISTORY_INVALID');self.assertEqual(before,self.snapshot())
 def test_rehashed_changed_reason_cannot_replace_candidate_observation(self):
  self.change_result(lambda value:value['assessments'][0].update(reason='Synthetic substituted reason'),repair_digest=True);before=self.snapshot()
  with self.assertRaises(PlatformError) as caught:self.preview()
  self.assertEqual(caught.exception.code,'COALESCENCE_CANDIDATE_SEMANTICS_CHANGED');self.assertEqual(before,self.snapshot())
 def test_unknown_citations_cannot_be_rehashed_into_valid_semantics(self):
  self.change_result(lambda value:value['assessments'][0].update(evidence_ids=['unknown']),repair_digest=True);before=self.snapshot()
  with self.assertRaises(PlatformError) as caught:self.preview()
  self.assertEqual(caught.exception.code,'COALESCENCE_ASSESSMENT_HISTORY_INVALID');self.assertEqual(before,self.snapshot())
 def test_oversized_saved_task_is_rejected_before_decoding(self):
  with self.store.transaction():self.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',(json.dumps(dict(untrusted='x'*262145)),self.inputs['assessment_job_id']))
  before=self.snapshot()
  with self.assertRaises(PlatformError) as caught:self.preview()
  self.assertEqual(caught.exception.code,'COALESCENCE_ASSESSMENT_HISTORY_INVALID');self.assertEqual(before,self.snapshot())
 def test_work_permission_and_writer_context_are_rechecked(self):
  value=self.preview();args=dict(operation_id='native-coalescence-candidate',expected_digest=value['semantic_digest']);before=self.snapshot()
  with request_authority([self.scope],['admin','read']),self.assertRaises(PlatformError):self.preview()
  with self.assertRaises(PlatformError):self.api.recheck(self.admin,self.scope,**args)
  with self.store.transaction(read_only=True),self.assertRaises(PlatformError):self.api.recheck(self.admin,self.scope,**args)
  with self.store.transaction(),request_authority([self.scope],['admin','read','write','accept']),self.assertRaises(PlatformError):self.api.recheck(self.admin,self.scope,**args)
  self.assertEqual(before,self.snapshot())
 def test_retracted_independent_review_prevents_semantic_reuse(self):
  self.h.attest(status='retracted');before=self.snapshot()
  with self.assertRaises(PlatformError) as caught:self.preview()
  self.assertEqual(caught.exception.code,'COALESCENCE_REVIEW_REQUIRED');self.assertEqual(before,self.snapshot())
 def test_duplicate_json_keys_are_not_silently_normalized(self):
  key=self.inputs['assessment_job_id'];raw=self.store.db.execute('SELECT result_json FROM jobs WHERE id=?',(key,)).fetchone()[0];duplicate='{"schema":"ignored",'+raw[1:]
  with self.store.transaction():self.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',(duplicate,key))
  before=self.snapshot()
  with self.assertRaises(PlatformError) as caught:self.preview()
  self.assertEqual(caught.exception.code,'COALESCENCE_ASSESSMENT_HISTORY_INVALID');self.assertEqual(before,self.snapshot())
 def test_retired_task_is_not_reused_even_with_retained_valid_result(self):
  with self.store.transaction():self.store.db.execute("UPDATE jobs SET state='failed' WHERE id=?",(self.inputs['assessment_job_id'],))
  before=self.snapshot()
  with self.assertRaises(PlatformError) as caught:self.preview()
  self.assertEqual(caught.exception.code,'COALESCENCE_CANDIDATE_SEMANTICS_REQUIRED');self.assertEqual(before,self.snapshot())
