"""Native initial extraction checks consumed over real authenticated loopback HTTP."""
import json,unittest
from pathlib import Path
import test_hermes_adapter as fixtures
from test_pipeline_worker import PipelineTransport
from test_model_transport import configuration
from seraph_platform.models import ModelConfiguration
from seraph_platform.worker import PipelineWorker,L1_SYSTEM
from seraph_platform.verification_model import VerificationModelEvaluator,SCHEMA
from seraph_platform.verification_consumer import VerificationConsumer
from seraph_platform.verification_delivery import VerificationDelivery
from seraph_platform.automation import AutomationPolicy,DEFAULTS
from seraph_platform.client import ClientError

class InitialVerificationConsumerTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.HermesAdapterTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.f=self.h.fixture;self.client=self.h.client
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write','work'])
  ModelConfiguration(self.f.store).configure(self.f.owner,self.f.scope,values=configuration(),expected_revision=0,reason='Synthetic local configuration',operation_id='initial-consumer-model')
  self.f.store.record_source(self.f.owner,self.f.scope,system=L1_SYSTEM,external_id='initial-consumer',content='Fictional initial observation.',operation_id='initial-consumer-source')
  worker=PipelineWorker(self.f.store,transport=PipelineTransport())
  for _ in range(4):worker.step(self.f.agent,self.f.scope)
  self.task=self.client.call('verification_list',{})['items'][0];self.calls=0
 def evaluator(self,context,evidence,heartbeat):
  self.calls+=1;self.assertEqual(context['review']['status'],'unassessed');self.assertIsNone(context['review']['confidence']);heartbeat()
  return dict(outcome='uncertain',confidence=.2,evidence=context['assertion']['evidence'],reason='Synthetic initial proposal needs independent support')
 def paused(self):
  AutomationPolicy(self.f.store).configure(self.f.owner,self.f.scope,values=dict(DEFAULTS,auto_verify=False),expected_revision=0,reason='Synthetic initial pause',operation_id='initial-consumer-pause')
 def test_pending_unsent_initial_report_reconciles_same_generation_terminal_state(self):
  real=self.client;sent=[]
  class Unsent:
   binding_id=real.binding_id
   scope_id=real.scope_id
   def call(self,name,args):
    if name=='verification_report':sent.append(args['job_id']);raise ClientError('CLIENT_TRANSPORT_ERROR')
    return real.call(name,args)
  client=Unsent();journal=VerificationDelivery(Path(self.f.temp.name)/'initial-delivery.db',client);self.addCleanup(journal.close)
  consumer=VerificationConsumer(client,self.evaluator,delivery=journal)
  with self.assertRaises(ClientError):consumer.run_once()
  pending=journal.pending_report();self.assertIsNotNone(pending)
  journal.close();journal=VerificationDelivery(Path(self.f.temp.name)/'initial-delivery.db',client);self.addCleanup(journal.close)
  consumer=VerificationConsumer(client,self.evaluator,delivery=journal);self.assertEqual(journal.pending_report(),pending)
  self.paused();worker=PipelineWorker(self.f.store,verification_consumer=consumer)
  before=list(self.f.store.db.iterdump());waiting=worker.step(self.f.owner,self.f.scope)
  self.assertEqual(waiting['reason'],'VERIFICATION_REPORT_PENDING');self.assertEqual(journal.pending_report(),pending)
  self.assertEqual(list(self.f.store.db.iterdump()),before)
  self.f.now+=61;self.assertIsNone(real.call('verification_claim',{}))
  before=list(self.f.store.db.iterdump())
  result=worker.step(self.f.owner,self.f.scope)
  self.assertEqual(result['verification']['state'],'superseded');self.assertFalse(result['pipeline_work_performed']);self.assertFalse(result['model_called'])
  self.assertIsNone(journal.pending_report());self.assertEqual(self.calls,1);self.assertEqual(sent,[pending['job_id']])
  self.assertEqual(list(self.f.store.db.iterdump()),before)
  saved=json.loads(journal._db.execute('SELECT receipt FROM deliveries').fetchone()[0]);self.assertEqual(saved['state'],'superseded')
 def test_initial_candidate_real_consumer_report_never_self_applies(self):
  result=VerificationConsumer(self.client,self.evaluator).run_once()
  self.assertEqual(result['state'],'reported');self.assertFalse(result['assessment_applied']);self.assertEqual(self.calls,1)
  self.assertEqual(self.client.call('knowledge_review_get',{'assertion_id':self.task['assertion_id']})['status'],'unassessed')
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
 def test_policy_pause_during_evaluation_returns_superseded_without_adjudication(self):
  def evaluate(*args):
   value=self.evaluator(*args);self.paused();return value
  result=VerificationConsumer(self.client,evaluate).run_once();self.assertEqual(result['state'],'superseded')
  self.assertEqual(self.f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.adjudicate'").fetchone()[0],0)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM review_revisions').fetchone()[0],0)

 def test_model_adapter_uses_native_initial_context_without_self_assessment(self):
  outer=self
  record=self.f.store.get_assertion(self.f.agent,self.f.scope,self.task['assertion_id']);ref=record['evidence'][0]
  class SyntheticModel:
   enabled=True
   def language(self,values,*,instructions,content):
    outer.calls+=1;request=json.loads(content);outer.assertIsInstance(request,dict)
    return json.dumps(dict(schema=SCHEMA,outcome='uncertain',confidence=.2,reason='Synthetic single source remains insufficient',citations=[dict(ref,quote='Fictional initial observation.')]))
  adapter=VerificationModelEvaluator(self.client,model_revision=1,transport=SyntheticModel())
  result=VerificationConsumer(self.client,adapter).run_once();self.assertEqual(result['state'],'reported');self.assertEqual(self.calls,1)
  saved=self.client.call('verification_get',{'job_id':result['job_id']})['result'];self.assertFalse(saved['applied'])
  self.assertEqual(saved['submission']['model_provenance']['model_revision'],1)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM review_revisions').fetchone()[0],0)
 def test_initial_terminal_proof_rejects_other_leases_or_incomplete_records(self):
  import copy
  task=self.client.call('verification_claim',{});self.paused();self.f.now+=61;self.assertIsNone(self.client.call('verification_claim',{}))
  native=self.client.call('verification_evidence_status',{'job_id':task['id']})['job']
  consumer=VerificationConsumer(self.client,self.evaluator);consumer._pending=dict(job_id=task['id'],fencing_token=task['fencing_token'])
  self.assertTrue(consumer._initial_review_superseded(native))
  for mutate in [lambda j:j.update(fencing_token=j['fencing_token']+1),lambda j:j.update(id='foreign'),lambda j:j.update(state='running'),lambda j:j.update(result={}),lambda j:j.update(lease_until=1),lambda j:j['payload'].update(trigger='review_request'),lambda j:j.update(input_versions=[]),lambda j:j['payload'].update(assertion_revision=0),lambda j:j.update(kind='knowledge.adjudicate')]:
   value=copy.deepcopy(native);mutate(value);self.assertFalse(consumer._initial_review_superseded(value))
