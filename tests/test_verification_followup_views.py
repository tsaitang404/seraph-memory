"""Public bounded native linkage over authenticated HTTP; storage is not truth."""
import unittest,json
import test_adjudication_consumer as fixtures
from seraph_platform import PlatformError
from seraph_platform.client import ClientError
from seraph_platform.tool_outputs import validate

class VerificationFollowupViewTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjudicationConsumerTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.key=self.h.proposal['job_id']
 def get(self):return self.h.client.call('verification_followup_get',dict(parent_job_id=self.key))
 def test_native_creation_link_is_read_only_and_not_completion_proof(self):
  before=list(self.f.store.db.iterdump());v=self.get();self.assertEqual(v['proof_state'],'verified');self.assertTrue(v['creation_link_verified']);self.assertEqual(v['adjudication_stored_state'],'queued');self.assertFalse(v['adjudication_completion_verified']);self.assertFalse(v['acceptance_proven']);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_later_child_completion_does_not_upgrade_creation_to_completion(self):
  from seraph_platform.verification_consumer import AdjudicationConsumer
  self.h.allow();AdjudicationConsumer(self.h.client,self.h.evaluator).run_once();v=self.get();self.assertEqual(v['proof_state'],'verified');self.assertEqual(v['adjudication_stored_state'],'succeeded');self.assertFalse(v['adjudication_completion_verified'])
 def test_corrupted_child_identity_hides_relation(self):
  key=self.get()['adjudication_job_id'];self.f.store.db.execute('UPDATE jobs SET input_digest=? WHERE id=?',('0'*64,key));v=self.get();self.assertEqual(v['proof_state'],'unavailable');self.assertIsNone(v['adjudication_job_id']);self.assertFalse(v['creation_link_verified'])
 def test_child_budget_is_checked_before_decoding(self):
  key=self.get()['adjudication_job_id'];self.f.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',(json.dumps({'oversized':'x'*270000}),key));v=self.get();self.assertEqual(v['reason'],'RECORD_BUDGET');self.assertFalse(v['creation_link_verified'])
 def test_unknown_parent_and_revoked_read_do_not_return_link(self):
  with self.assertRaises(ClientError):self.h.client.call('verification_followup_get',dict(parent_job_id='unknown'))
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,[])
  with self.assertRaises(ClientError):self.get()
 def test_typed_output_rejects_unearned_completion_truth_or_wrong_parent(self):
  v=self.get();args=dict(scope_id=self.f.scope,parent_job_id=self.key)
  for patch in (dict(adjudication_completion_verified=True),dict(acceptance_proven=True),dict(factual_truth_proven=True),dict(creation_link_verified=False),dict(parent_job_id='wrong')):
   with self.assertRaises(PlatformError):validate('verification_followup_get',{**v,**patch},arguments=args)

 def test_legacy_parent_does_not_get_an_invented_creation_link(self):
  self.f.store.db.execute('UPDATE jobs SET fencing_token=fencing_token+1 WHERE id=?',(self.key,))
  before=list(self.f.store.db.iterdump());v=self.get();self.assertEqual(v['proof_state'],'unbound');self.assertIsNone(v['adjudication_job_id']);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_pending_parent_never_claims_no_future_followup(self):
  import test_initial_verification_consumer as initial
  h=initial.InitialVerificationConsumerTests();h.setUp();self.addCleanup(h.doCleanups)
  value=h.client.call('verification_followup_get',dict(parent_job_id=h.task['id']));self.assertEqual(value['proof_state'],'not_saved');self.assertFalse(value['creation_link_verified']);self.assertIsNone(value['adjudication_job_id'])
