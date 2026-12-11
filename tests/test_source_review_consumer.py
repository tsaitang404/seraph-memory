"""Actual loopback MCP, durable source report retry, no provider or live service."""
import unittest
from pathlib import Path
from seraph_platform.source_review_consumer import SourceReviewConsumer
from seraph_platform.source_review_delivery import SourceReviewDelivery
from seraph_platform.client import ClientError
import test_evidence_source_reviews as fixtures
import test_evidence_review_commands as wire

class SourceConsumerTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.SourceReviewTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.h.request();self.h.agent_permissions=frozenset({'read','work'});self.ctx=wire.ReviewCommandsTests.wire(self.h);call=self.ctx.__enter__();self.addCleanup(self.ctx.__exit__,None,None,None);scope=self.h.scope
  class Client:
   scope_id=scope;binding_id='synthetic.source-consumer'
   def call(self,name,args):
    value=call(name,args,agent=True)
    if isinstance(value,dict) and value.get('isError'):raise ClientError('CLIENT_REMOTE_ERROR')
    return value
  self.client=Client();self.evaluations=0
 def evaluate(self,context,heartbeat):
  self.evaluations+=1;self.assertFalse(context['pending_source_accepted']);heartbeat();return dict(verdict='insufficient',quotes=[],reason='Synthetic source observation only')
 def journal(self,client=None):
  journal=SourceReviewDelivery(self.h.store.path.parent/'source-report.db',client or self.client);self.addCleanup(journal.close);return journal
 def test_actual_consumer_reports_once_without_modifying_original_knowledge(self):
  before=self.h.business();consumer=SourceReviewConsumer(self.client,self.evaluate,delivery=self.journal());result=consumer.run_once();self.assertEqual(result['state'],'reported');self.assertFalse(result['assessment_applied']);self.assertEqual(consumer.run_once()['state'],'idle');self.assertEqual(self.evaluations,1);self.assertEqual(before,self.h.business())
 def test_lost_success_receipt_survives_restart_and_policy_stop_without_reevaluation(self):
  real=self.client
  class LostReceipt:
   scope_id=real.scope_id;binding_id=real.binding_id
   def call(self,name,args):
    result=real.call(name,args)
    if name=='evidence_source_review_report':raise ClientError('CLIENT_TRANSPORT_ERROR')
    return result
  client=LostReceipt();journal=self.journal(client);consumer=SourceReviewConsumer(client,self.evaluate,delivery=journal)
  with self.assertRaises(ClientError):consumer.run_once()
  self.assertEqual(consumer.run_once()['state'],'report_retry_required');self.assertIsNotNone(journal.pending_report());journal.close()
  from seraph_platform.evidence_append_policy import DEFAULTS
  self.h.policy.configure(self.h.admin,self.h.scope,values=DEFAULTS,expected_revision=1,reason='Synthetic disable after report',operation_id='consumer-disable')
  restored=SourceReviewConsumer(real,lambda *_:self.fail('Do not reevaluate a saved report'),delivery=self.journal());self.assertEqual(restored.reconcile_report()['state'],'reported');self.assertIsNone(restored.delivery.pending_report());self.assertEqual(self.evaluations,1)
 def test_before_send_failure_blocks_pipeline_and_exact_retry_supersedes_closed_policy(self):
  real=self.client
  class BeforeSend:
   scope_id=real.scope_id;binding_id=real.binding_id
   def call(self,name,args):
    if name=='evidence_source_review_report':raise ClientError('CLIENT_TRANSPORT_ERROR')
    return real.call(name,args)
  client=BeforeSend();consumer=SourceReviewConsumer(client,self.evaluate,delivery=self.journal(client))
  with self.assertRaises(ClientError):consumer.run_once()
  from seraph_platform.worker import PipelineWorker
  before=list(self.h.store.db.iterdump());value=PipelineWorker(self.h.store,verification_consumer=consumer).step(self.h.admin,self.h.scope);self.assertEqual(value['state'],'blocked');self.assertEqual(before,list(self.h.store.db.iterdump()))
  from seraph_platform.evidence_append_policy import DEFAULTS
  self.h.policy.configure(self.h.admin,self.h.scope,values=DEFAULTS,expected_revision=1,reason='Synthetic disable before report',operation_id='consumer-before-disable');consumer.client=real;self.assertEqual(consumer.retry_report()['state'],'superseded');self.assertEqual(self.evaluations,1)
 def test_bad_receipt_does_not_acknowledge_or_rerun_evaluator(self):
  real=self.client
  class BadReceipt:
   scope_id=real.scope_id;binding_id=real.binding_id
   def call(self,name,args):
    r=real.call(name,args)
    return r|dict(completion_digest='0'*64) if name=='evidence_source_review_report' else r
  client=BadReceipt();consumer=SourceReviewConsumer(client,self.evaluate,delivery=self.journal(client))
  with self.assertRaises(ClientError):consumer.run_once()
  self.assertIsNotNone(consumer.delivery.pending_report());consumer.client=real;self.assertEqual(consumer.reconcile_report()['state'],'reported');self.assertEqual(self.evaluations,1)
 def test_attached_pipeline_prioritizes_existing_source_task_before_disabled_models(self):
  from seraph_platform.worker import PipelineWorker
  consumer=SourceReviewConsumer(self.client,self.evaluate);before=self.h.business();value=PipelineWorker(self.h.store,verification_consumer=consumer).step(self.h.admin,self.h.scope);self.assertEqual(value['verification']['state'],'reported');self.assertFalse(value['pipeline_work_performed']);self.assertEqual(before,self.h.business())
 def test_invalid_evaluator_quote_defers_same_job_without_recording_observation(self):
  consumer=SourceReviewConsumer(self.client,lambda *_:dict(verdict='supports',quotes=['invented'],reason='Synthetic invalid'));value=consumer.run_once();self.assertEqual(value['state'],'deferred');self.assertEqual(value['job_state'],'retry_wait');self.assertEqual(consumer.pending_status()['state'],'no_pending_report')
