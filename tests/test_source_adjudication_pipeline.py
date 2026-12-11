"""Synthetic complete automatic source observation -> independent decision -> append."""
import unittest
from seraph_platform.source_review_consumer import SourceReviewConsumer
from seraph_platform.source_adjudication_consumer import SourceAdjudicationConsumer
from seraph_platform.coalescence_extension_tasks import ExtensionAssessmentTasks
from seraph_platform.trust import EvidenceTrust
from seraph_platform.worker import PipelineWorker
from seraph_platform.client import ClientError
import test_evidence_source_reviews as fixtures
import test_source_review_adjudication as native
import test_evidence_review_commands as wire
class AutomaticSourcePipelineTests(unittest.TestCase):
 def test_separate_actual_actors_complete_pipeline_with_native_source_and_confidence_gates(self):
  h=fixtures.SourceReviewTests();self.addCleanup(h.doCleanups);h.setUp();native.SourceAdjudicationTests()._verify_native_confidence(h);EvidenceTrust(h.store).source_attest(h.admin,h.scope,h.h.h.source,source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic.automatic-independent-source',origin_ref='fixture://automatic-independent-source',reason='Synthetic verified source',operation_id='auto-owner-source-attest');tasks=ExtensionAssessmentTasks(h.store,transport=h.h.h.h.transport);job=tasks.enqueue(h.admin,h.scope,extension_id=h.key);tasks.run_one(h.admin,h.scope,job_id=job['id']);h.request();h.agent_permissions=frozenset({'read','work'});before=h.business();scope=h.scope
  with wire.ReviewCommandsTests.wire(h) as call:
   class Agent:
    scope_id=scope;binding_id='synthetic.pipeline-source-agent'
    def call(self,name,args):
     value=call(name,args,agent=True)
     if isinstance(value,dict) and value.get('isError'):raise ClientError('CLIENT_REMOTE_ERROR')
     return value
   class Owner:
    scope_id=scope;binding_id='synthetic.pipeline-source-owner'
    def call(self,name,args):
     value=call(name,args)
     if isinstance(value,dict) and value.get('isError'):raise ClientError('CLIENT_REMOTE_ERROR')
     return value
   observer=SourceReviewConsumer(Agent(),lambda c,b:dict(verdict='insufficient',quotes=[],reason='Synthetic first source observation'));self.assertEqual(observer.run_once()['state'],'reported');judge=SourceAdjudicationConsumer(Owner(),lambda c,b:dict(verdict='supports',quotes=['The host state is ready.'],reason='Synthetic independent source interpretation'));self.assertEqual(judge.run_once()['state'],'reported');value=PipelineWorker(h.store).step(h.admin,h.scope);self.assertEqual(value['automatic_evidence']['applied'],1);self.assertEqual(call('evidence_review_get',dict(extension_id=h.key),agent=True)['state'],'active_support');self.assertEqual(before['review_revisions'],h.business()['review_revisions']);self.assertEqual(before['acceptances'],h.business()['acceptances']);self.assertEqual(len(before['assertions']),len(h.business()['assertions']))
