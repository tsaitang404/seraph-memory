"""Append preparations bind native observations and cannot survive transaction changes."""
import json,unittest
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.coalescence_extension_preparation import ExtensionPreparation
from seraph_platform.coalescence_adoption_states import CoalescenceAdoptionStates
import test_coalescence_extension_tasks as fixtures

class ExtensionPreparationTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ExtensionTasksTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.job=self.h.job;self.key=self.h.h.entry['extension_id'];self.api=ExtensionPreparation(self.store)
 def complete(self):self.h.api.run_one(self.admin,self.scope,job_id=self.job)
 def preview(self):return self.api.preview(self.agent,self.scope,extension_id=self.key,job_id=self.job)
 def capture(self,preview,session=None):return self.api.capture(session or self.admin,self.scope,extension_id=self.key,job_id=self.job,expected_digest=preview['preparation_digest'])
 def snapshot(self):return list(self.store.db.iterdump())
 def test_current_native_observation_produces_read_only_exact_preparation(self):
  self.complete();before=self.snapshot();value=self.preview();self.assertFalse(value['executable']);self.assertFalse(value['independence_proven']);self.assertTrue(value['adoption_baseline_update_required']);self.assertEqual(value['extension_id'],self.key);self.assertTrue(value['retained_member_ids']);self.assertEqual(before,self.snapshot())
 def test_queued_task_and_different_extension_are_refused(self):
  with self.assertRaises(PlatformError):self.preview()
  self.complete()
  with self.assertRaises(PlatformError):self.api.preview(self.agent,self.scope,extension_id='ce:unrelated',job_id=self.job)
 def test_contradicting_observation_never_enters_support_path(self):
  h=self.h.h;context=h.api._snapshot(self.agent,self.scope,self.key)[0];h.raw=json.dumps(h.response(context)|dict(verdict='contradicts'));self.complete()
  with self.assertRaises(PlatformError) as error:self.preview()
  self.assertEqual(error.exception.code,'EXTENSION_SUPPORT_REVIEW_REQUIRED')
 def test_capture_requires_current_accept_permission_and_owning_writer(self):
  self.complete();value=self.preview();before=self.snapshot()
  with self.assertRaises(PlatformError):self.capture(value)
  with self.store.transaction(read_only=True),self.assertRaises(PlatformError):self.capture(value)
  with self.store.transaction(),self.assertRaises(PlatformError):self.capture(value,self.agent)
  with request_authority([self.scope],['read','write']),self.store.transaction(),self.assertRaises(PlatformError):self.capture(value)
  self.assertEqual(before,self.snapshot())
 def test_guard_is_invalid_after_write_rollback_new_transaction_and_caller_change(self):
  self.complete();value=self.preview()
  with self.store.transaction():
   guard=self.capture(value);self.assertEqual(guard.check(self.store,self.admin,self.scope),value)
   with self.assertRaises(PlatformError):guard.check(self.store,self.agent,self.scope)
   self.store.db.execute('UPDATE jobs SET updated_at=updated_at WHERE id=?',(self.job,))
   with self.assertRaises(PlatformError):guard.check(self.store,self.admin,self.scope)
  with self.store.transaction():
   with self.assertRaises(PlatformError):guard.check(self.store,self.admin,self.scope)
 def test_returned_guard_document_does_not_alias_internal_seal(self):
  self.complete();value=self.preview()
  with self.store.transaction():
   guard=self.capture(value);copy=guard.check(self.store,self.admin,self.scope);copy['binding']['source_revision']=999;self.assertEqual(guard.check(self.store,self.admin,self.scope),value)
 def test_stale_digest_and_paused_adoption_fail_without_writes(self):
  self.complete();value=self.preview();before=self.snapshot()
  with self.store.transaction(),self.assertRaises(PlatformError):self.capture(value|dict(preparation_digest='0'*64))
  self.assertEqual(before,self.snapshot());CoalescenceAdoptionStates(self.store).set(self.admin,self.scope,adoption_id=value['adoption_id'],expected_revision=0,state='paused',reason='Synthetic preparation hold',operation_id='extension-preparation-hold',confirm_state=True)
  with self.assertRaises(PlatformError):self.preview()
 def test_guard_cannot_cross_rollback(self):
  self.complete();value=self.preview();guard=None
  try:
   with self.store.transaction():guard=self.capture(value);raise RuntimeError('synthetic rollback')
  except RuntimeError:pass
  with self.store.transaction(),self.assertRaises(PlatformError):guard.check(self.store,self.admin,self.scope)
 def test_declared_provenance_change_invalidates_preview_without_inventing_independent_votes(self):
  from seraph_platform.trust import EvidenceTrust
  self.complete();value=self.preview();sid=value['binding']['source_id'];EvidenceTrust(self.store).source_attest(self.admin,self.scope,sid,source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic.extension-review',origin_ref='fixture://extension-review',reason='Synthetic declared origin only',operation_id='extension-preparation-attest')
  current=self.preview();self.assertNotEqual(value['preparation_digest'],current['preparation_digest']);self.assertFalse(current['independence_proven'])
  with self.store.transaction(),self.assertRaises(PlatformError):self.capture(value)
 def test_native_source_stop_refuses_preview_and_capture(self):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  self.complete();value=self.preview();sid=value['binding']['source_id'];requests=ForgettingRequests(self.store);review=requests.plans.preview(self.admin,self.scope,source_id=sid);request=requests.record(self.admin,self.scope,review=review,reason='Synthetic append source stop',operation_id='append-source-stop-request',confirm_record_only=True);ForgettingStop(requests).apply(self.admin,self.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic append local source stop',operation_id='append-source-stop',confirm_local_stop=True)
  before=self.snapshot()
  with self.assertRaises(PlatformError):self.preview()
  with self.store.transaction(),self.assertRaises(PlatformError):self.capture(value)
  self.assertEqual(before,self.snapshot())
 def test_permission_ceiling_rechecked_by_guard_and_history_survives_reopen(self):
  from contextlib import closing
  from seraph_platform import PlatformStore
  self.complete();value=self.preview()
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as other:self.assertEqual(ExtensionPreparation(other).preview(self.agent,self.scope,extension_id=self.key,job_id=self.job),value)
  with self.store.transaction():
   guard=self.capture(value)
   with request_authority([self.scope],['read']),self.assertRaises(PlatformError):guard.check(self.store,self.admin,self.scope)
 def test_model_revision_change_refuses_saved_observation_and_old_preparation(self):
  from seraph_platform.models import ModelConfiguration
  from test_model_transport import configuration
  self.complete();value=self.preview();ModelConfiguration(self.store).configure(self.admin,self.scope,values=configuration(),expected_revision=1,reason='Synthetic append model revision change',operation_id='append-model-revision')
  before=self.snapshot()
  with self.assertRaises(PlatformError):self.preview()
  with self.store.transaction(),self.assertRaises(PlatformError):self.capture(value)
  self.assertEqual(before,self.snapshot())
