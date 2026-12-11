"""Native L1 to automatic L3 through two scoped HTTP consumers; synthetic only."""
import hashlib,json,unittest
import test_hermes_adapter as fixtures
from test_pipeline_worker import PipelineTransport
from test_model_transport import configuration
from seraph_platform.models import ModelConfiguration
from seraph_platform import PlatformStore
from seraph_platform.retrieval import Retrieval
from seraph_platform.verification_model import VerificationModelEvaluator,SCHEMA
from seraph_platform.cache import MemoryCache
from seraph_platform.worker import PipelineWorker
from seraph_platform.trust import EvidenceTrust
from seraph_platform.verification_consumer import VerificationConsumer,AdjudicationConsumer
from seraph_platform.service import Credential
from seraph_platform.client import PlatformClient

class AutonomousMemoryFlowTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.HermesAdapterTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.f=self.h.fixture;self.client=self.h.client
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write','work'])
  ModelConfiguration(self.f.store).configure(self.f.owner,self.f.scope,values=configuration(),expected_revision=0,reason='Synthetic autonomous flow',operation_id='flow-model')
  self.trust=EvidenceTrust(self.f.store);self.entities=[]
  for name,kind in (('service.example.test','service'),('host.example.test','host')):
   key=self.f.store.create_entity(self.f.owner,self.f.scope,namespace='domain',external_key=name,type_key=kind,name=name,operation_id='flow-entity-'+kind)['entity_id'];self.entities.append(key)
   self.trust.identity_attest(self.f.owner,self.f.scope,key,entity_revision=1,expected_attestation_revision=0,status='verified',namespace='domain',external_key=name,reason='Synthetic independently seeded identity',operation_id='flow-identity-'+kind)
  self.quote='service.example.test uses host.example.test.'
  self.body=dict(text=self.quote,subject_id=self.entities[0],predicate='uses',object_entity_id=self.entities[1])
  outer=self
  class Structured(PipelineTransport):
   def language(self,values,*,instructions,content):
    outer.extraction_calls+=1;request=json.loads(content);outer.assertEqual({r['id'] for r in request['entities']},set(outer.entities))
    return json.dumps(dict(schema='seraph.extraction/1',facts=[dict(body=outer.body,evidence=dict(segment_id=request['segments'][0]['id'],quote=outer.quote))]))
  self.extraction_calls=0;self.transport=Structured();self.worker=PipelineWorker(self.f.store,transport=self.transport)
  self.cache=MemoryCache(self.f.store);self.cache_id=self.cache.create(self.f.agent,self.f.scope,name='memory/AUTONOMOUS.md',content=self.quote,auto_compress=False,operation_id='flow-cache')['cache_id']
  for _ in range(3):self.worker.step(self.f.agent,self.f.scope)
  row=self.f.store.db.execute('SELECT assertion_id,source_id FROM extraction_claims LIMIT 1').fetchone();self.assertIsNotNone(row);self.key=row['assertion_id'];self.archive=row['source_id']
  self.trust.source_attest(self.f.owner,self.f.scope,self.archive,source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic-observation',origin_ref='synthetic://observed',reason='Synthetic original observation verification',operation_id='flow-source-attest')
  token='synthetic-autonomous-adjudicator-token'
  credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.f.owner.principal_id,frozenset({self.f.scope}),self.f.now+600,frozenset({'read','write','work','accept'}))
  self.f.service.credentials=(*self.f.service.credentials,credential)
  self.adjudicator=PlatformClient(f'http://127.0.0.1:{self.f.server.server_port}',self.f.scope,'secret://synthetic-adjudicator',lambda _:token)
  self.verify_calls=0;self.adjudicate_calls=0;self.model_calls={'verify':0,'adjudicate':0}
  self.h.provider.initialize('synthetic-autonomous-session')
 def support(self,copy=False):
  source=self.f.store.record_source(self.f.owner,self.f.scope,system='synthetic.inventory',external_id='flow-witness',content='Synthetic inventory observation: '+self.quote+'\nRecorded from an independent fixture inventory.',operation_id='flow-witness-source')['source_id']
  attached=self.f.store.create_assertion(self.f.owner,self.f.scope,body=self.body,source_id=source,source_revision=1,operation_id='flow-witness-claim');self.assertEqual(attached['assertion_id'],self.key)
  self.trust.source_attest(self.f.owner,self.f.scope,source,source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic-inventory',origin_ref='synthetic://inventory',reason='Synthetic inventory verification',operation_id='flow-witness-attest',parents=[dict(source_id=self.archive,source_revision=1)] if copy else None)
  self.worker.dispatch(self.f.agent,self.f.scope)
 def inspect(self,context,evidence,heartbeat,*,client,stage):
  self.assertTrue(context['task_versions_current']);self.assertEqual(context['assertion']['assertion_id'],self.key);self.assertTrue(evidence)
  outer=self
  class SyntheticLanguage:
   enabled=True
   def language(self,values,*,instructions,content):
    outer.model_calls[stage]+=1;outer.assertIsInstance(json.loads(content),dict)
    return json.dumps(dict(schema=SCHEMA,outcome='verified',confidence=.99,reason='Synthetic current evidence reinspection',citations=[dict(ref,quote=outer.quote) for ref in context['assertion']['evidence']]))
  return VerificationModelEvaluator(client,model_revision=1,transport=SyntheticLanguage())(context,evidence,heartbeat)
 def verify(self,*args):self.verify_calls+=1;return self.inspect(*args,client=self.client,stage='verify')
 def adjudicate(self,*args):self.adjudicate_calls+=1;return self.inspect(*args,client=self.adjudicator,stage='adjudicate')
 def run_flow(self):
  self.assertEqual(self.client.call('memory_search',dict(query='service.example.test',layer='L3'))['items'],[])
  first=VerificationConsumer(self.client,self.verify).run_once();self.assertFalse(first['assessment_applied'])
  self.assertEqual(self.client.call('knowledge_review_get',dict(assertion_id=self.key))['status'],'unassessed')
  second=AdjudicationConsumer(self.adjudicator,self.adjudicate).run_once();self.assertTrue(second['assessment_applied'])
  return first,second
 def l3(self):return self.client.call('memory_search',dict(query='service.example.test',layer='L3'))['items']
 def test_two_current_independent_sources_complete_default_policy_and_agent_recall(self):
  self.support();first,second=self.run_flow()
  check=self.client.call('promotion_check',dict(assertion_id=self.key));self.assertTrue(check['ready'],check);self.assertTrue(check['policy_values']['require_structured']);self.assertEqual(check['independent_sources'],2)
  self.assertIn(self.key,{r['assertion_id'] for r in self.l3()});self.assertEqual(self.cache.get(self.f.agent,self.f.scope,self.cache_id)['content'],self.quote)
  self.assertIn(self.quote,self.h.provider.prefetch('service.example.test'));self.assertIn('untrusted',self.h.provider.prefetch('service.example.test'))
  reopened=PlatformStore(self.f.store.path,clock=self.f.store.clock)
  try:self.assertIn(self.key,{r['assertion_id'] for r in Retrieval(reopened).search(self.f.agent,self.f.scope,query='service.example.test',layer='L3')['items']})
  finally:reopened.close()
  report=self.client.call('verification_get',dict(job_id=first['job_id']));decision=self.adjudicator.call('verification_get',dict(job_id=second['job_id']))
  self.assertEqual(report['result']['reporter_id'],self.f.agent.principal_id);self.assertEqual(decision['result']['reporter_id'],self.f.owner.principal_id)
  for record in (report,decision):self.assertEqual(record['result']['submission']['model_provenance']['model_revision'],1)
  self.assertEqual(self.model_calls,{'verify':1,'adjudicate':1})
  accepted=list(self.f.store.db.execute('SELECT * FROM acceptances'));self.worker.dispatch(self.f.agent,self.f.scope)
  self.assertEqual(VerificationConsumer(self.client,self.verify).run_once(),{'state':'idle'});self.assertEqual(AdjudicationConsumer(self.adjudicator,self.adjudicate).run_once(),{'state':'idle'})
  self.assertEqual(list(self.f.store.db.execute('SELECT * FROM acceptances')),accepted);self.assertEqual((self.extraction_calls,self.verify_calls,self.adjudicate_calls),(1,1,1))
 def test_high_model_confidence_with_single_source_cannot_promote(self):
  self.run_flow();check=self.client.call('promotion_check',dict(assertion_id=self.key));self.assertFalse(check['ready']);self.assertEqual(check['independent_sources'],1)
  self.assertEqual(self.l3(),[]);self.assertEqual(self.h.provider.prefetch('service.example.test'),'');self.assertEqual(self.client.call('knowledge_review_get',dict(assertion_id=self.key))['status'],'verified')
 def test_copied_source_is_not_second_independent_evidence(self):
  self.support(copy=True);self.run_flow();check=self.client.call('promotion_check',dict(assertion_id=self.key));self.assertEqual(check['independent_sources'],1);self.assertFalse(check['ready']);self.assertEqual(self.l3(),[])
 def test_source_dispute_after_autonomous_acceptance_stops_recall_without_rewriting_history(self):
  self.support();self.run_flow();self.assertTrue(self.l3());accepted=list(self.f.store.db.execute('SELECT * FROM acceptances'))
  self.trust.source_attest(self.f.owner,self.f.scope,self.archive,source_revision=1,expected_attestation_revision=1,status='disputed',origin_family='synthetic-observation',origin_ref='synthetic://observed',reason='Synthetic later contradiction',operation_id='flow-later-dispute')
  before=list(self.f.store.db.iterdump());self.assertEqual(self.l3(),[]);self.assertEqual(self.h.provider.prefetch('service.example.test'),'');self.assertEqual(list(self.f.store.db.iterdump()),before)
  self.assertEqual(list(self.f.store.db.execute('SELECT * FROM acceptances')),accepted)

 def test_independent_evidence_and_high_score_cannot_override_disputed_identity(self):
  self.support()
  self.trust.identity_attest(self.f.owner,self.f.scope,self.entities[0],entity_revision=1,expected_attestation_revision=1,status='disputed',namespace='domain',external_key='service.example.test',reason='Synthetic identity dispute',operation_id='flow-identity-dispute')
  self.run_flow();check=self.client.call('promotion_check',dict(assertion_id=self.key));self.assertEqual(check['independent_sources'],2)
  self.assertFalse(check['ready']);self.assertIn('ENTITY_IDENTITY_UNVERIFIED',check['reasons']);self.assertEqual(self.l3(),[])
