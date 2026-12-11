"""Real authenticated read-only bounded report proof summaries."""
import unittest,json
import test_adjudication_consumer as fixtures
from seraph_platform.client import ClientError
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate

class VerificationReportViewTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjudicationConsumerTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.key=self.h.proposal['job_id']
 def get(self,key=None):return self.h.client.call('verification_report_get',dict(job_id=key or self.key))
 def test_verified_summary_has_no_private_text_or_current_truth_claim(self):
  before=list(self.f.store.db.iterdump());v=self.get();self.assertEqual(before,list(self.f.store.db.iterdump()));self.assertEqual(v['proof_state'],'verified');self.assertTrue(v['completion_verified']);self.assertFalse(v['factual_truth_proven']);self.assertFalse(v['acceptance_proven']);self.assertFalse(v['current_inputs_checked']);self.assertFalse(v['adjudication_reference_verified']);self.assertIsNotNone(v['adjudication_job_id']);self.assertNotIn('evidence',v);self.assertNotIn('submission',v)
 def test_pending_followup_has_no_report_conclusion(self):
  v=self.get(self.get()['adjudication_job_id']);self.assertEqual(v['proof_state'],'not_saved');self.assertIsNone(v['outcome']);self.assertFalse(v['completion_verified'])
 def test_legacy_generation_is_unbound_without_backfill(self):
  self.f.store.db.execute('UPDATE jobs SET fencing_token=fencing_token+1 WHERE id=?',(self.key,));before=list(self.f.store.db.iterdump());v=self.get();self.assertEqual(v['proof_state'],'unbound');self.assertEqual(before,list(self.f.store.db.iterdump()));self.assertIsNone(v['reported_confidence'])
 def test_forged_result_is_unavailable_without_outcome_or_target(self):
  job=self.h.client.call('verification_get',dict(job_id=self.key));job['result']['submission']['confidence']=.99;job['result']['submission']['reason']='Synthetic private replacement'
  self.f.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',(json.dumps(job['result']),self.key));v=self.get();self.assertEqual(v['proof_state'],'unavailable');self.assertIsNone(v['outcome']);self.assertIsNone(v['assertion_id']);self.assertNotIn('Synthetic private replacement',str(v))
 def test_oversized_payload_is_not_loaded_or_reported_as_empty(self):
  self.f.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',('x'*270000,self.key));v=self.get();self.assertEqual(v['proof_state'],'unavailable');self.assertEqual(v['reason'],'RECORD_BUDGET')
 def test_scope_and_live_read_permission_are_required(self):
  with self.assertRaises(ClientError):self.h.client.call('verification_report_get',dict(job_id='unknown'))
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,[])
  with self.assertRaises(ClientError):self.get()
 def test_closed_output_rejects_wrong_identity_and_unearned_truth(self):
  v=self.get();args=dict(scope_id=self.f.scope,job_id=self.key)
  for patch in (dict(factual_truth_proven=True),dict(acceptance_proven=True),dict(completion_verified=False),dict(adjudication_reference_verified=True),dict(job_id='wrong')):
   with self.assertRaises(PlatformError):validate('verification_report_get',{**v,**patch},arguments=args)
 def test_independent_adjudication_has_its_own_proof_without_claiming_current_acceptance(self):
  from seraph_platform.verification_consumer import AdjudicationConsumer
  followup=self.get()['adjudication_job_id'];self.h.allow()
  result=AdjudicationConsumer(self.h.client,self.h.evaluator).run_once();self.assertTrue(result['assessment_applied']);self.assertEqual(result['job_id'],followup)
  value=self.get(followup);self.assertEqual(value['proof_state'],'verified');self.assertTrue(value['recorded_assessment_applied']);self.assertIsNone(value['adjudication_job_id']);self.assertFalse(value['acceptance_proven']);self.assertFalse(value['current_inputs_checked'])
