"""A saved unacknowledged owner report stays reconcilable after compensation."""
import unittest
from seraph_platform.client import ClientError
from seraph_platform.source_adjudication_consumer import SourceAdjudicationConsumer
from seraph_platform.evidence_review_commands import EvidenceReviewCommands
from seraph_platform.coalescence_extension_apply import ExtensionApply
from seraph_platform.source_compensation_execution import SourceCompensationExecution
import test_source_adjudication_consumer as fixtures
class ConsumerRecoveryTests(unittest.TestCase):
 def test_actual_two_identity_mcp_report_loss_compensation_and_private_journal_recovery(self):
  h=fixtures.SourceAdjudicationConsumerTests();self.addCleanup(h.doCleanups);h.setUp();f=h.h;real=h.client
  class Lost:
   binding_id=real.binding_id;scope_id=real.scope_id
   def call(self,name,args):
    value=real.call(name,args)
    if name=='evidence_source_adjudication_task_report':raise ClientError('CLIENT_TRANSPORT_ERROR')
    return value
  lost=Lost();journal=h.journal(lost);consumer=SourceAdjudicationConsumer(lost,h.evaluate,delivery=journal)
  with self.assertRaises(ClientError):consumer.run_once()
  self.assertEqual(consumer.pending_status()['state'],'report_retry_required');extension=f.h.h.key;review=EvidenceReviewCommands(f.store);p=review.prepare(f.agent,f.scope,extension_id=extension,job_id=f.parent);a=review.approve(f.admin,f.scope,extension_id=extension,job_id=f.parent,preparation_digest=p['preparation_digest'],reason='Synthetic approval after actual owner report',operation_id='consumer-compensation-approve',confirm_approve=True);ExtensionApply(f.store).apply(f.admin,f.scope,approval_principal_id=a['approval_principal_id'],approval_operation_id=a['approval_operation_id'],reason='Synthetic consume before report acknowledgement',operation_id='consumer-compensation-append',confirm_apply=True);api=SourceCompensationExecution(f.store);p=api.preview(f.admin,f.scope,source_review_job_id=f.parent);receipt=api.apply(f.admin,f.scope,source_review_job_id=f.parent,expected_digest=p['preview_digest'],reason='Synthetic atomic compensation before acknowledgement',operation_id='consumer-compensate',confirm_compensate=True);journal.close()
  restored=SourceAdjudicationConsumer(real,lambda *_:self.fail('must acknowledge the saved report without reevaluation'),delivery=h.journal());self.assertEqual(restored.reconcile_report()['state'],'reported');self.assertEqual(h.count,1);self.assertEqual(restored.pending_status()['state'],'no_pending_report');status=real.call('evidence_source_adjudication_task_get',dict(job_id=f.job));self.assertFalse(status['inputs_current']);self.assertIsNone(status['observation']);self.assertIsNotNone(status['decision_receipt']);saved=h.call('evidence_source_compensation_get',dict(source_review_job_id=f.parent),agent=True);self.assertEqual(saved['receipt'],receipt);self.assertFalse(saved['current_state_checked'])
