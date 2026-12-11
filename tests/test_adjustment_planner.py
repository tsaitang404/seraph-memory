"""Synthetic planning exercises native permissions and unlocked model boundary."""
import json,unittest
from test_platform_core import PlatformCase
from test_model_transport import configuration
from seraph_platform import PlatformError
from seraph_platform.models import ModelConfiguration
from seraph_platform.adjustment_planner import AdjustmentPlanner

class AdjustmentPlannerTests(unittest.TestCase):
 def setUp(self):
  self.f=PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups);f=self.f
  self.entity=f.store.create_entity(f.admin,f.scope,namespace='fixture',external_key='one',type_key='host',name='Host',operation_id='adjustment-host')['entity_id']
  self.source=f.store.record_source(f.admin,f.scope,system='fixture',external_id='one',content='A host runs a service.',operation_id='adjustment-source')
  ModelConfiguration(f.store).configure(f.admin,f.scope,values=configuration(),expected_revision=0,reason='Synthetic planner configuration',operation_id='adjustment-model')
  self.calls=[];self.hook=None;outer=self
  class Transport:
   def language(self,config,*,instructions,content):
    outer.assertFalse(f.store.db.in_transaction);outer.calls.append(json.loads(content))
    if outer.hook:outer.hook()
    request=outer.calls[-1]
    return json.dumps(dict(schema='seraph.adjustment-proposal/1',changes=[dict(target={k:request['targets'][0][k] for k in ('kind','id','revision')},patch={'description':'A host runs a service.'},evidence_ids=[request['evidence'][0]['id']],reason='Synthetic proposal',confidence=.99)]))
  self.planner=AdjustmentPlanner(f.store,transport=Transport())
 def plan(self,**kw):
  args=dict(entity_ids=[self.entity],assertion_ids=[],evidence_spans=[dict(source_id=self.source['source_id'],source_revision=1,start=0,end=21)],model_revision=1);args.update(kw)
  return self.planner.plan(self.f.agent,self.f.scope,**args)
 def test_plan_is_read_only_and_model_runs_outside_database_transaction(self):
  before=list(self.f.store.db.iterdump());result=self.plan()
  self.assertTrue(result['proposal_only']);self.assertTrue(result['commit_time_recheck_required']);self.assertFalse(result['knowledge_changed'])
  self.assertEqual(result['proposal']['changes'][0]['state'],'low_impact_proposal');self.assertEqual(len(self.calls),1)
  self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_changed_entity_during_call_rejects_proposal_without_adjustment_write(self):
  f=self.f
  self.hook=lambda:f.store.revise_entity(f.admin,f.scope,self.entity,name='Changed concurrently',description='',expected_revision=1,reason='Synthetic concurrent edit',operation_id='concurrent-adjustment-edit')
  with self.assertRaises(PlatformError) as error:self.plan()
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');current=f.store.get_entity(f.admin,f.scope,self.entity)
  self.assertEqual(current['current_revision'],2);self.assertEqual(current['description'],'')
 def test_permission_revocation_during_call_is_rechecked(self):
  f=self.f;self.hook=lambda:f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
  with self.assertRaises(PlatformError):self.plan()
  self.assertEqual(len(self.calls),1);self.assertEqual(f.store.get_entity(f.admin,f.scope,self.entity)['current_revision'],1)
 def test_credentials_missing_scope_invalid_spans_and_outer_transactions_do_not_call_model(self):
  f=self.f
  secret=f.store.record_source(f.admin,f.scope,system='fixture',external_id='secret',content='password=synthetic-private',operation_id='planner-secret')
  for spans in ([dict(source_id=secret['source_id'],source_revision=1,start=0,end=26)],[dict(source_id=self.source['source_id'],source_revision=1,start=-1,end=3)]):
   with self.assertRaises(PlatformError):self.plan(evidence_spans=spans)
  with f.store.transaction(),self.assertRaises(PlatformError):self.plan()
  f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read'])
  with self.assertRaises(PlatformError):self.plan()
  self.assertEqual(self.calls,[])

 def test_source_and_model_configuration_changes_during_model_call_reject_plan(self):
  f=self.f
  self.hook=lambda:ModelConfiguration(f.store).configure(f.admin,f.scope,values=configuration(),expected_revision=1,reason='Synthetic concurrent model config',operation_id='planner-model-change')
  with self.assertRaises(PlatformError) as error:self.plan()
  self.assertEqual(error.exception.code,'REVISION_CONFLICT')
  self.hook=lambda:f.store.record_source(f.admin,f.scope,system='fixture',external_id='one',content='A changed observation.',expected_revision=1,operation_id='planner-source-change')
  with self.assertRaises(PlatformError) as error:self.plan(model_revision=2)
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(len(self.calls),2)
 def test_cross_scope_and_duplicate_evidence_are_rejected_before_model(self):
  f=self.f;private=f.store.record_source(f.admin,f.private,system='fixture',external_id='one',content='Private source.',operation_id='private-planner-source')
  with self.assertRaises(PlatformError):self.plan(evidence_spans=[dict(source_id=private['source_id'],source_revision=1,start=0,end=7)])
  span=dict(source_id=self.source['source_id'],source_revision=1,start=0,end=21)
  with self.assertRaises(PlatformError):self.plan(evidence_spans=[span,span])
  self.assertEqual(self.calls,[])
 def test_disputed_source_never_reaches_model(self):
  from seraph_platform.trust import EvidenceTrust
  f=self.f
  EvidenceTrust(f.store).source_attest(f.admin,f.scope,self.source['source_id'],source_revision=1,expected_attestation_revision=0,status='disputed',origin_family='fixture',origin_ref='planner-witness',reason='Synthetic disputed source',operation_id='planner-source-disputed')
  with self.assertRaises(PlatformError) as error:self.plan()
  self.assertEqual(error.exception.code,'SOURCE_USE_BLOCKED');self.assertEqual(self.calls,[])

 def test_default_transport_stays_disabled_and_does_not_change_database(self):
  self.planner=AdjustmentPlanner(self.f.store);before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as error:self.plan()
  self.assertEqual(error.exception.code,'MODEL_DISABLED');self.assertEqual(list(self.f.store.db.iterdump()),before)

 def test_native_relation_no_change_plan_preserves_identity_history_and_evidence(self):
  f=self.f
  assertion=f.store.create_assertion(f.admin,f.scope,body=dict(text='A host runs a service.',subject_id=self.entity,predicate='runs',object_value=dict(type='string',value='service')),source_id=self.source['source_id'],source_revision=1,operation_id='planner-relation')
  outer=self
  class Transport:
   def language(self,config,*,instructions,content):
    outer.assertFalse(f.store.db.in_transaction);context=json.loads(content);target=context['targets'][0]
    outer.assertEqual(target['kind'],'assertion');outer.assertEqual(target['fields']['subject_id'],outer.entity)
    return json.dumps(dict(schema='seraph.adjustment-proposal/1',changes=[dict(target={k:target[k] for k in ('kind','id','revision')},patch={'predicate':'runs','object_value':{'type':'string','value':'service'}},evidence_ids=[],reason='Exact unchanged relationship',confidence=1)]))
  self.planner=AdjustmentPlanner(f.store,transport=Transport());before=list(f.store.db.iterdump())
  result=self.plan(entity_ids=[],assertion_ids=[assertion['assertion_id']])
  self.assertEqual(result['proposal']['changes'][0]['state'],'no_change');self.assertEqual(result['proposal']['changes'][0]['patch'],{})
  self.assertEqual(list(f.store.db.iterdump()),before)
