"""Explicit second stage over native HTTP; synthetic authority and observations only."""
import json,unittest
from pathlib import Path
import test_initial_verification_consumer as fixtures
from seraph_platform.verification_consumer import VerificationConsumer,AdjudicationConsumer
from seraph_platform.verification_delivery import VerificationDelivery,AdjudicationDelivery
from seraph_platform.client import ClientError

class AdjudicationConsumerTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.InitialVerificationConsumerTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.f=self.h.f;self.client=self.h.client
  self.proposal=VerificationConsumer(self.client,self.h.evaluator).run_once();self.calls=0
 def allow(self):self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write','work','accept'])
 def evaluator(self,context,evidence,heartbeat):
  self.calls+=1;self.assertTrue(context['task_versions_current']);self.assertTrue(evidence);heartbeat()
  return dict(outcome='verified',confidence=.9,evidence=context['assertion']['evidence'],reason='Synthetic explicit second-stage inspection')
 def review(self):return self.client.call('knowledge_review_get',{'assertion_id':self.h.task['assertion_id']})
 def test_ordinary_consumer_never_claims_privileged_stage(self):
  self.allow();self.assertEqual(VerificationConsumer(self.client,self.evaluator).run_once(),{'state':'idle'})
  self.assertEqual(self.calls,0);self.assertEqual(self.review()['status'],'unassessed')
 def test_accept_permission_required_before_model_or_lease(self):
  before=list(self.f.store.db.iterdump())
  with self.assertRaises(ClientError):AdjudicationConsumer(self.client,self.evaluator).run_once()
  self.assertEqual(self.calls,0);self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_explicit_adjudication_rechecks_and_applies_review_without_unearned_promotion(self):
  self.allow();journal=AdjudicationDelivery(Path(self.f.temp.name)/'adjudication.db',self.client);self.addCleanup(journal.close)
  consumer=AdjudicationConsumer(self.client,self.evaluator,delivery=journal);result=consumer.run_once()
  self.assertEqual(result['state'],'reported');self.assertTrue(result['assessment_applied']);self.assertEqual(self.calls,1)
  self.assertEqual((self.review()['status'],self.review()['confidence']),('verified',.9))
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
  saved=json.loads(journal._db.execute('SELECT receipt FROM deliveries').fetchone()[0]);self.assertTrue(saved['assessment_applied']);self.assertIsNone(journal.pending_report())
  self.assertEqual(consumer.run_once(),{'state':'idle'});self.assertEqual(self.calls,1)
 def test_lost_adjudication_response_replays_exact_report_without_second_assessment(self):
  self.allow();real=self.client;reports=[]
  class Lost:
   binding_id=real.binding_id
   scope_id=real.scope_id
   def call(self,name,args):
    result=real.call(name,args)
    if name=='verification_report':reports.append(json.loads(json.dumps(args)));raise ClientError('CLIENT_TRANSPORT_ERROR')
    return result
  lost=Lost();path=Path(self.f.temp.name)/'adjudication-retry.db';journal=AdjudicationDelivery(path,lost)
  consumer=AdjudicationConsumer(lost,self.evaluator,delivery=journal)
  with self.assertRaises(ClientError):consumer.run_once()
  pending=journal.pending_report();review=self.review();journal.close()
  journal=AdjudicationDelivery(path,real);self.addCleanup(journal.close);replacement=AdjudicationConsumer(real,self.evaluator,delivery=journal)
  self.assertEqual(journal.pending_report(),pending);result=replacement.retry_report();self.assertTrue(result['assessment_applied'])
  self.assertEqual(self.review(),review);self.assertEqual(self.calls,1);self.assertEqual(reports,[pending]);self.assertIsNone(journal.pending_report())
 def test_proposal_and_adjudication_journals_cannot_be_reused_across_modes(self):
  path=Path(self.f.temp.name)/'proposal.db';journal=VerificationDelivery(path,self.client);self.addCleanup(journal.close)
  with self.assertRaises(ClientError):AdjudicationConsumer(self.client,self.evaluator,delivery=journal)
  payload=dict(job_id='synthetic',fencing_token=1,outcome='uncertain',confidence=.2,evidence=[dict(source_id='synthetic-source',source_revision=1)],reason='Synthetic mode binding',apply_assessment=False)
  journal.enqueue_report(payload);journal.close()
  with self.assertRaises(ClientError):AdjudicationDelivery(path,self.client)
  with self.assertRaises(ClientError):AdjudicationDelivery._payload(payload)
  with self.assertRaises(ClientError):AdjudicationDelivery._payload(dict(payload,apply_assessment=True))
  with self.assertRaises(ClientError):VerificationDelivery._payload(dict(payload,apply_assessment=True))
 def test_uncertain_adjudication_uses_bounded_retry_without_creating_another_review_cycle(self):
  self.allow()
  def uncertain(*args):
   value=self.evaluator(*args);value.update(outcome='uncertain',confidence=.2);return value
  consumer=AdjudicationConsumer(self.client,uncertain)
  for _ in range(3):
   result=consumer.run_once();self.assertEqual(result['reason'],'ADJUDICATION_UNCERTAIN');self.f.now+=100
  self.assertEqual(result['job_state'],'failed');self.assertEqual(self.calls,3)
  self.assertEqual(consumer.run_once(),{'state':'idle'});self.assertEqual(self.review()['status'],'unassessed')
  self.assertEqual(self.f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.verify'").fetchone()[0],1)
 def test_low_confidence_determinate_result_is_not_applied_automatically(self):
  self.allow()
  def low(*args):
   value=self.evaluator(*args);value['confidence']=.1;return value
  result=AdjudicationConsumer(self.client,low).run_once();self.assertEqual(result['reason'],'ADJUDICATION_CONFIDENCE_LOW')
  self.assertEqual(self.review()['status'],'unassessed');self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM review_revisions').fetchone()[0],0)
 def test_host_stage_is_explicit_and_default_remains_unprivileged(self):
  from seraph_platform.verification_host import consumer_types
  self.assertEqual(consumer_types({}),(VerificationConsumer,VerificationDelivery))
  self.assertEqual(consumer_types(dict(stage='adjudicate')),(AdjudicationConsumer,AdjudicationDelivery))
  with self.assertRaises(ClientError):consumer_types(dict(stage='automatic'))
 def test_malformed_applied_review_receipt_keeps_exact_durable_report(self):
  self.allow();real=self.client
  class Malformed:
   binding_id=real.binding_id
   scope_id=real.scope_id
   def call(self,name,args):
    value=real.call(name,args)
    if name=='verification_report':value['result']['review']['status']='unassessed'
    return value
  wrapped=Malformed();journal=AdjudicationDelivery(Path(self.f.temp.name)/'adjudication-malformed.db',wrapped);self.addCleanup(journal.close)
  consumer=AdjudicationConsumer(wrapped,self.evaluator,delivery=journal)
  with self.assertRaises(ClientError):consumer.run_once()
  self.assertIsNotNone(journal.pending_report());before=self.review();consumer.client=real
  self.assertTrue(consumer.retry_report()['assessment_applied']);self.assertEqual(self.review(),before);self.assertEqual(self.calls,1)
 def test_material_evidence_change_retires_unsent_adjudication_without_applying_review(self):
  from seraph_platform.worker import PipelineWorker
  self.allow();real=self.client;sent=[]
  class Unsent:
   binding_id=real.binding_id
   scope_id=real.scope_id
   def call(self,name,args):
    if name=='verification_report':sent.append(args['job_id']);raise ClientError('CLIENT_TRANSPORT_ERROR')
    return real.call(name,args)
  wrapped=Unsent();journal=AdjudicationDelivery(Path(self.f.temp.name)/'adjudication-evidence.db',wrapped);self.addCleanup(journal.close)
  consumer=AdjudicationConsumer(wrapped,self.evaluator,delivery=journal)
  with self.assertRaises(ClientError):consumer.run_once()
  pending=journal.pending_report();record=self.f.store.get_assertion(self.f.agent,self.f.scope,self.h.task['assertion_id'])
  source=real.call('source_record',dict(system='adjudication.synthetic',external_id='extra',content=record['body']['text'],operation_id='adjudication-extra'))
  real.call('assertion_create',dict(body=record['body'],source_id=source['source_id'],source_revision=1,operation_id='adjudication-extra-evidence'))
  before=list(self.f.store.db.iterdump());result=PipelineWorker(self.f.store,verification_consumer=consumer).step(self.f.owner,self.f.scope)
  self.assertEqual(result['verification']['state'],'superseded');self.assertFalse(result['verification']['assessment_applied']);self.assertFalse(result['model_called'])
  self.assertIsNone(journal.pending_report());self.assertEqual(sent,[pending['job_id']]);self.assertEqual(self.calls,1)
  self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertEqual(self.review()['status'],'unassessed')

 def test_determinate_rejection_is_a_review_not_a_source_or_entity_rewrite(self):
  self.allow()
  def reject(*args):
   value=self.evaluator(*args);value['outcome']='rejected';return value
  sources=list(self.f.store.db.execute('SELECT * FROM source_revisions'));entities=list(self.f.store.db.execute('SELECT * FROM entities'))
  result=AdjudicationConsumer(self.client,reject).run_once();self.assertTrue(result['assessment_applied']);self.assertEqual(self.review()['status'],'rejected')
  self.assertEqual(list(self.f.store.db.execute('SELECT * FROM source_revisions')),sources);self.assertEqual(list(self.f.store.db.execute('SELECT * FROM entities')),entities)
