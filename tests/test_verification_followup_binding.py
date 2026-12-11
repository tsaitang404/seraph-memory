"""A followup edge needs original native creation, not two matching task IDs."""
import unittest,json
from unittest.mock import patch
import test_adjudication_consumer as fixtures
from seraph_platform.verification_followup_binding import inspect
from seraph_platform import PlatformError

class VerificationFollowupBindingTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjudicationConsumerTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.parent_id=self.h.proposal['job_id'];self.parent=self.h.client.call('verification_get',dict(job_id=self.parent_id));self.child_id=self.parent['result']['adjudication_job_id']
 def proof(self):
  parent=self.h.client.call('verification_get',dict(job_id=self.parent_id));child=self.h.client.call('verification_get',dict(job_id=self.child_id))
  with self.f.store.transaction(read_only=True):return inspect(self.f.store,self.f.scope,parent,child)
 def test_real_creation_proof_is_read_only_and_does_not_prove_adjudication(self):
  before=list(self.f.store.db.iterdump());p=self.proof();self.assertTrue(p['creation_link_verified']);self.assertFalse(p['adjudication_completed']);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_child_payload_cannot_be_replaced_even_with_same_task_id(self):
  child=self.h.client.call('verification_get',dict(job_id=self.child_id));child['payload']['proposal']['confidence']=.99
  self.f.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',(json.dumps(child['payload']),self.child_id))
  with self.assertRaises(PlatformError):self.proof()
 def test_child_input_digest_cannot_adopt_original_creation(self):
  self.f.store.db.execute('UPDATE jobs SET input_digest=? WHERE id=?',('0'*64,self.child_id))
  with self.assertRaises(PlatformError):self.proof()
 def test_later_adjudication_completion_preserves_original_creation_link(self):
  from seraph_platform.verification_consumer import AdjudicationConsumer
  self.h.allow();AdjudicationConsumer(self.h.client,self.h.evaluator).run_once()
  p=self.proof();self.assertTrue(p['creation_link_verified']);self.assertFalse(p['adjudication_completed'])
 def test_legacy_parent_generation_has_no_invented_link(self):
  child=self.h.client.call('verification_get',dict(job_id=self.child_id));self.parent['fencing_token']+=1
  with self.f.store.transaction(read_only=True):self.assertIsNone(inspect(self.f.store,self.f.scope,self.parent,child))
 def initial(self):
  import test_initial_verification_consumer as initial
  from seraph_platform.verification import Verification
  h=initial.InitialVerificationConsumerTests();h.setUp();self.addCleanup(h.doCleanups)
  api=Verification(h.f.store);job=api.claim(h.f.agent,h.f.scope);context=api.context(h.f.agent,h.f.scope,job['id'])
  submission=dict(outcome='uncertain',confidence=.2,evidence=context['assertion']['evidence'],reason='Synthetic followup creation inspection',apply_assessment=False)
  return h,api,job,submission
 def test_followup_binding_failure_rolls_back_child_and_parent_report(self):
  h,api,job,s=self.initial();before=h.f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0]
  with patch('seraph_platform.verification_followup_binding.bind',side_effect=RuntimeError('Synthetic interrupted linkage')):
   with self.assertRaises(RuntimeError):api.report(h.f.agent,h.f.scope,job['id'],job['fencing_token'],**s)
  current=api.get(h.f.agent,h.f.scope,job['id']);self.assertEqual(current['state'],'running');self.assertIsNone(current['result']);self.assertEqual(h.f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],before)
 def test_existing_matching_child_cannot_be_adopted_as_new_native_creation(self):
  from seraph_platform.core import digest
  from seraph_platform.queue import JobQueue
  h,api,job,s=self.initial()
  occupied=JobQueue(h.f.store).enqueue(h.f.owner,h.f.scope,kind='knowledge.adjudicate',dedupe_key=f"adjudicate:{job['id']}:{digest(s)}",payload={**job['payload'],'report_job_id':job['id'],'proposal':s,'reporter_id':h.f.agent.principal_id},input_versions=job['input_versions'])
  before=list(h.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as error:api.report(h.f.agent,h.f.scope,job['id'],job['fencing_token'],**s)
  self.assertEqual(error.exception.code,'MAPPING_INTEGRITY');self.assertEqual(before,list(h.f.store.db.iterdump()));self.assertIsNone(api.get(h.f.agent,h.f.scope,job['id'])['result'])
