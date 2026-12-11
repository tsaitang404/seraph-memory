"""Actual two-identity MCP consumers complete a fresh round after cancellation."""
import unittest
from seraph_platform.source_review_consumer import SourceReviewConsumer
from seraph_platform.source_review_delivery import SourceReviewDelivery
from seraph_platform.source_adjudication_consumer import SourceAdjudicationConsumer
from seraph_platform.coalescence_extension_tasks import ExtensionAssessmentTasks
from seraph_platform.source_adjudication_withdrawal import SourceAdjudicationWithdrawal
from seraph_platform.source_review_reevaluation import SourceReviewReevaluation
from seraph_platform.trust import EvidenceTrust
from seraph_platform.worker import PipelineWorker
from seraph_platform.evidence_append_scanner import EvidenceAppendScanner
from seraph_platform.client import ClientError
import test_evidence_source_reviews as fixtures
import test_source_review_adjudication as native
import test_evidence_review_commands as wire

class ReevaluationPipelineTests(unittest.TestCase):
 def test_cancel_then_fresh_observer_lost_response_reconcile_owner_and_native_append(self):
  h=fixtures.SourceReviewTests();self.addCleanup(h.doCleanups);h.setUp();native.SourceAdjudicationTests()._verify_native_confidence(h);EvidenceTrust(h.store).source_attest(h.admin,h.scope,h.h.h.source,source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic.reevaluation-source',origin_ref='fixture://reevaluation-source',reason='Synthetic verified source',operation_id='reevaluation-source-attest');tasks=ExtensionAssessmentTasks(h.store,transport=h.h.h.h.transport);job=tasks.enqueue(h.admin,h.scope,extension_id=h.key);tasks.run_one(h.admin,h.scope,job_id=job['id']);h.request();h.agent_permissions=frozenset({'read','work'});before=h.business();scope=h.scope
  with wire.ReviewCommandsTests.wire(h) as call:
   class Agent:
    scope_id=scope;binding_id='synthetic.reevaluation-source-agent'
    def call(self,name,args):
     value=call(name,args,agent=True)
     if isinstance(value,dict) and value.get('isError'):raise ClientError('CLIENT_REMOTE_ERROR')
     return value
   class Owner:
    scope_id=scope;binding_id='synthetic.reevaluation-source-owner'
    def call(self,name,args):
     value=call(name,args)
     if isinstance(value,dict) and value.get('isError'):raise ClientError('CLIENT_REMOTE_ERROR')
     return value
   observer=SourceReviewConsumer(Agent(),lambda c,b:dict(verdict='insufficient',quotes=[],reason='Synthetic first uncertain observation'));self.assertEqual(observer.run_once()['state'],'reported');judge=SourceAdjudicationConsumer(Owner(),lambda c,b:dict(verdict='supports',quotes=['The host state is ready.'],reason='Synthetic first independent decision'));self.assertEqual(judge.run_once()['state'],'reported');parent=call('evidence_source_review_current',dict(extension_id=h.key))['job_id'];p=call('evidence_source_adjudication_withdrawal_preview',dict(source_review_job_id=parent));self.assertTrue(call('evidence_source_adjudication_withdraw',dict(source_review_job_id=parent,expected_digest=p['preview_digest'],reason='Synthetic cancel before consume',operation_id='pipeline-cancel',confirm_withdraw=True))['withdrawn']);p=call('evidence_source_review_reevaluation_preview',dict(source_review_job_id=parent));child=call('evidence_source_review_reevaluate',dict(source_review_job_id=parent,expected_digest=p['preview_digest'],reason='Synthetic explicit reevaluation',operation_id='pipeline-reevaluate',confirm_request=True))['job_id']
   # Dispatching the normal scanner must reuse this generation, not the old one.
   blocked=EvidenceAppendScanner(h.store).step(h.admin,h.scope);self.assertEqual(blocked['applied'],0);self.assertEqual(next(item for item in blocked['items'] if item['extension_id']==h.key)['source_review_job_id'],child);self.assertEqual(call('evidence_source_review_current',dict(extension_id=h.key))['job_id'],child)
   real=Agent();calls=[]
   class Lost:
    scope_id=scope;binding_id=real.binding_id
    def call(self,name,args):
     value=real.call(name,args)
     if name=='evidence_source_review_report':raise ClientError('CLIENT_TRANSPORT_ERROR')
     return value
   def evaluate(context,heartbeat):
    calls.append(context['job_id']);heartbeat();return dict(verdict='supports',quotes=['The host state is ready.'],reason='Synthetic fresh observer report')
   lost=Lost();journal=SourceReviewDelivery(h.store.path.parent/'reevaluation-report.db',lost);self.addCleanup(journal.close);consumer=SourceReviewConsumer(lost,evaluate,delivery=journal)
   with self.assertRaises(ClientError):consumer.run_once()
   journal.close();restored=SourceReviewDelivery(h.store.path.parent/'reevaluation-report.db',real);self.addCleanup(restored.close);consumer=SourceReviewConsumer(real,lambda *_:self.fail('must reconcile saved report'),delivery=restored);self.assertEqual(consumer.reconcile_report()['state'],'reported');self.assertEqual(calls,[child]);self.assertEqual(judge.run_once()['state'],'reported');value=PipelineWorker(h.store).step(h.admin,h.scope);self.assertEqual(value['automatic_evidence']['applied'],1);self.assertEqual(call('evidence_review_get',dict(extension_id=h.key),agent=True)['state'],'active_support');self.assertFalse(call('evidence_source_adjudication_get',dict(source_review_job_id=parent))['eligible_for_preparation']);self.assertEqual(before['review_revisions'],h.business()['review_revisions']);self.assertEqual(before['acceptances'],h.business()['acceptances']);self.assertEqual(len(before['assertions']),len(h.business()['assertions']))
