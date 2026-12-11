"""Native report receipts authenticate attribution, not factual truth."""
import unittest,json
from unittest.mock import patch
import test_adjudication_consumer as fixtures
from seraph_platform.verification_report_binding import inspect
from seraph_platform import PlatformError

class VerificationReportBindingTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjudicationConsumerTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.key=self.h.proposal['job_id']
 def get(self,key=None):return self.h.client.call('verification_get',dict(job_id=key or self.key))
 def proof(self,key=None):
  job=self.get(key)
  with self.f.store.transaction(read_only=True):return inspect(self.f.store,self.f.scope,job)
 def test_real_report_has_immutable_proof_and_inspection_is_read_only(self):
  before=list(self.f.store.db.iterdump());proof=self.proof();self.assertTrue(proof['completion_verified']);self.assertFalse(proof['factual_truth_proven']);self.assertEqual(proof['job_id'],self.key);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_changed_saved_result_cannot_replace_original_report(self):
  job=self.get();job['result']['submission']['reason']='Forged replacement'
  self.f.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',(json.dumps(job['result']),self.key))
  with self.assertRaises(PlatformError):self.proof()
 def test_changed_task_inputs_cannot_adopt_original_report(self):
  self.f.store.db.execute("UPDATE jobs SET input_digest=? WHERE id=?",('0'*64,self.key))
  with self.assertRaises(PlatformError):self.proof()
 def test_unbound_legacy_completion_is_not_backfilled(self):
  # A different generation has no matching receipt, even if its saved result is plausible.
  job=self.get();job['fencing_token']+=1
  before=list(self.f.store.db.iterdump())
  with self.f.store.transaction(read_only=True):self.assertIsNone(inspect(self.f.store,self.f.scope,job))
  self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_binding_failure_rolls_back_assessment_and_completion(self):
  from seraph_platform.verification_consumer import AdjudicationConsumer
  from seraph_platform.client import ClientError
  self.h.allow();before=self.f.store.db.execute('SELECT count(*) FROM review_revisions').fetchone()[0]
  with patch('seraph_platform.verification_report_binding.bind',side_effect=RuntimeError('Synthetic binding failure')):
   with self.assertRaises(ClientError):AdjudicationConsumer(self.h.client,self.h.evaluator).run_once()
  # Claim/heartbeats precede report; no new review or acceptance can escape failed completion.
  self.assertEqual(self.h.review()['status'],'unassessed')
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM review_revisions').fetchone()[0],before)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
