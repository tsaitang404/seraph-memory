"""Durable source-support approvals are not effective evidence or borrowed authority."""
import unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.core import request_authority
from seraph_platform.coalescence_extension_decisions import ExtensionDecisions
import test_coalescence_extension_preparation as fixtures

class ExtensionDecisionsTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ExtensionPreparationTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.h.complete();self.store=self.h.store;self.scope=self.h.scope;self.admin=self.h.admin;self.agent=self.h.agent;self.api=ExtensionDecisions(self.store);self.prepared=self.h.preview();self.args=dict(extension_id=self.h.key,job_id=self.h.job,preparation_digest=self.prepared['preparation_digest'],reason='Synthetic exact source approval',operation_id='synthetic-extension-approval',confirm_approve=True)
 def approve(self,session=None,**changes):return self.api.approve(session or self.admin,self.scope,**(self.args|changes))
 def get(self,issuer=None):return self.api.get(self.agent,self.scope,principal_id=(issuer or self.admin).principal_id,operation_id=self.args['operation_id'])
 def test_native_approval_preserves_all_knowledge_rows_and_is_not_evidence(self):
  from seraph_platform.identity_fact_retention import checkpoint
  with self.store.transaction(read_only=True):before=checkpoint(self.store,self.scope,self.prepared['retained_member_ids'])
  value=self.approve();self.assertTrue(value['approval_recorded']);self.assertFalse(value['evidence_appended']);self.assertEqual(self.get()['approval'],value);self.assertTrue(self.get()['eligible_for_apply'])
  with self.store.transaction(read_only=True):self.assertEqual(before,checkpoint(self.store,self.scope,self.prepared['retained_member_ids']))
 def test_exact_retry_reuses_receipt_and_changed_operation_input_is_refused(self):
  value=self.approve();before=self.h.snapshot();self.assertEqual(self.approve(),value);self.assertEqual(before,self.h.snapshot())
  with self.assertRaises(PlatformError):self.approve(reason='Changed approval reason')
 def test_confirmation_scope_permissions_and_secret_reasons_are_checked(self):
  before=self.h.snapshot()
  for changes in (dict(confirm_approve=False),dict(preparation_digest='0'*64),dict(reason='password=synthetic-private')):
   with self.subTest(changes=changes),self.assertRaises(PlatformError):self.approve(**changes)
  with self.assertRaises(PlatformError):self.approve(self.agent)
  with request_authority([self.scope],['read','write']),self.assertRaises(PlatformError):self.approve()
  self.assertEqual(before,self.h.snapshot())
 def test_reopen_keeps_exact_approval_without_running_a_model(self):
  value=self.approve();calls=len(self.h.h.h.calls)
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as other:self.assertEqual(ExtensionDecisions(other).get(self.agent,self.scope,principal_id=self.admin.principal_id,operation_id=self.args['operation_id'])['approval'],value)
  self.assertEqual(calls,len(self.h.h.h.calls))
 def test_actual_other_approver_can_be_read_and_captured_without_impersonation(self):
  self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write','accept']);value=self.approve(self.agent)
  with self.store.transaction():
   guard=self.api.capture(self.admin,self.scope,principal_id=self.agent.principal_id,operation_id=self.args['operation_id']);self.assertEqual(guard.check(self.store,self.admin,self.scope)['approval'],value)
  self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write']);self.assertFalse(self.get(self.agent)['eligible_for_apply'])
  with self.store.transaction(),self.assertRaises(PlatformError):self.api.capture(self.admin,self.scope,principal_id=self.agent.principal_id,operation_id=self.args['operation_id'])
 def test_saved_approval_survives_as_history_but_changed_model_cannot_apply(self):
  from seraph_platform.models import ModelConfiguration
  from test_model_transport import configuration
  value=self.approve();ModelConfiguration(self.store).configure(self.admin,self.scope,values=configuration(),expected_revision=1,reason='Synthetic approval stale model',operation_id='approval-model-change');history=self.get();self.assertFalse(history['inputs_current']);self.assertFalse(history['eligible_for_apply']);self.assertEqual(history['approval'],value)
  self.assertEqual(self.approve(),value)
  with self.store.transaction(),self.assertRaises(PlatformError):self.api.capture(self.admin,self.scope,principal_id=self.admin.principal_id,operation_id=self.args['operation_id'])
 def test_late_failure_rolls_back_approval_receipt_and_outbox(self):
  before=self.h.snapshot()
  with patch.object(self.store,'_event',side_effect=RuntimeError('synthetic late failure')),self.assertRaises(RuntimeError):self.approve()
  self.assertEqual(before,self.h.snapshot())
 def test_captured_approval_cannot_survive_write_or_escape_owning_transaction(self):
  self.approve()
  with self.assertRaises(PlatformError):self.api.capture(self.admin,self.scope,principal_id=self.admin.principal_id,operation_id=self.args['operation_id'])
  with self.store.transaction():
   guard=self.api.capture(self.admin,self.scope,principal_id=self.admin.principal_id,operation_id=self.args['operation_id']);value=guard.check(self.store,self.admin,self.scope);value['approval']['request']['reason']='copy change';self.assertNotEqual(guard.check(self.store,self.admin,self.scope)['approval']['request']['reason'],'copy change');self.store.db.execute('UPDATE jobs SET updated_at=updated_at WHERE id=?',(self.h.job,))
   with self.assertRaises(PlatformError):guard.check(self.store,self.admin,self.scope)
  with self.store.transaction(),self.assertRaises(PlatformError):guard.check(self.store,self.admin,self.scope)
 def test_existing_unrelated_operation_cannot_be_used_as_approval(self):
  with self.assertRaises(PlatformError):self.api.get(self.agent,self.scope,principal_id=self.admin.principal_id,operation_id='assessment-new-source')
 def test_native_source_stop_keeps_history_but_prevents_reuse(self):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  self.args['reason']='The host state is ready.';value=self.approve();requests=ForgettingRequests(self.store);sid=self.prepared['binding']['source_id'];review=requests.plans.preview(self.admin,self.scope,source_id=sid);request=requests.record(self.admin,self.scope,review=review,reason='Synthetic approval source stop',operation_id='approval-stop-request',confirm_record_only=True);ForgettingStop(requests).apply(self.admin,self.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic approval local source stop',operation_id='approval-source-stop',confirm_local_stop=True)
  history=self.get();self.assertTrue(history['approval_content_suppressed']);self.assertFalse(history['original_receipt_returned']);self.assertEqual(history['approval']['operation_id'],value['operation_id']);self.assertFalse(history['eligible_for_apply']);self.assertTrue(history['evidence_apply_implemented']);self.assertTrue(history['evidence_apply_public']);self.assertNotIn('The host state is ready.',str(history))
  with self.assertRaises(PlatformError):self.approve()
  with self.store.transaction(),self.assertRaises(PlatformError):self.api.capture(self.admin,self.scope,principal_id=self.admin.principal_id,operation_id=self.args['operation_id'])
 def test_final_native_readback_failure_rolls_back_already_inserted_receipt(self):
  before=self.h.snapshot();native=self.api._native
  def refuse_after_read(*args,**kwargs):
   native(*args,**kwargs);raise RuntimeError('synthetic post-receipt readback failure')
  with patch.object(self.api,'_native',side_effect=refuse_after_read),self.assertRaises(RuntimeError):self.approve()
  self.assertEqual(before,self.h.snapshot())
 def test_scope_read_ceiling_prevents_reading_or_capturing_another_scopes_approval(self):
  self.approve();other=self.store.create_scope(self.admin,'synthetic approval other scope')
  with request_authority([other],['read','write','accept']),self.assertRaises(PlatformError):self.get()
  with request_authority([self.scope],['read']),self.store.transaction(),self.assertRaises(PlatformError):self.api.capture(self.admin,self.scope,principal_id=self.admin.principal_id,operation_id=self.args['operation_id'])
 def test_missing_immutable_operation_guard_refuses_approval_and_history(self):
  self.approve()
  with self.store.transaction():
   self.store.db.execute('DROP TRIGGER immutable_operations_update')
  with self.assertRaises(PlatformError) as error:self.get()
  self.assertEqual(error.exception.code,'EXTENSION_APPROVAL_UNPROVEN')
  with self.assertRaises(PlatformError):self.approve(operation_id='synthetic-second-approval')
