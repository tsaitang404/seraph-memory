"""Candidate corrections cross real authenticated verification boundaries before L3."""
import json,unittest
import test_mcp_adjustment_knowledge as fixtures
from seraph_platform.verification_consumer import VerificationConsumer,AdjudicationConsumer
from seraph_platform.promotion import Promotion
from seraph_platform.client import ClientError

class KnowledgeCandidateVerificationFlowTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeCandidateWireTests()
  self.h.prepare_options=dict(accepted=True,extra_source='verified',change=dict(text='This host runs a service.'))
  self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.aid=self.h.c.h.assertions[0];self.old=self.h.h.rpc('accepted_get',dict(assertion_id=self.aid))
  p=self.h.preview();self.candidate=self.h.h.rpc('adjustment_knowledge_apply',self.h.args(p))
  retained=self.h.h.rpc('accepted_get',dict(assertion_id=self.aid))
  self.assertEqual(retained['body'],self.old['body']);self.assertEqual(retained['revision'],1);self.old=retained
  wire=self.h.h
  class Client:
   scope_id=self.f.scope
   binding_id='synthetic-candidate-verification'
   def call(self,name,args):
    result=wire.raw(name,args)
    if result['isError']:raise ClientError(result['content'][0]['text'])
    return json.loads(result['content'][0]['text'])
  self.client=Client();self.calls=[]
 def evaluator(self,outcome='verified',confidence=.99):
  def evaluate(context,evidence,heartbeat):
   self.calls.append(outcome);self.assertEqual(context['assertion']['revision'],2)
   self.assertTrue(context['task_versions_current']);self.assertTrue(evidence);heartbeat()
   return dict(outcome=outcome,confidence=confidence,evidence=context['assertion']['evidence'],reason='Synthetic independent inspection of the candidate paraphrase')
  return evaluate
 def proposal(self):
  result=VerificationConsumer(self.client,self.evaluator()).run_once()
  self.assertEqual(result['state'],'reported',result);self.assertFalse(result['assessment_applied'])
  self.assertEqual(self.h.h.rpc('knowledge_review_get',dict(assertion_id=self.aid))['status'],'needs_review')
  self.assertEqual(self.h.h.rpc('accepted_get',dict(assertion_id=self.aid)),self.old)
 def allow_adjudication(self):
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','write','work','accept'])
 def test_candidate_requires_second_independent_review_before_native_promotion(self):
  self.proposal();self.allow_adjudication()
  result=AdjudicationConsumer(self.client,self.evaluator()).run_once()
  self.assertEqual(result['state'],'reported');self.assertTrue(result['assessment_applied'])
  self.assertEqual(self.h.h.rpc('accepted_get',dict(assertion_id=self.aid))['revision'],2)
  promotion=Promotion(self.f.store);report=promotion.check(self.f.admin,self.f.scope,self.aid)
  self.assertTrue(report['ready'],report);self.assertGreaterEqual(report['independent_sources'],2)
  self.assertEqual(promotion.apply(self.f.admin,self.f.scope,self.aid)['action'],'unchanged')
  current=self.h.h.rpc('accepted_get',dict(assertion_id=self.aid))
  self.assertEqual(current['body']['text'],'This host runs a service.')
  self.assertEqual(self.calls,['verified','verified'])
 def test_low_second_stage_confidence_preserves_pending_candidate_and_old_l3(self):
  self.proposal();self.allow_adjudication()
  result=AdjudicationConsumer(self.client,self.evaluator(confidence=.1)).run_once()
  self.assertEqual(result['reason'],'ADJUDICATION_CONFIDENCE_LOW')
  self.assertEqual(self.h.h.rpc('knowledge_review_get',dict(assertion_id=self.aid))['status'],'needs_review')
  self.assertFalse(Promotion(self.f.store).check(self.f.admin,self.f.scope,self.aid)['ready'])
  self.assertEqual(self.h.h.rpc('accepted_get',dict(assertion_id=self.aid)),self.old)
 def test_uncertain_second_stage_cannot_inherit_original_confidence(self):
  self.proposal();self.allow_adjudication()
  result=AdjudicationConsumer(self.client,self.evaluator('uncertain',.2)).run_once()
  self.assertEqual(result['reason'],'ADJUDICATION_UNCERTAIN')
  review=self.h.h.rpc('knowledge_review_get',dict(assertion_id=self.aid))
  self.assertEqual(review['status'],'needs_review');self.assertIsNone(review['confidence'])
  self.assertEqual(self.h.h.rpc('accepted_get',dict(assertion_id=self.aid)),self.old)
 def test_evidence_added_during_second_stage_supersedes_obsolete_judgment(self):
  self.proposal();self.allow_adjudication()
  evaluate=self.evaluator()
  def changed(context,evidence,heartbeat):
   proposal=evaluate(context,evidence,heartbeat)
   source=self.client.call('source_record',dict(system='candidate.synthetic',external_id='new-inspection',content='This host runs a service.',operation_id='candidate-new-inspection'))
   self.client.call('assertion_create',dict(body=context['assertion']['body'],source_id=source['source_id'],source_revision=1,operation_id='candidate-new-inspection-edge'))
   return proposal
  consumer=AdjudicationConsumer(self.client,changed)
  with self.assertRaises(ClientError) as stale:consumer.run_once()
  self.assertEqual(stale.exception.code,'STALE_LEASE')
  before=list(self.f.store.db.iterdump());result=consumer.reconcile_input_change()
  self.assertEqual(before,list(self.f.store.db.iterdump()))
  self.assertEqual(result['state'],'superseded',result);self.assertFalse(result['assessment_applied'])
  self.assertEqual(consumer.retry_report(),dict(state='no_pending_report'))
  review=self.h.h.rpc('knowledge_review_get',dict(assertion_id=self.aid))
  self.assertEqual(review['status'],'needs_review');self.assertIsNone(review['confidence'])
  accepted=self.h.h.rpc('accepted_get',dict(assertion_id=self.aid))
  self.assertEqual(accepted['body'],self.old['body']);self.assertEqual(accepted['revision'],1)
  self.assertFalse(Promotion(self.f.store).check(self.f.admin,self.f.scope,self.aid)['ready'])
 def test_second_stage_evaluator_failure_keeps_candidate_retryable_without_l3_change(self):
  self.proposal();self.allow_adjudication()
  def unavailable(*args):raise RuntimeError('Synthetic evaluator outage')
  consumer=AdjudicationConsumer(self.client,unavailable);result=consumer.run_once()
  self.assertEqual(result['state'],'deferred');self.assertEqual(result['reason'],'EVALUATOR_FAILED')
  self.assertEqual(self.h.h.rpc('accepted_get',dict(assertion_id=self.aid)),self.old)
  review=self.h.h.rpc('knowledge_review_get',dict(assertion_id=self.aid))
  self.assertEqual(review['status'],'needs_review');self.assertIsNone(review['confidence'])
