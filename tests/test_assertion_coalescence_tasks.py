"""Durable input review worker uses actual queue authority and lease fences."""
import unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError,Session
from seraph_platform.core import request_authority
from seraph_platform.assertion_coalescence_tasks import CoalescenceInputTasks,KIND
from seraph_platform.identity_fact_retention import checkpoint
import test_assertion_coalescence_preparation as fixtures

class CoalescenceInputTaskTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoalescencePreparationTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.store=self.f.store;self.receipt=self.h.prepare();self.tasks=CoalescenceInputTasks(self.store)
 def enqueue(self):return self.tasks.enqueue(self.f.f.admin,self.f.f.scope,preparation_operation_id=self.receipt['operation_id'],confirm_enqueue=True)
 def process(self,**kwargs):return self.tasks.run_one(self.f.f.admin,self.f.f.scope,**kwargs)
 def test_durable_single_job_completes_as_input_observation_only(self):
  with self.store.transaction(read_only=True):before=checkpoint(self.store,self.f.f.scope,[self.f.a,self.f.b])
  first=self.enqueue();self.assertEqual(first['kind'],KIND);self.assertEqual(first['state'],'queued');self.assertEqual(first,self.enqueue());done=self.process(job_id=first['id']);self.assertEqual(done['state'],'succeeded');self.assertTrue(done['result']['inputs_revalidated']);self.assertFalse(done['result']['semantic_equivalence_proven']);self.assertFalse(done['result']['coalescence_authorized']);self.assertFalse(done['result']['evidence_adopted']);self.assertEqual(self.enqueue()['id'],first['id']);self.assertEqual(self.process()['state'],'idle')
  with self.store.transaction(read_only=True):self.assertEqual(before,checkpoint(self.store,self.f.f.scope,[self.f.a,self.f.b]))
  self.assertTrue(self.h.inspect()['inputs_current'])
 def test_restart_and_expired_generation_recovery_are_fenced(self):
  job=self.enqueue();lease=self.tasks.queue.claim(self.f.f.admin,self.f.f.scope,job_id=job['id'],lease_seconds=1);now=self.store.clock();self.store.clock=lambda:now+2
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as other:
   done=CoalescenceInputTasks(other).run_one(self.f.f.admin,self.f.f.scope,job_id=job['id']);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['attempts'],2)
  before=self.f.snapshot()
  with self.assertRaises(PlatformError) as caught:self.tasks.queue.complete(self.f.f.admin,self.f.f.scope,job['id'],lease['fencing_token'],result={})
  self.assertEqual(caught.exception.code,'STALE_LEASE');self.assertEqual(before,self.f.snapshot())
 def test_stale_lock_prevents_claim_and_retires_job(self):
  job=self.enqueue();self.h.lock();self.assertEqual(self.process(job_id=job['id'])['state'],'idle');self.assertEqual(self.tasks.queue.get(self.f.f.admin,self.f.f.scope,job['id'])['state'],'superseded')
 def test_change_between_claim_and_completion_is_rechecked(self):
  job=self.enqueue();complete=self.tasks.queue.complete
  def changed(*args,**kwargs):self.h.lock();return complete(*args,**kwargs)
  with patch.object(self.tasks.queue,'complete',side_effect=changed):done=self.process(job_id=job['id'])
  self.assertEqual(done['state'],'superseded');self.assertIsNone(done['result'])
 def test_completion_failure_rolls_back_claim_and_can_retry(self):
  job=self.enqueue();before=self.f.snapshot()
  with patch.object(self.tasks.queue,'complete',side_effect=RuntimeError('Synthetic input review failure')),self.assertRaises(RuntimeError):self.process(job_id=job['id'])
  self.assertEqual(before,self.f.snapshot());self.assertEqual(self.process(job_id=job['id'])['state'],'succeeded')
 def test_generic_queue_cannot_impersonate_receipt_owner(self):
  job=self.enqueue();other=Session(self.store.provision_principal(self.f.f.admin,'Synthetic independent administrator',admin=True));before=self.tasks.queue.get(self.f.f.admin,self.f.f.scope,job['id'])
  self.assertIsNone(self.tasks.queue.claim(other,self.f.f.scope,job_id=job['id']));self.assertEqual(before,self.tasks.queue.get(self.f.f.admin,self.f.f.scope,job['id']));self.assertEqual(self.process(job_id=job['id'])['state'],'idle')
  # Provisioning is a real non-queue native mutation: it conservatively makes
  # the old preparation stale, even though the unrelated caller did not retire it.
  self.assertEqual(self.tasks.queue.get(self.f.f.admin,self.f.f.scope,job['id'])['state'],'superseded')
 def test_missing_read_authority_does_not_supersede_a_valid_job(self):
  job=self.enqueue();before=self.f.snapshot()
  with request_authority([self.f.f.scope],['work']),self.assertRaises(PlatformError):self.tasks.queue.claim(self.f.f.admin,self.f.f.scope,job_id=job['id'])
  self.assertEqual(before,self.f.snapshot());self.assertEqual(self.process(job_id=job['id'])['state'],'succeeded')
 def test_confirmation_and_real_admin_required_for_enqueue(self):
  before=self.f.snapshot()
  with self.assertRaises(PlatformError):self.tasks.enqueue(self.f.f.admin,self.f.f.scope,preparation_operation_id=self.receipt['operation_id'])
  with self.assertRaises(PlatformError):self.tasks.enqueue(self.f.f.agent,self.f.f.scope,preparation_operation_id=self.receipt['operation_id'],confirm_enqueue=True)
  self.assertEqual(before,self.f.snapshot())
 def test_payload_fingerprint_change_supersedes_instead_of_adopting(self):
  job=self.enqueue()
  from seraph_platform.core import encode
  payload=dict(job['payload'],preparation_digest='0'*64)
  with self.store.transaction():self.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',(encode(payload),job['id']))
  self.assertEqual(self.process(job_id=job['id'])['state'],'idle');self.assertEqual(self.tasks.queue.get(self.f.f.admin,self.f.f.scope,job['id'])['state'],'superseded')

 def test_malformed_task_payload_retires_safely_without_actor_switch(self):
  job=self.enqueue()
  with self.store.transaction():self.store.db.execute("UPDATE jobs SET payload_json='[]' WHERE id=?",(job['id'],))
  self.assertEqual(self.process(job_id=job['id'])['state'],'idle');self.assertEqual(self.tasks.queue.get(self.f.f.admin,self.f.f.scope,job['id'])['state'],'superseded')

 def test_default_worker_consumes_explicit_review_without_model_configuration(self):
  from seraph_platform.worker import PipelineWorker
  job=self.enqueue();worker=PipelineWorker(self.store);self.assertFalse(worker.transport.enabled);result=worker.step(self.f.f.admin,self.f.f.scope)
  self.assertEqual(result['state'],'stepped');self.assertFalse(result['model_called']);self.assertEqual(result['coalescence_input_review']['state'],'succeeded');self.assertEqual(result['coalescence_input_review']['id'],job['id']);self.assertFalse(result['coalescence_input_review']['result']['evidence_adopted'])
 def test_foreign_administrator_scanning_does_not_invalidate_fresh_owner_work(self):
  other=Session(self.store.provision_principal(self.f.f.admin,'Synthetic existing second administrator',admin=True))
  # Refresh explicitly after principal creation so only the queue scan occurs
  # between this native preparation and completion by its original actor.
  self.receipt=self.h.prepare(preview_digest=self.h.preview()['plan_digest'],operation_id='fresh-owner-preparation')
  job=self.enqueue();self.assertIsNone(self.tasks.queue.claim(other,self.f.f.scope,job_id=job['id']));self.assertEqual(self.tasks.queue.get(self.f.f.admin,self.f.f.scope,job['id'])['state'],'queued');self.assertEqual(self.process(job_id=job['id'])['state'],'succeeded')
