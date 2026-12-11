"""Decision cancellation invalidates prepared support without erasing history."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import request_authority,fail
from seraph_platform.source_adjudication_withdrawal import SourceAdjudicationWithdrawal
from seraph_platform.evidence_review_commands import EvidenceReviewCommands
from seraph_platform.coalescence_extension_apply import ExtensionApply
import test_source_review_adjudication as fixtures

class WithdrawalTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.SourceAdjudicationTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.h.decide();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.job=self.h.job;self.api=SourceAdjudicationWithdrawal(self.store)
 def args(self):return dict(source_review_job_id=self.job,expected_digest=self.api.preview(self.admin,self.scope,source_review_job_id=self.job)['preview_digest'],reason='Synthetic unconsumed decision cancellation',operation_id='withdraw-owner-decision',confirm_withdraw=True)
 def test_withdraw_invalidates_saved_approval_preserves_original_and_replays(self):
  review=EvidenceReviewCommands(self.store);p=review.prepare(self.agent,self.scope,extension_id=self.h.h.key,job_id=self.job);a=review.approve(self.admin,self.scope,extension_id=self.h.h.key,job_id=self.job,preparation_digest=p['preparation_digest'],reason='Synthetic approval before withdrawal',operation_id='pre-withdraw-approve',confirm_approve=True)
  before=self.h.h.business();native=self.h.api._native
  with self.store.transaction(read_only=True):original=native(self.admin,self.scope,self.job)
  args=self.args();value=self.api.apply(self.admin,self.scope,**args);self.assertTrue(value['withdrawn']);self.assertEqual(before,self.h.h.business());status=self.h.api.get(self.agent,self.scope,source_review_job_id=self.job);self.assertFalse(status['eligible_for_preparation']);self.assertIsNone(status['observation'])
  with self.store.transaction(read_only=True):self.assertEqual(original,native(self.admin,self.scope,self.job))
  snapshot=list(self.store.db.iterdump());self.assertEqual(value,self.api.apply(self.admin,self.scope,**args));self.assertEqual(snapshot,list(self.store.db.iterdump()))
  with self.assertRaises(PlatformError):review.prepare(self.agent,self.scope,extension_id=self.h.h.key,job_id=self.job)
  with self.assertRaises(PlatformError):ExtensionApply(self.store).apply(self.admin,self.scope,approval_principal_id=a['approval_principal_id'],approval_operation_id=a['approval_operation_id'],reason='Synthetic rejected stale approval',operation_id='withdrawn-apply',confirm_apply=True)
  self.assertEqual(snapshot,list(self.store.db.iterdump()))
 def test_actual_authority_and_exact_preview_required(self):
  args=self.args();before=list(self.store.db.iterdump())
  with request_authority([self.scope],['read','write','work']),self.assertRaises(PlatformError):self.api.apply(self.admin,self.scope,**args)
  with self.assertRaises(PlatformError):self.api.apply(self.agent,self.scope,**args)
  with self.assertRaises(PlatformError):self.api.apply(self.admin,self.scope,**(args|dict(expected_digest='0'*64)))
  with self.assertRaises(PlatformError):self.api.apply(self.admin,self.scope,**(args|dict(confirm_withdraw=False)))
  self.assertEqual(before,list(self.store.db.iterdump()))
 def test_audit_failure_rolls_back_both_receipts(self):
  args=self.args();before=list(self.store.db.iterdump());event=self.store._event
  def refuse(*a,**kw):
   event(*a,**kw)
   if a[4]=='assertion.evidence_source_adjudication_withdrawn':raise RuntimeError('Synthetic late withdrawal failure')
  with patch.object(self.store,'_event',side_effect=refuse),self.assertRaises(RuntimeError):self.api.apply(self.admin,self.scope,**args)
  self.assertEqual(before,list(self.store.db.iterdump()));self.assertTrue(self.h.api.get(self.agent,self.scope,source_review_job_id=self.job)['eligible_for_preparation']);self.api.apply(self.admin,self.scope,**args)
 def test_consumed_support_refused_even_when_report_inputs_stale(self):
  review=EvidenceReviewCommands(self.store);p=review.prepare(self.agent,self.scope,extension_id=self.h.h.key,job_id=self.job);a=review.approve(self.admin,self.scope,extension_id=self.h.h.key,job_id=self.job,preparation_digest=p['preparation_digest'],reason='Synthetic append approval',operation_id='consumed-approve',confirm_approve=True);ExtensionApply(self.store).apply(self.admin,self.scope,approval_principal_id=a['approval_principal_id'],approval_operation_id=a['approval_operation_id'],reason='Synthetic consumed support',operation_id='consumed-apply',confirm_apply=True)
  p=self.api.preview(self.admin,self.scope,source_review_job_id=self.job);self.assertTrue(p['compensation_required']);self.assertFalse(p['executable']);before=list(self.store.db.iterdump())
  with self.assertRaises(PlatformError) as error:self.api.apply(self.admin,self.scope,**self.args())
  self.assertEqual(error.exception.code,'SOURCE_ADJUDICATION_COMPENSATION_REQUIRED');self.assertEqual(before,list(self.store.db.iterdump()))
 def test_public_output_failure_is_atomic_and_exact_retry_succeeds(self):
  import test_evidence_review_commands as wire
  from seraph_platform.tool_outputs import validate
  args=self.args();self.agent_permissions=frozenset({'read','work'})
  def refuse(name,value,**kwargs):
   validate(name,value,**kwargs)
   if name=='evidence_source_adjudication_withdraw':fail('OUTPUT_CONTRACT_INVALID','Synthetic withdrawal output rejection')
  with wire.ReviewCommandsTests.wire(self) as call:
   p=call('evidence_source_adjudication_withdrawal_preview',dict(source_review_job_id=self.job));self.assertTrue(p['executable']);before=list(self.store.db.iterdump())
   with patch('seraph_platform.tool_outputs.validate',side_effect=refuse):self.assertTrue(call('evidence_source_adjudication_withdraw',args)['isError'])
   self.assertEqual(before,list(self.store.db.iterdump()));self.assertTrue(call('evidence_source_adjudication_withdraw',args)['withdrawn']);self.assertFalse(call('evidence_source_adjudication_get',dict(source_review_job_id=self.job),agent=True)['eligible_for_preparation'])
 def test_stopped_policy_does_not_prevent_owner_cancellation(self):
  from seraph_platform.evidence_append_policy import DEFAULTS
  self.h.h.policy.configure(self.admin,self.scope,values=DEFAULTS,expected_revision=1,reason='Synthetic policy off before cancellation',operation_id='withdraw-policy-off')
  self.assertTrue(self.api.preview(self.admin,self.scope,source_review_job_id=self.job)['executable']);self.api.apply(self.admin,self.scope,**self.args());self.assertFalse(self.h.api.get(self.agent,self.scope,source_review_job_id=self.job)['eligible_for_preparation'])
 def test_lost_success_reconciles_after_decision_withdrawal_without_reevaluation(self):
  import test_source_adjudication_consumer as consumers
  from seraph_platform.source_adjudication_consumer import SourceAdjudicationConsumer
  from seraph_platform.client import ClientError
  h=consumers.SourceAdjudicationConsumerTests();self.addCleanup(h.doCleanups);h.setUp();real=h.client
  class Lost:
   binding_id=real.binding_id;scope_id=real.scope_id
   def call(self,name,args):
    result=real.call(name,args)
    if name=='evidence_source_adjudication_task_report':raise ClientError('CLIENT_TRANSPORT_ERROR')
    return result
  lost=Lost();journal=h.journal(lost)
  with self.assertRaises(ClientError):SourceAdjudicationConsumer(lost,h.evaluate,delivery=journal).run_once()
  api=SourceAdjudicationWithdrawal(h.h.store);p=api.preview(h.h.admin,h.h.scope,source_review_job_id=h.h.parent);api.apply(h.h.admin,h.h.scope,source_review_job_id=h.h.parent,expected_digest=p['preview_digest'],reason='Synthetic cancellation before acknowledgement',operation_id='cancel-before-ack',confirm_withdraw=True)
  status=h.h.api.get(h.h.agent,h.h.scope,job_id=h.h.job);self.assertFalse(status['inputs_current']);self.assertIsNone(status['observation']);self.assertIsNotNone(status['decision_receipt']);journal.close()
  consumer=SourceAdjudicationConsumer(real,lambda *_:self.fail('withdrawal must not reevaluate'),delivery=h.journal());self.assertEqual(consumer.reconcile_report()['state'],'reported');self.assertEqual(h.count,1);self.assertEqual(consumer.run_once()['state'],'idle')
